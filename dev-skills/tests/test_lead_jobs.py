"""The Jobs section of the lead dashboard, through the job watch command and the lead step commands."""
import fcntl
import json
import os
import subprocess
import sys
import time
from unittest import mock

import test_job_watch as watching
from t3_project_lead_support import WORKER, LeadStateTestCase, worker_args

START = watching.START  # 2027-01-15 08:00 UTC.
MINUTE = 60
HOUR = 60 * MINUTE


def stamp(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(START + seconds))


def running(began=0, limit="8:00:00", name="train-a"):
    return f"RUNNING|None|{stamp(began)}|{stamp(began - HOUR)}|{limit}|{name}"


def pending(submitted=0, reason="Priority", name="eval-c"):
    # Slurm gives an expected start, which the section must not show.
    return f"PENDING|{reason}|{stamp(50 * HOUR)}|{stamp(submitted)}|4:00:00|{name}"


class JobsTests(LeadStateTestCase):
    def setUp(self):
        super().setUp()
        self.sim = watching.Simulation()
        self.addCleanup(self.sim.doCleanups)
        self.sim.setUp()
        self.addCleanup(time.tzset)
        zone = mock.patch.dict(os.environ, TZ="UTC0")
        zone.start()
        self.addCleanup(zone.stop)
        self.env["TZ"] = "UTC0"
        time.tzset()
        self.addCleanup(os.chdir, os.getcwd())
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], cwd=self.repo, env=self.env, check=True)
        self.tree = self.tmp / "worker"
        subprocess.run([*git, "worktree", "add", "-q", str(self.tree)], cwd=self.repo, env=self.env, check=True,
                       capture_output=True)
        self.ok("init", "demo")
        for name in ("t12", "t14"):
            self.ok("task", "add", name, "Compute")
            self.ok("task", "start", name, *worker_args(name))

    @staticmethod
    def owner(name):
        return WORKER.format(name).rsplit("/", 1)[1]

    def watch(self, *args, task="t12", host="cardinal", state=None, **options):
        """Run the job watch of a worker in its own worktree."""
        os.chdir(self.tree)
        self.sim.state = self.tmp / f"{state or task}.json"
        return self.sim.watch("--host", host, "--owner", self.owner(task), *args, **options)

    def text(self):
        return (self.folder() / "dashboard.md").read_text()

    def section(self):
        return self.text().split("\n## Jobs\n\n")[1].split("\n\n## ")[0]

    def row(self, job):
        found = [line for line in self.section().splitlines() if line.startswith("| ") and job in line.split(" | ")[0]]
        self.assertEqual(len(found), 1, self.section())
        return [cell.strip() for cell in found[0].strip("| ").split(" | ")]

    def test_workers_on_two_systems_show_each_open_job_once_with_its_task(self):
        self.assertEqual(self.section(), "No jobs reported.")
        self.sim.queue = {"101": running(), "103": pending()}
        self.sim.time += 190 * MINUTE
        self.watch("--limit", "1", "--estimate", "101=300", "--estimate", "103=300", "101", "103")
        self.sim.queue = {"7": running(150 * MINUTE, name="dock-b")}
        self.watch("--limit", "1", "7", task="t14", host="ascend")
        self.assertEqual(self.section().splitlines()[0], "**2 running, 1 pending.** Last check Jan 15 11:12. "
                         "If it is now after Jan 15 11:16, these rows may be old.")
        self.assertEqual(self.row("101"), ["train-a (101)", "Cardinal", "Running", "3 h 11 min", "13:00", "16:00",
                                           f"[t12 thread]({WORKER.format('t12')})"])
        self.assertEqual(self.row("103")[2:6], ["Pending: Priority", "3 h 11 min", "About 5 h after it starts",
                                                "Not started"])
        self.assertEqual(self.row("7")[1:5], ["Ascend", "Running", "42 min", "Unknown"])
        self.assertIn("t14 thread", self.row("7")[6])

    def test_the_lead_state_and_the_other_sections_do_not_change(self):
        before, lead = self.text(), (self.folder() / "state.json").read_bytes()
        self.sim.queue["101"] = running()
        output = self.watch("--limit", "1", "101")
        self.assertEqual(output[0], "Still waiting: no event in 1 min.")
        self.assertNotEqual(self.text(), before)
        self.assertEqual(self.text().replace(self.section(), "No jobs reported."), before)
        self.assertEqual((self.folder() / "state.json").read_bytes(), lead)
        shown = self.section()
        self.ok("wait", "Approve a release")
        self.assertEqual(self.section(), shown)
        self.assertNotIn("train-a", self.ok("start") + self.ok("report"))
        self.assertNotIn("## Jobs", (self.folder() / "history.md").read_text())

    def test_a_job_of_another_owner_or_of_a_finished_task_has_no_row(self):
        self.sim.queue["101"] = running()
        self.watch("--limit", "1", "101", task="stranger")
        self.assertEqual(self.section(), "No jobs reported.")
        self.watch("--limit", "1", "101")
        self.assertIn("101", self.section())
        self.ok("task", "verified", "t12", "--decisions", "0", "--no-pr", "--result", "Done.")
        self.assertEqual(self.section(), "No jobs reported.")

    def test_the_section_adds_no_scheduler_call(self):
        calls = []
        for task in ("stranger", "t12"):
            self.sim.queue["101"] = running()
            (self.sim.sim / "calls").unlink(missing_ok=True)
            self.watch("--limit", "20", "101", task=task)
            calls.append([len(self.sim.calls(name)) for name in ("ssh", "squeue", "sacct")])
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[1], [11, 11, 11])

    def test_an_estimate_that_passed_and_a_later_day(self):
        self.sim.queue["101"] = running(limit="2-00:00:00")
        self.sim.time += 2 * HOUR
        self.watch("--limit", "1", "--estimate", "101=60", "101")
        self.assertEqual(self.row("101")[4:6], ["Later than estimated (was 09:00)", "Jan 17 08:00"])
        # A new estimate replaces the old one, and a watch without one keeps it.
        self.watch("--limit", "1", "--estimate", "101=1440", "101")
        self.watch("--limit", "1", "101")
        self.assertEqual(self.row("101")[4], "Jan 16 08:00")

    def test_an_estimate_needs_a_listed_job_once(self):
        for args in (("102=5",), ("101=0",), ("101=5", "--estimate", "101=6")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.watch("--estimate", *args, "101")

    def test_an_ended_job_leaves_at_its_check_and_a_requeued_job_waits_again(self):
        self.sim.queue = {"101": running(), "102": running(name="prep-d")}
        self.sim.at(3, lambda: self.sim.end("101", "FAILED", "1:0"))
        self.assertEqual(self.watch("101", "102")[0], "job 101: FAILED, exit 1:0")
        self.assertNotIn("101", self.section())
        self.assertIn("**1 running, 0 pending.**", self.section())
        self.sim.queue["101"] = pending(5 * MINUTE)
        self.watch("--limit", "1", "101", "102")
        self.assertEqual(self.row("101")[2], "Pending: Priority")
        self.sim.end("101")
        self.sim.end("102")
        self.watch("101", "102")
        self.assertEqual(self.section(), "No jobs reported.")
        self.assertEqual(list((self.folder() / "jobs").iterdir()), [])

    def test_an_array_has_one_row_with_its_counts(self):
        self.sim.queue = {"200_1": running(), "200_2": running(MINUTE), "200_3": pending()}
        self.watch("--limit", "1", "200")
        self.assertEqual(self.row("200")[2:6], ["Array: 2 running, 1 pending", "1 min", "Unknown", "8 h each"])
        self.sim.end("200_1")
        self.sim.time += HOUR
        self.watch("--limit", "1", "200")
        self.assertEqual(self.row("200")[2:4], ["Array: 1 running, 1 pending", "1 h 2 min"])

    def test_an_outage_keeps_the_row_with_its_earlier_check(self):
        self.sim.queue = {"101": running()}
        self.sim.at(2, lambda: (self.sim.sim / "ssh.err").write_text("Connection timed out\n"))
        self.watch("--limit", "20", "101")
        self.assertIn("Last check Jan 15 08:00.", self.section())
        (self.sim.sim / "ssh.err").unlink()
        self.sim.queue = {"7": running(name="dock-b")}
        self.watch("--limit", "1", "7", task="t14")
        self.assertIn("Last check Jan 15 08:21.", self.section())
        self.assertEqual(self.row("101")[2], "Running (checked Jan 15 08:00)")
        self.assertEqual(self.row("7")[2], "Running")

    def test_a_job_that_the_scheduler_lost_stays_as_unknown(self):
        self.sim.queue["101"] = running()
        self.watch("--limit", "1", "101")
        self.sim.queue.clear()
        self.assertEqual(self.watch("101")[0], "job 101: unknown to the scheduler")
        self.assertEqual(self.row("101")[:6], ["train-a (101)", "Cardinal", *["Unknown"] * 4])
        self.assertIn("1 unknown", self.section())

    def test_a_worker_replacement_keeps_one_row(self):
        self.sim.queue["101"] = running()
        self.watch("--limit", "1", "--estimate", "101=300", "101", state="shared")
        self.ok("task", "worker", "t12", *worker_args("new"))
        self.watch("--limit", "1", "--take-over", self.owner("t12"), "101", task="new", state="shared")
        self.assertIn(WORKER.format("new"), self.row("101")[6])
        self.assertEqual(self.row("101")[4], "13:00")

    def test_a_busy_lock_skips_an_update_and_the_next_check_makes_it(self):
        self.sim.queue["101"] = running()
        with open(self.folder() / ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.sim.at(3, lambda: fcntl.flock(lock, fcntl.LOCK_UN))
            self.watch("--limit", "1", "101")
            self.assertEqual(self.section(), "No jobs reported.")
            self.watch("--limit", "4", "101")
        self.assertIn("Last check Jan 15 08:05.", self.section())

    def test_the_last_check_waits_for_a_busy_lock(self):
        self.sim.queue["101"] = running()
        self.watch("--limit", "1", "101")
        self.sim.end("101")
        real, slept = self.sim.sleep, []
        with open(self.folder() / ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)

            def sleep(seconds):
                slept.append(seconds)
                fcntl.flock(lock, fcntl.LOCK_UN)
                real(seconds)
            self.sim.sleep = sleep
            self.watch("101")
        self.assertEqual((slept, self.section()), ([1], "No jobs reported."))

    def test_a_damaged_record_or_dashboard_stops_neither_side(self):
        self.sim.queue["101"] = running()
        self.watch("--limit", "1", "101")
        good = next((self.folder() / "jobs").iterdir())
        bad = json.loads(good.read_text())
        del bad["rows"][0]["since"]
        texts = ["{", "[]", json.dumps(bad)]
        for change in ({"counts": [1]}, {"checked": 1e30, "state": "unknown"}, {"checked": 10**18}, {"name": "\ud800"}):
            row = {**json.loads(good.read_text())["rows"][0], **change}
            texts.append(json.dumps({"owner": self.owner("t12"), "rows": [row]}))
        for text in texts:
            (self.folder() / "jobs" / "bad.json").write_text(text)
            self.ok("start")
            self.assertIn("train-a", self.section())
            self.assertIn("1 job record cannot be read.", self.section())
        (self.folder() / "dashboard.md").unlink()
        (self.folder() / "jobs" / "bad.json").unlink()
        self.assertIn("Still waiting", self.watch("--limit", "1", "101")[0])
        self.ok("start")
        self.assertIn("train-a", self.section())

    def test_a_record_that_cannot_be_written_does_not_end_the_watch(self):
        (self.folder() / "jobs").write_text("no folder")
        self.sim.queue["101"] = running()
        self.sim.at(3, lambda: self.sim.end("101"))
        self.assertEqual(self.watch("101")[0], "job 101: COMPLETED, exit 0:0")
        self.ok("start")
        self.assertEqual(self.section().strip(), "1 job record cannot be read.")

    def test_each_lead_shows_only_the_jobs_of_its_own_workers(self):
        other = self.tmp / "other"
        subprocess.run(["git", "worktree", "add", "-q", str(other)], cwd=self.repo, env=self.env, check=True,
                       capture_output=True)
        self.ok("init", "second", "--also", cwd=other)
        self.ok("task", "add", "x1", "Compute", cwd=other)
        self.ok("task", "start", "x1", *worker_args("x1"), cwd=other)
        self.sim.queue = {"101": running(), "9": running(name="remote-x")}
        self.watch("--limit", "1", "101")
        self.watch("--limit", "1", "9", task="x1")
        second = next((other / ".scratch").glob("*-lead-second")) / "dashboard.md"
        self.assertIn("train-a", self.section())
        self.assertNotIn("remote-x", self.section())
        self.assertIn("remote-x (9)", second.read_text())
        self.assertNotIn("train-a", second.read_text())

    def test_saves_of_the_lead_and_updates_of_a_watch_lose_nothing(self):
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from dev_skills_lib.lead import jobs\n"
                "for n in range(40):\n"
                "    row = dict(job='5', system='ascend', state='running', name='race', reason='', since=1, limit=None,\n"
                "               estimate=None, counts=None, checked=1000 + n)\n"
                "    jobs.publish(sys.argv[2], sys.argv[3], [row], True, lambda _: time.sleep(0.05))\n")
        watch = subprocess.Popen([sys.executable, "-c", code, str(watching.SCRIPT.parent), str(self.tmp / "race.json"),
                                  self.owner("t12")], cwd=self.tree, env=self.env)
        saves = 0
        while watch.poll() is None:
            self.ok("wait", f"Item {chr(97 + saves % 26)} {saves}")
            saves += 1
        self.assertEqual(watch.returncode, 0)
        self.assertGreater(saves, 1)
        self.assertEqual(len(json.loads((self.folder() / "state.json").read_text())["items"]), saves)
        self.assertIn(f"Decisions for you ({saves}):", self.text())
        self.assertIn("race (5)", self.section())

    def test_a_job_that_ended_or_was_resolved_does_not_come_back(self):
        self.sim.queue = {"101": running(), "102": running(name="prep-d")}
        self.sim.at(1, lambda: self.sim.end("101"))
        self.watch("101", "102")
        self.sim.history.clear()
        self.sim.queue.clear()
        self.assertEqual(self.watch("101", "102")[0], "job 102: unknown to the scheduler")
        self.assertIn("**0 running, 0 pending, 1 unknown.**", self.section())
        self.assertNotIn("train-a", self.section())
        self.watch("--resolved", "102", "101", "102")
        self.assertEqual(self.section(), "No jobs reported.")
        # A wrong answer about the job does not hide it.
        self.sim.queue["102"] = running(name="prep-d")
        self.watch("--limit", "1", "102")
        self.assertEqual(self.row("102")[2], "Running")
        with self.assertRaises(SystemExit):
            self.watch("--resolved", "9", "102")

    def test_a_missing_time_is_unknown(self):
        self.sim.queue = {"101": "RUNNING|None|N/A|N/A|UNLIMITED|a", "102": "PENDING|Priority|N/A|N/A|1:00:00|b"}
        self.watch("--limit", "1", "--estimate", "101=60", "101", "102")
        self.assertEqual(self.row("101")[3:6], ["Unknown"] * 3)
        self.assertEqual(self.row("102")[3:6], ["Unknown", "Unknown", "Not started"])
        (self.sim.sim / "qstat.out").write_text("Job Id: 1.pbs\n    Job_Name = run\n    job_state = R\n"
                                                "    Resource_List.walltime = 03:00:00\n")
        self.watch("--limit", "1", "--estimate", "1=60", "1", kind="pbs", host="polaris", state="pbs")
        self.assertEqual(self.row("run")[3:6], ["Unknown"] * 3)

    def test_text_of_a_site_cannot_change_the_page(self):
        self.sim.queue["101"] = running(name="a|b [x](http://e) <b>")
        self.watch("--limit", "1", "101")
        self.assertIn(r"a\|b \[x\](http://e) \<b\> (101)", self.section())

    def test_a_process_has_its_submitted_name_and_limit_and_never_waits(self):
        began = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(START))
        self.sim.command("ps", f"#!/bin/sh\necho '42 S {began}'\n")
        state = {"kind": "process", "host": "exx02", "checked": False, "system": "exx02",
                 "jobs": {"42": {"reported": {}, "name": "dock-b", "limit": 4 * HOUR}}}
        (self.tmp / "t12.json").write_text(json.dumps(state))
        self.sim.time += 42 * MINUTE
        self.watch("--limit", "1", "42", host="exx02", kind="process")
        self.assertEqual(self.row("42")[:6], ["dock-b (42)", "EXX02", "Running", "43 min", "Unknown", "12:00"])

    def test_pbs_gives_the_same_columns(self):
        day = time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(START))
        out = self.sim.sim / "qstat.out"
        out.write_text(f"Job Id: 1.pbs\n    Job_Name = run\n    job_state = R\n    ctime = {day}\n    stime = {day}\n"
                       "    Resource_List.walltime = 03:00:00\n\n"
                       f"Job Id: 2.pbs\n    Job_Name = next\n    job_state = Q\n    ctime = {day}\n"
                       "    comment = Not Running: no free nodes\n\n"
                       f"Job Id: 3[].pbs\n    job_state = B\n    array_state_count = Queued:3 Running:2 Exiting:0 \n")
        self.watch("--limit", "1", "--estimate", "1=60", "1", "2", "3[]", kind="pbs", host="polaris")
        self.assertEqual(self.row("run")[:6], ["run (1)", "Polaris", "Running", "1 min", "09:00", "11:00"])
        self.assertEqual(self.row("next")[2:6], ["Pending: Not Running: no free nodes", "1 min", "Unknown",
                                                 "Not started"])
        self.assertEqual(self.row("3")[2], "Array: 2 running, 3 pending")
