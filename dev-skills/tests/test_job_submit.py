"""Job placement through the packaged command with offline fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys

import tempfile
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().parents[1] / "scripts/job_submit.py"


def make_cli(tmp_path):
    os.environ["HOME"] = str(tmp_path)
    os.environ["T3CODE_THREAD_ID"] = "owner"
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(*args, error=None, data=""):
        result = subprocess.run([sys.executable, str(CLI), *args], cwd=repo, text=True, capture_output=True, input=data)
        assert "never-print" not in result.stderr + result.stdout
        if error:
            assert result.returncode and error in result.stderr, result
        else:
            assert result.returncode == 0, result.stderr
            return json.loads(result.stdout)
    return run


def make_site(tmp_path):
    import shutil
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool in ("git", "bash", "date", "awk", "head"):
        (tools / tool).symlink_to(shutil.which(tool))
    os.environ["PATH"] = str(tools)

    def fake(tool, body):
        path = tools / tool
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o700)

    fake("hostname", 'echo login."${SITE:-cardinal}".example')
    fake("id", "echo me")
    fake("sacctmgr", 'echo "${SITE:-cardinal}|lab|"')
    fake("squeue", 'if [[ "$*" != *--me* ]]; then echo "PENDING|Resources"; fi')
    fake("sinfo", "echo 'up|alloc|2|16/0/0/16|gpu:h100:4'")
    fake("sbatch", 'echo "$*" >> "$HOME/submissions"; echo "123;cluster"')
    return fake


def schedule(cli, system="cardinal", *extra, error=None):
    return cli("submit", system, "train", "--account", "lab", "--queue", "gpu", "--ready",
               "--minutes", "60", "--script", "/data/train.sh", *extra, error=error)


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, SITE="cardinal")
        env.start()
        self.addCleanup(env.stop)
        self.tmp_path = Path(folder.name)
        self.cli = make_cli(self.tmp_path)
        self.site = make_site(self.tmp_path)

    def test_cpu_pilot_and_whole_node_gpu_run(self):
        cli = self.cli
        cpu = cli("pilot", "--cores", "16", "--cpu-seconds", "1200", "--elapsed", "100", "--units", "20")
        assert cpu["cpu_percent"] == 75 and cpu["gpu_percent"] is None
        assert cpu["units_per_second"] == 0.2
        large = cli("pilot", "--cores", "320", "--cpu-seconds", "144000", "--elapsed", "1800",
                    "--nodes", "10", "--units", "9000", "--gpu-percent", *(["90", "60"] * 20))
        assert large["gpu_percent"] == 75 and large["least_busy_gpu_percent"] == 60
        assert large["node_hours"] == 5 and large["units_per_second"] == 5


    def test_revocation_between_planning_and_submission(self):
        cli = self.cli
        cli("setup", "cardinal:lab", "polaris:proj")
        cli("setup", "cardinal:lab")
        cli("submit", "polaris", "train", "--account", "proj", "--queue", "prod",
            "--minutes", "60", "--script", "/run/train.sh", "--ready", error="does not permit")


    def test_busy_queue_accepts_one_submission_across_systems(self):
        cli, site, tmp_path = self.cli, self.site, self.tmp_path
        cli("setup", "ascend:lab", "cardinal:lab")
        assert schedule(cli)["job_id"] == "123"
        schedule(cli, "ascend", error="previous attempt")
        assert (tmp_path / "submissions").read_text().splitlines() == [
            "--parsable -A lab -p gpu -J train -t 60 /data/train.sh"]


    def test_lost_reply_and_live_duplicate_never_trigger_retry(self):
        cli, site, tmp_path = self.cli, self.site, self.tmp_path
        cli("setup", "cardinal:lab")
        site("squeue", "echo '324|train'")
        schedule(cli, error="Duplicate")
        site("squeue", "exit 1")
        schedule(cli, error="unknown")
        site("squeue", "exit 0")
        site("sbatch", 'echo attempted >> "$HOME/submissions"; exit 1')
        schedule(cli, error="Uncertain")
        schedule(cli, error="previous attempt")
        assert (tmp_path / "submissions").read_text() == "attempted\n"


    def test_stalled_ascend_only_owner_can_replace_after_final_withdrawal(self):
        cli, site, tmp_path = self.cli, self.site, self.tmp_path
        import time
        cli("setup", "ascend:lab", "cardinal:lab")
        os.environ["SITE"] = "ascend"
        record = schedule(cli, "ascend")
        os.environ["SITE"] = "cardinal"
        evidence = tmp_path / "withdrawal.json"
        facts = dict(system="ascend", job_id="123", submitted_at=record["submitted_at"], checked_at=time.time(),
                     delegated=True, reason="cannot-start", pending_only=True, starts=0, terminal="withdrawn")
        for changed in ({"reason": "slow"}, {"starts": 1}, {"starts": False}, {"pending_only": False},
                        {"terminal": "missing"}, {"delegated": False}, {"checked_at": 0}, {"job_id": "456"}):
            evidence.write_text(json.dumps({**facts, **changed}))
            schedule(cli, "cardinal", "--withdrawal", str(evidence), error="Need final withdrawal")
        evidence.write_text('{"starts":1,' + json.dumps(facts)[1:])
        schedule(cli, "cardinal", "--withdrawal", str(evidence), error="twice")
        evidence.write_text(json.dumps(facts))
        schedule(cli, "cardinal", "--withdrawal", str(evidence), error="Need final withdrawal")
        os.environ["T3CODE_THREAD_ID"] = "other"
        schedule(cli, "cardinal", "--withdrawal", str(evidence), error="job owner")
        site("sacct", "echo '123|CANCELLED|0:0'")
        taken = subprocess.run([sys.executable, str(CLI.with_name("job_watch.py")), "--kind", "slurm",
                                "--state", record["watch_state"], "--take-over", "owner", "123"],
                               capture_output=True, text=True, timeout=10)
        assert taken.returncode == 0 and "CANCELLED" in taken.stdout, taken
        os.environ["T3CODE_THREAD_ID"] = "owner"
        schedule(cli, "cardinal", "--withdrawal", str(evidence), error="job owner")
        os.environ["T3CODE_THREAD_ID"] = "other"
        assert schedule(cli, "cardinal", "--withdrawal", str(evidence))["system"] == "cardinal"
        assert len((tmp_path / "submissions").read_text().splitlines()) == 2


    def test_polaris_uses_project_and_wall_limit(self):
        cli, site, tmp_path = self.cli, self.site, self.tmp_path
        cli("setup", "polaris:lab")
        os.environ["SITE"] = "polaris"
        site("qselect", "exit 0")
        site("qstat", """echo '{"Queue":{"prod":{"enabled":true,"started":true}}}'""")
        site("qsub", 'echo "$*" >> "$HOME/submissions"; echo 942.pbs')
        result = cli("submit", "polaris", "scale", "--account", "lab", "--queue", "prod", "--minutes", "95",
                     "--script", "/work/train.pbs", "--ready", "--site-confirmed")
        assert result["job_id"] == "942.pbs"
        assert (tmp_path / "submissions").read_text().strip() == "-A lab -q prod -N scale -l walltime=01:35:00 /work/train.pbs"


    def test_exx_private_booking_precedes_direct_start(self):
        cli, site, tmp_path = self.cli, self.site, self.tmp_path
        link = "https://example.invalid/never-print"
        cli("setup", "exx01", data=link)
        site("hostname", "echo exx01.example")
        site("ps", "echo ' 56 bash -c test job-different'")
        site("nproc", "echo 48")
        site("cat", """case "$*" in
            /proc/loadavg) echo '1.20 2 3 1/10 100' ;;
            /proc/meminfo) echo 'MemAvailable:  23000000 kB' ;;
            esac""")
        site("nvidia-smi", "echo '0, 8, 24576, 0'")
        site("ssh", """if [[ "$*" == *'bash -l -s'* ]]; then exec bash -s; fi
    echo "$*" >> "$HOME/starts"
    echo 432""")
        launch = ["submit", "exx01", "fit", "--minutes", "5", "--script", "/run/debug.sh", "--ready",
                  "--host", "exx01", "--book", "4 cores GPU 0", "--log", "/run/fit.log"]
        adapter = tmp_path / ".config/cc-toolkit/exx-signup"
        adapter.write_text('#!/bin/bash\nread -r private\necho "$private" >&2\necho "unconfirmed"\n')
        adapter.chmod(0o700)
        cli(*launch, error="confirm")
        assert not (tmp_path / "starts").exists()
        adapter.write_text(f"""#!/bin/bash
    read -r private
    [[ "$private" == *{link}* && "$private" == *"4 cores GPU 0"* && $# == 0 ]] || exit 1
    echo confirmed
    """)
        receipt = cli(*launch)
        assert receipt["job_id"] == "432"
        starts = (tmp_path / "starts").read_text()
        assert "job-fit" in starts and "timeout" in starts and "sbatch" not in starts
        assert link not in starts + json.dumps(receipt)

        # Replay the marker and exit handling using only local fixtures for the site commands.
        site("nohup", 'exec "$@"')
        site("timeout", 'exit 7')
        site("ssh", """if [[ "$*" == *'bash -l -s'* ]]; then exec bash -s; fi
    exec bash -c "${!#}" """)
        log = tmp_path / "short run.log"
        launch[2] = "rapid"
        launch[-1] = str(log)
        quick = cli(*launch)
        import time
        status = Path(str(log) + ".exit")
        for _ in range(100):
            if status.read_text():
                break
            time.sleep(0.02)
        assert status.read_text().strip() == "7", log.read_text()
        # ps gives no job name and no time limit, and the dashboard shows both.
        kept = json.loads(Path(quick["watch_state"]).read_text())
        assert kept["system"] == "exx01"
        assert kept["jobs"][quick["job_id"]].items() >= {"name": "rapid", "limit": int(launch[launch.index("--minutes") + 1]) * 60}.items()
        site("ps", "exit 1")
        site("cat", 'exec /bin/cat "$@"')
        watched = subprocess.run([sys.executable, str(CLI.with_name("job_watch.py")), "--kind", "process",
                                  "--state", quick["watch_state"], "--host", "exx01", "--quiet", "10",
                                  quick["job_id"] + "=" + str(log)], capture_output=True, text=True, timeout=10)
        assert "FAILED, exit 7" in watched.stdout, watched


    def test_site_access_requires_fresh_evidence(self):
        cli, site = self.cli, self.site
        cli("setup", "cardinal:lab")
        site("sacctmgr", "exit 1")
        schedule(cli, error="verify site access")
        site("sinfo", "echo 'down|idle|1|0/16/0/16|gpu:h100:4'")
        schedule(cli, "cardinal", "--site-confirmed", error="Check system identity")
        site("sinfo", "echo 'up|alloc|2|16/0/0/16|gpu:h100:4'")
        assert schedule(cli, "cardinal", "--site-confirmed") == cli("receipt", "train")

    def test_remote_schedulers_use_login_path_and_ignore_banner_ids(self):
        self.cli("setup", "cardinal:lab", "polaris:lab")
        self.site("ssh", """[[ "$*" == *'bash -l -s'* ]] || exit 127
echo 888
printf 'Welcome'
export LOGIN_ONLY=yes
exec bash -s""")
        self.site("sbatch", '[[ $LOGIN_ONLY == yes ]] && echo "123;cluster"')
        self.site("qselect", "exit 0")
        self.site("qstat", """echo '{"Queue":{"prod":{"enabled":true,"started":true}}}'""")
        self.site("qsub", """[[ $LOGIN_ONLY == yes && ${!#} == "/work/it's a test.pbs" ]] && echo 456.pbs""")
        for system, queue, expected in (("cardinal", "gpu", "123"), ("polaris", "prod", "456.pbs")):
            with self.subTest(system=system):
                os.environ["SITE"] = system
                result = self.cli("submit", system, system, "--account", "lab", "--queue", queue, "--ready",
                                  "--host", "login", "--site-confirmed", "--minutes", "60",
                                  "--script", "/work/it's a test.pbs")
                self.assertEqual(result["job_id"], expected)

    def test_watch_completion_between_polls_overrules_zero_start_claim(self):
        import time
        self.cli("setup", "ascend:lab", "cardinal:lab", "polaris:lab")
        self.site("qselect", "exit 0")
        self.site("qsub", "echo 942.pbs")
        cases = [
            ("ascend", "123", "COMPLETED|0:0", False),
            ("ascend", "123", "CANCELLED by 501|0:0", True),
            ("ascend", "123", "FAILED|1:0", False),
            ("polaris", "942.pbs", "substate = 92\n    Exit_status = 0", False),
            ("polaris", "942.pbs", "substate = 91\n    stime = yesterday", False),
            ("polaris", "942.pbs", "substate = 91\n    run_count = 0", True),
        ]
        for index, (system, job_id, history, cancelled) in enumerate(cases):
            with self.subTest(system=system, history=history):
                name = f"run{index}"
                os.environ["SITE"] = system
                args = [name, "--account", "lab", "--queue", "gpu", "--ready", "--site-confirmed",
                        "--minutes", "60", "--script", "/work/train.sh"]
                record = self.cli("submit", system, *args)
                self.site("sacct", f"echo '{job_id}|{history}'")
                self.site("qstat", f"echo 'Job Id: {job_id}\n    job_state = F\n    {history}'")
                kind = "pbs" if system == "polaris" else "slurm"
                result = subprocess.run([sys.executable, str(CLI.with_name("job_watch.py")), "--kind", kind,
                                         "--state", record["watch_state"], job_id],
                                        capture_output=True, text=True, timeout=10)
                self.assertIn("No job is left", result.stdout)
                os.environ["SITE"] = "cardinal"
                evidence = self.tmp_path / "history.json"
                facts = dict(system=system, job_id=job_id, submitted_at=record["submitted_at"],
                             checked_at=time.time(), delegated=True, pending_only=True,
                             reason="cannot-start", terminal="withdrawn", starts=1)
                replacement = ["submit", "cardinal", *args, "--withdrawal", str(evidence)]
                evidence.write_text(json.dumps(facts))
                self.cli(*replacement, error="Need final withdrawal")
                evidence.write_text(json.dumps({**facts, "starts": 0}))
                if cancelled:
                    self.assertEqual(self.cli(*replacement)["system"], "cardinal")
                else:
                    self.cli(*replacement, error="Need final withdrawal")

    def test_confirmed_rejection_reuses_only_the_same_owners_exact_attempt(self):
        self.cli("setup", "cardinal:lab")
        self.site("sbatch", """echo 'sbatch: error: Batch job submission failed: Requested time limit is invalid' >&2
exit 1""")
        schedule(self.cli, error="Requested time limit is invalid")
        receipt = self.cli("receipt", "train")
        self.assertIn("Requested time limit is invalid", receipt["rejection"])
        stamp = str(receipt["submitted_at"])
        self.site("sbatch", "echo 234")
        schedule(self.cli, error="previous attempt")
        schedule(self.cli, "cardinal", "--confirmed-rejection", "0", error="confirmed rejection")
        os.environ["T3CODE_THREAD_ID"] = "different"
        schedule(self.cli, "cardinal", "--confirmed-rejection", stamp, error="confirmed rejection")
        os.environ["T3CODE_THREAD_ID"] = "owner"
        self.site("squeue", "echo '234|train'")
        schedule(self.cli, "cardinal", "--confirmed-rejection", stamp, error="Duplicate")
        self.site("squeue", "exit 0")
        result = schedule(self.cli, "cardinal", "--confirmed-rejection", stamp)
        self.assertEqual(result["job_id"], "234")
        schedule(self.cli, "cardinal", "--confirmed-rejection", stamp, error="confirmed rejection")

    def test_pbs_rejection_omits_login_noise_and_keeps_safe_reason(self):
        os.environ["SITE"] = "polaris"
        self.cli("setup", "polaris:lab")
        self.site("ssh", 'echo never-print >&2; exec bash -s')
        self.site("qselect", "exit 0")
        self.site("qsub", "echo 'qsub: Unknown queue' >&2; exit 1")
        schedule(self.cli, "polaris", "--site-confirmed", "--host", "login", error="Unknown queue")
        self.assertEqual(self.cli("receipt", "train")["rejection"], "Unknown queue")

    def test_policy_script_and_routing_refusals_allow_owner_recovery(self):
        self.cli("setup", "cardinal:lab", "polaris:lab")
        self.site("qselect", "exit 0")
        prefix = "sbatch: error: Batch job submission failed: "
        policy = "Job violates accounting/QOS policy (job submit limit, user's size and/or time limits)"
        group = "User's group not permitted to use this partition"
        route = "Job rejected by all possible destinations"
        script = "/data/never-print job.sh"
        cases = (("sbatch", prefix + policy, policy), ("sbatch", prefix + group, group),
                 ("sbatch", "sbatch: error: Unable to open file " + script, "Unable to open file"),
                 ("qsub", "qsub: " + route, route))
        for i, (tool, diagnostic, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                system = "polaris" if tool == "qsub" else "cardinal"
                os.environ.update(SITE=system, DIAGNOSTIC=diagnostic, T3CODE_THREAD_ID="owner")
                self.site(tool, 'echo "$DIAGNOSTIC" >&2; exit 1')
                name = f"case{i}"
                args = ["submit", system, name, "--account", "lab", "--queue", "prod" if tool == "qsub" else "gpu",
                        "--ready", "--site-confirmed", "--minutes", "10", "--script", script]
                self.cli(*args, error=reason)
                receipt = self.cli("receipt", name)
                self.assertEqual(receipt["rejection"], reason)
                self.assertIsNone(receipt["job_id"])
                self.site(tool, "echo 321")
                self.cli(*args, error="previous attempt")
                args.extend(["--confirmed-rejection", str(receipt["submitted_at"])])
                os.environ["T3CODE_THREAD_ID"] = "different"
                self.cli(*args, error="confirmed rejection")
                os.environ["T3CODE_THREAD_ID"] = "owner"
                self.assertEqual(self.cli(*args)["job_id"], "321")

    def test_failure_with_uncertain_acceptance_cannot_be_cleared_as_a_rejection(self):
        self.cli("setup", "cardinal:lab")
        for i, failure in enumerate(("exit 1", "echo never-print >&2; exit 1",
                                     "echo 'Requested time limit is invalid' >&2; echo never-print >&2; exit 1",
                                     "echo 'Requested time limit is invalid' >&2; exit 255",
                                     "echo 435; echo 'Requested time limit is invalid' >&2; exit 1",
                                     "echo 'sbatch: error: Unable to open file /other/path' >&2; exit 1",
                                     "echo 'sbatch: error: Unable to open file /data/train.sh' >&2; exit 127",
                                     "echo 'sbatch: error: Unable to open file /data/train.sh' >&2; echo 435; exit 1",
                                     "echo 'sbatch: error: Unable to open file /data/train.sh' >&2; echo lost >&2; exit 1",
                                     "echo 'Connection timed out' >&2; exit 1")):
            with self.subTest(failure=failure):
                name = f"work{i}"
                self.site("sbatch", failure)
                args = ["submit", "cardinal", name, "--account", "lab", "--queue", "gpu", "--ready",
                        "--minutes", "10", "--script", "/data/train.sh"]
                self.cli(*args, error="Uncertain")
                receipt = self.cli("receipt", name)
                self.assertNotIn("rejection", receipt)
                self.site("sbatch", "echo accepted >> \"$HOME/submissions\"; echo 999")
                self.cli(*args, "--confirmed-rejection", str(receipt["submitted_at"]), error="confirmed rejection")
        self.assertFalse((self.tmp_path / "submissions").exists())
