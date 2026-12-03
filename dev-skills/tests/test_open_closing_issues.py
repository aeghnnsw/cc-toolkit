"""Command-line checks for open_closing_issues.py, which repo-cleanup runs after closure.

Each check runs the script with a fake gh (fake_gh.py) that answers from fixed
PR and issue data. No check reads or changes GitHub.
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
SCRIPT = TESTS.parent / "scripts" / "open_closing_issues.py"
REPO_URL = "https://github.com/o/r"


def pr(number: int, state: str = "MERGED", closes: tuple[int, ...] = ()) -> dict:
    return {"number": number, "state": state, "url": f"{REPO_URL}/pull/{number}",
            "closingIssuesReferences": [{"number": n, "url": f"{REPO_URL}/issues/{n}"}
                                        for n in closes]}


def issue(number: int, state: str, reason: str = "", body: str = "",
          parent: int | None = None, parent_state: str = "OPEN") -> tuple[str, dict]:
    """Return an issue by its URL, in the shape of `gh issue view --json`."""
    url = f"{REPO_URL}/issues/{number}"
    native = {"number": parent, "state": parent_state, "url": f"{REPO_URL}/issues/{parent}",
              "title": "spec", "id": "I_1"} if parent else None
    return url, {"number": number, "state": state, "stateReason": reason, "url": url, "body": body,
                 "parent": native}


class OpenClosingIssuesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_gh.py"}" "$@"\n')
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_DATA=str(self.tmp / "gh.json"),
                        FAKE_GH_LOG=str(self.tmp / "gh.log"))
        self.data = {
            "pr_view": {"70": pr(70, closes=(80, 81)), "71": pr(71, closes=(82,)),
                        "72": pr(72), "73": pr(73, state="OPEN", closes=(83,))},
            "issues": dict([issue(80, "CLOSED", "COMPLETED"), issue(81, "OPEN"),
                            issue(82, "CLOSED", "COMPLETED"), issue(83, "OPEN")]),
        }

    def run_script(self, *prs: str) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(self.data))
        return subprocess.run([sys.executable, str(SCRIPT), *prs], env=self.env,
                              capture_output=True, text=True)

    def test_lists_each_closing_issue_and_fails_when_one_is_open(self):
        result = self.run_script("70", "71")

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            f"CLOSED\t{REPO_URL}/issues/80\tmerged PR {REPO_URL}/pull/70",
            f"OPEN\t{REPO_URL}/issues/81\tmerged PR {REPO_URL}/pull/70",
            f"CLOSED\t{REPO_URL}/issues/82\tmerged PR {REPO_URL}/pull/71",
        ])

    def test_passes_when_every_closing_issue_is_closed(self):
        result = self.run_script("71")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout,
                         f"CLOSED\t{REPO_URL}/issues/82\tmerged PR {REPO_URL}/pull/71\n")

    def test_reports_a_merged_pr_with_no_closing_issue(self):
        result = self.run_script("72")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"NONE\t{REPO_URL}/pull/72\tno closing issue references\n")

    def test_cannot_check_a_pr_that_is_not_merged(self):
        result = self.run_script("71", "73")

        self.assertEqual(result.returncode, 2)
        self.assertIn(f"open_closing_issues: PR {REPO_URL}/pull/73 is not merged (state OPEN)",
                      result.stderr)

    def test_cannot_check_when_gh_fails(self):
        self.data["fail"] = "HTTP 401: Bad credentials (https://api.github.com/graphql)"

        result = self.run_script("70")

        self.assertEqual(result.returncode, 2)
        self.assertIn("HTTP 401: Bad credentials", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_lists_the_native_or_section_parent_of_each_closing_issue(self):
        # Under a lead, the parent spec of a merged ticket stayed open, and the script printed only the ticket.
        ticket = "## Parent\n\n<!-- the spec --> #91\n\n## What to build\n\nA thing.\n"
        self.data["pr_view"]["74"] = pr(74, closes=(84, 85, 86))
        # A closing issue outside github.com with no ## Parent section has no parent line.
        other = "https://ghe.example.com/o/r/issues/1"
        self.data["pr_view"]["74"]["closingIssuesReferences"].append({"number": 1, "url": other})
        self.data["issues"].update([
            issue(84, "CLOSED", "COMPLETED", parent=90),
            issue(85, "CLOSED", "COMPLETED", body=ticket.replace("#91", "#90"), parent=None),
            issue(86, "CLOSED", "COMPLETED", body=ticket),
            issue(90, "OPEN"), issue(91, "CLOSED", "COMPLETED"),
            (other, {"number": 1, "state": "CLOSED", "url": other, "body": "", "parent": None}),
        ])

        result = self.run_script("74")

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            f"CLOSED\t{REPO_URL}/issues/84\tmerged PR {REPO_URL}/pull/74",
            f"OPEN\t{REPO_URL}/issues/90\tparent of {REPO_URL}/issues/84",
            f"CLOSED\t{REPO_URL}/issues/85\tmerged PR {REPO_URL}/pull/74",
            f"CLOSED\t{REPO_URL}/issues/86\tmerged PR {REPO_URL}/pull/74",
            f"CLOSED\t{REPO_URL}/issues/91\tparent of {REPO_URL}/issues/86",
            f"CLOSED\t{other}\tmerged PR {REPO_URL}/pull/74",
        ])

    def test_passes_when_the_parent_is_closed_and_skips_a_none_section(self):
        self.data["pr_view"]["74"] = pr(74, closes=(84, 85))
        self.data["issues"].update([
            issue(84, "CLOSED", "COMPLETED", parent=90, parent_state="CLOSED"),
            issue(85, "CLOSED", "COMPLETED", body="## Parent\n\nNone\n"),
        ])

        result = self.run_script("74")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            f"CLOSED\t{REPO_URL}/issues/84\tmerged PR {REPO_URL}/pull/74",
            f"CLOSED\t{REPO_URL}/issues/90\tparent of {REPO_URL}/issues/84",
            f"CLOSED\t{REPO_URL}/issues/85\tmerged PR {REPO_URL}/pull/74",
        ])

    def test_cannot_check_a_parent_section_that_it_cannot_read(self):
        for parent in ("x/y#90", "The spec issue", "#90 and #91", f"{REPO_URL}/pull/90",
                       "<!-- the spec is #90"):
            with self.subTest(parent=parent):
                self.data["pr_view"]["74"] = pr(74, closes=(84,))
                self.data["issues"].update([
                    issue(84, "CLOSED", "COMPLETED", body=f"## Parent\n\n{parent}\n"),
                    issue(90, "OPEN"), issue(91, "OPEN")])

                result = self.run_script("74")

                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(f"open_closing_issues: cannot read the ## Parent section of "
                              f"{REPO_URL}/issues/84: ", result.stderr)

    def test_cannot_check_when_the_parent_does_not_exist(self):
        self.data["pr_view"]["74"] = pr(74, closes=(84,))
        self.data["issues"].update([issue(84, "CLOSED", "COMPLETED", body="## Parent\n\n#99\n")])

        result = self.run_script("74")

        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(f"Could not resolve to an issue or pull request ({REPO_URL}/issues/99)",
                      result.stderr)

    def test_runs_only_read_commands(self):
        self.run_script("70", "71", "72")

        calls = [json.loads(line) for line in (self.tmp / "gh.log").read_text().splitlines()]
        self.assertEqual({tuple(call[:2]) for call in calls}, {("pr", "view"), ("issue", "view")})


if __name__ == "__main__":
    unittest.main()
