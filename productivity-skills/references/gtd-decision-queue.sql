-- Optional decision queue for the Productivity Skills GTD workflows: decision packets, the queue state of each
-- owner, the queue write log, and the queue write function. The gtd-setup skill applies this file unchanged, after
-- the user says yes, to a database that has the GTD schema. It is safe to apply more than one time: a second apply
-- keeps the tables and their rows, adds each missing column, and replaces the queue write function. The comment on the
-- function at the end marks the version of this file, so that gtd-setup can find an older queue write function.
-- It is plain PostgreSQL. Row-level security is enabled with no policy, and no public role gets a table grant. The
-- function runs with the privileges of the caller (SECURITY INVOKER), and no public role can execute it.
-- Queue writes never touch public.gtd_requests, so a queue write never invalidates a GTD inventory read.
CREATE TABLE IF NOT EXISTS public.gtd_decision_queue (
    owner_id uuid PRIMARY KEY,
    target_size integer NOT NULL DEFAULT 10 CHECK (target_size BETWEEN 1 AND 50),
    refill_level integer NOT NULL DEFAULT 8,
    max_age_hours integer NOT NULL DEFAULT 72 CHECK (max_age_hours BETWEEN 1 AND 720),
    lock_id uuid,
    lock_until timestamptz,
    last_refill jsonb,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (refill_level BETWEEN 1 AND target_size),
    CHECK ((lock_id IS NULL) = (lock_until IS NULL))
);
-- A queue file below version 4 made the table without this column.
ALTER TABLE public.gtd_decision_queue ADD COLUMN IF NOT EXISTS lock_started_at timestamptz;
CREATE TABLE IF NOT EXISTS public.gtd_decision_packets (
    owner_id uuid NOT NULL,
    id uuid NOT NULL,
    item_id uuid NOT NULL,
    item_revision bigint NOT NULL CHECK (item_revision > 0),
    content jsonb NOT NULL,
    state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'answered', 'delivered', 'stale', 'skipped')),
    answers jsonb NOT NULL DEFAULT '[]'::jsonb,
    hidden_until timestamptz,
    revision bigint NOT NULL DEFAULT 1 CHECK (revision > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, id),
    FOREIGN KEY (owner_id, item_id) REFERENCES public.gtd_items (owner_id, id)
);
CREATE TABLE IF NOT EXISTS public.gtd_decision_requests (
    owner_id uuid NOT NULL,
    request_id uuid NOT NULL,
    operations jsonb NOT NULL,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, request_id)
);
-- One open packet for each item.
CREATE UNIQUE INDEX IF NOT EXISTS gtd_decision_packets_open_item
    ON public.gtd_decision_packets (owner_id, item_id) WHERE state = 'open';
CREATE INDEX IF NOT EXISTS gtd_decision_packets_item ON public.gtd_decision_packets (owner_id, item_id);
ALTER TABLE public.gtd_decision_queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.gtd_decision_packets ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.gtd_decision_requests ENABLE ROW LEVEL SECURITY;
CREATE OR REPLACE FUNCTION public.gtd_decision_apply_v1(p_owner_id uuid, p_request_id uuid, p_operations jsonb)
RETURNS jsonb
LANGUAGE plpgsql
VOLATILE
SECURITY INVOKER
SET search_path = ''
AS $gtd_decision$
DECLARE
    v_owner uuid := p_owner_id;
    v_request uuid := p_request_id;
    v_operations jsonb := p_operations;
    v_operation jsonb;
    v_name text;
    v_fields text[];
    v_key text;
    v_content jsonb;
    v_decision jsonb;
    v_number integer;
    v_stored public.gtd_decision_requests%ROWTYPE;
    v_queue public.gtd_decision_queue%ROWTYPE;
    v_packet public.gtd_decision_packets%ROWTYPE;
    v_item public.gtd_items%ROWTYPE;
    v_results jsonb := '[]'::jsonb;
    v_receipt jsonb;
