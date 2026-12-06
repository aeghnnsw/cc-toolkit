"""The `=word` trap: an unquoted word `=name` that zsh expands, the `~` flag
that turns on GLOB_SUBST, and the corrected command with a backslash before
each such `=`."""

import difflib
import tempfile
import time
import unittest
from unittest import mock

from zsh_traps_support import EQUALS_SAFE, ZSH, run_zsh, zsh_traps


# Each command has an unquoted word `=name` that names no command, so zsh
# stops the command line; the value is the word that the denial names.
EQUALS_TRAPS = {
    "echo =====": "=====",
    "echo ok; echo ===": "===",
    '[ "a" == "a" ]': "==",
    "test a ==b": "==b",
    "SEP=====; echo $SEP": "====",
    "export SEP=====": "====",
    "cat <<< ===": "===",
    "cat <<'EOF'\nbody\nEOF\necho ====": "====",
    "if [[ -n x ]]; then echo ====; fi": "====",
    "n=$(echo ====)": "====",
    "echo \"$(cat <<'EOF'\n1) a list item\nEOF\n)\"; echo ====": "====",
    'echo "$(echo ====)"': "====",
    # Array elements, the value after `[key]=`, and parts after a `:`.
    "x=(=a b)": "=a",
    "a=(==x b)": "==x",
    "a=(b ==q9)": "==q9",
    "local -a q=(==q9)": "==q9",
    "typeset -A h=([k]=v [j]==q9)": "=q9",
    "a=([k]=v ==q9)": "==q9",
    'a=(""=q9 b)': "=q9",
    "a=($(echo ==q9))": "==q9",
    "a=(x:=q9)": "=q9",
    "a=({=q9,b})": "=q9",
    # Parts before the `=` that can expand to nothing.
    "echo ''==a": "==a",
    'echo ""==y': "==y",
    "echo $''==q9": "==q9",
    "x=; echo $x==q9": "==q9",
    'x=; echo "$x"==q9': "==q9",
    "echo $(true)==q9": "==q9",
    "echo `true`==q9": "==q9",
    'echo x >""=q9': "=q9",
    'for x in ""==q9; do :; done': "==q9",
    'case ""==q9 in *) echo m;; esac': "==q9",
    # Brace expansion.
    "echo {=a,b}": "=a",
    "echo {,=q9}": "=q9",
    "echo {a,}=q9": "=q9",
    "echo {{=q9,b},c}": "=q9",
    # Operands of a `[[ ... ]]` test.
    "[[ ==a == x ]]": "==a",
    "[[ x == ==q9 ]]": "==q9",
    "[[ -n == ]]": "==",
    "[[ == ]]": "==",
    "[[ x =~ =q9 ]]": "=q9",
    "[[ a != =q9 ]]": "=q9",
    "[[ a < =q9 ]]": "=q9",
    "[[ ! ==q9 ]]": "==q9",
    "[[ a == a && ==q9 ]]": "==q9",
    '[[ a == "]]" ]] || echo ==': "==",
    # Default words and assignment values.
    "echo ${x:-==}": "==",
    "echo a${x:-==q9}": "==q9",
    "y=${x:-==q9}": "==q9",
    "echo ${x:-${y:-==q9}}": "==q9",
    "echo ${:-==q9}": "==q9",
    'echo ""\\\n==q9': "==q9",
    "cat <<< ${x:-==q9}": "==q9",
    "x=a:=q9": "=q9",
    "export P=/bin:=q9": "=q9",
    "x=:=q9": "=q9",
    # Subshells that start with `((`, and substitutions in arithmetic.
    "((echo a) ; echo ==); echo after": "==",
    "echo $((echo a) ; echo ==)": "==",
    "x=$(( $(echo ==q9) ))": "==q9",
    "(( $(echo ==q9) + 1 ))": "==q9",
    # A `)` that ends a `case` pattern in a substitution.
    'echo "$(case x in a) echo hi;; esac; echo ==)"': "==",
    # Redirections, prefixes, declarations, and other command forms.
    ">! out x==y": "=y",
    ">>! out x==q9": "=q9",
    # `&>!` also sends the "not found" message of zsh to the file.
    "&>! out x==q9": "=q9",
    "private X==nosuchcmd": "=nosuchcmd",
    "nocorrect x==q9": "=q9",
    "builtin local x==q9": "=q9",
    "noglob typeset x==q9": "=q9",
    "time y==q9 true": "=q9",
    "time x==q9 | cat": "=q9",
    "time x==q9 >out": "=q9",
    "for x (==q9) echo $x": "==q9",
    "function f { echo ==q9 }; f": "==q9",
    "repeat 1 echo ==q9": "==q9",
    "repeat =q9 true": "=q9",
    "echo x > {=q9,b}": "=q9",
    "case ==q9 in (x) echo m;; esac": "==q9",
    "case x in a|=q9) echo m;; esac": "=q9",
    # Assignment parts after a quoted or escaped `:`, an empty array
    # element, and substitutions or names inside `${ }`.
    'x="a:"=q9': "=q9",
    "x='a:'=q9": "=q9",
    "x=a\\:=q9": "=q9",
    "x=(); echo $x[1]==q9": "==q9",
    "echo ${${x}:-==q9}": "==q9",
    "echo ${x:-$(echo ==q9)}": "==q9",
    # A name with a `/` names a file, which is no command here.
    "printf =missing/path": "=missing/path",
    "echo =~/x": "=~/x",
    "echo =./nosuch": "=./nosuch",
    # A substitution in the body of a heredoc with an unquoted end word.
    # Quotes are text in a body, and an escaped backslash escapes no `$`.
    "cat <<EOF\n$(echo ==q9)\nEOF": "==q9",
    "cat <<-EOF\n\t$(echo ==q9)\n\tEOF": "==q9",
    "cat <<EOF\n`echo ==q9`\nEOF": "==q9",
    "cat <<EOF\n'$(echo ==q9)'\nEOF": "==q9",
    "cat <<EOF\n${x:-'$(echo ==q9)'}\nEOF": "==q9",
    "cat <<EOF\n$(( $(echo ==q9 | wc -c) ))\nEOF": "==q9",
    "cat <<EOF\n\\\\$(echo ==q9)\nEOF": "==q9",
    "cat <<EOF\n$(echo =\\\n=q9)\nEOF": "==q9",
    "x=$(cat <<EOF\n$(echo ==q9)\nEOF\n)": "==q9",
    "echo \"$(cat <<EOF\n$(echo ==q9)\nEOF\n)\"": "==q9",
    "cat <<'A' <<B\n$(echo ==q8)\nA\n$(echo ==q9)\nB": "==q9",
    "cat <<EOF\nx\\\\\n$(echo ==q9)\nEOF": "==q9",
    "cat <<EOF\n$(( '$(echo ==q9 | wc -c)' ))\nEOF": "==q9",
    # zsh ends a body only at the exact end word, and joins a line that
    # ends in a backslash with the next line.
    "cat <<EOF\n EOF\ncat <<'Y'\n$(echo ==q9)\nY\nEOF": "==q9",
    "cat <<EOF\nx\\\nEOF\ncat <<'Y'\n$(echo ==q9)\nY\nEOF": "==q9",
}

