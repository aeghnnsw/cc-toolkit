"""Tests of how the git policy hook blocks when it fails.

An error of the hook, input that is not JSON, or a missing helper module
blocks the tool call on every host. A command that the hook cannot read
blocks with the reason of the safety guard, not as a hook failure.
"""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from host_config_support import block_reason
from pre_git_hook_support import SCRIPT, PreGitHookTestCase, load_hook_module

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import shell_lexer
finally:
    sys.path.pop(0)


class ScriptErrorTests(PreGitHookTestCase):
    """A hook that cannot decide must deny the tool call on every host."""

    def test_input_that_is_not_json_blocks_on_each_host(self):
        for host in ("claude", "codex", "antigravity"):
            with self.subTest(host=host):
                arguments = () if host == "claude" else ("--host", host)
                result = self.run_script("not json", *arguments)
                reason = block_reason(self, result, host, codex_status=1)
                self.assertIn("JSONDecodeError", reason)
                self.assertIn("To turn off the core-hooks plugin", reason)

    def test_an_error_in_a_check_blocks(self):
        hook = load_hook_module()
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}})
        stderr = io.StringIO()
        with mock.patch.object(hook, "has_bulk_add", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "argv", ["pre_git_hook.py"]), \
                mock.patch.object(sys, "stdin", io.StringIO(payload)), \
                mock.patch.object(sys, "stderr", stderr), \
                self.assertRaises(SystemExit) as raised:
            hook.main()
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("RuntimeError: boom", stderr.getvalue())
        self.assertIn("git policy hook failed", stderr.getvalue())

    def test_an_unreadable_command_blocks_with_the_guard_reason(self):
        # The safety guard blocks such a command too, so the hook did not fail.
        reason = shell_lexer.UNREADABLE_REASON
        lines = " a#b \\\n"
        commands = (
            "echo \\\n" + lines * 65 + " end",
            "echo " + "x" * 2000 + " \\\n" + lines * 64 + " end\necho hi",
        )
        for command in commands:
            data = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
            for host in ("claude", "codex", "antigravity"):
                with self.subTest(host=host, lines=command.count("\n")):
                    result = self.run_script(data, "--host", host)
                    message = block_reason(self, result, host)
                    self.assertIn(f"Reason: {reason}", message)
                    self.assertNotIn("hook failed", message)
                    self.assertNotIn("To turn off", message)
        allowed = json.dumps({"tool_name": "Bash", "tool_input": {
            "command": "echo \\\n" + lines * 64 + " end"}})
        for host in ("claude", "codex", "antigravity"):
            result = self.run_script(allowed, "--host", host)
            self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_a_missing_helper_module_blocks(self):
        # The hook imports its helpers before `main` runs (#710).
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder, "pre_git_hook.py")
            script.write_text(SCRIPT.read_text())
            result = subprocess.run(
                [sys.executable, str(script)],
                input="{}",
                text=True,
                capture_output=True,
                check=False,
                timeout=30,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(result.stderr.startswith("BLOCKED: "), result.stderr)
        self.assertIn("ModuleNotFoundError", result.stderr)

    def test_a_helper_module_that_exits_as_it_loads_blocks_on_each_host(self):
        with tempfile.TemporaryDirectory() as folder:
            scripts = Path(folder, "scripts")
            shutil.copytree(
                SCRIPT.parent, scripts, ignore=shutil.ignore_patterns("__pycache__")
            )
            Path(scripts, "core_hooks_lib", "arithmetic.py").write_text(
                "raise SystemExit(0)\n"
            )
            for host in ("claude", "codex", "antigravity"):
                with self.subTest(host=host):
                    result = subprocess.run(
                        [sys.executable, str(scripts / "pre_git_hook.py"), "--host", host],
                        input="{}",
                        text=True,
                        capture_output=True,
                        check=False,
                        timeout=30,
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertTrue(result.stderr.startswith("BLOCKED: "), result.stderr)
                    self.assertIn("SystemExit", result.stderr)


if __name__ == "__main__":
    unittest.main()
