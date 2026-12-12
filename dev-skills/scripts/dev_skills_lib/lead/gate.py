"""The gate of t3_project_lead_hook.py: the checks of each tool call of a recorded lead session.

The hook imports this module inside its gate function, after its fast path, so that a missing module blocks only the
calls of a recorded session. The host runs the hook as __main__, so this module imports no hook: each function that
needs a name of the hook, such as Blocked, a tool table, or step_module, takes the hook module as its first argument.
"""
from __future__ import annotations

import json
import os
import re

from dev_skills_lib import shellwords

# The relay check that a worker's brief names; a lead may read it and run its --help (#743).
RELAY_NAME = "approval_relay.py"
# The key that names a project, and the keys that leave it (#666). A call without these keys uses the project
# of the calling thread.
PROJECT_KEY = "projectId"
LEAVE_PROJECT_KEYS = ("allProjects", "scratch")
# The T3 thread link of a source thread (#732), in the form that delegate_task and t3_thread_read return:
# t3-thread://v2/<environmentId>/<threadId>. In T3 Code, an environment ID is a UUID, and a thread ID is a UUID
# or holds UUIDs, as thread:delegated-task:command%3Amcp%3A<UUID>%3Adelegate-task%3A<UUID> does. So each ID has
# only letters, digits, and "._~:%-", and it must hold a UUID: neither a placeholder nor a made-up ID passes. No
# scheme character comes before the link, and no ID character or third path part comes after it.
THREAD_LINK = r"(?<![A-Za-z0-9+.-])t3-thread://v2/([A-Za-z0-9._~:%-]+)/([A-Za-z0-9._~:%-]+)(?![A-Za-z0-9._~:%/-])"
UUID = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
# The t3_pending_request actions that answer nothing (#554).
PENDING_READS = frozenset({"list", "read"})
# T3 Code MCP servers, with "-" read as "_" (issue #545): Claude Code and Codex name a tool
# mcp__<server>__<tool>, and Codex can put an environment segment after mcp__. The check
# parameters of pull_request_read in T3 Code builds, sections (#604) and include (#638), and the one
# value with which the tool returns no PR text. A list, because JSON gives one.
T3_SERVERS = frozenset({"t3_code", "t3_code_direct", "claude_ai_T3_Code"})
PR_CHECK_PARAMETERS = ("sections", "include")
PR_CHECKS_ONLY = ["checks"]
# The t3_thread_organize actions that take a thread off the user's active list: only the user does them to a
# lead thread (#645, #659).
CLOSING_ACTIONS = ("settle", "archive")
CHECK_EVIDENCE = "Keep the worker pinned. Check the lead state, the absolute cwd and the bare threadId."
# Path arguments: Claude Code first, then Antigravity.
PATH_KEYS = ("file_path", "notebook_path", "path", "AbsolutePath", "Path", "File", "FilePath",
             "TargetFile", "DirectoryPath", "SearchPath", "SearchDirectory")
# gtd-inbox (issue #531): the renderer, its contract, and the uv options that
# may come with the required --no-project. The contract is
# productivity-skills/references/gtd-cloud.md; the GTD JSON checks below
# follow the validation of productivity-skills/scripts/gtd_sql.py.
GTD_SCRIPT = "gtd_sql.py"
GTD_CONTRACT = "gtd-cloud.md"
UV_OPTIONS = frozenset({"--no-cache", "--offline", "-q", "--quiet"})
# Each agent capture of a lead names the lead thread in its Source line (#973). The hook reads the line as
# `read --source` of gtd_sql.py does: a line of the notes that starts with "Source:" after white space, with this
# exact case, whose words split at white space and at the marks around a link and lose a trailing punctuation mark.
# Only ASCII white space counts: the PostgreSQL class [[:space:]] of `read --source` depends on the database
# locale, and each locale holds the ASCII white space. So the hook finds no link that `read --source` cannot find.
SOURCE_LINE = re.compile(r"\s*Source:(.*)", re.ASCII)
SOURCE_SEPARATORS = re.compile(r"[][\s<>()*`\"']+", re.ASCII)
SOURCE_TRAILERS = ".,;:!?"


