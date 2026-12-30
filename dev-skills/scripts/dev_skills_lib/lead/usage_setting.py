"""Keep the usage setting of each Codex instance: whether the lead reads its usage, apart from T3's usageAccess.

One file for the user holds the settings. A setting records the login file of its instance, because the login is the
account: an allow never reaches another login, and a deny also stops the other instances with that login.
"""
from __future__ import annotations

import json
import os

from dev_skills_lib import jsonstate

# The folder of the tiers files and of this file, under the home folder.
FOLDER = os.path.join(".config", "cc-toolkit", "t3-project-lead")
FILE = "usage-setting.json"
LOCK = "usage-setting.lock"
ALLOW, DENY, INHERIT = "allow", "deny", "inherit"


class NotValid(Exception):
    """A settings file that cannot be read or is not valid. It can hold a deny, so no Codex account is read."""


def settings_path() -> str:
    return os.path.join(os.path.expanduser("~"), FOLDER, FILE)


def login_file(home: str) -> str:
    """Return the real path of the login file in the Codex home `home`; a link can share one login."""
    return os.path.realpath(os.path.join(home, "auth.json"))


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
        if not isinstance(entry, dict) or set(entry) != {"read", "login"} or entry["read"] not in (ALLOW, DENY):
            raise ValueError(f'the setting of {instance} needs "read", {ALLOW} or {DENY}, and "login"')
        if not isinstance(entry["login"], str) or not os.path.isabs(entry["login"]):
            raise ValueError(f"the login of {instance} is not an absolute path")
    return settings


def load() -> dict:
    """Return the usage settings by instance ID, empty without a file. Raise NotValid when they are not known."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as handle:
            return check(json.load(handle, object_pairs_hook=unique))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as error:
        raise NotValid(f"the usage settings file {path} is not valid: {error}") from None


def save(instance: str, read: str, home: str | None = None) -> None:
    """Record `read` for `instance` with the login in the Codex home `home`, or clear its setting for inherit."""
    folder = os.path.dirname(settings_path())
    os.makedirs(folder, exist_ok=True)
    with jsonstate.locked(folder, LOCK):
        settings = load()
        settings.pop(instance, None)
        if read != INHERIT:
            settings[instance] = {"read": read, "login": login_file(home)}
        jsonstate.write_json(settings_path(), {"instances": settings})


def same_login(recorded: str, home: str | None) -> bool:
    if home is None:
        return False
    current = login_file(home)
    try:
        return recorded == current or os.path.samefile(recorded, current)
    except OSError:
        return False


def choice(settings: dict, instance: str, home: str | None) -> tuple[str, str]:
    """Return the setting that counts for `instance` with the Codex home `home`, or None for an unknown home, and
    the instance that the user chose it for."""
    for name in sorted(settings, key=lambda name: name != instance):
        if settings[name]["read"] == DENY and (name == instance or same_login(settings[name]["login"], home)):
            return DENY, name
    if instance in settings and same_login(settings[instance]["login"], home):
        return ALLOW, instance
    return INHERIT, instance
