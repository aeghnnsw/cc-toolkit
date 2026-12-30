#!/usr/bin/env python3
"""Check an approval relay before a t3-project-lead worker acts on it (issues #693, #727).

A worker asks the user in its own thread. An approval relay lets the user's
answer to any decision, given in another T3 thread of the same project, reach
the worker: a message that cites the message with the answer. The cited
message can be one that the user typed, or one that another session sent to
that thread, such as a voice approval (#727). The worker saves the relay and
the source page and any project evidence. It runs this script by the absolute
path that its brief gives, from its repository checkout.

The script shows which message the answer came from, and that a PR target
did not change. It accepts when the cited message is a user message in a
thread of the worker's project, the quote is word for word in it, and a PR
target still has the head of the relay. It does not read the wording of the
action or of the answer: on ACCEPT it prints the cited message, the later
user messages of the source thread, and the one issue or PR that the relay
can change, its target. The worker reads them.

The checks run in this order, and the first failure gives the reason:
direct-only, malformed, target unread, no head, stale, incomplete, other
project, not a user message, altered, no question. Target unread is any gh
failure, or gh output that is not the facts of the target. A head line for
an issue target is malformed too, after the read of the target.

The script reads the target with gh in the current checkout and changes
nothing. It prints the ACCEPT text, or one REFUSE line. Exit status: 0 for
ACCEPT, 1 for REFUSE, 2 for a usage error.

A brief names the copy of the lead's version folder, and a worker keeps it
after a plugin install (#742). So a copy in a version folder of a plugin
cache first looks for the newest installed copy: the highest version folder
of the same plugin that holds this script, as a file of that folder and not
a link out of it, and no .orphaned_at file, which Claude Code puts in each
replaced folder. A version is two or more numbers joined by dots. When that copy is newer, this copy
prints one line that names it and runs it in its place, with the same
arguments, also for --help. A copy outside a version folder, as in a
repository checkout, runs itself.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from dev_skills_lib.automode.limits import unique
from dev_skills_lib.relay import has_complete_text

PROCEDURE = """\
Procedure:
1. Save the relay message to a file.
2. Find the position of the start item: the question, or the user's message
   when the relay names no question. Use t3_thread_read with threadId,
   itemId, and maxCharsPerItem 20000. This read is not the page.
3. Read the source thread once with t3_thread_read: afterPosition = the
   start position minus 1, limit 100, and maxCharsPerItem 20000.
4. Save PAGE unchanged. If thread.projectId is absent, run t3_thread_read
   on the same thread and environment with limit 1 and no position or itemId.
   Save that result unchanged and pass it with --latest FILE.
5. Take your T3 project id from the projectId of t3_thread_list.
6. Run this script by the absolute path that your brief gives, from your
   repository checkout:
   python3 <absolute path> --relay FILE --project PROJECT_ID PAGE
7. On ACCEPT, read the cited message and the later user messages that it
   prints. When a later message changes the answer, or a condition in the
   words does not hold, ask the user. Otherwise do only that action, once.
   Change no issue or PR other than the target of the relay. Merge a PR
   only at the head that the script prints.
8. On REFUSE, ask the user in your own thread.
9. If a host gate, such as the auto-mode classifier, refuses the action
   after ACCEPT, do not repeat it in any form. Report the refusal in your
   own thread, ask the user there, and wait for the direct answer.
   Another relay is not a direct answer.

A relay carries the user's answer to any decision, in the user's own words.
The cited message can be one that the user typed, or one that another
session sent, such as a voice approval. For a step that the user or your
brief marks direct-only, pass --direct-only, or ask the user directly.

A limit approval of matt_automode.py ticket permit needs the question line.
It cites the message directly before the answer, in the same thread, which
shows the whole printed question, word for word, with the full head SHA.

Relay form, one field on each line:
  Approval relay
  action: <the action, in a few words>
  target: #<n> of the one issue or PR that the action changes, or none
  head: <full head SHA>; for a PR target
  thread: <threadId of the user's message>
  item: <itemId of the user's message>
  question: <itemId of the message that the user answered, in the thread of the user's message>; optional
  number: <the decision number that the user answered>; only with question
  quote: <the user's exact words>
