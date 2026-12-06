"""The steps that the step script prints: the usage examples of --help, and the step block of each position."""

from __future__ import annotations

import subprocess
import sys
import unittest

from matt_automode_support import COMMAND, LABEL, SCRIPT, SCRIPTS, TICKET_BODY, StepScriptCase, issue


class MattAutomodeHelpTests(unittest.TestCase):
    def test_usage_examples_name_the_installed_step_script(self):
        help_text = subprocess.check_output([sys.executable, str(SCRIPT), "--help"], text=True)
        for command in ("init", "status", "pass grilling", "pass spec", "pass tickets", "ticket start",
                        "pass review", "ticket permit", "ticket stop", "finish", "rules"):
            with self.subTest(command=command):
                self.assertIn(f'python3 "<plugin-root>/scripts/matt_automode.py" {command}', help_text)


class AutomodeStepsTests(StepScriptCase):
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


if __name__ == "__main__":
    unittest.main()
