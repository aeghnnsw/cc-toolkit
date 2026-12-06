"""The texts that the checks read for a command whose heredoc lines the guard cannot all read (#916).

The guard has two heredoc scans: the split of `split_heredoc_bodies` and `_heredoc_operators` of `heredoc_lexer.py`.
Each alone fails at some lines that bash and zsh read. Where the split stops at a line that it cannot read, the rest of
the command stays code, and a quote in a later body can hide a later command line from the checks.
"""


def restart_text(command, unread, starts):
    """Return the text of `command` from the first line in `starts` that is in `unread`, or None.

    `unread` is the end of `command` after the line where the split stops, and `starts` holds the index of each line
    where `_heredoc_operators` reads a code line with no quote or substitution open, only subshells. There the shell
    starts a new command line, so the split can start again.
    """
    lines = command.split("\n")
    first = len(lines) - unread.count("\n") - (1 if unread else 0)
    indexes = [index for index in starts if index >= first]
    return "\n".join(lines[indexes[0]:]) if indexes else None


def code_readings(command, split_unread, operators_unread, limit):
    """Return the texts that the checks read for `command`, or None when they are more than `limit` + 1.

    `split_unread(text)` returns the unread text of the split of `text`, or None. `operators_unread(text, starts)`
    returns the unread text of `_heredoc_operators`, and adds to the list `starts` the index of each line where a
    command line starts. Where the split stops, the checks read the text from `restart_text`, also when
    `_heredoc_operators` stops at a later line, and so on for each later stop. When no such line follows and neither
    scan reads the line, the shell can end the bodies of that line at any later line and read the next line as code,
    so the checks read each text from a later line on.
    """
    texts = [command]
    while len(texts) <= limit + 1:
        unread = split_unread(texts[-1])
        if unread is None:
            return texts
        starts = []
        rest = operators_unread(texts[-1], starts)
        later = restart_text(texts[-1], unread, starts)
        if later is not None:
            texts.append(later)
        elif rest is None:
            return texts
        else:
            lines = rest.split("\n") if rest else []
            texts += ["\n".join(lines[index:]) for index in range(len(lines))]
            break
    return texts if len(texts) <= limit + 1 else None
