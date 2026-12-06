"""Safety guard tests of the code that a command runs from its words
(`shell_commands`): the trap string."""

import unittest

from safety_guard_support import ISSUE_913_BLOCKED, SafetyGuardTestCase


ISSUE_913_ALLOWED = (
    "trap 'echo done' EXIT",
    "trap - EXIT",
    "trap '' INT",
    "trap -p",
    'cleanup() { rm -rf "$tmp"; }; trap cleanup EXIT',
)


class TrapStringTests(SafetyGuardTestCase):
    # --- #913: the trap string is code ---

    def test_reads_the_trap_string_as_code(self):
        for command, reason in ISSUE_913_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)
        for command in ISSUE_913_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
