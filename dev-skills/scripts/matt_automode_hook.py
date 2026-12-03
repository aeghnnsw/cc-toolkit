#!/usr/bin/env python3
"""The automode hook: record the session of an automode run, remind it after a compaction, and gate its merge (#754).

Claude Code runs this hook; Codex and Antigravity do not (issue #754;
Antigravity stays off until #746). It reads the hook's JSON payload on stdin.
It acts only in a session that has a session record for an open automode run
that the session owns, and it changes nothing and exits 0 in each other
session.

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
  .dev-skills/automode-gates.json at the default branch of origin, in the work
  tree of the merge. It blocks a merge of a PR that changes that file in every
  mode: the user merges such a PR. In observe mode, a failed verify check
  stores an observation and allows the merge; in enforce mode, it blocks the
  merge. matt_automode.verify_check decides the verify gate. The hook stores
  each merge check in the run state.
- Accept rule: the hook reads a shell call that names gh with exact forms.
  It accepts `gh pr merge [<PR>] --match-head-commit <40-hex SHA>` with the
  known options of gh pr merge, each as a word of its own, the SHA as a
  literal after the option, no GH_REPO or GH_HOST, a known folder (no cd
  before it), and origin as the repository. It allows the gh calls that
  cannot merge: `gh pr <subcommand>` with a known subcommand other than
  merge, `gh api` reads, `gh api` writes that name no merge and read no file,
  and the other gh commands, which must name no merge when they can run a
  merge. It accepts the T3 merge tool with a 40-hex expectedHeadSha, an
  integer number or none, origin or no repository, and no stack, auto,
  environmentId, or other key.
- Fail closed: in a recorded session, the hook blocks each other call that
  may merge, in every mode: an unknown gh command (an alias or an extension),
  a gh call through another command, a command that the hook cannot read as
  plain words and that names gh in a form that may merge, a gh word that the
  hook finds in no command (after exec, in a comment, or in a redirect), a
  head commit that the local repository lacks, a default branch, a gate
  settings file, or a session record that it cannot read, and an error of
  the hook. The agent cannot override a blocked merge.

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
QUOTES = str.maketrans("", "", "'\"\\")
GH_NAME = re.compile(r"(?<![\w.-])gh(?![\w.-])")
GH_CALL = re.compile(r"(?<![\w.-])gh[ \t]+([^\s;&|()`]+)(?:[ \t]+([^\s;&|()`]+))?")
COMMAND_START = re.compile(r"(?:^|[;&|(`\n]|\$\()[ \t]*$")
MERGE_WORD = re.compile(r"merge", re.IGNORECASE)
WRAPPER_SHELLS = frozenset({"bash", "sh", "zsh"})
# gh pr subcommands that cannot merge a PR.
PR_SAFE = frozenset({"checkout", "checks", "close", "comment", "create", "diff", "edit", "list", "lock", "ready",
                     "reopen", "revert", "review", "status", "unlock", "update-branch", "view"})
# gh commands that cannot merge a PR, and gh commands that can run one, as a workflow or an alias.
NO_MERGE_TOPS = frozenset({"--help", "--version", "-h", "attestation", "auth", "browse", "cache", "codespace",
                           "completion", "config", "gist", "gpg-key", "help", "issue", "label", "org", "project",
                           "release", "ruleset", "search", "secret", "ssh-key", "status", "variable", "version"})
RUN_TOPS = frozenset({"agent-task", "alias", "copilot", "extension", "preview", "repo", "run", "workflow"})
KNOWN_TOPS = NO_MERGE_TOPS | RUN_TOPS | {"api", "pr"}
MERGE_VALUES = frozenset({"--match-head-commit", "-R", "--repo", "-b", "--body", "-F", "--body-file", "-t",
                          "--subject", "-A", "--author-email"})
MERGE_FLAGS = frozenset({"--admin", "--auto", "-d", "--delete-branch", "--disable-auto", "-m", "--merge", "-r",
                         "--rebase", "-s", "--squash"})
GH_VARIABLES = ("GH_REPO", "GH_HOST")
T3_KEYS = frozenset({"expectedHeadSha", "method", "number", "repository", "stack", "auto", "environmentId"})
REPO_FORM = re.compile(r"(?:(?:https?://)?(?:www\.)?github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?", re.IGNORECASE)
PR_URL = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)/?", re.IGNORECASE)
ORIGIN_FORM = re.compile(r"(?:https?://(?:[^@/\s]+@)?(?:www\.)?github\.com/|(?:ssh://)?git@github\.com[:/])"
                         r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?", re.IGNORECASE)
ACCEPTED = ("The hook accepts `gh pr merge [<PR>] --match-head-commit <40-hex head SHA>` in a call of its own, "
            "with the known options of gh pr merge, each as a word of its own, in the folder of the work tree, "
            "and the T3 merge tool with a 40-hex expectedHeadSha and no stack, auto, environmentId, or other "
            "repository.")


class Unreadable(Exception):
    """A call that may merge in a form that the hook cannot check."""


def state_dir() -> str:
    folder = os.environ.get(STATE_VARIABLE)
    if folder:
        return folder
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "dev-skills", "matt-automode", "sessions")


def sibling() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT_NAME)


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


# Merge calls. A merge is (PR selector or None, pinned head SHA, folder of the merge).

def may_name_gh(command: str) -> bool:
    """Return whether a shell command can name gh: as a word after quote removal, or through an expansion."""
    return bool(GH_NAME.search(command.translate(QUOTES))) or "$" in command or "`" in command


def origin_slug(cwd: str) -> str | None:
    import t3_project_lead_hook as lead

    match = ORIGIN_FORM.fullmatch(lead.git(cwd, "remote", "get-url", "origin"))
    return f"{match.group(1)}/{match.group(2)}".lower() if match else None


def same_repository(value: str, cwd: str) -> bool:
    """Return whether a --repo value, a repository name, or a PR URL names the GitHub repository of origin."""
    match = PR_URL.fullmatch(value) or REPO_FORM.fullmatch(value)
    slug = origin_slug(cwd)
    return bool(match) and slug is not None and f"{match.group(1)}/{match.group(2)}".lower() == slug


def text_check(text: str) -> None:
    """Raise Unreadable when text, which the hook reads as data or cannot parse, may hold a merge.

    The text may hold a merge when it names gh and a merge, a `gh pr` call with
    a subcommand that is not in PR_SAFE, a `gh api` call that reads a file, or,
    at the start of a command, an unknown gh command.
    """
    if not GH_NAME.search(text):
        return
    if MERGE_WORD.search(text):
        raise Unreadable("the command names gh and a merge in a form that the hook cannot read")
    for match in GH_CALL.finditer(text):
        top, sub = match.group(1), match.group(2)
        segment = re.split(r"[;&|\n]", text[match.start():], maxsplit=1)[0]
        if top == "pr" and sub is not None and sub not in PR_SAFE:
            raise Unreadable(f"the command holds `gh pr {sub}`, a form that the hook cannot read")
        if top == "api" and ("@" in segment or "--input" in segment):
            raise Unreadable("the command holds a `gh api` call that reads its request from a file")
        if top not in KNOWN_TOPS and COMMAND_START.search(text[:match.start()]):
            raise Unreadable(f"`gh {top}` is not a known gh command, so it can be an alias or an extension "
                             "that merges")


def pr_merge(words: list[str], cwd: str | None, command: str) -> tuple[str | None, str, str] | None:
    """Return the merge of `gh pr merge` words, or None for --disable-auto and --help; raise Unreadable."""
    import t3_project_lead_hook as lead

    shas, selector, repository, disable = [], None, None, False
    rest, index = words[3:], 0
    while index < len(rest):
        word = rest[index]
        index += 1
        if word == "--":
            positional = rest[index:]
            if len(positional) + (selector is not None) > 1:
                raise Unreadable("the merge names more than one PR")
            selector = positional[0] if positional else selector
            break
        if word in ("-h", "--help"):
            return None
        name, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if name in MERGE_VALUES:
            if not equals:
                if index >= len(rest):
                    raise Unreadable(f"the option {name} has no value")
                value = rest[index]
                index += 1
            if name == "--match-head-commit":
                shas.append(value)
            elif name in ("-R", "--repo"):
                repository = value
        elif word in MERGE_FLAGS:
            disable = disable or word == "--disable-auto"
        elif word.startswith("-"):
            raise Unreadable(f"`{word}` is not an option of gh pr merge in the form that the hook reads; give "
                             "each option as a word of its own")
        elif selector is None:
            selector = word
        else:
            raise Unreadable("the merge names more than one PR")
    if disable:
        return None
    if len(shas) != 1 or not SHA.fullmatch(shas[0]):
        raise Unreadable("the merge has no single 40-character --match-head-commit SHA in lowercase")
    if not re.search(r"--match-head-commit(?:=|[ \t]+)(['\"]?)" + shas[0] + r"\1(?![0-9A-Za-z])", command):
        raise Unreadable("the --match-head-commit SHA is not a literal in the command, such as a variable")
    named = [variable for variable in GH_VARIABLES if variable in command or os.environ.get(variable)]
    if named:
        raise Unreadable(f"{' and '.join(named)} can make gh merge a PR of another repository")
    if cwd is None:
        raise Unreadable("the hook cannot tell the folder of the merge, such as after cd")
    if repository is not None:
        if not same_repository(repository, cwd):
            raise Unreadable(f"the merge names the repository {repository}, and the hook checks only the "
                             "GitHub repository of origin")
    elif lead.git(cwd, "remote").split() != ["origin"] and lead.git(
            cwd, "config", "--get", "remote.origin.gh-resolved") != "base":
        raise Unreadable("the work tree has a remote other than origin, so gh can merge a PR of another "
                         "repository; add --repo with the repository of origin")
    if selector is not None and ":" in selector:
        url = PR_URL.fullmatch(selector)
        if url is None or not same_repository(selector, cwd):
            raise Unreadable(f"the merge names {selector}, and the hook checks only the PRs of the GitHub "
                             "repository of origin")
        selector = url.group(3)
    return selector, shas[0], cwd


def api_call(words: list[str]) -> None:
    """Raise Unreadable for a `gh api` write that names a merge or reads its request from a file."""
    method, write, files = None, False, False
    rest, index = words[2:], 0
    while index < len(rest):
        word = rest[index]
        index += 1
        name, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if name in ("-X", "--method", "-f", "--raw-field", "-F", "--field") and not equals:
            value = rest[index] if index < len(rest) else ""
            index += 1
        elif word.startswith(("-X", "-f", "-F")) and len(word) > 2 and not word.startswith("--"):
            name, value = word[:2], word[2:]
        if name in ("-X", "--method"):
            method = value.upper()
        elif name in ("-f", "--raw-field", "-F", "--field"):
            write = True
            files = files or (name in ("-F", "--field") and "=@" in value)
        elif name == "--input":
            write = files = True
    if method == "GET" or method is None and not write:
        return
    if files:
        raise Unreadable("the `gh api` write reads its request from a file, which the hook cannot read")
    if any(MERGE_WORD.search(word) for word in words[2:]):
        raise Unreadable("the `gh api` write names a merge; merge with gh pr merge")


def gh_call(words: list[str], cwd: str | None, command: str, wrapper: str | None = None):
    """Check the words of one gh call; return its merge or None; raise Unreadable."""
    top = words[1] if len(words) > 1 else None
    if top is None:
        return None
    if top == "pr":
        sub = words[2] if len(words) > 2 else None
        if sub == "merge":
            merge = pr_merge(words, cwd, command)
            if merge is not None and wrapper is not None:
                raise Unreadable(f"the merge runs through `{wrapper}`, which the hook cannot check")
            return merge
        if sub is None or sub in PR_SAFE:
            return None
        raise Unreadable(f"`gh pr {sub}` is not a form that the hook reads; it reads `gh pr <subcommand>` with "
                         "the subcommand as the third word")
    if top == "api":
        api_call(words)
        return None
    if top in NO_MERGE_TOPS:
        return None
    if top in RUN_TOPS:
        if any(MERGE_WORD.search(word) for word in words[2:]):
            raise Unreadable(f"`gh {top}` names a merge in a form that the hook cannot check")
        return None
    raise Unreadable(f"`gh {top}` is not a known gh command, so it can be an alias or an extension that merges")


def shell_merges(command: str, cwd: str | None, wrapper: str | None = None) -> list[tuple[str | None, str, str]]:
    """Return each merge of a shell command; raise Unreadable for a call that may merge and that the hook cannot read."""
    import t3_project_lead_hook as lead

    if not may_name_gh(command):
        return []
    text = command.translate(QUOTES)
    commands = lead.command_list(command, cwd)
    if commands is None:
        text_check(text)
        return []
    merges, seen = [], 0
    for words, word_cwd in commands:
        known = [word for word in words if word is not None]
        seen += sum(len(GH_NAME.findall(word)) for word in known)
        if None in words:
            joined = " ".join(known)
            if (words[0] is None or os.path.basename(words[0]) == "gh" or GH_NAME.search(joined)
                    or MERGE_WORD.search(joined) and GH_NAME.search(text)):
                raise Unreadable("a word of the command has a value that the hook cannot know, such as an unset "
                                 "variable, a glob, or ANSI-C quoting")
            continue
        if os.path.basename(words[0]) == "gh":
            merge = gh_call(words, word_cwd, command, wrapper)
            if merge is not None:
                merges.append(merge)
            continue
        if words[0] in WRAPPER_SHELLS and len(words) == 3 and words[1] in ("-c", "-lc"):
            if shell_merges(words[2], word_cwd, wrapper=words[0]):
                raise Unreadable(f"the merge runs through `{words[0]}`, which the hook cannot check")
            continue
        for index, word in enumerate(words[1:], 1):
            if os.path.basename(word) == "gh":
                gh_call(words[index:], word_cwd, command, wrapper=words[0])
                break
            text_check(word)
    if seen < len(GH_NAME.findall(text)):
        raise Unreadable("the hook finds a gh word in no command of this call, such as after exec or exit, in a "
                         "comment, or in a redirect")
    return merges


def tool_merge(arguments: object, cwd: str | None) -> tuple[str | None, str, str]:
    """Return the merge of a call of the T3 merge tool; raise Unreadable."""
    if not isinstance(arguments, dict):
        raise Unreadable("the merge tool call has no arguments")
    unknown = sorted(set(arguments) - T3_KEYS)
    if unknown:
        raise Unreadable(f"the T3 merge has the argument {', '.join(unknown)}, which the hook does not read")
    for name in ("stack", "auto"):
        if arguments.get(name):
            raise Unreadable(f"a T3 merge with {name} merges commits that the hook cannot check")
    if arguments.get("environmentId"):
        raise Unreadable("a T3 merge on another environment cannot be checked here")
    head = arguments.get("expectedHeadSha")
    if not isinstance(head, str) or not SHA.fullmatch(head):
        raise Unreadable("the T3 merge has no 40-character expectedHeadSha in lowercase")
    number = arguments.get("number")
    if number is not None and (type(number) is not int or number < 1):
        raise Unreadable("the T3 merge has a number that is not a positive integer")
    if cwd is None:
        raise Unreadable("the call has no absolute working folder")
    repository = arguments.get("repository")
    if repository not in (None, "") and not (isinstance(repository, str) and same_repository(repository, cwd)):
        raise Unreadable(f"the T3 merge names the repository {repository}, and the hook checks only the GitHub "
                         "repository of origin")
    return (str(number) if number is not None else None), head, cwd


def call_merges(payload: dict, tool: object, command: str | None) -> list:
    """Return the merges of a merge call; raise Unreadable."""
    if tool == MERGE_TOOL:
        return [tool_merge(payload.get("tool_input"), payload_cwd(payload))]
    return shell_merges(command, payload_cwd(payload))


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


def check_merges(automode, folder: str, state: dict, session: str, merges) -> int:
    """Check each merge of the call, in the work tree of its folder; return the exit status of the hook."""
    import json

    phase_gate = automode.phase_gate
    notes = []
    for pr, head, cwd in merges:
        top = automode.working_tree(cwd)
        default = phase_gate.default_ref(top)
        modes, _ = automode.gate_modes(top, default)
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


def handle(automode, payload: dict, event: str, session: str, run: tuple[str, dict], merges) -> int:
    folder, state = run
    if event == "SessionStart":
        import json

        text = (f"An automode run is open: {state.get('slug')}, in {folder}. Before the next step, run: "
                f'python3 "{sibling()}" status, and follow its Next: line.')
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
        return 0
    if event in ("PostToolUse", "UserPromptExpansion"):
        cwd = payload_cwd(payload)
        if cwd:
            top = automode.working_tree(cwd)
            automode.add_record(folder, "verify_runs", automode.verify_run(top, session))
        return 0
    if merges:
        return check_merges(automode, folder, state, session, merges)
    return 0


def verify_started(payload: dict, event: object, tool: object) -> bool:
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        failed = isinstance(response, dict) and response.get("success") is False
        return isinstance(arguments, dict) and arguments.get("skill") == VERIFY and not failed
    return event == "UserPromptExpansion" and payload.get("command_name") == VERIFY


def main() -> int:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
        command = shell_command(payload) if tool in SHELL_TOOLS else None
        merge_call = event == "PreToolUse" and (tool == MERGE_TOOL or (command is not None
                                                                      and may_name_gh(command)))
        if record is None:
            path = os.path.join(folder, session)
            if not (merge_call and os.path.lexists(path)):
                return 0
            try:
                if not call_merges(payload, tool, command):
                    return 0
            except Exception:
                pass
            return block(f"the session record {path} cannot be read",
                         "report the file to the user; the user checks it or removes it")
        relevant = (merge_call or event == "SessionStart" and payload.get("source") in ("compact", "resume")
                    or verify_started(payload, event, tool))
        if not relevant:
            return 0
    except Exception:
        return 0
    try:
        merges, unreadable = None, None
        if merge_call:
            try:
                merges = call_merges(payload, tool, command)
            except Unreadable as error:
                unreadable = str(error)
            if not merges and unreadable is None:
                return 0
        import matt_automode as automode

        run = owned_run(automode, record, session)
        if run is None:
            return 0
        if unreadable is not None:
            store_check(automode, run[0], session, None, None, "blocked", "read", None, unreadable)
            return block(unreadable, ACCEPTED + " Run the merge in that form")
        try:
            return handle(automode, payload, event, session, run, merges)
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
