# t3-project-lead steps

On all hosts, `scripts/t3_project_lead.py` prints the named section.
Each level 2 heading starts a section. The script skips this introduction.
It appends DISCOVERY_BRIEF to discover and CLOSEOUT_RULE to closeout.
Copy both exactly. The script expands `{relay}` and `{automode}` to the
paths of `scripts/approval_relay.py` and `scripts/matt_automode.py`.

## start

Do only these lead actions yourself:
1. Talk with the user in plain text, never with a question tool: decisions,
triage, priorities. Define each code or short name in plain words before a
question or waiting item uses it.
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
Before unpin/settle, protect decision evidence per plan.
7. Set issue state. A worker sets triage labels: name the label in the brief
of the worker that files the issue.
8. Only when instructed, use gtd-inbox for agent captures. Add
--capture <claude|codex|antigravity> <lead-link> to wait for guidance.
Use only gtd_sql.py prepare for requests and your edit tool for the binding
copy. Start notes with "Source: <T3 thread link of this thread>, item
<waiting item number>". Put worker links in Context. Get the lead link
from t3_thread_read with maxCharsPerItem 8000.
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

## discover

Until the discovery report, do not list issues yourself. Read no issue or PR
text. When the user named the work, record it with outcome <text> and
criteria <text>, and start no discovery task.
Otherwise add the discovery task: task add discover 'Discover open work'.
Start its worker as t3_project_lead.py dispatch says, with the read-only
brief, no outcome, and the discovery brief below, copied exactly. In the last
line of its brief, replace "with evidence and links" with "in the form above".
When it reports, run task verified discover --decisions 0 --no-pr
--result 'Listed open work'. Copy its lines exactly before the status line.
Omit lines about another project. The list is not a waiting item: add no wait
item or GTD capture for it. Do not ask the user to
choose, with a question tool or in text. When the user names the work, run
outcome <text> and criteria <text>. When discover is verified and the user
named no work, start no second discovery.
Next: t3_project_lead.py plan after the user names the work; else report.

## plan

Use this step when the lead state has an outcome; without one, run
t3_project_lead.py discover first.
Run show --tasks for task names and states.
For out-of-scope work or an open design, add one waiting item or delegate
grill-with-research. Start no implementation until the user answers.
Split the outcome into tasks with testable criteria.
A task is one brief for one worker; it can cover
several issues. Give a task that needs another task's result, or edits the
same files, --after that task. Start each planned task as soon as each task
that it waits for is verified, also while other workers run; do not wait for
the rest of its batch. A batch (--batch) only decides when its workers are
settled and closed out. Without --batch, a work task joins a new batch once a
PR of the highest batch merged.
A triage that needs issue text is a read-only task: its worker recommends
labels; another worker sets them.
Decide reversible points yourself. Record the plan with these commands. Text
is at most 200 characters; use single quotes.
init <slug>, once, on the first start; add --also only after the user
confirms a second lead state; outcome <text>, after the user names the work;
criteria <text>; task add <name> <title> [--batch N] [--after NAME]
[--kind work|check|closeout] [--of NAME, required for check] [--issue N]
[--scientific] [--talk] [--writes-git];
decision add <text>; decision drop <id>; decision start <N>, once, when the
user gives the first decision number. Give a decision without a label such as
D7: the script prints its ID; cite that ID. Record a user rule with rule add
<text> --when start|task-start|task-merged: each start, task start, or task
merged then shows it; rule drop <id>. A task name has
lowercase letters, digits, and hyphens. Give each issue that the user names
with --issue N: task add shows its title and state with gh, and refuses an
issue that gh does not show.
When task add names an open blocker, do not write in a brief that the
blocker is done: plan a task for the blocker first and give this task --after
that task, or add a wait item that names the blocker.
For external blockers, only report per start action 9. Without --after,
run task pause NAME until all blockers clear, then task resume NAME.
Mark each task that commits, fetches, pushes, or otherwise writes shared Git
state with --writes-git. This includes code changes. The script marks each
close-out automatically.
Mark each scientific task (biology, chemistry, medicine). Its worker keeps the
scientific detail, and you keep only links.
Mark with --talk each task whose worker the user talks with after its report,
such as an explainer: task verified then keeps its worker pinned until the user
ends the talk.
Ask workers to name files needed for pending decisions. Before any unpin,
replacement or settle, check all waiting items, including other tasks'.
For each required file run task evidence <name> <item> <path>... with the
source task, waiting item number and paths relative to its worktree.
Exclude disposable scratch files. Run task preserve <name> to save copies
in the lead folder. If unsure or a check fails, run it again.
T3 can remove a pinned worker's worktree.
Next: t3_project_lead.py dispatch.

