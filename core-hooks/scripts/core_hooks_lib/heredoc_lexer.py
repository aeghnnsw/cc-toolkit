"""Find the heredoc operators, bodies, and here strings of a shell text.

The guard has two heredoc scans: `split_heredoc_bodies` and
`heredoc_operators`. A body ends only where bash and zsh end it, and a line
whose bodies the guard cannot place stays code. `code_readings` returns the
texts that the checks read when a scan stops (see `heredoc_readings`).
`executable_text` returns the code of a text, ready to split.
"""
import codecs
import re
from collections import namedtuple

from core_hooks_lib import arithmetic, heredoc_readings
from core_hooks_lib.shell_lexer import (
    AMBIGUOUS_AFTER_PID, EXPANSION_OPENERS, MAX_UNREAD_LINES,
    MAX_COMMENT_SCAN, SHELL_PUNCTUATION, SINGLE_QUOTES, UNREADABLE_REASON,
    UnreadableCommand, continued_lines, expansion_end,
    joins_next_line, remove_line_continuations,
    strip_shell_comments, substitution_parts,
)
from core_hooks_lib.substitution_ends import (
    find_substitution_end, without_case_patterns,
)


# `<<WORD`, `<<-WORD`, and the quoted or escaped delimiter forms. The word
# can mix quoted and plain parts, as in `<<'E'OF`. It stops at whitespace
# and at shell punctuation that cannot be part of a delimiter, so a
# following redirection or operator is not consumed.
HEREDOC_OPERATOR_RE = re.compile(
    r"<<-?[ \t]*"
    r"(?P<word>(?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s'\"<>|&;()`\\])+)"
)
# `quoted`: the word holds a quote or a backslash, as in `<<'EOF'` or
# `<<\EOF`, so the shell expands nothing in the body. `tabs`: the operator
# is `<<-`, which removes the leading tabs of each body line.
HeredocRange = namedtuple("HeredocRange", "start end quoted nested")
HeredocOperator = namedtuple("HeredocOperator", "quoted tabs")
# The mark of a heredoc operator that the guard cannot place. The split of
# the text stops at its line, and the rest of the text stays code.
UNREADABLE_OPERATOR = ((), None, (0, 0))
HEREDOC_MARK_RE = re.compile(r"(?<!<)<<(?!<)")
HEREDOC_WORD_PART_RE = re.compile(r"'([^']*)'|\"([^\"]*)\"|\\(.)|([^'\"\\]+)")
ANSI_C_STRING_RE = re.compile(r"\$'((?:[^'\\]|\\.)*)'")
# `<<< WORD`: a here string, whose word a shell reads as code.
HERE_STRING_RE = re.compile(
    r"<<<[ \t]*('[^']*'|\"(?:[^\"\\]|\\.)*\"|(?:\\.|[^\s;&|()<>'\"])+)"
)
HEREDOC_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
# A heredoc operator whose body bash and zsh end at the same line as the
# guard: the word is a name, plain, quoted, or escaped.
EXACT_HEREDOC_RE = re.compile(
    rf"<<(?P<tabs>-?)[ \t]*(?:'(?P<single>{HEREDOC_NAME})'"
    rf"|\"(?P<double>{HEREDOC_NAME})\"|\\?(?P<plain>{HEREDOC_NAME}))"
)


