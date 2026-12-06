"""Find the end of a command substitution, and the `case` patterns of a text.

zsh and bash 4 or later read a `case` form in a `$(...)`: the `)` that ends a
pattern ends no substitution, and no shell runs a pattern as a command. The
shell lexer reads each substitution end from here, and the safety guard
removes the patterns before its checks split a text into commands.
"""
from core_hooks_lib.command_wrappers import CONTROL_PREFIXES


# A word ends before one of these characters.
WORD_BREAKS = " \t\n;&|()<>"
# After one of these words, the next word starts a command, so a `case`
# there opens a `case` form. The separators that end a branch of a `case`
# come next: bash reads `;;&` and `;&`, and zsh `;&` and `;|`.
CASE_PREFIXES = CONTROL_PREFIXES | {"time"}
CASE_BRANCH_ENDS = (";;&", ";;", ";&", ";|")


def find_backtick_end(command, start):
    index = start
    while index < len(command):
        if command[index] == "\\":
            index += 2
        elif command[index] == "`":
            return index
        else:
            index += 1
    return None


def find_substitution_end(command, start, case_patterns=True):
    """Return the index of the `)` that ends the commands from `start` on,
    as in `$(...)`, or None when no `)` ends them.

    A `)` that ends a `case` pattern ends no commands, as in zsh and bash 4
    or later. With `case_patterns` false, the first `)` that closes no `(`
    ends them, as bash 3.2 reads a `)` in a heredoc body (#479).
    """
    if case_patterns:
        return _command_list_end(command, start, None)
    return _paren_end(command, start)


def without_case_patterns(command):
    """Return `command` with each `case` pattern outside a substitution
    changed to spaces and its `)` to `;`, so that the checks read the
    commands of each branch, and no pattern as a program (#948)."""
    spans = []
    _command_list_end(command, 0, spans)
    characters = list(command)
    for start, end in spans:
        characters[start:end] = " " * (end - start)
        characters[end] = ";"
    return "".join(characters)


def _command_list_end(command, index, spans):
    """Do the work of `find_substitution_end`. Unless `spans` is None, add
    (start, end) of each `case` pattern outside a substitution to it, where
    `end` is the index of the `)` after the pattern.

    Each open `case` is [state, start of its pattern]. The state is
    "subject", "in", "start" before a pattern, "pattern", or "body".
    `frames` holds the open `case` forms of each open subshell.
    """
    frames = [[]]
    command_start = True
    word = None
    while index < len(command):
        cases = frames[-1]
        state = cases[-1][0] if cases else None
        character = command[index]
        end = _word_part_end(command, index, word is not None, state)
        if end is None and character not in WORD_BREAKS:
            end = index + 1
        if end is not None:
            if word is None:
                word = index
                if state == "start":
                    cases[-1] = ["pattern", index]
            index = end
            continue
        if word is not None:
            command_start = _read_case_word(command[word:index], word, cases, command_start)
            word = None
            state = cases[-1][0] if cases else None
        if state in ("subject", "in") and character not in " \t\n":
            cases.pop()  # not a `case` form that the guard reads
            state = cases[-1][0] if cases else None
        if state in ("start", "pattern"):
            if character == "(" and state == "start":
                cases[-1] = ["pattern", index]
            elif character == ")":
                if spans is not None:
                    spans.append((cases[-1][1] if state == "pattern" else index, index))
                cases[-1][0] = "body"
                command_start = True
            index += 1
            continue
        if character == ")" and len(frames) == 1:
            return index
        if character in "()":
            if character == "(":
                frames.append([])
            else:
                frames.pop()
            index, command_start = index + 1, character == "("
            continue
        branch_end = state == "body" and next(
            (ending for ending in CASE_BRANCH_ENDS if command.startswith(ending, index)),
            None,
        )
        if branch_end:
            cases[-1][0] = "start"
            index += len(branch_end)
            continue
        command_start = character in ";&|\n" or command_start and character in " \t"
        index += 1
    return None


def _read_case_word(text, start, cases, command_start):
    """Change the state of the open `case` forms for the word `text` at the
    index `start`, and return whether the next word starts a command."""
    state = cases[-1][0] if cases else None
    if state == "subject":
        cases[-1][0] = "in"
    elif state == "in":
        if text == "in":
            cases[-1][0] = "start"
        else:
            cases.pop()  # such as the zsh form `case WORD { ... }`
    elif state == "pattern":
        if text == "esac" and cases[-1][1] == start:
            cases.pop()
    elif command_start and text == "case":
        cases.append(["subject", None])
    elif command_start and text == "esac" and state == "body":
        cases.pop()
    else:
        return text in CASE_PREFIXES
    return False


def _word_part_end(command, index, in_word, state):
    """Return the index after the escape, quote, or substitution at
    `command[index]`, or None for another character. A `(` in a word or a
    pattern opens an array, a function, or a glob, as in `@(a|b)`. A part
    that does not close runs to the end of `command`."""
    character = command[index]
    if character == "\\":
        return index + 2
    if character == "'":
        end = command.find("'", index + 1)
    elif character == '"':
        return _double_quote_end(command, index + 1)
    elif character == "`":
        end = find_backtick_end(command, index + 1)
    elif command.startswith(("$(", "<(", ">("), index):
        end = _command_list_end(command, index + 2, None)
    elif character == "(" and (in_word or state == "pattern"):
        end = _paren_end(command, index + 1)
    else:
        return None
    return len(command) if end is None or end < 0 else end + 1


def _double_quote_end(command, index):
    """Return the index after the `"` that ends the quoted text from `index`
    on; a `$(...)` or backtick part in the text can hold a `"`."""
    while index < len(command):
        if command[index] == '"':
            return index + 1
        if command[index] == "\\":
            index += 2
        elif command[index] == "`" or command.startswith("$(", index):
            index = _word_part_end(command, index, True, None)
        else:
            index += 1
    return len(command)


def _paren_end(command, start):
    """Return the index of the first `)` from `start` on that closes no
    `(`, outside quotes and backticks, or None."""
    depth = 1
    quote = None
    index = start
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            index += 2
            continue
        if character == "'" and quote != '"':
            quote = None if quote == "'" else "'"
            index += 1
            continue
        if character == '"' and quote != "'":
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if quote is not None:
            index += 1
            continue
        if character == "`":
            end = find_backtick_end(command, index + 1)
            if end is None:
                return None
            index = end + 1
            continue
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None
