# Ship the GTD schema and a setup skill

> **Superseded in part (2026-11-28, issue #662).** The plugin also ships a
> write function in a second file, and setup adds it to an existing complete
> database after the user confirms. Read [Write function](#write-function)
> and [ADR 0012](0012-write-gtd-changes-through-a-shipped-function.md).

The five GTD skills used a Supabase database that the plugin could not
create. The only schema was a test fixture, and
[ADR 0003](0003-use-connected-supabase-for-gtd.md) left new database setup
as separate work. The plugin now ships one schema file and the user-invoked
`gtd-setup` skill. The skill applies the schema through the connected route
and writes the GTD binding. Only a person starts it, so a capture request
never creates a project. The contract tests create their database from the
shipped file, so the tested schema and the shipped schema cannot differ.
(Superseded in part: they also apply the write function file; read
[Write function](#write-function).)

The owner is a plain UUID. Setup generates it for a new database and creates
no Supabase Auth user. The renderer and the transaction scope each operation
to the owner in the GTD binding and never read an Auth identity, so an Auth
user would add an account in a second system with no effect on access.
(Superseded in part: the write function replaces the transaction; read
[Write function](#write-function).)

The schema has three tables: `gtd_items`, `gtd_links`, and `gtd_requests`.
They hold only the columns, keys, and checks that the shipped renderer and
transaction use. (Superseded in part: the write function replaces the
transaction; read [Write function](#write-function).) The snapshot table, the source columns, and the source
trigger are optional migration records. They belong to a database that was
migrated from the native workflow, and routine use preserves them there.

Row-level security is enabled on each table with no policy, and no public
role gets a grant. The connected route runs as a database role that bypasses
row-level security, and the plugin ships no browser access. Each other role,
including the roles of the public Data API, therefore reads and writes
nothing.

Rejected alternative: ship the four-table shape of the first database, with
its browser Auth parts: policies for the `authenticated` role, which need
an Auth user as the owner, and functions for browser calls. A new user would
create an Auth user and get policies and functions that no shipped skill
uses or tests. The
snapshot table and the source columns would stay empty in each database that
was not migrated.

Consequences:

- Setup never repairs a partial schema and builds no schema upgrade
  procedure. (Superseded in part: setup adds the write function; read
  [Write function](#write-function).) The schema file is safe to apply
  more than one time.
- A connector role that cannot bypass row-level security cannot use the
  tables. Setup checks the role and reports this state.
- Browser access needs a new decision, with policies and an owner identity
  that the browser session can prove.

See [#403](https://github.com/aeghnnsw/cc-toolkit/issues/403) and the shipped
[schema](../../productivity-skills/references/gtd-schema.sql).

## Write function

Since 2026-11-28, the plugin also ships the write function that each GTD
write calls, in its own file. Setup applies it after the schema to a new
database. To an existing complete database, setup applies only that file,
after the user confirms: a second apply of the schema would revoke the
browser grants of a migrated database. Adding the write function is not a
repair of a partial schema. The contract tests create their database from
both shipped files. The function is SECURITY INVOKER, and no public role can
execute it, so each role of the public Data API still reads and writes
nothing. [ADR 0012](0012-write-gtd-changes-through-a-shipped-function.md)
records the decision. See
[#662](https://github.com/aeghnnsw/cc-toolkit/issues/662).
