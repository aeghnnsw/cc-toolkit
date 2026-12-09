"""Safety guard tests of the shell lexer (`shell_lexer`): the split of a
command into words and segments as bash and zsh do it, the zsh redirection
forms, and the cap and scan bounds of continued comment lines."""

import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from safety_guard_support import (
    ENV_REASON,
    ISSUE_867_ALLOWED,
    ISSUE_867_BLOCKED,
    ISSUE_907_ALLOWED,
    ISSUE_907_BLOCKED,
    ISSUE_926_ALLOWED,
    ISSUE_926_BLOCKED,
    ISSUE_948_ALLOWED,
    ISSUE_948_BLOCKED,
    SCRIPT,
    SafetyGuardTestCase,
)

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import (
        data_forms, env_policy, heredoc_lexer, hidden_policy, rm_policy, shell_commands,
        shell_lexer,
    )
finally:
    sys.path.pop(0)


class ShellSplitTests(SafetyGuardTestCase):
    # --- #867: split the text as bash and zsh do, or read it as code ---

    def test_blocks_a_command_that_the_shell_splits_in_another_way(self):
        for command, reason in ISSUE_867_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)

    def test_allows_single_operators_and_exact_heredoc_ends(self):
        for command in ISSUE_867_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    # --- #907: a zsh named file descriptor before a redirection operator ---

    def test_reads_a_named_file_descriptor_as_part_of_its_redirection(self):
        for command, reason in ISSUE_907_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)
        # In a UTF-8 locale, zsh also reads a non-ASCII letter as part of NAME.
        # The harness runs the shells in the C locale, so the list leaves it out.
        self.assert_prints_environment(("env {fé}>/dev/null",))
        for command in ISSUE_907_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    # --- #926: the zsh clobber operators `>!` and `>>!` ---

    def test_reads_a_zsh_bang_redirection_as_its_form_with_a_bar(self):
        for command, reason in ISSUE_926_BLOCKED:
            with self.subTest(command=command):
                bang, bar = (
                    self.run_command(form, tool_name="Bash")
                    for form in (command, command.replace("!", "|"))
                )
                self.assertEqual((bang.returncode, bang.stderr), (bar.returncode, bar.stderr))
                self.assertEqual(bang.returncode, 2, bang.stderr)
                self.assertIn(reason, bang.stderr)
        for command in ISSUE_926_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


class CaseFormTests(SafetyGuardTestCase):
    # --- #948: the `)` of a `case` pattern ends no substitution ---

    def test_reads_each_branch_of_a_case_in_a_command_substitution(self):
        for command, reason in ISSUE_948_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr)
                if reason != ENV_REASON:
                    self.assertIn("dangerous rm command", result.stderr)
        for command in ISSUE_948_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


