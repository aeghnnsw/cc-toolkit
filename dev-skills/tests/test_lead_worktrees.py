"""Worker worktree checks through the lead CLI and the cleanup plan."""

from __future__ import annotations

import json
import subprocess

from fake_t3 import fake_t3
from t3_project_lead_support import LeadStateTestCase, LONG_WORKER, WORKER

import cleanup_plan


class WorkerWorktreeTests(LeadStateTestCase):
    def thread_reply(self, thread: str, reply: dict) -> None:
        data = self.tmp / "threads.json"
        self.env.update(T3CODE_CLI_PATH=str(fake_t3(self.tmp / "bin")), FAKE_T3_DATA=str(data),
                        FAKE_T3_LOG=str(self.tmp / "calls"))
        data.write_text(json.dumps({"threads": {thread: {"thread": reply}}}))

    def test_new_and_replacement_workers_need_their_own_path(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        message = self.refused("task", "start", "a", WORKER.format(1), "--branch", "fix", reason="--worktree")
        self.assertIn("t3_thread_read", message)
        self.assertIn("worktreePath", message)
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/one")
        retry = self.refused("task", "worker", "a", WORKER.format(2), reason="--worktree")
        self.assertIn(WORKER.format(2), retry)
        self.assertIn("t3_thread_read", retry)
        self.assertIn("worktreePath", retry)

    def test_reuse_cannot_fall_back_to_an_older_tasks_path_after_an_event_is_lost(self) -> None:
        self.ok("init", "demo")
        worker = WORKER.format("a")
        for name in ("a", "b"):
            self.ok("task", "add", name, name)
            self.ok("task", "start", name, worker, "--worktree", f"/wt/{name}")
            self.ok("task", "verified", name, "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format("c"), "--worktree", "/wt/c")
        # A failed append can leave the saved task without its assignment event.
        events = [event for event in self.events() if (event["command"], event.get("task")) != ("task start", "b")]
        (self.folder() / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
        self.refused("task", "worker", "c", worker, reason="--worktree")

    def test_repair_refuses_a_checkout_that_another_repository_now_owns(self) -> None:
        self.ok("init", "demo")
        tree = self.worktree("worker")
        worker = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", worker, "--worktree", str(tree))
        state = json.loads(self.state_text())
        state["tasks"][0]["worktrees"] = []
        (self.folder() / "state.json").write_text(json.dumps(state))
        self.thread_reply("thread-a", {"threadId": "thread-a", "worktreePath": str(tree)})
        tree.rename(self.tmp / "moved")
        other = self.tmp / "other.git"
        subprocess.run(["git", "clone", "-q", "--bare", self.repo, other], env=self.env, check=True)
        subprocess.run(["git", "worktree", "add", "-q", "--detach", tree], cwd=other, env=self.env, check=True)
        self.refused("task", "worktree", "a", worker, "--worktree", str(tree), reason="this repository")

    def test_repair_keeps_a_verified_workers_checkout_until_settlement(self) -> None:
        self.ok("init", "demo")
        tree = str(self.worktree("worker"))
        unrelated = str(self.worktree("other"))
        worker = LONG_WORKER.format(1)
        thread = worker.rsplit("/", 1)[1]
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/old")
        self.ok("task", "worker", "a", worker, "--worktree", tree)
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        # A legacy replacement recorded the worker but only kept the former worker's path.
        state = json.loads(self.state_text())
        state["tasks"][0]["worktrees"].pop()
        (self.folder() / "state.json").write_text(json.dumps(state))
        events = self.events()
        next(event for event in events if event["command"] == "task worker")["worktree"] = None
        (self.folder() / "events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events))
        self.ok("task", "add", "b", "Task b", "--batch", "2")
        self.refused("task", "start", "b", worker, reason="--worktree")
        before = self.task("a")
        self.thread_reply(thread, {"threadId": thread, "worktreePath": tree})
        repair = ("task", "worktree", "a", worker, "--worktree")
        self.refused(*repair, unrelated, reason="worktreePath")
        message = self.ok(*repair, tree)
        self.assertNotIn("settle", message)
        self.assertEqual(self.task("a"), dict(before, worktrees=["/wt/old", tree]))
        event = self.events()[-1]
        self.assertEqual((event["command"], event["task"], event["worker"], event["worktree"]),
                         ("task worktree", "a", worker, tree))
        kept, error = cleanup_plan.lead_task_worktrees([str(self.folder())])
        self.assertIsNone(error)
        self.assertIn("verified", kept[tree])
        self.ok("task", "settled", "a")
        self.assertEqual(cleanup_plan.lead_task_worktrees([str(self.folder())]), ({}, None))
        self.refused(*repair, tree, reason="settled")

    def test_repair_needs_the_current_worker_and_its_linked_checkout(self) -> None:
        self.ok("init", "demo")
        tree = str(self.worktree("worker"))
        worker = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", worker, "--worktree", tree)
        state = json.loads(self.state_text())
        del state["tasks"][0]["worktrees"]
        (self.folder() / "state.json").write_text(json.dumps(state))
        repair = ("task", "worktree", "a", worker, "--worktree")
        self.thread_reply("thread-a", {"threadId": "thread-b", "worktreePath": tree})
        self.refused("task", "worktree", "a", WORKER.format("b"), "--worktree", tree, reason="current worker")
        self.refused(*repair, tree, reason="worktreePath")
        self.thread_reply("thread-a", {})
        self.refused(*repair, tree, reason="cannot check")
        self.thread_reply("thread-a", {"threadId": "thread-a", "worktreePath": str(self.repo)})
        self.refused(*repair, str(self.repo), reason="linked worktree")
        self.thread_reply("thread-a", {"threadId": "thread-a", "worktreePath": tree + "/absent/.."})
        self.refused(*repair, tree, reason="worktreePath")
        self.thread_reply("thread-a", {"threadId": "thread-a", "worktreePath": tree})
        self.ok(*repair, tree)
        self.assertEqual(self.task("a")["worktrees"], [tree])
        self.refused(*repair, tree, reason="already records")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", worker)
        self.assertEqual(self.task("b")["worktrees"], [tree])
