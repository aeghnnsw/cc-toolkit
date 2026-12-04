# Write GTD changes through a shipped write function

> **Superseded in part (2026-12-04, issue #826).** The rendered call of an
> agent-capture delete holds a check outside the write function. Read
> [Agent-capture delete check](#agent-capture-delete-check).

Each GTD write rendered the full write transaction, about 11.6k characters
of SQL plus the request, and the agent passed that text to the connected
SQL tool. The text entered the model context two times: once as renderer
output, and once as the tool argument. A one-operation write sent about
11.8k characters; a 20-operation write sent up to 15.4k. In one lead
session, eight write cycles took about 9 minutes and about 106k characters,
and the model spent 44 to 46 s on each write while it wrote the SQL again
([#662](https://github.com/aeghnnsw/cc-toolkit/issues/662)).

Decisions:

1. **One write function holds the write logic.** The plugin ships
   `public.gtd_connector_apply_v1(p_owner_id uuid, p_request_id uuid,
   p_operations jsonb)` in its own file,
   [gtd-write-function.sql](../../productivity-skills/references/gtd-write-function.sql).
   It keeps the checks, error messages, and receipt of the former
   transaction and returns the receipt. The renderer prints one short call
   of it: a one-operation write sends about 300 characters. The transaction
   file is removed, so the write logic has one copy. (Superseded in part:
   one check lives in the rendered call; read
   [Agent-capture delete check](#agent-capture-delete-check).)
2. **The function adds no access.** It is SECURITY INVOKER, with
   `search_path = ''` and qualified names. The same file revokes EXECUTE
   from PUBLIC, `anon`, `authenticated`, and `service_role`, because
   Supabase grants EXECUTE on each new function in `public` to its Data API
   roles. Only the role of the connected route calls it, and that role can
   already run any SQL and bypasses row-level security.
3. **A database without the function fails closed.** The call fails with
   "does not exist" before any write, and the GTD skills name `gtd-setup`.
   The renderer has no fallback to the full SQL. A later change of the
   function contract gets a new name, so an older database also fails
   closed.
4. **`gtd-setup` adds the function.** It applies the write function file
   after the table schema to a new database. To an existing complete database,
   including one whose binding the user keeps, it applies only the write
   function file, after the user confirms, under the migration name
   `gtd_connector_apply_v1`. A second apply of the table schema on a
   migrated database would revoke its browser grants, so the upgrade never
   applies the table schema again.

The name does not reuse `gtd_apply`: a database that was migrated from the
native workflow can hold a browser function of that name, which takes the
owner from the browser session.

Rejected alternatives:

- Shorten the SQL text. Without comments and white space, the transaction
  is still about 8.6k characters, sent two times.
- Remove the SQL checks that the renderer repeats. The database checks are
  the defense against a request that the renderer did not validate.
- Send the SQL from a local client with a token. The renderer never
  connects or reads credentials, and the connected route has no second
  token client ([ADR 0003](0003-use-connected-supabase-for-gtd.md)).
- Fall back to the full SQL for a database without the function. Writes
  would keep working there, but each would cost 12k characters again, and
  agents could keep the fallback path without an upgrade.
- Reuse the browser function `gtd_apply`. It needs a browser session, and
  it stores a different result shape in the shared request ledger.

Consequences:

- After an update of the plugin, writes to a database without the function
  fail until the user runs `gtd-setup`. Reads keep working.
- A token connector needs the Migrations (Read-write) permission for the
  upgrade, as for a new database.
- Reads still render their SQL; they are about 0.4k to 2.1k characters.
- This decision supersedes in part
  [ADR 0003](0003-use-connected-supabase-for-gtd.md) (the packaged
  transaction) and [ADR 0004](0004-ship-the-gtd-schema.md) (no schema
  upgrade procedure; one shipped schema file).

## Agent-capture delete check

An agent soft-deleted an agent capture that the user had already
completed. The write function checks the revision, but the agent read the
new revision and sent it. Only the gtd-inbox skill text said to delete a
pending inbox item, and a context compaction dropped that rule.

Decision: the renderer accepts the operation `delete_capture`, and the
gtd-inbox skill uses it to delete an agent capture. The rendered call
checks each such item before it calls the write function: the item is
live, has kind `inbox`, has `is_completed` set to `false`, and is at the
expected revision. The schema allows other `is_completed` values, and the
check cannot tell whether such an item is open, so it refuses the item. A
refused call fails with an error and saves nothing. The write function
receives a plain `delete`, so its contract does not change. This check is
an exception to decision 1: it is write logic outside the write function.

Reasons: the check needs no new function and no migration, so each
database keeps working after an update of the plugin. The check has the
form of the payload digest check, which the call already holds.

Rejected alternatives:

- Add `gtd_connector_apply_v2` with the check, as decision 3 requires for a
  change of the function contract. Each user would have to apply a
  migration through `gtd-setup` before agent captures could be deleted.
- Change nothing. A soft delete can be restored, but the user does not see
  that an agent deleted a processed record.

Consequences:

- The check guards only the `delete_capture` operation. An agent that sends
  a plain `delete` is not checked.
- The call names the payload positions of the checked items. The digest
  covers the payload but not the rest of the call, as for the owner and
  request UUIDs. So a copy of the call that drops a position sends that
  delete without the check.
- The function stores no refused request, so the receipt of a refused
  request is `missing`, and the error of the call is the only report.
- The check reads the item without a lock. The write function checks the
  revision again under its lock, so a change after the check fails the
  write.
