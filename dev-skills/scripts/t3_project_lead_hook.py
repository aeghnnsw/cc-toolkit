#!/usr/bin/env python3
"""Hold a t3-project-lead session to lead actions.

All hosts send JSON on stdin for PreToolUse. Claude Code and Codex also
send UserPromptSubmit, Stop, and SessionStart. Antigravity sends
PreInvocation before each model call.

    python3 t3_project_lead_hook.py --host claude|codex|antigravity

- Record: `init <slug>`, `takeover`, or a `start` of the owner thread, run
  with this hook's sibling t3_project_lead.py or a copy outside every Git work
  tree, records the session in the state folder. `unmark` removes the record
  only when the hook can tell that the thread is not the lead.
- A session without a record passes with exit 0. Only a Claude Code prompt of the owner thread gets the reminder.
- Gate: a recorded session may run the step-script commands, the gtd-inbox
  calls, and the --help of the relay check. It may read T3 attachments, the
  GTD files, the installed Productivity Skills plugin, the relay check, and
  its saved tool outputs. The hook blocks each other shell command, read, and
  file edit, and native subagents. It blocks the question tools and the T3
  Code calls that answer a worker's question, read issue or PR text, read a
  thread without a page size, take a lead thread off the user's active list,
  release a worker with unprotected decision evidence, aim at another project,
  omit required brief lines, file an issue without a source, or send to a flagged worker.
  It blocks calls it cannot check. A block sends JSON to stdout and exits
  0 on Antigravity. On Claude Code and Codex it uses stderr and exits 2.
- The first model call of a turn gets the lead reminder, and a compacted or resumed session the command that recovers
  its step. A Stop without the dashboard status continues the turn once. An allowed `start` writes the hook stamp.

ADRs 0007 and 0008 explain the rules. T3_PROJECT_LEAD_STATE_DIR defaults to
${XDG_STATE_HOME:-$HOME/.local/state}/dev-skills/t3-project-lead/sessions.
"""

from __future__ import annotations

import os
import sys

SCRIPT_NAME = "t3_project_lead.py"
ANTIGRAVITY = "antigravity"
CODEX = "codex"
SESSION_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
RECORD_DAYS = 30
STOP_REASON = ("t3-project-lead: end the turn with this exact status line. Keep the counts and the Dashboard link. "
               "Show each open limit question again above it.")
STOP_ERROR = ("t3-project-lead: the hook could not check or record the status ({error}). "
              'Run python3 "{script}" start. If the problem persists, report the error and pause.')
BLOCK_LINE = ("BLOCKED: t3-project-lead: This is not a lead action. Give it to a worker with "
              "`t3_project_lead.py dispatch`.")
# The first line of a block that is not BLOCK_LINE: no worker may settle or archive a lead thread (#645,
# #659) or do the work of another project (#666) either, an issue without its source thread needs the
# link, not a worker (#732), an agent capture without the lead thread needs the link too, and a flagged worker's
# thread takes no message from anyone (#756).
FIRST_LINES = {"settle": "BLOCKED: t3-project-lead: Only the user settles a lead thread.",
               "archive": "BLOCKED: t3-project-lead: Only the user archives a lead thread.",
               "evidence": "BLOCKED: t3-project-lead: The hook could not verify the decision evidence.",
               "unmark": "BLOCKED: t3-project-lead: The hook keeps the lead record of this session.",
               "project": "BLOCKED: t3-project-lead: A lead works only in its own project.",
               "brief": "BLOCKED: t3-project-lead: The worker brief is incomplete.",
               "issue": "BLOCKED: t3-project-lead: A lead's issue names its source thread.",
               "capture": "BLOCKED: t3-project-lead: A lead's agent capture names the lead thread.",
               "send": "BLOCKED: t3-project-lead: Send nothing more to a flagged worker."}
