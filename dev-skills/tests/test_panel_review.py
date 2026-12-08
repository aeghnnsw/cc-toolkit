"""Contract checks for panel-review.

Issue #716 sets the design: four panelists by default, the caller's models first, then models of the enabled
providers, named by model line and not by model ID; two rounds by default, the first one blind; a vote in each
later round on one numbered list without panelist names; a report in the final message, from the last round
only, in the sections Panel, Agreed, Split, and Rejected, with no score; no substitute for a panelist that fails;
and at most 40 lines in each SKILL.md copy, frontmatter included, with no reference files.
A panelist is flagged also when T3 Code moved its flagged session to another model: the run of its thread then has
an executedModel that is set and differs from its model. The panel session leaves it out, also with an answer, asks
nobody about the model or effort of a panelist, and names each panelist that it left out in the Panel section.
tests/test_host_copies.py compares the copies and pins the invocation policy.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("skills", "codex-skills", "antigravity-skills")
LINE_LIMIT = 40
MODEL_ID = re.compile(r"\b(?:claude-[a-z]+|gpt)-\d(?:[\w.-]*\w)?")
# The decisions that the text states, each as words that the body holds: first those of #716, then the rules for a
# panelist that T3 Code moved to another model.
DECISIONS = {
    "four panelists by default": "Choose four panelists",
    "caller's models first": "first the models that the caller names, then flagship models",
    "spread over the providers": "flagship models across enabled providers in `orchestrator_capabilities`",
    "model lines, not IDs": "such as Claude Opus and Sonnet and GPT Sol and Astra, at high effort",
    "providers from T3": "`orchestrator_capabilities`",
    "one T3 child task per panelist": "`delegate_task`",
    "blind first round": "Round 1 is blind",
    "list without names": "one numbered list without panelist names",
    "vote on each finding": "accepts or rejects each finding with a one-line reason",
    "two rounds by default": "Run two rounds, or the number that the caller names",
    "no substitute": "no retry and no substitute",
    "too few answers": "With fewer than two answers, report BLOCKED.",
    "report in the final message": "Report in your final message, from the last round only",
    "one round": "With one round, merge as step 4 says",
    "no view of its own": "add no view of your own",
    "no score": "give no score",
    # T3 Code moved a flagged panelist to another model, and its run ended as completed. The panel session and its
    # lead then asked the user to accept the other model, so the text names the sign and tells the session to ask
    # nobody (#999).
    "run of each panelist": "When a panelist ends, read its run with `t3_thread_read`",
    "another model is a flag": "it is flagged when `executedModel` is set and differs from `model`",
    "flagged with an answer": "Leave out a panelist that fails or is flagged, also when another model finished the "
                              "answer",
    "no finding and no later round": "none of its findings in a list, and no later round",
    "ask nobody": "Ask nobody about the model or effort of a panelist",
    "stated effort": "a stated effort is no reason to leave one out",
    "left out in the report": 'for one left out, the reason, the model asked for, and the model that ran or "none"',
}
SECTIONS = ["Panel", "Agreed", "Split", "Rejected"]
SECTION = re.compile(r"^   - (\w+):", re.MULTILINE)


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

    def test_the_description_names_review_targets_only(self) -> None:
        # tests/test_host_copies.py PINNED_POLICY keeps the skill model-invoked, so a project lead's brief can
        # load it.
        for host, path in self.copies().items():
            with self.subTest(host=host):
                fields, _ = split_skill(path)
                self.assertEqual(fields["name"], "panel-review")
                self.assertIn("PR, plan, finding, or decision", fields["description"])
                self.assertIn("Not for implementation.", fields["description"])

    def test_the_body_states_each_decision(self) -> None:
        for host, path in self.copies().items():
            body = words(split_skill(path)[1])
            for decision, text in DECISIONS.items():
                with self.subTest(host=host, decision=decision):
                    self.assertIn(text, body)

    def test_the_report_has_exactly_its_sections_in_order(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                self.assertEqual(SECTION.findall(split_skill(path)[1]), SECTIONS)

    def test_the_text_names_no_model_id(self) -> None:
        for host, path in self.copies().items():
            with self.subTest(host=host):
                self.assertEqual(MODEL_ID.findall(path.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
