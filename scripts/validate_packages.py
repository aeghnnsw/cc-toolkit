#!/usr/bin/env python3
"""Read-only package and release checks for the cc-toolkit marketplace."""
import argparse
import ast
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import subprocess
import sys
import time
import tokenize
try:
    import tomllib
except ModuleNotFoundError:
    sys.exit(f'FAIL: the validator needs Python 3.11 or newer for tomllib. Python {sys.version.split()[0]} is running. '
             'Run:\n' + shlex.join(['uv', 'run', '--no-project', '--python', '>=3.11', 'python', *sys.argv]))


REGISTRIES = {'claude': '.claude-plugin/marketplace.json', 'codex': '.agents/plugins/marketplace.json'}
# A manifest host has no registry: its manifest in a plugin directory that a registry lists is its registration.
MANIFEST_HOSTS = ('antigravity',)
HOSTS = (*REGISTRIES, *MANIFEST_HOSTS)
# The fields of the Antigravity manifest schema. The Antigravity loader ignores other fields.
MANIFEST_FIELDS = {'antigravity': {
    'name', 'displayName', 'description', 'version', 'disabled', 'logo', 'suggestedPrompts', 'skills', 'author',
    'homepage', 'repository', 'license', 'keywords', 'extensions'}}
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
CONVENTIONAL_PATHS = {
    'claude': {'skills': 'skills/', 'agents': 'agents/', 'commands': 'commands/', 'hooks': 'hooks/hooks.json'},
    'codex': {'skills': 'skills/'},
    'antigravity': {'skills': 'skills/', 'agents': 'agents/', 'hooks': 'hooks.json', 'mcpServers': 'mcp_config.json',
                    'rules': 'rules/'},
}
# Claude Code loads agents/ as well as the agent files that its manifest declares.
ADDITIVE_PATHS = {('claude', 'agents')}
DIRECTORY_FIELDS = ('skills', 'agents', 'commands', 'rules')


class InvalidPackage(ValueError):
    """A repository contract cannot be satisfied."""


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True)
    if result.returncode:
        raise InvalidPackage(f'Git {args[0]} failed: {result.stderr.decode(errors="replace").strip()}')
    return result.stdout


def local_path(value):
    if not isinstance(value, str) or not value or '\\' in value or '\0' in value:
        raise InvalidPackage(f'expected a local relative path, got {value!r}')
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise InvalidPackage(f'path must stay inside its package: {value!r}')
    return path.as_posix()


def require_path(root, relative, owner=None):
    target = root / relative
    owner = root if owner is None else owner
    try:
        if not target.resolve().is_relative_to(owner.resolve()):
            raise InvalidPackage(f'{relative}: path resolves outside its package')
    except RuntimeError as error:
        raise InvalidPackage(f'{relative}: cannot resolve path: {error}') from error
    if not target.exists():
        raise InvalidPackage(f'{relative}: missing required path')
    return target


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidPackage(f'duplicate JSON key {key!r}')
        result[key] = value
    return result


def read_json(root, path, revision=None):
    try:
        text = (git(root, 'show', f'{revision}:{path}').decode() if revision
                else require_path(root, path).read_text())
        value = json.loads(text, object_pairs_hook=unique_object)
        if not isinstance(value, dict):
            raise InvalidPackage('expected a JSON object')
        return value
    except (ValueError, OSError) as error:
        raise InvalidPackage(f'{path}: {error}') from error


