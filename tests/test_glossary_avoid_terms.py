"""The repository glossary lets avoid_terms.py pass the normal words of hook and review text.

An _Avoid_ term that is also the normal word of another context makes avoid_terms.py exit 1 on correct text, so agents
learn to ignore its exit status. "block" is the word for a hook decision, as in "the block reason". "Spec reviewer"
names a reviewer of Matt's code-review skill, and the glossary term Acceptance reviewer contains "reviewer". The script
matches whole words, so "blocks" never matched "block"; the first line keeps the sentence of the issue. A control line
keeps a provider phrase that the Flag entry avoids, so the test fails with an empty glossary.

An _Avoid_ term lists another word for the same concept, so it never names another glossary entry, such as Brief
(#1158). A worker brief and a settled T3 Code thread are correct text too. The control lines keep the words that the
glossary still avoids next to those entries.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import ROOT

SCRIPT = ROOT / 'dev-skills' / 'scripts' / 'avoid_terms.py'
ALLOWED = [
    'The hook blocks the command.',
    'A blocked command does not run, and the block reason names the rule.',
    'The Spec reviewer and the Standards reviewer report their findings.',
    'An acceptance reviewer quotes a pinned requirement source.',
    'The lead writes a brief for each worker and settles the thread after the merge.',
    'A settled thread stays readable, and the critic, the evaluator, and the verifier keep their roles.',
]
CONTROL = [
    ('The provider gave the worker a safety block.', 'safety block', 'Flag'),
    ('The eval critic checks the finding.', 'Eval critic', 'Evaluator'),
    ('A judge checks the finding.', 'Judge', 'Verifier'),
    ('The pressure test is approved.', 'Approved', 'Converged, Verified'),
    ('The user reads the review item.', 'Review item', 'Decision packet'),
]
ENTRY = re.compile(r'\*\*([^*]+)\*\*:')


def avoid_terms(*lines):
    """Run avoid_terms.py with the repository glossary on a file of the lines; return its exit status and output."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'draft.md'
        path.write_text(''.join(f'{line}\n' for line in lines), encoding='utf-8')
        result = subprocess.run([sys.executable, str(SCRIPT), str(path)], cwd=ROOT, capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


class GlossaryAvoidTermsTests(unittest.TestCase):
    def test_hook_and_reviewer_text_has_no_avoid_term(self):
        for line in ALLOWED:
            with self.subTest(line=line):
                self.assertEqual(avoid_terms(line), (0, 'No checked line has a glossary _Avoid_ term.\n'))

    def test_avoided_words_are_still_reported(self):
        status, output = avoid_terms(*ALLOWED, *(line for line, _, _ in CONTROL))
        self.assertEqual(status, 1, output)
        for number, (_, term, entry) in enumerate(CONTROL, len(ALLOWED) + 1):
            self.assertIn(f':{number}: "{term}" (glossary term: {entry})', output)
        self.assertEqual(len(output.splitlines()), len(CONTROL), output)

    def test_no_avoid_term_names_a_glossary_entry(self):
        text = (ROOT / 'GLOSSARY.md').read_text(encoding='utf-8')
        names = [match.group(1) for line in text.splitlines() if (match := ENTRY.match(line))]
        self.assertGreater(len(names), 100)
        self.assertEqual(avoid_terms(*names), (0, 'No checked line has a glossary _Avoid_ term.\n'))


if __name__ == '__main__':
    unittest.main()