def heredoc_operators(line, state):
    """Return the heredoc operators that one command line opens.

    Each operator is (delimiters, nested, span): the words that can end its
    body, whether it is inside a command substitution, and the start and end
    of the operator and its word in `line`. Operators come in the order the
    shell reads their bodies. Also returns the state at the end of the line:
    the open quotes and substitutions. Pass it with the next line, so a
    quoted string that spans lines cannot be read as a heredoc operator, and
    an operator in `"$(...)"` is found.

    Detection stays conservative, because a delimiter found where the shell
    reads none would drop the following commands from inspection. `<<` is not
    a heredoc operator in a here string (`<<<`), in a comment, in arithmetic
    (`$((1 << 3))`), or where the delimiter it would name closes one.

    Where the guard cannot tell where the shell reads a body, the line gets
    an UNREADABLE_OPERATOR, and a `((` that stays open adds "open" to the
    state. The line also gets an UNREADABLE_OPERATOR when the open quotes and
    substitutions at its end differ from those at the last operator: one that
    opens after the operator and stays open delays the bodies until it
    closes, and one that closes after the operator leaves the shells free to
    differ.
    """
    stack = list(state or ())
    operators = []
    operator_stack = None
    closed_word_at = None
    index = 0
    while index < len(line):
        character = line[index]
        top = stack[-1] if stack else None
        if top in SINGLE_QUOTES:
            if character == "\\" and top == "$'":
                index += 2
                continue
            if character == "'":
                stack.pop()
                closed_word_at = index
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if top == '"' and character not in '"`$':
            index += 1
            continue
        if character == '"':
            if top == '"':
                stack.pop()
                closed_word_at = index
            else:
                stack.append('"')
            index += 1
            continue
        if line.startswith("$$", index):
            if line[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            index += 2
            continue
        if line.startswith(EXPANSION_OPENERS, index):
            end = _readable_expansion_end(line, index)
            if end is None:
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            index = end
            continue
        if line.startswith("((", index) or line.startswith("$((", index):
            start = index + (character == "$")
            kind, end = arithmetic.read_double_paren(line, start)
            if kind in ("open", None):
                state = (*stack, kind) if kind else tuple(stack) or None
                return operators + [UNREADABLE_OPERATOR], state
            if kind == "arithmetic":
                closed_word_at, index = end - 1, end
                continue
            stack.append("$(" if character == "$" else "(")  # two subshells
            index = start + 1
            continue
        if line.startswith("$(", index):
            stack.append("$(")
            index += 2
            continue
        if character == "`":
            if top == "`":
                stack.pop()
                closed_word_at = index
            else:
                stack.append("`")
            index += 1
            continue
        if top == '"':
            index += 1
            continue
        if line.startswith("$'", index):
            stack.append("$'")
            index += 2
            continue
        if character in "<>" and line.startswith("(", index + 1):
            # A process substitution reads its text as a command, as `$(` does.
            stack.append("$(")
            index += 2
            continue
        if character == "'":
            stack.append("'")
        elif character == "(":
            stack.append("(")
        elif character == ")" and top in ("(", "$("):
            stack.pop()
            if top == "$(":
                closed_word_at = index
        elif (
            character == "#"
            and top != "`"
            and closed_word_at != index - 1
            and _can_start_comment(line, index)
        ):
            break
        elif line.startswith("<<", index):
            match, index = _heredoc_mark(line, index)
            if index is None:
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            if match is not None:
                nested = any(item in ("$(", "`") for item in stack)
                operators.append(
                    (_heredoc_delimiter_words(match), nested, match.span())
                )
                operator_stack = tuple(stack)
            continue
        index += 1
    if operators and tuple(stack) != operator_stack:
        operators.append(UNREADABLE_OPERATOR)
    return operators, tuple(stack) or None


def _heredoc_mark(line, index):
    """Read the `<<` at `line[index]`. Return (match, end): the match of the
    heredoc operator there, or None for a here string or a `<<` that opens no
    body, and the index where the scan goes on, or None when the guard cannot
    read the operator's word (see `_whole_heredoc_word`)."""
    if line.startswith("<<<", index):
        return None, index + 3
    match = HEREDOC_OPERATOR_RE.match(line, index)
    if match is None or line[match.end():match.end() + 1] in (")", "]"):
        return None, index + 2
    if not _whole_heredoc_word(line, match):
        return None, None
    return match, match.end()


def _readable_expansion_end(line, index):
    """Return the index after the `${...}` or `$[...]` that starts at
    `line[index]`, or None when the guard cannot read it: it does not close
    in `line`, or it holds a `<<`, which bash and zsh read in other ways."""
    end = expansion_end(line, index)
    if end is None or HEREDOC_MARK_RE.search(line, index, end):
        return None
    return end


def _whole_heredoc_word(line, match):
    """Report whether the HEREDOC_OPERATOR_RE `match` holds the whole word
    of the operator, as the shell reads it.

    The pattern stops at a `(`, a backtick, a quote that does not close, or
    a `\\r`, and at a blank inside `${...}`. The shell word goes on there, as
    in `<<$(echo A)` or `<<${x:-A B}`, so its body ends at another line than
    the guard would find.
    """
    following = line[match.end():match.end() + 1]
    if following not in ("", " ", "\t") and following not in "<>|&;":
        return False
    word = match.group("word")
    return all(
        expansion_end(word, index) is not None
        for index in range(len(word))
        if word.startswith(EXPANSION_OPENERS, index)
    )


def _opens_unclosed_part(line, index, quote):
    """Report whether a `$(`, `$((`, `<(`, `>(`, zsh `=(`, or backtick part
    starts at `line[index]` and does not close in `line`."""
    if quote is None and line.startswith("=(", index):
        return find_substitution_end(line, index + 2) is None
    parts = substitution_parts(line, index, quote)
    return parts is not None and not parts[2]


def heredoc_delimiter_candidates(line, quote):
    """Return the delimiter words of each heredoc that one command line
    opens, in the order the shell reads their bodies.

    Each item is (words, operator, span): the words that can end one body
    (see `_heredoc_delimiter_words`), a HeredocOperator, and the start and
    end of the operator and its word in `line`. Also returns the quote state
    at the end of the line, so a quoted string that spans lines cannot be
    read as a heredoc operator. It works as `heredoc_operators`, but a `<<`
    in double quotes is no operator here, and at the end of the line only a
    quote or a substitution that opens after an operator and stays open
    gives an UNREADABLE_OPERATOR.
    """
    delimiters = []
    index = 0
    while index < len(line):
        character = line[index]
        if quote in SINGLE_QUOTES:
            if character == "\\" and quote == "$'":
                index += 2
                continue
            if character == "'":
                quote = None
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if character == '"':
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if line.startswith("$$", index):
            if line[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return delimiters + [UNREADABLE_OPERATOR], quote
            index += 2
            continue
        if line.startswith(EXPANSION_OPENERS, index):
            end = _readable_expansion_end(line, index)
            if end is None:
                return delimiters + [UNREADABLE_OPERATOR], quote
            index = end
            continue
        if delimiters and _opens_unclosed_part(line, index, quote):
            return delimiters + [UNREADABLE_OPERATOR], quote
        if quote is not None:
            index += 1
            continue
        if line.startswith("$'", index):
            quote = "$'"
            index += 2
            continue
        if character == "'":
            quote = "'"
            index += 1
            continue
        if character == "#" and _can_start_comment(line, index):
            break
        if line.startswith("((", index):
            kind, end = arithmetic.read_double_paren(line, index)
            if kind in ("open", None):
                return delimiters + [UNREADABLE_OPERATOR], kind or quote
            index = end if kind == "arithmetic" else index + 2
            continue
        if line.startswith("<<", index):
            match, index = _heredoc_mark(line, index)
            if index is None:
                return delimiters + [UNREADABLE_OPERATOR], quote
            if match is not None:
                delimiters.append((
                    _heredoc_delimiter_words(match),
                    heredoc_operator(match.group()),
                    match.span(),
                ))
            continue
        index += 1
    if delimiters and quote is not None:
        delimiters.append(UNREADABLE_OPERATOR)
    return delimiters, quote


def _can_start_comment(line, index):
    if index == 0:
        return True
    previous = line[index - 1]
    return previous.isspace() or previous in SHELL_PUNCTUATION


def _heredoc_delimiter_words(match):
    """Return the words that can end the body of a heredoc operator.

    The first word is the operator's word after quote removal, as in
    `<<'E'OF`, which ends at `EOF`. Bash 3.2 and zsh 5.9 end `<<$'EOF'` at
    `EOF` too. The other candidates are the word with that `$` kept, and the
    word with the escapes of each `$'...'` part decoded, so the body ends at
    the earliest of these lines.
    """
    word = match.group("word")
    candidates = [re.sub(r"\$(?=['\"])", "", word), word]
    try:
        candidates.append(ANSI_C_STRING_RE.sub(
            lambda part: codecs.decode(part.group(1), "unicode_escape"), word
        ))
    except UnicodeDecodeError:
        pass
    words = []
    for candidate in candidates:
        unquoted = _unquoted_heredoc_word(candidate)
        if unquoted not in words:
            words.append(unquoted)
    return words


def _unquoted_heredoc_word(word):
    # Only one group of each match takes part; the others are empty.
    return "".join(
        "".join(parts) for parts in HEREDOC_WORD_PART_RE.findall(word)
    )


def heredoc_operator(text):
    """Return the HeredocOperator of an operator and its word, such as
    `<<-'EOF'`."""
    word = HEREDOC_OPERATOR_RE.match(text).group("word")
    return HeredocOperator(
        quoted=any(mark in word for mark in "'\"\\"),
        tabs=text.startswith("<<-"),
    )


def _heredoc_body_end(lines, start, words, operator):
    """Return the index of the line that ends the body that starts at
    `lines[start]`, as bash and zsh read it, or None.

    `operator` is a HeredocOperator. The line must be the delimiter exactly,
    after the leading tabs for `<<-`. When the word has no quote or
    backslash, a line that ends in an odd number of backslashes joins the
    next line, and the joined line must be the delimiter. Bash removes the
    leading tabs of the joined line, and zsh those of its first line only.
    When the shells or the candidate words of `words` end the body at
    different lines, as for `<<$'A'`, the result is None.
    """
    ends = {
        body_end_line(lines, start, word, operator, first_line_tabs)
        for word in words
        for first_line_tabs in (False, True)
    }
    return ends.pop() if len(ends) == 1 else None


def body_end_line(lines, start, word, operator, first_line_tabs):
    """Return the index of the first line from `lines[start]` that is
    `word`, as `_heredoc_body_end` describes, or None. For `<<-`, remove
    the leading tabs of the first line of each joined line when
    `first_line_tabs` is true (zsh), else of the joined line (bash)."""
    line = ""
    first = True
    for index in range(start, len(lines)):
        part = lines[index]
        if operator.tabs and first_line_tabs and first:
            part = part.lstrip("\t")
        line += part
        first = False
        if not operator.quoted and (len(line) - len(line.rstrip("\\"))) % 2:
            line = line[:-1]
            continue
        if operator.tabs and not first_line_tabs:
            line = line.lstrip("\t")
        if line == word:
            return index
        line = ""
        first = True
    return None


def _read_heredoc_lines(command, scan, body_end, starts=None, ranges=None):
    """Split `command` into its command lines and heredoc bodies.

    `scan(line, state)` returns the operators of one command line, each as
    (words that can end its body, a flag, its span in the line), and the
    state for the next line. A line that ends in a line continuation
    outside a comment is joined with the next line first, as the shell
    joins them. A line on which a `((` stays open (an "open" state) is
    joined with a newline, as the shell reads the bodies after the line
    where the `((` closes.
    `body_end(lines, start, words, flag)` returns the index of the line that
    ends the body that starts at `lines[start]`, or None when it never ends.
    Return (code, bodies, unread), with each body as (text, flag, span):
    `span` is the start and end of the operator and its word in `code`, or
    None when the operator line was joined from several lines. A `starts`
    list gets the index of each code line where the scan state holds no
    open quote or substitution, only subshells: there a command line starts.

    The split fails closed (#867). When the guard cannot place the bodies
    of a line (an UNREADABLE_OPERATOR, and then `unread` is the rest, else
    None), or a body never ends, the rest of `command` stays code, and no
    later operator opens a body that could hide a command line.
    """
    # The first pass skips data before the continuation limit. Bound the
    # cost of scanning comments on the command lines during that pass too.
    lines = continued_lines(command) if ranges is None else command.split("\n")
    budget = MAX_COMMENT_SCAN
    kept = []
    bodies = []
    state = None
    # The code lines so far with their line continuations removed, and the
    # place in the result where the next code line starts.
    code = None
    offset = 0
    index = 0
    while index < len(lines):
        if starts is not None and set(state or ()) <= {"("}:
            starts.append(index)
        line = lines[index]
        line_offset = offset
        code = line if code is None else code + "\n" + line
        kept.append(line)
        offset += len(line) + 1
        index += 1
        joined = False
        while True:
            if ranges is not None and "#" in lines[index - 1] and lines[index - 1].endswith("\\"):
                budget -= len(code)
                if budget < 0:
                    raise UnreadableCommand(UNREADABLE_REASON)
            if index < len(lines) and joins_next_line(code, lines[index - 1]):
                line, code, cut = line[:-1], code[:-1], ""
            else:
                operators, next_state = scan(line, state)
                if index == len(lines) or "open" not in (next_state or ()):
                    break
                cut = "\n"
            line, code = line + cut + lines[index], code + cut + lines[index]
            kept.append(lines[index])
            offset += len(lines[index]) + 1
            index += 1
            joined = True
        state = next_state
        if any(not words for words, _, _ in operators):
            return "\n".join(kept + lines[index:]), bodies, "\n".join(lines[index:])
        for words, flag, (start, stop) in operators:
            end = body_end(lines, index, words, flag)
            if end is None:
                return "\n".join(kept + lines[index:]), bodies, None
            span = None if joined else (
                line_offset + start, line_offset + stop
            )
            if ranges is None:
                bodies.append(("\n".join(lines[index:end]), flag, span))
            else:
                operator, nested = flag
                ranges.append(HeredocRange(index, end, operator.quoted, nested))
            index = end + 1
    return "\n".join(kept), bodies, None


def heredoc_ranges(command):
    """Return the code and each body range with its operator and nesting flag."""
    def scan(line, state):
        operators, state = heredoc_operators(line, state)
        return [
            (words, (heredoc_operator(line[start:end]), nested) if words else None, (start, end))
            for words, nested, (start, end) in operators
        ], state

    def body_end(lines, start, words, flags):
        return _heredoc_body_end(lines, start, words, flags[0])

    ranges = []
    code, _, _ = _read_heredoc_lines(command, scan, body_end, ranges=ranges)
    return code, ranges


def strip_heredoc_bodies(command):
    """Remove heredoc bodies so their text is never parsed as shell code.

    A body is data, but the shell expands `$(...)` in an unquoted body, and
    a shell can read a body as code, so the checks also read the bodies
    (#479). A body ends only where bash and zsh end it, so that no body line
    can become an operator line whose body hides a command line.
    """
    return split_heredoc_bodies(command)[0]


def split_heredoc_bodies(command, body_end=None):
    """Split `command` into its command lines and its heredoc bodies.

    Return (code, bodies, unread), as `_read_heredoc_lines` does, with each
    body as (text, HeredocOperator). `body_end` replaces `_heredoc_body_end`.
    """
    code, bodies, unread = _read_heredoc_lines(
        command, heredoc_delimiter_candidates, body_end or _heredoc_body_end
    )
    return code, [(text, operator) for text, operator, _ in bodies], unread


def code_readings(command):
    """Return the texts that the checks read for `command`, or None; see
    `heredoc_readings.code_readings`. More than MAX_UNREAD_LINES texts after
    `command` give None, so the time stays linear."""
    return heredoc_readings.code_readings(
        command,
        lambda text: split_heredoc_bodies(text)[2],
        lambda text, starts: placed_heredoc_bodies(
            text, heredoc_operators, starts=starts
        )[2],
        MAX_UNREAD_LINES,
    )


def placed_heredoc_bodies(command, scan, body_end=_heredoc_body_end, starts=None):
    """Split `command` as `_read_heredoc_lines` does with `scan`, `body_end`,
    and `starts`, and give each body the place of its operator (#844).

    Return (code, bodies, unread), with each body as (text, flag, span):
    `span` is the start and end of its operator and word in `code`, or None
    when bash and zsh can end the body at another line than the guard (see
    `_ends_body_exactly`) or when the operator line was joined.
    """

    def placed_scan(line, state):
        operators, state = scan(line, state)
        return [
            (words, [flag, line[start:end], True], (start, end))
            for words, flag, (start, end) in operators
        ], state

    def placed_end(lines, start, words, placed):
        operator = placed[1]
        end = body_end(lines, start, words, heredoc_operator(operator))
        if end is not None and not _ends_body_exactly(
            operator, lines[start:end + 1]
        ):
            placed[2] = False
        return end

    code, bodies, rest = _read_heredoc_lines(command, placed_scan, placed_end, starts)
    return code, [
        (text, flag, span if exact else None)
        for text, (flag, _, exact), span in bodies
    ], rest


def _ends_body_exactly(operator, lines):
    """Report whether bash and zsh end the body of `operator` at the last
    of `lines`, as the guard does.

    The operator word is a name, plain, quoted, or escaped; the last line
    is that name, after the leading tabs that `<<-` removes. A plain word
    lets the shell join a body line that ends in a backslash to the next
    line, so no body line ends in one.
    """
    match = EXACT_HEREDOC_RE.fullmatch(operator)
    if match is None:
        return False
    name = match.group("single") or match.group("double") or match.group("plain")
    last = lines[-1].lstrip("\t") if match.group("tabs") else lines[-1]
    return last == name and not (
        match.group("plain")
        and "\\" not in operator
        and any(line.endswith("\\") for line in lines[:-1])
    )


def executable_text(command):
    """Return `command` without heredoc bodies, line continuations,
    comments, and `case` patterns, ready to tokenize."""
    return without_case_patterns(strip_shell_comments(
        remove_line_continuations(strip_heredoc_bodies(command))
    ))
