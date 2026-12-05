"""The merge gates of matt_automode.py (#754): the gate settings file and its modes, the verify gate, and the
merge-permit gate. The automode hook, a Claude Code hook, records each session that runs the step script, each start
of the verify skill, and each merge check, through the functions of the script. status and the hook share the
verify check.

matt_automode.py imports this module. Python puts the folder of the script first on sys.path, so phase_gate.py, a
sibling of the script, imports too.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

import phase_gate
from dev_skills_lib.automode.github import done
from dev_skills_lib.automode.state import IMPLEMENTING, records, utc_now

SETTINGS_FILE = ".dev-skills/automode-gates.json"
GATES = ("verify", "permit")
MODES = ("off", "observe", "enforce")
DEFAULT_MODE = "observe"
VERIFY_SKILL = ".claude/skills/verify/SKILL.md"
DOC_SUFFIXES = (".md", ".markdown", ".rst", ".adoc", ".txt")
DOC_FOLDERS = frozenset({"docs", "doc"})
TEST_FOLDERS = frozenset({"tests", "test", "__tests__", "spec", "specs"})
SHA = re.compile(r"[0-9a-f]{40}")
# The PR of a merge, by number, as N or #N, which the merge-permit gate accepts (#851).
PR_NUMBER = re.compile(r"#?([1-9][0-9]*)")
DELETED = "deleted"


def short(paths: list[str], count: int = 5) -> str:
    text = ", ".join(paths[:count])
    return text + (f", and {len(paths) - count} more" if len(paths) > count else "")


def gate_git(top: str, *args: str, stdin: str | None = None) -> str:
    """Return the output of a git command in top, with literal paths; raise phase_gate.CannotDecide when git fails."""
    try:
        result = subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", *args], cwd=top,
                                input=stdin, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise phase_gate.CannotDecide(f"git {args[0]} failed: {error}") from None
    if result.returncode:
        detail = result.stderr.strip() or f"exit {result.returncode}"
        raise phase_gate.CannotDecide(f"git {args[0]} failed: " + " ".join(detail.split()))
    return result.stdout


def gate_modes(top: str, default: str) -> tuple[dict[str, str], str]:
    """Return the mode of each gate, from the gate settings file at the default branch, and its source.

    A missing file or key means observe. Raise phase_gate.CannotDecide for a file that is not a JSON
    object, an unknown gate, or an unknown mode.
    """
    where = f"{SETTINGS_FILE} at {default}"
    if not gate_git(top, "ls-tree", "--name-only", default, "--", SETTINGS_FILE).strip():
        return {gate: DEFAULT_MODE for gate in GATES}, f"no {where}, so each gate is in {DEFAULT_MODE} mode"
    def unique(pairs: list) -> dict:
        names = [name for name, _ in pairs]
        repeated = sorted({name for name in names if names.count(name) > 1})
        if repeated:
            raise ValueError("the key " + ", ".join(repeated) + " is repeated")
        return dict(pairs)

    try:
        data = json.loads(gate_git(top, "show", f"{default}:{SETTINGS_FILE}"), object_pairs_hook=unique)
    except ValueError as error:
        raise phase_gate.CannotDecide(f"{where} is not valid JSON: {error}") from None
    if not isinstance(data, dict):
        raise phase_gate.CannotDecide(f"{where} is not a JSON object")
    unknown = sorted(set(data) - set(GATES))
    if unknown:
        raise phase_gate.CannotDecide(f"{where} names the unknown gate {', '.join(unknown)}; the gates are "
                                      + ", ".join(GATES))
    for gate, mode in data.items():
        if mode not in MODES:
            raise phase_gate.CannotDecide(f"{where} gives the gate {gate} the unknown mode {mode!r}; the modes "
                                          "are off, observe, and enforce")
    return {gate: data.get(gate, DEFAULT_MODE) for gate in GATES}, where


def docs_or_test(path: str) -> bool:
    """Return whether a changed file is docs or a test, so that it needs no verify run."""
    parts = path.split("/")
    name = parts[-1]
    if name.lower().endswith(DOC_SUFFIXES) or any(part in DOC_FOLDERS | TEST_FOLDERS for part in parts[:-1]):
        return True
    stem = name.split(".")[0]
    return (name.startswith("test_") or stem.endswith("_test") or ".test." in name or ".spec." in name
            or name == "conftest.py")


def verify_skill(top: str, default: str) -> str | None:
    """Return the path of a tracked project verify skill at the default branch, or None.

    A folder of the skill path can be a symbolic link to a folder of the same tree.
    """
    entries = {}
    for entry in gate_git(top, "ls-tree", "-r", "-z", default).split("\0"):
        fields, _, path = entry.partition("\t")
        if path:
            entries[path] = fields.split()
    for path in entries:
        if path == VERIFY_SKILL or path.endswith("/" + VERIFY_SKILL):
            return path
    parts = VERIFY_SKILL.split("/")
    for path, (mode, _, oid) in entries.items():
        name = path.rsplit("/", 1)[-1]
        if mode != "120000" or name not in parts[:-1]:
            continue
        prefix = "/".join(parts[:parts.index(name) + 1])
        if path != prefix and not path.endswith("/" + prefix):
            continue
        target = gate_git(top, "cat-file", "blob", oid)
        if os.path.isabs(target):
            continue
        folder = os.path.normpath(os.path.join(os.path.dirname(path), target))
        skill = "/".join([folder] + parts[parts.index(name) + 1:])
        if not folder.startswith("..") and entries.get(skill, [""])[0] in ("100644", "100755"):
            return f"{path} -> {skill}"
    return None


def changed_files(top: str, default: str, head: str) -> list[str]:
    """Return each file that head changes since its merge base with the default branch."""
    base = gate_git(top, "merge-base", default, head).strip()
    names = gate_git(top, "diff", "--name-only", "-z", "--no-renames", base, head, "--").split("\0")
    return sorted(name for name in names if name)


def object_ids(top: str, commit: str, paths: list[str]) -> dict[str, str]:
    """Return the Git object ID of each path in commit, or "deleted" for a path that commit does not have."""
    ids: dict[str, str] = {path: DELETED for path in paths}
    if paths:
        for entry in gate_git(top, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *paths).split("\0"):
            fields, _, path = entry.partition("\t")
            if path in ids:
                ids[path] = fields.split()[2]
    return ids


def worktree_changes(top: str) -> dict[str, str]:
    """Return each file of the work tree that differs from HEAD, with the object ID of its content.

    The value is "deleted" for a deleted file, the text of a symbolic link as Git stores it, the HEAD
    commit of a submodule with no change of its own, and "folder" for another folder.
    """
    entries = gate_git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames",
                       "--ignore-submodules=none").split("\0")
    changes: dict[str, str] = {}
    files = []
    for entry in entries:
        path = entry[3:]
        if not path:
            continue
        full = os.path.join(top, path)
        if os.path.islink(full):
            changes[path] = gate_git(top, "hash-object", "--stdin", stdin=os.readlink(full)).strip()
        elif os.path.isdir(full):
            changes[path] = submodule_head(full)
        elif os.path.lexists(full):
            files.append(path)
        else:
            changes[path] = DELETED
    if files:
        changes.update(zip(files, gate_git(top, "hash-object", "--", *files).split()))
    return changes


def submodule_head(folder: str) -> str:
    """Return the HEAD commit of a submodule with no change of its own, as its tree entry stores it, or "folder"."""
    try:
        if not os.path.exists(os.path.join(folder, ".git")) or gate_git(
                folder, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none").strip():
            return "folder"
        return gate_git(folder, "rev-parse", "HEAD").strip()
    except phase_gate.CannotDecide:
        return "folder"


def verify_run(top: str, session: str) -> dict:
    """Return the record of a start of the verify skill in the work tree top."""
    return {"time": utc_now(), "session": session, "head": gate_git(top, "rev-parse", "HEAD").strip(),
            "tree": top, "changes": worktree_changes(top)}


def run_ids(top: str, run: dict, paths: list[str]) -> dict[str, str]:
    """Return the object ID of each path at the time of a verify run."""
    try:
        changes, head = run["changes"], run["head"]
        if not isinstance(changes, dict) or not SHA.fullmatch(head):
            raise TypeError("a verify run")
    except (KeyError, TypeError) as error:
        raise phase_gate.CannotDecide(f"the run state has a verify run that cannot be read: {error}") from None
    rest = [path for path in paths if path not in changes]
    ids = object_ids(top, head, rest)
    return {path: changes[path] if path in changes else ids[path] for path in paths}


def verify_check(top: str, default: str, head: str, state: dict) -> tuple[bool, str]:
    """Return whether the verify gate passes for the commit head, and why.

    It passes when the default branch has no project verify skill, when head changes only docs and
    tests, or when each other changed file has the same content at head as in one verify run of the
    run state. Raise phase_gate.CannotDecide when Git cannot answer.
    """
    if verify_skill(top, default) is None:
        return True, "no verify skill"
    code = [path for path in changed_files(top, default, head) if not docs_or_test(path)]
    if not code:
        return True, "the changes are docs and tests only"
    want = object_ids(top, head, code)
    runs = records(state, "verify_runs")
    for run in reversed(runs):
        if run_ids(top, run, code) == want:
            return True, (f"the verify run of {run.get('time')} covers the {len(code)} changed files that "
                          "are not docs or tests")
    if not runs:
        return False, "no verify run in this automode run; changed files that are not docs or tests: " + short(code)
    last = run_ids(top, runs[-1], code)
    return False, (f"changed after the last verify run ({runs[-1].get('time')}): "
                   + short([path for path in code if last[path] != want[path]]))


def ticket_permits(state: dict, ticket: dict) -> list[dict]:
    """Return the merge permits that count for a ticket: it is in progress, and each came after its phase 5 record.

    A ticket stop and a new ticket start remove the phase 5 record, so they end the permits before them (#851).
    """
    review = ticket.get("review")
    if ticket["state"] != IMPLEMENTING or not review:
        return []
    return [permit for permit in records(state, "permits") if permit.get("ticket") == ticket["number"]
            and permit.get("time", "") >= review["time"] and permit.get("command")]


def permit_for(state: dict, pr: str | None, head: str) -> tuple[bool, str]:
    """Return whether the run state has a merge permit for a merge of head, and why.

    The hook decides the merge-permit gate with it (#851). A permit counts only while its ticket is in progress
    and after its phase 5 record. The merge names its PR by number, as N or #N, or names no PR; for another form,
    such as a branch, no permit counts. When the merge names a PR number, the permit must name the same number.
    """
    permits = [permit for ticket in state["tickets"] for permit in ticket_permits(state, ticket)
               if permit.get("head") == head]
    if pr is not None:
        number = PR_NUMBER.fullmatch(str(pr))
        if number is None:
            return False, (f"the merge names the PR as {pr}; a merge permit counts only for a merge that names "
                           "the PR by its number, or names no PR")
        permits = [permit for permit in permits if str(permit.get("pr")) == number.group(1)]
        if not permits:
            return False, f"no merge permit for PR #{number.group(1)} at the head {head}"
    if not permits:
        return False, f"no merge permit for the head {head}"
    permit = permits[-1]
    return True, (f"the merge permit of {permit.get('time')} for ticket #{permit.get('ticket')}, "
                  f"PR #{permit.get('pr')}")


def gate_tree(state: dict, facts: dict[int, dict] | None) -> str:
    """Return the work tree that status checks: the work tree of the ticket in progress, or the current one.

    As in position, a ticket that GitHub reports as done is not in progress.
    """
    for ticket in state["tickets"]:
        if facts is not None and ticket["number"] in facts and done(facts[ticket["number"]]):
            continue
        if ticket.get("state") == IMPLEMENTING and os.path.isdir(ticket.get("worktree") or ""):
            return ticket["worktree"]
    return os.getcwd()
