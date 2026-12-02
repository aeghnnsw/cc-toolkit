# Relay the user's answer to any decision

[ADR 0013](0013-accept-a-relayed-yes-only-from-a-checked-user-message.md)
let an approval relay carry six issue and PR actions, in exact forms of a
yes that the user typed. Every other step kept the direct yes, and the lead
text called a live write, a deletion outside a worktree, a change of user or
host settings, and a plugin install "protected": the lead never passed on a
yes for one. Two cases followed
([#727](https://github.com/aeghnnsw/cc-toolkit/issues/727)):

- The user approved one Slurm test run in a lead thread. The lead had filed
  the run as a protected step, so it did not pass the yes on. The worker ran
  on Codex, which has no model gate by default, and no script or hook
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
   a command or commit, and no limit of one job.
4. Host settings do not change. When a host gate, such as the auto-mode
   classifier, declines a relayed step, the worker asks the user directly.
5. A voice approval, and an answer that another session sends to the lead
   thread, counts.
6. A light check stays.

Decisions:

1. **A relay carries the user's answer to any decision.** The action is free
   text. The lead sends a relay for each answer that the user gives outside
   the worker's thread, also for a deletion, a live write, or a change of
   user or host settings. The relay keeps one field on each line. The
   `answer` step and the `--help` of the script give the same form:

   ```text
   Approval relay
   action: <the action, in a few words>
   target: #<n>; when the action names an issue or PR
   head: <full head SHA>; for a PR target
   thread: <threadId of the user's message>
   item: <itemId of the user's message>
   question: <itemId of the message that the user answered>; optional
   number: <the decision number that the user answered>; only with question
   quote: <the user's exact words>
   ```
2. **The check shows where the answer came from, and that a PR did not
   change.** [approval_relay.py](../../dev-skills/scripts/approval_relay.py)
   reads one `t3_thread_read` page of the source thread, and the target with
   `gh` when the relay names one. It accepts only when all of these hold:
   - The step is not marked direct-only by the user or the brief.
   - The relay is well formed, and the action names no issue or PR other
     than the target. It names no `owner/repo#N`, `GH-N`, or GitHub URL
     either, because the check reads only the target.
   - A PR target has the full head SHA, and it is the PR's current head.
   - The page is of the source thread. It holds the user's message, and the
     question when the relay names one, and neither is cut off.
   - The source thread is in the worker's project.
   - The cited item is a user message. The user can have typed it, or
     another session can have sent it, such as a voice approval. A reply of
     an agent is no user message.
   - The quote is word for word in it.
   - A named question is an assistant message before the user's message.

   Otherwise it refuses with one reason, and the worker asks the user in its
   own thread. A `gh` failure refuses with the reason `target unread`.
3. **The worker reads the words.** The check does not read the wording of
   the answer. On accept, it prints the action, the user's words, and each
   later user message of the page, with a note when the page does not reach
   the end of the thread. The worker asks the user when a later message
   changes the answer, or when a condition in the words does not hold.
   Otherwise it does only that action, once. It merges a PR only when the PR
   is the target of the relay, at its head.
4. **The lead counts a message that another session sends to its thread.**
   Such a message, such as a voice approval, counts as the user's answer for
   the item or action that it names.
5. **Host gates stay.** No host setting changes. When a host gate declines a
   relayed step, the worker asks the user directly. The brief and the
   `answer` step say that a relayed answer counts, so that a classifier that
   reads them does not find a rule against it.
6. **Kept from ADR 0013:** the relay form with one field on each line, the
   `--direct-only` flag, the head of a PR target, one read of the source
   thread, the project check, the word-for-word quote, and the Recommended
   line of each decision in a report.

Rejected alternatives:

- Keep the action list, and add one action for a Slurm submission. The user
  chose every decision.
- No script: the worker reads the cited message itself. A script keeps a
  fixed record of the source, and it refuses a misquote or a changed PR
  without a question to the user.
- Keep exact forms of a yes. The user answers in free words, and a voice
  approval is the voice agent's report of the user's words.
- Bind a Slurm relay to its command and commit, and allow one job. The user
  chose no Slurm guards.
- Change the auto-mode classifier settings. The user keeps them.

Consequences:

- The user answers each decision once, in any thread of the project, also
  by voice through another session.
- A message that an agent sends to a thread now counts as a source. The
  check cannot tell a voice approval from another agent's claim, so a wrong
  claim in such a message reaches the worker.
- A conditional answer, such as "close #154 if CI passes", reaches the
  worker. The worker reads the condition; the check does not.
- A later message no longer withdraws a relay by itself; the worker reads it.
- A host gate can still decline a step. The worker then asks the user.
- Workers that already run keep their briefs.
- This decision supersedes parts of ADR 0013, as its notes say.
