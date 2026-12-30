# Let the job owner watch its jobs without a model

The worker that owns a compute job watches it with a shipped script, and no
model runs while it waits. It wakes the project lead before its task ends only
with an early question. No service on the host watches jobs.

## Context

Workers and leads watched jobs with model calls and messages. One week of two
projects, with 958 sessions, showed the cost. Tokens are weighted by price, so
a cached input token counts 0.05.

- Watching jobs took about 16% of the weighted tokens of one project and 7% of
  the other.
- In one project, 383 job messages woke an idle worker, and 290 of these wakes
  led to no action. The lead woke 162 times only for an accepted, started or
  running job.
- Five jobs waited 25 to 27 hours in a queue that could not start them, and
  nothing reported it.
- One worker saw eight ended jobs 11 to 27 minutes late, because its wait did
  not return when a job ended.
- No job was lost because its worker reached a lifetime limit.

## D1. The job owner holds the job watch

Each compute job has one job owner. The script asks for the state of all its
open jobs at once and ends at the first job event. It covers a job on a
scheduler and a process on a host without one, because both are compute jobs.
A worker sends no job message to another worker.

A task with an open compute job is not finished. When the lead cancels such a
task, another worker first becomes the job owner, or the job is stopped.
`task cancel` refuses without `--jobs`, because a cancelled worker can no
longer watch anything.

## D2. How each host waits

T3 Code finishes the task of a delegated worker when its turn ends, and that
wakes the lead. It also settles the worker at once, unless its thread is
pinned, and settling stops its background commands. A marked wait prevents
both. (The limit of 7 days without activity is only for threads that the user
started.) The hosts wait in different ways:

| Host | Job watch | Why |
| --- | --- | --- |
| Claude Code | A background command, marked with `t3_background_wait`; then the turn ends | The mark keeps the task open. The command can run for 2 hours at most |
| Antigravity | Like Claude Code; its time limit is not measured | T3 Code offers it the same mark |
| Codex | One blocking command inside the turn | T3 Code offers Codex no `t3_background_wait`, so an ended turn would finish the task |

A watch that reaches its time limit starts again. This costs one short wake.

## D3. When the lead wakes

The lead wakes when the task ends, and for an early question. A failed job is
no early question while its job owner can repair it.

An early question is one message to the lead's thread, and the job watch goes
on, so the other jobs keep their job owner. A Codex worker reads the answer
only between two commands. So it watches with a short time limit until the
answer comes.

## D4. What the script remembers

A state file keeps the reported job events and the times when the script first
saw each job wait or run. So the same command can start again after an event, a
stop, or a restart, and no job event is reported twice.

The script prints a job event first and stores it after that. At each later
end, it also lists the earlier events. The other order could lose an event
when a restart comes between the two.

One failed check is no job event, because short outages are normal. The first
check of a new state file is an exception: it must succeed, so that a wrong
host or a sandbox shows at once. A job counts as unknown only after two checks
in a row, because the Slurm history can lag.

A process on a plain host has no history. The script compares its start time,
so that a later process with the same ID is not taken for the job. It reads the
exit status from a file that the start command writes.

## Rejected alternatives

- **A service on the host that polls and sends one message for each event.** It
  survives a restart of T3 Code. But it runs all the time with the user's
  cluster logins, needs its own setup on each machine, and can send nothing
  while T3 Code is down. The measured week showed no lost job that would
  justify it.
- **Rules without a script.** They save about half as much and find no stuck
  job.
- **Scheduled turns that check the jobs.** Each check is a model call.
- **Job messages to the lead in batches.** The lead still wakes for messages
  that need no decision.

## Consequences

- A restart of T3 Code stops the job watch. T3 Code wakes or resumes the
  worker, which starts the watch again. The script first reads which jobs
  ended in the meantime.
- Nobody watches while T3 Code is down.
- A Codex worker reads a queued message only after its turn, so an open job
  watch can delay it.
- Reconsider the service if jobs end or get stuck unseen during a restart or
  while T3 Code is down.
