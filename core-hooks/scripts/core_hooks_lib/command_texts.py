"""The command segments and the substitutions of a shell command text, as the git policy hook reads them.

`split_commands` splits a text at its control operators. `substitution_texts` returns the text of each command or
process substitution that bash or zsh runs for a text, so that the hook applies its rules to the commands in it.
"""
import re

from safety_guard import (
    _body_substitutions, _command_substitutions, _heredoc_operator, _heredoc_operators, _placed_heredoc_bodies,
    _remove_line_continuations, _strip_shell_comments,
)

# zsh reads `=(...)` at the start of a word as a process substitution, as it reads `<(...)`. In `name=(...)`, the
# `=(` assigns an array.
ZSH_PROCESS_SUBSTITUTION_RE = re.compile(r"(?<![^\s;&|()<>])=\(")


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
            # command, as check_branch_names reads only its first verb.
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
    quote in a body cannot end the scan early. A substitution in a body counts only where the shell expands the body:
    its operator word has no quote, or the guard cannot place the operator. Unlike the guard, the hook does not scan
    the whole text with its bodies, so that a quoted body that names `` `git add .` `` stays data (#262).
    """
    code, bodies, _ = _placed_heredoc_bodies(text, _heredoc_operators)
    scanned = _strip_shell_comments(ZSH_PROCESS_SUBSTITUTION_RE.sub("<(", _remove_line_continuations(code)))
    found = list(_command_substitutions(scanned))
    for body, _, span in bodies:
        if span is None or not _heredoc_operator(code[span[0]:span[1]]).quoted:
            found.extend(_body_substitutions(body))
    return found
