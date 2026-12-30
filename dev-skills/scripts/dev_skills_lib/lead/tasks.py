"""The task model of t3_project_lead.py: the checks of input, the batches, the workers and threads of the tasks,
the merge order, and the user rules that a step makes due.

t3_project_lead.py and the modules view.py, items.py, and changes.py import this module.
"""
from __future__ import annotations

import datetime
import hashlib
import os
import re
import stat
import urllib.parse
from pathlib import Path

# The callers outside state.py call lead_state.utc_now(), so that a test that sets the clock there reaches them.
from dev_skills_lib.lead import state as lead_state
from dev_skills_lib.lead.state import (
    ACCEPTED, ACTIVE, CANCELLED, CLOSED_OUT, DONE, MERGED, PAUSED, PLANNED, SETTLED, VERIFIED, Refused, parse_time,
    with_period)

TEXT_LIMIT = 200
# T3 shows a failed thread start only after this start limit (#602).
START_LIMIT = datetime.timedelta(minutes=10)
LINK_LIMIT = 600
# The link of a T3 thread, which delegate_task and t3_thread_read return, and the Markdown link around it
# (#669): T3 opens [title](t3-thread://v2/<environmentId>/<threadId>).
T3_LINK = re.compile(r"t3-thread://v2/[^/\s()\[\]]+/([^/\s()\[\]]+)")
# The exact forms of a thread that thread_key reads (#756): a T3 link or a bare thread ID, and the ID after
# percent-decoding. On 2026-12-03, a T3 Code thread ID was a UUID or held UUIDs, as
# thread:delegated-task:command%3Amcp%3A<UUID>%3Adelegate-task%3A<UUID> does: letters, digits, ":", and "-", with
# each ":" of a delegated task's link written as %3A. No other character is in a key.
THREAD_ID = re.compile(r"[A-Za-z0-9:%-]+")
DECODED_THREAD_ID = re.compile(r"[A-Za-z0-9:-]+")
EXACT_LINK = re.compile(r"t3-thread://v2/[A-Za-z0-9._~:%-]+/([A-Za-z0-9:%-]+)")
DECODE_LIMIT = 4
MARKDOWN_LINK = re.compile(r"\[[^\]\n]*\]\((.*)\)")
# An item number at the start of a waiting item's text, such as "Item 36: " (#783).
ITEM_LABEL = re.compile(r"item\s+\d+\s*:", re.IGNORECASE)
# What the next PR of a merge order runs after its rebase (#660), as matt-automode and CONTRIBUTING say.
REBASE_CHECKS = ("After a rebase that changes only versions and changelog entries, it runs only the version script "
                 "and the package validator, or the version and changelog checks of its repository, not the test "
                 "suites; CI runs them.")
# The runtimeMode of a T3 thread whose host can refuse an action after an approval relay (#1210).
AUTO_MODE = "auto"
# What task start and task add --kind closeout say about a batch that is not done (#644).
OPEN_BATCH = "batch {} still has tasks that are not verified or cancelled"


