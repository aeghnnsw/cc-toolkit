"""The version script at its command interface."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


class VersionScriptFixture(unittest.TestCase):
    """A repository with a demo plugin on three hosts and a versioned Claude Code skill, on branch master."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.write('package-validation.json', {'version': 1, 'defaults': {'exempt': ['tests/']}, 'plugins': {}})
        self.write('.claude-plugin/marketplace.json', {'name': 'fixture', 'plugins': [{'name': 'demo',
                                                                                     'source': './demo'}]})
        self.write('.agents/plugins/marketplace.json', {'name': 'fixture', 'plugins': [
            {'name': 'demo', 'source': {'source': 'local', 'path': './demo'}}]})
        self.write('demo/.claude-plugin/plugin.json', {'name': 'demo', 'version': '1.0.0'})
        self.write('demo/.codex-plugin/plugin.json', {'name': 'demo', 'version': '1.0.0', 'skills': './codex-skills/'})
        self.write('demo/.antigravity-plugin/plugin.json', {'name': 'demo', 'version': '1.0.0',
                                                            'skills': './antigravity-skills/'})
        self.write('demo/skills/greet/SKILL.md', '---\nname: greet\nversion: 1.0.0\ndescription: Hello.\n---\nHello.\n')
        for folder in ('codex-skills', 'antigravity-skills'):
            self.write(f'demo/{folder}/greet/SKILL.md', '---\nname: greet\ndescription: Hello.\n---\nHello.\n')
        self.commit()

    def git(self, *args, check=True):
        result = subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=self.root, text=True,
                                capture_output=True)
        if check and result.returncode:
            self.fail(f'git {" ".join(args)} failed: {result.stdout}{result.stderr}')
        return result

    def write(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value, indent=2) + '\n' if isinstance(value, dict) else value)

    def read(self, path):
        return (self.root / path).read_text()

    def commit(self, message='Fixture change'):
        self.git('add', '-A')
        self.git('commit', '-qm', message)

    def run_script(self, name, *args):
        result = subprocess.run([sys.executable, str(SCRIPTS / name), *args], cwd=self.root, text=True,
                                capture_output=True)
        self.assertNotIn('Traceback', result.stderr)
        return result

    def validate(self, base='master'):
        return self.run_script('validate_packages.py', '--base', base)

    def snapshot(self):
        return {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file() and '.git' not in path.parts}


