"""Test provider tier selection with temporary homes, T3 settings and fake Codex and Claude commands."""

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
import threading
import time
import unittest
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN_ROOT / "scripts" / "t3_project_lead.py"
MODULE = PLUGIN_ROOT / "scripts" / "dev_skills_lib" / "lead" / "provider_usage.py"
DAY = 24 * 3600

# A fake `codex`: `app-server` records how it started, then answers with the reply file of its Codex home. A reply
# holds a JSON-RPC "result" or "error", or "exit" (a message for stderr, then exit 1), or "hang". Its "during"
# commands run before the answer to the read, each within 10 seconds, and during.json records how each ended.
FAKE_CODEX = r'''#!{python}
import json, os, subprocess, sys, time
home = os.environ["CODEX_HOME"]
index = os.path.join(os.environ["CODEX_SQLITE_HOME"], "indexed")
if not os.path.exists(index):
    if os.path.isdir(os.path.join(home, "sessions")):
        sys.exit(1)  # Simulate a backfill that cannot finish before initialize.
    open(index, "w").close()
if not os.path.exists(os.path.join(home, "auth.json")):
    sys.exit(0)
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


# A fake `claude`: it records its arguments and its standard input. It answers the `get_usage` control request with
# reply.json of its home when that file exists, else with the limits of meters.json. A reply can be "hang".
FAKE_CLAUDE = r'''#!{python}
import json, os, sys, time
from pathlib import Path
home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
request = sys.stdin.read()
(home / "started.json").write_text(json.dumps({"args": sys.argv[1:], "stdin": request}))
assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"} & os.environ.keys()
print(json.dumps({"type": "system", "token": "private-value"}), flush=True)
if json.loads(request)["request"]["subtype"] == "get_usage":
    if (home / "reply.json").exists():
        reply = json.loads((home / "reply.json").read_text())
        if reply == "hang":
            time.sleep(60)
    else:
        limits = json.loads((home / "meters.json").read_text())
        reply = {"subtype": "success", "request_id": "1", "response": {"rate_limits": {"limits": limits}}}
    print(json.dumps({"type": "control_response", "response": reply}))
