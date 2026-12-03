#!/usr/bin/env python3
"""The automode hook: record an automode session, remind it after a compaction, and gate its merge (#754).

Claude Code runs this hook; Codex and Antigravity do not (issue #754, D77). It
reads the hook's JSON payload on stdin. It acts only in a session that has a
session record for an open automode run that the session owns, and it changes
nothing and exits 0 in each other session.

- Session record: when a shell call (Bash or Monitor) runs
  `python3 <script> init|status|pass|ticket|finish ...`, and the script is this
  hook's sibling matt_automode.py, the hook records the session ID with the Git
  working tree of the call. The record is a file named by the session ID in the
  state folder: MATT_AUTOMODE_STATE_DIR, or
  ${XDG_STATE_HOME:-~/.local/state}/dev-skills/matt-automode/sessions. Claude
  Code keeps the session ID after a compaction and a resume, so the record
  holds. The run state lists each session that the hook acted for. A run with
  an owner (a T3 thread) counts only when T3CODE_THREAD_ID is that owner.
- Reminder: SessionStart with the source compact or resume adds one line of
  context: the run is open, and the agent runs `status` before the next step.
- Verify run: when the verify skill starts, as a Skill tool call (PostToolUse)
  or a typed /verify (UserPromptExpansion), the hook stores a verify run in
  the run state: the time, HEAD, and the content of each file that differs
  from HEAD.
- Merge check: the guarded command is a merge, as `gh pr merge` in a shell
  call or the T3 merge tool. The hook reads the gate settings file
  .dev-skills/automode-gates.json at the default branch of origin. It blocks a
  merge of a PR that changes that file in every mode: the user merges such a
  PR. In observe mode, a failed verify check stores an observation and allows
  the merge; in enforce mode, it blocks the merge. matt_automode.verify_check
  decides the verify gate. The hook stores each merge check in the run state.
- Fail closed: in a recorded session, the hook blocks a merge that it cannot
  decide, in every mode: a command that names gh and a merge in another form
  than `gh pr merge [PR] --match-head-commit <40-hex SHA>` (a `gh api` merge,
  a wrapped or hidden command, a variable, another repository), a T3 merge
  with `stack`, `auto`, `environmentId`, another `repository`, or no 40-hex
  `expectedHeadSha`, a head commit that the local repository lacks, a default
  branch or a gate settings file that it cannot read, and an error of the
  hook. The agent cannot override a blocked merge.

A block exits 2 with the reason and the next step on stderr. An observation
prints PreToolUse JSON with additionalContext and no permission decision.
"""

from __future__ import annotations

import os
import re
import sys

SCRIPT_NAME = "matt_automode.py"
STATE_VARIABLE = "MATT_AUTOMODE_STATE_DIR"
THREAD_VARIABLE = "T3CODE_THREAD_ID"
SESSION_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
RECORD_DAYS = 30
SHELL_TOOLS = ("Bash", "Monitor")
MERGE_TOOL = "mcp__t3-code__pull_request_merge"
VERIFY = "verify"
STEPS = frozenset({"init", "status", "pass", "ticket", "finish"})
SHA = re.compile(r"[0-9a-f]{40}")
GH_WORD = re.compile(r"\bgh\b")
MERGE_WORD = re.compile(r"merge", re.IGNORECASE)
PR_MERGE_VALUES = frozenset({"--match-head-commit", "-R", "--repo", "-b", "--body", "-F", "--body-file",
                             "-t", "--subject", "-A", "--author-email"})
GITHUB_SLUG = re.compile(r"(?:github\.com[:/])?([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
ACCEPTED = ("The hook accepts `gh pr merge [<PR>] --match-head-commit <40-hex head SHA>` in a call of its own, and "
            "the T3 merge tool with a 40-hex expectedHeadSha and no stack, auto, environmentId, or other "
            "repository.")


class Unreadable(Exception):
    """A call that names a merge in a form that the hook cannot check."""


def state_dir() -> str:
    folder = os.environ.get(STATE_VARIABLE)
    if folder:
        return folder
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "dev-skills", "matt-automode", "sessions")


def sibling(name: str = SCRIPT_NAME) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


def session_id(payload: dict) -> str | None:
    value = payload.get("session_id")
    if (not isinstance(value, str) or not value or value.strip(".") == ""
            or not SESSION_CHARACTERS.issuperset(value)):
        return None
    return value


def payload_cwd(payload: dict) -> str | None:
    cwd = payload.get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None


