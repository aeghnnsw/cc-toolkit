"""Tests of the Codex usage read in the provider tiers of t3-project-lead.

`dispatch`, `flag`, and the Codex step of the `task flag` route order the Codex targets of each tier by weekly
headroom (#694, #784). The tests run the lead script with a temporary home folder, a fake T3 settings file, and a
fake `codex` first on PATH. The fake answers
`account/rateLimits/read` with the reply file of its Codex home, so no test reads a real login or calls the network.
"""

from __future__ import annotations

import base64
import datetime
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN_ROOT / "scripts" / "t3_project_lead.py"
MODULE = PLUGIN_ROOT / "scripts" / "codex_usage.py"
DAY = 24 * 3600

# A fake `codex`: `app-server` records how it started, then answers with the reply file of its Codex home. A reply
# holds a JSON-RPC "result" or "error", or "exit" (a message for stderr, then exit 1), or "hang". Its "during"
# commands run before the answer to the read, each within 10 seconds, and during.json records how each ended.
FAKE_CODEX = r'''#!{python}
import json, os, subprocess, sys, time
home = os.environ["CODEX_HOME"]
with open(os.path.join(home, "started.json"), "w", encoding="utf-8") as handle:
    json.dump({"args": sys.argv[1:], "sqlite": os.environ.get("CODEX_SQLITE_HOME")}, handle)
with open(os.path.join(home, "reply.json"), encoding="utf-8") as handle:
    reply = json.load(handle)
if "exit" in reply:
    print(reply["exit"], file=sys.stderr)
    sys.exit(1)
for line in sys.stdin:
    message = json.loads(line)
    if message.get("method") == "initialize":
        print(json.dumps({"method": "account/updated", "params": {}}))
        print(json.dumps({"id": message["id"], "result": {"userAgent": "fake"}}), flush=True)
    elif message.get("method") == "account/rateLimits/read":
        if reply.get("hang"):
            time.sleep(60)
        ended = []
        for command in reply.pop("during", []):
            try:
                ran = subprocess.run([sys.executable, *command["args"]], cwd=command["cwd"], capture_output=True,
                                     text=True, timeout=10)
                ended.append(ran.returncode)
            except subprocess.TimeoutExpired:
                ended.append("timeout")
        if ended:
            with open(os.path.join(home, "during.json"), "w", encoding="utf-8") as handle:
                json.dump(ended, handle)
        print(json.dumps({"id": message["id"], **reply}), flush=True)
'''


