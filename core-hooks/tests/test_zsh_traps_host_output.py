"""The host output: a denial with its reason for the agent and the user, the
corrected command at the end of a denial, and a warning for the agent only."""

import json
import tempfile
import unittest

from zsh_traps_support import run_hook, zsh_traps


class HostOutputTests(unittest.TestCase):
    def test_hook_denies_a_command_that_zsh_would_stop(self):
        # A block shows its reason to the user, also when the command has a
        # warning too. `=q9` is no separator word, so no host rewrites it.
        with tempfile.TemporaryDirectory() as temp_dir:
            for command in ("echo =====", "echo =q9 | cat", "ls *.md; echo =q9"):
                for host in (None, "claude", "codex"):
                    if command == "echo =====" and host is not None:
                        continue
                    with self.subTest(command=command, host=host):
                        result = run_hook(command, cwd=temp_dir, host=host)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        response = json.loads(result.stdout)
                        output = response["hookSpecificOutput"]
                        self.assertEqual(output["hookEventName"], "PreToolUse")
                        self.assertEqual(output["permissionDecision"], "deny")
                        reason = output["permissionDecisionReason"]
                        self.assertIn("Quote the word", reason)
                        self.assertNotIn("additionalContext", output)
                        self.assertEqual(response["systemMessage"], reason)
                        if "*.md" in command:
                            self.assertIn("matches no file", reason)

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
        self.assertEqual(result.returncode, zsh_traps.block_status("antigravity"), result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertTrue(result.stderr.rstrip("\n").endswith(expected), result.stderr)

    def test_hook_gives_only_the_agent_a_warning(self):
        # A warning goes to the agent as additionalContext. It sends no
        # systemMessage, which each host shows to the user as a notice.
        with tempfile.TemporaryDirectory() as temp_dir:
            for command, text in (
                ("ls *.md", "matches no file"), ("cat -A a.txt", "`cat -vet`"),
            ):
                for host in (None, "claude", "codex"):
                    with self.subTest(command=command, host=host):
                        result = run_hook(command, cwd=temp_dir, host=host)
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
