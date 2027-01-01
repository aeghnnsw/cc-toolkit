"""Gate checks of the t3-project-lead hook in a recorded session.

The gate allows the step script and some reads, and blocks other shell commands, file reads and
edits, native subagent calls, question tools, and T3 Code calls that return issue or PR text. A
user message gets the start reminder. The session can read the tool outputs that Claude Code saved
for it.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest

from lead_brief_support import READ_ONLY
from t3_project_lead_hook_support import (BLOCK_LINE, DAY, LEAD_NAME, PENDING, PLUGIN_ROOT, PR_READ, QUESTION_INPUT,
                                          QUESTION_TOOLS, READ_ISSUE, RESPOND, SESSION, STEP_SCRIPT, THREAD_READ,
                                          HookCase, prompt_payload, shell_payload, tool_payload)

# The reminder also names unmark for a thread that is not the lead (#612).
REMINDER = ('This is a t3-project-lead session. Before anything else in this turn, run: '
            f'python3 "{STEP_SCRIPT}" start, and read its whole output. After a context summary, run start --steps '
            'instead: it also prints the step in progress. End the turn with the exact status line '
            'from the report step. Keep the counts and the Dashboard link. If dashboard sync fails, report only '
            'the error and pause. When this thread is not the lead, as in a worker, run '
            f'python3 "{STEP_SCRIPT}" unmark instead of these steps.')
RECOVERY = ("This is a t3-project-lead session, and its context was summarized or resumed. Before anything else, run: "
            f'python3 "{STEP_SCRIPT}" start --steps, and read its whole output. It prints the lead steps, the step in '
            "progress with its user rules, and the current state. Then continue that step. When this thread is not the "
            f'lead, as in a worker, run python3 "{STEP_SCRIPT}" unmark instead.')
# The second line of a blocked read (#621).
READ_LINE = ("Allowed reads: T3 attachments, the GTD binding, gtd-inbox .json files outside every Git work tree, "
             "the installed Productivity Skills plugin, an installed approval_relay.py, and the tool outputs that "
             "Claude Code saved for this session. Print the lead state with t3_project_lead.py show --open, "
             "due, or waiting.")
TEXT_LINE = ("Read no issue or PR text: a lead that read issues was flagged. Allowed: list_issues, "
             'pull_request_list, and pull_request_read with sections or include, as your tool names it, set '
             'to ["checks"]. Give a triage that needs issue text to a read-only worker.')
# The blocks of a question tool and of an answer to a worker's question (#554).
QUESTION_LINE = ("Ask no question with a question tool. List in plain text and end your turn. Write a decision "
                 "that only the user can make in plain text, with your recommendation. Never ask the user to "
                 "choose which task to do. For a worker's question, run t3_project_lead.py answer.")
RESPOND_LINE = ("Do not answer a worker's question: run t3_project_lead.py answer, and give the user the worker's "
                "thread link. For a question to switch the model, run t3_project_lead.py flag. t3_pending_request "
                "may only list or read.")
# Without maxCharsPerItem, t3_thread_read gives each item in pages of 500 characters (#632).
THREAD_LINE = ("Call t3_thread_read with maxCharsPerItem, such as 8000. Without it, a worker report comes in "
               "pages of 500 characters.")


def text_calls(names, inputs):
    """Return (host, name, tool input) for each Claude Code and Codex name in `names` and each input."""
    return [(host, name, tool_input) for host in ("claude", "codex") for name in names[host]
            for tool_input in inputs]


class GateTests(HookCase):
    def setUp(self):
        super().setUp()
        self.record()

    def test_the_skills_own_step_script_runs(self):
        self.check_shell((f'python3 "{STEP_SCRIPT}" plan', f"python {STEP_SCRIPT} dispatch",
                          f"python3 {self.installed} report", f"python3 '{STEP_SCRIPT}' start"),
                         allowed=True)

    def test_the_step_script_runs_with_arguments(self):
        self.check_shell((f"python3 {STEP_SCRIPT} task add fix-503 'Triage #503 (lean-tests)' --batch 2",
                          f'python3 "{STEP_SCRIPT}" show', f"python3 {STEP_SCRIPT} wait --task x --decisions 3",
                          f"python {self.installed} outcome 'a | b; c > d'", f"python3 {STEP_SCRIPT} plan extra",
                          f'python3 {STEP_SCRIPT} criteria "Tests pass (all)"', f"python3 {STEP_SCRIPT} takeover",
                          f"python3 {STEP_SCRIPT} init demo --also"),
                         allowed=True)

    def test_a_worktree_copy_of_the_step_script_is_blocked(self):
        self.check_shell((f"python3 {self.dev_script} plan", f"python3 -c 'print(1)' {STEP_SCRIPT} plan",
                          f"python3 {self.dev_script} task add fix-503 'Triage #503' --batch 2",
                          f"/usr/bin/python3 {STEP_SCRIPT} plan"),
                         allowed=False)

    def test_a_bad_subcommand_or_a_compound_step_command_is_blocked(self):
        self.check_shell((f"python3 {STEP_SCRIPT} Task add", f"python3 {STEP_SCRIPT} --help",
                          f"python3 {STEP_SCRIPT} show | cat", f"python3 {STEP_SCRIPT}",
                          f"S={STEP_SCRIPT}; python3 $S start 2>&1 | head -80",
                          f"python3 {STEP_SCRIPT} task-add x", f"python3 {STEP_SCRIPT} '' show"),
                         allowed=False)

    def test_only_a_three_word_start_refreshes_the_record(self):
        record = self.state / SESSION
        stamp = int(time.time()) - DAY
        os.utime(record, (stamp, stamp))
        self.assert_passes(self.run_hook("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} start extra",
                                                                 self.main)))
        self.assertEqual(record.stat().st_mtime, stamp)
        self.assert_passes(self.run_hook("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} start",
                                                                 self.main)))
        self.assertGreater(record.stat().st_mtime, stamp)

    def test_shell_reads_of_lead_files_are_blocked(self):
        lead_md = f".scratch/{LEAD_NAME}/lead.md"
        self.check_shell((f"cat {lead_md}", f"cat '{self.lead_md}'", f"head -n 5 {lead_md}",
                          f"tail -n +2 {lead_md}", f"tail -3 {lead_md}", f"wc -l {lead_md} .gitignore",
                          f"ls -la .scratch/{LEAD_NAME}", f"ls .scratch/{LEAD_NAME}/",
                          f"grep -n 'a|b' {lead_md}", f"grep -rn -e Lead .scratch/{LEAD_NAME}",
                          f"sed -n '1,5p' {lead_md}", f"sed -n '/^#/p;$p' {lead_md}",
                          f"cat {self.exclude}", "cat .gitignore"),
                         allowed=False)
        self.check_shell((f"cat {self.lead_md}", f"cat {self.exclude}"), allowed=False, cwd=self.dev)

    def test_other_shell_commands_are_blocked(self):
        lead_md = f".scratch/{LEAD_NAME}/lead.md"
        self.check_shell(("git status", "ssh host uptime", "cat notes.md", f"cat {lead_md} notes.md",
                          "cat .scratch/520-other/x.md", f"cat .scratch/{LEAD_NAME}/../../notes.md",
                          "ls", f"cat {self.dev}/.gitignore", f"tail -f {lead_md}",
                          f"sed -n '1w out' {lead_md}", f"sed -i 's/a/b/' {lead_md}", f"sed -n 1e {lead_md}",
                          f"grep -f notes.md {lead_md}", f"grep Lead {lead_md} -f notes.md",
                          f"cat .scratch/*/lead.md", f'cat "$LEAD_TEST_UNSET/lead.md"', "echo hi",
                          f"FOO=1 cat {lead_md}", f"cat {lead_md} # note"),
                         allowed=False)

    def test_listings_of_scratch_are_blocked(self):
        scratch = self.main / ".scratch"
        self.check_shell(("ls .scratch", f"ls -1 {scratch}/", "grep -rn x .scratch", "ls .scratch/520-other"),
                         allowed=False)
        self.check_tools("claude", (), (("Glob", {"pattern": "*-lead-*/lead.md", "path": str(scratch)}),
                                        ("Grep", {"pattern": "x", "path": str(scratch)}),
                                        ("Glob", {"pattern": "*", "path": str(scratch / "520-other")})))
        self.check_tools("antigravity", (), (("list_dir", {"DirectoryPath": str(scratch)}),
                                             ("grep_search", {"SearchPath": str(scratch), "Query": "x"})))

    def test_claude_monitor_is_a_shell_tool(self):
        lead_md = f".scratch/{LEAD_NAME}/lead.md"
        self.check_tools("claude", (("Monitor", {"command": f"python3 {STEP_SCRIPT} show", "description": "x"}),),
                         (("Monitor", {"command": "ssh h1 'claude plugin update'", "description": "x"}),
                          ("Monitor", {"command": f"cat {lead_md}", "description": "x"})))

    def test_pipes_redirects_lists_and_substitutions_are_blocked(self):
        # Each command runs the step script, so only the parser can block.
        step = "python3 t3_project_lead.py"
        self.check_shell((f"{step} show | sh", f"{step} show|sh", f"{step} show > out", f"{step} show < in",
                          f"{step} show; sh", f"{step} show && sh", f"{step} show &", f"{step} outcome $(echo x)",
                          f"{step} outcome `echo x`", f"{step} outcome <(sh)", f"{step} show\nsh",
                          f"{step} outcome 'x", f'{step} outcome "x', f'{step} outcome "$(sh)"',
                          f'{step} outcome "`sh`"', f"{step} outcome {{a,b}}", f"{step} outcome *.md",
                          f"{step} show # sh", f"bash -lc '{step} show | sh'", f"({step} show)",
                          f"{step} outcome $LEAD_TEST_UNSET", f"FOO=1 {step} show"),
                         allowed=False, cwd=STEP_SCRIPT.parent)
        self.check_shell((f"{step} show", 'python3 "t3_project_lead.py" show', "python3 't3_project'_lead.py show",
                          "python3 t3_project_lead\\.py show", f"{step} outcome 'a | b; c > d'",
                          f'{step} outcome "a (b) #c"'),
                         allowed=True, cwd=STEP_SCRIPT.parent)

    def test_rm_of_the_lead_folder_is_blocked(self):
        self.check_shell((f"rm -rf {self.lead}", f"rm -r .scratch/{LEAD_NAME}/",
                          f"rm -fr .scratch/{LEAD_NAME}", f"rm -f .scratch/{LEAD_NAME}/lead.md",
                          f"rm .scratch/{LEAD_NAME}/lead.md"),
                         allowed=False)
        self.assertTrue(self.lead_md.exists())

    def test_rm_of_another_path_is_blocked(self):
        self.check_shell(("rm -rf .scratch", "rm -rf .scratch/", "rm -rf notes.md",
                          f"rm -rf .scratch/{LEAD_NAME} notes.md", "rm -rf .scratch/520-other",
                          f"rm -i .scratch/{LEAD_NAME}/lead.md", f"rm -rfv .scratch/{LEAD_NAME}",
                          f"rm -rf .scratch/{LEAD_NAME}/../520-other", "rm -rf /", "rm -rf ."),
                         allowed=False)

    def test_claude_file_reads_outside_attachments_are_blocked(self):
        blocked = (("Read", {"file_path": str(self.lead_md)}), ("Read", {"file_path": str(self.main / ".gitignore")}),
                   ("Read", {"file_path": str(self.exclude)}),
                   ("Grep", {"pattern": "x", "path": str(self.lead)}),
                   ("Glob", {"pattern": "*.md", "path": str(self.lead)}),
                   ("Read", {"file_path": str(self.main / "notes.md")}), ("Read", {}),
                   ("Grep", {"pattern": "x"}), ("Glob", {"pattern": "**/*.md"}),
                   ("Glob", {"pattern": "../../*", "path": str(self.lead)}),
                   ("Glob", {"pattern": "/etc/*", "path": str(self.lead)}),
                   ("Read", {"file_path": str(self.dev / ".gitignore")}))
        self.check_tools("claude", (), blocked)

    def test_the_lead_reads_the_relay_check_and_its_help_and_nothing_more(self):
        # A lead could not see the relay form that a worker's check accepts (#743): the hook allows --help and
        # reads of the hook's sibling copy and of an installed copy, such as the one that a worker's brief names.
        sibling = PLUGIN_ROOT / "scripts" / "approval_relay.py"
        installed = self.temp / "relay-installed" / "scripts" / "approval_relay.py"
        installed.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sibling, installed)
        (installed.parent / "other.py").write_text("print(1)\n", encoding="utf-8")
        worktree = self.dev / "dev-skills" / "scripts" / "approval_relay.py"
        shutil.copy2(sibling, worktree)
        self.check_shell((f'python3 "{sibling}" --help', f"python {installed} --help", f"cat {installed}",
                          f"sed -n '1,40p' {sibling}", f"head -n 50 {sibling}",
                          f"grep -n question {installed}"),
                         allowed=True)
        self.check_tools("claude", (("Read", {"file_path": str(sibling)}), ("Read", {"file_path": str(installed)}),
                                    ("Grep", {"pattern": "question", "path": str(installed)})),
                         (("Read", {"file_path": str(worktree)}), ("Read", {"file_path": str(STEP_SCRIPT)}),
                          ("Read", {"file_path": str(installed.parent / "other.py")}),
                          ("Grep", {"pattern": "question", "path": str(installed.parent)})))
        self.check_tools("antigravity", (("read_file", {"Path": str(installed)}),),
                         (("list_dir", {"DirectoryPath": str(installed.parent)}),))
        # Each other run of the check, a worktree copy, a listing, another file, and every compound form block.
        self.check_shell((f"python3 {sibling} --relay relay.txt --project p page.json", f"python3 {sibling} -h",
                          f"python3 {sibling}", f"python3 {installed} --help --direct-only",
                          f"python3 {installed} --direct-only --help", f"python3 {worktree} --help",
                          f"cat {worktree}", f"ls {sibling.parent}", f"ls {installed.parent}",
                          f"cat {installed.parent / 'other.py'}", f"cat {STEP_SCRIPT}",
                          f"python3 {installed.parent / 'other.py'} --help", f"python3 {sibling} --help | sh",
                          f"python3 {sibling} --help > out", f"python3 {sibling} --help; sh",
                          f"bash -lc 'python3 {sibling} --help && sh'", f"FOO=1 python3 {sibling} --help",
                          f"python3 -c 'print(1)' {sibling} --help", f"uv run python {sibling} --help"),
                         allowed=False)
        # A path is a copy only as an absolute path that needs no expansion: a command in list form does not expand
        # `~`, and the shell can give `$NAME` another value. A relative path needs the working folder.
        home = self.temp / "relay-home"
        home.mkdir(exist_ok=True)
        shutil.copy2(sibling, home / "approval_relay.py")
        cases = [("codex", tool_payload("codex", "shell", {"command": ["python3", "~/approval_relay.py", "--help"]},
                                        self.main)),
                 ("codex", tool_payload("codex", "shell", {"command": ["cat", "~/approval_relay.py"]}, self.main)),
                 ("claude", shell_payload("claude", "python3 ~/approval_relay.py --help", self.main)),
                 ("claude", shell_payload("claude", "python3 $RELAY_TEST_COPY --help", self.main)),
                 ("codex", shell_payload("codex", 'cat "$RELAY_TEST_COPY"', self.main)),
                 ("antigravity", shell_payload("antigravity", "python3 approval_relay.py --help", installed.parent)),
                 ("claude", tool_payload("claude", "Read", {"file_path": "~/approval_relay.py"}, self.main))]
        self.check(cases, allowed=False, env={"HOME": str(home), "RELAY_TEST_COPY": str(installed)})

    def test_t3_attachments_are_readable_not_editable(self):
        home = self.temp / "home"
        attachments = home / ".t3" / "userdata" / "attachments"
        shot = attachments / "shot.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        shot.write_bytes(b"png")
        env = {"HOME": str(home)}
        allowed = [("claude", tool_payload("claude", "Read", {"file_path": str(shot)}, self.main)),
                   ("claude", tool_payload("claude", "Grep", {"pattern": "x", "path": str(attachments)}, self.main)),
                   ("claude", tool_payload("claude", "Glob", {"pattern": "*.png", "path": str(attachments)},
                                           self.main)),
                   ("antigravity", tool_payload("antigravity", "read_file", {"Path": str(shot)}, self.main)),
                   ("antigravity", tool_payload("antigravity", "list_dir", {"DirectoryPath": str(attachments)},
                                                self.main)),
                   ("codex", shell_payload("codex", f"ls {attachments}", self.main)),
                   ("codex", shell_payload("codex", f"cat {shot}", self.main)),
                   ("codex", shell_payload("codex", f"sed -n 1,5p {shot}", self.main))]
        blocked = [("claude", tool_payload("claude", "Write", {"file_path": str(shot), "content": "x"}, self.main)),
                   ("claude", tool_payload("claude", "Glob", {"pattern": "*.png"}, self.main)),
                   ("claude", tool_payload("claude", "Glob", {"pattern": f"{attachments}/*"}, self.main)),
                   ("claude", tool_payload("claude", "Read", {"file_path": f"{attachments}/../notes.md"}, self.main)),
                   ("codex", shell_payload("codex", f"cat {attachments}/../notes.md", self.main)),
                   ("codex", shell_payload("codex", f"cat {shot} | head", self.main)),
                   ("codex", shell_payload("codex", f"rm {shot}", self.main))]
        self.check(allowed, allowed=True, env=env)
        self.check(blocked, allowed=False, env=env)
        payload = tool_payload("claude", "Read", {"file_path": str(shot)}, self.main)
        self.assert_blocks("claude", self.run_hook("claude", payload))

    def test_claude_file_edits_are_blocked(self):
        blocked = (("Write", {"file_path": str(self.lead_md), "content": "x"}),
                   ("Edit", {"file_path": str(self.lead / "new.md"), "old_string": "a", "new_string": "b"}),
                   ("MultiEdit", {"file_path": str(self.lead_md), "edits": []}),
                   ("Edit", {"file_path": str(self.exclude), "old_string": "a", "new_string": "b"}),
                   ("Write", {"file_path": str(self.main / "notes.md"), "content": "x"}),
                   ("Edit", {"file_path": str(self.main / ".gitignore"), "old_string": "a", "new_string": "b"}),
                   ("Write", {"file_path": str(self.main / ".scratch" / "520-other" / "x.md"), "content": "x"}),
                   ("Write", {"file_path": f"{self.lead}/../../notes.md", "content": "x"}),
                   ("NotebookEdit", {"notebook_path": str(self.main / "n.ipynb"), "new_source": "x"}),
                   ("Write", {"content": "x"}), ("Write", "not a dict"))
        self.check_tools("claude", (), blocked)

    def test_codex_apply_patch_is_blocked(self):
        def patch(*headers):
            body = "".join(f"*** {header}\n+line\n" for header in headers)
            return {"command": f"*** Begin Patch\n{body}*** End Patch\n"}

        lead_md = f".scratch/{LEAD_NAME}/lead.md"
        blocked = (("apply_patch", patch(f"Update File: {lead_md}")),
                   ("apply_patch", patch(f"Add File: {self.lead}/new.md", f"Update File: {self.exclude}")),
                   ("apply_patch", patch(f"Delete File: {lead_md}")),
                   ("apply_patch", patch(f"Update File: {lead_md}", "Update File: notes.md")),
                   ("apply_patch", patch("Add File: .scratch/520-other/x.md")),
                   ("apply_patch", {"command": "*** Begin Patch\n*** End Patch\n"}),
                   ("apply_patch", {}))
        self.check_tools("codex", (), blocked)

    def test_codex_runs_the_step_script_through_a_shell_wrapper_or_workdir(self):
        lead_md = f".scratch/{LEAD_NAME}/lead.md"
        allowed = (("exec_command", {"cmd": f"bash -lc 'python3 {STEP_SCRIPT} show'"}),
                   ("exec_command", {"cmd": "python3 t3_project_lead.py show", "workdir": str(STEP_SCRIPT.parent)}),
                   ("shell", {"command": ["bash", "-lc", f"python3 {STEP_SCRIPT} outcome 'a b'"]}))
        blocked = (("exec_command", {"cmd": f"bash -lc 'cat {lead_md}'"}),
                   ("exec_command", {"cmd": "cat lead.md", "workdir": str(self.lead)}),
                   ("shell", {"command": ["bash", "-lc", f"sed -n 1,3p {lead_md}"]}),
                   ("exec_command", {"cmd": "python3 t3_project_lead.py show", "workdir": str(self.main)}),
                   ("exec_command", {"cmd": "cat notes.md"}),
                   ("exec_command", {"cmd": 7}))
        self.check_tools("codex", allowed, blocked)

    def test_antigravity_file_tools(self):
        allowed = (("run_command", {"CommandLine": "python3 t3_project_lead.py show",
                                    "Cwd": str(STEP_SCRIPT.parent)}),)
        blocked = (("read_file", {"Path": str(self.lead_md)}),
                   ("list_dir", {"DirectoryPath": str(self.lead)}),
                   ("grep_search", {"SearchPath": str(self.lead), "Query": "x"}),
                   ("write_file", {"Path": str(self.lead / "new.md"), "Content": "x"}),
                   ("edit_file", {"Path": str(self.exclude), "Target": "alpha", "Replacement": "beta"}),
                   ("run_command", {"CommandLine": "cat lead.md", "Cwd": str(self.lead)}),
                   ("read_file", {"Path": str(self.main / "notes.md")}), ("read_file", {}),
                   ("grep_search", {"SearchPath": str(self.main), "Query": "x"}),
                   ("multi_replace_file_content", {"TargetFile": str(self.main / "notes.md")}),
                   ("write_file", {"Path": str(self.main / ".gitignore"), "Content": "x"}),
                   ("run_command", {"CommandLine": "git status"}))
        self.check_tools("antigravity", allowed, blocked)

    def test_native_subagent_calls_are_blocked(self):
        cases = (("claude", "Agent"), ("claude", "Task"), ("codex", "spawn_agent"),
                 ("codex", "collaborationspawn_agent"), ("antigravity", "invoke_subagent"))
        self.check([(host, tool_payload(host, name, {"prompt": "x"}, self.main)) for host, name in cases],
                   allowed=False)

    def test_mcp_and_other_tools_pass(self):
        # The step text holds the Antigravity question rule (#554).
        cases = (("claude", "mcp__t3-code__delegate_task"), ("claude", "TodoWrite"),
                 ("codex", "mcp__t3_code__t3_thread_list"), ("codex", "update_plan"),
                 ("antigravity", "ask_question"), ("claude", "mcp__t3-code__list_issues"),
                 ("claude", "mcp__t3-code__pull_request_list"), ("codex", "mcp__t3_code__list_issues"),
                 ("codex", "mcp__t3_code__pull_request_list"))
        self.check([(host, tool_payload(host, name, {"task": READ_ONLY} if name.endswith("delegate_task")
                                        else {"x": 1}, self.main)) for host, name in cases], allowed=True)

    def check_text_reads(self, cases, *, allowed):
        """Check (host, name, tool input) calls; a blocked call names the reading rule (#545)."""
        jobs = [(host, tool_payload(host, name, tool_input, self.main)) for host, name, tool_input in cases]
        self.check(jobs, allowed=allowed)
        if not allowed:
            for host, payload in jobs:
                with self.subTest(host=host, payload=payload):
                    self.assertEqual(self.run_hook(host, payload).stderr.splitlines()[1], TEXT_LINE)

    def test_read_issue_is_blocked(self):
        self.check_text_reads(text_calls(READ_ISSUE, ({"url": "https://github.com/o/r/issues/1"}, {"key": "1"}, {})),
                              allowed=False)

    def test_pull_request_read_with_text_is_blocked(self):
        # One T3 Code build names the check parameter sections (#604), and another names it include (#638).
        # Without either, a build returns its default, and the sections default holds the summary, which can
        # hold the PR body. The two parameters set to different values also block.
        values = (["summary"], ["conversation"], ["diff"], ["body"], ["comments"], ["threads"], ["checks", "summary"],
                  ["diff", "checks"], ["body", "checks", "threads", "comments", "diff"])
        inputs = ([{"number": 5, key: value} for key in ("sections", "include") for value in values]
                  + [{}, {"number": 5}, {"repository": "o/r", "includeResolved": True},
                     {"sections": ["checks"], "include": ["body"]}, {"sections": ["body"], "include": ["checks"]},
                     {"sections": ["checks"], "include": ["checks", "diff"]}])
        self.check_text_reads(text_calls(PR_READ, inputs), allowed=False)

    def test_pull_request_read_without_text_passes(self):
        # The T3 Code shape of #638 is {"number": 630, "include": ["checks"]}.
        inputs = ({"sections": ["checks"]}, {"number": 5, "sections": ["checks"]},
                  {"repository": "o/r", "includeResolved": True, "cursor": "c1", "sections": ["checks"]},
                  {"number": 630, "include": ["checks"]}, {"include": ["checks"]},
                  {"repository": "o/r", "includeResolved": True, "cursor": "c1", "include": ["checks"]},
                  {"sections": ["checks"], "include": ["checks"]})
        self.check_text_reads(text_calls(PR_READ, inputs), allowed=True)

    def test_an_unreadable_pull_request_read_is_blocked(self):
        # The hook fails closed: sections or include other than exactly ["checks"], or a tool input that is
        # not an object (Codex passes arguments that do not parse as a string).
        values = ("checks", None, [], ["checks", "checks"], [1], ["checks", None], {"checks": True}, ["Checks"],
                  ["files"])
        inputs = ([{key: value} for key in ("sections", "include") for value in values]
                  + [{"sections": ["checks"], "include": value} for value in values]
                  + [{"sections": value, "include": ["checks"]} for value in values]
                  + ["{not json", ["sections"], ["include"], None])
        self.check_text_reads(text_calls(PR_READ, inputs), allowed=False)

    def check_named(self, cases, *, allowed, line=None):
        """Check (host, name, tool input) calls; a blocked call prints `line` after the block line."""
        jobs = [(host, tool_payload(host, name, tool_input, self.main)) for host, name, tool_input in cases]
        self.check(jobs, allowed=allowed)
        if not allowed:
            for host, payload in jobs:
                with self.subTest(host=host, payload=payload):
                    self.assertEqual(self.run_hook(host, payload).stderr.splitlines()[1], line)

    def test_question_tools_are_blocked(self):
        # A lead lists in plain text and asks the user no choice question (#554).
        self.check_named(text_calls(QUESTION_TOOLS, (QUESTION_INPUT, {}, "not a dict")), allowed=False,
                         line=QUESTION_LINE)

    def test_an_answer_to_a_worker_question_is_blocked(self):
        # The hook fails closed: only list and read pass (#554).
        inputs = (RESPOND, {"action": "respond"}, {}, {"action": None}, {"action": ["list"]}, {"action": "Respond"},
                  {"action": "write"}, "not a dict", None)
        self.check_named(text_calls(PENDING, inputs), allowed=False, line=RESPOND_LINE)

    def test_a_thread_read_without_a_page_size_is_blocked(self):
        # The hook fails closed: maxCharsPerItem must be a positive integer (#632).
        inputs = ({"threadId": "worker-1"}, {"threadId": "worker-1", "itemId": "i1", "textOffset": 500},
                  *({"threadId": "worker-1", "maxCharsPerItem": value}
                    for value in (None, True, False, "8000", 0, -1, 1.5, [8000])), {}, "not a dict", None)
        self.check_named(text_calls(THREAD_READ, inputs), allowed=False, line=THREAD_LINE)

    def test_a_thread_read_with_a_page_size_passes(self):
        inputs = ({"threadId": "worker-1", "maxCharsPerItem": 8000},
                  {"threadId": "worker-1", "maxCharsPerItem": 1, "view": "activity", "limit": 5},
                  {"threadId": "worker-1", "itemId": "i1", "textOffset": 8000, "maxCharsPerItem": 20000})
        self.check_named(text_calls(THREAD_READ, inputs), allowed=True)

    def test_a_list_or_read_of_pending_requests_passes(self):
        inputs = ({"action": "list"}, {"action": "list", "threadId": "worker-1"},
                  {"action": "read", "threadId": "worker-1", "requestId": "r1"})
        self.check_named(text_calls(PENDING, inputs), allowed=True)

    def test_a_malformed_call_is_blocked(self):
        step = "python3 scripts/t3_project_lead.py show"
        cases = (("claude", tool_payload("claude", "Bash", "not a dict", self.main)),
                 ("claude", tool_payload("claude", "Bash", {"command": ["cat"]}, self.main)),
                 ("claude", tool_payload("claude", "Bash", {}, self.main)),
                 ("codex", {"session_id": SESSION, "hook_event_name": "PreToolUse", "cwd": str(self.main)}),
                 ("claude", shell_payload("claude", step, "relative/cwd")),
                 ("claude", shell_payload("claude", step, self.temp / "missing")),
                 ("claude", tool_payload("claude", "Read", {"file_path": "shot.png"}, "relative/cwd")),
                 ("antigravity", {"conversationId": SESSION, "hookEventName": "PreToolUse",
                                  "cwd": str(self.main), "toolCall": {"name": "read_file", "args": None}}))
        self.check(list(cases), allowed=False)

    def test_antigravity_denies_a_call_the_gate_cannot_check(self):
        payload = {"conversationId": SESSION, "hookEventName": "PreToolUse", "cwd": str(self.main)}
        first, second = self.block_lines("antigravity", self.run_hook("antigravity", payload))
        self.assertEqual(first, BLOCK_LINE)
        self.assertIn("The hook could not check this call", second)
        self.assertIn("Allowed: the lead actions that t3_project_lead.py start lists.", second)

    def test_a_prompt_gets_the_start_reminder(self):
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                result = self.run_hook(host, prompt_payload(host))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                self.assertEqual(json.loads(result.stdout), {"hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit", "additionalContext": REMINDER}})

    def test_a_compacted_or_resumed_lead_session_is_told_to_recover_its_step(self):
        for host in ("claude", "codex"):
            for source in ("compact", "resume", "startup", "clear", None):
                payload = {"session_id": SESSION, "cwd": str(self.main), "hook_event_name": "SessionStart",
                           "source": source, "transcript_path": "/dev/null"}
                with self.subTest(host=host, source=source):
                    result = self.run_hook(host, payload)
                    if source in ("compact", "resume"):
                        self.assertEqual((result.returncode, result.stderr), (0, ""))
                        self.assertEqual(json.loads(result.stdout), {"hookSpecificOutput": {
                            "hookEventName": "SessionStart", "additionalContext": RECOVERY}})
                    else:
                        self.assert_passes(result)
                    self.assert_passes(self.run_hook(host, dict(payload, session_id="other")))

    def test_the_lead_cannot_read_or_edit_the_users_dashboard(self):
        folder = f".scratch/{LEAD_NAME}"
        names = ("dashboard.md", "history.md", "state.json")
        self.check_shell([f"{command} {folder}/{name}" for name in names for command in ("cat", "head -5", "grep -n a")],
                         allowed=False)
        for name in names:
            path = str(self.main / folder / name)
            self.check_tools("claude", (), (("Read", {"file_path": path}), ("Write", {"file_path": path, "content": "x"}),
                                            ("Edit", {"file_path": path, "old_string": "a", "new_string": "b"})))

    def test_antigravity_reminds_the_lead_on_the_first_call_of_each_turn(self):
        payload = {"conversationId": SESSION, "hookEventName": "PreInvocation", "lastUserInput": "Next task."}
        for steps in ((1, 4, 6), (8, 11, 13)):
            for number, count in enumerate(steps):
                with self.subTest(invocation=number, steps=count):
                    result = self.run_hook("antigravity", dict(payload, invocationNum=number, initialNumSteps=count))
                    if number:
                        self.assert_passes(result)
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stderr, "")
                        self.assertEqual(json.loads(result.stdout), {
                            "injectSteps": [{"systemMessage": {"systemMessage": REMINDER}}]})

    def test_antigravity_skips_the_reminder_without_a_record_or_valid_counter(self):
        payload = {"conversationId": SESSION, "hookEventName": "PreInvocation"}
        self.check([("antigravity", event) for event in (
            payload, dict(payload, conversationId="other", invocationNum=0),
            dict(payload, invocationNum=False), dict(payload, invocationNum=0.0),
            dict(payload, invocationNum="0"))], allowed=True)

    def test_other_events_pass(self):
        payload = shell_payload("claude", "git status", self.main)
        payload["hook_event_name"] = "PostToolUse"
        self.assert_passes(self.run_hook("claude", payload))

    def check_tools(self, host, allowed, blocked):
        for cases, expected in ((allowed, True), (blocked, False)):
            self.check([(host, tool_payload(host, name, tool_input, self.main)) for name, tool_input in cases],
                       allowed=expected)