ALLOWED = {
    "brief": "Run t3_project_lead.py brief or closeout. {reason}",
    "project": ("Leave out projectId, allProjects, and scratch: the call then uses this project. For work of "
                "another project, report it to that project's lead with t3_thread_send, or have a worker file "
                "an issue there. Do not list or offer that work."),
    "issue": ("Give the issue body the T3 thread link of its source thread, the thread where the user asked "
              "for it, as t3_thread_read returns it: t3-thread://v2/<environmentId>/<threadId>. Quote the "
              "user's request, and mark each rule that the user did not ask for as a proposal."),
    "capture": ('Start the notes of each agent capture with "Source: t3-thread://v2/<environmentId>/<threadId>, '
                'item <number>": the T3 thread link of this lead thread, as t3_thread_read returns it, and the '
                "waiting item number. Put a worker's thread link in the Context line. Run prepare as gtd-cloud.md "
                "shows: "
                "--config <binding copy> prepare <request file> '<operations>'."),
    "shell": ('Allowed commands: python3 "{script}" <step or command> [arguments]; uv run '
              "--no-project --python '>=3.11' python <installed Productivity Skills>/scripts/gtd_sql.py "
              "[arguments]; python3 <absolute path of an installed approval_relay.py> --help; one cat, head, tail, "
              "wc, ls, grep, or sed -n of the files that the read tools may read. Each is one simple command: no "
              "pipe, redirect, list, or substitution. Write a gtd-inbox file with the file edit tool. "
              "Quote text with single quotes."),
    "read": ("{reason}Allowed reads: T3 attachments, the GTD binding, gtd-inbox .json files outside every Git "
             "work tree, the installed Productivity Skills plugin, an installed approval_relay.py, and the tool "
             "outputs that Claude Code saved for this session. Print the lead state with t3_project_lead.py "
             "show --open, due, or waiting."),
    "edit": ("No file edits, except a whole-file write of a gtd-inbox .json file (a GTD binding copy "
             "or request, new or replacing one) at an absolute path outside every Git work tree. "
             "Change the lead state with t3_project_lead.py commands."),
    "agent": "Start a worker with delegate_task, as t3_project_lead.py dispatch says.",
    "question": ("Ask no question with a question tool. List in plain text and end your turn. Write a "
                 "decision that only the user can make in plain text, with your recommendation. Never ask "
                 "the user to choose which task to do. For a worker's question, run t3_project_lead.py "
                 "answer."),
    "respond": ("Do not answer a worker's question: run t3_project_lead.py answer, and give the user the "
                "worker's thread link. For a question to switch the model, run t3_project_lead.py flag. "
                "t3_pending_request may only list or read."),
    "send": ("A rephrased request in a flagged thread is the same flagged session: run t3_project_lead.py flag, "
             "and start the next worker as task flag says. The hook allows a send only when threadId is a bare "
             "thread ID, the end of a worker link, and it can read each lead state in the Git working tree of "
             "the call's absolute cwd."),
    "text": ("Read no issue or PR text: a lead that read issues was flagged. Allowed: list_issues, "
             'pull_request_list, and pull_request_read with sections or include, as your tool names it, '
             'set to ["checks"]. Give a triage that needs issue text to a read-only worker.'),
    "thread": ("Call t3_thread_read with maxCharsPerItem, such as 8000. Without it, a worker report "
               "comes in pages of 500 characters."),
    "settle": ("Leave the lead thread open, and give its settle to no worker. To settle a worker's thread, "
               "name its threadId. When the hook blocks the settle of a worker's thread, give it to the "
               "user with t3_project_lead.py wait --settles <task>."),
    "archive": ("Leave the lead thread open: only the user archives it. To archive a worker's thread, name "
                "its threadId."),
    "evidence": "{reason}",
    "unmark": "It removes the record only when it can tell that this thread is not the lead: {reason}.",
    "error": "The hook could not check this call ({error}). Allowed: the lead actions that "
             "t3_project_lead.py start lists.",
}

# Tool names of each kind, for all three hosts. The hook-file tests read each table whose name ends in _TOOLS,
# and each host's matcher must select the host's names in it (#692).
SHELL_TOOLS = {"Bash": "command", "Monitor": "command", "exec_command": "cmd", "shell": "command",
               "run_command": "CommandLine"}
READ_TOOLS = frozenset({"Read", "Grep", "Glob", "read_file", "view_file_outline",
                        "view_code_item", "list_dir", "grep_search", "find_by_name", "codebase_search"})
EDIT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch", "write_file", "edit_file",
                        "multi_replace_file_content"})
AGENT_TOOLS = frozenset({"Agent", "Task", "spawn_agent", "invoke_subagent"})
# The T3 Code tools that can aim a lead at another project (#666).
PROJECT_TOOLS = frozenset({"delegate_task", "create_threads", "t3_thread_launch", "t3_thread_list",
                           "list_issues"})
