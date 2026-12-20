---
name: repo-cleanup
description: This skill should be used when the user asks to "clean up merged branches", "remove merged worktrees", "run repo-cleanup", or "clean up after the merge", or when a workflow or repository instructions say to run repo-cleanup after work merges. It cleans merged worktrees and branches, reconciles completed issues, deletes their planning folders, and updates the Default Branch.
---

# Repository Cleanup

Clean repository state against the Default Branch and its configured upstream
remote. Reconcile completed issues associated with the work being cleaned.
Within scope, proceed without confirmation unless the caller requires it.
Always ask before deleting the only copy of data. Give each such deletion
a separate numbered decision with the exact command.

## Make the plan

Refresh remote state with `git fetch --prune` for the upstream remote. Then
run this command from the checkout that the current session runs in.
`<plugin-root>` is this plugin's root, two levels above the skill folder.

```bash
python3 "<plugin-root>/scripts/cleanup_plan.py"
```

The command prints the cleanup plan and removes nothing. Each line has four
tab-separated fields: `KEEP`, `REMOVE`, or `FAST-FORWARD`; the kind (`folder`,
`worktree`, `branch`, `config-section`, `remote-branch`, or `ended`); the path, branch
name, or config section; and the reason. The plan prints each tab and line
break of a field as an escape, such as `\t` or `\n`, and keeps each item
whose path or name holds one. So the path or name of a `REMOVE` or
`FAST-FORWARD` line is exact. The plan covers every worktree, local branch, and remote branch,
including those that a calling workflow did not name. A user request can
limit this scope.

- Add `--main-only` when the repository documents its planning folder
  location in the main checkout. Add `--planning-location <folder>` when the
  documented location is not `.scratch`. The plan inspects the planning
  folders, `.scratch/<issue>-<slug>/` by default, in the main checkout, in
  the current worktree, and in each worktree that it would otherwise remove,
  and keeps a worktree that holds a kept folder. It keeps a folder with an
  issue number while its matt-automode run state, `automode.json`, records
  no finish time in the form that matt-automode writes or cannot be read,
  also when the issue is closed as completed. Otherwise, also with no
  `automode.json`, it removes the folder only when the issue is closed as
  completed. A dated folder, `<YYYYMMDD>-<slug>/`, has no issue number. The
  plan removes it only when its `automode.json` records a finish time and
  the folder holds no lead state. It keeps each other folder without an
  issue number. With `--main-only`, it does not inspect the current worktree.
  Outside the main checkout, it then removes only the folders of a worktree
  that it removes, because the worktree removal deletes them.
- Add `--remote <name>` when the upstream remote is not `origin`.
- Add `--ended <path>` for each worktree in which each session has ended,
  only when the user or calling workflow says so. This skips only session
  logs and Antigravity conversations. The removal reason names `--ended`.
  For missing or unlisted paths, the main checkout and the current worktree,
  the plan prints a `KEEP` line of kind `ended` and changes nothing.
- If the command fails, remove nothing and report the error.
  If the live session check fails, the command exits 1 and prints no plan.
  It prints one line on stderr that names the failure and tells you to run
  the plan again outside the sandbox. The `--config-sections` option skips
  the live session check.

The plan keeps the current worktree and each worktree that another live
session may use, with the evidence: a Git lock, a running process in the
worktree, or a Claude Code or Codex session log or an Antigravity
conversation of the last 60 minutes. When only session logs and Antigravity
conversations keep a worktree, the reason gives the time when their 60-minute
window ends, or says that the end is unknown. It keeps each worktree that
holds a lead state of t3-project-lead,
`.scratch/<YYYYMMDD>-lead-<slug>/state.json`, also with `--main-only`. It
reads each lead state, also the one in the main checkout, and keeps each
worktree whose path a task records while the task is not `settled`. When a
`.scratch` folder, a lead folder, or a lead state cannot be read, the plan
keeps every worktree that it would otherwise remove.
The plan checks T3 Code threads with `T3CODE_CLI_PATH` or `t3` on `PATH`.
It keeps worktrees of unsettled threads. Without the CLI or a matching
project, it skips this check. On CLI failure, it keeps all worktrees.
It keeps worktrees with another listed worktree inside, a detached HEAD
or uncommitted changes.
Even with `--ended`, ignored `*.log` files and files under ignored `logs/`
folders keep worktrees and planning folders. Matching ignores case.
Report the `KEEP` reason `holds ignored log files`. If Git cannot list the
contents, keep the item and report the error.

