"""Compare effective limits that the agent traces through tests at two commits."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import approval_relay
import phase_gate
from dev_skills_lib.automode.gates import DELETED, PR_NUMBER, gate_git, object_ids, test_path, ticket_permits
from dev_skills_lib.automode.state import IMPLEMENTING, Refused


def changed_tests(tree, comparison, head):
    paths = gate_git(tree, "diff", "--name-only", "-z", "--no-renames", comparison, head, "--")
    return sorted(path for path in paths.split("\0") if path and test_path(path))


def number(node, names):
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = number(node.left, names), number(node.right, names)
        if left is not None and right is not None:
            return left + right
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"
            and len(node.args) == 1 and isinstance(node.args[0], ast.Call)):
        call = node.args[0]
        if (isinstance(call.func, ast.Attribute) and call.func.attr == "split" and not call.args
                and isinstance(call.func.value, ast.Name)):
            return names.get(call.func.value.id + ".words")
    return None


def ceilings(source):
    """Read common Python bounds without importing or running a PR's tests."""
    names, limits = {}, {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "assertLessEqual":
            if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                expression = ast.unparse(node.args[0])
                if any(term in expression for term in (".encode(", ".split(", ".splitlines(")):
                    limits[expression] = number(node.args[1], names)
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name, value = node.targets[0].id, node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            names[name + ".words"] = len(value.value.split())
        names[name] = number(value, names)
        if isinstance(value, ast.Dict) and name.endswith(("WORDS", "LINES", "LIMITS", "BUDGETS", "BYTES", "WIDTHS")):
            for key, item in zip(value.keys, value.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    limits[name, key.value] = number(item, names)
        if name.upper().endswith(("WORD_LIMIT", "BYTE_LIMIT", "LINE_LIMIT", "WORD_BUDGET", "WIDTH",
                                  "DOCSTRING_LIMIT")) or name in ("limit", "LIMIT"):
            if isinstance(value, ast.IfExp):
                limits[name, ast.unparse(value.test)] = number(value.body, names)
                value = value.orelse
            limits[name] = number(value, names)
    return {key: value for key, value in limits.items() if value is not None}


def check_sources(tree, comparison, head, tests, rows):
    """Catch omitted values even when a report lists every test path."""
    paths = [path for path in tests if path.endswith(".py")]
    before, after = (object_ids(tree, commit, paths) for commit in (comparison, head))
    for path in paths:
        old, new = (ceilings(gate_git(tree, "cat-file", "blob", oid)) if oid != DELETED else {}
                    for oid in (before[path], after[path]))
        for key, value in new.items():
            previous = old.get(key)
            if isinstance(key, tuple) and previous is None:
                previous = old.get(key[0])
            if previous is not None and value <= previous:
                continue
            if not any(row[3] == value and (previous is None or row[2] == previous)
                       and (len(row) == 5 or row[2] == "new" or row[2] < value) for row in rows[path]):
                raise ValueError(f"missing effective limit for {path} {key}: {'new' if previous is None else previous} -> {value}")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def changes_for(test, rows):
    if not isinstance(rows, list):
        raise ValueError(f"expected a list for {test}")
    for row in rows:
        if not isinstance(row, list) or len(row) not in (4, 5):
            raise ValueError(f"invalid limit in {test}")
        text, unit, old, new, *entry = row
        if (not isinstance(text, str) or not text.strip() or not text.isprintable()
                or unit not in ("words", "bytes", "lines", "width")
                or old != "new" and (type(old) is not int or old < 0)
                or type(new) is not int or new < 0 or entry and entry[0] not in ("added", "moved")):
            raise ValueError(f"invalid limit in {test}: {row!r}")
        if entry or old == "new" or new > old:
            suffix = f" ({entry[0]})" if entry else ""
            yield f"{test} / {text}: {old} -> {new} {unit}{suffix}"


def approved(data, question, pr, head):
    if "relay" not in data:
        return data.get("direct") == {"question": question, "answer": "yes"}
    if "direct" in data:
        return False
    relay = data["relay"]
    try:
        text, page, project = relay["message"], relay["page"], relay["project"]
        if not isinstance(project, str) or not project.strip() or not isinstance(text, str):
            return False
        approval_relay.check(text, page, project, {"pr": True, "head": head})
        fields, _ = approval_relay.parse_relay(text)
        if fields["target"] != f"#{pr}" or fields["quote"] != "yes" or page.get("hasMore") is not False:
            return False
        items = approval_relay.read_page(page, fields["thread"])
        by_id = {item["itemId"]: item for item in items}
        asked, reply = by_id[fields["question"]], by_id[fields["item"]]
        return (asked["text"].strip() == question and reply["text"].strip() == "yes"
                and not any(item["type"] == "user_message" and item["position"] > reply["position"]
                            for item in items))
    except (approval_relay.Refusal, KeyError, TypeError, AttributeError):
        return False


def check_limits(ticket, pr, head, path, command):
    comparison = ticket["comparison"]
    again = f"{command} ticket permit {ticket['number']} --pr {pr} --limits <file>"
    try:
        tests = changed_tests(ticket["worktree"], comparison, head)
        if not path:
            if not tests:
                return None
            raise Refused(f"compare limits from {comparison} to {head} in " + ", ".join(tests),
                          f"read {command} ticket permit --help, then run: {again}")
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
        if data["comparison"] != comparison or data["head"] != head:
            raise ValueError(f"compare {comparison} to {head} again")
        rows = data["tests"]
        if not isinstance(rows, dict) or not rows or not set(tests).issubset(rows):
            raise ValueError("cover every changed test: " + ", ".join(tests))
        changes = [change for test in sorted(rows) for change in changes_for(test, rows[test])]
        check_sources(ticket["worktree"], comparison, head, tests, rows)
        if changes:
            question = "\n".join(changes + [f"Merge #{pr} at {head}?"])
            if approved(data, question, pr, head):
                return comparison
            raise Refused(question, f"ask the user, wait for yes, then run: {again}")
        return comparison
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, phase_gate.CannotDecide) as error:
        raise Refused(f"cannot verify limits: {error}", f"check the comparison, then run: {again}") from None


def limits_checked(tree, default, state, pr, head):
    """A direct merge must not bypass a test comparison in observe or off mode."""
    number = PR_NUMBER.fullmatch(str(pr))
    comparisons = set()
    for ticket in state["tickets"]:
        if ticket["state"] != IMPLEMENTING or os.path.realpath(ticket["worktree"]) != os.path.realpath(tree):
            continue
        comparisons.add(ticket["comparison"])
        for permit in ticket_permits(state, ticket):
            if (number and str(permit.get("pr")) == number.group(1) and permit.get("head") == head
                    and permit.get("limits") == ticket["comparison"]):
                return True
    if not comparisons:
        comparisons.add(gate_git(tree, "merge-base", default, head).strip())
    return not any(changed_tests(tree, comparison, head) for comparison in comparisons)
