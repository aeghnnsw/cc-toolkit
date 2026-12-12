"""The commands of t3_project_lead.py for the items that wait on the user, the lead's decisions, and the user
rules: wait, done, decision, and rule.

t3_project_lead.py and changes.py import this module.
"""
from __future__ import annotations

import re
import shlex
import subprocess
import sys
from pathlib import Path

from dev_skills_lib.lead.gate import GTD_CONTRACT, GTD_SCRIPT, THREAD_LINK, is_thread_link
from dev_skills_lib.lead.state import DONE, SETTLED, Refused, outside_work_trees, plural
from dev_skills_lib.lead.tasks import (
    accepted, busy_task, evidence_refusal, find_task, item_body, link, same_thread, settle_items, settle_refusal, text,
    waiting_items, worker_link)
from dev_skills_lib.lead.view import item_text

# A decision label of the lead at the start of a decision's text, such as "D189: " (#614).
DECISION_LABEL = re.compile(r"D(\d+)(?:[\s:;,.)-]+|$)")
# The start of a worker's Recommended line, which the lead may paste with the line (#800).
RECOMMENDED = re.compile(r"\s*[*_]*recommended:[*_]*\s*", re.IGNORECASE)


def change_wait_settles(state, args, time):
    """Give the settle of a task's worker to the user, when T3 refused it (#633).

    The task keeps its state, so that cleanup keeps its worktree while the thread is open. While the item
    waits, no due line settles the worker; done records the task as settled.
    """
    if args.task or args.decisions is not None or args.link or args.recommend:
        raise Refused("a settle item takes only a text: it points to the worker's thread")
    task = find_task(state, args.settles)
    reason = settle_refusal(state, task)
    if reason:
        raise Refused(reason)
    name = task["name"]
    if not task["worker"]:
        raise Refused(f"{name} has no worker: run task settled {name}")
    open_item = settle_items(state).get(task["worker"])
    if open_item is not None:
        raise Refused(f"item {open_item['number']} already gives the settle of {name} to the user")
    body = item_body(args.text) if args.text is not None else "Settle the worker thread"
    item = add_item(state, time, body=body, task=task, settles=True)
    number = item["number"]
    return (f"Item {number} added: {item_text(item)} Run done {number} when the user settled the thread; "
            f"done records {name} as settled."), {"item": number, "to": "open", "task": name, "settles": True}


def change_wait_answer_in(state, args, time):
    """Add an item that the user answers in a worker's thread (#611).

    The waiting list prints the item in its own section, whose heading tells the user to answer in the worker's
    thread, with its number, so that the user can name it (#783); a due line tells the lead when to run done. An
    answer that the user gives elsewhere still reaches the worker as an approval relay.
    """
    if args.task or args.decisions is not None or args.link or args.settles is not None:
        raise Refused("an --answer-in item takes only a text and --recommend: it points to the worker's thread")
    if args.text is None:
        raise Refused("an --answer-in item needs a text: the step and its exact commands")
    item = add_item(state, time, body=item_body(args.text), item_link=worker_link(args.answer_in),
                    recommend=lead_recommendation(args, "an --answer-in item"), answer_in=True)
    number = item["number"]
    return (f"Item {number} added: {item_text(item)} Ask the user to type the answer in that thread. Run done "
            f"{number} when the worker resumes."), {"item": number, "to": "open", "answer_in": item["link"]}


def capture_renderer(host: str) -> Path | None:
    """Find the installed renderer for this host without running it or reading the GTD binding."""
    resolver = Path(__file__).resolve().parents[2] / "resolve_skill.py"
    skill = "productivity-skills:gtd-inbox"
    try:
        result = subprocess.run([sys.executable, str(resolver), "--host", host, "--model-invoked", skill],
                                capture_output=True, text=True, timeout=10, check=True)
        path = Path(result.stdout.removeprefix(skill + " ").rstrip("\n"))
        root = path.parent.parent.parent
        renderer = root / "scripts" / GTD_SCRIPT
        if (renderer.is_file() and renderer.resolve() == renderer
                and (root / "references" / GTD_CONTRACT).is_file() and outside_work_trees(str(root))):
            return renderer
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def capture_guidance(host: str, source: str, number: int) -> str:
    renderer = capture_renderer(host)
    notes = ("Follow gtd-inbox. Put any worker link in Context. Start the notes with\n"
             f"Source: {source}, item {number}")
    if renderer is None:
        return f"{notes}\nCannot locate the installed GTD renderer for {host}. Check the active gtd-inbox skill."
    command = f"uv run --no-project --python '>=3.11' python {shlex.quote(str(renderer))} --config '<binding-copy.json>'"
    return (f"{notes}\nCheck once per source. Skip pending inbox items and open actions with the same "
            "source and decision, finding or result.\n"
            f"{command} read --source '{source}'\n"
            "Group this turn's new captures in batches of up to 20, one create per capture. "
            "Use one prepare and one connected SQL call per batch.\n"
            f"{command} prepare '<request.json>' '<operations-json>'")