def shell_command(payload: dict) -> str | None:
    arguments = payload.get("tool_input")
    command = arguments.get("command") if isinstance(arguments, dict) else None
    return command if isinstance(command, str) else None


# Session records.

def read_record(folder: str, session: str) -> dict | None:
    import json

    try:
        with open(os.path.join(folder, session), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    tops = record.get("tops") if isinstance(record, dict) else None
    if not isinstance(tops, list) or not all(isinstance(top, str) for top in tops):
        return None
    return record


def write_record(folder: str, session: str, top: str) -> None:
    """Add top to the session record, and delete records older than RECORD_DAYS."""
    import json
    import tempfile
    import time

    os.makedirs(folder, mode=0o700, exist_ok=True)
    record = read_record(folder, session) or {"session": session, "tops": []}
    if top not in record["tops"]:
        record["tops"].append(top)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=".record.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        os.replace(temporary, os.path.join(folder, session))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    oldest = time.time() - RECORD_DAYS * 24 * 60 * 60
    for entry in os.scandir(folder):
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat().st_mtime < oldest:
                os.unlink(entry.path)
        except OSError:
            pass


def record_session(payload: dict, folder: str, session: str) -> None:
    """Write the session record when the shell call runs a step of this hook's sibling step script."""
    import t3_project_lead_hook as lead

    command = shell_command(payload)
    if command is None:
        return
    script = os.path.realpath(sibling())
    for words, cwd in lead.command_list(command, payload_cwd(payload)) or []:
        if (len(words) >= 3 and None not in words[:3] and words[0] in ("python3", "python")
                and words[2] in STEPS and lead.resolve(words[1], cwd) == script):
            top = lead.git(cwd, "rev-parse", "--show-toplevel")
            if top:
                write_record(folder, session, os.path.realpath(top))
            return


def owned_run(automode, record: dict, session: str) -> tuple[str, dict] | None:
    """Return the planning folder and state of an open run of the record that the session owns.

    The hook adds the session to the run state when the run does not list it yet.
    """
    thread = os.environ.get(THREAD_VARIABLE, "").strip() or None
    for top in record["tops"]:
        if not os.path.isdir(top):
            continue
        folder = automode.find_run(top)
        if folder is None:
            continue
        state = automode.load(folder)
        if state.get("owner") and state["owner"] != thread:
            continue
        if session not in [entry.get("session") for entry in automode.records(state, "sessions")]:
            state = automode.add_record(folder, "sessions", {"time": automode.utc_now(), "session": session,
                                                             "host": "claude", "tree": top})
        return folder, state
    return None


# Merge calls.

def mentions_merge(text: str) -> bool:
    return bool(GH_WORD.search(text) and MERGE_WORD.search(text))


def origin_slug(cwd: str | None) -> str | None:
    import t3_project_lead_hook as lead

    match = GITHUB_SLUG.search(lead.git(cwd, "remote", "get-url", "origin")) if cwd else None
    return f"{match.group(1)}/{match.group(2)}".lower() if match else None


def same_repository(value: str, cwd: str | None) -> bool:
    """Return whether a --repo value or a PR URL names the repository of origin."""
    url = re.match(r"https?://github\.com/([\w.-]+)/([\w.-]+)/pull/\d+/?$", value)
    if url:
        named = f"{url.group(1)}/{url.group(2)}"
    else:
        named = value.split("github.com/", 1)[-1]
    slug = origin_slug(cwd)
    return slug is not None and named.lower().removesuffix(".git") == slug


def pr_merge(words: list[str], cwd: str | None) -> tuple[str | None, str] | None:
    """Return the PR selector and the pinned head of `gh pr merge` words, None for --disable-auto.

    Raise Unreadable for a merge that the hook cannot check.
    """
    shas, selector, repository, disable = [], None, None, False
    rest, index = words[3:], 0
    while index < len(rest):
        word = rest[index]
        name, value = (word.split("=", 1) + [None])[:2] if word.startswith("--") else (word, None)
        if word == "--":
            positional = rest[index + 1:]
            if len(positional) + (selector is not None) > 1:
                raise Unreadable("the merge names more than one PR")
            selector = positional[0] if positional else selector
            break
        if name in PR_MERGE_VALUES:
            if value is None:
                if index + 1 >= len(rest):
                    raise Unreadable(f"the option {name} has no value")
                index += 1
                value = rest[index]
            if name == "--match-head-commit":
                shas.append(value)
            elif name in ("-R", "--repo"):
                repository = value
        elif word.startswith("-R") and len(word) > 2:
            repository = word[2:]
        elif word == "--disable-auto":
            disable = True
        elif word.startswith("-"):
            pass
        elif selector is None:
            selector = word
        else:
            raise Unreadable("the merge names more than one PR")
        index += 1
    if disable:
        return None
    if len(shas) != 1 or not SHA.fullmatch(shas[0]):
        raise Unreadable("the merge has no single literal 40-character --match-head-commit SHA")
    if repository is not None and not same_repository(repository, cwd):
        raise Unreadable(f"the merge names the repository {repository}, and the hook checks only the "
                         "repository of origin")
    if selector is not None and re.match(r"https?://", selector):
        if not same_repository(selector, cwd):
            raise Unreadable(f"the merge names {selector}, and the hook checks only PRs of the repository of origin")
        selector = selector.rstrip("/").rsplit("/", 1)[-1]
    return selector, shas[0]


def shell_merges(command: str, cwd: str | None) -> list[tuple[str | None, str]]:
    """Return the PR selector and pinned head of each merge in a shell command; raise Unreadable."""
    import t3_project_lead_hook as lead

    if not mentions_merge(command):
        return []
    commands = lead.command_list(command, cwd)
    if commands is None:
        raise Unreadable("the hook cannot read this command as plain words (a substitution, a subshell, a "
                         "here-document, or a command such as eval)")
    merges = []
    for words, word_cwd in commands:
        if None in words:
            raise Unreadable("a word of the command has a value that the hook cannot know, such as an unset "
                             "variable or a glob")
        if os.path.basename(words[0]) == "gh":
            if words[1:3] == ["pr", "merge"]:
                merge = pr_merge(words, word_cwd if word_cwd else cwd)
                if merge:
                    merges.append(merge)
            elif words[1:2] != ["pr"] and any(MERGE_WORD.search(word) for word in words[1:]):
                raise Unreadable(f"`gh {words[1] if len(words) > 1 else ''}` names a merge in a form that the "
                                 "hook cannot check")
        elif mentions_merge(" ".join(words)):
            raise Unreadable(f"`{words[0]}` runs a command that names gh and a merge")
    return merges


def tool_merge(arguments: object) -> tuple[str | None, str]:
    """Return the PR number and the expected head of a call of the T3 merge tool; raise Unreadable."""
    if not isinstance(arguments, dict):
        raise Unreadable("the merge tool call has no arguments")
    for name in ("stack", "auto"):
        if arguments.get(name):
            raise Unreadable(f"a T3 merge with {name} merges commits that the hook cannot check")
    if arguments.get("environmentId"):
        raise Unreadable("a T3 merge on another environment cannot be checked here")
    head = arguments.get("expectedHeadSha")
    if not isinstance(head, str) or not SHA.fullmatch(head):
        raise Unreadable("the T3 merge has no 40-character expectedHeadSha")
    number = arguments.get("number")
    return (str(number) if number is not None else None), head


# Checks.

def block(reason: str, next_step: str) -> int:
    print(f"matt-automode hook: blocked the merge: {reason}.", file=sys.stderr)
    print(f"Next: {next_step}", file=sys.stderr)
    print("The agent cannot override a blocked merge, and a merge in another form gets the same check.",
          file=sys.stderr)
    return 2


def store_check(automode, folder: str, session: str, pr: str | None, head: str | None, decision: str,
                gate: str, mode: str | None, text: str) -> None:
    automode.add_record(folder, "merge_checks", {"time": automode.utc_now(), "session": session, "pr": pr,
                                                 "head": head, "decision": decision, "gate": gate,
                                                 "mode": mode, "text": text})


def check_merges(automode, folder: str, state: dict, session: str, merges, top: str) -> int:
    """Check each merge of the call; return the exit status of the hook."""
    import json

    phase_gate = automode.phase_gate
    default = phase_gate.default_ref(top)
    modes, _ = automode.gate_modes(top, default)
    notes = []
    for pr, head in merges:
        try:
            automode.gate_git(top, "cat-file", "-e", f"{head}^{{commit}}")
        except phase_gate.CannotDecide:
            raise phase_gate.CannotDecide(f"the head commit {head} is not in the local repository") from None
        if automode.SETTINGS_FILE in automode.changed_files(top, default, head):
            text = f"the PR changes the gate settings file {automode.SETTINGS_FILE}"
            store_check(automode, folder, session, pr, head, "blocked", "settings", None, text)
            return block(text, "leave this merge to the user, and report the PR as waiting for the user's merge")
        mode = modes["verify"]
        if mode == "off":
            store_check(automode, folder, session, pr, head, "passed", "verify", mode, "the verify gate is off")
            continue
        passed, text = automode.verify_check(top, default, head, state)
        if passed:
            store_check(automode, folder, session, pr, head, "passed", "verify", mode, text)
        elif mode == "observe":
            store_check(automode, folder, session, pr, head, "observed", "verify", mode, text)
            notes.append(f"The verify gate of matt-automode is in observe mode, so this merge goes through. In "
                         f"enforce mode it would block the merge of {head}: {text}. The run state records "
                         "this observation; report it in the final report.")
        else:
            store_check(automode, folder, session, pr, head, "blocked", "verify", mode, text)
            return block(f"the verify gate failed for {head}: {text}",
                         "run the project's verify skill on the content that you merge, commit and push any "
                         "change, then merge again with the new head SHA")
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "additionalContext": " ".join(notes)}}))
    return 0


