#!/usr/bin/env python3
"""Set up project systems, compare job options and submit one checked job."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from dev_skills_lib import job_launch, job_priority, job_setup


def parser():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(required=True)
    setup = commands.add_parser("setup", allow_abbrev=False, help="replace this project's system list")
    setup.add_argument("entries", nargs="*", metavar="SYSTEM[:ACCOUNT]",
                       help="ascend, cardinal or polaris with :ACCOUNT for each account. "
                            "Give exx01 to exx04 alone. Enter the private HTTPS link at the prompt or on stdin.")
    setup.add_argument("--clear", action="store_true", help="revoke all systems")
    setup.add_argument("--keep-link", action="store_true", help="reuse this project's existing EXX signup link")
    setup.set_defaults(run=job_setup.setup)
    show = commands.add_parser("list", help="show permitted systems and accounts")
    show.set_defaults(run=job_setup.listing)
    reminder = commands.add_parser("reminder", allow_abbrev=False, help="preview a reminder for AGENTS.md")
    reminder.add_argument("--approved", action="store_true", help="append after separate user approval")
    reminder.set_defaults(run=job_setup.reminder)
    priority = commands.add_parser("priority", help="score one job within its queue and class")
    priority.add_argument("--snapshot", type=Path, required=True, help="JSON file. See references/job-priority.md.")
    priority.set_defaults(run=job_priority.priority)
    pilot = commands.add_parser("pilot", help="measure utilization and throughput for one run")
    pilot.add_argument("--cores", type=int, required=True, help="total allocated CPU cores")
    pilot.add_argument("--nodes", type=int, default=1)
    pilot.add_argument("--elapsed", type=float, required=True, help="wall seconds")
    pilot.add_argument("--cpu-seconds", type=float, required=True, help="sum over all workers")
    pilot.add_argument("--gpu-percent", type=float, nargs="+", default=[], help="mean busy percent for each GPU")
    pilot.add_argument("--units", type=float, required=True, help="completed units of useful work")
    pilot.set_defaults(run=job_launch.pilot)
    receipt = commands.add_parser("receipt", help="recover the most recent recorded submission")
    receipt.add_argument("name")
    receipt.set_defaults(run=job_launch.receipt)
    for operation in ("probe", "submit"):
        command = commands.add_parser(operation, allow_abbrev=False)
        command.add_argument("system")
        command.add_argument("name", help="stable job name on every system")
        command.add_argument("--account")
        command.add_argument("--queue")
        command.add_argument("--host", help="SSH destination, omit to run locally")
        if operation == "probe":
            command.add_argument("--job-id", help="read actual priority inputs after submission")
            command.set_defaults(run=job_launch.inspect_target)
        else:
            command.add_argument("--site-confirmed", action="store_true",
                                 help="independent current proof of site access if the probe reports unknown")
            command.add_argument("--book", help="EXX resources for this job, e.g. '4 cores GPU 0'")
            command.add_argument("--log", help="new absolute output path on EXX")
            recovery = command.add_mutually_exclusive_group()
            recovery.add_argument("--withdrawal", help="verified withdrawal evidence for a replacement")
            recovery.add_argument("--confirmed-rejection", metavar="SUBMITTED_AT",
                                  help="confirm site rejection of this exact attempt after checking accounting")
            command.add_argument("--owner", help="job owner outside T3")
            command.add_argument("--minutes", type=int, required=True, help="wall limit, within reviewed bounds")
            command.add_argument("--script", required=True, help="absolute path on target")
            command.add_argument("--ready", action="store_true", required=True,
                                 help="confirm permissions, job rule, duplicate checks, health and fit")
            command.set_defaults(run=job_launch.submit)
    return parser


def main():
    options = parser()
    args = options.parse_args()
    try:
        print(json.dumps(args.run(args), indent=2, allow_nan=False))
    except (ValueError, OSError) as error:
        options.error(str(error))


if __name__ == "__main__":
    main()
