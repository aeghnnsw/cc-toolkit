"""Command-line checks for phase_gate.py, which matt-automode runs before coding.

Each check runs the script with a fake gh (fake_gh.py) that answers GraphQL
queries from fixed issue data, in a temporary Git repository whose
refs/remotes/origin/HEAD names origin/master. No check reads or changes GitHub.
The ticket bodies follow the to-tickets issue template.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SCRIPT = TESTS.parent / "scripts" / "phase_gate.py"
REPO = "o/r"
CLEAN = ["PASS worktree: no tracked file differs from HEAD",
         "PASS commits: HEAD has no commit that origin/master lacks"]
# The gh check lines of ticket 12 with the native parent 10 and no blockers.
READY = ["PASS ticket: issue #12 exists in o/r",
         "PASS spec: native parent issue #10 exists",
         "PASS blockers: ticket #12 has no blockers"]


def issue(number: int, body: str = "", parent: int | None = None,
          blocked_by: tuple[dict, ...] = (), prs: tuple[tuple[int, str], ...] = ()) -> dict:
    """Return an issue in the shape of the GraphQL answer."""
    return {"number": number, "body": body, "repository": {"nameWithOwner": REPO},
            "parent": {"number": parent, "repository": {"nameWithOwner": REPO}} if parent else None,
            "blockedBy": {"totalCount": len(blocked_by), "nodes": list(blocked_by)},
            "closedByPullRequestsReferences": {"totalCount": len(prs), "nodes": [
                {"number": n, "merged": state == "MERGED", "state": state} for n, state in prs]}}


@unittest.skipUnless(shutil.which("git"), "needs git")
class PhaseGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_gh.py"}" "$@"\n')
        gh.chmod(0o755)
        (self.tmp / "gitconfig").write_text("")
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_DATA=str(self.tmp / "gh.json"),
                        FAKE_GH_LOG=str(self.tmp / "gh.log"),
                        GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.tmp),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        # A clone at the default branch of origin: a tracked file, an ignored planning folder, and
        # refs/remotes/origin/HEAD, as `git clone` sets it.
        self.repo = self.tmp / "repo"
        self.git("init", "-q", "-b", "master", str(self.repo), cwd=self.tmp)
        self.write("a.py", "a = 1\n")
        self.write(".gitignore", ".scratch/\n")
        self.git("add", "a.py", ".gitignore")
        self.git("commit", "-q", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        self.merged = issue(11, prs=((20, "MERGED"),))
        self.unmerged = issue(13, prs=((21, "OPEN"),))
        self.issues = {10: issue(10), 11: self.merged, 13: self.unmerged}

    def git(self, *args: str, cwd: Path | None = None) -> None:
        subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env,
                       capture_output=True, text=True, check=True)

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def gate(self, ticket: dict | None, data: dict | None = None,
             cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        issues = {**self.issues, **({12: ticket} if ticket else {})}
        data = data or {"graphql": {"nameWithOwner": REPO,
                                    "issues": {str(n): i for n, i in issues.items()}}}
        (self.tmp / "gh.json").write_text(json.dumps(data))
        return subprocess.run([sys.executable, str(SCRIPT), "--ticket", "12"], env=self.env,
                              cwd=cwd or self.repo, capture_output=True, text=True, timeout=60)

    def gh_calls(self) -> list[list[str]]:
        return [json.loads(line) for line in (self.tmp / "gh.log").read_text().splitlines()]

    def assert_gate(self, result: subprocess.CompletedProcess[str], code: int,
                    lines: list[str]) -> None:
        self.assertEqual((result.returncode, result.stdout.splitlines()), (code, lines),
                         result.stderr)

    def test_passes_with_a_native_parent_and_a_merged_native_blocker(self):
        body = "## What to build\n\nA thing.\n\n## Blocked by\n\n- None (can start immediately)\n"

        result = self.gate(issue(12, body, parent=10, blocked_by=(self.merged,)))

        self.assert_gate(result, 0, [
            "PASS ticket: issue #12 exists in o/r",
            "PASS spec: native parent issue #10 exists",
            "PASS blocker #11: merged PR #20 closes it",
            *CLEAN,
            "PASS: ticket #12 can start coding; all 5 checks passed",
        ])
        calls = self.gh_calls()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:8], ["api", "graphql", "-F", "owner={owner}",
                                        "-F", "name={repo}", "-F", "number=12"])

    def test_none_conflicts_with_an_issue_even_when_a_merged_pr_closes_it(self):
        for number in (13, 11):
            with self.subTest(number=number):
                body = f"## Blocked by\n\nNone (can start immediately). Shares a file with #{number}.\n"

                result = self.gate(issue(12, body, parent=10))

                self.assert_gate(result, 1, [
                    *READY[:2],
                    f"FAIL blockers: ## Blocked by section: None conflicts with #{number}. "
                    "List each blocker on its own line. If there are no blockers, keep None alone "
                    "and move the note to another section of the ticket body.",
                    *CLEAN,
                    "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
                ])

    def test_fails_when_a_blocker_has_no_merged_pr(self):
        result = self.gate(issue(12, blocked_by=(self.merged, self.unmerged)))

        self.assert_gate(result, 1, [
            "PASS ticket: issue #12 exists in o/r",
            "PASS spec: ticket #12 names no parent issue, so it is its own spec",
            "PASS blocker #11: merged PR #20 closes it",
            "FAIL blocker #13: no merged PR closes it; closing PRs: #21 (OPEN)",
            *CLEAN,
            "FAIL: do not start coding ticket #12; 1 of 6 checks failed",
        ])

    def test_reads_the_parent_and_blockers_from_the_body_sections(self):
        body = ("## Parent\n\n#10\n\n## What to build\n\nA thing.\n\n## Blocked by\n\n"
                "- #11 (adds the parser)\n- https://github.com/o/r/issues/13\n")

        result = self.gate(issue(12, body, blocked_by=(self.merged,)))

        self.assert_gate(result, 1, [
            "PASS ticket: issue #12 exists in o/r",
            "PASS spec: parent issue #10 from the ## Parent section exists",
            "PASS blocker #11: merged PR #20 closes it",
            "FAIL blocker #13: no merged PR closes it; closing PRs: #21 (OPEN)",
            *CLEAN,
            "FAIL: do not start coding ticket #12; 1 of 6 checks failed",
        ])
        calls = self.gh_calls()
        self.assertEqual(len(calls), 2)
        query = calls[1][-1]
        self.assertIn("i10: issue(number: 10)", query)
        self.assertIn("i13: issue(number: 13)", query)
        self.assertNotIn("i11:", query)

    def test_fails_when_the_ticket_or_its_parent_does_not_exist(self):
        for ticket, lines in (
                (issue(12, "## Parent\n\n#9\n"), [
                    "PASS ticket: issue #12 exists in o/r",
                    "FAIL spec: parent issue #9 from the ## Parent section does not exist in o/r",
                    "PASS blockers: ticket #12 has no blockers",
                    *CLEAN,
                    "FAIL: do not start coding ticket #12; 1 of 5 checks failed"]),
                (None, [
                    "FAIL ticket: issue #12 does not exist in o/r",
                    *CLEAN,
                    "FAIL: do not start coding ticket #12; 1 of 3 checks failed"])):
            with self.subTest(ticket=ticket and ticket["body"]):
                self.assert_gate(self.gate(ticket), 1, lines)

    def test_fails_closed_on_a_reference_that_it_cannot_check(self):
        body = ("## Parent\n\nhttps://github.com/x/y/issues/10\n\n"
                "## Blocked by\n\n- x/y#11\n- The parser ticket\n")

        result = self.gate(issue(12, body))

        self.assert_gate(result, 1, [
            "PASS ticket: issue #12 exists in o/r",
            "FAIL spec: ## Parent section: https://github.com/x/y/issues/10 is in another "
            "repository",
            "FAIL blockers: ## Blocked by section: x/y#11 is in another repository",
            "FAIL blockers: ## Blocked by section: cannot read an issue reference in "
            "'The parser ticket'",
            *CLEAN,
            "FAIL: do not start coding ticket #12; 3 of 6 checks failed",
        ])

    def test_exits_1_when_gh_fails(self):
        result = self.gate(None, {"fail": "HTTP 401: Bad credentials "
                                          "(https://api.github.com/graphql)"})

        self.assert_gate(result, 1, [
            "FAIL cannot decide: gh api graphql failed: HTTP 401: Bad credentials "
            "(https://api.github.com/graphql)",
            *CLEAN,
            "FAIL: do not start coding ticket #12; 1 of 3 checks failed",
        ])

    def test_fails_when_a_tracked_file_differs_from_head(self):
        # A worker edited code before its spec and ticket existed, and the gate passed.
        self.write("a.py", "a = 2\n")
        self.write("b.py", "b = 1\n")
        self.git("add", "b.py")
        self.git("mv", ".gitignore", "ignore.txt")

        result = self.gate(issue(12, parent=10))

        self.assert_gate(result, 1, [
            *READY,
            "FAIL worktree: tracked files differ from HEAD: .gitignore, a.py, b.py, ignore.txt",
            "PASS commits: HEAD has no commit that origin/master lacks",
            "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
        ])

    def test_fails_when_a_flag_hides_a_changed_file_from_git_status(self):
        # An assume-unchanged or skip-worktree flag, or a submodule ignore setting, hides a change from
        # plain git status.
        self.write("b.py", "b = 1\n")
        self.write("c.py", "c = 1\n")
        self.write("d.py", "d = 1\n")
        self.git("add", "b.py", "c.py", "d.py")
        self.git("commit", "-q", "-m", "more")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("update-index", "--assume-unchanged", "a.py")
        self.git("update-index", "--skip-worktree", "b.py", "c.py", "d.py")
        self.write("a.py", "a = 2\n")
        self.write("b.py", "b = 2\n")
        (self.repo / "c.py").unlink()

        result = self.gate(issue(12, parent=10))

        # c.py is missing with a skip-worktree flag, as outside a sparse checkout; d.py is unchanged.
        self.assert_gate(result, 1, [
            *READY,
            "FAIL worktree: tracked files differ from HEAD: a.py, b.py",
            "PASS commits: HEAD has no commit that origin/master lacks",
            "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
        ])

    def test_reads_the_flags_of_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the
        # path (#831). Beside it, <tmp>/repo is a repository with no flagged file.
        spaced = self.tmp / "repo "
        self.repo.rename(spaced)
        self.repo = spaced
        self.git("init", "-q", "-b", "master", str(self.tmp / "repo"), cwd=self.tmp)
        self.git("update-index", "--assume-unchanged", "a.py")
        self.write("a.py", "a = 2\n")

        result = self.gate(issue(12, parent=10))

        self.assert_gate(result, 1, [
            *READY,
            "FAIL worktree: tracked files differ from HEAD: a.py",
            "PASS commits: HEAD has no commit that origin/master lacks",
            "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
        ])

    def test_fails_when_a_submodule_that_git_status_ignores_changed(self):
        sub = self.tmp / "sub"
        self.git("init", "-q", "-b", "master", str(sub), cwd=self.tmp)
        (sub / "s.txt").write_text("s\n")
        self.git("add", "s.txt", cwd=sub)
        self.git("commit", "-q", "-m", "s", cwd=sub)
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
        self.git("config", "-f", ".gitmodules", "submodule.sub.ignore", "all")
        self.git("add", ".gitmodules", "sub")
        self.git("commit", "-q", "-m", "sub")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        (self.repo / "sub" / "s.txt").write_text("t\n")
        self.git("commit", "-q", "-am", "early code", cwd=self.repo / "sub")

        result = self.gate(issue(12, parent=10))

        self.assert_gate(result, 1, [
            *READY,
            "FAIL worktree: tracked files differ from HEAD: sub",
            "PASS commits: HEAD has no commit that origin/master lacks",
            "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
        ])

    def test_reads_a_reference_beside_an_html_comment(self):
        # A complete comment hides only itself; a comment that spans lines cannot be read.
        body = ("## Parent\n\n<!-- the spec --> #10\n\n## Blocked by\n\n"
                "- <!-- adds the parser --> #13\n- <!-- #11 is merged\n")

        result = self.gate(issue(12, body))

        self.assert_gate(result, 1, [
            "PASS ticket: issue #12 exists in o/r",
            "PASS spec: parent issue #10 from the ## Parent section exists",
            "FAIL blockers: ## Blocked by section: cannot read an issue reference in "
            "'<!-- #11 is merged'",
            "FAIL blocker #13: no merged PR closes it; closing PRs: #21 (OPEN)",
            *CLEAN,
            "FAIL: do not start coding ticket #12; 2 of 6 checks failed",
        ])

    def test_fails_when_head_has_a_commit_that_the_default_branch_lacks(self):
        for count, word in ((1, "commit"), (2, "commits")):
            with self.subTest(count=count):
                self.write("a.py", f"a = {count + 1}\n")
                self.git("commit", "-q", "-am", "early code")

                result = self.gate(issue(12, parent=10))

                self.assert_gate(result, 1, [
                    *READY,
                    "PASS worktree: no tracked file differs from HEAD",
                    f"FAIL commits: HEAD has {count} {word} that origin/master lacks",
                    "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
                ])

    def test_passes_with_ignored_and_untracked_files_and_an_older_base(self):
        # The planning folder is ignored; a base behind origin/master has no commit that it lacks.
        self.write(".scratch/722-x/01_plan.md", "plan\n")
        self.write("notes.txt", "draft\n")
        self.write("a.py", "a = 2\n")
        self.git("commit", "-q", "-am", "upstream")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("reset", "-q", "--hard", "HEAD~1")

        result = self.gate(issue(12, parent=10))

        self.assert_gate(result, 0, [
            *READY, *CLEAN,
            "PASS: ticket #12 can start coding; all 5 checks passed",
        ])

    def test_fails_closed_when_git_cannot_answer(self):
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")

        result = self.gate(issue(12, parent=10))

        self.assert_gate(result, 1, [
            *READY,
            "PASS worktree: no tracked file differs from HEAD",
            "FAIL commits: cannot decide: refs/remotes/origin/HEAD is not set. "
            "Run `git remote set-head origin --auto`.",
            "FAIL: do not start coding ticket #12; 1 of 5 checks failed",
        ])

        outside = self.tmp / "outside"
        outside.mkdir()
        result = self.gate(issue(12, parent=10), cwd=outside)

        self.assertEqual(result.returncode, 1)
        lines = result.stdout.splitlines()
        self.assertRegex(lines[3], r"^FAIL worktree: cannot decide: git status failed: .*not a git repository")
        self.assertRegex(lines[4], r"^FAIL commits: cannot decide: git symbolic-ref failed: "
                                   r".*not a git repository")
        self.assertEqual(lines[5], "FAIL: do not start coding ticket #12; 2 of 5 checks failed")


if __name__ == "__main__":
    unittest.main()
