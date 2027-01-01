"""The command task retry of t3_project_lead.py: bounded retries of a worker whose run failed on a provider error,
then a replacement of the worker.

A dead turn cannot retry itself, so the lead is the live supervisor. The delay uses no model: the lead sets one wake.
ADR 0023 gives the layers and the limits.
"""
from __future__ import annotations

import datetime
import json
import re

from dev_skills_lib.lead.state import ACTIVE, Refused, parse_time
from dev_skills_lib.lead.tasks import (
    T3_LINK, TEXT_LIMIT, find_task, require, same_thread, thread_key, worker_flag, worker_waits)

DELAYS = (1, 2, 4, 8, 16)  # Minutes before each retry in a row.
RESET_AFTER = datetime.timedelta(minutes=30)  # A failed run of this length starts the count again.
REPLACE_LIMIT = 2
ERROR_LIMIT = 120
WAITS, RESUMED, REPLACE, USER = "waits", "resumed", "replace", "user"

# These get no retry in any wording around them. A miss here is safe: an unknown word below also stops the retry.
REFUSED = tuple((name, re.compile(pattern, re.IGNORECASE)) for name, pattern in (
    ("flag", r"flagged|cyber|polic(?:y|ies)|safeguard|safety|content.?filter"),
    ("usage limit", r"(?:hit|reached|exceeded) your\b.{0,40}\blimit|usage.?limit|quota|resource.?exhausted"
                    r"|credit balance|billing|(?:hour|session|daily|weekly|monthly) limit"),
))
# The whole error must consist of these forms and of NEUTRAL words, so a new or reworded error is never retried.
KNOWN = tuple((name, re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)) for name, pattern in (
    ("permanent", r"(?:401 )?unauthorized|authentication_error|invalid (?:x-)?api[ -]key|invalid_request_error"
                  r"|invalid request|400 bad request|not logged in|please run /login|unknown model|prompt is too long"
                  r"|(?:the )?model [`'\"]?[\w.:-]+[`'\"]? (?:does not exist|is not supported|not found)"),
    ("transient", r"(?:selected )?model is (?:at capacity|overloaded)|overloaded(?:_error)?"
                  r"|(?:our )?servers are currently overloaded|internal server error"
                  r"|50[0234] (?:bad gateway|service unavailable|gateway time-?out)|bad gateway|service unavailable"
                  r"|gateway time-?out|(?:429 )?too many requests"
                  r"|rate limit reached\W+(?:please )?try again in \d+(?:\.\d+)? ?(?:ms|s|seconds?)"
                  r"|(?:request )?timed out|connection (?:error|lost|closed|refused|reset(?: by peer)?)|econnreset"
                  r"|stream (?:disconnected before completion|closed before response\.completed)"),
))
NEUTRAL = re.compile(
    r"https?://\S+|\brequest[_ ]id\b\W{1,4}[\w-]+|\bapi_error\b|\bexceeded retry limit\b"
    r"|\bplease try a different model\b"
    r"|\b(?:please )?try again(?: later)?\b"
    r"|\b(?:api|errors?|repeated|type|message|unexpected|last|status|http|code|url|5\d\d)\b",
    re.IGNORECASE)
MESSAGE = ("Your last turn stopped on a provider error, not on your work. Continue the task; its brief still holds. "
           "Submit no job again. If a job is open, do what \"After a stop\" in job_watch.py --help says. If you "
           "already sent your final report, do not repeat it: answer only that the task is done.")
NEW_WORKER = ("You replace a worker that stopped on a provider error. Continue from its state. You are now the job "
              "owner of its compute jobs. Submit no job again. State files of its job watch: {files}. When one is "
              "missing, find its last job_watch.py command with t3_thread_read, view activity, of {worker}. Before "
              "other work, run job_watch.py with each --state file and --show. It prints the job IDs, the output files "
              "and your command. Handle each reported event that the old worker did not handle, and run that command. "
              "When the old watch process still runs, stop only that process first. Look for each job on its "
              "scheduler. When it is unclear whether a job was submitted, find out first. In the old worktree "
              "{worktree}, change only the state files, and copy work that is not committed.")
RECORD = ("task retry {name} --run <runId> --started <startedAt> --ended <completedAt> --error '<message>', with the "
          "values of t3_thread_read")


def error_class(error: str) -> str | None:
    """Return the class of an error, or None for one with a word that no known form has."""
    text = " ".join(error.split())
    for name, pattern in REFUSED:
        if pattern.search(text):
            return name
    found = []
    for name, pattern in KNOWN:
        text, count = pattern.subn(" ", text)
        if count:
            found.append(name)
    return found[0] if found and not re.search(r"\w", NEUTRAL.sub(" ", text)) else None


def run_time(value: str, what: str) -> datetime.datetime:
    """Read a time of t3_thread_read, which has milliseconds."""
    try:
        time = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        time = None
    if time is None or time.utcoffset() != datetime.timedelta():
        raise Refused(f"the {what} time {value!r} is no UTC time as t3_thread_read gives it")
    return time


