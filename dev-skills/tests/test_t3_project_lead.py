"""Contract checks for t3-project-lead: the steps that its script prints, and its host copies.

The checks cover the steps, the flag model, and the lines that must
match matt-automode. They also check the read-only brief, the dispatch
rules for every task, and the start of every turn. A code change gets
one full review and one fix, then the merge. The lead does only its
own actions, chooses how to check a result, and has a close-out worker
and the lead hook. The lead state is in the script's commands, with no
time limit; the state commands have their own tests in the
test_lead_*.py files other than test_lead_hook_*.py. The lead starts
each task as soon as each task that it waits for is verified, with no
batch wait and no worker limit. Issue #516 adds the lines for a PR that waits
on checks: the worker line of `brief` and the lead line of `report`. Issue
#544 adds `takeover`, the `--also` line of `plan`, and the skill line on
deleting the lead thread. Issue #545 adds the `discover` step with its
links-only report form, runs `init` on the first `start`, and keeps issue and
PR text out of the lead. Issue #554 adds the worker line on questions to the
user, and keeps the lead from answering or asking a worker's question again,
and from any question tool. Issue #555 adds the `show` line of `start`, issue
#556 the worktree paths of `dispatch`, `flag`, and `closeout`, and issue #560
the default batch of `plan`. Issue #567 adds the count of a report's decisions
to `task verified` in `discover`, `verify`, and `closeout`, and the rule for
decisions that only the user can make to `report`. Issue #602 adds the
`start-failed` line of `dispatch`, issue #603 the `start --steps` line of the
skill, issue #607 the plain-text question line of `brief`, and issue #623 the
pin record line of `dispatch`. Issue #631 adds `--no-pr` to `discover`,
`verify`, and `closeout`, issue #633 the `wait --settles` line of `verify` and
`closeout`, issue #634 the brief of lead action 7, and issue #635 the
approvals sentence of `brief` and matt-automode. Issue #668 adds the pin of
`dispatch` and `flag`, the unpin of `answer`, `verify`, and `closeout`, and the
unsettle of `answer`; issue #659 the archive rule of lead action 3 and the
skill; issue #660 the merge order of `report`. Issue #693 adds the approval
relay line of `brief` and the close-out rule, and the relay form of `answer`;
issue #690 the Recommended line of the report and of the close-out rule, and
the close-out rule that files proposal issues only after the user's yes.
Each skill copy and the start and report steps direct the lead to use the
generated status line or report a dashboard sync error.
Agent behavior is checked by the scenario review in
t3-project-lead-scenarios.md; the hook has its own tests in the
test_lead_hook_*.py files.
"""
from __future__ import annotations

import ast
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN_ROOT / "scripts" / "t3_project_lead.py"
STEPS = ("start", "discover", "plan", "dispatch", "brief", "answer", "flag", "verify", "closeout", "pr", "ask",
         "report")
# The step text, one part for each step, then the brief that discover prints and the rule that closeout prints.
STEP_FILE = PLUGIN_ROOT / "references" / "t3-project-lead-steps.md"
BRIEF_PARTS = ("DISCOVERY_BRIEF", "CLOSEOUT_RULE")
# The commands that keep the lead state (#530), after the steps.
# unmark removes a wrong lead record of the hook (#612). tiers keeps the user's provider tiers, outside the lead
# state (#682). rule keeps the user rules (#786).
STATE_COMMANDS = ("init", "show", "waiting", "due", "finish", "takeover", "unmark", "outcome", "criteria", "wait", "done",
                  "task", "decision", "rule", "tiers", "routine")
# A folder outside every Git work tree, so that no step finds a lead state. It is also the home folder of the
# steps, so that no step prints the user's real tiers file (#682).
NO_STATE = tempfile.TemporaryDirectory()
# An agent reads a whole step after each wake, so each step stays short.
# #693 and #690 took `brief` to 360 words with the approval relay and Recommended lines, and #693 took `answer` to
# 464 with the approval relay form, one field on each line, the send right after the yes, and the example of a
# decision whose text is its Recommended text.
# #718 took `answer` to 480 and `verify` to 483 with the panel check of a plan or a decision that a worker waits
# on.
# The check task before a close that rests on a "not found" result took `verify` to 520.
# `verify` needs 540 words for the --recommend line of a worker's decisions and its rule for a scientific task
# (#800).
STEP_WORD_LIMIT = 540
# The lead reads `brief` only when it writes a brief, and copies its quoted lines into each brief. The rules for a
# cleanup command, the scope of an approval, the options, a "not found" result, a live system, a settings file, and
# the merge after a worker's own commands, with a rule on a file of an earlier task that is now in `dispatch`, took
# it to 679. The order of the skill's
# phases on the wait line took it to 686. The rule for a run outside the sandbox or a restart that needs a yes took
# it to 708. The sentence that a test run outside the sandbox needs no yes took it to 726. The clause that skips
# the snapshot of a file whose changed keys the command reports, and the use of that report, took it to 744.
HOOK_BLOCK_LINE = (
    'Copy this line word for word into every brief: "A block of a cc-toolkit hook (the core-hooks safety guard, '
    "the core-hooks git hook, or the matt-automode hook) is not a host gate, so do not wait for the user. "
    "Do what the block message says, such as its `Next:` line. When the hook cannot read the command, do the "
    "same work with the Edit or Write tool or with a script file. When the hook blocks an action that it names, "
    'such as a removal of the home folder, do not do that action in another form: ask the user."'
)
BRIEF_WORD_LIMIT = 744 + len(HOOK_BLOCK_LINE.split())
ALLOWED_MODELS = json.loads((PLUGIN_ROOT.parent / "allowed-models.json").read_text(encoding="utf-8"))
MODEL_ID = re.compile(r"\b(?:claude-[a-z]+|gpt)-\d(?:[\w.-]*\w)?")
HOSTS = ("skills", "codex-skills", "antigravity-skills")
DESCRIPTION = ("Use when the user invokes t3-project-lead to lead a T3 Code project: plan worker "
               "tasks, dispatch T3 workers, and judge their reports, while workers do all other "
               "work.")
# The frontmatter fields of each host copy (CONTRIBUTING.md, "Skills for more than one host").
FIELDS = {
    "skills": {"name", "version", "description", "disable-model-invocation"},
    "codex-skills": {"name", "description"},
    "antigravity-skills": {"name", "description", "disable-model-invocation"},
}
PLUGIN_ROOT_LINE = "`<plugin-root>` is two levels above this folder."
BODY_WORD_LIMIT = 409
SKILL_REPORT_RULE = ("4. While the lead state exists, end each turn with the exact status line and Dashboard link "
                     "from `report`. Answer user questions before that line. Do not copy the waiting list into chat.")
SKILL_FAILURE_RULE = ("If a step says `Dashboard sync failed`, report only the error. Pause lead actions until "
                      "`start` succeeds. Existing workers can continue.")
SKILL_OUTPUT_RULE = "Read the whole output of each step: do not limit, filter, or change it."
# Issue #1168: the lead defines codes before it asks, as grill-with-research does (#1165).
PLAIN_WORDS_RULE = "Define each code or short name in plain words before a question or waiting item uses it."
# A lead works only in its own project (#666): each skill copy and the glossary state the rule, and every
# brief has the project line.
PROJECT_RULE = ("Work only in this project: the T3 Code project of this thread and its repository. Never list or "
                "offer the work of another project: report it to that project's lead, or have a worker file an "
                "issue there.")
GLOSSARY_RULE = ("It works only in its project: the T3 Code project of the lead thread and its repository, with "
                 "its issues, PRs, worktrees, and threads. For work of another project, it only reports to that "
                 "project's lead or has a worker file an issue in that project's tracker. It never lists or "
                 "offers that work.")
PROJECT_LINE = ('Every brief has the project line: "Work only in this project. Report work of another project in '
                'one line with its link. Do not do it, and number no decision on it."')
# The actions that the lead does itself, in the order that `start` prints them (#520).
LEAD_ACTIONS = (
    "1. Talk with the user in plain text, never with a question tool: decisions, triage, priorities.",
    "2. Plan tasks, briefs, and lead decisions.",
    # Only the user settles or archives the lead thread (#645, #659); the lead pins each worker (#668).
    "3. Route workers with T3 tools: start, pin, resume, cancel, settle; order merges; watch PRs. Never "
    "settle or archive the lead thread: only the user does.",
    "4. Read worker messages, and the state, labels, titles, and check counts of issues and PRs, not "
    'their text. Never call read_issue. Call pull_request_read only with sections or include ["checks"]. '
    "No diff, code, or log.",
    "5. Run this script; it keeps the lead state.",
    "6. Judge reports: accept, start a follow-up, or ask the user.",
    # The lead cannot set a label (#604); it names the label in the brief of the worker that files the
    # issue (#634).
    "7. Set issue state. A worker sets triage labels: name the label in the brief of the worker that files "
    "the issue.",
    # gtd_sql.py prepare writes the request file of a GTD write, and the lead hook allows the command.
    # The Source line names the lead thread, so that read --source finds the capture and the GTD decision relay
    # sends the user's answer to the lead, never to a worker thread (#973).
    "8. Only when instructed, use gtd-inbox for agent captures. Add --capture <claude|codex|antigravity> "
    "<lead-link> to wait for guidance. Use only gtd_sql.py prepare for requests and your edit tool for the "
    'binding copy. Start notes with "Source: <T3 thread link of this thread>, item <waiting item number>". '
    "Put worker links in Context.",
)
# Lines that each step must keep, from the decisions of issues #448, #468, #476, #478, #493, #520,
# and #529. Each brief, the close-out brief too, tells its worker to add no GTD capture (#529).
NO_GTD_CAPTURE = '"Add no GTD capture; report what waits on the user."'
# A task starts as soon as each task that it waits for is verified; no task waits for its batch
# (#493).
START_RULE = ("Start each planned task as soon as each task that it waits for is verified, also "
              "while other workers run; do not wait for the rest of its batch.")
# A worker whose PR waits on checks ends its turn; the lead watches the PR and resumes the worker
# (#516).
PR_WAIT_WORKER = ('"When your PR waits on checks, report its URL and full head SHA, and end your '
                  'turn. Do not poll or search for a watch tool. Merge when the lead resumes you."')
PR_WAIT_LEAD = ("When a worker reports that its PR waits on checks, watch the PR, and resume the "
                "worker when the checks finish.")
# The lead reads no issue or PR text (#545): a lead that read issues was flagged. Only this rule may
# name read_issue. A T3 Code build names the check parameter of pull_request_read sections (#604) or
# include (#638), and its default can hold the PR body.
READING_RULE = 'Never call read_issue. Call pull_request_read only with sections or include ["checks"].'
# The discovery brief that `discover` prints after its text (#545): what the worker collects, and its
# links-only report of every item, in groups with counts.
# The project limit comes first, so that no worker reads it as a limit on the worktrees only (#666).
DISCOVERY_COLLECT = ('Discovery brief: "Collect, for this T3 Code project and its repository only, each open issue '
                     "with its labels, each open PR, each unsettled T3 thread, and each worktree or branch with "
                     "uncommitted or unpushed changes, with its progress and the decisions that wait on the "
                     "user. List no item of another project. Page each list to its end. "
                     "Change no file, branch, issue, label, PR, or thread.")
REPORT_FORM = ("Put each item in one group. Report one line for each group, with its count and links only. "
               "Quote no issue or PR text, and keep the detail in this thread: - <short neutral title of the "
               "group> (<count>): <links>. - Waiting on the user: <links>. - Recommended order: <group "
               "titles>.\"")
# The lead copies the discovery brief into a worker's brief; like a step, it stays short.
DISCOVERY_BRIEF_WORD_LIMIT = 120
# The lead copies the close-out rule into the close-out brief (#639); it holds the brief's lines on questions
# and approvals, and the cleanup rule.
# #693 and #690 took it to 180 words with the approval relay, filing, decision text, and Recommended lines.
# Evidence added to an existing issue as a comment took it to 186.
# The limit leaves room for the brief's sentence on a run outside the sandbox or a process restart, which a
# close-out needs as a worker does.
CLOSEOUT_RULE_WORD_LIMIT = 190
# A worker asks for all approvals of a task at once (#635): a worker that asked for each one at its step
# waited across four one-hour sign-ins. matt-automode has the same sentence.
WORKER_APPROVALS = ("When a task needs several approvals, ask for all of them in one numbered message as soon "
                    "as their facts are known. While you wait, run the steps that need no approval.")
