"""The hook input: host markers, compatibility payloads, the Monitor tool,
malformed input, unrelated tools, and the shell of the user."""

import json
import unittest

from zsh_traps_support import FLAG_TRAPS, SEPARATOR_CORRECTIONS, run_hook, run_hook_input


class HookInputTests(unittest.TestCase):
    def test_missing_or_unknown_host_markers_keep_the_existing_denial(self):
        payload = json.dumps({
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo ====="},
            "turn_id": "incidental-host-field",
        })
        for args in ((), ("--host",), ("--host", "unknown")):
            with self.subTest(args=args):
                result = run_hook_input(payload, args=args, env={
                    "CLAUDE_PLUGIN_ROOT": "/claude/plugin",
                    "PLUGIN_ROOT": "/codex/plugin",
                })
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                output = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertNotIn("updatedInput", output)

    def test_compatibility_payloads_keep_the_existing_denial(self):
        payloads = (
            {"tool_name": "exec_command", "tool_input": {"cmd": "echo ====="}},
            {"tool_name": "run_terminal_command", "tool_input": {"command": "echo ====="}},
            {"toolName": "Bash", "toolInput": {"command": "echo ====="}},
            {"tool_name": "Bash", "toolInput": {"command": "echo ====="}},
            {"toolName": "Bash", "tool_input": {"command": "echo ====="}},
        )
        for payload in payloads:
            for host in ("claude", "codex"):
                with self.subTest(host=host, payload=payload):
                    result = run_hook_input(json.dumps(payload), args=("--host", host))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    output = json.loads(result.stdout)["hookSpecificOutput"]
                    self.assertEqual(output["permissionDecision"], "deny")
                    self.assertNotIn("updatedInput", output)

    def test_monitor_command_gets_the_checks_but_not_the_rewrite(self):
        # The Claude Code Monitor tool runs its `command` as a shell script
        # (#527). Only a Bash command gets the `echo` rewrite.
        def run(tool, tool_input):
            payload = {
                "hook_event_name": "PreToolUse",
                "tool_name": tool,
                "tool_input": tool_input,
            }
            return run_hook_input(json.dumps(payload), args=("--host", "claude"))

        for command in ("echo =q9", next(iter(FLAG_TRAPS))):
            with self.subTest(command=command):
                monitor = run("Monitor", {"command": command})
                bash = run("Bash", {"command": command})
                self.assertEqual(monitor.returncode, 0, monitor.stderr)
                output = json.loads(monitor.stdout)["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertEqual(
                    (monitor.returncode, monitor.stdout, monitor.stderr),
                    (bash.returncode, bash.stdout, bash.stderr),
                )
        for command in ("echo =====", next(iter(SEPARATOR_CORRECTIONS))):
            with self.subTest(command=command):
                bash = json.loads(run("Bash", {"command": command}).stdout)
                self.assertIn("updatedInput", bash["hookSpecificOutput"])
                monitor = json.loads(run("Monitor", {"command": command}).stdout)
                self.assertEqual(monitor["hookSpecificOutput"]["permissionDecision"], "deny")
                self.assertNotIn("updatedInput", monitor["hookSpecificOutput"])
        result = run("Monitor", {
            "ws": {"url": "wss://events.example.invalid/stream"},
            "description": "events",
            "timeout_ms": 1000,
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_malformed_input_or_unrelated_tools_remain_silent(self):
        payloads = (
            "{", "null", "[]", '"text"', "{}",
            json.dumps({"tool_name": "Bash", "tool_input": None}),
            json.dumps({"tool_name": "Bash", "tool_input": ["echo ====="]}),
            json.dumps({"tool_name": "Bash", "tool_input": {"command": 42}}),
            json.dumps({"tool_name": "Bash", "tool_input": {"cmd": "echo ====="}}),
            json.dumps({"tool_name": "Read", "tool_input": {"command": "echo ====="}}),
            json.dumps({"tool_name": [], "tool_input": {"command": "echo ====="}}),
        )
        for payload in payloads:
            for args in ((), ("--host", "claude"), ("--host", "codex")):
                with self.subTest(args=args, payload=payload):
                    result = run_hook_input(payload, args=args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(result.stdout, "")

    def test_hook_is_silent_for_a_safe_command_or_another_shell(self):
        for command, shell in (("echo '====='", "/bin/zsh"), ("echo =====", "/bin/bash")):
            for host in (None, "claude", "codex"):
                with self.subTest(host=host, command=command, shell=shell):
                    result = run_hook(command, shell=shell, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
