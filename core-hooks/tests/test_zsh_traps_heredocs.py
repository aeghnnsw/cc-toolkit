"""Heredoc bodies: the line where zsh ends a body, and the text after a heredoc
operator line that the check cannot read, also in the input code of zsh."""

import ast
import sys
import tempfile
import unittest
from pathlib import Path

from zsh_traps_support import SCRIPT, ZSH, run_zsh, zsh_traps

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import command_wrappers, heredoc_lexer
finally:
    sys.path.pop(0)


# zsh runs `echo ==x` in each command, because it ends each heredoc body
# at another line than a bash reading or a blank-tolerant reading (#872).
HEREDOC_END_TRAPS = [
    # zsh removes the leading tabs of the first line of a joined line only.
    "cat <<-A\n\t\\\n\tA\ncat <<B\nA\necho ==x\nB\n",
    # zsh ends the body of `<<B` only at a line that is exactly `B`.
    "cat <<A\n$(cat <<B\n B\n)\nB\necho ==x)\nA\n",
    "cat <<A\n$(cat <<B\n\tB\n)\nB\necho ==x)\nA\n",
    "cat <<A\n$(cat <<B\nB \n)\nB\necho ==x)\nA\n",
    # The `)` after a heredoc ends the substitution.
    "echo $(cat <<'EOF'\nmsg\nEOF\n) && echo ==x",
    "cat <(cat <<'EOF'\nmsg\nEOF\n) && echo ==x",
]

# The hook cannot tell which lines zsh reads as code, because a heredoc
# operator line holds a part that it cannot read, or because a later line
# is the end word of a substitution's heredoc again. A quote in a body can
# hide the later lines (#890). zsh runs `echo ==x`, so the hook denies each
# command whose unread text holds an `=` (#872).
UNREAD_TRAPS = [
    "cat <<A ${x:-<<}\nit's\nA\necho ==x # '",
    "cat <<$(echo A)\n'\n$(echo A)\necho ==x # '",
    "cat <<A \"x\ny\"\nit\"s\nA\necho ==x # \"",
    "x=$(cat <<A; echo $[1<<2]\nit's\nA\n); echo ==x",
    "x=$(cat <<A; echo $${HOME}\nit's\nA\n); echo ==x",
    "echo $(cat <<A ${x:-<<}\nit's\nA\n) ; echo ==x",
    "cat <(cat <<A ${x:-<<}\n(\nA\n) ; echo ==x",
    "echo \"$(cat <<A ${x:-<<}\nit's\nA\n)\" ; echo ==x # '",
    "echo \"$(cat <<A\na\nA\ncat <<B ${x:-<<}\n(\nB\n)\" ; echo ==x",
    "echo $(cat <<A $$'x'\nit's\nA\n) ; echo ==x # '",
    "echo $(cat <<A; echo \"x\ny\"\nit's\nA\n) ; echo ==x # '",
    "echo $(cat <<'EOF'\nmsg\nEOF\n)\nEOF\necho ==x",
    "echo $(cat <<-'EOF'\nmsg\n\tEOF\n)\n\tEOF\necho ==x",
]
# zsh reads the body of a heredoc in `"$(...)"` that the split cannot read,
# so a quote in a later body does not hide a later line, also in a subshell
# (#916).
ISSUE_916_FIRST = "git commit -m \"$(cat <<'EOF'\nfix: shift with $[1<<2]\nEOF\n)\""
# Without an `=` in the unread text, nothing can start an `=word`.
UNREAD_SAFE = [
    ISSUE_916_FIRST,
    ISSUE_916_FIRST + "\ncat <<'X'\nhello\nX\necho ok",
    "(\n" + ISSUE_916_FIRST + "\ncat <<'X'\nhello\nX\necho ok\n)",
    "echo $(cat <<A; echo $[1<<2]\nit's\nA\n); echo x",
    "cat <<A ${x:-<<}\nit's\nA\necho hi # '",
    # zsh reads the lines of a body in `"$(...)"` as body lines, and the
    # line after an operator line with a `(` that stays open.
    "echo \"$(cat <<'EOF'\nfix: shift with $[1<<2]\na=b\nEOF\n)\"",
    "cat <<A; (true\n); a=b\nA\n)",
]
# zsh reads a `((` whose inner `(` does not close with `))` as two
# subshells, and runs the heredoc in them and the line after it (#934).
ISSUE_934_TRAPS = [
    "((cat <<'X'\nit's\nX\n) ); echo =ls # '",
    "echo $((cat <<'X'\nit's\nX\n) ); echo =ls # '",
    "((echo ' (x)) ' ; cat <<'X' ) )\nit's\nX\necho =ls # '",
    # A shift on the next line of open arithmetic is no heredoc operator.
    "(( 1 +\n2 <<X ))\necho =ls\nX",
    # zsh starts a quote at `\"` in `${...}`; the quotes of `${a:-'}'}`.
    "((${a:-\\\"} <<'X')) ; : \"} )\" # '\nit's\nX\necho =ls # '",
    "((echo ${a:-'}'} ; cat <<'X' ) )\nit's\nX\necho =ls # '",
]
ISSUE_934_SAFE = [
    "((x = 1 << 2)); echo ok",
    "((x = 1 <<\n2)); echo ok",
    "((cat <<'X'\nit's\nX\n) ); echo ok # '",
    "((cat <<'X'\nhello\nX\n) ); echo ok # '",
    "while (( n > 0 &&\n  m > 0 )); do\n  n=$((n - 1))\ndone\ncat <<'EOF'\nit's done\nEOF",
]


