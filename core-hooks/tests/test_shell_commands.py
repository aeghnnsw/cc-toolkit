"""Safety guard tests of command starts and trap strings."""

import unittest

from safety_guard_support import HIDDEN_PROGRAM, ISSUE_913_BLOCKED, SafetyGuardTestCase


ISSUE_913_ALLOWED = (
    "trap 'echo \"exit $?\"' EXIT; make test",
    "trap 'rm -rf \"$tmp\"' EXIT",
    "trap '~/bin/cleanup \"$tmp\"' EXIT",
    "trap 'echo done' EXIT",
    "trap - EXIT",
    "trap '' INT",
    "trap -p",
    'cleanup() { rm -rf "$tmp"; }; trap cleanup EXIT',
)


class FileOperandTests(SafetyGuardTestCase):
    def test_allows_program_names_as_arguments(self):
        for command in (
            "git rm --cached build/*.log",
            "git rm ../shared/old.txt",
            "git -C . rm --cached build/*.log",
            "make env",
            "just env",
            "mytool rm -rf /",
            "sudo make env",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_shell_and_env_names_as_file_operands(self):
        for command in (
            'rm -rf "$SP/zsh" "$SP/bash"',
            'rm -- ./env',
            'mv "$SP/sh" "$SP/env"',
            'cp "$SP/bash" ./sh',
            'cp src env',
            '. ~/.cargo/env',
            'source -- "$HOME/.cargo/env"',
            'builtin source ./rm /',
        ):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_checks_removal_targets_and_commands_beside_file_operands(self):
        self.assert_blocked('rm -- "$SP/bash" /etc', "protected system path /etc")
        self.assert_blocked('mv src "$SP/sh" && "$SP/sh"', HIDDEN_PROGRAM)
        self.assert_prints_environment((
            'cp "$(env)" ./env', 'rm ./env && env', 'source "$(env)"', '. ~/.cargo/env && env',
        ))
        self.assert_blocked("sudo rm -rf /", "root directory")


class TrapStringTests(SafetyGuardTestCase):
    # --- #913: the trap string is code ---

    def test_reads_the_trap_string_as_code(self):
        for command, reason in ISSUE_913_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)
        for command in ISSUE_913_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
