"""Checks of the merge gates of matt_automode_hook.py: the verify gate, the gate settings file, and the
merge-permit gate.

- the verify gate at the merge: no verify skill, docs and tests only, a verify
  run that covers the merge, a change after the verify run (also by the shell),
  observe and enforce modes;
- the gate settings file: read at the default branch, a change of it blocked in
  every mode, an unknown mode blocked;
- the merge-permit gate (#851): a merge needs a merge permit of the step script
  for its head, and for its PR number when it names one; observe and enforce
  modes.
"""

from __future__ import annotations

import json
import unittest

from matt_automode_hook_support import SCRIPT, SETTINGS, SKILL, AutomodeHookCase


class VerifyGateTests(AutomodeHookCase):
    def typed_verify(self, source: str) -> None:
        self.hook({"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command",
                   "command_name": "verify", "command_args": "", "command_source": source, "prompt": "/verify"})

    # The verify gate.

    def test_no_verify_skill_passes_and_the_record_says_so(self):
        self.start()
        self.mode("enforce")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.merge(head)

        check = self.checks()[-1]
        self.assertEqual((check["decision"], check["gate"], check["text"], check["head"], check["pr"]),
                         ("passed", "verify", "no verify skill", head, "5"))
        self.assertIn(f"Verify: passed for HEAD {head}: no verify skill", self.status())

    def test_a_verify_run_before_the_commit_covers_the_merge(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        self.write("b.py", "b = 1\n")
        self.verify_started()
        head = self.commit("change", "a.py", "b.py")

        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")
        self.assertIn("covers the 2 changed files", self.checks()[-1]["text"])
        self.assertEqual(len(self.state()["verify_runs"]), 1)

    def test_a_typed_verify_records_a_verify_run(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.typed_verify("projectSettings")
        self.merge(head)

        self.assertEqual(self.state()["verify_runs"][0]["head"], head)
        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_a_change_after_the_verify_run_blocks_in_enforce_mode_each_time(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        self.verify_started()
        self.commit("change", "a.py")
        with open(self.repo / "a.py", "a") as handle:  # a shell write, not an edit tool
            handle.write("a = 3\n")
        head = self.commit("fix", "a.py")

        first = self.merge(head, code=2)
        second = self.merge(head, code=2)

        for result in (first, second):
            self.assertIn("changed after the last verify run", result.stderr)
            self.assertIn("a.py", result.stderr)
            self.assertIn("The agent cannot override a blocked merge", result.stderr)
            self.assertTrue(result.stderr.splitlines()[1].startswith("Next: run the project's verify skill"))
        self.assertEqual([check["decision"] for check in self.checks() if check["gate"] == "verify"],
                         ["blocked", "blocked"])
        self.assertIn(f"Verify: blocks the merge of HEAD {head}", self.status())

    def test_a_personal_verify_skill_gives_no_verify_run(self):
        self.start()
        personal = self.tmp / "claude" / "skills" / "verify"
        personal.mkdir(parents=True)
        (personal / "SKILL.md").write_text("---\nname: verify\ndescription: Mine.\n---\nRun it.\n")

        result = self.verify_started()
        self.typed_verify("userSettings")

        self.assertEqual(self.state().get("verify_runs", []), [])
        self.assertIn("personal skill", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
        self.typed_verify("projectSettings")
        self.assertEqual(len(self.state()["verify_runs"]), 1)

    def test_a_nested_project_verify_skill_counts(self):
        self.start()
        self.mode("enforce")
        self.on_master("apps/web/" + SKILL, "---\nname: verify\ndescription: Run the app.\n---\nRun it.\n")
        self.write("apps/web/a.py", "a = 1\n")

        self.verify_started("apps/other:verify")
        self.assertEqual(self.state().get("verify_runs", []), [])
        self.verify_started("apps/web:verify")
        head = self.commit("change", "apps/web/a.py")
        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_a_symbolic_link_or_a_submodule_after_the_verify_run_passes(self):
        sub = self.tmp / "sub"
        self.git("init", "-q", "-b", "master", str(sub), cwd=self.tmp)
        (sub / "s.py").write_text("s = 1\n")
        self.git("add", "s.py", cwd=sub)
        self.git("commit", "-q", "-m", "s", cwd=sub)
        self.start()
        self.mode("enforce")
        self.verify_skill()
        (self.repo / "link.py").symlink_to("a.py")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")

        self.verify_started()
        head = self.commit("add a link and a submodule", "link.py", ".gitmodules", "sub")
        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_observe_mode_allows_the_merge_and_records_an_observation(self):
        self.start()
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        context = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", context)
        self.assertIn("observe mode", context["additionalContext"])
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["mode"]), ("observed", "observe"))
        status = self.status()
        self.assertIn("Gates: verify observe, permit observe (no .dev-skills/automode-gates.json at origin/master",
                      status)
        self.assertIn(f"Verify: would block the merge of HEAD {head}: no verify run", status)
        self.assertIn(f"PR #5 at {head}: observed (verify)", status)

    def test_a_verify_skill_through_a_folder_link_counts(self):
        self.start()
        self.mode("enforce")
        self.git("checkout", "-q", "master")
        self.write("tools/verify/SKILL.md", "---\nname: verify\ndescription: Run it.\n---\nRun it.\n")
        (self.repo / ".claude" / "skills").mkdir(parents=True)
        (self.repo / ".claude" / "skills" / "verify").symlink_to("../../tools/verify")
        self.commit("link the verify skill", "tools/verify/SKILL.md", ".claude/skills/verify")
        self.publish()
        self.git("checkout", "-q", "feature")
        self.git("rebase", "-q", "master")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head, code=2)

        self.assertIn("no verify run", result.stderr)


class GateSettingsTests(AutomodeHookCase):
    # The gate settings file.

    def test_a_change_of_the_settings_file_is_blocked_in_every_mode(self):
        self.start()
        for mode in ("off", "observe", "enforce"):
            with self.subTest(mode=mode):
                self.mode(mode)
                self.write(SETTINGS, "{}\n")
                head = self.commit("change the gate", SETTINGS)

                result = self.merge(head, code=2)

                self.assertIn("the PR changes the gate settings file", result.stderr)
                self.assertIn("leave this merge to the user", result.stderr)
                self.assertEqual(self.checks()[-1]["gate"], "settings")
                self.git("reset", "-q", "--hard", "master")

    def test_an_unknown_mode_or_gate_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        self.commit("change", "a.py")
        for text in ('{"verify": "strict"}', '{"verfy": "enforce"}', "not json", "[]",
                     '{"verify": "enforce", "verify": "off"}'):
            with self.subTest(text=text):
                self.on_master(SETTINGS, text + "\n")
                head = self.git("rev-parse", "HEAD")

                result = self.merge(head, code=2)

                self.assertIn(SETTINGS, result.stderr)
                self.assertIn("Gates: cannot decide", self.status())

    def test_the_mode_comes_from_the_default_branch_not_the_pr(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.git("checkout", "-q", "-b", "other", "master")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.merge(head, code=2)

        self.assertEqual(self.checks()[-1]["mode"], "enforce")


class MergePermitGateTests(AutomodeHookCase):
    # The merge-permit gate (#851).

    def add_permit(self, head: str, pr: int = 5, ticket: str = "implementing",
                   time: str = "2026-12-04T00:00:00Z", limits: bool = False) -> None:
        """Store a merge permit of ticket #10 in the run state, as ticket permit of the step script does after its
        checks, with the ticket in the state ticket and its phase 5 record at 2026-12-03."""
        (path,) = self.repo.glob(".scratch/*/automode.json")
        state = json.loads(path.read_text())
        state["tickets"] = [{"number": 10, "state": ticket, "started": "2026-12-03T00:00:00Z",
                             "worktree": str(self.repo), "comparison": self.git("rev-parse", "master"),
                             "review": {"time": "2026-12-03T00:00:00Z", "kind": "attested", "head": head,
                                        "record": "05_review.md", "checked": "test"}}]
        state.setdefault("permits", []).append({"time": time, "ticket": 10, "pr": pr, "head": head,
                                                "command": f"gh pr merge {pr} --match-head-commit {head} --squash"})
        if limits:
            state["permits"][-1]["limits"] = state["tickets"][0]["comparison"]
        path.write_text(json.dumps(state))

    def permit_checks(self) -> list[dict]:
        return [check for check in self.checks() if check["gate"] == "permit"]

    def test_docs_and_tests_need_no_verify_run(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        for path in ("README.md", "docs/guide.html", "tests/test_a.py", "src/a_test.go", "web/a.spec.ts"):
            self.write(path, "x\n")
        head = self.commit("docs and tests", "README.md", "docs/guide.html", "tests/test_a.py",
                           "src/a_test.go", "web/a.spec.ts")

        self.add_permit(head, limits=True)
        self.merge(head)

        self.assertEqual(self.checks()[-1]["text"], "the changes are docs and tests only")

    def test_changed_test_needs_the_limit_check_even_when_the_permit_gate_is_off(self):
        self.start()
        self.on_master(SETTINGS, '{"permit":"off"}\n')
        self.write("tests/test_limit.py", "WORD_BUDGET = 800\n")
        head = self.commit("limit", "tests/test_limit.py")
        self.add_permit(head)

        self.assertIn("limit comparison", self.merge(head, code=2).stderr)
        self.assertEqual(self.checks()[-1]["gate"], "limits")
        self.add_permit(head, pr=6, limits=True)
        self.merge(head, code=2)
        self.add_permit(head, limits=True)
        self.merge(head)

    def test_a_merge_without_a_permit_is_observed_then_blocked_in_enforce_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("The merge-permit gate of matt-automode is in observe mode, so this merge goes through.",
                      context)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", context)
        self.assertEqual([(check["decision"], check["mode"]) for check in self.permit_checks()],
                         [("observed", "observe")])
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        head = self.git("rev-parse", "HEAD")

        result = self.merge(head, code=2)

        self.assertIn(f"blocked the merge: the merge-permit gate failed for {head}: no merge permit for PR #5 at the "
                      f"head {head}", result.stderr)
        self.assertIn(f'python3 "{SCRIPT}" ticket permit <N> --pr <PR>', result.stderr)
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"], self.checks()[-1]["mode"]),
                         ("blocked", "permit", "enforce"))
        self.assertIn("Gates: verify observe, permit enforce (.dev-skills/automode-gates.json at origin/master)",
                      self.status())

    def test_a_permit_for_the_head_and_the_pr_passes_the_gate(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.add_permit("1" * 40)
        self.add_permit(head, pr=6)

        base = self.git("rev-parse", "master")

        result = self.merge(head, code=2)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)
        result = self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                            "tool_input": {"number": 6, "expectedHeadSha": base}}, code=2)
        self.assertIn(f"no merge permit for PR #6 at the head {base}", result.stderr)

        self.add_permit(head)
        self.merge(head)
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                   "tool_input": {"expectedHeadSha": head}})

        self.assertEqual([check["decision"] for check in self.permit_checks()],
                         ["blocked", "blocked", "passed", "passed"])
        self.assertIn("the merge permit of 2026-12-04T00:00:00Z for ticket #10, PR #5", self.permit_checks()[2]["text"])

    def test_a_merge_names_its_pr_by_number_or_names_no_pr(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.add_permit(head, pr=6)

        result = self.shell(f"gh pr merge '#5' --squash --match-head-commit {head}", code=2)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)
        result = self.shell(f"gh pr merge feature --squash --match-head-commit {head}", code=2)
        self.assertIn("the merge names the PR as feature; a merge permit counts only for a merge that names the PR "
                      "by its number, or names no PR", result.stderr)
        self.shell(f"gh pr merge '#6' --squash --match-head-commit {head}")
        self.shell(f"gh pr merge --squash --match-head-commit {head}")

        self.assertEqual([(check["pr"], check["decision"]) for check in self.permit_checks()],
                         [("#5", "blocked"), ("feature", "blocked"), ("#6", "passed"), (None, "passed")])

    def test_a_permit_counts_only_while_its_ticket_is_in_progress_after_its_phase_five_record(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        for ticket, time in (("stopped", "2026-12-04T00:00:00Z"), ("planned", "2026-12-04T00:00:00Z"),
                             ("implementing", "2026-12-02T00:00:00Z")):
            with self.subTest(ticket=ticket, time=time):
                (path,) = self.repo.glob(".scratch/*/automode.json")
                state = json.loads(path.read_text())
                state["permits"] = []
                path.write_text(json.dumps(state))
                self.add_permit(head, ticket=ticket, time=time)

                result = self.merge(head, code=2)

                self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)

    def test_the_merge_permit_gate_can_be_off(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "off", "verify": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        self.assertEqual(result.stdout, "")
        self.assertEqual([(check["gate"], check["decision"], check["text"]) for check in self.checks()],
                         [("permit", "passed", "the merge-permit gate is off"),
                          ("verify", "passed", "no verify skill")])


if __name__ == "__main__":
    unittest.main()
