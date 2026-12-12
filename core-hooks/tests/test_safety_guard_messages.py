"""Safety guard tests of the block message for a command whose program or
code the guard cannot read."""

import unittest

from safety_guard_support import SafetyGuardTestCase


class HiddenCommandMessageTests(SafetyGuardTestCase):
    def test_later_program_explains_why_the_guard_reads_markdown_as_code(self):
        write = "cat > notes.md <<'EOF'\nUse `$HOME` here.\nEOF\n"
        result = self.run_command(write + "git status", tool_name="Bash")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Reason: hidden program", result.stderr)
        self.assertIn("`git`", result.stderr)
        self.assertIn("reads the quoted heredoc body as code", result.stderr)
        self.assertIn("separate call", result.stderr)
        self.assert_allowed(write + "ls -l", tool_name="Bash")

    def test_heredoc_advice_requires_one_later_program_as_the_cause(self):
        write = "cat > notes.md <<'EOF'\nUse `$HOME` here.\nEOF\n"
        for command in (
            write + "git status\ngh pr list",
            write + 'bash -c "$SCRIPT"',
            write + "git status\necho $(pwd)",
            "cat <<'EOF'\ntext\nEOF\nbash <<'SH'\n$CMD\nSH",
        ):
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Reason: hidden program", result.stderr)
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
