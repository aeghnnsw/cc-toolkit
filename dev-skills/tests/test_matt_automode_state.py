"""Command-line checks for matt_automode.py, the step script of matt-automode (#752).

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
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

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
# The phase rules (#773): one file for the three hosts, one part for each level 2 heading. The rules that one view
# prints stay within this word limit, so that each call costs a bounded part of the context.
RULES_FILE = SCRIPTS.parent / "references" / "matt-automode-rules.md"
VIEW_WORD_LIMIT = 1500


def rule_parts() -> dict[str, list[str]]:
    """Return the lines of each part of the phase rules file by its heading, with the plugin root filled in."""
    text = RULES_FILE.read_text(encoding="utf-8").replace("<plugin-root>", str(SCRIPTS.parent))
    parts = {}
    for chunk in text.split("\n## ")[1:]:
        title, _, rest = chunk.partition("\n")
        parts[title] = rest.strip("\n").splitlines()
    return parts


def expected_rules(*titles: str) -> list[str]:
    """Return the lines that the script prints for these parts: each heading, then the text of its part."""
    lines: list[str] = []
    for title in titles:
        lines += ([""] if lines else []) + [f"## {title}", ""] + rule_parts()[title]
    return lines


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


def run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    """Return a check run as GitHub gives it in a check rollup."""
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def checks(state: str, *nodes: dict) -> dict:
    """Return the check rollup of a commit: its state and its checks."""
    return {"state": state, "contexts": {"nodes": list(nodes) or ([run("tests")] if state == "SUCCESS" else [])}}


class MattAutomodeHelpTests(unittest.TestCase):
    def test_usage_examples_name_the_installed_step_script(self):
        help_text = subprocess.check_output([sys.executable, str(SCRIPT), "--help"], text=True)
        for command in ("init", "status", "pass grilling", "pass spec", "pass tickets", "ticket start",
                        "pass review", "ticket permit", "ticket stop", "finish", "rules"):
            with self.subTest(command=command):
                self.assertIn(f'python3 "<plugin-root>/scripts/matt_automode.py" {command}', help_text)


@unittest.skipUnless(shutil.which("git"), "needs git")
class MattAutomodeStateTests(unittest.TestCase):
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

    def test_init_starts_a_run_and_status_names_phase_one(self):
        env = dict(self.env, T3CODE_THREAD_ID="thread-1")
        self.run_script("init", "demo", env=env)

        result = self.run_script("status")

        state = self.state()
        self.assertEqual((state["schema"], state["slug"], state["owner"], state["phases"], state["tickets"]),
                         (1, "demo", "thread-1", {}, []))
        self.assertIn("Phase 1 grilling: not passed", result.stdout)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 1 grilling"])
        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: When no meaningful unresolved decision remains, run: {COMMAND} pass grilling "
            "--evidence <research file>"])
        events = (self.folder / "automode-events.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(events[0])["command"], "init")
        self.assertIn("must finish first", self.refused("init", "other"))

    def test_each_position_prints_its_steps_before_the_next_line(self):
        """#766: an agent can do the current phase from the view alone, also after a context summary."""
        result = self.run_script("init", "demo")
        steps = self.steps(result)
        research = self.folder.resolve() / "01_research.md"
        self.assertEqual(steps[0], "Steps of phase 1 grilling:")
        self.assertTrue(steps[1].startswith("1. Load the skill dev-skills:grill-with-research. Answer its questions "
                                            "and confirmations yourself"), steps)
        block = "\n".join(steps)
        self.assertIn(f"Write the research file {research}: one section, a heading of level 2 or more, for each "
                      'question, with the finding, the source, and one line in the form "- Status: verified" or '
                      '"- Status: assumed".', block)
        self.assertNotIn("Name the word status", block)  # #779: the word is prose outside a status line
        self.assertIn("Leave the phase when no meaningful unresolved decision remains and no pending research "
                      "could change one.", block)
        self.assertEqual(self.steps(self.run_script("status")), steps)
        (self.folder / "02_notes.md").write_text("notes\n")
        self.assertIn(f"Write the research file {self.folder.resolve() / '03_research.md'}:",
                      "\n".join(self.steps(self.run_script("status"))))
        (self.folder / "02_notes.md").unlink()

        steps = self.steps(self.run_script("pass", "grilling", "--evidence", str(self.research())))
        block = "\n".join(steps)
        self.assertEqual(steps[0], "Steps of phase 2 spec:")
        self.assertIn(f"Settle each conflict that no decision names with a reason in {research}", block)
        self.assertIn("the problem statement, the solution, a numbered list of user stories, the implementation "
                      "decisions, the testing decisions with the test seams, and what is out of scope", block)
        self.assertIn("the spec states what the check must block and its threat model: whom the check defends "
                      "against. When an ADR gives the threat model, the spec cites it. Where the check cannot decide "
                      "an input inside the threat model, it blocks: it fails closed.", block)
        self.assertIn(f"one open issue with the {LABEL} label", block)

        self.issues[10] = issue(10, subs=(issue(11, TICKET_BODY),))
        self.issues[11] = issue(11, TICKET_BODY)
        self.github()
        steps = self.steps(self.run_script("pass", "spec", "--issue", "10"))
        block = "\n".join(steps)
        self.assertEqual(steps[0], "Steps of phase 3 tickets:")
        self.assertIn("four sections with these headings: ## Parent, which references #10; ## What to build; "
                      "## Acceptance criteria; and ## Blocked by", block)
        self.assertNotIn("## Parent (#10)", block)
        self.assertIn("gh api -X POST repos/{owner}/{repo}/issues/10/sub_issues -F sub_issue_id=<id>", block)
        self.assertIn("lean_tests.py pin --record", block)
        self.assertIn("Leave the phase when the tickets cover the spec.", block)

        steps = self.steps(self.run_script("pass", "tickets"))
        block = "\n".join(steps)
        self.assertEqual(steps[0], "Steps of phase 4 for ticket #11:")
        self.assertIn(f"{COMMAND} ticket start 11", block)
        self.assertIn(f"Save git diff --binary <merge-base> as a patch in {self.folder.resolve()}.", block)

        steps = self.steps(self.run_script("ticket", "start", "11"))
        block = "\n".join(steps)
        self.assertEqual(steps[0], "Steps of phases 4 to 6 for ticket #11:")
        for text in ("Load the skill mattpocock-skills:tdd", f'python3 "{SCRIPTS / "run_suite.py"}" -- <suite command>',
                     f'python3 "{SCRIPTS / "avoid_terms.py"}" --base {self.head}',
                     "Load the skill mattpocock-skills:code-review", f"comparison commit {self.head}",
                     "Load the skill mattpocock-skills:pr", "Closes #11",
                     "gh pr view <PR> --json headRefOid --jq .headRefOid",
                     "gh pr review <PR> --comment --body-file <file>",
                     f"With the PR head checked out, run {COMMAND} status again, and copy the Verify: line",
                     "gh pr merge <PR> --match-head-commit <head SHA>",
                     f"{COMMAND} pass review 11 --head <reviewed head SHA> --record <review record file>",
                     f"{COMMAND} ticket permit 11 --pr <PR>", f"{COMMAND} ticket stop 11 --reason <text>",
                     "Name the comparison commit and the reviewed head by full SHA",
                     "Write the 40-character head SHA as a literal", "use no --auto, no cd before the command"):
            self.assertIn(text, block)
        self.assertEqual([line[:3] for line in steps[1:]], [f"{n}. " for n in range(1, len(steps))])

        self.issues[11] = issue(11, TICKET_BODY, state="CLOSED", prs=((20, "MERGED"),))
        self.github()
        result = self.run_script("status")
        steps = self.steps(result)
        block = "\n".join(steps)
        self.assertEqual(steps[0], "Steps of phases 7 and 8:")
        self.assertIn("Load the skill dev-skills:repo-cleanup, and give it the tickets (#11), the spec #10, and the "
                      "merged PRs (#20).", block)
        self.assertIn(f'python3 "{SCRIPTS / "open_closing_issues.py"}" 20', block)
        self.assertIn("navigation retrospective", block)
        self.assertEqual(self.lines(result, "Next:"), [f"Next: Do the steps above, then run: {COMMAND} finish"])

        result = self.run_script("finish")
        self.assertEqual(self.steps(result), [])

    def test_the_steps_keep_one_branch_and_wait_for_each_check_of_the_pr_head(self):
        """#780: a later ticket keeps the branch of the work tree. #777: the merge waits for each check of the head,
        and a session without a PR monitoring mechanism leaves the wait to the agent that delegated it."""
        self.through_tickets()

        start = "\n".join(self.steps(self.run_script("status")))
        work = "\n".join(self.steps(self.run_script("ticket", "start", "10")))

        self.assertIn("keep its branch: run git fetch origin and git reset --keep <default>, where <default> is the "
                      "default branch of origin, such as origin/master", start)
        self.assertLess(start.index("git reset --keep"), start.index(f"{COMMAND} ticket start 10"))
        self.assertIn("git push --force-with-lease=<branch>:<merged head SHA> origin HEAD:<branch>", work)
        self.assertIn("After each check of the PR head passes, get the full head SHA", work)
        self.assertIn("report the PR URL and the full head SHA, and end your turn; merge when the agent that "
                      "delegated you resumes you", work)
        self.assertNotIn("required checks", start + work)

    def rules(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        """Return the rule block of a view: the lines after its title line, up to the Current: line."""
        out = result.stdout.splitlines()
        titles = [index for index, line in enumerate(out) if line.startswith("Rules of this position, from ")]
        if not titles:
            return []
        self.assertEqual(len(titles), 1, result.stdout)
        self.assertEqual(out[titles[0]], f"Rules of this position, from {RULES_FILE} ({COMMAND} rules <part> "
                                         "prints any part):")
        return out[titles[0] + 1:[index for index, line in enumerate(out) if line.startswith("Current: ")][0]]

    def test_each_position_prints_its_phase_rules_word_for_word(self):
        """#773: each view prints the phase rules of its position, as the file holds them, before Current:."""
        printed: set[str] = set()

        def check(result: subprocess.CompletedProcess[str], *titles: str) -> None:
            block = self.rules(result)
            self.assertEqual(block, expected_rules(*titles))
            self.assertLessEqual(len(" ".join(block).split()), VIEW_WORD_LIMIT)
            printed.update(titles)

        planning = ("Plan and decide", "Phases and completion checks")
        check(self.run_script("init", "demo"), *planning, "Phase 1: Grilling")
        check(self.run_script("status"), *planning, "Phase 1: Grilling")
        check(self.run_script("pass", "grilling", "--evidence", str(self.research())), *planning, "Phase 2: Spec")
        self.issues[10] = issue(10, subs=(issue(11, TICKET_BODY),))
        self.issues[11] = issue(11, TICKET_BODY)
        self.github()
        check(self.run_script("pass", "spec", "--issue", "10"), *planning, "Phase 3: Tickets")
        check(self.run_script("pass", "tickets"), "Phases and completion checks", "Phase 4: Implement",
              "Sub-agent briefs")
        result = self.run_script("ticket", "start", "11")
        check(result, "Phases and completion checks", "Phase 4: Implement", "Phase 5: Review", "Phase 6: PR",
              "The automode hook", "When work changes or waits", "Sub-agent briefs")
        self.assertIn(f'`python3 "{SCRIPTS / "avoid_terms.py"}" --base <comparison commit>`', result.stdout)
        self.assertNotIn("<plugin-root>", result.stdout)
        self.assertIn("The rules of phase 5 above say which findings block", "\n".join(self.steps(result)))
        self.issues[11] = issue(11, TICKET_BODY, state="CLOSED", prs=((20, "MERGED"),))
        self.github()
        result = self.run_script("status")
        check(result, "Phases and completion checks", "Phase 7: Cleanup", "Phase 8: Retro", "Finish")
        self.assertIn("navigation retrospective of the phase 8 rules above", "\n".join(self.steps(result)))
        self.assertEqual(self.rules(self.run_script("finish")), [])
        self.assertEqual(printed, set(rule_parts()))

    def test_rules_print_any_part_without_a_run(self):
        """#773: a leader that runs only the retrospective prints its rules outside a run and a Git working tree."""
        outside = self.tmp / "outside"
        outside.mkdir()
        retro = self.run_script("rules", "retro", cwd=outside).stdout.splitlines()[1:]
        self.assertEqual(retro, expected_rules("Phase 8: Retro"))
        self.assertEqual(self.run_script("rules", "8", cwd=outside).stdout.splitlines()[1:], retro)
        self.assertEqual(self.run_script("rules", "5", "finish", cwd=outside).stdout.splitlines()[1:],
                         expected_rules("Phase 5: Review", "Finish"))
        listing = self.run_script("rules", cwd=outside).stdout.splitlines()
        self.assertEqual(listing[1], f"Phase rules of matt-automode, from {RULES_FILE}. Print parts with: {COMMAND} "
                                     "rules <part> ..., where <part> is a key or a phase number:")
        self.assertIn("retro (8): Phase 8: Retro", listing)
        self.assertEqual(len(listing[2:]), len(rule_parts()))
        for part in ("9", "0", "bogus"):
            with self.subTest(part=part):
                result = subprocess.run([sys.executable, str(SCRIPT), "rules", part], cwd=outside, env=self.env,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(f"unknown part {part}", result.stderr)

    def test_a_missing_rules_file_does_not_stop_the_view(self):
        plugin = self.tmp / "plugin"
        shutil.copytree(SCRIPTS, plugin / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        script = plugin / "scripts" / "matt_automode.py"

        def run(*args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([sys.executable, str(script), *args], cwd=self.repo, env=self.env,
                                  capture_output=True, text=True, timeout=60)

        result = run("rules", "retro")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("matt_automode: cannot read the phase rules", result.stderr)
        result = run("init", "demo")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([line for line in result.stdout.splitlines() if line.startswith("Rules")],
                         [f"Rules: cannot print them: cannot read the phase rules "
                          f"{plugin / 'references' / 'matt-automode-rules.md'}: [Errno 2] No such file or directory: "
                          f"'{plugin / 'references' / 'matt-automode-rules.md'}'"])
        self.assertTrue(result.stdout.splitlines()[-1].startswith("Next: "))

    def test_status_without_a_run_names_init(self):
        result = self.run_script("status")

        self.assertEqual(result.stdout.splitlines()[1:], [
            f"No open automode run in {self.repo.resolve() / '.scratch'}.", f"Next: run: {COMMAND} init <slug>"])
        self.assertIn("no open automode run", self.refused("pass", "spec", "--issue", "10"))

    def test_replay_480_pass_grilling_needs_a_complete_research_file(self):
        """#480: a worker marked grilling done without running it."""
        self.run_script("init", "demo")
        missing = self.folder / "01_research.md"

        reason = self.refused("pass", "grilling", "--evidence", str(missing))
        self.assertIn("is not a file", reason)
        self.assertIn("one section, a heading of level 2 or more, for each question, with the finding, the source, "
                      "and one line in the form '- Status: verified' or '- Status: assumed'", reason)
        self.assertNotIn("grill-with-research says", reason)
        self.research("# Notes\n\nGrilling is done.\n")
        self.assertIn("it has no question section", self.refused("pass", "grilling", "--evidence", str(missing)))
        self.research(RESEARCH + "\n## Q3\n\n- Status: pending\n\n## Q4\n\n- Status: decided\n")
        reason = self.refused("pass", "grilling", "--evidence", str(missing))
        self.assertIn("line 16 has the status pending", reason)
        self.assertIn("line 20 has the status decided, which is not verified", reason)
        self.assertNotIn("grilling", self.state()["phases"])

        self.research()
        result = self.run_script("pass", "grilling", "--evidence", str(missing))

        record = self.state()["phases"]["grilling"]
        self.assertEqual((record["kind"], record["evidence"]), ("attested", "01_research.md"))
        self.assertIn("Passed phase 1 grilling: 2 sections and 2 statuses, each verified or assumed.",
                      result.stdout)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 2 spec"])
        self.assertIn("already passed", self.refused("pass", "grilling", "--evidence", str(missing)))

    def test_pass_grilling_refuses_each_status_that_it_cannot_read(self):
        """The accept rule: a line with no word before the word status is a status line, in one form, outside code."""
        self.run_script("init", "demo")
        form = ("line 13 is a status line in a form that the script cannot read; write it as '- Status: verified', "
                "or, in prose, put a word before the word status")
        heading, code = "line 13 is a heading that reads as a status line", "line 14 is a status line inside a code"
        cases = {
            "Status words: verified, pending.\n": form,
            "- Status - unresolved\n": form,
            "Status:pending\n": form,
            "status - pending\n": form,
            "*Status:* pending\n": form,
            # Review of #779: no mark of any kind before the word makes a line prose; only a word does.
            "> Status: pending\n": form,
            "- [ ] Status: pending\n": form,
            "***Status:*** pending\n": form,
            "⏳ Status: pending\n": form,
            "<b>Status</b>: pending\n": form,
            "​Status: pending\n": form,
            "Ｓtatus: pending\n": form,
            "<!-- Status: pending -->\n": form,
            "| Status | pending |\n": form,
            "- Status: verified (code); the split is pending.\n": "line 13 names pending after its status",
            "1. Status: unresolved\n": "line 13 has the status unresolved",
            "```\n- Status: verified\n```\n": code,
            "```\n> Status: pending\n```\n": code,
            "## Q3\n\n- Finding: open.\n": "the section at line 13 (## Q3) has no status line",
            "## Q3\n\n| Q3 | Status | verified |\n": "the section at line 13 (## Q3) has no status line",
            "## Status\n": heading,
            "### **Status:** pending\n": heading,
            "### ***Status:*** pending\n": heading,
            "### `Status`: pending\n": heading,
        }
        for tail, problem in cases.items():
            with self.subTest(tail=tail):
                path = self.research(RESEARCH + tail)
                self.assertIn(problem, self.refused("pass", "grilling", "--evidence", str(path)))
        self.assertNotIn("grilling", self.state()["phases"])
        # The open point of #779: a word before the word status makes prose, also in a table cell. Its section still
        # needs a status line that the script reads.
        path = self.research(RESEARCH + "| Q2 | Status | pending |\nCurrent status: see the table.\n\n## Q3\n\n"
                             "### Q3a\n\n- STATUS: Verified, from the tests.\n\n## Q4\n\n__Status__: assumed\n")
        self.assertIn("5 sections and 4 statuses", self.run_script("pass", "grilling", "--evidence", str(path)).stdout)

    def test_replay_779_pass_grilling_reads_the_word_status_in_prose(self):
        """#779: a worker reworded two prose lines that named the word status before pass grilling took the file."""
        self.run_script("init", "demo")
        path = self.research(
            "# Research\n\nRun automode-status-guidance, 2026-12-03, at origin/master 7ce186a.\n\n"
            "## Q1 The status command\n\n- Finding: it prints the steps (the rule names the word\n"
            "outside a status line.)\n- Status: verified\n\n"
            "## Q2 Git status\n\n```\nmatt_automode.py status\ngit status --short\n```\n\n"
            "**Status:** assumed, after the status of the PR.\n")

        result = self.run_script("pass", "grilling", "--evidence", str(path))

        self.assertIn("Passed phase 1 grilling: 2 sections and 2 statuses, each verified or assumed.", result.stdout)

    def test_pass_spec_needs_grilling_and_an_open_labeled_issue(self):
        self.run_script("init", "demo")
        calls = self.gh_calls()
        self.assertIn("phase 2 spec needs the record of phase 1 grilling",
                      self.refused("pass", "spec", "--issue", "10"))
        self.assertEqual(self.gh_calls(), calls)
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        self.issues.update({11: issue(11, labels=()), 12: issue(12, state="CLOSED")})
        self.github()

        self.assertIn("issue #9 does not exist in o/r", self.refused("pass", "spec", "--issue", "9"))
        self.assertIn("has no ready-for-agent label", self.refused("pass", "spec", "--issue", "11"))
        self.assertIn("the spec #12 is closed", self.refused("pass", "spec", "--issue", "12"))
        result = self.run_script("pass", "spec", "--issue", "10")

        self.assertEqual(self.state()["phases"]["spec"]["issue"], 10)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 3 tickets"])

    def test_pass_tickets_checks_each_sub_issue(self):
        bad = issue(11, "## Parent\n\n#99\n\n## What to build\n\nA thing.\n", labels=())
        self.through_tickets_until_spec(subs=(bad, issue(12, TICKET_BODY)))

        reason = self.refused("pass", "tickets")

        for problem in ("#11 has no ## Acceptance criteria section", "#11 has no ## Blocked by section",
                        "#11: the ## Parent section names #99, not the spec #10",
                        "#11 has no ready-for-agent label"):
            self.assertIn(problem, reason)
        self.assertNotIn("#12", reason)
        self.assertNotIn("tickets", self.state()["phases"])

        self.issues[11] = issue(11, TICKET_BODY)
        self.issues[10] = issue(10, subs=(self.issues[11],))
        self.github()
        self.run_script("pass", "tickets")
        self.assertEqual(self.state()["tickets"], [{"number": 11, "state": "planned"}])

        self.issues[12] = issue(12, TICKET_BODY)
        self.issues[10] = issue(10, subs=(self.issues[11], self.issues[12]))
        self.github()
        result = self.run_script("pass", "tickets")

        self.assertIn("New tickets: #12.", result.stdout)
        self.assertEqual([t["number"] for t in self.state()["tickets"]], [11, 12])
        self.assertEqual(self.lines(result, "Next:"), [f"Next: run: {COMMAND} ticket start 11"])

    def through_tickets_until_spec(self, subs: tuple[dict, ...]) -> None:
        self.issues[10] = issue(10, subs=subs)
        self.github()
        self.run_script("init", "demo")
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        self.run_script("pass", "spec", "--issue", "10")

    def test_a_spec_without_sub_issues_is_its_own_ticket(self):
        self.through_tickets()

        self.assertEqual(self.state()["tickets"], [{"number": 10, "state": "planned"}])
        self.assertEqual(self.lines(self.run_script("status"), "Next:"),
                         [f"Next: run: {COMMAND} ticket start 10"])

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
        self.assertIn("1 of 5 checks failed", result.stderr)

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

    def test_ticket_start_fails_while_a_blocker_has_no_merged_pr(self):
        blocker = issue(13, prs=((21, "OPEN"),))
        self.issues[13] = blocker
        self.through_tickets(subs=(issue(11, TICKET_BODY, blocked_by=(blocker,)),))

        result = self.run_script("ticket", "start", "11", code=1)

        self.assertIn("FAIL blocker #13: no merged PR closes it; closing PRs: #21 (OPEN)", result.stdout)
        self.assertIn("#12 is not a ticket of this run", self.refused("ticket", "start", "12"))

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

    def test_init_at_the_same_time_leaves_one_open_run(self):
        runs = [subprocess.Popen([sys.executable, str(SCRIPT), "init", f"run-{n}"], cwd=self.repo, env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in range(6)]
        codes = sorted(run.wait(timeout=60) for run in runs)
        for run in runs:
            run.stdout.close()
            run.stderr.close()

        self.assertEqual(codes, [0, 1, 1, 1, 1, 1])
        self.assertEqual(len(list((self.repo / ".scratch").glob("*/automode.json"))), 1)

    def test_a_second_open_run_or_an_unknown_schema_is_refused(self):
        self.run_script("init", "demo")
        state = self.state()
        other = self.repo / ".scratch" / "copy"
        other.mkdir()
        (other / "automode.json").write_text(json.dumps(state))
        self.assertIn("more than one open run", self.refused("status"))
        (other / "automode.json").write_text(json.dumps({**state, "schema": True}))
        self.assertIn("unknown run state schema", self.refused("status"))

    def test_finish_closes_the_run_after_phase_three(self):
        self.run_script("init", "demo")
        self.assertIn("finish needs the record of phase 1 grilling", self.refused("finish"))
        self.through_tickets_after_init()
        self.issues[10] = issue(10, state="CLOSED", prs=((20, "MERGED"),))
        self.github()

        result = self.run_script("finish")

        self.assertTrue(self.state()["finished"])
        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: none. To start another run in this working tree, run: {COMMAND} init <slug>"])
        self.assertIn("No open automode run", self.run_script("status").stdout)
        self.assertIn("already holds a finished run", self.refused("init", "demo"))
        self.run_script("init", "second")

    def through_tickets_after_init(self) -> None:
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

    def started_after_tickets(self) -> str:
        """Start ticket #10 after phases 1 to 3, and commit a change; return the new head."""
        self.run_script("ticket", "start", "10")
        (self.repo / "a.py").write_text("a = 2\n")
        self.git("commit", "-q", "-am", "change")
        return self.git("rev-parse", "HEAD")

    def test_the_run_follows_its_planning_folder_through_a_rename(self):
        self.run_script("init", "demo")
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        subprocess.run([sys.executable, str(SCRIPTS / "planning_folder.py"), "demo", "--issue", "10"],
                       cwd=self.repo, env=self.env, capture_output=True, text=True, check=True)

        result = self.run_script("status")

        renamed = self.repo.resolve() / ".scratch" / "10-demo"
        self.assertIn(f"Folder: {renamed}", result.stdout)
        self.assertIn(f"evidence {renamed / '01_research.md'})", result.stdout)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 2 spec"])

    # Sandbox probes (#874): a sandbox, such as the Codex profile, can block Git writes and the network.

    def sandbox(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        """Return the sandbox block of a view: its title line, then its command lines."""
        out = result.stdout.splitlines()
        titles = [index for index, line in enumerate(out) if line.startswith("Sandbox: ")]
        if not titles:
            return []
        self.assertEqual(len(titles), 1, result.stdout)
        end = titles[0] + 1
        while end < len(out) and out[end].startswith("- "):
            end += 1
        self.assertLess(titles[0], out.index([line for line in out if line.startswith("Current: ")][0]))
        return out[titles[0]:end]

    def read_only_git(self) -> Path:
        """Make the Git common folder read-only until the test ends; return it."""
        if os.geteuid() == 0:
            self.skipTest("root writes a read-only folder")
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        common.chmod(0o555)
        self.addCleanup(common.chmod, 0o755)
        return common

    def test_init_and_status_print_no_sandbox_block_when_both_probes_pass(self):
        result = self.run_script("init", "demo")
        self.assertEqual(self.sandbox(result), [])
        self.assertEqual(self.gh_calls(), 1)
        self.assertEqual(self.sandbox(self.run_script("status")), [])
        self.assertEqual(self.gh_calls(), 2)
        calls = [json.loads(line) for line in (self.tmp / "gh.log").read_text().splitlines()]
        self.assertEqual([call[:2] for call in calls], [["api", "graphql"]] * 2)
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.assertEqual([name for name in os.listdir(common) if "probe" in name], [])

    def test_each_blocked_probe_names_the_commands_that_need_a_run_outside_the_sandbox(self):
        common = self.read_only_git()
        git_reason = f"this session cannot write the Git common folder {common} (Permission denied)"
        network_reason = "this session cannot read GitHub (gh api graphql failed: gh: network down)"
        title = ("Sandbox: {reasons}. Each command below {needs}, so it needs a run outside the sandbox. Ask for "
                 "all of them now, in one numbered decision with the exact command of each. \"each\" marks a "
                 "command that runs more than once:")
        self.github({"fail": "gh: network down"})
        both = self.sandbox(self.run_script("init", "demo"))
        self.assertEqual(both[0], title.format(reasons=f"{git_reason}, and {network_reason}",
                                               needs="writes Git or uses the network"))
        self.assertEqual(self.sandbox(self.run_script("status")), both)

        self.github()
        only_git = self.sandbox(self.run_script("status"))
        self.assertEqual(only_git[0], title.format(reasons=git_reason, needs="writes Git"))
        common.chmod(0o755)
        self.github({"fail": "gh: network down"})
        only_network = self.sandbox(self.run_script("status"))
        self.assertEqual(only_network[0], title.format(reasons=network_reason, needs="uses the network"))
        self.github()
        self.assertEqual(self.sandbox(self.run_script("status")), [])

        run_suite = f'python3 "{SCRIPTS / "run_suite.py"}" -- <suite command>'
        # A command that runs once for each ticket, or again after a fix, starts with "each".
        writes = ("each git commit, also git commit --amend", run_suite, "each git fetch origin",
                  "each git reset --keep <default>", "each git reset --hard <ref>", "git apply --3way <patch>",
                  "each git push", "each git rebase <default>", "lean_tests.py pin --record", "dev-skills:repo-cleanup")
        reads = (f"{COMMAND} pass spec --issue <N>", f"{COMMAND} pass tickets", f"each {COMMAND} ticket start <N>",
                 f"each {COMMAND} ticket permit <N> --pr <PR>", f"each {COMMAND} status", f"{COMMAND} finish",
                 "gh issue create", "gh api", "each gh pr create", "each gh pr view", "each gh pr review",
                 "each gh pr merge <PR> --match-head-commit <head SHA>", "each gh issue close", "gh pr comment",
                 f'python3 "{SCRIPTS / "open_closing_issues.py"}" <PR>...', "each git fetch origin", "each git push")
        for lines, needed, absent, need in ((only_git, writes, ("pass spec", "gh issue create"), "writes Git"),
                                            (only_network, reads, ("each git commit", "run_suite.py"),
                                             "uses the network")):
            block = "\n".join(lines)
            for text in needed:
                self.assertIn(text, block)
            for text in absent:
                self.assertNotIn(text, block)
            for line in lines[1:]:
                self.assertRegex(line, r"^- (Phase [2-8]|Finish): .+ \((writes Git|uses the network|writes Git and "
                                       r"uses the network)\)$")
                self.assertIn(need, line)
        self.assertIn(f"- Phase 4: each run of {run_suite}, whose suite lock is in the Git common folder (writes Git)",
                      only_git)
        self.assertEqual(sorted(both[1:]), sorted(set(only_git[1:]) | set(only_network[1:])))
        phases = [line.split(":")[0] for line in both[1:]]
        self.assertEqual(phases, sorted(phases, key=lambda phase: phase.replace("Finish", "Phase 9")))

    def test_the_sandbox_block_names_the_current_and_later_positions(self):
        self.through_tickets(subs=(issue(11, TICKET_BODY), issue(12, TICKET_BODY)))
        self.run_script("ticket", "start", "11")
        self.read_only_git()

        block = "\n".join(self.sandbox(self.run_script("status")))

        self.assertIn("each git commit", block)
        self.assertIn("dev-skills:repo-cleanup", block)
        self.assertIn("git reset --keep <default>", block)  # phase 4 of ticket #12
        self.assertNotIn("lean_tests.py pin --record", block)  # phase 3 is done
        self.assertLess(block.index("each git commit"), block.index("git reset --keep"))

        self.run_script("ticket", "stop", "12", "--reason", "out of scope")
        self.assertNotIn("git reset --keep", "\n".join(self.sandbox(self.run_script("status"))))
        self.github({"fail": "gh: network down"})
        block = "\n".join(self.sandbox(self.run_script("status")))
        self.assertIn("git reset --keep", block)  # the position is unknown, so phases 4 to 8 count
        self.assertIn(f"{COMMAND} ticket start <N>", block)


def load_step_script():
    """Import matt_automode.py, with its folder on sys.path for its sibling modules."""
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("matt_automode_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


# Git commands that only read; each other git command in STEPS counts as a Git write.
GIT_READS = frozenset({"merge-base", "diff", "log", "show", "rev-parse", "status", "ls-tree", "cat-file", "rev-list"})
# Step-script commands that neither read GitHub nor write Git.
LOCAL_COMMANDS = frozenset({"pass grilling", "pass review", "ticket stop", "rules"})
# STEPS values that are facts of the run, not commands.
FACT_VALUES = frozenset({"ticket", "spec", "comparison", "folder", "research", "tickets", "prs", "pr_numbers",
                         "command", "avoid_terms"})
# The fixed prose forms of STEPS that name a Git write or a network use, and the command that each needs.
PROSE = ((r"\bCommit the changes\b|\bfix, commit\b", "git commit"), (r"\bPush the branch\b", "git push"),
         (r"\bPublish the spec\b|\bPublish each ticket\b", "gh issue create"), (r"\bread it back\b", "gh issue view"),
         (r"\bopen the PR\b", "gh pr create"), (r"\bdev-skills:repo-cleanup\b", "repo-cleanup"),
         (r"\bClose a ticket by hand\b|\bClose #\{spec\}", "gh issue close"),
         (r"\bpost its record on the last merged PR\b", "gh pr comment"),
         (r"\blean_tests\.py pin --record\b", "lean_tests.py pin --record"))


def missing_commands(steps: dict, table: dict) -> list[str]:
    """Return each command of STEPS that writes Git or uses the network and that the table of its position lacks."""
    missing = []
    for key, texts in steps.items():
        text = " ".join(texts)
        entries = " ".join(command for _, _, command in table.get(key, ()))
        needed = [f"git {verb}" for verb in re.findall(r"\bgit (reset --\w+|[a-z][a-z-]*)", text)
                  if verb not in GIT_READS]
        needed += [f"gh {name}" for name in re.findall(r"\bgh (api|[a-z]+ [a-z]+)\b", text)]
        needed += [f"{{command}} {name}" for name in re.findall(
            r"\{command\} (pass [a-z]+|ticket [a-z]+|[a-z]+)", text) if name not in LOCAL_COMMANDS]
        needed += [f"{{{name}}}" for _, name, _, _ in string.Formatter().parse(text)
                   if name and name not in FACT_VALUES]
        needed += [command for pattern, command in PROSE if re.search(pattern, text)]
        missing += [f"{key}: {command}" for command in dict.fromkeys(needed) if command not in entries]
    return missing


class SandboxCommandTableTest(unittest.TestCase):
    """#874: the table of the commands that write Git or use the network covers each such command of STEPS."""

    def test_each_steps_command_that_writes_git_or_uses_the_network_is_in_the_table(self):
        module = load_step_script()

        self.assertEqual(set(module.SANDBOX_COMMANDS), set(module.STEPS))
        self.assertEqual(missing_commands(module.STEPS, module.SANDBOX_COMMANDS), [])
        steps = {**module.STEPS, "work": module.STEPS["work"] + ("Run git cherry-pick <sha>, then gh run list.",)}
        self.assertEqual(missing_commands(steps, module.SANDBOX_COMMANDS),
                         ["work: git cherry-pick", "work: gh run list"])
        table = {**module.SANDBOX_COMMANDS, "work": module.SANDBOX_COMMANDS["work"][1:]}
        self.assertEqual(missing_commands(module.STEPS, table), ["work: {run_suite}"])
        for key, entries in module.SANDBOX_COMMANDS.items():
            for phase, needs, command in entries:
                with self.subTest(key=key, command=command):
                    self.assertRegex(phase, r"^(Phase [1-8]|Finish)$")
                    self.assertTrue(needs and set(needs) <= {module.WRITES_GIT, module.USES_NETWORK})
                    command.format(command="", run_suite="", open_closing="")

    def test_the_github_probe_counts_each_read_that_fails_or_times_out_as_cannot(self):
        module = load_step_script()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        gh = folder / "gh"
        answer = "#!/bin/sh\necho '{\"data\": {\"repository\": %s}}'\n"
        cases = (("#!/bin/sh\nexec /bin/sleep 30\n", 0o755, "gh api graphql gave no answer in 0.5 s"),
                 (answer % "{}", 0o644, "gh cannot run: Permission denied"),
                 (answer % "{}", 0o755, "gh api graphql gave an answer without the repository name"),
                 (answer % '{"nameWithOwner": "o/r"}', 0o755, None))
        for script, mode, expected in cases:
            with self.subTest(expected=expected):
                gh.write_text(script)
                gh.chmod(mode)
                # Only this folder is on PATH, so no other gh runs.
                with mock.patch.dict(os.environ, {"PATH": str(folder)}):
                    begin = time.monotonic()
                    problem = module.github_problem(seconds=0.5)

                self.assertLess(time.monotonic() - begin, 10)
                self.assertEqual(problem, expected)


if __name__ == "__main__":
    unittest.main()
