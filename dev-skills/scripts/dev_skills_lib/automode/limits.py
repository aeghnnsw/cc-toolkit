"""Compare effective limits that the agent traces through tests at two commits."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import phase_gate
from dev_skills_lib.automode.gates import DELETED, PR_NUMBER, gate_git, object_ids, test_path, ticket_permits
from dev_skills_lib.automode.state import IMPLEMENTING, Refused

FIRST_LINE = "Reply with exactly: yes"
# A plain reply with no condition approves (#1138). A reply with more words, such as "yes if CI passes", does not.
PLAIN_YES = {"yes", "ok", "okay", "approve", "approved", "go with recommended"}
# The yes can also name the item number that labels the question, such as "yes, for item 110" (#1180).
YES, ITEM = "|".join(sorted(PLAIN_YES)), r"(?:for )?(?:item |decision |d)?([0-9]+)"
ITEM_YES = re.compile(f"(?:{YES})[,:]? {ITEM}|{ITEM}[,:]? (?:{YES})")
# The line directly above the question. Another line can name another item, so its number never counts.
LABEL = re.compile(r"\W*(?:item |decision |D)?(?<!#)([0-9]+)\W+limit approval(?: for PR #([0-9]+))?\W*", re.I)


def limit_base(tree, default, comparison, head):
    """Return the commit to compare limits from: after a rebase, the merge base with the default branch.

    Limits that reached the default branch passed their own PR's approval, so a rebase must not list them again.
    The base moves only forward from the comparison commit; otherwise the comparison commit stays.
    """
    base = gate_git(tree, "merge-base", default, head).strip()
    if base != comparison and gate_git(tree, "merge-base", comparison, base).strip() == comparison:
        return base
    return comparison


def changed_tests(tree, comparison, head):
    diff = ("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff")
    paths = gate_git(tree, *diff, comparison, head, "--")
    # A test can import a budget from outside the test tree.
    helpers = gate_git(tree, *diff, "-G(WORDS?|BYTES?|LINES?|WIDTH|BUDGET|LIMIT)(_|[^A-Z]|$)", comparison, head, "--")
    return sorted({path for path in paths.split("\0") if path and test_path(path)}
                  | {path for path in helpers.split("\0") if path})


def exact_renames(tree, comparison, head):
    """Return the new paths of byte-identical renames that make no file a test, by its folder or by its name."""
    fields = gate_git(tree, "diff", "--name-status", "-z", "--find-renames=100%", "--diff-filter=R", "--no-ext-diff",
                      comparison, head, "--").split("\0")
    return {new for old, new in zip(fields[1::3], fields[2::3])
            if test_path(old) == test_path(new) and test_path(Path(old).name) == test_path(Path(new).name)}


class Change(NamedTuple):
    text: str
    unit: str
    old: int | str
    new: int
    entry: str = ""

    def needs_yes(self):
        return bool(self.entry) or self.old == "new" or self.new > self.old

    def describe(self, test):
        suffix = f" ({self.entry})" if self.entry else ""
        return f"{test} / {self.text}: {self.old} -> {self.new} {self.unit}{suffix}"


def number(node, names):
    if isinstance(node, ast.Name):
        return names.get(node.id)
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mult)):
        left, right = number(node.left, names), number(node.right, names)
        if left is not None and right is not None:
            return left + right if isinstance(node.op, ast.Add) else left * right
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "len"
            and len(node.args) == 1 and isinstance(node.args[0], ast.Call)):
        call = node.args[0]
        if (isinstance(call.func, ast.Attribute) and call.func.attr == "split" and not call.args
                and isinstance(call.func.value, ast.Name)):
            return names.get(call.func.value.id + ".words")
    return None


def text(node):
    """Text with a letter is no limit, even when its name ends in _WORDS: int() cannot read it."""
    parts = node.values if isinstance(node, ast.JoinedStr) else [node]
    return any(isinstance(part, ast.Constant) and isinstance(part.value, (str, bytes))
               and any(c.isalpha() for c in (part.value.decode("latin-1") if isinstance(part.value, bytes)
                                             else part.value)) for part in parts)


def unit_of(name):
    for token, unit in (("WIDTH", "width"), ("WORD", "words"), ("BYTE", "bytes"), ("LINE", "lines")):
        if token in name.upper():
            return unit
    return ""


def ceilings(source):
    """Read common Python bounds without importing or running a PR's tests."""
    names, limits = {}, {}
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "assertLessEqual" and len(node.args) >= 2):
            subject, bound = node.args[:2]
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.LtE):
            subject, bound = node.left, node.comparators[0]
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id == "assert_word_limit" and len(node.args) == 4):
            subject, bound = node.args[1], node.args[3]
        else:
            subject = None
        if subject is not None:
            expression = ast.unparse(subject)
            unit = unit_of(ast.unparse(bound)) or unit_of(expression)
            for method, kind in ((".encode(", "bytes"), (".split(", "words"), (".splitlines(", "lines")):
                if method in expression:
                    unit = kind
            value = number(bound, names)
            if unit and value is not None:
                limits[expression, "", unit] = value
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name, value = node.targets[0].id, node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            names[name + ".words"] = len(value.value.split())
        names[name] = number(value, names)
        unit = unit_of(name)
        if isinstance(value, ast.Dict) and name.endswith(("WORDS", "LINES", "LIMITS", "BUDGETS", "BYTES", "WIDTHS")):
            for key, item in zip(value.keys, value.values):
                if isinstance(key, ast.Constant) and isinstance(key.value, str) and not text(item):
                    limits[name, key.value, unit] = number(item, names)
        elif (name in ("limit", "LIMIT", "DOCSTRING_LIMIT") or name.endswith("WIDTH")
              or unit and name.endswith(("_LIMIT", "_BUDGET", "_WORDS", "_BYTES", "_LINES"))):
            if isinstance(value, ast.IfExp):
                limits[name, ast.unparse(value.test), unit] = number(value.body, names)
                value = value.orelse
            if not isinstance(value, (ast.List, ast.Tuple, ast.Set, ast.Dict)) and not text(value):
                limits[name, "", unit] = number(value, names)
    return limits


