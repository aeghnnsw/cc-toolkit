#!/usr/bin/env python3
"""Print the CI jobs of a pull request or of a push, as one line of JSON for the job matrix of .github/workflows/ci.yml.

The package validator and the root tests run on every pull request. A plugin suite runs when the pull request changes
a path that the suite reads: its plugin folder, or a path in its entry of SUITES. A path in ROOT_ONLY starts no plugin
suite. Each other path starts every suite. The changed paths are the paths that differ between the merge base with
--base and the working tree, with both paths of a rename, and the untracked files. These jobs run on Linux. --all
selects every suite, for a push to master (#688), on Linux and, except for the suites in LINUX_ONLY, on macOS.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys


# (name, the paths that start the suite, command). None means every pull request. An entry that ends with a slash is a
# folder. The commands match the Verification table in CONTRIBUTING.md, except that the validator and the root tests
# run on Python 3.11, their declared minimum (#601). Dev Skills has the most tests. It is first, so that GitHub creates
# its job first. GitHub does not guarantee the order in which the jobs start.
SUITES = (
    # The Dev Skills tests also read the allowed models, the glossary, .gitignore, and the gtd-setup copies and
    # manifests of Productivity Skills. pytest runs the tests in pytest-xdist workers, one for each CPU, with its cache
    # off. pytest, pytest-cov, and pytest-xdist also let the lean-tests checks that run pytest run instead of skip.
    ('Dev Skills tests', ('dev-skills/', 'allowed-models.json', 'GLOSSARY.md', '.gitignore', 'productivity-skills/'),
     "uv run --no-project --python '>=3.11' --with pytest --with pytest-cov --with pytest-xdist python -m pytest"
     " -p no:cacheprovider -n auto dev-skills/tests"),
    ('Package validator', None,
     'uv run --no-project --python 3.11 python scripts/validate_packages.py --base origin/master'),
    ('Root tests', None, "uv run --no-project --python 3.11 python -m unittest discover -s tests -p 'test_*.py'"),
    ('CC Customize tests', ('cc-customize/',), "python3 -m unittest discover -s cc-customize/tests -p 'test_*.py'"),
    ('Core Hooks tests', ('core-hooks/',),
     "uv run --no-project --python '>=3.11' --with 'pytest>=9' --with pytest-xdist python -m pytest"
     " -p no:cacheprovider -n auto core-hooks/tests"),
    ('Creator Skills tests', ('creator-skills/',),
     "python3 -m unittest discover -s creator-skills/tests -p 'test_*.py'"),
    ('PyMOL Skills tests', ('pymol-skills/',), "python3 -m unittest discover -s pymol-skills/tests -p 'test_*.py'"),
    ('Productivity Skills tests', ('productivity-skills/',),
     "uv run --no-project --python '>=3.11' python -m unittest discover -s productivity-skills/tests -p 'test_*.py'"),
)
# Suites that CI runs on Linux only. The Dev Skills tests passed on Linux when they failed on a macOS runner, and the
# failures were faults of the tests. Contributors run the suite on a Mac before a pull request (#1234).
LINUX_ONLY = ('Dev Skills tests',)
# Root paths that only the package validator and the root tests read. Each other path outside the paths of SUITES
# starts every suite, so a new shared path fails closed.
ROOT_ONLY = ('README.md', 'CHANGELOG.md', 'docs/', 'CLAUDE.md', 'AGENTS.md', 'CONTRIBUTING.md',
             'package-validation.json')


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)
    if result.returncode:
        sys.exit(f'ci_suites.py: git {args[0]} failed: {result.stderr.strip()}')
    return result.stdout


def changed_paths(base_ref):
    """Return each path that differs between the merge base with base_ref and the working tree."""
    # git ends the path with a line break; the path itself can end in a space (#838).
    root = git(Path.cwd(), 'rev-parse', '--show-toplevel').rstrip('\n')
    base = git(root, 'merge-base', 'HEAD', base_ref).strip()
    paths = set(git(root, 'diff', '--name-only', '-z', '--no-renames', base, '--').split('\0'))
    paths.update(git(root, 'ls-files', '--others', '--exclude-standard', '-z').split('\0'))
    paths.discard('')
    return paths


def under(path, entry):
    """Return whether path is the file entry, or is in the folder entry, which ends with a slash."""
    return path.startswith(entry) if entry.endswith('/') else path == entry


def selected(paths):
    """Return (name, command) of each suite that paths select, in the order of SUITES."""
    known = ROOT_ONLY + tuple(entry for _, reads, _ in SUITES for entry in reads or ())
    if any(not any(under(path, entry) for entry in known) for path in paths):
        return [(name, run) for name, _, run in SUITES]
    return [(name, run) for name, reads, run in SUITES
            if reads is None or any(under(path, entry) for path in paths for entry in reads)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='origin/master', help='the target branch (default: origin/master)')
    parser.add_argument('--all', action='store_true', help='select every suite and read no changed path')
    args = parser.parse_args()
    suites = [(name, run) for name, _, run in SUITES] if args.all else selected(changed_paths(args.base))
    jobs = [{'name': name, 'os': 'ubuntu-latest', 'run': run} for name, run in suites]
    if args.all:
        jobs += [{'name': name, 'os': 'macos-latest', 'run': run} for name, run in suites if name not in LINUX_ONLY]
    print(json.dumps(jobs))


if __name__ == '__main__':
    main()
