# Let the project lead own the batch cleanup

> **Superseded in part (2026-12-20, issue #1154).** A settled worktree
> with ignored logs stays. Read [Ignored logs](#ignored-logs).

> **Superseded in part (2026-12-23, issue #1191).** A close-out also deletes
> the hook logs and planning folders of finished tasks. Read
> [ADR 0021, D9](0021-let-workers-proceed-within-a-routine-allowance.md#d9-hook-logs-and-planning-folders-of-finished-tasks).

[ADR 0008](0008-keep-project-lead-state-in-a-cli.md) put batch rules of
t3-project-lead into repo-cleanup: session logs do not keep the worktree of
an accepted task
([#610](https://github.com/aeghnnsw/cc-toolkit/issues/610)), a batch
close-out removes the worktrees of its verified tasks
([#639](https://github.com/aeghnnsw/cc-toolkit/issues/639)), and a run waits
for the window end and runs the plan again without asking (#610). Costs:

- The release rule of #639 read the task state and the close-out start only.
  In [#744](https://github.com/aeghnnsw/cc-toolkit/issues/744), a close-out
  marked REMOVE the worktree of a verified close-out worker whose item still
  waited on the user. A
  [#663](https://github.com/aeghnnsw/cc-toolkit/issues/663) comment reported
  the same gap earlier.
- At close-out time, each worker of the batch was unsettled and pinned, so
  neither repo-cleanup nor T3 state could tell a finished worker from one
  that still worked.
- The wait-and-rerun step ran also in a standalone run.
- The user asked that the batch cleanup come with the project lead, and that
  repo-cleanup be reverted to a standalone cleanup.

Decisions:

1. **repo-cleanup reads no batch state.** It drops the #610 and #639
   releases and the wait-and-rerun step. It keeps only keep-only evidence: a
   worktree that holds a lead state (#543), a worktree that a task that is
   not `settled` records (#575), and a worktree of an unsettled T3 thread
   (#578). A rule of this kind can only change REMOVE to KEEP.
2. **A generic `--ended <path>` option.** The caller states that each
   session in the worktree has ended. Session logs and Antigravity
   conversations then do not keep it. Every other rule still applies. A path
   that is not a worktree that Git lists, the main checkout, and the current
   worktree change nothing, and the plan names such a path in one `KEEP`
   line of the kind `ended`.
3. **The lead settles the batch's workers before the close-out.** A worker
   with a waiting item stays unsettled, so its worktree stays. The reason for
   the old order, that the close-out reads the workers' sessions, does not
   need it: a `settled` thread stays readable, and its session logs stay on
   disk (`retro_sessions.py --worktree`).
4. **The lead names the ended worktrees.** The `closeout` step lists each
   worktree that only `settled` tasks record and that Git still lists. The
   close-out worker drops each path that an unsettled T3 thread uses, also a
   `delegate_task` thread, and runs repo-cleanup with `--ended` for the
   rest.
5. **No wait.** A kept worktree waits for the next close-out or a later
   repo-cleanup run.

Decisions 1, 2, and 5 change repo-cleanup
([#819](https://github.com/aeghnnsw/cc-toolkit/issues/819)), and with them
the close-out rule of the `closeout` step: the close-out acts only on the
plan's REMOVE lines. (Superseded in part by
[ADR 0021, D9](0021-let-workers-proceed-within-a-routine-allowance.md#d9-hook-logs-and-planning-folders-of-finished-tasks).)
Decisions 3 and 4 change t3-project-lead
([#820](https://github.com/aeghnnsw/cc-toolkit/issues/820)), and need
`--ended`. Until decisions 3 and 4 are in place, a close-out keeps the
worktrees of its batch, because their tasks are not `settled` while it runs.
A later close-out or a standalone run removes them. (Superseded by #820 on
2026-12-04: decisions 3 and 4 are in place, so a close-out removes the
worktrees of the batch's settled tasks. Superseded in part by
[Ignored logs](#ignored-logs).)

Rejected alternatives:

- **Remove the #543 and #575 rules too, with a keep file that the lead
  writes.** A full revert, but a new file contract, and the lead change
  would have to land first.
- **Keep today's order and prove that each worker is finished.** T3 state
  cannot show it while every worker is unsettled and pinned.
- **A lead-owned cleanup with no repo-cleanup run.** The lead would copy the
  branch, folder, and issue checks.
- **Drop the #578 T3 rule.** An unsettled top-level thread outside a lead
  would have only the 60-minute window again.
- **`git worktree lock`.** Codex keeps the Git common folder read-only, and
  the Claude Code sandbox blocks writes to the admin folder of another
  worktree.

Consequences:

- A worktree that only session logs keep stays until a run after its
  60-minute window ends. The plan reason gives the time, and no run waits
  for it.
- The worker of a verified task keeps its worktree through the close-out of
  its batch until track 2 settles it first.

## The T3 check keeps each worktree of an unsettled thread

The close-out rule of decision 1 dropped one step of the old rule: ask first
for an item that an unsettled T3 thread outside the batch uses. The cleanup
plan sees only top-level threads through the `t3` CLI (#578). So a pinned
`delegate_task` thread that no lead state records, idle for 60 minutes on a
merged and clean branch, gets a REMOVE line, while its thread can still wait
on the user, as in #744.

For decision 4, the close-out worker already lists each unsettled thread with
its `worktreePath` just before repo-cleanup. So it also removes no linked
worktree that such a thread uses, and nothing in it, and reports the
worktree as kept. The close-out rule acts on the plan's REMOVE lines other
than those. The main checkout is left out: a thread in it would otherwise
keep every worktree and folder under it. The worker asks the user nothing,
and a later run removes the worktree after the thread is settled.
(Superseded in part by [Ignored logs](#ignored-logs).)
Asking first was rejected: one close-out waited about 7
hours for such answers (#639).

The `closeout` step prints the list only when no task of the batch has a
settle due, and `task add --kind closeout` refuses until then: a list made
before the settles leaves out the batch's worktrees.

## Ignored logs

`--ended` still dismisses evidence of an active session. It cannot show
that another copy of a log exists. The plan keeps a worktree with ignored
log files even after the thread settles. The same check protects planning
folders the plan can remove independently. The close-out reports the
`KEEP` line. See [ADR 0021](0021-let-workers-proceed-within-a-routine-allowance.md#d6-ignored-logs).
