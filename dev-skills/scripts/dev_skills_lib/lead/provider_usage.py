"""Read account usage for the provider tiers of t3_project_lead.py.

Use the homes of the T3 instance records for Codex app-server and Claude Code; T3 leaves out each setting at
its default value, so a left-out home is the default home (#1048).
A read fails independently so other accounts can still be ranked.

The Codex reader checks only the expiry claim of the stored access token,
and it skips the read when the token expires within an hour: Codex refreshes a token that expires within minutes,
and a refresh in a sandbox that cannot write the Codex home spends the refresh token, so T3 would lose that login.
The app server runs with its SQLite folder in a temporary folder that the read removes. In a sandbox that denies
writes to the Codex home, the app server does not start; the read then fails, and the tier order stays.
"""

from __future__ import annotations

import base64
import contextlib
import dataclasses
import datetime
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time

from dev_skills_lib import jsonstate
from dev_skills_lib.lead import usage_setting

CODEX_DRIVER = "codex"
CLAUDE_DRIVER = "claudeAgent"
FIVE_HOUR_MINUTES = 5 * 60
WEEK_MINUTES = 7 * 24 * 60
# Five-hour usage comes back soon, so the user prefers accounts with a five-hour limit a little.
FIVE_HOUR_WEIGHT = 2
# A window is the weekly window when its length is within 5% of a week, as the Codex terminal labels it. On the
# plans that the user measured on 2026-12-03, the weekly window was the primary window.
WEEK_TOLERANCE = 0.05
# Each read waits this many seconds for the replies of its app server.
TIME_LIMIT = 20.0
# The step waits up to this many seconds more for each app server to stop, so it waits up to about 25 seconds for
# each Codex read; a read whose server stops later ends after the step. Such a read keeps a reply that arrived (#828).
STOP_LIMIT = 5.0
# Codex refreshes an access token that expires within 5 minutes; the read keeps well clear of that.
TOKEN_MARGIN = 3600
# A call with a lead state folder reuses each reading there for this many seconds, and parallel calls wait for one
# read under the lock file (#1163).
REUSE_SECONDS = 300
USAGE_FILE = "usage.json"
USAGE_LOCK = "usage.lock"
# Without skip_behaviors, Claude Code first scans each session file of the last 7 days, which took about 17 s for an
# account with many session files (#1203).
CLAUDE_REQUEST = {"type": "control_request", "request_id": "1",
                  "request": {"subtype": "get_usage", "skip_behaviors": True}}
NOT_STARTED = "the earlier Codex reads did not end in time, so this read did not start"
SANDBOX_HINT = "the lead's commands need write access to {home} and the host chatgpt.com"


class NotRead(Exception):
    """A usage read that failed. Its text is the reason that the step prints."""


@dataclasses.dataclass
class Usage:
    """The score of the account window with the lowest headroom, and the latest active limit."""

    score: float | None = None
    used: int | None = None
    resets: int | None = None
    at_limit: bool = False
    limit_until: int | None = None
    window: str = ""
    model_limits: dict[str, int | None] = dataclasses.field(default_factory=dict)
    no_score: str = "no 5-hour or weekly window"

    def model_limited(self, model: str) -> bool:
        return model_family(model) in self.model_limits

    def add_window(self, minutes: int | None, used: float, reset: int | None, now: float) -> None:
        if type(used) not in (int, float) or not 0 <= used <= 100:
            return
        if reset is not None and (type(reset) is not int or reset <= now):
            return
        if type(minutes) is int and reset is not None and reset > now + minutes * 60:
            return
        # Any exhausted account window blocks the instance, even when it cannot give a score.
        if used == 100:
            self.at_limit = True
            if reset is not None:
                self.limit_until = max(self.limit_until or 0, reset)
        if type(minutes) is not int:
            return
        if minutes == FIVE_HOUR_MINUTES:
            label = "5-hour"
        elif abs(minutes - WEEK_MINUTES) <= WEEK_TOLERANCE * WEEK_MINUTES:
            label = "weekly"
        else:
            return
        if reset is None and used == 0:
            # A window without a reset time at 0% has not started; it starts at the next use (#1048).
            left = 1
        elif reset is None:
            self.no_score = f"the {label} window has no reset time"
            return
        else:
            left = (reset - now) / (minutes * 60)
        weight = FIVE_HOUR_WEIGHT if minutes == FIVE_HOUR_MINUTES else 1
        score = round(weight * (1 - used / 100) / left, 2)
        if self.score is None or score < self.score:
            self.score, self.used, self.resets, self.window = score, round(used), reset, label


