"""Checks of the lead state of t3_project_lead.py: init and the lead folder that Git ignores, a second
lead state, the owner thread and takeover, the Codex sessions of the owner, unmark, the search for the
lead state from a subfolder, and finish.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from t3_project_lead_support import CONTINUE, LeadStateTestCase, OTHER, OWNER, worker_args, words

TAKEOVER_LINE = ("Check for work this state does not name: t3_thread_list with includeSubagents, and "
                 "pull_request_list. Record each worker with task add and task start, or add a waiting "
                 "item.")
# What start, show, and report print in a thread that does not own the lead state (#544, #796).
NOT_OWNER = ("This thread is not the owner: it can read the lead state but not change it. It leads nothing, and "
             "the dashboard belongs to the owner. To move the lead to this thread, run takeover.")
# How a flagged lead recovers.
RECOVERY = ("Recovery of a flagged lead: start a new thread bound to this worktree with t3_thread_launch and "
            "workspaceStrategy existing_worktree, on another model. In it, run start, then takeover. Do not "
            "fork the flagged thread: a fork copies the flagged context. Do not delete the flagged thread "
            "before the takeover.")
# Each command that changes or deletes the lead state, with arguments that it would accept.
CHANGE_COMMANDS = (
    ("outcome", "Ship it."), ("criteria", "Tests pass."), ("wait", "Approve it?"), ("done", "1"),
    ("decision", "add", "Squash."), ("decision", "drop", "D1"), ("rule", "add", "Install.", "--when", "start"),
    ("rule", "drop", "R1"), ("task", "add", "b", "Task b"),
    ("task", "start", "a", *worker_args(1)), ("task", "worker", "a", *worker_args(2)),
    ("task", "worktree", "a", *worker_args(1)), ("task", "start-failed", "a"),
    ("task", "pr", "a", "5"), ("task", "later", "a", "5"), ("task", "merged", "a", "5", "abcdef1"),
    ("task", "verified", "a", "--result", "Passed.", "--decisions", "0"),
    ("task", "settled", "a"), ("task", "cancel", "a"), ("task", "pause", "a"), ("task", "resume", "a"),
    ("finish",),
)


class LeadStateTests(LeadStateTestCase):
    def test_init_refuses_a_second_lead_state_without_also(self) -> None:
        self.ok("init", "demo")
        other = self.worktree("b")
        result = self.run_lead("init", "second", cwd=other)
        self.assertEqual(result.returncode, 1, result.stdout)
        for text in ("another worktree holds a lead state", f"- {self.folder()}: slug demo, owner {OWNER}",
                     f"{CONTINUE} Only after the user confirms a second lead state, run init second --also."):
            with self.subTest(text=text):
                self.assertIn(text, words(result.stderr))
        self.assertFalse((other / ".scratch").exists())
        self.assertIn("Lead state created: ", self.ok("init", "second", "--also", cwd=other))
        self.assertIn("Lead state: second, ", self.ok("start", cwd=other))
        self.assertIn("Lead state: demo, ", self.ok("start"))

    def test_a_command_in_another_worktree_names_its_lead_state_not_init(self) -> None:
        self.ok("init", "demo")
        other = self.worktree("b")
        for args in (("takeover",), ("show",), ("outcome", "Ship it.")):
            with self.subTest(args=args):
                result = self.run_lead(*args, cwd=other, thread=OTHER)
                self.assertEqual(result.returncode, 1, result.stdout)
                stderr = words(result.stderr)
                self.assertIn("no lead state in this working tree. Lead states in other worktrees of this "
                              f"repository: - {self.folder()}: slug demo, owner {OWNER}", stderr)
                self.assertIn(CONTINUE, stderr)
                self.assertNotIn("run init", stderr)
        self.assertFalse((other / ".scratch").exists())
        self.assertEqual(json.loads(self.state_text())["owner"], OWNER)

    def test_init_and_takeover_need_the_t3_thread_id(self) -> None:
        for thread in (None, "", " "):
            with self.subTest(thread=thread):
                result = self.run_lead("init", "demo", thread=thread)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("init needs T3CODE_THREAD_ID", result.stderr)
                self.assertFalse((self.repo / ".scratch").exists())
        self.ok("init", "demo")
        self.assertEqual(json.loads(self.state_text())["owner"], OWNER)
        for thread in (None, ""):
            with self.subTest(thread=thread):
                self.refused("takeover", thread=thread, reason="takeover needs T3CODE_THREAD_ID")

    def test_only_the_owner_changes_the_state_until_a_takeover(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        for args in CHANGE_COMMANDS:
            with self.subTest(args=args):
                stderr = self.refused(*args, thread=OTHER, reason=f"its owner is thread {OWNER}")
                self.assertIn("To move the lead to this thread, run takeover.", stderr)
                self.assertIn(RECOVERY, stderr)
        self.assertIn("Lead state: demo", self.ok("show", thread=OTHER))
        self.ok("waiting", thread=OTHER)
        self.assertIn(f"Lead state taken over: owner {OTHER}, was {OWNER}.",
                      self.ok("takeover", thread=OTHER))
        self.assertEqual(json.loads(self.state_text())["owner"], OTHER)
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "old_owner", "owner")},
                         {"command": "takeover", "old_owner": OWNER, "owner": OTHER})
        for args in CHANGE_COMMANDS:
            with self.subTest(args=args, after="takeover"):
                self.refused(*args, reason=f"its owner is thread {OTHER}")
        self.ok("outcome", "Ship it.", thread=OTHER)

    def test_the_first_start_after_a_takeover_names_the_work_to_check(self) -> None:
        self.ok("init", "demo")
        self.assertIn(f"Owner: {OWNER}\n", self.ok("start"))
        self.assertNotIn(TAKEOVER_LINE, words(self.ok("start")))
        before = (self.state_text(), self.events())
        self.assertIn("This thread already owns the lead state; nothing changed.", self.ok("takeover"))
        self.assertEqual((self.state_text(), self.events()), before)
        self.ok("takeover", thread=OTHER)
        # The earlier owner reads the state, but only the owner sees the due line, which it can act on. A lead
        # that was not the owner reported the owner's list as its own (#796), so the line says that it is not.
        view = words(self.ok("start"))
        self.assertIn(f"Owner: {OTHER} {NOT_OWNER}", view)
        self.assertNotIn(TAKEOVER_LINE, view)
        self.assertIn(f"Owner: {OTHER} {NOT_OWNER}", words(self.ok("show")))
        self.assertEqual(words(self.ok("report")).split(NOT_OWNER)[1].strip(),
                         f"0 running · 0 blocked on you · 0 tasks · 0 decisions for you · 0 new · [Dashboard]({self.folder()}/dashboard.md)")
        self.assertNotIn(NOT_OWNER, words(self.ok("report", thread=OTHER)))
        self.assertEqual(self.events()[-1]["command"], "takeover")
        self.assertIn(f"- {TAKEOVER_LINE}", words(self.ok("start", thread=OTHER)))
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "shown")},
                         {"command": "start", "shown": "takeover due line"})
        view = self.ok("start", thread=OTHER)
        self.assertNotIn(TAKEOVER_LINE, words(view))
        self.assertNotIn("is not the owner", view)
        self.assertEqual(self.events()[-1], event)

    def test_a_state_without_an_owner_needs_one_takeover(self) -> None:
        self.ok("init", "demo")
        state = json.loads(self.state_text())
        del state["owner"]
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertIn("Owner: none", self.ok("start"))
        stderr = self.refused("outcome", "Ship it.", reason="it has no owner")
        self.assertIn("run takeover", stderr)
        self.assertIn(f"Lead state taken over: owner {OWNER}, was none.", self.ok("takeover"))
        self.assertIsNone(self.events()[-1]["old_owner"])
        self.ok("outcome", "Ship it.")

    def test_init_and_takeover_list_the_codex_session_of_the_owner(self) -> None:
        # Issue #672: a Codex hook has no T3CODE_THREAD_ID, but its payload's session_id is the CODEX_SESSION_ID of
        # the thread's shell commands. So the lead state lists the owner's Codex sessions for the hook.
        self.ok("init", "demo", session="codex-1")
        self.assertEqual(json.loads(self.state_text())["owner_sessions"], {"thread": OWNER, "ids": ["codex-1"]})
        self.ok("takeover", thread=OTHER, session="codex-2")
        self.assertEqual(json.loads(self.state_text())["owner_sessions"], {"thread": OTHER, "ids": ["codex-2"]})
        # Without CODEX_SESSION_ID, as in Claude Code, the new owner has no list: an empty one would not tell a lead
        # outside Codex from a Codex shell without the variable.
        self.ok("takeover")
        self.assertNotIn("owner_sessions", json.loads(self.state_text()))
        other = self.worktree("b")
        self.ok("init", "second", "--also", cwd=other)
        state = json.loads((next((other / ".scratch").glob("*-lead-*")) / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn("owner_sessions", state)

    def git_status(self) -> str:
        return subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.repo,
                              env=self.env, capture_output=True, text=True, check=True).stdout

    def test_unmark_in_a_thread_that_is_not_the_lead_changes_no_lead_state(self) -> None:
        # Issue #612: unmark is for a worker that the hook recorded as a lead; the hook removes the record.
        self.ok("init", "x")
        worker = self.worktree("w")
        before = (self.state_text(), self.events())
        for cwd in (worker, self.repo):
            with self.subTest(cwd=cwd):
                out = self.ok("unmark", cwd=cwd, thread=OTHER)
                self.assertIn("This session has no lead record now: the t3-project-lead hook removed it before "
                              "this command ran, if it had one. The lead state did not change.", words(out))
        self.assertEqual((self.state_text(), self.events()), before)

    def test_unmark_refuses_a_thread_that_may_be_the_lead(self) -> None:
        # Issue #612: the script makes the hook's check, so a lead does not read that its record is gone.
        def refusal(reason: str, cwd: Path | None = None, thread: str | None = OWNER) -> None:
            result = self.run_lead("unmark", cwd=cwd, thread=thread)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("unmark refused, so a lead record of this session stays: ", words(result.stderr))
            self.assertIn(reason, words(result.stderr))

        refusal("no worktree of this repository holds a lead state, as after finish")
        self.ok("init", "x")
        worker = self.worktree("w")
        before = (self.state_text(), self.events())
        refusal(f"this thread owns the lead state {self.folder()}")
        refusal("this thread owns the lead state", cwd=worker)
        refusal("no T3CODE_THREAD_ID", cwd=worker, thread=None)
        self.assertEqual((self.state_text(), self.events()), before)
        state = json.loads(self.state_text())
        del state["owner"]
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        refusal("has no owner", cwd=worker, thread=OTHER)
        (self.folder() / "state.json").write_text("{not json", encoding="utf-8")
        refusal("cannot read the lead states", cwd=worker, thread=OTHER)
        shutil.rmtree(self.folder())
        self.ok("init", "x")
        self.ok("finish")
        refusal("no worktree of this repository holds a lead state", cwd=worker, thread=OTHER)

    def test_init_creates_one_folder_that_git_ignores(self) -> None:
        # planning_folder.py makes the folder, with the local date, and makes Git ignore .scratch/ (#599).
        output = self.ok("init", "demo")
        folder = self.folder()
        self.assertEqual(folder.name, f"{datetime.date.today():%Y%m%d}-lead-demo")
        exclude = self.repo / ".git" / "info" / "exclude"
        self.assertEqual(output.splitlines(), [f"Ignore: Git did not ignore .scratch/; added /.scratch/ to {exclude}",
                                               f"Lead state created: {folder}"])
        self.assertIn("/.scratch/\n", exclude.read_text(encoding="utf-8"))
        self.assertFalse((folder / ".gitignore").exists())
        self.assertEqual(self.git_status(), "")
        result = self.run_lead("init", "other", cwd=self.repo / "sub")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a lead state already exists here", result.stderr)
        self.assertIn("Lead state: demo", self.ok("show"))

    def test_init_names_the_rule_that_ignores_scratch(self) -> None:
        (self.repo / ".gitignore").write_text("/.scratch/\n", encoding="utf-8")
        output = self.ok("init", "demo")
        self.assertEqual(output.splitlines()[0], "Ignore: Git ignores .scratch/ (.gitignore:1:/.scratch/)")
        self.assertFalse((self.folder() / ".gitignore").exists())

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root writes every file")
    def test_init_keeps_the_folder_out_of_git_when_info_exclude_cannot_be_written(self) -> None:
        # Codex 0.172.0 workspace-write refuses a write to .git/info/exclude of a main checkout (#599).
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("", encoding="utf-8")
        exclude.chmod(0o444)
        self.addCleanup(exclude.chmod, 0o644)
        first = words(self.ok("init", "demo").splitlines()[0])
        self.assertTrue(first.startswith(f"Ignore: cannot add /.scratch/ to {exclude}: "), first)
        self.assertTrue(first.endswith(". A .gitignore of * keeps the lead folder out of Git."), first)
        self.assertEqual((self.folder() / ".gitignore").read_text(encoding="utf-8"), "*\n")
        self.assertEqual(self.git_status(), "")

    def test_a_command_from_a_subfolder_finds_the_lead_state(self) -> None:
        self.ok("init", "demo")
        result = self.run_lead("outcome", "Ship it.", cwd=self.repo / "sub")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Outcome: Ship it.", self.ok("show"))

    def test_a_command_without_a_lead_state_is_refused(self) -> None:
        result = self.run_lead("task", "add", "a", "Title")
        self.assertEqual(result.returncode, 1)
        self.assertIn("run init <slug> first", result.stderr)

    def test_finish_deletes_the_state_only_when_everything_is_settled(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("wait", "Approve the release?")
        self.refused("finish", reason="tasks not settled: a; items that wait: 1")
        self.ok("task", "cancel", "a")
        self.refused("finish", reason="tasks not settled: a")
        self.ok("task", "settled", "a")
        self.ok("done", "1")
        folder = self.folder()
        # Only the user settles the lead thread (#645).
        output = self.ok("finish").strip()
        self.assertTrue(output.startswith("Lead state deleted: "), output)
        self.assertTrue(output.endswith(". Leave this thread open: only the user settles or archives the lead "
                                        "thread."),
                        output)
        self.assertFalse(folder.exists())


if __name__ == "__main__":
    unittest.main()
