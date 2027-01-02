#!/usr/bin/env python3
"""Watch the open compute jobs of one job owner without a model call.

The watch checks all jobs every 2 minutes or sooner for a review. It prints nothing until it ends,
and it ends on the first event. --help lists the events and how each host
waits for the command.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time

from dev_skills_lib import schedulers
from dev_skills_lib.watch import Refused, Watch, show

HELP = """\
The watch ends, with one line for each event, when:
- a job finished, failed, was cancelled, or is unknown
- a job waits for a reason that cannot clear by itself, such as a hold
- a job is still pending at its review time (default: 6 h)
- a running job wrote nothing to its output file for --quiet minutes
- the jobs could not be checked for 30 min, or the login was refused
- --limit minutes passed ("Still waiting")

Handle each event, then run the same command again. Leave a job in the list
after its end: the state file keeps each reported event, and no stored event is
reported as new. Add a new job to the list at any time. The first check also
reads the history, so it finds an end from before the start.

Use --review 101=15 for a review after 15 minutes from the first observed
wait of job 101. The watch saves the delay and reports the review once.
Change the delay to schedule another review from the same first wait.
A delay alone gives no reason to withdraw a job.

Use --estimate 101=300 when you expect job 101 to run for 5 hours. Give it once:
the state file keeps it. Each check then also updates the Jobs section in the
dashboard of your lead, without a message. The estimate of a whole array runs
from its first start to its last end. An estimate is not the time limit.
An unknown job stays in that section. When you found out what happened to it,
run the same command once with --resolved JOB.

A process on a host without a scheduler has no history. Start it like this. It
makes a new folder for the output, so it replaces no file, and it prints
<ID>=<absolute path of run.log> for --kind process:
  dir=$(mktemp -d "<absolute folder of the job>/run.XXXXXX") && {
    nohup bash -c '{ <command>; } > "$0/run.log" 2>&1; echo $? > "$0/run.log.exit"' "$dir" > /dev/null 2>&1 &
    echo "$!=$dir/run.log"; }
The watch reads the exit status from run.log.exit. Without that file, it says
that the exit status is unknown: read the output. A system uses an ID again, so
watch a new process with a new state file. ps must be able to run. When a
sandbox blocks it, the watch stops at once and says so. This text gives no
permission for a run outside the sandbox: the usual approval applies.

How to wait:
- Claude Code: run the command in the background with a timeout of 7200000 ms.
  Mark it with t3_background_wait when you have that tool. End your turn.
- Codex: run the command as one blocking wait in your turn. Each return of a
  tool needs a new model call, so wait in one exec cell with a yield_time_ms of
  3600000 that repeats write_stdin with a yield_time_ms of 300000 until the
  command ends. Do not end your turn.
- Another host with t3_background_wait, such as Antigravity: as in Claude Code.
  Its time limit for a command is not known. After an early stop, run the
  command again.
T3 Code settles a delegated worker when its turn ends without a marked wait,
unless its thread is pinned. That stops its background commands.

After a stop:
- When your turn or its command stopped, for example on a provider error, submit
  no job again. Run the same command once with --limit 1. It lists each event
  that the stopped turn can have missed. Handle an event once, also when it
  comes twice. Then run the same command again.
- A stopped turn can leave its watch process. The next watch is then refused and
  names the process. Stop only that one.
- To take over the jobs of another job owner, run --state FILE --show first. It
  prints the reported events and your full command, with --take-over. From then
  on, the old job owner is refused. This works only on the machine of the state
  file. When it is unclear whether a job was submitted, find out first.

Watch only your own jobs. Use one state file for each host and kind, in a folder
that Git ignores or outside the repository. Give each element of an array as
its own ID, such as 123_4, to get an event for each; the ID of a whole array
gives one event, when all its elements ended.

Exit status: 0 when the watch ended as above, 2 when it could not start.
"""


def minutes(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("give at least 1 minute")
    return value


def job_minutes(text):
    job, _, delay = text.partition("=")
    return job, minutes(delay)


def parser():
    result = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    result.add_argument("--kind", choices=sorted(schedulers.KINDS),
                        help="process: an ID from the process list of a host without a scheduler")
    result.add_argument("--host", default="", help="the SSH host of the jobs; without it, this machine")
    result.add_argument("--state", required=True, metavar="FILE", help="keeps the reported events of these jobs")
    result.add_argument("--quiet", type=minutes, metavar="MIN",
                        help="the longest normal time without output; needed when a job has an output file")
    result.add_argument("--review", action="append", type=job_minutes, default=[], metavar="JOB=MIN",
                        help="review a pending Slurm or PBS job after MIN minutes. Repeat for other jobs")
    result.add_argument("--estimate", action="append", type=job_minutes, default=[], metavar="JOB=MIN",
                        help="your estimate of the run time of a job in minutes, from its start to its end, for the "
                             "dashboard of your lead. Repeat for other jobs")
    result.add_argument("--resolved", action="append", default=[], metavar="JOB",
                        help="you found out what happened to this unknown job. Takes it off the dashboard")
    result.add_argument("--limit", type=minutes, default=110, metavar="MIN",
                        help="end after this time without an event (default: 110; stay below 120 in Claude Code)")
    result.add_argument("--owner", default=os.environ.get("T3CODE_THREAD_ID"), metavar="LABEL",
                        help="the job owner; default: this T3 thread")
    result.add_argument("--take-over", metavar="OWNER", help="become the job owner in place of this one")
    result.add_argument("--show", action="store_true",
                        help="print the job owner, a running watch, the reported events and the full command, and end")
    result.add_argument("jobs", nargs="*", metavar="JOB[=FILE]",
                        help="a job ID, and the absolute path of its output file on the host")
    return result


def main(argv=None, clock=time.time, sleep=time.sleep):
    options = parser()
    args = options.parse_args(argv)
    if args.show:
        try:
            print("\n".join(show(args.state, os.path.abspath(__file__), args.owner,
                                  os.environ.get("T3CODE_THREAD_ID"))))
        except Refused as error:
            print(f"job_watch.py: {error}", file=sys.stderr)
            return 2
        return 0
    if not args.kind or not args.jobs:
        options.error("give --kind and at least one job")
    if args.host and not re.fullmatch(r"\w[\w.@-]*", args.host):
        options.error(f"invalid host {args.host!r}")
    jobs = {}
    for item in args.jobs:
        job, _, path = item.partition("=")
        if not schedulers.KINDS[args.kind][0].fullmatch(job):
            options.error(f"invalid {args.kind} job ID {job!r}")
        if path and not (path.startswith("/") and path.isprintable()):
            options.error(f"the output file of job {job} needs an absolute path")
        if path and not args.quiet:
            options.error("give --quiet with an output file")
        jobs[job] = path or None
    reviews = {}
    for job, delay in args.review:
        if args.kind == "process" or job not in jobs or job in reviews:
            options.error("give --review at most once for each listed Slurm or PBS job")
        reviews[job] = delay
    estimates = dict(args.estimate)
    if len(estimates) != len(args.estimate) or not estimates.keys() <= jobs.keys():
        options.error("give --estimate at most once for each listed job")
    if not jobs.keys() >= set(args.resolved):
        options.error("give --resolved only for a listed job")
    watch = Watch(args.kind, args.host, jobs, args.state, (args.quiet or 0) * 60, clock, sleep,
                  args.owner, args.take_over, reviews, estimates, args.resolved)
    try:
        with watch.opened():
            watch.run(args.limit * 60)
    except Refused as error:
        print(f"job_watch.py: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
