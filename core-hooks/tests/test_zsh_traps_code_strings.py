"""Code that zsh reads again: the code string of `eval`, `trap`, `emulate -c`,
or `zsh -c`, and the here string or heredoc body that zsh reads from its
input as code."""

import json
import os
import tempfile
import unittest

from zsh_traps_support import ZSH, run_hook, run_zsh, zsh_traps


# zsh reads the code string of `eval`, `trap`, or `zsh -c` again as a
# command, and stops at `==q9` there.
CODE_STRING_TRAPS = [
    "eval 'echo ==q9'",
    'eval "echo ==q9"',
    "eval echo\\ ==q9",
    "eval $'echo \\x3d=q9'",
    "eval $'echo a\\n==q9'",
    "builtin eval 'echo ==q9'",
    "eval 'eval \"echo ==q9\"'",
    "x=$(eval 'echo ==q9')",
    "if true; then eval 'echo ==q9'; fi",
    "trap 'echo ==q9' EXIT",
    "trap -- 'echo ==q9' EXIT",
    "zsh -fc 'echo ==q9'",
    "zsh -f -o extendedglob -c 'echo ==q9'",
    "zsh --emulate zsh -c 'echo ==q9'",
    "emulate zsh -c 'echo ==q9'",
    "eval $'echo \\u003d=q9'",
    "eval $'echo a\\C-j==q9'",
    "eval $'echo\\C-i==q9'",
    # The check reads such a word wherever it stands, also after a wrapper.
    "exec -a name zsh -c 'echo ==q9'",
    "command -p zsh -c 'echo ==q9'",
    "env zsh -c 'echo ==q9'",
    "repeat 1 eval 'echo ==q9'",
    "{ true; } always { eval 'echo ==q9'; }",
    # A `{NAME}` word before a redirection names a file descriptor, not an
    # argument.
    "trap {fd}>/dev/null 'echo ==q9' EXIT",
    "trap -- {fd}>/dev/null 'echo ==q9' EXIT",
    "zsh {fd}>/dev/null -c 'echo ==q9'",
    "zsh -c {fd}>/dev/null 'echo ==q9'",
    "emulate zsh -c {fd}>/dev/null 'echo ==q9'",
]
# Code strings that zsh runs with no `=word`, and code that no zsh reads.
CODE_STRING_SAFE = [
    "eval 'echo hi'",
    "trap 'echo done' EXIT",
    "eval 'echo \"==q9\"'",
    "eval 'echo \\==q9'",
    "eval $'echo \\cJ==q9'",
    "zsh -fc 'echo \\==q9'",
    "bash -c 'echo ==q9'",
    "trap - EXIT",
    "trap '' INT",
    "echo 'eval echo ==q9'",
    "printf '%s\\n' \"trap 'echo ==q9' EXIT\"",
]
# zsh reads the here string or heredoc body of each command as code, and
# stops at `==q9` there.
INPUT_CODE_TRAPS = [
    "zsh <<'EOF'\necho ==q9\nEOF",
    "zsh <<EOF\necho ==q9\nEOF",
    "zsh <<-'EOF'\n\techo ==q9\n\tEOF",
    "x=$(zsh <<'EOF'\necho ==q9\nEOF\n)",
    "zsh <<'EOF'\neval 'echo ==q9'\nEOF",
    "cat <<'EOF' | zsh\necho ==q9\nEOF",
    "zsh <<'EOF'\nzsh <<'E2'\necho ==q9\nE2\nEOF",
    "zsh <<< 'echo ==q9'",
    "zsh -s <<< 'echo ==q9'",
    'zsh <<< "echo ==q9"',
    "zsh <<< echo\\ ==q9",
    "/bin/zsh <<< 'echo ==q9'",
    "command zsh <<< 'echo ==q9'",
    "env zsh <<< 'echo ==q9'",
    "zsh -s -- a b <<< 'echo ==q9'",
    "zsh 0<<< 'echo ==q9'",
    "zsh - <<< 'echo ==q9'",
    "zsh {fd}>/dev/null <<< 'echo ==q9'",
    "zsh <<< 'echo hi' <<< 'echo ==q9'",
    "zsh /dev/stdin <<< 'echo ==q9'",
    "source /dev/stdin <<< 'echo ==q9'",
    ". /dev/stdin <<< 'echo ==q9'",
    "{ zsh; } <<< 'echo ==q9'",
    "( zsh ) <<< 'echo ==q9'",
    "if true; then zsh; fi <<< 'echo ==q9'",
    "cat <<< 'echo ==q9' | zsh",
    # An option by name can make zsh read its input, also with an operand.
    "zsh -o shinstdin x.zsh <<< 'echo ==q9'",
    "zsh --shin-stdin x.zsh <<< 'echo ==q9'",
    # Another program can run zsh from a word with spaces or operators.
    "env -S 'zsh -f' <<< 'echo ==q9'",
    "bash -c 'zsh -s' <<< 'echo ==q9'",
    "bash -c 'cd . && zsh' <<< 'echo ==q9'",
]
# zsh reads no `=word` from its input as code here.
INPUT_CODE_SAFE = [
    "zsh <<< 'echo hi'",
    "bash <<< 'echo ==q9'",
    "sh <<< 'echo ==q9'",
    "cat <<< 'echo ==q9'",
    "zsh <<< 'echo \"==q9\" \\==q9'",
    "zsh -c 'echo hi' <<< 'echo ==q9'",
    "zsh x.zsh <<< 'echo ==q9'",
    "zsh -- x.zsh <<< 'echo ==q9'",
    "zsh -o shinstdin -c 'echo hi' <<< 'echo ==q9'",
    "env -S 'zsh -f x.zsh' <<< 'echo ==q9'",
    "bash -c 'zsh -c \"echo hi\"' <<< 'echo ==q9'",
    "cat <<'EOF'\necho ==q9\nEOF",
    "zsh <<'EOF'\nprint -r -- \"==q9\" '==q9'\nEOF",
    "zsh <<'EOF'\n# ==q9\nEOF",
    "zsh <<'EOF'\necho \\==q9\nEOF",
    "zsh <<'EOF'\ncat <<'E2'\necho ==q9\nE2\nEOF",
]


