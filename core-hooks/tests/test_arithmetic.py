"""Safety guard tests of a `((` that bash and zsh read as arithmetic or as
two subshells (`arithmetic`)."""

import unittest

from safety_guard_support import ENV_REASON, SafetyGuardTestCase


# bash and zsh read `((` as arithmetic only when its inner `(` closes with
# `))`, else as two subshells, which can hold a heredoc. zsh finds that `)`
# with quotes read as text, and bash with quotes read as quotes. In each
# command, a shell runs the last command (#934).
ISSUE_934_BODY = "((cat <<'X'\nit's\nX\n"
ISSUE_934_BLOCKED = (
    (ISSUE_934_BODY + ") ); rm -rf / # '", "root directory"),
    (ISSUE_934_BODY + ") ); env # '", ENV_REASON),
    (ISSUE_934_BODY + ") )\nrm -rf / # '", "root directory"),
    (ISSUE_934_BODY + ")\n); rm -rf / # '", "root directory"),
    ("echo $" + ISSUE_934_BODY + ") ); rm -rf / # '", "root directory"),
    # Both shells end the inner `(` at `x)`, not at the first `))`.
    ("((echo ' (x)) ' ; cat <<'X' ) )\nit's\nX\nrm -rf / # '", "root directory"),
    # bash ends the inner `(` after the quote, and zsh at its first `)`.
    ("((echo '))' ; cat <<'X' ) )\nit's\nX\nrm -rf / # '", "root directory"),
    # A shift on the next line of open arithmetic is no heredoc operator.
    ("(( 1 +\n2 <<X ))\nrm -rf /\nX", "root directory"),
    # zsh starts a quote at `\"` in `${...}`, reads a comment in `$(...)`,
    # and reads quotes in a nested `$((` as text.
    ("((${a:-\\\"}) <<X ; : \"} )) # \"\nrm -rf /\nX", "root directory"),
    ("((${a:-\\\"} <<'X')) ; : \"} )\" # '\nit's\nX\nrm -rf / # '", "root directory"),
    ("(( $(: # ) )) <<X\nrm -rf /\nX\n) ))", "root directory"),
    ("(( $(( ' )) ) ; cat <<X ; ( ( ( : \\' ))))\nit's\nX\nrm -rf / # '", "root directory"),
)
ISSUE_934_ALLOWED = (
    "((x = 1 << 2)); echo ok",
    "((x = 1 <<\n2)); echo ok",
    ISSUE_934_BODY + ") ); echo ok # '",
    "((cat <<'X'\nhello\nX\n) ); echo ok # '",
    "n=$(( ${#a[@]} - 1 ))\necho \"$n\"",
    "for (( i = 0; i < 3; i++ )); do\n  echo \"$i\"\ndone",
    "echo $(( $(wc -l < a.txt) + 1 ))\necho done",
    "((cd /tmp && ls) )\necho ok",
    # The shells read the bodies after the line where a `((` closes.
    "if (( a > 0 &&\n      b > 0 )); then\n  cat <<'EOF'\nit's fine\nEOF\nfi",
    "while (( n > 0 &&\n  m > 0 )); do\n  n=$((n - 1))\ndone\ncat <<'EOF'\nit's done\nEOF",
    "echo $(( $(echo 3) * 2 )) && cat <<EOF\nit's $((1+1))\nEOF",
)


class DoubleParenTests(SafetyGuardTestCase):
    # --- #934: a `((` that bash and zsh read as two subshells ---

    def test_reads_a_heredoc_in_a_double_paren_that_the_shells_read_as_subshells(self):
        for command, reason in ISSUE_934_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr)
        for command in ISSUE_934_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
