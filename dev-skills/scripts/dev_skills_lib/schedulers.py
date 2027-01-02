"""Read the state of many compute jobs with one connection, for job_watch.py: from Slurm, PBS, or the process list."""
from __future__ import annotations

import calendar
import contextlib
import os
import re
import shlex
import signal
import subprocess
import tempfile
import time
from typing import NamedTuple

WAITING, RUNNING, ENDED, UNKNOWN = "waiting", "running", "ended", "unknown"
CHECK_SECONDS = 90
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20")
LOGIN_REFUSED = re.compile(r"permission denied|authentication fail|host key verification failed", re.IGNORECASE)

SLURM_ID = re.compile(r"\d+(?:_\d+)?")
SLURM_WAITING = {"PENDING", "CONFIGURING", "REQUEUED", "REQUEUE_FED", "REQUEUE_HOLD", "RESV_DEL_HOLD", "SPECIAL_EXIT"}
SLURM_ENDED = {"BOOT_FAIL", "CANCELLED", "COMPLETED", "DEADLINE", "FAILED", "NODE_FAIL", "OUT_OF_MEMORY", "PREEMPTED",
               "REVOKED", "TIMEOUT"}
# Slurm can put a job with these ends back in the queue, and shows it as COMPLETING until then.
SLURM_AGAIN = {"BOOT_FAIL", "NODE_FAIL", "PREEMPTED", "REVOKED"}
SLURM_HELD = {"REQUEUE_HOLD", "RESV_DEL_HOLD", "SPECIAL_EXIT"}
# The reasons that slurm.schedmd.com/job_reason_codes.html describes as a hold, or as a request that breaks a rule.
# Left out, because each can clear by itself: PartitionNodeLimit (also down nodes), PartitionConfig, ReqNodeNotAvail,
# and the limits of a group. Slurm before 26 writes "requeued held" and "requeued in held state" as a reason.
SLURM_STUCK = re.compile(
    r"JobHeld\w*|JobHoldMaxRequeue|.*requeued.*held.*|BadConstraints|InvalidAccount|InvalidQOS|AccountNotAllowed"
    r"|QOSNotAllowed|DependencyNeverSatisfied|ReservationDeleted|DeadLine|MaxMemPerLimit|PartitionTimeLimit"
    r"|(?:Assoc|QOS)Max\w*PerJob(?:Limit)?|QOSMin\w+", re.IGNORECASE)

PBS_ID = re.compile(r"\d+(?:\[\d*\])?(?:\.[\w.-]+)?")
PBS_WAITING, PBS_ENDED = set("QHWT"), set("FXM")
PBS_STUCK = re.compile(r"insufficient\b.*?\bqueue_tags|can never run|too many failed attempts", re.IGNORECASE)
PBS_NOT_FOUND = re.compile(r"qstat: Unknown Job Id", re.IGNORECASE)

PROCESS_ID = re.compile(r"[1-9]\d*")
PROCESS_ROW = re.compile(r"\s*(\d+)\s+(\S+)\s+(\w+\s+\w+\s+\d+\s+[\d:]+\s+\d+)\s*")
# Linux computes the start time of a process again for each ps call, and the result can differ by a second.
START_SLACK = 5


class Job(NamedTuple):
    status: str
    text: str = ""
    stuck: str = ""  # The queue reason that can never clear by itself.
    start: int | None = None  # The start time that tells a process from a later one with the same ID.
    name: str = ""
    submitted: int | None = None
    began: int | None = None
    limit: int | None = None  # Seconds.
    counts: tuple[int, int] | None = None  # The running and the waiting elements of an array.


class View(NamedTuple):
    now: int  # The clock of the host, which also stamps the output files.
    jobs: dict[str, Job]
    written: dict[str, int]  # The last write of each output file that exists.


class CheckFailed(Exception):
    """One check got no answer. The next one can succeed."""


class LoginRefused(CheckFailed):
    pass


def slurm_commands(jobs):
    ids = ",".join(jobs)
    # -r lists each waiting element of an array. squeue fails for one ended ID after -j, so it lists all own jobs.
    # The name comes last, because it can contain the separator.
    return [("queue", "TZ=UTC0 SLURM_TIME_FORMAT=standard squeue --me -h -r -o '%i|%T|%r|%S|%V|%l|%j'"),
            ("history", f"sacct -X -n -P -j {ids} -o JobID,State,ExitCode")]


def slurm_jobs(jobs, parts, _):
    for name in ("queue", "history"):
        status, lines = parts[name]
        if status:
            raise CheckFailed(last(lines) or f"the {name} command failed with status {status}")
    queue = [(line.split("|", 6) + [""] * 4)[:7] for line in parts["queue"][1] if line.count("|") >= 2]
    history = [line.split("|") for line in parts["history"][1] if line.count("|") == 2]
    return {job: slurm_job(job, queue, history) for job in jobs}


