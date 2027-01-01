"""Checks of the waiting items, decisions, and user rules of t3_project_lead.py: wait and done, the
worker items and their Recommended lines, the --answer-in items, the dashboard, decision, and rule.
"""

from __future__ import annotations

import json
import shlex
import unittest

from t3_project_lead_support import CAPTURE, LeadStateTestCase, OTHER, WORKER, worker_args, words

LEAD_ID = "4c6f8a2e-1b3d-4f5a-8e7c-9d0b1a2c3e4f"
LEAD_LINK = f"t3-thread://v2/f5510675-bd90-4b1b-a292-49fb871e9295/{LEAD_ID}"


class WaitingItemTests(LeadStateTestCase):
    def test_capture_needs_the_lead_link_and_keeps_the_item_if_discovery_fails(self) -> None:
        self.env["CODEX_HOME"] = str(self.tmp / "empty-profile")
        owner, source = LEAD_ID, LEAD_LINK
        self.ok("init", "demo", thread=owner)
        for invalid in (owner, source.replace(owner, "0" + owner[1:]), source.replace(f"/{owner}", f"%ZZ/{owner}")):
            self.refused("wait", "Confirm", "--capture", "codex", invalid,
                         thread=owner, reason="link of this lead thread")
        output = self.ok("wait", "Confirm", "--capture", "codex", source, thread=owner)
        self.assertIn(f"Source: {source}, item 1", output)
        self.assertIn("Cannot locate the installed GTD renderer", output)
        self.assertNotIn("uv run", output)
        self.assertIn("- 1: Confirm.", self.ok("waiting", thread=owner))

    def test_wait_shows_capture_commands_for_the_lead_and_the_active_installation(self) -> None:
        home = self.tmp / "Codex profile"
        self.env["CODEX_HOME"] = str(home)
        cache = home / "plugins/cache/test/productivity-skills"
        for version in ("9", "10"):
            for name in ("skills/gtd-inbox/SKILL.md", "scripts/gtd_sql.py", "references/gtd-cloud.md"):
                path = cache / version / name
                path.parent.mkdir(parents=True)
                path.touch()
        (home / "config.toml").write_text('[plugins."productivity-skills@test"]\nenabled = true\n')
        owner, source = LEAD_ID, LEAD_LINK
        self.ok("init", "demo", thread=owner)
        self.ok("wait", "Approve the release", thread=owner)
        output = self.ok("wait", "Confirm", "--answer-in", WORKER.format("a"),
                         "--capture", "codex", source, thread=owner)
        hint = output.strip()
        self.assertIn(f"Source: {source}, item 2", hint)
        self.assertIn(f"read --source '{source}'", hint)
        self.assertIn("pending inbox items and open actions", hint)
        self.assertIn("one create per capture", hint)
        command = next(line for line in hint.splitlines() if " prepare " in line and line.startswith("uv "))
        self.assertEqual(shlex.split(command), ["uv", "run", "--no-project", "--python", ">=3.11", "python",
                                               str(cache / "10/scripts/gtd_sql.py"), "--config", "<binding-copy.json>",
                                               "prepare", "<request.json>", "<operations-json>"])
        self.assertNotIn("Decisions for you", output)
        self.assertNotIn(str(cache), self.state_text() + str(self.events()))

    def test_only_the_owner_can_record_a_report_and_takeover_shows_all_items(self) -> None:
        self.ok("init", "demo")
        self.ok("wait", "Approve the release")
        full = self.ok("waiting")
        self.refused("report", "--record", thread=OTHER, reason="cannot change this lead state")
        self.assertIn("1 decision for you · 1 new · [Dashboard]", self.ok("report", "--record"))
        self.assertEqual(self.ok("waiting"), "Decisions for you (1):\nUnchanged: 1.\n")
        self.assertIn("1 decision for you · 0 new · [Dashboard]", self.ok("start"))
        self.ok("takeover", thread=OTHER)
        self.assertEqual(self.ok("waiting", thread=OTHER), full)

    def test_waiting_items_keep_their_numbers_and_point_to_the_worker(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "grill", "Design the cache")
        self.ok("task", "start", "grill", *worker_args(1))
        self.assertIn(f"Item 1 added: [grill] 5 decisions. [grill thread]({WORKER.format(1)})",
                      self.ok("wait", "--task", "grill", "--decisions", "5"))
        self.ok("wait", "Triage #503", "--recommend", "ready-for-agent")
        self.ok("done", "1")
        self.refused("done", "1", reason="no waiting item 1")
        self.ok("wait", "Delete the backup files?", "--link", "https://example.com/x")
        # Each item is a bullet with its number as text: a renderer renumbers a numbered list (#534). A
        # recommendation is its own Recommended line, which an approval relay cites (#693).
        waiting = ["Decisions for you (2):",
                   "- 2: Triage #503.",
                   "  Recommended: ready-for-agent.",
                   "- 3: Delete the backup files? https://example.com/x"]
        self.assertEqual(self.ok("waiting").splitlines(), waiting)
        self.assertTrue(self.ok("show").endswith("\n\n" + "\n".join(waiting) + "\n"))
        for command in ("start", "report"):
            with self.subTest(command=command):
                self.assertIn("2 decisions for you · 2 new · [Dashboard]", self.ok(command))
        self.refused("wait", "--decisions", "2", reason="give the item's text, or --task")

    def test_a_worker_item_holds_no_text_of_the_decisions(self) -> None:
        # The lead does not restate a worker's question (#554); it copies only the worker's Recommended lines (#800).
        self.ok("init", "demo")
        self.ok("task", "add", "grill", "Design the cache")
        self.refused("wait", "--task", "grill", "--decisions", "2",
                     reason="grill has no worker; add the item without --task")
        self.ok("task", "start", "grill", *worker_args(1))
        for extra in (["Choose JSON or SQLite"], ["--link", "https://x"]):
            with self.subTest(extra=extra):
                self.refused("wait", "--task", "grill", "--decisions", "2", *extra,
                             reason="a worker item takes only --decisions and --recommend")

    def test_a_worker_item_carries_the_recommended_lines_of_the_worker(self) -> None:
        # A lead's item 116 said only "[lead-waiting-list] 1 decision.", so the user did not see "triage #796" (#800).
        self.ok("init", "demo")
        for name in ("survey", "grill"):
            self.ok("task", "add", name, f"Title of {name}")
            self.ok("task", "start", name, *worker_args(name))
        line = "Recommended: triage #796 as `ready-for-agent` for proposals 1 and 2."
        self.refused("task", "verified", "survey", "--result", "Passed.",
                     "--decisions", "1", "--no-pr", "--recommend", line,
                     "--recommend", "recommended: merge PR #5", reason="a worker item takes at most one --recommend "
                     "for each decision: 2 for 1 decision")
        self.refused("task", "verified", "survey", "--result", "Passed.",
                     "--decisions", "0", "--no-pr", "--recommend", line,
                     reason="a worker item takes at most one --recommend for each decision: 1 for 0 decisions")
        self.refused("task", "verified", "survey", "--result", "Passed.",
                     "--decisions", "1", "--no-pr", "--recommend", "Recommended: ",
                     reason="the Recommended line is empty")
        # The lead pastes the worker's whole line; the script removes "Recommended:" once, in any case and with
        # Markdown emphasis.
        self.assertIn(f"Item 1 added: [survey] 2 decisions. Recommended: triage #796 as `ready-for-agent` for "
                      f"proposals 1 and 2. Recommended: merge PR #5. [survey thread]({WORKER.format('survey')})",
                      self.ok("task", "verified", "survey", "--result", "Passed.",
                              "--decisions", "2", "--no-pr", "--recommend", line,
                              "--recommend", "recommended: merge PR #5"))
        # A waiting worker's item takes them too, also fewer lines than decisions.
        self.ok("wait", "--task", "grill", "--decisions", "2", "--recommend", "**Recommended:** choose SQLite")
        self.refused("wait", "--task", "grill", "--recommend", "choose SQLite",
                     reason="a worker item takes at most one --recommend for each decision: 1 for 0 decisions")
        # Only a worker item takes several lines.
        self.refused("wait", "Approve the release.", "--recommend", "yes", "--recommend", "no",
                     reason="an item without --task takes one --recommend")
        self.refused("wait", "Approve the live run.", "--answer-in", WORKER.format("grill"), "--recommend", "yes",
                     "--recommend", "no", reason="an --answer-in item takes one --recommend")
        self.ok("wait", "Approve the release.", "--recommend", "Ship it")
        self.assertIn(f"- 1: [survey] 2 decisions. [survey thread]({WORKER.format('survey')})\n"
                      "  Recommended: triage #796 as `ready-for-agent` for proposals 1 and 2.\n"
                      "  Recommended: merge PR #5.\n"
                      f"- 2: [grill] 2 decisions. [grill thread]({WORKER.format('grill')})\n"
                      "  Recommended: choose SQLite.\n"
                      "- 3: Approve the release.\n  Recommended: Ship it.\n", self.ok("waiting"))
        # The worker of a scientific task keeps the scientific detail; the lead keeps only its link.
        self.ok("task", "add", "dock", "Dock the ligands", "--scientific")
        self.ok("task", "start", "dock", *worker_args("dock"))
        for args in (("wait", "--task", "dock"), ("task", "verified", "dock", "--result", "Passed.", "--no-pr")):
            with self.subTest(args=args):
                self.refused(*args, "--decisions", "1", "--recommend", "run the docking",
                             reason="dock is scientific: its worker item takes no --recommend")
        # An older script reads "recommend" as one text: a worker item keeps its lines in a field of its own.
        items = json.loads(self.state_text())["items"]
        self.assertEqual([(item["recommend"], item.get("recommend_lines")) for item in items],
                         [(None, ["triage #796 as `ready-for-agent` for proposals 1 and 2.", "merge PR #5"]),
                          (None, ["choose SQLite"]), ("Ship it", None)])

    def test_a_panel_check_of_a_waiting_plan_verifies_no_other_task(self) -> None:
        # The verify step adds the panel check of a plan that waits on the user as a task of no kind, and gives
        # its findings to the user (#718).
        self.ok("init", "demo")
        self.ok("task", "add", "w", "Task w")
        self.ok("task", "start", "w", *worker_args("w"))
        self.ok("wait", "--task", "w", "--decisions", "1")
        self.ok("task", "add", "panel-w", "Panel check of the plan of w")
        self.ok("task", "start", "panel-w", *worker_args("panel-w"))
        output = words(self.ok("task", "verified", "panel-w", "--result", "Passed.", "--no-pr", "--decisions", "1"))
        self.assertIn("Item 2 added", output)
        self.assertIn("Keep its worker pinned while item 2 waits on the user", output)
        self.assertIn(WORKER.format("panel-w"), self.ok("waiting"))
        self.assertNotIn("run task verified w", words(self.ok("show")))
        # When the user answers the worker, the lead ends both items.
        self.ok("done", "1", "2")
        self.assertNotIn(WORKER.format("panel-w"), self.ok("waiting"))

    def test_wait_records_the_decisions_of_a_finished_worker(self) -> None:
        # A lead that records a finished worker's decisions late still points to its thread (#567).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "start", "b", *worker_args("b"))
        self.ok("task", "verified", "a", "b", "--result", "a passed.", "--result", "b passed.",
                "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a")
        self.assertIn(f"Item 1 added: [a] 2 decisions. [a thread]({WORKER.format('a')})",
                      self.ok("wait", "--task", "a", "--decisions", "2"))
        self.ok("wait", "--task", "b", "--decisions", "1")
        view = self.ok("show")
        self.assertNotIn("Run done", view)
        self.assertIn(f"- 2: [b] 1 decision. [b thread]({WORKER.format('b')})", view)
        self.ok("task", "add", "c", "Task c")
        self.refused("wait", "--task", "c", "--decisions", "1", reason="c has no worker; add the item "
                     "without --task")

    def test_an_answer_in_item_waits_in_its_own_section_with_its_number(self) -> None:
        # The user answered "1, yes" in the lead thread to a numbered item that asked for a yes in a worker's
        # thread, and the worker's classifier refused each yes that the lead passed on (#611). An answer given
        # elsewhere reaches the worker as an approval relay (#727), and the user names each item by its number
        # (#783): the section keeps the numbers, and the header counts every item.
        self.ok("init", "demo")
        self.ok("wait", "Approve the release")
        link = WORKER.format("w")
        # The item prints the worker link as a Markdown link that T3 opens (#669).
        output = words(self.ok("wait", "Remove /wt/x: git worktree remove /wt/x", "--answer-in", link).strip())
        self.assertEqual(output, f"Item 2 added: In [worker thread]({link}): Remove /wt/x: git worktree remove "
                                 "/wt/x. Ask the user to type the answer in that thread. Run done 2 when the worker "
                                 f"resumes. {CAPTURE}")
        # An answer given elsewhere reaches the worker as an approval relay (#727).
        section = "Type in that thread (1): write each answer in the linked worker thread."
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Decisions for you (2):", "- 1: Approve the release.", "", section,
            f"- 2: In [worker thread]({link}): Remove /wt/x: git worktree remove /wt/x."])
        self.assertIn(f"- Item 2 waits for the user's answer in [worker thread]({link}): run done 2 when that worker "
                      "resumes.", words(self.ok("start")))
        for extra in (("--task", "a"), ("--decisions", "1"), ("--link", "https://example.com"), ("--settles", "a")):
            with self.subTest(extra=extra):
                self.refused("wait", "Text", "--answer-in", link, *extra,
                             reason="an --answer-in item takes only a text and --recommend")
        self.refused("wait", "--answer-in", link, reason="an --answer-in item needs a text")
        self.ok("done", "1")
        # With only such items, the header still comes first.
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Decisions for you (1):", "", section, f"- 2: In [worker thread]({link}): Remove /wt/x: git worktree remove "
                                                "/wt/x."])
        self.refused("finish", reason="items that wait: 2")
        self.ok("done", "2")
        self.assertEqual(self.ok("waiting").strip(), "Decisions for you: nothing.")

    def test_each_change_updates_the_dashboard_without_printing_the_list(self) -> None:
        self.ok("init", "demo")
        dashboard = self.folder() / "dashboard.md"
        link = WORKER.format("x")
        self.assertEqual(self.ok("wait", "Approve the release", "--link", link).splitlines(),
                         [f"Item 1 added: Approve the release. [thread]({link})", CAPTURE])
        self.assertIn(f"- 1: Approve the release. [thread]({link})", dashboard.read_text())
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", *worker_args("a"))
        self.assertNotIn("Decisions for you", self.ok("wait", "--task", "a"))
        self.assertIn(f"- 2: [a] waits on you. [a thread]({WORKER.format('a')})", dashboard.read_text())
        typed = self.ok("wait", "Type yes", "--answer-in", WORKER.format("a"))
        self.assertNotIn("Decisions for you", typed)
        self.assertIn(f"- 3: In [worker thread]({WORKER.format('a')}): Type yes.", dashboard.read_text())
        self.assertEqual(self.ok("done", "1", "2", "3").splitlines(),
                         ["Item 1 is done. Item 2 is done. Item 3 is done."])
        self.assertIn("Decisions for you: nothing.", dashboard.read_text())
        verified = self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "2", "--no-pr")
        self.assertNotIn("Decisions for you", verified)
        self.assertIn(f"- 4: [a] 2 decisions. [a thread]({WORKER.format('a')})", dashboard.read_text())
        # A command that changes no waiting item prints no list.
        for args in (("decision", "add", "Squash."), ("task", "add", "b", "Fix b"), ("outcome", "Ship it.")):
            with self.subTest(args=args):
                self.assertNotIn("Decisions for you", self.ok(*args))

    def test_an_item_without_a_task_or_a_link_gets_a_warning(self) -> None:
        # Items of two leads had no link to the child thread, so a copied list still lacked it (#796).
        self.ok("init", "demo")
        warning = ("Item 1 has no thread link. When a worker's thread holds this decision, run done 1 and add it "
                   "again with --link <thread link>.")
        self.assertEqual(self.ok("wait", "Approve the release").splitlines()[0],
                         f"Item 1 added: Approve the release. {warning}")
        self.assertEqual(self.ok("waiting").splitlines(), ["Decisions for you (1):", "- 1: Approve the release."])
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", *worker_args("a"))
        for args in (("Read the log", "--link", WORKER.format("x")), ("--task", "a"),
                     ("Type yes", "--answer-in", WORKER.format("a"))):
            with self.subTest(args=args):
                self.assertNotIn("no thread link", self.ok("wait", *args))

    def test_an_item_text_does_not_start_with_an_item_number(self) -> None:
        # A lead added item 36 again as --answer-in item 41, and the text kept "Item 36:", the number of a done
        # item (#783).
        self.ok("init", "demo")
        link = WORKER.format("w")
        reason = "the item text starts with an item number; the list prints the item's own number"
        for text in ("Item 36: approve the removal", "item 7:approve", "  ITEM 12 : approve"):
            for extra in ((), ("--answer-in", link)):
                with self.subTest(text=text, extra=extra):
                    self.refused("wait", text, *extra, reason=reason)
        self.ok("wait", "Approve item 36: the removal")
        self.ok("wait", "Items 3: approve")


