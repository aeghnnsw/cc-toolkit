"""The run state of matt_automode.py: the state and event files, the lock, the schema, the phases and the ticket
states, the record lists, and Refused, the refusal of a command, whose reason and next step main of the step script
prints. change makes each change of the state, with one event.

matt_automode.py, gates.py, github.py, and cleanup_plan.py import this module. It imports no sibling script.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import os

from dev_skills_lib import jsonstate

STATE_FILE = "automode.json"
EVENTS_FILE = "automode-events.jsonl"
LOCK_FILE = ".automode.lock"
SCHEMA = 1
THREAD_VARIABLE = "T3CODE_THREAD_ID"
# The lists of the run state: the automode hook adds sessions, verify_runs, and merge_checks, and ticket permit
# adds permits. A state without one reads as empty.
RECORD_LISTS = ("sessions", "verify_runs", "merge_checks", "permits")
PHASES = ("grilling", "spec", "tickets")
PHASE_NUMBER = {phase: number for number, phase in enumerate(PHASES, 1)}
PLANNED, IMPLEMENTING, STOPPED = "planned", "implementing", "stopped"


class Refused(Exception):
    """The command is not allowed in the current run state, or a check cannot pass.

    next_step is the command to run next; without one, main prints the refused command.
    """

    def __init__(self, reason: str, next_step: str = "") -> None:
        super().__init__(reason)
        self.next_step = next_step


def utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(folder: str) -> dict:
    path = os.path.join(folder, STATE_FILE)
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read the run state {path}: {error}") from None
    valid = (isinstance(state, dict) and type(state.get("schema")) is int and state["schema"] == SCHEMA
             and isinstance(state.get("phases"), dict) and isinstance(state.get("tickets"), list)
             and all(isinstance(state.get(name, []), list) for name in RECORD_LISTS))
    if not valid:
        raise Refused(f"unknown run state schema in {path}")
    return state


def save(folder: str, state: dict) -> None:
    """Replace the state file in one step."""
    jsonstate.write_json(os.path.join(folder, STATE_FILE), state)


def append_event(folder: str, event: dict) -> None:
    with open(os.path.join(folder, EVENTS_FILE), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")


def locked(folder: str):
    return jsonstate.locked(folder, LOCK_FILE)


@contextlib.contextmanager
def folder_locked(folder: str):
    """Hold a lock on the folder itself, so that no lock file in .scratch keeps a worktree from cleanup."""
    import fcntl

    descriptor = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def first_missing(state: dict) -> str | None:
    return next((phase for phase in PHASES if phase not in state["phases"]), None)


def records(state: dict, name: str) -> list:
    return state.get(name) or []


def add_record(folder: str, name: str, record: dict) -> dict:
    """Append record to the list name of the run state, with one event; return the new state."""
    def update(state: dict) -> None:
        state.setdefault(name, []).append(record)

    return change(folder, f"hook {name}", {name: record}, update)


def change(folder: str, label: str, event: dict, update) -> dict:
    """Apply update to the state under the lock, save it, and add one event; return the new state."""
    with locked(folder):
        state = load(folder)
        update(state)
        save(folder, state)
        append_event(folder, {"time": utc_now(), "command": label, **event})
    return state
