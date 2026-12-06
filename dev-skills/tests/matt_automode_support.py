"""Shared code of the matt_automode.py tests: constants, the issue data of the fake gh, and StepScriptCase.

State checks run the script as a process with a fake gh (fake_gh.py) that answers
GraphQL queries from fixed issue data, in a temporary Git repository whose
refs/remotes/origin/HEAD names origin/master. No check reads or changes GitHub.

Three checks replay recorded failures:
- lost position (#678, #704): after a context summary, one status call gives the
  phase records, the evidence path, the ticket in progress, and the next command;
- step order (#722, #409): ticket start refuses before the spec and the tickets
  have a record, with a tracked change, and on a branch that origin/master lacks;
- skipped gate (#480): pass grilling refuses without a research file and with a
  pending section.

test_automode_github.py, test_automode_tickets.py, and test_automode_phases.py hold
these three checks, in this order.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
SCRIPT = SCRIPTS / "matt_automode.py"
COMMAND = f'python3 "{SCRIPT}"'
REPO = "o/r"
LABEL = "ready-for-agent"
TICKET_BODY = ("## Parent\n\n#10\n\n## What to build\n\nA thing.\n\n## Acceptance criteria\n\n"
               "- [ ] It works.\n\n## Blocked by\n\nNone (can start immediately)\n")
RESEARCH = ("# Research\n\nOne section for each question.\n\n"
            "## Q1\n\n- Finding: yes.\n- Status: verified.\n\n## Q2\n\n**Status:** assumed\n")


def issue(number: int, body: str = "", subs: tuple[dict, ...] = (), labels: tuple[str, ...] = (LABEL,),
          state: str = "OPEN", prs: tuple[tuple[int, str], ...] = (),
          blocked_by: tuple[dict, ...] = ()) -> dict:
    """Return an issue with each field that the script and phase_gate.py read."""
    return {"number": number, "state": state, "body": body, "repository": {"nameWithOwner": REPO},
            "labels": {"nodes": [{"name": name} for name in labels]}, "parent": None,
            "subIssues": {"totalCount": len(subs), "nodes": list(subs)},
            "blockedBy": {"totalCount": len(blocked_by), "nodes": list(blocked_by)},
            "closedByPullRequestsReferences": {"totalCount": len(prs), "nodes": [
                {"number": n, "merged": pr_state == "MERGED", "state": pr_state} for n, pr_state in prs]}}


@unittest.skipUnless(shutil.which("git"), "needs git")
class StepScriptCase(unittest.TestCase):
    """A temporary Git repository and a fake gh for each test, with the helpers that run the step script there."""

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
                        FAKE_GH_DATA=str(self.tmp / "gh.json"), FAKE_GH_LOG=str(self.tmp / "gh.log"),
                        GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.tmp),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        self.env.pop("T3CODE_THREAD_ID", None)
        self.repo = self.tmp / "repo"
        self.git("init", "-q", "-b", "master", str(self.repo), cwd=self.tmp)
        (self.repo / "a.py").write_text("a = 1\n")
        (self.repo / ".gitignore").write_text(".scratch/\n")
        self.git("add", "a.py", ".gitignore")
        self.git("commit", "-q", "-m", "base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        self.head = self.git("rev-parse", "HEAD")
        self.issues = {10: issue(10, "## Problem\n\nA spec.\n")}
        self.pulls: dict[int, dict] = {}
        self.methods = {"squashMergeAllowed": True, "mergeCommitAllowed": False, "rebaseMergeAllowed": False}
        self.github()
        self.folder = self.repo / ".scratch" / f"{datetime.date.today():%Y%m%d}-demo"

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True,
                              text=True, check=True).stdout.strip()

    def github(self, data: dict | None = None) -> None:
        data = data or {"graphql": {"nameWithOwner": REPO, **self.methods,
                                    "issues": {str(n): i for n, i in self.issues.items()},
                                    "pulls": {str(n): pr for n, pr in self.pulls.items()}}}
        (self.tmp / "gh.json").write_text(json.dumps(data))

    def run_script(self, *args: str, cwd: Path | None = None, env: dict | None = None,
                   code: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo,
                                env=env or self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], f'Steps: "{SCRIPT}"')
        return result

    def refused(self, *args: str, cwd: Path | None = None) -> str:
        """Run a command that the script refuses, and return its reason."""
        result = self.run_script(*args, cwd=cwd, code=1)
        self.assertTrue(result.stderr.startswith("matt_automode: "), result.stderr)
        self.assertTrue(result.stderr.splitlines()[-1].startswith("Next: "), result.stderr)
        self.assertIn(COMMAND, result.stderr.splitlines()[-1])
        return result.stderr

    def lines(self, result: subprocess.CompletedProcess[str], prefix: str) -> list[str]:
        return [line for line in result.stdout.splitlines() if line.startswith(prefix)]

    def steps(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        """Return the step block of a view: the lines from the Current: line to the Next: line, which is last."""
        out = result.stdout.splitlines()
        self.assertTrue(out[-1].startswith("Next: "), result.stdout)
        current = [index for index, line in enumerate(out) if line.startswith("Current: ")]
        self.assertEqual(len(current), 1, result.stdout)
        return out[current[0] + 1:-1]

    def state(self) -> dict:
        return json.loads((self.folder / "automode.json").read_text())

    def research(self, text: str = RESEARCH) -> Path:
        path = self.folder / "01_research.md"
        path.write_text(text)
        return path

    def gh_calls(self) -> int:
        log = self.tmp / "gh.log"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def through_tickets(self, subs: tuple[dict, ...] = ()) -> None:
        """Start a run and pass phases 1 to 3 for spec #10."""
        self.issues[10] = issue(10, subs=subs)
        self.issues.update({sub["number"]: sub for sub in subs})
        self.github()
        self.run_script("init", "demo")
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        self.run_script("pass", "spec", "--issue", "10")
        self.run_script("pass", "tickets")

    # Phase 5, the merge permit, and the stopped ticket (#851).

    def started(self) -> str:
        """Pass phases 1 to 3 for spec #10, start it, and commit a change; return the new head."""
        self.through_tickets()
        return self.started_after_tickets()

    def review_record(self, head: str, text: str | None = None, name: str = "05_review.md") -> Path:
        path = self.folder / name
        path.write_text(f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n" if text is None else text)
        return path

    def started_after_tickets(self) -> str:
        """Start ticket #10 after phases 1 to 3, and commit a change; return the new head."""
        self.run_script("ticket", "start", "10")
        (self.repo / "a.py").write_text("a = 2\n")
        self.git("commit", "-q", "-am", "change")
        return self.git("rev-parse", "HEAD")
