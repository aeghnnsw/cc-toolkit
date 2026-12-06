"""Tests of how the git policy hook reads heredocs.

The hook reads the commands after a heredoc line that its split cannot read.
It blocks a command with more such texts than the safety guard reads. It
skips the body of a quoted data heredoc, as the safety guard does.
"""
import json
import sys
import unittest

from pre_git_hook_support import (
    SCRIPT,
    SHA,
    PreGitHookTestCase,
    codex_payload,
    run_blocked_hook,
    run_hook_process,
)

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import shell_lexer
finally:
    sys.path.pop(0)

# The heredoc split cannot read a line of each of these. Without the texts of
# `code_readings`, the quote that `it's` opens hides a later line, which bash
# and zsh run (#915). Neither heredoc scan reads UNREAD_LINE.
UNREAD_LINE = "cat <<A ${x:-<<}\n"
UNREAD_OPERATOR = UNREAD_LINE + "it's\nA\n"
UNREAD_FIRST = "git commit -m \"$(cat <<'EOF'\nfix: shift with $[1<<2]\nEOF\n)\"\n"
UNREAD_BODY = UNREAD_FIRST + "cat <<'X'\nit's\nX\n"


class HeredocTests(PreGitHookTestCase):
    def test_reads_a_merge_after_a_heredoc_line_that_the_split_cannot_read(self):
        for command in (
            UNREAD_OPERATOR + "gh pr merge 5 --squash # '",
            UNREAD_BODY + "gh pr merge 5 --squash # '",
            UNREAD_BODY + "gh pr merge 5 --squash # '\n" + UNREAD_LINE + "A\necho hi",
        ):
            for payload in (
                {"tool_name": "Bash", "tool_input": {"command": command}},
                codex_payload(command),
            ):
                with self.subTest(command=command, tool=payload["tool_name"]):
                    result = run_blocked_hook(payload)
                    self.assertIn("--match-head-commit", result.stderr)
        for command in (
            UNREAD_OPERATOR + f"gh pr merge 5 --squash --match-head-commit {SHA} # '",
            UNREAD_BODY + f"gh pr merge 5 --squash --match-head-commit {SHA} # '",
            "cat <<'EOF'\ngh pr merge 5 --squash\nEOF",  # a body only mentions it
        ):
            with self.subTest(command=command):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                result = run_hook_process(payload)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_reads_a_merge_after_a_heredoc_in_two_subshells(self):
        # zsh reads a `((` whose inner `(` does not close with `))` as two
        # subshells, and runs the heredoc in them and the merge (#934).
        body = "((cat <<'X'\nit's\nX\n) ); "
        for command in (
            body + "gh pr merge 5 --squash # '",
            # bash reads the escape of `$'\''`, and zsh reads quotes as text.
            "(($'\\'' ' )) ; : ' ; cat <<'X' ) ) # '\nit's\nX\ngh pr merge 5 --squash # '",
            "((echo $'\\')' ; cat <<'X' ) )\nit's\nX\ngh pr merge 5 --squash # '",
        ):
            with self.subTest(command=command):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                self.assertIn("--match-head-commit", run_blocked_hook(payload).stderr)
        command = body + f"gh pr merge 5 --squash --match-head-commit {SHA} # '"
        result = run_hook_process({"tool_name": "Bash", "tool_input": {"command": command}})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_blocks_more_texts_after_such_lines_than_the_guard_reads(self):
        limit = shell_lexer.MAX_UNREAD_LINES
        lines = UNREAD_LINE + "hi\n" * (limit - 1) + "A"
        restart = UNREAD_FIRST + "echo ok\n"
        for allowed, blocked in (
            (lines, lines + "\necho done"),
            (restart * limit, restart * (limit + 1)),
        ):
            with self.subTest(command=blocked):
                payload = {"tool_name": "Bash", "tool_input": {"command": allowed}}
                self.assertEqual(run_hook_process(payload).returncode, 0)
                payload["tool_input"]["command"] = blocked
                result = run_blocked_hook(payload)
                self.assertIn("cannot read this command", result.stderr)
                self.assertIn(shell_lexer.UNREADABLE_REASON, result.stderr)

    def test_reads_the_command_without_the_quoted_data_heredoc_bodies(self):
        # The guard removes each such body before its cap check, so the hook
        # must not block on the body lines, and still reads the rest (#924).
        reason = shell_lexer.UNREADABLE_REASON
        lines = " a#b \\\n" * 65
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>\n"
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
        blocked = (
            ("git commit -F - <<'EOF'\nSubject\n" + lines + trailer + "EOF",
             "AI tool attribution detected"),
            ("git add . && git commit -F - <<'EOF'\n" + lines + "EOF",
             "Bulk git add operations are prohibited"),
            ("bash <<'EOF'\n" + lines + "EOF", f"Reason: {reason}"),
            ("cat <<EOF\n" + lines + "EOF\necho hi", f"Reason: {reason}"),
        )
        for host, status in (("claude", 2), ("codex", 3), ("antigravity", 3)):
            for command, message in [(command, None) for command in allowed] + list(blocked):
                with self.subTest(host=host, command=command[:40]):
                    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
                    result = self.run_script(data, "--host", host)
                    if message is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                    else:
                        self.assertEqual(result.returncode, status, result.stderr)
                        self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
