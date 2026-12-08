---
name: panel-review
version: 1.1.0
description: "Use when the user or a project lead asks for a panel review: several models review one PR, plan, finding, or decision separately, and the report shows where they agree and disagree. Not for implementation."
---

# Panel Review

A panel review gives one target to several panelists, each in its own T3 Code
child thread. You run the rounds and compare the answers: add no view of your
own, give no score, and change, post, and write nothing.

1. Choose four panelists: first the models that the caller names, then
   flagship models across enabled providers in `orchestrator_capabilities`,
   such as Claude Opus and Sonnet and GPT Sol and Astra, at high effort.
2. Write one prompt: the target and where to read it, the question, and the
   answer form: a verdict, then numbered findings, each with its location and
   a one-line claim. Panelists only read, and answer in their final message.
3. Round 1 is blind: start one `delegate_task` for each panelist at once, with
   role `review` and only the prompt. Wait for each task, as its `next` says.
4. Before each later round, merge the findings of the round before into one
   numbered list without panelist names, each with its location and claim.
5. Then give each panelist a new `delegate_task` with the prompt and the list,
   and wait again. Each one accepts or rejects each finding with a one-line
   reason, can call a merge wrong, can add a finding, and gives a verdict. Run
   two rounds, or the number that the caller names. With one round, merge as
   step 4 says, and count each finding as accepted by those that gave it.
6. When a panelist ends, read its run with `t3_thread_read`: it is flagged
   when `executedModel` is set and differs from `model`. Leave out a panelist
   that fails or is flagged, also when another model finished the answer, with
   no retry and no substitute, none of its findings in a list, and no later
   round. Ask nobody about the model or effort of a panelist; a stated effort
   is no reason to leave one out. With fewer than two answers, report BLOCKED.
7. Report in your final message, from the last round only, in about 40 lines:
   - Panel: each panelist's model, verdict, and one-line reason; for one left
     out, the reason, the model asked for, and the model that ran or "none".
   - Agreed: the findings that every panelist accepts.
   - Split: the findings with mixed votes, with each side's model and reason,
     and each finding added in the last of two or more rounds, not voted on.
   - Rejected: the findings that every panelist rejects, one line each.
