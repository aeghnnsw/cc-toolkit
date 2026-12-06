"""The run state of the step script: init with its state and event files, status without a run, the lock of a
concurrent init, the schema, and the planning folder of a run."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest

from matt_automode_support import COMMAND, SCRIPT, SCRIPTS, StepScriptCase


class AutomodeStateTests(StepScriptCase):
    def test_init_starts_a_run_and_status_names_phase_one(self):
        env = dict(self.env, T3CODE_THREAD_ID="thread-1")
        self.run_script("init", "demo", env=env)

        result = self.run_script("status")

        state = self.state()
        self.assertEqual((state["schema"], state["slug"], state["owner"], state["phases"], state["tickets"]),
                         (1, "demo", "thread-1", {}, []))
        self.assertIn("Phase 1 grilling: not passed", result.stdout)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 1 grilling"])
        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: When no meaningful unresolved decision remains, run: {COMMAND} pass grilling "
            "--evidence <research file>"])
        events = (self.folder / "automode-events.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(events[0])["command"], "init")
        self.assertIn("must finish first", self.refused("init", "other"))

    def test_status_without_a_run_names_init(self):
        result = self.run_script("status")

        self.assertEqual(result.stdout.splitlines()[1:], [
            f"No open automode run in {self.repo.resolve() / '.scratch'}.", f"Next: run: {COMMAND} init <slug>"])
        self.assertIn("no open automode run", self.refused("pass", "spec", "--issue", "10"))

    def test_init_at_the_same_time_leaves_one_open_run(self):
        runs = [subprocess.Popen([sys.executable, str(SCRIPT), "init", f"run-{n}"], cwd=self.repo, env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in range(6)]
        codes = sorted(run.wait(timeout=60) for run in runs)
        for run in runs:
            run.stdout.close()
            run.stderr.close()

        self.assertEqual(codes, [0, 1, 1, 1, 1, 1])
        self.assertEqual(len(list((self.repo / ".scratch").glob("*/automode.json"))), 1)

    def test_a_second_open_run_or_an_unknown_schema_is_refused(self):
        self.run_script("init", "demo")
        state = self.state()
        other = self.repo / ".scratch" / "copy"
        other.mkdir()
        (other / "automode.json").write_text(json.dumps(state))
        self.assertIn("more than one open run", self.refused("status"))
        (other / "automode.json").write_text(json.dumps({**state, "schema": True}))
        self.assertIn("unknown run state schema", self.refused("status"))

    def test_the_run_follows_its_planning_folder_through_a_rename(self):
        self.run_script("init", "demo")
        self.run_script("pass", "grilling", "--evidence", str(self.research()))
        subprocess.run([sys.executable, str(SCRIPTS / "planning_folder.py"), "demo", "--issue", "10"],
                       cwd=self.repo, env=self.env, capture_output=True, text=True, check=True)

        result = self.run_script("status")

        renamed = self.repo.resolve() / ".scratch" / "10-demo"
        self.assertIn(f"Folder: {renamed}", result.stdout)
        self.assertIn(f"evidence {renamed / '01_research.md'})", result.stdout)
        self.assertEqual(self.lines(result, "Current:"), ["Current: phase 2 spec"])


if __name__ == "__main__":
    unittest.main()
