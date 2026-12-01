#!/usr/bin/env python3
"""Check an approval relay before a t3-project-lead worker acts on it (issue #693).

A worker asks the user in its own thread. An approval relay lets a yes that
the user typed in another T3 thread of the same project reach the worker: a
message that cites the user's own message, for one issue or PR action on one
target. The worker saves the relay and its reads of the source thread to
files. It runs this script by the absolute path that its brief gives, from
its repository checkout. The script accepts only when the cited message holds
the user's own yes for exactly that action and target, and nothing changed
since. Otherwise it refuses with one reason, and the worker asks the user in
its own thread.

The checks run in this order, and the first failure gives the reason:
direct-only, outside scope, target unread, malformed, no head, incomplete,
other project, agent-only, altered, not directly after, ambiguous, withdrawn,
stale. Target unread is any gh failure. A merge of an issue or a reopen of a
PR is outside scope too; that check needs the target, so it comes after
target unread. A yes has no age limit. A relay on a PR counts only for the
head SHA of the relay.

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
2. Find the position of the question, or of the user's message when the
   relay names no question: t3_thread_read with threadId, itemId, and
   maxCharsPerItem 20000. This read is no page.
3. Read the source thread with t3_thread_read: afterPosition = that position
   minus 1, limit 100, and maxCharsPerItem 20000. Read the next pages with
   afterPosition = nextPosition until hasMore is false. Save each result, as
   it is, to a page file.
4. Take your T3 project id from the projectId of t3_thread_list.
5. Run this script by the absolute path that your brief gives, from your
   repository checkout:
   python3 <absolute path> --relay FILE --project PROJECT_ID PAGE...
6. On ACCEPT, do only that action now. Use a relay for one action once. On
   REFUSE, or when a host gate refuses the step, ask the user in your own
   thread.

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
  number: <the item number that the user answered>; only with question
  quote: <the user's exact words>
"""

ACTIONS = ("label", "comment", "close", "reopen", "file", "merge")
FIELDS = ("action", "target", "head", "thread", "item", "question", "number", "quote")
REQUIRED = ("action", "target", "thread", "item", "quote")
FIRST_LINE = "Approval relay"
TARGET = re.compile(r"#(\d+)")
HEAD = re.compile(r"[0-9a-fA-F]{40}")
# "open" is no file word: "keep issue #154 open" asks for no new issue.
ACTION_WORDS = {action: re.compile(rf"\b(?:{words})\b", re.IGNORECASE) for action, words in {
    "label": r"label(?:s|ed|led|ing|ling)?|triag(?:e|ed|ing)",
    "comment": r"comment(?:s|ed|ing)?",
    "close": r"clos(?:e|es|ed|ing)",
    "reopen": r"reopen(?:s|ed|ing)?",
    "file": r"fil(?:e|es|ed|ing)|creat(?:e|es|ed|ing)|follow-?up",
    "merge": r"merg(?:e|es|ed|ing)",
}.items()}
# A new issue: a file word needs a word that names an issue, as "file the report" asks for none.
ISSUE_WORDS = re.compile(r"\b(?:issues?|follow-?ups?)\b", re.IGNORECASE)
# What comes before the action word of an imperative, such as "Please close #154".
IMPERATIVE_START = re.compile(r"[\W_]*(?:please\b[\W_]*)?", re.IGNORECASE)
# The references to an issue or PR: #N, owner/repo#N, and the path of its URL.
REFERENCES = (re.compile(r"(?<![\w/])#(\d+)\b"), re.compile(r"[\w.-]+/[\w.-]+#(\d+)\b"),
              re.compile(r"/(?:issues|pull|pulls)/(\d+)\b"))
# The references that name a repository: a URL path with what comes before it, and owner/repo#N.
URL_REFERENCE = re.compile(r"(\S*)/(?:issues|pull|pulls)/\d+\b")
GITHUB_REPOSITORY = re.compile(r"github\.com/([\w.-]+/[\w.-]+)$", re.IGNORECASE)
REPOSITORY_REFERENCE = re.compile(r"(?<![\w./-])([\w.-]+/[\w.-]+)#\d+\b")
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+")
# "go" counts on its own, or as "go ahead", "go for it", or "go with", but not in a phrase such as "go over".
YES_WORDS = re.compile(r"\b(?:yes|y|yep|ok|okay|approve[ds]?|agree[ds]?|sure|lgtm|do it"
                       r"|go(?=\s+(?:ahead|for\s+it|with)\b|\s*(?:[.!,;:]|$)))\b", re.IGNORECASE)
