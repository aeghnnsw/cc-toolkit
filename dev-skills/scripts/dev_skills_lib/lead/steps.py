"""The names of the steps of t3_project_lead.py, and the steps in progress, which the lead state keeps so that start can
print them again after a context summary or a takeover.

t3_project_lead.py and rules.py import this module.
"""
from __future__ import annotations

import contextlib
import os

from dev_skills_lib import jsonstate
from dev_skills_lib.lead.state import STATE_FILE, STEP_CHAIN, Refused, current_thread, load, locked

STEPS = ("start", "discover", "plan", "dispatch", "brief", "answer", "flag", "verify", "closeout", "pr", "ask",
         "report")
# The steps that serve another step, which then continues. start is never recorded, and each other step replaces the
# steps in progress.
SUB_STEPS = ("dispatch", "brief", "pr", "ask")


def step_chain(state: dict) -> list[str]:
    """Return the steps in progress, the first one printed first. A name that this copy does not know is left out."""
    chain = state.get(STEP_CHAIN)
    return [name for name in chain if isinstance(name, str) and name in STEPS] if isinstance(chain, list) else []


def record_step(folder: str, name: str) -> None:
    """Record that the owner printed step `name`. A failed write loses only the recovery of this step, so it stops no
    step. The record is in no view, so neither the history nor the dashboard changes."""
    with contextlib.suppress(OSError, ValueError, Refused), locked(folder):
        state = load(folder)
        if not current_thread() or state.get("owner") != current_thread():
            return
        old = step_chain(state)
        chain = (old[:old.index(name)] if name in old else old) if name in SUB_STEPS else []
        chain = [*chain, name]
        if chain != state.get(STEP_CHAIN):
            state[STEP_CHAIN] = chain
            jsonstate.write_json(os.path.join(folder, STATE_FILE), state)
