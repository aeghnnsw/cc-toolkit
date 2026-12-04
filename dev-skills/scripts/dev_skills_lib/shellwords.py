"""The shell lexer of the dev-skills hooks.

The functions split a shell command into words and simple commands, as bash does. For a form that it cannot read, a
function that splits returns None, or None in place of a word, so that a hook can fail closed. split_words and the
functions that call it expand `$NAME`, `${NAME}`, and a leading `~`; literal_words and command_tokens expand nothing.
"""
from __future__ import annotations

import os

WRAPPER_SHELLS = frozenset({"bash", "sh", "zsh"})
# Commands that command_list does not read: a group, a reserved word of a compound command, and a builtin that
# changes variables or runs other code. After a word of LIST_ENDS, no later command runs.
UNREAD_COMMANDS = frozenset({"{", "}", "!", "if", "then", "elif", "else", "fi", "case", "esac", "for",
                             "select", "while", "until", "do", "done", "function", "time", "coproc",
                             "[[", "unset", "declare", "typeset", "local", "readonly", "read",
                             "readarray", "mapfile", "printf", "getopts", "eval", "source", ".",
                             "builtin", "command", "alias", "set", "shopt", "trap", "enable"})
LIST_ENDS = frozenset({"exit", "exec", "return", "logout"})


def shell_words(arguments, key, cwd):
    """Return the words of the shell command in `arguments` and the folder where it runs.

    The words are None when the command is not one simple command. A Codex
    `bash -lc <script>` wrapper gives the words of the script.
    """
    command = arguments.get(key)
    if isinstance(command, list) and all(isinstance(word, str) for word in command):
        words = list(command)
    elif isinstance(command, str):
        words = split_words(command)
    else:
        raise ValueError(f"the shell command is not a string: {key}")
    if words is not None and len(words) == 3 and words[0] in WRAPPER_SHELLS and words[1] in ("-c", "-lc"):
        words = split_words(words[2])
    workdir = arguments.get("workdir", arguments.get("Cwd"))
    if isinstance(workdir, str) and workdir:
        cwd = os.path.join(cwd, workdir) if cwd is not None else workdir
        cwd = cwd if os.path.isabs(cwd) else None
    return words, cwd


def literal_words(arguments, key):
    """Return the words of the shell command in `arguments` with POSIX quotes removed and nothing expanded, or None.

    They equal the words of shell_words only when no `$NAME` or `~` expansion changed a word, so a caller and the
    shell read each word in the same way.
    """
    import shlex

    def split(text):
        try:
            return shlex.split(text)
        except ValueError:
            return None

    command = arguments.get(key)
    words = list(command) if isinstance(command, list) else split(command) if isinstance(command, str) else None
    if (words is not None and len(words) == 3 and words[0] in WRAPPER_SHELLS and words[1] in ("-c", "-lc")
            and isinstance(words[2], str)):
        words = split(words[2])
    return words


def command_list(command, cwd):
    """Return the simple commands of a command list as (words, cwd) pairs, or None.

    A word is None when it cannot be known: it has an unquoted glob or brace,
    `~user`, or an unset variable. A command of assignments only, also after
    `export`, sets its variables for the later commands, unless it is in a
    pipeline or runs with `&`: bash runs those in a subshell. An assignment
    before a command word changes no word of that command, as in bash. After
    cd, pushd, popd, or a command word that is None, the cwd is None, so a
    relative path cannot resolve. The result is None for a `{` or `}` word,
    a command of UNREAD_COMMANDS, an `IFS` or `NAME+=` assignment, or an
    empty command before an operator, such as `;;`. The list ends at a
    command of LIST_ENDS.
    """
    tokens = command_tokens(command)
    if tokens is None:
        return None
    variables = {}
    commands = []
    raw = []
    previous = ";"
    for kind, text in tokens + [("op", None)]:
        if kind == "word":
            if text in ("{", "}"):
                return None
            raw.append(text)
            continue
        if not raw:
            if text not in ("\n", None):
                return None
            previous = text
            continue
        if raw[:1] == ["export"] and all(map(is_assignment, raw[1:])):
            prefix, rest = raw[1:], []
        else:
            count = 0
            while count < len(raw) and is_assignment(raw[count]):
                count += 1
            prefix, rest = raw[:count], raw[count:]
        if any(word.startswith("IFS=") for word in prefix) or rest and appends(rest[0]):
            return None
        if rest:
            words = [word_value(word, variables) for word in rest]
            if words[0] in UNREAD_COMMANDS:
                return None
            if words[0] in LIST_ENDS:
                break
            commands.append((words, cwd))
            if words[0] in (None, "cd", "pushd", "popd"):
                cwd = None
        elif previous not in ("|", "|&") and text not in ("|", "|&", "&"):
            for assignment in prefix:
                name, value = assignment.split("=", 1)
                variables[name] = word_value(value, variables) if value else ""
        raw, previous = [], text
    return commands


