"""Check the hook configuration files of every host."""

import json
import re
import shlex
import unittest

from host_config_support import ANTIGRAVITY_HOOKS, CLAUDE_HOOKS, ROOT, configured_hooks


SHELL_TOOLS = {
    CLAUDE_HOOKS: ("Bash", "Monitor"),
    ROOT / "hooks" / "hooks.codex.json": ("Bash", "exec_command"),
    ANTIGRAVITY_HOOKS: ("run_command",),
}
# The flags that make system_notification.py play a sound.
SOUND_FLAGS = {"--success", "--error", "--info", "--attention"}
SHELL_CHECKS = ("safety_guard.py", "pre_git_hook.py", "zsh_traps.py")


class HookConfigTests(unittest.TestCase):
    def test_guard_checks_only_shell_tools_and_post_hook_logs_all_tools(self):
        for path, shell_tools in SHELL_TOOLS.items():
            for script, event, matcher in (
                ("safety_guard.py", "PreToolUse", "|".join(shell_tools)),
                ("post_tool_use.py", "PostToolUse", ".*"),
            ):
                with self.subTest(file=path.relative_to(ROOT), script=script):
                    registrations = [
                        (name, pattern)
                        for name, pattern, command in configured_hooks(path)
                        if script in command
                    ]
                    self.assertEqual(registrations, [(event, matcher)])

    def test_success_chime_runs_only_on_stop(self):
        for path in SHELL_TOOLS:
            with self.subTest(file=path.relative_to(ROOT)):
                notifications = [
                    (event, command)
                    for event, _, command in configured_hooks(path)
                    if "system_notification.py" in command
                ]
                self.assertEqual([event for event, _ in notifications], ["Stop"])
                self.assertIn("--success", shlex.split(notifications[0][1]))

    def test_notification_commands_pass_one_sound_flag(self):
        checked = 0
        for path in SHELL_TOOLS:
            for _, _, command in configured_hooks(path):
                if "system_notification.py" not in command:
                    continue
                checked += 1
                with self.subTest(file=path.relative_to(ROOT), command=command):
                    flags = [
                        token for token in shlex.split(command)
                        if token in SOUND_FLAGS
                    ]
                    self.assertEqual(len(flags), 1, flags)
        self.assertGreater(checked, 0)

    def test_claude_code_shell_checks_match_each_shell_tool(self):
        config = json.loads(CLAUDE_HOOKS.read_text())
        found = set()
        for entry in config["hooks"]["PreToolUse"]:
            for hook in entry["hooks"]:
                for script in SHELL_CHECKS:
                    if script not in hook["command"]:
                        continue
                    found.add(script)
                    for tool in SHELL_TOOLS[CLAUDE_HOOKS]:
                        with self.subTest(script=script, tool=tool):
                            self.assertIsNotNone(
                                re.fullmatch(entry["matcher"], tool), entry["matcher"]
                            )
        self.assertEqual(found, set(SHELL_CHECKS))


if __name__ == "__main__":
    unittest.main()
