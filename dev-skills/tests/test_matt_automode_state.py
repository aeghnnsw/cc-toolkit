"""Command-line checks for matt_automode.py, the step script of matt-automode (#752).

Each check runs the script as a process with a fake gh (fake_gh.py) that answers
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
        self.github()
        self.folder = self.repo / ".scratch" / f"{datetime.date.today():%Y%m%d}-demo"

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True,
                              text=True, check=True).stdout.strip()

    def github(self, data: dict | None = None) -> None:
        data = data or {"graphql": {"nameWithOwner": REPO,
                                    "issues": {str(n): i for n, i in self.issues.items()}}}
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
        self.assertIn("Where the check cannot decide, it blocks: it fails closed.", block)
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
        self.assertIn("phase 2 spec needs the record of phase 1 grilling",
                      self.refused("pass", "spec", "--issue", "10"))
        self.assertEqual(self.gh_calls(), 0)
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

        reason = self.refused("ticket", "start", "10")

        self.assertIn("ticket start needs the record of phase 1 grilling", reason)
        self.assertEqual(self.gh_calls(), 0)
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
            "Next: Do the steps above for #11. This script does not record phases 5 and 6 yet. After the merge, "
            f"run: {COMMAND} status"])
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


if __name__ == "__main__":
    unittest.main()
