"""Shared code of the zsh trap hook tests: the loaded hook module, the runs of
zsh and of the hook, and the data tables that more than one test file uses."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "zsh_traps.py"
ZSH = shutil.which("zsh")


def load_hook_module():
    spec = importlib.util.spec_from_file_location("zsh_traps", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


zsh_traps = load_hook_module()


# Commands that zsh runs without an `=name` expansion.
EQUALS_SAFE = [
    "echo '=====' \"=====\" \\=====",
    "echo = a==b --opt=v foo=====bar",
    "SEP==; echo $SEP",
    "[ a = a ]",
    'a=x; [[ "$a" == x && $a == x ]] && echo same',
    "if [[ x == x ]]; then echo same; fi",
    "(( 1 == 1 )) && echo $(( 2 == 2 ))",
    "for (( i = 0; i == 0; i++ )); do echo $i; done",
    "cat <<'EOF'\n=====\nEOF",
    "cat <<EOF\n=====\nEOF",
    "echo hi # =====",
    "cat =(echo a) <(echo b)",
    "awk '$1 == 1' /dev/null",
    "echo \"$(cat <<'EOF'\nDone :) now `==` is quoted\nEOF\n)\"",
    "printf '%s\\n' \"$(cat <<'EOF'\n1) Compare with \"a == b\"\nEOF\n)\"",
    "echo $'it\\'s ==x'",
    # A backslash escapes a `'` in `$'...'`, and a line continuation joins
    # the operator line, so `==x` and `==a` are heredoc body data (#867).
    "echo $'a\\'b' && cat <<EOF\n==x\nEOF",
    "cat <<EOF \\\n| cat\n==a\nEOF",
    # Assignments after `time` with no command, redirection, or pipe after
    # them, and after a `time` that does not start the pipeline.
    "time x==y",
    "time x==q9 && echo ok",
    "echo a | time x==q9",
    "! time x==q9",
    # The body of a function, the command after `repeat N` or `coproc`, and
    # the list of `for x ( )`.
    "function f { [[ a == a ]] }; f",
    "function { [[ a == a ]] }",
    "repeat 1 (( 1 == 1 ))",
    "repeat 1 [[ a == a ]]",
    "coproc [[ a == a ]]",
    "for x (a==b) echo $x",
    "for x y (a==b c d) echo $x",
    "echo $(( (1) == 1 ))",
    # A heredoc body whose end word has a quote or a backslash, an escaped
    # substitution, body text, and a quoted word or a process substitution
    # in a substitution of a body.
    "cat <<'EOF'\n$(echo ==q9)\nEOF",
    "cat <<\"EOF\"\n$(echo ==q9)\nEOF",
    "cat <<\\EOF\n$(echo ==q9)\nEOF",
    "cat <<E\"O\"F\n$(echo ==q9)\nEOF",
    "cat <<$'EOF'\n$(echo ==q9)\nEOF",
    "cat <<EOF\n\\$(echo ==q9) \\`echo ==q8\\`\nEOF",
    "cat <<EOF\n${x:-==q9} ==q8\nEOF",
    "cat <<EOF\n$(echo \"==q9\" '==q8')\nEOF",
    "cat <<EOF\n$(cat <<'X'\n==q9\nX\n)\nEOF",
    "cat <<EOF\n$(cat =(echo hi))\nEOF",
    "cat >/dev/null <<EOF\n$$(echo ==q9)\nEOF",
    "cat <<'A'\n A\ncat <<B\n$(echo ==q9)\nB\nA",
    "cat <<-'A'\n\t A\ncat <<B\n$(echo ==q9)\nB\nA",
    # Heredoc end words.
    "cat <<=EOF\nhi\n=EOF",
    "cat <<-=EOF\n\thi\n\t=EOF",
    "cat << =EOF\nhi\n=EOF",
    # A lone `=`, a quoted or escaped `=`, and words that do not start
    # with `=`.
    "[[ = ]]",
    "[[ a = = ]]",
    'echo "${x:-==q9}" ${x:-"==q9"} ${x:-\\==q9}',
    'a=(\\=q9 "=q9")',
    'echo "="q9 {"=q9",b} x{=q9,b} {=q9}',
    # The word of `?` and of a pattern operator.
    "echo ${x#==q9}",
    "echo ${x:?==q9}",
    # No brace expansion in a scalar value, and no `:` parts outside an
    # assignment, or after a quoted `=`.
    "x={=q9,b}; echo $x",
    "echo a:=q9",
    'x=a:"="q9',
    'x="a:b"=q9',
    # A pattern group in a test, and no brace expansion in a test, a `case`
    # word or pattern, or a here-string.
    "[[ a == (b|c) ]]",
    "[[ a == (=q9|c) ]]",
    "[[ {=q9,b} == a ]]",
    "case {=q9,b} in *) echo m;; esac",
    "case x in {=q9,b}) echo m;; esac",
    "cat <<< {=q9,b}",
    # Expansions that are never empty, and a quoted substitution.
    "echo $#==q9 $?==q9 ${#x}==q9 $[1]==q9 $((1))==q9",
    "echo ${x:-'$(echo ==q9)'}",
]

# The Claude Code Bash safety check cannot read a zsh parameter flag, so it
# denies each command with a message about `rm` (#391). The value is the flag
# that the denial names.
FLAG_TRAPS = {
    "print -l ${(f)\"$(printf 'a\\nb')\"}": "${(f)...}",
    'x=a; echo "${(U)x}"': "${(U)...}",
    "lines=(${(@f)text})": "${(@f)...}",
    "for l in ${(f)text}; do echo $l; done": "${(f)...}",
    "echo $(echo ${(j:,:)arr})": "${(j:,:)...}",
    "[[ -n ${(f)x} ]] && echo y": "${(f)...}",
}

# Commands that the `echo` quoting skips, and the corrected command that the
# hook runs in their place for Claude Code and Codex (#670). Each word that
# names no command is a separator word, and the corrected command has no trap.
SEPARATOR_CORRECTIONS = {
    "for n in 1 2; do echo issue $n; echo ======; done":
        "for n in 1 2; do echo issue $n; echo \\======; done",
    'S=/bin/echo; "$S" a; echo ======; "$S" b': 'S=/bin/echo; "$S" a; echo \\======; "$S" b',
    "f=x; echo == $f | cat": "f=x; echo \\== $f | cat",
    "echo a; echo ===== # note": "echo a; echo \\===== # note",
    "printf '%s\\n' 'x; echo ====='; echo =====": "printf '%s\\n' 'x; echo ====='; echo \\=====",
    'x=$(echo a; echo =====); echo "$x"': 'x=$(echo a; echo \\=====); echo "$x"',
    'x=$(echo a # )\necho =====\n); echo "$x"': 'x=$(echo a # )\necho \\=====\n); echo "$x"',
    'x=$(case a in a)\necho =====\n;; esac); echo "$x"':
        'x=$(case a in a)\necho \\=====\n;; esac); echo "$x"',
    '[ "a" == "a" ] && echo same': '[ "a" \\== "a" ] && echo same',
    "[[ a == == ]] || echo differ": "[[ a == \\== ]] || echo differ",
}


def run_zsh(command, cwd, equals=True):
    """Run `command` with zsh's default options, or with NO_EQUALS."""
    return subprocess.run(
        [ZSH, "-f", *(() if equals else ("-o", "NO_EQUALS")), "-c", command],
        text=True,
        capture_output=True,
        cwd=cwd,
        check=False,
        timeout=30,
    )


def run_hook_input(input_text, shell="/bin/zsh", args=(), env=None):
    environment = os.environ.copy()
    environment["SHELL"] = shell
    if env:
        environment.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        input=input_text,
        text=True,
        capture_output=True,
        env=environment,
        check=False,
        timeout=30,
    )


def run_hook(command, shell="/bin/zsh", cwd=None, host=None, tool_input=None, env=None):
    payload = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {**(tool_input or {}), "command": command},
    }
    if cwd:
        payload["cwd"] = cwd
    return run_hook_input(
        json.dumps(payload), shell=shell,
        args=("--host", host) if host is not None else (), env=env,
    )
