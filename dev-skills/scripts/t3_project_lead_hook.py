#!/usr/bin/env python3
"""Hold a t3-project-lead session to lead actions.

Claude Code, Codex, and Antigravity run this hook before a tool call
(PreToolUse); Claude Code and Codex also run it on each user message
(UserPromptSubmit) and at the end of each turn (Stop). It reads the host's
JSON payload on stdin:

    python3 t3_project_lead_hook.py --host claude|codex|antigravity

- Record: `init <slug>`, `takeover`, or a `start` of the owner thread, run
  with this hook's sibling t3_project_lead.py or a copy outside every Git work
  tree, records the session in the state folder. `unmark` removes the record
  only when the hook can tell that the thread is not the lead.
- A session without a record passes: the hook exits 0 with no output.
- Gate: a recorded session may run the step-script commands, the gtd-inbox
  calls, and the --help of the relay check. It may read T3 attachments, the
  GTD files, the installed Productivity Skills plugin, the relay check, and
  its saved tool outputs. The hook blocks each other shell command, read, and
  file edit, and native subagents. It blocks the question tools and the T3
  Code calls that answer a worker's question, read issue or PR text, read a
  thread without a page size, take a lead thread off the user's active list,
  aim at another project, file an issue without its source thread, or send
  to a flagged worker. A block, and a call that the hook cannot check, exit 2.
- A user message gets the lead reminder, a Stop without the waiting list
  continues the turn once, and an allowed `start` writes the hook stamp.

ADR 0007 and ADR 0008 record each rule and its reason. The state folder is
T3_PROJECT_LEAD_STATE_DIR, by default
${XDG_STATE_HOME:-$HOME/.local/state}/dev-skills/t3-project-lead/sessions.
"""

from __future__ import annotations

import os
import sys

SCRIPT_NAME = "t3_project_lead.py"
# The relay check that a worker's brief names; a lead may read it and run its --help (#743).
RELAY_NAME = "approval_relay.py"
ANTIGRAVITY = "antigravity"
CODEX = "codex"
SESSION_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
RECORD_DAYS = 30
# What the Stop check gives a lead whose final message lacks the waiting list (#796), before the list, and what it
# gives when it cannot read the list.
STOP_REASON = ("t3-project-lead: your final message lacks the waiting list as the script prints it. End the turn "
               "with this list, copied as it is: the header with its count, each item number, and each link.")
STOP_ERROR = ("t3-project-lead: the hook could not read the waiting list ({error}). Run python3 \"{script}\" "
              "waiting, and end the turn with its output, copied as it is.")
BLOCK_LINE = ("BLOCKED: t3-project-lead: This is not a lead action. Give it to a worker with "
              "`t3_project_lead.py dispatch`.")
# The first line of a block that is not BLOCK_LINE: no worker may settle or archive a lead thread (#645,
# #659) or do the work of another project (#666) either, an issue without its source thread needs the
# link, not a worker (#732), and a flagged worker's thread takes no message from anyone (#756).
FIRST_LINES = {"settle": "BLOCKED: t3-project-lead: Only the user settles a lead thread.",
               "archive": "BLOCKED: t3-project-lead: Only the user archives a lead thread.",
               "unmark": "BLOCKED: t3-project-lead: The hook keeps the lead record of this session.",
               "project": "BLOCKED: t3-project-lead: A lead works only in its own project.",
               "issue": "BLOCKED: t3-project-lead: A lead's issue names its source thread.",
               "send": "BLOCKED: t3-project-lead: Send nothing more to a flagged worker."}
ALLOWED = {
    "project": ("Leave out projectId, allProjects, and scratch: the call then uses this project. For work of "
                "another project, report it to that project's lead with t3_thread_send, or have a worker file "
                "an issue there. Do not list or offer that work."),
    "issue": ("Give the issue body the T3 thread link of its source thread, the thread where the user asked "
              "for it, as t3_thread_read returns it: t3-thread://v2/<environmentId>/<threadId>. Quote the "
              "user's request, and mark each rule that the user did not ask for as a proposal."),
    "shell": ('Allowed commands: python3 "{script}" <step or command> [arguments]; uv run '
              "--no-project --python '>=3.11' python <installed Productivity Skills>/scripts/gtd_sql.py "
              "[arguments]; python3 <absolute path of an installed approval_relay.py> --help; one cat, head, tail, "
              "wc, ls, grep, or sed -n of the files that the read tools may read. Each is one simple command: no "
              "pipe, redirect, list, or substitution. Write a gtd-inbox file with the file edit tool. "
              "Quote text with single quotes."),
    "read": ("Allowed reads: T3 attachments, the GTD binding, gtd-inbox .json files outside every Git "
             "work tree, the installed Productivity Skills plugin, an installed approval_relay.py, and the tool "
             "outputs that Claude Code saved for this session. Print the lead state with t3_project_lead.py "
             "show."),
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
    "unmark": "It removes the record only when it can tell that this thread is not the lead: {reason}.",
    "error": "The hook could not check this call ({error}). Allowed: the lead actions that "
             "t3_project_lead.py start lists.",
}

