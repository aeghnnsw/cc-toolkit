"""Safety guard tests of the block message for a command whose program or
code the guard cannot read."""

import unittest

from safety_guard_support import SafetyGuardTestCase


class HiddenCommandMessageTests(SafetyGuardTestCase):
    def test_only_the_later_command_can_cause_a_block(self):
        write = "cat > notes.md <<'EOF'\nUse `$HOME` here.\nEOF\n"
        for later in ("git status", "git status\ngh pr list", "git status\necho $(pwd)"):
            self.assert_allowed(write + later, tool_name="Bash")
        for later, reason in (
            ('bash -c "$SCRIPT"', "hidden code"),
            ("bash <<'SH'\n$CMD\nSH", "hidden program"),
        ):
            with self.subTest(later=later):
                result = self.run_command(write + later, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Reason: " + reason, result.stderr)
                self.assertNotIn("separate call", result.stderr)

    def test_hidden_command_message_says_how_to_write_the_command(self):
        result = self.run_command('"$PY" -m pytest', tool_name="Bash")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(
            result.stderr.startswith("BLOCKED: The core-hooks safety guard cannot read"),
            result.stderr,
        )
        self.assertIn("run the commands of an `eval` or `sh -c` string directly", result.stderr)
        self.assertIn("To run a downloaded script, save it to a file", result.stderr)
        self.assertIn("give `{}` to a program as an argument", result.stderr)
        result = self.run_command("trap 'rm -rf \"$tmp\"' EXIT", tool_name="Bash")
        self.assertIn("a shell, `source`, `eval`, `trap`, `watch`", result.stderr)
        self.assertIn('as in `cleanup() { rm -rf "$tmp"; }; trap cleanup EXIT`', result.stderr)


if __name__ == "__main__":
    unittest.main()
