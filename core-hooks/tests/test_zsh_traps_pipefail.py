"""Pipefail: a test or validator command whose output goes through a pipe to
`tail` or `head` while the `pipefail` option is off."""

import json
import tempfile
import unittest

from zsh_traps_support import ZSH, run_hook, run_zsh, zsh_traps


# A test or validator command piped into `tail` or `head` while `pipefail`
# is off, so the pipeline can exit 0 when the tests fail (#458 W4-10, #391).
# The value is the (test, pager) pair that the warning names.
PIPEFAIL_TRAPS = {
    "python3 -m unittest discover -s tests -p 'test_*.py' 2>&1 | tail -5": ("unittest", "tail"),
    "pytest -q | tail -20": ("pytest", "tail"),
    (
        "uv run --no-project --python '>=3.11' python scripts/validate_packages.py"
        " --base origin/master | head -40"
    ): ("scripts/validate_packages.py", "head"),
    "python3 scripts/validate_packages.py | tail": ("scripts/validate_packages.py", "tail"),
    "uv run --with pytest-cov pytest | tail": ("pytest", "tail"),
    "uvx pytest | tail": ("pytest", "tail"),
    "python -munittest | tail": ("unittest", "tail"),
    "cd x && FOO=1 time pytest | tee log | tail -3": ("pytest", "tail"),
    ".venv/bin/py.test |& head": (".venv/bin/py.test", "head"),
    "x=$(pytest | tail)": ("pytest", "tail"),
    "(pytest | tail) &": ("pytest", "tail"),
    "set +o pipefail; pytest | tail": ("pytest", "tail"),
    "set -o pipefail; unsetopt pipefail; pytest | tail": ("pytest", "tail"),
    "pytest | tail; set -o pipefail": ("pytest", "tail"),
}

PIPEFAIL_SAFE = [
    "set -o pipefail; pytest | tail",
    "set -euo pipefail; python3 -m unittest | tail",
    "setopt PIPE_FAIL && pytest | tail",
    "setopt pipefail\npytest | head",
    "pytest | grep FAILED",
    "pytest > log; tail log",
    "pytest; tail log",
    "tail log | python -m unittest",
    "grep -rn pytest . | head",
    "git grep -n unittest | head",
    "ls .venv/bin/pytest | head",
    "uv pip install pytest | tail -1",
    "python3 -m pip install pytest | tail -1",
    "echo 'pytest | tail'",
    "cat <<'EOF'\npytest | tail\nEOF",
    "echo hi # pytest | tail",
]


class PipefailTests(unittest.TestCase):
    def test_warns_when_a_pipe_hides_the_status_of_a_test_command(self):
        for command, (test, pager) in PIPEFAIL_TRAPS.items():
            for host in (None, "claude", "codex"):
                with self.subTest(command=command, host=host):
                    traps = zsh_traps.zsh_traps(command, host=host)
                    self.assertEqual([trap.blocks for trap in traps], [False], traps)
                    self.assertIn(f"output of `{test}` goes through a pipe to `{pager}`", traps[0].message)
                    self.assertIn("`set -o pipefail;`", traps[0].message)

    def test_gives_no_pipefail_finding_with_pipefail_or_without_a_test_pipe(self):
        for command in PIPEFAIL_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command, host="claude"), [])

    def test_skips_the_pipefail_check_for_antigravity(self):
        for command in PIPEFAIL_TRAPS:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command, host="antigravity"), [])

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_pipefail_cases_match_zsh(self):
        # The pipe hides a failure; the fix that the warning names shows it.
        with tempfile.TemporaryDirectory() as temp_dir:
            hidden = run_zsh("false | tail -1", temp_dir)
            shown = run_zsh("set -o pipefail; false | tail -1", temp_dir)
            self.assertEqual(hidden.returncode, 0, hidden.stderr)
            self.assertNotEqual(shown.returncode, 0, shown.stderr)

    def test_hook_gives_a_pipefail_warning_without_a_decision(self):
        for host in (None, "claude", "codex"):
            with self.subTest(host=host):
                result = run_hook("pytest -q | tail -20", host=host)
                self.assertEqual(result.returncode, 0, result.stderr)
                response = json.loads(result.stdout)
                output = response["hookSpecificOutput"]
                self.assertNotIn("permissionDecision", output)
                self.assertNotIn("updatedInput", output)
                self.assertIn("set -o pipefail;", output["additionalContext"])
                self.assertNotIn("systemMessage", response)


if __name__ == "__main__":
    unittest.main()