# Tool names of each kind, for all three hosts. The hook-file tests read each table whose name ends in _TOOLS,
# and each host's matcher must select the host's names in it (#692).
SHELL_TOOLS = {"Bash": "command", "Monitor": "command", "exec_command": "cmd", "shell": "command",
               "run_command": "CommandLine"}
READ_TOOLS = frozenset({"Read", "Grep", "Glob", "read_file", "view_file", "view_file_outline",
                        "view_code_item", "list_dir", "grep_search", "find_by_name", "codebase_search"})
EDIT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch", "write_file", "edit_file",
                        "write_to_file", "replace_file_content", "multi_replace_file_content"})
AGENT_TOOLS = frozenset({"Agent", "Task", "spawn_agent", "invoke_subagent"})
# The T3 Code tools that can aim a lead at another project, the key that names a project, and the keys
# that leave the project (#666). A call without these keys uses the project of the calling thread.
PROJECT_TOOLS = frozenset({"delegate_task", "create_threads", "t3_thread_launch", "t3_thread_list",
                           "list_issues"})
# The T3 Code tools that send a message to a thread, which the send check reads (#756). The name does not end in
# _TOOLS: the hook-file tests read such a table as native tool names.
SENDS = frozenset({"t3_thread_send", "t3_thread_send_attachments"})
# The T3 Code tools that the hook checks; ADR 0008 gives each check. t3_tool reads no other T3 Code tool, so a
# check of a T3 Code tool runs only when this table names the tool (#692).
T3_TOOLS = frozenset({"read_issue", "pull_request_read", "t3_pending_request", "t3_thread_read",
                      "t3_thread_organize", "create_issue"}) | PROJECT_TOOLS | SENDS
PROJECT_KEY = "projectId"
LEAVE_PROJECT_KEYS = ("allProjects", "scratch")
# The T3 thread link of a source thread (#732), in the form that delegate_task and t3_thread_read return:
# t3-thread://v2/<environmentId>/<threadId>. In T3 Code, an environment ID is a UUID, and a thread ID is a UUID
# or holds UUIDs, as thread:delegated-task:command%3Amcp%3A<UUID>%3Adelegate-task%3A<UUID> does. So each ID has
# only letters, digits, and "._~:%-", and it must hold a UUID: neither a placeholder nor a made-up ID passes. No
# scheme character comes before the link, and no ID character or third path part comes after it.
THREAD_LINK = r"(?<![A-Za-z0-9+.-])t3-thread://v2/([A-Za-z0-9._~:%-]+)/([A-Za-z0-9._~:%-]+)(?![A-Za-z0-9._~:%/-])"
UUID = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
# The question tools of Claude Code and Codex (#554), and the t3_pending_request actions that answer
# nothing. Codex 0.170.0 runs PreToolUse for request_user_input in every mode (codex-rs/core/src/tools/registry.rs).
QUESTION_TOOLS = frozenset({"AskUserQuestion", "request_user_input", "request_user_input_async"})
PENDING_READS = frozenset({"list", "read"})
# T3 Code MCP servers, with "-" read as "_" (issue #545): Claude Code and Codex name a tool
# mcp__<server>__<tool>, and Codex can put an environment segment after mcp__. The check
# parameters of pull_request_read in T3 Code builds, sections (#604) and include (#638), and the one
# value with which the tool returns no PR text. A list, because JSON gives one.
T3_SERVERS = frozenset({"t3_code", "t3_code_direct"})
PR_CHECK_PARAMETERS = ("sections", "include")
PR_CHECKS_ONLY = ["checks"]
# The t3_thread_organize actions that take a thread off the user's active list: only the user does them to a
# lead thread (#645, #659).
CLOSING_ACTIONS = ("settle", "archive")
# Path arguments: Claude Code first, then Antigravity.
PATH_KEYS = ("file_path", "notebook_path", "path", "AbsolutePath", "Path", "File", "FilePath",
             "TargetFile", "DirectoryPath", "SearchPath", "SearchDirectory")
