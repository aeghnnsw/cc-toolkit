#!/usr/bin/env python3
"""The automode hook: point a session that loads matt-automode to its run, and record, remind, and gate the run.

Claude Code runs this hook; Codex and Antigravity do not. It reads the hook's
JSON payload on stdin. Its gates and its reminder act only in a session that
has a session record for an open automode run that the session owns; in each
other session, it blocks nothing and exits 0.

- Skill load: a Skill tool call or a typed command of matt-automode gets one
  line of context with the init or status command of the sibling step script,
  in each session.
- Session record: a shell call that runs `init`, `status`, `pass`, `ticket`,
  or `finish` of the sibling matt_automode.py records the session with the Git
  working tree of the call, in MATT_AUTOMODE_STATE_DIR or
  ${XDG_STATE_HOME:-~/.local/state}/dev-skills/matt-automode/sessions. The
  hook adds the session to each open run of the record that it owns.
- Reminder: SessionStart after a compaction or a resume adds one line of
  context that names the open run.
- Verify run: a start of the project's verify skill stores a verify run.
- Merge check: a merge, as `gh pr merge` in a shell call or the T3 merge
  tool, needs an up-to-date default branch, no change to the gate settings
  file, and a head whose checks passed or that has no check, in every mode.
  The merge-permit and verify gates follow their gate mode. The hook accepts
  a merge only in the exact forms of ACCEPTED, and passes the gh calls that
  cannot merge. It blocks each other call that may merge, and each merge
  that it cannot check. A block exits 2 with the reason and the next step on
  stderr; an observation prints PreToolUse JSON with additionalContext.

ADR 0015 and ADR 0016 record each rule and its reason.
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
# The names of the matt-automode skill in a Skill tool call and in a typed skill command (#767), exactly.
SKILL_NAMES = frozenset({"matt-automode", "dev-skills:matt-automode"})
SKILL_WORD = "matt-automode"
PROJECT_SOURCE = "projectSettings"
SKILL_FILE = os.path.join(".claude", "skills", VERIFY, "SKILL.md")
PERSONAL_SKILLS = (os.path.join("skills", VERIFY, "SKILL.md"), os.path.join("commands", VERIFY + ".md"))
STEPS = frozenset({"init", "status", "pass", "ticket", "finish"})
# QUOTES, GH_NAME, and may_name_gh have copies in dev_skills_lib/automode/call_text.py. The hook decides that a
# call may merge before it imports a module, so that a missing module blocks a merge call and passes the others.
QUOTES = str.maketrans("", "", "'\"\\")
GH_NAME = re.compile(r"(?<![\w.-])gh(?![\w.-])")
ACCEPTED = ("The hook accepts `gh pr merge [<PR>] --match-head-commit <40-hex head SHA>` in a call of its own, "
            "with the known options of gh pr merge, each as a word of its own, in the folder of the work tree, "
            "and the T3 merge tool with a 40-hex expectedHeadSha and no stack, auto, environmentId, or other "
            "repository.")
WAY_OUT = ("if this call does not merge, write the text that names gh to a file and give the file, as in "
           "`git commit -F <file>` or `gh pr create --body-file <file>`, or split the call into plain commands. "
           "If it merges, use the form that the hook reads. " + ACCEPTED)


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


def record_exists(path: str) -> bool:
    """Return whether a session record file exists; True when the hook cannot tell."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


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


def record_session(payload: dict, folder: str, session: str) -> bool:
    """Write the session record when the shell call runs a step of this hook's sibling step script.

    Return whether the call runs a step.
    """
    from dev_skills_lib import shellwords
    import t3_project_lead_hook as lead

    command = shell_command(payload)
    if command is None:
        return False
    script = os.path.realpath(sibling())
    for words, cwd in shellwords.command_list(command, payload_cwd(payload)) or []:
        if (len(words) >= 3 and None not in words[:3] and words[0] in ("python3", "python")
                and words[2] in STEPS and lead.resolve(words[1], cwd) == script):
            top = lead.git_top(cwd)
            if top:
                write_record(folder, session, os.path.realpath(top))
            return True
    return False


def owned_runs(automode, record: dict, session: str) -> list[tuple[str, dict, str]]:
    """Return the planning folder, state, and work tree of each open run of the record that the session owns.

    The hook adds the session to each run state that does not list it yet.
    """
    thread = os.environ.get(THREAD_VARIABLE, "").strip() or None
    runs = []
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
        runs.append((folder, state, top))
    return runs


def runs_of(runs: list, top: str) -> list:
    """Return the runs of the work tree top: the one run, or the runs whose tree or ticket work tree is top."""
    if len(runs) == 1:
        return runs
    real = os.path.realpath(top)
    return [run for run in runs
            if real == os.path.realpath(run[2])
            or real in {os.path.realpath(ticket["worktree"]) for ticket in run[1]["tickets"]
                        if ticket.get("worktree")}]


