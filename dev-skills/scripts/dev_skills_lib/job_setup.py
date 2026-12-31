"""Private project system lists shared by the worktrees of each project."""
from __future__ import annotations

import getpass
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import warnings

from dev_skills_lib import jsonstate
from dev_skills_lib.lead import state, tiers, usage_setting

EXX = {"exx01", "exx02", "exx03", "exx04"}
SCHEDULED = {"ascend", "cardinal", "polaris"}
REMINDER = "Use the dev-skills:job-submit skill before choosing a remote system or starting a remote compute job."


def project() -> tuple[str, Path]:
    key = tiers.project_key()
    path = Path(tiers.project_tiers_file(key)).with_name("job-systems.json")
    folder = path.parent.resolve()
    existing = next(parent for parent in (folder, *folder.parents) if parent.is_dir())
    if path.is_symlink() or folder.is_relative_to(key) or not state.outside_work_trees(str(existing)):
        raise ValueError("Store the private project system list outside Git and the project.")
    return key, path


def _check_systems(systems) -> None:
    if not isinstance(systems, dict):
        raise ValueError("Invalid project system list.")
    for system, accounts in systems.items():
        if system in EXX and accounts == []:
            continue
        if (system not in SCHEDULED or not isinstance(accounts, list) or not accounts
                or not all(isinstance(a, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", a) for a in accounts)
                or len(accounts) != len(set(accounts))):
            raise ValueError("Use exx01 to exx04 alone, or ascend, cardinal or polaris with :ACCOUNT. No duplicates.")


def _check_link(link) -> None:
    if isinstance(link, str) and link.isprintable() and not any(c.isspace() for c in link):
        try:
            address = urlsplit(link)
            if (address.scheme == "https" and address.hostname and address.username is None
                    and address.port != 0 and "\\" not in link):
                return
        except ValueError:
            pass
    raise ValueError("Supply a private HTTPS signup link for EXX.")


def _prompt() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    # getpass can fall back to visible input if it cannot disable echo.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("Private EXX signup link: ")
        except (EOFError, getpass.GetPassWarning):
            raise ValueError("Cannot read the signup link privately.") from None


def _read() -> dict:
    key, path = project()
    try:
        if path.stat().st_mode & 0o077:
            raise ValueError("The project system list must be private.")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=usage_setting.unique)
    except FileNotFoundError:
        raise ValueError("No project system list. Run setup first.") from None
    except (ValueError, RecursionError):
        raise ValueError("Invalid or nonprivate project system list. Run setup.") from None
    if not isinstance(data, dict) or data.get("project") != key:
        raise ValueError("Wrong project. Run setup.")
    _check_systems(data.get("systems"))
    if EXX.intersection(data["systems"]):
        _check_link(data.get("signup"))
    return data


def signup_link(system: str) -> str:
    """Use only in memory or as private input to a trusted site adapter."""
    data = _read()
    if system not in EXX or system not in data["systems"]:
        raise ValueError("This EXX host is not listed.")
    return data["signup"]


def require(system: str, account: str | None) -> None:
    accounts = _read()["systems"].get(system)
    if accounts is None or not (account is None if system in EXX else account in accounts):
        raise ValueError("The project system list does not permit this system and account.")


def _public(data: dict) -> dict:
    return {"project": data["project"], "systems": data["systems"]}


def _setup(args) -> dict:
    if bool(args.entries) == args.clear:
        raise ValueError("Give systems or use --clear alone.")
    key, path = project()
    systems = {}
    for entry in args.entries:
        system, separator, account = entry.partition(":")
        if system in EXX and not separator and system not in systems:
            systems[system] = []
        else:
            systems.setdefault(system, []).append(account)
    _check_systems(systems)
    data = {"project": key, "systems": systems}
    if args.keep_link and not EXX.intersection(systems):
        raise ValueError("--keep-link requires an EXX system.")
    if not args.keep_link and EXX.intersection(systems):
        data["signup"] = _prompt()
        _check_link(data["signup"])
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with jsonstate.locked(str(path.parent), "job-systems.lock"):
        if project() != (key, path):
            raise ValueError("The project changed during setup.")
        if args.keep_link:
            previous = _read()
            if not EXX.intersection(previous["systems"]):
                raise ValueError("Run setup with the private link first.")
            data["signup"] = previous["signup"]
        jsonstate.write_json(str(path), data)
    return _public(data)


def _reminder(args) -> dict:
    _read()
    top = Path(state.working_tree_top()).resolve()
    path = (top / "AGENTS.md").resolve()
    if not path.is_relative_to(top):
        raise ValueError("AGENTS.md points outside the project.")
    result = {"path": str(path), "text": REMINDER, "added": False}
    if args.approved:
        with path.open("a+", encoding="utf-8") as handle:
            handle.seek(0)
            current = handle.read()
            if REMINDER not in current.splitlines():
                separator = "" if not current else "\n" if current.endswith("\n") else "\n\n"
                handle.write(separator + REMINDER + "\n")
                result["added"] = True
    return result


def add_commands(subparsers) -> None:
    setup = subparsers.add_parser("setup", allow_abbrev=False, help="replace this project's system list")
    setup.add_argument("entries", nargs="*", metavar="SYSTEM[:ACCOUNT]",
                       help="ascend, cardinal or polaris with :ACCOUNT for each account. "
                            "Give exx01 to exx04 alone. Enter the private HTTPS link at the prompt or on stdin.")
    setup.add_argument("--clear", action="store_true", help="revoke all systems")
    setup.add_argument("--keep-link", action="store_true", help="reuse this project's existing EXX signup link")
    setup.set_defaults(run=_setup)
    show = subparsers.add_parser("list", help="show permitted systems and accounts")
    show.set_defaults(run=lambda args: _public(_read()))
    reminder = subparsers.add_parser("reminder", allow_abbrev=False, help="preview a reminder for AGENTS.md")
    reminder.add_argument("--approved", action="store_true", help="append after separate user approval")
    reminder.set_defaults(run=_reminder)
