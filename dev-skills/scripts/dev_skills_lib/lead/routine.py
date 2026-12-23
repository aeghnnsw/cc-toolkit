"""Project routine allowances and the shared ledger of grants and use."""
from __future__ import annotations

import contextlib
import json
import math
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple

from dev_skills_lib import jsonstate
from dev_skills_lib.lead.state import ACTIVE, PLANNED, Refused, parse_time
from dev_skills_lib.lead.tasks import EXACT_LINK, find_task, require, same_thread, thread_link
from dev_skills_lib.lead.tiers import project_key, project_tiers_file, tiers_folder

KINDS = ("research", "validation", "confirmation")
METERS = ("wallMinutes", "cpuCores", "gpus", "storageGB", "paidUSD")
USAGE = ("cpu-core-hours", "gpu-hours", "storage-gb", "paid-usd")
FIELDS = {"kinds", "targets", "perLaunch", "retries", "concurrent"}
OFFER = (
    "Offer rule, for a worker's question about a launch that its open grant does not cover:\n"
    "- The allowance covers the launch, and no grant of the task had these inputs: do not ask. Close the task's "
    "finished grant with routine use, run routine grant with a new key, and send a running worker the grant lines.\n"
    "- No allowance covers the launch: read the user's own messages. Send them as an approval relay, and do not ask, "
    "only when they name this launch, its target and the number of runs, nothing in the launch has changed since, and "
    "runs are left. Name the runs left in the action line, and record them with decision add. A request for an "
    "outcome names no launch.\n"
    "- In each other or unclear case, the question waits on the user with wait --task. When no allowance covers the "
    "launch, show an offer in each final message until the user answers, directly below 'Item <N>: routine "
    "allowance'. Give two choices: this launch only, or an allowance for this launch and later ones. Show each routine "
    "set value, with retries, and storageGB for copied files. Say that the amounts apply to every target. Make no "
    "second offer while one waits. When the user declines, record the values with decision add and do not offer them "
    "again.\n"
    "After a yes to the allowance, run routine set with the accepted values, then routine grant, and send a running "
    "worker the grant lines. When the yes has a condition, ask about the condition first.")
NO_OFFER = "Make no allowance offer until the user fixes it: a question about an uncovered launch waits on the user."


def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate key {name!r}")
        result[name] = value
    return result


def checked_float(value):
    # Rounding a request down to the allowance would approve an overrun.
    number = float(value)
    if not math.isfinite(number) or Decimal(str(number)) != Decimal(value):
        raise ValueError(f"cannot represent {value} exactly")
    return number


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_float=checked_float)


def check_fields(data, required, optional=()):
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    missing = set(required) - data.keys()
    unknown = data.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f"missing {sorted(missing)} or unknown {sorted(unknown)} keys")


def check_text(value, name):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{name} must be nonempty text on one line")


def count(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer of at least {minimum}")
    return value


def check_amounts(data):
    for name, value in data.items():
        if type(value) not in (int, float) or value < 0 or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite nonnegative amount")


def amounts(data):
    check_fields(data, (), METERS)
    check_amounts(data)
    return {name: data.get(name, 0) for name in METERS}


def check_allowance(data, key):
    check_fields(data, FIELDS | {"project", "set"})
    if data["project"] != key:
        raise ValueError(f"expected project {key}")
    stamp = data["set"]
    check_fields(stamp, ("by", "at", "quote"))
    check_text(stamp["by"], "lead")
    if not EXACT_LINK.fullmatch(stamp["by"]):
        raise ValueError("invalid lead link")
    check_text(stamp["at"], "time")
    parse_time(stamp["at"])
    if not isinstance(stamp["quote"], str) or not stamp["quote"].strip():
        raise ValueError("quote the user's words")
    kinds = data["kinds"]
    if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
        raise ValueError(f"kinds must be a list drawn from {KINDS}")
    if not isinstance(data["targets"], dict):
        raise ValueError("targets must be an object")
    for target, details in data["targets"].items():
        check_text(target, "target name")
        check_fields(details, (), ("how",))
        if "how" in details:
            check_text(details["how"], "how")
    count(data["retries"], "retries")
    count(data["concurrent"], "concurrent")
    data["perLaunch"] = amounts(data["perLaunch"])
    return data


def project(top=None):
    key = project_key(top)
    return key, Path(project_tiers_file(key)).with_name("routine.json")


def no_allowance(path):
    return f"No routine allowance at {path}: each worker asks before a paid or live launch, as its brief says."


def read_allowance(key, path):
    try:
        return check_allowance(decode(path.read_text(encoding="utf-8")), key)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"{path}: {error}") from None