def version(value, owner='plugin'):
    if not isinstance(value, str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        raise InvalidPackage(f'invalid {owner} version {value!r}; expected major.minor.patch')
    return tuple(map(int, value.split('.')))


@dataclass
class Package:
    name: str
    host: str
    source: str
    manifest_path: str
    manifest: dict


def load_packages(root, revision=None):
    packages = {}
    files = set(git(root, 'ls-tree', '-r', '--name-only', '-z', revision).decode().split('\0')) if revision else None
    for host, path in REGISTRIES.items():
        present = path in files if revision else (root / path).exists()
        if not present:
            continue
        registry = read_json(root, path, revision)
        if not isinstance(registry.get('name'), str) or not registry['name'].strip():
            raise InvalidPackage(f'{path}: missing registry name')
        if not isinstance(registry.get('plugins'), list):
            raise InvalidPackage(f'{path}: plugins must be a list')
        sources = set()
        for entry in registry['plugins']:
            if not isinstance(entry, dict) or not isinstance(entry.get('name'), str) or not NAME.fullmatch(entry['name']):
                raise InvalidPackage(f'{path}: invalid plugin name')
            name = entry['name']
            if (name, host) in packages:
                raise InvalidPackage(f'{path}: duplicate {host} registration {name}')
            source = entry.get('source')
            if host == 'codex':
                if not isinstance(source, dict) or source.get('source') != 'local':
                    raise InvalidPackage(f'{path}: {name} requires a local source')
                source = source.get('path')
            source = local_path(source)
            if source in sources:
                raise InvalidPackage(f'{path}: duplicate source {source}')
            sources.add(source)
            if not revision and not require_path(root, source).is_dir():
                raise InvalidPackage(f'{source}: plugin source must be a directory')
            packages[name, host] = load_package(root, name, host, source, revision)
    names = {}
    for package in packages.values():
        names.setdefault(package.source, {})[package.name] = None
    for source, registered in names.items():
        unique = list(registered)
        for host in MANIFEST_HOSTS:
            path = manifest_file(source, host)
            if not (path in files if revision else (root / path).exists()):
                continue
            if len(unique) > 1:
                raise InvalidPackage(f'{source}: registered as both {unique[0]} and {unique[1]}; '
                                     f'{host.capitalize()} needs one name')
            packages[unique[0], host] = load_package(root, unique[0], host, source, revision)
    return packages


def manifest_file(source, host):
    return f'{source}/.{host}-plugin/plugin.json'


def load_package(root, name, host, source, revision):
    manifest_path = manifest_file(source, host)
    if not revision:
        require_path(root, manifest_path, root / source)
    manifest = read_json(root, manifest_path, revision)
    allowed = MANIFEST_FIELDS.get(host)
    unknown = sorted(set(manifest) - allowed) if allowed else []
    if unknown:
        raise InvalidPackage(f'{manifest_path}: unknown field {unknown[0]!r}; '
                             f'{host.capitalize()} ignores fields outside its manifest schema')
    if manifest.get('name') != name:
        raise InvalidPackage(f'{manifest_path}: identity must match {name}')
    version(manifest.get('version'))
    return Package(name, host, source, manifest_path, manifest)


def declared_paths(package):
    """Paths declared by the host; absent conventional roots remain optional."""
    for field in ('skills', 'agents', 'commands', 'hooks', 'mcpServers'):
        if field not in package.manifest:
            continue
        value = package.manifest[field]
        if isinstance(value, dict) and field in ('hooks', 'mcpServers'):
            continue  # Inline metadata is not a local resource path.
        values = value if isinstance(value, list) else [value]
        if not values:
            raise InvalidPackage(f'{package.manifest_path}: {field} must not be empty')
        for item in values:
            yield field, local_path(item)


def host_paths(package):
    yield from ((field, path, True) for field, path in declared_paths(package))
    for field, path in CONVENTIONAL_PATHS[package.host].items():
        if field not in package.manifest or (package.host, field) in ADDITIVE_PATHS:
            yield field, path.rstrip('/'), False


def directory_path(package, field, path):
    """Return whether the path names a directory. A Claude Code agents field can also list Markdown files."""
    return field in DIRECTORY_FIELDS and not (package.host == 'claude' and field == 'agents' and path.endswith('.md'))


def discovery_paths(root, package):
    return [(field, path) for field, path, required in host_paths(package)
            if required or (root / package.source / path).exists()]


def skill_header(path, text):
    lines = text.splitlines()
    if not lines or lines[0] != '---' or '---' not in lines[1:]:
        raise InvalidPackage(f'{path}: SKILL.md requires header delimiters')
    fields = {}
    for line in lines[1:lines.index('---', 1)]:
        match = re.match(r'^(name|description|version):\s*(.*)$', line)
        if match:
            key, value = match.groups()
            if key in fields:
                raise InvalidPackage(f'{path}: duplicate header field {key}')
            fields[key] = value.strip().strip('"\'')
    return fields


def read_skill_header(path):
    try:
        return skill_header(path, path.read_text(encoding='utf-8'))
    except UnicodeError as error:
        raise InvalidPackage(f'{path}: invalid UTF-8 text') from error


def validate_skill(path):
    fields = read_skill_header(path)
    for key in ('name', 'description'):
        if not fields.get(key) or fields[key] in ('null', '~', '|', '>'):
            raise InvalidPackage(f'{path}: requires nonempty single-line {key}')
    if not NAME.fullmatch(fields['name']):
        raise InvalidPackage(f'{path}: invalid skill name {fields["name"]!r}')
    if 'version' in fields:
        version(fields['version'], path)


def included_location(root, target, files):
    """Follow aliases through Git entries, not only the final filesystem target."""
    pending = list(target.relative_to(root).parts)
    cursor = root
    links = 0
    while pending:
        cursor = cursor / pending.pop(0)
        if cursor.is_symlink():
            links += 1
            if cursor.relative_to(root).as_posix() not in files or links > 40:
                return False
            destination = Path(os.path.abspath(cursor.parent / os.readlink(cursor)))
            if not destination.is_relative_to(root):
                return False
            pending = list(destination.relative_to(root).parts) + pending
            cursor = root
    relative = cursor.relative_to(root).as_posix()
    return relative in files or any(path.startswith(relative + '/') for path in files)


def require_included(root, target, files):
    for location in (target, target.resolve()):
        if not included_location(root, location, files):
            relative = location.relative_to(root).as_posix()
            raise InvalidPackage(f'{relative}: required resource is not included by Git; add it or correct the path')


def validate_packages(root, packages, files):
    for package in packages.values():
        require_included(root, root / package.manifest_path, files)
        # Check symlinks in Git's inventory, including ones below directory aliases.
        # Ignored local files do not become part of the package during traversal.
        for relative in files:
            if relative.startswith(package.source + '/') and (root / relative).is_symlink():
                target = require_path(root, relative, root / package.source)
                require_included(root, target, files)
        for field, relative in discovery_paths(root, package):
            target = require_path(root, f'{package.source}/{relative}', root / package.source)
            require_included(root, target, files)
            if directory_path(package, field, relative) and not target.is_dir():
                raise InvalidPackage(f'{target}: {field} must be a directory')
            if target.suffix == '.json' and target.is_file():
                read_json(root, target.relative_to(root).as_posix())
            if field == 'skills':
                for skill in target.resolve().glob('*/SKILL.md'):
                    if included_location(root, skill, files):
                        require_path(root, skill.relative_to(root).as_posix(), root / package.source)
                        require_included(root, skill, files)
                        validate_skill(skill)
        if package.host == 'antigravity':
            validate_shadowing(root, package, files)


def validate_shadowing(root, package, files):
    """Antigravity always loads skills/; a same-named skill in a declared skills path replaces that copy."""
    base = root / package.source
    declared = [path for field, path in declared_paths(package) if field == 'skills']
    for path in declared:
        if (base / path).resolve() == (base / 'skills').resolve():
            raise InvalidPackage(f'{package.manifest_path}: the skills path {path} is the Claude Code skills folder; '
                                 'declare the folder of the Antigravity copies')
    copies = {read_skill_header(skill).get('name') for path in declared for skill in (base / path).glob('*/SKILL.md')
              if included_location(root, skill, files)}
    for skill in sorted((base / 'skills').glob('*/SKILL.md')):
        name = read_skill_header(skill).get('name') if included_location(root, skill, files) else None
        if name is None or name in copies:
            continue
        expected = f'{package.source}/{declared[0]}/{skill.parent.name}/SKILL.md' if declared else None
        if expected is None:
            remedy = f'declare a skills path in {package.manifest_path}'
        elif (root / expected).is_file():
            remedy = f'set name: {name} in {expected}'
        else:
            remedy = f'add {expected}'
        raise InvalidPackage(f'{skill.relative_to(root).as_posix()}: skill {name} has no Antigravity copy; {remedy}')


RULES_PATH = 'package-validation.json'


def validate_rules(rules):
    if rules.get('version') != 1 or isinstance(rules.get('version'), bool):
        raise InvalidPackage(f'{RULES_PATH}: expected rules version 1')
    if set(rules) - {'version', 'defaults', 'plugins'}:
        raise InvalidPackage(f'{RULES_PATH}: unknown top-level field')
    defaults = rules.get('defaults', {})
    plugins = rules.get('plugins', {})
    if not isinstance(defaults, dict) or set(defaults) - {'exempt'} or not isinstance(plugins, dict):
        raise InvalidPackage(f'{RULES_PATH}: invalid defaults or plugins')
    for name, rule in [('defaults', defaults), *plugins.items()]:
        if not isinstance(rule, dict) or set(rule) - {'exempt', 'ownership', 'resources'}:
            raise InvalidPackage(f'{RULES_PATH}: invalid rule for {name}')
        exemptions = rule.get('exempt', [])
        if not isinstance(exemptions, list):
            raise InvalidPackage(f'{RULES_PATH}: {name} exemptions must be a list')
        for value in exemptions:
            local_path(value)
        for field in ('ownership', 'resources'):
            entries = rule.get(field, [])
            if not isinstance(entries, list):
                raise InvalidPackage(f'{RULES_PATH}: {name} {field} must be a list')
            seen = set()
            for entry in entries:
                if not isinstance(entry, dict) or set(entry) != {'path', 'hosts'}:
                    raise InvalidPackage(f'{RULES_PATH}: invalid {name} {field} entry')
                path = local_path(entry['path'])
                if path in seen:
                    raise InvalidPackage(f'{RULES_PATH}: duplicate {name} {field} path {path}')
                seen.add(path)
                hosts = entry['hosts']
                if (not isinstance(hosts, list) or not hosts
                        or any(not isinstance(host, str) or host not in HOSTS for host in hosts)
                        or len(set(hosts)) != len(hosts)):
                    raise InvalidPackage(f'{RULES_PATH}: invalid hosts for {name}/{path}')
    return rules


def validate_resources(root, packages, rules, files):
    for package in packages.values():
        for resource in rules.get('plugins', {}).get(package.name, {}).get('resources', []):
            if package.host not in resource['hosts']:
                continue
            relative = f'{package.source}/{local_path(resource["path"])}'
            target = require_path(root, relative, root / package.source)
            require_included(root, target, files)
            if target.suffix == '.toml':
                try:
                    tomllib.loads(target.read_text())
                except ValueError as error:
                    raise InvalidPackage(f'{relative}: invalid TOML: {error}') from error
            elif target.suffix == '.json':
                read_json(root, relative)


def matches(path, pattern):
    normalized = local_path(pattern)
    return path == normalized or (pattern.endswith('/') and path.startswith(normalized + '/'))


def inferred_owners(relative, registrations):
    for host in HOSTS:
        if matches(relative, f'.{host}-plugin/'):
            return {host}, 'host manifest'
    owners = set()
    for package in registrations:
        paths = [(field, path + '/' if directory_path(package, field, path) else path)
                 for field, path, _ in host_paths(package)]
        if any(matches(relative, path) for _, path in paths):
            owners.add(package.host)
    return (owners, 'host discovery path') if owners else (None, 'unclassified file; all registered hosts')


def rule_owners(relative, registrations, rules):
    rule = rules.get('plugins', {}).get(registrations[0].name, {})
    for field in ('resources', 'ownership'):
        entries = [entry for entry in rule.get(field, []) if matches(relative, entry['path'])]
        if entries:
            specific = max(entries, key=lambda entry: len(local_path(entry['path'])))
            return set(specific['hosts']), f'explicit {field} rule {specific["path"]}'
    exemptions = rules.get('defaults', {}).get('exempt', []) + rule.get('exempt', [])
    if any(matches(relative, pattern) for pattern in exemptions):
        return set(), 'contributor-only exemption'
    return inferred_owners(relative, registrations)


def affected_paths(package, changed, registrations, rules):
    result = []
    for path in sorted(changed):
        if not path.startswith(package.source + '/'):
            continue
        relative = path[len(package.source) + 1:]
        owners, reason = rule_owners(relative, registrations, rules)
        if owners is None or package.host in owners:
            result.append((path, reason))
    return result


def skill_files(package, files):
    """Map each skill directory name below the package's skill roots to its SKILL.md path in files."""
    roots = '|'.join(re.escape(f'{package.source}/{path}/') for field, path, _ in host_paths(package) if field == 'skills')
    found = (re.fullmatch(f'(?:{roots})([^/]+)/SKILL\\.md', path) for path in files)
    return {match[1]: match[0] for match in found if match}


def skill_version(root, path, revision=None):
    text = (git(root, 'show', f'{revision}:{path}').decode(errors='replace') if revision
            else (root / path).read_text(encoding='utf-8'))
    return skill_header(path, text).get('version')


# The squash commit subject of each pull request is the changelog. A session that started before the entry file
# folder was removed can still add an entry file, so a branch that adds or changes one fails.
ENTRY_FOLDER = 'changelog.d/'


def read_text(root, path, revision=None):
    try:
        return (git(root, 'show', f'{revision}:{path}') if revision else (root / path).read_bytes()).decode('utf-8')
    except UnicodeError as error:
        raise InvalidPackage(f'{path}: invalid UTF-8 text') from error


def validate_no_entry_files(changes):
    """Fail a branch that adds or changes a file in the old entry file folder; a branch that deletes one passes."""
    found = sorted(path for path in changes.current if path.startswith(ENTRY_FOLDER))
    if found:
        raise InvalidPackage(f'{found[0]}: delete this changelog entry file. The squash commit subject of the pull '
                             'request is the changelog; see "Changelog" in CONTRIBUTING.md')


# A history line is a sentence that only records which issue added or changed something; the issue and its pull
# request keep that history. The check reads sentences, because a wrapped sentence can put an issue link alone on a
# line.
ONE_ISSUE = r'(?:[Ii]ssues?\s+)?#\d+'
ISSUES = rf'{ONE_ISSUE}(?:(?:,\s*|,?\s+and\s+){ONE_ISSUE})*'
ISSUE_LINK = re.compile(rf'\[({ISSUES})\]\([^)\s]*\)')
# A clause starts a unit, follows the end of a sentence, a semicolon, or bold text that ends with one, or follows a
# comma.
CLAUSE_START = r'(?:^|(?<=[.;])[*_]*\s+|,\s+(?:and\s+)?)'
CHANGE_VERBS = ('adds?|added|changes?|changed|removes?|removed|replaces?|replaced|renames?|renamed|moves?|moved|'
                'makes?|made|sets?|fixe[sd]|raises?|raised|lets?|limits?|limited|starts?|started|binds?|bound|'
                'tells?|told|puts?|prints?|records?|blocks?|blocked|drops?|dropped|took|takes?|narrows?|narrowed|'
                'extends?|extended|gives?|gave')
HISTORY_LINES = (
    # An issue as the subject of a change: "Issue #520 changes cases 2 and 10", "#718 took `answer` to 480".
    re.compile(rf'{CLAUSE_START}(?P<start>{ISSUES}),?\s+(?:also\s+)?(?:{CHANGE_VERBS})\b'),
    # Cases that cover an issue or come from it: "These cases cover issue #448", "Cases 17-19 come from issue #543".
    re.compile(rf'(?P<start>\b[Cc]ases?\b[^.;]{{0,40}}?\b(?:also\s+)?(?:covers?|comes?\s+from)\s+{ISSUES})'),
    # An ADR dateline: "Added on 2026-11-21 for #433."
    re.compile(rf'{CLAUSE_START}(?P<start>Added on \d{{4}}-\d{{2}}-\d{{2}} for {ISSUES}\.)'),
)
MARKDOWN_HEADING = re.compile(r'#{1,6}(?:[ \t]|$)')
SENTENCE_END = re.compile(r'\.(?:\s|$)')
# The superseded note that CONTRIBUTING requires names its date and issue; it passes as a whole.
SUPERSEDED_NOTE = re.compile(r'\*\*Superseded(?: in part)? \(\d{4}-\d{2}-\d{2}, ')
LIST_ITEM = re.compile(r'(?:\d+\.|[-*+])\s+')
CODE_FENCE = re.compile(r'`{3,}|~{3,}')


def markdown_units(lines):
    """Yield [(line number, text)] for each paragraph, list item, and blockquote paragraph; skip fenced code
    blocks, headings, and table rows."""
    unit, fence = [], ''
    for number, line in enumerate(lines, 1):
        text = re.sub(r'^>\s?', '', line.strip()).strip()
        marker = CODE_FENCE.match(text)
        if marker and (not fence or (marker.group()[0] == fence[0] and len(marker.group()) >= len(fence))):
            fence, text = '' if fence else marker.group(), ''
        item = LIST_ITEM.match(text)
        skipped = fence or not text or MARKDOWN_HEADING.match(text) or text.startswith('|')
        if (skipped or item) and unit:
            yield unit
            unit = []
        if not skipped:
            unit.append((number, text[item.end():] if item else text))
    if unit:
        yield unit


def python_units(path, text):
    """Return [(line number, text)] for each block of comment lines and each docstring paragraph; other strings
    and code are test data."""
    lines, units, unit = text.splitlines(), [], []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                if unit and unit[-1][0] != token.start[0] - 1:
                    units.append(unit)
                    unit = []
                unit.append((token.start[0], token.string[1:].strip()))
        tree = ast.parse(text)
    except (tokenize.TokenError, SyntaxError) as error:
        raise InvalidPackage(f'{path}: cannot read its comments and docstrings: {error}') from error
    units.append(unit)
    for node in ast.walk(tree):
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body
                and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)):
            unit = []
            for number in range(node.body[0].lineno, node.body[0].end_lineno + 1):
                line = re.sub(r'^[rRuU]?("""|\'\'\'|"|\')|("""|\'\'\'|"|\')$', '', lines[number - 1].strip()).strip()
                if line:
                    unit.append((number, line))
                elif unit:
                    units.append(unit)
                    unit = []
            units.append(unit)
    return sorted(unit for unit in units if unit)


