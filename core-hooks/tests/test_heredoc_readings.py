"""Safety guard tests of the texts that the checks read for a command whose
heredoc lines the guard cannot all read (`heredoc_readings`), and of their
limit."""

import sys
import unittest

from safety_guard_support import (
    ISSUE_890_ALLOWED,
    ISSUE_890_BLOCKED,
    ISSUE_916_ALLOWED,
    ISSUE_916_BLOCKED,
    ISSUE_916_FIRST,
    SCRIPT,
    SafetyGuardTestCase,
)

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import shell_lexer
finally:
    sys.path.pop(0)


class HeredocReadingsTests(SafetyGuardTestCase):
    # --- #890: the lines after a heredoc operator line that the guard cannot read ---

    def test_reads_each_later_line_after_an_unreadable_heredoc_line_as_code(self):
        for command, reason in ISSUE_890_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)
        for command in ISSUE_890_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_reads_the_code_after_a_body_that_the_split_cannot_read(self):
        for command, reason in ISSUE_916_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr)
        for command in ISSUE_916_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_quoted_data_does_not_use_the_restart_limit(self):
        part = ISSUE_916_FIRST + "\necho ok\n"
        self.assert_allowed(part * (shell_lexer.MAX_UNREAD_LINES + 1), tool_name="Bash")
        part = part.replace("'EOF'", "EOF")
        self.assert_allowed(part * shell_lexer.MAX_UNREAD_LINES, tool_name="Bash")
        self.assert_blocked(
            part * (shell_lexer.MAX_UNREAD_LINES + 1), shell_lexer.UNREADABLE_REASON, tool_name="Bash"
        )

    def test_blocks_more_lines_after_an_unreadable_heredoc_line_than_it_reads(self):
        self.assertEqual(shell_lexer.MAX_UNREAD_LINES, 16)
        command = "cat <<A ${x:-<<}\n" + "hi\n" * 15 + "A"
        self.assert_allowed(command, tool_name="Bash")
        self.assert_blocked(
            command + "\necho done", shell_lexer.UNREADABLE_REASON, tool_name="Bash"
        )


if __name__ == "__main__":
    unittest.main()
