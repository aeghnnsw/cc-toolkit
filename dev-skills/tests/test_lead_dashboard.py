"""Check the generated lead files through the step commands."""
import json
import os
from pathlib import Path
from unittest import mock

from t3_project_lead_support import LeadStateTestCase, WORKER, words, worker_args


class DashboardTests(LeadStateTestCase):
    def test_changes_publish_full_items_and_report_only_links_the_dashboard(self):
        self.ok("init", "demo")
        dashboard = self.folder() / "dashboard.md"
        history = self.folder() / "history.md"
        self.assertTrue(dashboard.is_file() and history.is_file())
        self.ok("task", "add", "ship", "Ship the fix")
        self.ok("task", "start", "ship", *worker_args("ship"))
        self.ok("task", "pr", "ship", "42")
        self.ok("wait", "--task", "ship", "--decisions", "1", "--recommend", "Merge PR #42")
        self.ok("wait", "Approve release", "--answer-in", WORKER.format("other"))
        line = f"0 running · 1 blocked on you · 1 task · 2 decisions for you · 2 new · [Dashboard]({dashboard})"
        report = self.ok("report", "--record")
        self.assertEqual(report.splitlines()[-1], line)
        self.assertNotIn("Merge PR #42", report)
        self.assertNotIn(WORKER.format("ship"), report)
        self.assertEqual(self.ok("report").splitlines()[-1], line.replace("2 new", "0 new"))
        for path in (dashboard, history):
            view = path.read_text()
            for value in ("Ship the fix", "pr-open", "#42", "Recommended: Merge PR #42.",
                          WORKER.format("ship"), WORKER.format("other"), "Type in that thread (1)",
                          "1: [ship] 1 decision.", "2: In [worker thread]", "Approve release."):
                self.assertIn(value, view)
        self.assertIn(f"[History]({history})", dashboard.read_text())
        self.ok("done", "2")
        for path in (dashboard, history):
            self.assertNotIn("Approve release.", path.read_text())

    def test_start_and_report_repair_both_files_without_consuming_new_items(self):
        self.ok("init", "demo")
        self.ok("wait", "Sign off", "--recommend", "Ship")
        dashboard = self.folder() / "dashboard.md"
        history = self.folder() / "history.md"
        for command in ("start", "report", "report"):
            dashboard.write_bytes(b"stale")
            history.unlink()
            self.assertIn("1 decision for you · 1 new", self.ok(command))
            for path in (dashboard, history):
                self.assertIn("Recommended: Ship.", path.read_text())

    def test_failed_sync_pauses_changes_and_reporting_until_repair(self):
        self.ok("init", "demo")
        self.ok("wait", "Approve a release")
        history = self.folder() / "history.md"
        history.unlink()
        history.mkdir()
        for args in (("start",), ("report", "--record"), ("done", "1")):
            result = self.run_lead(*args)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Dashboard sync failed", result.stderr)
            self.assertIn("Pause", result.stderr)
            self.assertNotIn("Approve a release", result.stdout + result.stderr)
        history.rmdir()
        self.assertIn("1 decision for you · 1 new", self.ok("start"))
        self.assertIn("Approve a release", history.read_text())
        self.ok("done", "1")
        self.ok("finish")
        self.assertFalse(history.parent.exists())

    def test_an_empty_queue_keeps_the_dashboard_and_the_history(self):
        # Only the user asks for finish: a project goes on after its recorded tasks are settled (#1183).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Investigate")
        self.ok("task", "start", "a", *worker_args("a"))
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr", "--result", "Found a.")
        self.ok("task", "settled", "a")
        folder = self.folder()
        for command in ("start", "show", "report"):
            text = words(self.ok(command))
            self.assertNotIn("run t3_project_lead.py finish", text)
            self.assertNotIn("When a due line says to run finish", text)
        self.assertIn("Run finish only when the user asks you to delete the lead state.", words(self.ok("report")))
        self.ok("task", "add", "b", "Go on")
        self.assertIn("b is ready to start", self.ok("start"))
        self.assertEqual(self.folder(), folder)
        self.assertTrue((folder / "dashboard.md").is_file())
        self.assertIn("Found a.", (folder / "history.md").read_text())

    def test_latest_ten_use_verification_order_and_history_keeps_every_task(self):
        self.ok("init", "demo")
        names = [f"a{i}" for i in range(12)]
        for name in names:
            self.ok("task", "add", name, "Investigate")
            self.ok("task", "start", name, *worker_args(name))
            self.ok("decision", "add", f"Keep {name}.")
        results = [part for name in reversed(names) for part in ("--result", f"Found {name}.")]
        self.ok("task", "verified", *reversed(names), "--decisions", "0", "--no-pr", *results)
        self.ok("task", "settled", "a11", "a1")
        self.ok("task", "add", "skip", "Defer")
        self.ok("task", "cancel", "skip")
        self.ok("task", "settled", "skip")
        main = (self.folder() / "dashboard.md").read_text()
        history = (self.folder() / "history.md").read_text()
        self.assertEqual((main.count("Found "), main.count("Keep a")), (10, 10))
        self.assertLess(main.index("Found a0."), main.index("Found a1."))
        self.assertLess(main.index("Keep a11."), main.index("Keep a10."))
        self.assertNotIn("Found a11.", main)
        self.assertNotIn("Keep a0.", main)
        self.assertIn(WORKER.format("a1"), main)
        self.assertNotIn("skip", main)
        self.assertIn("Defer.", history)
        self.assertEqual((history.count("Found "), history.count("Keep a")), (12, 12))

    def test_legacy_state_recovers_verification_times_without_fabricating_results(self):
        self.ok("init", "demo")
        for name in ("earlier", "later"):
            self.ok("task", "add", name, f"Check {name}")
            self.ok("task", "start", name, *worker_args(name))
            self.ok("task", "verified", name, "--no-pr", "--decisions", "0", "--result", "Old result.")
        self.ok("task", "settled", "earlier")
        state = json.loads(self.state_text())
        for task in state["tasks"]:
            for key in ("verified_order", "verified_at", "result"):
                del task[key]
        (self.folder() / "state.json").write_text(json.dumps(state))
        events = self.folder() / "events.jsonl"
        backup = events.rename(events.with_suffix(".backup"))
        self.ok("start")
        backup.replace(events)
        self.ok("start")
        main = (self.folder() / "dashboard.md").read_text()
        self.assertEqual(main.count("Result not recorded."), 2)
        self.assertLess(main.index("later"), main.index("earlier"))
        verification = next(event for event in self.events() if event["command"] == "task verified")
        self.assertEqual(self.task("earlier")["verified_at"], verification["time"])
        self.assertLess(self.task("earlier")["verified_order"], self.task("later")["verified_order"])

    def test_write_failure_after_save_keeps_the_event_and_repairs_without_replaying(self):
        self.ok("init", "demo")
        dashboard = self.folder() / "dashboard.md"
        replace = os.replace

        def fail_dashboard(source, target):
            if str(target) == str(dashboard):
                raise OSError(28, "No space left on device")
            replace(source, target)

        with mock.patch("os.replace", side_effect=fail_dashboard):
            failure = self.run_lead("wait", "Check the new build")
        self.assertEqual(failure.returncode, 1)
        self.assertIn("Dashboard sync failed", failure.stderr)
        self.assertIn("state was saved", failure.stderr)
        self.assertNotIn("Check the new build", failure.stdout + failure.stderr)
        self.assertEqual(self.events()[-1]["command"], "wait")
        self.assertIn("1 decision for you · 1 new", self.ok("start"))
        self.assertEqual(dashboard.read_text().count("Check the new build"), 1)

    def test_refusal_does_not_save_legacy_migration(self):
        self.ok("init", "demo")
        self.merged_task("legacy", "17")
        state = json.loads(self.state_text())
        for key in ("verified_order", "verified_at", "result"):
            del state["tasks"][0][key]
        (self.folder() / "state.json").write_text(json.dumps(state))
        self.refused("task", "pause", "legacy", reason="legacy is verified")
        self.ok("decision", "add", "Keep the fix.")
        self.assertEqual(self.task("legacy")["verified_order"], 1)

    def test_a_failed_event_append_still_publishes_the_saved_change(self):
        self.ok("init", "demo")
        events = self.folder() / "events.jsonl"
        events.rename(events.with_suffix(".backup"))
        events.mkdir()
        failure = self.run_lead("wait", "Review docs")
        self.assertEqual(failure.returncode, 1)
        self.assertIn("state was saved", failure.stderr)
        self.assertIn("events.jsonl", failure.stderr)
        self.assertNotIn("Review docs", failure.stdout + failure.stderr)
        for name in ("dashboard.md", "history.md"):
            self.assertIn("Review docs", (self.folder() / name).read_text())

    def test_record_checks_files_before_marking_items_as_reported(self):
        self.ok("init", "demo")
        self.ok("wait", "Sign off")
        dashboard = self.folder() / "dashboard.md"
        read = Path.read_bytes
        reads = 0

        def deny_second_read(path):
            nonlocal reads
            if path == dashboard:
                reads += 1
                if reads > 1:
                    raise PermissionError("Cannot read dashboard")
            return read(path)

        with mock.patch.object(Path, "read_bytes", deny_second_read):
            result = self.run_lead("report", "--record")
        if result.returncode:
            self.assertIn("1 new · [Dashboard]", self.ok("report"))
        else:
            self.assertIn("1 new · [Dashboard]", result.stdout)
            self.assertIn("0 new · [Dashboard]", self.ok("report"))
