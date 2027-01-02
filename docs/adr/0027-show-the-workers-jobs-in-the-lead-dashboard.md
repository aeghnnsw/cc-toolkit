# Show the workers' jobs in the lead dashboard

The user wants to see which compute jobs run, which wait, and when they
should finish. Only the dashboard shows this. The project lead reads no job
status and wakes for none.

## The job watch writes the section

The [job watch](0023-let-the-job-owner-watch-its-jobs-without-a-model.md)
already checks each open job every 2 minutes without a model. It saves what
it saw in the lead folder and updates the Jobs section of the
[lead dashboard](0008-keep-project-lead-state-in-a-cli.md#lead-dashboard).
It asks the scheduler for more fields in its existing calls and adds no call,
because [Slurm](https://slurm.schedmd.com/squeue.html) warns against repeated
`squeue` calls from scripts.

The job data stays out of the lead state. The step script renders the section
from the same saved data, so a save of the lead keeps it. Both writers use the
lock of the lead folder. When it is busy, the watch skips the update until its
next check. After its last check, it tries for a few seconds. A failed update
of the section never ends a watch. The watch replaces only this section,
because workers on another host can have another plugin version.

## Which jobs it shows

The section shows the jobs whose job owner is a worker of this lead. The
thread ID of the job owner links each job to its task. Jobs that the user
starts by hand and jobs of other leads do not appear. `squeue --me` also
lists jobs of other projects, and nothing in it names the project.

It shows only running and waiting jobs. An ended job leaves the section at the
check that finds its end, also when it failed. The job owner still gets that
job event and acts on it. A job whose state cannot be read is not known to have
ended, so it stays as unknown until its job owner resolves it or its task ends.
The job owner resolves it with an option of the watch.

## Times

- The estimated finish is the actual start plus the run time that the job
  owner estimated. The job owner gives it once. The
  [job rule](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md)
  already requires the estimate.
- The time limit has its own column. Slurm calculates the future end of a job
  from the limit, so that end is no estimate.
- A waiting job shows no start time. [OSC](https://www.osc.edu/supercomputing/batch-processing-at-osc/monitoring-and-managing-your-job)
  calls its start estimates "not at all accurate except for the highest
  priority job in the queue".
- A missing value shows as unknown.

## Rejected alternatives

- **The lead updates the jobs.** Each update wakes a model.
- **A service on the host.** It repeats the checks and runs all the time with
  the user's logins on those systems.
- **A separate jobs page.** One writer is simpler, but the user wants the jobs
  in the dashboard.
- **Ended jobs for 24 hours.** The user wants only running and waiting jobs.
- **An estimate from job progress.** Each job script would have to print its
  progress in a fixed form. It can be added later.

## Consequences

- Nobody updates the section while no watch runs. So it shows the time of the
  last check and the time after which the rows can be old.
- T3 Code does not follow file changes. An open dashboard can need **Refresh
  workspace files**.
- A watch in a sandbox that cannot write the lead folder shows no jobs.
- The saved data is on one machine. Jobs of a worker on another machine do not
  appear.
- The estimated finish does not follow a slow job. After that time, the
  section says that the job is later than estimated.
