"""Read, display and select provider targets for t3_project_lead.py."""
from __future__ import annotations

import hashlib
import json
import os
import random
import sys

from dev_skills_lib import jsonstate
from dev_skills_lib.lead import provider_usage, usage_setting
from dev_skills_lib.lead.rules import choice_rule_lines
from dev_skills_lib.lead.state import (Refused, find_lead, load, outside_work_trees, require_lead, working_tree_top,
                                       worktree_tops)
from dev_skills_lib.lead.tasks import find_task

# The provider tiers (#682): one tiers file for each project under the home folder, and a default file for a
# project without one. A tier lists delegate_task targets in the user's order.
TIERS_FILE = "tiers.json"
REQUIRED_KEYS = ("providerInstanceId", "model")
TARGET_KEYS = REQUIRED_KEYS + ("options",)
TIER_KEYS = TARGET_KEYS + ("canWriteSharedGit",)
NO_TIERS = ("dispatch starts each worker on your own provider instance and model, or on the instance that the "
            "user names for its task")
# A lead and its worker on one instance stopped together at a usage limit (#680), so the lead runs outside
# tier 1. The script cannot read the lead's instance; the lead reads it. A flagged worker restarts as the flag
# step says, not by this order.
TIERS_RULE = ("Run tiers choose --task TASK for each new task. At a usage limit, run tiers choose --move TASK "
              "INSTANCE MODEL. "
              "This skips that target and tries its tier first, then the other tiers in order. "
              "It excludes all models flagged on that task across instances. "
              "Add --skip INSTANCE MODEL for each other target known to be unavailable. "
              "The script takes the first eligible tier. It ranks instances in that tier by headroom, highest "
              "first: percent of the limit left / percent of the window left, times 2 for a five-hour window. "
              "It uses the lower of the known five-hour and weekly scores. Ties keep file order and "
              "unscored instances keep their places. Use the first eligible instance. "
              "The script chooses a model at random only among eligible "
              "models on that instance in that tier. Use its result. For a flag, use the task flag route. "
              "Skip every target of an instance at its usage limit. "
              "Your own thread runs outside tier 1: read its "
              "instanceId with t3_thread_configure without modelSelection. When tier 1 lists it, warn the user "
              "that one usage limit can then stop you and your workers. When the user names a provider instance "
              "for a task, use only that instance, as dispatch says. "
              "For tasks marked --writes-git and for close-out, the script skips each Codex target whose "
              "canWriteSharedGit is false in the tiers file. Without the key, a Codex target can write shared "
              "Git state, because a worker runs in your runtime mode. When your thread does not run in "
              "full-access, set canWriteSharedGit to false on each Codex target.")


def tiers_folder() -> str:
    return usage_setting.config_folder()


def default_tiers_file() -> str:
    """Return the path of the default tiers file, which a project without its own file reads (#850)."""
    return os.path.join(tiers_folder(), TIERS_FILE)


