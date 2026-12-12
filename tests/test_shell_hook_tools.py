"""Each shell check must match and read every shell tool its host sends to PreToolUse."""
import json
from pathlib import Path
import re
import runpy
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
COMMAND = "git status"

# Reduced PreToolUse payloads. Keep only the tool name and the command input.
SHELL_TOOLS = {
    # https://code.claude.com/docs/en/tools-reference#monitor-tool
    # Monitor also accepts a WebSocket in place of a command.
    "claude": [
        {"tool_name": "Bash", "tool_input": {"command": COMMAND}},
        {"tool_name": "Monitor", "tool_input": {"command": COMMAND}},
    ],
    # https://developers.openai.com/codex/hooks/#tool-coverage
    # Codex reports shell and exec_command as Bash. A live exec_command on
    # Codex 0.177.1 produced this payload. The raw cmd key belongs to the tool call.
    "codex": [
        {"tool_name": "Bash", "tool_input": {"command": COMMAND}},
    ],
    # https://antigravity.google/docs/hooks/ and the agy 1.5.13 payload in
    # core-hooks/tests/test_antigravity_host_adapter.py
    "antigravity": [
        {"toolCall": {"name": "run_command", "args": {"CommandLine": COMMAND}}},
    ],
}

HOOK_FILES = {
    "claude": "hooks/hooks.json",
    "codex": "hooks/hooks.codex.json",
    "antigravity": "hooks.json",
}


def shell_checks(host):
    yield "core-hooks", ("safety_guard.py", "pre_git_hook.py", "zsh_traps.py")
    scripts = ["t3_project_lead_hook.py"]
    if host == "claude":
        scripts.append("matt_automode_hook.py")
    yield "dev-skills", scripts


# The Dev Skills wrappers also name the script in a file existence check.
INVOCATION = re.compile(r'\b(?:python3|uv run --no-project)\s+"?(?:[^"\s]+/)?scripts/(\w+\.py)(?=["\s]|$)')


def matched_scripts(groups, tool):
    for group in groups:
        if not re.fullmatch(group["matcher"], tool):
            continue
        for hook in group["hooks"]:
            if hook["type"] == "command":
                yield from INVOCATION.findall(hook["command"])


def shell_payloads():
    for host, payloads in SHELL_TOOLS.items():
        for payload in payloads:
            yield host, payload


class ShellHookTests(unittest.TestCase):
    def test_pre_tool_use_matches_each_shell_tool_for_each_script(self):
        for host, payloads in SHELL_TOOLS.items():
            relative = HOOK_FILES[host]
            for plugin, scripts in shell_checks(host):
                config = json.loads((ROOT / plugin / relative).read_text(encoding="utf-8"))
                groups = config[plugin if host == "antigravity" else "hooks"]["PreToolUse"]
                for payload in payloads:
                    tool = payload["toolCall"]["name"] if host == "antigravity" else payload["tool_name"]
                    with self.subTest(host=host, tool=tool, plugin=plugin):
                        missing = set(scripts) - set(matched_scripts(groups, tool))
                        self.assertFalse(missing, f"{plugin}/{relative} misses {missing} for {tool}")

    def test_core_hooks_reads_the_command(self):
        get_shell_command = runpy.run_path(ROOT / "core-hooks/scripts/hook_payload.py")["get_shell_command"]
        for host, payload in shell_payloads():
            with self.subTest(host=host, payload=payload):
                self.assertEqual(get_shell_command(payload), COMMAND)

    def test_project_lead_reads_the_command(self):
        lead = runpy.run_path(ROOT / "dev-skills/scripts/t3_project_lead_hook.py")
        # start_commands adds the plugin's scripts folder to the import path.
        self.enterContext(patch.object(sys, "path", sys.path.copy()))
        for host, payload in shell_payloads():
            with self.subTest(host=host, payload=payload):
                name, arguments = lead["tool_call"](payload, host)
                commands = lead["start_commands"](arguments, lead["SHELL_TOOLS"][name], None)
                self.assertEqual(commands, [(["git", "status"], None)])

    def test_automode_reads_the_command_on_claude(self):
        automode = runpy.run_path(ROOT / "dev-skills/scripts/matt_automode_hook.py")
        for payload in SHELL_TOOLS["claude"]:
            with self.subTest(payload=payload):
                self.assertIn(payload["tool_name"], automode["SHELL_TOOLS"])
                self.assertEqual(automode["shell_command"](payload), COMMAND)


if __name__ == "__main__":
    unittest.main()