"""

# Step 9 of PROCEDURE, printed again on ACCEPT, directly before the worker does the action.
HOST_REFUSAL = ("If a host gate, such as the auto-mode classifier, refuses the action after ACCEPT, do not repeat it "
                "in any form. Report the refusal in your own thread, ask the user there, and wait for the direct "
                "answer. Another relay is not a direct answer.")
FIELDS = ("action", "target", "head", "thread", "item", "question", "number", "quote")
REQUIRED = ("action", "target", "thread", "item", "quote")
FIRST_LINE = "Approval relay"
TARGET = re.compile(r"#(\d+)")
NO_TARGET = "none"
HEAD = re.compile(r"[0-9a-fA-F]{40}")
# A version folder of a plugin cache, and the file that marks a replaced one in Claude Code (#742).
VERSION = re.compile(r"\d+(?:\.\d+)+")
REPLACED = ".orphaned_at"
NEWEST_LINE = "The approval_relay.py of the newest installed copy runs in place of the one that you ran: {path}"


class Refusal(Exception):
    """The relay does not hold; `reason` is one of the reason words of the module docstring."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"REFUSE ({reason}): {detail} Ask the user in this thread for a direct answer.")
        self.reason = reason


class GhError(Exception):
    """gh failed or printed something other than the facts of the target."""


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


def form_problems(text: str) -> tuple[dict, list[str]]:
    """Return the fields of a relay, and each problem of form that needs no read of the target."""
    fields, problems = parse_relay(text)
    problems += [f"The relay has no {key} line." for key in REQUIRED
                 if key not in fields or (key != "quote" and not fields[key])]
    target = fields.get("target")
    if target and target != NO_TARGET and not TARGET.fullmatch(target):
        problems.append(f"Target {target!r} is neither #<n> nor {NO_TARGET}.")
    if "head" in fields and not HEAD.fullmatch(fields["head"]):
        problems.append("Head is not a full 40-character SHA.")
    elif "head" in fields and target == NO_TARGET:
        problems.append("A head line is only for a PR target.")
    if "number" in fields and not fields.get("question"):
        problems.append("Number needs a question line.")
    elif "number" in fields and not re.fullmatch(r"\d+", fields["number"]):
        problems.append("Number is not a decision number.")
    return fields, problems


def target_number(fields: dict) -> int | None:
    """Return the number of the target, or None for the target none."""
    target = TARGET.fullmatch(fields.get("target", ""))
    return int(target.group(1)) if target else None


# The thread.

def read_page(page: object, thread: str) -> list[dict]:
    """Return the items of one t3_thread_read result of the thread, sorted by position."""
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
    # One read holds each item once; two items with one itemId are no such read.
    if len({item["itemId"] for item in items}) != len(items):
        raise Refusal("incomplete", "The page holds an itemId twice.")
    return sorted(items, key=lambda item: item["position"])


def text_of(item: dict) -> str:
    text = item.get("text")
    return text if isinstance(text, str) else ""


def is_word_for_word(quote: str, text: str) -> bool:
    """Return whether the quote is in the text as whole words; a line break or space run matches any other."""
    words = quote.split()
    if not words:
        return False
    pattern = r"\s+".join(map(re.escape, words))
    # A quote that starts or ends with a letter or digit does not start or end in the middle of a word.
    start = r"(?<!\w)" if re.match(r"\w", words[0]) else ""
    end = r"(?!\w)" if re.search(r"\w$", words[-1]) else ""
    return re.search(start + pattern + end, text) is not None


def altered_quote_detail(quote: str, text: str) -> str:
    """Explain a refusal when only a skill prefix differs."""
    for match in re.finditer(r"(?<![\w/])([$/])([\w-]+:[\w-]+)", quote):
        prefix, name = match.groups()
        source = ("/" if prefix == "$" else "$") + name
        if source in text and is_word_for_word(quote[:match.start()] + source + quote[match.end():], text):
            return (f"Skill prefix mismatch. The quote uses {match[0]}. The source uses {source}. "
                    "Copy the exact source text.")
    return "The quote is empty, or it is not whole words of the user's message, word for word."


def message_lines(item: dict, bullet: str) -> list[str]:
    """Return the whole text of a message, under a line that names it."""
    note = " Cut off: read it with maxCharsPerItem 20000." if not has_complete_text(item) else ""
    lines = [f"{bullet}{item['itemId']} ({item.get('createdBy')}):{note}"]
    return lines + [f"    {line}" for line in text_of(item).splitlines() or [""]]


# The check.