def project_tiers_file(key: str) -> str:
    """Return the path of the tiers file of the project `key` (#850): <name>-<hash>, the last part of the key and
    the first 8 hexadecimal characters of its SHA-256, so that two projects with one folder name get two files."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
    return os.path.join(tiers_folder(), "projects", f"{os.path.basename(key)}-{digest}", TIERS_FILE)


def project_key(top: str | None = None) -> str:
    """Return the key of the project at top or the current folder: the real path of the main checkout of its
    repository, which Git lists first, so that the main checkout and each worktree have one key. Outside Git, the
    real path of the folder. Raise OSError when Git cannot name the main checkout."""
    top = top or working_tree_top()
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
            unknown = sorted(set(target) - set(TIER_KEYS))
            if unknown:
                raise Refused(f"tier {number} has the unknown key {', '.join(unknown)}; a target has "
                              f"{', '.join(TIER_KEYS)}")
            for key in REQUIRED_KEYS:
                value = target.get(key)
                if not isinstance(value, str) or not value or any(char.isspace() for char in value):
                    raise Refused(f"each target of tier {number} needs {key}, one word")
            if not isinstance(target.get("canWriteSharedGit", True), bool):
                raise Refused(f"tier {number}: canWriteSharedGit must be a boolean")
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


def worker_target(target: dict) -> dict:
    """Only delegate_task fields belong in the worker request."""
    return {key: value for key, value in target.items() if key in TARGET_KEYS}


def tier_entry(target: dict, usage: dict | None) -> str:
    """Return a tier target as JSON, followed by the note on its usage when `usage` has one (#694)."""
    found = (usage or {}).get(target["providerInstanceId"])
    note = provider_usage.describe(found, target["model"]) if found is not None else ""
    return json.dumps(target) + (f" ({note})" if note else "")


def tiers_lines(tiers: list | None, source: list[str], usage: dict | None = None) -> list[str]:
    """Show the tiers and any usage notes after the source of the tiers file."""
    if tiers is None:
        return source
    return (source
            + [f"Tier {number}: {'; '.join(tier_entry(target, usage) for target in tier)}"
               for number, tier in enumerate(tiers, 1)]
            + [TIERS_RULE])


def usage_folder() -> str | None:
    """Return the lead state folder of this working tree, which keeps the usage readings, or None."""
    try:
        return find_lead(working_tree_top())
    except (Refused, OSError):
        return None


def step_tiers_lines() -> list[str]:
    """Print the instance order and usage notes for dispatch and flag."""
    try:
        tiers, source = load_tiers()
    except Refused as error:
        return [f"Tiers: {error}. Until the user fixes it, pause tasks that write shared Git state. "
                f"For other tasks, work as without a tiers file: {NO_TIERS}."]
    if tiers is None:
        return source
    usage, notes = provider_usage.read_tiers(tiers, folder=usage_folder())
    ordered = [provider_usage.order(tier, usage) for tier in tiers]
    return notes + ([""] if notes else []) + tiers_lines(ordered, source, usage)


def own_tier_first(tiers: list, key: tuple[str, str]) -> list:
    """Try the worker's tier first on a usage limit, a flag, or a provider error."""
    for index, tier in enumerate(tiers):
        if any(target_key(target) == key for target in tier):
            return [tier] + tiers[:index] + tiers[index + 1:]
    return tiers


def without_flagged_models(tiers: list, flags: list) -> list:
    """A flag applies to the model on every instance for the rest of this task."""
    used = {model_name(flag["model"]) for flag in flags}
    return [[target for target in tier if model_name(target["model"]) not in used] for tier in tiers]


def limited(target: dict, usage: dict) -> bool:
    found = usage.get(target["providerInstanceId"])
    return found is not None and (found.at_limit or found.model_limited(target["model"]))


def choices(tiers: list, usage: dict, skipped: set):
    """Yield eligible targets in tier and instance order, drawing models without replacement."""
    for tier in tiers:
        for group in provider_usage.ordered_groups(tier, usage):
            models = [t for t in group if target_key(t) not in skipped and not limited(t, usage)]
            while models:
                target = random.choice(models)
                yield target
                models.remove(target)


def instance_drivers() -> dict | None:
    """Return the driver of each provider instance in the T3 settings file, or None when the file cannot be read
    (#828)."""
    try:
        records = provider_usage.settings_records(provider_usage.settings_file())
    except provider_usage.NotRead:
        return None
    return {instance: record["driver"] for instance, record in records.items()
            if isinstance(record, dict) and isinstance(record.get("driver"), str)}


def instance_kind(instance: str, drivers: dict | None) -> str | None:
    """Return the kind of a provider instance: its driver in `drivers`, or without one, the step kind that its ID
    starts with (#828)."""
    if drivers is not None and instance in drivers:
        return drivers[instance]
    return next((kind for kind in (provider_usage.CODEX_DRIVER, provider_usage.CLAUDE_DRIVER)
                 if instance.casefold().startswith(kind.casefold())), None)


def git_targets(tiers: list, drivers: dict | None) -> tuple[list, list[str]]:
    """Skip Codex targets that the tiers file marks unable to write the main checkout's Git state (#1133)."""
    notes = []

    def eligible(target: dict) -> bool:
        instance = target["providerInstanceId"]
        if instance_kind(instance, drivers) != provider_usage.CODEX_DRIVER or target.get("canWriteSharedGit", True):
            return True
        notes.append(f"Skip {instance} {target['model']}: canWriteSharedGit is false, so it cannot write the "
                     "shared .git folder.")
        return False

    return [[target for target in tier if eligible(target)] for tier in tiers], notes


def choose_target(tiers: list, args) -> str:
    skipped = {(instance, model_name(model)) for instance, model in args.skip}
    if args.move:
        _, instance, model = args.move
        key = instance, model_name(model)
        tiers = own_tier_first(tiers, key)
        skipped.add(key)
    task_name = args.move[0] if args.move else args.task
    task = find_task(load(require_lead()), task_name) if task_name is not None else {}
    if args.instance or args.model:
        tiers = [[target for target in tier
                  if (not args.instance or target["providerInstanceId"] == args.instance)
                  and (not args.model or model_name(target["model"]) == model_name(args.model))]
                 for tier in tiers]
        if not any(tiers):
            return "No matching target in the tiers. Use the user's choice from orchestrator_capabilities."
    if args.move:
        tiers = without_flagged_models(tiers, task.get("flags", []))
    if task.get("writes_git"):
        tiers, reasons = git_targets(tiers, instance_drivers())
        for reason in reasons:
            print(reason, file=sys.stderr)
        if not any(tiers):
            return "No matching target can write the shared .git folder. Ask the user for an eligible target."
    usage, notes = provider_usage.read_tiers(tiers, folder=usage_folder())
    for note in notes:
        print(note, file=sys.stderr)
    target = next(choices(tiers, usage, skipped), None)
    if target is not None:
        return json.dumps(worker_target(target))
    return "Wait for a reset. No eligible tier target remains."


def usage_setting_lines() -> list[str]:
    """Show for each Codex instance its T3 usage access, its usage setting, and whether the lead may read its usage.
    Start no usage read."""
    path = provider_usage.settings_file()
    settings = usage_setting.load_or_error()
    lines = [f"Usage settings file: {usage_setting.settings_path()}"]
    saved = {} if isinstance(settings, usage_setting.NotValid) else settings
    try:
        records, missing = provider_usage.settings_records(path), "no Codex instance in T3"
    except provider_usage.NotRead as error:
        records, missing = {}, "T3 usageAccess unknown"
        lines.append(f"No Codex usage is read: {error}")
    if saved is not settings:
        lines.append(f"No Codex usage is read: {settings}")
    codex = [name for name, record in records.items()
             if isinstance(record, dict) and record.get("driver") == provider_usage.CODEX_DRIVER]
    for name in codex:
        _, reason = provider_usage.codex_access(name, records, path, settings)
        own = saved[name]["setting"] if name in saved else "inherit" if saved is settings else "unknown"
        lines.append(f"{name}: T3 usageAccess {json.dumps(provider_usage.codex_t3_access(records[name]))}; "
                     f"usage setting {own}; {f'not read: {reason}' if reason else 'may be read'}")
    return lines + [f"{name}: {missing}; usage setting {entry['setting']}"
                    for name, entry in saved.items() if name not in codex]


def set_usage_setting(setting: str, instance: str | None) -> None:
    """Record or clear the usage setting of a Codex instance. Refuse an allow or a deny without a known login."""
    if instance is None:
        raise Refused(f"name the instance: tiers usage {setting} INSTANCE")
    home = None
    try:
        if setting != usage_setting.INHERIT:
            path = provider_usage.settings_file()
            home = provider_usage.codex_home(instance, provider_usage.settings_records(path), path)
            if home is None:
                raise Refused(f"{instance} is no Codex instance in the T3 settings file {path}")
        usage_setting.save(instance, setting, home)
    except (provider_usage.NotRead, usage_setting.NotValid) as error:
        raise Refused(str(error)) from None
    except (OSError, ValueError) as error:
        raise Refused(f"cannot write the usage settings file {usage_setting.settings_path()}: {error}") from None


def cmd_tiers(args) -> str:
    """Choose one target, or display the configured tiers after an optional update."""
    if args.action == "choose":
        # Standard error keeps the chosen target on standard output parseable.
        for line in choice_rule_lines("flag" if args.move else "dispatch"):
            print(line, file=sys.stderr)
        tiers, source = load_tiers()
        if not tiers:
            return "\n".join(source)
        return choose_target(tiers, args)
    if args.action == "usage":
        if args.setting:
            set_usage_setting(args.setting, args.instance)
        return "\n".join(usage_setting_lines())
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
