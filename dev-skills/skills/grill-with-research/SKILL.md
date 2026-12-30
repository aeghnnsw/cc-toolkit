---
name: grill-with-research
version: 1.9.0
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

Otherwise, follow the resolved `SKILL.md`.

## Research

Before each round, research the facts its questions need: code, consumers,
tests, docs, glossary, ADRs, issues, and PRs, one fresh sub-agent per
independent question. Also search for each replaced rule's old wording. Trace
gaps to external primary sources. Code or recency alone proves no intent;
research never sets preferences. Summarize findings and gaps.

Research may run scripts in the planning folder, where cited scripts stay, or in
one `mktemp -d "${TMPDIR:-/tmp}/grill-with-research.XXXXXX"` folder removed by
path. Research never edits tracked files, installs into the project
environment, or changes shared state (pushes, issues, PRs, messages). A
citable scientific result needs a cited run.

## Planning folder

Unless the repository documents a planning folder, run this command in
the checkout where the session started, without `--issue <issue>` until an
issue exists, then again:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/planning_folder.py" <slug> --issue <issue>
```

It prints the folder and the next free `dev-skills:step-workflow` prefix, which
grilling takes. Tell the user when it changes `info/exclude`. Nothing outside
the folder links to it.
`<step>_research.md` has one section per question ID: finding, source, status
(verified, assumed, pending, or unresolved), and cited files. Name other files
`<step>_<n>_<name>`.

## Domain records

Unlike research, domain modeling edits tracked files: write settled terms,
agreed ADRs, and index links in this worktree, uncommitted. If forbidden, draft
the full text in the planning folder. Before finishing, report each term and
ADR with its path, or why none is needed.

## Question filter

Drop duplicates, checklists, requests to approve research, and questions that
research or the conversation settles or that cannot change the plan. Pending
research holds a question; missing access does not. Narrow broad questions to
their open part. Settle routine, reversible details by convention; state
material assumptions.

Ask the rest as `grilling` does, with evidence, options, a recommendation, and
why the user must decide. Define each code or short name in plain words before
a question uses it. After each answer, research what changed and reopen
affected decisions. If an answer skips a recommendation's condition, ask about
it. Record conditions and promised issues with the decision. Open no issue
during grilling. When no decision remains, finish as `grilling` does.
