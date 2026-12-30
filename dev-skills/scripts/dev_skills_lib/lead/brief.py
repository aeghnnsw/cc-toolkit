"""Check the fixed instructions in a project lead's worker brief."""
from __future__ import annotations

import re

from dev_skills_lib.lead import routine

SKILL = re.compile(r"(?<![\w/])[/$](?:dev-skills:)?(matt-automode|grill-with-research|panel-review)\b")
# The title of a worker thread can quote the first line of its brief.
THREAD_LINK = re.compile(r"\[[^\]]*\]\(t3-thread:[^)]*\)")


def quoted(text: str, label: str) -> str:
    """Read one quoted instruction after its step label."""
    _, mark, rest = text.partition(label + ' "')
    line, end, _ = rest.partition('"')
    if not mark or not end or not line:
        raise ValueError(f"Cannot read the instruction after {label}")
    return line


def sentences(block: str) -> list[str]:
    return re.split(r"(?<=\.) (?=[A-Z])", block)


def closeout_lines(step: str) -> list[str]:
    """Read the fixed directions around the lead's batch and history details."""
    batch, commands = step.rsplit("Then write:", 1)
    rules, paths, history, _scientific = re.findall(r'"([^"]+)"', commands)
    return [quoted(batch, "Then write:"), quoted(batch, "Add"), rules, paths, history]


def report_lines(steps: dict[str, str], text: str) -> list[str]:
    """A discovery worker gets its report form from the discovery brief."""
    report = quoted(steps["brief"], "Last line:")
    for step in ("discover", "dispatch"):
        replacement = quoted(steps[step], 'replace "with evidence and links" with')
        if report.replace("with evidence and links", replacement) in text:
            if step == "discover":
                return [quoted(steps["DISCOVERY_BRIEF"], "Discovery brief:")]
            return []
    return [report]


def missing_lines(lead, task: str) -> list[str]:
    """Return the missing instructions, independent of Markdown wrapping."""
    steps = {name: " ".join(part.split()) for name, part in lead.read_steps().items()}
    brief, dispatch = steps["brief"], steps["dispatch"]
    text = " ".join(task.split())
    common = re.search(r'Every brief also says: "([^"]+)" and "([^"]+)" and "([^"]+)"', brief)
    if not common:
        raise ValueError("Cannot read the required lines of the brief step.")
    gtd, questions, search = common.groups()
    required = [gtd, quoted(brief, "Copy this line word for word into every brief:"),
                quoted(brief, "Every brief has the project line:"), quoted(dispatch, "Add:")]

    # T3 receives the brief before task start, without a task kind. A verification
    # or panel check can omit line 2. A close-out has its own questions and report.
    commands = THREAD_LINK.sub("", text)
    skill = SKILL.search(commands.partition(". ")[0])
    closeout = quoted(steps["CLOSEOUT_RULE"], "Close-out rule:")
    directions = closeout_lines(steps["closeout"])
    cleanup = next(line for line in sentences(closeout) if "repo-cleanup" in line)
    if not skill and (cleanup in text or directions[0] in text):
        questions = closeout
        required.extend(directions)
    else:
        # Text before the skill must not hide an open design, so its check reads the whole brief.
        first = SKILL.search(commands)
        design = first and first[1] == "grill-with-research"
        if design or (skill and skill[1] != "panel-review"):
            required.append(quoted(brief, "Line 2:"))
        if design:
            required.append(quoted(brief, "grill-with-research briefs add:"))
        required.append(search)
        required.extend(routine.job_rule().splitlines())
        required.extend(report_lines(steps, text))

    # Name each omitted sentence in the question block, including the relay and
    # sandbox rules. Expand paths last because a folder name can contain quotes.
    required.extend(sentences(questions))
    lines = (" ".join(lead.with_relay_path(line).split()) for line in required)
    return [line for line in lines if line not in text]
