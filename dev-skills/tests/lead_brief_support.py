"""Worker examples from the expected output of the lead steps."""

import test_t3_project_lead as steps

RETRO = "A leader runs the retrospective for this run. Do not run repo-cleanup."
COMMON = "\n".join(line.split('"')[1] for line in (steps.NO_GTD_CAPTURE, steps.HOOK_BLOCK_LINE, steps.PROJECT_LINE))
REPORT = steps.REPORT_LINE.split('"')[1]
SUBAGENTS = "You may start your own subagents. Keep your report short, and leave the detail in this thread."
READ_ONLY = "\n".join(("Audit this change. Edit nothing.", COMMON, steps.WORKER_QUESTIONS.strip('"'),
                       steps.NOT_FOUND_LINE.strip('"'), SUBAGENTS, steps.JOB_RULE, REPORT))
