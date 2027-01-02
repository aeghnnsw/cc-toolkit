"""The job rule and the project job limits through the lead CLI."""
import json
import os
import re
import shlex
import subprocess
import sys
import unittest

from test_t3_project_lead import JOB_RULE
from t3_project_lead_support import LeadStateTestCase, OTHER, OWNER, SCRIPT, WORKER, worker_args

LEAD = f"t3-thread://v2/env/{OWNER}"
QUOTE = "Allow eight cores for each job."
ALLOWANCE = {
    "targets": {"slurm-cpu": {"how": "sbatch -p cpu"}, "local": {}},
    "perLaunch": {"cpuCores": 8, "storageGB": 0.5},
    "concurrent": 1,
}
ALLOWANCE_LINE = ("Project job limits: run only on these targets: slurm-cpu (sbatch -p cpu); local. Each job: "
               "cpuCores 8, gpus 0, storageGB 0.5. Jobs of the project at the same time: at most 1.")
REFERENCES = SCRIPT.parent.parent / "references"
MONEY = re.compile(r"\b(?:paid|cost|costs|price|bill|money|budget)\b|USD|\$\d", re.IGNORECASE)


class JobRuleTests(unittest.TestCase):
    def test_the_run_time_alone_decides_who_checks_a_job(self):
        for line in ("Up to 4 hours: start it without asking and without a review.",
                     "More than 4 and up to 24 hours: get a double check, then start it without asking.",
                     "More than 24 hours: get a double check, then ask the user once and show its result."):
            self.assertIn(line, JOB_RULE.splitlines())

    def test_a_repair_a_capacity_check_and_an_install_are_no_retry_and_need_no_yes(self):
        lines = JOB_RULE.splitlines()
        self.assertIn("A retry starts the same work again after it started and failed, with nothing changed.", lines)
        self.assertIn("A repaired run, a debug run, a capacity check or a software install is no retry and needs no yes "
                      "of its own.", lines)
        self.assertIn("This includes an install into a shared environment or with admin rights.", lines)
        self.assertIn("A yes to a job of more than 24 hours also covers repaired runs of the same work, but no retry.",
                      lines)

    def test_duplicates_unclear_jobs_and_new_experiments_keep_their_checks(self):
        for term in ("check capacity and look for a duplicate", "When it is unclear whether a job started or ended, "
                     "find out before you start it again", "such as another model or other data, is new work",
                     "permits no live writes, publishing, shared data changes, copies of study data, settings changes, "
                     "plugin installs, merges or deletions"):
            self.assertIn(term, JOB_RULE)

    def test_busy_nodes_and_a_long_wait_do_not_block_or_cancel_a_queued_job(self):
        self.assertNotIn("When the target is busy", JOB_RULE)
        for term in ("free resources before direct use", "submit even when all suitable nodes are busy",
                     "confirm the reservation before starting", "--review JOB=MIN", "Delay alone",
                     "job never started", "only while pending", "confirm withdrawal"):
            self.assertIn(term, JOB_RULE)

    def test_a_remote_job_still_needs_the_job_submit_skill(self):
        self.assertIn("For remote jobs, use the job-submit skill of dev-skills when available. Recheck the project "
                      "system list, account and site access before each start or submission.", JOB_RULE.splitlines())
        self.assertTrue((SCRIPT.parents[1] / "skills" / "job-submit" / "SKILL.md").is_file())

    def test_the_owner_watches_a_job_with_the_shared_script_and_reports_once(self):
        lines = JOB_RULE.splitlines()
        self.assertTrue(SCRIPT.with_name("job_watch.py").is_file())
        for line in ("You are the job owner of each job that you start, or that the lead gives you, until the job ends. "
                     "Only its job owner watches a job.",
                     "A task with an open job is not finished.",
                     "Send no message that a job was accepted, started or finished, neither to the lead nor to another "
                     "worker.",
                     f"Watch your open jobs with python3 {shlex.quote(str(SCRIPT.with_name('job_watch.py')))} for "
                     "Slurm, PBS and processes on a host without a scheduler. Read its --help first.",
                     "In Antigravity, do the same without the timeout.",
                     "In Codex, run it as one blocking wait in your turn, and do not end your turn while a job is open.",
                     "When it ends, handle each event, then run the same command again while a job is open, also after a "
                     "restart of T3 Code or a turn that stopped on a provider error.",
                     "Report once, when the task is done."):
            self.assertIn(line, lines)
        # The limit of a Claude Code background command, in the rule and in the help of the script.
        help_text = subprocess.run([sys.executable, str(SCRIPT.with_name("job_watch.py")), "--help"],
                                   capture_output=True, text=True, check=True).stdout
        for text in (JOB_RULE, help_text):
            for wait in ("yield_time_ms", "3600000", "300000 until", "write_stdin"):  # One Codex tool call, #1213.
                self.assertIn(wait, " ".join(text.split()))
            self.assertIn("7200000 ms", text)
            self.assertIn("t3_background_wait", text)

    def test_automode_names_the_same_rule_and_no_lead_text_names_money(self):
        rules = (REFERENCES / "matt-automode-rules.md").read_text(encoding="utf-8")
        self.assertIn("`<plugin-root>/references/compute-jobs.md`", rules)
        approvals = rules.split("\n## When work changes or waits\n")[1].split("\n## ")[0]
        for text in (JOB_RULE, (REFERENCES / "t3-project-lead-steps.md").read_text(encoding="utf-8"), approvals):
            self.assertIsNone(MONEY.search(text))


