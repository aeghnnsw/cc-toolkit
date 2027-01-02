"""The open compute jobs of a lead's workers: the records that job watches save in the lead folder, and the Jobs
section that the step script and each job watch render from them.

view.py and dev_skills_lib/watch.py import this module.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import time
from pathlib import Path

import planning_folder
from dev_skills_lib import jsonstate
from dev_skills_lib.lead import state as lead_state
from dev_skills_lib.lead.tasks import same_thread, worker_text
from dev_skills_lib.watch import CHECK_EVERY

RECORDS = "jobs"
HEADING = "## Jobs"
# Two checks of a job watch. Older rows can be out of date.
FRESH = 2 * CHECK_EVERY
LOCK_TRIES = 5
TABLE = ["| Job | System | State | Time so far | Estimated finish | Time limit | Task |",
         "| --- | --- | --- | --- | --- | --- | --- |"]


def owner_task(state: dict, owner: str) -> dict | None:
    """Return the running or pr-open task whose worker is this job owner."""
    return next((task for task in reversed(state["tasks"]) if task["state"] in lead_state.ACTIVE and task["worker"]
                 and same_thread(task["worker"], owner)), None)


def find_folder(owner: str) -> str | None:
    """Return the folder of the lead that has the job owner as a worker, from any worktree of the repository."""
    top = lead_state.working_tree_top()
    for tree in [top] if lead_state.outside_work_trees(top) else lead_state.worktree_tops(top):
        folders = []
        with contextlib.suppress(planning_folder.Failed):
            folders = lead_state.lead_folders(tree)
        for folder in folders:
            # A lead state that cannot be read must not hide the lead of this worker.
            with contextlib.suppress(OSError, ValueError, KeyError, TypeError, lead_state.Refused):
                if owner_task(lead_state.load(folder), owner):
                    return folder
    return None


def publish(watch_state: str, owner: str, rows: list[dict], last: bool, sleep=time.sleep) -> None:
    """Save the open jobs of one watch for its lead, and refresh the section. The name of the record comes from the
    watch state, so a new job owner replaces the record of the old one."""
    folder = find_folder(owner)
    if folder is None:
        return
    name = hashlib.sha256(os.path.realpath(watch_state).encode()).hexdigest()[:16]
    record = Path(folder, RECORDS, f"{name}.json")
    if rows:
        record.parent.mkdir(exist_ok=True)
        jsonstate.write_json(str(record), {"owner": owner, "rows": rows})
    else:
        record.unlink(missing_ok=True)
    # The next check tries a busy lock again. After the last check of a watch, no next one may come.
    for _ in range(LOCK_TRIES if last else 1):
        try:
            with jsonstate.locked(folder, lead_state.LOCK_FILE, wait=False):
                return refresh(folder)
        except BlockingIOError:
            if last:
                sleep(1)


def refresh(folder: str) -> None:
    """Replace only the Jobs section. Another plugin version can have written the other sections."""
    path = Path(folder, "dashboard.md")
    if path.is_symlink():
        return
    old = path.read_text(encoding="utf-8")
    lines = old.split("\n")
    if "## Running" not in lines or HEADING not in lines[lines.index("## Running"):]:
        return  # The step script repairs the dashboard.
    start = lines.index(HEADING, lines.index("## Running"))
    end = next((number for number in range(start + 1, len(lines)) if lines[number].startswith("## ")), len(lines))
    new = "\n".join([*lines[:start], *section(folder, lead_state.load(folder)), "", *lines[end:]])
    if new != old:
        jsonstate.write_text(str(path), new)


def section(folder: str, state: dict) -> list[str]:
    """Return the section without an empty line around it. No record can stop the lead or hide another record."""
    rows, names, damaged = [], [], 0
    try:
        names = sorted(name for name in os.listdir(os.path.join(folder, RECORDS)) if name.endswith(".json"))
    except FileNotFoundError:
        pass
    except OSError:
        damaged = 1
    for name in names:
        try:
            record = json.loads(Path(folder, RECORDS, name).read_text(encoding="utf-8"))
            task = owner_task(state, record["owner"])
            found = [(row, task) for row in record["rows"]] if task else []
            for row, _ in found:
                # Each use below of a damaged row fails here first.
                (table_row(row, task, row["checked"]) + clock(row["checked"] + FRESH)).encode()
            rows += found
        except Exception:  # A damaged file can fail in any way, and the lead must go on.
            damaged += 1
    lines = [HEADING, ""]
    if rows:
        newest = max(row["checked"] for row, _ in rows)
        states = [row["state"] for row, _ in rows]
        count = ", ".join(f"{states.count(name)} {name}" for name in ("running", "pending", "unknown")
                          if name != "unknown" or name in states)
        lines += [f"**{count}.** Last check {clock(newest)}. If it is now after {clock(newest + FRESH)}, "
                  "these rows may be old.", "", *TABLE, *(table_row(row, task, newest) for row, task in rows)]
    elif not damaged:
        lines.append("No jobs reported.")
    if damaged:
        lines += ["", f"{lead_state.plural(damaged, 'job record')} cannot be read."]
    return lines


def table_row(row: dict, task: dict, newest: int) -> str:
    state, since, limit, estimate, counts = (row[key] for key in ("state", "since", "limit", "estimate", "counts"))
    checked = row["checked"]
    label = f"{row['name']} ({row['job']})" if row["name"] else row["job"]
    spent = finish = stop = "Unknown"
    status = state.capitalize()
    if counts and state != "unknown":
        status = f"Array: {counts[0]} running, {counts[1]} pending"
    if state == "pending" and row["reason"]:
        status += f": {row['reason']}"
    if checked + FRESH < newest:
        status += f" (checked {clock(checked)})"
    if state != "unknown" and since is not None:
        spent = duration(checked - since)
    if state == "pending":
        stop = "Not started"
        finish = f"About {duration(estimate * 60)} after it starts" if estimate else finish
    elif state == "running" and since is not None:
        # The limit of an array holds for each element, so it gives no end for the array.
        if limit:
            stop = f"{duration(limit)} each" if counts else clock(since + limit, checked)
        if estimate:
            end = since + estimate * 60
            finish = clock(end, checked)
            if end <= checked:
                finish = f"Later than estimated (was {finish})"
    cells = [*map(cell, (label, system_name(row["system"]), status)), spent, finish, stop, worker_text(task)]
    return f"| {' | '.join(cells)} |"


def cell(text: str) -> str:
    """Return text of a site or a user as plain text in one table cell."""
    text = " ".join(text.split())
    return re.sub(r"([\\`*_\[\]<>|~&])", r"\\\1", text if len(text) <= 100 else text[:99] + "…")


def system_name(name: str) -> str:
    return name.upper() if name.startswith("exx") else name.capitalize() if name.isalpha() else name


def clock(stamp: int, day: int | None = None) -> str:
    """Return a local time, with its date unless it is on the day of `day`."""
    local = time.localtime(stamp)
    text = time.strftime("%H:%M", local)
    if day is not None and time.localtime(day)[:3] == local[:3]:
        return text
    return f"{time.strftime('%b', local)} {local.tm_mday} {text}"


def duration(seconds: int) -> str:
    minutes = max(int(seconds), 0) // 60
    days, hours, minutes = minutes // 1440, minutes // 60 % 24, minutes % 60
    parts = [(days, "d"), (hours, "h"), (0 if days else minutes, "min")]
    return " ".join(f"{value} {unit}" for value, unit in parts if value) or "0 min"
