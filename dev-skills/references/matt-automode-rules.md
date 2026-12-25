# matt-automode phase rules

These are the phase rules of matt-automode, one copy for Claude Code, Codex,
and Antigravity (#773). The step script `scripts/matt_automode.py` prints
them: each view prints the parts of its position before `Current:`, and
`rules <part>` prints any part. The script knows each part by its level 2
heading, and replaces each `<plugin-root>` with the root of the installed
plugin. The script does not print this paragraph.

## Plan and decide

Use `dev-skills:step-workflow` for numbered planning files and the session task
list, within repository layout rules. In Antigravity, keep the session task
list as a Markdown task list in your own task artifact, never in a tracked
file. Keep the planning files in the planning
folder, in the checkout where the session started: the location that the
repository documents, or the folder that
`python3 "<plugin-root>/scripts/planning_folder.py" <slug> --issue <issue>` prints.
When the documentation names another checkout, use that one. Leave out
`--issue <issue>` until an issue exists, then run the command again with it.
Cite sources for consequential claims. Mark replaced decisions as superseded
and link their replacements.

For unfinished grilling, use `dev-skills:grill-with-research`
and answer its questions and confirmations yourself instead of asking the user.
Challenge candidate answers against evidence, alternatives, failure cases,
compatibility, and consumers. Record the decision and rationale, then take the
next round. If evidence leaves a near tie, or only a preference can decide,
choose the answer easiest to reverse and record the gap and risk. Resolve
routine checkpoints yourself, including test seams, ticket breakdown, the
comparison commit, and which retro findings justify a proposal issue.

The step script `python3 "<plugin-root>/scripts/matt_automode.py"` keeps the
run state in the planning folder. Phases 1–3 pass only through its `pass`
command, which records your statement that the phase is complete and checks
the structure of the evidence.
Existing specs and tickets can satisfy a phase after checking their content and
current validity. An existing recommendation alone does not complete grilling.

## Phases and completion checks

Record the completion evidence and next action of the other phases in the
planning files. Run phases 4–6 per ticket in dependency order, then phases 7
and 8 once.

## The automode hook

The automode hook of dev-skills runs only in Claude Code. When a session
loads the matt-automode skill, the hook adds one line: run `init <slug>`,
then `status`, or only `status` when the working tree has an open run. It
records the session when the session runs a command of the step script.
After a compaction or a resume, the hook reminds you to run `status`. It
also checks each merge with its verify and merge-permit gates, in the gate
modes that `.dev-skills/automode-gates.json` sets at the default branch.
When the hook blocks a merge, do not try the merge again in another form: do
what its `Next:` line says. When it blocks a call that does not merge, write
the text that names `gh` to a file and give the file, as in
`git commit -F <file>`. A PR that changes `.dev-skills/automode-gates.json`
waits for the user's merge: report it as waiting. On the other hosts,
`status` shows `Verify: not checked`, and only `ticket permit` checks the PR
checks before a merge.

## Phase 1: Grilling

1. **Grilling — `dev-skills:grill-with-research`.** Skip if complete.
   Otherwise continue until no meaningful unresolved decision remains and no
   pending research could change one. Record domain terms, decisions, and safe
   nonblocking assumptions.

## Phase 2: Spec

2. **Spec.** After phase 1, check each item of the source issue's problem
   statement against the phase 1 decisions. Unless a decision names a
   conflict and gives a reason, record the conflict as an unresolved decision
   and reopen phase 1. When no conflict is unresolved, write the spec in the
   glossary terms, and keep to the ADRs of the area. Choose the test seams:
   prefer existing seams, the highest seam, and the fewest seams. Give the
   spec a problem statement, the solution, a numbered list of user stories,
   the implementation decisions, the testing decisions with the test seams,
   and what is out of scope. Put no file paths or code snippets in it, except
   a prototype snippet that states a decision. Publish the spec on the
   tracker with the `ready-for-agent` triage label, and verify it. Align
   any glossary entries added by this task with its decisions. For a change to
   a safety check, such as a command hook, the spec states what the check must
   block and its threat model: whom the check defends against. When an ADR
   gives the threat model, the spec cites it. Where the check cannot decide an
   input inside the threat model, it blocks: it fails closed.

## Phase 3: Tickets

3. **Tickets.** After phase 2, break the spec into tracer-bullet tickets.
   Each ticket is a narrow vertical slice through every layer. It can be
   verified alone and fits in one fresh context window. Put prefactoring, a
   change that makes the later change easy, first. Sequence a wide refactor,
   one mechanical change across the codebase, as expand (add the new form
   beside the old), migrate in batches, then contract (remove the old form).
   Publish one ticket per slice, blocking tickets first, with the
   `ready-for-agent` triage label. On GitHub, publish each ticket as an issue
   and a sub-issue of the spec. Give
   each ticket the sections `## Parent`, `## What to build`,
   `## Acceptance criteria`, and `## Blocked by`. On GitHub, `## Parent`
   references the spec as `#N`, and `## Blocked by` lists each blocking
   ticket as `#N`, or `None (can start immediately)`; native blocking links
   can replace it. Do not close or edit the parent spec. Verify that the
   tickets cover the spec. Track the parent spec, tickets, and PRs. Order
   tickets that edit the same shared file, including manifests, registries,
   and changelogs. Choose
   release versions when a PR is ready, not in tickets. For pytest repositories,
   pin the original request, spec, and tickets before implementation, as
   "Pin the requirement sources" in the review mode of
   `dev-skills:lean-tests` says. Make the pin record with
   `lean_tests.py pin --record`, which needs Python 3.9 or newer. Do not
   write the record with another script: `pin --check` rejects it. Without a
   file after `--record`, the record lasts after the worktree is removed.
   Record its path and the SHA-256 value of each source. When the task names
   the pin record of an earlier session, run `pin --check` on it, and do not
   pin its sources again.

## Phase 4: Implement

4. **Implement.** Start coding or coding delegation only after phases 1–3
   pass and every blocking ticket's PR merges. First run
   `python3 "<plugin-root>/scripts/matt_automode.py" ticket start <N>`, with
   `--worktree <path>` when the code is in another worktree. On exit status
   1, do not start. It refuses while phases 1–3 have no record, and it runs
   the checks of `phase_gate.py`. Its refusal says how to set aside changes
   from before the gate. Use `mattpocock-skills:tdd` at the test seams of the
   spec. When the repository
   has a typecheck, run it often. Run single test files often, and the full
   test suite once at the end. Before committing, run
   `python3 "<plugin-root>/scripts/avoid_terms.py" --base <comparison commit>`,
   and use the glossary term where its meaning fits.
   Report helpers imported from other modules.
   When the ticket's tests pass, commit the changes for the phase 5 review.

## Phase 5: Review

5. **Review — `mattpocock-skills:code-review`.** Run one full review against
   the ticket spec and a recorded comparison commit. Only these findings block:
   a regression that a failing run or a reproducible case shows at the head, a
   missed ticket requirement, a broken cited rule, and shipped text that the
   change makes false, also when a spec line keeps that text or its section.
   The Spec reviewer searches for the old wording of each replaced rule. When
   the comparison commit has a root `REVIEW.md`, the Standards reviewer uses
   only `git show <comparison commit>:REVIEW.md`, not the head copy. Of that copy's review rules, only a broken Important rule is
   a broken cited rule. When the comparison commit has none, the reviewer
   reads the files at the head. A problem present at the comparison commit
   blocks only when the ticket requires its fix. List other findings with a
   reason in the review record. For a change to a safety check, the review
   also tries inputs inside the threat model that the check cannot decide,
   such as a reworded yes, an unknown word, or a link to another repository.
   Put this task in the brief of the Spec reviewer. This applies to each rule that the
   change adds or changes. When the check lets such an input through, it
   fails open: the finding blocks, because it breaks the safety check rule of
   phase 2. The finding names the rule that let the input through, not only
   the input. The one fix makes the check refuse each such input, for example
   with an accept rule of exact forms. A fix that only adds the reported
   inputs to a list of refused forms does not close the finding. The review
   record lists the inputs that the review tried. An input outside the threat
   model is no finding and gets no issue: add it to the list of out-of-scope
   inputs, if any. Open or reuse an issue only for a defect that a user can
   hit.
   Close all blocking findings in one fix, commit, and pass the affected
   checks. The fix has no size limit. Run no second full review and no
   focused check of the fix. Recheck the brief's small-fix conditions
   before the PR. Stop the ticket without merging only for unresolved
   design or scope, missing approval or access, a test or CI failure the
   fix leaves open, or a failed small-fix condition. Stop immediately
   if a small fix exceeds its stated size. In that case, keep the
   work, run `ticket stop`, report the problem to the user, and continue
   independent tickets. Otherwise, go to phase 6 and merge. Record the
   reviewed head with `pass review`.

## Phase 6: PR

6. **PR — `mattpocock-skills:pr`.** Open the reviewed PR with its issue
   references. Use a separate `Closes #N` for each fully resolved
   ticket; use ordinary references for partial work. Carry closure references
   to the final integration PR for stacked work. After all PR checks and
   reviews pass, merge under repository rules:
   1. Get the full 40-character head SHA with
      `gh pr view <PR> --json headRefOid --jq .headRefOid`.
   2. Post the phase 5 review record for that head with
      `gh pr review <PR> --comment --body-file <file>`. Name the comparison
      commit and the reviewed head in full, the head SHA, the Standards and
      Spec results, the fixes, and the test results. When the step script
      keeps the run state, also copy the `Verify:` line of `status` into the
      record. When the head is not the reviewed head, state what changed
      since it.
   3. Compare effective test limits to this head as `ticket permit --help`
      says. New or higher limits and added or moved steering file entries
      need the user's yes at this head. Post the printed question,
      below "Item <N>: limit approval" if numbered. "yes" or "approve <N>"
      approves.
      Merge with the command that `ticket permit <N> --pr <PR>` prints:
      `gh pr merge <PR> --match-head-commit <head SHA>`.
   4. Record the merged PR link.

   When the head changes after step 1, such as after a fix, a rebase, or a
   conflict resolution, or when step 3 fails because the head changed, wait
   for each check of the new head. Then do steps 1 and 2 again
   before step 3.

## Phase 7: Cleanup

7. **Cleanup — `dev-skills:repo-cleanup`.** After all ticket PRs merge, pass
   the tracked tickets, parent spec, and PRs to cleanup. When the task says
   "Do not run repo-cleanup", skip only its Git cleanup, and do the issue
   steps of this phase yourself. Verify ticket closure and close the parent
   only when fully satisfied. Close tickets by hand only
   after merge if the tracker did not close them. Then run
   `python3 "<plugin-root>/scripts/open_closing_issues.py" <pr>...` with the
   merged PRs and report its output. Report each `OPEN` issue with the reason
   that it stays open.

## Phase 8: Retro

8. **Retro.** After cleanup reports, follow
   "Navigation retrospective" below once for the run. Complete when its record
   is posted. When the task says that a leader runs the retrospective for
   this run, skip it and report the merged PR links to the leader. Repository
   instructions alone do not skip it.

### Navigation retrospective

The retro edits no tracked file. It proposes changes for a human to choose.
Before step 1, record the state of the tracked files. Run these commands from
the checkout root, and keep their two lines for step 7:

```bash
git rev-parse HEAD
git diff HEAD --binary | git hash-object --stdin
```

1. Run `python3 "<plugin-root>/scripts/find_retrospective_cutoff.py"` from the
   checkout root. Keep the Session coverage line from stderr. The script
   selects the latest matching cutoff on merged PRs for this host, checkout
   and default session folders. Added worktrees do not change the coverage.
   It ignores older
   records without coverage. On `FAIL` at either check, post no record and
   report the retro as blocked. Set this run's cutoff before reading sessions.
2. Read repository and worktree sessions after the previous cutoff. Without
   a match, omit `--after` and read all available sessions for this checkout.
   For custom session folders, omit `--after`, step 4 and the coverage line
   in step 6. Follow repository guidance if available. Otherwise run
   this command from the checkout root with a new output directory.
   `python3 "<plugin-root>/scripts/retro_sessions.py" --repo . --removed-worktrees --reader-events 3000 --after <cutoff> --output <new-dir>`.
   Add a `--worktree` option for each added worktree.
   It copies Claude Code, Codex, and Antigravity sessions without changing
   originals. See `--help` for session folders. `--removed-worktrees` includes
   Claude Code and Codex sessions from missing folders beside linked
   worktrees that Git lists. Check `repository.added_worktrees` and exclude
   other projects.
   As leader, start one reader for each group in `<new-dir>/manifest.json`
   under `reader_groups`. Each reader matches group paths to `sources[].path`
   and reads those timelines. An `over_cap` group holds one oversized source.
   Each timeline lists one event per line and flags gaps, Claude Code errors
   and hook blocks. Do not write a parser for copies. Check findings against
   copied source lines. Keep copies out of Git and PR content. Remove
   `<new-dir>` after step 6.
3. Keep findings that cost the run significant time or work, such as a long
   search, stale guidance, or a missing tool. Ignore a command error that the
   agent corrected in seconds.
4. Run the cutoff script again. If coverage changed, restart at step 1.
   If a matching cutoff appeared or advanced, drop findings at or before
   that cutoff and name it in the record. Keep this run's cutoff.
5. Open or reuse a proposal issue only when a finding's fix is clean, worth
   its cost, and general. Propose a check, a script, or a test first.
   Propose new text in a steering file only when no check, script, or test
   can work, and give the reason in the issue. Record each other finding as
   "no fix"; that result is correct even for every finding.
6. Post a **Navigation retrospective** comment on the run's last merged PR:
   the **Reviewed through** cutoff, the sessions read and history limits, and
   each finding with its session and time and its issue link or "no fix". A
   run that merges no PR skips the retro; the next run reads its sessions.
   Copy the Session coverage line directly above
   `**Reviewed through:** YYYY-MM-DDTHH:MM:SSZ` (UTC, whole seconds, truncated).
   Keep paths private.
7. Run the two commands from before step 1 again. They must print the same
   two lines. A difference means that the retro made a commit or changed a
   tracked file: report it, and undo the retro's change.

A leader is a session that starts parallel runs. When a leader runs the
retrospective for its runs, it runs it once, after the runs finish, and posts
it on their last merged PR. With no earlier record, it reads the sessions of
all its runs and its own.

A proposal issue states the finding, its session and time, and the proposed
change, with the repository's "Needs triage" label. For new text in a
steering file, it also states why no check, script, or test can work. To
reuse an issue, add the new evidence as a comment. The retro stores no
lesson and adds no record file.
A steering file tells an agent how to work, such as `AGENTS.md`, `CLAUDE.md`,
`GEMINI.md`, a contributor guide, or a skill. A proposal keeps root
`AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` to rules for every task and
navigation pointers. It never adds a tool workaround, a host or machine fact,
or a one-off lesson to a steering file.

## When work changes or waits

If evidence invalidates a decision, stop only dependent work, including active
coding agents. Reopen the affected planning phase and later phases. Update
decisions, spec, and tickets; record completion checks before resuming.
Run affected tickets through phases 4–6 again. For merged tickets, open a new
ticket. Record why independent tickets can continue with their prior gates.

If coding started early, report the ordering failure and stop dependent work.
Complete the missing phases and treat that code as unreviewed. Later artifacts
do not fix the order.

Wait for each check of the PR head, also when the repository requires none:
use the host's PR monitoring mechanism, or `gh pr checks` in Antigravity. A
session that cannot or may not watch the PR reports the PR URL and full head
SHA and ends its turn; the delegating agent waits and resumes it to merge.
Fix failures on the PR branch. Give each failure one fix of any size, and run
no review of the fix. When the fix does not close the failure, stop the ticket
as in phase 5.
For a rebase, specify final versions and each conflicted file's resolution
rule. Recheck versions Git merged automatically.
When the repository has a script that sets the next free versions, the rule
for versions is to run it. When CI runs the suites on the PR, rerun a suite
locally only when the rebase resolution changes a file other than versions
and changelog entries. Otherwise, rerun only the version and changelog checks,
such as a package validator. If required human review is unavailable,
continue independent tickets. Then report the blocker and retain the work.

When a task needs several approvals, ask for all of them in one numbered
message as soon as their facts are known. While you wait, run the steps that
need no approval.
An approval covers only the actions and the number of runs that it names.
Before you repeat a live action, ask again, or ask for a run count in the
first question. The job rule decides this for compute jobs. It is in
`<plugin-root>/references/compute-jobs.md`.
Define each code or short name in plain words before a question uses it.

## Sub-agent briefs

In Antigravity, start each sub-agent with `invoke_subagent`:
`TypeName: "self"`, a `Role`, and a `Prompt`.
Give each agent a self-contained task, owned files, and relevant planning-file
sections by path and line. Run each full test suite through
`python3 "<plugin-root>/scripts/run_suite.py" -- <suite command>`, and put that
command in each brief that runs one.
Do not pipe output into `tail`.
State the repository search rules in reviewer briefs, including excluded paths.
Require measured evidence for claims about external tool behavior.

## Finish

`finish` refuses while a ticket is open, has no merged PR, and has no
`ticket stop` record. Report completed and blocked phases accurately, with
evidence, review results, retro history limits, issue and PR links, and
remaining work. Report each merge check and observation that `status` lists.
When the run
pinned requirement sources or received a pin record, run `pin --check` on each
pin record, and report its path and the SHA-256 value of each source.
Distinguish instruction checks and
simulated scenarios from demonstrated agent behavior. Stop for missing access,
enforced restrictions, or repeated failures with no viable next step; retain
the work and report the blocker.