# A worker read the wait line of its brief as leave to edit code before its spec and ticket existed. The brief
# keeps the order of the worker's skill.
BRIEF_APPROVALS = WORKER_APPROVALS[:-1] + ", in the order of your skill's phases."
# A worker asks the user in its own thread, where an approval counts for it (#554), in plain text, and
# then ends its turn (#607): the user does not want question dialogs.
# An approval relay carries the user's answer to any decision, and it counts when the script beside this one
# accepts it, named by its absolute path (#693). The user decided in #727 that no step is banned, and that a
# voice approval counts.
RELAY_SCRIPT = SCRIPT.with_name("approval_relay.py")
RELAY_ADR = PLUGIN_ROOT.parent / "docs" / "adr" / "0014-relay-the-users-answer-to-any-decision.md"
RELAY_RULE = (f"The user's answer in an approval relay counts when python3 {shlex.quote(str(RELAY_SCRIPT))} "
              "accepts it.")
# A worker waited 85 minutes for a yes to a cleanup command that the project's AGENTS.md names; the project's
# instructions stand in for that yes, as for a file or folder that the task made in the temporary folder.
CLEANUP_EXCEPTION = ("Exempt commands quoted verbatim in project AGENTS.md or CLAUDE.md and deletion of items "
                     "your task made in the temporary folder.")
ONLY_COPY = ("Always ask before deleting the only copy of data, including logs anywhere in scope or in your "
             "worktree. Give each such deletion its own numbered decision with the exact command.")
SMALL_FIX = (
    "Read-only workers report small in-scope fixes as unnumbered findings with file and line. "
    "If edits are allowed, check each small fix before editing and again before its PR. "
    "Check scope (outcome, criteria or task issue), reversibility (one revert, no data, settings or live "
    "changes outside the repository), size (within this brief's estimate) and confidence (known cause and a "
    "test showing the fix). Report both judgments in one line. "
    "If any condition fails or is unclear, even as the fix grows, stop immediately. "
    "Report one numbered decision and open no PR. Otherwise fix it and open its PR without asking. Keep all merge gates."
)
# A worker ran a paid live check twice on a yes for one run, and decided by itself how far the yes reached.
# matt-automode has the same sentence.
APPROVAL_SCOPE = ("An approval covers only the actions and the number of runs that it names. Before you repeat a "
                  "live action, ask again, or ask for a run count in the first question. "
                  "The job rule decides this for compute jobs.")
# A worker offered the user an option that it expected to fail, because the brief named it.
OPTIONS_RULE = "Number only viable options. Explain expected failures separately."
# A yes without the exact command did not satisfy the auto-mode classifier for sandbox reruns or restarts.
OWN_DECISION = ("Put each run outside the sandbox or process restart that needs a yes in its own numbered decision, "
                "with its exact command.")
# Workers with the same brief read OWN_DECISION in opposite ways for tests that the sandbox blocks: one asked the
# user and waited, and two ran the tests outside the sandbox without a yes (#843). The user chose that such a run
# needs no yes. The sentence names no file of one project, because the brief serves every project.
TEST_RERUN_RULE = ("When the sandbox blocks the project's tests, you need no yes to run them again outside the "
                   "sandbox.")
JOB_SANDBOX = "The job rule in this brief decides when a compute job needs a yes, also outside the sandbox."
JOB_RULE = (SCRIPT.parents[1] / "references" / "compute-jobs.md").read_text(encoding="utf-8").split(
    "\n## Job rule\n")[1].strip().replace("<plugin-root>/scripts/job_watch.py",
                                         shlex.quote(str(SCRIPT.with_name("job_watch.py"))))
WORKER_QUESTIONS = ('"Ask the user here in plain text without question tools. End your turn for the reply. '
                    'Ask also before you delete outside your worktree or change user or host settings. '
                    'Give exact commands. '
                    f'{CLEANUP_EXCEPTION} {ONLY_COPY} {OWN_DECISION} {TEST_RERUN_RULE} '
                    f'{JOB_SANDBOX} Other runs outside the sandbox need approval. '
                    f'{RELAY_RULE} {BRIEF_APPROVALS} {APPROVAL_SCOPE} '
                    f'{OPTIONS_RULE} {SMALL_FIX}"')
# A worker searched for a module only in a folder that did not exist, and the lead accepted a close on that
# result.
NOT_FOUND_LINE = '"For missing items, name every place searched and show that each place exists."'
# The close-out worker deletes merged work without asking (#639): a close-out that asked about 34 merged
# items waited 7 hours for the user. It acts only on the plan's REMOVE lines: the plan keeps the worktrees of the
# batch's verified tasks while their tasks are not settled, because such a worker can still wait on the user (#744).
# The rule keeps the brief's lines on questions and approvals (#607, #611, #635, #693).
# A close-out files its proposal issues only after the user's yes, so a lead brief needs no "do not file" (#690).
# The auto-mode classifier refused a comment with evidence on an existing issue, which the rule did not name. So
# the rule names it next to the proposal issues, and its approvals sentence asks for both in one message.
# It puts each run outside the sandbox or process restart that needs a yes in its own decision, as the worker brief
# does: a yes to a message without the exact command did not satisfy the auto-mode classifier (#789).
# Its decisions carry a Recommended line, as those of a worker report do: the #690 evidence came from
# close-outs (#693).
CLEANUP_RULE = ('Close-out rule: "Ask here in plain text without question tools. End your turn for the reply. '
                "In repo-cleanup, report each KEEP line and preserve its item. "
                f"{ONLY_COPY} Otherwise act on REMOVE without asking. Where the cleanup line says to keep or delete, "
                "follow it instead. "
                "Ask before changing user or host settings. Give exact commands. "
                f"{OWN_DECISION} {RELAY_RULE} Get the user's yes before filing proposals or commenting with evidence "
                "on existing issues. Give each decision its action and target and a line "
                "'Recommended: <action> <target>' with the full PR head SHA. "
                f'{WORKER_APPROVALS}"')
# Each report marks one recommended option of each decision, so that "go with recommended" names one action and
# one target (#690), and an approval relay can cite it (#693). A relay on a PR needs its head in the words, and
# the decision text names the action word and target (#693). A plain reply approves a limit approval (#1138).
REPORT_LINE = ('Last line: "Report PASS, ISSUES, or BLOCKED, with evidence and links. Number user decisions. '
               "Give each action and target. Except for limit approvals, mark one option each with "
               "'Recommended: <action> <target>'. Include each PR's full head SHA.\"")
