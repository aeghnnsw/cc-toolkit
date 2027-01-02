"""The lead hook checks the brief that will reach the worker."""

import json
import os
import shlex
import shutil
import subprocess
import sys

from lead_brief_support import COMMON, READ_ONLY, REPORT, RETRO, SKILL_COMMAND, SUBAGENTS, steps
from t3_project_lead_hook_support import HOOK, HookCase, tool_payload

DOMAIN_LINE = ("Write this skill's glossary, ADR and ADR index edits in this worktree, and its spec issue if asked "
               "after the user's approval, even if this brief bans tracked edits or issues, unless it quotes the "
               "user's read-only request.")
DESIGN_SKILLS = ("/dev-skills:grill-with-research", "$dev-skills:grill-with-research", "/grill-with-research",
                 "$grill-with-research")
SAME_THREAD = ("When the user approves the design here, continue in this thread with the matt-automode skill of "
               "dev-skills.")
DESIGN = READ_ONLY.replace("Audit this change. Edit nothing.", "Design the example.")


class BriefTests(HookCase):
    def delegate(self, task, host="codex"):
        name = "mcp__t3_code_direct__delegate_task"
        return self.run_hook(host, tool_payload(host, name, {"task": task}, self.main))

    def test_one_refusal_names_both_missing_instructions(self):
        self.record()
        self.assert_passes(self.delegate(READ_ONLY))
        task = READ_ONLY.replace(steps.RELAY_RULE, "").replace(steps.TEST_RERUN_RULE, "")
        lines = self.block_lines("codex", self.delegate(task))
        self.assertIn(steps.RELAY_RULE, lines)
        self.assertIn(steps.TEST_RERUN_RULE, lines)
        self.assertNotIn(steps.OWN_DECISION, lines)

    def test_brief_needs_each_sentence_of_the_job_rule(self):
        self.record()
        self.assert_passes(self.delegate(READ_ONLY))
        for rule in (steps.JOB_SANDBOX, *steps.JOB_RULE.splitlines()):
            with self.subTest(rule=rule):
                lines = self.block_lines("codex", self.delegate(READ_ONLY.replace(rule, "")))
                self.assertIn("Copy these missing instructions:", lines[-2])
                self.assertEqual(lines[-1], rule)

    def test_the_shared_text_of_a_brief_starts_no_skill(self):
        # A skill command in the job rule started job-submit in Claude Code workers without a remote job, in place of
        # the skill on line 1.
        for command in ("$dev-skills:job-submit", "/dev-skills:job-submit", "$job-submit", "/job-submit"):
            self.assertEqual(SKILL_COMMAND.findall(f"For remote jobs, use {command} when available."), [command])
        for name in steps.STEPS:
            with self.subTest(step=name):
                forms = ["/dev-skills:<skill>", "$dev-skills:<skill>", "/<skill>"] if name == "brief" else []
                self.assertEqual(SKILL_COMMAND.findall(steps.step(name)), forms)
        self.record()
        work = READ_ONLY.replace("Audit this change. Edit nothing.", "Fix the example.")
        for skill in ("/dev-skills:matt-automode", "$dev-skills:matt-automode"):
            with self.subTest(skill=skill):
                task = "\n".join((skill, RETRO, work))
                self.assert_passes(self.delegate(task, "claude"))
                self.assertEqual(SKILL_COMMAND.findall(task), [skill])
        self.assert_passes(self.delegate(READ_ONLY, "claude"))
        self.assertEqual(SKILL_COMMAND.findall(READ_ONLY), [])

    def test_brief_requires_each_deletion_and_small_fix_instruction(self):
        self.record()
        self.assert_passes(self.delegate(READ_ONLY))
        for rule in (steps.ONLY_COPY, steps.SMALL_FIX):
            for sentence in rule.rstrip(".").split(". "):
                line = sentence + "."
                with self.subTest(line=line):
                    self.assertIn(line, self.block_lines("codex", self.delegate(READ_ONLY.replace(line, ""))))

    def test_skill_starts_and_report_variants(self):
        self.record()
        ordinary = READ_ONLY.replace("Audit this change. Edit nothing.", "Fix the example.")
        for skill in ("Use $dev-skills:matt-automode", "/matt-automode",
                      "Use\n$dev-skills:matt-automode", 'Use "/matt-automode"', "Use **/matt-automode**"):
            with self.subTest(skill=skill):
                task = "\n".join((skill, RETRO, ordinary))
                self.assert_passes(self.delegate(task))
                self.assertIn(RETRO, self.block_lines("codex", self.delegate(task.replace(RETRO, ""))))
        self.assert_passes(self.delegate(RETRO + "\n" + READ_ONLY))
        panel = "Use $dev-skills:panel-review to check the plan.\n" + READ_ONLY
        self.assert_passes(self.delegate(panel.replace(" ", "\n ")))
        self.assert_passes(self.delegate(panel.replace("the plan", "a $dev-skills:matt-automode plan")))
        scientific = "in one line, with links. Keep scientific detail in this thread and the PR"
        self.assert_passes(self.delegate(READ_ONLY.replace("with evidence and links", scientific)))
        discovery = steps.words(steps.step("discover")).split('Discovery brief: "')[1].rstrip('"')
        task = READ_ONLY.replace("with evidence and links", "in the form above")
        self.assert_passes(self.delegate(discovery + "\n" + task))
        self.assertIn(discovery, self.block_lines("codex", self.delegate(task)))

    def test_a_design_brief_needs_the_line_that_allows_the_domain_edits(self):
        self.record()
        for skill in DESIGN_SKILLS:
            for first in (skill, f"{skill} {SAME_THREAD}", f"Use {skill}. {SAME_THREAD}",
                          f"You are worker D. {skill}", f"You are a design worker.\n{skill}",
                          f"Work on issue 5. Use {skill} for the design. {SAME_THREAD}"):
                with self.subTest(first=first):
                    task = "\n".join((first, RETRO, DOMAIN_LINE, DESIGN))
                    self.assert_passes(self.delegate(task))
                    self.assert_passes(self.delegate(task.replace(DOMAIN_LINE, DOMAIN_LINE.replace(" ", "\n", 3))))
                    self.assertIn(DOMAIN_LINE, self.block_lines("codex", self.delegate(task.replace(DOMAIN_LINE, ""))))
                    self.assertIn(RETRO, self.block_lines("codex", self.delegate(task.replace(RETRO, ""))))

    def test_a_ban_or_a_read_only_request_does_not_replace_the_line(self):
        # A lead banned tracked edits in a design brief, and the worker skipped the glossary.
        self.record()
        for limit in ("No implementation, issue, PR, tracked edits.",
                      "Read-only: the user said 'change no file, only tell me'."):
            with self.subTest(limit=limit):
                task = "\n".join((DESIGN_SKILLS[0], RETRO, limit, DESIGN))
                self.assertIn(DOMAIN_LINE, self.block_lines("codex", self.delegate(task)))
                self.assert_passes(self.delegate(task + "\n" + DOMAIN_LINE))

    def test_a_design_brief_that_allows_no_spec_issue_is_refused(self):
        # A brief that banned issues kept the design worker from the spec, so a builder without the talk wrote it.
        self.record()
        domain_only = ("Write this skill's glossary, ADR and ADR index edits in this worktree, even if this brief "
                       "bans tracked edits, unless it quotes the user's read-only request.")
        for first in (DESIGN_SKILLS[0], f"{DESIGN_SKILLS[0]} {SAME_THREAD}"):
            with self.subTest(first=first):
                task = "\n".join((first, RETRO, "No implementation, issue, PR, tracked edits.", domain_only, DESIGN))
                self.assertIn(DOMAIN_LINE, self.block_lines("codex", self.delegate(task)))
                self.assert_passes(self.delegate(task.replace(domain_only, DOMAIN_LINE)))

    def test_a_build_brief_that_names_the_design_skill_needs_no_domain_line(self):
        self.record()
        for task in (f"/dev-skills:matt-automode\n{RETRO}\nBuild the grill-with-research design.\n{DESIGN}",
                     f"/dev-skills:panel-review\nCheck the /grill-with-research design.\n{READ_ONLY}",
                     f"Check the design that the grill-with-research worker wrote.\n{READ_ONLY}",
                     # The title of a worker thread can quote the first line of its brief.
                     "Check the design of [/dev-skills:grill-with-research Export format](t3-thread://v2/e/thread:d)."
                     f"\n{READ_ONLY}"):
            with self.subTest(task=task.splitlines()[0]):
                self.assert_passes(self.delegate(task))

    def test_required_lines_must_be_in_the_task(self):
        self.record()
        for line in (*COMMON.splitlines(), steps.NOT_FOUND_LINE.strip('"'), SUBAGENTS, REPORT,
                     steps.OWN_DECISION, steps.RELAY_RULE, steps.TEST_RERUN_RULE):
            with self.subTest(line=line):
                payload = tool_payload("claude", "mcp__t3-code__delegate_task",
                                       {"title": line, "task": READ_ONLY.replace(line, "")}, self.main)
                self.assertIn(line, self.block_lines("claude", self.run_hook("claude", payload)))

    def test_closeout_uses_its_own_rule(self):
        self.record()
        automode = shlex.quote(str(HOOK.with_name("matt_automode.py")))
        instructions = (
            "Run only the Navigation retrospective of matt-automode, once, in place of the leader of these runs:",
            "Put the Session coverage and Reviewed through lines directly below the heading. "
            "Omit coverage for custom session folders. Publish the record before cleanup, even if proposals "
            "still need approval.",
            f"Do not load the matt-automode skill or run init. Read the rules with python3 {automode} rules retro.",
            "Pass each worktree path to retro_sessions.py with --worktree.",
            "List the lead thread's tool calls other than T3, GitHub, and GTD tools and t3_project_lead.py. "
            "Its history with real times is in:",
        )
        task = "\n".join((COMMON, steps.CLEANUP_RULE.split('"')[1], *instructions, SUBAGENTS))
        self.assert_passes(self.delegate(task))
        missing = self.block_lines("codex", self.delegate(task.replace(steps.ONLY_COPY, "")))
        self.assertIn(steps.ONLY_COPY, " ".join(missing))
        wrong_path = task.replace(automode, "/wrong/matt_automode.py")
        self.assertIn(instructions[2], self.block_lines("codex", self.delegate(wrong_path)))
        for line in (*COMMON.splitlines(), steps.OWN_DECISION, steps.RELAY_RULE, *instructions):
            with self.subTest(line=line):
                self.assertIn(line, self.block_lines("codex", self.delegate(task.replace(line, ""))))

    def test_only_a_recorded_lead_needs_a_brief(self):
        self.assert_passes(self.delegate(None))
        self.record()
        for task in (None, 7, "  ", "Fix it."):
            with self.subTest(task=task):
                lines = self.block_lines("codex", self.delegate(task))
                self.assertIn("brief", lines[0])

    def test_hook_uses_the_installed_step_text_and_relay_path(self):
        self.record()
        plugin = self.state.parent / "plugin copy"
        scripts = plugin / "scripts"
        shutil.copytree(HOOK.parent, scripts, ignore=shutil.ignore_patterns("__pycache__"))
        step_file = plugin / "references" / steps.STEP_FILE.name
        step_file.parent.mkdir()
        task = READ_ONLY
        for name in ("approval_relay.py", "job_watch.py"):
            task = task.replace(shlex.quote(str(steps.SCRIPT.with_name(name))), shlex.quote(str(scripts / name)))

        def delegate(brief):
            payload = tool_payload("codex", "mcp__t3_code__delegate_task", {"task": brief}, self.main)
            return subprocess.run([sys.executable, str(scripts / HOOK.name), "--host", "codex"],
                                  env=dict(os.environ, T3_PROJECT_LEAD_STATE_DIR=str(self.state)),
                                  input=json.dumps(payload), text=True, capture_output=True)

        self.assertIn(str(step_file), "\n".join(self.block_lines("codex", delegate(task))))
        text = steps.STEP_FILE.read_text(encoding="utf-8").replace("Add no GTD capture", "Skip GTD capture")
        step_file.write_text(text, encoding="utf-8")
        self.assertIn("cannot read the job rule", delegate(task).stderr)
        shutil.copy(steps.STEP_FILE.with_name("compute-jobs.md"), step_file.parent)
        self.assertIn("Skip GTD capture", delegate(task).stderr)
        task = task.replace("Add no GTD capture", "Skip GTD capture")
        self.assert_passes(delegate(task))
        # A design brief is refused when the check cannot read the line that it needs.
        step_file.write_text(text.replace("grill-with-research briefs add:", "Design briefs add:"), encoding="utf-8")
        design = "\n".join((DESIGN_SKILLS[0], RETRO, DOMAIN_LINE, task))
        self.assertIn("Cannot read the instruction after grill-with-research briefs add:",
                      "\n".join(self.block_lines("codex", delegate(design))))
