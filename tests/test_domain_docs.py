"""docs/agents/domain.md lists each ADR under "Current decisions", and no two GLOSSARY.md entries name one term.

Only the review caught a break of these rules (#848). PR #822 added ADR 0018 with no link in the list, and PR #821
added a **Standing rule** entry next to the existing **Standing rules** entry. Two terms are one term when they are
equal after case folding and after removal of one final plural s. The control tests feed each check a small input with
one fault of each kind, so a check that reads nothing cannot pass.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import ROOT

DOMAIN = 'docs/agents/domain.md'
# The link after the heading is outside the list, so 0002-two.md has no link, and 0003-gone.md has no file.
DOMAIN_SAMPLE = """Current decisions:

- [One](../adr/0001-one.md)
- [Gone](../adr/0003-gone.md)

## Host compatibility

See [Two](../adr/0002-two.md).
"""
GLOSSARY = 'GLOSSARY.md'
# Line 10 repeats line 1 in another case and number. Access keeps its final s, so Acces is another term. A bold term
# inside a line, as in the _Avoid_ line, is no entry.
GLOSSARY_SAMPLE = """**Standing rules**:
The rules of the slide language.

**Access**:
A read of a record.
_Avoid_: **Acces** in prose

**User rule**:
A rule that the user gives.
**Standing  Rule**:
A rule that stays.

**Acces**:
Not a word.
"""
ADR_LINK = re.compile(r'\]\(\.\./adr/([^)#\s]+\.md)\)')
ENTRY = re.compile(r'\*\*([^*]+)\*\*:')


def listed_adrs(domain_text):
    """Return the ADR file names that the list links, from the "Current decisions:" line to the next heading."""
    listed, inside = [], False
    for line in domain_text.splitlines():
        if line.strip() == 'Current decisions:':
            inside = True
        elif inside and line.startswith('#'):
            break
        elif inside:
            listed += ADR_LINK.findall(line)
    return listed


def adr_list_problems(names, listed):
    """Return one line for each ADR file with no link in the list, then one for each link with no ADR file."""
    return ([f'docs/adr/{name} has no link in the "Current decisions" list of {DOMAIN}; add one'
             for name in sorted(set(names) - set(listed))]
            + [f'{DOMAIN} links ../adr/{name}, but docs/adr has no such file; fix or remove the link'
               for name in sorted(set(listed) - set(names))])


def glossary_entries(glossary_text):
    """Return (line number, term) for each entry line, a line that starts with **Term**:."""
    return [(number, match.group(1)) for number, line in enumerate(glossary_text.splitlines(), 1)
            if (match := ENTRY.match(line))]


def term_key(term):
    """Return the term case folded, with one space between words, and with no final plural s; ss keeps its s."""
    key = ' '.join(term.split()).casefold()
    return key[:-1] if key.endswith('s') and not key.endswith('ss') else key


def duplicate_terms(entries):
    """Return one line for each entry whose term has the key of the term of an earlier entry."""
    first, problems = {}, []
    for number, term in entries:
        earlier = first.setdefault(term_key(term), (number, term))
        if earlier[0] != number:
            problems.append(f'{GLOSSARY}:{number}: **{term}** names the term of **{earlier[1]}** at line {earlier[0]}; '
                            'merge the entries or rename one')
    return problems


class AdrListTests(unittest.TestCase):
    def test_the_list_links_each_adr_and_no_other_file(self):
        names = sorted(path.name for path in (ROOT / 'docs' / 'adr').glob('*.md'))
        listed = listed_adrs((ROOT / DOMAIN).read_text(encoding='utf-8'))
        self.assertTrue(names, 'docs/adr has no ADR')
        self.assertTrue(listed, f'{DOMAIN} has no ADR link after its "Current decisions:" line')
        problems = adr_list_problems(names, listed)
        self.assertFalse(problems, '\n' + '\n'.join(problems))

    def test_an_unlisted_adr_and_a_dead_link_are_reported(self):
        listed = listed_adrs(DOMAIN_SAMPLE)
        self.assertEqual(listed, ['0001-one.md', '0003-gone.md'])
        self.assertEqual(adr_list_problems(['0001-one.md', '0002-two.md'], listed), [
            f'docs/adr/0002-two.md has no link in the "Current decisions" list of {DOMAIN}; add one',
            f'{DOMAIN} links ../adr/0003-gone.md, but docs/adr has no such file; fix or remove the link',
        ])


class GlossaryTermTests(unittest.TestCase):
    def test_no_two_entries_name_one_term(self):
        entries = glossary_entries((ROOT / GLOSSARY).read_text(encoding='utf-8'))
        self.assertTrue(entries, f'{GLOSSARY} has no "**Term**:" entry line')
        problems = duplicate_terms(entries)
        self.assertFalse(problems, '\n' + '\n'.join(problems))

    def test_a_case_or_plural_variant_of_a_term_is_reported(self):
        entries = glossary_entries(GLOSSARY_SAMPLE)
        self.assertEqual([term for _, term in entries],
                         ['Standing rules', 'Access', 'User rule', 'Standing  Rule', 'Acces'])
        self.assertEqual(duplicate_terms(entries), [
            f'{GLOSSARY}:10: **Standing  Rule** names the term of **Standing rules** at line 1; '
            'merge the entries or rename one',
        ])


if __name__ == '__main__':
    unittest.main()
