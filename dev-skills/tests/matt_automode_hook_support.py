"""The base test case, constants, and check rollups that the checks of matt_automode_hook.py share.

Each check runs the hook as a process with a Claude Code payload on stdin, in a
temporary Git repository with an origin remote and refs/remotes/origin/HEAD,
and a run state that matt_automode.py made. The origin URL names GitHub, and a
Git URL rewrite sends it to a local bare repository. A fake gh (fake_gh.py)
answers the checks of each head as passed, unless a test sets them, so no
test reads GitHub.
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


def rollup(state: str, *nodes: dict) -> dict:
    """Return a commit object as GitHub gives it: its check rollup state and its checks."""
    return {"statusCheckRollup": {"state": state, "contexts": {"nodes": list(nodes)}}}


def check_run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def passed() -> dict:
    return rollup("SUCCESS", check_run("tests"), check_run("claude", conclusion="SKIPPED"))


@unittest.skipUnless(shutil.which("git"), "needs git")
class AutomodeHookCase(unittest.TestCase):
    """The temporary repository, the fake gh, and the helpers that the hook checks share. It has no test."""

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
