"""The provider tiers of t3_project_lead.py: the tiers file of each project and the default file, and the tiers
lines that tiers, dispatch, and flag print. codex_usage.py, a sibling of the script, imports through the sys.path of
the script."""
from __future__ import annotations

import hashlib
import json
import os

import codex_usage
from dev_skills_lib import jsonstate
from dev_skills_lib.lead.state import Refused, outside_work_trees, working_tree_top, worktree_tops

# The provider tiers (#682): one tiers file for each project under the home folder, and a default file for a
# project without one. A tier lists delegate_task targets in the user's order; dispatch, flag, and task flag put its
# Codex targets in order of weekly headroom.
TIERS_FOLDER = os.path.join(".config", "cc-toolkit", "t3-project-lead")
TIERS_FILE = "tiers.json"
REQUIRED_KEYS = ("providerInstanceId", "model")
TARGET_KEYS = REQUIRED_KEYS + ("options",)
NO_TIERS = ("dispatch starts each worker on your own provider instance and model, or on the instance that the "
            "user names for its task")
# A lead and its worker on one instance stopped together at a usage limit (#680), so the lead runs outside
# tier 1. The script cannot read the lead's instance; the lead reads it. A flagged worker restarts as the flag
# step says, not by this order.
TIERS_RULE = ("Start the worker of each new task on the first target in tier order that has not hit its usage "
              "limit, with its providerInstanceId, model, and options. Move a worker at a usage limit to another "
              "target of its tier that has not hit its usage limit. That target can be another model on the same "
              "instance. When its tier has no such target, take the first one of the other tiers, in tier order. "
              "In dispatch, flag, and task flag, the Codex instances of a tier come in order of weekly headroom, "
              "and an instance at its usage limit says until when: skip each of its targets. "
              "Your own thread runs outside tier 1: read its "
              "instanceId with t3_thread_configure without modelSelection. When tier 1 lists it, warn the user "
              "that one usage limit can then stop you and your workers. When the user names a provider instance "
              "for a task, its worker starts on that instance, as dispatch says.")


def tiers_folder() -> str:
    return os.path.join(os.path.expanduser("~"), TIERS_FOLDER)


def default_tiers_file() -> str:
    """Return the path of the default tiers file, which a project without its own file reads (#850)."""
    return os.path.join(tiers_folder(), TIERS_FILE)


