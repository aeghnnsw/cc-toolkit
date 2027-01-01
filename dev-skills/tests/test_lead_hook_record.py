"""Session record checks of the t3-project-lead hook.

A session without a record passes every call. These tests check which calls record a session, the
hook stamp that an allowed start call writes, and the unmark that removes the record of a thread
that is not the lead.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest

from t3_project_lead_hook_support import (DAY, HOSTS, LEAD_THREAD, ORGANIZE, OTHER_PROJECT_CALLS, OWNER_THREAD,
                                          PENDING, PLUGIN_ROOT, PR_READ, QUESTION_INPUT, QUESTION_TOOLS, READ_ISSUE,
                                          RESPOND, SESSION, STEP_SCRIPT, THREAD_READ, WORKER_THREAD, HookCase,
                                          project_calls, prompt_payload, shell_payload, tool_payload,
                                          write_lead_state)

# The file that the hook writes in the lead folder for each start call that it allows (#707).
HOOK_STAMP = "hook-stamp"
# The block of an unmark that the hook refuses (#612), and the start of its second line.
UNMARK_LINE = "BLOCKED: t3-project-lead: The hook keeps the lead record of this session."
UNMARK_REASON = "It removes the record only when it can tell that this thread is not the lead: "


class SessionWithoutRecordTests(HookCase):
    def test_a_call_outside_the_lead_list_passes_silently(self):
        self.check([(host, payload) for host in HOSTS
                    for payload in (shell_payload(host, "git status | head", self.main),
                                    tool_payload(host, "Agent", {"prompt": "x"}, self.main),
                                    tool_payload(host, "Bash", "not a dict", self.main))], allowed=True)
        self.assertFalse(self.state.exists())

    def test_no_session_id_or_bad_input_passes_silently(self):
        self.record()
        jobs = []
        for host in HOSTS:
            no_id = shell_payload(host, "git status", self.main)
            no_id.pop("session_id", None)
            no_id.pop("conversationId", None)
            jobs += [(host, payload) for payload in (
                no_id, "not json", "[1, 2]", "", f'{{"session_id": "{SESSION}", "conversationId": "{SESSION}"',
                shell_payload(host, "git status", self.main, session="../" + SESSION),
                shell_payload(host, "git status", self.main, session=".."))]
        self.check(jobs, allowed=True)

    def test_a_prompt_gets_no_reminder(self):
        self.check([(host, prompt_payload(host)) for host in ("claude", "codex")], allowed=True)

    def test_issue_and_pr_text_reads_pass(self):
        jobs = [(host, tool_payload(host, name, tool_input, self.main))
                for host in ("claude", "codex")
                for name, tool_input in ([(name, {"url": "https://github.com/o/r/issues/1"})
                                          for name in READ_ISSUE[host]]
                                         + [(name, {"sections": ["summary", "diff"]}) for name in PR_READ[host]])]
        self.check(jobs, allowed=True)
        self.assertFalse(self.state.exists())

    def test_questions_and_answers_pass(self):
        jobs = [(host, tool_payload(host, name, QUESTION_INPUT, self.main))
                for host in ("claude", "codex") for name in QUESTION_TOOLS[host]]
        jobs += [(host, tool_payload(host, name, RESPOND, self.main)) for host in ("claude", "codex")
                 for name in PENDING[host]]
        self.check(jobs, allowed=True)
        self.assertFalse(self.state.exists())

    def test_thread_reads_pass(self):
        self.check([(host, tool_payload(host, name, {"threadId": "worker-1"}, self.main))
                    for host in ("claude", "codex") for name in THREAD_READ[host]], allowed=True)
        self.assertFalse(self.state.exists())

    def test_settles_pass(self):
        self.check([(host, tool_payload(host, name, tool_input, self.main))
                    for host in ("claude", "codex") for name in ORGANIZE[host]
                    for tool_input in ({"action": "settle"}, {"action": "settle", "threadId": WORKER_THREAD},
                                       {"action": "archive"})],
                   allowed=True, env={"T3CODE_THREAD_ID": LEAD_THREAD})
        self.assertFalse(self.state.exists())

    def test_calls_of_another_project_pass(self):
        self.check([(host, tool_payload(host, name, tool_input, self.main))
                    for host, name, tool_input in project_calls(OTHER_PROJECT_CALLS)], allowed=True)
        self.assertFalse(self.state.exists())

    def test_issues_without_a_thread_link_pass(self):
        self.check([(host, tool_payload(host, name, tool_input, self.main))
                    for host, name, tool_input in project_calls(
                        {"create_issue": ({"title": "Fix it", "body": "Facts."}, {"title": "Fix it"})})],
                   allowed=True)
        self.assertFalse(self.state.exists())

    def test_antigravity_reads_the_conversation_id_not_a_session_id(self):
        self.record()
        payload = shell_payload("antigravity", "git status", self.main, session="other")
        payload["session_id"] = SESSION
        self.assert_passes(self.run_hook("antigravity", payload))


class RecordTests(HookCase):
    """A start records a session only in the thread that owns the lead state (#612). Unless a check
    names another thread, the hook runs in the owner's thread, and the main work tree and the folder of
    the installed copy each hold a lead state of that owner."""

    def setUp(self):
        super().setUp()
        self.addCleanup(shutil.rmtree, self.installed.parents[1] / ".scratch", True)
        for root in (self.main, self.installed.parents[1]):
            self.addCleanup(write_lead_state(root, OWNER_THREAD).unlink, missing_ok=True)

    def run_hook(self, host, payload, env=None):
        return super().run_hook(host, payload, {"T3CODE_THREAD_ID": OWNER_THREAD, **(env or {})})

    def assert_records(self, host, payload, env=None, recorded=True):
        shutil.rmtree(self.state, ignore_errors=True)
        self.assert_passes(self.run_hook(host, payload, env))
        self.assertEqual((self.state / SESSION).is_file(), recorded)

    def test_a_prompt_of_the_owner_thread_gets_the_reminder_and_records_nothing(self):
        """T3 Code can continue the lead thread in a new session, which has no record."""
        prompt = prompt_payload("claude", cwd=self.main)
        named = dict(prompt, prompt=f"Run {STEP_SCRIPT} start")
        results = [self.run_hook("claude", payload) for payload in (prompt, named)]
        self.assertFalse(self.state.exists())
        self.record()
        recorded = self.run_hook("claude", prompt)
        self.assertIn("This is a t3-project-lead session.", recorded.stdout)
        for result in results:
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, recorded.stdout, ""))

    def test_a_prompt_without_a_confirmed_owner_gets_no_reminder(self):
        prompt = prompt_payload("claude", cwd=self.main)
        no_cwd = {key: value for key, value in prompt.items() if key != "cwd"}
        for payload, env in ((prompt, {"T3CODE_THREAD_ID": WORKER_THREAD}), (prompt, {"T3CODE_THREAD_ID": ""}),
                             (prompt_payload("claude", cwd=self.dev), {}), (no_cwd, {}),
                             (prompt_payload("claude", cwd="relative/cwd"), {}), (prompt, {"PATH": "/nonexistent"})):
            with self.subTest(cwd=payload.get("cwd"), env=env):
                self.assert_records("claude", payload, env, recorded=False)
        # The environment of a Codex hook does not name its own thread, and the tool call is no prompt.
        split = str(STEP_SCRIPT).replace("lead.py", '"lead".py')
        for host, payload in (("codex", prompt), ("antigravity", {"conversationId": SESSION, "cwd": str(self.main),
                                                                   "hookEventName": "PreInvocation",
                                                                   "invocationNum": 0}),
                              ("claude", tool_payload("claude", "Bash", {"command": f"python3 {split} start",
                                                                       "description": "UserPromptSubmit"},
                                                     self.main))):
            with self.subTest(host=host, event=payload.get("hook_event_name")):
                self.assert_records(host, payload, recorded=False)
        write_lead_state(self.main, None)
        self.assert_records("claude", prompt, recorded=False)
        write_lead_state(self.main, OWNER_THREAD).write_text("{not json", encoding="utf-8")
        self.assert_records("claude", prompt, recorded=False)
        write_lead_state(self.main, OWNER_THREAD)
        second = write_lead_state(self.main, OWNER_THREAD, "20261126-lead-two")
        self.addCleanup(shutil.rmtree, second.parent, True)
        self.assert_records("claude", prompt, recorded=False)

    def test_a_start_in_another_thread_records_nothing(self):
        """Issue #612: a worker ran start, and the hook blocked its work as a lead's."""
        start = f'python3 "{STEP_SCRIPT}" start'
        for host in HOSTS:
            # A worker in the lead's work tree, and a worker in its own worktree, with no lead state.
            for cwd, thread in ((self.main, WORKER_THREAD), (self.dev, WORKER_THREAD), (self.dev, OWNER_THREAD),
                                (self.dev, "")):
                with self.subTest(host=host, cwd=cwd, thread=thread):
                    self.assert_records(host, shell_payload(host, start, cwd), {"T3CODE_THREAD_ID": thread},
                                        recorded=False)
        self.assert_records("claude", shell_payload("claude", f"S={STEP_SCRIPT}; python3 $S start | head", self.main),
                            {"T3CODE_THREAD_ID": WORKER_THREAD}, recorded=False)

    def test_init_and_takeover_record_the_session(self):
        """Issue #612: init and takeover make a lead in any thread."""
        commands = (f"python3 {STEP_SCRIPT} init x", f"python3 {STEP_SCRIPT} init x --also",
                    f"python3 {STEP_SCRIPT} init --also x", f"python3 '{self.installed}' takeover",
                    f"S={STEP_SCRIPT}; python3 $S takeover 2>&1 | head -20",
                    f"S={STEP_SCRIPT}; python3 $S init x | head")
        for index, command in enumerate(commands):
            host = HOSTS[index % len(HOSTS)]
            for thread in (WORKER_THREAD, ""):
                with self.subTest(host=host, command=command, thread=thread):
                    self.assert_records(host, shell_payload(host, command, self.dev), {"T3CODE_THREAD_ID": thread})

    def test_init_or_takeover_with_other_words_records_nothing(self):
        for command in (f"python3 {STEP_SCRIPT} init", f"python3 {STEP_SCRIPT} init -h",
                        f"python3 {STEP_SCRIPT} init x y", f"python3 {STEP_SCRIPT} init x --also --also",
                        f"python3 {STEP_SCRIPT} takeover x", f"python3 {self.dev_script} takeover",
                        f"python3 {STEP_SCRIPT} unmark"):
            with self.subTest(command=command):
                self.assert_records("claude", shell_payload("claude", command, self.main), recorded=False)

    def test_a_start_that_the_hook_cannot_check_records_the_session(self):
        """Issue #612: the check fails closed. When a lead state may be there and the hook cannot tell its
        owner, a start records the session."""
        start = f'python3 "{STEP_SCRIPT}" start'
        self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""})
        self.assert_records("claude", shell_payload("claude", start, "relative/cwd"),
                            {"T3CODE_THREAD_ID": WORKER_THREAD})
        self.assert_records("claude", shell_payload("claude", f"cd {self.dev} && {start}", self.dev),
                            {"T3CODE_THREAD_ID": WORKER_THREAD})
        self.assert_records("claude", shell_payload("claude", start, self.main),
                            {"T3CODE_THREAD_ID": WORKER_THREAD, "PATH": "/nonexistent"})
        second = self.main / ".scratch" / "20261126-lead-two"
        self.addCleanup(shutil.rmtree, second, True)
        for owner, text in ((None, None), (OWNER_THREAD, "{not json"), (OWNER_THREAD, None)):
            state = write_lead_state(self.main, owner)
            if text is not None:
                state.write_text(text, encoding="utf-8")
            if owner is not None and text is None:
                # The third case: two lead states in one work tree.
                write_lead_state(self.main, OWNER_THREAD, second.name)
            with self.subTest(owner=owner, text=text):
                self.assert_records("antigravity", shell_payload("antigravity", start, self.main),
                                    {"T3CODE_THREAD_ID": WORKER_THREAD})

    def test_a_codex_start_records_only_a_session_that_the_lead_state_lists(self):
        """Issue #672: a Codex hook has no T3CODE_THREAD_ID. Its payload's session_id is the CODEX_SESSION_ID of
        the thread's shell commands, which the step script lists for the owner."""
        start = f'python3 "{STEP_SCRIPT}" start'
        listed = {"thread": OWNER_THREAD, "ids": ["codex-0", SESSION]}
        other = {"thread": OWNER_THREAD, "ids": ["codex-0"]}
        for sessions, recorded in ((listed, True), (other, False)):
            write_lead_state(self.main, OWNER_THREAD, sessions=sessions)
            with self.subTest(sessions=sessions):
                self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""},
                                    recorded=recorded)
        # With T3CODE_THREAD_ID, the thread decides, as before.
        self.assert_records("codex", shell_payload("codex", start, self.main))
        self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": WORKER_THREAD},
                            recorded=False)
        # Only Codex gives the step script the session ID, so the Claude Code and Antigravity hooks keep the rule.
        for host in ("claude", "antigravity"):
            with self.subTest(host=host):
                self.assert_records(host, shell_payload(host, start, self.main), {"T3CODE_THREAD_ID": ""})
        # The check fails closed: a list that the hook cannot use records the session. An older script's takeover
        # keeps the list of the earlier owner, and an empty list does not tell Claude Code from a Codex shell without
        # CODEX_SESSION_ID.
        for sessions in ({"thread": WORKER_THREAD, "ids": ["codex-0"]}, {"thread": OWNER_THREAD, "ids": "codex-0"},
                         {"thread": OWNER_THREAD, "ids": []},
                         {"thread": OWNER_THREAD}, {"thread": OWNER_THREAD, "ids": ["codex-0", 1]},
                         {"thread": OWNER_THREAD, "ids": [""]}, ["codex-0"], "codex-0", False):
            write_lead_state(self.main, OWNER_THREAD, sessions=sessions)
            with self.subTest(sessions=sessions):
                self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""})
        write_lead_state(self.main, None, sessions=other)
        self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""})
        write_lead_state(self.main, f" {OWNER_THREAD} ", sessions={"thread": f" {OWNER_THREAD} ", "ids": ["codex-0"]})
        self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""})
        write_lead_state(self.main, OWNER_THREAD, sessions=other).write_text("{not json", encoding="utf-8")
        self.assert_records("codex", shell_payload("codex", start, self.main), {"T3CODE_THREAD_ID": ""})

    def test_start_from_the_hooks_own_copy_records_the_session(self):
        for host in HOSTS:
            # A session with a new ID after a context summary can run start --steps first.
            for words in ("start", "start --steps"):
                with self.subTest(host=host, words=words):
                    shutil.rmtree(self.state, ignore_errors=True)
                    result = self.run_hook(host, shell_payload(host, f'python3 "{STEP_SCRIPT}" {words}', self.main))
                    self.assert_passes(result)
                    self.assertTrue((self.state / SESSION).is_file())
                    self.assertEqual((self.state / SESSION).read_text(), "")

    def test_codex_command_forms_record_the_session(self):
        command = f"python3 '{STEP_SCRIPT}' start"
        for tool_input in ({"cmd": command}, {"cmd": f'bash -lc "{command}"'},
                           {"command": ["bash", "-lc", command]}):
            with self.subTest(tool_input=tool_input):
                shutil.rmtree(self.state, ignore_errors=True)
                name = "exec_command" if "cmd" in tool_input else "shell"
                self.assert_passes(self.run_hook("codex", tool_payload("codex", name, tool_input, self.main)))
                self.assertTrue((self.state / SESSION).is_file())

    def test_a_relative_or_variable_path_resolves_before_the_check(self):
        cases = (("python scripts/t3_project_lead.py start", self.installed.parents[1], {}),
                 ('python3 "$LEAD_TEST_ROOT/scripts/t3_project_lead.py" start', self.main,
                  {"LEAD_TEST_ROOT": str(PLUGIN_ROOT)}),
                 ("python3 ${LEAD_TEST_ROOT}/scripts/t3_project_lead.py start", self.main,
                  {"LEAD_TEST_ROOT": str(PLUGIN_ROOT)}))
        for command, cwd, env in cases:
            with self.subTest(command=command):
                shutil.rmtree(self.state, ignore_errors=True)
                self.assert_passes(self.run_hook("claude", shell_payload("claude", command, cwd), env))
                self.assertTrue((self.state / SESSION).is_file())

    def test_start_from_a_copy_outside_every_git_work_tree_records_the_session(self):
        self.assert_passes(self.run_hook("codex", shell_payload("codex", f"python3 {self.installed} start",
                                                                self.main)))
        self.assertTrue((self.state / SESSION).is_file())

    def test_a_worktree_copy_or_another_step_records_nothing(self):
        for host in HOSTS:
            for command in (f"python3 {self.dev_script} start",
                            "python3 dev-skills/scripts/t3_project_lead.py start",
                            f"python3 {STEP_SCRIPT} plan",
                            f"S={self.dev_script}; python3 $S start 2>&1 | head -80",
                            f"cat {self.installed} start",
                            f"python3 {STEP_SCRIPT.parent / 'missing' / 't3_project_lead.py'} start"):
                with self.subTest(host=host, command=command):
                    self.assert_passes(self.run_hook(host, shell_payload(host, command, self.dev)))
        self.assertFalse((self.state / SESSION).exists())

    def test_start_with_more_words_records_nothing(self):
        for host in HOSTS:
            for command in (f"python3 {STEP_SCRIPT} start extra", f"python3 {self.installed} start --x 1"):
                with self.subTest(host=host, command=command):
                    self.assert_passes(self.run_hook(host, shell_payload(host, command, self.main)))
        self.assertFalse((self.state / SESSION).exists())

    def test_start_in_a_command_list_records_the_session(self):
        """Issue #574: a lead ran `start` only in command lists, and the hook kept no record."""
        commands = (f"S={STEP_SCRIPT}; python3 $S start 2>&1 | head -80",
                    f'S="{STEP_SCRIPT}" && python3 "$S" start',
                    f"export S='{self.installed}'; python3 \"${{S}}\" start > /dev/null",
                    f"python3 {STEP_SCRIPT} start | cat",
                    f"git status; python3 '{STEP_SCRIPT}' start &>/dev/null  # refresh",
                    f"cd {self.main} && python3 {STEP_SCRIPT} start\necho done")
        jobs = [(HOSTS[index % len(HOSTS)], command) for index, command in enumerate(commands)]
        jobs += [(host, commands[0]) for host in HOSTS[1:]]
        jobs += [("codex", {"command": ["bash", "-lc", commands[0]]}),
                 ("codex", {"cmd": f"bash -lc 'S={STEP_SCRIPT}; python3 \"$S\" start | head'"})]
        for host, command in jobs:
            with self.subTest(host=host, command=command):
                shutil.rmtree(self.state, ignore_errors=True)
                if isinstance(command, dict):
                    payload = tool_payload(host, "shell" if "command" in command else "exec_command", command,
                                           self.main)
                else:
                    payload = shell_payload(host, command, self.main)
                self.assert_passes(self.run_hook(host, payload))
                self.assertTrue((self.state / SESSION).is_file())

    def test_a_command_list_without_a_proven_start_records_nothing(self):
        """Issue #574: the hook records only a start that it can resolve to a qualifying script."""
        commands = (f"S={STEP_SCRIPT}; python3 $S start extra | cat",
                    f"echo 'python3 {STEP_SCRIPT} start'; true",
                    f"grep -n 'python3 {STEP_SCRIPT} start' notes.md | head",
                    f"S={STEP_SCRIPT} python3 $S start | cat",
                    f"S={STEP_SCRIPT} | python3 $S start",
                    f"S={STEP_SCRIPT} & python3 $S start",
                    f"S=$(echo {STEP_SCRIPT}); python3 $S start",
                    f"cat <(python3 {STEP_SCRIPT} start); true",
                    f"(python3 {STEP_SCRIPT} start) | cat",
                    f"{{ python3 {STEP_SCRIPT} start; }} 2>&1 | head",
                    f"cat <<EOF\npython3 {STEP_SCRIPT} start\nEOF",
                    f"python3 $LEAD_TEST_UNSET/{STEP_SCRIPT.name} start | cat",
                    f"cd {self.temp} && python scripts/t3_project_lead.py start | cat",
                    f"{{ true; python3 {STEP_SCRIPT} start; }} | cat",
                    f"{{\npython3 {STEP_SCRIPT} start\n}}",
                    f"function f {{\npython3 {STEP_SCRIPT} start\n}}",
                    f"{{ true; S={STEP_SCRIPT}; }} | cat; python3 $S start",
                    f"if false\nthen\npython3 {STEP_SCRIPT} start\nfi",
                    f"S={STEP_SCRIPT}; unset S; python3 $S start",
                    f"S={STEP_SCRIPT}; S+=x; python3 $S start",
                    f"S={STEP_SCRIPT}; IFS=/; python3 $S start",
                    f"builtin cd {self.temp} && python scripts/t3_project_lead.py start",
                    f"exit; python3 {STEP_SCRIPT} start",
                    f"python3 {STEP_SCRIPT} start ;;")
        for index, command in enumerate(commands):
            host = HOSTS[index % len(HOSTS)]
            with self.subTest(host=host, command=command):
                self.assert_passes(self.run_hook(host, shell_payload(host, command, PLUGIN_ROOT)))
        self.assertFalse((self.state / SESSION).exists())

    def test_an_invalid_session_id_records_nothing(self):
        payload = shell_payload("claude", f"python3 {STEP_SCRIPT} start", self.main, session="../escape")
        self.assert_passes(self.run_hook("claude", payload))
        self.assertFalse((self.state.parent / "escape").exists())
        self.assertFalse(self.state.exists() and any(self.state.iterdir()))

    def test_a_new_record_deletes_records_older_than_30_days(self):
        self.state.mkdir(parents=True)
        old = self.state / "old-session"
        recent = self.state / "recent-session"
        for path, age in ((old, 31 * DAY), (recent, 29 * DAY)):
            path.touch()
            stamp = time.time() - age
            os.utime(path, (stamp, stamp))
        self.assert_passes(self.run_hook("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} start",
                                                                 self.main)))
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        self.assertTrue((self.state / SESSION).exists())


