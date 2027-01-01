"""Checks of the merge order of t3_project_lead.py: the merge times, the open PRs of one package
(task pr --package), and task later.
"""

from __future__ import annotations

import json
import unittest
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, WORKER, worker_args, words

MERGE_MESSAGE = ('For matt-automode, send "Rebase once if needed. Merge{} when ready. Then run '
                 'matt_automode.py status and follow the remaining steps. Continue with any remaining tickets. '
                 'Run matt_automode.py finish when Next: tells you to."')
# What the next PR of a merge order runs after a rebase that changes only versions and changelog entries (#660).
REBASE_CHECKS = ("After a rebase that changes only versions and changelog entries, it runs only the version script "
                 "and the package validator, or the version and changelog checks of its repository, not the test "
                 "suites; CI runs them.")


def manifest(package: str, host: str, old: str = "1.9.0", new: str = "1.10.0") -> dict:
    return {"filename": f"{package}/.{host}-plugin/plugin.json", "status": "modified",
            "patch": (f'@@ -1,4 +1,4 @@\n {{\n   "name": "{package}",\n'
                      f'-  "version": "{old}"\n+  "version": "{new}"\n }}')}


class MergeOrderTests(LeadStateTestCase):
    def test_missing_package_commands_append_two_prs_that_raise_the_same_version(self) -> None:
        files = [manifest("dev-skills", "claude"), manifest("dev-skills", "codex", "1.10.0", "1.10.1"),
                 manifest("dev-skills", "antigravity", "1.9.0", "1.9.1")]
        self.fake_gh({"files": {"9": [files], "11": [files]}})
        self.ok("init", "demo")
        for name in ("a", "b", "c", "d"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        self.ok("task", "pr", "a", "5", "--package", "dev-skills")
        self.ok("task", "pr", "b", "7", "--package", "dev-skills")
        self.ok("task", "later", "a", "5")
        for name, number in (("c", "9"), ("d", "11")):
            message = self.ok("task", "pr", name, number)
            command = f"task pr {name} {number} --package dev-skills"
            self.assertEqual(message.splitlines(), [f"{name}: PR #{number} is open.",
                                                    f"This PR raises the version of dev-skills. Run {command}"])
            self.ok(*command.split())
        self.assertIn(self.package_line("#7 (b), #5 (a), #9 (c), #11 (d)", "#7", "b"), self.ok("show"))

    def test_recording_requires_one_clear_increase_to_suggest_a_package(self) -> None:
        plugin = manifest("dev-skills", "codex")
        other = manifest("core-hooks", "claude")
        other["patch"] = other["patch"].replace('"version":', '"version" :')
        self.fake_gh({"files": {
            "1": [[{"filename": "README.md", "status": "modified", "patch": "+Documentation"}]],
            "2": [[manifest("dev-skills", "codex", "1.10.0", "1.9.0")]],
            "3": [[plugin], [other]],
            "4": [[manifest("bad name", "claude")]],
            "5": {"error": "offline"},
            "6": [[{**plugin, "patch": None}]],
            "7": [[{**plugin, "patch": plugin["patch"].replace('  "version"', '    "version"')}]],
        }})
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args("a"))
        for number in range(1, 8):
            with self.subTest(number=number):
                self.assertEqual(self.ok("task", "pr", "a", str(number)).strip(), f"a: PR #{number} is open.")

    def test_the_pr_step_gives_the_worker_the_next_ticket_or_finish_after_a_merge(self) -> None:
        self.assertIn(MERGE_MESSAGE.format(""), words(self.ok("pr")))

    def test_merge_order_follows_the_merge_times(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args(1))
        self.ok("task", "pr", "a", "9")
        self.ok("task", "pr", "a", "3")
        self.ok("task", "merged", "a", "9", "abcdef1")
        state = json.loads(self.state_text())
        state["tasks"][0]["prs"][0]["merged"] = "2026-01-01T00:00:00Z"
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.ok("task", "merged", "a", "3", "abcdef2")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        self.assertIn("Merged PRs in merge order: #9, #3", self.ok("closeout"))

    def test_close_out_follows_the_recorded_order_when_two_merges_share_a_second(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args(1))
        self.ok("task", "pr", "a", "3")
        self.ok("task", "pr", "a", "9")
        with mock.patch("dev_skills_lib.lead.state.utc_now", return_value="2026-12-11T11:59:00Z"):
            self.ok("task", "merged", "a", "9", "abcdef1")
            self.ok("task", "merged", "a", "3", "abcdef2")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        closeout = self.ok("closeout")
        self.assertIn("Merged PRs in merge order: #9, #3", closeout)
        self.assertIn("Post on PR #3 with the first line '## Navigation retrospective for batch 1'.", closeout)
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close", "Close batch 1", "--kind", "closeout")
        self.ok("task", "start", "close", *worker_args(2))
        self.publish_retro(9)
        self.refused("task", "verified", "close", "--result", "Passed.",
                     "--decisions", "0", "--no-pr", reason="PR #3")
        self.publish_retro(3)
        self.ok("task", "verified", "close", "--result", "Passed.", "--decisions", "0", "--no-pr")

    def package_line(self, order: str, first: str, task: str, skipped: str = "") -> str:
        """Return the due line of the merge order of the package dev-skills (#660), whose first PR `first` is
        of `task`; `skipped` names the PRs before it whose tasks wait on the user (#1145)."""
        waits = ""
        if skipped:
            waits = (f"{skipped} waits on the user, so it merges later. " if "," not in skipped
                     else f"{skipped} wait on the user, so they merge later. ")
        return (f"- Merge order of dev-skills: {order}. {waits}Resume only the worker of {first}, "
                f"[{task} thread]({WORKER.format(task)}), to merge; the others do not rebase until their turn. "
                f"{REBASE_CHECKS} {MERGE_MESSAGE.format(' PR ' + first)} For a PR that cannot merge now, "
                "run task later <name> <number>.")

    def test_the_open_prs_of_one_package_merge_in_the_order_recorded(self) -> None:
        # Each merge of a PR that raises a package version made the other PRs of that package conflict, and
        # each of them rebased and ran CI again (#660).
        self.ok("init", "demo")
        for name in ("a", "b", "c", "d"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        self.assertEqual(self.ok("task", "pr", "a", "5", "--package", "dev-skills").strip(),
                         "a: PR #5 is open. Merge order of dev-skills: #5 (a).")
        self.assertEqual(self.events()[-1]["package"], "dev-skills")
        # A package with one open PR has no merge-order line.
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "pr", "b", "7", "--package", "dev-skills").strip(),
                         "b: PR #7 is open. Merge order of dev-skills: #5 (a), #7 (b).")
        # PRs without --package have no merge order.
        self.assertEqual(self.ok("task", "pr", "c", "9").strip(), "c: PR #9 is open.")
        self.ok("task", "pr", "d", "11")
        self.assertEqual([pr for task in ("a", "b", "c") for pr in self.task(task)["prs"]], [
            {"number": 5, "commit": None, "merged": None, "package": "dev-skills", "place": 1},
            {"number": 7, "commit": None, "merged": None, "package": "dev-skills", "place": 2},
            {"number": 9, "commit": None, "merged": None}])
        self.assertEqual(json.loads(self.state_text())["next_place"], 3)
        view = self.ok("show")
        self.assertIn(f"\n{self.package_line('#5 (a), #7 (b)', '#5', 'a')}\n", view)
        self.assertEqual(view.count("Merge order of"), 1)
        self.refused("task", "pr", "c", "13", "--package", "two words",
                     reason="a package name has letters, digits, and . _ @ / -, at most 64 characters")
        self.assertEqual(self.ok("task", "merged", "a", "5", "abcdef1").strip(),
                         "a: PR #5 merged; the task is merged. Next in the merge order of dev-skills: #7 (b). Resume "
                         f"only its worker, [b thread]({WORKER.format('b')}), to rebase once and merge; the others "
                         f"wait. {REBASE_CHECKS} {MERGE_MESSAGE.format(' PR #7')}")
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "merged", "b", "7", "abcdef2").strip(), "b: PR #7 merged; the task is merged.")
        self.assertEqual(self.ok("task", "merged", "c", "9", "abcdef3").strip(), "c: PR #9 merged; the task is merged.")

    def test_task_later_moves_an_open_pr_to_the_end_of_its_merge_order(self) -> None:
        # A PR that cannot merge now, such as one that waits on the user, lets the next PR merge (#660).
        self.ok("init", "demo")
        for name in ("a", "b", "c", "d"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
        for name, number in (("a", "5"), ("b", "7"), ("c", "9")):
            self.ok("task", "pr", name, number, "--package", "dev-skills")
        self.ok("task", "pr", "d", "11")
        self.assertEqual(self.ok("task", "later", "a", "5").strip(),
                         "PR #5 is last in the merge order of dev-skills: #7 (b), #9 (c), #5 (a).")
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "task", "pr", "package", "to")},
                         {"command": "task later", "task": "a", "pr": 5, "package": "dev-skills", "to": "last"})
        self.assertIn(f"\n{self.package_line('#7 (b), #9 (c), #5 (a)', '#7', 'b')}\n", self.ok("show"))
        self.refused("task", "later", "d", "11", reason="PR #11 has no package, so it has no merge order; add it "
                                                         "with task pr d 11 --package <name>")
        # A PR recorded without a package joins the end of the merge order.
        self.assertEqual(self.ok("task", "pr", "d", "11", "--package", "dev-skills").strip(),
                         "d: PR #11 is in the merge order of dev-skills: #7 (b), #9 (c), #5 (a), #11 (d).")
        self.refused("task", "pr", "d", "11", "--package", "dev-skills", reason="not a new positive PR number")
        self.refused("task", "pr", "d", "11", reason="not a new positive PR number")
        self.refused("task", "later", "a", "6", reason="PR #6 is not an open PR of a")
        self.refused("task", "later", "missing", "5", reason="no task named missing")
        self.assertIn("Next in the merge order of dev-skills: #9 (c).", self.ok("task", "merged", "b", "7", "abcdef1"))
        self.refused("task", "later", "b", "7", reason="PR #7 is not an open PR of b")

    def test_the_due_line_skips_a_pr_whose_task_waits_on_the_user(self) -> None:
        # In batch 31, PR #1132 was green for three days behind PRs whose tasks waited on the user (#1145).
        self.ok("init", "demo")
        for name, number in (("a", "5"), ("b", "7"), ("c", "9")):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
            self.ok("task", "pr", name, number, "--package", "dev-skills")
        order = "#5 (a), #7 (b), #9 (c)"
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertIn(f"\n{self.package_line(order, '#7', 'b', skipped='#5 (a)')}\n", self.ok("show"))
        self.ok("wait", "--task", "b", "--decisions", "1")
        self.assertIn(f"\n{self.package_line(order, '#9', 'c', skipped='#5 (a), #7 (b)')}\n", self.ok("show"))
        # When every PR waits on the user, the line names the first one, as before.
        self.ok("wait", "--task", "c", "--decisions", "1")
        self.assertIn(f"\n{self.package_line(order, '#5', 'a')}\n", self.ok("show"))

    def test_a_pr_of_a_cancelled_task_has_no_place_in_the_merge_order(self) -> None:
        self.ok("init", "demo")
        for name, number in (("a", "5"), ("b", "7"), ("c", "9")):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, *worker_args(name))
            self.ok("task", "pr", name, number, "--package", "dev-skills")
        self.ok("task", "cancel", "a", "--jobs", "none")
        # The settle changes the state of the cancelled task, and its PR must stay out.
        for command in (None, ("task", "settled", "a")):
            with self.subTest(command=command):
                if command:
                    self.ok(*command)
                self.assertIn(f"\n{self.package_line('#7 (b), #9 (c)', '#7', 'b')}\n", self.ok("show"))
                self.refused("task", "later", "a", "5", reason="PR #5 is not an open PR of a")
        self.ok("task", "cancel", "b", "--jobs", "none")
        self.ok("task", "settled", "b")
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "merged", "c", "9", "abcdef1").strip(), "c: PR #9 merged; the task is merged.")


if __name__ == "__main__":
    unittest.main()
