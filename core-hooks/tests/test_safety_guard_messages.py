"""Safety guard tests of the block message for a command whose program or
code the guard cannot read."""

import unittest

from safety_guard_support import SafetyGuardTestCase


class HiddenCommandMessageTests(SafetyGuardTestCase):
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
