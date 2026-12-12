"""Tests for `guard_harness.py`, the helper that runs payloads safely (#479)."""

import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import guard_harness
from safety_guard_support import (
    HOME_RM,
    ISSUE_479_CASES,
    ISSUE_844_ALLOWED,
    ISSUE_844_HIDDEN_FORMS,
    ISSUE_844_SHELL_RUNS_BODY,
    ISSUE_867_ALLOWED,
    ISSUE_867_BLOCKED,
    ISSUE_890_ALLOWED,
    ISSUE_890_BLOCKED,
    ISSUE_907_ALLOWED,
    ISSUE_907_BLOCKED,
    ISSUE_913_BLOCKED,
    ISSUE_916_ALLOWED,
    ISSUE_916_BLOCKED,
    ISSUE_926_ALLOWED,
    ISSUE_926_BLOCKED,
    ISSUE_927_ALLOWED,
    ISSUE_927_RUN,
    ISSUE_948_ALLOWED,
    ISSUE_948_BLOCKED,
)


SHELLS = [shell for shell in guard_harness.SHELLS if Path(shell).exists()]
# Bash 3.2, the /bin/bash of macOS, ends a substitution at a `)` in a heredoc
# body, so it runs the command after it. Bash 5 on Linux and zsh do not (#496).
BASH_3_ONLY = (
    "echo $(cat <<'EOF'\na ) ; env\nEOF\n)",
    f"cat <(cat <<'EOF'\na ) ; {HOME_RM}\nEOF\n)",
)
HAS_BASH_3 = "/bin/bash" in SHELLS and subprocess.run(
    ["/bin/bash", "-c", "echo ${BASH_VERSINFO[0]}"],
    capture_output=True, text=True, check=False,
).stdout.strip() == "3"


