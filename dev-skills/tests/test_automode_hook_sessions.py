"""Checks of the session records of matt_automode_hook.py, the reminder after a compaction or a resume,
and the verify line of status without a session record.

- the session record and the reminder after a compaction or a resume;
- `status` shows the gates part, and "not checked" without a session record;
"""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from matt_automode_hook_support import SCRIPT, SESSION, SETTINGS, AutomodeHookCase


class SessionRecordTests(AutomodeHookCase):
    # Session record and reminder.

    def test_status_records_the_session_and_a_compaction_gets_a_reminder(self):
        self.start()
        first = self.status()

        result = self.hook({"hook_event_name": "SessionStart", "source": "compact"})

        self.assertTrue((self.state_dir / SESSION).is_file())
        self.assertEqual([entry["session"] for entry in self.state()["sessions"]], [SESSION])
        context = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "SessionStart")
        self.assertIn(f'python3 "{SCRIPT}" status', context["additionalContext"])
        self.assertIn("Hook: 1 session record(s) of the Claude Code hook", first)
        self.assertNotIn("Verify: not checked", first)

    def test_a_session_without_a_record_gets_no_reminder_and_no_check(self):
        self.run_script("init", "demo")
        self.mode("off")
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)

        reminder = self.hook({"hook_event_name": "SessionStart", "source": "resume"})
        merge = self.merge(head)

        self.assertEqual((reminder.stdout, merge.stdout, merge.stderr), ("", "", ""))
        self.assertFalse(self.state_dir.exists())
        self.assertIn("Verify: not checked (no session of this run has a session record", self.status())

    def test_a_copy_of_the_step_script_records_no_session(self):
        copy = self.tmp / "copy" / "matt_automode.py"
        copy.parent.mkdir()
        shutil.copy(SCRIPT, copy)
        self.run_script("init", "demo")

        self.shell(f'python3 "{copy}" status')

        self.assertFalse((self.state_dir / SESSION).exists())

    def test_a_run_of_another_thread_is_not_checked(self):
        owner = dict(self.env, T3CODE_THREAD_ID="thread-1")
        self.start(env=owner)
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)

        self.merge(head, env=dict(self.env, T3CODE_THREAD_ID="thread-2"))
        blocked = self.merge(head, env=owner, code=2)

        self.assertIn("gate settings file", blocked.stderr)

    def test_two_runs_in_one_session_keep_their_own_checks(self):
        self.start()
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", "-b", "other", str(other))
        other = other.resolve()
        self.run_script("init", "second", cwd=other)
        self.shell(f'python3 "{SCRIPT}" status', cwd=other)
        (other / "b.py").write_text("b = 1\n")
        self.git("add", "b.py", cwd=other)
        self.git("commit", "-q", "-m", "b", cwd=other)
        head = self.git("rev-parse", "HEAD", cwd=other)

        self.verify_started(cwd=other)
        self.merge(head, cwd=other)

        self.assertEqual((self.state().get("merge_checks", []), self.state().get("verify_runs", [])), ([], []))
        self.assertEqual(self.state(other)["merge_checks"][-1]["head"], head)
        self.assertEqual(len(self.state(other)["verify_runs"]), 1)

    def test_status_without_a_session_record_says_not_checked_also_without_a_default_branch(self):
        self.run_script("init", "demo")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")

        self.assertIn("Verify: not checked", self.status())

    # A work tree whose path ends in a space (#838).

    def move_to_a_path_that_ends_in_a_space(self) -> Path:
        """Move the work repository to <tmp>/repo , make another repository at <tmp>/repo, and return the move."""
        spaced = self.repo.with_name("repo ")
        self.repo.rename(spaced)
        self.git("init", "-q", "-b", "master", str(self.repo), cwd=self.tmp)
        self.repo = spaced
        return spaced

    def test_init_and_status_use_a_work_tree_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the
        # path (#838). Beside it, <tmp>/repo is a repository with no run.
        spaced = self.move_to_a_path_that_ends_in_a_space()

        init = self.run_script("init", "demo", "--issue", "7")
        status = self.run_script("status")

        folder = f"{spaced.parent}/repo /.scratch/7-demo"
        self.assertEqual(init.stdout.splitlines()[1:3], ["Ignore: Git ignores .scratch/ (.gitignore:1:.scratch/)",
                                                         f"Planning folder: {folder} (created)"])
        self.assertTrue(status.stdout.splitlines()[1].startswith(f"Run: demo   Folder: {folder}   Owner: none   "),
                        status.stdout)

    def test_a_step_in_a_work_tree_whose_path_ends_in_a_space_records_that_work_tree(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the
        # path (#838). Beside it, <tmp>/repo is another repository.
        spaced = self.move_to_a_path_that_ends_in_a_space()

        self.shell(f'python3 "{SCRIPT}" status')

        record = json.loads((self.state_dir / SESSION).read_text())
        self.assertEqual(record, {"session": SESSION, "tops": [f"{spaced.parent}/repo "]})


if __name__ == "__main__":
    unittest.main()