def exact_check(node, name):
    """Return whether node makes the code fail unless the length of a value equals the named size."""
    test, sides = getattr(node, "test", None), []
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "assertEqual":
        sides = node.args[:2]
    elif isinstance(test, ast.Compare) and len(test.ops) == 1 and (
            isinstance(node, ast.Assert) and isinstance(test.ops[0], ast.Eq)
            or isinstance(node, ast.If) and isinstance(test.ops[0], ast.NotEq) and isinstance(node.body[0], ast.Raise)):
        sides = [test.left, test.comparators[0]]
    # A measured call, such as len(text.encode()), can be the budget of a text.
    lengths = [side for side in sides if isinstance(side, ast.Call) and ast.unparse(side.func) == "len"
               and len(side.args) == 1 and not isinstance(side.args[0], ast.Call)]
    return bool(lengths) and any(ast.unparse(side).split(".")[-1] == name for side in sides)


def exact_size(tree, comparison, head, name):
    """Return whether a byte size is new and the whole tree only defines, imports and exactly checks it (#1187).

    Each other mention can be a limit, such as `<=`, or `==` in an `if` that stops a loop.
    """
    if not name.endswith("_BYTES") or re.search("MAX|MIN|LIMIT|BUDGET", name):
        return False
    checks = 0
    for entry in gate_git(tree, "grep", "-lzwF", "-e", name, comparison, head, "--").split("\0")[:-1]:
        if not entry.startswith(head + ":") or not entry.endswith(".py"):
            return False
        source = gate_git(tree, "cat-file", "blob", entry)
        nodes = list(ast.walk(ast.parse(source)))
        exact = sum(exact_check(node, name) for node in nodes)
        named = sum(isinstance(node, ast.Assign) and [ast.unparse(target) for target in node.targets] == [name]
                    or isinstance(node, ast.alias) and node.name == name and not node.asname for node in nodes)
        if exact + named != len(re.findall(rf"\b{name}\b", source)):
            return False
        checks += exact
    return checks > 0


def check_sources(tree, comparison, head, tests, rows):
    """Catch omitted values even when a report lists every test path."""
    # A limit in a file that only moved is not new (#1178). The agent still traces the file for a change of scope.
    moved = exact_renames(tree, comparison, head)
    paths = [path for path in tests if path.endswith(".py") and path not in moved]
    before, after = (object_ids(tree, commit, paths) for commit in (comparison, head))
    for path in paths:
        old, new = (ceilings(gate_git(tree, "cat-file", "blob", oid)) if oid != DELETED else {}
                    for oid in (before[path], after[path]))
        matched = set()
        for key, value in new.items():
            name, target, unit = key
            previous = old.get(key, old.get((name, "", unit)))
            if key in old and value == previous:
                continue
            if value is None:
                raise ValueError(f"unresolved limit for {path} {name} {target}")
            if previous is not None and value <= previous:
                continue
            if previous is None and not target:
                removed = [old[k] for k in old.keys() - new.keys() if k[2] == unit and not k[1]]
                if not removed and exact_size(tree, comparison, head, name):
                    continue
                if len(removed) == 1:
                    previous = removed[0]
            for row in rows[path]:
                if row.new != value or unit and row.unit != unit or previous is not None and row.old != previous:
                    continue
                if target and name != "limit" and row.text.split(" to ")[-1] != target:
                    continue
                # A constant and its use can describe the same limit. Two constants cannot share one row.
                if name.isidentifier() and name.isupper():
                    if row in matched:
                        continue
                    matched.add(row)
                if row.needs_yes() or previous is not None and value <= previous:
                    break
            else:
                start = "new" if previous is None else previous
                raise ValueError(f"missing effective limit for {path} {name} {target}: {start} -> {value} {unit}")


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
        yield Change(*row)


