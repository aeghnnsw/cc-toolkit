"""The views of t3_project_lead.py: the waiting list, the dashboard and its status, the task lines
and times, and the views of show, start, report, and closeout. due.py gives the due lines.

t3_project_lead.py, items.py, and changes.py import this module.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shlex
import subprocess
from urllib.parse import quote

from dev_skills_lib import gitx, mdparts
# The callers outside state.py call lead_state.utc_now(), so that a test that sets the clock there reaches them.
from dev_skills_lib.lead import jobs, routine, state as lead_state
from dev_skills_lib.lead.due import due_lines, github_lines
from dev_skills_lib.lead.github import retro_heading
from dev_skills_lib.lead.retry import count_text
from dev_skills_lib.lead.rules import saved_rules, timing_text
from dev_skills_lib.lead.state import (
    ACTIVE, CLOSED_OUT, DONE, EVENTS_FILE, MERGED, OTHER_STATES, SETTLED, Refused, current_thread, parse_time,
    recommendations, with_period, worktree_tops)
from dev_skills_lib.lead.tasks import (
    AUTO_MODE, accepted, batch_closed, batch_done, batch_tasks, closeout_task, evidence_refusal, find_task, merged_prs,
    settles_due, thread_link, worker_text, worker_waits)

# What the closeout step prints last: the cleanup line of the close-out brief, which the lead copies exactly
# (#820). The cleanup plan sees only top-level T3 threads through the t3 CLI, so the close-out worker keeps each
# worktree of an unsettled T3 thread, also of a delegate_task thread that no lead state records, and asks
# nothing: a later run removes it. repo-cleanup --ended drops the session-log protection of each listed worktree.
CLEANUP_CHECK = ('Cleanup line: "After the retrospective, run t3_thread_list with includeSubagents true and '
                 "settled false, and read the worktreePath of each listed thread with t3_thread_read and limit 1. "
                 "Remove no linked worktree that such a thread uses, and nothing in it: report it as kept. "
                 "If a worktree is already gone, report it and go on. If a question about its files is still open, "
                 "drop the question.")
# The user needs no question about the hook logs and planning folders of merged or accepted tasks (#1191).
CLEANUP_FINISHED = (" Then, in each of these worktrees of merged or accepted tasks that no such thread uses ({}), "
                    "list the content of logs/ and of the planning folder under .scratch/. Without asking, delete "
                    "logs/ when it holds only ignored hook logs, such as post_tool_use.jsonl and hook_errors.log, and "
                    "the planning folder when it holds only planning files. Otherwise keep the folder and ask.")
CLEANUP_ENDED = " Run repo-cleanup with --ended <path> for each path of this list that no such thread uses: {}\""
CLEANUP_PLAIN = ' Run repo-cleanup."'
# What closeout prints in place of the cleanup line while a task of a batch has a settle due: a list from before
# the settles leaves out the batch's worktrees.
SETTLE_FIRST = ("Cleanup line: none until the settles. Settle the workers of {} as the due lines say, then run "
                "t3_project_lead.py closeout again.")
# What each view of a thread that does not own the lead state prints: a lead that was not the owner reported the
# owner's list as its own (#796).
NOT_OWNER = ("This thread is not the owner: it can read the lead state but not change it. It leads nothing, and "
             "the dashboard belongs to the owner. To move the lead to this thread, run takeover.")
# The heading of the waiting items that the user answers in a worker's thread (#611).
TYPED_HEADER = "Type in that thread ({count}): write each answer in the linked worker thread."
# How many decisions show --decisions prints without an ID.
DECISIONS_SHOWN = 20
# Text inside HTML comments and elements cannot supply a visible report.
HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
HIDDEN_TAG = re.compile(r"<(/?)(details|pre|script|style)\b[^>]*>", re.I)


def item_text(item: dict, recommend: bool = True) -> str:
    """Return a waiting item without its number. An --answer-in item starts with its worker link (#611).
    recommend=False leaves out the recommendation, which the waiting list prints on its own line."""
    answer_in = item.get("answer_in")
    if answer_in:
        line = f"In {thread_link(item['link'], 'worker thread')}: "
    else:
        line = f"[{item['task']}] " if item["task"] else ""
    line += with_period(item["text"])
    if item["decisions"] and not item["text"].endswith(("decision", "decisions")):
        line += f" Decisions: {item['decisions']}."
    if recommend:
        line += "".join(f" Recommended: {with_period(value)}" for value in recommendations(item))
    if item["link"] and not answer_in:
        label = f"{item['task']} thread" if item["task"] else "thread"
        line += f" {thread_link(item['link'], label)}"
    return line


def report_items(state: dict) -> list[dict]:
    """A copy can go stale after the lead asks the user to settle. Digest the instruction the user sees."""
    items = []
    for item in state["items"]:
        if item.get("settles") and evidence_refusal(state, item["link"]):
            item = dict(item, text="Keep the worker pinned until the lead saves the decision evidence.")
        items.append(item)
    return items


def waiting_lines(state: dict, *, full: bool = False) -> list[str]:
    """Keep each number as text in a bullet because Markdown renumbers a numbered list."""
    if not state["items"]:
        return ["Decisions for you: nothing."]
    items, typed, unchanged = [], [], []
    for item in report_items(state):
        if not full and lead_state.unchanged_item(state, item):
            unchanged.append(str(item["number"]))
        elif item.get("answer_in"):
            typed.append(item)
        else:
            items.append(item)
    lines = [f"Decisions for you ({len(state['items'])}):"]
    if unchanged:
        lines.append("Unchanged: " + ", ".join(unchanged) + ".")
    for item in items:
        lines += waiting_item_lines(f"- {item['number']}: ", item)
    if typed:
        lines += ["", TYPED_HEADER.format(count=len(typed))]
        for item in typed:
            lines += waiting_item_lines(f"- {item['number']}: ", item)
    return lines


def holds_status(message: str, expected: str) -> bool:
    """Require the literal status as the last visible line, outside code and HTML."""
    text = message.rstrip()
    if not text or text.splitlines()[-1] != expected:
        return False
    visible = HTML_COMMENT.sub("", "\n".join(mdparts.unfenced_lines(text)))
    if not visible or visible.splitlines()[-1] != expected:
        return False
    # Nested details can hide the link even after an inner element closes.
    stack = []
    for closing, name in HIDDEN_TAG.findall(visible.lower()):
        if not closing:
            stack.append(name)
        elif stack and stack[-1] == name:
            stack.pop()
    return not stack


def waiting_item_lines(bullet: str, item: dict) -> list[str]:
    """Return the bullet line of a waiting item and, for each recommendation, a Recommended line below it: the
    user can answer "go with recommended", and an approval relay cites the answer (#693). A worker item has
    one line for each decision that the worker's report recommends."""
    return [bullet + item_text(item, recommend=False)] + [f"  Recommended: {with_period(value)}"
                                                          for value in recommendations(item)]


def read_history(folder: str) -> list[dict]:
    """Return the events of events.jsonl, each with its time as `at`. A line that is no JSON object with a UTC
    time is left out, and a file that cannot be read gives none."""
    try:
        with open(os.path.join(folder, EVENTS_FILE), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, ValueError):
        return []
    events = []
    for line in lines:
        try:
            event = json.loads(line)
            event["at"] = parse_time(event["time"])
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        events.append(event)
    return events


def task_times(folder: str, state: dict, now: datetime.datetime) -> dict[str, tuple[int, int]]:
    """Return, for each started task, its minutes from its start to now, or to its verified or cancelled time,
    and the minutes in which at least one of its items waited on the user (#723).

    events.jsonl keeps the items that done removed. An item counts for its task, and an --answer-in item for
    the task whose worker held that thread then: from the task start or task worker that recorded the thread
    to the next one. Only the time of the task counts, and overlapping items count once. An item that still
    waits ends now; an item that waits no more and has no done line counts for nothing. A settle item does not
    count, as in waiting_items.
    """
    opened, ended, workers, finished = {}, {}, {}, {}
    for event in read_history(folder):
        command, name = event.get("command"), event.get("task")
        if command == "wait" and event.get("to") == "open" and not event.get("settles"):
            opened[event.get("item")] = (event["at"], name, event.get("answer_in"))
        elif command == "done" and event.get("to") == "done":
            ended[event.get("item")] = event["at"]
        elif command in ("task start", "task worker", "task start-failed"):
            # A failed start records no worker: the task has none until its next start.
            workers.setdefault(name, []).append((event["at"], event.get("worker")))
        elif command in ("task verified", "task cancel"):
            finished[name] = event["at"]
    # An item that waits has its time in the state too, also when events.jsonl lost its line.
    waiting = {item["number"] for item in state["items"]}
    for item in state["items"]:
        if not item.get("settles"):
            opened.setdefault(item["number"], (parse_time(item["opened"]), item["task"],
                                               item["link"] if item.get("answer_in") else None))
    times = {}
    for task in state["tasks"]:
        if not task.get("started"):
            continue
        start = parse_time(task["started"])
        end = (now if task["state"] in ACTIVE + (MERGED,)
               else finished.get(task["name"], parse_time(task["changed"])))
        changes = workers.get(task["name"]) or [(start, task["worker"])]
        held = [(since, until, worker) for (since, worker), (until, _) in zip(changes, changes[1:] + [(end, None)])]
        spans = []
        for number, (begin, name, link) in opened.items():
            stop = ended.get(number, now if number in waiting else None)
            if stop is None:
                continue
            if name == task["name"]:
                spans.append((begin, stop))
            elif link:
                spans += [(max(begin, since), min(stop, until)) for since, until, worker in held if worker == link]
        waited, reach = datetime.timedelta(), start
        for begin, stop in sorted(spans):
            begin, stop = max(begin, reach), min(stop, end)
            if stop > begin:
                waited, reach = waited + (stop - begin), stop
        times[task["name"]] = (minutes(end - start), minutes(waited))
    return times


def minutes(delta: datetime.timedelta) -> int:
    return int(max(delta.total_seconds(), 0) // 60)


def time_text(times: tuple[int, int]) -> str:
    return f"{times[0]} min, {times[1]} min of it waiting on the user"


def worktree_warning(worktree: str | None) -> str:
    """Report commits missing from the worker's checkout at the last fetch."""
    if not worktree:
        return ""
    try:
        head = gitx.run(worktree, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
        ref = head.stdout.strip()
        if head.returncode or not ref.startswith("refs/remotes/origin/"):
            return ""
        count = gitx.run(worktree, "rev-list", "--count", f"HEAD..{ref}", "--")
        if count.returncode or not (behind := int(count.stdout)):
            return ""
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""
    return (f"Worktree {worktree} is behind by {behind} commit{'s' if behind != 1 else ''}. "
            f"Tell the worker to run git rebase {shlex.quote(ref)} in that worktree.")


def task_line(task: dict, times: dict[str, tuple[int, int]], compact: bool = False, worker: bool = True) -> str:
    """Return the line of a task in a view. The `compact` line of start holds only the name, batch, state, times,
    issues, PRs, and branch (#842): each start printed the title and worker link of each running task, and a long
    lead session compacted often."""
    kind = "" if task["kind"] == "work" else f", {task['kind']}"
    of = f" of {task['of']}" if task["of"] else ""
    line = f"- {task['name']} (batch {task['batch']}{kind}{of}) {task['state']}"
    if task["name"] in times:
        line += f", {time_text(times[task['name']])}"
    line += "." if compact else f": {with_period(task['title'])}"
    if task["scientific"] and not compact:
        line += " Scientific."
    if task.get("talk") and not compact:
        line += " The user talks with its worker."
    if task["issues"]:
        line += " Issues: " + " ".join(f"#{issue}" for issue in task["issues"]) + "."
    if task["after"] and not compact:
        line += f" After: {', '.join(task['after'])}."
    if task["prs"]:
        line += " PRs: " + ", ".join(f"#{pr['number']} {'merged' if pr['merged'] else 'open'}"
                                     for pr in task["prs"]) + "."
    if task["branch"]:
        line += f" Branch: {task['branch']}."
    line += count_text(task)
    if compact or not worker:
        return line
    if task["worker"] and task["state"] != SETTLED:
        line += f" Worker: {worker_text(task)}{' (auto mode)' if task.get('runtime_mode') == AUTO_MODE else ''}"
    return line


def is_owner(state: dict) -> bool:
    """Return whether this thread owns the lead state; a state without an owner has none."""
    return current_thread() == (state.get("owner") or None)


def header_lines(state: dict, folder: str, time: str) -> list[str]:
    """Return the lines that each view prints before its tasks."""
    lines = [f"Lead state: {state['slug']}, {folder}", f"Owner: {state.get('owner') or 'none'}"]
    if not is_owner(state):
        lines.append(NOT_OWNER)
    return lines + [f"Now: {time}", f"Outcome: {state['outcome'] or '(none)'}",
                    f"Criteria: {state['criteria'] or '(none)'}"]


def file_link(folder: str, name: str, label: str) -> str:
    return f"[{label}]({quote(os.path.join(folder, name))})"


def status_line(state: dict, folder: str) -> str:
    # A task whose worker waits on the user runs no work, so it is not running (#1129). Distinct labels keep
    # these blocked tasks apart from the waiting items, so that no one reads the items as waiting jobs.
    waits = [worker_waits(state, task) for task in state["tasks"] if task["state"] in ACTIVE]
    new = sum(not lead_state.unchanged_item(state, item) for item in report_items(state))
    return (f"{waits.count(False)} running · {waits.count(True)} blocked on you · "
            f"{lead_state.plural(len(state['tasks']), 'task')} · "
            f"{lead_state.plural(len(state['items']), 'decision')} for you · {new} new · "
            f"{file_link(folder, 'dashboard.md', 'Dashboard')}")


def report_lines(state: dict, folder: str) -> list[str]:
    return ([] if is_owner(state) else [NOT_OWNER, ""]) + [status_line(state, folder)]


def dashboard_lines(state: dict, folder: str, job_limits, *, history: bool) -> list[str]:
    """Show all waiting items, including those already reported."""
    lines = [f"# {state['slug']} {'history' if history else 'dashboard'}", "",
             file_link(folder, "dashboard.md", "Dashboard") if history else file_link(folder, "history.md", "History")]
    for label in ("outcome", "criteria"):
        if state[label]:
            lines.extend(["", f"**{label.title()}** {state[label]}"])
    lines += ["", "## Decisions for you", ""] + waiting_lines(state, full=True)
    for item in state["items"]:
        for file in item.get("evidence", []):
            label = os.path.basename(file["path"])
            target = file_link(folder, file["saved"], label) if file.get("saved") else f"{label} (copy pending)"
            lines += ["", f"Item {item['number']} evidence from {file['task']}: {target}"]
    tasks = state["tasks"]
    shown = tasks if history else [task for task in tasks if task["state"] in ACTIVE]
    lines += ["", "## Tasks" if history else "## Running", ""]
    for task in shown:
        line = task_line(task, {})
        if task["state"] == SETTLED and task["worker"]:
            line += f" Worker: {worker_text(task)}"
        lines.append(line)
    if not shown:
        lines.append("None.")
    if not history:
        lines += ["", *jobs.section(folder, state)]
    lines += routine.dashboard(job_limits)
    decisions = state["decisions"][::-1]
    verified = sorted((task for task in tasks if accepted(task)),
                      key=lambda task: task.get("verified_order", 0), reverse=True)
    if not history:
        verified, decisions = verified[:10], decisions[:10]
    lines += ["", "## Done (verified)", ""]
    for task in verified:
        worker = f" {worker_text(task)}" if task["worker"] else ""
        result = task.get("result") or "Result not recorded."
        when = f", {task['verified_at']}" if task.get("verified_at") else ""
        lines.append(f"- {task['name']} (batch {task['batch']}{when}): {result}{worker}")
    if not verified:
        lines.append("None.")
    lines += ["", "## Decided", ""]
    lines += [f"- {decision['id']} {decision['text']}" for decision in decisions] or ["None."]
    rules = saved_rules(state) if history else []
    if rules:
        lines += ["", "## User rules", ""]
        lines += [f"- {rule['id']} ({rule.get('when', 'no timing')}) {rule['text']}" for rule in rules]
    return lines


def end_lines(state: dict, folder: str) -> list[str]:
    """Return the due lines, then the waiting list."""
    due = due_lines(state)
    lines = ["Due:", *(f"- {line}" for line in due)] if due else []
    # The empty line ends the list above, so that Markdown does not join the waiting list to it.
    return lines + [""] + waiting_lines(state)


def evidence_lines(items: list[dict]) -> list[str]:
    return [f"Item {item['number']} evidence from {file['task']}: {file['path']} ({file.get('saved', 'copy pending')})"
            for item in items for file in item.get("evidence", [])]


def decision_lines(decisions: list[dict]) -> list[str]:
    return [f"- {decision['id']} {decision['text']}" for decision in decisions] or ["- (none)"]


def rules_lines(state: dict) -> list[str]:
    return [f"- {rule['id']} ({timing_text(rule)}) {rule['text']}" for rule in saved_rules(state)]


def view_lines(state: dict, folder: str) -> list[str]:
    """Return the full lead view."""
    time = lead_state.utc_now()
    times = task_times(folder, state, parse_time(time))
    lines = header_lines(state, folder, time) + ["Tasks:"]
    shown = [task for task in state["tasks"] if task["state"] not in (CLOSED_OUT, SETTLED)]
    lines += [task_line(task, times) for task in shown] or ["- (none)"]
    closed = sum(task["state"] == CLOSED_OUT for task in state["tasks"])
    if closed:
        lines.append(f"Closed out, worker not settled: {closed} task{'s' if closed > 1 else ''}.")
    lines += evidence_lines(state["items"]) + ["Decisions:"] + decision_lines(state["decisions"])
    rules = rules_lines(state)
    return lines + (["Rules:", *rules] if rules else []) + end_lines(state, folder)


def lookup_lines(state: dict, folder: str, args) -> list[str]:
    """Return the part of the lead state that the options of show name, so that the lead needs no full view."""
    if args.tasks:
        return ["Tasks:"] + ([f"- {task['name']} {task['state']}" for task in state["tasks"]] or ["- (none)"])
    if args.open:
        open_tasks = [task for task in state["tasks"] if task["state"] not in DONE]
        done = len(state["tasks"]) - len(open_tasks)
        return (["Unfinished tasks:"] + ([task_line(task, {}, worker=False) for task in open_tasks] or ["- (none)"])
                + ([f"Finished tasks: {done}. show --tasks names each one."] if done else []))
    if args.task:
        times = task_times(folder, state, parse_time(lead_state.utc_now()))
        tasks = [find_task(state, name) for name in dict.fromkeys(args.task)]
        return [task_line(task, times) + (f" Worker: {worker_text(task)}" if task["state"] == SETTLED and task["worker"]
                                          else "") for task in tasks]
    if args.rules:
        return ["Rules (rule move <id> --when <step> changes a timing, only after the user agrees):",
                *(rules_lines(state) or ["- (none)"])]
    decisions, known = state["decisions"], {decision["id"]: decision for decision in state["decisions"]}
    missing = [name for name in args.decisions if name not in known]
    if missing:
        raise Refused(f"no decision {', '.join(missing)}")
    if args.decisions:
        return ["Decisions:"] + decision_lines([known[name] for name in dict.fromkeys(args.decisions)])
    heading = "Decisions:"
    if len(decisions) > DECISIONS_SHOWN:
        heading = (f"Decisions, the latest {DECISIONS_SHOWN} of {len(decisions)} (show --decisions "
                   f"{decisions[0]['id']} gives an older one):")
    return [heading] + decision_lines(decisions[-DECISIONS_SHOWN:])


def item_lines(state: dict, numbers: list[int]) -> list[str]:
    """Return the named waiting items in full, with their links and evidence files."""
    items = {item["number"]: item for item in report_items(state)}
    missing = [str(number) for number in numbers if number not in items]
    if missing:
        raise Refused(f"no waiting item {', '.join(missing)}")
    return [line for number in dict.fromkeys(numbers)
            for line in waiting_item_lines(f"- {number}: ", items[number]) + evidence_lines([items[number]])]


def compact_lines(state: dict, folder: str) -> list[str]:
    """Return the compact view that `start` prints (#555): a compact line for each running and pr-open task, and
    one line that counts the other tasks by state and the decisions, so that it does not grow with them. The due
    lines end with what GitHub shows."""
    time = lead_state.utc_now()
    times = task_times(folder, state, parse_time(time))
    lines = header_lines(state, folder, time) + ["Running and pr-open tasks (show --task NAME gives the worker link):"]
    active = [task for task in state["tasks"] if task["state"] in ACTIVE]
    lines += [task_line(task, times, compact=True) for task in active] or ["- (none)"]
    others = [task["state"] for task in state["tasks"] if task["state"] not in ACTIVE]
    counts = ", ".join(f"{others.count(name)} {name}" for name in OTHER_STATES if name in others)
    rules = len(saved_rules(state))
    lines.append(f"Other tasks: {counts or 'none'}. Decisions: {len(state['decisions'])}."
                 + (f" Rules: {rules}." if rules else "") + " Look up details with show --open, show --task NAME, show "
                 f"--decisions, {'show --rules, ' if rules else ''}or waiting NUMBER.")
    due, failed = github_lines(state)
    due = due_lines(state, compact=True) + due
    return lines + failed + (["Due:", *(f"- {line}" for line in due)] if due else []) + ["", status_line(state, folder)]


def ended_worktrees(state: dict, top: str) -> list[str]:
    """Return each worktree path, as Git lists it, that a task of the lead state records while each task that
    records it is settled. The paths of earlier batches count too. A recorded path matches a worktree by
    its real path, as cleanup_plan.py --ended matches it. Raise OSError when Git cannot list the worktrees."""
    listed = {os.path.realpath(path): path for path in worktree_tops(top)}
    all_settled: dict[str, bool] = {}
    for task in state["tasks"]:
        for path in task.get("worktrees") or []:
            real = os.path.realpath(path)
            all_settled[real] = all_settled.get(real, True) and task["state"] == SETTLED
    return [listed[real] for real, ended in all_settled.items() if ended and real in listed]


def log_cleanup_worktrees(state: dict, top: str, ended: list[str], batches: list[int]) -> list[str]:
    """Return the linked worktrees of `ended` whose hook logs and planning folders need no question. The logs of the
    main checkout belong to no task. A path stays out while a task that records it is cancelled, has evidence
    without a saved copy, or is in a batch whose retrospective can still be due: an open batch, or one of several
    batches that need a close-out."""
    waiting = batches if len(batches) > 1 else []
    kept = {os.path.realpath(path) for task in state["tasks"]
            if task.get("cancelled") or task["batch"] in waiting or not batch_done(state, task["batch"])
            or evidence_refusal(state, task["worker"]) for path in task.get("worktrees") or []}
    # Git lists the main checkout first.
    kept.add(os.path.realpath(worktree_tops(top)[0]))
    return [path for path in ended if os.path.realpath(path) not in kept]


def cleanup_lines(state: dict, folder: str, batches: list[int]) -> list[str]:
    """Return the cleanup line of the close-out brief for the batches that need a close-out, or the line
    that names the settles that come first."""
    due = [name for batch in batches for name in settles_due(state, batch)]
    if due:
        return [SETTLE_FIRST.format(", ".join(due))]
    try:
        ended = ended_worktrees(state, folder)
        finished = log_cleanup_worktrees(state, folder, ended, batches)
    except OSError as error:
        # An empty list only keeps more worktrees.
        return [f"Git cannot list the worktrees ({error}), so the cleanup line names no ended worktree.",
                CLEANUP_CHECK + CLEANUP_PLAIN]
    return [CLEANUP_CHECK + (CLEANUP_FINISHED.format(shlex.join(finished)) if finished else "")
            + (CLEANUP_ENDED.format(shlex.join(ended)) if ended else CLEANUP_PLAIN)]


def closeout_prs(state: dict, folder: str, batch: int) -> list[dict]:
    """Use event order for merges in the same second, with PR number as the fallback for missing history."""
    prs = merged_prs(state, batch)
    if len({pr["merged"] for pr in prs}) < len(prs):
        order = {event["pr"]: index for index, event in enumerate(read_history(folder))
                 if event.get("command") == "task merged" and type(event.get("pr")) is int}
        prs.sort(key=lambda pr: (pr["merged"], order.get(pr["number"], -1)))
    return prs


def closeout_lines(state: dict, folder: str) -> list[str]:
    lines, batches = [], []
    for batch in sorted({task["batch"] for task in state["tasks"]}):
        closeout = closeout_task(state, batch)
        merged = closeout_prs(state, folder, batch)
        if not merged or not batch_done(state, batch) or batch_closed(state, batch):
            continue
        batches.append(batch)
        workers = list(dict.fromkeys(task["worker"] for task in batch_tasks(state, batch)
                                     if task["worker"] and task is not closeout))
        # An older state has no worktree paths.
        paths = dict.fromkeys(path for task in batch_tasks(state, batch) if task is not closeout
                              for path in task.get("worktrees") or [])
        prs = ", ".join(f"#{pr['number']}" for pr in merged)
        lines += [f"Batch {batch}:", f"Workers: {' '.join(workers) or '(none)'}",
                  f"Worktrees: {' '.join(shlex.quote(path) for path in paths) or '(none recorded)'}",
                  f"Merged PRs in merge order: {prs}",
                  f"Post on PR #{merged[-1]['number']} with the first line '{retro_heading(batch)}'."]
    if not lines:
        return ["No batch needs a close-out."]
    return lines + [f"History: {os.path.join(folder, EVENTS_FILE)}"] + cleanup_lines(state, folder, batches)