def new_history_lines(units, lines, old_lines):
    """Return [(line number, text)] for each history line of units with a line not in old_lines, in line order.
    A sentence with several matches counts once. The line number is the first new line of the sentence, and the
    text runs from its first issue reference, "Cases", or the "Added on" of an ADR dateline to the end of the
    sentence."""
    found = set()
    for unit in units:
        joined, places = '', []
        for number, text in unit:
            text = ISSUE_LINK.sub(r'\1', text)
            places.append((len(joined), len(joined) + len(text), number))
            joined += text + ' '
        if SUPERSEDED_NOTE.match(joined):
            continue
        # Each sentence end maps to the earliest match start in that sentence. The search for the end starts at
        # the match start, because an ADR dateline match holds the period that ends its sentence.
        sentences = {}
        for pattern in HISTORY_LINES:
            for match in pattern.finditer(joined):
                start = match.start('start')
                end = SENTENCE_END.search(joined, start)
                stop = end.start() + 1 if end else len(joined)
                sentences[stop] = min(start, sentences.get(stop, start))
        for stop, start in sentences.items():
            new = [number for first, last, number in places
                   if first <= stop and last >= start and lines[number - 1] not in old_lines]
            if new:
                found.add((new[0], joined[start:stop].strip()))
    return sorted(found)


