# Keep decision packets in an optional queue that no skill fills from sessions

> **Superseded in part (2026-12-07, issue #987).** A new optional field
> that the older queue write function refuses keeps the function name, and
> the queue file marks the version of the function. Read
> [Version marker](#version-marker).

`gtd-next` picks one action but gives no context, options, or
recommendation, so the user must research each decision when it comes up.
The plugin now ships an optional decision queue: three tables and a queue
write function in the GTD database, the `gtd-decision-prepare` skill that
fills the queue with decision packets, and the `gtd-decision-next` skill
that shows the next packet and records the user's answer. `gtd-next` and
the other GTD skills do not change.

The queue is an optional extension of the GTD schema. `gtd-setup` accepts
its tables as optional, as it accepts the migration records, and adds them
only in a separate step after the user says yes. Routine use still never
changes the schema. A database without the queue keeps working as before.

The three tables hold the decision packets, one queue state row for each
owner (the settings, the refill lock, and the last refill result), and the
queue's own write log. Queue writes never use `gtd_requests`: GTD reads
restart when the count of that ledger changes, so a refill would otherwise
interrupt each concurrent read. The queue write function has the security
form of the GTD write function
([ADR 0012](0012-write-gtd-changes-through-a-shipped-function.md)):
SECURITY INVOKER, an empty search path, and no EXECUTE for a public role.
Its first version holds each operation that the two skills and a caller
use, because a later change of the operations needs a new function name.
(Superseded in part; read [Version marker](#version-marker).)

Only `gtd-decision-prepare` writes packet content. `gtd-decision-next` and
a caller change only the packet state: answers, "not now", the item
revision after their own GTD write, delivery, and a stale mark. An answer
and its item revision also reach a packet that a refill marked stale
between that GTD write and the queue write.
Routine use never deletes a packet. Freshness and order are computed at
each read from the current GTD item, so a change of an item makes its
packet stale, and a priority change moves its packet at once.

The skills never contact other sessions. They read only sources that every
host can reach: GTD records, GitHub issues and pull requests named in the
notes, local files named in the notes, and sources that the caller names.
Thread reads, questions to project leads, and the relay of the user's
answer belong to the caller, such as a scheduled task of the host. For T3
Code, a documented scheduled-task prompt, its trigger, and the relay rule
live in [the T3 kit](../design/gtd-decision-t3-trigger.md); the plugin does
not ship them, and no skill links to them.

Considered options:

- The prepare skill creates its tables on its first run. Rejected: routine
  use would change the schema.
- The tables go in a schema without the `gtd_` prefix, so setup never sees
  them. Rejected: it hides tables from the check that protects the GTD
  schema.
- The skills read T3 threads and ask leads themselves. Rejected: the plugin
  serves hosts without T3 Code, and the trigger is personal setup.
- Queue writes go through the GTD write function and `gtd_requests`.
  Rejected: each refill would make concurrent GTD reads restart.

Consequences:

- `gtd-setup`, its classification of `gtd_` relations, and the contract
  tests accept the optional queue tables.
- Without a caller that names more sources, a packet holds only what GTD,
  GitHub, and local files show; open questions stay listed in the packet.
- A refill skips an item without a decision for the user, and records it,
  so that a later refill does not read the item again until it changes.

See [#969](https://github.com/aeghnnsw/cc-toolkit/issues/969), the
[queue contract](../../productivity-skills/references/gtd-decision-queue.md),
and the [queue file](../../productivity-skills/references/gtd-decision-queue.sql).

## Version marker

A `hide` can give the number of hours that it hides a packet, from 1 to
720. The queue write function keeps its name `gtd_decision_apply_v1`. The
`hours` field is optional, so each request without it works as before. The
older function rejects the field: the write fails with
`unsupported or missing operation fields` before it saves anything. So it
fails closed, as a function with a new name does. A new name would make
each queue write fail on a database that has only the older function, until
`gtd-setup` adds the new function.

The queue file marks its version in a comment on the queue write function,
such as `gtd-decision-queue 2`. Each change of the function raises the
number. `gtd-setup` reads the marker. When the marker is missing or has a
lower number, it offers to apply the queue file again. The file replaces
the function and keeps the queue tables and their rows. A change that an
older function accepts with another meaning still needs a new function
name.

A queue file version can add a nullable column with `ADD COLUMN IF NOT
EXISTS`. A second apply adds the column and keeps each row; a row that an
older function wrote has no value in it. Version 4 adds the start time of
the held lock, so that `finish` records when the refill took its lock, and
`refill_needed` compares each `hidden_until` time with that start: the
refill reads its candidates after it takes its lock. See
[#990](https://github.com/aeghnnsw/cc-toolkit/issues/990).

While a packet of an item has a `hidden_until` time in the future, the item
is not a candidate, also when the packet is stale. Otherwise a long "not
now" ends early: the item changes, or the packet passes the age limit, and
the next refill prepares a new packet for the item.

## Candidates are actions

The inbox is a temporary container for raw ideas and draft tasks, and an
inbox item is not always an action. `gtd-process` reads its context and
makes an action with a clear next step, a priority, and a deadline. So the
queue takes only actions: the candidate read returns no inbox item, and the
queue write function refuses `add` and `skip` for one. When an inbox item
with an `Options:` or `Recommendation:` line is a candidate, each agent
capture gets a packet before the user processes it. `gtd-process` keeps the
`Source`, `Context`, `Options`, and `Recommendation` lines of an agent
capture in the notes of its action. So a refill can prepare the packet of
the action, and the relay finds the source thread.

The queue write function keeps its name, and the marker of this version is
3. The function is narrower than version 2: each request that the candidate
read leads to means the same to version 2, which only accepts more. So no
request changes its meaning, and `gtd-setup` offers the update as for
`hide` with `hours`. The packet operations read no item kind, so a caller
can mark stale a packet that version 2 made for an inbox item.

The human action time of an action does not make it a candidate or keep it
out. The refill writes a packet when the action holds a decision for the
user, and a `skip` when it holds none. See
[#995](https://github.com/aeghnnsw/cc-toolkit/issues/995).
