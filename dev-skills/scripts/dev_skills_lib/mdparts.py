"""The parts of a Markdown reference file: each level 2 heading outside a code fence starts a part."""
from __future__ import annotations

import re
from collections.abc import Iterator

FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LIST_ITEM = re.compile(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)]) {1,4}(?=\S)")


def unfenced_lines(text: str) -> Iterator[str]:
    """Yield Markdown lines outside fenced code blocks."""
    fence, indent = "", ""
    for line in text.splitlines():
        content = line.expandtabs(4)
        # Leaving a list item also ends an unclosed fence in that item.
        if content.strip() and not content.startswith(indent):
            fence, indent = "", ""
        content = content[len(indent):]
        if not fence:
            item = LIST_ITEM.match(content)
            if item:
                indent += " " * item.end()
                content = content[item.end():]
        mark = FENCE.match(content)
        if fence:
            if mark and mark.group(1).startswith(fence) and not content[mark.end():].strip():
                fence = ""
        elif mark and (mark.group(1)[0] == "~" or "`" not in content[mark.end():]):
            fence = mark.group(1)
        else:
            yield line


def read_parts(path: str, titles: dict[str, str], label: str) -> dict[str, str]:
    """Return the text of each part of the file by its key, without the empty lines at its ends.

    `titles` maps each key to the heading of its part, and `label`, a plural name such as "the phase rules", names
    the file in the messages. Raise ValueError when the file cannot be read, or when its level 2 headings are not each title
    once. The text before the first heading is no part.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"cannot read {label} {path}: {error}") from None
    keys = {title: key for key, title in titles.items()}
    parts: dict[str, list[str]] = {}
    current, fence = None, ""
    for line in text.splitlines():
        mark = FENCE.match(line)
        if mark:
            if not fence:
                fence = mark.group(1)
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = ""
        elif not fence and line.startswith("## "):
            title = line[3:].strip()
            if title not in keys or keys[title] in parts:
                raise ValueError(f"{label} {path} have an unknown or repeated part: {title}")
            current = keys[title]
            parts[current] = []
            continue
        if current:
            parts[current].append(line)
    missing = [title for key, title in titles.items() if key not in parts]
    if missing:
        raise ValueError(f"{label} {path} lack the part " + ", ".join(missing))
    return {key: "\n".join(lines).strip("\n") for key, lines in parts.items()}
