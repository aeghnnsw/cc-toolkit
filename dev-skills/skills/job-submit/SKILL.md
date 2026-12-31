---
name: job-submit
version: 1.0.0
description: Choose resources, submit and reassess remote compute jobs on EXX, OSC Cardinal or Ascend, and ALCF Polaris. Use for project access setup, CPU and GPU sizing, Slurm and PBS queues, and stalled jobs.
---

# Job submission and resource selection

Follow the [job rule](../../references/compute-jobs.md) for runtime,
reviews, limits, ownership and retries. Use the task's narrower scope.
Every agent can use this skill.

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/job_submit.py"` from the project
with one command below. Use `COMMAND --help` for its arguments.

## Setup

Run `list` first. For a new project or a change, ask which systems and
accounts this project can use. Show the proposed list. After confirmation,
replace it with `setup SYSTEM[:ACCOUNT] ...`. List each allowed EXX host
separately. Repeat a scheduler name for each allowed account. Use
`setup --clear` to revoke all access. Worktrees share this private list.

For EXX, ask the user to enter the HTTPS signup link at the private
terminal prompt or supply it through private standard input. Keep it out
of chat, command arguments, Git and logs. Use `--keep-link` to reuse it.
Offer `reminder`. Show the resolved path and text. Only after separate
approval run `reminder --approved`. Report the available systems and
stop if the task is setup only.

## Choose and run

1. Check `list` and [system notes](../../references/job-systems.md).
   Exclude unlisted systems and accounts. Check current allocation, data
   location, software and memory fit. Ask before moving study data.
2. Use a prior run or a short measured pilot. Run `pilot` with the CPU
   seconds, elapsed seconds, allocated cores, completed units and each
   GPU's mean busy percentage. Compare throughput, idle devices and
   node hours at different sizes. Use the smallest request that meets
   the goal. Keep CPUs for input and communication where they help.
3. Choose a unique name for the work. Keep it across systems. Check
   `receipt NAME` and look for equivalent work, including other names,
   machines and manual submissions. Run `probe SYSTEM NAME` with the
   target options before choosing. Compare current health, similar starts
   and [relative priority](../../references/job-priority.md). A full queue
   can make progress. Idle GPUs can coexist with a blocked queue.
4. Choose for time to useful results, including setup, wait and run time,
   and allocation cost. A clear fit needs no exhaustive ranking. When
   authorized, proceed with [submission](../../references/job-launch.md).
   Refresh old evidence. Resolve unknown permission or duplicate state first.
5. Watch as the job owner with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/job_watch.py" --help`
   and the job rule. For queued jobs use `--review JOB=MIN` for a useful reassessment
   time. Check the cause on an event. A healthy queue can take hours.
   Delay alone gives no permission to cancel or switch.