class CommentContinuationTests(SafetyGuardTestCase):
    # --- #877: the time of the checks on a long continued command ---

    @staticmethod
    def continued_command(count, word="a"):
        """Return an `echo` command that continues over `count` lines with
        `word`; a word with a `#` makes each of them a line that counts
        against the cap."""
        return "echo \\\n" + f" {word} \\\n" * count + " end"

    def checks_in_main_order(self, command):
        """Run the checks of `main` on `command` in its order, each under
        2 s, and return the name and result of the first that blocks, or
        None. The cap check stands for `code_readings`, which raises on it
        first."""
        checks = (
            data_forms.remove_data_heredoc_bodies,
            shell_lexer.too_many_comment_continuations,
            rm_policy.dangerous_rm_reason,
            env_policy.prints_environment,
            hidden_policy.hidden_command_reason,
        )
        for check in checks:
            start = time.perf_counter()
            result = check(command)
            self.assertLess(time.perf_counter() - start, 2, check.__name__)
            if check is data_forms.remove_data_heredoc_bodies:
                command = result
            elif result:
                return check.__name__, result
        return None

    def test_checks_a_long_continued_command_in_bounded_time(self):
        self.assertEqual(shell_lexer.MAX_COMMENT_CONTINUATIONS, 64)
        cases = (
            (self.continued_command(300), None),
            (self.continued_command(shell_lexer.MAX_COMMENT_CONTINUATIONS, "a#b"), None),
            (
                self.continued_command(300, "a#b"),
                ("too_many_comment_continuations", True),
            ),
        )
        for command, expected in cases:
            with self.subTest(lines=command.count("\n")):
                self.assertEqual(self.checks_in_main_order(command), expected)

    def test_comment_scan_grows_linearly_with_continued_lines(self):
        # A scan of the text before each continued line grows as the square
        # of the line count, which the time limit alone can miss.

        def scanned(count):
            with mock.patch.object(
                shell_lexer, "strip_shell_comments",
                wraps=shell_lexer.strip_shell_comments,
            ) as scan, mock.patch.object(
                heredoc_lexer, "strip_shell_comments", scan
            ), mock.patch.object(
                shell_commands, "strip_shell_comments", scan
            ):
                self.checks_in_main_order(self.continued_command(count))
            return sum(len(call.args[0]) for call in scan.call_args_list)

        small, large = scanned(150), scanned(300)
        self.assertGreater(small, 0)
        self.assertLessEqual(large, 2.5 * small)

    def test_blocks_too_many_comment_continuations_as_unreadable(self):
        limit = shell_lexer.MAX_COMMENT_CONTINUATIONS
        self.assert_allowed(self.continued_command(limit, "a#b"), tool_name="Bash")
        result = self.run_command(
            self.continued_command(limit + 1, "a#b"), tool_name="Bash"
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertIn(f"Reason: {shell_lexer.UNREADABLE_REASON}", result.stderr)
        self.assertNotIn("Potentially dangerous rm command detected", result.stderr)

    # --- #901: the cap in nested text, and the text that the scans read ---

    @staticmethod
    def nested_continued_command(program, count, inside="", after=""):
        """Return `program` with double-quoted text that continues over
        `count` lines with a `#`. The shell turns each `\\\\` of the outer
        text into `\\`, so only the lines of the inner text count."""
        inner = "echo \\\n" + " a#b \\\n" * count + " end" + inside
        return f'{program} "' + inner.replace("\\", "\\\\") + '"' + after

    @staticmethod
    def in_sh_c(text):
        """Return `sh -c` with `text` in double quotes."""
        for character in '\\"$`':
            text = text.replace(character, "\\" + character)
        return f'sh -c "{text}"'

    def long_continued_command(self, length, word="a#b", depth=0):
        """Return an `echo` of `length` characters `x` that continues over
        64 lines with `word`, inside `depth` nested `sh -c` levels. Each
        level adds 64 such lines after its nested text."""
        lines = f" {word} \\\n" * 64 + " end"
        command = "echo " + "x" * length + " \\\n" + lines
        for _ in range(depth):
            command = self.in_sh_c(command) + " \\\n" + lines
        return command

    def run_on_host(self, command, host):
        """Run the guard with `--host host` on a Bash payload of `command`.
        Return the result and whether the guard wrote `hook_errors.log`."""
        with tempfile.TemporaryDirectory() as temp_dir:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--host", host],
                input=json.dumps({
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": command},
                    "cwd": temp_dir,
                }),
                text=True,
                capture_output=True,
                cwd=temp_dir,
                env=dict(os.environ, CLAUDE_PROJECT_DIR=temp_dir),
                check=False,
            )
            return result, (Path(temp_dir) / "logs" / "hook_errors.log").exists()

    def test_blocks_nested_text_over_the_cap_as_unreadable_on_each_host(self):
        limit = shell_lexer.MAX_COMMENT_CONTINUATIONS
        self.assert_allowed(
            self.nested_continued_command("sh -c", limit, after="\necho hi"),
            tool_name="Bash",
        )
        cases = itertools.product(
            (("claude", 2), ("codex", 3), ("antigravity", 3)),
            ("sh -c", "bash -c", "eval", "budget"),
            ("echo hi", "env", "rm -rf ~"),
            ("inside", "after"),
        )
        for (host, status), program, line, where in cases:
            if program == "budget":
                # Under the cap, but the inner scans read the 2 KB line 64
                # times, more than MAX_COMMENT_SCAN.
                inner = self.long_continued_command(2048)
                command = self.in_sh_c(
                    inner + ("\n" + line if where == "inside" else "")
                ) + ("\n" + line if where == "after" else "")
            else:
                command = self.nested_continued_command(
                    program, limit + 1, **{where: "\n" + line}
                )
            with self.subTest(host=host, program=program, line=line, where=where):
                result, logged = self.run_on_host(command, host)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertIn(f"Reason: {shell_lexer.UNREADABLE_REASON}", result.stderr)
                self.assertNotIn("safety guard failed", result.stderr)
                self.assertNotIn("unparseable rm command", result.stderr)
                self.assertFalse(logged)

    def comment_scan_reads(self, command):
        """Return the result of `checks_in_main_order` on `command` and the
        characters that `strip_shell_comments` reads in it."""
        with mock.patch.object(
            shell_lexer, "strip_shell_comments",
            wraps=shell_lexer.strip_shell_comments,
        ) as scan, mock.patch.object(
            heredoc_lexer, "strip_shell_comments", scan
        ), mock.patch.object(
            shell_commands, "strip_shell_comments", scan
        ):
            result = self.checks_in_main_order(command)
        return result, sum(len(call.args[0]) for call in scan.call_args_list)

    def test_bounds_the_comment_scans_by_the_text_before_each_line(self):
        for length, depth in ((100 * 1024, 0), (10 * 1024, 8)):
            with self.subTest(length=length, depth=depth):
                result, reads = self.comment_scan_reads(
                    self.long_continued_command(length, "a#b", depth)
                )
                _, plain_reads = self.comment_scan_reads(
                    self.long_continued_command(length, "a b", depth)
                )
                self.assertIn(result, (None, ("too_many_comment_continuations", True)))
                self.assertLessEqual(reads, 2 * plain_reads)
        self.assertIsNone(
            self.checks_in_main_order(self.long_continued_command(1024))
        )


if __name__ == "__main__":
    unittest.main()
