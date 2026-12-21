"""Checks of task flag of t3_project_lead.py: the record of a flag, the flag route over the provider tiers
or the driver kinds, and the refusal of a flagged thread as a worker.
"""

from __future__ import annotations

import json
import unittest

from t3_project_lead_support import LeadStateTestCase, WORKER, worker_args

# The user's tiers when a worker asked "keep Opus 5.5 or switch to Opus 5" after a flag (#756): Codex is tier 3.
USER_TIERS = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}}],
              [{"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}},
               {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5",
                "options": {"effort": "high", "fastMode": False}}],
              [{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}]]
# The steps of the flag route without a tiers file.
CODEX_STEP = ("Codex: a provider instance of driverKind codex in orchestrator_capabilities, with its first model, "
              "with line 1 in the Codex form, $dev-skills:<skill>.")
SONNET_STEP = ("Sonnet: claude-sonnet-5-6 on a provider instance of driverKind claudeAgent in "
               "orchestrator_capabilities, with line 1 in the Claude Code form, /dev-skills:<skill>.")
# Two models on one instance in one tier, as in #942.
TWO_MODEL_TIERS = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}},
              {"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}}],
             [{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}]]
SONNET_3 = '{"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}}'
CODEX_TARGET = '{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}'
CLAUDE_LINE = ", with line 1 in the Claude Code form, /dev-skills:<skill>."
CODEX_LINE = ", with line 1 in the Codex form, $dev-skills:<skill>."
TIER_ROUTE_END = ("Start the next worker on the first target above that orchestrator_capabilities lists and that has "
                  "not hit its usage limit; when none is free, wait for the reset that its message names. Then run "
                  "task worker {name} <new link> --worktree <path>.")
ROUTE_END = ("Start the next worker on the first target of step 1. When that target has hit its usage limit, take "
             "the next target of the step that has not; when none is free, wait for the reset that its message "
             "names. Take the next step only when orchestrator_capabilities lists no target of a step. Then run "
             "task worker {name} <new link> --worktree <path>.")