def gate(hook, payload, host, folder, session):
    """Return when the call is a lead action; raise Blocked otherwise."""
    name, arguments = hook.tool_call(payload, host)
    if name in hook.AGENT_TOOLS or name.endswith("spawn_agent"):
        raise hook.Blocked("agent")
    if name in hook.QUESTION_TOOLS:
        raise hook.Blocked("question")
    tool = t3_tool(hook, name)
    cwd = hook.payload_cwd(payload)
    saved_outputs = tool_results(hook, payload, host, session)
    check_text_read(hook, tool, arguments)
    check_pending_request(hook, tool, arguments)
    check_thread_read(hook, tool, arguments)
    check_settle(hook, tool, arguments, cwd)
    check_project(hook, tool, arguments)
    if tool == "delegate_task":
        from dev_skills_lib.lead.brief import missing_lines

        task = arguments.get("task")
        if not isinstance(task, str) or not task.strip():
            raise hook.Blocked("brief", "Give delegate_task a nonempty task string.")
        missing = missing_lines(hook.step_module(), task)
        if missing:
            raise hook.Blocked("brief", "Copy these missing instructions:\n" + "\n".join(missing))
    check_issue(hook, tool, arguments)
    check_send(hook, tool, arguments, cwd)
    if name in hook.EDIT_TOOLS:
        # Only t3_project_lead.py writes the lead state; the lead writes only gtd-inbox files.
        check_gtd_write(hook, name, arguments, cwd)
        return
    if name in hook.SHELL_TOOLS:
        kind = "shell"
    elif name in hook.READ_TOOLS:
        kind = "read"
    else:
        return  # Other MCP tools and all other tools pass.
    if not isinstance(arguments, dict):
        raise hook.Blocked(kind)
    if kind == "shell":
        check_shell(hook, arguments, hook.SHELL_TOOLS[name], cwd, folder, session, saved_outputs, host)
        return
    if name == "Glob":
        pattern = arguments.get("pattern")
        if not isinstance(pattern, str) or pattern.startswith(("/", "~")) or ".." in pattern.split("/"):
            raise hook.Blocked(kind)
    default = cwd if name in ("Grep", "Glob") else None
    check_reads(hook, tool_paths(arguments, default), cwd, saved_outputs)


def tool_results(hook, payload, host, session):
    """Return the real path of the folder of tool outputs that Claude Code saved for this session, or None
    (#621).

    Claude Code keeps a session's transcript at <folder>/<session>.jsonl and saves a tool output over its
    inline limit in <folder>/<session>/tool-results/. A payload without such a transcript path, as from
    Codex or Antigravity, gives None.
    """
    path = payload.get("transcript_path")
    if (host == hook.ANTIGRAVITY or not isinstance(path, str) or not os.path.isabs(path)
            or os.path.basename(path) != session + ".jsonl"):
        return None
    return os.path.realpath(os.path.join(os.path.dirname(path), session, "tool-results"))


def t3_tool(hook, name):
    """Return the tool name of a T3 Code MCP call of T3_TOOLS, such as `read_issue`, or None.

    The name is mcp__[<segments>__]<server>__<tool>, where Codex can add an
    environment segment before the server. Another T3 Code tool gives None,
    so no check acts on it (#692).
    """
    if name == "mcp__codex_apps__t3_code_t3_thread_organize":
        return "t3_thread_organize"
    parts = name.split("__")
    if len(parts) < 3 or parts[0] != "mcp" or parts[-2].replace("-", "_") not in T3_SERVERS:
        return None
    return parts[-1] if parts[-1] in hook.T3_TOOLS else None


def check_text_read(hook, tool, arguments):
    """Raise Blocked when a T3 Code MCP call can return issue or PR text (issue #545).

    `read_issue` always returns the body and the comments. `pull_request_read`
    passes only when one of its check parameters, `sections` (#604) or
    `include` (#638), is present, and each present one equals PR_CHECKS_ONLY.
    Without either, the tool returns a default that can hold the PR body; two
    different values and any other input fail closed.
    """
    if tool == "read_issue":
        raise hook.Blocked("text")
    if tool != "pull_request_read":
        return
    if not isinstance(arguments, dict):
        raise hook.Blocked("text")
    values = [arguments[key] for key in PR_CHECK_PARAMETERS if key in arguments]
    if not values or any(value != PR_CHECKS_ONLY for value in values):
        raise hook.Blocked("text")


