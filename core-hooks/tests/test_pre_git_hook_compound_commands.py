"""Tests of how the git policy hook splits a command line into commands.

The hook checks the branch name of each command separately. Separators,
quotes, line continuations, redirections, heredoc bodies, and shell comments
decide where a command and its words start and end.
"""
import sys
import unittest

from pre_git_hook_support import (
    SCRIPT,
    PreGitHookTestCase,
    run_blocked_hook,
    run_hook,
    run_hook_raw,
)

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import command_texts
finally:
    sys.path.pop(0)


class CompoundCommandTests(PreGitHookTestCase):
    def test_bare_branch_listing_in_compound_command_is_allowed(self):
        # `git branch` (no args) followed by another command must not be
        # misread as creating a branch named after the next command's token.
        result = run_hook_raw(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch\ngit status -sb"},
            }
        )
        self.assertEqual(result.stdout.strip(), "")

    def test_invalid_branch_on_same_line_still_blocked(self):
        # The cross-line fix must not weaken real same-line detection.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch badname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_worktree_add_in_compound_uses_path_not_next_token(self):
        # Before the fix, the separator before the branch group matched the
        # newline and captured "git" from the next command. Now the worktree's
        # own path basename is used, so a valid prefix is allowed. The basename
        # is valid, so the hook emits the advisory (non-empty JSON) — run_hook
        # is safe here.
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git worktree add ../trees/feat-99-x\ngit status"},
            }
        )
        self.assertNotIn("hookSpecificOutput", response)

    def test_split_commands_is_quote_aware(self):
        split = command_texts.split_commands
        # Segments are returned stripped of surrounding whitespace.
        self.assertEqual(split("git branch -l; git branch x"), ["git branch -l", "git branch x"])
        self.assertEqual(split("a && b | c"), ["a", "b", "c"])
        # A separator inside double or single quotes must not create a segment.
        self.assertEqual(split('git commit -m "a; b"'), ['git commit -m "a; b"'])
        self.assertEqual(split("git commit -m 'a; b'"), ["git commit -m 'a; b'"])
        # A backslash-escaped quote must not desync quote state.
        self.assertEqual(split('git commit -m "a\\"b"; ls'), ['git commit -m "a\\"b"', 'ls'])
        # `&` inside a redirection token is not a command boundary.
        self.assertEqual(split("git status 2>&1"), ["git status 2>&1"])
        self.assertEqual(split("git checkout -b feat-1-x &>log"), ["git checkout -b feat-1-x &>log"])

    def test_listing_then_invalid_creation_in_compound_is_blocked(self):
        # The read-only listing must not mask the later invalid creation.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch -l; git branch badname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_valid_then_invalid_creation_in_compound_is_blocked(self):
        # An earlier valid creation must not mask a later invalid one.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git checkout -b feat-1-a && git checkout -b badname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_two_valid_creations_in_compound_are_allowed(self):
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git checkout -b feat-1-a && git checkout -b feat-2-b"},
            }
        )
        self.assertNotIn("hookSpecificOutput", response)

    def test_escaped_quote_does_not_mask_invalid_branch(self):
        # An escaped quote in a commit message must not desync the splitter and
        # swallow a later invalid creation into a read-only segment (#107).
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'git commit -m "a\\"b" ; git branch -l ; git branch badname'},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_line_continuation_does_not_mask_invalid_branch(self):
        # A backslash-newline continuation must not join two commands into one
        # segment, which would let a later valid creation mask the invalid one.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch bad \\\ngit checkout -b feat-1-x"},
            }
        )
        self.assertIn("bad", result.stderr)

    def test_first_invalid_branch_is_reported(self):
        # When several invalid branches appear, the first is surfaced; the
        # command is denied regardless of how many follow.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch bad1 && git branch bad2"},
            }
        )
        self.assertIn("bad1", result.stderr)

    def test_logical_or_separates_commands(self):
        # `||` splits on each `|`, so an invalid creation after it is caught.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch -l || git branch badname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_redirection_ampersand_does_not_mask_branch_creation(self):
        # `&` in a redirection (2>&1, &>file) is not a command boundary, so an
        # invalid creation with redirected output is still caught.
        for command in [
            "git checkout -b badname 2>&1",
            "git checkout -b badname &>log",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("badname", result.stderr)

    def test_allows_branch_creation_text_in_heredoc_body(self):
        # A heredoc body is data, even when a line looks like a command.
        for command in [
            "cat > notes.md <<EOF\ngit checkout -b badname\nEOF",
            "cat > notes.md <<'EOF'\ngit switch -c badname\nEOF",
            "python3 - <<'EOF'\nrun('git worktree add trees/badname')\nEOF",
            "cat <<EOF > notes.md\ngit branch badname && git branch -m a badname\nEOF\ngit status",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_allows_branch_creation_text_in_quoted_argument(self):
        # A quoted argument stays in the segment of the command that owns it.
        for command in [
            "python3 -c \"print('git checkout -b badname')\"",
            'echo "x; git checkout -b badname"',
            "gh issue create --body 'run git switch -c badname'",
            'git commit -m "Explain why git branch badname fails"',
            'git commit -m "Subject\ngit worktree add trees/badname\n"',
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_blocks_branch_creation_at_command_start(self):
        for command in [
            # A creation after a heredoc body is a real command.
            "cat <<'EOF' > notes.md\nhi\nEOF\ngit checkout -b badname",
            "cat <<EOF > notes.md\ndon't stop\nEOF\ngit switch -c badname",
            # A pipe or a background `&` also starts a command.
            "git status | git branch badname",
            "sleep 1 & git checkout -b badname",
            # Grouping and control keywords come before a command word.
            "(git checkout -b badname)",
            "{ git branch badname; }",
            "if true; then git switch -c badname; fi",
            "for f in a; do git worktree add trees/badname; done",
            "! git branch -m old badname",
            "time git checkout -b badname",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_reads_no_words_after_a_shell_comment(self):
        # A word that starts with `#` starts a comment, so later words are not
        # arguments of the git command.
        result = run_hook_raw(
            {"tool_name": "Bash", "tool_input": {"command": "git checkout main # -b badname"}}
        )
        self.assertEqual(result.stdout.strip(), "")
        for command in [
            "git worktree add trees/badname # from main",
            "git branch badname # for the fix",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)


if __name__ == "__main__":
    unittest.main()