class ToolResultReadTests(HookCase):
    """A recorded session reads the tool outputs that Claude Code saved for it (#621): a lead could not
    read a long `show` output."""

    def setUp(self):
        super().setUp()
        self.record()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.project = Path(temp_dir.name).resolve() / "projects" / "-repo"
        self.transcript = self.project / f"{SESSION}.jsonl"
        self.results = self.project / SESSION / "tool-results"
        self.saved = self.results / "btcdkaz4q.txt"
        self.other = self.project / "other-session" / "tool-results" / "b1.txt"
        for path in (self.transcript, self.saved, self.other):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Lead state: x\n", encoding="utf-8")

    def check_reads(self, cases, *, allowed, transcript=None):
        jobs = []
        for host, name, tool_input in cases:
            payload = tool_payload(host, name, tool_input, self.main)
            payload["transcript_path"] = str(self.transcript) if transcript is None else transcript
            if transcript is False:
                payload.pop("transcript_path")
            jobs.append((host, payload))
        self.check(jobs, allowed=allowed)

    def test_a_saved_tool_output_of_this_session_is_readable(self):
        self.check_reads((("claude", "Read", {"file_path": str(self.saved)}),
                          ("claude", "Read", {"file_path": str(self.saved), "offset": 200, "limit": 200}),
                          ("claude", "Bash", {"command": f"head -c 4000 {self.saved}"}),
                          ("claude", "Bash", {"command": f"sed -n 1,80p '{self.saved}'"}),
                          ("claude", "Bash", {"command": f"ls {self.results}"}),
                          ("claude", "Grep", {"pattern": "Decisions", "path": str(self.results)}),
                          ("codex", "Bash", {"command": f"cat {self.saved}"})), allowed=True)

    def shell_block(self, command, env=None):
        payload = shell_payload("claude", command, self.main)
        payload["transcript_path"] = str(self.transcript)
        return self.block_lines("claude", self.run_hook("claude", payload, env=env))

    def test_grep_of_the_transcript_names_the_refused_path(self):
        for command in (r"grep -o -m 40 -e '.\{0,300\}remote branch deletion.\{0,200\}'",
                        "grep -o -m 20 -e '[^.]*remote branch deletion[^.]*'"):
            with self.subTest(command=command):
                lines = self.shell_block(f"{command} {self.transcript}")
                self.assertEqual(lines, [BLOCK_LINE, f"A lead may not read '{self.transcript}'. {READ_LINE}"])

    def test_refused_grep_flag_gets_command_guidance(self):
        first, guidance = self.shell_block(f"grep -f patterns {self.transcript}")
        self.assertEqual(first, BLOCK_LINE)
        self.assertTrue(guidance.startswith("Allowed commands:"), guidance)

    def test_shell_read_names_only_the_refused_operand_without_expanding_it(self):
        for command in (f'cat {self.saved} "$TRANSCRIPT"', 'grep pattern "$TRANSCRIPT" -- other.txt'):
            with self.subTest(command=command):
                lines = self.shell_block(command, env={"TRANSCRIPT": str(self.transcript)})
                self.assertEqual(lines, [BLOCK_LINE, f"A lead may not read '$TRANSCRIPT'. {READ_LINE}"])

    def test_other_saved_outputs_are_blocked(self):
        blocked = (("claude", "Read", {"file_path": str(self.other)}),
                   ("claude", "Read", {"file_path": str(self.transcript)}),
                   ("claude", "Read", {"file_path": f"{self.results}/../../other-session/tool-results/b1.txt"}),
                   ("claude", "Bash", {"command": f"cat {self.saved} | head"}))
        self.check_reads(blocked, allowed=False)
        payload = tool_payload("claude", "Read", {"file_path": str(self.other)}, self.main)
        payload["transcript_path"] = str(self.transcript)
        self.assertEqual(self.run_hook("claude", payload).stderr.splitlines(), [BLOCK_LINE, READ_LINE])
        mine = (("claude", "Read", {"file_path": str(self.saved)}), ("codex", "Bash", {"command": f"cat {self.saved}"}))
        # The rule needs the transcript path of this session, as Claude Code gives it.
        for transcript in (False, str(self.project / "other-session.jsonl"), f"{SESSION}.jsonl", 7):
            with self.subTest(transcript=transcript):
                self.check_reads(mine, allowed=False, transcript=transcript)
        self.check([("antigravity", tool_payload("antigravity", "read_file", {"Path": str(self.saved)},
                                                 self.main))], allowed=False)


if __name__ == "__main__":
    unittest.main()