class DecisionAndRuleTests(LeadStateTestCase):
    def test_decisions_are_added_and_dropped_by_id(self) -> None:
        self.ok("init", "demo")
        self.assertIn("D1: decision added.", self.ok("decision", "add", "Squash each merge."))
        self.ok("decision", "add", "Merge one PR at a time.")
        self.ok("decision", "drop", "D1")
        self.refused("decision", "drop", "D1", reason="no decision D1")
        self.assertIn("D3: decision added.", self.ok("decision", "add", "Workers start from master."))
        view = self.ok("show")
        self.assertNotIn("D1 ", view)
        self.assertIn("- D2 Merge one PR at a time.", view)

    def test_a_user_rule_shows_at_the_step_that_makes_it_due(self) -> None:
        # The user's rule of an install after each merge was only a decision; no step printed it, and a context
        # summary dropped it (#786).
        install = "Install the plugins on this Mac after a master update that changes a plugin."
        restart = "The user restarts the Codex sessions after installs: name this step once, and add no wait item."
        branch = "Name the worker's branch."
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        # Without a rule, no output names one.
        for command in ("start", "show"):
            with self.subTest(command=command):
                self.assertNotIn("Rule", self.ok(command))
        self.assertEqual(self.ok("rule", "add", install, "--when", "task-merged").strip(), "R1: rule added.")
        self.assertEqual(self.events()[-1], {"time": self.events()[-1]["time"], "command": "rule add", "rule": "R1",
                                             "when": "task-merged"})
        self.ok("rule", "add", restart, "--when", "start")
        self.ok("rule", "add", branch, "--when", "task-start")
        output = self.ok("start")
        self.assertIn(f"\n- Rule R2: {restart}\n", output)
        self.assertIn("Other tasks: none. Decisions: 0. Rules: 3. Look up details with show --open, show "
                      "--task NAME, show --decisions, show --rules, or waiting NUMBER.", output)
        self.assertNotIn(install, output)
        self.assertNotIn(branch, output)
        self.ok("task", "add", "a", "Task a")
        output = self.ok("task", "start", "a", *worker_args("a"))
        self.assertIn(f"\nRule R3: {branch}", output)
        self.assertNotIn(install, output)
        self.assertNotIn(restart, output)
        self.ok("task", "pr", "a", "5")
        output = self.ok("task", "merged", "a", "5", "abcdef1")
        self.assertIn(f"\nRule R1: {install}", output)
        self.assertNotIn(branch, output)
        self.assertNotIn(restart, output)
        self.assertIn(f"Rules:\n- R1 (at task merged) {install}\n- R2 (at start) {restart}\n- R3 (at task start) "
                      f"{branch}\n", self.ok("show"))
        self.assertEqual(self.ok("rule", "drop", "R1").strip(), "Rule R1 dropped.")
        self.refused("rule", "drop", "R1", reason="no rule R1")
        self.refused("rule", "add", "x" * 201, "--when", "start",
                     reason="the rule has 201 characters; the limit is 200")
        self.assertNotEqual(self.run_lead("rule", "add", install).returncode, 0, "a rule without --when")
        self.ok("task", "pr", "a", "6")
        self.assertNotIn(install, self.ok("task", "merged", "a", "6", "abcdef2"))
        self.assertIn("R4: rule added.", self.ok("rule", "add", install, "--when", "task-merged"))

    def test_decision_start_continues_the_numbers_of_the_user(self) -> None:
        # The user numbered the decisions from D76, and the lead added 14 to each ID that the script printed
        # (#642).
        self.ok("init", "demo")
        self.ok("decision", "add", "Squash each merge.")
        self.refused("decision", "start", "0", reason="a decision number is positive")
        self.refused("decision", "start", "1",
                     reason="the next decision is D2; decision start takes 2 or a higher number, so that no two "
                            "decisions, also a dropped one, have the same ID")
        self.assertEqual(self.ok("decision", "start", "76").strip(), "The next decision is D76.")
        self.assertEqual(self.events()[-1], {"time": self.events()[-1]["time"], "command": "decision start",
                                             "next_decision": 76})
        self.assertEqual(self.ok("decision", "add", "Merge one PR at a time.").strip(), "D76: decision added.")
        # A dropped decision keeps its ID: the number only moves forward.
        self.ok("decision", "drop", "D76")
        self.refused("decision", "start", "76", reason="the next decision is D77")
        self.ok("decision", "start", "80")
        self.ok("decision", "add", "Workers start from master.")
        view = self.ok("show")
        self.assertIn("- D1 Squash each merge.\n- D80 Workers start from master.", view)

    def test_decision_add_takes_a_label_only_when_it_is_the_next_id(self) -> None:
        # A lead stored 33 decisions under IDs 14 below the labels at the start of their texts (#614).
        self.ok("init", "demo")
        self.assertEqual(self.ok("decision", "add", "D1: Squash each merge.").strip(), "D1: decision added.")
        self.refused("decision", "add", "D17 Merge one PR at a time.",
                     reason="the decision starts with the label D17, but its ID is D2. Give the text without a "
                            "label, and cite the ID that the script prints. When the user numbers the decisions "
                            "from another number, run decision start <N> first")
        # The label that the ID replaces does not count toward the limit of 200 characters.
        self.ok("decision", "add", "D2 " + "x" * 200)
        for value in ("Dec 5 is the release date.", "D3x is a host."):
            self.ok("decision", "add", value)
        decisions = [(decision["id"], decision["text"]) for decision in json.loads(self.state_text())["decisions"]]
        self.assertEqual(decisions, [("D1", "Squash each merge."), ("D2", "x" * 200),
                                     ("D3", "Dec 5 is the release date."), ("D4", "D3x is a host.")])


if __name__ == "__main__":
    unittest.main()
