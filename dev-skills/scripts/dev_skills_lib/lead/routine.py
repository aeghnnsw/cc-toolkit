"""Project routine allowances and the shared ledger of grants and use."""
from __future__ import annotations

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


def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate key {name!r}")
        result[name] = value
    return result


def decimal(value):
    # Rounding a request down to the allowance would approve an overrun.
    number = float(value)
    if not math.isfinite(number) or Decimal(str(number)) != Decimal(value):
        raise ValueError(f"cannot represent {value} exactly")
    return number


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_float=decimal)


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


def read_ledger(key, path):
    grants, uses = {}, {}
    try:
        with path.open(encoding="utf-8") as file:
            for line in file:
                if not line.endswith("\n"):
                    raise ValueError("unfinished entry")
                entry = decode(line)
                if isinstance(entry, dict) and "usage" in entry:
                    check_use(entry)
                    grant = grants.get(entry["id"])
                    if not grant or entry["id"] in uses or grant["task"] != entry["task"]:
                        raise ValueError("use without matching open grant")
                    uses[entry["id"]] = entry
                else:
                    check_grant(entry, key)
                    if entry["id"] in grants:
                        raise ValueError("duplicate grant")
                    grants[entry["id"]] = entry
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"{path}: {error}") from None
    return grants, uses


def append_entries(path, entries):
    with path.open("a", encoding="utf-8") as file:
        file.write("".join(json.dumps(entry) + "\n" for entry in entries))


def grant_line(grant):
    how = f" ({grant['how']})" if grant["how"] else ""
    return (f"Routine grant {grant['id']} for {grant['task']}: {grant['kind']} on {grant['target']}{how}, "
            f"key {grant['key']}, {grant['launches']} launches, "
            f"per launch {json.dumps(grant['perLaunch'])}.")


def grant_instructions(grant):
    return "\n".join([
        grant_line(grant),
        "Proceed without asking only for reversible work in scope. Write only in your worktree, the temporary "
        "folder or this target's own output. Missing amounts are zero. Paid work needs positive paidUSD.",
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


def reserve(state, args, time, key, path):
    data = read_allowance(key, path)
    if data is None:
        raise Refused(no_allowance(path))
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
    ledger = ledger_path(path)
    grants, uses = read_ledger(key, ledger)
    for identifier in grants.keys() - uses.keys():
        grant = grants[identifier]
        if grant["key"] == args.key:
            raise Refused(f"key {args.key} already open for task {grant['task']}")
    if task.get("routine"):
        raise Refused(f"{args.task} already has a grant")
    if len(grants) - len(uses) >= data["concurrent"]:
        raise Refused(f"no place left under concurrent {data['concurrent']}")
    entry = dict(id=uuid.uuid4().hex, project=key, task=args.task, time=time, key=args.key, target=args.target,
                 kind=args.kind, scope=state["outcome"], how=data["targets"][args.target].get("how"),
                 launches=launches, perLaunch=requested)
    check_grant(entry, key)
    append_entries(ledger, [entry])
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


def close_grants(tasks, time, outcome, launches=None, usage="full"):
    """Write all unreported uses together, after every task transition passed."""
    try:
        key, path = project()
        ledger = ledger_path(path)
        if not path.parent.exists():
            raise Refused(f"cannot read {ledger}")
        with jsonstate.locked(str(path.parent), ".routine.lock"):
            grants, uses = read_ledger(key, ledger)
            results = {}
            for task in tasks:
                grant = grants.get(task.get("routine"))
                if not grant or grant["task"] != task["name"] or grant["id"] in uses:
                    raise Refused(f"no open grant for {task['name']} in {ledger}")
                entry = usage_entry(task, grant, time, outcome, launches, usage)
                results[task["name"]] = use_line(grant, entry), {"task": task["name"], "use": entry}
                task.pop("routine")
            append_entries(ledger, [event["use"] for _, event in results.values()])
            return results
    except (OSError, ValueError, OverflowError) as error:
        raise Refused(f"Routine use: {error}") from None


def record_use(state, args, time):
    task = find_task(state, args.task)
    values = {meter: getattr(args, meter.replace("-", "_")) for meter in USAGE}
    if args.launches is None and all(value is None for value in values.values()):
        return close_grants([task], time, args.outcome)[args.task]
    if args.launches is None or None in values.values():
        raise Refused("give --launches and all four usage amounts, or omit all totals to charge the full grant")
    usage = {meter: decimal(value) for meter, value in values.items()}
    return close_grants([task], time, args.outcome, args.launches, usage)[args.task]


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
            grants, uses = read_ledger(key, ledger)
        data = read_allowance(key, path)
        if data is None:
            return Snapshot(no_allowance(path) if grants or not folder else "", grants, uses)
        if not has_ledger:
            raise Refused(f"missing ledger {ledger}")
        summary = (f"Routine allowance at {path}: {json.dumps(data)}\n"
                   f"Open launches: {len(grants) - len(uses)}/{data['concurrent']}")
        return Snapshot(summary, grants, uses)
    except (OSError, Refused) as error:
        warning = f"Routine allowance: {error}. Until the user fixes it, work as without an allowance."
        return Snapshot(warning, grants, uses, warning)


def show():
    view = snapshot()
    if view.warning:
        return view.warning
    return "\n".join([view.summary] + [grant_line(g) for i, g in view.grants.items() if i not in view.uses])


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
        ledger_path(path).touch(mode=0o600, exist_ok=False)
    jsonstate.write_json(str(path), data)
    return "\n".join(lines), {"allowance": data}


def change(state, args, time):
    try:
        if args.action == "use":
            return record_use(state, args, time)
        key, path = project()
        if args.action == "set":
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.parent.exists():
            raise Refused(no_allowance(path))
        with jsonstate.locked(str(path.parent), ".routine.lock"):
            if args.action == "grant":
                return reserve(state, args, time, key, path)
            return set_allowance(state, args, time, key, path)
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"Routine allowance: {error}") from None
