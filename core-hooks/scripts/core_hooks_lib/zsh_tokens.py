"""Split a zsh command text into tokens, and find the `=name` words of a word.

`spanned_tokens` yields the words and operators of a text, and adds the code
of each substitution to a list of bodies. `equals_words_in` returns each `=`
of a word that zsh reads as the start of an `=name` word. The reader is a
heuristic, not a full zsh parser; `zsh_analysis` reads its tokens.
"""
import re
from collections import namedtuple

from core_hooks_lib.command_wrappers import CONTROL_PREFIXES
from core_hooks_lib.heredoc_lexer import body_end_line, split_heredoc_bodies
from core_hooks_lib.shell_lexer import find_backtick_end, find_substitution_end
from core_hooks_lib.substitution_ends import WORD_BREAKS
from core_hooks_lib.zsh_words import brace_end, glob_subst_end, single_quote_end


# Words after which the next word is a command, e.g. `if`, `do`, or `!`.
COMMAND_PREFIXES = CONTROL_PREFIXES | {"coproc", "nocorrect", "time"}
OPERATOR_RE = re.compile(r";;&?|;&|;\||;|\|&|\|\||\||&&|&|\n|\(|\)")
# Redirections, including the zsh forms with `|` or `!`, such as `>!`.
REDIRECTION_RE = re.compile(
    r"\d*(?:<<<|<<-?|<>|<&|<|&>>?[|!]?|>>&?[|!]?|>&?[|!]?)"
)
# A `$` expansion of a name or of a special parameter, such as `$x`, `$1`,
# or `$x[1]`.
NAME_EXPANSION_RE = re.compile(
    r"\$(?:[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])*|[0-9@*#?$!-])"
)
# Expansions that always give text: `$#`, `$?`, `$$`, `$[...]`, and the
# length `${#name}`. `$((` gives text when it is arithmetic.
NEVER_EMPTY_RE = re.compile(r"\$(?:[#?$]|\[|\{#[A-Za-z_][A-Za-z0-9_]*\})")
# One shell word as written, quotes included. `quoted_space` is true when a
# quoted or escaped part of the word holds whitespace, as in
# `"uv run python"`; text inside `$(...)` does not count.
Word = namedtuple('Word', 'text quoted_space')
# One unquoted word that starts with `=`, or an expansion that turns on
# GLOB_SUBST, such as `${~x}`, and the index of its start in the whole
# command. The index is correct only for a command with no heredoc, because
# the analysis reads the command without its heredoc bodies, and reads the
# substitutions of a body apart from the command.
EqualsWord = namedtuple('EqualsWord', 'start text')


def _double_quote_end(text, index, bodies):
    """Read a "..." string whose text starts at `index`.

    Returns the index after the closing `"`, and whether the string holds
    whitespace outside its command substitutions.
    """
    space = False
    while index < len(text):
        character = text[index]
        if character == "\\":
            index += 2
        elif character == '"':
            return index + 1, space
        elif character == "`" or text.startswith("$(", index):
            index = substitution_end(text, index, bodies, command=True)
        else:
            space = space or character.isspace()
            index += 1
    return len(text), space


def substitution_end(text, index, bodies, command=True):
    """Skip a backtick, `$(`, `$((`, `=(`, `<(`, or `>(` part of a word.

    Adds (start, text) of each command to `bodies`, so that it can be read
    as a command; `start` is the index of the text in `text`. When
    `_command_end` finds no end, it adds (start, None) instead: the text
    from `start` is unread. `$((` arithmetic is not a command, but
    a command substitution in it is. With `command` false, the part is the
    elements of an array assignment, which `zsh_analysis._record_array` reads.
    """
    if text[index] == "`":
        end = find_backtick_end(text, index + 1)
        if end is None:
            return len(text)
        bodies.append((index + 1, text[index + 1:end]))
        return end + 1
    if not command:
        end = find_substitution_end(text, index + 2)
        return len(text) if end is None else end + 1
    if text[index] == "$" and text.startswith("((", index + 1):
        end = _arithmetic_end(text, index + 1)
        if end is not None:
            nested_bodies(text, index + 3, end - 2, bodies, quotes=False)
            return end
    end = _command_end(text, index + 2)
    if end is None:
        bodies.append((index + 2, None))
        return len(text)
    bodies.append((index + 2, text[index + 2:end]))
    return end + 1


