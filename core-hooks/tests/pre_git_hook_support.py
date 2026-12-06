"""Shared code of the tests of the git policy hook, `scripts/pre_git_hook.py`.

It holds the hook runners, the Codex and Antigravity payloads, the shared
constants, and the base test case. The name has no `test_` prefix, so no runner collects it.
"""
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "pre_git_hook.py"
# A full head SHA for `gh pr merge --match-head-commit`.
SHA = "0123456789abcdef0123456789abcdef01234567"


def load_hook_module():
    spec = importlib.util.spec_from_file_location("pre_git_hook", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def run_hook_process(payload):
    # The timeout turns a regex that backtracks without end into a test error.
    return subprocess.run(
        [sys.executable, str(SCRIPT)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def run_hook_raw(payload):
    result = run_hook_process(payload)
    assert result.returncode == 0, f"Hook failed (exit {result.returncode}): {result.stderr}"
    return result


def run_hook(payload):
    # Commands the hook ignores produce no stdout; use run_hook_raw for those.
    return json.loads(run_hook_raw(payload).stdout)


def run_blocked_hook(payload):
    result = run_hook_process(payload)
    assert result.returncode == 2, (
        f"Hook allowed or failed open (exit {result.returncode}): {result.stderr}"
    )
    assert result.stderr.strip(), "Blocked hook must explain the denial on stderr"
    return result


def codex_payload(cmd):
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "exec_command",
        "tool_input": {"cmd": cmd},
    }


def antigravity_payload(cmd):
    return {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}}


class PreGitHookTestCase(unittest.TestCase):
    """The shared helpers of the git policy hook tests. It has no test."""

    def assertReminds(self, response, title):
        """Check that the hook allows the command and shows the reminder to the
        user (`systemMessage`) and to the agent (`additionalContext`)."""
        output = response["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "PreToolUse")
        self.assertNotIn("permissionDecision", output)
        self.assertIn(title, output["additionalContext"])
        self.assertEqual(response["systemMessage"], output["additionalContext"])

    def run_script(self, data, *arguments):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *arguments],
            input=data,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
