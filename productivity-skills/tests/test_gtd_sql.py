"""Public renderer and synthetic PostgreSQL contract tests. No hosted services."""

import ast
import base64
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock
import uuid


PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "gtd_sql.py"
SCHEMA = PLUGIN / "references" / "gtd-schema.sql"
WRITE_FUNCTION = PLUGIN / "references" / "gtd-write-function.sql"
QUEUE = PLUGIN / "references" / "gtd-decision-queue.sql"
OWNER = "00000000-0000-4000-8000-000000000001"
# The Data API roles of Supabase. Plain PostgreSQL does not have them, so a test creates them.
API_ROLES = ("anon", "authenticated", "service_role")
API_ROLE_ARRAY = "ARRAY[{}]".format(", ".join(f"'{role}'" for role in API_ROLES))
CREATE_API_ROLES = f"""DO $roles$ DECLARE v_role text; BEGIN
    FOREACH v_role IN ARRAY {API_ROLE_ARRAY} LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
            EXECUTE format('CREATE ROLE %I', v_role);
        END IF;
    END LOOP;
END $roles$;"""
OTHER_OWNER = "00000000-0000-4000-8000-000000000002"


class RendererCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="gtd-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({"project_id": "synthetic-project", "owner_id": OWNER}))

    def cli(self, *args, ok=True, config=None, script=SCRIPT, python=sys.executable, env=None, error_status=2):
        process = subprocess.run(
            [python, str(script), "--config", str(config or self.config), *args],
            text=True, capture_output=True, timeout=10, env=env,
        )
        if ok:
            self.assertEqual(process.returncode, 0, process.stderr)
            result = json.loads(process.stdout)
            self.assertEqual(set(result), {"project_id", "query"})
            self.assertEqual(result["project_id"], "synthetic-project")
            return result["query"]
        self.assertEqual(process.returncode, error_status, process.stderr)
        self.assertEqual(process.stdout, "")
        self.assertNotIn("Traceback", process.stderr)
        return process.stderr

    def request(self, operations, request_id=None):
        path = self.root / f"{uuid.uuid4()}.json"
        path.write_text(json.dumps({"request_id": request_id or str(uuid.uuid4()), "operations": operations}))
        return path

    def prepare(self, path, operations, ok=True, env=None):
        return self.cli("prepare", str(path), json.dumps(operations), ok=ok, env=env)


