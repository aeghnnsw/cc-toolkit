"""Checks of the task life cycle of t3_project_lead.py: the transitions and their refusals, UTC times,
the batches and their close-out tasks, --after and the tasks that are ready to start, the checks of
names and text, and pause, resume, and cancel.
"""

from __future__ import annotations

import datetime
import unittest

from t3_project_lead_support import LeadStateTestCase, NO_TIME, UTC, WORKER, gh_issue, worker_args


class TaskLifeCycleTests(LeadStateTestCase):
    def test_a_task_runs_its_life_cycle_with_utc_times(self) -> None:
        self.fake_gh({503: gh_issue(503, "Fix the lean-tests history check")})
        self.ok("init", "demo")
        self.ok("task", "add", "fix-503", "Fix the lean-tests history check", "--issue", "503")
        self.ok("task", "start", "fix-503", *worker_args(1), "--branch", "fix-503")
        self.ok("task", "pr", "fix-503", "540")
        self.ok("task", "pr", "fix-503", "541")
        self.ok("task", "merged", "fix-503", "540", "abcdef1")
        self.assertEqual(self.task("fix-503")["state"], "pr-open")
        self.ok("task", "merged", "fix-503", "541", "abcdef2")
        self.assertEqual(self.task("fix-503")["state"], "merged")
        self.ok("task", "verified", "fix-503", "--result", "Passed.", "--decisions", "0")
        # The lead settles the workers of a batch before its close-out (#820).
        self.ok("task", "settled", "fix-503")
        self.ok("task", "add", "closeout-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "closeout-1", *worker_args(2))
        self.publish_retro(541)
        output = self.ok("task", "verified", "closeout-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn("Batch 1 is closed out: no task.", output)
        self.ok("task", "settled", "closeout-1")
        events = self.events()
        self.assertEqual([event["command"] for event in events][:3], ["init", "task add", "task start"])
        self.assertEqual([event.get("to") for event in events if event.get("task") == "fix-503"],
                         ["planned", "running", "pr-open", "pr-open", "pr-open", "merged", "verified",
                          "settled"])
        now = datetime.datetime.now(datetime.timezone.utc)
        for event in events:
            self.assertRegex(event["time"], UTC)
            stamped = datetime.datetime.strptime(event["time"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc)
            self.assertLess(abs((now - stamped).total_seconds()), 120)

    def test_illegal_transitions_are_refused(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.refused("task", "pr", "a", "5", reason="a is planned; task pr needs running or pr-open")
        self.refused("task", "verified", "a", "--result", "Passed.", "--decisions", "0", reason="a is planned")
        self.refused("task", "resume", "a", reason="task resume needs paused")
        self.refused("task", "start", "a", "two words",
                     reason="the worker link must be the link that delegate_task returns, "
                            "t3-thread://v2/<environmentId>/<threadId>, or the Markdown link around it; got 'two "
                            "words'")
        self.ok("task", "start", "a", *worker_args(1))
        self.refused("task", "start", "a", WORKER.format(1), reason="a is running")
        self.ok("task", "pr", "a", "5")
        self.refused("task", "pr", "a", "5", reason="not a new positive PR number")
        self.refused("task", "verified", "a", "--result", "Passed.", "--decisions", "0",
                     reason="a has an open PR; verify it after task merged")
        self.refused("task", "merged", "a", "6", "abcdef1", reason="not an open PR of a")
        self.refused("task", "merged", "a", "5", "XYZ", reason="a commit is 7 to 40")
        self.refused("task", "settled", "a", reason="settle needs closed-out, cancelled, or verified")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        self.refused("task", "cancel", "a", reason="a is verified")
        self.refused("task", "verified", "missing", "--result", "Passed.",
                     "--decisions", "0", reason="no task named missing")

    def test_a_batch_with_a_merged_pr_settles_before_its_close_out(self) -> None:
        # The lead settles the workers of a done batch before its close-out (#820).
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.ok("task", "add", "b", "Task b", "--batch", "1")
        self.ok("task", "start", "b", *worker_args("b"))
        self.refused("task", "settled", "a", reason="batch 1 still has open tasks; settle a when they are verified")
        self.ok("task", "verified", "b", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a", "b")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")

    def test_a_batch_with_no_pr_settles_when_every_task_is_verified(self) -> None:
        calls = self.fake_gh({})
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "audit", "Audit the hooks")
        self.ok("task", "start", "research", *worker_args(1))
        self.ok("task", "verified", "research", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.refused("task", "settled", "research", reason="batch 1 still has open tasks")
        self.ok("task", "start", "audit", *worker_args(2))
        self.ok("task", "verified", "audit", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "research")
        self.assertIn("No batch needs a close-out.", self.ok("closeout"))
        self.assertFalse(calls.exists())

    def test_after_blocks_the_start_until_the_task_is_verified(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "impl", "Build the cache", "--after", "research")
        self.refused("task", "start", "impl", WORKER.format(2), reason="impl waits for research to be "
                                                                      "verified")
        self.ok("task", "start", "research", *worker_args(1))
        self.refused("task", "start", "impl", WORKER.format(2), reason="waits for research")
        self.ok("task", "verified", "research", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "start", "impl", *worker_args(2))

    def test_a_task_is_ready_when_the_task_that_it_waits_for_is_verified(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "add", "c", "Task c", "--after", "a")
        self.ok("task", "add", "d", "Task d", "--after", "c")
        view = self.ok("show")
        for name in ("a", "b"):
            self.assertIn(f"- {name} is ready to start: run t3_project_lead.py dispatch for it now.", view)
        self.assertNotIn("c is ready", view)
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "start", "b", *worker_args("b"))
        self.assertNotIn("is ready to start", self.ok("show"))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        # b of the same batch still runs: c is ready now, and d still waits for c.
        self.assertEqual(self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")
        view = self.ok("show")
        self.assertIn("- c is ready to start: run t3_project_lead.py dispatch for it now.", view)
        self.assertNotIn("d is ready", view)
        self.assertEqual(self.task("b")["state"], "running")
        self.ok("task", "start", "c", *worker_args("c"))
        self.assertNotIn("is ready to start", self.ok("show"))

    def test_a_ready_close_out_task_names_the_closeout_step(self) -> None:
        self.ok("init", "demo")
        # task add refuses a close-out for a batch with an open task (#644), so a planned close-out comes first.
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        line = "close-1 is ready to start: run t3_project_lead.py closeout for it now."
        self.assertEqual(self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"{line}")
        view = self.ok("show")
        self.assertIn(f"- {line}", view)
        self.assertNotIn("dispatch for it now", view)

    def test_a_close_out_starts_only_for_a_verified_batch_with_a_merged_pr(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.refused("task", "add", "close-again", "Second close-out", "--kind", "closeout",
                     reason="batch 1 already has a close-out task")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args(1))
        self.refused("task", "start", "close-1", WORKER.format(9), reason="batch 1 still has tasks")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.refused("task", "start", "close-1", WORKER.format(9), reason="batch 1 has no merged PR")
        self.merged_task("b", "7")
        self.ok("task", "start", "close-1", *worker_args(9))
        self.publish_retro(7)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.refused("task", "add", "late", "Late task", "--batch", "1",
                     reason="the close-out of batch 1 has started; use --batch 2")
        self.refused("task", "add", "far", "Far task", "--batch", "3", reason="the batch must be from 1 to 2")
        self.ok("task", "add", "next", "Next task", "--batch", "2")

    def test_a_task_opens_its_next_pr_after_one_merges(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "tickets", "Two matt-automode tickets")
        self.ok("task", "start", "tickets", *worker_args(1))
        self.ok("task", "pr", "tickets", "11")
        self.ok("task", "merged", "tickets", "11", "abcdef1")
        self.assertEqual(self.task("tickets")["state"], "merged")
        self.ok("task", "pr", "tickets", "12")
        self.assertEqual(self.task("tickets")["state"], "pr-open")
        self.refused("task", "verified", "tickets", "--result", "Passed.",
                     "--decisions", "0", reason="tickets has an open PR")
        self.ok("task", "merged", "tickets", "12", "abcdef2")
        self.ok("task", "verified", "tickets", "--result", "Passed.", "--decisions", "0")

    def test_a_cancelled_task_does_not_release_a_task_after_it(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "impl", "Build the cache", "--after", "research")
        self.ok("task", "cancel", "research")
        self.ok("task", "settled", "research")
        self.refused("task", "start", "impl", WORKER.format(2), reason="impl waits for research")
        self.assertNotIn("impl is ready", self.ok("show"))

    def test_no_task_joins_a_batch_whose_close_out_has_started(self) -> None:
        self.ok("init", "demo")
        self.merged_task("w", "5")
        self.ok("task", "settled", "w")
        self.ok("task", "add", "co", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "co", *worker_args(9))
        self.refused("task", "add", "late", "Late task", "--batch", "1",
                     reason="the close-out of batch 1 has started; use --batch 2")
        self.assertIn("Task late added to batch 2.", self.ok("task", "add", "late", "Late task"))
        self.publish_retro(5)
        self.ok("task", "verified", "co", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "co")

    def test_a_cancelled_close_out_lets_the_batch_add_another(self) -> None:
        self.ok("init", "demo")
        self.merged_task("w", "5")
        # w waits on the user, so it stays verified, and the close-out closes it out.
        self.ok("wait", "--task", "w", "--decisions", "1")
        self.ok("task", "add", "co", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "cancel", "co")
        self.ok("task", "settled", "co")
        self.ok("task", "add", "co-2", "Close out batch 1 again", "--kind", "closeout", "--batch", "1")
        self.ok("task", "start", "co-2", *worker_args(9))
        self.publish_retro(5)
        self.ok("task", "verified", "co-2", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertEqual(self.task("w")["state"], "closed-out")

    def test_names_and_text_are_checked(self) -> None:
        self.ok("init", "demo")
        self.refused("task", "add", "Fix", "Title", reason="a task name has lowercase letters")
        self.refused("task", "add", "a" * 25, "Title", reason="at most 24 characters")
        self.refused("task", "add", "a", "x" * 201, reason="the title has 201 characters; the limit is 200")
        self.refused("decision", "add", "x" * 201, reason="the limit is 200")
        self.refused("wait", "x" * 201, reason="the limit is 200")
        self.refused("outcome", "x" * 201, reason="the limit is 200")
        self.ok("task", "add", "a", "x" * 200)
        self.refused("task", "add", "a", "Title", reason="a task named a already exists")
        self.refused("task", "add", "c", "Check", "--kind", "check", reason="a check task needs --of")
        self.refused("task", "add", "c", "Check", "--of", "a", reason="only a check task takes --of")
        self.refused("task", "add", "c", "Check", "--after", "missing", reason="no task named missing")

    def test_pause_resume_and_cancel(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "pause", "a")
        paused = "- Paused: a. Run task resume <name>... to plan them again, or task cancel <name>."
        # start gives only the count, so that its output does not grow with the paused tasks (#707); show names
        # them.
        self.assertIn("- Paused: 1 task; show --open lists it. Run task resume <name>... to plan them again, or task "
                      "cancel <name>.", self.ok("start"))
        view = self.ok("show")
        self.assertIn("- a (batch 1) paused: Task a.", view)
        self.assertIn(paused, view)
        self.ok("task", "add", "p", "Task p")
        self.ok("task", "pause", "p")
        self.assertIn("- Paused: 2 tasks; show --open lists them. Run task resume", self.ok("start"))
        self.assertIn("- Paused: a, p. Run task resume", self.ok("show"))
        self.ok("task", "cancel", "p", "--jobs", "none")
        self.ok("task", "settled", "p")
        self.refused("task", "start", "a", WORKER.format(1), reason="a is paused")
        self.ok("task", "resume", "a")
        self.assertNotIn(paused, self.ok("show"))
        self.assertIn("It has no worker: run task settled a.", self.ok("task", "cancel", "a", "--jobs", "none"))
        self.assertEqual(self.task("a")["state"], "cancelled")
        self.assertIn("- a has no worker: run task settled a.", self.ok("show"))
        self.ok("task", "settled", "a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args(2))
        self.ok("task", "cancel", "b", "--jobs", "none")
        self.assertIn(f"- Unpin and settle the worker of b, then run task settled b: [b thread]({WORKER.format(2)})",
                      self.ok("show"))
        self.ok("task", "settled", "b")

    def test_a_task_with_a_worker_needs_the_state_of_its_compute_jobs_before_a_cancel(self) -> None:
        self.ok("init", "cancel-jobs")
        for name, jobs in (("a", "none"), ("b", "moved"), ("c", "stopped")):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
            self.refused("task", "cancel", name, reason="none when its worker has no open compute jobs, moved after "
                                                        "another worker became their job owner, or stopped after they "
                                                        "were stopped")
            self.assertEqual(self.task(name)["state"], "running")
            self.assertFalse(self.task(name).get("cancelled"))
            self.ok("task", "cancel", name, "--jobs", jobs)
            self.assertEqual(self.task(name)["state"], "cancelled")
            self.assertEqual(self.events()[-1]["jobs"], jobs)

    def test_a_work_task_joins_a_new_batch_after_a_merge(self) -> None:
        # A batch stops growing when its first PR merges (#560).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "pr", "a", "5")
        self.assertIn("Task b added to batch 1.", self.ok("task", "add", "b", "Task b"))
        self.ok("task", "merged", "a", "5", "abcdef1")
        # Check and close-out tasks keep the highest batch.
        self.assertIn("Task k added to batch 1.", self.ok("task", "add", "k", "Check a", "--kind", "check",
                                                         "--of", "a"))
        # --batch with the highest batch, which has a merged PR, still adds to it.
        self.assertIn("Task d added to batch 1.", self.ok("task", "add", "d", "Task d", "--batch", "1"))
        self.assertIn("Task c added to batch 2.", self.ok("task", "add", "c", "Task c"))
        self.assertEqual(self.task("c")["batch"], 2)
        # Batch 2 has no merged PR, so the next work task joins it.
        self.assertIn("Task e added to batch 2.", self.ok("task", "add", "e", "Task e"))

    def test_task_add_refuses_a_close_out_for_a_batch_with_an_open_task(self) -> None:
        # task start refused the close-out after the lead had started its worker (#644).
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.ok("task", "add", "b", "Task b", "--batch", "1")
        self.ok("task", "start", "b", *worker_args("b"))
        self.refused("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1",
                     reason="batch 1 still has tasks that are not verified or cancelled")
        self.ok("task", "cancel", "b", "--jobs", "none")
        self.ok("task", "settled", "a", "b")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1")


if __name__ == "__main__":
    unittest.main()