# The T3 Code tools that send a message to a thread, which the send check reads (#756). The name does not end in
# _TOOLS: the hook-file tests read such a table as native tool names.
SENDS = frozenset({"t3_thread_send", "t3_thread_send_attachments"})
# The T3 Code tools that the hook checks; ADR 0008 gives each check. t3_tool reads no other T3 Code tool, so a
# check of a T3 Code tool runs only when this table names the tool (#692).
T3_TOOLS = frozenset({"read_issue", "pull_request_read", "t3_pending_request", "t3_thread_read",
                      "t3_thread_organize", "create_issue"}) | PROJECT_TOOLS | SENDS
# The question tools of Claude Code and Codex (#554). Codex 0.170.0 runs PreToolUse for request_user_input in
# every mode (codex-rs/core/src/tools/registry.rs).
QUESTION_TOOLS = frozenset({"AskUserQuestion", "request_user_input", "request_user_input_async"})
# The whole-file write tools of a gtd-inbox file, with their path and content arguments (#531).
WRITE_TOOLS = {"Write": ("file_path", "content"), "write_file": ("Path", "Content")}


class Blocked(Exception):
    """The call is not a lead action. The argument names the kind of call."""


def host_argument(argv):
    for index, argument in enumerate(argv[:-1]):
        if argument == "--host":
            return argv[index + 1]
    return "claude"


def session_id(payload, host):
    """Return the session ID of `payload`, or None when it has no valid one."""
    value = payload.get("conversationId" if host == ANTIGRAVITY else "session_id")
    if (not isinstance(value, str) or not value or value.strip(".") == ""
            or not SESSION_CHARACTERS.issuperset(value)):
        return None
    return value


def has_record(session):
    """Return whether the state folder holds a record of `session`; t3_project_lead.py calls it for the session
    check of the owner's start in Codex (#672)."""
    session = session_id({"session_id": session}, CODEX)
    return session is not None and os.path.isfile(os.path.join(state_dir(), session))


def state_dir():
    folder = os.environ.get("T3_PROJECT_LEAD_STATE_DIR")
    if folder:
        return folder
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "dev-skills", "t3-project-lead", "sessions")


def sibling_script():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT_NAME)


def main(argv):
    host = host_argument(argv)
    try:
        raw = sys.stdin.read()
        folder = state_dir()
        try:
            names = os.listdir(folder)
        except OSError:
            names = []
        # Fast path, with no JSON import: when no record name is in the
        # payload, the session has no record, and only a start run or a
        # prompt in a T3 thread matters.
        thread_prompt = (host == "claude" and '"UserPromptSubmit"' in raw
                         and bool(os.environ.get("T3CODE_THREAD_ID")))
        if SCRIPT_NAME not in raw and not thread_prompt and not any(name in raw for name in names):
            return 0
        import json

        payload = json.loads(raw)
        session = session_id(payload, host) if isinstance(payload, dict) else None
        if session is None:
            return 0
        recorded = os.path.isfile(os.path.join(folder, session))
        thread_prompt = thread_prompt and payload.get("hook_event_name") == "UserPromptSubmit"
        if not recorded and SCRIPT_NAME not in raw and not thread_prompt:
            return 0
    except Exception:
        return 0
    if not recorded:
        if thread_prompt:
            if lead_owner(payload_cwd(payload), session, host) is True:
                print_prompt_reminder()
            return 0
        try:
            start_run(payload, host, folder, session)
        except Exception:
            pass
        stamp_start(payload, host)
        return 0
    event = payload.get("hookEventName" if host == ANTIGRAVITY else "hook_event_name")
    if event == "PreInvocation" and host == ANTIGRAVITY:
        number = payload.get("invocationNum")
        if type(number) is int and number == 0:
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": reminder()}}]}))
        return 0
    if event == "UserPromptSubmit" and host != ANTIGRAVITY:
        print_prompt_reminder()
        return 0
    if event == "SessionStart" and host != ANTIGRAVITY:
        if payload.get("source") in ("compact", "resume"):
            print_context("SessionStart", recovery_reminder())
        return 0
    if event == "Stop":
        if host != ANTIGRAVITY:
            stop_check(payload, host, session)
        return 0
    if event not in (None, "PreToolUse"):
        return 0
    try:
        gate(payload, host, folder, session)
    except Blocked as blocked:
        kind, reason = blocked.args[0], blocked.args[1] if len(blocked.args) > 1 else ""
        return block(host, ALLOWED[kind].format(script=sibling_script(), reason=reason),
                     FIRST_LINES.get(kind, BLOCK_LINE))
    except Exception as error:
        return block(host, ALLOWED["error"].format(error=f"{type(error).__name__}: {error}"))
    stamp_start(payload, host)
    return 0


