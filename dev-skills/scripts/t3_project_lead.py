#!/usr/bin/env python3
"""Print the steps of the t3-project-lead skill, and keep the lead state.

The skill runs `t3_project_lead.py start`, and each step names the next one.
The first line of a step gives the script's path, so that an agent can run the
next step after a context summary. The step text is the same for Claude Code,
Codex, and Antigravity.

The other commands keep the lead state (issue #530): the outcome the user
named, the tasks and their life cycle, the items that wait on the user, and the lead's
decisions. The state is in .scratch/<YYYYMMDD>-lead-<slug>/ at the top of the
lead's working tree, where each host's sandbox lets a shell command write. A
`.gitignore` of `*` keeps the folder out of Git. The script stamps each change
with the UTC time, appends it to events.jsonl, and refuses a transition that
the life cycle does not allow and text over 200 characters. The state is
independent of GTD.

The lead state belongs to one T3 thread, its owner (issue #544): `init`
records `T3CODE_THREAD_ID`, and only the owner changes or deletes the state.
`takeover` moves the state to the current thread, such as a fork or a new
thread in the lead's worktree. The first `start` of the new owner prints the
takeover due line once, and appends that to events.jsonl. A Codex hook has no
`T3CODE_THREAD_ID`, but a Codex shell command has `CODEX_SESSION_ID`, the
`session_id` of the hook payload (issue #672). So `init`, `takeover`, and the
owner's `start` list the owner's Codex sessions in `owner_sessions`, the
newest 10, for the t3-project-lead hook; without `CODEX_SESSION_ID` they
write no list. When the hook has no record of the owner's Codex session,
`start` prints the session check line, which asks for one more `start`.
When `start` finds no lead state in its own
working tree, it lists the lead states of the other worktrees, read-only.

With no lead state in any worktree, `start` tells a new lead to run `init` at
once and then the discovery task (issue #545): a read-only task whose worker
lists all open work in groups, with links only, so that no issue or PR text
reaches the lead. The lead shows the list and asks no question. While the
lead state has no outcome, a due line names the `discover` step, and no due
line names `finish`.

`start` prints a compact view (issue #555): the running and pr-open tasks, one
line of counts, the due lines, and the waiting list; `show` prints every task
and decision. Each running or pr-open task is one line with its name, batch,
state, times, issues, PRs, and branch, and no title or worker link; the
`report` step prints the Running lines with the worker links (issue #842).
Before the view, `start` prints one line with the dev-skills version in each
host manifest of its plugin root, so that each session shows the installed
copy that it runs (issue #576). `done` and
`task pause|resume|verified|settled` take several
arguments and make all changes under one lock, or none. `task start` and
`task worker` record each worker's worktree, and `closeout` prints the paths
for `retro_sessions.py --worktree` (issue #556). Without `--batch`, a work task
joins a new batch once a PR of the highest batch merged (issue #560).

`task verified` needs the count of decisions that the report numbers for the
user, and adds them as one worker item (issue #567). It reads the
matt-automode run states in the worktrees that the task records (issue #875):
it refuses an open run of its worker's thread that can finish, and a run state
that cannot be read. `wait --task` also takes
the task of a finished worker. Only the user ends such an item, so `finish`
waits for it, and the due line of `finish` names the rule of the `report` step
for decisions first.

`init` makes the lead folder with planning_folder.py, which is next to this
script, and the lead folders are found with it (issue #599). planning_folder.py
makes Git ignore .scratch/; when it cannot write Git's info/exclude file, a
`.gitignore` of `*` in the lead folder does it.

`task start-failed` records a worker thread that did not start (issue #602).
While such a record is open, `start` and `dispatch` print one line: start no
new thread, give each next task to an idle worker, the worker of a verified
task that no busy task uses and that waits on the user for no item (issue
#679), and ask one to find the cause; no due line then settles an idle
worker, so it does not hold the close-out of its batch. A new thread, a link
that no other task records in `task start` or `task worker`, closes the record
once T3's start limit of 10 minutes passes without a failure. `task start`
refuses a worker that a running, pr-open, or merged task uses, or a settled
one. It also refuses a worker thread while an item waits on the user in it,
such as a talk or decisions item of an earlier task or an `--answer-in` item,
and names the items (issue #868): a new brief would replace the user's talk
or answer there.

`start` prints the fixed lead steps once in each thread (issue #603): without a
lead state, on the owner's first start after `init` or `takeover`, and with
`start --steps`. The state records the thread that saw them. Other `start`
calls print one line that names `start --steps`, then the state.

`task verified` refuses a running task with no recorded PR unless the lead
gives `--no-pr`, and the refusal names `task pr` and `task merged` (issue
#631). `task worker` takes a thread with the rules of `task start`, and
settles each verified, closed-out, or cancelled task that recorded the thread,
so that no due line settles a thread that another task runs on (issue #633).
`wait --settles <task>` gives the settle of a worker to the user when T3
refuses it: while the item waits, no due line names that settle and no task
reuses the worker, and `done` records the task as settled.

`task -h` and `decision -h` list each action with its help (issue #613).
`decision start <N>` sets the number of the next decision ID, so that the IDs
continue the user's numbers; the number only moves forward (issue #642).
`decision add` removes a label such as `D7:` at the start of the text when it
is the next ID, and refuses another label (issue #614). `task add --kind
closeout` refuses a batch with a task that is not verified or cancelled, as
`task start` does (issue #644). The lead settles the workers of a batch before
its close-out (issue #820): `task add --kind closeout` also refuses while a
task of the batch has a settle due. A settled thread stays readable, and its
session logs stay on disk for the retrospective. The `closeout` step prints
the close-out rule after its text, and then the cleanup line of the brief: it
names each worktree that only settled tasks record and that Git still lists,
for repo-cleanup `--ended`. `wait <text> --answer-in <worker link>` adds an
item that the user answers in a worker's thread (issue #611). The waiting list
prints it in the section "Type in that thread", with its number (issue #783).

The t3-project-lead hook records a session as the lead at `init`, at
`takeover`, and at a `start` of the thread that owns the lead state (issue
#612). `unmark` is for a thread that is not the lead, such as a worker that
the hook recorded: the hook removes the record before the command runs, and
the script makes the same check, `unmark_refusal`, and changes no lead state.

T3 Code 0.1.13 settles a delegated worker by itself when its turn ends, also
while it waits on the user, unless the thread is pinned (issue #668). So the
`dispatch` step and `task start` tell the lead to pin each worker; `task
cancel` and each settle tell it to unpin; and `answer` tells it to unsettle and
pin a waiting worker that T3 settled. While an item of a task waits on the user,
its worker keeps its pin, and no settle accepts it (issue #679): `task verified`
tells the lead to unpin the worker only when no item of the task waits, `done`
of the last waiting item of a finished task tells it to unpin the worker, and
`wait --task` on a finished task tells it to pin the worker again. `task add
--talk` marks a task whose worker the user talks with after its report (issue
#854): `task verified` adds an item that only the user ends, so the worker
keeps its pin until `done` of that item. The `flag`
step moves a worker at a Claude Code usage limit, which is no flag, to another
provider instance (issue #680). A worker link is the T3 link that `delegate_task` returns,
`t3-thread://v2/<environmentId>/<threadId>`, or the Markdown link around it
(issue #669): the lists print it as a Markdown link that T3 opens. `task pr --package` puts the open PRs of one package, such
as a plugin, in one merge order, and `task later` moves a PR to its end (issue
#660): only the first PR rebases and merges, so the others do not rebase and
start CI again after each merge.

`tiers` prints the provider tiers of the project, and `tiers set` replaces
them (issue #682). Each project has its own tiers file under the home folder,
keyed by the real path of the main checkout of its repository, so the main
checkout and each worktree read one file; a project without its own file
reads the default file, which `tiers set --default` replaces (issue #850).
When Git cannot name the main checkout, the default file applies, and one
line names the error. `dispatch` and
`flag` print the tiers after their text: the worker of a new task, and a worker
at a usage limit, get the first instance in tier order that has not hit its
limit, and the lead checks that its own instance is outside tier 1. Without a
tiers file, `dispatch` keeps the lead's own provider instance and model. A
task whose provider instance the user names starts on that instance (issue
#714). Inside a tier, `dispatch` and `flag` list the Codex instances in order
of weekly headroom, which codex_usage.py, next to this script, reads with
`account/rateLimits/read` of each instance's login, and they mark an instance
at its usage limit (issue #694). A Claude instance, and a Codex instance that
the script cannot read, keep their places, and one line names each failed read.

`task flag` records a flag of a task's worker and prints the flag route of its
next worker (issue #756): the Codex targets of the tiers, then
claude-sonnet-5-5 on the Claude Code targets, then the user. Its Codex step
lists the Codex targets as `dispatch` does (issue #784), with a usage read
before the script takes the state lock. A step that a
flag of the task ran on drops out, and a used-up route adds a waiting item.
A worker is flagged once, a flagged thread is never a worker again, and the
hook blocks `t3_thread_send` to it.

The user's answer to any decision, given in another thread, counts for a
worker as an approval relay that approval_relay.py, next to this script,
accepts (issue #693): the brief and the close-out rule name it by its absolute
path, and the `answer` step gives the lead the relay form. No step is banned
from a relay, and a voice approval that another session sends counts (issue
#727). Each worker report, also a close-out, marks one recommended option of each decision, and a close-out files its
proposal issues only after the user's yes (issue #690). It adds evidence to an existing issue as a comment only
after the user's yes too, and asks for both in one numbered message (issue #733).

An issue in another project's tracker gives the T3 thread link of its source thread, the thread where the user
asked for it. It quotes the user's request, and marks each rule that the user did not ask for as a proposal
(issue #732). Lead action 9 of `start` says so, and the lead hook blocks a lead's `create_issue` whose body has
no T3 thread link.

A Codex lead ended its turns without the report sections, cut the `start`
output, and ran no dev-skills hook after a plugin update (issue #707). So each
`start` prints the report form second, after the script's path: a cut keeps
the first lines. The `report` step gives the form as a template, and `start`
gives only the count of paused tasks. The PreToolUse hook writes a hook stamp
in the lead folder for each `start` call that it allows. Each `start` removes
it, and the owner's `start` without one prints the hook check after the
version line.

The lead hook blocks the lead's own `gh issue view`, and a lead started a
worker for an issue that did not exist (issue #725). So `task add --issue N`
runs `gh issue view N --json number,title,state` in the working tree and
prints the title and state of each issue. It refuses the task, and fails
closed, when gh does not show issue N: gh fails, is missing, shows a pull
request, or prints anything else. A worker that waits on the user ends no turn, so no wake comes
while each running or pr-open task waits on the user (issue #706) and no
planned task can start (issue #791): a due line then tells the lead to plan
the next work before it ends its turn. `show`, `start`, and `task verified`
give the minutes of each started task and the minutes in which an item of the
task waited on the user, from events.jsonl (issue #723).

The lead state keeps user rules, the rules that the user gives for all later
work, each with the step that makes it due (issue #786): `rule add <text> --when start|task-start|task-merged`.
`task start` and `task merged` print their rules after their own line,
`start` prints each `start` rule as a due line and counts the rules, and
`show` lists them. A context summary had dropped such a rule from the
decisions, which no step prints. `start` also asks gh for the PRs of the
branch of each running or pr-open task, and a due line names the `task pr` or
`task merged` command for an open or merged PR that the state does not record
(issue #794): a worker's turn end can wake another worker in place of the
lead.

A lead did not turn new work into a task or a waiting item by itself (issue
#800). So a worker item takes the worker's Recommended lines, copied word for
word, at most one for each decision: `task verified --recommend` and `wait
--task --recommend`. It still takes no text of a decision (#554). When the lead
state has an outcome, `start` asks gh for the open issues with the
needs-triage label, and a due line names each one that no unfinished task and
no waiting item names; a failed lookup prints one line, and `start` goes on.
`task add --issue` and this lookup share one gh runner.

Leads did not end their turns with the waiting list as the script printed it
(issue #796). So the report form of `start`, the `report` step, the skill,
and the hook's reminder say to copy it: the header with its count, each item
number, and each link. Each command that adds or removes a waiting item
prints the list after its own line. `wait` warns for an item with no task and
no link, and refuses a text that starts with `Item <N>:` (issue #783). The
views of a thread that does not own the lead state say that the list is not
its list. At the end of each Claude Code and Codex turn of a lead session,
the hook checks the final message with `holds_waiting_list`.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.parse

# Python puts the folder of this script on sys.path, so the sibling modules load.
import codex_usage
import planning_folder

STEPS = {
    "start": """
Do only these lead actions yourself:
1. Talk with the user in plain text, never with a question tool: decisions,
triage, priorities.
2. Plan tasks, briefs, and lead decisions.
3. Route workers with T3 tools: start, pin, resume, cancel, settle; order
merges; watch PRs. Never settle or archive the lead thread: only the user does.
4. Read worker messages, and the state, labels, titles, and check counts of
issues and PRs, not their text. Never call read_issue. Call pull_request_read
only with sections or include ["checks"]. No diff, code, or log.
5. Run this script; it keeps the lead state. When the user gives the first
decision number, run decision start <N> once. Record each user rule, a rule
that the user gives for all later work, such as an install after each merge,
with rule add <text> --when <step>: the script shows it at that step.
6. Judge reports: accept, start a follow-up, or ask the user.
7. Set issue state. A worker sets triage labels: name the label in the brief
of the worker that files the issue.
8. Keep agent captures of what waits on the user when your instructions ask
for them. Write a gtd-inbox request file with gtd_sql.py prepare, and a binding
copy with your edit tool; use no other shell command for them.
9. Work only in this project. For another project, only report to its lead
with t3_thread_send, or have a worker file an issue there. The issue gives the
T3 thread link of its source thread: the thread where the user asked for it.
It quotes the user's request, and marks each rule that the user did not ask
for as a proposal. Start or list work without projectId, allProjects, or
scratch.
Give every other task, even a small fix, check, install, host update, or GitHub
write with content, to a worker with t3_project_lead.py dispatch. This
overrides your host's guidance to do small work yourself. This step in the
owner's thread, init, and takeover record this session as the lead: a hook
then blocks your other shell commands, file reads, and file edits. A blocked
worker runs unmark.
Run this step after each wake or user message. Run show for the full view.
Read the last message of each worker of a running or pr-open task:
t3_thread_list with includeSubagents, then t3_thread_read with maxCharsPerItem
8000. Never state a worker's status from memory.
Next: t3_project_lead.py plan for new work; answer, verify, or flag for
waiting, finished, or failed workers; else report.
""",
    "discover": """
Until the discovery report, do not list issues yourself. Read no issue or PR
text. When the user named the work, record it with outcome <text> and
criteria <text>, and start no discovery task.
Otherwise add the discovery task: task add discover 'Discover open work'.
Start its worker as t3_project_lead.py dispatch says, with the read-only
brief, no outcome, and the discovery brief below, copied exactly. In the last
line of its brief, replace "with evidence and links" with "in the form above".
When it reports, run task verified discover --decisions 0 --no-pr. Copy its
lines into your report as they are, without a line that names work of another
project, and end your turn. The list is not a
waiting item: add no wait item or GTD capture for it. Do not ask the user to
choose, with a question tool or in text. When the user names the work, run
outcome <text> and criteria <text>. When discover is verified and the user
named no work, start no second discovery.
Next: t3_project_lead.py plan after the user names the work; else report.
""",
    "plan": """
Use this step when the lead state has an outcome; without one, run
t3_project_lead.py discover first.
Break the outcome the user named into worker tasks with success criteria
that a check can pass or fail. A task is one brief for one worker; it can cover
several issues. Give a task that needs another task's result, or edits the
same files, --after that task. Start each planned task as soon as each task
that it waits for is verified, also while other workers run; do not wait for
the rest of its batch. A batch (--batch) only decides when its workers are
settled and closed out. Without --batch, a work task joins a new batch once a
PR of the highest batch merged.
A triage that needs issue text is a read-only task: its worker recommends
labels; another worker sets them.
Decide reversible points yourself. Record the plan with these commands. Text
is at most 200 characters; quote it with single quotes.
init <slug>, once, on the first start; add --also only after the user
confirms a second lead state; outcome <text>, after the user names the work;
criteria <text>; task add <name> <title> [--batch N] [--after NAME]
[--kind work|check|closeout] [--of NAME] [--issue N] [--scientific] [--talk];
decision add <text>; decision drop <id>; decision start <N>, once, when the
user gives the first decision number. Give a decision without a label such as
D7: the script prints its ID; cite that ID. Record a user rule with rule add
<text> --when start|task-start|task-merged: each start, task start, or task
merged then shows it; rule drop <id>. A task name has
lowercase letters, digits, and hyphens. Give each issue that the user names
with --issue N: task add shows its title and state with gh, and refuses an
issue that gh does not show.
Mark each scientific task (biology, chemistry, medicine). Its worker keeps the
scientific detail, and you keep only links.
Mark with --talk each task whose worker the user talks with after its report,
such as an explainer: task verified then keeps its worker pinned until the user
ends the talk.
Next: t3_project_lead.py dispatch.
""",
    "dispatch": """
Start each planned task as soon as each task that it waits for is verified,
also while other workers run; do not wait for the rest of its batch. A due
line names each task that is ready to start.
Start no second worker for work that already runs: check t3_thread_list with
includeSubagents, and pull_request_list.
Start each worker with delegate_task, isolation "worktree", and no role. Choose
its provider instance as the tiers lines below say. When the user names a
provider instance for a task, such as "codex-1", start its worker on that
instance: give the providerInstanceId of the instance with that name in
orchestrator_capabilities as the delegate_task target, with the model and
options of its tier line when a tier lists it. Read the name as a login inside
the task only when the user says so. Start every task this way,
research and review tasks included. Never use your host's native subagent tool.
Write the brief as t3_project_lead.py brief says, with its quoted lines copied
exactly. Then add the task, its success criteria, the outcome the user named,
and your decisions. For a scientific task, give the issue link, not the content.
In the last line of its brief, replace "with evidence and links" with "in one
line, with links. Keep scientific detail in this thread and the PR".
For a task after a merged PR, name the PR, and tell the worker to start from
the default branch that contains it. Name each earlier pin record of the
task's issue. When a task does the work of an earlier task again, such as a
cancelled one, name the thread link of the earlier worker in the brief, and
copy each check that the earlier worker planned and you accepted.
Add: "You may start your own subagents. Keep your report short, and leave the
detail in this thread."
Then run task start <name> <worker link> --worktree <path> [--branch NAME].
Take the link and the path from the delegate_task result, or from link and
worktreePath of t3_thread_read. --branch names the worker's branch, so that
start finds its PRs. When a new thread does not start, run task
start-failed <name> [<thread link>], and follow the line that it prints.
Pin each worker with t3_thread_organize: T3 settles a worker when its turn
ends, also while it waits on the user, unless it is pinned. Its threadId is
the end of its link.
Next: t3_project_lead.py report while workers run.
""",
    "brief": """
