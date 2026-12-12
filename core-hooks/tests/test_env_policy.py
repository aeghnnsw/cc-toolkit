"""Safety guard tests of the environment check (`env_policy`): a command
that prints every environment variable, and the names-only pipes that it
allows."""

import unittest

from safety_guard_support import HIDDEN_CODE, HIDDEN_PROGRAM, SafetyGuardTestCase


class EnvPolicyTests(SafetyGuardTestCase):
    def test_blocks_commands_that_print_every_variable(self):
        # Each command prints every environment variable, and a value can be
        # a token (#391, #455).
        for command in (
            "env",
            "printenv",
            "env -0",
            "env -u HOME",
            "env FOO=1",
            "FOO=1 env",
            "printenv -0",
            "sudo env",
            "command env",
            "git status; env",
            "env | sort",
            "env | grep TOKEN",
            "env | cut -d= -f2-",
            "printenv | cut -d= -f2",
            "env | cut -d: -f1",
            "x=$(env)",
            'echo "$(env)"',
            'x="$(printenv)"',
            "echo `env`",
            # `-u` takes `--help` as its value.
            "env -u --help",
            # Only the exact names-only awk program is allowed. In double
            # quotes, the shell expands `$1`, and awk prints each whole line.
            "env | awk '{print $1}'",
            "env | awk -F= '{print $2}'",
            'env | awk -F= "{print $1}"',
            "export",
            "export -p",
            "declare",
            "declare -x",
            "declare -p",
            "typeset",
            "typeset -x",
            "set",
            "export -p | grep TOKEN",
            "cd /tmp && set",
            'echo "$(typeset -x)"',
        ):
            for tool_name in ("Bash", "exec_command"):
                with self.subTest(command=command, tool_name=tool_name):
                    result = self.run_command(command, tool_name=tool_name)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("BLOCKED", result.stderr)
                    self.assertIn("`env | cut -d= -f1`", result.stderr)

    def test_blocks_find_commands_that_print_every_variable(self):
        # `find` runs the command of each `-exec`, `-execdir`, `-ok`, and
        # `-okdir`, so each of these prints every variable (#871).
        for command in (
            "find . -maxdepth 0 -exec env \\;",
            "find . -maxdepth 0 -execdir env \\;",
            "find . -maxdepth 0 -ok env \\;",
            "find . -maxdepth 0 -okdir env \\;",
            "find . -maxdepth 0 -exec printenv \\;",
            "find . -maxdepth 0 -exec env A=1 \\;",
            "find . -maxdepth 0 -exec /usr/bin/env \\;",
            "find . -maxdepth 0 -exec nice env \\;",
            "find . -maxdepth 0 -exec sh -c env \\;",
            "find . -maxdepth 0 -exec =env \\;",
            "=find . -maxdepth 0 -exec env \\;",
            # An action word that is the value of a test, as of `-name`,
            # also starts a command, so the real `-exec` after it counts.
            "find . -maxdepth 0 -name -exec -o -exec env \\;",
            "find . -maxdepth 0 -path -ok -o -exec env \\;",
        ):
            for tool_name in ("Bash", "exec_command"):
                with self.subTest(command=command, tool_name=tool_name):
                    result = self.run_command(command, tool_name=tool_name)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("BLOCKED", result.stderr)
                    self.assertIn("`env | cut -d= -f1`", result.stderr)

    def test_blocks_env_split_strings_that_print_every_variable(self):
        # The `env -S` split holds the arguments of `env`, such as a command
        # that runs a shell or `find`. `env` also splits at `\_` and stops at
        # `\c`. The harness stub of `env` does not run `-S`.
        self.assert_prints_environment((
            "env -S 'sh -c env'",
            "env -S 'find . -maxdepth 0 -exec env ;'",
            "find . -maxdepth 0 -exec env -S 'sh -c env' \\;",
            "env -S 'env -S \"bash -c printenv\"'",
            "env -S 'doas env'",
            "env -S '-u FOO'",
            "env -S 'FOO=1'",
            "env -S ''",
            "env -S 'sh\\_-c\\_env'",
            "env -S 'printenv\\c'",
        ))
        self.assert_blocked("env -S 'rm\\_-rf\\_~'", "home directory target")

    def test_blocks_output_that_a_redirection_moves_past_the_names_pipe(self):
        # The values go to stderr or a file, not to `cut`. The redirection of
        # a group or a subshell is outside the segment of `env`. Tokens lose
        # their spaces, so a `2` before `>&2` can be an argument.
        self.assert_prints_environment((
            "env >&2 | cut -d= -f1",
            "env >out.txt | cut -d= -f1",
            "env 1>out.txt | cut -d= -f1",
            "env &>out.txt | cut -d= -f1",
            "env 2>&2 >&2 | cut -d= -f1",
            "env -u 2 >&2 | cut -d= -f1",
            "env 01>&2 | cut -d= -f1",
            "sh -c 'env 2>&2 >&2' | cut -d= -f1",
            "find . -maxdepth 0 -exec env \\; >&2 | cut -d= -f1",
            "find . -maxdepth 0 -exec sh -c 'env >&2' \\; | cut -d= -f1",
            "sh -c '{ env; } >&2' | cut -d= -f1",
            "bash -c '(env) >out.txt' | cut -d= -f1",
            "sh -c 'exec >&2; env' | cut -d= -f1",
            "sh -c 'env | tee out.txt' | cut -d= -f1",
        ))

    def test_blocks_a_command_after_a_zsh_modifier_or_launcher(self):
        self.assert_prints_environment((
            "noglob env",
            "nocorrect env",
            "noglob printenv",
            "noglob set",
            "nocorrect export -p",
            "noglob find . -maxdepth 0 -exec env \\;",
            "busybox env",
            "doas env",
            "doas -u root printenv",
            "uv run env",
            "uv run --with pyyaml env",
            "uv run --env-file .env printenv",
            "git bisect run env",
            "git -C . bisect run env",
            "ssh -p 2222 host env",
            "docker exec -u root box env",
        ))
        self.assert_blocked('noglob "$PY" x.py', HIDDEN_PROGRAM)

    def test_reads_the_commands_of_other_find_programs(self):
        self.assert_prints_environment((
            "gfind . -exec env \\;",
            "bfs . -exec env \\;",
            "busybox find . -exec env \\;",
            "doas gfind . -okdir printenv \\;",
        ))
        self.assert_blocked(
            "gfind ~ -maxdepth 0 -exec rm -rf {} +", "home directory target"
        )
        self.assert_blocked("bfs . -exec sh -c 'cat {}' \\;", HIDDEN_CODE)

    def test_allows_commands_that_print_no_value_or_names_only(self):
        for command in (
            "env | cut -d= -f1",
            "printenv | cut -d= -f1",
            "env -0 |cut -z -d= -f1",
            "env | cut -d '=' -f 1",
            "env | cut --delimiter== --fields=1 | sort",
            "command -v env",
            "command -V printenv",
            "env FOO=1 python3 -V",
            "env -u HOME ls",
            "env -S 'echo hi'",
            "sudo -E env PATH=/bin ls",
            "printenv HOME",
            "echo env",
            "echo 'env'",
            "ls env/",
            "cat <<'EOF'\nenv\nEOF",
            "echo hi # env",
            "env --version",
            "env --help",
            "printenv --version",
            "printenv --help",
            "env | awk -F= '{print $1}'",
            "printenv | awk -F '=' '{ print $1 }'",
            "export -p | awk -F = '{print $1}'",
            "declare -x | cut -d= -f1",
            "export FOO=bar",
            "export FOO",
            "declare -x FOO=bar",
            "declare -p FOO",
            "typeset -x FOO",
            "set -e",
            "set -euo pipefail",
            "set -o pipefail",
            "set --",
            "set +x",
            "find . -maxdepth 0 -exec ls \\;",
            "find . -maxdepth 0 -exec grep -l foo {} +",
            "find . -maxdepth 0 -exec env \\; | cut -d= -f1",
            "env 2>/dev/null | cut -d= -f1",
            "env 2>&1 | cut -d= -f1",
            "env </dev/null | cut -d= -f1",
            "env -S 'sh -c env' | cut -d= -f1",
            "env -S 'FOO=1' | cut -d= -f1",
            "sh -c 'env; echo hi' | cut -d= -f1",
            "doas env | cut -d= -f1",
            "noglob ls *.py",
            "nocorrect git status",
            "python3 -m venv env/",
            "python3 -m venv env",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