# gtd-inbox (issue #531): the renderer, its contract, the uv options that
# may come with the required --no-project, and the whole-file write tools with
# their path and content arguments. The contract is
# productivity-skills/references/gtd-cloud.md; the GTD JSON checks below
# follow the validation of productivity-skills/scripts/gtd_sql.py.
GTD_SCRIPT = "gtd_sql.py"
GTD_CONTRACT = "gtd-cloud.md"
UV_OPTIONS = frozenset({"--no-cache", "--offline", "-q", "--quiet"})
WRITE_TOOLS = {"Write": ("file_path", "content"), "write_file": ("Path", "Content"),
               "write_to_file": ("TargetFile", "CodeContent")}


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
        # payload, the session has no record, and only a start run matters.
        if SCRIPT_NAME not in raw and not any(name in raw for name in names):
            return 0
        import json

        payload = json.loads(raw)
        session = session_id(payload, host) if isinstance(payload, dict) else None
        if session is None:
            return 0
        recorded = os.path.isfile(os.path.join(folder, session))
        if not recorded and SCRIPT_NAME not in raw:
            return 0
    except Exception:
        return 0
    if not recorded:
        try:
            start_run(payload, host, folder, session)
        except Exception:
            pass
        stamp_start(payload, host)
        return 0
    event = payload.get("hookEventName" if host == ANTIGRAVITY else "hook_event_name")
    if event == "UserPromptSubmit":
        if host != ANTIGRAVITY:
            reminder = ("This is a t3-project-lead session. Before anything else in this turn, run: "
                        f'python3 "{sibling_script()}" start, and read its whole output. End the turn with the '
                        "sections of the report step: one status line, then Running, Done (verified), Decided, "
                        "and Waiting on you, also when your host's style prefers prose or a message asks for "
                        'another form. End with the "Waiting on you" list as the script printed it last, '
                        "copied as it is: the header with its count, each item number, and each link. When "
                        "this thread is not the lead, as in a worker, run "
                        f'python3 "{sibling_script()}" unmark instead of these steps.')
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                     "additionalContext": reminder}}))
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
        return block(ALLOWED[kind].format(script=sibling_script(), reason=reason),
                     FIRST_LINES.get(kind, BLOCK_LINE))
    except Exception as error:
        return block(ALLOWED["error"].format(error=f"{type(error).__name__}: {error}"))
    stamp_start(payload, host)
    return 0


def stop_check(payload, host, session):
    """At the end of a turn of a recorded session, make the lead continue once when the final message lacks the
    waiting list of the lead state (#796); print nothing otherwise. Where the hook cannot decide, it blocks."""
    import json

    if payload.get("stop_hook_active") is True:
        return
    cwd = payload_cwd(payload)
    try:
        if cwd is None:
            raise ValueError("the payload has no absolute cwd")
        lead = step_module()
        folder = lead.find_lead(tree_top(cwd))
        if folder is None or not owns_lead(cwd, session, host):
            return
        state = lead.load(folder)
        lines = lead.waiting_lines(state)
        message = payload.get("last_assistant_message")
        if isinstance(message, str) and lead.holds_waiting_list(state, message):
            return
        reason = STOP_REASON + "\n\n" + "\n".join(lines)
    except Exception as error:
        reason = STOP_ERROR.format(error=f"{type(error).__name__}: {error}", script=sibling_script())
    print(json.dumps({"decision": "block", "reason": reason}))


def block(allowed_line, first_line=BLOCK_LINE):
    print(first_line, file=sys.stderr)
    print(allowed_line, file=sys.stderr)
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
    """Return whether `words`, a step and its arguments, can record a lead (#612): `start`, `takeover`, or
    `init <slug>` with an optional `--also`."""
    step, rest = words[0], words[1:]
    if step == "init":
        slugs = [word for word in rest if word != "--also"]
        return len(rest) <= 2 and len(slugs) == 1 and not slugs[0].startswith("-")
    return step in ("start", "takeover") and not rest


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
    if cwd is None:
        return True
    try:
        lead = step_module()
        folder = lead.find_lead(tree_top(cwd))
        if folder is None:
            return False
        state = lead.load(folder)
        owner, thread, sessions = state.get("owner"), lead.current_thread(), lead.owner_session_ids(state)
    except Exception:
        return True
    if not isinstance(owner, str) or not owner.strip():
        return True
    if thread:
        return owner.strip() == thread
    return session in sessions if host == CODEX and sessions is not None else True