def handle(automode, payload: dict, event: str, tool: object, session: str, run: tuple[str, dict],
           merges) -> int:
    folder, state = run
    if event == "SessionStart":
        import json

        text = (f"An automode run is open: {state.get('slug')}, in {folder}. Before the next step, run: "
                f'python3 "{sibling()}" status, and follow its Next: line.')
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
        return 0
    cwd = payload_cwd(payload)
    if event in ("PostToolUse", "UserPromptExpansion"):
        if cwd:
            top = automode.working_tree(cwd)
            automode.add_record(folder, "verify_runs", automode.verify_run(top, session))
        return 0
    if merges:
        if cwd is None:
            raise Unreadable("the call has no absolute working folder")
        return check_merges(automode, folder, state, session, merges, automode.working_tree(cwd))
    return 0


def verify_started(payload: dict, event: object, tool: object) -> bool:
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        failed = isinstance(response, dict) and response.get("success") is False
        return isinstance(arguments, dict) and arguments.get("skill") == VERIFY and not failed
    return event == "UserPromptExpansion" and payload.get("command_name") == VERIFY


def main() -> int:
    try:
        raw = sys.stdin.read()
        folder = state_dir()
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        # Fast path, with no JSON import: a session with a record has its ID in the payload.
        if SCRIPT_NAME not in raw and not any(name in raw for name in names if not name.startswith(".")):
            return 0
        import json

        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        session = session_id(payload)
        if session is None:
            return 0
        event, tool = payload.get("hook_event_name"), payload.get("tool_name")
        if event == "PreToolUse" and tool in SHELL_TOOLS and SCRIPT_NAME in raw:
            try:
                record_session(payload, folder, session)
            except Exception:
                pass
        record = read_record(folder, session)
        if record is None:
            return 0
        command = shell_command(payload) if tool in SHELL_TOOLS else None
        merge_call = event == "PreToolUse" and (tool == MERGE_TOOL or (command is not None
                                                                      and mentions_merge(command)))
        relevant = (merge_call or event == "SessionStart" and payload.get("source") in ("compact", "resume")
                    or verify_started(payload, event, tool))
        if not relevant:
            return 0
    except Exception:
        return 0
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import matt_automode as automode

        merges, unreadable = None, None
        if merge_call:
            try:
                if tool == MERGE_TOOL:
                    merges = [tool_merge(payload.get("tool_input"))]
                else:
                    merges = shell_merges(command, payload_cwd(payload))
            except Unreadable as error:
                unreadable = str(error)
            if not merges and unreadable is None:
                return 0
        run = owned_run(automode, record, session)
        if run is None:
            return 0
        if unreadable is not None:
            store_check(automode, run[0], session, None, None, "blocked", "read", None, unreadable)
            return block(unreadable, ACCEPTED + " Run the merge in that form")
        try:
            return handle(automode, payload, event, tool, session, run, merges)
        except Exception as error:
            if merge_call:
                text = f"the hook cannot check this merge: {type(error).__name__}: {error}"
                try:
                    store_check(automode, run[0], session, None, None, "blocked", "error", None, text)
                except Exception:
                    pass
            raise
    except Exception as error:
        if merge_call:
            return block(f"the hook cannot check this merge: {type(error).__name__}: {error}",
                         "fix the cause, then merge again; when the cause is outside the run, report it to the user")
        return 0


if __name__ == "__main__":
    sys.exit(main())