class VersionScriptTests(VersionScriptFixture):
    def change(self, branch):
        """On a new branch from master, change a shared file and the skill, and raise every version to 1.1.0."""
        self.git('switch', '-q', '-c', branch, 'master')
        self.write(f'demo/scripts/{branch}.py', f'# {branch}\n')
        self.write(f'demo/skills/greet/{branch}.md', f'{branch} notes.\n')
        for host in ('claude', 'codex', 'antigravity'):
            path = f'demo/.{host}-plugin/plugin.json'
            self.write(path, self.read(path).replace('"1.0.0"', '"1.1.0"'))
        self.write('demo/skills/greet/SKILL.md', self.read('demo/skills/greet/SKILL.md').replace('1.0.0', '1.1.0'))
        self.commit(branch)

    def test_rebase_keeps_the_versions_of_master_and_the_script_raises_them_above_master(self):
        self.change('first')
        self.change('second')
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.git('switch', '-q', 'master')
        self.git('merge', '-q', '--ff-only', 'first')
        self.git('switch', '-q', 'second')
        self.git('rebase', '-q', 'master')
        # Git merges the equal versions of both sides without a conflict, so the branch is left at the versions of
        # master.
        self.assertIn('demo [claude]: version must increase above 1.1.0', self.validate().stderr)

        result = self.run_script('next_versions.py', '--base', 'master')
        self.assertEqual(result.returncode, 0, result.stderr)
        for host in ('claude', 'codex', 'antigravity'):
            path = f'demo/.{host}-plugin/plugin.json'
            with self.subTest(host=host):
                self.assertEqual(json.loads(self.read(path))['version'], '1.2.0')
                self.assertIn(f'demo [{host}]: 1.1.0 -> 1.2.0 in {path}', result.stdout)
        self.assertEqual(self.read('demo/.codex-plugin/plugin.json'),
                         json.dumps({'name': 'demo', 'version': '1.2.0', 'skills': './codex-skills/'}, indent=2) + '\n')
        self.assertIn('version: 1.2.0\n', self.read('demo/skills/greet/SKILL.md'))
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)

        before = self.snapshot()
        result = self.run_script('next_versions.py', '--base', 'master')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('No change', result.stdout)
        self.assertEqual(self.snapshot(), before)

    def test_patch_part_raises_only_the_affected_host(self):
        self.git('switch', '-q', '-c', 'fix')
        self.write('demo/codex-skills/greet/SKILL.md', '---\nname: greet\ndescription: Hello.\n---\nFixed.\n')
        result = self.run_script('next_versions.py', '--base', 'master', '--part', 'patch')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([json.loads(self.read(f'demo/.{host}-plugin/plugin.json'))['version']
                          for host in ('claude', 'codex', 'antigravity')], ['1.0.0', '1.0.1', '1.0.0'])
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_raises_the_versions_of_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838). Beside
        # it, <tmp>/repo is a copy of the repository that changes a Claude Code skill file.
        self.git('switch', '-q', '-c', 'fix')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp = Path(temp.name)
        for name in ('repo', 'repo '):
            shutil.copytree(self.root, tmp / name)
        (tmp / 'repo' / 'demo' / 'skills' / 'greet' / 'notes.md').write_text('Notes.\n')
        self.root = tmp / 'repo '
        self.write('demo/codex-skills/greet/SKILL.md', '---\nname: greet\ndescription: Hello.\n---\nFixed.\n')

        result = self.run_script('next_versions.py', '--base', 'master', '--part', 'patch')

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('demo [codex]: 1.0.0 -> 1.0.1 in demo/.codex-plugin/plugin.json', result.stdout)
        for root, versions in ((tmp / 'repo ', ['1.0.0', '1.0.1', '1.0.0']), (tmp / 'repo', ['1.0.0'] * 3)):
            with self.subTest(root=root.name):
                self.assertEqual([json.loads((root / f'demo/.{host}-plugin/plugin.json').read_text())['version']
                                  for host in ('claude', 'codex', 'antigravity')], versions)

    def raise_claude(self, value, notes):
        """Change a Claude Code skill file, and raise Claude Code and the skill to value."""
        self.write(f'demo/skills/greet/{notes}.md', f'{notes}\n')
        path = 'demo/.claude-plugin/plugin.json'
        self.write(path, self.read(path).replace('"1.0.0"', f'"{value}"'))
        self.write('demo/skills/greet/SKILL.md', self.read('demo/skills/greet/SKILL.md').replace('1.0.0', value))
        self.commit(notes)

    def test_a_kept_side_of_master_gets_a_greater_version(self):
        self.git('switch', '-q', '-c', 'feature')
        self.raise_claude('1.1.0', 'feature')
        self.git('switch', '-q', 'master')
        self.raise_claude('1.2.0', 'other')
        self.git('switch', '-q', 'feature')
        self.assertNotEqual(self.git('rebase', '-q', 'master', check=False).returncode, 0)
        # Keep the side of master in each conflict, as CONTRIBUTING allows.
        self.git('checkout', '--ours', '--', 'demo/.claude-plugin/plugin.json', 'demo/skills/greet/SKILL.md')
        self.git('add', 'demo/.claude-plugin/plugin.json', 'demo/skills/greet/SKILL.md')
        self.git('-c', 'core.editor=true', 'rebase', '--continue')
        result = self.run_script('next_versions.py', '--base', 'master')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.read('demo/.claude-plugin/plugin.json'))['version'], '1.3.0')
        self.assertIn('version: 1.3.0\n', self.read('demo/skills/greet/SKILL.md'))
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
