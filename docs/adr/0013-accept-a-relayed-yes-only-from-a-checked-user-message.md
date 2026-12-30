# Accept a relayed yes only from a checked user message

> **Superseded in part (2026-12-02, issue #727).** An approval relay
> carries the user's answer to any decision, in the user's own words, also
> from a message that another session sent, such as a voice approval. No
> step is banned from a relay. The check keeps the relay form, the head of a
> PR target, the read of the source thread, and the word-for-word quote.
> Since issue #1209, the source thread can be in any project. Read
> [ADR 0014](0014-relay-the-users-answer-to-any-decision.md).

A t3-project-lead worker asks the user in its own thread
([#554](https://github.com/aeghnnsw/cc-toolkit/issues/554)). Leads passed on
the user's yes with `t3_thread_send` and in briefs, and the workers' auto-mode
classifiers refused each one
([#611](https://github.com/aeghnnsw/cc-toolkit/issues/611)). So the brief and
the close-out rule said that a yes that another session passes on does not
count ([ADR 0008](0008-keep-project-lead-state-in-a-cli.md#answers-in-worker-threads)).
When the user said yes to an issue close or a PR merge in the lead thread, or
in another worker's thread, the worker asked again, and the user typed the
same yes twice. Worker reports also marked no recommended option. A reply
such as "yes, go with recommended" then named no action, and each worker read
it in its own way ([#690](https://github.com/aeghnnsw/cc-toolkit/issues/690)).

The text of a relay cannot show whether the user typed the yes. The auto-mode
classifier strips tool results, so it cannot see a check that a tool runs
either. T3 Code records who created each thread item: `createdBy` is `user`
only for a message that the user typed. A message that an agent sends is
`createdBy: agent`, also when its type is `user_message`. Voice approvals
reach T3 Code as such agent messages
([#693](https://github.com/aeghnnsw/cc-toolkit/issues/693)).

The first version of the check accepted a message with a yes word and no word
from a list of doubt words. A later review of the pull request found more
than 20 messages that it accepted and that are no clear yes, such as "Yes,
close #154 as not planned if CI passes.", "Closes #154", and "go with
recommended, skip 6". A word list cannot find a condition or a change of mind
that uses other words. So the check now accepts only exact forms of a yes,
and it asks the user for every other wording. (Superseded: the check does
not read the wording; read ADR 0014.)

Decisions:

1. **An approval relay carries one issue or PR action.** Seven operations in
   the project's repository take a relay: add or remove labels, comment on
   an issue, close or reopen an issue, file a follow-up issue, and close or
   merge a PR. Their action words are label, comment, close, reopen, file,
   and merge. A label, a comment, or a reopen of a PR takes no relay. A relay
   names the action, the target, the full head SHA for any PR target, the
   source thread, and the item of the user's message. For a numbered answer,
   it also names the item of the question and the decision number. It ends
   with the user's exact words. The `answer` step and the `--help` of the
   script give the same form, one field on each line:

   ```text
   Approval relay
   action: label, comment, close, reopen, file, or merge
   target: #<n>; new for file
   head: <full head SHA>; for any PR target
   thread: <threadId of the user's message>
   item: <itemId of the user's message>
   question: <itemId of the numbered message that the user answered>
   number: <the decision number that the user answered>; only with question
   quote: <the user's exact words>
   ```

   (Superseded: a relay carries any action, in a new form; read
   [ADR 0014](0014-relay-the-users-answer-to-any-decision.md).)
2. **The worker checks each relay with a shipped script.**
   [approval_relay.py](../../dev-skills/scripts/approval_relay.py) reads one
   `t3_thread_read` page of the source thread, the worker's project id, and
   the target's state and timeline with `gh`. It also reads the owner and
   name of the current repository with `gh repo view`. It accepts only when
   all of these hold:
   - The user created the cited message.
   - The quote is word for word in that message.
   - The user's message has one of the exact forms of point 3.
   - The question is directly before the answer.
   - The page is one read of the source thread to its end (point 4), and
     no later user message is in it.
   - After the yes, the target had no close, reopen, merge, force push, or
     comment or review by an account other than the one that `gh` uses. Its
     head is the head of the relay, and its state fits the action.
   - The source thread is in the worker's project.
     (Superseded: the check does not read the project. Read
     [Any project](0014-relay-the-users-answer-to-any-decision.md#any-project).)

   Otherwise it refuses with one reason, and the worker asks the user in its
   own thread. A `gh` failure refuses with the reason `target unread`. The
   worker uses a relay for one action, once.

   (Superseded in part: the check no longer needs a message that the user
   typed, an exact form, a question directly before the answer, the absence
   of a later user message, or a target without later events. Read
   [ADR 0014](0014-relay-the-users-answer-to-any-decision.md).)
3. **The check accepts only exact forms of the yes.** Before it compares a
   text, the check makes its quotes straight and its letters lowercase. It
   removes zero-width characters and the `*` and backtick marks of Markdown,
   and in an agent's text also `_`. It keeps one space between words, also
   for a no-break space, drops empty lines, and drops the `.` or `!`
   characters at the end of each line. A target is `#<n>`, or the URL of the
   issue or PR in the current repository, with an optional final `/`. A URL
   or an `owner/repo#N` reference to another repository makes the yes
   ambiguous.
   - Without a question, the whole message is one line: an optional "yes",
     "ok", or "okay" with an optional comma or period, an optional "please",
     and then the action. For an issue, the action is `close #<n>`,
     `close #<n> as not planned`, `close #<n> as completed`, or `reopen #<n>`.
     For a PR, it is `close #<n> at <head>` or `merge #<n> at <head>`. A
     label, a comment, or a follow-up issue needs a numbered question.
   - With a question, the message takes the recommended option of each
     decision, such as "yes, go with recommended" or "approve all
     recommended". Or it is a plain yes, and the question has one decision,
     one Recommended line, and no other line that starts like a numbered
     item, such as `(2)`. Or each of its parts starts with a decision number
     of the question, such as `5. no` and `6: yes`, and each part is exact:
     a yes, a no (`no`, `skip`, `later`, or `not now`), or a recommended
     reply, such as `6: recommended`. The part of the answered decision is a
     yes or a recommended reply, and it is the only part with that number.
   - A decision runs from its numbered line to the next numbered line or to
     a blank line, so a Recommended line after a blank line belongs to no
     decision. The answered decision has exactly one Recommended line, and
     the text after `Recommended:` fully matches one of these forms, with the
     full head SHA for a PR:

     ```text
     close #<n>, with an optional "as not planned" or "as completed",
       and "at <head>" for a PR
     reopen #<n>
     merge #<n> at <head>
     label #<n> <label>, with more labels after commas
     comment on #<n>, with an optional ": <body>"
     file an issue, with an optional "a", "an", "new", or "follow-up"
       before "issue", and an optional subject after "for", "about",
       "on", "to", or ":"
     ```

     The worker writes the body of a comment and the subject of a follow-up
     issue, so the check does not read them. "create" can take the place of
     "file".
   - A yes approves only the exact text of the Recommended line. The check
     does not read the other text of the answered decision. A recommended
     reply takes the Recommended line as written, which names the action and
     the target. A plain yes can answer the other text instead, such as
     "Keep #154 open; we can close it later." So a plain yes counts only when
     the decision has two lines: its numbered line and its Recommended line.
     The numbered line, without its number marker, has the text of the
     Recommended line, after the same normalization. Each of the two can end
     in one `.`, `!`, or `?`, such as `6. Close #154 as not planned?`. For any
     other decision, the refusal says that the user can answer
     `<N>: recommended` or "go with recommended".

   Every other wording refuses with the reason `ambiguous`, and the worker
   asks the user directly.

   (Superseded: the check does not read the wording; the worker does.)
4. **The worker reads the source thread once.** The read starts at the item
   before the question, or before the user's message when the relay names no
   question, with a limit of 100. The page must have `hasMore` false, and it
   must hold an item after the user's message, such as the reply of the
   thread's agent. A read with `itemId` returns that item alone, so it can
   hide a later message. Within one read, the items are consecutive, so one
   such page shows that no message is missing. Across reads, the check cannot
   show it: positions are not consecutive, and a result does not record the
   `afterPosition` of its read. When `hasMore` is true, the worker asks the
   user directly.

   (Superseded in part: a page with `hasMore` true accepts with a note, and
   the worker reads the rest.)
5. **Any later user message withdraws the relay.** A user message in the
   source thread after the yes can change it. It counts whether the user or
   an agent sent it, because a voice message reaches T3 Code as a user
   message that an agent sent. An assistant message does not count. So the
   lead sends the relay right after the user's yes.

   (Superseded: the check prints a later user message, and the worker reads
   it.)
6. **A yes has no age limit.** A later message or a change of the target
   ends it; time alone does not. (Superseded in part: a later message no
   longer ends it, and of the changes of a target, only a new head of a PR
   does.)
7. **A relay on a PR is bound to the head SHA that the user saw.** A relay
   whose target is a PR counts only with the full head SHA, for a close and
   a merge. The words that the yes covers must name that SHA: the user's
   message, or the `Recommended:` line of the answered decision. Each SHA in
   those words must be that SHA. The stale check then compares it with the
   current head of the PR. A timeline `committed` event has no time, so only
   the head shows a commit after the yes. The worker merges with that SHA as
   the match head. (Superseded in part: the check does not read the words,
   so they need not name the SHA; the head of the relay must be the current
   head.)
8. **Protected steps keep the direct yes.** A live write, a deletion outside
   a worktree, a change of user or host settings, and a plugin install never
   take a relay. The worker passes `--direct-only` for a step that the brief
   or a policy marks direct-only, and the `answer` step keeps the rule of
   #611 for protected steps.

   (Superseded: no step is banned from a relay. `--direct-only` stays for a
   step that the user or the brief marks direct-only.)
9. **Reports mark one recommended option.** The report line of the brief and
   the close-out rule ask for a line `Recommended: <action> <target>` for
   each decision that waits on the user, with the full head SHA for a PR.
   Each decision also names its action word and target in its text. The
   lead gives each of its own decisions its Recommended text as its text,
   such as
   `wait 'close #154 as not planned' --recommend 'close #154 as not planned'`,
   so that a plain yes counts. (Superseded: with no exact forms, the
   `answer` step no longer asks for this.) Its waiting list prints the
   recommendation as a Recommended line below the item.
   The close-out rule files proposal issues only after the user's yes, so a
   lead brief needs no "do not file".

Rejected alternatives:

- Trust the lead's word. An agent's claim is what #611 refused, and nothing
  checks it.
- Let the lead run the check and send its result. The worker's classifier
  cannot see a check of another session, and the lead hook allows the lead
  no shell command.
- Change the classifier, the Codex approval policy, host permission
  settings, or hooks to accept a relay. The classifier strips tool results,
  so it cannot see the check.
- Give a yes an age limit. The risk is a later message or a changed target,
  and the checks find both. (Superseded in part: the check prints a later
  message for the worker, and finds only a new head of a PR target.)
- Accept voice approvals. They reach T3 Code as agent messages, so the check
  cannot tell them from an agent's claim. (Superseded: the user chose to
  accept them; read ADR 0014.)
- Find a yes with word lists, and add words after each review. The first
  version did this for the user's words, the second for the agent's words
  after the target of a Recommended line, and the third for the other text of
  a decision. Review found new texts that each accepted wrongly, such as the
  message "close #154 tomorrow" and a plain yes to the decision "Keep #154
  open; we can close it later."
- Join several pages of a read. Positions are not consecutive, so the check
  cannot show that the pages leave no gap.

Consequences:

- The user types a yes for an issue or PR action once, in any thread of the
  project, when the yes has an exact form. (Superseded: the user answers
  any decision once, in any words; read ADR 0014.)
- A yes in other words, or a later message in the source thread, costs one
  question in the worker's thread, as before. (Superseded: read ADR 0014.)
- Workers that already run keep their briefs, and ask the user directly.
- A host gate, such as the auto-mode classifier, can still refuse the
  action. The worker then asks the user.
- This decision narrows the #611 rule of
  [ADR 0008](0008-keep-project-lead-state-in-a-cli.md) for issue and PR
  actions.
