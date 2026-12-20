"""The sandbox probes of init and status: the Sandbox: block when a probe fails, the table of the commands that
write Git or use the network, and the GitHub probe."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from matt_automode_support import COMMAND, SCRIPT, SCRIPTS, TICKET_BODY, StepScriptCase, issue


class AutomodeSandboxTests(StepScriptCase):
    # Sandbox probes (#874): a sandbox, such as the Codex profile, can block Git writes and the network.

    def sandbox(self, result: subprocess.CompletedProcess[str]) -> list[str]:
        """Return the sandbox block of a view: its title line, then its command lines."""
        out = result.stdout.splitlines()
        titles = [index for index, line in enumerate(out) if line.startswith("Sandbox: ")]
        if not titles:
            return []
        self.assertEqual(len(titles), 1, result.stdout)
        end = titles[0] + 1
        while end < len(out) and out[end].startswith("- "):
            end += 1
        self.assertLess(titles[0], out.index([line for line in out if line.startswith("Current: ")][0]))
        return out[titles[0]:end]

    def read_only_git(self) -> Path:
        """Make the Git common folder read-only until the test ends; return it."""
        if os.geteuid() == 0:
            self.skipTest("root writes a read-only folder")
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        common.chmod(0o555)
        self.addCleanup(common.chmod, 0o755)
        return common

    def test_init_and_status_print_no_sandbox_block_when_both_probes_pass(self):
        result = self.run_script("init", "demo")
        self.assertEqual(self.sandbox(result), [])
        self.assertEqual(self.gh_calls(), 1)
        self.assertEqual(self.sandbox(self.run_script("status")), [])
        self.assertEqual(self.gh_calls(), 2)
        calls = [json.loads(line) for line in (self.tmp / "gh.log").read_text().splitlines()]
        self.assertEqual([call[:2] for call in calls], [["api", "graphql"]] * 2)
        common = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir"))
        self.assertEqual([name for name in os.listdir(common) if "probe" in name], [])

    def test_each_blocked_probe_names_the_commands_that_need_a_run_outside_the_sandbox(self):
        common = self.read_only_git()
        git_reason = f"this session cannot write the Git common folder {common} (Permission denied)"
        network_reason = "this session cannot read GitHub (gh api graphql failed: gh: network down)"
        title = ("Sandbox: {reasons}. Each command below {needs}, so it needs a run outside the sandbox. Ask for "
                 "all of them now, in one numbered decision with the exact command of each. \"each\" marks a "
                 "command that runs more than once:")
        self.github({"fail": "gh: network down"})
        both = self.sandbox(self.run_script("init", "demo"))
        self.assertEqual(both[0], title.format(reasons=f"{git_reason}, and {network_reason}",
                                               needs="writes Git or uses the network"))
        self.assertEqual(self.sandbox(self.run_script("status")), both)

        self.github()
        only_git = self.sandbox(self.run_script("status"))
        self.assertEqual(only_git[0], title.format(reasons=git_reason, needs="writes Git"))
        common.chmod(0o755)
        self.github({"fail": "gh: network down"})
        only_network = self.sandbox(self.run_script("status"))
        self.assertEqual(only_network[0], title.format(reasons=network_reason, needs="uses the network"))
        self.github()
        self.assertEqual(self.sandbox(self.run_script("status")), [])

        run_suite = f'python3 "{SCRIPTS / "run_suite.py"}" -- <suite command>'
        # A command that runs once for each ticket, or again after a fix, starts with "each".
        writes = ("each git commit, also git commit --amend", run_suite, "each git fetch origin",
                  "each git reset --keep <default>", "each git reset --hard <ref>", "git apply --3way <patch>",
                  "each git push", "each git rebase <default>", "lean_tests.py pin --record", "dev-skills:repo-cleanup")
        reads = (f"{COMMAND} pass spec --issue <N>", f"{COMMAND} pass tickets", f"each {COMMAND} ticket start <N>",
                 f"each {COMMAND} ticket permit <N> --pr <PR>", f"each {COMMAND} status", f"{COMMAND} finish",
                 "gh issue create", "gh api", "each gh pr create", "each gh pr view", "each gh pr review",
                 "each gh pr merge <PR> --match-head-commit <head SHA>", "each gh issue close", "gh pr comment",
                 f'python3 "{SCRIPTS / "open_closing_issues.py"}" <PR>...', "each git fetch origin", "each git push")
        for lines, needed, absent, need in ((only_git, writes, ("pass spec", "gh issue create"), "writes Git"),
                                            (only_network, reads, ("each git commit", "run_suite.py"),
                                             "uses the network")):
            block = "\n".join(lines)
            for text in needed:
                self.assertIn(text, block)
            for text in absent:
                self.assertNotIn(text, block)
            for line in lines[1:]:
                self.assertRegex(line, r"^- (Phase [2-8]|Finish): .+ \((writes Git|uses the network|writes Git and "
                                       r"uses the network)\)$")
                self.assertIn(need, line)
        self.assertIn(f"- Phase 4: each run of {run_suite}, whose suite lock is in the Git common folder (writes Git)",
                      only_git)
        self.assertEqual(sorted(both[1:]), sorted(set(only_git[1:]) | set(only_network[1:])))
        phases = [line.split(":")[0] for line in both[1:]]
        self.assertEqual(phases, sorted(phases, key=lambda phase: phase.replace("Finish", "Phase 9")))

    def test_a_gh_login_failure_asks_for_no_run_outside_the_sandbox(self):
        # #1143: a missing or expired gh login fails outside the sandbox too.
        login = ("Login: gh has no working login, so this session cannot read GitHub (gh api graphql failed: {}). "
                 "A run outside the sandbox does not help: ask the user to sign in with gh auth login, then run "
                 "status again.")
        missing = "gh routing: no stored github.com credential. Sign in with gh auth login"
        expired = "HTTP 401: Bad credentials (https://api.github.com/graphql)"
        for error, args in ((missing, ("init", "demo")), (expired, ("status",))):
            with self.subTest(error=error):
                self.github({"fail": error})
                result = self.run_script(*args)
                self.assertEqual(self.sandbox(result), [])
                self.assertIn(login.format(error), result.stdout.splitlines())

        self.read_only_git()
        result = self.run_script("status")
        self.assertIn(login.format(expired), result.stdout.splitlines())
        block = "\n".join(self.sandbox(result))
        self.assertTrue(block.startswith("Sandbox: this session cannot write the Git common folder "), block)
        self.assertIn("Each command below writes Git, so", block)
        self.assertIn("each git commit", block)
        self.assertNotIn("gh pr create", block)

    def test_the_sandbox_block_names_the_current_and_later_positions(self):
        self.through_tickets(subs=(issue(11, TICKET_BODY), issue(12, TICKET_BODY)))
        self.run_script("ticket", "start", "11")
        self.read_only_git()

        block = "\n".join(self.sandbox(self.run_script("status")))

        self.assertIn("each git commit", block)
        self.assertIn("dev-skills:repo-cleanup", block)
        self.assertIn("git reset --keep <default>", block)  # phase 4 of ticket #12
        self.assertNotIn("lean_tests.py pin --record", block)  # phase 3 is done
        self.assertLess(block.index("each git commit"), block.index("git reset --keep"))

        self.run_script("ticket", "stop", "12", "--reason", "out of scope")
        self.assertNotIn("git reset --keep", "\n".join(self.sandbox(self.run_script("status"))))
        self.github({"fail": "gh: network down"})
        block = "\n".join(self.sandbox(self.run_script("status")))
        self.assertIn("git reset --keep", block)  # the position is unknown, so phases 4 to 8 count
        self.assertIn(f"{COMMAND} ticket start <N>", block)


def load_step_script():
    """Import matt_automode.py, with its folder on sys.path for its sibling modules."""
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location("matt_automode_under_test", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


# Git commands that only read; each other git command in STEPS counts as a Git write.
GIT_READS = frozenset({"merge-base", "diff", "log", "show", "rev-parse", "status", "ls-tree", "cat-file", "rev-list"})
# Step-script commands that neither read GitHub nor write Git.
LOCAL_COMMANDS = frozenset({"pass grilling", "pass review", "ticket stop", "rules"})
# STEPS values that are facts of the run, not commands.
FACT_VALUES = frozenset({"ticket", "spec", "comparison", "folder", "research", "tickets", "prs", "pr_numbers",
                         "command", "avoid_terms"})
# The fixed prose forms of STEPS that name a Git write or a network use, and the command that each needs.
PROSE = ((r"\bCommit the changes\b|\bfix, commit\b", "git commit"), (r"\bPush the branch\b", "git push"),
         (r"\bPublish the spec\b|\bPublish each ticket\b", "gh issue create"), (r"\bread it back\b", "gh issue view"),
         (r"\bopen the PR\b", "gh pr create"), (r"\bdev-skills:repo-cleanup\b", "repo-cleanup"),
         (r"\bClose a ticket by hand\b|\bClose #\{spec\}", "gh issue close"),
         (r"\bpost its record on the last merged PR\b", "gh pr comment"),
         (r"\blean_tests\.py pin --record\b", "lean_tests.py pin --record"))


def missing_commands(steps: dict, table: dict) -> list[str]:
    """Return each command of STEPS that writes Git or uses the network and that the table of its position lacks."""
    missing = []
    for key, texts in steps.items():
        text = " ".join(texts)
        entries = " ".join(command for _, _, command in table.get(key, ()))
        needed = [f"git {verb}" for verb in re.findall(r"\bgit (reset --\w+|[a-z][a-z-]*)", text)
                  if verb not in GIT_READS]
        needed += [f"gh {name}" for name in re.findall(r"\bgh (api|[a-z]+ [a-z]+)\b", text)]
        needed += [f"{{command}} {name}" for name in re.findall(
            r"\{command\} (pass [a-z]+|ticket [a-z]+|[a-z]+)", text) if name not in LOCAL_COMMANDS]
        needed += [f"{{{name}}}" for _, name, _, _ in string.Formatter().parse(text)
                   if name and name not in FACT_VALUES]
        needed += [command for pattern, command in PROSE if re.search(pattern, text)]
        missing += [f"{key}: {command}" for command in dict.fromkeys(needed) if command not in entries]
    return missing


class SandboxCommandTableTest(unittest.TestCase):
    """#874: the table of the commands that write Git or use the network covers each such command of STEPS."""

    def test_each_steps_command_that_writes_git_or_uses_the_network_is_in_the_table(self):
        module = load_step_script()

        self.assertEqual(set(module.SANDBOX_COMMANDS), set(module.STEPS))
        self.assertEqual(missing_commands(module.STEPS, module.SANDBOX_COMMANDS), [])
        steps = {**module.STEPS, "work": module.STEPS["work"] + ("Run git cherry-pick <sha>, then gh run list.",)}
        self.assertEqual(missing_commands(steps, module.SANDBOX_COMMANDS),
                         ["work: git cherry-pick", "work: gh run list"])
        table = {**module.SANDBOX_COMMANDS, "work": module.SANDBOX_COMMANDS["work"][1:]}
        self.assertEqual(missing_commands(module.STEPS, table), ["work: {run_suite}"])
        for key, entries in module.SANDBOX_COMMANDS.items():
            for phase, needs, command in entries:
                with self.subTest(key=key, command=command):
                    self.assertRegex(phase, r"^(Phase [1-8]|Finish)$")
                    self.assertTrue(needs and set(needs) <= {module.WRITES_GIT, module.USES_NETWORK})
                    command.format(command="", run_suite="", open_closing="")

    def test_the_github_probe_counts_each_read_that_fails_or_times_out_as_cannot(self):
        module = load_step_script()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        gh = folder / "gh"
        answer = "#!/bin/sh\necho '{\"data\": {\"repository\": %s}}'\n"
        cases = (("#!/bin/sh\nexec /bin/sleep 30\n", 0o755, "gh api graphql gave no answer in 0.5 s"),
                 (answer % "{}", 0o644, "gh cannot run: Permission denied"),
                 (answer % "{}", 0o755, "gh api graphql gave an answer without the repository name"),
                 (answer % '{"nameWithOwner": "o/r"}', 0o755, None))
        for script, mode, expected in cases:
            with self.subTest(expected=expected):
                gh.write_text(script)
                gh.chmod(mode)
                # Only this folder is on PATH, so no other gh runs.
                with mock.patch.dict(os.environ, {"PATH": str(folder)}):
                    begin = time.monotonic()
                    problem = module.github_problem(seconds=0.5)

                self.assertLess(time.monotonic() - begin, 10)
                self.assertEqual(problem, expected)


if __name__ == "__main__":
    unittest.main()
