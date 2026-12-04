"""Each shipped file has at most 800 lines, and the module docstring of each hook module at most 30 lines.

A shipped file is in a plugin directory that a marketplace registry selects, outside the plugin's tests/ folder. A
hook module is a file that a command of a hook config of a plugin runs. LINES and DOCSTRING_LINES list the larger
files, which may not grow above their entries. CONTRIBUTING.md, "Script size", gives the rules.
"""
import ast
import json
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import ROOT, validator
from test_script_python_floor import plugin_sources, shipped_texts

LIMIT = 800
DOCSTRING_LIMIT = 30
# A listed file may be fewer than this many lines below its entry, so that a small fix that removes a few lines
# does not edit the list.
SLACK = 20
LINES = {
    'core-hooks/scripts/pre_git_hook.py': 951,
    'core-hooks/scripts/safety_guard.py': 3402,
    'core-hooks/scripts/zsh_traps.py': 1595,
    'creator-skills/antigravity-skills/sci-slides/scripts/lint_slides.py': 890,
    'creator-skills/codex-skills/sci-slides/scripts/lint_slides.py': 890,
    'creator-skills/skills/sci-slides/scripts/lint_slides.py': 890,
    'dev-skills/antigravity-skills/lean-tests/scripts/lt_gate.py': 1444,
    'dev-skills/antigravity-skills/lean-tests/scripts/lt_mutate.py': 1250,
    'dev-skills/codex-skills/lean-tests/scripts/lt_gate.py': 1444,
    'dev-skills/codex-skills/lean-tests/scripts/lt_mutate.py': 1250,
    'dev-skills/scripts/cleanup_plan.py': 873,
    'dev-skills/scripts/matt_automode.py': 1791,
    'dev-skills/scripts/matt_automode_hook.py': 1473,
    'dev-skills/scripts/t3_project_lead.py': 3110,
    'dev-skills/scripts/t3_project_lead_hook.py': 1702,
    'dev-skills/skills/lean-tests/scripts/lt_gate.py': 1444,
    'dev-skills/skills/lean-tests/scripts/lt_mutate.py': 1250,
}
DOCSTRING_LINES = {
    'core-hooks/scripts/zsh_traps.py': 84,
    'dev-skills/scripts/matt_automode_hook.py': 108,
    'dev-skills/scripts/t3_project_lead_hook.py': 235,
}
# A plugin-relative path at the start of a word, or after the plugin root variable: ${CLAUDE_PLUGIN_ROOT}/scripts/x.py
HOOK_SCRIPT = re.compile(r'(?:^|(?<=[\s"\'])|(?<=\}/))scripts/[\w/.-]+\.py\b')
FIX = ('Move code into the package of its plugin, or delete the comment and docstring text that CONTRIBUTING.md, '
       '"Script layout and comments", does not keep. Do not raise an entry.')


def size_problems(sizes, entries, limit, unit):
    """Return the problems of sizes {path: count} against entries {path: count}, in path order."""
    found = [(path, f'{count} {unit}, above the limit of {limit}') for path, count in sizes.items()
             if count > limit and path not in entries]
    for path, entry in entries.items():
        count = sizes.get(path)
        if count is None:
            found.append((path, 'no such file; remove the entry'))
        elif count <= limit:
            found.append((path, f'{count} {unit}, within the limit of {limit}; remove the entry'))
        elif count > entry:
            found.append((path, f'{count} {unit}, above its entry {entry}; '
                                'shrink the file, and do not raise the entry'))
        elif entry - count >= SLACK:
            found.append((path, f'{count} {unit}, {entry - count} below its entry {entry}; lower the entry to {count}'))
    return [f'{path}: {problem}' for path, problem in sorted(found)]