def check_unmark(cwd, session_cwd, folder, session, host):
    """Remove the record of `session` when this thread is not the lead (#612); raise Blocked otherwise.

    unmark_refusal of the step script decides, with T3CODE_THREAD_ID of the hook's environment, and for a
    Codex hook also with `session`, which the owner sessions of a lead state list (#672). The record
    covers the whole session, so the call must run in the session's cwd: a Codex `workdir` or an
    Antigravity `Cwd` could name a folder of another repository. The check fails closed: without an
    absolute cwd, in another folder, or when the check fails, the record stays.
    """
    if cwd is None or session_cwd is None:
        raise Blocked("unmark", "the call has no absolute cwd")
    if os.path.realpath(cwd) != os.path.realpath(session_cwd):
        raise Blocked("unmark", "the call names a folder other than the session's cwd")
    try:
        lead = step_module()
        reason = lead.unmark_refusal(tree_top(cwd), lead.current_thread(), session if host == CODEX else None)
    except Exception as error:
        reason = f"the hook could not check the lead states ({type(error).__name__}: {error})"
    if reason is not None:
        raise Blocked("unmark", reason)
    try:
        os.unlink(os.path.join(folder, session))
    except FileNotFoundError:
        pass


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
    """Return when the call is a lead action; raise Blocked otherwise."""
    name, arguments = tool_call(payload, host)
    if name in AGENT_TOOLS or name.endswith("spawn_agent"):
        raise Blocked("agent")
    if name in QUESTION_TOOLS:
        raise Blocked("question")
    tool = t3_tool(name)
    cwd = payload_cwd(payload)
    saved_outputs = tool_results(payload, host, session)
    check_text_read(tool, arguments)
    check_pending_request(tool, arguments)
    check_thread_read(tool, arguments)
    check_settle(tool, arguments, cwd)
    check_project(tool, arguments)
    check_issue(tool, arguments)
    check_send(tool, arguments, cwd)
    if name in EDIT_TOOLS:
        # Only t3_project_lead.py writes the lead state; the lead writes only gtd-inbox files.
        check_gtd_write(name, arguments, cwd)
        return
    if name in SHELL_TOOLS:
        kind = "shell"
    elif name in READ_TOOLS:
        kind = "read"
    else:
        return  # Other MCP tools and all other tools pass.
    if not isinstance(arguments, dict):
        raise Blocked(kind)
    if kind == "shell":
        check_shell(arguments, SHELL_TOOLS[name], cwd, folder, session, saved_outputs, host)
        return
    if name == "Glob":
        pattern = arguments.get("pattern")
        if not isinstance(pattern, str) or pattern.startswith(("/", "~")) or ".." in pattern.split("/"):
            raise Blocked(kind)
    default = cwd if name in ("Grep", "Glob") else None
    check_reads(tool_paths(arguments, default), cwd, saved_outputs)


def tool_results(payload, host, session):
    """Return the real path of the folder of tool outputs that Claude Code saved for this session, or None
    (#621).

    Claude Code keeps a session's transcript at <folder>/<session>.jsonl and saves a tool output over its
    inline limit in <folder>/<session>/tool-results/. A payload without such a transcript path, as from
    Codex or Antigravity, gives None.
    """
    path = payload.get("transcript_path")
    if (host == ANTIGRAVITY or not isinstance(path, str) or not os.path.isabs(path)
            or os.path.basename(path) != session + ".jsonl"):
        return None
    return os.path.realpath(os.path.join(os.path.dirname(path), session, "tool-results"))


def t3_tool(name):
    """Return the tool name of a T3 Code MCP call of T3_TOOLS, such as `read_issue`, or None.

    The name is mcp__[<segments>__]<server>__<tool>, where Codex can add an
    environment segment before the server. Another T3 Code tool gives None,
    so no check acts on it (#692).
    """
    parts = name.split("__")
    if len(parts) < 3 or parts[0] != "mcp" or parts[-2].replace("-", "_") not in T3_SERVERS:
        return None
    return parts[-1] if parts[-1] in T3_TOOLS else None


def check_text_read(tool, arguments):
    """Raise Blocked when a T3 Code MCP call can return issue or PR text (issue #545).

    `read_issue` always returns the body and the comments. `pull_request_read`
    passes only when one of its check parameters, `sections` (#604) or
    `include` (#638), is present, and each present one equals PR_CHECKS_ONLY.
    Without either, the tool returns a default that can hold the PR body; two
    different values and any other input fail closed.
    """
    if tool == "read_issue":
        raise Blocked("text")
    if tool != "pull_request_read":
        return
    if not isinstance(arguments, dict):
        raise Blocked("text")
    values = [arguments[key] for key in PR_CHECK_PARAMETERS if key in arguments]
    if not values or any(value != PR_CHECKS_ONLY for value in values):
        raise Blocked("text")


