# Ask the user only before jobs longer than 24 hours

> **Superseded in part (2026-12-31, issue #1224).** Two job actions need
> no separate approval. Read [Signup and withdrawal](#signup-and-withdrawal).

A worker decides by itself about each compute job of up to 24 hours. Only a
longer job needs the user's yes. This replaces the routine grants of
[ADR 0021](0021-let-workers-proceed-within-a-routine-allowance.md).

## Context

The routine allowance was meant for production runs. A lead reserved a
grant before a worker could start any job, and the grant counted launches.
The three project ledgers held 35 grants. None asked for more than 90
minutes, and 33 asked for 30 minutes or less. The highest use was 1.8 CPU
core hours and 0.11 GPU hours. So the grants controlled only small debug
jobs. A failed capacity check used up a launch, a repaired run was refused,
and a private software install needed its own question. Some questions
waited for hours on the user.

The user decided that repairs are normal work, that small jobs never wait,
and that only very long jobs need approval. Jobs in between need a careful
review of their efficiency, not of their cost.

## D1. The job rule

One file, [compute-jobs.md](../../dev-skills/references/compute-jobs.md),
holds the rule. A compute job is a
computation, not each shell command. The estimated run time of one job
decides:

| Run time | Before the start |
| --- | --- |
| Up to 4 hours | Nothing |
| More than 4 and up to 24 hours | A double check |
| More than 24 hours | A double check, then one question to the user |

The double check is a review by a separate read-only agent. It asks if the
job is useful, if a smaller job gives the same answer, if it can run faster,
and if a measured test shows full use of the CPUs and GPUs. The worker sets a
time limit on each job, so that a wrong estimate cannot turn a small job into
a long one.

A retry starts the same work again after it started and failed, with nothing
changed. It matters only above 24 hours, where it needs a new yes. A repaired
run, a debug run, a capacity check or a software install needs no yes of its
own. Installs include those into shared environments and those with admin
rights. Plugin installs change agent settings, so the rule for settings still
covers them.

Live writes, publishing, shared data changes, copies of study data,
deletions, merges and settings changes keep their own approvals.
(Superseded in part by [Signup and withdrawal](#signup-and-withdrawal).)

## D2. Job limits in place of grants

The allowance file `routine.json` stays as a short list of job limits: the
targets, the CPUs, GPUs and storage of each job, and the number of
concurrent jobs. The user sets it with `routine set`, as before. A worker
asks before it exceeds a limit. A project without the file has no job limits.

The script has no `routine grant` and no `routine use`. It reads no ledger
and leaves the old ledger files on disk. It still reads an old allowance
file and ignores its kinds, retries, wall time and paid amount.

When the file cannot be read, a limit can be unknown. Then a worker asks
before each job of more than 4 hours, and smaller jobs go on.

## D3. No rule about money

The lead and automode texts name no cost, because cost depends on the
cluster or service of each project. A project that needs such a rule states
it in its own instructions.

## D4. Where the rule is checked

`dispatch` prints the rule, and the lead hook refuses a worker brief that
lacks a sentence of it. A close-out brief is exempt, because that worker
starts no compute job. matt-automode names the same file. No script checks
an estimate, or whether a run is a repair: the worker judges both.

## Rejected alternatives

- **Keep grants for jobs of more than 4 hours.** The script would then
  still reserve concurrent places. No recorded job was that long, and the
  lead would keep steps that never helped.
- **Count retries but not repairs.** Each launch would still need a record
  and a judgment, also for a job of three minutes.

## Consequences

Workers count the running jobs themselves. Two workers that start at the
same moment can exceed the concurrent limit by one job. No total stops many
small jobs from using up a cluster allocation.

## Signup and withdrawal

Direct use of EXX needs a confirmed slot to avoid conflicts. An agent may
sign up for its own job without a separate question. For a job that cannot
start, the job owner may change systems if the task leaves that choice to
the owner. To prevent duplicate execution, the owner must prove the job
never started, withdraw it only while pending and confirm both facts
before replacing it. [ADR 0025](0025-check-queue-health-before-submission.md)
gives the conditions. All other approvals and job limits still apply.
