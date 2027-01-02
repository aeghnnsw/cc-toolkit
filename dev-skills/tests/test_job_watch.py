"""The job watch against a simulated scheduler: fake scheduler commands on PATH, and a clock that the tests move."""
from __future__ import annotations

import contextlib
import fcntl
import io
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "job_watch.py"
sys.path.insert(0, str(SCRIPT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import job_watch  # noqa: E402
from dev_skills_lib import schedulers  # noqa: E402
from sandbox_check import require_ps  # noqa: E402

START = 1_800_000_000
MINUTE = 60
HOUR = 60 * MINUTE
# Each fake command prints a file of the test folder and exits with the status in another one.
FAKE = '#!/bin/sh\necho "$0 $*" >> "$SIM/calls"\ncat "$SIM/{name}.out" 2>/dev/null\nexit "$(cat "$SIM/{name}.rc" 2>/dev/null || echo 0)"\n'
DATE = '#!/bin/sh\nif [ "$1" = -r ]; then exec /bin/date "$@"; fi\ncat "$SIM/now"\n'
# The remote shell of a real host starts here as a local one, after the options and the host name.
SSH = '#!/bin/sh\necho "$0 $*" >> "$SIM/calls"\nif [ -s "$SIM/ssh.err" ]; then cat "$SIM/ssh.err" >&2; exit 255; fi\nexec bash -s\n'


class Simulation(unittest.TestCase):
    """`plan` maps a time after START to a change of the simulated scheduler."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sim = Path(folder.name)
        self.bin = self.sim / "bin"
        self.bin.mkdir()
        for name in ("squeue", "sacct", "qstat"):
            self.command(name, FAKE.replace("{name}", name))
        self.command("date", DATE)
        self.command("ssh", SSH)
        self.time = START
        self.plan = {}
        self.queue = {}
        self.history = {}
        self.state = self.sim / "watch.json"
        old = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        os.environ.update(SIM=str(self.sim), PATH=f"{self.bin}:{os.environ['PATH']}")
        os.environ.pop("T3CODE_THREAD_ID", None)
        self.publish()

    def command(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def publish(self):
        for at in sorted(at for at in self.plan if START + at <= self.time):
            self.plan.pop(at)()
        (self.sim / "now").write_text(f"{self.time}\n")
        (self.sim / "squeue.out").write_text("".join(f"{job}|{row}\n" for job, row in self.queue.items()))
        (self.sim / "sacct.out").write_text("".join(f"{job}|{row}\n" for job, row in self.history.items()))

    def sleep(self, seconds):
        self.assertGreater(seconds, 0)
        self.time += seconds
        self.publish()

    def running(self, *jobs):
        for job in jobs:
            self.queue[job] = "RUNNING|None"
            self.history[job] = "RUNNING|0:0"

    def end(self, job, state="COMPLETED", code="0:0"):
        self.queue.pop(job, None)
        self.history[job] = f"{state}|{code}"

    def at(self, minutes, change):
        self.plan[minutes * MINUTE] = change

    def watch(self, *args, kind="slurm", status=0):
        self.publish()
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            result = job_watch.main(["--kind", kind, "--state", str(self.state), *args],
                                    clock=lambda: self.time, sleep=self.sleep)
        self.assertEqual(result, status, output.getvalue() + errors.getvalue())
        return (output if status == 0 else errors).getvalue().splitlines()

    @property
    def minutes(self):
        return (self.time - START) / MINUTE

    def calls(self, name):
        path = self.sim / "calls"
        return [line for line in path.read_text().splitlines() if line.split()[0].endswith("/" + name)] \
            if path.exists() else []


class SlurmTests(Simulation):
    def test_the_watch_ends_at_the_check_after_a_job_finished(self):
        self.running("101")
        self.at(7, lambda: self.end("101"))
        self.assertEqual(self.watch("101"), ["job 101: COMPLETED, exit 0:0", "No job is left to watch."])
        self.assertEqual(self.minutes, 8)

    def test_each_end_state_and_two_ends_in_one_check(self):
        self.running("101", "102")
        self.at(3, lambda: (self.end("101", "FAILED", "1:0"), self.end("102", "CANCELLED by 501", "0:15")))
        self.assertEqual(self.watch("101", "102"), ["job 101: FAILED, exit 1:0", "job 102: CANCELLED by 501, exit 0:15",
                                                    "No job is left to watch."])
        self.assertEqual(self.minutes, 4)

    def test_a_job_over_two_hours_across_watches_gives_each_event_once(self):
        """The simulated clock runs for 5 h 10 min. The same command runs after each end, as the job rule says."""
        self.running("101", "102")
        self.at(20, lambda: self.end("101"))
        self.at(310, lambda: self.end("102"))
        command = ("--quiet", "30", "101", "102")
        again = "Jobs left: 102. Handle each event, then run the same command again."
        before = "Reported before: job 101: COMPLETED, exit 0:0"
        waiting = ["Still waiting: no event in 110 min.", before, again]
        self.assertEqual([self.watch(*command) for _ in range(4)],
                         [["job 101: COMPLETED, exit 0:0", again], waiting, waiting,
                          ["job 102: COMPLETED, exit 0:0", before, "No job is left to watch."]])
        self.assertEqual(self.minutes, 310)
        # A Claude Code background command stops after 120 minutes at most.
        self.assertEqual(self.watch(*command),
                         ["Reported before: job 101: COMPLETED, exit 0:0; job 102: COMPLETED, exit 0:0",
                          "No job is left to watch."])
        self.assertEqual(self.minutes, 310)

    def test_a_later_start_finds_an_end_from_a_gap(self):
        self.running("101", "102")
        self.at(5, lambda: self.end("102"))
        self.watch("101", "102")
        # Nobody watched for 7 hours, as while T3 was down.
        self.at(60, lambda: self.end("101", "TIMEOUT"))
        self.sleep(7 * HOUR)
        start = self.time
        self.assertEqual(self.watch("101", "102")[0], "job 101: TIMEOUT, exit 0:0")
        self.assertEqual(self.time, start)

    def test_one_check_asks_for_all_jobs(self):
        self.running("101", "102", "103")
        self.watch("--limit", "3", "101", "102", "103")
        self.assertEqual(self.minutes, 3)
        self.assertEqual(len(self.calls("sacct")), 3)  # At 0, 2, and 3 minutes.
        self.assertIn("-j 101,102,103 ", self.calls("sacct")[0])

    def test_a_reason_that_cannot_clear_ends_the_watch_once(self):
        self.queue["101"] = "PENDING|Priority"
        self.at(9, lambda: self.queue.update({"101": "PENDING|QOSMaxWallDurationPerJobLimit"}))
        self.assertEqual(self.watch("101")[0],
                         "job 101: waits for a reason that cannot clear: QOSMaxWallDurationPerJobLimit")
        self.assertEqual(self.minutes, 10)
        self.assertEqual(self.watch("101")[0], "Still waiting: no event in 110 min.")

    def test_only_a_reason_that_cannot_clear_is_an_event(self):
        for reason, stuck in (("Resources", False), ("Dependency", False), ("ReqNodeNotAvail, UnavailableNodes:c1", False),
                              ("AssocGrpCpuLimit", False), ("QOSMaxJobsPerUserLimit", False), ("JobHeldUser", True),
                              ("DependencyNeverSatisfied", True), ("InvalidAccount", True), ("QOSMinGRES", True),
                              ("launch failed requeued held", True)):
            with self.subTest(reason=reason):
                self.state = self.sim / f"{reason[:12]}.json"
                self.queue["101"] = f"PENDING|{reason}"
                self.assertEqual(self.watch("--limit", "2", "101")[0].startswith("job 101: waits for"), stuck)

    def test_a_job_that_does_not_start_is_an_event_after_six_hours_over_all_watches(self):
        self.queue["101"] = "PENDING|Priority"
        ends = [self.watch("101")[0] for _ in range(4)]
        self.assertEqual(ends, 3 * ["Still waiting: no event in 110 min."] + ["job 101: not started after 6 h: Priority"])
        self.assertEqual(self.minutes, 360)
        self.assertEqual(self.watch("101")[0], "Still waiting: no event in 110 min.")

    def test_a_running_job_without_new_output_is_an_event_once_for_each_stall(self):
        log = self.sim / "run log.txt"
        log.write_text("step 1\n")
        write = lambda: os.utime(log, (self.time, self.time))  # noqa: E731
        self.running("101")
        for minute in (0, 10, 24, 60):
            self.at(minute, write)
        command = ("--quiet", "15", f"101={log}")
        self.assertEqual(self.watch(*command)[0], "job 101: runs with no new output for 15 min")
        self.assertEqual(self.minutes, 40)
        self.assertEqual(self.watch(*command)[0], "job 101: runs with no new output for 15 min")
        self.assertEqual(self.minutes, 76)
        self.assertEqual(self.watch(*command)[0], "Still waiting: no event in 110 min.")

    def test_a_missing_output_file_is_named_and_a_waiting_job_has_no_quiet_time(self):
        self.queue["101"] = "PENDING|Priority"
        self.at(60, lambda: self.running("101"))
        self.assertEqual(self.watch("--quiet", "15", f"101={self.sim}/none.log")[0],
                         "job 101: runs with no output file for 15 min")
        self.assertEqual(self.minutes, 76)

    def test_a_lost_job_needs_two_checks(self):
        self.queue["101"] = "RUNNING|None"  # The history has no row yet.
        self.at(2, lambda: self.queue.clear())
        self.at(3, lambda: self.running("101"))
        self.at(10, lambda: (self.queue.clear(), self.history.clear()))
        self.assertEqual(self.watch("101"), ["job 101: unknown to the scheduler", "No job is left to watch."])
        self.assertEqual(self.minutes, 12)

    def test_a_job_that_only_the_history_calls_running_is_lost(self):
        self.history["101"] = "RUNNING|0:0"
        self.assertEqual(self.watch("101")[0], "job 101: unknown to the scheduler, but its history still says RUNNING")

    def test_a_requeued_job_stays_in_the_watch_and_a_completing_job_is_over(self):
        self.queue["101"], self.history["101"] = "PENDING|BeginTime", "NODE_FAIL|1:0"
        self.at(30, lambda: self.running("101"))
        self.at(40, lambda: (self.end("101"), self.queue.update({"101": "COMPLETING|None"})))
        self.assertEqual(self.watch("101")[0], "job 101: COMPLETED, exit 0:0")
        self.assertEqual(self.minutes, 40)

    def test_an_array_ends_with_its_last_element_and_an_element_has_its_own_end(self):
        self.running("7_1", "7_2")
        self.queue["7_3"] = "PENDING|Resources"
        self.at(10, lambda: self.end("7_1", "FAILED", "2:0"))
        self.at(20, lambda: (self.end("7_2"), self.end("7_3")))
        self.assertEqual(self.watch("7", "7_1")[0], "job 7_1: FAILED, exit 2:0")
        self.assertEqual(self.watch("7", "7_1")[0], "job 7: 2 x COMPLETED, exit 0:0; 1 x FAILED, exit 2:0")
        self.assertEqual(self.minutes, 20)

    def test_a_requeued_job_waits_anew(self):
        self.running("101")
        self.at(420, lambda: self.queue.update({"101": "PENDING|BeginTime"}))
        ends = [self.watch("101")[0] for _ in range(7)]
        self.assertEqual(ends, 7 * ["Still waiting: no event in 110 min."])
        self.assertEqual(self.watch("101")[0], "job 101: not started after 6 h: BeginTime")
        self.assertEqual(self.minutes, 780)

    def test_a_second_hold_after_a_run_is_a_new_event(self):
        self.queue["101"] = "PENDING|launch failed requeued held"
        hold = "job 101: waits for a reason that cannot clear: launch failed requeued held"
        self.assertEqual(self.watch("101")[0], hold)
        self.at(10, lambda: self.running("101"))
        self.at(20, lambda: self.queue.update({"101": "PENDING|launch failed requeued held"}))
        self.assertEqual(self.watch("101")[0], hold)
        self.assertEqual(self.minutes, 20)

    def test_a_preempted_job_that_completes_can_go_back_to_the_queue(self):
        self.queue["101"], self.history["101"] = "COMPLETING|None", "PREEMPTED|0:0"
        self.at(3, lambda: self.queue.update({"101": "PENDING|BeginTime"}))
        self.assertEqual(self.watch("--limit", "10", "101")[0], "Still waiting: no event in 10 min.")

    def test_an_array_with_an_ended_element_has_started(self):
        self.end("7_1")
        self.queue["7_2"] = "PENDING|JobArrayTaskLimit"
        ends = [self.watch("7")[0] for _ in range(4)]
        self.assertEqual(ends, 4 * ["Still waiting: no event in 110 min."])

    def test_a_command_that_fails_later_and_a_check_that_hangs_are_outages(self):
        self.running("101")
        self.at(3, lambda: (self.sim / "squeue.rc").write_text("127"))
        self.at(9, lambda: (self.sim / "squeue.rc").unlink())
        # A child that outlives the command keeps its output open, as a shared SSH connection does.
        hang = "#!/bin/sh\nsleep 300 &\nexec sleep 300\n"
        self.at(11, lambda: (self.command("sacct", hang), setattr(schedulers, "CHECK_SECONDS", 1)))
        self.addCleanup(setattr, schedulers, "CHECK_SECONDS", schedulers.CHECK_SECONDS)
        self.at(13, lambda: (self.command("sacct", FAKE.replace("{name}", "sacct")),
                             setattr(schedulers, "CHECK_SECONDS", 90)))
        self.at(15, lambda: self.end("101"))
        self.assertEqual(self.watch("101")[0], "job 101: COMPLETED, exit 0:0")
        self.assertEqual(self.minutes, 16)

    def test_a_child_that_outlives_ssh_does_not_hold_the_check(self):
        self.running("101")
        self.command("ssh", "#!/bin/sh\nprintf 'Welcome'\nsleep 5 &\nexec bash -s\n")
        begin = time.monotonic()
        self.watch("--host", "login", "--limit", "1", "101")
        self.assertLess(time.monotonic() - begin, 4)

    def outage(self, start, end, text):
        self.at(start, lambda: (self.sim / "ssh.err").write_text(text + "\n"))
        if end:
            self.at(end, lambda: (self.sim / "ssh.err").write_text(""))

    def test_a_short_outage_wakes_nobody_and_the_watch_recovers(self):
        self.running("101")
        for start in (10, 50):
            self.outage(start, start + 28, "ssh: connect to host login port 22: Operation timed out")
        self.at(90, lambda: self.end("101"))
        self.assertEqual(self.watch("--host", "login", "101")[0], "job 101: COMPLETED, exit 0:0")
        self.assertEqual(self.minutes, 90)
        self.assertIn("-o BatchMode=yes -o ConnectTimeout=20 login bash -l -s", self.calls("ssh")[0])

    def test_an_end_during_an_outage_is_found_after_it(self):
        self.running("101")
        self.outage(10, 25, "ssh: connect to host login port 22: Operation timed out")
        self.at(12, lambda: self.end("101"))
        self.assertEqual(self.watch("--host", "login", "101")[0], "job 101: COMPLETED, exit 0:0")
        self.assertEqual(self.minutes, 26)

    def test_a_long_outage_is_an_event_and_loses_no_job(self):
        self.running("101")
        self.outage(10, 45, "ssh: connect to host login port 22: Operation timed out")
        self.at(12, lambda: self.end("101"))
        self.assertEqual(self.watch("--host", "login", "101"),
                         ["The jobs could not be checked for 30 min: ssh: connect to host login port 22: "
                          "Operation timed out",
                          "Jobs left: 101. Handle each event, then run the same command again."])
        self.assertEqual(self.minutes, 40)
        self.assertEqual(self.watch("--host", "login", "101")[0], "job 101: COMPLETED, exit 0:0")

    def test_a_refused_login_ends_the_watch_after_two_checks(self):
        self.running("101")
        refused = "user@login: Permission denied (publickey,keyboard-interactive)."
        self.outage(10, 11, refused)
        self.outage(20, None, refused)
        self.assertEqual(self.watch("--host", "login", "101")[0], f"The login was refused: {refused}")
        self.assertEqual(self.minutes, 22)

    def test_a_scheduler_error_is_an_outage_and_not_a_lost_job(self):
        self.running("101")
        self.at(3, lambda: (self.sim / "sacct.rc").write_text("1"))
        self.at(9, lambda: (self.sim / "sacct.rc").unlink())
        self.at(15, lambda: self.end("101"))
        self.assertEqual(self.watch("101")[0], "job 101: COMPLETED, exit 0:0")
        self.at(17, lambda: (self.sim / "sacct.rc").write_text("1"))
        self.running("102")
        self.assertIn("The last check failed: ", self.watch("--limit", "10", "102")[0])

    def test_the_first_check_of_a_new_state_file_must_succeed(self):
        (self.sim / "ssh.err").write_text("ssh: Could not resolve hostname login\n")
        self.assertEqual(self.watch("--host", "login", "101", status=2),
                         ["job_watch.py: the first check failed: ssh: Could not resolve hostname login"])
        self.assertEqual(self.minutes, 0)

    def test_a_host_without_the_scheduler_is_an_error_at_once(self):
        for name in ("squeue", "sacct"):
            (self.bin / name).unlink()
        self.assertIn("squeue", self.watch("101", status=2)[0])
        self.assertEqual(self.minutes, 0)

    def test_one_watch_holds_a_state_file_and_its_scheduler(self):
        self.running("101")
        self.watch("--limit", "1", "101")
        with open(f"{self.state}.lock", "a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertIn("another watch uses", self.watch("101", status=2)[0])
        self.assertIn("belongs to slurm jobs on this machine", self.watch("--host", "login", "101", status=2)[0])
        self.state.write_text("{")
        self.assertIn("cannot read the state file", self.watch("101", status=2)[0])

    def test_a_job_id_or_a_path_cannot_carry_a_command(self):
        for args in (("1;id",), ("--host", "-oProxyCommand=id", "1"), ("1=out.log", "--quiet", "5"), ("1=/out.log",),
                     ("--limit", "0", "1")):
            with self.subTest(args=args), self.assertRaises(SystemExit) as stop:
                self.watch(*args)
            self.assertEqual(stop.exception.code, 2)
        path = self.sim / "x'; touch hit; '.log"
        self.running("101")
        self.watch("--limit", "2", "--quiet", "1", f"101={path}")
        self.assertFalse(Path("hit").exists() or (self.sim / "hit").exists())


class KilledTests(Simulation):
    def test_a_killed_watch_repeats_no_event_and_the_next_start_finds_the_end(self):
        """This test runs the script itself with the real clock."""
        self.running("101", "102")
        self.end("101")
        self.publish()
        command = [sys.executable, str(SCRIPT), "--kind", "slurm", "--state", str(self.state), "101", "102"]
        first = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertIn("job 101: COMPLETED, exit 0:0\n", first.stdout, first.stderr)
        before = len(self.calls("sacct"))
        killed = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
        try:
            while len(self.calls("sacct")) == before:
                self.assertIsNone(killed.poll())
        finally:
            killed.kill()
        self.assertEqual(killed.communicate()[0], "")
        self.end("102", "OUT_OF_MEMORY", "0:125")
        self.publish()
        last = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(last.stdout.splitlines(), ["job 102: OUT_OF_MEMORY, exit 0:125",
                                                    "Reported before: job 101: COMPLETED, exit 0:0",
                                                    "No job is left to watch."])


class JobOwnerTests(Simulation):
    """One job owner holds a state file until a named takeover."""

    def show(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(job_watch.main(["--state", str(self.state), "--show"]), 0)
        return output.getvalue().splitlines()

    def test_each_pending_job_gets_one_review_at_its_own_time_across_watches(self):
        self.queue = {"101": "PENDING|Resources", "102": "PENDING|Priority"}
        self.watch("--limit", "2", "--review", "101=3", "--review", "102=6", "101", "102")
        self.assertIn("--review 101=3 --review 102=6", self.show()[-1])
        self.watch("--limit", "1", "--estimate", "102=90", "101", "102")
        self.assertIn("--review 102=6 --estimate 102=90", self.show()[-1])
        self.assertEqual(self.watch("101", "102")[0], "job 101: review after 3 min pending: Resources")
        self.assertEqual(self.minutes, 3)
        self.assertEqual(self.watch("101", "102")[0], "job 102: review after 6 min pending: Priority")
        self.assertEqual(self.minutes, 6)
        self.assertEqual(self.watch("--limit", "4", "101", "102")[0], "Still waiting: no event in 4 min.")

    def test_changed_review_delay_counts_from_the_first_observed_wait(self):
        self.queue["101"] = "PENDING|Priority"
        for delay in (15, 60):
            event = self.watch("--review", f"101={delay}", "101")[0]
            self.assertEqual(event, f"job 101: review after {delay} min pending: Priority")
            self.assertEqual(self.minutes, delay)
        for args in (("--review", "101=60"), ()):
            self.assertEqual(self.watch("--limit", "1", *args, "101")[0], "Still waiting: no event in 1 min.")

    def test_review_needs_one_positive_delay_per_selected_scheduler_job(self):
        for args in (("102=1",), ("101=0",), ("101=1", "--review", "101=2"), ("101=1", "--kind", "process")):
            with self.subTest(args=args), self.assertRaises(SystemExit) as stop:
                self.watch("--limit", "1", "--review", *args, "101")
            self.assertEqual(stop.exception.code, 2)
        self.assertFalse(self.state.exists())

    def test_a_second_owner_is_refused_until_it_names_the_takeover(self):
        self.running("101", "102")
        self.at(3, lambda: self.end("101"))
        self.watch("--owner", "old", "101", "102")
        refusal = self.watch("--owner", "new", "101", "102", status=2)[0]
        self.assertIn("belongs to the job owner old", refusal)
        self.assertIn("--take-over old", refusal)
        self.assertIn("belongs to the job owner old", self.watch("101", "102", status=2)[0])
        self.assertIn("belongs to the job owner old",
                      self.watch("--owner", "new", "--take-over", "other", "101", "102", status=2)[0])
        takeover = ("--owner", "new", "--take-over", "old", "101", "102")
        before = "Reported before: job 101: COMPLETED, exit 0:0"
        self.assertEqual(self.watch(*takeover)[:2], ["Still waiting: no event in 110 min.", before])
        # The old worker can wake between two watches of the new one.
        self.assertIn("belongs to the job owner new", self.watch("--owner", "old", "101", "102", status=2)[0])
        # The new owner runs the same command again.
        self.assertEqual(self.watch(*takeover)[0], "Still waiting: no event in 110 min.")

    def test_a_takeover_holds_when_its_first_check_fails(self):
        self.running("101")
        self.watch("--owner", "old", "--limit", "1", "101")
        (self.sim / "squeue.rc").write_text("1")
        with self.assertRaises(KeyboardInterrupt), self.stopped():
            self.watch("--owner", "new", "--take-over", "old", "101")
        self.assertIn("belongs to the job owner new", self.watch("--owner", "old", "101", status=2)[0])

    @contextlib.contextmanager
    def stopped(self):
        """Stop the watch at its first sleep, as a killed process does."""
        old, self.sleep = self.sleep, lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt)
        try:
            yield
        finally:
            self.sleep = old

    def test_a_takeover_needs_the_existing_state_file(self):
        self.running("101")
        self.assertIn("no state file", self.watch("--owner", "new", "--take-over", "old", "101", status=2)[0])
        self.assertFalse(self.state.exists())

    def test_the_first_owner_takes_a_state_file_without_one(self):
        self.running("101")
        self.watch("--limit", "1", "101")
        self.watch("--limit", "1", "--owner", "first", "101")
        self.assertIn("belongs to the job owner first", self.watch("--owner", "second", "101", status=2)[0])

    def test_the_thread_of_a_worker_is_its_owner_label(self):
        self.running("101")
        os.environ["T3CODE_THREAD_ID"] = "thread:a%3Ab"
        self.watch("--limit", "1", "101")
        os.environ["T3CODE_THREAD_ID"] = "thread:c"
        self.assertIn("belongs to the job owner thread:a%3Ab", self.watch("101", status=2)[0])

    def test_show_gives_a_new_owner_the_whole_watch_command(self):
        self.running("101", "102")
        self.at(3, lambda: self.end("101"))
        log = self.sim / "run log.txt"
        self.watch("--owner", "old", "--quiet", "30", f"101={log}", "102")
        os.environ["T3CODE_THREAD_ID"] = "new"
        lines = self.show()
        self.assertEqual(lines[:4], ["Job owner: old", "Watch process: none", "Reported: job 101: COMPLETED, exit 0:0",
                                     "Jobs left: 102"])
        command = shlex.split(lines[4].removeprefix("Command of a new job owner: "))
        self.assertEqual(command[:2], ["python3", str(SCRIPT)])
        self.assertEqual(command[2:], ["--kind", "slurm", "--state", str(self.state), "--quiet", "30", "--take-over",
                                       "old", f"101={log}", "102"])
        # The command works as it is, with the thread of the new owner.
        self.end("102")
        self.assertEqual(self.watch(*[part for part in command[2:] if part not in ("--kind", "slurm")])[0],
                         "job 102: COMPLETED, exit 0:0")
        self.assertTrue(self.show()[4].startswith("Your command: "))
        self.assertNotIn("--take-over", self.show()[4])

    def test_show_names_a_job_of_a_watch_that_stopped_before_its_first_check(self):
        self.running("101", "102")
        self.watch("--owner", "old", "--limit", "1", "101")
        with mock.patch.object(job_watch.Watch, "run", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.watch("--owner", "old", "101", "102")
        self.assertIn("Jobs left: 101, 102", self.show())

    def test_the_shown_command_names_an_owner_that_is_no_thread(self):
        self.running("101")
        self.watch("--owner", "old", "--limit", "1", "101")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            job_watch.main(["--state", str(self.state), "--show", "--owner", "new"])
        command = shlex.split(output.getvalue().splitlines()[-1].partition(": ")[2])[2:]
        self.assertEqual(self.watch("--limit", "1", *command, kind="slurm")[0], "Still waiting: no event in 1 min.")
        self.assertIn("--owner '<your label>' --take-over new", self.show()[-1])

    def test_a_running_watch_is_named_so_that_a_left_one_can_be_stopped(self):
        """A stopped turn can leave its watch process."""
        self.running("101")
        seen = []
        self.at(1, lambda: seen.extend([self.show()[1], *self.watch("--owner", "old", "101", status=2)]))
        self.watch("--owner", "old", "--limit", "2", "101")
        self.assertEqual(seen[0], f"Watch process: {os.getpid()} runs")
        self.assertIn(f"another watch uses {self.state}: process {os.getpid()}", seen[1])
        self.assertEqual(self.show()[1], "Watch process: none")

    def test_show_needs_a_state_file_that_it_can_read(self):
        for text in (None, "{", "[]", '{"kind": "slurm"}',
                     '{"kind":"slurm","host":"","checked":true,"jobs":{"1":{"reported":{},"review":"soon"}}}',
                     '{"kind": "slurm", "host": "", "checked": true, "jobs": {}, "owner": 5}'):
            if text is not None:
                self.state.write_text(text)
            errors = io.StringIO()
            with self.subTest(text=text), contextlib.redirect_stderr(errors):
                self.assertEqual(job_watch.main(["--state", str(self.state), "--show"]), 2)
                self.assertIn("state file", errors.getvalue())


class StoppedWatchTests(Simulation):
    """A stop at each point of a check loses no job event. Only a stop between the print and the store repeats one."""

    def stop_at(self, name, after=False):
        original = getattr(job_watch.Watch, name)

        def stop(watch, *args):
            if after:
                original(watch, *args)
            raise KeyboardInterrupt
        return mock.patch.object(job_watch.Watch, name, stop)

    def lines_of_two_watches(self, patch):
        self.running("101")
        self.watch("--limit", "1", "--owner", "one", "101")
        self.end("101", "FAILED", "1:0")
        self.publish()
        first = io.StringIO()
        with contextlib.redirect_stdout(first), patch, self.assertRaises(KeyboardInterrupt):
            job_watch.main(["--kind", "slurm", "--state", str(self.state), "--owner", "one", "101"],
                           clock=lambda: self.time, sleep=self.sleep)
        return first.getvalue().splitlines(), self.watch("--owner", "one", "101")

    def test_a_stop_before_the_check(self):
        first, second = self.lines_of_two_watches(self.stop_at("run"))
        self.assertEqual((first, second[0]), ([], "job 101: FAILED, exit 1:0"))

    def test_a_stop_between_the_print_and_the_store(self):
        first, second = self.lines_of_two_watches(self.stop_at("save"))
        self.assertEqual((first[0], second[0]), 2 * ("job 101: FAILED, exit 1:0",))

    def test_five_hours_with_renewals_stops_and_a_new_owner_report_each_stored_event_once(self):
        self.running("101", "102", "103")
        for minute, job in ((20, "101"), (200, "102"), (310, "103")):
            self.at(minute, lambda job=job: self.end(job))
        watch, jobs = ["--owner", "one"], ("101", "102", "103")
        events, renewals = [], 0
        while True:
            lines = self.watch(*watch, *jobs)
            events += [line for line in lines if line.startswith("job ")]
            renewals += lines[0].startswith("Still waiting")
            if lines[-1] == "No job is left to watch.":
                break
            with contextlib.redirect_stdout(io.StringIO()), self.stop_at("run"), self.assertRaises(KeyboardInterrupt):
                job_watch.main(["--kind", "slurm", "--state", str(self.state), *watch, *jobs])
            if self.minutes > 100:
                watch = ["--owner", "two", "--take-over", "one"]
        self.assertEqual(events, [f"job {job}: COMPLETED, exit 0:0" for job in jobs])
        self.assertEqual((renewals, self.minutes), (1, 310))

    def test_a_stop_after_the_store(self):
        first, second = self.lines_of_two_watches(self.stop_at("report", after=True))
        self.assertEqual((first[0], second[0]), ("job 101: FAILED, exit 1:0",
                                                 "Reported before: job 101: FAILED, exit 1:0"))


class PbsTests(Simulation):
    def show(self, **jobs):
        """Write the text form of `qstat -x -f`. A long value goes on in a line that starts with a tab."""
        text = ""
        for job, fields in jobs.items():
            text += f"Job Id: {job[1:]}.pbs-01.example\n    Job_Name = run\n"
            text += "".join(f"    {name} = {value}\n" for name, value in fields.items()) + "\n"
        (self.sim / "qstat.out").write_text(text)

    def test_an_end_and_its_exit_status(self):
        self.show(j1={"job_state": "R"}, j2={"job_state": "R"})
        self.at(5, lambda: self.show(j1={"job_state": "F", "Exit_status": 0}, j2={"job_state": "F", "Exit_status": 271}))
        self.assertEqual(self.watch("1", "2.pbs-01.example", kind="pbs")[:2],
                         ["job 1: COMPLETED, exit 0", "job 2.pbs-01.example: FAILED, exit 271"])
        self.assertIn("-x -f 1 2.pbs-01.example", self.calls("qstat")[0])

    def test_a_queue_that_can_never_start_the_job(self):
        self.show(j1={"job_state": "Q", "comment": "Not Running: Insufficient amount of resource:\n\t queue_tags"})
        self.assertEqual(self.watch("1", kind="pbs")[0], "job 1: waits for a reason that cannot clear: "
                                                              "Insufficient amount of resource: queue_tags")
        self.assertEqual(self.minutes, 0)

    def test_a_hold_by_a_user_is_an_event_and_a_dependency_is_not(self):
        self.show(j1={"job_state": "H", "Hold_Types": "s"})
        self.at(10, lambda: self.show(j1={"job_state": "H", "Hold_Types": "u"}))
        self.assertIn("held by a user or an operator", self.watch("1", kind="pbs")[0])
        self.assertEqual(self.minutes, 10)

    def test_an_unknown_job_is_lost_and_another_error_is_an_outage(self):
        self.show(j1={"job_state": "R"})
        self.at(3, lambda: ((self.sim / "qstat.out").write_text("qstat: cannot connect to server pbs-01\n"),
                            (self.sim / "qstat.rc").write_text("1")))
        self.at(9, lambda: (self.sim / "qstat.out").write_text("qstat: Unknown Job Id 1.pbs-01.example\n"))
        self.assertEqual(self.watch("1", kind="pbs")[0], "job 1: unknown to the scheduler")
        self.assertEqual(self.minutes, 12)


class ProcessTests(Simulation):
    """Real processes on this machine, whose times the simulated clock does not move."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        require_ps()

    def setUp(self):
        super().setUp()
        (self.bin / "date").unlink()
        self.log = self.sim / "run.log"

    def start(self, command, wrapper="{} > run.log 2>&1; echo $? > run.log.exit"):
        process = subprocess.Popen(["bash", "-c", wrapper.format(command)], cwd=self.sim, stdin=subprocess.PIPE)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.addCleanup(process.stdin.close)
        return process

    def finish(self, process):
        process.stdin.close()
        process.wait()

    def watch(self, *args, **options):
        return super().watch(*args, kind="process", **options)

    def test_an_end_with_its_exit_status(self):
        for code, text in ((0, "COMPLETED"), (3, "FAILED")):
            with self.subTest(code=code):
                process = self.start(f"(read x; exit {code})")
                self.at(self.minutes + 7, lambda: self.finish(process))
                self.assertEqual(self.watch("--quiet", "600", f"{process.pid}={self.log}"),
                                 [f"job {process.pid}: {text}, exit {code}", "No job is left to watch."])
                (self.sim / "run.log.exit").unlink()

    def test_the_start_command_of_the_help_replaces_no_file(self):
        lines = job_watch.HELP.split("for --kind process:\n")[1].splitlines()[:3]
        recipe = "\n".join(lines).replace("<command>", "echo out; (exit 3)")
        kept = [self.sim / "run.log", self.sim / "run.log.exit"]
        for file in kept:
            file.write_text("earlier")
        for folder, started in ((str(self.sim), True), (str(self.sim / "missing"), False)):
            with self.subTest(folder=folder):
                text = recipe.replace("<absolute folder of the job>", folder)
                result = subprocess.run(["bash", "-c", text], cwd=self.sim, capture_output=True, text=True)
                self.assertEqual(bool(result.stdout), started, result.stderr)
                if started:
                    job = result.stdout.strip()
                    end = time.monotonic() + 20
                    while not Path(job.split("=")[1] + ".exit").exists() and time.monotonic() < end:
                        time.sleep(0.05)
                    self.assertIn("FAILED, exit 3", self.watch("--quiet", "600", job)[0])
        self.assertEqual([file.read_text() for file in kept], ["earlier"] * 2)

    def test_an_end_without_an_exit_file_and_an_end_from_a_gap(self):
        first, second = (self.start("read x", wrapper="{}") for _ in range(2))
        self.at(3, lambda: self.finish(first))
        jobs = (str(first.pid), str(second.pid))
        self.assertEqual(self.watch(*jobs)[0], f"job {first.pid}: ended, exit status unknown")
        self.finish(second)  # No watch runs now.
        self.assertEqual(self.watch(*jobs), [f"job {second.pid}: ended, exit status unknown",
                                             f"Reported before: job {first.pid}: ended, exit status unknown",
                                             "No job is left to watch."])

    def test_a_stall(self):
        process = self.start("read x")
        while not self.log.exists():
            self.assertIsNone(process.poll())
        self.at(10, lambda: self.command("date", DATE))  # The host clock moves on, and the output does not.
        self.assertEqual(self.watch("--quiet", "30", f"{process.pid}={self.log}")[0],
                         f"job {process.pid}: runs with no new output for 30 min")

    def test_a_reused_id_is_no_running_job(self):
        process = self.start("read x", wrapper="{}")
        self.assertEqual(self.watch("--limit", "2", str(process.pid))[0], "Still waiting: no event in 2 min.")
        self.state.write_text(re.sub(r'"start": \d+', '"start": 1000000000', self.state.read_text()))
        ended = f"job {process.pid}: ended, exit status unknown"
        self.assertEqual(self.watch(str(process.pid))[0], ended)
        self.assertEqual(self.watch(str(process.pid)),
                         [f"job {process.pid}: a later process has its ID; watch a new job with a new state file",
                          f"Reported before: {ended}", "No job is left to watch."])

    def test_an_id_that_no_process_has(self):
        process = self.start("read x")
        self.finish(process)
        self.assertEqual(self.watch(str(process.pid))[0], f"job {process.pid}: no process has this ID")
        self.assertEqual(self.minutes, 2)

    def test_a_sandbox_that_blocks_ps_is_an_error_and_not_an_end(self):
        self.command("ps", "#!/bin/sh\n")
        (self.bin / "ps").chmod(0o644)
        os.environ["PATH"] = str(self.bin)
        for name in ("bash", "cat"):
            (self.bin / name).symlink_to(f"/bin/{name}")
        self.command("date", DATE)
        self.assertRegex(self.watch("1", status=2)[0], "ps: .*[Pp]ermission denied")


if __name__ == "__main__":
    unittest.main()
