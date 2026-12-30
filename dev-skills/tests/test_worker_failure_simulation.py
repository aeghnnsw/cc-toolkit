"""One simulation of a worker that loses its turn to provider errors while its compute jobs run.

The scripts run with their own defaults, on a clock that runs SPEED times as fast. The watches are real processes, and
the test plays the turns of the lead and of the two workers. The scheduler is fake and logs each submission.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, SCRIPT, WORKER

SPEED = 1000
WATCH = SCRIPT.with_name("job_watch.py")
CAPACITY = "Selected model is at capacity. Please try a different model."
# Run job_watch.py on the fast clock.
FAST = f"""import sys, time
sys.path.insert(0, {str(SCRIPT.parent)!r})
import job_watch
base = float(sys.argv[1])
sys.exit(job_watch.main(sys.argv[2:], clock=lambda: base + (time.time() - base) * {SPEED},
                        sleep=lambda seconds: time.sleep(seconds / {SPEED})))
"""
# sbatch starts a job, which runs until the test ends it. squeue and sacct show the jobs.
SCHEDULER = """import sys
from pathlib import Path
folder, name = Path(sys.argv[1]), sys.argv[2]
log, ends = folder / "submitted", folder / "ended"
jobs = log.read_text().split() if log.exists() else []
ended = ends.read_text().split() if ends.exists() else []
if name == "sbatch":
    with log.open("a") as handle:
        handle.write(f"{9001 + len(jobs)}\\n")
    print(9001 + len(jobs))
for job in jobs:
    if name == "squeue" and job not in ended:
        print(f"{job}|RUNNING|None")
    if name == "sacct":
        print(f"{job}|COMPLETED|0:0" if job in ended else f"{job}|RUNNING|0:0")
