"""Contract checks for the review (phase 5) and PR (phase 6) phases of matt-automode.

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
Issue #767: the copies say that the hook adds one line when a session loads
the skill.
Agent behavior is checked by the scenario review in
matt-automode-scenarios.md.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("skills", "codex-skills", "antigravity-skills")
GET_HEAD_COMMAND = "gh pr view <PR> --json headRefOid --jq .headRefOid"
POST_REVIEW_COMMAND = "gh pr review <PR> --comment --body-file <file>"
MERGE_COMMAND = "gh pr merge <PR> --match-head-commit <head SHA>"
RECORD_ITEMS = (
    "the comparison commit",
    "the head SHA",
    "the Standards and Spec results",
    "the fixes",
    "the test results",
)
REVIEW_BOUND = (
    "Run one full review against the ticket spec and a recorded comparison commit.",
    "Only these findings block: a regression that a failing run or a reproducible case shows "
    "at the head, a missed ticket requirement, a broken cited rule, and shipped text that the "
    "change makes false.",
    "A problem present at the comparison commit blocks only when the ticket requires its fix.",
    "List other findings with a reason in the review record.",
    "Open or reuse an issue only for a defect that a user can hit.",
    "Close all blocking findings in one fix, commit, and pass the affected checks.",
    "The fix has no size limit.",
    "Run no second full review and no focused check of the fix.",
    "Stop the ticket without a merge only for a blocking problem that the run cannot settle: a "
    "design or scope choice that the ticket and the spec do not settle, a needed approval or "
    "access, or a test or CI failure that the fix does not close.",
    "In that case, keep the work, report the problem to the user, and continue independent "
    "tickets. Otherwise, go to phase 6 and merge.",
)
OLD_FIX_RULES = ("code changes need review against the same comparison commit",
                 "Give each fix one focused check")
FIX_RULE = ("Give each failure one fix of any size, and run no review of the fix. When the fix "
            "does not close the failure, stop the ticket as in phase 5.")
REBASE_RULE = ("When the repository has a script that sets the next free versions, the rule for "
               "versions is to run it. When CI runs the suites on the PR, and the resolution of the "
               "rebase changes no file other than versions and changelog entries, rerun locally only "
               "the version and changelog checks, such as a package validator, and let CI run the "
               "suites on the new head. Rerun a suite locally only when the resolution changes "
               "another file.")
PLUGIN_ROOT_PATHS = {"skills": "${CLAUDE_PLUGIN_ROOT}", "codex-skills": "<plugin-root>",
                     "antigravity-skills": "<plugin-root>"}
SAFETY_RULE = ("For a change to a safety check, such as a command hook, the spec states what the "
               "check must block. Where the check cannot decide, it blocks: it fails closed.")
# Issue #708: the review of a safety check change finds a fail-open rule, and the one fix changes the rule.
FAIL_OPEN_RULE = (
    "For a change to a safety check, the review also tries inputs that the check cannot decide: inputs "
    "where the check cannot tell whether they hold an action that the spec says to block, such as a "
    "reworded yes, an unknown word, a hidden or wrapped command, or a link to another repository.",
    "Put this task in the brief of the Spec reviewer.",
    "This applies to each rule that the change adds or changes.",
    "When the check lets such an input through, it fails open: the finding blocks, because it breaks the "
    "safety check rule of phase 2.",
    "The finding names the rule that let the input through, not only the input.",
    "The one fix makes the check refuse each input that it cannot decide, for example with an accept rule "
    "of exact forms.",
    "A fix that only adds the reported inputs to a list of refused forms does not close the finding.",
    "The review record lists the inputs that the review tried.",
)
PIN_LINK = '"Pin the requirement sources" in the review mode of [lean-tests](../lean-tests/SKILL.md)'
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
    "Commit the changes. Phase 5 runs the review.",
)
# Issue #609: mattpocock-skills 1.3.2 sets disable-model-invocation: true in implement.
USER_INVOKED_IMPLEMENT = ("mattpocock-skills:implement", "`implement`")
# Issue #615: mattpocock-skills 1.3.2 sets disable-model-invocation: true in to-spec, to-tickets, and retro,
# so a copy names only these Matt skills.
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
    "On GitHub, publish each ticket as an issue and a sub-issue of the spec. On a tracker of local files, "
    "write one file per ticket,",
    "On GitHub, `## Parent` references the spec as `#N`, and `## Blocked by` lists each blocking ticket as "
    "`#N`, or `None (can start immediately)`; native blocking links can replace it.",
    "Verify that the tickets cover the spec.",
)
# A worker edited code before its spec and ticket existed; the gate now fails on such edits. The refusal of
# ticket start says how to set them aside, so the copies do not hold these sentences.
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
# Issue #752: the step script keeps the run state, and its ticket start runs the phase 4 gate.
STEP_SCRIPT_RULES = (
    "Run each of its commands from the checkout where the session started: `init <slug>` once, and "
    "`status` first, after each context summary, and when the next action is unclear.",
    "Do the steps of the current phase that `status` prints, and do what its `Next:` line says.",
    "Phases 1–3 pass only through its `pass` command, which records your statement that the phase is "
    "complete and checks the structure of the evidence.",
    "Record the completion evidence and next action of the other phases, and of each phase with another "
    "tracker, in the planning files.",
)
STEP_SCRIPT_GATE = ("with `--worktree <path>` when the code is in another worktree. On exit status 1, do not "
                    "start. It refuses while phases 1–3 have no record, and it runs the checks of "
                    "`phase_gate.py`. Its refusal says how to set aside changes from before the gate.")
# Issue #754: the automode hook of dev-skills, in Claude Code only.
HOOK_RULES = (
    "The automode hook of dev-skills runs only in Claude Code.",
    "When a session loads this skill, the hook adds one line: run `init <slug>`, then `status`, or only "
    "`status` when the working tree has an open run.",
    "It records the session when the session runs a command of the step script.",
    "After a compaction or a resume, the hook reminds you to run `status`.",
    "It also checks each merge, with the gate modes that `.dev-skills/automode-gates.json` sets at the "
    "default branch.",
    "When the hook blocks a merge, do not try the merge again in another form: do what its `Next:` line "
    "says.",
    "When it blocks a call that does not merge, write the text that names `gh` to a file and give the file, "
    "as in `git commit -F <file>`.",
    "A PR that changes `.dev-skills/automode-gates.json` waits for the user's merge: report it as waiting.",
    "On the other hosts, `status` shows `Verify: not checked`.",
)
VERIFY_LINE_RULE = ("When the step script keeps the run state, also copy the `Verify:` line of `status` "
                    "into the record.")
CHECK_REPORT = "Report each merge check and observation that `status` lists."
# Under a lead, the parent spec of a merged ticket stayed open until the close-out of the batch.
CLOSURE_UNDER_LEAD = ('When the task says "Do not run repo-cleanup", skip only its Git cleanup, and do the '
                      "issue steps of this phase yourself. Verify ticket closure and close the parent only "
                      "when fully satisfied.")
RETRO_STEP = '8. **Retro.** After cleanup reports, follow "Navigation retrospective" below once for the run.'
LOAD_RULE = ("When the resolver exits with status 3 because a skill is user-invoked, also report a blocker, "
             "and use no other workflow for that skill.")
OLD_LOAD_RULES = ("user-invoked skills, resolve their paths", "Explicit-only skills may be omitted",
                  "including user-invoked skills")


def automode(host: str) -> str:
    """Return the text of one host copy of matt-automode."""
    return (PLUGIN_ROOT / host / "matt-automode" / "SKILL.md").read_text(encoding="utf-8")


def flat(text: str) -> str:
    """Join wrapped lines so that a phrase can cross a line break."""
    return " ".join(text.split())


def between(host: str, start: str, end: str) -> str:
    """Return the joined text of one host copy from `start` up to `end`."""
    text = flat(automode(host))
    return text[text.index(start):text.index(end)]


def phase_six(host: str) -> str:
    match = re.search(r"^6\. \*\*PR .*?(?=^7\. \*\*Cleanup)", automode(host), flags=re.M | re.S)
    if match is None:
        raise AssertionError(f"{host}: phase 6 not found")
    return match.group(0)


class PhaseSixPinsTheReviewedHeadTest(unittest.TestCase):
    def test_phase_six_is_the_same_in_every_copy(self) -> None:
        for host in HOSTS[1:]:
            with self.subTest(host=host):
                self.assertEqual(phase_six(host), phase_six("skills"))

    def test_the_record_for_the_full_head_sha_comes_before_the_merge(self) -> None:
        text = flat(phase_six("skills"))
        self.assertIn("full 40-character head SHA", text)
        self.assertLess(text.index(GET_HEAD_COMMAND), text.index(POST_REVIEW_COMMAND))
        self.assertLess(text.index(POST_REVIEW_COMMAND), text.index(MERGE_COMMAND))
        self.assertLess(text.index(MERGE_COMMAND), text.index("4. Record the merged PR link."))
        record = text[text.index(POST_REVIEW_COMMAND):text.index(MERGE_COMMAND)]
        for item in RECORD_ITEMS:
            with self.subTest(item=item):
                self.assertIn(item, record)
        self.assertNotIn("focused check", record)
        self.assertIn("When the head is not the commit that phase 5 reviewed, name that commit "
                      "and state what changed since it.", record)

    def test_phase_five_records_the_head_that_it_reviewed(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn("Record the head SHA that the review covers. 6. **PR",
                              flat(automode(host)))

    def test_every_merge_command_pins_the_head(self) -> None:
        for host in HOSTS:
            tails = re.findall(r"gh\s+pr\s+merge([^`]*)", automode(host))
            with self.subTest(host=host):
                self.assertTrue(tails)
                for tail in tails:
                    self.assertIn("--match-head-commit <head SHA>", tail)

    def test_a_new_head_needs_a_new_record_before_the_merge(self) -> None:
        text = flat(phase_six("skills"))
        self.assertIn("When the head changes after step 1, such as after a fix, a rebase, or a "
                      "conflict resolution, or when step 3 fails because the head changed, wait for "
                      "the required checks on the new head. Then do steps 1 and 2 again before "
                      "step 3.", text)
        self.assertIn("what changed since the last reviewed head", text)


class ReviewLoopIsBoundedTest(unittest.TestCase):
    def test_phase_five_runs_one_full_review_and_one_fix(self) -> None:
        for host in HOSTS:
            phase = between(host, "5. **Review", "6. **PR")
            for rule in REVIEW_BOUND:
                with self.subTest(host=host, rule=rule):
                    self.assertIn(rule, phase)

    def test_no_copy_runs_a_focused_check(self) -> None:
        for host in HOSTS:
            words_before = re.findall(r"(\S+) focused checks?", flat(automode(host)))
            with self.subTest(host=host):
                self.assertEqual(set(words_before), {"no"})

    def test_a_fix_for_a_failing_check_gets_no_review(self) -> None:
        for host in HOSTS:
            paragraph = between(host, "Fix failures on the PR branch", "For a rebase")
            with self.subTest(host=host):
                for old in OLD_FIX_RULES:
                    self.assertNotIn(old, flat(automode(host)))
                self.assertIn(FIX_RULE, paragraph)

    def test_a_rebase_reruns_only_the_version_and_changelog_checks(self) -> None:
        for host in HOSTS:
            paragraph = between(host, "For a rebase", "## Navigation retrospective")
            with self.subTest(host=host):
                self.assertIn(REBASE_RULE, paragraph)

    def test_the_spec_of_a_safety_check_change_fails_closed(self) -> None:
        for host in HOSTS:
            phase = between(host, "2. **Spec", "3. **Tickets")
            with self.subTest(host=host):
                self.assertIn(SAFETY_RULE, phase)

    def test_the_review_of_a_safety_check_change_closes_a_fail_open_rule(self) -> None:
        for host in HOSTS:
            phase = between(host, "5. **Review", "6. **PR")
            with self.subTest(host=host):
                for rule in FAIL_OPEN_RULE:
                    self.assertIn(rule, phase)
                self.assertLess(phase.index("List other findings with a reason in the review record."),
                                phase.index(FAIL_OPEN_RULE[0]))
                self.assertLess(phase.index(FAIL_OPEN_RULE[-1]),
                                phase.index("Close all blocking findings in one fix"))


class RetrospectiveRunsTheShippedCutoffScriptTest(unittest.TestCase):
    def test_steps_one_and_four_run_the_shipped_script(self) -> None:
        for host in HOSTS:
            steps = between(host, "## Navigation retrospective", "A leader is a session")
            run = (f'Run `python3 "{PLUGIN_ROOT_PATHS[host]}/scripts/find_retrospective_cutoff.py"` '
                   "from the checkout root")
            with self.subTest(host=host):
                self.assertIn(run, steps)
                self.assertIn("4. When step 1 found a record, run the script again.", steps)
                self.assertNotIn("scripts/find-retrospective-cutoff.py", steps)
                self.assertNotIn("When the repository has", steps)


class ScriptsReplaceProseRulesTest(unittest.TestCase):
    """Issue #458: each host copy runs the script that replaces a prose rule."""

    def test_phase_four_runs_the_phase_gate_and_the_glossary_term_scan(self) -> None:
        for host in HOSTS:
            phase = between(host, "4. **Implement", "5. **Review")
            root = PLUGIN_ROOT_PATHS[host]
            with self.subTest(host=host):
                self.assertIn(f'`python3 "{root}/scripts/matt_automode.py" ticket start <N>`', phase)
                self.assertIn(STEP_SCRIPT_GATE, phase)
                self.assertNotIn("phase_gate.py\" --ticket", phase)
                self.assertIn(f'`python3 "{root}/scripts/avoid_terms.py" --base <comparison commit>`',
                              phase)
                self.assertNotIn("search new prose", phase)

    def test_the_step_script_keeps_the_run_state(self) -> None:
        """Issue #752: the agent reads its position from status and passes phases 1-3 through the script."""
        for host in HOSTS:
            checks = between(host, "## Phases and completion checks", "1. **Grilling")
            root = PLUGIN_ROOT_PATHS[host]
            with self.subTest(host=host):
                self.assertIn(f'`python3 "{root}/scripts/matt_automode.py"` keeps the run state', checks)
                for rule in STEP_SCRIPT_RULES:
                    self.assertIn(rule, checks)

    def test_the_automode_hook_guards_the_merge(self) -> None:
        """Issue #754: the agent follows a block of the hook and reports each merge check."""
        for host in HOSTS:
            checks = between(host, "## Phases and completion checks", "1. **Grilling")
            record = flat(phase_six(host))
            record = record[record.index(POST_REVIEW_COMMAND):record.index(MERGE_COMMAND)]
            finish = flat(automode(host)).partition("## Finish")[2]
            with self.subTest(host=host):
                for rule in HOOK_RULES:
                    self.assertIn(rule, checks)
                self.assertIn(VERIFY_LINE_RULE, record)
                self.assertIn(CHECK_REPORT, finish)

    def test_the_copies_no_longer_hold_the_set_aside_procedure(self) -> None:
        for host in HOSTS:
            phase = between(host, "4. **Implement", "5. **Review")
            with self.subTest(host=host):
                for step in GATE_PATCH_STEPS:
                    self.assertNotIn(step, phase)
                self.assertNotIn("git merge-base", phase)

    def test_phase_seven_closes_issues_also_when_the_task_skips_repo_cleanup(self) -> None:
        for host in HOSTS:
            phase = between(host, "7. **Cleanup", "8. **Retro")
            with self.subTest(host=host):
                self.assertIn(CLOSURE_UNDER_LEAD, phase)

    def test_full_suites_run_through_the_suite_lock(self) -> None:
        for host in HOSTS:
            briefs = between(host, "## Sub-agent briefs", "## Finish")
            root = PLUGIN_ROOT_PATHS[host]
            with self.subTest(host=host):
                self.assertIn(f'`python3 "{root}/scripts/run_suite.py" -- <suite command>`', briefs)
                self.assertNotIn("Allow only one full test suite at a time", briefs)