class TaskFlagTests(LeadStateTestCase):
    # task flag records each flag of a worker and prints the flag route (#756). With tiers, the other targets of the
    # worker's tier come first, then the other tiers in tier order (#942); without tiers, Codex, then
    # claude-sonnet-5-6 on Claude Code. Then the user.

    def flag_home(self) -> None:
        """Give the script a home folder of the test, so that no flag test reads the user's tiers file."""
        self.home = self.tmp / "home"
        self.env["HOME"] = str(self.home)

    def tiers(self, tiers) -> None:
        """Write the tiers file of the home folder of the test."""
        self.flag_home()
        path = self.home / ".config" / "cc-toolkit" / "t3-project-lead" / "tiers.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"tiers": tiers}), encoding="utf-8")

    def started(self, name: str = "a") -> None:
        """Start task `name` in a lead state whose home folder has no tiers file yet."""
        self.flag_home()
        self.ok("init", "demo")
        self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", name, WORKER.format(1), "--worktree", "/wt/a1")

    def test_a_flag_on_opus_takes_the_other_models_of_its_tier_first(self) -> None:
        self.tiers(TWO_MODEL_TIERS)
        self.started()
        output = self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5")
        self.assertEqual(output.strip().splitlines(), [
            f"a: flag 1 recorded: claude-opus-5-5 on claudeAgent_3, worker {WORKER.format(1)}. Send nothing more "
            "to that thread.",
            "Flag route of a, from its next step:",
            f"1. {SONNET_3}{CLAUDE_LINE}",
            f"2. {CODEX_TARGET}{CODEX_LINE}",
            "3. The user: run wait --task a.",
            TIER_ROUTE_END.format(name="a"),
            # The route reads the Codex usage as dispatch does (#784): the T3 folder of the test has no settings
            # file.
            f"Codex usage not read: no T3 settings file at {self.tmp / 't3' / 'userdata' / 'settings.json'}. The "
            "tier order stays."])
        self.assertEqual(self.task("a")["flags"], [{"worker": WORKER.format(1), "instance": "claudeAgent_3",
                                                    "model": "claude-opus-5-5",
                                                    "time": self.task("a")["flags"][0]["time"]}])
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("task", "flag", "worker", "instance", "model", "next")},
                         {"task": "a", "flag": 1, "worker": WORKER.format(1), "instance": "claudeAgent_3",
                          "model": "claude-opus-5-5", "next": "claudeAgent_3 claude-sonnet-5-5"})
        # A rephrased request in the flagged thread is the same flagged session: no second flag of a worker.
        self.refused("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5",
                     reason=f"{WORKER.format(1)} is flagged already (flag 1 of a)")
        # The flagged Sonnet worker goes to the next tier: the flag on Opus keeps Opus out of the route.
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        output = self.ok("task", "flag", "a", "claudeAgent_3", "claude-sonnet-5-5")
        self.assertEqual(output.strip().splitlines()[1:5], [
            "Flag route of a, from its next step:", f"1. {CODEX_TARGET}{CODEX_LINE}",
            "2. The user: run wait --task a.", TIER_ROUTE_END.format(name="a")])
        self.ok("task", "worker", "a", WORKER.format(3), "--worktree", "/wt/a3")
        output = self.ok("task", "flag", "a", "codex", "gpt-6.2-astra")
        self.assertNotIn("Decisions for you", output)
        self.assertEqual(output.strip().splitlines(), [
            f"a: flag 3 recorded: gpt-6.2-astra on codex, worker {WORKER.format(3)}. Send nothing more to that "
            "thread.",
            "Flag route of a: used up, so a waits on the user. Item 1 added: [a] Each step of the flag route "
            "flagged a worker: name a provider instance and model for this task, or cancel it. "
            f"[a thread]({WORKER.format(3)})"])
        self.assertEqual(self.events()[-1]["next"], "user")
        self.assertIn("Each step of the flag route flagged a worker", self.ok("waiting"))
        self.refused("task", "flag", "a", "codex", "gpt-6.2-astra",
                     reason=f"{WORKER.format(3)} is flagged already (flag 3 of a)")

    def test_a_flagged_worker_takes_its_own_tier_then_the_other_tiers_in_order(self) -> None:
        sonnet_3 = {"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5"}
        opus_2 = {"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}
        haiku_2 = {"providerInstanceId": "claudeAgent_2", "model": "claude-haiku-5-5"}
        codex = {"providerInstanceId": "codex", "model": "gpt-6.2-astra"}
        self.tiers([[sonnet_3], [opus_2, haiku_2], [codex]])
        self.started()
        route = self.ok("task", "flag", "a", "claudeAgent_2", "claude-opus-5-5").strip().splitlines()[2:6]
        self.assertEqual(route, [f"1. {json.dumps(haiku_2)}{CLAUDE_LINE}", f"2. {json.dumps(sonnet_3)}{CLAUDE_LINE}",
                                 f"3. {json.dumps(codex)}{CODEX_LINE}", "4. The user: run wait --task a."])
        # A model with a context-window suffix is the model of its tier line, and each flagged model stays out.
        self.ok("task", "worker", "a", *worker_args(2))
        route = self.ok("task", "flag", "a", "claudeAgent_3", "Claude-Sonnet-5-5[1m]").strip().splitlines()[2:5]
        self.assertEqual(route, [f"1. {json.dumps(haiku_2)}{CLAUDE_LINE}", f"2. {json.dumps(codex)}{CODEX_LINE}",
                                 "3. The user: run wait --task a."])
        # A worker on no tier line, as on an instance that the user named, takes the tiers in order.
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args(3))
        route = self.ok("task", "flag", "b", "claudeAgent_9", "claude-opus-5-5").strip().splitlines()[2:6]
        self.assertEqual(route, [f"1. {json.dumps(sonnet_3)}{CLAUDE_LINE}", f"2. {json.dumps(haiku_2)}{CLAUDE_LINE}",
                                 f"3. {json.dumps(codex)}{CODEX_LINE}", "4. The user: run wait --task b."])

    def test_a_worker_that_started_on_a_step_of_the_route_skips_that_step(self) -> None:
        # Without a tiers file, the route keeps its Codex and Sonnet steps.
        self.started()
        # A worker on Codex, as after a usage limit, goes to Sonnet.
        lines = self.ok("task", "flag", "a", "codex", "gpt-6.2-astra").strip().splitlines()
        self.assertEqual(lines[2:4], [f"1. {SONNET_STEP}", "2. The user: run wait --task a."])
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args(5))
        # A worker on Sonnet goes to Codex, and then to the user.
        # The Sonnet step is used for any form of the model, also with a context-window suffix.
        lines = self.ok("task", "flag", "b", "claudeAgent", "Claude-Sonnet-5-5[1m]").strip().splitlines()
        self.assertEqual(lines[2:4], [f"1. {CODEX_STEP}", "2. The user: run wait --task b."])
        self.ok("task", "worker", "b", *worker_args(6))
        lines = self.ok("task", "flag", "b", "Codex_2", "gpt-6.2-astra-mini").strip().splitlines()
        self.assertTrue(lines[1].startswith("Flag route of b: used up, so b waits on the user. Item 1 added: [b]"),
                        lines)

    def test_current_sonnet_flag_skips_sonnet_without_tiers(self) -> None:
        self.started()
        lines = self.ok("task", "flag", "a", "claudeAgent", "Claude-Sonnet-5-6[1m]").splitlines()
        self.assertEqual(lines[2:4], [f"1. {CODEX_STEP}", "2. The user: run wait --task a."])

    def test_without_a_tiers_file_the_route_names_the_driver_kinds(self) -> None:
        self.started()
        self.assertEqual(self.ok("task", "flag", "a", "claudeAgent", "claude-opus-5-5").strip().splitlines()[2:6],
                         [f"1. {CODEX_STEP}", f"2. {SONNET_STEP}", "3. The user: run wait --task a.",
                          ROUTE_END.format(name="a")])
        self.assertEqual(self.events()[-1]["next"], "codex")
        # With a tiers file, the route offers only the targets of the tiers (#942): a target of another kind has
        # the line 1 form of its host, and the flags on their models use the route up.
        gemini, flash = ({"providerInstanceId": "antigravity", "model": model} for model in ("gemini-4-pro",
                                                                                           "gemini-4-flash"))
        self.tiers([[gemini], [flash]])
        self.ok("task", "worker", "a", *worker_args(2))
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", *worker_args(3))
        host = ", with line 1 in the form of its host."
        self.assertEqual(self.ok("task", "flag", "b", "codex", "gpt-6.2-astra").strip().splitlines()[2:5],
                         [f"1. {json.dumps(gemini)}{host}", f"2. {json.dumps(flash)}{host}",
                          "3. The user: run wait --task b."])
        self.ok("task", "worker", "b", *worker_args(4))
        self.ok("task", "flag", "b", "antigravity", "Gemini-4-Pro")
        self.ok("task", "worker", "b", *worker_args(5))
        self.assertIn("Flag route of b: used up", self.ok("task", "flag", "b", "antigravity", "gemini-4-flash"))
        # A tiers file that cannot be read does not stop the record of a flag.
        self.tiers("claudeAgent_3")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", *worker_args(6))
        output = self.ok("task", "flag", "c", "claudeAgent_3", "claude-opus-5-5")
        self.assertIn("2. Sonnet: claude-sonnet-5-6 on a provider instance of driverKind claudeAgent", output)
        self.assertIn("Tiers: the tiers file", output)

    def test_the_flag_route_takes_the_targets_of_the_project_tiers(self) -> None:
        # The project's own tiers file replaces the default file as a whole (#850).
        self.flag_home()
        self.ok("tiers", "set", json.dumps([[{"providerInstanceId": "codex_2", "model": "gpt-6.2-astra-mini"}]]))
        self.tiers(USER_TIERS)
        self.started()
        lines = self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5").strip().splitlines()
        self.assertEqual(lines[2:4], [
            '1. {"providerInstanceId": "codex_2", "model": "gpt-6.2-astra-mini"}, with line 1 in the Codex form, '
            "$dev-skills:<skill>.",
            "2. The user: run wait --task a."])

    def test_a_flagged_thread_is_never_a_worker_again(self) -> None:
        self.started()
        self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5")
        self.ok("task", "add", "b", "Task b")
        reason = "is a flagged worker of a; never reuse a flagged thread"
        # Each form of the link names the flagged thread: another environment, another case, a percent-encoded
        # character, or the Markdown link around it.
        forms = (WORKER.format(1), "t3-thread://v2/env-2/thread-1", "t3-thread://v2/env/THREAD-1",
                 "t3-thread://v2/env/thread%2D1", f"[worker]({WORKER.format(1)})")
        for form in forms:
            with self.subTest(form=form):
                self.refused("task", "start", "b", form, reason=reason)
                self.refused("task", "worker", "a", form, reason=reason)
        self.ok("task", "worker", "a", *worker_args(2))
        self.refused("task", "worker", "a", WORKER.format(1), reason=reason)

    def test_task_flag_refuses_a_task_without_a_running_worker_and_bad_words(self) -> None:
        self.flag_home()
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.refused("task", "flag", "a", "codex", "gpt-6.2-astra", reason="task flag")
        self.refused("task", "flag", "missing", "codex", "gpt-6.2-astra", reason="missing")
        self.ok("task", "start", "a", *worker_args(1))
        for instance, model in (("", "m"), ("codex x", "m"), ("codex", " "), ("codex", "a b")):
            with self.subTest(instance=instance, model=model):
                self.refused("task", "flag", "a", instance, model, reason="one word")


if __name__ == "__main__":
    unittest.main()