def _arithmetic_end(text, index):
    """Return the index after the `))` of the `((` at `index`, or None.

    zsh reads `((` as arithmetic only when the inner `(` closes with `))`.
    Otherwise, as in `((echo a) ; echo b)`, the parentheses are a subshell
    in a subshell, or a command substitution that starts with a subshell.
    """
    inner = find_substitution_end(text, index + 2)
    if inner is None or not text.startswith(")", inner + 1):
        return None
    return inner + 2


def nested_bodies(text, start, end, bodies, quotes=True):
    """Add the command substitutions in text[start:end], the inside of
    arithmetic or of a `${...}` expansion, to `bodies`.

    zsh runs them, as in `${x:-$(cmd)}`, but not in single quotes. With
    `quotes` false, as in arithmetic or a heredoc body, a `'` is text.
    `$$` is the process ID, so a `(` after it starts no substitution.
    """
    index = start
    while index < end:
        if text[index] == "`" or text.startswith("$(", index):
            index = substitution_end(text, index, bodies)
        elif text.startswith("$$", index):
            index += 2
        elif quotes and text[index] == "'":
            index = single_quote_end(text, index + 1) + 1
        else:
            index += 2 if text[index] == "\\" else 1


def _command_end(text, start):
    """Return the index of the `)` that ends the commands that start at
    `start`, as in `$(...)`, or None.

    A `)` that ends a `case` pattern does not end the commands, and neither
    does a `)` in a heredoc body, which is data. Also returns None when the
    text holds a heredoc operator that the split cannot read, because the
    search then cannot tell which lines are body data.
    """
    blanked = blank_heredoc_bodies(text[start:])
    if blanked is None:
        return None
    depth = 0
    # The state of each open `case`: "word", "in", "pattern", or "body".
    cases = []
    command_start = True
    for kind, token, token_start, _ in spanned_tokens(blanked, []):
        state = cases[-1] if cases else None
        if kind == "operator":
            if state == "pattern":
                if token == ")":
                    cases[-1] = "body"
                    command_start = True
                continue
            if state == "body" and token in (";;", ";&", ";;&", ";|"):
                cases[-1] = "pattern"
            elif token == "(":
                depth += 1
            elif token == ")":
                if depth == 0:
                    return start + token_start
                depth -= 1
            command_start = True
            continue
        if kind != "word":
            command_start = False
            continue
        word = token.text
        if state == "word":
            cases[-1] = "in"
        elif state == "in":
            cases[-1] = "pattern"
        elif state == "pattern":
            if word == "esac":
                cases.pop()
        elif command_start and word == "case":
            cases.append("word")
        elif command_start and word == "esac" and state == "body":
            cases.pop()
        command_start = word in COMMAND_PREFIXES
    return None


def blank_heredoc_bodies(text):
    """Replace each heredoc body line of `text`, and the line that ends the
    body, with spaces.

    The bodies are those that `split_heredoc_bodies(text, zsh_body_end)`
    removes, so a body that never ends stays code. So when the split
    of `analyze` has already removed a body, its operator finds no end
    line here, and the text after the operator stays code. Unlike the
    split, this keeps every index of `text`. Returns None when the split
    stops at an operator that it cannot read.
    """
    lines = text.split("\n")

    def body_end(split_lines, start, words, operator):
        end = zsh_body_end(split_lines, start, words, operator)
        if end is not None:
            for index in range(start, end + 1):
                lines[index] = " " * len(lines[index])
        return end

    unread = split_heredoc_bodies(text, body_end)[2]
    return None if unread is not None else "\n".join(lines)


def _read_word(text, index, bodies):
    """Read the word at `index`; return the Word and the index after it."""
    start = index
    quoted_space = False
    while index < len(text):
        character = text[index]
        if character == "\\":
            quoted_space = quoted_space or text[index + 1:index + 2].isspace()
            index += 2
        elif character == "'":
            end = single_quote_end(text, index + 1)
            quoted_space = quoted_space or any(
                c.isspace() for c in text[index:end]
            )
            index = end + 1
        elif character == '"':
            index, space = _double_quote_end(text, index + 1, bodies)
            quoted_space = quoted_space or space
        elif character == "`":
            index = substitution_end(text, index, bodies, command=True)
        elif text.startswith("(", index + 1) and (
            character in "$=" or (character in "<>" and index == start)
        ):
            # `name=(...)` assigns an array; `=(...)` at the start of a word
            # is zsh process substitution.
            command = character != "=" or index == start
            index = substitution_end(text, index, bodies, command)
        elif text.startswith("${", index):
            end = brace_end(text, index + 2)
            nested_bodies(text, index + 2, end, bodies)
            index = end + 1
        elif character in WORD_BREAKS:
            break
        else:
            index += 1
    return Word(text[start:index], quoted_space), index


