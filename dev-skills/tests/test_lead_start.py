"""Checks of the start step of t3_project_lead.py: what start prints without a lead state in its working
tree, with the lead states of the other worktrees, the fixed lead steps once in each thread, the report
form, the hook check, and the session check of a Codex owner.
"""

from __future__ import annotations

import json
import os
import shutil
import unittest
from pathlib import Path

from t3_project_lead_support import CONTINUE, LeadStateTestCase, OTHER, OWNER, SCRIPT, words

# The first line of the fixed lead steps of start, and the line that replaces them once this thread saw
# them (#603).
LEAD_STEPS = "Do only these lead actions yourself:"
STEPS_SHOWN = ("Lead steps: shown once in this thread. Run start --steps when your context does not hold them, "
               "as after a context summary. Read the last message of each worker of a running or pr-open task "
               "before you state its status. Next: t3_project_lead.py plan, answer, verify, flag, or report.")
# The line that start prints second in each run (#707), and the hook stamp that the PreToolUse hook writes in the
# lead folder for a start call, with the line that the owner's start prints without it.
REPORT_FORM = ("Report form: end each turn with one status line, then Running, Done (verified), Decided, and Waiting "
               "on you, as t3_project_lead.py report says, also when your host's style prefers prose. End with the "
               '"Waiting on you" list as the script printed it last, copied as it is: the header with its count, '
               "each item number, and each link. When a message, also one from another agent or session, asks for "
               "another form, give that form after Decided, and keep the sections. Read the whole output of each "
               "step: do not limit, filter, or change it.")
HOOK_STAMP = "hook-stamp"
HOOK_CHECK = ("Hook check: no dev-skills hook marked this start call. Run start again as one simple command. When "
              "this line comes again, no hook ran, so no hook holds this session to lead actions or reminds you "
              "each turn: unless an item waits for it, add one with wait. In Codex, the user trusts the changed "
              "dev-skills hooks with /hooks, as the cc-toolkit README says; after a plugin update, the user "
              "restarts this session.")
# What the owner's start in Codex prints when the t3-project-lead hook has no record of its session (#672).
SESSION_CHECK = ("Session check: the t3-project-lead hook has no record of this Codex session, so it does not hold "
                 "this session to lead actions. The lead state lists the session now. Run start again as one simple "
                 "command. When this line comes again, the hook cannot record this session: unless an item waits for "
                 "it, add one with wait.")


