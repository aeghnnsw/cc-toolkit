"""Exercise retrospective evidence through its command and generated files."""

import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import subprocess
import runpy
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "retro_sessions.py"


class RetroSessionsTests(unittest.TestCase):
    def setUp(self):
        # runpy does not add the script folder to the import path.
        scripts = patch.object(sys, "path", [str(SCRIPT.parent), *sys.path])
        scripts.start()
        self.addCleanup(scripts.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.repo = self.base / "project"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        # A host without a root option reads its default roots from HOME and
        # the host variables. Point them at fake folders, so that no test
        # reads a real host folder.
        environment = patch.dict(os.environ, {"HOME": str(self.base / "home")})
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            os.environ.pop(name, None)
        self.claude = self.base / "claude"
        self.codex = self.base / "codex"
        self.claude.mkdir()
        self.codex.mkdir()
        self.output = self.base / "evidence"

    def transcript(self, root, name, records, final_newline=True):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = "\n".join(json.dumps(record) for record in records)
        if final_newline:
            data += "\n"
        path.write_bytes(data.encode())
        return path

    def claude_message(self, text, **values):
        return {
            "type": "user", "timestamp": "2026-01-02T12:00:00Z",
            "cwd": str(self.repo), "message": {"role": "user", "content": text},
            **values,
        }

    def antigravity_conversation(self, root, conversation, workspaces, records):
        """Write the transcript of CONVERSATION and return its conversation_summaries row."""
        self.transcript(root, f"brain/{conversation}/.system_generated/logs/transcript_full.jsonl", records)
        return conversation, json.dumps([Path(path).as_uri() for path in workspaces]), "2026-01-02T12:00:00Z"

    def antigravity_database(self, root, rows):
        """Keep the rows in the write-ahead log, as in a live database that is open."""
        root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(root / "conversation_summaries.db")
        self.addCleanup(connection.close)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE conversation_summaries "
                           "(conversation_id TEXT PRIMARY KEY, workspace_uris TEXT, last_modified_time TEXT)")
        connection.executemany("INSERT INTO conversation_summaries VALUES (?, ?, ?)", rows)
        connection.commit()

    def antigravity_step(self, step, step_type, content, created_at="2026-01-02T12:00:00Z", **values):
        source = "USER_EXPLICIT" if step_type == "USER_INPUT" else "MODEL"
        return {"step_index": step, "source": source, "type": step_type, "status": "DONE",
                "created_at": created_at, "content": content, **values}

    def run_cli(self, *extra, roots=True, output=None):
        args = [sys.executable, str(SCRIPT), "--repo", str(self.repo),
                "--output", str(output or self.output)]
        if roots:
            args.extend(["--claude-root", str(self.claude),
                         "--codex-root", str(self.codex)])
        args.extend(extra)
        return subprocess.run(args, capture_output=True, text=True)

    def artifacts(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        manifest = json.loads(Path(summary["manifest"]).read_text())
        selected = [source for source in manifest["sources"] if source["selected"]]
        digests = [json.loads((self.output / source["digest"]).read_text())
                   for source in selected]
        return summary, manifest, selected, digests

    def run_in_process(self, *extra):
        args = [str(SCRIPT), "--repo", str(self.repo), "--output", str(self.output), *extra]
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", args), redirect_stdout(stdout), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(str(SCRIPT), run_name="__main__")
        return subprocess.CompletedProcess(args, stopped.exception.code, stdout.getvalue(), stderr.getvalue())

    def test_claude_message_has_exact_copy_and_source_line(self):
        source = self.transcript(self.claude, "project/session.jsonl", [
            self.claude_message("Inspect the contributor guide.")], final_newline=False)
        before = source.read_bytes()
        source.chmod(0o444)
        original_stat = source.stat()
        summary, manifest, selected, digests = self.artifacts(self.run_cli(
            "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["selected_sources"], 1)
        self.assertEqual(manifest["counts"]["eligible_events"], 1)
        self.assertNotIn("reader_groups", manifest)
        self.assertEqual((self.output / selected[0]["copy"]).read_bytes(), before)
        self.assertEqual(digests[0]["events"][0]["line"], 1)
        self.assertEqual(digests[0]["events"][0]["text"], "Inspect the contributor guide.")
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(source.stat().st_mtime_ns, original_stat.st_mtime_ns)

    def test_claude_auxiliary_state_does_not_create_false_timestamp_gaps(self):
        self.transcript(self.claude, "old-state.jsonl", [
            self.claude_message("Old context", timestamp="2026-01-01T00:00:00Z"),
            {"type": "atis-latch", "atis": {}},
            {"type": "api-request-blob", "hash": "fixture", "message": {"content": "Cached request"}},
            {"type": "ai-title", "aiTitle": "Fixture session"},
            {"type": "permission-mode", "permissionMode": "default"},
            {"type": "relocated", "relocatedCwd": str(self.repo)},
            {"type": "worktree-state", "worktreeSession": {}},
        ])
        message = self.claude_message("A real message with missing time")
        del message["timestamp"]
        self.transcript(self.claude, "missing-message-time.jsonl", [message])
        summary, manifest, selected, _ = self.artifacts(self.run_cli(
            "--after", "2026-01-02T00:00:00Z", "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(summary["selected_sources"], 1)
        self.assertEqual(summary["diagnostics"], 1)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(manifest["counts"]["ignored_records"], 6)
        self.assertEqual(selected[0]["diagnostics"], [{"code": "invalid_timestamp", "line": 1}])

    def test_resumed_mixed_repository_sessions_obey_current_cwd_and_time_window(self):
        foreign = str(self.base / "project-extra")
        self.transcript(self.claude, "mixed.jsonl", [
            self.claude_message("old", timestamp="2026-01-01T00:00:00Z"),
            self.claude_message("lower edge", timestamp="2026-01-02T07:00:00-05:00"),
            self.claude_message("inside", timestamp="2026-01-02T12:00:00.000001Z"),
            self.claude_message("foreign", cwd=foreign),
            self.claude_message("returned", timestamp="2026-01-02T12:00:01Z"),
            self.claude_message("later", timestamp="2026-01-02T12:00:01.000001Z"),
        ])
        self.transcript(self.codex, "year/resumed.jsonl", [
            {"type": "session_meta", "timestamp": "2025-12-01T00:00:00Z",
             "payload": {"cwd": foreign, "id": "synthetic-thread"}},
            {"type": "turn_context", "timestamp": "2026-01-02T11:00:00Z",
             "payload": {"cwd": str(self.repo)}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00.500Z",
             "payload": {"type": "message", "role": "assistant", "content": [
                 {"type": "output_text", "text": "codex included"}]}},
            {"type": "turn_context", "payload": {"cwd": foreign}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00.700Z",
             "payload": {"type": "message", "role": "assistant", "content": [
                 {"type": "output_text", "text": "codex excluded"}]}},
        ])
        _, manifest, _, digests = self.artifacts(self.run_cli(
            "--after", "2026-01-02T12:00:00Z", "--through", "2026-01-02T12:00:01Z"))
        events = [event for digest in digests for event in digest["events"]]
        self.assertEqual([event["text"] for event in events], ["inside", "returned", "codex included"])
        self.assertEqual([event["line"] for event in events], [3, 5, 3])
        self.assertEqual(manifest["window"]["after"], "2026-01-02T12:00:00Z")

    def test_tool_evidence_preserves_call_ids_and_nested_command_context(self):
        self.transcript(self.claude, "tools.jsonl", [
            self.claude_message([
                {"type": "text", "text": "check"},
                {"type": "tool_use", "id": "call-a", "name": "Read", "input": {"path": "guide.md"}},
                {"type": "thinking", "thinking": "private reasoning"}], type="assistant"),
            self.claude_message([{"type": "tool_result", "tool_use_id": "call-a", "content": [
                {"type": "text", "text": "guide contents"}]}]),
        ])
        records = [{"type": "session_meta", "payload": {"cwd": str(self.repo)}}]
        for payload in [
            {"type": "function_call", "name": "read_file", "call_id": "call-b", "arguments": '{"path":"guide.md"}'},
            {"type": "function_call_output", "call_id": "call-b", "output": "read completed"},
            {"type": "custom_tool_call", "name": "exec", "call_id": "call-c", "input": "await tools.shell()"},
            {"type": "custom_tool_call_output", "call_id": "call-c", "output": [{"type": "text", "text": "shell completed"}]},
            {"type": "reasoning", "summary": [{"text": "private reasoning"}]},
        ]:
            records.append({"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": payload})
        records.extend([
            {"type": "event_msg", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "item_completed", "item": {"type": "CommandExecution", "id": "nested-a",
                "command": ["git", "status"], "cwd": str(self.base / "other"),
                "status": "completed", "exit_code": 2, "aggregated_output": "command failed"}}},
            {"type": "event_msg", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "agent_message", "message": "duplicate message"}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "still in repo"}]}},
        ])
        self.transcript(self.codex, "tools.jsonl", records)
        summary, _, _, digests = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        events = [event for digest in digests for event in digest["events"]]
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(len(events), 9)
        self.assertEqual([event["call_id"] for event in events if "call_id" in event],
                         ["call-a", "call-a", "call-b", "call-b", "call-c", "call-c", "nested-a"])
        command = next(event for event in events if event["kind"] == "command_execution")
        self.assertIn('"exit_code": 2', command["text"])
        self.assertIn("command failed", command["text"])
        self.assertIn(str(self.base / "other"), command["text"])
        self.assertEqual(events[-1]["cwd"], str(self.repo))
        self.assertNotIn("private reasoning", json.dumps(digests))
        self.assertNotIn("duplicate message", json.dumps(digests))

    def test_reader_groups_count_full_timelines_and_keep_fitting_worktrees_together(self):
        nested = self.repo / "trees" / "feature"
        other = self.base / "other"
        counts = {}
        for name, cwd, count in [
            ("a", self.repo, 2), ("b", nested, 2), ("c", other, 5),
            ("d", nested / "src", 2), ("e", other, 3), ("f", other, 2),
        ]:
            path = self.transcript(self.claude, name + ".jsonl", [self.claude_message(name, cwd=str(cwd))] * count)
            counts[str(path)] = count
        diagnostic = self.transcript(self.claude, "g.jsonl", [
            self.claude_message("missing time", cwd=str(other), timestamp=None)])
        counts[str(diagnostic)] = 0

        _, manifest, selected, _ = self.artifacts(self.run_cli(
            "--worktree", str(nested), "--worktree", str(other),
            "--reader-events", "4", "--max-events", "1", "--max-text", "1"))
        groups = manifest["reader_groups"]
        self.assertCountEqual([source["path"] for source in selected], counts.keys())
        self.assertCountEqual([path for group in groups for path in group["sources"]],
                              [source["path"] for source in selected])
        self.assertIn({"b.jsonl", "d.jsonl"}, [{Path(path).name for path in group["sources"]} for group in groups])
        for group in groups:
            paths = group["sources"]
            self.assertTrue(paths)
            self.assertEqual(group["events"], sum(counts[path] for path in paths))
            if str(self.claude / "c.jsonl") in paths:
                self.assertEqual(len(paths), 1)
                self.assertTrue(group["over_cap"])
            else:
                self.assertLessEqual(group["events"], 4)
                self.assertFalse(group.get("over_cap"))

    def test_digest_limits_keep_head_and_tail_and_report_omissions(self):
        self.transcript(self.claude, "long.jsonl", [self.claude_message("x" * 350) for _ in range(65)])
        summary, manifest, _, digests = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        events = digests[0]["events"]
        self.assertEqual([events[0]["line"], events[29]["line"], events[30]["line"], events[-1]["line"]],
                         [1, 30, 36, 65])
        self.assertEqual(len(events), 60)
        self.assertEqual(events[0]["text"], "x" * 300)
        self.assertEqual(events[0]["omitted_characters"], 50)
        self.assertEqual(manifest["counts"]["clipped_characters"], 3000)
        self.assertEqual(summary["omitted_events"], 5)
        self.assertEqual(summary["status"], "ok")
        self.output = self.base / "shorter"
        _, _, _, digests = self.artifacts(self.run_cli(
            "--max-events", "3", "--max-text", "10", "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual([event["line"] for event in digests[0]["events"]], [1, 2, 65])
        self.assertTrue(all(event["text"] == "x" * 10 for event in digests[0]["events"]))

    def test_timeline_lists_every_window_event_with_gaps_errors_and_hook_blocks(self):
        self.transcript(self.claude, "session.jsonl", [
            self.claude_message("before the window", timestamp="2026-01-01T00:00:00Z"),
            self.claude_message("first\n\tline", timestamp="2026-01-02T12:00:00Z"),
            self.claude_message([{"type": "tool_use", "id": "call-a", "name": "Bash",
                                  "input": {"command": "git add ."}}],
                                type="assistant", timestamp="2026-01-02T12:00:29Z"),
            self.claude_message([{"type": "tool_result", "tool_use_id": "call-a", "is_error": True,
                                  "content": "PreToolUse:Bash hook error: BLOCKED."}],
                                timestamp="2026-01-02T12:00:59Z"),
            self.claude_message([{"type": "tool_result", "tool_use_id": "call-b", "is_error": True,
                                  "content": "Exit code 1"}], timestamp="2026-01-02T12:01:00Z"),
            self.claude_message("x" * 50, timestamp="2026-01-02T12:01:00Z"),
        ])
        _, _, selected, digests = self.artifacts(self.run_cli(
            "--after", "2026-01-02T00:00:00Z", "--through", "2026-01-03T00:00:00Z",
            "--max-events", "2", "--max-text", "40"))
        self.assertEqual(len(digests[0]["events"]), 2)
        self.assertEqual(digests[0]["timeline"], selected[0]["timeline"])
        self.assertEqual((self.output / selected[0]["timeline"]).read_text().splitlines(), [
            "line\ttime\tkind\ttool\tflags\ttext",
            "2\t2026-01-02T12:00:00Z\tuser\t-\t-\tfirst line",
            '3\t2026-01-02T12:00:29Z\ttool_call\tBash\t-\t{"command": "git add ."}',
            "4\t2026-01-02T12:00:59Z\ttool_result\tBash\tgap=30s,error,hook_block\tPreToolUse:Bash hook error: BLOCKED.",
            "5\t2026-01-02T12:01:00Z\ttool_result\t-\terror\tExit code 1",
            "6\t2026-01-02T12:01:00Z\tuser\t-\t-\t" + "x" * 40 + " [+10 chars]"])

    def test_damaged_and_unsupported_history_is_partial_with_physical_lines(self):
        source = self.transcript(self.claude, "damaged.jsonl", [
            {"type": "file-history-snapshot"},
            self.claude_message("usable"),
        ])
        with source.open("ab") as stream:
            stream.write(b'not json\n')
            stream.write((json.dumps(self.claude_message([
                {"type": "image", "source": {"data": "not displayed"}},
                {"type": "text", "text": "after damaged line"}])) + "\n").encode())
            stream.write((json.dumps(self.claude_message("no known time", timestamp="bad")) + "\n").encode())
            stream.write(b'{"unfinished":')
        self.transcript(self.claude, "unattributed.jsonl", [
            {"type": "user", "timestamp": "2026-01-02T12:00:00Z", "message": {"content": "unknown repo"}}])
        summary, manifest, selected, digests = self.artifacts(self.run_cli(
            "--through", "2026-01-03T00:00:00Z", "--codex-root", str(self.base / "missing")))
        self.assertEqual(summary["status"], "partial")
        self.assertEqual([event["line"] for event in digests[0]["events"]], [2, 4])
        self.assertEqual([(item["code"], item["line"]) for item in selected[0]["diagnostics"]],
                         [("malformed_json", 3), ("unsupported_content", 4), ("invalid_timestamp", 5),
                          ("incomplete_tail", 6)])
        self.assertEqual(selected[0]["counts"]["ignored_records"], 1)
        self.assertEqual(selected[0]["counts"]["unsupported_items"], 1)
        self.assertEqual({item["code"] for item in manifest["diagnostics"]},
                         {"missing_cwd", "root_unavailable"})
        self.assertEqual((self.output / selected[0]["copy"]).read_bytes(), source.read_bytes())
        self.assertNotIn("not displayed", json.dumps(digests))

    def test_git_worktrees_and_children_use_explicit_component_scope(self):
        main = self.repo
        message = self.base / "commit-message.txt"
        message.write_text("Initialize fixture\n")
        subprocess.run(["git", "-C", str(main), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "--allow-empty", "-q", "-F", str(message)], check=True)
        external = self.base / "external worktree"
        subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", "--detach", str(external)], check=True)
        self.transcript(self.claude, "parent.jsonl", [self.claude_message("main")])
        self.transcript(self.claude, "parent/subagents/local.jsonl", [
            self.claude_message("removed internal", cwd=str(main / "trees" / "removed"))])
        self.transcript(self.claude, "parent/subagents/external.jsonl", [
            self.claude_message("registered external", cwd=str(external))])
        self.transcript(self.claude, "parent/subagents/foreign.jsonl", [
            self.claude_message("explicit foreign", cwd=str(self.base / "project-extra"))])
        self.transcript(self.claude, "parent/subagents/missing.jsonl", [
            {"type": "user", "timestamp": "2026-01-02T12:00:00Z", "message": {"content": "no inherited cwd"}}])
        self.repo = external
        summary, manifest, _, digests = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(sorted(event["text"] for digest in digests for event in digest["events"]),
                         ["main", "registered external", "removed internal"])
        self.assertEqual(manifest["repository"]["main"], str(main))
        self.assertEqual(set(manifest["repository"]["roots"]), {str(main), str(external)})
        self.assertEqual(manifest["counts"]["skipped_sources"], 2)
        self.assertEqual(summary["status"], "partial")
        # The foreign folder is missing and in the parent folder of the linked worktree.
        self.assertEqual([item["code"] for item in manifest["diagnostics"]], ["removed_worktree", "missing_cwd"])

    def linked_worktree(self):
        """Register a linked worktree and return it with a missing folder in its parent folder."""
        message = self.base / "commit-message.txt"
        message.write_text("Initialize fixture\n")
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Fixture", "-c",
                        "user.email=fixture@example.invalid", "commit", "--allow-empty", "-q", "-F", str(message)], check=True)
        registered = self.base / "worktrees" / "live"
        subprocess.run(["git", "-C", str(self.repo), "worktree", "add", "-q", "--detach", str(registered)], check=True)
        return registered, registered.parent / "removed"

    def test_removed_worktree_session_is_diagnosed_then_selected_with_worktree_option(self):
        _, removed = self.linked_worktree()
        source = self.transcript(self.claude, "removed/session.jsonl", [
            self.claude_message("in a subfolder", cwd=str(removed / "dev-skills")),
            self.claude_message("in the worktree", cwd=str(removed))])
        codex = self.transcript(self.codex, "removed.jsonl", [
            {"type": "session_meta", "payload": {"cwd": str(removed)}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Codex"}]}}])
        summary, manifest, selected, _ = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        self.assertEqual((summary["status"], selected), ("partial", []))
        message = "Pass this worktree path with --worktree to select these records."
        self.assertEqual(manifest["diagnostics"], [
            {"path": str(source), "host": "claude", "code": "removed_worktree", "line": 1,
             "worktree": str(removed), "message": message, "count": 2, "lines": [1, 2]},
            {"path": str(codex), "host": "codex", "code": "removed_worktree", "line": 2,
             "worktree": str(removed), "message": message}])
        self.assertIn("--worktree", manifest["limitations"][0])
        # The option selects the sessions of each host under the removed path.
        antigravity = self.base / "antigravity"
        self.antigravity_database(antigravity, [self.antigravity_conversation(
            antigravity, "conv-removed", [str(removed)], [self.antigravity_step(0, "USER_INPUT", "Antigravity")])])
        self.output = self.base / "with-worktree"
        summary, manifest, _, digests = self.artifacts(self.run_cli(
            "--antigravity-root", str(antigravity), "--worktree", str(removed), "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(summary["status"], "ok")
        self.assertEqual(sorted(event["text"] for digest in digests for event in digest["events"]),
                         ["Antigravity", "Codex", "in a subfolder", "in the worktree"])
        self.assertEqual(manifest["repository"]["added_worktrees"], [str(removed)])
        self.assertIn(str(removed), manifest["repository"]["roots"])

    def test_removed_worktrees_option_selects_each_diagnosed_worktree_in_one_run(self):
        # Issue #841: the option reads the folders that removed_worktree diagnostics name, in the same run.
        registered, removed = self.linked_worktree()
        old = registered.parent / "old"
        self.transcript(self.claude, "removed/session.jsonl", [
            self.claude_message("in a subfolder", cwd=str(removed / "dev-skills")),
            self.claude_message("before the window", cwd=str(removed), timestamp="2026-01-01T00:00:00Z"),
            self.claude_message("in the worktree", cwd=str(removed))])
        self.transcript(self.codex, "removed.jsonl", [
            {"type": "session_meta", "payload": {"cwd": str(removed)}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Codex"}]}}])
        # A removed worktree with records outside the window only is not listed.
        self.transcript(self.claude, "old.jsonl", [
            self.claude_message("old", cwd=str(old), timestamp="2026-01-01T00:00:00Z")])
        window = ("--after", "2026-01-02T00:00:00Z", "--through", "2026-01-03T00:00:00Z")
        summary, manifest, selected, digests = self.artifacts(self.run_cli("--removed-worktrees", *window))
        self.assertEqual(summary["status"], "ok")
        self.assertEqual((manifest["diagnostics"], [source["diagnostics"] for source in selected]), ([], [[], []]))
        self.assertEqual(sorted(event["text"] for digest in digests for event in digest["events"]),
                         ["Codex", "in a subfolder", "in the worktree"])
        self.assertEqual(manifest["repository"]["added_worktrees"], [str(removed)])
        self.assertEqual(manifest["repository"]["roots"], [str(self.repo), str(registered), str(removed)])
        # Each record of a removed worktree counts as a repository record.
        self.assertEqual((manifest["counts"]["foreign_records"], manifest["counts"]["outside_window_records"]), (0, 2))
        self.assertIn("--removed-worktrees", manifest["limitations"][0])
        # The --worktree paths come first.
        self.output = self.base / "with-both"
        _, manifest, _, _ = self.artifacts(self.run_cli("--removed-worktrees", "--worktree", str(old), *window))
        self.assertEqual(manifest["repository"]["added_worktrees"], [str(old), str(removed)])

    def test_existing_or_unrelated_cwd_and_records_outside_the_window_get_no_worktree_diagnostic(self):
        registered, removed = self.linked_worktree()
        unregistered = registered.parent / "unregistered"
        unregistered.mkdir()
        self.transcript(self.claude, "existing.jsonl", [self.claude_message("exists", cwd=str(unregistered))])
        # The main checkout's parent folder holds no linked worktree.
        self.transcript(self.claude, "elsewhere.jsonl", [
            self.claude_message("other parent", cwd=str(self.base / "elsewhere" / "gone"))])
        self.transcript(self.claude, "old.jsonl", [
            self.claude_message("before the window", cwd=str(removed), timestamp="2026-01-01T00:00:00Z")])
        summary, manifest, selected, _ = self.artifacts(self.run_cli(
            "--after", "2026-01-02T00:00:00Z", "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual((summary["status"], selected, manifest["diagnostics"]), ("ok", [], []))
        self.assertEqual(manifest["counts"]["foreign_records"], 3)

    def codex_session(self, home, name, session_id, cwd, time="2026-01-02T12:00:00Z", **header):
        return self.transcript(home, name, [
            {"type": "session_meta", **header, "payload": {"id": session_id, "cwd": str(cwd)}},
            {"type": "response_item", "timestamp": time,
             "payload": {"type": "message", "role": "user", "content": name}}])

    def test_codex_archives_follow_default_homes_and_filters(self):
        home = Path.home() / ".codex"
        profile = self.base / "profile"
        os.environ["CODEX_HOME"] = str(profile)
        for folder in (home, profile):
            (folder / "sessions").mkdir(parents=True)
        first = self.codex_session(home, "archived_sessions/one.jsonl", "one", self.repo)
        second = self.codex_session(profile, "archived_sessions/two.jsonl", "two", self.repo)
        self.codex_session(home, "archived_sessions/other.jsonl", "other", self.base / "other")
        self.codex_session(profile, "archived_sessions/old.jsonl", "old", self.repo, "2026-01-01T00:00:00Z")
        summary, manifest, selected, _ = self.artifacts(self.run_cli(
            "--claude-root", str(self.claude), "--after", "2026-01-01T00:00:00Z",
            "--through", "2026-01-02T12:00:00Z", roots=False))
        self.assertEqual(summary["status"], "ok")
        self.assertEqual({source["path"] for source in selected}, {str(first), str(second)})
        self.assertEqual(manifest["counts"]["foreign_records"], 1)
        self.assertEqual(manifest["counts"]["outside_window_records"], 1)

        self.output = self.base / "explicit"
        _, _, selected, _ = self.artifacts(self.run_cli())
        self.assertEqual(selected, [])

    def test_codex_archive_counts_each_matching_session_once(self):
        home = Path.home() / ".codex"
        live = self.codex_session(home, "sessions/2026/one.jsonl", "one", self.repo)
        self.codex_session(home, "archived_sessions/renamed.jsonl", "one", self.repo)
        self.codex_session(home, "sessions/2026/two.jsonl", "two", self.base / "other")
        archived = self.codex_session(home, "archived_sessions/two.jsonl", "two", self.repo)
        summary, manifest, selected, _ = self.artifacts(self.run_cli(
            "--claude-root", str(self.claude), "--reader-events", "10", roots=False))
        paths = [str(live), str(archived)]
        self.assertEqual([source["path"] for source in selected], paths)
        self.assertEqual(summary["eligible_events"], 2)
        self.assertEqual(manifest["reader_groups"], [{"events": 2, "sources": paths}])
        self.assertEqual(len(list((self.output / "raw").iterdir())), 2)

    def test_a_continued_codex_session_keeps_both_parts_and_counts_a_true_copy_once(self):
        # Codex continues an interrupted session in a second file with the same session ID and a new header.
        home = Path.home() / ".codex"
        first = self.codex_session(home, "sessions/first.jsonl", "one", self.repo, timestamp="2026-01-02T11:00:00Z")
        second = self.codex_session(home, "sessions/second.jsonl", "one", self.repo, "2026-01-02T14:00:00Z",
                                    timestamp="2026-01-02T13:00:00Z")
        archive = home / "archived_sessions"
        archive.mkdir()
        for part in (first, second):
            (archive / f"copy-{part.name}").write_bytes(part.read_bytes())
        summary, manifest, selected, digests = self.artifacts(self.run_cli(
            "--claude-root", str(self.claude), "--reader-events", "10", roots=False))
        paths = [str(first), str(second)]
        self.assertEqual([source["path"] for source in selected], paths)
        self.assertEqual([[event["text"] for event in digest["events"]] for digest in digests],
                         [["sessions/first.jsonl"], ["sessions/second.jsonl"]])
        self.assertEqual((summary["status"], summary["eligible_events"]), ("ok", 2))
        self.assertEqual(manifest["reader_groups"], [{"events": 2, "sources": paths}])
        for folder in ("raw", "digests", "timelines"):
            self.assertEqual(len(list((self.output / folder).iterdir())), 2)

    def test_codex_archive_prefers_events_but_keeps_one_diagnostic_only_copy(self):
        home = Path.home() / ".codex"
        self.codex_session(home, "sessions/one.jsonl", "one", self.repo, "invalid")
        usable = self.codex_session(home, "archived_sessions/one.jsonl", "one", self.repo)
        diagnostic = self.codex_session(home, "sessions/two.jsonl", "two", self.repo, "invalid")
        self.codex_session(home, "archived_sessions/two.jsonl", "two", self.repo, "invalid")
        summary, manifest, selected, _ = self.artifacts(self.run_cli(
            "--claude-root", str(self.claude), "--reader-events", "10", roots=False))
        paths = {str(usable), str(diagnostic)}
        self.assertEqual({source["path"] for source in selected}, paths)
        self.assertEqual(summary["eligible_events"], 1)
        self.assertEqual(summary["diagnostics"], 1)
        self.assertEqual(manifest["counts"]["records"], 4)
        self.assertEqual(set(manifest["reader_groups"][0]["sources"]), paths)
        for folder in ("raw", "digests", "timelines"):
            self.assertEqual(len(list((self.output / folder).iterdir())), 2)

    def test_codex_archive_recognizes_an_exact_copy_without_a_session_id(self):
        home = Path.home() / ".codex"
        live = self.codex_session(home, "sessions/2026/one.jsonl", None, self.repo)
        archive = home / "archived_sessions"
        archive.mkdir()
        (archive / live.name).write_bytes(live.read_bytes())
        summary, _, selected, _ = self.artifacts(self.run_cli(
            "--claude-root", str(self.claude), roots=False))
        self.assertEqual([source["path"] for source in selected], [str(live)])
        self.assertEqual(summary["eligible_events"], 1)

    def test_default_active_and_per_host_explicit_roots_are_deduplicated(self):
        fixture_home = self.base / "home"
        defaults = [fixture_home / ".claude" / "projects", fixture_home / ".codex" / "sessions"]
        active_claude = self.base / "active-claude"
        active_codex = self.base / "active-codex"
        # T3 Code runs Claude Code with a config folder for each profile;
        # a profile without projects/ is left out.
        t3_claude = fixture_home / ".claude-t3" / "claude2" / "projects"
        (fixture_home / ".claude-t3" / "claude3").mkdir(parents=True)
        for root in [*defaults, active_claude / "projects", active_codex / "sessions", t3_claude]:
            root.mkdir(parents=True)
        for root, text in [(defaults[0], "default Claude"), (active_claude / "projects", "active Claude"),
                           (t3_claude, "T3 Code Claude"), (self.claude, "explicit Claude")]:
            self.transcript(root, "session.jsonl", [self.claude_message(text)])
        for root, text in [(defaults[1], "default Codex"), (active_codex / "sessions", "active Codex")]:
            self.transcript(root, "session.jsonl", [
                {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                    "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}])
        antigravity_cli = fixture_home / ".gemini" / "antigravity-cli"
        self.antigravity_database(antigravity_cli, [self.antigravity_conversation(
            antigravity_cli, "conv-default", [str(self.repo)],
            [self.antigravity_step(0, "USER_INPUT", "default Antigravity")])])
        # A T3 Code profile keeps its Antigravity sessions in antigravity-acp;
        # a profile without that folder is left out.
        profiles = fixture_home / ".t3" / "userdata" / "providers" / "antigravity"
        t3_profile = profiles / "0f3a" / "antigravity-acp"
        self.antigravity_database(t3_profile, [self.antigravity_conversation(
            t3_profile, "conv-t3", [str(self.repo)],
            [self.antigravity_step(0, "USER_INPUT", "T3 Code Antigravity")])])
        (profiles / "1b2c" / "config").mkdir(parents=True)
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 1, 3, 0, 0, 0, 123456, tzinfo=timezone.utc)

        def host_roots(manifest):
            roots = {}
            for entry in manifest["roots"]:
                roots.setdefault(entry["host"], []).append(entry["path"])
            return roots

        with patch.object(Path, "home", return_value=fixture_home), patch.dict(os.environ, {
                "CLAUDE_CONFIG_DIR": str(active_claude), "CODEX_HOME": str(active_codex)}), patch("datetime.datetime", FixedClock):
            _, manifest, _, digests = self.artifacts(self.run_in_process())
            self.assertEqual(len(digests), 7)
            texts = [event["text"] for digest in digests for event in digest["events"]]
            self.assertIn("T3 Code Claude", texts)
            self.assertIn("T3 Code Antigravity", texts)
            default_roots = {"claude": [str(defaults[0]), str(t3_claude), str(active_claude / "projects")],
                             "codex": [str(defaults[1]), str(active_codex / "sessions")],
                             "antigravity": [str(antigravity_cli), str(t3_profile)]}
            self.assertEqual(host_roots(manifest), default_roots)
            self.assertEqual([(entry["status"], entry["candidates"]) for entry in manifest["roots"]], [("ok", 1)] * 7)
            self.assertEqual(manifest["status"], "ok")
            self.assertEqual(manifest["window"]["through"], "2026-01-03T00:00:00.123+00:00")
            # A root option replaces only the default roots of its own host.
            alias = self.base / "alias"
            alias.symlink_to(defaults[1], target_is_directory=True)
            (defaults[1] / "duplicate.jsonl").symlink_to(defaults[1] / "session.jsonl")
            for option, host, paths in (("--claude-root", "claude", [self.claude]),
                                        ("--codex-root", "codex", [defaults[1], alias]),
                                        ("--antigravity-root", "antigravity", [t3_profile])):
                with self.subTest(option=option):
                    self.output = self.base / f"explicit-{host}"
                    _, manifest, _, _ = self.artifacts(self.run_in_process(
                        *[value for path in paths for value in (option, str(path))]))
                    self.assertEqual(host_roots(manifest), {**default_roots, host: [str(paths[0])]})
                    self.assertEqual([entry["candidates"] for entry in manifest["roots"]],
                                     [1] * len(manifest["roots"]))

    def test_invalid_arguments_and_output_paths_fail_without_changing_existing_files(self):
        existing = self.base / "existing"
        existing.mkdir()
        sentinel = existing / "keep.txt"
        sentinel.write_text("keep")
        alias = self.base / "source-alias"
        alias.symlink_to(self.claude, target_is_directory=True)
        cases = [
            (["--after", "2026-01-02T12:00:00"], self.output),
            (["--through", "bad"], self.output),
            (["--after", "2026-01-04T00:00:00Z", "--through", "2026-01-03T00:00:00Z"], self.output),
            (["--max-events", "0"], self.output),
            (["--reader-events", "0"], self.output),
            (["--reader-events", "-1"], self.output),
            (["--reader-events", "1.5"], self.output),
            (["--max-text", "-1"], self.output),
            ([], existing), ([], self.claude / "output"), ([], alias / "output"),
            (["--repo", str(self.base)], self.output),
        ]
        for extra, output in cases:
            with self.subTest(extra=extra, output=output):
                result = self.run_cli(*extra, output=output)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.output.exists())
        self.assertEqual(sentinel.read_text(), "keep")
        self.assertFalse((self.claude / "output").exists())
        antigravity = self.base / "antigravity"
        result = self.run_cli("--antigravity-root", str(antigravity), output=antigravity / "output")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("outside all transcript roots", result.stderr)

    def test_snapshot_excludes_appends_and_reports_truncation_or_replacement(self):
        original_open = Path.open
        for mutation in ("append", "truncate", "replace"):
            with self.subTest(mutation=mutation):
                source = self.transcript(self.claude, "changing.jsonl", [
                    self.claude_message("first"), self.claude_message("second")])
                initial = source.read_bytes()
                first_line = initial.index(b"\n") + 1
                self.output = self.base / mutation

                class ChangingStream:
                    def __init__(self, stream):
                        self.stream = stream
                        self.changed = False

                    def __getattr__(self, key):
                        return getattr(self.stream, key)

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)

                    def read(self, size=-1):
                        if not self.changed:
                            self.changed = True
                            if mutation == "append":
                                with original_open(source, "ab") as stream:
                                    stream.write(b'{"type":"new appended record"}\n')
                            elif mutation == "truncate":
                                with original_open(source, "r+b") as stream:
                                    stream.truncate(first_line + 5)
                            else:
                                replacement = source.with_suffix(".replacement")
                                replacement.write_bytes(b'{"type":"replacement"}\n')
                                replacement.replace(source)
                        return self.stream.read(size)

                def changing_open(path, mode="r", *args, **kwargs):
                    stream = original_open(path, mode, *args, **kwargs)
                    return ChangingStream(stream) if path == source and mode == "rb" else stream

                with patch.object(Path, "open", changing_open):
                    summary, _, selected, _ = self.artifacts(self.run_in_process(
                        "--claude-root", str(self.claude), "--codex-root", str(self.codex),
                        "--through", "2026-01-03T00:00:00Z"))
                self.assertEqual(selected[0]["boundary_bytes"], len(initial))
                expected = initial[:first_line + 5] if mutation == "truncate" else initial
                self.assertEqual((self.output / selected[0]["copy"]).read_bytes(), expected)
                codes = {item["code"] for item in selected[0]["diagnostics"]}
                if mutation == "append":
                    self.assertEqual(summary["status"], "ok")
                    self.assertEqual(codes, set())
                elif mutation == "truncate":
                    self.assertEqual(summary["status"], "partial")
                    self.assertTrue({"short_read", "source_truncated", "incomplete_tail"} <= codes)
                else:
                    self.assertEqual(summary["status"], "partial")
                    self.assertIn("source_replaced", codes)

    def test_fractional_precision_and_invalid_cwd_do_not_change_attribution(self):
        self.transcript(self.claude, "precise.jsonl", [
            self.claude_message("lower", timestamp="2026-01-02T12:00:00.000000001Z"),
            self.claude_message("upper", timestamp="2026-01-02T07:00:00.000000002-05:00"),
            self.claude_message("later", timestamp="2026-01-02T12:00:00.000000003Z"),
            self.claude_message("relative", cwd="project", timestamp="2026-01-02T12:00:00.000000002Z"),
            {"type": "user", "timestamp": "2026-01-02T12:00:00.000000002Z", "message": {"content": "must not inherit old cwd"}},
            self.claude_message("null cwd", cwd=None, timestamp="2026-01-02T12:00:00.000000002Z"),
        ])
        summary, manifest, selected, digests = self.artifacts(self.run_cli(
            "--after", "2026-01-02T12:00:00.000000001Z", "--through", "2026-01-02T12:00:00.000000002Z"))
        self.assertEqual([event["text"] for event in digests[0]["events"]], ["upper"])
        self.assertEqual(manifest["window"]["through"], "2026-01-02T12:00:00.000000002Z")
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(selected[0]["diagnostics"][0]["lines"], [4, 5, 6])
        self.assertEqual(selected[0]["diagnostics"][0]["count"], 3)

    def test_timestamp_reads_one_time_in_each_accepted_form_as_one_instant(self):
        timestamp = runpy.run_path(str(SCRIPT))["timestamp"]
        # The first three forms are the cutoff forms of retrospective records.
        forms = ["2026-11-21T05:16:55Z", "2026-11-21T05:16:55.000Z",
                 "`2026-11-21T05:16:55.000+00:00`", "2026-11-21T00:16:55-0500"]
        expected = datetime(2026, 11, 21, 5, 16, 55, tzinfo=timezone.utc).timestamp()
        self.assertEqual([timestamp(form) for form in forms], [expected] * len(forms))

    def test_after_accepts_a_cutoff_copied_from_a_record_in_backticks(self):
        self.transcript(self.claude, "session.jsonl", [
            self.claude_message("at the cutoff", timestamp="2026-11-09T00:22:55.226Z"),
            self.claude_message("after the cutoff", timestamp="2026-11-09T00:22:55.227Z")])
        _, _, _, digests = self.artifacts(self.run_cli(
            "--after", "`2026-11-09T00:22:55.226+00:00`", "--through", "2026-11-21T05:16:55Z"))
        self.assertEqual([event["text"] for digest in digests for event in digest["events"]],
                         ["after the cutoff"])

    def test_after_skips_sources_modified_2_s_or_more_before_it_and_reads_newer_ones(self):
        after_ns = int(datetime(2026, 1, 2, tzinfo=timezone.utc).timestamp()) * 10 ** 9
        # Each record is in the window, so only the modification time can
        # leave the unchanged source out. A file system that rounds times
        # down to 2 s can store a time up to 2 s before a later write.
        sources = {}
        for name, modified in (("unchanged", after_ns - 2 * 10 ** 9), ("rounded", after_ns - 2 * 10 ** 9 + 1_000_000),
                               ("newer", after_ns + 1_000_000)):
            sources[name] = self.transcript(self.claude, f"{name}.jsonl", [self.claude_message(name)])
            os.utime(sources[name], ns=(modified, modified))
        opened = []
        original_open = Path.open
        def recording_open(path, mode="r", *args, **kwargs):
            opened.append(path)
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", recording_open):
            _, manifest, _, digests = self.artifacts(self.run_in_process(
                "--claude-root", str(self.claude), "--codex-root", str(self.codex),
                "--after", "2026-01-02T00:00:00Z", "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(sorted(event["text"] for digest in digests for event in digest["events"]), ["newer", "rounded"])
        self.assertNotIn(sources["unchanged"], opened)
        self.assertEqual(manifest["counts"]["records"], 2)
        self.assertEqual((manifest["counts"]["candidate_sources"], manifest["counts"]["unchanged_sources"],
                          manifest["counts"]["skipped_sources"]), (3, 1, 1))
        self.output = self.base / "no-lower-bound"
        _, manifest, _, _ = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        self.assertEqual((manifest["counts"]["selected_sources"], manifest["counts"]["unchanged_sources"]), (3, 0))

    def test_unknown_json_shapes_and_unreadable_sources_do_not_abort_available_evidence(self):
        denied = self.transcript(self.claude, "denied.jsonl", [self.claude_message("unreadable")])
        self.transcript(self.codex, "shapes.jsonl", [
            {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "message", "role": "assistant", "content": [
                    None, {"type": []}, {"type": "output_text", "text": {"not": "text"}},
                    {"type": "output_text", "text": "usable"}]}},
            {"type": [], "timestamp": "2026-01-02T12:00:00Z"},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": []},
            {"type": "event_msg", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "item_completed", "item": {"type": "FileChange", "changes": []}}},
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00Z", "payload": {
                "type": "function_call", "name": {"nested": "x" * 500}, "call_id": "x" * 500,
                "arguments": {"nested": "x" * 500}}},
        ])
        original_open = Path.open
        def protected_open(path, mode="r", *args, **kwargs):
            if path == denied and mode == "rb":
                raise PermissionError("synthetic read denial")
            return original_open(path, mode, *args, **kwargs)

        with patch.object(Path, "open", protected_open):
            summary, manifest, selected, digests = self.artifacts(self.run_in_process(
                "--claude-root", str(self.claude), "--codex-root", str(self.codex),
                "--max-text", "20", "--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(summary["status"], "partial")
        self.assertEqual(manifest["diagnostics"][0]["code"], "source_unavailable")
        self.assertEqual(selected[0]["counts"]["unsupported_items"], 6)
        self.assertEqual(digests[0]["events"][0]["text"], "usable")
        call = digests[0]["events"][1]
        self.assertEqual(len(call["text"]), 20)
        self.assertEqual(len(call["tool"]), 20)
        self.assertEqual(call["metadata_omitted_characters"]["call_id"], 480)

    def test_repeated_history_gaps_keep_exact_counts_and_bounded_line_samples(self):
        self.transcript(self.claude, "unknown.jsonl", [self.claude_message("available")] + [
            self.claude_message([{"type": "unknown-block"}]) for _ in range(100)])
        self.transcript(self.claude, "unattributed.jsonl", [
            {"type": "user", "timestamp": "2026-01-02T12:00:00Z", "message": {"content": "missing cwd"}}
            for _ in range(200)])
        self.transcript(self.claude, "foreign.jsonl", [
            self.claude_message("foreign", cwd=str(self.base / "other")) for _ in range(50)])
        summary, manifest, selected, digests = self.artifacts(self.run_cli("--through", "2026-01-03T00:00:00Z"))
        self.assertEqual(summary["diagnostics"], 300)
        self.assertEqual(manifest["counts"]["foreign_records"], 50)
        self.assertEqual(manifest["counts"]["unattributed_records"], 200)
        self.assertEqual(len(selected[0]["diagnostics"]), 1)
        diagnostic = digests[0]["diagnostics"][0]
        self.assertEqual(diagnostic["count"], 100)
        self.assertEqual(diagnostic["lines"], list(range(2, 22)))
        self.assertEqual(diagnostic["omitted_line_references"], 80)
        self.assertEqual(len(manifest["diagnostics"]), 1)
        self.assertEqual(manifest["diagnostics"][0]["count"], 200)

    def test_antigravity_worktree_conversation_is_selected_from_a_database_copy(self):
        root = self.base / "antigravity"
        worktree = self.repo / "trees" / "my feature"
        foreign = self.base / "project-extra"
        worktree.mkdir(parents=True)
        foreign.mkdir()
        self.antigravity_database(root, [
            self.antigravity_conversation(root, "conv-repo", [str(worktree)], [
                self.antigravity_step(0, "USER_INPUT", "Fix the guide."),
                self.antigravity_step(1, "PLANNER_RESPONSE", "Reading it.", tool_calls=[
                    {"id": "call-1", "name": "view_file", "args": {"Path": "guide.md"}}]),
                self.antigravity_step(2, "GENERIC", "guide contents"),
                self.antigravity_step(3, "CHECKPOINT", None),
            ]),
            self.antigravity_conversation(root, "conv-other", [str(foreign)], [
                self.antigravity_step(0, "USER_INPUT", "foreign text")]),
        ])
        database_files = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in root.iterdir() if path.is_file()}
        self.assertIn("conversation_summaries.db-wal", database_files)

        summary, manifest, selected, digests = self.artifacts(self.run_cli(
            "--antigravity-root", str(root), "--through", "2026-01-03T00:00:00Z"))

        self.assertEqual(summary["status"], "ok")
        self.assertEqual(summary["selected_sources"], 1)
        self.assertEqual(selected[0]["host"], "antigravity")
        self.assertEqual(selected[0]["path"], str(
            root / "brain" / "conv-repo" / ".system_generated" / "logs" / "transcript_full.jsonl"))
        self.assertEqual(digests[0]["host"], "antigravity")
        events = digests[0]["events"]
        self.assertEqual([(event["line"], event["kind"], event["text"]) for event in events], [
            (1, "user", "Fix the guide."), (2, "assistant", "Reading it."),
            (2, "tool_call", '{"Path": "guide.md"}'), (3, "generic", "guide contents")])
        self.assertEqual((events[2]["tool"], events[2]["call_id"]), ("view_file", "call-1"))
        self.assertEqual({event["cwd"] for event in events}, {str(worktree)})
        self.assertEqual({event["timestamp"] for event in events}, {"2026-01-02T12:00:00Z"})
        self.assertEqual(digests[0]["ignored_types"], {"CHECKPOINT": 1})
        self.assertNotIn("foreign text", json.dumps(digests))
        self.assertIn({"host": "antigravity", "path": str(root), "status": "ok", "candidates": 1}, manifest["roots"])
        self.assertEqual({path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in root.iterdir() if path.is_file()},
                         database_files)

    def test_antigravity_time_window_uses_created_at(self):
        root = self.base / "antigravity"
        self.antigravity_database(root, [
            self.antigravity_conversation(root, "conv-window", [str(self.repo)], [
                self.antigravity_step(0, "USER_INPUT", "old", "2026-01-01T00:00:00Z", timestamp="2026-01-02T12:00:00Z"),
                self.antigravity_step(1, "USER_INPUT", "inside", "2026-01-02T12:00:00Z"),
                self.antigravity_step(2, "USER_INPUT", "later", "2026-01-02T12:00:02Z"),
            ]),
            self.antigravity_conversation(root, "conv-old", [str(self.repo)], [
                self.antigravity_step(0, "USER_INPUT", "older session", "2025-12-01T00:00:00Z")]),
        ])

        summary, manifest, _, digests = self.artifacts(self.run_cli(
            "--antigravity-root", str(root), "--after", "2026-01-02T00:00:00Z",
            "--through", "2026-01-02T12:00:01Z"))

        self.assertEqual(summary["status"], "ok")
        self.assertEqual([event["text"] for digest in digests for event in digest["events"]], ["inside"])
        self.assertEqual(manifest["counts"]["outside_window_records"], 3)
        self.assertEqual(manifest["counts"]["candidate_sources"], 2)
        self.assertEqual(manifest["counts"]["skipped_sources"], 1)

    def test_missing_or_unreadable_antigravity_database_is_partial(self):
        self.transcript(self.claude, "session.jsonl", [self.claude_message("still read")])
        missing_root = self.base / "agy-missing"
        no_database = self.base / "agy-empty"
        no_database.mkdir()
        garbage = self.base / "agy-garbage"
        garbage.mkdir()
        (garbage / "conversation_summaries.db").write_bytes(b"not a database")
        no_table = self.base / "agy-no-table"
        no_table.mkdir()
        sqlite3.connect(no_table / "conversation_summaries.db").close()
        roots = [missing_root, no_database, garbage, no_table]
        arguments = [value for root in roots for value in ("--antigravity-root", str(root))]

        result = self.run_cli(*arguments, "--through", "2026-01-03T00:00:00Z")

        self.assertNotIn("Traceback", result.stderr)
        summary, manifest, _, digests = self.artifacts(result)
        self.assertEqual(summary["status"], "partial")
        self.assertEqual([event["text"] for digest in digests for event in digest["events"]], ["still read"])
        self.assertEqual([(item["code"], item.get("host"), item["path"]) for item in manifest["diagnostics"]], [
            ("root_unavailable", "antigravity", str(missing_root)),
            ("database_unavailable", "antigravity", str(no_database / "conversation_summaries.db")),
            ("database_unreadable", "antigravity", str(garbage / "conversation_summaries.db")),
            ("database_unreadable", "antigravity", str(no_table / "conversation_summaries.db"))])
        self.assertEqual([entry["status"] for entry in manifest["roots"] if entry["host"] == "antigravity"],
                         ["unavailable", "partial", "partial", "partial"])
        self.assertEqual((garbage / "conversation_summaries.db").read_bytes(), b"not a database")


if __name__ == "__main__":
    unittest.main()