# A negation, a condition, or a word against the action. "not planned" is GitHub's close reason, no negation.
DOUBT_WORDS = re.compile(r"\b(?:no|not|don[’']?t|do not|never|wait(?:s|ed|ing)?|hold(?:s|ing)?"
                         r"|stop(?:s|ped|ping)?|cancel(?:s|ed|led|ing|ling)?|but|except|unless|only if|instead"
                         r"|reject(?:s|ed|ing)?|refus(?:e|es|ed|ing)|declin(?:e|es|ed|ing)|against)\b", re.IGNORECASE)
CLOSE_REASON = re.compile(r"\bnot[ _-]planned\b", re.IGNORECASE)
# A second option of a numbered entry, as in "Close #154, or keep it open?".
ALTERNATIVE = re.compile(r"\bor\b", re.IGNORECASE)
# An item number in an answer, such as 6, Q6, item 6, or decision 6, but not #6, v6, or 1.5.
NUMBER_TOKEN = re.compile(r"(?<![#\w.])(?:Q|item\s*|decision\s*)?(\d+)(?![\w]|\.\d)", re.IGNORECASE)
# The first line of a numbered entry of the question, with leading Markdown, such as a heading, or a marker emoji.
MARKS = "\\s>*_\\-❓➡️"
ENTRY = re.compile(rf"^[{MARKS}]*(?:#{{1,6}}\s+[{MARKS}]*)?(?:\*\*)?(?:Q|Item\s+|Decision\s+)?(\d+)(?:\*\*)?\s*"
                   r"(?:[.):]|\s[-–—])", re.IGNORECASE)
RECOMMENDED = re.compile(rf"^[{MARKS}]*recommended[*_]*\s*:[*_]*\s*(.*)$", re.IGNORECASE)
RECOMMEND = re.compile(r"recommend", re.IGNORECASE)
# A reply that takes the recommended option of each entry, such as "go with recommended" or "approve all recommended".
TAKES_RECOMMENDED = re.compile(r"\b(?:(?:go\s+with|accept|approve|take|use|follow)\s+(?:the\s+|all\s+(?:the\s+)?)?"
                               r"|all\s+(?:the\s+)?)recommended\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)|\n")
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
        self.detail = detail


class GhError(Exception):
    """gh failed or printed something else than the repository or the facts of the target."""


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


def field_problems(fields: dict) -> list[str]:
    """Return the missing and invalid fields of a relay."""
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
    if "number" in fields and not fields.get("question"):
        problems.append("Number needs a question line.")
    if fields.get("question") and not re.fullmatch(r"\d+", fields.get("number", "")):
        problems.append("Question needs a number line with the item number.")
    return problems


# The thread.

def read_pages(pages: list, thread: str) -> list[dict]:
    """Return the items of all pages, each once, sorted by position. Refuse pages that are not a full read."""
    if not pages:
        raise Refusal("incomplete", "No page of the source thread was given.")
    found: dict = {}
    for index, page in enumerate(pages, 1):
        source = page.get("thread") if isinstance(page, dict) else None
        items = page.get("items") if isinstance(page, dict) else None
        if not isinstance(source, dict) or not isinstance(items, list):
            raise Refusal("incomplete", f"Page {index} is not a t3_thread_read result.")
        if source.get("threadId") != thread:
            raise Refusal("incomplete", f"Page {index} is of thread {source.get('threadId')}, not of {thread}.")
        for item in items:
            if (not isinstance(item, dict) or not isinstance(item.get("itemId"), str)
                    or not isinstance(item.get("position"), int)):
                raise Refusal("incomplete", f"Page {index} has an item without an itemId or a position.")
            earlier = found.get(item["itemId"])
            if earlier is None or str(item.get("updatedAt", "")) > str(earlier.get("updatedAt", "")):
                found[item["itemId"]] = item
    if not any(page.get("hasMore") is False for page in pages):
        raise Refusal("incomplete", "No page reaches the end of the thread (hasMore false). Read the next pages "
                                    "with afterPosition = nextPosition.")
    return sorted(found.values(), key=lambda item: item["position"])


