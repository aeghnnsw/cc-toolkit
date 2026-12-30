"""Checks of task retry of t3_project_lead.py with an injected clock: the bounded retries after a failed run, the
wakes, and the replacement of the worker.
"""

from __future__ import annotations

import datetime
import json
import unittest
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, OTHER, WORKER

START = datetime.datetime(2026, 12, 30, 12, 0, tzinfo=datetime.timezone.utc)
CAPACITY = "Selected model is at capacity. Please try a different model."

OLD_WAKE = "For a wake, send nothing: it is old."


def stamp(time: datetime.datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


class RetryTests(LeadStateTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.env["HOME"] = str(self.tmp / "home")
        self.now = START
        clock = mock.patch("dev_skills_lib.lead.state.utc_now", side_effect=lambda: stamp(self.now))
        clock.start()
        self.addCleanup(clock.stop)
        self.ordinal = 0
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/a1")

    def wait(self, minutes: float) -> None:
        self.now += datetime.timedelta(minutes=minutes)

    def run_args(self, error: str = CAPACITY, lasted: float = 1, thread: int = 1) -> list[str]:
        """Return the options for a run that ended now, in the form that t3_thread_read gives."""
        self.ordinal += 1
        begin = self.now - datetime.timedelta(minutes=lasted)
        return ["--run", f"run:thread:thread-{thread}:ordinal:{self.ordinal}", "--started", f"{stamp(begin)[:-1]}.382Z",
                "--ended", f"{stamp(self.now)[:-1]}.382Z", "--error", error]

    def failed_run(self, *args, **kwargs) -> str:
        return self.ok("task", "retry", "a", *self.run_args(*args, **kwargs))

    def wake_of(self, output: str) -> dict:
        """Return the arguments of schedule_task that the output gives."""
        (line,) = [line for line in output.splitlines() if line.startswith("{")]
        return json.loads(line)

    def exhaust(self, thread: int = 1) -> str:
        """Fail until the retries in a row are used up, and return the last output."""
        for delay in (1, 2, 4, 8, 16):
            self.failed_run(thread=thread)
            self.wait(delay)
            self.assertIn("is due", self.ok("task", "retry", "a"))
            self.wait(1)
        return self.failed_run(thread=thread)

    def test_five_retries_in_a_row_double_their_delay_and_then_another_worker_takes_over(self) -> None:
        for number, delay in enumerate((1, 2, 4, 8, 16), 1):
            output = self.failed_run()
            self.assertIn(f"a: provider retry {number} of 5 in {delay} min", output)
            wake = self.wake_of(output)
            due = stamp(self.now + datetime.timedelta(minutes=delay))
            self.assertEqual(wake["schedule"], {"type": "once", "runAt": due})
            self.assertEqual((wake["bindToCurrentThread"], wake["sendMode"]), (True, "queue"))
            self.assertIn("task retry a", wake["prompt"])
            self.wait(delay)
            self.assertIn(f"a: provider retry {number} of 5 is due", self.ok("task", "retry", "a"))
            self.wait(1)
        output = self.failed_run()
        self.assertIn("a: replacement 1 of 2: 5 retries in a row failed", output)
        self.assertNotIn("schedule_task", output)
        self.assertEqual(json.loads(self.state_text())["items"], [], "a retry or a replacement asks the user nothing")

    def test_a_run_of_30_minutes_starts_the_count_again(self) -> None:
        for lasted, number in ((1, 1), (29, 2), (30, 1), (29.5, 2)):
            with self.subTest(lasted=lasted):
                self.assertIn(f"provider retry {number} of 5", self.failed_run(lasted=lasted))
                self.wait(40)

    def test_the_same_failed_run_counts_once_and_keeps_its_wake(self) -> None:
        run = self.run_args()
        first = self.ok("task", "retry", "a", *run)
        self.wait(0.5)
        again = self.ok("task", "retry", "a", *run)
        # The same clientRequestId makes no second scheduled task.
        self.assertEqual(self.wake_of(again), self.wake_of(first))
        self.wait(1)
        self.assertIn("provider retry 1 of 5 is due", self.ok("task", "retry", "a", *run))
        self.assertEqual(self.task("a")["retry"]["count"], 1)

    def test_an_early_an_old_and_a_repeated_wake_send_nothing_new(self) -> None:
        self.assertIn(OLD_WAKE, self.ok("task", "retry", "a"))
        self.failed_run()
        early = self.ok("task", "retry", "a")
        self.assertIn("not due before 2026-12-30T12:01:00Z", early)
        self.assertNotIn("t3_thread_send", early)
        self.wait(1)
        due = self.ok("task", "retry", "a")
        self.assertIn("When a run is active, or the latest run is not run:thread:thread-1:ordinal:1, send nothing", due)
        self.assertIn(WORKER.format(1), due)
        self.assertIn('clientRequestId "retry-demo-a-20261230T120100Z"', due)
        # T3 takes one message for one clientRequestId, so a repeated wake can print the same again.
        self.assertEqual(self.ok("task", "retry", "a"), due)
        self.wait(1)
        self.failed_run()
        self.assertNotIn("t3_thread_send", self.ok("task", "retry", "a"), "the wake of the first retry came late")

    def test_an_older_run_and_a_run_of_another_thread_are_refused(self) -> None:
        old = self.run_args()
        self.wait(5)
        self.failed_run()
        self.refused("task", "retry", "a", *old, reason="ended before the recorded run")
        self.refused("task", "retry", "a", *self.run_args(thread=2), reason="is no run of the current worker")

    def test_only_a_known_transient_error_enters_the_retry(self) -> None:
        for error in (CAPACITY, "Overloaded", "Request timed out.", "API Error: Connection error.",
                      'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"},'
                      '"request_id":"req_011CiY"}',
                      'API Error: 500 {"type":"error","error":{"type":"api_error","message":"Internal server error"}}',
                      "Rate limit reached. Please try again in 2.5s.", "API Error: Repeated 529 Overloaded errors",
                      "Our servers are currently overloaded. Please try again later.", "stream disconnected before completion",
                      "Connection reset by peer", "unexpected status 503 Service Unavailable, url: "
                      "https://chatgpt.com/backend-api/codex/responses, request id: 0a-1b",
                      "exceeded retry limit, last status: 429 Too Many Requests"):
            with self.subTest(error=error):
                self.wait(60)
                self.assertIn("provider retry 1 of 5", self.failed_run(error, lasted=30))

    def test_each_word_of_the_error_must_be_known(self) -> None:
        """A flag or a limit in new words, and any other text, gets no retry and no new worker."""
        limits = ("You've hit your session limit \u00b7 resets 3pm", "You've hit your usage limit. Try again later.",
                  "You exceeded your current quota, status 429", "429: usage_limit_reached", "429 insufficient_quota",
                  "429 Too Many Requests: weekly limit", "5-hour limit reached (rate_limit_error)",
                  "429 RESOURCE_EXHAUSTED", "Antigravity quota reached")
        flags = ("This request has been flagged for possible cybersecurity risk. Overloaded.",
                 "Claude is unable to respond: this appears to violate our Usage Policy",
                 "400 invalid_request_error: Output blocked by content filtering policy",
                 '400 {"code":"cyber_policy"}', "content_policy_violation", "400 policy violation",
                 "500: response refused by our safeguards")
        unknown = ("Rate limit reached. Try again in 5 days", "403 blocked for security reasons", "Error 403",
                   "bio: stream disconnected", "The build failed in 503 files", "Error: 512 tests failed",
                   "Process exited with code 503", "Approval request timed out", "MCP server error: tool not found",
                   "TypeError: overloaded function", "invalid_request_error: bad input", "API Error: 429",
                   "Turn failed", "503", "...")
        for errors, reason in ((limits, "is a usage limit"), (flags, "is a flag"), (unknown, "is not known")):
            for error in errors:
                with self.subTest(error=error):
                    self.wait(60)
                    self.refused("task", "retry", "a", *self.run_args(error), reason=reason)

    def test_a_flagged_worker_is_not_retried(self) -> None:
        self.ok("task", "flag", "a", "codex", "gpt-6.2-astra")
        self.refused("task", "retry", "a", *self.run_args(), reason="is flagged")

    def test_a_permanent_error_goes_to_another_worker_at_once(self) -> None:
        for error in ("unexpected status 401 Unauthorized", "The model `gpt-9.1` does not exist",
                      "invalid_request_error", "Not logged in \u00b7 Please run /login",
                      "API Error: 529 Overloaded. Not logged in"):
            with self.subTest(error=error):
                self.wait(1)
                output = self.failed_run(error)
                self.assertIn("a: replacement 1 of 2: the error is permanent", output)
                self.assertNotIn("schedule_task", output)

    def test_a_replacement_gives_the_new_worker_the_open_jobs(self) -> None:
        output = self.exhaust()
        for part in ("task_cancel", "tiers choose --move a", "Submit no job again", "--show", WORKER.format(1),
                     "/wt/a1", "task worker a <new link> --worktree <path>", "another machine"):
            self.assertIn(part, output)
        self.assertEqual(self.ok("task", "retry", "a"), output, "a late wake repeats the steps")
        output = self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        self.assertIn(f"Keep the replaced worker {WORKER.format(1)} pinned", output)
        self.assertNotIn("Unpin and settle the replaced worker now", output)
        # An old wake or an old failure does not reach the new worker.
        self.assertIn(OLD_WAKE, self.ok("task", "retry", "a"))
        self.refused("task", "retry", "a", *self.run_args(thread=1), reason="is no run of the current worker")
        self.assertIn("provider retry 1 of 5", self.failed_run(thread=2))
        output = self.ok("task", "verified", "a", "--no-pr", "--decisions", "0", "--result", "Done.")
        self.assertIn(f"Also unpin and settle its replaced worker: {WORKER.format(1)}", output)

    def test_a_cancel_names_the_replaced_worker_too(self) -> None:
        self.exhaust()
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        self.assertIn(f"replaced worker: {WORKER.format(1)}", self.ok("task", "cancel", "a", "--jobs", "stopped"))

    def test_a_third_replacement_waits_on_the_user_once(self) -> None:
        for thread in (1, 2):
            self.failed_run("Not logged in", thread=thread)
            self.ok("task", "worker", "a", WORKER.format(thread + 1), "--worktree", f"/wt/a{thread + 1}")
            self.wait(1)
        run = self.run_args("Not logged in", thread=3)
        output = self.ok("task", "retry", "a", *run)
        self.assertIn("2 replacements", output)
        self.assertNotIn("delegate_task", output)
        self.ok("task", "retry", "a", *run)
        self.ok("task", "retry", "a")
        (item,) = json.loads(self.state_text())["items"]
        self.assertIn("Not logged in", item["text"])

    def test_the_user_can_fix_the_error_for_the_same_worker(self) -> None:
        self.failed_run("Not logged in")
        self.assertIn("task retry a --fixed", self.ok("task", "retry", "a"))
        self.ok("wait", "--task", "a")
        self.assertNotIn("needs another worker", self.ok("start"), "the user has the task")
        self.ok("done", "1")
        self.assertIn("a needs another worker", self.ok("start"))
        output = self.ok("task", "retry", "a", "--fixed")
        self.assertIn("t3_thread_send", output)
        self.assertEqual(self.ok("task", "retry", "a"), output)
        self.assertNotIn("needs another worker", self.ok("start"))
        self.wait(1)
        self.assertIn("provider retry 1 of 5", self.failed_run())
        self.refused("task", "retry", "a", "--fixed", reason="no error that the user fixed")

    def test_a_worker_after_the_users_answer_is_a_replacement_too(self) -> None:
        for thread in (1, 2, 3):
            self.failed_run("Not logged in", thread=thread)
            output = self.ok("task", "worker", "a", WORKER.format(thread + 1), "--worktree", f"/wt/a{thread + 1}")
            self.assertIn(f"Keep the replaced worker {WORKER.format(thread)} pinned", output)
            self.wait(1)

    def test_a_replaced_worker_gets_no_task_again(self) -> None:
        self.failed_run("Not logged in")
        self.refused("task", "worker", "a", WORKER.format(1), "--worktree", "/wt/a1", reason="another thread")
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        self.wait(1)
        self.failed_run("Not logged in", thread=2)
        self.refused("task", "worker", "a", WORKER.format(1), "--worktree", "/wt/a1", reason="never reuse it")
        self.ok("task", "add", "b", "Task b")
        self.refused("task", "start", "b", WORKER.format(1), "--worktree", "/wt/a1", reason="never reuse it")

    def test_a_replacement_stays_on_one_machine(self) -> None:
        self.failed_run("Not logged in")
        self.refused("task", "worker", "a", "t3-thread://v2/other/thread-2", "--worktree", "/wt/a2",
                     reason="another machine")

    def test_a_flag_after_a_retry_ends_the_count_and_settles_the_flagged_worker(self) -> None:
        self.failed_run()
        self.wait(1)
        self.ok("task", "flag", "a", "codex", "gpt-6.2-astra")
        self.assertIn(OLD_WAKE, self.ok("task", "retry", "a"))
        output = self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        self.assertIn("Unpin and settle the replaced worker now", output)
        self.assertNotIn("retry", self.task("a"))

    def test_each_view_shows_the_count_and_a_lost_wake(self) -> None:
        self.assertNotIn("retries", self.ok("start"))
        self.failed_run()
        self.assertIn("a waits until 2026-12-30T12:01:00Z for provider retry 1 of 5: send its worker nothing before",
                      self.ok("start"))
        self.assertIn("Provider retries: 1.", self.ok("show"))
        self.wait(2)
        self.assertIn("Provider retry 1 of 5 of a is due: run task retry a.", self.ok("start"))
        self.ok("task", "retry", "a")
        self.assertNotIn("is due", self.ok("start"))
        self.failed_run("Not logged in")
        self.assertIn("a needs another worker: run task retry a.", self.ok("start"))
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        self.assertIn(f"Provider retries: 1. Replaced workers, pinned until the task ends: {WORKER.format(1)}.",
                      self.ok("show"))

    def test_the_state_survives_a_takeover_of_the_lead(self) -> None:
        self.failed_run()
        self.ok("takeover", thread=OTHER)
        self.wait(1)
        self.assertIn("provider retry 1 of 5 is due", self.ok("task", "retry", "a", thread=OTHER))
        self.refused("task", "retry", "a", reason="owner")

    def test_a_partial_or_a_wrong_record_is_refused(self) -> None:
        run = self.run_args()
        self.refused("task", "retry", "a", *run[:2], reason="give --run, --started, --ended and --error together")
        self.refused("task", "retry", "a", *run[:3], "yesterday", *run[4:], reason="time")
        self.refused("task", "retry", "a", *run[:3], "2026-12-30T12:00:00+05:00", *run[4:], reason="UTC time")
        self.refused("task", "retry", "a", "--run", "run:other:ordinal:3", *run[2:], reason="is no run of the current")
        self.refused("task", "retry", "a", *run[:3], run[5], "--ended", run[3], *run[6:],
                     reason="ended before it started")


if __name__ == "__main__":
    unittest.main()