class RendererTests(RendererCase):
    def test_invalid_private_route_never_emits_sql(self):
        for content in (
            '{}', '[]', 'null', '{',
            '{"owner_id":"not-a-uuid","project_id":"synthetic-project"}',
            json.dumps({"owner_id": OWNER, "project_id": ""}),
            json.dumps({"owner_id": OWNER, "project_id": "bad project"}),
            json.dumps({"owner_id": OWNER, "project_id": 3}),
            json.dumps({"owner_id": OWNER, "project_id": "synthetic-project", "token": "PRIVATE"}),
            '{"owner_id":"' + OWNER + '","project_id":"one","project_id":"two"}',
            '{"owner_id":"' + OWNER + '","project_id":NaN}',
        ):
            with self.subTest(content=content):
                self.config.write_text(content)
                error = self.cli("get", str(uuid.uuid4()), ok=False)
                self.assertNotIn("PRIVATE", error)
        self.config.unlink()
        self.cli("get", str(uuid.uuid4()), ok=False)

    def test_invalid_requests_never_emit_sql(self):
        item_id = str(uuid.uuid4())
        create = {"op": "create", "id": item_id, "data": {"kind": "inbox", "title": "Capture"}}
        bad_operations = [
            None, {}, [], [create] * 21, [None],
            [{**create, "op": "import"}], [{**create, "id": "not-a-uuid"}],
            [{**create, "owner_id": OTHER_OWNER}],
            [{"op": "patch", "id": item_id, "expected_revision": 1, "patch": {}}],
        ]
        for revision in (None, 0, -1, True, 1.0, "1", 9223372036854775808):
            bad_operations.append([{"op": "complete", "id": item_id, "expected_revision": revision}])
        for data in (None, [], {}, {"kind": "action"}, {"title": "Capture"},
                     {"kind": "other", "title": "Capture"},
                     {"kind": "inbox", "title": " \n\t"},
                     {"kind": "inbox", "title": 7}):
            bad_operations.append([{**create, "data": data}])
        for key, value in (("source_record", {}), ("is_completed", True), ("completion_date", None),
                           ("notes", 3), ("duration_label", []), ("priority", True),
                           ("priority", -1), ("priority", 10), ("priority", 3.0),
                           ("duration_label", "@agent"), ("duration_label", " @Agent\n"),
                           *(("priority", value) for value in (2, 3, 4, 6, 7, 8))):
            bad_operations.append([{**create, "data": {**create["data"], key: value}}])
        for patch in ({"duration_label": "@agent"}, {"priority": 3}):
            bad_operations.append([{"op": "patch", "id": item_id, "expected_revision": 1, "patch": patch}])
        bad_operations += [[{"op": "delete_capture", "id": item_id}],
                           [{"op": "delete_capture", "id": item_id, "expected_revision": 0}],
                           [{"op": "delete_capture", "id": item_id, "expected_revision": 1, "project_id": item_id}]]
        for operations in bad_operations:
            with self.subTest(operations=operations):
                self.cli("apply", str(self.request(operations)), ok=False)
        for content in ('[]', '{}', 'null', '{',
                        '{"request_id":"' + str(uuid.uuid4()) + '","operations":[],"extra":1}',
                        '{"request_id":"' + str(uuid.uuid4()) + '","operations":[],"operations":[]}',
                        '{"request_id":"' + str(uuid.uuid4()) + '","operations":[NaN]}'):
            path = self.root / "bad.json"
            path.write_text(content)
            self.cli("apply", str(path), ok=False)
        self.cli("get", "invalid", ok=False)

    def test_deadlines_require_explicit_date_semantics(self):
        for value in (
            None,
            {"kind": "date_only", "date": "2026-12-31"},
            {"kind": "floating_datetime", "local": "2026-12-31T09:00:00"},
            {"kind": "floating_datetime", "local": "2026-12-31T09:00:00.5"},
            {"kind": "zoned_datetime", "local": "2026-12-31T09:00:00", "time_zone": "America/New_York"},
        ):
            with self.subTest(value=value):
                path = self.request([{"op": "create", "id": str(uuid.uuid4()),
                                      "data": {"kind": "action", "title": "Deadline", "due": value, "start": value}}])
                self.assertEqual(self.cli("apply", str(path)), self.cli("apply", str(path)))
        for value in ("2026-12-31", {}, {"kind": "date_only", "date": "2026-02-30"},
                      {"kind": "date_only", "date": "20261231"},
                      {"kind": "date_only", "date": "2026-12-31", "time_zone": "UTC"},
                      {"kind": "floating_datetime", "local": "2026-12-31T09:00:00Z"},
                      {"kind": "floating_datetime", "local": "2026-12-31"},
                      {"kind": "zoned_datetime", "local": "2026-12-31T09:00:00", "time_zone": "Imaginary/Place"},
                      {"kind": "zoned_datetime", "local": "2026-12-31T09:00:00"}):
            with self.subTest(value=value):
                self.cli("apply", str(self.request([{"op": "patch", "id": str(uuid.uuid4()),
                    "expected_revision": 1, "patch": {"due": value}}])), ok=False)

    def test_apply_renders_one_short_call_that_checks_the_payload_digest(self):
        request_id, item_id = str(uuid.uuid4()), str(uuid.uuid4())
        operations = [{"op": "delete", "id": item_id, "expected_revision": 3}]
        query = self.cli("apply", str(self.request(operations, request_id)))
        match = re.fullmatch(
            r"SELECT CASE WHEN sha256\(p\.payload\) = decode\('([0-9a-f]{64})', 'hex'\)\n"
            rf"    THEN public\.gtd_connector_apply_v1\('{OWNER}'::uuid, '{request_id}'::uuid, "
            r"convert_from\(p\.payload, 'UTF8'\)::jsonb\)\n"
            r"    ELSE to_jsonb\(\('payload digest mismatch; nothing was saved; sent payload sha256 ' "
            r"\|\| encode\(sha256\(p\.payload\), 'hex'\)\)::int\)\n"
            r"END AS result FROM \(SELECT decode\('([A-Za-z0-9+/=]+)', 'base64'\) AS payload\) AS p;\n", query)
        self.assertIsNotNone(match, query)
        payload = base64.b64decode(match.group(2))
        self.assertEqual(json.loads(payload), operations)
        self.assertEqual(match.group(1), hashlib.sha256(payload).hexdigest())
        self.assertLess(len(query), 1000)

    def test_delete_capture_keeps_its_name_in_the_request_file_and_sends_a_plain_delete(self):
        plain, capture = str(uuid.uuid4()), str(uuid.uuid4())
        operations = [{"op": "delete", "id": plain, "expected_revision": 1},
                      {"op": "delete_capture", "id": capture, "expected_revision": 2}]
        path = self.root / "request.json"
        query = self.prepare(path, operations)
        self.assertEqual(json.loads(path.read_text())["operations"], operations)
        self.assertEqual(self.cli("apply", str(path)), query)
        payload = base64.b64decode(re.search(r"decode\('([A-Za-z0-9+/=]+)', 'base64'\)", query).group(1))
        self.assertEqual(json.loads(payload), [operations[0], {**operations[1], "op": "delete"}])
        self.assertIn(f"sha256(p.payload) = decode('{hashlib.sha256(payload).hexdigest()}', 'hex')", query)
        self.assertIn("delete_capture refused; nothing was saved", query)
        self.assertNotIn("delete_capture refused", self.cli("apply", str(self.request(operations[:1]))))

    def test_read_source_renders_only_a_link_that_a_source_word_can_equal(self):
        link = "t3-thread://v2/env/thread:delegated-task:command%3Amcp%3Ax?a=1&b=$2,c;d=@e~f_g+h#i-j"
        self.assertIn(f"'{link}'::text", self.cli("read", "--source", link))
        self.assertIn("'" + "a" * 2000 + "'::text", self.cli("read", "--source", "a" * 2000))
        for bad in ("", "a" * 2001, "https://x.test/a b", "https://x.test/it's", "https://x.test/a\\b",
                    "https://x.test/(a)", "[x](https://x.test/a)", "<https://x.test/a>", "https://x.test/*a*",
                    "https://x.test/`a`", 'https://x.test/"a"', "https://x.test/é", "https://x.test/a\n",
                    *(f"https://x.test/a{mark}" for mark in ".,;:!?")):
            with self.subTest(bad=bad):
                error = self.cli("read", "--source", bad, ok=False)
                self.assertIn("the --source link must be 1 to 2000 characters", error)
                self.assertNotIn("x.test", error)

    def test_python_before_3_11_stops_with_the_rerun_command(self):
        for name in ("python3.10", "python3.9", "python3.8", "python3"):
            python = shutil.which(name)
            probe = python and subprocess.run(
                [python, "-c", "import sys; print((3, 6) <= sys.version_info < (3, 11), sys.version.split()[0])"],
                text=True, capture_output=True, timeout=10).stdout.split()
            if probe and probe[0] == "True":
                break
        else:
            self.skipTest("no Python 3.6 through 3.10 interpreter on PATH")
        error = self.cli("read", "--limit", "1", ok=False, python=python, error_status=1)
        self.assertTrue(error.startswith(f"gtd_sql: needs Python 3.11 or newer; Python {probe[1]} is running."),
                        error)
        self.assertIn("No SQL was sent.", error)
        self.assertIn(" ".join(shlex.quote(arg) for arg in (
            "uv", "run", "--no-project", "--python", ">=3.11", "python", str(SCRIPT),
            "--config", str(self.config), "read", "--limit", "1")), error)

    def test_python_before_3_11_guard_runs_without_an_old_interpreter(self):
        # The test above skips without Python 3.6 through 3.10 on PATH (#457). Python 3.9, the macOS python3,
        # reaches the guard only when it parses the module, and this interpreter reports a Python 3.10.
        ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 6))
        code = ("import runpy, sys; sys.version_info = (3, 10, 0, 'final', 0); sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
        process = subprocess.run(
            [sys.executable, "-c", code, str(SCRIPT), "--config", str(self.config), "read", "--limit", "1"],
            text=True, capture_output=True, timeout=10)
        self.assertEqual((process.returncode, process.stdout), (1, ""), process.stderr)
        self.assertTrue(process.stderr.startswith("gtd_sql: needs Python 3.11 or newer;"), process.stderr)
        self.assertIn("No SQL was sent.", process.stderr)
        self.assertIn(" ".join(shlex.quote(arg) for arg in (
            "uv", "run", "--no-project", "--python", ">=3.11", "python", str(SCRIPT),
            "--config", str(self.config), "read", "--limit", "1")), process.stderr)

    def test_cloud_contract_commands_pass_a_private_binding_copy(self):
        lines = [line for line in (PLUGIN / "references" / "gtd-cloud.md").read_text().splitlines()
                 if re.search(r"\bpython[0-9.]*\s+\S*gtd_sql\.py", line)]
        self.assertTrue(lines)
        for line in lines:
            with self.subTest(line=line):
                self.assertRegex(line, r"gtd_sql\.py\S*\s+(?:--config\s+<private-binding-copy\.json>\s+"
                                       r"(?:read|get|receipt|apply|prepare))\s")
        # A write is prepare and the SQL tool call; the contract no longer sends the agent to uuid (#703).
        self.assertTrue(any(" prepare <private-request-file.json> '" in line for line in lines))
        self.assertFalse(any(re.search(r"gtd_sql\.py\S*\s+uuid\b", line) for line in lines))

    def test_prepare_writes_a_new_request_with_new_uuids_and_prints_its_call(self):
        operations = [
            {"op": "create", "id": "new:project", "data": {"kind": "project", "title": "new:project"}},
            {"op": "create", "id": "new:action", "data": {"kind": "action", "title": "It's `done`"}},
            {"op": "link", "id": "new:action", "expected_revision": 1, "project_id": "new:project"},
        ]
        path = self.root / "request.json"
        query = self.prepare(path, operations)
        request = json.loads(path.read_text())
        self.assertEqual(set(request), {"request_id", "operations"})
        project, action = request["operations"][0]["id"], request["operations"][1]["id"]
        ids = [uuid.UUID(value) for value in (request["request_id"], project, action)]
        self.assertEqual(len(set(ids)), 3)
        self.assertTrue(all(value.version == 4 for value in ids))
        self.assertEqual(request["operations"], [
            {"op": "create", "id": project, "data": {"kind": "project", "title": "new:project"}},
            {"op": "create", "id": action, "data": {"kind": "action", "title": "It's `done`"}},
            {"op": "link", "id": action, "expected_revision": 1, "project_id": project},
        ])
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(query, self.cli("apply", str(path)))

    def test_prepare_with_the_same_file_reuses_its_uuids_only_for_the_same_operations(self):
        item = str(uuid.uuid4())
        operations = [{"op": "create", "id": "new:1", "data": {"kind": "inbox", "title": "Capture"}},
                      {"op": "delete", "id": item, "expected_revision": 2}]
        path = self.root / "request.json"
        query = self.prepare(path, operations)
        saved = path.read_bytes()
        self.assertEqual(self.prepare(path, operations), query)
        self.assertEqual(path.read_bytes(), saved)
        other = self.root / "other.json"
        self.prepare(other, operations)
        self.assertTrue(set(re.findall(r"[0-9a-f-]{36}", other.read_text())).isdisjoint(
            set(re.findall(r"[0-9a-f-]{36}", saved.decode())) - {item}))
        for changed in ([operations[0]], [operations[0], {**operations[1], "expected_revision": 3}],
                        [{**operations[0], "data": {"kind": "inbox", "title": "Other"}}, operations[1]],
                        [*operations, {"op": "create", "id": "new:2", "data": {"kind": "inbox", "title": "B"}}]):
            with self.subTest(changed=changed):
                error = self.prepare(path, changed, ok=False)
                self.assertIn("holds another request or other data; use a new request file", error)
                self.assertIn("no SQL was sent", error)
                self.assertEqual(path.read_bytes(), saved)
        binding = self.config.read_bytes()
        self.assertIn("use a new request file", self.prepare(self.config, operations, ok=False))
        self.assertEqual(self.config.read_bytes(), binding)

    def test_prepare_refuses_a_path_where_the_lead_hook_allows_no_write(self):
        # ADR 0007: a lead writes only a .json file outside every Git work tree and the GTD binding's folder.
        operations = [{"op": "create", "id": "new:1", "data": {"kind": "inbox", "title": "Capture"}}]
        home = self.root / "home"
        binding_folder, repository, worktree = home / ".config" / "cc-toolkit", self.root / "repo", self.root / "tree"
        for folder in (binding_folder, repository / ".git", repository / "sub", worktree):
            folder.mkdir(parents=True)
        (home / ".config" / "link").symlink_to(binding_folder)
        (worktree / ".git").write_text("gitdir: /elsewhere/.git/worktrees/tree\n")
        env = {**os.environ, "HOME": str(home)}
        for path, message in (
            (self.root / "request.txt", "must be a .json file outside the folder of the GTD binding"),
            (binding_folder / "request.json", "must be a .json file outside the folder of the GTD binding"),
            (home / ".config" / "link" / "request.json", "must be a .json file outside the folder of the GTD binding"),
            (repository / "sub" / "request.json", "must be outside every Git work tree"),
            (repository / "request.json", "must be outside every Git work tree"),
            (worktree / "request.json", "must be outside every Git work tree"),
        ):
            with self.subTest(path=path):
                self.assertIn(message, self.prepare(path, operations, ok=False, env=env))
                self.assertFalse(path.exists())
        self.prepare(home / "request.json", operations, env=env)

    def test_prepare_names_unknown_and_missing_data_fields_without_values(self):
        path = self.root / "request.json"
        for data, reason in (
            ({"kind": "inbox", "title": "Capture", "note": "PRIVATE"}, "unsupported data fields: note"),
            ({"titel": "PRIVATE", "note": "PRIVATE"},
             "unsupported data fields: note, titel; missing data fields: kind, title"),
            ({"kind": "action", "title": "Capture", "PRIVATE\ntext": 1}, "unsupported data fields: <redacted>"),
        ):
            with self.subTest(data=data):
                error = self.prepare(path, [{"op": "create", "id": "new:1", "data": data}], ok=False)
                self.assertEqual(error, f"gtd_sql: invalid input (ValueError): {reason}; no SQL was sent.\n")
                self.assertFalse(path.exists())

    def test_prepare_of_invalid_input_writes_no_file_and_prints_no_sql(self):
        create = {"op": "create", "id": "new:1", "data": {"kind": "inbox", "title": "Capture"}}
        path = self.root / "request.json"
        for operations, message in (
            ([{**create, "data": {**create["data"], "priority": "PRIVATE"}}], "(ValueError): priority must be"),
            ([{**create, "data": {**create["data"], "due": {"kind": "date_only", "day": "PRIVATE"}}}],
             "unsupported due fields: day; missing due fields: date"),
            ([{**create, "data": {**create["data"], "due": {"knd": "PRIVATE", "date": "2026-12-10"}}}],
             "unsupported due fields: knd; missing due fields: kind"),
            ([{"opp": "PRIVATE", "id": OWNER}], "unsupported operation fields: opp; missing operation fields: op"),
            ([{"op": "delete", "id": "PRIVATE" * 4 + "1234", "expected_revision": 1}], "id must be a UUID"),
            ([{"op": "PRIVATE"}], "unsupported operation"),
            ([{"op": "delete", "id": "new:PRIVATE\ntext", "expected_revision": 1}], "invalid id placeholder"),
            ([{"op": "delete_capture", "id": OWNER}], "(ValueError): missing operation fields: expected_revision"),
            ([{"op": "create", "data": {}}], "missing operation fields: id"),
            ([{"op": "link", "id": OWNER, "revision": 1}], "unsupported operation fields: revision; "
             "missing operation fields: expected_revision, project_id"),
            ([{**create, "id": str(uuid.uuid4())}], "each create needs its own new:<label> id"),
            ([{**create, "id": "new:"}], "each create needs its own new:<label> id"),
            ([{**create, "id": "new:a b"}], "each create needs its own new:<label> id"),
            ([{**create, "id": "new:" + "a" * 41}], "each create needs its own new:<label> id"),
            ([create, create], "each create needs its own new:<label> id"),
            ([{"op": "delete", "id": "new:PRIVATE", "expected_revision": 1}], "id placeholder names no create"),
            ([create, {"op": "link", "id": "new:1", "expected_revision": 1, "project_id": "new:2"}],
             "project_id placeholder names no create"),
            ([{**create, "data": {"kind": "inbox", "title": "Capture", "priority": 3}}], "(ValueError)"),
            ([], "(ValueError)"), ([None], "(ValueError)"), ({}, "(ValueError)"),
        ):
            with self.subTest(operations=operations):
                error = self.prepare(path, operations, ok=False)
                self.assertIn(message, error)
                self.assertNotIn("PRIVATE", error)
                self.assertFalse(path.exists())
        for text in ("{", "[NaN]", "null"):
            with self.subTest(text=text):
                self.cli("prepare", str(path), text, ok=False)
                self.assertFalse(path.exists())
        self.config.write_text(json.dumps({"project_id": "synthetic-project", "owner_id": OWNER, "token": "PRIVATE"}))
        self.assertNotIn("PRIVATE", self.prepare(path, [create], ok=False))
        self.assertFalse(path.exists())

    def test_uuid_makes_new_random_ids_without_a_binding(self):
        missing = self.root / "missing.json"
        for args, count in (((), 1), (("--count", "3"), 3), (("--count", "100"), 100)):
            with self.subTest(args=args):
                process = subprocess.run([sys.executable, str(SCRIPT), "--config", str(missing), "uuid", *args],
                                         text=True, capture_output=True, timeout=10)
                self.assertEqual(process.returncode, 0, process.stderr)
                result = json.loads(process.stdout)
                self.assertEqual(set(result), {"uuids"})
                ids = [uuid.UUID(value) for value in result["uuids"]]
                self.assertEqual(len(set(ids)), count)
                self.assertTrue(all(value.version == 4 and str(value) in result["uuids"] for value in ids))
        for count in ("0", "101", "-1"):
            with self.subTest(count=count):
                self.assertIn("no UUID was made", self.cli("uuid", "--count", count, ok=False))


class DatabaseCase(RendererCase):
    """One disposable PostgreSQL server for the module; one database for each test class."""
    overlays = ()
    psql_prefix = None

    @classmethod
    def start_server(cls):
        missing = [tool for tool in ("initdb", "pg_ctl", "psql") if not shutil.which(tool)]
        if missing and os.environ.get("GTD_TESTS_SKIP_POSTGRES") == "1":
            # unittest shows a skip reason only with -v, so stderr says it too.
            reason = ("GTD_TESTS_SKIP_POSTGRES=1 skips the SQL contract tests. Missing from PATH: "
                      f"{', '.join(missing)}.")
            print(reason, file=sys.stderr)
            raise unittest.SkipTest(reason)
        if missing:
            # A missing tool fails instead of skipping, because a skip prints OK and can pass as a local
            # test run (#665).
            raise RuntimeError(
                f"the SQL contract tests need PostgreSQL tools that are missing from PATH: {', '.join(missing)}. "
                "Install PostgreSQL and put its bin folder on PATH, or set GTD_TESTS_SKIP_POSTGRES=1 to skip the "
                "SQL contract tests."
            )
        cluster = tempfile.TemporaryDirectory(prefix="pg-")
        unittest.addModuleCleanup(cluster.cleanup)
        root = Path(cluster.name)
        data, socket = root / "db", root / "s"
        socket.mkdir(mode=0o700)
        cls.run_initdb(data)
        unittest.addModuleCleanup(cls.stop_server, data)
        # Each test module that uses the server stops it at its end, so the next module starts a new one.
        unittest.addModuleCleanup(setattr, DatabaseCase, "psql_prefix", None)
        # With no locale variable, PostgreSQL 17 on macOS stops at startup.
        subprocess.run(
            ["pg_ctl", "-D", str(data), "-l", str(root / "postgres.log"),
             "-o", f"-h '' -k {socket}", "-w", "start"],
            check=True, capture_output=True, text=True, timeout=30,
            env={**os.environ, "LC_ALL": "C"},
        )
        DatabaseCase.psql_prefix = ["psql", "-X", "-v", "ON_ERROR_STOP=1", "-h", str(socket),
                                    "-U", "gtd_test", "-A", "-t", "-q", "-d"]

    @staticmethod
    def run_initdb(data):
        """Make the cluster; name the sandbox when it denies initdb, as it denies shared memory.

        The check fails instead of skipping, because a skip prints OK and can pass as a local
        test run. Other initdb failures raise CalledProcessError.
        """
        try:
            subprocess.run(
                ["initdb", "-D", str(data), "-A", "trust", "-U", "gtd_test", "--no-locale", "--encoding=UTF8"],
                check=True, capture_output=True, text=True, timeout=30,
            )
        except subprocess.CalledProcessError as error:
            denied = [line.strip() for line in error.stderr.splitlines() + error.stdout.splitlines()
                      if "Operation not permitted" in line]
            if not denied:
                raise
            raise RuntimeError(
                f"a sandbox blocks initdb ({denied[0]}), and the SQL contract tests need it. Run the "
                "productivity-skills suite again outside the sandbox: python3 dev-skills/scripts/run_suite.py "
                "-- <suite command>, in Claude Code with dangerouslyDisableSandbox on the Bash call."
            ) from None

    @staticmethod
    def stop_server(data):
        if (data / "postmaster.pid").exists():
            subprocess.run(["pg_ctl", "-D", str(data), "-m", "immediate", "-w", "stop"],
                           check=True, capture_output=True, text=True, timeout=30)

    @staticmethod
    def psql(command, query, check=False):
        return subprocess.run(command, input=query, text=True, capture_output=True, check=check, timeout=30)

    @classmethod
    def create_database(cls, *scripts):
        """Create an empty database, run the SQL scripts in it, and return its psql command."""
        name = f"gtd_{uuid.uuid4().hex}"
        cls.psql([*cls.psql_prefix, "postgres"], f"CREATE DATABASE {name};", check=True)
        command = [*cls.psql_prefix, name]
        for script in scripts:
            process = cls.psql(command, script.read_text())
            if process.returncode:
                raise AssertionError(f"psql could not apply {script.name}:\n{process.stderr}")
        return command

    @classmethod
    def setUpClass(cls):
        if DatabaseCase.psql_prefix is None:
            cls.start_server()
        cls.psql_command = cls.create_database(SCHEMA, WRITE_FUNCTION, *cls.overlays)

    def setUp(self):
        super().setUp()
        self.sql("TRUNCATE public.gtd_links, public.gtd_items, public.gtd_requests;")

    def sql(self, query, ok=True, command=None):
        process = self.psql(command or self.psql_command, query)
        if ok:
            self.assertEqual(process.returncode, 0, process.stderr)
            lines = process.stdout.strip().splitlines()
            return json.loads(lines[-1]) if lines else None
        self.assertNotEqual(process.returncode, 0)
        return process.stderr

    def apply(self, operations, request_id=None, ok=True, config=None):
        return self.sql(self.cli("apply", str(self.request(operations, request_id)), config=config), ok=ok)

    def get(self, item_id):
        return self.sql(self.cli("get", item_id))


class SandboxCheckTests(unittest.TestCase):
    """The Claude Code sandbox denies the shared memory of initdb.

    Each SQL class then fails with an error that names the sandbox.
    """

    def start_server_with_failing_initdb(self, stderr):
        """Start the test server with a fake initdb that writes this stderr line and exits 1."""
        with tempfile.TemporaryDirectory(prefix="bin-") as folder:
            for tool, body in (("initdb", f"echo {shlex.quote(stderr)} >&2\nexit 1\n"),
                               ("pg_ctl", "exit 0\n"), ("psql", "exit 0\n")):
                path = Path(folder) / tool
                path.write_text("#!/bin/sh\n" + body)
                path.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": folder}):
                DatabaseCase.start_server()

    def test_initdb_that_a_sandbox_denies_raises_one_error_with_the_sandbox_and_the_fix(self):
        line = "FATAL:  could not create shared memory segment: Operation not permitted"
        with self.assertRaises(RuntimeError) as raised:
            self.start_server_with_failing_initdb(line)

        message = str(raised.exception)
        self.assertTrue(message.startswith(f"a sandbox blocks initdb ({line}), and the SQL "
                                           "contract tests need it."), message)
        self.assertIn("outside the sandbox: python3 dev-skills/scripts/run_suite.py --", message)

    def test_other_initdb_failure_raises_as_before(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.start_server_with_failing_initdb("initdb: error: directory exists but is not empty")


class MissingToolTests(unittest.TestCase):
    """A missing PostgreSQL tool fails the SQL classes; GTD_TESTS_SKIP_POSTGRES=1 skips them (#665)."""

    def start_server_with_only_psql(self, skip_value=None):
        """Start the test server with psql as the only PostgreSQL tool on PATH.

        skip_value is the value of GTD_TESTS_SKIP_POSTGRES, or None to leave it unset. Return the
        SkipTest instead of raising it, because a raised SkipTest skips this test, and a skip prints OK.
        """
        with tempfile.TemporaryDirectory(prefix="bin-") as folder:
            path = Path(folder) / "psql"
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": folder}):
                os.environ.pop("GTD_TESTS_SKIP_POSTGRES", None)
                if skip_value is not None:
                    os.environ["GTD_TESTS_SKIP_POSTGRES"] = skip_value
                try:
                    DatabaseCase.start_server()
                except unittest.SkipTest as skipped:
                    return skipped
        self.fail("start_server neither failed nor skipped")

    def test_missing_tool_fails_and_names_the_tools_and_the_skip_variable(self):
        for skip_value in (None, "0", "true"):
            with self.subTest(skip_value=skip_value):
                with self.assertRaises(RuntimeError) as raised:
                    self.start_server_with_only_psql(skip_value)
                message = str(raised.exception)
                self.assertTrue(message.startswith("the SQL contract tests need PostgreSQL tools that are missing "
                                                   "from PATH: initdb, pg_ctl."), message)
                self.assertIn("set GTD_TESTS_SKIP_POSTGRES=1", message)

    def test_skip_variable_skips_and_says_so_on_stderr(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            skipped = self.start_server_with_only_psql("1")
        reason = "GTD_TESTS_SKIP_POSTGRES=1 skips the SQL contract tests. Missing from PATH: initdb, pg_ctl."
        self.assertEqual(str(skipped), reason)
        self.assertEqual(stderr.getvalue(), reason + "\n")


class ContractTests:
    """Contract tests that do not depend on the optional migration records. Each database shape runs them."""

    def test_item_check_rejects_missing_or_invalid_title_and_kind(self):
        insert = "INSERT INTO public.gtd_items (id, owner_id, data) VALUES ('{}', '{}', '{}');"
        for data in ({"kind": "inbox"}, {"title": "No kind"}, {"kind": "inbox", "title": " "},
                     {"kind": "other", "title": "Unknown kind"}, []):
            with self.subTest(data=data):
                error = self.sql(insert.format(uuid.uuid4(), OWNER, json.dumps(data)), ok=False)
                self.assertIn("gtd_items_data_check", error)
        self.sql(insert.format(uuid.uuid4(), OWNER, json.dumps({"kind": "inbox", "title": "Valid"})))
        self.assertEqual(self.sql(self.cli("read"))["returned_count"], 1)

    def test_create_keeps_hostile_text_and_server_defaults(self):
        item_id = str(uuid.uuid4())
        title = "O'Brien'); DROP TABLE public.gtd_items; --\n雪 ☃"
        receipt = self.apply([{"op": "create", "id": item_id, "data": {"kind": "inbox", "title": title}}])
        self.assertEqual(receipt["status"], "committed")
        self.assertEqual(receipt["owner_id"], OWNER)
        self.assertEqual(receipt["result_count"], 1)
        self.assertEqual(receipt["results"], [{"op": "create", "id": item_id, "revision": 1}])
        item = self.get(item_id)["item"]
        self.assertEqual(item["data"], {"kind": "inbox", "title": title, "is_completed": False,
                                      "completion_date": None, "due": None, "notes": None,
                                      "priority": 5, "duration_label": None})
        self.assertEqual(item["revision"], 1)

    def test_exact_replay_returns_original_receipt_after_later_edits(self):
        item_id, request_id = str(uuid.uuid4()), str(uuid.uuid4())
        operations = [{"op": "create", "id": item_id, "data": {"kind": "action", "title": "Original"}}]
        receipt = self.apply(operations, request_id)
        self.assertEqual(self.apply(operations, request_id), receipt)
        self.assertEqual(self.apply([{"data": {"title": "Original", "kind": "action"},
                                     "id": item_id, "op": "create"}], request_id), receipt)
        edited = self.apply([{"op": "patch", "id": item_id, "expected_revision": 1,
                              "patch": {"title": "Later title", "priority": 0}}])
        self.assertEqual(edited["results"][0]["revision"], 2)
        self.assertEqual(self.apply(operations, request_id), receipt)
        self.assertEqual(self.sql(self.cli("receipt", request_id)), receipt)
        operations[0]["data"]["title"] = "Changed payload"
        self.assertIn("request payload mismatch", self.apply(operations, request_id, ok=False))
        item = self.get(item_id)["item"]
        self.assertEqual(item["data"]["title"], "Later title")
        self.assertEqual(item["data"]["priority"], 0)
        self.assertEqual(item["revision"], 2)

    def test_inventory_pages_are_complete_owned_and_invalidated_by_new_requests(self):
        ids = [f"10000000-0000-4000-8000-{number:012d}" for number in range(1, 8)]
        self.apply([{"op": "create", "id": item_id,
                     "data": {"kind": "action" if index % 2 else "inbox", "title": "Repeated title"}}
                    for index, item_id in enumerate(ids)])
        self.apply([{"op": "complete", "id": ids[-1], "expected_revision": 1},
                    {"op": "delete", "id": ids[-2], "expected_revision": 1}])
        self.sql(f"""INSERT INTO public.gtd_items (id,owner_id,data)
            VALUES ('20000000-0000-4000-8000-000000000001','{OTHER_OWNER}',
                    '{{"kind":"action","title":"Other owner"}}');
            INSERT INTO public.gtd_requests (owner_id,request_id,operations)
            VALUES ('{OTHER_OWNER}','20000000-0000-4000-8000-000000000002','[]');""")
        first = self.sql(self.cli("read", "--limit", "2"))
        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["owner_id"], OWNER)
        self.assertEqual(first["request_count"], 2)
        self.assertEqual(first["returned_count"], 2)
        self.assertTrue(first["has_more"])
        self.assertEqual(first["next_after"], ids[1])
        seen = [row["id"] for row in first["rows"]]
        page = first
        while page["has_more"]:
            page = self.sql(self.cli("read", "--limit", "2", "--after", page["next_after"],
                                    "--request-count", "2"))
            self.assertEqual(page["status"], "ok")
            self.assertEqual(page["returned_count"], len(page["rows"]))
            seen.extend(row["id"] for row in page["rows"])
        self.assertEqual(seen, ids[:5])
        self.assertIsNone(page["next_after"])
        self.assertEqual(self.sql(self.cli("read", "--limit", "1", "--request-count", "2"))["status"], "ok")
        actions = self.sql(self.cli("read", "--kind", "action"))
        self.assertEqual([row["id"] for row in actions["rows"]], [ids[1], ids[3]])
        self.assertEqual(self.get("20000000-0000-4000-8000-000000000001")["status"], "missing")
        self.assertEqual(self.get(ids[-1])["status"], "ok")
        self.assertEqual(self.get(ids[-2])["status"], "ok")
        self.apply([{"op": "patch", "id": ids[0], "expected_revision": 1, "patch": {"title": "Changed"}}])
        changed = self.sql(self.cli("read", "--after", ids[1], "--request-count", "2"))
        self.assertEqual(changed["status"], "inventory_changed")
        self.assertEqual(changed["request_count"], 3)
        self.assertEqual(changed["rows"], [])

    def test_write_function_rejects_payloads_that_bypass_renderer_validation(self):
        item_id = str(uuid.uuid4())
        valid = {"op": "create", "id": item_id, "data": {"kind": "inbox", "title": "Capture"}}
        invalid = [None, {}, [], [valid] * 21, [None],
                   [{**valid, "extra": "forbidden"}], [{**valid, "op": "import"}],
                   [{**valid, "data": {**valid["data"], "is_completed": True}}],
                   [{**valid, "data": {**valid["data"], "source_record": {}}}],
                   [{**valid, "data": {**valid["data"], "priority": True}}],
                   [{**valid, "data": {**valid["data"], "title": "\n\t "}}],
                   [{**valid, "data": {"title": "Missing kind"}}],
                   [{**valid, "data": {**valid["data"], "due": "2026-12-31"}}]]
        # psql prints ERROR: for each failure. The new checks must fail with their own message.
        legacy = "duration_label must not be the legacy @agent label"
        priority = "priority must be 0 (None), 1 (High), 5 (Medium), or 9 (Low)"
        invalid = [(payload, "ERROR:") for payload in invalid] + [
            ([{**valid, "data": {**valid["data"], "duration_label": "@agent"}}], legacy),
            ([{**valid, "data": {**valid["data"], "duration_label": " @Agent\n"}}], legacy),
            ([{**valid, "data": {**valid["data"], "priority": 3}}], priority),
            ([{"op": "patch", "id": item_id, "expected_revision": 1, "patch": {"duration_label": "@agent"}}], legacy),
        ]
        for payload, error in invalid:
            with self.subTest(payload=payload):
                self.sql("TRUNCATE public.gtd_items, public.gtd_links, public.gtd_requests;")
                request_id = str(uuid.uuid4())
                query = (f"SELECT public.gtd_connector_apply_v1('{OWNER}'::uuid, '{request_id}'::uuid, "
                         f"$payload${json.dumps(payload)}$payload$::jsonb) AS result;")
                self.assertIn(error, self.sql(query, ok=False))
                self.assertEqual(self.sql(self.cli("receipt", request_id))["status"], "missing")
                self.assertEqual(self.get(item_id)["status"], "missing")

    def test_writes_accept_planning_priorities_and_leave_legacy_stored_values_readable(self):
        ids = [str(uuid.uuid4()) for _ in range(4)]
        values = [(0, "@quick"), (1, "@1pomo"), (5, "@2pomo"), (9, None)]
        self.apply([{"op": "create", "id": item_id, "data": {
            "kind": "action", "title": "Step", "priority": priority, "duration_label": label}}
                    for item_id, (priority, label) in zip(ids, values)])
        self.assertEqual([(data["priority"], data["duration_label"]) for data in
                          (self.get(item_id)["item"]["data"] for item_id in ids)], values)
        legacy = str(uuid.uuid4())
        self.sql(f"""INSERT INTO public.gtd_items (id, owner_id, data) VALUES ('{legacy}', '{OWNER}',
            '{{"kind":"action","title":"Legacy","priority":3,"duration_label":"@agent"}}');""")
        self.apply([{"op": "patch", "id": legacy, "expected_revision": 1, "patch": {"title": "Renamed"}}])
        self.assertEqual(self.get(legacy)["item"]["data"],
                         {"kind": "action", "title": "Renamed", "priority": 3, "duration_label": "@agent"})

    def test_stale_second_operation_rolls_back_the_batch_and_request(self):
        item_id, new_id, request_id = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        self.apply([{"op": "create", "id": item_id, "data": {"kind": "action", "title": "Step"}}])
        before = self.get(item_id)["item"]
        self.assertIn("revision conflict", self.apply([
            {"op": "create", "id": new_id, "data": {"kind": "inbox", "title": "Must roll back"}},
            {"op": "complete", "id": item_id, "expected_revision": 2},
        ], request_id, ok=False))
        self.assertEqual(self.get(new_id)["status"], "missing")
        self.assertEqual(self.get(item_id)["item"], before)
        self.assertEqual(self.sql(self.cli("receipt", request_id))["status"], "missing")
        self.assertEqual(self.sql(self.cli("read"))["request_count"], 1)

    def test_owner_kind_and_live_endpoint_guards_leave_state_unchanged(self):
        ids = {kind: str(uuid.uuid4()) for kind in ("action", "project", "inbox", "deleted", "foreign")}
        self.apply([{"op": "create", "id": ids[kind], "data": {
            "kind": "project" if kind == "deleted" else kind, "title": kind}}
                    for kind in ("action", "project", "inbox", "deleted")])
        self.apply([{"op": "delete", "id": ids["deleted"], "expected_revision": 1}])
        other_config = self.root / "other.json"
        other_config.write_text(json.dumps({"project_id": "synthetic-project", "owner_id": OTHER_OWNER}))
        self.apply([{"op": "create", "id": ids["foreign"], "data": {"kind": "project", "title": "Foreign"}}],
                   config=other_config)
        before = self.get(ids["action"])["item"]
        invalid = [
            {"op": "complete", "id": ids["foreign"], "expected_revision": 1},
            {"op": "patch", "id": ids["action"], "expected_revision": 1, "patch": {"kind": "project"}},
            {"op": "patch", "id": ids["project"], "expected_revision": 1, "patch": {"kind": "action"}},
        ]
        for target in ("action", "inbox", "deleted", "foreign"):
            invalid.append({"op": "link", "id": ids["action"], "expected_revision": 1, "project_id": ids[target]})
        invalid.extend([
            {"op": "link", "id": ids["inbox"], "expected_revision": 1, "project_id": ids["project"]},
            {"op": "link", "id": ids["deleted"], "expected_revision": 2, "project_id": ids["project"]},
        ])
        for operation in invalid:
            with self.subTest(operation=operation):
                self.apply([operation], ok=False)
                self.assertEqual(self.get(ids["action"])["item"], before)
                self.assertEqual(self.get(ids["action"])["links"], [])
        self.assertEqual(self.sql(self.cli("read"))["request_count"], 2)
        self.apply([{"op": "unlink", "id": ids["action"], "expected_revision": 1, "project_id": ids["project"]},
                    {"op": "complete", "id": ids["project"], "expected_revision": 1},
                    {"op": "link", "id": ids["action"], "expected_revision": 2, "project_id": ids["project"]}])
        self.assertTrue(self.get(ids["action"])["links"][0]["project_is_completed"])

    def test_delete_capture_deletes_only_a_live_pending_inbox_item_at_its_revision(self):
        ids = {name: str(uuid.uuid4()) for name in ("pending", "other", "completed", "action")}
        self.apply([{"op": "create", "id": ids[name], "data": {
            "kind": "action" if name == "action" else "inbox", "title": name}} for name in ids])
        self.apply([{"op": "complete", "id": ids["completed"], "expected_revision": 1}])
        # The schema allows other is_completed values, so the check cannot tell whether such an item is open.
        for name, value in (("text", ', "is_completed": "true"'), ("null", ', "is_completed": null'), ("unset", "")):
            ids[name] = str(uuid.uuid4())
            self.sql(f"""INSERT INTO public.gtd_items (id, owner_id, data) VALUES ('{ids[name]}', '{OWNER}',
                '{{"kind": "inbox", "title": "{name}"{value}}}');""")

        def refused(operations, names):
            before = {name: self.get(item_id)["item"] for name, item_id in ids.items()}
            request_id = str(uuid.uuid4())
            error = self.apply(operations, request_id, ok=False)
            self.assertIn("delete_capture refused; nothing was saved; not a live pending inbox item at the "
                          "expected revision: " + ", ".join(ids[name] for name in names), error)
            self.assertEqual({name: self.get(item_id)["item"] for name, item_id in ids.items()}, before)
            self.assertEqual(self.sql(self.cli("receipt", request_id))["status"], "missing")

        # The completed capture is at revision 2, so a fresh revision does not pass the check.
        refused([{"op": "delete_capture", "id": ids["completed"], "expected_revision": 2}], ["completed"])
        refused([{"op": "delete_capture", "id": ids["action"], "expected_revision": 1}], ["action"])
        refused([{"op": "delete_capture", "id": ids["pending"], "expected_revision": 2}], ["pending"])
        unclear = ["text", "null", "unset"]
        refused([{"op": "delete_capture", "id": ids[name], "expected_revision": 1} for name in unclear], unclear)
        refused([{"op": "delete_capture", "id": ids["pending"], "expected_revision": 1},
                 {"op": "delete_capture", "id": ids["completed"], "expected_revision": 2},
                 {"op": "delete_capture", "id": ids["action"], "expected_revision": 1}], ["completed", "action"])
        refused([{"op": "patch", "id": ids["pending"], "expected_revision": 1, "patch": {"kind": "action"}},
                 {"op": "delete_capture", "id": ids["pending"], "expected_revision": 2}], ["pending"])

        request_id = str(uuid.uuid4())
        operations = [{"op": "create", "id": str(uuid.uuid4()), "data": {"kind": "inbox", "title": "New"}},
                      {"op": "delete_capture", "id": ids["pending"], "expected_revision": 1},
                      {"op": "delete_capture", "id": ids["other"], "expected_revision": 1}]
        receipt = self.apply(operations, request_id)
        self.assertEqual(receipt["results"][1:], [{"op": "delete", "id": ids["pending"], "revision": 2},
                                                  {"op": "delete", "id": ids["other"], "revision": 2}])
        self.assertIsNotNone(self.get(ids["pending"])["item"]["deleted_at"])
        # An exact replay returns the receipt, although the deleted item no longer passes the check.
        self.assertEqual(self.apply(operations, request_id), receipt)
        refused([{"op": "delete_capture", "id": ids["pending"], "expected_revision": 2}], ["pending"])
        # A plain delete keeps its behavior: it deletes a completed inbox item and an action.
        plain = self.apply([{"op": "delete", "id": ids["completed"], "expected_revision": 2},
                            {"op": "delete", "id": ids["action"], "expected_revision": 1}])
        self.assertEqual(plain["results"], [{"op": "delete", "id": ids["completed"], "revision": 3},
                                            {"op": "delete", "id": ids["action"], "revision": 2}])
        self.assertIsNotNone(self.get(ids["completed"])["item"]["deleted_at"])

    def while_locked(self, fixture_statement, queries):
        """Release a fixture lock only after every independent session waits on it."""
        blocker = subprocess.Popen(self.psql_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        try:
            blocker.stdin.write(f"BEGIN; {fixture_statement}; SELECT 'ready';\n")
            blocker.stdin.flush()
            self.assertTrue(select.select([blocker.stdout], [], [], 5)[0], "fixture lock timed out")
            self.assertEqual(blocker.stdout.readline().strip(), "ready")
            names = [f"gtd-race-{uuid.uuid4()}" for _ in queries]
            with ThreadPoolExecutor(max_workers=len(queries)) as executor:
                jobs = [executor.submit(subprocess.run, self.psql_command, input=query,
                                        text=True, capture_output=True, timeout=15,
                                        env={**os.environ, "PGAPPNAME": name})
                        for query, name in zip(queries, names)]
                try:
                    deadline = time.monotonic() + 5
                    names_sql = ",".join(f"'{name}'" for name in names)
                    while time.monotonic() < deadline:
                        waiting = self.sql(f"""SELECT to_jsonb(count(*)) FROM pg_stat_activity
                            WHERE application_name IN ({names_sql}) AND wait_event_type = 'Lock';""")
                        if waiting == len(queries):
                            break
                        time.sleep(0.02)
                    else:
                        self.fail("concurrent sessions did not reach the held lock")
                finally:
                    blocker.stdin.write("COMMIT;\n\\q\n")
                    blocker.stdin.flush()
                    blocker.communicate(timeout=5)
                return [job.result(timeout=20) for job in jobs]
        finally:
            if blocker.poll() is None:
                blocker.kill()
            blocker.communicate(timeout=5)

    def test_concurrent_requests_commit_once_and_revisions_have_one_winner(self):
        for exact_retry in (True, False):
            with self.subTest(exact_retry=exact_retry):
                item_id = str(uuid.uuid4())
                self.apply([{"op": "create", "id": item_id, "data": {"kind": "action", "title": "Concurrent"}}])
                request_id = str(uuid.uuid4())
                operation = {"op": "complete", "id": item_id, "expected_revision": 1}
                queries = [self.cli("apply", str(self.request([operation], request_id))),
                           self.cli("apply", str(self.request([operation], request_id if exact_retry else None)))]
                results = self.while_locked(
                    f"DO $lock$ BEGIN PERFORM id FROM public.gtd_items WHERE id='{item_id}' FOR UPDATE; END $lock$",
                    queries,
                )
                success = [json.loads(result.stdout.strip()) for result in results if result.returncode == 0]
                failure = [result.stderr for result in results if result.returncode != 0]
                if exact_retry:
                    self.assertEqual(len(success), 2, failure)
                    self.assertEqual(success[0], success[1])
                else:
                    self.assertEqual(len(success), 1, failure)
                    self.assertEqual(len(failure), 1)
                    self.assertIn("revision conflict", failure[0])
                self.assertEqual(self.get(item_id)["item"]["revision"], 2)

    def test_link_waits_for_concurrent_project_tombstone(self):
        action_id, project_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.apply([{"op": "create", "id": action_id, "data": {"kind": "action", "title": "Step"}},
                    {"op": "create", "id": project_id, "data": {"kind": "project", "title": "Outcome"}}])
        request_id = str(uuid.uuid4())
        query = self.cli("apply", str(self.request([
            {"op": "link", "id": action_id, "expected_revision": 1, "project_id": project_id}
        ], request_id)))
        result = self.while_locked(
            f"UPDATE public.gtd_items SET deleted_at=clock_timestamp() WHERE id='{project_id}'", [query]
        )[0]
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("owned live project missing", result.stderr)
        self.assertEqual(self.get(action_id)["item"]["revision"], 1)
        self.assertEqual(self.get(action_id)["links"], [])
        self.assertEqual(self.sql(self.cli("receipt", request_id))["status"], "missing")

    def test_new_deadlines_round_trip_without_converting_or_merging_imported_parts(self):
        item_id = str(uuid.uuid4())
        self.sql(f"""INSERT INTO public.gtd_items (id,owner_id,data)
            VALUES ('{item_id}','{OWNER}',
             '{{"kind":"action","title":"Deadline","due":{{"raw_components":{{"year":2026}}}},
                "start":{{"raw_components":{{"month":11}}}},"priority":0,"duration_label":null}}');""")
        for revision, value in enumerate((
            {"kind": "date_only", "date": "2026-12-31"},
            {"kind": "floating_datetime", "local": "2026-12-31T09:00:00"},
            {"kind": "zoned_datetime", "local": "2026-12-31T09:00:00", "time_zone": "America/New_York"},
            None,
        ), 1):
            self.apply([{"op": "patch", "id": item_id, "expected_revision": revision, "patch": {"due": value}}])
            data = self.get(item_id)["item"]["data"]
            self.assertEqual(data["due"], value)
            self.assertEqual(data["start"], {"raw_components": {"month": 11}})
            self.assertEqual(data["priority"], 0)
            self.assertIsNone(data["duration_label"])


class ShippedSchemaTests(ContractTests, DatabaseCase):
    """The shipped schema alone, without the optional migration records."""
    TABLES = ("gtd_items", "gtd_links", "gtd_requests")

    def test_second_apply_succeeds_and_keeps_rows(self):
        command = self.create_database(SCHEMA)
        self.sql(f"""INSERT INTO public.gtd_items (id, owner_id, data)
            VALUES ('{uuid.uuid4()}', '{OWNER}', '{{"kind":"inbox","title":"Kept"}}');""", command=command)
        self.sql(SCHEMA.read_text(), command=command)
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_items;", command=command), 1)

    def test_prepared_create_and_link_commits_and_its_retry_returns_the_receipt(self):
        path = self.root / "request.json"
        operations = [
            {"op": "create", "id": "new:project", "data": {"kind": "project", "title": "Trip"}},
            {"op": "create", "id": "new:action", "data": {"kind": "action", "title": "Book"}},
            {"op": "link", "id": "new:action", "expected_revision": 1, "project_id": "new:project"},
        ]
        receipt = self.sql(self.prepare(path, operations))
        request = json.loads(path.read_text())
        project, action = (operation["id"] for operation in request["operations"][:2])
        self.assertEqual((receipt["status"], receipt["request_id"]), ("committed", request["request_id"]))
        self.assertEqual([(result["op"], result["id"]) for result in receipt["results"]],
                         [("create", project), ("create", action), ("link", action)])
        self.assertEqual([link["project_id"] for link in self.get(action)["links"]], [project])
        self.assertEqual(self.sql(self.prepare(path, operations)), receipt)
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_items;"), 2)

    def test_apply_revokes_table_privileges_of_anon_and_authenticated(self):
        command = self.create_database(SCHEMA)
        tables = ", ".join(f"public.{table}" for table in self.TABLES)
        privileges = """SELECT jsonb_object_agg(r.name || ' ' || t.name, has_table_privilege(
                r.name, 'public.' || t.name, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
            FROM unnest(ARRAY['anon', 'authenticated']) AS r (name)
            CROSS JOIN unnest(ARRAY['gtd_items', 'gtd_links', 'gtd_requests']) AS t (name);"""
        pairs = [f"{role} {table}" for role in ("anon", "authenticated") for table in self.TABLES]
        self.sql(f"""DO $roles$ DECLARE v_role text; BEGIN
                FOREACH v_role IN ARRAY ARRAY['anon', 'authenticated'] LOOP
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
                        EXECUTE format('CREATE ROLE %I', v_role);
                    END IF;
                END LOOP;
            END $roles$;
            GRANT ALL ON TABLE {tables} TO anon, authenticated;""", command=command)
        self.assertEqual(self.sql(privileges, command=command), dict.fromkeys(pairs, True))
        self.sql(SCHEMA.read_text(), command=command)
        self.assertEqual(self.sql(privileges, command=command), dict.fromkeys(pairs, False))

    def test_write_call_without_the_write_function_fails_and_saves_nothing(self):
        command = self.create_database(SCHEMA)
        query = self.cli("apply", str(self.request([{"op": "create", "id": str(uuid.uuid4()),
                                                      "data": {"kind": "inbox", "title": "Capture"}}])))
        self.assertIn("function public.gtd_connector_apply_v1(uuid, uuid, jsonb) does not exist",
                      self.sql(query, ok=False, command=command))
        self.assertEqual(self.sql("""SELECT jsonb_build_array((SELECT count(*) FROM public.gtd_items),
            (SELECT count(*) FROM public.gtd_requests));""", command=command), [0, 0])

    def test_read_source_returns_the_open_items_whose_source_line_holds_the_link(self):
        link = "https://github.com/o/r/issues/78"
        forms = {
            "inbox": [f"Source: {link}\nContext: one", f"Context first\nSource: [issue 78]({link})",
                      f"  Source: <{link}>\r\nContext: CRLF", f"Source:{link}."],
            "action": [f"Source: **{link}**", f"\tSource: `{link}`; and more"],
            "project": [f"Source: https://example.test/a, {link}"],
        }
        misses = [f"Source: {link}5", f"Source: {link}#issuecomment-1", f"Source: {link}/files",
                  f"Context: {link}", f"source: {link}", f"Source: x{link}", None]
        ids = iter(f"30000000-0000-4000-8000-{number:012d}" for number in range(1, 100))
        matches, operations = {}, []
        for kind, notes_list in forms.items():
            for notes in notes_list:
                item_id = next(ids)
                matches[item_id] = kind
                operations.append({"op": "create", "id": item_id,
                                   "data": {"kind": kind, "title": "Match", "notes": notes}})
        for notes in misses:
            operations.append({"op": "create", "id": next(ids),
                               "data": {"kind": "action", "title": "Miss", "notes": notes}})
        done, deleted = next(ids), next(ids)
        for item_id in (done, deleted):
            operations.append({"op": "create", "id": item_id,
                               "data": {"kind": "action", "title": "Closed", "notes": f"Source: {link}"}})
        self.apply(operations)
        self.apply([{"op": "complete", "id": done, "expected_revision": 1},
                    {"op": "delete", "id": deleted, "expected_revision": 1}])
        self.sql(f"""INSERT INTO public.gtd_items (id, owner_id, data) VALUES ('{next(ids)}', '{OTHER_OWNER}',
            '{{"kind":"inbox","title":"Other owner","notes":"Source: {link}"}}');""")
        result = self.sql(self.cli("read", "--source", link))
        self.assertEqual((result["status"], result["source"], result["has_more"]), ("ok", link, False))
        self.assertEqual([row["id"] for row in result["rows"]], sorted(matches))
        actions = self.sql(self.cli("read", "--source", link, "--kind", "action"))
        self.assertEqual((actions["kind"], actions["source"]), ("action", link))
        self.assertEqual([row["id"] for row in actions["rows"]],
                         [item_id for item_id, kind in sorted(matches.items()) if kind == "action"])
        page, seen = {"has_more": True, "next_after": None}, []
        while page["has_more"]:
            after = () if page["next_after"] is None else ("--after", page["next_after"])
            page = self.sql(self.cli("read", "--source", link, "--limit", "3", "--request-count", "2", *after))
            self.assertEqual((page["status"], page["source"]), ("ok", link))
            seen.extend(row["id"] for row in page["rows"])
        self.assertEqual(seen, sorted(matches))
        self.assertIsNone(self.sql(self.cli("read", "--limit", "1"))["source"])

    def test_write_call_with_a_changed_payload_or_digest_saves_nothing(self):
        item_id = str(uuid.uuid4())
        notes = "Source: https://example.test/pull/1\nProposed project: keep each character of this line"
        path = self.request([{"op": "create", "id": item_id,
                              "data": {"kind": "inbox", "title": "Capture", "notes": notes}}])
        query = self.cli("apply", str(path))
        request_id = json.loads(path.read_text())["request_id"]
        payload = re.search(r"decode\('([A-Za-z0-9+/=]+)', 'base64'\)", query).group(1)
        raw = base64.b64decode(payload)
        group = -(-raw.index(b"keep each") // 3)
        shorter = payload[:4 * group] + payload[4 * group + 4:]
        # A dropped whole group inside the notes leaves valid JSON, so only the digest can stop the write.
        self.assertEqual(len(json.loads(base64.b64decode(shorter))[0]["data"]["notes"]), len(notes) - 3)

        def saves_nothing(sent):
            self.assertIn("payload digest mismatch; nothing was saved", self.sql(sent, ok=False))
            self.assertEqual(self.sql(self.cli("receipt", request_id))["status"], "missing")
            self.assertEqual(self.get(item_id)["status"], "missing")

        saves_nothing(query.replace(payload, shorter))
        digest = re.search(r"decode\('([0-9a-f]{64})', 'hex'\)", query).group(1)
        saves_nothing(query.replace(digest, ("1" if digest[0] == "0" else "0") + digest[1:]))
        self.assertEqual(self.sql(query)["status"], "committed")
        self.assertEqual(self.get(item_id)["item"]["data"]["notes"], notes)

    def test_write_function_applies_twice_and_no_data_api_role_can_execute_it(self):
        command = self.create_database(SCHEMA)
        # Supabase grants EXECUTE on each new function in public to its Data API roles.
        self.sql(CREATE_API_ROLES + """
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO """ + ", ".join(API_ROLES) + """;
            CREATE FUNCTION public.gtd_probe() RETURNS integer LANGUAGE sql AS 'SELECT 1';""", command=command)
        execute = ("SELECT jsonb_object_agg(r.name, has_function_privilege(r.name, {!r}, 'EXECUTE')) "
                   f"FROM unnest({API_ROLE_ARRAY}) AS r (name);")
        self.assertEqual(self.sql(execute.format("public.gtd_probe()"), command=command),
                         dict.fromkeys(API_ROLES, True))
        for _ in range(2):
            self.sql(WRITE_FUNCTION.read_text(), command=command)
            self.assertEqual(self.sql(execute.format("public.gtd_connector_apply_v1(uuid, uuid, jsonb)"),
                                      command=command), dict.fromkeys(API_ROLES, False))
        item_id = str(uuid.uuid4())
        receipt = self.sql(self.cli("apply", str(self.request([{"op": "create", "id": item_id, "data": {
            "kind": "inbox", "title": "Kept"}}]))), command=command)
        self.assertEqual(receipt["results"], [{"op": "create", "id": item_id, "revision": 1}])

    def test_each_table_has_row_level_security_and_no_policy(self):
        state = self.sql("""SELECT jsonb_build_object(
            'secured', (SELECT jsonb_object_agg(relname, relrowsecurity) FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'),
            'policies', (SELECT count(*) FROM pg_policies WHERE schemaname = 'public'));""")
        self.assertEqual(state, {"secured": dict.fromkeys(self.TABLES, True), "policies": 0})

    def test_create_read_link_complete_delete_restore_without_source_columns(self):
        action_id, project_id = str(uuid.uuid4()), str(uuid.uuid4())
        receipt = self.apply([
            {"op": "create", "id": action_id, "data": {"kind": "action", "title": "Step"}},
            {"op": "create", "id": project_id, "data": {"kind": "project", "title": "Outcome"}},
        ])
        self.assertEqual(receipt["status"], "committed")
        page = self.sql(self.cli("read"))
        self.assertEqual(page["status"], "ok")
        self.assertEqual({row["id"] for row in page["rows"]}, {action_id, project_id})
        self.assertEqual(set(page["rows"][0]),
                         {"id", "owner_id", "data", "revision", "deleted_at", "created_at", "updated_at"})
        self.apply([{"op": "link", "id": action_id, "expected_revision": 1, "project_id": project_id}])
        self.assertEqual(self.get(action_id)["links"][0]["project_id"], project_id)
        self.apply([{"op": "complete", "id": action_id, "expected_revision": 2}])
        self.assertTrue(self.get(action_id)["item"]["data"]["is_completed"])
        self.assertEqual([row["id"] for row in self.sql(self.cli("read"))["rows"]], [project_id])
        self.apply([{"op": "delete", "id": action_id, "expected_revision": 3}])
        self.assertIsNotNone(self.get(action_id)["item"]["deleted_at"])
        self.apply([{"op": "restore", "id": action_id, "expected_revision": 4}])
        item = self.get(action_id)["item"]
        self.assertIsNone(item["deleted_at"])
        self.assertEqual(item["revision"], 5)
        self.assertEqual(self.get(action_id)["links"][0]["project_title"], "Outcome")


class MigrationRecordTests(ContractTests, DatabaseCase):
    """The shipped schema with the optional migration records of the overlay."""
    overlays = (Path(__file__).parent / "gtd_extras_overlay.sql",)

    def snapshot(self):
        return self.sql("""SELECT jsonb_agg(jsonb_build_array(owner_id, snapshot_text,
            sha256 = encode(sha256(convert_to(snapshot_text, 'UTF8')), 'hex'))) FROM public.gtd_snapshots;""")

    def test_lifecycle_preserves_imported_fields_source_and_snapshot(self):
        item_id = str(uuid.uuid4())
        self.sql(f"""INSERT INTO public.gtd_items
            (id, owner_id, data, source_namespace, source_id, source_record) VALUES
            ('{item_id}', '{OWNER}',
             '{{"kind":"action","title":"Imported","notes":"Keep me","priority":0,
                "duration_label":null,"is_completed":false,"completion_date":null,
                "due":{{"raw_components":{{"year":2026}}}},"unknown_import":{{"a":1}}}}',
             'synthetic', 'old-1', '{{"bytes":"original","null_date":null}}');""")
        original = self.get(item_id)["item"]
        self.apply([{"op": "complete", "id": item_id, "expected_revision": 1}])
        complete = self.get(item_id)["item"]
        self.assertTrue(complete["data"]["is_completed"])
        self.assertIsNotNone(complete["data"]["completion_date"])
        self.apply([{"op": "reopen", "id": item_id, "expected_revision": 2},
                    {"op": "delete", "id": item_id, "expected_revision": 3}])
        deleted = self.get(item_id)["item"]
        self.assertFalse(deleted["data"]["is_completed"])
        self.assertIsNone(deleted["data"]["completion_date"])
        self.assertIsNotNone(deleted["deleted_at"])
        self.assertIn("deleted item", self.apply([
            {"op": "patch", "id": item_id, "expected_revision": 4, "patch": {"notes": "Blocked"}}
        ], ok=False))
        self.apply([{"op": "restore", "id": item_id, "expected_revision": 4},
                    {"op": "patch", "id": item_id, "expected_revision": 5, "patch": {"title": "Renamed"}}])
        current = self.get(item_id)["item"]
        self.assertEqual(current["revision"], 6)
        self.assertIsNone(current["deleted_at"])
        self.assertEqual(current["data"], {**original["data"], "title": "Renamed"})
        for key in ("source_namespace", "source_id", "source_record", "created_at"):
            self.assertEqual(current[key], original[key])
        self.assertEqual(self.snapshot(), [[OWNER, "synthetic snapshot\n雪 ☃", True]])

    def test_source_identity_is_paired_and_immutable(self):
        item_id = str(uuid.uuid4())
        self.apply([{"op": "create", "id": item_id, "data": {"kind": "inbox", "title": "Capture"}}])
        created = self.get(item_id)["item"]
        self.assertEqual([created[key] for key in ("source_namespace", "source_id", "source_record")], [None] * 3)
        item_id = str(uuid.uuid4())
        insert = """INSERT INTO public.gtd_items (id, owner_id, data, source_namespace, source_id)
            VALUES ('{}', '{}', '{{"kind":"inbox","title":"Imported"}}', 'synthetic', {});"""
        self.assertIn("violates check constraint", self.sql(insert.format(uuid.uuid4(), OWNER, "NULL"), ok=False))
        self.sql(insert.format(item_id, OWNER, "'old-1'"))
        self.assertIn("duplicate key", self.sql(insert.format(uuid.uuid4(), OWNER, "'old-1'"), ok=False))
        self.assertIn("immutable source", self.sql(
            f"UPDATE public.gtd_items SET source_id = 'old-2' WHERE id = '{item_id}';", ok=False))
        self.assertEqual(self.get(item_id)["item"]["source_id"], "old-1")

    def test_links_survive_project_completion_and_deletion_without_changing_actions(self):
        action_id, project_id = str(uuid.uuid4()), str(uuid.uuid4())
        self.sql(f"""INSERT INTO public.gtd_items
            (id,owner_id,data,source_namespace,source_id,source_record)
            VALUES ('{action_id}','{OWNER}','{{"kind":"inbox","title":"Step","is_completed":false}}',
                    'synthetic','link-source','{{"original":"capture"}}');""")
        imported = self.get(action_id)["item"]
        receipt = self.apply([
            {"op": "create", "id": project_id, "data": {"kind": "project", "title": "Outcome"}},
            {"op": "patch", "id": action_id, "expected_revision": 1, "patch": {"kind": "action"}},
            {"op": "link", "id": action_id, "expected_revision": 2, "project_id": project_id},
        ])
        self.assertEqual(receipt["results"][-1], {"op": "link", "id": action_id, "revision": 3,
                                                   "project_id": project_id})
        original_action = self.get(action_id)["item"]
        links = self.get(action_id)["links"]
        self.assertEqual(links, [{"action_id": action_id, "project_id": project_id,
                                  "project_title": "Outcome", "project_is_completed": False,
                                  "project_deleted_at": None}])
        self.apply([{"op": "complete", "id": project_id, "expected_revision": 1},
                    {"op": "delete", "id": project_id, "expected_revision": 2}])
        self.assertEqual(self.get(action_id)["item"], original_action)
        page = self.sql(self.cli("read", "--kind", "action"))
        self.assertEqual(page["links"][0]["project_id"], project_id)
        self.assertTrue(page["links"][0]["project_is_completed"])
        self.assertIsNotNone(page["links"][0]["project_deleted_at"])
        self.apply([{"op": "restore", "id": project_id, "expected_revision": 3},
                    {"op": "reopen", "id": project_id, "expected_revision": 4},
                    {"op": "unlink", "id": action_id, "expected_revision": 3, "project_id": project_id}])
        self.assertEqual(self.get(action_id)["links"], [])
        self.apply([{"op": "link", "id": action_id, "expected_revision": 4, "project_id": project_id}])
        self.assertEqual(self.get(action_id)["links"], links)
        current = self.get(action_id)["item"]
        for key in ("source_namespace", "source_id", "source_record", "created_at"):
            self.assertEqual(current[key], imported[key])
        self.assertEqual(self.snapshot(), [[OWNER, "synthetic snapshot\n雪 ☃", True]])


class SetupSkillSqlTests(DatabaseCase):
    """The SQL of gtd-setup steps 4 through 6 in each host copy, on synthetic databases."""
    COPIES = [PLUGIN / folder / "gtd-setup" / "SKILL.md"
              for folder in ("skills", "codex-skills", "antigravity-skills")]
    REQUIRED_TABLES = {"gtd_items", "gtd_links", "gtd_requests"}
    QUEUE_TABLES = ["gtd_decision_packets", "gtd_decision_queue", "gtd_decision_requests"]

    def step_sql(self, path, title):
        """Return the only sql block of the step with this title, dedented, and the text of the step."""
        step = re.search(rf"^## (?:\d+\. )?{re.escape(title)}\n(.*?)(?=^## |\Z)", path.read_text(), re.M | re.S)
        self.assertIsNotNone(step, title)
        blocks = re.findall(r"^( *)```sql\n(.*?)^\1```$", step.group(1), re.M | re.S)
        self.assertEqual(len(blocks), 1, title)
        return textwrap.dedent(blocks[0][1]), step.group(1)

    def classify(self, result, required):
        """Apply the three states that step 5 states in prose."""
        relations = {relation["name"]: relation["type"] for relation in result["gtd_relations"]}
        if not relations:
            return "No GTD tables"
        columns = {(column["table"], column["column"], column["type"]) for column in result["gtd_columns"]}
        if (all(relations.get(table) == "BASE TABLE" for table in self.REQUIRED_TABLES)
                and set(relations) <= self.REQUIRED_TABLES | {"gtd_snapshots", *self.QUEUE_TABLES}
                and required <= columns):
            return "Complete GTD schema"
        return "Anything else"

    def test_role_query_returns_the_user_and_whether_it_bypasses_row_level_security(self):
        for path in self.COPIES:
            with self.subTest(path=path):
                query, _ = self.step_sql(path, "Check the connector role")
                self.assertEqual(self.psql(self.psql_command, query, check=True).stdout.split(), ["gtd_test|t"])

    def test_catalog_query_and_required_columns_classify_each_database(self):
        empty = self.create_database()
        extras = self.create_database(SCHEMA, Path(__file__).parent / "gtd_extras_overlay.sql")
        queue = self.create_database(SCHEMA, WRITE_FUNCTION, QUEUE)
        for path in self.COPIES:
            with self.subTest(path=path):
                query, text = self.step_sql(path, "Classify the project")
                required = {(table, column, kind)
                            for table, cells in re.findall(r"^\| `(gtd_\w+)` \| (.*) \|$", text, re.M)
                            for column, kind in re.findall(r"`(\w+)` \(`(\w+)`\)", cells)}
                shipped = self.sql(query)
                self.assertEqual(required, {(column["table"], column["column"], column["type"])
                                            for column in shipped["gtd_columns"]})
                self.assertEqual(self.classify(shipped, required), "Complete GTD schema")
                self.assertEqual(self.classify(self.sql(query, command=extras), required), "Complete GTD schema")
                self.assertEqual(self.classify(self.sql(query, command=queue), required), "Complete GTD schema")
                self.assertEqual(self.classify(self.sql(query, command=empty), required), "No GTD tables")
                for change in ("ALTER TABLE public.gtd_links DROP COLUMN deleted_at",
                               "ALTER TABLE public.gtd_items ALTER COLUMN revision TYPE integer"):
                    changed = self.sql(f"BEGIN; {change}; {query} ROLLBACK;")
                    self.assertEqual(self.classify(changed, required), "Anything else", change)

    def test_write_function_query_reports_presence_and_the_data_api_roles_that_can_execute_it(self):
        self.sql(CREATE_API_ROLES)
        missing = self.create_database(SCHEMA)
        for path in self.COPIES:
            with self.subTest(path=path):
                query, _ = self.step_sql(path, "Write function check")
                self.assertEqual(self.sql(query), {"present": True, "executable_by": []})
                self.assertEqual(self.sql(query, command=missing), {"present": False, "executable_by": []})
                granted = self.sql("BEGIN; GRANT EXECUTE ON FUNCTION public.gtd_connector_apply_v1(uuid, uuid, jsonb) "
                                   f"TO PUBLIC; {query} ROLLBACK;")
                self.assertEqual(granted, {"present": True, "executable_by": list(API_ROLES)})

    def test_queue_query_reports_the_queue_tables_the_function_its_version_and_the_roles_that_can_execute_it(self):
        self.sql(CREATE_API_ROLES)
        queue = self.create_database(SCHEMA, WRITE_FUNCTION, QUEUE)
        comment = "COMMENT ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) IS {};"
        for path in self.COPIES:
            with self.subTest(path=path):
                query, text = self.step_sql(path, "Add the decision queue")
                # The ready state of item 2 names the version of the shipped marker.
                version = int(re.search(r"^gtd-decision-queue (\d+)$", self.sql(
                    "SELECT to_jsonb(obj_description('public.gtd_decision_apply_v1(uuid, uuid, jsonb)'::regprocedure,"
                    " 'pg_proc'));", command=queue), re.M).group(1))
                self.assertRegex(text, rf"`function_version` is {version} or more: the\s+decision queue is ready")
                self.assertRegex(text,
                                 rf"`function_version` is less than {version}: the\s+queue write function is older")
                ready = {"tables": self.QUEUE_TABLES, "function": True, "function_version": version,
                         "executable_by": []}
                self.assertEqual(self.sql(query), {"tables": [], "function": False, "function_version": 0,
                                                   "executable_by": []})
                self.assertEqual(self.sql(query, command=queue), ready)
                for marker, found in (("NULL", 0), (f"'gtd-decision-queue {version - 1}'", version - 1),
                                      ("'another comment'", 0)):
                    older = self.sql(f"BEGIN; {comment.format(marker)} {query} ROLLBACK;", command=queue)
                    self.assertEqual(older, {**ready, "function_version": found}, marker)
                partial = self.sql(f"BEGIN; DROP TABLE public.gtd_decision_requests; {query} ROLLBACK;",
                                   command=queue)
                self.assertEqual(partial, {**ready, "tables": self.QUEUE_TABLES[:2]})
                granted = self.sql("BEGIN; GRANT EXECUTE ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) "
                                   f"TO PUBLIC; {query} ROLLBACK;", command=queue)
                self.assertEqual(granted, {**ready, "executable_by": list(API_ROLES)})
                self.assertEqual(self.sql(query, command=queue), ready)

    def test_owner_query_lists_owners_by_item_count_then_owner(self):
        third = "00000000-0000-4000-8000-000000000003"
        for path in self.COPIES:
            with self.subTest(path=path):
                self.sql("TRUNCATE public.gtd_links, public.gtd_items, public.gtd_requests;")
                query, _ = self.step_sql(path, "Apply the schema and establish the owner")
                self.assertEqual(self.sql(query), [])
                self.sql("INSERT INTO public.gtd_items (id, owner_id, data) VALUES " + ", ".join(
                    f"""('{uuid.uuid4()}', '{owner}', '{{"kind":"inbox","title":"Item"}}')"""
                    for owner in (third, OTHER_OWNER, OWNER, OTHER_OWNER)) + ";")
                self.assertEqual(self.sql(query), [{"owner_id": OTHER_OWNER, "items": 2},
                                                   {"owner_id": OWNER, "items": 1},
                                                   {"owner_id": third, "items": 1}])


if __name__ == "__main__":
    unittest.main()
