---
name: gtd-inbox
description: "Use when capturing thoughts or tasks into the GTD inbox, when the user's instructions ask you to add waiting items to the GTD inbox (agent captures), when the work of an agent capture is done, or when listing, counting, removing, clearing, or restoring inbox items."
---

Manage raw GTD captures in the configured Supabase store. Save captures
immediately. Keep their wording and scope.

A subagent, or a child task that another agent started, adds no agent
capture and deletes no done agent capture. For agent captures, it reads
neither the cloud operating contract nor the shared planning policy below,
and it reads no GTD data. It reports to its parent the items that wait on
the user and the work that it did, and the parent decides which agent
captures to add or delete. A request that the user makes directly in a
child task, such as "capture X", is not an agent capture. Follow it as any
other request.

Before any operation, read the [cloud operating contract](../../references/gtd-cloud.md)
and [shared planning policy](../../references/gtd-planning.md). Use the cloud
contract for the GTD binding, connector calls, UUIDs, revisions, atomic
writes, receipts, and recovery.

## Gather

Use the request to choose capture, list, count, remove, clear, or restore.
An empty invocation lists pending captures. When the user's instructions
ask you to add waiting items to the GTD inbox, follow
[Agent capture](#agent-capture). When the work of an agent capture is
done, follow [Done agent captures](#done-agent-captures). Ask only when
the intended operation or record is unclear. Keep the question concise,
and use `ask_question` for a choice.

For a capture, validate the route and write without first organizing the
inbox. For list or count, read the complete pending inbox. For removal or
clear, read the pending records and retain the selected UUIDs. For explicit
restoration, retrieve the requested deleted records through the cloud
contract.

## Select

- **Capture:** Keep each supplied occurrence, including identical text, as
  a distinct record. Do not merge similar thoughts or broaden their scope.
  Do not clarify or plan the task during capture. An agent capture is
  the exception: it adds a proposal in its notes, and it skips an item
  that GTD already holds.
- **Remove:** Resolve the requested item to its UUID. If several records
  match, show their full titles and short unique ID suffixes. Ask which
  occurrence the user means.
- **Clear:** Select the UUIDs in the complete pending inbox just read. An
  explicit request to clear it authorizes that set. Ask for confirmation
  only when the request did not already authorize clearing.
- **Restore:** Use the explicitly selected deleted UUIDs. A new capture
  with similar wording is not a restoration request.

Keep the captured title exact. If useful, store an unambiguous relative-date
annotation separately in notes. Follow the cloud date rules and retain the
original phrase. Leave ambiguous dates unchanged. A preferred work date is
not a deadline.

## Apply

Each write takes two calls, as the cloud contract says. First, run the
`prepare` command with the path of a new private request file and the
operations. `prepare` creates the file and prints `project_id` and
`query`. Then send both fields unchanged with one connected SQL tool call.
Never write the UUID of a new item or a request by hand. The call checks a
digest of its payload. When it reports `payload digest mismatch`, or
invalid base64 or hexadecimal data, nothing was saved: run `apply` with the
same request file, and send its output unchanged.

Capture immediately without a confirmation step. Give each occurrence its
own `create` with its own `new:<label>` placeholder, such as `new:1`. Keep
the request file for recovery through the cloud contract.

Remove or clear with authorized soft-delete batches under the cloud
contract: one `delete` of each selected UUID at its current revision.
Select only the record UUIDs gathered above. Captures added after that
selection must survive. Restore only the selected records in an explicit
restore batch: one `restore` of each selected UUID at its current
revision. List and count requests perform no writes.

Use the cloud receipt and readback procedure before reporting success.
Resolve uncertain outcomes through that procedure before another write.

## Agent capture

An agent capture is an inbox item that an agent adds when a task that it
was given stops and waits on the user. Add agent captures only when the
user's instructions ask for them, for example the rule that `gtd-setup`
adds to the global `CLAUDE.md` or `AGENTS.md`, or to
`~/.gemini/GEMINI.md` for Antigravity. `gtd-process` processes each
agent capture, in a run that the user starts or in its unattended mode,
unless its work is done first; see
[Done agent captures](#done-agent-captures). The decision queue takes no
inbox item. An agent capture reaches the queue only after `gtd-process`
makes an action from the capture. The action keeps the `Source`,
`Context`, `Options`, and `Recommendation` lines of the capture.

Add one agent capture for each of these items:

- A decision that only the user can make.
- A finding that needs the user's attention.
- A finished result that the user must review, with or without a linked
  GTD project.

Add no agent capture for these items:

- Any item in a conversation where the user answers turn by turn, such as
  a question, a confirmation, or a result of the current turn. The user
  sees it in the conversation.
- A decision that you made and that is easy to reverse. Put it in the notes
  of the review item.
- An item that GTD already holds: a pending inbox item or an open action
  with the same `Source` link and the same decision, finding, or result.

A subagent or a child task adds no agent capture; see the rule at the
start of this skill.

Write a one-line title that names the decision or the review and its
source reference, for example `Decide the access rule for agent captures
(#406)`. Write the notes in this form, and leave out the `Options` line
when there is no decision:

```text
Source: <thread, issue, or pull request link>
Context: <what is blocked, finished, or found>
Options: <the choices>
Recommendation: <one choice and its reason>

Proposed next action: <a concrete human action>
Proposed project: <an existing project, a new project outcome, or none>
Proposed priority: <High (1), Medium (5), Low (9), or None (0)>
Proposed deadline: <a date and its evidence, or none>
Proposed effort: <the human effort and its duration label, or unknown>
```

Use the shared planning policy for the proposed values. Propose a deadline
only from evidence of a real deadline. Set only `kind` to `inbox`, `title`,
and `notes`. The other fields keep their defaults, because a proposal is
not a commitment.

Before you save, run `read --source '<link>'` once for each `Source` link
of the captures, as the cloud contract says. Compare each pending inbox
item and open action of the result with the capture. When the renderer
refuses a link, read the complete pending inbox and the open actions, and
compare their `Source` lines instead. Save the agent captures of one turn together, without a confirmation step:
one `prepare` call with one `create` for each capture, then one connected
SQL tool call. Above the batch limit of the cloud contract, split the
captures into batches, with one request for each batch. Make no other GTD
change: for an agent capture, an agent never changes, completes, or
restores a record, it deletes a record only as
[Done agent captures](#done-agent-captures) allows, and it never starts
`gtd-setup`.

### Done agent captures

A pending agent capture is not yet a GTD action. Its work is done when the
user gave the answer that it waits on, such as the decision or the review,
and you then did all the work that the answer asks for. The user's answer
in this conversation is the confirmation; ask for no other. Then
soft-delete the capture:

- Delete each done agent capture that you saved in this conversation.
- Delete another done agent capture only when you see it in an inbox read
  that you make anyway, such as the read before you save.

Decide only from this conversation: the user's answer and the work that
you or your subagents did after it. Read no other source to decide, such
as a pull request or an issue; `gtd-process` checks those. Keep the
capture pending when some of its work still waits, or when you are not
sure that all of it is done. A subagent or a child task deletes no done
agent capture; see the rule at the start of this skill.

Delete only a pending inbox item with a `Source` line and `Proposed` lines
in its notes. Use a soft delete under the cloud contract: one `prepare`
call with a `delete_capture` of its UUID at its current revision, then one
connected SQL tool call. Never use a plain `delete` for an agent capture:
only the call of a `delete_capture` checks that the record is still a live
pending inbox item at that revision. Change no other record. Use the cloud
receipt and readback procedure before you report the deletion. The receipt
names the operation `delete`.

When the call fails with `delete_capture refused; nothing was saved`, the
record is no longer a pending inbox item at that revision: for example,
`gtd-process` processed it, or the user completed or deleted it. Keep the
record, and do not read its new revision to send the delete again. Report
its title and the error.

When a read shows that a done agent capture is no longer a pending inbox
item, such as a capture from which `gtd-process` made an action, send no
delete. The unattended mode of `gtd-process` completes that action when
the user gave its answer and its work is done.

## Report

For agent captures, end the final message of the turn with a
`## Needs you` list. Give one line for each item: its title and the short
unique ID suffix of the saved record. For an item that was not saved, give
its title and the error, such as a missing GTD binding or connector sign-in.

For each agent capture that you deleted, give one line in the final message
of the turn: `Deleted from the inbox: <title> (<full UUID>)`. Put these
lines after the `## Needs you` list when there is one. The full UUID lets
the user restore the capture. For a failed or uncertain deletion, give the
title and the error.

For capture, show the saved wording. Then show the pending count when a
complete read succeeds. Mention any similar existing item after capture;
similarity does not change the saved records.

For list, show **Inbox (N items)** and a numbered list with full titles.
Distinguish identical titles with short unique ID suffixes. For count,
report the number of pending captures. Say “Inbox is empty” only after a
complete successful read.

For remove, clear, or restore, report the affected count and remaining
pending count when available. State any failed or uncertain result. A
failed count does not undo a confirmed capture or establish an empty inbox.