def history_checked(path, sources):
    """A Python or Markdown file in a tests folder, an ADR, or a plugin script: a Python file under a scripts
    folder of a plugin directory in sources."""
    parts = PurePosixPath(path).parts
    return ((path.endswith(('.md', '.py')) and 'tests' in parts[:-1])
            or (path.endswith('.md') and parts[:2] == ('docs', 'adr'))
            or (path.endswith('.py') and any(path.startswith(f'{source}/') for source in sources)
                and 'scripts' in parts[1:-1]))


def validate_history_lines(root, changes, sources):
    # A moved file keeps the lines of its old path: --no-renames shows a move as a deletion and a new file.
    # One error lists each history line of each file, so that one run shows all of them.
    deleted, found = set(), []
    for path in sorted(changes.changed - changes.current):
        if history_checked(path, sources) and path in changes.base_files:
            deleted.update(read_text(root, path, changes.base).splitlines())
    for path in sorted(changes.current):
        if not history_checked(path, sources) or not (root / path).is_file():
            continue
        old_lines = deleted | (set(read_text(root, path, changes.base).splitlines())
                               if path in changes.base_files else set())
        text = read_text(root, path)
        lines = text.splitlines()
        units = python_units(path, text) if path.endswith('.py') else markdown_units(lines)
        found += [(path, number, sentence) for number, sentence in new_history_lines(units, lines, old_lines)]
    if found:
        raise InvalidPackage(''.join(f'{place}:{number}: a history line, "{sentence}", records which issue added '
                                     'or changed something.\n' for place, number, sentence in found)
                             + 'Keep that history in the issue and its pull request, and state only the rule and its '
                             'reason here; see "What belongs in Git" in CONTRIBUTING.md')


