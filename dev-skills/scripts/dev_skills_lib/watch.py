"""Find the events of watched jobs, and keep them in a state file, for job_watch.py."""
from __future__ import annotations

import contextlib
import json
import os

from dev_skills_lib import jsonstate, schedulers

CHECK_EVERY = 2 * 60
START_LIMIT = 6 * 60 * 60
OUTAGE_LIMIT = 30 * 60
# One check can miss a job: the Slurm history can lag behind a submission and behind an end. One refused login can be
# a passing fault.
IN_A_ROW = 2


class Refused(Exception):
    """The watch cannot run as asked."""


class Watch:
    def __init__(self, kind, host, jobs, state, quiet, clock, sleep):
        self.kind, self.host, self.jobs = kind, host, jobs
        self.path, self.quiet, self.clock, self.sleep = state, quiet, clock, sleep
        self.missing = dict.fromkeys(jobs, 0)
        self.data = {"kind": kind, "host": host, "checked": False, "jobs": {}}

    @contextlib.contextmanager
    def opened(self):
        """Hold the state file: two watches on one file would each report the same event."""
        import fcntl

        folder = os.path.dirname(os.path.abspath(self.path))
        try:
            lock = open(self.path + ".lock", "a", encoding="utf-8")
        except OSError as error:
            raise Refused(f"cannot use the state file in {folder}: {error}") from None
        with lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Refused(f"another watch uses {self.path}") from None
            try:
                with open(self.path, encoding="utf-8") as handle:
                    data = json.load(handle)
                if (data["kind"], data["host"]) != (self.kind, self.host):
                    raise Refused(f"{self.path} belongs to {data['kind']} jobs on {data['host'] or 'this machine'}")
                data["jobs"].items(), data["checked"]  # A file of another form fails here.
                self.data = data
            except FileNotFoundError:
                pass
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                raise Refused(f"cannot read the state file {self.path}: {error!r}") from None
            yield

    def save(self):
        jsonstate.write_json(os.path.abspath(self.path), self.data)

    def entry(self, job):
        """Return the stored facts of a job, and add the job when it is new."""
        return self.data["jobs"].setdefault(job, {"reported": {}})

    def left(self):
        return [job for job in self.jobs if not {"end", "unknown"} & self.entry(job)["reported"].keys()]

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
            reported.pop("end", None)
            reported.pop("unknown", None)
            if now.stuck:
                found.append((job, f"stuck {now.stuck.lower()}", f"waits for a reason that cannot clear: {now.stuck}"))
            if now.status == schedulers.WAITING:
                entry.pop("running", None)
                if self.clock() - entry.setdefault("waiting", self.clock()) >= START_LIMIT:
                    found.append((job, "late", f"not started after {START_LIMIT // 3600} h: {now.text}".rstrip(": ")))
                continue
            # The job ran, so a later wait after a requeue is new, with its own events.
            if entry.pop("waiting", None) is not None:
                for key in [key for key in reported if key == "late" or key.startswith("stuck ")]:
                    del reported[key]
            entry.setdefault("running", view.now)
            if now.start is not None:
                entry.setdefault("start", now.start)
            if self.jobs[job]:
                written = view.written.get(job)
                if view.now - max(written or 0, entry["running"]) >= self.quiet:
                    text = "no new output" if written else "no output file"
                    found.append((job, f"quiet {written}", f"runs with {text} for {self.quiet // 60} min"))
        return [event for event in found if event[1] not in self.entry(event[0])["reported"]]

    def report(self, lines, found=()):
        """Print the end of the watch, then keep its events. A stop between the two repeats an event and loses none."""
        earlier = [f"job {job}: {text}" for job in self.jobs for text in self.entry(job)["reported"].values()]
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
                if found or not self.left():
                    return self.report([], found)
                self.save()
            if self.clock() >= end:
                note = f" The last check failed: {error}" if error else ""
                return self.report([f"Still waiting: no event in {limit // 60} min.{note}"])
            self.sleep(min(CHECK_EVERY, end - self.clock()))
