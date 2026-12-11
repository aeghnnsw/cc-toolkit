"""The lead chooses a provider in one tier before it chooses a model."""

import json
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, WORKER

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
        self.ok("task", "start", "a", WORKER.format(1))

    def test_move_after_a_flag_excludes_the_flagged_model_on_every_instance(self):
        later = {"providerInstanceId": "claudeAgent", "model": "claude-haiku-5-5"}
        self.ok("tiers", "set", json.dumps([[OPUS, OTHER, SONNET], [later]]))
        self.start_task()
        route = self.ok("task", "flag", "a", "claudeAgent_3", "Claude-Opus-5-5[1m]")
        self.assertIn("1. " + json.dumps(SONNET), route)
        self.ok("task", "worker", "a", WORKER.format(2))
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
