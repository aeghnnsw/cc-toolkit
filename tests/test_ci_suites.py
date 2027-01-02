"""The CI suite selection of scripts/ci_suites.py at its command line (#688)."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'ci_suites.py'
ALWAYS = ['Package validator', 'Root tests']
EVERY = ['Dev Skills tests', 'Package validator', 'Root tests', 'CC Customize tests', 'Core Hooks tests',
         'Creator Skills tests', 'PyMOL Skills tests', 'Productivity Skills tests']


class SelectionTests(unittest.TestCase):
    """A repository with a file in some plugins on master, and a work branch."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        for path in ('README.md', 'scripts/tool.py', 'core-hooks/scripts/hook.py', 'dev-skills/scripts/step.py',
                     'cc-customize/scripts/line.sh'):
            self.write(path)
        self.commit()
        self.git('switch', '-q', '-c', 'work')

    def git(self, *args):
        result = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=self.root, text=True,
                                capture_output=True)
        self.assertEqual(result.returncode, 0, f'git {" ".join(args)}: {result.stderr}')

    def write(self, path, text='x\n'):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'Fixture change')

    def jobs(self, *args):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return [(job['name'], job['os']) for job in json.loads(result.stdout)]

    def selected(self):
        """Return the suites of a pull request, which run on Linux only."""
        jobs = self.jobs('--base', 'master')
        self.assertEqual({system for _, system in jobs}, {'ubuntu-latest'})
        return [name for name, _ in jobs]

    def test_a_change_in_one_plugin_selects_its_suite(self):
        self.write('core-hooks/scripts/hook.py', 'y\n')
        self.commit()

        self.assertEqual(self.selected(), ALWAYS + ['Core Hooks tests'])

    def test_both_paths_of_a_rename_and_a_deleted_path_select_their_suites(self):
        self.git('mv', 'core-hooks/scripts/hook.py', 'cc-customize/scripts/hook.py')
        self.git('rm', '-q', 'dev-skills/scripts/step.py')
        self.commit()

        self.assertEqual(self.selected(), ['Dev Skills tests'] + ALWAYS + ['CC Customize tests', 'Core Hooks tests'])

    def test_root_documentation_selects_no_plugin_suite(self):
        for path in ('README.md', 'CHANGELOG.md', 'docs/adr/0001-x.md', 'CLAUDE.md', 'AGENTS.md', 'CONTRIBUTING.md',
                     'package-validation.json'):
            self.write(path, 'changed\n')

        self.assertEqual(self.selected(), ALWAYS)

    def test_a_path_that_dev_skills_tests_read_outside_their_plugin_selects_them(self):
        cases = {
            'GLOSSARY.md': ['Dev Skills tests'] + ALWAYS,
            'allowed-models.json': ['Dev Skills tests'] + ALWAYS,
            '.gitignore': ['Dev Skills tests'] + ALWAYS,
            'productivity-skills/skills/gtd-setup/SKILL.md': ['Dev Skills tests'] + ALWAYS
            + ['Productivity Skills tests'],
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.git('reset', '-q', '--hard')
                self.git('clean', '-qfd')
                self.write(path, 'changed\n')

                self.assertEqual(self.selected(), expected)

    def test_a_shared_or_unknown_path_selects_every_suite(self):
        for path in ('scripts/tool.py', 'tests/test_x.py', '.github/workflows/ci.yml',
                     '.claude-plugin/marketplace.json', 'new-plugin/tests/test_y.py', 'Makefile'):
            with self.subTest(path=path):
                self.git('reset', '-q', '--hard')
                self.git('clean', '-qfd')
                self.write(path, 'changed\n')

                self.assertEqual(self.selected(), EVERY)

    def test_a_push_runs_every_suite_on_linux_and_all_but_dev_skills_on_macos(self):
        self.assertEqual(self.jobs('--all'), [(name, 'ubuntu-latest') for name in EVERY] + [
            ('Package validator', 'macos-latest'), ('Root tests', 'macos-latest'),
            ('CC Customize tests', 'macos-latest'), ('Core Hooks tests', 'macos-latest'),
            ('Creator Skills tests', 'macos-latest'), ('PyMOL Skills tests', 'macos-latest'),
            ('Productivity Skills tests', 'macos-latest')])

    def test_reads_the_changes_of_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838). Beside
        # it, <tmp>/repo is a copy of the repository that changes a Core Hooks file.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp = Path(temp.name)
        for name in ('repo', 'repo '):
            shutil.copytree(self.root, tmp / name)
        (tmp / 'repo' / 'core-hooks' / 'scripts' / 'hook.py').write_text('y\n')
        self.root = tmp / 'repo '
        self.write('dev-skills/scripts/step.py', 'y\n')
        self.write('dev-skills/scripts/new.py')

        self.assertEqual(self.selected(), ['Dev Skills tests'] + ALWAYS)


class RepositoryTests(unittest.TestCase):
    def test_each_registered_plugin_with_tests_has_a_suite(self):
        result = subprocess.run([sys.executable, str(SCRIPT), '--all'], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        # The test folder is the -s value of a unittest discovery, or the last argument of a pytest command.
        found = (re.search(r' -s (\S+) ', suite['run']) or re.search(r' -m pytest .* (\S+)$', suite['run'])
                 for suite in json.loads(result.stdout))
        folders = {match.group(1) for match in found if match}
        registry = json.loads((ROOT / '.claude-plugin' / 'marketplace.json').read_text())
        plugins = {Path(plugin['source']).name for plugin in registry['plugins']}

        self.assertEqual(folders - {'tests'}, {f'{name}/tests' for name in plugins if (ROOT / name / 'tests').is_dir()})


if __name__ == '__main__':
    unittest.main()
