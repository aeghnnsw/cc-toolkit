"""Settle checks of the t3-project-lead hook: a recorded session settles or archives no lead thread."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from t3_project_lead_hook_support import (CLEAN_ENV, GIT, LEAD_THREAD, ORGANIZE, OWNER_THREAD, WORKER_THREAD,
                                          HookCase, tool_payload, write_lead_state)

SETTLE_LINES = ["BLOCKED: t3-project-lead: Only the user settles a lead thread.",
                "Leave the lead thread open, and give its settle to no worker. To settle a worker's thread, name "
                "its threadId. When the hook blocks the settle of a worker's thread, give it to the user with "
                "t3_project_lead.py wait --settles <task>."]
# Only the user archives a lead thread (#659).
ARCHIVE_LINES = ["BLOCKED: t3-project-lead: Only the user archives a lead thread.",
                 "Leave the lead thread open: only the user archives it. To archive a worker's thread, name its "
                 "threadId."]
EVIDENCE_LINE = "BLOCKED: t3-project-lead: The hook could not verify the decision evidence."
CHECK_LINES = [EVIDENCE_LINE, "Keep the worker pinned. Check the lead state, the absolute cwd and the bare threadId."]
RELEASE = tuple({"action": action, "threadId": WORKER_THREAD} for action in ("unpin", "settle", "archive"))


class SettleTests(HookCase):
    """A recorded session settles (#645) or archives (#659) no lead thread: only the user does."""

    def setUp(self):
        super().setUp()
        self.record()
        # A folder outside every Git work tree, with a lead state that another thread owns, as after a
        # takeover.
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tree = Path(temp_dir.name).resolve()
        self.lead_state = self.tree / ".scratch" / "20261126-lead-y" / "state.json"
        self.lead_state.parent.mkdir(parents=True)
        self.lead_state.write_text(json.dumps({"schema": 1, "slug": "y", "owner": OWNER_THREAD, "items": []}),
                                   encoding="utf-8")

    def check_settles(self, inputs, *, allowed, cwd=None, thread=LEAD_THREAD, lines=SETTLE_LINES):
        """Check each tool input with each Claude Code and Codex name of t3_thread_organize, in a session
        of the T3 thread `thread`; a blocked call prints `lines`."""
        env = {"T3CODE_THREAD_ID": thread} if thread is not None else {}
        jobs = [(host, tool_payload(host, name, tool_input, self.main if cwd is None else cwd))
                for host, names in ORGANIZE.items() for name in names for tool_input in inputs]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, env), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload, thread=thread):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                    self.assertEqual(result.stderr.splitlines(), lines)

    def test_a_settle_with_no_thread_is_blocked(self):
        # A call with no threadId settles the calling thread, the lead thread.
        inputs = ({"action": "settle"}, {"action": "settle", "environmentId": "env-1"},
                  *({"action": "settle", "threadId": value} for value in (None, "", "  ", 7, [WORKER_THREAD])))
        for thread in (LEAD_THREAD, None):
            self.check_settles(inputs, allowed=False, thread=thread)
        self.check_settles(inputs, allowed=False, cwd=self.tree)

    def test_a_settle_of_the_lead_thread_is_blocked(self):
        # The calling thread of a recorded session is a lead thread.
        self.check_settles(({"action": "settle", "threadId": LEAD_THREAD},
                            {"action": "settle", "threadId": f" {LEAD_THREAD} "},
                            {"action": " Settle", "threadId": LEAD_THREAD}), allowed=False)
        # The owner of the lead state is the lead thread, also for a session of another thread.
        for thread in (LEAD_THREAD, None):
            self.check_settles(({"action": "settle", "threadId": OWNER_THREAD},), allowed=False, cwd=self.tree,
                               thread=thread)

    def test_reads_the_owner_of_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838).
        # Beside it, <tmp>/repo is a repository without a lead state.
        spaced = self.tree / "repo "
        for repo in (spaced, self.tree / "repo"):
            subprocess.run([*GIT, "init", "-q", str(repo)], check=True, env=CLEAN_ENV)
        write_lead_state(spaced, OWNER_THREAD)
        self.check_settles(({"action": "settle", "threadId": OWNER_THREAD},), allowed=False, cwd=spaced)

    def test_a_settle_of_a_worker_thread_passes(self):
        inputs = ({"action": "settle", "threadId": WORKER_THREAD},
                  {"action": "settle", "threadId": WORKER_THREAD, "environmentId": "env-1"})
        self.check_settles(inputs, allowed=True)
        self.check_settles(inputs, allowed=True, cwd=self.tree)
        self.check_settles(inputs, allowed=True, cwd=self.tree, thread=None)

    def test_a_settle_that_the_hook_cannot_check_is_blocked(self):
        # The hook fails closed: it blocks a settle when it knows no lead thread, when the call has no
        # absolute cwd, and when it cannot read the lead state.
        worker = ({"action": "settle", "threadId": WORKER_THREAD},)
        self.check_settles(worker, allowed=False, thread=None)
        self.check_settles(worker, allowed=False, cwd="relative/cwd", lines=CHECK_LINES)
        self.lead_state.write_text("{not json", encoding="utf-8")
        self.check_settles(RELEASE, allowed=False, cwd=self.tree, lines=CHECK_LINES)
        second = self.tree / ".scratch" / "20261126-lead-z" / "state.json"
        second.parent.mkdir()
        second.write_text(json.dumps({"schema": 1, "slug": "z", "owner": OWNER_THREAD}), encoding="utf-8")
        self.lead_state.write_text(json.dumps({"schema": 1, "slug": "y", "owner": OWNER_THREAD, "items": []}),
                                   encoding="utf-8")
        self.check_settles(RELEASE, allowed=False, cwd=self.tree, lines=CHECK_LINES)
        self.check_settles(("not a dict", None, {"threadId": WORKER_THREAD},
                            *({"action": value, "threadId": WORKER_THREAD} for value in (None, ["settle"], 1))),
                           allowed=False)

    def test_no_release_when_the_hook_cannot_identify_the_worker(self):
        invalid = [dict(call, threadId="thread%2Fworker") for call in RELEASE]
        self.check_settles([{"action": "unpin"}, *invalid], allowed=False, cwd=self.tree, lines=CHECK_LINES)

    def test_damaged_lead_state_is_not_an_empty_list_of_decisions(self):
        payload = tool_payload("codex", ORGANIZE["codex"][0], RELEASE[0], self.tree)
        for fields in ({}, {"items": {}}, {"items": [{"evidence": {}}]}):
            self.lead_state.write_text(json.dumps({"schema": 1, "owner": OWNER_THREAD, **fields}))
            with self.subTest(fields=fields):
                self.assertEqual(self.block_lines("codex", self.run_hook("codex", payload)), CHECK_LINES)
        self.lead_state.unlink()
        self.lead_state.mkdir()
        self.assertEqual(self.block_lines("codex", self.run_hook("codex", payload)), CHECK_LINES)

    def check_pinned(self):
        for call in (*RELEASE, {"action": " Unpin ", "threadId": "THREAD%3Aworker-1"}):
            with self.subTest(call=call):
                payload = tool_payload("codex", ORGANIZE["codex"][0], call, self.tree)
                result = self.run_hook("codex", payload)
                first, reason = self.block_lines("codex", result)
                self.assertEqual(first, EVIDENCE_LINE)
                self.assertIn("task preserve audit", reason)
                self.assertNotIn("wait --settles", reason)

    def test_codex_apps_organize_cannot_unpin_a_worker_with_pending_evidence(self):
        name = "mcp__codex_apps__t3_code_t3_thread_organize"
        config = Path(__file__).resolve().parents[1] / "hooks" / "hooks.codex.json"
        entries = json.loads(config.read_text())["hooks"]["PreToolUse"]
        matcher, = (entry["matcher"] for entry in entries if "t3_project_lead_hook.py" in str(entry["hooks"]))
        self.assertRegex(name, matcher)
        evidence = {"worker": f"t3-thread://v2/env/{WORKER_THREAD}", "task": "audit"}
        state = {"schema": 1, "slug": "y", "owner": OWNER_THREAD, "items": [{"number": 1, "evidence": [evidence]}]}
        self.lead_state.write_text(json.dumps(state))
        payload = tool_payload("codex", name, {"action": "unpin", "threadId": WORKER_THREAD}, self.tree)
        self.assertIn("task preserve audit", self.run_hook("codex", payload).stderr)

    def test_keep_the_worker_with_the_report_pinned_until_the_copy_is_safe(self):
        root = self.tree / "worker"
        root.mkdir()
        report = root / "report.md"
        report.write_bytes(b"report")
        evidence = {"task": "audit", "worker": f"t3-thread://v2/env/{WORKER_THREAD}",
                    "root": str(root), "path": report.name}
        state = {"schema": 1, "slug": "y", "owner": OWNER_THREAD, "items": [{"number": 1, "evidence": [evidence]}]}
        self.lead_state.write_text(json.dumps(state), encoding="utf-8")
        self.check_pinned()
        self.check_settles([dict(call, threadId="other") for call in RELEASE], allowed=True, cwd=self.tree)
        saved = self.lead_state.parent / "report.md"
        saved.write_bytes(report.read_bytes())
        evidence.update(saved=str(saved), sha256=hashlib.sha256(saved.read_bytes()).hexdigest())
        self.lead_state.write_text(json.dumps(state), encoding="utf-8")
        self.check_settles(RELEASE, allowed=True, cwd=self.tree)
        saved.write_bytes(b"changed")
        self.check_pinned()
        saved.unlink()
        self.check_pinned()

    def test_an_archive_of_a_lead_thread_is_blocked(self):
        # An archive takes a thread off the user's active list, as a settle does (#659).
        blocked = ({"action": "archive"}, {"action": "archive", "environmentId": "env-1"},
                   {"action": "archive", "threadId": ""}, {"action": "archive", "threadId": LEAD_THREAD},
                   {"action": " Archive", "threadId": f" {LEAD_THREAD} "})
        for thread in (LEAD_THREAD, None):
            self.check_settles(blocked, allowed=False, thread=thread, lines=ARCHIVE_LINES)
        self.check_settles(({"action": "archive", "threadId": OWNER_THREAD},), allowed=False, cwd=self.tree,
                           lines=ARCHIVE_LINES)
        # It fails closed as a settle does: no known lead thread, or no absolute cwd.
        worker = ({"action": "archive", "threadId": WORKER_THREAD},)
        self.check_settles(worker, allowed=False, thread=None, lines=ARCHIVE_LINES)
        self.check_settles(worker, allowed=False, cwd="relative/cwd", lines=CHECK_LINES)

    def test_an_archive_of_a_worker_thread_passes(self):
        inputs = ({"action": "archive", "threadId": WORKER_THREAD},)
        self.check_settles(inputs, allowed=True)
        self.check_settles(inputs, allowed=True, cwd=self.tree, thread=None)

    def test_a_lead_pins_unpins_and_unsettles_a_worker_thread(self):
        # T3 Code settles a delegated worker when its turn ends, unless the thread is pinned (#668): the lead
        # pins each worker, unpins it when its task is verified or cancelled, and unsettles a waiting worker.
        inputs = [{"action": action, "threadId": WORKER_THREAD, **extra}
                  for action in ("pin", "unpin", "unsettle") for extra in ({}, {"environmentId": "env-1"})]
        self.check_settles(inputs, allowed=True)
        self.check_settles(inputs, allowed=True, cwd=self.tree, thread=None)
        for call in inputs:
            self.check_settles([call], allowed=call["action"] != "unpin", cwd="relative/cwd", lines=CHECK_LINES)

    def test_other_actions_pass(self):
        self.check_settles(({"action": "pin"}, {"action": "unsettle"}, {"action": "mark_unread"},
                            {"action": "snooze", "snoozedUntil": "2026-11-27T09:00:00Z"},
                            {"action": "unarchive", "threadId": LEAD_THREAD}), allowed=True)


if __name__ == "__main__":
    unittest.main()