@dataclass
class Changes:
    """The merge base of the branch with the target ref, its files and rules there, and the changed paths."""
    base: str
    base_files: set
    old_rules: dict
    changed: set  # each changed path, including deleted ones
    current: set  # the changed paths that exist now


def branch_changes(root, rules, base_ref):
    try:
        base = git(root, 'merge-base', 'HEAD', base_ref).decode().strip()
    except InvalidPackage as error:
        raise InvalidPackage(f'comparison baseline {base_ref!r} unavailable; fetch the target history or select an available --base. {error}') from error
    base_files = set(git(root, 'ls-tree', '-r', '--name-only', '-z', base).decode().split('\0'))
    old_rules = validate_rules(read_json(root, RULES_PATH, base)) if RULES_PATH in base_files else rules
    changed = set(git(root, 'diff', '--name-only', '-z', '--no-renames', base, '--').decode().split('\0'))
    changed.update(git(root, 'ls-files', '--others', '--exclude-standard', '-z').decode().split('\0'))
    changed.discard('')
    current = {path for path in changed if (root / path).exists() or (root / path).is_symlink()}
    return Changes(base, base_files, old_rules, changed, current)


def package_changes(package, old, packages, previous, rules, changes):
    """Return [(path, reason)] for each changed path that affects the host of package, in the current or base layout."""
    current_hosts = [p for p in packages.values() if p.name == package.name]
    old_hosts = [p for p in previous.values() if p.name == package.name]
    return (affected_paths(package, changes.current, current_hosts, rules)
            + affected_paths(old, changes.changed & changes.base_files, old_hosts, changes.old_rules))


