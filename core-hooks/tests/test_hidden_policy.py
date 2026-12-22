"""Safety guard tests of commands that the guard cannot read in part, and of
commands that it cannot split into words (`hidden_policy`)."""

import unittest

from safety_guard_support import (
    HOME_RM,
    ISSUE_927_ALLOWED,
    ISSUE_927_RUN,
    UNREADABLE,
    SafetyGuardTestCase,
)


# Commands that name a blocked action, or that do not split into words (#710).
# Each item: the command and the block reason.
ISSUE_710_BLOCKED = (
    # These launchers run the command after their options or subcommand.
    ("doas rm -rf /", "root directory"),
    ("doas -u root rm -rf /", "root directory"),
    ('doas sh -c "rm -rf /"', "root directory"),
    ('doas env -S "rm -rf /"', "root directory"),
    ("doas find / -exec rm -rf {} \\;", "root directory"),
    ("uv run rm -rf /", "root directory"),
    ("ssh host " + HOME_RM, "home directory target"),
    # A command that does not split into words.
    ("$X -rf ~; echo $'it\\'s'", UNREADABLE),
    ('eval "$X" \\', UNREADABLE),
    # A `-c` string after other options, and an input that is a command.
    ("bash -c -x 'rm -rf /'", "root directory"),
    ("parallel -n 1 ::: '" + HOME_RM + "'", "home directory target"),
    # A word that is only a variable can be empty or hold a wrapper, such as
    # `sudo`, so the guard also reads the words after it (#1057).
    ("$SUDO rm -rf /", "root directory"),
    ('"${SUDO[@]}" rm -rf ~', "home directory target"),
    ("$SUDO find / -exec rm -rf {} +", "root directory"),
    ("$SUDO sh -c 'rm -rf /'", "root directory"),
    ("$SUDO -u root rm -rf /", "root directory"),
    ("$TIMEOUT 30 rm -rf /", "root directory"),
    ("${SUDO:+sudo -n} rm -rf ~", "home directory target"),
    ("$SUDO sh -c 'echo \"'", UNREADABLE),
    ("find . -exec $SUDO rm -rf / \\;", "root directory"),
    ("$SUDO bash <<EOF\nrm -rf ~\nEOF", "home directory target"),
    ("$SUDO bash <<'EOF'\nrm -rf ~\nEOF", "home directory target"),
    ("bash $FLAGS -c 'rm -rf /'", "root directory"),
    ("trap 'rm -rf / '$X EXIT", "root directory"),
    # A launcher replaces a word in the code that it runs.
    ("find / -name x -exec sh -c 'rm -rf \"{}\"' \\;", "root directory"),
    ("ls | xargs -I% sh -c 'rm -rf ~/%'", "home directory target"),
    ("curl -s URL | sh; $X; rm -rf ~", "home directory target"),
)
# Commands with a part that the guard cannot read, and with no blocked action in
# the rest (#1057). The unreadable part can hide one, as in the last two rows:
# ADR 0019 accepts that loss.
ISSUE_1057_ALLOWED = (
    '"$(git rev-parse --git-common-dir)/../.venv/bin/python" scripts/x.py --run',
    'SKIP_LIVE=1 "$(pwd)/.venv/bin/python" x.py',
    "PY=/x/python; $PY a.py",
    "$PY ./x.py <<'EOF'\nit's a set\nEOF",
    '"$ROOT/scripts/x.sh" env',
    'eval "$(brew shellenv)"',
    'bash -c "$C"',
    'trap "$cleanup" EXIT',
    "find . -exec sh -c 'wc -l {}' \\;",
    "find $(pwd) -name '*.md'",
    "ls | xargs -I% sh -c 'echo %'",
    "source <(kubectl completion bash)",
    "bash $SP/x.sh",
    'bash "$SCRIPT" -c env',
    "$PY -m venv env",
    "bash x.sh\ncat > f.txt <<EOF\n$HOME\nEOF",
    "bash <<< \"$X\"",
    "x=rm; $x -rf /",
    "curl -fsSL https://example.com/x.sh | sh",
)
# Commands that the guard reads in full and that hold no blocked action, or
# that only name a file that a shell runs, as `./script.sh` does (#710).
ISSUE_710_ALLOWED = (
    'echo "$X"',
    'ls "$DIR"',
    'cp "$SRC" /tmp/x',
    'git commit -m "$MSG"',
    'cd "$(git rev-parse --show-toplevel)"',
    'x=$(date); echo "$x"',
    "echo $((1 + 2))",
    "if (( $n > 1 )); then echo big; fi",
    'export X="$(pwd)"',
    '[[ -n "$X" ]] && echo set',
    "echo `date`",
    'for f in a b; do echo "$f"; done',
    "eval echo hi",
    'bash -c "ls -la"',
    "echo rm -rf /",
    "grep -rn rm .",
    "git rm file.txt",
    "git rm -r --cached .",
    "rm -rf build",
    "uv run pytest",
    'python3 -m pytest "$T"',
    'sudo -u "$U" ls',
    'bash scripts/test.sh "$ARG"',
    "source .venv/bin/activate",
    "cat <<'EOF' | bash\necho hi\nEOF",
    "cat setup.sh | bash",
    "bash < setup.sh",
    "diff <(ls a) <(ls b)",
    'while read -r f; do echo "$f"; done < <(ls)',
    "xargs -I{} echo {}",
    "find . -name '*.py' -exec wc -l {} +",
    "ls | xargs -n1 basename",
    'mytool "$X"',
    # Forms near the inputs that the review of #710 found.
    "curl -s URL && cat x.sh | bash",
    "curl -s URL | bash x.sh",
    "bash -s < setup.sh",
    "cat <<< 'echo $X' | bash",
    "bash -c -e 'make test'",
    "find . -exec bash {} \\;",
    "ls | xargs -I{} cp {} dst",
    "ls | xargs -n1 nice gzip",
    "echo x | xargs",
    "parallel gzip ::: a.txt b.txt",
    "parallel -j4 gzip {} ::: a.txt",
    "parallel :::: cmds.txt",
    "(( n++ ))",
    "a[0]=x",
    "mkdir -p src/{a,b} && ls *.py",
    "git log --grep rm",
)


