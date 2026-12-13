"""A fake gh for the repo-cleanup, retrospective cutoff, phase gate, and automode hook tests.

The tests put a `gh` wrapper that runs this file first on PATH. It answers only
the read commands that the scripts use, from the JSON file that FAKE_GH_DATA
names, and appends each argument list to the file that FAKE_GH_LOG names. Any
other command fails, so a script that tries to change GitHub state fails too.

The data file has these optional keys:

- "fail": an error message; every command prints it and exits 1.
- "prs": PRs by head branch, each with "number" and "headRefOid", newest
  first. An entry with "state": "OPEN" is open; each other entry is merged.
  `gh pr list --state merged --limit N --json number,headRefName,headRefOid`
  gets the merged PRs of every head branch, "headRefName" added, at most N
  of them; without --limit, at most 30, as gh does.
- "pr_view": PRs by the argument of `gh pr view`.
- "issues": issues by the argument of `gh issue view`, a number or a URL.
- "comments": pages of repository comments, for
  `gh api --paginate repos/{owner}/{repo}/issues/comments...`. Each page is a
  list; the pages print one after another, with no separator.
- "merged": merged PR numbers, for `gh pr list --state merged --json number`.
- "graphql": the repository for `gh api graphql`, as {"nameWithOwner": "o/r",
  "issues": {"12": issue}}. Each `issue(number: N)` field of the query, with
  an optional alias, gets the issue of N, whatever fields the query asks for.
  N can be a literal or `$number`, from `-F number=N`. A missing issue is null
  with a NOT_FOUND error, and gh exits 1, as the real gh does. Its optional
  "commits" key answers an `object(oid: $head)` field, with `-f head=<sha>`:
  the commit object of that full SHA, or of the key "*" for each other SHA.
  A SHA with no answer gets null, as GitHub answers for a commit that it
  lacks. Its optional "pulls" key answers a `pullRequest(number: $number)`
  field with the PR of that number, whatever fields the query asks for; a
  missing PR is null with a NOT_FOUND error, as for an issue. The keys
  squashMergeAllowed, mergeCommitAllowed, and rebaseMergeAllowed answer the
  fields of those names that the query asks for.
"""

from __future__ import annotations

import json
import os
import re
import sys


def option(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args[:-1] else None


def graphql(args: list[str], repository: dict) -> int:
    """Answer each issue(number: N) field of a GraphQL query from the issue data."""
    fields = dict(args[i + 1].split("=", 1) for i, arg in enumerate(args[:-1])
                  if arg in ("-F", "-f"))
    answer, errors = {"nameWithOwner": repository["nameWithOwner"]}, []
    for alias, number in re.findall(r"(?:(\w+):\s*)?issue\(number:\s*(\$number|\d+)\)",
                                    fields["query"]):
        key, number = alias or "issue", fields["number"] if number == "$number" else number
        answer[key] = repository["issues"].get(number)
        if answer[key] is None:
            errors.append({"type": "NOT_FOUND", "path": ["repository", key],
                           "message": f"Could not resolve to an Issue with the number of {number}."})
    if re.search(r"pullRequest\(number:\s*\$number\)", fields["query"]):
        answer["pullRequest"] = repository.get("pulls", {}).get(fields["number"])
        if answer["pullRequest"] is None:
            errors.append({"type": "NOT_FOUND", "path": ["repository", "pullRequest"],
                           "message": f"Could not resolve to a PullRequest with the number of {fields['number']}."})
    for name in ("squashMergeAllowed", "mergeCommitAllowed", "rebaseMergeAllowed"):
        if re.search(rf"\b{name}\b", fields["query"]):
            answer[name] = repository.get(name, True)
    if re.search(r"object\(oid:\s*\$head\)", fields["query"]):
        commits = repository.get("commits", {})
        answer["object"] = commits.get(fields["head"], commits.get("*"))
    print(json.dumps({"data": {"repository": answer}, **({"errors": errors} if errors else {})}))
    if errors:
        print("gh: " + errors[0]["message"], file=sys.stderr)
    return 1 if errors else 0


def main() -> int:
    args = sys.argv[1:]
    with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(args) + "\n")
    with open(os.environ["FAKE_GH_DATA"], encoding="utf-8") as handle:
        data = json.load(handle)
    if "fail" in data:
        print(data["fail"], file=sys.stderr)
        return 1
    heads = option(args, "--json") == "number,headRefName,headRefOid"
    if args[:2] == ["pr", "list"] and option(args, "--state") == "merged" and heads:
        listed = [dict(pr, headRefName=branch) for branch, entries in data.get("prs", {}).items()
                  for pr in entries if pr.get("state") != "OPEN"]
        print(json.dumps(listed[:int(option(args, "--limit") or 30)]))
        return 0
    merged_numbers = option(args, "--state") == "merged" and option(args, "--json") == "number"
    if args[:2] == ["pr", "list"] and merged_numbers:
        print(json.dumps([{"number": number} for number in data.get("merged", [])]))
        return 0
    comments = [arg for arg in args if arg.startswith("repos/{owner}/{repo}/issues/comments")]
    if args[:1] == ["api"] and "--paginate" in args and comments:
        sys.stdout.write("".join(json.dumps(page) for page in data.get("comments", [[]])))
        return 0
    if args[:2] == ["pr", "view"] and len(args) > 2:
        if args[2] in data.get("pr_view", {}):
            print(json.dumps(data["pr_view"][args[2]]))
            return 0
        print(f"no pull requests found for {args[2]}", file=sys.stderr)
        return 1
    if args[:2] == ["issue", "view"] and len(args) > 2:
        if args[2] in data.get("issues", {}):
            print(json.dumps(data["issues"][args[2]]))
            return 0
        print(f"GraphQL: Could not resolve to an issue or pull request ({args[2]})",
              file=sys.stderr)
        return 1
    if len(args) == 2 and args[0] == "api":
        target = re.fullmatch(r"repos/\{owner\}/\{repo\}/(issues|pulls)/(\d+)", args[1])
        if target and (pull := data.get("graphql", {}).get("pulls", {}).get(target[2])):
            value = {"pull_request": {}} if target[1] == "issues" else {"head": {"sha": pull["headRefOid"]}}
            print(json.dumps({"number": pull["number"], **value}))
            return 0
    if args[:2] == ["api", "graphql"] and "graphql" in data:
        return graphql(args, data["graphql"])
    print(f"fake gh: unsupported command: {' '.join(args)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