class HookStampTests(HookCase):
    """Each start call that the hook allows writes the hook stamp in the lead folder, so that start can tell
    when no hook ran for its call (#707): Codex skipped the dev-skills hooks after a plugin update."""

    def setUp(self):
        super().setUp()
        # A folder outside every Git work tree, with a lead state of the lead thread.
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.tree = Path(temp_dir.name).resolve()
        self.stamp = write_lead_state(self.tree, LEAD_THREAD).parent / HOOK_STAMP

    def assert_stamp(self, host, payload, *, written, recorded=False, env=None, code=0):
        """Run the hook in a session that it has recorded or not, and check its exit status and the stamp."""
        shutil.rmtree(self.state, ignore_errors=True)
        if recorded:
            self.record()
        self.stamp.unlink(missing_ok=True)
        result = self.run_hook(host, payload, {"T3CODE_THREAD_ID": LEAD_THREAD, **(env or {})})
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(self.stamp.is_file(), written, payload)

    def test_a_start_call_writes_the_hook_stamp(self):
        commands = (f'python3 "{STEP_SCRIPT}" start', f"python3 {STEP_SCRIPT} start --steps",
                    f"python3 '{self.installed}' start")
        for host in HOSTS:
            for command in commands:
                for recorded in (False, True):
                    with self.subTest(host=host, command=command, recorded=recorded):
                        self.assert_stamp(host, shell_payload(host, command, self.tree), written=True,
                                          recorded=recorded)
        # A start in a command list of a session that the hook has not recorded, and a start of another thread.
        self.assert_stamp("claude", shell_payload("claude", f"S={STEP_SCRIPT}; python3 $S start | head", self.tree),
                          written=True)
        self.assert_stamp("codex", shell_payload("codex", f"python3 {STEP_SCRIPT} start", self.tree), written=True,
                          env={"T3CODE_THREAD_ID": WORKER_THREAD})
        self.assertRegex(self.stamp.read_text(encoding="utf-8"), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\n$")

    def test_other_calls_write_no_hook_stamp(self):
        cases = (
            # A start that the gate blocks in a recorded session runs no step.
            ("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} start | head -5", self.tree), True, 2),
            ("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} show", self.tree), True, 0),
            ("codex", shell_payload("codex", f"python3 {STEP_SCRIPT} show", self.tree), False, 0),
            # A developer's copy inside a Git work tree is no step script of the hook.
            ("claude", shell_payload("claude", f"python3 {self.dev_script} start", self.tree), False, 0),
            # The hook cannot follow a cd, so the start of the owner asks for a second start.
            ("claude", shell_payload("claude", f"cd {self.tree} && python3 {STEP_SCRIPT} start", self.tree), False, 0),
            ("codex", prompt_payload("codex", cwd=self.tree), True, 0),
            ("claude", tool_payload("claude", "Read", {"file_path": str(STEP_SCRIPT)}, self.tree), True, 2))
        for host, payload, recorded, code in cases:
            with self.subTest(host=host, payload=payload, recorded=recorded):
                self.assert_stamp(host, payload, written=False, recorded=recorded, code=code)
        # A start in a work tree without a lead state writes no stamp there.
        self.assert_stamp("claude", shell_payload("claude", f"python3 {STEP_SCRIPT} start", self.dev), written=False)
        self.assertEqual(list((self.dev / ".scratch").glob("*/" + HOOK_STAMP)), [])