def ledger_path(path):
    return path.with_name("routine-ledger.jsonl")


def missing(path):
    # Path.exists() also returns False for a path that this user may not read.
    try:
        path.stat()
        return False
    except FileNotFoundError:
        return True


def check_grant(entry, key):
    check_fields(entry, ("id", "project", "task", "time", "key", "target", "kind", "scope",
                         "how", "launches", "perLaunch"))
    for field in ("id", "task", "time", "key", "target", "scope"):
        check_text(entry[field], field)
    parse_time(entry["time"])
    if entry["project"] != key or entry["kind"] not in KINDS:
        raise ValueError("invalid project or kind")
    if entry["how"] is not None:
        check_text(entry["how"], "how")
    count(entry["launches"], "launches", 1)
    check_fields(entry["perLaunch"], METERS)
    check_amounts(entry["perLaunch"])


def check_use(entry):
    check_fields(entry, ("id", "task", "time", "worker", "launches", "usage", "outcome"))
    for field in ("id", "task", "time", "outcome"):
        check_text(entry[field], field)
    parse_time(entry["time"])
    if entry["worker"] is not None:
        check_text(entry["worker"], "worker")
        if not EXACT_LINK.fullmatch(entry["worker"]):
            raise ValueError("invalid worker link")
    count(entry["launches"], "launches")
    if entry["usage"] != "full":
        check_fields(entry["usage"], USAGE)
        check_amounts(entry["usage"])


class Ledger:
    """A checked project ledger, held under the project lock during changes."""

    def __init__(self, key, path):
        self.path = path
        self.grants, self.uses = {}, {}
        self.changed = False
        try:
            self.original = path.read_text(encoding="utf-8")
            header, _, self.entries = self.original.partition("\n")
            # A line count distinguishes a new ledger from one that lost complete records.
            meta = decode(header)
            check_fields(meta, ("project", "entries"))
            if (meta["project"] != key or not self.original.endswith("\n")
                    or count(meta["entries"], "entries") != self.entries.count("\n")):
                raise ValueError("incomplete ledger or wrong project")
            for line in self.entries.splitlines():
                entry = decode(line)
                if isinstance(entry, dict) and "usage" in entry:
                    check_use(entry)
                    grant = self.grants.get(entry["id"])
                    if not grant or entry["id"] in self.uses or grant["task"] != entry["task"]:
                        raise ValueError("use without matching open grant")
                    if entry["usage"] == "full" and entry["launches"] != grant["launches"]:
                        raise ValueError("incomplete full charge")
                    self.uses[entry["id"]] = entry
                else:
                    check_grant(entry, key)
                    if entry["id"] in self.grants:
                        raise ValueError("duplicate grant")
                    self.grants[entry["id"]] = entry
            self.key = key
        except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
            raise Refused(f"{path}: {error}") from None

    def append(self, entries):
        lines = self.entries + "".join(json.dumps(entry) + "\n" for entry in entries)
        header = json.dumps({"project": self.key, "entries": lines.count("\n")})
        jsonstate.write_text(str(self.path), header + "\n" + lines)
        self.changed = True


def grant_line(grant):
    how = f" ({grant['how']})" if grant["how"] else ""
    return (f"Routine grant {grant['id']} for {grant['task']}: {grant['kind']} on {grant['target']}{how}, "
            f"key {grant['key']}, {grant['launches']} launches, "
            f"per launch {json.dumps(grant['perLaunch'])}.")


def grant_instructions(grant):
    return "\n".join([
        grant_line(grant),
        "Proceed without asking only for reversible work in scope. Write only in your worktree, the temporary "
        "folder or this target's own output. Missing amounts are zero.",
        "You may also copy this launch's own scripts, settings and synthetic test data into a new private folder of "
        "your task on the target. Overwrite nothing, and count the files as storage. This copy is no live write. "
        "Copy no other data to the target, such as study data, without the user's yes.",
        "Paid means money, such as a cloud or API bill. Paid work needs positive paidUSD. Hours of a cluster "
        "allocation without a bill are not paid: the amounts for each launch limit them.",
        "No grant covers live writes, publishing, shared data changes, settings, installs, merges or deletions.",
        "Before each launch, check capacity read-only. Never duplicate open work. When busy, wait or report "
        "BLOCKED for capacity. Retry only after failure with the same inputs. Count each retry as a launch.",
        "Ask one numbered question before exceeding any amount or launch count. If a host gate declines, ask "
        "the user directly. A grant is no approval relay.",
        "At each start and end, post one line and continue without a decision or capture:",
        "Routine notice: <grant ID> launch <n>/<N> on <target>, <requested amounts>; <started or outcome>.",
        "Report actual totals on one line:",
        "Routine use: <grant ID> launches <n>, cpu-core-hours <x>, gpu-hours <y>, storage-gb <z>, "
        "paid-usd <w>; outcome <text>",
    ])


