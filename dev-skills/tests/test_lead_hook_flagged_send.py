"""Flagged-send checks of the t3-project-lead hook: a recorded session sends nothing to a flagged worker."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from t3_project_lead_hook_support import (CLEAN_ENV, GIT, LEAD_THREAD, OWNER_THREAD, TASK_LINK, HookCase,
                                          project_calls, tool_payload)

# A flagged worker's thread takes no message (#756): a rephrased request is the same flagged session. The lead
# state records each flagged worker by its T3 link; a delegated task's link writes each ":" of its ID as %3A.
SEND_LINES = ["BLOCKED: t3-project-lead: Send nothing more to a flagged worker.",
              "A rephrased request in a flagged thread is the same flagged session: run t3_project_lead.py flag, "
              "and start the next worker as task flag says. The hook allows a send only when threadId is a bare "
              "thread ID, the end of a worker link, and it can read each lead state in the Git working tree of "
              "the call's absolute cwd."]
FLAGGED_ID = "thread:worker-2"
FLAGGED_TASK_ID = TASK_LINK.rsplit("/", 1)[1]
CURRENT_WORKER = "thread:worker-3"


def flagged_state(flags=None, tasks=None):
    """Return a lead state whose task a has two flagged workers and runs on a third one."""
    if flags is None:
        flags = [{"worker": f"t3-thread://v2/env-1/{FLAGGED_ID}", "instance": "claudeAgent_3",
                  "model": "claude-opus-5-5", "time": "2026-12-03T10:00:00Z"},
                 {"worker": TASK_LINK, "instance": "codex", "model": "gpt-6.2-astra",
                  "time": "2026-12-03T11:00:00Z"}]
    if tasks is None:
        tasks = [{"name": "a", "state": "running", "worker": f"t3-thread://v2/env-1/{CURRENT_WORKER}",
                  "flags": flags},
                 {"name": "b", "state": "planned", "worker": None}]
    return {"schema": 1, "slug": "y", "owner": OWNER_THREAD, "tasks": tasks, "items": []}


class FlaggedSendTests(HookCase):
    """A recorded session sends nothing to a thread that the lead state records as flagged (#756)."""

    def setUp(self):
        super().setUp()
        self.record()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        # A folder outside every Git work tree, with a lead state.
        self.tree = Path(temp_dir.name).resolve()
        self.lead_state = self.tree / ".scratch" / "20261203-lead-y" / "state.json"
        self.lead_state.parent.mkdir(parents=True)
        self.lead_state.write_text(json.dumps(flagged_state()), encoding="utf-8")

    def check_sends(self, inputs, *, allowed, cwd=None, tools=("t3_thread_send", "t3_thread_send_attachments")):
        """Check each input of each send tool in each Claude Code and Codex name; a blocked call prints the send
        lines."""
        jobs = [(host, tool_payload(host, name, tool_input, self.tree if cwd is None else cwd))
                for host, name, tool_input in project_calls({tool: inputs for tool in tools})]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, {"T3CODE_THREAD_ID": LEAD_THREAD}), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                    self.assertEqual(result.stderr.splitlines(), SEND_LINES)

    def test_a_send_to_a_flagged_thread_is_blocked(self):
        # The key of a bare thread ID is percent-decoded and in lower case: each form names the flagged thread.
        decoded = FLAGGED_TASK_ID.replace("%3A", ":")
        thread_ids = (FLAGGED_ID, FLAGGED_ID.upper(), "thread%3Aworker-2", "thread%253Aworker-2", FLAGGED_TASK_ID,
                      FLAGGED_TASK_ID.replace("%3A", "%3a"), decoded, decoded.upper())
        inputs = [{"threadId": thread_id, "message": "Try again, rephrased."} for thread_id in thread_ids]
        inputs += [{"threadId": FLAGGED_ID, "message": "Continue.", **extra}
                   for extra in ({"environmentId": "env-1"}, {"mode": "restart"}, {"freshContext": True},
                                 {"attachments": [{"type": "file", "id": "a1"}]})]
        self.check_sends(inputs, allowed=False)

    def test_a_thread_id_in_another_form_is_blocked(self):
        # The check accepts only a bare thread ID, so it cannot be led past a flagged thread by a wrapped or
        # reworded form. Each form here names the thread of the current worker, which is not flagged.
        encoded = CURRENT_WORKER
        for _ in range(5):
            encoded = encoded.replace("%", "%25").replace(":", "%3A")
        forms = (f" {CURRENT_WORKER} ", f"{CURRENT_WORKER}\n", f"t3-thread://v2/env-1/{CURRENT_WORKER}",
                 f"T3-THREAD://v2/env-9/{CURRENT_WORKER}", f"[worker](t3-thread://v2/env-1/{CURRENT_WORKER})",
                 "t3-thread%3A%2F%2Fv2%2Fenv-1%2Fthread%3Aworker-3", f"env-1/{CURRENT_WORKER}", f'"{CURRENT_WORKER}"',
                 f"<{CURRENT_WORKER}>", f"{CURRENT_WORKER},", f"{CURRENT_WORKER}.", f"{CURRENT_WORKER}?x=1",
                 f"{CURRENT_WORKER}#x", f"{CURRENT_WORKER} please", f"%20{CURRENT_WORKER}", f"{CURRENT_WORKER}%20",
                 f"{CURRENT_WORKER}%0A", f"{CURRENT_WORKER}\u200b", f"{CURRENT_WORKER}\u00a0", "thread%2Fworker-3",
                 f"{CURRENT_WORKER}~", "thread_worker-3", "thread%3", encoded)
        self.check_sends([{"threadId": form, "message": "Continue."} for form in forms], allowed=False)

    def test_a_send_to_another_thread_passes(self):
        # The task's new worker, a relay, and a report to another project's lead.
        self.check_sends(({"threadId": CURRENT_WORKER, "message": "Approval relay"},
                          {"threadId": "thread%3Aworker-3", "message": "Continue.", "environmentId": "env-1"},
                          {"threadId": "thread:other-lead", "message": "Report."},
                          {"threadId": "thread:worker-22", "message": "Continue."},
                          {"threadId": "0b7e5c1a-2f3d-4e8b-9a6c-1d2e3f4a5b6c", "message": "Continue."}), allowed=True)

    def test_a_working_tree_without_a_lead_state_passes_its_sends(self):
        # No lead state records no flag, as after finish: the lead still reports to another project's lead.
        current = ({"threadId": CURRENT_WORKER, "message": "Continue."}, {"threadId": FLAGGED_ID, "message": "Hi."})
        self.check_sends(current, allowed=True, cwd=self.main)
        self.lead_state.unlink()
        self.check_sends(current, allowed=True)
        # A lead folder without a state file, such as one that finish left, is no lead state.
        self.lead_state.parent.rmdir()
        self.check_sends(current, allowed=True)

    def test_each_lead_state_of_the_working_tree_counts(self):
        # A second lead state in the folder: a thread that either state records as flagged blocks, and the
        # other sends pass.
        second = self.tree / ".scratch" / "20261203-lead-z" / "state.json"
        second.parent.mkdir()
        second.write_text(json.dumps(flagged_state(flags=[{"worker": "t3-thread://v2/env-1/thread:worker-7",
                                                           "instance": "codex", "model": "gpt-6.2-astra",
                                                           "time": "2026-12-03T12:00:00Z"}])), encoding="utf-8")
        self.check_sends([{"threadId": thread, "message": "Hi."} for thread in (FLAGGED_ID, "thread:worker-7")],
                         allowed=False)
        self.check_sends(({"threadId": CURRENT_WORKER, "message": "Continue."},
                          {"threadId": "thread:other-lead", "message": "Report."}), allowed=True)
        # A second lead state that cannot be read blocks each send.
        second.write_text("{not json", encoding="utf-8")
        self.check_sends(({"threadId": CURRENT_WORKER, "message": "Continue."},), allowed=False)

    def test_reads_the_flags_of_a_checkout_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path (#838).
        # Beside it, <tmp>/repo is a repository without a lead state.
        spaced = self.tree / "repo "
        for repo in (spaced, self.tree / "repo"):
            subprocess.run([*GIT, "init", "-q", str(repo)], check=True, env=CLEAN_ENV)
        state = spaced / ".scratch" / "20261203-lead-y" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps(flagged_state()), encoding="utf-8")
        self.check_sends(({"threadId": FLAGGED_ID, "message": "Try again, rephrased."},), allowed=False, cwd=spaced)

    def test_a_state_from_before_flags_passes_its_sends(self):
        self.lead_state.write_text(json.dumps(flagged_state(tasks=[{"name": "a", "worker": "t3-thread://v2/e/x"}])),
                                   encoding="utf-8")
        self.check_sends(({"threadId": "x", "message": "Continue."},), allowed=True)

    def test_a_send_that_the_hook_cannot_check_is_blocked(self):
        # The hook fails closed: an input that it cannot read, a call without an absolute cwd, a cwd where Git
        # fails, and a lead state or a flag that it cannot read block.
        self.check_sends(("not a dict", None, [], {}, {"message": "Hi."},
                          *({"threadId": value, "message": "Hi."} for value in (None, "", "  ", 7, True,
                                                                                [CURRENT_WORKER], {"id": "x"}))),
                         allowed=False)
        current = ({"threadId": CURRENT_WORKER, "message": "Continue."},)
        self.check_sends(current, allowed=False, cwd="relative/cwd")
        self.check_sends(current, allowed=False, cwd=self.tree / "missing")
        self.check_sends(current, allowed=False, cwd=self.lead_state)
        bad_flags = (None, "", 0, False, {}, "x", {"worker": FLAGGED_ID}, [None], ["x"], [{}], [{"worker": 7}],
                     [{"worker": ""}], [{"worker": "T3-THREAD://v2/env-1/thread:worker-2"}],
                     [{"worker": "<t3-thread://v2/env-1/thread:worker-2>"}],
                     [{"worker": "https://example.invalid/env-1/thread:worker-2"}],
                     [{"worker": "t3-thread://v2/env-1/thread:worker 2"}])
        for bad in ("{not json", json.dumps({**flagged_state(), "schema": 2}), json.dumps([flagged_state()]),
                    json.dumps(flagged_state(tasks={"a": {}})), json.dumps(flagged_state(tasks=[None])),
                    json.dumps({key: value for key, value in flagged_state().items() if key != "tasks"}),
                    *(json.dumps(flagged_state(tasks=[{"name": "a", "flags": flags}])) for flags in bad_flags)):
            with self.subTest(state=bad):
                self.lead_state.write_text(bad, encoding="utf-8")
                self.check_sends(current, allowed=False, tools=("t3_thread_send",))
        # A .scratch that is a file, or a lead folder that cannot be read, may hide a lead state.
        self.lead_state.write_text(json.dumps(flagged_state()), encoding="utf-8")
        self.lead_state.chmod(0)
        self.check_sends(current, allowed=False)
        self.lead_state.chmod(0o644)
        scratch = self.tree / ".scratch"
        shutil.rmtree(scratch)
        scratch.write_text("", encoding="utf-8")
        self.check_sends(current, allowed=False)


if __name__ == "__main__":
    unittest.main()
