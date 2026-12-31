"""Compute relative priority from one scheduler snapshot."""
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

PBS_FORMULA = (
    "base_score + score_boost + (enable_wfp * wfp_factor * (eligible_time ** wfp_eligible_time_exp"
    " / min(max(walltime,21600.0),43200.0) ** wfp_req_walltime_exp * wfp_system_ratio_factor"
    " * project_priority * nodect / total_cpus)) + (enable_backfill * min(backfill_max,"
    " eligible_time / backfill_factor)) + (enable_fifo * eligible_time / fifo_factor)"
)


def add_commands(subparsers):
    parser = subparsers.add_parser("priority", help="Score one job within its queue and class.")
    parser.add_argument("--snapshot", type=Path, required=True, help="JSON file. See references/job-priority.md.")
    parser.set_defaults(run=priority)


def slurm(fields):
    if fields.get("priority_type") != "priority/multifactor":
        raise ValueError("Missing or unsupported Slurm priority type")
    inputs = fields.keys() - {"site", "nice", "priority_type"}
    if inputs not in ({"weighted"}, {"weights", "normalized"}):
        raise ValueError("Supply weighted components or normalized factors and weights")
    weights = fields.get("weighted", fields.get("weights"))
    required = {"age", "assoc", "fairshare", "jobsize", "partition", "qos"}
    if not isinstance(weights, dict) or not required <= weights.keys():
        raise ValueError("Missing Slurm components")
    if any(not name.startswith("tres/") or not name[5:] for name in weights.keys() - required):
        raise ValueError("Unsupported Slurm component")
    factors = fields.get("normalized")
    if "normalized" in fields and (not isinstance(factors, dict) or factors.keys() != weights.keys()):
        raise ValueError("Factors must match weights")
    terms = {"site": number(fields, "site"), "nice": -number(fields, "nice")}
    for name in weights:
        factor = number(factors, name) if factors is not None else 1
        if not 0 <= factor <= 1:
            raise ValueError("Expected normalized factors in [0, 1]")
        terms[name] = number(weights, name) * factor
    return terms


def number(data, name):
    value = data.get(name)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"Missing or invalid {name}")
    return value


def divisor(fields, name):
    value = number(fields, name)
    if value <= 0:
        raise ValueError(f"Expected positive {name}")
    return value


def polaris(fields, request):
    formula = fields.get("job_sort_formula")
    tokens = re.compile(r"[\w.]+|\*\*|\S")
    if not isinstance(formula, str) or tokens.findall(formula) != tokens.findall(PBS_FORMULA):
        raise ValueError("Missing or unsupported job_sort_formula")
    age = number(fields, "eligible_time")
    if age < 0:
        raise ValueError("Negative eligible time")
    for key in ("enable_wfp", "enable_backfill", "enable_fifo"):
        if number(fields, key) not in (0, 1):
            raise ValueError(f"Invalid {key}")
    terms = {name: number(fields, name) for name in ("base_score", "score_boost")}
    if fields["enable_wfp"]:
        walltime = min(max(request["walltime"], 21600), 43200)
        terms["wfp"] = (
            number(fields, "wfp_factor")
            * math.pow(age, number(fields, "wfp_eligible_time_exp"))
            / math.pow(walltime, number(fields, "wfp_req_walltime_exp"))
            * number(fields, "wfp_system_ratio_factor")
            * number(fields, "project_priority") * request["nodes"]
            / divisor(fields, "total_cpus")
        )
    if fields["enable_backfill"]:
        terms["backfill"] = min(number(fields, "backfill_max"), age / divisor(fields, "backfill_factor"))
    if fields["enable_fifo"]:
        terms["fifo"] = age / divisor(fields, "fifo_factor")
    return terms


def calculate(snapshot):
    try:
        checked = datetime.fromisoformat(str(snapshot.get("checked_at")).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Missing or invalid checked_at") from None
    if checked.tzinfo is None or not 0 <= (datetime.now(timezone.utc) - checked).total_seconds() <= 300:
        raise ValueError("Stale or future observation")
    mode = snapshot.get("mode")
    if mode not in ("estimate", "actual"):
        raise ValueError("Missing or unsupported mode")
    required = ["account", "queue"]
    if mode == "actual":
        required.append("job_id")
    for name in required:
        value = snapshot.get(name)
        if not isinstance(value, str) or value.strip().lower() in ("", "unknown"):
            raise ValueError(f"Missing or invalid {name}")
    request = snapshot.get("request")
    if (not isinstance(request, dict) or type(request.get("nodes")) is not int
            or request["nodes"] <= 0 or number(request, "walltime") <= 0):
        raise ValueError("Missing or invalid request")
    fields = snapshot.get("fields")
    if not isinstance(fields, dict):
        raise ValueError("Missing scheduler fields")
    if snapshot.get("system") == "polaris":
        return polaris(fields, request)
    if snapshot.get("system") not in ("ascend", "cardinal"):
        raise ValueError("Unsupported system")
    return slurm(fields)


def priority(args):
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    if not isinstance(snapshot, dict):
        raise ValueError("Expected a JSON object")
    scope = ("system", "queue", "request", "mode", "job_id", "checked_at")
    report = {key: snapshot[key] for key in scope if key in snapshot}
    try:
        components = calculate(snapshot)
        score = sum(components.values())
        if not math.isfinite(score):
            raise ValueError("Non-finite score")
        return dict(report, score=score, components=components)
    except ArithmeticError:
        return dict(report, score="unknown", reason="Unsupported numeric range")
    except ValueError as exc:
        return dict(report, score="unknown", reason=str(exc))