## dispatch

Start each planned task as soon as each task that it waits for is verified,
also while other workers run; do not wait for the rest of its batch. A due
line names each task that is ready to start.
Start no second worker for work that already runs: check t3_thread_list with
includeSubagents, and pull_request_list.
Start each worker with delegate_task, isolation "worktree", and no role. Choose
its provider instance as the tiers lines below say. When the user names an
instance (such as "codex-1"), target its providerInstanceId from
orchestrator_capabilities. With tiers, run tiers choose --task TASK for each
new task. Pass each user choice with --instance INSTANCE or --model MODEL.
Give delegate_task the returned target and options. Treat names as task logins
only when the user says so. Start every task this way,
research and review tasks included. Never use your host's native subagent tool.
For Git writes, even user-selected Codex must pass tiers choose when
tiers apply. If access excludes every match, ask for an eligible target.
Only the owner may run routine set '<json>' --lead LINK --quote '<words>'.
Require the user's own words approving each change, including each raise,
here or by approval relay verified by a read-only worker.
Before delegating routine launches, run routine grant TASK --target T --kind K
--key KEY. Use the same key for identical inputs. Wait for capacity or
duplicates to clear. Copy the grant lines exactly into the brief. Without
a grant, keep all approval rules.
Follow t3_project_lead.py brief. Copy quoted lines exactly. Add task,
criteria, outcome and decisions. Specify each small fix's expected size,
such as one assertion.
Delegate in-scope read-only findings to a worker who checks each fix.
Never judge the fix yourself. Scientific content gets only the issue link.
In the last line of its brief, replace "with evidence and links" with "in one
line, with links. Keep scientific detail in this thread and the PR".
For a task after a merged PR, name the PR, and tell the worker to start from
the default branch that contains it. Name each earlier pin record of the
task's issue. Cite earlier worktree files only if committed on a pushed branch
or the default branch. repo-cleanup can remove settled worktrees.
For repeated work, including cancelled tasks, include the earlier worker's
thread link in the brief and copy every check that worker planned and you
accepted.
Add: "You may start your own subagents. Keep your report short, and leave the
detail in this thread."
Then run task start <name> <worker link> --worktree <path> [--branch NAME].
Take the link and the path from the delegate_task result, or from link and
worktreePath of t3_thread_read.
Omit --worktree only on reuse with known paths.
--branch names the worker's branch, so that
start finds its PRs. Otherwise use the last worktree's branch, skipping
the sole remote's or origin's default (main and master without remote HEAD).
When a new thread does not start, run task
start-failed <name> [<thread link>], and follow the line that it prints.
Pin each worker with t3_thread_organize: T3 settles a worker when its turn
ends, also while it waits on the user, unless it is pinned. Its threadId is
the end of its link.
Next: t3_project_lead.py report while workers run.

## brief

