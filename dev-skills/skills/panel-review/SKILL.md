---
name: panel-review
version: 1.0.0
description: "Use when the user or a project lead asks for a panel review: several models review one PR, plan, finding, or decision separately, and the report shows where they agree and disagree. Not for implementation."
---

# Panel Review

A panel review gives one target to several panelists, each in its own T3 Code
task. You run the rounds and compare the answers: add no view of your own, and
change, post, and write nothing.

1. Choose four panelists: the models that the caller names, else flagship
   models spread over the enabled providers in `orchestrator_capabilities`,
   such as Claude Opus and Sonnet and GPT Sol and Astra, at high effort.
2. Write one brief: the target and where to read it, the question, and the
   answer form: a verdict, then numbered findings, each with its location and
   a one-line claim. Panelists only read, and answer in their final message.
3. Round 1 is blind: start one `delegate_task` for each panelist at once, with
   role `review` and only the brief. Wait until every panelist ends.
4. Before each later round, merge the findings of the round before into one
   numbered list without panelist names. Each finding keeps its location and
   its claim.
5. In each later round, start a new `delegate_task` for each panelist with the
   brief and the list. Each panelist accepts or rejects each finding with a
   one-line reason, can say that a merge is wrong, can add a finding, and
   gives a verdict. Wait until every panelist ends. Run two rounds, or the
   number that the caller names.
6. Leave out a panelist that fails, such as a flagged model, with no retry and
   no substitute. With fewer than two answers, report BLOCKED.
7. Report from the last round only, in about 40 lines. After a single round,
   a panelist accepts only the findings that it gives.
   - Panel: each model that answered, its verdict, and a one-line reason.
   - Agreed: the findings that every panelist accepts.
   - Split: the findings with mixed votes, with the names and the one-line
     reason of each side. A finding added in the last round goes here, as not
     voted on.
   - Rejected: the findings that every panelist rejects, one line each.
