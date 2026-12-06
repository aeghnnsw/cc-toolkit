"""Parameter flags and modifiers: a zsh parameter flag that the Claude Code Bash
safety check cannot read, and a letter after `$NAME:` that zsh can read as a
modifier of the variable."""

import json
import tempfile
import unittest

from zsh_traps_support import FLAG_TRAPS, ZSH, run_hook, run_zsh, zsh_traps


FLAG_SAFE = [
    "echo '${(f)x}'",
    "cat <<'EOF'\n${(f)x}\nEOF",
    "echo hi # ${(f)x}",
    "echo \\${(f)x}",
    'echo "$(echo \'${(f)x}\')"',
    "echo ${x} ${#x} ${x:-y}",
    "list='a b'; print -l ${=list}",
    "files=(a b c); print -l $files",
    "printf 'a\\nb\\n' | while read -r line; do echo $line; done",
]

# zsh can read a letter after `$NAME:` as a modifier of the variable (#391).
# The value is the text that the warning names.
MODIFIER_TRAPS = {
    "C=abc; echo $C:AGENTS.md": "$C:A",
    'C=abc; echo "$C:AGENTS.md"': "$C:A",
    "git show $SHA:README.md": "$SHA:R",
    "x=$DIR:h": "$DIR:h",
    "echo $(echo $C:t)": "$C:t",
    "cat $C:r > out.txt": "$C:r",
    "[[ -f $C:A ]] && echo y": "$C:A",
}

MODIFIER_SAFE = [
    "echo ${C}:AGENTS.md",
    "echo '$C:A'",
    "echo \\$C:A",
    "echo $C:/x $C:1 $C:-x $USER:$GROUP",
    "cat <<'EOF'\n$C:A\nEOF",
    "echo hi # $C:A",
    "echo ${C:A}",
    "echo $C: done",
]


class ParameterFlagTests(unittest.TestCase):
    def test_denies_a_zsh_parameter_flag_for_claude_code(self):
        for command, flag in FLAG_TRAPS.items():
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command, host="claude")
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn(f"flag `{flag}`", traps[0].message)
                for alternative in ("`${=list}`", "array literal", "`while read"):
                    self.assertIn(alternative, traps[0].message)

    def test_gives_no_flag_finding_for_other_hosts_or_literal_text(self):
        for command in FLAG_TRAPS:
            for host in (None, "codex"):
                with self.subTest(command=command, host=host):
                    self.assertEqual(zsh_traps.zsh_traps(command, host=host), [])
        for command in FLAG_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command, host="claude"), [])

    def test_hook_denies_a_parameter_flag_before_the_claude_code_check(self):
        # A PreToolUse deny reaches the agent before the built-in check runs,
        # so the agent reads this reason, not the message about `rm`.
        command = "print -l ${(f)\"$(printf 'a\\nb')\"}"
        result = run_hook(command, host="claude")

        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "deny")
        self.assertIn("`${=list}`", output["permissionDecisionReason"])
        self.assertEqual(run_hook(command, host="codex").stdout, "")


class ModifierTests(unittest.TestCase):
    def test_warns_about_a_letter_after_an_unbraced_variable(self):
        for command, text in MODIFIER_TRAPS.items():
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [False], traps)
                name, letter = text[1:].split(":")
                self.assertIn(f"`{text}`", traps[0].message)
                self.assertIn(f"`${{{name}}}:{letter}`", traps[0].message)

    def test_gives_no_modifier_finding_for_braced_or_literal_text(self):
        for command in MODIFIER_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_modifier_cases_change_the_value_in_zsh(self):
        # The braced fix keeps the value; the unbraced form changes it.
        with tempfile.TemporaryDirectory() as temp_dir:
            for command in (
                "C=abc; echo $C:AGENTS.md",
                'C=abc; echo "$C:AGENTS.md"',
                "C=a/b.c; echo $C:h $C:t $C:r",
            ):
                with self.subTest(command=command):
                    braced = command.replace("$C:", "${C}:")
                    self.assertNotEqual(
                        run_zsh(command, temp_dir).stdout,
                        run_zsh(braced, temp_dir).stdout,
                    )


if __name__ == "__main__":
    unittest.main()
