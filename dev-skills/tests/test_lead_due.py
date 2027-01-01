"""Checks of the due lines of t3_project_lead.py with many due actions: start groups each long kind, and the due
command gives every line with its link. Also the ready work that start names on an idle turn, and the scoped lookups.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from t3_project_lead_support import LEAD, LeadStateTestCase, WORKER, gh_issue, worker_args

WAITS = ("- Each running or pr-open task waits on the user, and no task can start: no worker wakes you until the user "
         "answers. ")
NO_WORKER = "- No worker runs, and no task can start. "
NONE_READY = ("No open ready-for-agent issue lacks a task or waiting item (checked now). When the outcome still needs a "
              "task, run t3_project_lead.py plan; else report.")
UNKNOWN = ("Ready work is unknown, because its lookup failed. Check with list_issues and the label ready-for-agent "
           "before you say that no work remains. Run t3_project_lead.py plan for work in scope.")


class LeadDueTests(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("start")

    def edit(self, change) -> None:
        folder = str(self.folder())
        state = LEAD.load(folder)
        change(state)
        LEAD.save(folder, state)

    def done_tasks(self, count: int, state: str = "verified", batch: int = 1) -> list[str]:
        """Add finished tasks with a worker, as an old state holds them."""
        names = [f"old-{batch}-{index}" for index in range(1, count + 1)]
        self.edit(lambda data: data["tasks"].extend(
            {"name": name, "title": f"Title of {name}", "batch": batch, "after": [], "kind": "work", "of": None,
             "issues": [], "scientific": False, "state": state, "worker": WORKER.format(name), "branch": None,
             "prs": [], "changed": "2026-12-02T10:00:00Z", "verified_order": order, "result": "Passed."}
            for order, name in enumerate(names, 1)))
        return names

    def ready_gh(self, ready, triage=()) -> Path:
        return self.fake_gh({"list": triage if isinstance(triage, dict) else list(triage), "ready": ready})

    def calls(self, log: Path) -> list[list[str]]:
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def test_start_groups_many_settles_and_due_gives_each_one(self) -> None:
        names = self.done_tasks(3)
        few = self.ok("start")
        for name in names:
            self.assertIn(f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                          f"[{name} thread]({WORKER.format(name)})\n", few)
        names += self.done_tasks(20, state="closed-out", batch=2)
        output = self.ok("start")
        self.assertIn("- 23 settles are due: old-1-1, old-1-2, old-1-3, old-2-1, old-2-2 and 18 more. When no current "
                      "work waits, run t3_project_lead.py due settle and do what its lines say.\n", output)
        self.assertNotIn("Unpin and settle the worker of", output)
        self.assertNotIn("t3-thread://", output)
        seen, start = [], 1
        while start <= 23:
            page = self.ok("due", "settle", "--from", str(start)).splitlines()
            lines = [line for line in page if line.startswith("- ")]
            self.assertLessEqual(len(lines), 10)
            self.assertEqual(page[0], f"Due settle: 23. Lines {start} to {start + len(lines) - 1}:")
            seen += lines
            start += len(lines)
            self.assertEqual(f"due settle --from {start}" in page[-1], start <= 23)
        self.assertEqual(seen, [f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                                f"[{name} thread]({WORKER.format(name)})" for name in names])
        # The user's view and the full view still have each worker and each line.
        history = (self.folder() / "history.md").read_text(encoding="utf-8")
        view = self.ok("show")
        for name in names:
            self.assertIn(WORKER.format(name), history)
            self.assertIn(f"run task settled {name}: ", view)

    def test_the_start_view_does_not_grow_with_old_due_actions(self) -> None:
        self.done_tasks(10)
        before = self.ok("start")
        self.done_tasks(190, batch=2)
        after = self.ok("start")
        self.assertEqual(len(after.splitlines()), len(before.splitlines()))
        self.assertLess(len(after) - len(before), 50)

    def test_each_kind_of_due_line_is_counted_and_reachable(self) -> None:
        self.done_tasks(6)
        for index in range(1, 7):
            self.ok("task", "add", f"ready-{index}", f"Task {index}", "--batch", "2")
        for index in range(1, 7):
            self.ok("wait", f"Question {index}?")

        def finish(state):
            for index, item in enumerate(state["items"], 1):
                item["task"] = f"old-1-{index}"
        self.edit(finish)
        output = self.ok("start")
        self.assertIn("- 6 tasks are ready to start: ready-1, ready-2, ready-3, ready-4, ready-5 and 1 more. Run "
                      "t3_project_lead.py dispatch before each one; due ready names the step of each.\n", output)
        self.assertIn("- 6 checks of waiting items are due: 1, 2, 3, 4, 5 and 1 more. Run t3_project_lead.py due item "
                      "for the step of each.\n", output)
        self.assertIn("- ready-6 is ready to start: run t3_project_lead.py dispatch for it now.\n",
                      self.ok("due", "ready"))
        self.assertIn("- Item 6: task old-1-6 is verified. Run done 6, or keep it.\n", self.ok("due", "item"))
        everything = self.ok("due")
        self.assertIn("Due: 12. Lines 1 to 10:\n", everything)
        self.assertIn("Run t3_project_lead.py due pr and due issues for what GitHub shows.", everything)
        self.assertEqual(self.ok("due", "settle"), "Due settle: none.\n")
        self.assertNotEqual(self.run_lead("due", "other").returncode, 0)
        self.assertNotEqual(self.run_lead("due", "--from", "0").returncode, 0)

    def test_start_counts_the_unchanged_typed_items_and_due_gives_each_link(self) -> None:
        for index in range(1, 10):
            self.ok("wait", f"Step {index}", "--answer-in", WORKER.format(f"w{index}"))
        self.ok("report", "--record")
        self.assertIn("- For unchanged items answered in a worker thread (1, 2, 3, 4, 5 and 4 more: run "
                      "t3_project_lead.py due item), run waiting <number> for the link. Run done <number> when that "
                      "worker resumes.\n", self.ok("start"))
        due = self.ok("due", "item")
        for index in range(1, 10):
            self.assertIn(f"- Item {index} waits for the user's answer in [worker thread]({WORKER.format(f'w{index}')})",
                          due)

    def test_start_groups_many_open_retries_and_due_gives_each_one(self) -> None:
        for index in range(1, 7):
            self.ok("task", "add", f"r{index}", f"Task {index}")
            self.ok("task", "start", f"r{index}", *worker_args(f"r{index}"))
        self.edit(lambda state: [task.update(retry={"action": "replace"}) for task in state["tasks"]])
        output = self.ok("start")
        self.assertIn("- 6 runs failed with a provider error and have an open retry: r1, r2, r3, r4, r5 and 1 more. Run "
                      "t3_project_lead.py due retry for the step of each.\n", output)
        self.assertNotIn("needs another worker", output)
        self.assertIn("- r6 needs another worker: run task retry r6.\n", self.ok("due", "retry"))

    def test_start_groups_many_unrecorded_prs_and_due_gives_each_one(self) -> None:
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"), "--branch", "feat-a")
        prs = [{"number": number, "state": "OPEN", "headRefName": "feat-a", "mergedAt": None, "mergeCommit": None,
                "isCrossRepository": False} for number in range(21, 27)]
        self.fake_gh({"prs": {"feat-a": prs}})
        output = self.ok("start")
        self.assertIn("- 6 PRs on GitHub differ from the lead state: #21, #22, #23, #24, #25 and 1 more. Run "
                      "t3_project_lead.py due pr for the step of each.\n", output)
        self.assertIn("- PR #26 of a is open on GitHub, and the lead state does not record it: run task pr a 26",
                      self.ok("due", "pr"))
        self.fake_gh({"prs": {"feat-a": {"error": "HTTP 502"}}})
        self.assertEqual(self.run_lead("due", "pr").returncode, 1)

    def test_a_verification_groups_the_settles_of_a_large_batch(self) -> None:
        self.done_tasks(8)
        self.ok("task", "add", "last", "Last task", "--batch", "1")
        self.ok("task", "start", "last", *worker_args("last"))
        self.ok("task", "pr", "last", "5")
        self.ok("task", "merged", "last", "5", "abcdef1")
        output = self.ok("task", "verified", "last", "--result", "Passed.", "--decisions", "0")
        self.assertIn("\n- 9 settles are due: ", output)
        self.assertNotIn("Unpin and settle the worker of", output)
        self.assertIn("\n- 8 settles are due: ", self.ok("task", "settled", "last"))

    def test_a_failed_start_names_three_idle_workers_and_due_names_all(self) -> None:
        names = self.done_tasks(12)
        self.ok("task", "add", "a", "Task a", "--batch", "2")
        output = self.ok("task", "start-failed", "a")
        self.assertIn(f"[idle worker 3]({WORKER.format(names[2])}) and 9 more: run t3_project_lead.py due workers.",
                      output)
        self.assertNotIn("idle worker 4", output)
        pages = self.ok("due", "workers") + self.ok("due", "workers", "--from", "11")
        for number, name in enumerate(names, 1):
            self.assertIn(f"- [idle worker {number}]({WORKER.format(name)})\n", pages)

    def test_an_idle_start_names_the_ready_issues(self) -> None:
        issues = [gh_issue(number, f"Issue {number}") for number in range(11, 19)]
        issues[1]["title"] = "x" * 200
        issues[2]["title"] = 'Two\nlines \x1b[31m"'
        log = self.ready_gh(issues)
        log.unlink()  # The start of setUp was idle.
        self.ok("task", "add", "a", "Fix #11")
        self.ok("task", "start", "a", *worker_args("a"))
        self.assertNotIn("ready-for-agent", self.ok("start"), "a running worker wakes the lead")
        self.assertNotIn("ready-for-agent", log.read_text(encoding="utf-8"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        output = self.ok("start")
        self.assertIn(WAITS + "Open ready-for-agent issues that no unfinished task or waiting item names (7): "
                      f'#12 "{"x" * 79}…"; #13 "Two lines [31m\'"; #14 "Issue 14"; #15 "Issue 15"; #16 "Issue 16" and 2 '
                      "more: run t3_project_lead.py due issues. For each one in scope of the outcome, run "
                      "t3_project_lead.py plan before you end the turn. When the outcome still needs other work, plan "
                      "it too. Else report.\n", output)
        self.assertEqual(self.calls(log)[-1], ["issue", "list", "--label", "ready-for-agent", "--state", "open",
                                               "--json", "number,title,url", "--limit", "1000"])
        self.assertIn('- #18 (ready-for-agent): "Issue 18". When it is in scope, plan it with --issue 18.\n',
                      self.ok("due", "issues"))
        before = self.calls(log)
        self.assertIn(WAITS + "Run t3_project_lead.py start to look up the ready work.", self.ok("show"))
        self.assertEqual(self.calls(log), before, "show looked up issues")
        self.ok("task", "add", "b", "Task b")
        self.assertNotIn("ready-for-agent", self.ok("start"), "a task can start")

    def test_an_idle_start_says_when_no_ready_issue_is_open(self) -> None:
        self.assertIn(NO_WORKER + NONE_READY, self.ok("start"))
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertIn(WAITS + NONE_READY, self.ok("start"))

    def test_an_idle_start_says_when_the_ready_work_is_unknown(self) -> None:
        for ready in ({"error": "HTTP 502"}, "no JSON", [{"number": 1}]):
            with self.subTest(ready=ready):
                self.ready_gh(ready)
                output = self.ok("start")
                self.assertIn("\nGitHub lookup failed: ", output)
                self.assertIn(NO_WORKER + UNKNOWN, output)
                self.assertNotIn("checked now", output)
                self.assertTrue(output.splitlines()[-1].startswith("0 running"))
        # One failed call of the turn is enough: the second lookup would wait for the same timeout.
        log = self.ready_gh([], triage={"error": "HTTP 502"})
        log.unlink()
        self.assertIn(NO_WORKER + UNKNOWN, self.ok("start"))
        self.assertEqual(len(self.calls(log)), 1)
        result = self.run_lead("due", "issues")
        self.assertEqual(result.returncode, 1)
        self.assertIn("HTTP 502", result.stderr)

    def test_start_shortens_a_long_triage_list_and_due_names_each_issue(self) -> None:
        self.ready_gh([], triage=[{"number": number, "url": f"https://github.com/o/r/issues/{number}"}
                                  for number in range(1, 31)])
        self.assertIn("names: #1 #2 #3 #4 #5 and 25 more: run t3_project_lead.py due issues. Plan a read-only triage "
                      "task with --issue for each, or add a wait item that names each issue.\n", self.ok("start"))
        pages = "".join(self.ok("due", "issues", "--from", str(start)) for start in (1, 11, 21))
        for number in range(1, 31):
            self.assertIn(f"- #{number} (needs-triage): plan a read-only triage task with --issue {number}, or add a "
                          "wait item that names it.\n", pages)

    def test_the_scoped_lookups_give_the_details_that_start_leaves_out(self) -> None:
        self.done_tasks(30)
        self.ok("task", "add", "run", "Running task", "--batch", "2")
        self.ok("task", "start", "run", *worker_args("run"))
        self.ok("task", "add", "next", "Next task", "--after", "run", "--batch", "2")
        self.ok("task", "add", "later", "Paused task", "--batch", "2")
        self.ok("task", "pause", "later")
        for index in range(1, 26):
            self.ok("decision", "add", f"Decision {index}.")
        self.ok("rule", "add", "Name the branch.", "--when", "task-start")
        self.ok("wait", "First question?", "--link", WORKER.format("old-1-1"), "--recommend", "Yes")
        self.ok("wait", "Second question?")
        output = self.ok("start")
        self.assertIn("Running and pr-open tasks (show --task NAME gives the worker link):\n", output)
        self.assertIn("Decisions: 25. Rules: 1. Look up details with show --open, show --task NAME, show --decisions, "
                      "show --rules, or waiting NUMBER.\n", output)
        self.assertEqual(self.ok("show", "--open").splitlines(), [
            "Unfinished tasks:", "- run (batch 2) running: Running task.",
            "- next (batch 2) planned: Next task. After: run.", "- later (batch 2) paused: Paused task.",
            "Finished tasks: 30. show --tasks names each one."])
        named = self.ok("show", "--task", "run", "old-1-7")
        self.assertIn(f"Worker: [run thread]({WORKER.format('run')})\n", named)
        self.assertIn(f"Worker: [old-1-7 thread]({WORKER.format('old-1-7')})\n", named)
        self.refused("show", "--task", "none", reason="no task named none")
        decisions = self.ok("show", "--decisions").splitlines()
        self.assertEqual(decisions[0], "Decisions, the latest 20 of 25 (show --decisions D1 gives an older one):")
        self.assertEqual(decisions[1:], [f"- D{index} Decision {index}." for index in range(6, 26)])
        self.assertEqual(self.ok("show", "--decisions", "D2"), "Decisions:\n- D2 Decision 2.\n")
        self.refused("show", "--decisions", "D99", reason="no decision D99")
        self.assertEqual(self.ok("show", "--rules"),
                         "Rules (rule move <id> --when <step> changes a timing, only after the user agrees):\n"
                         "- R1 (at task start) Name the branch.\n")
        self.assertEqual(self.ok("waiting", "1"), f"- 1: First question? [thread]({WORKER.format('old-1-1')})\n"
                                                  "  Recommended: Yes.\n")
        self.refused("waiting", "7", reason="no waiting item 7")
        self.assertNotEqual(self.run_lead("show", "--open", "--rules").returncode, 0)


if __name__ == "__main__":
    unittest.main()
