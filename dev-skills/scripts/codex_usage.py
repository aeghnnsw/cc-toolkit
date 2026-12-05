"""Read the weekly usage of the Codex provider instances in a project lead's provider tiers (issue #694).

dev_skills_lib/lead/tiers.py and changes.py, modules of t3_project_lead.py, import this module for `dispatch`,
`flag`, and `task flag`. For each tier target whose instance has the Codex driver in the T3 settings file, the
module reads the Codex home of the instance from that file, and the rate limits of its login with
`account/rateLimits/read` of `codex app-server`. Inside each tier, the Codex targets with a weekly window then come
in order of weekly headroom: the elapsed part of the weekly window minus the used part of its usage limit. Each
other target keeps its place, so a Claude instance, whose weekly usage no supported source gives, and a Codex
instance that the module cannot read stay in the user's order. A tier target without a record in the T3 settings
file counts as a Codex instance when its ID starts with "codex", as T3 Code names an instance after its driver: its
line names the missing record.

The module never refreshes, prints, or stores a login. It reads only the expiry claim of the stored access token,
and it skips the read when the token expires within an hour: Codex refreshes a token that expires within minutes,
and a refresh in a sandbox that cannot write the Codex home spends the refresh token, so T3 would lose that login.
The app server runs with its SQLite folder in a temporary folder that the read removes. In a sandbox that denies
writes to the Codex home, the app server does not start; the read then fails, and the tier order stays.
"""

from __future__ import annotations

import base64
import collections
import dataclasses
import datetime
import json
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time

CODEX_DRIVER = "codex"
WEEK = 7 * 24 * 3600
WEEK_MINUTES = 7 * 24 * 60
# A window is the weekly window when its length is within 5% of a week, as the Codex terminal labels it. On the
# plans that the user measured on 2026-12-03, the weekly window was the primary window.
WEEK_TOLERANCE = 0.05
# Each read waits this many seconds for the replies of its app server.
TIME_LIMIT = 20.0
# The step waits up to this many seconds more for the app servers to stop, so it waits up to about 25 seconds for
# its reads; a read whose server stops later ends after the step. Such a read keeps a reply that arrived (#828).
STOP_LIMIT = 5.0
# Codex refreshes an access token that expires within 5 minutes; the read keeps well clear of that.
TOKEN_MARGIN = 3600
SANDBOX_HINT = "the lead's commands need write access to {home} and the host chatgpt.com"


class NotRead(Exception):
    """A usage read that failed. Its text is the reason that the step prints."""


@dataclasses.dataclass
class Usage:
    """The usage of one Codex instance. `headroom` and `used` are whole percents of the weekly window, and
    `resets` its reset in Unix seconds; without a headroom all three are None, and `no_headroom` says why.
    `limit_until` is the latest reset of the windows at 100%, `at_limit` whether a window is at 100%."""

    headroom: int | None
    used: int | None
    resets: int | None
    at_limit: bool = False
    limit_until: int | None = None
    no_headroom: str = "no weekly window"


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


def codex_home(instance: str, records: dict, path: str) -> str | None:
    """Return the Codex home of tier target `instance`, or None when it is no Codex instance. Raise NotRead when
    it is one but has no usable home."""
    record = records.get(instance)
    if not isinstance(record, dict):
        if instance.casefold().startswith(CODEX_DRIVER):
            raise NotRead(f"the T3 settings file {path} has no record of {instance}")
        return None
    if record.get("driver") != CODEX_DRIVER:
        return None
    config = record.get("config")
    home = config.get("homePath") if isinstance(config, dict) else None
    if not isinstance(home, str) or not home.strip():
        raise NotRead(f"the T3 settings file {path} gives no homePath for {instance}")
    if not os.path.isabs(os.path.expanduser(home)):
        raise NotRead(f"the homePath {home} of {instance} in {path} is not an absolute path")
    return os.path.normpath(os.path.expanduser(home))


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


def keep_last(stream, last: collections.deque) -> threading.Thread:
    """Start a thread that keeps the last lines of `stream` in `last`."""
    def run() -> None:
        for line in stream:
            last.append(line.strip())
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def reply(lines: queue.Queue, request: int, deadline: float, time_limit: float, home: str, errors) -> dict:
    """Return the result of request `request` from the app server's stdout lines; skip notifications."""
    while True:
        try:
            line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            raise NotRead(f"no reply within {time_limit:g} s") from None
        if line is None:
            time.sleep(0.1)  # Lets the stderr thread take the last lines of the ended server.
            last = f": {errors[-1]}" if errors else ""
            raise NotRead(f"codex app-server ended before it replied{last}; {SANDBOX_HINT.format(home=home)}")
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get("id") != request:
            continue
        error = message.get("error")
        if error is not None:
            code, text = (error.get("code"), error.get("message")) if isinstance(error, dict) else (None, error)
            raise NotRead(f"error {code}: {text}")
        result = message.get("result")
        if not isinstance(result, dict):
            raise NotRead("the reply has no result")
        return result


