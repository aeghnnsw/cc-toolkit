"""The user rules of the lead state: the commands rule add, rule move, and rule drop, and the lines that each step and
change prints for the rules that it makes due.

t3_project_lead.py and the modules tiers.py, view.py, due.py, and changes.py import this module.
"""
from __future__ import annotations

import json

from dev_skills_lib.lead.state import Refused, find_lead, load, with_period, working_tree_top
from dev_skills_lib.lead.steps import STEPS
from dev_skills_lib.lead.tasks import text

# The timing of a user rule, with the name of the command that shows it: each step, and two changes of a task (#786).
TIMINGS = {**{step: step for step in STEPS}, "task-start": "task start", "task-merged": "task merged"}
# A step that starts a worker also shows the rules of a worker start: a rule about the provider or the sandbox must
# print before the choice. A step that can add a waiting item also shows the rules of ask. Other steps show their own.
START_TIMINGS = ("dispatch", "task-start")
STEP_TIMINGS = {"dispatch": START_TIMINGS, "flag": ("flag", *START_TIMINGS), "closeout": ("closeout", *START_TIMINGS),
                "answer": ("answer", "ask"), "verify": ("verify", "ask")}


def timing_text(rule: dict) -> str:
    """Return where a rule shows. A later or damaged state can hold a timing that this copy does not know."""
    when = rule.get("when")
    if isinstance(when, str) and when in TIMINGS:
        return f"at {TIMINGS[when]}"
    return f"unknown timing {json.dumps(when)}"


def rule_line(rule: dict, note: str = "") -> str:
    return f"Rule {rule['id']}{f' ({note})' if note else ''}: {with_period(rule['text'])}"


def rule_lines(state: dict, when: str) -> list[str]:
    """Return a line for each user rule that `when` makes due (#786). An older state has no rules. A start also shows
    each rule with an unknown timing, because no other step would."""
    lines = []
    for rule in state.get("rules", []):
        known = timing_text(rule).startswith("at ")
        if rule.get("when") == when:
            lines.append(rule_line(rule))
        elif when == "start" and not known:
            lines.append(rule_line(rule, timing_text(rule)))
    return lines


def due_rules(state: dict, when: str) -> str:
    """Return the rules that `when` makes due, each on its own line after a command's message, or nothing."""
    return "".join(f"\n{line}" for line in rule_lines(state, when))


def step_rule_lines(state: dict, name: str) -> list[str]:
    """Return the rules that step `name` prints before its text, with the saved timing of a rule of another step."""
    lines = [f"- {rule_line(rule, '' if when == name else f'saved for {TIMINGS[when]}')}"
             for when in STEP_TIMINGS.get(name, (name,)) for rule in state.get("rules", []) if rule.get("when") == when]
    return ["User rules for this step:", *lines] if lines else []


def not_read_line(error: Exception) -> str:
    return f"User rules: not read ({error}). Run t3_project_lead.py start before you act."


def choice_rule_lines(*steps: str) -> list[str]:
    """Return the rules of a provider choice for `steps`, for a command that has not read the lead state."""
    try:
        folder = find_lead(working_tree_top())
        state = load(folder) if folder else {}
    except (Refused, OSError, ValueError) as error:
        return [not_read_line(error)]
    return [line for step in steps for line in step_rule_lines(state, step)]


def find_rule(state: dict, name: str) -> dict:
    for rule in state.get("rules", []):
        if rule["id"] == name:
            return rule
    raise Refused(f"no rule {name}")


def change_rule_add(state, args, time):
    """Add a user rule, with the step that makes it due (#786). A context summary dropped such a rule from a lead's
    decisions, which no step prints, and the lead missed it for 11 h."""
    number = state.get("next_rule", 1)
    rule = {"id": f"R{number}", "text": text(args.text, "rule"), "when": args.when, "added": time}
    state.setdefault("rules", []).append(rule)
    state["next_rule"] = number + 1
    return f"{rule['id']}: rule added.", {"rule": rule["id"], "when": args.when}


def change_rule_move(state, args, time):
    """Move one rule to another timing. No other code changes the timing of a saved rule."""
    rule = find_rule(state, args.id)
    old = rule.get("when")
    rule["when"] = args.when
    name = old if isinstance(old, str) else json.dumps(old)
    return f"Rule {args.id} moved from {name} to {args.when}.", {"rule": args.id, "from": old, "to": args.when}


def change_rule_drop(state, args, time):
    state["rules"].remove(find_rule(state, args.id))
    return f"Rule {args.id} dropped.", {"rule": args.id, "to": "dropped"}
