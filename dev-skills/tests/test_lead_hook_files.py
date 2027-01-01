"""Hook file checks of the t3-project-lead hook: the hook config of each host, its matcher, and its command."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import unittest

from t3_project_lead_hook_support import CLEAN_ENV, HOOK, PLUGIN_ROOT, HookCase, shell_payload, t3_names


def matcher_names(entry):
    return set(entry["matcher"].split("|"))


def hook_tools():
    """Return the native tool names and the T3 Code tool names that the hook checks (#692).

    The hook names each checked tool in a module-level table whose name ends in _TOOLS. T3_TOOLS holds the
    T3 Code tools; the other tables hold native tool names.
    """
    spec = importlib.util.spec_from_file_location("t3_project_lead_hook", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    tables = [value for key, value in vars(hook).items() if key.endswith("_TOOLS")]
    return set().union(*tables) - hook.T3_TOOLS, hook.T3_TOOLS


class HookFileTests(HookCase):
    # The native tools of each host that the hook checks. test_host_tools checks them against the tool
    # tables of the hook (#692).
    HOST_TOOLS = {"claude": {"Bash", "Monitor", "Read", "Grep", "Glob", "Write", "Edit", "MultiEdit",
                             "NotebookEdit", "Agent", "Task", "AskUserQuestion"},
                  "codex": {"Bash", "exec_command", "shell", "apply_patch", "spawn_agent", "request_user_input",
                            "request_user_input_async"},
                  "antigravity": {"run_command", "read_file", "view_file_outline", "view_code_item",
                                  "list_dir", "grep_search", "find_by_name", "codebase_search", "write_file",
                                  "edit_file", "multi_replace_file_content", "invoke_subagent"}}

    def expected(self, host):
        """Return the tool names that the matcher of `host` must select: its native tools of the hook's
        tables and, for Claude Code and Codex, each checked T3 Code tool in each name form (#692)."""
        names = set(self.HOST_TOOLS[host])
        if host != "antigravity":
            names.update(name for tool in hook_tools()[1] for name in t3_names(tool)[host])
        return names

    def load(self, relative):
        return json.loads((PLUGIN_ROOT / relative).read_text(encoding="utf-8"))

    def entries(self, events, event):
        found = [(entry, hook["command"]) for entry in events.get(event, []) for hook in entry["hooks"]
                 if "t3_project_lead_hook.py" in hook["command"]]
        self.assertEqual(len(found), 1, event)
        return found[0]

    def run_configured(self, command, host, env, cwd):
        """Run a configured command through a shell, as the host does, on a blocked call."""
        self.record()
        payload = shell_payload(host, "git status", self.main)
        process_env = dict(CLEAN_ENV, T3_PROJECT_LEAD_STATE_DIR=str(self.state), **env)
        return subprocess.run(["/bin/sh", "-c", command], input=json.dumps(payload), text=True,
                              capture_output=True, cwd=cwd, env=process_env, check=False)

    def test_claude_hook_file(self):
        events = self.load("hooks/hooks.json")["hooks"]
        entry, command = self.entries(events, "PreToolUse")
        self.assertEqual(matcher_names(entry), self.expected("claude"))
        # Claude Code reads a matcher of letters, digits, "_", "-", and "|" as a list of exact names.
        self.assertRegex(entry["matcher"], r"^[A-Za-z0-9_|-]+$")
        self.assertEqual(command, '[ -f "${CLAUDE_PLUGIN_ROOT}/scripts/t3_project_lead_hook.py" ] || exit 0; '
                                  'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/t3_project_lead_hook.py" --host claude')
        self.assertEqual(self.entries(events, "UserPromptSubmit")[1], command)
        self.assertEqual(self.entries(events, "Stop")[1], command)
        entry, recovery = self.entries(events, "SessionStart")
        self.assertEqual((matcher_names(entry), recovery), ({"compact", "resume"}, command))
        result = self.run_configured(command, "claude", {"CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT)}, self.temp)
        self.assert_blocks("claude", result)

    def test_codex_hook_file(self):
        manifest = self.load(".codex-plugin/plugin.json")
        self.assertEqual(manifest["hooks"], "./hooks/hooks.codex.json")
        events = self.load("hooks/hooks.codex.json")["hooks"]
        entry, command = self.entries(events, "PreToolUse")
        # Codex reads a matcher with other characters than letters, digits, "_", and "|" as a regular
        # expression that can match part of a name. Its environment form needs one (#545). The hook checks
        # each name that ends in spawn_agent, such as collaborationspawn_agent, as an agent tool.
        for name in (*self.expected("codex"), "collaborationspawn_agent"):
            with self.subTest(name=name):
                self.assertRegex(name, entry["matcher"])
        for name in ("mcp__t3_code__list_issues_x", "mcp__t3_code__read_issue_x", "mcp__other__read_issue",
                     "mcp__0123456789__t3_code__read_issue", "xmcp__t3_code__read_issue",
                     "mcp__t3_code__t3_pending_requests", "mcp__other__t3_pending_request", "request_user_input_x",
                     "x_request_user_input", "mcp__t3_code__t3_thread_read_x", "mcp__other__t3_thread_read",
                     "mcp__t3_code__t3_thread_list_x", "mcp__t3_code__t3_thread_organize_x",
                     "mcp__other__t3_thread_organize", "mcp__other__delegate_task", "mcp__t3_code__t3_thread_send_x",
                     "mcp__other__t3_thread_send", "mcp__t3_code__t3_thread_send_attachments_x", "mcp__t3_code__t3_thread_search", "mcp__t3_code__create_issue_x",
                     "mcp__other__create_issue", "mcp__t3_code__comment_on_issue"):
            with self.subTest(name=name):
                self.assertNotRegex(name, entry["matcher"])
        self.assertEqual(command, '[ -f "${PLUGIN_ROOT}/scripts/t3_project_lead_hook.py" ] || exit 0; '
                                  'python3 "${PLUGIN_ROOT}/scripts/t3_project_lead_hook.py" --host codex')
        self.assertEqual(self.entries(events, "UserPromptSubmit")[1], command)
        self.assertEqual(self.entries(events, "Stop")[1], command)
        entry, recovery = self.entries(events, "SessionStart")
        self.assertEqual((matcher_names(entry), recovery), ({"compact", "resume"}, command))
        result = self.run_configured(command, "codex", {"PLUGIN_ROOT": str(PLUGIN_ROOT)}, self.temp)
        self.assert_blocks("codex", result)

    def test_antigravity_hook_file(self):
        config = self.load("hooks.json")
        self.assertEqual(set(config), {"dev-skills"})
        events = config["dev-skills"]
        self.assertNotIn("UserPromptSubmit", events)
        # Antigravity gives a Stop hook no final message (#796).
        self.assertNotIn("Stop", events)
        entry, command = self.entries(events, "PreToolUse")
        self.assertEqual(matcher_names(entry), self.expected("antigravity"))
        for name in matcher_names(entry):
            self.assertRegex(name, r"^[a-z_]+$")
        self.assertEqual(command, '[ -f "scripts/t3_project_lead_hook.py" ] || exit 0; '
                                  'python3 "scripts/t3_project_lead_hook.py" --host antigravity')
        self.assertEqual(events.get("PreInvocation"), [{"type": "command", "command": command}])
        # Antigravity runs each hook command from the plugin root.
        result = self.run_configured(command, "antigravity", {}, PLUGIN_ROOT)
        self.assert_blocks("antigravity", result)

    def test_host_tools(self):
        # Each native tool of the hook's tables belongs to a host, and HOST_TOOLS names no other tool.
        self.assertEqual(set().union(*self.HOST_TOOLS.values()), hook_tools()[0])

    def test_a_missing_hook_script_blocks_nothing(self):
        # Python exits 2 on a missing script, which a host reads as a block of every call.
        empty = self.temp / "no-plugin"
        empty.mkdir(exist_ok=True)
        for relative, env in (("hooks/hooks.json", {"CLAUDE_PLUGIN_ROOT": str(empty)}),
                              ("hooks/hooks.codex.json", {"PLUGIN_ROOT": str(empty)})):
            with self.subTest(relative=relative):
                _, command = self.entries(self.load(relative)["hooks"], "PreToolUse")
                result = self.run_configured(command, "claude", env, self.temp)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        _, command = self.entries(self.load("hooks.json")["dev-skills"], "PreToolUse")
        result = self.run_configured(command, "antigravity", {}, empty)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_no_hook_file_runs_uv(self):
        for relative in ("hooks/hooks.json", "hooks/hooks.codex.json", "hooks.json"):
            with self.subTest(relative=relative):
                self.assertNotRegex((PLUGIN_ROOT / relative).read_text(encoding="utf-8"), r"\buv\b")


if __name__ == "__main__":
    unittest.main()
