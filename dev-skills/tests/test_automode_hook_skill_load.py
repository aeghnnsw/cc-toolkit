"""Checks of the skill-load line of matt_automode_hook.py: a Skill tool call or a typed command of
matt-automode gets one line of context that names the init or status command of the step script.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest

from matt_automode_hook_support import SCRIPT, SETTINGS, AutomodeHookCase


class SkillLoadTests(AutomodeHookCase):
    def load_skill(self, name: object = "dev-skills:matt-automode", success: bool = True,
                   **kwargs) -> subprocess.CompletedProcess[str]:
        return self.hook({"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": name},
                          "tool_response": {"success": success, "commandName": name}}, **kwargs)

    def context(self, result: subprocess.CompletedProcess[str], event: str = "PostToolUse") -> str:
        """Return the one line of context that the hook adds, and check its form."""
        self.assertEqual(result.stderr, "")
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(set(output), {"hookEventName", "additionalContext"})
        self.assertEqual(output["hookEventName"], event)
        self.assertNotIn("\n", output["additionalContext"])
        return output["additionalContext"]

    # The line when a session loads the skill (#767).

    def test_loading_the_skill_without_a_run_names_init_then_status(self):
        line = self.context(self.load_skill())

        self.assertIn(f"no automode run is open in {self.repo}", line)
        self.assertIn(f'Run python3 "{SCRIPT}" init <slug> from the checkout where the session started, then '
                      f'python3 "{SCRIPT}" status', line)
        self.assertFalse(self.state_dir.exists())
        self.assertEqual(list(self.repo.glob(".scratch/*/automode.json")), [])

    def test_loading_the_skill_with_an_open_run_names_status(self):
        self.run_script("init", "demo")

        line = self.context(self.load_skill("matt-automode"))

        self.assertIn("the automode run demo is open in ", line)
        self.assertIn(f'Run python3 "{SCRIPT}" status', line)
        self.assertNotIn("init", line)
        self.assertFalse(self.state_dir.exists())
        self.assertNotIn("sessions", self.state())

    def test_a_typed_skill_command_gets_the_line(self):
        result = self.hook({"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command",
                            "command_name": "dev-skills:matt-automode", "command_args": "fix #1",
                            "command_source": "plugin", "prompt": "/dev-skills:matt-automode fix #1"})

        self.assertIn("init <slug>", self.context(result, "UserPromptExpansion"))

    def test_where_the_hook_cannot_tell_the_line_names_status(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.run_script("init", "demo")
        (folder,) = self.repo.glob(".scratch/*/automode.json")
        second = self.repo / ".scratch" / "20000101-copy"
        second.mkdir()
        shutil.copy(folder, second / "automode.json")

        for cwd in (outside, self.repo):
            with self.subTest(cwd=cwd):
                line = self.context(self.load_skill(cwd=cwd))
                self.assertIn(f'run python3 "{SCRIPT}" status from the checkout where the session started', line)
                self.assertNotIn("init <slug>", line)

    def test_no_line_for_a_failed_call_another_name_or_another_event(self):
        for name in ("Dev-Skills:Matt-Automode", "matt-automode-x", "other:matt-automode", " matt-automode",
                     "dev-skills:matt-automode ", "verify", None, ["matt-automode"]):
            with self.subTest(name=name):
                self.assertEqual(self.load_skill(name).stdout, "")
        self.assertEqual(self.load_skill(success=False).stdout, "")
        pre = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Skill",
                         "tool_input": {"skill": "dev-skills:matt-automode"}})
        typed = self.hook({"hook_event_name": "UserPromptExpansion", "command_name": "other:matt-automode",
                           "command_source": "plugin"})
        self.assertEqual((pre.stdout, typed.stdout), ("", ""))

    def test_the_line_changes_no_merge_check_in_a_recorded_session(self):
        self.start()
        sessions = self.state()["sessions"]

        line = self.context(self.load_skill())
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)
        blocked = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                             "tool_input": {"command": f"gh pr merge 5 --squash --match-head-commit {head}",
                                            "skill": "dev-skills:matt-automode"}}, code=2)

        self.assertIn("the automode run demo is open", line)
        self.assertEqual(self.state()["sessions"], sessions)
        self.assertIn("the PR changes the gate settings file", blocked.stderr)


if __name__ == "__main__":
    unittest.main()
