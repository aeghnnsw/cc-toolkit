"""Commands that the check cannot read or fails to read, which the hook denies,
and the quoted data heredoc bodies that the hook skips before it reads a
command."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from host_config_support import antigravity_reason
from zsh_traps_support import SCRIPT, ZSH, run_hook, run_zsh, zsh_traps

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import command_wrappers, hook_errors, shell_lexer
finally:
    sys.path.pop(0)


class UnreadableCommandTests(unittest.TestCase):
    def test_denies_substitutions_nested_deeper_than_the_check_reads(self):
        depth = command_wrappers.MAX_NESTED_SHELL_DEPTH + 2
        deep = "echo " + "$(" * depth + "printf ==z" + ")" * depth
        traps = zsh_traps.zsh_traps(deep)
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        self.assertIn("levels deep", traps[0].message)
        self.assertIsNone(zsh_traps.corrected_command(deep))
        # Without an `=` in the unread text, no word can start with `=`.
        self.assertEqual(zsh_traps.zsh_traps(deep.replace("==z", "z")), [])
        # The same substitutions in a heredoc body give the same denial.
        traps = zsh_traps.zsh_traps(f"cat <<EOF\n{deep}\nEOF")
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        self.assertIn("levels deep", traps[0].message)
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                self.assertIn(" not found", run_zsh(deep, temp_dir).stderr)

    def test_hook_denies_a_command_that_it_fails_to_read(self):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo hi"}})
        for host in ("claude", "codex", "antigravity"):
            with self.subTest(host=host):
                stdout, stderr = io.StringIO(), io.StringIO()
                with mock.patch.object(zsh_traps, "_analyze", side_effect=RecursionError), \
                        mock.patch.object(sys, "stdin", io.StringIO(payload)), \
                        mock.patch.object(sys, "argv", ["zsh_traps.py", "--host", host]), \
                        mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}), \
                        contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr), \
                        self.assertRaises(SystemExit) as exit_status:
                    zsh_traps.main()
                steps = hook_errors.TURN_OFF_PLUGIN_STEPS.get(
                    host, hook_errors.TURN_OFF_PLUGIN_STEPS[None]
                )
                self.assertEqual(exit_status.exception.code, 0)
                self.assertEqual(stderr.getvalue(), "")
                response = json.loads(stdout.getvalue())
                if host == "antigravity":
                    self.assertEqual(response["decision"], "deny")
                    message = response["reason"]
                    self.assertTrue(message.startswith("BLOCKED: "), message)
                else:
                    output = response["hookSpecificOutput"]
                    self.assertEqual(output["permissionDecision"], "deny")
                    message = output["permissionDecisionReason"]
                self.assertIn("failed to read the command (RecursionError", message)
                self.assertIn(steps, message)

    def test_hook_denies_an_unreadable_command_with_the_guard_reason(self):
        # The safety guard blocks such a command too, so the hook did not fail.
        lines = " a#b \\\n"
        commands = (
            "echo \\\n" + lines * 65 + " end",
            "echo " + "x" * 2000 + " \\\n" + lines * 64 + " end\necho hi",
        )
        for command in commands:
            for host in ("claude", "codex", "antigravity"):
                with self.subTest(host=host, lines=command.count("\n")):
                    result = run_hook(command, host=host)
                    if host == "antigravity":
                        message = antigravity_reason(self, result)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        output = json.loads(result.stdout)["hookSpecificOutput"]
                        self.assertEqual(output["permissionDecision"], "deny")
                        message = output["permissionDecisionReason"]
                    self.assertIn(shell_lexer.UNREADABLE_REASON, message)
                    self.assertNotIn("hook failed", result.stdout + result.stderr)
                    self.assertNotIn("To turn off", result.stdout + result.stderr)
        for host in ("claude", "codex", "antigravity"):
            allowed = run_hook("echo \\\n" + lines * 64 + " end", host=host)
            self.assertEqual((allowed.returncode, allowed.stdout), (0, ""), allowed.stderr)

    def test_hook_reads_the_command_without_the_quoted_data_heredoc_bodies(self):
        # The guard removes each such body before its cap check, so the hook
        # must not deny on the body lines, and still reads the rest (#924).
        lines = " a#b \\\n" * 65
        allowed = (
            "cat <<'EOF'\n" + lines + "EOF\necho hi",
            "git commit -F - <<'EOF'\n" + lines + "EOF",
            "cat > fetch.sh <<'EOF'\n" + "# Fetch one part of the archive.\n" * 400 + "".join(
                f"curl -O https://example.test/a.tar.gz#part-{n} \\\n" for n in range(30)
            ) + "EOF",
            "cat <<'EOF'\n" + "x" * 3000 + "\n" + " a#b \\\n" * 64 + "EOF\necho hi",
            "gh issue create --title t --body-file - <<'EOF'\n" + lines + "EOF",
            "cat > f <<'EOF'\nx\nEOF\ncat >> f <<'EOF'\n" + lines + "EOF",
        )
        denied = (
            ("cat <<'EOF'\n" + lines + "EOF\necho =ls", "`=ls` starts with `=`"),
            ("bash <<'EOF'\n" + lines + "EOF", shell_lexer.UNREADABLE_REASON),
            ("cat <<EOF\n" + lines + "EOF\necho hi", shell_lexer.UNREADABLE_REASON),
        )
        for host in ("claude", "codex", "antigravity"):
            for command in allowed:
                with self.subTest(host=host, command=command[:40]):
                    result = run_hook(command, host=host)
                    self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
            for command, text in denied:
                with self.subTest(host=host, command=command[:40]):
                    result = run_hook(command, host=host)
                    if host == "antigravity":
                        message = antigravity_reason(self, result)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        output = json.loads(result.stdout)["hookSpecificOutput"]
                        self.assertEqual(output["permissionDecision"], "deny")
                        message = output["permissionDecisionReason"]
                    self.assertIn(text, message)


if __name__ == "__main__":
    unittest.main()
