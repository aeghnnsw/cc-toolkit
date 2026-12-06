"""Tests of the bulk `git add` rule of the git policy hook.

Only a real `git add` invocation that stages every file blocks. The same
text in a heredoc body or in a quoted argument is data. A named file or a
pathspec is allowed.
"""
import unittest

from pre_git_hook_support import PreGitHookTestCase, run_blocked_hook, run_hook_raw


class BulkAddTests(PreGitHookTestCase):
    def test_allows_bulk_add_text_in_heredoc_body(self):
        # A heredoc body is data, even when a line looks like a command.
        for command in [
            "python3 - <<'EOF'\nprint('git add -A')\nEOF",
            "cat > notes.md <<'EOF'\ngit add .\nEOF",
            "cat <<EOF > notes.md\ngit add --all && git add ./\nEOF\ngit status",
            # The usual commit form: a heredoc in a quoted substitution.
            "git commit -m \"$(cat <<'EOF'\nfix: explain the policy\n\ngit add -A stages every file.\nEOF\n)\"",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_allows_bulk_add_text_in_quoted_argument(self):
        # A separator inside quotes does not start a command, and a quoted
        # line break does not either.
        for command in [
            'git commit -m "Block git add -A in the hook"',
            "git commit -m 'Explain why git add . is blocked'",
            'echo "stage files; git add --all"',
            'gh pr comment 1 --body "Do not run git add ./"',
            'git commit -m "Subject\ngit add -A\n"',
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_blocks_real_bulk_add_in_simple_and_compound_commands(self):
        for command in [
            "git add -A",
            "git add --all",
            "git add .",
            "git add ./",
            "git status && git add -A",
            "git status || git add .",
            "cd repo; git add --all",
            "echo x | git add ./",
            "git status & git add .",
            "git status\ngit add -A && git commit -m 'x'",
            "git add .>/dev/null",
            # A bulk add after a heredoc body is a real command.
            "cat <<'EOF' > notes.md\ngit add -A\nEOF\ngit add .",
            # An apostrophe in the body must not hide the command after it.
            "cat <<EOF > notes.md\ndon't stage\nEOF\ngit add -A",
            # Grouping and control keywords come before a command word.
            "(git add .)",
            "{ git add ./; }",
            "if true; then git add -A; fi",
            "for f in a; do git add .; done",
            "! git add --all",
            "time git add -A",
            # W3-25 g16 and g17: git global options, `--`, and other forms.
            "git -C trees/doc-x add .",
            "git add -- .",
            "git add :/",
            'git add "."',
            "git -C trees/doc-x add -A",
            "git add -Av",
            "GIT_DIR=.git git add .",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Bulk git add operations are prohibited", result.stderr)

    def test_allows_named_files_and_scoped_adds(self):
        for command in [
            "git add .gitignore",
            "git add ./src/file.py",
            "git add -- README.md",
            # W3-25 g15: `-A` with a pathspec stages no more than the pathspec.
            "git add -A docs/",
            "git add --all -- docs/",
            "git -C trees/doc-x add README.md",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})


if __name__ == "__main__":
    unittest.main()
