"""The due lines of t3_project_lead.py: what the lead must do next, by kind. start groups each long kind into one line
that names the command due, and due gives every line of a kind in pages, so that no due action is lost. Also the work
that start looks up on GitHub.

t3_project_lead.py and the modules view.py and changes.py import this module.
"""
from __future__ import annotations

import itertools
from typing import NamedTuple

# The callers outside state.py call lead_state.utc_now(), so that a test that sets the clock there reaches them.
from dev_skills_lib.lead import state as lead_state
from dev_skills_lib.lead.github import GhFailed, pr_lines, ready_issues, triage_issues
from dev_skills_lib.lead.retry import retry_lines
from dev_skills_lib.lead.rules import rule_lines
from dev_skills_lib.lead.state import (
    ACCEPTED, ACTIVE, DONE, PAUSED, PLANNED, RUNNING, SETTLED, Refused, current_thread)
from dev_skills_lib.lead.tasks import (
    REBASE_CHECKS, accepted, batch_done, busy_task, can_start, closeout_task, evidence_refusal, find_task,
    idle_workers, merge_message, merge_order, merged_prs, needs_closeout, open_failed_starts, order_text, prs_text,
    ready_line, settle_due, settles_due, thread_link, trial_end, waiting_items, worker_text, worker_waits)

DISCOVERY_TASK = "discover"
TAKEOVER_LINE = ("Check for work this state does not name: t3_thread_list with includeSubagents, and "
                 "pull_request_list. Record each worker with task add and task start, or add a waiting "
                 "item.")
# A kind with more due lines than FULL_LINES becomes one line with its count and the first NAMES names.
FULL_LINES = 3
NAMES = 5
PAGE = 10
# The kinds that grow with the project, each with its line in start: the count, the names, and the next command.
GROUPS = {
    "settle": "{} settles are due: {}. When no current work waits, run t3_project_lead.py due settle and do what its "
              "lines say.",
    "evidence": "{} workers stay pinned until their decision evidence is saved: {}. Run t3_project_lead.py due "
                "evidence for the step of each.",
    "closeout": "{} batches need a close-out: {}. Run t3_project_lead.py due closeout for the step of each.",
    "ready": "{} tasks are ready to start: {}. Run t3_project_lead.py dispatch before each one; due ready names the "
             "step of each.",
    "merge": "{} packages have a merge order: {}. Before you resume a worker to merge, run t3_project_lead.py due "
             "merge.",
    "check": "{} checks are verified, and the tasks that they check are open: {}. Run t3_project_lead.py due check "
             "for the step of each.",
    "item": "{} checks of waiting items are due: {}. Run t3_project_lead.py due item for the step of each.",
    "retry": "{} runs failed with a provider error and have an open retry: {}. Run t3_project_lead.py due retry for the "
             "step of each.",
    "pr": "{} PRs on GitHub differ from the lead state: {}. Run t3_project_lead.py due pr for the step of each.",
}
# The user rules that control the action of a due line, so they print directly before its full lines.
KIND_RULES = {"settle": "closeout", "merge": "pr"}
# The lookups of due that are not due lines: the idle workers of a failed thread start, and the open GitHub issues.
WORKERS, ISSUES = "workers", "issues"
KINDS = (*GROUPS, WORKERS, ISSUES)
# A worker's turn end wakes the lead, but a worker that waits on the user ends no turn (#706). A planned task that
# cannot start wakes no one either.
ALL_WAIT = ("Each running or pr-open task waits on the user, and no task can start: no worker wakes you until the "
            "user answers. ")
NO_WORKER = "No worker runs, and no task can start. "
LOOK_UP = "Run t3_project_lead.py start to look up the ready work."
READY = ("Open ready-for-agent issues that no unfinished task or waiting item names ({}): {}. For each one in scope of "
         "the outcome, run t3_project_lead.py plan before you end the turn. When the outcome still needs other work, "
         "plan it too. Else report.")
NONE_READY = ("No open ready-for-agent issue lacks a task or waiting item (checked now). When the outcome still needs a "
              "task, run t3_project_lead.py plan; else report.")
UNKNOWN = ("Ready work is unknown, because its lookup failed. Check with list_issues and the label ready-for-agent "
           "before you say that no work remains. Run t3_project_lead.py plan for work in scope.")
TRIAGE = ("Issues with the needs-triage label that no unfinished task or waiting item names: {}. Plan a read-only "
          "triage task with --issue for each, or add a wait item that names each issue.")


class Due(NamedTuple):
    """A due line, its kind, and the name that stands for it in the line of its group."""

    kind: str
    line: str
    name: str = ""


