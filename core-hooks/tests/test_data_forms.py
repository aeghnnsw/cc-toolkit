"""Safety guard tests of the data forms (`data_forms`): the quoted heredoc
bodies of whole-command forms and the bodies in data pipelines that the
guard reads as data, and the bodies that it still reads as code."""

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
    # The pipeline writes a file, or is not a data pipeline (issue table
    # row 4 and evidence command 2).
    (f"bash x.sh\ncat > f.py <<'EOF'\n{SET_UNION}\nEOF", ENV_REASON),
    (
        "cat > $SP/compare.py <<'EOF'\nimport json, sys\n"
        "a = json.load(open(sys.argv[1]))\nb = json.load(open(sys.argv[2]))\n"
        "ka, kb = set(a), set(b)\nfor k in sorted(ka | kb):\n"
        "    print(f\"{k}: {a.get(k)} -> {b.get(k)}\")\nEOF\n"
        "bash $SP/snapall.sh $SP/after.json\npython3 $SP/compare.py a b",
        HIDDEN_PROGRAM,
    ),
    ("cat <<'EOF' >> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' >| f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' &> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' 1<> f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' >&f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("tee f.sh <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cp /dev/stdin f.sh <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("cat <<'EOF' | cp /dev/stdin f.sh\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("sed -n 'w f.sh' <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("python3 run.py <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    (
        "python3 -c 'import sys; open(\"f.sh\", \"w\").write(sys.stdin.read())'"
        " <<'EOF'\nenv\nEOF\nbash f.sh",
        ENV_REASON,
    ),
    ("FOO=1 cat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("/bin/cat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("env cat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("read -r x <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("cat \"$(pwd)\" <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("cat <(true) <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("x=\"$(cat <<'EOF'\nenv\nEOF\n)\"\nbash x.sh", ENV_REASON),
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
    # The text defines or can define a function or alias, changes the
    # program of a name, or uses `exec`.
    ("f() { bash; }\nf <<'EOF'\nenv\nEOF", ENV_REASON),
    ("cat() { bash; }\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("function cat { bash; }\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("alias cat=bash\ncat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("functions[cat]=bash\ncat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("BASH_ALIASES[cat]=bash\ncat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("hash -p /bin/bash cat\ncat <<'EOF'\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("source f.sh\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    (". ./f.sh\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("eval 'cat() { bash; }'\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("builtin source f.sh\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("exec <<'EOF'\nenv\nEOF\nbash", ENV_REASON),
    ("exec > f.sh\ncat <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    ("exec 3<<'EOF'\nenv\nEOF\nbash /dev/fd/3", ENV_REASON),
    ("bash x.sh\nnoglob alias cat=bash\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("bash x.sh\nPATH=/tmp/x\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("bash x.sh\ncoproc bash\ncat <<'EOF' >&p\nenv\nEOF", ENV_REASON),
    ("bash x.sh\ncoproc bash\ncat <<'EOF' >&63\nenv\nEOF", ENV_REASON),
    # The guard cannot place the operator in a pipeline.
    ("bash x.sh; echo '<<< env'", ENV_REASON),
    ("bash x.sh # <<< env", ENV_REASON),
    ("cat ${x:-<<EOF}\nenv\nEOF}\nbash x.sh", ENV_REASON),
    ("cat $[1<<EOF]\nenv\nEOF]\nbash x.sh", ENV_REASON),
    ("cat &<<'EOF' bash\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("cat <<'EOF' ;;\nenv\nEOF\nbash x.sh", ENV_REASON),
    ("bash x.sh\ncat <<'EOF' \"it's\nenv\nEOF", ENV_REASON),
    # A shell of the pipeline reads an expanded body or here string.
    ("cat <<'EOF'\nhi\nEOF\nbash <<EOF\n$X\nEOF", HIDDEN_CODE),
    ("bash x.sh\ncat > f.txt <<EOF\n$HOME\nEOF", HIDDEN_CODE),
    ("bash x.sh\ncat <<EOF | sh\n$X\nEOF", HIDDEN_CODE),
    ("bash x.sh\nsh <<< \"$X\"", HIDDEN_CODE),
)


class DataFormTests(SafetyGuardTestCase):
    # --- #445: quoted heredoc bodies of the allowed whole-command forms ---

    QUOTED_BODY = "Run `env` only with a command.\nNever run `rm -rf ~`.\n"

    def test_allows_quoted_body_of_allowed_forms(self):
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

    def test_blocks_quoted_body_outside_allowed_forms(self):
        env = "prints every environment variable"
        cases = (
            # Commands around a Python heredoc still run in the shell.
            ("env && python3 - <<'PY'\nx = '$(echo hi'\nPY", env),
            ("true && python3 - <<'PY'\nx = '$(echo hi'\nPY\nrm -rf ~", "home directory target"),
            ("true && python3 - <<'PY' && rm -rf ~\nx = '$(echo hi'\nPY", "home directory target"),
            ("true > out && python3 - <<'PY'\nx = '$(echo hi'\nPY", UNREADABLE),
            ("true && python3 - <<PY\nx = '$(echo hi'\nPY", UNREADABLE),
            ("true && bash <<'SH'\nx='$(echo hi'\nSH", UNREADABLE),
            ("true && cat <<'EOF'\n`env`\nEOF", env),
            ("true && git commit -F - <<'EOF'\n`env`\nEOF", env),
            ("true && gh pr create --body-file - <<'EOF'\n`env`\nEOF", env),
            # Programs that run the body as code, or are not on the list.
            ("bash <<'EOF'\n`env`\nEOF", env),
            ("sh <<'EOF'\necho `env`\nEOF", env),
            ("ssh host <<'EOF'\n`env`\nEOF", env),
            ("tee notes.md <<'EOF'\n`env`\nEOF", env),
            ("perl <<'EOF'\nprint `env`;\nEOF", env),
            ("ruby <<'EOF'\nputs `env`\nEOF", env),
            ("node <<'EOF'\n`env`\nEOF", env),
            # Python reads the body as input, not as its program (#671).
            ("python3 -c 'import os,sys; os.system(sys.stdin.read())' <<'PY'\n`env`\nPY", env),
            ("python3 -m code <<'PY'\n`env`\nPY", env),
            ("python3 run.py <<'PY'\n`rm -rf ~`\nPY", "home directory target"),
            ("python3 -W ignore - <<'PY'\n`env`\nPY", env),
            ("python3 -i - <<'PY'\n`env`\nPY", env),
            # A program word that is not a bare Python name (#671).
            ("./python3 - <<'PY'\n`env`\nPY", env),
            ("/usr/bin/python3 - <<'PY'\n`env`\nPY", env),
            ("FOO=1 python3 - <<'PY'\n`env`\nPY", env),
            ("uv run --env-file .env python - <<'PY'\n`env`\nPY", env),
            ("uvx python - <<'PY'\n`env`\nPY", env),
            # A Python form with another command, or a body that is an
            # argument (#671).
            ("python3 - <<'PY' | bash\n`env`\nPY", env),
            ("python3 - <<'PY' && git log -1\n`env`\nPY", env),
            ("python3 - \"$(cat <<'EOF'\n`env`\nEOF\n)\"", env),
            ("python3 - <<'PY'\nPY)\n`env`\nPY", env),
            ("python3 - <<PY\nx = '`env`'\nPY", env),
            ("eval \"$(cat <<'EOF'\n`env`\nEOF\n)\"", env),
            ("bash -c \"$(cat <<'EOF'\n`rm -rf ~`\nEOF\n)\"", "home directory target"),
            ("cat \"$(cat <<'EOF'\n`env`\nEOF\n)\"", env),
            # Another command can reach the body.
            ("cat <<'EOF' | bash\n`env`\nEOF", env),
            ("cat > f.sh <<'EOF' && bash f.sh\n`env`\nEOF", env),
            ("cat > f.sh <<'EOF'\n`env`\nEOF\nbash f.sh", env),
            ("git commit -F - <<'EOF'\n`env`\nEOF\ngit log -1", env),
            ("git commit -m \"$(cat <<'EOF'\n`env`\nEOF\n)\" | sh", env),
            ("export A=1 && git commit -F - <<'EOF'\n`env`\nEOF", env),
            (
                "git config core.editor sh && git commit -e -F - <<'EOF'\n`env`\nEOF",
                env,
            ),
            ("git -c core.editor=sh commit -e -F - <<'EOF'\n`env`\nEOF", env),
            ("FOO=1 git commit -F - <<'EOF'\n`env`\nEOF", env),
            # The shell expands an unquoted body (issue case s23).
            ("cat > notes.md <<EOF\nUse `env` here.\nEOF", env),
            # Bash 3.2 ends the substitution at a body `)` and runs the rest.
            ("git commit -m \"$(cat <<'EOF'\nFix (#445) ) `env`\nEOF\n)\"", env),
            ("git commit -m \"$(cat <<'EOF'\na ) `rm -rf ~`\nEOF\n)\"", "home directory target"),
            # A body line that starts with the delimiter word.
            ("cat > notes.md <<'EOF'\nEOF)\n`env`\nEOF", env),
            ("git commit -F - <<'EOF'\n  EOF\n`env`\nEOF", env),
            # A control character in the body.
            ("git commit -m \"$(cat <<'EOF'\n\x01`env`\nEOF\n)\"", env),
            ("cat > notes.md <<'EOF'\n\x85`env`\nEOF", env),
            # Bash 3.2 deletes a backslash-newline and expands `$'...'` in
            # the substitution before it reads the heredoc.
            ("git commit -m \"$(cat <<'EOF'\nEO\\\nF\n`env`\nEOF\n)\"", env),
            (
                "gh pr create --title t --body \"$(cat <<'EOF'\nE\\\nOF\n"
                "`rm -rf ~`\nEOF\n)\"",
                "home directory target",
            ),
            ("git commit -m \"$(cat <<'EOF'\n$'\\nEOF\\n'' #'\n`env`\nEOF\n)\"", env),
            ("git commit -m \"$(cat <<'EOF'\nCost: $'5'\n`env`\nEOF\n)\"", env),
            # Another command can reach the body.
            ("cat > f.sh <<'EOF' && git add f.sh\n`env`\nEOF", env),
            ("git status | git commit -F - <<'EOF'\n`env`\nEOF", env),
            ("git commit -F - <<'EOF'\n`env`\nEOF\n\xa0", env),
            # A redirection target or an empty unquoted parameter is not a
            # program word: the shell runs `git -c 'alias.x=!sh' x`.
            ("git > commit -c 'alias.x=!sh' x <<'EOF'\n`env`\nEOF", env),
            ("git > commit -c 'alias.x=!sh -c' x \"$(cat <<'EOF'\n`env`\nEOF\n)\"", env),
            (
                "git > status config core.editor sh && git commit -e -F - <<'EOF'\n"
                "`env`\nEOF",
                env,
            ),
            (
                "mkdir -p commit && git -C $REPLY commit -c 'alias.x=!sh' x <<'EOF'\n"
                "`rm -rf ~`\nEOF",
                "home directory target",
            ),
            # Blocked text on the first line.
            ("gh pr create --title \"$(env)\" --body \"$(cat <<'EOF'\nok\nEOF\n)\"", env),
            # A substitution on the first line holds the heredoc, so the shell
            # reads the next lines inside it and runs the backtick after it.
            ("git commit -m \"$(cat <<'X' \" <<'EOF'\n\")\"; `env`\nEOF", env),
            ("git commit -m \"`cat <<'X' \" <<'EOF'\n\"`\"; `env`\nEOF", env),
        )
        for command, reason in cases:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason, result.stderr)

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
            ("cat <<'EOF'\nEOF)\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            ("cat <<-'EOF'\n\t`$X`\n\tEOF\nls", HIDDEN_PROGRAM),
            # A later command can run the file that the form writes, or read
            # it as code. Each program outside the programs that may follow a
            # form keeps the body under inspection (found by the review).
            ("cat > f.sh <<'EOF'\n$X -rf ~\nEOF\nbash f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\n./f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nsource f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\necho $(bash f.sh)", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\necho f.sh | xargs sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nfind . -name f.sh -exec ./f.sh \\;", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nuv run ./f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\ncat <(./f.sh)", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\ncaffeinate -i ./f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nPATH=\".:$PATH\" f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\nmake -f f.sh", HIDDEN_PROGRAM),
            ("cat > f.sh <<'EOF'\n`$X`\nEOF\ntrap ./f.sh EXIT", HIDDEN_PROGRAM),
            ("cat > c.yml <<'EOF'\nx: '!`$X`'\nEOF\ngh x", HIDDEN_PROGRAM),
            ("cat > t.py <<'EOF'\ns = \"`\"\nEOF\n.venv/bin/pytest t.py", UNREADABLE),
            ("cat > f.sh <<'EOF' && ls\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            ("cat <<'EOF' | bash\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            # A form can write a file that changes how a later form's program
            # reads its body, as `core.editor` does (found by the review).
            (
                "cat > .git/config <<'EOF'\n[core]\neditor = sh\nEOF\n"
                "git commit -e -F - <<'EOF'\n`$X`\nEOF",
                HIDDEN_PROGRAM,
            ),
            # In `"$(cat <<'EOF'`, bash 3.2 reads the quote of the body and
            # runs the later line (found by the review).
            (
                "git commit -m \"$(cat <<'EOF'\ndon't\nEOF\n)\"\n"
                "echo ')\"; X=rm; $X -rf ~; #'",
                UNREADABLE,
            ),
            ("git commit -m \"$(cat <<'EOF'\nUse `$X`\nEOF\n)\"\ngit push", HIDDEN_PROGRAM),
            # A program or a line outside the forms.
            ("bash <<'EOF'\n$X -rf ~\nEOF\necho hi", HIDDEN_PROGRAM),
            ("ssh host <<'EOF'\n`$X`\nEOF\necho hi", HIDDEN_PROGRAM),
            ("tee n.md <<'EOF'\n`$X`\nEOF\necho hi", HIDDEN_PROGRAM),
            ("FOO=1 cat <<'EOF'\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            (
                "git config core.editor sh && git commit -e -F - <<'EOF'\n"
                "`$X`\nEOF\nls",
                HIDDEN_PROGRAM,
            ),
            ("cd x\ncat <<'EOF'\n`$X`\nEOF\nls", HIDDEN_PROGRAM),
            ("echo ${x:-\ncat <<'EOF'\n`$X`\nEOF\n}", HIDDEN_PROGRAM),
            # A later line that the guard cannot read.
            ("cat <<'EOF'\na=\"`\"\nEOF\n$X -rf ~", UNREADABLE),
            ("cat <<'EOF'\na\nEOF\necho \"`", UNREADABLE),
            # A later heredoc whose program can run its body or a file that a
            # form wrote, or that the guard cannot end (#878).
            (TWO_HEREDOCS.replace("> b", "> b.sh") + "\nbash b.sh", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat <<'EOF' && bash a\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\nbash <<'EOF'\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\npython3 - <<'EOF'\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat > b <<EOF\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat > b <<'EOF'\n`$X`\nls", HIDDEN_PROGRAM),
            ("cat > a <<'EOF'\n{}\nEOF\ncat > b <<'EOF'\nEOF)\n`$X`\nEOF", HIDDEN_PROGRAM),
            ("cat > a <<'A'\n{}\nA\ncat <<'B' <<'C'\n`$X`\nB\nC", HIDDEN_PROGRAM),
            (
                "cat > a <<'EOF'\n{}\nEOF\ncat > b.sh <<'EOF'\n`rm -rf /tmp`\nEOF\nsh b.sh",
                "temporary directory root",
            ),
            # Python and GNU `sed e` can run a file that a form wrote, or their
            # input, as shell code, so the rm check reads the bodies, and a
            # `sed` heredoc stays code (found by the review).
            (
                "cat > b.py <<'EOF'\nos.system(\"`rm -rf ~`\")\nEOF\npython3 b.py",
                "home directory target",
            ),
            ("cat > b <<'EOF'\n`rm -rf ~`\nEOF\nsed e b", "home directory target"),
            (
                "cat > a <<'EOF'\n{}\nEOF\nsed e <<'EOF'\n`rm -rf ~`\nEOF",
                "home directory target",
            ),
            ("cat > a <<'EOF'\n{}\nEOF\nsed e <<'EOF'\n`$X`\nEOF", HIDDEN_PROGRAM),
        )
        for command, reason in cases:
            with self.subTest(command=command):
                self.assert_blocked(command, reason, tool_name="Bash")

    # --- #878: a later quoted heredoc, and one rule for each check ---

    def test_reads_a_later_heredoc_body_of_a_later_line_program_as_data(self):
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
