# Check queue health before submission

A system can have idle GPUs while jobs like ours wait for hours. Another
can have every GPU in use and start similar jobs within minutes.

The skill will use shared scripts for repeatable work. Before submission,
the scripts check for duplicates and report current access, queue activity
and resource availability. They show when they checked and what they
could not verify. Temporary problems do not change the
[project system list](0024-require-a-project-system-list.md).

The agent chooses a suitable system. It considers data and software
readiness, time to useful results and allocation cost. Scripts can
summarize CPU and GPU use from earlier runs or a short pilot. The
agent uses those measurements to decide whether more resources help.
It can choose a clear fit without ranking every system.

## How priority informs the choice

Use scores only within one scheduler and job class. Before submission,
estimate relative priority for the proposed account, queue and request.
After submission, read the job's actual fields. Report `unknown` for a
calculation with missing, stale or unsupported inputs or rules. Compare
systems by queue health, recent starts of similar jobs and expected time
to results. No score guarantees a start.

- **OSC Cardinal and Ascend.** [Slurm](https://slurm.schedmd.com/priority_multifactor.html)
  uses `site + sum(weight × factor) − nice`. Factors include eligible
  age, account association, partition, quality of service, fair share,
  job size and resources. Read weights with [`sprio -w`](https://slurm.schedmd.com/sprio.html)
  and pending job components with `sprio -l -j ID`. Partition tiers and
  [resource fit](https://www.osc.edu/supercomputing/batch-processing-at-osc/scheduling-policies-and-limits)
  also affect which job starts.
- **Polaris.** [ALCF](https://docs.alcf.anl.gov/polaris/running-jobs/)
  routes production jobs by node count and wall time. A negative project
  balance gives lower priority in backfill queues. Some queued jobs do
  not accrue score. Read `job_sort_formula`, queue settings and job fields
  with [`qstat`](https://help.altair.com/2024.1.0/PBS%20Professional/PBSReferenceGuide2024.1.pdf#page=212)
  (`-Bf`, `-Qf` and `-f ID`, respectively). The
  [PBS sorting formula](https://help.altair.com/2024.1.0/PBS%20Professional/PBSAdminGuide2024.1.pdf#page=166)
  gives a score within a job class. The job's `Priority` field alone
  does not give that score.

### Observations from “Cardinal usage and queue delays”

On 2026-12-29 the thread reported zero fair-share weight on both OSC
systems. Eligible age added at most one million points over 30 days.
That could not close the reported 25-million-point account gap on Ascend.

The 2026-12-31 Polaris snapshot showed `base_score + score_boost` plus
each enabled term below. Here `t` is eligible time and `w` is requested
wall time, both in seconds. `p` is project priority and `n` is node count.
Recheck the formula and coefficients before use.

| Enabled term | Observed calculation |
| --- | --- |
| `enable_wfp` | `100000 × t² × p × n / (560 × min(max(w, 21600), 43200))` |
| `enable_backfill` | `min(50, t / 84600)` |
| `enable_fifo` | `t / 1800` |

## Submission and direct use

Use scripts for signup, submission and recording the job ID wherever the
site supports it. The shared [job rule](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md)
needs to distinguish submission from direct use.

- On OSC and Polaris, submit to a working queue even when all suitable
  nodes are busy. Waiting outside the queue can delay the job.
- On EXX, check for free resources and respect existing signups. The
  agent may sign up for its own job without a separate question. Confirm
  the slot before starting. This exception covers only that signup.

## When to reconsider

The [job owner](0023-let-the-job-owner-watch-its-jobs-without-a-model.md)
decides when to reassess. The existing job watch checks for events without
calling a model. An hour can be too long for a quick diagnostic and normal
for a large parallel run. A delay alone gives no reason to cancel a job.

If a job cannot start and the task leaves system choice to the owner,
the owner can switch to another eligible system without asking. A job
can start during the switch or return to the queue after running. The
owner must verify that the job never started, withdraw it only while
pending and confirm withdrawal before submitting a replacement. If the
state is unclear, resolve it first. Existing job limits still apply.