def text(value: str, what: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise Refused(f"the {what} is empty")
    if len(value) > TEXT_LIMIT:
        raise Refused(f"the {what} has {len(value)} characters; the limit is {TEXT_LIMIT}")
    return value


def item_body(value: str) -> str:
    """Return the text of a waiting item. Refuse a text that starts with an item number, such as "Item 36:": the
    list prints the item's own number, and a lead that added an item again kept the number of a done item
    (#783)."""
    body = text(value, "item text")
    if ITEM_LABEL.match(body):
        raise Refused("the item text starts with an item number; the list prints the item's own number. Give the "
                      "text without it")
    return body


def link(value: str, what: str) -> str:
    if not value or len(value) > LINK_LIMIT or any(char.isspace() for char in value):
        raise Refused(f"the {what} must be one word of at most {LINK_LIMIT} characters")
    return value


def worker_link(value: str) -> str:
    """Return the T3 link of a worker thread (#669): the link that delegate_task returns, or the URL in the
    Markdown link around it. A bare threadId gives no link that T3 opens, so it is refused."""
    value = value.strip()
    markdown = MARKDOWN_LINK.fullmatch(value)
    if markdown:
        value = markdown.group(1).strip()
    if not T3_LINK.fullmatch(value):
        raise Refused(f"the worker link must be the link that delegate_task returns, "
                      f"t3-thread://v2/<environmentId>/<threadId>, or the Markdown link around it; got {value!r}")
    return link(value, "worker link")


def thread_link(value: str, label: str) -> str:
    """Return a Markdown link that T3 opens for a worker link (#669). An older state can hold another form,
    such as a bare threadId, which stays as it is."""
    return f"[{label}]({value})" if T3_LINK.fullmatch(value) else value


def worker_text(task: dict) -> str:
    """Return the worker link of a task as a Markdown link that T3 opens (#669)."""
    return thread_link(task["worker"], f"{task['name']} thread")


def worktree_path(value: str) -> str:
    """Return the worktree path of a worker, for the close-out (#556)."""
    if not os.path.isabs(value) or len(value) > LINK_LIMIT or any(char in value for char in "\n\r"):
        raise Refused(f"the worktree must be an absolute path of at most {LINK_LIMIT} characters on one line")
    return value


def find_task(state: dict, name: str) -> dict:
    for task in state["tasks"]:
        if task["name"] == name:
            return task
    raise Refused(f"no task named {name}")


def accepted(task: dict) -> bool:
    """Return whether the lead accepted the task's result; a cancelled task never counts."""
    return task["state"] in ACCEPTED and not task.get("cancelled")


def require(task: dict, states: tuple[str, ...], action: str) -> None:
    if task["state"] not in states:
        raise Refused(f"{task['name']} is {task['state']}; {action} needs {' or '.join(states)}")


def batch_tasks(state: dict, batch: int) -> list[dict]:
    return [task for task in state["tasks"] if task["batch"] == batch]


def merged_prs(state: dict, batch: int) -> list[dict]:
    """Return the merged PRs of a batch in merge order."""
    prs = [pr for task in batch_tasks(state, batch) for pr in task["prs"] if pr["merged"]]
    return sorted(prs, key=lambda pr: (pr["merged"], pr["number"]))


def closeout_task(state: dict, batch: int) -> dict | None:
    for task in batch_tasks(state, batch):
        if task["kind"] == "closeout" and not task.get("cancelled"):
            return task
    return None


def batch_closed(state: dict, batch: int) -> bool:
    task = closeout_task(state, batch)
    return task is not None and task["state"] in ACCEPTED


def closeout_started(state: dict, batch: int) -> bool:
    """Return whether the batch's close-out task has started, so no task may join the batch."""
    task = closeout_task(state, batch)
    return task is not None and task["state"] not in (PLANNED, PAUSED)


def batch_done(state: dict, batch: int) -> bool:
    """Return whether each task of the batch, other than a close-out, is accepted or cancelled."""
    return all(task["state"] in DONE for task in batch_tasks(state, batch) if task["kind"] != "closeout")


def needs_closeout(state: dict, batch: int) -> bool:
    return batch_done(state, batch) and bool(merged_prs(state, batch)) and closeout_task(state, batch) is None


def waiting_items(state: dict, task: dict) -> list[dict]:
    """Return the open items that wait on the user in the task's worker thread (#679): the items of the task and
    of each other task that is not cancelled and records the same worker, other than a settle item, and each
    --answer-in item in that thread. A pin belongs to the thread, which a later task can reuse."""
    names = {task["name"]} | {other["name"] for other in state["tasks"]
                              if task["worker"] and other["worker"] == task["worker"] and not other.get("cancelled")}
    return thread_items(state, task["worker"], names)


def thread_items(state: dict, worker: str | None, names: set[str]) -> list[dict]:
    """Return the waiting items in the thread `worker`, other than a settle item: the items of the tasks `names`,
    and each --answer-in item in the thread."""
    return [item for item in state["items"] if not item.get("settles")
            and (item["task"] in names or (item.get("answer_in") and worker and item["link"] == worker))]


def worker_waits(state: dict, task: dict) -> bool:
    """Return whether the worker of a running or pr-open task waits on the user (#706): an item of the task, or
    an --answer-in item in its thread, waits. Unlike waiting_items, an item of an earlier task on the same
    thread does not count: the thread runs this task now, and its turn end wakes the lead."""
    return any(not item.get("settles") and (item["task"] == task["name"]
                                            or (item.get("answer_in") and item["link"] == task["worker"]))
               for item in state["items"])


def waiting_numbers(items: list[dict]) -> str:
    """Return "item 3" or "items 3, 5" for the waiting items."""
    numbers = ", ".join(str(item["number"]) for item in items)
    return f"item {numbers}" if len(items) == 1 else f"items {numbers}"


def evidence_digest(path: Path) -> str:
    if path.resolve() != path or not stat.S_ISREG(path.stat().st_mode):
        raise OSError(f"expected a regular file without symlinks: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def preserved(file: dict) -> bool:
    """A removed original is safe only while the independent copy still matches the saved digest."""
    if not file.get("saved"):
        return False
    try:
        saved = Path(file["saved"])
        root = Path(file["root"])
        if root in saved.parents or evidence_digest(saved) != file["sha256"]:
            return False
        try:
            return evidence_digest(root / file["path"]) == file["sha256"]
        except FileNotFoundError:
            return True
    except (OSError, RuntimeError, ValueError):
        return False


def evidence_refusal(state: dict, worker: str | None) -> str | None:
    """Return why the lead cannot release the worker yet: T3 can remove the worktree at any time."""
    if not worker:
        return None
    if not isinstance(state.get("items"), list):
        raise Refused("cannot check the waiting items")
    for item in state["items"]:
        files = item.get("evidence", [])
        if not isinstance(files, list):
            raise Refused("cannot check the decision evidence")
        for file in files:
            if thread_key(file["worker"]) is None:
                return f"Keep workers pinned. Check the evidence worker for item {item['number']}."
            if same_thread(worker, file["worker"]) and not preserved(file):
                return (f"Keep {file['worker']} pinned for item {item['number']}. "
                        f"Run task preserve {file['task']} before release.")
    return None


def settle_refusal(state: dict, task: dict) -> str | None:
    """Return why the task's worker cannot be settled yet, or None when it can."""
    reason = evidence_refusal(state, task["worker"])
    if reason:
        return reason
    waiting = waiting_items(state, task) if task["state"] in (VERIFIED, CLOSED_OUT) else []
    if waiting:
        # The worker waits on the user, so it keeps its pin (#679). The user's cancel ends a wait.
        verb = "waits" if len(waiting) == 1 else "wait"
        return (f"{waiting_numbers(waiting)} of {task['name']} {verb} on the user; settle its worker after done "
                f"{' '.join(str(item['number']) for item in waiting)}")
    if task["state"] in (CLOSED_OUT, CANCELLED):
        return None
    if task["state"] != VERIFIED:
        return f"{task['name']} is {task['state']}; settle needs closed-out, cancelled, or verified"
    if task["kind"] == "closeout":
        return None
    # The lead settles the workers of a done batch before its close-out (#820): a settled thread stays readable,
    # and its session logs stay on disk for the retrospective.
    batch = task["batch"]
    if not batch_done(state, batch):
        return f"batch {batch} still has open tasks; settle {task['name']} when they are verified"
    return None


def settles_due(state: dict, batch: int) -> list[str]:
    """Return the names of the tasks of the batch that have a settle due."""
    return [task["name"] for task in batch_tasks(state, batch) if settle_due(state, task)]


def settle_due(state: dict, task: dict) -> bool:
    """Return whether a due line asks the lead to settle the task: nothing refuses its settle, the lead did not
    give it to the user, and no open failed start keeps its worker as an idle worker."""
    if task["state"] not in (VERIFIED, CLOSED_OUT, CANCELLED) or settle_refusal(state, task) is not None:
        return False
    if any(item.get("settles") and item["task"] == task["name"] for item in state["items"]):
        return False
    return not (task["worker"] and open_failed_starts(state) and task["worker"] in idle_workers(state))


def move(task: dict, new: str, time: str, **fields) -> dict:
    event = {"task": task["name"], "from": task["state"], "to": new, **fields}
    task["state"] = new
    task["changed"] = time
    return event


def start_refusal(state: dict, task: dict) -> str | None:
    """Return why a planned task cannot start yet, or None when it can start now."""
    waiting = [other for other in task["after"] if not accepted(find_task(state, other))]
    if waiting:
        return f"{task['name']} waits for {', '.join(waiting)} to be verified"
    if task["kind"] == "closeout":
        batch = task["batch"]
        if not batch_done(state, batch):
            return OPEN_BATCH.format(batch)
        if not merged_prs(state, batch):
            return f"batch {batch} has no merged PR, so it needs no close-out"
        for other in state["tasks"]:
            if other["kind"] == "closeout" and other["state"] in ACTIVE and not other.get("cancelled"):
                return f"{task['name']} waits for {other['name']} to finish its retrospective"
    return None


def can_start(state: dict, task: dict) -> bool:
    """Return whether the task is planned and nothing refuses its start now."""
    return task["state"] == PLANNED and start_refusal(state, task) is None


def ready_lines(state: dict) -> list[str]:
    """Name each planned task that can start now, with the step that starts it.

    No task waits for its batch (#493). A close-out task needs the close-out brief, so its line
    names the closeout step.
    """
    lines = []
    for task in state["tasks"]:
        if can_start(state, task):
            step = "closeout" if task["kind"] == "closeout" else "dispatch"
            lines.append(f"{task['name']} is ready to start: run t3_project_lead.py {step} for it now.")
    return lines


def worker_tasks(state: dict, worker: str, task: dict | None = None) -> list[dict]:
    """Return the tasks other than `task` that record `worker` as their worker."""
    return [other for other in state["tasks"] if other is not task and other["worker"] == worker]


def busy_task(state: dict, worker: str, task: dict | None = None) -> dict | None:
    """Return a task other than `task` that `worker` may still run: running, pr-open, or merged."""
    return next((other for other in worker_tasks(state, worker, task)
                 if other["state"] in ACTIVE + (MERGED,)), None)


def idle_workers(state: dict) -> list[str]:
    """Return the workers of verified tasks that no busy task uses, whose settle the lead did not give to the
    user, and that wait on the user for no item (#679). A close-out keeps the worktree of each task that is not
    settled, so a started close-out does not end an idle worker."""
    links = [task["worker"] for task in state["tasks"]
             if task["state"] == VERIFIED and task["worker"] and not waiting_items(state, task)]
    given = settle_items(state)
    return [worker for worker in dict.fromkeys(links)
            if busy_task(state, worker) is None and worker not in given and not evidence_refusal(state, worker)]


def add_worktree(task: dict, worktree: str) -> None:
    """Keep the current worktree last and retain earlier paths for the close-out."""
    paths = task.get("worktrees") or []
    task["worktrees"] = [path for path in paths if path != worktree] + [worktree]


def trial_end(trial: dict) -> datetime.datetime:
    """Return when a new thread, recorded after a failed start, has passed T3's start limit."""
    return parse_time(trial["time"]) + START_LIMIT


def open_failed_starts(state: dict) -> list[dict]:
    """Return the failed thread starts while their record is open (#602).

    A new thread that `task start` or `task worker` records after the last failure closes the record
    once T3's start limit passed without a failure: T3 shows a failed start only after that limit.
    """
    failed, trial = state.get("failed_starts") or [], state.get("start_trial")
    if failed and trial and parse_time(lead_state.utc_now()) >= trial_end(trial):
        return []
    return failed


def note_new_thread(state: dict, worker: str, task: dict, time: str, event: dict) -> str:
    """Record a new thread, a worker that no other task records, while failed starts are open."""
    if not open_failed_starts(state) or worker_tasks(state, worker, task):
        return ""
    trial = state.setdefault("start_trial", {"task": task["name"], "thread": worker, "time": time})
    event["start_trial"] = trial["thread"] == worker
    return (f" The failed thread start stays open until {trial_end(trial):%Y-%m-%dT%H:%M:%SZ}: if the "
            f"new thread of {trial['task']} fails before then, run task start-failed {trial['task']}.")


def settle_items(state: dict) -> dict[str, dict]:
    """Return the open items that give the settle of a worker to the user, by worker link (#633)."""
    tasks = {task["name"]: task for task in state["tasks"]}
    return {tasks[item["task"]]["worker"]: item for item in state["items"]
            if item.get("settles") and item["task"] in tasks}


def thread_key(value: str, links: bool = True) -> str | None:
    """Return the thread ID of a T3 link, or of a bare thread ID, percent-decoded and in lower case; None for any
    other form. With links=False, only a bare thread ID has a key. Two forms with one key name one thread."""
    match = EXACT_LINK.fullmatch(value) if links else None
    key = match.group(1) if match else value
    if not THREAD_ID.fullmatch(key):
        return None
    for _ in range(DECODE_LIMIT):
        decoded = urllib.parse.unquote(key)
        if decoded == key:
            break
        key = decoded
    else:
        return None
    return key.casefold() if DECODED_THREAD_ID.fullmatch(key) else None


def same_thread(first: str, second: str) -> bool:
    """Return whether two worker links name one thread: the same text, or the same thread_key."""
    key = thread_key(first)
    return first == second or (key is not None and key == thread_key(second))


def flagged_keys(state: dict) -> set[str]:
    """Return the thread_key of each flagged worker of the lead state, for the hook's send check. Raise
    ValueError when a task or a flag is in another form, or a flagged worker has no key: the hook then fails
    closed."""
    tasks = state.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("the lead state has no task list")
    keys = set()
    for task in tasks:
        flags = task.get("flags", []) if isinstance(task, dict) else None
        if not isinstance(flags, list):
            raise ValueError("a task or its flags are in another form")
        for flag in flags:
            worker = flag.get("worker") if isinstance(flag, dict) else None
            key = thread_key(worker) if isinstance(worker, str) else None
            if key is None:
                raise ValueError(f"the flagged worker {worker!r} has no thread ID")
            keys.add(key)
    return keys


def worker_flag(state: dict, worker: str) -> tuple[dict, int] | None:
    """Return the task that recorded a flag of the thread `worker` and the number of that flag, or None."""
    for task in state["tasks"]:
        for number, flag in enumerate(task.get("flags") or [], 1):
            if same_thread(flag["worker"], worker):
                return task, number
    return None


def reuse_refusal(state: dict, worker: str, task: dict) -> str | None:
    """Return why `task` cannot take `worker`, a thread that other tasks may record, or None. A flagged thread is
    never a worker again, and a thread in which an item waits on the user is no worker until done of that item
    (#868)."""
    reason = evidence_refusal(state, worker)
    if reason:
        return reason
    flagged = worker_flag(state, worker)
    if flagged is not None:
        return f"{worker} is a flagged worker of {flagged[0]['name']}; never reuse a flagged thread"
    for other in state["tasks"]:
        if any(same_thread(link, worker) for link in other.get("replaced", [])):
            return f"{worker} was replaced in {other['name']} after a provider error; never reuse it"
    others = worker_tasks(state, worker, task)
    busy = busy_task(state, worker, task)
    if busy is not None:
        return (f"{worker} is the worker of {busy['name']}, which is {busy['state']}; give {task['name']} to "
                "an idle worker or a new thread")
    if others and all(other["state"] == SETTLED for other in others):
        return f"{worker} is the settled worker of {others[0]['name']}; never reuse a settled worker"
    item = settle_items(state).get(worker)
    if item is not None:
        return (f"item {item['number']} gives the settle of {worker} to the user; never reuse a worker that "
                "the user settles")
    # A new brief replaces the user's talk or answer in the thread.
    waiting = thread_items(state, worker, {other["name"] for other in others if not other.get("cancelled")})
    if waiting:
        return (f"{worker} waits on the user for {waiting_numbers(waiting)}; give {task['name']} to an idle worker "
                f"or a new thread, or reuse the thread after done {' '.join(str(item['number']) for item in waiting)}")
    return None


def next_place(state: dict) -> int:
    """Return the next place in a merge order (#660), and count it. An older state without the count starts at 1."""
    place = state.get("next_place", 1)
    state["next_place"] = place + 1
    return place


def merge_order(state: dict, package: str) -> list[tuple[dict, dict]]:
    """Return the open PRs of `package`, with their tasks, in merge order (#660). A PR of a cancelled task
    has no place, also after the settle changes the state of the task (#1191)."""
    prs = [(task, pr) for task in state["tasks"] if not task.get("cancelled") for pr in task["prs"]
           if not pr["merged"] and pr.get("package") == package]
    return sorted(prs, key=lambda item: item[1]["place"])


def merge_message(number: int) -> str:
    return (f'For matt-automode, send "Rebase once if needed. Merge PR #{number} when ready. Then run '
            'matt_automode.py status and follow the remaining steps. Continue with any remaining tickets. '
            'Run matt_automode.py finish when Next: tells you to."')


def order_text(state: dict, package: str) -> str:
    """Return the merge order of `package`, such as "#5 (a), #7 (b)"."""
    return prs_text(merge_order(state, package))


def prs_text(prs: list[tuple[dict, dict]]) -> str:
    """Return the PRs, with their tasks, such as "#5 (a), #7 (b)"."""
    return ", ".join(f"#{pr['number']} ({task['name']})" for task, pr in prs)


def rule_lines(state: dict, when: str) -> list[str]:
    """Return a line for each user rule that `when` makes due (#786). An older state has no rules."""
    return [f"Rule {rule['id']}: {with_period(rule['text'])}" for rule in state.get("rules", [])
            if rule["when"] == when]


def due_rules(state: dict, when: str) -> str:
    """Return the rules that `when` makes due, each on its own line after a command's message, or nothing."""
    return "".join(f"\n{line}" for line in rule_lines(state, when))