def check(relay_text: str, page: object, project: str, facts: dict | None, direct_only: bool = False,
          latest: object = None) -> str:
    """Return the ACCEPT text for a relay, or raise Refusal with the first reason that fails.

    `page` is the one t3_thread_read result of the source thread. `facts` are the target facts that read_facts
    returns, or None when gh did not read them or the target is none.
    """
    if direct_only:
        raise Refusal("direct-only", "This step takes only the user's direct answer in this thread.")
    fields, problems = form_problems(relay_text)
    if problems:
        raise Refusal("malformed", problems[0])
    number = target_number(fields)
    if number is not None and facts is None:
        raise Refusal("target unread", f"gh did not read #{number}.")
    pr = number is not None and facts["pr"]
    head = fields.get("head", "").lower()
    if head and not pr:
        raise Refusal("malformed", f"#{number} is an issue: a head line is only for a PR target.")
    # Only the head shows a commit after the answer (#693).
    if pr and not head:
        raise Refusal("no head", f"A relay on PR #{number} needs the full head SHA.")
    if pr and str(facts["head"]).lower() != head:
        raise Refusal("stale", f"The head of #{number} is now {facts['head']}, not {head}.")

    items = read_page(page, fields["thread"])
    by_id = {item["itemId"]: item for item in items}
    user = by_id.get(fields["item"])
    question = by_id.get(fields["question"]) if fields.get("question") else None
    if user is None:
        raise Refusal("incomplete", f"The page does not hold the user's message {fields['item']}.")
    if fields.get("question") and question is None:
        raise Refusal("incomplete", f"The page does not hold the question {fields['question']}. Read the thread "
                                    "from its position.")
    for item in (user, question):
        if item is not None and not has_complete_text(item):
            raise Refusal("incomplete", f"Item {item['itemId']} is cut off. Read it with maxCharsPerItem 20000.")
    source = page["thread"]
    if "projectId" not in source and latest is None:
        raise Refusal("other project", "Missing --latest FILE from t3_thread_read of this thread with limit 1 "
                                       "and no position or itemId. Leave PAGE unchanged.")
    if page.get("hasMore") is not False or latest is not None:
        # T3 omits projectId on a partial forward page.
        if page.get("hasMore") is not True or "projectId" in source:
            raise Refusal("other project", "Use the original partial page without a projectId.")
        newest = read_page(latest, fields["thread"])
        if (latest.get("hasMore") is not False or len(newest) != 1 or newest[0]["position"] <= items[-1]["position"]
                or not newest[0]["itemId"].strip() or newest[0]["itemId"] in by_id):
            raise Refusal("incomplete", "Read the latest message with limit 1 and no position or itemId.")
        environments = set()
        link = r"\[.*\]\(t3-thread://v2/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/" + re.escape(fields["thread"]) + r"\)"
        for record in (source, latest["thread"]):
            value = record.get("link")
            match = isinstance(value, str) and value.count("t3-thread://") == 1 and re.fullmatch(link, value)
            if not match or record.get("environmentId", match[1]) != match[1]:
                raise Refusal("other project", "Missing or inconsistent T3 thread link.")
            environments.add(match[1])
        if len(environments) != 1:
            raise Refusal("other project", "The two T3 environments differ.")
        source = latest["thread"]
    if not project.strip() or source.get("projectId") != project:
        raise Refusal("other project", f"The thread must belong to project {project}.")
    # The user typed it, or another session sent it, such as a voice approval (#727); a reply of an agent is no
    # answer of the user.
    if user.get("type") != "user_message":
        raise Refusal("not a user message", f"Item {user['itemId']} is a {user.get('type')}, not a user message.")
    quote, text = fields["quote"], text_of(user)
    if not is_word_for_word(quote, text):
        raise Refusal("altered", altered_quote_detail(quote, text))
    if question is not None and (question.get("type") != "assistant_message"
                                 or question["position"] >= user["position"]):
        raise Refusal("no question", f"Item {question['itemId']} is no assistant message before the user's "
                                     "message.")

    # The check does not read the action, so the target is the one issue or PR that the relay can change (#727).
    if number is None:
        scope = "This relay changes no issue or PR."
    elif pr:
        scope = (f"This relay changes only PR #{number}, at head {head}. For a merge, run gh pr merge {number} "
                 f"--squash --match-head-commit {head}")
    else:
        scope = f"This relay changes only issue #{number}, and no PR."
    lines = [f"ACCEPT: {fields['action']} (the user's words: \"{fields['quote']}\").", scope,
             "The cited message:", *message_lines(user, "")]
    later = [item for item in items if item["position"] > user["position"] and item.get("type") == "user_message"]
    if later:
        lines.append(f"Later user messages in the source thread ({len(later)}):")
        for item in later:
            lines += message_lines(item, "- ")
    else:
        lines.append("Later user messages in the source thread: none on this page.")
    if page.get("hasMore") is not False:
        lines.append("The page does not reach the end of the thread: read the rest before you act.")
    lines.append("Read the cited message and the later user messages. When one changes the answer, or a condition "
                 "in the words does not hold, ask the user. Otherwise do only this action, once.")
    lines.append(HOST_REFUSAL)
    return "\n".join(lines)


def gh(*args: str) -> str:
    """Run gh with the arguments in the current checkout and return its output. Raise GhError when it fails."""
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise GhError(str(error)) from error
    if result.returncode:
        raise GhError(" ".join(result.stderr.split()) or f"gh {' '.join(args[:2])} exited {result.returncode}")
    return result.stdout


