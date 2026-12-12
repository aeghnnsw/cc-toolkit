#!/usr/bin/env python3
"""Check that a ticket can start matt-automode phase 4, before any coding.

Usage, from the checkout root:

    python3 dev-skills/scripts/phase_gate.py --ticket N

The script reads the current repository with `gh api graphql`, and the Git
work tree of the current folder with `git`, and makes these checks:

1. Ticket: issue N exists in the current repository.
2. Spec: the ticket's native GitHub parent issue, or else the issue that the
   "## Parent" section of the ticket body references, exists. When the ticket
   names no parent, it is its own spec, and the check passes.
3. Blockers: each native "blocked by" issue, and each issue that the
   "## Blocked by" section of the ticket body references, has at least one
   merged pull request that closes it. A line such as
   "None (can start immediately)" names no blocker. A line that starts with
   "None" and also references an issue fails the check.
4. Worktree: no tracked file differs from HEAD, as
   `git status --porcelain --untracked-files=no --ignore-submodules=none`
   lists them. A tracked file that an assume-unchanged or skip-worktree flag
   hides from git status differs when its content differs from the index, or
   when it is missing and has no skip-worktree flag. Untracked and ignored
   files, such as the planning folder, do not count.
5. Commits: HEAD has no commit that the default branch of origin lacks. The
   default branch is the branch that refs/remotes/origin/HEAD names.

The Git checks find code that changed before the gate passed. They run also
when gh fails.

A body section references an issue as "#123", or as
"https://github.com/OWNER/REPO/issues/123" of the current repository. A
complete HTML comment, "<!-- ... -->", is not part of a line. A reference to
another repository, or a line that the script cannot read as an issue
reference, fails the check.

The script prints one line for each check, "PASS ..." or "FAIL ...", and then
a summary line.

Exit status: 0 when every check passes; 1 when a check fails or cannot be
decided, which includes any gh or git error; 2 for a usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

# The default closing PR list has the open and merged PRs, and no closed PR
# that did not merge. A connection gives at most 100 nodes. The script fails
# when the blockedBy connection has more nodes than it read. A merged PR among
# the closing PRs that it read passes a blocker; without one, the script fails
# when the closing PR connection has more nodes than it read.
BLOCKER = """
fragment Blocker on Issue {
  number
  repository { nameWithOwner }
  closedByPullRequestsReferences(first: 100) { totalCount nodes { number merged state } }
}"""
TICKET = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    issue(number: $number) {
      number
      body
      parent { number repository { nameWithOwner } }
      blockedBy(first: 100) { totalCount nodes { ...Blocker } }
    }
  }
}""" + BLOCKER
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.*?)[\s#]*$")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")
NONE = re.compile(r"^[*_`\s]*none\b", re.IGNORECASE)
COMMENT = re.compile(r"<!--.*?-->")
REFERENCE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+)/(issues|pull)/(\d+)\b"
                       r"|(?<![\w/#])(?:([\w.-]+/[\w.-]+))?#(\d+)\b")


class CannotDecide(Exception):
    """gh or git failed, so the script cannot decide a check."""