def check_run(task: dict, run: str) -> None:
    """Refuse a run of another thread, such as a late failure of a replaced worker."""
    match = re.fullmatch(r"run:thread:(.+):ordinal:\d+", run)
    if not match or thread_key(match[1], links=False) != thread_key(task["worker"]):
        raise Refused(f"{run} is no run of the current worker {task['worker']}: do nothing for it")


def environment(worker: str) -> str:
    return worker.split("/")[3] if T3_LINK.fullmatch(worker) else ""


def record_run(state: dict, task: dict, args, time: str) -> dict:
    """Count a failed run, and return the new retry record of the task."""
    check_run(task, args.run)
    started, ended = run_time(args.started, "start"), run_time(args.ended, "end")
    if ended < started:
        raise Refused("the run ended before it started")
    old = task.get("retry")
    if old and ended <= run_time(old["ended"], "end"):
        raise Refused(f"{args.run} ended before the recorded run {old['run']}: do nothing for it")
    kind = error_class(args.error)
    if kind in ("flag", "usage limit"):
        raise Refused(f"the error is a {kind}, which gets no retry: run t3_project_lead.py flag")
    if kind is None:
        raise Refused("the error is not known as transient or permanent, so it gets no retry. When it means a flag or "
                      f"a usage limit, run t3_project_lead.py flag. Otherwise run wait --task {task['name']}")
    count = 1 if old is None or ended - started >= RESET_AFTER else old["count"] + 1
    record = {"run": args.run, "ended": args.ended, "count": min(count, len(DELAYS)),
              "error": " ".join(args.error.split())[:ERROR_LIMIT]}
    if kind == "transient" and count <= len(DELAYS):
        due = parse_time(time) + datetime.timedelta(minutes=DELAYS[count - 1])
        record.update(action=WAITS, due=due.strftime("%Y-%m-%dT%H:%M:%SZ"))
        task["retries"] = task.get("retries", 0) + 1
        return record
    record["reason"] = "the error is permanent" if kind == "permanent" else f"{len(DELAYS)} retries in a row failed"
    if len(task.get("replaced", [])) < REPLACE_LIMIT:
        record["action"] = REPLACE
    else:
        from dev_skills_lib.lead.items import add_item  # items.py imports view.py, which imports this module.

        item = add_item(state, time, task=task, body=f"Its worker failed again after {REPLACE_LIMIT} replacements. "
                        f"Compute jobs can be open. Last error: {record['error']}"[:TEXT_LIMIT])
        record.update(action=USER, item=item["number"])
    return record


def request_id(state: dict, task: dict) -> str:
    """Name one retry, so that T3 Code makes one wake and sends one message for it."""
    return f"retry-{state['slug']}-{task['name']}-{re.sub('[-:]', '', task['retry']['due'])}"


def place(record: dict) -> str:
    """Name a retry by its place in the row; the count is 0 after the user fixed the error."""
    if not record["count"]:
        return "the resume after the user's fix"
    return f"provider retry {record['count']} of {len(DELAYS)}"


def replace_text(task: dict) -> str:
    name, record, worker = task["name"], task["retry"], task["worker"]
    brief = NEW_WORKER.format(files="<files>", worker=worker, worktree=(task.get("worktrees") or ["(unknown)"])[-1])
    return "\n".join([
        f"{name}: replacement {len(task.get('replaced', [])) + 1} of {REPLACE_LIMIT}: {record['reason']}. Tell the "
        "user nothing. Another worker on this machine takes over:",
        f"1. Read {worker} with t3_thread_read, view activity. When a run is active, stop it with task_cancel. Note "
        "the --state file of each job_watch.py command. Send it nothing more, and do not settle it.",
        f"2. Run tiers choose --move {name} <providerInstanceId> <model>, with those of the failed run. Without a "
        "tiers file, take another provider instance of orchestrator_capabilities. A target on another machine cannot "
        "use the state files of the job watch. When no target is left on this machine, or only the user can fix the "
        f"error, run wait --task {name}. After the user fixed it for the same worker, run task retry {name} --fixed.",
        "3. Start the worker with delegate_task, isolation \"worktree\", and no role. Give it the same brief, the "
        f"branch, PR and issue, and, with the noted files or \"none found\" for <files>: \"{brief}\"",
        f"4. Run task worker {name} <new link> --worktree <path>."])


def action_text(state: dict, task: dict, time: str) -> str:
    """Return what the lead does now. The text for a repeated call is the same."""
    name, record = task["name"], task["retry"]
    if record["action"] == REPLACE:
        return replace_text(task)
    if record["action"] == USER:
        return (f"{name}: no retry and no replacement is left after {REPLACE_LIMIT} replacements, so it waits on the "
                f"user. Find the last job_watch.py command in {task['worker']} with t3_thread_read, view activity. In "
                "your report, name its open jobs and the last error. After the user fixed the error for this worker, "
                f"run task retry {name} --fixed.")
    if parse_time(time) < parse_time(record["due"]):
        return f"{name}: {place(record)} is not due before {record['due']}. Send its worker nothing."
    return (f"{name}: {place(record)} is due. Read its worker {task['worker']} with t3_thread_read and runLimit 1. "
            f"When a run is active, or the latest run is not {record['run']}, send nothing, and record a newer failed "
            f"run with {RECORD.format(name=name)}. Otherwise send this with "
            f"t3_thread_send, mode auto, clientRequestId \"{request_id(state, task)}\":\n{MESSAGE}\n"
            "Tell the user nothing.")