def heredoc_commands():
    """Return each string literal of the zsh trap test files and their support
    module that opens a heredoc: the commands of the lists and of the tests."""
    folder = Path(__file__).parent
    paths = [folder / "zsh_traps_support.py", *sorted(folder.glob("test_zsh_traps_*.py"))]
    return [
        node.value for path in paths
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        and "<<" in node.value.replace("<<<", "")
    ]


class HeredocTrapTests(unittest.TestCase):
    def test_only_the_zsh_body_is_shell_code(self):
        command = ".venv/bin/python - <<'PY'\nif x == y: pass\nPY\nzsh <<'SH'\necho {}\nSH"
        self.assertEqual(zsh_traps.zsh_traps(command.format("ok")), [])
        traps = zsh_traps.zsh_traps(command.format("=missing"))
        self.assertEqual([trap.blocks for trap in traps], [True])
        self.assertIn("`=missing`", traps[0].message)

    def test_denies_an_equals_word_after_a_heredoc_body_where_zsh_ends_it(self):
        for command in HEREDOC_END_TRAPS:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("`==x` starts with `=`", traps[0].message)
                if ZSH:
                    with tempfile.TemporaryDirectory() as temp_dir:
                        result = run_zsh(command, temp_dir)
                    self.assertIn("=x not found", result.stderr)

    def test_denies_text_that_it_cannot_read_when_it_holds_an_equals(self):
        for command in UNREAD_TRAPS:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("cannot tell which lines zsh reads as code", traps[0].message)
                if ZSH:
                    with tempfile.TemporaryDirectory() as temp_dir:
                        result = run_zsh(command, temp_dir)
                    self.assertIn("=x not found", result.stderr)
        for command in UNREAD_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])

    def test_denies_an_equals_word_after_a_body_that_the_split_cannot_read(self):
        later = "\ncat <<'X'\nit's\nX\necho =ls # '"
        for command in (
            ISSUE_916_FIRST + later,
            "(\n" + ISSUE_916_FIRST + later + "\n)",
            # Neither heredoc scan reads the last operator line (#915).
            ISSUE_916_FIRST.replace("'EOF'", "EOF") + later + "\n" + "cat <<A ${x:-<<}\nit's\nA\necho hi # '",
        ):
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn("`=ls`", traps[0].message)
                if ZSH:
                    with tempfile.TemporaryDirectory() as temp_dir:
                        result = run_zsh(command.replace("git commit -m", "echo", 1), temp_dir)
                    self.assertIn("/ls\n", result.stdout)

    def test_denies_an_equals_word_after_a_heredoc_in_two_subshells(self):
        for command in ISSUE_934_TRAPS:
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                if ZSH:
                    with tempfile.TemporaryDirectory() as temp_dir:
                        result = run_zsh(command, temp_dir)
                    self.assertIn("/ls\n", result.stdout)
        for command in ISSUE_934_SAFE:
            with self.subTest(command=command):
                self.assertEqual(zsh_traps.zsh_traps(command), [])

    def test_substitution_end_skips_the_heredoc_lines_of_the_zsh_split(self):
        # The search for the `)` of a substitution blanks heredoc bodies; it
        # keeps the code lines that the zsh split keeps (#872).
        for command in heredoc_commands():
            with self.subTest(command=command):
                code, _, _ = heredoc_lexer.split_heredoc_bodies(
                    command, zsh_traps._zsh_body_end
                )
                blanked = zsh_traps._blank_heredoc_bodies(command)
                if blanked is None:
                    # The split stops at an operator that it cannot read.
                    self.assertIn(
                        command, UNREAD_TRAPS + UNREAD_SAFE + ISSUE_934_TRAPS + ISSUE_934_SAFE
                    )
                    continue
                kept = blanked.split("\n")
                self.assertEqual(len(blanked), len(command))
                self.assertEqual(
                    [line for line in kept if line.strip()],
                    [line for line in code.split("\n") if line.strip()],
                )

    def test_denies_input_code_that_it_cannot_read_when_the_code_holds_an_equals_sign(self):
        deep = "echo ==q9"
        for level in range(command_wrappers.MAX_NESTED_SHELL_DEPTH + 1):
            deep = f"zsh <<'E{level}'\n{deep}\nE{level}"
        unread = "zsh <<'OUTER'\n" + UNREAD_TRAPS[0] + "\nOUTER"
        for command, text in ((deep, "levels deep"), (unread, "cannot tell which lines")):
            with self.subTest(command=command):
                traps = zsh_traps.zsh_traps(command)
                self.assertEqual([trap.blocks for trap in traps], [True], traps)
                self.assertIn(text, traps[0].message)
        # Without an `=` in the unread code, no word can start with `=`.
        self.assertEqual(zsh_traps.zsh_traps(deep.replace("==q9", "q9")), [])
        if ZSH:
            with tempfile.TemporaryDirectory() as temp_dir:
                self.assertIn("=q9 not found", run_zsh(deep, temp_dir).stderr)
                self.assertIn("=x not found", run_zsh(unread, temp_dir).stderr)


if __name__ == "__main__":
    unittest.main()