def settings_file() -> str:
    """Return the T3 settings file: userdata/settings.json in the T3 data folder, T3CODE_HOME or ~/.t3."""
    folder = os.environ.get("T3CODE_HOME") or os.path.join(os.path.expanduser("~"), ".t3")
    return os.path.join(folder, "userdata", "settings.json")


def settings_records(path: str) -> dict:
    """Return the provider instance records of the T3 settings file at `path`, by instance ID. Raise NotRead when
    the file cannot be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        raise NotRead(f"no T3 settings file at {path}") from None
    except (OSError, ValueError) as error:
        raise NotRead(f"cannot read the T3 settings file {path}: {error}") from None
    records = data.get("providerInstances") if isinstance(data, dict) else None
    if not isinstance(records, dict):
        raise NotRead(f"the T3 settings file {path} has no providerInstances")
    return records


def config_path(record: dict, field: str, where: str = "") -> str | None:
    """Return the absolute path of `field` in the config of a T3 instance record, with ~ expanded, or None when T3
    left it out or empty. Raise NotRead, with the field and its value, when it cannot be used."""
    config = record.get("config", {})
    if not isinstance(config, dict):
        raise NotRead(f"the config{where} is not an object")
    value = config.get(field)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise NotRead(f"the {field} {json.dumps(value)}{where} is not a path")
    if not os.path.isabs(os.path.expanduser(value)):
        raise NotRead(f"the {field} {value}{where} is not an absolute path")
    return os.path.normpath(os.path.expanduser(value))


def codex_home(instance: str, records: dict, path: str) -> str | None:
    """Return the Codex home of tier target `instance`, or None when it is no Codex instance. Raise NotRead when
    it is one but has no usable home. As T3 does, use the shadow home, which holds the login of the instance, then
    homePath, then ~/.codex."""
    record = records.get(instance)
    if not isinstance(record, dict):
        if instance.casefold().startswith(CODEX_DRIVER):
            raise NotRead(f"the T3 settings file {path} has no record of {instance}")
        return None
    if record.get("driver") != CODEX_DRIVER:
        return None
    where = f" of {instance} in {path}"
    return (config_path(record, "shadowHomePath", where) or config_path(record, "homePath", where)
            or os.path.join(os.path.expanduser("~"), ".codex"))


def token_seconds_left(home: str) -> float | None:
    """Return the seconds until the access token of the login in `home` expires, or None when unknown. Only the
    `exp` claim is read; no part of the token leaves this function."""
    try:
        with open(os.path.join(home, "auth.json"), encoding="utf-8") as handle:
            access = json.load(handle)["tokens"]["access_token"]
        payload = access.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"]) - time.time()
    except Exception:  # Any failure means an unknown expiry; its message could quote the token, so none is kept.
        return None


def follow(stream, sink: queue.Queue) -> threading.Thread:
    """Start a thread that puts each line of `stream` into `sink`, then None at its end."""
    def run() -> None:
        for line in stream:
            sink.put(line)
        sink.put(None)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def reply(lines: queue.Queue, request: int, deadline: float, time_limit: float, home: str) -> dict:
    """Return the result of request `request` from the app server's stdout lines; skip notifications."""
    while True:
        try:
            line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise NotRead(f"no reply within {time_limit:g} s") from None
        if line is None:
            raise NotRead(f"codex app-server ended before it replied; {SANDBOX_HINT.format(home=home)}")
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get("id") != request:
            continue
        error = message.get("error")
        if error is not None:
            code = error.get("code") if isinstance(error, dict) else None
            suffix = f" {code}" if type(code) is int else ""
            raise NotRead(f"codex app-server error{suffix}")
        result = message.get("result")
        if not isinstance(result, dict):
            raise NotRead("the reply has no result")
        return result


