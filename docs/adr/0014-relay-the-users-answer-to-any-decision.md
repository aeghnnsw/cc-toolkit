# Relay the user's answer to any decision

> **Superseded in part (2026-12-30, issue #1209).** A relay counts from a
> thread of any project. Read [Any project](#any-project).
>
> **Superseded in part (2026-12-23, issue #1185).** A relay of a limit
> approval has a `question` line. Read
> [The question of a limit approval](#the-question-of-a-limit-approval).

[ADR 0013](0013-accept-a-relayed-yes-only-from-a-checked-user-message.md)
let an approval relay carry six issue and PR actions, in exact forms of a
yes that the user typed. Every other step kept the direct yes, and the lead
text called a live write, a deletion outside a worktree, a change of user or
host settings, and a plugin install "protected": the lead never passed on a
yes for one. Two cases followed
([#727](https://github.com/aeghnnsw/cc-toolkit/issues/727)):

- The user said yes to one Slurm submission in a lead thread. The lead had
  filed it as a protected step, so it did not pass the yes on. The worker
  ran on Codex, which has no model gate by default, and no script or hook
  refused anything. The user typed the yes again in the worker thread.
- Another session sent the user's voice approval of a plugin update to the
  lead thread. The lead refused it: the message was an agent's, a plugin
  update was protected, and the action list had no such action.

In a third case, a Claude Code worker's auto-mode classifier declined a
passed-on Slurm submission. Its brief said that a passed-on yes does not
count, and the lead's message said that it was no direct answer. So the
classifier probably followed our own text.

The design review of #727 asked the user which decisions a relay may carry
and which steps stay banned. The user decided:

1. Every decision can take a relay.
2. No step is banned: settings, plugins, deletions, and live writes too.
3. A Slurm relay has no resource limits, and no Slurm guard: no binding to
   a command or commit, and no limit of one submission.
4. Host settings do not change. When a host gate, such as the auto-mode
   classifier, declines a relayed step, the worker asks the user directly.
5. A voice approval, and an answer that another session sends to the lead
   thread, counts.
6. A light check stays. It shows which message the answer came from, and
   that a PR target did not change.

Decisions:

1. **A relay carries the user's answer to any decision.** The action is free
   text. The lead sends a relay for each answer that the user gives outside
   the worker's thread, also for a deletion, a live write, or a change of
   user or host settings. The relay keeps one field on each line. The
   `answer` step and the `--help` of the script give the same form:

   ```text
   Approval relay
   action: <the action, in a few words>
   target: #<n> of the one issue or PR that the action changes, or none
   head: <full head SHA>; for a PR target
   thread: <threadId of the user's message>
   item: <itemId of the user's message>
   question: <itemId of the message that the user answered, in the thread of the user's message>; optional
   number: <the decision number that the user answered>; only with question
   quote: <the user's exact words>
   ```
2. **The check shows where the answer came from, and that a PR did not
   change.** [approval_relay.py](../../dev-skills/scripts/approval_relay.py)
   reads one `t3_thread_read` page of the source thread, and the target with
   `gh` when the target is not `none`. It accepts only when all of these
   hold:
   - Neither the user nor the brief marks the step direct-only.
   - The relay is well formed. Its target is `#<n>` or `none`.
   - `gh` prints the issue or PR of that number. A PR target has the full
     head SHA, and it is the PR's current head.
   - The page is one read of the source thread. It holds each item once,
     and it holds the user's message, and the question when the relay names
     one. The read marks neither as cut off.
   - The source thread is in the worker's project.
     (Superseded: the project does not matter. Read [Any project](#any-project).)
   - The cited item is a user message. The user can have typed it, or
     another session can have sent it, such as a voice approval. A reply of
     an agent is no user message.
   - The quote is whole words of that message, word for word.
   - A named question is an assistant message before the user's message.

   Otherwise it refuses with one reason, and the worker asks the user in its
   own thread. A `gh` failure, or `gh` output that is not the target,
   refuses with the reason `target unread`.
3. **The target is the one issue or PR that a relay can change.** The check
   does not read the action. On accept, it prints that the relay changes
   only its target, or no issue or PR for the target `none`, and the merge
   command at the head for a PR.
4. **The worker reads the words.** The check does not read the wording of
   the answer either. On accept, it prints the user's words, the whole cited
   message, and each later user message of the page in full, with a note
   for a message that the read cut off, and a note when the page does not
   reach the end of the thread. The worker asks the user when a later
   message changes the answer, or when a condition in the words does not
   hold. Otherwise it does only that action, once.
5. **The lead counts a message that another session sends to its thread.**
   Such a message, such as a voice approval, counts as the user's answer for
   the item or action that it names.
6. **Host gates stay.** No host setting changes. When a host gate declines a
   relayed step, the worker asks the user directly. The brief and the
   `answer` step say that a relayed answer counts, so that a classifier that
   reads them finds no rule against it.
7. **A direct-only step keeps the direct answer.** For a step that the user
   or the brief marks direct-only, the worker passes `--direct-only`, and the
   lead adds a `wait --answer-in` item for the worker's thread.
8. **Kept from ADR 0013:** the relay form with one field on each line, the
   `--direct-only` flag, the head of a PR target, one read of the source
   thread, the project check, the word-for-word quote, and the Recommended
   line of each decision in a report. The core-hooks merge check still
   blocks a `gh pr merge` without a full head SHA.
   (The project check is superseded. Read [Any project](#any-project).)

Rejected alternatives:

- Keep the action list, and add one action for a Slurm submission. The user
  chose every decision.
- No script: the worker reads the cited message itself. A script keeps a
  fixed record of the source, and it refuses a misquote or a changed PR
  without a question to the user.
- Keep exact forms of a yes. The user answers in free words, and a voice
  approval is the voice agent's report of the user's words.
- Refuse an action that names an issue or PR other than the target. The
  review of the change found that no pattern can decide a reference in free
  words: `＃155`, `PR 155`, `pull/155`, and a URL without its host each
  passed. So the target line, not the action, names what a relay can change.
- Bind a Slurm relay to its command and commit, and allow one submission.
  The user chose no Slurm guards.
- Change the auto-mode classifier settings. The user keeps them.

Consequences:

- The user answers each decision once, in any thread of the project, also
  by voice through another session. (Superseded in part: in any thread of
  any project. Read [Any project](#any-project).)
- A message that an agent sends to a thread now counts as a source. The
  check cannot tell a voice approval from another agent's claim, so a wrong
  claim in such a message reaches the worker.
- A conditional answer, such as "close #154 if CI passes", reaches the
  worker. The worker reads the condition; the check does not.
- A later message no longer withdraws a relay by itself; the worker reads it.
- A host gate can still decline a step. The worker then asks the user.
- Workers that already run keep their briefs.
- This decision supersedes parts of ADR 0013, as its notes say.

## Newest installed copy

The brief and the close-out rule name `approval_relay.py` by the absolute
path of the lead's copy, a version folder of the plugin cache. A worker
keeps the path after a plugin install, so it checks a relay with the old
copy. In batch 66 of the researcher lead, a worker refused a relay with
the dev-skills copy 3.100.0 that the copy 3.103.0 accepts, and the user
typed the answer again 9 h 53 min later
([#742](https://github.com/aeghnnsw/cc-toolkit/issues/742)).

Decisions:

1. **A copy runs the newest installed copy.** When the script runs, it
   looks at the other version folders of its plugin. The newest installed
   copy is the highest version folder that holds the script as its own
   file, not as a link out of the plugin cache, and no `.orphaned_at` file,
   which Claude Code puts in each replaced folder. A version is two or more
   numbers joined by dots, and versions compare as numbers, so 1.10.0 is
   above 1.9.0. When that copy is
   newer, the script prints one line that names it and replaces its own
   process with that copy, with the same arguments. So `--help` and the
   check come from the newest installed copy, and the exit status is that
   copy's.
2. **A copy outside a version folder runs itself**, as in a repository
   checkout.
3. **The command line stays.** Each later version keeps `--relay FILE
   --project PROJECT_ID PAGE`, `--direct-only`, and `--help`, because older
   copies run it with these arguments.
4. **The `question` line names its thread.** The check looks for the
   question in the page of the source thread. Leads relayed answers that
   the user gave in the lead thread with the item of the worker's question,
   and the check refused them. The form now says that the question is in
   the thread of the user's message, and the `answer` step says to leave
   out `question` and `number` for an answer to a question of another
   thread. (Superseded for a limit approval: read
   [The question of a limit approval](#the-question-of-a-limit-approval).)

Rejected alternatives:

- **A note that names the newer copy, and the old check.** The worker still
  refuses a valid relay.
- **A relay line that names the script path.** An older copy refuses a line
  that it does not know as malformed.
- **A path without a version in the brief.** The hosts name the folders of
  the plugin cache by version and give no such path.

Consequences:

- Only copies with this change look for a newer copy. A brief that names
  an older copy keeps the old check.
- A Codex plugin cache keeps one version folder, so after an install the
  path of an older brief is gone, and no copy can run the newer one.
- Another host may mark a replaced folder in another way. Then its highest
  version folder counts as the newest installed copy.
- A copy runs only a higher version. After a downgrade, a brief that names
  the replaced higher copy keeps that copy.

## The question of a limit approval

The merge permit accepts a yes only directly after the whole printed
question, in one thread. Read
[A plain reply to a limit question](0016-gate-the-automode-merge-on-a-verify-run.md#a-plain-reply-to-a-limit-question).
A relay without `question` passed the relay check, but the permit refused
it, and the user had to answer again.

So the lead shows the whole question, word for word, in each final message
until the user answers, and the relay cites its last copy. One copy is not
enough: a later message of the lead would stand between the question and the
yes. The permit check stays as strict as before.

## Project evidence

(Superseded in part: the check needs no project evidence. The page rule of a
limit approval stays. Read [Any project](#any-project).)

T3 omits the project ID on partial pages. Keep the one original page for all
messages. Use the latest read of the same thread in the same environment
only to check the project. A limit approval still needs a page to the end.

## Any project

The user typed a request in the lead thread of another project. The receiving
lead checked the message and relayed it, but the worker refused it with the
reason `other project`, and the user had to answer again
([#1209](https://github.com/aeghnnsw/cc-toolkit/issues/1209)). No earlier
decision gives a reason for the project check. The user decided on
2026-12-30:

> For 1209 I would say make that approval and restriction relaxed not strict
> so that's fine, no need to check if the approval come from the same project

Decisions:

1. **The check does not read the project.** The refusal reason
   `other project` and the second thread read of
   [Project evidence](#project-evidence) are gone. The worker again reads one
   page. The `relay` record of a limit approval has no `project` key, and its
   page still reaches the end of the thread.
2. **Each other check stays**, for a source thread of any project: the named
   source thread, the user message, the word-for-word quote, complete text,
   the target and its head, and direct-only. A host refusal after ACCEPT
   still needs the user's direct answer.
3. **The old command line works.** The check accepts `--project` and
   `--latest` and ignores them, because an older copy and an older brief pass
   them.
4. **A lead still works only in its own project.** This decision changes
   where an answer can come from, not where work can start.

Rejected alternatives:

- Keep the check, and tell the lead to send the user to the worker's thread.
  The user chose the relaxed check.
- Accept another project only for a message that the user typed and that
  names the worker's project, action, and target. The user asked for no such
  condition, and a voice approval from another session would not count.

Consequence: a short answer such as "yes" can be about other work in the
source thread. The check cannot tell. The worker reads the printed message,
and a `question` line shows what the user answered.
