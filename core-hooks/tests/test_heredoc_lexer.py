"""Safety guard tests of the heredoc lexer (`heredoc_lexer`): where a
heredoc body ends, and the operators, here strings, and comments that open
no body."""

import unittest

from safety_guard_support import ISSUE_479_CASES, SafetyGuardTestCase


class HeredocLexerTests(SafetyGuardTestCase):
    # --- #236 regressions: a heredoc body that no shell reads is data ---

    def test_allows_heredoc_body_with_apostrophe(self):
        self.assert_allowed(
            "cat > notes.md <<'EOF'\n"
            "Back up a target's file first.\n"
            "EOF"
        )

    def test_allows_heredoc_body_describing_removals(self):
        # An apostrophe used to break tokenization, and the prose fallback then
        # matched `rm` in the body text, so the command was blocked as an
        # unparseable removal.
        self.assert_allowed(
            "gh issue create --body-file - <<'EOF'\n"
            "Safe explicit removals like 'rm -rf specific_folder' are allowed.\n"
            "A heredoc body that mentions a target's rm command is not one.\n"
            "EOF"
        )

    def test_allows_unquoted_and_indented_heredoc_bodies(self):
        commands = (
            "cat > notes.md <<EOF\nIt's data, not a command.\nEOF",
            "cat > notes.md <<-\tEOF\n\tIt's indented data.\n\tEOF",
            'cat > notes.md <<"EOF"\nIt\'s quoted data.\nEOF',
            "cat > notes.md << EOF\nIt's spaced data.\nEOF",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_command_substitution_inside_heredoc_body(self):
        # An unquoted heredoc expands its body, so a substitution there still
        # runs. Stripping the body must not hide it.
        self.assert_blocked(
            "cat > notes.md <<EOF\nremoved $(rm -rf /) today\nEOF",
            "root directory",
        )

    def test_blocks_removal_after_heredoc_terminator(self):
        self.assert_blocked(
            "cat > notes.md <<'EOF'\n"
            "A target's file.\n"
            "EOF\n"
            "rm -rf /var/log/example",
            "protected system path /var",
        )

    def test_blocks_removal_after_text_that_only_looks_like_a_heredoc(self):
        # A delimiter detected where the shell reads none would drop every
        # following line from inspection.
        commands = (
            # Arithmetic left shift, not a heredoc named `3`.
            "echo $((1 << 3))\nrm -rf /var/log/example",
            "echo $((1 << 3 + 2))\nrm -rf /var/log/example",
            # A comment, not a heredoc named `EOF`.
            "# use <<EOF to start a heredoc\nrm -rf /var/log/example",
            "echo ready  # <<EOF\nrm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_removal_after_heredoc_body_ending_in_backslash(self):
        # A quoted delimiter keeps a trailing backslash literal, so the next
        # line still terminates the body.
        self.assert_blocked(
            "cat > notes.md <<'EOF'\n"
            "a target's data\\\n"
            "EOF\n"
            "rm -rf /var/log/example",
            "protected system path /var",
        )

    def test_blocks_removal_after_here_string_and_quoted_operator(self):
        # A here string keeps its data on the same line, and a `<<` inside
        # quotes is text. Neither opens a body that could swallow the removal.
        commands = (
            'grep -q ready <<< "status"\nrm -rf /var/log/example',
            'echo "use << to start a heredoc"\nrm -rf /var/log/example',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    # --- #479: heredoc and comment forms that hid a blocked command ---

    def test_blocks_issue_479_forms(self):
        for case, command, reason in ISSUE_479_CASES:
            with self.subTest(case=case, command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)

    def test_allows_heredoc_and_comment_forms_without_a_blocked_command(self):
        commands = (
            "git commit -m \"$(cat <<'EOF'\nDon't break it\nEOF\n)\"",
            "git add -A && git commit -m \"$(cat <<'EOF'\nIt's fixed\nEOF\n)\""
            " && git push",
            "gh pr create --title 'T (#1)' --body \"$(cat <<'EOF'\n## Summary\n"
            "It's (mostly) done.\nEOF\n)\"",
            # Balanced parentheses do not end the substitution in bash 3.2.
            "git commit -m \"$(cat <<'EOF'\nFix (#1)\nDon't rm it\nEOF\n)\"",
            # A command after an allowed form cannot change how its program
            # reads the body.
            "git commit -F - <<'EOF' && git log -1 > out.txt\nUse `env` here.\nEOF",
            # A duplication such as `2>&1` writes no file.
            "git add a.py 2>&1 && git commit -F - <<'EOF'\nUse `env` here.\nEOF",
            "python3 - <<'PY'\nimport os\nprint(\"it's\")\nPY",
            # No command runs the script that `cat` writes.
            "cat > script.sh <<'EOF'\n#!/bin/bash\nenv\nEOF\nchmod +x script.sh",
            "cat > notes.md <<EOF\nIt's $(date) now\nEOF",
            "echo \"$(date)#x\"",
            "x=$(git rev-parse HEAD) # it's the head\necho $x",
            "x=$(git log -1 # it's\n)\necho done",
            # A `#` after a subshell starts a comment.
            "(true)#$(env)",
            "bash -c env | cut -d= -f1",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