def project_tiers_file(key: str) -> str:
    """Return the path of the tiers file of the project `key` (#850): <name>-<hash>, the last part of the key and
    the first 8 hexadecimal characters of its SHA-256, so that two projects with one folder name get two files."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return os.path.join(tiers_folder(), "projects", f"{os.path.basename(key)}-{digest}", TIERS_FILE)


def project_key() -> str:
    """Return the key of the project of the current folder (#850): the real path of the main checkout of its
    repository, which Git lists first, so that the main checkout and each worktree have one key. Outside Git, the
    real path of the folder. Raise OSError when Git cannot name the main checkout."""
    top = working_tree_top()
    if outside_work_trees(top):
        return os.path.realpath(top)
    trees = worktree_tops(top)
    if not trees:
        raise OSError("git worktree list names no worktree")
    return os.path.realpath(trees[0])


def model_name(model: str) -> str:
    """Return a model ID in lower case, without a context-window suffix such as [1m]."""
    return model.casefold().split("[")[0]


def target_key(target: dict) -> tuple[str, str]:
    """Return the instance and the model name of a target, which share one usage limit."""
    return target["providerInstanceId"], model_name(target["model"])


def check_tiers(tiers) -> list:
    """Return `tiers` when it is a non-empty list of tiers, and each tier a non-empty list of delegate_task
    targets with no instance and model in two targets; else raise Refused. One instance can have two models
    (#942); two targets with one model share one usage limit, so the lead never takes the second."""
    if not isinstance(tiers, list) or not tiers:
        raise Refused("the tiers must be a non-empty JSON list of tiers")
    seen = set()
    for number, tier in enumerate(tiers, 1):
        if not isinstance(tier, list) or not tier or not all(isinstance(target, dict) for target in tier):
            raise Refused(f"tier {number} must be a non-empty list of JSON objects")
        for target in tier:
            unknown = sorted(set(target) - set(TARGET_KEYS))
            if unknown:
                raise Refused(f"tier {number} has the unknown key {', '.join(unknown)}; a target has "
                              f"{', '.join(TARGET_KEYS)}")
            for key in REQUIRED_KEYS:
                value = target.get(key)
                if not isinstance(value, str) or not value or any(char.isspace() for char in value):
                    raise Refused(f"each target of tier {number} needs {key}, one word")
            options = target.get("options", {})
            if not isinstance(options, dict) or not all(isinstance(value, (str, bool)) for value in options.values()):
                raise Refused(f"the options of tier {number} must be an object of string or boolean values")
            if target_key(target) in seen:
                raise Refused(f"{target['providerInstanceId']} with {target['model']} is in two targets")
            seen.add(target_key(target))
    return tiers


def read_tiers_file(path: str) -> list | None:
    """Return the tiers of the tiers file `path`, or None when there is no file. Raise Refused when the file
    cannot be read or is not a tiers file."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refused(f"cannot read the tiers file {path}: {error}") from None
    try:
        return check_tiers(data.get("tiers") if isinstance(data, dict) else None)
    except Refused as error:
        raise Refused(f"the tiers file {path} is not valid: {error}") from None


def load_tiers() -> tuple[list | None, list[str]]:
    """Return the tiers of the project, and the lines that name their file (#850). A project file replaces the
    default file as a whole. When Git cannot name the project, the default file applies, and the first line names
    the Git error; so does the error of a default file that is not valid. Without tiers, the lines say what
    dispatch does. Raise Refused when the file that applies cannot be read or is not a tiers file: a project file
    that is not valid does not fall back to the default file."""
    default = default_tiers_file()
    try:
        key = project_key()
    except OSError as error:
        note = f"Tiers: Git cannot name the project: {error}. The default file applies."
        try:
            tiers = read_tiers_file(default)
        except Refused as refused:
            raise Refused(f"Git cannot name the project: {error}; the default file applies: {refused}") from None
        if tiers is None:
            return None, [note, f"No tiers file at {default}, the default file: {NO_TIERS}."]
        return tiers, [note, f"Tiers file: {default}, the default file."]
    path = project_tiers_file(key)
    tiers = read_tiers_file(path)
    if tiers is not None:
        return tiers, [f"Tiers file: {path}, the file of the project {key}."]
    tiers = read_tiers_file(default)
    if tiers is None:
        return None, [f"No tiers file at {path}, the file of the project {key}, or at {default}, the default file: "
                      f"{NO_TIERS}."]
    return tiers, [f"Tiers file: {default}, the default file: the project {key} has no file at {path}."]


def tier_entry(target: dict, usage: dict | None) -> str:
    """Return a tier target as JSON, followed by the note on its Codex usage when `usage` has one (#694)."""
    found = (usage or {}).get(target["providerInstanceId"])
    note = codex_usage.describe(found) if found is not None else ""
    return json.dumps(target) + (f" ({note})" if note else "")


def tiers_lines(tiers: list | None, source: list[str], usage: dict | None = None) -> list[str]:
    """Return the tiers lines that tiers, dispatch, and flag print, after the `source` lines of load_tiers. `usage`
    gives the Codex usage of each instance that dispatch and flag read, which follows its target."""
    if tiers is None:
        return source
    return (source
            + [f"Tier {number}: {'; '.join(tier_entry(target, usage) for target in tier)}"
               for number, tier in enumerate(tiers, 1)]
            + [TIERS_RULE])


def step_tiers_lines() -> list[str]:
    """Return the tiers lines after the dispatch or flag text, with the Codex targets of each tier in order of
    weekly headroom (#694). The lines on Codex targets without a weekly headroom come first, so a step without a
    headroom prints the tiers as `tiers` does. A file that cannot be read does not stop the step."""
    try:
        tiers, source = load_tiers()
    except Refused as error:
        return [f"Tiers: {error}. Until the user fixes it, work as without a tiers file: {NO_TIERS}."]
    if tiers is None:
        return source
    usage, notes = codex_usage.read_tiers(tiers)
    ordered = [codex_usage.order(tier, usage) for tier in tiers]
    return notes + ([""] if notes else []) + tiers_lines(ordered, source, usage)


def cmd_tiers(args) -> str:
    """Print the tiers of the project. `tiers set` writes the tiers file of the project, and `tiers set --default`
    the default file (#850); both then print what `tiers` prints."""
    if args.action == "set":
        try:
            tiers = check_tiers(json.loads(args.tiers))
        except ValueError as error:
            raise Refused(f"the tiers are not JSON: {error}") from None
        if args.default:
            path, data = default_tiers_file(), {"tiers": tiers}
        else:
            try:
                key = project_key()
            except OSError as error:
                raise Refused(f"Git cannot name the project: {error}. Run tiers set --default to change the default "
                              "file") from None
            path, data = project_tiers_file(key), {"project": key, "tiers": tiers}
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            jsonstate.write_json(path, data)
        except OSError as error:
            raise Refused(f"cannot write the tiers file {path}: {error}") from None
    return "\n".join(tiers_lines(*load_tiers()))
