"""GitHub lookups for the project lead."""
from __future__ import annotations

import json
import os
import re
import subprocess

from dev_skills_lib import gitx
from dev_skills_lib.issue_refs import issue_refs, section
from dev_skills_lib.lead.state import ACTIVE, DONE, Refused, parse_time, recommendations, with_period

COMMIT = re.compile(r"[0-9a-f]{7,40}")
# task add shows each issue with gh, which the lead hook blocks for the lead itself (#725).
ISSUE_FIELDS = "number,title,state,url"
ISSUE_STATES = ("OPEN", "CLOSED")
BLOCKERS = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    issue(number: $number) {
      body
      blockedBy(first: 100) {
        totalCount
        nodes { number state title repository { nameWithOwner } }
      }
    }
  }
}"""
ISSUE_URL = re.compile(r"https://[^/\s]+/[^/\s]+/[^/\s]+/issues/(\d+)")
# gh runs for the working tree, not for a repository that one of these variables names.
GH_REPOSITORY_VARIABLES = ("GH_REPO", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
GH_TIMEOUT = 60
# start asks gh for the open issues with the needs-triage label (#800), and names each one that no unfinished task
# and no waiting item names. On an idle turn, it also asks for the ready-for-agent issues. A turn waits for start,
# so its call ends sooner than the check of task add.
TRIAGE_LABEL = "needs-triage"
READY_LABEL = "ready-for-agent"
ISSUE_LIMIT = 1000
TITLE_LIMIT = 80
START_GH_TIMEOUT = 20
# start asks gh for the PRs of the branch of each running or pr-open task (#794): a worker's turn end can wake another
# worker in place of the lead, so the lead missed a merge.
PR_FIELDS = "number,state,mergedAt,mergeCommit"
# task merged without a commit asks gh for the merge commit of its PR (#1159). A due line names NO_COMMIT when gh
# gives no merge commit.
MERGE_FIELDS = "number,state,mergeCommit"
NO_COMMIT = "<commit>"
PR_LIMIT = 100
PLUGIN_MANIFEST = re.compile(r"([^/]+)/\.(?:claude|codex|antigravity)-plugin/plugin\.json")
# In host manifests, a top-level field has two spaces of indentation.
VERSION_CHANGE = re.compile(r'^([-+])  "version"[ \t]*:[ \t]*"([0-9]+\.[0-9]+\.[0-9]+)"[ \t]*,?[ \t]*\r?$',
                            re.MULTILINE)
# An issue that a task title or an item names as "#N". "owner/repo#N" names an issue of another repository; a URL
# names an issue only when it is the URL that gh gives.
ISSUE_NUMBER = re.compile(r"(?<![\w./-])#(\d+)(?!\d)")
ISSUE_REFUSAL = ("task add records only an issue that gh shows. When the number is wrong, ask the user for the right "
                 "one.")


class GhFailed(Exception):
    """gh failed: it is missing, did not end in time, or exited with an error. The message is the reason."""


def run_gh(*args: str, timeout: int = GH_TIMEOUT):
    """Run gh with `args` for the repository of the working tree, and return its JSON output, or None for output
    that is not JSON. Raise GhFailed with the reason when gh is missing, does not end in `timeout` seconds, or
    fails."""
    env = {key: value for key, value in os.environ.items() if key not in GH_REPOSITORY_VARIABLES}
    try:
        result = subprocess.run(["gh", *args], capture_output=True, env=env, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        raise GhFailed(with_period(str(error))) from None
    if result.returncode:
        reason = " ".join(result.stderr.decode("utf-8", "replace").split()) or f"exit status {result.returncode}"
        raise GhFailed(with_period(reason))
    try:
        return json.loads(result.stdout.decode("utf-8"))
    except (ValueError, RecursionError):
        return None


def raised_package(number: int) -> str | None:
    """Return the one plugin whose host manifests show a version increase."""
    endpoint = f"repos/{{owner}}/{{repo}}/pulls/{number}/files?per_page=100"
    try:
        pages = run_gh("api", "--paginate", "--slurp", endpoint, timeout=START_GH_TIMEOUT)
    except GhFailed:
        return None
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        return None
    packages = set()
    for page in pages:
        for file in page:
            if not isinstance(file, dict) or not isinstance(file.get("filename"), str):
                return None
            match = PLUGIN_MANIFEST.fullmatch(file["filename"])
            if not match or file.get("status") != "modified":
                continue
            patch = file.get("patch")
            if not isinstance(patch, str):
                return None
            changes = VERSION_CHANGE.findall(patch)
            if len(changes) != 2 or changes[0][0] != "-" or changes[1][0] != "+":
                continue
            try:
                old, new = (tuple(map(int, value.split("."))) for _, value in changes)
            except ValueError:
                return None
            if new > old:
                packages.add(match[1])
    return packages.pop() if len(packages) == 1 else None


def retro_heading(batch: int) -> str:
    return f"## Navigation retrospective for batch {batch}"


def check_retrospective(batch: int, number: int) -> None:
    """Check the published record on the last merged PR of this batch."""
    endpoint = f"repos/{{owner}}/{{repo}}/issues/{number}/comments?per_page=100"
    try:
        pages = run_gh("api", "--paginate", "--slurp", endpoint)
    except GhFailed as failed:
        raise Refused(f"Cannot check the retrospective on PR #{number}: {failed}") from None
    if not isinstance(pages, list) or not all(isinstance(page, list) for page in pages):
        raise Refused(f"Cannot read the comments on PR #{number}.")
    heading = retro_heading(batch)
    # Custom session folders omit coverage. The batch heading stays the same after worktree cleanup.
    record = re.compile(re.escape(heading) + r"[ \t]*\r?\n(?:[ \t]*\r?\n)*"
                        r"(?:\*\*Session coverage:\*\* [0-9a-f]{64}\r?\n)?"
                        r"\*\*Reviewed through:\*\* (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)[ \t]*(?:\r?\n|$)", re.ASCII)
    for page in pages:
        for comment in page:
            body = comment.get("body") if isinstance(comment, dict) else None
            match = record.match(body) if isinstance(body, str) else None
            if match:
                try:
                    parse_time(match[1])
                except ValueError:
                    continue
                return
    raise Refused(f"PR #{number} needs the published retrospective for batch {batch}. "
                  f"Ask the worker to post or correct the comment starting with '{heading}', then verify again.")


def blocker_data(query: str, *fields: str) -> dict:
    answer = run_gh("api", "graphql", *fields, "-f", f"query={query}")
    if answer.get("errors"):
        raise GhFailed
    return answer["data"]


def section_blockers(refs: list[tuple[str, int]]) -> list[dict | None]:
    """Read the remaining issues in one call while task add holds the lead lock."""
    if not refs:
        return []
    fields = []
    for i, (repo, number) in enumerate(refs):
        owner, name = repo.split("/")
        fields.append(f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ "
                      f"issue(number: {number}) {{ number state title repository {{ nameWithOwner }} }} }}")
    data = blocker_data("query { " + " ".join(fields) + " }")
    return [(data.get(f"r{i}") or {}).get("issue") for i in range(len(fields))]


def blocker_lines(number: int) -> list[str]:
    """Show open blockers without exposing issue text to the lead."""
    lines = []
    try:
        data = blocker_data(BLOCKERS, "-F", "owner={owner}", "-F", "name={repo}", "-F", f"number={number}")
        repository = data["repository"]
        repo = repository["nameWithOwner"].lower()
        issue = repository["issue"]
        native = issue["blockedBy"]
        seen = set()
        complete = collect_blockers(native["nodes"], repo, seen, lines)
        refs, problems = issue_refs(section(issue["body"], "Blocked by"), blockers=True)
        extra = dict.fromkeys(((other or repo).lower(), n) for other, n in refs)
        nodes = section_blockers([key for key in extra if key not in seen])
        sections_complete = collect_blockers(nodes, repo, seen, lines)
        if not complete or not sections_complete or native["totalCount"] != len(native["nodes"]):
            raise ValueError
        if problems:
            lines.append(f"Blockers of #{number}: not read (invalid Blocked by section)")
    except GhFailed:
        lines.append(f"Blockers of #{number}: not read (gh api graphql failed)")
    except (KeyError, TypeError, ValueError, AttributeError):
        lines.append(f"Blockers of #{number}: not read (invalid or incomplete response)")
    return lines


def collect_blockers(nodes: list, repo: str, seen: set, lines: list[str]) -> bool:
    """Keep readable blockers even when GitHub returns a null or malformed issue."""
    complete = True
    for node in nodes:
        try:
            other = node["repository"]["nameWithOwner"]
            state, n = node["state"], node["number"]
            if not (isinstance(other, str) and re.fullmatch(r"[\w.-]+/[\w.-]+", other)
                    and type(n) is int and n > 0 and state in ISSUE_STATES):
                raise ValueError
            key = (other.lower(), n)
            if state == "OPEN" and key not in seen:
                title = node["title"]
                if not (isinstance(title, str) and title.strip() and title.replace("\u200d", "").isprintable()):
                    raise ValueError
                prefix = "" if other.lower() == repo else other
                lines.append(f"Blocked by {prefix}#{n} (OPEN): {title}")
            seen.add(key)
        except (KeyError, TypeError, ValueError):
            complete = False
    return complete


def show_issue(number: int) -> str:
    """Return the checked issue and a best-effort list of its open blockers.

    The check fails closed: it takes only a JSON object with the number as an integer, a title on one line, the
    state OPEN or CLOSED, and the URL of issue `number`. So a missing or failed gh, a pull request (gh 2.105.0
    shows one for its number, with the URL /pull/N), and any other output raise Refused.
    """
    try:
        issue = run_gh("issue", "view", str(number), "--json", ISSUE_FIELDS)
    except GhFailed as failed:
        raise Refused(f"gh issue view {number} failed: {failed} {ISSUE_REFUSAL}") from None
    if not isinstance(issue, dict):
        issue = {}
    url, title = issue.get("url"), issue.get("title")
    if isinstance(url, str) and url.endswith(f"/pull/{number}"):
        raise Refused(f"#{number} is a pull request, not an issue. {ISSUE_REFUSAL}")
    match = ISSUE_URL.fullmatch(url) if isinstance(url, str) else None
    if not (type(issue.get("number")) is int and issue["number"] == number and isinstance(title, str)
            and title.strip() and title.isprintable() and issue.get("state") in ISSUE_STATES
            and match and match.group(1) == str(number)):
        raise Refused(f"gh issue view {number} printed no issue #{number}: the check takes only a JSON object with "
                      "its number, a title on one line, the state OPEN or CLOSED, and its issue URL. "
                      f"{ISSUE_REFUSAL}")
    return "\n".join([f"Issue #{number}: {title} ({issue['state']}).", *blocker_lines(number)])


def named_issues(state: dict, issues: list[dict]) -> set[int]:
    """Return the numbers of `issues`, gh's list of numbers and URLs, that an unfinished task or a waiting item
    names: an issue of the task, or "#N" in its title; "#N" or the issue's URL in an item's text,
    Recommended lines, or link. A finished task does not count: when its issue still waits for triage, the triage
    fell through."""
    unfinished = [task for task in state["tasks"] if task["state"] not in DONE]
    texts = [task["title"] for task in unfinished]
    for item in state["items"]:
        texts += [item["text"], item["link"] or "", *recommendations(item)]
    numbers = {int(number) for value in texts for number in ISSUE_NUMBER.findall(value)}
    numbers |= {issue for task in unfinished for issue in task["issues"]}
    urls = {match.group(0) for value in texts for match in ISSUE_URL.finditer(value)}
    return {issue["number"] for issue in issues if issue["number"] in numbers or issue["url"] in urls}


def branch_prs(branch: str) -> list[dict]:
    """Return gh's list of the PRs of head branch `branch`, each with an integer number and a state (#794). Raise
    GhFailed for other output, as the lookup of the needs-triage issues does."""
    try:
        prs = run_gh("pr", "list", "--head", branch, "--state", "all", "--json", PR_FIELDS, "--limit", str(PR_LIMIT),
                     timeout=START_GH_TIMEOUT)
    except GhFailed as failed:
        raise GhFailed(f"gh pr list --head {branch}: {failed}") from None
    if not (isinstance(prs, list) and all(isinstance(pr, dict) and type(pr.get("number")) is int
                                          and isinstance(pr.get("state"), str) for pr in prs)):
        raise GhFailed("gh pr list printed no list of PRs with a number and a state.")
    return prs


def merge_commit(pr: dict) -> str:
    """Return the merge commit of a PR from gh, or a placeholder when gh gives none."""
    commit = pr.get("mergeCommit")
    oid = commit.get("oid") if isinstance(commit, dict) else None
    return oid if isinstance(oid, str) and COMMIT.fullmatch(oid) else NO_COMMIT


def looked_up_commit(name: str, number: int) -> str:
    """Return the merge commit that gh gives for merged PR `number` of task `name` (#1159): the lead may run no gh
    command. Raise Refused when the lookup fails, the PR is not merged, or gh gives no merge commit."""
    manual_form = f"Give the merge commit: task merged {name} {number} {NO_COMMIT}."
    try:
        pr = run_gh("pr", "view", str(number), "--json", MERGE_FIELDS)
    except GhFailed as failed:
        raise Refused(f"gh pr view {number} failed: {failed} {manual_form}") from None
    state = pr.get("state") if isinstance(pr, dict) and type(pr.get("number")) is int and pr["number"] == number \
        else None
    if state in ("OPEN", "CLOSED"):
        raise Refused(f"PR #{number} is {state} on GitHub, not merged. Run task merged after the merge.")
    commit = merge_commit(pr) if state == "MERGED" else NO_COMMIT
    if commit == NO_COMMIT:
        raise Refused(f"gh pr view {number} shows no merged PR #{number} with a merge commit. {manual_form}")
    return commit


def merged_since(pr: dict, started: str | None) -> bool:
    """Return whether a merged PR merged at or after its task started; a time that cannot be read counts."""
    try:
        return parse_time(pr["mergedAt"]) >= parse_time(started)
    except (KeyError, TypeError, ValueError):
        return True


def worktree_branches() -> dict[str, str]:
    """Return the non-default branches checked out in this repository, keyed by worktree path."""
    try:
        trees = gitx.run(".", "worktree", "list", "--porcelain", "-z")
        remotes = gitx.run(".", "remote")
        names = remotes.stdout.splitlines()
        remote = names[0] if len(names) == 1 else "origin"
        prefix = f"refs/remotes/{remote}/"
        default = gitx.run(".", "symbolic-ref", "--quiet", prefix + "HEAD")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return {}
    if trees.returncode or remotes.returncode or default.returncode not in (0, 1):
        return {}
    skip = {"main", "master"} if default.returncode else {default.stdout.strip().removeprefix(prefix)}
    branches = {}
    path = None
    for field in trees.stdout.split("\0"):
        if field.startswith("worktree "):
            path = field.removeprefix("worktree ")
        elif path and field.startswith("branch refs/heads/"):
            branch = field.removeprefix("branch refs/heads/")
            if branch not in skip:
                branches[os.path.realpath(path)] = branch
    return branches


def pr_lines(state: dict) -> tuple[list[tuple[str, str]], str | None]:
    """Return the name and a due line for each open or merged PR of the branch of a running or pr-open task that the lead state
    does not record (#794), and the reason of the first failed lookup, which stops the others.

    A PR that any task records is known: two workers merged PRs of one branch. A merged PR counts only when it
    merged after the task started, and a closed PR that did not merge gets no line."""
    known = {pr["number"] for task in state["tasks"] for pr in task["prs"]}
    lines, shown, branch_lists = [], set(), {}
    branches = None
    for task in state["tasks"]:
        if task["state"] not in ACTIVE:
            continue
        branch = task.get("branch")
        if not branch and task.get("worktrees"):
            if branches is None:
                branches = worktree_branches()
            path = os.path.realpath(task["worktrees"][-1])
            # Git can still list a removed worktree until the next prune.
            if os.path.exists(os.path.join(path, ".git")):
                branch = branches.get(path)
        if not branch:
            continue
        if branch not in branch_lists:
            try:
                branch_lists[branch] = branch_prs(branch)
            except GhFailed as failed:
                return lines, str(failed)
        name, open_here = task["name"], {pr["number"] for pr in task["prs"] if not pr["merged"]}
        for pr in sorted(branch_lists[branch], key=lambda pr: pr["number"]):
            number, merged = pr["number"], pr["state"] == "MERGED"
            if number in shown:
                continue
            if merged and number in open_here:
                line = (f"PR #{number} of {name} merged on GitHub, and the lead state records it as open: run "
                        f"task merged {name} {number} {merge_commit(pr)}.")
            elif number in known:
                continue
            elif pr["state"] == "OPEN":
                line = (f"PR #{number} of {name} is open on GitHub, and the lead state does not record it: run "
                        f"task pr {name} {number}, with --package <name> when it raises a package version.")
            elif merged and merged_since(pr, task.get("started")):
                line = (f"PR #{number} of {name} merged on GitHub, and the lead state does not record it: run "
                        f"task pr {name} {number}, then task merged {name} {number} {merge_commit(pr)}.")
            else:
                continue
            lines.append((f"#{number}", line))
            shown.add(number)
    return lines, None


def open_issues(state: dict, label: str, fields: str) -> list[dict]:
    """Return the open issues with `label` that no unfinished task or waiting item names, by number. Raise GhFailed
    when the lookup fails or prints something else."""
    try:
        issues = run_gh("issue", "list", "--label", label, "--state", "open", "--json", fields,
                        "--limit", str(ISSUE_LIMIT), timeout=START_GH_TIMEOUT)
    except GhFailed as failed:
        raise GhFailed(f"gh issue list --label {label}: {failed}") from None
    if not (isinstance(issues, list) and all(isinstance(issue, dict) and type(issue.get("number")) is int
                                             and all(isinstance(issue.get(field), str)
                                                     for field in fields.split(",") if field != "number")
                                             for issue in issues)):
        raise GhFailed(f"gh issue list --label {label} printed no list of issues with {fields}.")
    named = named_issues(state, issues)
    return [issue for number, issue in sorted({issue["number"]: issue for issue in issues}.items())
            if number not in named]


def triage_issues(state: dict) -> list[int]:
    """Return the open needs-triage issues that nothing names: workers filed such issues, and no step of the lead
    planned their triage (#800)."""
    return [issue["number"] for issue in open_issues(state, TRIAGE_LABEL, "number,url")]


def ready_issues(state: dict) -> list[tuple[int, str]]:
    """Return the number and the title of each open ready-for-agent issue that nothing names. A title comes from
    GitHub, so it becomes one short line of printable text."""
    found = []
    for issue in open_issues(state, READY_LABEL, "number,title,url"):
        title = " ".join("".join(char if char.isprintable() else " " for char in issue["title"]).split()).replace('"', "'")
        found.append((issue["number"], title if len(title) <= TITLE_LIMIT else title[:TITLE_LIMIT - 1] + "…"))
    return found
