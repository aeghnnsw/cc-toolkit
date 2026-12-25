# Let workers proceed within a routine allowance

> **Superseded in part (2026-12-25, issue #1198).** Grants, launch counts,
> retry counts and the ledger are gone. The run time of a job decides if it
> needs a yes. D1 keeps the allowance as job limits. D2, D3, D4, D7 and D8
> are replaced, except where a note in them says otherwise. D5, D6 and D9
> stay. Read
> [ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).

> **Superseded in part (2026-12-23, issue #1189).** A grant also covers a
> copy of the launch's own files to the target, it can reach a worker that
> already runs, and "paid" means money. Read
> [Launches that no allowance covers](#d7-launches-that-no-allowance-covers)
> and [Copied files, paid work and running workers](#d8-copied-files-paid-work-and-running-workers).

> **Superseded in part (2026-12-23, issue #1191).** A close-out deletes hook
> logs and planning folders of finished tasks without a question. Read
> [Hook logs and planning folders of finished tasks](#d9-hook-logs-and-planning-folders-of-finished-tasks).

A routine grant lets a worker start a CPU check without asking the
user twice. The
[user's decisions](https://github.com/aeghnnsw/cc-toolkit/issues/1137#issuecomment-7893750541)
define what a grant can cover. (Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).)

## D1. One allowance per project

(Superseded in part by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md):
the script writes no ledger and refuses no grant. When the allowance cannot
be read, workers ask only before jobs of more than 4 hours.)

The step script keeps `routine.json` and `routine-ledger.jsonl` next to
the project's [tiers file](0008-keep-project-lead-state-in-a-cli.md#tiers-for-each-project)
in `~/.config/cc-toolkit/t3-project-lead/projects/<name>-<hash>/`.
All worktrees share the project key. Targets and accounts can differ
between projects, so there is no user default. These files stay outside
Git and survive `finish`, which removes the lead state.

Only the [owner of the lead state](0009-bind-the-lead-state-to-its-t3-thread.md)
can change the allowance with `routine set`. The user must agree to the
change in the lead thread or through a checked
[approval relay](0014-relay-the-users-answer-to-any-decision.md).
The lead delegates the relay check to a read-only worker because the
[lead hook](0007-gate-the-project-lead-with-a-session-checked-hook.md#relay-check-reads)
permits only help for that command.
Only the user can raise an amount. The command shows both values for each
increase. It requires the owner's thread link (`--lead`) and the user's
words (`--quote`). It records both and the time in the file and the
lead's event log.

If the script cannot identify the project or read a valid allowance,
it refuses grants. The lead can still start, dispatch and report.
Workers ask as usual. If the script cannot read or validate the ledger,
it cannot tell which grants are open. It refuses both `routine grant`
and `routine use`.

## D2. Amounts for one launch

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).)

The lead reserves work for a task with `routine grant`. It copies the
printed grant word for word into the instructions from `brief`.
(Superseded in part by [D8](#d8-copied-files-paid-work-and-running-workers).) The
task must serve the user's outcome. The allowance must include the
`--target` and the `--kind` of work (research, validation or confirmation).

Each launch must fit the grant for wall time, CPU cores, GPUs, new storage
kept and paid cost. The grant uses the allowance's `perLaunch` amounts
unless the lead requests less with `--amounts`. In either JSON object a
missing amount counts as zero. Paid work needs a positive `paidUSD`.
([D8](#d8-copied-files-paid-work-and-running-workers) defines paid work.)
Usage has no cumulative maximum or time window.

The required `--key` identifies the work and its inputs. Each open grant
takes one place against `concurrent`. Under one project lock the script
checks the ledger and reserves the grant. This prevents two leads from
reserving the same key or the last place twice. The ledger header gives
the project and record count. An atomic replacement updates the header
and entries together so that loss of a complete line is detectable.

The worker retries only after failure with the same inputs.
`--launches N` counts the first launch and all retries. It defaults to
one plus `retries`, the largest allowed total. Closing the grant cannot
reset the retries for those inputs in that task. The script refuses requests
outside the allowance before it records a grant.

The [lead hook](0007-gate-the-project-lead-with-a-session-checked-hook.md)
restricts the lead's shell. The worker makes a read-only check for
capacity and duplicate work before each launch. It never starts a
duplicate. If the target is busy, the worker waits or reports the problem
so the lead can reschedule. Neither check requires a user decision.

## D3. Host checks still apply

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md), except that a host
refusal still goes to the user, and hook blocks, limit approvals and merge
permits still apply.)

A covered launch needs no separate yes to proceed outside the sandbox,
even if the sandbox blocks it. Targets have no sandbox key. Host
permissions and classifier checks still apply. If the host declines, the
worker asks the user directly. A grant cannot serve as an approval relay.

The work must be reversible. It can write only in the worker's worktree,
the temporary folder or the target's own output. (Superseded in part by
[D8](#d8-copied-files-paid-work-and-running-workers).) A grant never authorizes
live writes, publication, shared data changes, deletions, user or host
settings changes, plugin installs or merges. Existing hook blocks,
[limit approval and merge permits](0016-gate-the-automode-merge-on-a-verify-run.md#limit-approval)
still apply. Under the [cooperative agent threat model](0019-limit-the-safety-guard-to-mistakes-of-a-cooperative-agent.md),
the script checks the reservation. The worker checks each command.

## D4. Questions about covered work

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md), except the paragraph
on small fixes.)

The [rule on worker questions](0008-keep-project-lead-state-in-a-cli.md#routine-grants)
has one exception for routine launches. If the worker asks about a launch
that its open grant covers, the lead resumes it with the grant ID. This
restates the user's choice and creates no waiting item.
If a request exceeds the grant's amounts or launch count, the worker stops
before the launch and asks. The lead records the waiting item as usual.

The worker posts a routine notice at the start and end of each launch.
It reports the grant ID, launch count, actual use and outcome. The lead
records the report with `routine use`, which closes the grant and frees
its place. If a grant is still open at `task verified` or `task cancel`,
the script records the full grant as used and says so. This keeps missing
reports visible.

`routine show` and `dispatch` show the allowance and open grants. The
dashboard shows grants, use and outcomes. The history lists the ledger
entries. A routine notice adds no waiting item, agent capture or GTD
decision. The status line counts waiting items as before.

If a worker asks whether it may make a small fix or open its PR, the lead
can point to the rule below if the worker confirms all four conditions.
It adds no waiting item. Neither answer authorizes a merge, a limit
increase or a deletion. Only the user can answer a direct question
after a host refusal.

## D5. Small fixes

The worker making the fix has the code and test results. The lead plans
from the outcome, specifies the expected size in the brief and reads no
diff. A read-only worker reports an in-scope fix as a finding with file
and line. The lead counts no decision for it and assigns one follow-up
worker. A worker allowed to edit makes the fix itself.

Before editing and again before opening the PR, the worker checks that
the fix meets all four conditions.

1. The outcome, success criteria or a task issue covers it.
2. One revert undoes it. It changes no data, settings or live system
   outside the repository.
3. It fits the brief's estimate, such as one assertion.
4. The cause is known and a test demonstrates the fix.

The worker reports both judgments in one line. It needs no grant or
opening decision. If any condition fails or is unclear during either
check or during the work, the worker stops immediately. It reports one
numbered decision and opens no PR. This is a phase 5 stop even if a
review fix would otherwise have no
size limit. Review, CI, limit approval and the merge permit still apply
to each qualifying PR.

## D6. Ignored logs

A worker always asks before deleting the only copy of data, even within
its worktree and the agreed scope. Each such deletion needs a separate
numbered decision with the exact command. (Superseded in part by
[D9](#d9-hook-logs-and-planning-folders-of-finished-tasks).)

Git can remove a clean worktree that holds ignored files. The
[cleanup plan](0018-let-the-project-lead-own-the-batch-cleanup.md#ignored-logs)
keeps an otherwise removable worktree or planning folder if it contains
an ignored `*.log` file or a file under an ignored `logs/` directory.
The check ignores case because Git can match a directory such as
`Logs/` against that rule. An incomplete listing cannot prove that no
logs remain. A failed check keeps the item. Other caches alone do not
keep it. The close-out reports the reason. The user can remove the
worktree later or authorize that action separately.

## D7. Launches that no allowance covers

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md).)

An allowance helps only a project that has one, and nothing told a lead to
propose it. One lead without an allowance asked the user 23 times in three
days to approve a launch or a transfer. The user refused none. Five of the
questions were for the same three-minute test on one CPU.

Before the lead asks about a launch that no allowance covers, it reads the
user's own messages. When they already name the launch, its target and the
number of runs, the lead sends them to the worker as an
[approval relay](0014-relay-the-users-answer-to-any-decision.md) and asks
nothing. This needs a launch that has not changed since, and runs that no
worker has used. The lead records the runs, because the relay check shows
the message but not what agents did after it. A request for an outcome, such
as "benchmark on the cluster", names no launch, so it approves none.

In each other or unclear case, the question waits on the user in the usual
worker item. The lead adds an offer to its message, below the number of
that item, so that the user answers once. The offer has two choices: this
launch only, or an allowance with exact values for this launch and later
ones. The user sees each value before the yes, and can change it. The offer
says that one set of amounts applies to every target of the project. It
names a retry count, because a connection that fails also uses a launch.
The lead repeats the offer in each final message until the user answers,
and makes no second offer in that time. When the user declines, the lead
records the values and does not offer them again.

`routine show` and `dispatch` print this rule, so that the lead reads it
when it needs it. The dashboard does not print it. While the allowance or
its ledger is unreadable, they print instead that the lead makes no offer,
because `routine grant` refuses.

Rejected alternatives:

- **An item of the lead in place of the worker's item.** Its text has room
  for no values, and the status line would count the waiting worker as
  running.
- **The user's request for the work approves its launches.** An agent would
  then choose the size and the number of launches.
- **Only a request that names each input and limit approves a launch.** The
  two cases that led to this decision had no such request, so both
  questions would remain.

Consequence: one yes to an allowance covers many later launches. The amounts
have no total, so a repair loop can start many small launches. The notices
and the dashboard show each one. A project rule that names its own approval
for a launch keeps it.

## D8. Copied files, paid work and running workers

(Superseded by
[ADR 0022](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md), which keeps
the rule for copied files.)

- **Copied files.** A launch on another host often needs its files there
  first. A grant covers a copy of the launch's own scripts, settings and
  synthetic test data into a new private folder of the task on the target.
  The copy overwrites nothing and counts as `storageGB`. It is no live
  write. A copy of any other data, such as study data, needs its own yes.
  The folder stays on the target, because its deletion also needs a yes.
- **Paid work.** Paid means money, such as a cloud or API bill. Hours of a
  cluster allocation without a bill are not paid work. The time, CPU and GPU
  amounts limit them for each launch, and the worker reports its use. No
  total stops many launches from using up an allocation.
- **Running workers.** A repair changes the inputs, so its next launch needs
  a new grant, often for the same worker. When the allowance covers the
  launch, the lead does not ask. It records the use of the old grant, runs
  `routine grant` with a new key, and sends the printed lines to that
  worker. They count as in the brief. A grant from any other thread does
  not count.

## D9. Hook logs and planning folders of finished tasks

After its retrospective, a close-out deletes the hook logs and the planning
folder of each merged or accepted task without a question. The user decided
this because the question often had no effect: T3 Code's setting "Delete
merged worktrees" removes such files on its own, and ignored files do not
stop it.

The cleanup line of the `closeout` step lists the worktrees. It leaves out
the main checkout and each worktree of a cancelled task. When a folder holds
anything else, the worker keeps it and asks. All other logs and only copies
still need the user's yes, and the cleanup plan does not change.

T3 Code can delete a worktree before or during the close-out. The worker
reports it, drops an open question about its files, and goes on. When Git
still lists a worktree whose folder is missing, the plan keeps it, because
the folder can have moved with uncommitted changes.