# zsh replaces each word with the path of `sh`; the hook denies it, with
# no corrected command.
EQUALS_FOUND = ["echo =sh", "echo =/bin/sh"]

# Each denied command and its corrected command, which has a backslash
# before the `=` of each word that names no command.
CORRECTED_COMMANDS = {
    "echo =====; ls": "echo \\=====; ls",
    "echo ===== | cat; echo === =missing_command_361": "echo \\===== | cat; echo \\=== \\=missing_command_361",
    'echo ""==y {=a,b} ${x:-==}': 'echo ""\\==y {\\=a,b} ${x:-\\==}',
    "x=(=a b); y=a:=q9; [[ ==a == x ]]": "x=(\\=a b); y=a:\\=q9; [[ \\==a == x ]]",
    "SEP=====; a[1]==x; export B===": "SEP=\\====; a[1]=\\=x; export B=\\==",
    "cat <<< === > =out": "cat <<< \\=== > \\=out",
    "x=`echo ==a` y=$(echo \"$(echo ==b)\")": "x=`echo \\==a` y=$(echo \"$(echo \\==b)\")",
    "echo ==$HOME'=='": "echo \\==$HOME'=='",
}

# Denied commands that get no corrected command. The analysis can read a
# heredoc body or end word as code, and a backslash there changes the command.
# A word that names a command, such as `=sh`, can be meant as its path.
UNCORRECTED_COMMANDS = [
    "cat <<'EOF'\n====\nEOF\necho ====",
    "cat <<=EOF\nhi $HOME\n=EOF\necho ==a",
    "echo =sh ====",
]