def commands(value):
    """Yield each string under a "command" key of a parsed hook config."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'command' and isinstance(item, str):
                yield item
            else:
                yield from commands(item)
    elif isinstance(value, list):
        for item in value:
            yield from commands(item)


def hook_modules(root):
    """Return the hook configs of the plugins, the plugin files that their commands run, and a problem for each
    command that names no plugin file, so that a command in another form fails instead of going unchecked."""
    configs, modules, unknown = set(), set(), []
    for package in validator.load_packages(root).values():
        for field, path in validator.discovery_paths(root, package):
            config = root / package.source / path
            if field != 'hooks' or not config.is_file() or config in configs:
                continue
            configs.add(config)
            for command in commands(json.loads(config.read_text(encoding='utf-8'))):
                found = {f'{package.source}/{script}' for script in HOOK_SCRIPT.findall(command)}
                if found and all((root / module).is_file() for module in found):
                    modules |= found
                else:
                    unknown.append(f'{config.relative_to(root)}: no plugin file found in the command {command!r}')
    return configs, modules, unknown


def docstring_lines(text):
    """Return the number of lines of the module docstring, from its opening quote to its closing quote."""
    body = ast.parse(text).body
    first = body[0] if body else None
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        return first.end_lineno - first.lineno + 1
    return 0


class ScriptSizeTests(unittest.TestCase):
    def test_shipped_files_stay_within_their_limit(self):
        texts = shipped_texts(ROOT, plugin_sources(ROOT))
        self.assertTrue(any(path.endswith('.py') for path in texts), 'no shipped Python file found')
        sizes = {path: len(text.splitlines()) for path, text in texts.items()}
        self.assertEqual(size_problems(sizes, LINES, LIMIT, 'lines'), [], f'LINES: {FIX}')

    def test_hook_module_docstrings_stay_within_their_limit(self):
        configs, modules, unknown = hook_modules(ROOT)
        self.assertTrue(configs and modules, 'no hook config or hook module found')
        self.assertEqual(unknown, [], 'write each hook command to run ${PLUGIN_ROOT}/scripts/<name>.py, or teach '
                         'hook_modules the new form')
        texts = shipped_texts(ROOT, plugin_sources(ROOT))
        sizes = {path: docstring_lines(texts[path]) for path in modules if path.endswith('.py') and path in texts}
        self.assertEqual(size_problems(sizes, DOCSTRING_LINES, DOCSTRING_LIMIT, 'docstring lines'), [],
                         f'DOCSTRING_LINES: {FIX}')

    def test_rules_on_sample_counts(self):
        entries = {'grown.py': 900, 'gone.py': 900, 'small.py': 900, 'low.py': 900, 'near.py': 900, 'same.py': 900}
        sizes = {'ok.py': 800, 'big.py': 801, 'grown.py': 901, 'small.py': 800, 'low.py': 880, 'near.py': 881,
                 'same.py': 900}
        self.assertEqual(size_problems(sizes, entries, 800, 'lines'), [
            'big.py: 801 lines, above the limit of 800',
            'gone.py: no such file; remove the entry',
            'grown.py: 901 lines, above its entry 900; shrink the file, and do not raise the entry',
            'low.py: 880 lines, 20 below its entry 900; lower the entry to 880',
            'small.py: 800 lines, within the limit of 800; remove the entry',
        ])
        hooks = {'long.py': docstring_lines('"""' + 'Line.\n' * 30 + '"""\n'),
                 'short.py': docstring_lines('#!/usr/bin/env python3\n"""' + 'Line.\n' * 29 + '"""\n'),
                 'none.py': docstring_lines('VALUE = """' + 'Line.\n' * 40 + '"""\n')}
        self.assertEqual(hooks, {'long.py': 31, 'short.py': 30, 'none.py': 0})
        self.assertEqual(size_problems(hooks, {}, 30, 'docstring lines'),
                         ['long.py: 31 docstring lines, above the limit of 30'])
        config = {'hooks': {'PreToolUse': [{'hooks': [
            {'command': 'uv run --no-project "${CLAUDE_PLUGIN_ROOT}/scripts/guard.py" --host claude'},
            {'command': 'python3 "scripts/guard.py"'}, {'command': 'python3 hooks/scripts/guard.py'}]}]}}
        self.assertEqual([HOOK_SCRIPT.findall(command) for command in commands(config)],
                         [['scripts/guard.py'], ['scripts/guard.py'], []])


if __name__ == '__main__':
    unittest.main()
