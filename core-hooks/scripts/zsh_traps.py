#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///
"""Check a shell command for zsh traps and BSD tool traps before it runs.

Usage: `zsh_traps.py [--host claude|codex|antigravity]`, with the PreToolUse
payload as JSON on stdin. The hook runs only when the user's shell is zsh. It
reads the command as shell words; it is a heuristic, not a full zsh parser.

1. zsh replaces an unquoted word `=name` with the path of the command `name`.
   When no such command exists, as for `=====`, zsh stops the command line.
   An unquoted `${~name}` can give such a word.
2. zsh does not split an unquoted variable into words, as in `$PY x`.
3. zsh stops a command when an unquoted glob matches no file.
4. Claude Code denies a command with a zsh parameter flag, such as `${(f)x}`.
5. zsh can read a letter after `$NAME:` as a modifier of the variable.
6. A pipe to `tail` or `head` hides the exit status of a test command when
   the `pipefail` option is off.
7. BSD `head` rejects a count of 0, BSD `cat` has no GNU option such as `-A`,
   and on some macOS releases no `timeout` command is on `PATH`.

`claude`, `codex`: the hook prints JSON and exits 0. For a `Bash` payload, it
gives a changed command as `updatedInput`, under the conditions of
`_quote_echo_separators` (quoted `echo` separators) and `separator_correction`.
It denies each other command with trap 1, for `claude` with trap 4, and a
command that it cannot read. Each other trap is a warning to the agent.

`antigravity`: this host cannot warn without a block, and it takes no changed
command. So the hook writes nothing to stdout, and gives the block status and
the reason on stderr for trap 1, 2, or 5, for a command that it cannot read,
and for `echo` separators that it can quote. It skips traps 3, 6, and 7.
"""

import json
import os
import re
import shutil
import sys
from collections import namedtuple

from core_hooks_lib.command_wrappers import MAX_NESTED_SHELL_DEPTH
from core_hooks_lib.data_forms import remove_data_heredoc_bodies
from core_hooks_lib.heredoc_lexer import HEREDOC_MARK_RE as HEREDOC_RE
from core_hooks_lib.hook_errors import TURN_OFF_PLUGIN_STEPS
from core_hooks_lib.shell_lexer import UNREADABLE_REASON, UnreadableCommand
# The tests patch `_analyze` here, so each call below goes through this name.
from core_hooks_lib.zsh_analysis import Findings, analyze as _analyze, variable_name
# The tests read the two heredoc functions through this module.
from core_hooks_lib.zsh_tokens import (
    blank_heredoc_bodies as _blank_heredoc_bodies, spanned_tokens,
    zsh_body_end as _zsh_body_end,
)
from core_hooks_lib.zsh_words import matches_no_file, names_no_command
from hook_payload import ANTIGRAVITY, block_status, get_shell_command, host_argument