def slurm_job(job, queue, history):
    def mine(rows):
        return [row for row in rows if row[0] == job or row[0].startswith((job + "_", job + "+"))]

    ended = [(state.split()[0].rstrip("+"), f"{state}, exit {code}") for _, state, code in mine(history)
             if state.split() and state.split()[0].rstrip("+") in SLURM_ENDED]
    done = bool(ended) and len(ended) == len(mine(history))
    # A job that Slurm put back in the queue has a live row and an old end in the history. A completing job has both
    # too, and is over.
    over = done and not SLURM_AGAIN & {state for state, _ in ended}
    rows = [row for row in mine(queue) if row[1] not in SLURM_ENDED and not (row[1] == "COMPLETING" and over)]
    live = [(row[1], row[2]) for row in rows]
    if live:
        stuck = next((reason if SLURM_STUCK.fullmatch(reason) else state for state, reason in live
                      if state in SLURM_WAITING and (SLURM_STUCK.fullmatch(reason) or state in SLURM_HELD)), "")
        # An array with an ended element has started, also while each other element waits.
        others = {row[0] for row in mine(history)} - {row[0] for row in mine(queue)}
        waiting = all(state in SLURM_WAITING for state, _ in live) and not others
        running = [row for row in rows if row[1] not in SLURM_WAITING]
        # Slurm gives a waiting job an expected start in the same field.
        began = min(filter(None, (slurm_time(row[3]) for row in running)), default=None)
        counts = (len(running), len(rows) - len(running)) if rows[0][0] != job else None
        return Job(WAITING if waiting else RUNNING, live[0][1], stuck, None, rows[0][6], slurm_time(rows[0][4]), began,
                   slurm_limit(rows[0][5]), counts)
    if done:
        return Job(ENDED, summary([text for _, text in ended]))
    text = "unknown to the scheduler"
    return Job(UNKNOWN, f"{text}, but its history still says {mine(history)[0][1]}" if mine(history) else text)


def slurm_time(text):
    with contextlib.suppress(ValueError):
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%S"))
    return None


def slurm_limit(text):
    """Return the seconds of [days-][hours:]minutes:seconds, or None, as for UNLIMITED."""
    match = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", text)
    if not match:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def pbs_commands(jobs):
    return [("queue", "TZ=UTC0 qstat -x -f " + " ".join(shlex.quote(job) for job in jobs))]


def pbs_jobs(jobs, parts, _):
    status, lines = parts["queue"]
    found, fields = {}, None
    errors = [line for line in lines if line.startswith("qstat:") and not PBS_NOT_FOUND.match(line)]
    if errors or status and not any(PBS_NOT_FOUND.match(line) for line in lines):
        raise CheckFailed(last(errors or lines) or f"qstat failed with status {status}")
    key = None
    for line in lines:
        if line.startswith("Job Id:"):
            fields = found.setdefault(line.split(":", 1)[1].strip().split(".")[0], {})
            key = None
        elif fields is not None and (match := re.match(r" {4}([\w.]+) = (.*)", line)):
            key = match[1]
            fields[key] = match[2]
        elif fields is not None and key and line.startswith("\t"):
            fields[key] += line[1:]  # qstat folds a long value.
    return {job: pbs_job(found.get(job.split(".")[0])) for job in jobs}


def pbs_job(fields):
    if fields is None:
        return Job(UNKNOWN, "unknown to the scheduler")
    state, comment, code = fields.get("job_state", ""), fields.get("comment", ""), fields.get("Exit_status")
    if state in PBS_ENDED:
        if state == "M":
            return Job(ENDED, "MOVED to another server")
        # OpenPBS substate 91 means terminated. It cannot by itself prove zero starts.
        if (state == "F" and fields.get("substate") == "91" and code is None
                and "stime" not in fields and fields.get("run_count", "0") == "0"
                and "exec_host" not in fields and "exec_vnode" not in fields):
            return Job(ENDED, "CANCELLED")
        if code is None:
            return Job(ENDED, f"ended without an exit status: {comment}".rstrip(": "))
        return Job(ENDED, f"{'COMPLETED' if code == '0' else 'FAILED'}, exit {code}")
    if state in PBS_WAITING:
        # A dependency also gives state H, with hold type s, and can clear.
        held = state == "H" and re.search("[uo]", fields.get("Hold_Types", ""))
        reason = PBS_STUCK.search(comment)
        return Job(WAITING, comment, reason[0] if reason else "held by a user or an operator" if held else "",
                   **pbs_facts(fields))
    return Job(RUNNING, comment, began=pbs_time(fields.get("stime", "")), **pbs_facts(fields))


def pbs_time(text):
    with contextlib.suppress(ValueError):
        return calendar.timegm(time.strptime(text.strip(), "%a %b %d %H:%M:%S %Y"))
    return None


def pbs_facts(fields):
    limit = re.fullmatch(r"(\d+):(\d+):(\d+)", fields.get("Resource_List.walltime", ""))
    elements = dict(re.findall(r"(\w+):(\d+)", fields.get("array_state_count", "")))
    return dict(name=fields.get("Job_Name", ""), submitted=pbs_time(fields.get("ctime", "")),
                limit=int(limit[1]) * 3600 + int(limit[2]) * 60 + int(limit[3]) if limit else None,
                counts=(int(elements.get("Running", 0)) + int(elements.get("Exiting", 0)),
                        int(elements.get("Queued", 0))) if elements else None)