def rate_limits(home: str, time_limit: float, keep=None) -> dict:
    """Return the result of `account/rateLimits/read` of the login in `home`, from a new `codex app-server`. Call
    `keep` with the result when it arrives, before the app server stops: a stop can take seconds (#828)."""
    sqlite = tempfile.mkdtemp(prefix="codex-usage.")
    try:
        deadline = time.monotonic() + time_limit
        env = dict(os.environ, CODEX_HOME=home, CODEX_SQLITE_HOME=sqlite)
        try:
            # Codex indexes session history in a fresh database before it answers initialize.
            # Let it finish that step with an empty home and closed stdin, then use the real login.
            subprocess.run(["codex", "app-server"], env=dict(env, CODEX_HOME=sqlite),
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=time_limit, check=True)
            server = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, errors="replace", env=env)
        except subprocess.TimeoutExpired:
            raise NotRead(f"no reply within {time_limit:g} s") from None
        except subprocess.CalledProcessError:
            raise NotRead("codex app-server could not initialize its temporary database") from None
        except OSError as error:
            raise NotRead(f"cannot start codex app-server: {error}") from None
        lines = queue.Queue()
        reader = follow(server.stdout, lines)
        try:
            requests = ({"id": 1, "method": "initialize",
                         "params": {"clientInfo": {"name": "cc_toolkit_t3_project_lead", "title": None,
                                                   "version": "1"}}},
                        {"method": "initialized"},
                        {"id": 2, "method": "account/rateLimits/read", "params": {"excludeResetCreditDetails": True}})
            result = {}
            for message in requests:
                try:
                    server.stdin.write(json.dumps(message) + "\n")
                    server.stdin.flush()
                except BrokenPipeError:
                    pass  # The server ended; reply() reads the end of its stdout and names it.
                if "id" in message:
                    result = reply(lines, message["id"], deadline, time_limit, home)
            if keep is not None:
                keep(result)
            return result
        finally:
            # A launcher, such as the one of the npm package, passes SIGTERM on to the app server; SIGKILL it
            # cannot pass on.
            server.terminate()
            try:
                server.wait(2)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
            reader.join(2)
            for stream in (server.stdin, server.stdout):
                try:
                    stream.close()
                except OSError:
                    pass  # A pipe of an ended server can fail to flush on close.
    finally:
        shutil.rmtree(sqlite, ignore_errors=True)


def usage_of(result: dict, now: float) -> Usage:
    """Return the usage of a rate-limits result. Raise NotRead when it has no usage window."""
    snapshot = result.get("rateLimits")
    windows = [snapshot.get(key) for key in ("primary", "secondary")] if isinstance(snapshot, dict) else []
    windows = [window for window in windows
               if isinstance(window, dict) and isinstance(window.get("usedPercent"), (int, float))]
    if not windows:
        raise NotRead("the rate limits have no usage window")
    usage = Usage()
    for window in windows:
        usage.add_window(window.get("windowDurationMins"), window["usedPercent"], window.get("resetsAt"), now)
    return usage


def read_usage(home: str, time_limit: float = TIME_LIMIT, keep=None) -> Usage:
    """Return the usage of the login in the Codex home `home`. Raise NotRead with the reason when the read fails,
    also when the access token expires within TOKEN_MARGIN seconds, so that the read cannot refresh the login.
    Call `keep` with the usage when the reply arrives, before the app server stops (#828)."""
    left = token_seconds_left(home)
    if left is None:
        raise NotRead(f"cannot read the expiry of the access token in {os.path.join(home, 'auth.json')}")
    if left < TOKEN_MARGIN:
        raise NotRead("the access token expires within 1 hour, and a read then could refresh the login")
    found = []

    def take(result: dict) -> None:
        found.append(usage_of(result, time.time()))
        if keep is not None:
            keep(found[0])

    rate_limits(home, time_limit, take)
    return found[0]


