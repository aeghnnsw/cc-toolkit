"""Quoted heredoc data, shell input and data pipelines."""

import unittest

from safety_guard_support import (
    ENV_REASON,
    HIDDEN_CODE,
    HIDDEN_PROGRAM,
    ISSUE_844_ALLOWED,
    ISSUE_844_SHELL_RUNS_BODY,
    SET_UNION,
    UNREADABLE,
    SafetyGuardTestCase,
)


# Two quoted heredocs that write files; the second body holds `$#` in
# backticks (#878).
TWO_HEREDOCS = "cat > a <<'EOF'\n{}\nEOF\ncat > b <<'EOF'\nx = \"`$#`\"\nEOF"
# Commands in which a shell can read a heredoc body or here string beside a
# data pipeline, or in which the guard cannot tell (#844). The guard reads
# each body as code. Each item: the command and the reason.
ISSUE_844_BLOCKED = (
    # The pipeline of the body runs a shell (issue table row 8 and 9).
    ("bash x.sh\nsh <<'EOF'\nenv\nEOF", ENV_REASON),
    ("bash x.sh\nbash -s <<'EOF'\nenv\nEOF", ENV_REASON),
    ("cat <<'EOF' |\nenv\nEOF\nbash", ENV_REASON),
    ("cat <<'EOF' | grep -v x |\nenv\nEOF\nbash", ENV_REASON),
    ("3<<'EOF' bash /dev/fd/3\nenv\nEOF", ENV_REASON),
    ("bash x.sh\ncat <<'EOF' |& sh\nenv\nEOF", ENV_REASON),
    ("bash -s '' cat <<'EOF'\nenv\nEOF", ENV_REASON),
    # The shell reads the file written by the pipeline.
    ("cat <<'EOF' >> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' >| f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' &> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' 1<> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' >&f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("tee f.sh <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cp /dev/stdin f.sh <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' | cp /dev/stdin f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("bash x.sh\ngrep -c x <<< 'env' > f.sh", ENV_REASON),
    # A compound command can give the body to a command outside its
    # pipeline.
    ("{ bash; } <<'EOF'\nenv\nEOF", ENV_REASON),
    ("( bash ) <<'EOF'\nenv\nEOF", ENV_REASON),
    ("while read -r l; do eval \"$l\"; done <<'EOF'\nenv\nEOF", ENV_REASON),
    ("for i in 1\ndo\ncat <<'EOF'\nenv\nEOF\ndone | bash", ENV_REASON),
    ("if true; then cat <<'EOF'\nenv\nEOF\nfi | bash", ENV_REASON),
    ("{ cat <<'EOF'\nenv\nEOF\n} | bash", ENV_REASON),
    ("(cat <<'EOF'\nenv\nEOF\n) | bash", ENV_REASON),
    # A function or `exec` can pass input to a shell.
    ("f() { bash; }\nf <<'EOF'\nenv\nEOF", ENV_REASON),
    ("cat() { bash; }\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("function cat { bash; }\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("exec <<'EOF'\nenv\nEOF\nbash", ENV_REASON),
    ("exec > f.sh\ncat <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("exec 3<<'EOF'\nenv\nEOF\nbash /dev/fd/3", ENV_REASON),
    # The guard cannot place the operator in a pipeline.
    ("bash x.sh; echo '<<< env'", ENV_REASON),
    ("bash x.sh # <<< env", ENV_REASON),
    ("cat ${x:-<<EOF}\nenv\nEOF}\nbash x.sh", ENV_REASON),
    ("cat $[1<<EOF]\nenv\nEOF]\nbash x.sh", ENV_REASON),
    ("cat &<<'EOF' bash\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("bash x.sh\ncat <<'EOF' \"it's\nenv\nEOF", ENV_REASON),
    # A shell of the pipeline reads an expanded body or here string.
    ("cat <<'EOF'\nhi\nEOF\nbash <<EOF\n$X\nEOF", HIDDEN_CODE),
    ("bash x.sh\ncat > f.txt <<EOF\n$HOME\nEOF", HIDDEN_CODE),
    ("bash x.sh\ncat <<EOF | sh\n$X\nEOF", HIDDEN_CODE),
    ("bash x.sh\nsh <<< \"$X\"", HIDDEN_CODE),
)


class DataFormTests(SafetyGuardTestCase):
    QUOTED_BODY = "Run `env` only with a command.\nNever run `rm -rf ~`.\n"

    def test_quoted_body_of_common_data_commands(self):
        body = self.QUOTED_BODY
        commands = (
            f"cat > notes.md <<'EOF'\n{body}EOF",
            f'cat > notes.md <<"EOF"\n{body}EOF\n',
            f"cat > notes.md <<\\EOF\n{body}EOF",
            f"cat <<'EOF' >> notes.md\n{body}EOF",
            f"cd /tmp/work && mkdir -p drafts && cat > drafts/n.md <<'EOF'\n{body}EOF",
            f"git commit -q -F - <<'EOF'\n{body}EOF",
            "git add a.py && git commit -q -F - <<'MSG' && git log --oneline -1\n"
            f"{body}MSG",
            f"cd /tmp/repo; git -C sub commit -F - <<'EOF'\n{body}EOF",
            f"git commit -m \"$(cat <<'EOF'\nFix the guard\n\n{body}EOF\n)\"",
            'gh pr create --title "Fix the guard (#445)" --body '
            f"\"$(cat <<'EOF'\n{body}EOF\n)\"\n",
            f"gh issue comment 445 --body-file - <<'EOF'\n{body}EOF",
            "cd /tmp/repo && gh issue create --title 'A title' --body "
            f"\"$(cat <<'EOF'\n{body}EOF\n  )\"",
            # Python reads the body as its program and runs no backtick (#671).
            f"python3 - <<'PY'\n{body}PY",
            f"python3 <<'PY'\n{body}PY",
            f"python3.12 -BE <<\"PY\"\n{body}PY",
            f"cd /tmp/work && python -I -u - a1 'a 2' <<'PY' > out.txt 2>&1\n{body}PY",
            f"uv run python - <<'PY'\n{body}PY",
            f"uv run --no-project --python '>=3.11' python - <<'PY'\n{body}PY",
            f"uv run -q --with=pyyaml -p 3.12 python3 <<\\PY\n{body}PY",
        )
        for command in commands:
            for tool_name in ("Bash", "exec_command"):
                with self.subTest(command=command, tool_name=tool_name):
                    self.assert_allowed(command, tool_name=tool_name)

    def test_reads_a_quoted_python_body_as_text(self):
        # The replay cases of #671: exit 2 means blocked.
        for command, status in (
            ("python3 - <<'PY'\nx = 'with `env` added'\nPY", 0),
            ("python3 <<'PY'\nx = 1  # `env`\nPY", 0),
            ("uv run python - <<'PY'\nx = 'with `env`'\nPY", 0),
            ("cat <<'EOF'\n# with `env` added\nEOF", 0),
            ("bash -s <<'EOF'\nenv\nEOF", 2),
        ):
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, status, result.stderr)

    def test_quoted_data_between_commands(self):
        for command in (
            ".venv/bin/python -B - <<'PY'\n"
            "c = sqlite3.connect('file:prices.db?mode=ro', uri=True)\n"
            "for row in c:\n    print(row)\nPY",
            'git status\npython3 - <<"PY"\ns = "use `$HOME`"\nPY\ngit diff --stat',
            "cat > notes <<\\END\nExample: `rm -f ~/file`\nEND\n"
            "python3 - <<'PY'\ns = '$(env)'\nPY\ngh issue list",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_each_pipeline_reads_its_own_body(self):
        command = "cat > notes <<'A'; env bash -s <<'B'\n`rm -rf ~`\nA\n{}\nB"
        self.assert_allowed(command.format("echo ok"), tool_name="Bash")
        self.assert_prints_environment([command.format("env")])
        for reader in ("source /dev/stdin", ". /dev/stdin", "eval", "/bin/sh", "cat | bash"):
            with self.subTest(reader=reader):
                script = reader + " <<'B'\nenv\nB"
                self.assert_prints_environment([script])

    def test_shell_readers_after_launchers_and_inside_code_strings(self):
        for reader in ("uv run bash", "ssh host bash", "docker exec -i box sh"):
            self.assert_prints_environment([reader + " <<'E'\necho \"$(env)\"\nE"])
        for reader in ("source ./f.sh demo", ". ./f.sh demo", 'bash -c "source ./f.sh"',
                       'eval "source ./f.sh"'):
            self.assert_prints_environment(["cat > f.sh <<'E'\nenv\nE\n" + reader])

    def test_unrelated_compound_commands_leave_quoted_data_alone(self):
        for word in ("'PY'", '"PY"', "\\PY"):
            command = f"python3 - <<{word}\ns = '`'\nPY\nif true; then bash -c 'echo done'; fi"
            self.assert_allowed(command, tool_name="Bash")
        self.assert_allowed("git commit -m \"$(cat <<'EOF'\n`env`\nEOF\n)\"\nbash script", tool_name="Bash")

    def test_quoted_python_body_in_a_command_list(self):
        python = "python3 - <<'PY'\nx = '$(echo hi'\nPY"
        for command in (
            python,
            "true && " + python,
            "true ; " + python,
            "true 2>&1 && " + python,
            "true && python3 - <<'PY'\nx = '`echo hi'\nPY",
            "true && python3 - <<'PY'\nx = '$(echo hi)'\nPY",
            'S=/tmp/s && cat "$S/build_corpus.py" && python3 - "$S" '
            "<<'PY'\ni = c.find('$(case')\nPY",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_quoted_text_does_not_depend_on_the_program_or_later_lines(self):
        for command in (
            "true > out && python3 - <<'PY'\nx = '$(echo hi'\nPY",
            "true && cat <<'EOF'\n`env`\nEOF",
            "tee notes.md <<'EOF'\n`env`\nEOF",
            "python3 run.py <<'PY'\n`rm -rf ~`\nPY",
            "FOO=1 python3 - <<'PY'\n`env`\nPY",
            "python3 - <<'PY' && git log -1\n`env`\nPY",
            "git commit -F - <<'EOF'\n`env`\nEOF\ngit log -1",
            "git commit -m \"$(cat <<'EOF'\nUse `$X`\nEOF\n)\"\ngit push",
            "cat > f.sh <<'EOF' && git add f.sh\n`env`\nEOF",
            "cat > t.py <<'EOF'\ns = \"`\"\nEOF\n.venv/bin/pytest t.py",
            "cat > b.py <<'EOF'\nos.system(\"`rm -rf ~`\")\nEOF\npython3 b.py",
            "cat <<-'EOF'\n\t`$X`\n\tEOF\nls",
            "cat <<'B' <<'C'\n`$X`\nB\nC",
            "cat <<'EOF'\nEOF)\n`$X`\nEOF\nls",
            f"bash x.sh\ncat > f.py <<'EOF'\n{SET_UNION}\nEOF",
            "/bin/cat <<'EOF'\nenv\nEOF\nbash x.sh",
            "source f.sh\ncat <<'EOF'\nenv\nEOF",
            "python3 - <<'PY'\ns = '`env`'\nPY\nbash -c 'echo ok'\necho $(pwd)",
            "bash <<'SH'\ncat <<'TEXT'\n`env`\nTEXT\nSH",
            "cat > a <<'EOF'\n{}\nEOF\npython3 - <<'EOF'\n`$X`\nEOF",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_shell_input_and_surrounding_commands_still_run(self):
        self.assert_prints_environment((
            "env && python3 - <<'PY'\nx = '$(echo hi'\nPY",
            "bash <<'EOF'\n`env`\nEOF",
            "sh <<'EOF'\necho `env`\nEOF",
            "python3 - <<'PY' | bash\n`env`\nPY",
            "python3 - <<PY\nx = '`env`'\nPY",
            "eval \"$(cat <<'EOF'\n`env`\nEOF\n)\"",
            "cat <<'EOF' | bash\n`env`\nEOF",
            "cat > f.sh <<'EOF' && bash f.sh\n`env`\nEOF",
            "cat > notes.md <<EOF\nUse `env` here.\nEOF",
            "gh pr create --title \"$(env)\" --body \"$(cat <<'EOF'\nok\nEOF\n)\"",
            "git commit -m \"$(cat <<'EOF'\nFix (#445) ) `env`\nEOF\n)\"",
            "git commit -m \"$(cat <<'X' \" <<'EOF'\n\")\"; `env`\nEOF",
            "git commit -m \"`cat <<'X' \" <<'EOF'\n\"`\"; `env`\nEOF",
        ))
        for command in (
            "true && python3 - <<'PY'\nx = '$(echo hi'\nPY\nrm -rf ~",
            "true && python3 - <<'PY' && rm -rf ~\nx = '$(echo hi'\nPY",
            "bash -c \"$(cat <<'EOF'\n`rm -rf ~`\nEOF\n)\"",
        ):
            with self.subTest(command=command):
                self.assert_blocked(command, "home directory target", tool_name="Bash")

    # --- #731: a quoted heredoc body of an allowed form, then more lines ---

    def test_reads_a_quoted_form_body_as_data_when_a_command_follows(self):
        commands = (
            # The smallest case of #731.
            "cat <<'EOF'\na=\"`\"\nEOF\nsed -n 1,2p x",
            "python3 - <<'EOF'\ns = \"`\"\nEOF\nsed -n 1,2p x",
            # A body that gave the hidden program reason.
            "python3 -I - <<'PYEOF'\ns = \"use `$HOME` here\"\nPYEOF\n"
            "mkdir -p a && cd a && python3 t.py",
            "mkdir -p \"$TMPDIR/probe\" && cat > \"$TMPDIR/probe/p.py\" <<'EOF'\n"
            "x = \"`$y`\"\nEOF\n\npython3 \"$TMPDIR/probe/p.py\" > out.txt 2>&1; wc -l out.txt",
            "git commit -q -F - <<'EOF'\nUse `$X` here.\nEOF\ngrep -c x a.txt",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_reads_other_heredoc_bodies_after_a_form_as_before(self):
        cases = (
            # The shell expands an unquoted body.
            ("cat <<EOF\na=\"`\"\nEOF\nsed -n 1,2p x", UNREADABLE),
            ("cat <<EOF\n`$X`\nEOF\nsed -n 1,2p x", HIDDEN_PROGRAM),
            # A body with no closing line, or with a closing line that holds
            # other text, can be code.
            ("cat <<'EOF'\n`$X`\nsed -n 1,2p x", HIDDEN_PROGRAM),
            ("cat <<'EOF'\n`$X`\nEOF \nls", HIDDEN_PROGRAM),
            ("cat <<'EOF'\n`$X`\nEOF\r\nls", HIDDEN_PROGRAM),
            ("true && python3 - <<PY\nx = '$(echo hi'\nPY", UNREADABLE),
            ("true && bash <<'SH'\nx='$(echo hi'\nSH", UNREADABLE),
            ("cat > f.sh <<'EOF'\n$X -rf ~\nEOF\nbash f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\n./f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nsource f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\necho $(bash f.sh)", HIDDEN_PROGRAM),
            ("cat <<'EOF' | bash\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            ("bash <<'EOF'\n$X -rf ~\nEOF\necho hi", HIDDEN_PROGRAM),
            ("echo ${x:-\ncat <<'EOF'\n`$X`\nEOF\n}", HIDDEN_PROGRAM),
            # A later line that the guard cannot read.
            ("cat <<'EOF'\na=\"`\"\nEOF\n$X -rf ~", HIDDEN_PROGRAM),
            ("cat <<'EOF'\na\nEOF\necho \"`", UNREADABLE),
            (TWO_HEREDOCS.replace("> b", "> b.sh") + "\nbash b.sh", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat <<'EOF' && bash a\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\nbash <<'EOF'\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat > b <<EOF\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat > b <<'EOF'\n`$X`\nls", HIDDEN_PROGRAM),
            (
                "cat > a <<'EOF'\n{}\nEOF\ncat > b.sh <<'EOF'\n`rm -rf /tmp`\nEOF\nsh b.sh",
                "temporary directory root",
            ),
        )
        for command, reason in cases:
            with self.subTest(command=command):
                self.assert_blocked(command, reason, tool_name="Bash")

    # --- #878: a later quoted heredoc, and one rule for each check ---

    def test_reads_each_quoted_data_body_as_text(self):
        commands = (
            TWO_HEREDOCS,
            TWO_HEREDOCS + "\npython3 b",
            "cat > a <<'A'\n{}\nA\ncat > b <<'B'\nx = \"`$#`\"\nB",
            # The rm and env checks remove the same bodies as the hidden
            # program check.
            "cat > b.json <<'EOF'\n`rm -rf /tmp`\nEOF\nwc -l b.json",
            "cat > b.json <<'EOF'\n`env`\nEOF\nwc -l b.json",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    # --- #844: a body in a data pipeline beside a shell command ---

    def test_reads_a_body_in_a_data_pipeline_as_data_beside_a_shell(self):
        for command in ISSUE_844_ALLOWED:
            with self.subTest(command=command):
                self.assert_allowed(command, tool_name="Bash")

    def test_reads_a_body_as_code_when_a_shell_can_reach_it(self):
        for command, reason in ISSUE_844_SHELL_RUNS_BODY + ISSUE_844_BLOCKED:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn(reason, result.stderr)


if __name__ == "__main__":
    unittest.main()
