# Accept a relayed yes only from a checked user message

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

Decisions:

1. **An approval relay carries one issue or PR action.** Six actions in the
   project's repository take a relay: add or remove labels, comment, close or
   reopen an issue, file a follow-up issue, and close or merge a PR. A relay
   names the action, the target, the full head SHA for any PR target, the
   source thread, and the item of the user's message. For a numbered answer,
   it also names the item of the question and the item number. It ends with
   the user's exact words. The `answer` step and the `--help` of the script
   give the same form, one field on each line:

   ```text
   Approval relay
   action: label, comment, close, reopen, file, or merge
   target: #<n>; new for file
   head: <full head SHA>; for any PR target
   thread: <threadId of the user's message>
   item: <itemId of the user's message>
   question: <itemId of the numbered message that the user answered>
   number: <the item number that the user answered>; only with question
   quote: <the user's exact words>
   ```
2. **The worker checks each relay with a shipped script.**
   [approval_relay.py](../../dev-skills/scripts/approval_relay.py) reads the
   worker's own `t3_thread_read` pages of the source thread, the worker's
   project id, and the target's state and timeline with `gh`. It also reads
   the owner and name of the current repository with `gh repo view`. It
   accepts only when all of these hold:
   - The user created the cited message.
   - The quote is word for word in that message.
   - The pages hold an item after the user's message, such as the reply of
     the thread's agent. A read with `itemId` returns that item alone, so it
     can hide a later message.
   - The user's sentence, or the numbered entry that the user answers (its
     `Recommended:` line when it has one), names the action and exactly one
     target. A follow-up issue needs words that name an issue, and "open" is
     no word for filing one. A URL or an `owner/repo#N` reference to another
     repository makes the yes ambiguous.
   - Without a numbered question, a sentence of the yes holds a yes word, or
     it starts with the action word, as an imperative does. A sentence that
     only names the action, such as "the worker wants to close #154", is no
     yes.
   - The user's message has no negation, condition, word against the action
     (such as "reject", "refuse", "decline", or "against"), or question mark
     in the sentence or line of the yes. Each other sentence or line that
     names the target, also together with another number, or that names no
     target, has none either.
   - A numbered entry without a `Recommended:` line has no such word and no
     second option ("or"). Its question mark only asks the question.
   - A numbered answer names the item number with a yes word, answers a
     message with one numbered entry, or takes the recommended options with a
     phrase such as "go with recommended" or "approve all recommended". Other
     words about the recommended options make the yes ambiguous.
   - A numbered entry can start with a Markdown heading, such as `### 2.`.
   - The question is directly before the answer.
   - No later user message of the source thread names the target or the item
     number. A user message counts whether the user or an agent sent it; an
     assistant message does not count. For a follow-up issue, no later user
     message speaks of filing an issue.
   - After the yes, the target had no close, reopen, merge, force push, or
     comment or review by an account other than the one that `gh` uses. Its
     head is the head of the relay, and its state fits the action.
   - The source thread is in the worker's project, and the pages reach the
     end of the thread.

   Otherwise it refuses with one reason, and the worker asks the user in its
   own thread. A `gh` failure refuses with the reason `target unread`. The
   worker uses a relay for one action, once.
3. **A yes has no age limit.** A later message or a change of the target
   ends it; time alone does not.
4. **A relay on a PR is bound to the head SHA.** A relay whose target is a
   PR counts only with the full head SHA, for each action. A timeline
   `committed` event has no time, so only the head shows a commit after the
   yes. For a merge, the user's words must also name the head SHA, or the
   words that the yes covers must name it: the `Recommended:` line of the
   entry, or the whole entry when it has no such line. The worker merges with
   that SHA as the match head.
5. **Protected steps keep the direct yes.** A live write, a deletion outside
   a worktree, a change of user or host settings, and a plugin install never
   take a relay. The worker passes `--direct-only` for a step that the brief
   or a policy marks direct-only, and the `answer` step keeps the rule of
   #611 for protected steps.
6. **Reports mark one recommended option.** The report line of the brief asks
   for a line `Recommended: <action> <target>` for each numbered decision,
   with the full head SHA for a merge. The close-out rule files proposal
   issues only after the user's yes, so a lead brief needs no "do not file".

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
  and the checks find both.
- Accept voice approvals. They reach T3 Code as agent messages, so the check
  cannot tell them from an agent's claim.

Consequences:

- The user types a yes for an issue or PR action once, in any thread of the
  project.
- A refused relay costs one question in the worker's thread, as before.
- Workers that already run keep their briefs, and ask the user directly.
- A host gate, such as the auto-mode classifier, can still refuse the
  action. The worker then asks the user.
- This decision narrows the #611 rule of
  [ADR 0008](0008-keep-project-lead-state-in-a-cli.md) for issue and PR
  actions.