def changed_skills(root, package, old, files, changes, affected):
    """Yield (name, path, base path, affected paths) for each skill with base history that an affected path changes."""
    # Skills match by directory name, so a source move keeps their history; a new skill has none.
    former = skill_files(old, changes.base_files)
    for name, path in sorted(skill_files(package, files).items()):
        if name not in former or not (root / path).is_file():
            continue
        folders = (path.removesuffix('SKILL.md'), former[name].removesuffix('SKILL.md'))
        found = [change for change in affected if change[0].startswith(folders)]
        if found:
            yield name, path, former[name], found


def validate_releases(root, packages, rules, files, base_ref):
    changes = branch_changes(root, rules, base_ref)
    previous = load_packages(root, changes.base)
    for key, package in packages.items():
        old = previous.get(key)
        if old is None:
            continue
        affected = package_changes(package, old, packages, previous, rules, changes)
        if affected and version(package.manifest['version']) <= version(old.manifest['version']):
            raise InvalidPackage(f'{package.name} [{package.host}]: version must increase above {old.manifest["version"]}; changed {affected[0][0]} ({affected[0][1]})')
        for name, path, former, found in changed_skills(root, package, old, files, changes, affected):
            new_value, old_value = skill_version(root, path), skill_version(root, former, changes.base)
            if old_value and not new_value:
                raise InvalidPackage(f'{package.name} [{package.host}]: skill {name} lost its version {old_value} in {path}; restore the version line with a greater version; changed {found[0][0]} ({found[0][1]})')
            if new_value and old_value and version(new_value, path) <= version(old_value, former):
                raise InvalidPackage(f'{package.name} [{package.host}]: skill {name} version must increase above {old_value} in {path}; changed {found[0][0]} ({found[0][1]})')
    validate_no_entry_files(changes)
    validate_history_lines(root, changes, {p.source for p in [*packages.values(), *previous.values()]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, help='Target ref used to find the merge base with HEAD')
    args = parser.parse_args()
    start = time.monotonic()
    try:
        # git ends the path with a line break; the path itself can end in a space (#838).
        root = Path(git(Path.cwd(), 'rev-parse', '--show-toplevel').decode().rstrip('\n'))
        packages = load_packages(root)
        files = set(git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z').decode().split('\0')) - {''}
        validate_packages(root, packages, files)
        rules = validate_rules(read_json(root, RULES_PATH))
        validate_resources(root, packages, rules, files)
        validate_releases(root, packages, rules, files, args.base)
        print(f'PASS: {len(packages)} host registration(s) checked in {time.monotonic() - start:.3f}s')
        return 0
    except (InvalidPackage, OSError) as error:
        print(f'FAIL: {error}', file=sys.stderr)
        print(f'Validation completed in {time.monotonic() - start:.3f}s', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