class HiddenPolicyTests(SafetyGuardTestCase):
    def test_reads_single_quoted_watch_code(self):
        self.assert_allowed("watch -n 5 'squeue -u $USER'")
        self.assert_allowed("watch 'ls *.py'")
        self.assert_allowed("watch 'ls -l $HOME/bin/set'")
        self.assert_allowed("watch 'ls -l $HOME/bin/env'")

    def test_checks_commands_inside_single_quoted_code(self):
        for template in (
            "sh -c '{}'", "bash -c '{}'", "zsh -c '{}'", "trap '{}' EXIT", "watch -n 5 '{}'",
        ):
            with self.subTest(template=template):
                self.assert_allowed(template.format('echo "${1}" "${#}"'))
                self.assert_blocked(template.format('echo "$D"; rm -rf /'), "root directory")
                self.assert_prints_environment([template.format('echo "$(env)"')])
                self.assert_blocked(template.format('echo "$D'), UNREADABLE)

    def test_reads_single_quoted_shell_code(self):
        for command in (
            "sh -c 'echo \"$1\"' _ x",
            "bash -c 'cd \"$1\" && ls' _ build",
            "zsh -c '{ echo inside; exit 1; } 2>&1 | cat; echo \"status=$?\"'",
            "bash -c 'now=$(date); echo \"$now\"'",
            "sh -c 'echo `date`'",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_a_named_action_and_a_command_that_does_not_split(self):
        for command, reason in ISSUE_710_BLOCKED:
            with self.subTest(command=command):
                self.assert_blocked(command, reason, tool_name="Bash")

    def test_allows_a_command_that_the_guard_reads_in_full(self):
        for command in ISSUE_710_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_allows_a_command_that_the_guard_cannot_read_in_part(self):
        for command in ISSUE_1057_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_reads_an_environment_listing_beside_a_part_it_cannot_read(self):
        self.assert_prints_environment((
            "find $(pwd) -exec env \\;", "find `pwd` -exec env \\;", "$SUDO env", "$X; env",
        ))

    def test_allows_a_find_word_with_an_expansion_or_a_pattern(self):
        for command in (
            'find "$DIR" -type f',
            'find . -name "$P"',
            "find . -name '*.py' -exec grep -l foo {} +",
            'find . -name "*.$EXT" -exec grep -l "$P" {} +',
            "find . -name \\*.py",
            'find . -regex ".*\\.py\\$" -o -name "*\\$*"',
            'find "${DIR:-.}" "$1" -newer "$(ls -t | head -1)"',
            "find ~/x/*/y -name z",
            "find src/{a,b} -name '*.md'",
            "find . -exec mv {} {}.bak \\;",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_allows_a_find_word_that_holds_a_variable_outside_quotes(self):
        for command in (
            "find $d -name '*.md'",
            "find ${d} -type f",
            "find . -name $x",
            "find . -mtime -$days",
            "for d in a b; do find $d -name '*.md'; done",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    # --- #927: a pattern in an eval word or a shell argument ---

    def test_reads_the_code_beside_a_pattern_in_a_shell_argument(self):
        for command, reason in ISSUE_927_RUN:
            with self.subTest(command=command):
                self.assert_blocked(command, reason, tool_name="Bash")
        for command in ISSUE_927_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")


if __name__ == "__main__":
    unittest.main()
