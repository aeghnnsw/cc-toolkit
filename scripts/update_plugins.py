#!/usr/bin/env python3
"""Update the installed cc-toolkit plugins of Claude Code and Codex to origin/master, and report the result.

Run it from a cc-toolkit checkout. It fetches origin/master, then runs the update commands of README.md
("Updates and removal") for each home that core-hooks/scripts/stale_install_check.py finds:

- Claude Code: `claude plugin marketplace update cc-toolkit`, then `claude plugin update <plugin>@cc-toolkit --scope
  <scope>` for each installed copy. A project or local copy updates in its project folder.
- Codex, for each group of homes that share a plugin cache and a marketplace clone: `codex plugin marketplace upgrade
  cc-toolkit`, then `codex plugin add <plugin>@cc-toolkit` for each stale install that the upgrade leaves.

Then it prints the commit of each marketplace clone, the version table (installed / origin/master), the changed keys
of each settings file that the commands can write, and the Codex hook trust. It exits with status 1 when a command
fails or an installed copy differs from origin/master. --dry-run fetches origin/master, prints the update commands,
the commit of each marketplace clone, and the version table, runs no update command, and exits with status 0.
"""
import argparse
from collections import namedtuple
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tomllib


STALE_CHECK = Path(__file__).resolve().parents[1] / 'core-hooks' / 'scripts' / 'stale_install_check.py'


