"""gtd-process defines an unattended mode, and the T3 kit prompt runs it before the refill.

The T3 kit (docs/design/gtd-decision-t3-trigger.md) runs gtd-process with no user present, so the mode must ask
no question, take only agent captures, leave the user's own captures pending, and set no deadline without
evidence. The kit prompt must name the request that starts the mode, in a step before the refill, so that a new
action can get its decision packet in the same run. The plugin does not ship the kit, so no plugin test reads it.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import FENCE, ROOT

COPIES = [ROOT / 'productivity-skills' / folder / 'gtd-process' / 'SKILL.md'
          for folder in ('skills', 'codex-skills', 'antigravity-skills')]
KIT = ROOT / 'docs' / 'design' / 'gtd-decision-t3-trigger.md'
REQUEST = 'Process the GTD inbox in unattended mode'
RULES = {
    'asks no question': 'Ask no question, and show no batch for approval.',
    'takes only agent captures': 'Process only agent captures.',
    'leaves the user\'s captures pending': 'Leave each other capture pending for a run that the user starts.',
    'sets no deadline without evidence': 'Set no deadline without evidence.',
}
STEP = re.compile(r'^(\d+)\. ', re.MULTILINE)


def words(text):
    """Return `text` with each run of white space as one space, so that a wrapped sentence matches."""
    return ' '.join(text.split())


def section(text, heading):
    """Return the body of the level 2 section `heading` of the Markdown `text`, up to the next level 2 heading."""
    match = re.search(rf'^## {re.escape(heading)}\n(.*?)(?=^## |\Z)', text, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else None


def prompt_steps():
    """Return {number: text} of the numbered steps of the kit prompt, the fenced block under "### Prompt"."""
    kit = KIT.read_text(encoding='utf-8')
    prompt = FENCE.search(kit, kit.index('### Prompt\n')).group(2)
    starts = list(STEP.finditer(prompt))
    return {int(start.group(1)): words(prompt[start.end():end.start() if end else len(prompt)])
            for start, end in zip(starts, starts[1:] + [None])}


class UnattendedModeTests(unittest.TestCase):
    def test_each_copy_defines_the_four_rules_of_the_unattended_mode(self):
        for path in COPIES:
            body = section(path.read_text(encoding='utf-8'), 'Unattended mode')
            with self.subTest(copy=path.relative_to(ROOT).as_posix()):
                self.assertIsNotNone(body, 'no "## Unattended mode" section')
                self.assertIn(f'`{REQUEST}`', words(body), 'the section names no request that starts the mode')
                for rule, sentence in RULES.items():
                    self.assertIn(sentence, words(body), f'the mode states no rule that it {rule}')

    def test_the_kit_prompt_starts_the_unattended_mode_before_the_refill(self):
        steps = prompt_steps()
        process = [number for number, text in steps.items() if 'gtd-process' in text]
        refill = [number for number, text in steps.items() if 'gtd-decision-prepare' in text]
        self.assertEqual(len(process), 1, f'steps that use gtd-process: {process}')
        self.assertEqual(len(refill), 1, f'steps that use gtd-decision-prepare: {refill}')
        self.assertIn(f'"{REQUEST}.', steps[process[0]], 'the step gives no request that starts the mode')
        self.assertLess(process[0], refill[0], 'the process step does not come before the refill')
        self.assertEqual(sorted(steps), list(range(1, len(steps) + 1)), 'the prompt steps are not numbered 1 to n')


if __name__ == '__main__':
    unittest.main()