def call_runs(automode, runs: list, cwd: str | None) -> list:
    """Return the runs of the work tree of cwd, or each run when the hook cannot tell."""
    try:
        return (runs_of(runs, automode.working_tree(cwd)) if cwd else []) or runs
    except Exception:
        return runs


# Merge calls. A merge is (PR selector or None, pinned head SHA, folder of the merge).

def may_name_gh(command: str) -> bool:
    """Return whether a shell command can name gh: as a word after quote removal, or through an expansion."""
    return bool(GH_NAME.search(command.translate(QUOTES))) or "$" in command or "`" in command


def call_merges(payload: dict, tool: object, command: str | None) -> list:
    """Return the merges of a merge call; raise Unreadable of dev_skills_lib.automode.call_text."""
    from dev_skills_lib.automode import merge_check

    if tool == MERGE_TOOL:
        return [merge_check.tool_merge(payload.get("tool_input"), payload_cwd(payload))]
    return merge_check.shell_merges(command, payload_cwd(payload))


# Checks.

def block(reason: str, next_step: str) -> int:
    print(f"matt-automode hook: blocked the merge: {reason}.", file=sys.stderr)
    print(f"Next: {next_step}", file=sys.stderr)
    print("The agent cannot override a blocked merge, and a merge in another form gets the same check.",
          file=sys.stderr)
    return 2


def block_call(reason: str) -> int:
    """Block a call that may merge and that the hook cannot read."""
    print(f"matt-automode hook: blocked this call, because it may merge: {reason}.", file=sys.stderr)
    print(f"Next: {WAY_OUT}", file=sys.stderr)
    print("The agent cannot override this block, and a merge in another form gets the same check.", file=sys.stderr)
    return 2


def store_check(automode, folder: str, session: str, pr: str | None, head: str | None, decision: str,
                gate: str, mode: str | None, text: str) -> None:
    automode.add_record(folder, "merge_checks", {"time": automode.utc_now(), "session": session, "pr": pr,
                                                 "head": head, "decision": decision, "gate": gate,
                                                 "mode": mode, "text": text})


def verify_skill_name(payload: dict, event: object, tool: object) -> str | None:
    """Return the name of the verify skill that started, such as verify or apps/web:verify, or None."""
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        if isinstance(response, dict) and response.get("success") is False:
            return None
        name = arguments.get("skill") if isinstance(arguments, dict) else None
    elif event == "UserPromptExpansion" and payload.get("command_source") == PROJECT_SOURCE:
        name = payload.get("command_name")
    else:
        return None
    return name if isinstance(name, str) and (name == VERIFY or name.endswith(":" + VERIFY)) else None


def skill_loaded(payload: dict, event: object, tool: object) -> bool:
    """Return whether the session loads the matt-automode skill: a Skill tool call that did not fail, or a typed
    skill command."""
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        if isinstance(response, dict) and response.get("success") is False:
            return False
        name = arguments.get("skill") if isinstance(arguments, dict) else None
    elif event == "UserPromptExpansion":
        name = payload.get("command_name")
    else:
        return False
    return isinstance(name, str) and name in SKILL_NAMES


def skill_load_line(payload: dict) -> str:
    """Return the line of context for a session that loads the matt-automode skill (#767).

    It names init when the working tree of the call has no open automode run,
    and status when it has one. When the hook cannot tell, it names status,
    which names init when no run is open. It reads only.
    """
    command = f'python3 "{sibling()}"'
    status_only = (f"matt-automode: run {command} status from the checkout where the session started, and follow "
                   "its steps and its Next: line; it names init when no automode run is open.")
    cwd = payload_cwd(payload)
    if cwd is None:
        return status_only
    try:
        import matt_automode as automode

        top = automode.working_tree(cwd)
        folder = automode.find_run(top)
        slug = automode.load(folder)["slug"] if folder else None
    except Exception:
        return status_only
    if folder is None:
        return (f"matt-automode: no automode run is open in {top}. Run {command} init <slug> from the checkout "
                f"where the session started, then {command} status, and follow its steps and its Next: line.")
    return (f"matt-automode: the automode run {slug} is open in {folder}. Run {command} status, and follow its "
            "steps and its Next: line.")