class RetrospectiveProposesACheckFirstTest(unittest.TestCase):
    """Issue #467: a retrospective proposes a check before a prose rule and changes no tracked file."""

    def test_steps_propose_a_check_first_and_compare_git_status(self) -> None:
        for host in HOSTS:
            steps = between(host, "## Navigation retrospective", "## Sub-agent briefs")
            with self.subTest(host=host):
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
        for host in HOSTS:
            phase = between(host, "3. **Tickets", "4. **Implement")
            with self.subTest(host=host):
                self.assertIn(PIN_LINK, phase)
                self.assertIn(PIN_RULE, phase)
                self.assertNotIn("using Python 3.9 or newer; record", phase)

    def test_the_report_gives_the_checked_pin_record(self) -> None:
        """Issue #623: the report gives the path of a checked pin record to the next session."""
        for host in HOSTS:
            with self.subTest(host=host):
                self.assertIn(PIN_REPORT, flat(automode(host)).partition("## Finish")[2])

    def test_phase_four_states_the_steps_of_implement(self) -> None:
        for host in HOSTS:
            phase = between(host, "4. **Implement", "5. **Review")
            with self.subTest(host=host):
                for step in IMPLEMENT_STEPS:
                    self.assertIn(step, phase)
                self.assertNotIn("testing workflow", phase)

    def test_no_copy_names_the_user_invoked_implement_skill(self) -> None:
        for host in HOSTS:
            text = automode(host)
            with self.subTest(host=host):
                for name in USER_INVOKED_IMPLEMENT:
                    self.assertNotIn(name, text)