def check_pending_request(hook, tool, arguments):
    """Raise Blocked when a `t3_pending_request` call can answer a worker's question (#554).

    Only the actions `list` and `read` pass; `respond`, a missing or unknown
    action, and an input that is not an object fail closed.
    """
    if tool != "t3_pending_request":
        return
    action = arguments.get("action") if isinstance(arguments, dict) else None
    if not isinstance(action, str) or action not in PENDING_READS:
        raise hook.Blocked("respond")


def check_thread_read(hook, tool, arguments):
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
        raise hook.Blocked("thread")


def check_settle(hook, tool, arguments, cwd):
    """Only the user settles or archives a lead. A missing threadId targets the caller.

    T3 can settle a worker as soon as the lead unpins it. Check decision evidence before
    each release and keep the worker pinned when the check fails.
    """
    if tool != "t3_thread_organize":
        return
    action = arguments.get("action") if isinstance(arguments, dict) else None
    if not isinstance(action, str):
        raise hook.Blocked("settle")
    action = action.strip().lower()
    if action not in CLOSING_ACTIONS and action != "unpin":
        return
    thread = arguments.get("threadId")
    if not isinstance(thread, str) or not thread.strip():
        if action == "unpin":
            raise hook.Blocked("evidence", CHECK_EVIDENCE)
        raise hook.Blocked(action)
    thread = thread.strip()
    try:
        key = hook.step_module().thread_key
        worker = key(thread, links=False)
        if worker is None:
            raise hook.Blocked("evidence", CHECK_EVIDENCE)
        leads = hook.lead_threads(cwd, worker)
    except hook.Blocked:
        raise
    except Exception:
        raise hook.Blocked("evidence", CHECK_EVIDENCE) from None
    if action in CLOSING_ACTIONS and (not leads or any(key(lead) == worker for lead in leads)):
        raise hook.Blocked(action)


def check_project(hook, tool, arguments):
    """Raise Blocked when a T3 Code MCP call aims a lead at another project (#666).

    A call that names no project uses the project of the calling thread. The
    hook cannot learn the project ID of the lead, so a `projectId` key blocks
    in the input, in the `target` of `delegate_task`, and in each thread of
    `create_threads` and its `target`. An `allProjects` or a `scratch` other
    than false blocks. An input, a `target`, or a thread that is not an
    object, and `threads` that is not a list, fail closed.
    """
    if tool not in hook.PROJECT_TOOLS:
        return
    if not isinstance(arguments, dict):
        raise hook.Blocked("project")
    scopes = [arguments]
    if tool == "create_threads":
        threads = arguments.get("threads")
        if not isinstance(threads, list):
            raise hook.Blocked("project")
        scopes += threads
    for scope in list(scopes):
        if isinstance(scope, dict) and "target" in scope:
            scopes.append(scope["target"])
    for scope in scopes:
        if (not isinstance(scope, dict) or PROJECT_KEY in scope
                or any(key in scope and scope[key] is not False for key in LEAVE_PROJECT_KEYS)):
            raise hook.Blocked("project")


def check_issue(hook, tool, arguments):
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
    body = arguments.get("body") if isinstance(arguments, dict) else None
    if not isinstance(body, str):
        raise hook.Blocked("issue")
    if not any(is_thread_link(link) for link in re.finditer(THREAD_LINK, body)):
        raise hook.Blocked("issue")


def is_thread_link(match):
    """Return whether a match of THREAD_LINK holds a UUID in each of its two IDs."""
    return match is not None and all(re.search(UUID, part) for part in match.groups())


def check_captures(hook, operations):
    """Raise Blocked unless each inbox create of `operations` names a thread in a Source line of its notes.

    A create whose `data.kind` is `inbox` needs notes with a Source line that holds a word of THREAD_LINK with a
    UUID in each ID, as `read --source` splits the line. The hook cannot tell which thread the link names (#672).
    Other operations pass: gtd_sql.py validates them. Operations that are not a list of objects fail closed.
    """
    if not isinstance(operations, list) or not all(isinstance(operation, dict) for operation in operations):
        raise hook.Blocked("capture")
    for operation in operations:
        data = operation.get("data")
        if operation.get("op") == "create" and isinstance(data, dict) and data.get("kind") == "inbox" \
                and not has_source_link(data.get("notes")):
            raise hook.Blocked("capture")


