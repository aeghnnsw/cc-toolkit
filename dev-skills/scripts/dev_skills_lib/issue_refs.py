"""GitHub issue references in Markdown sections."""
from __future__ import annotations

import re

from dev_skills_lib import mdparts

HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)[\s#]*$")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
NONE = re.compile(r"^[*_`\s]*none\b", re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->")
REFERENCE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/(issues|pull)/(\d+)\b"
                       r"|(?<![\w/#])(?:([\w.-]+/[\w.-]+))?#(\d+)\b")


def section(body: str, title: str) -> list[str]:
    """Return the lines under the first heading named title, ignoring fenced code throughout."""
    lines, inside = [], False
    for line in mdparts.unfenced_lines(body):
        heading = HEADING.match(line)
        if heading and inside:
            break
        if heading:
            inside = heading.group(1).lower() == title.lower()
        elif inside:
            lines.append(line)
    return lines


def issue_refs(lines: list[str], repo: str | None = None, *,
               blockers: bool = False) -> tuple[list[tuple[str, int]], list[str]]:
    """Return repository and number pairs. When given, repo restricts references to that repository."""
    refs, problems = [], []
    for line in lines:
        text = COMMENT.sub(" ", BULLET.sub("", line)).strip()
        if not text:
            continue
        # A part of an HTML comment that spans lines can hide a reference.
        found = [] if "<!--" in text or "-->" in text else list(REFERENCE.finditer(text))
        none = NONE.match(text)
        if not found and not none:
            problems.append(f"cannot read an issue reference in {text!r}")
        for match in found:
            url_repo, kind, url_number, short_repo, short_number = match.groups()
            other = url_repo or short_repo
            if blockers and none and kind != "pull":
                problems.append(f"None conflicts with {match.group(0)}. List each blocker on its own line. "
                                "If there are no blockers, keep None alone and move the note to another "
                                "section of the ticket body.")
            elif repo and other and other.lower() != repo.lower():
                problems.append(f"{match.group(0)} is in another repository")
            elif kind == "pull":
                problems.append(f"{match.group(0)} is a pull request, not an issue")
            else:
                refs.append((other or "", int(url_number or short_number)))
    return refs, problems
