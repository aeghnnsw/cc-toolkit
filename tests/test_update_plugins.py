"""The update script scripts/update_plugins.py at its command line, with fake claude and codex commands."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'update_plugins.py'
OLD, NEW = '1.0.0', '1.1.0'
# A fake host command. It logs its call, then writes the files and prints the text that actions.json gives for it.
FAKE = '''import json, os, sys
from pathlib import Path
state = Path(os.environ['FAKE_STATE'])
home = os.environ.get('CODEX_HOME')
call = ('CODEX_HOME=' + home + ' ' if home else '') + ' '.join([Path(sys.argv[0]).name] + sys.argv[1:])
with open(state / 'calls.jsonl', 'a') as log:
    log.write(json.dumps({'call': call, 'cwd': os.getcwd()}) + '\\n')
action = json.loads((state / 'actions.json').read_text()).get(call, {})
for path, text in action.get('write', {}).items():
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
print(action.get('print', 'done'))
'''


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def manifests(root, versions):
    """Return {path: text} of both marketplace registries and the manifests of versions.

    versions maps a plugin to (Claude version, Codex version or None).
    """
    files = {
        root / '.claude-plugin' / 'marketplace.json': json.dumps(
            {'name': 'cc-toolkit', 'plugins': [{'name': name, 'source': './' + name} for name in versions]}),
        root / '.agents' / 'plugins' / 'marketplace.json': json.dumps(
            {'name': 'cc-toolkit', 'plugins': [{'name': name, 'source': {'source': 'local', 'path': './' + name}}
                                               for name, (_, codex) in versions.items() if codex]}),
    }
    for name, (claude, codex) in versions.items():
        files[root / name / '.claude-plugin' / 'plugin.json'] = json.dumps({'name': name, 'version': claude})
        if codex:
            files[root / name / '.codex-plugin' / 'plugin.json'] = json.dumps(codex_manifest(name, codex))
    return files


def codex_manifest(name, version):
    manifest = {'name': name, 'version': version}
    if name == 'hooked':
        manifest['hooks'] = './hooks/hooks.codex.json'
    return manifest


def codex_copy(cache, name, version):
    """Return {path: text} of an installed Codex copy."""
    folder = cache / name / version
    files = {folder / '.codex-plugin' / 'plugin.json': json.dumps(codex_manifest(name, version))}
    if name == 'hooked':
        files[folder / 'hooks' / 'hooks.codex.json'] = json.dumps({'version': version})
    return files


class UpdateScriptTests(unittest.TestCase):
    """A cc-toolkit checkout whose origin/master has three plugins, a Claude Code home, and two Codex homes.

    origin/master: hooked and plain at NEW for both hosts (hooked declares Codex hooks), claude-only at NEW for
    Claude Code only. Claude Code has hooked and plain at OLD (user scope; plain is disabled) and claude-only at OLD
    in a project. The default Codex home has hooked and plain at OLD (plain is disabled), and its upgrade installs
    NEW. The Codex home codex-2 has hooked at NEW and a stale install of plain at OLD: its upgrade changes nothing,
    and only `codex plugin add` installs NEW. Its marketplace clone is a Git clone of origin; the other marketplace
    clones are plain folders. The project update of claude-only changes nothing.
    """

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.home = self.tmp / 'home'
        self.repo = self.tmp / 'repo'
        self.state = self.tmp / 'state'
        self.project = self.home / 'project'
        for folder in (self.home, self.repo, self.state, self.project):
            folder.mkdir(parents=True)
        self.env = {name: value for name, value in os.environ.items()
                    if name not in ('CLAUDE_CONFIG_DIR', 'CLAUDE_CODE_PLUGIN_CACHE_DIR', 'CODEX_HOME')}
        self.env.update(HOME=str(self.home), FAKE_STATE=str(self.state), GIT_CEILING_DIRECTORIES=str(self.tmp),
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='Fixture',
                        GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_NAME='Fixture',
                        GIT_COMMITTER_EMAIL='fixture@example.invalid')
        bin_folder = self.tmp / 'bin'
        for name in ('claude', 'codex'):
            write(bin_folder / name, f'#!{sys.executable}\n{FAKE}')
            (bin_folder / name).chmod(0o755)
        self.env['PATH'] = f'{bin_folder}{os.pathsep}{self.env["PATH"]}'

        master = {'hooked': (NEW, NEW), 'plain': (NEW, NEW), 'claude-only': (NEW, None)}
        for path, text in manifests(self.repo, master).items():
            write(path, text)
        for args in (('init', '-q', '-b', 'master'), ('add', '-A'), ('commit', '-qm', 'Fixture'),
                     ('init', '-q', '--bare', str(self.tmp / 'origin.git')),
                     ('remote', 'add', 'origin', str(self.tmp / 'origin.git')), ('push', '-q', 'origin', 'master')):
            subprocess.run(['git', *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

        self.claude = self.home / '.claude'
        self.codex = self.home / '.codex'
        self.codex2 = self.home / '.codex-t3' / 'codex-2'
        old = {'hooked': (OLD, OLD), 'plain': (OLD, OLD), 'claude-only': (OLD, None)}
        files = manifests(self.claude / 'plugins' / 'marketplaces' / 'cc-toolkit', old)
        files[self.claude / 'plugins' / 'installed_plugins.json'] = self.installed(OLD, OLD)
        files[self.claude / 'plugins' / 'known_marketplaces.json'] = json.dumps(
            {'cc-toolkit': {'lastUpdated': 'before-1'}, 'other': {'lastUpdated': 'before-2'}})
        files[self.claude / 'settings.json'] = json.dumps(
            {'enabledPlugins': {'plain@cc-toolkit': False}, 'env': {'TOKEN': 'secret-value'}})
        files.update(manifests(self.codex / '.tmp' / 'marketplaces' / 'cc-toolkit', old))
        files.update(codex_copy(self.codex / 'plugins' / 'cache' / 'cc-toolkit', 'hooked', OLD))
        files.update(codex_copy(self.codex / 'plugins' / 'cache' / 'cc-toolkit', 'plain', OLD))
        files[self.codex / 'config.toml'] = '[plugins."plain@cc-toolkit"]\nenabled = false\n'
        subprocess.run(['git', 'clone', '-q', str(self.tmp / 'origin.git'),
                        str(self.codex2 / '.tmp' / 'marketplaces' / 'cc-toolkit')],
                       env=self.env, check=True, capture_output=True)
        files.update(codex_copy(self.codex2 / 'plugins' / 'cache' / 'cc-toolkit', 'hooked', NEW))
        files.update(codex_copy(self.codex2 / 'plugins' / 'cache' / 'cc-toolkit', 'plain', OLD))
        files[self.codex2 / 'config.toml'] = 'model = "fixture"\n'
        for path, text in files.items():
            write(path, text)

        new_claude_clone = manifests(self.claude / 'plugins' / 'marketplaces' / 'cc-toolkit', master)
        new_claude_clone[self.claude / 'plugins' / 'known_marketplaces.json'] = json.dumps(
            {'cc-toolkit': {'lastUpdated': 'after-1'}, 'other': {'lastUpdated': 'before-2'}})
        upgrade = manifests(self.codex / '.tmp' / 'marketplaces' / 'cc-toolkit', master)
        upgrade.update(codex_copy(self.codex / 'plugins' / 'cache' / 'cc-toolkit', 'hooked', NEW))
        upgrade.update(codex_copy(self.codex / 'plugins' / 'cache' / 'cc-toolkit', 'plain', NEW))
        add = codex_copy(self.codex2 / 'plugins' / 'cache' / 'cc-toolkit', 'plain', NEW)
        add[self.codex2 / 'config.toml'] = 'model = "fixture"\n[plugins."plain@cc-toolkit"]\nenabled = true\n'
        codex2 = f'CODEX_HOME={self.codex2} '
        actions = {
            'claude plugin marketplace update cc-toolkit': {'write': new_claude_clone},
            'claude plugin update hooked@cc-toolkit --scope user': {
                'write': {self.claude / 'plugins' / 'installed_plugins.json': self.installed(NEW, OLD)}},
            'claude plugin update plain@cc-toolkit --scope user': {
                'write': {self.claude / 'plugins' / 'installed_plugins.json': self.installed(NEW, NEW)}},
            'codex plugin marketplace upgrade cc-toolkit': {'write': upgrade},
            codex2 + 'codex plugin marketplace upgrade cc-toolkit': {
                'print': 'Marketplace `cc-toolkit` is already up to date.'},
            codex2 + 'codex plugin add plain@cc-toolkit': {'write': add},
        }
        (self.state / 'actions.json').write_text(json.dumps(
            {call: {**action, 'write': {str(path): text for path, text in action.get('write', {}).items()}}
             for call, action in actions.items()}))

    def installed(self, hooked, plain):
        """Return installed_plugins.json with hooked and plain at user scope, and claude-only at OLD in a project."""
        return json.dumps({'version': 2, 'plugins': {
            'hooked@cc-toolkit': [{'scope': 'user', 'version': hooked}],
            'plain@cc-toolkit': [{'scope': 'user', 'version': plain}],
            'claude-only@cc-toolkit': [{'scope': 'project', 'version': OLD, 'projectPath': str(self.project)}],
        }})

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=self.env, text=True,
                              capture_output=True)

    def calls(self):
        log = self.state / 'calls.jsonl'
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def test_runs_the_update_commands_of_each_home(self):
        result = self.run_script()
        codex2 = f'CODEX_HOME={self.codex2} '
        self.assertEqual([call['call'] for call in self.calls()], [
            'claude plugin marketplace update cc-toolkit',
            'claude plugin update hooked@cc-toolkit --scope user',
            'claude plugin update plain@cc-toolkit --scope user',
            'claude plugin update claude-only@cc-toolkit --scope project',
            'codex plugin marketplace upgrade cc-toolkit',
            codex2 + 'codex plugin marketplace upgrade cc-toolkit',
            codex2 + 'codex plugin add plain@cc-toolkit',
        ], result.stdout + result.stderr)
        self.assertEqual(self.calls()[3]['cwd'], str(self.project))

    def test_prints_the_version_table(self):
        result = self.run_script()
        table = '\n'.join([
            '| Plugin | Claude Code | Codex ~/.codex | Codex ~/.codex-t3/codex-2 |',
            '|---|---|---|---|',
            f'| hooked | {NEW} / {NEW} | {NEW} / {NEW} | {NEW} / {NEW} |',
            f'| plain | {NEW} / {NEW} (disabled) | {NEW} / {NEW} (disabled) | {NEW} / {NEW} |',
            f'| claude-only | {OLD} (project ~/project) / {NEW} | no Codex manifest | no Codex manifest |',
        ])
        self.assertIn(table, result.stdout)
        self.assertIn('Result: 1 installed copy differs from origin/master.', result.stdout)
        self.assertEqual(result.returncode, 1)

    def test_reports_the_commit_of_each_marketplace_clone(self):
        result = self.run_script()
        master = subprocess.run(['git', 'rev-parse', 'master'], cwd=self.repo, env=self.env, text=True,
                                capture_output=True, check=True).stdout.strip()
        self.assertIn('\n'.join([
            '- Claude Code ~/.claude/plugins/marketplaces/cc-toolkit: not a Git checkout.',
            '- Codex ~/.codex/.tmp/marketplaces/cc-toolkit: not a Git checkout.',
            f'- Codex ~/.codex-t3/codex-2/.tmp/marketplaces/cc-toolkit: {master[:12]}, the commit of origin/master.',
        ]), result.stdout)

    def test_reports_the_changed_settings_keys(self):
        result = self.run_script()
        self.assertIn('\n'.join([
            '- ~/.claude/plugins/installed_plugins.json: changed. Changed keys: plugins.hooked@cc-toolkit.0.version, '
            'plugins.plain@cc-toolkit.0.version.',
            '- ~/.claude/plugins/known_marketplaces.json: changed. Changed keys: cc-toolkit.lastUpdated.',
            '- ~/.claude/settings.json: unchanged (same hash).',
            '- ~/.codex/config.toml: unchanged (same hash).',
            '- ~/.codex-t3/codex-2/config.toml: changed. Added keys: plugins.plain@cc-toolkit.enabled.',
        ]), result.stdout)
        for value in ('before-1', 'after-1', 'secret-value'):
            self.assertNotIn(value, result.stdout)

    def test_reports_the_codex_hook_trust(self):
        result = self.run_script()
        self.assertIn('- ~/.codex: the files of hooked changed, so their hooks need trust again.', result.stdout)
        self.assertIn('- ~/.codex-t3/codex-2: the files of hooked did not change, so their hook trust stays.',
                      result.stdout)

    def test_dry_run_prints_the_commands_and_runs_none(self):
        result = self.run_script('--dry-run')
        self.assertEqual(self.calls(), [])
        self.assertIn('\n'.join([
            '$ claude plugin marketplace update cc-toolkit',
            '$ claude plugin update hooked@cc-toolkit --scope user',
            '$ claude plugin update plain@cc-toolkit --scope user',
            f'$ cd {self.project} && claude plugin update claude-only@cc-toolkit --scope project',
            '$ codex plugin marketplace upgrade cc-toolkit',
            f'$ CODEX_HOME={self.codex2} codex plugin marketplace upgrade cc-toolkit',
        ]), result.stdout)
        self.assertIn(f'| hooked | {OLD} / {NEW} | {OLD} / {NEW} | {NEW} / {NEW} |', result.stdout)
        self.assertNotIn('Settings files', result.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_reads_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838). Beside
        # it, <tmp>/repo is a repository with no origin.
        spaced = self.tmp / 'repo '
        self.repo.rename(spaced)
        self.repo = spaced
        subprocess.run(['git', 'init', '-q', '-b', 'master', str(self.tmp / 'repo')], env=self.env, check=True,
                       capture_output=True)
        master = subprocess.run(['git', 'rev-parse', 'master'], cwd=self.repo, env=self.env, text=True,
                                capture_output=True, check=True).stdout.strip()

        result = self.run_script('--dry-run')

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f'\nVersions now: installed / origin/master {master[:12]}.\n', result.stdout)
        self.assertIn(f'| hooked | {OLD} / {NEW} | {OLD} / {NEW} | {NEW} / {NEW} |', result.stdout)


if __name__ == '__main__':
    unittest.main()
