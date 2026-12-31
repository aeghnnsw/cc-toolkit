"""Read-only job reports against simulated site commands."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dev_skills_lib.job_probe import probe  # noqa: E402


class ProbeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bin = Path(directory.name)
        path = patch.dict(os.environ, PATH=str(self.bin))
        path.start()
        self.addCleanup(path.stop)
        for tool in ("bash", "awk", "head", "date"):
            (self.bin / tool).symlink_to("/bin/" + tool if tool in ("bash", "date") else "/usr/bin/" + tool)
        self.fake("id", "echo me")

    def fake(self, command, body):
        path = self.bin / command
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)

    def test_busy_slurm_queue_with_recent_starts_and_a_duplicate_elsewhere(self):
        self.fake("hostname", "echo login.cardinal.example")
        self.fake("sacctmgr", "echo 'cardinal|alpha|'")
        self.fake("squeue", """
case "$*" in
  *--me*) [[ "$*" != *"-p "* && "$*" == *"-a"* ]] || exit 1
          echo '91|fit-2'
          echo '92|fit' ;;
  *"-p gpu"*) echo 'PENDING|Resources'
              echo 'RUNNING|None' ;;
  *) exit 1 ;;
esac""")
        self.fake("sacct", "echo \"$(date -u +%Y-%m-%dT%H:%M:%S)|1|4|cpu=4,gres/gpu=1|RUNNING\"")
        self.fake("sinfo", "echo 'up|alloc|2|16/0/0/16|gpu:h100:4'")
        self.fake("sprio", """
case "$*" in
  -w*) echo 'JOBID AGE'; echo 'Weights 100' ;;
  *"-j 92"*) echo '92|alpha|gpu|81|1|0|80|0|0|0|0|0|gpu=0' ;;
esac""")
        report = probe("cardinal", "alpha", "gpu", "fit", job_id="92")
        self.assertEqual(report["duplicates"], ["92"])
        self.assertEqual(report["identity"], "match")
        self.assertEqual(report["access"], "allowed")
        self.assertEqual(report["activity"]["starts_last_hour"], 1)
        self.assertEqual(report["activity"]["pending_reasons"], {"Resources": 1})
        self.assertEqual(report["capacity"][0]["cpus"], "16/0/0/16")
        self.assertIn("100", report["priority"]["weights"])
        self.assertEqual(report["priority"]["job"]["age"], "80")
        self.assertNotIn("alpha", json.dumps(report))

    def test_polaris_reports_only_scheduling_fields_and_starts_in_the_chosen_queue(self):
        self.fake("hostname", "echo login.polaris.example")
        self.fake("sbank-list-allocations", "echo 'alpha 5000'")
        self.fake("qselect", """
case "$*" in
  "-u me -N fit") echo '97.pbs' ;;
  *"-q prod"*"s.ge."*) echo '96.pbs'; echo '95.pbs' ;;
  *) exit 1 ;;
esac""")
        self.fake("qstat", """
case "$*" in
  -Bf*) echo '{"Server":{"pbs":{"scheduling":true,"job_sort_formula":"base_score + score_boost"}}}' ;;
  -Qf*) echo '{"Queue":{"prod":{"enabled":true,"started":true,"state_count":"Running:2 Queued:9",
                     "resources_assigned":{"ncpus":64},"resources_default":{"enable_fifo":1}}}}' ;;
  -f*"97.pbs"*) echo '{"Jobs":{"97.pbs":{"Job_Name":"fit","Account_Name":"alpha","queue":"prod",
                     "job_state":"Q","eligible_time":"00:02:00","Variable_List":{"KEY":"secret"},
                     "Resource_List":{"nodect":10,"walltime":"01:00:00","base_score":123}}}}' ;;