EQUALS_COMMAND_DENIAL = (
    "zsh trap: the unquoted word `{word}` starts with `=`, so zsh replaces "
    "it with the path of the command `{name}`. The command gets that path "
    "instead of the word, so the hook blocked the command. Quote the word, "
    "for example `'{word}'`. For the path of a command, use "
    "`$(command -v {name})`. To compare in `[ ]` or `test`, use one `=`."
)
GLOB_SUBST_DENIAL = (
    "zsh trap: the `~` flag of the unquoted expansion `{word}` turns on "
    "GLOB_SUBST, so zsh can replace a value that starts with `=` with the "
    "path of a command, or stop the command line. The hook cannot read the "
    "value, so it blocked the command. Leave out the `~`, or quote the "
    "expansion: `\"{word}\"`."
)
NESTING_DENIAL = (
    "zsh trap: the command nests substitutions more than {depth} levels "
    "deep, and the hook reads no deeper. The unread text holds an `=`, which "
    "can start a word that zsh replaces with the path of a command, so the "
    "hook blocked the command. Use fewer nested substitutions, for example "
    "by setting a variable first."
)
UNREAD_DENIAL = (
    "zsh trap: the hook cannot tell which lines zsh reads as code, because "
    "a heredoc operator line holds a part that the hook cannot read, or "
    "because it finds no `)` after the heredoc bodies of a command "
    "substitution. The unread text holds an `=`, which can start a word "
    "that zsh replaces with the path of a command, so the hook blocked the "
    "command. Close each quote, `$(`, "
    "`${`, and `$[` on the line of its heredoc operator, or write the "
    "heredoc text to a file first."
)
READ_ERROR_DENIAL = (
    "zsh trap: the hook failed to read the command ({error}), so it cannot "
    "tell whether zsh would stop the command line at an unquoted word that "
    "starts with `=`. The hook blocked the command. Write the command in a "
    "simpler form, and quote each word that starts with `=`. To turn off the "
    "core-hooks plugin, {steps}, then start a new session."
)
UNREADABLE_DENIAL = "zsh trap: the hook cannot read this command.\nReason: " + UNREADABLE_REASON
EQUALS_DENIAL = (
    "zsh trap: the unquoted word `{word}` starts with `=`, and no command "
    "`{name}` is on PATH. zsh would stop the whole command line at this "
    "word, after the commands before it had run, so the hook blocked the "
    "command. Quote the word, for example `'{word}'`. To compare in `[ ]` "
    "or `test`, use one `=`."
)
CORRECTED_COMMAND = (
    "Corrected command, with a backslash before the `=` of each unquoted "
    "word that names no command. Run it as it is:\n{command}"
)
# The denial gives the corrected command only for a command of at most this
# many characters, so that the message stays short.
MAX_CORRECTED_LENGTH = 1500
SPLIT_WARNING = (
    "zsh trap: zsh does not split the unquoted variable `{word}` into words. "
    "The value stays one command name or one argument. To keep a command in "
    "a variable, define a function. To split a value into words, run the "
    "commands in a script with `bash`."
)
GLOB_WARNING = (
    "zsh trap: the unquoted glob `{word}` matches no file. zsh stops the "
    "command that holds it with \"no matches found\", so that command did "
    "not run. When the command reads the pattern itself, quote the word, "
    "for example `'{word}'`. Otherwise, name files that exist."
)
FLAG_DENIAL = (
    "zsh trap: the Claude Code Bash safety check cannot read the zsh "
    "parameter flag `{flag}`. It denies the whole command with a message "
    "about `rm` operations, also when the command has no `rm`, so the hook "
    "blocked the command. To split a value into words, use `${{=list}}`, an "
    "array literal such as `files=(a b c)`, or a `while read -r line` loop."
)
MODIFIER_WARNING = (
    "zsh trap: zsh can read `:{letter}` in `${name}:{letter}` as a modifier "
    "of the variable `${name}`, such as `:A` for an absolute path or `:h` "
    "for its directory. A modifier changes the value with no error. Brace "
    "the variable: `${{{name}}}:{letter}`."
)
REWRITE_DENIAL = (
    "zsh trap: zsh reads an unquoted word that starts with `=` as the path "
    "of a command. No such command exists, so zsh would stop the command "
    "line at this word. Run this corrected command, which quotes the "
    "word:\n{command}"
)
# A simple `echo` command that the rewrite accepts: an optional -n, then
# ASCII label words and separators. A separator starts with at least two
# equals signs and can hold a label and trailing equals signs.
ECHO_COMMAND_RE = re.compile(
    r"[ \t]*echo(?:[ \t]+-n)?"
    r"(?:[ \t]+(?:[A-Za-z0-9_]+|={2,}(?:[A-Za-z0-9_]+=*)?))+[ \t]*"
)
SEPARATOR_RE = re.compile(r"={2,}[A-Za-z0-9_]*=*")
# Text that the analysis can read wrongly, so that it takes quoted text for a
# word: a `${...}` expansion, which can hold quotes; a `$'...'` string after
# an escaped `$`; and a backslash-newline, as in `[[\` at a line end. Also
# `eval`, which reads its words again after zsh removes the backslash.
UNSAFE_CORRECTION_RE = re.compile(r"\$\{|\$'|\\\n|\beval\b")
# Operators that join the commands of a list; None is an edge of the command.
LIST_OPERATORS = {None, ";", "&&", "||", "\n"}
# Quotes, escapes, expansions, and comments, which the tokenizer can read
# wrongly. With none of them, it splits a command at the right operators.
UNSAFE_SPLIT_RE = re.compile(r"""['"\\`$#]""")
PIPEFAIL_WARNING = (
    "zsh trap: the output of `{test}` goes through a pipe to `{pager}`. zsh "
    "gives a pipeline the exit status of its last command, so the pipeline "
    "can exit 0 when `{test}` fails. Start the command with "
    "`set -o pipefail;`."
)
HEAD_WARNING = (
    "BSD tool trap: BSD `head`, as on macOS, rejects the count 0 in "
    "`head {option}`. It prints \"illegal line count -- 0\" or \"illegal "
    "byte count -- 0\" and exits 1. To discard the output, redirect it to "
    "/dev/null. To print lines, give a count of 1 or more."
)
CAT_WARNING = (
    "BSD tool trap: BSD `cat`, as on macOS, has no option `{option}`, so "
    "the command fails with \"illegal option\". BSD `cat` accepts only "
    "-b, -e, -l, -n, -s, -t, -u, and -v. To show tabs and line ends, use "
    "`cat -vet`."
)
TIMEOUT_WARNING = (
    "BSD tool trap: no `timeout` command is on PATH, so the shell stops "
    "this command with \"command not found\". Some macOS releases have no "
    "`timeout`. Leave it out, and give the time limit to the tool that "
    "runs the command."
)