def reserve(state, args, time, ledger, data):
    task = find_task(state, args.task)
    require(task, (PLANNED,) + ACTIVE, "routine grant")
    if not state["outcome"]:
        raise Refused("set the user's outcome first")
    if args.kind not in data["kinds"] or args.target not in data["targets"]:
        raise Refused(f"the allowance does not cover {args.kind} on {args.target}")
    check_text(args.key, "key")
    if args.key != args.key.strip():
        raise Refused("remove surrounding spaces from the key")
    launches = count(args.launches, "launches", 1) if args.launches is not None else data["retries"] + 1
    if launches > data["retries"] + 1:
        raise Refused(f"launches {launches} exceeds retries {data['retries']} plus the first launch")
    requested = data["perLaunch"] if args.amounts is None else amounts(decode(args.amounts))
    for name, value in requested.items():
        if value > data["perLaunch"][name]:
            raise Refused(f"requested {name} {value} exceeds {name} {data['perLaunch'][name]}")
    grants, uses = ledger.grants, ledger.uses
    for identifier in grants.keys() - uses.keys():
        grant = grants[identifier]
        if grant["key"] == args.key:
            raise Refused(f"key {args.key} already open for task {grant['task']}")
    if args.key in task.get("routine_used", []):
        raise Refused(f"{args.task} already used a grant for {args.key}. Ask before another launch.")
    if task.get("routine"):
        raise Refused(f"{args.task} already has a grant")
    if len(grants) - len(uses) >= data["concurrent"]:
        raise Refused(f"no place left under concurrent {data['concurrent']}")
    entry = dict(id=uuid.uuid4().hex, project=ledger.key, task=args.task, time=time, key=args.key, target=args.target,
                 kind=args.kind, scope=state["outcome"], how=data["targets"][args.target].get("how"),
                 launches=launches, perLaunch=requested)
    check_grant(entry, ledger.key)
    ledger.append([entry])
    task["routine"] = entry["id"]
    return grant_instructions(entry), {"task": args.task, "grant": entry}


def usage_entry(task, grant, time, outcome, launches=None, usage="full"):
    entry = dict(id=grant["id"], task=task["name"], time=time, worker=task["worker"], outcome=outcome,
                 launches=grant["launches"] if launches is None else launches, usage=usage)
    check_use(entry)
    return entry


def use_line(grant, use):
    worker = thread_link(use["worker"], "worker") if use["worker"] else "no worker"
    usage = "full grant charged" if use["usage"] == "full" else json.dumps(use["usage"])
    return (f"Routine use: {grant['id']} for {grant['task']} ({worker}), "
            f"launches {use['launches']}/{grant['launches']}, {usage}. Outcome: {use['outcome']}")


def close_grants(ledger, tasks, time, outcome, launches=None, usage="full"):
    """Write all unreported uses together, after every task transition passed."""
    results = {}
    for task in tasks:
        grant = ledger.grants.get(task.get("routine"))
        if not grant or grant["task"] != task["name"] or grant["id"] in ledger.uses:
            raise Refused(f"no open grant for {task['name']} in {ledger.path}")
        entry = usage_entry(task, grant, time, outcome, launches, usage)
        results[task["name"]] = use_line(grant, entry), {"task": task["name"], "use": entry}
        task.pop("routine")
        task.setdefault("routine_used", []).append(grant["key"])
    ledger.append([event["use"] for _, event in results.values()])
    return results


def record_use(state, args, time, ledger):
    task = find_task(state, args.task)
    values = {meter: getattr(args, meter.replace("-", "_")) for meter in USAGE}
    if args.launches is None and all(value is None for value in values.values()):
        return close_grants(ledger, [task], time, args.outcome)[args.task]
    if args.launches is None or None in values.values():
        raise Refused("give --launches and all four usage amounts, or omit all totals to charge the full grant")
    usage = {meter: checked_float(value) for meter, value in values.items()}
    return close_grants(ledger, [task], time, args.outcome, args.launches, usage)[args.task]


class Snapshot(NamedTuple):
    summary: str
    grants: dict
    uses: dict
    warning: str | None = None