def command_tokens(command):
    """Split a command list into ("word", raw text) and ("op", operator) tokens, or return None.

    A word keeps its quotes and `$` expansions for split_words. The operators
    are ;, &, &&, ||, |, |&, and a new line. A comment, a redirect, its
    target word, and a file descriptor before it, as in `2>&1`, give no
    token. The result is None for a subshell, a command or process
    substitution, a here-document, a redirect with no target, or a quote that
    does not end.
    """
    tokens = []
    word = None
    target = False
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if char in "()`" or command.startswith("<<", index) and not command.startswith("<<<", index):
            return None
        if char in " \t\n;&|<>":
            if word is not None:
                if target:
                    target = False
                elif not (char in "<>" and "".join(word).isdigit()):
                    tokens.append(("word", "".join(word)))
                word = None
            if char in " \t":
                index += 1
            elif char in "<>" or command.startswith("&>", index):
                if target:
                    return None
                index += 1
                while index < length and command[index] in "<>&|":
                    index += 1
                target = True
            elif target:
                return None
            else:
                operator = command[index:index + 2] if command[index:index + 2] in ("&&", "||", "|&") else char
                tokens.append(("op", operator))
                index += len(operator)
            continue
        if char == "#" and word is None:
            end = command.find("\n", index)
            index = length if end < 0 else end
            continue
        if command.startswith("\\\n", index):
            index += 2
            continue
        start = index
        if char == "\\":
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                return None
            index = end + 1
        elif char == '"':
            index += 1
            while index < length and command[index] != '"':
                if command[index] == "`" or command.startswith("$(", index):
                    return None
                index += 2 if command[index] == "\\" else 1
            if index >= length:
                return None
            index += 1
        elif command.startswith("$(", index):
            return None
        elif command.startswith("${", index):
            end = command.find("}", index)
            if end < 0:
                return None
            index = end + 1
        else:
            index += 1
        if word is None:
            word = []
        word.append(command[start:index])
    if target and word is None:
        return None
    if word is not None and not target:
        tokens.append(("word", "".join(word)))
    return tokens


def appends(word):
    """Return whether `word` is a `NAME+=value` assignment."""
    name, sign, _ = word.partition("+=")
    return bool(sign) and name.isidentifier() and name.isascii()


def is_assignment(word):
    name, sign, _ = word.partition("=")
    return bool(sign) and name.isidentifier() and name.isascii()


def word_value(word, variables):
    """Return the value of one raw word after quote removal and expansion, or None.

    The word comes second, so that split_words does not read a value such as
    `S=x; python3 $S start`, the script of a shell wrapper, as an assignment.
    """
    values = split_words("_ " + word, variables)
    return values[1] if values is not None and len(values) == 2 else None


def split_words(command, variables=None):
    """Return the words of one simple shell command, or None.

    The result is None for a command list, a pipe, a redirect, `&`, a
    subshell, command or process substitution, an unquoted glob or brace,
    a comment, a leading variable assignment, an unset variable, or a quote
    that does not end. Quotes and backslashes are removed, and `$NAME`,
    `${NAME}`, and a leading `~` are expanded from this process's environment.
    A name in `variables` takes its value from there; a value of None is unset.
    """
    command = command.strip()
    words = []
    word = []
    in_word = False
    index = 0
    length = len(command)
    while index < length:
        char = command[index]
        if char in " \t":
            if in_word:
                words.append("".join(word))
                word = []
                in_word = False
            index += 1
            continue
        if char in "\n\r|&;<>()`*?[]{}" or (char in "#=" and not in_word):
            return None
        if char == "~" and not in_word:
            following = command[index + 1:index + 2]
            if following not in ("", "/", " ", "\t"):
                return None
            word.append(os.path.expanduser("~"))
            in_word = True
            index += 1
            continue
        in_word = True
        if char == "\\":
            if index + 1 >= length:
                return None
            word.append(command[index + 1])
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                return None
            word.append(command[index + 1:end])
            index = end + 1
        elif char == '"':
            index += 1
            while True:
                if index >= length:
                    return None
                char = command[index]
                if char == '"':
                    index += 1
                    break
                if char == "`":
                    return None
                if char == "\\" and command[index + 1:index + 2] in ('"', "\\", "$", "`"):
                    word.append(command[index + 1])
                    index += 2
                elif char == "$":
                    value, index = expand(command, index, quoted=True, variables=variables)
                    if value is None:
                        return None
                    word.append(value)
                else:
                    word.append(char)
                    index += 1
        elif char == "$":
            value, index = expand(command, index, quoted=False, variables=variables)
            # An unquoted expansion splits on spaces and globs in bash.
            if value is None or any(c in value for c in " \t\n*?[]{}"):
                return None
            word.append(value)
        else:
            word.append(char)
            index += 1
    if in_word:
        words.append("".join(word))
    if words and "=" in words[0] and words[0].split("=", 1)[0].isidentifier():
        return None
    return words


def expand(command, index, *, quoted, variables=None):
    """Expand the `$` at `command[index]`; return (value or None, next index)."""
    following = command[index + 1:index + 2]
    if following in ("", " ", "\t") or (quoted and following == '"'):
        return "$", index + 1
    if following == "{":
        end = command.find("}", index + 2)
        if end < 0:
            return None, index
        name, after = command[index + 2:end], end + 1
    else:
        end = index + 1
        while end < len(command) and (command[end].isalnum() or command[end] == "_"):
            end += 1
        name, after = command[index + 1:end], end
    if not name.isidentifier() or not name.isascii():
        return None, index
    value = variables[name] if variables is not None and name in variables else os.environ.get(name)
    return (value, after) if value is not None else (None, index)