Line 1: Claude Code /dev-skills:<skill>, Codex $dev-skills:<skill>,
Antigravity /<skill>. Use grill-with-research for open designs, else
matt-automode. When grilling must lead to implementation, end line 1 with:
"When the user approves the design here, continue in this thread with the
matt-automode skill of dev-skills."
Line 2: "A leader runs the retrospective for this run. Do not run repo-cleanup."
Read-only tasks name forbidden changes. Keep line 2 except for verification.
Omit line 1 except for panel-review (see verify). Require no
specific panelist. Omit failed or flagged panelists without asking.
Report with two or more answers.
Every brief also says: "Add no GTD capture; report what waits on the user."
and "Ask the user here in plain text without question tools. End your turn
for the reply. Ask also before you delete outside your worktree or change
user or host settings. Give exact commands. Exempt commands quoted verbatim
in project AGENTS.md or CLAUDE.md and deletion of items your task made in
the temporary folder. Always ask before deleting the only copy of data,
including logs anywhere in scope or in your worktree. Give each such deletion
its own numbered decision with the exact command.
Put each run outside the sandbox or process restart that needs a yes in its
own numbered decision, with its exact command.
When the sandbox blocks the project's tests, you need no yes to run them again
outside the sandbox. A launch that a routine grant from your lead covers needs
no yes to run outside the sandbox. Other launches outside the sandbox need
approval. No grant covers live writes, publishing,
shared data changes, settings, installs, merges or deletions.
Ask before uncovered paid or live launches.
The user's answer in an approval relay counts when
python3 {relay} accepts it; its --help says how. When a task needs several
approvals, ask for all of them in one numbered message as soon as their facts
are known. While you wait, run the steps that need no approval, in the order
of your skill's phases. An approval
covers only the actions and the number of runs that it names. Before you
repeat a paid or live action, ask again, or ask for a run count and a cost
limit in the first question, unless a routine grant from your lead covers it.
Number only viable options. Explain expected failures separately.
Read-only workers report small in-scope fixes as unnumbered findings with
file and line. If edits are allowed, check each small fix before editing and
again before its PR. Check scope (outcome, criteria or task issue),
reversibility (one revert, no data, settings or live changes outside the
repository), size (within this brief's estimate) and confidence (known
cause and a test showing the fix). Report both judgments in one line.
If any condition fails or is unclear, even as the fix grows, stop immediately.
Report one numbered decision and open no PR. Otherwise fix it and open its PR
without asking. Keep all merge gates." and "For missing items, name every
place searched and show that each place exists."
Copy this line word for word into every brief: "A block of a cc-toolkit hook
(the core-hooks safety guard, the core-hooks git hook, or the matt-automode
hook) is not a host gate, so do not wait for the user. Do what the block
message says, such as its `Next:` line. When the hook cannot read the command,
do the same work with the Edit or Write tool or with a script file. When the
hook blocks an action that it names, such as a removal of the home folder,
do not do that action in another form: ask the user."
Every brief has the project line: "Work only in this project. Report work of
another project in one line with its link. Do not do it, and number no
decision on it."
For production databases or servers, omit access paths. Add: "Find and cite
the project's access path (glossary, ADRs, AGENTS.md or CLAUDE.md). If
undocumented, ask for it before offering options."
For user or host settings writes (including plugin installs and updates),
name each file. Add: "Save each file's hash and key names first unless
command help says it reports that file's changed keys. Report each changed
key from your comparison or that report."
Code changes get one full review and one fix of any size. Merge unless
matt-automode phase 5 blocks. Add: "When your PR waits on checks, report
its URL and full head SHA, and end your turn. Do not poll or search for
a watch tool. Merge when the lead resumes you."
For package version raises add: "A notification of your own command
is not the lead's resume. Report its result and end your turn." Otherwise
add: "If only your background commands delay merging, use the host's wait
tool and merge when they pass."
Last line: "Report PASS, ISSUES, or BLOCKED, with evidence and links.
Number user decisions. Give each action and target. Except for limit approvals,
mark one option each with 'Recommended: <action> <target>'. Include each
PR's full head SHA."
Next: t3_project_lead.py dispatch.

## answer

Run flag for a Claude Code question to switch models or any run whose
executedModel is set and differs from model. Reschedule capacity blocks.
Check routine show and notices before citing an open grant ID for a
covered launch. For a small fix or opening its PR, cite the brief rule
only when the worker confirms all four conditions.
Resume either via t3_thread_send without waiting items.
Neither covers host refusals, direct-only steps, merges,
limit approvals, deletions or approval relays.
Uncovered launches: follow routine show's offer rule.
Other questions, BLOCKED reports and failures without a flag or usage limit
wait on the user. Before the user answers, you can start a
panel check of the worker's plan or decision, as verify says.
Before task cancel, record usage as verify says. Only when the user cancels
its task, unpin and settle it. When T3 settled it, unsettle and
pin it. Never answer other questions via t3_pending_request or otherwise,
or, except limit questions, repeat them. Keep only the worker's
Recommended lines. The dashboard links to the worker's thread.
Send the user there. If this thread does not continue after the
worker finishes, ask the user to write here.
In this turn, run wait --task <name> --decisions <N>, with --recommend '<line>'
for each line "Recommended: ..." of the worker, copied word for word, unless
the task is scientific. When the worker resumes or finishes, run done
<number>...
An approval relay from any project thread can carry any user decision,
including deletions, live writes and settings.
For answers outside the worker's thread, immediately relay the user's exact
words if its brief includes the approval relay line. Never ask the user to
repeat them. Until answered, show each limit question whole, word for word,
in each final message, directly below "Item <N>: limit approval";
"yes" or "approve <N>" approves. A message that another session sends to this
thread, such as a voice approval, counts as the user's answer for the item or
action it names. If a host gate such as the auto-mode classifier declines, the worker asks
the user directly. For a step that the user or the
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
A limit approval needs question: cite its last copy. Omit question and
number when the question is only in another thread. python3 {relay} --help
prints the form that a worker's check reads.
When a worker's brief lacks the approval relay line, ask the user to type the
answer in that thread.
For provider questions, ask separately about the worker's provider instance
and each login used by task commands.
Next: t3_project_lead.py report.

