# cc-toolkit

cc-toolkit publishes plugins through host-specific marketplace registries.

## Language

**Host**:
An agent tool that discovers and loads a cc-toolkit plugin. Registered hosts
are Claude Code, Codex, and Antigravity. Antigravity is Google's agent host:
its desktop app, IDE, and `agy` CLI share one plugin loader.

**Antigravity copy**:
The copy of a skill that ships to Antigravity, in the plugin's
`antigravity-skills/<name>/` folder. Through shadowing, it replaces the
same-named Claude copy in Antigravity.
_Avoid_: Gemini copy

**Shadowing**:
The Antigravity loader rule that a skill in a `skills` path that the
Antigravity manifest declares replaces a same-named skill in the plugin's
`skills/` folder. A skill that is only in `skills/` still loads in
Antigravity.
_Avoid_: Skill override

**Plugin package**:
A self-contained plugin directory selected by a marketplace registry. It
contains host manifests, installable content, and required resources.

**Installed copy**:
The version folder of a plugin that a host loads from its plugin cache. A
session runs the installed copy that it loaded at start.

**Marketplace clone**:
A host's local clone of a marketplace repository. A marketplace refresh
(`claude plugin marketplace update`, `codex plugin marketplace upgrade`)
updates it. The Claude Code refresh does not change the installed copy. The
Codex refresh can also update the installed copies; see
[Updates and removal](README.md#updates-and-removal).

**Stale install**:
An installed copy that is older than the same plugin in the marketplace
clone of the same home.

**Shipped content**:
Plugin content intended for installed use, including skills, agents, hooks,
scripts, and required resources. Tests and contributor-only files are not
shipped content for release validation.

**Required resource**:
A plugin file that installed use needs and host discovery does not find,
such as a file that a skill links to or runs. It is required for each host
that ships the skill or component that uses it.

**Affected host**:
A registered host whose shipped plugin content changes. Shared runtime
changes affect each host that uses that runtime.

**Package validation**:
Checks that a registered plugin has valid metadata and the local files
required for installed use.

**Release validation**:
Checks that shipped content changes include a plugin version increase for
each affected host, and a skill version increase for each changed skill
that has a frontmatter `version`.

**Version script**:
The run of `scripts/next_versions.py` that sets the next free version, the
next version above `origin/master`, for each plugin and skill that the
branch changes.

**Merge order**:
The order in which the open pull requests of one package, such as a plugin,
merge, one at a time. Only the first one whose task does not wait on the user
rebases; the others wait for their turn. So a merge does not make each of them
rebase and start CI again.
_Avoid_: Merge queue

**Superseded note**:
A note at the top of a design, plan, conclusion, or ADR under `docs/` that
names the date and the issue of a change that replaces part of it, and links
the replacement.

**History line**:
A sentence in a test, a scenario file, a plugin script, or an ADR that only
records which issue added or changed something. A superseded note is not a
history line.

**Plugin script**:
A Python file under a `scripts` folder of a plugin package, outside its
tests.

**Script entry**:
A plugin script that a hook, a skill, or a user runs by its path. Its path
is its interface.

**User-invoked skill**:
A skill that a host loads only when the user invokes it by name. The agent
cannot load it through the host's skill tool.

**Argument placeholder**:
Text in the body of a Claude Code skill or command that Claude Code replaces
with the invocation arguments when it loads the skill or command: `$N`,
`$ARGUMENTS`, `$ARGUMENTS[N]`, or a `$name` that the `arguments` frontmatter
declares.

## GTD language

**GTD project**:
A desired outcome that requires more than one action.

**Next action**:
A concrete human step that can start with the available context and has an
observable stopping point. Starting agent work and reviewing its result are
next actions when their inputs are ready.

**GTD deadline**:
The date, and optional time, by which an outcome or action must be complete.
A preferred work date is not a deadline.

**Human action time**:
The time the user spends on a next action, including starting, supporting, or
reviewing agent work. Unattended agent runtime is separate.

**Waiting outcome**:
An incomplete outcome that depends on an external result and currently has no
ready human next action.

**Active project**:
A GTD project with at least one ready human next action. Stored actions alone
do not establish readiness.

**Project with no next action**:
A GTD project with neither an established ready human next action nor a
supported waiting outcome. Its blocker, uncertainty or deliberate deferral
remains part of the report.

**Agent capture**:
An inbox item that an agent adds when a task that it was given stops and
waits on the user: a decision that only the user can make, a finding that
needs attention, or a result to review. Its notes hold a proposal for
processing. `gtd-process` processes it, in a run that the user starts or in
its unattended mode. When its work is already done, the agent that did the
work or `gtd-process` soft-deletes it.
_Avoid_: Agent task, agent inbox item

**Agent action**:
An open GTD action that `gtd-process` made from an agent capture. Its notes
keep the source and the context of the capture. When the user gave its
answer and its work is done, the unattended mode completes it.

**Unattended mode**:
The mode of `gtd-process` that runs under the user's standing approval,
such as the prompt of a scheduled task, and asks the user no question.
_Avoid_: Unattended processing, automatic processing

**GTD binding**:
The private pair of Supabase project reference and owner UUID that selects
one person's GTD data on one computer.
_Avoid_: Private route, private configuration

**Connected route**:
The access path through the host's Supabase connector, which uses the
connector's sign-in or a personal access token (a token connector).

**Token connector**:
The host's Supabase connector set up with a personal access token instead of
the connector's sign-in.
_Avoid_: PAT route

**Write function**:
The database function that the plugin ships with the GTD schema. Each GTD
write is one call of it, and it applies the whole request or nothing.
_Avoid_: RPC, stored procedure

**Decision packet**:
A GTD item prepared for the user's decision: its context, the decisions to
make, the options for each decision, and one recommended option.
_Avoid_: Review item, ready item

**Decision queue**:
The set of fresh decision packets that wait for the user, kept near a target
size.
_Avoid_: Ready-review pool, buffer pool, review queue

## Slide language

**Assertion title**:
A one-line slide title that states the slide's finding, with its main number
when the slide has one. A topic, question, or contrast title is not an
assertion title.

**Slide budget**:
The maximum number of content slides for a talk, set from its speaking time.

**Standing rules**:
A presenter's rules that apply to every deck in a project, such as template,
wording, and label conventions, as distinct from the general rules that apply
to any presenter.

**Meaning review**:
A review that checks each claim against what its number or figure measures, in
addition to checking the number against its source.

**Reused figure**:
A figure from a paper or another earlier source that a slide shows.

## Research layout language

**Store**:
The one folder that holds a research project's `data/` and `results/`. By
default it is the main checkout.
_Avoid_: Data dir, cache

**Experiment**:
One scientific question and its folder, named by the issue that asks the
question.
_Avoid_: Study, analysis folder

**Run**:
One execution of one experiment step, in its own folder in the store.
_Avoid_: Experiment job, output folder

**Cited run**:
A run that is read-only and listed under Runs in its experiment README.
_Avoid_: Key result folder, final run

**Project hook**:
A research project's own entry point that a tool runs on an event, such as a
commit.

**Hook connection**:
The entry in a tool's settings, or in a clone's Git config, that names a
project hook and the event that runs it. No tool runs a project hook without
one.

## Model language

**Allowed model**:
A model ID that the repository permits a model pin or a critic call to name.
_Avoid_: Approved model, supported model

**Model pin**:
A model value that a shipped agent sets for its own work.
_Avoid_: Hard-coded model

**Primary model**:
The allowed model of a model family that a model pin names.
_Avoid_: Default model, main model

**Fallback model**:
The second allowed model of a model family.
_Avoid_: Backup model, secondary model

## Pressure-test language

**Pressure test**:
An adversarial review in which a critic attacks the main agent's position
until the position holds or a round cap ends the review. It ends with a saved
conclusion.
_Avoid_: Discussion with Codex, critic review

**Critic**:
The read-only model that attacks the position in a pressure test. It comes
from a model family other than the main agent's.
_Avoid_: Skeptic

**Flag**:
A safeguard action by a model provider on one critic call, one worker, one
panelist, or the thread of a project lead, such as a policy error or a
refusal. A flagged lead is a project lead whose thread got a flag. A Claude
Code question to switch the model after a refusal is a flag too, and so is a
session that T3 Code continues on another model than the one that was asked
for.
_Avoid_: Safety stop, safety block

**Starting model**:
The model of the first critic call of a pressure test: the primary model, or
the fallback model when the user or a calling skill chooses it.
_Avoid_: Chosen model, initial model

**Pressure-test packet**:
The context that the main agent gives the critic in each round of a pressure
test: the goal, the current position, the decision boundary, evidence,
assumptions, earlier objections and their handling, and, for a choice, the
options considered. In a packet with several questions, each question has an
ID. A later packet holds only the changes since the last round.
_Avoid_: Critic context packet

**Converged**:
The state of a pressure test, or of one question in it, when the critic's
latest assessment of the current answer raises no substantive objection, or
raises only refinements outside the decision boundary. A packet with several
questions converges only when the critic's latest reply clears every question.
The main agent's own disposition does not make a question converged.
_Avoid_: Approved

**Narrow retry**:
The single retry of a critic call that reached a time limit. It asks the
critic for less than the call that it repeats: a one-line assessment of each
question ID that the packet lists, then only the strongest objection.
_Avoid_: Timeout retry

## Project-evaluation language

**Project evaluation**:
A run of the project-eval skill. Evaluators search a target or a whole
project, a verifier checks each finding, and one report results.
_Avoid_: Deep eval, audit

**Evaluator**:
An agent in a project evaluation that searches one or more dimensions of a
target for findings.
_Avoid_: Eval critic

**Verifier**:
An agent in a project evaluation that checks findings against the current
project and gives each one a verdict before the report includes it.
_Avoid_: Judge

**Dimension**:
One of the eight areas that an evaluator covers, such as Security or User
Experience. An angle is a topic inside one dimension.
_Avoid_: Cluster, direction

## Panel-review language

**Panel review**:
A review in which several panelists review one target separately, in rounds,
and one report shows where they agree. The first round is blind. In each later
round, each panelist votes on one numbered list of the findings of the round
before, without panelist names. The report comes from the last round only. A
panel check is a check that a project lead's worker runs as a panel review. It
checks a worker's result, or a plan or a decision that a worker waits on.
_Avoid_: Council, model vote

**Panelist**:
One model in a panel review. Every panelist gets the same prompt, and none
changes anything.
_Avoid_: Council member

## Project-lead language

**Project lead**:
A T3 Code thread that runs the t3-project-lead skill and owns one lead state.
It talks with the user, plans the project's work, starts each task in a
worker, and judges the workers' reports. It gives every other task to a
worker, even a small fix or a check of a result. A change of provider or model
keeps the thread as the lead; a fork becomes the lead only by a takeover.
It works only in its project: the T3 Code project of the lead thread and its
repository, with its issues, PRs, worktrees, and threads. For work of another
project, it only reports to that project's lead or has a worker file an issue
in that project's tracker. It never lists or offers that work.
_Avoid_: Orchestrator, director, coordinator

**Worker**:
A T3 Code child thread that a project lead starts for one task, in its own
worktree. The user can write to it. T3 Code settles a worker by itself when
its turn ends, also while it waits on the user, unless the thread is pinned
or has a marked wait for its job watch. So the lead pins each worker until its task is
verified or cancelled, and keeps the pin while a waiting item of its thread
is open. When a worker finishes, the lead settles its thread in T3, before
the close-out of its batch. Only while a failed thread start is open, the
lead gives the next task to a finished worker that is not settled yet and
that waits on the user for no item. It never reuses a settled worker.
_Avoid_: Subagent

**Provider tier**:
An ordered group of targets in a project's tiers file or the user's default
tiers file. Each target pairs a provider instance with a model and its
options. A project lead uses the first eligible tier for a new task. A
worker at a usage limit tries its own tier first. Within a tier, the script
orders instances by headroom. It gives each eligible model on the selected
instance in that tier an equal chance. The user can name an instance, a
model, or both. The lead runs outside the first tier so one usage limit
cannot stop the lead and its workers together.
_Avoid_: Provider pool

**Flag route**:
The order of retries after a worker gets a flag. The route tries the
worker's provider tier first, then the other tiers in order, then the user.
If a model got a flag on this task, the route skips it on every instance.
Without provider tiers, it tries a Codex instance, then claude-sonnet-5-6
on a Claude Code instance, then the user. It skips each step that got a
flag on this task.
_Avoid_: Fallback order, retry order

**Headroom**:
The percentage of a usage limit that is left divided by the percentage of
its window that is left. A five-hour window counts twice this ratio. A
provider instance uses the lower headroom of its five-hour and weekly
account windows, or the only known value. A ratio below 1, before the
doubling, means usage exceeds an even pace. The instance can still have
capacity.
_Avoid_: Remaining quota, usage left

**Usage setting**:
The user's choice, for one Codex provider instance, of whether a project
lead reads its usage: allow, deny, or inherit. Without a choice, the
instance inherits the usage access that the user gave in T3 Code. An allow
counts only for the login file that the instance had when the user chose. A
deny also stops the read of each other instance with that login file. A new
sign-in to another account in the same file keeps the setting.
_Avoid_: Usage preference, usage opt-in

**Brief**:
The prompt that starts a worker: a line that loads a skill, the task, its
success criteria, the lead's decisions, and the form of the worker's report.
A brief for a read-only task, such as a check of a result, names what the
worker must not change, and loads no skill, except panel-review for a panel
check. A brief for an open design allows edits to the glossary, the ADRs, and
the list that links them, and allows the spec issue after the user approves
the design. When the user asked for a read-only design, the brief quotes that
request, and the worker writes drafts instead.
_Avoid_: Handoff, worker prompt

**Close-out worker**:
The worker that runs the navigation retrospective of a batch with merged PRs,
and then repo-cleanup. The project lead settles the batch's workers before it
starts the close-out worker: a settled thread stays readable, and its session
logs stay on disk, so the retrospective still reads them. The lead names each
worktree that only settled tasks record, and the close-out worker passes it to
repo-cleanup as ended. Its cleanup removes only what the plan removes, and the
hook logs and planning folders of the merged or accepted tasks that the lead
names. It removes nothing that an unsettled T3 Code thread uses.
_Avoid_: Cleanup worker, retro worker

**Task**:
The unit of a project lead's plan: one brief for one worker, with its success
criteria. A task can cover several issues and pull requests. A close-out, a
read-only check of another task's result, and the discovery task are tasks too.
_Avoid_: Worker job

**Read-only task**:
A task that leaves no change in the project, such as a check, a triage, or
the discovery task. An open design is no read-only task, because its worker
writes glossary terms and ADRs.

**Routine allowance**:
The user's file for one project that sets its job limits: the targets, the
CPUs, GPUs and storage of each compute job, and the number of jobs that can
run at the same time.
_Avoid_: Routine budget, standing approval for routine work, routine policy

**Project system list**:
The remote systems that agents may use for a project's **compute jobs** and
the accounts they may charge on each system that requires a project code.
A listed account can lose access to a system.

**Compute job**:
One start of a computation, such as a training run or a data check, or one
submission to a scheduler. Its estimated run time decides if it needs a
double check or the user's yes. A task can start many compute jobs.
_Avoid_: Routine launch, routine job

**Double check**:
A review by a separate read-only agent before a compute job of more than 4
hours starts. It judges if the job is useful, if it can run faster, and if it
fully uses its CPUs and GPUs. It is no approval by the user.
_Avoid_: Job approval

**Retry**:
A start of the same work after it started and failed, with nothing changed.
A run after a repair is no retry. A provider retry is something else: it
starts no compute job.
_Avoid_: Rerun after a fix

**Provider retry**:
A message with which the project lead resumes a worker in the same thread
after a run of that worker failed on a transient provider error, such as a
model at capacity. The lead waits before each one, and the wait gets longer. A
flag, a usage limit, and a permanent error get no provider retry.
_Avoid_: Automatic restart, resubmission

**Worker replacement**:
The replacement of a worker whose provider error does not clear. The new
worker continues the same task and becomes the job owner of the open compute
jobs. It submits no job again.
_Avoid_: Worker handoff, failover, job migration

**Job owner**:
The one worker that watches a compute job and acts on its job events. It is
the worker that started the job, until the project lead names another one. A
compute job has a job owner until it ends, so a task with an open compute job
is not finished.
_Avoid_: Job monitor, slot owner

**Job watch**:
The wait of a job owner for its open compute jobs, on a scheduler or on a
plain host, during which no model runs. It ends at the first job event or at
its time limit.
_Avoid_: Job monitoring, job polling

**Job event**:
A change that ends a job watch, so that the job owner acts: a compute job
ended, became a stuck job or a stalled job, or can no longer be observed. The
acceptance or the start of a job is no job event.
_Avoid_: Job notice, status update

**Stuck job**:
A compute job that waits to start and cannot, or that waits longer than the
job watch allows. It does not run, unlike a stalled job.
_Avoid_: Blocked job

**Stalled job**:
A compute job that runs but shows no progress for longer than its job owner
accepts.
_Avoid_: Hung job, silent job

**Estimated finish**:
The time when a running compute job should end: its actual start plus the run
time that its job owner estimated. A job that still waits has none. It is not
the time limit, at which the system stops the job.
_Avoid_: ETA, expected end

**Early question**:
A message with which a worker wakes the project lead before its task ends,
because it needs a decision that it cannot make itself. The lead answers it,
or makes it a waiting item when only the user can decide. A job event alone is
no reason for one.
_Avoid_: Progress message, interim report

**Discovery task**:
A read-only task that collects the open issues, pull requests, unsettled T3
Code threads, and worktrees or branches with uncommitted or unpushed changes
of a project, with what waits on the user, and lists all of them in groups.
Its report gives only links and counts, so that no issue or pull request text
reaches the project lead. The project lead shows the list, asks the user no
question, and starts no second discovery.
_Avoid_: Survey, scan task

**Batch**:
The tasks whose workers a project lead settles as one group. A batch with a
merged pull request then gets one close-out worker. A batch does not decide
when a task starts.
_Avoid_: Wave

**Verified**:
The state of a task whose result the project lead accepted against its success
criteria. A task with a pull request is verified only after each of its pull
requests merges. Only the user approves; a project lead verifies.
_Avoid_: Approved

**Settle**:
To mark a thread as finished in T3 Code. Settling removes no
worktree: T3 Code removes a thread's worktree when the thread is deleted or
its pull request merges, if its settings say so. A project lead settles the
workers of a batch before the batch's close-out, except a worker that waits
on the user. A settled thread stays readable, and its session logs stay on
disk, so the close-out worker still reads its sessions. The close-out can
then remove the worktree of a settled task.
Only the user settles or archives a project lead's own thread; the project
lead never does, also after it finishes. An archive is another T3 Code action
that also takes a thread off the active list.
_Avoid_: Archive

**Lead state**:
The record of a project lead's outcome, success criteria, tasks, waiting items,
decisions, and user rules. The project lead changes it only through its step
script.
_Avoid_: lead.md, lead notes

**Lead dashboard**:
The view of a project lead's running and pr-open tasks, the open compute jobs
of its workers, all waiting items, the ten latest verified results and
decisions, and the project's routine allowance. The step script generates it
from the lead state, the allowance file and the last checks of the job
watches, and a job watch updates its jobs. The status line links to it. Its
history link opens all retained tasks, results and decisions. It is for the
user: the project lead never reads or edits it, and works from the lead state.

**User rule**:
A rule that the user gives a project lead for all later work, such as an
install of the plugins after each merge. The lead state keeps it with its
timing, the step or the task change that makes it due. Each step shows its
rules before its own text. A rule gets another timing only after the user
agrees. Unlike a decision, a user rule applies again each time its step comes.
It is not one of the standing rules of a presenter.
_Avoid_: Standing decision, user preference

**Due line**:
A line of the step script that names one action that the lead state makes due,
such as the settle of a verified task's worker. A kind with many due lines
shows as one line with their count and the command that lists them all.
_Avoid_: To-do, reminder line

**Step in progress**:
A step that the project lead printed and has not finished with an accepted
report or another main step. The lead state records it, so that the project
lead can print it again after a context summary or a takeover.
_Avoid_: Current step, active step

**Takeover**:
The move of a lead state to another T3 Code thread, such as a fork of the
project lead or a new thread in the lead's worktree. After it, the earlier
thread can read the lead state but cannot change it.
_Avoid_: Handoff

**Waiting item**:
An entry in the lead state for something that only the user can give: a
decision, an approval, access, or the answers to a worker's questions. It keeps
one number, which is never reused. A worker's item points to the worker's
thread. Of the worker's decisions, it holds only their count and the
worker's own Recommended lines, copied word for word: never a question or a
summary. The lead dashboard shows each item in full and says where to
answer. The status line, the waiting list, and the dashboard label the
waiting items "decisions for you". The status line counts a waiting item as
new if the lead added or changed it since the last accepted report. A
waiting item is separate from an agent capture.
_Avoid_: Open item, pending item

**Approval relay**:
A message to a worker that carries the user's answer to one decision from
another T3 Code thread, of any project. The answer can be a request from
before the question. The relay cites the message with the answer: one that the
user typed, or one that another session sent, such as a voice approval. The
worker acts on it only after the check of that message passes, and asks the
user otherwise. Any decision can take an approval relay.
_Avoid_: Forwarded yes, passed-on approval

## Lean-tests language

**Test seam**:
The public boundary where a test observes behavior without reaching inside.
The term comes from Matt Pocock's tdd skill.
_Avoid_: Test boundary

**Test tier**:
A named set of tests with a trigger, a command, and a time budget: inner
loop, hand-off, or full.
_Avoid_: Test level, stage

**Kill set**:
The mutants that one test kills in a full kill matrix of a prune scope.

**Killed set**:
The mutants of a prune scope that at least one in-scope test kills. Every
mutant in it must stay killed after a removal batch.
_Avoid_: Mutation score

**Protected test**:
A test that lean-tests never deletes or merges: a regression,
characterization, security, compatibility, or performance test, or the one
happy-path test of a test seam.

**Tautological test**:
A test whose check cannot fail whatever the product code does: it compares
a constant with itself, or it computes the expected value the way the code
does.

**Unmeasured test**:
A test whose run covers no line that the measurement uses: in check, no
measured product line; in prune, no line that a mutant changes. For
example, the test runs the code in a subprocess, reaches only product
modules without mutants, or runs only code that gets no mutant, such as a
docstring, `__repr__`, or a logging call. Coverage data says nothing about
its value.

**Redundant test**:
A measured, unprotected test whose kill set is empty or covered by one
retained test, whose scenario is no distinct input class, and whose every
checked property maps to an assertion in a retained test.
_Avoid_: Useless test, dead test

**Gate unit**:
The change that the weakening gate checks as one whole. By default it is the
whole range from the merge base of the base ref and the head ref to the head
ref. With `--per-commit`, each commit is one gate unit.

**Mixed change**:
A gate unit that changes product code.
_Avoid_: Mixed unit

**Test weakening**:
A test-side change that can lower what existing tests detect, such as
removing, skipping, loosening, or rewriting an existing test. The weakening
gate reports it in any gate unit.

**Weakening gate**:
The lean-tests check that fails a mixed change with a behavior-change,
weakening, or unclassified test-side item.

**Catching test**:
A new test that fails with an assertion failure when it runs against the base
product code.

**Hardening test**:
A new test that passes when it runs against the base product code.

**New-API test**:
A new test that fails against the base product code with a collection error,
a setup error, or an exception other than an assertion failure.

**Pinned requirement source**:
The user's request, or a spec or issue text, recorded with a SHA-256 hash
before implementation starts. An acceptance reviewer needs one to accept a
failing weakening-gate item.
_Avoid_: Pinned source

**Acceptance reviewer**:
A fresh-context agent in an autonomous run that may accept a failing
weakening-gate item, only by quoting a whole sentence of a pinned
requirement source. A human may also accept such an item, without a quote.
The author of a change never accepts its own items.

## Suite-run language

**Suite lock**:
The lock that `run_suite.py` takes for one suite, one command in one folder,
in the Git common folder. All worktrees of a repository share it, so two
runs of the same suite run one at a time.
_Avoid_: Test lock, run lock

**Priority marker**:
The file `run-suite-priority.json` in the Git common folder. A repository's
merge-lock tool writes it to name the worktree that holds the merge lock.
While the marker is fresh, each `run_suite.py` run in another worktree waits
before it takes a suite lock.
_Avoid_: Priority lock, merge marker

## Git policy language

**Branch creation**:
A git command whose own arguments name a new or reset local branch. A command
that copies the name of an existing remote-tracking branch is not a branch
creation.

## Safety guard language

**Data pipeline**:
A pipeline of a shell command whose commands only read and print the heredoc
body or here string of the pipeline, and write no file. When no other command
of the text can change the program that a command runs, the safety guard reads
such a body as data, also when another command of the text runs a shell.
_Avoid_: Safe pipeline, data command

## Grilling language

**Question filter**:
The checks that a candidate interview question must pass before the agent
asks it. The answer is not already available, research cannot settle it, the
answer can change the plan, and its prerequisites are settled.
_Avoid_: Quality gate, question triage

**Planning folder**:
The Git-ignored folder that holds one task's disposable planning files,
research notes, and research scripts.
_Avoid_: Planning directory, scratch dir

## Retrospective language

**Navigation retrospective**:
A review of earlier agent sessions for problems that cost a run significant
time or work, such as slow information searches and stale guidance. It
proposes changes for a human to choose.
_Avoid_: Lessons learned, retro fixes

**Session coverage**:
The checkout, its linked worktrees and the session folders that a
**navigation retrospective** covers. Added worktrees are not part of it.

**Reader group**:
The set of sources that one reader examines in a **navigation retrospective**.

**Steering file**:
A file whose purpose is to tell an agent how to work: `AGENTS.md`,
`CLAUDE.md`, and `GEMINI.md` at any level, contributor and coding-standards
documents, agent documents, and skill and agent definitions with their
references. A glossary, code, tests, scripts, hooks, and a README are not
steering files.
_Avoid_: Memory file

**Proposal issue**:
An issue that a navigation retrospective files so that a human can choose
whether to make a proposed change.
_Avoid_: Retro follow-up

## Review language

**Comparison commit**:
The fixed commit that a code review compares a ticket's change with. The
review reads every change since that commit.
_Avoid_: Review base, base SHA

**Full review**:
The first code review of a ticket's change. It reads the whole change since
the comparison commit, against the repository's standards and the ticket.
_Avoid_: Broad review, review swarm

**Focused check**:
A review of one fix. It reads only the changes of the fix and the findings or
the failing check that the fix closes. It confirms that the fix closes them and
adds no blocking finding. It is not a second full review.
_Avoid_: Re-review, second review

**Blocking finding**:
A review finding that stops the merge until a fix closes it: a regression that
a failing run or a reproducible case shows at the head, a missed ticket
requirement, a broken cited rule, or shipped text that the change makes false.
A problem present at the comparison commit is a blocking finding only when the
ticket requires its fix.
_Avoid_: Must-fix finding, critical finding

**Safety check**:
A check whose purpose is to stop an unsafe action, such as a hook that blocks
a dangerous shell command. A safety check fails closed when it blocks an
action that it cannot decide. It fails open when it allows an action that it
cannot decide.

**Threat model**:
Whom a safety check defends against, such as a cooperative agent that runs a
command by mistake. An input outside the threat model is out of scope for the
check.

## Automode language

**Automode run**:
One execution of the matt-automode workflow for one task, from its first
phase to its report. Run in the research layout language is a separate term.
_Avoid_: Automode session

**Phase**:
One of the eight numbered parts of an automode run: grilling, spec, tickets,
implement, review, PR, cleanup, and retro. Phases 4 to 6 run once for each
ticket. Step names a step of the project lead, or a numbered action in a
phase.
_Avoid_: Automode step

**Phase rules**:
The rules of each phase of an automode run, and of the parts that serve
several phases, as one text for the three hosts. The step script prints the
phase rules of the current phase, and any part on request. The steps of a
phase are its numbered actions with the facts of the run.

**Gate**:
A check that must pass before a phase starts or before a guarded command
runs. A script or a hook decides a gate; a sentence in a skill is not a gate.

**Run state**:
The stored state of one automode run, in the planning folder of the checkout
where its session started. It changes only through the step script of
matt-automode.
_Avoid_: Gate log, steps file

**Checked fact**:
A fact of an automode run that a script reads from Git, GitHub, or a file at
the time of the check.
_Avoid_: Verified fact

**Attested fact**:
A statement by the agent that the judgment of a phase is complete, stored
with a pointer to its evidence. A script checks only the structure of the
evidence; no script and no separate grader decides whether the statement is
true. An attested fact passes a judgment phase (phases 1 to 3) or records the
head that the full review of phase 5 covers. The stop of a ticket is an
attested fact with its reason in place of evidence.
_Avoid_: Self-approval, claimed fact

**Guarded command**:
A command of an automode run that a gate of the automode hook checks before
it runs. The first hook slice guards one command: the merge, as
`gh pr merge` in a shell call or the T3 merge tool.
_Avoid_: Protected command

**Session record**:
A file of the automode hook, named by a Claude Code session ID, that ties the
session to the working trees of its automode runs. The hook writes it when
the session runs a command of the step script. The gates and the reminder of
the hook act only in a session with a session record. When a session loads
the matt-automode skill, the hook adds one line of context, also without a
session record: run `init`, or `status` when a run is open. Claude Code keeps
the session ID after a compaction and a resume, so the record holds. The
session record of pressure-test, the saved record of a debate, is a separate
term.

**Gate mode**:
The setting of one gate of the automode hook: off, observe, or enforce. The
gate settings file of the project, read at the default branch, sets it. A
missing file or key means observe.
_Avoid_: Gate level

**Merge permit**:
The record that the step script stores when `ticket permit` passes for one
ticket: the time, the ticket, the PR, and the head. The command checks the
gates of the merge on GitHub and prints the merge command; it runs no merge.
The merge-permit gate of the automode hook needs a merge permit for the PR
and the head of the merge. A merge permit counts only while its ticket is in
progress, after its phase 5 record.
_Avoid_: Merge token, merge approval

**Stopped ticket**:
A ticket of an automode run that stops before its merge, with a reason that
`ticket stop` records, such as a blocking finding that the one fix does not
close. `finish` refuses while a ticket of the run is open with no merged PR
and no stop. `ticket start` starts a stopped ticket again.
_Avoid_: Abandoned ticket, skipped ticket

**Observation**:
The record of a guarded command that a gate in observe mode allowed and that
enforce mode would block. The final report lists each observation.

**Verify run**:
The record of a start of the project's verify skill in a session with a
session record: the time, the HEAD commit, and the content of each file that
differs from HEAD. It shows that the verify skill started on that content,
not that it passed.

**Sandbox probe**:
One of the two checks that `init` and `status` of the step script run: a
write of a file in the Git common folder, and one GitHub read with a
timeout. When a sandbox probe fails, the view names each command of the
current and later phases that needs a run outside the sandbox.
_Avoid_: Sandbox check, permission probe
