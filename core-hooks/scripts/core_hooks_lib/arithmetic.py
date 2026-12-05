"""How bash and zsh read a `((` on one line: as arithmetic, or as two subshells (#934).

Each shell reads `((` as arithmetic only when the `(` inside it closes with `))`; else it reads `(` twice and runs the
text as commands. zsh finds that `)` with quotes read as text (`dquote_parse` in zsh 5.9 `Src/lex.c`), and bash with
quotes read as quotes, so the shells can differ.
"""


def double_paren_end(line, index, substitution_end):
    """Return how both shells read the `((` at `line[index]`, or None.

    The result is the index after its `))` when both read arithmetic that ends there, and `index` when both read two
    subshells. It is None when the `(` inside does not close in `line`, the shells close it at different places, or the
    text holds a part that zsh reads in a way that `_zsh_close` does not model. `substitution_end(text, start)` returns
    the index of the `)` that closes a `(` before `text[start]`, with quotes read as quotes, as bash reads them, or None.
    """
    closes = (substitution_end(line, index + 2), _zsh_close(line, index + 2, substitution_end))
    if None in closes:
        return None
    arithmetic = {line.startswith("))", close) for close in closes}
    if arithmetic == {True}:
        return closes[0] + 2 if closes[0] == closes[1] else None
    return index if arithmetic == {False} else None


def _zsh_close(line, index, substitution_end):
    """Return the index of the `)` from `line[index]` on that closes the `(` inside a `((`, as zsh finds it, or None.

    Quotes are text. zsh skips `$(...)`, and in `${...}` it counts no parentheses or brackets. A backtick, `$[`, an
    escaped `(`, `[`, or `]`, a quote in `${...}`, and a `]` or `)` that zsh reads as an error give None.
    """
    depth = brackets = braces = 0
    while index < len(line):
        character = line[index]
        if character == "`" or line.startswith("$[", index) or (
            character == "\\" and line[index + 1:index + 2] in "([]"
        ):
            return None
        if character == "\\" or line.startswith("$$", index):
            index += 2
        elif line.startswith("$(", index):
            end = substitution_end(line, index + 2)
            if end is None:
                return None
            index = end + 1
        elif line.startswith("${", index):
            braces += 1
            index += 2
        elif braces:
            if character == '"':
                return None
            braces -= character == "}"
            index += 1
        elif character == ")" and not depth:
            return index if not brackets else None
        elif character == "]" and not brackets:
            return None
        else:
            depth += (character == "(") - (character == ")")
            brackets += (character == "[") - (character == "]")
            index += 1
    return None
