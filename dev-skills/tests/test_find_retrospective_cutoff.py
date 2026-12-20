"""Command-line checks for find_retrospective_cutoff.py, which matt-automode runs.

Each check runs the script with a fake gh (fake_gh.py) that answers from fixed
comment and PR data. No check reads or changes GitHub. The record bodies copy
the record forms on the merged cc-toolkit PRs #355, #393, #424, and #444.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPT = TESTS.parent / "scripts" / "find_retrospective_cutoff.py"
COMMENTS = "repos/{owner}/{repo}/issues/comments?per_page=100"

PR_355 = ("Standards and Spec reviews passed at `50e45e2` against `f90896b`.\n\n"
          "### Navigation retrospective\n\nReviewed through: 2026-10-27T15:02:52.722Z\n")
PR_393 = ("## Navigation retrospective\n\n**Reviewed through:** "
          "`2026-11-09T00:22:55.226+00:00`, after PR #387's cutoff.\n")
PR_424 = ("## Navigation retrospective\n\n**Reviewed through:** "
          "`2026-11-18T16:26:08.234+00:00`, after PR #423's `2026-11-18T15:16:58.363+00:00`.\n")
PR_444 = "## Navigation retrospective\n\n**Reviewed through:** 2026-11-21T05:16:55Z\n"


def record(cutoff: str) -> str:
    return f"## Navigation retrospective\n\n**Reviewed through:** {cutoff}\n\nFindings: none.\n"


class FindRetrospectiveCutoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "private-checkout"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_gh.py"}" "$@"\n')
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_DATA=str(self.tmp / "gh.json"),
                        FAKE_GH_LOG=str(self.tmp / "initial.log"))
        self.env["HOME"] = str(self.tmp)
        self.env.pop("CODEX_HOME", None)
        self.env.pop("CLAUDE_CONFIG_DIR", None)

        self.marker = self.coverage()
        self.env["FAKE_GH_LOG"] = str(self.tmp / "gh.log")

    def comment(self, number, body, coverage=None):
        if coverage is None:
            coverage = self.marker
        if coverage:
            body = re.sub(r"(?m)^(?=(?:\*\*)?Reviewed through:)", coverage + "\n", body)
        return {"issue_url": f"https://api.github.com/repos/o/r/issues/{number}", "body": body}

    def find(self, data: dict, cwd=None, *options) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(data))
        return subprocess.run([sys.executable, str(SCRIPT), *options], env=self.env, cwd=cwd or self.repo,
                              capture_output=True, text=True, timeout=60)

    def gh_calls(self) -> list[list[str]]:
        log = self.tmp / "gh.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def assert_cutoff(self, data: dict, expected: str) -> None:
        result = self.find(data)
        self.assertEqual((result.returncode, result.stdout), (0, expected + "\n"), result.stderr)

    def coverage(self, cwd=None):
        result = self.find({"comments": [[]]}, cwd)
        self.assertEqual(result.returncode, 1)
        self.assertIn("No Navigation retrospective record", result.stderr)
        return result.stderr.splitlines()[0]

    def test_only_linked_worktrees_share_the_cutoff(self):
        other = self.tmp / "second"
        linked = self.tmp / "linked"
        git = ["git", "-C", str(self.repo)]
        subprocess.run([*git, "-c", "user.name=Test", "-c", "user.email=test@example.org",
                        "commit", "-qm", "base", "--allow-empty"], check=True)
        subprocess.run(["git", "clone", "-q", str(self.repo), str(other)], check=True)
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(linked)], check=True)
        foreign = self.coverage(other)
        comments = [self.comment(393, PR_393), self.comment(444, PR_444, foreign)]
        data = {"comments": [comments], "merged": [393, 444]}
        for cwd in (self.repo, linked):
            with self.subTest(cwd=cwd):
                result = self.find(data, cwd, "--worktree", linked)
                self.assertEqual(result.stdout, "2026-11-09T00:22:55.226Z PR #393\n", result.stderr)
                self.assertEqual(result.stderr.strip(), self.marker)
        self.assertEqual(self.find(data, other).stdout, "2026-11-21T05:16:55Z PR #444\n")

    def test_a_record_matches_when_only_the_added_worktrees_differ(self):
        # Issue #1144: a leader passes the worktrees of its own batch, and
        # repo-cleanup removes them before the next batch.
        first = self.find({"comments": [[]]}, self.repo, "--worktree", self.tmp / "private-batch-1")
        self.assertEqual((first.returncode, first.stdout), (1, ""))
        self.assertNotIn("private-batch-1", first.stderr)
        data = {"comments": [[self.comment(444, PR_444, first.stderr.splitlines()[0])]], "merged": [444]}
        for options in (["--worktree", self.tmp / "private-batch-2a", "--worktree", self.tmp / "private-batch-2b"],
                        []):
            with self.subTest(options=options):
                result = self.find(data, self.repo, *options)
                self.assertEqual((result.returncode, result.stdout), (0, "2026-11-21T05:16:55Z PR #444\n"),
                                 result.stderr)
                self.assertEqual(result.stderr.strip(), self.marker)

    def test_a_new_session_folder_cannot_inherit_a_cutoff(self):
        past = self.comment(444, PR_444)
        self.env["CODEX_HOME"] = str(self.tmp / "profile")
        (self.tmp / "profile" / "sessions").mkdir(parents=True)
        result = self.find({"comments": [[past]], "merged": [444]})
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("No Navigation retrospective record", result.stderr)

    def test_a_new_codex_archive_changes_session_coverage(self):
        (self.tmp / ".codex" / "archived_sessions").mkdir(parents=True)
        self.assertNotEqual(self.coverage(), self.marker)

    def test_legacy_record_cannot_advance_the_first_scan(self):
        result = self.find({"comments": [[self.comment(444, PR_444, coverage="")]], "merged": [444]})
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("No Navigation retrospective record", result.stderr)
        self.assertRegex(result.stderr, r"(?m)^\*\*Session coverage:\*\* [0-9a-f]{64}$")
        self.assertNotIn(self.repo.name, result.stderr)

    def test_only_the_cutoff_paired_with_coverage_counts(self):
        mixed = self.comment(393, PR_393)
        mixed["body"] += PR_444
        self.assert_cutoff({"comments": [[mixed]], "merged": [393]},
                           "2026-11-09T00:22:55.226Z PR #393")

    def test_missing_checkout_blocks_the_scan(self):
        result = self.find({"comments": [[]]}, self.tmp)
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("FAIL: cannot identify session coverage", result.stderr)
        self.assertEqual(self.gh_calls(), [])

    def test_reads_each_record_form(self):
        for number, body, expected in (
                (355, PR_355, "2026-10-27T15:02:52.722Z PR #355"),
                (393, PR_393, "2026-11-09T00:22:55.226Z PR #393"),
                (444, PR_444, "2026-11-21T05:16:55Z PR #444")):
            with self.subTest(pr=number):
                self.assert_cutoff({"comments": [[self.comment(number, body)]], "merged": [number]},
                                   expected)

    def test_the_greatest_cutoff_wins_across_record_forms(self):
        comments = [self.comment(n, body) for n, body in ((355, PR_355), (444, PR_444), (424, PR_424))]
        self.assert_cutoff({"comments": [comments], "merged": [355, 424, 444]},
                           "2026-11-21T05:16:55Z PR #444")
        calls = self.gh_calls()
        self.assertEqual(calls[0], ["api", "--paginate", COMMENTS])
        self.assertEqual(calls[1][:2], ["pr", "list"])
        self.assertEqual(calls[1][calls[1].index("--state") + 1], "merged")

    def test_compares_cutoffs_as_times_not_as_text(self):
        # As text, "...:08Z" sorts after "...:08.234+00:00"; as a time, it is earlier.
        comments = [self.comment(500, record("2026-11-18T16:26:08Z")), self.comment(424, PR_424)]
        self.assert_cutoff({"comments": [comments], "merged": [424, 500]},
                           "2026-11-18T16:26:08.234Z PR #424")

    def test_a_time_that_does_not_exist_does_not_count(self):
        comments = [self.comment(501, record("2026-11-31T00:00:00Z")), self.comment(444, PR_444)]
        self.assert_cutoff({"comments": [comments], "merged": [444, 501]},
                           "2026-11-21T05:16:55Z PR #444")

    def test_only_records_on_merged_prs_count(self):
        issue = self.comment(294, "Navigation retrospective of the #314 run.\n\n"
                                  "**Reviewed through:** 2026-11-22T00:00:00Z\n")
        unmerged = self.comment(600, record("2026-11-22T01:00:00Z"))
        self.assert_cutoff({"comments": [[issue, unmerged, self.comment(444, PR_444)]], "merged": [444]},
                           "2026-11-21T05:16:55Z PR #444")

    def test_a_cutoff_outside_a_record_field_does_not_count(self):
        comments = [
            self.comment(498, "Reviewed through 2026-11-18T06:30:00Z, outside a record.\n"),
            self.comment(499, "Quoted from a draft:\n\n**Reviewed through:** 2026-11-19T00:00:00Z\n"),
            self.comment(497, "## Navigation retrospective\n\nReviewed through 2026-11-20T00:00:00Z.\n"),
            self.comment(446, "Write `**Reviewed through:** YYYY-MM-DDTHH:MM:SSZ` in the "
                              "Navigation retrospective record.\n"),
            self.comment(512, record("2026-11-18T06:04:17Z, before PR #600's 2026-11-23T00:00:00Z")),
        ]
        self.assert_cutoff({"comments": [comments], "merged": [446, 497, 498, 499, 512]},
                           "2026-11-18T06:04:17Z PR #512")

    def test_reads_every_comment_page(self):
        pages = [[self.comment(393, PR_393)], [self.comment(444, PR_444)]]
        self.assert_cutoff({"comments": pages, "merged": [393, 444]},
                           "2026-11-21T05:16:55Z PR #444")

    def test_no_record_on_a_merged_pr_exits_1(self):
        issue = self.comment(294, record("2026-11-22T00:00:00Z"))
        result = self.find({"comments": [[self.comment(444, "Looks good."), issue]], "merged": [444]})
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("No Navigation retrospective record", result.stderr)

    def test_a_failed_gh_call_exits_1_with_the_gh_error(self):
        result = self.find({"fail": "error connecting to api.github.com"})
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn("FAIL: gh api failed:", result.stderr)
        self.assertIn("error connecting to api.github.com", result.stderr)


if __name__ == "__main__":
    unittest.main()