class RoutineTests(LeadStateTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.tmp / ".config/cc-toolkit/t3-project-lead"
        self.ok("init", "routine")
        self.ok("outcome", "Validate the dataset.")
        self.ok("task", "add", "check-x", "Check x")

    def set_limits(self, **changes):
        return self.ok("routine", "set", json.dumps({**ALLOWANCE, **changes}), "--lead", LEAD, "--quote", QUOTE)

    def test_a_project_without_a_file_gets_the_job_rule_and_no_limits(self):
        self.config.mkdir(parents=True)
        (self.config / "routine.json").write_text(json.dumps(ALLOWANCE))
        show = self.ok("routine", "show")
        self.assertIn(JOB_RULE, show)
        self.assertIn("This project has no job limits.", show)
        self.assertIn(show, self.ok("dispatch"))
        self.assertFalse((self.config / "projects").exists())

    def test_the_lead_reads_the_limits_for_a_brief_and_the_dashboard_shows_them(self):
        self.set_limits()
        show = self.ok("routine", "show")
        self.assertIn(JOB_RULE, show)
        self.assertIn(ALLOWANCE_LINE, show.splitlines())
        self.assertIn(show, self.ok("dispatch"))
        self.ok("report")
        for file in ("dashboard.md", "history.md"):
            self.assertIn(ALLOWANCE_LINE, (self.folder() / file).read_text())

    def test_only_the_owner_sets_the_limits_with_a_quote_and_sees_each_raise(self):
        self.set_limits()
        path, = self.config.glob("projects/*/routine.json")
        before = path.read_bytes()
        policy = json.loads(before)
        self.assertEqual(policy["project"], str(self.repo))
        self.assertEqual(policy["set"], {"by": LEAD, "at": self.events()[-1]["time"], "quote": QUOTE})
        self.assertEqual(self.events()[-1]["command"], "routine set")
        self.assertEqual(self.events()[-1]["allowance"], policy)
        command = ("routine", "set", json.dumps(ALLOWANCE), "--lead", LEAD)
        self.refused(*command, "--quote", QUOTE, thread=OTHER, reason="owner")
        self.refused(*command, "--quote", " ", reason="quote")
        self.assertIn("--quote", self.run_lead(*command).stderr)
        self.assertIn("only once", self.run_lead(*command, "--quote", "no", "--quote", "yes").stderr)
        self.refused(*command[:-1], WORKER.format(2), "--quote", QUOTE, reason="owner")
        self.assertEqual(path.read_bytes(), before)
        raised = self.set_limits(perLaunch={"cpuCores": 16}, concurrent=2)
        for change in ("cpuCores 8 -> 16", "concurrent 1 -> 2"):
            self.assertIn(f"Raised {change}", raised)
        self.assertNotIn("storageGB", raised)

    def test_ambiguous_or_retired_limits_are_refused_and_change_nothing(self):
        self.set_limits()
        path, = self.config.glob("projects/*/routine.json")
        before = path.read_bytes()
        good = json.dumps(ALLOWANCE)
        for raw, reason in ((good.replace("8", "-8"), "cpuCores"), (good.replace("8", "true"), "cpuCores"),
                            (good.replace("8", "NaN"), "cpuCores"),
                            (good.replace("8", "8.0000000000000001"), "exactly"),
                            (good.replace('"cpuCores": 8', '"cpuCores": 16, "cpuCores": 8'), "duplicate"),
                            (good.replace("cpuCores", "paidUSD"), "unknown"),
                            (json.dumps({**ALLOWANCE, "retries": 2}), "unknown"),
                            (json.dumps({**ALLOWANCE, "concurrent": -1}), "concurrent")):
            with self.subTest(raw=raw):
                self.refused("routine", "set", raw, "--lead", LEAD, "--quote", QUOTE, reason=reason)
        self.assertEqual(path.read_bytes(), before)

    def test_an_allowance_and_a_ledger_from_before_the_job_rule_stay_readable_and_unchanged(self):
        self.set_limits()
        path, = self.config.glob("projects/*/routine.json")
        data = json.loads(path.read_text())
        data.update(kinds=["validation"], retries=1)
        data["perLaunch"].update(wallMinutes=1440, paidUSD=0)
        path.write_text(json.dumps(data))
        ledger = path.with_name("routine-ledger.jsonl")
        ledger.write_text('{"project": "old", "entries": 1}\n{"id": "a"}\n')
        state_file = self.folder() / "state.json"
        state = json.loads(state_file.read_text())
        state["tasks"][0].update(routine="a", routine_used=["x"])
        state_file.write_text(json.dumps(state))
        show = self.ok("routine", "show")
        self.assertIn(ALLOWANCE_LINE, show.splitlines())
        self.assertIsNone(MONEY.search(show))
        self.ok("task", "start", "check-x", *worker_args("x"))
        self.ok("task", "verified", "check-x", "--no-pr", "--decisions", "0", "--result", "Passed")
        self.assertEqual(ledger.read_text(), '{"project": "old", "entries": 1}\n{"id": "a"}\n')

    def test_an_unreadable_file_warns_once_and_only_longer_jobs_wait(self):
        self.set_limits()
        path, = self.config.glob("projects/*/routine.json")
        data = json.loads(path.read_text())
        for raw in ("{", json.dumps({**data, "perLaunch": {"gpus": -1}}),
                    json.dumps({**data, "targets": {"slurm-cpu": {"outsideSandbox": True}}}),
                    json.dumps({**data, "project": "/other"})):
            with self.subTest(raw=raw):
                path.write_text(raw)
                for command in ("start", "dispatch", "report"):
                    errors = [line for line in self.ok(command).splitlines() if line.startswith("Routine allowance:")]
                    self.assertEqual(len(errors), 1, command)
                    self.assertIn(str(path), errors[0])
                    self.assertIn("a worker asks before each job of more than 4 hours", errors[0])
                self.assertNotIn("This project has no job limits.", self.ok("routine", "show"))

    def test_a_folder_that_cannot_be_read_is_an_error_and_not_a_project_without_limits(self):
        self.set_limits()
        folder = next(self.config.glob("projects/*/routine.json")).parent
        folder.chmod(0)
        try:
            if os.access(folder, os.R_OK):  # The superuser can read each folder.
                self.skipTest("this user can read each folder")
            self.assertIn("Permission denied", self.ok("routine", "show"))
        finally:
            folder.chmod(0o755)

    def test_no_command_reserves_or_counts_a_job(self):
        for action in ("grant", "use"):
            with self.subTest(action=action):
                self.assertIn("invalid choice", self.run_lead("routine", action, "check-x").stderr)