def reminder():
    return ("This is a t3-project-lead session. Before anything else in this turn, run: "
            f'python3 "{sibling_script()}" start, and read its whole output. After a context summary, run start --steps '
            "instead: it also prints the step in progress. End the turn with the exact status line "
            "from the report step. Keep the counts and the Dashboard link. If dashboard sync fails, report only "
            "the error and pause. When this thread is not the lead, as in a worker, run "
            f'python3 "{sibling_script()}" unmark instead of these steps.')


def recovery_reminder():
    return ("This is a t3-project-lead session, and its context was summarized or resumed. Before anything else, run: "
            f'python3 "{sibling_script()}" start --steps, and read its whole output. It prints the lead steps, the '
            "step in progress with its user rules, and the current state. Then continue that step. When this thread is "
            f'not the lead, as in a worker, run python3 "{sibling_script()}" unmark instead.')


def print_prompt_reminder():
    print_context("UserPromptSubmit", reminder())


def print_context(event, text):
    import json

    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}))


def stop_check(payload, host, session):
    """Request one correction for a missing or incorrect status. Record only a matching report from the owner."""
    import json

    cwd = payload_cwd(payload)
    try:
        if cwd is None:
            raise ValueError("the payload has no absolute cwd")
        lead = step_module()
        folder = lead.find_lead(tree_top(cwd))
        if folder is None:
            return
        with lead.locked(folder):
            state = lead.load(folder)
            owner = session_owns_state(lead, state, session, host)
            if owner is False:
                return
            message = payload.get("last_assistant_message")
            if isinstance(message, str) and lead.DashboardError.matches(message, folder):
                return
            try:
                if owner:
                    lead.sync_dashboard(folder, state)
                expected = lead.status_line(state, folder)
                if isinstance(message, str) and lead.holds_status(message, expected):
                    if owner:
                        lead.record_report(folder, state, lead.report_items(state))
                    return
                reason = STOP_REASON + "\n\n" + expected
            except lead.DashboardError as error:
                reason = f"t3-project-lead: report only this error and pause.\n\n{error}"
    except Exception as error:
        reason = STOP_ERROR.format(error=f"{type(error).__name__}: {error}", script=sibling_script())
    if payload.get("stop_hook_active") is not True:
        print(json.dumps({"decision": "block", "reason": reason}))


def block(host, allowed_line, first_line=BLOCK_LINE):
    reason = f"{first_line}\n{allowed_line}"
    if host == ANTIGRAVITY:
        import json

        print(json.dumps({"decision": "deny", "reason": reason}))
        return 0
    print(reason, file=sys.stderr)
    return 2


# Tool calls.

def tool_call(payload, host):
    """Return the tool name and input of a PreToolUse payload."""
    if host == ANTIGRAVITY:
        call = payload["toolCall"]
        name, arguments = call["name"], call["args"]
    else:
        name, arguments = payload["tool_name"], payload.get("tool_input")
    if not isinstance(name, str):
        raise ValueError("the tool name is not a string")
    return name, arguments


def payload_cwd(payload):
    cwd = payload.get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None


def start_run(payload, host, folder, session):
    """Write the record when `payload` runs a step of a qualifying script that records a lead (#612):
    `init`, `takeover`, or a `start` of the thread that owns the lead state (owns_lead).

    The step can also be one simple command of a command list (issue #574),
    as in `S=<script>; python3 $S start 2>&1 | head -80`.
    """
    event = payload.get("hookEventName" if host == ANTIGRAVITY else "hook_event_name")
    if event not in (None, "PreToolUse"):
        return
    name, arguments = tool_call(payload, host)
    if name not in SHELL_TOOLS or not isinstance(arguments, dict):
        return
    for words, cwd in start_commands(arguments, SHELL_TOOLS[name], payload_cwd(payload)):
        if (len(words) >= 3 and None not in words and words[0] in ("python3", "python")
                and is_record_step(words[2:]) and step_script(words, cwd)
                and (words[2] != "start" or owns_lead(cwd, session, host))):
            write_record(folder, session)
            return


