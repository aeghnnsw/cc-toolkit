"""Checks of the command line of t3_project_lead.py as a whole: the script as a process, the help of
task and decision, and the commands that take several arguments: one lock, one event for each
argument, and no change when one argument is refused.
"""

from __future__ import annotations

import json
import re
import unittest

from t3_project_lead_support import LEAD, LeadStateTestCase, NO_TIME, SCRIPT, WORKER, worker_args


class LeadCommandLineTests(LeadStateTestCase):
    def test_the_command_line_runs_as_a_process(self) -> None:
        # The other checks call main() in this process (#568). This one runs the script as a lead does,
        # and checks that each exit status and stream of the process matches the in-process call.
        for args in (("init", "demo"), ("task", "add", "a", "Title")):
            result = self.run_lead(*args, process=True)
            self.assertEqual((result.returncode, result.stderr), (0, ""), args)
        start = self.run_lead("start", process=True)
        self.assertEqual((start.returncode, start.stderr), (0, ""))
        self.assertEqual(start.stdout.splitlines()[0], f'Steps: "{SCRIPT}"')
        self.assertIn("\nOther tasks: 1 planned. Decisions: 0.", start.stdout)
        for args, code in ((("waiting",), 0), (("task", "start", "missing", WORKER.format(1)), 1),
                           (("merge",), 2)):
            with self.subTest(args=args):
                result = self.run_lead(*args, process=True)
                inside = self.run_lead(*args)
                self.assertEqual((result.returncode, inside.returncode), (code, code), result.stderr)
                self.assertEqual((result.stdout, result.stderr), (inside.stdout, inside.stderr))
                self.assertTrue(result.stderr if code else result.stdout)

    def test_several_arguments_change_under_one_lock(self) -> None:
        # done and the task state commands take one or more arguments, with one event each (#555).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("wait", "First?")
        self.ok("wait", "Second?")
        self.ok("wait", "Third?")
        self.assertEqual(self.ok("done", "1", "3").splitlines(), ["Item 1 is done. Item 3 is done."])
        self.assertEqual(self.ok("waiting").splitlines(), ["Decisions for you (1):", "- 2: Second?"])
        self.assertEqual([item["number"] for item in json.loads(self.state_text())["items"]], [2])
        self.assertEqual(self.ok("task", "pause", "a", "b").strip(), "a is paused. b is paused.")
        self.ok("task", "resume", "a", "b")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "start", "b", *worker_args("b"))
        self.assertEqual(self.ok("task", "verified", "a", "b", "--result", "a passed.", "--result", "b passed.",
                                 "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"b is verified. {NO_TIME} Unpin its worker {WORKER.format('b')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")
        self.ok("task", "start", "c", *worker_args("c"))
        self.ok("task", "verified", "c", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a", "b")
        self.assertEqual([self.task(name)["state"] for name in ("a", "b", "c")], ["settled", "settled", "verified"])
        changes = [(event["command"], event.get("task", event.get("item"))) for event in self.events()
                   if event["command"] in ("done", "task pause", "task resume", "task verified", "task settled")]
        self.assertEqual(changes, [("done", 1), ("done", 3), ("task pause", "a"), ("task pause", "b"),
                                   ("task resume", "a"), ("task resume", "b"), ("task verified", "a"),
                                   ("task verified", "b"), ("task verified", "c"), ("task settled", "a"),
                                   ("task settled", "b")])

    def test_a_refused_argument_of_several_changes_nothing(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args("b"))
        self.ok("wait", "First?")
        self.refused("done", "1", "9", reason="no waiting item 9")
        self.refused("task", "pause", "a", "missing", reason="no task named missing")
        self.refused("task", "pause", "a", "b", reason="b is running; task pause needs planned")
        self.refused("task", "verified", "b", "a", "--result", "b passed.", "--result", "a passed.",
                     "--decisions", "0", "--no-pr", reason="a is planned")
        self.refused("task", "settled", "b", "a", reason="b is running")
        self.assertEqual(self.task("a")["state"], "planned")

    def test_task_and_decision_help_list_each_action(self) -> None:
        # task -h printed only the word "action", so a lead guessed the actions (#613).
        for command, actions in (("task", LEAD.TASK_CHANGES), ("decision", LEAD.DECISION_CHANGES)):
            with self.subTest(command=command):
                result = self.run_lead(command, "-h")
                self.assertEqual(result.returncode, 0, result.stderr)
                for action in actions:
                    self.assertRegex(result.stdout, rf"\n    {re.escape(action)}\s+[a-z]")

    def test_each_change_appends_one_event(self) -> None:
        self.ok("init", "demo")
        self.ok("outcome", "Ship the cache.")
        self.ok("criteria", "Tests pass.")
        self.ok("task", "add", "a", "Task a")
        self.run_lead("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        self.ok("show")
        self.assertEqual([event["command"] for event in self.events()],
                         ["init", "outcome", "criteria", "task add"])


if __name__ == "__main__":
    unittest.main()
