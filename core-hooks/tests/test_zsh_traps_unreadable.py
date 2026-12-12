"""Test the zsh hook on unreadable commands, read errors and quoted data heredocs."""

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
    from core_hooks_lib import command_wrappers, shell_lexer
finally:
    sys.path.pop(0)


class UnreadableCommandTests(unittest.TestCase):
    def test_ignores_substitutions_beyond_the_depth_limit(self):
        limit = command_wrappers.MAX_NESTED_SHELL_DEPTH
        at_limit = "$(" * limit + "printf ==z" + ")" * limit
        traps = zsh_traps.zsh_traps("echo " + at_limit)
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        self.assertIn("`==z`", traps[0].message)
        deep = "echo $(" + at_limit + ")"
        self.assertEqual(zsh_traps.zsh_traps(deep), [])
        self.assertIsNone(zsh_traps.corrected_command(deep))
        self.assertEqual(zsh_traps.zsh_traps(deep.replace("==z", "z")), [])
        self.assertEqual(zsh_traps.zsh_traps(f"cat <<EOF\n{deep}\nEOF"), [])
        traps = zsh_traps.zsh_traps(deep + "; echo =ls")
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        self.assertIn("`=ls`", traps[0].message)
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                self.assertIn(" not found", run_zsh(deep, temp_dir).stderr)

    def test_hook_warns_when_it_fails_to_read_a_command(self):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo ====="}})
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
                self.assertEqual(exit_status.exception.code, 0)
                if host == "antigravity":
                    self.assertEqual(stdout.getvalue(), "")
                    message = stderr.getvalue()
                    self.assertTrue(message.startswith("WARNING: "), message)
                else:
                    self.assertEqual(stderr.getvalue(), "")
                    response = json.loads(stdout.getvalue())
                    message = response["hookSpecificOutput"]["additionalContext"]
                    self.assertEqual(response, {"hookSpecificOutput": {
                        "hookEventName": "PreToolUse", "additionalContext": message,
                    }})
                self.assertIn("failed to read the command (RecursionError", message)
                self.assertNotIn("blocked", message)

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
