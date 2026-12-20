"""Stop checks of the t3-project-lead hook: a lead turn ends with the dashboard status."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from t3_project_lead_support import LONG_WORKER
from t3_project_lead_hook_support import CLEAN_ENV, GIT, LEAD_THREAD, SESSION, STEP_SCRIPT, WORKER_THREAD, HookCase


def stop_payload(host, message, cwd, session=SESSION, active=False):
    """Return a Stop payload in the form that `host` sends (#796): Claude Code and Codex give the text of the final
    message, and whether a Stop hook continued this turn already."""
    if host == "antigravity":
        return {"conversationId": session, "cwd": str(cwd), "hookEventName": "Stop", "executionNum": 1,
                "terminationReason": "NO_TOOL_CALL", "continuationActive": active, "transcriptPath": "/dev/null"}
    payload = {"session_id": session, "cwd": str(cwd), "hook_event_name": "Stop", "transcript_path": "/dev/null",
               "permission_mode": "default", "stop_hook_active": active, "last_assistant_message": message}
    if host == "codex":
        payload.update({"turn_id": "turn-1", "model": "gpt-test"})
    return payload


class StopCheckTests(HookCase):
    """Check the visible final message of a recorded lead via the host's Stop event."""

    def setUp(self):
        super().setUp()
        self.record()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tree = Path(temp_dir.name).resolve() / "repo"
        subprocess.run([*GIT, "init", "-q", str(self.tree)], check=True, env=CLEAN_ENV)
        self.link = "t3-thread://v2/env/thread-w"
        self.step("init", "x")
        self.step("wait", "Approve the release", "--link", self.link)
        self.step("wait", "Type yes", "--answer-in", self.link)
        self.state_file = next(self.tree.glob(".scratch/*-lead-x/state.json"))
        self.dashboard = self.state_file.with_name("dashboard.md")
        self.status = (f"0 running · 0 blocked on you · 0 tasks · 2 decisions for you · 2 new · "
                       f"[Dashboard]({self.dashboard})")
        self.message = f"Waiting on the release.\n\n{self.status}\n"

    def run_step(self, *args):
        return subprocess.run([sys.executable, str(STEP_SCRIPT), *args], cwd=self.tree, capture_output=True,
                              text=True, check=False, env=dict(CLEAN_ENV, T3CODE_THREAD_ID=LEAD_THREAD,
                                                               T3_PROJECT_LEAD_STATE_DIR=str(self.state)))

    def step(self, *args):
        result = self.run_step(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def run_stop(self, host, message, *, active=False, thread=LEAD_THREAD, cwd=None):
        return self.run_hook(host, stop_payload(host, message, self.tree if cwd is None else cwd, active=active),
                             {"T3CODE_THREAD_ID": thread})

    def assert_continues(self, result, text):
        """Check that the hook makes the lead continue, with only the fields that Codex accepts, and a reason that
        holds `text`."""
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertTrue(result.stdout, "Stop accepted the message")
        output = json.loads(result.stdout)
        self.assertEqual(set(output), {"decision", "reason"})
        self.assertEqual(output["decision"], "block")
        self.assertIn(text, output["reason"])
        for detail in ("Decisions for you", "Approve the release", "Type yes", self.link):
            self.assertNotIn(detail, output["reason"])
        return output["reason"]

    def test_the_visible_status_ends_the_turn(self):
        code = f"Ran:\n\n```\npython3 t3_project_lead.py report\n```\n\n<!-- note -->\n<b>Done.</b>\n\n{self.status}"
        initial = self.state_file.read_bytes()
        for host in ("claude", "codex"):
            for message in (self.status, self.message, code, f"See <https://example.org/>.\n\n{self.status}"):
                with self.subTest(host=host, message=message):
                    self.state_file.write_bytes(initial)
                    self.assert_passes(self.run_stop(host, message))

    def test_stop_repairs_the_dashboard_before_requesting_a_correction(self):
        self.dashboard.unlink()
        self.assert_continues(self.run_stop("claude", "Done."), self.status)
        self.assertIn("Approve the release.", self.dashboard.read_text())
        self.assertEqual(self.step("report").splitlines()[-1], self.status)
        self.assert_passes(self.run_stop("codex", self.message, active=True))
        self.assertEqual(self.step("report").splitlines()[-1], self.status.replace("2 new", "0 new"))

    def test_sync_failure_requests_only_the_error_and_leaves_items_new(self):
        history = self.dashboard.with_name("history.md")
        history.unlink()
        history.mkdir()
        reason = self.assert_continues(self.run_stop("codex", self.message), "Dashboard sync failed")
        self.assertIn("pause", reason.lower())
        self.assertNotIn("[Dashboard]", reason)
        self.assert_passes(self.run_stop("codex", self.message, active=True))
        failed = self.run_step("start")
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("Dashboard sync failed", failed.stderr)
        error = failed.stderr.strip().removeprefix("t3_project_lead: ")
        self.assertTrue(reason.endswith(error))
        self.assert_passes(self.run_stop("codex", error))
        self.assert_passes(self.run_stop("claude", failed.stderr))
        saved = error.replace("Pause until", "The state was saved. Do not repeat the change. Pause until")
        self.assert_passes(self.run_stop("codex", saved))
        history.rmdir()
        self.assert_passes(self.run_stop("codex", saved))
        self.assert_continues(self.run_stop("codex", saved.replace("history.md", "elsewhere.md")), self.status)
        self.assertEqual(self.step("report").splitlines()[-1], self.status)

    def test_history_failure_keeps_items_new_for_retry(self):
        history = self.state_file.with_name("events.jsonl")
        history.rename(history.with_suffix(".backup"))
        history.mkdir()
        self.assert_continues(self.run_stop("claude", self.message), "could not")
        self.assertEqual(self.step("report").splitlines()[-1], self.status)

    def test_a_report_belongs_to_its_owner_even_after_an_older_script_moves_the_state(self):
        self.assert_passes(self.run_stop("claude", self.message))
        self.assertEqual(self.step("report").splitlines()[-1], self.status.replace("2 new", "0 new"))
        state = json.loads(self.state_file.read_text())
        state["owner"] = WORKER_THREAD
        self.state_file.write_text(json.dumps(state))
        self.assertEqual(self.step("report").splitlines()[-1], self.status)

    def test_long_waiting_list_stays_short_across_views_and_changes(self) -> None:
        state = json.loads(self.state_file.read_text())
        state["items"] = [dict(state["items"][0], number=n, link=LONG_WORKER.format(n)) for n in range(1, 33)]
        state["next_item"] = 33
        self.state_file.write_text(json.dumps(state))
        full = self.step("waiting")
        self.assertIn(LONG_WORKER.format(32), full)
        status = self.status.replace("2 decisions for you · 2 new", "32 decisions for you · 32 new")
        self.assertEqual(self.step("report").splitlines()[-1], status)
        self.assert_passes(self.run_stop("claude", status, active=True))
        short = self.step("waiting")
        self.assertLessEqual(len(short.encode()), 180)
        self.assertEqual(short, "Decisions for you (32):\nUnchanged: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, "
                         "15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32.\n")
        self.assertTrue(self.step("show").endswith(short))
        self.assertEqual(self.step("report").splitlines()[-1], status.replace("32 new", "0 new"))
        self.assertIn(LONG_WORKER.format(32), self.dashboard.read_text())
        self.assertEqual(self.step("waiting", "--full"), full)
        self.step("wait", "Check the release", "--recommend", "Ship")
        self.assertEqual(self.step("report").splitlines()[-1],
                         status.replace("32 decisions for you · 32 new", "33 decisions for you · 1 new"))
        self.assertIn("- 33: Check the release.\n  Recommended: Ship.", self.dashboard.read_text())
        self.step("done", "2", "33")
        self.assertEqual(self.step("waiting"), short.replace("(32)", "(31)").replace("1, 2,", "1,"))

    def test_changed_items_count_as_new_until_the_corrected_report_passes(self):
        self.assert_passes(self.run_stop("claude", self.message))
        state = json.loads(self.state_file.read_text())
        state["items"][1]["recommend"] = "Approve"
        self.state_file.write_text(json.dumps(state))
        expected = self.status.replace("2 new", "1 new")
        self.assert_continues(self.run_stop("codex", self.status.replace("2 new", "0 new")), expected)
        self.assertIn("Recommended: Approve.", self.dashboard.read_text())
        self.assertEqual(self.step("report").splitlines()[-1], expected)
        self.assert_passes(self.run_stop("codex", expected, active=True))
        self.assertEqual(self.step("report").splitlines()[-1], self.status.replace("2 new", "0 new"))

    def test_an_incorrect_or_hidden_status_continues_once_without_recording(self):
        cases = {"no status": "All done.",
                 "old waiting list": self.step("waiting"),
                 "wrong running count": self.status.replace("0 running", "1 running"),
                 "old form without blocked on you": self.status.replace(" · 0 blocked on you", ""),
                 "old waiting labels": self.status.replace("0 blocked on you", "0 waiting on you")
                 .replace("2 decisions for you", "2 waiting"),
                 "wrong blocked on you count": self.status.replace("0 blocked on you", "1 blocked on you"),
                 "wrong task count": self.status.replace("0 tasks", "2 tasks"),
                 "wrong decisions for you count": self.status.replace("2 decisions for you", "1 decision for you"),
                 "wrong new count": self.status.replace("2 new", "1 new"),
                 "no link": self.status.split(" · [")[0],
                 "wrong path": self.status.replace("dashboard.md", "history.md"),
                 "longer path": self.status.replace("dashboard.md", "dashboard.md.bak"),
                 "more text": self.message + "All done.",
                 "inline code": f"`{self.status}`",
                 "indented code": "Status.\n\n    " + self.status,
                 "code block": f"Status.\n\n```\n{self.status}\n```\n",
                 "indented closing fence": f"~~~\n    ~~~\n\n{self.status}",
                 "open code block": f"Status.\n\n~~~text\n{self.status}\n",
                 "HTML comment": f"Status.\n\n<!--\n{self.status}\n-->\n",
                 "open HTML comment": f"Status.\n\n<!--\n{self.status}\n",
                 "HTML element": f"Status.\n\n<details>\n\n{self.status}\n\n</details>\n",
                 "nested details": f"<details>Outer<details>Inner</details>\n\n{self.status}",
                 "unclosed details": f"Status.\n\n<details>\n\n{self.status}\n",
                 "no message": None}
        for host in ("claude", "codex"):
            for case, message in cases.items():
                with self.subTest(host=host, case=case):
                    self.assert_continues(self.run_stop(host, message), self.status)
                    self.assert_passes(self.run_stop(host, message, active=True))
        self.assertEqual(self.step("report").splitlines()[-1], self.status)

    def test_with_nothing_waiting_the_message_says_so(self):
        self.step("done", "1", "2")
        expected = self.status.replace("2 decisions for you · 2 new", "0 decisions for you · 0 new")
        self.assert_continues(self.run_stop("claude", self.message), expected)
        self.assert_passes(self.run_stop("codex", expected))

    def test_the_check_acts_only_for_the_lead(self):
        # A session without a record, a thread that the lead state names as no owner, a working tree without a lead
        # state, and Antigravity, whose Stop input has no final message.
        self.dashboard.unlink()
        shutil.rmtree(self.state)
        self.assert_passes(self.run_stop("claude", "All done."))
        self.record()
        self.assert_passes(self.run_stop("claude", "All done.", thread=WORKER_THREAD))
        self.assert_passes(self.run_stop("codex", "All done.", cwd=self.dev))
        self.assert_passes(self.run_stop("antigravity", None))
        # Where the hook cannot tell the owner, as in Codex without T3CODE_THREAD_ID, it checks: it fails closed.
        self.assert_continues(self.run_stop("codex", "All done.", thread=""), self.status)
        self.assert_passes(self.run_stop("codex", self.message, thread=""))
        self.assertFalse(self.dashboard.exists())
        self.assertEqual(self.step("report").splitlines()[-1], self.status)

    def test_unreadable_state_continues_once(self):
        self.state_file.write_text("{not json", encoding="utf-8")
        start = f'python3 "{STEP_SCRIPT}" start'
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                self.assert_continues(self.run_stop(host, self.message), start)
                self.assert_passes(self.run_stop(host, self.message, active=True))
        self.assert_continues(self.run_stop("claude", self.message, cwd="relative/cwd"), start)


if __name__ == "__main__":
    unittest.main()
