"""Checks of the timing of the user rules: a step prints its rules before its text on each run, and no saved rule
changes its timing or disappears without the user.
"""

from __future__ import annotations

import json
import unittest

from t3_project_lead_support import LEAD, LeadStateTestCase, OTHER, worker_args

PROVIDER = "Prefer the second provider for reviews."
BRANCH = "Name the worker's branch."
NOT_READ = "User rules: not read"


class LeadRuleTests(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")

    def rule(self, when: str, text: str) -> None:
        self.ok("rule", "add", text, "--when", when)

    def assert_before(self, output: str, *parts: str) -> None:
        places = [output.find(part) for part in parts]
        self.assertNotIn(-1, places, f"{parts}\n{output}")
        self.assertEqual(places, sorted(places))

    def test_each_step_prints_its_rules_before_its_text_on_each_run(self) -> None:
        for step in LEAD.STEPS:
            self.rule(step, f"The rule of the {step} step.")
        texts = LEAD.read_steps()
        for step in LEAD.STEPS:
            for run in (1, 2):
                with self.subTest(step=step, run=run):
                    first = texts[step].splitlines()[0]
                    self.assert_before(self.ok(step, *(["--steps"] if step == "start" else [])),
                                       f"The rule of the {step} step.", first)
        self.assertNotIn("The rule of the verify step.", self.ok("closeout"))
        routine = self.ok("start")
        self.assertEqual(routine.count("The rule of"), 1)
        self.assert_before(routine, "The rule of the start step.", "Lead steps: shown once")

    def test_the_rules_of_a_worker_start_print_before_each_choice_and_each_dispatch(self) -> None:
        target = {"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5"}
        self.ok("tiers", "set", json.dumps([[target]]))
        self.rule("dispatch", PROVIDER)
        self.rule("task-start", BRANCH)
        for name in ("a", "b"):
            with self.subTest(task=name):
                self.ok("task", "add", name, f"Task {name}")
                self.assert_before(self.ok("dispatch"), f"- Rule R1: {PROVIDER}",
                                   f"- Rule R2 (saved for task start): {BRANCH}", "\nStart each planned task")
                choice = self.run_lead("tiers", "choose", "--task", name)
                self.assertEqual(json.loads(choice.stdout), target)
                self.assert_before(choice.stderr, PROVIDER, BRANCH)
                # A rule that an older script saved for the task start still prints there.
                started = self.ok("task", "start", name, *worker_args(name))
                self.assertIn(f"\nRule R2: {BRANCH}", started)
                self.assertNotIn(PROVIDER, started)
        for step in ("flag", "closeout"):
            with self.subTest(step=step):
                self.assert_before(self.ok(step), PROVIDER, BRANCH, LEAD.read_steps()[step].splitlines()[0])

    def test_a_decision_rule_prints_at_each_step_that_adds_a_waiting_item(self) -> None:
        self.rule("ask", "Recommend one option.")
        for step in ("ask", "plan", "answer", "flag", "verify", "closeout"):
            with self.subTest(step=step):
                self.assert_before(self.ok(step), "Recommend one option.", LEAD.read_steps()[step].splitlines()[0])

    def test_a_merge_rule_prints_where_the_next_pr_of_a_merge_order_is_due(self) -> None:
        self.rule("pr", "Merge only with green checks.")
        for name, number in (("a", "5"), ("b", "6")):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
            self.ok("task", "pr", name, number, "--package", "core")
        self.assertIn("\n- Rule R1: Merge only with green checks.", self.ok("start"))
        self.assertIn("\nRule R1: Merge only with green checks.", self.ok("task", "merged", "a", "5", "abcdef1"))
        self.assertNotIn("Rule R1", self.ok("task", "merged", "b", "6", "abcdef2"))
        self.assertNotIn("Rule R1", self.ok("start"))

    def test_a_cleanup_rule_prints_before_each_settle_line(self) -> None:
        self.rule("closeout", "Ask before a worktree goes.")
        rule, settle = "- Rule R1: Ask before a worktree goes.", "- Unpin and settle the worker of a"
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.assertNotIn(rule, self.ok("start"))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        verified = self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        for output in (verified, self.ok("start"), self.ok("due", "settle"), self.ok("due")):
            self.assert_before(output, rule, settle)
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args("b"))
        self.assertIn(rule[2:], self.ok("task", "cancel", "b", "--jobs", "none"))

    def test_rule_move_keeps_the_id_and_is_the_only_change_of_a_timing(self) -> None:
        self.rule("start", "Ask before each cleanup.")
        self.assertIn("- Rule R1: Ask before each cleanup.", self.ok("start"))
        self.assertEqual(self.ok("rule", "move", "R1", "--when", "closeout").strip(),
                         "Rule R1 moved from start to closeout.")
        self.assertEqual({key: value for key, value in self.events()[-1].items() if key != "time"},
                         {"command": "rule move", "rule": "R1", "from": "start", "to": "closeout"})
        self.assertNotIn("Ask before each cleanup.", self.ok("start"))
        self.assertIn("- Rule R1: Ask before each cleanup.", self.ok("closeout"))
        self.refused("rule", "move", "R7", "--when", "plan", reason="no rule R7")
        self.refused("rule", "move", "R1", "--when", "plan", reason="cannot change this lead state", thread=OTHER)
        self.assertNotEqual(self.run_lead("rule", "move", "R1", "--when", "later").returncode, 0)

    def test_a_rule_with_an_unknown_timing_prints_at_each_start(self) -> None:
        for text in ("From a later script.", "Without a timing."):
            self.rule("start", text)
        path = self.folder() / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["rules"][0]["when"] = "deploy"
        del state["rules"][1]["when"]
        path.write_text(json.dumps(state), encoding="utf-8")
        for _ in range(2):
            output = self.ok("start")
            self.assertIn('- Rule R1 (unknown timing "deploy"): From a later script.\n', output)
            self.assertIn("- Rule R2 (unknown timing null): Without a timing.\n", output)
        view = self.ok("show")
        self.assertIn('- R1 (unknown timing "deploy") From a later script.\n'
                      "- R2 (unknown timing null) Without a timing.\n", view)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["rules"], state["rules"])
        history = (self.folder() / "history.md").read_text(encoding="utf-8")
        self.assertIn("From a later script.", history)
        self.assertIn("Without a timing.", history)

    def test_a_damaged_rule_stops_no_step_and_shows_at_start(self) -> None:
        path = self.folder() / "state.json"
        clean = json.loads(path.read_text(encoding="utf-8"))
        for rules in (None, "text", ["text"], [{"id": "R1", "when": "plan"}], [{"text": "No ID.", "when": 7}]):
            with self.subTest(rules=rules):
                path.write_text(json.dumps({**clean, "rules": rules}), encoding="utf-8")
                for step in LEAD.STEPS:
                    self.assertIn(LEAD.read_steps()[step].splitlines()[0],
                                  self.ok(step, *(["--steps"] if step == "start" else [])))
                shown = self.ok("plan") + self.ok("start") + self.ok("show", "--rules")
                self.assertIn("Damaged rule, tell the user: ", shown)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["rules"], rules)
        path.write_text(json.dumps({**clean, "rules": None}), encoding="utf-8")
        self.refused("rule", "add", "New rule.", "--when", "plan", reason="the saved user rules are damaged")

    def test_a_step_says_when_it_cannot_read_the_rules(self) -> None:
        self.assertNotIn("User rules", self.ok("plan"))
        (self.folder() / "state.json").write_text("{", encoding="utf-8")
        for step in ("plan", "dispatch", "verify"):
            with self.subTest(step=step):
                output = self.ok(step)
                self.assert_before(output, NOT_READ, LEAD.read_steps()[step].splitlines()[0])


if __name__ == "__main__":
    unittest.main()