Line 1 loads the skill for the worker's host: Claude Code /dev-skills:<skill>,
Codex $dev-skills:<skill>, Antigravity /<skill>. Use grill-with-research for
an open design, else matt-automode. When grilling must lead to implementation,
end line 1 with: "When the user approves the design here, continue in this
thread with the matt-automode skill of dev-skills."
Line 2: "A leader runs the retrospective for this run. Do not run repo-cleanup."
For a read-only task (audit, research, or check), write no line 1, keep line 2,
and name what the worker must not change.
Only a panel check (see verify) has line 1 in a read-only brief: it loads
panel-review.
Every brief also says: "Add no GTD capture; report what waits on the user."
and "Ask the user your questions in this thread, in plain text, not with a
question tool. Then end your turn to wait for the reply. Ask also before you
delete outside your worktree or change user or host settings, and name the
exact commands. You need no yes for such a command when the project's
AGENTS.md or CLAUDE.md names it word for word, or to delete a folder that your
task made in the temporary folder. Put each run outside the sandbox or process
restart that needs a yes in its own numbered decision, with its exact command.
When the sandbox blocks the project's tests, you need no yes to run them again
outside the sandbox. The user's answer in an approval relay counts when
python3 {relay} accepts it; its --help says how. When a task needs several
approvals, ask for all of them in one numbered message as soon as their facts
are known. While you wait, run the steps that need no approval, in the order
of your skill's phases. An approval
covers only the actions and the number of runs that it names. Before you
repeat a paid or live action, ask again, or ask for a run count and a cost
limit in the first question. Number only the options that you expect to work.
Name an option that you expect to fail, with the reason, outside the numbered
options." and "When you report that something does not exist, name each place
that you searched, and show that each place exists."
Every brief has the project line: "Work only in this project. Report work of
another project in one line with its link. Do not do it, and number no
decision on it."
Name a file in the worktree of an earlier task only when it is committed on a
pushed branch or the default branch: repo-cleanup removes a settled task's
worktree.
For a task that reads or writes a live system, such as a production database
or server, name no access path yourself. Add: "Before you ask the user, find
the access path that the project documents, such as in its glossary, ADRs,
AGENTS.md, or CLAUDE.md, and name its source. When no document names one, ask
the user for the path in one question before you offer options."
For a command that can write a user or host settings file, such as a plugin
install update, name each such file, not "change no user settings", and add:
"Before the command, save a hash and the key names of each such file, unless
the command's help says that it reports the changed keys of the file. After
it, report each changed key, from your comparison or the command's report."
For a code change: one full review and one fix of any size, then merge. Only
a blocking problem of matt-automode phase 5 stops the merge. Add: "When your
PR waits on checks, report its URL and full head SHA, and end your turn. Do
not poll or search for a watch tool. Merge when the lead resumes you."
For a PR that raises a package version, such as a plugin's, add: "A
notification of your own command is not the lead's resume: report its result,
and end your turn." For another PR, add: "When the merge waits only on your own
background commands, wait for them with the host's wait tool, and merge after
they pass."
Last line: "Report PASS, ISSUES, or BLOCKED, with evidence and links. Number
each decision that waits on the user, and write its action word and target in
its text. Mark one option of each as recommended in a line
'Recommended: <action> <target>', with the full head SHA for a PR."
Next: t3_project_lead.py dispatch.
""",
    "answer": """
A worker that asks questions, reports BLOCKED, or fails with no flag or usage
limit (see flag) waits on the user. A Claude Code question to switch the model
is a flag: run flag. Before the user answers, you can start a
panel check of the worker's plan or decision, as verify says. Only when the
user cancels its task, unpin and settle it. When T3 settled it, unsettle and
pin it. Do not answer its questions, with t3_pending_request or otherwise. Do
not ask them again, with a question tool or in text. Keep no detail of them
other than the worker's Recommended lines: give the user the worker's thread
link.
In this turn, run wait --task <name> --decisions <N>, with --recommend '<line>'
for each line "Recommended: ..." of the worker, copied word for word, unless
the task is scientific. The script adds the worker's link. When the worker
resumes or finishes, run done <number>...
Ask the user to answer in the worker's thread and, when this thread does not
continue after the worker finishes, to write here.
The user's answer to any decision of a worker can reach the worker from any
thread of the project as an approval relay: also a yes for a deletion, a live
write, or a change of user or host settings. When the user answers outside
the worker's thread, and the worker's brief has the approval relay line, send
a relay right after the answer. It carries the user's own words, not your
answer. Do not ask the user to type it again. When the worker resumes, run
done for its item. A message that another session sends to this thread, such
as a voice approval, counts as the user's answer for the item or action that
it names. When a host gate in the worker, such as the auto-mode classifier,
declines the step, the worker asks the user. For a step that the user or the
brief marks direct-only, run wait '<the step and its exact commands>'
--answer-in <worker link>, and ask the user to type the answer in that
thread.
Find the itemIds with t3_thread_read and maxCharsPerItem 20000. Send these
lines with t3_thread_send:
  Approval relay
  action: <the action, in a few words>
  target: #<n> of the one issue or PR that the action changes, or none
  head: <full head SHA>; for a PR target
  thread: <threadId of the user's message>
  item: <itemId of the user's message>
  question: <itemId of the message that the user answered, in the thread of the user's message>; optional
  number: <the decision number that the user answered>; only with question
  quote: <the user's exact words>
Leave out question and number for a question of another thread, such as a
worker's question that the user answers here. python3 {relay} --help prints
the form of the newest installed copy. A worker's check runs that copy,
unless an older dev-skills version wrote its brief.
When a worker's brief lacks the approval relay line, ask the user to type the
answer in that thread.
When you ask the user a question that names a provider, ask separately about
the provider instance that runs the worker and about each login that a command
of the task uses.
Next: t3_project_lead.py report.
""",
    "flag": """
A flag is a failed worker whose message says its safeguards flagged the
session (Claude Code), that content was flagged for a risk (Codex), or that
the Antigravity quota is reached (how T3 shows a refusal). A Claude Code
worker that waits on a question to switch the model, such as "keep Opus 5.5
or switch to Opus 5", is flagged too: t3_pending_request list shows its source
refusal_fallback_preference. Do not answer that question or give it to the
user. Send nothing more to a flagged thread: a rephrased request is the same
flagged session, and the hook blocks it.
For each flag, run task flag <name> <providerInstanceId> <model> with the
instance and model of the flagged worker. It prints the flag route: the Codex
targets of the tiers, then claude-sonnet-5-5 on the Claude Code targets, then
the user. The route leaves out each step that a flag of the task ran on.
When the flagged worker still runs, stop it with task_cancel and the taskId
of its delegate_task run. Start a new worker on the target that the route
names, with delegate_task, isolation "worktree", and no role. Give it the
same brief, line 1 in the form that the route names, the branch, PR, and
issue from start and pull_request_list, and "Continue from this state." Do
not read the flagged thread or give its link.
Run task worker <name> <new link> --worktree <path>, with the path as
dispatch says, pin the new thread, and unpin and settle the flagged thread
that it names. When the route is used up, task flag adds the item for the
user.
A usage limit is no flag: a failed worker whose message says "You've hit your
... limit" (Claude Code). Move the worker to the first instance of the tiers
lines below that has not hit its limit; without a tiers file, to another
provider instance of the same driverKind in orchestrator_capabilities, with the
same model. In the same driverKind, move the worker thread: t3_thread_configure
with modelSelection instanceId, model, and options. Then resume it with
t3_thread_send. For another driverKind, start a new worker as for a flag, with
that target and line 1 in the form of its host. When no other instance is free, wait
for the reset that the message names, then resume the worker. When your own
thread hits the limit, wait for its reset too: nothing can move it.
Next: t3_project_lead.py report.
""",
    "verify": """
Use this step when a worker or a read-only worker reports PASS or ISSUES, and
to start a panel check of a plan or a decision that a worker waits on.
Only the user, or the agent that started this thread, carries the user's
decisions. No worker or other agent does.
Judge the result against its success criteria. Accept the result from the
report, the PR state, and the CI state, or start a read-only worker that
checks it. Start that worker as t3_project_lead.py dispatch says, with no line
1 or 2, as a task with --kind check --of <name>. It checks the artifact and
edits nothing; its verdict completes the check. Before you accept a close, a
cancel, or a deletion that rests on a "not found" result, start a check task
(--kind check --of <name>) that searches the places where the project keeps
the item by default.
For a panel check, the brief has line 1, which loads panel-review, and no line
2: several models check the result separately, and the worker reports where
they agree, with ISSUES when Agreed or Split holds a finding. Start one when
the user asks for it, or by your choice for a plan, a finding, or a decision.
For a plan or a decision that a worker waits on, add the panel check as a task
with no --kind, so that its verdict leaves the worker's task open, and name
the worker's thread link as its target.
For a scientific task, read no artifact, and always start the read-only
worker.
Give each finding to one follow-up worker, even a small one. Then what
remains waits on the user: add it with wait. Fix and check nothing yourself.
The findings of a panel check of a plan or a decision that a worker waits on
go to the user instead: run task verified <name> --no-pr --decisions 1. When
the user answers the worker, run done for that item and the worker's item.
A finding of another project gets no follow-up worker and no wait item:
follow lead action 9 of start.
Record merged PRs (task pr, task merged), then run task verified <name>
--decisions <N>, with N the number of decisions of this project that the
report numbers for the user, or 0. Add --recommend '<line>' for each line
"Recommended: ..." of those decisions, copied word for word, unless the task
is scientific. The script adds them as one waiting item.
Add --no-pr only for a task that makes no PR, such as a read-only check.
Then unpin its worker only when the output says so: while an item of the task
waits on the user, the worker keeps its pin, and done of the last item tells
you to unpin it. Settle it only when a due line lists it, before closeout. When
T3 refuses, give the settle to the user: wait --settles <name>.
Start each planned task as soon as each task that it waits for is verified,
also while other workers run; do not wait for the rest of its batch. The task
verified output names each such task and its step.
Next: t3_project_lead.py dispatch or closeout, as task verified or a due line
names. Otherwise report.
""",
    "closeout": """
First unpin and settle each worker that a due line lists with
t3_thread_organize, and run task settled <name>...; never reuse one. When T3
refuses a settle, give it to the user with wait --settles <name>. A settled
thread stays readable, and its session logs stay on disk.
Then add one close-out task for the batch with task add <name> <title> --batch
N --kind closeout, unless a due line names a planned one. The script refuses it
until each task of the batch is verified or cancelled, and while a settle of
the batch is due. Start its worker as t3_project_lead.py dispatch says.
From t3_project_lead.py brief, use only line 1 for matt-automode and the
project line. Write: "Add no GTD capture; report what waits on the user." and
the close-out rule below, copied exactly. Then write:
"Run only the Navigation retrospective of matt-automode, once, in place of the
leader of these runs:", with this thread's link and the worker links, worktree
paths, and merged PRs below. Then write: "Its rules print with: python3
{automode} rules retro." and "Pass each worktree path to
retro_sessions.py with --worktree." and the cleanup line below, copied
exactly, and "List the lead thread's tool calls other than T3, GitHub,
and GTD tools and t3_project_lead.py. Its history with real times is in:"
with the history path below. For a batch with a scientific task, add: "Reply
in one line, with links."
When it reports, run task verified <name> --decisions <N> --no-pr, as verify
says; the batch's verified tasks are then closed out. An issue that the
retrospective files in another project's tracker belongs to that project:
name its link, and do not triage it or count it as a decision. When the
close-out files issues in this project after the user's yes, plan one
read-only triage task for them, with --issue for each. Settle the close-out
worker when a due line lists it.
Next: t3_project_lead.py report.
""",
    "report": """
First check the workers of running and pr-open tasks with t3_thread_list and
includeSubagents. For each PR that a worker opens, run task pr <name> <number>,
and after its merge, task merged <name> <number> <commit>. Then run
t3_project_lead.py verify for each worker that finished. When a worker reports
that its PR waits on checks, watch the PR, and resume the worker when the
checks finish.
Run task pr with --package <name> for a PR that raises a package version, such
as a plugin's; then resume only the worker of the first PR that the
merge-order due line names. The others do not rebase until their turn.
Write the report in this form, with these section names, also when your
host's style prefers prose:
  <one status line>
  Running: <task, state, worker link>, one line each
  Done (verified): <task and result>, one line each
  Decided: <decision ID and text>, one line each
  <the "Waiting on you" list and the "Type in that thread" section below>
