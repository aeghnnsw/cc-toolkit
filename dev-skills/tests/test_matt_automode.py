"""Contract checks for the text of matt-automode: the three short skill copies and the one phase rules file.

Issue #773: the phase text is one phase rules file, references/matt-automode-rules.md, for the three hosts, and
the step script prints it. The body of each skill copy has at most 500 words, and each part of the rules at most
800 words. The sentence checks below read the rules file once, with <plugin-root> for the plugin root.
Issue #409: before the merge, phase 6 posts the phase 5 review record on the
PR for the full head SHA, then merges with `--match-head-commit` on that SHA.
After a push changes the head, the run posts a new record before the merge.
Issue #475: phase 5 runs one full review, and only blocking findings block.
Issue #504: one fix of any size follows the review, then the merge, with no
focused check. Only a blocking problem that the run cannot settle stops the
ticket. A fix for a failing check gets no review.
Issue #708: the review of a safety check change tries inputs that the check
cannot decide. When the check lets one through, the blocking finding names the
rule, and the one fix makes the check refuse each such input.
Issue #958: the spec of a safety check change states its threat model, and the
review tries only inputs inside it. An input outside it is no finding and gets no
issue.
Issue #446: the retrospective runs the cutoff script that dev-skills ships, in
every repository.
Issue #458: phase 4 runs the phase gate and the glossary term scripts, and a
full test suite runs through the suite lock script.
Issue #298: after a rebase whose resolution changes only versions and
changelog entries, only the version and changelog checks run again locally.
Issue #608: phase 3 makes the requirement pins with `lean_tests.py pin --record`.
Issue #623: the pin record lasts after the worktree, a later session checks
it and does not pin again, and the report gives its path.
Issue #609: phase 4 names no user-invoked skill and states the steps of
`mattpocock-skills:implement` itself.
Issue #615: phases 2, 3, and 8 name no user-invoked skill and state their
steps, and a user-invoked skill is a blocker when skills load.
Issue #752: the step script matt_automode.py keeps the run state; phases 1-3
pass through it, and its ticket start replaces the direct call of phase_gate.py.
Issue #754: in Claude Code, the automode hook records the session, reminds it
to run status, and checks each merge; the agent follows a block without a
retry in another form, leaves a change of the gate settings file to the user,
copies the Verify: line into the review record, and reports each merge check.
Issue #766: the copies say to do the steps of the current phase that status
prints, and the refusal of ticket start gives the procedure that sets aside
changes from before the gate, which the copies no longer hold.
Issue #767: the hook adds one line when a session loads the skill.
Agent behavior is checked by the scenario review in
matt-automode-scenarios.md. The output of the step script is checked in
the test_automode_*.py files other than test_automode_hook_*.py.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RULES_FILE = PLUGIN_ROOT / "references" / "matt-automode-rules.md"
HOSTS = ("skills", "codex-skills", "antigravity-skills")
PLUGIN_ROOT_PATHS = {"skills": "${CLAUDE_PLUGIN_ROOT}", "codex-skills": "<plugin-root>",
                     "antigravity-skills": "<plugin-root>"}
ROOT = "<plugin-root>"
# Decision 5 of #773: a test fails when the body of a copy exceeds 500 words. A part of the phase rules stays
# within 800 words, so that the parts of one view stay within the limit of a view.
SKILL_WORD_LIMIT = 500
PART_WORD_LIMIT = 800
SKILL_HEADINGS = ["# Matt Automode", "## Load skills as needed", "## Run the step script"]
PART_HEADINGS = ["## Plan and decide", "## Phases and completion checks", "## The automode hook", "## Phase 1: Grilling", "## Phase 2: Spec",
                 "## Phase 3: Tickets", "## Phase 4: Implement", "## Phase 5: Review", "## Phase 6: PR",
                 "## Phase 7: Cleanup", "## Phase 8: Retro", "## When work changes or waits",
                 "## Sub-agent briefs", "## Finish"]
GET_HEAD_COMMAND = "gh pr view <PR> --json headRefOid --jq .headRefOid"
POST_REVIEW_COMMAND = "gh pr review <PR> --comment --body-file <file>"
MERGE_COMMAND = "gh pr merge <PR> --match-head-commit <head SHA>"
RECORD_ITEMS = (
    "the comparison commit",
    "the reviewed head in full",
    "the head SHA",
    "the Standards and Spec results",
    "the fixes",
    "the test results",
)
REVIEW_BOUND = (
    "Run one full review against the ticket spec and a recorded comparison commit.",
    "Only these findings block: a regression that a failing run or a reproducible case shows "
    "at the head, a missed ticket requirement, a broken cited rule, and shipped text that the "
    "change makes false, also when a spec line keeps that text or its section.",
    # Issue #1172: a triage searched only the name of a replaced rule, and a spec line kept its false old wording.
    "The Spec reviewer searches for the old wording of each replaced rule.",
    "A problem present at the comparison commit blocks only when the ticket requires its fix.",
    "List other findings with a reason in the review record.",
    "Open or reuse an issue only for a defect that a user can hit.",
    "Close all blocking findings in one fix, commit, and pass the affected checks.",
    "The fix has no size limit.",
    "Run no second full review and no focused check of the fix.",
    "Recheck the brief's small-fix conditions before the PR. Stop the ticket without merging only for "
    "unresolved design or scope, missing approval or access, a test or CI failure the fix leaves open, "
    "or a failed small-fix condition. Stop immediately if a small fix exceeds its stated size.",
    "In that case, keep the work, run `ticket stop`, report the problem to the user, and continue "
    "independent tickets. Otherwise, go to phase 6 and merge.",
)
OLD_FIX_RULES = ("code changes need review against the same comparison commit",
                 "Give each fix one focused check")
FIX_RULE = ("Give each failure one fix of any size, and run no review of the fix. When the fix "
            "does not close the failure, stop the ticket as in phase 5.")
REBASE_RULE = ("When the repository has a script that sets the next free versions, the rule for "
               "versions is to run it. When CI runs the suites on the PR, rerun a suite locally only "
               "when the rebase resolution changes a file other than versions and changelog "
               "entries. Otherwise, rerun only the version and changelog checks, such as a package "
               "validator.")
SAFETY_RULE = ("For a change to a safety check, such as a command hook, the spec states what the "
               "check must block and its threat model: whom the check defends against. When an ADR gives the "
               "threat model, the spec cites it. Where the check cannot decide an input inside the threat model, "
               "it blocks: it fails closed.")
# Issue #708: the review of a safety check change finds a fail-open rule, and the one fix changes the rule.
FAIL_OPEN_RULE = (
    "For a change to a safety check, the review also tries inputs inside the threat model that the check cannot "
    "decide, such as a reworded yes, an unknown word, or a link to another repository.",
    "Put this task in the brief of the Spec reviewer.",
    "This applies to each rule that the change adds or changes.",
    "When the check lets such an input through, it fails open: the finding blocks, because it breaks the "
    "safety check rule of phase 2.",
    "The finding names the rule that let the input through, not only the input.",
    "The one fix makes the check refuse each such input, for example with an accept rule of exact forms.",
    "A fix that only adds the reported inputs to a list of refused forms does not close the finding.",
    "The review record lists the inputs that the review tried.",
    "An input outside the threat model is no finding and gets no issue: add it to the list of out-of-scope "
    "inputs, if any.",
)
PIN_LINK = '"Pin the requirement sources" in the review mode of `dev-skills:lean-tests` says.'
PIN_RULE = ("Make the pin record with `lean_tests.py pin --record`, which needs Python 3.9 or newer. "
            "Do not write the record with another script: `pin --check` rejects it. Without a file after "
            "`--record`, the record lasts after the worktree is removed. Record its path and the SHA-256 "
            "value of each source. When the task names the pin record of an earlier session, run "
            "`pin --check` on it, and do not pin its sources again.")
PIN_REPORT = ("When the run pinned requirement sources or received a pin record, run `pin --check` on each "
              "pin record, and report its path and the SHA-256 value of each source.")
IMPLEMENT_STEPS = (
    "4. **Implement.** Start coding",
    "Use `mattpocock-skills:tdd` at the test seams of the spec.",
    "When the repository has a typecheck, run it often. Run single test files often, and the full "
    "test suite once at the end.",
    "When the ticket's tests pass, commit the changes for the phase 5 review.",
)
# Issue #609: mattpocock-skills 1.3.2 sets disable-model-invocation: true in implement.
USER_INVOKED_IMPLEMENT = ("mattpocock-skills:implement", "`implement`")
# Issue #615: mattpocock-skills 1.3.2 sets disable-model-invocation: true in to-spec, to-tickets, and retro,
# so the text names only these Matt skills.
MODEL_INVOKED_SKILLS = {"mattpocock-skills:tdd", "mattpocock-skills:code-review", "mattpocock-skills:pr"}
SPEC_STEPS = (
    "2. **Spec.** After phase 1",
    "write the spec in the glossary terms, and keep to the ADRs of the area.",
    "Choose the test seams: prefer existing seams, the highest seam, and the fewest seams.",
    "Publish the spec on the tracker with the `ready-for-agent` triage label, and verify it.",
)
TICKET_STEPS = (
    "3. **Tickets.** After phase 2, break the spec into tracer-bullet tickets.",
    "Publish one ticket per slice, blocking tickets first, with the `ready-for-agent` triage label.",
    "On GitHub, publish each ticket as an issue and a sub-issue of the spec.",
    "On GitHub, `## Parent` references the spec as `#N`, and `## Blocked by` lists each blocking ticket as "
    "`#N`, or `None (can start immediately)`; native blocking links can replace it.",
    "Verify that the tickets cover the spec.",
)
# Decision 4 of #773: matt-automode serves a GitHub tracker only, so the text holds no rule for other trackers.
OTHER_TRACKER_TEXT = ("tracker of local files", "another tracker", "When the tracker is GitHub")
GITHUB_ONLY = "matt-automode serves a GitHub tracker only. With another tracker, report a blocker, and start no phase."
# A worker edited code before its spec and ticket existed; the gate now fails on such edits. The refusal of
# ticket start says how to set them aside, so the text does not hold these sentences.
GATE_PATCH_STEPS = (
    "Each `FAIL` line names the missing issue, the blocker without a merged PR, the tracked files that "
    "differ from `HEAD`, the commits that the default branch of `origin` lacks, or the reason that the "
    "script cannot decide.",
    "When the `worktree` or `commits` line fails, run `git fetch origin` and `git merge-base HEAD <ref>`, "
    "where `<ref>` is the ref that the `commits` line names. Save `git diff --binary <merge-base>` as a "
    "patch in the planning folder. Then run `git reset --hard <ref>`, run the gate again, and after it "
    "passes, run `git apply --3way <patch>`. Name the ordering failure in the report, unless the patch adds "
    "only the glossary and ADR records of phases 1 and 2, or changes that `<ref>` already holds.",
)
# Issue #752: the step script keeps the run state, and its ticket start runs the phase 4 gate. Issue #773: each copy
# names the three commands, and the rules say how phases 1-3 pass.
ENTRY_COMMANDS = (
    'Run `python3 "{root}/scripts/matt_automode.py" init <slug>` once.',
    'Run `python3 "{root}/scripts/matt_automode.py" status` first, after each context summary, and when the next '
    "action is unclear.",
    "Follow the phase rules and do the steps that `status` prints, and do what its `Next:` line says.",
    '`python3 "{root}/scripts/matt_automode.py" rules <part>`',
)
STEP_SCRIPT_RULES = (
    'The step script `python3 "<plugin-root>/scripts/matt_automode.py"` keeps the run state in the planning folder.',
    "Phases 1–3 pass only through its `pass` command, which records your statement that the phase is complete and "
    "checks the structure of the evidence.",
    "Record the completion evidence and next action of the other phases in the planning files.",
    "Run phases 4–6 per ticket in dependency order, then phases 7 and 8 once.",
)
STEP_SCRIPT_GATE = ("with `--worktree <path>` when the code is in another worktree. On exit status 1, do not "
                    "start. It refuses while phases 1–3 have no record, and it runs the checks of "
                    "`phase_gate.py`. Its refusal says how to set aside changes from before the gate.")
# Issue #754: the automode hook of dev-skills, in Claude Code only.
HOOK_RULES = (
    "The automode hook of dev-skills runs only in Claude Code.",
    "When a session loads the matt-automode skill, the hook adds one line: run `init <slug>`, then `status`, or "
    "only `status` when the working tree has an open run.",
    "It records the session when the session runs a command of the step script.",
    "After a compaction or a resume, the hook reminds you to run `status`.",
    "It also checks each merge with its verify and merge-permit gates, in the gate modes that "
    "`.dev-skills/automode-gates.json` sets at the default branch.",
    "When the hook blocks a merge, do not try the merge again in another form: do what its `Next:` line "
    "says.",
    "When it blocks a call that does not merge, write the text that names `gh` to a file and give the file, "
    "as in `git commit -F <file>`.",
    "A PR that changes `.dev-skills/automode-gates.json` waits for the user's merge: report it as waiting.",
    "On the other hosts, `status` shows `Verify: not checked`, and only `ticket permit` checks the PR checks "
    "before a merge.",
)
# Issue #777: the merge waits for each check of the PR head, and the agent that delegated a session owns its wait.
WAIT_RULES = (
    "Wait for each check of the PR head, also when the repository requires none:",
    "A session that cannot or may not watch the PR reports the PR URL and full head SHA and ends its turn; the "
    "delegating agent waits and resumes it to merge.",
)
# Issue #1168: a run defines codes before it asks the user, as grill-with-research does (#1165).
PLAIN_WORDS_RULE = "Define each code or short name in plain words before a question uses it."
VERIFY_LINE_RULE = ("When the step script keeps the run state, also copy the `Verify:` line of `status` "
                    "into the record.")
CHECK_REPORT = "Report each merge check and observation that `status` lists."
# Issue #851: the merge permit of the step script comes before the merge on each host, and finish needs each ticket
# done or stopped.
PERMIT_COMMAND = "Merge with the command that `ticket permit <N> --pr <PR>` prints:"
FINISH_RULE = "`finish` refuses while a ticket is open, has no merged PR, and has no `ticket stop` record."
# Under a lead, the parent spec of a merged ticket stayed open until the close-out of the batch.
CLOSURE_UNDER_LEAD = ('When the task says "Do not run repo-cleanup", skip only its Git cleanup, and do the '
                      "issue steps of this phase yourself. Verify ticket closure and close the parent only "
                      "when fully satisfied.")
RETRO_STEP = '8. **Retro.** After cleanup reports, follow "Navigation retrospective" below once for the run.'
RETRO_HEADING = "### Navigation retrospective"
SESSION_COMMAND = ('`python3 "<plugin-root>/scripts/retro_sessions.py" --repo . '
                   '--removed-worktrees --reader-events 3000 --after <cutoff> --output <new-dir>`')
LOAD_RULE = ("When the resolver exits with status 3 because a skill is user-invoked, also report a blocker, "
             "and use no other workflow for that skill.")
OLD_LOAD_RULES = ("user-invoked skills, resolve their paths", "Explicit-only skills may be omitted",
                  "including user-invoked skills")
# The three moved sentences that differ by host: each other host's sentence, then the Antigravity sentence.
ANTIGRAVITY_SENTENCES = (
    "In Antigravity, keep the session task list as a Markdown task list in your own task artifact, never in a "
    "tracked file.",
    "use the host's PR monitoring mechanism, or `gh pr checks` in Antigravity.",
    'In Antigravity, start each sub-agent with `invoke_subagent`: `TypeName: "self"`, a `Role`, and a `Prompt`.',
)


def automode(host: str) -> str:
    """Return the text of one host copy of matt-automode."""
    return (PLUGIN_ROOT / host / "matt-automode" / "SKILL.md").read_text(encoding="utf-8")


def body(host: str) -> str:
    """Return the body of one host copy: the text after its frontmatter."""
    return automode(host).split("---", 2)[2]


def rules() -> str:
    return RULES_FILE.read_text(encoding="utf-8")


def flat(text: str) -> str:
    """Join wrapped lines so that a phrase can cross a line break."""
    return " ".join(text.split())


def between(start: str, end: str, text: str | None = None) -> str:
    """Return the joined text of the phase rules, or of text, from `start` up to `end`."""
    text = flat(rules() if text is None else text)
    return text[text.index(start):text.index(end)]


def parts() -> dict[str, str]:
    """Return the text of each part of the phase rules by its level 2 heading."""
    found: dict[str, str] = {}
    for chunk in re.split(r"(?m)^(?=## )", rules())[1:]:
        heading, _, text = chunk.partition("\n")
        found[heading] = text
    return found


def phase_six() -> str:
    match = re.search(r"^6\. \*\*PR .*?(?=^## Phase 7)", rules(), flags=re.M | re.S)
    if match is None:
        raise AssertionError("phase 6 not found")
    return match.group(0)


class TheSkillIsShortTest(unittest.TestCase):
    """Issue #773: each copy holds only the entry, and the phase rules hold the phase text."""

    def test_each_body_stays_within_the_word_limit(self) -> None:
        for host in HOSTS:
            words = len(body(host).split())
            with self.subTest(host=host, words=words):
                self.assertLessEqual(words, SKILL_WORD_LIMIT, f"{host}/matt-automode has {words} words in its "
                                     f"body; move phase text to {RULES_FILE.name}")

    def test_each_copy_holds_only_the_entry_sections(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertEqual(re.findall(r"(?m)^#{1,6} .*$", re.sub(r"(?ms)^```.*?^```", "", body(host))),
                                 SKILL_HEADINGS)

    def test_each_copy_names_the_three_commands_and_the_github_tracker(self) -> None:
        for host in HOSTS:
            text = flat(body(host))
            with self.subTest(host=host):
                for command in ENTRY_COMMANDS:
                    self.assertIn(command.format(root=PLUGIN_ROOT_PATHS[host]), text)
                self.assertIn(GITHUB_ONLY, text)

    def test_retrospective_only_instructions_precede_run_startup(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                before_init = flat(body(host)).split("init <slug>")[0]
                self.assertIn("For a navigation retrospective alone, skip `init`.", before_init)
                self.assertIn(f'`python3 "{PLUGIN_ROOT_PATHS[host]}/scripts/matt_automode.py" rules retro`', before_init)

    def test_each_part_of_the_rules_stays_within_its_word_limit(self) -> None:
        for heading, text in parts().items():
            words = len(heading.split()) + len(text.split())
            with self.subTest(part=heading, words=words):
                self.assertLessEqual(words, PART_WORD_LIMIT)

    def test_the_rules_have_the_known_parts_in_order(self) -> None:
        self.assertEqual(list(parts()), PART_HEADINGS)

    def test_one_rules_file_serves_the_three_hosts(self) -> None:
        text = flat(rules())
        for sentence in ANTIGRAVITY_SENTENCES:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, text)
        self.assertNotIn("${CLAUDE_PLUGIN_ROOT}", text)
        self.assertNotIn("](../", text)
        for old in OTHER_TRACKER_TEXT:
            self.assertNotIn(old, text)


class PhaseSixPinsTheReviewedHeadTest(unittest.TestCase):
    def test_the_record_for_the_full_head_sha_comes_before_the_merge(self) -> None:
        text = flat(phase_six())
        self.assertIn("full 40-character head SHA", text)
        self.assertLess(text.index(GET_HEAD_COMMAND), text.index(POST_REVIEW_COMMAND))
        self.assertLess(text.index(POST_REVIEW_COMMAND), text.index(MERGE_COMMAND))
        self.assertLess(text.index(MERGE_COMMAND), text.index("4. Record the merged PR link."))
        self.assertLess(text.index(POST_REVIEW_COMMAND), text.index(PERMIT_COMMAND))
        self.assertLess(text.index(PERMIT_COMMAND), text.index(MERGE_COMMAND))
        record = text[text.index(POST_REVIEW_COMMAND):text.index(MERGE_COMMAND)]
        for item in RECORD_ITEMS:
            with self.subTest(item=item):
                self.assertIn(item, record)
        self.assertNotIn("focused check", record)
        self.assertIn("When the head is not the reviewed head, state what changed since it.", record)
        self.assertNotIn("When the head is not the commit that phase 5 reviewed, name that commit "
                      "and state what changed since it.", record)

    def test_phase_five_records_the_head_that_it_reviewed(self) -> None:
        self.assertIn("Record the reviewed head with `pass review`. ## Phase 6: PR 6. **PR", flat(rules()))

    def test_every_merge_command_pins_the_head(self) -> None:
        tails = re.findall(r"gh\s+pr\s+merge([^`]*)", rules())
        self.assertTrue(tails)
        for tail in tails:
            self.assertIn("--match-head-commit <head SHA>", tail)
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertNotIn("gh pr merge", automode(host))

    def test_a_new_head_needs_a_new_record_before_the_merge(self) -> None:
        text = flat(phase_six())
        self.assertIn("When the head changes after step 1, such as after a fix, a rebase, or a "
                      "conflict resolution, or when step 3 fails because the head changed, wait for "
                      "each check of the new head. Then do steps 1 and 2 again before "
                      "step 3.", text)
        self.assertIn("When the head is not the reviewed head, state what changed since it.", text)

    def test_the_merge_waits_for_each_check_of_the_pr_head(self) -> None:
        """Issue #777: the repository may require no check, and a delegated session may have no way to wait."""
        self.assertIn("After all PR checks and reviews pass, merge under repository rules:", flat(phase_six()))
        waits = flat(parts()["## When work changes or waits"])
        for rule in WAIT_RULES:
            with self.subTest(rule=rule):
                self.assertIn(rule, waits)
        self.assertNotIn("required checks", flat(rules()))

    def test_a_question_for_the_user_defines_each_code_in_plain_words(self) -> None:
        self.assertIn(PLAIN_WORDS_RULE, flat(parts()["## When work changes or waits"]))


class ReviewLoopIsBoundedTest(unittest.TestCase):
    def test_phase_five_runs_one_full_review_and_one_fix(self) -> None:
        phase = between("5. **Review", "6. **PR")
        for rule in REVIEW_BOUND:
            with self.subTest(rule=rule):
                self.assertIn(rule, phase)

    def test_no_text_runs_a_focused_check(self) -> None:
        self.assertEqual(set(re.findall(r"(\S+) focused checks?", flat(rules()))), {"no"})
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertNotIn("focused check", automode(host))

    def test_a_fix_for_a_failing_check_gets_no_review(self) -> None:
        paragraph = between("Fix failures on the PR branch", "For a rebase")
        for old in OLD_FIX_RULES:
            self.assertNotIn(old, flat(rules()))
        self.assertIn(FIX_RULE, paragraph)

    def test_a_rebase_reruns_only_the_version_and_changelog_checks(self) -> None:
        self.assertIn(REBASE_RULE, between("For a rebase", "## Sub-agent briefs"))

    def test_the_spec_of_a_safety_check_change_fails_closed(self) -> None:
        self.assertIn(SAFETY_RULE, between("2. **Spec", "3. **Tickets"))

    def test_the_review_of_a_safety_check_change_closes_a_fail_open_rule(self) -> None:
        phase = between("5. **Review", "6. **PR")
        for rule in FAIL_OPEN_RULE:
            self.assertIn(rule, phase)
        self.assertLess(phase.index("List other findings with a reason in the review record."),
                        phase.index(FAIL_OPEN_RULE[0]))
        self.assertLess(phase.index(FAIL_OPEN_RULE[-1]), phase.index("Close all blocking findings in one fix"))
        # A form that only hides a command is outside the threat model of the core-hooks checks (ADR 0019).
        self.assertNotIn("a hidden or wrapped command", phase)


class RetrospectiveRunsTheShippedCutoffScriptTest(unittest.TestCase):
    def test_steps_one_and_four_run_the_shipped_script(self) -> None:
        steps = between(RETRO_HEADING, "A leader is a session")
        self.assertIn(f'Run `python3 "{ROOT}/scripts/find_retrospective_cutoff.py"` from the checkout root', steps)
        self.assertIn("4. Run the cutoff script again.", steps)
        self.assertIn("Copy the Session coverage line directly above", steps)
        self.assertIn("If coverage changed, restart at step 1.", steps)
        self.assertNotIn("scripts/find-retrospective-cutoff.py", steps)
        self.assertNotIn("When the repository has", steps)


class RetrospectiveRunsTheSessionScriptTest(unittest.TestCase):
    def test_the_retrospective_runs_the_session_script(self) -> None:
        retro = flat(rules().partition(RETRO_HEADING)[2].partition("\n## ")[0])
        self.assertIn(SESSION_COMMAND, retro)
        self.assertIn("start one reader for each group", retro.lower())
        self.assertNotIn("conversation_summaries.db", retro)


class ScriptsReplaceProseRulesTest(unittest.TestCase):
    """Issue #458: the phase rules run the script that replaces a prose rule."""

    def test_phase_four_runs_the_phase_gate_and_the_glossary_term_scan(self) -> None:
        phase = between("4. **Implement", "5. **Review")
        self.assertIn(f'`python3 "{ROOT}/scripts/matt_automode.py" ticket start <N>`', phase)
        self.assertIn(STEP_SCRIPT_GATE, phase)
        self.assertNotIn("phase_gate.py\" --ticket", phase)
        self.assertIn(f'`python3 "{ROOT}/scripts/avoid_terms.py" --base <comparison commit>`', phase)
        self.assertNotIn("search new prose", phase)

    def test_the_step_script_keeps_the_run_state(self) -> None:
        """Issue #752: the agent reads its position from status and passes phases 1-3 through the script."""
        plan = between("## Plan and decide", "## The automode hook")
        for rule in STEP_SCRIPT_RULES:
            self.assertIn(rule, plan)

    def test_the_automode_hook_guards_the_merge(self) -> None:
        """Issue #754: the agent follows a block of the hook and reports each merge check."""
        hook = between("## The automode hook", "## Phase 1")
        record = flat(phase_six())
        record = record[record.index(POST_REVIEW_COMMAND):record.index(MERGE_COMMAND)]
        for rule in HOOK_RULES:
            self.assertIn(rule, hook)
        self.assertIn(VERIFY_LINE_RULE, record)
        self.assertIn(CHECK_REPORT, flat(parts()["## Finish"]))
        self.assertIn(FINISH_RULE, flat(parts()["## Finish"]))

    def test_the_text_no_longer_holds_the_set_aside_procedure(self) -> None:
        phase = between("4. **Implement", "5. **Review")
        for step in GATE_PATCH_STEPS:
            self.assertNotIn(step, phase)
        self.assertNotIn("git merge-base", phase)

    def test_phase_seven_closes_issues_also_when_the_task_skips_repo_cleanup(self) -> None:
        self.assertIn(CLOSURE_UNDER_LEAD, between("7. **Cleanup", "8. **Retro"))

    def test_full_suites_run_through_the_suite_lock(self) -> None:
        briefs = between("## Sub-agent briefs", "## Finish")
        self.assertIn(f'`python3 "{ROOT}/scripts/run_suite.py" -- <suite command>`', briefs)
        self.assertNotIn("Allow only one full test suite at a time", briefs)


class RetrospectiveProposesACheckFirstTest(unittest.TestCase):
    """Issue #467: a retrospective proposes a check before a prose rule and changes no tracked file."""

    def test_steps_propose_a_check_first_and_compare_git_status(self) -> None:
        steps = between(RETRO_HEADING, "## When work changes or waits")
        self.assertIn("Propose a check, a script, or a test first. Propose new text in a steering "
                      "file only when no check, script, or test can work, and give the reason in the "
                      "issue.", steps)
        self.assertIn("git rev-parse HEAD git diff HEAD --binary | git hash-object --stdin", steps)
        self.assertIn("7. Run the two commands from before step 1 again. They must print the same two "
                      "lines.", steps)
        self.assertIn("it also states why no check, script, or test can work.", steps)
        self.assertNotIn("Prefer a tool fix or an automated check", steps)


class PhasesThreeAndFourNameTheirStepsTest(unittest.TestCase):
    """Issues #608 and #609: phase 3 names the pin command, and phase 4 states its own steps."""

    def test_phase_three_makes_the_pins_with_lean_tests(self) -> None:
        phase = between("3. **Tickets", "4. **Implement")
        self.assertIn(PIN_LINK, phase)
        self.assertIn(PIN_RULE, phase)
        self.assertNotIn("using Python 3.9 or newer; record", phase)

    def test_the_report_gives_the_checked_pin_record(self) -> None:
        """Issue #623: the report gives the path of a checked pin record to the next session."""
        self.assertIn(PIN_REPORT, flat(parts()["## Finish"]))

    def test_phase_four_states_the_steps_of_implement(self) -> None:
        phase = between("4. **Implement", "5. **Review")
        for step in IMPLEMENT_STEPS:
            self.assertIn(step, phase)
        self.assertNotIn("testing workflow", phase)

    def test_no_text_names_the_user_invoked_implement_skill(self) -> None:
        for name, text in [("rules", rules())] + [(host, automode(host)) for host in HOSTS]:
            with self.subTest(text=name):
                for skill in USER_INVOKED_IMPLEMENT:
                    self.assertNotIn(skill, text)


class PhasesTwoThreeAndEightNameTheirStepsTest(unittest.TestCase):
    """Issue #615: phases 2, 3, and 8 state their steps, as phase 4 does, and name no user-invoked skill."""

    def test_phases_two_three_and_eight_state_their_steps(self) -> None:
        spec = between("2. **Spec", "3. **Tickets")
        tickets = between("3. **Tickets", "4. **Implement")
        for step in SPEC_STEPS:
            self.assertIn(step, spec)
        for step in TICKET_STEPS:
            self.assertIn(step, tickets)
        self.assertIn(RETRO_STEP, between("8. **Retro", RETRO_HEADING))

    def test_every_named_matt_skill_is_model_invoked(self) -> None:
        for name, text in [("rules", rules())] + [(host, automode(host)) for host in HOSTS]:
            with self.subTest(text=name):
                self.assertLessEqual(set(re.findall(r"mattpocock-skills:[\w-]+", text)), MODEL_INVOKED_SKILLS)

    def test_a_user_invoked_skill_is_a_blocker(self) -> None:
        for host in HOSTS:
            section = between("## Load skills as needed", "## Run the step script", automode(host))
            with self.subTest(host=host):
                self.assertIn("/scripts/resolve_skill.py\" ", section)
                self.assertIn(" --model-invoked \\ mattpocock-skills:tdd mattpocock-skills:code-review "
                              "mattpocock-skills:pr ```", section)
                self.assertIn(LOAD_RULE, section)
                for rule in OLD_LOAD_RULES:
                    self.assertNotIn(rule, section)


if __name__ == "__main__":
    unittest.main()
