"""The lead state of t3_project_lead.py: its folder and files, the life-cycle states of a task, the owner thread,
its Codex sessions and the records of start, and the commands init, takeover, unmark, and finish. with_period and
recommendations are here too, so that github.py imports them without the script.

t3_project_lead.py, the other modules of this package, and cleanup_plan.py import this module. Python puts the
folder of the script first on sys.path, so planning_folder.py, a sibling of the script, imports too.
"""
from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import planning_folder
from dev_skills_lib import gitx, jsonstate

STATE_FILE = "state.json"
EVENTS_FILE = "events.jsonl"
LOCK_FILE = ".lock"
# Schema 1 keeps each later field optional, such as "owner", "takeover_due", "owner_sessions", "step_chain", and the
# "recommend_lines" of an item, so that older code still reads it.
SCHEMA = 1
# The field with the steps in progress; steps.py records them.
STEP_CHAIN = "step_chain"
THREAD_VARIABLE = "T3CODE_THREAD_ID"
# Codex sets it for shell commands; its hook payload's session_id has the same value (#672).
SESSION_VARIABLE = "CODEX_SESSION_ID"
OWNER_SESSION_LIMIT = 10
RECOVERY = ("Recovery of a flagged lead: start a new thread bound to this worktree with t3_thread_launch "
            "and workspaceStrategy existing_worktree, on another model. In it, run start, then takeover. "
            "Do not fork the flagged thread: a fork copies the flagged context. Do not delete the flagged "
            "thread before the takeover.")
# What the lookup, the init refusal, and a change refusal in another worktree say about a lead state there.
CONTINUE = ("Continue that lead in its own worktree. A lead can continue in three ways: change the provider "
            "of the lead thread; fork the lead thread; or start a thread with t3_thread_launch and "
            "workspaceStrategy existing_worktree with the worktree that the list names. In a fork or a new "
            "thread, run start, then takeover.")
NOT_A_REPOSITORY = "not a git repository"
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
FOLDER = re.compile(r"\d{8}-lead-[a-z0-9][a-z0-9-]*")

PLANNED, PAUSED, RUNNING, PR_OPEN, MERGED = "planned", "paused", "running", "pr-open", "merged"
VERIFIED, CLOSED_OUT, SETTLED, CANCELLED = "verified", "closed-out", "settled", "cancelled"
# A task whose result the lead accepted.
ACCEPTED = (VERIFIED, CLOSED_OUT, SETTLED)
# A task whose worker may still run.
ACTIVE = (RUNNING, PR_OPEN)
# A task that needs no more work: accepted or cancelled.
DONE = ACCEPTED + (CANCELLED,)
# The states that the compact view counts, in life-cycle order.
OTHER_STATES = (PLANNED, PAUSED, MERGED, VERIFIED, CLOSED_OUT, CANCELLED, SETTLED)


class Refused(Exception):
    """The command is not allowed in the current lead state."""


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str) -> datetime.datetime:
    return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def working_tree_top() -> str:
    """Return the top of the Git working tree that holds the current folder, or the folder."""
    cwd = os.getcwd()
    try:
        result = gitx.run(cwd, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError):
        return cwd
    # git ends the path with a line break; the path itself can end in a space (#838).
    top = result.stdout.rstrip("\n")
    return top if result.returncode == 0 and top else cwd


