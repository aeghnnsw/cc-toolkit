"""Checks of matt_automode_hook.py, the automode hook of matt-automode (#754).

Each check runs the hook as a process with a Claude Code payload on stdin, in a
temporary Git repository with an origin remote and refs/remotes/origin/HEAD,
and a run state that matt_automode.py made. The origin URL names GitHub, and a
Git URL rewrite sends it to a local bare repository. A fake gh (fake_gh.py)
answers the checks of each head as passed, unless a test sets them, so no
test reads GitHub. The checks follow the user stories and the block rules of
#754, and the fixes of the panel review of PR #755:

- the session record and the reminder after a compaction or a resume;
- the verify gate at the merge: no verify skill, docs and tests only, a verify
  run that covers the merge, a change after the verify run (also by the shell),
  observe and enforce modes;
- the gate settings file: read at the default branch, a change of it blocked in
  every mode, an unknown mode blocked;
- the merges that the hook cannot decide, which it blocks in every mode, and
  the calls that it reads as data, which pass;
- `status` shows the gates part, and "not checked" without a session record;
- the checks of the PR head (#793): a pending or failed check blocks the merge,
  and so does a head that the hook cannot check;
- the merge-permit gate (#851): a merge needs a merge permit of the step script
  for its head, and for its PR number when it names one; observe and enforce
  modes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
PLUGIN = TESTS.parent
SCRIPTS = PLUGIN / "scripts"
SCRIPT = SCRIPTS / "matt_automode.py"
HOOK = SCRIPTS / "matt_automode_hook.py"
SETTINGS = ".dev-skills/automode-gates.json"
SKILL = ".claude/skills/verify/SKILL.md"
SESSION = "session-1"
LISTEN = "gh event listen --resource https://github.com/o/r/pull/5"


def rollup(state: str, *nodes: dict) -> dict:
    """Return a commit object as GitHub gives it: its check rollup state and its checks."""
    return {"statusCheckRollup": {"state": state, "contexts": {"nodes": list(nodes)}}}


def check_run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def passed() -> dict:
    return rollup("SUCCESS", check_run("tests"), check_run("claude", conclusion="SKIPPED"))


@unittest.skipUnless(shutil.which("git"), "needs git")
class AutomodeHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_gh.py"}" "$@"\n')
        gh.chmod(0o755)
        self.github({"*": passed()})
        self.origin = self.tmp / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(self.origin)], check=True,
                       capture_output=True)
        (self.tmp / "gitconfig").write_text(f'[url "{self.origin}"]\n\tinsteadOf = https://github.com/o/r.git\n')
        self.state_dir = self.tmp / "state"
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        FAKE_GH_DATA=str(self.tmp / "gh.json"), FAKE_GH_LOG=str(self.tmp / "gh.log"),
                        MATT_AUTOMODE_STATE_DIR=str(self.state_dir), CLAUDE_CONFIG_DIR=str(self.tmp / "claude"),
                        GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.tmp),
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        for name in ("T3CODE_THREAD_ID", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GH_REPO", "GH_HOST",
                     "PYTHON"):
            self.env.pop(name, None)
        self.repo = self.tmp / "repo"
        self.git("init", "-q", "-b", "master", str(self.repo), cwd=self.tmp)
        self.repo = self.repo.resolve()
        self.git("remote", "add", "origin", "https://github.com/o/r.git")
        self.write("a.py", "a = 1\n")
        self.write(".gitignore", ".scratch/\n")
        self.commit("base", "a.py", ".gitignore")
        self.publish()
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")
        self.git("checkout", "-q", "-b", "feature")

    # Helpers.

    def github(self, commits: dict) -> None:
        """Set the commit objects that the fake gh gives, by full SHA or "*" for each other SHA."""
        (self.tmp / "gh.json").write_text(json.dumps({"graphql": {"nameWithOwner": "o/r", "commits": commits}}))

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, capture_output=True,
                              text=True, check=True).stdout.strip()

    def write(self, path: str, text: str) -> None:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self, message: str, *paths: str) -> str:
        self.git("add", "--", *paths)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def publish(self) -> None:
        """Make HEAD the default branch of origin, and fetch it."""
        self.git("push", "-q", "-f", "origin", "HEAD:refs/heads/master")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")

    def on_master(self, path: str, text: str) -> None:
        """Commit a file on the default branch of origin, then return to the feature branch."""
        branch = self.git("rev-parse", "--abbrev-ref", "HEAD")
        self.git("checkout", "-q", "master")
        self.write(path, text)
        self.commit(f"add {path}", path)
        self.publish()
        self.git("checkout", "-q", branch)
        self.git("rebase", "-q", "master")

    def mode(self, verify: str) -> None:
        self.on_master(SETTINGS, json.dumps({"verify": verify}) + "\n")

    def verify_skill(self) -> None:
        self.on_master(SKILL, "---\nname: verify\ndescription: Run the app.\n---\nRun it.\n")

    def run_script(self, *args: str, env: dict | None = None,
                   cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        result = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo, env=env or self.env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def hook(self, payload: dict, env: dict | None = None, code: int = 0,
             cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        payload = {"session_id": SESSION, "cwd": str(cwd or self.repo), "transcript_path": str(self.tmp / "t.jsonl"),
                   **payload}
        result = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), cwd=cwd or self.repo,
                                env=env or self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result

    def shell(self, command: str, **kwargs) -> subprocess.CompletedProcess[str]:
        return self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                          "tool_input": {"command": command}}, **kwargs)

    def start(self, env: dict | None = None) -> None:
        """Start a run, and record the session as the hook does when it runs status."""
        self.run_script("init", "demo", env=env)
        self.shell(f'python3 "{SCRIPT}" status', env=env)

    def merge(self, head: str, **kwargs) -> subprocess.CompletedProcess[str]:
        return self.shell(f"gh pr merge 5 --squash --match-head-commit {head}", **kwargs)

    def state(self, tree: Path | None = None) -> dict:
        (path,) = (tree or self.repo).glob(".scratch/*/automode.json")
        return json.loads(path.read_text())

    def checks(self) -> list[dict]:
        return self.state().get("merge_checks", [])

    def status(self) -> str:
        return self.run_script("status").stdout

    def verify_started(self, skill: str = "verify", **kwargs) -> subprocess.CompletedProcess[str]:
        return self.hook({"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": skill},
                          "tool_response": {"success": True, "commandName": skill}}, **kwargs)

    def typed_verify(self, source: str) -> None:
        self.hook({"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command",
                   "command_name": "verify", "command_args": "", "command_source": source, "prompt": "/verify"})

    def load_skill(self, name: object = "dev-skills:matt-automode", success: bool = True,
                   **kwargs) -> subprocess.CompletedProcess[str]:
        return self.hook({"hook_event_name": "PostToolUse", "tool_name": "Skill", "tool_input": {"skill": name},
                          "tool_response": {"success": success, "commandName": name}}, **kwargs)

    def context(self, result: subprocess.CompletedProcess[str], event: str = "PostToolUse") -> str:
        """Return the one line of context that the hook adds, and check its form."""
        self.assertEqual(result.stderr, "")
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(set(output), {"hookEventName", "additionalContext"})
        self.assertEqual(output["hookEventName"], event)
        self.assertNotIn("\n", output["additionalContext"])
        return output["additionalContext"]

    # The line when a session loads the skill (#767).

    def test_loading_the_skill_without_a_run_names_init_then_status(self):
        line = self.context(self.load_skill())

        self.assertIn(f"no automode run is open in {self.repo}", line)
        self.assertIn(f'Run python3 "{SCRIPT}" init <slug> from the checkout where the session started, then '
                      f'python3 "{SCRIPT}" status', line)
        self.assertFalse(self.state_dir.exists())
        self.assertEqual(list(self.repo.glob(".scratch/*/automode.json")), [])

    def test_loading_the_skill_with_an_open_run_names_status(self):
        self.run_script("init", "demo")

        line = self.context(self.load_skill("matt-automode"))

        self.assertIn("the automode run demo is open in ", line)
        self.assertIn(f'Run python3 "{SCRIPT}" status', line)
        self.assertNotIn("init", line)
        self.assertFalse(self.state_dir.exists())
        self.assertNotIn("sessions", self.state())

    def test_a_typed_skill_command_gets_the_line(self):
        result = self.hook({"hook_event_name": "UserPromptExpansion", "expansion_type": "slash_command",
                            "command_name": "dev-skills:matt-automode", "command_args": "fix #1",
                            "command_source": "plugin", "prompt": "/dev-skills:matt-automode fix #1"})

        self.assertIn("init <slug>", self.context(result, "UserPromptExpansion"))

    def test_where_the_hook_cannot_tell_the_line_names_status(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        self.run_script("init", "demo")
        (folder,) = self.repo.glob(".scratch/*/automode.json")
        second = self.repo / ".scratch" / "20000101-copy"
        second.mkdir()
        shutil.copy(folder, second / "automode.json")

        for cwd in (outside, self.repo):
            with self.subTest(cwd=cwd):
                line = self.context(self.load_skill(cwd=cwd))
                self.assertIn(f'run python3 "{SCRIPT}" status from the checkout where the session started', line)
                self.assertNotIn("init <slug>", line)

    def test_no_line_for_a_failed_call_another_name_or_another_event(self):
        for name in ("Dev-Skills:Matt-Automode", "matt-automode-x", "other:matt-automode", " matt-automode",
                     "dev-skills:matt-automode ", "verify", None, ["matt-automode"]):
            with self.subTest(name=name):
                self.assertEqual(self.load_skill(name).stdout, "")
        self.assertEqual(self.load_skill(success=False).stdout, "")
        pre = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Skill",
                         "tool_input": {"skill": "dev-skills:matt-automode"}})
        typed = self.hook({"hook_event_name": "UserPromptExpansion", "command_name": "other:matt-automode",
                           "command_source": "plugin"})
        self.assertEqual((pre.stdout, typed.stdout), ("", ""))

    def test_the_line_changes_no_merge_check_in_a_recorded_session(self):
        self.start()
        sessions = self.state()["sessions"]

        line = self.context(self.load_skill())
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)
        blocked = self.hook({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                             "tool_input": {"command": f"gh pr merge 5 --squash --match-head-commit {head}",
                                            "skill": "dev-skills:matt-automode"}}, code=2)

        self.assertIn("the automode run demo is open", line)
        self.assertEqual(self.state()["sessions"], sessions)
        self.assertIn("the PR changes the gate settings file", blocked.stderr)

    # Session record and reminder.

    def test_status_records_the_session_and_a_compaction_gets_a_reminder(self):
        self.start()
        first = self.status()

        result = self.hook({"hook_event_name": "SessionStart", "source": "compact"})

        self.assertTrue((self.state_dir / SESSION).is_file())
        self.assertEqual([entry["session"] for entry in self.state()["sessions"]], [SESSION])
        context = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(context["hookEventName"], "SessionStart")
        self.assertIn(f'python3 "{SCRIPT}" status', context["additionalContext"])
        self.assertIn("Hook: 1 session record(s) of the Claude Code hook", first)
        self.assertNotIn("Verify: not checked", first)

    def test_a_session_without_a_record_gets_no_reminder_and_no_check(self):
        self.run_script("init", "demo")
        self.mode("off")
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)

        reminder = self.hook({"hook_event_name": "SessionStart", "source": "resume"})
        merge = self.merge(head)

        self.assertEqual((reminder.stdout, merge.stdout, merge.stderr), ("", "", ""))
        self.assertFalse(self.state_dir.exists())
        self.assertIn("Verify: not checked (no session of this run has a session record", self.status())

    def test_a_copy_of_the_step_script_records_no_session(self):
        copy = self.tmp / "copy" / "matt_automode.py"
        copy.parent.mkdir()
        shutil.copy(SCRIPT, copy)
        self.run_script("init", "demo")

        self.shell(f'python3 "{copy}" status')

        self.assertFalse((self.state_dir / SESSION).exists())

    def test_a_run_of_another_thread_is_not_checked(self):
        owner = dict(self.env, T3CODE_THREAD_ID="thread-1")
        self.start(env=owner)
        self.write(SETTINGS, "{}\n")
        head = self.commit("change the settings", SETTINGS)

        self.merge(head, env=dict(self.env, T3CODE_THREAD_ID="thread-2"))
        blocked = self.merge(head, env=owner, code=2)

        self.assertIn("gate settings file", blocked.stderr)

    # A work tree whose path ends in a space (#838).

    def move_to_a_path_that_ends_in_a_space(self) -> Path:
        """Move the work repository to <tmp>/repo , make another repository at <tmp>/repo, and return the move."""
        spaced = self.repo.with_name("repo ")
        self.repo.rename(spaced)
        self.git("init", "-q", "-b", "master", str(self.repo), cwd=self.tmp)
        self.repo = spaced
        return spaced

    def test_init_and_status_use_a_work_tree_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the
        # path (#838). Beside it, <tmp>/repo is a repository with no run.
        spaced = self.move_to_a_path_that_ends_in_a_space()

        init = self.run_script("init", "demo", "--issue", "7")
        status = self.run_script("status")

        folder = f"{spaced.parent}/repo /.scratch/7-demo"
        self.assertEqual(init.stdout.splitlines()[1:3], ["Ignore: Git ignores .scratch/ (.gitignore:1:.scratch/)",
                                                         f"Planning folder: {folder} (created)"])
        self.assertTrue(status.stdout.splitlines()[1].startswith(f"Run: demo   Folder: {folder}   Owner: none   "),
                        status.stdout)

    def test_a_step_in_a_work_tree_whose_path_ends_in_a_space_records_that_work_tree(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the
        # path (#838). Beside it, <tmp>/repo is another repository.
        spaced = self.move_to_a_path_that_ends_in_a_space()

        self.shell(f'python3 "{SCRIPT}" status')

        record = json.loads((self.state_dir / SESSION).read_text())
        self.assertEqual(record, {"session": SESSION, "tops": [f"{spaced.parent}/repo "]})

    # The verify gate.

    def test_no_verify_skill_passes_and_the_record_says_so(self):
        self.start()
        self.mode("enforce")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.merge(head)

        check = self.checks()[-1]
        self.assertEqual((check["decision"], check["gate"], check["text"], check["head"], check["pr"]),
                         ("passed", "verify", "no verify skill", head, "5"))
        self.assertIn(f"Verify: passed for HEAD {head}: no verify skill", self.status())

    def test_a_verify_run_before_the_commit_covers_the_merge(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        self.write("b.py", "b = 1\n")
        self.verify_started()
        head = self.commit("change", "a.py", "b.py")

        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")
        self.assertIn("covers the 2 changed files", self.checks()[-1]["text"])
        self.assertEqual(len(self.state()["verify_runs"]), 1)

    def test_a_typed_verify_records_a_verify_run(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.typed_verify("projectSettings")
        self.merge(head)

        self.assertEqual(self.state()["verify_runs"][0]["head"], head)
        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_a_change_after_the_verify_run_blocks_in_enforce_mode_each_time(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        self.verify_started()
        self.commit("change", "a.py")
        with open(self.repo / "a.py", "a") as handle:  # a shell write, not an edit tool
            handle.write("a = 3\n")
        head = self.commit("fix", "a.py")

        first = self.merge(head, code=2)
        second = self.merge(head, code=2)

        for result in (first, second):
            self.assertIn("changed after the last verify run", result.stderr)
            self.assertIn("a.py", result.stderr)
            self.assertIn("The agent cannot override a blocked merge", result.stderr)
            self.assertTrue(result.stderr.splitlines()[1].startswith("Next: run the project's verify skill"))
        self.assertEqual([check["decision"] for check in self.checks() if check["gate"] == "verify"],
                         ["blocked", "blocked"])
        self.assertIn(f"Verify: blocks the merge of HEAD {head}", self.status())

    def test_a_personal_verify_skill_gives_no_verify_run(self):
        self.start()
        personal = self.tmp / "claude" / "skills" / "verify"
        personal.mkdir(parents=True)
        (personal / "SKILL.md").write_text("---\nname: verify\ndescription: Mine.\n---\nRun it.\n")

        result = self.verify_started()
        self.typed_verify("userSettings")

        self.assertEqual(self.state().get("verify_runs", []), [])
        self.assertIn("personal skill", json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"])
        self.typed_verify("projectSettings")
        self.assertEqual(len(self.state()["verify_runs"]), 1)

    def test_a_nested_project_verify_skill_counts(self):
        self.start()
        self.mode("enforce")
        self.on_master("apps/web/" + SKILL, "---\nname: verify\ndescription: Run the app.\n---\nRun it.\n")
        self.write("apps/web/a.py", "a = 1\n")

        self.verify_started("apps/other:verify")
        self.assertEqual(self.state().get("verify_runs", []), [])
        self.verify_started("apps/web:verify")
        head = self.commit("change", "apps/web/a.py")
        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_a_symbolic_link_or_a_submodule_after_the_verify_run_passes(self):
        sub = self.tmp / "sub"
        self.git("init", "-q", "-b", "master", str(sub), cwd=self.tmp)
        (sub / "s.py").write_text("s = 1\n")
        self.git("add", "s.py", cwd=sub)
        self.git("commit", "-q", "-m", "s", cwd=sub)
        self.start()
        self.mode("enforce")
        self.verify_skill()
        (self.repo / "link.py").symlink_to("a.py")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")

        self.verify_started()
        head = self.commit("add a link and a submodule", "link.py", ".gitmodules", "sub")
        self.merge(head)

        self.assertEqual(self.checks()[-1]["decision"], "passed")

    def test_observe_mode_allows_the_merge_and_records_an_observation(self):
        self.start()
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        context = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertNotIn("permissionDecision", context)
        self.assertIn("observe mode", context["additionalContext"])
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["mode"]), ("observed", "observe"))
        status = self.status()
        self.assertIn("Gates: verify observe, permit observe (no .dev-skills/automode-gates.json at origin/master",
                      status)
        self.assertIn(f"Verify: would block the merge of HEAD {head}: no verify run", status)
        self.assertIn(f"PR #5 at {head}: observed (verify)", status)

    def test_docs_and_tests_need_no_verify_run(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        for path in ("README.md", "docs/guide.html", "tests/test_a.py", "src/a_test.go", "web/a.spec.ts"):
            self.write(path, "x\n")
        head = self.commit("docs and tests", "README.md", "docs/guide.html", "tests/test_a.py",
                           "src/a_test.go", "web/a.spec.ts")

        self.merge(head)

        self.assertEqual(self.checks()[-1]["text"], "the changes are docs and tests only")

    def test_a_default_branch_behind_origin_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        old = self.git("rev-parse", "refs/remotes/origin/master")
        self.git("checkout", "-q", "-b", "elsewhere", "master")
        self.write(SETTINGS, json.dumps({"verify": "enforce"}) + "\n")
        self.commit("enforce", SETTINGS)
        self.git("push", "-q", "origin", "elsewhere:refs/heads/master")
        self.git("update-ref", "refs/remotes/origin/master", old)
        self.git("checkout", "-q", "feature")

        result = self.merge(head, code=2)

        self.assertIn("git fetch origin", result.stderr)
        self.assertEqual(self.checks()[-1]["gate"], "origin")

    def test_the_mode_comes_from_the_default_branch_not_the_pr(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.git("checkout", "-q", "-b", "other", "master")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        self.merge(head, code=2)

        self.assertEqual(self.checks()[-1]["mode"], "enforce")

    # The gate settings file.

    def test_a_change_of_the_settings_file_is_blocked_in_every_mode(self):
        self.start()
        for mode in ("off", "observe", "enforce"):
            with self.subTest(mode=mode):
                self.mode(mode)
                self.write(SETTINGS, "{}\n")
                head = self.commit("change the gate", SETTINGS)

                result = self.merge(head, code=2)

                self.assertIn("the PR changes the gate settings file", result.stderr)
                self.assertIn("leave this merge to the user", result.stderr)
                self.assertEqual(self.checks()[-1]["gate"], "settings")
                self.git("reset", "-q", "--hard", "master")

    def test_an_unknown_mode_or_gate_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        self.commit("change", "a.py")
        for text in ('{"verify": "strict"}', '{"verfy": "enforce"}', "not json", "[]",
                     '{"verify": "enforce", "verify": "off"}'):
            with self.subTest(text=text):
                self.on_master(SETTINGS, text + "\n")
                head = self.git("rev-parse", "HEAD")

                result = self.merge(head, code=2)

                self.assertIn(SETTINGS, result.stderr)
                self.assertIn("Gates: cannot decide", self.status())

    # The checks of the PR head (#793).

    def test_a_pending_check_of_the_head_blocks_the_merge_in_every_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        self.commit("change", "a.py")
        self.github({"*": rollup("PENDING", check_run("tests (ubuntu)"),
                                 check_run("tests (macos)", "IN_PROGRESS", None))})
        for mode in ("off", "observe", "enforce"):
            with self.subTest(mode=mode):
                self.mode(mode)
                head = self.git("rev-parse", "HEAD")

                result = self.merge(head, code=2)

                self.assertIn(f"a check of the head {head} is pending (PENDING): tests (macos)", result.stderr)
                self.assertIn("Next: wait until each check of the head finishes", result.stderr)
                self.assertIn("report the PR URL and the full head SHA", result.stderr)
                self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"], self.checks()[-1]["head"]),
                                 ("blocked", "checks", head))
        call = json.loads((self.tmp / "gh.log").read_text().splitlines()[-1])
        self.assertEqual(call[:2], ["api", "graphql"])
        self.assertEqual(call[call.index("--hostname") + 1], "github.com")  # not GH_HOST or the default host of gh
        for field in ("owner=o", "name=r", f"head={head}"):
            self.assertIn(field, call)

    def test_a_failed_check_of_the_head_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({head: rollup("FAILURE", check_run("tests"), check_run("lint", conclusion="FAILURE"),
                                  check_run("docs", conclusion="CANCELLED"),
                                  {"__typename": "StatusContext", "context": "ci/old", "state": "ERROR"})})

        result = self.merge(head, code=2)

        self.assertIn(f"a check of the head {head} failed (FAILURE): lint, docs, ci/old", result.stderr)
        self.assertIn("Next: fix the failure on the PR branch", result.stderr)
        self.assertEqual(self.checks()[-1]["gate"], "checks")
        self.assertIn(f"PR #5 at {head}: blocked (checks)", self.status())

    def test_a_head_that_the_hook_cannot_check_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        answers = {"GitHub lacks the commit": {}, "not a commit": {"*": {}},
                   "unknown state": {"*": rollup("SOMETHING")}, "no checks list": {"*": {"statusCheckRollup": {}}}}
        for name, commits in answers.items():
            with self.subTest(name=name):
                self.github(commits)

                result = self.merge(head, code=2)

                self.assertIn(f"the hook cannot read the checks of the head {head}", result.stderr)
                self.assertEqual(self.checks()[-1]["gate"], "checks")
        (self.tmp / "gh.json").write_text(json.dumps({"fail": "HTTP 502: Bad Gateway"}))
        self.assertIn("HTTP 502", self.merge(head, code=2).stderr)
        gh, fake = self.tmp / "bin" / "gh", (self.tmp / "bin" / "gh").read_text()
        answer = {"data": {"repository": {"object": {"statusCheckRollup": None}}}, "errors": [{"message": "busy"}]}
        gh.write_text(f"#!/bin/sh\necho '{json.dumps(answer)}'\n")  # errors with exit status 0
        self.assertIn("GitHub answered with errors", self.merge(head, code=2).stderr)
        gh.write_text(fake)
        self.github({"*": passed()})
        self.git("remote", "set-url", "origin", str(self.origin))
        self.assertIn("origin is not a GitHub repository", self.merge(head, code=2).stderr)

    def test_a_head_without_checks_passes(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({head: {"statusCheckRollup": None}})

        self.merge(head)

        self.assertEqual([check["gate"] for check in self.checks()], ["permit", "verify"])
        self.assertIn(f"head={head}", json.loads((self.tmp / "gh.log").read_text().splitlines()[-1]))

    def test_the_t3_merge_tool_gets_the_check_of_the_head(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.github({"*": rollup("EXPECTED")})

        result = self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                            "tool_input": {"expectedHeadSha": head}}, code=2)

        self.assertIn(f"a check of the head {head} is pending (EXPECTED): GitHub names no check", result.stderr)
        self.assertEqual((self.checks()[-1]["pr"], self.checks()[-1]["gate"]), (None, "checks"))

    # The merge-permit gate (#851).

    def add_permit(self, head: str, pr: int = 5, ticket: str = "implementing",
                   time: str = "2026-12-04T00:00:00Z") -> None:
        """Store a merge permit of ticket #10 in the run state, as ticket permit of the step script does after its
        checks, with the ticket in the state ticket and its phase 5 record at 2026-12-03."""
        (path,) = self.repo.glob(".scratch/*/automode.json")
        state = json.loads(path.read_text())
        state["tickets"] = [{"number": 10, "state": ticket, "started": "2026-12-03T00:00:00Z",
                             "worktree": str(self.repo), "comparison": self.git("rev-parse", "master"),
                             "review": {"time": "2026-12-03T00:00:00Z", "kind": "attested", "head": head,
                                        "record": "05_review.md", "checked": "test"}}]
        state.setdefault("permits", []).append({"time": time, "ticket": 10, "pr": pr, "head": head,
                                                "command": f"gh pr merge {pr} --match-head-commit {head} --squash"})
        path.write_text(json.dumps(state))

    def permit_checks(self) -> list[dict]:
        return [check for check in self.checks() if check["gate"] == "permit"]

    def test_a_merge_without_a_permit_is_observed_then_blocked_in_enforce_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("The merge-permit gate of matt-automode is in observe mode, so this merge goes through.",
                      context)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", context)
        self.assertEqual([(check["decision"], check["mode"]) for check in self.permit_checks()],
                         [("observed", "observe")])
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        head = self.git("rev-parse", "HEAD")

        result = self.merge(head, code=2)

        self.assertIn(f"blocked the merge: the merge-permit gate failed for {head}: no merge permit for PR #5 at the "
                      f"head {head}", result.stderr)
        self.assertIn(f'python3 "{SCRIPT}" ticket permit <N> --pr <PR>', result.stderr)
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"], self.checks()[-1]["mode"]),
                         ("blocked", "permit", "enforce"))
        self.assertIn("Gates: verify observe, permit enforce (.dev-skills/automode-gates.json at origin/master)",
                      self.status())

    def test_a_permit_for_the_head_and_the_pr_passes_the_gate(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.add_permit("1" * 40)
        self.add_permit(head, pr=6)

        base = self.git("rev-parse", "master")

        result = self.merge(head, code=2)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)
        result = self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                            "tool_input": {"number": 6, "expectedHeadSha": base}}, code=2)
        self.assertIn(f"no merge permit for PR #6 at the head {base}", result.stderr)

        self.add_permit(head)
        self.merge(head)
        self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                   "tool_input": {"expectedHeadSha": head}})

        self.assertEqual([check["decision"] for check in self.permit_checks()],
                         ["blocked", "blocked", "passed", "passed"])
        self.assertIn("the merge permit of 2026-12-04T00:00:00Z for ticket #10, PR #5", self.permit_checks()[2]["text"])

    def test_a_merge_names_its_pr_by_number_or_names_no_pr(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.add_permit(head, pr=6)

        result = self.shell(f"gh pr merge '#5' --squash --match-head-commit {head}", code=2)
        self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)
        result = self.shell(f"gh pr merge feature --squash --match-head-commit {head}", code=2)
        self.assertIn("the merge names the PR as feature; a merge permit counts only for a merge that names the PR "
                      "by its number, or names no PR", result.stderr)
        self.shell(f"gh pr merge '#6' --squash --match-head-commit {head}")
        self.shell(f"gh pr merge --squash --match-head-commit {head}")

        self.assertEqual([(check["pr"], check["decision"]) for check in self.permit_checks()],
                         [("#5", "blocked"), ("feature", "blocked"), ("#6", "passed"), (None, "passed")])

    def test_a_permit_counts_only_while_its_ticket_is_in_progress_after_its_phase_five_record(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        for ticket, time in (("stopped", "2026-12-04T00:00:00Z"), ("planned", "2026-12-04T00:00:00Z"),
                             ("implementing", "2026-12-02T00:00:00Z")):
            with self.subTest(ticket=ticket, time=time):
                (path,) = self.repo.glob(".scratch/*/automode.json")
                state = json.loads(path.read_text())
                state["permits"] = []
                path.write_text(json.dumps(state))
                self.add_permit(head, ticket=ticket, time=time)

                result = self.merge(head, code=2)

                self.assertIn(f"no merge permit for PR #5 at the head {head}", result.stderr)

    def test_the_merge_permit_gate_can_be_off(self):
        self.start()
        self.on_master(SETTINGS, json.dumps({"permit": "off", "verify": "enforce"}) + "\n")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head)

        self.assertEqual(result.stdout, "")
        self.assertEqual([(check["gate"], check["decision"], check["text"]) for check in self.checks()],
                         [("permit", "passed", "the merge-permit gate is off"),
                          ("verify", "passed", "no verify skill")])

    # Merges that the hook cannot decide.

    def test_merges_that_the_hook_cannot_check_are_blocked_in_observe_mode(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        run = "--jq '\"gh pr merge 5 --squash\"'"
        commands = {
            "no head": "gh pr merge 5 --squash",
            "short head": f"gh pr merge 5 --match-head-commit {head[:12]}",
            "variable head": "gh pr merge 5 --match-head-commit $HEAD_SHA",
            "substituted head": "gh pr merge 5 --match-head-commit $(git rev-parse HEAD)",
            "two heads": f"gh pr merge 5 --match-head-commit {head} --match-head-commit {head}",
            "api": "gh api -X PUT repos/o/r/pulls/5/merge",
            "graphql": "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
            "alias set": "gh alias set pm 'pr merge'",
            "wrapped": f"env gh pr merge 5 --match-head-commit {head}",
            "shell string": f'sh -c "gh pr merge 5 --match-head-commit {head}"',
            "eval": f'eval "gh pr merge 5 --match-head-commit {head}"',
            "python": f"python3 -c \"import os; os.system('gh pr merge 5 --match-head-commit {head}')\"",
            "other repository": f"gh pr merge 5 -R x/y --match-head-commit {head}",
            "other repository URL": f"gh pr merge https://github.com/x/y/pull/5 --match-head-commit {head}",
            "unknown head": "gh pr merge 5 --match-head-commit " + "0" * 40,
            # The fail-open inputs of the review of #754: each may merge, and the hook cannot read it.
            "flag before merge": "gh pr -R o/r merge 5 --squash",
            "repo before merge": f"gh pr --repo=o/r merge 5 --match-head-commit {head}",
            "exec": "exec gh pr merge 5 --squash",
            "exit before": "true || exit; gh pr merge 5 --squash",
            "exit pipe": "exit | gh pr merge 5",
            "logout pipe": "logout | gh pr merge 5",
            "here-string": 'bash <<< "gh pr merge 5 --squash"',
            "comment": "gh pr view 5 # gh pr merge 5",
            "assigned head": f"S={head}; gh pr merge 5 --match-head-commit $S",
            "reassigned head": f"S={'1' * 40}; false && S={head}; gh pr merge 5 --match-head-commit $S",
            "joined short flags": f"gh pr merge 5 -dRx/y --match-head-commit {head}",
            "attached value": f"gh pr merge 5 -Ro/r --match-head-commit {head}",
            "uppercase URL": f"gh pr merge HTTPS://github.com/x/y/pull/5 --match-head-commit {head}",
            "lookalike host": f"gh pr merge 5 --repo evilgithub.com/o/r --match-head-commit {head}",
            "GH_REPO": f"GH_REPO=x/y gh pr merge 5 --match-head-commit {head}",
            "exported GH_REPO": f"export GH_REPO=x/y; gh pr merge 5 --match-head-commit {head}",
            "GH_HOST": f"GH_HOST=example.com gh pr merge 5 --match-head-commit {head}",
            "cd": f"cd {self.repo} && gh pr merge 5 --match-head-commit {head}",
            "split merge": 'gh pr mer""ge 5',
            "split gh": 'g""h pr merge 5',
            "ANSI-C": "gh pr $'\\x6derge' 5",
            "built gh": "G=g; ${G}h pr merge 5",
            "query file": "gh api graphql -F query=@q.graphql",
            "input file": "gh api -X PUT repos/o/r/pulls/5/x --input body.json",
            "alias": "gh pm 5",
            # The routes past the gate of the panel review of PR #755.
            "grouped api options": "gh api -iXPUT repos/o/r/pulls/5/merge",
            "percent-encoded merge": "gh api -X PUT repos/o/r/pulls/5/m%65rge",
            "enqueue mutation": ("gh api graphql -f "
                                 "query='mutation { enqueuePullRequest(input: {}) { clientMutationId } }'"),
            "extension exec": "gh extension exec land 5",
            "xargs gh": "echo pr merge 5 --squash | xargs gh",
            "xargs gh pr": "echo merge 5 --squash | xargs gh pr",
            "xargs gh api": "echo -X PUT | xargs gh api repos/o/r/pulls/5/merge",
            "python list": "python3 -c \"import subprocess; subprocess.run(['gh','pm','5'])\"",
            "stdin shell": "echo 'gh pm 5' | sh",
            "auto": f"gh pr merge 5 --auto --match-head-commit {head}",
            "time": f"time gh pr merge 5 --match-head-commit {head}",
            "eval alias": "eval 'gh pm 5'",
            "code from a here-document": "sh -c \"$(cat <<'EOF'\ngh pr merge 5\nEOF\n)\"",
            "assigned here-document": "X=\"$(cat <<'EOF'\ngh pm 5\nEOF\n)\"; sh -c \"$X\"",
            "unquoted delimiter": "git commit -m \"$(cat <<EOF\n$(gh pr merge 5)\nEOF\n)\"",
            "variable command": "$G pr merge 5",
            "data into code": "echo 'gh pm 5' | python3 -c \"import os, sys; os.system(sys.stdin.read())\"",
            "data into a script": "echo 'gh pm 5' > m.sh && bash m.sh",
            "here-document into a script": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nbash m.sh",
            "git grep pager": "git grep --open-files-in-pager='gh pm 5' x",
            "git fetch upload-pack": "git fetch --upload-pack='gh pm 5' origin",
            # The ways past the gate that the review of the panel fix found.
            "pipe into exec": "echo 'gh pr merge 5 --squash' | exec sh",
            "piped here-document": "echo $(cat <<'EOF'\ngh pr merge 5 --squash\nEOF\n) | env bash",
            "here-document in a group": "{ cat <<'EOF'\ngh pr merge 5 --squash\nEOF\n} | env sh",
            "continued here-document": "cat <<'EOF' \\\n| sh\ngh pr merge 5 --squash\nEOF",
            "operator in a quoted word": "grep -c \"<<'EOF'\" docs.md\ngh pr merge 5 --squash\ncat <<'EOF'\nnote\nEOF",
            "unquoted here-document first": "cat <<B <<'A'\n$(gh pr merge 5 --squash)\nB\nA",
            "command after the delimiter": "git commit -m \"$(cat <<'EOF'\nmsg\nEOF\ngh pm 5\nEOF\n)\"",
            "default with a substitution": "V=gh; echo $V $V ${Y:-$(gh pr merge 5 --squash)}",
            "variable that names gh": '"$GH" pm 5',
            "wrapped shell runs a file": "echo 'gh pr merge 5 --squash' > m.sh; env sh m.sh",
            # Intended (ADR 0016): a gh word in a comment blocks.
            "gh in a comment": "ls # check gh later",
            "alias in sh": "sh -c 'gh pm 5'",
            "wrapped alias": "env gh pm 5",
            # A merge beside a gh event call, which cannot merge by itself.
            "event, then merge": f"{LISTEN}; gh pr merge 5 --squash",
            "event, then alias": f"{LISTEN} && gh pm 5",
            "merge in an event option": f'{LISTEN} --jq "$(gh pr merge 5 --squash)"',
            "merge in backticks": f"{LISTEN} --jq `gh pr merge 5 --squash`",
            "event into sh": f"{LISTEN} {run} | sh",
            "event into xargs": f"{LISTEN} --jq .number | xargs gh pr merge",
            # A call that names gh event and can run text: the --jq text of gh event can hold a merge.
            "event into python -c": f"{LISTEN} {run} | python3 -c 'import os, sys; os.system(sys.stdin.read())'",
            "event into perl -e": f"{LISTEN} {run} | perl -e 'system(<STDIN>)'",
            "event in a process substitution": f"sh <({LISTEN} {run})",
            "event into a file that sh runs": f"{LISTEN} {run} > run.sh; sh run.sh",
            "event through tee into a file that bash runs": f"{LISTEN} {run} | tee run.sh && bash run.sh",
            "event in interpreter code": f"python3 -c \"import os; os.system('{LISTEN}')\"",
            "event text as a gh api path": f'P="$({LISTEN} --jq \'"repos/o/r/pulls/5/merge"\')"; gh api -X PUT "$P"',
            "event in a substitution": f'gh api -X PUT "$({LISTEN} --jq .path)"',
            "eval of event and merge": f'eval "{LISTEN}; gh pr merge 5 --squash"',
            "sh -c of event and merge": f"sh -c '{LISTEN} && gh pr merge 5 --squash'",
            "quoted event, then merge": 'gh "event" listen; gh pr merge 5',
            "here-document of event and merge into sh": f"sh <<'EOF'\n{LISTEN}\ngh pr merge 5 --squash\nEOF",
            "event, then exec merge": f"{LISTEN}; exec gh pr merge 5 --squash",
            "head from event": f'gh pr merge 5 --match-head-commit "$({LISTEN} --jq .sha)"',
        }
        for name, command in commands.items():
            with self.subTest(name=name):
                result = self.shell(command, code=2)
                self.assertIn("matt-automode hook: blocked", result.stderr)
                self.assertIn("The agent cannot override", result.stderr)

    def test_a_monitor_call_gets_the_same_check(self):
        self.start()

        self.hook({"hook_event_name": "PreToolUse", "tool_name": "Monitor",
                   "tool_input": {"command": "exec gh pr merge 5 --squash"}}, code=2)

    def test_t3_merges_that_the_hook_cannot_check_are_blocked(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        calls = {"stack": {"expectedHeadSha": head, "stack": True},
                 "auto": {"expectedHeadSha": head, "auto": True},
                 "environment": {"expectedHeadSha": head, "environmentId": "e"},
                 "short head": {"expectedHeadSha": head[:7]},
                 "other repository": {"expectedHeadSha": head, "repository": "x/y"},
                 "other repository URL": {"expectedHeadSha": head, "repository": "https://github.com/x/y"},
                 "unknown key": {"expectedHeadSha": head, "cwd": "/"},
                 "text number": {"expectedHeadSha": head, "number": "5"}}
        for name, arguments in calls.items():
            with self.subTest(name=name):
                self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                           "tool_input": arguments}, code=2)

    def test_the_t3_merge_tool_gets_the_verify_gate(self):
        self.start()
        self.mode("enforce")
        self.verify_skill()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.hook({"hook_event_name": "PreToolUse", "tool_name": "mcp__t3-code__pull_request_merge",
                            "tool_input": {"number": 7, "expectedHeadSha": head, "method": "squash"}}, code=2)

        self.assertIn("no verify run", result.stderr)
        self.assertEqual(self.checks()[-1]["pr"], "7")

    def test_commands_that_merge_no_pr_pass(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        for command in ("gh pr view 5 --json mergeable,mergeStateStatus | jq .", "git merge origin/master",
                        "gh pr list --state merged", "gh pr merge 5 --disable-auto",
                        f"gh pr merge https://github.com/o/r/pull/5 --match-head-commit {head}",
                        f"gh pr merge t3/feature --repo o/r --match-head-commit {head}",
                        f"gh pr merge 5 -s -d --match-head-commit={head}",
                        'gh issue comment 5 --body "Closed by the merge of #6"',
                        'gh pr comment 5 --body "merge note"',
                        "SHA=$(gh pr view 5 --json headRefOid --jq .headRefOid)",
                        "gh api repos/o/r/pulls/5", "gh api -X GET repos/o/r/pulls/5/merge",
                        "gh api graphql -f query='query { viewer { login } }'",
                        "cat ~/.config/gh/hosts.yml", "ls *.py", "gh --version", "which gh",
                        "env gh pr view 5",
                        # The false blocks of the panel review of PR #755.
                        "echo 'gh is installed'", "grep -rn 'gh pr merge' CONTRIBUTING.md",
                        'gh pr view "$(git branch --show-current)" --json mergeStateStatus',
                        "gh api repos/{owner}/{repo}/pulls/5", '"$PYTHON" -m pytest',
                        "gh pr create --title T --body \"$(cat <<'EOF'\nRun gh pr merge 5 after the review.\nEOF\n)\"",
                        "git commit -m \"$(cat <<'EOF'\nMerge with gh pr merge.\nEOF\n)\" && git push",
                        "gh pr list --json number -q '.[].number' | xargs -n 1 gh pr view",
                        "git ls-files | xargs grep -l gh"):
            with self.subTest(command=command):
                self.shell(command)

    def test_gh_event_and_its_name_in_a_note_pass(self):
        self.start()
        listen = f"{LISTEN} --event com.github.pull_request.review.submitted.v1"
        for command in (f"{listen} --timeout 30m", "gh event subscription list", f"timeout 1900 {listen}",
                        f"{listen} | jq -r .type", f"cat >> notes.md <<'EOF'\n- Wait with {listen}\nEOF"):
            with self.subTest(command=command):
                self.shell(command)

    def test_git_merge_base_is_no_merge_in_a_call_that_the_hook_cannot_read(self):
        self.start()
        sha = "a" * 40
        for command in (f"git merge-base --is-ancestor {sha} origin/master && echo yes; "
                        "for i in 762 787; do gh issue view $i --json state; done",
                        'B="$(git merge-base HEAD origin/master)"; gh pr view 5 --json headRefOid',
                        "for b in x y; do git -C ../w merge-base HEAD $b; done; gh pr checks 5"):
            with self.subTest(command=command):
                self.shell(command)

    def test_a_quoted_here_document_that_data_commands_read_is_data(self):
        self.start()
        brief = "Merge in a call of its own: gh pr merge <PR> --match-head-commit <head SHA>.\n"
        for command in (f"P=.scratch/824-x; mkdir -p $P && cat > $P/03_1_request.md <<'EOF'\n{brief}EOF",
                        f'cat <<"EOF" > "$P/request.md"\n{brief}EOF\n',
                        "cat >> notes.md <<'EOF'\n- Run `gh pr merge 5 --squash` or $(gh pm 5) later.\nEOF",
                        f"tee -a notes.md >/dev/null <<'EOF'\n- Wait with `{LISTEN}`, then merge.\nEOF",
                        "git commit -q -F - <<'EOF'\nSay why gh pr merge 5 waits.\n EOF\nEOF \nEOF\n",
                        "gh issue create --title T --body-file - <<'EOF'\nUse gh api -X PUT repos/o/r/pulls/5/merge."
                        "\nEOF",
                        "cat > a.md <<'A'; cat > b.md <<'B'\ngh pr merge 5\nA\ngh pm 5\nB\nwc -l a.md b.md"):
            with self.subTest(command=command):
                self.shell(command)

    def test_here_documents_and_merge_base_calls_that_may_merge_or_run_code_are_blocked(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        loop = "for i in 1; do git merge-base HEAD origin/master;"
        commands = {
            "here-document into python": "python3 - <<'EOF'\nimport os; os.system('gh pr merge 5 --squash')\nEOF",
            "here-document into sh -s": "sh -s <<'EOF'\ngh pm 5\nEOF",
            "file from a here-document runs": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nchmod +x m.sh && ./m.sh",
            "file from a here-document is sourced": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\n. ./m.sh",
            "here-document into xargs": "cat <<'EOF' | xargs gh pr\nmerge 5 --squash\nEOF",
            "here-document that gh api reads": "gh api -X PUT repos/o/r/pulls/5/merge --input - <<'EOF'\n{}\nEOF",
            "here-document that gh alias reads": "gh alias import - <<'EOF'\npm: pr merge\nEOF",
            "unquoted delimiter to a file": "cat > n.md <<EOF\n$(gh pr merge 5 --squash)\nEOF",
            "merge after a here-document": "cat > n.md <<'EOF'\nnote\nEOF\ngh pr merge 5 --squash",
            "pinned merge after a here-document": f"cat > n.md <<'EOF'\nnote\nEOF\ngh pr merge 5 --match-head-commit {head}",
            "here-document in a comment": "ls # cat <<'EOF'\ngh pr merge 5 --squash\nEOF",
            "here-document in a quoted string": "echo \"\ncat <<'EOF'\n\"; gh pr merge 5 --squash; echo \"\nEOF\n\"",
            "file from a here-document runs after exec": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\nexec sh m.sh",
            "here-document in a substitution of the target": "cat > \"$(sh m.sh)\" <<'EOF'\ngh pr merge 5\nEOF",
            "here-document in an expansion of the target": "cat > ${X:-$(sh m.sh)} <<'EOF'\ngh pm 5\nEOF",
            "merge-base beside a gh api merge": f"{loop} gh api -X PUT repos/o/r/pulls/5/${{_%-base}}; done",
            "merge-base beside a gh alias": f"{loop} gh alias set pm \"pr ${{_%-base}}\"; done",
            "merge-base in a word of env gh": f"{loop} env gh api -X PUT repos/o/r/pulls/5/${{_%-base}}; done",
            # The ways past the gate that the review of #824 found: the shell can run each body.
            "escaped space before a #": "echo a\\ #\"\n<<'EOF' a\\ #\"\ngh pr merge 5 --admin\nEOF\n",
            "continued line before a #": "echo a\\\n#\"\n<<'EOF' b\\\n#\"\ngh pr merge 5 --admin\nEOF\n",
            "here-document with a tab before its end line": "cat > n.md <<-'EOF'\nx\n\tEOF\ngh pr merge 5 --squash",
            "zsh NULLCMD runs a bare here-document": "NULLCMD=sh; <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "printf sets NULLCMD": "printf -v NULLCMD sh; <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "PATH before cat": "PATH=/tmp/x cat <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "gh codespace ssh reads a here-document": "gh codespace ssh -c X <<'EOF'\ngh pr merge 5 --admin\nEOF",
            "git hook from a here-document": "cat > .husky/pre-commit <<'EOF'\ngh pm 5\nEOF\ngit commit -qm x",
            "external diff runs a here-document": "cat > m.sh <<'EOF'\ngh pm 5\nEOF\ngit add m.sh && "
                                                  "GIT_EXTERNAL_DIFF=sh git diff --cached",
            "rg runs a here-document": "cat > m <<'EOF'\ngh pm 5\nEOF\nRIPGREP_CONFIG_PATH=rc rg -l . m",
            "curl with a gh token beside merge-base": ("git merge-base; curl -X PUT -H \"Authorization: Bearer "
                                                       "$(gh auth token)\" https://api.github.com/repos/o/r/pulls/1/"
                                                       "${_%-base}"),
            "built gh beside merge-base": "gh issue view 1; git merge-base; for i in 1; do ${G:-gh} pr ${_%-base} 5; "
                                          "done",
            "gh codespace ssh beside merge-base": f"{loop} gh codespace ssh -c X -- gh pr ${{_%-base}} 5; done",
        }
        for name, command in commands.items():
            with self.subTest(name=name):
                result = self.shell(command, code=2)
                self.assertIn("matt-automode hook: blocked", result.stderr)

    def test_a_call_that_may_merge_is_blocked_with_the_way_out(self):
        self.start()

        result = self.shell("node -e \"console.log('run gh pr merge later')\"", code=2)

        self.assertIn("matt-automode hook: blocked this call", result.stderr)
        self.assertIn("`git commit -F <file>`", result.stderr)
        status = self.status()
        self.assertIn("Blocked call at", status)
        self.assertNotIn("Merge check at", status)

    def test_two_runs_in_one_session_keep_their_own_checks(self):
        self.start()
        other = self.tmp / "other"
        self.git("worktree", "add", "-q", "-b", "other", str(other))
        other = other.resolve()
        self.run_script("init", "second", cwd=other)
        self.shell(f'python3 "{SCRIPT}" status', cwd=other)
        (other / "b.py").write_text("b = 1\n")
        self.git("add", "b.py", cwd=other)
        self.git("commit", "-q", "-m", "b", cwd=other)
        head = self.git("rev-parse", "HEAD", cwd=other)

        self.verify_started(cwd=other)
        self.merge(head, cwd=other)

        self.assertEqual((self.state().get("merge_checks", []), self.state().get("verify_runs", [])), ([], []))
        self.assertEqual(self.state(other)["merge_checks"][-1]["head"], head)
        self.assertEqual(len(self.state(other)["verify_runs"]), 1)

    def test_a_second_remote_needs_the_repository_of_origin(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.git("remote", "add", "upstream", "https://github.com/x/r.git")

        blocked = self.merge(head, code=2)
        self.shell(f"gh pr merge 5 --repo o/r --match-head-commit {head}")
        self.git("config", "remote.origin.gh-resolved", "base")
        self.merge(head)

        self.assertIn("a remote other than origin", blocked.stderr)

    def test_a_verify_skill_through_a_folder_link_counts(self):
        self.start()
        self.mode("enforce")
        self.git("checkout", "-q", "master")
        self.write("tools/verify/SKILL.md", "---\nname: verify\ndescription: Run it.\n---\nRun it.\n")
        (self.repo / ".claude" / "skills").mkdir(parents=True)
        (self.repo / ".claude" / "skills" / "verify").symlink_to("../../tools/verify")
        self.commit("link the verify skill", "tools/verify/SKILL.md", ".claude/skills/verify")
        self.publish()
        self.git("checkout", "-q", "feature")
        self.git("rebase", "-q", "master")
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")

        result = self.merge(head, code=2)

        self.assertIn("no verify run", result.stderr)

    # Inputs that the hook cannot read: it blocks the merge.

    def test_an_unreadable_session_record_blocks_a_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        (self.state_dir / SESSION).write_text("{")

        result = self.merge(head, code=2)
        self.shell("gh pr view 5")

        self.assertIn("cannot be read", result.stderr)

    def test_a_state_folder_that_cannot_be_listed_still_gets_the_check(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.addCleanup(self.state_dir.chmod, 0o700)

        self.state_dir.chmod(0o300)
        self.merge(head)
        self.state_dir.chmod(0o000)
        blocked = self.merge(head, code=os.geteuid() and 2)

        self.state_dir.chmod(0o700)
        self.assertEqual(self.checks()[-1]["head"], head)
        if os.geteuid():
            self.assertIn("cannot be read", blocked.stderr)

    def test_status_without_a_session_record_says_not_checked_also_without_a_default_branch(self):
        self.run_script("init", "demo")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")

        self.assertIn("Verify: not checked", self.status())

    def test_a_default_branch_that_the_hook_cannot_read_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")

        result = self.merge(head, code=2)

        self.assertIn("the hook cannot check this merge", result.stderr)
        self.assertEqual((self.checks()[-1]["decision"], self.checks()[-1]["gate"]), ("blocked", "error"))

    def test_an_error_of_the_hook_blocks_the_merge(self):
        self.start()
        self.write("a.py", "a = 2\n")
        head = self.commit("change", "a.py")
        (path,) = self.repo.glob(".scratch/*/automode.json")
        path.write_text("{")

        result = self.merge(head, code=2)

        self.assertIn("the hook cannot check this merge", result.stderr)


class GateTreeTests(unittest.TestCase):
    def test_a_ticket_that_github_reports_as_done_is_not_checked(self):
        sys.path.insert(0, str(SCRIPTS))
        import matt_automode

        with tempfile.TemporaryDirectory() as tree:
            state = {"tickets": [{"number": 5, "state": matt_automode.IMPLEMENTING, "worktree": tree}]}

            self.assertEqual(matt_automode.gate_tree(state, None), tree)
            self.assertEqual(matt_automode.gate_tree(state, {5: {"state": "closed", "merged": False}}),
                             os.getcwd())


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class AutomodeHookConfigTests(unittest.TestCase):
    def entries(self, path: Path) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for event, groups in json.loads(path.read_text())["hooks"].items():
            for group in groups:
                for hook in group["hooks"]:
                    if "matt_automode_hook.py" in hook["command"]:
                        found.setdefault(event, []).append(group.get("matcher", ""))
        return found

    def test_only_claude_code_runs_the_automode_hook(self):
        self.assertEqual(self.entries(PLUGIN / "hooks" / "hooks.json"),
                         {"PreToolUse": ["Bash|Monitor|mcp__t3-code__pull_request_merge"],
                          "PostToolUse": ["Skill"],
                          "UserPromptExpansion": ["^(verify|matt-automode|dev-skills:matt-automode)$"],
                          "SessionStart": ["compact|resume"]})
        self.assertNotIn("matt_automode_hook", (PLUGIN / "hooks" / "hooks.codex.json").read_text())
        self.assertNotIn("matt_automode_hook", (PLUGIN / "hooks.json").read_text())

    def test_the_configured_command_runs(self):
        groups = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["SessionStart"]
        command = groups[0]["hooks"][0]["command"]
        with tempfile.TemporaryDirectory() as state:
            result = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(
                {"session_id": "s", "hook_event_name": "SessionStart", "source": "compact", "cwd": state}),
                env=dict(os.environ, CLAUDE_PLUGIN_ROOT=str(PLUGIN), MATT_AUTOMODE_STATE_DIR=state),
                capture_output=True, text=True, timeout=60)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
