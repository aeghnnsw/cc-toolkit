"""Tests of how the git policy hook reads heredocs.

The hook reads the commands after a heredoc line that its split cannot read.
It blocks unreadable text with a git or gh word. It skips quoted data
heredocs and checks a body that a shell reads as its script.
"""
import json
import sys
import unittest

from host_config_support import block_reason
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
    from core_hooks_lib import command_wrappers, shell_lexer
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
        self.assertSilent({"tool_name": "Bash", "tool_input": {"command": lines + "\necho done"}})
        restart = UNREAD_FIRST.replace("'EOF'", "EOF") + "echo ok\n"
        for allowed, blocked in (
            (lines, lines + "\ngit status"),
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
            "bash <<'EOF'\n" + lines + "EOF",
            "cat <<EOF\n" + lines + "EOF\necho hi",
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
            ("bash <<'EOF'\n" + lines + "git status\nEOF", f"Reason: {reason}"),
            ("cat <<EOF\n" + lines + "EOF\ngh auth status", f"Reason: {reason}"),
        )
        for host in ("claude", "codex", "antigravity"):
            for command, message in [(command, None) for command in allowed] + list(blocked):
                with self.subTest(host=host, command=command[:40]):
                    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
                    result = self.run_script(data, "--host", host)
                    if message is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        if host == "antigravity":
                            self.assertEqual(result.stdout, "")
                    else:
                        self.assertIn(message, block_reason(self, result, host))

    def test_reads_a_body_that_a_shell_reads_as_its_script(self):
        # A shell with no `-c` string and no script operand runs each line
        # of the heredoc body that reaches its standard input (#953).
        bulk_add = "Bulk git add operations are prohibited"
        for command, reason in (
            ("bash <<'EOF'\ngit add .\nEOF", bulk_add),
            ("bash <<EOF\ngit add .\nEOF", bulk_add),
            ("sh -s <<'EOF'\ngit add .\nEOF", bulk_add),
            ("cat <<'EOF' | sh\ngit add .\nEOF", bulk_add),
            ("bash <<-'EOF'\n\tgit add .\nEOF", bulk_add),
            ("bash <<'A'\nbash <<'B'\ngit add .\nB\nA", bulk_add),
            # The hook cannot place a heredoc of a group in one pipeline.
            ("{ cd repo; bash; } <<'EOF'\ngit add .\nEOF", bulk_add),
            ("while read -r d; do bash; done <<'EOF'\ngit add .\nEOF", bulk_add),
            ("bash <<'EOF'\ngit checkout -b badname\nEOF", "Branch name 'badname' is invalid"),
            ("bash <<'EOF'\ngh pr merge 5 --squash\nEOF", "--match-head-commit"),
            ("bash <<'EOF'\ngit grep -E '\\d+'\nEOF", "`git grep -E` reads `\\d`"),
        ):
            with self.subTest(command=command):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                self.assertIn(reason, run_blocked_hook(payload).stderr)

    def test_allows_a_harmless_script_body_and_leaves_a_data_body_unread(self):
        for command in (
            "bash <<'EOF'\ngit status\nEOF",
            "zsh <<'EOF'\ngit diff -U0 origin/master...HEAD | grep '^+'\nEOF",
            f"bash <<'EOF'\ngh pr merge 5 --squash --match-head-commit {SHA}\nEOF",
            # A body that is data stays unread (#262).
            "cat > notes.txt <<'EOF'\ngit add .\nEOF",
            "python3 - <<'EOF'\nprint(\"git add .\")\nEOF",
            "cat <<'EOF' | grep add\ngit add .\nEOF",
            # A body that another pipeline of the text reads stays data.
            "bash <<'X'\ngit status\nX\ncat > notes.txt <<'EOF'\ngit add .\nEOF",
            "bash < setup.sh && cat > notes.txt <<'EOF'\ngit add .\nEOF",
            "cat <<'A' | grep x; bash <<'B'\ngit add .\nA\ngit status\nB",
            "bash <<'X'\ngit status\nX\ngit commit -F - <<'MSG'\ngit add . was wrong\nMSG",
            # The hook reads no script file, also one that a heredoc writes.
            "cat > s.sh <<'EOF'\ngit add .\nEOF\nbash s.sh",
            "bash -c 'git status' <<'EOF'\ngit add .\nEOF",
        ):
            with self.subTest(command=command):
                payload = {"tool_name": "Bash", "tool_input": {"command": command}}
                result = run_hook_process(payload)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_blocks_a_script_body_nested_past_the_limit(self):
        # Each body is one level deeper, so the hook fails closed past the
        # nesting limit, as for a substitution.
        def nested(levels):
            return "\n".join(
                [f"bash <<'E{level}'" for level in range(levels)] + ["git status"]
                + [f"E{level}" for level in reversed(range(levels))]
            )
        limit = command_wrappers.MAX_NESTED_SHELL_DEPTH
        payload = {"tool_name": "Bash", "tool_input": {"command": nested(limit)}}
        self.assertEqual(run_hook_process(payload).returncode, 0)
        payload["tool_input"]["command"] = nested(limit + 1)
        self.assertIn("cannot read this command", run_blocked_hook(payload).stderr)


if __name__ == "__main__":
    unittest.main()
