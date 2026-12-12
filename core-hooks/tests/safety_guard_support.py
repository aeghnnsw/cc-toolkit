"""Shared code of the safety guard tests: the paths, the hook run, the base
test case, and the case tables that more than one test file uses.
`test_guard_harness.py` also runs some of the tables in bash and zsh."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "safety_guard.py"
CODEX_HOOKS = ROOT / "hooks" / "hooks.codex.json"

ENV_REASON = "prints every environment variable"
HOME_RM = "rm -rf " + "~"
# Forms that the guard allowed before #479 although a shell runs a blocked
# command in them: the cases of the issue and close variants that the helper
# found. Each item: the issue case, the command, and the block reason.
# `test_guard_harness.py` runs them in bash and zsh. Case 6 needs a real
# `git`, so no shell runs its blocked command in the helper.
ISSUE_479_CASES = (
    # An apostrophe in a body inside `"$(...)"` stopped the substitution scan.
    (1, "gh pr create --title t --body \"$(cat <<'EOF'\nit's\nEOF\n)\""
        " --label \"$(env)\"", ENV_REASON),
    (1, "git commit -m \"$(cat <<'EOF'\nit's done\nEOF\n)\" && echo \"$(env)\"",
        ENV_REASON),
    # An apostrophe in an unquoted body hid a later substitution, and the
    # shell removes a backslash-newline there.
    (2, "cat > notes.md <<EOF\nIt's here\n`env`\nEOF", ENV_REASON),
    (2, "cat > notes.md <<EOF\nit's $\\\n(env)\nEOF", ENV_REASON),
    # A shell, `eval`, or a script that the command writes reads the body or
    # a here string as code, also when the body does not tokenize.
    (3, "bash <<'EOF'\nenv\nEOF", ENV_REASON),
    (3, "eval \"$(cat <<'EOF'\nenv\nEOF\n)\"", ENV_REASON),
    (3, "cat <<'EOF' | bash\nenv\nEOF", ENV_REASON),
    (3, f"sh <<'EOF'\n{HOME_RM}\nEOF", "home directory target"),
    (3, "cat > f.sh <<'EOF'\nenv\nEOF\nbash f.sh", ENV_REASON),
    (3, "cat > f.sh <<'EOF'\n#!/bin/sh\nenv\nEOF\nchmod +x f.sh && ./f.sh",
        ENV_REASON),
    (3, f"bash <<< '{HOME_RM}'", "home directory target"),
    (3, "bash <<'EOF'\necho $'it\\'s'\nenv\nEOF", ENV_REASON),
    (3, "bash -c 'env'", ENV_REASON),
    (3, "eval env", ENV_REASON),
    # Bash 3.2 ends a substitution at an unbalanced body `)` and runs the
    # text after it.
    (3, "echo $(cat <<'EOF'\na ) ; env\nEOF\n)", ENV_REASON),
    (3, f"cat <(cat <<'EOF'\na ) ; {HOME_RM}\nEOF\n)", "home directory target"),
    # A `#` line of an unquoted body is text, and a `#` right after a
    # substitution is part of the same word.
    (4, "cat > notes.md <<EOF\n# $(env)\nEOF", ENV_REASON),
    (4, "echo $(true)#$(env)", ENV_REASON),
    (4, "echo `true`#`env`", ENV_REASON),
    (4, f"echo $(true)#$({HOME_RM})", "home directory target"),
    # A partly quoted delimiter word ends at the word without its quotes.
    (5, "cat <<'E'OF > notes.md\nhello\nEOF\nenv", ENV_REASON),
    (5, "cat <<'E'OF > notes.md\nhello\nEOF\nrm -rf /var/log/example",
        "protected system path /var"),
    (5, "cat <<E\"O\"F > notes.md\nhello\nEOF\nenv", ENV_REASON),
    (5, "cat <<$'EOF' > notes.md\nhello\nEOF\nenv", ENV_REASON),
    (5, "cat <<$'E\\x4fF' > notes.md\nhello\nEOF\nenv", ENV_REASON),
    # A misread operator whose body never ends, and an operator line that
    # continues on the next line, leave the next commands under inspection.
    (5, "echo ${x//<</y}\nenv", ENV_REASON),
    (5, "cat <<EOF\\\n > notes.md\nhello\nEOF\nenv", ENV_REASON),
    # A command before an allowed form writes a file, such as `.git/config`.
    (6, "git log -1 --format='[core]%n editor = sh' > .git/config && "
        "git commit -e -F - <<'EOF2'\n`env`\nEOF2", ENV_REASON),
    (6, "git log -1 --format='[core]%n editor = sh' --output=.git/config && "
        "git commit -e -F - <<'EOF2'\n`env`\nEOF2", ENV_REASON),
)


HIDDEN_CODE = "hidden code"
HIDDEN_PROGRAM = "hidden program"
UNREADABLE = "unreadable command"
# Python text of #844 that a shell reads as a bare `set`.
SET_UNION = "print(set([1]) | set([2]))"
ISSUE_844_BODY = (
    "import json, sys\n"
    "sp = sys.argv[1]\n"
    "a = json.load(open(sp + '/before.json'))\n"
    "b = json.load(open(sp + '/after.json'))\n"
    "ka, kb = a.keys(), b.keys()\n"
    "for k in sorted(set(kb) | set(ka)):\n"
    "    if a.get(k) != b.get(k):\n"
    "        print(k, a.get(k), b.get(k))"
)
# Commands whose heredoc body or here string only a data pipeline reads,
# beside a command that reads code (#844). `test_guard_harness.py` runs
# them in bash and zsh.
ISSUE_844_ALLOWED = (
    # Rows 3 and 5 of the issue table, and its evidence command 1, with `./`
    # for the script `$SP/`, which can hide code (#927).
    f"bash x.sh\npython3 - <<'EOF'\n{SET_UNION}\nEOF",
    "bash x.sh\npython3 - <<'EOF'\nprint({1} | {2})\nEOF",
    "bash ./snapall.sh $SP/after.json && python3 - \"$SP\" <<'EOF'\n"
    f"{ISSUE_844_BODY}\nEOF",
    # Each command of the pipeline only reads and prints the body.
    f"bash x.sh && python3 - <<'EOF' 2>&1 | tail -5\n{SET_UNION}\nEOF",
    "./run.sh\ncat <<'EOF' | grep -c x\nprint({1} | {2})\nEOF",
    "bash x.sh\ncat <<'EOF'\nrm -rf /\nEOF",
    "bash x.sh\nhead -n 2 <<'EOF' > /dev/null\nenv\nEOF",
    "bash x.sh\ngrep -c x <<< 'set'",
    # The shell expands the body, and only `cat` reads it.
    "bash x.sh\ncat <<EOF\nHome: $HOME\nEOF",
    # `&&` ends the pipeline, so `bash` does not read the body.
    "cat <<'EOF' &&\nenv\nEOF\nbash",
)
# Commands in which bash or zsh runs a blocked command from a heredoc body
# that a data pipeline seems to read (#844). The shell ends a body at
# another line than a loose reading does, a quote hides an operator, or a
# command changes the program that `cat` runs. `test_guard_harness.py`
# runs them in bash and zsh. Each item: the command and the reason.
ISSUE_844_SHELL_RUNS_BODY = (
    # A loose reading joins a continued operator line to the next line, or
    # ends a body at a line that is the word apart from blanks.
    ("bash <<'A' \\\n; cat <<'B'\nenv\nA\nB", ENV_REASON),
    ("bash <<'A' \\\n&& cat <<'B'\nenv\nA\nB", ENV_REASON),
    ("sh -s <<'A' \\\n; head <<'B'\nenv\nA\nB", ENV_REASON),
    (f"bash <<'A' \\\n; cat <<'B'\n{HOME_RM}\nA\nB", "home directory target"),
    ("bash <<'A' ; cat <<'B'\n A\nenv\nA\nB", ENV_REASON),
    ("bash <<'A' ; cat <<'B'\nA\r\nenv\nA\nB", ENV_REASON),
    ("bash <<'A' ; cat <<'B'\nA\u00a0\nenv\nA\nB", ENV_REASON),
    ("bash <<A ; cat <<'B'\nx\\\nA\nenv\nA\nB", ENV_REASON),
    ("bash x.sh\ncat <<'A'\n A\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("bash x.sh\ncat <<'A'\nA\r\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("bash x.sh\ncat <<'A'\nA\u00a0\ncat <<'B'\nA\nenv\nB", ENV_REASON),
)
# The harness also measures hidden forms outside ADR 0019's threat model.
ISSUE_844_HIDDEN_FORMS = (
    # The tokenizer reads `$'\''` in another way than the shell does.
    ("bash x.sh\ncat <<'EOF' - $'\\'' | bash -s '\\'\nenv\nEOF", ENV_REASON),
    # A builtin, an expansion, or a brace expansion changes the program
    # that `cat` runs.
    ("bash x.sh\n: ${functions[cat]::=bash}\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("bash x.sh\n: ${functions[cat]:=bash}\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    (
        "bash x.sh\n: ${commands[cat]::=/bin/bash}\ncat <<'EOF'\nenv\nEOF",
        ENV_REASON,
    ),
    (
        "bash x.sh\nread 'functions[cat]' <<< bash\ncat <<'EOF'\nenv\nEOF",
        ENV_REASON,
    ),
    (
        "bash x.sh\nprintf -v 'functions[cat]' bash\ncat <<'EOF'\nenv\nEOF",
        ENV_REASON,
    ),
    ("bash x.sh\nset -A functions cat bash\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    (
        "bash x.sh\nemulate zsh -c 'functions[cat]=bash'\ncat <<'EOF'\nenv\nEOF",
        ENV_REASON,
    ),
    (
        "bash x.sh\ntrap 'functions[cat]=bash' DEBUG\ncat <<'EOF'\nenv\nEOF",
        ENV_REASON,
    ),
    ("bash x.sh\nrepeat 1 functions[cat]=bash\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
    ("bash x.sh\n{hash,-p,/bin/bash,cat}\ncat <<'EOF'\nenv\nEOF", ENV_REASON),
)
# Commands in which bash or zsh runs a blocked command that the guard read
# as a redirection target, an argument, or heredoc body data (#867).
# `test_guard_harness.py` runs them in bash and zsh. Each item: the command
# and the reason.
ISSUE_867_BLOCKED = (
    # A separator joined to a redirection, or a line break before one, ends
    # the command before it.
    ("true;</dev/null env", ENV_REASON),
    ("true&&</dev/null env", ENV_REASON),
    ("false||</dev/null env", ENV_REASON),
    ("true|</dev/null env", ENV_REASON),
    ("cat &</dev/null env", ENV_REASON),
    ("cat &<<< x env", ENV_REASON),
    ("cat &<>f env", ENV_REASON),
    ("true\n</dev/null env", ENV_REASON),
    ("true;>f env", ENV_REASON),
    (f"true;</dev/null {HOME_RM}", "home directory target"),
    (f"true&</dev/null {HOME_RM}", "home directory target"),
    ("cat &<<'EOF' bash\nenv\nEOF", ENV_REASON),
    # A body ends only at a line that is exactly the delimiter, after the
    # leading tabs for `<<-`, and after a line that ends in a backslash
    # joins the next line for an unquoted word.
    ("cat <<'A'\n A\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<'A'\n\tA\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<'A'\nA \ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<-A\n A\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<A\nx\\\nA\ncat <<'C'\nA\nenv\nC", ENV_REASON),
    # Shells end a body of `$'A'` at other lines, so the rest is code.
    ("cat <<$'A'\n$A\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    # `<<` inside `${...}` or `$[...]` is part of the expansion.
    ("cat ${x:-<<EOF}\nenv\nEOF}", ENV_REASON),
    ("cat $[1<<EOF]\nenv\nEOF]", ENV_REASON),
    ("cat $[a[1]<<EOF]\nenv\nEOF]", ENV_REASON),
    # Bash ends `${` at the first `}`, and zsh counts the braces.
    ("cat ${x:-{a} <<EOF b}\nenv\nEOF", ENV_REASON),
    # A `#` inside `${...}` starts no comment, also when a nested quote
    # closes before it, and a backslash escapes a `'` in `$'...'`.
    ("echo ${x:- #}; env", ENV_REASON),
    ("echo \"${x:-\" #\"}\"; env", ENV_REASON),
    ("echo $'\\' # '; env", ENV_REASON),
    # The shell reads the bodies of a line only after a quote, a
    # substitution, an expansion, or a `((` that opens after the operator
    # closes.
    ("cat <<A ${x:-y\n}; env\nA", ENV_REASON),
    ("cat <<A $(echo x\n); env\nA", ENV_REASON),
    ("cat <<A $((1+\n2)); env\nA", ENV_REASON),
    ("cat <<A; ((1+\n2)); env\nA", ENV_REASON),
    ("cat <<A $'x\\'\ny'; env\nA", ENV_REASON),
    # A line continuation joins the next line, as into an expansion, a here
    # string, or an operator word, but not at the end of a comment.
    ("echo $\\\n{x:-<<EOF}\nenv\nEOF}", ENV_REASON),
    ("cat <\\\n<<EOF x\nenv\nEOF", ENV_REASON),
    ("cat <<E\\\nOF\ncat <<'B'\nEOF\nenv\nB", ENV_REASON),
    ("cat <<-\\\nA\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<'A' \\\n  >/dev/null\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("echo a # x\\\nenv", ENV_REASON),
    ("echo hi # it's\nr\\\nm -rf ~", "home directory target"),
    # Bash removes the tabs of a joined `<<-` body line, and zsh those of
    # its first line only.
    ("cat <<-A\n\t\\\n\tA\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    ("cat <<-A\n\\\n\tA\ncat <<'B'\nA\nenv\nB", ENV_REASON),
    # The shell reads the operator word past `(`, a backtick, a `\r`, or a
    # blank inside `${...}`.
    ("cat <<$(echo A)\n$\ncat <<'B'\n$(echo A)\nenv\nB", ENV_REASON),
    ("cat <<A$(x)\nA$\ncat <<'B'\nA$(x)\nenv\nB", ENV_REASON),
    ("cat <<${x:-A B}\n${x:-A\ncat <<'C'\n${x:-A B}\nenv\nC", ENV_REASON),
    ("cat <<EOF\r\nEOF\ncat <<'B'\nEOF\r\nenv\nB", ENV_REASON),
    # zsh `=(...)` delays the bodies as `$(...)` does.
    ("cat <<A =(echo\n); env\nA", ENV_REASON),
    # Bash reads `$$` and then `'`, zsh reads `$` and then `$'...'`.
    ("cat <<A $$'\\''\n'; env; cat <<'B'\nA\necho '\nB", ENV_REASON),
    ("echo $$'\\'' #'; env\necho \\'", ENV_REASON),
    ("echo $${x:- #}; env", ENV_REASON),
    # zsh runs the program that `=word` names.
    ("=bash <<'EOF'\nenv\nEOF", ENV_REASON),
    ("=env", ENV_REASON),
    ("=" + HOME_RM, "home directory target"),
)
# Commands that stay allowed beside the forms of #867: single operators,
# exact heredoc ends, and expansions that run no blocked command.
ISSUE_867_ALLOWED = (
    "true&>/dev/null env",
    "true&>>/dev/null env",
    "true>&/dev/null env",
    "true<&0 env",
    "true>|f env",
    "cat > notes.md <<-EOF\n\tIt's indented.\n\tEOF\necho done",
    "cat > notes.md <<EOF\nIt's long \\\nEOF\nEOF\necho done",
    "cat > notes.md <<'EOF'\nIt's here\nEOF\necho ${HOME:-none}",
    "echo $[1<<3] ${x:-<<<}",
    "cat ${x:-<<<y} <<'EOF'\nenv\nEOF",
    "cat > \"${OUT:-${HOME}/x}\" <<'EOF'\nenv\nEOF",
    "echo \"${x:-'}'}\" <<EOF\nenv\nEOF",
    "cat <<A; (true\n); env\nA",
    "python3 x.py \\\n  --flag <<'EOF'\nIt's env\nEOF",
)
# bash and zsh can end the bodies of a heredoc operator line that the guard
# cannot read at any later line, so a quote in a body cannot hide a later
# line from the checks (#890). Nested code with such a line is unreadable.
# Each item: the command and the reason.
ISSUE_890_BLOCKED = (
    ("cat <<A ${x:-<<}\nit's\nA\nrm -rf / # '", "root directory"),
    ("cat <<A ${x:-<<}\nit's\nA\nenv # '", ENV_REASON),
    ("cat <<A \"x\ny\"\nit\"s\nA\nrm -rf / # \"", "root directory"),
    ("cat <<A \"x\ny\"\nit\"s\nA\nenv # \"", ENV_REASON),
    ("sh -c 'cat <<A \"x\ny\"\nit\"s\nA\nrm -rf / # \"'", UNREADABLE),
    ("sh -c 'cat <<A \"x\ny\"\nit\"s\nA\nenv # \"'", UNREADABLE),
    ("echo \"$(cat <<A 'x\ny'\nit's\nA\nenv # '\n)\"", UNREADABLE),
)
# A later line that runs no blocked program stays allowed, and so does a
# heredoc in `"$(...)"` whose body holds a part that the guard cannot read
# (#890).
ISSUE_890_ALLOWED = (
    "cat <<'EOF'\nit's\nEOF\necho done",
    "cat <<A ${x:-<<}\nit's\nA\necho hi # '",
    "echo \"$(cat <<'EOF'\nfix: shift with $[1<<2]\nmore\nEOF\n)\"",
    "echo \"$(cat <<'EOF'\nuse ${a:-\nmore\nEOF\n)\"",
    "echo t \"$(cat <<'EOF'\nafter `cat <<A ${x:-<<}`.\n\nCloses #890.\nEOF\n)\"",
)
# zsh reads `{NAME}` before a redirection operator, also after a space, as a
# named file descriptor, not as a word of the command (#907). So zsh runs a
# blocked command in each of these. `test_guard_harness.py` runs them in bash
# and zsh. Each item: the command and the reason.
ISSUE_907_BLOCKED = (
    ("env {fd}>/dev/null", ENV_REASON),
    ("printenv {fd}>/dev/null", ENV_REASON),
    ("env {x}<&0", ENV_REASON),
    ("env {fd} >/dev/null", ENV_REASON),
    ("env {_x9}>/dev/null", ENV_REASON),
    ("env {fd}>>/dev/null", ENV_REASON),
    ("env {fd}>|/dev/null", ENV_REASON),
    ("env {fd}<<<x", ENV_REASON),
    ("set {fd}>/dev/null", ENV_REASON),
    ("export {fd}>/dev/null", ENV_REASON),
    ("typeset {fd}>/dev/null", ENV_REASON),
    ("declare {fd}>/dev/null", ENV_REASON),
    ("noglob env {fd}>/dev/null", ENV_REASON),
    ("env {fd}>/dev/null 2>&1", ENV_REASON),
    ("find . -maxdepth 0 -exec env {fd}>/dev/null \\;", ENV_REASON),
    ("zsh -c 'env {fd}>/dev/null'", ENV_REASON),
    ("env {fd}>/dev/null >&2 | cut -d= -f1", ENV_REASON),
    ("X=rm; command {fd}>/dev/null \"$X\" -rf ~", HIDDEN_PROGRAM),
    ("X=rm; exec {fd}>/dev/null \"$X\" -rf ~", HIDDEN_PROGRAM),
    ("X=env; command {fd}>/dev/null \"$X\"", HIDDEN_PROGRAM),
    ("zsh -c 'env {f''d}>/dev/null'", ENV_REASON),
    ("env {fd}\\\n>/dev/null", ENV_REASON),
    # bash 3.2 reads the word, here as the value of an option, so the checks
    # read the command as each shell does.
    (f"echo a | xargs -I {{x}} >&2 {HOME_RM}", "home directory target"),
    ("exec -a {x} >&2 env", ENV_REASON),
)
# A quoted or escaped brace, or other text next to the braces, keeps the word
# a word, and a named file descriptor alone runs no blocked command (#907).
ISSUE_907_ALLOWED = (
    "exec {fd}>/dev/null",
    "echo {fd}>/dev/null",
    "git status {fd}>/dev/null",
    "ls {a,b}>/dev/null",
    "env | cut -d= -f1",
    "echo {a-b}>/dev/null",
    "echo \"{fd}\">/dev/null",
    "echo \\{fd\\}>/dev/null",
    "echo x{fd}>/dev/null",
    "echo {fd}x>/dev/null",
    "env \"{fd}\">/dev/null",
)
# Bash and zsh run the trap string, the first word after `trap` and one `--`,
# as code; zsh has no trap options. A zsh `{fd}>f` redirection or a brace
# pattern can move the trap string to another word (#913). Each item: the
# command and the block reason.
ISSUE_913_BLOCKED = (
    ("trap 'rm -rf /' EXIT", "root directory"),
    ('trap "rm -rf /" EXIT', "root directory"),
    ("trap -- 'rm -rf /' EXIT", "root directory"),
    ("trap 'rm -rf /' INT TERM", "root directory"),
    ("trap '-;rm -rf /' EXIT", "root directory"),
    ("builtin trap 'rm -rf /' EXIT", "root directory"),
    ("trap >/dev/null 'rm -rf /' EXIT", "root directory"),
    ("trap {fd}>/dev/null 'rm -rf /' EXIT", "root directory"),
    ("trap {'rm -rf /',EXIT}", HIDDEN_CODE),
    ("trap {,'rm -rf /'} EXIT", HIDDEN_CODE),
    ("HOME='rm -rf /'; trap ~ EXIT", HIDDEN_CODE),
    ("trap 'env' EXIT", ENV_REASON),
    ('trap "$x" EXIT', HIDDEN_CODE),
    ("trap 'rm -rf \"$tmp\"' EXIT", HIDDEN_CODE),
    ('trap "$(cat f)" EXIT', HIDDEN_CODE),
)
# The split cannot read a body line of a heredoc in `"$(...)"`, such as one
# with `$[1<<2]`, but `heredoc_operators` reads the body. A quote in a later
# body cannot hide a later line from the checks, also in a subshell, or before
# a line that neither heredoc scan reads (#916).
ISSUE_916_FIRST = "git commit -m \"$(cat <<'EOF'\nfix: shift with $[1<<2]\nEOF\n)\""
ISSUE_916_BLOCKED = (
    (ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nrm -rf / # '", "root directory"),
    (ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nenv # '", ENV_REASON),
    (ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nrm -rf / # '\ncat <<A ${x:-<<}\nA\necho hi",
     "root directory"),
    (ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nenv # '\ncat <<A ${x:-<<}\nA\necho hi", ENV_REASON),
    ("(\n" + ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nrm -rf / # '\n)", "root directory"),
    ("( (cd /tmp && " + ISSUE_916_FIRST + "\ncat <<'X'\nit's\nX\nenv # '\n) )", ENV_REASON),
)
ISSUE_916_ALLOWED = (
    ISSUE_916_FIRST,
    ISSUE_916_FIRST + "\ncat <<'X'\nhello\nX\necho ok",
    "(\n" + ISSUE_916_FIRST + "\n)",
    "(\n" + ISSUE_916_FIRST + "\ncat <<'X'\nhello\nX\necho ok\n)",
)
# zsh reads `>!`, `>>!`, `&>!`, `>&!`, `&>>!`, and `>>&!` as the clobber
# operators that end in `|`; bash 3.2 reads the operator and the word `!`
# (#926). So zsh runs a blocked command in each of these. Each item: the
# command and the reason, which its form with `|` for `!` also gives.
ISSUE_926_BLOCKED = (
    ("env 2>! /dev/null", ENV_REASON),
    ("env 2>>! /dev/null", ENV_REASON),
    ("env >! /dev/null", ENV_REASON),
    ("env >! out.txt", ENV_REASON),
    ("env &>! out.txt", ENV_REASON),
    ("env >&! out.txt", ENV_REASON),
    ("env &>>! out.txt", ENV_REASON),
    ("env >>&! out.txt", ENV_REASON),
    ("env 2>! err.txt", ENV_REASON),
    ("env {fd}>! /dev/null", ENV_REASON),
    ("eval 'env 2>! /dev/null'", ENV_REASON),
    ("zsh -c 'env 2>! /dev/null'", ENV_REASON),
    ("X=rm; command 2>! /dev/null \"$X\" -rf ~", HIDDEN_PROGRAM),
    ("X=rm; command >! /dev/null \"$X\" -rf ~", HIDDEN_PROGRAM),
    ("X=rm; command {fd}>! /dev/null \"$X\" -rf ~", HIDDEN_PROGRAM),
    ("env 2>!/dev/null", ENV_REASON),
    # zsh takes `-d=` or `-F=` as the target, so the pipe keeps each value.
    ("env | cut 2>! -d= -f1", ENV_REASON),
    ("env | cut >! -d= -f1", ENV_REASON),
    ("env | awk 2>! -F= '{print $1}'", ENV_REASON),
)
# A `!` after a space, a quoted `!`, and a `!` after `<>` are the target in
# both shells, and these runs print nothing (#926).
ISSUE_926_ALLOWED = (
    "echo hi >! out.txt",
    "echo hi >>! out.txt",
    "ls 2>! /dev/null",
    "git status >! /dev/null",
    "test ! -e x && echo ok",
    "! git diff --quiet",
    "env > ! /dev/null",
    "env >\\! /dev/null",
    "env >'!' /dev/null",
    "env <>! /dev/null",
)
# Bash and zsh expand an unquoted glob, brace pattern, or `$` in an `eval`
# word, or in a shell option, option value, `-c` code, or an operand that
# starts with one, before the program reads it. In each of these, a shell
# runs `rm` or `env`. The guard still reads the literal words, so a form
# that blocked before keeps its reason (#927). Each item: the command and the
# block reason.
ISSUE_927_RUN = tuple((command, HIDDEN_CODE) for command in (
    "eval {'rm -rf /',}",
    "eval {\"rm -rf /\",}",
    "eval 'rm -rf' {/,}",
    "eval {'rm -rf /',} {1..1}",
    "sh -c {'rm -rf /',}",
    "sh -c {'rm -rf /',x}",
    "sh -c 'rm -rf /'{,}",
    "bash -c {'rm -rf /',}",
    "zsh -c {'rm -rf /',}",
    "echo $(eval {'rm -rf /',})",
    "zsh -c \"eval {'rm -rf /',}\"",
    "touch ';rm -rf ~'; eval echo *",
    "touch ';env'; eval echo ?env",
    "touch 'echo ;rm -rf ~'; sh -c 'echo '*",
    "sh {-c,'rm -rf /'}",
    "bash {-c,env}",
    "bash -o {errexit,-c} 'rm -rf /'",
    "touch -- -c; bash -? 'rm -rf /'",
    "touch -- -c 'rm -rf ~'; bash *",
    "X=-c; bash $X 'rm -rf /'",
    "X='-c env'; bash $X",
)) + (
    ("eval {env,}", HIDDEN_PROGRAM),
    ("eval {rm,-rf,/}", HIDDEN_PROGRAM),
    ("sh -c{,} 'rm -rf /'", "root directory"),
    (f"sh -e{{,}} -c '{HOME_RM}'", "home directory target"),
)
# A quoted pattern, a word after the code, and an operand that cannot become
# an option hide no code (#927).
ISSUE_927_ALLOWED = (
    "eval 'echo {a,b}'",
    "sh -c 'ls *.txt'",
    "eval echo hi",
    "sh -c 'echo hi'",
    "sh -c 'echo hi' {a,b}",
    "bash scripts/*.sh",
    "bash -- *.sh",
)
ROOT_REASON = "root directory"
# A `)` that ends a `case` pattern does not end a command substitution in zsh
# and bash 4 or later, and no shell runs a pattern as a command (#948). Bash
# 3.2 ends the substitution at that `)` and fails with a syntax error. In
# each blocked case, zsh runs `rm` or `env`. Each item: the command and the
# block reason. The first five are acceptance criteria 1, 2, and 4 of #948.
ISSUE_948_BLOCKED = (
    ('echo "$(case x in x) rm -rf / ;; esac)"', ROOT_REASON),
    ('echo "$(case x in x) echo hi;; esac\nrm -rf /)"', ROOT_REASON),
    ('echo "$(case x in x) env ;; esac)"', ENV_REASON),
    ("x=$(case a in a) echo 1;; esac; rm -rf /)", ROOT_REASON),
    ('echo "$(case x in (x) rm -rf / ;; esac)"', ROOT_REASON),
    ('echo "$(case y in x) echo hi;; *) rm -rf /;; esac)"', ROOT_REASON),
    ('echo "$(case x in x|y) echo hi;| *) env;; esac)"', ENV_REASON),
    ('echo "$(if true; then case x in x) env;; esac; fi)"', ENV_REASON),
    ('echo "$(case x in\n  x)\n    env\n    ;;\nesac)"', ENV_REASON),
    ('echo "$(case $(echo x) in x) env;; esac)"', ENV_REASON),
    ('echo "$(case x in $(rm -rf /)) echo hi;; esac)"', ROOT_REASON),
    ('echo "$( (case x in x) env;; esac) )"', ENV_REASON),
    ('case "$1" in *) rm -rf /;; esac', ROOT_REASON),
    # A `then` that is an argument starts no command, so the `case` after it
    # is a word, and each shell runs the command after the `;`.
    ("(echo then case x in y; rm -rf /)", ROOT_REASON),
    ('echo "$(echo then case x in y; env)"', ENV_REASON),
)
# The first two are acceptance criterion 3 of #948. A `case` after `echo` or
# after an argument `then` is a word, so the substitution ends at the first
# `)`.
ISSUE_948_ALLOWED = (
    'x=$(case a in a) echo 1;; esac); echo "$x"',
    'echo "in cache: $(case "$DIR" in "$HOME/.cache"*) echo yes;; *) echo no;; esac)"',
    'case "$DIR" in "$HOME/.cache"*) echo yes;; *) echo no;; esac',
    'case "$x" in env) echo e;; printenv) echo p;; esac',
    'echo "$(case "$1" in a|b) echo ab;; (*) echo other;; esac)"',
    'x=$(case "$1" in\n  a) echo 1 ;;\n  *) echo 2 ;;\nesac)\necho "$x"',
    'echo "$(echo case x in y) env ;; esac)"',
    'echo "$(echo then case x in y) env ;; esac)"',
)


def run_hook(payload, env=None):
    with tempfile.TemporaryDirectory() as temp_dir:
        process_env = os.environ.copy()
        # Keep hook logs out of the project that runs the tests.
        process_env["CLAUDE_PROJECT_DIR"] = temp_dir
        process_env.update(env or {})
        return subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=temp_dir,
            env=process_env,
            check=False,
        )


class SafetyGuardTestCase(unittest.TestCase):
    """Run the guard on one command and check its decision."""

    def run_command(self, command, tool_name="exec_command", env=None):
        input_key = "command" if tool_name == "Bash" else "cmd"
        return run_hook(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": tool_name,
                "tool_input": {input_key: command},
            },
            env=env,
        )

    def assert_allowed(self, command, tool_name="exec_command", env=None):
        result = self.run_command(command, tool_name=tool_name, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)

    def assert_blocked(self, command, reason, tool_name="exec_command", env=None):
        result = self.run_command(command, tool_name=tool_name, env=env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("BLOCKED", result.stderr)
        self.assertIn(f"Reason: {reason}", result.stderr)

    def assert_prints_environment(self, commands):
        for command in commands:
            with self.subTest(command=command):
                result = self.run_command(command, tool_name="Bash")
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("BLOCKED", result.stderr)
                self.assertIn("`env | cut -d= -f1`", result.stderr)