# After `x='==q9'`, the `~` flag of each expansion turns on GLOB_SUBST, so
# zsh replaces the value `==q9` and stops there. The value is the expansion
# that the denial names.
GLOB_SUBST_TRAPS = {
    "echo ${~x}": "${~x}",
    "echo $~x": "$~x",
    "echo ${(L)~x} ${^~x} ${=~x}": "${(L)~x}",
    "echo ${~~~x}": "${~~~x}",
    "echo $~x[1,4]": "$~x[1,4]",
    'set -- "$x"; echo $~1': "$~1",
    "echo ${${~x}:-a}": "${${~x}:-a}",
    "echo ${~${x}}": "${~${x}}",
    "echo ${u:-${~x}}": "${~x}",
    "echo ${u:-$~x}": "$~x",
    "y=; echo $y${~x}": "${~x}",
    'echo ""${~x}': "${~x}",
    "echo ${~x}a": "${~x}",
    "y=${~x}": "${~x}",
    "y=a:${~x}": "${~x}",
    "a=(${~x})": "${~x}",
    "echo hi >${~x}": "${~x}",
    "cat <<< ${~x}": "${~x}",
    "[[ ${~x} == a ]]": "${~x}",
    "case a in ${~x}) ;; esac": "${~x}",
    "for i in ${~x}; do :; done": "${~x}",
    "echo {${~x},b}": "${~x}",
    "echo $(echo ${~x})": "${~x}",
    "eval 'echo ${~x}'": "${~x}",
    "echo $=~x $^~x $~^x $~=x": "$=~x",
    "echo ${(s:):)~x}": "${(s:):)~x}",
    "echo ${(s(:))~x}": "${(s(:))~x}",
    "echo ${(@)~x}": "${(@)~x}",
    "echo ${:-${~x}}": "${~x}",
    # zsh removes a backslash-newline first.
    "echo $\\\n~x": "$\\\n~x",
    'echo ""\\\n${~x}': "${~x}",
    "eval 'echo $\\\n~x'": "$\\\n~x",
}
# Expansions that zsh does not replace after `x='==q9'`.
GLOB_SUBST_SAFE = [
    'echo "${~x}" a${~x} ${x} $x',
    "echo ${~~x} $~~x ${(~)x} $~{x}",
    "echo '${~x}' \\${~x}",
    'echo "${u:-${~x}}"',
    "eval 'echo \"${~x}\"'",
    "cat <<EOF\n${~x}\nEOF",
    "echo ${(j:)~:)x} $#~x $+~x",
]


class EqualsWordTests(unittest.TestCase):
    def test_denies_an_equals_word_that_names_no_command(self):
        for command, word in EQUALS_TRAPS.items():
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn(f"`{word}` starts with `=`", traps[0].message)
                self.assertIn(f"`'{word}'`", traps[0].message)

    def test_denies_an_equals_word_that_names_a_command(self):
        for command in EQUALS_FOUND:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                word = command.split()[-1]
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn(f"`{word}` starts with `=`", traps[0].message)
                self.assertIn(f"path of the command `{word[1:]}`", traps[0].message)
                self.assertIn(f"`$(command -v {word[1:]})`", traps[0].message)
                self.assertIsNone(zsh_traps.corrected_command(command))

    def test_reads_many_brace_alternatives_quickly(self):
        # Brace expansion doubles the words for each `{,}`; the check must
        # not do the same.
        command = "echo " + "{,}" * 40 + "=q9"
        started = time.monotonic()
        traps = zsh_traps.zsh_traps(command)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual([trap.blocks for trap in traps], [True], traps)

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_equals_cases_match_zsh(self):
        # zsh expands an `=` word when the command runs differently with the
        # EQUALS option on, its default, and off.
        cases = [(command, True) for command in EQUALS_TRAPS]
        cases += [(command, False) for command in EQUALS_SAFE + EQUALS_FOUND]
        with tempfile.TemporaryDirectory() as temp_dir:
            for command, fails in cases:
                with self.subTest(command=command):
                    result = run_zsh(command, temp_dir)
                    unexpanded = run_zsh(command, temp_dir, equals=False)
                    self.assertEqual(
                        " not found" in result.stderr, fails and "&>" not in command,
                        result.stderr,
                    )
                    self.assertNotIn(" not found", unexpanded.stderr)
                    runs = [(run.returncode, run.stdout, run.stderr) for run in (result, unexpanded)]
                    expands = command in EQUALS_TRAPS or command in EQUALS_FOUND
                    self.assertEqual(runs[0] != runs[1], expands, runs)


