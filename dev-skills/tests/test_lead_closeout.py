"""Checks of the close-out of a batch in t3_project_lead.py: the settles before the close-out, and the
cleanup line of closeout with the worktrees of the settled workers.
"""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from t3_project_lead_support import BATCH_ONE_RECORD, LeadStateTestCase, WORKER, worker_args, words

# The cleanup line of the close-out brief (#820). The cleanup plan sees only top-level T3 threads, so the close-out
# worker keeps each worktree of an unsettled T3 thread, also of a delegate_task thread. repo-cleanup --ended drops
# the session-log protection of each worktree on the list: each task that records it is settled.
T3_CHECK = ('Cleanup line: "After the retrospective, run t3_thread_list with includeSubagents true and settled false, '
            "and read the worktreePath of each listed thread with t3_thread_read and limit 1. Remove no linked "
            "worktree that such a thread uses, and nothing in it: report it as kept. If a worktree is already gone, "
            "report it and go on. If a question about its files is still open, drop the question.")
NO_ENDED = T3_CHECK + ' Run repo-cleanup."'
# The hook logs and planning folders of merged or accepted tasks need no question (#1191).
FINISHED = (" Then, in each of these worktrees of merged or accepted tasks that no such thread uses ({}), list the "
            "content of logs/ and of the planning folder under .scratch/. Without asking, delete logs/ when it holds "
            "only ignored hook logs, such as post_tool_use.jsonl and hook_errors.log, and the planning folder when it "
            "holds only planning files. Otherwise keep the folder and ask.")
ENDED = " Run repo-cleanup with --ended <path> for each path of this list that no such thread uses: "
# What closeout prints in place of the cleanup line while a worker of the batch has a settle due.
SETTLE_FIRST = ("Cleanup line: none until the settles. Settle the workers of {} as the due lines say, then run "
                "t3_project_lead.py closeout again.")


def ended_line(*paths: Path, finished: tuple[Path, ...] | None = None) -> str:
    """Return the cleanup line for `paths`; `finished` are those whose logs and planning folders need no question."""
    finished = paths if finished is None else finished
    return (T3_CHECK + (FINISHED.format(" ".join(map(str, finished))) if finished else "")
            + ENDED + " ".join(map(str, paths)) + '"')


