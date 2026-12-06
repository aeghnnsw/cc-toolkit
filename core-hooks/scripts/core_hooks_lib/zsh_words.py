"""Read the words of a zsh command for the zsh trap hook.

The functions find the end of a quoted string or of a `${...}` expansion,
remove the quotes of a word as zsh does, find the code that a command makes
zsh read again, such as the string of `eval`, tell whether a command makes
zsh read code from its standard input, find an expansion whose `~` flag
turns on the GLOB_SUBST option, tell whether `=name` names a command, and
tell whether a glob word matches no file.
"""
import glob
import os
import re
import shutil

from core_hooks_lib.shell_commands import (
    _reads_input_path, _shell_call, _sudo_runs_shell,
)
from core_hooks_lib.shell_lexer import _find_backtick_end, _find_substitution_end


# A backslash escape of a `$'...'` string, as zsh reads it: an octal code; a
# `\x`, `\u`, or `\U` code; a meta or control character, such as `\M-a` or
# `\C-j`; or one other character, such as `n` for a newline.
ANSI_ESCAPE_RE = re.compile(
    r"\\(?:([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})"
    r"|U([0-9A-Fa-f]{1,8})|(M-\\?)?(C-)?(.))",
    re.DOTALL,
)
ANSI_LETTERS = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
    "r": "\r", "t": "\t", "v": "\v",
}
# The characters after which a backslash in a "..." string is a quote.
DOUBLE_QUOTE_ESCAPES = {"$", "`", '"', "\\", "\n"}
# The `^`, `=`, `~`, and `#` signs after `${` and its flags.
BRACED_SIGNS_RE = re.compile(r"[\^=~#]*")
# The `^`, `=`, and `~` signs after an unbraced `$`, and the name or special
# parameter after them, with subscripts, as in `$~x[1]`.
UNBRACED_SIGNS_RE = re.compile(
    r"([\^=~]+)(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*#?$!-])(?:\[[^\]]*\])*"
)
# Parameter flags that take an argument between delimiters, as in
# `${(s:,:)x}`; `l` and `r` take up to three. The delimiter `(`, `[`, `{`,
# or `<` closes with its pair.
DELIMITED_FLAGS = set("gjlrsIZ_")
CLOSING_DELIMITERS = {"(": ")", "[": "]", "{": "}", "<": ">"}
# The expansion head that glob_subst_end reads has at most this many
# characters; a longer flag list counts as one that turns on GLOB_SUBST.
MAX_HEAD_LENGTH = 256
# A `{NAME}` word before a redirection, as in `{fd}>f`, names the file
# descriptor that zsh opens; it is no argument of the command.
NAMED_FD_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
# The whitespace and shell operators at which a word that a program runs as
# a command, as in `env -S 'zsh -f'` or `bash -c 'cd x && zsh'`, splits.
COMMAND_BREAK_RE = re.compile(r"[\s;&|()<>`]+")
GLOB_RE = re.compile(r"[*?]|\[[^\]]+\]")
# Quotes, escapes, expansions, and brace lists change what a glob matches,
# so the glob check skips a word that holds one.
UNMODELED_RE = re.compile(r"""['"\\$`{}()]""")


def _brace_end(text, index):
    """Return the index of the `}` that closes a `${` before `index`."""
    depth = 1
    while index < len(text):
        character = text[index]
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 2 if character == "\\" else 1
    return len(text)


def _single_quote_end(text, index):
    """Return the index of the `'` that closes a string opened before `index`.

    In `$'...'`, a backslash escapes the next character, such as `\'`.
    """
    ansi = text[index - 2:index - 1] == "$"
    while index < len(text):
        if ansi and text[index] == "\\":
            index += 2
        elif text[index] == "'":
            return index
        else:
            index += 1
    return len(text)


def _names_no_command(word):
    """Report whether `=name` names no command, so that zsh stops there.

    A name with a `/`, such as `=missing/path`, names a file: zsh stops
    there too when the file is no command.
    """
    return shutil.which(word[1:]) is None


def _is_glob(word):
    """Report whether `word` is an unquoted glob that the check can match."""
    return bool(GLOB_RE.search(word)) and not UNMODELED_RE.search(word)


