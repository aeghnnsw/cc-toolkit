"""How bash and zsh read a `((`: as arithmetic, or as two subshells (#934).

Each shell reads `((` as arithmetic only when the `(` inside it closes with `))`; else it reads `(` twice and runs
the text as commands. zsh looks for that `)` with quotes read as text (`dquote_parse` in zsh 5.9 `Src/lex.c`), and
bash with quotes read as quotes. So the guard reads a `((` only when the text before that `)` has forms that both
shells read alike.
"""

import re

# Parts that the shells read in other ways, or that can hide or add a `)`.
UNREAD_PARTS = ("'", '"', "`", "\\", "$((", "$[", "$$")
# In a command substitution, a part after which a `)` can close no command.
UNREAD_COMMAND_RE = re.compile(r"[#(]|<<|\bcase\b")
MAX_LINES = 16


def read_double_paren(text, index):
    """Return (kind, end) for the `((` at `text[index]`, as both shells read it, from the forms that they read alike.

    The kind is "arithmetic", with `end` after its `))`; "subshells", when the `)` of the `(` inside is on the line of
    the `((` and no `)` follows it; "open", when that `(` does not close in `text`; or None, when the guard cannot
    tell. `text` is one line, or the lines that the scan joins while a `((` is open.
    """
    depth = brackets = braces = 0
    position = index + 2
    while position < len(text):
        character = text[position]
        if text.startswith(UNREAD_PARTS, position):
            return None, None
        if text.startswith("$(", position):
            end = text.find(")", position)
            inner = text[position + 2:end]
            if end < 0 or UNREAD_COMMAND_RE.search(inner) or any(part in inner for part in UNREAD_PARTS):
                return None, None
            position = end
        elif text.startswith("${", position):
            braces += 1
            position += 1
        elif braces:
            if character in "()":
                return None, None
            braces -= character == "}"
        elif character == ")" and not depth:
            if brackets:
                return None, None
            if text.startswith("))", position):
                return "arithmetic", position + 2
            return ("subshells" if "\n" not in text[index:position] else None), None
        elif character == "]" and not brackets:
            return None, None
        else:
            depth += (character == "(") - (character == ")")
            brackets += (character == "[") - (character == "]")
        position += 1
    return ("open" if text.count("\n", index) < MAX_LINES else None), None