def wake_text(state: dict, task: dict) -> str:
    name, record = task["name"], task["retry"]
    wake = {"title": f"Retry {name}", "bindToCurrentThread": True, "sendMode": "queue",
            "prompt": f"Wake for a retry: run t3_project_lead.py task retry {name}, and do what it prints.",
            "schedule": {"type": "once", "runAt": record["due"]}, "clientRequestId": request_id(state, task)}
    return (f"{name}: {place(record)} in {DELAYS[record['count'] - 1]} min. Send its worker nothing now. Call "
            f"schedule_task once with:\n{json.dumps(wake)}\nThen go on, or end your turn. Do not sleep or poll. Tell "
            f"the user nothing. When schedule_task fails, run wait --task {name}.")


def change_task_retry(state, args, time):
    """Record a failed run and give the next action, or without a run, give the action that is due."""
    task = find_task(state, args.name)
    require(task, ACTIVE, "task retry")
    given = [args.run, args.started, args.ended, args.error]
    if any(given) and not all(given):
        raise Refused(f"give --run, --started, --ended and --error together: {RECORD.format(name=args.name)}")
    flagged = worker_flag(state, task["worker"]) is not None
    if args.run and flagged:
        raise Refused(f"the worker of {args.name} is flagged: start the next worker as the flag route says")
    record = task.get("retry")
    if args.fixed:
        if args.run or record is None or record["action"] not in (REPLACE, USER):
            raise Refused(f"{args.name} has no error that the user fixed")
        record.update(action=RESUMED, count=0, due=time)
    if args.run and (record is None or record["run"] != args.run):
        record = task["retry"] = record_run(state, task, args, time)
        event = {"task": args.name, **record}
        if record["action"] == WAITS:
            return wake_text(state, task), event
        return action_text(state, task, time), event
    if record is None or flagged:
        return (f"{args.name}: no retry is open for its current worker. For a wake, send nothing: it is old. For a run "
                f"that failed, run {RECORD.format(name=args.name)}.",
                {"task": args.name, "action": "none"})
    if record["action"] == WAITS and parse_time(time) >= parse_time(record["due"]):
        record["action"] = RESUMED
    if args.run and record["action"] == WAITS:
        return wake_text(state, task), {"task": args.name, "run": args.run, "action": WAITS}
    return action_text(state, task, time), {"task": args.name, "run": record["run"], "action": record["action"]}


def replace_worker(state: dict, task: dict, new: str) -> bool:
    """End the retry of the worker of `task`, and return whether `new` replaces it after a provider error."""
    record, old = task.get("retry"), task["worker"]
    replaced = record is not None and record["action"] in (REPLACE, USER) and worker_flag(state, old) is None
    if replaced and same_thread(old, new):
        raise Refused(f"{old} failed: give {task['name']} to another thread, or run task retry {task['name']} --fixed "
                      "after the user fixed the error")
    if replaced and environment(old) != environment(new):
        raise Refused(f"{new} is on another machine, which cannot use the state files of the job watch: start the "
                      f"worker on this machine, or run wait --task {task['name']}")
    task.pop("retry", None)
    if replaced:
        task.setdefault("replaced", []).append(old)
    return replaced


def replaced_text(task: dict) -> str:
    """Name the workers that stay pinned after a provider error, for the end of the task."""
    links = task.get("replaced", [])
    if not links:
        return ""
    return f" Also unpin and settle its replaced worker{'s' if len(links) > 1 else ''}: {', '.join(links)}."


def count_text(task: dict) -> str:
    text = f" Provider retries: {task['retries']}." if task.get("retries") else ""
    if task.get("replaced"):
        text += f" Replaced workers, pinned until the task ends: {', '.join(task['replaced'])}."
    return text


def retry_lines(state: dict, time: str) -> list[tuple[str, str]]:
    """Return the task and a due line for each open retry, so that any later wake replaces a lost one."""
    lines = []
    for task in state["tasks"]:
        record = task.get("retry")
        if not record or task["state"] not in ACTIVE or worker_flag(state, task["worker"]) is not None:
            continue
        name = task["name"]
        if record["action"] == REPLACE:
            if not worker_waits(state, task):
                lines.append((name, f"{name} needs another worker: run task retry {name}."))
        elif record["action"] == WAITS and parse_time(time) >= parse_time(record["due"]):
            lines.append((name, f"{place(record).capitalize()} of {name} is due: run task retry {name}."))
        elif record["action"] == WAITS:
            lines.append((name, f"{name} waits until {record['due']} for {place(record)}: send its worker nothing "
                                "before."))
    return lines