def is_number(value: object, number: int) -> bool:
    """Return whether a JSON value is the integer number; true is no number."""
    return type(value) is int and value == number


def read_facts(number: int) -> dict:
    """Read whether the target is a PR, and its head, with gh in the current checkout. Raise GhError when gh
    fails, or prints anything other than the issue or PR of that number."""
    try:
        issue = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/issues/{number}"))
        if not isinstance(issue, dict) or not is_number(issue.get("number"), number):
            raise GhError(f"gh printed no issue or PR #{number}")
        link = issue.get("pull_request", {})
        if not isinstance(link, dict):
            raise GhError(f"gh printed no valid pull_request field for #{number}")
        facts = {"pr": "pull_request" in issue, "head": None}
        if facts["pr"]:
            pull = json.loads(gh("api", f"repos/{{owner}}/{{repo}}/pulls/{number}"))
            head = pull.get("head") if isinstance(pull, dict) else None
            sha = head.get("sha") if isinstance(head, dict) else None
            if (not isinstance(pull, dict) or not is_number(pull.get("number"), number) or not isinstance(sha, str)
                    or not HEAD.fullmatch(sha)):
                raise GhError(f"gh printed no PR #{number} with a full head SHA")
            facts["head"] = sha.lower()
    except ValueError as error:
        raise GhError(f"unexpected gh output ({error})") from error
    return facts


def version_key(name: str) -> tuple[int, ...] | None:
    """Return the version of a folder name as numbers, so that 1.10.0 is above 1.9.0, or None for another name."""
    return tuple(int(part) for part in name.split(".")) if VERSION.fullmatch(name) else None


def newest_copy(path: str) -> str | None:
    """Return the newest installed copy of the script at `path` when it is newer than `path`, or None (#742).

    `path` is <plugin cache>/<version>/scripts/approval_relay.py. A candidate is the same file in another version
    folder of that plugin, without the replaced mark, that this process can read. Its real path must be that file
    itself: a link to a file outside the plugin cache, such as one in a Git work tree, is no candidate. Each step
    goes to a higher version, so a chain of copies ends.
    """
    root = os.path.dirname(os.path.dirname(path))
    best = version_key(os.path.basename(root))
    if best is None:
        return None
    parent, relative = os.path.dirname(root), os.path.relpath(path, root)
    try:
        names = os.listdir(parent)
    except OSError:
        return None
    real_parent = os.path.realpath(parent)
    newest = None
    for name in names:
        key = version_key(name)
        candidate = os.path.join(parent, name, relative)
        if (key is not None and key > best and os.path.isfile(candidate) and os.access(candidate, os.R_OK)
                and os.path.realpath(candidate) == os.path.join(real_parent, name, relative)
                and not os.path.lexists(os.path.join(parent, name, REPLACED))):
            newest, best = candidate, key
    return newest


def run_newest_copy() -> None:
    """Replace this process with the newest installed copy, with the same arguments, when it is newer (#742)."""
    newest = newest_copy(os.path.abspath(__file__))
    if newest is not None:
        print(NEWEST_LINE.format(path=newest), flush=True)
        os.execv(sys.executable, [sys.executable, newest, *sys.argv[1:]])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog=PROCEDURE,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--relay", required=True, metavar="FILE", help="the relay message, saved to a file")
    parser.add_argument("--project", required=True, metavar="PROJECT_ID", help="your own T3 project id")
    parser.add_argument("--direct-only", action="store_true",
                        help="the user or the brief marks the step direct-only: refuse")
    parser.add_argument("--latest", metavar="FILE", help="latest T3 read for a partial PAGE")
    parser.add_argument("page", metavar="PAGE", help="the one t3_thread_read result of the source thread, as JSON")
    args = parser.parse_args(argv)
    try:
        with open(args.relay, encoding="utf-8") as file:
            relay_text = file.read()
        with open(args.page, encoding="utf-8") as file:
            page = json.load(file, object_pairs_hook=unique)
        latest = json.loads(Path(args.latest).read_bytes(), object_pairs_hook=unique) if args.latest else None
    except (OSError, ValueError) as error:
        parser.error(str(error))
    try:
        facts = None
        fields, problems = form_problems(relay_text)
        number = target_number(fields)
        # A direct-only step and a malformed relay refuse before any read of GitHub.
        if number is not None and not problems and not args.direct_only:
            try:
                facts = read_facts(number)
            except GhError as error:
                raise Refusal("target unread", f"gh could not read #{number}: {error}.") from error
        print(check(relay_text, page, args.project, facts, args.direct_only, latest))
        return 0
    except Refusal as refusal:
        print(refusal)
        return 1


if __name__ == "__main__":
    run_newest_copy()
    sys.exit(main())
