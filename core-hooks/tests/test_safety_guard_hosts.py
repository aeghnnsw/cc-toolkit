"""Safety guard tests of the host input: the Codex `exec_command` and Grok
payloads, the Claude Code Monitor tool, and the Codex hook matcher."""

import json
import unittest

from safety_guard_support import CODEX_HOOKS, HOME_RM, SafetyGuardTestCase, run_hook


class SafetyGuardHostTests(SafetyGuardTestCase):
    def test_blocks_dangerous_codex_exec_command_rm(self):
        self.assert_blocked(
            "rm -rf *",
            "wildcard rm target",
        )

    def test_monitor_command_gets_the_bash_result(self):
        # The Claude Code Monitor tool runs its `command` as a shell script
        # (#527). The guard only reads the text; no command runs.
        for command, status in (
            ("rm -rf /var", 2),
            ("rm -rf /var/log/example", 0),
            (HOME_RM, 2),
            ("env", 2),
            ("rm -rf build", 0),
        ):
            results = {
                tool: run_hook({
                    "hook_event_name": "PreToolUse",
                    "tool_name": tool,
                    "tool_input": {"command": command},
                })
                for tool in ("Bash", "Monitor")
            }
            with self.subTest(command=command):
                monitor, bash = results["Monitor"], results["Bash"]
                self.assertEqual(monitor.returncode, status, monitor.stderr)
                self.assertEqual(
                    (monitor.returncode, monitor.stdout, monitor.stderr),
                    (bash.returncode, bash.stdout, bash.stderr),
                )

    def test_allows_monitor_without_a_command(self):
        result = run_hook({
            "hook_event_name": "PreToolUse",
            "tool_name": "Monitor",
            "tool_input": {
                "ws": {"url": "wss://events.example.invalid/stream"},
                "description": "events",
                "timeout_ms": 1000,
            },
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def test_blocks_dangerous_grok_rm(self):
        result = run_hook(
            {
                "hookEventName": "PreToolUse",
                "toolName": "run_terminal_command",
                "toolInput": {"command": "rm -rf *"},
            }
        )

        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Reason: wildcard rm target", result.stderr)

    def test_allows_safe_grok_rm(self):
        result = run_hook(
            {
                "hookEventName": "PreToolUse",
                "toolName": "run_terminal_command",
                "toolInput": {"command": "rm /tmp/candidate.json"},
            }
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_codex_hooks_match_exec_command_for_safety_guard(self):
        hooks = json.loads(CODEX_HOOKS.read_text())
        matchers = [
            entry["matcher"]
            for entry in hooks["hooks"]["PreToolUse"]
            for hook in entry["hooks"]
            if "safety_guard.py" in hook["command"]
        ]

        self.assertTrue(
            any("exec_command" in matcher for matcher in matchers),
            f"safety_guard.py matcher should include exec_command, got {matchers}",
        )


if __name__ == "__main__":
    unittest.main()