def snapshot(folder=None):
    """Read one consistent ledger for both dashboard files, even if the allowance becomes unreadable."""
    grants, uses = {}, {}
    try:
        if folder and not Path(tiers_folder(), "projects").exists():
            return Snapshot("", grants, uses)
        key, path = project(str(Path(folder).parents[1]) if folder else None)
        ledger = ledger_path(path)
        has_ledger = ledger.exists()
        if has_ledger:
            records = Ledger(key, ledger)
            grants, uses = records.grants, records.uses
        data = read_allowance(key, path)
        if data is None:
            return Snapshot(no_allowance(path) if grants or not folder else "", grants, uses)
        if not has_ledger:
            raise Refused(f"missing ledger {ledger}")
        summary = (f"Routine allowance at {path}: {json.dumps(data)}\n"
                   f"Open grants (reserved launches): {len(grants) - len(uses)}/{data['concurrent']}")
        return Snapshot(summary, grants, uses)
    except (OSError, Refused) as error:
        warning = f"Routine allowance: {error}. Until the user fixes it, work as without an allowance."
        return Snapshot(warning, grants, uses, warning)


def show():
    view = snapshot()
    lines = [grant_line(g) for i, g in view.grants.items() if i not in view.uses]
    if lines and (view.warning or view.summary.startswith("No routine")):
        lines.insert(0, "Open grants for accounting only. Do not launch.")
    # The dashboard shows the summary to the user, so only the lead's view holds the offer.
    return "\n".join([view.summary, *lines, NO_OFFER if view.warning else OFFER])


def dashboard(view, state, history):
    if not view.summary:
        return []
    grants, uses = view.grants, view.uses
    lines = ["", "## Routine", "", view.summary, ""]
    workers = {task["routine"]: task["worker"] for task in state["tasks"] if task.get("routine")}
    recent = set(list(uses)[-10:])
    for identifier, grant in grants.items():
        use = uses.get(identifier)
        if use and not history and identifier not in recent:
            continue
        worker = workers.get(identifier)
        link = thread_link(worker, "worker") if worker else ""
        lines.append(f"- {grant['time']} {grant_line(grant)} Scope: {grant['scope']} {link}".rstrip())
        if use:
            lines.append(f"  - {use['time']} {use_line(grant, use)}")
        else:
            lines.append("  - Open.")
    return lines


def set_allowance(state, args, time, key, path):
    if not same_thread(args.lead, state["owner"]):
        raise Refused("--lead must name the owner thread")
    data = decode(args.allowance)
    check_fields(data, FIELDS)
    data.update(project=key, set={"by": args.lead, "at": time, "quote": args.quote})
    check_allowance(data, key)
    try:
        old = read_allowance(key, path)
    except Refused:
        old = None
    lines = [f"Routine allowance set at {path}."]
    if old:
        before = {**old, **old["perLaunch"]}
        after = {**data, **data["perLaunch"]}
        for name in (*METERS, "retries", "concurrent"):
            if after[name] > before[name]:
                lines.append(f"Raised {name} {before[name]} -> {after[name]}")
    if not path.exists() and not ledger_path(path).exists():
        jsonstate.write_text(str(ledger_path(path)), json.dumps({"project": key, "entries": 0}) + "\n")
    jsonstate.write_json(str(path), data)
    return "\n".join(lines), {"allowance": data}


@contextlib.contextmanager
def transaction(state, args, time, pending):
    """Keep the project lock through the single lead save. Always take the lead lock first."""
    if args.command != "routine" and not pending:
        yield None
        return
    try:
        key, path = project()
        setting = args.label == "routine set"
        granting = args.label == "routine grant"
        if setting:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif (missing(path) and missing(ledger_path(path))
              and not any(task.get("routine") for task in state["tasks"])):
            raise Refused(no_allowance(path))
        elif missing(path.parent):
            raise Refused(f"cannot read {ledger_path(path)}")
        with jsonstate.locked(str(path.parent), ".routine.lock"):
            if setting:
                yield set_allowance(state, args, time, key, path)
                return
            if granting:
                data = read_allowance(key, path)
                if data is None:
                    raise Refused(no_allowance(path))
            ledger = Ledger(key, ledger_path(path))
            for task in state["tasks"]:
                if task.get("routine"):
                    grant = ledger.grants.get(task["routine"])
                    if not grant or grant["task"] != task["name"] or task["routine"] in ledger.uses:
                        raise Refused(f"{ledger.path}: missing open grant for {task['name']}")
            try:
                if granting:
                    yield reserve(state, args, time, ledger, data)
                elif pending:
                    yield close_grants(ledger, pending, time, "No usage reported")
                else:
                    yield record_use(state, args, time, ledger)
            except OSError:
                # save raises DashboardError instead if the state is already durable.
                if ledger.changed:
                    jsonstate.write_text(str(ledger.path), ledger.original)
                raise
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"Routine allowance: {error}") from None