def _matches_no_file(word, directory):
    """Report whether the glob `word` matches no file in `directory`.

    A word that starts with `-` is an option, such as `--include=*.md`, and
    matches no file. Without a known directory, and for a recursive `**`
    glob, the check reports no finding.
    """
    if word.startswith("-"):
        return True
    if not directory or "**" in word:
        return False
    # zsh negates a bracket with `^` or `!`; Python's glob only with `!`.
    word = os.path.expanduser(word).replace("[^", "[!")
    pattern = os.path.join(glob.escape(directory), word)
    return next(glob.iglob(pattern), None) is None


def _ansi_character(match):
    """Return the text of one backslash escape of a `$'...'` string."""
    octal, hexadecimal, short, long, meta, control, other = match.groups()
    number = octal or hexadecimal or short or long
    if number:
        code = int(number, 8 if octal else 16)
        return chr(code) if code <= 0x10FFFF else ""
    if not meta and not control:
        return ANSI_LETTERS.get(other, other)
    if control:
        other = "\x7f" if other == "?" else chr(ord(other) & 0x1F)
    return chr(ord(other) | 0x80) if meta else other


def _expansion_text_end(word, index):
    """Return the index after the `${...}`, `$(...)`, or backtick expansion
    at `index` of `word`, or None for another part."""
    if word.startswith("${", index):
        return _brace_end(word, index + 2) + 1
    if word.startswith("$(", index):
        end = _find_substitution_end(word, index + 2)
    elif word[index] == "`":
        end = _find_backtick_end(word, index + 1)
    else:
        return None
    return len(word) if end is None else end + 1


def unquote(word):
    """Return the shell word `word` after zsh removes its quotes.

    Expansions stay as written, with their quotes, because the hook cannot
    know their values.
    """
    parts = []
    double = False
    index = 0
    while index < len(word):
        character = word[index]
        end = _expansion_text_end(word, index)
        if end is not None:
            parts.append(word[index:end])
            index = end
            continue
        if character == '"':
            double = not double
        elif character == "\\":
            escaped = word[index + 1:index + 2]
            if double and escaped not in DOUBLE_QUOTE_ESCAPES:
                parts.append(character)
            parts.append("" if escaped == "\n" else escaped)
            index += 1
        elif not double and (character == "'" or word.startswith("$'", index)):
            start = index + (2 if character == "$" else 1)
            index = _single_quote_end(word, start)
            text = word[start:index]
            parts.append(ANSI_ESCAPE_RE.sub(_ansi_character, text) if character == "$" else text)
        else:
            parts.append(character)
        index += 1
    return "".join(parts)


def _zsh_arguments(arguments):
    """Return the arguments of zsh with each `--emulate MODE` as one word,
    so that `_shell_call`, which does not know this option, reads MODE as
    its value."""
    joined = []
    for argument in arguments:
        if joined and joined[-1] == "--emulate":
            joined[-1] += "=" + argument
        else:
            joined.append(argument)
    return joined


def _fd_word_readings(words):
    """Return the words of a command after quote removal, with and without
    each `{NAME}` word, which can name the file descriptor of a redirection
    after it."""
    words = [unquote(word) for word in words]
    return [words, [word for word in words if not NAMED_FD_RE.fullmatch(word)]]


def code_strings(words):
    """Yield the code that a word of the command `words` makes zsh read
    again as a command.

    `words` are as written, without redirections. `eval` reads its
    arguments, joined with spaces; `trap` runs one of its arguments when a
    signal comes, so the hook reads each; `emulate` reads the word after
    `-c`; and `zsh -c` reads its command string. Other shells do no `=`
    expansion. The hook reads such a word wherever it stands, because it
    cannot always tell which word is the command name, as after
    `exec -a NAME`, `repeat 3`, or `env`. It reads the words with and
    without each `{NAME}` word (see `_fd_word_readings`).
    """
    codes = []
    for words in _fd_word_readings(words):
        for position, name in enumerate(words):
            arguments = words[position + 1:]
            if name == "eval" and arguments:
                codes.append(" ".join(arguments))
            elif name == "trap":
                codes.extend(arguments)
            elif name == "emulate" and "-c" in arguments[:-1]:
                codes.append(arguments[arguments.index("-c") + 1])
            elif os.path.basename(name) == "zsh":
                command = _shell_call("zsh", _zsh_arguments(arguments)).command
                if command is not None:
                    codes.append(command)
    yield from dict.fromkeys(codes)


