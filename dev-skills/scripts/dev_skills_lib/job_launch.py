"""Measure job fit and guard submission across the project's worktrees."""
from __future__ import annotations

from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import re
import secrets
import shlex
import statistics
import subprocess
import time

from dev_skills_lib import job_probe, job_setup, jsonstate, schedulers, watch
from dev_skills_lib.lead.usage_setting import unique


def pilot(args):
    gpu = args.gpu_percent
    if (not all(math.isfinite(n) and n > 0 for n in (args.cores, args.nodes, args.elapsed))
            or not all(math.isfinite(n) and n >= 0 for n in (args.cpu_seconds, args.units))
            or not all(0 <= p <= 100 for p in gpu)):
        raise ValueError("Check cores, nodes, seconds, units and GPU percentages.")
    return dict(cpu_percent=100 * args.cpu_seconds / args.cores / args.elapsed,
                gpu_percent=statistics.mean(gpu) if gpu else None, least_busy_gpu_percent=min(gpu, default=None),
                node_hours=args.nodes * args.elapsed / 3600, units_per_second=args.units / args.elapsed)


def inspect_target(args):
    job_setup.require(args.system, args.account)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,14}", args.name):
        raise ValueError("Use one portable job name, starting with a letter, up to 15 characters.")
    if args.system in job_setup.SCHEDULED:
        if not args.queue or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.queue):
            raise ValueError("Give one queue or partition.")
    elif args.queue:
        raise ValueError("EXX jobs run directly.")
    return job_probe.probe(args.system, args.account, args.queue, args.name, args.host, getattr(args, "job_id", None))


def _book(args, capacity):
    if not args.book or not args.book.strip() or not args.log or not Path(args.log).is_absolute():
        raise ValueError("EXX needs --book with the resources and --log with a new absolute path.")
    if any(capacity.get(key) in (None, "unknown") for key in ("cpus", "load_1m", "memory_available_kib")):
        raise ValueError("Cannot verify free EXX capacity.")
    adapter = Path.home() / ".config/cc-toolkit/exx-signup"
    if not adapter.is_file() or adapter.is_symlink() or adapter.stat().st_uid != os.getuid() or adapter.stat().st_mode & 0o022:
        raise ValueError("Need a trusted private exx-signup adapter to confirm this slot.")
    # Only the trusted site adapter receives the link. Never forward either stream or an exception from it.
    payload = dict(system=args.system, name=args.name, resources=args.book, minutes=args.minutes,
                   capacity=capacity, signup=job_setup.signup_link(args.system))
    try:
        reply = subprocess.run([str(adapter)], input=json.dumps(payload).encode() + b"\n",
                               capture_output=True, timeout=90, cwd=adapter.parent)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Cannot confirm signup. Check the booking before another attempt.") from None
    if reply.returncode or reply.stdout.strip() != b"confirmed":
        raise ValueError("Unconfirmed slot. Check existing bookings before another attempt.")


def _invoke(cmd, host, scheduled):
    if host and scheduled:
        # Match the probe's login environment. A banner can contain a plausible job ID.
        marker = secrets.token_hex(16)
        script = (f"printf '\\n{marker}\\n'\nprintf '\\n{marker}\\n' >&2\n"
                  f"exec {shlex.join(cmd)} </dev/null\n")
        result = subprocess.run([*schedulers.SSH, "--", host, "bash", "-l", "-s"],
                                input=script.encode(), capture_output=True, timeout=schedulers.CHECK_SECONDS)
        boundary = f"\n{marker}\n".encode()
        if boundary not in result.stdout or boundary not in result.stderr:
            raise ValueError("Uncertain submission. Missing login marker. Check the site before another attempt.")
        return result.returncode, result.stdout.partition(boundary)[2], result.stderr.partition(boundary)[2]
    if host:
        cmd = [*schedulers.SSH, "--", host, shlex.join(cmd)]
    result = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=schedulers.CHECK_SECONDS)
    return result.returncode, result.stdout, result.stderr


class Rejected(ValueError):
    """The scheduler explicitly refused the request before accepting a job."""


OPEN_FILE_ERROR = "Unable to open file"
REJECTIONS = {
    "sbatch": {"Requested time limit is invalid", "Requested time limit is invalid (missing or exceeds some limit)",
               "Invalid account or account/partition combination specified", "Invalid qos specification",
               "Requested node configuration is not available", "Invalid partition name specified",
               "Invalid generic resource (gres) specification", OPEN_FILE_ERROR,
               "Job violates accounting/QOS policy (job submit limit, user's size and/or time limits)",
               "User's group not permitted to use this partition"},
    "qsub": {"Unknown queue", "Illegal attribute or resource value", "Unauthorized Request",
             "Job exceeds queue resource limits", "Job violates queue and/or server resource limits",
             "Job rejected by all possible destinations"},
}