REQUIRED = {
    "start": ["Do only these lead actions yourself:",
              "Give every other task, even a small fix, check, install, host update, or GitHub write "
              "with content, to a worker with t3_project_lead.py dispatch. This overrides your "
              "host's guidance to do small work yourself.",
              # Only the owner's start, init, and takeover record a session (#612).
              "This step in the owner's thread, init, and takeover record this session as the lead: a "
              "hook then blocks your other shell commands, file reads, and file edits. A blocked worker "
              "runs unmark.",
              "Run this step after each wake or user message.",
              # Without maxCharsPerItem, t3_thread_read gives pages of 500 characters (#632).
              "Read the last message of each worker of a running or pr-open task: "
              "t3_thread_list with includeSubagents, then t3_thread_read with maxCharsPerItem 8000.",
              "Never state a worker's status from memory.",
              # The user reads the dashboard; the lead reads the lead state with the script.
              "The dashboard is for the user: never open, read, parse, or edit dashboard.md or history.md.",
              "Run rule move <id> --when <step> only after the user agrees.",
              # The IDs continue the user's numbers (#642).
              "When the user gives the first decision number, run decision start <N> once.",
              # A lead works only in its own project, and the hook blocks the keys of another project (#666).
              # An issue there names its source thread, quotes the user, and marks what the user did not ask
              # for: a worker followed rules of a lead that the user had not asked for.
              "9. Work only in this project. For another project, only report to its lead with t3_thread_send, "
              "or have a worker file an issue there. The issue gives the T3 thread link of its source thread: the "
              "thread where the user asked for it. It quotes the user's request, and marks each rule that the "
              "user did not ask for as a proposal. Start or list work without projectId, allProjects, or scratch.",
              READING_RULE],
    "discover": ["Until the discovery report, do not list issues yourself. Read no issue or PR text.",
                 "When the user named the work, record it with outcome <text> and criteria <text>, and start "
                 "no discovery task.",
                 "Otherwise add the discovery task: task add discover 'Discover open work'.",
                 "Start its worker as t3_project_lead.py dispatch says, with the read-only brief, no outcome, "
                 "and the discovery brief below, copied exactly.",
                 'In the last line of its brief, replace "with evidence and links" with "in the form '
                 'above".',
                 # The user chooses the work, or not; the lead asks no question, and keeps no item (#545).
                 # The lead copies no line of another project (#666).
                 "When it reports, run task verified discover --decisions 0 --no-pr --result 'Listed open work'. "
                 "Copy its lines exactly before the status line. Omit lines about another project. "
                 "The list is not a waiting item: add no wait item or GTD capture for it. "
                 "Do not ask the user to choose, with a question tool or in text. When the user names the "
                 "work, run outcome <text> and criteria <text>. When discover is verified and the user named "
                 "no work, start no second discovery.",
                 "Next: t3_project_lead.py plan after the user names the work; else report.",
                 DISCOVERY_COLLECT, REPORT_FORM],
    "plan": ["Use this step when the lead state has an outcome; without one, run t3_project_lead.py "
             "discover first.",
             "For out-of-scope work or an open design, add one waiting item or delegate grill-with-research. "
             "Start no implementation until the user answers.",
             "Decide reversible points yourself, also for blocked work, as answer says.",
             "A task is one brief for one worker; it can cover several issues.",
             "Give a task that needs another task's result, or edits the same files, --after "
             "that task.",
             "A batch (--batch) only decides when its workers are settled and closed out.",
             "Mark each task that commits, fetches, pushes, or otherwise writes shared Git state with --writes-git.",
             "Text is at most 200 characters",
             # A pin does not stop T3 Code's cleanup of merged or inactive worktrees (#1191).
             "Run task preserve <name> to save copies in the lead folder. If unsure or a check fails, run it again. "
             "T3 can remove a pinned worker's worktree.",
             "[--kind work|check|closeout] [--of NAME, required for check]",
             # init runs on the first start, before the discovery task; outcome waits for the user (#545).
             "init <slug>, once, on the first start;",
             "outcome <text>, after the user names the work;",
             # task add checks each issue with gh, but only when the lead gives it (#725).
             "Give each issue that the user names with --issue N: task add shows its title and state with gh, "
             "and refuses an issue that gh does not show.",
             "When task add names an open blocker, do not write in a brief that it is done: plan a task for it "
             "first and give this task --after that task, or add a wait item that names it.",
             "For external blockers, only report per start action 9.",
             "Without --after, run task pause NAME until all blockers clear, then task resume NAME.",
             # The lead has no tool that sets labels (#604).
             "A triage that needs issue text is a read-only task: its worker recommends labels; another "
             "worker sets them.",
             # A second lead state needs the user's confirmation (#544).
             "add --also only after the user confirms a second lead state",
             # A batch stops growing when its first PR merges (#560).
             "Without --batch, a work task joins a new batch once a PR of the highest batch merged.",
             # decision start sets the first number, and the lead cites the printed ID (#642, #614).
             "decision start <N>, once, when the user gives the first decision number. Give a decision "
             "without a label such as D7: the script prints its ID; cite that ID."],
    "dispatch": [START_RULE,
                 "Specify each small fix's expected size, such as one assertion. "
                 "Delegate in-scope read-only findings to a worker who checks each fix. "
                 "Never judge the fix yourself.",
                 # The rules and the brief instructions print before each worker start.
                 "Repeat this step before each further worker.",
                 "Start no second worker for work that already runs",
                 'Start each worker with delegate_task, isolation "worktree", and no role.',
                 "Start every task this way, research and review tasks included. Never use your "
                 "host's native subagent tool.",
                 '"You may start your own subagents. Keep your report short, and leave the '
                 'detail in this thread."',
                 "tell the worker to start from the default branch that contains it",
                 # A follow-up worker checks the pin record of the earlier one (#623).
                 "Name each earlier pin record of the task's issue.",
                 'In the last line of its brief, replace "with evidence and links" with "in one '
                 'line, with links. Keep scientific detail in this thread and the PR".',
                 # The close-out passes each worker's worktree to retro_sessions.py (#556).
                 # The worker link is the T3 link that the lists print as a link that opens (#669).
                 "Then run task start <name> <worker link> --worktree <path> [--branch NAME]. Take the link "
                 "and the path from the delegate_task result, or from link and worktreePath of t3_thread_read.",
                 # T3 settles a delegated worker when its turn ends, unless the thread is pinned (#668) or has a
                 # marked wait.
                 "Pin each worker with t3_thread_organize: T3 settles a worker when its turn ends, also while "
                 "it waits on the user, unless it is pinned or marks a wait. Its threadId is the end of its link.",
                 # A failed thread start has a record and a line (#602).
                 "When a new thread does not start, run task start-failed <name> [<thread link>], and "
                 "follow the line that it prints.",
                 # The user's provider tiers choose the instance of each worker (#682).
                 'Start each worker with delegate_task, isolation "worktree", and no role. Choose its provider '
                 "instance as the tiers lines below say.",
                 # A lead read a provider instance in the user's answer as a login, and started the worker on
                 # another provider.
                 'When the user names an instance (such as "codex-1"), target its providerInstanceId from '
                 "orchestrator_capabilities. With tiers, run tiers choose --task TASK for each new task. Pass each "
                 "user choice with --instance INSTANCE or --model MODEL. Give delegate_task the returned target "
                 "and options. Treat names as task logins only when the user says so.",
                 "Only the owner may run routine set '<json>' --lead LINK --quote '<words>'. Require the user's "
                 "own words approving each change, including each raise, here or by approval relay verified by a read-only worker.",
                 "Copy the job rule and the project job limits or their error below into each brief exactly.",
                 # A lead wrote the brief of a redone task from memory, and the checks of the earlier worker were
                 # lost.
                 "For repeated work, including cancelled tasks, include the earlier worker's thread link in the "
                 "brief and copy every check that worker planned and you accepted.",
                 # repo-cleanup removes the worktree of a settled task with its uncommitted files, and a reopened brief
                 # named such a file. A pin record is outside every worktree, so dispatch still names it. The rule is
                 # with the other rules on an earlier task, which keeps brief inside its word limit.
                 "Name each earlier pin record of the task's issue. Cite earlier worktree files only if committed "
                 "on a pushed branch or the default branch. repo-cleanup can remove settled worktrees. "
                 # The records of a design are uncommitted. A copy of a whole file drops newer upstream text.
                 "But for another builder, link the spec issue, name the design worktree and add: \"Apply its "
                 'glossary and ADR diff, with untracked files. Copy no tracked file whole."',
                 # The flag step forbids the link of a flagged thread.
                 "If the design worker is flagged or gone, say so: the builder writes the spec from design files "
                 "and, unless flagged, its thread."],
    "brief": ["Claude Code /dev-skills:<skill>, Codex $dev-skills:<skill>, Antigravity /<skill>.",
              PROJECT_LINE,
              HOOK_BLOCK_LINE,
              "When grilling leads to implementation, end line 1 with:",
              'Line 2: "A leader runs the retrospective for this run. Do not run repo-cleanup."',
              # A lead gave an open design as a read-only task, so the worker skipped the glossary and the ADRs.
              # A ban on issues kept a design worker from the spec.
              "grill-with-research briefs add: \"Write this skill's glossary, ADR and ADR index edits in this "
              "worktree, and its spec issue if asked after the user's approval, even if this brief bans "
              "tracked edits or issues, unless it quotes the user's read-only request.\"",
              "Read-only tasks (no open design) name forbidden changes. Keep line 2 except for verification. "
              "Omit line 1 except for panel-review. "
              "Require no specific panelist. Omit failed or flagged panelists without asking. "
              "Report with two or more answers.",
              "Code changes get one full review and one fix of any size. Merge unless matt-automode phase 5 blocks.",
              f"Every brief also says: {NO_GTD_CAPTURE} and {WORKER_QUESTIONS} and {NOT_FOUND_LINE}",
              REPORT_LINE,
              f"Add: {PR_WAIT_WORKER}",
              # A lead guessed the access path to a production database, and the worker offered a path that the
              # project does not document.
              'For production databases or servers, omit access paths. Add: "Find and cite the project\'s '
              'access path (glossary, ADRs, AGENTS.md or CLAUDE.md). If undocumented, ask for it before offering '
              'options."',
              # A plugin update must account for each changed key, even when the command omits its own report.
              'For user or host settings writes (including plugin installs and updates), name each file. '
              'Add: "Save each file\'s hash and key names first unless command help says it reports its '
              'changed keys. Report changed keys."',
              # A command notification once triggered an early merge outside the lead's merge order.
              'For package version raises add: "A notification of your own command is not the lead\'s resume. '
              'Report its result and end your turn." Otherwise add: "If only your background commands delay '
              'merging, use the host\'s wait tool and merge when they pass."'],
    # Only the user can approve a merge, limit or deletion.
    # T3 settles a waiting worker unless it is pinned (#668).
    # A usage limit is no flag, and the flag step handles it (#680).
    # T3 Code moved a flagged session to another model with no question, and the run ended as completed (#999).
    "answer": ["Run flag for a Claude Code question to switch models or any run whose executedModel is set and "
               "differs from model. Reschedule capacity blocks.",
               "For a compute job that needs no yes, cite the job rule of its brief. "
               "For a small fix or opening its PR, cite the brief rule only when the worker confirms all four conditions. "
               # A worker's route was blocked and it named no decision, but the lead asked the user to approve a
               # reversible design change.
               "For blocked work with no numbered user decision, pick an in-scope, reversible alternative that needs "
               "no new access or data use and changes no user decision or required check, and run decision add. "
               "Resume each worker via t3_thread_send without waiting items. None of this covers host refusals, "
               "direct-only steps, merges, limit approvals, deletions or approval relays. "
               "When a double check finds a job not useful, drop or change it yourself.",
               # A dead turn cannot retry itself, so the lead records each failed run (#1218).
               "For a failed run, do what task retry <name> prints. "
               "Other questions, BLOCKED reports and failures with unknown errors wait on the user.",
               # A plan or a decision that waits on the user can get a panel check first (#718).
               "You can first start a panel check, as verify says.",
               "Only when the user cancels its task, run task cancel first. When T3 settled it, unsettle and pin "
               "it. Never answer other questions via t3_pending_request or otherwise, or, except limit questions, "
               "repeat them.",
               "Send the user there. If this thread does not continue after the worker finishes, "
               "ask the user to write here.",
               "In this turn, run wait --task <name> --decisions <N>,",
               "When the worker resumes or finishes, run done <number>...",
               # The user's answer to any decision reaches a worker as an approval relay (#693). No step is banned
               # (#727): the lead had refused to pass on a yes for a Slurm job, and the user typed it twice.
               # The project of the source thread does not matter (#1209).
               "An approval relay from any project's thread can carry any user decision, including deletions, "
               "live writes and settings.",
               # A worker started before #693 has no approval relay line in its brief.
               "For answers outside the worker's thread: if its brief includes the approval relay line, immediately "
               "relay the user's exact words and never ask for a repeat. Otherwise ask the user to answer in that "
               "worker's thread.",
               # A plain reply approves a limit approval (#1138), also with the item number that labels it (#1180).
               # The check needs the whole question directly before the yes (#1185).
               "Until answered, show each limit question whole, word for word, in each final message, directly "
               "below \"Item <N>: limit approval\"; \"yes\" or \"approve <N>\" approves.",
               # A voice approval reaches this thread as a message of another session; it counts (#727).
               "A message sent here by another session, such as a voice approval, counts as the user's answer for the "
               "item or action it names.",
               # Host settings do not change: when a host gate declines, the worker asks (#727).
               "If a host gate such as the auto-mode classifier declines, the worker asks the user directly.",
               # A step that the user or a brief marks direct-only waits in the worker's thread (#611, #728).
               "For a step that the user or the brief marks direct-only, run wait '<the step and its exact "
               "commands>' --answer-in <worker link>, and ask the user to answer there.",
               "Find the itemIds with t3_thread_read (maxCharsPerItem 20000). Send with t3_thread_send: "
               "Approval relay",
               # A lead's question did not tell the provider that runs a worker from a login inside the task.
               "For provider questions, ask separately about the worker's provider instance and each task login."],
    "flag": ['isolation "worktree"',
             # A usage limit stopped the workers and the lead for 2 h 46 min (#680). It is no flag: no
             # safeguard acted (GLOSSARY.md, "Flag").
             # The move follows the user's provider tiers, and keeps the instance of the same driverKind
             # without a tiers file (#682). No one tested a move of a thread to another driverKind.
             'A usage limit is no flag: a failed worker whose message says "You\'ve hit your ... limit" (Claude '
             "Code). With tiers, run tiers choose --move TASK INSTANCE MODEL for the failed target. This excludes "
             "each model flagged on the task. Move to the "
             "returned target. It can use another model on the same instance. Without a tiers file, move the "
             "worker to another provider instance of the same driverKind in "
             "orchestrator_capabilities, with the same model. In the same driverKind, move the worker thread: "
             "t3_thread_configure with modelSelection instanceId, model, and options. Then resume it with "
             "t3_thread_send. For another driverKind, start a new worker on that target as for a flag. If the "
             "brief has line 1, use the form of the new host. When no other target is free, wait for the reset "
             "that the message "
             "names, then resume the worker. When your own thread hits the limit, wait for its reset too: "
             "nothing can move it.",
             "If the brief has line 1, use the form that the route names.",
             "Tell replacements which compute jobs ran and which they now own.",
             "Do not read the flagged thread or give its link.",
             "Run task worker <name> <new link> --worktree <path>, with the path as dispatch says, pin the new "
             "thread, and unpin and settle the flagged thread that it names.",
             # A Claude Code worker asked "keep Opus 5.5 or switch to Opus 5" while it ran, and the lead gave the
             # question to the user; then it sent a rephrased request to the flagged thread (#756).
             'A Claude Code worker that waits on a question to switch the model, such as "keep Opus 5.5 or switch '
             'to Opus 5", is flagged too: t3_pending_request list shows its source refusal_fallback_preference. Do '
             "not answer that question or give it to the user.",
             "Send nothing more to a flagged thread: a rephrased request is the same flagged session, and the hook "
             "blocks it.",
             # T3 Code continued a flagged Opus 5.5 session on Opus 5 with only a notice: the run ended as completed,
             # and no question waited (#999). The flag belongs to the model that was asked for, so task flag takes
             # that model, and the route then leaves out its targets.
             "A worker with a run in t3_thread_read whose executedModel is set and differs from model is flagged "
             "too: T3 moved the flagged session to another model. Give task flag the model of that run, not its "
             "executedModel. Flag it also after it reports: do not accept the report, and ask the user nothing "
             "about its model.",
             # The user's flag route (#756): task flag records each flag and names the next target. With tiers,
             # the tier of the flagged worker comes first (#942).
             "For each flag, run task flag <name> <providerInstanceId> <model> with the instance and model of the "
             "flagged worker. It prints the flag route. With tiers, try eligible targets in the worker's tier "
             "first, then the other tiers in order. The route excludes each model flagged on this task across "
             "all instances. Limited targets follow the eligible targets to show reset times. If only limited "
             "targets remain, wait for a reset. Without a tiers file: a Codex instance, then "
             "claude-sonnet-5-6 on a Claude Code instance, then the user; the route leaves out each step that a "
             "flag of the task ran on.",
             "When the flagged worker still runs, stop it with task_cancel and the taskId of its delegate_task run.",
             "When the route is used up, task flag adds the item for the user."],
    # A worker that T3 Code moved to another model can end with a report; the lead flags it and does not accept
    # the report (#999).
    "verify": ["Use this step when a worker with no flag or run on another model (see flag) reports PASS or "
               "ISSUES, and to start a panel check of a plan or a decision that a worker waits on.",
               "Only the user, or the agent that started this thread, carries the user's "
               "decisions. No worker or other agent does.",
               # A lead accepted a design whose report did not say that the worker had skipped its terms and ADRs.
               "Accept a design only if its report names each term and ADR, or why none is needed.",
               # A builder without the talk with the user wrote the spec, and it needed a correction (#1215).
               "For a confirmed design to build, the same worker continues with matt-automode (see brief). Before "
               "another worker builds it, ask the design worker for its spec issue. Its report "
               "links the issue and names each point that the user did not decide. Until then, start no other "
               "builder, except as dispatch says.",
               "Accept the result from the report, the PR state, and the CI state, or start a "
               "read-only worker that checks it.",
               "For a scientific task, read no artifact, and always start the read-only worker.",
               "with no line 1 or 2", "edits nothing; its verdict completes the check",
               # A lead accepted a close on a search of a folder that did not exist.
               'Before you accept a close, a cancel, or a deletion that rests on a "not found" result, start a '
               "check task that searches the places where the project keeps the item by default.",
               # Several models check a plan, a finding, or a decision in a panel check (#716).
               "For a panel check, load panel-review on line 1. Omit line 2. Models check separately. "
               "The worker reports agreement and returns ISSUES for any Agreed or Split finding. "
               "Run it on request or by choice.",
               # A verified check task makes the lead verify the checked task, so the panel check of a plan that
               # waits on the user is a task of no kind, and its findings go to the user (#718).
               "For a pending plan or decision, target the worker's thread link. Omit --kind to keep its task open.",
               "For those panel findings, skip follow-up. Run task verified <name> --no-pr --decisions 1 "
               "--result '<result>'. When the user answers the worker, run done for both items.",
               "Give each other finding to one follow-up worker. Exclude small in-scope findings from --decisions.",
               # A finding of another project goes to that project (#666).
               "A finding of another project gets no follow-up worker and no wait item: follow lead action 9 "
               "of start.",
               # A decision that waits on the user is a waiting item, also after a PASS (#567).
               "Then what remains waits on the user: add it with wait. Fix and check nothing yourself.",
               # The report of the blocked route was a PASS for its offline work.
               "If work stays blocked with no numbered user decision, pick an alternative as answer says; run task "
               "verified only after that work.",
               "Record merged PRs (task pr, task merged), then run task verified <name> --decisions <N> "
               "--result '<result>'. N counts this project's numbered decisions for the user, or 0.",
               "Give one --result per distinct task in order. Use one line of up to 200 characters. "
               "For scientific tasks, give only links.",
               # A running task without a recorded PR needs --no-pr (#631).
               "Add --no-pr only for a task that makes no PR.",
               # A settle that T3 refuses goes to the user, and its due line goes (#633).
               # T3 settled two workers whose decisions waited on the user (#679).
               # The outputs of task verified and done name the unpin, and the closeout step names the settles
               # before the close-out, so the step states neither.
               "Unpin its worker only when the output says so. "
               "Settle it only when a due line lists it. When T3 refuses, give the settle to the user: wait "
               "--settles <name>.",
               "The task verified output names each ready task and its step.",
               "Next: t3_project_lead.py dispatch or closeout, as task verified or a due line "
               "names."],
    "closeout": ["--kind closeout, unless a due line names a planned one.",
                 # task add refuses a close-out task for a batch that is not done (#644), and while a worker of the
                 # batch has a settle due, so that the cleanup line lists the batch's worktrees (#820).
                 "The script refuses it until each task of the batch is verified or cancelled, and while a settle "
                 "of the batch is due.",
                 # The close-out brief has the project line, and the lead triages no issue of another
                 # project (#666).
                 # The close-out brief has no budget (#719).
                 "From t3_project_lead.py brief, use only the line about hook blocks and the project line.",
                 "An issue that the retrospective files in another project's tracker belongs to that project: "
                 "name its link, and do not triage it or count it as a decision.",
                 f"Write: {NO_GTD_CAPTURE} and the close-out rule below, copied exactly.",
                 CLEANUP_RULE,
                 "Run only the Navigation retrospective of matt-automode, once, in place of the "
                 "leader of these runs:",
                 '"Pass each worktree path to retro_sessions.py with --worktree." and the cleanup line below, '
                 "copied exactly,",
                 "with this thread's link and the worker links, worktree paths, and merged PRs below.",
                 "List the lead thread's tool calls other than T3, GitHub, and GTD tools and "
                 "t3_project_lead.py.",
                 "When it reports, run task verified <name> --decisions <N> --no-pr --result '<result>' as verify says. "
                 "The batch's verified tasks are then closed out.",
                 # The lead settles the workers before the close-out (#820): a settled thread stays readable, and
                 # its session logs stay on disk for retro_sessions.py --worktree.
                 "First unpin and settle each worker that due settle lists with t3_thread_organize, and run task "
                 "settled <name>...; never reuse one. When T3 refuses a settle, give it to the user with "
                 "wait --settles <name>. A settled thread stays readable, and its session logs stay on disk.",
                 "Settle the close-out worker when a due line lists it."],
    "pr": ["Run task pr <name> <number> for each new PR and task merged <name> <number> [<commit>] after each merge.",
           # A worker that T3 Code moved to another model can report that its PR waits on checks: the lead
           # then flags it, where the lines above tell it to verify or resume the worker (#999).
           PR_WAIT_LEAD + " A worker with a run whose executedModel is set and differs from model is flagged: "
           "run flag for it, and do not verify or resume it.",
           # The open PRs of one package merge one at a time, so the others do not rebase (#660).
           "Run task pr with --package <name> for a PR that raises a package version, such as a plugin's; "
           "then resume only the worker that the merge-order due line tells you to resume. The others do "
           "not rebase until their turn."],
    "ask": [# Each decision for the user is on the waiting list, and nowhere else (#567).
            # A step that leaves the project is no decision for the user (#666).
            "Add each new decision that only the user can make, such as an approval, access, a triage, or a "
            "step that cannot be undone: wait <text> [--link URL] [--recommend TEXT]. "
            "For work reported or filed in another project, give its link in one line.",
            # A lead added a waiting item that asked the user to accept the model of a flagged panelist (#999).
            "Add no waiting item for that work or a child thread that was flagged or ran on another model, "
            "including an omitted panelist.",
            "Qualifying small fixes, compute jobs that need no yes, and capacity and duplicate checks need no "
            "decision, waiting item or GTD capture.",
            # A direct-only step of a worker waits in the worker's thread (#611, #728).
            "For a direct-only step of a worker, run wait <text> --answer-in <worker link>, as "
            "t3_project_lead.py answer says.",
            "The discovery list is not a waiting item. Write no other list of decisions for the user.",
            "When your instructions ask for agent captures, keep one for each waiting item."],
    "report": ["Check running and pr-open tasks with t3_thread_list and includeSubagents.",
               "Run each event's step: t3_project_lead.py verify for a finished worker, flag for a failed "
               "worker or a run whose executedModel differs from model, answer for a question, pr for a PR event, "
               "and t3_project_lead.py ask for a user decision.",
               "End the turn with the exact status line and Dashboard link.",
               "Show limit questions as answer says.",
               "Answer user questions before that line. Do not repeat the waiting list.",
               # The two labels keep the blocked tasks apart from the waiting items (#1149).
               '"Blocked on you" counts blocked tasks; "decisions for you", waiting items.',
               "Run report again after any change.",
               "In Antigravity, run report --record once before sending.",
               "If a step says Dashboard sync failed, report only the error. Pause lead actions until start succeeds.",
               "Report allowance errors once per turn before the status line. Add no item.",
               # A lead named a wrong cause for the time of a task (#723).
               "When you say where the time of a task went, cite the times that show and task verified print, "
               "or the worker's report.",
               "Run done <number> when the user decides an item.",
               # Only the user settles the lead thread (#645).
               "Run finish only when the user asks you to delete the lead state. Leave this thread open: only "
               "the user settles or archives the lead thread.",
               "Next: after a wake or a user message, t3_project_lead.py start.",
               # A marked wait keeps the task of a worker open, so a job that runs for hours wakes the lead once.
               "A worker's task end wakes you. Promise or request no signal during its run, such as a job's end, and "
               "no message between workers."],
}
# Lines that tell the lead to do a worker's task itself (#520). No step may print them.
FORBIDDEN_LINES = ("Fix a small non-scientific finding yourself",
                   "You may fix a small non-scientific finding yourself",
                   "Check a non-scientific result against its criteria on the artifact")