def approves(asked, answer, question, pr):
    """Return whether the answer to the asked message is a yes to the printed question for the PR in it."""
    if not isinstance(asked, str) or not isinstance(answer, str) or question not in asked:
        return False
    reply = " ".join(answer.lower().split()).rstrip(".!").strip()
    named = ITEM_YES.fullmatch(reply)
    if not named:
        return reply in PLAIN_YES
    above = [line for line in asked.partition(question)[0].splitlines() if line.strip("` ")]
    label = LABEL.fullmatch(above[-1]) if above else None
    return label is not None and label[1] == (named[1] or named[2]) and label[2] in (None, str(pr))


def approved(data, question, pr, head):
    if "relay" not in data:
        direct = data.get("direct")
        return isinstance(direct, dict) and approves(direct.get("question"), direct.get("answer"), question, pr)
    if "direct" in data:
        return False
    relay = data["relay"]
    try:
        message, page, project = Path(relay["message"]), Path(relay["page"]), relay["project"]
        if not isinstance(project, str) or not project.strip():
            return False
        # Run the public checker so a replaced plugin uses the newest installed relay rules.
        script = Path(__file__).resolve().parents[2] / "approval_relay.py"
        result = subprocess.run([sys.executable, str(script), "--relay", str(message.resolve()), "--project",
                                 project, str(page.resolve())], capture_output=True, timeout=250)
        if result.returncode:
            return False
        fields = {key.strip().lower(): value.strip() for key, value in
                  (line.split(":", 1) for line in message.read_text(encoding="utf-8").splitlines() if ":" in line)}
        source = json.loads(page.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if fields["target"] != f"#{pr}" or fields["head"] != head or source.get("hasMore") is not False:
            return False
        items = sorted(source["items"], key=lambda item: item["position"])
        messages = [item for item in items if item["type"] in ("user_message", "assistant_message")]
        ids = [item["itemId"] for item in messages]
        index = ids.index(fields["question"])
        asked, reply = messages[index:index + 2]
        later = [item for item in messages[index + 2:] if item["type"] == "user_message"]
        # The question message can add a heading, a code fence, and the lead's status line (#1138).
        return (reply["itemId"] == fields["item"] and approves(asked["text"], reply["text"], question, pr)
                and all(item["textTruncated"] is False for item in later)
                and [item["itemId"] for item in later] == relay.get("unchanged", []))
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError, AttributeError):
        return False


def check_limits(ticket, pr, head, path, command):
    tree = ticket["worktree"]
    base = limit_base(tree, phase_gate.default_ref(tree), ticket["comparison"], head)
    again = f"{command} ticket permit {ticket['number']} --pr {pr} --limits <file>"
    try:
        tests = changed_tests(tree, base, head)
        if not path:
            if not tests:
                return None
            draft = json.dumps({"comparison": base, "head": head, "tests": {test: [] for test in tests}}, indent=1)
            raise Refused(f"compare limits from {base} to {head} in " + ", ".join(tests) + "\nDraft:\n" + draft,
                          f"check each test, add a row for each changed limit as {command} ticket permit --help "
                          f"says, save the draft to a private file, then run: {again}")
        data = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
        if data["comparison"] != base or data["head"] != head:
            raise ValueError(f"compare {base} to {head} again")
        rows = data["tests"]
        if not isinstance(rows, dict) or not rows or not set(tests).issubset(rows):
            raise ValueError("cover every changed test: " + ", ".join(tests))
        rows = {test: list(changes_for(test, rows[test])) for test in sorted(rows)}
        changes = [row.describe(test) for test in rows for row in rows[test] if row.needs_yes()]
        check_sources(tree, base, head, tests, rows)
        if changes:
            question = "\n".join([FIRST_LINE] + changes + [f"Merge #{pr} at {head}?"])
            if approved(data, question, pr, head):
                return ticket["comparison"]
            raise Refused(question, f"post the question, wait for the reply yes, then run: {again}")
        return ticket["comparison"]
    except (OSError, SyntaxError, ValueError, TypeError, KeyError) as error:
        raise Refused(f"cannot verify limits: {error}", f"check the comparison, then run: {again}") from None


def limits_checked(tree, default, state, pr, head):
    """A direct merge must not bypass a test comparison in observe or off mode."""
    number = PR_NUMBER.fullmatch(str(pr))
    comparisons = set()
    for ticket in state["tickets"]:
        if ticket["state"] != IMPLEMENTING or os.path.realpath(ticket["worktree"]) != os.path.realpath(tree):
            continue
        comparisons.add(limit_base(tree, default, ticket["comparison"], head))
        for permit in ticket_permits(state, ticket):
            if (number and str(permit.get("pr")) == number.group(1) and permit.get("head") == head
                    and permit.get("limits") == ticket["comparison"]):
                return True
    if not comparisons:
        comparisons.add(gate_git(tree, "merge-base", default, head).strip())
    return not any(changed_tests(tree, comparison, head) for comparison in comparisons)
