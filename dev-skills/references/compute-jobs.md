# Compute jobs

t3-project-lead copies the rule below into each worker brief, with the path of
the plugin in place of `<plugin-root>`, and matt-automode follows it. The
[job length decision](https://github.com/aeghnnsw/cc-toolkit/blob/master/docs/adr/0022-ask-the-user-only-before-jobs-longer-than-24-hours.md)
and the [job watch decision](https://github.com/aeghnnsw/cc-toolkit/blob/master/docs/adr/0023-let-the-job-owner-watch-its-jobs-without-a-model.md)
give the reasons.

## Job rule

A compute job is one start of a computation, such as a training run, a simulation, a data check or a test run, or one submission to a scheduler.
Other commands are no compute jobs.
Estimate its run time, and set the job to stop by itself after 4 hours, after 24 hours, or after the longer run time that the user approved.
Up to 4 hours: start it without asking and without a review.
More than 4 and up to 24 hours: get a double check, then start it without asking.
More than 24 hours: get a double check, then ask the user once and show its result.
For a double check, a separate read-only agent reviews the job before it starts.
It checks that the job moves the project forward and that no smaller job gives the same answer.
It checks if the job can run faster, and if a short measured test shows full use of the requested CPUs and GPUs and supports the time estimate.
Fix what the double check finds.
If the job is not useful, do not run it, and report that.
Repeat the double check only when the job plan changes.
A retry starts the same work again after it started and failed, with nothing changed.
A repaired run, a debug run, a capacity check or a software install is no retry and needs no yes of its own.
This includes an install into a shared environment or with admin rights.
A yes to a job of more than 24 hours also covers repaired runs of the same work, but no retry.
A change that can alter the scientific result, such as another model or other data, is new work: ask only when the user's outcome does not cover it.
Before each job, check capacity and look for a duplicate.
Wait for a duplicate to finish and check its result before doing more work.
For remote jobs, use the job-submit skill of dev-skills when available. Recheck the project system list, account and site access before each start or submission.
Require free resources before direct use. On a working scheduler, submit even when all suitable nodes are busy.
On EXX, respect existing signups. You may sign up for your own job without asking. Always confirm the reservation before starting.
When it is unclear whether a job started or ended, find out before you start it again.
When the project has job limits, stay within them, and ask before you exceed one.
A job or a software install that needs no yes also needs none to run outside the sandbox.
You may copy the job's own scripts, settings and synthetic test data into a new private folder on the target.
Except for the EXX signup and pending withdrawal specified here, this rule permits no live writes, publishing, shared data changes, copies of study data, settings changes, plugin installs, merges or deletions.
You are the job owner of each job that you start, or that the lead gives you, until the job ends. Only its job owner watches a job.
A task with an open job is not finished.
Send no message that a job was accepted, started or finished, neither to the lead nor to another worker.
Watch your open jobs with python3 <plugin-root>/scripts/job_watch.py for Slurm, PBS and processes on a host without a scheduler. Read its --help first.
Give the run time that you estimated for each job once with --estimate JOB=MIN. The watch then shows its estimated finish to the user in the lead dashboard.
Choose when to reassess each pending job with --review JOB=MIN. Delay alone never justifies withdrawal.
Only the job owner may switch systems without asking, and only if the task delegates that choice and the job cannot start.
Prove the job never started. Use a scheduler operation that withdraws it only while pending. Then confirm withdrawal and no prior start before submitting a replacement.
If any check is uncertain, resolve it first. Apply all job checks to the replacement.
In Claude Code, run it in the background with a timeout of 7200000 ms, mark it with t3_background_wait when you have that tool, and end your turn.
In Antigravity, do the same without the timeout.
In Codex, run it as one blocking wait in your turn, and do not end your turn while a job is open.
In Codex, wait for it with one tool call, because each return of a tool needs a new model call. Start it with exec_command, then run one exec cell with the first line // @exec: {"yield_time_ms": 3600000} that repeats write_stdin with empty chars and yield_time_ms 300000 until the result has an exit_code. When the cell yields early, continue it with wait and yield_time_ms 3600000.
When it ends, handle each event, then run the same command again while a job is open, also after a restart of T3 Code or a turn that stopped on a provider error.
Report once, when the task is done.
Wake the lead earlier only for a decision that you cannot make: a queue change outside this brief, the same failure after a fix, more compute than approved, or a login that only the user can give.
Ask for it with one message to the lead's thread with t3_thread_send, and keep the watch. In Codex, watch with --limit 10 until the answer comes, because you read it only between two commands.