def is_capture_source(value):
    """Require a whole thread link with complete percent escapes in both IDs."""
    return is_thread_link(re.fullmatch(THREAD_LINK, value)) and not re.search(r"%(?![0-9A-Fa-f]{2})", value)


def has_source_link(notes):
    """Return whether `notes` has a Source line with a T3 thread link as one word."""
    if not isinstance(notes, str):
        return False
    for line in notes.split("\n"):
        match = SOURCE_LINE.match(line)
        if match and any(is_capture_source(word.rstrip(SOURCE_TRAILERS))
                         for word in SOURCE_SEPARATORS.split(match.group(1))):
            return True
    return False


def check_prepare(hook, arguments):
    """Raise Blocked when the gtd_sql.py `arguments` run a prepare whose captures name no thread.

    gtd_sql.py takes `--config <path>` or `--config=<path>` before its command, and `prepare` takes the request
    file and the operations or a single help flag. A command other than prepare passes. Other forms, such as an
    abbreviated option or extra words, fail closed, and so do operations that are not JSON.
    """
    rest = arguments
    if rest[:1] == ["--config"]:
        if "prepare" in rest and (not rest[1] or rest[1].startswith("-")):
            raise hook.Blocked("capture")
        rest = rest[2:]
    elif rest[:1] and rest[0].startswith("--config="):
        if "prepare" in rest and rest[0] == "--config=":
            raise hook.Blocked("capture")
        rest = rest[1:]
    if rest[:1] != ["prepare"]:
        if rest[:1] and rest[0].startswith("-") and "prepare" in rest:
            raise hook.Blocked("capture")
        return
    if rest in (["prepare", "--help"], ["prepare", "-h"]):
        return
    if len(rest) != 3 or rest[1].startswith("-"):
        raise hook.Blocked("capture")
    try:
        operations = json.loads(rest[2])
    except ValueError:
        raise hook.Blocked("capture") from None
    check_captures(hook, operations)


def check_send(hook, tool, arguments, cwd):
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
    if tool not in hook.SENDS:
        return
    thread = arguments.get("threadId") if isinstance(arguments, dict) else None
    key = hook.step_module().thread_key(thread, links=False) if isinstance(thread, str) else None
    if key is None:
        raise hook.Blocked("send")
    try:
        flagged = flagged_threads(hook, cwd)
    except Exception:
        raise hook.Blocked("send") from None
    if key in flagged:
        raise hook.Blocked("send")


def flagged_threads(hook, cwd):
    """Return the thread keys of the flagged workers of each lead state in the Git working tree of `cwd`, or of
    `cwd` outside a work tree (#756). No lead state gives no key. Raise an error when the call has no absolute
    cwd, Git fails in it, or a lead folder, a lead state, or a flag cannot be read."""
    if cwd is None:
        raise ValueError("the call has no absolute cwd")
    module = hook.step_module()
    keys = set()
    for folder in module.lead_folders(hook.tree_top(cwd)):
        keys |= module.flagged_keys(module.load(folder))
    return keys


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


def check_reads(hook, paths, cwd, saved_outputs, relay=True, shell_paths=None):
    """Raise Blocked unless `paths` is not empty and each path is in T3
    attachments, is the GTD binding, is in an installed Productivity Skills plugin,
    is in `saved_outputs`, the folder of this session's saved tool outputs or None,
    is a gtd-inbox file (#621), or, when `relay` is true, is a relay check copy
    (#743)."""
    if not paths:
        raise hook.Blocked("read")
    for index, path in enumerate(paths):
        resolved = hook.resolve(path, cwd)
        if resolved is None or not (in_attachments(resolved) or resolved == gtd_binding()
                                    or (saved_outputs is not None and inside(resolved, saved_outputs))
                                    or productivity_root(hook, resolved) is not None or gtd_file(hook, resolved)
                                    or (relay and relay_copy(hook, path))):
            if shell_paths:
                raise hook.Blocked("read", f"A lead may not read {shell_paths[index]!r}. ")
            raise hook.Blocked("read")