def claude_usage(record: dict, time_limit: float) -> Usage:
    """Read the structured report of the configured Claude Code login."""
    environment = record.get("environment", [])
    if not isinstance(environment, list) or any(
            not isinstance(item, dict) or item.get("name") != "CLAUDE_CODE_PLUGIN_CACHE_DIR" for item in environment):
        raise NotRead("unsupported Claude Code environment overrides")
    # As T3 does, a left-out homePath leaves CLAUDE_CONFIG_DIR unset, so Claude Code uses its default home and
    # login, and a left-out binaryPath, or T3's default value claude, runs claude on PATH.
    cli = shutil.which("claude")
    if not cli:
        raise NotRead("no claude on PATH")
    home = config_path(record, "homePath")
    if home is not None and not os.path.isdir(home):
        raise NotRead(f"the homePath {home} is not a folder")
    default = isinstance(record.get("config"), dict) and record["config"].get("binaryPath") == "claude"
    binary = cli if default else config_path(record, "binaryPath") or cli
    if os.path.realpath(binary) != os.path.realpath(cli):
        raise NotRead("binaryPath does not match claude on PATH")
    env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG", "TMPDIR", "USER", "LOGNAME", "SHELL")
           if key in os.environ}
    env.update(DISABLE_AUTOUPDATER="1")
    if home is not None:
        env.update(CLAUDE_CONFIG_DIR=home)
    args = [binary, "--safe-mode", "--no-session-persistence", "--strict-mcp-config", "--tools", "",
            "--output-format", "stream-json", "--verbose", "--max-budget-usd", "0.01",
            "--input-format", "stream-json", "-p"]
    try:
        with tempfile.TemporaryDirectory(prefix="claude-usage.") as folder:
            result = subprocess.run(args, cwd=folder, env=env, input=json.dumps(CLAUDE_REQUEST).encode() + b"\n",
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=time_limit)
    except subprocess.TimeoutExpired:
        raise NotRead(f"no reply within {time_limit:g} s") from None
    if result.returncode:
        raise NotRead("Claude Code get_usage failed")
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
            if event["type"] != "control_response":
                continue
            meters = event["response"]["response"]["rate_limits"]["limits"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(meters, list):
            return claude_windows(meters, time.time())
    raise NotRead("no structured usage report")


def claude_windows(meters: list, now: float) -> Usage:
    usage = Usage()
    for meter in meters:
        if not isinstance(meter, dict) or meter.get("kind") not in ("session", "weekly_all", "weekly_scoped"):
            continue
        scope = meter.get("scope") if meter.get("scope") is not None else {}
        if not isinstance(scope, dict):
            continue
        stamp = meter.get("resets_at")
        seconds = None
        if stamp is not None:
            if not isinstance(stamp, str):
                continue
            try:
                reset = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if reset.tzinfo is None:
                    continue
                seconds = int(reset.timestamp())
            except (ValueError, OverflowError, OSError):
                continue
        if meter["kind"] == "weekly_scoped":
            model = scope.get("model")
            if not isinstance(model, dict) or scope.get("surface"):
                continue
            family = model_family(model.get("display_name"))
            if family and meter.get("percent") == 100:
                if seconds is None:
                    usage.model_limits.setdefault(family, None)
                elif now < seconds <= now + WEEK_MINUTES * 60:
                    usage.model_limits[family] = max(usage.model_limits.get(family) or 0, seconds)
        elif not any(scope.values()):
            minutes = FIVE_HOUR_MINUTES if meter["kind"] == "session" else WEEK_MINUTES
            usage.add_window(minutes, meter.get("percent"), seconds, now)
    return usage


def utc(seconds: int | None) -> str:
    if seconds is not None:
        try:
            return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        except (ValueError, OverflowError, OSError):
            pass
    return "an unknown time"


def model_family(model: str) -> str:
    if not isinstance(model, str):
        return ""
    families = re.findall(r"\b(sonnet|opus|haiku|fable)\b", model.casefold())
    return families[0] if len(families) == 1 else ""


def describe(usage: Usage, model: str = "") -> str:
    """Return the note after a tier target: its headroom, and its usage limit when a window is at 100%."""
    parts = []
    if usage.score is not None:
        resets = "not started" if usage.resets is None else f"resets {utc(usage.resets)}"
        parts.append(f"{usage.window} headroom {usage.score:.2f}: {usage.used}% used, {resets}")
    if usage.at_limit:
        parts.append(f"at its usage limit until {utc(usage.limit_until)}")
    family = model_family(model)
    if family in usage.model_limits:
        parts.append(f"at its model limit until {utc(usage.model_limits[family])}")
    return "; ".join(parts)


def ordered_groups(tier: list, usage: dict) -> list[list]:
    """Rank each instance once. Only instances with a score exchange places."""
    groups: dict = {}
    for target in tier:
        groups.setdefault(target["providerInstanceId"], []).append(target)
    scored = [name for name in groups if name in usage and usage[name].score is not None]
    ranked = iter(sorted(scored, key=lambda name: -usage[name].score))
    known = set(scored)
    return [groups[next(ranked) if name in known else name] for name in groups]


def order(tier: list, usage: dict) -> list:
    """Keep models in file order within each instance for the tier display."""
    return [target for group in ordered_groups(tier, usage) for target in group]


def codex_access(instance: str, records: dict, path: str,
                 settings: dict | usage_setting.NotValid) -> tuple[str, str | None]:
    """Return the usage setting that counts for a Codex instance, and the reason that refuses its read, or None."""
    if isinstance(settings, usage_setting.NotValid):
        return usage_setting.DENY, str(settings)
    accounts, unusable = {}, None
    for name in {instance, *records}:
        try:
            home = codex_home(name, records, path)
            if home is not None:
                accounts[name] = usage_setting.account(home)
        except NotRead as error:
            unusable = str(error) if name == instance else unusable
        except ValueError:
            unusable = f"the Codex home of {name} in {path} is not a usable path" if name == instance else unusable
    owner = usage_setting.deny_owner(settings, instance, accounts)
    if owner is not None:
        also = "" if owner == instance else f", and it covers the login of {instance}"
        return usage_setting.DENY, f"the usage setting of {owner} is deny{also}"
    if usage_setting.allows(settings, instance, accounts):
        return usage_setting.ALLOW, None
    access = codex_t3_access(records.get(instance))
    if access == "allowed" or (instance in settings and unusable):
        return usage_setting.INHERIT, unusable
    setting = ("the allow counts only for the login from its choice" if instance in settings
               else "the usage setting is inherit")
    return usage_setting.INHERIT, f"T3 usageAccess is {json.dumps(access)}, and {setting}"


def codex_t3_access(record):
    """Return the usageAccess of a Codex instance record; T3 can leave it out when it is allowed."""
    return record.get("usageAccess", "allowed") if isinstance(record, dict) else "allowed"


def record_digest(path: str, record, setting: str | None = None) -> str:
    """Return a hash of the T3 settings file path, an instance record, and the usage setting of a Codex instance.
    The record can hold secrets, so only the hash is kept."""
    return hashlib.sha256(json.dumps([path, record, setting], sort_keys=True, default=str).encode("utf-8")).hexdigest()


def recent(entry, now: float) -> bool:
    """Return whether a kept entry was read less than REUSE_SECONDS ago."""
    return (isinstance(entry, dict) and type(entry.get("at")) in (int, float)
            and now - REUSE_SECONDS < entry["at"] <= now)


def kept_reading(entry, digest: str, now: float):
    """Return the Usage or NotRead of a kept entry and its time, or None when the entry is REUSE_SECONDS old, is
    of another record, or has a reset or limit time that has passed."""
    if not recent(entry, now):
        return None
    at = entry["at"]
    try:
        if entry["record"] != digest:
            return None
        if "failed" in entry:
            return NotRead(str(entry["failed"])), at
        usage = Usage(**entry["usage"])
        times = [usage.resets, usage.limit_until, *usage.model_limits.values()]
    except (KeyError, TypeError, AttributeError):
        return None
    if any(stamp is not None and (type(stamp) is not int or stamp <= now) for stamp in times):
        return None
    return usage, at


def kept_entries(folder: str) -> dict:
    try:
        with open(os.path.join(folder, USAGE_FILE), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_tiers(tiers: list, time_limit: float = TIME_LIMIT, folder: str | None = None) -> tuple:
    """Read each configured account once: the Claude Code accounts in parallel, the Codex accounts one after the
    other. Return its usage and any diagnostics. With a lead state `folder`, reuse each reading there that is
    under REUSE_SECONDS old, and keep the new readings, also a failed read, which stays a failure. When the lock
    file cannot be opened, read as without a folder."""
    ids = [target["providerInstanceId"] for tier in tiers for target in tier]
    with contextlib.ExitStack() as stack:
        if folder:
            try:
                stack.enter_context(jsonstate.locked(folder, USAGE_LOCK))
            except OSError:
                folder = None
        return read_accounts(ids, time_limit, folder)


def read_accounts(ids: list, time_limit: float, folder: str | None) -> tuple:
    """Do the work of read_tiers under the lock of `folder`. The settings are read here, after a wait for the lock."""
    path = settings_file()
    try:
        records = settings_records(path)
    except NotRead as error:
        if any(instance.casefold().startswith(CODEX_DRIVER) for instance in ids):
            return {}, [f"Codex usage not read: {error}. The tier order stays."]
        return {}, []
    instances = {}
    for instance in ids:
        record = records.get(instance)
        if isinstance(record, dict):
            driver = record.get("driver")
            if driver in (CLAUDE_DRIVER, CODEX_DRIVER):
                instances[instance] = driver
        elif instance.casefold().startswith(CODEX_DRIVER):
            instances[instance] = CODEX_DRIVER
    changed, settings = usage_setting.changed(), usage_setting.load_or_error()
    refused, digests = {}, {}
    for instance, driver in instances.items():
        setting = None
        if driver == CODEX_DRIVER:
            setting, reason = codex_access(instance, records, path, settings)
            if reason:
                refused[instance] = NotRead(reason)
        digests[instance] = record_digest(path, records.get(instance), setting)
    now = time.time()
    # A refused account gives no usage, also from a kept reading, and the refusal is not kept.
    kept = {name: entry for name, entry in (kept_entries(folder) if folder else {}).items() if name not in refused}
    reused = {}
    for instance in instances:
        found = kept_reading(kept.get(instance), digests[instance], now)
        # A Codex reading from before a change of the settings file is not used, also when the change was undone.
        if found is not None and (instances[instance] == CLAUDE_DRIVER or found[1] > changed):
            reused[instance] = found
    fresh = read_instances({name: driver for name, driver in instances.items()
                            if name not in reused and name not in refused}, records, path, time_limit)
    if folder:
        entries = {name: entry for name, entry in kept.items() if recent(entry, now)}
        for name, found in fresh.items():
            if isinstance(found, NotRead) and str(found) == NOT_STARTED:
                entries.pop(name, None)
                continue
            reading = {"failed": str(found)} if isinstance(found, NotRead) else {"usage": dataclasses.asdict(found)}
            entries[name] = {"at": now, "record": digests[name], **reading}
        with contextlib.suppress(OSError):
            jsonstate.write_json(os.path.join(folder, USAGE_FILE), entries)
    labels = {CLAUDE_DRIVER: "Claude Code", CODEX_DRIVER: "Codex"}
    usage, lines = {}, []
    for instance in instances:
        source = labels[instances[instance]]
        found = refused.get(instance) or (reused[instance][0] if instance in reused else fresh[instance])
        if isinstance(found, NotRead):
            lines.append(f"{source} usage of {instance} not read: {found}. Its place in the tier order stays.")
            continue
        usage[instance] = found
        if found.score is None:
            lines.append(f"{source} usage of {instance}: {found.no_score}, so its place in the tier order stays.")
    if reused:
        ages = ", ".join(f"{name} ({round(now - at)} s old)" for name, (_, at) in reused.items())
        lines.append(f"Usage reused from reads within the last {REUSE_SECONDS // 60} min: {ages}.")
    return usage, lines


def read_instances(instances: dict, records: dict, path: str, time_limit: float) -> dict:
    """Read each instance of `instances`, by its driver. Return its Usage or NotRead. The caller leaves out each
    Codex instance that codex_access refuses."""
    results: dict = {}
    # Two Codex app servers at once gave no reply (#1141), so a Codex read holds this lock until its server stops.
    codex_turn = threading.Lock()
    started = set()
    codex_reads = sum(driver == CODEX_DRIVER for driver in instances.values())
    # Each read waits for its replies within its time limit, and each Codex read waits for its turn; the margin covers
    # the stop of its app server. A reply that arrived is in `results` before that stop (#828).
    deadline = time.monotonic() + (time_limit + STOP_LIMIT) * max(1, codex_reads)

    def run(instance: str) -> None:
        record = records.get(instance)

        def keep(found: Usage) -> None:
            results[instance] = found

        try:
            if instances[instance] == CLAUDE_DRIVER:
                # Claude Code requires an explicit grant in T3.
                if record.get("usageAccess") != "allowed":
                    raise NotRead("usage access is not allowed")
                results[instance] = claude_usage(record, time_limit)
            else:
                home = codex_home(instance, records, path)
                with codex_turn:
                    if time.monotonic() >= deadline:
                        raise NotRead(NOT_STARTED)
                    started.add(instance)
                    results[instance] = read_usage(home, time_limit, keep)
        except NotRead as error:
            results[instance] = error
        except (OSError, ValueError):
            results[instance] = NotRead("could not read account usage")

    threads = [threading.Thread(target=run, args=(instance,), daemon=True) for instance in instances]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    found = {}
    for instance in instances:
        reading = results.get(instance)
        if reading is None and instances[instance] == CODEX_DRIVER and instance not in started:
            reading = NotRead(NOT_STARTED)
        elif reading is None:
            reading = NotRead(f"no reply within {time_limit:g} s")
        found[instance] = reading
    return found