# One finding: the message for the agent, and whether the hook blocks the
# command, for example because zsh would stop the whole command line there.
Trap = namedtuple('Trap', 'message blocks')


def corrected_command(command, cwd=None, host=None, seen=None):
    """Return `command` with a backslash before the `=` of each `=name` word
    that names no command, or None.

    A backslash keeps the rest of each word, such as a `$name` expansion,
    which single quotes would stop. Returns None when no word needs a
    backslash, when `command` has more than MAX_CORRECTED_LENGTH characters,
    or when the hook blocks the corrected command. Also returns None for a
    command with a heredoc: the analysis can read a heredoc body as code,
    and a backslash in a body or in its end word changes the command.
    A dict `seen` gets the words that name no command as "missing".
    """
    if len(command) > MAX_CORRECTED_LENGTH or HEREDOC_RE.search(command):
        return None
    findings = Findings()
    _analyze(command, findings, 0)
    missing = [word for word in findings.equals_words if names_no_command(word.text)]
    starts = sorted({word.start for word in missing})
    if not starts or any(command[start] != "=" for start in starts):
        return None
    parts = []
    end = 0
    for start in starts:
        parts.extend((command[end:start], "\\"))
        end = start
    parts.append(command[end:])
    corrected = "".join(parts)
    if seen is not None:
        seen["missing"] = [word.text for word in missing]
    if any(trap.blocks for trap in zsh_traps(corrected, cwd, host)):
        return None
    return corrected


def separator_correction(command, cwd=None, host=None, seen=None):
    """Return the corrected command that the hook runs in place of
    `command`, or None.

    Each `=word` of `command` that names no command must be a separator
    word, such as `======`, and the check must find no trap in the corrected
    command, so that no other block or warning is lost. A command with text
    that the analysis can read wrongly gets None: a backslash in quoted text
    would change what the command prints. A dict `seen` gets the result of
    `corrected_command` as "corrected", for `_trap_message`.
    """
    if UNSAFE_CORRECTION_RE.search(command):
        return None
    seen = {} if seen is None else seen
    corrected = seen["corrected"] = corrected_command(command, cwd, host, seen)
    if corrected is None or not all(
        SEPARATOR_RE.fullmatch(word) for word in seen["missing"]
    ):
        return None
    # The check runs again: a file that a glob matched can be gone by now.
    return None if zsh_traps(corrected, cwd, host) else corrected


def _quote_echo_separators(command):
    """Quote missing-command separators in the simple echo commands of a list.

    A list joins commands with `;`, `&&`, `||`, or newlines; one command is
    a list too. An echo command must match `ECHO_COMMAND_RE`, with a list
    operator or an edge of the command on each side. Operators inside a
    `[[ ... ]]` test do not split it. Other commands stay as they are.

    The tokenizer is a heuristic, so the text up to the end of the last
    rewritten echo command must hold no quote, backslash, backtick, `$`, or
    `#`. A command with a heredoc anywhere gets None.
    """
    if HEREDOC_RE.search(command):
        return None
    edges = [(None, 0, 0)]
    condition = False
    for kind, token, start, end in spanned_tokens(command, []):
        if kind == "word" and token.text in ("[[", "]]"):
            condition = token.text == "[["
        elif kind == "operator" and not condition:
            edges.append((token, start, end))
    edges.append((None, len(command), len(command)))
    separators = []
    # The end of the last echo command with a separator.
    last_end = 0
    for (left, _, start), (right, end, _) in zip(edges, edges[1:]):
        if (
            left in LIST_OPERATORS and right in LIST_OPERATORS
            and ECHO_COMMAND_RE.fullmatch(command, start, end)
        ):
            words = list(SEPARATOR_RE.finditer(command, start, end))
            if words:
                separators.extend(words)
                last_end = end
    # Every equals word must qualify before any edit is made.
    if not separators or any(not names_no_command(word.group()) for word in separators):
        return None
    if UNSAFE_SPLIT_RE.search(command, 0, last_end):
        return None
    parts = []
    end = 0
    for word in separators:
        parts.extend((command[end:word.start()], "'", word.group(), "'"))
        end = word.end()
    parts.append(command[end:])
    return "".join(parts)


