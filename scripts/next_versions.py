#!/usr/bin/env python3
"""Set the next free versions above the target branch for each plugin that the branch changes.

For each affected host, the script sets the manifest version, and the version of each changed skill that has one, to
the next version above the target branch tip. A version that is already above the tip stays, so a second run changes
nothing.
"""
import argparse
from pathlib import Path
import re
import sys

import validate_packages as packages


PARTS = ('major', 'minor', 'patch')
MANIFEST_VERSION = re.compile(r'("version"\s*:\s*")([^"]*)(")')
SKILL_VERSION = re.compile(r'^(version:[ \t]*["\']?)([^"\'\s]+)(["\']?[ \t]*)$', re.MULTILINE)


def raised(value, part):
    major, minor, patch = packages.version(value)
    return {'major': f'{major + 1}.0.0', 'minor': f'{major}.{minor + 1}.0', 'patch': f'{major}.{minor}.{patch + 1}'}[part]


def newest(*values):
    return max((value for value in values if value), key=packages.version)


def replace_one(path, text, pattern, old, new, what):
    """Replace the value old of the one match of pattern in text with new."""
    found = [match for match in pattern.finditer(text) if match[2] == old]
    if len(found) != 1:
        raise packages.InvalidPackage(f'{path}: found {len(found)} {what} lines with {old}; expected 1. '
                                      f'Set {new} by hand')
    return text[:found[0].start(2)] + new + text[found[0].end(2):]


def set_skill_version(path, text, old, new):
    lines = text.splitlines(keepends=True)
    end = next(index for index, line in enumerate(lines[1:], 1) if line.rstrip('\r\n') == '---')
    header = replace_one(path, ''.join(lines[:end]), SKILL_VERSION, old, new, 'frontmatter version')
    return header + ''.join(lines[end:])


def plan(root, base_ref, part):
    """Return ({path: new text}, [report line]) without writing a file."""
    now = packages.load_packages(root)
    files = set(packages.git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
                .decode().split('\0')) - {''}
    rules = packages.validate_rules(packages.read_json(root, packages.RULES_PATH))
    changes = packages.branch_changes(root, rules, base_ref)
    tip = packages.git(root, 'rev-parse', '--verify', f'{base_ref}^{{commit}}').decode().strip()
    tip_files = set(packages.git(root, 'ls-tree', '-r', '--name-only', '-z', tip).decode().split('\0'))
    previous = packages.load_packages(root, changes.base)
    latest = packages.load_packages(root, tip)
    writes, report, skills = {}, [], set()
    for key, package in sorted(now.items()):
        old = previous.get(key)
        if old is None:
            continue  # A new registration needs no increase.
        affected = packages.package_changes(package, old, now, previous, rules, changes)
        if not affected:
            continue
        floor = newest(old.manifest['version'], latest[key].manifest['version'] if key in latest else None)
        value = package.manifest['version']
        if packages.version(value) <= packages.version(floor):
            new = raised(floor, part)
            text = writes.get(package.manifest_path) or packages.read_text(root, package.manifest_path)
            writes[package.manifest_path] = replace_one(package.manifest_path, text, MANIFEST_VERSION, value, new,
                                                        '"version"')
            package.manifest['version'] = new
            report.append(f'{package.name} [{package.host}]: {value} -> {new} in {package.manifest_path}')
        tip_skills = packages.skill_files(latest[key], tip_files) if key in latest else {}
        for name, path, former, _ in packages.changed_skills(root, package, old, files, changes, affected):
            if path in skills:
                continue  # A skill folder that two hosts share.
            old_value = packages.skill_version(root, former, changes.base)
            if not old_value:
                continue  # A skill without a base version needs no increase.
            value = packages.skill_version(root, path)
            if not value:
                raise packages.InvalidPackage(f'{path}: skill {name} lost its version line; restore it, then run '
                                              'the script again')
            tip_value = packages.skill_version(root, tip_skills[name], tip) if name in tip_skills else None
            floor = newest(old_value, tip_value)
            if packages.version(value, path) <= packages.version(floor):
                new = raised(floor, part)
                writes[path] = set_skill_version(path, packages.read_text(root, path), value, new)
                skills.add(path)
                report.append(f'{package.name} skill {name}: {value} -> {new} in {path}')
    return writes, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, help='Target ref, such as origin/master; fetch it first')
    parser.add_argument('--part', choices=PARTS, default='minor',
                        help='Version part to raise above the target: minor (default), patch for a fix, or major')
    args = parser.parse_args()
    try:
        # git ends the path with a line break; the path itself can end in a space (#838).
        root = Path(packages.git(Path.cwd(), 'rev-parse', '--show-toplevel').decode().rstrip('\n'))
        writes, report = plan(root, args.base, args.part)
        for path, text in writes.items():
            (root / path).write_text(text, encoding='utf-8')
        print('\n'.join(report) if report else f'No change: each changed plugin and skill is above {args.base}')
        print(f'Next: uv run --no-project --python \'>=3.11\' python scripts/validate_packages.py --base {args.base}')
        return 0
    except (packages.InvalidPackage, OSError) as error:
        print(f'FAIL: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
