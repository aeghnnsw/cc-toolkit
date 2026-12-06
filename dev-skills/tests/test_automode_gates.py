"""The merge-permit gate: ticket permit checks the PR of a reviewed ticket, stores its permit, and prints the
merge command, and the Next: line names the review record, the permit, then the merge. gate_tree gives
the work tree that status checks."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

from matt_automode_support import COMMAND, SCRIPTS, StepScriptCase


def run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    """Return a check run as GitHub gives it in a check rollup."""
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def checks(state: str, *nodes: dict) -> dict:
    """Return the check rollup of a commit: its state and its checks."""
    return {"state": state, "contexts": {"nodes": list(nodes) or ([run("tests")] if state == "SUCCESS" else [])}}


class AutomodeGatesTests(StepScriptCase):
    def reviewed(self) -> str:
        """Start ticket #10, commit a change, and pass its phase 5 review; return the reviewed head."""
        head = self.started()
        self.run_script("pass", "review", "10", "--head", head, "--record", str(self.review_record(head)))
        return head

    def pull(self, head: str, **changes) -> dict:
        """Return PR #30 of ticket #10 at head, as GitHub gives it to the merge permit, with changes."""
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"
        pull = {"number": 30, "state": "OPEN", "body": "Closes #10", "headRefOid": head,
                "reviews": {"totalCount": 1, "nodes": [{"body": record, "commit": {"oid": head}}]},
                "commits": {"nodes": [{"commit": {"oid": head, "statusCheckRollup": checks("SUCCESS")}}]}}
        return {**pull, **changes}

    def test_ticket_permit_stores_a_permit_and_prints_the_merge_command(self):
        head = self.reviewed()
        self.pulls[30] = self.pull(head, body="Part of O/R#10.")
        self.github()

        result = self.run_script("ticket", "permit", "10", "--pr", "30")

        self.assertIn(f"PASS: merge permit for PR #30 at {head} (ticket #10).", result.stdout)
        self.assertIn(f"Merge in a call of its own: gh pr merge 30 --match-head-commit {head} --squash",
                      result.stdout)
        permit = self.state()["permits"][0]
        self.assertEqual((permit["ticket"], permit["pr"], permit["head"], permit["command"]),
                         (10, 30, head, f"gh pr merge 30 --match-head-commit {head} --squash"))
        self.assertIn(f"merge permit for PR #30 at {head}", self.run_script("status").stdout)
        self.methods = {"squashMergeAllowed": True, "mergeCommitAllowed": True, "rebaseMergeAllowed": False}
        self.github()
        self.assertIn(f"gh pr merge 30 --match-head-commit {head}, with the merge method that the repository "
                      "requires (--squash or --merge)", self.run_script("ticket", "permit", "10", "--pr", "30").stdout)

    def test_ticket_permit_needs_ticket_start_and_the_phase_five_record(self):
        self.through_tickets()
        self.assertIn("ticket permit needs a ticket in progress; ticket #10 is planned",
                      self.refused("ticket", "permit", "10", "--pr", "30"))
        head = self.started_after_tickets()
        self.pulls[30] = self.pull(head)
        self.github()

        reason = self.refused("ticket", "permit", "10", "--pr", "30")

        self.assertIn("ticket permit needs the phase 5 review record of #10", reason)
        self.assertIn(f"{COMMAND} pass review 10 --head", reason)
        self.assertNotIn("permits", self.state())

    def test_ticket_permit_refuses_each_merge_gate_that_fails(self):
        head = self.reviewed()
        other = "1" * 40
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"

        def last(rollup: dict | None, oid: str = head) -> dict:
            return {"nodes": [{"commit": {"oid": oid, "statusCheckRollup": rollup}}]}

        def reviews(*nodes: tuple[str, str]) -> dict:
            return {"totalCount": len(nodes), "nodes": [{"body": body, "commit": {"oid": oid}} for body, oid in nodes]}

        cases = (
            ({"state": "CLOSED"}, "PR #30 is closed; a merge permit needs an open PR"),
            ({"state": "MERGED"}, "PR #30 is merged"),
            ({"body": "Fixes #100 and #1"}, "the body of PR #30 does not name the ticket #10"),
            ({"body": "Part of other/repo#10."}, "the body of PR #30 does not name the ticket #10"),
            ({"body": "See https://github.com/other/repo/issues/1#10"}, "does not name the ticket #10"),
            ({"body": "line&#10;break, x#10, #10a"}, "does not name the ticket #10"),
            ({"commits": last(checks("SUCCESS"), other)}, f"the last commit of PR #30 is not its head {head}"),
            ({"commits": last(checks("PENDING", run("tests", "IN_PROGRESS", None)))},
             f"a check of the head {head} is pending (PENDING): tests"),
            ({"commits": last(checks("EXPECTED"))}, "is pending (EXPECTED): GitHub names no check"),
            ({"commits": last(checks("FAILURE", run("lint", conclusion="FAILURE")))}, "failed (FAILURE): lint"),
            ({"commits": last(checks("UNKNOWN"))}, "cannot decide: GitHub gives the check state UNKNOWN"),
            ({"reviews": reviews()}, f"no review of PR #30 at the head {head} names"),
            ({"reviews": reviews((record, other))}, f"no review of PR #30 at the head {head} names"),
            ({"reviews": reviews((f"- Comparison commit: {self.head}\n- Head: {head[:7]}\n", head))},
             f"names the comparison commit {self.head} and the reviewed head {head} by full SHA"),
            ({"headRefOid": None}, "cannot decide"),
        )
        for changes, text in cases:
            with self.subTest(text=text):
                self.pulls[30] = self.pull(head, **changes)
                self.github()
                self.assertIn(text, self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertIn("PR #31 does not exist in o/r", self.refused("ticket", "permit", "10", "--pr", "31"))
        self.github({"fail": "HTTP 502"})
        self.assertIn("cannot decide", self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertNotIn("permits", self.state())

    def test_the_next_line_names_the_phase_five_record_then_the_permit_then_the_merge(self):
        head = self.started()
        self.assertEqual(self.lines(self.run_script("status"), "Next:"), [
            f"Next: Do the steps above for #10. After the full review and its fix, run: {COMMAND} pass review 10 "
            "--head <reviewed head SHA> --record <review record file>"])
        self.run_script("pass", "review", "10", "--head", head, "--record", str(self.review_record(head)))
        self.assertEqual(self.lines(self.run_script("status"), "Next:"), [
            "Next: Open the PR of #10, wait for each check of its head, and post the phase 5 review record for that "
            f"head; then run: {COMMAND} ticket permit 10 --pr <PR>"])
        self.pulls[30] = self.pull(head)
        self.github()

        result = self.run_script("ticket", "permit", "10", "--pr", "30")

        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: Merge in a call of its own: gh pr merge 30 --match-head-commit {head} --squash; then run: "
            f"{COMMAND} status"])
        self.run_script("ticket", "stop", "10", "--reason", "a scope choice of the user")
        self.assertEqual(self.lines(self.run_script("status"), "Next:"),
                         [f"Next: Do the steps above, then run: {COMMAND} finish"])

    def test_ticket_permit_refuses_a_head_that_changes_the_gate_settings_file(self):
        head = self.reviewed()
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"
        settings = self.repo / ".dev-skills" / "automode-gates.json"
        settings.parent.mkdir()
        settings.write_text('{"permit": "enforce"}\n')
        self.git("add", ".dev-skills")
        self.git("commit", "-q", "-m", "settings")
        added = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", added)
        self.git("mv", ".dev-skills/automode-gates.json", ".dev-skills/automode-gates.off")
        self.git("commit", "-q", "-m", "rename")
        renamed = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", self.head)
        for name, pr_head, master in (("added", added, self.head), ("renamed", renamed, added)):
            with self.subTest(name=name):
                self.git("update-ref", "refs/remotes/origin/master", master)
                self.pulls[30] = self.pull(pr_head, reviews={"totalCount": 1, "nodes": [
                    {"body": record + f"- Head: {pr_head}\n", "commit": {"oid": pr_head}}]})
                self.github()

                reason = self.refused("ticket", "permit", "10", "--pr", "30")

                self.assertIn("PR #30 changes the gate settings file .dev-skills/automode-gates.json", reason)
                self.assertIn("leave this merge to the user", reason)
        self.pulls[30] = self.pull("2" * 40, reviews={"totalCount": 1, "nodes": [
            {"body": record, "commit": {"oid": "2" * 40}}]})
        self.github()
        self.assertIn("cannot decide", self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertNotIn("permits", self.state())


class GateTreeTests(unittest.TestCase):
    def test_a_ticket_that_github_reports_as_done_is_not_checked(self):
        sys.path.insert(0, str(SCRIPTS))
        from dev_skills_lib.automode import gates, state as automode_state

        with tempfile.TemporaryDirectory() as tree:
            state = {"tickets": [{"number": 5, "state": automode_state.IMPLEMENTING, "worktree": tree}]}

            self.assertEqual(gates.gate_tree(state, None), tree)
            self.assertEqual(gates.gate_tree(state, {5: {"state": "closed", "merged": False}}),
                             os.getcwd())


if __name__ == "__main__":
    unittest.main()