"""


class FailureSimulation(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env["HOME"] = str(self.tmp / "home")
        self.base = time.time()
        self.bin = self.tmp / "sim-bin"
        self.bin.mkdir()
        (self.bin / "scheduler.py").write_text(SCHEDULER, encoding="utf-8")
        for name in ("sbatch", "squeue", "sacct"):
            command = self.bin / name
            command.write_text("#!/bin/sh\nexec " + shlex.join([
                sys.executable, "-I", str(self.bin / "scheduler.py"), str(self.bin), name])
                + ' "$@"\n', encoding="utf-8")
            command.chmod(0o755)
        clock = mock.patch("dev_skills_lib.lead.state.utc_now", side_effect=lambda: self.stamp(self.now()))
        clock.start()
        self.addCleanup(clock.stop)
        self.state_file = self.tmp / "jobs.json"
        self.processes: list[subprocess.Popen] = []
        self.addCleanup(self.stop_all)
        self.handled: dict[str, str] = {}
        self.lead_wakes: list[str] = []
        self.run_number = 0

    def stop_all(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            process.communicate()

    def now(self) -> float:
        return self.base + (time.time() - self.base) * SPEED

    @staticmethod
    def stamp(seconds: float) -> str:
        return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def sim_env(self, thread: str) -> dict:
        return {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "T3CODE_THREAD_ID": thread}

    def submit(self) -> str:
        return subprocess.run([str(self.bin / "sbatch")], capture_output=True, text=True, check=True).stdout.strip()

    def end(self, job: str) -> None:
        with (self.bin / "ended").open("a", encoding="utf-8") as handle:
            handle.write(f"{job}\n")

    def start_watch(self, thread: str, *args: str) -> subprocess.Popen:
        process = subprocess.Popen([sys.executable, "-c", FAST, str(self.base), *args], env=self.sim_env(thread),
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        return process

    def watch(self, thread: str, *args: str, end: str | None = None) -> list[str]:
        """Run one watch to its end, and handle each job event that no turn handled yet. The job `end` ends while
        the watch runs."""
        process = self.start_watch(thread, *args)
        if end:
            self.wait_for_lock(process)
            self.end(end)
        output, errors = process.communicate(timeout=60)
        self.assertEqual(errors, "")
        for job, text in re.findall(r"job (\d+): ([^;\n]+)", output):
            self.handled.setdefault(job, text)
        return output.splitlines()

    def wait_for_lock(self, process: subprocess.Popen) -> None:
        lock = self.tmp / "jobs.json.lock"
        while not lock.exists() or lock.read_text(encoding="utf-8") != str(process.pid):
            self.assertIsNone(process.poll())
            time.sleep(0.01)

    def dead_turn(self, *args: str, leave_process: bool = False) -> subprocess.Popen:
        """End a turn of the first worker during its wait. The process of its watch can outlive the turn."""
        process = self.start_watch("thread-1", *args)
        self.wait_for_lock(process)
        if not leave_process:
            process.kill()
            process.communicate()
        return process

    def lead(self, why: str, *args: str) -> str:
        """One wake of the lead."""
        self.lead_wakes.append(why)
        return self.ok(*args)

    def report_failure(self) -> str:
        """T3 Code wakes the lead with the failed run."""
        self.run_number += 1
        end = self.now()
        return self.lead("failure", "task", "retry", "a", "--run", f"run:thread:thread-1:ordinal:{self.run_number}",
                         "--started", self.stamp(end - 60), "--ended", self.stamp(end), "--error", CAPACITY)

    def test_the_jobs_survive_the_retries_and_the_replacement_of_their_worker(self) -> None:
        began = time.time()
        self.ok("init", "sim")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/a1")
        jobs = [self.submit() for _ in range(3)]
        command = ("--kind", "slurm", "--state", str(self.state_file), *jobs)
        self.assertEqual(self.watch("thread-1", *command, end="9001")[0], "job 9001: COMPLETED, exit 0:0")

        self.dead_turn(*command)
        for number, delay in enumerate((1, 2, 4, 8, 16), 1):
            output = self.report_failure()
            wake = json.loads(next(line for line in output.splitlines() if line.startswith("{")))
            due = datetime.datetime.fromisoformat(wake["schedule"]["runAt"].replace("Z", "+00:00")).timestamp()
            self.assertLessEqual(due - self.now(), delay * 60)
            time.sleep(max(due - self.now(), 0) / SPEED + 0.001)
            self.assertIn(f"provider retry {number} of 5 is due", self.lead("retry", "task", "retry", "a"))
            # The resumed worker first asks what its dead turn missed.
            self.assertIn("Reported before: job 9001", " ".join(self.watch("thread-1", "--limit", "1", *command)))
            left = self.dead_turn(*command, leave_process=number == 5)
        output = self.report_failure()
        self.assertIn("replacement 1 of 2: 5 retries in a row failed", output)
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")

        # The turn is dead, but its watch is a live process.
        show = subprocess.run([sys.executable, str(WATCH), "--state", str(self.state_file), "--show"],
                              env=self.sim_env("thread-2"), capture_output=True, text=True, check=True).stdout
        self.assertIn(f"Job owner: thread-1\nWatch process: {left.pid} runs\nReported: job 9001", show)
        takeover = shlex.split(show.splitlines()[-1].partition(": ")[2])[2:]
        refused = self.start_watch("thread-2", *takeover)
        self.assertIn(f"process {left.pid}", refused.communicate(timeout=60)[1])
        self.assertEqual(refused.returncode, 2)
        os.kill(left.pid, signal.SIGTERM)
        left.communicate(timeout=60)

        self.assertEqual(self.watch("thread-2", *takeover, end="9002")[0], "job 9002: COMPLETED, exit 0:0")
        old = self.start_watch("thread-1", *command)
        self.assertIn("belongs to the job owner thread-2", old.communicate(timeout=60)[1])
        self.assertEqual(self.watch("thread-2", *takeover)[0], "Still waiting: no event in 110 min.")
        last = self.watch("thread-2", *takeover, end="9003")
        self.assertEqual((last[0], last[-1]), ("job 9003: COMPLETED, exit 0:0", "No job is left to watch."))
        report = self.lead("report", "task", "verified", "a", "--no-pr", "--decisions", "0", "--result", "Done.")
        self.assertIn(f"replaced worker: {WORKER.format(1)}", report)

        self.assertEqual(self.handled, dict.fromkeys(jobs, "COMPLETED, exit 0:0"))
        self.assertEqual(len((self.bin / "submitted").read_text(encoding="utf-8").split()), 3)
        self.assertEqual(self.lead_wakes, ["failure", "retry"] * 5 + ["failure", "report"])
        self.assertEqual(json.loads(self.state_text())["items"], [])
        self.assertLess(time.time() - began, 600)


if __name__ == "__main__":
    unittest.main()
