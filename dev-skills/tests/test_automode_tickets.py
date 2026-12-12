"""The tickets of phases 4 to 6: ticket start and its checks, pass review and its evidence, and ticket start of a
stopped ticket."""

from __future__ import annotations

import unittest

from matt_automode_support import COMMAND, TICKET_BODY, StepScriptCase, issue


class AutomodeTicketsTests(StepScriptCase):
    def test_replay_722_and_409_ticket_start_keeps_the_phase_order(self):
        """#722: tracked edits before the spec and the ticket; #409: the next ticket on an unmerged branch."""
        self.run_script("init", "demo")
        (self.repo / "a.py").write_text("a = 2\n")
        calls = self.gh_calls()

        reason = self.refused("ticket", "start", "10")

        self.assertIn("ticket start needs the record of phase 1 grilling", reason)
        self.assertEqual(self.gh_calls(), calls)
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        self.run_script("pass", "spec", "--issue", "10")
        self.assertIn("needs the record of phase 3 tickets", self.refused("ticket", "start", "10"))
        self.run_script("pass", "tickets")

        result = self.run_script("ticket", "start", "10", code=1)
        self.assertIn("FAIL worktree: tracked files differ from HEAD: a.py", result.stdout)
        self.assertIn("1 of 4 checks failed", result.stderr)

        self.git("commit", "-q", "-am", "early work")
        result = self.run_script("ticket", "start", "10", code=1)
        self.assertIn("FAIL commits: HEAD has 1 commit that origin/master lacks", result.stdout)
        following = result.stderr.splitlines()[-1]
        self.assertIn("When the worktree or commits line fails, run git fetch origin and git merge-base HEAD <ref>",
                      following)
        self.assertIn(f"as a patch in {self.folder.resolve()}.", following)
        self.assertIn("run git apply --3way <patch>", following)
        self.assertTrue(following.endswith(f"Then run: {COMMAND} ticket start 10"), following)
        self.assertNotIn("of the skill says", result.stderr)
        self.assertEqual(self.state()["tickets"], [{"number": 10, "state": "planned"}])

    def test_ticket_start_ignores_the_parent_section_of_the_spec(self):
        self.through_tickets()
        self.issues[10] = issue(10, "## Parent\n\nPR #1857 (spec #1851, issue #1817)\n")
        self.github()

        self.run_script("ticket", "start", "10")

        self.assertEqual(self.state()["tickets"][0]["state"], "implementing")

    def test_ticket_start_fails_while_a_blocker_has_no_merged_pr(self):
        blocker = issue(13, prs=((21, "OPEN"),))
        self.issues[13] = blocker
        self.through_tickets(subs=(issue(11, TICKET_BODY, blocked_by=(blocker,)),))

        result = self.run_script("ticket", "start", "11", code=1)

        self.assertIn("FAIL blocker #13: no merged PR closes it; closing PRs: #21 (OPEN)", result.stdout)
        self.assertIn("#12 is not a ticket of this run", self.refused("ticket", "start", "12"))

    def test_ticket_start_checks_the_named_worktree(self):
        self.through_tickets()
        tree = self.tmp / "work"
        self.git("worktree", "add", "-q", "--detach", str(tree), "HEAD")
        (tree / "a.py").write_text("a = 3\n")

        result = self.run_script("ticket", "start", "10", "--worktree", str(tree), code=1)

        self.assertIn("FAIL worktree: tracked files differ from HEAD: a.py", result.stdout)
        self.assertIn("is not a folder", self.refused("ticket", "start", "10", "--worktree", str(self.tmp / "none")))
        self.assertIn("is not a folder", self.refused("ticket", "start", "10", "--worktree", str(self.tmp / "gh.json")))
        other = self.tmp / "other"
        self.git("init", "-q", str(other), cwd=self.tmp)
        self.assertIn("is not a worktree of the repository",
                      self.refused("ticket", "start", "10", "--worktree", str(other)))
        self.git("checkout", "--", "a.py", cwd=tree)
        self.run_script("ticket", "start", "10", "--worktree", str(tree))
        self.assertEqual(self.state()["tickets"][0]["worktree"], str(tree.resolve()))

    def test_pass_review_records_the_head_that_the_full_review_covers(self):
        head = self.started()
        record = self.review_record(head)

        result = self.run_script("pass", "review", "10", "--head", head, "--record", str(record))

        review = self.state()["tickets"][0]["review"]
        self.assertEqual((review["kind"], review["head"], review["record"]), ("attested", head, "05_review.md"))
        self.assertIn(f"Passed phase 5 review of #10: the full review covers {head}", result.stdout)
        self.assertIn(f"phase 5 review of {head} at ", self.run_script("status").stdout)
        reason = self.refused("pass", "review", "10", "--head", head, "--record", str(record))
        self.assertIn("phase 5 review of #10 already passed at", reason)
        self.assertIn("run no second full review", reason)

    def test_pass_review_checks_the_structure_of_its_evidence(self):
        self.through_tickets()
        record = self.review_record(self.head)
        self.assertIn("pass review needs a ticket in progress; ticket #10 is planned",
                      self.refused("pass", "review", "10", "--head", self.head, "--record", str(record)))
        head = self.started_after_tickets()
        orphan = self.git("commit-tree", self.git("rev-parse", "HEAD^{tree}"), "-m", "orphan")
        cases = (
            (head[:7], self.review_record(head), "the full 40-character SHA"),
            ("0" * 40, self.review_record("0" * 40), "is not a commit in the work tree"),
            (orphan, self.review_record(orphan), f"the comparison commit {self.head} is not an ancestor of"),
            (self.head, self.review_record(self.head, name="05_0.md"),
             f"the head {self.head} is the comparison commit, so the review covers no change"),
            (head, self.folder / "missing.md", "is not a file"),
            (head, self.review_record(head, f"Comparison commit: {self.head}\n", "05_1.md"), "does not name the head"),
            (head, self.review_record(head, f"Reviewed head: {head}\n", "05_2.md"),
             "does not name the comparison commit"),
        )
        for value, path, text in cases:
            with self.subTest(text=text):
                self.assertIn(text, self.refused("pass", "review", "10", "--head", value, "--record", str(path)))
        self.assertNotIn("review", self.state()["tickets"][0])

    def test_ticket_start_starts_a_stopped_ticket_again(self):
        head = self.started()
        self.run_script("pass", "review", "10", "--head", head, "--record", str(self.review_record(head)))
        result = self.run_script("ticket", "stop", "10", "--reason", "CI fails for a cause outside the run")
        stop = self.state()["tickets"][0]["stop"]["time"]
        self.assertIn(f"Ticket #10: stopped at {stop}: CI fails for a cause outside the run; phase 5 review of {head}",
                      result.stdout)
        self.git("update-ref", "refs/remotes/origin/master", head)

        self.run_script("ticket", "start", "10")

        ticket = self.state()["tickets"][0]
        self.assertEqual((ticket["state"], ticket["comparison"]), ("implementing", head))
        self.assertEqual(self.lines(self.run_script("status"), "Ticket #10:")[0].split(";")[0],
                         f"Ticket #10: implementing since {ticket['started']} in {self.repo.resolve()}, comparison "
                         f"commit {head}")
        self.assertNotIn("stop", ticket)
        self.assertNotIn("review", ticket)


if __name__ == "__main__":
    unittest.main()