esac""")
        report = probe("polaris", "alpha", "prod", "fit", job_id="97.pbs")
        self.assertEqual(report["duplicates"], ["97.pbs"])
        self.assertEqual(report["activity"]["starts_last_hour"], 2)
        self.assertEqual(report["capacity"]["resources_assigned"]["ncpus"], 64)
        self.assertEqual(report["priority"]["job_sort_formula"], "base_score + score_boost")
        self.assertEqual(report["priority"]["job"]["Resource_List"]["base_score"], 123)
        self.assertNotIn("secret", json.dumps(report))
        self.assertNotIn("alpha", json.dumps(report))

    def test_exx_reads_capacity_and_only_the_matching_process_id_over_ssh(self):
        self.fake("ssh", "exec bash -s")
        self.fake("hostname", "echo exx01.example")
        self.fake("ps", "echo ' 22 bash -c secret job-fitx'; echo ' 33 bash -c secret job-fit 5m /run/fit.sh'")
        self.fake("nproc", "echo 48")
        self.fake("cat", """
case "$*" in
  /proc/loadavg) echo '2.20 2.40 2.60 1/20 101' ;;
  /proc/meminfo) echo 'MemAvailable:  23000 kB' ;;
esac""")
        self.fake("nvidia-smi", "echo '0, 8, 24576, 0'; echo '1, 14000, 24576, 93'")
        report = probe("exx01", None, None, "fit", host="me@exx01")
        self.assertEqual(report["duplicates"], ["33"])
        self.assertEqual(report["capacity"]["cpus"], 48)
        self.assertEqual(report["capacity"]["load_1m"], 2.2)
        self.assertEqual(report["capacity"]["memory_available_kib"], 23000)
        self.assertEqual(report["capacity"]["gpus"][1]["busy_percent"], 93)
        self.assertNotIn("secret", json.dumps(report))

    def test_slurm_warnings_and_start_estimates_cannot_prove_health_or_no_duplicates(self):
        self.fake("hostname", "echo login.cardinal.example")
        self.fake("scontrol", "echo 'ClusterName = ascend'; echo 'PriorityType = priority/multifactor'")
        self.fake("squeue", "echo 'Warning: incomplete results (secret)' >&2")
        self.fake("sacct", """
echo '2999-01-01T00:00:00|1|4|cpu=4|RUNNING'
echo 'Unknown|0|0||PENDING'
echo "$(date -u +%Y-%m-%dT%H:%M:%S)|0|0||PENDING" """)
        self.fake("sinfo", "echo 'down|idle|2|0/16/0/16|gpu:a100:4'")
        report = probe("ascend", "alpha", "nextgen", "fit")
        self.assertEqual(report["duplicates"], "unknown")
        self.assertEqual(report["activity"]["starts_last_hour"], 0)
        self.assertEqual(report["access"], "denied")
        self.assertEqual(report["identity"], "mismatch")
        self.assertEqual(report["priority"]["priority_type"], "priority/multifactor")
        self.assertNotIn("secret", json.dumps(report))

    def test_pbs_never_reuses_priority_from_a_different_id(self):
        self.fake("hostname", "echo polaris.example")
        self.fake("qselect", "echo 97.pbs")
        self.fake("qstat", """echo '{"Jobs":{"123.pbs":{"Job_Name":"fit","Account_Name":"alpha","Priority":99}}}'""")
        report = probe("polaris", "alpha", "prod", "fit", job_id="97")
        self.assertEqual(report["priority"]["job"], "unknown")

    def test_queue_filters_in_the_environment_cannot_hide_a_duplicate(self):
        self.fake("squeue", 'if [[ -z "$SQUEUE_PARTITION" ]]; then echo "91|fit"; fi')
        with patch.dict(os.environ, SQUEUE_PARTITION="debug"):
            report = probe("ascend", "alpha", "gpu", "fit")
        self.assertEqual(report["duplicates"], ["91"])

    def test_incomplete_name_or_mismatched_scope_cannot_clear_or_score_a_job(self):
        self.fake("squeue", "echo '123|'")
        self.assertEqual(probe("ascend", "lab", "gpu", "fit")["duplicates"], "unknown")
        self.fake("squeue", "echo '123|fit'")
        for account, queue in (("lab", "cpu"), ("other", "gpu")):
            self.fake("sprio", f"echo '123|{account}|{queue}|81|1|0|80|0|0|0|0|0|gpu=0'")
            self.assertEqual(probe("ascend", "lab", "gpu", "fit", job_id="123")["priority"]["job"], "unknown")
