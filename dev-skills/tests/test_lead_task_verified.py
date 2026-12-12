"""Checks of task verified of t3_project_lead.py: a recorded PR or --no-pr, the open matt-automode run
of the worker, the decisions of the report, and the tasks that are ready to start after it.
"""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from t3_project_lead_support import (
    FINISH_LINE, LONG_WORKER, LeadStateTestCase, NO_TIME, OTHER, WORKER, before_list, worker_args, words)

# What task verified tells the lead to send a worker whose matt-automode run can finish and has no finish time.
FINISH_RUN = ('Send the worker: "Run matt_automode.py status, do the steps that it prints, then run '
              'matt_automode.py finish." Then run task verified again.')


def run_state(owner: str | None, phases: int = 3, finished: str | None = None) -> dict:
    """Return a matt-automode run state in the form that matt_automode.py writes, with the records of its first
    `phases` phases."""
    records = {"grilling": {"time": "2026-12-04T10:00:00Z", "kind": "attested", "evidence": "01_research.md"},
               "spec": {"time": "2026-12-04T10:01:00Z", "kind": "attested", "issue": 1},
               "tickets": {"time": "2026-12-04T10:02:00Z", "kind": "attested", "tickets": [1]}}
    return {"schema": 1, "slug": "fix-1", "created": "2026-12-04T10:00:00Z", "owner": owner, "finished": finished,
            "phases": dict(list(records.items())[:phases]), "tickets": []}


