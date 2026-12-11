#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Render connected Supabase tool arguments for the optional GTD decision queue, and write prepared queue request
files. Python 3.11+. No network access. references/gtd-decision-queue.sql holds the queue tables and the queue
write function; references/gtd-cloud.md holds the binding, request-file, and receipt rules."""

import argparse
import json
import sys

if sys.version_info < (3, 11):
    # The queue contract runs this script with Python 3.11 or newer, as the GTD renderer.
    # The module keeps Python 3.6 syntax, so that this guard runs.
    import shlex
    sys.exit("gtd_decision_sql: needs Python 3.11 or newer; Python {} is running. No SQL was sent. Run:\n{}".format(
        sys.version.split()[0], " ".join(shlex.quote(arg) for arg in
                                         ["uv", "run", "--no-project", "--python", ">=3.11", "python", *sys.argv])))

from productivity_skills_lib import gtd_render  # noqa: E402

APPLY_CALL = ("public.gtd_decision_apply_v1('{owner}'::uuid, '{request}'::uuid, "
              "convert_from(p.payload, 'UTF8')::jsonb)")
# The defaults of a queue state row in references/gtd-decision-queue.sql, for an owner without one.
DEFAULTS = {"target_size": 10, "refill_level": 8, "max_age_hours": 72}
OUTCOMES = ("filled", "no_more_candidates", "stopped")
VIEWS = ("next", "open", "undelivered")
OP_FIELDS = {
    "settings": {"op", "target_size", "refill_level", "max_age_hours"},
    "lock": {"op", "id", "minutes"},
    "add": {"op", "id", "lock_id", "item_id", "item_revision", "content"},
    "skip": {"op", "id", "lock_id", "item_id", "item_revision", "reason"},
    "finish": {"op", "lock_id", "outcome", "gtd_request_count"},
    "stale": {"op", "id", "expected_revision"},
    "hide": {"op", "id", "expected_revision"},
    "answer": {"op", "id", "expected_revision", "decision", "answer"},
    "track": {"op", "id", "expected_revision", "item_revision"},
    "deliver": {"op", "id", "expected_revision", "decision"},
}
# The fields that an operation can leave out. A hide without hours hides the packet for 24 hours.
OPTIONAL_FIELDS = {"hide": {"hours"}}
# A packet operation that makes a new packet UUID, and a lock that makes a new lock UUID for a placeholder id; a
# lock with the UUID of the held lock extends it. A placeholder can stand in id and lock_id.
CREATES = ("add", "skip")
REUSES = ("lock",)
KEYS = ("id", "lock_id")
COUNTS = {"expected_revision": 1, "item_revision": 1, "decision": 1, "gtd_request_count": 0}
BIGINT = 9223372036854775807
CONTENT = {"context", "decisions", "open_questions", "sources"}
DECISION = {"question", "options", "recommended", "reason"}


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_integer(value, low, high):
    return type(value) is int and low <= value <= high


def validate_content(content):
    if not isinstance(content, dict) or set(content) != CONTENT:
        raise ValueError("content requires context, decisions, open_questions, and sources only")
    if not is_text(content["context"]):
        raise ValueError("context must be nonblank text")
    decisions = content["decisions"]
    if not isinstance(decisions, list) or not 1 <= len(decisions) <= 10:
        raise ValueError("content requires 1 through 10 decisions")
    for decision in decisions:
        if (not isinstance(decision, dict) or set(decision) != DECISION or not is_text(decision["question"])
                or not is_text(decision["reason"]) or not isinstance(decision["options"], list)):
            raise ValueError("each decision requires question, options, recommended, and reason only")
        if not 2 <= len(decision["options"]) <= 6 or not all(is_text(option) for option in decision["options"]):
            raise ValueError("each decision requires 2 through 6 nonblank options")
        if not is_integer(decision["recommended"], 1, len(decision["options"])):
            raise ValueError("recommended must be the number of one option")
    for key in ("open_questions", "sources"):
        entries = content[key]
        if not isinstance(entries, list) or len(entries) > 20 or not all(is_text(entry) for entry in entries):
            raise ValueError(key + " must be a list of at most 20 nonblank texts")


def validate_request(request):
    """Check a queue request as the queue write function does, and return it with normal UUIDs."""
    if not isinstance(request, dict) or set(request) != {"request_id", "operations"}:
        raise ValueError("request requires request_id and operations only")
    request["request_id"] = gtd_render.identifier(request["request_id"])
    operations = request["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= 20:
        raise ValueError("request requires 1 through 20 operations")
    for operation in operations:
        if not isinstance(operation, dict) or not isinstance(operation.get("op"), str):
            raise ValueError("invalid operation")
        name = operation["op"]
        required = OP_FIELDS.get(name)
        if required is None or not required <= set(operation) <= required | OPTIONAL_FIELDS.get(name, set()):
            raise ValueError("unsupported operation or fields")
        for key in ("id", "lock_id", "item_id"):
            if key in operation:
                operation[key] = gtd_render.identifier(operation[key])
        for key, low in COUNTS.items():
            if key in operation and not is_integer(operation[key], low, BIGINT):
                raise ValueError(key + " must be an integer of at least " + str(low))
        for key in ("answer", "reason"):
            if key in operation and not is_text(operation[key]):
                raise ValueError(key + " must be nonblank text")
        if name == "settings" and not (is_integer(operation["target_size"], 1, 50)
                                       and is_integer(operation["refill_level"], 1, operation["target_size"])
                                       and is_integer(operation["max_age_hours"], 1, 720)):
            raise ValueError("invalid settings: target_size 1-50, refill_level 1-target_size, max_age_hours 1-720")
        if name == "lock" and not is_integer(operation["minutes"], 1, 120):
            raise ValueError("minutes must be 1 through 120")
        if name == "hide" and "hours" in operation and not is_integer(operation["hours"], 1, 720):
            raise ValueError("hours must be 1 through 720")
        if name == "finish" and operation["outcome"] not in OUTCOMES:
            raise ValueError("outcome must be filled, no_more_candidates, or stopped")
        if name in ("answer", "deliver") and not is_integer(operation["decision"], 1, 10):
            raise ValueError("decision must be 1 through 10")
        if name == "add":
            validate_content(operation["content"])
    return request


def settings(owner):
    """The settings CTE: the queue state row of the owner, or the defaults."""
    return """settings AS (
    SELECT COALESCE(q.target_size, {target_size}) AS target_size, COALESCE(q.refill_level, {refill_level}) AS refill_level,
        COALESCE(q.max_age_hours, {max_age_hours}) AS max_age_hours, q.lock_id, q.lock_until, q.last_refill
    FROM (SELECT 1) AS anchor LEFT JOIN public.gtd_decision_queue AS q ON q.owner_id = '{owner}'::uuid
)""".format(owner=owner, **DEFAULTS)


# The order of the queue: priority High, Medium, None or another value, Low; the earliest due day, undated last; the
# oldest item. RANK and DUE_DAY read an item as i; ORDER reads the columns that a query gives these names.
RANK = ("CASE i.data->'priority' WHEN '1'::jsonb THEN 0 WHEN '5'::jsonb THEN 1 WHEN '9'::jsonb THEN 3 ELSE 2 END")
DUE_DAY = "COALESCE(i.data->'due'->>'date', left(i.data->'due'->>'local', 10))"
ORDER = "priority_rank, due_day NULLS LAST, item_created_at, item_id"
# The fields of a packet row; PACKET_ROW reads a row of the packets CTE as p.
PACKET_ROW = """jsonb_build_object(
        'id', p.id, 'state', p.state, 'revision', p.revision, 'created_at', p.created_at, 'fresh', p.fresh,
        'hidden_until', p.hidden_until, 'stale_reason', p.stale_reason, 'item_revision', p.item_revision,
        'content', p.content, 'answers', p.answers,
        'item', jsonb_build_object(
            'id', p.item_id, 'title', p.item_data->>'title', 'kind', p.item_data->>'kind',
            'priority', p.item_data->'priority', 'due', p.item_data->'due', 'revision', p.item_current_revision,
            'is_completed', p.item_data->'is_completed', 'deleted_at', p.item_deleted_at)
    )"""


def packets(owner):
    """The packet CTEs: each packet of the owner with its item and its freshness. Needs the settings CTE."""
    return """base AS (
    SELECT p.*, i.data AS item_data, i.revision AS item_current_revision, i.deleted_at AS item_deleted_at,
        CASE WHEN p.state <> 'open' THEN NULL
            WHEN i.deleted_at IS NOT NULL THEN 'item_deleted'
            WHEN i.data->'is_completed' = 'true'::jsonb THEN 'item_completed'
            WHEN i.revision <> p.item_revision THEN 'item_changed'
            WHEN p.created_at <= now() - make_interval(hours => s.max_age_hours) THEN 'too_old'
        END AS stale_reason,
        p.state = 'open' AND p.hidden_until IS NOT NULL AND p.hidden_until > now() AS hidden,
        EXISTS (SELECT 1 FROM jsonb_array_elements(p.answers) AS a (answer)
            WHERE a.answer->>'delivered_at' IS NULL) AS undelivered,
        {rank} AS priority_rank, {due_day} AS due_day, i.created_at AS item_created_at
    FROM public.gtd_decision_packets AS p
    JOIN public.gtd_items AS i ON i.owner_id = p.owner_id AND i.id = p.item_id
    CROSS JOIN settings AS s
    WHERE p.owner_id = '{owner}'::uuid
), packets AS (
    SELECT b.*, b.state = 'open' AND b.stale_reason IS NULL AND NOT b.hidden AS fresh FROM base AS b
)""".format(owner=owner, rank=RANK, due_day=DUE_DAY)


def status_query(owner):
    # hidden counts a packet that a refill marked stale while its hidden_until time is in the future: it keeps its
    # item out of the candidates until that time. refill_needed keeps the no_more_candidates exception only while no
    # hidden_until time passed after the last refill took its lock: the candidate read of that refill did not see the
    # item. A last_refill without started_at, from a queue write function below version 4, falls back to finished_at.
    return """WITH {settings}, {packets}, ledger AS (
    SELECT count(*) AS request_count FROM public.gtd_requests WHERE owner_id = '{owner}'::uuid
), counts AS (
    SELECT count(*) FILTER (WHERE fresh) AS fresh,
        count(*) FILTER (WHERE (hidden AND stale_reason IS NULL)
            OR (state = 'stale' AND hidden_until > now())) AS hidden,
        count(*) FILTER (WHERE stale_reason IS NOT NULL) AS stale, count(*) FILTER (WHERE undelivered) AS undelivered
    FROM packets
)
SELECT jsonb_build_object(
    'status', 'ok', 'owner_id', '{owner}'::uuid, 'now', now(),
    'target_size', s.target_size, 'refill_level', s.refill_level, 'max_age_hours', s.max_age_hours,
    'lock', CASE WHEN s.lock_until > now() THEN jsonb_build_object('id', s.lock_id, 'until', s.lock_until) END,
    'last_refill', s.last_refill,
    'fresh_count', n.fresh, 'hidden_count', n.hidden, 'stale_count', n.stale, 'undelivered_count', n.undelivered,
    'gtd_request_count', c.request_count,
    'refill_needed', n.fresh < s.refill_level AND NOT COALESCE(
        s.last_refill->>'outcome' = 'no_more_candidates'
            AND (s.last_refill->>'gtd_request_count')::bigint = c.request_count AND n.stale = 0
            AND NOT EXISTS (SELECT 1 FROM packets AS p
                WHERE p.hidden_until > COALESCE((s.last_refill->>'started_at')::timestamptz,
                    (s.last_refill->>'finished_at')::timestamptz) AND p.hidden_until <= now()),
        false)
) AS result FROM settings AS s CROSS JOIN ledger AS c CROSS JOIN counts AS n;
""".format(owner=owner, settings=settings(owner), packets=packets(owner))


def packets_query(owner, view, limit):
    where = {"next": "fresh", "open": "state = 'open'", "undelivered": "undelivered"}[view]
    return """WITH {settings}, {packets}, selected AS (
    SELECT * FROM packets WHERE {where} ORDER BY {order} LIMIT {more}
), page AS (
    SELECT * FROM selected ORDER BY {order} LIMIT {limit}
)
SELECT jsonb_build_object(
    'status', 'ok', 'owner_id', '{owner}'::uuid, 'view', '{view}', 'limit', {limit}, 'now', now(),
    'rows', (SELECT COALESCE(jsonb_agg({row} ORDER BY {order}), '[]'::jsonb) FROM page AS p),
    'returned_count', (SELECT count(*) FROM page),
    'has_more', (SELECT count(*) > {limit} FROM selected)
) AS result;
""".format(owner=owner, view=view, where=where, limit=limit, more=limit + 1, order=ORDER, row=PACKET_ROW,
           settings=settings(owner), packets=packets(owner))


def packet_query(owner, packet_id):
    return """WITH {settings}, {packets}