def change_wait(state, args, time):
    if args.capture:
        host, source = args.capture
        if host not in ("claude", "codex", "antigravity"):
            raise Refused("--capture needs claude, codex or antigravity")
        if not is_thread_link(re.fullmatch(THREAD_LINK, source)) or not same_thread(source, state["owner"]):
            raise Refused("--capture needs the link of this lead thread from t3_thread_read")
    if args.answer_in is not None:
        return change_wait_answer_in(state, args, time)
    if args.settles is not None:
        return change_wait_settles(state, args, time)
    task = find_task(state, args.task) if args.task else None
    recommend_lines = []
    if task is not None:
        if args.text is not None or args.link:
            # The lead does not restate a worker's question (#554): it copies only the worker's Recommended lines.
            raise Refused("a worker item takes only --decisions and --recommend: it holds no text of the "
                          "worker's decisions, only the worker's Recommended lines, and it points to the "
                          "worker's thread")
        if not task["worker"]:
            raise Refused(f"{task['name']} has no worker; add the item without --task")
        recommend_lines = worker_recommendations(task, args.recommend, args.decisions)
    if args.text is None and task is None:
        raise Refused("give the item's text, or --task for a worker that waits")
    if args.decisions is not None and args.decisions < 1:
        raise Refused("the number of decisions is positive")
    # A finished task's worker may be unpinned, and T3 may have settled it (#679). A cancel ends the wait, and
    # a busy task keeps the thread pinned.
    pin = (f" Pin the worker of {task['name']} again with t3_thread_organize; when it is settled, unsettle it "
           "first.") if (task is not None and accepted(task) and not waiting_items(state, task)
                         and busy_task(state, task["worker"], task) is None) else ""
    item = add_item(state, time, body=item_body(args.text) if args.text is not None else None,
                    task=task, decisions=args.decisions,
                    item_link=link(args.link, "link") if args.link else None,
                    recommend=lead_recommendation(args, "an item without --task") if task is None else None,
                    recommend_lines=recommend_lines)
    number = item["number"]
    # An item without a link gives the user no child thread to open (#796). Some decisions have none, so the
    # item stays.
    unlinked = "" if item["link"] else (f" Item {number} has no thread link. When a worker's thread holds this "
                                        f"decision, run done {number} and add it again with --link <thread link>.")
    return f"Item {number} added: {item_text(item)}{pin}{unlinked}", {"item": number, "to": "open",
                                                                     "task": item["task"]}


def add_item(state: dict, time: str, body: str | None = None, task: dict | None = None,
             decisions: int | None = None, item_link: str | None = None,
             recommend: str | None = None, settles: bool = False, answer_in: bool = False,
             recommend_lines: list[str] | None = None) -> dict:
    """Add a waiting item. A worker item points to the worker's thread, and `recommend_lines` are the worker's
    Recommended lines. They go in a field of their own: an older script reads "recommend" as one text.

    An item for a task that is verified, closed out, cancelled, or settled holds decisions of the
    worker's final report, or the talk of a talk task: no due line offers done for it, because only the user
    ends it. A settle item gives the settle of the task's worker to the user; only the user ends it too. An
    --answer-in item waits for the user's answer in a worker's thread.
    """
    if body is None:
        body = plural(decisions, "decision") if decisions else "waits on you"
    item = {"number": state["next_item"], "text": body, "task": task["name"] if task else None,
            "link": item_link or (task["worker"] if task else None), "decisions": decisions,
            "recommend": recommend, "opened": time}
    if recommend_lines:
        item["recommend_lines"] = recommend_lines
    if settles:
        item["settles"] = True
    elif answer_in:
        item["answer_in"] = True
    elif task is not None and task["state"] in DONE:
        item["from_report"] = True
    state["items"].append(item)
    state["next_item"] += 1
    return item


def worker_recommendations(task: dict, given: list[str] | None, decisions: int | None) -> list[str]:
    """Return the worker's Recommended lines of a worker item: at most one for each decision, each
    copied word for word from the worker's report. A leading "Recommended:", in any case and with Markdown
    emphasis, is removed. The worker of a scientific task keeps the scientific detail, so its item takes none."""
    lines = given or []
    if lines and task["scientific"]:
        raise Refused(f"{task['name']} is scientific: its worker item takes no --recommend. The worker keeps the "
                      "scientific detail, and the item points to its thread")
    if len(lines) > (decisions or 0):
        raise Refused(f"a worker item takes at most one --recommend for each decision: {len(lines)} for "
                      f"{plural(decisions or 0, 'decision')}")
    return [text(line[match.end():] if (match := RECOMMENDED.match(line)) else line, "Recommended line")
            for line in lines]


