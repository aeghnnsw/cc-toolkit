"""The GitHub reads of matt_automode.py: the queries of the spec issue, of the issue facts, and of the PR of a merge
permit, the check rollup of a head commit, which the merge check of the automode hook reads too, and the GitHub
probe of the sandbox block.

matt_automode.py and gates.py import this module. Python puts the folder of the script first on sys.path, so
phase_gate.py, a sibling of the script, imports too.
"""
from __future__ import annotations

import re

import phase_gate
from dev_skills_lib.automode.state import Refused

LABEL = "ready-for-agent"
PROBE_SECONDS = 10
PROBE = "query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { nameWithOwner } }"
# gh output of a missing or expired login, which a run outside the sandbox does not fix (#1143).
LOGIN_FAILURE = re.compile(r"gh auth login|not logged|no stored [^.]*credential|HTTP 401\b", re.IGNORECASE)
LABELS = "labels(first: 100) { nodes { name } }"
ISSUE = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    issue(number: $number) {
      number
      state
      %s
      subIssues(first: 100) {
        totalCount
        nodes { number body repository { nameWithOwner } %s }
      }
    }
  }
}""" % (LABELS, LABELS)
# The checks of a head commit (#793): GitHub's rollup state decides, as on the merge box of a PR. The hook reads
# them at a merge, and the merge permit reads them before (#851); both decide with rollup_checks.
ROLLUP = ("statusCheckRollup { state contexts(first: 100) { nodes { __typename ... on CheckRun { name status "
          "conclusion } ... on StatusContext { context state } } } }")
PENDING_STATES = frozenset({"PENDING", "EXPECTED"})
CHECK_STATES = PENDING_STATES | {"SUCCESS", "FAILURE", "ERROR"}
PASSED_RUNS = frozenset({"SUCCESS", "NEUTRAL", "SKIPPED"})
# The PR of a merge permit (#851): the merge methods of the repository, and the state, body, head, and reviews of
# the PR, with the checks of its last commit.
PULL = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    squashMergeAllowed
    mergeCommitAllowed
    rebaseMergeAllowed
    pullRequest(number: $number) {
      number
      state
      body
      headRefOid
      reviews(last: 100) { totalCount nodes { body commit { oid } } }
      commits(last: 1) { nodes { commit { oid %s } } }
    }
  }
}""" % ROLLUP
FACT = """
fragment Fact on Issue {
  number
  state
  %s
  closedByPullRequestsReferences(first: 100) { totalCount nodes { number merged } }
}""" % LABELS


def read_github(query: str, *fields: str) -> dict:
    """Return the repository of a gh GraphQL query; refuse when gh fails."""
    try:
        return phase_gate.graphql(query, *fields)
    except phase_gate.CannotDecide as error:
        raise Refused(f"cannot decide: {error}") from None


def label_names(issue: dict) -> list[str]:
    return [label["name"] for label in (issue.get("labels") or {}).get("nodes") or []]


def facts_query(numbers: list[int]) -> str:
    fields = "\n".join(f"    i{n}: issue(number: {n}) {{ ...Fact }}" for n in numbers)
    return ("query($owner: String!, $name: String!) {\n"
            f"  repository(owner: $owner, name: $name) {{\n{fields}\n  }}\n}}" + FACT)


def github_facts(numbers: list[int]) -> dict[int, dict]:
    """Return what GitHub reports for each issue: its state, its labels, and its merged closing PRs.

    Raise phase_gate.CannotDecide when gh fails, or when an issue or a field cannot be read.
    """
    repository = phase_gate.graphql(facts_query(numbers))
    facts = {}
    try:
        for number in numbers:
            issue = repository.get(f"i{number}")
            if issue is None:
                raise phase_gate.CannotDecide(f"issue #{number} does not exist")
            prs = issue["closedByPullRequestsReferences"]
            if prs["totalCount"] > len(prs["nodes"]):
                raise phase_gate.CannotDecide(f"#{number} has more closing PRs than the script reads")
            facts[number] = {"state": issue["state"].lower(), "labels": label_names(issue),
                             "merged": [pr["number"] for pr in prs["nodes"] if pr["merged"]]}
    except (KeyError, TypeError, AttributeError) as error:
        raise phase_gate.CannotDecide(f"gh gave an answer without the field {error}") from None
    return facts


def passed_check(node: dict) -> bool:
    if node.get("__typename") == "StatusContext":
        return node.get("state") == "SUCCESS"
    return node.get("status") == "COMPLETED" and node.get("conclusion") in PASSED_RUNS


def rollup_checks(rollup: dict | None) -> tuple[str | None, list[str]]:
    """Return the check rollup state of a head commit, or None for a head without checks, and the names of its
    checks that did not pass.

    Raise KeyError or TypeError for an answer without its fields, and phase_gate.CannotDecide for a state that
    the script does not know.
    """
    if rollup is None:
        return None, []
    state, nodes = rollup["state"], rollup["contexts"]["nodes"]
    if state not in CHECK_STATES:
        raise phase_gate.CannotDecide(f"GitHub gives the check state {state}, which matt-automode does not know")
    return state, [node.get("name") or node.get("context") or "(no name)" for node in nodes if not passed_check(node)]


def checks_text(head: str, state: str, names: list[str]) -> str:
    """Return why the checks of a head commit stop its merge."""
    pending = state in PENDING_STATES
    return (f"a check of the head {head} {'is pending' if pending else 'failed'} ({state}): "
            + (", ".join(names) or "GitHub names no check"))


def ticket_text(fact: dict) -> str:
    merged = ", ".join(f"#{number}" for number in fact["merged"])
    return f"{fact['state']}, " + (f"merged PR {merged}" if merged else "no merged PR")


def spec_text(fact: dict) -> str:
    return f"{fact['state']}, " + ("" if LABEL in fact["labels"] else "no ") + f"{LABEL} label"


def done(fact: dict) -> bool:
    """Return whether a ticket needs no more work: a merged PR closes it, or it is closed."""
    return fact["state"] == "closed" or bool(fact["merged"])


def github_problem(seconds: float = PROBE_SECONDS) -> str | None:
    """Return why one GitHub read of the repository fails or takes longer than seconds, or None when it answers."""
    try:
        repository = phase_gate.graphql(PROBE, timeout=seconds)
    except phase_gate.CannotDecide as error:
        return str(error)
    if not isinstance(repository.get("nameWithOwner"), str):
        return "gh api graphql gave an answer without the repository name"
    return None


def login_lines(problem: str) -> list[str]:
    """Return the Login: line when a GitHub read failed for a missing or expired gh login, or no line."""
    if not LOGIN_FAILURE.search(problem):
        return []
    return [f"Login: gh has no working login, so this session cannot read GitHub ({problem}). A run outside the "
            "sandbox does not help: ask the user to sign in with gh auth login, then run status again."]