def text_of(item: dict) -> str:
    text = item.get("text")
    return text if isinstance(text, str) else ""


# The words of the yes.

def references(text: str) -> set[int]:
    return {int(number) for pattern in REFERENCES for number in pattern.findall(text)}


def other_repositories(text: str, repo: str | None) -> list[str]:
    """Return the references of the text to a repository other than repo (owner/name): a URL or owner/repo#N.

    A URL that is not of github.com names another repository. Without repo, every such reference does.
    """
    found = []
    for match in URL_REFERENCE.finditer(text):
        owner = GITHUB_REPOSITORY.search(match.group(1))
        if not repo or not owner or owner.group(1).lower() != repo.lower():
            found.append(match.group(0))
    found += [match.group(0) for match in REPOSITORY_REFERENCE.finditer(text)
              if not repo or match.group(1).lower() != repo.lower()]
    return found


def speaks_of(text: str, number: int | None) -> bool:
    """Return whether a sentence or line speaks of the target: it names the target, or no issue or PR."""
    named = references(text)
    return not named or number in named


def number_tokens(text: str) -> set[int]:
    return {int(number) for number in NUMBER_TOKEN.findall(text)}


def has_doubt(text: str, questions: bool = True) -> bool:
    """Return whether the text has a doubt word, or with `questions` a question mark."""
    text = CLOSE_REASON.sub(" ", text)
    return bool(DOUBT_WORDS.search(text) or (questions and "?" in text))


def names_action(action: str, text: str) -> bool:
    """Return whether the text names the action: its action word, and for a follow-up issue a word for an issue."""
    return bool(ACTION_WORDS[action].search(text) and (action != "file" or ISSUE_WORDS.search(text)))


def asks_for(action: str, sentence: str) -> bool:
    """Return whether a sentence holds a yes word or, as an imperative, starts with the action word."""
    start = IMPERATIVE_START.match(sentence).end()
    return bool(YES_WORDS.search(sentence) or ACTION_WORDS[action].match(sentence, start))


def quote_spans(text: str, quote: str) -> list[tuple[int, int]]:
    """Return where the quote is in the text, word for word; a line break or space run matches any other."""
    words = quote.split()
    if not words:
        return []
    return [match.span() for match in re.finditer(r"\s+".join(map(re.escape, words)), text)]


def sentences(text: str) -> list[tuple[int, int]]:
    """Return the spans of the sentences of a text: each ends with . ! or ? before a space, or at a line end."""
    spans, start = [], 0
    for match in SENTENCE_END.finditer(text):
        spans.append((start, match.end()))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    return spans


def entries(text: str) -> list[tuple[int, str]]:
    """Return the numbered entries of a question: each runs from its numbered line to the next one."""
    found: list = []
    for line in text.splitlines():
        start = ENTRY.match(line)
        if start:
            found.append((int(start.group(1)), [line]))
        elif found:
            found[-1][1].append(line)
    return [(number, "\n".join(lines)) for number, lines in found]


def ambiguous(detail: str) -> Refusal:
    return Refusal("ambiguous", detail)


def check_repository(text: str, where: str, repo: str | None) -> None:
    """Refuse when the words name an issue or PR of another repository."""
    others = other_repositories(text, repo)
    if others:
        raise ambiguous(f"{where} names another repository than {repo or 'the current one'}: {others[0]}.")


def check_names(action: str, number: int | None, text: str, where: str, repo: str | None) -> None:
    """Refuse when the words do not name the action, or for a #N target exactly that target of this repository."""
    check_repository(text, where, repo)
    if not names_action(action, text):
        raise ambiguous(f"{where} names no {action}: {shorten(text)!r}.")
    if number is not None and references(text) != {number}:
        named = ", ".join(f"#{n}" for n in sorted(references(text))) or "no target"
        raise ambiguous(f"{where} names {named}, not exactly #{number}.")


