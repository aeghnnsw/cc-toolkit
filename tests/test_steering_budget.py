"""Steering files keep their word limits, and the retrospective proposes a check first (#467, #1121).

Retrospectives grew CLAUDE.md from 510 to 994 words with prose rules and no check (#390, #392). A
retrospective now proposes a check, a script, or a test before a prose rule; see docs/agents/retro.md
step 4. Root CLAUDE.md has a budget of WORD_BUDGET words and a fixed set of sections. Every other steering
file, as GLOSSARY.md defines it, has at most WORD_LIMIT words. WORDS lists the larger files, which may not
grow above their entries; tests/test_script_size.py applies the same rules to lines. The checks count words
as `wc -w` does: each run of characters between spaces.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import FENCE, ROOT, agent_files, git_files, size_problems

CLAUDE = ROOT / 'CLAUDE.md'
RETRO = ROOT / 'docs' / 'agents' / 'retro.md'
WORD_BUDGET = 450
HEADINGS = (
    '# cc-toolkit', '## Agent skills', '### Coding standards', '### Issue tracker', '### Triage labels',
    '### Domain docs', '### Navigation retrospectives', '## Development workflow', '## Plugin changes',
    '## Automation',
)
WORD_LIMIT = 1500
# A listed file may be fewer than this many words below its entry, so that a small fix does not edit the list.
WORD_SLACK = 50
WORDS = {
    'CONTRIBUTING.md': 5398,
    'cc-customize/skills/model-config/SKILL.md': 2908,
    'dev-skills/antigravity-skills/lean-tests/references/check.md': 2186,
    'dev-skills/antigravity-skills/lean-tests/references/prune.md': 2767,
    'dev-skills/antigravity-skills/lean-tests/references/review.md': 3310,
    'dev-skills/antigravity-skills/lean-tests/references/speed.md': 4237,
    'dev-skills/antigravity-skills/pressure-test/SKILL.md': 3275,
    'dev-skills/antigravity-skills/project-eval/references/dimensions.md': 1763,
    'dev-skills/antigravity-skills/repo-cleanup/SKILL.md': 1768,
    'dev-skills/antigravity-skills/sci-project-layout/templates/layout-notes.md': 3365,
    'dev-skills/codex-skills/lean-tests/references/check.md': 2186,
    'dev-skills/codex-skills/lean-tests/references/prune.md': 2767,
    'dev-skills/codex-skills/lean-tests/references/review.md': 3310,
    'dev-skills/codex-skills/lean-tests/references/speed.md': 4237,
    'dev-skills/codex-skills/pressure-test/SKILL.md': 3218,
    'dev-skills/codex-skills/repo-cleanup/SKILL.md': 1768,
    'dev-skills/codex-skills/sci-project-layout/templates/layout-notes.md': 3365,
    'dev-skills/references/matt-automode-rules.md': 3334,
    'dev-skills/references/t3-project-lead-steps.md': 5608,
    'dev-skills/skills/lean-tests/references/check.md': 2186,
    'dev-skills/skills/lean-tests/references/prune.md': 2767,
    'dev-skills/skills/lean-tests/references/review.md': 3310,
    'dev-skills/skills/lean-tests/references/speed.md': 4237,
    'dev-skills/skills/pressure-test/SKILL.md': 3077,
    'dev-skills/skills/project-eval/references/dimensions.md': 1754,
    'dev-skills/skills/repo-cleanup/SKILL.md': 1759,
    'dev-skills/skills/sci-project-layout/templates/layout-notes.md': 3365,
    'productivity-skills/antigravity-skills/gtd-inbox/SKILL.md': 1845,
    'productivity-skills/antigravity-skills/gtd-process/SKILL.md': 2063,
    'productivity-skills/antigravity-skills/gtd-setup/SKILL.md': 3705,
    'productivity-skills/codex-skills/gtd-inbox/SKILL.md': 1839,
    'productivity-skills/codex-skills/gtd-process/SKILL.md': 2063,
    'productivity-skills/codex-skills/gtd-setup/SKILL.md': 3693,
    'productivity-skills/references/gtd-cloud.md': 2666,
    'productivity-skills/references/gtd-decision-queue.md': 2165,
    'productivity-skills/skills/gtd-inbox/SKILL.md': 1841,
    'productivity-skills/skills/gtd-process/SKILL.md': 2064,
    'productivity-skills/skills/gtd-setup/SKILL.md': 3678,
}
STEERING_NAMES = ('AGENTS.md', 'CLAUDE.md', 'CONTRIBUTING.md', 'GEMINI.md')
SKILL_FOLDERS = ('skills', 'codex-skills', 'antigravity-skills')
PRUNE_ADVICE = ('Remove each rule that a test, hook, or script already enforces, or move detail to a reference that '
                'loads only when needed; the prune mode of dev-skills:doc-update does both. An agent never raises an '
                'entry. Only the user raises one: see CONTRIBUTING.md, "Limit approval".')
ADVICE = ('Propose a check, a script, or a test before a prose rule (docs/agents/retro.md step 4), '
          'or move detail to CONTRIBUTING.md or docs/agents/ and leave a pointer. An agent never raises the budget.')


def steering_files(root):
    """Return the steering files that Git includes, outside tests/ folders: AGENTS.md, CLAUDE.md, GEMINI.md and
    CONTRIBUTING.md at any level, the agent documents in docs/agents/, each Markdown file of each host copy of a
    skill except a README, each Markdown file in a references/ folder, and each plugin agent. A symlink counts as
    its target."""
    agents = {path.relative_to(root).as_posix() for path in agent_files(root)}
    found = []
    for path in git_files(root):
        parts = path.split('/')
        if not path or 'tests' in parts[:-1] or (root / path).is_symlink() or not (root / path).is_file():
            continue
        skill_file = len(parts) > 3 and parts[1] in SKILL_FOLDERS and 'README' not in parts[-1].upper()
        if (parts[-1] in STEERING_NAMES or path in agents
                or (path.endswith('.md') and (skill_file or 'references' in parts[:-1]
                                              or parts[:-1] == ['docs', 'agents']))):
            found.append(path)
    return sorted(found)


class SteeringBudgetTest(unittest.TestCase):
    def test_steering_files_stay_within_their_word_limit(self):
        files = steering_files(ROOT)
        for sample in ('CLAUDE.md', 'CONTRIBUTING.md', 'docs/agents/retro.md',
                       'dev-skills/claude-agents/finding-verifier.md', 'dev-skills/references/matt-automode-rules.md',
                       'dev-skills/skills/doc-update/SKILL.md', 'dev-skills/codex-skills/doc-update/SKILL.md',
                       'dev-skills/antigravity-skills/doc-update/SKILL.md',
                       'dev-skills/skills/lean-tests/references/speed.md',
                       'dev-skills/skills/sci-project-layout/templates/layout.md'):
            self.assertIn(sample, files)
        self.assertNotIn('AGENTS.md', files)
        self.assertNotIn('dev-skills/skills/sci-project-layout/templates/hooks-README.md', files)
        sizes = {path: len((ROOT / path).read_text(encoding='utf-8').split()) for path in files}
        self.maxDiff = None
        self.assertEqual(size_problems(sizes, WORDS, WORD_LIMIT, 'words', WORD_SLACK), [], f'WORDS: {PRUNE_ADVICE}')

    def test_claude_md_fits_its_word_budget(self):
        words = len(CLAUDE.read_text(encoding='utf-8').split())
        self.assertLessEqual(words, WORD_BUDGET, f'CLAUDE.md has {words} words; its budget is {WORD_BUDGET}. {ADVICE}')

    def test_claude_md_adds_no_section(self):
        text = FENCE.sub('', CLAUDE.read_text(encoding='utf-8'))
        added = [line for line in re.findall(r'(?m)^#{1,6} .*$', text) if line not in HEADINGS]
        self.assertEqual(added, [], f'CLAUDE.md adds sections. {ADVICE}')

    def test_the_retrospective_proposes_a_check_first_and_changes_no_tracked_file(self):
        steps = ' '.join(RETRO.read_text(encoding='utf-8').split())
        self.assertIn('Propose a check, a script, or a test first. Propose new text in a steering file only '
                      'when no check, script, or test can work, and give the reason in the issue.', steps)
        self.assertIn('git rev-parse HEAD git diff HEAD --binary | git hash-object --stdin', steps)
        self.assertIn('7. Run the two commands from before step 1 again. They must print the same two lines.',
                      steps)
        self.assertNotIn('Prefer a tool fix or an automated check', steps)


if __name__ == '__main__':
    unittest.main()
