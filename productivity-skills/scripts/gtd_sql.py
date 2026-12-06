#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Render connected Supabase tool arguments, write prepared GTD request files, and make new GTD UUIDs.
Python 3.11+. No network access."""

import argparse
import base64
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

if sys.version_info < (3, 11):
    # Before 3.11, fromisoformat rejects some valid fractional seconds, such as 09:00:00.5.
    # The module keeps Python 3.6 syntax, so that this guard runs.
    import shlex
    sys.exit("gtd_sql: needs Python 3.11 or newer; Python {} is running. No SQL was sent. Run:\n{}".format(
        sys.version.split()[0], " ".join(shlex.quote(arg) for arg in
                                         ["uv", "run", "--no-project", "--python", ">=3.11", "python", *sys.argv])))

import uuid
from zoneinfo import ZoneInfo


# One call of the write function of references/gtd-write-function.sql. The renderer supplies UUIDs, hex, and
# base64 only. The call runs the function only when the payload has the SHA-256 digest of the rendered payload
# (issue #790), so a copy that changes or drops part of the payload saves nothing. The mismatch error depends on
# the payload: PostgreSQL casts a constant at parse time, and so would fail a good call too.
WRITE_CALL = ("SELECT CASE WHEN sha256(p.payload) = decode('{digest}', 'hex')\n"
              "    THEN {call}\n"
              "    ELSE to_jsonb(('payload digest mismatch; nothing was saved; sent payload sha256 ' "
              "|| encode(sha256(p.payload), 'hex'))::int)\n"
              "END AS result FROM (SELECT decode('{payload}', 'base64') AS payload) AS p;\n")
APPLY_CALL = ("public.gtd_connector_apply_v1('{owner}'::uuid, '{request}'::uuid, "
              "convert_from(p.payload, 'UTF8')::jsonb)")
# An agent-capture delete (issue #826): the payload holds a plain delete, and the call runs the write function only
# when each item at the listed payload positions is a live pending inbox item of the owner at the expected revision.
# Pending means is_completed is JSON false: the write function creates each item so, and the schema allows other
# values, which the check refuses. A stored request skips the check, so an exact replay returns its receipt. The
# check lives in the call, not in the write function (ADR 0012). Like the digest check, a refusal casts a message
# that depends on data to int.
CAPTURE_CHECK = ("(SELECT CASE WHEN c.refused IS NULL THEN {call}\n"
                 "        ELSE to_jsonb(('delete_capture refused; nothing was saved; not a live pending inbox item "
                 "at the expected revision: ' || c.refused)::int) END\n"
                 "    FROM (SELECT string_agg(o.operation->>'id', ', ' ORDER BY o.n) AS refused\n"
                 "        FROM jsonb_array_elements(convert_from(p.payload, 'UTF8')::jsonb) WITH ORDINALITY "
                 "AS o (operation, n)\n"
                 "        WHERE o.n IN ({positions})\n"
                 "            AND NOT EXISTS (SELECT 1 FROM public.gtd_requests AS r\n"
                 "                WHERE r.owner_id = '{owner}'::uuid AND r.request_id = '{request}'::uuid)\n"
                 "            AND NOT EXISTS (SELECT 1 FROM public.gtd_items AS i\n"
                 "                WHERE i.owner_id = '{owner}'::uuid AND i.id = (o.operation->>'id')::uuid\n"
                 "                    AND i.deleted_at IS NULL AND i.data->>'kind' = 'inbox'\n"
                 "                    AND i.data->'is_completed' = 'false'::jsonb\n"
                 "                    AND i.revision = (o.operation->>'expected_revision')::bigint)) AS c)")
KINDS = ("inbox", "action", "project")
DATA_FIELDS = {"kind", "title", "notes", "priority", "duration_label", "due", "start"}
PRIORITIES = (0, 1, 5, 9)
BINDING = "~/.config/cc-toolkit/gtd.json"
# A new item of a prepared request (issue #703): prepare replaces it with a new UUID in id and project_id.
PLACEHOLDER = re.compile(r"new:[A-Za-z0-9_-]{1,40}")
# read --source (issue #785): a Source line of the notes starts with "Source:". Its words split at white space and
# at the marks around a link, such as <link>, [text](link), **link**, and `link`, and lose a trailing punctuation
# mark. SOURCE_SEPARATORS is a PostgreSQL regular expression, written for a SQL literal.
SOURCE_LINK = re.compile(r"[A-Za-z0-9._~:/?#@!$&+,;=%-]{1,2000}")
SOURCE_SEPARATORS = "[][[:space:]<>()*`\"'']+"
SOURCE_TRAILERS = ".,;:!?"
OP_FIELDS = {
    "create": {"op", "id", "data"},
    "patch": {"op", "id", "expected_revision", "patch"},
    **{name: {"op", "id", "expected_revision"} for name in ("complete", "reopen", "delete", "restore",
                                                            "delete_capture")},
    **{name: {"op", "id", "expected_revision", "project_id"} for name in ("link", "unlink")},
}


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("nonfinite JSON number")


def load_json(path):
    return json.loads(Path(path).expanduser().read_text(encoding="utf-8"),
                      object_pairs_hook=object_pairs, parse_constant=reject_constant)


def identifier(value):
    if not isinstance(value, str):
        raise ValueError("UUID must be a string")
    return str(uuid.UUID(value))


def validate_date(value):
    if value is None:
        return
    if not isinstance(value, dict):
        raise ValueError("date must be an object or null")
    kind = value.get("kind")
    if kind == "date_only" and set(value) == {"kind", "date"}:
        day = value["date"]
        if not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError("date must be YYYY-MM-DD")
        date.fromisoformat(day)
        return
    fields = {"kind", "local", "time_zone"} if kind == "zoned_datetime" else {"kind", "local"}
    if kind not in ("floating_datetime", "zoned_datetime") or set(value) != fields:
        raise ValueError("unsupported date shape")
    local = value["local"]
    if not isinstance(local, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?", local):
        raise ValueError("local datetime must include seconds and no offset")
    datetime.fromisoformat(local)
    if kind == "zoned_datetime":
        if not isinstance(value["time_zone"], str):
            raise ValueError("time_zone must name an IANA timezone")
        ZoneInfo(value["time_zone"])


def validate_data(data, create=False):
    if not isinstance(data, dict) or not data or set(data) - DATA_FIELDS:
        raise ValueError("unsupported data fields")
    if create and not {"title", "kind"} <= set(data):
        raise ValueError("create needs title and kind")
    if "kind" in data and data["kind"] not in KINDS:
        raise ValueError("invalid kind")
    if "title" in data and (not isinstance(data["title"], str) or not data["title"].strip()):
        raise ValueError("title must be nonblank text")
    for key in ("notes", "duration_label"):
        if key in data and data[key] is not None and not isinstance(data[key], str):
            raise ValueError("invalid text field")
    # The write function trims the same ASCII whitespace and lowercases the same way.
    label = data.get("duration_label")
    if isinstance(label, str) and label.strip(" \t\n\r\f\v").lower() == "@agent":
        raise ValueError("duration_label must not be the legacy @agent label")
    if "priority" in data and (type(data["priority"]) is not int or data["priority"] not in PRIORITIES):
        raise ValueError("priority must be 0 (None), 1 (High), 5 (Medium), or 9 (Low)")
    for key in ("due", "start"):
        if key in data:
            validate_date(data[key])


def validate_request(request):
    if not isinstance(request, dict) or set(request) != {"request_id", "operations"}:
        raise ValueError("request requires request_id and operations only")
    request["request_id"] = identifier(request["request_id"])
    operations = request["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= 20:
        raise ValueError("request requires 1 through 20 operations")
    for operation in operations:
        if not isinstance(operation, dict) or not isinstance(operation.get("op"), str):
            raise ValueError("invalid operation")
        name = operation["op"]
        if name not in OP_FIELDS or set(operation) != OP_FIELDS[name]:
            raise ValueError("unsupported operation or fields")
        operation["id"] = identifier(operation["id"])
        if name != "create":
            revision = operation["expected_revision"]
            if type(revision) is not int or not 1 <= revision <= 9223372036854775807:
                raise ValueError("expected_revision must be a positive bigint integer")
        if name in ("link", "unlink"):
            operation["project_id"] = identifier(operation["project_id"])
        if name in ("create", "patch"):
            validate_data(operation["data" if name == "create" else "patch"], create=name == "create")
    return request


class PrepareError(ValueError):
    """An input error of prepare or read whose text holds no private data, so main prints it."""


def source_link(value):
    """Return `value` when a word of a Source line can equal it (issue #785). The characters exclude quotes and
    backslashes, so the link is safe in a plain SQL literal."""
    if not SOURCE_LINK.fullmatch(value) or value[-1] in SOURCE_TRAILERS:
        raise PrepareError("the --source link must be 1 to 2000 characters of A-Z a-z 0-9 . _ ~ : / ? # @ ! $ & "
                           "+ , ; = % - and must not end with . , ; : ! ?")
    return value


def fill_placeholders(operations, ids, keys=("id", "project_id")):
    """Return the operations with each placeholder in a field of `keys` replaced by its UUID in `ids`."""
    return [{**operation, **{key: ids[operation[key]] for key in keys
                             if isinstance(operation.get(key), str) and operation[key].startswith("new:")}}
            for operation in operations]


def check_request_path(path):
    """Refuse a request file path where the project-lead hook allows no write (ADR 0007, issue #703):
    a name without .json, the folder of the GTD binding, or a Git work tree. A folder that cannot be
    checked counts as refused."""
    folder = Path(os.path.realpath(Path(path).expanduser().parent))
    try:
        in_binding_folder = os.path.samefile(folder, Path(BINDING).expanduser().parent)
    except FileNotFoundError:
        in_binding_folder = False
    if not str(path).endswith(".json") or in_binding_folder:
        raise PrepareError("the request file must be a .json file outside the folder of the GTD binding")
    for parent in (folder, *folder.parents):
        try:
            os.lstat(parent / ".git")
        except FileNotFoundError:
            continue
        except OSError:
            pass
        raise PrepareError("the request file must be outside every Git work tree")


def prepare(path, text, validate=None, creates=("create",), keys=("id", "project_id")):
    """Make a request from the operations in `text`, write it to the new file `path`, and return it.

    `validate` checks a request (default: validate_request); each operation named in `creates` makes a new
    item, whose id is a placeholder; a placeholder can stand in each field of `keys`."""
    validate = validate or validate_request
    operations = json.loads(text, object_pairs_hook=object_pairs, parse_constant=reject_constant)
    if not isinstance(operations, list) or not all(isinstance(operation, dict) for operation in operations):
        raise ValueError("operations must be a list of objects")
    labels = [operation.get("id") for operation in operations if operation.get("op") in creates]
    if (not all(isinstance(label, str) and PLACEHOLDER.fullmatch(label) for label in labels)
            or len(set(labels)) != len(labels)):
        raise PrepareError("each {} needs its own new:<label> id, such as new:1".format(" or ".join(creates)))
    for operation in operations:
        for key in keys:
            value = operation.get(key)
            if isinstance(value, str) and value.startswith("new:") and value not in labels:
                raise PrepareError(f"{key} {value} names no create of this request")
    check_request_path(path)
    ids = {label: str(uuid.uuid4()) for label in labels}
    request = validate({"request_id": str(uuid.uuid4()), "operations": fill_placeholders(operations, ids, keys)})
    try:
        descriptor = os.open(Path(path).expanduser(), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # A retry: the placeholders take the UUIDs of the file's creates, in order.
        try:
            saved = validate(load_json(path))
            made = [operation["id"] for operation in saved["operations"] if operation["op"] in creates]
            same = len(made) == len(labels) and validate({
                "request_id": saved["request_id"],
                "operations": fill_placeholders(operations, dict(zip(labels, made)), keys)}) == saved
        except (OSError, ValueError, KeyError, TypeError):
            same = False
        if not same:
            raise PrepareError(f"{path} holds another request or other data; use a new request file") from None
        return saved
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(request) + "\n")
    return request


def links_query(owner, actions):
    return f"""SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'action_id', l.action_id, 'project_id', l.project_id, 'project_title', p.data->>'title',
        'project_is_completed', p.data->'is_completed', 'project_deleted_at', p.deleted_at
    ) ORDER BY l.action_id, l.project_id), '[]'::jsonb)
    FROM public.gtd_links AS l
    JOIN public.gtd_items AS a ON a.owner_id = l.owner_id AND a.id = l.action_id
    JOIN public.gtd_items AS p ON p.owner_id = l.owner_id AND p.id = l.project_id
    WHERE l.owner_id = '{owner}'::uuid AND l.deleted_at IS NULL
        AND a.data->>'kind' = 'action' AND p.data->>'kind' = 'project'
        AND l.action_id IN ({actions})"""


def load_binding(path):
    """Return the project reference and the owner UUID of the GTD binding at `path`."""
    config = load_json(path)
    if not isinstance(config, dict) or set(config) != {"project_id", "owner_id"}:
        raise ValueError("config requires project_id and owner_id only")
    project = config["project_id"]
    if not isinstance(project, str) or not project or any(c.isspace() or ord(c) < 32 for c in project):
        raise ValueError("invalid project reference")
    return project, identifier(config["owner_id"])


def write_query(call, payload):
    """Return the SQL that runs `call` only when the sent payload has the SHA-256 digest of `payload`."""
    return WRITE_CALL.format(call=call, digest=hashlib.sha256(payload).hexdigest(),
                             payload=base64.b64encode(payload).decode("ascii"))


def render(args):
    project, owner = load_binding(args.config)
    if args.command in ("apply", "prepare"):
        request = (validate_request(load_json(args.request)) if args.command == "apply"
                   else prepare(args.request, args.operations))
        request_id, operations = request["request_id"], request["operations"]
        payload = json.dumps([{**operation, "op": "delete"} if operation["op"] == "delete_capture" else operation
                              for operation in operations]).encode()
        call = APPLY_CALL.format(owner=owner, request=request_id)
        positions = [str(number) for number, operation in enumerate(operations, 1)
                     if operation["op"] == "delete_capture"]
        if positions:
            call = CAPTURE_CHECK.format(call=call, owner=owner, request=request_id, positions=", ".join(positions))
        query = write_query(call, payload)
    elif args.command == "read":
        if not 1 <= args.limit <= 100 or (args.request_count is not None and not 0 <= args.request_count <= 9223372036854775807):
            raise ValueError("invalid page limit or request count")
        after = "NULL::uuid" if args.after is None else f"'{identifier(args.after)}'::uuid"
        kind = "NULL::text" if args.kind is None else f"'{args.kind}'::text"
        baseline = "NULL::bigint" if args.request_count is None else str(args.request_count)
        source = "NULL::text" if args.source is None else f"'{source_link(args.source)}'::text"
        query = f"""WITH ledger AS (
    SELECT count(*) AS request_count FROM public.gtd_requests WHERE owner_id = '{owner}'::uuid
), candidates AS (
    SELECT i.* FROM public.gtd_items AS i CROSS JOIN ledger AS c
    WHERE i.owner_id = '{owner}'::uuid AND i.deleted_at IS NULL
        AND i.data->'is_completed' IS DISTINCT FROM 'true'::jsonb
        AND ({kind} IS NULL OR i.data->>'kind' = {kind})
        AND ({after} IS NULL OR i.id > {after})
        AND ({baseline} IS NULL OR c.request_count = {baseline})
        AND ({source} IS NULL OR EXISTS (
            SELECT 1 FROM regexp_split_to_table(i.data->>'notes', chr(10)) AS line,
                regexp_split_to_table(substring(line FROM '^[[:space:]]*Source:(.*)$'), '{SOURCE_SEPARATORS}') AS word
            WHERE rtrim(word, '{SOURCE_TRAILERS}') = {source}))
    ORDER BY i.id LIMIT {args.limit + 1}
), page AS (
    SELECT * FROM candidates ORDER BY id LIMIT {args.limit}
)
SELECT jsonb_build_object(
    'status', CASE WHEN {baseline} IS NOT NULL AND c.request_count <> {baseline}
        THEN 'inventory_changed' ELSE 'ok' END,
    'owner_id', '{owner}'::uuid, 'kind', {kind}, 'source', {source}, 'scope', 'open',
    'request_count', c.request_count, 'expected_request_count', {baseline},
    'after', {after}, 'limit', {args.limit},
    'rows', (SELECT COALESCE(jsonb_agg(to_jsonb(p) ORDER BY p.id), '[]'::jsonb) FROM page AS p),
    'returned_count', (SELECT count(*) FROM page),
    'has_more', (SELECT count(*) > {args.limit} FROM candidates),
    'next_after', CASE WHEN (SELECT count(*) > {args.limit} FROM candidates)
        THEN (SELECT id FROM page ORDER BY id DESC LIMIT 1) ELSE NULL END,
    'links', ({links_query(owner, 'SELECT id FROM page')})
) AS result FROM ledger AS c;
"""
    elif args.command == "receipt":
        request_id = identifier(args.id)
        query = f"""SELECT COALESCE(r.result, jsonb_build_object(
    'status', 'missing', 'owner_id', '{owner}'::uuid, 'request_id', '{request_id}'::uuid,
    'result_count', 0, 'results', '[]'::jsonb
)) AS result
FROM (SELECT 1) AS anchor
LEFT JOIN public.gtd_requests AS r
ON r.owner_id = '{owner}'::uuid AND r.request_id = '{request_id}'::uuid;
"""
    else:
        item_id = identifier(args.id)
        query = f"""SELECT jsonb_build_object(
    'status', CASE WHEN i.id IS NULL THEN 'missing' ELSE 'ok' END,
    'owner_id', '{owner}'::uuid, 'item', to_jsonb(i),
    'links', ({links_query(owner, 'SELECT i.id')})
) AS result
FROM (SELECT 1) AS anchor
LEFT JOIN public.gtd_items AS i ON i.owner_id = '{owner}'::uuid AND i.id = '{item_id}'::uuid;
"""
    return {"project_id": project, "query": query}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=BINDING)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("apply").add_argument("request")
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("request")
    prepare_parser.add_argument("operations")
    commands.add_parser("get").add_argument("id")
    commands.add_parser("receipt").add_argument("id")
    read = commands.add_parser("read")
    read.add_argument("--kind", choices=KINDS)
    read.add_argument("--after")
    read.add_argument("--limit", type=int, default=50)
    read.add_argument("--request-count", type=int)
    read.add_argument("--source")
    commands.add_parser("uuid").add_argument("--count", type=int, default=1)
    args = parser.parse_args()
    if args.command == "uuid":
        # New request and item UUIDs (issue #541); the command reads no file and needs no binding.
        if not 1 <= args.count <= 100:
            parser.exit(2, "gtd_sql: --count must be 1 through 100; no UUID was made.\n")
        print(json.dumps({"uuids": [str(uuid.uuid4()) for _ in range(args.count)]}))
        return
    try:
        print(json.dumps(render(args)))
    except PrepareError as error:
        parser.exit(2, f"gtd_sql: {error}; no SQL was sent.\n")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"gtd_sql: invalid input ({type(error).__name__}); no SQL was sent.\n")


if __name__ == "__main__":
    main()
