"""Contract checks for grill-with-research and its use in matt-automode.

The three host copies share the same instructions except for how they load
the Matt skills. The scenario review in grill-with-research-scenarios.md
checks agent behavior.

The phase text of matt-automode is one phase rules file for the three hosts (#773), so the checks of that text
read the file.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("skills", "codex-skills", "antigravity-skills")
DESCRIPTION = (
    "Research the project, then grill the user only on decisions that research "
    "cannot settle; records glossary terms and ADRs. Use when the user asks to "
    "grill or stress-test a plan, design, or issue in the current project."
)
LOAD_HEADING = "## Load the Matt skills"
MATT_SKILLS = ("mattpocock-skills:grilling", "mattpocock-skills:domain-modeling")
BODY_WORD_LIMIT = 450
RESOLVER = {
    "skills": '"${CLAUDE_PLUGIN_ROOT}/scripts/resolve_skill.py"',
    "codex-skills": '"<plugin-root>/scripts/resolve_skill.py" --host codex',
    "antigravity-skills": '"<plugin-root>/scripts/resolve_skill.py" --host antigravity',
}
# Each copy stops when the resolver reports a user-invoked Matt skill, instead of reading its settings.
USER_INVOKED_STOP = "- The resolver exits with status 3: a Matt skill is user-invoked."
PLANNING_HEADING = "## Planning folder"
PLUGIN_ROOT_PATHS = {"skills": "${CLAUDE_PLUGIN_ROOT}", "codex-skills": "<plugin-root>",
                     "antigravity-skills": "<plugin-root>"}
# Issue #463: zsh stops at an unquoted "[--issue", so the command has no optional brackets, and
# the script prints the next free step prefix, which differs from grilling's on a later run.
LEAVE_OUT_ISSUE = "without `--issue <issue>` until an issue exists, then again:"
NEXT_FREE_STEP = "It prints the folder and the next free `dev-skills:step-workflow` prefix, which grilling takes."
RULES_FILE = PLUGIN_ROOT / "references" / "matt-automode-rules.md"
FILTER_HEADING = "## Question filter"
PLAIN_WORDS_RULE = "Define each code or short name in plain words before a question uses it."
# Issue #1172: a triage searched only the name of a replaced rule, so text in the old wording stayed false.
RESEARCH_HEADING = "## Research"
OLD_WORDING_RULE = "Also search for each replaced rule's old wording."
# A design worker skipped the terms and ADRs, because its brief banned tracked edits, and did not report it.
RECORDS_HEADING = "## Domain records"
RECORDS_RULES = (
    "Unlike research, domain modeling edits tracked files: write settled terms, agreed ADRs, and index links in "
    "this worktree, uncommitted.",
    "If forbidden, draft the full text in the planning folder.",
    "Before finishing, report each term and ADR with its path, or why none is needed.",
)


# A builder without the talk with the user wrote the spec of a finished design, and it needed a correction (#1215).
SPEC_HEADING = "## Spec"
SPEC_RULES = (
    "After the user confirms the design, write its spec if the task or the lead asks, as",
    "Update the work's issue, else open one.",
    "Compare it with each user decision.",
    "Report its link and each point that the user did not decide.",
)


def split_skill(path: Path) -> tuple[dict[str, str], str]:
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = {}
    for line in header.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip()
    return fields, body


def sections(body: str) -> dict[str, str]:
    """Map each level-2 heading, or "" for the text before the first, to its text."""
    parts = re.split(r"^(## .+)$", body, flags=re.M)
    found = {"": parts[0]}
    found.update(zip(parts[1::2], parts[2::2]))
    return found


def wrapper(host: str) -> tuple[dict[str, str], str]:
    """Return the frontmatter fields and the body of one host copy."""
    return split_skill(PLUGIN_ROOT / host / "grill-with-research" / "SKILL.md")


def load_section(host: str) -> str:
    _, body = wrapper(host)
    return sections(body)[LOAD_HEADING]


def automode(host: str) -> str:
    """Return the text of one host copy of matt-automode."""
    return (PLUGIN_ROOT / host / "matt-automode" / "SKILL.md").read_text(encoding="utf-8")


def rules() -> str:
    """Return the phase rules of matt-automode, one text for the three hosts (#773)."""
    return RULES_FILE.read_text(encoding="utf-8")


class GrillWithResearchTest(unittest.TestCase):
    def test_every_copy_carries_the_agreed_description(self) -> None:
        for host in HOSTS:
            fields, _ = wrapper(host)
            with self.subTest(host=host):
                self.assertEqual(fields["name"], "grill-with-research")
                self.assertEqual(fields["description"], DESCRIPTION)

    def test_the_model_can_start_the_skill_on_every_host(self) -> None:
        for host in ("skills", "antigravity-skills"):
            with self.subTest(host=host):
                self.assertNotIn("disable-model-invocation", wrapper(host)[0])
        policy = PLUGIN_ROOT / "codex-skills" / "grill-with-research" / "agents" / "openai.yaml"
        if policy.exists():
            self.assertNotIn("allow_implicit_invocation: false", policy.read_text(encoding="utf-8"))

    def test_copies_differ_only_in_how_they_load_skills(self) -> None:
        # The plugin root of a script path is the one other host-specific part.
        claude = sections(wrapper("skills")[1].replace("${CLAUDE_PLUGIN_ROOT}", "<plugin-root>"))
        self.assertIn(LOAD_HEADING, claude)
        for host in HOSTS[1:]:
            other = sections(wrapper(host)[1])
            with self.subTest(host=host):
                self.assertEqual(sorted(claude), sorted(other))
                for heading in claude:
                    if heading != LOAD_HEADING:
                        self.assertEqual(claude[heading], other[heading], f"{heading!r} differs from {host}")

    def test_each_copy_names_the_resolver_for_its_host(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn(RESOLVER[host], load_section(host))

    def test_each_copy_stops_at_a_user_invoked_matt_skill(self) -> None:
        for host in HOSTS:
            section = load_section(host)
            with self.subTest(host=host):
                self.assertIn(f"{RESOLVER[host]} --model-invoked \\\n", section)
                self.assertIn(USER_INVOKED_STOP, section)
                self.assertNotIn("frontmatter", section)
                self.assertNotIn("openai.yaml", section)

    def test_each_copy_makes_the_planning_folder_with_the_script(self) -> None:
        for host in HOSTS:
            section = sections(wrapper(host)[1])[PLANNING_HEADING]
            command = f'python3 "{PLUGIN_ROOT_PATHS[host]}/scripts/planning_folder.py" <slug> --issue <issue>'
            with self.subTest(host=host):
                self.assertIn(f"```bash\n{command}\n```", section)
                self.assertIn(LEAVE_OUT_ISSUE, " ".join(section.split()))
                self.assertIn(NEXT_FREE_STEP, " ".join(section.split()))
                self.assertNotIn("[--", section)
                self.assertNotIn("<YYYYMMDD>", section)
                self.assertNotIn("rename it", section)

    def test_each_copy_names_grilling_and_domain_modeling_not_grill_with_docs(self) -> None:
        for host in HOSTS:
            _, body = wrapper(host)
            with self.subTest(host=host):
                for skill in MATT_SKILLS:
                    self.assertIn(skill, sections(body)[LOAD_HEADING])
                self.assertNotIn("grill-with-docs", body)

    def test_a_task_can_start_automode_after_grilling(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("Start no implementation. Start automode only when the task names it for "
                              "after the user approves the design.", " ".join(wrapper(host)[1].split()))

    def test_each_copy_defines_codes_before_a_question_uses_them(self) -> None:
        # Issue #1165: undefined codes in grill questions cost the user extra rounds.
        for host in HOSTS:
            section = " ".join(sections(wrapper(host)[1])[FILTER_HEADING].split())
            with self.subTest(host=host):
                self.assertIn(PLAIN_WORDS_RULE, section)

    def test_each_copy_searches_for_the_old_wording_of_a_replaced_rule(self) -> None:
        for host in HOSTS:
            section = " ".join(sections(wrapper(host)[1])[RESEARCH_HEADING].split())
            with self.subTest(host=host):
                self.assertIn(OLD_WORDING_RULE, section)

    def test_each_copy_writes_or_drafts_the_domain_records_and_reports_them(self) -> None:
        for host in HOSTS:
            found = {name: " ".join(text.split()) for name, text in sections(wrapper(host)[1]).items()}
            with self.subTest(host=host):
                self.assertIn("Research never edits tracked files", found[RESEARCH_HEADING])
                for rule in RECORDS_RULES:
                    self.assertIn(rule, found.get(RECORDS_HEADING, ""))

    def test_each_copy_writes_the_spec_only_after_the_user_confirms_and_on_request(self) -> None:
        for host in HOSTS:
            found = {name: " ".join(text.split()) for name, text in sections(wrapper(host)[1]).items()}
            command = f'`python3 "{PLUGIN_ROOT_PATHS[host]}/scripts/matt_automode.py" rules spec`'
            with self.subTest(host=host):
                self.assertIn("Open no issue during grilling.", found[FILTER_HEADING])
                for rule in (*SPEC_RULES, command):
                    self.assertIn(rule, found.get(SPEC_HEADING, ""))

    def test_the_command_that_a_copy_names_prints_the_spec_rules_without_a_run(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run([sys.executable, str(PLUGIN_ROOT / "scripts" / "matt_automode.py"), "rules", "spec"],
                                    cwd=folder, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("a problem statement, the solution, a numbered list of user stories", " ".join(result.stdout.split()))

    def test_each_body_stays_within_the_word_limit(self) -> None:
        for host in HOSTS:
            words = len(wrapper(host)[1].split())
            with self.subTest(host=host, words=words):
                self.assertLessEqual(words, BODY_WORD_LIMIT)


class MattAutomodeUsesTheWrapperTest(unittest.TestCase):
    def test_phase_one_loads_the_wrapper_and_no_pressure_test_remains(self) -> None:
        self.assertIn("use `dev-skills:grill-with-research`", " ".join(rules().split()))
        for name, text in [("rules", rules())] + [(host, automode(host)) for host in HOSTS]:
            with self.subTest(text=name):
                self.assertNotRegex(text, r"(?i)pressure[- ]test")
                self.assertNotIn("design-critical", text)

    def test_each_copy_names_the_resolver_for_its_host(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn(RESOLVER[host], automode(host))

    def test_the_rules_make_the_planning_folder_with_the_script(self) -> None:
        plan = " ".join(sections(rules())["## Plan and decide"].split())
        self.assertIn('`python3 "<plugin-root>/scripts/planning_folder.py" <slug> --issue <issue>` prints.', plan)
        self.assertIn("Leave out `--issue <issue>` until an issue exists, then run the command again with it.",
                      plan)
        self.assertNotIn("[--", plan)
        self.assertNotIn('"Planning folder"', plan)


class AntigravityCopiesTest(unittest.TestCase):
    def test_antigravity_automode_keeps_its_task_list_in_a_task_artifact(self) -> None:
        text = " ".join(rules().split())
        self.assertIn("In Antigravity, keep the session task list as a Markdown task list", text)
        self.assertIn("task artifact, never in a tracked file", text)


if __name__ == "__main__":
    unittest.main()
