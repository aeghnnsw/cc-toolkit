#!/usr/bin/env python3
"""Check an approval relay before a t3-project-lead worker acts on it (issue #693).

A worker asks the user in its own thread. An approval relay lets a yes that
the user typed in another T3 thread of the same project reach the worker: a
message that cites the user's own message, for one issue or PR action on one
target. The worker saves the relay and one read of the source thread to
files. It runs this script by the absolute path that its brief gives, from
its repository checkout. The script accepts only when the cited message holds
the user's yes in one of the exact forms below, for exactly that action and
target, and nothing changed since. Every other wording refuses as ambiguous.
On a refusal, the worker asks the user in its own thread.

The checks run in this order, and the first failure gives the reason:
direct-only, outside scope, target unread, malformed, no head, incomplete,
other project, agent-only, altered, not directly after, ambiguous, withdrawn,
stale. Target unread is any gh failure. A merge of an issue is outside scope
too, and so is a label, a comment, or a reopen of a PR. That check needs the
target, so it comes after target unread. A yes has no age limit. A relay on
a PR counts only for the head SHA of the relay, and the user's words must
name that SHA.

The script reads the repository and the target with gh in the current
checkout and changes nothing. It prints one line. Exit status: 0 for ACCEPT,
1 for REFUSE, 2 for a usage error.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys

PROCEDURE = """\
Procedure:
1. Save the relay message to a file.
2. Find the position of the start item: the question, or the user's message
   when the relay names no question. Use t3_thread_read with threadId,
   itemId, and maxCharsPerItem 20000. This read is not the page.
3. Read the source thread once with t3_thread_read: afterPosition = the
   start position minus 1, limit 100, and maxCharsPerItem 20000.
4. When hasMore is true, do not run this script: ask the user directly.
5. Save the result, as it is, to a page file.
6. Take your T3 project id from the projectId of t3_thread_list.
7. Run this script by the absolute path that your brief gives, from your
   repository checkout:
   python3 <absolute path> --relay FILE --project PROJECT_ID PAGE
8. On ACCEPT, do only that action now. Use a relay for one action once.
9. On REFUSE, or when a host gate refuses the step, ask the user in your own
   thread.

Accepted forms of the user's message. Case, curly quotes, spaces, * and `
marks, and a final . or ! do not count. #<n> can also be the URL of the
issue or PR in this repository.
- Without a question, the whole message, after an optional "yes, " or
  "please ": close #<n>, close #<n> as not planned, close #<n> as completed,
  or reopen #<n> for an issue; close #<n> at <head> or merge #<n> at <head>
  for a PR.
- With a question: "yes, go with recommended"; a plain yes when the question
  has one decision; or one part for each answered decision, such as "6, yes",
  "6: recommended", or "5: no". Each part starts with a decision number of
  the question, and is yes, no, skip, later, or recommended.
A decision runs from its numbered line to the next one or to a blank line.
Its text names the action word and the target. For a plain yes, its text has
no "?" and no word such as "not", "unless", or "wait". It has one
Recommended line in one of these forms:
  Recommended: close #<n>[ as not planned| as completed]; at <head> for a PR
  Recommended: reopen #<n>
  Recommended: merge #<n> at <head>
  Recommended: label #<n> <label>[, <label>]
  Recommended: comment on #<n>[: <body>]
  Recommended: file a follow-up issue[ for <subject>]
A label, a comment, or a follow-up issue needs a question.
Any other wording, or a later user message in the source thread, makes the
script refuse. Then ask the user directly.

A protected step never takes a relay: a live write, a deletion outside a
worktree, a change of user or host settings, or a plugin install. For it, and
for a step that the brief or a policy marks direct-only, pass --direct-only,
or ask the user directly.

Relay form, one field on each line:
  Approval relay
  action: label, comment, close, reopen, file, or merge
  target: #<n>; new for file
  head: <full head SHA>; for any PR target
  thread: <threadId of the user's message>
  item: <itemId of the user's message>
  question: <itemId of the numbered message that the user answered>
  number: <the decision number that the user answered>; only with question
  quote: <the user's exact words>
