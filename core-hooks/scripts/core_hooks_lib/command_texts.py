"""The command segments and the substitutions of a shell command text, as the git policy hook reads them.

`split_commands` splits a text at its control operators. `substitution_texts` returns the text of each command or
process substitution that bash or zsh runs for a text, so that the hook applies its rules to the commands in it.
`script_input_bodies` returns the heredoc bodies that a shell of the text reads as its script.
"""
import functools
import re

from core_hooks_lib.command_wrappers import SHELL_PROGRAMS
from core_hooks_lib.heredoc_lexer import (
    heredoc_operator, heredoc_operators, placed_heredoc_bodies, split_heredoc_bodies,
)
from core_hooks_lib.shell_commands import command_index, program_name, shell_call
from core_hooks_lib.shell_lexer import (
    UNREADABLE_REASON, UnreadableCommand, command_segments, find_backtick_end, remove_line_continuations,
    shell_tokens, strip_shell_comments,
)
from core_hooks_lib.zsh_words import single_quote_end

# A word starts after one of these characters, or at the start of the text. There a `#` starts a comment, and zsh
# reads `=(...)` as a process substitution, as it reads `<(...)`. In `name=(...)`, the `=(` assigns an array.
WORD_BREAKS = " \t\n;&|()<>"
# The opener that each closer of a scanned part counts, so that `$( (a) )` ends at its last `)`.
OPENERS = {")": "(", "}": "{", "]": "["}
# In backtick text, a backslash before one of these characters is removed before the shell reads the text.
BACKTICK_ESCAPE_RE = re.compile(r"\\([\\`$])")
# The patterns of `case` end in a `)` that closes nothing, so the scan cannot find the end of a substitution with one.
CASE_RE = re.compile(r"case[ \t\n]")


def split_commands(command):
    """Split a shell command line into its individual commands.

    Splits on the unquoted control operators `;`, `&`, `|` and newlines (so
    `&&`, `||` and pipelines all break a command boundary). Quote- and
    escape-aware: a separator inside '...' or "..." (e.g. a commit message or
    PR body) does not create a spurious segment, and a backslash-escaped quote
    does not prematurely close the surrounding string. `&` splits only as a
    control operator, not when it is part of a redirection token such as
    `2>&1` or `&>file`. This is a heuristic, not a full shell parser.
    """
    segments = []
    buf = []
    quote = None
    escaped = False
    for i, ch in enumerate(command):
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == '\\' and quote != "'" and command[i + 1:i + 2] != '\n':
            # A backslash escapes the next char except inside single quotes,
            # where bash reads it literally (#107). A line continuation is not
            # escaped: bash joins the lines, but each segment stays one
            # command, as the hook's check_branch_names reads only its first
            # verb.
            escaped = True
            buf.append(ch)
            continue
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in (';', '|', '\n'):
            segments.append(''.join(buf))
            buf = []
        elif ch == '&' and command[i - 1:i] != '>' and command[i + 1:i + 2] != '>':
            segments.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
    segments.append(''.join(buf))
    return [seg.strip() for seg in segments if seg.strip()]


def substitution_texts(text):
    """Return the text of each command or process substitution of `text`, without those nested in them.

    As in the safety guard, the heredoc bodies leave the text first, also a body in `"$(cat <<'EOF' ...)"`, so that a
    quote in a body cannot hide the end of a substitution. A substitution in a body counts only where the shell
    expands the body: its operator word has no quote, or the guard cannot place the operator. A quoted body that names
    `` `git add .` `` stays data. Where the scan cannot tell where a part ends, it raises UnreadableCommand.
    """
    _end.cache_clear()
    code, bodies, _ = placed_heredoc_bodies(text, heredoc_operators)
    found = []
    try:
        _scan(remove_line_continuations(code), 0, found)
        for body, _, span in bodies:
            if span is None or not heredoc_operator(code[span[0]:span[1]]).quoted:
                _scan(body.replace("\\\n", ""), 0, found, code=False)
    except RecursionError:
        raise UnreadableCommand(UNREADABLE_REASON) from None
    return found


