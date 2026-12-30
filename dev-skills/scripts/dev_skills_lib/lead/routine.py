"""The job rule for worker briefs, and the job limits that the user sets for a project."""
from __future__ import annotations

import json
import math
import shlex
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import NamedTuple

from dev_skills_lib import jsonstate
from dev_skills_lib.lead.state import Refused, parse_time
from dev_skills_lib.lead.tasks import EXACT_LINK, same_thread
from dev_skills_lib.lead.tiers import project_key, project_tiers_file, tiers_folder

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
RULE_FILE = PLUGIN_ROOT / "references" / "compute-jobs.md"
WATCH = "<plugin-root>/scripts/job_watch.py"
METERS = ("cpuCores", "gpus", "storageGB")
FIELDS = {"targets", "perLaunch", "concurrent"}
# Allowance files on the user's machine still hold these fields. They limit nothing now.
RETIRED_FIELDS = ("kinds", "retries")
RETIRED_METERS = ("wallMinutes", "paidUSD")
COPY = "Copy the job rule into each brief, also the job limits when the project has them:"


def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate key {name!r}")
        result[name] = value
    return result


def checked_float(value):
    # Rounding would change the limit that the user set.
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


def check_count(value, name):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be an integer of at least 0")


def check_amounts(data):
    for name, value in data.items():
        if type(value) not in (int, float) or value < 0 or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite nonnegative amount")


def amounts(data, retired=()):
    check_fields(data, (), METERS + retired)
    limits = {name: data.get(name, 0) for name in METERS}
    check_amounts(limits)
    return limits


def job_rule():
    """Return the rule sentences that each worker brief holds, one on each line."""
    try:
        _, mark, rule = RULE_FILE.read_text(encoding="utf-8").partition("\n## Job rule\n")
    except OSError as error:
        raise Refused(f"cannot read the job rule: {error}") from None
    if not mark or not rule.strip():
        raise Refused(f"cannot read the job rule: {RULE_FILE} has no job rule")
    return rule.strip().replace(WATCH, shlex.quote(str(PLUGIN_ROOT / "scripts" / "job_watch.py")))


def check_limits(data, retired=()):
    if not isinstance(data["targets"], dict):
        raise ValueError("targets must be an object")
    for target, details in data["targets"].items():
        check_text(target, "target name")
        check_fields(details, (), ("how",))
        if "how" in details:
            check_text(details["how"], "how")
    check_count(data["concurrent"], "concurrent")
    return {"targets": data["targets"], "perLaunch": amounts(data["perLaunch"], retired),
            "concurrent": data["concurrent"]}


def check_allowance(data, key):
    check_fields(data, FIELDS | {"project", "set"}, RETIRED_FIELDS)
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
    return check_limits(data, RETIRED_METERS)


def project(top=None):
    key = project_key(top)
    return key, Path(project_tiers_file(key)).with_name("routine.json")


def read_allowance(key, path):
    try:
        return check_allowance(decode(path.read_text(encoding="utf-8")), key)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"{path}: {error}") from None


def limits_line(data):
    targets = "; ".join(f"{name} ({details['how']})" if "how" in details else name
                        for name, details in data["targets"].items())
    each = ", ".join(f"{name} {data['perLaunch'][name]}" for name in METERS)
    return (f"Project job limits: run only on these targets: {targets or 'none'}. Each job: {each}. "
            f"Jobs of the project at the same time: at most {data['concurrent']}.")


class Snapshot(NamedTuple):
    limits: str = ""
    warning: str | None = None


def snapshot(folder=None):
    """Read the job limits of the project. A file that cannot be read gives a warning and no limits."""
    try:
        if folder and not Path(tiers_folder(), "projects").exists():
            return Snapshot()
        key, path = project(str(Path(folder).parents[1]) if folder else None)
        data = read_allowance(key, path)
        return Snapshot(limits_line(data)) if data else Snapshot()
    except (OSError, Refused) as error:
        return Snapshot(warning=f"Routine allowance: {error}. Until the user fixes it, a worker asks before each "
                                "job of more than 4 hours.")


def show():
    view = snapshot()
    return "\n".join([COPY, job_rule(), view.warning or view.limits or "This project has no job limits."])


def dashboard(view):
    text = view.warning or view.limits
    return ["", "## Routine allowance", "", text] if text else []


def set_allowance(state, args, time):
    try:
        if not same_thread(args.lead, state["owner"]):
            raise Refused("--lead must name the owner thread")
        key, path = project()
        data = decode(args.allowance)
        check_fields(data, FIELDS)
        data = {**check_limits(data), "project": key, "set": {"by": args.lead, "at": time, "quote": args.quote}}
        limits = check_allowance(data, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with jsonstate.locked(str(path.parent), ".routine.lock"):
            try:
                old = read_allowance(key, path)
            except Refused:
                old = None
            lines = [f"Routine allowance set at {path}."]
            if old:
                before = {**old["perLaunch"], "concurrent": old["concurrent"]}
                after = {**limits["perLaunch"], "concurrent": limits["concurrent"]}
                lines += [f"Raised {name} {before[name]} -> {after[name]}"
                          for name in after if after[name] > before[name]]
            jsonstate.write_json(str(path), data)
    except (OSError, ValueError, RecursionError, OverflowError, InvalidOperation) as error:
        raise Refused(f"Routine allowance: {error}") from None
    return "\n".join(lines), {"allowance": data}
