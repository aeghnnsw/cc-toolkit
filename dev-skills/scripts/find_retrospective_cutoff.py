#!/usr/bin/env python3
"""Find the latest retrospective cutoff for this checkout on a merged PR.

Run from the checkout root. Copy the Session coverage line from stderr
directly above the Reviewed through line of the Navigation retrospective
comment. The identifier covers the host, the checkout and the default
transcript roots. Added worktrees vary from batch to batch, so --worktree does
not change it. A record without this pair cannot advance the cutoff.

On success stdout gives the cutoff and PR, such as 2026-11-21T05:16:55Z PR #444.
The UTC timestamp may use Z or +00:00, fractional seconds and backticks.
Exit 1 with no match means omit --after. A FAIL message blocks publication.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import socket
import subprocess
import sys

from dev_skills_lib.retro import checkout_roots, transcript_roots

# Python puts the folder of this script on sys.path, so the sibling module loads.
from retro_sessions import timestamp

HEADING = "Navigation retrospective"
FIELD = (r"(?:\*\*)?Reviewed through:(?:\*\*)?[ \t]*`?"
         r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?)(?:Z|\+00:00)")
COMMENTS = "repos/{owner}/{repo}/issues/comments?per_page=100"
# gh needs a limit; this one is greater than the number of pull requests.
LIMIT = "100000"


def gh(*args: str) -> list:
    """Return the JSON lists that gh prints, or exit 1 with its error."""
    name = " ".join(arg for arg in args[:2] if not arg.startswith("-"))
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit("FAIL: gh is not installed")
    if result.returncode:
        sys.exit(f"FAIL: gh {name} failed:\n{result.stderr.strip()}")
    # gh can print one JSON list for each page, one after another.
    decoder, text, index, items = json.JSONDecoder(), result.stdout.strip(), 0, []
    try:
        while index < len(text):
            page, index = decoder.raw_decode(text, index)
            if not isinstance(page, list):
                raise ValueError(page)
            items += page
            index = len(text) - len(text[index:].lstrip())
    except ValueError:
        sys.exit(f"FAIL: gh {name} printed no JSON list")
    return items


def session_coverage() -> str:
    """Identify the checkout without printing its path or writing to Git."""
    try:
        main = checkout_roots(".")[0]
        info = main.stat()
        roots = [[(str(path), path.is_dir()) for path in paths] for paths in transcript_roots()]
        # The empty list stood for the added worktrees, which no longer count
        # (#1144); it keeps the digest of each run without --worktree.
        identity = [socket.gethostname(), str(main), info.st_dev, info.st_ino, roots, []]
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError):
        sys.exit("FAIL: cannot identify session coverage for this checkout")
    digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    return f"**Session coverage:** {digest}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worktree", type=Path, action="append", default=[],
                        help="additional worktree path passed to retro_sessions.py (repeatable); "
                             "accepted for older commands, and does not change the coverage")
    parser.parse_args()
    coverage = session_coverage()
    field = re.compile(r"^" + re.escape(coverage) + r"\r?\n" + FIELD, re.MULTILINE)
    found = []
    for comment in gh("api", "--paginate", COMMENTS):
        body = comment.get("body") or ""
        if HEADING in body:
            number = int(comment["issue_url"].rsplit("/", 1)[1])
            for match in field.finditer(body):
                cutoff = match.group(1) + "Z"
                try:
                    found.append((timestamp(cutoff), number, cutoff))
                except ValueError:
                    continue  # The time does not exist.
    if found:
        merged = {pull["number"] for pull in gh("pr", "list", "--state", "merged",
                                                 "--limit", LIMIT, "--json", "number")}
        found = [item for item in found if item[1] in merged]
    print(coverage, file=sys.stderr)
    if not found:
        sys.exit(f"No {HEADING} record for this session coverage with a Reviewed through cutoff on a merged pull request.")
    _, number, cutoff = max(found)
    print(f"{cutoff} PR #{number}")


if __name__ == "__main__":
    main()