"""

ACTIONS = ("label", "comment", "close", "reopen", "file", "merge")
PR_ACTIONS = ("close", "merge")
FIELDS = ("action", "target", "head", "thread", "item", "question", "number", "quote")
REQUIRED = ("action", "target", "thread", "item", "quote")
FIRST_LINE = "Approval relay"
TARGET = re.compile(r"#(\d+)")
HEAD = re.compile(r"[0-9a-fA-F]{40}")

# Normalized text: straight quotes, no zero-width character and no * or ` mark, lowercase, one space for each run
# of spaces, also no-break and thin spaces, and no final run of . or ! on a line.
CHARACTER_MAP = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "*": None, "`": None,
                               "\u200b": None, "\u200c": None, "\u200d": None, "\ufeff": None})
SPACE_RUN = re.compile(r"\s+")
FINAL_MARKS = re.compile(r"[.!]+$")
# A SHA in normalized text; a longer run of hex digits is no SHA of the head either.
SHA_RUN = re.compile(r"[0-9a-f]{40,}")

# The replies of the user, in normalized text (#693).
YES = re.compile(r"yes|y|yep|ok|okay|approve|approved|agree|agreed|lgtm|sure|go ahead|do it")
NO = re.compile(r"no|n|nope|skip|later|not now")
RECOMMENDED_REPLY = re.compile(r"(?:yes[,.]? )?(?:go with )?(?:the )?recommended")
# A reply that takes the Recommended line of each decision, such as "yes, go with recommended".
BLANKET_YES = re.compile(r"(?:(?:yes|ok|okay)[,.!]? )?(?:go with|accept|approve|take) (?:all )?(?:the )?recommended"
                         r"(?: options?| ones)?|(?:yes[,.!]? )?all recommended")
# A per-decision answer: parts that each start with a decision number, such as "5. no" and "6: yes".
DECISION_NUMBER = r"(?:q|item |decision )?\d+\b"
PART_BREAK = re.compile(rf"[,;] ?(?={DECISION_NUMBER})")
PART = re.compile(r"(?:q|item |decision )?(\d+) ?[.:),-]? ?(.*)")

# A target: #N, or the URL of an issue or PR, with an optional final /. The check compares the owner/name of the
# URL with the current one.
REF = (r"(?:(?<![\w/.-])#(?P<number>\d+)\b"
       r"|https://github\.com/(?P<repo>[\w.-]+/[\w.-]+)/(?:issues|pull)/(?P<url_number>\d+)(?:/|\b))")
# The exact forms of an action on its target, in normalized text: the whole self-contained message after
# YES_START, or the whole text of a Recommended line after "Recommended:" (#693).
YES_START = r"(?:(?:yes|ok|okay)[,.!]? )?(?:please )?"
SELF_CONTAINED_ACTIONS = ("close", "reopen", "merge")
CLOSE_REASON_FORM = r"(?: as (?:not planned|completed))?"
AT_HEAD = r" at [0-9a-f]{40}"
LABELS = r" [\w:./-]+(?:, ?[\w:./-]+)*"
COMMENT_BODY = r"(?:: .+)?"
# The worker writes the follow-up issue, so the check does not read its subject.
FILE_FORM = r"(?:file|create) (?:a |an )?(?:new |follow-up )?issue(?:(?::| for| about| on| to) .+)?"

# The first line of a numbered decision of the question, with leading Markdown, such as a heading, or a marker emoji.
MARKS = "\\s>*_\\-❓➡️"
ENTRY = re.compile(rf"^[{MARKS}]*(?:#{{1,6}}\s+[{MARKS}]*)?(?:\*\*)?(?:Q|Item\s+|Decision\s+)?(\d+)(?:\*\*)?\s*"
                   r"(?:[.):]|\s[-–—])", re.IGNORECASE)
RECOMMENDED_LINE = re.compile(rf"^[{MARKS}]*recommended[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE)
# A line that starts like a numbered item, such as "(2) Reopen #150?", also when ENTRY does not match it.
NUMBERED_LIKE = re.compile(r"^\W*[(\[]?\d+[)\].:]")
# The text of a decision names the action word of the relay; for a follow-up issue, it also names an issue.
ACTION_WORD = {"file": re.compile(r"\b(?:file|create)\b")}
ISSUE_WORD = re.compile(r"\bissues?\b")
# A plain yes answers the text of the decision, so that text has no question mark and no negation, condition, or
# word against the action. "not planned" is GitHub's close reason, no negation.
DOUBT_WORDS = re.compile(r"\b(?:no|not|don[’']?t|do not|never|wait(?:s|ed|ing)?|hold(?:s|ing)?"
                         r"|stop(?:s|ped|ping)?|cancel(?:s|ed|led|ing|ling)?|but|except|unless|only if|instead"
                         r"|reject(?:s|ed|ing)?|refus(?:e|es|ed|ing)|declin(?:e|es|ed|ing)|against)\b", re.IGNORECASE)
CLOSE_REASON = "as not planned"
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")

TIMELINE_JQ = ('.[] | [.event, (.created_at // .submitted_at // ""), ((.actor // .user // {}).login // "")] '
               "| @tsv")
# Timeline events after the yes that make it stale: each change below, and a comment or review by another account.
CHANGE_EVENTS = ("closed", "reopened", "merged", "head_ref_force_pushed")
COMMENT_EVENTS = ("commented", "reviewed")
NEEDED_STATE = {"close": "open", "merge": "open", "reopen": "closed"}
# The most characters of a text that a result line quotes.
QUOTED_CHAR_LIMIT = 300


class Refusal(Exception):
    """The relay does not hold; `reason` is one of the reason words of the module docstring."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"REFUSE ({reason}): {detail} Ask the user in this thread for a direct yes.")
        self.reason = reason