def spanned_tokens(text, bodies):
    """Yield (kind, token, start, end) for each token of `text`.

    The kind and token are ("word", Word), ("operator", text),
    ("redirection", text), or ("arithmetic", text); `text[start:end]` is the
    token.
    """
    index = 0
    while index < len(text):
        character = text[index]
        start = index
        if character in " \t":
            index += 1
        elif text.startswith("\\\n", index):
            index += 2
        elif character == "#":
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
        elif text.startswith("((", index) and (end := _arithmetic_end(text, index)):
            # A `((` that is no arithmetic is read as two `(` operators.
            index = end
            nested_bodies(text, start + 2, index - 2, bodies, quotes=False)
            yield "arithmetic", text[start:index], start, index
        elif character in "<>" and text.startswith("(", index + 1):
            word, index = _read_word(text, index, bodies)
            yield "word", word, start, index
        elif REDIRECTION_RE.match(text, index):
            match = REDIRECTION_RE.match(text, index)
            index = match.end()
            yield "redirection", match.group(), start, index
        elif OPERATOR_RE.match(text, index):
            match = OPERATOR_RE.match(text, index)
            index = match.end()
            yield "operator", match.group(), start, index
        else:
            word, index = _read_word(text, index, bodies)
            yield "word", word, start, index


def end_of_expansion(text, index):
    """Return the index after the expansion at `index`: a backtick command,
    `$(...)`, `$((...))`, `${...}`, `$[...]`, or `$name`. Returns None when
    no expansion starts at `index`."""
    if text[index] == "`" or text.startswith("$(", index):
        return substitution_end(text, index, [])
    if text.startswith("${", index):
        return brace_end(text, index + 2) + 1
    if text.startswith("$[", index):
        end = text.find("]", index)
        return None if end < 0 else end + 1
    match = NAME_EXPANSION_RE.match(text, index)
    return match.end() if match else None


def _part_end(text, index):
    """Return the index after the quoted string, expansion, escaped
    character, or other character at `index`."""
    character = text[index]
    if character == "\\":
        return index + 2
    if character == "'":
        return single_quote_end(text, index + 1) + 1
    if character == '"':
        return _double_quote_end(text, index + 1, [])[0]
    if character in "$`":
        return end_of_expansion(text, index) or index + 1
    return index + 1


def _only_expansions(text, start, end):
    """Report whether text[start:end], the inside of a "..." string, holds
    only expansions."""
    index = start
    while index < end:
        index = end_of_expansion(text, index) if text[index] in "$`" else None
        if index is None:
            return False
    return True


def _empty_part_end(text, index):
    """Return the index after a part of a word that can expand to nothing,
    such as `""`, `$''`, `$x`, `"$x"`, `$(cmd)`, or a backslash-newline, or
    None when the part at `index` is literal text or an expansion that always
    gives text, such as `$#` or `$((1))`."""
    if text.startswith(('""', "''", "\\\n"), index):
        return index + 2
    if text.startswith("$''", index):
        return index + 3
    if NEVER_EMPTY_RE.match(text, index) or (
        text.startswith("$((", index) and _arithmetic_end(text, index + 1) is not None
    ):
        return None
    if text[index] == '"':
        end = _double_quote_end(text, index + 1, [])[0]
        return end if _only_expansions(text, index + 1, end - 1) else None
    if text[index] in "$`":
        return end_of_expansion(text, index)
    return None


