"""The task commands of t3_project_lead.py: task add, start, start-failed, worker, worktree, flag, pr,
later, merged, verified, settled, cancel, pause, and resume, and the commands outcome and criteria.

t3_project_lead.py imports this module. The script puts its siblings planning_folder.py and matt_automode.py on sys.path.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import planning_folder
from dev_skills_lib import gitx
from dev_skills_lib.lead import provider_usage
from dev_skills_lib.lead.due import failed_start_lines
from dev_skills_lib.lead.github import COMMIT, check_retrospective, looked_up_commit, show_issue
from dev_skills_lib.lead.items import add_item, worker_recommendations
from dev_skills_lib.lead.retry import replace_worker, replaced_text
from dev_skills_lib.lead.rules import due_rules
from dev_skills_lib.lead.state import (
    ACTIVE, CANCELLED, CLOSED_OUT, MERGED, PAUSED, PLANNED, PR_OPEN, RUNNING, SETTLED, VERIFIED, Refused, check_owner,
    load, parse_time, worktree_tops)
from dev_skills_lib.lead.tasks import (
    AUTO_MODE, OPEN_BATCH, REBASE_CHECKS, add_worktree, batch_done, batch_tasks, closeout_started, closeout_task,
    evidence_digest, evidence_refusal, find_task, link, merge_message, merge_order, merged_prs, move,
    next_place, note_new_thread, open_failed_starts, order_text, preserved, require, reuse_refusal, same_thread,
    settle_refusal, settles_due, start_refusal, text, thread_key,
    waiting_items, waiting_numbers, worker_flag, worker_link, worker_tasks, worker_text, worktree_path)
from dev_skills_lib.lead.tiers import (
    choices, git_targets, instance_drivers, instance_kind, limited, load_tiers, model_name, own_tier_first, tier_entry,
    without_flagged_models, worker_target)
from dev_skills_lib.lead.view import closeout_prs, item_text, read_history, task_times, time_text

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@/-]{0,63}")
# What task verified tells the lead to send a worker whose matt-automode run can finish.
FINISH_RUN = ('Send the worker: "Run matt_automode.py status, do the steps that it prints, then run '
              'matt_automode.py finish." Then run task verified again.')
# What the lead does for a live change of an auto worker (#1210).
ASK_IN_WORKER = ("The host can refuse a live change of this worker, also after an approval relay. If {name} makes a "
                 "live change, tell its worker to ask for it in its own thread before a timed sign-in, and send the "
                 "user there: {worker}. Do not also ask for it in this thread.")
READ_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RecursionError)
# The item that task verified adds for a talk task (#854). The user still talks with its worker, so only the user
# ends the item, and the worker keeps its pin until done.
TALK_ITEM = "Talk with the worker in its thread; tell me when you are done"
CHECK_TITLES = ("Check that each title matches the user's request; when one does not, ask the user before you start "
                "a worker.")
# The flag route: with tiers, a flagged worker restarts on another target of its tier, then on the targets of the
# other tiers in tier order, without a target whose model a flag of the task ran on (#942). Without tiers, it
# restarts on Codex, then on SONNET on Claude Code, without a step that a flag of the task ran on. Then the task
# waits on the user. The kind of a target is the driver of its instance in the T3 settings file, read for each
# route. Without that file or a record, the kind comes from the start of its providerInstanceId, as T3 Code names a
# new instance after its driverKind.
SONNET = "claude-sonnet-5-6"
CODEX_KIND, CLAUDE_KIND = "codex", "claudeAgent"
# The label of each step of the flag route without tiers, in route order.
ROUTE_LABELS = {CODEX_KIND: "Codex", CLAUDE_KIND: "Sonnet"}
LINE_ONE = {CODEX_KIND: "the Codex form, $dev-skills:<skill>", CLAUDE_KIND: "the Claude Code form, /dev-skills:<skill>"}
ROUTE_END = ("Start the next worker on the first target of step 1. When that target has hit its usage limit, take "
             "the next target of the step that has not; when none is free, wait for the reset that its message "
             "names. Take the next step only when orchestrator_capabilities lists no target of a step. Then run "
             "task worker {name} <new link> --worktree <path>.")
TIER_ROUTE_END = ("Start the next worker on the first target above that orchestrator_capabilities lists and that "
                  "has not hit its usage limit; when none is free, wait for the reset that its message names. Then "
                  "run task worker {name} <new link> --worktree <path>.")
ROUTE_USED_UP = ("Each step of the flag route flagged a worker: name a provider instance and model for this task, "
                 "or cancel it")


def change_outcome(state, args, time):
    state["outcome"] = text(args.text, "outcome")
    return "Outcome set.", {"text": state["outcome"]}


def change_criteria(state, args, time):
    state["criteria"] = text(args.text, "criteria")
    return "Criteria set.", {"text": state["criteria"]}


def change_task_add(state, args, time):
    name = args.name
    if not NAME.fullmatch(name):
        raise Refused("a task name has lowercase letters, digits, and hyphens, at most 24 characters")
    if any(task["name"] == name for task in state["tasks"]):
        raise Refused(f"a task named {name} already exists")
    title = text(args.title, "title")
    highest = max((task["batch"] for task in state["tasks"]), default=1)
    if args.batch is not None:
        batch = args.batch
    elif closeout_started(state, highest) or (args.kind == "work" and merged_prs(state, highest)):
        # A batch stops growing when its first PR merges (#560), so its close-out waits only for the
        # tasks that it had then. Check and close-out tasks keep the highest batch.
        batch = highest + 1
    else:
        batch = highest
    if not 1 <= batch <= highest + 1:
        raise Refused(f"the batch must be from 1 to {highest + 1}")
    if closeout_started(state, batch):
        raise Refused(f"the close-out of batch {batch} has started; use --batch {highest + 1}")
    if args.kind == "check":
        if not args.of:
            raise Refused("a check task needs --of <task>")
        find_task(state, args.of)
    elif args.of:
        raise Refused("only a check task takes --of")
    if args.kind == "closeout" and closeout_task(state, batch):
        raise Refused(f"batch {batch} already has a close-out task")
    if args.kind == "closeout" and not batch_done(state, batch):
        # A lead starts the worker before task start, so a refusal there came after the worker ran (#644).
        raise Refused(OPEN_BATCH.format(batch))
    due = settles_due(state, batch) if args.kind == "closeout" else []
    if due:
        # The cleanup line names the worktrees of settled tasks only, so the settles come first.
        raise Refused(f"batch {batch} has a settle due for {', '.join(due)}: unpin and settle each worker that a "
                      "due line lists, run task settled <name>..., then add the close-out")
    for other in args.after:
        find_task(state, other)
    if any(issue < 1 for issue in args.issue):
        raise Refused("an issue number is positive")
    issues = list(dict.fromkeys(args.issue))
    shown = [show_issue(issue) for issue in issues]
    task = {"name": name, "title": title, "kind": args.kind, "of": args.of, "batch": batch,
            "after": list(dict.fromkeys(args.after)), "issues": issues,
            "scientific": args.scientific, "state": PLANNED, "worker": None, "branch": None,
            "worktrees": [], "started": None, "prs": [], "changed": time}
    event = {"task": name, "to": PLANNED, "batch": batch, "kind": args.kind}
    if args.writes_git or args.kind == "closeout":
        task["writes_git"] = event["writes_git"] = True
    if args.talk:
        # The user talks with the worker after its report (#854); an older state has no mark.
        task["talk"] = event["talk"] = True
    state["tasks"].append(task)
    message = f"Task {name} added to batch {batch}."
    if shown:
        message += " " + "\n".join([*shown, CHECK_TITLES])
    return message, event


def thread_worktree(folder: str, state: dict, worker: str, task: dict) -> str | None:
    """Find the latest path recorded for this worker on another task."""
    others = [other for other in worker_tasks(state, worker, task) if other["state"] != SETTLED]
    if not others:
        return None
    # A state save can outlive a failed event append. Never fall back to an earlier task's path.
    latest = max(other["started"] or "" for other in others)
    pending = {other["name"]: other for other in others if (other["started"] or "") == latest}
    path = None
    for event in reversed(read_history(folder)):
        if event.get("command") not in ("task start", "task worker", "task worktree"):
            continue
        other = pending.pop(event.get("task"), None)
        if not other:
            continue
        # Several tasks can start in one second. The last event gives their order.
        if path is None:
            paths = other.get("worktrees")
            if event.get("worker") != worker or not paths or event.get("worktree") != paths[-1]:
                return None
            path = paths[-1]
        if not pending:
            return path
    return None


def assignment(state, task, args) -> tuple[str, str]:
    worker = worker_link(args.worker)
    reason = reuse_refusal(state, worker, task)
    if reason:
        raise Refused(reason)
    path = args.worktree if args.worktree is not None else thread_worktree(args.folder, state, worker, task)
    if not path:
        raise Refused(f"Read {worker} with t3_thread_read and retry with --worktree set to its worktreePath")
    return worker, worktree_path(path)


def show_thread(worker: str) -> tuple[str, dict]:
    """Return the thread ID of a worker link and the thread that the t3 CLI shows for it, or raise one of
    READ_ERRORS."""
    # A delegated thread ID can itself contain percent escapes. T3 needs the literal ID.
    thread_id = worker.rsplit("/", 1)[1]
    cli = os.environ.get("T3CODE_CLI_PATH") or "t3"
    result = subprocess.run([cli, "thread", "show", "--json", "--messages", "1", thread_id],
                            capture_output=True, text=True, timeout=10, check=True)
    return thread_id, json.loads(result.stdout)["thread"]


def read_worker_mode(value: str) -> tuple[str | None, str]:
    """Return the runtimeMode of a worker's thread, or None and the reason, before taking the state lock. A failed
    read refuses no start."""
    try:
        thread_id, thread = show_thread(worker_link(value))
        if thread["threadId"] != thread_id:
            return None, "t3 showed another thread"
        mode = thread.get("runtimeMode")
    except (Refused, *READ_ERRORS) as error:
        return None, type(error).__name__
    return (mode, "") if isinstance(mode, str) and mode else (None, "no runtimeMode")


def record_mode(task: dict, args, event: dict) -> str:
    """Record the mode of the task's new worker, and return the line for the lead: the host of an auto worker can ask
    the user again after an approval relay, so only the worker asks for a live change."""
    mode, problem = args.worker_mode
    task["runtime_mode"] = event["runtime_mode"] = mode
    if mode not in (AUTO_MODE, None):
        return ""
    found = "auto." if mode else (f"not read ({problem}). The task keeps its worker. Read runtimeMode with t3_thread_read. "
                                  "If it is auto:")
    return f"\nWorker mode of {task['name']}: {found} " + ASK_IN_WORKER.format(name=task["name"],
                                                                              worker=worker_text(task))


def change_task_start(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED,), "task start")
    reason = start_refusal(state, task)
    if reason:
        raise Refused(reason)
    worker, worktree = assignment(state, task, args)
    task["worker"] = worker
    task["branch"] = link(args.branch, "branch") if args.branch else None
    # A task that failed to start keeps the path of the failed thread.
    add_worktree(task, worktree)
    task["started"] = time
    event = move(task, RUNNING, time, worker=task["worker"], branch=task["branch"], worktree=worktree)
    # T3 settles a delegated worker when its turn ends, unless the thread is pinned (#668) or has a marked wait.
    return (f"{task['name']} is running. Pin its worker with t3_thread_organize."
            f"{note_new_thread(state, worker, task, time, event)}{record_mode(task, args, event)}"
            f"{due_rules(state, 'task-start')}"), event


def change_task_start_failed(state, args, time):
    """Record a thread that did not start for a task (#602). A running task is planned again."""
    task = find_task(state, args.name)
    require(task, (PLANNED, RUNNING), "task start-failed")
    if task["prs"]:
        raise Refused(f"{task['name']} has a PR, so its worker started")
    thread = worker_link(args.thread) if args.thread else None
    if task["state"] == RUNNING:
        if thread and thread != task["worker"]:
            raise Refused(f"{task['name']} runs on {task['worker']}, not on {thread}")
        thread = task["worker"]
        task["worker"], task["branch"], task["started"] = None, None, None
        event = move(task, PLANNED, time, failed_thread=thread)
    else:
        event = {"task": task["name"], "from": PLANNED, "to": PLANNED, "failed_thread": thread}
    if not open_failed_starts(state):
        # A record that a started thread closed holds no failure of this outage.
        state["failed_starts"] = []
    # A failure after a new thread ends that thread's trial.
    state.pop("start_trial", None)
    state.setdefault("failed_starts", []).append({"task": task["name"], "thread": thread, "time": time})
    return f"{task['name']}: the thread start failed, and {task['name']} is planned. " + \
        failed_start_lines(state)[0], event


def change_task_evidence(state, args, time):
    task = find_task(state, args.name)
    if not task["worker"] or not task.get("worktrees"):
        raise Refused(f"record the worktree of {args.name} first")
    if thread_key(task["worker"]) is None:
        raise Refused(f"cannot identify the worker of {args.name}")
    item = next((i for i in state["items"] if i["number"] == args.number and not i.get("settles")), None)
    if item is None:
        raise Refused(f"no waiting decision for item {args.number}")
    root = os.path.realpath(task["worktrees"][-1])
    files = item.setdefault("evidence", [])
    for path in args.paths:
        if not Path(path).name or Path(path).is_absolute() or ".." in Path(path).parts or not path.isprintable():
            raise Refused("give a relative file path inside the worktree")
        if not any(f["root"] == root and f["path"] == path and f["worker"] == task["worker"] for f in files):
            files.append({"task": args.name, "worker": task["worker"], "root": root, "path": path})
    message = evidence_refusal(state, task["worker"]) or f"Evidence for item {args.number} is saved."
    return message, {"task": args.name, "item": args.number, "paths": args.paths}


def change_task_preserve(state, args, time):
    find_task(state, args.name)
    saved = []
    for item in state["items"]:
        for file in item.get("evidence", []):
            if file["task"] != args.name:
                continue
            if not preserved(file):
                root = Path(file["root"])
                path = root / file["path"]
                try:
                    if root in Path(args.folder).resolve().parents or not linked_checkout(str(root)):
                        raise Refused(f"{root} must be a separate linked worktree of this repository")
                    digest = evidence_digest(path)
                    with path.open("rb") as source, tempfile.NamedTemporaryFile(
                            dir=args.folder, prefix=f"evidence-{item['number']}-", delete=False) as target:
                        shutil.copyfileobj(source, target)
                    file.update(saved=target.name, sha256=digest)
                    if not preserved(file):
                        raise Refused(f"cannot verify the copy of {path}. Keep the worker pinned.")
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                    raise Refused(f"cannot preserve {path}: {error}. Keep the worker pinned.") from None
            saved.append(file["saved"])
    if not saved:
        raise Refused(f"no pending evidence for {args.name}")
    return "Saved evidence: " + ", ".join(saved), {"task": args.name, "saved": saved}


def change_task_worker(state, args, time):
    task = find_task(state, args.name)
    require(task, ACTIVE, "task worker")
    reason = evidence_refusal(state, task["worker"])
    if reason:
        raise Refused(reason)
    worker, worktree = assignment(state, task, args)
    replaced = replace_worker(state, task, worker)
    old, task["worker"] = task["worker"], worker
    # The replaced worker's path stays: the close-out reads its sessions too (#556).
    add_worktree(task, worktree)
    event = {"task": task["name"], "from": task["state"], "to": task["state"], "old_worker": old,
             "worker": task["worker"], "worktree": worktree, "replaced": replaced}
    # The thread is this task's now (#633): each accepted or cancelled task that records it has no thread
    # of its own to settle, so it is settled here, also before its batch's close-out, and no due line names
    # it. closeout_lines still reads its worker, worktrees, and PRs.
    taken = [other for other in worker_tasks(state, worker, task)
             if other["state"] in (VERIFIED, CLOSED_OUT, CANCELLED)]
    for other in taken:
        other["state"], other["changed"] = SETTLED, time
    if taken:
        event["settled"] = [other["name"] for other in taken]
    taken_text = "".join(f" {other['name']} is settled: {task['name']} took its thread." for other in taken)
    trial = note_new_thread(state, task["worker"], task, time, event)
    release = (f"Keep the replaced worker {old} pinned until the task is verified or cancelled: the new worker uses its "
                "worktree." if replaced else f"Unpin and settle the replaced worker now: {old}")
    return (f"{task['name']} has a new worker: pin it with t3_thread_organize. {release}{taken_text}"
            f"{trial}{record_mode(task, args, event)}{'' if replaced else due_rules(state, 'closeout')}"), event


def repair_target(state, args) -> dict:
    task = find_task(state, args.name)
    require(task, ACTIVE + (MERGED, VERIFIED, CLOSED_OUT, CANCELLED), "task worktree")
    if worker_link(args.worker) != task["worker"]:
        raise Refused(f"give the current worker of {args.name}: {task['worker']}")
    return task


def linked_checkout(path: str) -> bool:
    # Git lists the main checkout first. A stale entry can point to another repository's checkout.
    if path not in map(os.path.realpath, worktree_tops(".")[1:]):
        return False
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    lead = gitx.run(".", *common)
    worker = gitx.run(path, *common, "--show-toplevel")
    if lead.returncode or worker.returncode:
        return False
    expected = [os.path.realpath(lead.stdout.rstrip("\n")), path]
    return [os.path.realpath(line) for line in worker.stdout.splitlines()] == expected


def check_worker_checkout(folder: str, args) -> str:
    """Return the checked path before taking the state lock. Recheck the worker under the lock."""
    state = load(folder)
    check_owner(state)
    worker = repair_target(state, args)["worker"]
    path = worktree_path(args.worktree)
    try:
        thread_id, thread = show_thread(worker)
        actual = thread["worktreePath"]
        if (thread["threadId"] != thread_id or not isinstance(actual, str) or not os.path.isabs(actual)
                or not os.path.isdir(actual) or os.path.realpath(actual) != os.path.realpath(path)):
            raise Refused(f"check the worker and its worktreePath with t3_thread_read: {worker}")
        checked = worktree_path(os.path.realpath(path))
        if not os.path.isfile(os.path.join(path, ".git")) or not linked_checkout(checked):
            raise Refused(f"{path} must be a linked worktree of this repository")
    except READ_ERRORS as error:
        raise Refused(f"cannot check the checkout of {worker}: {error}") from None
    return checked


def change_task_worktree(state, args, time):
    task = repair_target(state, args)
    path = args.checked_path
    if path in map(os.path.realpath, task.get("worktrees") or []):
        raise Refused(f"{args.name} already records {path}")
    add_worktree(task, path)
    event = {"task": args.name, "worker": task["worker"], "worktree": path}
    return f"{args.name} now records {path}.", event


def one_word(value: str, what: str) -> str:
    if not value or any(char.isspace() for char in value):
        raise Refused(f"the {what} must be one word; got {value!r}")
    return value


def route_left(flags: list, drivers: dict | None) -> list[str]:
    """Return the steps of the flag route without tiers that no flag of `flags` ran on: a flag on a Codex instance,
    by the driver in `drivers`, or on the current or previous Sonnet fallback."""
    used = {CODEX_KIND for flag in flags if instance_kind(flag["instance"], drivers) == CODEX_KIND}
    used |= {CLAUDE_KIND for flag in flags if flag["model"].casefold().startswith((SONNET, "claude-sonnet-5-5"))}
    return [kind for kind in ROUTE_LABELS if kind not in used]


def checked_flag(state: dict, args) -> tuple[dict, str, str]:
    """Return the task of a flag, and the instance and model of its worker; refuse a flag that task flag cannot
    record."""
    task = find_task(state, args.name)
    require(task, ACTIVE, "task flag")
    instance, model = one_word(args.instance, "providerInstanceId"), one_word(args.model, "model")
    flagged = worker_flag(state, task["worker"])
    if flagged is not None:
        raise Refused(f"{task['worker']} is flagged already (flag {flagged[1]} of {flagged[0]['name']}): send "
                      "nothing more to it. Start the next worker as the flag route says, and run task worker "
                      f"{task['name']} <new link> --worktree <path>")
    return task, instance, model


def task_flag_usage(folder: str, args) -> tuple[str, list, dict, list[str]] | None:
    """Read provider usage before taking the state lock. The locked change rechecks the worker
    against the same tiers snapshot."""
    try:
        state = load(folder)
        check_owner(state)
        task, instance, model = checked_flag(state, args)
        tiers = load_tiers()[0]
    except (OSError, ValueError, Refused):
        return None
    if tiers is None:
        return None
    flags = task.get("flags", []) + [{"instance": instance, "model": model}]
    route, _ = flag_tiers(tiers, flags, task, instance_drivers() if task.get("writes_git") else None)
    return (task["worker"], tiers, *provider_usage.read_tiers(route, folder=folder))


def flag_tiers(tiers: list, flags: list, task: dict, drivers: dict | None) -> tuple[list, list[str]]:
    """Locate the worker's tier before excluding flagged models and checking Git access."""
    last = flags[-1]["instance"], model_name(flags[-1]["model"])
    route = without_flagged_models(own_tier_first(tiers, last), flags)
    return git_targets(route, drivers) if task.get("writes_git") else (route, [])


def tier_route(tiers: list, usage: dict, drivers: dict | None) -> tuple[list[str], str | None]:
    """Keep limited targets visible for their reset times, after the eligible route."""
    route = list(choices(tiers, usage, set()))
    next_target = f"{route[0]['providerInstanceId']} {route[0]['model']}" if route else None
    route.extend(target for tier in tiers for target in tier if limited(target, usage))
    steps = [f"{tier_entry(worker_target(target), usage)}, with line 1 in "
             f"{LINE_ONE.get(instance_kind(target['providerInstanceId'], drivers), 'the form of its host')}."
             for target in route]
    return steps, next_target


def route_step(kind: str) -> str:
    """Return a step of the flag route without tiers: the driverKind to find in orchestrator_capabilities."""
    if kind == CODEX_KIND:
        where = f"a provider instance of driverKind {kind} in orchestrator_capabilities, with its first model"
    else:
        where = f"{SONNET} on a provider instance of driverKind {kind} in orchestrator_capabilities"
    return f"{ROUTE_LABELS[kind]}: {where}, with line 1 in {LINE_ONE[kind]}."


def change_task_flag(state, args, time):
    """Record a flag of the worker of a task, and print the rest of the flag route.

    A worker is flagged once: a rephrased request in its thread is the same flagged session. With tiers, a target
    drops out of the route when a flag of the task ran on its model. Without tiers, a step of the route is used
    when a flag of the task ran on it, so a worker that started on Codex or Sonnet skips that step. When no step
    is left, the task waits on the user.
    """
    task, instance, model = checked_flag(state, args)
    name, worker = task["name"], task["worker"]
    flags = task.get("flags") or []
    # run_change reads the tiers and provider usage before it takes the lock (#784). The instance and model name
    # the worker of that read: a worker that the lead replaced during the read is not the flagged one.
    read, tiers, usage, usage_lines = getattr(args, "usage", None) or (worker, None, None, [])
    if read != worker:
        raise Refused(f"the worker of {name} changed during the usage read, from {read} to {worker}: run "
                      f"task flag again with the instance and model of the worker that was flagged")
    note = None
    if usage is None:
        try:
            tiers = load_tiers()[0]
        except Refused as error:
            note = f"Tiers: {error}."
    task["flags"] = flags + [{"worker": worker, "instance": instance, "model": model, "time": time}]
    drivers = instance_drivers()
    reasons = []
    used_up = ROUTE_USED_UP
    if tiers is not None:
        tiers, reasons = flag_tiers(tiers, task["flags"], task, drivers)
        steps, next_target = tier_route(tiers, usage or {}, drivers)
        end = TIER_ROUTE_END
        if reasons:
            used_up = "Name an eligible target that can write the shared .git folder, or cancel this task"
    elif note and task.get("writes_git"):
        steps, next_target, reasons = [], None, [note]
        used_up = "Fix the tiers file before retrying this task that writes shared Git state"
    else:
        kinds = route_left(task["flags"], drivers)
        steps, next_target, end = [route_step(kind) for kind in kinds], next(iter(kinds), None), ROUTE_END
    event = {"task": name, "from": task["state"], "to": task["state"], "flag": len(task["flags"]),
             "worker": worker, "instance": instance, "model": model,
             "next": next_target or ("wait" if steps else "user")}
    lines = [f"{name}: flag {len(task['flags'])} recorded: {model} on {instance}, worker {worker}. Send nothing "
             "more to that thread."]
    if steps:
        lines.append(f"Flag route of {name}, from its next step:")
        lines += [f"{number}. {step}" for number, step in enumerate(steps, 1)]
        lines += [f"{len(steps) + 1}. The user: run wait --task {name}.", end.format(name=name)]
        if note:
            lines.append(f"{note} Until the user fixes it, the flag route works as without a tiers file.")
        lines += usage_lines
    else:
        item = add_item(state, time, body=used_up, task=task)
        event["item"] = item["number"]
        lines.append(f"Flag route of {name}: used up, so {name} waits on the user. Item {item['number']} added: "
                     f"{item_text(item)}")
    return "\n".join(lines + reasons), event


def change_task_pr(state, args, time):
    task = find_task(state, args.name)
    require(task, ACTIVE + (MERGED,), "task pr")
    if args.package is not None and not PACKAGE.fullmatch(args.package):
        raise Refused("a package name has letters, digits, and . _ @ / -, at most 64 characters")
    recorded = next((pr for pr in task["prs"] if pr["number"] == args.number), None)
    if recorded is not None and args.package is not None and not recorded["merged"] and not recorded.get("package"):
        # A PR recorded without a package joins the end of the merge order (#660).
        recorded["package"], recorded["place"] = args.package, next_place(state)
        return (f"{task['name']}: PR #{args.number} is in the merge order of {args.package}: "
                f"{order_text(state, args.package)}.", {"task": task["name"], "pr": args.number,
                                                         "package": args.package})
    if args.number < 1 or recorded is not None:
        raise Refused(f"PR #{args.number} is not a new positive PR number for {task['name']}")
    pr = {"number": args.number, "commit": None, "merged": None}
    message = f"{task['name']}: PR #{args.number} is open."
    if args.package is not None:
        # The PRs of one package raise the same versions, so each merge makes the others conflict (#660).
        pr["package"], pr["place"] = args.package, next_place(state)
    task["prs"].append(pr)
    event = move(task, PR_OPEN, time, pr=args.number)
    if args.package is not None:
        event["package"] = args.package
        message += f" Merge order of {args.package}: {order_text(state, args.package)}."
    return message, event


def change_task_later(state, args, time):
    """Move an open PR to the end of the merge order of its package (#660), such as a PR that waits on the
    user, so that the next PR can merge."""
    task = find_task(state, args.name)
    pr = next((pr for pr in task["prs"] if pr["number"] == args.number and not pr["merged"]), None)
    if pr is None or task.get("cancelled"):
        raise Refused(f"PR #{args.number} is not an open PR of {task['name']}")
    if not pr.get("package"):
        raise Refused(f"PR #{args.number} has no package, so it has no merge order; add it with task pr "
                      f"{task['name']} {args.number} --package <name>")
    pr["place"] = next_place(state)
    package = pr["package"]
    return (f"PR #{args.number} is last in the merge order of {package}: {order_text(state, package)}.",
            {"task": task["name"], "pr": args.number, "package": package, "to": "last"})


def change_task_merged(state, args, time):
    task = find_task(state, args.name)
    require(task, (PR_OPEN,), "task merged")
    pr = next((pr for pr in task["prs"] if pr["number"] == args.number), None)
    if pr is None or pr["merged"]:
        raise Refused(f"PR #{args.number} is not an open PR of {task['name']}")
    commit = args.commit or looked_up_commit(task["name"], args.number)
    if not COMMIT.fullmatch(commit):
        raise Refused("a commit is 7 to 40 lowercase hexadecimal characters")
    pr["commit"], pr["merged"] = commit, time
    new = MERGED if all(item["merged"] for item in task["prs"]) else PR_OPEN
    event = move(task, new, time, pr=args.number, commit=commit)
    message = f"{task['name']}: PR #{args.number} merged; the task is {new}."
    if not args.commit:
        message += f" GitHub gives the merge commit {commit}."
    order = merge_order(state, pr["package"]) if pr.get("package") else []
    if order:
        after, after_pr = order[0]
        message += (f" Next in the merge order of {pr['package']}: #{after_pr['number']} ({after['name']}). "
                    f"Resume only its worker, {worker_text(after)}, to rebase once and merge; the others wait. "
                    f"{REBASE_CHECKS} {merge_message(after_pr['number'])}{due_rules(state, 'pr')}")
    return message + due_rules(state, "task-merged"), event


def check_runs(task: dict) -> list[str]:
    """Read the matt-automode run states in the worktrees that `task` records, and return a note for each open
    run of its worker's thread that finish cannot end. Refuse an open run of that thread with the records of
    phases 1 to 3, and a run state that cannot be read. A missing worktree holds no run state."""
    # Imported here, so that the hook, which imports t3_project_lead.py and so this module, does not load it.
    import matt_automode

    notes = []
    if not task["worker"]:
        return notes
    for worktree in task.get("worktrees") or []:
        if not os.path.isdir(worktree):
            continue
        runs = []
        try:
            for folder in planning_folder.list_folders(worktree):
                path = os.path.join(folder, matt_automode.STATE_FILE)
                try:
                    os.lstat(path)
                except FileNotFoundError:
                    continue
                except OSError as error:
                    # A folder that cannot be searched can hide a run state, so it fails closed.
                    raise matt_automode.Refused(f"cannot read the run state {path}: {error}") from None
                runs.append((path, matt_automode.load(folder)))
        except (planning_folder.Failed, matt_automode.Refused) as error:
            raise Refused(f"{task['name']}: {error}. Ask its worker {worker_text(task)} to fix it, then run task "
                          "verified again.") from None
        for path, run in runs:
            owner = run.get("owner")
            if run.get("finished") or not isinstance(owner, str) or not same_thread(task["worker"], owner):
                continue
            missing = matt_automode.first_missing(run)
            if missing is None:
                raise Refused(f"{task['name']}: the matt-automode run {path} of its worker {worker_text(task)} has "
                              f"no finish time. {FINISH_RUN}")
            notes.append(f"The matt-automode run {path} of its worker has no finish time and no record of phase "
                         f"{matt_automode.PHASE_NUMBER[missing]} {missing}, so finish cannot end it.")
    return notes


def change_task_verified(state, args, time):
    task = find_task(state, args.name)
    if task["state"] == PR_OPEN:
        raise Refused(f"{task['name']} has an open PR; verify it after task merged")
    if task["state"] == RUNNING and task["prs"]:
        raise Refused(f"{task['name']} has a PR that is not merged")
    require(task, (RUNNING, MERGED), "task verified")
    name = task["name"]
    if args.no_pr and task["prs"]:
        raise Refused(f"{name} has a recorded PR; --no-pr is for a task that makes no PR")
    if task["state"] == RUNNING and not args.no_pr:
        # A lead verified four running tasks whose workers had merged PRs, so the state recorded none (#631).
        raise Refused(f"{name} is running with no recorded PR. Record each PR with task pr {name} <n>, "
                      f"and its merge with task merged {name} <n> <commit>, then verify it. For a task that "
                      "makes no PR, such as a read-only check, add --no-pr.")
    recommend_lines = worker_recommendations(task, args.recommend, args.decisions)
    notes = check_runs(task)
    if task["kind"] == "closeout":
        prs = closeout_prs(state, args.folder, task["batch"])
        if prs:
            check_retrospective(task["batch"], prs[-1]["number"])
    event = move(task, VERIFIED, time, decisions=args.decisions)
    task["result"] = args.results[name]
    task["verified_at"] = time
    task["verified_order"] = max(other.get("verified_order", 0) for other in state["tasks"]) + 1
    if args.no_pr:
        event["no_pr"] = True
    message = f"{task['name']} is verified."
    times = task_times(args.folder, state, parse_time(time)).get(name)
    if times:
        message += f" Time: {time_text(times)}."
    message += "".join(f" {note}" for note in notes)
    # The user still talks with the worker of a talk task after its report (#854).
    talk = bool(task.get("talk") and task["worker"])
    # T3 settles an unpinned worker, also while an item of its task waits on the user (#679).
    waits = bool(args.decisions or talk or waiting_items(state, task))
    reason = evidence_refusal(state, task["worker"])
    if reason:
        message += " " + reason
    elif task["worker"] and not waits:
        message += f" Unpin its worker {task['worker']} with t3_thread_organize."
    message += replaced_text(task)
    if task["kind"] == "closeout":
        closed = [other for other in batch_tasks(state, task["batch"])
                  if other["state"] == VERIFIED and other["kind"] != "closeout"]
        for other in closed:
            other["state"], other["changed"] = CLOSED_OUT, time
        event["closed_out"] = [other["name"] for other in closed]
        message += f" Batch {task['batch']} is closed out: {', '.join(event['closed_out']) or 'no task'}."
    if args.decisions:
        # The report's numbered decisions wait on the user until the lead runs done (#567).
        item = add_item(state, time, task=task, decisions=args.decisions, recommend_lines=recommend_lines)
        event["item"] = item["number"]
        message += f" Item {item['number']} added: {item_text(item)}"
    if talk:
        # Only the user ends the talk, so the item keeps the worker pinned until done.
        item = add_item(state, time, body=TALK_ITEM, task=task)
        event["talk_item"] = item["number"]
        message += f" Item {item['number']} added: {item_text(item)}"
    if task["worker"] and waits:
        waiting = waiting_items(state, task)
        verb = "waits" if len(waiting) == 1 else "wait"
        message += f" Keep its worker pinned while {waiting_numbers(waiting)} {verb} on the user"
        message += "." if reason else ": done of the last waiting item tells you to unpin it."
    return message, event


def prepare_verification(args) -> None:
    """Check the decision count and the results before verifying any task."""
    if args.decisions is None:
        raise Refused("task verified needs --decisions N: the number of decisions that its report numbers "
                      "for the user, or 0")
    if args.decisions < 0:
        raise Refused("the number of decisions is 0 or more")
    names = dict.fromkeys(args.name)
    if args.decisions and len(names) > 1:
        raise Refused("a count above 0 takes one task name: verify each task with decisions by itself")
    if len(args.result) != len(names):
        raise Refused("task verified needs one --result per distinct task, in task order")
    args.results = {name: text(value, "result") for name, value in zip(names, args.result)}


def change_task_settled(state, args, time):
    task = find_task(state, args.name)
    reason = settle_refusal(state, task)
    if reason:
        raise Refused(reason)
    return f"{task['name']} is settled.", move(task, SETTLED, time)


def change_task_cancel(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED, PAUSED) + ACTIVE, "task cancel")
    if task["worker"] is None:
        task["cancelled"] = True
        return (f"{task['name']} is cancelled. It has no worker: run task settled {task['name']}.",
                move(task, CANCELLED, time))
    # The worker can no longer watch its compute jobs, so each open one needs another job owner or a stop first.
    if args.jobs is None:
        raise Refused(f"task cancel {task['name']} needs --jobs: none when its worker has no open compute jobs, moved "
                      "after another worker became their job owner, or stopped after they were stopped")
    task["cancelled"] = True
    action = evidence_refusal(state, task["worker"]) or f"Unpin and settle its worker: {task['worker']}"
    if task.get("replaced"):
        action += "." + replaced_text(task)
    return f"{task['name']} is cancelled. {action}{due_rules(state, 'closeout')}", move(task, CANCELLED, time, jobs=args.jobs)


def change_task_pause(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED,), "task pause")
    return f"{task['name']} is paused.", move(task, PAUSED, time)


def change_task_resume(state, args, time):
    task = find_task(state, args.name)
    require(task, (PAUSED,), "task resume")
    return f"{task['name']} is planned again.", move(task, PLANNED, time)
