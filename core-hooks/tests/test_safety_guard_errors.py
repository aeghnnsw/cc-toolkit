"""Safety guard tests of errors on each host: a script error, a failed log
write, and a helper module that does not import."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


# Each host, its hook configuration file, a log fault, and the error that
# the fault raises when the hook writes its log.
LOG_FAULT_CASES = tuple(
    (host, hooks_path, log_fault, error)
    for host, hooks_path, _ in SCRIPT_ERROR_HOSTS
    for log_fault, error in (
        ("logs is a file", "FileExistsError"),
        ("logs is read-only", "PermissionError"),
    )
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
    """An error that the safety script catches blocks the tool call on every
    host, because the guard cannot decide (#487). A failed log write after
    the guard allows a call lets the call run with a warning (#535)."""

    def run_configured_command(self, host, hooks_path, data, log_fault=None):
        """Run the safety command of `hooks_path` through `/bin/sh` as `host`
        does, with `data` on stdin and `<temp>/project` as the project.
        `PROJECT` in `data` becomes the project path. `log_fault` is None or
        a log fault of `LOG_FAULT_CASES`. Return the result and the path of
        the log file that the hook writes."""
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir).resolve()
            project = temp / "project"
            project.mkdir()
            logs = project / "logs"
            data = data.replace("PROJECT", str(project))
            if log_fault == "logs is a file":
                logs.write_text("")
            elif log_fault == "logs is read-only":
                if os.geteuid() == 0:
                    self.skipTest("root can write to a read-only folder")
                logs.mkdir(mode=0o555)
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
            return result, logs / "pre_tool_use.jsonl"

    def test_script_error_blocks_and_says_how_to_turn_off_the_plugin(self):
        for host, hooks_path, turn_off in SCRIPT_ERROR_HOSTS:
            with self.subTest(host=host):
                result, _ = self.run_configured_command(host, hooks_path, "not json")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr.startswith("BLOCKED: "), result.stderr)
                self.assertIn("JSONDecodeError", result.stderr)
                self.assertIn(turn_off, result.stderr)

    def test_failed_log_write_allows_the_call_with_one_warning_line(self):
        for host, hooks_path, log_fault, error in LOG_FAULT_CASES:
            with self.subTest(host=host, log_fault=log_fault):
                result, log_file = self.run_configured_command(
                    host, hooks_path, bash_payload("echo hello"), log_fault
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr.startswith("WARNING: "), result.stderr)
                self.assertEqual(result.stderr.count("\n"), 1, result.stderr)
                self.assertIn(error, result.stderr)
                self.assertIn(str(log_file), result.stderr)

    def test_failed_log_write_keeps_a_block(self):
        for host, hooks_path, log_fault, _ in LOG_FAULT_CASES:
            with self.subTest(host=host, log_fault=log_fault):
                result, _ = self.run_configured_command(
                    host, hooks_path, bash_payload("rm -rf /"), log_fault
                )
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertTrue(
                    result.stderr.startswith("BLOCKED: Potentially dangerous rm"),
                    result.stderr,
                )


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
