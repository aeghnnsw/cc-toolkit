"""Contract checks for panel-review.

Issue #716 sets the design: four panelists by default from the enabled providers, named by model line and not
by model ID; two rounds by default, the first one blind; a vote in each later round on one numbered list without
panelist names; a report from the last round only, in the sections Panel, Agreed, Split, and Rejected; no
substitute for a panelist that fails; and at most 40 lines in each SKILL.md copy, frontmatter included, with no
reference files. tests/test_host_copies.py compares the copies.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("skills", "codex-skills", "antigravity-skills")
LINE_LIMIT = 40
MODEL_ID = re.compile(r"\b(?:claude-[a-z]+|gpt)-\d(?:[\w.-]*\w)?")
# The decisions of #716 that the text states, each as words that the body holds.
DECISIONS = {
    "four panelists by default": "Choose four panelists",
    "caller's models first": "the models that the caller names",
    "model lines, not IDs": "such as Claude Opus and Sonnet and GPT Sol and Astra, at high effort",
    "providers from T3": "`orchestrator_capabilities`",
    "one T3 child task per panelist": "`delegate_task`",
    "blind first round": "Round 1 is blind",
    "list without names": "one numbered list without panelist names",
    "vote on each finding": "accepts or rejects each finding with a one-line reason",
    "two rounds by default": "Run two rounds, or the number that the caller names",
    "no substitute": "no retry and no substitute",
    "too few answers": "With fewer than two answers, report BLOCKED.",
    "last round only": "Report from the last round only",
    "no view of its own": "add no view of your own",
}
SECTIONS = ("- Panel:", "- Agreed:", "- Split:", "- Rejected:")


def split_skill(path: Path) -> tuple[dict[str, str], str]:
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = {}
    for line in header.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    return fields, body


def words(text: str) -> str:
    return " ".join(text.split())


class PanelReviewTest(unittest.TestCase):
    def copies(self) -> dict[str, Path]:
        return {host: PLUGIN_ROOT / host / "panel-review" / "SKILL.md" for host in HOSTS}

    def test_each_host_has_a_short_copy_with_no_reference_files(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                self.assertTrue(path.is_file(), path)
                count = len(path.read_text(encoding="utf-8").splitlines())
                self.assertLessEqual(count, LINE_LIMIT, f"{path} has {count} lines")
                extra = {p.relative_to(path.parent).as_posix() for p in path.parent.rglob("*") if p.is_file()}
                self.assertEqual(extra, {"SKILL.md"})

    def test_agents_and_skills_can_start_it(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                fields, _ = split_skill(path)
                self.assertEqual(fields["name"], "panel-review")
                self.assertNotIn("disable-model-invocation", fields)
                self.assertIn("Not for implementation.", fields["description"])

    def test_the_body_states_each_decision(self) -> None:
        for host, path in self.copies().items():
            body = words(split_skill(path)[1])
            for decision, text in DECISIONS.items():
                with self.subTest(host=host, decision=decision):
                    self.assertIn(text, body)

    def test_the_report_has_the_sections_in_order(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                body = split_skill(path)[1]
                places = [body.find(section) for section in SECTIONS]
                self.assertNotIn(-1, places, body)
                self.assertEqual(places, sorted(places))
                self.assertNotIn("- Missing:", body)

    def test_the_text_names_no_model_id(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                self.assertEqual(MODEL_ID.findall(path.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
