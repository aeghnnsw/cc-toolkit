"""The judgment phases 1 to 3: pass grilling reads the research file, pass spec checks the spec issue, and pass
tickets checks each sub-issue."""

from __future__ import annotations

import unittest

from matt_automode_support import COMMAND, RESEARCH, TICKET_BODY, StepScriptCase, issue


class AutomodePhasesTests(StepScriptCase):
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

    def test_pass_tickets_requires_sections_in_the_ticket_body_even_if_a_comment_has_them(self):
        body, heading, content = TICKET_BODY.partition("## Blocked by")
        ticket = issue(11, body)
        ticket["comments"] = {"nodes": [{"body": heading + content}]}
        self.through_tickets_until_spec(subs=(ticket,))

        reason = self.refused("pass", "tickets")

        self.assertIn("#11 has no ## Blocked by section in the ticket body", reason)

    def test_pass_tickets_reads_the_real_parent_after_fenced_examples(self):
        for number, fence in ((11, "```"), (12, "~~~")):
            example = f"{fence}markdown\n## Parent\n#99\n{fence}\n"
            self.issues[number] = issue(number, example + TICKET_BODY)
        self.through_tickets_until_spec(subs=(self.issues[11], self.issues[12]))

        self.run_script("pass", "tickets")

        self.assertEqual(self.state()["phases"]["tickets"]["tickets"], [11, 12])

    def test_pass_tickets_rejects_a_required_heading_found_only_in_code(self):
        body = TICKET_BODY.replace("## Blocked by", "```markdown\n## Blocked by") + "```\n"
        self.through_tickets_until_spec(subs=(issue(11, body),))

        reason = self.refused("pass", "tickets")

        self.assertIn("#11 has no ## Blocked by section in the ticket body", reason)

    def test_a_fenced_list_item_cannot_hide_an_invalid_parent(self):
        example = "1. ```markdown\n   ## Parent\n   #10\n   ```\n\n"
        body = example + TICKET_BODY.replace("#10", "other/r#13")
        self.through_tickets_until_spec(subs=(issue(11, body),))

        reason = self.refused("pass", "tickets")

        self.assertIn("#11: ## Parent section: other/r#13 is in another repository", reason)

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


if __name__ == "__main__":
    unittest.main()