def stamp_start(payload, host):
    """Write the hook stamp in the lead folder of the call's working tree when `payload` runs `start` of a
    qualifying script (#707), so that the owner's start can tell that a hook ran for its call. Call it only for a
    call that the hook allows. A failure writes nothing: start then prints the hook check."""
    try:
        event = payload.get("hookEventName" if host == ANTIGRAVITY else "hook_event_name")
        if event not in (None, "PreToolUse"):
            return
        name, arguments = tool_call(payload, host)
        if name not in SHELL_TOOLS or not isinstance(arguments, dict):
            return
        for words, cwd in start_commands(arguments, SHELL_TOOLS[name], payload_cwd(payload)):
            if (cwd is not None and len(words) >= 3 and None not in words and words[0] in ("python3", "python")
                    and words[2:] in (["start"], ["start", "--steps"]) and step_script(words, cwd)):
                lead = step_module()
                folder = lead.find_lead(tree_top(cwd))
                if folder is not None:
                    lead.write_hook_stamp(folder)
                return
    except Exception:
        pass


def is_record_step(words):
    """Return whether `words`, a step and its arguments, can record a lead (#612): `start` with an optional
    `--steps`, `takeover`, or `init <slug>` with an optional `--also`."""
    step, rest = words[0], words[1:]
    if step == "init":
        slugs = [word for word in rest if word != "--also"]
        return len(rest) <= 2 and len(slugs) == 1 and not slugs[0].startswith("-")
    return step in ("start", "takeover") and not rest or words == ["start", "--steps"]


def owns_lead(cwd, session, host):
    """Return whether a `start` in `cwd` records the session (#612): T3CODE_THREAD_ID of the hook owns the
    lead state in the Git working tree of `cwd`. A Codex hook has no T3CODE_THREAD_ID (#672); there the lead
    state's list of owner sessions must hold the payload's session ID.

    A working tree without a lead state gives False, so a worker in its own worktree is no lead. The
    check fails closed: when a lead state may be there and the hook cannot tell its owner, as without an
    absolute cwd, or without T3CODE_THREAD_ID and a list of owner sessions that a Codex hook can use
    (owner_session_ids of the step script), or with a lead state that it cannot read or that has no owner, the
    result is True.
    """
    return lead_owner(cwd, session, host) is not False


def lead_owner(cwd, session, host):
    """Return whether the session is of the owner of the lead state in the Git working tree of `cwd`, or None when
    the hook cannot tell."""
    if cwd is None:
        return None
    try:
        lead = step_module()
        folder = lead.find_lead(tree_top(cwd))
        return False if folder is None else session_owns_state(lead, lead.load(folder), session, host)
    except Exception:
        return None


def session_owns_state(lead, state, session, host):
    """An unknown owner still requires the check, but cannot record a report."""
    owner, thread = state.get("owner"), lead.current_thread()
    if not isinstance(owner, str) or not owner.strip():
        return None
    if thread:
        return owner.strip() == thread
    sessions = lead.owner_session_ids(state)
    return session in sessions if host == CODEX and sessions is not None else None


def add_script_folder():
    """Put the folder of this hook on sys.path, so that its siblings import also when a test loads the hook by path."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)


def step_module():
    """Import and return the step script, this hook's sibling, which finds and reads the lead state."""
    add_script_folder()
    import t3_project_lead

    return t3_project_lead


def tree_top(cwd):
    """Return the top of the Git working tree of `cwd`, or `cwd` outside every work tree; raise an error
    when Git fails otherwise."""
    result = git_run(cwd, "rev-parse", "--show-toplevel")
    # git ends the path with a line break; the path itself can end in a space (#838).
    if result.returncode == 0 and result.stdout.rstrip("\n"):
        return result.stdout.rstrip("\n")
    if "not a git repository" in result.stderr:
        return cwd
    raise OSError(result.stderr.strip() or f"git exited {result.returncode}")


def gate(payload, host, folder, session):
    """Return when the call is a lead action; raise Blocked otherwise. dev_skills_lib/lead/gate.py holds the checks."""
    add_script_folder()
    from dev_skills_lib.lead import gate as lead_gate

    lead_gate.gate(sys.modules[__name__], payload, host, folder, session)


