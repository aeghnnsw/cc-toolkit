"""Keep the usage setting of each Codex instance: whether the lead reads its usage, apart from T3's usageAccess.

One file for the user holds the settings. A setting records the account of its instance, the real paths of its Codex
home and of the login file there: an allow never reaches another account, and a deny also stops the other instances
with that home or login.
"""
from __future__ import annotations

import json
import os

from dev_skills_lib import jsonstate

FILE = "usage-setting.json"
LOCK = "usage-setting.lock"
SETTINGS = ALLOW, DENY, INHERIT = "allow", "deny", "inherit"
KEYS = {"setting", "home", "login"}


class NotValid(Exception):
    """A settings file that cannot be read or is not valid. It can hold a deny, so no Codex account is read."""


def config_folder() -> str:
    """Return the folder of the tiers files and of the usage settings file."""
    return os.path.join(os.path.expanduser("~"), ".config", "cc-toolkit", "t3-project-lead")


def settings_path() -> str:
    return os.path.join(config_folder(), FILE)


def account(home: str) -> tuple[str, str]:
    """Return the real paths of the Codex home `home` and of its login file. Raise ValueError for an unusable path."""
    paths = os.path.realpath(home), os.path.realpath(os.path.join(home, "auth.json"))
    for path in paths:
        check_path(path)
    return paths


def check_path(path) -> None:
    if (not isinstance(path, str) or not os.path.isabs(path) or os.path.normpath(path) != path
            or b"\0" in os.fsencode(path)):
        raise ValueError(f"{json.dumps(path)} is not a normal absolute path")


def unique(pairs: list) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("a key is there twice")
    return data


def check(data) -> dict:
    """Return the settings of the file content `data`, by instance ID. Raise ValueError when it is not valid."""
    settings = data.get("instances") if isinstance(data, dict) and len(data) == 1 else None
    if not isinstance(settings, dict):
        raise ValueError('the file must hold one object, "instances"')
    for instance, entry in settings.items():
        if not isinstance(entry, dict) or set(entry) != KEYS or entry["setting"] not in (ALLOW, DENY):
            raise ValueError(f'{json.dumps(instance)} needs "setting", {ALLOW} or {DENY}, "home", and "login"')
        check_path(entry["home"])
        check_path(entry["login"])
    return settings


def load() -> dict:
    """Return the usage settings by instance ID, empty without a file. Raise NotValid when they are not known."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as handle:
            return check(json.load(handle, object_pairs_hook=unique))
    except FileNotFoundError:
        # A link without its target hides the settings; only a file that was never there means no settings.
        while not os.path.lexists(path):
            path = os.path.dirname(path)
        if os.path.exists(path):
            return {}
        reason = f"the link {path} has no target"
    except (OSError, ValueError, RecursionError) as error:
        reason = str(error)
    raise NotValid(f"the usage settings file {settings_path()} is not valid: {reason}")


def load_or_error() -> dict | NotValid:
    try:
        return load()
    except NotValid as error:
        return error


def changed() -> float:
    """Return the time of the last change of the settings file, or 0 without one."""
    try:
        return os.stat(settings_path()).st_mtime
    except OSError:
        return 0.0


def save(instance: str, setting: str, home: str | None = None) -> None:
    """Record `setting` for `instance` with the Codex home `home`, or clear its setting for inherit."""
    os.makedirs(config_folder(), exist_ok=True)
    with jsonstate.locked(config_folder(), LOCK):
        settings = load()
        settings.pop(instance, None)
        if setting != INHERIT:
            paths = account(home)
            settings[instance] = {"setting": setting, "home": paths[0], "login": paths[1]}
        jsonstate.write_json(os.path.realpath(settings_path()), {"instances": settings})


def recorded(entry: dict) -> tuple[str, str]:
    return entry["home"], entry["login"]


def shared(first: tuple[str, str], second: tuple[str, str]) -> bool:
    """Return whether two accounts have the same home or the same login file."""
    for one, other in zip(first, second):
        try:
            # samefile also finds a hard link, and a path in another letter case on macOS.
            if one == other or os.path.samefile(one, other):
                return True
        except OSError:
            continue
    return False


def deny_owner(settings: dict, instance: str, accounts: dict) -> str | None:
    """Return the instance whose deny stops the read of `instance`, or None. `accounts` holds the current account of
    each instance that has one. A deny covers the account from its choice and the current one of its instance."""
    denied = sorted((name for name in settings if settings[name]["setting"] == DENY),
                    key=lambda name: name.casefold() != instance.casefold())
    for name in denied:
        if name.casefold() == instance.casefold():
            return name
        covered = [recorded(settings[name])] + [found for other, found in accounts.items()
                                                if other.casefold() == name.casefold()]
        if instance in accounts and any(shared(found, accounts[instance]) for found in covered):
            return name
    return None


def allows(settings: dict, instance: str, accounts: dict) -> bool:
    """Return whether an allow counts for `instance`: only with exactly the home and the login from its choice."""
    entry = settings.get(instance)
    return entry is not None and entry["setting"] == ALLOW and recorded(entry) == accounts.get(instance)
