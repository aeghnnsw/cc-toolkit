"""Find the events of watched jobs, and keep them in a state file, for job_watch.py."""
from __future__ import annotations

import contextlib
import json
import os
import shlex

from dev_skills_lib import jsonstate, schedulers

CHECK_EVERY = 2 * 60
START_LIMIT = 6 * 60 * 60
OUTAGE_LIMIT = 30 * 60
# One check can miss a job: the Slurm history can lag behind a submission and behind an end. One refused login can be
# a passing fault.
IN_A_ROW = 2


class Refused(Exception):
    """The watch cannot run as asked."""


def read_state(path):
    """Return the content of a state file. A missing file raises FileNotFoundError."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        for name in ("kind", "host", "checked"):
            data[name]  # A file of another form fails here.
        for entry in data["jobs"].values():
            entry["reported"].values()
            for name in ("review", "estimate"):
                if name in entry and (type(entry[name]) is not int or entry[name] < 1):
                    raise ValueError(f"invalid {name} time")
        if not isinstance(data.get("owner", ""), str):
            raise ValueError("the job owner is no text")
        return data
    except FileNotFoundError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refused(f"cannot read the state file {path}: {error!r}") from None


def lock_holder(lock):
    """Take the lock and return None, or return the process ID of the watch that holds it."""
    import fcntl

    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        lock.seek(0)
        return lock.read().strip() or "unknown"


def job_ended(entry):
    return bool({"end", "unknown"} & entry["reported"].keys())


def reported_lines(entries):
    return [f"job {job}: {text}" for job, entry in entries.items() for text in entry["reported"].values()]


def show(path, script, owner, thread):
    """Return what a new job owner needs to know about a state file, with the full command of its watch. `thread` is
    the owner that the command takes without --owner."""
    try:
        data = read_state(path)
    except FileNotFoundError:
        raise Refused(f"no state file at {path}") from None
    process = None
    with contextlib.suppress(FileNotFoundError), open(path + ".lock", encoding="utf-8") as lock:
        process = lock_holder(lock)
    holder = data.get("owner")
    command = ["python3", script, "--kind", data["kind"], *(["--host", data["host"]] if data["host"] else []),
               "--state", os.path.abspath(path), *(["--quiet", str(data["quiet"])] if data.get("quiet") else [])]
    if not owner or owner != thread:
        command += ["--owner", owner or "<your label>"]
    if holder and holder != owner:
        command += ["--take-over", holder]
    for name in ("review", "estimate"):
        for job, entry in data["jobs"].items():
            if name in entry:
                command += [f"--{name}", f"{job}={entry[name]}"]
    command += [f"{job}={entry['file']}" if entry.get("file") else job for job, entry in data["jobs"].items()]
    left = [job for job, entry in data["jobs"].items() if not job_ended(entry)]
    return [f"Job owner: {holder or 'none'}", f"Watch process: {f'{process} runs' if process else 'none'}",
            f"Reported: {'; '.join(reported_lines(data['jobs'])) or 'none'}", f"Jobs left: {', '.join(left) or 'none'}",
            f"{'Your command' if holder and holder == owner else 'Command of a new job owner'}: {shlex.join(command)}"]


class Watch:
    def __init__(self, kind, host, jobs, state, quiet, clock, sleep, owner=None, take_over=None, reviews=None,
                 estimates=None, resolved=()):
        self.kind, self.host, self.jobs = kind, host, jobs
        self.path, self.quiet, self.clock, self.sleep = state, quiet, clock, sleep
        self.owner, self.take_over = owner, take_over
        self.reviews, self.estimates, self.resolved = reviews or {}, estimates or {}, resolved
        self.missing = dict.fromkeys(jobs, 0)
        self.data = {"kind": kind, "host": host, "checked": False, "jobs": {}}

    @contextlib.contextmanager
    def opened(self):
        """Hold the state file: two watches on one file would each report the same event."""
        folder = os.path.dirname(os.path.abspath(self.path))
        try:
            lock = open(self.path + ".lock", "a+", encoding="utf-8")
        except OSError as error:
            raise Refused(f"cannot use the state file in {folder}: {error}") from None
        with lock:
            process = lock_holder(lock)
            if process:
                raise Refused(f"another watch uses {self.path}: process {process}. When no turn of yours waits "
                              "for it, such as after a stopped turn, stop that process, then run this command again")
            lock.truncate(0)
            lock.write(str(os.getpid()))
            lock.flush()
            try:
                self.claim()
                yield
            finally:
                lock.truncate(0)

    def claim(self):
        """Read the state file, and refuse one of other jobs or of another job owner."""
        stored = None
        try:
            data = read_state(self.path)
        except FileNotFoundError:
            if self.take_over:
                raise Refused(f"no state file at {self.path} to take over") from None
        else:
            if (data["kind"], data["host"]) != (self.kind, self.host):
                raise Refused(f"{self.path} belongs to {data['kind']} jobs on {data['host'] or 'this machine'}")
            holder = data.get("owner")
            if holder and holder != self.owner and (holder != self.take_over or not self.owner):
                raise Refused(f"{self.path} belongs to the job owner {holder}. Do not watch its jobs. Only when the "
                              f"lead made you their job owner, add --take-over {shlex.quote(holder)}")
            stored, self.data = json.dumps(data), data
        if self.owner:
            self.data["owner"] = self.owner
        if self.quiet:
            self.data["quiet"] = self.quiet // 60
        for job, path in self.jobs.items():
            entry = self.entry(job)
            if path:
                entry["file"] = path
            if job in self.reviews:
                if self.reviews[job] != entry.get("review", START_LIMIT // 60):
                    entry["reported"].pop("late", None)
                entry["review"] = self.reviews[job]
            if job in self.estimates:
                entry["estimate"] = self.estimates[job]
            if job in self.resolved:
                entry["resolved"] = True
        # Stored before the first check, so that an old job owner is out from here on, and --show names each job. A new
        # file waits for its first check, which can show a wrong host.
        if stored and json.dumps(self.data) != stored:
            self.save()

    def save(self):
        jsonstate.write_json(os.path.abspath(self.path), self.data)

    def entry(self, job):
        """Return the stored facts of a job, and add the job when it is new."""
        return self.data["jobs"].setdefault(job, {"reported": {}})

    def left(self):
        return [job for job in self.jobs if not job_ended(self.entry(job))]

    def events(self, view):
        """Return the new events of one check as (job, key, text)."""
        found = []
        for job in self.jobs:
            entry, now = self.entry(job), view.jobs[job]
            reported = entry["reported"]
            self.missing[job] = self.missing[job] + 1 if now.status == schedulers.UNKNOWN else 0
            if now.status == schedulers.ENDED:
                found.append((job, "end", now.text))
                if now.start is not None and "end" in reported:
                    found.append((job, "reused", "a later process has its ID; watch a new job with a new state file"))
                continue
            if now.status == schedulers.UNKNOWN:
                if self.missing[job] >= IN_A_ROW and "end" not in reported:
                    found.append((job, "unknown", now.text))
                continue
            # The scheduler can put an ended job back in the queue. Its next end is a new event.
            if reported.pop("end", None) is not None:
                entry["prior_end"] = True
            reported.pop("unknown", None)
            if now.stuck:
                found.append((job, f"stuck {now.stuck.lower()}", f"waits for a reason that cannot clear: {now.stuck}"))
            if now.status == schedulers.WAITING:
                entry.pop("running", None)
                first = entry.setdefault("waiting", self.clock())
                if "late" not in reported:
                    delay = entry.get("review")
                    due = first + (delay * 60 if delay else START_LIMIT)
                    if self.clock() >= due:
                        text = f"review after {delay} min pending" if delay else f"not started after {START_LIMIT // 3600} h"
                        found.append((job, "late", f"{text}: {now.text}".rstrip(": ")))
                    else:
                        self.next_check = min(self.next_check, due)
                continue
            # The job ran, so a later wait after a requeue is new, with its own events.
            if entry.pop("waiting", None) is not None:
                for key in [key for key in reported if key == "late" or key.startswith("stuck ")]:
                    del reported[key]
            # A requeue clears the running timer, but cannot undo evidence of a start.
            entry["ran"] = True
            entry.setdefault("running", view.now)
            if now.start is not None:
                entry.setdefault("start", now.start)
            if self.jobs[job]:
                written = view.written.get(job)
                if view.now - max(written or 0, entry["running"]) >= self.quiet:
                    text = "no new output" if written else "no output file"
                    found.append((job, f"quiet {written}", f"runs with {text} for {self.quiet // 60} min"))
        return [event for event in found if event[1] not in self.entry(event[0])["reported"]]

    def see(self, view):
        """Keep what this check saw of each open job. An ended job has no such facts."""
        for job in self.jobs:
            entry, now = self.entry(job), view.jobs[job]
            old = entry.pop("seen", {})
            if now.status == schedulers.ENDED:
                continue
            if now.status == schedulers.UNKNOWN:
                # A scheduler forgets an ended job after some time.
                if "end" not in entry["reported"] and not entry.get("resolved"):
                    entry["seen"] = {**old, "state": "unknown", "checked": view.now}
                continue
            entry.pop("resolved", None)
            # The events call an array with an ended element running. Here it is pending while no element runs.
            waits = now.status == schedulers.WAITING or now.counts is not None and not now.counts[0]
            since = now.submitted if waits else now.began
            if now.counts and since and old.get("state") == "running" and old["since"]:
                since = min(since, old["since"])  # The first element can be over.
            entry["seen"] = {"state": "pending" if waits else "running", "checked": view.now, "name": now.name,
                             "reason": now.text, "since": since, "limit": now.limit, "counts": now.counts}

    def publish(self, last=False):
        """Show the open jobs in the dashboard of the lead. Nothing that goes wrong there may end the watch."""
        if not self.owner:
            return
        with contextlib.suppress(Exception):
            from dev_skills_lib.lead import jobs

            system = self.data.get("system") or self.host or "this machine"
            rows = [{"job": job, "system": system, "estimate": entry.get("estimate"), "reason": "", "since": None,
                     "counts": None, **seen, "name": seen.get("name") or entry.get("name", ""),
                     "limit": seen.get("limit") or entry.get("limit")}
                    for job, entry in self.data["jobs"].items() if (seen := entry.get("seen"))]
            jobs.publish(self.path, self.owner, rows, last, self.sleep)

    def report(self, lines, found=()):
        """Print the end of the watch, then keep its events. A stop between the two repeats an event and loses none."""
        earlier = reported_lines({job: self.entry(job) for job in self.jobs})
        for job, key, text in found:
            lines.append(f"job {job}: {text}")
        if earlier:
            lines.append("Reported before: " + "; ".join(earlier))
        ended = {job for job, key, _ in found if key in ("end", "unknown")}
        left = [job for job in self.left() if job not in ended]
        lines.append(f"Jobs left: {', '.join(left)}. Handle each event, then run the same command again."
                     if left else "No job is left to watch.")
        print("\n".join(lines), flush=True)
        for job, key, text in found:
            self.entry(job)["reported"][key] = text
        self.save()

    def run(self, limit):
        end = self.clock() + limit
        failing, refused, error = None, 0, None
        while True:
            self.next_check = end
            starts = {job: entry["start"] for job, entry in self.data["jobs"].items() if "start" in entry}
            try:
                view = schedulers.check(self.kind, self.host, self.jobs, starts)
            except schedulers.CheckFailed as failure:
                if not self.data["checked"]:
                    # A wrong host or a sandbox shows at once, and not after the time for an outage.
                    raise Refused(f"the first check failed: {failure}") from None
                error = failure
                # A check can take long, so an outage starts at the end of its first failed check.
                failing = self.clock() if failing is None else failing
                refused = refused + 1 if isinstance(failure, schedulers.LoginRefused) else 0
                if refused >= IN_A_ROW:
                    return self.report([f"The login was refused: {error}"])
                if self.clock() - failing >= OUTAGE_LIMIT:
                    return self.report([f"The jobs could not be checked for {OUTAGE_LIMIT // 60} min: {error}"])
            else:
                failing, refused, error = None, 0, None
                self.data["checked"] = True
                found = self.events(view)
                self.see(view)
                done = bool(found) or not self.left()
                self.publish(last=done)
                if done:
                    return self.report([], found)
                self.save()
            if self.clock() >= end:
                note = f" The last check failed: {error}" if error else ""
                return self.report([f"Still waiting: no event in {limit // 60} min.{note}"])
            self.sleep(max(0, min(CHECK_EVERY, self.next_check - self.clock())))
