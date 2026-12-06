"""Shared payloads, constants, and the base test case of the t3-project-lead hook tests.

The hook acts only in a session that ran `t3_project_lead.py start` from the
hook's own copy or from a copy outside every Git work tree. In that session it
allows the step script with arguments as one simple shell command and file
reads in T3 attachments. It blocks every other shell command, file read, file
edit, and native subagent call, and it reminds the lead to run `start` on each
user message. Issue #545 also blocks the T3 Code MCP calls that return issue
or PR text, in the Claude Code and Codex names. Issue #554 also blocks the
question tools of Claude Code and Codex, and a `t3_pending_request` call that
can answer a worker's question. Issue #574 also records a session for
`start` in a command list. Issue #612 records a session only at `init`,
`takeover`, and a `start` of the owner thread, and adds `unmark`. Issue #621
allows reads of the session's saved tool outputs and gtd-inbox files. Issue
#666 blocks the T3 Code MCP calls that aim a lead at another project, and
issue #659 blocks an archive of a lead thread as #645 blocks a settle. Each
test runs the hook as a process with a JSON payload on stdin, as Claude Code,
Codex, and Antigravity do, and checks the exit status, stdout, stderr, and
the state folder. Issue #692 makes the hook-file tests read the checked
tools from the tool tables of the hook. Issue #707 adds the report sections
and the full output to the reminder, and the hook stamp that a `start` call
writes in the lead folder.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOOK = PLUGIN_ROOT / "scripts" / "t3_project_lead_hook.py"
STEP_SCRIPT = PLUGIN_ROOT / "scripts" / "t3_project_lead.py"
HOSTS = ("claude", "codex", "antigravity")
SESSION = "lead-session-1"
LEAD_NAME = "20261122-lead-x"
BLOCK_LINE = ("BLOCKED: t3-project-lead: This is not a lead action. Give it to a worker with "
              "`t3_project_lead.py dispatch`.")
DAY = 24 * 60 * 60
QUESTION_TOOLS = {"claude": ("AskUserQuestion",), "codex": ("request_user_input", "request_user_input_async")}
QUESTION_INPUT = {"questions": [{"question": "Which outcome?", "options": [{"label": "A"}, {"label": "B"}]}]}
PENDING = {"claude": ("mcp__t3-code__t3_pending_request",),
           "codex": ("mcp__t3_code__t3_pending_request", "mcp__t3_code_direct__t3_pending_request",
                     "mcp__0123456789ab__t3_code__t3_pending_request")}
RESPOND = {"action": "respond", "threadId": "worker-1", "requestId": "r1", "answers": {"q1": "Remove it"}}
THREAD_READ = {"claude": ("mcp__t3-code__t3_thread_read",),
               "codex": ("mcp__t3_code__t3_thread_read", "mcp__t3_code_direct__t3_thread_read",
                         "mcp__0123456789ab__t3_code__t3_thread_read")}
# Only the user settles a lead thread (#645). t3_thread_organize settles the calling thread when the call
# names no threadId.
ORGANIZE = {"claude": ("mcp__t3-code__t3_thread_organize",),
            "codex": ("mcp__t3_code__t3_thread_organize", "mcp__t3_code_direct__t3_thread_organize",
                      "mcp__0123456789ab__t3_code__t3_thread_organize")}
LEAD_THREAD = "thread:lead-1"
OWNER_THREAD = "thread:owner-1"
WORKER_THREAD = "thread:worker-1"
# The T3 Code MCP tools that can return issue or PR text, in each host's names (#545). Claude Code
# keeps the server key t3-code. Codex changes "-" to "_", puts a 12-character environment hash after
# mcp__ for a server of one environment, and its sessions also use the server key t3-code-direct.
READ_ISSUE = {"claude": ("mcp__t3-code__read_issue",),
              "codex": ("mcp__t3_code__read_issue", "mcp__t3_code_direct__read_issue",
                        "mcp__0123456789ab__t3_code__read_issue")}
PR_READ = {"claude": ("mcp__t3-code__pull_request_read",),
           "codex": ("mcp__t3_code__pull_request_read", "mcp__t3_code_direct__pull_request_read",
                     "mcp__0123456789ab__t3_code__pull_request_read")}
OTHER_PROJECT = "project-other"
ENVIRONMENT_ID = "0b7e5c1a-2f3d-4e8b-9a6c-1d2e3f4a5b6c"
# The thread ID of a delegated task holds two UUIDs, with each ":" written as %3A.
TASK_LINK = (f"t3-thread://v2/{ENVIRONMENT_ID}/thread:delegated-task:command%3Amcp%3A"
             "5d1e2f3a-4b5c-4d6e-8f7a-0b1c2d3e4f5a%3Adelegate-task%3A6e2f3a4b-5c6d-4e7f-9a8b-1c2d3e4f5a6b")


def t3_names(tool):
    """Return the Claude Code and Codex names of the T3 Code MCP tool `tool`."""
    return {"claude": (f"mcp__t3-code__{tool}",),
            "codex": (f"mcp__t3_code__{tool}", f"mcp__t3_code_direct__{tool}",
                      f"mcp__0123456789ab__t3_code__{tool}")}


# For each tool, the calls that aim at another project.
OTHER_PROJECT_CALLS = {
    "delegate_task": ({"task": "Fix it.", "isolation": "worktree", "target": {"projectId": OTHER_PROJECT}},
                      {"task": "Fix it.", "target": {"projectId": OTHER_PROJECT, "model": "model-a"}}),
    "create_threads": ({"threads": [{"prompt": "Fix it.", "target": {"projectId": OTHER_PROJECT}}]},
                       {"threads": [{"prompt": "Fix it."}, {"prompt": "Check it.",
                                                            "target": {"projectId": OTHER_PROJECT}}]}),
    "t3_thread_launch": ({"title": "Fix", "message": "Fix it.", "projectId": OTHER_PROJECT},
                         {"title": "Fix", "message": "Fix it.", "scratch": True}),
    "t3_thread_list": ({"includeSubagents": True, "allProjects": True}, {"projectId": OTHER_PROJECT}),
    "list_issues": ({"projectId": OTHER_PROJECT, "state": "open"},),
}


def project_calls(calls):
    """Return (host, name, tool input) for each Claude Code and Codex name of each tool in `calls`."""
    return [(host, name, tool_input) for tool, inputs in calls.items() for host, names in t3_names(tool).items()
            for name in names for tool_input in inputs]


GIT = ("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
       "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main")
# Git variables of a calling process would point the test repository elsewhere, the T3 thread of a
# calling process would be the lead thread of each settle check (#645), and a Codex shell has its session (#672).
CLEAN_ENV = {key: value for key, value in os.environ.items()
             if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "T3CODE_THREAD_ID",
                            "CODEX_SESSION_ID", "CODEX_THREAD_ID")}


def tool_payload(host, name, tool_input, cwd, session=SESSION):
    """Return a PreToolUse payload in the form that `host` sends."""
    if host == "antigravity":
        return {"conversationId": session, "cwd": str(cwd), "hookEventName": "PreToolUse",
                "stepIdx": 2, "workspacePaths": [str(cwd)],
                "toolCall": {"name": name, "args": tool_input, "id": "call_1"}}
    payload = {"session_id": session, "cwd": str(cwd), "hook_event_name": "PreToolUse",
               "tool_name": name, "tool_input": tool_input, "transcript_path": "/dev/null",
               "permission_mode": "default"}
    if host == "codex":
        payload.update({"turn_id": "turn-1", "model": "gpt-test", "tool_use_id": "call-1"})
    return payload


def shell_payload(host, command, cwd, session=SESSION):
    """Return a PreToolUse payload of a shell command on `host`."""
    if host == "antigravity":
        return tool_payload(host, "run_command", {"CommandLine": command, "WaitMsBeforeAsync": 5000,
                                                  "toolSummary": "Run the command"}, cwd, session)
    return tool_payload(host, "Bash", {"command": command}, cwd, session)


def prompt_payload(host, session=SESSION, cwd="/"):
    return {"session_id": session, "cwd": str(cwd), "hook_event_name": "UserPromptSubmit",
            "prompt": "Next task.", "transcript_path": "/dev/null"}


class HookCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp_dir.cleanup)
        cls.temp = Path(temp_dir.name).resolve()
        cls.main = cls.temp / "main"
        subprocess.run([*GIT, "init", "-q", str(cls.main)], check=True, env=CLEAN_ENV)
        subprocess.run([*GIT, "-C", str(cls.main), "commit", "-q", "--no-verify", "--allow-empty",
                        "-m", "init"], check=True, env=CLEAN_ENV)
        cls.lead = cls.main / ".scratch" / LEAD_NAME
        cls.lead.mkdir(parents=True)
        cls.lead_md = cls.lead / "lead.md"
        cls.lead_md.write_text("# Lead\n", encoding="utf-8")
        (cls.main / ".scratch" / "520-other").mkdir()
        (cls.main / ".gitignore").write_text(".scratch/\n", encoding="utf-8")
        (cls.main / "notes.md").write_text("notes\n", encoding="utf-8")
        cls.exclude = cls.main / ".git" / "info" / "exclude"
        cls.exclude.parent.mkdir(exist_ok=True)
        cls.exclude.touch()
        # A developer's linked worktree with its own copy of the step script.
        cls.dev = cls.temp / "dev"
        subprocess.run([*GIT, "-C", str(cls.main), "worktree", "add", "-q", "-b", "dev", str(cls.dev)],
                       check=True, env=CLEAN_ENV)
        cls.dev_script = cls.dev / "dev-skills" / "scripts" / "t3_project_lead.py"
        cls.dev_script.parent.mkdir(parents=True)
        shutil.copy2(STEP_SCRIPT, cls.dev_script)
        # An installed copy outside every Git work tree.
        cls.installed = cls.temp / "installed" / "scripts" / "t3_project_lead.py"
        cls.installed.parent.mkdir(parents=True)
        shutil.copy2(STEP_SCRIPT, cls.installed)

    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.state = Path(temp_dir.name).resolve() / "sessions"

    def run_hook(self, host, payload, env=None):
        process_env = dict(CLEAN_ENV, T3_PROJECT_LEAD_STATE_DIR=str(self.state))
        process_env.update(env or {})
        data = payload if isinstance(payload, str) else json.dumps(payload)
        # The hook runs from a folder that is not the session cwd, as in
        # Antigravity, which runs hooks from the plugin root.
        return subprocess.run([sys.executable, str(HOOK), "--host", host], input=data, text=True,
                              capture_output=True, cwd=self.temp, env=process_env, check=False)

    def record(self, session=SESSION):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / session).touch()

    def assert_passes(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def assert_blocks(self, result):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        lines = result.stderr.splitlines()
        self.assertEqual(lines[0], BLOCK_LINE)
        self.assertEqual(len(lines), 2, result.stderr)

    def check(self, jobs, *, allowed, env=None):
        """Run each (host, payload) job at once, then check that each passes or blocks."""
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda job: self.run_hook(*job, env), jobs))
        for (host, payload), result in zip(jobs, results):
            with self.subTest(host=host, payload=payload, allowed=allowed):
                if allowed:
                    self.assert_passes(result)
                else:
                    self.assert_blocks(result)

    def check_shell(self, cases, *, allowed, cwd=None):
        """Check shell commands; the cases cycle through the hosts, so that a
        list covers each host's payload form."""
        jobs = [(HOSTS[index % len(HOSTS)], command) for index, command in enumerate(cases)]
        self.check([(host, shell_payload(host, command, cwd or self.main)) for host, command in jobs],
                   allowed=allowed)


def write_lead_state(root, owner, name=LEAD_NAME, sessions=None):
    """Write a lead state in `root` that `owner` owns, or with no owner when `owner` is None. `sessions` is the
    value of its owner_sessions field (#672); None writes no field, as an older script."""
    state = Path(root) / ".scratch" / name / "state.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    fields = {"schema": 1, "slug": "x"}
    if owner is not None:
        fields["owner"] = owner
    if sessions is not None:
        fields["owner_sessions"] = sessions
    state.write_text(json.dumps(fields), encoding="utf-8")
    return state
