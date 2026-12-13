"""Checks of a failed thread start in t3_project_lead.py: task start-failed, the idle workers that take
the next tasks, the window in which a new thread can still fail, and the checks of start-failed and of
a reused worker.
"""

from __future__ import annotations

import datetime
import json
import unittest

from t3_project_lead_support import LeadStateTestCase, WORKER, worker_args, words


class FailedStartTests(LeadStateTestCase):
    def test_a_failed_thread_start_sends_the_next_task_to_an_idle_worker(self) -> None:
        # Eight new threads timed out while they started, and four tasks stalled 35 to 50 minutes (#602).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        idle, failed = WORKER.format("done"), WORKER.format("a1")
        self.ok("task", "add", "done", "Finished task")
        self.ok("task", "start", "done", idle, "--worktree", "/wt/t3-done")
        self.ok("task", "verified", "done", "--result", "Passed.", "--decisions", "0", "--no-pr")
        for name in ("a", "b", "cause"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", "a", failed, "--worktree", "/wt/t3-a1")
        output = words(self.ok("task", "start-failed", "a"))
        task = self.task("a")
        self.assertEqual((task["state"], task["worker"], task["started"], task["worktrees"]),
                         ("planned", None, None, ["/wt/t3-a1"]))
        # The line prints each thread as a Markdown link that T3 opens (#669).
        line = (f"A thread start failed for a, first at {self.events()[-1]['time']}; failed threads: "
                f"[a thread]({failed}). Start no new thread until the cause is fixed. Give each next task to an idle "
                "worker: t3_thread_send to its thread with freshContext true and the brief, then task start <name> "
                f"<its link>. Ask an idle worker to find the cause. Idle workers: [idle worker 1]({idle}). After the "
                "fix, a new thread closes this line once T3's start limit of 10 minutes passes without a failure.")
        self.assertEqual(output, f"a: the thread start failed, and a is planned. {line}")
        self.assertIn(f"- {line}", words(self.ok("start")))
        self.assertIn(line, words(self.ok("dispatch")))
        # A thread that failed before task start has no link.
        self.ok("task", "start-failed", "b")
        self.assertIn("A thread start failed for a, b, first at ", words(self.ok("start")))
        # The idle worker takes the task in its own worktree; the record stays open.
        self.assertEqual(self.ok("task", "start", "cause", idle).strip(),
                         "cause is running. Pin its worker with t3_thread_organize.")
        self.assertEqual(self.task("cause")["worktrees"], ["/wt/t3-done"])
        self.assertIn("Idle workers: none: tell the user, and add the cause with wait.", words(self.ok("start")))
        self.refused("task", "start", "a", idle, reason=f"{idle} is the worker of cause, which is running")
        # A new thread closes the record only after T3's start limit, because T3 shows a failure only then.
        output = words(self.ok("task", "start", "a", WORKER.format("a2"), "--worktree", "/wt/t3-a2"))
        recorded = self.events()[-1]["time"]
        end = (datetime.datetime.strptime(recorded, "%Y-%m-%dT%H:%M:%SZ")
               + datetime.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIn(f"The failed thread start stays open until {end}: if the new thread of a fails before then, "
                      "run task start-failed a.", output)
        self.assertTrue(self.events()[-1]["start_trial"])
        self.assertEqual(self.task("a")["worktrees"], ["/wt/t3-a1", "/wt/t3-a2"])
        self.assertIn(f"The new thread of a, recorded at {recorded}, closes this line at {end} unless it fails to "
                      "start; start no other new thread.", words(self.ok("start")))
        # A second new thread in the window keeps the first one's end.
        self.ok("task", "add", "c", "Task c")
        self.assertIn(f"stays open until {end}: if the new thread of a fails", words(
            self.ok("task", "start", "c", *worker_args("c1"))))
        self.age_start_trial(minutes=11)
        for step in ("start", "dispatch"):
            with self.subTest(step=step):
                self.assertNotIn("A thread start failed", self.ok(step))
        # A later failure starts a new record, without the failures of the closed one.
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start-failed", "d")
        view = words(self.ok("start"))
        self.assertIn("A thread start failed for d, first at ", view)
        self.assertIn("After the fix, a new thread closes this line", view)

    def test_a_new_thread_that_fails_in_its_window_keeps_the_record_open(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start-failed", "a")
        self.ok("task", "start", "b", *worker_args("b1"))
        self.ok("task", "start-failed", "b")
        self.assertNotIn("start_trial", json.loads(self.state_text()))
        self.assertIn("A thread start failed for a, b, first at ", words(self.ok("start")))

    def test_an_open_failed_start_keeps_the_idle_workers_unsettled(self) -> None:
        # The lead gives the next task to an idle worker, so no due line settles one (#602).
        self.ok("init", "demo")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", *worker_args("d"))
        self.ok("task", "verified", "d", "--result", "Passed.", "--decisions", "0", "--no-pr")
        settle = f"- Unpin and settle the worker of d, then run task settled d: [d thread]({WORKER.format('d')})"
        self.assertIn(settle, self.ok("start"))
        self.ok("task", "add", "a", "Task a", "--batch", "2")
        self.ok("task", "start-failed", "a")
        view = self.ok("start")
        self.assertNotIn(settle, view)
        self.assertIn(f"Idle workers: [idle worker 1]({WORKER.format('d')}).", words(view))

    def test_task_start_failed_and_a_reused_worker_are_checked(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", "a", *worker_args(1))
        self.ok("task", "pr", "a", "5")
        self.refused("task", "start-failed", "a", reason="a is pr-open; task start-failed needs planned or running")
        self.ok("task", "start", "b", *worker_args(2))
        self.refused("task", "start-failed", "b", WORKER.format(3),
                     reason=f"b runs on {WORKER.format(2)}, not on {WORKER.format(3)}")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.refused("task", "start", "c", WORKER.format(1),
                     reason=f"{WORKER.format(1)} is the worker of a, which is merged")
        self.ok("task", "add", "e", "Task e", "--batch", "2")
        self.ok("task", "start", "e", *worker_args(4))
        self.ok("task", "verified", "e", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "e")
        self.refused("task", "start", "c", WORKER.format(4),
                     reason=f"{WORKER.format(4)} is the settled worker of e; never reuse a settled worker")
        # A replacement worker from the flag step is a new thread too.
        self.ok("task", "start-failed", "c")
        self.assertIn("The failed thread start stays open until ",
                      self.ok("task", "worker", "b", *worker_args(5)))
        self.assertEqual(json.loads(self.state_text())["start_trial"]["thread"], WORKER.format(5))


if __name__ == "__main__":
    unittest.main()