class CodeStringTests(unittest.TestCase):
    def test_denies_an_equals_word_in_the_code_string_of_eval_trap_or_zsh(self):
        for command in CODE_STRING_TRAPS:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("`==q9` starts with `=`", traps[0].message)
                # A backslash does not reach the code that zsh reads again.
                self.assertIsNone(zsh_traps.corrected_command(command))
        for command in ("eval 'echo =ls'", 'eval "echo =ls"', "trap 'echo =ls' EXIT",
                        "zsh -c 'echo =ls'"):
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("path of the command `ls`", traps[0].message)
        # `eval` reads `\=====` again, so a backslash corrects nothing.
        self.assertIsNone(zsh_traps.corrected_command("eval echo =====; echo after"))
        for command in CODE_STRING_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                for command in CODE_STRING_TRAPS + CODE_STRING_SAFE:
                    with self.subTest(command=command, shell="zsh"):
                        result = run_zsh(command, temp_dir)
                        self.assertEqual(
                            "=q9 not found" in result.stderr,
                            command in CODE_STRING_TRAPS, result.stderr,
                        )

    def test_hook_denies_a_code_string_or_glob_subst_trap_with_no_rewrite(self):
        # `=====` is a separator word, but a backslash in the command does
        # not reach the code that `trap` runs, or that zsh reads from its
        # input, so no host rewrites it.
        cases = {"trap 'echo =====' EXIT": "`=====` starts with `=`",
                 "x='==q9'; echo ${~x}": "`~` flag of the unquoted expansion `${~x}`",
                 "zsh <<< 'echo ====='": "`=====` starts with `=`",
                 "echo =====; zsh <<< 'echo ====='": "`=====` starts with `=`",
                 "zsh <<'EOF'\necho =====\nEOF": "`=====` starts with `=`"}
        for command, text in cases.items():
            with self.subTest(command=command, host="antigravity"):
                result = run_hook(command, host="antigravity")
                self.assertEqual(result.returncode, zsh_traps.block_status("antigravity"))
                self.assertEqual(result.stdout, "")
                self.assertIn(text, result.stderr)
                self.assertNotIn("orrected command", result.stderr)
            for host in (None, "claude", "codex"):
                with self.subTest(command=command, host=host):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    response = json.loads(result.stdout)
                    output = response["hookSpecificOutput"]
                    self.assertEqual(output["permissionDecision"], "deny")
                    self.assertNotIn("updatedInput", output)
                    reason = output["permissionDecisionReason"]
                    self.assertIn(text, reason)
                    self.assertNotIn("Corrected command", reason)
                    self.assertEqual(response["systemMessage"], reason)


class InputCodeTests(unittest.TestCase):
    def test_denies_an_equals_word_in_code_that_zsh_reads_from_its_input(self):
        for command in INPUT_CODE_TRAPS:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("`==q9` starts with `=`", traps[0].message)
                # A backslash does not reach the code that zsh reads.
                self.assertIsNone(zsh_traps.corrected_command(command))
        traps = zsh_traps.zsh_traps("zsh <<< 'echo =ls'")
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        self.assertIn("path of the command `ls`", traps[0].message)
        # `sudo -s` runs the user's shell, zsh, on its input. The test does
        # not run it, because sudo asks for a password.
        traps = zsh_traps.zsh_traps("sudo -s <<< 'echo ==q9'")
        self.assertEqual([trap.blocks for trap in traps], [True], traps)
        for command in INPUT_CODE_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                for command in INPUT_CODE_TRAPS + INPUT_CODE_SAFE:
                    with self.subTest(command=command, shell="zsh"):
                        result = run_zsh(command, temp_dir)
                        self.assertEqual(
                            "=q9 not found" in result.stderr,
                            command in INPUT_CODE_TRAPS, result.stderr,
                        )
                result = run_zsh("zsh <<< 'echo =ls'", temp_dir)
                self.assertEqual(os.path.basename(result.stdout.strip()), "ls", result.stderr)


if __name__ == "__main__":
    unittest.main()
