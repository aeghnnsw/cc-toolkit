# Compute jobs

t3-project-lead copies the rule below into each worker brief, and
matt-automode follows it. The [job length decision](https://github.com/aeghnnsw/cc-toolkit/blob/master/docs/adr/0022-ask-the-user-only-before-jobs-longer-than-24-hours.md)
gives the reasons.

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
Before each job, check for free capacity and for a duplicate.
When the target is busy or a duplicate runs, wait.
When it is unclear whether a job started or ended, find out before you start it again.
When the project has job limits, stay within them, and ask before you exceed one.
A job or a software install that needs no yes also needs none to run outside the sandbox.
You may copy the job's own scripts, settings and synthetic test data into a new private folder on the target.
This rule permits no live writes, publishing, shared data changes, copies of study data, settings changes, plugin installs, merges or deletions.