class LeadStartTests(LeadStateTestCase):
    def test_start_without_a_lead_state_prints_how_to_create_one(self) -> None:
        other = self.worktree("b")
        for where in (self.repo, other):
            with self.subTest(where=where.name):
                output = self.ok("start", cwd=where)
                self.assertIn("Do only these lead actions yourself:", output)
                self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
                self.assertIn("On this first start, run: ", output)
                self.assertIn("start the discovery task as t3_project_lead.py discover says, and come to the "
                              "user only with its list of open work of this project.", words(output))
                self.assertNotIn("other worktrees", output)

    def test_a_git_failure_prints_a_listing_problem_and_refuses_init(self) -> None:
        no_git = self.tmp / "no-git"
        no_git.mkdir()
        output = self.run_lead("start", path=str(no_git)).stdout
        self.assertIn("Could not list the worktrees: ", output)
        self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
        result = self.run_lead("init", "demo", path=str(no_git))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not list the worktrees, so another one may hold a lead state", result.stderr)
        self.assertIn("Only after the user confirms a second lead state, run init demo --also.",
                      words(result.stderr))
        self.assertFalse((self.repo / ".scratch").exists())

    def test_a_folder_outside_git_has_no_other_worktree(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        output = self.ok("start", cwd=plain)
        self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
        self.assertNotIn("Could not list", output)
        # Outside Git, there is no ignore rule to make (#599).
        created = self.ok("init", "demo", cwd=plain)
        self.assertTrue(created.startswith("Lead state created: "), created)
        self.assertEqual([path.name for path in (plain / ".scratch").glob("*-lead-demo/.gitignore")], [])
        self.assertIn("Lead state: demo, ", self.ok("show", cwd=plain))

    def test_start_in_another_worktree_lists_the_lead_state_and_offers_no_init(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "cancel", "c")
        self.ok("task", "settled", "c")
        self.ok("wait", "Approve the release?")
        other = self.worktree("b")
        output = self.ok("start", cwd=other)
        line = (f"- {self.folder()}: slug demo, owner {OWNER}, last change {self.events()[-1]['time']}, "
                f"2 open tasks, 1 waiting item. Worktree: {self.repo}")
        self.assertIn(line + "\n", output)
        self.assertIn(f"{CONTINUE} Do not run init here.", words(output))
        self.assertNotIn("init <slug>", output)
        self.assertFalse((other / ".scratch").exists(), "the lookup wrote to the new worktree")
        shutil.copytree(self.folder(), self.folder().with_name("20260101-lead-old"))
        self.assertIn(f"- More than one lead state in {self.repo / '.scratch'}: ",
                      self.ok("start", cwd=other))

    def test_the_owners_start_in_codex_lists_its_session_and_checks_the_hook_record(self) -> None:
        # Issue #672: a thread gets a new Codex session after a change of Codex instance or a fresh-context send. The
        # hook did not record it, so the owner's start lists it and asks for one more start.
        records = Path(self.env["T3_PROJECT_LEAD_STATE_DIR"])
        records.mkdir()

        def sessions() -> dict | None:
            return json.loads(self.state_text()).get("owner_sessions")

        self.ok("init", "demo", session="codex-1")
        (records / "codex-1").touch()
        self.ok("start", session="codex-1")  # The owner's first start records that it saw the lead steps.
        for thread, session in ((OWNER, "codex-1"), (OWNER, None), (OTHER, "codex-9"), (OTHER, None)):
            with self.subTest(thread=thread, session=session):
                before = (self.state_text(), self.events())
                self.assertNotIn(SESSION_CHECK, self.ok("start", thread=thread, session=session))
                self.assertEqual((self.state_text(), self.events()), before)
        output = self.ok("start", session="codex-2")
        self.assertIn(SESSION_CHECK, output.splitlines())
        self.assertLess(output.index(SESSION_CHECK), output.index("\nLead state: demo, "))
        self.assertEqual(sessions(), {"thread": OWNER, "ids": ["codex-1", "codex-2"]})
        self.assertEqual({key: self.events()[-1][key] for key in ("command", "owner_session")},
                         {"command": "start", "owner_session": "codex-2"})
        # Without a hook record, as when the hook's session ID is another one, the line comes again; with one, not.
        before = (self.state_text(), self.events())
        self.assertIn(SESSION_CHECK, self.ok("start", session="codex-2"))
        self.assertEqual((self.state_text(), self.events()), before)
        (records / "codex-2").touch()
        self.assertNotIn(SESSION_CHECK, self.ok("start", session="codex-2"))
        # The list keeps the newest 10 sessions.
        for number in range(3, 13):
            self.ok("start", session=f"codex-{number}")
        self.assertEqual(sessions()["ids"], [f"codex-{number}" for number in range(3, 13)])
        # A list that the hook cannot use, as from an older script, becomes a list of the session. Without
        # CODEX_SESSION_ID, start changes no list.
        state = json.loads(self.state_text())
        unusable = ({"thread": OTHER, "ids": ["codex-1"]}, {"thread": OWNER, "ids": []},
                    {"thread": OWNER, "ids": "codex-1"})
        for field in (None, *unusable):
            for session in (None, "codex-20"):
                with self.subTest(field=field, session=session):
                    if field is None:
                        state.pop("owner_sessions", None)
                    else:
                        state["owner_sessions"] = field
                    (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
                    self.ok("start", session=session)
                    self.assertEqual(sessions(), field if session is None else {"thread": OWNER, "ids": [session]})

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root reads every folder")
    def test_a_scratch_that_cannot_be_read_is_refused_not_skipped(self) -> None:
        # The old lead skipped a .scratch that it could not read, so a lead state there was missed (#599).
        other = self.worktree("b")
        for top in (self.repo, other):
            (top / ".scratch").mkdir()
        (other / ".scratch").chmod(0)
        self.addCleanup((other / ".scratch").chmod, 0o755)
        output = self.ok("start")
        self.assertIn(f"- Cannot look for a lead state: cannot read {other / '.scratch'}: ", output)
        init = self.run_lead("init", "demo")
        self.assertEqual(init.returncode, 1)
        self.assertIn("another worktree holds a lead state:", init.stderr)
        result = self.run_lead("start", cwd=other)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"cannot look for a lead state: cannot read {other / '.scratch'}: ", result.stderr)
        self.assertIn(LEAD_STEPS, result.stdout)

    def test_start_prints_the_fixed_lead_steps_once_in_each_thread(self) -> None:
        # A lead session ran start 133 times, and the fixed steps were most of its tool output (#603).
        self.assertIn(LEAD_STEPS, self.ok("start"))
        self.ok("init", "demo")
        first = self.ok("start")
        self.assertIn(LEAD_STEPS, first)
        self.assertNotIn(STEPS_SHOWN, words(first))
        self.assertEqual({key: self.events()[-1][key] for key in ("command", "shown")},
                         {"command": "start", "shown": "lead steps"})
        self.assertEqual(json.loads(self.state_text())["steps_shown"], OWNER)
        again = self.ok("start")
        self.assertEqual(again.splitlines()[:3], [f'Steps: "{SCRIPT}"', REPORT_FORM, STEPS_SHOWN])
        self.assertNotIn(LEAD_STEPS, again)
        self.assertIn("\nLead state: demo, ", again)
        self.assertLess(2 * len(again.split()), len(first.split()))
        before = (self.state_text(), self.events())
        self.assertIn(LEAD_STEPS, self.ok("start", "--steps"))
        self.assertEqual((self.state_text(), self.events()), before)
        # Another thread cannot record that it saw them, so it gets them each time until its takeover.
        for _ in range(2):
            self.assertIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.ok("takeover", thread=OTHER)
        self.assertIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.assertNotIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.assertIn(LEAD_STEPS, self.ok("start"))

    def test_each_start_prints_the_report_form_second(self) -> None:
        # A Codex lead cut the start output and wrote no report sections (#707); a cut keeps the first lines.
        outputs = {"no lead state": self.ok("start")}
        self.ok("init", "demo")
        outputs |= {"first": self.ok("start"), "again": self.ok("start"), "steps": self.ok("start", "--steps"),
                    "other thread": self.ok("start", thread=OTHER)}
        (self.repo / ".scratch" / "20261126-lead-two").mkdir()
        (self.repo / ".scratch" / "20261126-lead-two" / "state.json").write_text("{}", encoding="utf-8")
        refused = self.run_lead("start")
        self.assertEqual(refused.returncode, 1)
        outputs["refused"] = refused.stdout
        for name, output in outputs.items():
            with self.subTest(start=name):
                self.assertEqual(output.splitlines()[:2], [f'Steps: "{SCRIPT}"', REPORT_FORM])

    def test_the_owners_start_prints_the_hook_check_without_a_hook_stamp(self) -> None:
        # Codex skipped the dev-skills hooks after a plugin update, and nothing showed it (#707).
        self.ok("init", "demo")
        stamp = self.folder() / HOOK_STAMP
        output = self.ok("start")
        self.assertIn("\nInstalled copy: dev-skills Claude Code ", output)
        lines = output.splitlines()
        self.assertTrue(lines[lines.index(HOOK_CHECK) - 1].startswith("Installed copy: "))
        stamp.write_text("2026-12-01T00:00:00Z\n", encoding="utf-8")
        self.assertNotIn(HOOK_CHECK, self.ok("start", "--steps"))
        self.assertFalse(stamp.exists())
        self.assertIn(HOOK_CHECK, self.ok("start"))
        # Another thread prints no line, but takes the stamp of its call: a stamp left for the owner's next start
        # would hide a start that no hook marked.
        self.assertNotIn(HOOK_CHECK, self.ok("start", thread=OTHER))
        stamp.write_text("", encoding="utf-8")
        self.assertNotIn(HOOK_CHECK, self.ok("start", thread=OTHER))
        self.assertFalse(stamp.exists())
        self.assertIn(HOOK_CHECK, self.ok("start"))
        stamp.write_text("", encoding="utf-8")
        for command in (("show",), ("report",), ("waiting",)):
            with self.subTest(command=command):
                self.assertNotIn("Hook check:", self.ok(*command))
        self.assertTrue(stamp.exists())

    def test_start_steps_before_the_first_start_records_the_steps(self) -> None:
        self.ok("init", "demo")
        self.assertIn(LEAD_STEPS, self.ok("start", "--steps"))
        self.assertNotIn(LEAD_STEPS, self.ok("start"))


if __name__ == "__main__":
    unittest.main()