class GlobSubstTests(unittest.TestCase):
    def test_denies_an_expansion_that_turns_on_glob_subst(self):
        for command, word in GLOB_SUBST_TRAPS.items():
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn(f"`{word}`", traps[0].message)
                self.assertIn("a value that starts with `=`", traps[0].message)
                self.assertIsNone(zsh_traps.corrected_command(command))
        for command in GLOB_SUBST_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                for command in [*GLOB_SUBST_TRAPS, *GLOB_SUBST_SAFE]:
                    with self.subTest(command=command, shell="zsh"):
                        result = run_zsh(f"x='==q9'; {command}", temp_dir)
                        self.assertEqual(
                            " not found" in result.stderr,
                            command in GLOB_SUBST_TRAPS, result.stderr,
                        )


class CorrectedCommandTests(unittest.TestCase):
    def test_corrects_each_equals_word_that_names_no_command(self):
        for command, expected in CORRECTED_COMMANDS.items():
            with self.subTest(command=command):
                self.assertTrue(any(trap.blocks for trap in zsh_traps.zsh_traps(command)))
                self.assertEqual(zsh_traps.corrected_command(command), expected)

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_corrected_commands_only_add_backslashes_and_run_in_zsh(self):
        commands = [*EQUALS_TRAPS, *CORRECTED_COMMANDS]
        with tempfile.TemporaryDirectory() as temp_dir:
            for command in commands:
                corrected = zsh_traps.corrected_command(command)
                if zsh_traps.HEREDOC_RE.search(command):  # a heredoc gets no corrected command
                    self.assertIsNone(corrected, command)
                    continue
                with self.subTest(command=command):
                    changes = difflib.SequenceMatcher(None, command, corrected).get_opcodes()
                    added = [corrected[j1:j2] for tag, _, _, j1, j2 in changes if tag != "equal"]
                    self.assertTrue(
                        all(tag in ("equal", "insert") for tag, *_ in changes), changes
                    )
                    self.assertEqual(set("".join(added)), {"\\"}, added)
                    self.assertFalse(
                        any(trap.blocks for trap in zsh_traps.zsh_traps(corrected))
                    )
                    result = run_zsh(corrected, temp_dir)
                    self.assertNotIn(" not found", result.stderr)

    def test_gives_no_corrected_command_that_could_be_wrong(self):
        limit = zsh_traps.MAX_CORRECTED_LENGTH
        at_limit = "echo =====" + " x" * ((limit - len("echo =====")) // 2)
        at_limit += " " * (limit - len(at_limit))
        self.assertIsNotNone(zsh_traps.corrected_command(at_limit))
        cases = [(at_limit + "x", None), ("echo ${(f)x} =====", "claude")]
        cases += [(command, None) for command in UNCORRECTED_COMMANDS]
        for command, host in cases:
            with self.subTest(command=command[:40], host=host):
                traps = zsh_traps.zsh_traps(command, host=host)
                self.assertTrue(any(trap.blocks for trap in traps), traps)
                self.assertIsNone(zsh_traps.corrected_command(command, host=host))
        # A flag blocks only in Claude Code, so other hosts get the correction.
        self.assertEqual(
            zsh_traps.corrected_command("echo ${(f)x} =====", host="codex"),
            "echo ${(f)x} \\=====",
        )
        self.assertIsNone(zsh_traps.corrected_command("echo =sh"))

    def test_denial_stays_when_the_correction_fails(self):
        traps = zsh_traps.zsh_traps("echo =====")
        with mock.patch.object(zsh_traps, "corrected_command", side_effect=ValueError):
            message = zsh_traps._trap_message(traps, "echo =====", None, None)
        self.assertEqual(message, traps[0].message)


if __name__ == "__main__":
    unittest.main()
