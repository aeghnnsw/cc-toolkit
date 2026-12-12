"""A script entry must not add an import of another script entry of its plugin."""
import ast
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import ROOT
from test_script_python_floor import plugin_sources

ALLOWED = {
    'core-hooks': {
        ('hook_logs', 'hook_payload'),
        ('post_tool_use', 'hook_logs'),
        ('post_tool_use', 'hook_payload'),
        ('pre_git_hook', 'hook_payload'),
        ('safety_guard', 'hook_logs'),
        ('safety_guard', 'hook_payload'),
        ('zsh_traps', 'hook_payload'),
    },
    'dev-skills': {
        ('cleanup_plan', 'live_worktrees'),
        ('cleanup_plan', 'planning_folder'),
        ('find_retrospective_cutoff', 'retro_sessions'),
        ('matt_automode', 'phase_gate'),
        ('matt_automode', 'planning_folder'),
        ('matt_automode_hook', 'matt_automode'),
        ('matt_automode_hook', 't3_project_lead_hook'),
        ('open_closing_issues', 'phase_gate'),
        ('t3_project_lead', 'planning_folder'),
        ('t3_project_lead_hook', 't3_project_lead'),
    },
}


def absolute_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.lineno, alias.name.partition('.')[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            yield node.lineno, node.module.partition('.')[0]


def problems(scripts, allowed):
    entries = {path.stem: path for path in sorted(scripts.glob('*.py')) if path.is_file()}
    found = []
    for stem, path in entries.items():
        tree = ast.parse(path.read_bytes(), filename=str(path))
        for line, target in absolute_imports(tree):
            if target in entries and target != stem and (stem, target) not in allowed:
                found.append(f'{path}:{line}: imports script entry {target}')
    return found


class ScriptImportTests(unittest.TestCase):
    def test_no_new_imports_between_script_entries(self):
        found = []
        for source in sorted(plugin_sources(ROOT)):
            found.extend(problems(ROOT / source / 'scripts', ALLOWED.get(source, set())))
        if found:
            self.fail('\n'.join(found + ['Move shared code into the plugin package.']))

    def test_script_imports(self):
        with TemporaryDirectory() as folder:
            scripts = Path(folder) / 'scripts'
            scripts.mkdir()
            (scripts / 'b.py').touch()
            entry = scripts / 'a.py'
            entry.write_text('import b\n', encoding='utf-8')
            self.assertEqual(problems(scripts, set()), [f'{entry}:1: imports script entry b'])
            self.assertEqual(problems(scripts, {('a', 'b')}), [])

            (scripts / 'dev_skills_lib').mkdir()
            entry.write_text('import a, dev_skills_lib, b.tools as tools\n'
                             'from .b import local\n'
                             'def run():\n'
                             '    from b import x\n', encoding='utf-8')
            self.assertEqual(problems(scripts, set()), [
                f'{entry}:1: imports script entry b',
                f'{entry}:4: imports script entry b',
            ])


if __name__ == '__main__':
    unittest.main()