def process_commands(jobs):
    # The exit files come after ps, so a process that ps does not list has already written its file.
    return [("processes", f"LC_ALL=C TZ=UTC0 ps -o pid= -o stat= -o lstart= -p {','.join(jobs)}"),
            *((f"exit {job}", f"cat {shlex.quote(path + '.exit')}") for job, path in jobs.items() if path)]


def process_jobs(jobs, parts, starts):
    status, lines = parts["processes"]
    rows = [PROCESS_ROW.fullmatch(line) for line in lines if line.strip()]
    # ps exits with 1 when it finds none of the processes.
    if None in rows or status > 1:
        raise CheckFailed(last(lines) or f"ps failed with status {status}")
    found = {row[1]: row for row in rows if not row[2].startswith("Z")}  # Z: ended, and not yet collected.
    return {job: process_job(found.get(job), last(parts.get(f"exit {job}", (0, []))[1]), starts.get(job))
            for job in jobs}


def process_job(row, code, known):
    """An ended job has a start time only when a later process has its ID now."""
    start = None
    if row:
        start = calendar.timegm(time.strptime(" ".join(row[3].split()), "%a %b %d %H:%M:%S %Y"))
        if known is None or abs(start - known) <= START_SLACK:
            return Job(RUNNING, start=start, began=start)
    if code.isdigit():
        return Job(ENDED, f"{'COMPLETED' if code == '0' else 'FAILED'}, exit {code}", start=start)
    if known is not None:
        return Job(ENDED, "ended, exit status unknown", start=start)
    return Job(UNKNOWN, "no process has this ID")


KINDS = {"slurm": (SLURM_ID, slurm_commands, slurm_jobs), "pbs": (PBS_ID, pbs_commands, pbs_jobs),
         "process": (PROCESS_ID, process_commands, process_jobs)}


def last(lines):
    return next((line.strip() for line in reversed(lines) if line.strip()), "")


def summary(texts):
    """One text for a job, or each text with its count for the elements of an array."""
    if len(texts) == 1:
        return texts[0]
    return "; ".join(f"{texts.count(text)} x {text}" for text in sorted(set(texts)))


def run(host, script):
    """Run the script in one shell, on the host or here. A login shell finds the scheduler on a remote host."""
    command = [*SSH, host, "bash", "-l", "-s"] if host else ["bash", "-s"]
    # The output goes to files: a child that outlives ssh, such as a shared connection, would keep a pipe open.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err, start_new_session=True)
        try:
            process.communicate(script.encode(), timeout=CHECK_SECONDS)
        except BaseException as stop:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, signal.SIGKILL)
            process.kill()
            process.wait()
            if isinstance(stop, subprocess.TimeoutExpired):
                raise CheckFailed(f"no answer in {CHECK_SECONDS} s") from None
            raise
        output, errors = (file.seek(0) or file.read().decode("utf-8", "replace") for file in (out, err))
    error = last(errors.splitlines())
    if host and process.returncode == 255:
        raise (LoginRefused if LOGIN_REFUSED.search(errors) else CheckFailed)(error or "ssh failed")
    return output.splitlines(), error


def check(kind, host, jobs, starts):
    """Read all jobs, a map from job ID to output file or None, with one connection. `starts` holds the known start
    time of each process."""
    _, commands, read = KINDS[kind]
    # The empty line ends a login banner without a line end.
    script = ["echo", 'echo "@@now $(date +%s)"']
    for name, command in commands(jobs):
        script += [f"echo '@@part {name}'", f"{command} 2>&1", 'echo "@@status $?"']
    files = [(job, path) for job, path in jobs.items() if path]
    script += [f'echo "@@file {number} $(date -r {shlex.quote(path)} +%s 2>/dev/null)"'
               for number, (_, path) in enumerate(files)]
    lines, error = run(host, "\n".join([*script, "echo @@done", ""]))

    now, parts, written, name = None, {}, {}, None
    for line in lines:
        mark, _, value = line.partition(" ")
        if mark == "@@now" and value.isdigit():
            now = int(value)
        elif mark == "@@part":
            name = value
            parts[name] = (0, [])
        elif mark == "@@status" and name:
            parts[name] = (int(value), parts[name][1])
            name = None
        elif mark == "@@file":
            number, _, stamp = value.partition(" ")
            if stamp.isdigit():
                written[files[int(number)][0]] = int(stamp)
        elif name:
            parts[name][1].append(line)
    if now is None or "@@done" not in lines:
        raise CheckFailed(error or "the answer is not complete")
    for name, (status, answer) in parts.items():
        if status in (126, 127):
            raise CheckFailed(f"the command for the {name} is missing or may not run: {last(answer)}")
    return View(now, read(list(jobs), parts, starts), written)