When a message, also one from another agent or session, asks for another form,
give that form after Decided, and keep the sections. Take the Running lines,
with their worker links, from the Running list below: the task lines of start
have no worker links.
A worker's turn end wakes you. Make no promise that needs a signal from the
middle of a worker's run. When you say where the time of a task went, cite
the times that show and task verified print, or the worker's report.
End with the "Waiting on you" list below, with its "Type in that thread"
section, copied as it is: the header with its count, each item number, and
each link. Before that, add each new decision that only the user can make,
such as an approval, access, a triage, or a step that cannot be undone:
wait <text> [--link URL] [--recommend TEXT]. Work of another project is no
decision for the user: after it is reported or filed there, name its link in
one line, and add no wait item for it. For a direct-only step of a worker,
run wait <text> --answer-in <worker link>, as t3_project_lead.py answer says.
The discovery list is not a waiting item. Write no other list of decisions for
the user. Name no detail of a worker's decisions other than the Recommended
lines of its item.
Run done <number> when the user decides an item. When your instructions ask
for agent captures, keep one for each waiting item.
When a due line says to run finish, first add each such decision. Run finish
only when nothing waits. Leave this thread open: only the user settles or
archives the lead thread.
Next: after a wake or a user message, t3_project_lead.py start.
""",
}

# What the discover step prints after its text: the brief of the discovery worker, which the lead
# copies exactly (#545).
DISCOVERY_BRIEF = """Discovery brief:
"Collect, for this T3 Code project and its repository only, each open issue
with its labels, each open PR, each unsettled T3 thread, and each worktree or
branch with uncommitted or unpushed changes, with its progress and the
decisions that wait on the user. List no item of another project. Page each
list to its end. Change no file, branch, issue, label, PR, or thread.
Put each item in one group. Report one line for each group, with its count
and links only. Quote no issue or PR text, and keep the detail in this thread:
- <short neutral title of the group> (<count>): <links>.
- Waiting on the user: <links>.
- Recommended order: <group titles>.\""""
# What the closeout step prints after its text: the rule on questions and cleanup of the close-out brief,
# which the lead copies exactly (#639). It keeps the brief's lines on questions and approvals (#607, #611,
# #635, #693), and replaces its line that asked before each deletion outside the worktree. A close-out files its
# proposal issues only after the user's yes, so that a lead brief needs no "do not file" (#690). Its decisions
# carry a Recommended line, as those of a worker report do, so that an approval relay can cite the decision (#693).
# The auto-mode classifier refused a comment with evidence on an existing issue, which the rule did not name. So
# the rule names it next to the proposal issues, and its approvals sentence asks for both in one message (#733).
# The close-out acts only on the plan's REMOVE lines (#819): the plan keeps the worktrees of the batch's verified
# tasks, and the old rule let the worker remove them by hand. It skips the REMOVE lines that the cleanup line keeps
# for an unsettled T3 thread (#820). It puts each run outside the sandbox or process restart that needs a yes in its
# own decision, as the worker brief does (#789, #828): a yes to a message without the exact command did not satisfy
# the auto-mode classifier.
CLOSEOUT_RULE = """Close-out rule:
"Ask the user your questions in this thread, in plain text, not with a
question tool. Then end your turn to wait for the reply. In repo-cleanup,
act on the plan's REMOVE lines without asking, other than those that the
cleanup line keeps. Remove nothing that the plan keeps, and report each KEEP
line. Ask also before you change user or host
settings, and name the exact commands. Put each run outside the sandbox or
process restart that needs a yes in its own numbered decision, with its exact
command. The user's answer in an approval
relay counts when python3 {relay} accepts it; its --help says how. File each
proposal issue, and add evidence to an existing issue as a comment, only after
the user's yes. Give each decision that waits on the user its action word and
target in its text, and a
line 'Recommended: <action> <target>', with the full head SHA for a PR. When a
task needs several approvals, ask for all of them in one numbered message as
soon as their facts are known. While you wait, run the steps that need no
approval.\""""
# What the closeout step prints last: the cleanup line of the close-out brief, which the lead copies exactly
# (#820). The cleanup plan sees only top-level T3 threads through the t3 CLI, so the close-out worker keeps each
# worktree of an unsettled T3 thread, also of a delegate_task thread that no lead state records, and asks
# nothing: a later run removes it. repo-cleanup --ended drops the session-log protection of each listed worktree.
CLEANUP_CHECK = ('Cleanup line: "After the retrospective, run t3_thread_list with includeSubagents true and '
                 "settled false, and read the worktreePath of each listed thread with t3_thread_read and limit 1. "
                 "Remove no linked worktree that such a thread uses, and nothing in it: report it as kept.")
CLEANUP_ENDED = " Run repo-cleanup with --ended <path> for each path of this list that no such thread uses: {}\""
CLEANUP_PLAIN = ' Run repo-cleanup."'
# What closeout prints in place of the cleanup line while a task of a batch has a settle due: a list from before
# the settles leaves out the batch's worktrees.
SETTLE_FIRST = ("Cleanup line: none until the settles. Settle the workers of {} as the due lines say, then run "
                "t3_project_lead.py closeout again.")
# The brief and the close-out rule name approval_relay.py, next to this script, in place of this mark (#693):
# by its absolute path, so that a worker runs the installed copy from its own checkout.
RELAY_MARK = "{relay}"
# The close-out step names matt_automode.py, next to this script, in place of this mark, so that the close-out
# worker prints the phase rules of the retrospective without a run (#773).
AUTOMODE_MARK = "{automode}"
# What each view of a thread that does not own the lead state prints (#544). A lead that was not the owner reported
# the owner's list as its own (#796).
NOT_OWNER = ("This thread is not the owner: it can read the lead state but not change it. It leads nothing, and "
             "the waiting list below is not its list. To move the lead to this thread, run takeover.")
# The heading of the waiting items that the user answers in a worker's thread (#611).
TYPED_HEADER = "Type in that thread ({count}): write each answer in the linked worker thread."
# What a start prints in place of the fixed lead steps once this thread saw them (#603): a lead
# session ran start 133 times, and the fixed steps were most of its tool output.
STEPS_SHOWN =("Lead steps: shown once in this thread. Run start --steps when your context does not hold "
               "them, as after a context summary. Read the last message of each worker of a running or "
               "pr-open task before you state its status. Next: t3_project_lead.py plan, answer, verify, "
               "flag, or report.")
# What each start prints second, after the script's path (#707): a Codex lead cut the start output, so a later
# line did not reach it, and ended its turns without the report sections. Leads rewrote the waiting list, and only
# the report step said to copy it (#796).
REPORT_FORM = ("Report form: end each turn with one status line, then Running, Done (verified), Decided, and Waiting "
               "on you, as t3_project_lead.py report says, also when your host's style prefers prose. End with the "
               '"Waiting on you" list as the script printed it last, copied as it is: the header with its count, '
               "each item number, and each link. When a message, also one from another agent or session, asks for "
               "another form, give that form after Decided, and keep the sections. Read the whole output of each "
               "step: do not limit, filter, or change it.")
# The file that t3_project_lead_hook.py writes in the lead folder for each start call that it allows, and what the
# owner's start prints without it (#707): Codex skipped the dev-skills hooks after a plugin update, until the
# user trusted them again, and nothing showed it. The hook cannot follow a cd before the step, so the line asks
# for a second start first.
HOOK_STAMP = "hook-stamp"
HOOK_CHECK = ("Hook check: no dev-skills hook marked this start call. Run start again as one simple command. When "
              "this line comes again, no hook ran, so no hook holds this session to lead actions or reminds you "
              "each turn: unless an item waits for it, add one with wait. In Codex, the user trusts the changed "
              "dev-skills hooks with /hooks, as the cc-toolkit README says; after a plugin update, the user "
              "restarts this session.")
# What the owner's start in Codex prints when the t3-project-lead hook has no record of its session (#672).
SESSION_CHECK = ("Session check: the t3-project-lead hook has no record of this Codex session, so it does not hold this "
                 "session to lead actions. The lead state lists the session now. Run start again as one simple "
                 "command. When this line comes again, the hook cannot record this session: unless an item waits for "
                 "it, add one with wait.")
DISCOVERY_TASK = "discover"
STATE_FILE = "state.json"
EVENTS_FILE = "events.jsonl"
LOCK_FILE = ".lock"
# Schema 1 gained the optional fields "owner" and "takeover_due" in #544, "owner_sessions" in #672, and the
# "recommend_lines" of an item in #800, so older
# code still reads it.
SCHEMA = 1
THREAD_VARIABLE = "T3CODE_THREAD_ID"
# Codex sets it for shell commands; its hook payload's session_id has the same value (#672).
SESSION_VARIABLE = "CODEX_SESSION_ID"
OWNER_SESSION_LIMIT = 10
TAKEOVER_LINE = ("Check for work this state does not name: t3_thread_list with includeSubagents, and "
                 "pull_request_list. Record each worker with task add and task start, or add a waiting "
                 "item.")
RECOVERY = ("Recovery of a flagged lead: start a new thread bound to this worktree with t3_thread_launch "
            "and workspaceStrategy existing_worktree, on another model. In it, run start, then takeover. "
            "Do not fork the flagged thread: a fork copies the flagged context. Do not delete the flagged "
            "thread before the takeover.")
# What the lookup, the init refusal, and a change refusal in another worktree say about a lead state there.
CONTINUE = ("Continue that lead in its own worktree. A lead can continue in three ways: change the provider "
            "of the lead thread; fork the lead thread; or start a thread with t3_thread_launch and "
            "workspaceStrategy existing_worktree with the worktree that the list names. In a fork or a new "
            "thread, run start, then takeover.")
NOT_A_REPOSITORY = "not a git repository"
TEXT_LIMIT = 200
# T3 shows a failed thread start only after this start limit (#602).
START_LIMIT = datetime.timedelta(minutes=10)
LINK_LIMIT = 600
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
FOLDER = re.compile(r"\d{8}-lead-[a-z0-9][a-z0-9-]*")
COMMIT = re.compile(r"[0-9a-f]{7,40}")
# The link of a T3 thread, which delegate_task and t3_thread_read return, and the Markdown link around it
# (#669): T3 opens [title](t3-thread://v2/<environmentId>/<threadId>).
T3_LINK = re.compile(r"t3-thread://v2/[^/\s()\[\]]+/([^/\s()\[\]]+)")
# The exact forms of a thread that thread_key reads (#756): a T3 link or a bare thread ID, and the ID after
# percent-decoding. On 2026-12-03, a T3 Code thread ID was a UUID or held UUIDs, as
# thread:delegated-task:command%3Amcp%3A<UUID>%3Adelegate-task%3A<UUID> does: letters, digits, ":", and "-", with
# each ":" of a delegated task's link written as %3A. No other character is in a key.
THREAD_ID = re.compile(r"[A-Za-z0-9:%-]+")
DECODED_THREAD_ID = re.compile(r"[A-Za-z0-9:-]+")
EXACT_LINK = re.compile(r"t3-thread://v2/[A-Za-z0-9._~:%-]+/([A-Za-z0-9:%-]+)")
DECODE_LIMIT = 4
MARKDOWN_LINK = re.compile(r"\[[^\]\n]*\]\((.*)\)")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@/-]{0,63}")
# A decision label of the lead at the start of a decision's text, such as "D189: " (#614).
DECISION_LABEL = re.compile(r"D(\d+)(?:[\s:;,.)-]+|$)")
# The start of a worker's Recommended line, which the lead may paste with the line (#800).
RECOMMENDED = re.compile(r"\s*[*_]*recommended:[*_]*\s*", re.IGNORECASE)
# An item number at the start of a waiting item's text, such as "Item 36: " (#783).
ITEM_LABEL = re.compile(r"item\s+\d+\s*:", re.IGNORECASE)
# What the check of a lead's final message reads past (#796): the opening fence of a code block, an HTML comment or
# HTML element, which the user does not read as text, and the emphasis marks and bullet around a line of the list.
CODE_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
HIDDEN_HTML = re.compile(r"<!--.*?(?:-->|\Z)|<([A-Za-z][\w-]*)\b[^>]*>.*?</\1\s*>", re.DOTALL)
LIST_MARKS = re.compile(r"[*_`]")
BULLET = re.compile(r"^[-+]\s+")
# A link of an item in a line of the final message: the whole link, as the list prints it in a Markdown link or as
# a word, and not the start of a longer link (#796).
WHOLE_LINK = r"(?:^|[\s(]){}(?=[\s)]|$)"
# What the next PR of a merge order runs after its rebase (#660), as matt-automode and CONTRIBUTING say.
REBASE_CHECKS = ("After a rebase that changes only versions and changelog entries, it runs only the version script "
                 "and the package validator, or the version and changelog checks of its repository, not the test "
                 "suites; CI runs them.")
# What task verified tells the lead to send a worker whose matt-automode run can finish.
FINISH_RUN = ('Send the worker: "Run matt_automode.py status, do the steps that it prints, then run '
              'matt_automode.py finish." Then run task verified again.')
# What task start and task add --kind closeout say about a batch that is not done (#644).
OPEN_BATCH = "batch {} still has tasks that are not verified or cancelled"
# task add shows each issue with gh, which the lead hook blocks for the lead itself (#725).
ISSUE_FIELDS = "number,title,state,url"
ISSUE_STATES = ("OPEN", "CLOSED")
ISSUE_URL = re.compile(r"https://[^/\s]+/[^/\s]+/[^/\s]+/issues/(\d+)")
# gh runs for the working tree, not for a repository that one of these variables names.
GH_REPOSITORY_VARIABLES = ("GH_REPO", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")
GH_TIMEOUT = 60
# start asks gh for the open issues with the needs-triage label (#800), and names each one that no unfinished task
# and no waiting item names. A turn waits for start, so its call ends sooner than the check of task add.
TRIAGE_LABEL = "needs-triage"
TRIAGE_LIMIT = 1000
START_GH_TIMEOUT = 20
# start asks gh for the PRs of the branch of each running or pr-open task (#794): a worker's turn end can wake another
# worker in place of the lead, so the lead missed a merge.
PR_FIELDS = "number,state,mergedAt,mergeCommit"
PR_LIMIT = 100
# An issue that a task title or an item names as "#N". "owner/repo#N" names an issue of another repository; a URL
# names an issue only when it is the URL that gh gives.
ISSUE_NUMBER = re.compile(r"(?<![\w./-])#(\d+)(?!\d)")
# The item that task verified adds for a talk task (#854). The user still talks with its worker, so only the user
# ends the item, and the worker keeps its pin until done.
TALK_ITEM = "Talk with the worker in its thread; tell me when you are done"
CHECK_TITLES = ("Check that each title matches the user's request; when one does not, ask the user before you start "
                "a worker.")
ISSUE_REFUSAL = ("task add records only an issue that gh shows. When the number is wrong, ask the user for the right "
                 "one.")
# A worker's turn end wakes the lead, but a worker that waits on the user ends no turn (#706). A planned task that
# cannot start wakes no one either (#791).
NO_WAKE = ("Each running or pr-open task waits on the user, and no task can start: no worker wakes you until the "
           "user answers. Before you end the turn, run t3_project_lead.py plan for the next work of the outcome, "
           "such as an open issue with the ready-for-agent label, or the triage of an issue with the needs-triage "
           "label; read only its labels and title. When no work remains, report.")
KINDS = ("work", "check", "closeout")
# The step that makes a user rule due (#786), with the name of the command that shows it.
RULE_STEPS = {"start": "start", "task-start": "task start", "task-merged": "task merged"}
# The provider tiers (#682): one tiers file for each project under the home folder, and a default file for a
# project without one (#850). A tier lists delegate_task targets in the user's order; dispatch, flag, and task flag
# put its Codex targets in order of weekly headroom (#694, #784).
TIERS_FOLDER = os.path.join(".config", "cc-toolkit", "t3-project-lead")
TIERS_FILE = "tiers.json"
REQUIRED_KEYS = ("providerInstanceId", "model")
TARGET_KEYS = REQUIRED_KEYS + ("options",)
# What dispatch does without tiers: the behavior before #682.
NO_TIERS = ("dispatch starts each worker on your own provider instance and model, or on the instance that the "
            "user names for its task")
# A lead and its worker on one instance stopped together at a usage limit (#680), so the lead runs outside
# tier 1. The script cannot read the lead's instance; the lead reads it. A flagged worker restarts as the flag
# step says, not by this order.
TIERS_RULE = ("Start the worker of each new task, and move a worker at a usage limit, on the first instance in "
              "tier order that has not hit its usage limit, with its providerInstanceId, model, and options. In "
              "dispatch, flag, and task flag, the Codex instances of a tier come in order of weekly headroom, and "
              "an instance at its usage limit says until when: skip it. Your own thread runs outside tier 1: read its "
              "instanceId with t3_thread_configure without modelSelection. When tier 1 lists it, warn the user "
              "that one usage limit can then stop you and your workers. When the user names a provider instance "
              "for a task, its worker starts on that instance, as dispatch says.")
# The flag route (#756): a flagged worker restarts on the Codex targets of the tiers, then on SONNET on the Claude
# Code targets, then the task waits on the user. A step that a flag of the task ran on is used. The kind of a target
# is the driver of its instance in the T3 settings file, read for each route (#828). Without that file or a record,
# the kind comes from the start of its providerInstanceId, as T3 Code names a new instance after its driverKind.
SONNET = "claude-sonnet-5-5"
CODEX_KIND, CLAUDE_KIND = "codex", "claudeAgent"
# The label of each step of the flag route, in route order.
ROUTE_LABELS = {CODEX_KIND: "Codex", CLAUDE_KIND: "Sonnet"}
LINE_ONE = {CODEX_KIND: "the Codex form, $dev-skills:<skill>", CLAUDE_KIND: "the Claude Code form, /dev-skills:<skill>"}
# A Sonnet target keeps only these options of its tier target: another option, such as fastMode, may not apply.
SONNET_OPTIONS = ("effort",)
ROUTE_END = ("Start the next worker on the first target of step 1. When that target has hit its usage limit, take "
             "the next target of the step that has not; when none is free, wait for the reset that its message "
             "names. Take the next step only when orchestrator_capabilities lists no target of a step. Then run "
             "task worker {name} <new link> --worktree <path>.")
ROUTE_USED_UP = ("Each step of the flag route flagged a worker: name a provider instance and model for this task, "
                 "or cancel it")

PLANNED, PAUSED, RUNNING, PR_OPEN, MERGED = "planned", "paused", "running", "pr-open", "merged"
VERIFIED, CLOSED_OUT, SETTLED, CANCELLED = "verified", "closed-out", "settled", "cancelled"
# A task whose result the lead accepted.
ACCEPTED = (VERIFIED, CLOSED_OUT, SETTLED)
# A task whose worker may still run.
ACTIVE = (RUNNING, PR_OPEN)
# A task that needs no more work: accepted or cancelled.
DONE = ACCEPTED + (CANCELLED,)
# The states that the compact view counts, in life-cycle order.
OTHER_STATES = (PLANNED, PAUSED, MERGED, VERIFIED, CLOSED_OUT, CANCELLED, SETTLED)


class Refused(Exception):
    """The command is not allowed in the current lead state."""


class GhFailed(Exception):
    """gh failed: it is missing, did not end in time, or exited with an error. The message is the reason."""


# Time and files.

def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str) -> datetime.datetime:
    return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def git(cwd: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run git in `cwd` for the working tree there, not for one that the environment names."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")}
    env["LC_ALL"] = "C"  # Git's messages in English, for outside_work_trees.
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, env=env, timeout=10,
                          check=False)


def working_tree_top() -> str:
    """Return the top of the Git working tree that holds the current folder, or the folder."""
    cwd = os.getcwd()
    try:
        result = git(cwd, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError):
        return cwd
    # git ends the path with a line break; the path itself can end in a space (#838).
    top = result.stdout.rstrip("\n")
    return top if result.returncode == 0 and top else cwd


def outside_work_trees(folder: str) -> bool:
    """Return whether Git says that no Git work tree holds `folder`. Another Git failure returns False."""
    try:
        result = git(folder, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode != 0 and NOT_A_REPOSITORY in result.stderr


def lead_folders(top: str) -> list[str]:
    """Return the lead folders in `top`: .scratch/<YYYYMMDD>-lead-<slug>/ with a state file.

    planning_folder.py lists .scratch (#599). A missing .scratch or state file is no lead folder.
    Raise planning_folder.Failed when .scratch or a lead folder cannot be read, also when .scratch is
    a file, because a lead state may then exist; cleanup_plan.py keeps every worktree in that case.
    """
    found = []
    for folder in planning_folder.list_folders(top):
        if not FOLDER.fullmatch(os.path.basename(folder)):
            continue
        try:
            if stat.S_ISREG(os.stat(os.path.join(folder, STATE_FILE)).st_mode):
                found.append(folder)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            raise planning_folder.Failed(f"cannot read {folder}: {error}") from None
    return found


def find_lead(top: str) -> str | None:
    """Return the lead folder in `top`, or None. More than one is an error."""
    try:
        folders = lead_folders(top)
    except planning_folder.Failed as error:
        raise Refused(f"cannot look for a lead state: {error}") from None
    if len(folders) > 1:
        raise Refused(f"more than one lead state in {os.path.join(top, '.scratch')}: {', '.join(folders)}")
    return folders[0] if folders else None


def worktree_tops(top: str) -> list[str]:
    """Return the top of each worktree of the repository that holds `top`; raise OSError on failure."""
    try:
        result = git(top, "worktree", "list", "--porcelain")
    except subprocess.SubprocessError as error:
        raise OSError(str(error)) from None
    if result.returncode:
        raise OSError((result.stderr.strip().splitlines() or [f"git exited {result.returncode}"])[0])
    return [line[len("worktree "):] for line in result.stdout.splitlines() if line.startswith("worktree ")]


def last_change(folder: str, state: dict) -> str:
    """Return the time of the last event in the history, else the time that the state was created."""
    try:
        with open(os.path.join(folder, EVENTS_FILE), encoding="utf-8") as handle:
            lines = [line for line in handle.read().splitlines() if line.strip()]
        return json.loads(lines[-1])["time"]
    except (OSError, IndexError, KeyError, TypeError, ValueError):
        return state.get("created") or "unknown"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def summary_line(folder: str, tree: str) -> str:
    """Return one line on the lead state in `folder` of worktree `tree`, for the lookup."""
    try:
        state = load(folder)
        owner = state.get("owner") or "no owner"
        open_tasks = sum(task["state"] not in (CLOSED_OUT, SETTLED) for task in state["tasks"])
        return (f"- {folder}: slug {state['slug']}, owner {owner}, last change {last_change(folder, state)}, "
                f"{plural(open_tasks, 'open task')}, {plural(len(state['items']), 'waiting item')}. "
                f"Worktree: {tree}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, Refused) as error:
        return f"- {folder}: cannot read the lead state ({error!r}). Worktree: {tree}"


def other_lead_lines(top: str) -> list[str]:
    """Return one line for each lead state in the other worktrees of the repository, read-only.

    A folder outside every Git work tree has no other worktree. Raise OSError when Git cannot list the
    worktrees.
    """
    if outside_work_trees(top):
        return []
    lines = []
    here = os.path.realpath(top)
    for tree in worktree_tops(top):
        if os.path.realpath(tree) == here:
            continue
        try:
            folders = lead_folders(tree)
        except planning_folder.Failed as error:
            lines.append(f"- Cannot look for a lead state: {error}. Worktree: {tree}")
            continue
        if len(folders) > 1:
            lines.append(f"- More than one lead state in {os.path.join(tree, '.scratch')}: "
                         f"{', '.join(folders)}. Worktree: {tree}")
        elif folders:
            lines.append(summary_line(folders[0], tree))
    return lines


def load(folder: str) -> dict:
    with open(os.path.join(folder, STATE_FILE), encoding="utf-8") as handle:
        state = json.load(handle)
    if state.get("schema") != SCHEMA:
        raise Refused(f"unknown lead state schema in {folder}")
    return state


def save(folder: str, state: dict) -> None:
    write_json(os.path.join(folder, STATE_FILE), state)


def write_json(path: str, data: dict) -> None:
    """Replace the JSON file at `path` in one step."""
    folder, name = os.path.split(path)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=f".{os.path.splitext(name)[0]}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)
            handle.write("\n")
        os.replace(temporary, path)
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


# Checks of input.

def current_thread() -> str:
    """Return the T3 thread ID of this session, or an empty string."""
    return os.environ.get(THREAD_VARIABLE, "").strip()


def current_session() -> str:
    """Return the Codex session ID of this shell command, or an empty string (#672)."""
    return os.environ.get(SESSION_VARIABLE, "").strip()


def owner_session_ids(state: dict) -> list[str] | None:
    """Return the Codex session IDs that the lead state lists for its owner thread (#672), or None when the hook
    cannot use the list. Only one form counts: an owner without white space around it, and the field
    owner_sessions {"thread": <the owner>, "ids": [<ID>, ...]} with at least one ID, each a non-empty string. No
    field, as from an older script or a lead that ran no step in Codex, the list of another thread, as after a
    takeover of an older script, and each other form give None."""
    field, owner = state.get("owner_sessions"), state.get("owner")
    if (not isinstance(field, dict) or not isinstance(owner, str) or not owner or owner != owner.strip()
            or field.get("thread") != owner):
        return None
    ids = field.get("ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(value, str) and value for value in ids):
        return None
    return ids


def set_owner_sessions(state: dict, owner: str, ids: list[str]) -> None:
    """Set the owner sessions of the lead state to the newest of `ids` (#672). Without an ID, remove the field: an
    empty list would not tell a lead outside Codex from a Codex shell without CODEX_SESSION_ID."""
    if ids:
        state["owner_sessions"] = {"thread": owner, "ids": ids[-OWNER_SESSION_LIMIT:]}
    else:
        state.pop("owner_sessions", None)


def require_thread(command: str) -> str:
    thread = current_thread()
    if not thread:
        raise Refused(f"{command} needs {THREAD_VARIABLE}, the ID of the T3 Code thread; run it in the "
                      "lead's T3 Code thread")
    return thread


def check_owner(state: dict) -> None:
    """Refuse a change unless this thread owns the lead state."""
    owner, thread = state.get("owner"), current_thread()
    if owner and thread == owner:
        return
    who = f"thread {thread}" if thread else f"a session without {THREAD_VARIABLE}"
    owned = f"its owner is thread {owner}" if owner else "it has no owner, because an older script made it"
    raise Refused(f"{who} cannot change this lead state: {owned}. To move the lead to this thread, run "
                  f"takeover. {RECOVERY}")


def text(value: str, what: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise Refused(f"the {what} is empty")
    if len(value) > TEXT_LIMIT:
        raise Refused(f"the {what} has {len(value)} characters; the limit is {TEXT_LIMIT}")
    return value


def item_body(value: str) -> str:
    """Return the text of a waiting item. Refuse a text that starts with an item number, such as "Item 36:": the
    list prints the item's own number, and a lead that added an item again kept the number of a done item
    (#783)."""
    body = text(value, "item text")
    if ITEM_LABEL.match(body):
        raise Refused("the item text starts with an item number; the list prints the item's own number. Give the "
                      "text without it")
    return body


def link(value: str, what: str) -> str:
    if not value or len(value) > LINK_LIMIT or any(char.isspace() for char in value):
        raise Refused(f"the {what} must be one word of at most {LINK_LIMIT} characters")
    return value


def worker_link(value: str) -> str:
    """Return the T3 link of a worker thread (#669): the link that delegate_task returns, or the URL in the
    Markdown link around it. A bare threadId gives no link that T3 opens, so it is refused."""
    value = value.strip()
    markdown = MARKDOWN_LINK.fullmatch(value)
    if markdown:
        value = markdown.group(1).strip()
    if not T3_LINK.fullmatch(value):
        raise Refused(f"the worker link must be the link that delegate_task returns, "
                      f"t3-thread://v2/<environmentId>/<threadId>, or the Markdown link around it; got {value!r}")
    return link(value, "worker link")


def thread_link(value: str, label: str) -> str:
    """Return a Markdown link that T3 opens for a worker link (#669). An older state can hold another form,
    such as a bare threadId, which stays as it is."""
    return f"[{label}]({value})" if T3_LINK.fullmatch(value) else value


def worker_text(task: dict) -> str:
    """Return the worker link of a task as a Markdown link that T3 opens (#669)."""
    return thread_link(task["worker"], f"{task['name']} thread")


def worktree_path(value: str) -> str:
    """Return the worktree path of a worker, for the close-out (#556)."""
    if not os.path.isabs(value) or len(value) > LINK_LIMIT or any(char in value for char in "\n\r"):
        raise Refused(f"the worktree must be an absolute path of at most {LINK_LIMIT} characters on one line")
    return value


def find_task(state: dict, name: str) -> dict:
    for task in state["tasks"]:
        if task["name"] == name:
            return task
    raise Refused(f"no task named {name}")


def accepted(task: dict) -> bool:
    """Return whether the lead accepted the task's result; a cancelled task never counts."""
    return task["state"] in ACCEPTED and not task.get("cancelled")


def require(task: dict, states: tuple[str, ...], action: str) -> None:
    if task["state"] not in states:
        raise Refused(f"{task['name']} is {task['state']}; {action} needs {' or '.join(states)}")


# Batches.

def batch_tasks(state: dict, batch: int) -> list[dict]:
    return [task for task in state["tasks"] if task["batch"] == batch]


def merged_prs(state: dict, batch: int) -> list[dict]:
    """Return the merged PRs of a batch in merge order."""
    prs = [pr for task in batch_tasks(state, batch) for pr in task["prs"] if pr["merged"]]
    return sorted(prs, key=lambda pr: (pr["merged"], pr["number"]))


def closeout_task(state: dict, batch: int) -> dict | None:
    for task in batch_tasks(state, batch):
        if task["kind"] == "closeout" and not task.get("cancelled"):
            return task
    return None


def batch_closed(state: dict, batch: int) -> bool:
    task = closeout_task(state, batch)
    return task is not None and task["state"] in ACCEPTED


def closeout_started(state: dict, batch: int) -> bool:
    """Return whether the batch's close-out task has started, so no task may join the batch."""
    task = closeout_task(state, batch)
    return task is not None and task["state"] not in (PLANNED, PAUSED)


def batch_done(state: dict, batch: int) -> bool:
    """Return whether each task of the batch, other than a close-out, is accepted or cancelled."""
    return all(task["state"] in DONE for task in batch_tasks(state, batch) if task["kind"] != "closeout")


def needs_closeout(state: dict, batch: int) -> bool:
    return batch_done(state, batch) and bool(merged_prs(state, batch)) and closeout_task(state, batch) is None


def waiting_items(state: dict, task: dict) -> list[dict]:
    """Return the open items that wait on the user in the task's worker thread (#679): the items of the task and
    of each other task that is not cancelled and records the same worker, other than a settle item, and each
    --answer-in item in that thread. A pin belongs to the thread, which a later task can reuse (#602)."""
    names = {task["name"]} | {other["name"] for other in state["tasks"]
                              if task["worker"] and other["worker"] == task["worker"] and not other.get("cancelled")}
    return thread_items(state, task["worker"], names)


def thread_items(state: dict, worker: str | None, names: set[str]) -> list[dict]:
    """Return the waiting items in the thread `worker`, other than a settle item: the items of the tasks `names`,
    and each --answer-in item in the thread."""
    return [item for item in state["items"] if not item.get("settles")
            and (item["task"] in names or (item.get("answer_in") and worker and item["link"] == worker))]


def worker_waits(state: dict, task: dict) -> bool:
    """Return whether the worker of a running or pr-open task waits on the user (#706): an item of the task, or
    an --answer-in item in its thread, waits. Unlike waiting_items, an item of an earlier task on the same
    thread does not count: the thread runs this task now, and its turn end wakes the lead."""
    return any(not item.get("settles") and (item["task"] == task["name"]
                                            or (item.get("answer_in") and item["link"] == task["worker"]))
               for item in state["items"])


def waiting_numbers(items: list[dict]) -> str:
    """Return "item 3" or "items 3, 5" for the waiting items."""
    numbers = ", ".join(str(item["number"]) for item in items)
    return f"item {numbers}" if len(items) == 1 else f"items {numbers}"


def settle_refusal(state: dict, task: dict) -> str | None:
    """Return why the task's worker cannot be settled yet, or None when it can."""
    waiting = waiting_items(state, task) if task["state"] in (VERIFIED, CLOSED_OUT) else []
    if waiting:
        # The worker waits on the user, so it keeps its pin (#679). The user's cancel ends a wait.
        verb = "waits" if len(waiting) == 1 else "wait"
        return (f"{waiting_numbers(waiting)} of {task['name']} {verb} on the user; settle its worker after done "
                f"{' '.join(str(item['number']) for item in waiting)}")
    if task["state"] in (CLOSED_OUT, CANCELLED):
        return None
    if task["state"] != VERIFIED:
        return f"{task['name']} is {task['state']}; settle needs closed-out, cancelled, or verified"
    if task["kind"] == "closeout":
        return None
    # The lead settles the workers of a done batch before its close-out (#820): a settled thread stays readable,
    # and its session logs stay on disk for the retrospective.
    batch = task["batch"]
    if not batch_done(state, batch):
        return f"batch {batch} still has open tasks; settle {task['name']} when they are verified"
    return None


def settles_due(state: dict, batch: int) -> list[str]:
    """Return the names of the tasks of the batch that have a settle due (#820)."""
    return [task["name"] for task in batch_tasks(state, batch) if settle_due(state, task)]


def settle_due(state: dict, task: dict) -> bool:
    """Return whether a due line asks the lead to settle the task (#820): nothing refuses its settle, the lead did
    not give it to the user (#633), and no open failed start keeps its worker as an idle worker (#602)."""
    if task["state"] not in (VERIFIED, CLOSED_OUT, CANCELLED) or settle_refusal(state, task) is not None:
        return False
    if any(item.get("settles") and item["task"] == task["name"] for item in state["items"]):
        return False
    return not (task["worker"] and open_failed_starts(state) and task["worker"] in idle_workers(state))


# Commands that change the state.

def cmd_init(args) -> str:
    slug = args.slug
    if not SLUG.fullmatch(slug):
        raise Refused("a slug has lowercase letters, digits, and hyphens, at most 40 characters")
    owner = require_thread("init")
    top = working_tree_top()
    existing = find_lead(top)
    if existing:
        raise Refused(f"a lead state already exists here: {existing}. Start this lead in its own "
                      "T3 worktree.")
    if not args.also:
        confirm = f"Only after the user confirms a second lead state, run init {slug} --also."
        try:
            others = other_lead_lines(top)
        except OSError as error:
            raise Refused(f"could not list the worktrees, so another one may hold a lead state: {error}. "
                          f"{confirm}") from None
        if others:
            raise Refused("\n".join(["another worktree holds a lead state:", *others,
                                     f"{CONTINUE} {confirm}"]))
    # planning_folder.py makes Git ignore .scratch/ and makes the folder (#599). A sandbox can refuse
    # the write to Git's info/exclude file, as Codex 0.172.0 workspace-write does in a main checkout:
    # then a .gitignore of * in the lead folder keeps it out of Git.
    ignore_line, own_gitignore = None, False
    if not outside_work_trees(top):
        try:
            ignore_line = planning_folder.ensure_ignored(top)
        except planning_folder.Failed as error:
            ignore_line = f"Ignore: {error}. A .gitignore of * keeps the lead folder out of Git."
            own_gitignore = True
    try:
        folder, done = planning_folder.make_folder(top, f"lead-{slug}", None)
    except planning_folder.Failed as error:
        raise Refused(str(error)) from None
    if done != "created":
        raise Refused(f"{folder} already exists")
    if own_gitignore:
        with open(os.path.join(folder, ".gitignore"), "w", encoding="utf-8") as handle:
            handle.write("*\n")
    time = utc_now()
    state = {"schema": SCHEMA, "slug": slug, "created": time, "owner": owner, "outcome": None,
             "criteria": None, "tasks": [], "items": [], "next_item": 1, "decisions": [], "next_decision": 1}
    session = current_session()
    set_owner_sessions(state, owner, [session] if session else [])
    save(folder, state)
    append_event(folder, {"time": time, "command": "init", "slug": slug, "owner": owner})
    return "\n".join(([ignore_line] if ignore_line else []) + [f"Lead state created: {folder}"])


def cmd_takeover(args) -> str:
    thread = require_thread("takeover")
    folder = require_lead()
    with locked(folder):
        state = load(folder)
        old = state.get("owner")
        if old == thread:
            return "This thread already owns the lead state; nothing changed."
        state["owner"] = thread
        session = current_session()
        set_owner_sessions(state, thread, [session] if session else [])
        # The takeover mark: the first start of the new owner prints the takeover due line.
        state["takeover_due"] = True
        time = utc_now()
        save(folder, state)
        append_event(folder, {"time": time, "command": "takeover", "old_owner": old, "owner": thread})
    return f"Lead state taken over: owner {thread}, was {old or 'none'}. Run start."


def unmark_refusal(top: str, thread: str, session: str | None = None) -> str | None:
    """Return why a session of T3 thread `thread` in working tree `top` keeps its lead record, or None (#612).

    The t3-project-lead hook and `unmark` remove the record only when they can tell that the thread is not
    the lead: the thread has an ID, the worktrees of the repository of `top`, or `top` outside Git, hold a lead
    state, and another thread owns each one. A lead state that this thread owns, one without an owner, and
    one that cannot be read keep the record. So does a repository without a lead state, as after finish: a
    finished lead thread is still a lead thread, and only the user settles it.

    A Codex hook has no thread ID, but the Codex `session` of its payload (#672). Without `thread`, each lead
    state must then list the sessions of its owner, and none may list `session`.
    """
    if not thread and not session:
        return f"no {THREAD_VARIABLE}, so the thread is unknown"
    try:
        trees = [top] if outside_work_trees(top) else worktree_tops(top)
        states = {folder: load(folder) for tree in trees for folder in lead_folders(tree)}
        leads = {folder: (state.get("owner"), owner_session_ids(state)) for folder, state in states.items()}
    except (OSError, ValueError, AttributeError, Refused, planning_folder.Failed) as error:
        return f"cannot read the lead states: {error}"
    if not leads:
        return "no worktree of this repository holds a lead state, as after finish"
    for folder, (owner, sessions) in leads.items():
        if not isinstance(owner, str) or not owner.strip():
            return f"the lead state {folder} has no owner"
        if thread and owner.strip() == thread:
            return f"this thread owns the lead state {folder}"
        if not thread and sessions is None:
            return f"no {THREAD_VARIABLE}, and the lead state {folder} lists no Codex session of its owner"
        if not thread and session in sessions:
            return f"the lead state {folder} lists this Codex session as its owner's"
    return None


def cmd_unmark(args) -> str:
    refusal = unmark_refusal(working_tree_top(), current_thread())
    if refusal:
        raise Refused(f"unmark refused, so a lead record of this session stays: {refusal}")
    return ("This session has no lead record now: the t3-project-lead hook removed it before this command "
            "ran, if it had one. The lead state did not change.")


def change_outcome(state, args, time):
    state["outcome"] = text(args.text, "outcome")
    return "Outcome set.", {"text": state["outcome"]}


def change_criteria(state, args, time):
    state["criteria"] = text(args.text, "criteria")
    return "Criteria set.", {"text": state["criteria"]}


def change_task_add(state, args, time):
    name = args.name
    if not NAME.fullmatch(name):
        raise Refused("a task name has lowercase letters, digits, and hyphens, at most 24 characters")
    if any(task["name"] == name for task in state["tasks"]):
        raise Refused(f"a task named {name} already exists")
    title = text(args.title, "title")
    highest = max((task["batch"] for task in state["tasks"]), default=1)
    if args.batch is not None:
        batch = args.batch
    elif closeout_started(state, highest) or (args.kind == "work" and merged_prs(state, highest)):
        # A batch stops growing when its first PR merges (#560), so its close-out waits only for the
        # tasks that it had then. Check and close-out tasks keep the highest batch.
        batch = highest + 1
    else:
        batch = highest
    if not 1 <= batch <= highest + 1:
        raise Refused(f"the batch must be from 1 to {highest + 1}")
    if closeout_started(state, batch):
        raise Refused(f"the close-out of batch {batch} has started; use --batch {highest + 1}")
    if args.kind == "check":
        if not args.of:
            raise Refused("a check task needs --of <task>")
        find_task(state, args.of)
    elif args.of:
        raise Refused("only a check task takes --of")
    if args.kind == "closeout" and closeout_task(state, batch):
        raise Refused(f"batch {batch} already has a close-out task")
    if args.kind == "closeout" and not batch_done(state, batch):
        # A lead starts the worker before task start, so a refusal there came after the worker ran (#644).
        raise Refused(OPEN_BATCH.format(batch))
    due = settles_due(state, batch) if args.kind == "closeout" else []
    if due:
        # The cleanup line names the worktrees of settled tasks only, so the settles come first (#820).
        raise Refused(f"batch {batch} has a settle due for {', '.join(due)}: unpin and settle each worker that a "
                      "due line lists, run task settled <name>..., then add the close-out")
    for other in args.after:
        find_task(state, other)
    if any(issue < 1 for issue in args.issue):
        raise Refused("an issue number is positive")
    issues = list(dict.fromkeys(args.issue))
    shown = [show_issue(issue) for issue in issues]
    task = {"name": name, "title": title, "kind": args.kind, "of": args.of, "batch": batch,
            "after": list(dict.fromkeys(args.after)), "issues": issues,
            "scientific": args.scientific, "state": PLANNED, "worker": None, "branch": None,
            "worktrees": [], "started": None, "prs": [], "changed": time}
    event = {"task": name, "to": PLANNED, "batch": batch, "kind": args.kind}
    if args.talk:
        # The user talks with the worker after its report (#854); an older state has no mark.
        task["talk"] = event["talk"] = True
    state["tasks"].append(task)
    message = " ".join([f"Task {name} added to batch {batch}.", *shown] + ([CHECK_TITLES] if shown else []))
    return message, event


def run_gh(*args: str, timeout: int = GH_TIMEOUT):
    """Run gh with `args` for the repository of the working tree, and return its JSON output, or None for output
    that is not JSON. Raise GhFailed with the reason when gh is missing, does not end in `timeout` seconds, or
    fails. task add (#725) and the lookups of start (#800, #794) use it."""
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


def show_issue(number: int) -> str:
    """Return the title and state of issue `number` from gh issue view in the working tree (#725).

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
    return f"Issue #{number}: {title} ({issue['state']})."


def move(task: dict, new: str, time: str, **fields) -> dict:
    event = {"task": task["name"], "from": task["state"], "to": new, **fields}
    task["state"] = new
    task["changed"] = time
    return event


def start_refusal(state: dict, task: dict) -> str | None:
    """Return why a planned task cannot start yet, or None when it can start now."""
    waiting = [other for other in task["after"] if not accepted(find_task(state, other))]
    if waiting:
        return f"{task['name']} waits for {', '.join(waiting)} to be verified"
    if task["kind"] == "closeout":
        batch = task["batch"]
        if not batch_done(state, batch):
            return OPEN_BATCH.format(batch)
        if not merged_prs(state, batch):
            return f"batch {batch} has no merged PR, so it needs no close-out"
    return None


def can_start(state: dict, task: dict) -> bool:
    """Return whether the task is planned and nothing refuses its start now."""
    return task["state"] == PLANNED and start_refusal(state, task) is None


def ready_lines(state: dict) -> list[str]:
    """Name each planned task that can start now, with the step that starts it.

    No task waits for its batch (#493). A close-out task needs the close-out brief, so its line
    names the closeout step.
    """
    lines = []
    for task in state["tasks"]:
        if can_start(state, task):
            step = "closeout" if task["kind"] == "closeout" else "dispatch"
            lines.append(f"{task['name']} is ready to start: run t3_project_lead.py {step} for it now.")
    return lines


def worker_tasks(state: dict, worker: str, task: dict | None = None) -> list[dict]:
    """Return the tasks other than `task` that record `worker` as their worker."""
    return [other for other in state["tasks"] if other is not task and other["worker"] == worker]


def busy_task(state: dict, worker: str, task: dict | None = None) -> dict | None:
    """Return a task other than `task` that `worker` may still run: running, pr-open, or merged."""
    return next((other for other in worker_tasks(state, worker, task)
                 if other["state"] in ACTIVE + (MERGED,)), None)


def idle_workers(state: dict) -> list[str]:
    """Return the workers of verified tasks that no busy task uses (#602), whose settle the lead did not give
    to the user (#633), and that wait on the user for no item (#679). A close-out keeps the worktree of each task
    that is not settled (#820), so a started close-out does not end an idle worker."""
    links = [task["worker"] for task in state["tasks"]
             if task["state"] == VERIFIED and task["worker"] and not waiting_items(state, task)]
    given = settle_items(state)
    return [worker for worker in dict.fromkeys(links)
            if busy_task(state, worker) is None and worker not in given]


def add_worktree(task: dict, worktree: str | None) -> None:
    """Add a worktree path to the task's paths; earlier paths stay for the close-out (#556)."""
    paths = task.get("worktrees") or []
    task["worktrees"] = paths + [worktree] if worktree and worktree not in paths else paths


def trial_end(trial: dict) -> datetime.datetime:
    """Return when a new thread, recorded after a failed start, has passed T3's start limit."""
    return parse_time(trial["time"]) + START_LIMIT


def open_failed_starts(state: dict) -> list[dict]:
    """Return the failed thread starts while their record is open (#602).

    A new thread that `task start` or `task worker` records after the last failure closes the record
    once T3's start limit passed without a failure: T3 shows a failed start only after that limit.
    """
    failed, trial = state.get("failed_starts") or [], state.get("start_trial")
    if failed and trial and parse_time(utc_now()) >= trial_end(trial):
        return []
    return failed


def note_new_thread(state: dict, worker: str, task: dict, time: str, event: dict) -> str:
    """Record a new thread, a worker that no other task records, while failed starts are open."""
    if not open_failed_starts(state) or worker_tasks(state, worker, task):
        return ""
    trial = state.setdefault("start_trial", {"task": task["name"], "thread": worker, "time": time})
    event["start_trial"] = trial["thread"] == worker
    return (f" The failed thread start stays open until {trial_end(trial):%Y-%m-%dT%H:%M:%SZ}: if the "
            f"new thread of {trial['task']} fails before then, run task start-failed {trial['task']}.")


def settle_items(state: dict) -> dict[str, dict]:
    """Return the open items that give the settle of a worker to the user, by worker link (#633)."""
    tasks = {task["name"]: task for task in state["tasks"]}
    return {tasks[item["task"]]["worker"]: item for item in state["items"]
            if item.get("settles") and item["task"] in tasks}


def thread_key(value: str, links: bool = True) -> str | None:
    """Return the thread ID of a T3 link, or of a bare thread ID, percent-decoded and in lower case; None for any
    other form (#756). With links=False, only a bare thread ID has a key. Two forms with one key name one thread."""
    match = EXACT_LINK.fullmatch(value) if links else None
    key = match.group(1) if match else value
    if not THREAD_ID.fullmatch(key):
        return None
    for _ in range(DECODE_LIMIT):
        decoded = urllib.parse.unquote(key)
        if decoded == key:
            break
        key = decoded
    else:
        return None
    return key.casefold() if DECODED_THREAD_ID.fullmatch(key) else None


def same_thread(first: str, second: str) -> bool:
    """Return whether two worker links name one thread: the same text, or the same thread_key."""
    key = thread_key(first)
    return first == second or (key is not None and key == thread_key(second))


def flagged_keys(state: dict) -> set[str]:
    """Return the thread_key of each flagged worker of the lead state, for the hook's send check (#756). Raise
    ValueError when a task or a flag is in another form, or a flagged worker has no key: the hook then fails
    closed."""
    tasks = state.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("the lead state has no task list")
    keys = set()
    for task in tasks:
        flags = task.get("flags", []) if isinstance(task, dict) else None
        if not isinstance(flags, list):
            raise ValueError("a task or its flags are in another form")
        for flag in flags:
            worker = flag.get("worker") if isinstance(flag, dict) else None
            key = thread_key(worker) if isinstance(worker, str) else None
            if key is None:
                raise ValueError(f"the flagged worker {worker!r} has no thread ID")
            keys.add(key)
    return keys


def worker_flag(state: dict, worker: str) -> tuple[dict, int] | None:
    """Return the task that recorded a flag of the thread `worker` and the number of that flag, or None (#756)."""
    for task in state["tasks"]:
        for number, flag in enumerate(task.get("flags") or [], 1):
            if same_thread(flag["worker"], worker):
                return task, number
    return None


def reuse_refusal(state: dict, worker: str, task: dict) -> str | None:
    """Return why `task` cannot take `worker`, a thread that other tasks may record, or None (#602). A flagged
    thread is never a worker again (#756), and a thread in which an item waits on the user is no worker until done
    of that item (#868)."""
    flagged = worker_flag(state, worker)
    if flagged is not None:
        return f"{worker} is a flagged worker of {flagged[0]['name']}; never reuse a flagged thread"
    others = worker_tasks(state, worker, task)
    busy = busy_task(state, worker, task)
    if busy is not None:
        return (f"{worker} is the worker of {busy['name']}, which is {busy['state']}; give {task['name']} to "
                "an idle worker or a new thread")
    if others and all(other["state"] == SETTLED for other in others):
        return f"{worker} is the settled worker of {others[0]['name']}; never reuse a settled worker"
    item = settle_items(state).get(worker)
    if item is not None:
        return (f"item {item['number']} gives the settle of {worker} to the user; never reuse a worker that "
                "the user settles")
    # A new brief replaces the user's talk or answer in the thread (#868).
    waiting = thread_items(state, worker, {other["name"] for other in others if not other.get("cancelled")})
    if waiting:
        return (f"{worker} waits on the user for {waiting_numbers(waiting)}; give {task['name']} to an idle worker "
                f"or a new thread, or reuse the thread after done {' '.join(str(item['number']) for item in waiting)}")
    return None


def thread_worktree(state: dict, worker: str, task: dict) -> str | None:
    """Return the worktree of a reused thread: the last path of the task that started on it last (#602)."""
    latest = max(worker_tasks(state, worker, task), key=lambda other: other["started"] or "", default=None)
    return ((latest.get("worktrees") or [None])[-1]) if latest else None


def change_task_start(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED,), "task start")
    reason = start_refusal(state, task)
    if reason:
        raise Refused(reason)
    worker = worker_link(args.worker)
    reason = reuse_refusal(state, worker, task)
    if reason:
        raise Refused(reason)
    # A reused idle worker keeps working in its worktree (#602).
    worktree = worktree_path(args.worktree) if args.worktree else thread_worktree(state, worker, task)
    task["worker"] = worker
    task["branch"] = link(args.branch, "branch") if args.branch else None
    # A task that failed to start keeps the path of the failed thread.
    add_worktree(task, worktree)
    task["started"] = time
    event = move(task, RUNNING, time, worker=task["worker"], branch=task["branch"], worktree=worktree)
    # T3 settles a delegated worker when its turn ends, unless the thread is pinned (#668).
    return (f"{task['name']} is running. Pin its worker with t3_thread_organize."
            f"{note_new_thread(state, worker, task, time, event)}{due_rules(state, 'task-start')}"), event


def change_task_start_failed(state, args, time):
    """Record a thread that did not start for a task (#602). A running task is planned again."""
    task = find_task(state, args.name)
    require(task, (PLANNED, RUNNING), "task start-failed")
    if task["prs"]:
        raise Refused(f"{task['name']} has a PR, so its worker started")
    thread = worker_link(args.thread) if args.thread else None
    if task["state"] == RUNNING:
        if thread and thread != task["worker"]:
            raise Refused(f"{task['name']} runs on {task['worker']}, not on {thread}")
        thread = task["worker"]
        task["worker"], task["branch"], task["started"] = None, None, None
        event = move(task, PLANNED, time, failed_thread=thread)
    else:
        event = {"task": task["name"], "from": PLANNED, "to": PLANNED, "failed_thread": thread}
    if not open_failed_starts(state):
        # A record that a started thread closed holds no failure of this outage.
        state["failed_starts"] = []
    # A failure after a new thread ends that thread's trial.
    state.pop("start_trial", None)
    state.setdefault("failed_starts", []).append({"task": task["name"], "thread": thread, "time": time})
    return f"{task['name']}: the thread start failed, and {task['name']} is planned. " + \
        failed_start_lines(state)[0], event


def change_task_worker(state, args, time):
    task = find_task(state, args.name)
    require(task, ACTIVE, "task worker")
    worker = worker_link(args.worker)
    reason = reuse_refusal(state, worker, task)
    if reason:
        raise Refused(reason)
    # A thread that other tasks record keeps its worktree, as in task start, so that cleanup keeps it.
    worktree = worktree_path(args.worktree) if args.worktree else thread_worktree(state, worker, task)
    old, task["worker"] = task["worker"], worker
    # The replaced worker's path stays: the close-out reads its sessions too (#556).
    add_worktree(task, worktree)
    event = {"task": task["name"], "from": task["state"], "to": task["state"], "old_worker": old,
             "worker": task["worker"], "worktree": worktree}
    # The thread is this task's now (#633): each accepted or cancelled task that records it has no thread
    # of its own to settle, so it is settled here, also before its batch's close-out, and no due line names
    # it. closeout_lines still reads its worker, worktrees, and PRs.
    taken = [other for other in worker_tasks(state, worker, task)
             if other["state"] in (VERIFIED, CLOSED_OUT, CANCELLED)]
    for other in taken:
        other["state"], other["changed"] = SETTLED, time
    if taken:
        event["settled"] = [other["name"] for other in taken]
    taken_text = "".join(f" {other['name']} is settled: {task['name']} took its thread." for other in taken)
    trial = note_new_thread(state, task["worker"], task, time, event)
    return (f"{task['name']} has a new worker: pin it with t3_thread_organize. Unpin and settle the replaced "
            f"worker now: {old}{taken_text}{trial}"), event


def one_word(value: str, what: str) -> str:
    if not value or any(char.isspace() for char in value):
        raise Refused(f"the {what} must be one word; got {value!r}")
    return value


def instance_drivers() -> dict | None:
    """Return the driver of each provider instance in the T3 settings file, or None when the file cannot be read
    (#828)."""
    try:
        records = codex_usage.settings_records(codex_usage.settings_file())
    except codex_usage.NotRead:
        return None
    return {instance: record["driver"] for instance, record in records.items()
            if isinstance(record, dict) and isinstance(record.get("driver"), str)}


def instance_kind(instance: str, drivers: dict | None) -> str | None:
    """Return the kind of a provider instance: its driver in `drivers`, or without one, the step kind that its ID
    starts with (#756, #828)."""
    if drivers is not None and instance in drivers:
        return drivers[instance]
    return next((kind for kind in ROUTE_LABELS if instance.casefold().startswith(kind.casefold())), None)


def route_left(flags: list, drivers: dict | None) -> list[str]:
    """Return the steps of the flag route that no flag of `flags` ran on (#756): a flag on a Codex instance, by the
    driver in `drivers` (#828), or on SONNET."""
    used = {CODEX_KIND for flag in flags if instance_kind(flag["instance"], drivers) == CODEX_KIND}
    used |= {CLAUDE_KIND for flag in flags if flag["model"].casefold().startswith(SONNET)}
    return [kind for kind in ROUTE_LABELS if kind not in used]


def checked_flag(state: dict, args) -> tuple[dict, str, str]:
    """Return the task of a flag, and the instance and model of its worker; refuse a flag that task flag cannot
    record (#756)."""
    task = find_task(state, args.name)
    require(task, ACTIVE, "task flag")
    instance, model = one_word(args.instance, "providerInstanceId"), one_word(args.model, "model")
    flagged = worker_flag(state, task["worker"])
    if flagged is not None:
        raise Refused(f"{task['worker']} is flagged already (flag {flagged[1]} of {flagged[0]['name']}): send "
                      "nothing more to it. Start the next worker as the flag route says, and run task worker "
                      f"{task['name']} <new link> --worktree <path>")
    return task, instance, model


def task_flag_usage(folder: str, args) -> tuple[str, list, dict, list[str]] | None:
    """Return the worker of the flag, the tiers, the Codex usage of their instances, and the lines on the reads for
    the Codex step of the flag route. Return None when the change would refuse the flag, or its route has no Codex
    step or no tiers (#784). The read takes up to about 25 seconds, 20 for the replies and 5 for the stop of the
    app servers (#828), and the hook waits on the state lock, so the read runs before the lock. The state file is
    replaced in one step, so a read of it without the lock sees a whole file; the locked change checks the flag
    again, refuses it when the worker changed, and uses the tiers that were read."""
    try:
        state = load(folder)
        check_owner(state)
        task, instance, model = checked_flag(state, args)
        tiers = load_tiers()[0]
    except (OSError, ValueError, Refused):
        return None
    flags = task.get("flags", []) + [{"instance": instance, "model": model}]
    if tiers is None or CODEX_KIND not in route_left(flags, instance_drivers()):
        return None
    return (task["worker"], tiers, *codex_usage.read_tiers(tiers))


def route_step(kind: str, tiers: list | None, usage: dict | None, drivers: dict | None) -> str:
    """Return a step of the flag route: its tier targets in tier order, or without one, the driverKind to find in
    orchestrator_capabilities (#756). A target belongs to the step of its kind, by the driver in `drivers` (#828).
    With `usage`, the Codex targets of each tier come in order of weekly headroom, each with its usage note, as in
    dispatch (#784)."""
    if kind == CODEX_KIND and usage is not None:
        tiers = [codex_usage.order(tier, usage) for tier in tiers or []]
    targets = []
    for target in (target for tier in tiers or [] for target in tier):
        if instance_kind(target["providerInstanceId"], drivers) != kind:
            continue
        if kind == CLAUDE_KIND:
            options = {key: value for key, value in target.get("options", {}).items() if key in SONNET_OPTIONS}
            target = {"providerInstanceId": target["providerInstanceId"], "model": SONNET,
                      **({"options": options} if options else {})}
        targets.append(tier_entry(target, usage if kind == CODEX_KIND else None))
    if targets:
        where = "; ".join(targets)
    elif kind == CODEX_KIND:
        where = f"a provider instance of driverKind {kind} in orchestrator_capabilities, with its first model"
    else:
        where = f"{SONNET} on a provider instance of driverKind {kind} in orchestrator_capabilities"
    return f"{ROUTE_LABELS[kind]}: {where}, with line 1 in {LINE_ONE[kind]}."


def change_task_flag(state, args, time):
    """Record a flag of the worker of a task, and print the rest of the flag route (#756).

    A worker is flagged once: a rephrased request in its thread is the same flagged session. A step of the route
    is used when a flag of the task ran on it, so a worker that started on Codex or Sonnet skips that step. When
    no step is left, the task waits on the user.
    """
    task, instance, model = checked_flag(state, args)
    name, worker = task["name"], task["worker"]
    flags = task.get("flags") or []
    # run_change reads the tiers and the Codex usage before it takes the lock (#784). The instance and model name
    # the worker of that read: a worker that the lead replaced during the read is not the flagged one.
    read, tiers, usage, usage_lines = getattr(args, "usage", None) or (worker, None, None, [])
    if read != worker:
        raise Refused(f"the worker of {name} changed during the Codex usage read, from {read} to {worker}: run "
                      f"task flag again with the instance and model of the worker that was flagged")
    note = None
    if usage is None:
        try:
            tiers = load_tiers()[0]
        except Refused as error:
            note = f"Tiers: {error}. Until the user fixes it, the flag route works as without a tiers file."
    task["flags"] = flags + [{"worker": worker, "instance": instance, "model": model, "time": time}]
    drivers = instance_drivers()
    steps = route_left(task["flags"], drivers)
    event = {"task": name, "from": task["state"], "to": task["state"], "flag": len(task["flags"]),
             "worker": worker, "instance": instance, "model": model, "next": steps[0] if steps else "user"}
    lines = [f"{name}: flag {len(task['flags'])} recorded: {model} on {instance}, worker {worker}. Send nothing "
             "more to that thread."]
    if steps:
        lines.append(f"Flag route of {name}, from its next step:")
        lines += [f"{number}. {route_step(kind, tiers, usage, drivers)}" for number, kind in enumerate(steps, 1)]
        lines += [f"{len(steps) + 1}. The user: run wait --task {name}.", ROUTE_END.format(name=name)]
        if note:
            lines.append(note)
        if CODEX_KIND in steps:
            lines += usage_lines
    else:
        item = add_item(state, time, body=ROUTE_USED_UP, task=task)
        event["item"] = item["number"]
        lines.append(f"Flag route of {name}: used up, so {name} waits on the user. Item {item['number']} added: "
                     f"{item_text(item)}")
    return "\n".join(lines), event


def next_place(state: dict) -> int:
    """Return the next place in a merge order (#660), and count it. A state from before #660 starts at 1."""
    place = state.get("next_place", 1)
    state["next_place"] = place + 1
    return place


def merge_order(state: dict, package: str) -> list[tuple[dict, dict]]:
    """Return the open PRs of `package`, with their tasks, in merge order (#660). A PR of a cancelled task
    has no place."""
    prs = [(task, pr) for task in state["tasks"] if task["state"] != CANCELLED for pr in task["prs"]
           if not pr["merged"] and pr.get("package") == package]
    return sorted(prs, key=lambda item: item[1]["place"])


def order_text(state: dict, package: str) -> str:
    """Return the merge order of `package`, such as "#5 (a), #7 (b)"."""
    return ", ".join(f"#{pr['number']} ({task['name']})" for task, pr in merge_order(state, package))


def change_task_pr(state, args, time):
    task = find_task(state, args.name)
    require(task, ACTIVE + (MERGED,), "task pr")
    if args.package is not None and not PACKAGE.fullmatch(args.package):
        raise Refused("a package name has letters, digits, and . _ @ / -, at most 64 characters")
    recorded = next((pr for pr in task["prs"] if pr["number"] == args.number), None)
    if recorded is not None and args.package is not None and not recorded["merged"] and not recorded.get("package"):
        # A PR recorded without a package joins the end of the merge order (#660).
        recorded["package"], recorded["place"] = args.package, next_place(state)
        return (f"{task['name']}: PR #{args.number} is in the merge order of {args.package}: "
                f"{order_text(state, args.package)}.", {"task": task["name"], "pr": args.number,
                                                         "package": args.package})
    if args.number < 1 or recorded is not None:
        raise Refused(f"PR #{args.number} is not a new positive PR number for {task['name']}")
    pr = {"number": args.number, "commit": None, "merged": None}
    message = f"{task['name']}: PR #{args.number} is open."
    if args.package is not None:
        # The PRs of one package raise the same versions, so each merge makes the others conflict (#660).
        pr["package"], pr["place"] = args.package, next_place(state)
    task["prs"].append(pr)
    event = move(task, PR_OPEN, time, pr=args.number)
    if args.package is not None:
        event["package"] = args.package
        message += f" Merge order of {args.package}: {order_text(state, args.package)}."
    return message, event


def change_task_later(state, args, time):
    """Move an open PR to the end of the merge order of its package (#660), such as a PR that waits on the
    user, so that the next PR can merge."""
    task = find_task(state, args.name)
    pr = next((pr for pr in task["prs"] if pr["number"] == args.number and not pr["merged"]), None)
    if pr is None or task["state"] == CANCELLED:
        raise Refused(f"PR #{args.number} is not an open PR of {task['name']}")
    if not pr.get("package"):
        raise Refused(f"PR #{args.number} has no package, so it has no merge order; add it with task pr "
                      f"{task['name']} {args.number} --package <name>")
    pr["place"] = next_place(state)
    package = pr["package"]
    return (f"PR #{args.number} is last in the merge order of {package}: {order_text(state, package)}.",
            {"task": task["name"], "pr": args.number, "package": package, "to": "last"})


def change_task_merged(state, args, time):
    task = find_task(state, args.name)
    require(task, (PR_OPEN,), "task merged")
    pr = next((pr for pr in task["prs"] if pr["number"] == args.number), None)
    if pr is None or pr["merged"]:
        raise Refused(f"PR #{args.number} is not an open PR of {task['name']}")
    if not COMMIT.fullmatch(args.commit):
        raise Refused("a commit is 7 to 40 lowercase hexadecimal characters")
    pr["commit"], pr["merged"] = args.commit, time
    new = MERGED if all(item["merged"] for item in task["prs"]) else PR_OPEN
    event = move(task, new, time, pr=args.number, commit=args.commit)
    message = f"{task['name']}: PR #{args.number} merged; the task is {new}."
    order = merge_order(state, pr["package"]) if pr.get("package") else []
    if order:
        after, after_pr = order[0]
        message += (f" Next in the merge order of {pr['package']}: #{after_pr['number']} ({after['name']}). "
                    f"Resume only its worker, {worker_text(after)}, to rebase once and merge; the others wait. "
                    f"{REBASE_CHECKS}")
    return message + due_rules(state, "task-merged"), event


def check_runs(task: dict) -> list[str]:
    """Read the matt-automode run states in the worktrees that `task` records, and return a note for each open
    run of its worker's thread that finish cannot end. Refuse an open run of that thread with the records of
    phases 1 to 3, and a run state that cannot be read. A missing worktree holds no run state."""
    # Imported here, so that the hook, which imports this script, does not load it.
    import matt_automode

    notes = []
    if not task["worker"]:
        return notes
    for worktree in task.get("worktrees") or []:
        if not os.path.isdir(worktree):
            continue
        runs = []
        try:
            for folder in planning_folder.list_folders(worktree):
                path = os.path.join(folder, matt_automode.STATE_FILE)
                try:
                    os.lstat(path)
                except FileNotFoundError:
                    continue
                except OSError as error:
                    # A folder that cannot be searched can hide a run state, so it fails closed.
                    raise matt_automode.Refused(f"cannot read the run state {path}: {error}") from None
                runs.append((path, matt_automode.load(folder)))
        except (planning_folder.Failed, matt_automode.Refused) as error:
            raise Refused(f"{task['name']}: {error}. Ask its worker {worker_text(task)} to fix it, then run task "
                          "verified again.") from None
        for path, run in runs:
            owner = run.get("owner")
            if run.get("finished") or not isinstance(owner, str) or not same_thread(task["worker"], owner):
                continue
            missing = matt_automode.first_missing(run)
            if missing is None:
                raise Refused(f"{task['name']}: the matt-automode run {path} of its worker {worker_text(task)} has "
                              f"no finish time. {FINISH_RUN}")
            notes.append(f"The matt-automode run {path} of its worker has no finish time and no record of phase "
                         f"{matt_automode.PHASE_NUMBER[missing]} {missing}, so finish cannot end it.")
    return notes


def change_task_verified(state, args, time):
    task = find_task(state, args.name)
    if task["state"] == PR_OPEN:
        raise Refused(f"{task['name']} has an open PR; verify it after task merged")
    if task["state"] == RUNNING and task["prs"]:
        raise Refused(f"{task['name']} has a PR that is not merged")
    require(task, (RUNNING, MERGED), "task verified")
    name = task["name"]
    if args.no_pr and task["prs"]:
        raise Refused(f"{name} has a recorded PR; --no-pr is for a task that makes no PR")
    if task["state"] == RUNNING and not args.no_pr:
        # A lead verified four running tasks whose workers had merged PRs, so the state recorded none (#631).
        raise Refused(f"{name} is running with no recorded PR. Record each PR with task pr {name} <n>, "
                      f"and its merge with task merged {name} <n> <commit>, then verify it. For a task that "
                      "makes no PR, such as a read-only check, add --no-pr.")
    recommend_lines = worker_recommendations(task, args.recommend, args.decisions)
    notes = check_runs(task)
    event = move(task, VERIFIED, time, decisions=args.decisions)
    if args.no_pr:
        event["no_pr"] = True
    message = f"{task['name']} is verified."
    times = task_times(args.folder, state, parse_time(time)).get(name)
    if times:
        message += f" Time: {time_text(times)}."
    message += "".join(f" {note}" for note in notes)
    # The user still talks with the worker of a talk task after its report (#854).
    talk = bool(task.get("talk") and task["worker"])
    # T3 settles an unpinned worker, also while an item of its task waits on the user (#679).
    waits = bool(args.decisions or talk or waiting_items(state, task))
    if task["worker"] and not waits:
        # The worker waits on the user no more, so T3 may settle it (#668).
        message += f" Unpin its worker {task['worker']} with t3_thread_organize."
    if task["kind"] == "closeout":
        closed = [other for other in batch_tasks(state, task["batch"])
                  if other["state"] == VERIFIED and other["kind"] != "closeout"]
        for other in closed:
            other["state"], other["changed"] = CLOSED_OUT, time
        event["closed_out"] = [other["name"] for other in closed]
        message += f" Batch {task['batch']} is closed out: {', '.join(event['closed_out']) or 'no task'}."
    if args.decisions:
        # The report's numbered decisions wait on the user until the lead runs done (#567).
        item = add_item(state, time, task=task, decisions=args.decisions, recommend_lines=recommend_lines)
        event["item"] = item["number"]
        message += f" Item {item['number']} added: {item_text(item)}"
    if talk:
        # Only the user ends the talk, so the item keeps the worker pinned until done.
        item = add_item(state, time, body=TALK_ITEM, task=task)
        event["talk_item"] = item["number"]
        message += f" Item {item['number']} added: {item_text(item)}"
    if task["worker"] and waits:
        waiting = waiting_items(state, task)
        verb = "waits" if len(waiting) == 1 else "wait"
        message += (f" Keep its worker pinned while {waiting_numbers(waiting)} {verb} on the user: done of the "
                    "last waiting item tells you to unpin it.")
    return message, event


def check_decisions(args) -> None:
    """Refuse a task verified without a count of the report's decisions, or with one count for several
    tasks (#567). The script cannot read a report, so the lead gives the count."""
    if args.decisions is None:
        raise Refused("task verified needs --decisions N: the number of decisions that its report numbers "
                      "for the user, or 0")
    if args.decisions < 0:
        raise Refused("the number of decisions is 0 or more")
    if args.decisions and len(set(args.name)) > 1:
        raise Refused("a count above 0 takes one task name: verify each task with decisions by itself")


def change_task_settled(state, args, time):
    task = find_task(state, args.name)
    reason = settle_refusal(state, task)
    if reason:
        raise Refused(reason)
    return f"{task['name']} is settled.", move(task, SETTLED, time)


def change_task_cancel(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED, PAUSED) + ACTIVE, "task cancel")
    task["cancelled"] = True
    if task["worker"] is None:
        return (f"{task['name']} is cancelled. It has no worker: run task settled {task['name']}.",
                move(task, CANCELLED, time))
    return (f"{task['name']} is cancelled. Unpin and settle its worker: {task['worker']}",
            move(task, CANCELLED, time))


def change_task_pause(state, args, time):
    task = find_task(state, args.name)
    require(task, (PLANNED,), "task pause")
    return f"{task['name']} is paused.", move(task, PAUSED, time)


def change_task_resume(state, args, time):
    task = find_task(state, args.name)
    require(task, (PAUSED,), "task resume")
    return f"{task['name']} is planned again.", move(task, PLANNED, time)


def change_wait_settles(state, args, time):
    """Give the settle of a task's worker to the user, when T3 refused it (#633).

    The task keeps its state, so that cleanup keeps its worktree while the thread is open. While the item
    waits, no due line settles the worker; done records the task as settled.
    """
    if args.task or args.decisions is not None or args.link or args.recommend:
        raise Refused("a settle item takes only a text: it points to the worker's thread")
    task = find_task(state, args.settles)
    reason = settle_refusal(state, task)
    if reason:
        raise Refused(reason)
    name = task["name"]
    if not task["worker"]:
        raise Refused(f"{name} has no worker: run task settled {name}")
    open_item = settle_items(state).get(task["worker"])
    if open_item is not None:
        raise Refused(f"item {open_item['number']} already gives the settle of {name} to the user")
    body = item_body(args.text) if args.text is not None else "Settle the worker thread"
    item = add_item(state, time, body=body, task=task, settles=True)
    number = item["number"]
    return (f"Item {number} added: {item_text(item)} Run done {number} when the user settled the thread; "
            f"done records {name} as settled."), {"item": number, "to": "open", "task": name, "settles": True}


def change_wait_answer_in(state, args, time):
    """Add an item that the user answers in a worker's thread (#611).

    The waiting list prints the item in its own section, whose heading tells the user to answer in the worker's
    thread, with its number, so that the user can name it (#783); a due line tells the lead when to run done. An
    answer that the user gives elsewhere still reaches the worker as an approval relay (#727).
    """
    if args.task or args.decisions is not None or args.link or args.settles is not None:
        raise Refused("an --answer-in item takes only a text and --recommend: it points to the worker's thread")
    if args.text is None:
        raise Refused("an --answer-in item needs a text: the step and its exact commands")
    item = add_item(state, time, body=item_body(args.text), item_link=worker_link(args.answer_in),
                    recommend=lead_recommendation(args, "an --answer-in item"), answer_in=True)
    number = item["number"]
    return (f"Item {number} added: {item_text(item)} Ask the user to type the answer in that thread. Run done "
            f"{number} when the worker resumes."), {"item": number, "to": "open", "answer_in": item["link"]}


def change_wait(state, args, time):
    if args.answer_in is not None:
        return change_wait_answer_in(state, args, time)
    if args.settles is not None:
        return change_wait_settles(state, args, time)
    task = find_task(state, args.task) if args.task else None
    recommend_lines = []
    if task is not None:
        if args.text is not None or args.link:
            # The lead does not restate a worker's question (#554): it copies only the worker's Recommended lines.
            raise Refused("a worker item takes only --decisions and --recommend: it holds no text of the "
                          "worker's decisions, only the worker's Recommended lines, and it points to the "
                          "worker's thread")
        if not task["worker"]:
            raise Refused(f"{task['name']} has no worker; add the item without --task")
        recommend_lines = worker_recommendations(task, args.recommend, args.decisions)
    if args.text is None and task is None:
        raise Refused("give the item's text, or --task for a worker that waits")
    if args.decisions is not None and args.decisions < 1:
        raise Refused("the number of decisions is positive")
    # A finished task's worker may be unpinned, and T3 may have settled it (#679). A cancel ends the wait, and
    # a busy task keeps the thread pinned.
    pin = (f" Pin the worker of {task['name']} again with t3_thread_organize; when it is settled, unsettle it "
           "first.") if (task is not None and accepted(task) and not waiting_items(state, task)
                         and busy_task(state, task["worker"], task) is None) else ""
    item = add_item(state, time, body=item_body(args.text) if args.text is not None else None,
                    task=task, decisions=args.decisions,
                    item_link=link(args.link, "link") if args.link else None,
                    recommend=lead_recommendation(args, "an item without --task") if task is None else None,
                    recommend_lines=recommend_lines)
    number = item["number"]
    # An item without a link gives the user no child thread to open (#796). Some decisions have none, so the
    # item stays.
    unlinked = "" if item["link"] else (f" Item {number} has no thread link. When a worker's thread holds this "
                                        f"decision, run done {number} and add it again with --link <thread link>.")
    return f"Item {number} added: {item_text(item)}{pin}{unlinked}", {"item": number, "to": "open",
                                                                     "task": item["task"]}


def add_item(state: dict, time: str, body: str | None = None, task: dict | None = None,
             decisions: int | None = None, item_link: str | None = None,
             recommend: str | None = None, settles: bool = False, answer_in: bool = False,
             recommend_lines: list[str] | None = None) -> dict:
    """Add a waiting item. A worker item points to the worker's thread, and `recommend_lines` are the worker's
    Recommended lines (#800). They go in a field of their own: an older script reads "recommend" as one text.

    An item for a task that is verified, closed out, cancelled, or settled holds decisions of the
    worker's final report (#567), or the talk of a talk task (#854): no due line offers done for it, because
    only the user ends it. A settle item gives the settle of the task's worker to the user (#633); only the user
    ends it too. An --answer-in item waits for the user's answer in a worker's thread (#611).
    """
    if body is None:
        body = plural(decisions, "decision") if decisions else "waits on you"
    item = {"number": state["next_item"], "text": body, "task": task["name"] if task else None,
            "link": item_link or (task["worker"] if task else None), "decisions": decisions,
            "recommend": recommend, "opened": time}
    if recommend_lines:
        item["recommend_lines"] = recommend_lines
    if settles:
        item["settles"] = True
    elif answer_in:
        item["answer_in"] = True
    elif task is not None and task["state"] in DONE:
        item["from_report"] = True
    state["items"].append(item)
    state["next_item"] += 1
    return item


def worker_recommendations(task: dict, given: list[str] | None, decisions: int | None) -> list[str]:
    """Return the worker's Recommended lines of a worker item (#800): at most one for each decision, each
    copied word for word from the worker's report. A leading "Recommended:", in any case and with Markdown
    emphasis, is removed. The worker of a scientific task keeps the scientific detail, so its item takes none."""
    lines = given or []
    if lines and task["scientific"]:
        raise Refused(f"{task['name']} is scientific: its worker item takes no --recommend. The worker keeps the "
                      "scientific detail, and the item points to its thread")
    if len(lines) > (decisions or 0):
        raise Refused(f"a worker item takes at most one --recommend for each decision: {len(lines)} for "
                      f"{plural(decisions or 0, 'decision')}")
    return [text(line[match.end():] if (match := RECOMMENDED.match(line)) else line, "Recommended line")
            for line in lines]


def lead_recommendation(args, what: str) -> str | None:
    """Return the one --recommend of an item of the lead, or None. Only a worker item takes several (#800)."""
    if not args.recommend:
        return None
    if len(args.recommend) > 1:
        raise Refused(f"{what} takes one --recommend")
    return text(args.recommend[0], "recommendation")


def recommendations(item: dict) -> list[str]:
    """Return the Recommended lines of an item: the worker's lines of a worker item (#800), or the lead's one."""
    return item.get("recommend_lines") or ([item["recommend"]] if item["recommend"] else [])


def change_done(state, args, time):
    for item in state["items"]:
        if item["number"] == args.number:
            state["items"].remove(item)
            message, event = f"Item {args.number} is done.", {"item": args.number, "to": "done"}
            task = find_task(state, item["task"]) if item.get("settles") else None
            if task is not None and task["state"] != SETTLED:
                # The user settled the worker's thread (#633).
                task["state"], task["changed"] = SETTLED, time
                event["settled"] = task["name"]
                message += f" {task['name']} is settled."
            elif not item.get("settles"):
                message += unpin_after_wait(state, item)
            return message, event
    raise Refused(f"no waiting item {args.number}")


def unpin_after_wait(state: dict, item: dict) -> str:
    """Return the line that unpins the worker of a finished task when the done item was its last waiting item
    (#679), or "". A running task keeps its worker pinned, and so does a worker that a busy task runs on."""
    if item["task"]:
        task = next((other for other in state["tasks"] if other["name"] == item["task"]), None)
    elif item.get("answer_in"):
        task = next((other for other in reversed(state["tasks"]) if other["worker"] == item["link"]), None)
    else:
        return ""
    if (task is None or not task["worker"] or not accepted(task) or waiting_items(state, task)
            or busy_task(state, task["worker"], task)):
        return ""
    if task["state"] == SETTLED:
        # The lead unsettled and pinned the worker for a new item (wait --task).
        return f" Nothing of {task['name']} waits on the user: unpin and settle its worker {task['worker']} again."
    return (f" Nothing of {task['name']} waits on the user: unpin its worker {task['worker']} with "
            "t3_thread_organize.")


def change_decision_add(state, args, time):
    number, value = state["next_decision"], " ".join(args.text.split())
    label = DECISION_LABEL.match(value)
    if label:
        # A lead stored 33 decisions under IDs 14 below the labels in their texts (#614).
        if int(label.group(1)) != number:
            raise Refused(f"the decision starts with the label D{label.group(1)}, but its ID is D{number}. Give "
                          "the text without a label, and cite the ID that the script prints. When the user "
                          "numbers the decisions from another number, run decision start <N> first")
        # The ID replaces a label equal to it, which then does not count toward the limit.
        value = value[label.end():]
    decision = {"id": f"D{number}", "text": text(value, "decision"), "added": time}
    state["decisions"].append(decision)
    state["next_decision"] += 1
    return f"{decision['id']}: decision added.", {"decision": decision["id"], "to": "added"}


def change_decision_start(state, args, time):
    """Set the number of the next decision ID, so that the IDs continue the user's numbers (#642)."""
    if args.number < 1:
        raise Refused("a decision number is positive")
    # The number only moves forward, so that no two decisions, also a dropped one, have the same ID.
    if args.number < state["next_decision"]:
        raise Refused(f"the next decision is D{state['next_decision']}; decision start takes "
                      f"{state['next_decision']} or a higher number, so that no two decisions, also a dropped "
                      "one, have the same ID")
    state["next_decision"] = args.number
    return f"The next decision is D{args.number}.", {"next_decision": args.number}


def change_decision_drop(state, args, time):
    for decision in state["decisions"]:
        if decision["id"] == args.id:
            state["decisions"].remove(decision)
            return f"Decision {args.id} dropped.", {"decision": args.id, "to": "dropped"}
    raise Refused(f"no decision {args.id}")


def rule_lines(state: dict, when: str) -> list[str]:
    """Return a line for each user rule that `when` makes due (#786). A state from before #786 has no rules."""
    return [f"Rule {rule['id']}: {with_period(rule['text'])}" for rule in state.get("rules", [])
            if rule["when"] == when]


def due_rules(state: dict, when: str) -> str:
    """Return the rules that `when` makes due, each on its own line after a command's message, or nothing."""
    return "".join(f"\n{line}" for line in rule_lines(state, when))


def change_rule_add(state, args, time):
    """Add a user rule, with the step that makes it due (#786). A context summary dropped such a rule from a lead's
    decisions, which no step prints, and the lead missed it for 11 h."""
    number = state.get("next_rule", 1)
    rule = {"id": f"R{number}", "text": text(args.text, "rule"), "when": args.when, "added": time}
    state.setdefault("rules", []).append(rule)
    state["next_rule"] = number + 1
    return f"{rule['id']}: rule added.", {"rule": rule["id"], "when": args.when}


def change_rule_drop(state, args, time):
    for rule in state.get("rules", []):
        if rule["id"] == args.id:
            state["rules"].remove(rule)
            return f"Rule {args.id} dropped.", {"rule": args.id, "to": "dropped"}
    raise Refused(f"no rule {args.id}")


def run_change(args) -> str:
    """Make the change for each argument, then save once; a refusal of one argument saves nothing."""
    folder = require_lead()
    if args.label == "task verified":
        check_decisions(args)
        # task verified gives the time of each task from events.jsonl (#723).
        args.folder = folder
    if args.label == "task flag":
        args.usage = task_flag_usage(folder, args)
    key = SEVERAL.get(args.label)
    calls = ([argparse.Namespace(**{**vars(args), key: value}) for value in dict.fromkeys(getattr(args, key))]
             if key else [args])
    with locked(folder):
        state = load(folder)
        check_owner(state)
        time = utc_now()
        before = [item["number"] for item in state["items"]]
        results = [args.change(state, call, time) for call in calls]
        messages = [message for message, _ in results]
        if args.label == "task verified":
            messages += ready_lines(state)
        save(folder, state)
        for _, event in results:
            append_event(folder, {"time": time, "command": args.label, **event})
    output = " ".join(messages)
    if [item["number"] for item in state["items"]] != before:
        # Leads edited an earlier list by hand and got it wrong (#796): print the list that the turn ends with.
        output += "\n\n" + "\n".join(waiting_lines(state))
    return output


def require_lead() -> str:
    top = working_tree_top()
    folder = find_lead(top)
    if folder is not None:
        return folder
    try:
        others = other_lead_lines(top)
    except OSError as error:
        raise Refused(f"no lead state in this working tree; the worktrees could not be listed: "
                      f"{error}") from None
    if others:
        raise Refused("\n".join(["no lead state in this working tree. Lead states in other worktrees of this "
                                 "repository:", *others, CONTINUE]))
    raise Refused("no lead state in this working tree; run init <slug> first")


def cmd_finish(args) -> str:
    folder = require_lead()
    with locked(folder):
        state = load(folder)
        check_owner(state)
        open_tasks = [task["name"] for task in state["tasks"] if task["state"] != SETTLED]
        if open_tasks or state["items"]:
            items = [str(item["number"]) for item in state["items"]]
            raise Refused(f"not finished: tasks not settled: {', '.join(open_tasks) or 'none'}; "
                          f"items that wait: {', '.join(items) or 'none'}")
    shutil.rmtree(folder)
    # Only the user settles the lead thread (#645).
    return (f"Lead state deleted: {folder}. Leave this thread open: only the user settles or archives the lead "
            "thread.")


# Views.

def with_period(value: str) -> str:
    """Return the text with a period added, unless it already ends in ".", "?", or "!"."""
    return value if value.endswith((".", "?", "!")) else value + "."


def item_text(item: dict, recommend: bool = True) -> str:
    """Return a waiting item without its number. An --answer-in item starts with its worker link (#611).
    recommend=False leaves out the recommendation, which the waiting list prints on its own line."""
    answer_in = item.get("answer_in")
    if answer_in:
        line = f"In {thread_link(item['link'], 'worker thread')}: "
    else:
        line = f"[{item['task']}] " if item["task"] else ""
    line += with_period(item["text"])
    if item["decisions"] and not item["text"].endswith(("decision", "decisions")):
        line += f" Decisions: {item['decisions']}."
    if recommend:
        line += "".join(f" Recommended: {with_period(value)}" for value in recommendations(item))
    if item["link"] and not answer_in:
        label = f"{item['task']} thread" if item["task"] else "thread"
        line += f" {thread_link(item['link'], label)}"
    return line


def waiting_lines(state: dict) -> list[str]:
    """Return the waiting list. Each item is a bullet that keeps its number as text (#534): a
    Markdown renderer renumbers a numbered list from its first number.

    The items that the user answers in a worker's thread follow in their own section (#611), whose heading
    says where to answer. They keep their numbers, so that the user can name each item in a reply (#783): an
    answer given in the lead thread reaches the worker as an approval relay (#727). The header counts every
    item and comes first also when only such items wait, so that the lead's final message can always hold it
    (#796).
    """
    if not state["items"]:
        return ["Waiting on you: nothing."]
    items = [item for item in state["items"] if not item.get("answer_in")]
    typed = [item for item in state["items"] if item.get("answer_in")]
    lines = [f"Waiting on you ({len(state['items'])}):"]
    for item in items:
        lines += waiting_item_lines(f"- {item['number']}: ", item)
    if typed:
        lines += ["", TYPED_HEADER.format(count=len(typed))]
        for item in typed:
            lines += waiting_item_lines(f"- {item['number']}: ", item)
    return lines


def holds_waiting_list(state: dict, message: str) -> bool:
    """Return whether `message`, the final message of a lead's turn, holds the waiting list of `state` (#796),
    which t3_project_lead_hook.py checks at the end of each turn: the header with its count, the "Type in that
    thread" header when such an item waits, and for each item a line that starts with its number and a colon and
    holds its link as a whole link. Markdown emphasis, a heading mark, and a bullet do not count. Only the text
    that the user reads counts: no line of a code block, an HTML comment, or an HTML element."""
    lines = [(BULLET.sub("", LIST_MARKS.sub("", raw).strip().lstrip("#").strip()), raw)
             for raw in read_text_lines(message)]

    def starts(prefix: str, url: str | None = None) -> bool:
        return any(line.startswith(prefix) and (url is None or re.search(WHOLE_LINK.format(re.escape(url)), raw))
                   for line, raw in lines)

    if not state["items"]:
        return starts("Waiting on you: nothing.")
    typed_count = sum(1 for item in state["items"] if item.get("answer_in"))
    return (starts(f"Waiting on you ({len(state['items'])}):")
            and (not typed_count or starts(TYPED_HEADER.format(count=typed_count).split(":")[0] + ":"))
            and all(starts(f"{item['number']}:", item["link"]) for item in state["items"]))


def read_text_lines(message: str) -> list[str]:
    """Return the lines of Markdown `message` that a reader sees as text (#796): no line of a fenced code block,
    which a closing fence or the end of the message ends, and no HTML comment or HTML element."""
    lines, fence = [], None
    for line in message.splitlines():
        opening = CODE_FENCE.match(line)
        if fence is None and opening:
            fence = opening.group(1)
        elif fence is not None:
            closing = line.strip()
            if closing and set(closing) == {fence[0]} and len(closing) >= len(fence):
                fence = None
        else:
            lines.append(line)
    return HIDDEN_HTML.sub("", "\n".join(lines)).splitlines()


def waiting_item_lines(bullet: str, item: dict) -> list[str]:
    """Return the bullet line of a waiting item and, for each recommendation, a Recommended line below it: the
    user can answer "go with recommended", and an approval relay cites the answer (#693). A worker item has
    one line for each decision that the worker's report recommends (#800)."""
    return [bullet + item_text(item, recommend=False)] + [f"  Recommended: {with_period(value)}"
                                                          for value in recommendations(item)]


def read_history(folder: str) -> list[dict]:
    """Return the events of events.jsonl, each with its time as `at`. A line that is no JSON object with a UTC
    time is left out, and a file that cannot be read gives none."""
    try:
        with open(os.path.join(folder, EVENTS_FILE), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, ValueError):
        return []
    events = []
    for line in lines:
        try:
            event = json.loads(line)
            event["at"] = parse_time(event["time"])
        except (ValueError, KeyError, TypeError, RecursionError):
            continue
        events.append(event)
    return events


def task_times(folder: str, state: dict, now: datetime.datetime) -> dict[str, tuple[int, int]]:
    """Return, for each started task, its minutes from its start to now, or to its verified or cancelled time,
    and the minutes in which at least one of its items waited on the user (#723).

    events.jsonl keeps the items that done removed. An item counts for its task, and an --answer-in item for
    the task whose worker held that thread then: from the task start or task worker that recorded the thread
    to the next one. Only the time of the task counts, and overlapping items count once. An item that still
    waits ends now; an item that waits no more and has no done line counts for nothing. A settle item does not
    count, as in waiting_items.
    """
    opened, ended, workers, finished = {}, {}, {}, {}
    for event in read_history(folder):
        command, name = event.get("command"), event.get("task")
        if command == "wait" and event.get("to") == "open" and not event.get("settles"):
            opened[event.get("item")] = (event["at"], name, event.get("answer_in"))
        elif command == "done" and event.get("to") == "done":
            ended[event.get("item")] = event["at"]
        elif command in ("task start", "task worker", "task start-failed"):
            # A failed start records no worker: the task has none until its next start.
            workers.setdefault(name, []).append((event["at"], event.get("worker")))
        elif command in ("task verified", "task cancel"):
            finished[name] = event["at"]
    # An item that waits has its time in the state too, also when events.jsonl lost its line.
    waiting = {item["number"] for item in state["items"]}
    for item in state["items"]:
        if not item.get("settles"):
            opened.setdefault(item["number"], (parse_time(item["opened"]), item["task"],
                                               item["link"] if item.get("answer_in") else None))
    times = {}
    for task in state["tasks"]:
        if not task.get("started"):
            continue
        start = parse_time(task["started"])
        end = (now if task["state"] in ACTIVE + (MERGED,)
               else finished.get(task["name"], parse_time(task["changed"])))
        changes = workers.get(task["name"]) or [(start, task["worker"])]
        held = [(since, until, worker) for (since, worker), (until, _) in zip(changes, changes[1:] + [(end, None)])]
        spans = []
        for number, (begin, name, link) in opened.items():
            stop = ended.get(number, now if number in waiting else None)
            if stop is None:
                continue
            if name == task["name"]:
                spans.append((begin, stop))
            elif link:
                spans += [(max(begin, since), min(stop, until)) for since, until, worker in held if worker == link]
        waited, reach = datetime.timedelta(), start
        for begin, stop in sorted(spans):
            begin, stop = max(begin, reach), min(stop, end)
            if stop > begin:
                waited, reach = waited + (stop - begin), stop
        times[task["name"]] = (minutes(end - start), minutes(waited))
    return times


def minutes(delta: datetime.timedelta) -> int:
    return int(max(delta.total_seconds(), 0) // 60)


def time_text(times: tuple[int, int]) -> str:
    return f"{times[0]} min, {times[1]} min of it waiting on the user"


def task_line(task: dict, times: dict[str, tuple[int, int]], compact: bool = False) -> str:
    """Return the line of a task in a view. The `compact` line of start holds only the name, batch, state, times,
    issues, PRs, and branch (#842): each start printed the title and worker link of each running task, and a long
    lead session compacted often."""
    kind = "" if task["kind"] == "work" else f", {task['kind']}"
    of = f" of {task['of']}" if task["of"] else ""
    line = f"- {task['name']} (batch {task['batch']}{kind}{of}) {task['state']}"
    if task["name"] in times:
        line += f", {time_text(times[task['name']])}"
    line += "." if compact else f": {with_period(task['title'])}"
    if task["scientific"] and not compact:
        line += " Scientific."
    if task.get("talk") and not compact:
        line += " The user talks with its worker."
    if task["issues"]:
        line += " Issues: " + " ".join(f"#{issue}" for issue in task["issues"]) + "."
    if task["after"] and not compact:
        line += f" After: {', '.join(task['after'])}."
    if task["prs"]:
        line += " PRs: " + ", ".join(f"#{pr['number']} {'merged' if pr['merged'] else 'open'}"
                                     for pr in task["prs"]) + "."
    if task["branch"]:
        line += f" Branch: {task['branch']}."
    if compact:
        return line
    if task["worker"] and task["state"] != SETTLED:
        line += f" Worker: {worker_text(task)}"
    return line


def failed_start_lines(state: dict) -> list[str]:
    """Return the line on the open failed thread starts, or none (#602).

    T3 shows a failed start only after its start limit of 10 minutes, and a lead that kept starting new
    threads stalled four tasks for 35 to 50 minutes each.
    """
    failed = open_failed_starts(state)
    if not failed:
        return []
    tasks = ", ".join(dict.fromkeys(record["task"] for record in failed))
    threads = " ".join(dict.fromkeys(thread_link(record["thread"], f"{record['task']} thread")
                                     for record in failed if record.get("thread")))
    idle = " ".join(thread_link(worker, f"idle worker {number}")
                    for number, worker in enumerate(idle_workers(state), 1))
    idle = idle or "none: tell the user, and add the cause with wait"
    trial = state.get("start_trial")
    if trial:
        end = (f"The new thread of {trial['task']}, recorded at {trial['time']}, closes this line at "
               f"{trial_end(trial):%Y-%m-%dT%H:%M:%SZ} unless it fails to start; start no other new thread.")
    else:
        end = ("After the fix, a new thread closes this line once T3's start limit of 10 minutes passes "
               "without a failure.")
    return [f"A thread start failed for {tasks}, first at {failed[0]['time']}"
            + (f"; failed threads: {threads}" if threads else "")
            + ". Start no new thread until the cause is fixed. Give each next task to an idle worker: "
            "t3_thread_send to its thread with freshContext true and the brief, then task start <name> <its "
            f"link>. Ask an idle worker to find the cause. Idle workers: {idle}. {end}"]


def due_lines(state: dict, compact: bool = False) -> list[str]:
    """Return the due lines; `compact`, for start, gives the count of paused tasks in place of their names."""
    # Only the owner can act on the takeover due line.
    lines = [TAKEOVER_LINE] if state.get("takeover_due") and current_thread() == state.get("owner") else []
    lines += failed_start_lines(state)
    if not state["outcome"]:
        # A wake after the discovery worker reports leads to the discover step, not to verify; after
        # the report, only the user starts the work (#545).
        if any(task["name"] == DISCOVERY_TASK and accepted(task) for task in state["tasks"]):
            lines.append("No outcome yet, and discover is verified: start no second discovery. Wait until "
                         "the user names the work.")
        else:
            lines.append("No outcome yet: run t3_project_lead.py discover.")
    for batch in sorted({task["batch"] for task in state["tasks"]}):
        if needs_closeout(state, batch):
            prs = " ".join(f"#{pr['number']}" for pr in merged_prs(state, batch))
            # The settles come before the close-out (#820).
            next_step = ("Settle its workers that the due lines below name, then run" if settles_due(state, batch)
                         else "Run")
            lines.append(f"Batch {batch}: every task is verified; merged PRs {prs}. {next_step} "
                         "t3_project_lead.py closeout.")
    lines += ready_lines(state)
    # One line for each package with more than one open PR (#660): each merge makes the others conflict.
    packages = dict.fromkeys(pr["package"] for task in state["tasks"] for pr in task["prs"] if pr.get("package"))
    for package in packages:
        order = merge_order(state, package)
        if len(order) > 1:
            first, first_pr = order[0]
            lines.append(f"Merge order of {package}: {order_text(state, package)}. Resume only the worker of "
                         f"#{first_pr['number']}, {worker_text(first)}, to merge; the others do not rebase until "
                         f"their turn. {REBASE_CHECKS} For a PR that cannot merge now, run task later <name> "
                         "<number>.")
    # One line for all paused tasks, so that the view does not grow with them (#555).
    paused = [task["name"] for task in state["tasks"] if task["state"] == PAUSED]
    if paused:
        # start gives the count (#707): a due line that named 28 paused tasks made a lead cut the output.
        names = ", ".join(paused)
        if compact:
            names = f"{len(paused)} tasks; show lists them" if len(paused) > 1 else "1 task; show lists it"
        lines.append(f"Paused: {names}. Run task resume <name>... to plan them again, or task cancel <name>.")
    for task in state["tasks"]:
        if task["state"] == SETTLED:
            continue
        if settle_due(state, task):
            runner = busy_task(state, task["worker"], task) if task["worker"] else None
            if runner is not None:
                lines.append(f"Run task settled {task['name']}, and keep its worker's thread: "
                             f"{runner['name']} runs on it now: {worker_text(runner)}")
            elif task["worker"]:
                lines.append(f"Unpin and settle the worker of {task['name']}, then run task settled "
                             f"{task['name']}: {worker_text(task)}")
            else:
                lines.append(f"{task['name']} has no worker: run task settled {task['name']}.")
        if task["kind"] == "check" and task["state"] in ACCEPTED:
            target = find_task(state, task["of"])
            if target["state"] not in DONE:
                line = (f"Check {task['name']} is verified: run task verified {target['name']} --decisions <N> "
                        "when its verdict passes.")
                if target["state"] == RUNNING and not target["prs"]:
                    # task verified refuses a running task with no recorded PR (#631).
                    line += (" Record its PRs first with task pr and task merged, or add --no-pr when it makes "
                             "no PR.")
                lines.append(line)
    tasks = {task["name"]: task for task in state["tasks"]}
    for item in state["items"]:
        if item.get("answer_in"):
            lines.append(f"Item {item['number']} waits for the user's answer in "
                         f"{thread_link(item['link'], 'worker thread')}: run done {item['number']} when that "
                         "worker resumes.")
        task = tasks.get(item["task"])
        only_user = item.get("from_report") or item.get("settles")
        if task is not None and task["state"] in DONE and not only_user:
            lines.append(f"Item {item['number']}: task {task['name']} is {task['state']}. Run done "
                         f"{item['number']}, or keep it.")
    active = [task for task in state["tasks"] if task["state"] in ACTIVE]
    # A planned task counts only when it can start (#791): one that waits for a waiting task wakes no one.
    if (state["outcome"] and active and not any(can_start(state, task) for task in state["tasks"])
            and all(worker_waits(state, task) for task in active)):
        lines.append(NO_WAKE)
    # A lead state without an outcome has not started its work: a settled discovery task is not the end.
    if (state["outcome"] and state["tasks"] and not state["items"]
            and all(task["state"] == SETTLED for task in state["tasks"])):
        # The report step holds the rule for each decision that only the user can make (#567).
        lines.append("Every task is settled and nothing waits. Add each decision that only the user can make "
                     "with wait, as t3_project_lead.py report says; then run t3_project_lead.py finish.")
    return lines


def is_owner(state: dict) -> bool:
    """Return whether this thread owns the lead state; a state without an owner has none."""
    return current_thread() == (state.get("owner") or None)


def header_lines(state: dict, folder: str, time: str) -> list[str]:
    """Return the lines that each view prints before its tasks."""
    lines = [f"Lead state: {state['slug']}, {folder}", f"Owner: {state.get('owner') or 'none'}"]
    if not is_owner(state):
        lines.append(NOT_OWNER)
    return lines + [f"Now: {time}", f"Outcome: {state['outcome'] or '(none)'}",
                    f"Criteria: {state['criteria'] or '(none)'}"]


def report_lines(state: dict, folder: str) -> list[str]:
    """Return what the report step prints after its text: the Running lines with the worker links (#842), and the
    waiting list, after the line of a thread that does not own the lead state (#796)."""
    running = [f"- {task['name']} {task['state']}: {worker_text(task) if task['worker'] else 'no worker'}"
               for task in state["tasks"] if task["state"] in ACTIVE]
    return (([] if is_owner(state) else [NOT_OWNER, ""]) + (["Running:", *running, ""] if running else [])
            + waiting_lines(state))


def end_lines(state: dict, compact: bool = False, more_due: list[str] | None = None) -> list[str]:
    """Return the due lines, then `more_due`, and the waiting list, which each view prints last."""
    due = due_lines(state, compact) + (more_due or [])
    lines = ["Due:", *(f"- {line}" for line in due)] if due else []
    # The empty line ends the list above, so that Markdown does not join the waiting list to it.
    return lines + [""] + waiting_lines(state)


def view_lines(state: dict, folder: str) -> list[str]:
    """Return the full view that `show` prints: every task that is not closed out or settled, and
    every decision."""
    time = utc_now()
    times = task_times(folder, state, parse_time(time))
    lines = header_lines(state, folder, time) + ["Tasks:"]
    shown = [task for task in state["tasks"] if task["state"] not in (CLOSED_OUT, SETTLED)]
    lines += [task_line(task, times) for task in shown] or ["- (none)"]
    closed = sum(task["state"] == CLOSED_OUT for task in state["tasks"])
    if closed:
        lines.append(f"Closed out, worker not settled: {closed} task{'s' if closed > 1 else ''}.")
    lines.append("Decisions:")
    lines += [f"- {decision['id']} {decision['text']}" for decision in state["decisions"]] or ["- (none)"]
    rules = state.get("rules", [])
    if rules:
        lines.append("Rules:")
        lines += [f"- {rule['id']} (at {RULE_STEPS[rule['when']]}) {rule['text']}" for rule in rules]
    return lines + end_lines(state)


def named_issues(state: dict, issues: list[dict]) -> set[int]:
    """Return the numbers of `issues`, gh's list of numbers and URLs, that an unfinished task or a waiting item
    names (#800): an issue of the task, or "#N" in its title; "#N" or the issue's URL in an item's text,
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


def github_lines(state: dict) -> tuple[list[str], list[str]]:
    """Return the due lines that start adds from GitHub, and at most one line when a lookup fails (#800). Each
    lookup of start runs here, keeps the due lines that it found, and shares that line (#794). A failed lookup stops
    no start."""
    due, failed = pr_lines(state)
    failures = [failed] if failed else []
    try:
        due += triage_lines(state)
    except GhFailed as error:
        failures.append(str(error))
    if not failures:
        return due, []
    return due, [f"GitHub lookup failed: {' '.join(failures)} The due lines leave out what GitHub shows; the next "
                 "start asks again."]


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
    return oid if isinstance(oid, str) and COMMIT.fullmatch(oid) else "<commit>"


def merged_since(pr: dict, started: str | None) -> bool:
    """Return whether a merged PR merged at or after its task started; a time that cannot be read counts."""
    try:
        return parse_time(pr["mergedAt"]) >= parse_time(started)
    except (KeyError, TypeError, ValueError):
        return True


def pr_lines(state: dict) -> tuple[list[str], str | None]:
    """Return a due line for each open or merged PR of the branch of a running or pr-open task that the lead state
    does not record (#794), and the reason of the first failed lookup, which stops the others.

    A PR that any task records is known: two workers merged PRs of one branch. A merged PR counts only when it
    merged after the task started, and a closed PR that did not merge gets no line. A task without a branch has
    no lookup."""
    known = {pr["number"] for task in state["tasks"] for pr in task["prs"]}
    lines, shown, branch_lists = [], set(), {}
    for task in state["tasks"]:
        branch = task.get("branch")
        if task["state"] not in ACTIVE or not branch:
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
                lines.append(f"PR #{number} of {name} merged on GitHub, and the lead state records it as open: run "
                             f"task merged {name} {number} {merge_commit(pr)}.")
            elif number in known:
                continue
            elif pr["state"] == "OPEN":
                lines.append(f"PR #{number} of {name} is open on GitHub, and the lead state does not record it: run "
                             f"task pr {name} {number}, with --package <name> when it raises a package version.")
            elif merged and merged_since(pr, task.get("started")):
                lines.append(f"PR #{number} of {name} merged on GitHub, and the lead state does not record it: run "
                             f"task pr {name} {number}, then task merged {name} {number} {merge_commit(pr)}.")
            else:
                continue
            shown.add(number)
    return lines, None


def triage_lines(state: dict) -> list[str]:
    """Return the due line that names each open needs-triage issue that no unfinished task or waiting item names
    (#800): workers filed such issues, and no step of the lead planned their triage. Without an outcome, no lookup
    runs: the discovery task lists the open work (#545)."""
    if not state["outcome"]:
        return []
    try:
        issues = run_gh("issue", "list", "--label", TRIAGE_LABEL, "--state", "open", "--json", "number,url",
                        "--limit", str(TRIAGE_LIMIT), timeout=START_GH_TIMEOUT)
    except GhFailed as failed:
        raise GhFailed(f"gh issue list: {failed}") from None
    if not (isinstance(issues, list) and all(isinstance(issue, dict) and type(issue.get("number")) is int
                                             and isinstance(issue.get("url"), str) for issue in issues)):
        raise GhFailed("gh issue list printed no list of issues with a number and a URL.")
    numbers = sorted({issue["number"] for issue in issues} - named_issues(state, issues))
    if not numbers:
        return []
    return [f"Issues with the {TRIAGE_LABEL} label that no unfinished task or waiting item names: "
            f"{' '.join(f'#{number}' for number in numbers)}. Plan a read-only triage task with --issue for each, "
            "or add a wait item that names each issue."]


def compact_lines(state: dict, folder: str) -> list[str]:
    """Return the compact view that `start` prints (#555): a compact line for each running and pr-open task (#842),
    and one line that counts the other tasks by state and the decisions, so that it does not grow with
    them. The due lines end with the needs-triage issues that nothing names (#800)."""
    time = utc_now()
    times = task_times(folder, state, parse_time(time))
    lines = header_lines(state, folder, time) + ["Running and pr-open tasks (report prints their worker links):"]
    active = [task for task in state["tasks"] if task["state"] in ACTIVE]
    lines += [task_line(task, times, compact=True) for task in active] or ["- (none)"]
    others = [task["state"] for task in state["tasks"] if task["state"] not in ACTIVE]
    counts = ", ".join(f"{others.count(name)} {name}" for name in OTHER_STATES if name in others)
    rules = len(state.get("rules", []))
    lines.append(f"Other tasks: {counts or 'none'}. Decisions: {len(state['decisions'])}."
                 + (f" Rules: {rules}." if rules else "") + " Run show to list them.")
    due, failed = github_lines(state)
    return lines + failed + end_lines(state, compact=True, more_due=rule_lines(state, "start") + due)


def ended_worktrees(state: dict, top: str) -> list[str]:
    """Return each worktree path, as Git lists it, that a task of the lead state records while each task that
    records it is settled (#820). The paths of earlier batches count too. A recorded path matches a worktree by
    its real path, as cleanup_plan.py --ended matches it. Raise OSError when Git cannot list the worktrees."""
    listed = {os.path.realpath(path): path for path in worktree_tops(top)}
    all_settled: dict[str, bool] = {}
    for task in state["tasks"]:
        for path in task.get("worktrees") or []:
            real = os.path.realpath(path)
            all_settled[real] = all_settled.get(real, True) and task["state"] == SETTLED
    return [listed[real] for real, ended in all_settled.items() if ended and real in listed]


def cleanup_lines(state: dict, folder: str, batches: list[int]) -> list[str]:
    """Return the cleanup line of the close-out brief for the batches that need a close-out (#820), or the line
    that names the settles that come first."""
    due = [name for batch in batches for name in settles_due(state, batch)]
    if due:
        return [SETTLE_FIRST.format(", ".join(due))]
    try:
        ended = ended_worktrees(state, folder)
    except OSError as error:
        # An empty list only keeps more worktrees.
        return [f"Git cannot list the worktrees ({error}), so the cleanup line names no ended worktree.",
                CLEANUP_CHECK + CLEANUP_PLAIN]
    paths = " ".join(shlex.quote(path) for path in ended)
    return [CLEANUP_CHECK + (CLEANUP_ENDED.format(paths) if ended else CLEANUP_PLAIN)]


def closeout_lines(state: dict, folder: str) -> list[str]:
    lines, batches = [], []
    for batch in sorted({task["batch"] for task in state["tasks"]}):
        closeout = closeout_task(state, batch)
        if not merged_prs(state, batch) or not batch_done(state, batch) or batch_closed(state, batch):
            continue
        batches.append(batch)
        workers = list(dict.fromkeys(task["worker"] for task in batch_tasks(state, batch)
                                     if task["worker"] and task is not closeout))
        # A state from before #556 has no worktree paths.
        paths = dict.fromkeys(path for task in batch_tasks(state, batch) if task is not closeout
                              for path in task.get("worktrees") or [])
        prs = ", ".join(f"#{pr['number']}" for pr in merged_prs(state, batch))
        lines += [f"Batch {batch}:", f"Workers: {' '.join(workers) or '(none)'}",
                  f"Worktrees: {' '.join(shlex.quote(path) for path in paths) or '(none recorded)'}",
                  f"Merged PRs in merge order: {prs}"]
    if not lines:
        return ["No batch needs a close-out."]
    return lines + [f"History: {os.path.join(folder, EVENTS_FILE)}"] + cleanup_lines(state, folder, batches)


def version_line() -> str:
    """Return the dev-skills version in each host manifest of this script's plugin root (#576).

    Each installed copy holds the manifests of all three hosts, and `start`
    stays a three-word command, so the line names every host and detects none.
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    versions = []
    for host, folder in (("Claude Code", ".claude-plugin"), ("Codex", ".codex-plugin"),
                         ("Antigravity", ".antigravity-plugin")):
        try:
            with open(os.path.join(root, folder, "plugin.json"), encoding="utf-8") as file:
                version = json.load(file)["version"]
        except (OSError, ValueError, KeyError, TypeError):
            version = None
        versions.append(f"{host} {version if isinstance(version, str) else 'unknown'}")
    return f"Installed copy: dev-skills {', '.join(versions)}."


def steps_due(state: dict | None) -> bool:
    """Return whether `start` prints its fixed lead steps (#603): without a lead state, and for a thread
    that is not the owner or that the state does not record as having seen them. So the owner sees them
    on its first start after init or takeover."""
    if state is None:
        return True
    owner = state.get("owner")
    return current_thread() != owner or state.get("steps_shown") != owner


def with_relay_path(text: str) -> str:
    """Return the text with the absolute paths of approval_relay.py (#693) and matt_automode.py (#773), next to
    this script, for their marks."""
    here = os.path.dirname(os.path.abspath(__file__))
    return (text.replace(RELAY_MARK, shlex.quote(os.path.join(here, "approval_relay.py")))
            .replace(AUTOMODE_MARK, shlex.quote(os.path.join(here, "matt_automode.py"))))


def write_hook_stamp(folder: str) -> None:
    """Write the hook stamp, with the UTC time, in the lead folder (#707); t3_project_lead_hook.py calls it."""
    with open(os.path.join(folder, HOOK_STAMP), "w", encoding="utf-8") as stamp:
        stamp.write(utc_now() + "\n")


def take_hook_stamp(folder: str) -> bool:
    """Remove the hook stamp of the lead folder, and return whether a hook wrote one (#707). A stamp that cannot
    be removed is there: the hook ran."""
    try:
        os.unlink(os.path.join(folder, HOOK_STAMP))
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def print_step(name: str, steps: bool = False) -> None:
    print(f'Steps: "{__file__}"')
    if name == "start":
        print(REPORT_FORM)
    top = folder = state = refused = None
    if name in ("start", "dispatch", "report", "closeout"):
        top = working_tree_top()
        try:
            folder = find_lead(top)
            state = load(folder) if folder else None
        except (Refused, OSError, ValueError) as error:
            # The step text comes first, as before; start, report, and closeout then fail.
            refused = error
    full = name != "start" or steps or refused is not None or steps_due(state)
    print(with_relay_path(STEPS[name].strip()) if full else STEPS_SHOWN)
    if name == "discover":
        print()
        print(DISCOVERY_BRIEF)
    if name == "closeout":
        print()
        print(with_relay_path(CLOSEOUT_RULE))
    if name in ("dispatch", "flag"):
        # dispatch adds the failed start line (#602); a lead state that it cannot read is for start. Both add
        # the user's provider tiers (#682).
        failed = failed_start_lines(state) if state is not None else []
        for lines in (failed, step_tiers_lines()):
            if lines:
                print()
                print("\n".join(lines))
        return
    if name not in ("start", "report", "closeout"):
        return
    if refused is not None:
        raise refused
    if name == "start":
        print()
        print(version_line())
        owner = state is not None and current_thread() == state.get("owner")
        # Each thread takes the stamp of its own call, so that no stamp is left for a later start; only the owner
        # prints the line.
        if state is not None and not take_hook_stamp(folder) and owner:
            print(HOOK_CHECK)
        session = current_session()
        if owner and session:
            add_owner_session(folder, state, session)
            if not hook_recorded(session):
                print(SESSION_CHECK)
    if state is None:
        if name == "start":
            print("\n".join(lookup_lines(top)))
        return
    lines = {"start": compact_lines, "report": report_lines, "closeout": closeout_lines}
    if name != "start":
        print()
    print("\n".join(lines[name](state, folder)))
    if name == "start" and owner:
        record_start(folder, state, full)


def add_owner_session(folder: str, state: dict, session: str) -> None:
    """Add Codex session `session` of the owner's start to the owner sessions of the lead state (#672). A list
    that the hook cannot use becomes a list of this session. A failed write changes nothing; the next start tries
    again."""
    owner = state.get("owner")
    if session in (owner_session_ids(state) or []):
        return
    with contextlib.suppress(OSError, ValueError, Refused), locked(folder):
        state = load(folder)
        ids = owner_session_ids(state) or []
        if state.get("owner") != owner or session in ids:
            return
        set_owner_sessions(state, owner, [*ids, session])
        save(folder, state)
        append_event(folder, {"time": utc_now(), "command": "start", "owner_session": session})


def hook_recorded(session: str) -> bool:
    """Return whether the t3-project-lead hook, this script's sibling, holds a record of Codex session `session`
    (#672). A check that fails gives True: the hook check line covers a hook that does not run."""
    try:
        import t3_project_lead_hook

        return t3_project_lead_hook.has_record(session)
    except Exception:
        return True


def record_start(folder: str, state: dict, full: bool) -> None:
    """Record that the owner saw the fixed lead steps (#603) and the takeover due line once. A failed write
    only prints them again at the next start."""
    owner = state.get("owner")
    if not state.get("takeover_due") and not (full and state.get("steps_shown") != owner):
        return
    with contextlib.suppress(OSError), locked(folder):
        state = load(folder)
        if state.get("owner") != owner:
            return
        shown = []
        if full and state.get("steps_shown") != owner:
            state["steps_shown"] = owner
            shown.append("lead steps")
        if state.pop("takeover_due", None):
            shown.append("takeover due line")
        if shown:
            save(folder, state)
            time = utc_now()
            for what in shown:
                append_event(folder, {"time": time, "command": "start", "shown": what})


def lookup_lines(top: str) -> list[str]:
    """Return what `start` prints when its own working tree holds no lead state."""
    init = (f"No lead state in {top}. On this first start, run: "
            f'python3 "{__file__}" init <slug>, with a slug that names the project or repository. '
            "Then, unless the user named the work, start the discovery task as t3_project_lead.py discover "
            "says, and come to the user only with its list of open work of this project.")
    try:
        others = other_lead_lines(top)
    except OSError as error:
        return [f"Could not list the worktrees: {error}", init]
    if not others:
        return [init]
    return [f"No lead state in {top}. Lead states in other worktrees of this repository:", *others,
            f"{CONTINUE} Do not run init here."]


# Provider tiers.

def tiers_folder() -> str:
    return os.path.join(os.path.expanduser("~"), TIERS_FOLDER)


def default_tiers_file() -> str:
    """Return the path of the default tiers file, which a project without its own file reads (#682, #850)."""
    return os.path.join(tiers_folder(), TIERS_FILE)


def project_tiers_file(key: str) -> str:
    """Return the path of the tiers file of the project `key` (#850): <name>-<hash>, the last part of the key and
    the first 8 hexadecimal characters of its SHA-256, so that two projects with one folder name get two files."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return os.path.join(tiers_folder(), "projects", f"{os.path.basename(key)}-{digest}", TIERS_FILE)


def project_key() -> str:
    """Return the key of the project of the current folder (#850): the real path of the main checkout of its
    repository, which Git lists first, so that the main checkout and each worktree have one key. Outside Git, the
    real path of the folder. Raise OSError when Git cannot name the main checkout."""
    top = working_tree_top()
    if outside_work_trees(top):
        return os.path.realpath(top)
    trees = worktree_tops(top)
    if not trees:
        raise OSError("git worktree list names no worktree")
    return os.path.realpath(trees[0])


def check_tiers(tiers) -> list:
    """Return `tiers` when it is a non-empty list of tiers, and each tier a non-empty list of delegate_task
    targets with no instance in two targets; else raise Refused."""
    if not isinstance(tiers, list) or not tiers:
        raise Refused("the tiers must be a non-empty JSON list of tiers")
    seen = set()
    for number, tier in enumerate(tiers, 1):
        if not isinstance(tier, list) or not tier or not all(isinstance(target, dict) for target in tier):
            raise Refused(f"tier {number} must be a non-empty list of JSON objects")
        for target in tier:
            unknown = sorted(set(target) - set(TARGET_KEYS))
            if unknown:
                raise Refused(f"tier {number} has the unknown key {', '.join(unknown)}; a target has "
                              f"{', '.join(TARGET_KEYS)}")
            for key in REQUIRED_KEYS:
                value = target.get(key)
                if not isinstance(value, str) or not value or any(char.isspace() for char in value):
                    raise Refused(f"each target of tier {number} needs {key}, one word")
            options = target.get("options", {})
            if not isinstance(options, dict) or not all(isinstance(value, (str, bool)) for value in options.values()):
                raise Refused(f"the options of tier {number} must be an object of string or boolean values")
            if target["providerInstanceId"] in seen:
                raise Refused(f"{target['providerInstanceId']} is in two targets")
            seen.add(target["providerInstanceId"])
    return tiers


def read_tiers_file(path: str) -> list | None:
    """Return the tiers of the tiers file `path`, or None when there is no file. Raise Refused when the file
    cannot be read or is not a tiers file."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read the tiers file {path}: {error}") from None
    try:
        return check_tiers(data.get("tiers") if isinstance(data, dict) else None)
    except Refused as error:
        raise Refused(f"the tiers file {path} is not valid: {error}") from None


def load_tiers() -> tuple[list | None, list[str]]:
    """Return the tiers of the project, and the lines that name their file (#850). A project file replaces the
    default file as a whole. When Git cannot name the project, the default file applies, and the first line names
    the Git error; so does the error of a default file that is not valid. Without tiers, the lines say what
    dispatch does. Raise Refused when the file that applies cannot be read or is not a tiers file: a project file
    that is not valid does not fall back to the default file."""
    default = default_tiers_file()
    try:
        key = project_key()
    except OSError as error:
        note = f"Tiers: Git cannot name the project: {error}. The default file applies."
        try:
            tiers = read_tiers_file(default)
        except Refused as refused:
            raise Refused(f"Git cannot name the project: {error}; the default file applies: {refused}") from None
        if tiers is None:
            return None, [note, f"No tiers file at {default}, the default file: {NO_TIERS}."]
        return tiers, [note, f"Tiers file: {default}, the default file."]
    path = project_tiers_file(key)
    tiers = read_tiers_file(path)
    if tiers is not None:
        return tiers, [f"Tiers file: {path}, the file of the project {key}."]
    tiers = read_tiers_file(default)
    if tiers is None:
        return None, [f"No tiers file at {path}, the file of the project {key}, or at {default}, the default file: "
                      f"{NO_TIERS}."]
    return tiers, [f"Tiers file: {default}, the default file: the project {key} has no file at {path}."]


def tier_entry(target: dict, usage: dict | None) -> str:
    """Return a tier target as JSON, followed by the note on its Codex usage when `usage` has one (#694)."""
    found = (usage or {}).get(target["providerInstanceId"])
    note = codex_usage.describe(found) if found is not None else ""
    return json.dumps(target) + (f" ({note})" if note else "")


def tiers_lines(tiers: list | None, source: list[str], usage: dict | None = None) -> list[str]:
    """Return the tiers lines that tiers, dispatch, and flag print, after the `source` lines of load_tiers. `usage`
    gives the Codex usage of each instance that dispatch and flag read, which follows its target."""
    if tiers is None:
        return source
    return (source
            + [f"Tier {number}: {'; '.join(tier_entry(target, usage) for target in tier)}"
               for number, tier in enumerate(tiers, 1)]
            + [TIERS_RULE])


def step_tiers_lines() -> list[str]:
    """Return the tiers lines after the dispatch or flag text, with the Codex targets of each tier in order of
    weekly headroom (#694). The lines on Codex targets without a weekly headroom come first, so a step without a
    headroom prints the tiers as `tiers` does. A file that cannot be read does not stop the step."""
    try:
        tiers, source = load_tiers()
    except Refused as error:
        return [f"Tiers: {error}. Until the user fixes it, work as without a tiers file: {NO_TIERS}."]
    if tiers is None:
        return source
    usage, notes = codex_usage.read_tiers(tiers)
    ordered = [codex_usage.order(tier, usage) for tier in tiers]
    return notes + ([""] if notes else []) + tiers_lines(ordered, source, usage)


def cmd_tiers(args) -> str:
    """Print the tiers of the project. `tiers set` writes the tiers file of the project, and `tiers set --default`
    the default file (#850); both then print what `tiers` prints."""
    if args.action == "set":
        try:
            tiers = check_tiers(json.loads(args.tiers))
        except ValueError as error:
            raise Refused(f"the tiers are not JSON: {error}") from None
        if args.default:
            path, data = default_tiers_file(), {"tiers": tiers}
        else:
            try:
                key = project_key()
            except OSError as error:
                raise Refused(f"Git cannot name the project: {error}. Run tiers set --default to change the default "
                              "file") from None
            path, data = project_tiers_file(key), {"project": key, "tiers": tiers}
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_json(path, data)
        except OSError as error:
            raise Refused(f"cannot write the tiers file {path}: {error}") from None
    return "\n".join(tiers_lines(*load_tiers()))


# Arguments.

CHANGES = {
    "outcome": change_outcome, "criteria": change_criteria, "wait": change_wait, "done": change_done,
}
TASK_CHANGES = {
    "add": change_task_add, "start": change_task_start, "worker": change_task_worker,
    "start-failed": change_task_start_failed, "flag": change_task_flag, "pr": change_task_pr,
    "later": change_task_later,
    "merged": change_task_merged,
    "verified": change_task_verified,
    "settled": change_task_settled, "cancel": change_task_cancel, "pause": change_task_pause,
    "resume": change_task_resume,
}
DECISION_CHANGES = {"add": change_decision_add, "start": change_decision_start, "drop": change_decision_drop}
RULE_CHANGES = {"add": change_rule_add, "drop": change_rule_drop}
# The commands that take one or more arguments (#555), with the name of the argument.
SEVERAL = {"done": "number", "task pause": "name", "task resume": "name", "task verified": "name",
           "task settled": "name"}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = root.add_subparsers(dest="command", required=True, metavar="command")
    for name in STEPS:
        commands.add_parser(name, help=f"print the {name} step")
    commands.choices["start"].add_argument("--steps", action="store_true",
                                           help="print the fixed lead steps, also after this thread saw them")
    init = commands.add_parser("init", help="create the lead state")
    init.add_argument("slug")
    init.add_argument("--also", action="store_true",
                      help="create it while another worktree holds a lead state, after the user confirms")
    commands.add_parser("show", help="print the lead state")
    commands.add_parser("waiting", help="print what waits on the user")
    commands.add_parser("finish", help="delete the lead state when the project is done")
    commands.add_parser("takeover", help="make this T3 thread the owner of the lead state")
    commands.add_parser("unmark", help="in a thread that is not the lead, such as a worker, remove the "
                                       "hook's lead record of this session")
    for name in ("outcome", "criteria"):
        commands.add_parser(name, help=f"set the {name}").add_argument("text")
    wait = commands.add_parser("wait", help="add an item that waits on the user")
    wait.add_argument("text", nargs="?")
    wait.add_argument("--task")
    wait.add_argument("--decisions", type=int)
    wait.add_argument("--link")
    wait.add_argument("--recommend", action="append",
                      help="the recommended option; for --task, the worker's Recommended line of each decision, "
                           "copied word for word")
    wait.add_argument("--settles", metavar="TASK",
                      help="give the settle of the task's worker to the user, when T3 refused it")
    wait.add_argument("--answer-in", metavar="WORKER_LINK",
                      help="add an item that the user answers in that worker's thread; the text names the step "
                           "and its exact commands")
    commands.add_parser("done", help="remove answered items").add_argument("number", type=int, nargs="+")

    # No metavar: argparse then lists each action with its help in task -h (#613).
    task = commands.add_parser("task", help="change a task").add_subparsers(dest="action", required=True)
    add = task.add_parser("add", help="add a planned task")
    add.add_argument("name")
    add.add_argument("title")
    add.add_argument("--batch", type=int)
    add.add_argument("--after", action="append", default=[])
    add.add_argument("--kind", choices=KINDS, default="work")
    add.add_argument("--of")
    add.add_argument("--issue", type=int, action="append", default=[],
                     help="an issue of the task; task add shows its title and state with gh issue view, and refuses "
                          "a number that gh does not show as an issue")
    add.add_argument("--scientific", action="store_true")
    add.add_argument("--talk", action="store_true",
                     help="the user talks with the worker after its report: task verified keeps the worker pinned "
                          "until the user ends the talk")
    start = task.add_parser("start", help="record the worker of a planned task, which then runs")
    start.add_argument("name")
    start.add_argument("worker")
    start.add_argument("--branch")
    start.add_argument("--worktree")
    worker = task.add_parser("worker", help="record a new worker of a running or pr-open task")
    worker.add_argument("name")
    worker.add_argument("worker")
    worker.add_argument("--worktree")
    flag = task.add_parser("flag", help="record a flag of the worker of a running or pr-open task, and print the "
                                        "flag route of its next worker")
    flag.add_argument("name")
    flag.add_argument("instance", help="the providerInstanceId of the flagged worker")
    flag.add_argument("model", help="the model of the flagged worker")
    failed = task.add_parser("start-failed", help="record a worker thread that did not start")
    failed.add_argument("name")
    failed.add_argument("thread", nargs="?")
    pr = task.add_parser("pr", help="record a PR of a task")
    pr.add_argument("name")
    pr.add_argument("number", type=int)
    pr.add_argument("--package", help="the package, such as a plugin, whose version the PR raises: the open PRs "
                                      "of one package merge one at a time, in the order recorded")
    later = task.add_parser("later", help="move an open PR to the end of the merge order of its package")
    later.add_argument("name")
    later.add_argument("number", type=int)
    merged = task.add_parser("merged", help="record the merge of a PR of a task")
    merged.add_argument("name")
    merged.add_argument("number", type=int)
    merged.add_argument("commit")
    for name, about in (("verified", "accept the result of each task"),
                        ("settled", "record that the worker of each task is settled"),
                        ("pause", "pause each planned task"), ("resume", "plan each paused task again")):
        task.add_parser(name, help=about).add_argument("name", nargs="+")
    task.choices["verified"].add_argument("--decisions", type=int,
                                          help="the number of decisions that the report numbers for the user")
    task.choices["verified"].add_argument("--recommend", action="append",
                                          help="the worker's Recommended line of a decision, copied word for "
                                               "word; once for each decision")
    task.choices["verified"].add_argument("--no-pr", action="store_true",
                                          help="verify a running task that makes no PR, such as a check")
    task.add_parser("cancel", help="cancel a task").add_argument("name")

    decision = commands.add_parser("decision", help="add, drop, or number the decisions").add_subparsers(
        dest="action", required=True)
    decision.add_parser("add", help="add a decision; the script prints its ID").add_argument("text")
    decision.add_parser("start", help="set the number of the next decision ID, such as 76 for D76").add_argument(
        "number", type=int)
    decision.add_parser("drop", help="drop a decision by its ID").add_argument("id")

    rule = commands.add_parser("rule", help="add or drop a user rule").add_subparsers(
        dest="action", required=True)
    rule_add = rule.add_parser("add", help="add a user rule; the step of --when shows it")
    rule_add.add_argument("text")
    rule_add.add_argument("--when", choices=RULE_STEPS, required=True,
                          help="the step that makes the rule due: each start, task start, or task merged")
    rule.add_parser("drop", help="drop a rule by its ID").add_argument("id")

    tiers = commands.add_parser("tiers", help="print the provider tiers of the project, which dispatch and flag "
                                              "print")
    tiers_actions = tiers.add_subparsers(dest="action")
    tiers_set = tiers_actions.add_parser("set", help="replace the tiers file of the project, after the user agrees")
    tiers_set.add_argument("--default", action="store_true",
                           help="replace the default tiers file, which a project without its own file reads")
    tiers_set.add_argument(
        "tiers", help='a JSON list of tiers; a tier is a list of targets such as {"providerInstanceId": '
                      '"claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}}')
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command in STEPS:
            print_step(args.command, getattr(args, "steps", False))
            return 0
        if args.command == "init":
            print(cmd_init(args))
        elif args.command == "finish":
            print(cmd_finish(args))
        elif args.command == "takeover":
            print(cmd_takeover(args))
        elif args.command == "unmark":
            print(cmd_unmark(args))
        elif args.command == "tiers":
            print(cmd_tiers(args))
        elif args.command in ("show", "waiting"):
            folder = require_lead()
            state = load(folder)
            print("\n".join(view_lines(state, folder) if args.command == "show" else waiting_lines(state)))
        else:
            if args.command == "task":
                args.change, args.label = TASK_CHANGES[args.action], f"task {args.action}"
            elif args.command == "decision":
                args.change, args.label = DECISION_CHANGES[args.action], f"decision {args.action}"
            elif args.command == "rule":
                args.change, args.label = RULE_CHANGES[args.action], f"rule {args.action}"
            else:
                args.change, args.label = CHANGES[args.command], args.command
            print(run_change(args))
    except Refused as refused:
        print(f"t3_project_lead: {refused}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