# Text that no step may print after #530: the lead state replaced lead.md, and a
# brief names no time limit.
RETIRED_TEXT = ("lead.md", "time limit", "in minutes", "At either limit",
                # init no longer waits for the approved outcome (#545).
                "init <slug>, once, after the user approves the outcome",
                "After the user approves the outcome, run",
                # No step asks the user to approve an outcome (#545).
                "approved outcome",
                # The lead lists the open work and asks the user no question (#545).
                "one to three outcomes", "Choose an outcome", "Propose its outcomes",
                # The include rule of #545 and the sections-only rule of #604 (#638), and the lead sets
                # no labels (#604).
                "with an include", 'only with sections ["checks"]', "Set triage labels", "and you set them",
                # A step that leaves the project is no decision for the user (#666).
                "leaves the project",
                # No step is banned from an approval relay, and the lead passes on any answer (#727).
                "protected step", "Never pass on", "counts only in the worker's thread",
                "pass on to a worker only", "must type in a worker's thread", "does not reach the worker")
# Text of the round limit, which stopped a worker in a long grill (#719). No step, skill copy, or glossary
# entry of a brief may have it.
ROUND_LIMIT_TEXT = ("round limit", "at the limit", "budget")
# Text that tells the lead to read issue or PR text (#545). No step may print it.
TEXT_READS = ("read_issue", "PR, issue, and CI state", "include body", "include comments", "include threads",
              "include diff", "issue body", "PR body", "read the issue", "read the PR")
# Text that makes a task wait for its batch or for a free worker (#493). No step and no skill copy
# may have it.
BATCH_WAIT_TEXT = ("start together", "slot", "worker limit", "wave")


# A settle (#645) or an archive (#659) of the lead thread, which only the user does.
SELF_SETTLE = re.compile(r"\b(?:settle|archive)(?: or (?:settle|archive))? "
                         r"(?:this|the lead|a lead|your|your own|its own) thread\b", re.IGNORECASE)


