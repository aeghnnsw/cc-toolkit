#!/usr/bin/env python3
"""Keep the run state of a matt-automode run, show its next step, and gate phases 4 and 6.

Usage, from the checkout where the session started:

    python3 "<plugin-root>/scripts/matt_automode.py" init SLUG [--issue N]
    python3 "<plugin-root>/scripts/matt_automode.py" status
    python3 "<plugin-root>/scripts/matt_automode.py" pass grilling --evidence FILE
    python3 "<plugin-root>/scripts/matt_automode.py" pass spec --issue N
    python3 "<plugin-root>/scripts/matt_automode.py" pass tickets
    python3 "<plugin-root>/scripts/matt_automode.py" ticket start N [--worktree PATH]
    python3 "<plugin-root>/scripts/matt_automode.py" pass review N --head SHA --record FILE
    python3 "<plugin-root>/scripts/matt_automode.py" ticket permit N --pr PR
    python3 "<plugin-root>/scripts/matt_automode.py" ticket stop N --reason TEXT
    python3 "<plugin-root>/scripts/matt_automode.py" finish
    python3 "<plugin-root>/scripts/matt_automode.py" rules [PART ...]

Use the installed Dev Skills plugin directory for <plugin-root>. The Claude Code
automode hook writes a session record only for the step script installed beside it.

The run state is automode.json, with the event history automode-events.jsonl
and the lock .automode.lock, in the planning folder that planning_folder.py
makes in the Git working tree of the current folder. The script finds the
state by a search of .scratch/*/automode.json, so a rename of the folder at
--issue does not lose it. A working tree has at most one open run: init holds
a lock on .scratch while it looks for one. The state changes only through
these commands, one UTC-stamped event for each change. It records
T3CODE_THREAD_ID as the owner when the variable is set.

- init makes or reuses the planning folder and starts a run. It refuses
  while the working tree has an open run.
- status changes no run state. It prints each phase record with its
  evidence, the spec and each ticket with their state, label, and merged PRs
  as GitHub reports them at this call, the gates part, one Current: line,
  the steps of the current position, and one Next: line with the command to
  run, which is the last line. The value that GitHub reports wins over a
  stored value. When gh fails, the Next: line says that the script cannot
  decide. The gates part (#754) gives the mode of each gate, the session
  records of the Claude Code hook, a Verify: line for HEAD, the verify runs,
  and each merge check of matt_automode_hook.py.
- The sandbox probes (#874) run at init and status: one write of a file in
  the Git common folder, which the probe then removes, and one GitHub read
  that times out after 10 s. A failure or a timeout counts as "cannot".
  When a probe fails, the view prints one Sandbox: block before the rules.
  It names each command of the current and later phases that writes Git or
  uses the network, as the probe blocks it, with its phase and "each" for a
  repeated command, from the table SANDBOX_COMMANDS beside the steps. When
  the GitHub probe fails, status reads no other GitHub fact.
- The steps (#766) are the fixed steps of the current position: phase 1, 2,
  or 3, phase 4 of a planned ticket, phases 4 to 6 of a ticket in
  implementation, or phases 7 and 8. Each says what to do, the skill to load,
  the file to write with its form, and the condition to leave the position,
  with the facts of the run filled in. Each command that prints the view
  prints them, so that an agent can do the current phase without the text of
  the skill, also after a context summary. A finished run has no steps.
- The phase rules (#773) are the text of each phase, word for word as the
  skill held it, in the one file references/matt-automode-rules.md of the
  plugin for the three hosts. Each level 2 heading starts a part. Each view
  prints the parts of the current position before the Current: line, with
  each <plugin-root> replaced by the root of this plugin. A finished run has
  no rules.
- rules prints the parts that it names, by key or by phase number, without
  a run and outside a Git working tree, so that a leader can run only the
  retrospective. Without a part, it lists the parts.
- pass records an attested fact: the agent states that a judgment phase is
  complete and names its evidence. The script checks only the structure of
  the evidence, and needs the record of the earlier phase:
  - grilling: the evidence is a research file, as grill-with-research writes
    it. Each section under a heading of level 2 or more that has text has a
    status line, and each status line has the form "Status: <word>", with an
    optional list marker and bold label. The word is verified or assumed, and
    the rest of the line does not name pending or unresolved. A line that
    holds the word status with no word before it is a status line (#779):
    in another form, in a heading, or inside a code block, the script cannot
    read it, so it refuses. A line with a word before the word status is
    prose.
  - spec: issue N exists in the current repository, is open, and has the
    ready-for-agent label.
  - tickets: each sub-issue of the spec has the ## Parent, ## What to build,
    ## Acceptance criteria, and ## Blocked by sections, a ## Parent section
    that references the spec, and the ready-for-agent label. A spec without
    sub-issues is its own ticket. pass tickets can run again to add a new
    sub-issue.
- ticket start needs the records of phases 1 to 3 and a planned ticket N of
  the run. It runs the checks of phase_gate.py in the work tree (the working
  tree of --worktree, by default of the current folder) and prints their
  lines. When all pass, it records the full SHA of HEAD as the comparison
  commit, and the ticket becomes implementing. A stopped ticket can start
  again: the start removes its stop and its phase 5 record (#851).
- pass review records phase 5 of an implementing ticket (#851): the full SHA
  of the reviewed head, and a review record file that names the comparison
  commit and that head by full SHA. The head is a commit of the work tree
  with the comparison commit as an ancestor, and is not the comparison
  commit.
- ticket permit stores the merge permit of ticket N (#851). It needs an
  implementing ticket with a phase 5 record, and reads the PR of --pr on
  GitHub: the PR is open and its body names #N, the last commit is its head,
  the check rollup of the head passed or the head has no check, and a review
  at the head names the comparison commit and the reviewed head by full SHA.
  In the work tree of the ticket, the head does not change the gate settings
  file since its merge base with the default branch, as Git compares the
  files without renames. It stores the permit with the merge command, and
  prints the command. It merges nothing; the agent merges in a call of its
  own.
- ticket stop records the reason that a ticket of the run stops before its
  merge, such as a blocking problem of phase 5 (#851).
- finish needs the records of phases 1 to 3, and each ticket done or
  stopped, as GitHub reports it, and closes the run (#851).

The first output line names this script, so that an agent can run it again.
A refusal prints the reason and a Next: line with the command to run.

Exit status: 0 on success; 1 when the script refuses a command or a check
fails or cannot be decided, with the reason on stderr; 2 for a usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata

# Python puts the folder of this script on sys.path, so the sibling modules load.
import phase_gate
import planning_folder

SCRIPT = os.path.abspath(__file__)
COMMAND = f'python3 "{SCRIPT}"'
HERE = os.path.dirname(SCRIPT)
STATE_FILE = "automode.json"
EVENTS_FILE = "automode-events.jsonl"
LOCK_FILE = ".automode.lock"
SCHEMA = 1
THREAD_VARIABLE = "T3CODE_THREAD_ID"
LABEL = "ready-for-agent"
SETTINGS_FILE = ".dev-skills/automode-gates.json"
GATES = ("verify", "permit")
MODES = ("off", "observe", "enforce")
DEFAULT_MODE = "observe"
VERIFY_SKILL = ".claude/skills/verify/SKILL.md"
# The lists of the run state that the automode hook adds (#754). A state without one reads as empty.
RECORD_LISTS = ("sessions", "verify_runs", "merge_checks", "permits")
DOC_SUFFIXES = (".md", ".markdown", ".rst", ".adoc", ".txt")
DOC_FOLDERS = frozenset({"docs", "doc"})
TEST_FOLDERS = frozenset({"tests", "test", "__tests__", "spec", "specs"})
SHA = re.compile(r"[0-9a-f]{40}")
# The PR of a merge, by number, as N or #N, which the merge-permit gate accepts (#851).
PR_NUMBER = re.compile(r"#?([1-9][0-9]*)")
DELETED = "deleted"
PHASES = ("grilling", "spec", "tickets")
PHASE_NUMBER = {phase: number for number, phase in enumerate(PHASES, 1)}
TICKET_SECTIONS = ("Parent", "What to build", "Acceptance criteria", "Blocked by")
PLANNED, IMPLEMENTING, STOPPED = "planned", "implementing", "stopped"
# The research file of grill-with-research: one section for each question, each with a status line.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING = re.compile(r"^ {0,3}(#{1,6})\s")
# Prose names the word status after another word (#779). A line that holds the word with no word before it is a
# status line, whatever marks come first, and the script reads it only in the form of STATUS_FORM: it fails closed.
# A word has two or more letters or digits, at least one a letter. HTML tags and invisible format characters do not
# count, and NFKC folds compatible forms, such as full-width letters, into plain ones.
STATUS_WORD = re.compile(r"(?<![a-z0-9])status(?![a-z0-9])", re.IGNORECASE)
PROSE_WORD = re.compile(r"(?=[^\W_]*[^\W\d_])[^\W_]{2,}")
HTML_TAG = re.compile(r"</?[a-z][^<>]*>", re.IGNORECASE)
# The one form of a status line that the script reads (an accept rule): a list marker, the label Status, plain
# or bold, a colon, a space, and one word. A status line in any other form cannot be read.
STATUS_FORM = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)?(?:Status:|\*\*Status:\*\*|\*\*Status\*\*:|__Status:__|"
                         r"__Status__:)[ \t]+([A-Za-z]+)(.*)$", re.IGNORECASE)
DONE_WORDS = ("verified", "assumed")
OPEN_WORDS = re.compile(r"\b(pending|unresolved)\b", re.IGNORECASE)
RESEARCH_NAME = re.compile(r"\d+_research\.md")
RESEARCH_FORM = ("one section, a heading of level 2 or more, for each question, with the finding, the source, and "
                 "one line in the form \"- Status: verified\" or \"- Status: assumed\"")

# The phase rules (#773): one shipped file for the three hosts, one part for each level 2 heading. Each key names
# the heading of its part; the phase number of a phase part is a second name of it. The view prints the parts of
# the current position, and rules prints any part.
RULES_FILE = os.path.join(os.path.dirname(HERE), "references", "matt-automode-rules.md")
PLUGIN_ROOT_MARK = "<plugin-root>"
PARTS = {
    "plan": "Plan and decide",
    "checks": "Phases and completion checks",
    "hook": "The automode hook",
    "grilling": "Phase 1: Grilling",
    "spec": "Phase 2: Spec",
    "tickets": "Phase 3: Tickets",
    "implement": "Phase 4: Implement",
    "review": "Phase 5: Review",
    "pr": "Phase 6: PR",
    "cleanup": "Phase 7: Cleanup",
    "retro": "Phase 8: Retro",
    "changes": "When work changes or waits",
    "briefs": "Sub-agent briefs",
    "finish": "Finish",
}
PHASE_PARTS = ("grilling", "spec", "tickets", "implement", "review", "pr", "cleanup", "retro")
# The parts that each position prints, in this order. Each position prints the phases and completion checks, which
# hold the rules for each phase of a run.
POSITION_PARTS = {
    "grilling": ("plan", "checks", "grilling"),
    "spec": ("plan", "checks", "spec"),
    "tickets": ("plan", "checks", "tickets"),
    "start": ("checks", "implement", "briefs"),
    "work": ("checks", "implement", "review", "pr", "hook", "changes", "briefs"),
    "close": ("checks", "cleanup", "retro", "finish"),
}

# The fixed steps of each position of a run (#766). The view prints the steps of the current position, so that an
# agent can do it without the text of the skill, also after a context summary. The text is the same for each host:
# it names a skill as <plugin>:<skill> and no host tool. A rule that needs judgment is in the phase rules, which the
# view prints before the steps, and the step names its phase. The values in braces are facts of the run.
GATE_PATCH = ("When the worktree or commits line fails, run git fetch origin and git merge-base HEAD <ref>, where "
              "<ref> is the ref that the commits line names. Save git diff --binary <merge-base> as a patch in "
              "{folder}. Then run git reset --hard <ref>, run the gate again, and after it passes, run git apply "
              "--3way <patch>. Name the ordering failure in the report, unless the patch adds only the glossary and "
              "ADR records of phases 1 and 2, or changes that <ref> already holds.")
STEPS = {
    "grilling": (
        "Load the skill dev-skills:grill-with-research. Answer its questions and confirmations yourself; do not "
        "ask the user. A decision that the task or the user already gave needs no new question: record it with "
        "its source.",
        "Write the research file {research}: " + RESEARCH_FORM + ".",
        "Record the agreed domain terms in the glossary and each hard-to-reverse decision in an ADR, as the skill "
        "says.",
        "Leave the phase when no meaningful unresolved decision remains and no pending research could change one.",
    ),
    "spec": (
        "Check each item of the problem statement of the source issue against the decisions of phase 1. Settle "
        "each conflict that no decision names with a reason in {research}, as phase 1 does, before you write the "
        "spec.",
        "Write the spec in the glossary terms, within the ADRs of the area, with these sections: the problem "
        "statement, the solution, a numbered list of user stories, the implementation decisions, the testing "
        "decisions with the test seams, and what is out of scope. Prefer existing test seams, the highest seam, "
        "and the fewest seams. Put no file paths and no code in it, except a prototype snippet that states a "
        "decision.",
        "For a change to a safety check, such as a command hook, the spec states what the check must block. "
        "Where the check cannot decide, it blocks: it fails closed.",
        "Publish the spec as one open issue with the " + LABEL + " label, and read it back. Align each glossary "
        "entry that this task adds with the spec.",
        "Leave the phase when the spec issue is open and has the label.",
    ),
    "tickets": (
        "Break the spec #{spec} into tracer-bullet tickets: each one a narrow vertical slice through every layer "
        "that can be verified alone and fits in one fresh context window. Put prefactoring, a change that makes "
        "the later change easy, first. Sequence a wide refactor, one mechanical change across the codebase, as "
        "expand (add the new form beside the old), migrate in batches, then contract (remove the old form). When "
        "the spec is one slice, it is its own ticket: publish no sub-issue.",
        "Publish each ticket as an issue with the " + LABEL + " label and four sections with these headings: "
        "## Parent, which references #{spec}; ## What to build; ## Acceptance criteria; and ## Blocked by, which "
        "lists each blocking ticket as #N, or None (can start immediately). Publish blocking tickets first, and "
        "order tickets that edit the same shared file, such as a manifest, a registry, or a changelog. Reuse an "
        "existing issue that covers a ticket. Do not close or edit #{spec}.",
        "Make each ticket a sub-issue of #{spec}: gh api -X POST repos/{{owner}}/{{repo}}/issues/{spec}/sub_issues "
        "-F sub_issue_id=<id>, where gh api repos/{{owner}}/{{repo}}/issues/<N> --jq .id prints <id>.",
        "In a pytest repository, pin the original request, the spec, and the tickets with lean_tests.py pin "
        "--record of the skill dev-skills:lean-tests, and record the path of the pin record and the SHA-256 value "
        "of each source.",
        "Leave the phase when the tickets cover the spec.",
    ),
    "start": (
        "Start coding #{ticket} only after the PR of each blocking ticket merges.",
        "When this work tree made the PR of an earlier ticket of this run, start only after that PR merges, and "
        "keep its branch: run git fetch origin and git reset --keep <default>, where <default> is the default "
        "branch of origin, such as origin/master.",
        "Run the gate: {command} ticket start {ticket}, with --worktree <path> when the code is in another "
        "worktree. On exit status 1, do not start.",
        GATE_PATCH,
        "For each other FAIL line, settle its cause, then run the gate again.",
    ),
    "work": (
        "Implement (phase 4). Load the skill mattpocock-skills:tdd, and test at the test seams of the spec. Run a "
        "typecheck often when the repository has one, and single test files often. Run the full test suite once at "
        "the end through {run_suite} -- <suite command>.",
        "Before each commit, run {avoid_terms} --base {comparison}, and use the glossary term in each listed line "
        "that names its concept. Commit the changes.",
        "Review (phase 5). Load the skill mattpocock-skills:code-review, and run one full review of the changes "
        "since the comparison commit {comparison} against #{ticket} and the spec. The rules of phase 5 above say "
        "which findings block, the added rules for a change to a safety check, and when a ticket stops without a "
        "merge; record such a stop with {command} ticket stop {ticket} --reason <text>.",
        "Close all blocking findings in one fix, commit, and pass the affected checks. Run no second review. Record "
        "the head that the review covers: {command} pass review {ticket} --head <reviewed head SHA> --record "
        "<review record file>, where the file names the comparison commit and that head by full SHA.",
        "PR (phase 6). Push the branch. When the branch on origin still holds the head of the merged PR of an "
        "earlier ticket of this run, push with git push --force-with-lease=<branch>:<merged head SHA> origin "
        "HEAD:<branch>, so that the push replaces only that head.",
        "Load the skill mattpocock-skills:pr, and open the PR with Closes #{ticket}. After each check of the PR "
        "head passes, get the full head SHA: gh pr view <PR> --json headRefOid --jq .headRefOid. When your host "
        "gives you no PR monitoring mechanism, or your instructions forbid you to watch or poll a PR, report the "
        "PR URL and the full head SHA, and end your turn; merge when the agent that delegated you resumes you.",
        "Post the review record for that head: gh pr review <PR> --comment --body-file <file>. Name the comparison "
        "commit and the reviewed head by full SHA, the head SHA, the Standards and Spec results, the fixes, and the "
        "test results. With the PR head checked out, run {command} status again, and copy the Verify: line of that "
        "view into the record.",
        "Get the merge permit: {command} ticket permit {ticket} --pr <PR>. On exit status 1, do not merge: do what "
        "its Next: line says. Then merge in a call of its own with the command that it prints: gh pr merge <PR> "
        "--match-head-commit <head SHA>, with the merge method that the repository requires, such as --squash. "
        "Write the 40-character head SHA as a literal, not a variable "
        "or a command substitution; give each option as a word of its own; use no --auto, no cd before the "
        "command, and no repository other than origin. When the head changes, wait for the checks on the new "
        "head, and post a new record that states what changed. When the automode hook blocks a merge, do not try "
        "it in another form: do what its Next: line says.",
    ),
    "close": (
        "Cleanup (phase 7). Load the skill dev-skills:repo-cleanup, and give it the tickets ({tickets}), the spec "
        "#{spec}, and the merged PRs ({prs}). When the task says \"Do not run repo-cleanup\", skip only its Git "
        "cleanup, and do its issue steps yourself.",
        "Close a ticket by hand only after its merge, when the tracker did not close it. Close #{spec} only when "
        "the tickets fully satisfy it. Then run {open_closing} {pr_numbers}, and report each OPEN issue with the "
        "reason that it stays open.",
        "Retro (phase 8). Run the navigation retrospective of the phase 8 rules above once for the run, and post "
        "its record on the last merged PR. When the task says that a leader runs the retrospective, skip it and "
        "report the merged PR links.",
    ),
}
# The commands of each position that write Git or use the network (#874): the phase, what each needs, and the
# command, with the values of STEPS in braces. A sandbox can block both, so each such command then needs a run
# outside the sandbox. A test checks that each Git write and each network use of STEPS has an entry here.
WRITES_GIT, USES_NETWORK = "writes Git", "uses the network"
NEEDS_GIT, NEEDS_NETWORK, NEEDS_BOTH = (WRITES_GIT,), (USES_NETWORK,), (WRITES_GIT, USES_NETWORK)
SANDBOX_COMMANDS = {
    "grilling": (),
    "spec": (
        ("Phase 2", NEEDS_NETWORK, "gh issue create for the spec, and gh issue view to read it back"),
        ("Phase 2", NEEDS_NETWORK, "{command} pass spec --issue <N>"),
    ),
    "tickets": (
        ("Phase 3", NEEDS_NETWORK, "gh issue create for each ticket"),
        ("Phase 3", NEEDS_NETWORK, "gh api for each ticket: its issue id, and its sub-issue link to the spec"),
        ("Phase 3", NEEDS_GIT, "lean_tests.py pin --record, which writes its record in the Git common folder"),
        ("Phase 3", NEEDS_NETWORK, "{command} pass tickets"),
    ),
    "start": (
        ("Phase 4", NEEDS_BOTH, "each git fetch origin"),
        ("Phase 4", NEEDS_GIT, "each git reset --keep <default>, after the merged PR of an earlier ticket of this work "
                               "tree"),
        ("Phase 4", NEEDS_NETWORK, "each {command} ticket start <N>"),
        ("Phase 4", NEEDS_GIT, "each git reset --hard <ref> and git apply --3way <patch>, when the worktree or commits "
                               "line of the gate fails"),
        ("Phase 4", NEEDS_NETWORK, "each {command} status"),
    ),
    "work": (
        ("Phase 4", NEEDS_GIT, "each run of {run_suite} -- <suite command>, whose suite lock is in the Git common "
                               "folder"),
        ("Phase 4", NEEDS_GIT, "each git commit, also git commit --amend"),
        ("Phase 6", NEEDS_BOTH, "each git push of the branch, or git push --force-with-lease=<branch>:<head SHA on "
                                "origin> origin HEAD:<branch>"),
        ("Phase 6", NEEDS_GIT, "each git rebase <default>, when the PR must take a newer default branch before its "
                               "merge"),
        ("Phase 6", NEEDS_NETWORK, "each gh pr create"),
        ("Phase 6", NEEDS_NETWORK, "each gh pr view <PR> --json headRefOid --jq .headRefOid"),
        ("Phase 6", NEEDS_NETWORK, "each gh pr review <PR> --comment --body-file <file>"),
        ("Phase 6", NEEDS_NETWORK, "each {command} status"),
        ("Phase 6", NEEDS_NETWORK, "each {command} ticket permit <N> --pr <PR>"),
        ("Phase 6", NEEDS_NETWORK, "each gh pr merge <PR> --match-head-commit <head SHA>"),
    ),
    "close": (
        ("Phase 7", NEEDS_BOTH, "the skill dev-skills:repo-cleanup: its Git cleanup writes Git, and its issue steps "
                                "use gh"),
        ("Phase 7", NEEDS_NETWORK, "each gh issue close, for a ticket or the spec that the tracker did not close"),
        ("Phase 7", NEEDS_NETWORK, "{open_closing} <PR>..."),
        ("Phase 8", NEEDS_NETWORK, "gh pr comment with the retrospective record"),
        ("Finish", NEEDS_NETWORK, "{command} finish"),
    ),
}
POSITIONS = tuple(SANDBOX_COMMANDS)
PROBE_SECONDS = 10
PROBE = "query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { nameWithOwner } }"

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
# The PR of a merge permit (#851): its state, body, head, changed files, reviews, and the checks of its last commit.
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
MERGE_METHODS = (("squashMergeAllowed", "--squash"), ("mergeCommitAllowed", "--merge"),
                 ("rebaseMergeAllowed", "--rebase"))
WAIT_TEXT = ("wait until each check of the head finishes. When your host gives you no PR monitoring mechanism, or "
             "your instructions forbid you to watch or poll a PR, report the PR URL and the full head SHA as waiting "
             "on checks, and end your turn")
FIX_TEXT = ("fix the failure on the PR branch, or run a check again when it failed for a cause outside the PR. When "
            "the failure stays, stop the ticket and report it")
USER_MERGE = f"leave this merge to the user, report the PR as waiting for the user's merge, and run: {COMMAND} status"
FACT = """
fragment Fact on Issue {
  number
  state
  %s
  closedByPullRequestsReferences(first: 100) { totalCount nodes { number merged } }
}""" % LABELS


class Refused(Exception):
    """The command is not allowed in the current run state, or a check cannot pass.

    next_step is the command to run next; without one, main prints the refused command.
    """

    def __init__(self, reason: str, next_step: str = "") -> None:
        super().__init__(reason)
        self.next_step = next_step


# Time, Git, GitHub, and files.

def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_output(cwd: str, *args: str) -> str:
    """Return the output of a read-only git command in cwd as Git prints it; refuse when git fails."""
    if not os.path.isdir(cwd):
        raise Refused(f"{cwd} is not a folder")
    try:
        return phase_gate.git(*args, cwd=cwd)
    except phase_gate.CannotDecide as error:
        raise Refused(str(error)) from None


def git(cwd: str, *args: str) -> str:
    """Return the stripped output of a read-only git command in cwd; refuse when git fails."""
    return git_output(cwd, *args).strip()


def working_tree(folder: str) -> str:
    # git ends the path with a line break; the path itself can end in a space (#838).
    return git_output(folder, "rev-parse", "--show-toplevel").rstrip("\n")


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


def load(folder: str) -> dict:
    path = os.path.join(folder, STATE_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read the run state {path}: {error}") from None
    valid = (isinstance(state, dict) and type(state.get("schema")) is int and state["schema"] == SCHEMA
             and isinstance(state.get("phases"), dict) and isinstance(state.get("tickets"), list)
             and all(isinstance(state.get(name, []), list) for name in RECORD_LISTS))
    if not valid:
        raise Refused(f"unknown run state schema in {path}")
    return state


def save(folder: str, state: dict) -> None:
    """Replace the state file in one step."""
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=".automode.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=1)
            handle.write("\n")
        os.replace(temporary, os.path.join(folder, STATE_FILE))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def append_event(folder: str, event: dict) -> None:
    with open(os.path.join(folder, EVENTS_FILE), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


@contextlib.contextmanager
def locked(folder: str):
    import fcntl

    with open(os.path.join(folder, LOCK_FILE), "a", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextlib.contextmanager
def folder_locked(folder: str):
    """Hold a lock on the folder itself, so that no lock file in .scratch keeps a worktree from cleanup."""
    import fcntl

    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def open_runs(top: str) -> list[str]:
    """Return the planning folders in top that hold a run state without a finish time."""
    try:
        folders = planning_folder.list_folders(top)
    except planning_folder.Failed as error:
        raise Refused(f"cannot look for a run state: {error}") from None
    return [folder for folder in folders if os.path.isfile(os.path.join(folder, STATE_FILE))
            and not load(folder).get("finished")]


def find_run(top: str) -> str | None:
    folders = open_runs(top)
    if len(folders) > 1:
        raise Refused(f"more than one open run in {os.path.join(top, planning_folder.SCRATCH)}: "
                      f"{', '.join(folders)}. init makes one open run in each working tree, so a copy or a "
                      "hand edit made the others",
                      f"move the {STATE_FILE} file of each run that this task did not start out of its folder, "
                      f"then run: {COMMAND} status")
    return folders[0] if folders else None


def require_run(top: str) -> str:
    folder = find_run(top)
    if folder is None:
        raise Refused(f"no open automode run in {os.path.join(top, planning_folder.SCRATCH)}",
                      f"run: {COMMAND} init <slug>")
    return folder


# The view.

def evidence_path(folder: str, value: str) -> str:
    path = os.path.join(folder, value)
    return path if os.path.exists(path) else f"{path} (missing)"


def phase_line(folder: str, state: dict, phase: str, facts: dict[int, dict] | None, error: str) -> str:
    record = state["phases"].get(phase)
    head = f"Phase {PHASE_NUMBER[phase]} {phase}: "
    if not record:
        return head + "not passed"
    if phase == "grilling":
        detail = f"evidence {evidence_path(folder, record['evidence'])}"
    elif phase == "spec":
        spec = record["issue"]
        detail = f"#{spec}; GitHub: " + (spec_text(facts[spec]) if facts else f"cannot read ({error})")
    else:
        detail = ", ".join(f"#{number}" for number in record["tickets"])
    return head + f"passed at {record['time']} ({record['kind']}; {detail})"


def first_missing(state: dict) -> str | None:
    return next((phase for phase in PHASES if phase not in state["phases"]), None)


def missing_next(state: dict, phase: str) -> str:
    if phase == "grilling":
        return (f"When no meaningful unresolved decision remains, run: {COMMAND} pass grilling "
                "--evidence <research file>")
    if phase == "spec":
        return f"Publish the spec with the {LABEL} label, then run: {COMMAND} pass spec --issue <N>"
    spec = state["phases"]["spec"]["issue"]
    return (f"Publish the tickets as sub-issues of #{spec} with the {LABEL} label, or none when "
            f"#{spec} is its own ticket, then run: {COMMAND} pass tickets")


def script_command(name: str) -> str:
    """Return the command that runs a sibling script of this plugin."""
    return f'python3 "{os.path.join(HERE, name)}"'


def research_file(folder: str, state: dict) -> str:
    """Return the research file of phase 1: its evidence, the last research file of the folder, or a new name."""
    record = state["phases"].get("grilling")
    if record:
        return os.path.join(folder, record["evidence"])
    try:
        names = sorted(name for name in os.listdir(folder) if RESEARCH_NAME.fullmatch(name))
        return os.path.join(folder, names[-1] if names else planning_folder.next_step(folder) + "research.md")
    except OSError:
        return os.path.join(folder, "<step>_research.md")


def step_block(title: str, key: str, **values: str) -> list[str]:
    """Return the step lines of one position: a title line, then one numbered line for each step."""
    return [f"Steps of {title}:"] + [f"{number}. {step.format(**values)}"
                                     for number, step in enumerate(STEPS[key], 1)]


def read_rules() -> dict[str, str]:
    """Return the text of each part of the phase rules by its key, with the plugin root filled in.

    Refuse when the file cannot be read, or when its level 2 headings are not each known part once.
    """
    try:
        with open(RULES_FILE, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"cannot read the phase rules {RULES_FILE}: {error}") from None
    keys = {title: key for key, title in PARTS.items()}
    parts: dict[str, list[str]] = {}
    current, fence = None, ""
    for line in text.replace(PLUGIN_ROOT_MARK, os.path.dirname(HERE)).splitlines():
        mark = FENCE.match(line)
        if mark:
            if not fence:
                fence = mark.group(1)
            elif mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = ""
        elif not fence and line.startswith("## "):
            title = line[3:].strip()
            if title not in keys or keys[title] in parts:
                raise Refused(f"the phase rules {RULES_FILE} have an unknown or repeated part: {title}")
            current = keys[title]
            parts[current] = []
            continue
        if current:
            parts[current].append(line)
    missing = [title for key, title in PARTS.items() if key not in parts]
    if missing:
        raise Refused(f"the phase rules {RULES_FILE} lack the part " + ", ".join(missing))
    return {key: "\n".join(lines).strip("\n") for key, lines in parts.items()}


def part_lines(rules: dict[str, str], keys: tuple[str, ...] | list[str]) -> list[str]:
    """Return the lines of the parts with these keys: the heading of each part, then its text as the file has it."""
    lines: list[str] = []
    for key in keys:
        lines += ([""] if lines else []) + [f"## {PARTS[key]}", ""] + rules[key].splitlines()
    return lines


def rule_block(keys: tuple[str, ...]) -> list[str]:
    """Return the rule lines of one position: a title line, then the parts. A file that cannot be read gives one line."""
    if not keys:
        return []
    try:
        rules = read_rules()
    except Refused as error:
        return [f"Rules: cannot print them: {error}"]
    return [f"Rules of this position, from {RULES_FILE} ({COMMAND} rules <part> prints any part):"] + part_lines(
        rules, keys)


def position(folder: str, state: dict, facts: dict[int, dict] | None,
             error: str) -> tuple[str, list[str], str, tuple[str, ...]]:
    """Return the Current: text, the step lines, the Next: text, and the keys of the rule parts of a run."""
    if state.get("finished"):
        return (f"the run finished at {state['finished']}", [],
                f"none. To start another run in this working tree, run: {COMMAND} init <slug>", ())
    research = research_file(folder, state)
    missing = first_missing(state)
    if missing:
        title = f"phase {PHASE_NUMBER[missing]} {missing}"
        spec = (state["phases"].get("spec") or {}).get("issue")
        return (title, step_block(title, missing, research=research, spec=str(spec)), missing_next(state, missing),
                POSITION_PARTS[missing])
    if facts is None:
        return ("phases 4 to 6", [], f"cannot decide, because GitHub cannot be read: {error}. Fix gh, "
                f"then run: {COMMAND} status", ())
    for ticket in state["tickets"]:
        number = ticket["number"]
        if done(facts[number]) or ticket["state"] == STOPPED:
            continue
        if ticket["state"] == IMPLEMENTING:
            steps = step_block(f"phases 4 to 6 for ticket #{number}", "work", ticket=str(number), command=COMMAND,
                               comparison=ticket["comparison"], run_suite=script_command("run_suite.py"),
                               avoid_terms=script_command("avoid_terms.py"))
            return (f"phases 4 to 6 for ticket #{number}, started at {ticket['started']}, comparison "
                    f"commit {ticket['comparison']}", steps, work_next(state, ticket), POSITION_PARTS["work"])
        steps = step_block(f"phase 4 for ticket #{number}", "start", ticket=str(number), command=COMMAND,
                           folder=folder)
        return (f"phase 4 for ticket #{number}", steps, f"run: {COMMAND} ticket start {number}",
                POSITION_PARTS["start"])
    prs = sorted({pr for ticket in state["tickets"] for pr in facts[ticket["number"]]["merged"]})
    steps = step_block("phases 7 and 8", "close", spec=str(state["phases"]["spec"]["issue"]),
                       tickets=", ".join(f"#{ticket['number']}" for ticket in state["tickets"]),
                       prs=", ".join(f"#{pr}" for pr in prs) or "none",
                       open_closing=script_command("open_closing_issues.py"),
                       pr_numbers=" ".join(map(str, prs)) or "<PR>...")
    return "phases 7 and 8", steps, f"Do the steps above, then run: {COMMAND} finish", POSITION_PARTS["close"]


def work_next(state: dict, ticket: dict) -> str:
    """Return the Next: text of a ticket in progress: the phase 5 record, then the merge permit, then the merge."""
    number = ticket["number"]
    if not ticket.get("review"):
        return (f"Do the steps above for #{number}. After the full review and its fix, run: {COMMAND} pass review "
                f"{number} --head <reviewed head SHA> --record <review record file>")
    permits = ticket_permits(state, ticket)
    if not permits:
        return (f"Open the PR of #{number}, wait for each check of its head, and post the phase 5 review record for "
                f"that head; then run: {COMMAND} ticket permit {number} --pr <PR>")
    return f"Merge in a call of its own: {permits[-1]['command']}; then run: {COMMAND} status"


def ticket_permits(state: dict, ticket: dict) -> list[dict]:
    """Return the merge permits that count for a ticket: it is in progress, and each came after its phase 5 record.

    A ticket stop and a new ticket start remove the phase 5 record, so they end the permits before them (#851).
    """
    review = ticket.get("review")
    if ticket["state"] != IMPLEMENTING or not review:
        return []
    return [permit for permit in records(state, "permits") if permit.get("ticket") == ticket["number"]
            and permit.get("time", "") >= review["time"] and permit.get("command")]


def view_lines(folder: str, state: dict, probe: bool = False) -> list[str]:
    """Return the view of a run. With probe, as init and status call it, run the sandbox probes first."""
    owner = state.get("owner") or "none"
    lines = [f"Run: {state['slug']}   Folder: {folder}   Owner: {owner}   Now: {utc_now()}"]
    blocked = sandbox_probes(folder) if probe else {}
    numbers = [ticket["number"] for ticket in state["tickets"]]
    spec = (state["phases"].get("spec") or {}).get("issue")
    if spec and spec not in numbers:
        numbers.append(spec)
    # A read without a timeout can hang where the probe timed out.
    facts, error = None, blocked.get(USES_NETWORK, "")
    if numbers and not error:
        try:
            facts = github_facts(numbers)
        except phase_gate.CannotDecide as problem:
            error = str(problem)
    lines += [phase_line(folder, state, phase, facts, error) for phase in PHASES]
    for ticket in state["tickets"]:
        line = f"Ticket #{ticket['number']}: {ticket['state']}"
        if ticket["state"] == IMPLEMENTING:
            line += (f" since {ticket['started']} in {ticket['worktree']}, comparison commit "
                     f"{ticket['comparison']}")
        review, stop = ticket.get("review"), ticket.get("stop")
        if stop:
            line += f" at {stop['time']}: {stop['reason']}"
        if review:
            line += f"; phase 5 review of {review['head']} at {review['time']}"
        for permit in records(state, "permits"):
            if permit.get("ticket") == ticket["number"]:
                line += f"; merge permit for PR #{permit.get('pr')} at {permit.get('head')} at {permit.get('time')}"
        lines.append(line + "; GitHub: " + (ticket_text(facts[ticket["number"]]) if facts
                                            else f"cannot read ({error})"))
    current, steps, following, parts = position(folder, state, facts, error)
    return (lines + gate_lines(state, facts) + sandbox_block(state, facts, blocked) + rule_block(parts)
            + [f"Current: {current}"] + steps + [f"Next: {following}"])


def git_write_problem(folder: str) -> str | None:
    """Return why this session cannot write the Git common folder, or None when it can make a file there."""
    try:
        common = git_output(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip("\n")
    except Refused as error:
        return f"cannot find the Git common folder ({error})"
    # A sandbox can deny a write that the mode bits allow, so only a write shows it.
    try:
        descriptor, path = tempfile.mkstemp(dir=common, prefix=".matt-automode-probe.")
    except OSError as error:
        return f"cannot write the Git common folder {common} ({error.strerror or error})"
    os.close(descriptor)
    with contextlib.suppress(OSError):
        os.unlink(path)
    return None


def github_problem(seconds: float = PROBE_SECONDS) -> str | None:
    """Return why one GitHub read of the repository fails or takes longer than seconds, or None when it answers."""
    try:
        repository = phase_gate.graphql(PROBE, timeout=seconds)
    except phase_gate.CannotDecide as error:
        return str(error)
    if not isinstance(repository.get("nameWithOwner"), str):
        return "gh api graphql gave an answer without the repository name"
    return None


def sandbox_probes(folder: str) -> dict[str, str]:
    """Return the problem of each sandbox probe that fails, by what it checks: WRITES_GIT or USES_NETWORK."""
    problems = {WRITES_GIT: git_write_problem(folder), USES_NETWORK: github_problem()}
    return {need: problem for need, problem in problems.items() if problem}


def sandbox_positions(state: dict, facts: dict[int, dict] | None) -> tuple[str, ...]:
    """Return the current position of a run and each later one, in the order that the run reaches them.

    Without the facts of GitHub, the script does not know the position in phases 4 to 6, so it gives each of them.
    """
    if state.get("finished"):
        return ()
    missing = first_missing(state)
    if missing:
        return POSITIONS[POSITIONS.index(missing):]
    if facts is None:
        return ("start", "work", "close")
    left = [ticket for ticket in state["tickets"] if not done(facts[ticket["number"]]) and ticket["state"] != STOPPED]
    if not left:
        return ("close",)
    if left[0]["state"] != IMPLEMENTING:
        return ("start", "work", "close")
    return ("work",) + (("start",) if any(ticket["state"] == PLANNED for ticket in left[1:]) else ()) + ("close",)


def sandbox_block(state: dict, facts: dict[int, dict] | None, blocked: dict[str, str]) -> list[str]:
    """Return the sandbox block, or no line when no probe failed.

    The block gives what the failed probes found, then each command of the current and later positions that needs
    what they block, with its phase. A command of two positions shows once.
    """
    if not blocked:
        return []
    needs = [need for need in NEEDS_BOTH if need in blocked]
    reasons = {WRITES_GIT: "this session {}", USES_NETWORK: "this session cannot read GitHub ({})"}
    values = {"command": COMMAND, "run_suite": script_command("run_suite.py"),
              "open_closing": script_command("open_closing_issues.py")}
    commands: dict[str, str] = {}
    for key in sandbox_positions(state, facts):
        for phase, entry_needs, command in SANDBOX_COMMANDS[key]:
            text = command.format(**values)
            if text not in commands and set(entry_needs) & set(needs):
                commands[text] = f"- {phase}: {text} ({' and '.join(entry_needs)})"
    found = ", and ".join(reasons[need].format(blocked[need]) for need in needs)
    return [f"Sandbox: {found}. Each command below {' or '.join(needs)}, so it needs a run outside the sandbox. Ask "
            "for all of them now, in one numbered decision with the exact command of each. \"each\" marks a command "
            "that runs more than once:"] + (list(commands.values()) or ["- none"])


# Gates (#754). The automode hook, a Claude Code hook, records each session that runs
# this script, each start of the verify skill, and each merge check, through the
# functions below. status and the hook share the verify check.

def records(state: dict, name: str) -> list:
    return state.get(name) or []


def add_record(folder: str, name: str, record: dict) -> dict:
    """Append record to the list name of the run state, with one event; return the new state."""
    def update(state: dict) -> None:
        state.setdefault(name, []).append(record)

    return change(folder, f"hook {name}", {name: record}, update)


def short(paths: list[str], count: int = 5) -> str:
    text = ", ".join(paths[:count])
    return text + (f", and {len(paths) - count} more" if len(paths) > count else "")


def gate_git(top: str, *args: str, stdin: str | None = None) -> str:
    """Return the output of a git command in top, with literal paths; raise phase_gate.CannotDecide when git fails."""
    try:
        result = subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", *args], cwd=top,
                                input=stdin, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise phase_gate.CannotDecide(f"git {args[0]} failed: {error}") from None
    if result.returncode:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        raise phase_gate.CannotDecide(f"git {args[0]} failed: " + " ".join(detail.split()))
    return result.stdout


def gate_modes(top: str, default: str) -> tuple[dict[str, str], str]:
    """Return the mode of each gate, from the gate settings file at the default branch, and its source.

    A missing file or key means observe. Raise phase_gate.CannotDecide for a file that is not a JSON
    object, an unknown gate, or an unknown mode.
    """
    where = f"{SETTINGS_FILE} at {default}"
    if not gate_git(top, "ls-tree", "--name-only", default, "--", SETTINGS_FILE).strip():
        return {gate: DEFAULT_MODE for gate in GATES}, f"no {where}, so each gate is in {DEFAULT_MODE} mode"
    def unique(pairs: list) -> dict:
        names = [name for name, _ in pairs]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError("the key " + ", ".join(repeated) + " is repeated")
        return dict(pairs)

    try:
        data = json.loads(gate_git(top, "show", f"{default}:{SETTINGS_FILE}"), object_pairs_hook=unique)
    except ValueError as error:
        raise phase_gate.CannotDecide(f"{where} is not valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise phase_gate.CannotDecide(f"{where} is not a JSON object")
    unknown = sorted(set(data) - set(GATES))
    if unknown:
        raise phase_gate.CannotDecide(f"{where} names the unknown gate {', '.join(unknown)}; the gates are "
                                      + ", ".join(GATES))
    for gate, mode in data.items():
        if mode not in MODES:
            raise phase_gate.CannotDecide(f"{where} gives the gate {gate} the unknown mode {mode!r}; the modes "
                                          "are off, observe, and enforce")
    return {gate: data.get(gate, DEFAULT_MODE) for gate in GATES}, where


def docs_or_test(path: str) -> bool:
    """Return whether a changed file is docs or a test, so that it needs no verify run."""
    parts = path.split("/")
    name = parts[-1]
    if name.lower().endswith(DOC_SUFFIXES) or any(part in DOC_FOLDERS | TEST_FOLDERS for part in parts[:-1]):
        return True
    stem = name.split(".")[0]
    return (name.startswith("test_") or stem.endswith("_test") or ".test." in name or ".spec." in name
            or name == "conftest.py")


def verify_skill(top: str, default: str) -> str | None:
    """Return the path of a tracked project verify skill at the default branch, or None.

    A folder of the skill path can be a symbolic link to a folder of the same tree.
    """
    entries = {}
    for entry in gate_git(top, "ls-tree", "-r", "-z", default).split("\0"):
        fields, _, path = entry.partition("\t")
        if path:
            entries[path] = fields.split()
    for path in entries:
        if path == VERIFY_SKILL or path.endswith("/" + VERIFY_SKILL):
            return path
    parts = VERIFY_SKILL.split("/")
    for path, (mode, _, oid) in entries.items():
        name = path.rsplit("/", 1)[-1]
        if mode != "120000" or name not in parts[:-1]:
            continue
        prefix = "/".join(parts[:parts.index(name) + 1])
        if path != prefix and not path.endswith("/" + prefix):
            continue
        target = gate_git(top, "cat-file", "blob", oid)
        if os.path.isabs(target):
            continue
        folder = os.path.normpath(os.path.join(os.path.dirname(path), target))
        skill = "/".join([folder] + parts[parts.index(name) + 1:])
        if not folder.startswith("..") and entries.get(skill, [""])[0] in ("100644", "100755"):
            return f"{path} -> {skill}"
    return None


def changed_files(top: str, default: str, head: str) -> list[str]:
    """Return each file that head changes since its merge base with the default branch."""
    base = gate_git(top, "merge-base", default, head).strip()
    names = gate_git(top, "diff", "--name-only", "-z", "--no-renames", base, head, "--").split("\0")
    return sorted(name for name in names if name)


def object_ids(top: str, commit: str, paths: list[str]) -> dict[str, str]:
    """Return the Git object ID of each path in commit, or "deleted" for a path that commit does not have."""
    ids: dict[str, str] = {path: DELETED for path in paths}
    if paths:
        for entry in gate_git(top, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *paths).split("\0"):
            fields, _, path = entry.partition("\t")
            if path in ids:
                ids[path] = fields.split()[2]
    return ids


def worktree_changes(top: str) -> dict[str, str]:
    """Return each file of the work tree that differs from HEAD, with the object ID of its content.

    The value is "deleted" for a deleted file, the text of a symbolic link as Git stores it, the HEAD
    commit of a submodule with no change of its own, and "folder" for another folder.
    """
    entries = gate_git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
                       "--ignore-submodules=none").split("\0")
    changes: dict[str, str] = {}
    files = []
    for entry in entries:
        path = entry[3:]
        if not path:
            continue
        full = os.path.join(top, path)
        if os.path.islink(full):
            changes[path] = gate_git(top, "hash-object", "--stdin", stdin=os.readlink(full)).strip()
        elif os.path.isdir(full):
            changes[path] = submodule_head(full)
        elif os.path.lexists(full):
            files.append(path)
        else:
            changes[path] = DELETED
    if files:
        changes.update(zip(files, gate_git(top, "hash-object", "--", *files).split()))
    return changes


def submodule_head(folder: str) -> str:
    """Return the HEAD commit of a submodule with no change of its own, as its tree entry stores it, or "folder"."""
    try:
        if not os.path.exists(os.path.join(folder, ".git")) or gate_git(
                folder, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none").strip():
            return "folder"
        return gate_git(folder, "rev-parse", "HEAD").strip()
    except phase_gate.CannotDecide:
        return "folder"


def verify_run(top: str, session: str) -> dict:
    """Return the record of a start of the verify skill in the work tree top."""
    return {"time": utc_now(), "session": session, "head": gate_git(top, "rev-parse", "HEAD").strip(),
            "tree": top, "changes": worktree_changes(top)}


def run_ids(top: str, run: dict, paths: list[str]) -> dict[str, str]:
    """Return the object ID of each path at the time of a verify run."""
    try:
        changes, head = run["changes"], run["head"]
        if not isinstance(changes, dict) or not SHA.fullmatch(head):
            raise TypeError("a verify run")
    except (KeyError, TypeError) as error:
        raise phase_gate.CannotDecide(f"the run state has a verify run that cannot be read: {error}") from None
    rest = [path for path in paths if path not in changes]
    ids = object_ids(top, head, rest)
    return {path: changes[path] if path in changes else ids[path] for path in paths}


def verify_check(top: str, default: str, head: str, state: dict) -> tuple[bool, str]:
    """Return whether the verify gate passes for the commit head, and why.

    It passes when the default branch has no project verify skill, when head changes only docs and
    tests, or when each other changed file has the same content at head as in one verify run of the
    run state. Raise phase_gate.CannotDecide when Git cannot answer.
    """
    if verify_skill(top, default) is None:
        return True, "no verify skill"
    code = [path for path in changed_files(top, default, head) if not docs_or_test(path)]
    if not code:
        return True, "the changes are docs and tests only"
    want = object_ids(top, head, code)
    runs = records(state, "verify_runs")
    for run in reversed(runs):
        if run_ids(top, run, code) == want:
            return True, (f"the verify run of {run.get('time')} covers the {len(code)} changed files that "
                          "are not docs or tests")
    if not runs:
        return False, "no verify run in this automode run; changed files that are not docs or tests: " + short(code)
    last = run_ids(top, runs[-1], code)
    return False, (f"changed after the last verify run ({runs[-1].get('time')}): "
                   + short([path for path in code if last[path] != want[path]]))


def permit_for(state: dict, pr: str | None, head: str) -> tuple[bool, str]:
    """Return whether the run state has a merge permit for a merge of head, and why.

    The hook decides the merge-permit gate with it (#851). A permit counts only while its ticket is in progress
    and after its phase 5 record. The merge names its PR by number, as N or #N, or names no PR; for another form,
    such as a branch, no permit counts. When the merge names a PR number, the permit must name the same number.
    """
    permits = [permit for ticket in state["tickets"] for permit in ticket_permits(state, ticket)
               if permit.get("head") == head]
    if pr is not None:
        number = PR_NUMBER.fullmatch(str(pr))
        if number is None:
            return False, (f"the merge names the PR as {pr}; a merge permit counts only for a merge that names "
                           "the PR by its number, or names no PR")
        permits = [permit for permit in permits if str(permit.get("pr")) == number.group(1)]
        if not permits:
            return False, f"no merge permit for PR #{number.group(1)} at the head {head}"
    if not permits:
        return False, f"no merge permit for the head {head}"
    permit = permits[-1]
    return True, (f"the merge permit of {permit.get('time')} for ticket #{permit.get('ticket')}, "
                  f"PR #{permit.get('pr')}")


def gate_tree(state: dict, facts: dict[int, dict] | None) -> str:
    """Return the work tree that status checks: the work tree of the ticket in progress, or the current one.

    As in position, a ticket that GitHub reports as done is not in progress.
    """
    for ticket in state["tickets"]:
        if facts is not None and ticket["number"] in facts and done(facts[ticket["number"]]):
            continue
        if ticket.get("state") == IMPLEMENTING and os.path.isdir(ticket.get("worktree") or ""):
            return ticket["worktree"]
    return os.getcwd()


def merge_check_line(check: dict) -> str:
    if check.get("gate") == "read":
        return f"Blocked call at {check.get('time')}: {check.get('text')}"
    pr = check.get("pr")
    return (f"Merge check at {check.get('time')}: PR {('#' + str(pr)) if pr else '(of the branch)'} at "
            f"{check.get('head') or '(unknown head)'}: {check.get('decision')} ({check.get('gate')}): "
            f"{check.get('text')}")


def gate_lines(state: dict, facts: dict[int, dict] | None) -> list[str]:
    """Return the gates part of the view: the modes, the hook sessions, the Verify: line, and the checks."""
    sessions, runs = records(state, "sessions"), records(state, "verify_runs")
    checks = [merge_check_line(check) for check in records(state, "merge_checks")]
    hook = (f"Hook: {len(sessions)} session record(s) of the Claude Code hook, the last at "
            f"{sessions[-1].get('time')}" if sessions else "Hook: no session record of the Claude Code hook")
    not_checked = ("Verify: not checked (no session of this run has a session record of the Claude Code hook; "
                   "the gate runs only in Claude Code)")
    try:
        top = working_tree(gate_tree(state, facts))
        default = phase_gate.default_ref(top)
        modes, source = gate_modes(top, default)
    except (Refused, phase_gate.CannotDecide) as error:
        return [f"Gates: cannot decide: {error}", hook,
                not_checked if not sessions else f"Verify: cannot decide: {error}"] + checks
    lines = ["Gates: " + ", ".join(f"{gate} {modes[gate]}" for gate in GATES) + f" ({source})", hook]
    if not sessions:
        lines.append(not_checked)
    elif modes["verify"] == "off":
        lines.append("Verify: off")
    else:
        try:
            head = gate_git(top, "rev-parse", "HEAD").strip()
            passed, text = verify_check(top, default, head, state)
        except phase_gate.CannotDecide as error:
            lines.append(f"Verify: cannot decide: {error}")
        else:
            word = "passed for" if passed else (
                "would block the merge of" if modes["verify"] == "observe" else "blocks the merge of")
            lines.append(f"Verify: {word} HEAD {head}: {text}")
    if runs:
        lines.append(f"Verify runs: {len(runs)}, the last at {runs[-1].get('time')} on HEAD {runs[-1].get('head')}")
    return lines + checks


# Commands.

def change(folder: str, label: str, event: dict, update) -> dict:
    """Apply update to the state under the lock, save it, and add one event; return the new state."""
    with locked(folder):
        state = load(folder)
        update(state)
        save(folder, state)
        append_event(folder, {"time": utc_now(), "command": label, **event})
    return state


def require_records(state: dict, command: str, needed: tuple[str, ...]) -> None:
    """Refuse unless each needed phase has a record."""
    for phase in needed:
        if phase not in state["phases"]:
            raise Refused(f"{command} needs the record of phase {PHASE_NUMBER[phase]} {phase}",
                          missing_next(state, phase))


def earlier(phase: str) -> tuple[str, ...]:
    return PHASES[:PHASES.index(phase)]


def cmd_init(top: str, args) -> list[str]:
    try:
        ignore = planning_folder.ensure_ignored(top)
        scratch = os.path.join(top, planning_folder.SCRATCH)
        os.makedirs(scratch, exist_ok=True)
    except (planning_folder.Failed, OSError) as error:
        raise Refused(str(error)) from None
    with folder_locked(scratch):
        folder = find_run(top)
        if folder:
            raise Refused(f"the open run {load(folder)['slug']} in {folder} must finish first",
                          f"run: {COMMAND} status")
        try:
            folder, made = planning_folder.make_folder(top, args.slug, args.issue)
        except planning_folder.Failed as error:
            raise Refused(str(error)) from None
        if os.path.exists(os.path.join(folder, STATE_FILE)):
            raise Refused(f"{folder} already holds a finished run", f"run: {COMMAND} init <another slug>")
        time, owner = utc_now(), os.environ.get(THREAD_VARIABLE, "").strip() or None
        state = {"schema": SCHEMA, "slug": args.slug, "created": time, "owner": owner, "finished": None,
                 "phases": {}, "tickets": []}
        with locked(folder):
            save(folder, state)
            append_event(folder, {"time": time, "command": "init", "slug": args.slug, "owner": owner})
    return [ignore, f"Planning folder: {folder} ({made})", f"Started run {args.slug}."] + view_lines(
        folder, state, probe=True)


def is_status_line(text: str) -> bool:
    """Return whether a line holds the word status with no word before it, so that it is a status line (#779)."""
    text = "".join(char for char in unicodedata.normalize("NFKC", text) if unicodedata.category(char) != "Cf")
    text = HTML_TAG.sub(" ", text)
    found = STATUS_WORD.search(text)
    return bool(found) and not PROSE_WORD.search(text, 0, found.start())


def research_problems(lines: list[str]) -> tuple[int, int, list[str]]:
    """Return the count of sections and of status lines in a research file, and the problems."""
    problems: list[str] = []
    sections: list[list] = []  # [line, title, has text, statuses] of each heading of level 2 or more
    current, statuses, fence = None, 0, ""
    prose = "or, in prose, put a word before the word status"
    for number, line in enumerate(lines, 1):
        mark = FENCE.match(line)
        if fence:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = ""
            elif is_status_line(line):
                problems.append(f"line {number} is a status line inside a code block; write the status line "
                                f"outside the code block, {prose}")
            continue
        if mark:
            fence = mark.group(1)
            continue
        heading = HEADING.match(line)
        if heading:
            current = [number, line.strip(), False, 0] if len(heading.group(1)) > 1 else None
            if current:
                sections.append(current)
            if is_status_line(line[heading.end():]):
                problems.append(f"line {number} is a heading that reads as a status line; write the status line "
                                f"under the heading as '- Status: verified', {prose}")
            continue
        if line.strip() and current:
            current[2] = True
        if not is_status_line(line):
            continue
        form = STATUS_FORM.match(line)
        if not form:
            problems.append(f"line {number} is a status line in a form that the script cannot read; write it as "
                            f"'- Status: verified', {prose}")
            continue
        word, rest = form.group(1).lower(), form.group(2)
        statuses += 1
        if current:
            current[3] += 1
        if word not in DONE_WORDS:
            problems.append(f"line {number} has the status {word}" + (
                "" if OPEN_WORDS.fullmatch(word) else ", which is not verified, assumed, pending, or unresolved"))
        elif OPEN_WORDS.search(rest):
            problems.append(f"line {number} names {OPEN_WORDS.search(rest).group(1).lower()} after its status")
    if not sections:
        problems.append("it has no question section: no heading of level 2 or more")
    problems += [f"the section at line {line} ({title}) has no status line"
                 for line, title, text, count in sections if text and not count]
    return len(sections), statuses, problems


def research_check(path: str) -> str:
    """Return what the structure check of a research file found; refuse when it fails."""
    again = f"fix the file, then run: {COMMAND} pass grilling --evidence {shlex.quote(path)}"
    if not os.path.isfile(path):
        raise Refused(f"the evidence {path} is not a file. Write the research file of phase 1 with "
                      + RESEARCH_FORM.replace('"', "'"), again)
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"cannot read the evidence {path}: {error}", again) from None
    sections, statuses, problems = research_problems(lines)
    if problems:
        raise Refused(f"phase 1 grilling is not complete in {path}: {'; '.join(problems)}. Settle each open "
                      "question, or record it as a safe assumption", again)
    return f"{sections} sections and {statuses} statuses, each verified or assumed"


def stored_path(folder: str, path: str) -> str:
    """Return the path relative to the planning folder when it is inside it, else the absolute path."""
    real, base = os.path.realpath(path), os.path.realpath(folder)
    return os.path.relpath(real, base) if real.startswith(base + os.sep) else real


def already(state: dict, phase: str) -> None:
    """Refuse a second pass of a phase."""
    record = state["phases"].get(phase)
    if record:
        raise Refused(f"phase {PHASE_NUMBER[phase]} {phase} already passed at {record['time']}",
                      f"run: {COMMAND} status")


def cmd_pass_grilling(folder: str, args) -> list[str]:
    state = load(folder)
    already(state, "grilling")
    path = os.path.abspath(args.evidence)
    checked = research_check(path)
    record = {"kind": "attested", "evidence": stored_path(folder, path), "checked": checked}

    def update(state: dict) -> None:
        already(state, "grilling")
        state["phases"]["grilling"] = {"time": utc_now(), **record}

    state = change(folder, "pass grilling", record, update)
    return [f"Passed phase 1 grilling: {checked}."] + view_lines(folder, state)


def spec_issue(number: int) -> tuple[str, dict]:
    repository = read_github(ISSUE, "-F", f"number={number}")
    repo, issue = repository["nameWithOwner"], repository["issue"]
    if issue is None:
        raise Refused(f"issue #{number} does not exist in {repo}")
    return repo, issue


def cmd_pass_spec(folder: str, args) -> list[str]:
    state = load(folder)
    require_records(state, "phase 2 spec", earlier("spec"))
    already(state, "spec")
    repo, issue = spec_issue(args.issue)
    if issue["state"] != "OPEN":
        raise Refused(f"the spec #{args.issue} is {issue['state'].lower()}; a spec issue is open",
                      f"publish the spec as an open issue, then run: {COMMAND} pass spec --issue <N>")
    if LABEL not in label_names(issue):
        raise Refused(f"the spec #{args.issue} has no {LABEL} label",
                      f"add the label when the spec is complete, then run: {COMMAND} pass spec --issue "
                      f"{args.issue}")
    record = {"kind": "attested", "issue": args.issue, "repository": repo,
              "checked": f"#{args.issue} exists in {repo}, is open, and has the {LABEL} label"}

    def update(state: dict) -> None:
        require_records(state, "phase 2 spec", earlier("spec"))
        already(state, "spec")
        state["phases"]["spec"] = {"time": utc_now(), **record}

    state = change(folder, "pass spec", record, update)
    return [f"Passed phase 2 spec: {record['checked']}."] + view_lines(folder, state)


def ticket_problems(node: dict, spec: int, repo: str) -> list[str]:
    """Return what the ticket sub-issue lacks."""
    number, body = node["number"], node.get("body") or ""
    if node["repository"]["nameWithOwner"].lower() != repo.lower():
        return [f"#{number} is in another repository"]
    headings = {match.group(1).lower() for match in map(phase_gate.HEADING.match, body.splitlines()) if match}
    problems = [f"#{number} has no ## {title} section" for title in TICKET_SECTIONS
                if title.lower() not in headings]
    parent, parent_problems = phase_gate.section_parent(body, repo)
    problems += [f"#{number}: ## Parent section: {problem}" for problem in parent_problems]
    if "parent" in headings and not parent_problems and parent != spec:
        problems.append(f"#{number}: the ## Parent section names "
                        + (f"#{parent}" if parent else "no issue") + f", not the spec #{spec}")
    if LABEL not in label_names(node):
        problems.append(f"#{number} has no {LABEL} label")
    return problems


def cmd_pass_tickets(folder: str, args) -> list[str]:
    state = load(folder)
    require_records(state, "phase 3 tickets", earlier("tickets"))
    spec = state["phases"]["spec"]["issue"]
    repo, issue = spec_issue(spec)
    subs = issue["subIssues"]
    if subs["totalCount"] > len(subs["nodes"]):
        raise Refused(f"the spec #{spec} has more than {len(subs['nodes'])} sub-issues, and the script "
                      "cannot read them all")
    problems = [problem for node in subs["nodes"] for problem in ticket_problems(node, spec, repo)]
    if problems:
        raise Refused("the tickets are not complete: " + "; ".join(problems),
                      f"fix each ticket, then run: {COMMAND} pass tickets")
    numbers = [node["number"] for node in subs["nodes"]] or [spec]
    checked = (f"#{spec} has no sub-issues, so it is its own ticket" if not subs["nodes"] else
               f"each sub-issue of #{spec} has the four ticket sections, references #{spec} in ## Parent, "
               f"and has the {LABEL} label")
    added: list[int] = []

    def update(state: dict) -> None:
        require_records(state, "phase 3 tickets", earlier("tickets"))
        known = {ticket["number"] for ticket in state["tickets"]}
        added[:] = [number for number in numbers if number not in known]
        state["tickets"] += [{"number": number, "state": PLANNED} for number in added]
        state["phases"]["tickets"] = {"time": utc_now(), "kind": "attested",
                                      "tickets": [ticket["number"] for ticket in state["tickets"]],
                                      "checked": checked}

    state = change(folder, "pass tickets", {"tickets": numbers, "checked": checked}, update)
    new = ", ".join(f"#{number}" for number in added) or "none"
    return [f"Passed phase 3 tickets: {checked}. New tickets: {new}."] + view_lines(folder, state)


def find_ticket(state: dict, number: int) -> dict:
    for ticket in state["tickets"]:
        if ticket["number"] == number:
            return ticket
    known = ", ".join(f"#{ticket['number']}" for ticket in state["tickets"])
    raise Refused(f"#{number} is not a ticket of this run, which has {known}",
                  f"when #{number} is a new sub-issue of the spec, run: {COMMAND} pass tickets")


def require_planned(state: dict, number: int) -> None:
    require_records(state, "ticket start", PHASES)
    ticket = find_ticket(state, number)
    if ticket["state"] not in (PLANNED, STOPPED):
        raise Refused(f"ticket #{number} is {ticket['state']} since {ticket['started']}; ticket start "
                      f"needs a {PLANNED} or a {STOPPED} ticket", f"run: {COMMAND} status")


def cmd_ticket_start(top: str, folder: str, args) -> list[str]:
    number = args.number
    require_planned(load(folder), number)
    tree = working_tree(os.path.abspath(args.worktree or os.getcwd()))
    common = ("rev-parse", "--path-format=absolute", "--git-common-dir")
    if os.path.realpath(git(tree, *common)) != os.path.realpath(git(top, *common)):
        raise Refused(f"the work tree {tree} is not a worktree of the repository of {top}")
    with locked(folder):
        state = load(folder)
        require_planned(state, number)
        results: list[bool] = []
        here = os.getcwd()
        os.chdir(tree)
        try:
            try:
                phase_gate.gate(number, results)
            except phase_gate.CannotDecide as error:
                phase_gate.check(results, False, f"cannot decide: {error}")
            phase_gate.git_checks(results)
        finally:
            os.chdir(here)
        failed = results.count(False)
        if failed:
            raise Refused(f"do not start coding ticket #{number}; {failed} of {len(results)} checks failed",
                          GATE_PATCH.format(folder=folder) + " For each other FAIL line, settle its cause. Then "
                          f"run: {COMMAND} ticket start {number}"
                          + (f" --worktree {shlex.quote(tree)}" if args.worktree else ""))
        comparison, time = git(tree, "rev-parse", "HEAD"), utc_now()
        ticket = find_ticket(state, number)
        ticket.update({"state": IMPLEMENTING, "started": time, "comparison": comparison, "worktree": tree})
        # A stopped ticket starts again: it goes through phases 4 to 6 again, with a new full review.
        ticket.pop("stop", None)
        ticket.pop("review", None)
        save(folder, state)
        append_event(folder, {"time": time, "command": "ticket start", "ticket": number,
                              "comparison": comparison, "worktree": tree, "checks": len(results)})
    return [f"PASS: ticket #{number} can start coding; all {len(results)} checks passed. Comparison "
            f"commit: {comparison}."] + view_lines(folder, state)


def require_implementing(state: dict, number: int, command: str) -> dict:
    """Return the ticket; refuse unless phases 1 to 3 have records and the ticket is in progress."""
    require_records(state, command, PHASES)
    ticket = find_ticket(state, number)
    if ticket["state"] != IMPLEMENTING:
        raise Refused(f"{command} needs a ticket in progress; ticket #{number} is {ticket['state']}",
                      f"run: {COMMAND} ticket start {number}")
    return ticket


def no_review(ticket: dict) -> None:
    """Refuse a second phase 5 record for a ticket: a ticket gets one full review."""
    review = ticket.get("review")
    if review:
        raise Refused(f"phase 5 review of #{ticket['number']} already passed at {review['time']} for "
                      f"{review['head']}; a ticket gets one full review, so run no second full review",
                      f"run: {COMMAND} status")


def review_check(tree: str, comparison: str, head: str, path: str, again: str) -> str:
    """Return what the structure check of a phase 5 record found; refuse when it fails."""
    if not SHA.fullmatch(head):
        raise Refused(f"--head {head!r} is not a full SHA; give the full 40-character SHA of the head that the full "
                      "review covers", again)
    try:
        gate_git(tree, "cat-file", "-e", f"{head}^{{commit}}")
    except phase_gate.CannotDecide:
        raise Refused(f"{head} is not a commit in the work tree {tree}", again) from None
    if head == comparison:
        raise Refused(f"the head {head} is the comparison commit, so the review covers no change; give the head "
                      "that the full review covers", again)
    try:
        base = gate_git(tree, "merge-base", comparison, head).strip()
    except phase_gate.CannotDecide:
        base = ""
    if base != comparison:
        raise Refused(f"the comparison commit {comparison} is not an ancestor of {head}, so the review does not "
                      "cover the changes since the comparison commit", again)
    if not os.path.isfile(path):
        raise Refused(f"the review record {path} is not a file; write the review record of phase 5 there", again)
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise Refused(f"cannot read the review record {path}: {error}", again) from None
    missing = [f"{label} {sha}" for label, sha in (("the comparison commit", comparison), ("the head", head))
               if sha not in text]
    if missing:
        raise Refused(f"the review record {path} does not name " + " or ".join(missing) + " by its full SHA", again)
    return (f"{head} is a commit of {tree} after the comparison commit, and the record names both by full SHA")


def cmd_pass_review(folder: str, args) -> list[str]:
    number, head, path = args.number, args.head, os.path.abspath(args.record)
    ticket = require_implementing(load(folder), number, "pass review")
    no_review(ticket)
    again = (f"fix the evidence, then run: {COMMAND} pass review {number} --head <full SHA> --record "
             f"{shlex.quote(path)}")
    checked = review_check(ticket["worktree"], ticket["comparison"], head, path, again)
    record = {"kind": "attested", "head": head, "record": stored_path(folder, path), "checked": checked}

    def update(state: dict) -> None:
        ticket = require_implementing(state, number, "pass review")
        no_review(ticket)
        ticket["review"] = {"time": utc_now(), **record}

    state = change(folder, "pass review", {"ticket": number, **record}, update)
    return [f"Passed phase 5 review of #{number}: the full review covers {head}; {checked}."] + view_lines(
        folder, state)


def cmd_ticket_stop(folder: str, args) -> list[str]:
    number, reason = args.number, args.reason.strip()
    if not reason or "\n" in reason or "\r" in reason:
        raise Refused("the reason needs text on one line",
                      f"run: {COMMAND} ticket stop {number} --reason <text on one line>")

    def update(state: dict) -> None:
        require_records(state, "ticket stop", PHASES)
        ticket = find_ticket(state, number)
        if ticket["state"] not in (PLANNED, IMPLEMENTING):
            raise Refused(f"ticket #{number} is {ticket['state']}; ticket stop needs a {PLANNED} ticket or a ticket "
                          "in progress", f"run: {COMMAND} status")
        ticket["state"] = STOPPED
        ticket["stop"] = {"time": utc_now(), "reason": reason}

    state = change(folder, "ticket stop", {"ticket": number, "reason": reason}, update)
    return [f"Stopped ticket #{number}: {reason}"] + view_lines(folder, state)


def stop_lines(state: dict) -> list[str]:
    return [f"Stopped ticket #{ticket['number']} at {ticket['stop']['time']}: {ticket['stop']['reason']}"
            for ticket in state["tickets"] if ticket["state"] == STOPPED]


def require_reviewed(state: dict, number: int) -> dict:
    """Return the ticket; refuse unless it is in progress and has its phase 5 record."""
    ticket = require_implementing(state, number, "ticket permit")
    if not ticket.get("review"):
        raise Refused(f"ticket permit needs the phase 5 review record of #{number}",
                      f"after the full review, run: {COMMAND} pass review {number} --head <reviewed head SHA> "
                      "--record <review record file>")
    return ticket


def names_ticket(body: str, number: int, repository: str) -> bool:
    """Return whether a PR body names the ticket as #N, or as owner/name#N of the repository of the PR.

    An accept rule of exact forms: the reference starts the body or follows a space or an opening parenthesis, and
    no letter, digit, or underscore follows it. So a reference to another repository, a fragment of a URL, and a
    character reference such as &#10; do not name the ticket.
    """
    own = re.escape(repository)
    return re.search(rf"(?<![^\s(])(?:(?i:{own}))?#{number}(?!\w)", body) is not None


def permit_check(ticket: dict, pr: int) -> tuple[str, list[str]]:
    """Return the head of PR pr and the merge methods that the repository allows; refuse a merge gate that fails.

    The read fails closed: a fact that the script cannot read refuses.
    """
    number, review = ticket["number"], ticket["review"]
    again = f"run: {COMMAND} ticket permit {number} --pr {pr}"
    repository = read_github(PULL, "-F", f"number={pr}")
    try:
        pull = repository["pullRequest"]
        if pull is None:
            raise Refused(f"PR #{pr} does not exist in {repository['nameWithOwner']}",
                          f"open the PR of #{number}, then {again}")
        head = pull["headRefOid"]
        if not isinstance(head, str) or not SHA.fullmatch(head):
            raise TypeError(f"the head {head!r} of PR #{pr}")
        if pull["state"] != "OPEN":
            raise Refused(f"PR #{pr} is {pull['state'].lower()}; a merge permit needs an open PR",
                          f"run: {COMMAND} status")
        if not names_ticket(pull["body"] or "", number, repository["nameWithOwner"]):
            raise Refused(f"the body of PR #{pr} does not name the ticket #{number}",
                          f"add Closes #{number} to the PR body, then {again}")
        last = pull["commits"]["nodes"]
        if not last or last[-1]["commit"]["oid"] != head:
            raise Refused(f"the last commit of PR #{pr} is not its head {head}, so the head changed during the read",
                          again)
        state, names = rollup_checks(last[-1]["commit"]["statusCheckRollup"])
        if state not in (None, "SUCCESS"):
            raise Refused(checks_text(head, state, names),
                          (WAIT_TEXT if state in PENDING_STATES else FIX_TEXT) + f". Then {again}")
        comparison, reviewed = ticket["comparison"], review["head"]
        if not any((node["commit"] or {}).get("oid") == head and comparison in (node["body"] or "")
                   and reviewed in (node["body"] or "") for node in pull["reviews"]["nodes"]):
            raise Refused(f"no review of PR #{pr} at the head {head} names the comparison commit {comparison} and "
                          f"the reviewed head {reviewed} by full SHA",
                          "post the phase 5 review record for this head, with both SHAs in full, as a review of "
                          f"the PR, then {again}")
        # Git compares without renames, so a renamed settings file counts as a change, as in the hook.
        tree = ticket["worktree"]
        if SETTINGS_FILE in changed_files(tree, phase_gate.default_ref(tree), head):
            raise Refused(f"PR #{pr} changes the gate settings file {SETTINGS_FILE}", USER_MERGE)
        methods = [flag for key, flag in MERGE_METHODS if repository[key] is True]
    except (KeyError, TypeError, AttributeError) as error:
        raise Refused(f"cannot decide: gh gave an answer without the field {error}", again) from None
    except phase_gate.CannotDecide as error:
        raise Refused(f"cannot decide: {error}", again) from None
    return head, methods


def cmd_ticket_permit(folder: str, args) -> list[str]:
    number, pr = args.number, args.pr
    head, methods = permit_check(require_reviewed(load(folder), number), pr)
    command = f"gh pr merge {pr} --match-head-commit {head}"
    merge = (f"{command} {methods[0]}" if len(methods) == 1 else
             f"{command}, with the merge method that the repository requires ({' or '.join(methods) or 'none'})")
    record = {"ticket": number, "pr": pr, "head": head, "command": merge}

    def update(state: dict) -> None:
        require_reviewed(state, number)
        state.setdefault("permits", []).append({"time": utc_now(), **record})

    state = change(folder, "ticket permit", record, update)
    return [f"PASS: merge permit for PR #{pr} at {head} (ticket #{number}).",
            f"Merge in a call of its own: {merge}"] + view_lines(folder, state)


def cmd_finish(folder: str, args) -> list[str]:
    require_records(load(folder), "finish", PHASES)
    numbers = [ticket["number"] for ticket in load(folder)["tickets"]]
    try:
        facts = github_facts(numbers) if numbers else {}
    except phase_gate.CannotDecide as error:
        raise Refused(f"finish cannot decide, because GitHub cannot be read: {error}",
                      f"fix the GitHub CLI, then run: {COMMAND} finish") from None

    def update(state: dict) -> None:
        require_records(state, "finish", PHASES)
        left = [f"#{ticket['number']}" for ticket in state["tickets"] if ticket["state"] != STOPPED
                and not (ticket["number"] in facts and done(facts[ticket["number"]]))]
        if left:
            raise Refused("finish needs each ticket done or stopped; open with no merged PR: " + ", ".join(left),
                          f"merge each of them, or record why it stops: {COMMAND} ticket stop <N> --reason <text>; "
                          f"then run: {COMMAND} finish")
        state["finished"] = utc_now()

    state = change(folder, "finish", {}, update)
    return [f"Finished run {state['slug']}."] + stop_lines(state) + view_lines(folder, state)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = root.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="start a run in the planning folder of SLUG")
    init.add_argument("slug", help="the task slug, as planning_folder.py takes it")
    init.add_argument("--issue", type=int, metavar="N", help="the issue that names the planning folder")
    commands.add_parser("status", help="print the phases, the tickets, and the next step")
    passing = commands.add_parser("pass", help="record that a judgment phase is complete")
    phases = passing.add_subparsers(dest="phase", required=True)
    phases.add_parser("grilling", help="phase 1").add_argument(
        "--evidence", required=True, metavar="FILE", help="the research file of grill-with-research")
    phases.add_parser("spec", help="phase 2").add_argument(
        "--issue", type=int, required=True, metavar="N", help="the spec issue")
    phases.add_parser("tickets", help="phase 3: read the sub-issues of the spec")
    review = phases.add_parser("review", help="phase 5: record the head that the full review of a ticket covers")
    review.add_argument("number", type=int, metavar="N", help="the issue number of the ticket")
    review.add_argument("--head", required=True, metavar="SHA", help="the full SHA of the head that the review covers")
    review.add_argument("--record", required=True, metavar="FILE",
                        help="the review record, which names the comparison commit and the head by full SHA")
    ticket = commands.add_parser("ticket", help="gate a ticket").add_subparsers(dest="action", required=True)
    start = ticket.add_parser("start", help="run the phase 4 gate and start a ticket")
    start.add_argument("number", type=int, metavar="N", help="the issue number of the ticket")
    start.add_argument("--worktree", metavar="PATH", help="the worktree that holds the code of the ticket")
    permit = ticket.add_parser("permit", help="check the merge gates of a ticket and its PR, and store a permit")
    permit.add_argument("number", type=int, metavar="N", help="the issue number of the ticket")
    permit.add_argument("--pr", type=int, required=True, metavar="PR", help="the number of the PR of the ticket")
    stop = ticket.add_parser("stop", help="record that a ticket stops without a merge")
    stop.add_argument("number", type=int, metavar="N", help="the issue number of the ticket")
    stop.add_argument("--reason", required=True, metavar="TEXT", help="why the ticket stops, on one line")
    commands.add_parser("finish", help="close the run")
    commands.add_parser("rules", help="print parts of the phase rules, without a run").add_argument(
        "parts", nargs="*", metavar="PART", help="a part key or a phase number; without one, list the parts")
    return root


def part_key(part: str) -> str | None:
    """Return the key of a part that a key or a phase number names, or None."""
    if part in PARTS:
        return part
    if part.isdigit() and 1 <= int(part) <= len(PHASE_PARTS):
        return PHASE_PARTS[int(part) - 1]
    return None


def cmd_rules(parts: list[str]) -> list[str]:
    rules = read_rules()
    if parts:
        return part_lines(rules, [part_key(part) for part in parts])
    numbers = {key: f" ({number})" for number, key in enumerate(PHASE_PARTS, 1)}
    return ([f"Phase rules of matt-automode, from {RULES_FILE}. Print parts with: {COMMAND} rules <part> ..., "
             "where <part> is a key or a phase number:"]
            + [f"{key}{numbers.get(key, '')}: {title}" for key, title in PARTS.items()])


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    args = parser().parse_args(argv)
    if args.command == "init" and not planning_folder.SLUG.fullmatch(args.slug):
        parser().error("a slug has lowercase letters, digits, and hyphens, at most 60 characters")
    for name in ("issue", "number", "pr"):
        if getattr(args, name, 1) is not None and getattr(args, name, 1) < 1:
            parser().error(f"the {name} number is positive")
    unknown = [part for part in getattr(args, "parts", []) if part_key(part) is None]
    if unknown:
        parser().error(f"unknown part {', '.join(unknown)}; the parts are {', '.join(PARTS)}, or a phase number "
                       f"from 1 to {len(PHASE_PARTS)}")
    print(f'Steps: "{SCRIPT}"', flush=True)
    try:
        if args.command == "rules":
            lines = cmd_rules(args.parts)
        elif args.command == "init":
            lines = cmd_init(working_tree(os.getcwd()), args)
        else:
            lines = run_command(working_tree(os.getcwd()), args)
    except Refused as refused:
        print(f"matt_automode: {refused}", file=sys.stderr)
        print("Next: " + (refused.next_step or f"fix the cause above, then run again: {COMMAND} {shlex.join(argv)}"),
              file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


def run_command(top: str, args) -> list[str]:
    """Return the output lines of a command of a run: status, pass, ticket, or finish."""
    if args.command == "status":
        folder = find_run(top)
        return view_lines(folder, load(folder), probe=True) if folder else [
            f"No open automode run in {os.path.join(top, planning_folder.SCRATCH)}.",
            f"Next: run: {COMMAND} init <slug>"]
    if args.command == "pass":
        return {"grilling": cmd_pass_grilling, "spec": cmd_pass_spec, "tickets": cmd_pass_tickets,
                "review": cmd_pass_review}[args.phase](require_run(top), args)
    if args.command == "ticket" and args.action == "stop":
        return cmd_ticket_stop(require_run(top), args)
    if args.command == "ticket" and args.action == "permit":
        return cmd_ticket_permit(require_run(top), args)
    if args.command == "ticket":
        return cmd_ticket_start(top, require_run(top), args)
    return cmd_finish(require_run(top), args)


if __name__ == "__main__":
    sys.exit(main())
