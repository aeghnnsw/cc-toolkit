"""Checks of the hook configuration of matt_automode_hook.py: only Claude Code runs the hook, and the
configured command runs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from matt_automode_hook_support import PLUGIN


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class AutomodeHookConfigTests(unittest.TestCase):
    def entries(self, path: Path) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for event, groups in json.loads(path.read_text())["hooks"].items():
            for group in groups:
                for hook in group["hooks"]:
                    if "matt_automode_hook.py" in hook["command"]:
                        found.setdefault(event, []).append(group.get("matcher", ""))
        return found

    def test_only_claude_code_runs_the_automode_hook(self):
        self.assertEqual(self.entries(PLUGIN / "hooks" / "hooks.json"),
                         {"PreToolUse": ["Bash|Monitor|mcp__t3-code__pull_request_merge|"
                                         "mcp__claude_ai_T3_Code__pull_request_merge"],
                          "PostToolUse": ["Skill"],
                          "UserPromptExpansion": ["^(verify|matt-automode|dev-skills:matt-automode)$"],
                          "SessionStart": ["compact|resume"]})
        self.assertNotIn("matt_automode_hook", (PLUGIN / "hooks" / "hooks.codex.json").read_text())
        self.assertNotIn("matt_automode_hook", (PLUGIN / "hooks.json").read_text())

    def test_the_configured_command_runs(self):
        groups = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
        command = groups[0]["hooks"][0]["command"]
        with tempfile.TemporaryDirectory() as state:
            result = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(
                {"session_id": "s", "hook_event_name": "SessionStart", "source": "compact", "cwd": state}),
                env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(PLUGIN), MATT_AUTOMODE_STATE_DIR=state),
                capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