def _scheduler_error(tool, script, status, stdout, stderr):
    # Never print or store arbitrary site output. Only a whole validation error with no ID
    # can be reconciled as a rejection. A transport error can follow a successful submission.
    text = os.fsdecode(stderr).removesuffix("\n").removesuffix("\r")
    if tool == "sbatch":
        reason = text.removeprefix("sbatch: error: ").removeprefix("Batch job submission failed: ")
        if reason.startswith(OPEN_FILE_ERROR):
            # Match the exact submitted path, but never copy it into a receipt or diagnostic.
            matches = script.isprintable() and text == f"sbatch: error: {OPEN_FILE_ERROR} {script}"
            reason = OPEN_FILE_ERROR if matches else None
    else:
        reason = text.removeprefix("qsub: ")
    if 0 < status < 126 and not stdout.strip() and reason in REJECTIONS[tool]:
        raise Rejected(reason)
    hint = "Check the remote login path and executable." if status in (126, 127) else "Check scheduler accounting."
    raise ValueError(f"Uncertain submission ({tool} status {status}). {hint} Reconcile by name before retrying.")


def _confirmed_rejection(previous, owner, stamp):
    if not isinstance(previous, dict) or previous.get("owner") != owner:
        return False
    tool = "qsub" if previous.get("system") == "polaris" else "sbatch"
    reason = previous.get("rejection")
    submitted = previous.get("submitted_at")
    return (previous.get("system") in job_setup.SCHEDULED and previous.get("job_id", "") is None
            and isinstance(reason, str) and reason in REJECTIONS[tool]
            and isinstance(submitted, float) and math.isfinite(submitted) and stamp == str(submitted))


def _start(args):
    if args.system in job_setup.EXX:
        # Keep a marked parent for duplicate checks. Refuse to overwrite an earlier run's log.
        command = ["nohup", "bash", "-c", 'timeout -k 10s "$1" bash "$2" 4>&-; rc=$?; echo "$rc" >&4; exit "$rc"',
                   "job-" + args.name, f"{args.minutes}m", args.script]
        log = shlex.quote(args.log)
        cmd = ["bash", "-c", f"set -Ce; exec 3>{log} 4>{log}.exit; "
               f"{shlex.join(command)} < /dev/null >&3 2>&1 & echo $!"]
        pattern = schedulers.PROCESS_ID
    elif args.system == "polaris":
        hours, minutes = divmod(args.minutes, 60)
        cmd = ["qsub", "-A", args.account, "-q", args.queue, "-N", args.name,
               "-l", f"walltime={hours:02}:{minutes:02}:00", args.script]
        pattern = schedulers.PBS_ID
    else:
        cmd = ["sbatch", "--parsable", "-A", args.account, "-p", args.queue, "-J", args.name,
               "-t", str(args.minutes), args.script]
        pattern = schedulers.SLURM_ID
    status, stdout, stderr = _invoke(cmd, args.host, args.system in job_setup.SCHEDULED)
    job_id = stdout.decode("ascii", errors="replace").strip()
    if pattern is schedulers.SLURM_ID and re.fullmatch(r"[0-9]+;[a-zA-Z0-9_.-]+", job_id):
        job_id = job_id.split(";")[0]
    if status or not pattern.fullmatch(job_id):
        if args.system in job_setup.SCHEDULED:
            _scheduler_error(cmd[0], args.script, status, stdout, stderr)
        raise ValueError("Uncertain submission. Reconcile with the site before another attempt.")
    return job_id


