"""The lead chooses a provider in one tier before it chooses a model."""

import json
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, worker_args

OPUS = {"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "high"}}
SONNET = {"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}}
OTHER = {"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}


class ChooseTests(LeadStateTestCase):
    def setUp(self):
        super().setUp()
        self.env["HOME"] = str(self.tmp / "home")

    def start_task(self):
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", *worker_args(1))

    def test_move_after_a_flag_excludes_the_flagged_model_on_every_instance(self):
        later = {"providerInstanceId": "claudeAgent", "model": "claude-haiku-5-5"}
        self.ok("tiers", "set", json.dumps([[OPUS, OTHER, SONNET], [later]]))
        self.start_task()
        route = self.ok("task", "flag", "a", "claudeAgent_3", "Claude-Opus-5-5[1m]")
        self.assertIn("1. " + json.dumps(SONNET), route)
        self.ok("task", "worker", "a", *worker_args(2))
        moved = self.ok("tiers", "choose", "--move", "a", "claudeAgent_3", "claude-sonnet-5-5")
        self.assertEqual(json.loads(moved), later)

    def test_choose_draws_only_from_the_first_instance_in_the_first_tier(self):
        later = {"providerInstanceId": "claudeAgent_3", "model": "claude-haiku-5-5"}
        self.ok("tiers", "set", json.dumps([[OPUS, OTHER, SONNET], [later]]))
        for index, expected in enumerate((OPUS, SONNET)):
            with self.subTest(index=index), mock.patch("random.choice", side_effect=lambda models: models[index]):
                self.assertEqual(json.loads(self.ok("tiers", "choose")), expected)

    def test_move_tries_the_workers_tier_before_returning_to_tier_one(self):
        early = {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5"}
        self.ok("tiers", "set", json.dumps([[early], [OPUS, SONNET, OTHER]]))
        self.start_task()
        move = ("tiers", "choose", "--move", "a", "claudeAgent_3", "Claude-Opus-5-5[1m]")
        self.assertEqual(json.loads(self.ok(*move)), SONNET)
        skip = ("--skip", "claudeAgent_3", "claude-sonnet-5-5")
        self.assertEqual(json.loads(self.ok(*move, *skip)), OTHER)
        skip += ("--skip", "claudeAgent_2", "claude-opus-5-5")
        self.assertEqual(json.loads(self.ok(*move, *skip)), early)
        self.assertIn("Wait for a reset", self.ok(*move, *skip, "--skip", "claudeAgent", "claude-opus-5-5"))

    def test_user_choice_restricts_the_draw(self):
        self.ok("tiers", "set", json.dumps([[OPUS, SONNET], [OTHER]]))
        self.assertEqual(json.loads(self.ok("tiers", "choose", "--instance", "claudeAgent_2")), OTHER)
        self.assertEqual(json.loads(self.ok("tiers", "choose", "--model", "Claude-Sonnet-5-5[1m]")), SONNET)
        self.assertIn("No matching target", self.ok("tiers", "choose", "--instance", "claudeAgent_2",
                                                     "--model", "claude-sonnet-5-5"))

    def test_flag_draws_an_eligible_model_and_records_the_chosen_target(self):
        failed = {"providerInstanceId": "claudeAgent", "model": "claude-haiku-5-5"}
        self.ok("tiers", "set", json.dumps([[failed, OPUS, OTHER, SONNET]]))
        self.start_task()
        with mock.patch("random.choice", side_effect=lambda models: models[-1]):
            output = self.ok("task", "flag", "a", "claudeAgent", "claude-haiku-5-5")
        self.assertIn("1. " + json.dumps(SONNET), output)
        self.assertEqual(self.events()[-1]["next"], "claudeAgent_3 claude-sonnet-5-5")

    def test_git_task_uses_codex_by_default(self):
        codex = {"providerInstanceId": "codex_1", "model": "gpt"}
        self.ok("tiers", "set", json.dumps([[codex], [OPUS]]))
        self.ok("init", "demo")
        self.ok("task", "add", "write", "Fetch and commit", "--writes-git")
        choice = self.run_lead("tiers", "choose", "--task", "write")
        self.assertEqual(json.loads(choice.stdout), codex)
        self.assertNotIn("Skip", choice.stderr)

    def test_git_task_can_use_a_codex_instance_outside_the_tiers(self):
        self.ok("tiers", "set", json.dumps([[OPUS]]))
        self.ok("init", "demo")
        self.ok("task", "add", "write", "Fetch and commit", "--writes-git")
        unlisted = self.ok("tiers", "choose", "--task", "write", "--instance", "codex_2")
        self.assertEqual(unlisted.strip(), "No matching target in the tiers. Use the user's choice from "
                                           "orchestrator_capabilities.")

    def test_git_task_skips_codex_set_to_false_but_read_only_task_can_use_it(self):
        codex = {"providerInstanceId": "codex_1", "model": "gpt", "canWriteSharedGit": False}
        self.ok("tiers", "set", json.dumps([[codex], [OPUS]]))
        self.ok("init", "demo")
        self.ok("task", "add", "read", "Review the diff")
        self.ok("task", "add", "write", "Fetch and commit", "--writes-git")
        self.assertEqual(json.loads(self.ok("tiers", "choose", "--task", "read")), {"providerInstanceId": "codex_1",
                                                                                     "model": "gpt"})
        choice = self.run_lead("tiers", "choose", "--task", "write")
        self.assertEqual(choice.returncode, 0, choice.stderr)
        self.assertEqual(json.loads(choice.stdout), OPUS)
        self.assertIn("Skip codex_1 gpt", choice.stderr)
        self.assertIn("shared .git", choice.stderr)
        blocked = self.ok("tiers", "choose", "--task", "write", "--instance", "codex_1")
        self.assertIn("No matching target can write", blocked)

    def test_git_access_is_per_target_and_stays_out_of_worker_options(self):
        first = {"providerInstanceId": "codex", "model": "one", "canWriteSharedGit": False}
        second = {"providerInstanceId": "codex", "model": "two", "options": {"fastMode": False}}
        explicit = dict(second, canWriteSharedGit=True)
        self.ok("tiers", "set", json.dumps([[first, explicit]]))
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Push", "--writes-git")
        choice = self.run_lead("tiers", "choose", "--task", "a")
        self.assertIn("Skip codex one", choice.stderr)
        self.assertEqual(json.loads(choice.stdout), second)
        self.assertEqual(json.loads(self.ok("tiers", "choose", "--model", "two")), second)
        self.assertIn('"canWriteSharedGit": true', self.ok("tiers"))
        wrong = self.run_lead("tiers", "set", json.dumps([[dict(second, canWriteSharedGit="true")]]))
        self.assertEqual(wrong.returncode, 1)
        self.assertIn("canWriteSharedGit must be a boolean", wrong.stderr)

    def test_git_retries_skip_a_codex_alias_and_keep_the_workers_tier(self):
        alias = {"providerInstanceId": "personal", "model": "one", "canWriteSharedGit": False}
        allowed = {"providerInstanceId": "codex_b", "model": "two"}
        settings = self.tmp / "t3" / "userdata" / "settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"providerInstances": {"personal": {"driver": "codex"}}}))
        self.ok("tiers", "set", json.dumps([[SONNET], [OPUS, alias, allowed]]))
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Commit", "--writes-git")
        self.ok("task", "start", "a", *worker_args(1))
        move = self.run_lead("tiers", "choose", "--move", "a", "claudeAgent_3", OPUS["model"])
        self.assertEqual(json.loads(move.stdout), allowed)
        self.assertIn("Skip personal one", move.stderr)
        route = self.ok("task", "flag", "a", "claudeAgent_3", OPUS["model"])
        self.assertIn("Skip personal one", route)
        self.assertNotIn('"personal"', route)
        self.assertIn("1. " + json.dumps(allowed), route)
        self.assertEqual(self.events()[-1]["next"], "codex_b two")

    def test_closeout_skips_codex_set_to_false_even_after_a_flag(self):
        codex = {"providerInstanceId": "codex", "model": "gpt", "canWriteSharedGit": False}
        self.ok("tiers", "set", json.dumps([[codex, OPUS]]))
        self.start_task()
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.ok("task", "verified", "a", "--result", "Passed.", "--decisions", "0")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close", "Remove worktrees", "--kind", "closeout")
        self.assertEqual(json.loads(self.ok("tiers", "choose", "--task", "close")), OPUS)
        self.ok("task", "start", "close", *worker_args(2))
        route = self.ok("task", "flag", "close", "claudeAgent_3", OPUS["model"])
        self.assertIn("Skip codex gpt", route)
        self.assertIn("Name an eligible target", route)
        self.assertEqual(self.events()[-1]["next"], "user")

    def test_empty_task_name_cannot_bypass_task_lookup(self):
        self.ok("init", "demo")
        self.ok("tiers", "set", json.dumps([[OPUS]]))
        self.refused("tiers", "choose", "--task", "", reason="no task named")

    def test_invalid_access_mark_stops_a_git_retry_but_keeps_the_flag(self):
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Push", "--writes-git")
        self.ok("task", "start", "a", *worker_args(1))
        path = self.tmp / "home" / ".config" / "cc-toolkit" / "t3-project-lead" / "tiers.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        bad = {"providerInstanceId": "codex", "model": "gpt", "canWriteSharedGit": "false"}
        path.write_text(json.dumps({"tiers": [[bad]]}), encoding="utf-8")
        route = self.ok("task", "flag", "a", "claudeAgent_3", OPUS["model"])
        self.assertIn("canWriteSharedGit must be a boolean", route)
        self.assertNotIn("1. Codex", route)
        self.assertEqual(self.events()[-1]["next"], "user")