def lead_recommendation(args, what: str) -> str | None:
    """Return the one --recommend of an item of the lead, or None. Only a worker item takes several."""
    if not args.recommend:
        return None
    if len(args.recommend) > 1:
        raise Refused(f"{what} takes one --recommend")
    return text(args.recommend[0], "recommendation")


def change_done(state, args, time):
    for item in state["items"]:
        if item["number"] == args.number:
            state["items"].remove(item)
            message, event = f"Item {args.number} is done.", {"item": args.number, "to": "done"}
            task = find_task(state, item["task"]) if item.get("settles") else None
            if task is not None and task["state"] != SETTLED:
                reason = evidence_refusal(state, task["worker"])
                if reason:
                    raise Refused(reason)
                task["state"], task["changed"] = SETTLED, time
                event["settled"] = task["name"]
                message += f" {task['name']} is settled."
            elif not item.get("settles"):
                message += unpin_after_wait(state, item)
            return message, event
    raise Refused(f"no waiting item {args.number}")


def unpin_after_wait(state: dict, item: dict) -> str:
    """Return the line that unpins the worker of a finished task when the done item was its last waiting item
    (#679), or "". A running task keeps its worker pinned, and so does a worker that a busy task runs on."""
    if item["task"]:
        task = next((other for other in state["tasks"] if other["name"] == item["task"]), None)
    elif item.get("answer_in"):
        task = next((other for other in reversed(state["tasks"]) if other["worker"] == item["link"]), None)
    else:
        return ""
    if (task is None or not task["worker"] or not accepted(task) or waiting_items(state, task)
            or busy_task(state, task["worker"], task)):
        return ""
    reason = evidence_refusal(state, task["worker"])
    if reason:
        return " " + reason
    if task["state"] == SETTLED:
        # The lead unsettled and pinned the worker for a new item (wait --task).
        return f" Nothing of {task['name']} waits on the user: unpin and settle its worker {task['worker']} again."
    return (f" Nothing of {task['name']} waits on the user: unpin its worker {task['worker']} with "
            "t3_thread_organize.")


def change_decision_add(state, args, time):
    number, value = state["next_decision"], " ".join(args.text.split())
    label = DECISION_LABEL.match(value)
    if label:
        # A lead stored 33 decisions under IDs 14 below the labels in their texts (#614).
        if int(label.group(1)) != number:
            raise Refused(f"the decision starts with the label D{label.group(1)}, but its ID is D{number}. Give "
                          "the text without a label, and cite the ID that the script prints. When the user "
                          "numbers the decisions from another number, run decision start <N> first")
        # The ID replaces a label equal to it, which then does not count toward the limit.
        value = value[label.end():]
    decision = {"id": f"D{number}", "text": text(value, "decision"), "added": time}
    state["decisions"].append(decision)
    state["next_decision"] += 1
    return f"{decision['id']}: decision added.", {"decision": decision["id"], "to": "added"}


def change_decision_start(state, args, time):
    """Set the number of the next decision ID, so that the IDs continue the user's numbers (#642)."""
    if args.number < 1:
        raise Refused("a decision number is positive")
    # The number only moves forward, so that no two decisions, also a dropped one, have the same ID.
    if args.number < state["next_decision"]:
        raise Refused(f"the next decision is D{state['next_decision']}; decision start takes "
                      f"{state['next_decision']} or a higher number, so that no two decisions, also a dropped "
                      "one, have the same ID")
    state["next_decision"] = args.number
    return f"The next decision is D{args.number}.", {"next_decision": args.number}


def change_decision_drop(state, args, time):
    for decision in state["decisions"]:
        if decision["id"] == args.id:
            state["decisions"].remove(decision)
            return f"Decision {args.id} dropped.", {"decision": args.id, "to": "dropped"}
    raise Refused(f"no decision {args.id}")


def change_rule_add(state, args, time):
    """Add a user rule, with the step that makes it due (#786). A context summary dropped such a rule from a lead's
    decisions, which no step prints, and the lead missed it for 11 h."""
    number = state.get("next_rule", 1)
    rule = {"id": f"R{number}", "text": text(args.text, "rule"), "when": args.when, "added": time}
    state.setdefault("rules", []).append(rule)
    state["next_rule"] = number + 1
    return f"{rule['id']}: rule added.", {"rule": rule["id"], "when": args.when}


def change_rule_drop(state, args, time):
    for rule in state.get("rules", []):
        if rule["id"] == args.id:
            state["rules"].remove(rule)
            return f"Rule {args.id} dropped.", {"rule": args.id, "to": "dropped"}
    raise Refused(f"no rule {args.id}")
