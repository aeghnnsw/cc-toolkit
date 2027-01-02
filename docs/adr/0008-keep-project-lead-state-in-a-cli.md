# Keep the lead state in the step script

> **Superseded in part (2027-01-01, issue #1233).** A job watch also updates
> the Jobs section of the dashboard. Read
> [ADR 0027](0027-show-the-workers-jobs-in-the-lead-dashboard.md).

> **Superseded in part (2027-01-01, issue #1226).** `start` groups a large
> kind of due line, each step prints its user rules first, the lead state
> records the steps in progress, and the `pr` and `ask` steps hold parts of
> `report`. Read [ADR 0026](0026-print-lead-guidance-before-its-action.md).

> **Superseded in part (2026-12-30, issue #1220).** The user can allow or
> deny the usage reads of a Codex account for the lead, apart from T3. Read
> [Codex usage reads apart from T3](#codex-usage-reads-apart-from-t3).

> **Superseded in part (2026-12-30, issue #1218).** After a provider error,
> `task worker` keeps the replaced worker pinned until its task ends. Read
> [ADR 0023](0023-let-the-job-owner-watch-its-jobs-without-a-model.md#d5-who-detects-a-failure-and-who-retries).

> **Superseded in part (2026-12-30, issue #1214).** The hook looks for an
> open design in the whole brief, and only `brief` states the panel rule.
> Read [Design briefs](#design-briefs).

> **Superseded in part (2026-12-25, issue #1203).** The script reads the
> Claude Code usage limits without the `/usage` command. Read
> [Claude Code usage without the session scan](#claude-code-usage-without-the-session-scan).

> **Superseded in part (2026-12-25, issue #1198).** The lead state has no
> routine grants, and the lead makes no allowance offer. Read
> [Routine grants](#routine-grants) and
> [ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).

> **Superseded in part (2026-12-23, issue #1189).** The lead can show an
> allowance offer with a worker's question about a launch. Read
> [Routine grants](#routine-grants).

> **Superseded in part (2026-12-20, issue #1154).** The lead can also
> answer a question about making a small fix or opening its PR. Read
> [Small fixes](#small-fixes).

> **Superseded in part (2026-12-20, issue #1153).** The lead can answer a
> question about a covered launch with the routine grant ID. The dashboard
> also uses the project's routine records. Closing a grant takes a second
> lock for the project ledger. Read
> [Routine grants](#routine-grants) and
> [ADR 0021](0021-let-workers-proceed-within-a-routine-allowance.md).

> **Superseded in part (2026-12-20, issue #1149).** The status line labels
> the blocked tasks "blocked on you" and the waiting items "decisions for
> you". Read [Status line labels](#status-line-labels).

> **Superseded in part (2026-12-20, issue #1141).** The Codex usage reads
> run one after the other. Read
> [Codex reads one after the other](#codex-reads-one-after-the-other).

> **Superseded in part (2026-12-20, issue #1048).** The usage reader resolves
> a left-out home as T3 does, and a Codex shadow home holds the login. Read
> [Provider homes with T3 defaults](#provider-homes-with-t3-defaults).

> **Superseded in part (2026-12-13, issue #1133).** A Codex target can
> write shared Git state unless its tiers entry sets `canWriteSharedGit` to
> `false`. Read
> [Shared Git write access by default](#shared-git-write-access-by-default).

> **Superseded in part (2026-12-12, issue #1118).** The step script
> generates a dashboard and history. Chat reports end with one status line
> and a Dashboard link. Read [Lead dashboard](#lead-dashboard).

> **Superseded in part (2026-12-12, issue #1033).** The lead hook reads
> the step text before delegation. Read [Worker briefs](#worker-briefs).

> **Superseded in part (2026-12-12, issue #1038).** Check decision evidence
> before releasing a worker. Read [Decision evidence](#decision-evidence).

> **Superseded in part (2026-12-11, issue #1014).** With tiers, a Codex target
> needs confirmed access for tasks that write shared Git state.
> Read [Shared Git write access](#shared-git-write-access).

> **Superseded in part (2026-12-11, issue #1013).** The waiting list
> groups unchanged numbers on one line.
> Read [Short waiting list](#short-waiting-list).
>
> **Superseded in part (2026-11-22, issue #531).** In a recorded session, the
> hook also passes the calls of a gtd-inbox capture. Read
> [GTD agent captures](0007-gate-the-project-lead-with-a-session-checked-hook.md#gtd-agent-captures)
> in ADR 0007.
>
> **Superseded in part (2026-11-23, issue #543).** repo-cleanup keeps each
> worktree that holds a lead state by a rule of its own, in every mode, and a
> test checks the rule. Read
> [Cleanup of a lead worktree](#cleanup-of-a-lead-worktree).
>
> **Superseded in part (2026-11-23, issue #544).** `start` also changes the
> lead state once after a takeover: it removes the takeover mark and appends
> one event. Read
> [`start` after a takeover](0009-bind-the-lead-state-to-its-t3-thread.md#start-after-a-takeover)
> in ADR 0009.
>
> **Superseded in part (2026-11-23, issue #545).** The step script has ten
> steps: the `discover` step starts the discovery task of a new lead. Read
> [The discover step](#the-discover-step). (Superseded in part: it has twelve
> steps, with `pr` and `ask`; read [ADR 0026](0026-print-lead-guidance-before-its-action.md).)
>
> **Superseded in part (2026-11-23, issue #528).** repo-cleanup removes a
> clean branch with no commit of its own after 60 minutes, and in every mode
> reads the planning folders of each worktree that it would remove. Read
> [Cleanup of a branch with no commit of its own](#cleanup-of-a-branch-with-no-commit-of-its-own).
>
> **Superseded in part (2026-11-23, issue #555).** `start` prints a compact
> view; `show` prints the full view. Read
> [The compact start view](#the-compact-start-view).
>
> **Superseded in part (2026-11-24, issue #567).** `task verified` needs the
> count of decisions that the report numbers for the user. With a count above
> 0, it takes one task name. Read
> [Decisions of a finished worker](#decisions-of-a-finished-worker).
>
> **Superseded in part (2026-11-24, issue #577).** With `--main-only`, the
> plan lists each planning folder that a worktree removal deletes. Read
> [The planning folders of a removed worktree](#the-planning-folders-of-a-removed-worktree).
>
> **Superseded in part (2026-11-24, issue #574).** A `start` run in a command
> list also records a session. Read
> [Start in a command list](0007-gate-the-project-lead-with-a-session-checked-hook.md#start-in-a-command-list)
> in ADR 0007.
>
> **Superseded in part (2026-11-24, issue #578).** The cleanup plan also
> keeps each worktree that an unsettled T3 Code thread owns, read with the
> `t3` CLI. Read
> [The worktrees of T3 Code threads](#the-worktrees-of-t3-code-threads).
>
> **Superseded in part (2026-11-24, issue #604).** The hook passes
> `pull_request_read` only with `sections` set to `["checks"]`, and a worker
> sets triage labels. Read
> [The sections of pull_request_read](#the-sections-of-pull_request_read).
>
> **Superseded in part (2026-11-25, issues #599, #602, and #603).** `init`
> makes the lead folder and its ignore rule with `planning_folder.py`, and
> writes a `.gitignore` of `*` only when Git's `info/exclude` file cannot be
> written. `start` prints the fixed lead steps once in each thread.
> `task start-failed` records a thread that did not start. Read
> [The lead folder, failed starts, and the steps once](#the-lead-folder-failed-starts-and-the-steps-once).
>
> **Superseded in part (2026-11-26, issues #632 and #638).** The hook passes
> `pull_request_read` with `sections` or `include` set to `["checks"]`, and
> blocks `t3_thread_read` without `maxCharsPerItem`. Read
> [Both check parameters of pull_request_read, and the page size of t3_thread_read](#both-check-parameters-of-pull_request_read-and-the-page-size-of-t3_thread_read).
>
> **Superseded in part (2026-11-26, issues #631 and #633).** `task verified`
> refuses a running task with no recorded PR unless the lead gives
> `--no-pr`. `task worker` settles each task whose thread it takes, also
> before the close-out of that task's batch. `wait --settles` gives a settle
> that T3 refuses to the user. Read
> [A recorded PR, a taken thread, and a refused settle](#a-recorded-pr-a-taken-thread-and-a-refused-settle).
>
> **Superseded in part (2026-11-26, issue #645).** Only the user settles the
> lead thread. `finish` and the `report` step tell the lead to leave its
> thread open, and the hook blocks a lead's settle of its own thread. Read
> [Only the user settles the lead thread](#only-the-user-settles-the-lead-thread).
>
> **Superseded in part (2026-11-26, issue #639).** A batch close-out removes
> the worktrees of its verified tasks: the cleanup plan keeps no worktree of a
> `verified` or `closed-out` task once the close-out task of its batch has
> started, and the worker of such a task is no idle worker. Read [Decision numbers, close-out cleanup, and answers in worker threads](#decision-numbers-close-out-cleanup-and-answers-in-worker-threads).
> (The removal is superseded by
> [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md) on
> 2026-12-04, issue #819: the cleanup plan keeps these worktrees while their
> tasks are not `settled`. The idle-worker rule is superseded by ADR 0018 on
> 2026-12-04, issue #820: a started close-out does not end an idle worker.)
>
> **Superseded in part (2026-11-26, issues #612 and #621).** Only `init`,
> `takeover`, and a `start` of the thread that owns the lead state record a
> session, and `unmark` removes a wrong record. In a recorded session, the
> lead may also read its saved tool outputs and gtd-inbox files. Read
> [Lead threads only](0007-gate-the-project-lead-with-a-session-checked-hook.md#lead-threads-only)
> in ADR 0007.
>
> **Superseded in part (2026-11-26, issue #666).** A lead works only in its
> own project. The discovery worker collects only the open work of the
> lead's project, and in a recorded session the hook blocks the T3 calls
> that name a project, all projects, or a Scratch folder. Read
> [A lead works only in its own project](#a-lead-works-only-in-its-own-project).
>
> **Superseded in part (2026-11-27, issues #659, #660, #668, and #669).** The
> lead pins each worker until its task is verified or cancelled, a worker
> link is the T3 link of the thread, the hook blocks a lead's archive of its
> own thread, and the open PRs of one package merge in one order. Read
> [Pinned workers, thread links, and the merge order](#pinned-workers-thread-links-and-the-merge-order).
>
> **Superseded in part (2026-11-28, issues #679 and #680).** A worker keeps
> its pin while a waiting item of its thread is open, no settle accepts it
> then, and an idle worker waits on the user for no item. A usage limit is no
> flag. Read
> [Pins while an item waits, and usage limits](#pins-while-an-item-waits-and-usage-limits).
>
> **Superseded in part (2026-11-30, issue #682).** `dispatch` and the move of
> a worker at a usage limit choose the provider instance from the user's
> tiers file. Read [Provider tiers](#provider-tiers).
>
> **Superseded in part (2026-12-01, issue #693).** For one issue or PR
> action, a yes that another session passes on counts for a worker as an
> approval relay that `approval_relay.py` accepts. A protected step keeps the
> direct yes. Read
> [ADR 0013](0013-accept-a-relayed-yes-only-from-a-checked-user-message.md).
>
> **Superseded in part (2026-12-02, issue #727).** The user's answer to any
> decision reaches a worker as an approval relay, and no step is protected.
> The lead counts a message that another session sends to its thread, such
> as a voice approval. Read
> [ADR 0014](0014-relay-the-users-answer-to-any-decision.md).
>
> **Superseded in part (2026-12-03, issue #732).** The hook blocks a lead's
> `create_issue` whose body has no T3 thread link. Read
> [A lead's issue names its source thread](#a-leads-issue-names-its-source-thread).
>
> **Superseded in part (2026-12-03, issue #756).** A flagged worker restarts
> on the flag route: the Codex targets of the tiers, then claude-sonnet-5-5
> on the Claude Code targets, then the user. `task flag` records each flag,
> and the hook blocks a send to a flagged thread. Read
> [The flag route](#the-flag-route).
>
> **Superseded in part (2026-12-03, issue #694).** Inside a tier, `dispatch`
> and `flag` put the Codex targets in order of weekly headroom, which the
> script reads with `account/rateLimits/read` of each login, and mark a Codex
> instance at its usage limit. Read
> [Codex usage in a tier](#codex-usage-in-a-tier).
>
> **Superseded in part (2026-12-04, issue #800).** A worker item carries the
> worker's Recommended lines, copied word for word, and `start` names each
> open `needs-triage` issue that no unfinished task or waiting item names.
> Read
> [Recommended lines and new needs-triage issues](#recommended-lines-and-new-needs-triage-issues).
>
> **Superseded in part (2026-12-03, issue #783).** The "Type in that thread"
> section prints each item with its number, so that the user can name it,
> and the "Waiting on you" header counts every item. Read
> [Numbers in the typed section](#numbers-in-the-typed-section).
>
> **Superseded in part (2026-12-04, issue #819).** repo-cleanup reads no
> batch state: session logs keep the worktree of an accepted task, a task
> that is not `settled` keeps its worktree also after the close-out of its
> batch starts, and no run waits for the window end. A caller names the
> worktrees whose sessions have ended with `cleanup_plan.py --ended`. Read
> [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).
>
> **Superseded in part (2026-12-04, issue #784).** The Codex step of the
> `task flag` route lists the Codex targets as `dispatch` does. Read
> [The Codex step of the flag route](#the-codex-step-of-the-flag-route).
>
> **Superseded in part (2026-12-04, issue #820).** The lead settles the
> workers of a done batch before its close-out, and `task add --kind
> closeout` refuses while a task of the batch has a settle due. A started
> close-out does not end an idle worker. The `closeout` step names the
> worktrees that only `settled` tasks record, for repo-cleanup `--ended`.
> Read [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).
>
> **Superseded in part (2026-12-04, issue #828).** The flag route takes the
> kind of an instance from its driver in the T3 settings file, and the step
> waits up to about 25 seconds for the Codex usage reads. Read
> [The driver of a route target](#the-driver-of-a-route-target).
>
> **Superseded in part (2026-12-04, issue #850).** Each project has its own
> tiers file; the user's tiers file is the default tiers file for a project
> without one.
> Read [Tiers for each project](#tiers-for-each-project).
>
> **Superseded in part (2026-12-04, issue #842).** `start` prints each running
> or pr-open task as one compact line, without its title or worker link, and
> the `report` step prints the Running lines with the worker links. Read
> [Compact task lines in start](#compact-task-lines-in-start).
> The [lead dashboard](#lead-dashboard) supersedes the Running lines.
>
> **Superseded in part (2026-12-05, issue #942).** One provider instance can
> be in two targets with different models. A worker at a usage limit moves
> to another target of its tier first. With a tiers file, the flag route
> takes the other targets of the flagged worker's tier, then the other tiers
> in tier order. Read
> [Two models on one instance](#two-models-on-one-instance).
>
> **Superseded in part (2026-12-10, issue #1007).** The cleanup plan reads
> the merged PRs once for the whole plan, with one `gh pr list` call, in
> place of one or two calls for each branch. Read
> [One read of the merged PRs](#one-read-of-the-merged-prs).
>
> **Superseded in part (2026-12-11, issue #1011).** Within a tier, the
> script ranks provider instances by headroom and then chooses a model.
> Read [Target selection within a tier](#target-selection-within-a-tier).
>
> **Superseded in part (2026-12-22, issue #1183).** No due line or step
> directs the lead to `finish`: the lead runs it only when the user asks.
> Read [Only the user ends the lead state](#only-the-user-ends-the-lead-state).
>
> **Superseded in part (2026-12-24, issue #1195).** Headroom is a ratio of
> the limit left to the time left, not a difference. Read
> [Headroom as a ratio](#headroom-as-a-ratio).

A project lead kept its state in `lead.md`, which it changed by hand with
Read, Edit, and Write. The `plan` step said that the file "holds current
state, not history". That rule existed only as text, and under load the lead
broke it: in one lead run, `lead.md` grew to 193 lines with per-PR detail,
answered items, and old decisions. The
[retrospective of the fifth batch](https://github.com/aeghnnsw/cc-toolkit/pull/521#issuecomment-7082983484)
counted 47 of 77 lead calls only to keep `lead.md` current, and found that
the lead's clock times were guesses, 6 to 27 minutes ahead of UTC. The file
was in `.scratch/` of the main checkout, which a sandboxed lead in a T3
worktree cannot write, so about 45 of those calls ran with the sandbox off
([#511](https://github.com/aeghnnsw/cc-toolkit/issues/511)).

`t3_project_lead.py` now owns the lead state
([#530](https://github.com/aeghnnsw/cc-toolkit/issues/530)). Its nine steps
still print text, and new commands change the state: `init`, `outcome`,
`criteria`, `task`, `wait`, `done`, `decision`, `show`, `waiting`, and
`finish`. (Superseded in part by #544: `start` also changes the state once
after a takeover; read
[`start` after a takeover](0009-bind-the-lead-state-to-its-t3-thread.md#start-after-a-takeover)
in ADR 0009. Superseded in part by #545: the script has ten steps; read
[The discover step](#the-discover-step). Superseded in turn by
[ADR 0026](0026-print-lead-guidance-before-its-action.md): it has twelve.) The project lead changes its state
only through these commands.
(Superseded in part by [#1013](#short-waiting-list).)
This supersedes the rule of ADR 0007 that the step script only prints.

The script keeps the life cycle of each task and refuses every transition
that the life cycle does not allow. For example, it refuses to mark a task
with an open pull request verified, to start a task before each task that it
waits for (`--after`) is verified, and to settle a task of a batch with a
merged pull request before the batch's close-out task is verified.
(Superseded in part by #633: `task worker` settles a task whose thread it
takes, also before the close-out; read
[A recorded PR, a taken thread, and a refused settle](#a-recorded-pr-a-taken-thread-and-a-refused-settle).
Superseded by #820: the lead settles the workers of a done batch before its
close-out; read [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).)
It stamps each change with the real UTC time, refuses text over 200
characters, and prints a short view. `start` prints the step text, the UTC time, the view,
the due lines, and the list of what waits on the user, so that the lead
copies that list and does not write it from memory.
(Superseded by [Lead dashboard](#lead-dashboard).)
(Superseded in part by
#555: `start` prints a compact view; read
[The compact start view](#the-compact-start-view). Superseded in part by
#603: `start` prints the fixed lead steps once in each thread; read
[The lead folder, failed starts, and the steps once](#the-lead-folder-failed-starts-and-the-steps-once).
)
`finish` deletes the lead
state only when each task is in the `settled` state and nothing waits on the
user. (Superseded in part by #1183: the user must also ask for it; read
[Only the user ends the lead state](#only-the-user-ends-the-lead-state).)

The lead state is in `<top of the lead's working tree>/.scratch/<YYYYMMDD>-lead-<slug>/`,
with a `.gitignore` of `*`, `state.json`, `events.jsonl` (the history), and a
lock file. (Superseded in part by #599: Git's `info/exclude` file holds the
ignore rule, and the `.gitignore` is written only when that file cannot be
written; read
[The lead folder, failed starts, and the steps once](#the-lead-folder-failed-starts-and-the-steps-once).) The script runs as a shell command, inside the host's sandbox, and
each host lets a sandboxed command write a different set of folders:

- Claude Code: the working directory, `$TMPDIR` (a different path inside and
  outside the sandbox), and the Git common folder of a linked worktree.
- Codex (`workspace-write`): the working directory except `.git`, `.agents`,
  and `.codex`; `/tmp`; and `$TMPDIR`. The Git common folder is read-only.
- Antigravity (Default and Auto): project folders, temporary folders, and
  build caches.

So the lead's own working tree is the only folder that every host lets the
script write and that lasts as long as the lead. The Claude Code and Codex
rules were read from the
[Claude Code sandbox documentation](https://code.claude.com/docs/en/sandboxing)
and the Codex source
([`permissions.rs`](https://github.com/openai/codex/blob/main/codex-rs/protocol/src/permissions.rs)).
The Antigravity rule comes from the
[Antigravity sandbox documentation](https://antigravity.google/docs/sandbox.md)
only; it was not tested.

In a recorded session, the hook of ADR 0007 now allows only
`python3 "<script>" <subcommand> [arguments...]` as one simple command, and
reads of T3 attachments, also through one simple read command such as `cat`.
It blocks every other shell command, every other file read, and every file
edit, so it also blocks reads, edits, and `rm` of the lead folder.
(Superseded in part by #531: the hook also passes the calls of a gtd-inbox
capture.) (Superseded in part by #621: it also allows reads of the saved
tool outputs of the session and of gtd-inbox files.) So the
lead state changes only through the script. Only a three-word
`python3 "<script>" start` records a session. (Superseded by #574: that
command also records a session in a command list; read
[Start in a command list](0007-gate-the-project-lead-with-a-session-checked-hook.md#start-in-a-command-list)
in ADR 0007.) (Superseded by #612: `start` records only the owner thread,
and `init` and `takeover` also record; read
[Lead threads only](0007-gate-the-project-lead-with-a-session-checked-hook.md#lead-threads-only)
in ADR 0007.)

The lead state is independent of GTD: the script reads and writes no GTD
data. Some users of the skill use GTD and some do not, and the lead state
must not rely on, change, or conflict with their GTD inbox.

Rejected alternatives:

- **Text rules only.** The rule that `lead.md` holds current state was
  already text, and the lead broke it under load. Text also cannot give the
  lead the real time.
- **A `lead.md` view that the script writes.** A second copy of the state can
  differ from the state, and the lead can still edit it by hand. `start` and
  `show` print the view instead.
  (Superseded in part by [Lead dashboard](#lead-dashboard).)
- **The Git common folder**, as #511 proposed. Claude Code lets a sandboxed
  command write it, but it is read-only in a sandboxed Codex session.
- **A per-user state folder**, such as `~/.local/state`, where the hook keeps
  its session records. A hook runs outside the sandbox, but the script runs
  inside it, and no host's sandbox lets a shell command write there without
  a per-host allowlist.
- **GTD for the lead state.** The user wants the lead state independent of
  GTD, because not every user of the skill uses GTD.
- **A second script for the state.** It keeps the rule that the step script
  only prints, but the hook must then allow a second command form, and each
  turn needs one more call, because `start` cannot print the state.
- **A hook that reads worker reports to find what waits on the user.**
  Reports are free text, so a parser can miss a wait or find one that is not
  there. The lead reads each report anyway, and records a wait with one
  command.

Consequences:

- A working tree holds one lead state: `init` refuses a second. Two leads
  need two working trees.
- The lead state is lost when the lead's worktree is removed before `finish`.
  repo-cleanup keeps a worktree with a live session, and keeps a branch that
  no merged PR has as its head, so it keeps a lead worktree. This comes from
  the repo-cleanup text; it was not tested. (Superseded: repo-cleanup keeps
  each worktree that holds a lead state, in every mode; read
  [Cleanup of a lead worktree](#cleanup-of-a-lead-worktree). Superseded in
  part by #528: repo-cleanup removes a clean branch with no commit of its own
  after 60 minutes; read
  [Cleanup of a branch with no commit of its own](#cleanup-of-a-branch-with-no-commit-of-its-own).)
- The script cannot see T3 threads. The lead still records each wait itself
  with `wait`, and ends it with `done`.
- No command imports `lead.md`. A live lead enters its open state once, with
  the state commands, after the plugin update.
- The close-out brief names the history file, so the retrospective reads real
  times. `finish` deletes the history with the lead folder.
- GTD agent captures from a lead session wait for
  [#531](https://github.com/aeghnnsw/cc-toolkit/issues/531): the hook blocks
  the commands that a capture needs. (Superseded: the hook now passes the
  calls of a gtd-inbox capture, and the script still reads and writes no GTD
  data; read
  [GTD agent captures](0007-gate-the-project-lead-with-a-session-checked-hook.md#gtd-agent-captures)
  in ADR 0007.)

## Cleanup of a lead worktree

Added on 2026-11-23 for
[#543](https://github.com/aeghnnsw/cc-toolkit/issues/543).

`cleanup_plan.py`, the plan that repo-cleanup acts on, keeps each worktree
that holds `.scratch/<YYYYMMDD>-lead-<slug>/state.json` at its top, in every
mode, including `--main-only`. The reason is "holds a lead state". When the
plan cannot read that `.scratch` or a lead folder, it keeps the worktree,
because it cannot tell whether the worktree holds a lead state. (Since #575,
it also keeps every other worktree that it would remove; read
[The worktrees of lead tasks](#the-worktrees-of-lead-tasks).)
`dev-skills/tests/test_cleanup_plan.py` checks the rule.

A lead edits no tracked file, so Git reports its worktree as clean. Before,
two other rules kept a lead worktree that no session had used in the last 60
minutes: no merged PR had its branch tip as its head, and its date-named
folder had no issue key. #528 would mark such a branch as merged, and
`--main-only` does not read the planning folders of a worktree. Then cleanup
could remove the worktree and the lead state with it. (Superseded in part by
#528: `--main-only` now reads the planning folders of each worktree that the
plan would remove; read
[Cleanup of a branch with no commit of its own](#cleanup-of-a-branch-with-no-commit-of-its-own).)

### The worktrees of lead tasks

Added on 2026-11-24 for
[#575](https://github.com/aeghnnsw/cc-toolkit/issues/575).

The plan kept the worktree that holds a lead state, but not the worktrees of
the lead's workers. It counted a worker's worktree as live only for a Git
lock, a process, or a session log of the last 60 minutes. The plan for the
batch 13 close-out marked `REMOVE` 4 worktrees whose tasks were `verified`,
not `settled`, and a read-only check kept them by hand.

Now the plan reads each lead state, also the one in the main checkout, with
`load` of `t3_project_lead.py`. In every mode, it keeps each worktree whose
path a task records in `worktrees` while the task is not `settled`. The
reason names the task, the lead state, and the task's state. A task matches a
worktree by its recorded path only: T3 Code renames a branch after
`task start`, and 4 of 7 recorded branches no longer matched. A task without
a recorded path, such as a task from before #556, keeps no worktree by this
rule. The close-out runs repo-cleanup while the tasks of its batch are
`verified`, so it keeps their worktrees. A later repo-cleanup removes them
after the lead settles the workers. (Superseded by #639: the close-out
removes the worktrees of its verified tasks; read
[Decision numbers, close-out cleanup, and answers in worker threads](#decision-numbers-close-out-cleanup-and-answers-in-worker-threads).)
(The #639 rule is superseded in turn by
[ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md) on
2026-12-04, issue #819: the two sentences before it hold again.)

When a lead state exists but cannot be read, the plan keeps every worktree
that it would otherwise remove, and the reason gives the error: an `OSError`,
invalid JSON, a `schema` other than 1, or a task without the expected fields.
The plan cannot tell which worktrees such a lead state records. The same rule
applies when a `.scratch` or a lead folder cannot be listed, because a lead
state may be there. So the plan finds the lead folders itself: `lead_folders`
of `t3_project_lead.py` skips a folder that it cannot read. With no lead
state, this rule keeps nothing. This follows the rule of repo-cleanup: when a
check cannot run, the plan keeps the item and gives the error as the reason.

The plan does not read the T3 Code state database, `statev2.sqlite`. One
read-only query would map each worktree to the state of its thread, but the
schema is internal to T3 Code (Beta). The fields of that state moved between
releases, from columns to JSON, and the database also holds full transcripts.
Reading it would need a new ADR. Calls of T3 Code tools from the skill would
also cover the threads that no lead manages. But only an agent inside T3 Code
has the tools, and it needs one `t3_thread_read` call for each thread.
[#578](https://github.com/aeghnnsw/cc-toolkit/issues/578) tracks that option.
Until then, an unsettled T3 Code thread that no lead state records has only
the 60-minute live session check.
(Superseded in part by #578: the plan now reads the T3 Code threads with the
`t3` CLI; read [The worktrees of T3 Code threads](#the-worktrees-of-t3-code-threads).)

### The session logs of an accepted task

> **Superseded (2026-12-04, issue #819).** Session logs keep the worktree of
> an accepted task, as they keep any other worktree, and repo-cleanup does
> not wait for the window end. Read
> [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).

Added on 2026-11-24 for
[#610](https://github.com/aeghnnsw/cc-toolkit/issues/610).

The live session check keeps each worktree with a session log of the last 60
minutes. A repo-cleanup that runs right after the workers finish finds their
logs inside that window. In one close-out on 2026-11-24, with dev-skills
3.72.0, the plan kept 6 finished worktrees for this reason only. The
close-out asked the user, and its PR waited about 4.7 hours.

Now session logs and Antigravity conversations do not keep a worktree when
each task that records its path is in an accepted state: `verified`,
`closed-out`, or `settled`, and not cancelled (`accepted` of
`t3_project_lead.py`). The lead accepted the final report of the task's
worker, and `task worker` tells the lead to settle a replaced worker at once,
so the sessions of the task's workers have ended. (Superseded in part by
#1218: a worker replaced after a provider error is settled when its task ends;
its last run has failed by then.) A cancelled task does not
count: the lead accepted no final report. A Git lock or a running process
still keeps the worktree, which protects a session that runs (#419). The
#575 rule above, which keeps the worktree of a task that is not `settled`,
decides first. So the close-out still keeps the worktrees of its `verified`
tasks, and the repo-cleanup after the lead settles the workers removes them
without the 60-minute wait. (Superseded by #639: the close-out removes the
worktrees of its verified tasks; read
[Decision numbers, close-out cleanup, and answers in worker threads](#decision-numbers-close-out-cleanup-and-answers-in-worker-threads).)

When only session logs and Antigravity conversations keep a worktree,
`live_worktrees.py` prints the time when their 60-minute window ends, and the
plan reason gives it. repo-cleanup waits until the latest such time, runs the
plan once more, and does not ask the user. This wait covers the worktrees
that no lead state records, such as a thread outside a lead task (#578).

## The discover step

Added on 2026-11-23 for
[#545](https://github.com/aeghnnsw/cc-toolkit/issues/545).

A lead that read the open issues itself was flagged by the model provider's
safeguards, and a flag stops the whole lead thread. With no lead state and no
task named, `start` printed only the `init` line, so no step found open work.

So `start` tells a new lead to run `init` on its first `start`, and then the
tenth step, `discover`. Unless the user named the work, the lead adds the
discovery task and starts a read-only worker with the discovery brief that
`discover` prints. The worker collects the open issues with their labels, the
open PRs, the unsettled threads, and the worktrees or branches with
uncommitted or unpushed changes, and lists all of them in groups, with counts
and links only. (Superseded in part by #666: only the open work of the
lead's project; read
[A lead works only in its own project](#a-lead-works-only-in-its-own-project).) The lead copies the list into its report, asks the user no
question, and adds no waiting item for it; it runs `outcome` only after the
user names the work. While the lead state has no outcome, a due line names
`discover`, or, after the discovery task is verified, says to start no second
discovery; no due line names `finish`.

The lead reads the state, labels, titles, and check counts of issues and PRs,
never their text. In a recorded session, the hook of
[ADR 0007](0007-gate-the-project-lead-with-a-session-checked-hook.md) blocks
the T3 Code MCP tool `read_issue`, and `pull_request_read` with an `include`
other than `checks`, in Claude Code and Codex. (Superseded by #604: the tool
takes `sections`; read
[The sections of pull_request_read](#the-sections-of-pull_request_read).
Superseded in part by #638: another build takes `include`, and the hook
passes either name.)
Antigravity has no known hook payload for MCP calls, so there only the step
text holds the rule.

## Cleanup of a branch with no commit of its own

Added on 2026-11-23 for
[#528](https://github.com/aeghnnsw/cc-toolkit/issues/528).

T3 Code starts each new thread branch at the commit of the checkout that
starts it: the head of a merged PR, or a commit of the Default Branch. Such a
branch has no commit of its own. Before, the plan kept it: no merged PR of
that branch had its tip as its head commit, and for a tip in the Default
Branch, a session might have just started there. One close-out kept 20
worktrees and 21 branches for this reason, and the list grew with each batch.

Now a branch has no commit of its own when its tip is in the Default Branch
or is the head commit of any merged PR. The plan finds that PR with
`gh api repos/{owner}/{repo}/commits/<tip>/pulls`, filtered to merged PRs
whose head is the tip. (Superseded by #1007: the plan finds that PR in its
one read of the merged PRs; read
[One read of the merged PRs](#one-read-of-the-merged-prs).) It treats such a
branch as merged, but keeps it when its reflog shows that it was created
less than 60 minutes ago, or when the
reflog cannot be read. The live session check, and this 60-minute rule for
a session that has just started, replace the rule that kept such a branch
because a session may have just started there. The Default Branch case is
needed too: new threads start at Default Branch commits, so without it the
same `KEEP` lines would appear again.

More clean worktrees are now removal candidates, and a clean worktree can
still hold work that Git ignores. Two rules keep that work:

- The plan keeps a worktree whose folder contains another worktree that Git
  lists, and the reason names that worktree. `git worktree remove` of the
  outer worktree would delete the inner one.
- In every mode, including `--main-only`, the plan reads the planning
  folders of each worktree that it would remove, and keeps the worktree when
  one of its folders is kept. With `--main-only`, it removes no planning
  folder outside the main checkout. (Superseded by #577: it lists the
  folders that a worktree removal deletes; read
  [The planning folders of a removed worktree](#the-planning-folders-of-a-removed-worktree).)

A lead folder has a date key, not an issue key, so the planning folder rule
also keeps a worktree that holds one. The lead state rule above stays,
because it also applies when `--planning-location` names another folder.
`dev-skills/tests/test_cleanup_plan.py` checks each rule.

### The planning folders of a removed worktree

Added on 2026-11-24 for
[#577](https://github.com/aeghnnsw/cc-toolkit/issues/577).

With `--main-only`, the plan printed no line for a completed planning folder
in a worktree that it removed, but `git worktree remove` still deleted the
folder. In the batch 13 close-out, the plan without the flag listed 2 such
folders, and the `--main-only` plan listed neither. So the plan and the
cleanup report did not name everything that cleanup deletes.

Now, with `--main-only`, the plan prints a `REMOVE` line for each completed
folder in a worktree that it removes, and the reason adds that removing the
worktree deletes the folder. The plan decides these lines after it reads all
folders of the worktree: folder names sort as text (`12-done` before
`5-open`), and a kept folder later in the order keeps the worktree. A folder
in a kept worktree or in the current worktree gets no `REMOVE` line. The plan
without `--main-only` does not change.

## The compact start view

Added on 2026-11-23 for
[#555](https://github.com/aeghnnsw/cc-toolkit/issues/555),
[#556](https://github.com/aeghnnsw/cc-toolkit/issues/556), and
[#560](https://github.com/aeghnnsw/cc-toolkit/issues/560).

The lead runs `start` after each wake and each user message, and `start`
printed every task that was not closed out or settled and every decision. In
one lead session, its output grew from 1,319 to 10,894 characters over 68
calls, 67% of the characters of all tool results, and the context was
compacted twice.

So `start` prints a compact view: the lines before the tasks, the running and
pr-open tasks (superseded in part by #842: each is one compact line; read
[Compact task lines in start](#compact-task-lines-in-start)), one line that
counts the other tasks by state and the
decisions, the due lines, and the waiting list.
(Superseded in part by [Lead dashboard](#lead-dashboard) and, for a large
kind of due line, by [ADR 0026](0026-print-lead-guidance-before-its-action.md).)
All paused tasks share one
due line. `show` prints the full view. `done`, `task pause`, `task resume`,
`task verified`, and `task settled` take several arguments; the script makes
all their changes under one lock with one save, and appends one event for
each argument. (Superseded in part for a task with a grant by
[Routine grants](#routine-grants).) When it refuses one argument, it
saves nothing. (Superseded in
part by #567: with a count of decisions above 0, `task verified` takes one
task name; read [Decisions of a finished worker](#decisions-of-a-finished-worker).)

`task start` and `task worker` record a worker's worktree path
(`--worktree`), and `closeout` prints the paths of each worker of the batch,
also of a replaced worker, so that the close-out worker passes them to
`retro_sessions.py --worktree`. T3 Code can remove a worker's worktree
before the close-out, for example when its pull request merges, and without
the path the retrospective missed its sessions.

`task add` without `--batch` puts a work task in a new batch once a pull
request of the highest batch merged. So the close-out of a batch waits only
for the tasks that it had when its first pull request merged. Check and
close-out tasks still go to the highest batch.

## Decisions of a finished worker

Added on 2026-11-24 for
[#567](https://github.com/aeghnnsw/cc-toolkit/issues/567).

A lead ended a run with `Waiting on you: nothing.`, and the same report listed
three decisions for the user. The worker's ISSUES report had numbered two of
them. Only the `answer` step recorded a worker's decisions with `wait`, and it
applies to a worker that waits; `verify` and `task verified` did not ask for
them. A due line then sent the lead to `finish`, which deleted the lead state.
After that, the lead could not add the items.

The script cannot read a report, so `task verified` now needs
`--decisions N`: the number of decisions that the report numbers for the
user, or 0. With several task names, N must be 0. When N is above 0, the
script adds one worker item with the worker's link, as `wait --task` does.
(Superseded in part by #800: the item also carries the worker's
Recommended lines, copied word for word; read
[Recommended lines and new needs-triage issues](#recommended-lines-and-new-needs-triage-issues).)
An item for a task that is verified, closed out, cancelled, or settled holds
decisions of a finished report. No due line offers `done` for it, because
only the user decides it, and `finish` refuses while an item waits.
(Superseded in part by #633: an item of `wait --settles` is also for a
verified, closed-out, or cancelled task, and it gives a settle to the user;
no due line offers `done` for it either. Read
[A recorded PR, a taken thread, and a refused settle](#a-recorded-pr-a-taken-thread-and-a-refused-settle).)
`wait --task` now refuses only a task without a worker, so a lead can also
record a finished worker's decisions after the worker is settled.

The `report` step covers each decision that only the user can make.
(Superseded in part: the `ask` step covers them; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).) It keeps
the rule of [The discover step](#the-discover-step): the discovery list is not
a waiting item. It says to write no other list of decisions for the user. The
due line of `finish` names that rule first. (Superseded by #1183: there is no
due line of `finish`; read
[Only the user ends the lead state](#only-the-user-ends-the-lead-state).)
`finish` prints no waiting list, because it runs only when the list is empty.

## The worktrees of T3 Code threads

Added on 2026-11-24 for
[#578](https://github.com/aeghnnsw/cc-toolkit/issues/578).

A T3 Code thread that no lead state records had only the 60-minute live
session check. After that window, the plan removed its worktree when the
worktree was clean and its branch merged. On 2026-11-24, 1 such worktree,
`t3-6c6c2af8`, belonged to an unsettled top-level thread.

Now the plan reads the T3 Code threads with the `t3` CLI. T3 Code is not a
host; the CLI is an optional source of keep evidence. The CLI is
`T3CODE_CLI_PATH` when it is set, else `t3` on `PATH`. The plan runs
`t3 thread list --json --project <main checkout>` once. For each row with
`settled: false`, it runs `t3 thread show --json --messages 1 <threadId>`.
It keeps each worktree whose real path equals the real path of
`thread.worktreePath`, and the reason is `T3 thread <id> is not settled`. A
thread with no worktree path keeps nothing. The plan has no `--keep` flag,
because it reads the thread state itself.

When the plan finds no CLI, this rule keeps nothing, and the other rules
decide. When the list prints "No T3 Code project matches", the repository is
no T3 Code project, and this rule also keeps nothing. On any other failure,
the plan keeps every worktree that it would otherwise remove, and the reason
gives the error: a call that cannot run, a non-zero exit status (also the
launcher's 127, "T3 Code has moved or been removed"), a timeout of 10
seconds, output that is not JSON, or a missing `threadId`, `settled`, or
`thread.worktreePath`, or one of another type, such as a `settled` that is
not a boolean. When T3 Code changes the "No T3 Code project matches"
text, this rule applies too.

The CLI asks the running T3 Code server. On 2026-11-24, `t3` v0.1.11 with a
data directory that no running server used exited 1 with "No running T3 Code
server uses <dir>. Start T3 Code, then retry.", also with a stale
`server-runtime.json`. So while the T3 Code app is closed, the plan keeps
every worktree that it would otherwise remove. In the Claude Code sandbox,
`t3` also fails, but `ps` fails there too, so the plan already kept every
worktree.

The plan uses the CLI, not the MCP tools of T3 Code: the plan cannot tell a
skipped or partial agent step from "no unsettled threads", only an agent
inside T3 Code has the tools, and their prefix differs by host. It does not
read the T3 Code state database, for the reasons in
[The worktrees of lead tasks](#the-worktrees-of-lead-tasks). The CLI is a
command that T3 Code installs for users; a change to its output stops
removals and cannot make the plan remove more.

Known limit: `thread list` hides `delegate_task` workers. Only a lead state
keeps the worktree of such a worker.
`dev-skills/tests/test_cleanup_plan.py` checks each rule with a fake `t3`.

## The sections of pull_request_read

Added on 2026-11-24 for
[#604](https://github.com/aeghnnsw/cc-toolkit/issues/604).

The hook checked the `include` of `pull_request_read`, but the T3 Code tool
has no `include`. Its parameter is `sections`, a list of `summary`,
`checks`, `conversation`, and `diff`, with the default `summary` and
`checks`. So the hook blocked two lead calls that passed `include`, which
the tool does not read, and passed a call with `sections`
`["conversation", "diff"]`, which returns PR text.

Now, in a recorded session, the hook passes `pull_request_read` only when
`sections` is exactly `["checks"]`. A call without `sections` blocks,
because the default includes `summary`, which can hold the PR body. An
`include` must be absent or exactly `["checks"]` too. A call with `include`
and no `sections` blocks: the server can ignore `include` and return the
default sections, and the hook cannot tell which name a host uses. Any other
value, and a tool input that is not an object, also block. `start` tells
the lead to pass `sections` `["checks"]`.
(Superseded by #638: a T3 Code build can name the parameter `include`, and
the hook passes either name; read
[Both check parameters of pull_request_read, and the page size of t3_thread_read](#both-check-parameters-of-pull_request_read-and-the-page-size-of-t3_thread_read).)

The `start` step also said "Set triage labels and issue state". The hook
blocks `gh`, and the lead has no tool that sets labels, so a worker had to
set them. Now `start` says that the lead sets issue state and a worker sets
triage labels, and `plan` says that another worker sets the labels that a
read-only worker recommends.
`dev-skills/tests/test_lead_hook_gate.py` and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## The lead folder, failed starts, and the steps once

Added on 2026-11-25 for
[#599](https://github.com/aeghnnsw/cc-toolkit/issues/599),
[#602](https://github.com/aeghnnsw/cc-toolkit/issues/602), and
[#603](https://github.com/aeghnnsw/cc-toolkit/issues/603).

`init` makes the lead folder with `planning_folder.py`, which
grill-with-research and matt-automode also run, so that one script holds the
folder rules. The name stays `.scratch/<YYYYMMDD>-lead-<slug>/`, now with the
local date that the script uses. The script makes Git ignore `.scratch/` with
a line in Git's `info/exclude` file. The Codex `workspace-write` sandbox keeps
the Git common folder read-only: on 2026-11-24, `codex sandbox` of Codex
0.172.0 refused that write in a main checkout with "Operation not permitted".
So when the write fails, `init` writes the `.gitignore` of `*` in the lead
folder and prints the error. The lead script and the cleanup plan find the
lead folders and the planning folders with `planning_folder.py`. A `.scratch`
that cannot be read, or that is a file, is an error, not an empty folder, so
that no lead state is missed; the cleanup plan then keeps every worktree that
it would otherwise remove.

In one lead session, `start` ran 133 times, and its fixed lead steps were most
of the 574,000 characters that it printed. So the lead state records the
thread that saw the steps. `start` prints them without a lead state, on the
owner's first `start` after `init` or `takeover`, and with `start --steps`.
Other `start` calls print one line that names `start --steps`. A thread that
is not the owner cannot record, so it always gets the steps.
(Superseded in part: `start --steps` and the first `start` after a takeover
also print the steps in progress; read [ADR 0026](0026-print-lead-guidance-before-its-action.md).)

On 2026-11-24, eight new worker threads timed out while they started, and T3
showed each failure only after its start limit of 10 minutes. `task
start-failed` records such a start. While the record is open, `start` and
`dispatch` print one line: start no new thread, give each next task to an idle
worker, and ask one to find the cause. An idle worker is the worker of a
verified or closed-out task that no running, pr-open, or merged task uses.
(Superseded in part by #639: an idle worker is the worker of a verified task
whose batch's close-out has not started; read
[Decision numbers, close-out cleanup, and answers in worker threads](#decision-numbers-close-out-cleanup-and-answers-in-worker-threads).
Superseded in part by #679: an idle worker also waits on the user for no item;
read [Pins while an item waits, and usage limits](#pins-while-an-item-waits-and-usage-limits).
The #639 part is superseded in turn by #820: a started close-out does not end
an idle worker; read [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).) No
due line settles an idle worker while the record is open. A new thread closes
the record only after the start limit passes without a failure, because the
lead runs `task start` before T3 can show a failure. `task start` refuses a
worker that a running, pr-open, or merged task uses, and a settled worker.

## Both check parameters of pull_request_read, and the page size of t3_thread_read

Added on 2026-11-26 for
[#638](https://github.com/aeghnnsw/cc-toolkit/issues/638) and
[#632](https://github.com/aeghnnsw/cc-toolkit/issues/632).

T3 Code builds differ in the check parameter of `pull_request_read`. The
build that #604 measured has `sections`. The build of another lead session,
and of a worker session on 2026-11-26, has `include`, a list of `body`,
`checks`, `threads`, `comments`, and `diff`, and no `sections`. The hook
passed only `sections`, so it blocked every check read of a lead in an
`include` build.

Now, in a recorded session, the hook passes `pull_request_read` when
`sections` or `include` is present and each one that is present is exactly
`["checks"]`. A call with neither blocks, because a default can hold the PR
body. Any other value, the two set to different values, and a tool input
that is not an object also block. `start` tells the lead to call
`pull_request_read` only with `sections` or `include` `["checks"]`.

The worker session measured the `include` build: `include` `["checks"]`
returned the state, the check counts, and the check runs, without the body
or the comments. A call with `sections` failed with
`Unknown argument "sections"`. No session measured how a `sections` build
treats an `include`. If that build ignores `include`, a call with only
`include` `["checks"]` gets its default, `summary` and `checks`, and the
summary can hold the PR body. The hook cannot tell which build a host runs,
and it accepts this risk: the lead sends the parameter that its tool schema
names, the one build that was measured rejects an argument that it does not
have, and the old rule blocked every check read in an `include` build.

Without `maxCharsPerItem`, `t3_thread_read` gives each item in pages of 500
characters. After a context summary, a lead left the option out, read one
worker report in 8 calls, and stopped before its end. Now, in a recorded
session, the hook blocks `t3_thread_read` unless `maxCharsPerItem` is a
positive integer, and the block names 8000. The Claude Code and Codex hook
matchers select `t3_thread_read`, and `start` tells the lead to pass
`maxCharsPerItem` 8000. Antigravity has no known hook payload for MCP calls, so there only
the step text holds both rules.
`dev-skills/tests/test_lead_hook_gate.py`,
`dev-skills/tests/test_lead_hook_files.py`, and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## A recorded PR, a taken thread, and a refused settle

Added on 2026-11-26 for
[#631](https://github.com/aeghnnsw/cc-toolkit/issues/631) and
[#633](https://github.com/aeghnnsw/cc-toolkit/issues/633).

On 2026-11-26, a lead verified four running tasks whose workers had merged
PRs. Only the `verify` step named `task pr` and `task merged`, and the lead
had read it once, before a context summary. So the lead state recorded none
of the four PRs, and the close-out brief listed them by hand. Now
`task verified` refuses a running task with no recorded PR, and the refusal
names `task pr <name> <n>` and `task merged <name> <n> <commit>`. The lead
gives `--no-pr` for a task that makes no PR, such as a read-only check, and
the event records it. `--no-pr` for a task with a recorded PR is refused,
because it contradicts the record.

In an earlier session of that lead, `task worker` gave the thread of a
verified task to a running one, and `start` still said "Settle the worker of"
the verified task. Now `task worker` takes a thread with the rules of
`task start`: it refuses a thread that a running, pr-open, or merged task
uses, and a settled one. Each verified, closed-out, or cancelled task that
records the thread is settled in the same command, because the thread is no
longer its own. This happens also before the close-out of that task's batch:
the close-out still names the task's worker, worktrees, and PRs, because it
reads every task of the batch. Without `--worktree`, the new task records the
thread's worktree, as a reused worker of `task start` does, so the cleanup
plan keeps that worktree while the new task is not `settled`. A reused worker
of `task start` keeps its due line from #602, which tells the lead to keep
the thread.

In the same session, T3 refused two settles with
`runtime_mode_escalation_denied`, and the lead gave them to the user. Their
due lines stayed in each `start`. Now `wait --settles <task>` adds an item
with the worker's link for a task whose settle is due. While the item waits,
no due line names that settle, no due line offers `done` for the item, and
no task reuses the worker, also as an idle worker after a failed start.
The task keeps its state, so the cleanup plan keeps its worktree while the
thread is open. `done` for the item records the task as `settled`.

## Only the user settles the lead thread

Added on 2026-11-26 for
[#645](https://github.com/aeghnnsw/cc-toolkit/issues/645).

A lead ran `finish`, which printed "Settle this thread." The lead then
called `t3_thread_organize` with `action` `settle` and no `threadId`. So it
settled its own thread at the end of its turn. The `report` step also said
"then settle this thread". The user did not ask for this. Only the user
settles a lead thread, and the lead thread stays active until then.

Now `finish` prints "Leave this thread open: only the user settles the lead
thread." The `report` step says the same. Lead action 3 of `start` says
"Never settle the lead thread: only the user settles it." The skill copies
and the "Settle" entry of the glossary state the rule. The settle of worker
threads does not change. (Superseded in part by #659 and #668: lead action 3,
`finish`, and the skill copies also name an archive of the lead thread, and
the lead unpins a worker before it settles it. Read
[Pinned workers, thread links, and the merge order](#pinned-workers-thread-links-and-the-merge-order).)

In a recorded session, the hook blocks `t3_thread_organize` with `action`
`settle` in three cases:

- The call names no `threadId`. Such a call settles the calling thread.
- The call names the calling thread, from `T3CODE_THREAD_ID` in the hook's
  environment.
- The call names the owner of the lead state in the Git working tree of the
  call's `cwd`. This case covers a session of another thread, such as the
  old lead after a `takeover`.

(Superseded in part by [Decision evidence](#decision-evidence) for worker
release and the refusal message.) A settle that names another thread, such
as a worker's, passes. The check
fails closed. It blocks a settle that names a thread when the hook knows no
lead thread, when the call has no absolute `cwd`, or when the lead state
cannot be read. The lead then gives that settle to the user with
`wait --settles`. The first line of the hook's message says that only the
user settles a lead thread. It replaces the line that gives a blocked call
to a worker. The Claude Code and Codex hook matchers select
`t3_thread_organize`. In Antigravity, only the step text holds the rule.

(Superseded by [Decision evidence](#decision-evidence).)
The hook compares thread IDs as exact strings, after it removes white space
at the ends. Another text form of the lead thread's ID would pass. No
session measured whether T3 Code accepts such a form. The lead takes thread
IDs from T3 tools and from the environment, which give one form.
`dev-skills/tests/test_lead_hook_settle.py`,
`dev-skills/tests/test_lead_hook_files.py`,
`dev-skills/tests/test_t3_project_lead.py`,
`dev-skills/tests/test_lead_state.py`, and
`dev-skills/tests/test_lead_workers.py` check these rules.

## Decision numbers, close-out cleanup, and answers in worker threads

Added on 2026-11-26 for [#611](https://github.com/aeghnnsw/cc-toolkit/issues/611), [#613](https://github.com/aeghnnsw/cc-toolkit/issues/613), [#614](https://github.com/aeghnnsw/cc-toolkit/issues/614),
[#639](https://github.com/aeghnnsw/cc-toolkit/issues/639), [#642](https://github.com/aeghnnsw/cc-toolkit/issues/642), and
[#644](https://github.com/aeghnnsw/cc-toolkit/issues/644).

### Decision numbers

A user named the first decision number of a new lead, D76, because earlier
leads had the lower numbers. The lead state numbered from D1, so the lead
added 14 to each ID that the script printed. It also put its own label, such
as `D189`, at the start of each text, and the script stored that text as
`D175`. Now `decision start <N>` sets the next ID to `D<N>`. It refuses a
number below the next ID, so the number only moves forward, and no two
decisions, also a dropped one, have the same ID. It also works on a lead state
that already
has decisions, so `init` gets no such option. `decision add` removes a label
at the start of the text when the label is the next ID, and refuses another
label. Its output starts with the stored ID. `task -h` and `decision -h` list
each action with its help (#613).

### The close-out cleanup

> **Superseded (2026-12-04, issue #819).** The cleanup plan keeps the
> worktree of each task that is not `settled`, also of a `verified` task after
> the close-out of its batch starts. The close-out rule says: act on the
> plan's REMOVE lines without asking, remove nothing that the plan keeps, and
> report each KEEP line. Read
> [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).
>
> **Superseded in part (2026-12-04, issue #820).** A started close-out does
> not end an idle worker, and `task start` and `task worker` reuse its
> worker: the close-out removes only the worktrees of `settled` tasks. The
> close-out rule acts on the plan's REMOVE lines other than those that the
> cleanup line keeps for an unsettled T3 thread. Read
> [ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).

The `closeout` step told the lead to copy the brief line "Ask also before you
delete outside your worktree". Each item that repo-cleanup removes is outside
the close-out worktree, so one close-out asked the user about 34 merged items
and waited about 7 hours. The user decided that a batch close-out removes the
worktrees of its verified tasks. Now the `closeout` step prints a close-out
rule after its text, and the lead copies it into the close-out brief: delete
without asking each merged worktree and branch of a finished task, also of
the batch's verified tasks; ask first only for an item with work that the
default branch lacks, or that a running task or an unsettled T3 thread
outside the batch uses. The rule keeps the brief's lines on questions and
approvals (#607, #635). It names a comment with evidence on an existing issue
next to the proposal issues, and asks for the yes to both in one message: the
auto-mode classifier refuses an action that the rule does not name.

This changes the #575 rule of
[The worktrees of lead tasks](#the-worktrees-of-lead-tasks). The cleanup plan
keeps no worktree for a task that is `verified` or `closed-out` once the
close-out task of its batch has started (`worktree_released` of
`t3_project_lead.py`; superseded by #819, and the function is removed by
#820). Each other task that is not `settled` still keeps its
worktrees, also a verified task of a batch whose close-out has not started.
The other keep rules do not change: a Git lock, a running process,
uncommitted changes, an unsettled T3 thread, a branch that is not merged, and
a lead state that cannot be read. The worker of a task whose worktree the
close-out removes takes no new task: it is no idle worker after a failed
thread start, and `task start` and `task worker` refuse it. (Superseded by
#820: a started close-out does not end an idle worker, and only a settled
worker is never reused; read
[ADR 0018](0018-let-the-project-lead-own-the-batch-cleanup.md).)

`task add --kind closeout` refuses a batch with a task that is not verified
or cancelled, with the message of `task start` (#644). A lead started the
close-out worker with `delegate_task` before `task start` refused the task.
`task start` keeps the check for a task that a later `task add` opens.

### Answers in worker threads

A worker's auto-mode classifier accepts a yes for a protected step, such as a
live write, a deletion outside its worktree, or a change of user or host
settings, only from the user in the worker's thread. Leads passed on the
user's yes with `t3_thread_send` and in briefs, and the classifiers refused
each one. A list that numbered such an item made the user answer "1, yes" in
the lead thread. Now the `answer` step tells the lead never to pass on such a
yes. `wait <text> --answer-in <worker link>` adds an item whose text names the
step and its exact commands. For each such yes that a worker asks for, the
lead adds this item in place of a numbered worker item. The waiting list prints such items after the
numbered items, without numbers, in the section "Type in that thread", with
the link. (Superseded by #783: the section prints each item with its number;
read [Numbers in the typed section](#numbers-in-the-typed-section).) A due
line gives the lead the item number for `done`.
(Superseded in part by [#1013](#short-waiting-list).) The worker
brief says that a yes that another session passes on does not count, and
that the worker names the exact commands when it asks. (Superseded in part
by #693: for one issue or PR action, such a yes counts as an approval relay
that `approval_relay.py` accepts; read
[ADR 0013](0013-accept-a-relayed-yes-only-from-a-checked-user-message.md).
Superseded by #727: the answer to any decision, also for a protected step,
counts as an approval relay; read
[ADR 0014](0014-relay-the-users-answer-to-any-decision.md).)

`dev-skills/tests/test_t3_project_lead.py`,
`dev-skills/tests/test_lead_commands.py`,
`dev-skills/tests/test_lead_items.py`,
`dev-skills/tests/test_lead_tasks.py`,
`dev-skills/tests/test_lead_closeout.py`, and
`dev-skills/tests/test_cleanup_plan.py` check these rules.

## A lead works only in its own project

Added on 2026-11-26 for
[#666](https://github.com/aeghnnsw/cc-toolkit/issues/666).

A lead of another project ran a close-out retrospective, which filed issues
in this repository's tracker. The lead then listed their triage as options
and waiting items, and started a worker that labeled one of them. Another
session offered to start a worker for a cause in another project's
repository. No lead text defined the project, and several steps collected
open work and decisions with no project limit.

Now a lead works only in its project: the T3 Code project of the lead thread
and its repository, with its issues, PRs, worktrees, and threads. For work of
another project, the lead only reports it to that project's lead with
`t3_thread_send`, or has a worker file an issue in that project's tracker.
It names the link in one line of its report. It adds no option, no waiting
item, no triage, and no follow-up worker for that work. The skill copies,
the "Project lead" entry of the glossary, lead action 9 of `start`, and the
`discover`, `brief`, `verify`, `closeout`, and `report` steps state the rule.
(Superseded in part: `ask` states it in place of `report`; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).)
Each brief has a project line, and the discovery brief puts the project limit
first. The `report` step no longer makes a step that leaves the project a
decision for the user.

In a recorded session, the hook blocks the T3 Code MCP calls that aim at
another project: `delegate_task` and `create_threads` with `projectId` in a
`target`, `t3_thread_launch` with `projectId` or `scratch`, `t3_thread_list`
with `projectId` or `allProjects`, and `list_issues` with `projectId`. A call
without these keys uses the project of the calling thread. The hook looks
for these keys in the input, in each thread, and in each `target` of the five
tools. The hook cannot
learn the project ID of the lead: no environment variable names it, and the
lead state records none. So the check fails closed, and blocks a call that
names any project, also the lead's own. The check reads no
`T3CODE_THREAD_ID`, so a Codex hook without it acts the same. The hook does
not check `t3_thread_send`, `t3_thread_search`, or `create_issue`, because a
report and an issue are the allowed actions, and the lead finds the thread
of another project's lead with `t3_thread_search`. (Superseded in part by
#732: the hook checks the body of `create_issue`, not its project; read
[A lead's issue names its source thread](#a-leads-issue-names-its-source-thread).
Superseded in part by #756: the hook checks the thread of `t3_thread_send`,
not its project; read [The flag route](#the-flag-route).)
The Claude Code and Codex hook
matchers select the five checked tools. The check is only a backstop: the
hook gates the lead, not its workers. In Antigravity, only the step text
holds the rule.

`dev-skills/tests/test_lead_hook_project_calls.py`,
`dev-skills/tests/test_lead_hook_files.py`, and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## Pinned workers, thread links, and the merge order

Added on 2026-11-27 for [#659](https://github.com/aeghnnsw/cc-toolkit/issues/659),
[#660](https://github.com/aeghnnsw/cc-toolkit/issues/660),
[#668](https://github.com/aeghnnsw/cc-toolkit/issues/668), and
[#669](https://github.com/aeghnnsw/cc-toolkit/issues/669).

T3 Code 0.1.13 settles a delegated worker by itself when its turn ends and
its result reaches the lead. It does so also when the worker waits on the
user, and the user's auto-settle settings do not apply. On 2026-11-27, T3
made 191 of 193 worker settles (`thread.auto-settle`), and workers that asked
the user questions left the active list within about a minute. T3 does not
settle a pinned thread. So the `dispatch` step and `task start` tell the lead
to pin each worker with `t3_thread_organize`. `task verified`, `task cancel`,
the settle due lines, and the `verify`, `closeout`, and `flag` steps tell it
to unpin a worker. (Superseded in part by #679: `task verified` tells it to
unpin a worker only when no waiting item of its thread is open; read
[Pins while an item waits, and usage limits](#pins-while-an-item-waits-and-usage-limits).)
The `answer` step tells it to unsettle and pin a waiting
worker that T3 settled.

The lists printed bare thread IDs, which T3 does not open. T3 opens a
Markdown link to `t3-thread://v2/<environmentId>/<threadId>`, the `link` that
`delegate_task` and `t3_thread_read` return. No environment variable names
the environment ID, so the script cannot build the link. `task start`,
`task worker`, `task start-failed`, and `wait --answer-in` now take that
link, or the Markdown link around it, and refuse another form. The task
lines, the due lines, and the waiting list print it as a Markdown link
(superseded in part by #842: the task lines of `start` print no worker link;
read [Compact task lines in start](#compact-task-lines-in-start)).
(Superseded in part by [#1013](#short-waiting-list).) The
threadId is the end of the link. A state from before this change prints its
links as they are.

An archive takes a thread off the user's active list, as a settle does. So
in a recorded session, the hook blocks `t3_thread_organize` with `action`
`archive` in the cases of
[Only the user settles the lead thread](#only-the-user-settles-the-lead-thread),
and fails closed in the same cases. (Superseded in part for the archive
refusal message and unpin by [Decision evidence](#decision-evidence).)
Its first line says that only the user archives a lead thread.
`pin`, `unpin`, `unsettle`, and the other actions
pass. Lead action 3 of `start`, `finish`, the `report` step, and the skill
copies say that only the user settles or archives the lead thread.

Parallel PRs of one plugin raise the same versions, so each merge made the
other PRs conflict. The lead had each open PR rebase at once, and each rebase
started CI again. Now `task pr --package <name>` puts the open PRs of one
package in a merge order, in the order recorded. A due line names the order
while more than one PR of the package is open. Only the worker of the first
PR rebases and merges; the others do not rebase until their turn. The due
line and `task merged` name the next PR with its link, and say that after a
rebase that changes only versions and changelog entries, the worker runs only
the version script and the package validator, not the test suites. `task
later` moves a PR that cannot merge now to the end of the order, and `task pr
--package` adds a recorded PR to it.

A PR whose task waited on the user stayed first in the order, and the green
PRs behind it waited for days
([#1145](https://github.com/aeghnnsw/cc-toolkit/issues/1145)). Now the due
line names the first PR whose task has no waiting item, and says that each
PR before it waits on the user. The recorded order does not
change. When every PR waits on the user, the line names the first PR.

`dev-skills/tests/test_lead_hook_settle.py`,
`dev-skills/tests/test_t3_project_lead.py`,
`dev-skills/tests/test_lead_state.py`,
`dev-skills/tests/test_lead_workers.py`, and
`dev-skills/tests/test_lead_merge_order.py` check these rules.

## Pins while an item waits, and usage limits

Added on 2026-11-28 for [#679](https://github.com/aeghnnsw/cc-toolkit/issues/679)
and [#680](https://github.com/aeghnnsw/cc-toolkit/issues/680).

`task verified --decisions N` with N above 0 told the lead to unpin the
worker, and then added the N decisions as a waiting item. T3 then settled two
worker threads whose decisions waited on the user. A pin belongs to a thread,
and a later task can reuse the thread. Now the waiting items of a thread are
its open items other than a settle item: the items of each task that records
it and is not cancelled, and each `--answer-in` item in it. While one is open,
the thread keeps its pin: `task verified` tells the lead to keep the pin,
`settle_refusal` refuses the settle of a verified or closed-out task, no
settle due line names it, and it is no idle worker. (Superseded in part
for release after a wait by [Decision evidence](#decision-evidence).)
`done` of the last
waiting item of a verified, closed-out, or settled task tells the lead to
unpin the worker, or to unpin and settle it again, unless a running, pr-open,
or merged task uses it. `wait --task` on such a task tells the lead to pin the
worker again, and to unsettle it first when it is settled. A cancel ends the
wait: a cancelled task gets neither line. A worker that the user still talks
with after its report, such as an explainer, is not finished either: after
the unpin, T3 settles its thread at each turn end while the user still asks
questions in it ([#854](https://github.com/aeghnnsw/cc-toolkit/issues/854)). `task add
--talk` marks such a task, and `task verified` adds an item for it that only
the user ends, so its worker keeps its pin until `done` of that item.

A worker and its lead ran on one provider instance. At its 5-hour usage limit,
both failed, and the work stopped for 2 h 46 min. A usage limit is no flag:
no safeguard acted. The `flag` step moves a worker that failed with "You've
hit your ... limit" to another provider instance of the same driverKind with
`t3_thread_configure`, and resumes it with `t3_thread_send`. (Superseded in
part by #682: the move goes to the first instance in tier order, and a move
to another driverKind starts a new worker; read
[Provider tiers](#provider-tiers).) When no other
instance is free, the lead waits for the reset that the message names, then
resumes the worker. A lead at its own limit waits for the reset: nothing can
move it. `dispatch` keeps the lead's own provider instance and model; issue
[#682](https://github.com/aeghnnsw/cc-toolkit/issues/682) proposes provider
tiers. (Superseded in part by #682: `dispatch` keeps them only without a
tiers file; read [Provider tiers](#provider-tiers).)
`dev-skills/tests/test_t3_project_lead.py`,
`dev-skills/tests/test_lead_workers.py`,
`dev-skills/tests/test_lead_task_verified.py`, and
`dev-skills/tests/test_lead_flag.py` check these rules.

## Provider tiers

Added on 2026-11-30 for [#682](https://github.com/aeghnnsw/cc-toolkit/issues/682).

The user keeps one tiers file, `~/.config/cc-toolkit/t3-project-lead/tiers.json`,
which every lead reads. (Superseded by #850: each project has its own tiers
file, and this file is the default; read
[Tiers for each project](#tiers-for-each-project).) `finish` deletes the lead state, and the plugin data
folder differs for each config folder, so neither holds one rule for every
run. A tier is an ordered list of `delegate_task` targets: a provider
instance ID, a model, and options. `tiers` prints the tiers, and `tiers set`
checks a list and replaces the file; an instance is in one target only,
because it has one usage limit. (Superseded by #942: an instance with one
model is in one target only; read
[Two models on one instance](#two-models-on-one-instance).) `dispatch` and
`flag` print the tiers after their text. The worker of each new task, and a worker at a usage limit, get
the first instance in tier order that has not hit its limit. (Superseded by
#942: a worker at a usage limit takes another target of its tier first; read
[Two models on one instance](#two-models-on-one-instance).)
(For both choices, #1011 supersedes the order within a tier. Read
[Target selection within a tier](#target-selection-within-a-tier).) A move in the
same driverKind still uses `t3_thread_configure`. A move to another
driverKind starts a new worker, as after a flag, because no one tested
whether T3 moves a thread to another driverKind. A flagged worker still
restarts on the Claude fallback model. (Superseded by #756: a flagged worker
restarts on the flag route; read [The flag route](#the-flag-route).) Without
a tiers file, `dispatch` keeps
the lead's own provider instance and model. A tiers file that cannot be read
does not stop a step: one line names the error.

The lead must run on an instance outside tier 1, so that one usage limit
cannot stop the lead and its workers together. The script cannot read the
lead's instance: the tiers lines tell the lead to read it with
`t3_thread_configure`, and to warn the user when tier 1 lists it. The order in a tier is fixed,
because no supported source gives the weekly usage of each instance; issue
[#694](https://github.com/aeghnnsw/cc-toolkit/issues/694) tracks a usage
check. (Superseded by #694: the Codex targets of a tier come in order of
weekly headroom; read [Codex usage in a tier](#codex-usage-in-a-tier).)
`dev-skills/tests/test_t3_project_lead.py` checks these rules with a
temporary home folder.

Added on 2026-12-03 for [#714](https://github.com/aeghnnsw/cc-toolkit/issues/714):
when the user names a provider instance for a task, such as `codex-1`, the
lead starts the worker of that task on that instance, by its
`providerInstanceId` in `orchestrator_capabilities`. (For Codex with tiers,
[Shared Git write access](#shared-git-write-access) supersedes this rule
when the task writes Git state.) The lead reads the name
as a login inside the task only when the user says so. A lead had read such a
name as a login, and started the worker on another provider.

## A lead's issue names its source thread

Added on 2026-12-03 for
[#732](https://github.com/aeghnnsw/cc-toolkit/issues/732).

A lead of another project filed an issue in this repository's tracker with
`create_issue`. The issue named no source thread, and it added rules that
the user had not asked for. Its worker took about 4 minutes and 49 tool calls
to find the user's request, and its first grilling round followed the added
rules, which the user then rejected.

Now lead action 9 of `start` says that an issue in another project gives the
T3 thread link of its source thread: the thread where the user asked for it.
The issue quotes the user's request, and marks each rule that the user did
not ask for as a proposal. In a recorded session, the hook blocks
`create_issue` unless its `body` holds a T3 thread link,
`t3-thread://v2/<environmentId>/<threadId>`, whose two IDs each hold a UUID.
On 2026-12-03, T3 Code gave a UUID as the environment ID, and a UUID or a
`thread:delegated-task:command%3Amcp%3A<UUID>%3Adelegate-task%3A<UUID>` ID as
the thread ID. So a placeholder or a made-up ID does not pass. A link in code
or with punctuation around it passes: the body still names the thread. The
hook cannot tell which thread the link names, because a Codex hook may lack
`T3CODE_THREAD_ID` ([#672](https://github.com/aeghnnsw/cc-toolkit/issues/672)).
It cannot learn the project of the issue either, so the check applies in
every project. It fails closed: an input that is not an object, a missing
body, and a body that is not a string block. A link only in the title does
not count. No check can tell a quote of the user's request from the lead's
own words, so only the step text asks for the quote and the proposal marks.
The Claude Code and Codex hook matchers select `create_issue`. The check is
only a backstop: the hook gates the lead, not a worker that files the issue.
In Antigravity, only the step text holds the rule.

`dev-skills/tests/test_lead_hook_project_calls.py`,
`dev-skills/tests/test_lead_hook_files.py`, and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## The flag route

A Claude Code worker on claude-opus-5-5 was flagged. T3 Code showed the
refusal as a pending question of the running worker, with the source
`refusal_fallback_preference`: "keep Opus 5.5 or switch to Opus 5". The
`flag` step covered only a failed worker, so the lead gave the question to
the user as a worker question. The lead then sent a rephrased request to the
flagged thread, which is the same flagged session, and counted the next
refusal as a second flag. No script or hook stopped the send.

The user chose the flag route: the Codex targets of the tiers first, then
claude-sonnet-5-5 on the Claude Code targets, then the user. The `flag` step
now says that the model-switch question is a flag, and the lead stops that
worker with `task_cancel`. `task flag <name> <providerInstanceId> <model>`
records the flag on the task and in the events, and prints the rest of the
route. A step is used when a flag of the task ran on it: a Codex instance,
by the instance ID that starts with "codex", or claude-sonnet-5-5. So a
worker that started on Codex or Sonnet skips that step. (Superseded by #942:
with a tiers file, the route has no steps, and a target drops out when a flag
of the task ran on its model.) Without a tiers file,
or without a target of a kind, the step names the driverKind to find in
`orchestrator_capabilities`. (Superseded by #942: with a tiers file, the
route lists only the targets of the tiers.) A Sonnet target keeps only the
`effort` option of its tier target. (Superseded by #942: no route makes a
Sonnet target from a tier target.) When no step is left, `task flag` adds a
waiting item for the user. A worker is flagged once, and a flagged thread is never a worker
again: the script compares two links by their thread key, the thread ID
percent-decoded and in lower case, or by their text when a link has no key.
(Superseded in part by #828: the kind of an instance comes from its driver in
the T3 settings file; read
[The driver of a route target](#the-driver-of-a-route-target).) (Superseded
in part by #942: with a tiers file, the route takes the tier of the flagged
worker first, then the other tiers; read
[Two models on one instance](#two-models-on-one-instance).)

In a recorded session, the hook checks `t3_thread_send` and
`t3_thread_send_attachments`. It accepts only one form of `threadId`: a bare
thread ID of letters, digits, ":", "-", and percent-encodings, as T3 Code gave
on 2026-12-03. A call blocks when its thread key is the key of a flagged
worker in a lead state of the Git working tree of its `cwd`. The hook reads
each lead state there, also when there is more than one. A working tree
without a lead state, as after `finish`, records no flag, so its sends pass.
The check fails closed: any other `threadId` form, a call without an absolute
`cwd`, and a working tree, a lead state, or a flag that it cannot read block.
The Claude Code and Codex hook matchers select both tools. In
Antigravity, only the step text holds the rule. A worker on a linked machine
still restarts as the route says, on this machine.

`dev-skills/tests/test_lead_flag.py`,
`dev-skills/tests/test_lead_hook_flagged_send.py`,
`dev-skills/tests/test_lead_hook_files.py`, and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## Codex usage in a tier

A tier lists its targets in the user's order, so when a tier lists two Codex
instances, the lead keeps starting workers on the first one while the weekly
usage of the second one expires unused at its reset. The lead also learned
that a Codex instance was at its usage limit only when a worker on it failed.

Codex gives a source: `account/rateLimits/read` of `codex app-server` reads
the rate limits of the login of one Codex home. The user chose to read Codex
usage only. Claude Code has no supported source of the weekly usage of each
instance, and its undocumented usage endpoint can change without notice, so
the script never calls it. (The Codex restriction and the claim about
Claude usage sources are superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)

`dispatch` and `flag` read the usage of each tier target whose instance has
the Codex driver in the T3 settings file, `userdata/settings.json` in the
folder that `T3CODE_HOME` names, else `~/.t3`. The instance record gives the
Codex home as `config.homePath`. (Superseded in part by #1048: T3 leaves out
a setting at its default value. Read
[Provider homes with T3 defaults](#provider-homes-with-t3-defaults).) T3 Code
does not document this file; the
user preferred it to a home path in the tiers file, because a changed format
makes the read fail and print the missing key, while a home path in the tiers
file that no longer matches T3 would read the wrong login without a sign.
A tier target without a record there counts as a Codex instance when its ID
starts with "codex", as T3 Code names an instance after its driver, and its
line names the missing record. The reads run in parallel and end within 20
seconds. (Superseded in part by #1141: the Codex reads run one after the
other; read
[Codex reads one after the other](#codex-reads-one-after-the-other).)
Only these two steps read usage: `tiers` prints the file as it is.
(Superseded in part by #784: the Codex step of the `task flag` route reads
it too; read
[The Codex step of the flag route](#the-codex-step-of-the-flag-route).)
(The restriction on which commands read usage is also superseded by #1011.
Read [Target selection within a tier](#target-selection-within-a-tier).)
(Superseded in part by #828: the step waits up to about 25 seconds for the
reads; read
[The driver of a route target](#the-driver-of-a-route-target).)

Inside each tier, the Codex targets with a weekly window take the places that
they hold, in order of weekly headroom, highest first; a tie in whole percent
keeps the tier order. Weekly headroom is the elapsed part of the weekly window
minus the used part of its usage limit, so the instance whose unused usage
is lost soonest goes first. The weekly window is the window whose length is
within 5% of 10080 minutes; on the user's plans on 2026-12-03 it was the
primary window, and no 5-hour window existed. A Codex target with a window at
100% is marked as at its usage limit until the latest reset of such windows,
and the tiers rule tells the lead to skip it. A Claude target, and a Codex
target that the script cannot read, keep their places, and one line before
the tiers names each failed read and its reason. So a step whose reads all
fail prints the tiers as `tiers` does.
(The rules in this paragraph on weekly ranking and fixed target positions
are superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)

The script never refreshes, prints, or stores a login. Codex refreshes an
access token that expires within 5 minutes, and a refresh in a sandbox that
cannot write the Codex home would lose the new token: T3 Code's next refresh
of the spent token would then fail, and that instance would need a new
login. So the script reads only the `exp` claim of the stored access token,
and skips the read when the token expires within 1 hour or the claim cannot
be read. The app server runs with `CODEX_SQLITE_HOME` in a temporary folder
that the read removes.

In the default Claude Code sandbox of a lead, `codex app-server` does not
start, because the sandbox denies writes to the Codex home. The read then
fails, the tier order stays, and the line says that the lead's commands need
write access to the Codex home and the host chatgpt.com. The user chose this
over two other options: a temporary Codex home with links to the login, which
can lose a token that Codex refreshes after a 401 response, and wider sandbox
settings, which let every sandboxed command change the Codex logins. This
rule covers only the `dispatch` and `flag` steps, so the `task flag` route
still lists the Codex targets in tier order. (Superseded by #784; read
[The Codex step of the flag route](#the-codex-step-of-the-flag-route).)

`dev-skills/tests/test_codex_usage.py` checks these rules with a fake
`codex` app server and a fake T3 settings file in a temporary home folder.
Each test that runs `dispatch`, `flag`, or `task flag` gives the script a T3
folder of its own: with the user's T3 folder, a test would start a real app
server with the user's login.

## The Codex step of the flag route

The flag route listed the Codex targets in tier order, while `dispatch` and
`flag` put them in order of weekly headroom and marked an instance at its
usage limit. So after a flag, the lead could start the next worker on a
Codex instance with less weekly headroom, or on one at its usage limit, and
learn of the limit only when that worker failed
([#784](https://github.com/aeghnnsw/cc-toolkit/issues/784)).

Now the Codex step of the `task flag` route lists the Codex targets of each
tier by the rules of [Codex usage in a tier](#codex-usage-in-a-tier), with
the same note on each target. The lines on failed reads follow the route.
The Sonnet step, and the route without a tiers file, do not change.
(Superseded in part by #942: with a tiers file, the route has no Codex step,
and the Codex targets of each tier come in order of weekly headroom; read
[Two models on one instance](#two-models-on-one-instance).)

A read can take 20 seconds, and the hook waits on the state lock, so the
script reads the usage before it takes that lock. The state file is
replaced in one step, so a read of it without the lock sees a whole file.
The script reads usage only when it would record the flag and the route
keeps its Codex step: a refused flag, also from a thread that does not own
the lead state, or a flag of a Codex worker, starts no app server.
(Superseded by #942: with a tiers file, the script reads usage when a Codex
target is left in the route, also after a flag of a Codex worker.)
(Superseded in part by #1011. The route also checks Claude Code usage.
Read [Target selection within a tier](#target-selection-within-a-tier).) The
locked change checks the flag again, and its route uses the tiers that the
script read, so a tiers file that changes during the read cannot mix two
files in one route. The instance and model of a flag name the worker that
the read saw, so when the lead replaced that worker during the read, the
change refuses the flag; it never flags the new worker. (Superseded in part
by #828: the read can take about 25 seconds; read
[The driver of a route target](#the-driver-of-a-route-target).
Superseded in part by #1141: about 25 seconds for each Codex read; read
[Codex reads one after the other](#codex-reads-one-after-the-other).)

`dev-skills/tests/test_codex_usage.py` checks these rules.

## The driver of a route target

The flag route took the kind of a tier target from the start of its
instance ID. T3 Code names a new instance after its driver, but the user can
give it another ID. So a Codex instance with the ID `night-shift` was missing
from the Codex step, and a flag on it did not use up the Codex step
([#828](https://github.com/aeghnnsw/cc-toolkit/issues/828)). The usage read
of `dispatch` already took the driver from the T3 settings file.

Now the kind of an instance is its driver in the T3 settings file, for the
targets of both steps and for the instance of each flag. The script reads
the file each time it prints a route, before and under the state lock, and a
flag stores no driver: a worker on a linked machine
([#763](https://github.com/aeghnnsw/cc-toolkit/issues/763)) can later take
its kind from another source. Without the file, without a record of the
instance, or with a driver that is not text, the kind comes from the start
of the ID, as before; for both steps, the start of the ID now matches without
regard to case. The Sonnet step stays used by a flag on claude-sonnet-5-5.

The close-out rule puts each run outside the sandbox or process restart that
needs a yes in its own numbered decision, with its exact command, as the
worker brief does: a yes to a message without that command did not satisfy
the auto-mode classifier
([#789](https://github.com/aeghnnsw/cc-toolkit/issues/789)).

A usage read waits 20 seconds for the replies of its app server, and the
step waits up to 5 seconds more for the app servers to stop. So the step
waits up to about 25 seconds for its reads; a read whose app server stops
later ends after the step. A reply that arrived counts also then, because
the read keeps it before the stop. A read that failed is kept only when its
stop ends in time; otherwise its line says that no reply came.
(Superseded in part by #1141: the step waits up to about 25 seconds for
each Codex read; read
[Codex reads one after the other](#codex-reads-one-after-the-other).)

`dev-skills/tests/test_codex_usage.py` and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## Recommended lines and new needs-triage issues

A lead did not turn new work into a task or a waiting item by itself
([#800](https://github.com/aeghnnsw/cc-toolkit/issues/800)). A worker's
item showed only "1 decision.", so the user did not see the decision
"triage #796". When the lead tried to name a worker's decisions with
`wait --task --recommend`, the script refused it. Workers had filed 17
open `needs-triage` issues that no task, waiting item, or decision named,
because no step planned the triage of an issue outside the outcome.

The user chose to change user story 5 of #530. A worker item now carries
the worker's own Recommended lines: `task verified --decisions N` and
`wait --task --decisions N` take `--recommend` at most once for each
decision, and the waiting list prints each line under the item.
(Superseded in part by [#1013](#short-waiting-list).) The lead
copies each line word for word, and the script removes a leading
"Recommended:". A worker item still refuses a text and a link, so the lead
does not restate a worker's question (#554). (Superseded in part by
[Routine grants](#routine-grants).) The lines are optional: a
worker that wrote no line does not make the lead write one. A worker item
keeps its lines in a field of its own, `recommend_lines`, so that an older
copy of the script, such as another host's copy after the lead thread
changes provider, still reads the lead state.

When the lead state has an outcome, `start` runs
`gh issue list --label needs-triage --state open --json number,url --limit 1000`.
A due line names each issue that no unfinished task (planned, paused,
running, pr-open, or merged) and no waiting item names: as an issue or as
`#N` in the task's title, or as `#N` or the URL that gh gives in an item's
text, Recommended lines, or link. `owner/repo#N` and a URL of another
repository name an issue of that repository, so they do not count. A
finished task does not count, because an issue that still has the label
after the task finished fell through. The line gives only the numbers, so
that the compact view stays short. (Superseded in part: with more than five
issues, the line gives the first five, the number of others and a lookup; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).) Without an outcome, no lookup runs: the
discovery task lists the open work. `show` does not run it. When the lookup
fails, `start` prints one line before the due lines and goes on. The lookup
ends within 20 seconds, so that a failing network delays a turn less than
the 60 seconds of `task add --issue`. Both use one gh runner. Each lookup of
`start` runs in one function that shares the failure line, so that
[#794](https://github.com/aeghnnsw/cc-toolkit/issues/794) can add its
lookup of the PRs of a running task's branch there.

The `closeout` step plans one read-only triage task for the issues that
the close-out files in this project after the user's yes. The `report`
step names a triage among the decisions that only the user can make, and
the no-wake due line names the triage of a `needs-triage` issue next to a
`ready-for-agent` issue. (Superseded: the `ask` step names the triage, and
`start` looks up the `ready-for-agent` issues of an idle turn; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).)

## Numbers in the typed section

The "Type in that thread" section prints each item with its number, as
`- 41: In [worker thread](<link>): <text>`.
(Superseded in part by [#1013](#short-waiting-list).)
The user could not name such an
item in a reply, and the text of one item kept the number of a done item
([#783](https://github.com/aeghnnsw/cc-toolkit/issues/783)). The section
does not need to hide the number: an answer that the user gives in the lead
thread reaches the worker as an approval relay
([ADR 0014](0014-relay-the-users-answer-to-any-decision.md)). The heading of
the section still tells the user to answer in the worker's thread.

The "Waiting on you" header counts every item, also an item of this section.
It comes first also when only such items wait, so that a lead's final
message can always hold it.
(Superseded in part by [Lead dashboard](#lead-dashboard).)
`wait` refuses a text that starts with
`Item <N>:`, because the list prints the item's own number.

## Tiers for each project

The user asked for one tiers file for each project
([#850](https://github.com/aeghnnsw/cc-toolkit/issues/850)): with one file for
each user account, a `tiers set` for one project changed the tiers of every
project. Each project now has its own file,
`~/.config/cc-toolkit/t3-project-lead/projects/<name>-<hash>/tiers.json`. The
project key is the real path of the first worktree that `git worktree list`
names: the main checkout, or for a bare repository the repository folder. So
the main checkout and each worktree read one file. Outside Git, the key is the
real path of the folder. `<name>` is the last part of the key, and `<hash>` is
the first 8 hexadecimal characters of the SHA-256 of the key, so two checkouts
with the same folder name get two files. The file records the key, so that a
person can tell which file belongs to which project; a read does not check it.

The lead state does not hold the tiers, because `finish` deletes it, and a
file in the repository does not either, because a `providerInstanceId` belongs
to one T3 Code install. The user's tiers file stays as the default tiers file:
a project without its own file reads it, so a machine with only that file
works as before. A project file replaces the default as a whole; the script
merges nothing. `tiers set` writes the project file, and `tiers set --default`
writes the default tiers file. The tiers lines name the file that the tiers
came from, and say when it is the default tiers file. When Git cannot name the
main checkout, the default tiers file applies, one line names the error, also
with the error of a default tiers file that is not valid, and `tiers set`
refuses and names `--default`. A project file that is not valid gives one
error line, and the step works as without a tiers file: it does not fall back
to the default tiers file, because the project file replaced it. (For tasks
that write Git state, [Shared Git write access](#shared-git-write-access)
supersedes the fallback.) Two projects
that list one instance still share its usage limit.
`dev-skills/tests/test_t3_project_lead.py` checks these rules with a temporary
home folder and temporary repositories.

## Test runs outside the sandbox

The brief said to put each run outside the sandbox that needs a yes in its
own numbered decision, but not which runs need one. A sandbox can block a
project's tests: the Claude Code sandbox blocks `ps`, which the dev-skills
suite needs, and the suite then says to run it again outside the sandbox.
Workers with the same brief read the sentence in opposite ways: one asked the
user and waited, and two ran the suite without a yes
([#843](https://github.com/aeghnnsw/cc-toolkit/issues/843)). The user chose
that such a run needs no yes. So the brief now says that a worker needs no yes
to run the project's tests again outside the sandbox when the sandbox blocks
them. The host's permission check still sees each such run. The sentence
names no file of one project, because the brief serves every project. The
close-out rule does not carry it, because a close-out runs no tests.
`dev-skills/tests/test_t3_project_lead.py` checks the sentence.

## Compact task lines in start

The compact view still printed each running and pr-open task with its title,
branch, and worker link
([#842](https://github.com/aeghnnsw/cc-toolkit/issues/842)). One lead ran
`start` 83 times in under 3 hours; sampled outputs were 3.1 to 15.4 KB, and
the session compacted 3 times. After one compaction, the lead's next brief asked
for a rule that #801 had removed.

The user chose the first of two triage options. `start` prints each running or
pr-open task as one compact line: its name, its batch with its kind and the
task that it checks, its state, its times, its issues, its PRs, and its
branch. The title, "After", "Scientific", and the worker link are left out.
The branch stays, because the `flag` step gives the branch from `start` to a
new worker. The heading of the list says that `report` prints the worker
links. (Superseded: `show --task <name>` prints the worker link; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).) The `report` step prints a "Running:" list before the waiting list, one
line for each running or pr-open task, `- <task> <state>: <worker link>`,
which is the Running form of the report. `show` keeps the full lines, and the
waiting list does not change.
(Superseded in part by [#1013](#short-waiting-list) and
[Lead dashboard](#lead-dashboard).)
The other option, a `start` that prints only
the lines that changed since the last `start`, would need a `start --full`
after each context summary.

`dev-skills/tests/test_lead_view.py` checks a lead state with 10 running or
pr-open tasks and 10 waiting items, with worker links of the length that
`delegate_task` returns: the second `start` prints at most 6,500 bytes without
the two lines that hold machine paths. It prints 5,724 bytes, and the script
before this change printed 9,099 bytes for that state. On a copy of a live
lead state with 6 running or pr-open tasks and 4 waiting items, `start` went
from 5,186 to 3,271 bytes.

## The step text in a reference file

The step text is fixed text in a reference file of the plugin,
`dev-skills/references/t3-project-lead-steps.md`, not in the script. The file
has one level 2 part for each step, and one part each for the discovery brief
and the close-out rule, in the form of the phase rules of matt-automode.
`t3_project_lead.py` keeps the step names, and only a step command reads the
file, through the reader in `dev_skills_lib` that `matt_automode.py` also
uses. (Superseded in part. Read [Worker briefs](#worker-briefs).)
When the file is missing or not valid, each step command exits 1 with
one error line that names the file. The state commands and the hook, which
imports the script, do not read the file, so they still work.
(Superseded in part. Read [Worker briefs](#worker-briefs).)

The reason: the step text was about 490 of the script's lines. An agent that
changed the logic of the script read all of that text, and a change of the
text changed the largest script. Text in its own file keeps the script to its
state and its commands, and one reader gives both step scripts the same file
rules.

## Worker briefs

A lead can omit the approval relay or sandbox instructions when it copies
a brief. In a recorded lead session, the hook checks the task text before
`delegate_task` starts the worker. It reads the same quoted instructions
as the step commands so that a change to the brief reaches both. It lists
all missing instructions in one refusal. If it cannot read the task or the
steps, it blocks the call. State commands and other hook checks still work.

The lead records the worker after delegation. The call gives the hook
no task kind. The first skill in the opening instruction identifies an
ordinary brief or a panel check. (Superseded in part for an open design by
[Design briefs](#design-briefs).) A verification check can omit both
opening lines. The hook
accepts that form for a brief without a skill. A close-out uses its own
questions and approval rule. The hook checks the fixed lines and leaves
decisions that need project knowledge, such as access to a live system,
to the lead.

## Questions go to the user in plain text

A new-project lead asked the user to pick an outcome with `AskUserQuestion`,
and a lead read a worker's question with `t3_pending_request` and asked it
again with `AskUserQuestion`
([#554](https://github.com/aeghnnsw/cc-toolkit/issues/554)). The question
changed in meaning, and the worker removed a table that the user needed.

So in a recorded session, the hook blocks the question tools:
`AskUserQuestion` of Claude Code, and `request_user_input` and
`request_user_input_async` of Codex. The lead lists its questions in plain
text and ends its turn. The hook also blocks `t3_pending_request` unless its
`action` is `list` or `read`, so that the lead answers no worker's question;
the block names the `answer` step. (Superseded in part by
[Routine grants](#routine-grants) and [Small fixes](#small-fixes).)
Codex 0.170.0 runs PreToolUse for
`request_user_input` in every mode
(`codex-rs/core/src/tools/registry.rs`). Antigravity has no known hook
payload for its question tool, so there only the step text holds the rule.
`dev-skills/tests/test_lead_hook_gate.py` checks the blocks.

## Two models on one instance

T3 Code lists two models, such as Opus and Sonnet, on one provider instance,
and `tiers set` refused a tier that selected both
([#942](https://github.com/aeghnnsw/cc-toolkit/issues/942)). The rule "an
instance is in one target only, because it has one usage limit" assumed one
limit for all models of an instance. A Claude plan can also have a weekly
limit for Sonnet models only, so one model of an instance can be at its
limit while another model still works.

Now `tiers set` accepts one instance in two or more targets with different
models, in one tier or in different tiers. It refuses one instance with one
model in two targets, because the lead could never take the second: both
share one usage limit. A model matches without regard to case or a
context-window suffix such as `[1m]`.

The user chose the order for a usage limit and for a flag. A worker at a
usage limit moves to another target of its tier that has not hit its limit
now, also another model on its instance; only when its tier has none, to the
first such target of the other tiers. The lead learns the limit of a Claude
Code model from the failed worker, so when the limit covers every model of
the instance, one more worker fails at once and the lead moves on. Each
target of a Codex instance whose usage note says that it is at its usage
limit is skipped. (The move order within a tier and the rule on how the
lead learns a Claude Code limit are superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)

With a tiers file, `task flag` prints the other targets of the tier that
lists the flagged worker's instance and model, then the targets of the other
tiers in tier order, then the user. (The order of limited targets is
superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)
A worker on no tier line, as on an
instance that the user named, takes the tiers in order. The route leaves
out each target whose model a flag of the task ran on, on any instance,
because a content flag belongs to the model. Inside each tier, the Codex
targets come in order of weekly headroom, as in `dispatch`, and the script
reads the usage only when a Codex target is left. (The order within a tier
and the usage check are superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)
The route offers no target that the tiers do not list. A tiers file without
a Sonnet or a Codex target has fewer flag fallbacks than the Codex and
Sonnet steps gave, and the user
adds such a target to the tiers. Without a tiers file, or with one that
cannot be read, the route keeps the Codex step and the Sonnet step.
([Shared Git write access](#shared-git-write-access) supersedes the fallback
for an invalid file when the task writes Git state.) The
event of a flag names the first target as its instance and model.
(The event rule is superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)

When the user names an instance that two tier lines list, its worker gets
the first of them, or the tier line with the model that the user names.
(The first-line rule is superseded by #1011. Read
[Target selection within a tier](#target-selection-within-a-tier).)

`dev-skills/tests/test_t3_project_lead.py`,
`dev-skills/tests/test_lead_flag.py`, and
`dev-skills/tests/test_codex_usage.py` check these rules.

## A flagged session that continues on another model

On 2026-12-07, a lead of another project started a panel check with three
panelists. The safeguards of claude-opus-5-5 flagged the session of one
panelist. T3 Code did not fail the run and opened no question: it showed a
notice in the thread, continued the session on claude-opus-5, and ended the
run as completed. The run of the thread in `t3_thread_read` had the `model`
claude-opus-5-5 and the `executedModel` claude-opus-5. The panel session
read this as an order that was not met, and asked the user to accept the
other model. The lead added that question as a waiting item, made the
panelist mandatory in the brief of a second panel check, and held it for the
user's answer ([#999](https://github.com/aeghnnsw/cc-toolkit/issues/999)).
The user answered: "we will just skip that reviewer". The `flag` step named
only a failed worker and a worker that waits on the model-switch question,
and step 6 of panel-review did not say how T3 Code shows a flagged panelist.

A session now has a flag by one of three signs: its run failed with a flag
message, it waits on the Claude Code question to switch the model, or a run
of its thread in `t3_thread_read` has an `executedModel` that is set and
differs from `model`. An `executedModel` of `null` is no sign.

A panel session reads the run of each panelist when it ends. It leaves out a
panelist that failed or has the third sign, also when the other model
finished the answer: none of its findings goes into a list, and it gets no
later round. This applies the rule of
[#716](https://github.com/aeghnnsw/cc-toolkit/issues/716) that a flagged
panelist is left out with no retry and no substitute, and the user's answer
in this case. The panel session asks nobody about the model or the effort of
a panelist. The run has no effort field, so an effort that a panelist states
about itself has no second source, and it is no reason to leave the panelist
out. The project lead of this repository, not the user, decided that the
Panel section of the report names each panelist that was left out, with the
reason, the model that was asked for, and the model that ran or "none". The
caller then sees the smaller panel without a question.

The project lead of this repository, not the user, also decided that a
worker of a lead with the third sign takes the flag route. The user's rule
of [#756](https://github.com/aeghnnsw/cc-toolkit/issues/756) gives the order
of the route, and that order does not name claude-opus-5, so the worker does
not stay on that model. `task flag` takes the `model` of the run, not the
`executedModel`: the flag belongs to the model that was asked for, and the
route then leaves out the targets of that model. The lead flags such a
worker also after it reports, and does not accept the report. The next
worker continues from the state of the branch, the PR, and the issue.
`answer`, `verify`, and `report` each send such a worker to `flag`, because
the lead can meet it in each of them: with a question, with a report, or
with a PR that waits on checks.
`task flag` and the hook did not change. `task flag` takes only the worker
of a running or pr-open task, and a panelist is a child thread of the panel
session, so the lead records no flag for a panelist.

The lead does not load panel-review, so `verify` and `brief` state the panel
rule for it: a panel leaves out a failed or flagged panelist, and reports
with two or more answers. (Superseded in part: only `brief` states it. Read
[Design briefs](#design-briefs).) `brief` tells the lead to make no panelist
mandatory and to hold none for the user. `report` says that a worker's
report of a child thread that was flagged or ran on another model is no
decision for the user: `report` is the step that let the lead add its own
waiting item. (Superseded in part: `ask` holds this rule and adds the
waiting item; read [ADR 0026](0026-print-lead-guidance-before-its-action.md).) A worker that still asks the user about such a child thread
goes through `answer`, as each question of a worker does. To keep the word
limits, the rule on a file in the worktree of an earlier task moved from
`brief` to `dispatch`, and `answer` and `verify` lost words that the step or
the output of the script states at another place.

`dev-skills/tests/test_panel_review.py` and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## One read of the merged PRs

The cleanup plan decided each branch with GitHub reads of its own: one
`gh pr list --head <branch> --state merged` call, and for a tip outside the
Default Branch also one `gh api repos/{owner}/{repo}/commits/<tip>/pulls`
call. In a repository with about 700 plan items, these calls took about
217 of 273 s, also when the caller acted on three lines.

Now the plan reads the merged PRs once, with one `gh pr list --state merged`
call that gives the number, the head branch, and the head commit of each
PR. It answers both checks from that read: a merged PR of the branch with
the tip as its head commit, and any merged PR with the tip as its head
commit. The number of calls no longer grows with the number of branches.
The read grows with the number of merged PRs: about 0.5 s for each 100 PRs.
GraphQL lookups of many branches at a time were rejected, because their
number of calls still grows with the number of branches.

The deletion rules stay the same. `gh` lists the PRs newest first, as the
read of one head branch did, so a reason names the other merged PRs of a
branch in the same order. When the read fails, or returns as many PRs as
its limit and so may miss some, the plan keeps each item that needs it,
with the error. For the same repository state, each plan line stays the
same, with two exceptions. The read of one head branch took at most its
newest 100 merged PRs, and the new read takes all of them: so a branch
with more than 100 merged PRs can get another reason, and its tip can now
match an older PR of the branch directly. And when more than one merged PR
has the tip as its head commit, the reason names the newest one.

`dev-skills/tests/test_cleanup_plan.py` checks these rules.

## Target selection within a tier

Some plans have only a five-hour limit. A weekly ranking misses that limit.
A random choice among all targets would favor instances with more models.
The script therefore chooses the tier, the instance and the model in that
order.

`tiers choose` returns one target with its options. For a new task it uses
the first tier with an eligible target. `--instance` and `--model` apply
the user's choices. At a usage limit, `--move TASK INSTANCE MODEL` reads
the task and excludes the failed target and every model flagged on this
task. It tries the worker's tier first, then the other tiers in order.
`--skip INSTANCE MODEL` excludes a known unavailable target. If no target
is free, the lead waits. A change in headroom alone never moves a worker.

The script reads Codex rate limits and the structured Claude Code `/usage`
report for the configured provider homes. It respects T3 usage access.
(For Codex, superseded in part by #1220. Read
[Codex usage reads apart from T3](#codex-usage-reads-apart-from-t3).)
(The `/usage` report is superseded by #1203. Read
[Claude Code usage without the session scan](#claude-code-usage-without-the-session-scan).)
Claude Code runs in safe mode without tools or session persistence. The
script prints no credentials or raw reports. An account window at 100%
excludes the whole instance. A model limit at 100% excludes only the
affected models on that instance.

For each valid five-hour or weekly account window, subtract the percentage
used from the percentage of time elapsed. Use the lower headroom when both
apply, because either window can stop the worker. A negative score still
qualifies. Within each tier, rank instances with known scores from highest
to lowest. Ties keep file order. Instances with no score keep their places.
Each instance has one place regardless of how many models it offers.
(The subtraction and the negative score are superseded by #1195. Read
[Headroom as a ratio](#headroom-as-a-ratio).)

On the first eligible instance, each eligible model in that tier has the
same chance. `dispatch` and `flag` show the instance order. `tiers` shows
the file order. For each model that got a flag on this task, `task flag`
excludes that model on every instance. It tries the worker's tier first
and uses the same selection rule. It lists the selected model first for each
instance. Limited targets follow all eligible targets to show reset times.
The flag event records the first eligible target, `wait` when only limited
targets remain, or `user` when flags exclude every target. Without a tiers
file, the dispatch and flag routes stay the same.

## Provider homes with T3 defaults

T3 leaves out each instance setting at its default value, so the script
resolves the homes as T3 does (#1048). The Codex home is `shadowHomePath`,
which holds the login of the instance, else `homePath`, else `~/.codex`.
Without `homePath`, Claude Code runs without `CLAUDE_CONFIG_DIR`, so it uses
its default home and login. Without `binaryPath`, or with T3's default
value `claude`, it runs `claude` on PATH.
A path that is not absolute, a value that is not a path, and a `config` that
is not an object are not read, and the line names the field.

A five-hour or weekly window without a reset time at 0% has not started. It
starts at the next use, so it scores as a window that starts now: headroom
0%, with the note "not started". A window without a reset time and more
than 0% used gets no score. (The value 0% is superseded by #1195: such a
window scores 1, or 2 for a five-hour window. Read
[Headroom as a ratio](#headroom-as-a-ratio).)

## Codex reads one after the other

After #1048, `tiers choose` started a `codex app-server` for `codex` and
one for `codex_2` at the same time. The shadow home of `codex_2` shares
lock files and folders with `~/.codex` through symlinks. Both reads gave no
reply within 20 seconds; one read alone replied (#1141). So the Codex reads
of a step run one after the other, and the Claude Code reads stay parallel.
A Codex read holds its turn until its app server stops. Each Codex read
keeps its time limit of 20 seconds, and the step waits up to 25 seconds for
each Codex read: the time limit and 5 seconds for the stop of its app
server. A Codex read whose turn comes after that wait starts no app server,
and its line says that it did not start. A live run did not confirm the
cause; the live check is a `tiers choose` run from the installed copy.

## Shared Git write access

A Codex worker can edit a linked worktree yet fail to fetch because Git
writes to the main checkout's shared `.git` folder. Raising the worker's
access after dispatch can prevent the lead from resuming the worker.

The lead marks a task that commits, fetches, pushes, or otherwise writes
shared Git state with `task add --writes-git`. Close-out needs this access
to remove worktrees, so the script marks it automatically. With tiers,
the lead runs `tiers choose --task TASK` for each new task. For a marked
task, the script skips each Codex target unless its `canWriteSharedGit`
field is the boolean `true`. The field records existing access.
(Superseded by #1133: the field defaults to `true`. Read
[Shared Git write access by default](#shared-git-write-access-by-default).)
The script omits it from worker requests.

The rule also applies to a user choice, a move at a usage limit, and a
flag retry. The script reports each target it skips for this reason. If
access excludes the user's choice, the lead asks for an eligible target.
If the tiers file is invalid or unreadable, tasks that write shared Git
state wait for a correction. The script still records a flag. Other tasks
and projects without a tiers file keep their existing routes.

## Shared Git write access by default

A Codex target without the `canWriteSharedGit` key can write shared Git
state. Only the boolean `false` skips it for a task marked `--writes-git`
and for close-out. The script still refuses a value that is not a boolean.
A Codex instance that the user names outside the tiers is also eligible,
because it has no `false` value.

The reason: a `delegate_task` worker inherits the lead's runtime mode. In a
delegated thread of a lead in `full-access` mode, `t3_thread_configure`
reports `runtimeMode: full-access`. Such a Codex worker can fetch and push,
and the lead can still message it, because the worker does not run above
the lead's mode. The opt-in skip sent every task that writes shared Git
state away from Codex, although the lead ran in `full-access` mode.

The risk: under a lead in another runtime mode, a Codex worker without the
key fails to write the shared `.git` folder, as in #1014. The tiers rule
tells such a lead to set `false` on each Codex target.

## Short waiting list

Repeating long worker links made each turn expensive and led to copying
errors. The header counts all waiting items. One line lists the unchanged
numbers. Only new and changed items have full lines. The heading for answers
in a worker thread counts the full lines in that section. One due line
covers the unchanged items in that group. The lead can look up numbers,
links and recommendations with `waiting --full`.
(Superseded for chat and the dashboard by
[Lead dashboard](#lead-dashboard). The short list remains available for lookup.)

The lead state keeps the owner and a digest per item number from the last
report. A first report or a takeover shows everything.
(Superseded by [Lead dashboard](#lead-dashboard).)
Reading a view cannot hide an item from a later report. The Stop hook calls the
script to record a matching final message under the lead lock. Antigravity
does not give its hook the message. There the owner runs `report --record`
once, immediately before sending. If the turn ends before sending, the
next report can show those items as unchanged.

## Decision evidence

T3 can remove a worker's worktree after an automatic settle. A waiting
item can need a file from another worker. The thread that holds the
question cannot identify that file. The lead records the source task and
relative paths on the waiting item with `task evidence`. This excludes
disposable scratch files. The lead uses `task preserve` to copy the named
files into the lead folder. The lead state keeps the copies until `finish`.

Before unpin, settle or archive, the hook compares decoded thread IDs
without regard to case. It checks the saved file against its digest and
the original if still present. If the check fails, keep the worker pinned.
A pin does not keep the worktree, so also run `task preserve` again.
The refusal names the evidence check. Do not give the settle to the user.
If a copy goes stale after that request, the waiting list tells the user
to keep the pin. The step script also checks before it
directs or records release. The ordinary waiting item rules still apply
after preservation. Closing the item ends its evidence check.

## Lead dashboard

Even a short list grows with the number of waiting items. Copying that list
and the running tasks into chat on every turn costs tokens and can lose
numbers, links or recommendations. The step script now generates two
Markdown views in the lead folder. The user opens them in T3 Code. The
lead changes only the lead state, through the script. (Superseded in part
by [Routine grants](#routine-grants).) The script never reads edits to a
view back into `state.json`.

- `dashboard.md` shows all waiting items in full, including their numbers,
  links, recommendations and where to answer. It includes every running and
  pr-open task with its worker link, the latest ten verified results and the
  latest ten decisions.
- Its History link opens `history.md` with all retained tasks, results and
  decisions. The event log `events.jsonl` still supplies the times for the
  retrospective.

The lead records a result when it accepts a task. Each `task verified`
takes one `--result` per distinct task in argument order. Each result fits on
one line of at most 200 characters. Schema 1 keeps `result`, `verified_at`
and `verified_order` as optional task fields. The order breaks ties when
several tasks pass in the same second. Close-out and settlement change the
task's update time, so they preserve the original verification order.
For an older state, use the verification events in log order when available.
Leave missing times and order unknown. Show when no result was recorded.

The script synchronizes both views under the lead lock after each state
change. (Superseded in part by
[ADR 0027](0027-show-the-workers-jobs-in-the-lead-dashboard.md): a job watch
updates the Jobs section.) It repairs missing or stale views from the saved state. When a write
fails, a command can already have saved its change. Report only the error,
pause lead actions and retry with `start`. Never replay a saved change.
Existing workers can continue. T3 panel refresh depends on thread activity.
If an open view looks stale, use **Refresh workspace files**. Only an
explicit `finish` removes the lead folder and both views.

`start` retains the compact task view and due lines. It ends with the same
status line as `report`. The lead copies only this line for an ordinary
report, with any requested answer before it. `wait`, `done` and
`task verified` append no waiting list. The lead can still use `show`,
`waiting` and `waiting --full` for lookup. (Superseded in part: the steps
name scoped lookups, and the lead never reads the dashboard; read
[ADR 0026](0026-print-lead-guidance-before-its-action.md).)

```text
1 running · 3 waiting on you · 389 tasks · 8 waiting · 1 new · [Dashboard](/abs/path/dashboard.md)
```

Running counts the running and pr-open tasks whose worker does not wait on
the user. Waiting on you counts the other running and pr-open tasks: an item
of the task, or an `--answer-in` item in its worker thread, is open (#1129).
The total includes every task. Waiting counts items, including those the
user answers in a worker thread. (Superseded in part by
[Status line labels](#status-line-labels).) New counts open items added or changed
since the last accepted report for this owner. The first report and the
first report after takeover count all waiting items as new. A lookup leaves the record unchanged. The
[Stop hook](0007-gate-the-project-lead-with-a-session-checked-hook.md#dashboard-at-stop)
records a matching status. In Antigravity the owner runs `report --record`
once just before sending. That command prints the status it records.

## Status line labels

The status line names each count by what it counts:

```text
1 running · 3 blocked on you · 389 tasks · 8 decisions for you · 1 new · [Dashboard](/abs/path/dashboard.md)
```

Blocked on you counts the running and pr-open tasks whose worker waits on
the user. Decisions for you counts the waiting items. The `waiting` list
heads its items with the same label, and so does the dashboard. The earlier
labels "waiting on you" and "waiting" both said "waiting", so a user read
the waiting items as waiting jobs and asked why no worker ran. A waiting item
can also be an approval, access, or an answer to a worker's question; each
is a decision of the user, so one label covers them. The term "waiting
item" and the `wait` and `waiting` commands keep their names: only the text
that the user reads changes.

## Routine grants

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).
The lead answers a question about a job that needs no yes with the job rule
of the brief. The dashboard shows the job limits of the project.)

If a worker asks to start a launch that its open routine grant covers,
the lead resumes the worker with the grant ID. The user already chose the
allowance, so the lead adds no waiting item. The hook still restricts
`t3_pending_request` to `list` and `read`. A host refusal still requires
the worker to ask the user directly.

If no allowance covers the launch, the worker's question gets its usual
item. The lead's message also names the launch and shows the
[allowance offer](0021-let-workers-proceed-within-a-routine-allowance.md#d7-launches-that-no-allowance-covers)
below the number of that item, until the user answers.

The step script also writes the project's routine allowance and ledger.
It validates every transition before charging unreported grants. It
holds the project lock inside the lead lock through one lead state save.
If that save fails, it restores the ledger before releasing the lock.
The dashboard uses these files because two lead states can reserve work
in the same project. See
[ADR 0021](0021-let-workers-proceed-within-a-routine-allowance.md).

## Small fixes

The worker has the evidence to judge the fix. The lead can point the
worker to the [brief rule](0021-let-workers-proceed-within-a-routine-allowance.md#d5-small-fixes)
with `t3_thread_send` only when the worker confirms all four conditions.
It records no judgment or waiting item for a
qualifying fix. It cannot approve a merge, a limit or a deletion.

## Alternatives for blocked work

The user wants no question about a reversible design choice. When a `PASS`
or `BLOCKED` report leaves work blocked and numbers no decision for the
user, the lead picks an alternative, records it with `decision add` and
resumes the worker. The alternative is in scope and reversible, needs no new
access or data use, and changes no user decision and no required check. In
each other case, the question waits on the user. Only the step text states
these conditions, because no script can check them.

## Only the user ends the lead state

Settled tasks do not mean that the project is done: the lead state holds
only the recorded tasks. A due line and the `report` step sent the lead to
`finish` when each task was settled, so leads deleted the dashboard and the
history of active projects, and no copy exists. Now no due line or step
directs the lead to `finish`. The lead keeps the lead state and adds the next
task to it.

The command stays, for a user who asks to delete the lead state, because
`init` refuses a second lead state in one working tree. A saved copy of the
deleted state was rejected: a state that stays needs no copy.

## Headroom as a ratio

A difference treats 5 points the same early and late in a window. An account
with 80% of the window passed and 95% used got -15 and won against one with
20% passed and 40% used, at -20. But until its reset, the first can run at
only 5/20 = 0.25 of an even pace, and the second at 60/80 = 0.75.

So the headroom of a window is the percent of the limit left divided by the
percent of the window left, rounded to two decimals. A five-hour window
counts twice this ratio: its usage comes back soon, so the user prefers such
accounts a little. The lower headroom of the two windows still counts. A
window at or past its reset time gives no score, so the time left is never
zero.

The lead state keeps each reading for 5 minutes. The stored field is `score`,
not `headroom`, so the script reads an account again instead of comparing a
kept difference with a ratio.

## Claude Code usage without the session scan

The Claude Code read sends the control request `get_usage` with
`skip_behaviors: true` on standard input. The `/usage` command also scans
each session file of the last 7 days, for statistics that the script does
not use. For an account with many session files, that scan took about 17
seconds, so the read often stopped at its limit of 20 seconds. Without the
scan, the read took about 1 second and gave the same limits.
The Claude Agent SDK labels this request experimental, and the official
documentation does not describe it. If it changes, the lead chooses Claude
accounts without usage numbers until a repair: the script prints the "not
read" line, and each account keeps its place in the tier order. There is no
fallback to `/usage`, because it would bring back the wait.

## Worker mode

An approval relay carries the user's answer, but the host of a worker in
`auto` mode can still refuse the live change and require the user's direct
words. The user then answers twice, and a timed sign-in can end during the
wait. So `task start` and `task worker` read `runtimeMode` from the thread
that the t3 CLI shows, and record it with the task. For `auto`, they print
the worker link, and the lead lets only the worker ask for a live change.

A `full-access` lead had `auto` workers, so the script reads the mode of each
worker and does not derive it from the mode of the lead.

The mode is advice, not a gate. When the read fails or gives no mode, the
command still succeeds and prints a note. No script changes a worker's mode,
and [ADR 0014](0014-relay-the-users-answer-to-any-decision.md) stays: a
worker in `auto` mode also takes a relay.

The recorded mode does not show each host gate. When Claude Code has the
bypass mode disabled, T3 Code runs a `full-access` worker in auto mode, and
the thread still shows `full-access`. The lead then gets no prompt. The t3 CLI
also shows no thread of another environment. In each case, the worker obeys
the rule that `approval_relay.py` prints on ACCEPT: after a host refusal, it
does not repeat the action, reports the refusal, and waits for the user's
direct answer.

## Design briefs

An open design writes glossary terms and ADRs. A lead banned tracked edits in
such a brief on its own, so the worker skipped the terms, and the build
started from a design that nobody had checked against the glossary. So a brief
that loads `grill-with-research` carries one fixed line that allows these
edits, unless the brief quotes the user's read-only request. The hook refuses
the brief without the line. It does not search for a ban, because no pattern
decides free text; the line settles the conflict for the worker.

The check protects a lead that forgets the line, not a lead that evades it.
Text before the skill, such as "You are worker D.", must not hide an open
design. So for this line, and for line 2 of such a brief, the hook takes the
first skill that the whole brief names in a host form, such as
`/dev-skills:<skill>`. It skips the titles of T3 thread links, which can quote
a first line. A read-only brief that names the skill in a host form is thus
refused too: write the name without `/` or `$` there. A skill name without a
host form does not count, because a brief about the skill also uses it.

The acceptance of a design is an instruction in `verify`, not a check: the
lead state does not record which task is a design.

`verify` and `brief` both stated the panel rule, and three steps stated when a
planned task starts. Now `brief` alone states the first and `dispatch` alone
the second. `plan` and `verify` lead to `dispatch`, and `dispatch` leads to
`brief`, so the lead still reads each rule before it acts on it.

### A spec before another builder

A builder that did not hear the user wrote the spec of a finished design, and
the spec needed a correction. The design worker knows the discussion, so it
writes the spec when another worker builds the design. It publishes the spec
as an issue, compares it with each decision of the user, and names each point
that the user did not decide. When the same worker builds the design, the spec
phase of matt-automode writes the spec, as before.

`verify` holds the gate, because the lead accepts a design there, and a task
that waits on the design is ready only after `task verified`. `dispatch` holds
the brief of the other builder. It also holds the one exception: when the
design worker cannot write the spec, the brief says so, and the builder writes
it. A flagged design worker is such a case. The lead gives no link of a flagged
thread, so that builder has only the design files. A worker at a usage limit
is no such case, because its thread moves or waits.

A ban on issues in a design brief would stop the spec, as a ban on tracked
edits stopped the glossary terms. So the fixed line of a design brief allows
both, and the hook refuses a brief without it. The hook does not look for a
missing spec link in a build brief, for the reasons above: the lead state does
not record which task is a design, and no pattern decides free text.

## Codex usage reads apart from T3

T3's `usageAccess` controls the usage reports of T3 Code. The lead does not
use these reports: it asks Codex itself. A user who turned the reports off
in T3 lost the usage-based choice of the lead too, with no way to keep it.

So a usage setting decides for the lead: `allow`, `deny`, or `inherit`. An
`allow` permits the read when T3 denies it. A `deny` stops it when T3 allows
it. Without a setting, the instance inherits `usageAccess`, as before. The
line of a refused read names the setting that refused it. Claude Code keeps
the T3 check alone, because its login needs the explicit grant in T3.

The settings are in one file for the user, `usage-setting.json` beside the
default tiers file. A key in a tiers file was the alternative. But an
instance can be in several targets and in the files of several projects, so
one account could have an `allow` and a `deny` at the same time.

The account is the login, and the login is the file `auth.json` in the Codex
home. The setting records the real paths of the home and of that file with the
instance ID. An `allow` counts only while both paths are the same, so a new
home behind an old ID, or a link to another home, is not read. A `deny` counts
for the instance with any home. It also counts for each instance that shares a
home or a login file with it, now or at the time of the choice. The script
compares files and paths, and reads no account name from the login. So a user
who logs in to another account in the same home must check the setting.

The check fails closed. A settings file that cannot be read or is not valid
can hold a `deny`, so the script then reads no Codex account. A link without
its target counts as such a file. The check defends
against a wrong or old setting, not against a process that changes the file.

The script decides the permission before it looks at the kept readings, under
the lock of the usage file. A refused account gives no usage, also from a kept
reading, and its kept reading is dropped. The refusal is not kept. The hash
of a kept Codex reading includes the setting, and a kept Codex reading from
before the last change of the settings file is not used. So each change of a
setting, also one that the user undid, drops the kept usage and the kept
failure. In T3, only a changed instance record does this: T3 also writes its
file for other settings. All other rules stay: the token
check before a read, the order of the reads, and the place of an account
without a score.

`tiers usage` shows the T3 value, the setting, and whether the lead may read
each Codex instance, and starts no read.
