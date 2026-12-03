#!/usr/bin/env python3
"""List the closing issues of merged PRs and their parents, and fail when one is still open.

repo-cleanup runs this script after it closes completed issues, with the
merged PRs of the cleanup. For each PR, gh reads its closing issue references:
the issues that a closing keyword in the PR, such as "Closes #N", names. For
each closing issue, the script also reads its parent: its native GitHub parent
issue, or else the issue that the "## Parent" section of its body references,
as phase_gate.py reads it. Each output line has three tab-separated fields:

- OPEN or CLOSED, the issue URL, and "merged PR <PR URL>";
- OPEN or CLOSED, the parent URL, and "parent of <issue URL>", once for each
  parent; or
- NONE, the PR URL, and "no closing issue references".

The exit status is 0 when every closing issue and parent is closed, 1 when one
is still open, and 2 when the check cannot run: gh fails, a PR is not merged,
or the script cannot read a "## Parent" section. It cannot read a section that
references another repository, a pull request, or more than one issue, or that
has a line that is not an issue reference or "None". The script runs only read
commands.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import NoReturn

from phase_gate import section_parent

ISSUE_URL = re.compile(r"(https://github\.com/([\w.-]+/[\w.-]+))/issues/\d+")


def fail(message: str) -> NoReturn:
    print(f"open_closing_issues: {message}", file=sys.stderr)
    sys.exit(2)


def gh(*args: str) -> dict:
    try:
        result = subprocess.run(["gh", *args], capture_output=True, text=True)
    except FileNotFoundError:
        fail("gh is not installed")
    if result.returncode != 0:
        fail(" ".join(result.stderr.split()) or f"gh {' '.join(args[:3])} failed")
    try:
        data = json.loads(result.stdout)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        fail(f"gh {' '.join(args[:3])} printed no JSON object")
    return data


def parent_of(issue: dict) -> dict | None:
    """Return the parent issue, with its state and URL, or None when the issue has none."""
    if issue.get("parent"):
        return issue["parent"]
    url = issue.get("url") or ""
    match = ISSUE_URL.fullmatch(url)
    number, problems = section_parent(issue.get("body") or "", match.group(2) if match else "")
    if problems:
        fail(f"cannot read the ## Parent section of {url}: {'; '.join(problems)}")
    if number is None:
        return None
    if not match:
        fail(f"cannot read the repository of issue {url!r}")
    return gh("issue", "view", f"{match.group(1)}/issues/{number}", "--json", "state,url")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("prs", nargs="+", metavar="pr", help="a PR number, URL, or branch")
    args = parser.parse_args()

    found_open, parent_urls = False, set()
    for arg in args.prs:
        pr = gh("pr", "view", arg, "--json", "number,state,url,closingIssuesReferences")
        url = pr.get("url", arg)
        if pr.get("state") != "MERGED":
            fail(f"PR {url} is not merged (state {pr.get('state')})")
        references = pr.get("closingIssuesReferences") or []
        if not references:
            print(f"NONE\t{url}\tno closing issue references", flush=True)
        for reference in references:
            issue = gh("issue", "view", str(reference.get("url") or reference.get("number")),
                       "--json", "state,url,body,parent")
            state = issue.get("state")
            found_open = found_open or state != "CLOSED"
            print(f"{state}\t{issue.get('url')}\tmerged PR {url}", flush=True)
            parent = parent_of(issue)
            if parent and parent.get("url") not in parent_urls:
                parent_urls.add(parent.get("url"))
                found_open = found_open or parent.get("state") != "CLOSED"
                print(f"{parent.get('state')}\t{parent.get('url')}\tparent of {issue.get('url')}",
                      flush=True)
    sys.exit(1 if found_open else 0)


if __name__ == "__main__":
    main()