def check_pending_request(tool, arguments):
    """Raise Blocked when a `t3_pending_request` call can answer a worker's question (#554).

    Only the actions `list` and `read` pass; `respond`, a missing or unknown
    action, and an input that is not an object fail closed.
    """
    if tool != "t3_pending_request":
        return
    action = arguments.get("action") if isinstance(arguments, dict) else None
    if not isinstance(action, str) or action not in PENDING_READS:
        raise Blocked("respond")


def check_thread_read(tool, arguments):
    """Raise Blocked when a `t3_thread_read` call has no page size (#632).

    Without `maxCharsPerItem`, the tool gives each item in pages of 500
    characters, so a lead spent 8 calls on one worker report and stopped
    before its end. Only a positive integer passes; a missing or other
    value, and an input that is not an object, fail closed.
    """
    if tool != "t3_thread_read":
        return
    size = arguments.get("maxCharsPerItem") if isinstance(arguments, dict) else None
    if type(size) is not int or size < 1:
        raise Blocked("thread")


def check_settle(tool, arguments, cwd):
    """Raise Blocked when a `t3_thread_organize` call settles (#645) or archives (#659) a lead thread.

    Only the user settles or archives a lead thread. Such a call with no
    `threadId` acts on the calling thread, which is a lead thread in a
    recorded session. A call that names a thread of lead_threads also
    blocks. One that names another thread, such as a worker's, passes, and so
    do the other actions, such as pin, unpin, and unsettle. An input that is
    not an object and an action that is not a string block as a settle. A
    settle or archive that names a thread when the hook knows no lead thread
    or cannot read the lead state fails closed.
    """
    if tool != "t3_thread_organize":
        return
    action = arguments.get("action") if isinstance(arguments, dict) else None
    if not isinstance(action, str):
        raise Blocked("settle")
    action = action.strip().lower()
    if action not in CLOSING_ACTIONS:
        return
    thread = arguments.get("threadId")
    if not isinstance(thread, str) or not thread.strip():
        raise Blocked(action)
    try:
        leads = lead_threads(cwd)
    except Exception:
        raise Blocked(action) from None
    if not leads or thread.strip() in leads:
        raise Blocked(action)


def check_project(tool, arguments):
    """Raise Blocked when a T3 Code MCP call aims a lead at another project (#666).

    A call that names no project uses the project of the calling thread. The
    hook cannot learn the project ID of the lead, so a `projectId` key blocks
    in the input, in the `target` of `delegate_task`, and in each thread of
    `create_threads` and its `target`. An `allProjects` or a `scratch` other
    than false blocks. An input, a `target`, or a thread that is not an
    object, and `threads` that is not a list, fail closed.
    """
    if tool not in PROJECT_TOOLS:
        return
    if not isinstance(arguments, dict):
        raise Blocked("project")
    scopes = [arguments]
    if tool == "create_threads":
        threads = arguments.get("threads")
        if not isinstance(threads, list):
            raise Blocked("project")
        scopes += threads
    for scope in list(scopes):
        if isinstance(scope, dict) and "target" in scope:
            scopes.append(scope["target"])
    for scope in scopes:
        if (not isinstance(scope, dict) or PROJECT_KEY in scope
                or any(key in scope and scope[key] is not False for key in LEAVE_PROJECT_KEYS)):
            raise Blocked("project")


def check_issue(tool, arguments):
    """Raise Blocked when a `create_issue` call has no T3 thread link in its body (#732).

    The body must hold a link of THREAD_LINK whose two IDs each hold a
    UUID. The hook cannot tell which thread the link names: a Codex hook
    may lack T3CODE_THREAD_ID (#672). It cannot learn the project of the
    issue either, so the check applies in every project. An input that is
    not an object and a body that is not a string fail closed. A link only
    in the title does not count.
    """
    if tool != "create_issue":
        return
    import re

    body = arguments.get("body") if isinstance(arguments, dict) else None
    if not isinstance(body, str):
        raise Blocked("issue")
    for link in re.finditer(THREAD_LINK, body):
        if all(re.search(UUID, part) for part in link.groups()):
            return
    raise Blocked("issue")


def check_send(tool, arguments, cwd):
    """Raise Blocked when a send can reach a thread that the lead state records as flagged (#756).

    A lead sent a rephrased request to a flagged worker: it is the same flagged session. The check reads
    `t3_thread_send` and `t3_thread_send_attachments`. It accepts only one form of `threadId`: a bare thread ID
    with the ID characters of T3 Code, as `thread_key` of the step script reads it, percent-decoded and without
    regard to case. The call blocks when that key is the key of a flagged worker of a lead state in the Git
    working tree of `cwd`; the check reads each lead state there. A working tree without a lead state, as after
    `finish`, records no flag, so its sends pass. The check fails closed: an input that is not an object, a
    `threadId` in any other form, a call without an absolute cwd, and a working tree, a lead state, or a flag
    that it cannot read block.
    """
    if tool not in SENDS:
        return
    thread = arguments.get("threadId") if isinstance(arguments, dict) else None
    key = step_module().thread_key(thread, links=False) if isinstance(thread, str) else None
    if key is None:
        raise Blocked("send")
    try:
        flagged = flagged_threads(cwd)
    except Exception:
        raise Blocked("send") from None
    if key in flagged:
        raise Blocked("send")