class PhasesTwoThreeAndEightNameTheirStepsTest(unittest.TestCase):
    """Issue #615: phases 2, 3, and 8 state their steps, as phase 4 does, and name no user-invoked skill."""

    def test_phases_two_three_and_eight_state_their_steps(self) -> None:
        for host in HOSTS:
            spec = between(host, "2. **Spec", "3. **Tickets")
            tickets = between(host, "3. **Tickets", "4. **Implement")
            retro = between(host, "8. **Retro", "### When work changes")
            with self.subTest(host=host):
                for step in SPEC_STEPS:
                    self.assertIn(step, spec)
                for step in TICKET_STEPS:
                    self.assertIn(step, tickets)
                self.assertIn(RETRO_STEP, retro)

    def test_every_named_matt_skill_is_model_invoked(self) -> None:
        for host in HOSTS:
            text = automode(host)
            with self.subTest(host=host):
                self.assertLessEqual(set(re.findall(r"mattpocock-skills:[\w-]+", text)), MODEL_INVOKED_SKILLS)

    def test_a_user_invoked_skill_is_a_blocker(self) -> None:
        for host in HOSTS:
            section = between(host, "## Load skills as needed", "## Plan and decide")
            with self.subTest(host=host):
                self.assertIn("/scripts/resolve_skill.py\" ", section)
                self.assertIn(" --model-invoked \\ mattpocock-skills:tdd mattpocock-skills:code-review "
                              "mattpocock-skills:pr ```", section)
                self.assertIn(LOAD_RULE, section)
                for rule in OLD_LOAD_RULES:
                    self.assertNotIn(rule, section)


if __name__ == "__main__":
    unittest.main()
