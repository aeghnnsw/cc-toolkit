# Prune mode

Prune mode makes a steering file shorter. A steering file tells an agent how to work, such as `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, a contributor guide, a skill, a skill reference, or an agent definition. A rule that a check already enforces moves out of the file, and a rule that needs judgment stays.

Use prune mode when the user asks to prune a steering file, or when a word limit check of a steering file fails. Prune the files that the user names, or the files that the check reports.

## Steps

1. Count the words of each file with `wc -w <file>`. Read the limit of the file from the check, when the project has one.
2. List each rule of the file: each statement that tells an agent what to do or what not to do.
3. For each rule, search the tests, hooks, scripts, and CI configuration of the project for a check that enforces it. Read the check. A matching name alone is not evidence. Classify the rule:
   - **Enforced**: a test, hook, or script already enforces the rule. Replace the rule with a one-line pointer to that check, such as "`tests/test_prose_width.py` checks the line width."
   - **Checkable**: no check enforces the rule, but a test, hook, or script could. Keep the rule. Draft a proposal issue for that check: the rule, the check, and where the check runs. File the issue only when the user or the instructions of the project say to file it.
   - **Judgment**: the rule needs judgment that no check can give. Keep the rule.
4. When a file is still above its limit, propose to move detail that only some tasks need to a reference file that loads only when needed, with a pointer in the file. This is a structural change: apply it only after the user approves, as Step 4 of `SKILL.md` says.
5. Do not raise a word limit or the entry of a file in a limit list. Only the user raises one.
6. Run the doc check of Step 6 of `SKILL.md` on each changed file, then run the word limit check again.

Prune mode keeps the meaning of each rule, so it writes no changelog entry. When a change alters the meaning of a rule, record it as Step 5 of `SKILL.md` says.

## Report

- For each file: the words before and after, from `wc -w`, the words that prune mode removed, and the limit.
- Each rule with its class. For an enforced rule, name the check as `<file>:<line>`.
- Each proposal issue for a checkable rule, and whether it was filed.
- Each move from step 4 that waits for approval.
- The output of the last doc check and of the last word limit check.