@unittest.skipUnless(SHELLS, "needs /bin/bash or /bin/zsh")
class GuardHarnessTests(unittest.TestCase):
    def test_stubs_record_blocked_commands_and_change_nothing(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.assertEqual(guard_harness.run_shell(shell, "env")["ran"], ["env"])
                self.assertEqual(guard_harness.run_shell(shell, "set")["ran"], ["env"])
                self.assertEqual(
                    guard_harness.run_shell(shell, "env | cut -d= -f1")["ran"], []
                )
                result = guard_harness.run_shell(shell, f"{HOME_RM} && ls ~")
                self.assertEqual(len(result["ran"]), 1)
                self.assertTrue(result["ran"][0].startswith("rm -rf /"))
                self.assertEqual(result["status"], 0)
                result = guard_harness.run_shell(shell, "git commit -m x; gh pr list")
                self.assertEqual(result["calls"], ["git commit -m x", "gh pr list"])

    def test_runs_no_shell_for_a_program_that_no_stub_replaces(self):
        for command in ("/bin/rm -f x", "command -p rm -f x", "/usr/bin/env"):
            with self.subTest(command=command):
                result = guard_harness.run_shell(SHELLS[0], command)
                self.assertTrue(result["skipped"])
                self.assertEqual(result["status"], None)

    def test_calls_read_no_input_and_time_out(self):
        shell = SHELLS[0]
        start = time.monotonic()
        self.assertFalse(guard_harness.run_shell(shell, "cat")["timed_out"])
        self.assertTrue(
            guard_harness.run_shell(shell, "sleep 5", timeout=0.5)["timed_out"]
        )
        self.assertLess(time.monotonic() - start, 4)

    def test_compares_the_old_and_new_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            old_script = guard_harness.old_guard("HEAD", folder)
            row = guard_harness.compare("env", old_script)
        self.assertEqual((row["old"], row["new"], row["miss"]), ("blocked", "blocked", False))

    def test_a_shell_runs_a_blocked_command_in_each_issue_479_case(self):
        commands = {command for _, command, _ in ISSUE_479_CASES}
        self.assertLessEqual(set(BASH_3_ONLY), commands)
        for case, command, _ in ISSUE_479_CASES:
            if case == 6:
                continue
            with self.subTest(case=case, command=command):
                if command in BASH_3_ONLY and not HAS_BASH_3:
                    self.skipTest("needs bash 3, the /bin/bash of macOS")
                ran = [guard_harness.run_shell(shell, command)["ran"] for shell in SHELLS]
                self.assertTrue(any(ran), ran)

    def test_no_shell_runs_a_blocked_command_in_an_issue_844_allowed_case(self):
        for command in ISSUE_844_ALLOWED:
            with self.subTest(command=command):
                ran = [guard_harness.run_shell(shell, command)["ran"] for shell in SHELLS]
                self.assertFalse(any(ran), ran)

    def test_a_shell_runs_a_blocked_command_in_each_issue_844_body_case(self):
        for command, _ in ISSUE_844_SHELL_RUNS_BODY + ISSUE_844_HIDDEN_FORMS:
            with self.subTest(command=command):
                ran = [guard_harness.run_shell(shell, command)["ran"] for shell in SHELLS]
                self.assertTrue(any(ran), ran)

    def test_a_shell_runs_a_blocked_command_in_each_issue_867_890_907_and_916_case(self):
        for command, _ in (
            ISSUE_867_BLOCKED + ISSUE_890_BLOCKED + ISSUE_907_BLOCKED + ISSUE_916_BLOCKED
        ):
            with self.subTest(command=command):
                ran = [guard_harness.run_shell(shell, command)["ran"] for shell in SHELLS]
                self.assertTrue(any(ran), ran)

    def test_no_shell_runs_a_blocked_command_in_an_issue_867_890_907_or_916_allowed_case(self):
        for command in (
            ISSUE_867_ALLOWED + ISSUE_890_ALLOWED + ISSUE_907_ALLOWED + ISSUE_916_ALLOWED
        ):
            with self.subTest(command=command):
                ran = [guard_harness.run_shell(shell, command)["ran"] for shell in SHELLS]
                self.assertFalse(any(ran), ran)

    @unittest.skipUnless("/bin/zsh" in SHELLS, "only zsh runs the issue 926 cases")
    def test_the_guard_blocks_each_issue_926_case_that_a_shell_runs_and_no_other(self):
        cases = [(command, "blocked") for command, _ in ISSUE_926_BLOCKED]
        for command, guard in cases + [(command, "allowed") for command in ISSUE_926_ALLOWED]:
            with self.subTest(command=command):
                row = guard_harness.compare(command, None)
                ran = any(row[Path(shell).name]["ran"] for shell in SHELLS)
                # zsh runs `env` there too, but sends its output to /dev/null.
                ran = ran or command == "env >! /dev/null"
                self.assertEqual((ran, row["new"]), (guard == "blocked", guard), row)

    def test_a_shell_runs_each_literal_issue_913_trap_case_and_the_guard_blocks_it(self):
        for command, _ in ISSUE_913_BLOCKED:
            with self.subTest(command=command):
                row = guard_harness.compare(command, None)
                # An INT or TERM trap runs only when that signal comes.
                if "$" not in command and "EXIT" in command:
                    self.assertTrue(any(row[Path(shell).name]["ran"] for shell in SHELLS), row)
                self.assertEqual((row["new"], row["miss"]), ("blocked", False), row)

    def test_the_guard_blocks_each_issue_927_case_that_a_shell_runs_and_no_other(self):
        cases = [(command, "blocked") for command, _ in ISSUE_927_RUN]
        for command, guard in cases + [(command, "allowed") for command in ISSUE_927_ALLOWED]:
            with self.subTest(command=command):
                row = guard_harness.compare(command, None)
                ran = any(row[Path(shell).name]["ran"] for shell in SHELLS)
                self.assertEqual((ran, row["new"]), (guard == "blocked", guard), row)

    @unittest.skipUnless("/bin/zsh" in SHELLS, "zsh runs the blocked issue 948 cases")
    def test_the_guard_blocks_each_issue_948_case_that_a_shell_runs_and_no_other(self):
        cases = [(command, "blocked") for command, _ in ISSUE_948_BLOCKED]
        for command, guard in cases + [(command, "allowed") for command in ISSUE_948_ALLOWED]:
            with self.subTest(command=command):
                row = guard_harness.compare(command, None)
                ran = any(row[Path(shell).name]["ran"] for shell in SHELLS)
                self.assertEqual((ran, row["new"]), (guard == "blocked", guard), row)


if __name__ == "__main__":
    unittest.main()