SELECT jsonb_build_object(
    'status', CASE WHEN p.id IS NULL THEN 'missing' ELSE 'ok' END, 'owner_id', '{owner}'::uuid, 'now', now(),
    'packet', CASE WHEN p.id IS NULL THEN NULL ELSE {row} END
) AS result
FROM (SELECT 1) AS anchor LEFT JOIN packets AS p ON p.id = '{packet}'::uuid;
""".format(owner=owner, packet=packet_id, row=PACKET_ROW, settings=settings(owner), packets=packets(owner))


def candidates_query(owner, limit):
    return """WITH ledger AS (
    SELECT count(*) AS request_count FROM public.gtd_requests WHERE owner_id = '{owner}'::uuid
), selected AS (
    SELECT i.*, {rank} AS priority_rank, {due_day} AS due_day, i.created_at AS item_created_at, i.id AS item_id
    FROM public.gtd_items AS i
    WHERE i.owner_id = '{owner}'::uuid AND i.deleted_at IS NULL
        AND i.data->'is_completed' IS DISTINCT FROM 'true'::jsonb AND i.data->>'kind' = 'action'
        AND NOT EXISTS (SELECT 1 FROM public.gtd_decision_packets AS p
            WHERE p.owner_id = i.owner_id AND p.item_id = i.id
                AND (p.state = 'open' OR p.hidden_until > now()
                    OR (p.state IN ('answered', 'delivered', 'skipped') AND p.item_revision = i.revision)))
    ORDER BY {order} LIMIT {more}
), page AS (
    SELECT * FROM selected ORDER BY {order} LIMIT {limit}
)
SELECT jsonb_build_object(
    'status', 'ok', 'owner_id', '{owner}'::uuid, 'limit', {limit},
    'gtd_request_count', c.request_count,
    'rows', (SELECT COALESCE(jsonb_agg(
        to_jsonb(p) - ARRAY['priority_rank', 'due_day', 'item_created_at', 'item_id'] ORDER BY {order}),
        '[]'::jsonb) FROM page AS p),
    'returned_count', (SELECT count(*) FROM page),
    'has_more', (SELECT count(*) > {limit} FROM selected),
    'links', ({links})
) AS result FROM ledger AS c;
""".format(owner=owner, limit=limit, more=limit + 1, rank=RANK, due_day=DUE_DAY, order=ORDER,
           links=gtd_render.links_query(owner, "SELECT id FROM page"))


def render(args):
    project, owner = gtd_render.load_binding(args.config)
    if args.command in ("apply", "prepare"):
        request = (validate_request(gtd_render.load_json(args.request)) if args.command == "apply"
                   else gtd_render.prepare(args.request, args.operations, validate_request, CREATES, KEYS, REUSES))
        call = APPLY_CALL.format(owner=owner, request=request["request_id"])
        query = gtd_render.write_query(call, json.dumps(request["operations"]).encode())
    elif args.command == "status":
        query = status_query(owner)
    elif args.command == "packets":
        limit = args.limit if args.limit is not None else (1 if args.view == "next" else 50)
        if not 1 <= limit <= 100:
            raise gtd_render.PrepareError("--limit must be 1 through 100")
        query = packets_query(owner, args.view, limit)
    elif args.command == "packet":
        query = packet_query(owner, gtd_render.identifier(args.id))
    elif args.command == "candidates":
        if not 1 <= args.limit <= 50:
            raise gtd_render.PrepareError("--limit must be 1 through 50")
        query = candidates_query(owner, args.limit)
    else:
        request_id = gtd_render.identifier(args.id)
        query = """SELECT COALESCE(r.result, jsonb_build_object(
    'status', 'missing', 'owner_id', '{owner}'::uuid, 'request_id', '{request}'::uuid,
    'result_count', 0, 'results', '[]'::jsonb
)) AS result
FROM (SELECT 1) AS anchor
LEFT JOIN public.gtd_decision_requests AS r
ON r.owner_id = '{owner}'::uuid AND r.request_id = '{request}'::uuid;
""".format(owner=owner, request=request_id)
    return {"project_id": project, "query": query}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=gtd_render.BINDING)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    view = commands.add_parser("packets")
    view.add_argument("--view", choices=VIEWS, default="next")
    view.add_argument("--limit", type=int)
    commands.add_parser("packet").add_argument("id")
    commands.add_parser("candidates").add_argument("--limit", type=int, default=10)
    commands.add_parser("receipt").add_argument("id")
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("request")
    prepare_parser.add_argument("operations")
    commands.add_parser("apply").add_argument("request")
    args = parser.parse_args()
    try:
        print(json.dumps(render(args)))
    except gtd_render.PrepareError as error:
        parser.exit(2, "gtd_decision_sql: {}; no SQL was sent.\n".format(error))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, "gtd_decision_sql: invalid input ({}); no SQL was sent.\n".format(type(error).__name__))


if __name__ == "__main__":
    main()
