"""Stop checks of the t3-project-lead hook: a lead turn ends with the waiting list of the lead state."""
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
    """In a recorded lead session, the hook checks the final message of each Claude Code and Codex turn against the
    waiting list of the lead state, and makes the lead continue once when the list is missing (#796): Codex leads
    rewrote 45 of 45 lists. The lead thread owns a lead state in a repository of its own, with an item that has a
    thread link and an item that the user answers in a worker's thread."""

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
        self.list = self.step("waiting").strip()
        self.message = f"Waiting on the release.\n\nRunning: none\n\n{self.list}\n"

    def step(self, *args):
        result = subprocess.run([sys.executable, str(STEP_SCRIPT), *args], cwd=self.tree, capture_output=True,
                                text=True, check=False, env=dict(CLEAN_ENV, T3CODE_THREAD_ID=LEAD_THREAD,
                                                                 T3_PROJECT_LEAD_STATE_DIR=str(self.state)))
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

    def test_the_list_of_the_script_ends_the_turn(self):
        self.assertEqual(self.list.splitlines(), [
            "Waiting on you (2):", f"- 1: Approve the release. [thread]({self.link})", "",
            "Type in that thread (1): write each answer in the linked worker thread.",
            f"- 2: In [worker thread]({self.link}): Type yes."])
        # Markdown emphasis, a heading mark, and another bullet do not count, and neither does code or HTML before
        # the list.
        styled = (self.message.replace("Waiting on you (2):", "### **Waiting on you (2):**")
                  .replace("- 1:", "* **1:**").replace("Type in", "_Type in"))
        code = f"Ran:\n\n```\npython3 t3_project_lead.py waiting\n```\n\n<!-- note -->\n<b>Done.</b>\n\n{self.list}"
        initial = self.state_file.read_bytes()
        for host in ("claude", "codex"):
            for message in (self.message, styled, code):
                with self.subTest(host=host, message=message):
                    self.state_file.write_bytes(initial)
                    self.assert_passes(self.run_stop(host, message))

    def test_only_an_accepted_list_makes_items_unchanged(self):
        short = "Waiting on you (2):\nUnchanged: 1, 2."
        self.assert_continues(self.run_stop("claude", short), self.list)
        self.assertTrue(self.step("report").strip().endswith(self.list))
        self.assertEqual(self.step("waiting").strip(), self.list)
        self.assert_passes(self.run_stop("codex", self.message))
        self.assertEqual(self.step("waiting").strip(), short)
        self.assertNotIn(self.link, self.step("show"))
        self.assert_passes(self.run_stop("claude", short))

    def test_code_cannot_hide_a_report_or_its_links(self):
        indented = "Status.\n\n" + "\n".join("    " + line for line in self.list.splitlines())
        first = self.list.splitlines()[1]
        for message in (indented, self.list.replace(first, f"`{first}`")):
            self.assert_continues(self.run_stop("codex", message), self.list)
        self.step("wait", "Check markup", "--recommend", "Retain `<b>foo</b>`")
        listed = self.step("waiting")
        self.assert_continues(self.run_stop("codex", listed.replace("foo", "bar")), listed.strip())
        self.assert_passes(self.run_stop("codex", listed))
        self.assertIn("Unchanged: 1, 2, 3.", self.step("waiting"))

    def test_history_failure_keeps_the_full_list_for_retry(self):
        history = self.state_file.with_name("events.jsonl")
        history.rename(history.with_suffix(".backup"))
        history.mkdir()
        self.assert_continues(self.run_stop("claude", self.message), "could not")
        self.assertEqual(self.step("waiting").strip(), self.list)

    def test_a_report_belongs_to_its_owner_even_after_an_older_script_moves_the_state(self):
        self.assert_passes(self.run_stop("claude", self.message))
        self.assertIn("Unchanged: 1, 2.", self.step("waiting"))
        state = json.loads(self.state_file.read_text())
        state["owner"] = WORKER_THREAD
        self.state_file.write_text(json.dumps(state))
        self.assertEqual(self.step("waiting").strip(), self.list)

    def test_long_waiting_list_stays_short_across_views_and_changes(self) -> None:
        state = json.loads(self.state_file.read_text())
        state["items"] = [dict(state["items"][0], number=n, link=LONG_WORKER.format(n)) for n in range(1, 33)]
        state["next_item"] = 33
        self.state_file.write_text(json.dumps(state))
        full = self.step("waiting")
        self.assertIn(LONG_WORKER.format(32), full)
        self.assert_passes(self.run_stop("claude", full, active=True))
        short = self.step("waiting")
        self.assertLessEqual(len(short.encode()), 180)
        self.assertEqual(short, "Waiting on you (32):\nUnchanged: 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, "
                         "15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32.\n")
        for command in ("show", "report"):
            with self.subTest(command=command):
                self.assertTrue(self.step(command).endswith(short))
        self.assertEqual(self.step("waiting", "--full"), full)
        added = self.step("wait", "Check the release", "--recommend", "Ship")
        self.assertTrue(added.endswith(short.replace("(32)", "(33)") + "- 33: Check the release.\n"
                                      "  Recommended: Ship.\n"))
        self.assertTrue(self.step("done", "2", "33").endswith(short.replace("(32)", "(31)").replace("1, 2,", "1,")))

    def test_changed_items_stay_in_full_until_the_corrected_report_passes(self):
        self.assert_passes(self.run_stop("claude", self.message))
        state = json.loads(self.state_file.read_text())
        state["items"][1]["recommend"] = "Approve"
        self.state_file.write_text(json.dumps(state))
        expected = ("Waiting on you (2):\nUnchanged: 1.\n\nType in that thread (1): "
                    "write each answer in the linked worker thread.\n"
                    f"- 2: In [worker thread]({self.link}): Type yes.\n  Recommended: Approve.")
        self.assertEqual(self.step("waiting").strip(), expected)
        for bad in ("Unchanged: 1, 2.", "Unchanged: 11.", "<!-- Unchanged: 1. -->", "Unchanged: 1. Extra",
                    "Unchanged: 1.\nUnchanged: 2.", ""):
            with self.subTest(bad=bad):
                self.assert_continues(self.run_stop("codex", expected.replace("Unchanged: 1.", bad)), expected)
        for bad in (expected.replace(self.link, self.link + "a"), expected.replace("(1):", "(2):"),
                    expected.replace("Approve.", "Reject.")):
            self.assert_continues(self.run_stop("claude", bad), expected)
        self.assert_passes(self.run_stop("codex", expected, active=True))
        self.assertEqual(self.step("waiting").strip(), "Waiting on you (2):\nUnchanged: 1, 2.")

    def test_a_final_message_without_the_list_continues_once(self):
        cases = {"no list": "All done.",
                 "rewritten": "**Waiting on you**: approve the release, and type yes in the worker thread.",
                 "wrong count": self.message.replace("Waiting on you (2):", "Waiting on you (1):"),
                 "renumbered": self.message.replace("- 2:", "- 1:"),
                 "no link": self.message.replace(f" [thread]({self.link})", ""),
                 "no typed header": self.message.replace("Type in that thread (1):", "Also:"),
                 "a number later in the line": self.message.replace("- 1: Approve", "- Approve 1:"),
                 # A link counts only as a whole link, so a link that starts with the item's link does not.
                 "a longer link": self.message.replace(f"({self.link})", f"({self.link}2)"),
                 # The user cannot read a list in an HTML comment or a closed element, or open its links in code.
                 "in a code block": f"Status.\n\n```\n{self.list}\n```\n",
                 "in an open code block": f"Status.\n\n~~~text\n{self.list}\n",
                 "in an HTML comment": f"Status.\n\n<!--\n{self.list}\n-->\n",
                 "in an HTML element": f"Status.\n\n<details>\n\n{self.list}\n\n</details>\n",
                 "no message": None}
        for host in ("claude", "codex"):
            for case, message in cases.items():
                with self.subTest(host=host, case=case):
                    self.assert_continues(self.run_stop(host, message), self.list)
                    # The host reports a continuation of this turn: the turn ends, so that the check cannot loop.
                    self.assert_passes(self.run_stop(host, message, active=True))

    def test_a_link_that_is_not_a_t3_link_counts_as_a_word(self):
        self.step("wait", "Merge the release PR", "--link", "https://github.com/o/r/pull/7")
        listed = self.step("waiting").strip()
        self.assertIn("- 3: Merge the release PR. https://github.com/o/r/pull/7", listed.splitlines())
        self.assert_continues(self.run_stop("codex", f"Status.\n\n{listed.replace('pull/7', 'pull/71')}"), listed)
        self.assert_passes(self.run_stop("claude", f"Status.\n\n{listed}"))

    def test_with_nothing_waiting_the_message_says_so(self):
        self.step("done", "1", "2")
        self.assert_continues(self.run_stop("claude", self.message), "Waiting on you: nothing.")
        self.assert_passes(self.run_stop("codex", "Status.\n\n**Waiting on you: nothing.**"))

    def test_the_check_acts_only_for_the_lead(self):
        # A session without a record, a thread that the lead state names as no owner, a working tree without a lead
        # state, and Antigravity, whose Stop input has no final message.
        shutil.rmtree(self.state)
        self.assert_passes(self.run_stop("claude", "All done."))
        self.record()
        self.assert_passes(self.run_stop("claude", "All done.", thread=WORKER_THREAD))
        self.assert_passes(self.run_stop("codex", "All done.", cwd=self.dev))
        self.assert_passes(self.run_stop("antigravity", None))
        # Where the hook cannot tell the owner, as in Codex without T3CODE_THREAD_ID, it checks: it fails closed.
        self.assert_continues(self.run_stop("codex", "All done.", thread=""), self.list)

    def test_a_list_that_the_hook_cannot_read_continues_once(self):
        state = next(self.tree.glob(".scratch/*-lead-x/state.json"))
        state.write_text("{not json", encoding="utf-8")
        waiting = f'python3 "{STEP_SCRIPT}" waiting'
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                self.assert_continues(self.run_stop(host, self.message), waiting)
                self.assert_passes(self.run_stop(host, self.message, active=True))
        self.assert_continues(self.run_stop("claude", self.message, cwd="relative/cwd"), waiting)


if __name__ == "__main__":
    unittest.main()
