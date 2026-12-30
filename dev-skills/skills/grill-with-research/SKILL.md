---
name: grill-with-research
version: 1.10.0
description: Research the project, then grill the user only on decisions that research cannot settle; records glossary terms and ADRs. Use when the user asks to grill or stress-test a plan, design, or issue in the current project.
---

# Grill With Research

Start no implementation. Start automode only when the task names it for
after the user approves the design.

## Load the Matt skills

Invoke and follow `mattpocock-skills:grilling` and
`mattpocock-skills:domain-modeling` with the Skill tool. If the tool lacks one,
resolve its path:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/resolve_skill.py" --model-invoked \
  mattpocock-skills:grilling mattpocock-skills:domain-modeling
```

Stop, report the blocker, and use no other workflow when:

- The Skill tool refuses a Matt skill.
- The resolver exits with status 3: a Matt skill is user-invoked.
- A Matt skill cannot load.

## Research

Before each round, research what its questions need: code, consumers, tests,
docs, glossary, ADRs, issues, PRs. Also search for each replaced rule's old
wording. Trace gaps to external primary sources. Code or recency alone proves
no intent. Summarize findings and gaps.

Research may run scripts in the planning folder, where cited scripts stay, or in
one `mktemp -d "${TMPDIR:-/tmp}/grill-with-research.XXXXXX"` folder removed by
path. Research never edits tracked files or changes the project environment or
shared state (pushes, issues, PRs, messages). A citable scientific result needs
a cited run.

## Planning folder

Unless the repository documents one, run this in the checkout where the session
started, without `--issue <issue>` until an issue exists, then again:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/planning_folder.py" <slug> --issue <issue>
```

It prints the folder and the next free `dev-skills:step-workflow` prefix, which
grilling takes. Nothing outside links to the folder. Tell the user when it
changes `info/exclude`.
`<step>_research.md` has one section per question ID: finding, source, and status
(verified, assumed, pending, or unresolved).

## Domain records

Unlike research, domain modeling edits tracked files: write settled terms,
agreed ADRs, and index links in this worktree, uncommitted. If forbidden, draft
the full text in the planning folder. Before finishing, report each term and
ADR with its path, or why none is needed.

## Question filter

Drop checklists, approvals of research, and questions that are settled or cannot
change the plan. Missing access holds no question. Narrow broad questions to
open parts. Settle routine, reversible details by convention; state material
assumptions.

Ask the rest as `grilling` does, with evidence, options, and why the user must
decide. Define each code or short name in plain words before a question uses it.
After each answer, research what changed and reopen affected decisions. If an
answer skips a recommendation's condition, ask about it. Record conditions and
promised issues with the decision. Open no issue during grilling.

## Spec

After the user confirms a design to build, write its spec if the task or lead
asks, as `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/matt_automode.py" rules spec` says.
Update the work's issue, else open one. Compare it with each user decision.
Report its link and each point the user did not decide.
