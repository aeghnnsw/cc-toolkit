"""The GitHub reads of status: the spec and each ticket as GitHub reports them at each call, and no decision
when GitHub cannot be read."""

from __future__ import annotations

import unittest

from matt_automode_support import COMMAND, REPO, TICKET_BODY, StepScriptCase, issue


class AutomodeGithubTests(StepScriptCase):
    def test_replay_678_and_704_status_gives_the_position_after_a_summary(self):
        """#678: a continuation searched 6 calls for its review record; #704: a worker lost its next step."""
        self.through_tickets(subs=(issue(11, TICKET_BODY), issue(12, TICKET_BODY)))
        start = self.run_script("ticket", "start", "11")
        self.assertIn(f"PASS: ticket #11 can start coding; all 5 checks passed. Comparison commit: {self.head}.",
                      start.stdout)

        result = self.run_script("status")

        out = result.stdout
        self.assertIn(f"evidence {self.folder.resolve() / '01_research.md'})", out)
        self.assertIn("Phase 2 spec: passed at ", out)
        self.assertIn(f"in {self.repo.resolve()}, comparison commit {self.head}; GitHub: open, no merged PR", out)
        self.assertIn("Ticket #12: planned; GitHub: open, no merged PR", out)
        self.assertEqual(self.lines(result, "Current:")[0][:len("Current: phases 4 to 6 for ticket #11")],
                         "Current: phases 4 to 6 for ticket #11")
        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: Do the steps above for #11. After the full review and its fix, run: {COMMAND} pass review 11 "
            "--head <reviewed head SHA> --record <review record file>"])
        self.assertIn("ticket #11 is implementing since", self.refused("ticket", "start", "11"))

        self.issues[11] = issue(11, TICKET_BODY, state="CLOSED", prs=((20, "MERGED"),))
        self.github()
        result = self.run_script("status")
        self.assertIn("Ticket #11: implementing", result.stdout)
        self.assertIn("GitHub: closed, merged PR #20", result.stdout)
        self.assertEqual(self.lines(result, "Next:"), [f"Next: run: {COMMAND} ticket start 12"])

        self.issues[12] = issue(12, TICKET_BODY, prs=((22, "MERGED"),))
        self.github()
        self.assertEqual(self.lines(self.run_script("status"), "Next:"),
                         [f"Next: Do the steps above, then run: {COMMAND} finish"])

    def test_status_reads_the_spec_from_github_at_each_call(self):
        self.through_tickets()
        self.assertIn("Phase 2 spec: passed at ", self.run_script("status").stdout)
        self.assertIn("(attested; #10; GitHub: open, ready-for-agent label)", self.run_script("status").stdout)
        self.issues[10] = issue(10, state="CLOSED", labels=())
        self.github()

        result = self.run_script("status")

        self.assertIn("(attested; #10; GitHub: closed, no ready-for-agent label)", result.stdout)
        self.assertIn("Ticket #10: planned; GitHub: closed, no merged PR", result.stdout)

    def test_status_cannot_decide_without_github(self):
        self.through_tickets()
        self.github({"fail": "gh: network down"})

        result = self.run_script("status")

        self.assertIn("Phase 1 grilling: passed at ", result.stdout)
        self.assertIn("Ticket #10: planned; GitHub: cannot read (gh api graphql failed: gh: network down)",
                      result.stdout)
        self.assertEqual(self.lines(result, "Next:"), [
            "Next: cannot decide, because GitHub cannot be read: gh api graphql failed: gh: network down. "
            f"Fix gh, then run: {COMMAND} status"])
        self.assertIn("cannot decide", self.refused("pass", "tickets"))
        self.github({"graphql": {"nameWithOwner": REPO, "issues": {"10": {"number": 10}}}})
        result = self.run_script("status")
        self.assertIn("GitHub: cannot read (gh gave an answer without the field 'closedByPullRequestsReferences')",
                      result.stdout)
        self.assertIn("Next: cannot decide", result.stdout)


if __name__ == "__main__":
    unittest.main()