def graphql(query: str, *fields: str, timeout: float | None = None) -> dict:
    """Return the repository object of a gh GraphQL query.

    A missing issue comes back as None. Any other error, and no answer within timeout seconds, raises CannotDecide.
    """
    command = ["gh", "api", "graphql", "-F", "owner={owner}", "-F", "name={repo}",
               *fields, "-f", f"query={query}"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise CannotDecide("gh is not installed") from None
    except OSError as error:
        raise CannotDecide(f"gh cannot run: {error.strerror or error}") from None
    except subprocess.TimeoutExpired:
        raise CannotDecide(f"gh api graphql gave no answer in {timeout:g} s") from None
    try:
        answer = json.loads(result.stdout)
        repository, errors = answer["data"]["repository"], answer.get("errors") or []
    except (ValueError, KeyError, TypeError, AttributeError):
        repository, errors = None, [{}]
    # gh exits 1 when a named issue does not exist. It still prints the data,
    # with the issue as null and a NOT_FOUND error on the path of the issue.
    missing = all(error.get("type") == "NOT_FOUND" and len(error.get("path") or []) == 2
                  for error in errors)
    if not isinstance(repository, dict) or not missing or (result.returncode and not errors):
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise CannotDecide("gh api graphql failed: " + " ".join(detail.split()))
    return repository


def git(*args: str, cwd: str | None = None) -> str:
    """Return the output of a read-only git command in the current folder, or in cwd."""
    try:
        result = subprocess.run(["git", "--no-optional-locks", *args], capture_output=True,
                                text=True, cwd=cwd)
    except FileNotFoundError:
        raise CannotDecide("git is not installed") from None
    if result.returncode:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        raise CannotDecide(f"git {args[0]} failed: " + " ".join(detail.split()))
    return result.stdout


def flagged_paths() -> list[str]:
    """Return each tracked path that a flag hides from git status, and that differs from the index.

    An assume-unchanged or skip-worktree flag hides a changed file from git
    status. A missing file with a skip-worktree flag is outside a sparse
    checkout, so it does not count. A flagged submodule always counts.
    """
    # git ends the path with a line break; the path itself can end in a space (#831).
    root = git("rev-parse", "--show-toplevel").rstrip("\n")
    flagged = {}
    for entry in git("ls-files", "-v", "-s", "-z", "--full-name", cwd=root).split("\0"):
        tag, _, rest = entry.partition(" ")
        if entry and (tag == "S" or tag.islower()):
            fields, _, path = rest.partition("\t")
            mode, index_object = fields.split()[:2]
            flagged[path] = (tag, mode, index_object)
    paths, files = [], []
    for path, (tag, mode, _) in flagged.items():
        present = os.path.lexists(os.path.join(root, path))
        if mode == "160000" or not present and tag != "S":
            paths.append(path)
        elif present:
            files.append(path)
    hashes = git("hash-object", "--", *files, cwd=root).split() if files else []
    return paths + [path for path, value in zip(files, hashes) if value != flagged[path][2]]


def changed_paths() -> list[str]:
    """Return each tracked path that differs from HEAD, in the index or the work tree."""
    entries = iter(git("status", "--porcelain", "-z", "--untracked-files=no",
                       "--ignore-submodules=none").split("\0"))
    paths = set(flagged_paths())
    for entry in entries:
        if entry:
            paths.add(entry[3:])
            if "R" in entry[:2]:
                paths.add(next(entries, ""))
            elif "C" in entry[:2]:
                next(entries, "")
    return sorted(paths - {""})


# What `git symbolic-ref --quiet` gives when the ref is not a symbolic ref, or does not exist.
NOT_SYMBOLIC = "git symbolic-ref failed: exit 1"


def default_ref(cwd: str | None = None) -> str:
    """Return the remote-tracking ref of the default branch of origin, such as origin/master.

    Git runs in the current folder, or in cwd.
    """
    try:
        head = git("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", cwd=cwd).strip()
    except CannotDecide as error:
        if str(error) != NOT_SYMBOLIC:
            raise
        raise CannotDecide("refs/remotes/origin/HEAD is not set. "
                           "Run `git remote set-head origin --auto`.") from None
    return head[len("refs/remotes/"):] if head.startswith("refs/remotes/") else head


def git_checks(results: list[bool]) -> None:
    """Add the results of the Git checks: changed tracked files, and commits ahead of origin."""
    try:
        paths = changed_paths()
        check(results, not paths, "worktree: " + (
            f"tracked files differ from HEAD: {', '.join(paths)}" if paths
            else "no tracked file differs from HEAD"))
    except CannotDecide as error:
        check(results, False, f"worktree: cannot decide: {error}")
    try:
        ref = default_ref()
        ahead = int(git("rev-list", "--count", f"refs/remotes/{ref}..HEAD"))
        check(results, not ahead, f"commits: HEAD has {ahead or 'no'} "
              f"commit{'s' if ahead > 1 else ''} that {ref} lacks")
    except (CannotDecide, ValueError) as error:
        check(results, False, f"commits: cannot decide: {error}")


def section(body: str, title: str) -> list[str]:
    """Return the lines under the first body heading named title."""
    lines, inside = [], False
    for line in body.splitlines():
        heading = HEADING.match(line)
        if heading and inside:
            break
        if heading:
            inside = heading.group(1).lower() == title.lower()
        elif inside:
            lines.append(line)
    return lines


def references(lines: list[str], repo: str, *, blockers: bool = False) -> tuple[list[int], list[str]]:
    """Return the issue numbers that the lines reference, and the problems."""
    numbers, problems = [], []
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
            elif other and other.lower() != repo.lower():
                problems.append(f"{match.group(0)} is in another repository")
            elif kind == "pull":
                problems.append(f"{match.group(0)} is a pull request, not an issue")
            else:
                numbers.append(int(url_number or short_number))
    return list(dict.fromkeys(numbers)), problems


def section_parent(body: str, repo: str) -> tuple[int | None, list[str]]:
    """Return the issue that the "## Parent" section of a body references, and the problems."""
    numbers, problems = references(section(body, "Parent"), repo)
    if len(numbers) > 1:
        problems.append("names more than one issue: " + ", ".join(f"#{n}" for n in numbers))
    return (numbers[0] if numbers and not problems else None), problems


def issues_query(numbers: list[int]) -> str:
    """Return a query that reads each issue under the alias i<number>."""
    fields = "\n".join(f"    i{n}: issue(number: {n}) {{ ...Blocker }}" for n in numbers)
    return ("query($owner: String!, $name: String!) {\n"
            f"  repository(owner: $owner, name: $name) {{\n{fields}\n  }}\n}}" + BLOCKER)


def check(results: list[bool], passed: bool, text: str) -> None:
    results.append(passed)
    print(("PASS " if passed else "FAIL ") + text)


def gate(ticket: int, results: list[bool]) -> None:
    """Run the checks for the ticket and add one result for each check."""
    repository = graphql(TICKET, "-F", f"number={ticket}")
    repo, issue = repository["nameWithOwner"], repository["issue"]
    if not issue:
        check(results, False, f"ticket: issue #{ticket} does not exist in {repo}")
        return
    check(results, True, f"ticket: issue #{ticket} exists in {repo}")
    body = issue["body"] or ""

    parent, body_parent, parent_problems = issue["parent"], None, []
    if not parent:
        body_parent, parent_problems = section_parent(body, repo)

    native, blocker_problems = {}, []
    blocked = issue["blockedBy"]
    if blocked["totalCount"] > len(blocked["nodes"]):
        blocker_problems.append(f"ticket #{ticket} has more than {len(blocked['nodes'])} "
                                "native blockers")
    for node in blocked["nodes"]:
        other = node["repository"]["nameWithOwner"]
        if other.lower() != repo.lower():
            blocker_problems.append(f"native blocker {other}#{node['number']} is in "
                                    "another repository")
        else:
            native[node["number"]] = node
    body_blockers, problems = references(section(body, "Blocked by"), repo, blockers=True)
    blocker_problems += [f"## Blocked by section: {problem}" for problem in problems]

    # One more query reads the body references that the ticket query lacks.
    extra = sorted(({body_parent} | set(body_blockers)) - set(native) - {None})
    fetched = graphql(issues_query(extra)) if extra else {}
    found = {**{n: fetched.get(f"i{n}") for n in extra}, **native}

    if parent:
        other = parent["repository"]["nameWithOwner"]
        label = ("" if other.lower() == repo.lower() else other) + f"#{parent['number']}"
        check(results, True, f"spec: native parent issue {label} exists")
    elif body_parent:
        exists = found[body_parent] is not None
        check(results, exists, f"spec: parent issue #{body_parent} from the ## Parent section "
              + ("exists" if exists else f"does not exist in {repo}"))
    elif parent_problems:
        for problem in parent_problems:
            check(results, False, f"spec: ## Parent section: {problem}")
    else:
        check(results, True, f"spec: ticket #{ticket} names no parent issue, so it is its own spec")

    for problem in blocker_problems:
        check(results, False, f"blockers: {problem}")
    blockers = sorted(set(body_blockers) | set(native))
    for number in blockers:
        node = found[number]
        if node is None:
            check(results, False, f"blocker #{number}: issue #{number} does not exist in {repo}")
            continue
        prs = node["closedByPullRequestsReferences"]
        merged = [f"#{pr['number']}" for pr in prs["nodes"] if pr["merged"]]
        others = ", ".join(f"#{pr['number']} ({pr['state']})" for pr in prs["nodes"])
        if merged:
            check(results, True, f"blocker #{number}: merged PR {', '.join(merged)} closes it")
        elif prs["totalCount"] > len(prs["nodes"]):
            check(results, False, f"blocker #{number}: has more than {len(prs['nodes'])} "
                  "closing PRs, and the script cannot read them all")
        else:
            check(results, False, f"blocker #{number}: no merged PR closes it"
                  + (f"; closing PRs: {others}" if others else ""))
    if not blockers and not blocker_problems:
        check(results, True, f"blockers: ticket #{ticket} has no blockers")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ticket", type=int, required=True, metavar="N",
                        help="the issue number of the ticket")
    ticket = parser.parse_args().ticket
    results: list[bool] = []
    try:
        gate(ticket, results)
    except CannotDecide as error:
        check(results, False, f"cannot decide: {error}")
    git_checks(results)
    failed = results.count(False)
    if failed:
        print(f"FAIL: do not start coding ticket #{ticket}; "
              f"{failed} of {len(results)} checks failed")
        sys.exit(1)
    print(f"PASS: ticket #{ticket} can start coding; all {len(results)} checks passed")


if __name__ == "__main__":
    main()
