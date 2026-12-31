"""Run the priority command with offline scheduler evidence."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import job_submit


class Priority(unittest.TestCase):
    def setUp(self):
        self.snapshot = {
            "checked_at": datetime.now(timezone.utc).isoformat(), "mode": "actual", "job_id": "123",
            "system": "ascend", "queue": "gpu", "account": "example",
            "request": {"nodes": 1, "walltime": 3600, "gpus": 1},
            "fields": {
                "priority_type": "priority/multifactor", "site": 10, "nice": 2,
                "weighted": {"age": 100, "assoc": 25000000, "fairshare": 0,
                             "jobsize": 3, "partition": 4, "qos": 5, "tres/gpu": 7},
            },
        }

    def priority(self):
        parser = job_submit.parser()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text(json.dumps(self.snapshot))
            args = parser.parse_args(["priority", "--snapshot", str(path)])
            return args.run(args)

    def test_ascend_pending_job_uses_weighted_components_once(self):
        report = self.priority()
        self.assertEqual(report["score"], 25000127)
        self.assertEqual(report["components"]["nice"], -2)
        self.assertNotIn("account", report)
        for key in self.snapshot.keys() - {"fields", "account"}:
            self.assertEqual(report[key], self.snapshot[key])

    def test_cardinal_estimate_weights_normalized_factors_including_resources(self):
        self.snapshot.update(mode="estimate", system="cardinal")
        del self.snapshot["job_id"]
        fields = self.snapshot["fields"]
        fields["weights"] = fields.pop("weighted")
        fields["normalized"] = {"age": 0.25, "assoc": 0, "fairshare": 1,
                                "jobsize": 1, "partition": 0.5, "qos": 0, "tres/gpu": 1}
        report = self.priority()
        self.assertEqual(report["mode"], "estimate")
        self.assertEqual(report["score"], 45)

    def test_unverified_scope_or_stale_evidence_has_no_score(self):
        original = self.snapshot
        now = datetime.now(timezone.utc)
        for change in ({"system": "exx01"}, {"account": None}, {"queue": ""},
                       {"request": {"nodes": 0.5, "walltime": 600}}, {"account": "unknown"},
                       {"request": {}}, {"mode": "plan"}, {"job_id": None},
                       {"checked_at": None}, {"checked_at": now.replace(tzinfo=None).isoformat()},
                       {"checked_at": (now - timedelta(seconds=301)).isoformat()},
                       {"checked_at": (now + timedelta(seconds=60)).isoformat()}):
            with self.subTest(change=change):
                self.snapshot = {**original, **change}
                report = self.priority()
                self.assertEqual(report["score"], "unknown")
                self.assertTrue(report["reason"])

    def test_missing_or_unsupported_slurm_fields_are_unknown(self):
        fields = self.snapshot["fields"]
        terms = fields["weighted"]
        normalized = dict.fromkeys(terms, 0)
        for change in ({"priority_type": "priority/basic"}, {"site": True},
                       {"weighted": {"age": 1}}, {"weighted": {**terms, "bonus": 30}},
                       {"weighted": None}, {"nice": "missing"},
                       {"weighted": terms, "normalized": normalized},
                       {"weights": terms, "normalized": {**normalized, "age": 2}},
                       {"weights": terms, "normalized": {"age": 0}}):
            with self.subTest(change=change):
                self.snapshot["fields"] = {**fields, **change}
                if "weights" in change:
                    del self.snapshot["fields"]["weighted"]
                self.assertEqual(self.priority()["score"], "unknown")

    def polaris(self):
        self.snapshot.update(system="polaris", queue="prod", request={"nodes": 14, "walltime": 7200})
        self.snapshot["fields"] = {
            "job_sort_formula": (
                "base_score + score_boost + (enable_wfp * wfp_factor * (eligible_time ** wfp_eligible_time_exp"
                " / min(max(walltime,21600.0),43200.0) ** wfp_req_walltime_exp * wfp_system_ratio_factor"
                " * project_priority * nodect / total_cpus)) + (enable_backfill * min(backfill_max,"
                " eligible_time / backfill_factor)) + (enable_fifo * eligible_time / fifo_factor)"
            ),
            "base_score": 1, "score_boost": 2, "eligible_time": 21600,
            "enable_wfp": 1, "wfp_factor": 100000, "wfp_eligible_time_exp": 2,
            "wfp_req_walltime_exp": 1, "wfp_system_ratio_factor": 1,
            "project_priority": 2, "total_cpus": 560,
            "enable_backfill": 1, "backfill_max": 50, "backfill_factor": 84600,
            "enable_fifo": 1, "fifo_factor": 1800,
        }
        return self.snapshot["fields"]

    def test_polaris_uses_observed_coefficients_and_walltime_bounds(self):
        fields = self.polaris()
        report = self.priority()
        self.assertAlmostEqual(report["score"], 108000015.25531915)
        self.snapshot["request"]["walltime"] = 86400
        fields.update(wfp_factor=50000, enable_backfill=0, enable_fifo=0)
        self.assertEqual(self.priority()["score"], 27000003)

    def test_polaris_rejects_changed_rule_or_missing_or_invalid_values(self):
        fields = self.polaris()
        for change in ({"job_sort_formula": "Priority"}, {"job_sort_formula": None},
                       {"wfp_factor": None}, {"eligible_time": -1}, {"enable_fifo": 2},
                       {"backfill_factor": 0}, {"total_cpus": -10},
                       {"wfp_eligible_time_exp": 200}):
            with self.subTest(change=change):
                self.snapshot["fields"] = {**fields, **change}
                self.assertEqual(self.priority()["score"], "unknown")

    def test_wrapped_pbs_formula_preserves_names_and_backfill_cap(self):
        fields = self.polaris()
        fields.update(eligible_time=5000000, enable_wfp=0, enable_fifo=0)
        fields["job_sort_formula"] = fields["job_sort_formula"].replace(" + ", "\n+")
        self.assertEqual(self.priority()["score"], 53)
        fields["job_sort_formula"] = fields["job_sort_formula"].replace("base_score", "base_ score")
        self.assertEqual(self.priority()["score"], "unknown")

    def test_conflicting_timestamps_cannot_give_a_score(self):
        parser = job_submit.parser()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "snapshot.json"
            path.write_text('{"checked_at":"2000-01-01T00:00:00Z",' + json.dumps(self.snapshot)[1:])
            args = parser.parse_args(["priority", "--snapshot", str(path)])
            self.assertEqual(args.run(args)["score"], "unknown")