def outside_work_trees(folder: str) -> bool:
    """Return whether Git says that no Git work tree holds `folder`. Another Git failure returns False."""
    try:
        result = gitx.run(folder, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode != 0 and NOT_A_REPOSITORY in result.stderr


def lead_folders(top: str) -> list[str]:
    """Return the lead folders in `top`: .scratch/<YYYYMMDD>-lead-<slug>/ with a state file.

    planning_folder.py lists .scratch (#599). A missing .scratch or state file is no lead folder.
    Raise planning_folder.Failed when .scratch or a lead folder cannot be read, also when .scratch is
    a file, because a lead state may then exist; cleanup_plan.py keeps every worktree in that case.
    """
    found = []
    for folder in planning_folder.list_folders(top):
        if not FOLDER.fullmatch(os.path.basename(folder)):
            continue
        try:
            path = os.path.join(folder, STATE_FILE)
            if not stat.S_ISREG(os.lstat(path).st_mode):
                raise planning_folder.Failed(f"expected a regular lead state file at {path}")
            found.append(folder)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise planning_folder.Failed(f"cannot read {folder}: {error}") from None
    return found


def find_lead(top: str) -> str | None:
    """Return the lead folder in `top`, or None. More than one is an error."""
    try:
        folders = lead_folders(top)
    except planning_folder.Failed as error:
        raise Refused(f"cannot look for a lead state: {error}") from None
    if len(folders) > 1:
        raise Refused(f"more than one lead state in {os.path.join(top, '.scratch')}: {', '.join(folders)}")
    return folders[0] if folders else None


def worktree_tops(top: str) -> list[str]:
    """Return the top of each worktree of the repository that holds `top`; raise OSError on failure."""
    try:
        result = gitx.run(top, "worktree", "list", "--porcelain")
    except subprocess.SubprocessError as error:
        raise OSError(str(error)) from None
    if result.returncode:
        raise OSError((result.stderr.strip().splitlines() or [f"git exited {result.returncode}"])[0])
    return [line[len("worktree "):] for line in result.stdout.splitlines() if line.startswith("worktree ")]


def last_change(folder: str, state: dict) -> str:
    """Return the time of the last event in the history, else the time that the state was created."""
    try:
        with open(os.path.join(folder, EVENTS_FILE), encoding="utf-8") as handle:
            lines = [line for line in handle.read().splitlines() if line.strip()]
        return json.loads(lines[-1])["time"]
    except (OSError, IndexError, KeyError, TypeError, ValueError):
        return state.get("created") or "unknown"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def summary_line(folder: str, tree: str) -> str:
    """Return one line on the lead state in `folder` of worktree `tree`, for the lookup."""
    try:
        state = load(folder)
        owner = state.get("owner") or "no owner"
        open_tasks = sum(task["state"] not in (CLOSED_OUT, SETTLED) for task in state["tasks"])
        return (f"- {folder}: slug {state['slug']}, owner {owner}, last change {last_change(folder, state)}, "
                f"{plural(open_tasks, 'open task')}, {plural(len(state['items']), 'waiting item')}. "
                f"Worktree: {tree}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, Refused) as error:
        return f"- {folder}: cannot read the lead state ({error!r}). Worktree: {tree}"


def other_lead_lines(top: str) -> list[str]:
    """Return one line for each lead state in the other worktrees of the repository, read-only.

    A folder outside every Git work tree has no other worktree. Raise OSError when Git cannot list the
    worktrees.
    """
    if outside_work_trees(top):
        return []
    lines = []
    here = os.path.realpath(top)
    for tree in worktree_tops(top):
        if os.path.realpath(tree) == here:
            continue
        try:
            folders = lead_folders(tree)
        except planning_folder.Failed as error:
            lines.append(f"- Cannot look for a lead state: {error}. Worktree: {tree}")
            continue
        if len(folders) > 1:
            lines.append(f"- More than one lead state in {os.path.join(tree, '.scratch')}: "
                         f"{', '.join(folders)}. Worktree: {tree}")
        elif folders:
            lines.append(summary_line(folders[0], tree))
    return lines


def load(folder: str) -> dict:
    with open(os.path.join(folder, STATE_FILE), encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("schema") != SCHEMA:
        raise Refused(f"unknown lead state schema in {folder}")
    return state


class DashboardError(Exception):
    """The lead must pause until both generated files are current."""

    SAVED = "The state was saved. Do not repeat the change. "
    RETRY = "Pause until repaired. Run start to retry."

    @classmethod
    def matches(cls, message: str, folder: str) -> bool:
        """A failure can clear between the command and Stop. Preserve its saved-state notice."""
        text = message.strip().removeprefix("t3_project_lead: ")
        for name in (STATE_FILE, EVENTS_FILE, "history.md", "dashboard.md"):
            prefix = f"Dashboard sync failed for {os.path.join(folder, name)}: "
            if text.startswith(prefix) and text.endswith(cls.RETRY):
                detail = text[len(prefix):-len(cls.RETRY)].removesuffix(cls.SAVED)
                return bool(re.fullmatch(r"[^\r\n]+\. ", detail))
        return False


def migrate_results(folder: str, state: dict) -> bool:
    """Recover verification order in memory. Retry missing events when the log returns."""
    from dev_skills_lib.lead.tasks import accepted
    from dev_skills_lib.lead.view import read_history

    tasks = {task["name"]: task for task in state["tasks"] if accepted(task)}
    if all("verified_order" in task for task in tasks.values()):
        return False
    order = 0
    changed = False
    for event in read_history(folder):
        if event.get("command") != "task verified":
            continue
        task = tasks.get(event.get("task"))
        if task:
            order += 1
            if task.get("verified_order") != order:
                task.update(verified_order=order, verified_at=event["time"])
                changed = True
    return changed


def sync_dashboard(folder: str, state: dict, *, saved: bool = False, pending: bool = False) -> str | None:
    """Repair each derived file under the lead lock. Never follow an existing file link."""
    from dev_skills_lib.lead import routine
    from dev_skills_lib.lead.view import dashboard_lines

    path = Path(folder, STATE_FILE)
    try:
        # A refused command must not persist a migration. Its successful save includes the new fields.
        if migrate_results(folder, state) and not pending:
            jsonstate.write_json(str(path), state)
        job_limits = routine.snapshot(folder)
        for name in ("history.md", "dashboard.md"):
            path = Path(folder, name)
            content = "\n".join(dashboard_lines(state, folder, job_limits, history=name == "history.md")) + "\n"
            if path.is_symlink() or not path.is_file() or path.read_bytes() != content.encode():
                jsonstate.write_text(str(path), content)
        return job_limits.warning
    except (OSError, ValueError) as error:
        reason = error.strerror if isinstance(error, OSError) else str(error)
        action = DashboardError.SAVED if saved else ""
        raise DashboardError(f"Dashboard sync failed for {path}: {reason}. {action}{DashboardError.RETRY}") from None


def save(folder: str, state: dict, events: tuple[dict, ...] = ()) -> None:
    jsonstate.write_json(os.path.join(folder, STATE_FILE), state)
    try:
        for event in events:
            append_event(folder, event)
    except OSError as error:
        path = os.path.join(folder, EVENTS_FILE)
        raise DashboardError(f"Dashboard sync failed for {path}: {error.strerror}. "
                             f"{DashboardError.SAVED}{DashboardError.RETRY}") from None
    finally:
        sync_dashboard(folder, state, saved=True)


def item_digest(item: dict) -> str:
    return hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()


def unchanged_item(state: dict, item: dict) -> bool:
    reported = state.get("reported", {})
    return (reported.get("owner") == state.get("owner") and reported.get("owner") is not None
            and reported["items"].get(str(item["number"])) == item_digest(item))


def record_report(folder: str, state: dict, shown: list[dict]) -> None:
    """Record the owner's waiting items under the lead lock. Keep no copy of their text. The accepted report also ends
    the steps in progress."""
    items = {str(item["number"]): item_digest(item) for item in shown}
    reported = {"owner": state["owner"], "items": items}
    changed = reported != state.get("reported") and (items or "reported" in state)
    if changed or STEP_CHAIN in state:
        # Both callers just synchronized the views. Neither file depends on reported.
        # A second sync could fail after recording items and hide them from a retry.
        try:
            if changed:
                append_event(folder, {"time": utc_now(), "command": "report", "count": len(items)})
                state["reported"] = reported
            state.pop(STEP_CHAIN, None)
            jsonstate.write_json(os.path.join(folder, STATE_FILE), state)
        except OSError as error:
            raise Refused(f"could not record the report: {error}. Run start and retry.") from None


def append_event(folder: str, event: dict) -> None:
    with open(os.path.join(folder, EVENTS_FILE), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


def locked(folder: str):
    return jsonstate.locked(folder, LOCK_FILE)


def current_thread() -> str:
    """Return the T3 thread ID of this session, or an empty string."""
    return os.environ.get(THREAD_VARIABLE, "").strip()


def current_session() -> str:
    """Return the Codex session ID of this shell command, or an empty string (#672)."""
    return os.environ.get(SESSION_VARIABLE, "").strip()


def owner_session_ids(state: dict) -> list[str] | None:
    """Return the Codex session IDs that the lead state lists for its owner thread (#672), or None when the hook
    cannot use the list. Only one form counts: an owner without white space around it, and the field
    owner_sessions {"thread": <the owner>, "ids": [<ID>, ...]} with at least one ID, each a non-empty string. No
    field, as from an older script or a lead that ran no step in Codex, the list of another thread, as after a
    takeover of an older script, and each other form give None."""
    field, owner = state.get("owner_sessions"), state.get("owner")
    if (not isinstance(field, dict) or not isinstance(owner, str) or not owner or owner != owner.strip()
            or field.get("thread") != owner):
        return None
    ids = field.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(value, str) and value for value in ids):
        return None
    return ids


def set_owner_sessions(state: dict, owner: str, ids: list[str]) -> None:
    """Set the owner sessions of the lead state to the newest of `ids` (#672). Without an ID, remove the field: an
    empty list would not tell a lead outside Codex from a Codex shell without CODEX_SESSION_ID."""
    if ids:
        state["owner_sessions"] = {"thread": owner, "ids": ids[-OWNER_SESSION_LIMIT:]}
    else:
        state.pop("owner_sessions", None)


def require_thread(command: str) -> str:
    thread = current_thread()
    if not thread:
        raise Refused(f"{command} needs {THREAD_VARIABLE}, the ID of the T3 Code thread; run it in the "
                      "lead's T3 Code thread")
    return thread


def check_owner(state: dict) -> None:
    """Refuse a change unless this thread owns the lead state."""
    owner, thread = state.get("owner"), current_thread()
    if owner and thread == owner:
        return
    who = f"thread {thread}" if thread else f"a session without {THREAD_VARIABLE}"
    owned = f"its owner is thread {owner}" if owner else "it has no owner, because an older script made it"
    raise Refused(f"{who} cannot change this lead state: {owned}. To move the lead to this thread, run "
                  f"takeover. {RECOVERY}")


def cmd_init(args) -> str:
    slug = args.slug
    if not SLUG.fullmatch(slug):
        raise Refused("a slug has lowercase letters, digits, and hyphens, at most 40 characters")
    owner = require_thread("init")
    top = working_tree_top()
    existing = find_lead(top)
    if existing:
        raise Refused(f"a lead state already exists here: {existing}. Start this lead in its own "
                      "T3 worktree.")
    if not args.also:
        confirm = f"Only after the user confirms a second lead state, run init {slug} --also."
        try:
            others = other_lead_lines(top)
        except OSError as error:
            raise Refused(f"could not list the worktrees, so another one may hold a lead state: {error}. "
                          f"{confirm}") from None
        if others:
            raise Refused("\n".join(["another worktree holds a lead state:", *others,
                                     f"{CONTINUE} {confirm}"]))
    # planning_folder.py makes Git ignore .scratch/ and makes the folder (#599). A sandbox can refuse
    # the write to Git's info/exclude file, as Codex 0.172.0 workspace-write does in a main checkout:
    # then a .gitignore of * in the lead folder keeps it out of Git.
    ignore_line, own_gitignore = None, False
    if not outside_work_trees(top):
        try:
            ignore_line = planning_folder.ensure_ignored(top)
        except planning_folder.Failed as error:
            ignore_line = f"Ignore: {error}. A .gitignore of * keeps the lead folder out of Git."
            own_gitignore = True
    try:
        folder, done = planning_folder.make_folder(top, f"lead-{slug}", None)
    except planning_folder.Failed as error:
        raise Refused(str(error)) from None
    if done != "created":
        raise Refused(f"{folder} already exists")
    if own_gitignore:
        with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as handle:
            handle.write("*\n")
    time = utc_now()
    state = {"schema": SCHEMA, "slug": slug, "created": time, "owner": owner, "outcome": None,
             "criteria": None, "tasks": [], "items": [], "next_item": 1, "decisions": [], "next_decision": 1}
    session = current_session()
    set_owner_sessions(state, owner, [session] if session else [])
    with locked(folder):
        save(folder, state, ({"time": time, "command": "init", "slug": slug, "owner": owner},))
    return "\n".join(([ignore_line] if ignore_line else []) + [f"Lead state created: {folder}"])


def cmd_takeover(args) -> str:
    thread = require_thread("takeover")
    folder = require_lead()
    with locked(folder):
        state = load(folder)
        old = state.get("owner")
        if old == thread:
            return "This thread already owns the lead state; nothing changed."
        state["owner"] = thread
        state.pop("reported", None)
        session = current_session()
        set_owner_sessions(state, thread, [session] if session else [])
        # The takeover mark: the first start of the new owner prints the takeover due line.
        state["takeover_due"] = True
        time = utc_now()
        save(folder, state, ({"time": time, "command": "takeover", "old_owner": old, "owner": thread},))
    return f"Lead state taken over: owner {thread}, was {old or 'none'}. Run start."


def unmark_refusal(top: str, thread: str, session: str | None = None) -> str | None:
    """Return why a session of T3 thread `thread` in working tree `top` keeps its lead record, or None (#612).

    The t3-project-lead hook and `unmark` remove the record only when they can tell that the thread is not
    the lead: the thread has an ID, the worktrees of the repository of `top`, or `top` outside Git, hold a lead
    state, and another thread owns each one. A lead state that this thread owns, one without an owner, and
    one that cannot be read keep the record. So does a repository without a lead state, as after finish: a
    finished lead thread is still a lead thread, and only the user settles it.

    A Codex hook has no thread ID, but the Codex `session` of its payload (#672). Without `thread`, each lead
    state must then list the sessions of its owner, and none may list `session`.
    """
    if not thread and not session:
        return f"no {THREAD_VARIABLE}, so the thread is unknown"
    try:
        trees = [top] if outside_work_trees(top) else worktree_tops(top)
        states = {folder: load(folder) for tree in trees for folder in lead_folders(tree)}
        leads = {folder: (state.get("owner"), owner_session_ids(state)) for folder, state in states.items()}
    except (OSError, ValueError, AttributeError, Refused, planning_folder.Failed) as error:
        return f"cannot read the lead states: {error}"
    if not leads:
        return "no worktree of this repository holds a lead state, as after finish"
    for folder, (owner, sessions) in leads.items():
        if not isinstance(owner, str) or not owner.strip():
            return f"the lead state {folder} has no owner"
        if thread and owner.strip() == thread:
            return f"this thread owns the lead state {folder}"
        if not thread and sessions is None:
            return f"no {THREAD_VARIABLE}, and the lead state {folder} lists no Codex session of its owner"
        if not thread and session in sessions:
            return f"the lead state {folder} lists this Codex session as its owner's"
    return None


def cmd_unmark(args) -> str:
    refusal = unmark_refusal(working_tree_top(), current_thread())
    if refusal:
        raise Refused(f"unmark refused, so a lead record of this session stays: {refusal}")
    return ("This session has no lead record now: the t3-project-lead hook removed it before this command "
            "ran, if it had one. The lead state did not change.")


def recommendations(item: dict) -> list[str]:
    """Return the Recommended lines of an item: the worker's lines of a worker item, or the lead's one."""
    return item.get("recommend_lines") or ([item["recommend"]] if item["recommend"] else [])


def require_lead() -> str:
    top = working_tree_top()
    folder = find_lead(top)
    if folder is not None:
        return folder
    try:
        others = other_lead_lines(top)
    except OSError as error:
        raise Refused(f"no lead state in this working tree; the worktrees could not be listed: "
                      f"{error}") from None
    if others:
        raise Refused("\n".join(["no lead state in this working tree. Lead states in other worktrees of this "
                                 "repository:", *others, CONTINUE]))
    raise Refused("no lead state in this working tree; run init <slug> first")


def cmd_finish(args) -> str:
    folder = require_lead()
    with locked(folder):
        state = load(folder)
        check_owner(state)
        open_tasks = [task["name"] for task in state["tasks"] if task["state"] != SETTLED]
        if open_tasks or state["items"]:
            items = [str(item["number"]) for item in state["items"]]
            raise Refused(f"not finished: tasks not settled: {', '.join(open_tasks) or 'none'}; "
                          f"items that wait: {', '.join(items) or 'none'}")
    shutil.rmtree(folder)
    # Only the user settles the lead thread (#645).
    return (f"Lead state deleted: {folder}. Leave this thread open: only the user settles or archives the lead "
            "thread.")


def with_period(value: str) -> str:
    """Return the text with a period added, unless it already ends in ".", "?", or "!"."""
    return value if value.endswith((".", "?", "!")) else value + "."


def add_owner_session(folder: str, state: dict, session: str) -> None:
    """Add Codex session `session` of the owner's start to the owner sessions of the lead state (#672). A list
    that the hook cannot use becomes a list of this session. A failed write changes nothing; the next start tries
    again."""
    owner = state.get("owner")
    if session in (owner_session_ids(state) or []):
        return
    with contextlib.suppress(OSError, ValueError, Refused), locked(folder):
        state = load(folder)
        ids = owner_session_ids(state) or []
        if state.get("owner") != owner or session in ids:
            return
        set_owner_sessions(state, owner, [*ids, session])
        save(folder, state, ({"time": utc_now(), "command": "start", "owner_session": session},))


def hook_recorded(session: str) -> bool:
    """Return whether the t3-project-lead hook, a sibling of t3_project_lead.py, holds a record of Codex session
    `session` (#672). A check that fails gives True: the hook check line covers a hook that does not run."""
    try:
        import t3_project_lead_hook

        return t3_project_lead_hook.has_record(session)
    except Exception:
        return True


def record_start(folder: str, state: dict, full: bool) -> None:
    """Record that the owner saw the fixed lead steps (#603) and the takeover due line once. A failed write
    only prints them again at the next start."""
    owner = state.get("owner")
    if not state.get("takeover_due") and not (full and state.get("steps_shown") != owner):
        return
    with contextlib.suppress(OSError), locked(folder):
        state = load(folder)
        if state.get("owner") != owner:
            return
        shown = []
        if full and state.get("steps_shown") != owner:
            state["steps_shown"] = owner
            shown.append("lead steps")
        if state.pop("takeover_due", None):
            shown.append("takeover due line")
        if shown:
            time = utc_now()
            save(folder, state, tuple({"time": time, "command": "start", "shown": what} for what in shown))
