"""The CONTRIBUTING row for .scratch/ names the checkout where planning_folder.py makes the planning folder.

matt-automode uses the planning folder location that the repository documents. When the row and the script name
different checkouts, each worker in a linked worktree stops to settle the conflict, and a sandboxed worker cannot write
to the main checkout. The test runs the script in a linked worktree of a new repository, finds the checkout that holds
the folder, and requires the row to name that checkout and not the other one.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from package_support import ROOT

SCRIPT = ROOT / 'dev-skills' / 'scripts' / 'planning_folder.py'
SESSION = 'the checkout where the session started'
MAIN = 'main checkout'


def scratch_row(text):
    """Return the table row of "What belongs in Git" that names the planning folder."""
    rows = [line for line in text.splitlines() if line.startswith('|') and 'planning folder' in line]
    if len(rows) != 1:
        raise AssertionError(f'CONTRIBUTING.md has {len(rows)} table rows that name a planning folder, not 1')
    return rows[0]


def planning_checkout():
    """Return SESSION or MAIN: the checkout that holds the folder when planning_folder.py runs in a linked worktree."""
    with tempfile.TemporaryDirectory() as directory:
        top = Path(directory).resolve()
        main, linked = top / 'main', top / 'linked'
        env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}

        def git(*args, cwd=main):
            subprocess.run(['git', *args], cwd=cwd, env=env, check=True, capture_output=True)

        main.mkdir()
        git('init', '-q')
        git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-q', '--allow-empty',
            '-m', 'init')
        git('worktree', 'add', '-q', str(linked))
        result = subprocess.run([sys.executable, str(SCRIPT), 'demo', '--issue', '7'], cwd=linked, env=env,
                                capture_output=True, text=True)
        if result.returncode:
            raise AssertionError(f'planning_folder.py exited {result.returncode}: {result.stderr}')
        match = re.search(r'^Planning folder: (.+) \(', result.stdout, re.MULTILINE)
        if not match:
            raise AssertionError(f'planning_folder.py printed no Planning folder line: {result.stdout}')
        folder = Path(match.group(1)).resolve()
        if folder.is_relative_to(linked):
            return SESSION
        if folder.is_relative_to(main):
            return MAIN
        raise AssertionError(f'planning_folder.py made {folder}, in neither checkout')


class PlanningFolderLocationTests(unittest.TestCase):
    def test_contributing_names_the_checkout_of_planning_folder_script(self):
        row = scratch_row((ROOT / 'CONTRIBUTING.md').read_text(encoding='utf-8'))
        expected = planning_checkout()
        other = MAIN if expected == SESSION else SESSION
        self.assertIn('`.scratch/<issue>-<slug>/`', row)
        self.assertIn(expected, row, f'planning_folder.py makes the folder in {expected}; the row must name it')
        self.assertNotIn(other, row, f'planning_folder.py makes the folder in {expected}, not in {other}')


if __name__ == '__main__':
    unittest.main()
