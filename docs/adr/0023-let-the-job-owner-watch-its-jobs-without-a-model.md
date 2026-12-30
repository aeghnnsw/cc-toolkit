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
| Codex | One blocking command inside the turn, in one tool call | T3 Code offers Codex no `t3_background_wait`, so an ended turn would finish the task |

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
stop, or a restart, and no stored job event is reported as new.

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

The state file also names the job owner, by default the ID of its T3 thread,
and holds the output files and the quiet time. So `--show` can print the whole
watch command for another worker. A watch of another job owner is refused until
its command names the old job owner to take over from. The lock alone does not
prevent this case: a replaced worker can wake between two watches of the new
one.

The lock file holds the process ID of the watch. A stopped Codex turn can leave
its watch process, and that process can still print and store a job event that
no model reads. So a worker first runs the command with a limit of 1 minute
after a stop. Its end lists the earlier events.

## D5. Who detects a failure, and who retries

A retry inside a live process and the detection of a dead turn are different
things.

| Failure | Who detects it | Who retries |
| --- | --- | --- |
| The scheduler or its host does not answer | The job watch, while its process lives | The job watch, at each check, for up to 30 minutes |
| A provider error in a live turn | The host and T3 Code | The host, then T3 Code, a few times within seconds |
| The turn ended on a transient provider error | T3 Code ends the run as failed and wakes the lead | The lead, with `task retry` |
| The error does not clear, or is permanent | `task retry`, from the count or the error | Nobody. The lead makes a worker replacement |
| The turn of the lead failed | Nobody in cc-toolkit | T3 Code or the user must wake the lead |

A dead turn cannot retry itself, and the job watch cannot start a model. So the
lead is the live supervisor, and a worker survives a provider error only while
its lead can still wake.

`task retry` decides, and the lead does what it prints:

- It allows 5 provider retries in a row, after 1, 2, 4, 8 and 16 minutes. A
  failed run of 30 minutes or more starts the count again. A run that long shows
  that the provider worked in between.
- It takes only an error whose every word belongs to a known form of a provider
  error. A flag and a usage limit go to their own route. Any other text is
  unknown and goes to the user. A list of forbidden words would let a flag in
  new words pass. The cost is a question to the user for a new wording.
- The delay uses no model. The lead sets one wake with `schedule_task` of type
  `once` and ends its turn. In a test, the wake started an idle thread 0.4
  seconds after its time, ran once, and a repeated call with the same
  `clientRequestId` made no second task. A due line of `start` replaces a lost
  wake.
- The same failed run counts once. A wake before its time, an old wake, and a
  run of a replaced worker change nothing. The message has one
  `clientRequestId`: in a test, two calls of one session gave one message.
- After the last provider retry, or at once after a permanent error, it prints
  the steps of a worker replacement. After 2 worker replacements, the task
  waits on the user. When the user fixed the error, such as a login, `--fixed`
  resumes the same worker.

The replaced worker keeps its pin until the task ends, because the state files
can be in its worktree. The lead gets no message when the new job watch starts,
so it does not settle the replaced worker earlier. A replaced worker never gets
a task again, because its old command could take the jobs back.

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

- **A retry loop in the worker or in the job watch.** Neither lives after the
  turn that holds it failed.
- **A sleep or a poll in the turn of the lead.** It costs model calls, and the
  user cannot write to the lead in between.
- **A lock without a job owner.** Nobody holds the lock between two watches.

## Consequences

- A restart of T3 Code stops the job watch. T3 Code wakes or resumes the
  worker, which starts the watch again. The script first reads which jobs
  ended in the meantime.
- Nobody watches while T3 Code is down.
- A Codex worker reads a queued message only after its turn, so an open job
  watch can delay it.
- A Codex worker calls its model each time that its tool returns. With a wait
  of 60 seconds, a worker called it about once a minute. One tool call that
  repeats the wait took one call for 12 minutes. The job rule gives this form.
- A provider error can end the turn of a Codex worker and stop its job watch.
  After a provider retry, the same command finds what ended in the meantime.
- Each provider retry wakes the lead twice: at the failure and at the due time.
  Only a change to T3 Code could avoid this.
- A lead whose own turn failed retries nothing. Its due lines hold the open
  provider retries until T3 Code or the user wakes it.
- A worker replacement works only on the machine of the state files. The script
  refuses a new worker on another machine.
- A worker that does not follow the job rule can still submit a job again. The
  script can refuse a watch, not a submission.
- No Codex worker finished a job of more than 2 hours with one wake of the
  lead yet. The longest measured wait in one tool call is 12 minutes.
- Reconsider the service if jobs end or get stuck unseen during a restart or
  while T3 Code is down.