def flagged_threads(cwd):
    """Return the thread keys of the flagged workers of each lead state in the Git working tree of `cwd`, or of
    `cwd` outside a work tree (#756). No lead state gives no key. Raise an error when the call has no absolute
    cwd, Git fails in it, or a lead folder, a lead state, or a flag cannot be read."""
    if cwd is None:
        raise ValueError("the call has no absolute cwd")
    module = step_module()
    keys = set()
    for folder in module.lead_folders(tree_top(cwd)):
        keys |= module.flagged_keys(module.load(folder))
    return keys


def lead_threads(cwd):
    """Return the IDs of the lead threads (#645), and raise an error when the lead state cannot be read.

    They are the calling thread, from `T3CODE_THREAD_ID`, and the owner of
    the lead state in the Git working tree of `cwd`, or in `cwd` outside a
    work tree. The step script, this hook's sibling, finds and reads the
    lead state.
    """
    if cwd is None:
        raise ValueError("the call has no absolute cwd")
    t3_project_lead = step_module()
    threads = {t3_project_lead.current_thread()}
    folder = t3_project_lead.find_lead(git_top(cwd) or cwd)
    if folder is not None:
        owner = t3_project_lead.load(folder).get("owner")
        threads.add(owner.strip() if isinstance(owner, str) else "")
    threads.discard("")
    return threads


def tool_paths(arguments, default):
    """Return the path arguments of a file tool call."""
    paths = []
    for key in PATH_KEYS:
        value = arguments.get(key)
        if value is not None:
            paths.append(value)
    if not paths and default is not None:
        paths.append(default)
    return paths


def check_reads(paths, cwd, saved_outputs, relay=True):
    """Raise Blocked unless `paths` is not empty and each path is in T3
    attachments, is the GTD binding, is in an installed Productivity Skills plugin,
    is in `saved_outputs`, the folder of this session's saved tool outputs or None,
    is a gtd-inbox file (#621), or, when `relay` is true, is a relay check copy
    (#743)."""
    if not paths:
        raise Blocked("read")
    for path in paths:
        resolved = resolve(path, cwd)
        if resolved is None or not (in_attachments(resolved) or resolved == gtd_binding()
                                    or (saved_outputs is not None and inside(resolved, saved_outputs))
                                    or productivity_root(resolved) is not None or gtd_file(resolved)
                                    or (relay and relay_copy(path))):
            raise Blocked("read")


def relay_copy(path):
    """Return whether `path`, as written, is a copy of the relay check (#743): the absolute path of a file named
    approval_relay.py that is this hook's sibling, or that is outside every Git work tree, as an installed copy
    is. A path that needs `~` or the working folder is none: a command in list form does not expand `~`."""
    if not isinstance(path, str) or not os.path.isabs(path) or os.path.basename(path) != RELAY_NAME:
        return False
    real = resolve(path, None)
    if real is None or os.path.basename(real) != RELAY_NAME or not os.path.isfile(real):
        return False
    return real == os.path.realpath(os.path.join(os.path.dirname(sibling_script()), RELAY_NAME)) or \
        outside_work_trees(real)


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


def in_attachments(path):
    """Return whether `path` is in T3 Code's attachments folder, where the user's files arrive."""
    return inside(path, os.path.realpath(os.path.join(os.path.expanduser("~"), ".t3", "userdata", "attachments")))


def inside(path, folder):
    """Return whether the real path `path` is `folder` or in it."""
    return path == folder or path.startswith(folder + os.sep)


def gtd_binding():
    """Return the real path of the GTD binding that gtd-inbox reads."""
    return os.path.realpath(os.path.join(os.path.expanduser("~"), ".config", "cc-toolkit", "gtd.json"))


def in_binding_folder(path):
    """Return whether `path` is in the folder of the GTD binding, under any spelling of its name."""
    try:
        return os.path.samefile(os.path.dirname(path), os.path.dirname(gtd_binding()))
    except OSError:
        return False


