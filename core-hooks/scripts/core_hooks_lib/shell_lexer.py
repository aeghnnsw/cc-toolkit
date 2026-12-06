"""Split a shell command text into words and segments as bash and zsh do.

The safety guard, the git policy hook, and the zsh trap hook share this lexer.
It protects quoted punctuation, splits joined operators, removes redirections,
line continuations, and comments, finds the end of a `${...}` expansion and of
a command or process substitution, and puts one word in place of each
substitution. A text that it cannot read raises UnreadableCommand, which the
hooks block with UNREADABLE_REASON.
"""
import re
import shlex


SHELL_PUNCTUATION = ";&|()<>\n`"
COMMAND_BOUNDARY_PUNCTUATION = ";&|()\n`"
# The operators of bash and zsh of more than one punctuation character
# that can be part of a run that joins a separator character and `<` or
# `>`. The shells read a run of punctuation by longest match, so `;<` is `;`
# then `<`, and `&&<<<` is `&&` then `<<<`, but `&>` is one operator (#867).
# zsh reads `>&|`, `&>|`, `>>|`, `>>&`, `>>&|`, and `&>>|` as one
# redirection; bash reads each of them as a syntax error. The list leaves
# out separators such as `;;` and `;&`: the split joins adjacent separator
# pieces into one token.
JOINED_OPERATORS = sorted({
    "&&", "||", "|&", "<<<", "<<", ">>", "<>", "&>", "&>>", ">&", "<&",
    ">|", "<(", ">(", ">&|", "&>|", ">>|", ">>&", ">>&|", "&>>|",
}, key=len, reverse=True)
# Quoted `$` and glob and brace characters stay protected too, so that each
# `ShellWord` can tell whether the shell expands it.
QUOTED_PUNCTUATION = {
    character: chr(0xE000 + index)
    for index, character in enumerate(SHELL_PUNCTUATION + "$*?[{")
}
# zsh reads an unquoted `!` right after an operator that ends in `>` or `>&`,
# but not `<>`, as part of the operator, as in `2>! FILE`; bash 3.2 reads it
# as a word (#926). The tokens hold this mark in place of such a `!`.
ZSH_CLOBBER_MARK = "\ue101"
ZSH_CLOBBER_START_RE = re.compile(r"(?:^|[^<])>&?$")
RESTORED_PUNCTUATION = {protected: character for character, protected in [
    *QUOTED_PUNCTUATION.items(), ("!", ZSH_CLOBBER_MARK)]}
# The forms of a `$` in double quotes that stay one word. Other forms, such
# as `"$@"`, `"${a[@]}"`, and the zsh `"${(f)a}"`, can make several words.
ONE_WORD_EXPANSION_RE = re.compile(
    r"\$\{?[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_\[])|\$[0-9(]"
)
# The most lines with a `#` and a line continuation in a text, and the most
# characters that their scans read; see `too_many_comment_continuations`.
MAX_COMMENT_CONTINUATIONS = 64
MAX_COMMENT_SCAN = 2 ** 17
MAX_UNREAD_LINES = 16  # see `code_readings`
# `${...}` and `$[...]`: bash and zsh read a `<<` inside them as part of the
# expansion, and a `#` inside them starts no comment (#867).
EXPANSION_OPENERS = ("${", "$[")
# The quotes in which a `"` and a `$` are plain characters. In `$'...'`, a
# backslash escapes the next character, as in `$'it\'s'`.
SINGLE_QUOTES = ("'", "$'")
# `$$` before one of these characters: bash reads the process ID `$$` and
# then the character, and zsh reads `$` and then `$'`, `${`, `$[`, or `$(`,
# so the guard cannot read the text after it (#867).
AMBIGUOUS_AFTER_PID = ("'", "{", "[", "(")
AMBIGUOUS_PID_RE = re.compile(r"\$\$['{\[(]")
ZSH_FD_WORD_RE = re.compile(r"[0-9]+|\{\w+\}")
# Separators of a plain list, without newlines: those in a pipeline, and
# those between pipelines.
PIPE_OPERATORS = {"|", "|&"}
LIST_OPERATORS = {"", ";", "&", "&&", "||"}
# Words that stand for a `$(...)` or backtick substitution, and for a
# `<(...)` or `>(...)` process substitution, in the text that the rm and
# hidden command checks split into words (#710). `_nested_commands` reads the
# text inside each substitution.
SUBSTITUTION_WORD = "$_substitution_"
PROCESS_SUBSTITUTION_WORD = "/dev/fd/_substitution_"
UNREADABLE_REASON = (
    "unreadable command: the guard cannot split the command into words, or "
    "the command holds too many nested or chained commands, more than "
    f"{MAX_COMMENT_CONTINUATIONS} continued lines with a `#`, such lines whose "
    f"text up to each of them adds up to more than {MAX_COMMENT_SCAN} "
    "characters, or heredoc lines that the guard cannot read and the lines "
    f"after them: more than {MAX_UNREAD_LINES} in all, or any in nested code"
)
# A glob or a brace expansion in a program word, as in `/bin/r?` or
# `{rm,-rf,/}`, hides the program (#710).
PATTERN_WORD_RE = re.compile(r"[*?]|\[[^\]]*\]|\{[^{}]*(?:,|\.\.)[^{}]*\}")


