# Print lead guidance before its action

The project lead reads the output of its step script on each wake. That
output grew with the age of the project, not with the work that is open. In a
project with many verified tasks, each `start` repeated one line, with a
thread link, for each old settle. Guidance had the opposite problem. A user
rule about the provider or the sandbox printed only after the worker had
started, and nothing named the step in progress after a context summary.

The user asked for shorter routine output and set no size goal. The rule is:
remove a repeated text that no action needs, and repeat the guidance of an
action each time, directly before that action.

## Scoped output

Each due line has a kind, and a kind can have a line for each task, waiting
item, batch, package or PR. `start` prints such a kind with up to three lines
in full. A larger kind becomes one line with its count, the first five names
and the command that lists it. `due <kind>` prints the full lines with their
links, ten on each page, so no due action is hidden. The unchanged items that
the user answers in a worker thread, the paused tasks and the GitHub issues
have one line each in `start`, which names their lookup.

`show` with `--open`, `--task`, `--decisions` or `--rules`, and `waiting
<number>`, print one part of the lead state. The full views stay, but no step
asks for one. The running and pr-open tasks keep one compact line each, and
the lead still reads the last message of each of their workers.

The dashboard is for the user. The lead never opens, reads, parses or edits
it. `state.json` stays authoritative, and only the step script changes it.
The sync of the dashboard and the stop on a failed sync do not change.

Rejected alternative: print only what changed since the last `start`. After a
context summary, the lead would not have the unchanged part.

## Rule timings

The timing of a user rule can be any step, `task-start` or `task-merged`. A
step prints its rules before its own text, also when the same turn runs the
step again. The steps that start a worker (`dispatch`, `flag` and `closeout`)
also print the `dispatch` and `task-start` rules. The steps that can add a
waiting item (`plan`, `answer`, `flag`, `verify` and `closeout`) also print
the `ask` rules. The `closeout` rules also print before each full line that
orders a settle, and the `pr` rules before each full line of a merge order.
`tiers choose` prints the rules of a worker start on its error stream, so its
result stays readable for a program.

A saved rule keeps its timing and its ID. The script does not guess a better
timing from the text of a rule, because a wrong guess would hide the rule at
the step that the user named. `rule move <id> --when <step>` changes one
timing, and the lead runs it only after the user agrees. `start` shows each
rule with a timing that the script does not know. A damaged rule stops no
step: the script shows its saved content, and it refuses a change of a
damaged list.

## Steps in progress

The lead state records the steps that the owner printed and has not finished.
`dispatch`, `brief`, `pr` and `ask` serve another step, so they join the
record. `start` is not recorded, and each other step replaces the record. An
accepted report clears it.

`start --steps`, and the first `start` after a takeover, print each recorded
step again in full, with its rules. Another `start` names the steps in one
line. In Claude Code and Codex, the lead hook tells a recorded session to run
`start --steps` when the session starts again after a compaction or a resume.
It adds context and blocks nothing. In Antigravity, the lead reminder and the
skill text give the same command. Like `start`, `start --steps` records the
session of the owner thread for the hook, so a new session of the lead is
held to lead actions from its recovery on.

This output is longer than before. It replaces instructions that the context
summary removed, and a missing approval or job rule costs more than the text.

## Short report and idle turns

`report` keeps the worker check, the status line, the record of the report,
the stop rule and the error behavior. The rules for a PR event are in `pr`,
and the rules for a new waiting item are in `ask`. `report` names the step of
each event. `wait` and `task verified` remind the lead of an agent capture
when they add a waiting item.

A turn is idle when the lead state has an outcome, no worker can wake the
lead, and no task can start. Only then does `start` look up the open
`ready-for-agent` issues. It names up to five that no unfinished task and no
waiting item names, and sends the lead to `plan` for those in scope. Without
one, the lead plans only when the outcome still needs a task. When the lookup
fails, `start` says that the ready work is unknown. It never reports a failed
lookup as no work.

## Limits

- An installed copy from before these timings does not show a rule with a new
  timing. Update the plugins on each host before you move a rule.
- Codex runs a changed hook only after the user trusts it again.
- The record of a step is best effort. When its write fails, the step still
  prints, and recovery shows the step before it.