def approved_words(fields: dict, number: int | None, text: str, spans: list, question: dict | None,
                   repo: str | None) -> str:
    """Return the words that the yes covers: the user's sentences, a Recommended line, or a numbered entry."""
    action, head = fields["action"], fields.get("head", "").lower()
    if question is None:
        parts = [(text[start:end], any(start < quote_end and quote_start < end for quote_start, quote_end in spans))
                 for start, end in sentences(text)]
        quoted = [part.strip() for part, is_quoted in parts if is_quoted]
        words = " ".join(quoted)
        # A sentence that names the target, also with another number, or that names no target, speaks of it, so its
        # doubt counts too.
        doubt = " ".join(part for part, is_quoted in parts if is_quoted or speaks_of(part, number))
        if has_doubt(doubt):
            raise ambiguous(f"The user's message has a negation, a condition, or a question: {shorten(doubt)!r}.")
        if not any(asks_for(action, part) for part in quoted):
            raise ambiguous(f"The user's sentence has no yes word and does not start with the action word: "
                            f"{shorten(words)!r}.")
        check_names(action, number, words, "The user's sentence", repo)
        if action == "merge" and head not in words.lower():
            raise ambiguous(f"The user's sentence does not name head {head}.")
        return words
    item = int(fields["number"])
    tokens = number_tokens(text)
    lines = text.splitlines()
    recommended_reply = False
    if item in tokens:
        segment = "\n".join(line for line in lines if item in number_tokens(line))
        # A line without an item number speaks of every item, and a line that names the target speaks of it, so
        # their doubt counts too.
        doubt = "\n".join(line for line in lines if item in number_tokens(line) or not number_tokens(line)
                          or (number is not None and number in references(line)))
    elif tokens:
        raise ambiguous(f"The answer names item {', '.join(map(str, sorted(tokens)))}, not item {item}.")
    else:
        segment = doubt = text
        recommended_reply = bool(TAKES_RECOMMENDED.search(text))
        if not recommended_reply and RECOMMEND.search(text):
            raise ambiguous('The answer speaks of the recommended options, but takes them in no phrase such as '
                            '"go with recommended".')
        count = len(entries(text_of(question)))
        if not recommended_reply and count != 1:
            raise ambiguous(f"The answer names no item number, and the question has {count} numbered entries.")
    if not YES_WORDS.search(segment):
        raise ambiguous(f"The answer to item {item} has no yes word.")
    if has_doubt(doubt):
        raise ambiguous(f"The answer to item {item} has a negation, a condition, or a question.")
    check_repository(segment, f"The answer to item {item}", repo)
    matching = [entry for entry_number, entry in entries(text_of(question)) if entry_number == item]
    if len(matching) != 1:
        raise ambiguous(f"The question has {len(matching)} entries numbered {item}.")
    recommended = [match.group(1).strip() for match in map(RECOMMENDED.match, matching[0].splitlines()) if match]
    if len(recommended) > 1:
        raise ambiguous(f"Entry {item} has more than one Recommended line.")
    if recommended:
        words, where = recommended[0], f"The Recommended line of entry {item}"
        if has_doubt(words):
            raise ambiguous(f"{where} has a negation, a condition, or a question.")
    elif recommended_reply:
        raise ambiguous(f"The answer takes the recommended option, and entry {item} has no Recommended line.")
    else:
        # The yes covers the whole entry. Its question mark asks; a doubt word or a second option makes it unclear.
        words, where = matching[0], f"Entry {item}"
        if has_doubt(words, questions=False) or ALTERNATIVE.search(words):
            raise ambiguous(f"{where} has no Recommended line, and it has a negation, a condition, or a second "
                            "option.")
    check_names(action, number, words, where, repo)
    if action == "merge" and head not in words.lower() and head not in segment.lower():
        raise ambiguous(f"{where} and the answer do not name head {head}.")
    return words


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

