"""Check guard decisions on each host, including errors and failed imports."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host_config_support import block_reason
from safety_guard_support import CODEX_HOOKS, ROOT, SCRIPT


# Each host, its hook configuration file, and the text that tells how to turn
# off the plugin on that host.
SCRIPT_ERROR_HOSTS = (
    ("Claude Code", ROOT / "hooks" / "hooks.json",
     "claude plugin disable core-hooks@cc-toolkit"),
    ("Codex", CODEX_HOOKS, '[plugins."core-hooks@cc-toolkit"]'),
    ("Antigravity", ROOT / "hooks.json", "agy plugin disable core-hooks"),
)


def configured_safety_command(hooks_path):
    config = json.loads(hooks_path.read_text())
    events = config["core-hooks"] if "core-hooks" in config else config["hooks"]
    return next(
        hook["command"]
        for entry in events["PreToolUse"]
        for hook in entry["hooks"]
        if "safety_guard.py" in hook["command"]
    )


def bash_payload(command):
    """Return a Bash PreToolUse payload whose `cwd` is the project."""
    return json.dumps({
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": "PROJECT",
    })


class ScriptErrorTests(unittest.TestCase):
    """The guard blocks when it cannot decide, even if it cannot log the error."""

    def run_configured_command(self, host, hooks_path, data, logs_blocked=False):
        """Run the configured guard with PROJECT set to a temporary project."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir).resolve()
            project = temp / "project"
            project.mkdir()
            logs = project / "logs"
            data = data.replace("PROJECT", str(project))
            if logs_blocked:
                logs.write_text("")
            env = os.environ.copy()
            env.pop("CLAUDE_PROJECT_DIR", None)
            env.update({
                "CLAUDE_PLUGIN_ROOT": str(ROOT),
                "PLUGIN_ROOT": str(ROOT),
                "UV_CACHE_DIR": str(temp / "uv-cache"),
                # Stop Git from finding a repository that holds the temp directory.
                "GIT_CEILING_DIRECTORIES": str(temp),
            })
            if host == "Claude Code":
                env["CLAUDE_PROJECT_DIR"] = str(project)
            result = subprocess.run(
                ["/bin/sh", "-c", configured_safety_command(hooks_path)],
                input=data,
                text=True,
                capture_output=True,
                # Antigravity runs each hook command from the plugin root.
                cwd=ROOT if host == "Antigravity" else project,
                env=env,
                check=False,
                timeout=60,
            )
            return result, logs.exists()

    def test_script_error_blocks_and_says_how_to_turn_off_the_plugin(self):
        for host, hooks_path, turn_off in SCRIPT_ERROR_HOSTS:
            with self.subTest(host=host):
                result, _ = self.run_configured_command(host, hooks_path, "not json")
                reason = block_reason(self, result, host.lower(), codex_status=2)
                self.assertIn("JSONDecodeError", reason)
                self.assertIn(turn_off, reason)

    def test_allowed_call_is_silent_and_writes_no_log(self):
        for host, hooks_path, _ in SCRIPT_ERROR_HOSTS:
            for logs_blocked in (False, True):
                with self.subTest(host=host, logs_blocked=logs_blocked):
                    result, logs_exist = self.run_configured_command(
                        host, hooks_path, bash_payload("echo hello"), logs_blocked
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(result.stderr, "")
                    if not logs_blocked:
                        self.assertFalse(logs_exist)

    def test_unavailable_log_directory_does_not_change_a_block(self):
        for host, hooks_path, _ in SCRIPT_ERROR_HOSTS:
            with self.subTest(host=host):
                result, _ = self.run_configured_command(
                    host, hooks_path, bash_payload("rm -rf /"), logs_blocked=True
                )
                reason = block_reason(self, result, host.lower(), codex_status=2)
                self.assertTrue(reason.startswith("BLOCKED: Potentially dangerous rm"), reason)


class ImportErrorTests(unittest.TestCase):
    """A helper module that does not import blocks the tool call on each
    host: the guard cannot decide, so it fails closed."""

    def test_missing_package_module_blocks_on_each_host(self):
        # A module that exits as it loads stops the import too.
        for case, error in (("missing", "arithmetic"), ("exits", "SystemExit")):
            with self.subTest(case=case):
                self.assert_blocks_on_each_host(case, error)

    def assert_blocks_on_each_host(self, case, error):
        with tempfile.TemporaryDirectory() as temp_dir:
            scripts = Path(temp_dir) / "scripts"
            shutil.copytree(
                SCRIPT.parent, scripts, ignore=shutil.ignore_patterns("__pycache__")
            )
            module = scripts / "core_hooks_lib" / "arithmetic.py"
            if case == "missing":
                module.unlink()
            else:
                module.write_text("raise SystemExit(0)\n")
            for host in ("claude", "codex", "antigravity"):
                with self.subTest(host=host):
                    result = subprocess.run(
                        [sys.executable, str(scripts / "safety_guard.py"), "--host", host],
                        input=bash_payload("echo hello"),
                        text=True,
                        capture_output=True,
                        cwd=temp_dir,
                        env=dict(os.environ, CLAUDE_PROJECT_DIR=temp_dir),
                        check=False,
                        timeout=60,
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr.startswith("BLOCKED: "), result.stderr)
                    self.assertIn(error, result.stderr)


if __name__ == "__main__":
    unittest.main()