def reads_input_code(words):
    """Report whether a word of the command `words` makes zsh read code
    from its standard input.

    `words` are as written, without redirections. A reader is `zsh` (see
    `_zsh_reads_input`); `source` or `.` with a file that can be its input,
    such as `/dev/stdin` (see `_reads_input_path`); or `sudo` with an option
    that runs the user's shell, which is zsh. As in `code_strings`, the hook
    reads such a word wherever it stands, with and without each `{NAME}`
    word. A program such as `env -S` or `bash -c` can run a word as a
    command, so the hook also reads the parts of each word, split at
    whitespace and shell operators.
    """
    readings = _fd_word_readings(words)
    readings += [
        [part for word in reading for part in COMMAND_BREAK_RE.split(word) if part]
        for reading in readings
    ]
    return any(_reading_reads_input(reading) for reading in readings)


def _reading_reads_input(words):
    """Do the work of `reads_input_code` for one reading of the words."""
    for position, name in enumerate(words):
        arguments = words[position + 1:]
        if name in ("source", "."):
            operands = arguments[1:] if arguments[:1] == ["--"] else arguments
            if operands and _reads_input_path(operands[0]):
                return True
        elif name == "sudo" and _sudo_runs_shell(arguments):
            return True
        elif os.path.basename(name) == "zsh" and _zsh_reads_input(_zsh_arguments(arguments)):
            return True
    return False


def _zsh_reads_input(arguments):
    """Report whether `zsh <arguments>` can read code from its standard input.

    zsh with no `-c` reads its input with `-s`, with no script operand, or
    with an operand that can be its input. An option by name, such as
    `-o shinstdin` or `--shin-stdin`, can turn on the same mode and make the
    operand an argument, so with an operand, zsh counts as a reader when an
    option word before it names an option.
    """
    call = _shell_call("zsh", arguments)
    if call.has_command:
        return False
    if call.reads_stdin or call.operand is None or _reads_input_path(call.operand):
        return True
    return any(
        option.startswith(("-", "+")) and option not in ("-", "--")
        and (option.startswith("--") or "o" in option[1:])
        for option in arguments[:arguments.index(call.operand)]
    )


def _head_positions(text, index):
    """Return the indices of the characters of `text` from `index` on, at
    most MAX_HEAD_LENGTH of them, without each backslash-newline, which zsh
    removes first."""
    positions = []
    while index < len(text) and len(positions) < MAX_HEAD_LENGTH:
        if text.startswith("\\\n", index):
            index += 2
            continue
        step = 2 if text[index] == "\\" else 1
        positions.extend(range(index, min(index + step, len(text))))
        index += step
    return positions


def _flags_end(head, index):
    """Return the index after the `(...)` flags at `index` of `head`, or
    None when they do not end there."""
    index += 1
    while index < len(head):
        flag = head[index]
        index += 1
        if flag == ")":
            return index
        count = 3 if flag in "lr" else int(flag in DELIMITED_FLAGS)
        opening = head[index:index + 1]
        while count and opening and head.startswith(opening, index):
            closing = head.find(CLOSING_DELIMITERS.get(opening, opening), index + 1)
            if closing < 0:
                return None
            index, count = closing + 1, count - 1
    return None


def glob_subst_end(text, index):
    """Return the index after the expansion at `index` when its `~` flag
    turns on GLOB_SUBST, as in `${~x}` or `$~x`, or None.

    zsh then replaces a value that starts with `=` with the path of a
    command. An odd number of `~` turns the flag on. `^` and `=` signs and
    flags in parentheses can come with it, as in `$=~x` or `${(s:,:)~x}`,
    and a `${...}` whose name is such an expansion counts too, as in
    `${${~x}:-a}`. Flags that do not end in the head count as such a flag.
    """
    if not text.startswith("$", index):
        return None
    positions = _head_positions(text, index)
    head = "".join(text[position] for position in positions)
    if head.startswith("${"):
        start = _flags_end(head, 2) if head.startswith("(", 2) else 2
        if start is not None:
            signs = BRACED_SIGNS_RE.match(head, start)
            if signs.group().count("~") % 2 == 0 and glob_subst_end(head, signs.end()) is None:
                return None
        return _brace_end(text, positions[1] + 1) + 1
    signs = UNBRACED_SIGNS_RE.match(head, 1)
    if signs is None or signs.group(1).count("~") % 2 == 0:
        return None
    return positions[signs.end() - 1] + 1