def lead_threads(cwd, worker=None):
    """Return the lead thread IDs and check any worker release against the same lead state.

    They are the calling thread, from `T3CODE_THREAD_ID`, and the owner of
    the lead state in the Git working tree of `cwd`, or in `cwd` outside a
    work tree. The step script, this hook's sibling, finds and reads the
    lead state.
    """
    if cwd is None:
        raise ValueError("the call has no absolute cwd")
    t3_project_lead = step_module()
    threads = {t3_project_lead.current_thread()}
    folder = t3_project_lead.find_lead(tree_top(cwd))
    if folder is not None:
        state = t3_project_lead.load(folder)
        owner = state.get("owner")
        threads.add(owner.strip() if isinstance(owner, str) else "")
        if worker is not None and worker not in threads:
            from dev_skills_lib.lead.tasks import evidence_refusal

            refusal = evidence_refusal(state, worker)
            if refusal:
                raise Blocked("evidence", refusal)
    threads.discard("")
    return threads


def resolve(path, cwd):
    """Return the real absolute path of `path`, or None when it cannot be resolved.

    A `..` after a symbolic link can lead to one file when the system follows
    the link first and to another when a host tool removes `..` first, as
    Node.js does. When the two differ, the path cannot be resolved.
    """
    if not isinstance(path, str) or not path or "\0" in path:
        return None
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        if cwd is None:
            return None
        path = os.path.join(cwd, path)
    real = os.path.realpath(path)
    return real if os.path.realpath(os.path.normpath(path)) == real else None


def git_run(cwd, *args):
    """Return the completed process of a git command in `cwd`; a git command that fails does not raise."""
    add_script_folder()
    from dev_skills_lib import gitx

    return gitx.run(cwd, *args)


def git(cwd, *args):
    """Return the stripped stdout of a git command in `cwd`, or "" on failure."""
    result = git_run(cwd, *args)
    return result.stdout.strip() if result.returncode == 0 else ""


def git_top(cwd):
    """Return the top of the Git working tree of `cwd`, or "" on failure.

    Git ends the path with a line break; the path itself can end in a space (#838).
    """
    result = git_run(cwd, "rev-parse", "--show-toplevel")
    return result.stdout.rstrip("\n") if result.returncode == 0 else ""


def write_record(folder, session):
    import time

    os.makedirs(folder, mode=0o700, exist_ok=True)
    record = os.path.join(folder, session)
    with open(record, "a", encoding="utf-8"):
        pass
    os.utime(record, None)
    oldest = time.time() - RECORD_DAYS * 24 * 60 * 60
    for entry in os.scandir(folder):
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat().st_mtime < oldest:
                os.unlink(entry.path)
        except OSError:
            pass


def start_commands(arguments, key, cwd):
    """Return the simple commands of the shell call in `arguments` as (words, cwd) pairs.

    One simple command gives the words of shell_words. Otherwise the command,
    or the script of a `bash|sh|zsh -c|-lc <script>` wrapper, is read as a
    command list (issue #574). A list that command_list cannot read gives no
    commands.
    """
    add_script_folder()
    from dev_skills_lib import shellwords

    words, cwd = shellwords.shell_words(arguments, key, cwd)
    if words is not None:
        return [(words, cwd)]
    command = arguments.get(key)
    wrappers = shellwords.WRAPPER_SHELLS
    if isinstance(command, list):
        if len(command) != 3 or command[0] not in wrappers or command[1] not in ("-c", "-lc"):
            return []
        command = command[2]
    commands = shellwords.command_list(command, cwd) or []
    if len(commands) == 1:
        words = commands[0][0]
        if len(words) == 3 and words[0] in wrappers and words[1] in ("-c", "-lc") and words[2] is not None:
            commands = shellwords.command_list(words[2], cwd) or []
    return commands


def is_step(word):
    return word.isascii() and word.isalpha() and word.islower()


def step_script(words, cwd):
    """Return whether `words[1]` names this hook's sibling step script, or a
    copy outside every Git work tree."""
    if not words[1].endswith(SCRIPT_NAME):
        return False
    path = resolve(words[1], cwd)
    if path is None or os.path.basename(path) != SCRIPT_NAME:
        return False
    if path == os.path.realpath(sibling_script()):
        return True
    return os.path.isfile(path) and git(os.path.dirname(path), "rev-parse", "--is-inside-work-tree") != "true"


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