class TaskVerifiedTests(LeadStateTestCase):
    def test_verification_names_the_settles_and_closeout_only_for_the_completed_batch(self) -> None:
        self.ok("init", "demo")
        self.merged_task("earlier", "4")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}", "--batch", "2")
            self.ok("task", "start", name, *worker_args(name))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.assertNotIn("closeout", self.ok("task", "verified", "a", "--decisions", "0"))

        output = self.ok("task", "verified", "b", "c", "--decisions", "0", "--no-pr")
        self.assertNotIn("earlier", output)
        self.assertNotIn("Batch 1", output)
        self.assertEqual(output.count("Batch 2: every task is verified; merged PRs #5."), 1)
        self.assertIn("then run t3_project_lead.py closeout.", output)
        for name in ("a", "b", "c"):
            self.assertEqual(output.count(f"then run task settled {name}:"), 1)

    def test_task_verified_needs_a_recorded_pr_or_no_pr(self) -> None:
        # A lead verified four running tasks whose workers had merged PRs, and the state recorded no PR (#631).
        self.ok("init", "demo")
        for name in ("a", "check"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        reason = self.refused("task", "verified", "a", "--decisions", "0", reason="a is running with no recorded PR.")
        self.assertIn("Record each PR with task pr a <n>, and its merge with task merged a <n> <commit>, then verify "
                      "it. For a task that makes no PR, such as a read-only check, add --no-pr.", reason)
        self.ok("task", "verified", "check", "--decisions", "0", "--no-pr")
        self.assertEqual((self.task("check")["state"], self.events()[-1]["no_pr"]), ("verified", True))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.refused("task", "verified", "a", "--decisions", "0", "--no-pr",
                     reason="a has a recorded PR; --no-pr is for a task that makes no PR")
        self.ok("task", "verified", "a", "--decisions", "0")
        self.assertEqual(self.task("a")["state"], "verified")
        self.assertNotIn("no_pr", self.events()[-1])

    def task_with_run(self, name: str, pr: str, run: dict | str | None, worker: str | None = None) -> Path:
        """Take task `name` to merged through PR `pr`, with its worker in a new linked worktree that holds the
        matt-automode run state `run`: a dict as JSON, text as it is, or None for no run state. Return the path
        of the run state file."""
        worktree = self.worktree(f"wt-{name}")
        self.ok("task", "add", name, f"Title of {name}")
        self.ok("task", "start", name, worker or WORKER.format(name), "--worktree", str(worktree))
        self.ok("task", "pr", name, pr)
        self.ok("task", "merged", name, pr, "abcdef1")
        path = worktree / ".scratch" / f"20261204-{name}" / "automode.json"
        if run is not None:
            path.parent.mkdir(parents=True)
            path.write_text(run if isinstance(run, str) else json.dumps(run), encoding="utf-8")
        return path

    def test_task_verified_refuses_an_open_run_of_its_worker(self) -> None:
        # Workers ended their turn after the merge without matt_automode.py finish, and task verified accepted each.
        self.ok("init", "demo")
        worker = LONG_WORKER.format(1)
        # matt_automode.py records T3CODE_THREAD_ID as the owner: the thread ID of the worker link.
        owner = worker.rsplit("/", 1)[1]
        path = self.task_with_run("a", "5", run_state(owner), worker=worker)
        reason = self.refused("task", "verified", "a", "--decisions", "0",
                              reason=f"a: the matt-automode run {path} of its worker [a thread]({worker}) has no "
                                     "finish time.")
        self.assertIn(FINISH_RUN, reason)
        path.write_text(json.dumps(run_state(owner, finished="2026-12-04T11:00:00Z")), encoding="utf-8")
        self.assertNotIn("matt-automode", self.ok("task", "verified", "a", "--decisions", "0"))
        self.assertEqual(self.task("a")["state"], "verified")

    def test_task_verified_refuses_only_the_open_run_of_the_worker_and_saves_no_task(self) -> None:
        self.ok("init", "demo")
        # T3 removed the worktree of a worker before it ran finish: the run state went with it.
        gone = self.task_with_run("gone", "5", run_state("thread-gone"))
        shutil.rmtree(gone.parents[2])
        self.task_with_run("none", "6", None)
        # A worktree that another thread used first can hold that thread's run, also one without an owner.
        other = self.task_with_run("other", "7", run_state(OTHER))
        (other.parents[1] / "20261203-old").mkdir()
        (other.parents[1] / "20261203-old" / "automode.json").write_text(json.dumps(run_state(None)), encoding="utf-8")
        self.task_with_run("done", "8", run_state("thread-done", finished="2026-12-04T11:00:00Z"))
        path = self.task_with_run("open", "9", run_state("thread-open"))
        names = ("gone", "none", "other", "done", "open")
        self.refused("task", "verified", *names, "--decisions", "0",
                     reason=f"open: the matt-automode run {path} of its worker")
        self.assertEqual({self.task(name)["state"] for name in names}, {"merged"})
        self.assertNotIn("matt-automode", self.ok("task", "verified", *names[:4], "--decisions", "0"))
        self.assertEqual([self.task(name)["state"] for name in names], ["verified"] * 4 + ["merged"])

    def test_task_verified_names_an_open_run_of_its_worker_that_cannot_finish(self) -> None:
        # finish needs the records of phases 1 to 3, and matt-automode has no command that stops a run.
        self.ok("init", "demo")
        path = self.task_with_run("a", "5", run_state("thread-a", phases=1))
        output = words(self.ok("task", "verified", "a", "--decisions", "0"))
        self.assertIn(f"The matt-automode run {path} of its worker has no finish time and no record of phase 2 "
                      "spec, so finish cannot end it.", output)
        self.assertEqual(self.task("a")["state"], "verified")

    def test_task_verified_refuses_a_run_state_that_cannot_be_read(self) -> None:
        self.ok("init", "demo")
        # A folder that cannot be searched can hide an open run of the worker.
        cases = (("text", "5", "{", None),
                 ("schema", "6", json.dumps({**run_state("thread-schema"), "schema": 2}), None),
                 ("folder", "7", json.dumps(run_state("thread-folder")), "folder"),
                 ("scratch", "8", json.dumps(run_state("thread-scratch")), "scratch"))
        for name, pr, run, locked in cases:
            with self.subTest(name=name):
                path = self.task_with_run(name, pr, run)
                if locked:
                    folder = path.parent if locked == "folder" else path.parents[1]
                    folder.chmod(0)
                    self.addCleanup(folder.chmod, 0o755)
                reason = self.refused("task", "verified", name, "--decisions", "0", reason=f"{name}: ")
                self.assertIn(str(path.parents[1] if locked == "scratch" else path), reason)
                self.assertIn(f"Ask its worker [{name} thread]({WORKER.format(name)}) to fix it, then run task "
                              "verified again.", reason)

    def test_task_verified_records_the_decisions_of_the_report(self) -> None:
        # The script cannot read a report, so the lead gives the count of its numbered decisions (#567).
        self.ok("init", "demo")
        self.ok("outcome", "Report the status.")
        for name in ("survey", "audit"):
            self.ok("task", "add", name, f"Title of {name}")
            self.ok("task", "start", name, *worker_args(name))
        self.refused("task", "verified", "survey", reason="task verified needs --decisions N: the number of "
                     "decisions that its report numbers for the user, or 0")
        self.refused("task", "verified", "survey", "--decisions", "-1", reason="the number of decisions is "
                     "0 or more")
        self.refused("task", "verified", "survey", "audit", "--decisions", "2",
                     reason="a count above 0 takes one task name")
        # The decisions wait on the user, so the worker keeps its pin, and T3 does not settle it (#679).
        self.assertEqual(before_list(self.ok("task", "verified", "survey", "--decisions", "2", "--no-pr")),
                         f"survey is verified. {NO_TIME} Item 1 added: [survey] 2 decisions. "
                         f"[survey thread]({WORKER.format('survey')}) Keep its worker pinned while item 1 waits on "
                         "the user: done of the last waiting item tells you to unpin it.")
        self.assertEqual(self.ok("task", "verified", "audit", "--decisions", "0", "--no-pr").strip(),
                         f"audit is verified. {NO_TIME} Unpin its worker {WORKER.format('audit')} with "
                         "t3_thread_organize.")
        self.assertEqual([(event["task"], event["decisions"]) for event in self.events()
                          if event["command"] == "task verified"], [("survey", 2), ("audit", 0)])
        view = self.ok("show")
        self.assertNotIn("Unpin and settle the worker of survey", view)
        self.assertIn("- Unpin and settle the worker of audit", view)
        self.refused("task", "settled", "survey", "audit",
                     reason="item 1 of survey waits on the user; settle its worker after done 1")
        self.ok("task", "settled", "audit")
        view = self.ok("show")
        # Only the user ends the item: no due line offers done, and finish waits for it.
        self.assertNotIn("Run done 1", view)
        self.assertTrue(json.loads(self.state_text())["items"][0]["from_report"])
        self.assertNotIn("run t3_project_lead.py finish", view)
        self.assertIn(f"- 1: [survey] 2 decisions. [survey thread]({WORKER.format('survey')})", view)
        self.refused("finish", reason="items that wait: 1")
        self.assertEqual(before_list(self.ok("done", "1")),
                         "Item 1 is done. Nothing of survey waits on the user: unpin its worker "
                         f"{WORKER.format('survey')} with t3_thread_organize.")
        self.assertIn("- Unpin and settle the worker of survey", self.ok("show"))
        self.ok("task", "settled", "survey")
        self.assertIn(FINISH_LINE, self.ok("show"))

    def test_task_verified_names_each_ready_task_once(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "add", "c", "Task c", "--after", "a", "--after", "b")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "start", "b", *worker_args("b"))
        self.assertEqual(self.ok("task", "verified", "a", "b", "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"b is verified. {NO_TIME} Unpin its worker {WORKER.format('b')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")


if __name__ == "__main__":
    unittest.main()
