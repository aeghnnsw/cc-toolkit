"""The package validator module, the Git file list, plugin agents, and the Markdown fence pattern, shared by root tests."""
import importlib.util
import os
from pathlib import Path
import re
import sys

try:
    import tomllib
except ModuleNotFoundError:
    # unittest discovery reports SystemExit as one import error for each test module and runs the rest,
    # so print the fix once and end the process.
    print('FAIL: the root tests need Python 3.11 or newer for tomllib. '
          f'Python {sys.version.split()[0]} is running. Run:\n'
          "uv run --no-project --python '>=3.11' python -m unittest discover -s tests -p 'test_*.py'",
          file=sys.stderr, flush=True)
    os._exit(1)


ROOT = Path(__file__).resolve().parents[1]
# A fenced code block opened by ``` or ~~~; group 2 holds the block content.
FENCE = re.compile(r'^[ \t]*(```|~~~)[^\n]*\n(.*?)^[ \t]*\1', re.MULTILINE | re.DOTALL)
SPEC = importlib.util.spec_from_file_location('validate_packages', ROOT / 'scripts' / 'validate_packages.py')
validator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validator)


def git_files(root):
    """Return the files that Git tracks or can add: tracked files and untracked files that are not ignored."""
    return set(validator.git(root, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
               .decode().split('\0'))


def agent_files(root):
    """Return the Markdown agents that Git includes, from the agents paths the validator finds for each plugin."""
    files = git_files(root)
    found = {}
    for package in validator.load_packages(root).values():
        for field, path in validator.discovery_paths(root, package):
            if field == 'agents':
                target = root / package.source / path
                candidates = [target] if target.is_file() else sorted(target.rglob('*.md'))
                found.update(dict.fromkeys(agent for agent in candidates
                                           if validator.included_location(root, agent, files)))
    return list(found)


def size_problems(sizes, entries, limit, unit, slack):
    """Return the problems of sizes {path: count} against entries {path: count}, in path order. An entry is a
    ceiling for a file above the limit; a file at least slack below its entry must lower the entry."""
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
        elif entry - count >= slack:
            found.append((path, f'{count} {unit}, {entry - count} below its entry {entry}; lower the entry to {count}'))
    return [f'{path}: {problem}' for path, problem in sorted(found)]


def frontmatter(text):
    """Return the text between the opening and closing `---` lines, or '' when the file has no header."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return ''
    end = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == '---'), 0)
    return '\n'.join(lines[1:end])
