"""Checks of the views of t3_project_lead.py: the task lines of show, start, and report, the compact view
of start, the due lines, and the time of each task with its time waiting on the user.
"""

from __future__ import annotations

import datetime
import unittest
from unittest import mock

from t3_project_lead_support import (
    FINISH_LINE, LEAD, LONG_WORKER, LeadStateTestCase, UTC, WORKER, gh_issue, worker_args, words)

# The byte limit of the start output of a lead state with 10 running or pr-open tasks and 10 waiting items,
# after the lead steps were shown once.
START_BYTE_LIMIT = 6500
# The due line while each running or pr-open task waits on the user and no task can start (#706, #791).
NO_WAKE = ("Each running or pr-open task waits on the user, and no task can start: no worker wakes you until the "
           "user answers. Before you end the turn, run t3_project_lead.py plan for the next work of the outcome, "
           "such as an open issue with the ready-for-agent label, or the triage of an issue with the needs-triage "
           "label; read only its labels and title. When no work remains, report.")


class LeadViewTests(LeadStateTestCase):
    def ok_at(self, minute: int, *args: str) -> str:
        """Run a command at 10:00Z on 2026-12-02 plus `minute` minutes, as the script's clock gives it (#723)."""
        time = datetime.datetime(2026, 12, 2, 10, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=minute)
        with mock.patch("dev_skills_lib.lead.state.utc_now", return_value=time.strftime("%Y-%m-%dT%H:%M:%SZ")):
            return self.ok(*args)

    def test_a_view_adds_a_period_only_to_text_without_end_punctuation(self) -> None:
        self.ok("init", "demo")
        for name, title in (("a", "Fix the cache"), ("b", "Fix the cache."), ("c", "Is the cache fast?"),
                            ("d", "Ship it!")):
            self.ok("task", "add", name, title)
        self.ok("wait", "Approve the release", "--recommend", "Ship it")
        self.ok("wait", "Delete the backup files?", "--recommend", "Keep them!")
        self.ok("wait", "Rotate the key.", "--recommend", "Today.")
        view = self.ok("show")
        for line in ("- a (batch 1) planned: Fix the cache.", "- b (batch 1) planned: Fix the cache.",
                     "- c (batch 1) planned: Is the cache fast?", "- d (batch 1) planned: Ship it!",
                     "- 1: Approve the release.\n  Recommended: Ship it.",
                     "- 2: Delete the backup files?\n  Recommended: Keep them!",
                     "- 3: Rotate the key.\n  Recommended: Today."):
            with self.subTest(line=line):
                self.assertIn(line + "\n", view)

    def test_the_due_line_of_a_check_names_the_count_of_decisions(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "add", "chk", "Check a", "--kind", "check", "--of", "a")
        self.ok("task", "start", "chk", *worker_args("chk"))
        self.ok("task", "verified", "chk", "--result", "Passed.", "--decisions", "0", "--no-pr")
        # task verified refuses a running task with no recorded PR, so the line names both ways (#631).
        self.assertIn("- Check chk is verified: run task verified a --decisions <N> --result <line> when its verdict passes. "
                      "Record its PRs first with task pr and task merged, or add --no-pr when it makes no PR.",
                      words(self.ok("show")))
        self.ok("task", "pr", "a", "5")
        self.assertIn("- Check chk is verified: run task verified a --decisions <N> --result <line> when its verdict passes.\n",
                      self.ok("show"))

    def test_the_view_hides_settled_tasks_and_counts_closed_out_tasks(self) -> None:
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.merged_task("b", "6")
        # b waits on the user, so it stays verified until the close-out closes it out.
        self.ok("wait", "--task", "b", "--decisions", "1")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", *worker_args(9))
        self.publish_retro(6)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "c", "Task c", "--batch", "2")
        self.ok("task", "start", "c", *worker_args(3))
        view = self.ok("show")
        self.assertNotIn("- a (", view)
        self.assertNotIn("- b (", view)
        self.assertIn("Closed out, worker not settled: 1 task.", view)
        self.assertIn("- c (batch 2) running, 0 min, 0 min of it waiting on the user: Task c. Worker: "
                      f"[c thread]({WORKER.format(3)})\n", view)
        self.assertRegex(view, r"Now: " + UTC.pattern)

    def test_due_lines_name_the_next_mechanical_steps(self) -> None:
        self.ok("init", "demo")
        # A lead finishes only after the user named the work (#545).
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Title of a")
        self.ok("task", "start", "a", *worker_args("a"))
        # The worker waits on the user while it runs, as the answer step records.
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        view = self.ok("show")
        self.assertIn("- Batch 1: every task is verified; merged PRs #5. Run t3_project_lead.py "
                      "closeout.", view)
        self.assertIn("- Item 1: task a is verified. Run done 1, or keep it.", view)
        closeout = self.ok("closeout")
        self.assertIn("Workers: " + WORKER.format("a"), closeout)
        self.assertIn("Merged PRs in merge order: #5", closeout)
        self.assertIn(f"History: {self.folder() / 'events.jsonl'}", closeout)
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", *worker_args(9))
        self.publish_retro(5)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        view = self.ok("show")
        # Item 1 of a still waits, so its worker keeps its pin, and no due line settles it (#679).
        self.assertNotIn("Unpin and settle the worker of a,", view)
        self.assertIn(f"- Unpin and settle the worker of close-1, then run task settled close-1: "
                      f"[close-1 thread]({WORKER.format(9)})", view)
        self.ok("done", "1")
        self.assertIn(f"- Unpin and settle the worker of a, then run task settled a: [a thread]({WORKER.format('a')})",
                      self.ok("show"))
        self.ok("task", "settled", "a")
        self.ok("task", "settled", "close-1")
        self.assertIn(FINISH_LINE,
                      self.ok("show"))

    def test_a_state_without_an_outcome_names_the_discover_step(self) -> None:
        # A wake after the discovery worker reports leads to the discover step (#545).
        due = "- No outcome yet: run t3_project_lead.py discover."
        # After the report, only the user starts the work: no second discovery.
        done = ("- No outcome yet, and discover is verified: start no second discovery. Wait until the user "
                "names the work.")
        self.ok("init", "demo")
        self.assertIn(due, self.ok("start"))
        self.ok("task", "add", "discover", "Discover open work")
        self.ok("task", "start", "discover", *worker_args(1))
        self.assertIn(due, self.ok("show"))
        self.ok("task", "verified", "discover", "--result", "Passed.", "--decisions", "0", "--no-pr")
        view = self.ok("start")
        self.assertIn(done, view)
        self.assertNotIn(due, view)
        self.ok("task", "settled", "discover")
        # A settled discovery task does not finish a lead whose user has not named the work.
        view = self.ok("start")
        self.assertIn(done, view)
        self.assertNotIn("run t3_project_lead.py finish", view)
        self.ok("outcome", "Fix the audit themes.")
        view = self.ok("start")
        self.assertNotIn("No outcome yet", view)
        self.assertIn(FINISH_LINE, view)

    def test_show_tasks_lists_only_task_names_and_states_with_300_decisions(self) -> None:
        self.ok("init", "demo")
        self.assertEqual(self.ok("show", "--tasks"), "Tasks:\n- (none)\n")
        self.merged_task("past", "5")
        self.ok("task", "settled", "past")
        self.merged_task("done", "6")
        self.ok("task", "add", "next", "Planned task")
        self.ok("task", "add", "run", "Running task")
        self.ok("task", "start", "run", *worker_args("run"))
        folder = str(self.folder())
        state = LEAD.load(folder)
        state["decisions"] = [{"id": f"D{i}", "text": f"Decision {i}.", "added": "2026-12-02T10:00:00Z"}
                              for i in range(1, 301)]
        state["next_decision"] = 301
        LEAD.save(folder, state)

        self.assertEqual(self.ok("show", "--tasks").splitlines(),
                         ["Tasks:", "- past settled", "- done verified", "- next planned", "- run running"])
        self.assertIn("- D300 Decision 300.", self.ok("show"))
        self.assertIn("Decisions: 300.", self.ok("start"))

    def test_start_prints_a_compact_view_that_does_not_grow(self) -> None:
        # The start view keeps the running and pr-open tasks, the due lines, and the status line, and
        # counts the other tasks and the decisions on one line (#555).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "run", "Running task")
        self.ok("task", "start", "run", *worker_args("run"))
        self.ok("task", "add", "pr", "Task with a PR")
        self.ok("task", "start", "pr", *worker_args("pr"))
        self.ok("task", "pr", "pr", "4")
        self.ok("task", "add", "next", "Ready task", "--batch", "1")
        self.ok("wait", "Approve the release?")
        # The first start after init prints the fixed lead steps (#603); later ones print one line instead.
        self.ok("start")
        before = self.ok("start").splitlines()
        for index in range(10):
            self.merged_task(f"v{index}", str(10 + index))
            self.ok("decision", "add", f"Decision {index}.")
        after = self.ok("start").splitlines()
        self.assertEqual(len(after), len(before))
        view = "\n".join(after)
        # Each running or pr-open task is one compact line, without its title or worker link (#842).
        self.assertRegex(view, r"\n- run \(batch 1\) running, \d+ min, \d+ min of it waiting on the user\.\n")
        self.assertRegex(view, r"\n- pr \(batch 1\) pr-open, \d+ min, \d+ min of it waiting on the user\. PRs: #4 "
                               r"open\.\n")
        self.assertIn("\nOther tasks: 1 planned, 10 verified. Decisions: 10. Run show to list them.\n", view)
        self.assertIn("\n- next is ready to start: run t3_project_lead.py dispatch for it now.\n", view)
        self.assertEqual(after[-1], f"2 running · 0 blocked on you · 13 tasks · 1 decision for you · 1 new · [Dashboard]({self.folder()}/dashboard.md)")
        self.assertNotIn("Approve the release?", view)
        # A task line, not the bare name: the view also prints the random temporary path (#591).
        self.assertNotRegex(view, r"(?m)^- v\d \(")
        self.assertNotIn("Decision 0", view)
        # show still lists every task and decision.
        full = self.ok("show")
        for index in range(10):
            with self.subTest(index=index):
                self.assertIn(f"- v{index} (batch 1) verified, 0 min, 0 min of it waiting on the user: Title of "
                              f"v{index}.", full)
                self.assertIn(f"- D{index + 1} Decision {index}.", full)
        self.assertIn("- next (batch 1) planned: Ready task.", full)

    def test_the_status_line_counts_tasks_blocked_on_the_user_apart_from_decisions_for_the_user(self) -> None:
        # The status line read "3 running" while each of the three workers waited on the user (#1129). Its
        # labels "waiting on you" and "waiting" read alike, so a user took the items for waiting jobs (#1149).
        self.ok("init", "demo")
        for name in ("run", "item", "answer"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        self.ok("task", "pr", "item", "4")
        self.ok("wait", "--task", "item", "--decisions", "1", "--recommend", "approve the merge")
        self.ok("wait", "Answer in the worker thread", "--answer-in", worker_args("answer")[0])
        dashboard = f"[Dashboard]({self.folder()}/dashboard.md)"
        expected = f"1 running · 2 blocked on you · 3 tasks · 2 decisions for you · 2 new · {dashboard}"
        for command in ("report", "start"):
            with self.subTest(command=command):
                self.assertEqual(self.ok(command).splitlines()[-1], expected)

    def test_start_prints_compact_task_lines_and_dashboard_links_to_workers(self) -> None:
        # Each start printed each running task with its title and worker link, and a long lead session compacted
        # often (#842). start prints one compact line for each running or pr-open task, the dashboard gives the
        # worker links, and show keeps the full lines.
        self.fake_gh({900 + index: gh_issue(900 + index, f"Issue {900 + index}") for index in range(10)})
        self.ok("init", "demo")
        self.ok("outcome", "Ship each fix of the batch with CI green.")
        tasks = {}
        for index in range(10):
            name, link = f"fix-{index}", LONG_WORKER.format(index)
            # The last task checks the first one; each other odd task has an open PR.
            kind = ["--kind", "check", "--of", "fix-0"] if index == 9 else []
            self.ok("task", "add", name, f"Fix #{900 + index}: the lead script prints a short line for each "
                    "running task, and the report step prints the worker links of the running tasks.",
                    "--issue", str(900 + index), *kind)
            self.ok("task", "start", name, link, "--worktree", f"/wt/{name}",
                    "--branch", f"t3/fix-lead-output-{index}")
            task_state = "running"
            if index % 2 and not kind:
                self.ok("task", "pr", name, str(950 + index))
                task_state = "pr-open"
            tasks[name] = (link, task_state, index)
            self.ok("wait", "--task", name, "--decisions", "2",
                    "--recommend", f"approve the merge of the PR of {name} with its full head SHA")
        self.ok("start")
        # The lead's hook writes the stamp before each start call (#707), so its start prints no hook check.
        LEAD.write_hook_stamp(str(self.folder()))
        view = self.ok("start")
        lines = view.splitlines()
        # The size leaves out the two lines that hold the paths of this machine: the script and the lead folder.
        size = sum(len(line.encode()) + 1 for line in lines if not line.startswith(("Steps: ", "Lead state: ")))
        self.assertLessEqual(size, START_BYTE_LIMIT, view)
        self.assertIn("Running and pr-open tasks (dashboard links to workers):", lines)
        self.assertIn("- fix-0 (batch 1) running, 0 min, 0 min of it waiting on the user. Issues: #900. "
                      "Branch: t3/fix-lead-output-0.", lines)
        self.assertIn("- fix-1 (batch 1) pr-open, 0 min, 0 min of it waiting on the user. Issues: #901. "
                      "PRs: #951 open. Branch: t3/fix-lead-output-1.", lines)
        self.assertIn("- fix-9 (batch 1, check of fix-0) running, 0 min, 0 min of it waiting on the user. Issues: "
                      "#909. Branch: t3/fix-lead-output-9.", lines)
        report = self.ok("report")
        dashboard = (self.folder() / "dashboard.md").read_text().split("## Running")[1]
        full = self.ok("show")
        for name, (link, task_state, index) in tasks.items():
            with self.subTest(name=name):
                (line,) = [line for line in lines if line.startswith(f"- {name} (")]
                self.assertNotIn("t3-thread://", line)
                self.assertNotIn(link, report)
                self.assertIn(f"[{name} thread]({link})", dashboard)
                self.assertIn(f") {task_state}: Fix #{900 + index}", dashboard)
                self.assertIn(f" Branch: t3/fix-lead-output-{index}. Worker: [{name} thread]({link})\n", full)
        self.assertEqual(report.splitlines()[-1],
                         f"0 running · 10 blocked on you · 10 tasks · 10 decisions for you · 10 new · [Dashboard]({self.folder()}/dashboard.md)")

    def test_a_due_line_names_plan_while_each_worker_waits_on_the_user(self) -> None:
        # A lead ended its turn while each running worker waited on the user; no worker woke it (#706).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a state without an outcome")
        self.ok("outcome", "Ship it.")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        self.assertIn(f"- {NO_WAKE}", words(self.ok("start")))
        self.ok("task", "add", "b", "Task b")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a planned task")
        self.ok("task", "start", "b", *worker_args("b"))
        self.ok("task", "pr", "b", "5")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a pr-open task that does not wait")
        self.ok("wait", "Approve the live run with the exact commands.", "--answer-in", WORKER.format("b"))
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        self.ok("done", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a running task that does not wait")
        # An item of an earlier task does not hold a new task on its thread: that turn end wakes you. The item comes
        # after the reuse, because task start refuses a thread in which an item waits on the user (#868).
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "an item of the earlier task on the thread of c")

    def test_the_no_wake_line_counts_only_a_planned_task_that_can_start(self) -> None:
        # A planned task that waits for a running task, which waits on the user, cannot start, and no worker wakes the
        # lead (#791).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("task", "add", "b", "Task b", "--after", "a")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("start")))
        # A close-out task of a batch without a merged PR cannot start either.
        self.ok("task", "add", "close", "Close out batch 1", "--kind", "closeout", "--batch", "2")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        # A planned task that can start keeps the line off, as before.
        self.ok("task", "add", "c", "Task c")
        output = words(self.ok("show"))
        self.assertNotIn(NO_WAKE, output)
        self.assertIn("c is ready to start", output)

    def test_show_and_task_verified_give_the_time_of_each_task_and_its_wait(self) -> None:
        # A lead named a wrong cause for a task of 77 min that waited 50 min on the user (#723).
        self.ok_at(0, "init", "demo")
        self.ok_at(0, "task", "add", "a", "Task a")
        self.ok_at(0, "task", "add", "b", "Task b")
        self.ok_at(0, "task", "start", "a", *worker_args("a"))
        self.ok_at(0, "task", "start", "b", *worker_args("b"))
        self.ok_at(10, "wait", "Approve the run of b.", "--answer-in", WORKER.format("b"))
        self.ok_at(15, "done", "1")
        # Two items of a overlap from minute 30 to 50, and count once: from 20 to 70.
        self.ok_at(20, "wait", "--task", "a", "--decisions", "1")
        self.ok_at(30, "wait", "Approve the live runs of a.", "--answer-in", WORKER.format("a"))
        self.ok_at(50, "done", "2")
        self.ok_at(70, "done", "3")
        # An item of no task counts for none.
        self.ok_at(72, "wait", "Approve the release?")
        view = self.ok_at(77, "show")
        self.assertIn("\n- a (batch 1) running, 77 min, 50 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- b (batch 1) running, 77 min, 5 min of it waiting on the user: Task b.", view)
        self.assertIn("\n- a (batch 1) running, 77 min, 50 min of it waiting on the user.\n",
                      self.ok_at(77, "start"))
        self.ok_at(78, "task", "pr", "a", "9")
        self.ok_at(80, "task", "merged", "a", "9", "abcdef1")
        self.assertTrue(self.ok_at(85, "task", "verified", "a", "--result", "Passed.",
                                   "--decisions", "0").startswith(
            "a is verified. Time: 85 min, 50 min of it waiting on the user. Unpin its worker"))
        # The worker of a takes task c, in batch 2 after the merge. Its item counts for c, which runs now, and not
        # for a, which ended.
        self.ok_at(86, "task", "add", "c", "Task c")
        self.ok_at(86, "task", "start", "c", WORKER.format("a"))
        self.ok_at(88, "wait", "Approve the run of c.", "--answer-in", WORKER.format("a"))
        # An item that still waits counts until now.
        self.ok_at(90, "wait", "Approve the next run of b.", "--answer-in", WORKER.format("b"))
        view = self.ok_at(100, "show")
        self.assertIn("\n- a (batch 1) verified, 85 min, 50 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- b (batch 1) running, 100 min, 15 min of it waiting on the user: Task b.", view)
        self.assertIn("\n- c (batch 2) running, 14 min, 12 min of it waiting on the user: Task c.", view)

    def test_an_answer_in_item_counts_for_the_task_whose_worker_held_the_thread(self) -> None:
        # a replaces its worker, and d takes the old thread: an item in that thread waits for d only (#723).
        self.ok_at(0, "init", "demo")
        self.ok_at(0, "task", "add", "a", "Task a")
        self.ok_at(0, "task", "start", "a", *worker_args(1))
        self.ok_at(10, "task", "worker", "a", *worker_args(2))
        self.ok_at(20, "task", "add", "d", "Task d")
        self.ok_at(20, "task", "start", "d", *worker_args(1))
        self.ok_at(30, "wait", "Approve the run of d.", "--answer-in", WORKER.format(1))
        view = self.ok_at(60, "show")
        self.assertIn("\n- a (batch 1) running, 60 min, 0 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- d (batch 1) running, 40 min, 30 min of it waiting on the user: Task d.", view)


if __name__ == "__main__":
    unittest.main()