class GhError(Exception):
    """gh failed or printed something other than the repository or the facts of the target."""


# The relay.

def parse_relay(text: str) -> tuple[dict, list[str]]:
    """Return the fields of a relay message, and its problems of form."""
    lines = text.strip().splitlines()
    problems = []
    if not lines or lines[0].strip() != FIRST_LINE:
        problems.append(f'The first line is not "{FIRST_LINE}".')
    fields: dict = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        key = key.strip().lower()
        if not separator or key not in FIELDS:
            problems.append(f"The line {line.strip()!r} is no relay field.")
        elif key in fields:
            problems.append(f"The relay gives {key} twice.")
        else:
            fields[key] = value.strip()
    quote = fields.get("quote", "")
    if len(quote) >= 2 and quote[0] == quote[-1] == '"':
        fields["quote"] = quote[1:-1]
    return fields, problems


def field_problems(fields: dict, pr: bool) -> list[str]:
    """Return the missing and invalid fields of a relay; `pr` tells whether the target is a PR."""
    problems = [f"The relay has no {key} line." for key in REQUIRED
                if key not in fields or (key != "quote" and not fields[key])]
    action, target = fields.get("action", ""), fields.get("target", "")
    if target and target != "new" and not TARGET.fullmatch(target):
        problems.append(f"Target {target!r} is neither #<n> nor new.")
    if target == "new" and action and action != "file":
        problems.append("Target new is only for action file.")
    if action == "file" and target and target != "new":
        problems.append("Action file takes target new.")
    if "head" in fields and not HEAD.fullmatch(fields["head"]):
        problems.append("Head is not a full 40-character SHA.")
    elif "head" in fields and not pr:
        problems.append("A head line is only for a PR target.")
    if "number" in fields and not fields.get("question"):
        problems.append("Number needs a question line.")
    if fields.get("question") and not re.fullmatch(r"\d+", fields.get("number", "")):
        problems.append("Question needs a number line with the decision number.")
    return problems


# The thread.

def read_page(page: object, thread: str) -> list[dict]:
    """Return the items of one t3_thread_read result, sorted by position. Refuse a page that does not reach the
    end of the thread."""
    source = page.get("thread") if isinstance(page, dict) else None
    items = page.get("items") if isinstance(page, dict) else None
    if not isinstance(source, dict) or not isinstance(items, list):
        raise Refusal("incomplete", "The page is not one t3_thread_read result.")
    if source.get("threadId") != thread:
        raise Refusal("incomplete", f"The page is of thread {source.get('threadId')}, not of {thread}.")
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get("itemId"), str)
                or not isinstance(item.get("position"), int)):
            raise Refusal("incomplete", "The page has an item without an itemId or a position.")
    if page.get("hasMore") is not False:
        raise Refusal("incomplete", "The page does not reach the end of the thread (hasMore is not false).")
    return sorted(items, key=lambda item: item["position"])


def text_of(item: dict) -> str:
    text = item.get("text")
    return text if isinstance(text, str) else ""