def _shell_tokens(command):
    command = _protect_quoted_punctuation(command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SHELL_PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    return [piece for token in lexer for piece in _split_joined_operators(token)]


def _split_joined_operators(token):
    """Split a punctuation token that joins a separator character and `<`
    or `>` into the operators that the shells read (#867).

    `shlex` joins a run of punctuation into one token, so `;<` would be one
    redirection word that hides the separator and the program after it.
    The split takes the longest operator of `JOINED_OPERATORS`, or one
    character, at each place, and joins adjacent separator pieces, so `;\\n`
    and `((` stay one token. Any other token comes back unchanged.
    """
    if not (
        token
        and all(character in SHELL_PUNCTUATION for character in token)
        and any(character in "<>" for character in token)
        and any(character in COMMAND_BOUNDARY_PUNCTUATION for character in token)
    ):
        return [token]
    pieces = []
    index = 0
    while index < len(token):
        piece = next(
            (
                operator for operator in JOINED_OPERATORS
                if token.startswith(operator, index)
            ),
            token[index],
        )
        if pieces and _is_boundary(piece) and _is_boundary(pieces[-1]):
            pieces[-1] += piece
        else:
            pieces.append(piece)
        index += len(piece)
    return pieces


def _protect_quoted_punctuation(command):
    result = []
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            if index + 1 >= len(command):
                result.append(character)
                break
            escaped = command[index + 1]
            if quote is None and escaped in QUOTED_PUNCTUATION:
                result.append(QUOTED_PUNCTUATION[escaped])
            elif escaped in "$*?[{":
                result.extend((character, QUOTED_PUNCTUATION[escaped]))
            else:
                result.extend((character, escaped))
            index += 2
            continue
        if character in {"'", '"'}:
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
            result.append(character)
            index += 1
            continue
        if quote is not None and character in QUOTED_PUNCTUATION and not (
            character == "$" and quote == '"'
            and not ONE_WORD_EXPANSION_RE.match(command, index)
        ):
            result.append(QUOTED_PUNCTUATION[character])
        elif character == "!" and not quote and ZSH_CLOBBER_START_RE.search("".join(result[-2:])):
            result.append(ZSH_CLOBBER_MARK)
        else:
            result.append(character)
        index += 1
    return "".join(result)


class ShellWord(str):
    """A word of a segment; `expands` is true when it holds `$`, or a glob
    or brace pattern, outside quotes, so the shell can split or match it."""


def _restore_quoted_punctuation(token):
    word = ShellWord("".join(
        RESTORED_PUNCTUATION.get(character, character) for character in token
    ))
    word.expands = "$" in token or PATTERN_WORD_RE.search(token) is not None
    return word


def _is_redirection(token):
    return not token.strip(SHELL_PUNCTUATION) and ("<" in token or ">" in token)


def _is_boundary(token):
    return token and not token.strip(COMMAND_BOUNDARY_PUNCTUATION)


def _without_redirections(segment, zsh=False):
    """Return the words of `segment` without redirections and fd words, as
    bash 3.2 reads them or, with `zsh`, as zsh does: `{NAME}` is an fd word
    (#907), and a lone `ZSH_CLOBBER_MARK` is part of the operator before it."""
    fd_word = ZSH_FD_WORD_RE.fullmatch if zsh else str.isdigit
    result = []
    target = False
    for word, following in zip(segment, segment[1:] + [""]):
        if target:
            target = zsh and word == ZSH_CLOBBER_MARK
        elif _is_redirection(word):
            target = True
        elif not (fd_word(word) and _is_redirection(following)):
            result.append(_restore_quoted_punctuation(word))
    return result


def _redirection_readings(segment):
    """Return the words of `segment` as bash 3.2 reads them and, when they
    differ, as zsh reads them."""
    words = _without_redirections(segment)
    zsh_words = _without_redirections(segment, zsh=True)
    return [words] if zsh_words == words else [words, zsh_words]


def _remove_line_continuations(command):
    """Remove each line continuation of `command`: a backslash before a
    newline that `_joins_next_line` joins."""
    lines = _continued_lines(command)
    joined = lines[0]
    for previous, line in zip(lines, lines[1:]):
        if _joins_next_line(joined, previous):
            joined = joined[:-1] + line
        else:
            joined += "\n" + line
    return joined


class UnreadableCommand(Exception):
    """A text, at any depth, that `main` blocks with UNREADABLE_REASON."""


def too_many_comment_continuations(command):
    """Report whether more than MAX_COMMENT_CONTINUATIONS lines hold a `#` and
    end in a line continuation, or whether the scans for them read more than
    MAX_COMMENT_SCAN characters: each reads the text up to its line's end."""
    ends = [
        match.end() for match in re.finditer(r"^[^\n#]*#.*", command, re.M)
        if _ends_in_backslash(match.group())
    ]
    return len(ends) > MAX_COMMENT_CONTINUATIONS or sum(ends) > MAX_COMMENT_SCAN


def _continued_lines(command):
    """Return the lines of `command`, or raise UnreadableCommand."""
    if too_many_comment_continuations(command):
        raise UnreadableCommand(UNREADABLE_REASON)
    return command.split("\n")


def _ends_in_backslash(line):
    """Report whether `line` ends in an odd number of backslashes."""
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _joins_next_line(code, line):
    """Report whether the backslash at the end of `code` joins the next
    line, as the shell joins it (#867). `code` holds the code lines so far
    with their line continuations removed, and `line` is its last line as
    the text has it.

    The shell joins the lines unless the backslash is in a comment. A
    comment that holds it starts on `line`, because a comment that starts
    on an earlier line ends at the newline of that line, so only a `line`
    with a `#` needs a scan of `code`. In single quotes the shell keeps the
    backslash and the newline. The guard joins them there too, which only
    removes the two characters from a string.
    """
    if not _ends_in_backslash(line):
        return False
    if "#" not in line:
        return True
    return _strip_shell_comments(code).endswith("\\")


def _substitution_parts(command, index, quote):
    """Split a `$(`, `<(`, `>(`, or backtick part that starts at `index`.

    Return (opener, inner text, closer, end index), or None when no such
    part starts there. An unclosed part runs to the end of `command`.
    """
    if command[index] == "`":
        opener, end = "`", _find_backtick_end(command, index + 1)
    elif (
        command.startswith("(", index + 1)
        and (command[index] == "$" or quote is None and command[index] in "<>")
    ):
        opener, end = command[index:index + 2], _find_substitution_end(
            command, index + 2
        )
    else:
        return None
    start = index + len(opener)
    if end is None:
        return opener, command[start:], "", len(command)
    return opener, command[start:end], command[end], end + 1


def _strip_shell_comments(command):
    """Remove the comments of `command`.

    A `#` starts a comment only at the start of a word. A `#` right after a
    `$(...)` or backtick substitution is part of the same word (#479). The
    text of a substitution loses its own comments. A `#` inside `${...}` or
    `$[...]` starts no comment, as in `${x:- #}`, and a backslash escapes a
    `'` in `$'...'` (#867). The text from a `$$` before a character of
    AMBIGUOUS_AFTER_PID keeps its comments, because bash and zsh read it in
    other ways.
    """
    result = []
    quote = None
    can_start_comment = True
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            result.append(character)
            if index + 1 < len(command):
                result.append(command[index + 1])
            can_start_comment = False
            index += 2
            continue
        if quote not in SINGLE_QUOTES and command.startswith("$$", index):
            if command[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                result.append(command[index:])
                break
            result.append("$$")
            can_start_comment = False
            index += 2
            continue
        if quote not in SINGLE_QUOTES and command.startswith(
            EXPANSION_OPENERS, index
        ):
            end = _expansion_end(command, index) or len(command)
            result.append(command[index:end])
            can_start_comment = False
            index = end
            continue
        parts = (
            None if quote in SINGLE_QUOTES
            else _substitution_parts(command, index, quote)
        )
        if parts is not None:
            opener, inner, closer, index = parts
            result.extend((opener, _strip_shell_comments(inner), closer))
            can_start_comment = False
            continue
        if quote is not None:
            result.append(character)
            if character == quote[-1]:
                quote = None
            index += 1
            continue
        if command.startswith("$'", index) or character in {"'", '"'}:
            quote = "$'" if character == "$" else character
            result.append(quote)
            can_start_comment = False
            index += len(quote)
            continue
        if character == "#" and can_start_comment:
            newline = command.find("\n", index + 1)
            if newline < 0:
                break
            result.append("\n")
            can_start_comment = True
            index = newline + 1
            continue
        result.append(character)
        can_start_comment = (
            character.isspace()
            or character in SHELL_PUNCTUATION
        )
        index += 1
    return "".join(result)


def _expansion_end(text, index):
    """Return the index after the `${...}` or `$[...]` that starts at
    `text[index]`, or None when it does not close in `text` (#867).

    Bash ends `${` at the first `}` outside a nested expansion, and zsh at
    the `}` that matches it when the braces inside are counted. The end here
    is the one of zsh, the later one. Both shells count the brackets of
    `$[...]`. Quotes and command substitutions inside are skipped. A `$$`
    before a character of AMBIGUOUS_AFTER_PID also gives None.
    """
    stack = []
    while index < len(text):
        character = text[index]
        top = stack[-1] if stack else None
        if top in SINGLE_QUOTES:
            if character == "\\" and top == "$'":
                index += 1
            elif character == "'":
                stack.pop()
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if character == '"':
            if top == '"':
                stack.pop()
            else:
                stack.append('"')
            index += 1
            continue
        if text.startswith("$$", index):
            if text[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return None
            index += 2
            continue
        if text.startswith(EXPANSION_OPENERS, index):
            stack.append("}" if text[index + 1] == "{" else "]")
            index += 2
            continue
        parts = _substitution_parts(text, index, '"' if top == '"' else None)
        if parts is not None:
            if not parts[2]:
                return None
            index = parts[3]
            continue
        if top == '"':
            index += 1
            continue
        if text.startswith("$'", index):
            stack.append("$'")
            index += 2
            continue
        if character == "'":
            stack.append("'")
        elif character == top:
            stack.pop()
            if not stack:
                return index + 1
        elif character == {"}": "{", "]": "["}.get(top):
            stack.append(top)
        index += 1
    return None


def _bounded_segments(tokens):
    """Yield each raw segment and the boundary token after it, or None."""
    segment = []
    for token in tokens:
        if _is_boundary(token):
            if segment:
                yield segment, token
                segment = []
        else:
            segment.append(token)
    if segment:
        yield segment, None


def _command_segments(tokens):
    for segment, _ in _bounded_segments(tokens):
        yield from _redirection_readings(segment)


def _without_substitutions(command):
    """Return `command` with each substitution replaced by one word (#710).

    A `$(...)` or backtick substitution becomes `SUBSTITUTION_WORD`, which
    holds `$`, so a program word or code that the shell takes from a
    program's output stays a word that the guard cannot read. A `<(...)` or
    `>(...)` process substitution becomes `PROCESS_SUBSTITUTION_WORD`, a file
    path, and a `<` redirection from it becomes an operand. A substitution in
    single quotes, or one that is not closed, stays text.
    """
    result = []
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            result.append(command[index:index + 2])
            index += 2
            continue
        parts = None if quote == "'" else _substitution_parts(command, index, quote)
        if parts is not None and not parts[2]:
            result.append(command[index:])
            break
        if parts is not None:
            opener, _, _, index = parts
            if opener == "<(":
                # `bash < <(cmd)` reads the output as `bash <(cmd)` does.
                _drop_input_redirection(result)
            result.append(
                SUBSTITUTION_WORD if opener in ("$(", "`")
                else PROCESS_SUBSTITUTION_WORD
            )
            continue
        if character in {"'", '"'}:
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
        result.append(character)
        index += 1
    return "".join(result)


def _drop_input_redirection(parts):
    """Change a `<` at the end of `parts`, before spaces or tabs, to a
    space, unless it ends `<<`. Each item of `parts` holds one character,
    one escape, or one substitution word, so the scan reads only the end."""
    index = len(parts) - 1
    while index >= 0 and parts[index] in (" ", "\t"):
        index -= 1
    if index >= 0 and parts[index] == "<" and (index == 0 or parts[index - 1] != "<"):
        parts[index] = " "


def _segments_with_boundaries(tokens):
    """Yield the `_redirection_readings` of each command segment with the
    list of boundary tokens before it, such as `["|"]`, `[")", "|"]`, or
    `["(("]`. A boundary token loses its newlines, and a token of only
    newlines is left out, so that a `|` at the end of a line reads as `|`."""
    before = []
    segment = []
    for token in tokens:
        if _is_boundary(token):
            if segment:
                yield _redirection_readings(segment), before
                segment = []
                before = []
            token = token.replace("\n", "")
            if token:
                before.append(token)
        else:
            segment.append(token)
    if segment:
        yield _redirection_readings(segment), before


def _find_backtick_end(command, start):
    index = start
    while index < len(command):
        if command[index] == "\\":
            index += 2
        elif command[index] == "`":
            return index
        else:
            index += 1
    return None


def _find_substitution_end(command, start):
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
            end = _find_backtick_end(command, index + 1)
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


def _command_substitutions(command):
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            index += 2
            continue
        if character == "'":
            if quote is None:
                quote = "'"
            elif quote == "'":
                quote = None
            index += 1
            continue
        if character == '"' and quote != "'":
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if quote == "'":
            index += 1
            continue
        if (
            quote is None
            and character in {"<", ">"}
            and index + 1 < len(command)
            and command[index + 1] == "("
        ):
            end = _find_substitution_end(command, index + 2)
            if end is None:
                return
            yield command[index + 2:end]
            index = end + 1
            continue
        if (
            character == "$"
            and index + 1 < len(command)
            and command[index + 1] == "("
            and not command.startswith("$((", index)
        ):
            end = _find_substitution_end(command, index + 2)
            if end is None:
                return
            yield command[index + 2:end]
            index = end + 1
            continue
        if character == "`":
            end = _find_backtick_end(command, index + 1)
            if end is None:
                return
            yield command[index + 1:end]
            index = end + 1
            continue
        index += 1


def _body_substitutions(body):
    """Yield the command substitutions of a heredoc body.

    The shell expands `$(...)` and backticks in an unquoted body, and quotes
    there are text, so an apostrophe hides nothing (#479). The shell also
    removes each backslash-newline there. The guard reads a quoted body
    outside an allowed form the same way, so it fails closed. An unclosed
    substitution yields the rest of the body.
    """
    body = body.replace("\\\n", "")
    index = 0
    while index < len(body):
        if body[index] == "\\":
            index += 2
            continue
        # The `"` state finds `$(` and backticks, not `<(` or `>(`.
        parts = _substitution_parts(body, index, '"')
        if parts is None:
            index += 1
            continue
        opener, inner, closer, end = parts
        yield inner
        index = end if closer else index + len(opener)