class UnmarkTests(HookCase):
    """`unmark` removes the record of a session whose thread is not a lead (#612). The main work tree holds
    a lead state that the lead thread owns; the developer's worktree is a worker's worktree."""

    def setUp(self):
        super().setUp()
        self.record()
        self.lead_state = write_lead_state(self.main, OWNER_THREAD)
        self.addCleanup(self.lead_state.unlink, missing_ok=True)
        self.unmark = f'python3 "{STEP_SCRIPT}" unmark'

    def check_unmark(self, cwd, thread, reason=None, extra=None):
        """Run unmark in `cwd` in a session of T3 thread `thread`, with the variables `extra` added; with a
        `reason`, check that the hook blocks it with that reason and keeps the record."""
        before = self.lead_state.read_bytes() if self.lead_state.exists() else None
        for host in HOSTS:
            with self.subTest(host=host, cwd=cwd, thread=thread):
                self.record()
                result = self.run_hook(host, shell_payload(host, self.unmark, cwd),
                                       {"T3CODE_THREAD_ID": thread, **(extra or {})})
                if reason is None:
                    self.assert_passes(result)
                    self.assertFalse((self.state / SESSION).exists())
                else:
                    first, second = self.block_lines(host, result)
                    self.assertEqual(first, UNMARK_LINE)
                    self.assertTrue(second.startswith(UNMARK_REASON), second)
                    self.assertIn(reason, second)
                    self.assertTrue((self.state / SESSION).is_file())
        self.assertEqual(self.lead_state.read_bytes() if self.lead_state.exists() else None, before)

    def test_unmark_removes_the_record_of_a_worker(self):
        self.check_unmark(self.dev, WORKER_THREAD)
        self.check_unmark(self.main, WORKER_THREAD)

    def test_unmark_keeps_the_record_of_a_lead(self):
        # The owner of a lead state, also in another worktree of the repository.
        self.check_unmark(self.main, OWNER_THREAD, "this thread owns the lead state")
        self.check_unmark(self.dev, OWNER_THREAD, "this thread owns the lead state")
        # A lead after finish: only the user settles a lead thread, so the hook keeps its record.
        self.lead_state.unlink()
        self.check_unmark(self.dev, WORKER_THREAD, "no worktree of this repository holds a lead state")

    def test_an_unmark_that_the_hook_cannot_check_keeps_the_record(self):
        self.check_unmark(self.dev, "", "no T3CODE_THREAD_ID")
        self.check_unmark("relative/cwd", WORKER_THREAD, "the call has no absolute cwd")
        write_lead_state(self.main, None)
        self.check_unmark(self.dev, WORKER_THREAD, "has no owner")
        self.lead_state.write_text("{not json", encoding="utf-8")
        self.check_unmark(self.dev, WORKER_THREAD, "cannot read the lead states")
        write_lead_state(self.main, OWNER_THREAD)
        self.check_unmark(self.dev, WORKER_THREAD, "could not check the lead states", extra={"PATH": "/nonexistent"})

    def test_a_codex_unmark_without_the_thread_checks_the_owner_sessions(self):
        """Issue #672: a Codex hook has no T3CODE_THREAD_ID, so the owner sessions of each lead state decide."""
        def unmark(host, reason=None):
            self.record()
            result = self.run_hook(host, shell_payload(host, self.unmark, self.dev), {"T3CODE_THREAD_ID": ""})
            if reason is None:
                self.assert_passes(result)
                self.assertFalse((self.state / SESSION).exists())
            else:
                first, second = self.block_lines(host, result)
                self.assertEqual((first, second.startswith(UNMARK_REASON)), (UNMARK_LINE, True), second)
                self.assertIn(reason, second)
                self.assertTrue((self.state / SESSION).is_file())

        other = {"thread": OWNER_THREAD, "ids": ["codex-0"]}
        write_lead_state(self.main, OWNER_THREAD, sessions=other)
        unmark("codex")
        # Only Codex gives the step script the session ID.
        for host in ("claude", "antigravity"):
            with self.subTest(host=host):
                unmark(host, "no T3CODE_THREAD_ID")
        write_lead_state(self.main, OWNER_THREAD, sessions={"thread": OWNER_THREAD, "ids": ["codex-0", SESSION]})
        unmark("codex", "lists this Codex session as its owner's")
        # The check fails closed: each lead state of the repository must list its owner's sessions.
        for sessions in (None, {"thread": WORKER_THREAD, "ids": ["codex-0"]}, {"thread": OWNER_THREAD, "ids": "x"},
                         {"thread": OWNER_THREAD, "ids": []}):
            write_lead_state(self.main, OWNER_THREAD, sessions=sessions)
            with self.subTest(sessions=sessions):
                unmark("codex", "lists no Codex session of its owner")
        write_lead_state(self.main, None, sessions=other)
        unmark("codex", "has no owner")
        write_lead_state(self.main, OWNER_THREAD, sessions=other)
        second = write_lead_state(self.dev, LEAD_THREAD, "20261203-lead-two")
        self.addCleanup(shutil.rmtree, second.parents[1], True)
        unmark("codex", f"the lead state {second.parent} lists no Codex session of its owner")
        write_lead_state(self.dev, LEAD_THREAD, "20261203-lead-two", {"thread": LEAD_THREAD, "ids": ["codex-9"]})
        unmark("codex")

    def test_an_unmark_in_another_folder_keeps_the_record(self):
        # The record covers the whole session, and a Codex workdir or an Antigravity Cwd can name a folder of
        # another repository, so the call must run in the session's cwd.
        cases = (("codex", "exec_command", {"cmd": self.unmark, "workdir": str(self.dev)}),
                 ("antigravity", "run_command", {"CommandLine": self.unmark, "Cwd": str(self.dev)}))
        for host, name, tool_input in cases:
            with self.subTest(host=host):
                result = self.run_hook(host, tool_payload(host, name, tool_input, self.main),
                                       {"T3CODE_THREAD_ID": WORKER_THREAD})
                self.assertEqual(self.block_lines(host, result), [
                    UNMARK_LINE, UNMARK_REASON + "the call names a folder other than the session's cwd."])
                self.assertTrue((self.state / SESSION).is_file())
        same = tool_payload("codex", "exec_command", {"cmd": self.unmark, "workdir": str(self.main)}, self.main)
        self.assert_passes(self.run_hook("codex", same, {"T3CODE_THREAD_ID": WORKER_THREAD}))
        self.assertFalse((self.state / SESSION).exists())

    def test_unmark_with_more_words_is_no_unmark(self):
        self.check([(host, shell_payload(host, f"{self.unmark} now", self.dev)) for host in HOSTS], allowed=True,
                   env={"T3CODE_THREAD_ID": WORKER_THREAD})
        self.assertTrue((self.state / SESSION).is_file())


if __name__ == "__main__":
    unittest.main()