def is_word_for_word(quote: str, text: str) -> bool:
    """Return whether the quote is in the text, word for word; a line break or space run matches any other."""
    words = quote.split()
    return bool(words) and re.search(r"\s+".join(map(re.escape, words)), text) is not None


# The words of the yes.

def normalized_lines(text: str) -> list[str]:
    """Return the lines of a text with straight quotes, without zero-width characters and * or ` marks, in
    lowercase, with one space between words, without empty lines, and each without a final run of . or !."""
    lines = (SPACE_RUN.sub(" ", line).strip() for line in text.translate(CHARACTER_MAP).lower().splitlines())
    return [FINAL_MARKS.sub("", line) for line in lines if line]


def agent_words(text: str) -> str:
    """Return an agent's text normalized on one line, also without _ marks of Markdown emphasis."""
    return " ".join(normalized_lines(text.replace("_", "")))


def is_yes(text: str) -> bool:
    return YES.fullmatch(text) is not None


def decisions(text: str) -> list[tuple[int, str]]:
    """Return the numbered decisions of a question: each runs from its numbered line to the next one, or to a
    blank line."""
    found: list = []
    open_decision = False
    for line in text.splitlines():
        numbered = ENTRY.match(line)
        if numbered:
            found.append((int(numbered.group(1)), [line]))
            open_decision = True
        elif not line.strip():
            open_decision = False
        elif open_decision:
            found[-1][1].append(line)
    return [(number, "\n".join(lines)) for number, lines in found]


def has_one_decision(question_text: str) -> bool:
    """Return whether the question holds one numbered decision, one Recommended line, and no other line that
    starts like a numbered item."""
    lines = question_text.splitlines()
    return (len(decisions(question_text)) == 1
            and sum(1 for line in lines if RECOMMENDED_LINE.match(line)) == 1
            and not any(NUMBERED_LIKE.match(line) and not ENTRY.match(line) for line in lines))


def ambiguous(detail: str) -> Refusal:
    return Refusal("ambiguous", detail)


def named_number(matched: re.Match, repo: str | None) -> int | None:
    """Return the issue or PR number that a matched target names, or None for a URL of another repository."""
    if matched.group("number"):
        return int(matched.group("number"))
    if repo and matched.group("repo") == repo.lower():
        return int(matched.group("url_number"))
    return None


def check_target(matched: re.Match, number: int, repo: str | None, where: str) -> None:
    """Refuse when the target of a matched form is of another repository, or is not issue or PR #number."""
    named = named_number(matched, repo)
    if named is None:
        raise ambiguous(f"{where} names a repository other than {repo or 'the current one'}.")
    if named != number:
        raise ambiguous(f"{where} names #{named}, not #{number}.")


def check_head(words: str, head: str, where: str) -> None:
    """Refuse when the normalized words hold a SHA other than the head, or do not name the head of a PR."""
    shas = SHA_RUN.findall(words)
    if any(sha != head for sha in shas):
        raise ambiguous(f"{where} names a SHA other than the head of the relay.")
    if head and head not in shas:
        raise ambiguous(f"{where} does not name head {head}.")


def exact_form(action: str, head: str) -> str:
    """Return the regular expression of the exact form of the action on its target, with the head for a PR."""
    if action == "file":
        return FILE_FORM
    tail = {"close": CLOSE_REASON_FORM + (AT_HEAD if head else ""), "reopen": "", "merge": AT_HEAD,
            "label": LABELS, "comment": COMMENT_BODY}[action]
    return ("comment on " if action == "comment" else f"{action} ") + REF + tail


def reply_kind(text: str) -> str | None:
    """Return the kind of a normalized reply to one decision: "plain" yes, "recommended", "no", or None."""
    if is_yes(text):
        return "plain"
    if RECOMMENDED_REPLY.fullmatch(text):
        return "recommended"
    if NO.fullmatch(text):
        return "no"
    return None


def yes_kind(lines: list[str], decision: int, question_text: str) -> str | None:
    """Return how the user's normalized lines say yes to `decision`: "plain" for a plain yes, "recommended" for a
    reply that takes the Recommended line, or None when they are no exact yes to it."""
    if len(lines) == 1 and BLANKET_YES.fullmatch(lines[0]):
        return "recommended"
    if len(lines) == 1 and is_yes(lines[0]):
        return "plain" if has_one_decision(question_text) else None
    numbers = {number for number, _ in decisions(question_text)}
    replies = []
    for line in lines:
        for text in PART_BREAK.split(line):
            part = PART.fullmatch(FINAL_MARKS.sub("", text))
            if part is None or int(part.group(1)) not in numbers or reply_kind(part.group(2)) is None:
                return None
            replies.append((int(part.group(1)), reply_kind(part.group(2))))
    own = [kind for number, kind in replies if number == decision]
    return own[0] if len(own) == 1 and own[0] != "no" else None


