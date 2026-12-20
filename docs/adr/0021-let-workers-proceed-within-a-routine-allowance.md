# Let workers proceed within a routine allowance

A routine grant lets a worker start a CPU check without asking the
user twice. The
[user's decisions](https://github.com/aeghnnsw/cc-toolkit/issues/1137#issuecomment-7893750541)
define what a grant can cover.

## D1. One allowance per project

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

The lead reserves work for a task with `routine grant`. It copies the
printed grant word for word into the instructions from `brief`. The
task must serve the user's outcome. The allowance must include the
`--target` and the `--kind` of work (research, validation or confirmation).

Each launch must fit the grant for wall time, CPU cores, GPUs, new storage
kept and paid cost. The grant uses the allowance's `perLaunch` amounts
unless the lead requests less with `--amounts`. In either JSON object a
missing amount counts as zero. Paid work needs a positive `paidUSD`.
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

A covered launch needs no separate yes to proceed outside the sandbox,
even if the sandbox blocks it. Targets have no sandbox key. Host
permissions and classifier checks still apply. If the host declines, the
worker asks the user directly. A grant cannot serve as an approval relay.

The work must be reversible. It can write only in the worker's worktree,
the temporary folder or the target's own output. A grant never authorizes
live writes, publication, shared data changes, deletions, user or host
settings changes, plugin installs or merges. Existing hook blocks,
[limit approval and merge permits](0016-gate-the-automode-merge-on-a-verify-run.md#limit-approval)
still apply. Under the [cooperative agent threat model](0019-limit-the-safety-guard-to-mistakes-of-a-cooperative-agent.md),
the script checks the reservation. The worker checks each command.

## D4. Questions about a covered launch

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
