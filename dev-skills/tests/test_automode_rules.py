"""The phase rules that the step script prints: the rules of each position word for word, the rules command
without a run, and a view without the rules file."""

from __future__ import annotations

import shutil
import subprocess
import sys
import unittest

from matt_automode_support import COMMAND, SCRIPT, SCRIPTS, TICKET_BODY, StepScriptCase, issue


# The phase rules (#773): one file for the three hosts, one part for each level 2 heading. The rules that one view
# prints stay within this word limit, so that each call costs a bounded part of the context.
RULES_FILE = SCRIPTS.parent / "references" / "matt-automode-rules.md"
VIEW_WORD_LIMIT = 1500
# #965: phase 5 reads the root REVIEW.md of the comparison commit, as the managed Code Review of Claude Code reads it
# from the base branch.
REVIEW_FILE_RULE = (
    "When the comparison commit has a root `REVIEW.md`, the Standards reviewer uses only "
    "`git show <comparison commit>:REVIEW.md`, not the head copy.",
    "Of that copy's review rules, only a broken Important rule is a broken cited rule.",
    "When the comparison commit has none, the reviewer reads the files at the head.",
)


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


class AutomodeRulesTests(StepScriptCase):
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
        self.assertEqual(self.run_script("rules", "retro").stdout.splitlines()[1:], retro)
        self.assertFalse((self.repo / ".scratch").exists())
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

    def test_phase_five_reads_review_md_at_the_comparison_commit(self):
        """#965: a branch that changes REVIEW.md does not change the rules of its own review."""
        printed = " ".join(" ".join(self.run_script("rules", "5").stdout.splitlines()[1:]).split())
        blocking_list = printed.index("Only these findings block:")
        for sentence in REVIEW_FILE_RULE:
            with self.subTest(sentence=sentence):
                self.assertGreater(printed.find(sentence), blocking_list)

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


if __name__ == "__main__":
    unittest.main()