def productivity_root(path):
    """Return the root of the installed Productivity Skills plugin that holds `path`, or None.

    A root holds scripts/gtd_sql.py and references/gtd-cloud.md and is outside
    every Git work tree, as an installed plugin is; a developer's checkout is not.
    """
    folder = path
    while True:
        if (os.path.isfile(os.path.join(folder, "scripts", GTD_SCRIPT))
                and os.path.isfile(os.path.join(folder, "references", GTD_CONTRACT))):
            return folder if outside_work_trees(folder) else None
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def outside_work_trees(path):
    """Return whether the nearest existing folder of `path` is in no Git repository.

    Git must report "not a git repository"; any other result, such as a Git
    folder, counts as inside. A Git run that fails raises, and the hook blocks.
    """
    folder = path
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    result = git_run(folder, "rev-parse", "--is-inside-work-tree")
    return result.returncode != 0 and "not a git repository" in result.stderr


def is_gtd_json(text):
    """Return whether `text` is a GTD binding or a GTD request, as gtd_sql.py reads them."""
    import json

    try:
        value = json.loads(text)
    except ValueError:
        return False
    if not isinstance(value, dict):
        return False
    if set(value) == {"project_id", "owner_id"}:
        return all(isinstance(item, str) for item in value.values())
    return set(value) == {"request_id", "operations"} and isinstance(value["operations"], list)


def gtd_file(path):
    """Return whether the real path `path` is a gtd-inbox file (#621): a .json file outside every Git work
    tree whose content is a GTD binding or request, the content that check_gtd_write requires."""
    if not path.endswith(".json") or not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            if not is_gtd_json(handle.read(1_000_000)):
                return False
    except (OSError, ValueError):
        return False
    return outside_work_trees(path)


def check_gtd_write(name, arguments, cwd):
    """Return when the call writes one whole gtd-inbox file; raise Blocked otherwise.

    The file is a .json file at an absolute path, outside every Git work tree
    and outside the folder of the GTD binding, which changes only through
    gtd-setup. A host can resolve a relative path or `~` in its own way, so
    neither passes. The new content is a GTD binding or request, and the file
    is new or holds one already.
    """
    if not isinstance(arguments, dict):
        raise Blocked("edit")
    if name == "apply_patch":
        target = patch_file(arguments.get("command"))
    elif name in WRITE_TOOLS and not arguments.get("Append"):
        path_key, content_key = WRITE_TOOLS[name]
        target = arguments.get(path_key), arguments.get(content_key)
    else:
        target = None
    if target is None:
        raise Blocked("edit")
    path, content = target
    if not isinstance(path, str) or not os.path.isabs(path) or not isinstance(content, str):
        raise Blocked("edit")
    resolved = resolve(path, cwd)
    if (resolved is None or not resolved.endswith(".json") or in_binding_folder(resolved)
            or not is_gtd_json(content) or not outside_work_trees(resolved)):
        raise Blocked("edit")
    if os.path.lexists(resolved):
        if not os.path.isfile(resolved):
            raise Blocked("edit")
        with open(resolved, encoding="utf-8") as existing:
            if not is_gtd_json(existing.read(1_000_000)):
                raise Blocked("edit")


def patch_file(command):
    """Return (path, content) of a Codex patch that only adds one file, or None."""
    if not isinstance(command, str):
        return None
    lines = command.strip("\n").split("\n")
    if len(lines) < 3 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
        return None
    header, body = lines[1], lines[2:-1]
    if not header.startswith("*** Add File: ") or not all(line.startswith("+") for line in body):
        return None
    return header[len("*** Add File: "):].strip(), "".join(line[1:] + "\n" for line in body)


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


# Records.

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


# Shell commands.

def check_shell(arguments, key, cwd, folder, session, saved_outputs, host):
    """Return when the shell command is a lead action; raise Blocked otherwise.

    The command is `python3|python <script> <subcommand> [arguments...]`,
    `python3|python <relay check copy> --help` (#743), the gtd-inbox renderer,
    or one read command of the files that check_reads allows; a relay check
    copy counts only in a command whose words need no expansion. Only an exact
    `python3|python <script> start` refreshes the record, and only an exact
    `python3|python <script> unmark` can remove it (#612).
    """
    add_script_folder()
    from dev_skills_lib import shellwords

    session_cwd = cwd
    words, cwd = shellwords.shell_words(arguments, key, cwd)
    if not words:
        raise Blocked("shell")
    if words[0] == "uv":
        if not renderer_command(words, cwd):
            raise Blocked("shell")
        return
    if words[0] not in ("python3", "python"):
        # One read command, for a host whose reads go through the shell.
        paths = read_paths(words[0], words[1:])
        if paths is None:
            raise Blocked("shell")
        try:
            check_reads(paths, cwd, saved_outputs, relay=shellwords.literal_words(arguments, key) == words)
        except Blocked:
            raise Blocked("shell") from None
        return
    if words[2:] == ["--help"] and shellwords.literal_words(arguments, key) == words and relay_copy(words[1]):
        return  # The lead reads the relay form that a worker's check accepts (#743).
    if len(words) < 3 or not is_step(words[2]) or not step_script(words, cwd):
        raise Blocked("shell")
    if words[2:] == ["unmark"]:
        check_unmark(cwd, session_cwd, folder, session, host)
    elif words[2:] == ["start"]:
        try:
            write_record(folder, session)
        except OSError:
            pass  # The record exists; a failed refresh does not stop the step.