def zsh_traps(command, cwd=None, host=None):
    """Return one Trap for each zsh trap in `command`.

    A variable is a trap when it holds a quoted value with whitespace, such
    as `PY="uv run python"`, or when it is the only word of a `set` command
    or a `for` list, as in `set -- $pr`. An array is split in zsh too.
    `cwd` is the directory where the command runs. The glob check uses it
    unless the command changes the directory. `host` selects the checks,
    as the module docstring describes.
    """
    findings = Findings()
    # As in the guard's `main`, a quoted data heredoc body is not read (#924).
    _analyze(remove_data_heredoc_bodies(command), findings, 0)
    assignments = findings.assignments
    unsplit = [
        word for word in findings.variable_words
        if assignments.get(variable_name(word)) == "spaced"
    ]
    unsplit += [
        words[0] for words in findings.split_lists
        if len(words) == 1
        and variable_name(words[0])
        and assignments.get(variable_name(words[0])) != "array"
    ]
    # An `=word` or a GLOB_SUBST expansion, which starts with `$`.
    equals_words = [word.text for word in findings.equals_words if word.text[0] == "="]
    expansions = [word.text for word in findings.equals_words if word.text[0] == "$"]
    missing = [word for word in equals_words if names_no_command(word)]
    directory = None if findings.changes_directory else cwd
    glob_words = [] if host == ANTIGRAVITY else findings.glob_words
    unmatched = [word for word in glob_words if matches_no_file(word, directory)]
    traps = []
    if findings.flags and host == "claude":
        traps.append(Trap(FLAG_DENIAL.format(flag=findings.flags[0]), True))
    if missing:
        traps.append(Trap(EQUALS_DENIAL.format(word=missing[0], name=missing[0][1:]), True))
    elif equals_words:
        word = equals_words[0]
        traps.append(Trap(EQUALS_COMMAND_DENIAL.format(word=word, name=word[1:]), True))
    elif expansions:
        traps.append(Trap(GLOB_SUBST_DENIAL.format(word=expansions[0]), True))
    elif findings.too_deep:
        traps.append(Trap(NESTING_DENIAL.format(depth=MAX_NESTED_SHELL_DEPTH), True))
    elif findings.unread:
        traps.append(Trap(UNREAD_DENIAL, True))
    if unsplit:
        traps.append(Trap(SPLIT_WARNING.format(word=unsplit[0]), False))
    if unmatched:
        traps.append(Trap(GLOB_WARNING.format(word=unmatched[0]), False))
    if findings.modifiers:
        name, letter = findings.modifiers[0]
        traps.append(Trap(MODIFIER_WARNING.format(name=name, letter=letter), False))
    if findings.hidden_statuses and host != ANTIGRAVITY:
        test, pager = findings.hidden_statuses[0]
        traps.append(Trap(PIPEFAIL_WARNING.format(test=test, pager=pager), False))
    if findings.head_zero_counts and host != ANTIGRAVITY:
        traps.append(Trap(HEAD_WARNING.format(option=findings.head_zero_counts[0]), False))
    if findings.gnu_cat_options and host != ANTIGRAVITY:
        traps.append(Trap(CAT_WARNING.format(option=findings.gnu_cat_options[0]), False))
    if findings.timeout and host != ANTIGRAVITY and shutil.which("timeout") is None:
        traps.append(Trap(TIMEOUT_WARNING, False))
    return traps


