"""Safety guard tests of the block message for a command that the guard
cannot split into words."""

import unittest

from safety_guard_support import SafetyGuardTestCase


class UnreadableCommandMessageTests(SafetyGuardTestCase):
    def test_only_the_later_command_can_cause_a_block(self):
        write = "cat > notes.md <<'EOF'\nUse `$HOME` here.\nEOF\n"
        for later in ("git status", "git status\ngh pr list", "git status\necho $(pwd)"):
            self.assert_allowed(write + later, tool_name="Bash")
        for later, reason in (
            ("bash -c 'echo \"'", "unreadable command"),
            ("bash <<'SH'\necho \"\nSH", "unreadable command"),
        ):
            with self.subTest(later=later):
                result = self.run_command(write + later, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Reason: " + reason, result.stderr)
                self.assertNotIn("separate call", result.stderr)

    def test_unreadable_command_message_says_how_to_write_the_command(self):
        result = self.run_command("echo 'a", tool_name="Bash")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(
            result.stderr.startswith("BLOCKED: The core-hooks safety guard cannot read"),
            result.stderr,
        )
        self.assertIn("Close each quote", result.stderr)
        self.assertIn("write the code to a file", result.stderr)


if __name__ == "__main__":
    unittest.main()