def check(relay_text: str, pages: list, project: str, facts: dict | None, direct_only: bool = False,
          repo: str | None = None) -> str:
    """Return the ACCEPT line for a relay, or raise Refusal with the first reason that fails.

    `pages` are the t3_thread_read results of the source thread. `facts` are the target facts that
    read_facts returns, or None when gh did not read them or the target is new. `repo` is the owner/name of
    the current repository that read_repo returns; without it, each URL or owner/repo#N names another
    repository.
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
        if action == "merge" and not facts["pr"]:
            raise Refusal("outside scope", f"#{number} is an issue; only a PR merges.")
        if action == "reopen" and facts["pr"]:
            raise Refusal("outside scope", f"#{number} is a PR; a relay reopens only an issue.")
    problems += field_problems(fields)
    if problems:
        raise Refusal("malformed", problems[0])
    head = fields.get("head", "").lower()
    if action == "merge" and not head:
        raise Refusal("no head", "A merge relay needs the full head SHA.")
    # A timeline commit has no time, so only the head shows a commit after the yes.
    if facts is not None and facts["pr"] and not head:
        raise Refusal("no head", f"A relay on PR #{number} needs the full head SHA.")

    items = read_pages(pages, fields["thread"])
    by_id = {item["itemId"]: item for item in items}
    user = by_id.get(fields["item"])
    question = by_id.get(fields["question"]) if fields.get("question") else None
    if user is None:
        raise Refusal("incomplete", f"The pages do not hold the user's message {fields['item']}.")
    if fields.get("question") and question is None:
        raise Refusal("incomplete", f"The pages do not hold the question {fields['question']}.")
    # A read with itemId returns that item alone; a full read holds at least the agent's reply after the yes.
    if not any(item["position"] > user["position"] for item in items):
        raise Refusal("incomplete", "No item follows the user's message, so a later message may be missing. Read "
                                    "the thread with afterPosition, not with itemId.")
    later = [item for item in items if item["position"] > user["position"] and item.get("type") == "user_message"]
    for item in [user, question, *later]:
        if item is not None and item.get("textTruncated"):
            raise Refusal("incomplete", f"Item {item['itemId']} is cut off. Read it with maxCharsPerItem 20000.")
    for page in pages:
        if page["thread"].get("projectId") != project:
            raise Refusal("other project", f"Thread {fields['thread']} is in project "
                                           f"{page['thread'].get('projectId')}, not in {project}.")
    if user.get("type") != "user_message" or user.get("createdBy") != "user":
        raise Refusal("agent-only", f"Item {user['itemId']} is a {user.get('type')} by {user.get('createdBy')}, "
                                    "not a message that the user typed.")
    text = text_of(user)
    spans = quote_spans(text, fields["quote"])
    if not spans:
        raise Refusal("altered", "The quote is empty, or it is not word for word in the user's message.")
    if question is not None:
        earlier = [item for item in items if item["position"] < user["position"]]
        if not earlier or earlier[-1]["itemId"] != question["itemId"]:
            raise Refusal("not directly after", f"The user's message does not directly follow {question['itemId']}.")
        if question.get("type") != "assistant_message":
            raise Refusal("not directly after", f"Item {question['itemId']} is no assistant message.")
    words = approved_words(fields, number, text, spans, question, repo)
    for item in later:
        named = number is not None and number in references(text_of(item))
        renamed = question is not None and int(fields["number"]) in number_tokens(text_of(item))
        # A follow-up issue has no number, so a later message on filing an issue speaks of it.
        refiled = action == "file" and names_action("file", text_of(item))
        if named or renamed or refiled:
            what = f"names #{number}" if named else f"names item {fields['number']}" if renamed else "files an issue"
            raise Refusal("withdrawn", f"The later message {item['itemId']} {what}.")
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
    parser.add_argument("pages", nargs="+", metavar="PAGE",
                        help="a t3_thread_read result of the source thread, saved as JSON")
    args = parser.parse_args(argv)
    try:
        with open(args.relay, encoding="utf-8") as file:
            relay_text = file.read()
        pages = []
        for path in args.pages:
            with open(path, encoding="utf-8") as file:
                pages.append(json.load(file))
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
        print(check(relay_text, pages, args.project, facts, args.direct_only, repo))
        return 0
    except Refusal as refusal:
        print(refusal)
        return 1


if __name__ == "__main__":
    sys.exit(main())
