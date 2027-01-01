#!/usr/bin/env python3
"""Print the steps of the t3-project-lead skill, and keep the lead state.

Usage: t3_project_lead.py <step> | init <slug> | show [<part>] | waiting [<number>...] | due [<kind>] |
       <change> ... | takeover | unmark | finish | tiers | routine;
-h lists each command, and `task -h`, `decision -h`, and `rule -h` list their actions.

The skill runs `start`, and each step names the next one. The first line of a step gives the script's path, so that
an agent can run the next step after a context summary. The step text, in references/t3-project-lead-steps.md, is
the same for Claude Code, Codex, and Antigravity.

The other commands keep the lead state: the outcome that the user named, the tasks and their life cycle, the items
that wait on the user, the lead's decisions, and the user rules. The state is in .scratch/<YYYYMMDD>-lead-<slug>/
at the top of the lead's working tree, where the sandbox of each host lets a shell command write. The script stamps
each change with the UTC time, appends it to events.jsonl, and refuses a transition that the life cycle does not
allow. One T3 thread, the owner, changes the state; `takeover` moves it to the current thread.
t3_project_lead_hook.py imports this script and calls its functions on the lead state. The modules of
dev_skills_lib/lead hold the code: state.py the lead state, tasks.py the task model, changes.py the task commands,
items.py the waiting items and decisions, rules.py the user rules, steps.py the steps in progress, view.py the views,
due.py the due lines, github.py the GitHub reads, and tiers.py the provider tiers. This script prints the steps, and it
keeps the hook stamps, the parser, and the dispatch of the commands.

ADR 0008 of the cc-toolkit repository, "Keep the lead state in the step script", records why this script keeps the
lead state. ADR 0007 gives the hook, ADR 0009 the owner thread, ADR 0018 the batch cleanup, and ADR 0026 the order of
guidance and actions. The docstrings and comments of the functions give the other rules.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys

# Python puts the folder of this script on sys.path, so the modules of dev_skills_lib/lead import its siblings
# planning_folder.py and matt_automode.py. Only state.py and changes.py call planning_folder.py; the script keeps the
# import, as test_planning_folder.py checks in this script and in cleanup_plan.py.
import planning_folder
from dev_skills_lib import mdparts
# The callers outside state.py call lead_state.utc_now(), so that a test that sets the clock there reaches them.
from dev_skills_lib.lead import routine, state as lead_state
from dev_skills_lib.lead.changes import (
    PACKAGE, change_criteria, change_outcome, change_task_add, change_task_cancel, change_task_evidence,
    change_task_flag, change_task_later, change_task_merged, change_task_pause, change_task_pr, change_task_preserve,
    change_task_resume, change_task_settled, change_task_start,
    change_task_start_failed, change_task_verified, change_task_worker, change_task_worktree,
    check_worker_checkout, prepare_verification, read_worker_mode, task_flag_usage)
from dev_skills_lib.lead.due import KINDS as DUE_KINDS, after_settle_lines, failed_start_lines, page_lines
from dev_skills_lib.lead.github import raised_package
from dev_skills_lib.lead.items import (
    CAPTURE, capture_guidance, change_decision_add, change_decision_drop, change_decision_start, change_done, change_wait)
# t3_project_lead_hook.py and its gate, dev_skills_lib/lead/gate.py, read these names of this script: find_lead, load,
# lead_folders, current_thread, owner_session_ids, and unmark_refusal of state.py, flagged_keys and thread_key of
# tasks.py, and the dashboard and status helpers of view.py.
from dev_skills_lib.lead.retry import change_task_retry
from dev_skills_lib.lead.rules import (
    TIMINGS, change_rule_add, change_rule_drop, change_rule_move, not_read_line, step_rule_lines)
from dev_skills_lib.lead.state import (
    CONTINUE, DashboardError, Refused, add_owner_session, check_owner, cmd_finish, cmd_init, cmd_takeover, cmd_unmark,
    current_session, current_thread, find_lead, hook_recorded, lead_folders, load, locked, other_lead_lines,
    owner_session_ids, record_report, record_start, require_lead, save, sync_dashboard, unmark_refusal, working_tree_top)
from dev_skills_lib.lead.steps import STEPS, record_step, step_chain
from dev_skills_lib.lead.tasks import flagged_keys, ready_lines, thread_key
from dev_skills_lib.lead.tiers import cmd_tiers, step_tiers_lines
from dev_skills_lib.lead.usage_setting import SETTINGS
from dev_skills_lib.lead.view import (
    NOT_OWNER, closeout_lines, compact_lines, holds_status, is_owner, item_lines, lookup_lines, report_items,
    report_lines, status_line, view_lines, waiting_lines, worktree_warning)

# Defer the read to step commands and the delegation check. The hook must
# still import this script for other calls when the step file is missing.
HERE = os.path.dirname(os.path.abspath(__file__))
STEPS_FILE = os.path.join(os.path.dirname(HERE), "references", "t3-project-lead-steps.md")
# The part that a step prints after its own part: the brief of the discovery worker and the rule of the close-out
# brief, which the lead copies exactly.
BRIEF_PARTS = {"discover": "DISCOVERY_BRIEF", "closeout": "CLOSEOUT_RULE"}
# The brief and the close-out rule name approval_relay.py, next to this script, in place of this mark (#693):
# by its absolute path, so that a worker runs the installed copy from its own checkout.
RELAY_MARK = "{relay}"
# The close-out step names matt_automode.py, next to this script, in place of this mark, so that the close-out
# worker prints the phase rules of the retrospective without a run (#773).
AUTOMODE_MARK = "{automode}"
# What a start prints in place of the fixed lead steps once this thread saw them (#603): a lead
# session ran start 133 times, and the fixed steps were most of its tool output.
STEPS_SHOWN =("Lead steps: shown once in this thread. Run start --steps when your context does not hold "
               "them, as after a context summary. Read the last message of each worker of a running or "
               "pr-open task before you state its status. Next: t3_project_lead.py plan, answer, verify, "
               "flag, pr, or report.")
# Keep this second. A Codex lead cut the start output before it reached the report rule.
REPORT_FORM = ("Report form: end each turn with the exact status line and Dashboard link from report. "
               "On a dashboard sync error, report only the error and pause until repair. "
               "Read the whole output of each step: do not limit, filter, or change it.")
# The file that t3_project_lead_hook.py writes in the lead folder for each start call that it allows, and what the
# owner's start prints without it (#707): Codex skipped the dev-skills hooks after a plugin update, until the
# user trusted them again, and nothing showed it. The hook cannot follow a cd before the step, so the line asks
# for a second start first.
HOOK_STAMP = "hook-stamp"
HOOK_CHECK = ("Hook check: no dev-skills hook marked this start call. Run start again as one simple command. When "
              "this line comes again, no hook ran, so no hook holds this session to lead actions or reminds you "
              "each turn: unless an item waits for it, add one with wait. In Codex, the user trusts the changed "
              "dev-skills hooks with /hooks, as the cc-toolkit README says; after a plugin update, the user "
              "restarts this session.")
# What the owner's start in Codex prints when the t3-project-lead hook has no record of its session (#672).
SESSION_CHECK = ("Session check: the t3-project-lead hook has no record of this Codex session, so it does not hold this "
                 "session to lead actions. The lead state lists the session now. Run start again as one simple "
                 "command. When this line comes again, the hook cannot record this session: unless an item waits for "
                 "it, add one with wait.")
KINDS = ("work", "check", "closeout")


# Commands that change the state.


def run_change(args) -> str:
    """Make the change for each argument, then save once; a refusal of one argument saves nothing."""
    folder = require_lead()
    if args.label == "task verified":
        prepare_verification(args)
    if args.label in ("task start", "task worker", "task verified", "task preserve"):
        args.folder = folder
    if args.label in ("task start", "task worker"):
        args.worker_mode = read_worker_mode(args.worker)
    if args.label == "task flag":
        args.usage = task_flag_usage(folder, args)
    if args.label == "task worktree":
        args.checked_path = check_worker_checkout(folder, args)
    key = SEVERAL.get(args.label)
    calls = ([argparse.Namespace(**{**vars(args), key: value}) for value in dict.fromkeys(getattr(args, key))]
             if key else [args])
    with locked(folder):
        state = load(folder)
        check_owner(state)
        sync_dashboard(folder, state, pending=True)
        time = lead_state.utc_now()
        results = [args.change(state, call, time) for call in calls]
        messages = [message for message, _ in results]
        if args.label == "task verified":
            messages += ready_lines(state)
        save(folder, state, tuple({"time": time, "command": args.label, **event} for _, event in results))
    output = " ".join(messages)
    if args.label == "task pr" and args.package is None:
        package = raised_package(args.number)
        if package and PACKAGE.fullmatch(package):
            output += (f"\nThis PR raises the version of {package}. "
                       f"Run task pr {args.name} {args.number} --package {package}")
    if args.label == "wait" and args.capture:
        output += "\n" + capture_guidance(*args.capture, results[0][1]["item"])
    elif args.label == "wait" or args.label == "task verified" and args.decisions:
        output += "\n" + CAPTURE
    if args.label in ("task verified", "task settled"):
        batches = {task["batch"] for task in state["tasks"] if task["name"] in args.name}
        for line in after_settle_lines(state, batches):
            output += "\n- " + line
    if args.label == "task start":
        _, start_event = results[0]
        warning = worktree_warning(start_event["worktree"])
        if warning:
            output += "\n" + warning
    return output


# Steps.


def version_line() -> str:
    """Return the dev-skills version in each host manifest of this script's plugin root (#576).

    Each installed copy holds the manifests of all three hosts, and `start`
    stays a three-word command, so the line names every host and detects none.
    """
    root = os.path.dirname(HERE)
    versions = []
    for host, folder in (("Claude Code", ".claude-plugin"), ("Codex", ".codex-plugin"),
                         ("Antigravity", ".antigravity-plugin")):
        try:
            with open(os.path.join(root, folder, "plugin.json"), encoding="utf-8") as file:
                version = json.load(file)["version"]
        except (OSError, ValueError, KeyError, TypeError):
            version = None
        versions.append(f"{host} {version if isinstance(version, str) else 'unknown'}")
    return f"Installed copy: dev-skills {', '.join(versions)}."


def steps_due(state: dict | None) -> bool:
    """Return whether `start` prints its fixed lead steps (#603): without a lead state, and for a thread
    that is not the owner or that the state does not record as having seen them. So the owner sees them
    on its first start after init or takeover."""
    if state is None:
        return True
    owner = state.get("owner")
    return current_thread() != owner or state.get("steps_shown") != owner


def with_relay_path(text: str) -> str:
    """Return the text with the absolute paths of approval_relay.py and matt_automode.py, next to this script, for
    their marks."""
    return (text.replace(RELAY_MARK, shlex.quote(os.path.join(HERE, "approval_relay.py")))
            .replace(AUTOMODE_MARK, shlex.quote(os.path.join(HERE, "matt_automode.py"))))


def write_hook_stamp(folder: str) -> None:
    """Write the hook stamp, with the UTC time, in the lead folder (#707); t3_project_lead_hook.py calls it."""
    with open(os.path.join(folder, HOOK_STAMP), "w", encoding="utf-8") as stamp:
        stamp.write(lead_state.utc_now() + "\n")


def take_hook_stamp(folder: str) -> bool:
    """Remove the hook stamp of the lead folder, and return whether a hook wrote one (#707). A stamp that cannot
    be removed is there: the hook ran."""
    try:
        os.unlink(os.path.join(folder, HOOK_STAMP))
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def read_steps() -> dict[str, str]:
    """Return the text of each part of the step file by its name, before path substitution."""
    names = STEPS + tuple(BRIEF_PARTS.values())
    try:
        return mdparts.read_parts(STEPS_FILE, {name: name for name in names}, "the lead steps")
    except ValueError as error:
        raise Refused(str(error)) from None


def step_lines(name: str, texts: dict[str, str], state: dict | None, refused: Exception | None) -> list[str]:
    """Return what step `name` prints on each run: the user rules of the step before its text, so that each rule comes
    before the action that it controls, and the facts of the step after the text."""
    lines = [not_read_line(refused)] if refused else step_rule_lines(state, name) if state else []
    lines.append(texts[name])
    if name in BRIEF_PARTS:
        lines += ["", texts[BRIEF_PARTS[name]]]
    if name in ("dispatch", "flag"):
        # dispatch adds the failed start line (#602); a lead state that it cannot read is for start. Both add
        # the user's provider tiers.
        failed = failed_start_lines(state) if state is not None else []
        for part in (failed, step_tiers_lines(), [routine.show()] if name == "dispatch" else []):
            if part:
                lines += ["", *part]
    return lines


def recovery_lines(texts: dict[str, str], state: dict, folder: str, full: bool) -> list[str]:
    """Return the steps in progress of the owner: in full when its context may not hold them, else their names. A lone
    report needs no line then, because each turn ends with it."""
    chain = step_chain(state)
    if not chain or (chain == ["report"] and not full):
        return []
    lines = [f"Steps in progress: {', '.join(chain)}. " + ("Their text follows. Continue the last one after you read "
             "this output." if full else "Run start --steps when your context does not hold their text.")]
    if full:
        for step in chain:
            lines += ["", f"Step {step}:", *step_lines(step, texts, state, None)]
            if step == "closeout":
                lines += ["", *closeout_lines(state, folder)]
        lines.append("")
    return lines


def print_step(name: str, steps: bool = False, record: bool = False) -> None:
    texts = {key: with_relay_path(text) for key, text in read_steps().items()}
    print(f'Steps: "{__file__}"')
    if name == "start":
        print(REPORT_FORM)
    folder = state = refused = warning = None
    top = working_tree_top()
    try:
        folder = find_lead(top)
        if folder and name in ("start", "report") and not record:
            with locked(folder):
                state = load(folder)
                if current_thread() == state.get("owner"):
                    warning = sync_dashboard(folder, state)
        elif folder:
            state = load(folder)
    except (Refused, OSError, ValueError) as error:
        # The step text comes first, as before; start, report, and closeout then fail.
        refused = error
    full = name != "start" or steps or refused is not None or steps_due(state)
    if name != "start":
        if state is not None:
            record_step(folder, name)
        print("\n".join(step_lines(name, texts, state, refused)))
    else:
        for line in step_rule_lines(state, name) if state is not None else []:
            print(line)
        print(texts[name] if full else STEPS_SHOWN)
    if warning:
        print(warning)
    if name not in ("start", "report", "closeout"):
        return
    if refused is not None:
        raise refused
    if name == "start":
        print()
        print(version_line())
        owner = state is not None and current_thread() == state.get("owner")
        # Each thread takes the stamp of its own call, so that no stamp is left for a later start; only the owner
        # prints the line.
        if state is not None and not take_hook_stamp(folder) and owner:
            print(HOOK_CHECK)
        session = current_session()
        if owner and session:
            add_owner_session(folder, state, session)
            if not hook_recorded(session):
                print(SESSION_CHECK)
        if owner:
            # A new owner has never read the steps, and --steps asks for them after a context summary.
            for line in recovery_lines(texts, state, folder, steps or bool(state.get("takeover_due"))):
                print(line)
    if record:
        folder = require_lead()
        with locked(folder):
            state = load(folder)
            check_owner(state)
            warning = sync_dashboard(folder, state)
            if warning:
                print(warning)
            lines = report_lines(state, folder)
            record_report(folder, state, report_items(state))
            print()
            print("\n".join(lines))
        return
    if state is None:
        if name == "start":
            print("\n".join(no_lead_lines(top)))
        return
    lines = {"start": compact_lines, "report": report_lines, "closeout": closeout_lines}
    if name != "start":
        print()
    print("\n".join(lines[name](state, folder)))
    if name == "start" and owner:
        record_start(folder, state, full)


def no_lead_lines(top: str) -> list[str]:
    """Return what `start` prints when its own working tree holds no lead state."""
    init = (f"No lead state in {top}. On this first start, run: "
            f'python3 "{__file__}" init <slug>, with a slug that names the project or repository. '
            "Then, unless the user named the work, start the discovery task as t3_project_lead.py discover "
            "says, and come to the user only with its list of open work of this project.")
    try:
        others = other_lead_lines(top)
    except OSError as error:
        return [f"Could not list the worktrees: {error}", init]
    if not others:
        return [init]
    return [f"No lead state in {top}. Lead states in other worktrees of this repository:", *others,
            f"{CONTINUE} Do not run init here."]


# Arguments.

CHANGES = {
    "outcome": change_outcome, "criteria": change_criteria, "wait": change_wait, "done": change_done,
}
TASK_CHANGES = {
    "add": change_task_add, "start": change_task_start, "worker": change_task_worker,
    "worktree": change_task_worktree, "evidence": change_task_evidence, "preserve": change_task_preserve,
    "start-failed": change_task_start_failed, "flag": change_task_flag, "retry": change_task_retry, "pr": change_task_pr,
    "later": change_task_later,
    "merged": change_task_merged,
    "verified": change_task_verified,
    "settled": change_task_settled, "cancel": change_task_cancel, "pause": change_task_pause,
    "resume": change_task_resume,
}
DECISION_CHANGES = {"add": change_decision_add, "start": change_decision_start, "drop": change_decision_drop}
RULE_CHANGES = {"add": change_rule_add, "move": change_rule_move, "drop": change_rule_drop}
# The commands that take one or more arguments (#555), with the name of the argument.
SEVERAL = {"done": "number", "task pause": "name", "task resume": "name", "task verified": "name",
           "task settled": "name"}


class Once(argparse.Action):
    """A repeated option could hide an overrun, a duplicate key or a different quote."""

    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"give {option_string} only once")
        setattr(namespace, self.dest, values)


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError(f"{value} is less than 1")
    return number


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = root.add_subparsers(dest="command", required=True, metavar="command")
    for name in STEPS:
        commands.add_parser(name, help=f"print the {name} step")
    commands.choices["start"].add_argument("--steps", action="store_true",
                                           help="print the fixed lead steps, also after this thread saw them")
    commands.choices["report"].add_argument("--record", action="store_true",
                                            help="record the final status on hosts without a Stop check")
    init = commands.add_parser("init", help="create the lead state")
    init.add_argument("slug")
    init.add_argument("--also", action="store_true",
                      help="create it while another worktree holds a lead state, after the user confirms")
    show = commands.add_parser("show", help="print the whole lead state, or the part that an option names"
                               ).add_mutually_exclusive_group()
    show.add_argument("--open", action="store_true", help="list each unfinished task")
    show.add_argument("--task", nargs="+", metavar="NAME", help="print these tasks with their worker links")
    show.add_argument("--tasks", action="store_true", help="list only the name and state of every task")
    show.add_argument("--decisions", nargs="*", metavar="ID", help="print these decisions, or the latest ones")
    show.add_argument("--rules", action="store_true", help="print the user rules with their timings")
    waiting = commands.add_parser("waiting", help="print what waits on the user")
    waiting.add_argument("number", type=int, nargs="*", help="print only these items, in full")
    waiting.add_argument("--full", action="store_true", help="include details of unchanged items")
    due = commands.add_parser("due", help="print each due line in full, in pages")
    due.add_argument("kind", nargs="?", choices=DUE_KINDS, help="print only the lines of this kind")
    due.add_argument("--from", dest="start", type=positive, default=1, metavar="N", help="start at line N")
    commands.add_parser("finish", help="delete the lead state and its history, when the user asks")
    commands.add_parser("takeover", help="make this T3 thread the owner of the lead state")
    commands.add_parser("unmark", help="in a thread that is not the lead, such as a worker, remove the "
                                       "hook's lead record of this session")
    for name in ("outcome", "criteria"):
        commands.add_parser(name, help=f"set the {name}").add_argument("text")
    wait = commands.add_parser("wait", help="add an item that waits on the user")
    wait.add_argument("text", nargs="?")
    wait.add_argument("--task")
    wait.add_argument("--decisions", type=int)
    wait.add_argument("--link")
    wait.add_argument("--capture", nargs=2, metavar=("HOST", "LEAD_LINK"),
                      help="show GTD guidance for claude, codex or antigravity and this lead's T3 link")
    wait.add_argument("--recommend", action="append",
                      help="the recommended option; for --task, the worker's Recommended line of each decision, "
                           "copied word for word")
    wait.add_argument("--settles", metavar="TASK",
                      help="give the settle of the task's worker to the user, when T3 refused it")
    wait.add_argument("--answer-in", metavar="WORKER_LINK",
                      help="add an item that the user answers in that worker's thread; the text names the step "
                           "and its exact commands")
    commands.add_parser("done", help="remove answered items").add_argument("number", type=int, nargs="+")

    # No metavar: argparse then lists each action with its help in task -h (#613).
    task = commands.add_parser("task", help="change a task").add_subparsers(dest="action", required=True)
    add = task.add_parser("add", help="add a planned task")
    add.add_argument("name")
    add.add_argument("title")
    add.add_argument("--batch", type=int)
    add.add_argument("--after", action="append", default=[])
    add.add_argument("--kind", choices=KINDS, default="work")
    add.add_argument("--of")
    add.add_argument("--issue", type=int, action="append", default=[],
                     help="an issue of the task; task add shows its title and state with gh issue view, and refuses "
                          "a number that gh does not show as an issue")
    add.add_argument("--scientific", action="store_true")
    add.add_argument("--writes-git", action="store_true",
                     help="the worker needs to write the shared .git folder, for example to fetch, commit or push")
    add.add_argument("--talk", action="store_true",
                     help="the user talks with the worker after its report: task verified keeps the worker pinned "
                          "until the user ends the talk")
    start = task.add_parser("start", help="record the worker of a planned task, which then runs")
    start.add_argument("name")
    start.add_argument("worker")
    start.add_argument("--branch", help="the worker's branch; default: the last worktree's branch, unless it is the default "
                                        "branch of origin or of the sole remote, or main or master without a remote HEAD")
    path_help = "absolute worktreePath from t3_thread_read, required unless reusing a thread with a known path"
    start.add_argument("--worktree", help=path_help)
    worker = task.add_parser("worker", help="record a new worker of a running or pr-open task")
    worker.add_argument("name")
    worker.add_argument("worker")
    worker.add_argument("--worktree", help=path_help)
    repair = task.add_parser("worktree", help="add a missing worktree of an unsettled task's current worker")
    repair.add_argument("name")
    repair.add_argument("worker", help="recorded worker link")
    repair.add_argument("--worktree", required=True, help="absolute worktreePath from t3_thread_read")
    evidence = task.add_parser("evidence", help="identify files a waiting item needs from this worker")
    evidence.add_argument("name")
    evidence.add_argument("number", type=int, help="waiting item number")
    evidence.add_argument("paths", nargs="+", help="file paths relative to this worker's worktree")
    task.add_parser("preserve", help="save a worker's decision evidence in the lead folder").add_argument("name")
    flag = task.add_parser("flag", help="record a flag of the worker of a running or pr-open task, and print the "
                                        "flag route of its next worker")
    flag.add_argument("name")
    flag.add_argument("instance", help="the providerInstanceId of the flagged worker")
    flag.add_argument("model", help="the model of the flagged worker")
    retry = task.add_parser("retry", help="record a run of the worker that failed on a provider error, and print the next "
                                          "action; without options, print the action that is due")
    retry.add_argument("name")
    for name, about in (("run", "the runId"), ("started", "the startedAt"), ("ended", "the completedAt"),
                        ("error", "the error message")):
        retry.add_argument(f"--{name}", help=f"{about} of the failed run, from t3_thread_read")
    retry.add_argument("--fixed", action="store_true",
                       help="after the user fixed the error of a failed worker: resume the same worker")
    failed = task.add_parser("start-failed", help="record a worker thread that did not start")
    failed.add_argument("name")
    failed.add_argument("thread", nargs="?")
    pr = task.add_parser("pr", help="record a PR of a task")
    pr.add_argument("name")
    pr.add_argument("number", type=int)
    pr.add_argument("--package", help="the package, such as a plugin, whose version the PR raises: the open PRs "
                                      "of one package merge one at a time, in the order recorded. If omitted, "
                                      "check GitHub for a plugin version increase and suggest the command to add it")
    later = task.add_parser("later", help="move an open PR to the end of the merge order of its package")
    later.add_argument("name")
    later.add_argument("number", type=int)
    merged = task.add_parser("merged", help="record the merge of a PR of a task")
    merged.add_argument("name")
    merged.add_argument("number", type=int)
    merged.add_argument("commit", nargs="?",
                        help="the merge commit; if omitted, the script looks it up on GitHub for a merged PR")
    for name, about in (("verified", "accept the result of each task"),
                        ("settled", "record that the worker of each task is settled"),
                        ("pause", "pause each planned task"), ("resume", "plan each paused task again")):
        task.add_parser(name, help=about).add_argument("name", nargs="+")
    task.choices["verified"].add_argument("--result", action="append", default=[],
                                          help="one result line per distinct task, in task order")
    task.choices["verified"].add_argument("--decisions", type=int,
                                          help="the number of decisions that the report numbers for the user")
    task.choices["verified"].add_argument("--recommend", action="append",
                                          help="the worker's Recommended line of a decision, copied word for "
                                               "word; once for each decision")
    task.choices["verified"].add_argument("--no-pr", action="store_true",
                                          help="verify a running task that makes no PR, such as a check")
    task.add_parser("cancel", help="cancel a task").add_argument("name")
    task.choices["cancel"].add_argument("--jobs", choices=("none", "moved", "stopped"),
                                        help="for a task with a worker: it has no open compute jobs, another worker "
                                             "is now their job owner, or they are stopped")

    decision = commands.add_parser("decision", help="add, drop, or number the decisions").add_subparsers(
        dest="action", required=True)
    decision.add_parser("add", help="add a decision; the script prints its ID").add_argument("text")
    decision.add_parser("start", help="set the number of the next decision ID, such as 76 for D76").add_argument(
        "number", type=int)
    decision.add_parser("drop", help="drop a decision by its ID").add_argument("id")

    rule = commands.add_parser("rule", help="add, move, or drop a user rule").add_subparsers(
        dest="action", required=True)
    rule_add = rule.add_parser("add", help="add a user rule; the step of --when shows it")
    rule_add.add_argument("text")
    rule_move = rule.add_parser("move", help="change the step that shows a rule, after the user agrees")
    rule_move.add_argument("id")
    for action in (rule_add, rule_move):
        action.add_argument("--when", choices=TIMINGS, required=True,
                            help="the step that prints the rule before its text on each run, or the change task-start "
                                 "or task-merged, which prints it after the change")
    rule.add_parser("drop", help="drop a rule by its ID").add_argument("id")

    tiers = commands.add_parser("tiers", help="print the provider tiers of the project, which dispatch and flag "
                                              "print")
    tiers_actions = tiers.add_subparsers(dest="action")
    choose = tiers_actions.add_parser("choose", help="print one delegate_task target from the provider tiers")
    choose.add_argument("--instance", help="use only the providerInstanceId the user named")
    choose.add_argument("--model", help="use only the model the user named")
    task_choice = choose.add_mutually_exclusive_group()
    task_choice.add_argument("--task", help="apply the planned task's Git write requirement")
    task_choice.add_argument("--move", nargs=3, metavar=("TASK", "INSTANCE", "MODEL"),
                             help="try this tier first, excluding the limited target and models flagged on the task")
    choose.add_argument("--skip", nargs=2, metavar=("INSTANCE", "MODEL"), action="append", default=[],
                        help="skip a known unavailable target (repeat as needed)")
    tiers_set = tiers_actions.add_parser("set", help="replace the tiers file of the project, after the user agrees")
    tiers_set.add_argument("--default", action="store_true",
                           help="replace the default tiers file, which a project without its own file reads")
    tiers_set.add_argument(
        "tiers", help='a JSON list of tiers; a tier is a list of targets such as {"providerInstanceId": '
                      '"claudeAgent_3", "model": "claude-opus-5-6", "options": {"effort": "xhigh"}}. '
                      'A Codex target can write the shared .git folder unless "canWriteSharedGit": false stands '
                      'beside "model".')
    usage = tiers_actions.add_parser(
        "usage", help="show or set whether the lead reads the usage of each Codex instance",
        description="Without arguments, show for each Codex instance the T3 usage access, the usage setting, and "
                    "whether the lead may read its usage. No form of this command reads usage. Set or clear a "
                    "setting only after the user agrees. It counts for each project of the user.")
    usage.add_argument("setting", nargs="?", choices=SETTINGS,
                       help="allow: read this login also when T3 denies usage access; deny: never read it, also "
                            "through another instance; inherit: clear the setting and follow T3")
    usage.add_argument("instance", nargs="?", metavar="INSTANCE", help="the providerInstanceId of a Codex instance")

    allowance = commands.add_parser("routine", help="show the job rule, or set the job limits of the project",
                                    description="Only the lead sets the allowance. Run routine set --help first.")
    actions = allowance.add_subparsers(dest="action", required=True)
    actions.add_parser("show", help="show the job rule and the job limits for a worker brief")
    setting = actions.add_parser("set", help="replace the job limits only after the user agrees to each one",
                                 description="Only after the user's own words for each raise, directly or by "
                                             "a relay checked by a read-only worker. Copy your lead link "
                                             "from t3_thread_read.")
    setting.add_argument("allowance", help='JSON object with targets (e.g. {"local": {}} or {"cpu": {"how": "sbatch -p cpu"}}), '
                         'perLaunch (the cpuCores, gpus and storageGB of each job, each omitted amount is zero) '
                         'and concurrent (jobs at the same time). The user chooses all limits.')
    setting.add_argument("--lead", action=Once, required=True, help="owner thread link")
    setting.add_argument("--quote", action=Once, required=True, help="the user's exact words")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command in STEPS:
            print_step(args.command, getattr(args, "steps", False), getattr(args, "record", False))
            return 0
        if args.command == "init":
            print(cmd_init(args))
        elif args.command == "finish":
            print(cmd_finish(args))
        elif args.command == "takeover":
            print(cmd_takeover(args))
        elif args.command == "unmark":
            print(cmd_unmark(args))
        elif args.command == "routine" and args.action == "show":
            print(routine.show())
        elif args.command == "tiers":
            print(cmd_tiers(args))
        elif args.command in ("show", "waiting", "due"):
            folder = require_lead()
            state = load(folder)
            if args.command == "due":
                lines = ([] if is_owner(state) else [NOT_OWNER]) + page_lines(state, args.kind, args.start)
            elif args.command == "waiting":
                lines = item_lines(state, args.number) if args.number else waiting_lines(state, full=args.full)
            elif args.open or args.task or args.tasks or args.rules or args.decisions is not None:
                lines = lookup_lines(state, folder, args)
            else:
                lines = view_lines(state, folder)
            print("\n".join(lines))
        else:
            if args.command == "routine":
                args.change, args.label = routine.set_allowance, "routine set"
            elif args.command == "task":
                args.change, args.label = TASK_CHANGES[args.action], f"task {args.action}"
            elif args.command == "decision":
                args.change, args.label = DECISION_CHANGES[args.action], f"decision {args.action}"
            elif args.command == "rule":
                args.change, args.label = RULE_CHANGES[args.action], f"rule {args.action}"
            else:
                args.change, args.label = CHANGES[args.command], args.command
            print(run_change(args))
    except (DashboardError, Refused) as refused:
        print(f"t3_project_lead: {refused}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
