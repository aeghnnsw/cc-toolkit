"""Check decision evidence through the lead commands."""

from t3_project_lead_support import LeadStateTestCase, worker_args


class DecisionEvidenceTests(LeadStateTestCase):
    def audit(self):
        self.ok("init", "demo")
        tree = self.worktree("worker")
        self.ok("task", "add", "audit", "Audit the limits")
        self.ok("task", "start", "audit", *worker_args("audit", str(tree)))
        self.ok("wait", "Raise the limit?")
        (tree / ".scratch").mkdir()
        report = tree / ".scratch" / "limits.md"
        report.write_bytes(b"first report")
        return report

    def test_one_copy_blocks_release_even_for_a_decision_outside_the_worker_thread(self):
        self.audit()
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        verified = self.ok("task", "verified", "audit", "--result", "Passed.", "--no-pr", "--decisions", "0")
        self.assertNotIn("Unpin", verified)
        for message in (verified, self.ok("start"), self.ok("show")):
            self.assertIn("task preserve audit", message)
            self.assertNotIn("Unpin and settle", message)
        self.refused("task", "settled", "audit", reason="item 1")
        self.refused("wait", "--settles", "audit", reason="item 1")
        self.ok("done", "1")
        self.assertIn("Unpin and settle the worker of audit", self.ok("show"))

    def test_preserve_copies_only_declared_files_and_rechecks_the_bytes(self):
        report = self.audit()
        report.with_name("scratch.log").write_bytes(b"discard")
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        self.ok("task", "verified", "audit", "--result", "Passed.", "--no-pr", "--decisions", "0")
        output = self.ok("task", "preserve", "audit")
        saved, = self.folder().glob("evidence-*")
        self.assertEqual(saved.read_bytes(), b"first report")
        self.assertIn(str(saved), output)
        for name in ("dashboard.md", "history.md"):
            self.assertIn(f"[limits.md]({saved})", (self.folder() / name).read_text())
        self.assertIn(str(saved), self.ok("show"))
        self.assertIn("Unpin and settle the worker of audit", self.ok("start"))
        report.write_bytes(b"final report")
        self.refused("task", "settled", "audit", reason="task preserve audit")
        self.ok("task", "preserve", "audit")
        report.unlink()
        self.ok("task", "settled", "audit")
        self.assertIn("Raise the limit?", self.ok("waiting"))
        self.assertIn(b"final report", [file.read_bytes() for file in self.folder().glob("evidence-*")])

    def test_replacement_cancel_and_manual_settlement_keep_the_report(self):
        report = self.audit()
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        self.refused("task", "worker", "audit", *worker_args("next"), reason="task preserve audit")
        cancelled = self.ok("task", "cancel", "audit", "--jobs", "none")
        self.assertNotIn("Unpin", cancelled)
        self.assertIn("task preserve audit", cancelled)
        self.ok("task", "preserve", "audit")
        self.ok("wait", "--settles", "audit")
        saved, = self.folder().glob("evidence-*")
        saved.unlink()
        saved.symlink_to(report)
        self.refused("done", "2", reason="task preserve audit")
        self.ok("task", "preserve", "audit")
        self.ok("done", "2")
        self.assertEqual(self.task("audit")["state"], "settled")

    def test_finishing_a_worker_wait_does_not_release_another_items_evidence(self):
        self.audit()
        self.ok("task", "verified", "audit", "--result", "Passed.", "--no-pr", "--decisions", "1")
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        output = self.ok("done", "2")
        self.assertNotIn("unpin its worker", output)
        self.assertIn("task preserve audit", output)
        self.refused("task", "settled", "audit", reason="item 1")

    def test_an_ordinary_scratch_file_needs_no_copy(self):
        self.audit()
        output = self.ok("task", "verified", "audit", "--result", "Passed.", "--no-pr", "--decisions", "0")
        self.assertIn("Unpin its worker", output)
        self.ok("task", "settled", "audit")
        self.assertEqual(list(self.folder().glob("evidence-*")), [])

    def test_a_missing_file_or_link_outside_the_worker_cannot_count_as_preserved(self):
        report = self.audit()
        self.refused("task", "evidence", "audit", "1", "../report", reason="relative file")
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        report.unlink()
        self.refused("task", "preserve", "audit", reason="Keep the worker pinned")
        report.symlink_to(self.folder() / "state.json")
        self.refused("task", "preserve", "audit", reason="Keep the worker pinned")
        self.assertEqual(list(self.folder().glob("evidence-*")), [])
        self.assertIn("task preserve audit", self.ok("show"))

    def test_lead_checks_before_the_host_can_remove_the_worktree(self):
        start = " ".join(self.ok("start").split())
        self.assertIn("protect decision evidence", start)
        plan = " ".join(self.ok("plan").split())
        self.assertIn("task evidence <name> <item> <path>...", plan)
        self.assertIn("task preserve <name>", plan)
        self.assertIn("disposable scratch", plan)
        self.assertIn("task preserve", self.ok("closeout"))

    def test_saving_two_reports_does_not_end_the_workers_own_wait(self):
        report = self.audit()
        report.with_name("other.md").write_bytes(b"second report")
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md", ".scratch/other.md")
        verified = self.ok("task", "verified", "audit", "--result", "Passed.", "--no-pr", "--decisions", "1")
        self.assertIn("task preserve audit", verified)
        self.ok("task", "preserve", "audit")
        self.assertCountEqual([file.read_bytes() for file in self.folder().glob("evidence-*")],
                              [b"first report", b"second report"])
        self.refused("task", "settled", "audit", reason="item 2 of audit waits on the user")
        self.assertIn("unpin its worker", self.ok("done", "2"))

    def test_a_changed_report_suspends_even_an_unchanged_request_to_settle(self):
        report = self.audit()
        self.ok("task", "evidence", "audit", "1", ".scratch/limits.md")
        self.ok("task", "cancel", "audit", "--jobs", "none")
        self.ok("task", "preserve", "audit")
        self.ok("wait", "--settles", "audit")
        self.ok("report", "--record")
        report.write_bytes(b"amended report")
        for command in ("waiting", "show", "report"):
            output = self.ok(command)
            if command == "report":
                self.assertIn("1 new · [Dashboard]", output)
                output = (self.folder() / "dashboard.md").read_text()
            self.assertNotIn("Settle the worker thread", output)
            self.assertIn("Keep the worker pinned", output)
        self.ok("report", "--record")
        self.ok("task", "preserve", "audit")
        self.assertIn("Settle the worker thread", (self.folder() / "dashboard.md").read_text())
