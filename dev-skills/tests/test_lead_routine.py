"""Project allowances, reservations and reports through the lead CLI."""
import json
import os
import subprocess
import sys
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, OTHER, OWNER, SCRIPT, WORKER, worker_args

LEAD = f"t3-thread://v2/env/{OWNER}"
QUOTE = "Allow eight cores per validation."
ALLOWANCE = {
    "kinds": ["validation"],
    "targets": {"slurm-cpu": {"how": "sbatch -p cpu"}},
    "perLaunch": {"wallMinutes": 60, "cpuCores": 8, "storageGB": 0.5},
    "retries": 2,
    "concurrent": 1,
}


class RoutineTests(LeadStateTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.tmp / ".config/cc-toolkit/t3-project-lead"
        self.ok("init", "routine")
        self.ok("outcome", "Validate the dataset.")
        self.ok("task", "add", "check-x", "Check x")

    def set_allowance(self, **changes):
        return self.ok("routine", "set", json.dumps({**ALLOWANCE, **changes}),
                       "--lead", LEAD, "--quote", QUOTE)

    def test_no_default_even_when_a_user_file_exists(self):
        self.config.mkdir(parents=True)
        (self.config / "routine.json").write_text(json.dumps(ALLOWANCE))
        show = self.ok("routine", "show")
        self.assertIn(f"No routine allowance at {self.config}/projects/repo-", show)
        self.assertIn(show, self.ok("dispatch"))
        self.assertFalse((self.config / "projects").exists())

    def test_the_lead_reads_when_to_offer_an_allowance_and_the_dashboard_does_not_show_it(self):
        for allowance in (False, True):
            with self.subTest(allowance=allowance):
                if allowance:
                    self.set_allowance()
                show = self.ok("routine", "show")
                for term in ("Offer rule", "the user's own messages", "approval relay",
                             "A request for an outcome names no launch", "In each other or unclear case",
                             "below 'Item <N>: routine allowance'", "this launch only",
                             "retries", "storageGB", "every target", "no second offer while one waits",
                             "decision add", "send a running worker",
                             # A repeated relay of one message would renew runs that another worker used.
                             "nothing in the launch has changed since, and runs are left", "Name the runs left",
                             # A repair needs a new grant, not a question.
                             "no grant of the task had these inputs: do not ask", "with a new key",
                             "When the yes has a condition"):
                    self.assertIn(term, show)
                self.assertIn(show, self.ok("dispatch"))
                self.ok("report")
                for file in ("dashboard.md", "history.md"):
                    self.assertNotIn("Offer rule", (self.folder() / file).read_text())

    def test_only_the_owner_sets_the_allowance_with_a_quote_and_sees_each_raise(self):
        self.set_allowance()
        path, = self.config.glob("projects/*/routine.json")
        before = path.read_bytes()
        policy = json.loads(before)
        self.assertEqual(policy["project"], str(self.repo))
        self.assertEqual(policy["set"]["by"], LEAD)
        self.assertEqual(policy["set"]["quote"], QUOTE)
        self.assertEqual(self.events()[-1]["allowance"], policy)
        self.assertEqual(policy["set"]["at"], self.events()[-1]["time"])
        command = ("routine", "set", json.dumps(ALLOWANCE), "--lead", LEAD)
        self.refused(*command, "--quote", QUOTE, thread=OTHER, reason="owner")
        self.refused(*command, "--quote", " ", reason="quote")
        self.assertIn("--quote", self.run_lead(*command).stderr)
        self.refused(*command[:-1], WORKER.format(2), "--quote", QUOTE, reason="owner")
        self.assertEqual(path.read_bytes(), before)
        raised = self.set_allowance(perLaunch={"cpuCores": 16, "paidUSD": 0.25}, retries=3, concurrent=2)
        for change in ("cpuCores 8 -> 16", "paidUSD 0 -> 0.25", "retries 2 -> 3", "concurrent 1 -> 2"):
            self.assertIn(change, raised)
        self.assertIn('"cpuCores": 16', self.ok("routine", "show"))

    def grant(self, *options, name="check-x", key="x", **kwargs):
        return self.ok("routine", "grant", name, "--target", "slurm-cpu", "--kind", "validation",
                       "--key", key, *options, **kwargs)

    def test_cpu_validation_reserves_one_place_and_gives_the_worker_the_terms(self):
        self.set_allowance()
        grant = self.grant()
        for term in ("Routine grant", "check-x", "validation", "slurm-cpu", "sbatch -p cpu", "3 launches",
                     "cpuCores", "8", "Routine notice:", "Routine use:", "capacity", "No grant covers live writes",
                     "publishing", "shared data changes", "deletions"):
            self.assertIn(term, grant)
        for show in (self.ok("dispatch"), self.ok("routine", "show")):
            self.assertIn("Open grants (reserved launches): 1/1", show)
            self.assertIn("check-x", show)
        self.ok("task", "start", "check-x", *worker_args("x"))
        self.assertIn("0 decisions for you · 0 new", self.ok("report"))
        self.assertNotIn("wait", [event["command"] for event in self.events()])

    def test_a_grant_covers_only_the_launch_files_and_counts_allocation_hours_as_unpaid(self):
        self.set_allowance()
        grant = self.grant()
        for term in ("this launch's own scripts, settings and synthetic test data", "new private folder",
                     "Overwrite nothing", "count the files as storage", "no live write",
                     "Copy no other data to the target, such as study data, without the user's yes",
                     "Paid means money", "Hours of a cluster allocation without a bill are not paid"):
            self.assertIn(term, grant)

    def test_project_reservations_span_worktrees_until_usage_is_recorded(self):
        self.set_allowance()
        self.grant()
        self.ok("task", "start", "check-x", *worker_args("x"))
        other = self.worktree("other")
        self.ok("init", "also", "--also", cwd=other, thread=OTHER)
        self.ok("outcome", "Validate both datasets.", cwd=other, thread=OTHER)
        self.ok("task", "add", "check-x", "Check second dataset", cwd=other, thread=OTHER)
        command = ("routine", "grant", "check-x", "--target", "slurm-cpu", "--kind", "validation", "--key")
        for key, reason in (("x", "already open for task check-x"), ("y", "concurrent 1")):
            result = self.run_lead(*command, key, cwd=other, thread=OTHER)
            self.assertEqual(result.returncode, 1)
            self.assertIn(reason, result.stderr)
        use = ("routine", "use", "check-x", "--launches", "2", "--cpu-core-hours", "1.5", "--gpu-hours", "0",
               "--storage-gb", "0.25", "--paid-usd", "0", "--outcome", "Passed on retry")
        self.assertEqual(self.run_lead(*use, cwd=other, thread=OTHER).returncode, 1)
        self.ok(*use)
        self.assertEqual(self.events()[-1]["command"], "routine use")
        self.assertIn("Open grants (reserved launches): 0/1", self.ok("routine", "show"))
        for file in ("dashboard.md", "history.md"):
            view = (self.folder() / file).read_text().split("## Routine")[1]
            for term in ("check-x", WORKER.format("x"), "Passed on retry", "1.5", "0.25", "2/3", "slurm-cpu"):
                self.assertIn(term, view)
        self.assertIn("Routine grant", self.ok(*command, "y", cwd=other, thread=OTHER))
        self.assertIn("Open grants (reserved launches): 1/1", self.ok("routine", "show"))

    def test_unreported_grants_close_only_after_the_whole_change_passes(self):
        self.set_allowance(concurrent=2)
        self.grant()
        self.ok("task", "start", "check-x", *worker_args("x"))
        self.ok("task", "add", "y", "Check y")
        self.grant("--launches", "1", name="y", key="y")
        verify = ("task", "verified", "check-x", "--no-pr", "--decisions", "0", "--result", "Passed")
        self.refused(*verify[:3], "y", *verify[3:], "--result", "Not started", reason="planned")
        self.assertIn("Open grants (reserved launches): 2/2", self.ok("routine", "show"))
        self.assertIn("full grant charged", self.ok(*verify))
        self.assertIn("Open grants (reserved launches): 1/2", self.ok("routine", "show"))
        self.assertIn("full grant charged", self.ok("task", "cancel", "y"))
        self.assertIn("Open grants (reserved launches): 0/2", self.ok("routine", "show"))
        view = (self.folder() / "history.md").read_text()
        for value in ("launches 3/3", "launches 1/1"):
            self.assertIn(value, view)
        self.assertEqual(view.count("full grant charged"), 2)

    def test_bad_allowance_warns_once_without_stopping_the_lead_or_falling_back(self):
        self.set_allowance()
        path, = self.config.glob("projects/*/routine.json")
        data = json.loads(path.read_text())
        (self.config / "routine.json").write_text(json.dumps(data))
        for raw in ("{", json.dumps({**data, "perLaunch": {"gpus": -1}}),
                    json.dumps({**data, "targets": {"slurm-cpu": {"outsideSandbox": True}}}),
                    json.dumps({**data, "project": "/other"})):
            with self.subTest(raw=raw):
                path.write_text(raw)
                for command in ("start", "dispatch", "report"):
                    lines = self.ok(command).splitlines()
                    errors = [line for line in lines if line.startswith("Routine allowance:")]
                    self.assertEqual(len(errors), 1, command)
                    self.assertIn(str(path), errors[0])
                    self.assertIn("work as without an allowance", errors[0])
                show = self.ok("routine", "show")
                self.assertIn("Make no allowance offer", show)
                self.assertNotIn("Offer rule", show)
                self.refused("routine", "grant", "check-x", "--target", "slurm-cpu", "--key", "x",
                             "--kind", "validation", reason=str(path))

    def test_invalid_ledger_cannot_free_a_reservation_or_issue_another(self):
        self.set_allowance(concurrent=2)
        self.grant()
        self.ok("task", "add", "y", "Check y")
        path, = self.config.glob("projects/*/routine-ledger.jsonl")
        original = path.read_bytes()
        for data in (b"", original.splitlines(keepends=True)[0], b"{", b"{}\n", original * 2, b'{"usage": "full"}\n', None):
            with self.subTest(data=data):
                if data is None:
                    path.unlink()
                    path.mkdir()
                else:
                    path.write_bytes(data)
                self.refused("routine", "grant", "y", "--key", "y", "--target", "slurm-cpu",
                             "--kind", "validation", reason=str(path))
                self.refused("routine", "use", "check-x", "--outcome", "Passed", reason=str(path))
                self.refused("task", "cancel", "check-x", reason=str(path))
                self.assertIn(str(path), self.ok("dispatch"))
                self.assertIn("0 decisions for you", self.ok("report"))

    def test_use_without_an_allowance_names_the_missing_allowance_but_a_lost_ledger_stays_an_error(self):
        use = ("routine", "use", "check-x", "--outcome", "Passed")
        self.refused(*use, reason="No routine allowance at")
        # Provider tiers use the same project folder.
        key_folder = self.config / "projects" / self.ok("routine", "show").split("/projects/")[1].split("/")[0]
        key_folder.mkdir(parents=True)
        self.refused(*use, reason="No routine allowance at")
        self.set_allowance()
        key_folder.chmod(0)
        try:
            if not os.access(key_folder, os.R_OK):  # The superuser can read each folder.
                self.refused(*use, reason="Permission denied")
        finally:
            key_folder.chmod(0o755)
        self.grant()
        for file in ("routine-ledger.jsonl", "routine.json"):
            (key_folder / file).unlink()
            for command in (use, ("task", "cancel", "check-x")):
                self.assertNotIn("No routine allowance", self.run_lead(*command).stderr)
                self.refused(*command, reason="routine-ledger.jsonl")

    def test_overruns_or_ambiguous_requests_never_reserve_anything(self):
        command = ("routine", "grant", "check-x", "--key", "x", "--target", "slurm-cpu", "--kind", "validation")
        self.refused(*command, reason="No routine allowance")
        self.set_allowance()
        path, = self.config.glob("projects/*/routine-ledger.jsonl")
        before = path.read_bytes()
        self.refused(*command[:-1], "research", reason="research")
        self.refused(*command[:6], "cloud", "--kind", "validation", reason="cloud")
        self.refused(*command, "--launches", "4", reason="retries 2")
        self.refused(*command, "--launches", "0", reason="launches")
        for raw, reason in (('{"cpuCores":16}', "cpuCores 8"), ('{"storageGB":0.6}', "storageGB 0.5"),
                            ('{"wallMinutes":61}', "wallMinutes 60"), ('{"gpus":1}', "gpus 0"),
                            ('{"paidUSD":0.01}', "paidUSD 0"), ('{"gpus":false}', "gpus"),
                            ('{"cpuCores":16,"cpuCores":8}', "duplicate"), ('{"cpuCores":NaN}', "cpuCores"),
                            ('{"cpuCores":8.0000000000000001}', "exactly"), ('{"gpu":1}', "unknown")):
            with self.subTest(raw=raw):
                self.refused(*command, "--amounts", raw, reason=reason)
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("Open grants (reserved launches): 0/1", self.ok("routine", "show"))

    def test_concurrent_leads_cannot_both_reserve_the_last_place(self):
        self.set_allowance()
        other = self.worktree("parallel")
        self.ok("init", "other", "--also", cwd=other, thread=OTHER)
        self.ok("outcome", "Validate y", cwd=other, thread=OTHER)
        self.ok("task", "add", "y", "Check y", cwd=other, thread=OTHER)
        runs = [subprocess.Popen([sys.executable, str(SCRIPT), "routine", "grant", name, "--target", "slurm-cpu",
                                  "--key", name, "--kind", "validation"], cwd=tree, text=True,
                                 env=dict(self.env, T3CODE_THREAD_ID=owner),
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for tree, owner, name in ((self.repo, OWNER, "check-x"), (other, OTHER, "y"))]
        outputs = [run.communicate(timeout=15) for run in runs]
        self.assertCountEqual([run.returncode for run in runs], [0, 1], outputs)
        self.assertIn("concurrent 1", "".join(err for _, err in outputs))
        self.assertIn("Open grants (reserved launches): 1/1", self.ok("routine", "show"))

    def test_a_paid_grant_uses_per_launch_amounts_and_a_retry_overrun_waits_once(self):
        self.set_allowance(perLaunch={"cpuCores": 8, "wallMinutes": 60, "paidUSD": 0.25})
        terms = self.grant("--amounts", '{"cpuCores": 2, "wallMinutes": 30, "paidUSD": 0.15}')
        self.assertIn('"paidUSD": 0.15', terms)
        self.assertIn("3 launches", terms)
        self.assertIn("Retry only after failure with the same inputs", terms)
        self.ok("task", "start", "check-x", *worker_args("x"))
        self.ok("routine", "use", "check-x", "--launches", "3", "--cpu-core-hours", "3",
                "--gpu-hours", "0", "--storage-gb", "0", "--paid-usd", "0.45", "--outcome", "All failed")
        self.ok("wait", "--task", "check-x", "--decisions", "1")
        self.assertIn("1 decision for you · 1 new", self.ok("report"))
        self.refused("routine", "grant", "check-x", "--target", "slurm-cpu", "--kind", "validation",
                     "--key", "x", reason="already used")
        self.ok("task", "add", "next", "Validate new inputs")
        self.assertIn('"paidUSD": 0.25', self.grant(name="next", key="new"))

    def test_receipts_remain_visible_if_the_allowance_later_breaks(self):
        self.set_allowance()
        self.grant()
        self.ok("task", "start", "check-x", *worker_args("x"))
        path, = self.config.glob("projects/*/routine.json")
        path.write_text("invalid")
        for command in (("routine", "show"), ("dispatch",)):
            self.assertIn("check-x", self.ok(*command).split("Routine allowance:")[-1])
        self.ok("routine", "use", "check-x", "--outcome", "Worker interrupted")
        self.assertIn("Worker interrupted", (self.folder() / "history.md").read_text())
        self.assertIn("full grant charged", (self.folder() / "dashboard.md").read_text())

    def test_repeated_options_do_not_replace_terms_or_usage(self):
        self.set_allowance()
        grant = ("routine", "grant", "check-x", "--target", "slurm-cpu", "--kind", "validation", "--key", "x")
        for command in (("routine", "set", json.dumps(ALLOWANCE), "--lead", LEAD, "--quote", "no", "--quote", "yes"),
                        (*grant, "--amounts", '{"cpuCores":16}', "--amounts", '{"cpuCores":8}'),
                        (*grant, "--launches", "4", "--launches", "3"), (*grant, "--key=y")):
            with self.subTest(command=command):
                self.assertIn("only once", self.run_lead(*command).stderr)
        self.grant()
        use = self.run_lead("routine", "use", "check-x", "--launches", "3", "--launches", "0",
                            "--cpu-core-hours", "0", "--gpu-hours", "0", "--storage-gb", "0",
                            "--paid-usd", "0", "--outcome", "unknown")
        self.assertIn("only once", use.stderr)
        self.assertIn("1/1", self.ok("routine", "show"))

    def test_a_failed_state_write_leaves_the_ledger_ready_for_retry(self):
        self.set_allowance()
        replace = os.replace
        state_file = self.folder() / "state.json"

        def fail_state_write(source, dest):
            if str(dest) == str(state_file):
                raise OSError("cannot replace state")
            return replace(source, dest)

        grant = ("routine", "grant", "check-x", "--target", "slurm-cpu", "--kind", "validation", "--key", "x")
        verify = ("task", "verified", "check-x", "--no-pr", "--decisions", "0", "--result", "Passed")
        for command, expected in ((grant, "0/1"), (verify, "1/1")):
            with mock.patch("os.replace", side_effect=fail_state_write):
                self.refused(*command, reason="cannot replace state")
            self.assertIn(expected, self.ok("routine", "show"))
            self.ok(*command)
            if command == grant:
                self.ok("task", "start", "check-x", *worker_args("x"))
        self.assertIn("0/1", self.ok("routine", "show"))
