"""The finish command: it closes the run when each ticket is done or stopped, and it cannot decide without GitHub."""

from __future__ import annotations

import unittest

from matt_automode_support import COMMAND, TICKET_BODY, StepScriptCase, issue


class AutomodeFinishTests(StepScriptCase):
    def test_finish_closes_the_run_after_phase_three(self):
        self.run_script("init", "demo")
        self.assertIn("finish needs the record of phase 1 grilling", self.refused("finish"))
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        self.assertIn("finish needs the record of phase 2 spec", self.refused("finish"))
        self.run_script("pass", "spec", "--issue", "10")
        self.assertIn("finish needs the record of phase 3 tickets", self.refused("finish"))
        self.run_script("pass", "tickets")
        self.issues[10] = issue(10, state="CLOSED", prs=((20, "MERGED"),))
        self.github()

        result = self.run_script("finish")

        self.assertTrue(self.state()["finished"])
        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: none. To start another run in this working tree, run: {COMMAND} init <slug>"])
        self.assertIn("No open automode run", self.run_script("status").stdout)
        self.assertIn("already holds a finished run", self.refused("init", "demo"))
        self.run_script("init", "second")

    def test_finish_needs_each_ticket_done_or_stopped(self):
        self.through_tickets(subs=(issue(11, TICKET_BODY), issue(12, TICKET_BODY)))
        self.issues[11] = issue(11, TICKET_BODY, state="CLOSED", prs=((20, "MERGED"),))
        self.github()

        reason = self.refused("finish")

        self.assertIn("finish needs each ticket done or stopped; open with no merged PR: #12", reason)
        self.assertIn(f"{COMMAND} ticket stop <N> --reason <text>", reason)
        self.assertFalse(self.state()["finished"])
        for text in (" ", "two\nlines"):
            with self.subTest(text=text):
                self.assertIn("the reason needs text on one line", self.refused("ticket", "stop", "12", "--reason", text))
        result = self.run_script("ticket", "stop", "12", "--reason", "needs a scope choice of the user")
        self.assertIn("Stopped ticket #12: needs a scope choice of the user", result.stdout)
        self.assertIn("Ticket #12: stopped at ", result.stdout)
        self.assertEqual(self.lines(result, "Next:"), [f"Next: Do the steps above, then run: {COMMAND} finish"])
        self.assertIn("ticket #12 is stopped", self.refused("ticket", "stop", "12", "--reason", "again"))

        result = self.run_script("finish")

        self.assertTrue(self.state()["finished"])
        self.assertEqual(self.lines(result, "Stopped ticket #12 at "), [
            f"Stopped ticket #12 at {self.state()['tickets'][1]['stop']['time']}: needs a scope choice of the user"])

    def test_finish_cannot_decide_without_github(self):
        self.through_tickets()
        self.github({"fail": "HTTP 502"})

        self.assertIn("finish cannot decide, because GitHub cannot be read", self.refused("finish"))
        self.assertFalse(self.state()["finished"])


if __name__ == "__main__":
    unittest.main()