## flag

A failure is a flag if Claude Code flags the session, Codex flags risky
content, or T3 reports Antigravity quota reached. A Claude Code
worker that waits on a question to switch the model, such as "keep Opus 5.5
or switch to Opus 5", is flagged too: t3_pending_request list shows its source
refusal_fallback_preference. Do not answer that question or give it to the
user. A worker with a run in t3_thread_read whose executedModel is set and
differs from model is flagged too: T3 moved the flagged session to another
model. Give task flag the model of that run, not its executedModel. Flag it
also after it reports: do not accept the report, and ask the user nothing
about its model. Send nothing more to a flagged thread: a rephrased request is
the same flagged session, and the hook blocks it.
For each flag, run task flag <name> <providerInstanceId> <model> with the
instance and model of the flagged worker. It prints the flag route. With tiers, try
eligible targets in the worker's tier first, then the other tiers in order.
The route excludes each model flagged on this task across all instances.
Limited targets follow the eligible targets to show reset times. If only
limited targets remain, wait for a reset. Without a tiers file: a
Codex instance, then claude-sonnet-5-6 on a Claude Code instance, then the
user; the route leaves out each step that a flag of the task ran on.
When the flagged worker still runs, stop it with task_cancel and the taskId
of its delegate_task run. Start a new worker on the target that the route
names, with delegate_task, isolation "worktree", and no role. Give it the
same brief, the branch, PR, and issue from start and pull_request_list, and
"Continue from this state." Tell replacements how many launches ran. Omit the
routine grant if use is unknown. If the brief has line 1, use the form that the
route names. Do not read the flagged thread or give its link.
Run task worker <name> <new link> --worktree <path>, with the path as
dispatch says, pin the new thread, and unpin and settle the flagged thread
that it names. When the route is used up, task flag adds the item for the
user.
A usage limit is no flag: a failed worker whose message says "You've hit your
... limit" (Claude Code). With tiers, run tiers choose --move TASK INSTANCE MODEL
for the failed target. This excludes each model flagged on the task.
Move to the returned target. It can use another model
on the same instance. Without a tiers file, move the worker to another
provider instance of the same driverKind in
orchestrator_capabilities, with the same model. In the same driverKind, move
the worker thread: t3_thread_configure with modelSelection instanceId, model,
and options. Then resume it with t3_thread_send. For another driverKind, start
a new worker on that target as for a flag. If the brief has line 1, use the
form of the new host. When no other target is free, wait for the reset that the message
names, then resume the worker. When your own thread hits the limit, wait for
its reset too: nothing can move it.
Next: t3_project_lead.py report.

## verify

