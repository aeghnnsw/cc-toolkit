"""Separator words: the `echo` quoting and the corrected command that the hook
runs for Claude Code and Codex, and the denial that other commands and hosts
keep."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zsh_traps_support import SEPARATOR_CORRECTIONS, ZSH, run_hook, run_zsh, zsh_traps


class SeparatorWordTests(unittest.TestCase):
    def test_hook_keeps_the_denial_when_the_separator_correction_fails(self):
        command = next(iter(SEPARATOR_CORRECTIONS))
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                stdout = io.StringIO()
                with mock.patch.object(
                    zsh_traps, "separator_correction", side_effect=ValueError
                ), mock.patch.object(sys, "stdin", io.StringIO(payload)), \
                        mock.patch.object(sys, "argv", ["zsh_traps.py", "--host", host]), \
                        mock.patch.dict(os.environ, {"SHELL": "/bin/zsh"}), \
                        contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit):
                    zsh_traps.main()
                output = json.loads(stdout.getvalue())["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertNotIn("updatedInput", output)

    def test_separator_correction_checks_the_corrected_command_twice(self):
        """A file that a glob matched can go away after the first check. The
        second check then finds a trap, and the hook keeps the denial."""
        command = next(iter(SEPARATOR_CORRECTIONS))
        check = zsh_traps.zsh_traps
        checked = []

        def trap_in_the_second_check(text, cwd=None, host=None):
            checked.append(text)
            traps = check(text, cwd, host)
            return traps if len(checked) == 1 else [zsh_traps.Trap("no match", False)]

        with mock.patch.object(zsh_traps, "zsh_traps", trap_in_the_second_check):
            self.assertIsNone(zsh_traps.separator_correction(command, host="claude"))
        self.assertEqual(checked, [SEPARATOR_CORRECTIONS[command]] * 2)

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_current_hosts_run_the_corrected_command_for_separator_words(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            for command, corrected in SEPARATOR_CORRECTIONS.items():
                self.assertIn("not found", run_zsh(command, temp_dir).stderr, command)
                # Without the EQUALS option, zsh runs the command as the agent meant it.
                intended = run_zsh(command, temp_dir, equals=False)
                for host in ("claude", "codex"):
                    with self.subTest(host=host, command=command):
                        result = run_hook(command, host=host)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        response = json.loads(result.stdout)
                        self.assertNotIn("systemMessage", response)
                        output = response["hookSpecificOutput"]
                        self.assertEqual(output.get("updatedInput"), {"command": corrected})
                        self.assertNotIn("permissionDecisionReason", output)
                        self.assertEqual(
                            output.get("permissionDecision"), "allow" if host == "codex" else None
                        )
                        actual = run_zsh(corrected, temp_dir)
                        self.assertEqual(
                            (actual.returncode, actual.stdout, actual.stderr),
                            (intended.returncode, intended.stdout, intended.stderr),
                        )
                        self.assertEqual(run_hook(corrected, host=host).stdout, "")

    def test_other_hosts_keep_the_denial_of_a_separator_word(self):
        command = next(iter(SEPARATOR_CORRECTIONS))
        expected = "Run it as it is:\n" + SEPARATOR_CORRECTIONS[command]
        result = run_hook(command)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "deny")
        self.assertTrue(output["permissionDecisionReason"].endswith(expected))
        result = run_hook(command, host="antigravity")
        self.assertEqual(result.returncode, zsh_traps.block_status("antigravity"), result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.rstrip("\n").endswith(expected), result.stderr)

    def test_current_hosts_quote_a_separator_and_preserve_input(self):
        extra_input = {
            "description": "Print the separator",
            "timeout": 1000,
            "run_in_background": False,
            "workdir": "/tmp",
            "extension": {"keep": ["all", "fields"]},
        }
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                result = run_hook("echo =====", host=host, tool_input=extra_input)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                output = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "PreToolUse")
                self.assertEqual(
                    output.get("updatedInput"),
                    {**extra_input, "command": "echo '====='"},
                )
                self.assertNotIn("permissionDecisionReason", output)
                if host == "claude":
                    self.assertNotIn("permissionDecision", output)
                else:
                    self.assertEqual(output.get("permissionDecision"), "allow")

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_rewritten_separators_print_literal_text_in_zsh(self):
        cases = (
            ("echo =====", "echo '====='", "=====\n"),
            ("echo =====CODEX", "echo '=====CODEX'", "=====CODEX\n"),
            ("echo ===step_2===", "echo '===step_2==='", "===step_2===\n"),
            (
                "\techo\t-n  ==  SECTION_2\t====CODEX==  \t",
                "\techo\t-n  '=='  SECTION_2\t'====CODEX=='  \t",
                "== SECTION_2 ====CODEX==",
            ),
            (" echo == ====  === \t", " echo '==' '===='  '===' \t", "== ==== ===\n"),
            ("echo a; echo =====; echo b", "echo a; echo '====='; echo b", "a\n=====\nb\n"),
            (
                "echo a && echo ===== && echo b",
                "echo a && echo '=====' && echo b",
                "a\n=====\nb\n",
            ),
            ("false || echo =====CODEX || echo b", "false || echo '=====CODEX' || echo b", "=====CODEX\n"),
            ("echo a\necho == SECTION ==\necho b", "echo a\necho '==' SECTION '=='\necho b", "a\n== SECTION ==\nb\n"),
            ("echo =====;echo ===step_2===", "echo '=====';echo '===step_2==='", "=====\n===step_2===\n"),
            ("echo a | cat; echo -n ====", "echo a | cat; echo -n '===='", "a\n===="),
            (
                "echo a; echo =====; echo \"b  c\" $# # 'quoted' after",
                "echo a; echo '====='; echo \"b  c\" $# # 'quoted' after",
                "a\n=====\nb  c 0\n",
            ),
            ("echo =====\n", "echo '====='\n", "=====\n"),
            ("\necho =====", "\necho '====='", "=====\n"),
            ("[[ -n x && -n y ]] && echo =====", "[[ -n x && -n y ]] && echo '====='", "=====\n"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            for command, rewritten, expected_stdout in cases:
                original = run_zsh(command, temp_dir)
                self.assertNotEqual(original.returncode, 0, original.stdout)
                self.assertIn("not found", original.stderr)
                for host in ("claude", "codex"):
                    with self.subTest(host=host, command=command):
                        result = run_hook(command, host=host)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        output = json.loads(result.stdout)["hookSpecificOutput"]
                        self.assertIn("updatedInput", output)
                        self.assertEqual(output["updatedInput"]["command"], rewritten)
                        actual = run_zsh(output["updatedInput"]["command"], temp_dir)
                        self.assertEqual(actual.returncode, 0, actual.stderr)
                        self.assertEqual(actual.stderr, "")
                        self.assertEqual(actual.stdout, expected_stdout)
                        checked_again = run_hook(rewritten, host=host)
                        self.assertEqual(checked_again.returncode, 0, checked_again.stderr)
                        self.assertEqual(checked_again.stdout, "")

    def test_commands_that_the_echo_quoting_skips_get_the_corrected_command(self):
        # The `echo` quoting skips these commands; each word that names no
        # command is a separator word, so the hook runs the corrected command.
        commands = (
            "echo ===== | cat",
            "echo ===== &",
            "echo ===== | cat; echo b",
            "echo a; echo ===== &",
            "echo a; echo ===== |& cat",
            "(echo a; echo =====)",
            "(echo =====); echo b",
            "{ echo =====; }",
            "if true; then echo =====; fi",
            "for i in 1; do echo =====; done",
            "case a in a) echo =====;; esac",
            "x=$(echo a; echo =====); echo b",
            "echo $(date) # note\necho =====",
            'cat "a b"; echo =====',
            "echo $HOME; echo =====",
            "echo a; printf =====; echo b",
            "echo =====; echo ===== | cat",
            "! echo =====; echo b",
            "echo ===== # =====",
            "echo ===== '====='",
            'echo ===== "====="',
            "echo ===== $label",
            "echo ===== $(true)",
            "echo ===== `true`",
            "echo ===== {a,b}",
            "echo ===== > file",
            "echo ===== 2>/dev/null",
            "echo ===== <<< hi",
            "VALUE=x echo =====",
            "echo label=x =====",
            "command echo =====",
            "builtin echo =====",
            "/bin/echo =====",
            "env echo =====",
            "echo -e =====",
            "echo -n -n =====",
            "echo -- =====",
            "echo ===== -n",
            "printf ====CODEX",
        )
        for command in commands:
            corrected = zsh_traps.corrected_command(command)
            self.assertIsNotNone(corrected, command)
            original = run_hook(command)
            self.assertEqual(json.loads(original.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
            for host in ("claude", "codex"):
                with self.subTest(host=host, command=command):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    output = json.loads(result.stdout)["hookSpecificOutput"]
                    self.assertEqual(output.get("updatedInput"), {"command": corrected})

    def test_unsupported_commands_keep_their_existing_denial(self):
        commands = (
            "cat <<EOF\nx\nEOF\necho =====",
            "cat <<-EOF; echo =====\n\tx\n\tEOF",
            "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\n)\"; echo =====",
            # The analysis can read the text of `${...}`, `$'...'`, or a
            # backslash-newline wrongly, so the hook runs no corrected command.
            "echo a\\\n; echo =====",
            "echo ===== ${label}",
            "echo $'a'; echo =====",
            # `eval` reads `\=====` again, so zsh would still stop there.
            "eval echo =====; echo after",
            "echo =====; echo ===== =sh",
            "echo ===\\=CODEX",
            "echo ====\\\nCODEX",
            "echo ===== =sh",
            "echo ===== =/bin/sh",
            "echo ===== =missing_command_361",
            "echo ===CO-DEX",
            "echo ===é",
            "echo ====COD=EX",
            "echo ===\r",
        )
        for command in commands:
            original = run_hook(command)
            self.assertEqual(original.returncode, 0, original.stderr)
            output = json.loads(original.stdout)["hookSpecificOutput"]
            self.assertEqual(output["permissionDecision"], "deny", command)
            for host in ("claude", "codex"):
                with self.subTest(host=host, command=command):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, original.stdout)

    def test_echo_quoting_never_edits_text_inside_a_substitution_heredoc_or_test(self):
        # The tokenizer can read a comment, a heredoc body, an escape, or a
        # quote wrongly, and `&&` in `[[ ]]` joins conditions, not commands.
        commands = (
            "x=$(cat <<EOF # )\necho =====\nEOF\n)\necho \"$x\"",
            "x=$(echo a # )\necho =====\n); echo \"$x\"",
            "diff <(cat <<EOF # )\necho =====\nEOF\n) /dev/null",
            "cat <<E\"OF\"\necho =====\nEOF",
            "[[ a == a && echo == echo && b == b ]] && echo yes",
            # The four inputs of the focused check on PR #501.
            "[[\\\n -n a && echo == echo && -n b ]] && echo yes",
            "x=$(echo $'\\''); [[ -n ')'\\' && echo == echo && -n b ]] && echo yes",
            'x=$(echo $\'\\\'\' "\')\necho =====\n"); echo "$x"',
            'echo "${x:-"; echo =====; "}"',
            "echo \\$'\\' '; echo =====; echo '",
            "echo ${x:-'}' '; echo =====; echo '}",
            'x=$(case a in a)\necho =====\n;; esac); echo "$x"',
        )
        for command in commands:
            self.assertIsNone(zsh_traps._quote_echo_separators(command), command)
            if command in SEPARATOR_CORRECTIONS:
                # The analysis reads it right; zsh checks the corrected command.
                continue
            original = run_hook(command)
            for host in ("claude", "codex"):
                with self.subTest(host=host, command=command):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, original.stdout)
                    self.assertNotIn("updatedInput", result.stdout)

    def test_unsupported_commands_preserve_other_warnings(self):
        cases = (
            ("echo ===== *.missing", "matches no file"),
            ('WORDS="a b"; echo ===== $WORDS', "does not split"),
            ("pytest | tail; echo =====", "set -o pipefail;"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            for command, warning in cases:
                for host in ("claude", "codex"):
                    with self.subTest(host=host, command=command):
                        result = run_hook(command, host=host, cwd=temp_dir)
                        output = json.loads(result.stdout)["hookSpecificOutput"]
                        self.assertEqual(output["permissionDecision"], "deny")
                        self.assertIn(warning, output["permissionDecisionReason"])
                        self.assertNotIn("updatedInput", output)

    def test_valid_equals_expansions_are_denied_without_a_corrected_command(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            executable = Path(temp_dir, "====CODEX")
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o755)
            env = {"PATH": temp_dir + os.pathsep + os.environ.get("PATH", "")}
            for command in ("echo =sh", "echo =====CODEX"):
                for host in ("claude", "codex"):
                    with self.subTest(host=host, command=command):
                        result = run_hook(command, host=host, env=env)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        response = json.loads(result.stdout)
                        output = response["hookSpecificOutput"]
                        self.assertEqual(output["permissionDecision"], "deny")
                        self.assertNotIn("updatedInput", output)
                        reason = output["permissionDecisionReason"]
                        self.assertIn("$(command -v ", reason)
                        self.assertNotIn("Corrected command", reason)
                        self.assertEqual(response["systemMessage"], reason)
            for host in ("claude", "codex"):
                with self.subTest(host=host, mixed=True):
                    result = run_hook("echo ===== =====CODEX", host=host, env=env)
                    output = json.loads(result.stdout)["hookSpecificOutput"]
                    self.assertEqual(output["permissionDecision"], "deny")
                    self.assertNotIn("updatedInput", output)


if __name__ == "__main__":
    unittest.main()