def first_names(names: list[str], kind: str = "", joint: str = ", ") -> str:
    """Return the first names and the count of the others, with the lookup of `kind` that gives them."""
    shown, more = joint.join(names[:NAMES]), len(names) - NAMES
    if more <= 0:
        return shown
    return f"{shown} and {more} more" + (f": run t3_project_lead.py due {kind}" if kind else "")


def text_lines(state: dict, entries: list[Due], compact: bool = True) -> list[str]:
    """Return the lines; `compact` puts one line in place of each long kind. Full lines follow the user rules that
    control their action."""
    lines, seen = [], set()
    for entry in entries:
        names = [other.name for other in entries if other.kind == entry.kind] if compact else []
        full = entry.kind not in GROUPS or len(names) <= FULL_LINES
        if entry.kind not in seen:
            seen.add(entry.kind)
            if not full:
                lines.append(GROUPS[entry.kind].format(len(names), first_names(list(dict.fromkeys(names)))))
            elif entry.kind in KIND_RULES:
                lines += rule_lines(state, KIND_RULES[entry.kind])
        if full:
            lines.append(entry.line)
    return lines


def worker_lines(state: dict) -> list[str]:
    return [thread_link(worker, f"idle worker {number}") for number, worker in enumerate(idle_workers(state), 1)]


def failed_start_lines(state: dict) -> list[str]:
    """Return the line on the open failed thread starts, or none (#602).

    T3 shows a failed start only after its start limit of 10 minutes, and a lead that kept starting new
    threads stalled four tasks for 35 to 50 minutes each.
    """
    failed = open_failed_starts(state)
    if not failed:
        return []
    tasks = ", ".join(dict.fromkeys(record["task"] for record in failed))
    threads = " ".join(dict.fromkeys(thread_link(record["thread"], f"{record['task']} thread")
                                     for record in failed if record.get("thread")))
    workers = worker_lines(state)
    idle = " ".join(workers[:FULL_LINES]) or "none: tell the user, and add the cause with wait"
    if len(workers) > FULL_LINES:
        idle += f" and {len(workers) - FULL_LINES} more: run t3_project_lead.py due {WORKERS}"
    trial = state.get("start_trial")
    if trial:
        end = (f"The new thread of {trial['task']}, recorded at {trial['time']}, closes this line at "
               f"{trial_end(trial):%Y-%m-%dT%H:%M:%SZ} unless it fails to start; start no other new thread.")
    else:
        end = ("After the fix, a new thread closes this line once T3's start limit of 10 minutes passes "
               "without a failure.")
    return [f"A thread start failed for {tasks}, first at {failed[0]['time']}"
            + (f"; failed threads: {threads}" if threads else "")
            + ". Start no new thread until the cause is fixed. Give each next task to an idle worker: "
            "t3_thread_send to its thread with freshContext true and the brief, then task start <name> <its "
            f"link>. Ask an idle worker to find the cause. Idle workers: {idle}. {end}"]


def settle_line(state: dict, task: dict) -> str:
    name = task["name"]
    if not task["worker"]:
        return f"{name} has no worker: run task settled {name}."
    runner = busy_task(state, task["worker"], task)
    if runner is not None:
        return (f"Run task settled {name}, and keep its worker's thread: "
                f"{runner['name']} runs on it now: {worker_text(runner)}")
    return f"Unpin and settle the worker of {name}, then run task settled {name}: {worker_text(task)}"


def blocked_closeout(state: dict, batch: int) -> bool:
    """A planned close-out without a ready line can still have workers to settle."""
    task = closeout_task(state, batch)
    return (task is not None and task["state"] == PLANNED and batch_done(state, batch)
            and bool(merged_prs(state, batch)) and not can_start(state, task))


def closeout_entries(state: dict, batches: set[int], *, include_settles: bool = False) -> list[Due]:
    """The full view lists settles separately, including those of batches without a close-out."""
    entries = []
    for batch in sorted(batches):
        needs = needs_closeout(state, batch)
        if not needs and not (include_settles and blocked_closeout(state, batch)):
            continue
        due = settles_due(state, batch)
        if needs:
            prs = " ".join(f"#{pr['number']}" for pr in merged_prs(state, batch))
            next_step = "Settle its workers that the due lines below name, then run" if due else "Run"
            entries.append(Due("closeout", f"Batch {batch}: every task is verified; merged PRs {prs}. {next_step} "
                               "t3_project_lead.py closeout.", str(batch)))
        if include_settles:
            entries += [Due("settle", settle_line(state, find_task(state, name)), name) for name in due]
    return entries