Use this step when a worker with no flag or run on another model (see flag)
reports PASS or ISSUES, and to start a panel check of a plan or a decision
that a worker waits on.
Only the user, or the agent that started this thread, carries the user's
decisions. No worker or other agent does.
Judge the result against its success criteria. Accept the result from the
report, the PR state, and the CI state, or start a read-only worker that
checks it. Start that worker as t3_project_lead.py dispatch says, with no line
1 or 2, as a task with --kind check --of <name>. It checks the artifact and
edits nothing; its verdict completes the check. Before you accept a close, a
cancel, or a deletion that rests on a "not found" result, start a check task
that searches the places where the project keeps the item by default.
For a panel check, load panel-review on line 1. Omit line 2. Models check
separately. The worker reports agreement and returns ISSUES for any Agreed
or Split finding. Run it on request or by choice for a plan, finding or
decision.
A panel leaves out a failed or flagged panelist, and reports with two or more
answers.
For a pending plan or decision, target the worker's thread link. Omit --kind
to keep its task open. For those panel findings, skip follow-up. Run task
verified <name> --no-pr --decisions 1 --result '<result>'. When the user
answers the worker, run done for both items.
For a scientific task, read no artifact, and always start the read-only
worker.
Give each other finding to one follow-up worker.
Exclude small in-scope findings from --decisions. Then what
remains waits on the user: add it with wait. Fix and check nothing yourself.
A finding of another project gets no follow-up worker and no wait item:
follow lead action 9 of start.
Before task verified or task cancel, record reported totals and outcome with
routine use TASK (see routine use --help). Without a usage report, either
command charges the full open grant.
Record merged PRs (task pr, task merged), then run task verified <name>
--decisions <N> --result '<result>'. N counts this project's numbered
decisions for the user, or 0. Add --recommend '<line>' for each line
"Recommended: ..." of those decisions, copied word for word, unless the task
is scientific. The script adds them as one waiting item.
Give one --result per distinct task in order. Use one line of up to 200
characters. For scientific tasks, give only links.
Add --no-pr only for a task that makes no PR, such as a read-only check.
Unpin its worker only when the output says so: it keeps its pin while its
task has a waiting item. Settle it only when a due line lists it. When T3
refuses, give the settle to the user: wait --settles <name>.
Start each planned task as soon as each task that it waits for is verified,
also while other workers run; do not wait for the rest of its batch. The task
verified output names each such task and its step.
Next: t3_project_lead.py dispatch or closeout, as task verified or a due line
names. Otherwise report.

## closeout

For an unsettled task with a missing path, even after verification, run
task worktree <name> <worker link> --worktree <path>. Use the current
worker's link and worktreePath from t3_thread_read. The script checks
the thread with the t3 CLI and the linked worktree with Git. This keeps
the worker, task state and earlier paths.
Before release, check the evidence as plan says. Run task preserve <name>
for pending copies. Run show to find the saved paths and check the due lines
again. Never give a blocked evidence check to the user as a settle.
First unpin and settle each worker that a due line lists with
t3_thread_organize, and run task settled <name>...; never reuse one. When T3
refuses a settle, give it to the user with wait --settles <name>. A settled
thread stays readable, and its session logs stay on disk.
Then add one close-out task for the batch with task add <name> <title> --batch
N --kind closeout, unless a due line names a planned one. The script refuses it
until each task of the batch is verified or cancelled, and while a settle of
the batch is due. Run t3_project_lead.py start before each close-out.
While another close-out is running or pr-open, leave the new task planned.
Start its worker as t3_project_lead.py dispatch says only when a due line
names the task as ready.
Omit line 1 even when you replace the close-out worker.
From t3_project_lead.py brief, use only the line about hook blocks and the
project line. Write: "Add no GTD capture; report
what waits on the user." and the close-out rule below, copied exactly. Then
write:
"Run only the Navigation retrospective of matt-automode, once, in place of the
leader of these runs:", with this thread's link and the worker links, worktree
paths, and merged PRs below. Copy the "Post on PR" line for this batch.
Add "Put the Session coverage and Reviewed through lines directly below
the heading. Omit coverage for custom session folders. Publish the record
before cleanup, even if proposals still need approval."
Then write: "Do not load the matt-automode skill or run init. Read the rules
with python3 {automode} rules retro." and "Pass each worktree path to
retro_sessions.py with --worktree." and the cleanup line below, copied
exactly, and "List the lead thread's tool calls other than T3, GitHub,
and GTD tools and t3_project_lead.py. Its history with real times is in:"
with the history path below. For a batch with a scientific task, add: "Reply
in one line, with links."
When it reports, run task verified <name> --decisions <N> --no-pr
--result '<result>' as verify says. The batch's verified tasks are then
closed out. If verification cannot find the record, have the worker post
or correct it on the named PR, then retry verification. If the lookup fails,
retry the lookup first.
An issue that the retrospective files in another project's tracker belongs
to that project:
name its link, and do not triage it or count it as a decision. When the
close-out files issues in this project after the user's yes, plan one
read-only triage task for them, with --issue for each. Settle the close-out
worker when a due line lists it.
Next: t3_project_lead.py report.