def script_input_bodies(text):
    """Return the heredoc bodies of `text` when a command of it runs a shell that reads its script from standard
    input, as in `bash <<'EOF'` or `cat <<'EOF' | sh`, else none.

    Such a shell has no `-c` string, and `-s` or no script operand. Other bodies stay data. Code that does not
    tokenize counts as such a shell, so the hook fails closed.
    """
    code, bodies, _ = split_heredoc_bodies(text)
    if not bodies:
        return []
    try:
        segments = command_segments(shell_tokens(strip_shell_comments(remove_line_continuations(code))))
    except ValueError:
        return [body for body, _ in bodies]
    for segment in segments:
        index = command_index(segment)
        program = program_name(segment[index]) if index < len(segment) else None
        if program in SHELL_PROGRAMS:
            call = shell_call(program, segment[index + 1:])
            if not call.has_command and (call.reads_stdin or call.operand is None):
                return [body for body, _ in bodies]
    return []


def _scan(text, index, found, code=True, closer=None, comments=True):
    """Return the index of `closer` in `text` from `index` on, or None when it does not close; with no `closer`,
    len(text).

    With `code` false, as in a double-quoted string or a heredoc body, quotes, comments, and process substitutions do
    not count. `comments` is false inside arithmetic and `${...}`. `found` gets the text of each command or process
    substitution on the way, unless it is None. An unclosed quote or `${...}` takes the rest of the text: the shell
    runs nothing after it. Raise UnreadableCommand for a substitution that does not close, and for a `case` in a
    `(...)` part (see CASE_RE).
    """
    if found is None:
        return _end(text, index, code, closer, comments)
    return _walk(text, index, found, code, closer, comments)


@functools.lru_cache(maxsize=None)
def _end(text, index, code, closer, comments):
    """Return `_scan` with no `found`, once for each part, so that the trial scan of `$((` takes linear time."""
    return _walk(text, index, None, code, closer, comments)


def _walk(text, index, found, code, closer, comments):
    """Do the work of `_scan`."""
    opener = OPENERS.get(closer)
    depth = 0
    word_start = True
    while index < len(text):
        character = text[index]
        if character == closer and depth == 0:
            return index
        end = _part_end(text, index, found, code, word_start)
        if end is not None:
            index, word_start = end, False
            continue
        if not code:
            pass
        elif character == "#" and comments and word_start:
            index = text.find("\n", index)
            if index < 0:
                break
            continue
        elif closer == ")" and comments and word_start and CASE_RE.match(text, index):
            raise UnreadableCommand(UNREADABLE_REASON)
        elif character == opener:
            depth += 1
        elif character == closer:
            depth -= 1
        word_start = character in WORD_BREAKS
        index += 1
    return None if closer else len(text)


def _part_end(text, index, found, code, word_start):
    """Return the index after the escape, quote, substitution, or expansion at `text[index]`, or None for another
    character. Add the text of a command or process substitution to `found`; see `_scan`."""
    character = text[index]
    if character == "\\":
        return index + 2
    if character == "`":
        end = find_backtick_end(text, index + 1)
        if end is None:
            raise UnreadableCommand(UNREADABLE_REASON)
        _add(found, BACKTICK_ESCAPE_RE.sub(r"\1", text[index + 1:end]))
        return end + 1
    if text.startswith("$((", index):
        # Arithmetic only when the inner `(` closes with `))`; else a command substitution that starts with `(`.
        try:
            inner = _scan(text, index + 3, None, closer=")", comments=False)
        except UnreadableCommand:
            inner = None
        if inner is not None and text.startswith(")", inner + 1):
            _scan(text, index + 3, found, closer=")", comments=False)
            return inner + 2
    if text.startswith("$(", index) or (code and (
        text.startswith(("<(", ">("), index) or (word_start and text.startswith("=(", index))
    )):
        end = _scan(text, index + 2, None, closer=")")
        if end is None:
            raise UnreadableCommand(UNREADABLE_REASON)
        _add(found, text[index + 2:end])
        return end + 1
    if text.startswith(("${", "$["), index):
        end = _scan(text, index + 2, found, closer="}" if text[index + 1] == "{" else "]", comments=False)
    elif not code:
        return None
    elif character == '"':
        end = _scan(text, index + 1, found, code=False, closer='"')
    elif character == "'":
        end = text.find("'", index + 1)
    elif text.startswith("$'", index):
        end = single_quote_end(text, index + 2)
    else:
        return None
    return end + 1 if end is not None and 0 <= end < len(text) else len(text)


def _add(found, text):
    if found is not None:
        found.append(text)
