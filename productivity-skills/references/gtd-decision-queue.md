# Decision queue

The decision queue is optional. It holds decision packets: GTD items
prepared for the user's decision, each with its context, the decisions to
make, the options for each decision, and one recommended option.
`gtd-decision-prepare` fills the queue, and `gtd-decision-next` shows the
packets and records the user's answers. Only `gtd-decision-prepare` writes
packet content. `gtd-decision-next` and other callers change only the
packet state. Each change uses the operations below. The other GTD skills
do not use the queue.

The queue takes only GTD actions, never an inbox item. An inbox item is a
raw capture that is not processed yet. `gtd-process` first makes an action
from the inbox item. For an agent capture, the action keeps the `Source`,
`Context`, `Options`, and `Recommendation` lines of the capture.

Read the [cloud operating contract](gtd-cloud.md) first. Its rules for the
GTD binding, the connected SQL tool, request files, receipts, and recovery
apply to the queue too.

## Storage

The [queue file](gtd-decision-queue.sql) holds three tables and the queue
write function `public.gtd_decision_apply_v1`:

- `gtd_decision_packets`: one row for each decision packet.
- `gtd_decision_queue`: one row for each owner, with the settings, the
  refill lock and its start time, and the result of the last refill.
- `gtd_decision_requests`: the write log of the queue.

`gtd-setup` adds the queue only after the user says yes. A database without
it fails each queue read with `relation ... does not exist` and each queue
write with `function public.gtd_decision_apply_v1(uuid, uuid, jsonb) does
not exist`. Nothing is saved. Stop and name `gtd-setup`, which offers the
queue in its step "Add the decision queue".

Queue writes never touch `gtd_requests`. So a queue write never changes the
request count of a GTD inventory read, and never makes that read restart.

The queue file marks its version in a comment on the queue write function:
`gtd-decision-queue 4`. The step "Add the decision queue" of `gtd-setup`
finds an older queue write function and offers to apply the queue file
again. The file keeps the queue tables and their rows, adds the column
`lock_started_at` to `gtd_decision_queue` when it is missing, and changes
no GTD table or record. An older queue write function differs in three
ways:

- A function without a marker refuses a `hide` with `hours`: the write
  fails with `unsupported or missing operation fields`, and nothing is
  saved. When a write fails in this way, stop and name the step "Add the
  decision queue" of `gtd-setup`.
- A function with a marker below 3 adds or skips a packet for an inbox
  item. No write fails because of this difference: the `candidates` read
  returns no inbox item, so a refill sends no such request.
- A function with a marker below 4 records no `started_at` in
  `last_refill`. Then a hide that ends during a refill with no more
  candidates leaves its item without a packet until another change, such
  as a GTD write, makes `refill_needed` true. No write fails because of
  this difference.

## Commands

The queue renderer works as the GTD renderer does. It prints one JSON object
with `project_id` and `query`; pass both unchanged to the connected SQL
tool. Use the private copy of the GTD binding of the operation:

```bash
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> status
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> packets --view next --limit 1
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> packets --view open
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> packets --view undelivered
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> packet <packet-uuid>
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> candidates --limit 50
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> prepare <private-request-file.json> '<operations-json>'
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> apply <private-request-file.json>
uv run --no-project --python '>=3.11' python <plugin-root>/scripts/gtd_decision_sql.py --config <private-binding-copy.json> receipt <request-uuid>
```

Resolve `<plugin-root>` as the cloud contract says. Each read returns one
row, and each read is a consistent database read. The status is `ok`,
except for a `packet` read that finds no packet.

## Freshness and order

A packet is fresh when all of these are true:

- Its state is `open`, and it is not hidden.
- Its item is live, is not completed, and has the revision that the packet
  records.
- It is younger than the age limit (72 hours by default).

An open packet that is not fresh for another reason than "not now" has a
`stale_reason`: `item_changed`, `item_completed`, `item_deleted`, or
`too_old`. A packet with open questions is still fresh. Thread activity
does not make a packet stale here. A caller that reads threads can mark a
packet stale when a thread message about its item makes or cancels its
decision, answers an open question of the packet, or changes a fact or an
option that the packet states. Other thread messages do not make a packet
stale.

"Not now" hides an open packet until its `hidden_until` time. The packet
can become stale before that time. While any packet of an item has a
`hidden_until` time in the future, the item is not a candidate, also when
that packet is stale. So a refill prepares no new packet for the item
before that time. After that time, a packet that is still fresh comes back
to the queue, and a refill prepares a fresh packet for an item whose packet
is stale.

The queue order is computed at each read: priority High (1), Medium (5),
None (0) or another value, then Low (9); then the earliest due date, with
undated items last; then the oldest item. A priority change of an item
moves its packet at once.

## Reads

`status` returns the settings (`target_size`, `refill_level`,
`max_age_hours`), the `lock` that a refill holds (`id` and `until`, or
null), `last_refill` (`started_at`, `finished_at`, `outcome`, and
`gtd_request_count`, or null), `fresh_count`, `hidden_count`,
`stale_count`, `undelivered_count`, the current `gtd_request_count`, and
`refill_needed`. Before the first queue write, it shows the defaults:
target size 10, refill level 8, and age limit 72 hours. `hidden_count`
counts each packet that "not now" hides now: an open packet that is
hidden and not stale, and a packet marked stale whose `hidden_until` time
is in the future. `stale_count` counts each open
packet that has a `stale_reason`. No packet is in both counts.