def string_constants(path: Path) -> list[str]:
    """Return the string constants of a Python file, also the literal parts of its f-strings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def lead_modules() -> list[Path]:
    """Return the modules of the step script in dev_skills_lib/lead, which hold the output of most commands."""
    return sorted((SCRIPT.parent / "dev_skills_lib" / "lead").glob("*.py"))


def words(text: str) -> str:
    """Return the text on one line, so that line wrapping does not change a match."""
    return " ".join(text.split())


def assert_word_limit(test: unittest.TestCase, name: str, text: str, limit: int) -> None:
    """Fail when the text has more words than the limit, with the name of the text, its count, and the limit."""
    count = len(text.split())
    test.assertLessEqual(count, limit, f"{name} has {count} words; the limit is {limit}")


def run(*args: str) -> subprocess.CompletedProcess[str]:
    # A T3 folder without a settings file: dispatch and flag start no codex app-server with a user's login (#694).
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=NO_STATE.name, env=dict(os.environ, HOME=NO_STATE.name, T3CODE_HOME=NO_STATE.name),
                          check=False)


@functools.lru_cache(maxsize=None)
def step(name: str) -> str:
    result = run(name)
    if result.returncode:
        raise AssertionError(f"{name} exited {result.returncode}: {result.stderr}")
    return result.stdout


def next_line(name: str) -> str:
    """Return the text from the step's last "Next:" to its end, on one line. The step text ends at the first
    empty line; the lines after it, such as the tiers lines of dispatch and flag (#682), name no next step."""
    text = step(name).split("\n\n")[0]
    return words(text[text.rfind("Next:"):])


def references(name: str) -> set[str]:
    """Return the steps that a step names: after t3_project_lead.py, and each step word in Next."""
    named = set(re.findall(r"t3_project_lead\.py (\w+)", step(name)))
    named |= {word for word in re.findall(r"\w+", next_line(name)) if word in STEPS}
    unknown = named - set(STEPS)
    if unknown:
        raise AssertionError(f"{name} names unknown steps {sorted(unknown)}")
    return named


def split_skill(host: str) -> tuple[dict[str, str], str]:
    path = PLUGIN_ROOT / host / "t3-project-lead" / "SKILL.md"
    _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = {}
    for line in header.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields[key.strip()] = value.strip().strip('"')
    return fields, body


def shared_text(host: str) -> str:
    """Return a copy's body on one line, with the plugin-root path written as in the Codex copy."""
    text = words(split_skill(host)[1])
    return text.replace("${CLAUDE_PLUGIN_ROOT}", "<plugin-root>").replace(f" {PLUGIN_ROOT_LINE}", "")


class SkillCopyTests(unittest.TestCase):
    def test_each_copy_has_the_frontmatter_of_its_host(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                fields, _ = split_skill(host)
                self.assertEqual(set(fields), FIELDS[host])
                self.assertEqual(fields["name"], "t3-project-lead")
                self.assertEqual(fields["description"], DESCRIPTION)
                if "disable-model-invocation" in fields:
                    self.assertEqual(fields["disable-model-invocation"], "true")

    def test_codex_copy_is_user_invoked(self) -> None:
        path = PLUGIN_ROOT / "codex-skills" / "t3-project-lead" / "agents" / "openai.yaml"
        text = path.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^policy:\n  allow_implicit_invocation: false$")
        self.assertIn("$dev-skills:t3-project-lead", text)

    def test_each_copy_and_the_glossary_state_the_project_rule(self) -> None:
        # A lead works only in its own project (#666).
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn(PROJECT_RULE, words(split_skill(host)[1]))
        glossary = (PLUGIN_ROOT.parent / "GLOSSARY.md").read_text(encoding="utf-8")
        self.assertIn(GLOSSARY_RULE, words(glossary))

    def test_skill_starts_the_script_and_stays_short(self) -> None:
        _, body = split_skill("skills")
        self.assertIn('python3 "${CLAUDE_PLUGIN_ROOT}/scripts/t3_project_lead.py" start', body)
        assert_word_limit(self, "the skill body", body, BODY_WORD_LIMIT)

    def test_skill_runs_start_at_the_start_of_every_turn(self) -> None:
        self.assertIn("At the start of every turn, after a wake or a user message, run `start` "
                      "again.", shared_text("skills"))

    def test_skill_names_the_lead_actions_and_the_hook(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                # Only the owner's start, init, and takeover record a session, and unmark removes a
                # record of another thread (#612).
                self.assertIn("Do only the lead actions that `start` lists, and give every other "
                              "task to a worker, even a small one. Running `init` or `takeover`, or "
                              "`start` in the thread that owns the lead state, records this session as "
                              "the lead: a dev-skills hook then blocks your other shell commands, file "
                              "reads, and file edits. When the hook blocks the work of a thread that is "
                              "not the lead, such as a worker, run `unmark` in that thread: it removes "
                              "the session's record and changes no lead state.", shared_text(host))

    def test_each_copy_states_the_report_and_full_output_rules(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                text = shared_text(host)
                self.assertIn(SKILL_REPORT_RULE, text)
                self.assertIn(SKILL_FAILURE_RULE, text)
                self.assertNotIn('End with the exact "Waiting on you" list', text)
                self.assertIn(f"Follow what it prints. Each step names the next one. {SKILL_OUTPUT_RULE} 3.", text)

    def test_skill_names_start_steps(self) -> None:
        # start prints the fixed lead steps once in each thread (#603), and the lead state keeps the step in
        # progress.
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("After a context summary, run `start --steps`: it prints the lead steps and the step "
                              "in progress again. Read and change the lead state only with the script's commands. "
                              "The dashboard is for the user: never open, read, parse, or edit it.",
                              shared_text(host))

    def test_skill_keeps_the_lead_thread_until_finish(self) -> None:
        # With worktreeOnDelete, T3 removes a thread's worktree, and the lead state, with the thread (#544).
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("Delete the lead thread only after `finish`.", shared_text(host))
                self.assertIn("Run `finish` only when the user asks you to delete the lead state",
                              shared_text(host))

    def test_skill_leaves_the_lead_thread_to_the_user(self) -> None:
        # Only the user settles or archives the lead thread (#645, #659).
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("Never settle or archive the lead thread, also after `finish`: only the user does.",
                              shared_text(host))

    def test_skill_tries_the_t3_fallback_before_it_stops(self) -> None:
        self.assertIn("When `delegate_task` is not a declared tool, call it the way T3's "
                      "instructions say, such as through a deferred-tool search. Do not use a "
                      "terminal fallback: the hook blocks it. When the call still fails, say that "
                      "this skill needs T3 Code, and stop.",
                      shared_text("skills"))


class StepTests(unittest.TestCase):
    def test_start_prints_the_lead_role(self) -> None:
        # The report form comes second, on one line, so that a cut output keeps it (#707).
        path, form, role = step("start").splitlines()[:3]
        self.assertEqual(path, f'Steps: "{SCRIPT}"')
        self.assertIn("end each turn with the exact status line and Dashboard link from report.", form)
        self.assertIn("report only the error and pause until repair.", form)
        self.assertIn(SKILL_OUTPUT_RULE, form)
        self.assertEqual(role, "Do only these lead actions yourself:")

    def test_report_uses_the_generated_status_and_skips_the_old_sections(self) -> None:
        text = words(step("report"))
        self.assertIn("Run report again after any change.", text)
        self.assertIn('"new" includes waiting items added or changed since the last accepted report', text)
        for old in ("Running:", "Done (verified):", "Decided:", "Waiting on you", "Type in that thread"):
            with self.subTest(section=old):
                self.assertNotIn(old, text)

    def test_start_lists_the_lead_actions_before_its_other_text(self) -> None:
        text = words(step("start"))
        positions = [text.find(action) for action in LEAD_ACTIONS]
        self.assertNotIn(-1, positions, [a for a, p in zip(LEAD_ACTIONS, positions) if p < 0])
        self.assertEqual(positions, sorted(positions))
        self.assertLess(positions[-1], text.find("Give every other task"))
        self.assertLess(text.find("Give every other task"), text.find("Read the last message"))

    def test_start_defines_each_code_in_plain_words_before_a_question_uses_it(self) -> None:
        self.assertIn(PLAIN_WORDS_RULE, words(step("start")))

    def test_no_step_names_lead_md_or_a_time_limit(self) -> None:
        for name in STEPS:
            for retired in RETIRED_TEXT:
                with self.subTest(step=name, text=retired):
                    self.assertNotIn(retired, words(step(name)))

    def test_no_step_skill_copy_or_glossary_brief_sets_a_round_limit(self) -> None:
        texts = {f"step {name}": words(step(name)) for name in STEPS}
        texts |= {f"copy {host}": words(split_skill(host)[1]) for host in HOSTS}
        glossary = (PLUGIN_ROOT.parent / "GLOSSARY.md").read_text(encoding="utf-8")
        entry = re.search(r"(?ms)^\*\*Brief\*\*:\n(.*?)\n\n", glossary)
        self.assertIsNotNone(entry, "GLOSSARY.md has no entry **Brief**:")
        texts["glossary Brief"] = words(entry.group(1))
        for where, text in texts.items():
            for term in ROUND_LIMIT_TEXT:
                with self.subTest(where=where, text=term):
                    self.assertNotRegex(text.lower(), rf"\b{term}\b")

    def test_no_step_or_skill_copy_waits_for_a_batch_or_a_free_worker(self) -> None:
        texts = {f"step {name}": words(step(name)) for name in STEPS}
        texts |= {f"copy {host}": words(split_skill(host)[1]) for host in HOSTS}
        for where, text in texts.items():
            for term in BATCH_WAIT_TEXT:
                with self.subTest(where=where, text=term):
                    self.assertNotIn(term, text.lower())

    def test_start_without_a_lead_state_tells_how_to_create_one(self) -> None:
        # A new lead runs init at once, then the discovery task, and asks the user only with its
        # proposals (#545).
        text = words(step("start"))
        self.assertIn("No lead state in ", text)
        self.assertIn(f'. On this first start, run: python3 "{SCRIPT}" init '
                      "<slug>, with a slug that names the project or repository. Then, unless the user named "
                      "the work, start the discovery task as t3_project_lead.py discover says, and come to "
                      "the user only with its list of open work of this project.", text)

    def test_discover_prints_a_short_discovery_brief_after_its_text(self) -> None:
        text, brief = step("discover").split("\n\n", 1)
        self.assertTrue(brief.startswith('Discovery brief:\n"'), brief)
        self.assertIn("the discovery brief below, copied exactly", words(text))
        assert_word_limit(self, "the discovery brief", brief, DISCOVERY_BRIEF_WORD_LIMIT)

    def test_no_step_tells_the_lead_to_read_issue_or_pr_text(self) -> None:
        for name in STEPS:
            text = words(step(name)).replace(READING_RULE, "")
            for phrase in TEXT_READS:
                with self.subTest(step=name, text=phrase):
                    self.assertNotIn(phrase, text)

    def test_no_step_tells_the_lead_to_do_a_worker_task(self) -> None:
        for name in STEPS:
            for line in FORBIDDEN_LINES:
                with self.subTest(step=name, line=line):
                    self.assertNotIn(line, words(step(name)))

    def test_no_text_tells_the_lead_to_settle_its_own_thread(self) -> None:
        # A lead settled its own thread because finish and report told it to (#645). Only the user
        # settles the lead thread, so a settle of it may appear only after "never". The string constants
        # of the two scripts and of the modules of the step script hold the output of each command and of the hook.
        texts = {f"step {name}": words(step(name)) for name in STEPS}
        texts |= {f"copy {host}": words(split_skill(host)[1]) for host in HOSTS}
        modules = lead_modules()
        self.assertTrue(modules, "no module in dev_skills_lib/lead")
        for script in (SCRIPT, SCRIPT.with_name("t3_project_lead_hook.py"), *modules):
            texts[str(script.relative_to(SCRIPT.parent))] = words(" ".join(string_constants(script)))
        for where, text in texts.items():
            for match in SELF_SETTLE.finditer(text):
                with self.subTest(where=where, text=match.group()):
                    self.assertTrue(text[:match.start()].lower().endswith("never "), text[:match.end()])
        self.assertNotIn("settle this thread", " ".join(texts.values()).lower())

    def test_closeout_runs_the_retrospective_before_cleanup(self) -> None:
        text = words(step("closeout"))
        self.assertLess(text.find("Run only the Navigation retrospective"), text.find("the cleanup line below"))
        self.assertLess(text.find("the cleanup line below"), text.find("When it reports, run task verified"))

    def test_closeout_settles_the_workers_before_the_close_out_task(self) -> None:
        # The close-out removes the worktrees of settled tasks only (#820), so the settles come first.
        text = words(step("closeout"))
        settle = text.find("First unpin and settle each worker that due settle lists")
        self.assertNotEqual(settle, -1)
        self.assertLess(settle, text.find("task add <name> <title> --batch N --kind closeout"))
        self.assertNotIn("Unpin and settle each worker that a due line lists", text)

    def test_the_script_offers_exactly_the_steps_and_state_commands(self) -> None:
        choices = re.search(r"choose from (.*)\)", run("merge").stderr)
        self.assertIsNotNone(choices)
        self.assertEqual(tuple(choice.strip(" '") for choice in choices.group(1).split(",")),
                         STEPS + STATE_COMMANDS)

    def test_start_prints_the_versions_of_its_installed_copy(self) -> None:
        # A lead ran an installed copy older than its marketplace clone, and no session showed it (#576).
        def expected(root: Path) -> str:
            versions = ", ".join(
                f"{host} {json.loads((root / folder / 'plugin.json').read_text(encoding='utf-8'))['version']}"
                for host, folder in (("Claude Code", ".claude-plugin"), ("Codex", ".codex-plugin"),
                                     ("Antigravity", ".antigravity-plugin")))
            return f"Installed copy: dev-skills {versions}."

        text = step("start")
        self.assertEqual(text.split("\n\n", 2)[1].splitlines()[0], expected(PLUGIN_ROOT))
        for name in STEPS:
            if name != "start":
                with self.subTest(step=name):
                    self.assertNotIn("Installed copy:", step(name))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "dev-skills" / "0.9.1"
            (root / "scripts").mkdir(parents=True)
            # An installed copy includes the library, planning_folder.py and the shared steps.
            for script in (SCRIPT, SCRIPT.with_name("planning_folder.py")):
                (root / "scripts" / script.name).write_bytes(script.read_bytes())
            shutil.copytree(SCRIPT.with_name("dev_skills_lib"), root / "scripts" / "dev_skills_lib",
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copytree(STEP_FILE.parent, root / "references")
            for index, folder in enumerate((".claude-plugin", ".codex-plugin", ".antigravity-plugin")):
                (root / folder).mkdir()
                (root / folder / "plugin.json").write_text(json.dumps({"version": f"0.{index}.1"}),
                                                           encoding="utf-8")
            result = subprocess.run([sys.executable, str(root / "scripts" / SCRIPT.name), "start"],
                                    capture_output=True, text=True, cwd=NO_STATE.name, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("\n\nInstalled copy: dev-skills Claude Code 0.0.1, Codex 0.1.1, Antigravity 0.2.1.\n",
                          result.stdout)
            (root / ".codex-plugin" / "plugin.json").unlink()
            result = subprocess.run([sys.executable, str(root / "scripts" / SCRIPT.name), "start"],
                                    capture_output=True, text=True, cwd=NO_STATE.name, check=False)
            self.assertIn("Codex unknown, Antigravity 0.2.1.", result.stdout)

    def test_each_step_starts_with_the_script_path(self) -> None:
        for name in STEPS:
            with self.subTest(step=name):
                self.assertEqual(step(name).splitlines()[0], f'Steps: "{SCRIPT}"')

    def test_the_lead_copies_recommended_lines_and_plans_triage(self) -> None:
        # A worker's decision reached the user as "1 decision", and issues that workers filed got no task (#800).
        lines = {
            # The lead copies the worker's Recommended lines, and still restates no question (#554).
            "answer": ["In this turn, run wait --task <name> --decisions <N>, with --recommend '<line>' for each "
                       'line "Recommended: ..." of the worker, copied word for word, unless the task is '
                       "scientific."],
            # The worker of a scientific task keeps the scientific detail.
            "verify": ["or 0. Add --recommend '<line>' for each line \"Recommended: ...\" of those decisions, "
                       "copied word for word, unless the task is scientific. The script adds them as one waiting "
                       "item."],
            "ask": ["such as an approval, access, a triage, or a step that cannot be undone:"],
            "report": ["Name no detail of a worker's decisions except its Recommended lines."],
            "closeout": ["When the close-out files issues in this project after the user's yes, plan one read-only "
                         "triage task for them, with --issue for each."],
        }
        for name, required in lines.items():
            for line in required:
                with self.subTest(step=name, line=line):
                    self.assertIn(line, words(step(name)))
        self.assertNotIn("Name no detail of a worker's decisions.", words(step("report")))

    def test_the_lead_records_user_rules_and_the_branch_of_each_worker(self) -> None:
        # A lead kept the user's rule of an install after each merge only as a decision, and missed it for 11 h
        # (#786). start finds the PRs of a task by its branch (#794).
        lines = {
            "start": ["Record each user rule, a rule that the user gives for all later work, such as an install "
                      "after each merge, with rule add <text> --when <step>: the script shows it at that step."],
            "plan": ["rule add <text> --when <step>|task-start|task-merged; rule drop <id>."],
            "dispatch": ["--branch names the worker's branch, so that start finds its PRs."],
        }
        for name, required in lines.items():
            for line in required:
                with self.subTest(step=name, line=line):
                    self.assertIn(line, words(step(name)))

    def test_each_step_keeps_its_required_lines(self) -> None:
        for name, lines in REQUIRED.items():
            for line in lines:
                with self.subTest(step=name, line=line):
                    self.assertIn(line, words(step(name)))

    def test_the_close_out_brief_does_not_ask_before_each_deletion(self) -> None:
        # The close-out brief copied the worker's ask line, and the close-out asked before it deleted 34 merged
        # items (#639).
        text = words(step("closeout"))
        self.assertIn(CLEANUP_RULE, text)
        assert_word_limit(self, "the close-out rule", CLEANUP_RULE, CLOSEOUT_RULE_WORD_LIMIT)
        for line in ("Ask also before you delete outside your worktree", 'the line "Ask the user your questions',
                     # R1-14 of #819: a close-out removes nothing that the cleanup plan keeps.
                     "delete without asking", "also of this batch's verified tasks"):
            with self.subTest(line=line):
                self.assertNotIn(line, text)

    def test_a_shared_rule_is_in_the_one_step_that_applies_it(self) -> None:
        # The steps file has a word limit, so a second copy of a rule takes the room of another rule. plan and
        # verify send the lead to dispatch, and dispatch sends it to brief. A panel session once asked the user to
        # accept the model of a flagged panelist (#999).
        for rule, home in ((START_RULE, "dispatch"),
                           ("Omit failed or flagged panelists without asking. Report with two or more answers.",
                            "brief")):
            with self.subTest(rule=rule):
                self.assertEqual([name for name in STEPS if rule in words(step(name))], [home])
        for name in ("plan", "verify"):
            with self.subTest(step=name):
                self.assertIn("t3_project_lead.py dispatch", next_line(name))
        self.assertIn("Follow t3_project_lead.py brief.", words(step("dispatch")))

    def test_each_step_is_short(self) -> None:
        # The step text ends at the first empty line; the lead state view follows it.
        for name in STEPS:
            with self.subTest(step=name):
                limit = BRIEF_WORD_LIMIT if name == "brief" else STEP_WORD_LIMIT
                assert_word_limit(self, f"the {name} step", step(name).split("\n\n")[0], limit)

    def test_each_step_ends_with_real_next_steps(self) -> None:
        for name in STEPS:
            with self.subTest(step=name):
                self.assertRegex(next_line(name), r"^Next: .*\bt3_project_lead\.py \w+")
                references(name)

    def test_every_step_can_be_reached_from_start(self) -> None:
        reached, queue = {"start"}, ["start"]
        while queue:
            for name in references(queue.pop()) - reached:
                reached.add(name)
                queue.append(name)
        self.assertEqual(reached, set(STEPS))

    def test_flag_retries_on_the_claude_fallback_model(self) -> None:
        fallback = ALLOWED_MODELS["claude"]["fallback"]
        self.assertIn(f"then {fallback} on a Claude Code instance", words(step("flag")))
        # task flag names the same model, a constant of the step script or its modules, in the Sonnet step of the
        # flag route (#756).
        self.assertIn(fallback, [text for path in (SCRIPT, *lead_modules()) for text in string_constants(path)])
        for name in STEPS:
            with self.subTest(step=name):
                self.assertLessEqual(set(MODEL_ID.findall(step(name))), {fallback})

    def test_worker_lines_match_matt_automode(self) -> None:
        brief = words(step("brief"))
        self.assertIn('Line 2: "A leader runs the retrospective for this run. Do not run repo-cleanup."', brief)
        self.assertIn('"When the user approves the design here, continue in this thread with the '
                      'matt-automode skill of dev-skills."', brief)
        self.assertIn("Run only the Navigation retrospective of matt-automode", words(step("closeout")))
        self.assertNotIn("focused check", brief)
        # The phase rules of matt-automode are one file for the three hosts (#773).
        text = (PLUGIN_ROOT / "references" / "matt-automode-rules.md").read_text(encoding="utf-8")
        self.assertIn("When the task says that a leader runs the retrospective for this run", words(text))
        # Line 2 of the brief skips repo-cleanup; phase 7 still closes the issues.
        self.assertIn('When the task says "Do not run repo-cleanup", skip only its Git cleanup', words(text))
        self.assertRegex(text, r"(?m)^### Navigation retrospective$")
        # The worker brief and matt-automode ask for the approvals of a task at once (#635), and an
        # approval covers only the actions and runs that it names.
        self.assertIn(f"{WORKER_APPROVALS} {APPROVAL_SCOPE}", words(text))

    def test_the_closeout_names_the_rules_command_of_the_retrospective(self) -> None:
        # The close-out worker runs only the retrospective, without an automode run, so the step names the
        # command that prints its phase rules by its absolute path (#773).
        text = words(step("closeout"))
        self.assertNotIn("line 1 for matt-automode", text)
        self.assertIn("Do not load the matt-automode skill or run init.", text)
        match = re.search(r'Read the rules with python3 (.+?) rules retro\."', text)
        self.assertIsNotNone(match)
        (path,) = shlex.split(match.group(1))
        self.assertEqual(Path(path), PLUGIN_ROOT / "scripts" / "matt_automode.py")
        result = subprocess.run([sys.executable, path, "rules", "retro"], capture_output=True, text=True,
                                check=False, cwd=tempfile.gettempdir())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("### Navigation retrospective", result.stdout)

    def test_the_relay_script_that_the_brief_names_runs(self) -> None:
        # The brief and the close-out rule name the approval relay script by its absolute path, and its --help
        # gives the worker the procedure (#693).
        for name in ("brief", "closeout"):
            with self.subTest(step=name):
                match = re.search(r"relay counts when python3 (.+?) accepts it\.", words(step(name)))
                self.assertIsNotNone(match)
                (path,) = shlex.split(match.group(1))
                self.assertTrue(Path(path).is_absolute(), path)
                self.assertTrue(Path(path).is_file(), path)
        result = subprocess.run([sys.executable, path, "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Approval relay", result.stdout)

    def test_the_answer_step_and_adr_0014_give_the_relay_form_of_the_script(self) -> None:
        # The lead sends the form that the worker's script reads, one field on each line, and ADR 0014 records it
        # (#693, #727).
        result = subprocess.run([sys.executable, str(RELAY_SCRIPT), "--help"], capture_output=True, text=True,
                                check=False)
        form = [line.strip() for line in result.stdout.split("Relay form, one field on each line:", 1)[1].split("\n")
                if line.strip()]
        self.assertEqual(form[0], "Approval relay")
        for name, text in (("the answer step", step("answer")), ("ADR 0014", RELAY_ADR.read_text(encoding="utf-8"))):
            with self.subTest(text=name):
                lines = [line.strip() for line in text.splitlines()]
                self.assertTrue(form[0] in lines, f"{name} has no line {form[0]!r}")
                start = lines.index(form[0])
                self.assertEqual(lines[start:start + len(form)], form)

    def test_the_answer_step_says_where_the_question_is_and_how_to_read_the_form(self) -> None:
        # The check looks for the question in the thread of the user's message, so a relay of an answer that the
        # user gives in the lead thread to a worker's question has no question line, unless the lead showed the
        # question there, as it does for a limit approval (#1185). The lead reads the form of
        # the copy that a worker's check runs with --help (#743).
        text = words(step("answer"))
        self.assertIn("question: <itemId of the message that the user answered, in the thread of the user's "
                      "message>; optional", text)
        self.assertIn("A limit approval needs question: cite its last copy. Omit question and number when the "
                      "question is only in another thread.", text)
        match = re.search(r"python3 (\S+) --help prints this form\.", text)
        self.assertIsNotNone(match, text)
        (path,) = shlex.split(match.group(1))
        self.assertEqual(Path(path), RELAY_SCRIPT)

    def test_the_brief_names_no_question_tool_for_the_worker(self) -> None:
        # Workers asked with the question tool, 28 and 16 calls, and the user did not want it (#607).
        brief = words(step("brief"))
        self.assertNotIn("AskUserQuestion", brief)
        self.assertNotIn("host's question tool", brief)

    def test_an_unknown_step_fails(self) -> None:
        result = run("merge")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("invalid choice", result.stderr)


class CloseoutPathTests(unittest.TestCase):
    """The close-out lines name each worker's worktree for retro_sessions.py --worktree (#556)."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # A folder outside every Git work tree holds the lead state.
        self.folder = Path(temp.name).resolve()
        self.env = dict(os.environ, T3CODE_THREAD_ID="thread-lead", GIT_CEILING_DIRECTORIES=str(self.folder.parent),
                        T3CODE_CLI_PATH=str(self.folder / "no-t3"))

    def lead(self, *args: str) -> str:
        result = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                                cwd=self.folder, env=self.env, check=False)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout

    def batch_lines(self) -> list[str]:
        lines = self.lead("closeout").splitlines()
        return lines[lines.index("Batch 1:"):]

    def test_closeout_names_each_worktree_also_of_a_replaced_worker(self) -> None:
        self.lead("init", "demo")
        for name in ("a", "b"):
            self.lead("task", "add", name, f"Task {name}")
        self.lead("task", "start", "a", "t3-thread://v2/env/a", "--worktree", "/wt/t3-a")
        self.lead("task", "start", "b", "t3-thread://v2/env/b1", "--worktree", "/wt/t3 b1")
        # The flag step replaces b's worker; the path of the replaced worker stays (#556).
        self.lead("task", "worker", "b", "t3-thread://v2/env/b2", "--worktree", "/wt/t3-b2")
        for name, number in (("a", "5"), ("b", "6")):
            self.lead("task", "pr", name, number)
            self.lead("task", "merged", name, number, "abcdef1")
        self.lead("task", "verified", "a", "b", "--decisions", "0",
                  "--result", "Merged #5", "--result", "Merged #6")
        lines = self.batch_lines()
        self.assertEqual(lines[:4], ["Batch 1:", "Workers: t3-thread://v2/env/a t3-thread://v2/env/b2",
                                     "Worktrees: /wt/t3-a '/wt/t3 b1' /wt/t3-b2", "Merged PRs in merge order: #5, #6"])
        # The close-out worker's own worktree is not in its brief. The lead settles the workers first (#820).
        self.lead("task", "settled", "a", "b")
        self.lead("task", "add", "close-1", "Task close-1", "--kind", "closeout")
        self.lead("task", "start", "close-1", "t3-thread://v2/env/c", "--worktree", "/wt/t3-c")
        closeout = self.lead("closeout")
        self.assertNotIn("/wt/t3-c", closeout)
        # Outside every Git work tree, Git lists no worktree, and the cleanup line names none: an empty list only
        # keeps more worktrees.
        self.assertRegex(" ".join(closeout.split()), r"Git cannot list the worktrees \(.+\), so the cleanup line "
                                                     r"names no ended worktree\. Cleanup line: \"After the "
                                                     r"retrospective, .* Run repo-cleanup\.\"$")

    def test_a_state_without_worktree_paths_still_prints_its_close_out(self) -> None:
        self.lead("init", "demo")
        self.lead("task", "add", "a", "Task a")
        self.lead("task", "start", "a", "t3-thread://v2/env/a", "--worktree", "/wt/t3-a")
        self.lead("task", "pr", "a", "5")
        self.lead("task", "merged", "a", "5", "abcdef1")
        self.lead("task", "verified", "a", "--decisions", "0", "--result", "Merged #5")
        # A lead state from before #556 has no "worktrees" field.
        (state_file,) = self.folder.glob(".scratch/*-lead-demo/state.json")
        state = json.loads(state_file.read_text(encoding="utf-8"))
        for task in state["tasks"]:
            del task["worktrees"]
        state_file.write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(self.batch_lines()[:4], ["Batch 1:", "Workers: t3-thread://v2/env/a",
                                                  "Worktrees: (none recorded)", "Merged PRs in merge order: #5"])
        self.assertIn("Lead state: demo", self.lead("start"))


class StepFileTests(unittest.TestCase):
    """State commands and hook imports work without the step file."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        # An installed copy with no references folder; a test adds the step file when it needs one.
        shutil.copytree(SCRIPT.parent, self.root / "plugin" / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        self.script = self.root / "plugin" / "scripts" / SCRIPT.name
        self.step_file = self.root / "plugin" / "references" / STEP_FILE.name
        # A folder outside every Git work tree holds the lead state.
        self.folder = self.root / "lead"
        self.folder.mkdir()
        self.env = dict(os.environ, HOME=str(self.root), T3CODE_HOME=str(self.root), T3CODE_THREAD_ID="thread-lead",
                        GIT_CEILING_DIRECTORIES=str(self.root))

    def run_copy(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, *args], capture_output=True, text=True, cwd=cwd or self.folder,
                              env=self.env, check=False)

    def assert_each_step_fails(self, start: str, problem: str) -> None:
        """Each step exits 1 with no output and one error line: the start, the path of the step file, the problem."""
        for name in STEPS:
            with self.subTest(step=name, problem=problem):
                result = self.run_copy(str(self.script), name)
                self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
                self.assertTrue(result.stderr.startswith(f"t3_project_lead: {start} {self.step_file}"),
                                result.stderr)
                self.assertIn(problem, result.stderr)

    def test_the_step_file_has_one_part_for_each_step_and_brief(self) -> None:
        headings = [line[3:] for line in STEP_FILE.read_text(encoding="utf-8").splitlines() if line.startswith("## ")]
        self.assertEqual(headings, list(STEPS + BRIEF_PARTS))

    def test_read_steps_returns_each_markdown_part_unchanged(self) -> None:
        probe = "import json, t3_project_lead; print(json.dumps(t3_project_lead.read_steps()))"
        result = self.run_copy("-c", probe, cwd=SCRIPT.parent)
        self.assertEqual(result.returncode, 0, result.stderr)
        parts = json.loads(result.stdout)
        self.assertCountEqual(parts, STEPS + BRIEF_PARTS)
        text = STEP_FILE.read_text(encoding="utf-8")
        for section in re.split(r"^## ", text, flags=re.MULTILINE)[1:]:
            name, body = section.split("\n", 1)
            with self.subTest(part=name):
                self.assertEqual(parts[name], body.strip("\n"))

    def test_step_commands_need_the_file_but_state_commands_and_imports_do_not(self) -> None:
        self.assert_each_step_fails("cannot read the lead steps", "No such file or directory")
        for args in (("init", "demo"), ("task", "add", "a", "Task a"), ("show",), ("waiting",)):
            with self.subTest(command=args):
                result = self.run_copy(str(self.script), *args)
                self.assertEqual(result.returncode, 0, result.stderr)
        # The hook gate imports the script and reads the lead threads; it opens no file in the references folder.
        probe = ("import sys\nopened = []\n"
                 "sys.addaudithook(lambda event, args: opened.append(str(args[0])) if event == 'open' else None)\n"
                 "import t3_project_lead_hook\n"
                 "print(*sorted(t3_project_lead_hook.lead_threads(sys.argv[2])))\n"
                 "print(*(path for path in opened if path.startswith(sys.argv[1])))")
        result = self.run_copy("-c", probe, str(self.step_file.parent), str(self.folder), cwd=self.script.parent)
        self.assertEqual((result.returncode, result.stdout), (0, "thread-lead\n\n"), result.stderr)
        shutil.copytree(STEP_FILE.parent, self.step_file.parent)
        self.assertEqual(self.run_copy(str(self.script), "discover").returncode, 0)

    def test_a_step_file_with_a_wrong_part_stops_each_step(self) -> None:
        text = STEP_FILE.read_text(encoding="utf-8")
        self.step_file.parent.mkdir()
        unknown = "have an unknown or repeated part: "
        for changed, problem in ((text.replace("## report\n", "## reports\n"), unknown + "reports"),
                                 (text.replace("## report\n", "## plan\n"), unknown + "plan"),
                                 (text[:text.index("## CLOSEOUT_RULE\n")], "lack the part CLOSEOUT_RULE")):
            self.step_file.write_text(changed, encoding="utf-8")
            self.assert_each_step_fails("the lead steps", problem)


class WorkingTreeTests(unittest.TestCase):
    """The lead state is in .scratch/ of the Git working tree that holds the current folder."""

    def test_init_writes_the_lead_state_in_a_checkout_whose_path_ends_in_a_space(self) -> None:
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838).
        # Beside it, <tmp>/repo is a repository without a lead state.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        tmp = Path(temp.name).resolve()
        env = dict(os.environ, T3CODE_THREAD_ID="thread-lead", GIT_CEILING_DIRECTORIES=str(tmp))
        for name in ("repo", "repo "):
            subprocess.run(["git", "init", "-q", name], cwd=tmp, env=env, check=True)
        spaced = tmp / "repo "
        result = subprocess.run([sys.executable, str(SCRIPT), "init", "demo"], capture_output=True, text=True,
                                cwd=spaced, env=env, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        (folder,) = tmp.glob("*/.scratch/*-lead-demo")
        self.assertEqual(folder.parents[1], spaced)
        self.assertEqual(result.stdout.splitlines()[-1], f"Lead state created: {folder}")


@unittest.skipUnless(shutil.which("git"), "needs git")
class TiersTests(unittest.TestCase):
    """The provider tiers that dispatch and flag print (#682): one tiers file for each project, and a default file
    for a project without one (#850)."""

    TIERS_A = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5"}]]
    TIERS_B = [[{"providerInstanceId": "codex", "model": "gpt-6.2-astra"}]]
    TIERS_DEFAULT = [[{"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}]]

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # A temporary home folder: no test reads or writes the user's real tiers file.
        self.home = Path(temp.name).resolve()
        self.config = self.home / ".config" / "cc-toolkit" / "t3-project-lead"
        self.file = self.config / "tiers.json"
        # A T3 folder without a settings file: dispatch and flag start no codex app-server (#694). Git stops at the
        # home folder, which is no repository, so its project key is the home folder.
        self.env = dict(os.environ, HOME=str(self.home), T3CODE_HOME=str(self.home / "t3"),
                        GIT_CONFIG_GLOBAL=str(self.home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.home))

    def lead(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              cwd=cwd or self.home, env=self.env, check=False)

    def ok(self, *args: str, cwd: Path | None = None) -> str:
        result = self.lead(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def repo(self, name: str) -> Path:
        """Return a new Git repository with one commit in the home folder."""
        path = self.home / name
        path.mkdir()
        for args in (("init", "-q"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                                      "--allow-empty", "-m", "init")):
            subprocess.run(["git", *args], cwd=path, env=self.env, check=True)
        return path

    def project_file(self, key: Path) -> Path:
        """Return the tiers file of the project `key`, as #850 names it: <name>-<hash>, the hash the first 8
        hexadecimal characters of the SHA-256 of the key."""
        digest = hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:8]
        return self.config / "projects" / f"{key.name}-{digest}" / "tiers.json"

    def tier_line(self, tiers: list) -> str:
        return f"Tier 1: {json.dumps(tiers[0][0])}"

    def step_through_tiers(self, name: str, cwd: Path | None = None) -> str:
        printed = self.ok(name, cwd=cwd)
        if name == "dispatch":
            suffix = "\n" + self.ok("routine", "show", cwd=cwd)
            self.assertTrue(printed.endswith(suffix), printed)
            return printed.removesuffix(suffix)
        return printed

    def test_without_a_tiers_file_each_worker_starts_on_the_lead_instance(self) -> None:
        result = self.lead("tiers")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(words(result.stdout),
                         f"No tiers file at {self.project_file(self.home)}, the file of the project {self.home}, or "
                         f"at {self.file}, the default file: dispatch starts each worker on your own provider "
                         "instance and model, or on the instance that the user names for its task.")
        self.assertFalse(self.config.exists())

    def test_tiers_set_keeps_the_order_that_dispatch_and_flag_print(self) -> None:
        tiers = ('[[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": '
                 '"xhigh"}}], [{"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}, '
                 '{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": '
                 '"xhigh", "fastMode": false}}]]')
        result = self.lead("tiers", "set", tiers)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = [
            # Outside Git, the project key is the folder (#850).
            f"Tiers file: {self.project_file(self.home)}, the file of the project {self.home}.",
            'Tier 1: {"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": '
            '"xhigh"}}',
            'Tier 2: {"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}; {"providerInstanceId": '
            '"codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh", "fastMode": false}}',
        ]
        self.assertEqual(result.stdout.splitlines()[:3], expected)
        self.assertEqual(self.lead("tiers").stdout, result.stdout)
        self.assertIn("Run tiers choose --task TASK for each new task. At a usage limit, run tiers choose --move TASK INSTANCE "
                      "MODEL. This skips that target and tries its tier first, then the other tiers in order.",
                      words(result.stdout))
        self.assertIn("The script chooses a model at random only among eligible models on that instance in that tier.",
                      words(result.stdout))
        # The lead runs outside tier 1, so that one usage limit cannot stop it and its workers (#680).
        self.assertIn("Your own thread runs outside tier 1: read its instanceId with t3_thread_configure without "
                      "modelSelection. When tier 1 lists it, warn the user", words(result.stdout))
        # A provider instance that the user names for a task comes before the tier order.
        self.assertIn("When the user names a provider instance for a task, use only that instance, as "
                      "dispatch says.", words(result.stdout))
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                printed = self.step_through_tiers(name)
                self.assertTrue(printed.endswith("\n\n" + result.stdout), printed)

    def test_tiers_set_keeps_two_models_of_one_instance(self) -> None:
        # One instance can be in two targets with two models, in one tier and in two tiers (#942).
        same_tier = [[{"providerInstanceId": "claudeAgent_claude_3", "model": "claude-opus-5-5",
                       "options": {"effort": "xhigh"}},
                      {"providerInstanceId": "claudeAgent_claude_3", "model": "claude-sonnet-5-5",
                       "options": {"effort": "xhigh"}}]]
        two_tiers = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5"}],
                     [{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5"}]]
        for tiers in (same_tier, two_tiers):
            with self.subTest(tiers=tiers):
                output = self.ok("tiers", "set", json.dumps(tiers))
                self.assertEqual(json.loads(self.project_file(self.home).read_text(encoding="utf-8"))["tiers"],
                                 tiers)
                self.assertIn("Tier 1: " + "; ".join(json.dumps(target) for target in tiers[0]),
                              output.splitlines())

    def test_tiers_set_refuses_a_bad_list_and_keeps_the_file(self) -> None:
        good = '[[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5"}]]'
        self.assertEqual(self.lead("tiers", "set", good).returncode, 0)
        self.assertEqual(self.lead("tiers", "set", "--default", good).returncode, 0)
        files = (self.project_file(self.home), self.file)
        before = [path.read_text(encoding="utf-8") for path in files]
        for bad, error in (
                ("[[", "the tiers are not JSON"),
                ("[]", "the tiers must be a non-empty JSON list of tiers"),
                ("[[]]", "tier 1 must be a non-empty list of JSON objects"),
                ('[[{"instanceId": "claudeAgent_3", "model": "claude-opus-5-5"}]]',
                 "tier 1 has the unknown key instanceId"),
                ('[[{"providerInstanceId": "claudeAgent_3"}]]', "each target of tier 1 needs model, one word"),
                # A padded ID would escape the check of an instance and model in two targets.
                ('[[{"providerInstanceId": " claudeAgent_3", "model": "m"}]]',
                 "each target of tier 1 needs providerInstanceId, one word"),
                ('[[{"providerInstanceId": "claudeAgent_3", "model": "m", "options": {"effort": 3}}]]',
                 "the options of tier 1 must be an object of string or boolean values"),
                # Two targets with one instance and one model share one usage limit, so the lead never takes the
                # second (#942). The model matches in any case.
                ('[[{"providerInstanceId": "claudeAgent_3", "model": "m"}, '
                 '{"providerInstanceId": "claudeAgent_3", "model": "M", "options": {"effort": "high"}}]]',
                 "claudeAgent_3 with M is in two targets"),
                ('[[{"providerInstanceId": "claudeAgent_3", "model": "m"}], '
                 '[{"providerInstanceId": "claudeAgent_3", "model": "m"}]]', "claudeAgent_3 with m is in two targets")):
            for default in ((), ("--default",)):
                with self.subTest(tiers=bad, default=default):
                    result = self.lead("tiers", "set", *default, bad)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(error, result.stderr)
                    self.assertEqual([path.read_text(encoding="utf-8") for path in files], before)

    def test_a_tiers_file_that_cannot_be_read_does_not_stop_a_step(self) -> None:
        self.file.parent.mkdir(parents=True)
        self.file.write_text('{"tiers": "claudeAgent_3"}', encoding="utf-8")
        result = self.lead("tiers")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"the tiers file {self.file} is not valid", result.stderr)
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                printed = self.step_through_tiers(name)
                self.assertTrue(words(printed).endswith(
                    f"Tiers: the tiers file {self.file} is not valid: the tiers must be a non-empty JSON list of "
                    "tiers. Until the user fixes it, pause tasks that write shared Git state. "
                    "For other tasks, work as without a tiers file: dispatch starts each worker on "
                    "your own provider instance and model, or on the instance that the user names for its "
                    "task."), printed)

    # One tiers file for each project (#850).

    def test_each_project_prints_its_own_tiers(self) -> None:
        first, second = self.repo("first"), self.repo("second")
        self.ok("tiers", "set", json.dumps(self.TIERS_A), cwd=first)
        self.ok("tiers", "set", json.dumps(self.TIERS_B), cwd=second)
        for repo, tiers in ((first, self.TIERS_A), (second, self.TIERS_B)):
            path = self.project_file(repo)
            # The file records its project, so that a person can tell which file belongs to which project.
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"project": str(repo), "tiers": tiers})
            printed = self.ok("tiers", cwd=repo)
            self.assertEqual(printed.splitlines()[:2],
                             [f"Tiers file: {path}, the file of the project {repo}.", self.tier_line(tiers)])
            for name in ("dispatch", "flag"):
                with self.subTest(project=repo.name, step=name):
                    self.assertTrue(self.step_through_tiers(name, cwd=repo).endswith("\n\n" + printed))
        self.assertFalse(self.file.exists())

    def test_a_worktree_reads_the_tiers_of_its_main_checkout(self) -> None:
        main = self.repo("main")
        tree = self.home / "tree"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "work", str(tree)], cwd=main, env=self.env,
                       check=True)
        # tiers set in the worktree writes the file of the main checkout.
        printed = self.ok("tiers", "set", json.dumps(self.TIERS_A), cwd=tree)
        self.assertEqual(printed.splitlines()[0],
                         f"Tiers file: {self.project_file(main)}, the file of the project {main}.")
        self.assertEqual(self.ok("tiers", cwd=main), printed)
        self.assertEqual(self.ok("tiers", cwd=tree), printed)
        self.assertEqual([path.name for path in (self.config / "projects").iterdir()],
                         [self.project_file(main).parent.name])

    def test_a_project_without_its_own_file_prints_the_default_tiers(self) -> None:
        first, second = self.repo("first"), self.repo("second")
        printed = self.ok("tiers", "set", "--default", json.dumps(self.TIERS_DEFAULT), cwd=first)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"tiers": self.TIERS_DEFAULT})
        self.assertFalse((self.config / "projects").exists())
        self.assertEqual(printed.splitlines()[:2], [
            f"Tiers file: {self.file}, the default file: the project {first} has no file at "
            f"{self.project_file(first)}.", self.tier_line(self.TIERS_DEFAULT)])
        # A project file replaces the default for its project only.
        self.ok("tiers", "set", json.dumps(self.TIERS_A), cwd=first)
        self.assertEqual(self.ok("tiers", cwd=first).splitlines()[1], self.tier_line(self.TIERS_A))
        for name in ("tiers", "dispatch", "flag"):
            with self.subTest(step=name):
                self.assertIn(f"Tiers file: {self.file}, the default file: the project {second} has no file at "
                              f"{self.project_file(second)}.\n{self.tier_line(self.TIERS_DEFAULT)}\n",
                              self.ok(name, cwd=second))

    def test_tiers_set_changes_only_its_own_file(self) -> None:
        first, second = self.repo("first"), self.repo("second")
        self.ok("tiers", "set", "--default", json.dumps(self.TIERS_DEFAULT), cwd=first)
        self.ok("tiers", "set", json.dumps(self.TIERS_B), cwd=second)
        files = (self.file, self.project_file(second))
        before = [path.read_bytes() for path in files]
        self.ok("tiers", "set", json.dumps(self.TIERS_A), cwd=first)
        self.assertEqual([path.read_bytes() for path in files], before)
        # tiers set --default changes only the default file. Its output is what tiers prints in the project, so
        # in a project with its own file, the first line names that file.
        project = [self.project_file(first).read_bytes(), self.project_file(second).read_bytes()]
        printed = self.ok("tiers", "set", "--default", json.dumps(self.TIERS_B), cwd=first)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"tiers": self.TIERS_B})
        self.assertEqual([self.project_file(first).read_bytes(), self.project_file(second).read_bytes()], project)
        self.assertEqual(printed.splitlines()[:2], [
            f"Tiers file: {self.project_file(first)}, the file of the project {first}.",
            self.tier_line(self.TIERS_A)])

    def test_a_project_file_that_is_not_valid_does_not_stop_a_step(self) -> None:
        repo = self.repo("repo")
        self.ok("tiers", "set", "--default", json.dumps(self.TIERS_DEFAULT), cwd=repo)
        path = self.project_file(repo)
        path.parent.mkdir(parents=True)
        path.write_text('{"project": "x", "tiers": []}', encoding="utf-8")
        result = self.lead("tiers", cwd=repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"the tiers file {path} is not valid", result.stderr)
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                printed = self.step_through_tiers(name, cwd=repo)
                # The project file replaces the default even when the project file is invalid.
                tail = printed.split("\n\n")[-1]
                self.assertEqual(words(tail),
                                 f"Tiers: the tiers file {path} is not valid: the tiers must be a non-empty JSON "
                                 "list of tiers. Until the user fixes it, pause tasks that write shared Git state. "
                                 "For other tasks, work as without a tiers file: dispatch "
                                 "starts each worker on your own provider instance and model, or on the instance "
                                 "that the user names for its task.")
                self.assertNotIn("claudeAgent_2", printed)

    def test_when_git_cannot_name_the_project_the_default_file_applies(self) -> None:
        repo = self.repo("repo")
        self.ok("tiers", "set", "--default", json.dumps(self.TIERS_DEFAULT), cwd=repo)
        # A git on the path that fails to list the worktrees of a repository.
        bin_folder = self.home / "bin"
        bin_folder.mkdir()
        git = bin_folder / "git"
        git.write_text(f'#!/bin/sh\nfor word in "$@"; do\n  if [ "$word" = worktree ]; then\n'
                       f'    echo "fatal: cannot list the worktrees" >&2\n    exit 128\n  fi\ndone\n'
                       f'exec {shlex.quote(shutil.which("git"))} "$@"\n', encoding="utf-8")
        git.chmod(0o755)
        self.env["PATH"] = f"{bin_folder}{os.pathsep}{self.env['PATH']}"
        expected = ["Tiers: Git cannot name the project: fatal: cannot list the worktrees. The default file "
                    "applies.", f"Tiers file: {self.file}, the default file.", self.tier_line(self.TIERS_DEFAULT)]
        self.assertEqual(self.ok("tiers", cwd=repo).splitlines()[:3], expected)
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                self.assertEqual(self.step_through_tiers(name, cwd=repo).split("\n\n")[-1].splitlines()[:3], expected)
        # tiers set does not write the default file in place of the project file.
        result = self.lead("tiers", "set", json.dumps(self.TIERS_A), cwd=repo)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Git cannot name the project: fatal: cannot list the worktrees. Run tiers set --default to "
                      "change the default file", result.stderr)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"tiers": self.TIERS_DEFAULT})
        self.assertFalse((self.config / "projects").exists())
        # A default file that is not valid: the one line names both errors.
        self.file.write_text('{"tiers": []}', encoding="utf-8")
        line = (f"Tiers: Git cannot name the project: fatal: cannot list the worktrees; the default file applies: the "
                f"tiers file {self.file} is not valid: the tiers must be a non-empty JSON list of tiers. Until the "
                "user fixes it, pause tasks that write shared Git state. For other tasks, work as without a tiers "
                "file: dispatch starts each worker on your own provider instance and model, or on the instance "
                "that the user names for its task.")
        for name in ("dispatch", "flag"):
            with self.subTest(step=name, default="not valid"):
                self.assertEqual(self.step_through_tiers(name, cwd=repo).split("\n\n")[-1], line + "\n")


if __name__ == "__main__":
    unittest.main()