def recommended_line(question_text: str, decision: int) -> tuple[str, str]:
    """Return the text of the Recommended line of `decision` as written, and the other text of the decision.
    Refuse unless the decision has exactly one such line."""
    matching = [text for number, text in decisions(question_text) if number == decision]
    if len(matching) != 1:
        raise ambiguous(f"The question has {len(matching)} decisions numbered {decision}.")
    lines = matching[0].splitlines()
    found = [index for index, line in enumerate(lines) if RECOMMENDED_LINE.match(line)]
    if not found:
        raise ambiguous(f"Decision {decision} has no Recommended line.")
    if len(found) > 1:
        raise ambiguous(f"Decision {decision} has {len(found)} Recommended lines.")
    written = " ".join(RECOMMENDED_LINE.match(lines[found[0]]).group(1).split())
    return written, "\n".join(lines[:found[0]] + lines[found[0] + 1:])


def check_decision_text(text: str, action: str, number: int | None, repo: str | None, plain: bool,
                        decision: int) -> None:
    """Refuse when the text of a decision does not name the action word and the target of the relay, or, for a
    plain yes, asks a question or holds a doubt word (#693)."""
    words = agent_words(text)
    where = f"The text of decision {decision}"
    if not ACTION_WORD.get(action, re.compile(rf"\b{action}\b")).search(words):
        raise ambiguous(f"{where} does not name the action {action}.")
    if action == "file" and not ISSUE_WORD.search(words):
        raise ambiguous(f"{where} does not name an issue.")
    if number is not None and number not in {named_number(matched, repo) for matched in re.finditer(REF, words)}:
        raise ambiguous(f"{where} does not name #{number}.")
    rest = words.replace(CLOSE_REASON, " ", 1)
    if plain and ("?" in rest or DOUBT_WORDS.search(rest)):
        raise ambiguous(f"{where} asks a question or holds a doubt word, so a plain yes may answer the question, "
                        "not the Recommended line.")


def self_contained_words(action: str, number: int, head: str, text: str, repo: str | None) -> str:
    """Return the user's message when it is the exact self-contained form of the action on the target."""
    if action not in SELF_CONTAINED_ACTIONS:
        raise ambiguous(f"A {action} needs a numbered question whose decision has a Recommended line.")
    lines = normalized_lines(text)
    matched = re.fullmatch(YES_START + exact_form(action, head), lines[0]) if len(lines) == 1 else None
    if matched is None:
        raise ambiguous(f"The user's message is not an exact form of a {action}"
                        f"{' at the head' if head else ''}: {shorten(text)!r}.")
    check_target(matched, number, repo, "The user's message")
    check_head(lines[0], head, "The user's message")
    return text


def recommended_words(action: str, number: int | None, head: str, text: str, question_text: str, decision: int,
                      repo: str | None) -> str:
    """Return the Recommended line of the decision when the user's message is an exact yes to it, the line is
    the exact form of the action on the target, and the text of the decision names them."""
    kind = yes_kind(normalized_lines(text), decision, question_text)
    if kind is None:
        raise ambiguous(f"The user's message is not an exact yes to decision {decision}: {shorten(text)!r}.")
    written, decision_text = recommended_line(question_text, decision)
    line = agent_words(written)
    where = f"The Recommended line of decision {decision}"
    matched = re.fullmatch(exact_form(action, head), line)
    if matched is None:
        raise ambiguous(f"{where} is not the exact form of a {action}{' at the head' if head else ''}: "
                        f"{written!r}.")
    if number is not None:
        check_target(matched, number, repo, where)
    if action not in ("comment", "file"):
        check_head(line, head, where)
    check_decision_text(decision_text, action, number, repo, kind == "plain", decision)
    return written


