"""Tests of the merge check of matt_automode_hook.py: the default branch, the repository of origin,
the merges of the T3 merge tool, the checks of the PR head, and the inputs that the hook cannot read.

- the checks of the PR head (#793): a pending or failed check blocks the merge,
  and so does a head that the hook cannot check;
"""

import json
import os
import unittest

from matt_automode_hook_support import SESSION, SETTINGS, AutomodeHookCase, check_run, passed, rollup

T3_MERGE_TOOLS = ("mcp__t3-code__pull_request_merge", "mcp__claude_ai_T3_Code__pull_request_merge")


class MergeCheckTests(AutomodeHookCase):
    def test_a_default_branch_behind_origin_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        old = self.git("rev-parse", "refs/remotes/origin/master")
        self.git("checkout", "-q", "-b", "elsewhere", "master")
        self.write(SETTINGS, json.dumps({"verify": "enforce"}) + "\n")
        self.commit("enforce", SETTINGS)
        self.git("push", "-q", "origin", "elsewhere:refs/heads/master")
        self.git("update-ref", "refs/remotes/origin/master", old)
        self.git("checkout", "-q", "feature")

        result = self.merge(head, code=2)

        self.assertIn("git fetch origin", result.stderr)
        self.assertEqual(self.checks()[-1]["gate"], "origin")

    def test_a_second_remote_needs_the_repository_of_origin(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.git("remote", "add", "upstream", "https://github.com/x/r.git")

        blocked = self.merge(head, code=2)
        self.shell(f"gh pr merge 5 --repo o/r --match-head-commit {head}")
        self.git("config", "remote.origin.gh-resolved", "base")
        self.merge(head)

        self.assertIn("a remote other than origin", blocked.stderr)

    def blocked_t3_merge(self, tool, arguments):
        before = len(self.checks())
        result = self.hook({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": arguments}, code=2)
        return result.stderr, self.checks()[before:]

    def test_t3_merges_that_the_hook_cannot_check_are_blocked(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        calls = {"stack": {"expectedHeadSha": head, "stack": True},
                 "auto": {"expectedHeadSha": head, "auto": True},
                 "environment": {"expectedHeadSha": head, "environmentId": "e"},
                 "short head": {"expectedHeadSha": head[:7]},
                 "other repository": {"expectedHeadSha": head, "repository": "x/y"},
                 "other repository URL": {"expectedHeadSha": head, "repository": "https://github.com/x/y"},
                 "unknown key": {"expectedHeadSha": head, "cwd": "/"},
                 "text number": {"expectedHeadSha": head, "number": "5"}}
        for tool in T3_MERGE_TOOLS:
            for name, arguments in calls.items():
                with self.subTest(tool=tool, name=name):
                    _, checks = self.blocked_t3_merge(tool, arguments)
                    self.assertEqual([check["gate"] for check in checks], ["read"])

    def test_the_t3_merge_tool_gets_the_verify_gate(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        for tool in T3_MERGE_TOOLS:
            with self.subTest(tool=tool):
                error, checks = self.blocked_t3_merge(tool, {"number": 7, "expectedHeadSha": head, "method": "squash"})

                self.assertIn("no verify run", error)
                self.assertEqual([(check["gate"], check["decision"]) for check in checks],
                                 [("permit", "observed"), ("verify", "blocked")])
                self.assertEqual(checks[-1]["pr"], "7")

    # The checks of the PR head (#793).

    def test_a_pending_check_of_the_head_blocks_the_merge_in_every_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        self.commit("change", "a.py")
        self.github({"*": rollup("PENDING", check_run("tests (ubuntu)"),
                                 check_run("tests (macos)", "IN_PROGRESS", None))})
        for mode in ("off", "observe", "enforce"):
            with self.subTest(mode=mode):
                self.mode(mode)
                head = self.git("rev-parse", "HEAD")

                result = self.merge(head, code=2)

                self.assertIn(f"a check of the head {head} is pending (PENDING): tests (macos)", result.stderr)
                self.assertIn("Next: wait until each check of the head finishes", result.stderr)
                self.assertIn("report the PR URL and the full head SHA", result.stderr)
                self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"], self.checks()[-1]["head"]),
                                 ("blocked", "checks", head))
        call = json.loads((self.tmp / "gh.log").read_text().splitlines()[-1])
        self.assertEqual(call[:2], ["api", "graphql"])
        self.assertEqual(call[call.index("--hostname") + 1], "github.com")  # not GH_HOST or the default host of gh
        for field in ("owner=o", "name=r", f"head={head}"):
            self.assertIn(field, call)

    def test_a_failed_check_of_the_head_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({head: rollup("FAILURE", check_run("tests"), check_run("lint", conclusion="FAILURE"),
                                  check_run("docs", conclusion="CANCELLED"),
                                  {"__typename": "StatusContext", "context": "ci/old", "state": "ERROR"})})

        result = self.merge(head, code=2)

        self.assertIn(f"a check of the head {head} failed (FAILURE): lint, docs, ci/old", result.stderr)
        self.assertIn("Next: fix the failure on the PR branch", result.stderr)
        self.assertEqual(self.checks()[-1]["gate"], "checks")
        self.assertIn(f"PR #5 at {head}: blocked (checks)", self.status())

    def test_a_head_that_the_hook_cannot_check_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        answers = {"GitHub lacks the commit": {}, "not a commit": {"*": {}},
                   "unknown state": {"*": rollup("SOMETHING")}, "no checks list": {"*": {"statusCheckRollup": {}}}}
        for name, commits in answers.items():
            with self.subTest(name=name):
                self.github(commits)

                result = self.merge(head, code=2)

                self.assertIn(f"the hook cannot read the checks of the head {head}", result.stderr)
                self.assertEqual(self.checks()[-1]["gate"], "checks")
        (self.tmp / "gh.json").write_text(json.dumps({"fail": "HTTP 502: Bad Gateway"}))
        self.assertIn("HTTP 502", self.merge(head, code=2).stderr)
        gh, fake = self.tmp / "bin" / "gh", (self.tmp / "bin" / "gh").read_text()
        answer = {"data": {"repository": {"object": {"statusCheckRollup": None}}}, "errors": [{"message": "busy"}]}
        gh.write_text(f"#!/bin/sh\necho '{json.dumps(answer)}'\n")  # errors with exit status 0
        self.assertIn("GitHub answered with errors", self.merge(head, code=2).stderr)
        gh.write_text(fake)
        self.github({"*": passed()})
        self.git("remote", "set-url", "origin", str(self.origin))
        self.assertIn("origin is not a GitHub repository", self.merge(head, code=2).stderr)

    def test_a_head_without_checks_passes(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({head: {"statusCheckRollup": None}})

        self.merge(head)

        self.assertEqual([check["gate"] for check in self.checks()], ["permit", "verify"])
        self.assertIn(f"head={head}", json.loads((self.tmp / "gh.log").read_text().splitlines()[-1]))

    def test_the_t3_merge_tool_gets_the_check_of_the_head(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({"*": rollup("EXPECTED")})

        for tool in T3_MERGE_TOOLS:
            with self.subTest(tool=tool):
                error, checks = self.blocked_t3_merge(tool, {"expectedHeadSha": head})

                self.assertIn(f"a check of the head {head} is pending (EXPECTED): GitHub names no check", error)
                self.assertEqual([(check["pr"], check["gate"]) for check in checks], [(None, "checks")])

    # Inputs that the hook cannot read: it blocks the merge.

    def test_an_unreadable_session_record_blocks_a_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        (self.state_dir / SESSION).write_text("{")

        result = self.merge(head, code=2)
        self.shell("gh pr view 5")

        self.assertIn("cannot be read", result.stderr)

    def test_a_state_folder_that_cannot_be_listed_still_gets_the_check(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.addCleanup(self.state_dir.chmod, 0o700)

        self.state_dir.chmod(0o300)
        self.merge(head)
        self.state_dir.chmod(0o000)
        blocked = self.merge(head, code=os.geteuid() and 2)

        self.state_dir.chmod(0o700)
        self.assertEqual(self.checks()[-1]["head"], head)
        if os.geteuid():
            self.assertIn("cannot be read", blocked.stderr)

    def test_a_default_branch_that_the_hook_cannot_read_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")

        result = self.merge(head, code=2)

        self.assertIn("the hook cannot check this merge", result.stderr)
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"]), ("blocked", "error"))

    def test_an_error_of_the_hook_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        (path,) = self.repo.glob(".scratch/*/automode.json")
        path.write_text("{")

        result = self.merge(head, code=2)

        self.assertIn("the hook cannot check this merge", result.stderr)


if __name__ == "__main__":
    unittest.main()