def merge_entries(state: dict) -> list[Due]:
    """Return one line for each package with more than one open PR (#660): each merge makes the others conflict."""
    entries = []
    packages = dict.fromkeys(pr["package"] for task in state["tasks"] for pr in task["prs"] if pr.get("package"))
    for package in packages:
        order = merge_order(state, package)
        if len(order) < 2:
            continue
        # Skip each PR whose task waits on the user (#1145): its worker cannot merge, and the PRs behind it wait.
        skipped = list(itertools.takewhile(lambda entry: waiting_items(state, entry[0]), order))
        if len(skipped) == len(order):
            skipped = []
        first, first_pr = order[len(skipped)]
        waits = ""
        if skipped:
            names = prs_text(skipped)
            waits = (f"{names} waits on the user, so it merges later. " if len(skipped) == 1
                     else f"{names} wait on the user, so they merge later. ")
        entries.append(Due("merge", f"Merge order of {package}: {order_text(state, package)}. {waits}Resume only the "
                           f"worker of #{first_pr['number']}, {worker_text(first)}, to merge; the others do not rebase "
                           f"until their turn. {REBASE_CHECKS} {merge_message(first_pr['number'])} For a PR that "
                           "cannot merge now, run task later <name> <number>.", package))
    return entries


def task_entries(state: dict) -> list[Due]:
    """Return the settle, evidence, and check lines of the finished tasks."""
    entries = []
    for task in state["tasks"]:
        if task["state"] == SETTLED:
            continue
        if settle_due(state, task):
            entries.append(Due("settle", settle_line(state, task), task["name"]))
        elif reason := evidence_refusal(state, task["worker"]):
            entries.append(Due("evidence", reason, task["name"]))
        if task["kind"] == "check" and task["state"] in ACCEPTED:
            target = find_task(state, task["of"])
            if target["state"] not in DONE:
                line = (f"Check {task['name']} is verified: run task verified {target['name']} --decisions <N> "
                        "--result <line> when its verdict passes.")
                if target["state"] == RUNNING and not target["prs"]:
                    # task verified refuses a running task with no recorded PR (#631).
                    line += (" Record its PRs first with task pr and task merged, or add --no-pr when it makes "
                             "no PR.")
                entries.append(Due("check", line, task["name"]))
    return entries


def item_entries(state: dict, compact: bool) -> list[Due]:
    entries = []
    tasks = {task["name"]: task for task in state["tasks"]}
    unchanged = []
    for item in state["items"]:
        number = str(item["number"])
        if compact and item.get("answer_in") and lead_state.unchanged_item(state, item):
            unchanged.append(number)
        elif item.get("answer_in"):
            entries.append(Due("item", f"Item {number} waits for the user's answer in "
                               f"{thread_link(item['link'], 'worker thread')}: run done {number} when that worker "
                               "resumes.", number))
        task = tasks.get(item["task"])
        only_user = item.get("from_report") or item.get("settles")
        if task is not None and task["state"] in DONE and not only_user:
            entries.append(Due("item", f"Item {number}: task {task['name']} is {task['state']}. Run done {number}, or "
                               "keep it.", number))
    if unchanged:
        entries.append(Due("typed", f"For unchanged items answered in a worker thread ({first_names(unchanged, 'item')}), "
                           "run waiting <number> for the link. Run done <number> when that worker resumes."))
    return entries


def is_idle(state: dict) -> bool:
    """Return whether nothing wakes the lead: each worker waits on the user, or none runs, and no task can start. A
    planned task counts only when it can start (#791): one that waits for a waiting task wakes no one."""
    return bool(state["outcome"] and not any(can_start(state, task) for task in state["tasks"])
                and all(worker_waits(state, task) for task in state["tasks"] if task["state"] in ACTIVE))


def idle_line(state: dict, ready: str) -> str:
    return (ALL_WAIT if any(task["state"] in ACTIVE for task in state["tasks"]) else NO_WORKER) + ready


def due_entries(state: dict, compact: bool = False) -> list[Due]:
    """Return the due lines of the lead state; `compact`, for start, gives the count of paused tasks in place of their
    names, and leaves the line of an idle turn to github_lines."""
    # Only the owner can act on the takeover due line.
    entries = ([Due("takeover", TAKEOVER_LINE)]
               if state.get("takeover_due") and current_thread() == state.get("owner") else [])
    entries += [Due("start", line) for line in failed_start_lines(state)]
    entries += [Due("retry", line, name) for name, line in retry_lines(state, lead_state.utc_now())]
    if not state["outcome"]:
        # A wake after the discovery worker reports leads to the discover step, not to verify; after
        # the report, only the user starts the work (#545).
        if any(task["name"] == DISCOVERY_TASK and accepted(task) for task in state["tasks"]):
            entries.append(Due("outcome", "No outcome yet, and discover is verified: start no second discovery. Wait "
                               "until the user names the work."))
        else:
            entries.append(Due("outcome", "No outcome yet: run t3_project_lead.py discover."))
    entries += closeout_entries(state, {task["batch"] for task in state["tasks"]})
    entries += [Due("ready", ready_line(task), task["name"]) for task in state["tasks"] if can_start(state, task)]
    entries += merge_entries(state)
    # One line for all paused tasks, so that the view does not grow with them (#555).
    paused = [task["name"] for task in state["tasks"] if task["state"] == PAUSED]
    if paused:
        # start gives the count (#707): a due line that named 28 paused tasks made a lead cut the output.
        names = ", ".join(paused)
        if compact:
            names = f"{len(paused)} tasks; show --open lists them" if len(paused) > 1 else "1 task; show --open lists it"
        entries.append(Due("paused", f"Paused: {names}. Run task resume <name>... to plan them again, or task cancel "
                           "<name>."))
    entries += task_entries(state) + item_entries(state, compact)
    if not compact and is_idle(state):
        entries.append(Due("idle", idle_line(state, LOOK_UP)))
    return entries