`refill_needed` is true when fewer than `refill_level` packets are fresh,
unless all of these are true: the last refill found no more candidates, the
GTD request count is the same as then, no open packet is stale, and no
packet has a `hidden_until` time after the `started_at` time of that
refill and at or before now. When a `hidden_until` time passes, its item
can become a candidate again. A refill reads its candidates after it takes
its lock, so it did not see an item whose hide ended after `started_at`,
and the result of the last refill is no longer correct. For a
`last_refill` without `started_at`, which a queue write function with a
marker below 4 wrote, the rule uses its `finished_at` time.

`packets --view next` returns the fresh packets in queue order, `--view
open` each open packet with `fresh`, `hidden_until`, and `stale_reason`,
and `--view undelivered` each packet with an answer that is not delivered.
The default limit is 1 for `next` and 50 for the others, and the maximum is
100; `has_more` shows more rows. Each row has the packet `id`, `state`,
`revision`, `created_at`, `item_revision`, `content`, and `answers`, and an
`item` object with the item's `id`, `title`, `kind`, `priority`, `due`,
`revision`, `is_completed`, and `deleted_at`. Read the item's notes with the
`get` command of the GTD renderer.

`packet <packet-uuid>` returns one packet of the owner in any state, with
the fields of a `packets` row, under `packet`. Its status is `missing`, and
`packet` is null, when the owner has no such packet.

`candidates` returns the GTD items that need a decision packet, in queue
order, as GTD item rows with their project `links`, and the current
`gtd_request_count`. The limit is 1 to 50; `has_more` shows more rows. A
candidate is a live action that is not completed. An inbox item is never a
candidate, also when its notes have an `Options:` or `Recommendation:`
line. The human action time of an action does not matter: an action that
takes the user a long time is a candidate too. An action is not a
candidate while it has an open packet, a packet with a `hidden_until` time
in the future, also a stale packet, or an answered, delivered, or skipped
packet at its current revision.

## Writes

A queue write takes two calls, as a GTD write does: `prepare` with a new
private request file and 1 to 20 operations, then the connected SQL tool
call with the printed arguments. The request file rules, the payload digest
check, `apply <same-file>`, and the receipt procedure of the cloud contract
apply. Write the `id` of `add` and `skip` as a placeholder `new:<label>`;
`prepare` makes its UUID. Write the `id` of `lock` as a placeholder to take
a new lock, or as the UUID of the held lock to extend it. The `lock_id` of
an operation can name the lock placeholder of the same request.

| Operation | Fields after `op` | Effect |
| --- | --- | --- |
| `settings` | `target_size` (1 to 50), `refill_level` (1 to `target_size`), `max_age_hours` (1 to 720) | Changes the settings. Only on request. |
| `lock` | New `id` or the UUID of the held lock, `minutes` (1 to 120) | Takes the refill lock and records its start, or extends the held lock and keeps its start, until `minutes` from now. Fails with `refill lock held until <time>` while another unexpired lock exists. |
| `add` | New `id`, `lock_id`, `item_id`, `item_revision`, `content` | Adds an open packet under the lock, for a live action that is not completed, at its current revision. |
| `skip` | New `id`, `lock_id`, `item_id`, `item_revision`, `reason` | Records under the lock that the item has no decision for the user. The queue skips the item until it changes. |
| `finish` | `lock_id`, `outcome` (`filled`, `no_more_candidates`, or `stopped`), `gtd_request_count` | Records the refill result, with the start of the lock as `started_at`, and releases the lock. |
| `stale` | `id`, `expected_revision` | Marks an open packet stale. The packet keeps its `hidden_until` time. |
| `hide` | `id`, `expected_revision`, and optionally `hours` (1 to 720) | Hides an open packet for `hours` hours, or for 24 hours without `hours` ("not now"). |
| `answer` | `id`, `expected_revision`, `decision` (its number, from 1), `answer` | Records the user's exact words for one decision of an open or stale packet. When each decision has an answer, the packet is `answered`. |
| `track` | `id`, `expected_revision`, `item_revision` | Records the item's current revision after a verified GTD write. Fails for a skipped packet. |
| `deliver` | `id`, `expected_revision`, `decision` | Records that the answer of that decision reached its source. When the packet is `answered` and each answer is delivered, the packet is `delivered`. |

`add` and `skip` fail with `refill lock not held` when the lock expired or
another refill holds it, with `item revision conflict` when the item
changed, with `owned open action missing` when the item is not a live open
action, such as an inbox item, and with `item already has a current
packet` when the item has an open packet, a packet with a `hidden_until`
time in the future, or an answered, delivered, or skipped packet at its
current revision. Each other operation on a packet fails with
`packet revision conflict` when the revision differs. A failed operation
saves nothing of its request.

`answer` and `track` also take a stale packet: a refill can mark a packet
stale between the GTD write of an answer and the queue write of that
answer. The answer then still waits for delivery.

The packet operations `stale`, `hide`, `answer`, `track`, and `deliver`
read no item kind. So they also take a packet that an older queue write
function made for an inbox item: a caller can mark such a packet stale.

`content` has exactly these fields:

```json
{"context": "<what the item is, what is blocked, and the current state>",
 "decisions": [{"question": "<one decision>", "options": ["<option 1>", "<option 2>"],
                "recommended": 2, "reason": "<why option 2, with its evidence>"}],
 "open_questions": ["<a fact that the sources did not settle>"],
 "sources": ["<each link or path that was read>"]}
```

A packet has 1 to 10 decisions, each with 2 to 6 options; `recommended` is
the number of one option, from 1. `open_questions` and `sources` hold at
most 20 texts each. Each text is nonblank.

A packet state is `open`, `answered`, `delivered`, `stale`, or `skipped`.
Routine use never deletes a packet. The receipt lists each operation with
its `op`, and for a packet its `id`, `revision`, and `state`; for `lock`, the
lock `id` and `lock_until`.

After a write, require status `committed` and check the receipt as the cloud
contract says. Read the packets again before you report a change.