class CloseoutTests(LeadStateTestCase):
    def merged_task_in_worktree(self, name: str, pr: str, batch: str = "1") -> Path:
        """Run merged_task with a worker in a new linked worktree, and return the worktree path."""
        path = self.worktree(f"wt-{name}")
        self.merged_task(name, pr, batch, worktree=str(path))
        return path

    def cleanup_line(self) -> str:
        """Return the one cleanup line that closeout prints for the close-out brief."""
        (line,) = [line for line in self.ok("closeout").splitlines() if line.startswith("Cleanup line:")]
        return words(line)

    def plan_second_close_out(self) -> None:
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", *worker_args("close-1"))
        self.merged_task("b", "6", batch="2")
        self.ok("task", "settled", "b")
        self.ok("task", "add", "close-2", "Close out batch 2", "--kind", "closeout")

    def test_a_draft_and_a_newer_record_on_another_pr_cannot_close_the_batch(self) -> None:
        self.plan_second_close_out()
        body = BATCH_ONE_RECORD
        (self.folder() / "draft.md").write_text(body, encoding="utf-8")
        newer = body.replace("batch 1", "batch 2").replace("11:59", "12:59")
        self.fake_gh({"comments": {6: [[{"body": newer}]]}})
        verify = ("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.refused(*verify, reason="PR #5")
        self.fake_gh({"comments": {5: [[{"body": "Looks good."}], [{"body": body}]], 6: [[{"body": newer}]]}})
        self.assertIn("Batch 1 is closed out", self.ok(*verify))

    def test_only_a_complete_record_for_this_batch_counts(self) -> None:
        self.plan_second_close_out()
        heading = "## Navigation retrospective for batch 1"
        coverage = "**Session coverage:** " + "a" * 64
        cutoff = "**Reviewed through:** 2026-12-11T11:59:50Z"
        body = f"{heading}\r\n\r\n{coverage}\r\n{cutoff}\r\n\r\nNo findings."
        verify = ("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        for comments in ([body.replace("batch 1", "batch 10")], [heading, cutoff],
                         [body.replace("2026", "２０２６")], [body.replace("12-11", "11-31")], ["Draft:\n" + body],
                         [heading + "\n## Navigation retrospective for batch 2\n" + cutoff]):
            with self.subTest(comments=comments):
                self.fake_gh({"comments": {5: [[{"body": text} for text in comments]]}})
                self.refused(*verify, reason="PR #5")
        self.fake_gh({"comments": {5: [[{"body": body}]]}})
        self.assertIn("Batch 1 is closed out", self.ok(*verify))

    def test_a_failed_lookup_keeps_the_close_out_open_even_when_it_made_a_pr(self) -> None:
        self.plan_second_close_out()
        self.ok("task", "pr", "close-1", "7")
        self.ok("task", "merged", "close-1", "7", "abcdef2")
        for response in ({"error": "offline"}, "invalid", [[{"body": None}]]):
            with self.subTest(response=response):
                self.fake_gh({"comments": {7: response}})
                self.refused("task", "verified", "close-1", "--result", "Passed.",
                             "--decisions", "1", reason="PR #7")

    def test_a_close_out_waits_until_the_running_close_out_is_verified(self) -> None:
        self.plan_second_close_out()
        self.refused("task", "start", "close-2", WORKER.format("close-2"),
                     reason="close-2 waits for close-1 to finish its retrospective")
        self.assertNotIn("close-2 is ready to start", self.ok("start"))
        self.publish_retro(5)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn("close-2 is ready to start", self.ok("start"))
        self.ok("task", "start", "close-2", *worker_args("close-2"))

    def test_settling_names_only_remaining_settles_then_the_closeout_step(self) -> None:
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.merged_task("b", "6")
        self.merged_task("c", "7", batch="2")
        partial = self.ok("task", "settled", "a")
        self.assertIn("then run task settled b:", partial)
        self.assertNotIn("task settled a", partial)
        self.assertNotIn("Batch 2", partial)
        final = self.ok("task", "settled", "b", "c")
        self.assertIn("Batch 1: every task is verified; merged PRs #5 #6. Run t3_project_lead.py closeout.", final)
        self.assertIn("Batch 2: every task is verified; merged PRs #7. Run t3_project_lead.py closeout.", final)
        self.assertNotIn("task settled", final)

    def test_a_blocked_close_out_still_lists_the_settle_until_the_other_finishes(self) -> None:
        self.plan_second_close_out()
        self.ok("task", "add", "check", "Check b", "--kind", "check", "--of", "b", "--batch", "2")
        self.ok("task", "start", "check", *worker_args("check"))
        verified = self.ok("task", "verified", "check", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn("then run task settled check:", verified)
        self.assertNotIn("closeout", verified)
        self.assertNotIn("closeout", self.ok("task", "settled", "check"))
        self.publish_retro(5)
        output = self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.assertIn("close-2 is ready to start: run t3_project_lead.py closeout for it now.", output)
        self.assertEqual(output.count("t3_project_lead.py closeout"), 1)

    def test_a_close_out_with_an_open_pr_blocks_the_next_until_cancelled(self) -> None:
        self.plan_second_close_out()
        self.ok("task", "pr", "close-1", "7")
        self.refused("task", "start", "close-2", WORKER.format("close-2"),
                     reason="close-2 waits for close-1 to finish its retrospective")
        self.ok("task", "cancel", "close-1", "--jobs", "none")
        self.ok("task", "start", "close-2", *worker_args("close-2"))

    def test_the_lead_settles_a_batch_before_its_close_out_and_names_the_ended_worktrees(self) -> None:
        # R2-1 of #820: the lead settles the workers of a done batch before its close-out. A close-out that ran while
        # each worker was unsettled and pinned could not tell a finished worker from one that still worked (#744).
        self.ok("init", "demo")
        paths = [self.merged_task_in_worktree(name, str(number)) for number, name in enumerate("abc", 5)]
        view = self.ok("show")
        for name in "abc":
            with self.subTest(name=name):
                self.assertIn(f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                              f"[{name} thread]({WORKER.format(name)})\n", view)
        self.assertIn("- Batch 1: every task is verified; merged PRs #5 #6 #7. Settle its workers that the due lines "
                      "below name, then run t3_project_lead.py closeout.", words(view))
        # A list from before the settles would leave out the batch's worktrees, so closeout prints none.
        self.assertIn(SETTLE_FIRST.format("a, b, c"), words(self.ok("closeout")))
        self.ok("task", "settled", "a", "b")
        self.refused("task", "add", "close-1", "Close out batch 1", "--kind", "closeout",
                     reason="batch 1 has a settle due for c: unpin and settle each worker that a due line lists")
        self.ok("task", "settled", "c")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), ended_line(*paths))

    def test_a_worker_that_waits_on_the_user_keeps_its_worktree(self) -> None:
        # R2-2 of #820: a verified worker whose item waits on the user (#744) has no settle due line, so
        # the close-out may start, and the list leaves out its worktree.
        self.ok("init", "demo")
        self.merged_task_in_worktree("a", "5")
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn("settle the worker of a", self.ok("show"))
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), NO_ENDED)

    def test_a_worktree_that_a_running_task_shares_stays_off_the_list(self) -> None:
        # R2-3 of #820: a worktree that a running task shares stays off the list. b reuses the thread and worktree of a.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format("a"))
        self.assertEqual(self.task("b")["worktrees"], [str(path)])
        self.ok("task", "settled", "a")
        self.assertEqual(self.cleanup_line(), NO_ENDED)

    def test_the_close_out_worktree_is_on_the_next_list_after_its_settle(self) -> None:
        # R2-4 of #820: the close-out worker's own worktree is off its own list, and on the next list after its settle.
        self.ok("init", "demo")
        first = self.merged_task_in_worktree("a", "5")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        close = self.worktree("wt-close-1")
        self.ok("task", "start", "close-1", WORKER.format("close-1"), "--worktree", str(close))
        self.assertEqual(self.cleanup_line(), ended_line(first))
        self.publish_retro(5)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "close-1")
        second = self.merged_task_in_worktree("b", "6", batch="2")
        self.ok("task", "settled", "b")
        self.assertEqual(self.cleanup_line(), ended_line(first, close, second))
        # R2-9: only a settled worker is never reused.
        self.ok("task", "add", "c", "Task c")
        self.refused("task", "start", "c", WORKER.format("a"),
                     reason=f"{WORKER.format('a')} is the settled worker of a; never reuse a settled worker")

    def test_a_settle_given_to_the_user_keeps_the_worktree_until_done(self) -> None:
        # R2-5 of #820: a settle that T3 refused and the lead gave to the user keeps the worktree off the list
        # until done.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("wait", "T3 refused the settle.", "--settles", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), NO_ENDED)
        self.ok("done", "1")
        self.assertEqual(self.cleanup_line(), ended_line(path))

    def test_a_worker_kept_for_a_failed_start_does_not_hold_the_close_out(self) -> None:
        # R2-6 of #820: while a failed thread start is open, the lead keeps its idle workers for the next tasks
        # (#602), so no due line settles them, and their worktrees stay off the list.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start-failed", "b")
        idle = f"Idle workers: [idle worker 1]({WORKER.format('a')})."
        view = words(self.ok("start"))
        self.assertNotIn("settle the worker of a", view)
        self.assertIn(idle, view)
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1")
        self.ok("task", "start", "close-1", *worker_args("close-1"))
        self.assertEqual(self.cleanup_line(), NO_ENDED)
        # R2-9: a started close-out removes no worktree of an unsettled worker, so the worker stays idle and
        # takes the next task.
        self.assertIn(idle, words(self.ok("start")))
        self.ok("task", "start", "b", WORKER.format("a"))
        self.assertEqual(self.task("b")["worktrees"], [str(path)])

    def test_the_list_keeps_settled_worktrees_of_earlier_batches_that_git_still_lists(self) -> None:
        # R2-7 of #820: a kept worktree comes back on the next list, and a removed one does not.
        self.ok("init", "demo")
        first = self.merged_task_in_worktree("a", "5")
        gone = self.merged_task_in_worktree("g", "6")
        self.ok("task", "settled", "a", "g")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", *worker_args("close-1"))
        self.publish_retro(6)
        self.ok("task", "verified", "close-1", "--result", "Passed.", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "close-1")
        subprocess.run(["git", "worktree", "remove", str(gone)], cwd=self.repo, env=self.env, check=True)
        # A task can record its worktree by another path, such as a symbolic link; the list gives Git's path.
        second = self.worktree("wt-b")
        (self.tmp / "link-b").symlink_to(second)
        self.merged_task("b", "7", batch="2", worktree=str(self.tmp / "link-b"))
        self.ok("task", "settled", "b")
        self.assertEqual(self.cleanup_line(), ended_line(first, second))

    def test_the_logs_of_a_cancelled_task_still_need_a_question(self) -> None:
        self.ok("init", "demo")
        done = self.merged_task_in_worktree("a", "5")
        dropped = self.worktree("wt-b")
        self.ok("task", "add", "b", "Task b", "--batch", "1")
        self.ok("task", "start", "b", WORKER.format("b"), "--worktree", str(dropped))
        self.ok("task", "cancel", "b", "--jobs", "none")
        self.ok("task", "settled", "a", "b")
        self.assertEqual(self.cleanup_line(), ended_line(done, dropped, finished=(done,)))

    def test_logs_stay_while_a_retrospective_of_their_batch_can_be_due(self) -> None:
        # Two batches wait for a close-out, and the line does not know which of them this brief is for.
        self.ok("init", "demo")
        first = self.merged_task_in_worktree("a", "5")
        second = self.merged_task_in_worktree("b", "6", batch="2")
        self.ok("task", "settled", "a", "b")
        self.assertEqual(self.cleanup_line(), ended_line(first, second, finished=()))
        # A new task opens batch 2 again, so its retrospective is still due.
        self.ok("task", "add", "c", "Task c", "--batch", "2")
        self.assertEqual(self.cleanup_line(), ended_line(first, second, finished=(first,)))

    def test_the_shared_logs_of_the_main_checkout_still_need_a_question(self) -> None:
        self.ok("init", "demo")
        linked = self.merged_task_in_worktree("a", "5")
        self.merged_task("b", "6", worktree=str(self.repo))
        self.ok("task", "settled", "a", "b")
        self.assertEqual(self.cleanup_line(), ended_line(linked, self.repo, finished=(linked,)))

    def test_evidence_without_a_saved_copy_keeps_its_worktree_off_the_list(self) -> None:
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "settled", "a")
        self.ok("wait", "Choose a plan.")
        (path / "plan.md").write_text("Plan.", encoding="utf-8")
        self.ok("task", "evidence", "a", "1", "plan.md")
        self.assertEqual(self.cleanup_line(), ended_line(path, finished=()))

    def test_a_close_out_started_before_the_settles_lists_none_of_its_worktrees(self) -> None:
        # R2-8 of #820: a close-out that started while the workers of its batch were not settled lists none of them.
        self.ok("init", "demo")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "start", "close-1", *worker_args("close-1"))
        closeout = words(self.ok("closeout"))
        self.assertIn(SETTLE_FIRST.format("a"), closeout)
        self.assertNotIn("Cleanup line: \"", closeout)
        self.ok("task", "settled", "a")
        self.assertEqual(self.cleanup_line(), ended_line(path))


if __name__ == "__main__":
    unittest.main()
