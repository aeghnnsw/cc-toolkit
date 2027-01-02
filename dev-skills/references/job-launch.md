# One job from selection to recovery

Append each command to `python3 <plugin-root>/scripts/job_submit.py`.
Run from the same project. Use `--host SSH_ALIAS` for a remote target.
Without it the commands run locally. Use a verified login for the named
system. The script checks system identity and reads the private list
again. A missing system needs setup. A temporary outage changes no grant.

## Slurm and PBS

- `probe SYSTEM NAME --account CODE --queue QUEUE` checks site evidence,
  activity, capacity, priority inputs and same-name jobs. For Slurm use
  the partition name. After submission add `--job-id ID` on the actual
  queue. Check the allocation and task scope separately. Unknown site
  access requires independent current evidence before `--site-confirmed`.
- Replace `probe` with `submit` and add
  `--minutes MIN --script ABSOLUTE_PATH --ready`. The script must already
  be on the target. Review the script, login environment and working
  directory. Use absolute paths. Request the measured resources in the
  script. Avoid conflicting settings, arrays, routing to other systems
  and nested submissions. This helper submits a single job with
  `sbatch` or `qsub`, setting account, queue, name and wall time.
  Remote submissions use the same login shell as the probe and watch.
- Use `--ready` only after the job rule, site, health, duplicate and
  readiness checks pass. Give `--owner LABEL` outside T3. The job name
  starts with a letter and has at most 15 letters, digits, underscores
  or hyphens. Use the same name for the same work on every system.

## EXX

Run `probe exx01 NAME --host exx01` with the chosen host. Check actual free
capacity. For direct use replace `probe` with `submit`. Add
`--book "4 cores GPU 0" --log NEW_ABSOLUTE_PATH` with the actual resources,
plus the script, minutes, owner and readiness options above. The Bash
script must use only those resources. The wrapper runs it with a timeout.

The private signup service varies by site. Use only a verified, user-owned
executable at `~/.config/cc-toolkit/exx-signup` that keeps its input
private. The plugin supplies no site credentials or service implementation.
The helper sends one JSON line on standard input with `signup` (the private
link), `system`, `name`, `minutes`, `resources` and `capacity`.
The adapter must check current availability, respect other reservations,
reuse any matching booking and confirm the exact slot for this job now.
Only exit zero with `confirmed` on standard output permits launch.
If the interface is unavailable, use the approved private site workflow
to sign up and confirm before direct use, or choose another system.
Reconcile uncertain bookings first. Never expose the link in tool logs.

## Watch and recover

Use the returned ID with `job_watch.py` and the same host and owner.
Pass the receipt's private `watch_state` path to `--state`. Reuse it for
handoffs. The watch records the current owner. The receipt records who
submitted the job. On EXX use `--kind process --quiet MIN PID=LOG`.
The wrapper writes the exit status to `LOG.exit`. Use new paths for both.
Add `--estimate ID=MIN` with the run time that you estimated. The user
sees the estimated finish in the lead dashboard.
For `--kind slurm` or `--kind pbs`, pick `--review ID=MIN` from the first
observed wait. Review a quick test earlier than a large parallel run.
The watch reports blockers and the chosen review once per pending period.
Change the delay to schedule another review from the same first wait.

`receipt NAME` retrieves the latest private attempt across worktrees.
A missing ID after an attempt can mean a lost reply. Reconcile by owner,
name, time and accounting before any new attempt. Look for equivalent
work outside the local record. Use a new name for a distinct run only
after resolving the earlier outcome and any retry approval.

For a recognized scheduler refusal, the receipt includes a safe
`rejection` reason. Check the site queue and accounting to confirm that
the scheduler accepted no job. Only then may the original owner correct
the request and submit with the same name and `--confirmed-rejection TIME`.
Copy `TIME` exactly from that receipt's `submitted_at`. All preflight
checks run again. A connection failure, conflicting ID or unrecognized
reply leaves the attempt blocked. Never rename the work to bypass it.

Only the owner with delegated system choice may switch a job that
cannot start. First verify the alternative. Check the original job's full
history, including requeues and array elements. Require proof of zero
starts. Use only a site operation guaranteed to withdraw while pending.
A status check followed by an unconditional cancel can stop running work.
Wait for the watch to report cancellation. Check final accounting again
for a racing start and confirm that the job cannot run. A cancellation
alone cannot prove zero starts. If a safe operation or evidence is
unavailable, keep watching and escalate.

For a verified withdrawal, pass `--withdrawal FILE` to the replacement
with the same name. Supply a private JSON record from that evidence.
Use the original receipt's `system`, `job_id` and `submitted_at`.
Add `checked_at` as Unix seconds within five minutes, `delegated` and
`pending_only` as true, `starts` as 0, `reason` as `cannot-start` and
`terminal` as `withdrawn`. The helper checks this attestation against
the receipt. It cannot establish site guarantees or cancel a job.