def relay_copy(hook, path):
    """Return whether `path`, as written, is a copy of the relay check (#743): the absolute path of a file named
    approval_relay.py that is a sibling of the hook, or that is outside every Git work tree, as an installed copy
    is. A path that needs `~` or the working folder is none: a command in list form does not expand `~`."""
    if not isinstance(path, str) or not os.path.isabs(path) or os.path.basename(path) != RELAY_NAME:
        return False
    real = hook.resolve(path, None)
    if real is None or os.path.basename(real) != RELAY_NAME or not os.path.isfile(real):
        return False
    return real == os.path.realpath(os.path.join(os.path.dirname(hook.sibling_script()), RELAY_NAME)) or \
        outside_work_trees(hook, real)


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


def productivity_root(hook, path):
    """Return the root of the installed Productivity Skills plugin that holds `path`, or None.

    A root holds scripts/gtd_sql.py and references/gtd-cloud.md and is outside
    every Git work tree, as an installed plugin is; a developer's checkout is not.
    """
    folder = path
    while True:
        if (os.path.isfile(os.path.join(folder, "scripts", GTD_SCRIPT))
                and os.path.isfile(os.path.join(folder, "references", GTD_CONTRACT))):
            return folder if outside_work_trees(hook, folder) else None
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def outside_work_trees(hook, path):
    """Return whether the nearest existing folder of `path` is in no Git repository.

    Git must report "not a git repository"; any other result, such as a Git
    folder, counts as inside. A Git run that fails raises, and the hook blocks.
    """
    folder = path
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    result = hook.git_run(folder, "rev-parse", "--is-inside-work-tree")
    return result.returncode != 0 and "not a git repository" in result.stderr


def is_gtd_json(text):
    """Return whether `text` is a GTD binding or a GTD request, as gtd_sql.py reads them."""
    try:
        value = json.loads(text)
    except ValueError:
        return False
    if not isinstance(value, dict):
        return False
    if set(value) == {"project_id", "owner_id"}:
        return all(isinstance(item, str) for item in value.values())
    return set(value) == {"request_id", "operations"} and isinstance(value["operations"], list)


def gtd_file(hook, path):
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
    return outside_work_trees(hook, path)


def check_gtd_write(hook, name, arguments, cwd):
    """Return when the call writes one whole gtd-inbox file; raise Blocked otherwise.

    The file is a .json file at an absolute path, outside every Git work tree
    and outside the folder of the GTD binding, which changes only through
    gtd-setup. A host can resolve a relative path or `~` in its own way, so
    neither passes. The new content is a GTD binding or request, and the file
    is new or holds one already.
    """
    if not isinstance(arguments, dict):
        raise hook.Blocked("edit")
    if name == "apply_patch":
        target = patch_file(arguments.get("command"))
    elif name in hook.WRITE_TOOLS and not arguments.get("Append"):
        path_key, content_key = hook.WRITE_TOOLS[name]
        target = arguments.get(path_key), arguments.get(content_key)
    else:
        target = None
    if target is None:
        raise hook.Blocked("edit")
    path, content = target
    if not isinstance(path, str) or not os.path.isabs(path) or not isinstance(content, str):
        raise hook.Blocked("edit")
    resolved = hook.resolve(path, cwd)
    if (resolved is None or not resolved.endswith(".json") or in_binding_folder(resolved)
            or not is_gtd_json(content) or not outside_work_trees(hook, resolved)):
        raise hook.Blocked("edit")
    if os.path.lexists(resolved):
        if not os.path.isfile(resolved):
            raise hook.Blocked("edit")
        with open(resolved, encoding="utf-8") as existing:
            if not is_gtd_json(existing.read(1_000_000)):
                raise hook.Blocked("edit")
    request = json.loads(content)
    if "operations" in request:
        check_captures(hook, request["operations"])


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