'''


def meter(kind: str, reading: dict, **scope) -> dict:
    reset = datetime.datetime.fromtimestamp(reading["resetsAt"], datetime.timezone.utc)
    return {"kind": kind, "percent": reading["usedPercent"], "resets_at": reset.isoformat().replace("+00:00", "Z"),
            "scope": scope}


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
        self.binary = bin_folder / "claude"
        self.binary.write_text(FAKE_CLAUDE.replace("{python}", sys.executable), encoding="utf-8")
        self.binary.chmod(0o755)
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
        self.write_settings()

    def write_settings(self) -> None:
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps({"providerInstances": self.records}), encoding="utf-8")

    def claude_instance(self, name: str, *meters: dict, **overrides) -> Path:
        folder = self.home / "claude-homes" / name
        folder.mkdir(parents=True)
        (folder / "meters.json").write_text(json.dumps(meters))
        record = {"driver": "claudeAgent", "usageAccess": "allowed",
                  "config": {"homePath": str(folder), "binaryPath": str(self.binary)},
                  "environment": [{"name": "CLAUDE_CODE_PLUGIN_CACHE_DIR", "value": "unused"}]}
        self.records[name] = dict(record, **overrides)
        self.write_settings()
        return folder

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
        # The plain tiers command prints the file without starting a provider.
        self.assertIn(f"Tier 1: {self.entry('codex_a')}; {self.entry('codex_b')}",
                      self.lead("tiers").stdout.splitlines())
        self.assertFalse((self.codex_home("codex_a") / "started.json").exists())
        expected = (f"Tier 1: {self.entry('codex_b', f'weekly headroom 1.60: 20% used, resets {when(idle)}')}; "
                    f"{self.entry('codex_a', f'weekly headroom 1.20: 40% used, resets {when(busy)}')}")
        for name in ("dispatch", "flag"):
            with self.subTest(step=name):
                self.assertIn(expected, self.step_lines(name))
        for instance in ("codex_a", "codex_b"):
            started = json.loads((self.codex_home(instance) / "started.json").read_text(encoding="utf-8"))
            self.assertEqual(started["args"], ["app-server"])
            # The SQLite folder of the read is a temporary folder that the read removes.
            self.assertTrue(started["sqlite"])
            self.assertFalse(Path(started["sqlite"]).exists(), started["sqlite"])

    def test_choose_takes_the_account_with_the_higher_pace_until_its_reset(self) -> None:
        # 80% of the first window has passed and 20% of the second.
        self.instance("codex_a", limits(window(95, 1.4)))
        self.instance("codex_b", limits(window(40, 5.6)))
        self.set_tiers(["codex_a", "codex_b"])
        self.assertEqual(json.loads(self.lead("tiers", "choose").stdout), target("codex_b"))

    def test_a_five_hour_window_can_stand_alone_or_lower_the_weekly_headroom(self) -> None:
        hours, busy = window(30, 4 / 24, minutes=300), window(90, 4 / 24, minutes=300)
        weekly = window(20, 3.5)
        self.instance("both", limits(weekly, busy))
        self.instance("week", limits(weekly, hours))
        self.instance("short", limits(hours))
        self.set_tiers(["both", "week", "short"])
        self.assertIn(f"Tier 1: {self.entry('short', f'5-hour headroom 1.75: 30% used, resets {when(hours)}')}; "
                      f"{self.entry('week', f'weekly headroom 1.60: 20% used, resets {when(weekly)}')}; "
                      f"{self.entry('both', f'5-hour headroom 0.25: 90% used, resets {when(busy)}')}",
                      self.step_lines("dispatch"))

    def test_expired_or_invalid_windows_neither_rank_nor_block_an_account(self) -> None:
        valid = window(20, 3.5)
        self.instance("stale", limits(window(100, -1), valid))
        self.instance("invalid", limits(window(True, 3.5), window(120, 0.1, minutes=300)))
        self.instance("absent", limits(dict(window(20, 3.5), resetsAt=None)))
        self.set_tiers(["stale", "invalid", "absent"])
        self.assertIn(f"Tier 1: {self.entry('stale', f'weekly headroom 1.60: 20% used, resets {when(valid)}')}; "
                      f"{self.entry('invalid')}; {self.entry('absent')}", self.step_lines("flag"))

    def test_an_account_at_100_percent_stays_blocked_without_a_score(self) -> None:
        self.instance("daily", limits(window(100, 0.5, minutes=1440)))
        self.instance("unknown", limits(dict(window(100, 3.5), resetsAt=None)))
        self.instance("invalid_time", limits({"usedPercent": 100, "resetsAt": 10**30}))
        self.claude_instance("session", {"kind": "session", "percent": 100})
        self.set_tiers(["daily", "unknown", "session", "invalid_time"])
        result = self.lead("tiers", "choose")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Wait for a reset", result.stdout)
        self.assertIn("at its usage limit until an unknown time", " ".join(self.step_lines("flag")))

    def test_a_tie_in_two_decimals_keeps_the_tier_order(self) -> None:
        first, second = window(30, 3.5), window(30, 3.5)
        self.instance("codex_a", limits(first))
        self.instance("codex_b", limits(second))
        self.set_tiers(["codex_a", "codex_b"])
        self.assertIn(f"Tier 1: {self.entry('codex_a', f'weekly headroom 1.40: 30% used, resets {when(first)}')}; "
                      f"{self.entry('codex_b', f'weekly headroom 1.40: 30% used, resets {when(second)}')}",
                      self.step_lines("dispatch"))

    def test_claude_and_codex_accounts_share_the_same_order_and_window_rules(self) -> None:
        self.env.update(ANTHROPIC_API_KEY="private-value", ANTHROPIC_AUTH_TOKEN="private-value",
                        CLAUDE_CODE_OAUTH_TOKEN="private-value", CLAUDE_CONFIG_DIR=str(self.home))
        idle, busy, weekly = window(30, 4 / 24), window(90, 4 / 24), window(20, 3.5)
        self.claude_instance("both", meter("weekly_all", weekly), meter("session", busy))
        self.instance("codex", limits(weekly))
        folder = self.claude_instance("short", meter("session", idle))
        self.set_tiers(["both", "codex", "short"])
        best = self.entry("short", f"5-hour headroom 1.75: 30% used, resets {when(idle)}")
        middle = self.entry("codex", f"weekly headroom 1.60: 20% used, resets {when(weekly)}")
        last = self.entry("both", f"5-hour headroom 0.25: 90% used, resets {when(busy)}")
        for step in ("dispatch", "flag"):
            result = self.lead(step)
            self.assertNotIn("private-value", result.stdout + result.stderr)
            self.assertIn(f"Tier 1: {best}; {middle}; {last}", result.stdout.splitlines())
        self.assertEqual(self.flag_route()[1:4], self.route(self.claude(best), self.codex(middle), self.claude(last)))
        started = json.loads((folder / "started.json").read_text())
        self.assertEqual(json.loads(started["stdin"]), {
            "type": "control_request", "request_id": "1", "request": {"subtype": "get_usage", "skip_behaviors": True}})
        args = started["args"]
        self.assertNotIn("/usage", args)
        self.assertEqual(args[-3:], ["--input-format", "stream-json", "-p"])
        self.assertEqual(args[args.index("--max-budget-usd") + 1], "0.01")
        for flag in ("--safe-mode", "--no-session-persistence", "--strict-mcp-config"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--tools") + 1], "")

    def test_choose_skips_only_the_family_at_a_scoped_claude_limit(self) -> None:
        self.instance("codex", limits(window(30, 3.5)))
        self.claude_instance("plan", meter("weekly_all", window(10, 3.5)),
                             meter("weekly_scoped", window(100, 2), model={"display_name": "Sonnet"}),
                             {"kind": "weekly_scoped", "percent": 100, "resets_at": None,
                              "scope": {"model": {"display_name": "Haiku"}}},
                             meter("weekly_scoped", window(100, -1), model={"display_name": "Opus"}))
        haiku = dict(target("plan"), model="claude-haiku-5-5")
        sonnet = dict(target("plan"), model="claude-sonnet-5-5[1m]")
        opus = dict(target("plan"), model="claude-opus-5-5", options={"effort": "high"})
        for models, choice in (([sonnet], target("codex")), ([haiku], target("codex")), ([sonnet, opus], opus)):
            self.assertEqual(self.lead("tiers", "set", "--default", json.dumps([[target("codex"), *models]])).returncode,
                             0)
            result = self.lead("tiers", "choose")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), choice)

    def test_denied_usage_and_login_overrides_start_no_provider(self) -> None:
        self.instance("codex", limits(window(100, 3.5)))
        self.records["codex"]["usageAccess"] = "denied"
        homes = [self.codex_home("codex"), self.claude_instance("denied", usageAccess="denied"),
                 self.claude_instance("unknown", usageAccess=None),
                 self.claude_instance("override", environment=[{"name": "ANTHROPIC_API_KEY", "value": "private"}])]
        self.set_tiers(list(self.records))
        self.step_lines("dispatch")
        self.assertEqual([home.name for home in homes if (home / "started.json").exists()], [])

    def test_an_unread_claude_target_keeps_its_place_while_the_codex_targets_change_places(self) -> None:
        busy, idle = window(90, 3.5), window(10, 3.5)
        self.instance("codex_a", limits(busy))
        self.instance("claudeAgent_2", driver="claudeAgent")
        self.instance("codex_b", limits(idle))
        self.set_tiers(["claudeAgent_3"], ["codex_a", "claudeAgent_2", "codex_b"])
        lines = self.step_lines("dispatch")
        self.assertIn(f"Tier 1: {self.entry('claudeAgent_3')}", lines)
        self.assertIn(f"Tier 2: {self.entry('codex_b', f'weekly headroom 1.80: 10% used, resets {when(idle)}')}; "
                      f"{self.entry('claudeAgent_2')}; "
                      f"{self.entry('codex_a', f'weekly headroom 0.20: 90% used, resets {when(busy)}')}", lines)
        self.assertFalse([line for line in lines if line.startswith("Codex usage")], lines)

    def test_an_instance_with_a_window_at_100_percent_is_marked_until_its_reset(self) -> None:
        weekly, hours = window(100, 1), window(100, 0.1, minutes=300)
        self.instance("codex", limits(hours, weekly))
        self.set_tiers(["codex"])
        lines = self.step_lines("flag")
        note = f"5-hour headroom 0.00: 100% used, resets {when(hours)}; at its usage limit until {when(weekly)}"
        self.assertIn(f"Tier 1: {self.entry('codex', note)}", lines)
        self.assertIn("Skip every target of an instance at its usage limit.", " ".join(lines))

    def test_t3_defaults_and_a_codex_shadow_home_give_each_instance_a_score(self) -> None:
        # T3 leaves out each setting at its default value (#1048).
        shared, own = window(20, 3.5), window(40, 3.5)
        login = json.dumps({"tokens": {"access_token": token(5 * 3600)}})
        for folder, reading in ((self.home / ".codex", shared), (self.home / "codex-shadow", own)):
            folder.mkdir()
            (folder / "auth.json").write_text(login, encoding="utf-8")
            (folder / "reply.json").write_text(json.dumps(limits(reading)), encoding="utf-8")
        weekly, hours = window(10, 3.5), window(30, 4 / 24)
        default_claude = self.home / ".claude"
        default_claude.mkdir()
        (default_claude / "meters.json").write_text(json.dumps([meter("weekly_all", weekly)]))
        self.claude_instance("claudeAgent_2", meter("session", hours))
        self.records["claudeAgent_2"]["config"].pop("binaryPath")
        self.claude_instance("claudeAgent_3", {"kind": "session", "percent": 0, "resets_at": None})
        self.records.update(
            codex={"driver": "codex"},
            codex_2={"driver": "codex", "config": {"shadowHomePath": "~/codex-shadow"}},
            claudeAgent={"driver": "claudeAgent", "usageAccess": "allowed"})
        self.write_settings()
        self.set_tiers(["codex_2", "claudeAgent_3", "codex", "claudeAgent", "claudeAgent_2"])
        for step in ("dispatch", "flag"):
            lines = self.step_lines(step)
            self.assertIn(
                f"Tier 1: {self.entry('claudeAgent_3', '5-hour headroom 2.00: 0% used, not started')}; "
                f"{self.entry('claudeAgent', f'weekly headroom 1.80: 10% used, resets {when(weekly)}')}; "
                f"{self.entry('claudeAgent_2', f'5-hour headroom 1.75: 30% used, resets {when(hours)}')}; "
                f"{self.entry('codex', f'weekly headroom 1.60: 20% used, resets {when(shared)}')}; "
                f"{self.entry('codex_2', f'weekly headroom 1.20: 40% used, resets {when(own)}')}", lines)
            self.assertFalse([line for line in lines if " usage of " in line], lines)
        result = self.lead("tiers", "choose")
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout), target("claudeAgent_3"))

    def test_a_claude_code_home_that_cannot_be_used_names_its_field(self) -> None:
        self.claude_instance("relative", meter("weekly_all", window(10, 3.5)))
        self.records["relative"]["config"]["homePath"] = "claude-homes/relative"
        self.claude_instance("garbled", meter("weekly_all", window(10, 3.5)), config="garbled")
        self.set_tiers(["relative", "garbled"])
        lines = [line for line in self.step_lines("dispatch") if " usage of " in line]
        self.assertEqual(lines, [
            "Claude Code usage of relative not read: the homePath claude-homes/relative is not an absolute path. "
            "Its place in the tier order stays.",
            "Claude Code usage of garbled not read: the config is not an object. Its place in the tier order stays."])

    def test_a_claude_reply_without_limits_keeps_the_place_of_the_account(self) -> None:
        busy, idle = window(40, 3.5), window(20, 3.5)
        self.claude_instance("busy", meter("weekly_all", busy))
        replies = {"refused": {"subtype": "error", "request_id": "1", "error": "private-value"},
                   "empty": {"subtype": "success", "request_id": "1", "response": {"rate_limits": None}}}
        for name, reply in replies.items():
            (self.claude_instance(name) / "reply.json").write_text(json.dumps(reply))
        self.claude_instance("idle", meter("weekly_all", idle))
        self.set_tiers(["busy", "refused", "empty", "idle"])
        lines = self.step_lines("dispatch")
        self.assertEqual([line for line in lines if " usage of " in line], [
            f"Claude Code usage of {name} not read: no structured usage report. Its place in the tier order stays."
            for name in replies])
        self.assertIn(f"Tier 1: {self.entry('idle', f'weekly headroom 1.60: 20% used, resets {when(idle)}')}; "
                      f"{self.entry('refused')}; {self.entry('empty')}; "
                      f"{self.entry('busy', f'weekly headroom 1.20: 40% used, resets {when(busy)}')}", lines)
        self.assertNotIn("private-value", " ".join(lines))

    def test_each_failed_read_keeps_the_place_and_names_its_reason(self) -> None:
        idle = window(10, 3.5)
        self.instance("codex_ok", limits(idle))
        self.instance("codex_defaulthome", limits(idle), home=None)
        self.instance("codex_relative", limits(idle), home="codex-homes/relative")
        self.instance("codex_garbled", limits(idle))
        self.records["codex_garbled"]["config"] = "garbled"
        self.instance("codex_expiring", limits(idle), token_hours=0.5)
        self.instance("codex_nologin", limits(idle), token_hours=None)
        self.instance("codex_sandboxed", {"exit": "private error details"})
        self.instance("codex_apikey", {"error": {"code": -32600,
                                                 "message": "private login details"}})
        self.instance("codex_daily", limits(window(10, 0.5, minutes=1440)))
        self.instance("codex_noreset", limits(dict(window(10, 3.5), resetsAt=None)))
        names = ["codex_norecord", "codex_defaulthome", "codex_relative", "codex_garbled", "codex_expiring",
                 "codex_nologin", "codex_sandboxed", "codex_apikey", "codex_daily", "codex_noreset", "codex_ok"]
        self.set_tiers(names)
        lines = self.step_lines("dispatch")
        failed = [self.entry(name) for name in names[:-1]]
        self.assertIn(f"Tier 1: {'; '.join(failed)}; "
                      f"{self.entry('codex_ok', f'weekly headroom 1.80: 10% used, resets {when(idle)}')}", lines)
        home = self.codex_home
        expected = [
            f"Codex usage of codex_norecord not read: the T3 settings file {self.settings} has no record of "
            "codex_norecord. Its place in the tier order stays.",
            # Without homePath, the read uses the default home, which has no login here.
            f"Codex usage of codex_defaulthome not read: cannot read the expiry of the access token in "
            f"{self.home / '.codex' / 'auth.json'}. Its place in the tier order stays.",
            f"Codex usage of codex_relative not read: the homePath codex-homes/relative of codex_relative in "
            f"{self.settings} is not an absolute path. Its place in the tier order stays.",
            f"Codex usage of codex_garbled not read: the config of codex_garbled in {self.settings} is not an "
            "object. Its place in the tier order stays.",
            "Codex usage of codex_expiring not read: the access token expires within 1 hour, and a read then could "
            "refresh the login. Its place in the tier order stays.",
            f"Codex usage of codex_nologin not read: cannot read the expiry of the access token in "
            f"{home('codex_nologin') / 'auth.json'}. Its place in the tier order stays.",
            "Codex usage of codex_sandboxed not read: codex app-server ended before it replied; the lead's commands "
            f"need write access to {home('codex_sandboxed')} and the host chatgpt.com. Its place in the tier order stays.",
            "Codex usage of codex_apikey not read: codex app-server error -32600. Its place in the tier order stays.",
            "Codex usage of codex_daily: no 5-hour or weekly window, so its place in the tier order stays.",
            "Codex usage of codex_noreset: the weekly window has no reset time, so its place in the tier order "
            "stays.",
        ]
        self.assertEqual([line for line in lines if line.startswith("Codex usage")], expected)
        # The token guard stops the read before the app server starts.
        for name in ("codex_expiring", "codex_nologin"):
            self.assertFalse((home(name) / "started.json").exists(), name)

    # task flag lists the Codex targets of the flag route by the same rules (#784).

    def lead_in_repo(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run the lead script in a Git repository of the test, which holds the lead state."""
        repo = self.home / "repo"
        if not repo.exists():
            repo.mkdir()
            self.env.update(T3CODE_THREAD_ID="thread-lead", T3_PROJECT_LEAD_STATE_DIR=str(self.home / "sessions"),
                            GIT_CONFIG_GLOBAL=str(self.home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                            GIT_CEILING_DIRECTORIES=str(self.home), T3CODE_CLI_PATH=str(self.home / "no-t3"))
            subprocess.run(["git", "init", "-q"], cwd=repo, env=self.env, check=True)
        return self.lead(*args, cwd=repo)

    def ok_in_repo(self, *args: str) -> list[str]:
        result = self.lead_in_repo(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def started(self) -> None:
        """Start task a with worker 1 in a new lead state."""
        self.ok_in_repo("init", "demo")
        self.ok_in_repo("task", "add", "a", "Task a")
        self.ok_in_repo("task", "start", "a", worker_link(1), "--worktree", "/wt/a1")

    def flag_route(self, instance: str = "claudeAgent_3", worker: int = 1, model: str = "w") -> list[str]:
        """Start task a, or give it worker `worker`, flag that worker on `instance` and `model`, and return the route
        lines. The targets of the tiers run model m, so a flag on model w keeps each of them in the route."""
        if worker == 1:
            self.started()
        else:
            self.ok_in_repo("task", "worker", "a", worker_link(worker), "--worktree", f"/wt/a{worker}")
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
            self.codex(self.entry("codex_first", f"weekly headroom 1.10: 45% used, resets {when(full)}")),
            self.codex(self.entry("codex_b", f"weekly headroom 1.60: 20% used, resets {when(idle)}")),
            self.claude(self.entry("claudeAgent_2")),
            self.codex(self.entry("codex_a", f"weekly headroom 1.20: 40% used, resets {when(busy)}")),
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
            self.codex(self.entry("night-shift", f"weekly headroom 1.60: 20% used, resets {when(idle)}")),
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
            self.entry("codex_a", f"weekly headroom 1.60: 20% used, resets {when(idle)}")))[0])

    def test_task_flag_refuses_a_flag_when_the_worker_changes_during_the_usage_read(self) -> None:
        self.instance("codex_a", limits(window(20, 3.5)))
        self.set_tiers(["codex_a"])
        self.started()
        self.during("codex_a", ["task", "worker", "a", worker_link(2), "--worktree", "/wt/a2"])
        result = self.lead_in_repo("task", "flag", "a", "claudeAgent_3", "w")
        self.assertEqual(self.ended("codex_a"), [0])
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"the worker of a changed during the usage read, from {worker_link(1)} to "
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
        note = f"weekly headroom 0.00: 100% used, resets {when(weekly)}; at its usage limit until {when(weekly)}"
        self.assertEqual(self.flag_route()[1:3], self.route(
            self.codex(self.entry("codex_2", f"weekly headroom 1.60: 20% used, resets {when(idle)}")),
            self.codex(self.entry("codex", note))))

    def test_task_flag_keeps_the_place_of_a_failed_read_and_names_its_reason(self) -> None:
        busy, idle = window(40, 3.5), window(20, 3.5)
        self.instance("codex_a", limits(busy))
        self.instance("codex_b", limits(idle))
        self.set_tiers(["codex_norecord", "codex_a", "codex_b"])
        lines = self.flag_route()
        self.assertEqual(lines[1:4], self.route(
            self.codex(self.entry("codex_norecord")),
            self.codex(self.entry("codex_b", f"weekly headroom 1.60: 20% used, resets {when(idle)}")),
            self.codex(self.entry("codex_a", f"weekly headroom 1.20: 40% used, resets {when(busy)}"))))
        self.assertEqual([line for line in lines if line.startswith("Codex usage")], [
            f"Codex usage of codex_norecord not read: the T3 settings file {self.settings} has no record of "
            "codex_norecord. Its place in the tier order stays."])

    def test_large_session_histories_do_not_stop_usage_based_choice(self) -> None:
        for name, used in (("codex", 80), ("codex_2", 20)):
            self.instance(name, limits(window(used, 3.5)))
            (self.codex_home(name) / "sessions").mkdir()
        self.set_tiers(["codex", "codex_2"])
        self.started()
        choice = self.lead_in_repo("tiers", "choose", "--task", "a")
        self.assertNotIn("not read", choice.stderr)
        self.assertEqual(json.loads(choice.stdout), target("codex_2"))

    def test_a_second_choice_in_a_lead_state_starts_no_app_server(self) -> None:
        self.instance("codex_a", limits(window(20, 3.5)))
        self.set_tiers(["codex_a"])
        self.started()
        for reused in (False, True):
            choice = self.lead_in_repo("tiers", "choose", "--task", "a")
            self.assertEqual(json.loads(choice.stdout), target("codex_a"))
            self.assertEqual("Usage reused" in choice.stderr, reused, choice.stderr)
            self.assertEqual((self.codex_home("codex_a") / "started.json").exists(), not reused)
            (self.codex_home("codex_a") / "started.json").unlink(missing_ok=True)

    # The usage setting of an instance decides over T3's usageAccess (ADR 0008).

    def setting_file(self) -> Path:
        return self.home / ".config" / "cc-toolkit" / "t3-project-lead" / "usage-setting.json"

    def usage(self, *args: str) -> list[str]:
        result = self.lead("tiers", "usage", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def two_accounts(self, **access: str) -> None:
        """Add codex_a, 40% used, and codex_b, 20% used, with the T3 usage access of each in `access`."""
        for name, used in (("codex_a", 40), ("codex_b", 20)):
            self.instance(name, limits(window(used, 3.5)))
            if name in access:
                self.records[name]["usageAccess"] = access[name]
        self.write_settings()
        self.set_tiers(["codex_a", "codex_b"])

    def choose(self, *args: str) -> tuple[str, str]:
        """Return the instance that tiers choose takes, and its notes."""
        result = self.lead_in_repo("tiers", "choose", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["providerInstanceId"], result.stderr

    def read_homes(self) -> list[str]:
        """Return the Codex homes that a usage read started an app server for, and forget them."""
        found = sorted((self.home / "codex-homes").glob("*/started.json"))
        for path in found:
            path.unlink()
        return [path.parent.name for path in found]

    def test_an_allow_reads_only_its_own_account_when_t3_denies_the_usage(self) -> None:
        self.two_accounts(codex_a="denied", codex_b="denied")
        chosen, notes = self.choose()
        self.assertEqual((chosen, self.read_homes()), ("codex_a", []))
        for name in ("codex_a", "codex_b"):
            self.assertIn(f'Codex usage of {name} not read: T3 usageAccess is "denied", and the usage setting is '
                          "inherit. Its place in the tier order stays.", notes)
        self.usage("allow", "codex_b")
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), ["codex_b"])
        self.assertIn("Codex usage of codex_a not read: T3 usageAccess", notes)
        self.assertNotIn("codex_b not read", notes)
        self.usage("allow", "codex_a")
        self.assertEqual((self.choose()[0], self.read_homes()), ("codex_b", ["codex_a", "codex_b"]))

    def test_a_deny_stops_the_read_that_t3_allows_on_each_scheduling_path(self) -> None:
        self.two_accounts(codex_b="allowed")
        self.claude_instance("plan", meter("weekly_all", window(30, 3.5)))
        self.set_tiers(["codex_a", "codex_b", "plan"])
        self.usage("deny", "codex_b")
        refused = ("Codex usage of codex_b not read: the usage setting of codex_b is deny. Its place in the tier "
                   "order stays.")
        chosen, notes = self.choose()
        # The deny leaves the other Codex account and the Claude Code account with their scores.
        self.assertEqual(chosen, "plan")
        self.assertIn(refused, notes)
        for step in ("dispatch", "flag"):
            lines = self.step_lines(step)
            self.assertIn(refused, lines)
            self.assertRegex(" ".join(lines), r'Tier 1: \{"providerInstanceId": "plan", "model": "m"\} \(weekly .*'
                                              r'"codex_b", "model": "m"\}; \{"providerInstanceId": "codex_a"')
        self.assertIn(refused, self.flag_route())
        self.assertEqual(self.read_homes(), ["codex_a"])
        # Without its setting, the instance follows T3 again. The change of the file drops each kept Codex reading.
        self.usage("inherit", "codex_b")
        self.assertEqual((self.choose()[0], self.read_homes()), ("codex_b", ["codex_a", "codex_b"]))

    def test_an_allow_ends_when_the_instance_gets_another_login(self) -> None:
        self.two_accounts(codex_a="denied", codex_b="denied")
        self.usage("allow", "codex_a")
        self.records["codex_a"]["config"] = {"shadowHomePath": str(self.codex_home("codex_b"))}
        self.write_settings()
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), [])
        self.assertIn('Codex usage of codex_a not read: T3 usageAccess is "denied", and the allow counts only for '
                      "the login from its choice.", notes)

    def test_a_deny_stops_each_instance_with_the_same_login(self) -> None:
        self.two_accounts()
        # A shadow home can link to the login of another home.
        shadow = self.home / "codex-homes" / "shadow"
        shadow.mkdir()
        (shadow / "auth.json").symlink_to(self.codex_home("codex_a") / "auth.json")
        self.records["codex_c"] = {"driver": "codex", "config": {"shadowHomePath": str(shadow)}}
        self.write_settings()
        self.usage("allow", "codex_c")
        self.usage("deny", "codex_a")
        self.set_tiers(["codex_c", "codex_a", "codex_b"])
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), ["codex_b"])
        self.assertIn("Codex usage of codex_c not read: the usage setting of codex_a is deny, and it covers the "
                      "login of codex_c.", notes)
        # A new home of the denied instance stays denied.
        self.records["codex_a"]["config"] = {"homePath": str(self.codex_home("codex_b"))}
        self.write_settings()
        self.assertIn("codex_a not read: the usage setting of codex_a is deny.", self.choose()[1])

    def test_an_allow_reads_the_shadow_home_and_keeps_the_token_check(self) -> None:
        self.instance("codex", limits(window(20, 3.5)))
        self.instance("codex_old", limits(window(20, 3.5)), token_hours=0.5)
        self.records["codex"]["config"] = {"homePath": str(self.home / "no-home"),
                                           "shadowHomePath": str(self.codex_home("codex"))}
        for name in ("codex", "codex_old"):
            self.records[name]["usageAccess"] = "denied"
        self.write_settings()
        self.set_tiers(["codex", "codex_old"])
        for name in ("codex", "codex_old"):
            self.usage("allow", name)
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), ["codex"])
        self.assertIn("codex_old not read: the access token expires within 1 hour", notes)

    def test_a_settings_file_that_is_not_valid_stops_each_codex_read_only(self) -> None:
        self.two_accounts()
        # The Claude Code accounts still exchange places by their scores.
        self.claude_instance("busy", meter("weekly_all", window(30, 3.5)))
        self.claude_instance("idle", meter("weekly_all", window(10, 3.5)))
        self.set_tiers(["busy", "codex_a", "codex_b", "idle"])
        self.usage("deny", "codex_a")
        entry = {"setting": "deny", "home": "/home", "login": "/home/auth.json"}
        content = [json.dumps({"instances": {"codex_a": dict(entry, **change)}}) for change in (
            {"setting": "Deny"}, {"setting": ["deny"]}, {"login": "login"}, {"login": "/home/"}, {"home": "/x\0"},
            {"home": "/\ud800"}, {"note": "x"})]
        double = json.dumps(entry)
        content += ["{", "[]", "{}", json.dumps({"instances": [], "x": 1}), json.dumps({"instances": {"a": "deny"}}),
                    "[" * 200_000, f'{{"instances": {{"codex_a": {double}, "codex_a": {double}}}}}']
        path = self.setting_file()

        def check() -> None:
            chosen, notes = self.choose()
            self.assertEqual((chosen, self.read_homes()), ("idle", []))
            for name in ("codex_a", "codex_b"):
                self.assertIn(f"Codex usage of {name} not read: the usage settings file {path} is not valid: ", notes)
            refused = self.lead("tiers", "usage", "allow", "codex_a")
            self.assertEqual(refused.returncode, 1)
            self.assertIn("is not valid", refused.stderr)

        for text in content:
            with self.subTest(content=text[:80]):
                path.write_text(text, encoding="utf-8")
                check()
                self.assertEqual(path.read_text(encoding="utf-8"), text)
        self.assertIn("codex_a: T3 usageAccess \"allowed\"; usage setting unknown; not read: ", " ".join(self.usage()))
        with self.subTest(content="a link without its target"):
            path.unlink()
            path.symlink_to(self.home / "gone.json")
            check()

    def test_a_deny_follows_its_instance_to_a_moved_home(self) -> None:
        self.two_accounts()
        home = self.codex_home("codex_a")
        self.records["codex_c"] = {"driver": "codex", "config": {"homePath": str(home)}}
        self.write_settings()
        self.set_tiers(["codex_a", "codex_c"])
        self.usage("deny", "codex_a")
        moved = home.rename(home.with_name("moved"))
        for name in ("codex_a", "codex_c"):
            self.records[name]["config"] = {"homePath": str(moved)}
        self.write_settings()
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), [])
        self.assertIn("codex_c not read: the usage setting of codex_a is deny", notes)

    def test_an_allow_does_not_follow_a_link_to_another_login(self) -> None:
        self.two_accounts(codex_a="denied")
        self.usage("allow", "codex_a")
        home = self.codex_home("codex_a")
        home.rename(home.with_name("old"))
        home.symlink_to(self.codex_home("codex_b"))
        self.set_tiers(["codex_a"])
        _, notes = self.choose()
        self.assertEqual(self.read_homes(), [])
        self.assertIn("the allow counts only for the login from its choice", notes)

    def test_an_unusable_home_is_named_with_and_without_a_setting(self) -> None:
        self.two_accounts(codex_b="denied")
        self.usage("allow", "codex_b")
        for home, reason in (("codex-homes/x", "is not an absolute path"), ("/x\0", "is not a usable path")):
            for name in ("codex_a", "codex_b"):
                self.records[name]["config"] = {"homePath": home}
            self.write_settings()
            notes = self.choose()[1].splitlines()
            shown = self.usage()
            for name in ("codex_a", "codex_b"):
                with self.subTest(home=home, instance=name):
                    self.assertTrue([line for line in notes
                                     if f"usage of {name} not read" in line and reason in line], notes)
                    self.assertTrue([line for line in shown if line.startswith(f"{name}:") and reason in line], shown)

    def test_tiers_usage_sets_clears_and_shows_each_setting_without_a_read(self) -> None:
        self.two_accounts(codex_a="denied")
        self.claude_instance("plan")
        path = f"Usage settings file: {self.setting_file()}"
        inherited = ['codex_a: T3 usageAccess "denied"; usage setting inherit; not read: T3 usageAccess is "denied", '
                     "and the usage setting is inherit",
                     'codex_b: T3 usageAccess "allowed"; usage setting inherit; may be read']
        self.assertEqual(self.usage(), [path, *inherited])
        self.assertFalse(self.setting_file().exists())
        self.usage("allow", "codex_a")
        self.assertEqual(self.usage("deny", "codex_b"), [
            path, 'codex_a: T3 usageAccess "denied"; usage setting allow; may be read',
            'codex_b: T3 usageAccess "allowed"; usage setting deny; not read: the usage setting of codex_b is deny'])
        # The setting of an instance that T3 no longer has can be cleared.
        del self.records["codex_b"]
        self.write_settings()
        self.assertEqual(self.usage()[2], "codex_b: no Codex instance in T3; usage setting deny")
        self.usage("inherit", "codex_b")
        self.assertEqual(self.usage("inherit", "codex_a"), [path, inherited[0]])
        for args, reason in ((("allow", "plan"), "plan is no Codex instance"), (("deny", "other"), "other is no Codex"),
                             (("allow",), "name the instance")):
            refused = self.lead("tiers", "usage", *args)
            self.assertEqual(refused.returncode, 1, refused.stdout)
            self.assertIn(reason, refused.stderr)
        self.assertEqual(self.read_homes(), [])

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

    def setUp(self) -> None:
        # The reader takes the usage settings of the home folder, so no test reads those of the user.
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patch = mock.patch.dict(os.environ, HOME=temp.name)
        patch.start()
        self.addCleanup(patch.stop)

    def load(self):
        spec = importlib.util.spec_from_file_location("provider_usage", MODULE)
        provider_usage = importlib.util.module_from_spec(spec)
        # A dataclass reads its module from sys.modules while the module loads.
        sys.modules[spec.name] = provider_usage
        self.addCleanup(sys.modules.pop, spec.name, None)
        with mock.patch.object(sys, "path", [str(MODULE.parents[2]), *sys.path]):
            spec.loader.exec_module(provider_usage)
        return provider_usage

    def test_a_reply_that_arrived_counts_when_the_app_server_stops_slowly(self) -> None:
        provider_usage = self.load()
        provider_usage.STOP_LIMIT = 0.5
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
                usage, lines = provider_usage.read_tiers([[target("codex_a")]], time_limit=2.0)
                spent = time.monotonic() - began
        self.assertEqual(lines, [])
        self.assertEqual(usage["codex_a"].used, 20)
        # The step waits for the stop at most STOP_LIMIT seconds after the time limit.
        self.assertLess(spent, 4)

    def test_a_stalled_database_start_keeps_the_instance_in_place(self) -> None:
        provider_usage = self.load()
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / "sessions").mkdir()
            (home / "auth.json").write_text(json.dumps({"tokens": {"access_token": token(5 * 3600)}}))
            codex = home / "codex"
            codex.write_text(f"#!{sys.executable}\nimport os, time\n"
                             "if not os.path.exists(os.path.join(os.environ['CODEX_HOME'], 'auth.json')):\n"
                             "    time.sleep(60)\n")
            codex.chmod(0o755)
            (home / "userdata").mkdir()
            record = {"driver": "codex", "config": {"homePath": temp}}
            (home / "userdata/settings.json").write_text(json.dumps({"providerInstances": {"codex": record}}))
            with mock.patch.dict(os.environ, PATH=temp, T3CODE_HOME=temp):
                usage, lines = provider_usage.read_tiers([[target("codex")]], time_limit=0.5)
        self.assertEqual(usage, {})
        self.assertEqual(lines, ["Codex usage of codex not read: no reply within 0.5 s. "
                                 "Its place in the tier order stays."])

    def test_a_silent_claude_read_ends_at_its_time_limit_and_keeps_the_place(self) -> None:
        provider_usage = self.load()
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            claude = home / "claude"
            claude.write_text(FAKE_CLAUDE.replace("{python}", sys.executable), encoding="utf-8")
            claude.chmod(0o755)
            (home / "reply.json").write_text(json.dumps("hang"))
            (home / "userdata").mkdir()
            record = {"driver": "claudeAgent", "usageAccess": "allowed", "config": {"homePath": temp}}
            (home / "userdata/settings.json").write_text(json.dumps({"providerInstances": {"silent": record}}))
            tier = [target(name) for name in ("busy", "silent", "idle")]
            with mock.patch.dict(os.environ, PATH=temp, T3CODE_HOME=temp):
                began = time.monotonic()
                usage, lines = provider_usage.read_tiers([tier], time_limit=0.5)
                spent = time.monotonic() - began
        self.assertEqual(usage, {})
        self.assertEqual(lines, ["Claude Code usage of silent not read: no reply within 0.5 s. "
                                 "Its place in the tier order stays."])
        self.assertLess(spent, 5)
        usage.update(busy=provider_usage.Usage(score=1.2), idle=provider_usage.Usage(score=1.6))
        self.assertEqual([entry["providerInstanceId"] for entry in provider_usage.order(tier, usage)],
                         ["idle", "silent", "busy"])

    def test_a_read_without_a_reply_ends_at_its_time_limit(self) -> None:
        provider_usage = self.load()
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
                with self.assertRaises(provider_usage.NotRead) as raised:
                    provider_usage.read_usage(str(home), time_limit=0.5)
                spent = time.monotonic() - began
            finally:
                os.environ["PATH"] = path
        self.assertEqual(str(raised.exception), "no reply within 0.5 s")
        self.assertLess(spent, 5)

    def read_two_codex_targets(self, provider_usage, seconds: list, time_limit: float):
        """Run read_tiers on `codex` and `codex_2` with a fake read that takes the next of `seconds` for each read.
        Return the usage, the lines, and the most reads that ran at once."""
        running, most = [], []

        def fake_read(home: str, time_limit: float, keep=None):
            running.append(home)
            most.append(len(running))
            time.sleep(seconds.pop(0))
            running.remove(home)
            return provider_usage.Usage(score=1.2, used=20, resets=int(time.time() + 3600), window="weekly")

        with tempfile.TemporaryDirectory() as temp:
            settings = Path(temp) / "userdata" / "settings.json"
            settings.parent.mkdir(parents=True)
            settings.write_text(json.dumps({"providerInstances": {
                "codex": {"driver": "codex", "config": {"homePath": str(Path(temp) / "codex")}},
                "codex_2": {"driver": "codex", "config": {"shadowHomePath": str(Path(temp) / "codex-2")}}}}),
                encoding="utf-8")
            with mock.patch.dict(os.environ, {"T3CODE_HOME": temp}), \
                    mock.patch.object(provider_usage, "read_usage", fake_read):
                usage, lines = provider_usage.read_tiers([[target("codex"), target("codex_2")]], time_limit)
        return usage, lines, max(most)

    def test_the_codex_reads_of_a_step_run_one_after_the_other(self) -> None:
        # Two app servers at once, one on a shadow home that shares files with ~/.codex, both gave no reply (#1141).
        usage, lines, most = self.read_two_codex_targets(self.load(), [0.3, 0.3], 2.0)
        self.assertEqual(lines, [])
        self.assertEqual(sorted(usage), ["codex", "codex_2"])
        self.assertEqual(most, 1)

    def test_each_codex_read_gets_its_time_limit_and_its_stop_margin(self) -> None:
        provider_usage = self.load()
        provider_usage.STOP_LIMIT = 0.3
        # Each read takes longer than its time limit of 0.3 s, but less than its time limit and its stop margin.
        usage, lines, _ = self.read_two_codex_targets(provider_usage, [0.5, 0.5], 0.3)
        self.assertEqual(lines, [])
        self.assertEqual(sorted(usage), ["codex", "codex_2"])

    def test_a_codex_read_that_gets_no_turn_says_that_it_did_not_start(self) -> None:
        provider_usage = self.load()
        provider_usage.STOP_LIMIT = 0.1
        # The first read does not end within the step, so the second read never starts an app server.
        usage, lines, _ = self.read_two_codex_targets(provider_usage, [1.5, 0.1], 0.2)
        self.assertEqual(usage, {})
        self.assertEqual(len(lines), 2)
        self.assertEqual(sum("no reply within 0.2 s" in line for line in lines), 1)
        self.assertEqual(sum(provider_usage.NOT_STARTED in line for line in lines), 1)


class ScoreTests(unittest.TestCase):
    """The score of made-up readings, each given as percent of the window passed and percent of the limit used."""

    load = ReadTimeLimitTests.load

    def score(self, weekly: tuple | None = None, hours: tuple | None = None) -> float | None:
        now = 1_800_000_000
        windows = [{"usedPercent": used, "windowDurationMins": minutes,
                    "resetsAt": now + minutes * 60 * (100 - passed) // 100}
                   for minutes, (passed, used) in ((10080, weekly or (100, 0)), (300, hours or (100, 0)))]
        # A window with 100% passed is at its reset time, so it gives no score.
        return self.load().usage_of(limits(*windows)["result"], now).score

    def test_a_weekly_window_scores_limit_left_over_time_left(self) -> None:
        for reading, score in (((80, 95), 0.25), ((20, 40), 0.75), ((85, 30), 4.67), ((10, 5), 1.06),
                               ((13, 27), 0.84), ((67, 84), 0.48)):
            with self.subTest(reading=reading):
                self.assertEqual(self.score(weekly=reading), score)

    def test_a_five_hour_window_counts_twice(self) -> None:
        for reading, score in (((0, 0), 2.0), ((20, 50), 1.25), ((20, 70), 0.75)):
            with self.subTest(reading=reading):
                self.assertEqual(self.score(hours=reading), score)

    def test_the_lower_of_the_weekly_and_the_weighted_five_hour_score_counts(self) -> None:
        self.assertEqual(self.score(weekly=(50, 25), hours=(0, 0)), 1.5)
        self.assertEqual(self.score(weekly=(50, 25), hours=(20, 70)), 0.75)

    def test_a_window_at_its_reset_time_gives_no_score(self) -> None:
        self.assertIsNone(self.score())


class ReuseTests(unittest.TestCase):
    """Reads with a lead state folder reuse each reading for 5 minutes (#1163)."""

    load = ReadTimeLimitTests.load

    def setUp(self) -> None:
        self.provider_usage = self.load()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.folder = self.temp / "lead"
        self.folder.mkdir()
        self.records = {name: {"driver": "codex", "config": {"homePath": str(self.temp / name)}}
                        for name in ("codex", "codex_2")}
        self.write_settings()
        self.reads: list[str] = []
        self.replies = {"codex": self.weekly(), "codex_2": self.provider_usage.NotRead("no reply within 20 s")}
        for patch in (mock.patch.dict(os.environ, {"T3CODE_HOME": str(self.temp), "HOME": str(self.temp)}),
                      mock.patch.object(self.provider_usage, "read_usage", self.fake_read)):
            patch.start()
            self.addCleanup(patch.stop)

    def weekly(self, resets_in: float = 3600):
        return self.provider_usage.Usage(score=1.2, used=20, resets=int(time.time() + resets_in), window="weekly")

    def write_settings(self) -> None:
        settings = self.temp / "userdata" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"providerInstances": self.records}), encoding="utf-8")

    def fake_read(self, home: str, time_limit: float, keep=None):
        name = Path(home).name
        self.reads.append(name)
        time.sleep(0.2)
        if isinstance(self.replies[name], Exception):
            raise self.replies[name]
        return self.replies[name]

    def call(self, folder: Path | None = None):
        return self.provider_usage.read_tiers([[target("codex"), target("codex_2")]], 2.0,
                                              folder=str(folder) if folder else None)

    def read(self, later: float = 0):
        real = time.time
        with mock.patch("time.time", lambda: real() + later):
            return self.call(self.folder)

    def test_a_second_read_reuses_each_reading_and_names_its_age(self) -> None:
        usage, lines = self.read()
        self.assertEqual(self.reads, ["codex", "codex_2"])
        failed = "Codex usage of codex_2 not read: no reply within 20 s. Its place in the tier order stays."
        self.assertEqual(lines, [failed])
        # Neither the reading nor the failed read of the slow instance runs again, and the result is the same.
        again, lines = self.read(later=60)
        self.assertEqual(self.reads, ["codex", "codex_2"])
        self.assertEqual(again, usage)
        self.assertEqual(lines[0], failed)
        self.assertRegex(lines[1], r"^Usage reused from reads within the last 5 min: codex \(6\d s old\), "
                                   r"codex_2 \(6\d s old\)\.$")

    def test_an_old_reading_a_changed_record_or_a_passed_reset_is_read_again(self) -> None:
        self.replies["codex"] = self.weekly(resets_in=30)
        self.read()
        self.read(later=60)
        self.assertEqual(self.reads, ["codex", "codex_2", "codex"])
        self.replies["codex"] = self.weekly()
        self.records["codex_2"]["usageAccess"] = "allowed"
        self.write_settings()
        self.read(later=60)
        self.assertEqual(self.reads[3:], ["codex", "codex_2"])
        self.read(later=361)
        self.assertEqual(self.reads[5:], ["codex", "codex_2"])

    def set_usage(self, **settings: str) -> None:
        """Write the usage settings `settings`, by instance; an instance without one inherits."""
        path = self.temp / ".config" / "cc-toolkit" / "t3-project-lead" / "usage-setting.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"instances": {
            name: {"setting": setting, "home": os.path.realpath(self.temp / name),
                   "login": os.path.realpath(self.temp / name / "auth.json")}
            for name, setting in settings.items()}}), encoding="utf-8")

    def set_access(self, access: str) -> None:
        for record in self.records.values():
            record["usageAccess"] = access
        self.write_settings()

    def test_a_deny_drops_the_kept_usage_and_the_kept_failure(self) -> None:
        self.replies["codex"] = self.provider_usage.Usage(score=0.0, used=100, at_limit=True)
        self.assertTrue(self.read()[0]["codex"].at_limit)
        self.set_usage(codex="deny", codex_2="deny")
        usage, lines = self.read(later=60)
        self.assertEqual(usage, {})
        self.assertEqual(lines, [f"Codex usage of {name} not read: the usage setting of {name} is deny. Its place in "
                                 "the tier order stays." for name in ("codex", "codex_2")])
        self.assertEqual(json.loads((self.folder / "usage.json").read_text(encoding="utf-8")), {})
        self.assertEqual(self.reads, ["codex", "codex_2"])
        # The refusals are not kept, so both accounts are read when the user clears the deny.
        self.set_usage()
        self.assertIn("codex", self.read(later=60)[0])
        self.assertEqual(self.reads[2:], ["codex", "codex_2"])

    def test_an_allow_replaces_a_t3_refusal_at_the_next_call_for_its_account_only(self) -> None:
        self.set_access("denied")
        self.assertEqual(self.read()[0], {})
        self.set_usage(codex="allow")
        usage, lines = self.read(later=60)
        self.assertEqual((sorted(usage), self.reads), (["codex"], ["codex"]))
        self.assertEqual(lines, ['Codex usage of codex_2 not read: T3 usageAccess is "denied", and the usage setting '
                                 "is inherit. Its place in the tier order stays."])
        # Without the allow, the kept usage has no effect.
        self.set_usage()
        self.assertEqual(self.read(later=60)[0], {})
        self.assertEqual(self.reads, ["codex"])

    def test_each_change_of_the_setting_drops_the_kept_failure_of_its_account(self) -> None:
        # The time of the later reads is after each change of the file, so only the setting itself differs.
        self.read()
        self.set_usage(codex_2="allow")
        self.read(later=60)
        self.set_usage()
        self.read(later=60)
        self.assertEqual(self.reads, ["codex", "codex_2"] * 2 + ["codex_2"])

    def test_a_setting_that_changes_and_changes_back_drops_the_kept_readings(self) -> None:
        self.read()
        self.set_usage(codex="deny", codex_2="deny")
        self.set_usage()
        self.read()
        self.assertEqual(self.reads, ["codex", "codex_2"] * 2)

    def test_a_t3_refusal_drops_the_kept_usage(self) -> None:
        self.read()
        self.set_access("denied")
        self.assertEqual(self.read(later=60)[0], {})
        self.set_access("allowed")
        self.read(later=60)
        self.assertEqual(self.reads, ["codex", "codex_2", "codex", "codex_2"])

    def test_a_call_that_waits_for_the_lock_obeys_a_deny_from_its_wait(self) -> None:
        self.read()
        results = []
        with self.provider_usage.jsonstate.locked(str(self.folder), "usage.lock"):
            thread = threading.Thread(target=lambda: results.append(self.call(self.folder)))
            thread.start()
            time.sleep(0.2)
            self.set_usage(codex="deny")
        thread.join()
        self.assertEqual(results[0][0], {})

    def test_a_kept_score_of_the_old_difference_rule_is_read_again(self) -> None:
        usage, _ = self.read()
        path = self.folder / "usage.json"
        entries = json.loads(path.read_text(encoding="utf-8"))
        del entries["codex"]["usage"]["score"]
        entries["codex"]["usage"]["headroom"] = 10
        path.write_text(json.dumps(entries), encoding="utf-8")
        self.assertEqual(self.read()[0], usage)
        self.assertEqual(self.reads, ["codex", "codex_2", "codex"])

    def test_a_lead_state_folder_that_cannot_be_written_reads_as_without_one(self) -> None:
        self.folder.chmod(0o555)
        self.addCleanup(self.folder.chmod, 0o755)
        self.read()
        _, lines = self.read()
        self.assertEqual(self.reads, ["codex", "codex_2", "codex", "codex_2"])
        self.assertFalse([line for line in lines if line.startswith("Usage reused")], lines)

    def test_parallel_reads_share_one_read_of_each_instance(self) -> None:
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.call(self.folder))) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(self.reads), ["codex", "codex_2"])
        self.assertEqual(len(results), 3)

    def test_a_read_that_did_not_start_or_a_read_without_a_lead_state_is_not_kept(self) -> None:
        self.provider_usage.STOP_LIMIT = 0.1
        self.replies["codex"] = self.weekly()
        slow = self.fake_read

        def slower(home: str, time_limit: float, keep=None):
            time.sleep(1.0)
            return slow(home, time_limit, keep)

        with mock.patch.object(self.provider_usage, "read_usage", slower):
            _, lines = self.provider_usage.read_tiers([[target("codex"), target("codex_2")]], 0.2,
                                                      folder=str(self.folder))
        self.assertTrue(any(self.provider_usage.NOT_STARTED in line for line in lines), lines)
        time.sleep(1.5)
        self.reads.clear()
        self.read()
        self.assertEqual(self.reads, ["codex_2"])
        self.reads.clear()
        self.call()
        self.call()
        self.assertEqual(self.reads, ["codex", "codex_2", "codex", "codex_2"])


if __name__ == "__main__":
    unittest.main()