def due_lines(state: dict, compact: bool = False) -> list[str]:
    return text_lines(state, due_entries(state, compact), compact)


def after_settle_lines(state: dict, batches: set[int]) -> list[str]:
    """Return the close-out and settle lines that task verified and task settled print for their batches."""
    return text_lines(state, closeout_entries(state, batches, include_settles=True))


def github_lines(state: dict) -> tuple[list[str], list[str]]:
    """Return the due lines that start adds from GitHub, and at most one line when a lookup fails. Each lookup of start
    runs here, keeps the due lines that it found, and shares that line. A failed lookup stops no start. The lookup of
    the ready issues runs only on an idle turn: otherwise a worker or a planned task wakes or occupies the lead."""
    prs, failed = pr_lines(state)
    due = text_lines(state, [Due("pr", line, name) for name, line in prs])
    failures = [failed] if failed else []
    ready = None
    try:
        # Without an outcome, no lookup runs: the discovery task lists the open work.
        numbers = triage_issues(state) if state["outcome"] else []
        if numbers:
            due.append(TRIAGE.format(first_names([f"#{number}" for number in numbers], ISSUES, " ")))
        if is_idle(state):
            ready = ready_issues(state)
    except GhFailed as error:
        failures.append(str(error))
    if is_idle(state):
        if ready is None:
            due.append(idle_line(state, UNKNOWN))
        elif ready:
            names = [f'#{number} "{title}"' for number, title in ready]
            due.append(idle_line(state, READY.format(len(ready), first_names(names, ISSUES, "; "))))
        else:
            due.append(idle_line(state, NONE_READY))
    if not failures:
        return due, []
    return due, [f"GitHub lookup failed: {' '.join(failures)} The due lines leave out what GitHub shows; the next "
                 "start asks again."]


def unrecorded_prs(state: dict) -> list[str]:
    prs, failed = pr_lines(state)
    if failed:
        raise Refused(f"the lookup of the PRs failed: {failed} Run due pr again")
    return [line for _, line in prs]


def issue_lines(state: dict) -> list[str]:
    try:
        return ([f"#{number} (needs-triage): plan a read-only triage task with --issue {number}, or add a wait item "
                 "that names it." for number in triage_issues(state)]
                + [f'#{number} (ready-for-agent): "{title}". When it is in scope, plan it with --issue {number}.'
                   for number, title in ready_issues(state)])
    except GhFailed as failed:
        raise Refused(f"the lookup of the open issues failed: {failed} Run due {ISSUES} again") from None


def page_lines(state: dict, kind: str | None, start: int) -> list[str]:
    """Return one page of the due lines, or of one kind, each in full with its links."""
    lookups = {WORKERS: worker_lines, ISSUES: issue_lines, "pr": unrecorded_prs}
    if kind in lookups:
        lines = [Due(kind, line) for line in lookups[kind](state)]
    else:
        lines = [entry for entry in due_entries(state) if kind in (None, entry.kind)]
    name = f"Due {kind}" if kind else "Due"
    end = min(start + PAGE - 1, len(lines))
    if not lines:
        output = [f"{name}: none."]
    elif start > end:
        output = [f"{name}: {len(lines)}. There is no line {start}."]
    else:
        output = [f"{name}: {len(lines)}. Lines {start} to {end}:",
                  *(f"- {line}" for line in text_lines(state, lines[start - 1:end], compact=False))]
    if end < len(lines):
        again = f"due {kind}" if kind else "due"
        output.append(f"For the next lines, run t3_project_lead.py {again} --from {end + 1}, or {again} again after you "
                      "did these.")
    if kind is None:
        output.append(f"Run t3_project_lead.py due pr and due {ISSUES} for what GitHub shows.")
    return output