def shorten(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= QUOTED_CHAR_LIMIT else text[:QUOTED_CHAR_LIMIT - 3] + "..."


# The target.

def parse_time(value: str) -> datetime.datetime:
    """Parse an ISO 8601 time with a zone, such as 2026-12-01T02:41:10.720Z, to whole seconds."""
    moment = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", value.strip(), count=1).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError(f"no time zone in {value!r}")
    return moment


def stale_detail(facts: dict, action: str, number: int, head: str, updated: object) -> str | None:
    """Return why the target changed after the yes, or None."""
    try:
        since = parse_time(str(updated))
    except ValueError:
        return "The user's message has no valid updatedAt time."
    for event, time, login in facts["events"]:
        if event in CHANGE_EVENTS or (event in COMMENT_EVENTS and login != facts["login"]):
            try:
                # GitHub gives whole seconds, so an event in the second of the yes counts as after it.
                after = parse_time(time) >= since
            except ValueError:
                return f"#{number} has a {event} event without a valid time."
            if after:
                return f"#{number} has a {event} event by {login or 'an unknown account'} at {time}, after the yes."
    if head and facts["pr"] and str(facts["head"]).lower() != head:
        return f"The head of #{number} is now {facts['head']}, not {head}."
    needed = NEEDED_STATE.get(action)
    if needed and facts["state"] != needed:
        return f"#{number} is {facts['state']}; a {action} needs it {needed}."
    return None


# The check.

def check(relay_text: str, page: object, project: str, facts: dict | None, direct_only: bool = False,
          repo: str | None = None) -> str:
    """Return the ACCEPT line for a relay, or raise Refusal with the first reason that fails.

    `page` is the one t3_thread_read result of the source thread. `facts` are the target facts that read_facts
    returns, or None when gh did not read them or the target is new. `repo` is the owner/name of the current
    repository that read_repo returns; without it, each URL names another repository.
    """
    if direct_only:
        raise Refusal("direct-only", "This step takes only the user's direct yes in this thread.")
    fields, problems = parse_relay(relay_text)
    action = fields.get("action", "")
    if action and action not in ACTIONS:
        raise Refusal("outside scope", f"Action {action!r} is not one of {', '.join(ACTIONS)}.")
    target = TARGET.fullmatch(fields.get("target", ""))
    number = int(target.group(1)) if target else None
    if action and number is not None:
        if facts is None:
            raise Refusal("target unread", f"gh did not read #{number}.")
        if facts["pr"] and action not in PR_ACTIONS:
            raise Refusal("outside scope", f"#{number} is a PR; a relay only closes or merges a PR.")
        if not facts["pr"] and action == "merge":
            raise Refusal("outside scope", f"#{number} is an issue; only a PR merges.")
    pr = facts is not None and facts["pr"]
    problems += field_problems(fields, pr)
    if problems:
        raise Refusal("malformed", problems[0])
    head = fields.get("head", "").lower()
    # A timeline commit has no time, so only the head shows a commit after the yes.
    if pr and not head:
        raise Refusal("no head", f"A relay on PR #{number} needs the full head SHA.")

    items = read_page(page, fields["thread"])
    by_id = {item["itemId"]: item for item in items}
    start_id = fields.get("question") or fields["item"]
    if start_id not in by_id:
        raise Refusal("incomplete", f"The page does not hold the start item {start_id}. Read the thread from "
                                    "its position.")
    user = by_id.get(fields["item"])
    question = by_id.get(fields["question"]) if fields.get("question") else None
    if user is None:
        raise Refusal("incomplete", f"The page does not hold the user's message {fields['item']}.")
    # A read with itemId returns that item alone; a full read holds at least the agent's reply after the yes.
    later = [item for item in items if item["position"] > user["position"]]
    if not later:
        raise Refusal("incomplete", "No item follows the user's message, so a later message may be missing. Read "
                                    "the thread with afterPosition, not with itemId.")
    for item in (user, question):
        if item is not None and item.get("textTruncated"):
            raise Refusal("incomplete", f"Item {item['itemId']} is cut off. Read it with maxCharsPerItem 20000.")
    if page["thread"].get("projectId") != project:
        raise Refusal("other project", f"Thread {fields['thread']} is in project {page['thread'].get('projectId')}, "
                                       f"not in {project}.")
    if user.get("type") != "user_message" or user.get("createdBy") != "user":
        raise Refusal("agent-only", f"Item {user['itemId']} is a {user.get('type')} by {user.get('createdBy')}, "
                                    "not a message that the user typed.")
    text = text_of(user)
    if not is_word_for_word(fields["quote"], text):
        raise Refusal("altered", "The quote is empty, or it is not word for word in the user's message.")
    if question is not None:
        earlier = [item for item in items if item["position"] < user["position"]]
        if not earlier or earlier[-1]["itemId"] != question["itemId"]:
            raise Refusal("not directly after", f"The user's message does not directly follow {question['itemId']}.")
        if question.get("type") != "assistant_message":
            raise Refusal("not directly after", f"Item {question['itemId']} is no assistant message.")
        words = recommended_words(action, number, head, text, text_of(question), int(fields["number"]), repo)
    else:
        words = self_contained_words(action, number, head, text, repo)
    for item in later:
        if item.get("type") == "user_message":
            raise Refusal("withdrawn", f"The later user message {item['itemId']} in the source thread may change "
                                       "the yes.")
    if number is not None:
        detail = stale_detail(facts, action, number, head, user.get("updatedAt"))
        if detail:
            raise Refusal("stale", detail)
    covered = f'(the yes covers: "{shorten(words)}")'
    if action == "merge":
        return (f"ACCEPT: merge #{number} at {head} {covered}. Do only this action now: "
                f"gh pr merge {number} --squash --match-head-commit {head}")
    return f"ACCEPT: {action} {fields['target']} {covered}. Do only this action now."


def gh(*args: str) -> str:
    """Run gh with the arguments in the current checkout and return its output. Raise GhError when it fails."""
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise GhError(str(error)) from error
    if result.returncode:
        raise GhError(" ".join(result.stderr.split()) or f"gh {' '.join(args[:2])} exited {result.returncode}")
    return result.stdout


def read_repo() -> str:
    """Return the owner/name of the current repository. Raise GhError when gh fails."""
    repo = gh("repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
    if not REPOSITORY.fullmatch(repo):
        raise GhError(f"unexpected repository {repo!r}")
    return repo


def read_facts(number: int) -> dict:
    """Read the target and the gh login with gh in the current checkout. Raise GhError when gh fails."""
    issue_path = f"repos/{{owner}}/{{repo}}/issues/{number}"
    try:
        issue = json.loads(gh("api", issue_path))
        facts = {"pr": "pull_request" in issue, "state": issue["state"], "head": None}
        if facts["pr"]:
            pull = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/pulls/{number}"))
            facts["head"] = pull["head"]["sha"].lower()
            if pull.get("merged"):
                facts["state"] = "merged"
        lines = gh("api", "--paginate", f"{issue_path}/timeline", "--jq", TIMELINE_JQ).splitlines()
        facts["events"] = [tuple(line.split("\t")) for line in lines if line]
        facts["login"] = gh("api", "user", "--jq", ".login").strip()
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise GhError(f"unexpected gh output ({error})") from error
    if any(len(event) != 3 for event in facts["events"]):
        raise GhError("unexpected timeline line")
    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog=PROCEDURE,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--relay", required=True, metavar="FILE", help="the relay message, saved to a file")
    parser.add_argument("--project", required=True, metavar="PROJECT_ID", help="your own T3 project id")
    parser.add_argument("--direct-only", action="store_true",
                        help="the step is protected, or the brief or a policy marks it direct-only: refuse")
    parser.add_argument("page", metavar="PAGE", help="the one t3_thread_read result of the source thread, as JSON")
    args = parser.parse_args(argv)
    try:
        with open(args.relay, encoding="utf-8") as file:
            relay_text = file.read()
        with open(args.page, encoding="utf-8") as file:
            page = json.load(file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    try:
        facts = repo = None
        fields, _ = parse_relay(relay_text)
        target = TARGET.fullmatch(fields.get("target", ""))
        if fields.get("action") in ACTIONS and not args.direct_only:
            try:
                repo = read_repo()
                if target:
                    facts = read_facts(int(target.group(1)))
            except GhError as error:
                what = target.group(0) if target else "the repository"
                raise Refusal("target unread", f"gh could not read {what}: {error}.") from error
        print(check(relay_text, page, args.project, facts, args.direct_only, repo))
        return 0
    except Refusal as refusal:
        print(refusal)
        return 1


if __name__ == "__main__":
    sys.exit(main())