def load_stale_check():
    """Return the module of the core-hooks stale-install check, which finds the homes and the installed copies."""
    spec = importlib.util.spec_from_file_location('stale_install_check', STALE_CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stale_check = load_stale_check()
MARKETPLACE = stale_check.MARKETPLACE
# One column of the version table: copies maps a plugin to [(version, label)], with an empty label for a user copy.
Column = namedtuple('Column', 'title copies disabled host master')


class Command:
    """A host command with its Codex home and working folder."""

    def __init__(self, argv, codex_home=None, cwd=None):
        self.argv, self.codex_home, self.cwd = argv, codex_home, cwd

    def text(self):
        prefix = f'cd {shlex.quote(str(self.cwd))} && ' if self.cwd else ''
        if self.codex_home is not None:
            prefix += stale_check.codex_prefix(self.codex_home)
        return prefix + shlex.join(self.argv)

    def run(self):
        """Run the command with its output on this output. Return its exit status."""
        print(f'$ {self.text()}', flush=True)
        env = dict(os.environ)
        if self.codex_home is not None:
            if stale_check.codex_prefix(self.codex_home):
                env['CODEX_HOME'] = str(self.codex_home)
            else:
                env.pop('CODEX_HOME', None)  # The default home ~/.codex.
        try:
            return subprocess.run(self.argv, cwd=self.cwd, env=env).returncode
        except OSError as error:
            print(error, flush=True)
            return 127


def checkout_root():
    """Return the root of the cc-toolkit checkout of the working folder after a fetch of origin/master, or exit."""
    top = stale_check.git(Path.cwd(), 'rev-parse', '--show-toplevel')
    if not top:
        sys.exit('update_plugins.py: run the script from a cc-toolkit checkout')
    # git ends the path with a line break; the path itself can end in a space (#838).
    root = Path(top.rstrip('\n'))
    fetch = subprocess.run(['git', '-C', str(root), 'fetch', '-q', 'origin', 'master'], capture_output=True, text=True)
    if fetch.returncode:
        sys.exit(f'update_plugins.py: git fetch origin master failed: {fetch.stderr.strip()}')
    marketplace = stale_check.load_json(stale_check.git(root, 'show', f'origin/master:{stale_check.CLAUDE[0]}'))
    if not isinstance(marketplace, dict) or marketplace.get('name') != MARKETPLACE:
        sys.exit(f'update_plugins.py: origin/master of {root} has no {MARKETPLACE} marketplace')
    return root


def claude_config_dir():
    """Return the Claude Code configuration folder: CLAUDE_CONFIG_DIR, or ~/.claude."""
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')


def claude_folders():
    """Return [(plugin folder, its installed cc-toolkit copies)] for each Claude Code folder with such a copy."""
    folders = []
    for folder in stale_check.claude_plugin_folders():
        installs = list(stale_check.claude_installs(folder))
        if installs:
            folders.append((folder, installs))
    return folders


def claude_commands(folders):
    """Return the Claude Code update commands. The claude command chooses its plugin folder, so they run once."""
    commands, seen = [], set()
    for _, installs in folders:
        for plugin, _, scope, project in installs:
            if (plugin, scope, project) not in seen:
                seen.add((plugin, scope, project))
                commands.append(Command(['claude', 'plugin', 'update', f'{plugin}@{MARKETPLACE}', '--scope', scope],
                                        cwd=project))
    if commands:
        commands.insert(0, Command(['claude', 'plugin', 'marketplace', 'update', MARKETPLACE]))
    return commands


def codex_copies(cache):
    """Return {plugin: version of its greatest version folder} of each installed Codex copy in a plugin cache."""
    copies = {}
    for plugin in sorted(path.name for path in Path(cache).iterdir() if path.is_dir()):
        if version := stale_check.codex_version(Path(cache), plugin):
            copies[plugin] = version
    return copies


def stale_installs(cache, clone):
    """Return each Codex plugin whose installed copy is older than the marketplace clone."""
    installed = codex_copies(cache)
    latest = stale_check.clone_versions(clone, stale_check.CODEX) if clone else {}
    return [plugin for plugin, version in latest.items() if plugin in installed and installed[plugin] < version]


def run_commands(dry_run=False):
    """Run the update commands of each home. Return the commands that failed, with the reason.

    A dry run prints the commands and runs none.
    """
    failed = []

    def run(command):
        if dry_run:
            print(f'$ {command.text()}')
        elif command.cwd and not os.path.isdir(command.cwd):
            print(f'$ {command.text()}\nThe project folder does not exist, so the command did not run.', flush=True)
            failed.append((command, 'no project folder'))
        elif status := command.run():
            failed.append((command, f'exit status {status}'))

    for command in claude_commands(claude_folders()):
        run(command)
    groups = stale_check.codex_groups()
    for home, cache, clone in groups:
        run(Command(['codex', 'plugin', 'marketplace', 'upgrade', MARKETPLACE], codex_home=home))
        for plugin in [] if dry_run else stale_installs(cache, clone):
            run(Command(['codex', 'plugin', 'add', f'{plugin}@{MARKETPLACE}'], codex_home=home))
    if dry_run and groups:
        print(f'After each Codex upgrade, `codex plugin add <plugin>@{MARKETPLACE}` runs for each stale install that '
              'the upgrade leaves.')
    return failed


def tilde(path):
    """Return a path with the home folder written as ~."""
    path, home = str(path), str(Path.home())
    return '~' + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def version_text(version):
    return stale_check.version_text(version) if version else 'unknown'


def clone_lines(root):
    """Return a line with the commit of each marketplace clone, compared with origin/master."""
    master = stale_check.git(root, 'rev-parse', 'origin/master').strip()
    clones = [('Claude Code', folder / 'marketplaces' / MARKETPLACE) for folder, _ in claude_folders()]
    clones += [('Codex', clone or home / '.tmp' / 'marketplaces' / MARKETPLACE)
               for home, _, clone in stale_check.codex_groups()]
    lines = []
    for host, clone in clones:
        head = (stale_check.git(clone, 'rev-parse', 'HEAD') or '').strip() if (clone / '.git').exists() else ''
        if not clone.is_dir():
            state = 'missing'
        elif not head:
            state = 'not a Git checkout'
        else:
            state = f'{head[:12]}, {"the" if head == master else "not the"} commit of origin/master'
        lines.append(f'- {host} {tilde(clone)}: {state}.')
    return lines


def read_toml(path):
    """Return the parsed TOML file, or {} when it is missing or bad."""
    try:
        return tomllib.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def disabled_claude():
    """Return the plugin keys that the Claude Code user settings disable."""
    settings = stale_check.load_json(stale_check.read_file(claude_config_dir() / 'settings.json'))
    enabled = settings.get('enabledPlugins') if isinstance(settings, dict) else None
    return {key for key, value in enabled.items() if value is False} if isinstance(enabled, dict) else set()


def disabled_codex(home):
    """Return the plugin keys that the configuration of a Codex home disables."""
    plugins = read_toml(Path(home) / 'config.toml').get('plugins')
    if not isinstance(plugins, dict):
        return set()
    return {key for key, value in plugins.items() if isinstance(value, dict) and value.get('enabled') is False}


def cell(installed, master, disabled, host):
    """Return the table cell of one plugin in one home, and whether the installed copy differs from origin/master.

    installed is a list of (version, label) of the installed copies, with an empty label for a user copy.
    """
    if not installed:
        return (f'not installed / {version_text(master)}' if master else f'no {host} manifest'), False
    text = ', '.join(version_text(version) + (f' ({label})' if label else '') for version, label in installed)
    text += f' / {version_text(master)}' if master else ' / not on origin/master'
    return text + (' (disabled)' if disabled else ''), any(version != master for version, _ in installed)


def version_table(root):
    """Return the lines of the version table, and the number of installed copies that differ from origin/master."""
    def read(path):
        return stale_check.git(root, 'show', f'origin/master:{path}')

    master_claude = stale_check.host_versions(read, stale_check.CLAUDE)
    master_codex = stale_check.host_versions(read, stale_check.CODEX)
    columns = []
    folders = claude_folders()
    for folder, installs in folders:
        copies = {}
        for plugin, version, scope, project in installs:
            label = '' if scope == 'user' and not project else ' '.join(filter(None, (scope, project and tilde(project))))
            copies.setdefault(plugin, []).append((version, label))
        title = 'Claude Code' + (f' {tilde(folder)}' if len(folders) > 1 else '')
        columns.append(Column(title, copies, disabled_claude(), 'Claude Code', master_claude))
    groups = stale_check.codex_groups()
    for home, cache, _ in groups:
        copies = {plugin: [(version, '')] for plugin, version in codex_copies(cache).items()}
        title = 'Codex' + (f' {tilde(home)}' if len(groups) > 1 else '')
        columns.append(Column(title, copies, disabled_codex(home), 'Codex', master_codex))
    plugins = list(master_claude) + [plugin for plugin in master_codex if plugin not in master_claude]
    plugins += sorted({plugin for column in columns for plugin in column.copies} - set(plugins))
    lines = ['| Plugin | ' + ' | '.join(column.title for column in columns) + ' |', '|---' * (len(columns) + 1) + '|']
    differing = 0
    for plugin in plugins:
        cells = []
        for column in columns:
            text, differs = cell(column.copies.get(plugin), column.master.get(plugin),
                                 f'{plugin}@{MARKETPLACE}' in column.disabled, column.host)
            cells.append(text)
            differing += differs
        lines.append(f'| {plugin} | ' + ' | '.join(cells) + ' |')
    return lines, differing


def settings_files():
    """Return the real path of each settings file that the update commands can write, once each."""
    paths = []
    for folder in stale_check.claude_plugin_folders():
        paths += [folder / 'installed_plugins.json', folder / 'known_marketplaces.json']
    paths += [claude_config_dir() / 'settings.json', Path.home() / '.claude' / 'settings.json']
    paths += [home / 'config.toml' for home, _, _ in stale_check.codex_groups()]
    return list(dict.fromkeys(os.path.realpath(path) for path in paths))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def key_hashes(value, prefix=''):
    """Return {dotted key path: hash of its value} of each leaf of parsed JSON or TOML."""
    if isinstance(value, dict) and value:
        items = value.items()
    elif isinstance(value, list) and value:
        items = enumerate(value)
    else:
        return {prefix: digest(json.dumps(value, sort_keys=True, default=str).encode())}
    hashes = {}
    for key, item in items:
        hashes.update(key_hashes(item, f'{prefix}.{key}' if prefix else str(key)))
    return hashes


def snapshot(path):
    """Return (hash of the file, {key path: hash of its value} or None when it does not parse), or None."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    try:
        parsed = tomllib.loads(data.decode()) if path.endswith('.toml') else json.loads(data)
    except ValueError:  # UnicodeDecodeError and tomllib.TOMLDecodeError are ValueErrors.
        return digest(data), None
    return digest(data), key_hashes(parsed)


def settings_line(path, before, after):
    """Return the report line of one settings file, or None when it is missing before and after the commands.

    The line names the keys only. A value can be a token.
    """
    name = tilde(path)
    if before is None and after is None:
        return None
    if after is None:
        return f'- {name}: removed.'
    if before is not None and before[0] == after[0]:
        return f'- {name}: unchanged (same hash).'
    state = 'created' if before is None else 'changed'
    old, new = before[1] if before else {}, after[1]
    if old is None or new is None:
        return f'- {name}: {state}. The file does not parse, so no key names.'
    groups = (('Changed keys', sorted(key for key in old.keys() & new.keys() if old[key] != new[key])),
              ('Added keys', sorted(new.keys() - old.keys())), ('Removed keys', sorted(old.keys() - new.keys())))
    parts = [f'{title}: {", ".join(keys)}.' for title, keys in groups if keys]
    return f'- {name}: {state}. ' + (' '.join(parts) if parts else 'The keys and values are the same.')


def hook_copies():
    """Return {Codex home: {plugin: hash of its files}} of each installed Codex copy whose manifest declares hooks.

    Codex ends the trust of a plugin hook when a file of the plugin changes.
    """
    copies = {}
    for home, cache, _ in stale_check.codex_groups():
        hashes = copies.setdefault(home, {})
        for plugin, version in codex_copies(cache).items():
            folder = cache / plugin / stale_check.version_text(version)
            manifest = stale_check.load_json(stale_check.read_file(folder / stale_check.CODEX[1] / 'plugin.json'))
            if isinstance(manifest, dict) and manifest.get('hooks'):
                files = sorted(path for path in folder.rglob('*') if path.is_file() and '__pycache__' not in path.parts)
                hashes[plugin] = digest(b''.join(str(path.relative_to(folder)).encode() + b'\0'
                                                 + digest(path.read_bytes()).encode() for path in files))
    return copies


def english_list(items):
    """Return sorted items as 'a', 'a and b', or 'a, b, and c'."""
    items = sorted(items)
    return ' and '.join(items) if len(items) < 3 else ', '.join(items[:-1]) + ', and ' + items[-1]


def hook_trust_lines(before, after):
    """Return a line for each Codex home with an installed copy that declares hooks."""
    lines = []
    for home in after:
        old, new = before.get(home, {}), after[home]
        changed = [plugin for plugin in new.keys() | old.keys() if old.get(plugin) != new.get(plugin)]
        if changed:
            lines.append(f'- {tilde(home)}: the files of {english_list(changed)} changed, so their hooks need trust '
                         'again. In the Codex TUI, choose "Review hooks" or "Trust all and continue" at the "Hooks '
                         'need review" prompt, or use /hooks.')
        elif new:
            lines.append(f'- {tilde(home)}: the files of {english_list(new)} did not change, so their hook trust '
                         'stays.')
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true',
                        help='fetch origin/master, print the update commands, the commit of each marketplace clone, '
                             'and the version table, run no update command, and exit with status 0')
    args = parser.parse_args()
    root = checkout_root()
    commit = stale_check.git(root, 'rev-parse', '--short=12', 'origin/master').strip()
    if args.dry_run:
        print('Commands (dry run; none runs):')
        run_commands(dry_run=True)
        print('\nMarketplace clones now:')
        print('\n'.join(clone_lines(root)))
        print(f'\nVersions now: installed / origin/master {commit}.')
        print('\n'.join(version_table(root)[0]))
        return 0
    files = settings_files()
    before = {path: snapshot(path) for path in files}
    hooks_before = hook_copies()
    print('Commands:', flush=True)
    failed = run_commands()
    lines, differing = version_table(root)
    settings = [settings_line(path, before[path], snapshot(path)) for path in files]
    print('\nMarketplace clones:')
    print('\n'.join(clone_lines(root)))
    print(f'\nVersions: installed / origin/master {commit}.')
    print('\n'.join(lines))
    print('\nSettings files: a hash and the key names before the commands, compared after.')
    print('\n'.join(line for line in settings if line))
    trust = hook_trust_lines(hooks_before, hook_copies())
    if trust:
        print('\nCodex hook trust:')
        print('\n'.join(trust))
    problems = []
    if differing:
        problems.append(f'{differing} installed {"copy differs" if differing == 1 else "copies differ"} from '
                        'origin/master.')
    if failed:
        problems.append(f'{len(failed)} {"command" if len(failed) == 1 else "commands"} failed: '
                        + '; '.join(f'{command.text()} ({reason})' for command, reason in failed) + '.')
    print('\nResult: ' + (' '.join(problems) if problems else
                          'each installed copy matches origin/master, and each command succeeded.'))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