def _withdrawal(path, previous, owner, locks):
    if not isinstance(previous, dict) or not previous.get("watch_state"):
        raise ValueError("Missing job owner record.")
    facts = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
    invalid = ValueError("Need final withdrawal evidence for this exact pending job.")
    if not isinstance(facts, dict):
        raise invalid
    checked = facts.pop("checked_at", None)
    submitted = previous.get("submitted_at")
    if (type(checked) not in (int, float) or type(submitted) not in (int, float)
            or not submitted <= checked or not 0 <= time.time() - checked <= 300):
        raise invalid
    # Site evidence must cover the entire history, including requeues and a start during withdrawal.
    if (previous.get("system") not in job_setup.SCHEDULED or not previous.get("job_id")
            or facts.get("delegated") is not True or facts.get("pending_only") is not True
            or type(facts.get("starts")) is not int or facts != dict(
                system=previous["system"], job_id=previous["job_id"], submitted_at=submitted, delegated=True,
                reason="cannot-start", pending_only=True, starts=0, terminal="withdrawn")):
        raise invalid
    # A handoff changes the watch owner. Hold the same lock until replacement is recorded.
    state = previous["watch_state"]
    lock = locks.enter_context(open(state + ".lock", "a+", encoding="utf-8"))
    if watch.lock_holder(lock):
        raise ValueError("The job owner is still watching this job.")
    try:
        current = watch.read_state(state)
    except (FileNotFoundError, watch.Refused):
        raise ValueError("Cannot verify the current job owner.") from None
    entry = current["jobs"].get(previous["job_id"])
    if (current.get("owner") != owner or current["host"] != (previous.get("host") or "")
            or current["kind"] != _kind(previous["system"]) or not entry):
        raise ValueError("Only the current job owner can switch this job.")
    reported = entry["reported"]
    end = reported.get("end")
    # A job may start and finish between two polls. Reject mixed, moved and unrecognized ends.
    cancelled = (end == "CANCELLED" if current["kind"] == "pbs" else
                 isinstance(end, str) and re.fullmatch(r"CANCELLED(?: by [0-9]+)?, exit 0:0", end))
    if (not cancelled or entry.get("ran") or "running" in entry or "unknown" in reported
            or entry.get("prior_end") or "[" in previous["job_id"]):
        raise invalid


def _kind(system):
    if system in job_setup.EXX:
        return "process"
    return "pbs" if system == "polaris" else "slurm"


def _read(key, ledger):
    try:
        state = json.loads(ledger.read_text(encoding="utf-8"), object_pairs_hook=unique)
    except FileNotFoundError:
        state = {"project": key, "attempts": {}}
    if not isinstance(state, dict) or state.get("project") != key or not isinstance(state.get("attempts"), dict):
        raise ValueError("Invalid job record. Resolve before submission.")
    return state


def receipt(args):
    key, config = job_setup.project()
    return _read(key, config.with_name("job-attempts.json"))["attempts"].get(args.name)


def submit(args):
    job_setup.require(args.system, args.account)
    owner = os.environ.get("T3CODE_THREAD_ID") or args.owner
    if not owner or args.minutes <= 0 or not Path(args.script).is_absolute():
        raise ValueError("Give a job owner, positive wall limit and absolute script path.")
    key, config = job_setup.project()
    ledger = config.with_name("job-attempts.json")
    with jsonstate.locked(str(config.parent), "job-systems.lock"), ExitStack() as locks:
        state = _read(key, ledger)
        attempts = state["attempts"]
        if args.withdrawal:
            _withdrawal(args.withdrawal, attempts.get(args.name), owner, locks)
        elif args.confirmed_rejection is not None:
            if not _confirmed_rejection(attempts.get(args.name), owner, args.confirmed_rejection):
                raise ValueError("Need a confirmed rejection for this owner's exact attempt.")
        elif args.name in attempts:
            raise ValueError("Resolve the previous attempt before submitting this work.")
        report = inspect_target(args)
        if report["duplicates"] != []:
            raise ValueError("Duplicate or unknown job state. Check the site.")
        if report["identity"] != "match" or report["access"] == "denied":
            raise ValueError("Check system identity and site access.")
        if report["access"] != "allowed" and not args.site_confirmed:
            raise ValueError("Independently verify site access before using --site-confirmed.")
        if args.system in job_setup.EXX:
            _book(args, report["capacity"])
        elif args.book or args.log:
            raise ValueError("Only EXX takes --book and --log.")
        job_setup.require(args.system, args.account)
        # Reserve the name before crossing the network. Loss of the reply must block a second launch.
        record = dict(name=args.name, system=args.system, host=args.host, owner=owner, submitted_at=time.time(),
                      job_id=None, watch_state=str(config.with_name(f"watch-{secrets.token_hex(12)}.json")))
        if args.withdrawal:
            state.setdefault("withdrawn", []).append(attempts[args.name])
        elif args.confirmed_rejection is not None:
            state.setdefault("rejected", []).append(attempts[args.name])
        attempts[args.name] = record
        jsonstate.write_json(str(ledger), state)
        try:
            record["job_id"] = _start(args)
        except Rejected as error:
            record["rejection"] = str(error)
            jsonstate.write_json(str(ledger), state)
            raise ValueError(f"Scheduler rejected the request. {error}. Check receipt {args.name} and accounting.") from None
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("Submission uncertain. Reconcile by name before retrying.") from None
        jsonstate.write_json(str(ledger), state)
        tracker = watch.Watch(_kind(args.system), args.host or "", {record["job_id"]: args.log},
                              record["watch_state"], None, time.time, time.sleep, owner)
        with tracker.opened():
            # A process gives no name and no time limit later.
            tracker.data["system"] = args.system
            tracker.entry(record["job_id"]).update(name=args.name, limit=args.minutes * 60)
            tracker.save()
        return record