def _trap_message(traps, command, cwd, host, seen=()):
    """Join the messages of `traps`. A denial ends with the corrected
    command of `corrected_command`, when there is one; `seen` can hold it
    as "corrected"."""
    message = "\n".join(trap.message for trap in traps)
    if not any(trap.blocks for trap in traps):
        return message
    try:
        if "corrected" in seen:
            corrected = seen["corrected"]
        else:
            corrected = corrected_command(command, cwd, host)
    except Exception:
        # The corrected command is optional; the denial stays without it.
        return message
    if corrected is None:
        return message
    return message + "\n" + CORRECTED_COMMAND.format(command=corrected)


def _working_directory(input_data):
    """Return the directory where the command runs, or None."""
    cwd = input_data.get("cwd")
    cwd = cwd if isinstance(cwd, str) and os.path.isdir(cwd) else None
    tool_input = input_data.get("tool_input", input_data.get("toolInput"))
    workdir = tool_input.get("workdir") if isinstance(tool_input, dict) else None
    if isinstance(workdir, str) and workdir:
        workdir = os.path.join(cwd or "", workdir)
        return workdir if os.path.isabs(workdir) and os.path.isdir(workdir) else None
    return cwd


def main():
    try:
        input_data = json.load(sys.stdin)
        command = get_shell_command(input_data)
        if not command or os.path.basename(os.environ.get("SHELL", "")) != "zsh":
            sys.exit(0)
        cwd = _working_directory(input_data)
        host = host_argument(sys.argv[1:])
    except Exception:
        # Without a command, the hook has nothing to check.
        sys.exit(0)
    read_failed = True
    try:
        traps = zsh_traps(command, cwd, host)
        read_failed = False
    except UnreadableCommand:
        traps = [Trap(UNREADABLE_DENIAL, True)]
    except Exception as error:
        # The check cannot tell whether zsh would stop the command line, so
        # it blocks the command: it fails closed.
        steps = TURN_OFF_PLUGIN_STEPS.get(host, TURN_OFF_PLUGIN_STEPS[None])
        reason = f"{type(error).__name__}: {error}"
        traps = [Trap(READ_ERROR_DENIAL.format(error=reason, steps=steps), True)]
    updated_input = corrected = None
    # What `separator_correction` computed, so that the denial reuses it.
    seen = {}
    try:
        # Claude Code and Codex take a rewrite only for a `Bash` payload.
        # Each other payload form gets the decision of the checks.
        if read_failed:
            pass
        elif (
            host in ("claude", "codex")
            and input_data.get("tool_name") == "Bash"
            and isinstance(input_data.get("tool_input"), dict)
        ):
            rewritten = _quote_echo_separators(command)
            if rewritten is not None and zsh_traps(rewritten, cwd, host):
                rewritten = None
            if rewritten is None and any(trap.blocks for trap in traps):
                rewritten = separator_correction(command, cwd, host, seen)
            if rewritten is not None:
                updated_input = dict(input_data["tool_input"], command=rewritten)
        elif host == ANTIGRAVITY:
            quoted = _quote_echo_separators(command)
            if quoted is not None and not zsh_traps(quoted, cwd, host):
                corrected = quoted
    except Exception:
        # The rewrite is optional; the decision of the checks stays.
        updated_input = corrected = None
    if host == ANTIGRAVITY:
        if corrected is not None:
            message = REWRITE_DENIAL.format(command=corrected)
        elif traps:
            message = _trap_message(traps, command, cwd, host)
        else:
            sys.exit(0)
        print(f"BLOCKED: {message}", file=sys.stderr)
        sys.exit(block_status(host))
    if updated_input is not None:
        output = {"hookEventName": "PreToolUse", "updatedInput": updated_input}
        # Codex requires allow to apply the rewrite; its normal execution
        # approval still runs. Claude must omit it to preserve permissions.
        if host == "codex":
            output["permissionDecision"] = "allow"
        print(json.dumps({"hookSpecificOutput": output}))
    elif traps:
        message = _trap_message(traps, command, cwd, host, seen)
        # Both hosts show `systemMessage` to the user as a notice, and give
        # PreToolUse `additionalContext` to the agent. A block shows its
        # reason to the user too; a warning reaches only the agent, because
        # the command runs and the user has no action to take.
        if any(trap.blocks for trap in traps):
            response = {
                "systemMessage": message,
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": message,
                },
            }
        else:
            response = {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "additionalContext": message,
                },
            }
        print(json.dumps(response))
    sys.exit(0)


if __name__ == "__main__":
    main()