## report

Check running and pr-open tasks with t3_thread_list and includeSubagents.
Run task pr <name> <number> for each new PR and task merged <name> <number>
[<commit>] after each merge. Run t3_project_lead.py verify for each finished
worker. When a worker reports that its PR waits on checks, watch the PR, and
resume the worker when the checks finish. A worker with a run whose
executedModel is set and differs from model is flagged: run flag for it, and
do not verify or resume it.
Run task pr with --package <name> for a PR that raises a package version, such
as a plugin's; then resume only the worker that the merge-order due line
tells you to resume. The others do not rebase until their turn.
For matt-automode, send "Rebase once if needed. Merge when ready. Then run
matt_automode.py status and follow the remaining steps. Continue with any
remaining tickets. Run matt_automode.py finish when Next: tells you to."
A worker's turn end wakes you. Make no promise that needs a signal from the
middle of a worker's run. When you say where the time of a task went, cite
the times that show and task verified print, or the worker's report.
Before sending, add each new decision that only the user can make,
such as an approval, access, a triage, or a step that cannot be undone:
wait <text> [--link URL] [--recommend TEXT]. For work reported or filed in
another project, give its link in one line. Add no waiting item for that work
or a child thread that was flagged or ran on another model, including an
omitted panelist.
Qualifying small fixes, covered launches, routine notices, capacity and
duplicate checks need no decision, waiting item or GTD capture.
Report allowance errors once per turn
before the status line. Add no item.
For a direct-only step of a worker,
run wait <text> --answer-in <worker link>, as t3_project_lead.py answer says.
The discovery list is not a waiting item. Write no other list of decisions for
the user. Name no detail of a worker's decisions except its Recommended
lines and an allowance offer.
Run done <number> when the user decides an item. When your instructions ask
for agent captures, keep one for each waiting item.
Then add --capture.
Run finish only when the user asks you to delete the lead state. Leave this
thread open: only the user settles or archives the lead thread.
Use the status line while lead state exists. "Blocked on you"
counts blocked tasks; "decisions for you", waiting items. The count marked
"new" includes waiting items added or changed since the last accepted report.
Run report again after any change. In Antigravity, run report --record once
just before sending. End the turn with the exact status line, including the
Dashboard link. For a routine update, send only that line. Show limit
questions as answer says.
Answer user questions before that line. Do not repeat the waiting list.
Use show or waiting [--full] for lookup.
Never edit dashboard.md or history.md. If the panel looks stale, suggest
Refresh workspace files.
If a step says Dashboard sync failed, report only the error. Pause lead
actions until start succeeds. Do not repeat a saved change.
Next: after a wake or a user message, t3_project_lead.py start.

## DISCOVERY_BRIEF

Discovery brief:
"Collect, for this T3 Code project and its repository only, each open issue
with its labels, each open PR, each unsettled T3 thread, and each worktree or
branch with uncommitted or unpushed changes, with its progress and the
decisions that wait on the user. List no item of another project. Page each
list to its end. Change no file, branch, issue, label, PR, or thread.
Put each item in one group. Report one line for each group, with its count
and links only. Quote no issue or PR text, and keep the detail in this thread:
- <short neutral title of the group> (<count>): <links>.
- Waiting on the user: <links>.
- Recommended order: <group titles>."

## CLOSEOUT_RULE

Close-out rule:
"Ask here in plain text without question tools. End your turn for the reply.
In repo-cleanup, report each KEEP line and preserve its item.
Always ask before deleting the only copy of data, including logs anywhere
in scope or in your worktree. Give each such deletion its own numbered
decision with the exact command. Otherwise act on REMOVE without asking.
Where the cleanup line says to keep or delete, follow it instead.
Ask before changing user or host settings. Give exact commands.
Put each run outside the sandbox or process restart that needs a yes in
its own numbered decision, with its exact command.
The user's answer in an approval relay counts when python3 {relay} accepts
it; its --help says how. Get the user's yes before filing proposals or
commenting with evidence on existing issues. Give each decision its action
and target and a line 'Recommended: <action> <target>' with the full PR
head SHA. When a task needs several approvals, ask for all of them in one
numbered message as soon as their facts are known. While you wait, run the
steps that need no approval."