def token(expires_in: float) -> str:
    """Return an access token whose `exp` claim lies `expires_in` seconds ahead."""
    def part(data: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
    return f"{part({'alg': 'none'})}.{part({'exp': int(time.time() + expires_in)})}.signature"


def window(used: int, resets_in_days: float, minutes: int = 10080) -> dict:
    return {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": int(time.time() + resets_in_days * DAY)}


def limits(primary: dict | None, secondary: dict | None = None) -> dict:
    return {"result": {"rateLimits": {"limitId": "codex", "planType": "pro", "primary": primary,
                                      "secondary": secondary}, "rateLimitsByLimitId": None}}


def when(window: dict) -> str:
    return datetime.datetime.fromtimestamp(window["resetsAt"], datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def target(instance: str) -> dict:
    return {"providerInstanceId": instance, "model": "m"}


def worker_link(number: int) -> str:
    return f"t3-thread://v2/env/thread-{number}"


class CodexUsageTests(unittest.TestCase):
    """dispatch, flag, and task flag read the usage of each Codex target with the fake app server."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        bin_folder = self.home / "bin"
        bin_folder.mkdir()
        codex = bin_folder / "codex"
        codex.write_text(FAKE_CODEX.replace("{python}", sys.executable), encoding="utf-8")
        codex.chmod(0o755)
        self.settings = self.home / "t3" / "userdata" / "settings.json"
        self.records: dict[str, dict] = {}
        self.env = dict(os.environ, HOME=str(self.home), T3CODE_HOME=str(self.home / "t3"),
                        PATH=f"{bin_folder}{os.pathsep}{os.environ['PATH']}")

    def codex_home(self, instance: str) -> Path:
        return self.home / "codex-homes" / instance

    def instance(self, instance: str, reply: dict | None = None, *, driver: str = "codex", home: str | None = "",
                 token_hours: float | None = 5.0) -> None:
        """Add an instance to the T3 settings file. A Codex instance gets a home with a login and a reply file;
        home None leaves out its homePath."""
        config = {}
        if driver == "codex" and home is not None:
            folder = self.codex_home(instance)
            folder.mkdir(parents=True)
            config["homePath"] = home or str(folder)
            if token_hours is not None:
                login = {"auth_mode": "chatgpt", "tokens": {"access_token": token(token_hours * 3600)}}
                (folder / "auth.json").write_text(json.dumps(login), encoding="utf-8")
            if reply is not None:
                (folder / "reply.json").write_text(json.dumps(reply), encoding="utf-8")
        self.records[instance] = {"driver": driver, "displayName": instance, "enabled": True, "config": config}
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps({"providerInstances": self.records}), encoding="utf-8")

    def lead(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              cwd=cwd or self.home, env=self.env, check=False)

    def set_tiers(self, *tiers: list[str]) -> None:
        """Write the default tiers file, which the home folder and the repository of the test both read (#850)."""
        result = self.lead("tiers", "set", "--default",
                           json.dumps([[target(name) for name in tier] for tier in tiers]))
        self.assertEqual(result.returncode, 0, result.stderr)

    def step_lines(self, name: str) -> list[str]:
        result = self.lead(name)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def entry(self, instance: str, usage: str = "") -> str:
        return json.dumps(target(instance)) + (f" ({usage})" if usage else "")

    def test_the_codex_targets_of_a_tier_come_in_order_of_weekly_headroom(self) -> None:
        # Both weekly windows are half over; codex_b has used less of its limit.
        busy, idle = window(40, 3.5), window(20, 3.5)
        self.instance("codex_a", limits(busy))
        self.instance("codex_b", limits(None, idle))
        self.set_tiers(["codex_a", "codex_b"])
        # Only dispatch and flag read usage: tiers prints the file as it is.
        self.assertIn(f"Tier 1: {self.entry('codex_a')}; {self.entry('codex_b')}",
                      self.lead("tiers").stdout.splitlines())
        self.assertFalse((self.codex_home("codex_a") / "started.json").exists())
        expected = (f"Tier 1: {self.entry('codex_b', f'weekly headroom 30%: 20% used, resets {when(idle)}')}; "
                    f"{self.entry('codex_a', f'weekly headroom 10%: 40% used, resets {when(busy)}')}")
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                self.assertIn(expected, self.step_lines(name))
        for instance in ("codex_a", "codex_b"):
            started = json.loads((self.codex_home(instance) / "started.json").read_text(encoding="utf-8"))
            self.assertEqual(started["args"], ["app-server"])
            # The SQLite folder of the read is a temporary folder that the read removes.
            self.assertTrue(started["sqlite"])
            self.assertFalse(Path(started["sqlite"]).exists(), started["sqlite"])

    def test_a_tie_in_whole_percent_keeps_the_tier_order(self) -> None:
        first, second = window(30, 3.5), window(30, 3.5)
        self.instance("codex_a", limits(first))
        self.instance("codex_b", limits(second))
        self.set_tiers(["codex_a", "codex_b"])
        self.assertIn(f"Tier 1: {self.entry('codex_a', f'weekly headroom 20%: 30% used, resets {when(first)}')}; "
                      f"{self.entry('codex_b', f'weekly headroom 20%: 30% used, resets {when(second)}')}",
                      self.step_lines("dispatch"))

    def test_a_claude_target_keeps_its_place_while_the_codex_targets_change_places(self) -> None:
        busy, idle = window(90, 3.5), window(10, 3.5)
        self.instance("codex_a", limits(busy))
        self.instance("claudeAgent_2", driver="claudeAgent")
        self.instance("codex_b", limits(idle))
        self.set_tiers(["claudeAgent_3"], ["codex_a", "claudeAgent_2", "codex_b"])
        lines = self.step_lines("dispatch")
        self.assertIn(f"Tier 1: {self.entry('claudeAgent_3')}", lines)
        self.assertIn(f"Tier 2: {self.entry('codex_b', f'weekly headroom 40%: 10% used, resets {when(idle)}')}; "
                      f"{self.entry('claudeAgent_2')}; "
                      f"{self.entry('codex_a', f'weekly headroom -40%: 90% used, resets {when(busy)}')}", lines)
        self.assertFalse([line for line in lines if line.startswith("Codex usage")], lines)

    def test_an_instance_with_a_window_at_100_percent_is_marked_until_its_reset(self) -> None:
        weekly, hours = window(100, 1), window(100, 0.1, minutes=300)
        self.instance("codex", limits(hours, weekly))
        self.set_tiers(["codex"])
        lines = self.step_lines("flag")
        note = f"weekly headroom -14%: 100% used, resets {when(weekly)}; at its usage limit until {when(weekly)}"
        self.assertIn(f"Tier 1: {self.entry('codex', note)}", lines)
        self.assertIn("an instance at its usage limit says until when: skip each of its targets.", " ".join(lines))

    def test_each_failed_read_keeps_the_place_and_names_its_reason(self) -> None:
        idle = window(10, 3.5)
        self.instance("codex_ok", limits(idle))
        self.instance("codex_nohome", limits(idle), home=None)
        self.instance("codex_relative", limits(idle), home="codex-homes/relative")
        self.instance("codex_expiring", limits(idle), token_hours=0.5)
        self.instance("codex_nologin", limits(idle), token_hours=None)
        self.instance("codex_sandboxed", {"exit": "Error: Operation not permitted (os error 1)"})
        self.instance("codex_apikey", {"error": {"code": -32600,
                                                 "message": "chatgpt authentication required to read rate limits"}})
        self.instance("codex_daily", limits(window(10, 0.5, minutes=1440)))
        self.instance("codex_noreset", limits(dict(window(10, 3.5), resetsAt=None)))
        names = ["codex_norecord", "codex_nohome", "codex_relative", "codex_expiring", "codex_nologin",
                 "codex_sandboxed", "codex_apikey", "codex_daily", "codex_noreset", "codex_ok"]
        self.set_tiers(names)
        lines = self.step_lines("dispatch")
        failed = [self.entry(name) for name in names[:-1]]
        self.assertIn(f"Tier 1: {'; '.join(failed)}; "
                      f"{self.entry('codex_ok', f'weekly headroom 40%: 10% used, resets {when(idle)}')}", lines)
        home = self.codex_home
        expected = [
            f"Codex usage of codex_norecord not read: the T3 settings file {self.settings} has no record of "
            "codex_norecord. Its place in the tier order stays.",
            f"Codex usage of codex_nohome not read: the T3 settings file {self.settings} gives no homePath for "
            "codex_nohome. Its place in the tier order stays.",
            f"Codex usage of codex_relative not read: the homePath codex-homes/relative of codex_relative in "
            f"{self.settings} is not an absolute path. Its place in the tier order stays.",
            "Codex usage of codex_expiring not read: the access token expires within 1 hour, and a read then could "
            "refresh the login. Its place in the tier order stays.",
            f"Codex usage of codex_nologin not read: cannot read the expiry of the access token in "
            f"{home('codex_nologin') / 'auth.json'}. Its place in the tier order stays.",
            "Codex usage of codex_sandboxed not read: codex app-server ended before it replied: Error: Operation not "
            f"permitted (os error 1); the lead's commands need write access to {home('codex_sandboxed')} and the "
            "host chatgpt.com. Its place in the tier order stays.",
            "Codex usage of codex_apikey not read: error -32600: chatgpt authentication required to read rate "
            "limits. Its place in the tier order stays.",
            "Codex usage of codex_daily: no weekly window, so its place in the tier order stays.",
            "Codex usage of codex_noreset: the weekly window has no reset time, so its place in the tier order "
            "stays.",
        ]
        self.assertEqual([line for line in lines if line.startswith("Codex usage")], expected)
        # The token guard stops the read before the app server starts.
        for name in ("codex_expiring", "codex_nologin"):
            self.assertFalse((home(name) / "started.json").exists(), name)

    # task flag lists the Codex step of the flag route by the same rules (#784).

    def lead_in_repo(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run the lead script in a Git repository of the test, which holds the lead state."""
        repo = self.home / "repo"
        if not repo.exists():
            repo.mkdir()
            self.env.update(T3CODE_THREAD_ID="thread-lead", T3_PROJECT_LEAD_STATE_DIR=str(self.home / "sessions"),
                            GIT_CONFIG_GLOBAL=str(self.home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                            GIT_CEILING_DIRECTORIES=str(self.home))
            subprocess.run(["git", "init", "-q"], cwd=repo, env=self.env, check=True)
        return self.lead(*args, cwd=repo)

    def ok_in_repo(self, *args: str) -> list[str]:
        result = self.lead_in_repo(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def started(self) -> None:
        """Start task a with worker 1 in a new lead state."""
        for args in (("init", "demo"), ("task", "add", "a", "Task a"), ("task", "start", "a", worker_link(1))):
            self.ok_in_repo(*args)

    def flag_route(self, instance: str = "claudeAgent_3", worker: int = 1, model: str = "w") -> list[str]:
        """Start task a, or give it worker `worker`, flag that worker on `instance` and `model`, and return the route
        lines. The targets of the tiers run model m, so a flag on model w keeps each of them in the route."""
        if worker == 1:
            self.started()
        else:
            self.ok_in_repo("task", "worker", "a", worker_link(worker))
        return self.ok_in_repo("task", "flag", "a", instance, model)[1:]

    def during(self, instance: str, *commands: list[str]) -> None:
        """Make the read of `instance` run lead commands in the repository of the test before it answers."""
        path = self.codex_home(instance) / "reply.json"
        reply = json.loads(path.read_text(encoding="utf-8"))
        reply["during"] = [{"args": [str(SCRIPT), *command], "cwd": str(self.home / "repo")} for command in commands]
        path.write_text(json.dumps(reply), encoding="utf-8")

    def ended(self, instance: str) -> list:
        return json.loads((self.codex_home(instance) / "during.json").read_text(encoding="utf-8"))

    @staticmethod
    def route(*steps: str) -> list[str]:
        return [f"{number}. {step}" for number, step in enumerate(steps, 1)]

    @staticmethod
    def codex(entry: str) -> str:
        return f"{entry}, with line 1 in the Codex form, $dev-skills:<skill>."

    @staticmethod
    def claude(entry: str) -> str:
        return f"{entry}, with line 1 in the Claude Code form, /dev-skills:<skill>."

    def test_task_flag_lists_the_codex_targets_in_order_of_weekly_headroom(self) -> None:
        # Inside each tier, by weekly headroom; tier 1 before tier 2, also when tier 2 has more headroom.
        full, busy, idle = window(45, 3.5), window(40, 3.5), window(20, 3.5)
        self.instance("codex_first", limits(full))
        self.instance("codex_a", limits(busy))
        self.instance("claudeAgent_2", driver="claudeAgent")
        self.instance("codex_b", limits(idle))
        self.set_tiers(["claudeAgent_3", "codex_first"], ["codex_a", "claudeAgent_2", "codex_b"])
        lines = self.flag_route()
        # The other targets of each tier keep their places.
        self.assertEqual(lines[1:7], self.route(
            self.claude(self.entry("claudeAgent_3")),
            self.codex(self.entry("codex_first", f"weekly headroom 5%: 45% used, resets {when(full)}")),
            self.codex(self.entry("codex_b", f"weekly headroom 30%: 20% used, resets {when(idle)}")),
            self.claude(self.entry("claudeAgent_2")),
            self.codex(self.entry("codex_a", f"weekly headroom 10%: 40% used, resets {when(busy)}")),
            "The user: run wait --task a."))
        self.assertFalse([line for line in lines if line.startswith("Codex usage")], lines)
        # A flag that task flag refuses reads no usage, nor does a route without a Codex target: a flag of the next
        # worker on model m leaves no target.
        for instance in ("codex_first", "codex_a", "codex_b"):
            (self.codex_home(instance) / "started.json").unlink()
        refused = self.lead_in_repo("task", "flag", "a", "claudeAgent_3", "w")
        self.assertIn("is flagged already", refused.stderr)
        lines = self.flag_route("codex_b", worker=2, model="m")
        self.assertTrue(lines[0].startswith("Flag route of a: used up"), lines)
        self.assertFalse([line for line in lines if line.startswith("Codex usage")], lines)
        for instance in ("codex_first", "codex_a", "codex_b"):
            self.assertFalse((self.codex_home(instance) / "started.json").exists(), instance)

    def test_the_flag_route_takes_the_kind_of_a_target_from_its_driver(self) -> None:
        # T3 Code names a new instance after its driver, but the user can give it another ID (#828): the driver in
        # the T3 settings file decides the step of a target, not the start of its ID.
        idle = window(20, 3.5)
        self.instance("night-shift", limits(idle))
        self.instance("day-shift", driver="claudeAgent")
        self.instance("codex_on_claude", driver="claudeAgent")
        self.set_tiers(["day-shift", "night-shift"], ["codex_on_claude"])
        self.assertEqual(self.flag_route()[1:4], self.route(
            self.claude(self.entry("day-shift")),
            self.codex(self.entry("night-shift", f"weekly headroom 30%: 20% used, resets {when(idle)}")),
            self.claude(self.entry("codex_on_claude"))))

    def test_a_flag_on_a_target_with_the_codex_driver_uses_the_codex_step(self) -> None:
        # Without a tiers file, a worker on a Codex instance whose ID does not start with "codex" goes to Sonnet, and
        # its flag reads no usage (#828).
        self.instance("night-shift", limits(window(20, 3.5)))
        lines = self.flag_route("night-shift")
        self.assertTrue(lines[1].startswith("1. Sonnet: "), lines)
        self.assertFalse([line for line in lines if line.startswith("Codex usage")], lines)
        self.assertFalse((self.codex_home("night-shift") / "started.json").exists())

    def test_task_flag_reads_the_usage_before_the_state_lock_and_keeps_the_tiers_that_it_read(self) -> None:
        idle = window(20, 3.5)
        self.instance("codex_a", limits(idle))
        self.instance("codex_new", limits(window(10, 3.5)))
        self.set_tiers(["codex_a"])
        self.started()
        # During the read, another lead command changes the state, and the user sets tiers for the project,
        # which replace the default tiers (#850).
        self.during("codex_a", ["task", "add", "b", "Task b"],
                    ["tiers", "set", json.dumps([[target("codex_new")]])])
        lines = self.ok_in_repo("task", "flag", "a", "claudeAgent_3", "w")
        # A read under the lock would make the change wait 10 seconds for the lock, and fail.
        self.assertEqual(self.ended("codex_a"), [0, 0])
        self.assertTrue([line for line in self.ok_in_repo("show") if line.startswith("- b (batch ")])
        # The route uses the tiers that the script read, not the tiers file of the lock.
        self.assertEqual(lines[2], self.route(self.codex(
            self.entry("codex_a", f"weekly headroom 30%: 20% used, resets {when(idle)}")))[0])

    def test_task_flag_refuses_a_flag_when_the_worker_changes_during_the_usage_read(self) -> None:
        self.instance("codex_a", limits(window(20, 3.5)))
        self.set_tiers(["codex_a"])
        self.started()
        self.during("codex_a", ["task", "worker", "a", worker_link(2)])
        result = self.lead_in_repo("task", "flag", "a", "claudeAgent_3", "w")
        self.assertEqual(self.ended("codex_a"), [0])
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"the worker of a changed during the Codex usage read, from {worker_link(1)} to "
                      f"{worker_link(2)}", result.stderr)
        # The new worker carries no flag of the old one: its own flag is the first.
        self.during("codex_a")
        self.assertEqual(self.ok_in_repo("task", "flag", "a", "codex_a", "m")[0],
                         f"a: flag 1 recorded: m on codex_a, worker {worker_link(2)}. Send nothing more to that "
                         "thread.")

    def test_a_task_flag_that_a_thread_without_the_lead_state_runs_reads_no_usage(self) -> None:
        self.instance("codex_a", limits(window(20, 3.5)))
        self.set_tiers(["codex_a"])
        self.started()
        self.env["T3CODE_THREAD_ID"] = "thread-other"
        result = self.lead_in_repo("task", "flag", "a", "claudeAgent_3", "w")
        self.assertIn("cannot change this lead state", result.stderr)
        self.assertFalse((self.codex_home("codex_a") / "started.json").exists())

    def test_task_flag_marks_a_codex_target_at_its_usage_limit_until_its_reset(self) -> None:
        weekly, idle = window(100, 1), window(20, 3.5)
        self.instance("codex", limits(weekly))
        self.instance("codex_2", limits(idle))
        self.set_tiers(["codex", "codex_2"])
        note = f"weekly headroom -14%: 100% used, resets {when(weekly)}; at its usage limit until {when(weekly)}"
        self.assertEqual(self.flag_route()[1:3], self.route(
            self.codex(self.entry("codex_2", f"weekly headroom 30%: 20% used, resets {when(idle)}")),
            self.codex(self.entry("codex", note))))

    def test_task_flag_keeps_the_place_of_a_failed_read_and_names_its_reason(self) -> None:
        busy, idle = window(40, 3.5), window(20, 3.5)
        self.instance("codex_a", limits(busy))
        self.instance("codex_b", limits(idle))
        self.set_tiers(["codex_norecord", "codex_a", "codex_b"])
        lines = self.flag_route()
        self.assertEqual(lines[1:4], self.route(
            self.codex(self.entry("codex_norecord")),
            self.codex(self.entry("codex_b", f"weekly headroom 30%: 20% used, resets {when(idle)}")),
            self.codex(self.entry("codex_a", f"weekly headroom 10%: 40% used, resets {when(busy)}"))))
        self.assertEqual([line for line in lines if line.startswith("Codex usage")], [
            f"Codex usage of codex_norecord not read: the T3 settings file {self.settings} has no record of "
            "codex_norecord. Its place in the tier order stays."])

    def test_without_a_t3_settings_file_one_line_says_so_and_the_order_stays(self) -> None:
        self.set_tiers(["codex_b", "codex_a"])
        lines = self.step_lines("dispatch")
        self.assertIn(f"Codex usage not read: no T3 settings file at {self.settings}. The tier order stays.", lines)
        self.assertIn(f"Tier 1: {self.entry('codex_b')}; {self.entry('codex_a')}", lines)
        # Tiers without a Codex target need no settings file, so no line names it.
        self.set_tiers(["claudeAgent_3"], ["claudeAgent_2"])
        self.assertFalse([line for line in self.step_lines("flag") if line.startswith("Codex usage")])


# A fake `codex` whose app server replies at once but stops slowly: it ignores SIGTERM, and its child keeps the
# pipes of the server open for 10 seconds, so the stop takes longer than the 5 s that a read allowed for it (#828).
SLOW_STOP_CODEX = r'''#!{python}
import json, signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
for line in sys.stdin:
    message = json.loads(line)
    if "id" in message:
        weekly = {"usedPercent": 20, "windowDurationMins": 10080, "resetsAt": int(time.time() + 3.5 * 86400)}
        result = {"rateLimits": {"primary": weekly}} if message["method"] == "account/rateLimits/read" else {}
        print(json.dumps({"id": message["id"], "result": result}), flush=True)
'''


class ReadTimeLimitTests(unittest.TestCase):
    """A read of an app server that does not reply ends at its time limit, and a reply that arrived counts."""

    def load(self):
        spec = importlib.util.spec_from_file_location("codex_usage", MODULE)
        codex_usage = importlib.util.module_from_spec(spec)
        # A dataclass reads its module from sys.modules while the module loads.
        sys.modules[spec.name] = codex_usage
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(codex_usage)
        return codex_usage

    def test_a_reply_that_arrived_counts_when_the_app_server_stops_slowly(self) -> None:
        codex_usage = self.load()
        codex_usage.STOP_LIMIT = 0.5
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "bin").mkdir()
            codex = folder / "bin" / "codex"
            codex.write_text(SLOW_STOP_CODEX.replace("{python}", sys.executable), encoding="utf-8")
            codex.chmod(0o755)
            home = folder / "home"
            home.mkdir()
            (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": token(5 * 3600)}}),
                                            encoding="utf-8")
            settings = folder / "t3" / "userdata" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"providerInstances": {
                "codex_a": {"driver": "codex", "config": {"homePath": str(home)}}}}), encoding="utf-8")
            env = {"PATH": f"{folder / 'bin'}{os.pathsep}{os.environ['PATH']}", "T3CODE_HOME": str(folder / "t3")}
            with mock.patch.dict(os.environ, env):
                began = time.monotonic()
                usage, lines = codex_usage.read_tiers([[target("codex_a")]], time_limit=2.0)
                spent = time.monotonic() - began
        self.assertEqual(lines, [])
        self.assertEqual(usage["codex_a"].used, 20)
        # The step waits for the stop at most STOP_LIMIT seconds after the time limit.
        self.assertLess(spent, 4)

    def test_a_read_without_a_reply_ends_at_its_time_limit(self) -> None:
        codex_usage = self.load()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "bin").mkdir()
            codex = folder / "bin" / "codex"
            codex.write_text(FAKE_CODEX.replace("{python}", sys.executable), encoding="utf-8")
            codex.chmod(0o755)
            home = folder / "home"
            home.mkdir()
            (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": token(5 * 3600)}}),
                                            encoding="utf-8")
            (home / "reply.json").write_text(json.dumps({"hang": True}), encoding="utf-8")
            path = os.environ["PATH"]
            os.environ["PATH"] = f"{folder / 'bin'}{os.pathsep}{path}"
            try:
                began = time.monotonic()
                with self.assertRaises(codex_usage.NotRead) as raised:
                    codex_usage.read_usage(str(home), time_limit=0.5)
                spent = time.monotonic() - began
            finally:
                os.environ["PATH"] = path
        self.assertEqual(str(raised.exception), "no reply within 0.5 s")
        self.assertLess(spent, 5)


if __name__ == "__main__":
    unittest.main()
