# Gate the project lead with a session-checked plugin hook

> **Superseded in part (2027-01-01, issue #1226).** In Claude Code and Codex,
> a recorded session that starts again after a compaction or a resume is told
> to recover its step in progress. What the hook blocks does not change. Read
> [Steps in progress](0026-print-lead-guidance-before-its-action.md#steps-in-progress).

> **Superseded in part (2026-12-25, issue #1201).** In Claude Code, a prompt
> of the owner thread also gets the lead reminder in a session without a
> record. Read [Reminder in a new session](#reminder-in-a-new-session).

> **Superseded in part (2026-12-12, issue #1118).** The Stop hook checks
> the status line and Dashboard link. Read
> [Dashboard at Stop](#dashboard-at-stop).

> **Superseded in part (2026-12-12, issue #1045).** A lead can ask for
> renderer help without a request. Read [Prepare help](#prepare-help).
>
> **Superseded in part (2026-12-11, issue #747).** Antigravity also gets
> the lead reminder. Read [Antigravity reminder](#antigravity-reminder).
>
> **Superseded in part (2026-12-11, issue #1013).** Only new and changed
> waiting items need full lines.
> Read [Short waiting list at Stop](#short-waiting-list-at-stop).
> [Dashboard at Stop](#dashboard-at-stop) supersedes this rule.
>
> **Superseded in part (2026-11-22, issue #530).** The step script now also
> keeps the lead state, so it no longer only prints. In a recorded session,
> the hook allows only the step script's commands and reads of T3
> attachments (superseded in part by #531; read
> [GTD agent captures](#gtd-agent-captures)): the lead may no longer read,
> list, or remove its lead folder.
> Read [Lead state commands](#lead-state-commands) and
> [ADR 0008](0008-keep-project-lead-state-in-a-cli.md).
>
> **Superseded in part (2026-11-22, issue #531).** In a recorded session, the
> hook also passes the calls of a gtd-inbox capture: reads of the GTD binding
> and of the installed Productivity Skills plugin, the `gtd_sql.py` renderer,
> and whole-file writes of GTD JSON files outside every Git work tree. Read
> [GTD agent captures](#gtd-agent-captures).
>
> **Superseded in part (2026-11-24, issue #574).** A `start` run in a command
> list also records a session, as in `S=<script>; python3 $S start 2>&1 |
> head -80`. Read [Start in a command list](#start-in-a-command-list).
>
> **Superseded in part (2026-11-26, issues #612 and #621).** Only `init`,
> `takeover`, and a `start` of the thread that owns the lead state record a
> session, and `unmark` removes a wrong record. In a recorded session, the
> lead may also read the tool outputs that Claude Code saved for the session,
> and its gtd-inbox files. Read [Lead threads only](#lead-threads-only).
>
> **Superseded in part (2026-12-02, issue #703).** The renderer's `prepare`
> command writes one new request file. The renderer refuses the paths where
> the write rule blocks a lead's write. Read
> [Prepared request files](#prepared-request-files).
>
> **Superseded in part (2026-12-03, issue #672).** A Codex hook has no
> `T3CODE_THREAD_ID`. Without it, a Codex hook records a `start` only of a
> Codex session that the lead state lists for its owner. Its `unmark`
> removes the record when each lead state lists the sessions of its owner
> and none lists the session of the call. Read
> [Codex sessions](#codex-sessions).
>
> **Superseded in part (2026-12-03, issue #796).** In a recorded session,
> the hook also runs when a Claude Code or Codex turn ends (Stop). When the
> final message lacks the waiting list, it makes the lead continue once.
> Read [Stop check](#stop-check).
> [Dashboard at Stop](#dashboard-at-stop) supersedes the waiting list check.
>
> **Superseded in part (2026-12-03, issue #743).** In a recorded session,
> the lead may also run `--help` of an installed `approval_relay.py` and
> read that file. Read [Relay check reads](#relay-check-reads).
>
> **Superseded in part (2026-12-07, issue #973).** In a recorded session,
> the hook blocks a renderer `prepare` and a whole-file write of a GTD
> request when an inbox `create` has no `Source` line with a T3 thread
> link. Read
> [Agent captures name the lead thread](#agent-captures-name-the-lead-thread).

A project lead must give every task except its own lead actions to a worker
([#520](https://github.com/aeghnnsw/cc-toolkit/issues/520)). Text alone did
not hold this rule. The lead used native research agents (#476), and on
2026-11-22 it ran SSH probes, post-merge checks, and repo-cleanup itself. The
host's own guidance, such as "Do the work yourself when it is a handful of tool
calls", won over the skill text. The Claude Code documentation says that a
rule that must always hold belongs in a hook.

dev-skills now ships one hook for Claude Code, Codex, and Antigravity. It
starts in every session that has dev-skills, but it acts only in a session
that it has recorded as a project lead. (Superseded in part. Read
[Reminder in a new session](#reminder-in-a-new-session).) It records a session when that
session runs the `start` step of `t3_project_lead.py` from an installed copy
of the plugin. (Superseded by #612: only `init`, `takeover`, and a `start` of
the owner thread record a session; read [Lead threads only](#lead-threads-only).)
In a recorded session, it blocks shell commands, file reads,
and file edits outside the lead's actions, and native subagent calls. It also
reminds the lead to run `start` on each user message (Claude Code and Codex).
(Superseded in part. Read [Antigravity reminder](#antigravity-reminder) and
[Steps in progress](0026-print-lead-guidance-before-its-action.md#steps-in-progress).)
In every other session it exits at once and changes nothing.
(Superseded in part. Read [Reminder in a new session](#reminder-in-a-new-session).)

The lead may still read its lead folder and T3 attachments, which hold the
files that the user sends. It may list the names in `.scratch`, to find its
lead folder after a restart, and remove its lead folder when the project
ends. (Superseded: the lead may still read T3 attachments, but it may not
read, list, or remove its lead folder; read
[Lead state commands](#lead-state-commands).) It may not call T3 tools
through a terminal command.

The record is a file named by the session ID, in a per-user state folder
outside every repository and settings file. The hook writes it, so the step
script still only prints, and the record holds the same ID that the hook
compares later. (Superseded in part: the step script now also keeps the lead
state; read [Lead state commands](#lead-state-commands).) The ID stays the
same after T3 restarts a session, so the hook works at once after a restart.

Rejected alternatives:

- **Hooks in the skill's frontmatter.** Claude Code runs these only in the
  session that invoked the skill, which is the exact scope. But a live test
  showed that they stop when the `claude` process ends, for example after a
  resume in a new process, and Codex and Antigravity skills cannot declare
  hooks.
- **Hooks that T3 Code passes to one thread.** Codex can load hooks for one
  session from the configuration that starts its thread, but only the app
  that starts the thread can supply them. T3 Code has no way to add them.
- **Text only, with a retrospective check.** The rule had already failed as
  text twice. The close-out worker still lists the lead's other tool calls,
  as a second check.

ADR 0005 rejected a shipped `Stop` hook partly because it would run in every
session. This hook also runs in every session, but there it only checks for
a record and exits. (Superseded in part. Read
[Reminder in a new session](#reminder-in-a-new-session).) No session-only mechanism exists today on Codex and
Antigravity.

Consequences:

- Each tool call in each session with dev-skills starts one short process.
- When a lead changes to another provider, the new session has a new ID, and
  the hook does not act until that session runs `start`. (Superseded in
  part. Read [Reminder in a new session](#reminder-in-a-new-session).)
- Where the hook cannot decide in a recorded session, such as a command with a
  pipe or a path that it cannot resolve, it blocks the call: it fails closed.
- Antigravity has no prompt event, so it gets the block but not the reminder.
  (Superseded. Read [Antigravity reminder](#antigravity-reminder).)

## Antigravity reminder

Antigravity runs [PreInvocation](https://antigravity.google/docs/hooks/#preinvocation)
before each model call. In a [sandboxed CLI run](https://github.com/aeghnnsw/cc-toolkit/issues/747#issuecomment-7643729842)
with `agy` 1.5.25, each of two turns in one conversation needed two file
reads. Both turns had three calls numbered 0, 1 and 2. Injecting a system
message on call 0 added one message per turn. Only the CLI was tested.

For a recorded `conversationId`, send the lead reminder as a system message
in `injectSteps` only when `invocationNum` is the integer 0. This avoids a
second reminder after a tool result. Comparing `lastUserInput` would miss a
new turn when the user repeats a message. The tool gate stays on PreToolUse.

## Reminder in a new session

T3 Code can continue the lead thread in a new host session, which has no
record. In one such session, the first message named a skill, and the lead
did a worker's job, because nothing told it to run `start`.

On a Claude Code `UserPromptSubmit` in a session without a record, the hook
prints the lead reminder when `T3CODE_THREAD_ID` equals the owner of the lead
state in the Git working tree of the payload's `cwd`. It writes no record:
only the steps in [Lead threads only](#lead-threads-only) do that, and the
gate starts with the record. So the reminder repeats on each message until
`start` runs.

This check prints nothing when it cannot confirm the owner, unlike the
record check of `start`, which records the session in doubt. A wrong
reminder would tell a worker to act as the lead. The check never blocks a
prompt. It runs Git only for a prompt with `T3CODE_THREAD_ID`, so tool calls
and sessions outside T3 Code keep the fast exit.

Limits:

- **Codex.** A Codex hook has no `T3CODE_THREAD_ID` of its thread, and the
  lead state does not yet list the new session. Read
  [Codex sessions](#codex-sessions).
- **Antigravity.** The environment of its hooks is not measured.

On both hosts, a new session gets no reminder until the hook records it.

## Lead state commands

Added on 2026-11-22 for
[#530](https://github.com/aeghnnsw/cc-toolkit/issues/530).

The step script now keeps the lead state in the lead's working tree, as
[ADR 0008](0008-keep-project-lead-state-in-a-cli.md) records. The lead had
kept `lead.md` by hand, and in one batch those edits took 47 of 77 lead
calls. Now the project lead changes its state only through the script's
commands.

So in a recorded session, the hook allows only
`python3 "<script>" <subcommand> [arguments...]` as one simple command, and
reads of T3 attachments. It blocks every other shell command, every other
file read, and every file edit, so it also blocks reads, edits, and `rm` of
the lead folder. (Superseded in part: the hook also passes the calls of a
gtd-inbox capture; read [GTD agent captures](#gtd-agent-captures).)
(Superseded in part by #621: it also allows reads of the saved tool outputs
of the session and of gtd-inbox files; read
[Lead threads only](#lead-threads-only).) (Superseded in part by #743: it
also allows the `--help` run and reads of an installed `approval_relay.py`;
read [Relay check reads](#relay-check-reads).) A direct edit would go around the life cycle that the script
enforces. The lead needs no direct read, because `start`, `show`, and
`waiting` print the state. It also no longer needs to list or remove the
folder: the script finds it, and `finish` deletes it. As before, only a
three-word `python3 "<script>" start` records a session. (Superseded: that
command also records a session in a command list; read
[Start in a command list](#start-in-a-command-list).) (Superseded by #612:
`start` records only the owner thread, and `init` and `takeover` also
record; read [Lead threads only](#lead-threads-only).)

The hook still writes the session record. The record stays in the per-user
state folder, which a sandboxed shell command cannot write, and it holds the
same ID that the hook compares later.

## GTD agent captures

Added on 2026-11-22 for
[#531](https://github.com/aeghnnsw/cc-toolkit/issues/531).

A project lead keeps agent captures of what waits on the user when the user's
instructions ask for them. Its workers are child tasks, so they add none. But
the hook blocked five calls of a gtd-inbox capture: the reads of the installed
gtd-inbox files and of the GTD binding, the writes of the private binding copy
and the request file, and the `gtd_sql.py` renderer. Only the Supabase MCP call
passed.

So in a recorded session, the hook also passes exactly these calls:

- A read of the GTD binding, or of a file in an installed Productivity Skills
  plugin: a folder with `scripts/gtd_sql.py` and `references/gtd-cloud.md`
  outside every Git work tree.
- `uv run --no-project [uv options] python <plugin>/scripts/gtd_sql.py
  [arguments...]` as one simple command. Only `--python <version>`,
  `--no-cache`, `--offline`, `-q`, and `--quiet` can also come before
  `python`. Without `--no-project`, uv creates an environment in a project
  folder, and a `--python` value other than a version can name any program.
- A whole-file write with the file edit tool of a `.json` file at an absolute
  path outside every Git work tree. Its content is a GTD binding or a GTD
  request, and the file is new or holds one already. A write in the folder of
  the GTD binding stays blocked, because only gtd-setup changes the binding. A
  relative path, `~`, or a `..` that a host can resolve in another way also
  stays blocked.

(Superseded in part by #973: the hook blocks a `prepare` and a request
write when an inbox `create` has no `Source` line with a T3 thread link;
read
[Agent captures name the lead thread](#agent-captures-name-the-lead-thread).)

The renderer reads files only to validate them and writes none, so it gives
the lead no other read or write. (Superseded by #703: `prepare` writes one
new request file; read [Prepared request files](#prepared-request-files).) The lead follows gtd-inbox as written, and
GTD, gtd-inbox, and the renderer do not change. The lead state stays
independent of GTD. Where the hook cannot decide, such as for a path that it
cannot resolve or a Git check that fails, it blocks the call.

Rejected alternatives:

- **Shell writes of the private files.** Agents wrote them with `cp`, a
  heredoc, or `python3 -c`, which the hook cannot check as one simple command.
- **The renderer writes the private files.** The hook would need no write
  exemption, but the GTD procedure would change for every user and host.
  (Superseded in part by #703 for the request file; read
  [Prepared request files](#prepared-request-files).)
- **No private files.** The renderer could take the request inline and read the
  binding directly, but the GTD contract keeps a binding copy and a saved
  request for an exact replay.

Consequences:

- A lead writes the files where its edit tool needs no prompt, such as the
  Claude Code session scratchpad. A write in the lead's worktree stays blocked.
- In a sandboxed Codex shell, uv cannot lock its default folder, so
  `--no-cache` passes.
- The same calls also serve the other GTD skills. Only the step text limits the
  lead to agent captures.

## Start in a command list

Added on 2026-11-24 for
[#574](https://github.com/aeghnnsw/cc-toolkit/issues/574).

After a change of provider, a lead had a new session ID and ran `start` only
in command lists, such as `S=<script>; python3 $S start 2>&1 | head -80`.
The hook recorded nothing, and the gate was off for 36 minutes.

So the hook also reads a call in a session without a record as a command
list: simple commands joined by `;`, `&&`, `||`, `|`, `|&`, `&`, or a new
line. It drops redirects, their targets, and comments. It records the
session when one simple command is exactly `python3 "<script>" start` and
the script passes the same check as before: the hook's own copy, or a copy
outside every Git work tree. (Superseded in part by #612: such a `start`
records only the owner thread, and `init` and `takeover` also record; read
[Lead threads only](#lead-threads-only).) A command of only variable assignments, also
after `export`, sets them for the later commands, as in bash. An assignment
in a pipeline, one that runs with `&`, or one before a command word does
not.

A record must name a qualifying script, so the hook records nothing when it
cannot resolve the path. It reads no list with a subshell, a group, a
command or process substitution, a here-document, a reserved word such as
`if` or `while`, or a builtin that changes variables or runs other code,
such as `unset`, `declare`, `eval`, or `source`. It reads no command after
`exit` or `exec`. A word with a glob or an unset variable cannot match, and
after `cd`, `pushd`, `popd`, or an unknown command word a relative path
cannot match. A wider match would gate a session that is not
a lead, and the gate blocks the `rm` of its record. A record only turns the
gate on. The gate does not change: in a recorded session it allows one
simple command, so it blocks the same command list from the next call, and
only the three-word `start` refreshes the record.

## Lead threads only

Added on 2026-11-26 for
[#612](https://github.com/aeghnnsw/cc-toolkit/issues/612) and
[#621](https://github.com/aeghnnsw/cc-toolkit/issues/621).

A worker thread ran `start` when the skill's command reached it. The hook
recorded the worker's session and blocked its work
([#612](https://github.com/aeghnnsw/cc-toolkit/issues/612)). The user chose
to keep `start` open to every thread and to change what records a session.

Now `init <slug>`, with an optional `--also`, and `takeover` record a
session in any thread: each makes a lead. A `start` records a session only
when `T3CODE_THREAD_ID` in the hook's environment is the owner of the lead
state in the Git working tree of the call's cwd. (Superseded in part by
#672: a Codex hook without it checks the owner's Codex sessions; read
[Codex sessions](#codex-sessions).) A working tree without a
lead state records nothing, so a worker in its own worktree is never
recorded. The command forms of
[Start in a command list](#start-in-a-command-list) still apply.

The check fails closed. When a lead state may be there and the hook cannot
tell its owner, `start` records the session: without `T3CODE_THREAD_ID` or
an absolute cwd, or with a lead state that the hook cannot read or that has
no owner. On 2026-11-26, the Claude Code process that T3 Code started had
`T3CODE_THREAD_ID` in its environment, which its hooks inherit. The Codex
app-server daemons had none, so a Codex hook may lack it. Then a `start` in
the lead's working tree records the session of any thread. (Superseded by
#672: a Codex hook without it checks the owner's Codex sessions; read
[Codex sessions](#codex-sessions).)

`t3_project_lead.py unmark` removes a wrong record. In a recorded session,
the hook removes the record before the script runs, only when it can tell
that the thread is not the lead: the hook has `T3CODE_THREAD_ID`, the
worktrees of the repository of the session's cwd hold a lead state, and
another thread owns each one. (Superseded in part by #672: a Codex hook
without it also removes the record when each lead state lists the sessions
of its owner and none lists the session of the call.) Otherwise it blocks
the call with the reason and keeps the record. The record covers the whole session, so a call whose
Codex `workdir` or Antigravity `Cwd` names another folder also keeps it. A
repository without a lead state, as after `finish`, keeps the record too: a
finished lead thread is still a lead thread, and only the user settles it.
The script makes the same check and changes no lead state. The reminder on
each user message names `unmark` for a thread that is not the lead.

In a recorded session, the read rule also allows the tool outputs that
Claude Code saved for the session, and gtd-inbox files
([#621](https://github.com/aeghnnsw/cc-toolkit/issues/621)). Claude Code
saves an output over its inline limit in `<folder>/<session>/tool-results/`,
next to the transcript `<folder>/<session>.jsonl` that the payload names,
and shows a preview, so a lead could not read a long `show` output. A
payload without such a transcript path, as from Codex and Antigravity,
allows no saved output. A gtd-inbox file is a `.json` file outside every Git
work tree whose content is a GTD binding or request, by the content check
of the write rule.

## Hook stamp

Added on 2026-12-01 for
[#707](https://github.com/aeghnnsw/cc-toolkit/issues/707).

After a plugin update, Codex skipped the dev-skills hooks until the user
trusted them again, and nothing showed the lead that its gate and reminder
had stopped. So the PreToolUse hook now writes a hook stamp, a file with the
UTC time, in the lead folder of the call's working tree, for each `start`
call that it allows. Each `start` removes the stamp, and the owner's `start`
without one prints a hook check line. The stamp is in the lead folder, not
in the per-user state folder, because the step script finds the lead folder
but does not know the host's session ID.

Rejected alternative: a stamp on each user message (UserPromptSubmit). A
second `start` in one turn would find no new stamp, and Antigravity has no
UserPromptSubmit hook, so both would warn falsely. The gate and the reminder
are in one hooks file, so a `start` call without a stamp also shows a
missing reminder.

The hook cannot follow a `cd` before the step, so such a call gets no stamp.
So the hook check line first asks for one more `start` as one simple
command, and only a second line means that no hook ran.

## Prepared request files

Added on 2026-12-02 for
[#703](https://github.com/aeghnnsw/cc-toolkit/issues/703).

One GTD write took a lead four or five calls: `uuid`, a whole-file write of
the request file, `apply`, and the SQL tool call. Leads also typed request
UUIDs by hand, which the cloud contract forbids. Now the renderer's
`prepare` command makes the UUIDs, writes the request file, and prints the
call, so a write takes two calls. The request is one single-quoted
argument, because the hook passes the renderer only as one simple command
with no redirect.

So the renderer now writes one file, within the limits of the write rule
above:

- It creates a new file and never replaces one.
- The file holds a GTD request that the renderer checked.
- The file name ends in `.json`.
- It refuses a path in the folder of the GTD binding, under any spelling of
  the folder's name, and a path in a Git work tree: a folder that holds a
  `.git` entry, or a folder below one. A folder that it cannot check counts
  as refused.

The hook does not change. The renderer checks the path that it opens, so a
relative path or `~` cannot resolve in another way, and every user and host
gets the same limits.

Rejected alternatives:

- **A path check in the hook for `prepare`.** The hook would check a path
  that the renderer resolves again, and users without the hook would get no
  limit.
- **No path limit.** A lead could write a file in its worktree, which the
  write rule blocks.

Consequence: a work tree that Git finds only through `GIT_DIR` or
`core.worktree`, with no `.git` entry, passes the renderer's check.

## Codex sessions

Added on 2026-12-03 for
[#672](https://github.com/aeghnnsw/cc-toolkit/issues/672).

A Codex hook has no `T3CODE_THREAD_ID`, so a `start` of any Codex thread in
the lead's working tree recorded its session. The hook then blocked that
thread's work, and `unmark` refused to remove the record.

Measured on 2026-12-03 with Codex 0.173.0: `codex exec` and then
`codex exec resume` ran a `PreToolUse` probe hook, with T3 Code's
per-thread override `shell_environment_policy.set.T3CODE_THREAD_ID`. The
hook's environment had no `T3CODE_THREAD_ID`, `CODEX_THREAD_ID`, or
`CODEX_SESSION_ID`. A shell command had all three. The payload `session_id`
was the shell's `CODEX_SESSION_ID` in both runs. The Codex source
(`rust-v0.173.0`) agrees: a hook gets a snapshot of the app-server
environment, and a resume keeps the session ID, also after an app-server
restart. T3 Code sets `T3CODE_THREAD_ID` only through
`shell_environment_policy.set`, and one app-server serves every Codex thread
of a provider instance. So T3 Code cannot give a hook a per-thread
variable.

Now the step script lists the owner's Codex sessions in the lead state, in
the field `owner_sessions`: the owner's thread ID and the newest 10
`CODEX_SESSION_ID` values. `init` and a `takeover` by another thread start
the list. The owner's `start` adds a missing session. Without
`CODEX_SESSION_ID`, as in Claude Code, these commands write no list. An
empty list would not tell a lead outside Codex from a Codex shell that lacks
the variable.

In a Codex hook without `T3CODE_THREAD_ID`, a `start` records only a session
that the list of the current owner holds. The hook uses only one form of the
list: the owner's thread ID and at least one session ID. In each other case,
a `start` records any session, as before, and the check fails closed. These
cases include no list, a list of another thread, and a list in another form.
A `takeover` of an older script keeps the list of the earlier owner, so it
leaves a list of another thread. `unmark` removes the record when each lead
state of the repository has an owner and a list of that owner, and none
lists the session of the call. Claude Code and Antigravity hooks do not
change.

A T3 thread gets a new Codex session after one of these events: a change to
a Codex instance with another `CODEX_HOME`, a change from Claude to Codex, a
"fresh context" send, or a failed resume. Then the hook does not record the
owner's first `start`. That `start` adds the session to the list. It finds
no hook record of the session, so it prints the session check line, which
asks for one more `start`. The second `start` records the session. When the
line comes again, the hook cannot record the session, as when its payload
names another session ID, and the lead adds a waiting item.

Rejected alternatives:

- **A `PostToolUse` hook that records the session after the script runs.**
  It closes the gap of one `start`, but each shell call of every Codex
  session with dev-skills then starts a second hook process.
- **Ask T3 Code to pass `T3CODE_THREAD_ID` to the hook.** One app-server
  serves every Codex thread of an instance, so its environment cannot name
  one thread.
- **Keep the fail-closed record of any Codex session.** A Codex worker in
  the lead's working tree stays blocked.

Consequence: until its second `start` in a new Codex session, the hook does
not hold the owner to lead actions. The probe ran `codex exec`, not T3
Code's app-server; both use the same hook code.

## Stop check

A lead must end each turn with the "Waiting on you" list as the step script
prints it: the header with its count, each item number, and each link.
(Superseded by [Dashboard at Stop](#dashboard-at-stop).)
(Superseded in part by [#1013](#short-waiting-list-at-stop).) The
Codex leads examined in
[#796](https://github.com/aeghnnsw/cc-toolkit/issues/796) rewrote 45 of 45
lists, also when the copy rule of the `report` step was in view. Their base
instructions say to write the final answer anew for the reader, and the
leads followed them, not the skill text.

So in a recorded session, the hook also runs on the Stop event of Claude
Code and Codex. It reads the final message from `last_assistant_message`
and compares it with the waiting list of the current lead state. The
message passes when it holds the header with its count, and the number and
the whole link of each item.
(Superseded by [Dashboard at Stop](#dashboard-at-stop).)
(Superseded in part by [#1013](#short-waiting-list-at-stop).)
Only the text that the user reads counts, so a
line in a code block, an HTML comment, or an HTML element does not. A link
counts only as a whole link, not as the start of a longer one. Otherwise the
hook returns
`{"decision": "block", "reason": ...}`, and the reason holds the exact list
to copy. (Superseded in part by [Dashboard at Stop](#dashboard-at-stop).)
Codex adds the reason to the turn as a user message, which its base
instructions rank above a skill.

The hook blocks at most once in a turn: it lets the turn end when
`stop_hook_active` is true. Codex has no limit on repeated blocks, and
Claude Code stops after 8. It checks only a thread that owns the lead state,
by the owner check of `start` (`owns_lead`), so an earlier owner after a
takeover is not held to the list of the new owner.
(Superseded in part by [Dashboard at Stop](#dashboard-at-stop).)
A working tree without a
lead state, as after `finish`, has no list, so the turn ends. Where the
check cannot decide, as with no final message in the payload or a lead state
that it cannot read, it blocks once: it fails closed.

Antigravity keeps the text rules only. Its Stop hook can continue a turn,
but its input has no field with the final message, and the format of its
transcript file is not documented.

ADR 0005 rejected a shipped Stop hook for agent captures: it runs in every
session, costs one more agent turn at each stop, and a hook cannot tell
whether an item needs the user. Here the hook acts only in a recorded
session, as the gate does, and exits at once in every other session. It
costs one more turn only when the list is missing, and its check is
mechanical. (Superseded in part by [Dashboard at Stop](#dashboard-at-stop).)

Rejected alternatives:

- **More text only.** The copy rule now also stands in `REPORT_FORM`, the
  reminder, and step 4 of the skill, and each change of an item prints the
  list. (Superseded by [Dashboard at Stop](#dashboard-at-stop).)
  Text did not change a Codex final message in #796.
- **Block until the list is there.** A model that rewrites the list again
  would loop: Codex has no limit, and each block costs a turn.

Consequences:

- After a plugin update, Codex runs the Stop hook only after the user trusts
  it, as for every dev-skills hook.
- Each turn end in each session with dev-skills starts one short process.
- A lead whose second final message still lacks the list ends its turn
  without it. (Superseded in part by [Dashboard at Stop](#dashboard-at-stop).)

## Relay check reads

A lead sends an approval relay in the form that the `answer` step prints,
but a worker's check can be another copy of `approval_relay.py`
([#742](https://github.com/aeghnnsw/cc-toolkit/issues/742)). The hook
blocked the lead's `--help` run of the check, its `ls` of the scripts
folder, and its read of the file
([#743](https://github.com/aeghnnsw/cc-toolkit/issues/743)). So the lead
could not see the relay form that the worker's check accepts, and a worker
refused a relay that the newest copy accepts.

Now the gate also allows two kinds of call in a recorded session:

- one simple command `python3 <copy> --help` or `python <copy> --help`,
  with exactly these three words;
- a read of a copy, with the read tools or one `cat`, `head`, `tail`, `wc`,
  `grep`, or `sed -n` command, as for the other allowed reads.

A copy is the absolute path of a file named `approval_relay.py` that is the
hook's sibling, or a file outside every Git work tree, as an installed copy
is. This covers the path that a worker's brief names: the version folder of
the lead's copy when the lead wrote the brief. In a shell command, the hook
reads the words twice: as the shell gets them, and with nothing expanded.
The words must be the same. So a path that needs the working folder, `~`,
or `$NAME` blocks: a command in list form does not expand `~`, and the
shell can give `$NAME` another value than the hook's environment. Each
other run of the check, also `-h`, a copy in a Git work tree other than the
sibling, a listing of the scripts folder, and a read of another script
still block. When the hook cannot tell whether a folder is in a Git work
tree, it blocks.

Rejected alternative: allow only the sibling version folders of the hook's
own plugin root. The rule is narrower, but it differs from the rule for
installed copies of the step script, and it blocks a brief that names the
copy of another host's plugin cache.

Consequence: since a copy runs the newest installed copy
([ADR 0014](0014-relay-the-users-answer-to-any-decision.md#newest-installed-copy)),
the `--help` of any installed copy from this change on prints the form of
the newest installed copy, the form that a worker's check accepts.

## Agent captures name the lead thread

Some agent captures of a lead named their source only in words, such as
`Source: <lead name>, item <N>`. `read --source '<link>'` keeps an item only
when a word of a `Source` line equals the link, so the duplicate check of
gtd-inbox could not find such a capture, and the user could not find its
lead thread. The GTD decision queue also reads the `Source` line to find
where an answer goes.

Now lead action 8 of `start` says: start the notes of each capture with
`Source: <T3 thread link of this thread>, item <waiting item number>`, and
put a worker's thread link in the Context line. A worker's thread link stays
out of the `Source` line, because the user's decision relay sends an answer to the
thread of that link, and never to a worker thread.

In a recorded session, the hook reads each `create` whose `data.kind` is
`inbox`: in the operations of
`gtd_sql.py [--config <path>] prepare <request> '<operations>'`, and in the
content of a whole-file write of a GTD request. The call blocks unless the
notes have a `Source` line with a word that is a T3 thread link with a UUID
in each ID, the link form of
[A lead's issue names its source thread](0008-keep-project-lead-state-in-a-cli.md#a-leads-issue-names-its-source-thread).
The hook reads the line as `read --source` does, so a link in `<link>`,
`[text](link)`, backticks, or with a trailing comma passes. Only ASCII white
space separates the words. The PostgreSQL class `[[:space:]]` of
`read --source` depends on the database locale, and each locale holds the
ASCII white space. So the hook finds no link that `read --source` cannot
find. The hook cannot tell which thread the link names, because a Codex
hook may lack `T3CODE_THREAD_ID`. Other operations, such as
`delete_capture`, pass.

The check fails closed. The hook blocks notes that are missing or not a
string, a `prepare` in another form, such as after an abbreviated
`--config` or with other words, and operations that are not a JSON list of
objects. (Superseded in part. Read [Prepare help](#prepare-help).)
Like the other checks, it catches the mistakes of a cooperative
lead, and it gates only a recorded lead session.

`dev-skills/tests/test_lead_hook_gtd_inbox.py` and
`dev-skills/tests/test_t3_project_lead.py` check these rules.

## Prepare help

The commands `prepare --help` and `prepare -h` display usage and take no
request. The hook allows these exact arguments after the optional
`--config` prefix. A second option cannot stand in for the config path.
A help flag with extra arguments grants no exemption.

When the lead needs an agent capture, `wait --capture` uses the host's
skill resolver to show the active renderer. This avoids an old cached
version. The lead supplies its thread link because the lead state keeps
only the thread ID. Both the guidance and the hook reject malformed
percent escapes so the duplicate check can use the source link.

## Short waiting list at Stop

The Stop check compares the visible end of the message with the list that
the step script prints. It checks the total, the unchanged numbers, and
the details of each new or changed item, including links and recommendations.
This lets the lead omit repeated links without losing a changed decision.
(Superseded by [Dashboard at Stop](#dashboard-at-stop).)

Only a matching message from a known owner updates the record, including
a correction after a block. The hook still blocks at most once per turn.
An uncertain owner still gets the check. See
[ADR 0008](0008-keep-project-lead-state-in-a-cli.md#short-waiting-list)
for the record and the Antigravity command.

## Dashboard at Stop

Copying a long waiting list costs tokens and introduces errors. The
[lead dashboard](0008-keep-project-lead-state-in-a-cli.md#lead-dashboard)
keeps the details available. The Claude Code and Codex Stop hook now checks
the exact status line from the step script, including the four counts and
the Dashboard link. The line must end the message and be visible outside
code and hidden HTML. The lead can answer the user before that line.

Under the lead lock, the hook checks the current state. A known owner must
have both dashboard files in sync before the hook records a matching
report. A missing or incorrect line gets at most one correction with the
expected line. A matching correction counts. An uncertain owner still gets
the check but cannot record a report. A different owner or a missing lead
state after `finish` needs no check.

If synchronization fails, the lead reports only the error and pauses until
`start` succeeds. The hook can request the error once. It supplies no
waiting list and records no report. This check helps a cooperative lead
catch mistakes. It cannot establish that the user opened the dashboard.
