"""Checks of the workers of t3_project_lead.py: task worker, the pin of a worker while an item of its
thread waits, talk tasks, the reuse of a worker thread, a settle that the user takes, the worktrees
of a worker, and the worker links.
"""

from __future__ import annotations

import json
import subprocess
import unittest

from t3_project_lead_support import CAPTURE, LeadStateTestCase, NO_TIME, WORKER, worker_args, words


class WorkerTests(LeadStateTestCase):
    def test_task_start_warns_only_for_the_worktree_behind_origin(self) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                           cwd=self.repo, env=self.env, check=True)

        self.ok("init", "demo")
        old = self.worktree("old")
        for message in ("first", "second"):
            git("commit", "-q", "--allow-empty", "-m", message)
        git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        current = self.worktree("current")

        for tree in (old, current):
            self.ok("task", "add", tree.name, tree.name)
        stale = self.ok("task", "start", "old", WORKER.format("old"), "--worktree", str(old))
        fresh = self.ok("task", "start", "current", WORKER.format("current"), "--worktree", str(current))

        self.assertIn(f"{old} is behind by 2 commits", stale)
        self.assertIn("git rebase refs/remotes/origin/trunk", stale)
        self.assertNotIn("behind by", fresh)
        self.assertNotIn("git rebase", fresh)

    def test_a_reused_worker_keeps_its_thread_until_its_last_task(self) -> None:
        self.ok("init", "demo")
        worker = WORKER.format("w")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", worker, "--worktree", "/wt/w")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "b", "Task b", "--batch", "2")
        self.ok("task", "start", "b", worker)
        view = words(self.ok("start"))
        self.assertIn(f"- Run task settled a, and keep its worker's thread: b runs on it now: [b thread]({worker})",
                      view)
        self.assertNotIn("settle the worker of a", view)
        self.ok("task", "settled", "a")
        self.ok("task", "verified", "b", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn(f"- Unpin and settle the worker of b, then run task settled b: [b thread]({worker})",
                      words(self.ok("start")))

    def test_a_task_that_takes_a_thread_with_task_worker_settles_its_earlier_task(self) -> None:
        # After task worker gave the thread of a verified task to a running one, start still said "Settle
        # the worker of" the verified task, and the lead needed a decision to keep the thread (#633).
        self.ok("init", "demo")
        thread = WORKER.format("grill")
        self.merged_task("pr-task", "5")
        self.ok("task", "add", "grill", "Grill the move", "--batch", "1")
        self.ok("task", "start", "grill", thread, "--worktree", "/wt/grill")
        self.ok("task", "verified", "grill", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "move", "Rehearse the move", "--batch", "2")
        self.ok("task", "start", "move", WORKER.format("move"), "--worktree", "/wt/move")
        output = words(self.ok("task", "worker", "move", thread))
        self.assertIn("grill is settled: move took its thread.", output)
        self.assertEqual(self.task("grill")["state"], "settled")
        self.assertEqual(self.events()[-1]["settled"], ["grill"])
        # Without --worktree, the task keeps the thread's worktree, as a reused worker of task start does.
        self.assertEqual(self.task("move")["worktrees"], ["/wt/move", "/wt/grill"])
        view = words(self.ok("start"))
        self.assertNotIn("task settled grill", view)
        self.assertNotIn("worker of grill", view)
        # The close-out of batch 1 still names the worker and worktree of the settled task.
        self.assertIn(f"Workers: {WORKER.format('pr-task')} {thread}", words(self.ok("closeout")))
        self.ok("task", "verified", "move", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn(f"- Unpin and settle the worker of move, then run task settled move: [move thread]({thread})",
                      words(self.ok("start")))
        # task worker refuses a busy or a settled thread, as task start does.
        self.ok("task", "add", "c", "Task c", "--batch", "2")
        self.ok("task", "start", "c", *worker_args("c"))
        self.ok("task", "add", "d", "Task d", "--batch", "2")
        self.ok("task", "start", "d", *worker_args("d"))
        self.refused("task", "worker", "d", WORKER.format("c"), reason=f"{WORKER.format('c')} is the worker of c, "
                                                                       "which is running")
        self.ok("task", "cancel", "c", "--jobs", "none")
        self.ok("task", "settled", "c")
        self.refused("task", "worker", "d", WORKER.format("c"),
                     reason=f"{WORKER.format('c')} is the settled worker of c; never reuse a settled worker")

    def test_a_settle_given_to_the_user_drops_its_due_line(self) -> None:
        # T3 refused two settles, and their due lines stayed in each start after the lead gave them to the
        # user (#633).
        self.ok("init", "demo")
        worker = WORKER.format("d")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", worker, "--worktree", "/wt/d")
        self.ok("task", "verified", "d", "--result", "Passed.", "--decisions", "0", "--no-pr")
        settle = f"Unpin and settle the worker of d, then run task settled d: [d thread]({worker})"
        self.assertIn(settle, words(self.ok("start")))
        self.ok("task", "add", "e", "Task e", "--batch", "2")
        self.ok("task", "start", "e", *worker_args("e"))
        for args, reason in (
                (("--settles", "e"), "e is running; settle needs closed-out, cancelled, or verified"),
                (("--settles", "missing"), "no task named missing"),
                (("--settles", "d", "--task", "d"), "a settle item takes only a text"),
                (("--settles", "d", "--decisions", "1"), "a settle item takes only a text"),
                (("--settles", "d", "--link", "https://example.com"), "a settle item takes only a text"),
                (("--settles", "d", "--recommend", "Archive it."), "a settle item takes only a text")):
            with self.subTest(args=args):
                self.refused("wait", *args, reason=reason)
        printed = self.ok("wait", "T3 refused the settle.", "--settles", "d")
        self.assertIn(f"- 1: [d] T3 refused the settle. [d thread]({worker})", self.ok("waiting"))
        output = words(printed.strip())
        self.assertEqual(output, f"Item 1 added: [d] T3 refused the settle. [d thread]({worker}) Run done 1 when "
                                 f"the user settled the thread; done records d as settled. {CAPTURE}")
        self.assertEqual(self.task("d")["state"], "verified")
        view = words(self.ok("start"))
        self.assertNotIn(settle, view)
        self.assertNotIn("Run done 1", view)
        self.assertIn(f"- 1: [d] T3 refused the settle. [d thread]({worker})",
                      (self.folder() / "dashboard.md").read_text())
        self.refused("wait", "--settles", "d", reason="item 1 already gives the settle of d to the user")
        # The user settles that thread, so no task reuses it, and a failed start lists it as no idle worker.
        reuse = f"item 1 gives the settle of {worker} to the user; never reuse a worker that the user settles"
        self.ok("task", "add", "f", "Task f", "--batch", "3")
        self.refused("task", "start", "f", worker, reason=reuse)
        self.refused("task", "worker", "e", worker, reason=reuse)
        self.ok("task", "start-failed", "f")
        self.assertIn("Idle workers: none: tell the user", words(self.ok("start")))
        self.assertIn("Item 1 is done. d is settled.", self.ok("done", "1"))
        self.assertEqual((self.task("d")["state"], self.events()[-1]["settled"]), ("settled", "d"))
        self.assertNotIn(settle, words(self.ok("start")))
        # Without a text, the item names the worker thread.
        self.ok("task", "verified", "e", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn("Item 2 added: [e] Settle the worker thread. ", self.ok("wait", "--settles", "e"))

    def test_a_worker_keeps_its_pin_while_an_item_of_its_task_waits(self) -> None:
        # T3 settles an unpinned worker, also while its task waits on the user (#679).
        self.ok("init", "demo")
        for name in ("a", "b"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        # New decisions of a verified task: the lead pins its worker again, and unsettles it first.
        pin = f" Pin the worker of a again with t3_thread_organize; when it is settled, unsettle it first.\n{CAPTURE}"
        self.assertTrue(self.ok("wait", "--task", "a", "--decisions", "1").strip().endswith(pin))
        # The worker is pinned already while an item waits.
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "a", "--decisions", "2"))
        # An --answer-in item for the worker waits on the user too.
        self.ok("wait", "Delete the cache: rm -r /data/cache", "--answer-in", WORKER.format("a"))
        self.ok("task", "verified", "b", "--result", "Passed.", "--decisions", "0", "--no-pr")
        view = self.ok("show")
        self.assertNotIn("Unpin and settle the worker of a", view)
        self.refused("task", "settled", "a",
                     reason="items 1, 2, 3 of a wait on the user; settle its worker after done 1 2 3")
        self.refused("wait", "--settles", "a", reason="items 1, 2, 3 of a wait on the user")
        self.assertEqual(self.ok("done", "1", "3").strip(), "Item 1 is done. Item 3 is done.")
        self.assertEqual(self.ok("done", "2").strip(),
                         "Item 2 is done. Nothing of a waits on the user: unpin its worker "
                         f"{WORKER.format('a')} with t3_thread_organize.")
        self.ok("task", "settled", "a")
        # A settled task: the lead unsettles and pins its worker, and settles it again when nothing waits.
        self.assertTrue(self.ok("wait", "--task", "a", "--decisions", "1").strip().endswith(pin))
        self.assertEqual(self.ok("done", "4").strip(),
                         "Item 4 is done. Nothing of a waits on the user: unpin and settle its worker "
                         f"{WORKER.format('a')} again.")
        # A done item of a running task leaves its worker pinned.
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", *worker_args("c"))
        self.ok("wait", "--task", "c", "--decisions", "1")
        self.assertEqual(self.ok("done", "5").strip(), "Item 5 is done.")
        # A cancel ends the wait: the lead unpinned and settled the worker at the cancel.
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", *worker_args("d"))
        self.ok("wait", "--task", "d", "--decisions", "1")
        self.ok("task", "cancel", "d", "--jobs", "none")
        self.ok("task", "settled", "d")
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "d", "--decisions", "1"))
        self.assertEqual(self.ok("done", "6", "7").strip(), "Item 6 is done. Item 7 is done.")

    def test_a_talk_task_keeps_its_worker_pinned_until_the_user_ends_the_talk(self) -> None:
        # The user still talks with the worker of a talk task, such as an explainer, after its report (#854):
        # T3 settles an unpinned worker at the end of each turn.
        self.ok("init", "demo")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.ok("task", "add", "audit", "Audit the hooks")
        for name in ("explain", "audit"):
            self.ok("task", "start", name, *worker_args(name))
        self.assertEqual(self.ok("task", "verified", "explain", "--result", "Passed.",
                                 "--decisions", "0", "--no-pr").strip(),
                         f"explain is verified. {NO_TIME} Item 1 added: [explain] Talk with the worker in its "
                         f"thread; tell me when you are done. [explain thread]({WORKER.format('explain')}) Keep "
                         "its worker pinned while item 1 waits on the user: done of the last waiting item tells "
                         "you to unpin it.")
        # A task without --talk keeps its unpin line.
        self.assertEqual(self.ok("task", "verified", "audit", "--result", "Passed.",
                                 "--decisions", "0", "--no-pr").strip(),
                         f"audit is verified. {NO_TIME} Unpin its worker {WORKER.format('audit')} with "
                         "t3_thread_organize.")
        view = self.ok("show")
        # Only the user ends the talk: no due line offers done for it or settles its worker.
        self.assertNotIn("Run done 1", view)
        self.assertNotIn("Unpin and settle the worker of explain", view)
        self.assertIn("- Unpin and settle the worker of audit", view)
        self.refused("task", "settled", "explain",
                     reason="item 1 of explain waits on the user; settle its worker after done 1")
        self.assertEqual(self.ok("done", "1").strip(),
                         "Item 1 is done. Nothing of explain waits on the user: unpin its worker "
                         f"{WORKER.format('explain')} with t3_thread_organize.")
        self.assertIn("- Unpin and settle the worker of explain", self.ok("show"))

    def test_the_decisions_of_a_talk_task_do_not_end_the_talk(self) -> None:
        # Done of the decisions item leaves the talk item, so the worker keeps its pin (#854).
        self.ok("init", "demo")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.assertIn("- explain (batch 1) planned: Explain the lead skill. The user talks with its worker.",
                      self.ok("show"))
        self.ok("task", "start", "explain", *worker_args("explain"))
        output = self.ok("task", "verified", "explain", "--result", "Passed.",
                         "--decisions", "1", "--no-pr").strip()
        self.assertIn(f"Item 1 added: [explain] 1 decision. [explain thread]({WORKER.format('explain')}) Item 2 "
                      "added: [explain] Talk with the worker in its thread; tell me when you are done.", output)
        self.assertNotIn("Unpin", output)
        self.assertTrue(output.endswith("Keep its worker pinned while items 1, 2 wait on the user: done of the last "
                                        f"waiting item tells you to unpin it.\n{CAPTURE}"))
        self.assertEqual([event.get("talk") for event in self.events() if event["command"] == "task add"], [True])
        self.assertEqual(self.ok("done", "1").strip(), "Item 1 is done.")
        self.assertEqual(self.ok("done", "2").strip(),
                         "Item 2 is done. Nothing of explain waits on the user: unpin its worker "
                         f"{WORKER.format('explain')} with t3_thread_organize.")

    def test_a_reused_worker_thread_keeps_its_pin_while_an_item_of_an_earlier_task_waits(self) -> None:
        # A pin belongs to the thread, and a later task can reuse the worker of a verified task (#602, #679).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        thread = WORKER.format("w")
        self.ok("task", "start", "a", thread, "--worktree", "/wt/w")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "start", "b", thread)
        # b runs on the thread, so the thread is pinned already.
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "a", "--decisions", "1"))
        output = words(self.ok("task", "verified", "b", "--result", "Passed.", "--decisions", "0", "--no-pr"))
        self.assertNotIn("Unpin", output)
        self.assertIn("Keep its worker pinned while item 1 waits on the user: done of the last waiting item tells "
                      "you to unpin it.", output)
        self.assertNotIn("Unpin and settle the worker of", self.ok("show"))
        self.refused("task", "settled", "b", reason="item 1 of b waits on the user")
        # The line of a failed start offers no thread that waits on the user as an idle worker.
        self.ok("task", "start-failed", "c")
        self.assertIn("none: tell the user", words(self.ok("dispatch")))
        self.assertEqual(self.ok("done", "1").strip(), "Item 1 is done. Nothing of a waits on the user: unpin its "
                         f"worker {thread} with t3_thread_organize.")
        self.assertIn(f"[idle worker 1]({thread})", self.ok("dispatch"))

    def reuse_waits(self, thread: str, earlier: str, waiting: str, numbers: str) -> None:
        """Check that task start and task worker refuse `thread` while the items `waiting` wait on the user in it,
        and that task start takes it after done of `numbers` (#868)."""
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", *worker_args("d"))
        for command, name in (("start", "c"), ("worker", "d")):
            self.refused("task", command, name, thread,
                         reason=f"{thread} waits on the user for {waiting}; give {name} to an idle worker or a new "
                                f"thread, or reuse the thread after done {numbers}")
        # The refused task worker takes no thread, so the earlier task is not settled.
        self.assertEqual(self.task(earlier)["state"], "verified")
        self.ok("done", *numbers.split())
        self.ok("task", "start", "c", thread)
        self.assertEqual(self.task("c")["worker"], thread)

    def test_a_worker_thread_is_not_reused_while_the_user_talks_with_it(self) -> None:
        # task start gave a new task the thread of a talk task, and its brief replaced the user's talk (#868).
        self.ok("init", "demo")
        thread = WORKER.format("explain")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.ok("task", "start", "explain", thread, "--worktree", "/wt/explain")
        self.ok("task", "verified", "explain", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.reuse_waits(thread, "explain", "item 1", "1")

    def test_a_worker_thread_is_not_reused_while_decisions_of_its_report_wait(self) -> None:
        # task worker settled a verified task whose decisions still waited on the user in its thread (#868).
        self.ok("init", "demo")
        thread = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", thread, "--worktree", "/wt/a")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "2", "--no-pr")
        self.reuse_waits(thread, "a", "item 1", "1")

    def test_a_worker_thread_is_not_reused_while_an_answer_in_item_waits_in_it(self) -> None:
        self.ok("init", "demo")
        thread = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", thread, "--worktree", "/wt/a")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("wait", "Delete the cache: rm -r /data/cache", "--answer-in", thread)
        self.ok("wait", "Restart the server: launchctl kickstart gui/501/demo", "--answer-in", f"[a]({thread})")
        self.reuse_waits(thread, "a", "items 1, 2", "1 2")

    def test_a_replaced_worker_is_named_once_to_settle(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args(1))
        # T3 settles a worker that is not pinned when its turn ends (#668).
        output = self.ok("task", "worker", "a", *worker_args(2))
        self.assertEqual(output.strip(), "a has a new worker: pin it with t3_thread_organize. Unpin and settle the "
                                         f"replaced worker now: {WORKER.format(1)}")
        self.assertEqual(self.task("a")["worker"], WORKER.format(2))
        self.assertNotIn(WORKER.format(1), self.ok("show"))

    def test_the_lead_pins_each_worker_and_unpins_it_when_its_wait_ends(self) -> None:
        # T3 Code settles a delegated worker when its turn ends, also while it waits on the user, unless the
        # thread is pinned (#668).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.assertEqual(self.ok("task", "start", "a", *worker_args("a")).strip(),
                         "a is running. Pin its worker with t3_thread_organize.")
        self.ok("task", "start", "b", *worker_args("b"))
        # The pin comes before the note of a new thread after a failed start.
        self.ok("task", "start-failed", "c")
        output = words(self.ok("task", "start", "c", *worker_args("c")))
        self.assertTrue(output.startswith("c is running. Pin its worker with t3_thread_organize. The failed thread "
                                          "start stays open until "), output)
        self.assertEqual(self.ok("task", "verified", "a", "--result", "Passed.",
                                 "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize.")
        self.assertEqual(self.ok("task", "cancel", "b", "--jobs", "none").strip(),
                         f"b is cancelled. Unpin and settle its worker: {WORKER.format('b')}")
        self.ok("task", "cancel", "c", "--jobs", "none")
        # An open failed start keeps the idle worker a unsettled (#602), so close it first.
        self.age_start_trial(minutes=11)
        view = self.ok("show")
        for name in ("a", "b", "c"):
            with self.subTest(name=name):
                self.assertIn(f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                              f"[{name} thread]({WORKER.format(name)})\n", view)

    def test_a_worker_records_its_worktree(self) -> None:
        # The close-out reads the sessions of each worktree, also of a replaced worker (#556).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.assertEqual(self.task("a")["worktrees"], [])
        for path in ("relative/path", "/two\nlines", "/" + "x" * 600):
            with self.subTest(path=path):
                self.refused("task", "start", "a", WORKER.format(1), "--worktree", path,
                             reason="the worktree must be an absolute path of at most 600 characters on one line")
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/a1")
        self.assertEqual(self.events()[-1]["worktree"], "/wt/a1")
        self.refused("task", "worker", "a", WORKER.format(2), reason="--worktree")
        self.ok("task", "worker", "a", WORKER.format(3), "--worktree", "/wt/a3")
        self.refused("task", "worker", "a", WORKER.format(4), "--worktree", "wt", reason="an absolute path")
        self.assertEqual(self.task("a")["worktrees"], ["/wt/a1", "/wt/a3"])
        self.assertEqual(self.events()[-1]["worktree"], "/wt/a3")

    def test_a_worker_link_is_the_t3_link_and_the_lists_print_it_as_a_markdown_link(self) -> None:
        # A lead recorded bare thread IDs, which T3 does not open from the lead thread (#669).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "add", "b", "Fix b")
        refusal = ("the worker link must be the link that delegate_task returns, t3-thread://v2/<environmentId>/"
                   "<threadId>, or the Markdown link around it; got {!r}")
        for value, got in (("thread:delegated-task:abc", "thread:delegated-task:abc"), ("thread-a", "thread-a"),
                           ("https://example.com/thread-a", "https://example.com/thread-a"),
                           ("t3-thread://v2/env", "t3-thread://v2/env"),
                           ("t3-thread://v2/env/thread-a/more", "t3-thread://v2/env/thread-a/more"),
                           ("[Fix a](thread:delegated-task:abc)", "thread:delegated-task:abc")):
            with self.subTest(value=value):
                self.refused("task", "start", "a", value, reason=refusal.format(got))
        bare = "thread:delegated-task:abc"
        self.refused("wait", "Approve it", "--answer-in", bare, reason=refusal.format(bare))
        self.refused("task", "start-failed", "a", bare, reason=refusal.format(bare))
        # The Markdown link around the T3 link is accepted, and the state holds only the URL.
        link = WORKER.format("a")
        self.assertEqual(self.ok("task", "start", "a", f"[Fix a]({link})", "--worktree", "/wt/a").strip(),
                         "a is running. Pin its worker with t3_thread_organize.")
        self.assertEqual((self.task("a")["worker"], self.events()[-1]["worker"]), (link, link))
        self.refused("task", "worker", "a", bare, reason=refusal.format(bare))
        self.assertIn(f"\n- a (batch 1) running, 0 min, 0 min of it waiting on the user: Fix a. Worker: "
                      f"[a thread]({link})\n", self.ok("show"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("wait", "Read the log", "--link", WORKER.format("x"))
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Decisions for you (2):", f"- 1: [a] 1 decision. [a thread]({link})",
            f"- 2: Read the log. [thread]({WORKER.format('x')})"])
        self.ok("task", "cancel", "b")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("done", "1")
        self.assertIn(f"\n- Unpin and settle the worker of a, then run task settled a: [a thread]({link})\n",
                      self.ok("show"))

    def test_a_worker_of_an_older_state_that_is_no_t3_link_prints_as_it_is(self) -> None:
        # A state from before #669 can hold a bare thread ID, which is no link that T3 opens.
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        bare = "thread:delegated-task:abc"
        path = self.folder() / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["tasks"][0]["worker"] = state["items"][0]["link"] = bare
        path.write_text(json.dumps(state), encoding="utf-8")
        view = self.ok("show")
        self.assertIn(f"\n- a (batch 1) running, 0 min, 0 min of it waiting on the user: Fix a. Worker: {bare}\n", view)
        self.assertIn(f"\n- 1: [a] 1 decision. {bare}\n", view)
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("done", "1")
        self.assertIn(f"\n- Unpin and settle the worker of a, then run task settled a: {bare}\n", self.ok("show"))


if __name__ == "__main__":
    unittest.main()