def _brace_alternatives(text, index, end):
    """Return the (start, end) span of each alternative of the brace
    expansion `{a,b}` at `index`, and the index of its `}`. Returns None
    when the `{` starts no list."""
    depth = 0
    commas = []
    position = index + 1
    while position < end:
        character = text[position]
        if character == "{":
            depth += 1
        elif character == "}":
            if depth == 0:
                if not commas:
                    return None
                bounds = [index, *commas, position]
                return [(a + 1, b) for a, b in zip(bounds, bounds[1:])], position
            depth -= 1
        elif character == "," and depth == 0:
            commas.append(position)
        position = _part_end(text, position)
    return None


def _leading_equals(text, spans, braces=True, memo=None):
    """Return (index, end) of the `=` that zsh reads as the start of
    `=name` in one word, or None; the `=` belongs to text[index:end]. An
    expansion that turns on GLOB_SUBST, such as `${~x}`, is text[index:end] then.

    `spans` are the (start, end) parts of `text` that zsh joins into the
    word. The `=` counts when only parts that can expand to nothing come
    before it, such as `""`, `$x`, or `$(cmd)`: zsh expands it when they
    are empty, and the check cannot know their values. With `braces`, brace
    expansion can put the `=` first, as in `{=a,b}` or `{a,}=b`. A lone `=`
    and the process substitution `=(` stay words. `memo` keeps the result for
    each list of spans, so that many brace lists with empty alternatives, as
    in `{,}{,}{,}a`, take linear time.
    """
    memo = {} if memo is None else memo
    key = tuple(spans)
    if key not in memo:
        memo[key] = _first_equals(text, spans, braces, memo)
    return memo[key]


def _first_equals(text, spans, braces, memo):
    """Do the work of `_leading_equals` for one list of spans."""
    if not spans:
        return None
    (index, end), rest = spans[0], spans[1:]
    while index < end:
        if text[index] == "=":
            following = text[index + 1:end] or "".join(text[a:b] for a, b in rest)
            return (index, end) if following and following[0] != "(" else None
        if text[index] == "{" and braces:
            found = _brace_alternatives(text, index, end)
            if found is None:
                return None
            alternatives, close = found
            for start, stop in alternatives:
                result = _leading_equals(
                    text, [(start, stop), (close + 1, end), *rest], braces, memo
                )
                if result is not None:
                    return result
            return None
        if (expansion_end := glob_subst_end(text, index)) is not None:
            return index, expansion_end
        index = _empty_part_end(text, index)
        if index is None:
            return None
    return _leading_equals(text, rest, braces, memo)


def _part_starts(text, start, end):
    """Yield the index where each part after a `:` of the assignment value
    text[start:end] starts, outside braces and expansions.

    zsh also splits the value at a quoted or escaped `:`. A part that starts
    in quotes holds the rest of the quoted text, so only a `:` at the end of
    the quoted text starts a part that can start with `=`, as in `"a:"=b`.
    """
    index = start
    depth = 0
    while index < end:
        character = text[index]
        following = _part_end(text, index)
        if character == "{":
            depth += 1
        elif character == "}":
            depth = max(depth - 1, 0)
        elif depth == 0 and (
            character == ":" or text.startswith("\\:", index)
            or character in "'\"" and text[index + 1:following - 1].endswith(":")
        ):
            yield following
        index = following


def equals_words_in(text, base, start=0, end=None, colon=False, braces=True):
    """Return an EqualsWord for each `=` that zsh reads as `=name` in the
    word text[start:end]; `base` is the index of `text` in the whole command.

    With `colon`, as in an assignment value, each part after a `:` counts as
    the start of a word too, and the `=word` ends at the next `:`. `braces`
    is false where zsh does no brace expansion, as in a scalar assignment or
    a `[[ ... ]]` test.
    """
    end = len(text) if end is None else end
    starts = [start, *_part_starts(text, start, end)] if colon else [start]
    words = []
    for part_start in starts:
        found = _leading_equals(text, [(part_start, end)], braces)
        if found is not None:
            index, stop = found
            word = text[index:stop]
            word = word.split(":")[0] if colon and word[0] == "=" else word
            words.append(EqualsWord(base + index, word))
    return words


def zsh_body_end(lines, start, words, operator):
    """Return the index of the line that ends a heredoc body that starts at
    `lines[start]`, as zsh reads it, or None.

    The zsh rule of `body_end_line` decides it, with the end word after
    quote removal: for `<<-`, zsh removes the leading tabs of the first
    line of a joined line only (#872).
    """
    return body_end_line(lines, start, words[0], operator, first_line_tabs=True)
