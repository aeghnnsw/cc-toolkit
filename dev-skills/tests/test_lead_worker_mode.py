"""Checks of the worker mode that task start and task worker of t3_project_lead.py read with a fake t3 CLI."""

from __future__ import annotations

import json
import unittest

from t3_project_lead_support import LONG_WORKER, LeadStateTestCase

LINK = LONG_WORKER.format(1)
THREAD = LINK.rsplit("/", 1)[1]
START = ("task", "start", "a", LINK, "--worktree", "/wt/a")
RUNNING = "a is running. Pin its worker with t3_thread_organize."


def auto_line(task: str, link: str) -> str:
    return (f"Worker mode of {task}: auto. The host can refuse a live change of this worker, also after an approval "
            f"relay. If {task} makes a live change, tell its worker to ask for it in its own thread before a timed "
            f"sign-in, and send the user there: [{task} thread]({link}). Do not also ask for it in this thread.")


class WorkerModeTests(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")

    def test_an_auto_worker_gives_one_place_to_ask(self) -> None:
        self.thread_reply(THREAD, {"threadId": THREAD, "runtimeMode": "auto"})
        self.assertEqual(self.ok(*START).splitlines(), [RUNNING, auto_line("a", LINK)])
        self.assertEqual(self.task("a")["runtime_mode"], "auto")
        self.assertEqual(self.events()[-1]["runtime_mode"], "auto")
        self.assertIn(f"Worker: [a thread]({LINK}) (auto mode)", self.ok("show"))
        # The read changes nothing in T3.
        calls = [json.loads(line) for line in (self.tmp / "calls").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(calls, [["thread", "show", "--json", "--messages", "1", THREAD]])

    def test_a_full_access_worker_gets_no_prompt(self) -> None:
        self.thread_reply(THREAD, {"threadId": THREAD, "runtimeMode": "full-access"})
        self.assertEqual(self.ok(*START).strip(), RUNNING)
        self.assertEqual(self.task("a")["runtime_mode"], "full-access")
        self.assertNotIn("auto mode", self.ok("show"))

    def test_a_mode_that_cannot_be_read_starts_with_a_note(self) -> None:
        cases = {"missing field": {}, "empty field": {"runtimeMode": None},
                 "other thread": {"threadId": "b", "runtimeMode": "auto"}, "no thread": None, "no CLI": None}
        for number, (name, reply) in enumerate(cases.items(), 1):
            with self.subTest(name):
                task, link = f"t{number}", LONG_WORKER.format(number)
                thread = link.rsplit("/", 1)[1]
                self.thread_reply(thread if reply is not None else "b", {"threadId": thread, **(reply or {})})
                if name == "no CLI":
                    self.env["T3CODE_CLI_PATH"] = str(self.tmp / "missing")
                self.ok("task", "add", task, name)
                first, note = self.ok("task", "start", task, link, "--worktree", f"/wt/{number}").splitlines()
                self.assertEqual(first, RUNNING.replace("a is", f"{task} is"))
                self.assertTrue(note.startswith(f"Worker mode of {task}: not read ("), note)
                self.assertTrue(note.endswith("). The task keeps its worker. Read runtimeMode with t3_thread_read. If it is "
                                              "auto: " + auto_line(task, link).split(": auto. ")[1]), note)
                self.assertEqual((self.task(task)["state"], self.task(task)["runtime_mode"]), ("running", None))

    def test_a_replacement_worker_gets_its_own_read(self) -> None:
        self.ok(*START)
        link = LONG_WORKER.format(2)
        thread = link.rsplit("/", 1)[1]
        self.thread_reply(thread, {"threadId": thread, "runtimeMode": "auto"})
        self.assertIn(auto_line("a", link), self.ok("task", "worker", "a", link, "--worktree", "/wt/b"))
        self.assertEqual(self.task("a")["runtime_mode"], "auto")
        self.env["T3CODE_CLI_PATH"] = str(self.tmp / "missing")
        output = self.ok("task", "worker", "a", LONG_WORKER.format(3), "--worktree", "/wt/c")
        self.assertIn("Worker mode of a: not read (FileNotFoundError). The task keeps its worker.", output)
        self.assertIsNone(self.task("a")["runtime_mode"])


if __name__ == "__main__":
    unittest.main()