BEGIN
    IF jsonb_typeof(v_operations) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'operations must be an array';
    END IF;
    IF jsonb_array_length(v_operations) NOT BETWEEN 1 AND 20 THEN
        RAISE EXCEPTION 'request requires 1 through 20 operations';
    END IF;
    FOR v_operation IN SELECT value FROM jsonb_array_elements(v_operations)
    LOOP
        IF jsonb_typeof(v_operation) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'operation must be an object';
        END IF;
        v_name := v_operation->>'op';
        CASE v_name
            WHEN 'settings' THEN v_fields := ARRAY['op', 'target_size', 'refill_level', 'max_age_hours'];
            WHEN 'lock' THEN v_fields := ARRAY['op', 'id', 'minutes'];
            WHEN 'add' THEN v_fields := ARRAY['op', 'id', 'lock_id', 'item_id', 'item_revision', 'content'];
            WHEN 'skip' THEN v_fields := ARRAY['op', 'id', 'lock_id', 'item_id', 'item_revision', 'reason'];
            WHEN 'finish' THEN v_fields := ARRAY['op', 'lock_id', 'outcome', 'gtd_request_count'];
            WHEN 'stale' THEN v_fields := ARRAY['op', 'id', 'expected_revision'];
            WHEN 'hide' THEN
                v_fields := ARRAY['op', 'id', 'expected_revision'];
                IF v_operation ? 'hours' THEN
                    v_fields := v_fields || 'hours'::text;
                END IF;
            WHEN 'answer' THEN v_fields := ARRAY['op', 'id', 'expected_revision', 'decision', 'answer'];
            WHEN 'track' THEN v_fields := ARRAY['op', 'id', 'expected_revision', 'item_revision'];
            WHEN 'deliver' THEN v_fields := ARRAY['op', 'id', 'expected_revision', 'decision'];
            ELSE RAISE EXCEPTION 'unsupported operation';
        END CASE;
        IF NOT (v_operation ?& v_fields) OR v_operation - v_fields <> '{}'::jsonb THEN
            RAISE EXCEPTION 'unsupported or missing operation fields';
        END IF;
        FOREACH v_key IN ARRAY ARRAY['id', 'lock_id', 'item_id'] LOOP
            IF v_operation ? v_key THEN
                IF jsonb_typeof(v_operation->v_key) IS DISTINCT FROM 'string' THEN
                    RAISE EXCEPTION '% must be a UUID string', v_key;
                END IF;
                PERFORM (v_operation->>v_key)::uuid;
            END IF;
        END LOOP;
        -- Each count field is a JSON integer without a sign, a fraction, or an exponent.
        FOREACH v_key IN ARRAY ARRAY['expected_revision', 'item_revision', 'gtd_request_count', 'minutes',
            'decision', 'target_size', 'refill_level', 'max_age_hours', 'hours']
        LOOP
            IF v_operation ? v_key AND (jsonb_typeof(v_operation->v_key) IS DISTINCT FROM 'number'
                OR v_operation->>v_key !~ '^(0|[1-9][0-9]{0,17})$')
            THEN
                RAISE EXCEPTION '% must be a nonnegative integer', v_key;
            END IF;
        END LOOP;
        FOREACH v_key IN ARRAY ARRAY['expected_revision', 'item_revision', 'decision'] LOOP
            IF (v_operation->>v_key)::bigint = 0 THEN
                RAISE EXCEPTION '% must be a positive integer', v_key;
            END IF;
        END LOOP;
        FOREACH v_key IN ARRAY ARRAY['answer', 'reason'] LOOP
            IF v_operation ? v_key AND (jsonb_typeof(v_operation->v_key) IS DISTINCT FROM 'string'
                OR v_operation->>v_key ~ '^[[:space:]]*$')
            THEN
                RAISE EXCEPTION '% must be nonblank text', v_key;
            END IF;
        END LOOP;
        CASE v_name
            WHEN 'settings' THEN
                IF (v_operation->>'target_size')::bigint NOT BETWEEN 1 AND 50
                    OR (v_operation->>'refill_level')::bigint NOT BETWEEN 1 AND (v_operation->>'target_size')::bigint
                    OR (v_operation->>'max_age_hours')::bigint NOT BETWEEN 1 AND 720
                THEN
                    RAISE EXCEPTION 'invalid settings: target_size 1-50, refill_level 1-target_size, max_age_hours 1-720';
                END IF;
            WHEN 'lock' THEN
                IF (v_operation->>'minutes')::bigint NOT BETWEEN 1 AND 120 THEN
                    RAISE EXCEPTION 'minutes must be 1 through 120';
                END IF;
            WHEN 'hide' THEN
                IF v_operation ? 'hours' AND (v_operation->>'hours')::bigint NOT BETWEEN 1 AND 720 THEN
                    RAISE EXCEPTION 'hours must be 1 through 720';
                END IF;
            WHEN 'finish' THEN
                IF v_operation->'outcome' NOT IN ('"filled"', '"no_more_candidates"', '"stopped"') THEN
                    RAISE EXCEPTION 'outcome must be filled, no_more_candidates, or stopped';
                END IF;
            WHEN 'add' THEN
                -- PL/pgSQL ends an IF condition at its first THEN outside parentheses, so each CASE expression in a
                -- condition has parentheses.
                v_content := v_operation->'content';
                IF jsonb_typeof(v_content) IS DISTINCT FROM 'object'
                    OR NOT (v_content ?& ARRAY['context', 'decisions', 'open_questions', 'sources'])
                    OR v_content - ARRAY['context', 'decisions', 'open_questions', 'sources'] <> '{}'::jsonb
                THEN
                    RAISE EXCEPTION 'content requires context, decisions, open_questions, and sources only';
                END IF;
                IF jsonb_typeof(v_content->'context') IS DISTINCT FROM 'string'
                    OR v_content->>'context' ~ '^[[:space:]]*$'
                THEN
                    RAISE EXCEPTION 'context must be nonblank text';
                END IF;
                IF jsonb_typeof(v_content->'decisions') IS DISTINCT FROM 'array'
                    OR (CASE WHEN jsonb_typeof(v_content->'decisions') = 'array'
                        THEN jsonb_array_length(v_content->'decisions') NOT BETWEEN 1 AND 10 ELSE true END)
                THEN
                    RAISE EXCEPTION 'content requires 1 through 10 decisions';
                END IF;
                FOR v_decision IN SELECT value FROM jsonb_array_elements(v_content->'decisions')
                LOOP
                    IF jsonb_typeof(v_decision) IS DISTINCT FROM 'object'
                        OR NOT (v_decision ?& ARRAY['question', 'options', 'recommended', 'reason'])
                        OR v_decision - ARRAY['question', 'options', 'recommended', 'reason'] <> '{}'::jsonb
                        OR jsonb_typeof(v_decision->'question') IS DISTINCT FROM 'string'
                        OR v_decision->>'question' ~ '^[[:space:]]*$'
                        OR jsonb_typeof(v_decision->'reason') IS DISTINCT FROM 'string'
                        OR v_decision->>'reason' ~ '^[[:space:]]*$'
                        OR jsonb_typeof(v_decision->'options') IS DISTINCT FROM 'array'
                    THEN
                        RAISE EXCEPTION 'each decision requires question, options, recommended, and reason only';
                    END IF;
                    IF jsonb_array_length(v_decision->'options') NOT BETWEEN 2 AND 6
                        OR EXISTS (SELECT 1 FROM jsonb_array_elements(v_decision->'options') AS o (option)
                            WHERE jsonb_typeof(o.option) IS DISTINCT FROM 'string'
                                OR o.option #>> '{}' ~ '^[[:space:]]*$')
                    THEN
                        RAISE EXCEPTION 'each decision requires 2 through 6 nonblank options';
                    END IF;
                    IF jsonb_typeof(v_decision->'recommended') IS DISTINCT FROM 'number'
                        OR v_decision->>'recommended' !~ '^[1-6]$'
                        OR (v_decision->>'recommended')::integer > jsonb_array_length(v_decision->'options')
                    THEN
                        RAISE EXCEPTION 'recommended must be the number of one option';
                    END IF;
                END LOOP;
                FOREACH v_key IN ARRAY ARRAY['open_questions', 'sources'] LOOP
                    IF jsonb_typeof(v_content->v_key) IS DISTINCT FROM 'array'
                        OR (CASE WHEN jsonb_typeof(v_content->v_key) = 'array'
                            THEN jsonb_array_length(v_content->v_key) > 20 ELSE true END)
                        OR EXISTS (SELECT 1 FROM jsonb_array_elements(
                                CASE WHEN jsonb_typeof(v_content->v_key) = 'array'
                                    THEN v_content->v_key ELSE '[]'::jsonb END) AS e (entry)
                            WHERE jsonb_typeof(e.entry) IS DISTINCT FROM 'string'
                                OR e.entry #>> '{}' ~ '^[[:space:]]*$')
                    THEN
                        RAISE EXCEPTION '% must be a list of at most 20 nonblank texts', v_key;
                    END IF;
                END LOOP;
            ELSE
                NULL;
        END CASE;
    END LOOP;
    INSERT INTO public.gtd_decision_requests (owner_id, request_id, operations)
    VALUES (v_owner, v_request, v_operations) ON CONFLICT DO NOTHING;
    SELECT * INTO STRICT v_stored FROM public.gtd_decision_requests
    WHERE owner_id = v_owner AND request_id = v_request FOR UPDATE;
    IF v_stored.operations IS DISTINCT FROM v_operations THEN
        RAISE EXCEPTION 'request payload mismatch';
    END IF;
    IF v_stored.result IS NOT NULL THEN
        RETURN v_stored.result;
    END IF;
    -- The queue row of the owner serializes the queue writes of the owner.
    INSERT INTO public.gtd_decision_queue (owner_id) VALUES (v_owner) ON CONFLICT DO NOTHING;
    SELECT * INTO STRICT v_queue FROM public.gtd_decision_queue WHERE owner_id = v_owner FOR UPDATE;
    FOR v_operation IN SELECT value FROM jsonb_array_elements(v_operations)
    LOOP
        v_name := v_operation->>'op';
        IF v_name = 'settings' THEN
            UPDATE public.gtd_decision_queue SET
                target_size = (v_operation->>'target_size')::integer,
                refill_level = (v_operation->>'refill_level')::integer,
                max_age_hours = (v_operation->>'max_age_hours')::integer,
                updated_at = clock_timestamp()
            WHERE owner_id = v_owner RETURNING * INTO v_queue;
            v_results := v_results || jsonb_build_array(jsonb_build_object('op', v_name));
        ELSIF v_name = 'lock' THEN
            IF v_queue.lock_until > clock_timestamp() AND v_queue.lock_id <> (v_operation->>'id')::uuid THEN
                RAISE EXCEPTION 'refill lock held until %', v_queue.lock_until;
            END IF;
            UPDATE public.gtd_decision_queue SET
                lock_id = (v_operation->>'id')::uuid,
                lock_until = clock_timestamp() + make_interval(mins => (v_operation->>'minutes')::integer),
                -- refill_needed compares each ended hide with this start: a refill reads its candidates after it
                -- takes its lock. A lock with the UUID of the held lock extends it and keeps the start.
                lock_started_at = CASE WHEN v_queue.lock_id = (v_operation->>'id')::uuid
                    THEN v_queue.lock_started_at ELSE clock_timestamp() END,
                updated_at = clock_timestamp()
            WHERE owner_id = v_owner RETURNING * INTO v_queue;
            v_results := v_results || jsonb_build_array(jsonb_build_object(
                'op', v_name, 'id', v_queue.lock_id, 'lock_until', v_queue.lock_until));
        ELSIF v_name = 'finish' THEN
            IF v_queue.lock_id IS DISTINCT FROM (v_operation->>'lock_id')::uuid THEN
                RAISE EXCEPTION 'refill lock not held';
            END IF;
            UPDATE public.gtd_decision_queue SET
                lock_id = NULL, lock_until = NULL, lock_started_at = NULL,
                last_refill = jsonb_build_object(
                    'started_at', v_queue.lock_started_at,
                    'finished_at', clock_timestamp(), 'outcome', v_operation->'outcome',
                    'gtd_request_count', v_operation->'gtd_request_count'),
                updated_at = clock_timestamp()
            WHERE owner_id = v_owner RETURNING * INTO v_queue;
            v_results := v_results || jsonb_build_array(jsonb_build_object(
                'op', v_name, 'lock_id', (v_operation->>'lock_id')::uuid));
        ELSIF v_name IN ('add', 'skip') THEN
            IF v_queue.lock_id IS DISTINCT FROM (v_operation->>'lock_id')::uuid
                OR v_queue.lock_until <= clock_timestamp()
            THEN
                RAISE EXCEPTION 'refill lock not held';
            END IF;
            -- The queue takes only actions: an inbox item is not processed yet, so it gets no packet.
            SELECT * INTO v_item FROM public.gtd_items
            WHERE owner_id = v_owner AND id = (v_operation->>'item_id')::uuid FOR SHARE;
            IF NOT FOUND OR v_item.deleted_at IS NOT NULL OR v_item.data->'is_completed' = 'true'::jsonb
                OR v_item.data->>'kind' IS DISTINCT FROM 'action'
            THEN
                RAISE EXCEPTION 'owned open action missing';
            END IF;
            IF v_item.revision <> (v_operation->>'item_revision')::bigint THEN
                RAISE EXCEPTION 'item revision conflict';
            END IF;
            IF EXISTS (SELECT 1 FROM public.gtd_decision_packets AS p
                WHERE p.owner_id = v_owner AND p.item_id = v_item.id
                    AND (p.state = 'open' OR p.hidden_until > clock_timestamp()
                        OR (p.state IN ('answered', 'delivered', 'skipped') AND p.item_revision = v_item.revision)))
            THEN
                RAISE EXCEPTION 'item already has a current packet';
            END IF;
            INSERT INTO public.gtd_decision_packets (owner_id, id, item_id, item_revision, content, state)
            VALUES (
                v_owner, (v_operation->>'id')::uuid, v_item.id, v_item.revision,
                CASE WHEN v_name = 'add' THEN v_operation->'content'
                    ELSE jsonb_build_object('reason', v_operation->'reason') END,
                CASE WHEN v_name = 'add' THEN 'open' ELSE 'skipped' END
            ) RETURNING * INTO v_packet;
            v_results := v_results || jsonb_build_array(jsonb_build_object(
                'op', v_name, 'id', v_packet.id, 'revision', v_packet.revision, 'state', v_packet.state));
        ELSE
            SELECT * INTO v_packet FROM public.gtd_decision_packets
            WHERE owner_id = v_owner AND id = (v_operation->>'id')::uuid FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'owned packet missing';
            END IF;
            IF v_packet.revision <> (v_operation->>'expected_revision')::bigint THEN
                RAISE EXCEPTION 'packet revision conflict';
            END IF;
            v_number := (v_operation->>'decision')::integer;
            CASE v_name
                WHEN 'stale' THEN
                    IF v_packet.state <> 'open' THEN
                        RAISE EXCEPTION 'only an open packet can become stale';
                    END IF;
                    v_packet.state := 'stale';
                WHEN 'hide' THEN
                    IF v_packet.state <> 'open' THEN
                        RAISE EXCEPTION 'only an open packet can be hidden';
                    END IF;
                    v_packet.hidden_until := clock_timestamp()
                        + make_interval(hours => COALESCE((v_operation->>'hours')::integer, 24));
                WHEN 'answer' THEN
                    -- A refill can mark a packet stale between the GTD write of an answer and this write.
                    IF v_packet.state NOT IN ('open', 'stale') THEN
                        RAISE EXCEPTION 'only an open or stale packet takes an answer';
                    END IF;
                    IF v_number > jsonb_array_length(v_packet.content->'decisions') THEN
                        RAISE EXCEPTION 'the packet has no decision %', v_number;
                    END IF;
                    IF EXISTS (SELECT 1 FROM jsonb_array_elements(v_packet.answers) AS a (answer)
                        WHERE (a.answer->>'decision')::integer = v_number)
                    THEN
                        RAISE EXCEPTION 'decision % already has an answer', v_number;
                    END IF;
                    v_packet.answers := v_packet.answers || jsonb_build_array(jsonb_build_object(
                        'decision', v_number, 'answer', v_operation->'answer',
                        'answered_at', clock_timestamp(), 'delivered_at', NULL));
                    IF jsonb_array_length(v_packet.answers) = jsonb_array_length(v_packet.content->'decisions') THEN
                        v_packet.state := 'answered';
                    END IF;
                WHEN 'track' THEN
                    IF v_packet.state = 'skipped' THEN
                        RAISE EXCEPTION 'a skipped packet tracks no item';
                    END IF;
                    IF NOT EXISTS (SELECT 1 FROM public.gtd_items AS i
                        WHERE i.owner_id = v_owner AND i.id = v_packet.item_id
                            AND i.revision = (v_operation->>'item_revision')::bigint)
                    THEN
                        RAISE EXCEPTION 'item_revision is not the current revision of the item';
                    END IF;
                    v_packet.item_revision := (v_operation->>'item_revision')::bigint;
                WHEN 'deliver' THEN
                    IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(v_packet.answers) AS a (answer)
                        WHERE (a.answer->>'decision')::integer = v_number AND a.answer->>'delivered_at' IS NULL)
                    THEN
                        RAISE EXCEPTION 'decision % has no undelivered answer', v_number;
                    END IF;
                    SELECT jsonb_agg(CASE WHEN (a.answer->>'decision')::integer = v_number
                        THEN a.answer || jsonb_build_object('delivered_at', clock_timestamp())
                        ELSE a.answer END ORDER BY a.n)
                    INTO v_packet.answers
                    FROM jsonb_array_elements(v_packet.answers) WITH ORDINALITY AS a (answer, n);
                    IF v_packet.state = 'answered' AND NOT EXISTS (
                        SELECT 1 FROM jsonb_array_elements(v_packet.answers) AS a (answer)
                        WHERE a.answer->>'delivered_at' IS NULL)
                    THEN
                        v_packet.state := 'delivered';
                    END IF;
            END CASE;
            UPDATE public.gtd_decision_packets SET
                state = v_packet.state, answers = v_packet.answers, hidden_until = v_packet.hidden_until,
                item_revision = v_packet.item_revision, revision = revision + 1, updated_at = clock_timestamp()
            WHERE owner_id = v_owner AND id = v_packet.id RETURNING * INTO v_packet;
            v_results := v_results || jsonb_build_array(jsonb_build_object(
                'op', v_name, 'id', v_packet.id, 'revision', v_packet.revision, 'state', v_packet.state));
        END IF;
    END LOOP;
    v_receipt := jsonb_build_object(
        'status', 'committed', 'owner_id', v_owner, 'request_id', v_request,
        'result_count', jsonb_array_length(v_results), 'results', v_results
    );
    UPDATE public.gtd_decision_requests SET result = v_receipt
    WHERE owner_id = v_owner AND request_id = v_request;
    RETURN v_receipt;
END;
$gtd_decision$;
REVOKE ALL ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) FROM PUBLIC;
-- The version marker of this file. Change its number with each change of the queue write function.
COMMENT ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) IS 'gtd-decision-queue 4';
-- Supabase can grant table privileges to its public API roles, and EXECUTE on each new function in public to its
-- Data API roles. Plain PostgreSQL does not have these roles.
DO $gtd_decision_grants$
DECLARE
    v_role text;
BEGIN
    FOREACH v_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
            EXECUTE format('REVOKE ALL ON TABLE public.gtd_decision_queue, public.gtd_decision_packets, '
                || 'public.gtd_decision_requests FROM %I', v_role);
        END IF;
    END LOOP;
    FOREACH v_role IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
            EXECUTE format(
                'REVOKE ALL ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) FROM %I', v_role);
        END IF;
    END LOOP;
END
$gtd_decision_grants$;
