"""The host output: a denial with its reason for the agent and the user, the
corrected command at the end of a denial, and a warning for the agent only."""

import json
import tempfile
import unittest

from host_config_support import antigravity_reason
from zsh_traps_support import run_hook


class HostOutputTests(unittest.TestCase):
    def test_hook_leaves_shell_and_tool_errors_to_the_command(self):
        commands = (
            "ls *.md",
            "grep -rn foo --include=*.py .",
            "head -n 0 a.txt",
            "cat -A a.txt",
            "timeout 5 make",
        )
        with tempfile.TemporaryDirectory() as empty:
            for command in commands:
                for host in (None, "claude", "codex", "antigravity"):
                    with self.subTest(command=command, host=host):
                        result = run_hook(command, cwd=empty, host=host, env={"PATH": empty})
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, "")
                        self.assertEqual(result.stderr, "")

    def test_hook_denies_a_command_that_zsh_would_stop(self):
        # A block shows its reason to the user, also when the command has a
        # warning too. `=q9` is no separator word, so no host rewrites it.
        for command in ("echo =====", "echo =q9 | cat", "echo $C:A; echo =q9"):
            for host in (None, "claude", "codex"):
                if command == "echo =====" and host is not None:
                    continue
                with self.subTest(command=command, host=host):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    response = json.loads(result.stdout)
                    output = response["hookSpecificOutput"]
                    self.assertEqual(output["hookEventName"], "PreToolUse")
                    self.assertEqual(output["permissionDecision"], "deny")
                    reason = output["permissionDecisionReason"]
                    self.assertIn("Quote the word", reason)
                    self.assertNotIn("additionalContext", output)
                    self.assertEqual(response["systemMessage"], reason)
                    if "$C:A" in command:
                        self.assertIn("as a modifier", reason)

    def test_each_host_gets_the_corrected_command_in_the_denial(self):
        # `=q9` is no separator word, so no host runs the corrected command.
        command = "echo =q9 | cat"
        expected = "Run it as it is:\necho \\=q9 | cat"
        for host in (None, "claude", "codex"):
            with self.subTest(host=host):
                result = run_hook(command, host=host)
                self.assertEqual(result.returncode, 0, result.stderr)
                output = json.loads(result.stdout)["hookSpecificOutput"]
                self.assertEqual(output["permissionDecision"], "deny")
                self.assertTrue(output["permissionDecisionReason"].endswith(expected))
        result = run_hook(command, host="antigravity")
        reason = antigravity_reason(self, result)
        self.assertTrue(reason.endswith(expected), reason)

    def test_hook_gives_only_the_agent_a_warning(self):
        # A warning goes to the agent as additionalContext. It sends no
        # systemMessage, which each host shows to the user as a notice.
        for command, text in (
            ("pytest | head -n 0", "set -o pipefail;"),
            ("echo $C:A", "as a modifier"),
            ('WORDS="a b"; echo $WORDS', "does not split"),
        ):
            for host in (None, "claude", "codex"):
                with self.subTest(command=command, host=host):
                    result = run_hook(command, host=host)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    response = json.loads(result.stdout)
                    self.assertNotIn("systemMessage", response)
                    output = response["hookSpecificOutput"]
                    self.assertEqual(output["hookEventName"], "PreToolUse")
                    self.assertNotIn("permissionDecision", output)
                    self.assertNotIn("updatedInput", output)
                    self.assertIn(text, output["additionalContext"])


if __name__ == "__main__":
    unittest.main()