def verify_problem(name: str, event: object, top: str) -> str | None:
    """Return why a start of the verify skill is not a run of the project's verify skill, or None."""
    if name != VERIFY:
        prefix = name[:-len(":" + VERIFY)]
        import t3_project_lead_hook as lead

        parts = prefix.split("/")
        path = os.path.join(prefix, SKILL_FILE)
        if (not prefix or os.path.isabs(prefix) or ".." in parts or not os.path.isfile(os.path.join(top, path))
                or not lead.git(top, "ls-files", "--", path)):
            return f"{path} is not a tracked file of the work tree {top}"
        return None
    if event == "PostToolUse":
        home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        for path in (os.path.join(home, personal) for personal in PERSONAL_SKILLS):
            if os.path.exists(path):
                return (f"the personal skill {path} has the name {VERIFY} too, so the hook cannot tell which "
                        "skill ran; type /verify, which names its source")
    return None


def handle(automode, payload: dict, event: str, session: str, runs: list, merges, skill: str | None) -> int:
    import json

    if event == "SessionStart":
        opened = " ".join(f"An automode run is open: {state.get('slug')}, in {folder}." for folder, state, _ in runs)
        text = f'{opened} Before the next step, run: python3 "{sibling()}" status, and follow its Next: line.'
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
        return 0
    if skill is not None:
        cwd = payload_cwd(payload)
        if cwd is None:
            return 0
        top = automode.working_tree(cwd)
        problem = verify_problem(skill, event, top)
        if problem is not None:
            if event == "PostToolUse":
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                                  f"The automode hook stores no verify run for this skill: {problem}."}}))
            return 0
        run = automode.verify_run(top, session)
        for folder, _, _ in call_runs(automode, runs, cwd):
            automode.add_record(folder, "verify_runs", run)
        return 0
    if merges:
        from dev_skills_lib.automode import merge_check

        return merge_check.check_merges(sys.modules[__name__], automode, runs, session, merges)
    return 0


def main() -> int:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    merge_call = False
    try:
        raw = sys.stdin.read()
        folder = state_dir()
        try:
            names = [name for name in os.listdir(folder) if not name.startswith(".")]
        except (FileNotFoundError, NotADirectoryError):
            names = []
        except OSError:
            names = None  # The folder cannot be listed; the hook looks for the record of the session.
        # Fast path, with no JSON import: a session with a record has its ID in the payload.
        if (names is not None and SCRIPT_NAME not in raw and SKILL_WORD not in raw
                and not any(name in raw for name in names)):
            return 0
        import json

        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        event, tool = payload.get("hook_event_name"), payload.get("tool_name")
        # A skill load is a PostToolUse or a UserPromptExpansion event, never a merge call; the line blocks nothing.
        if skill_loaded(payload, event, tool):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                                     "additionalContext": skill_load_line(payload)}}))
            return 0
        session = session_id(payload)
        if session is None:
            return 0
        stepped = False
        if event == "PreToolUse" and tool in SHELL_TOOLS and SCRIPT_NAME in raw:
            try:
                stepped = record_session(payload, folder, session)
            except Exception:
                pass
        record = read_record(folder, session)
        command = shell_command(payload) if tool in SHELL_TOOLS else None
        merge_call = event == "PreToolUse" and (tool == MERGE_TOOL or (command is not None
                                                                      and may_name_gh(command)))
        if record is None:
            path = os.path.join(folder, session)
            if not (merge_call and record_exists(path)):
                return 0
            try:
                if not call_merges(payload, tool, command):
                    return 0
            except Exception:
                pass
            return block(f"the session record {path} cannot be read",
                         "report the file to the user; the user checks it or removes it")
        skill = verify_skill_name(payload, event, tool)
        resumed = event == "SessionStart" and payload.get("source") in ("compact", "resume")
        if not (merge_call or stepped or resumed or skill):
            return 0
    except Exception:
        return 0
    try:
        merges, unreadable = None, None
        if merge_call:
            from dev_skills_lib.automode.call_text import Unreadable

            try:
                merges = call_merges(payload, tool, command)
            except Unreadable as error:
                unreadable = str(error)
            if not merges and unreadable is None and not stepped:
                return 0
        import matt_automode as automode

        runs = owned_runs(automode, record, session)
        if not runs:
            return 0
        if unreadable is not None:
            for run_folder, _, _ in call_runs(automode, runs, payload_cwd(payload)):
                store_check(automode, run_folder, session, None, None, "blocked", "read", None, unreadable)
            return block_call(unreadable)
        try:
            return handle(automode, payload, event, session, runs, merges, skill)
        except Exception as error:
            if merge_call and merges:
                text = f"the hook cannot check this merge: {type(error).__name__}: {error}"
                try:
                    for run_folder, _, _ in runs:
                        store_check(automode, run_folder, session, None, None, "blocked", "error", None, text)
                except Exception:
                    pass
            raise
    except Exception as error:
        if merge_call and (merges is None or merges or unreadable is not None):
            return block(f"the hook cannot check this merge: {type(error).__name__}: {error}",
                         "fix the cause, then merge again; when the cause is outside the run, report it to the user")
        return 0


if __name__ == "__main__":
    sys.exit(main())
