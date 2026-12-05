"""The texts that the checks read for a command whose heredoc lines the guard cannot all read (#890, #916).

The guard has two heredoc scans: the split of `split_heredoc_bodies` and `_heredoc_operators` of `safety_guard.py`.
Each alone fails at some lines that bash and zsh read. Where the split stops at a line that it cannot read, the rest of
the command stays code, and a quote in a later body can hide a later command line from the checks.
"""


def restart_text(command, unread, starts):
    """Return the text of `command` from the first line in `starts` that is in `unread`, or None.

    `unread` is the end of `command` after the line where the split stops, and `starts` holds the index of each line
    where `_heredoc_operators` reads a code line with no quote or substitution open. There the shell starts a new
    command line, so the split can start again.
    """
    lines = command.split("\n")
    first = len(lines) - unread.count("\n") - (1 if unread else 0)
    later = [index for index in starts if index >= first]
    return "\n".join(lines[later[0]:]) if later else None


def code_readings(command, split_unread, operators_unread, limit):
    """Return the texts that the checks read for `command`, or None when they are more than `limit` + 1.

    `split_unread(text)` returns the unread text of the split of `text`, or None. `operators_unread(text, starts)`
    returns the unread text of `_heredoc_operators`, and adds to the list `starts` the index of each line where it
    reads a code line with nothing open. When neither scan reads a line, the shell can end the bodies of that line at
    any later line and read the next line as code, so the checks read each text from a later line on. When only the
    split stops, they read the text from `restart_text`, and so on for each later stop.
    """
    texts = [command]
    while len(texts) <= limit + 1:
        unread = split_unread(texts[-1])
        if unread is None:
            return texts
        starts = []
        rest = operators_unread(texts[-1], starts)
        if rest is not None:
            lines = rest.split("\n") if rest else []
            texts += ["\n".join(lines[index:]) for index in range(len(lines))]
            break
        later = restart_text(texts[-1], unread, starts)
        if later is None:
            return texts
        texts.append(later)
    return texts if len(texts) <= limit + 1 else None
