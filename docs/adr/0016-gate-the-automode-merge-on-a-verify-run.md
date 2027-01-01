# Gate the automode merge on a verify run, with gate modes

> **Superseded in part (2026-12-03, issue #767).** When a session loads the
> matt-automode skill, the hook adds one line of context, also in a session
> without a session record. Read
> [A line when the skill loads](#a-line-when-the-skill-loads).
>
> **Superseded in part (2026-12-04, issue #793).** The hook reads the checks
> of the PR head on GitHub, and blocks a merge while a check is pending or
> failed, in every mode. Read
> [The checks of the PR head](#the-checks-of-the-pr-head).
>
> **Superseded in part (2026-12-04, issue #824).** The body of a
> here-document with a quoted delimiter is data in a call of exact forms,
> such as `cat > <file>`, and `git merge-base` names no merge. Read
> [Here-documents and git merge-base](#here-documents-and-git-merge-base).
>
> **Superseded in part (2026-12-12, issue #1042).** The hook recognizes
> merge text in filters, known reads and quoted bodies before a read or
> a GitHub body-file operation. Read
> [Merge text in data](#merge-text-in-data).
>
> **Superseded in part (2026-12-20, issue #1138).** A plain reply approves a
> limit question that the lead posts inside its formatted message. Read
> [A plain reply to a limit question](#a-plain-reply-to-a-limit-question).
>
> **Superseded in part (2026-12-22, issue #1180).** A yes to a limit
> question can name the item number that labels the question. Read
> [A yes that names its item](#a-yes-that-names-its-item).

Slice A of the enforced matt-automode workflow made `matt_automode.py` keep the run
state, show the next step, and gate phase 4
([ADR 0015](0015-keep-the-automode-run-state-in-a-step-script.md)). It added
no hook, so a gate works only when the agent runs the script. Two recorded
failures remain
([#754](https://github.com/aeghnnsw/cc-toolkit/issues/754)):

- An agent lost its position after a context summary (5 records in #752).
  The `status` view shows the position, but only when the agent runs it.
- A merge had no check of the work. Claude Code tells Claude to run a
  project skill named `verify` before each commit, but nothing checks that
  it ran. Proposal 2 of the dev-skills review asked for a check, not a new
  text rule.

Facts from research (2026-12-03):

- Claude Code 2.1.335 keeps the session ID after a compaction. A live test
  compacted a session with `/compact`. Each hook event got the same
  `session_id`, the transcript file stayed the same, and
  `CLAUDE_CODE_SESSION_ID` in the Bash tool matched it. In 38 recorded
  transcripts with 53 compactions, the session ID never changed.
- A typed `/verify` fires `UserPromptExpansion` with `command_name`
  `verify`. A model call fires `PostToolUse` for the `Skill` tool with
  `tool_input.skill` `verify`.
- The recorded transcripts hold about 3,300 Edit and Write calls and about
  3,300 file writes through the shell, such as heredocs, `sed -i`, and
  `git apply`.

The user decided on 2026-12-03, in the worker thread of #754:

1. The verify check is a gate at the merge of an automode run, in a hook.
   It is not a text rule and not a commit gate.
2. A content record proves the verify run, not a transcript search.
3. A project with no verify skill passes, and the record says "no verify
   skill".
4. One tracked file in each project sets the gate modes. Each gate starts in
   observe mode. Only the user merges a change of that file.
5. The first hook slice is the session record, the reminder, the verify gate
   at the merge, the gate settings file, and the gates part of `status`, for
   Claude Code only.

The user's decision 2 of ADR 0015 applies: the agent cannot override a
blocked merge, and no block lifts by itself after repeated tries.

Decisions:

1. **A session-checked hook.** The automode hook of dev-skills acts only in
   a session with a session record for an open automode run that the session
   owns. (Superseded in part on 2026-12-03 by #767: the gates and the
   reminder act only there, and a skill load gets one line of context in
   each session. Read
   [A line when the skill loads](#a-line-when-the-skill-loads).) As in
   [ADR 0007](0007-gate-the-project-lead-with-a-session-checked-hook.md),
   the session record is a file named by the session ID, in a per-user state
   folder outside every repository. The hook writes it when the session runs
   a command of the step script that ships beside the hook; a copy of the
   script elsewhere does not count. A run with an owner (a T3 thread) counts
   only for a session of that thread. When a session has open runs in
   several work trees, the hook uses the run of the work tree of the call,
   and a merge that it cannot place blocks. The hook deletes session records
   that are older than 30 days.
2. **A reminder after a compaction or a resume.** For a recorded session
   with an open run, the hook adds one line of context: run `status` before
   the next step. The reminder blocks nothing.
3. **A content record proves the verify run.** When the verify skill
   starts, the hook stores a verify run in the run state: the time, HEAD,
   and the Git object ID of each file that differs from HEAD. At the merge,
   each file that the PR changes, other than docs and tests, must have the
   same object ID at the head as in one verify run. A file that did not
   differ from HEAD at the verify run counts with its object ID at that
   HEAD. So the gate also sees a change by the shell or by a rebase, and it
   parses no transcript. A symbolic link counts with its link text and a
   submodule with its commit, as Git stores them. It shows that the verify
   skill started on the content, not that it passed.
4. **The project's verify skill.** It is a tracked
   `.claude/skills/verify/SKILL.md` at any folder depth, read at the default
   branch. A personal skill does not count: a typed `/verify` counts only
   when Claude Code gives the project as its source, and a Skill tool call
   counts only when no personal skill or command has the name `verify`. A
   nested project skill, such as `apps/web:verify`, counts when its folder
   has the skill. Without a project verify skill, the gate passes with "no
   verify skill".
5. **Gate modes in one tracked file.** `.dev-skills/automode-gates.json`
   sets the mode of each gate: `off`, `observe`, or `enforce`. The hook reads
   it at the default branch of origin, so a PR cannot change the gate of its
   own merge. Before it reads the file, the hook compares the local default
   branch with origin; a local branch that differs blocks the merge until
   `git fetch origin`. A missing file or key means observe, so each gate
   starts in observe, also the gates of later slices. In observe mode, the
   hook allows the merge, stores an observation, and tells the agent what
   enforce mode would block.
6. **The user merges a change of the gate settings file.** In a recorded
   session, the hook blocks a merge of a PR that changes the file, in every
   mode.
7. **The hook reads a merge with an accept rule of exact forms, and fails
   closed.** It accepts `gh pr merge [<PR>] --match-head-commit <40-hex SHA>`
   in plain words: the known options of `gh pr merge` other than `--auto`,
   each as a word of its own, the SHA as a literal after its option, no
   `GH_REPO` or `GH_HOST`, a known folder (no `cd` before it), and origin as
   the repository. It accepts the T3 merge tool with a 40-hex
   `expectedHeadSha`, an integer number or none, origin or no repository,
   and no `stack`, `auto`, `environmentId`, or other key. It allows the `gh`
   calls that cannot merge: `gh pr` with a known subcommand other than
   `merge`, `gh api` reads, `gh api` writes that name no merge and no
   `enqueue` (also in percent-encoding) and read no file, and the other
   known `gh` commands. The words of a data command, such as `echo`, `grep`,
   or `git commit -m`, are data when no pipe, shell, or interpreter of the
   call can run them. A commit message or a PR body in a here-document is
   data in one exact form: a quoted delimiter, as in
   `git commit -m "$(cat <<'EOF' … EOF)"` or
   `gh pr create --body "$(cat <<'EOF' … EOF)"`, with only plain commands
   after `&&` on the last line. (Superseded in part on 2026-12-04 by #824:
   a here-document body is also data in a call of exact forms. Read
   [Here-documents and git merge-base](#here-documents-and-git-merge-base).)
   Each other call that may merge blocks in
   every mode. These calls are:
   - an unknown `gh` command (an alias or an extension), and
     `gh extension exec`;
   - a `gh` call through another command that is not a complete safe call,
     and a `gh` call that takes words from its input, as through `xargs`;
   - a shell or an interpreter that runs code from its input in a call that
     names `gh`, and a word of another command that names `gh` in a form
     that may merge;
   - a command that the hook cannot read as plain words and that names `gh`
     in a form that may merge (superseded in part by
     [Merge text in data](#merge-text-in-data)).
   - a `gh` word that the hook finds in no command, such as after `exec` or
     in a comment.

   A merge also blocks when the local repository lacks its head, and when
   the hook cannot read the default branch, the gate settings file, the
   session record, or the state folder. An error of the hook also blocks.
   The block names the reason and the next step. The agent has no override
   for a block.
8. **Claude Code only.** Codex and Antigravity get no automode hook. Their
   `status` says "Verify: not checked", because no session of the run has a
   session record. Antigravity stays off until
   [#746](https://github.com/aeghnnsw/cc-toolkit/issues/746) is triaged and
   a live test passes.
9. **The hook writes through the step script.** The run state keeps schema
   1 and gains three lists: the recorded sessions, the verify runs, and the
   merge checks with their observations. A state without them reads as
   empty lists. The hook changes the run state only through the functions of
   the step script, under its lock. `status` and the hook share one check
   function for the verify gate.

## Considered options

- **A text rule to run verify.** Text rules did not hold the phase order
  before (#458), and Claude Code already asks for verify at each commit.
- **A commit gate.** It runs at each commit, and Claude Code already asks
  for verify there. The merge is the one command that ships the content.
- **A transcript search for a verify run after the last Edit or Write
  call.** It misses about half of the file writes, which go through the
  shell, and it parses a transcript format that is not documented.
- **Modes in a user setting or an environment variable.** No review sees a
  change of it, and a variable does not reach the sessions that T3 Code
  starts.
- **Modes read at the PR head.** A PR could then turn off the gate of its
  own merge.
- **Each gate starts in enforce mode.** No observation then shows how often
  a gate would block before it blocks.
- **A grader that checks the verify result.** It costs one more agent run
  for each merge, and no script can decide whether its result is true.

## Consequences

- The gate shows that the verify skill started on the content that merges,
  not that it passed.
- No project of the user has a verify skill today, so each merge check
  records "no verify skill" until a project adds one.
- An agent that never runs the step script has no session record, and the
  hook checks nothing, as with the lead hook.
- In a recorded session, a merge that the hook cannot read blocks also when
  the verify gate is off, because the settings file rule needs the head.
- The accept rule also blocks some calls that do not merge in a recorded
  session: text that names `gh` and a merge in a command that the hook
  cannot read as plain words, and a `gh` word in a shell comment, such as
  `ls # check gh later`. (Superseded in part for known reads by
  [Merge text in data](#merge-text-in-data).)
  The block of a comment is intended: the hook does
  not tell a comment from a word that bash runs. The block says that the
  call may merge, and the agent then writes the text to a file and gives
  the file, as in `git commit -F <file>`. (Superseded in part on
  2026-12-04 by #824: such text passes in a here-document of the exact
  forms, and beside `git merge-base`. Read
  [Here-documents and git merge-base](#here-documents-and-git-merge-base).)
- The gates stop a mistaken agent, not a hostile one (ADR 0015). A command
  that the hook cannot read as plain words and that builds the word `gh`
  inside a substitution passes, and so does a file that a command runs.
- `gh event`, which gh 2.105.0 adds, is a known `gh` command that cannot
  merge. It prints the text of its `--jq` or `--template` option, which can
  hold a merge. So a call that names `gh event` passes only when no pipe,
  shell, or interpreter of the call can run text, and the call has no
  command or process substitution. A note that names `gh event` in a code
  span, in a here-document that the hook cannot read as plain words, thus
  blocks. (Superseded in part on 2026-12-04 by #824: such a note passes in
  a here-document with a quoted delimiter in a call of exact forms. Read
  [Here-documents and git merge-base](#here-documents-and-git-merge-base).)
- A known `gh` command wins over an alias or an extension of its name only
  from the gh release that adds it. On an older gh, a name such as `event`
  can run an alias or an extension, which the hook does not read.
- The hook reads no GitHub state. (Superseded in part on 2026-12-04 by
  #793: the hook reads the checks of the PR head. Read
  [The checks of the PR head](#the-checks-of-the-pr-head).) The settings
  file rule and the verify
  gate compare the PR head with the default branch, not with the base of
  the PR, so a PR to another branch can pass or block in error; the modes
  still come from the default branch. When the base branch requires the
  GitHub queue of merges, `gh pr merge` turns on auto-merge while checks
  are pending, and a later push can merge content that the hook did not
  check.
- A rebase that changes a file other than docs and tests needs a new verify
  run before the merge.
- The later slices (the merge-permit gate, and the gates for `git commit`,
  `gh pr create`, and `gh issue close`) add their keys to the same file,
  and each starts in observe mode. Read
  [The merge-permit gate](#the-merge-permit-gate).

## A line when the skill loads

The user decided on 2026-12-03 that the hook tells a session that loads
matt-automode to run `init`
([#767](https://github.com/aeghnnsw/cc-toolkit/issues/767)). An agent that
loads the skill and never runs the step script has no run state and no
session record, so no gate acts and nothing tells the agent so. The hook
already ran on each Skill tool call, but it did nothing without a session
record.

- The hook acts on a Skill tool call that did not fail and on a typed skill
  command, when the skill name is exactly `matt-automode` or
  `dev-skills:matt-automode`. The hook entry for typed skill commands
  matches `verify` and these two names exactly. The Claude Code hooks
  reference shows a typed plugin skill with its qualified name; no live test
  measured it.
- With no open automode run in the Git working tree of the call, the line
  says to run `init <slug>`, then `status`, with the command of the step
  script beside the hook. With an open run, it names the run and says to run
  `status`. When the hook cannot tell, it says to run `status`, which names
  `init` when no run is open. The line does not check the owner thread;
  `status` shows it.
- The line reads only. It writes no session record and no run state, and it
  blocks nothing. A skill load is never a merge call, so each block of the
  hook stays the same, in the same sessions. The session record stays the
  entry of each gate: only a command of the step script writes it.
- Codex and Antigravity still get no automode hook (decision 8).

## The checks of the PR head

The user decided on 2026-12-04 that the hook reads the checks of the PR
head ([#793](https://github.com/aeghnnsw/cc-toolkit/issues/793)). The
`master` branch requires no status check, so GitHub allows a merge while a
check runs or after a check fails, and a session of an automode run merged
a PR while a check ran.

- At each merge, the hook reads the check rollup of the head commit: the
  combined state that GitHub gives for all the checks of a commit, as on
  the merge box of a PR. It reads it on github.com, by the SHA, in the
  GitHub repository of origin, so it needs no PR number.
- A pending or expected check blocks the merge, and so does a failed check
  or a status error. The block names the checks and says to wait, or to
  report the PR URL and the full head SHA as waiting.
- The hook blocks when it cannot read the checks: the GitHub CLI fails,
  GitHub answers with errors or lacks the head commit, the answer lacks its
  fields, or origin is not a GitHub repository.
- A head with no check passes, so a repository without CI can still merge.
  In a repository with CI, a merge in the seconds before GitHub registers
  the checks of a new push also passes.
- This check is not a gate with a mode. It blocks in every mode, like the
  check of the default branch and the gate settings file rule. A gate in
  observe mode would let the merge through, and the check reads a GitHub
  fact, not a judgment of the agent. The consequence "The hook reads no
  GitHub state" no longer holds.
- Codex and Antigravity still get no automode hook (decision 8). There the
  phase rules say to wait for each check of the PR head.

## Here-documents and git merge-base

The user decided on 2026-12-04 that the hook reads two more forms as data
([#824](https://github.com/aeghnnsw/cc-toolkit/issues/824)). In one
retrospective window, the hook blocked about 25 calls that could not merge:
a call with `git merge-base` that the hook could not read as plain words,
and a saved brief, ADR, or note in a here-document that names `gh` and a
merge.

- The body of each here-document with a quoted delimiter is data in a call
  of one of two exact forms. (Superseded in part by
  [Merge text in data](#merge-text-in-data).)
  In the first, each command is one of a short
  list of commands that run nothing, such as `cat`, `tee`, `mkdir`, and
  `wc`, named without a path and with no assignment before it, or an
  assignment of a variable with a one-letter name, as in
  `P=...; cat > $P/notes.md <<'EOF'`. In the second, the call is one
  `git commit` or one `gh issue` or `gh pr` call that reads the body as
  text, such as `gh issue create --body-file -`. The shell expands nothing
  in such a body, and no command of the call runs it, also not as a file
  that the call writes. The hook reads the rest of the call by the rules
  above.
- An accept rule of exact forms is needed, not the rule for the words of a
  data command. Many commands can run a body that a call writes: a Git
  hook that `git commit` runs, `GIT_EXTERNAL_DIFF` of `git diff`, the
  `--pre` option of an `rg` configuration file, a command after a change of
  `PATH`, the `NULLCMD` of zsh for a command of redirects only, and
  `gh codespace ssh`, which runs its input in a codespace.
- The hook finds each here-document with a scan that follows quotes and
  backslashes, so a `<<` in a quoted word is no here-document. It reads the
  call with its bodies, as before, for a form that the scan does not read:
  a `#` outside quotes, which can start a comment, a delimiter without
  quotes, `<<-`, a body without its end line, a substitution, a subshell,
  or an expansion that is not plain.
- `git merge-base` is a data command. In a call that the hook cannot read
  as plain words, the merge word check skips its subcommand only when each
  command of the call only reads: a data command, a `gh issue` or `gh pr`
  call that reads, such as `gh issue view`, or a loop word. So no command
  of the call can send a merge word that the shell builds from
  `merge-base`, as `curl` can with the token of `gh auth token`.

## Merge text in data

A worker can write a quoted here-document to a file and then read the
file or pass it to a GitHub command. The hook accepts the data commands
above, `grep`, `command ls`, known issue and PR reads, and issue or PR
commands that take the text with `--body-file`. Each command must qualify.
A later `git commit` can run a hook from the file, so it still needs the
full check.

In a single pipeline, a producer cannot run the arguments of a filter
through the pipe. A worker can search the output of a merge permit with
`grep`. The hook checks the producer and each consumer. It keeps the
whole-call check when a redirect can write a file for another command.

The hook keeps quoted arguments together for a list of known reads, even
when a builtin such as `printf` or a date substitution prevents the usual
parse. This keeps punctuation in a PR filter inside its argument. A
GraphQL request with one inline query can read the `MERGED` state. A file
input or a document with a mutation cannot use this exception.

## The merge-permit gate

The user decided on 2026-12-04 that a merge in an automode run needs a
merge permit of the step script ([#851](https://github.com/aeghnnsw/cc-toolkit/issues/851)): `ticket permit <N> --pr <PR>`
checks the gates of the merge and stores a permit for the PR and its head
([ADR 0015](0015-keep-the-automode-run-state-in-a-step-script.md#phase-5-the-merge-permit-and-stopped-tickets)).

- The gate settings file has the key `permit`. A missing key means observe
  mode (decision 5), as for `verify`.
- After the check of the default branch, the settings file rule, and the
  checks of the head, the hook looks for a permit with the PR number and
  the head of the merge in the run state. Off passes; observe stores an
  observation and lets the merge through; enforce blocks a merge without a
  permit. The verify gate comes after it.
- A permit of the right head for another PR, and a permit of the PR for
  another head, do not count. A merge without a PR number needs a permit
  for its head. The merge names its PR as `N` or `#N`, or names no PR; for
  another form, such as a branch, no permit counts, because the hook cannot
  tell the PR.
- A permit counts only while its ticket is in progress and after its phase
  5 record. A `ticket stop` or a new `ticket start` thus ends the permits of
  the ticket.
- `status` lists the permits, and its gates part gives the mode of both
  gates.

## Limit approval

The [limit approval rule](../../CONTRIBUTING.md#limit-approval) applies in
every mode. Like the check of the PR head, it has no mode key. Observation
alone would let the agent merge a change that needs the user's yes.

The agent traces the effective limits at the comparison commit and the PR
head. The permit checks the changed test paths and common Python limits
without executing either revision. The agent supplies the comparison for
other expressions and languages. The agent attests a direct reply in its
conversation. For a relay, the permit runs the [relay check](0014-relay-the-users-answer-to-any-decision.md)
and checks that the yes answers the list for this PR and head. The worker
checks the meaning of later messages. The hook requires the resulting
permit for that PR and head when the comparison covers changed tests.

The limits of a file that a change only renames, with the same bytes, are not
new, so the permit asks for no yes for them. The agent still compares the
file, because a move can change which limit applies. A renamed file with any
other edit counts as a new file. So does a file that the move makes a test.

After a rebase, the comparison starts at the merge base of the head and the
default branch, when the comparison commit is an ancestor of that merge base
([#1135](https://github.com/aeghnnsw/cc-toolkit/issues/1135)). Limits that
reached the default branch passed their own approval, so the user is not
asked again. The question starts with `Reply with exactly: yes`, and the
agent posts it alone, with no `Recommended:` line. Only that exact reply
approves the list. (Superseded: read
[A plain reply to a limit question](#a-plain-reply-to-a-limit-question).)

## A plain reply to a limit question

The lead must end its turn with a status line and a Dashboard link, so a
question that it posts for a worker never stood alone. A relayed yes thus
failed the permit, and the user had to answer again in the worker.

The question message now passes when it holds the printed question as one
block. A heading, a code fence, or a status line around it changes no fact.
The block still names the limits, the PR and the head. The reply passes when,
in lowercase and without a final `.` or `!`, it is `yes`, `ok`, `okay`,
`approve`, `approved`, or `go with recommended`. A reply with more words,
such as `yes if CI passes`, still fails. (Superseded for an item number: read
[A yes that names its item](#a-yes-that-names-its-item).) The yes must still
be the next message after the question, and later user messages must leave it
intact.

## A yes that names its item

The lead numbers what waits on the user, so the user answers with that
number, such as `yes, for item 110`. The permit refused this clear yes, and
the user had to answer again.

A plain yes word can now have one item number before or after it: `yes, for
item 110`, `approve 110`, `110 yes`, or `yes, D110`. The reply holds nothing
else, so a condition, a change, a question, a no, or a second number still
fails. `#110` fails too, because it names an issue or a PR.

The printed question holds no item number, so the number comes from its
label: the line directly above the question, or above its code fence. The
label is `Item 110: limit approval`, and it can end in `for PR #30`.
`Decision 110`, `D110`, or `110.` can stand for `Item 110`. Without this
label, only a plain reply approves.

The check does not search the rest of the message for a number. The lead
lists several items in one message, in many forms, so a search could take
the number of another item and approve the limit with it. The check also does
not use the `number` line of a relay, because the lead writes that line and
the user does not see it.

A direct reply follows the same rule. Its `question` can be the whole
message of the agent, as in a relay.

## A limit question shows the current state

A row held a number or the word `new` as its current limit. `new` stood for
a first cap on existing output, for a new item with its own cap, and for a
new file under the 800-line standard. The user could not tell which limits
changed, and asked for the existing ones.

Each row now records one current state: a number, `no cap`, `no item`, an
existing standard, or unknown with a reason. `ticket permit --help` defines
them. The permit prints the current state, the proposed limit and the
change, for example:

```text
test_steps.py / brief: now 483 words, proposed 679 words. Raises the limit by 196 words.
```

1. **The script writes the sentence.** The agent gives only the facts. Equal
   facts give equal text, so the check for the exact question stays, and a
   changed state, value or standard needs a new yes.
2. **An existing standard is read at both commits, in exact forms.** It
   names a file and a limit, and both commits must set the proposed value and
   its unit there. A Python constant has one top-level integer assignment and
   no other binding. A settings file has one line with the name and the
   number, and the name occurs once. Each other form is refused, because
   another value could apply. Otherwise a raised or new cap could look like a
   rule that the user already knows.
3. **A limit that the pull request adds or raises in a changed test is no
   existing standard.** An assertion that uses the unchanged constant applies
   the standard. An assertion with the same number is a cap of its own, and
   so is an added or moved entry.
4. **An unknown state stops the permit.** The refusal shows the item and the
   reason, without a question, so no reply can approve it.
5. **The text of a new item names no file of the comparison commit.** For an
   item that is not a file, the agent attests the state.

Consequence: a pull request cannot show a standard in a form that the permit
cannot read, such as an ESLint list. The agent then reports an unknown state
and stops.

The same changes need a yes as before. A new item under an existing standard
still needs one. A question that an older version printed has other text, so
it needs a new yes after the update.