def renderer_command(words, cwd):
    """Return whether `words` run gtd_sql.py of an installed Productivity Skills plugin:
    `uv run --no-project [uv options] python|python3 <script> [arguments...]`.

    Without --no-project, uv would create an environment in a project folder,
    and a --python value other than a version could name any program.
    """
    import re

    if words[:2] != ["uv", "run"]:
        return False
    index, options = 2, []
    while index < len(words) and words[index].startswith("-"):
        if words[index] == "--python" and index + 1 < len(words):
            options.append("--python=" + words[index + 1])
            index += 2
        else:
            options.append(words[index])
            index += 1
    if "--no-project" not in options:
        return False
    for option in options:
        if option.startswith("--python="):
            if re.fullmatch(r"(?:>=|<=|==|~=|>|<)?\d+(?:\.\d+){0,2}", option[len("--python="):]) is None:
                return False
        elif option != "--no-project" and option not in UV_OPTIONS:
            return False
    if index + 1 >= len(words) or words[index] not in ("python", "python3"):
        return False
    path = resolve(words[index + 1], cwd)
    if path is None or os.path.basename(path) != GTD_SCRIPT:
        return False
    root = os.path.dirname(os.path.dirname(path))
    return os.path.basename(os.path.dirname(path)) == "scripts" and productivity_root(path) == root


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


def read_paths(program, args):
    """Return the file arguments of one simple read command, or None."""
    if program == "sed":
        return sed_paths(args)
    if program == "grep":
        return grep_paths(args)
    flags = {"cat": "AbeEnstTuv", "wc": "clmwL", "ls": "1@aAcdFghilLnoprRsStu"}.get(program)
    if flags is None and program not in ("head", "tail"):
        return None
    paths = []
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if paths or word == "-" or not word.startswith("-"):
            if word.startswith("-"):
                return None
            paths.append(word)
        elif word == "--":
            paths.extend(args[index:])
            break
        elif flags is not None:
            if not set(word[1:]) <= set(flags):
                return None
        elif word[1:].isdigit() or word in ("-q", "-v"):
            continue
        elif word[1:2] in ("n", "c"):
            value = word[2:]
            if not value:
                if index >= len(args):
                    return None
                value = args[index]
                index += 1
            if not value.lstrip("+-").isdigit():
                return None
        else:
            return None
    return paths or None


def grep_paths(args):
    """Return the file arguments of a grep command, or None."""
    flags = set("EFGHhiIlLnorRsvwxcqzaU")
    pattern_given = False
    paths = []
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if word == "--":
            rest = args[index:]
            if not pattern_given and rest:
                pattern_given = True
                rest = rest[1:]
            paths.extend(rest)
            break
        if not word.startswith("-") or word == "-":
            if word == "-":
                return None
            if pattern_given:
                paths.append(word)
            else:
                pattern_given = True
            continue
        if paths or word.startswith("--"):
            return None
        letters = word[1:]
        while letters:
            letter, letters = letters[0], letters[1:]
            if letter in flags:
                continue
            if letter not in "eABCm":
                return None
            value = letters
            letters = ""
            if not value:
                if index >= len(args):
                    return None
                value = args[index]
                index += 1
            if letter == "e":
                pattern_given = True
            elif not value.isdigit():
                return None
    return paths if pattern_given and paths else None


def sed_paths(args):
    """Return the file arguments of `sed -n <print-only script> <file>...`, or None."""
    import re

    if len(args) >= 2 and args[0] == "-n" and args[1] == "-e":
        args = ["-n"] + args[2:]
    if len(args) < 3 or args[0] != "-n":
        return None
    address = r"(?:\d+|\$|/(?:[^/\\\n]|\\.)*/)"
    command = rf"\s*(?:{address}(?:\s*,\s*{address})?\s*)?p\s*"
    if re.fullmatch(rf"{command}(?:[;\n]{command})*;?\s*", args[1]) is None:
        return None
    paths = args[2:]
    if paths[0] == "--":
        paths = paths[1:]
    if not paths or any(path.startswith("-") for path in paths):
        return None
    return paths


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
