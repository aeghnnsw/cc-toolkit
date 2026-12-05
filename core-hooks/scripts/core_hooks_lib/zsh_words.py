"""Read the words of a zsh command for the zsh trap hook.

The functions find the end of a quoted string or of a `${...}` expansion,
remove the quotes of a word as zsh does, find the code that a command makes
zsh read again, such as the string of `eval`, and find an expansion whose
`~` flag turns on the GLOB_SUBST option.
"""
import os
import re
import shutil

from safety_guard import _find_backtick_end, _find_substitution_end, _shell_call


# Precommand modifiers, after which the next word is the command name.
PRECOMMANDS = {"-", "builtin", "command", "exec", "noglob"}
# A backslash escape of a `$'...'` string: an octal code, a `\x` code, or
# one character, such as `n` for a newline.
ANSI_ESCAPE_RE = re.compile(r"\\(?:([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|(.))", re.DOTALL)
ANSI_LETTERS = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n",
    "r": "\r", "t": "\t", "v": "\v",
}
# The characters after which a backslash in a "..." string is a quote.
DOUBLE_QUOTE_ESCAPES = {"$", "`", '"', "\\", "\n"}
# The start of an expansion that can have the `~` flag: `${`, its flags in
# parentheses, and the `^`, `=`, `~`, and `#` after them; or `$`, one or
# more `~`, and a name or a special parameter, with subscripts.
GLOB_SUBST_RE = re.compile(
    r"\$(?:\{(?:\([^)]*\))?([\^=~#]*)"
    r"|(~+)(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*#?$!-])(?:\[[^\]]*\])*)"
)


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


def _ansi_character(match):
    """Return the character of one backslash escape of a `$'...'` string."""
    octal, hexadecimal, other = match.groups()
    if octal or hexadecimal:
        return chr(int(octal, 8) if octal else int(hexadecimal, 16))
    return ANSI_LETTERS.get(other, other)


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


def code_string(words):
    """Return the code that the command `words` makes zsh read again as a
    command, or None.

    `words` are as written, from the command name on. Precommand modifiers,
    such as `builtin`, can come first. `eval` reads its arguments, joined
    with spaces; `trap` reads its first argument, after an optional `--`,
    when a signal comes; and `zsh -c` reads its command string. Other shells
    do no `=` expansion.
    """
    words = [unquote(word) for word in words]
    while words and words[0] in PRECOMMANDS:
        words = words[1:]
    if not words:
        return None
    name, arguments = words[0], words[1:]
    if name == "eval":
        return " ".join(arguments)
    if name == "trap":
        arguments = arguments[1:] if arguments[:1] == ["--"] else arguments
        return arguments[0] if arguments else None
    if os.path.basename(name) == "zsh":
        return _shell_call("zsh", arguments).command
    return None


def glob_subst_end(text, index):
    """Return the index after the expansion at `index` when its `~` flag
    turns on GLOB_SUBST, as in `${~x}` or `$~x`, or None.

    zsh then replaces a value that starts with `=` with the path of a
    command. An odd number of `~` turns the flag on. Flags can come first,
    as in `${(L)~x}`, and a `${...}` whose name is such an expansion counts
    too, as in `${${~x}:-a}`.
    """
    match = GLOB_SUBST_RE.match(text, index)
    if match is None:
        return None
    flags = match.group(1)
    if flags is None:
        return match.end() if len(match.group(2)) % 2 else None
    if flags.count("~") % 2 or glob_subst_end(text, match.end()) is not None:
        return _brace_end(text, index + 2) + 1
    return None