A branch is merged when a merged PR of the branch has its tip as its head commit
(`headRefOid`). The plan also treats a branch as merged when its tip is in
the Default Branch or is the head commit of any merged PR: such a branch has
no commit of its own. The plan keeps such a branch when its reflog shows that
it was created less than 60 minutes ago. When a check for one item cannot
run, the plan keeps that item and gives the error as the reason.
The plan removes each `branch.<name>` section of the Git config whose local
branch does not exist. `git branch -D` deletes a branch and exits 0 also when
it cannot lock the Git config, for example in a sandbox. It then prints
`could not lock config file`, and the section `branch.<name>` stays.
The plan compares the local Default Branch with its remote branch,
`<remote>/<name>`. When the branch is behind and has no commit of its own,
the plan prints a `FAST-FORWARD` line for it. Its reason names the checkout
that holds the branch, or says that no worktree has it checked out. The plan
keeps the branch, with the reason, when the branch has commits of its own,
when more than one checkout holds it, or when its checkout has uncommitted
changes to tracked files. Untracked or ignored files do not block a
`FAST-FORWARD` line. Step 6 refuses to overwrite them.

Before deleting anything, record the merged PRs that the plan names,
including the PR of the current worktree, their linked tickets, and parent
specs. Include references supplied by the calling workflow or user. Keep
unrelated backlog issues outside the cleanup scope unless the user includes
them. Report missing or ambiguous issue links instead of assuming
reconciliation is complete.

## Reconcile issues

Use the repository's configured issue tracker. If no tracker or associated issues
exist, report issue reconciliation as not applicable and continue Git cleanup.

For each associated ticket, verify its acceptance criteria and that all required
work has reached the repository's required integration branch. A merge into an
intermediate branch or a matching branch name alone is not proof of completion.
Read the ticket state. If the ticket is complete but open, close it as completed
with links to the merged PRs, then read its state again to verify closure. Keep
incomplete or unverified tickets open and report the remaining work or evidence.

After the associated tickets are complete and closed, verify each parent spec's
full scope, including additional acceptance criteria and child tickets outside
this cleanup. Close a fully satisfied open parent as completed with links to the
merged work, then verify its closed state. Preserve broader incomplete parents.
Planning instructions to preserve parents during ticket publication do not
prevent this final reconciliation after the full scope is complete.

Then run this command with the merged PRs of the cleanup:

```bash
python3 "<plugin-root>/scripts/open_closing_issues.py" <pr>...
```

It prints each closing issue of each PR as `OPEN` or `CLOSED`, and each PR
with no closing issue as `NONE`. After a closing issue, it prints the state of
its parent issue, once for each parent. It exits 1 when a closing issue or a
parent is still open, and 2 when it cannot check. Report its output. For each `OPEN` line,
close the issue when it is complete, or report the remaining work.

If tracker access or closure fails, report the unresolved issue and reason.
Continue independent safe Git cleanup. Never report issue reconciliation as
complete while a required closure is unverified or the command exits nonzero.

## Clean Git state

Run the plan command again with the same options, because closures change
the issue states that the plan reads. Act only on its `REMOVE` lines and its
`FAST-FORWARD` line, in this order:

1. Delete each `folder` by its exact path.
2. Remove each `worktree` with `git worktree remove <path>`.
3. Delete each `branch` with `git branch -D <name>`. A squash-merged branch
   needs `-D`; the plan verified its merged PR.
4. Remove the `branch.<name>` sections of the Git config:
   1. Run the plan command again with `--config-sections`. It prints only the
      `config-section` lines, also one for each section that step 3 left.
   2. Remove each section that it lists with
      `git config --remove-section <section>`. The output `no such section`
      means that the section is already gone.
   3. When the output is `could not lock config file`, Git cannot lock the
      Git config, for example in a sandbox. Remove no other section. Report
      each section that stays with the error, which names the file of the
      Git config. Then go on with step 5.
5. Delete each `remote-branch` `<remote>/<name>` from the upstream remote
   with `git push <remote> --delete <name>`.
6. Fast-forward the Default Branch `<name>` of the `FAST-FORWARD` line.
   When the reason names a checkout, run
   `git -C <checkout> merge --ff-only --no-overwrite-ignore refs/remotes/<remote>/<name>`.
   When the reason says that no worktree has the branch checked out, run
   `git fetch . refs/remotes/<remote>/<name>:refs/heads/<name>`, which
   moves the branch only by a fast-forward. Git refuses the merge when it
   would overwrite an untracked or ignored file, and the fetch when a
   worktree uses the branch, also for a rebase. When the command fails,
   report its error, and leave the branch.

- When only session logs and Antigravity conversations keep a worktree,
  report the time when their window ends, and leave the worktree: a later
  run removes it. Do not wait, and do not ask the user to remove it. The same
  holds for an item that the plan keeps because its branch was created less
  than 60 minutes ago.
- Preserve repository data whenever cleanup or branch state is unsafe or
  uncertain.
- Report what was cleaned and retained: each `KEEP` line with its reason.
  Include issue and PR links, verified closures, and issues left open.