def check_shell(hook, arguments, key, cwd, folder, session, saved_outputs, host):
    """Return when the shell command is a lead action; raise Blocked otherwise.

    The command is `python3|python <script> <subcommand> [arguments...]`,
    `python3|python <relay check copy> --help` (#743), the gtd-inbox renderer,
    or one read command of the files that check_reads allows; a relay check
    copy counts only in a command whose words need no expansion. Only an exact
    `python3|python <script> start` refreshes the record, and only an exact
    `python3|python <script> unmark` can remove it (#612).
    """
    session_cwd = cwd
    words, cwd = shellwords.shell_words(arguments, key, cwd)
    if not words:
        raise hook.Blocked("shell")
    if words[0] == "uv":
        arguments = renderer_arguments(hook, words, cwd)
        if arguments is None:
            raise hook.Blocked("shell")
        check_prepare(hook, arguments)
        return
    if words[0] not in ("python3", "python"):
        # One read command, for a host whose reads go through the shell.
        paths = read_paths(words[0], words[1:])
        if paths is None:
            raise hook.Blocked("shell")
        literal = shellwords.literal_words(arguments, key)
        check_reads(hook, paths, cwd, saved_outputs, relay=literal == words,
                    shell_paths=literal_read_paths(words, literal, paths))
        return
    if words[2:] == ["--help"] and shellwords.literal_words(arguments, key) == words and relay_copy(hook, words[1]):
        return  # The lead reads the relay form that a worker's check accepts (#743).
    if len(words) < 3 or not hook.is_step(words[2]) or not hook.step_script(words, cwd):
        raise hook.Blocked("shell")
    if words[2:] == ["unmark"]:
        check_unmark(hook, cwd, session_cwd, folder, session, host)
    elif words[2:] == ["start"]:
        try:
            hook.write_record(folder, session)
        except OSError:
            pass  # The record exists; a failed refresh does not stop the step.


def check_unmark(hook, cwd, session_cwd, folder, session, host):
    """Remove the record of `session` when this thread is not the lead (#612); raise Blocked otherwise.

    unmark_refusal of the step script decides, with T3CODE_THREAD_ID of the hook's environment, and for a
    Codex hook also with `session`, which the owner sessions of a lead state list (#672). The record
    covers the whole session, so the call must run in the session's cwd: a Codex `workdir` or an
    Antigravity `Cwd` could name a folder of another repository. The check fails closed: without an
    absolute cwd, in another folder, or when the check fails, the record stays.
    """
    if cwd is None or session_cwd is None:
        raise hook.Blocked("unmark", "the call has no absolute cwd")
    if os.path.realpath(cwd) != os.path.realpath(session_cwd):
        raise hook.Blocked("unmark", "the call names a folder other than the session's cwd")
    try:
        lead = hook.step_module()
        reason = lead.unmark_refusal(hook.tree_top(cwd), lead.current_thread(), session if host == hook.CODEX else None)
    except Exception as error:
        reason = f"the hook could not check the lead states ({type(error).__name__}: {error})"
    if reason is not None:
        raise hook.Blocked("unmark", reason)
    try:
        os.unlink(os.path.join(folder, session))
    except FileNotFoundError:
        pass


def renderer_arguments(hook, words, cwd):
    """Return the arguments after the script when `words` run gtd_sql.py of an installed Productivity Skills
    plugin, `uv run --no-project [uv options] python|python3 <script> [arguments...]`; else None.

    Without --no-project, uv would create an environment in a project folder,
    and a --python value other than a version could name any program.
    """
    if words[:2] != ["uv", "run"]:
        return None
    index, options = 2, []
    while index < len(words) and words[index].startswith("-"):
        if words[index] == "--python" and index + 1 < len(words):
            options.append("--python=" + words[index + 1])
            index += 2
        else:
            options.append(words[index])
            index += 1
    if "--no-project" not in options:
        return None
    for option in options:
        if option.startswith("--python="):
            if re.fullmatch(r"(?:>=|<=|==|~=|>|<)?\d+(?:\.\d+){0,2}", option[len("--python="):]) is None:
                return None
        elif option != "--no-project" and option not in UV_OPTIONS:
            return None
    if index + 1 >= len(words) or words[index] not in ("python", "python3"):
        return None
    path = hook.resolve(words[index + 1], cwd)
    if path is None or os.path.basename(path) != GTD_SCRIPT:
        return None
    root = os.path.dirname(os.path.dirname(path))
    if os.path.basename(os.path.dirname(path)) != "scripts" or productivity_root(hook, path) != root:
        return None
    return words[index + 2:]


def literal_read_paths(words, literal, paths):
    """Keep expanded variables private when reporting a refused shell path."""
    if not literal or len(literal) != len(words):
        return None
    # Match from the end to skip a grep pattern equal to a path and a -- between files.
    names = []
    for word, name in zip(reversed(words), reversed(literal)):
        if word == paths[-1 - len(names)]:
            names.append(name)
            if len(names) == len(paths):
                return names[::-1]
    return None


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