def rate_limits(home: str, time_limit: float, keep=None) -> dict:
    """Return the result of `account/rateLimits/read` of the login in `home`, from a new `codex app-server`. Call
    `keep` with the result when it arrives, before the app server stops: a stop can take seconds (#828)."""
    sqlite = tempfile.mkdtemp(prefix="codex-usage.")
    try:
        env = dict(os.environ, CODEX_HOME=home, CODEX_SQLITE_HOME=sqlite)
        try:
            server = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, env=env)
        except OSError as error:
            raise NotRead(f"cannot start codex app-server: {error}") from None
        lines, errors = queue.Queue(), collections.deque(maxlen=3)
        readers = (follow(server.stdout, lines), keep_last(server.stderr, errors))
        try:
            deadline = time.monotonic() + time_limit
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
                    result = reply(lines, message["id"], deadline, time_limit, home, errors)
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
            for reader in readers:
                reader.join(2)
            for stream in (server.stdin, server.stdout, server.stderr):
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
    full = [window for window in windows if window["usedPercent"] >= 100]
    resets = [window["resetsAt"] for window in full if isinstance(window.get("resetsAt"), int)]
    usage = Usage(None, None, None, at_limit=bool(full), limit_until=max(resets) if resets else None)
    weekly = [window for window in windows if isinstance(window.get("windowDurationMins"), int)
              and abs(window["windowDurationMins"] - WEEK_MINUTES) <= WEEK_TOLERANCE * WEEK_MINUTES]
    if not weekly:
        return usage
    window, reset = weekly[0], weekly[0].get("resetsAt")
    if not isinstance(reset, int):
        usage.no_headroom = "the weekly window has no reset time"
        return usage
    elapsed = min(1.0, max(0.0, 1 - (reset - now) / WEEK))
    usage.headroom = round(100 * (elapsed - window["usedPercent"] / 100))
    usage.used, usage.resets = round(window["usedPercent"]), reset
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


def utc(seconds: int | None) -> str:
    if seconds is None:
        return "an unknown time"
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def describe(usage: Usage) -> str:
    """Return the note after a tier target: its weekly headroom, and its usage limit when a window is at 100%."""
    parts = []
    if usage.headroom is not None:
        parts.append(f"weekly headroom {usage.headroom}%: {usage.used}% used, resets {utc(usage.resets)}")
    if usage.at_limit:
        parts.append(f"at its usage limit until {utc(usage.limit_until)}")
    return "; ".join(parts)


def order(tier: list, usage: dict) -> list:
    """Return `tier` with its targets that have a weekly headroom in order of headroom, highest first, in the
    places that they hold. A tie keeps the tier order, and each other target keeps its place."""
    def headroom(target: dict) -> int | None:
        found = usage.get(target["providerInstanceId"])
        return found.headroom if found is not None else None
    places = [number for number, target in enumerate(tier) if headroom(target) is not None]
    ranked = sorted((tier[number] for number in places), key=lambda target: -headroom(target))
    ordered = list(tier)
    for number, target in zip(places, ranked):
        ordered[number] = target
    return ordered


def read_tiers(tiers: list, time_limit: float = TIME_LIMIT) -> tuple:
    """Read the usage of each Codex target of `tiers` in parallel. Return the usage of each instance read, and the
    lines that name each failed read and each read without a weekly window."""
    path = settings_file()
    ids = [target["providerInstanceId"] for tier in tiers for target in tier]
    try:
        records = settings_records(path)
    except NotRead as error:
        if any(instance.casefold().startswith(CODEX_DRIVER) for instance in ids):
            return {}, [f"Codex usage not read: {error}. The tier order stays."]
        return {}, []
    homes: dict = {}
    for instance in ids:
        try:
            home = codex_home(instance, records, path)
        except NotRead as error:
            home = error
        if home is not None:
            homes[instance] = home
    instances = list(homes)
    results: dict = {}

    def run(instance: str) -> None:
        home = homes[instance]

        def keep(found: Usage) -> None:
            results[instance] = found

        try:
            if isinstance(home, NotRead):
                raise home
            results[instance] = read_usage(home, time_limit, keep)
        except NotRead as error:
            results[instance] = error

    threads = [threading.Thread(target=run, args=(instance,), daemon=True) for instance in instances]
    for thread in threads:
        thread.start()
    # Each read waits for its replies within its time limit; the margin covers the stop of its app server. A reply
    # that arrived is in `results` before that stop (#828).
    deadline = time.monotonic() + time_limit + STOP_LIMIT
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    usage, lines = {}, []
    for instance in instances:
        found = results.get(instance, NotRead(f"no reply within {time_limit:g} s"))
        if isinstance(found, NotRead):
            lines.append(f"Codex usage of {instance} not read: {found}. Its place in the tier order stays.")
            continue
        usage[instance] = found
        if found.headroom is None:
            lines.append(f"Codex usage of {instance}: {found.no_headroom}, so its place in the tier order stays.")
    return usage, lines
