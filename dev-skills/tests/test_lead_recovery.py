"""Checks of the recovery of the step in progress: the lead state keeps the steps that the owner printed, start
prints them again after a context summary or a takeover, and an accepted report ends them.
"""

from __future__ import annotations

import json
import os
import unittest

from t3_project_lead_support import LEAD, LeadStateTestCase, OTHER, worker_args

AGAIN = "Run start --steps when your context does not hold their text."


class LeadRecoveryTests(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("start")
        self.texts = {name: LEAD.with_relay_path(text).strip() for name, text in LEAD.read_steps().items()}

    def chain(self, *args: str, thread: str) -> list[str]:
        """Return the steps whose full text `start` prints."""
        output = self.ok("start", *args, thread=thread)
        return [name for name in LEAD.STEPS[1:] if self.texts[name] in output]

    def test_start_steps_prints_the_step_in_progress_with_its_rules(self) -> None:
        self.ok("rule", "add", "Prefer the second provider.", "--when", "dispatch")
        for step in ("plan", "dispatch", "brief"):
            self.ok(step)
        short = self.ok("start")
        self.assertIn(f"\nSteps in progress: plan, dispatch, brief. {AGAIN}\n", short)
        self.assertNotIn(self.texts["dispatch"], short)
        output = self.ok("start", "--steps")
        places = [output.find(part) for part in (
            "Do only these lead actions yourself:", "\nSteps in progress: plan, dispatch, brief. Their text follows.",
            self.texts["plan"], "- Rule R1: Prefer the second provider.", self.texts["dispatch"],
            "This project has no job limits.", self.texts["brief"], "\nLead state: demo, ")]
        self.assertNotIn(-1, places)
        self.assertEqual(places, sorted(places))
        self.assertTrue(output.splitlines()[-1].endswith("/dashboard.md)"))
        # The owner can read it again: nothing ends the steps but another step or an accepted report.
        self.assertEqual(self.chain("--steps", thread="thread-lead"), ["plan", "dispatch", "brief"])

    def test_a_step_replaces_the_steps_in_progress_and_a_part_of_a_step_joins_them(self) -> None:
        for step, steps in (("plan", "plan"), ("dispatch", "plan, dispatch"), ("brief", "plan, dispatch, brief"),
                            ("dispatch", "plan, dispatch"), ("verify", "verify"), ("ask", "verify, ask"),
                            ("dispatch", "verify, ask, dispatch"), ("closeout", "closeout")):
            self.ok(step)
            with self.subTest(step=step, steps=steps):
                self.assertIn(f"in progress: {steps}. ", self.ok("start"))
        self.ok("report")
        self.assertNotIn("in progress", self.ok("start"), "the report follows each start")
        self.assertEqual(self.chain("--steps", thread="thread-lead"), ["report"])

    def test_a_takeover_prints_the_step_in_progress_once(self) -> None:
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("verify")
        before = self.state_text()
        # Another thread records no step and gets none.
        self.ok("plan", thread=OTHER)
        self.assertEqual(self.state_text(), before)
        self.assertEqual(self.chain("--steps", thread=OTHER), [])
        self.ok("takeover", thread=OTHER)
        self.assertEqual(self.chain(thread=OTHER), ["verify"])
        self.assertEqual(self.chain(thread=OTHER), [])
        self.assertIn(f"Steps in progress: verify. {AGAIN}", self.ok("start", thread=OTHER))

    def test_an_accepted_report_ends_the_steps_in_progress(self) -> None:
        self.ok("plan")
        self.ok("report", "--record")
        self.assertNotIn("step_chain", self.state_text())
        self.assertNotIn("in progress", self.ok("start"))

    def test_an_older_or_damaged_record_stops_no_step(self) -> None:
        self.assertNotIn("step_chain", self.state_text())
        path = self.folder() / "state.json"
        for value in ("plan", ["plan", "deploy"], [1], {"steps": []}, []):
            with self.subTest(value=value):
                state = json.loads(path.read_text(encoding="utf-8"))
                state["step_chain"] = value
                path.write_text(json.dumps(state), encoding="utf-8")
                self.assertNotIn("in progress: deploy", self.ok("start", "--steps"))
                self.ok("dispatch")
                self.assertIn("dispatch. ", self.ok("start"))

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root writes every folder")
    def test_a_failed_record_stops_no_step(self) -> None:
        self.ok("start")
        self.folder().chmod(0o500)
        self.addCleanup(self.folder().chmod, 0o700)
        self.assertIn(self.texts["verify"], self.ok("verify"))


if __name__ == "__main__":
    unittest.main()
