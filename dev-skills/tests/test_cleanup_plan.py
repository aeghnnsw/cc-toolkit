"""Command-line checks for cleanup_plan.py, the plan that repo-cleanup acts on.

Cases 1-16 and 31 check the planning folders, in the main checkout and in
worktrees, and the worktrees that cleanup keeps. Cases 17-19 check the
worktrees that hold a lead state of t3-project-lead. Cases 20-25 check
branches with no commit of their own, and a worktree that contains another
worktree. Cases 26-30 and 48 check the worktrees that the tasks of a lead
state record, also after the close-out of their batch starts, and a lead
state that cannot be read. Cases 32-35 check the worktrees of T3 Code threads
that are not settled, read with the t3 CLI. Cases 36-41 check the session
logs of a worktree that `settled` tasks record, and the end of the 60-minute
window. Cases 42 and 43 check that planning_folder.py lists the planning
location and the lead folders for the plan. Cases 44-47 check the
branch.<name> config sections that `git branch -D` leaves when it cannot
write the config. Cases 49-56 check the dated planning folders that hold a
matt-automode run state (#792), and cases 57-61 check the planning folders
with an issue number that hold one (#846). Cases 62-71 check the FAST-FORWARD
line of a local Default Branch that is behind its remote branch, and the
repo-cleanup text that acts on it (#847). Cases 72-79 check the exact line
of each branch that the merged PRs decide, and that one read of the merged
PRs serves a plan of many branches; case 80 checks a read that reaches its
limit. The checks named R1-1 to R1-14
are the regression cases of the standalone cleanup design in issue #819,
with the --ended option. Of these, R1-7 is case 17, R1-8 is cases 19, 29,
30, and 43, R1-9 is cases 32-35, and R1-13 is tests/test_host_copies.py of
the repository root.

Each check builds a temporary repository with a bare origin, runs the script
with a fake gh (fake_gh.py), and reads the lines that it prints. No check runs
the real t3 CLI: the checks of T3 Code threads use a fake t3 (fake_t3.py), and
the other checks run with no t3 on PATH and no T3CODE_CLI_PATH. The real
live_worktrees.py runs, so most checks need lsof. Each class makes as few plan
runs as it can, because each run takes some seconds: one, or one for each mode.
No check touches another repository.
"""

from __future__ import annotations

import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_t3 import fake_t3  # noqa: E402
from sandbox_check import require_ps  # noqa: E402


def setUpModule():
    # In a sandbox that blocks ps, one error with the fix replaces a failure for each test.
    require_ps()


TESTS = Path(__file__).resolve().parent
PLUGIN_ROOT = TESTS.parent
SCRIPT = PLUGIN_ROOT / "scripts" / "cleanup_plan.py"
# The plugin-root form of each host copy (CONTRIBUTING.md, "Skills for more than one host").
HOSTS = {"skills": "${CLAUDE_PLUGIN_ROOT}", "codex-skills": "<plugin-root>",
         "antigravity-skills": "<plugin-root>"}
NEEDS_LSOF_AND_GIT = unittest.skipUnless(shutil.which("lsof") and shutil.which("git"),
                                         "needs lsof and git")
# PATH without the folders that hold a t3, so that no check runs the real t3 CLI.
PATH_WITHOUT_T3 = os.pathsep.join(
    folder for folder in os.environ.get("PATH", "").split(os.pathsep)
    if not os.access(os.path.join(folder, "t3"), os.X_OK))


def fake_gh(folder: Path) -> None:
    """Write a gh in the folder that runs fake_gh.py."""
    gh = folder / "gh"
    gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_gh.py"}" "$@"\n')
    gh.chmod(0o755)


class Repo:
    """A temporary repository: a bare origin, a main checkout on master, and a fake gh."""

    def __init__(self) -> None:
        # Resolved, so that the paths match the ones that git prints on macOS.
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.claude_dir = self.tmp / "claude-config"
        self.bin = self.tmp / "bin"
        for folder in (self.tmp / "home", self.claude_dir, self.tmp / "codex-home", self.bin):
            folder.mkdir()
        (self.tmp / "gitconfig").write_text("")
        fake_gh(self.bin)
        self.gh_data: dict = {"prs": {}, "issues": {}}
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID",
                                   "T3CODE_CLI_PATH")}
        self.env.update(
            HOME=str(self.tmp / "home"),
            CLAUDE_CONFIG_DIR=str(self.claude_dir),
            CODEX_HOME=str(self.tmp / "codex-home"),
            GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
            PATH=f"{self.bin}{os.pathsep}{PATH_WITHOUT_T3}",
            FAKE_GH_DATA=str(self.tmp / "gh.json"),
            FAKE_GH_LOG=str(self.tmp / "gh.log"),
            FAKE_T3_DATA=str(self.tmp / "t3.json"),
            FAKE_T3_LOG=str(self.tmp / "t3.log"),
        )
        self.t3_data: dict = {}
        self.path = self.tmp / "repo"
        self.git("init", "-q", "--bare", "-b", "master", str(self.tmp / "origin.git"), cwd=self.tmp)
        self.git("init", "-q", "-b", "master", str(self.path), cwd=self.tmp)
        (self.path / ".gitignore").write_text("/.scratch/\n/trees/\n")
        self.git("add", ".gitignore")
        self.git("commit", "-q", "-m", "init")
        self.git("remote", "add", "origin", str(self.tmp / "origin.git"))
        self.git("push", "-q", "-u", "origin", "master")
        self.git("remote", "set-head", "origin", "master")
        self.processes: list[subprocess.Popen] = []

    def cleanup(self) -> None:
        for proc in self.processes:
            proc.kill()
            proc.wait()
        shutil.rmtree(self.tmp, True)

    def git(self, *args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> str:
        result = subprocess.run(["git", *args], cwd=cwd or self.path, env=env or self.env,
                                capture_output=True, text=True, check=True)
        return result.stdout

    def tip(self, ref: str = "HEAD") -> str:
        return self.git("rev-parse", ref).strip()

    def commit(self, cwd: Path, name: str, env: dict[str, str] | None = None) -> None:
        (cwd / name).write_text(f"{name}\n")
        self.git("add", name, cwd=cwd, env=env)
        self.git("commit", "-q", "-m", name, cwd=cwd, env=env)

    def worktree(self, name: str, own_commit: bool = True, start: str = "master",
                 old: bool = False, parent: Path | None = None) -> Path:
        """Add <parent>/<name> on a new branch from start, and push the branch.

        The parent folder is trees/ when parent is None. An old branch has reflog entries of two
        hours ago, so the plan reads it as created 120 minutes ago.
        """
        path = (parent or self.path / "trees") / name
        env = dict(self.env, GIT_COMMITTER_DATE=f"{int(time.time()) - 7200} +0000") if old else None
        self.git("worktree", "add", "-q", "-b", name, str(path), start, env=env)
        if own_commit:
            self.commit(path, f"{name}.txt", env=env)
        self.git("push", "-q", "origin", name, env=env)
        return path

    def record_pr(self, branch: str, number: int, head: str, state: str = "MERGED") -> None:
        """Record a PR of the head branch; record the PRs of a branch oldest first, as GitHub creates them."""
        self.gh_data["prs"].setdefault(branch, []).insert(
            0, {"number": number, "headRefOid": head, "state": state})

    def squash_merge(self, branch: str, number: int, pr_head: str | None = None) -> None:
        """Squash-merge the branch into master; its PR has head branch pr_head or its name."""
        head = self.tip(branch)
        self.git("merge", "-q", "--squash", branch)
        self.git("commit", "-q", "-m", f"{branch} (#{number})")
        self.git("push", "-q", "origin", "master")
        self.record_pr(pr_head or branch, number, head)

    def merge_commit(self, branch: str, number: int) -> None:
        head = self.tip(branch)
        self.git("merge", "-q", "--no-ff", "-m", f"Merge #{number}", branch)
        self.git("push", "-q", "origin", "master")
        self.record_pr(branch, number, head)

    def folder(self, root: Path, name: str) -> Path:
        path = root / ".scratch" / name
        path.mkdir(parents=True)
        (path / "01_notes.md").write_text("notes\n")
        return path

    def session_log(self, worktree: Path, minutes_ago: int = 0) -> None:
        """Write a Claude Code session log with its working directory in the worktree, changed minutes ago."""
        log = self.claude_dir / "projects" / "-repo" / f"{worktree.name}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps({"type": "user", "cwd": str(worktree)}) + "\n")
        changed = time.time() - minutes_ago * 60
        os.utime(log, (changed, changed))

    def issue(self, number: int, state: str, reason: str = "") -> None:
        self.gh_data["issues"][str(number)] = {"number": number, "state": state,
                                               "stateReason": reason}

    def start(self, cwd: Path) -> None:
        self.processes.append(subprocess.Popen(["sleep", "60"], cwd=cwd, env=self.env))

    def run(self, *args: str, cwd: Path | None = None,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(self.gh_data))
        (self.tmp / "t3.json").write_text(json.dumps(self.t3_data))
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.path,
                              env=env or self.env, capture_output=True, text=True)

    def plan(self, *args: str, cwd: Path | None = None,
             env: dict[str, str] | None = None) -> dict[tuple[str, str], tuple[str, str]]:
        """Return {(kind, item): (action, reason)} from a plan run that must succeed.

        A second line of the same kind and item fails, because a dictionary would keep only one of them.
        """
        result = self.run(*args, cwd=cwd, env=env)
        if result.returncode != 0:
            raise AssertionError(f"cleanup_plan.py exited {result.returncode}: {result.stderr}")
        plan = {}
        for line in result.stdout.splitlines():
            action, kind, item, reason = line.split("\t")
            if (kind, item) in plan:
                raise AssertionError(f"two {kind} lines for {item}:\n{result.stdout}")
            plan[(kind, item)] = (action, reason)
        return plan

    def gh_calls(self) -> list[list[str]]:
        log = self.tmp / "gh.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def t3_calls(self) -> list[list[str]]:
        log = self.tmp / "t3.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def snapshot(self) -> tuple[str, str, str, list[str]]:
        """Return the worktrees, local and remote refs, origin refs, and files of the checkout."""
        files = []
        for folder, dirs, names in os.walk(self.path):
            dirs[:] = [name for name in dirs if name != ".git"]
            files += [os.path.relpath(os.path.join(folder, name), self.path)
                      for name in dirs + names]
        return (self.git("worktree", "list", "--porcelain"), self.git("for-each-ref"),
                self.git("for-each-ref", cwd=self.tmp / "origin.git"), sorted(files))


class PlanTestCase(unittest.TestCase):
    repo: Repo
    plan: dict[tuple[str, str], tuple[str, str]]

    @classmethod
    def make_repo(cls) -> Repo:
        repo = Repo()
        cls.addClassCleanup(repo.cleanup)
        return repo

    def line(self, kind: str, item: Path | str) -> tuple[str, str]:
        self.assertIn((kind, str(item)), self.plan, f"no {kind} line for {item}")
        return self.plan[(kind, str(item))]

    def assert_action(self, expected: str, kind: str, item: Path | str, *phrases: str) -> None:
        action, reason = self.line(kind, item)
        self.assertEqual(action, expected, reason)
        for phrase in phrases:
            self.assertIn(phrase, reason)

    def assert_kept(self, kind: str, item: Path | str, *phrases: str) -> None:
        self.assert_action("KEEP", kind, item, *phrases)

    def assert_removed(self, kind: str, item: Path | str, *phrases: str) -> None:
        self.assert_action("REMOVE", kind, item, *phrases)

    def assert_with_branches(self, expected: str, worktree: Path, *phrases: str) -> None:
        """Check the worktree, its local branch, and its remote branch of the same name."""
        for kind, item in (("worktree", worktree), ("branch", worktree.name),
                           ("remote-branch", f"origin/{worktree.name}")):
            self.assert_action(expected, kind, item, *phrases)

    def assert_kept_with_branches(self, worktree: Path, *phrases: str) -> None:
        self.assert_with_branches("KEEP", worktree, *phrases)

    def assert_removed_with_branches(self, worktree: Path, *phrases: str) -> None:
        self.assert_with_branches("REMOVE", worktree, *phrases)

    def issues_read(self) -> list[str]:
        return sorted(call[2] for call in self.repo.gh_calls() if call[:2] == ["issue", "view"])


@NEEDS_LSOF_AND_GIT
class PlanningFolderCases(PlanTestCase):
    """Cases 1-4: planning folders in the main checkout, where the session runs."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        for name in ("42-cache-layer", "43-old-idea", "44-auth", "20261105-cache-layer"):
            repo.folder(repo.path, name)
        (repo.path / ".scratch" / "notes.md").write_text("notes\n")
        repo.issue(42, "CLOSED", "COMPLETED")
        repo.issue(43, "CLOSED", "NOT_PLANNED")
        repo.issue(44, "OPEN")
        cls.plan = repo.plan()

    def folder(self, name: str) -> Path:
        return self.repo.path / ".scratch" / name

    def test_case_01_removes_the_folder_of_a_completed_issue(self):
        self.assertEqual(self.line("folder", self.folder("42-cache-layer")),
                         ("REMOVE", "issue #42 is closed as completed"))

    def test_case_02_keeps_the_folder_of_a_not_planned_issue(self):
        self.assertEqual(self.line("folder", self.folder("43-old-idea")),
                         ("KEEP", "issue #43 is closed as not planned"))

    def test_case_03_keeps_the_folder_of_an_open_issue(self):
        self.assertEqual(self.line("folder", self.folder("44-auth")), ("KEEP", "issue #44 is open"))

    def test_case_04_keeps_entries_with_no_issue_key_without_guessing_one(self):
        self.assert_kept("folder", self.folder("20261105-cache-layer"), "no issue key", "date")
        self.assert_kept("folder", self.folder("notes.md"), "no issue key")
        self.assertEqual(self.issues_read(), ["42", "43", "44"])

    def test_keeps_the_main_checkout_and_the_default_branch(self):
        self.assertEqual(self.line("worktree", self.repo.path), ("KEEP", "the main checkout"))
        self.assertEqual(self.line("branch", "master"), ("KEEP", "the Default Branch"))


@NEEDS_LSOF_AND_GIT
class TrackerFailureCase(PlanTestCase):
    """Case 5: gh fails with an authentication error."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        repo.folder(repo.path, "45-logging")
        cls.feat = repo.worktree("feat-l")
        repo.squash_merge("feat-l", 55)
        repo.gh_data["fail"] = "HTTP 401: Bad credentials (https://api.github.com/graphql)"
        cls.plan = repo.plan()

    def test_case_05_keeps_the_folder_and_reports_the_tracker_failure(self):
        self.assert_kept("folder", self.repo.path / ".scratch" / "45-logging",
                         "issue #45", "HTTP 401: Bad credentials")

    def test_keeps_a_worktree_whose_pr_state_cannot_be_read(self):
        self.assert_kept_with_branches(self.feat, "PR state cannot be read", "HTTP 401")
        self.assertEqual(self.line("branch", "feat-l"),
                         ("KEEP", "PR state cannot be read: HTTP 401: Bad credentials "
                                  "(https://api.github.com/graphql)"))


@NEEDS_LSOF_AND_GIT
class WorktreeCases(PlanTestCase):
    """Cases 6-9 and 11, R1-1, and R1-2: the worktrees that cleanup keeps; the session runs in the main checkout.

    No lead state and no t3 exist. feat-a has a session log of 10 minutes ago, and feat-o one of 90 minutes ago.
    The merged branch feat-s has two worktrees, and one of them has uncommitted changes.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        first = repo.tip()
        cls.feat_a = repo.worktree("feat-a")
        repo.squash_merge("feat-a", 50)
        cls.feat_c = repo.worktree("feat-c")
        repo.merge_commit("feat-c", 51)
        cls.dirty = repo.worktree("feat-dirty")
        repo.squash_merge("feat-dirty", 53)
        (cls.dirty / "wip.txt").write_text("unsaved work\n")
        # A merged branch with no worktree, and a pushed branch with work but no PR.
        repo.git("switch", "-q", "-c", "old-merged")
        repo.commit(repo.path, "old-merged.txt")
        repo.git("push", "-q", "origin", "old-merged")
        repo.git("switch", "-q", "master")
        repo.squash_merge("old-merged", 54)
        repo.git("switch", "-q", "-c", "unmerged")
        repo.commit(repo.path, "unmerged.txt")
        repo.git("push", "-q", "origin", "unmerged")
        repo.git("switch", "-q", "master")
        # Branches whose upstream has another name; the PR head is the upstream name.
        cls.renamed = repo.worktree("feat-u")
        repo.git("push", "-q", "-u", "origin", "feat-u:steven/feat-u", cwd=cls.renamed)
        repo.squash_merge("feat-u", 56, pr_head="steven/feat-u")
        (cls.renamed / "wip.txt").write_text("unsaved work\n")
        repo.git("switch", "-q", "-c", "old-renamed")
        repo.commit(repo.path, "old-renamed.txt")
        repo.git("push", "-q", "-u", "origin", "old-renamed:steven/old-renamed")
        repo.git("switch", "-q", "master")
        repo.squash_merge("old-renamed", 57, pr_head="steven/old-renamed")
        cls.feat_o = repo.worktree("feat-o")
        repo.squash_merge("feat-o", 58)
        # These start at the final tip of the Default Branch.
        cls.feat_b = repo.worktree("feat-b", own_commit=False)
        cls.fix_x = repo.worktree("fix-x", own_commit=False)
        repo.record_pr("fix-x", 30, first)
        cls.scratch = repo.path / "trees" / "scratch"
        repo.git("worktree", "add", "-q", "--detach", str(cls.scratch), "master")
        # Two worktrees on the merged branch feat-s. Git lists them in the order of its admin folders, which
        # depends on the file system, so the first one listed gets the uncommitted changes.
        repo.worktree("feat-s")
        repo.squash_merge("feat-s", 59)
        repo.git("worktree", "add", "-q", "-f", str(repo.path / "trees" / "feat-s-copy"), "feat-s")
        listed = [line[len("worktree "):] for line in repo.git("worktree", "list", "--porcelain").splitlines()
                  if line.startswith("worktree ") and "/trees/feat-s" in line]
        cls.shared_kept, cls.shared_removed = map(Path, listed)
        (cls.shared_kept / "wip.txt").write_text("unsaved work\n")
        repo.session_log(cls.feat_a, minutes_ago=10)
        cls.feat_a_logged = (repo.claude_dir / "projects" / "-repo" / "feat-a.jsonl").stat().st_mtime
        repo.session_log(cls.feat_o, minutes_ago=90)
        cls.before = repo.snapshot()
        cls.plan = repo.plan()
        cls.after = repo.snapshot()

    def test_case_06_keeps_a_worktree_with_a_live_session(self):
        self.assert_kept_with_branches(self.feat_a, "live session", "session log")

    def test_case_06_r1_01_the_reason_gives_the_end_of_the_window(self):
        self.assertRegex(self.line("worktree", self.feat_a)[1],
                         r"^live session: session log .*; its 60-minute window ends at "
                         r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        # The window ends 60 minutes after the session log changed, not at another time of the same format.
        end = self.line("worktree", self.feat_a)[1].rpartition(" ")[2]
        ends_at = datetime.datetime.strptime(end, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        self.assertAlmostEqual(ends_at.timestamp(), self.feat_a_logged + 60 * 60, delta=2)

    def test_keeps_a_branch_while_one_of_its_worktrees_is_kept(self):
        # A later worktree of the branch that the plan removes does not replace the KEEP of an earlier one.
        self.assert_kept("worktree", self.shared_kept, "uncommitted changes")
        self.assert_removed("worktree", self.shared_removed, "merged PR #59")
        for kind, item in (("branch", "feat-s"), ("remote-branch", "origin/feat-s")):
            self.assert_kept(kind, item, "uncommitted changes")

    def test_r1_02_a_session_log_of_90_minutes_ago_keeps_no_worktree(self):
        self.assert_removed_with_branches(self.feat_o, "merged PR #58")

    def test_case_07_keeps_a_new_branch_at_the_default_tip(self):
        self.assert_kept_with_branches(self.feat_b, "no commit of its own",
                                       "less than 60 minutes ago",
                                       "a later cleanup run removes it; do not wait for it")

    def test_case_08_removes_a_worktree_merged_with_a_merge_commit(self):
        self.assert_removed_with_branches(self.feat_c, "merged PR #51")

    def test_case_09_keeps_a_detached_worktree_in_the_default_branch(self):
        self.assert_kept("worktree", self.scratch, "detached HEAD", "no commit of its own")

    def test_case_11_keeps_a_reused_branch_name_whose_old_pr_has_another_head(self):
        self.assert_kept_with_branches(self.fix_x, "no commit of its own", "#30")

    def test_keeps_a_merged_worktree_with_uncommitted_changes(self):
        self.assert_kept_with_branches(self.dirty, "uncommitted changes")

    def test_removes_a_merged_branch_without_a_worktree(self):
        self.assert_removed("branch", "old-merged", "merged PR #54")
        self.assert_removed("remote-branch", "origin/old-merged", "merged PR #54")

    def test_keeps_the_upstream_of_a_kept_worktree_branch_with_another_name(self):
        self.assert_kept("worktree", self.renamed, "uncommitted changes")
        self.assert_kept("branch", "feat-u", "uncommitted changes")
        self.assert_kept("remote-branch", "origin/steven/feat-u", "its local branch feat-u is kept")

    def test_finds_the_merged_pr_of_a_branch_by_its_upstream_name(self):
        self.assert_removed("branch", "old-renamed", "merged PR #57")
        self.assert_removed("remote-branch", "origin/steven/old-renamed", "merged PR #57")

    def test_keeps_a_branch_with_work_and_no_merged_pr(self):
        self.assert_kept("branch", "unmerged", "not merged")
        self.assert_kept("remote-branch", "origin/unmerged", "not merged")

    def test_changes_nothing_and_runs_only_read_commands(self):
        self.assertEqual(self.before, self.after)
        for call in self.repo.gh_calls():
            with self.subTest(call=call):
                self.assertEqual(call[:2], ["pr", "list"])


@NEEDS_LSOF_AND_GIT
class ScriptFailureCase(PlanTestCase):
    """Case 10: live_worktrees.py fails, because lsof is not installed."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        repo.worktree("feat-d")
        repo.squash_merge("feat-d", 52)
        # Only git, ps, and the fake gh are on PATH.
        for tool in ("git", "ps"):
            (repo.bin / tool).symlink_to(shutil.which(tool))
        cls.result = repo.run(env=dict(repo.env, PATH=str(repo.bin)))

    def test_case_10_fails_without_a_plan_when_lsof_is_missing(self):
        self.assertEqual(self.result.returncode, 1)
        self.assertEqual(self.result.stdout, "")
        self.assertEqual(len(self.result.stderr.splitlines()), 1)
        self.assertIn("live_worktrees.py exited with status 1", self.result.stderr)
        self.assertIn("lsof is not installed", self.result.stderr)
        self.assertIn("Run the plan again outside the sandbox", self.result.stderr)


@NEEDS_LSOF_AND_GIT
class WorktreeFolderCases(PlanTestCase):
    """Cases 12-15: planning folders in worktrees; the session runs in trees/feat-e."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("feat-e", "feat-f", "feat-g", "feat-h"), start=60):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
        cls.feat_e, cls.feat_f, cls.feat_g, cls.feat_h = worktrees.values()
        cls.search = repo.folder(cls.feat_e, "46-search")
        cls.export = repo.folder(cls.feat_f, "47-export")
        cls.imports = repo.folder(cls.feat_g, "48-import")
        cls.retry = repo.folder(cls.feat_h, "49-retry")
        repo.issue(46, "CLOSED", "COMPLETED")
        repo.issue(47, "OPEN")
        repo.issue(48, "CLOSED", "COMPLETED")
        repo.issue(49, "CLOSED", "COMPLETED")
        repo.start(cls.feat_h)
        cls.plan = repo.plan(cwd=cls.feat_e)

    def test_case_12_removes_a_completed_folder_in_the_current_worktree(self):
        self.assert_removed("folder", self.search, "issue #46 is closed as completed")
        self.assert_kept_with_branches(self.feat_e, "current session", "merged PR #60")

    def test_case_13_keeps_a_merged_worktree_that_holds_an_open_issue_folder(self):
        self.assert_kept("folder", self.export, "issue #47 is open")
        self.assert_kept_with_branches(self.feat_f, str(self.export), "issue #47 is open")

    def test_case_14_removes_a_completed_folder_and_its_merged_worktree(self):
        self.assert_removed("folder", self.imports, "issue #48 is closed as completed")
        self.assert_removed_with_branches(self.feat_g, "merged PR #62")

    def test_case_15_leaves_the_folders_of_a_live_worktree_alone(self):
        self.assert_kept_with_branches(self.feat_h, "live session", "process")
        self.assertNotIn(("folder", str(self.retry)), self.plan)
        self.assertNotIn("49", self.issues_read())


@NEEDS_LSOF_AND_GIT
class DocumentedLocationCase(PlanTestCase):
    """Case 16: the repository documents its planning folders in the main checkout."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("feat-e", "feat-i", "feat-j"), start=64):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
        cls.feat_e, cls.feat_i, cls.feat_j = worktrees.values()
        cls.feat_k = repo.worktree("feat-k")
        repo.squash_merge("feat-k", 67)
        cls.metrics = repo.folder(cls.feat_i, "50-metrics")
        cls.done = repo.folder(cls.feat_i, "51-done")
        cls.other = repo.folder(cls.feat_j, "52-done")
        cls.current = repo.folder(cls.feat_e, "53-done")
        # Folder names sort as text: 12-done comes before 5-open.
        cls.early = repo.folder(cls.feat_k, "12-done")
        cls.late = repo.folder(cls.feat_k, "5-open")
        repo.issue(50, "OPEN")
        repo.issue(5, "OPEN")
        for number in (12, 51, 52, 53):
            repo.issue(number, "CLOSED", "COMPLETED")
        cls.plan = repo.plan("--main-only", cwd=cls.feat_e)

    def test_case_16_lists_outside_main_only_the_folders_that_a_worktree_removal_deletes(self):
        self.assert_kept("folder", self.metrics, "issue #50 is open")
        self.assert_kept_with_branches(self.feat_i, "holds the kept planning folder",
                                       str(self.metrics))
        self.assert_removed_with_branches(self.feat_j, "merged PR #66")
        self.assertEqual(self.line("folder", self.other), (
            "REMOVE", f"issue #52 is closed as completed; removing the worktree {self.feat_j} "
            "deletes it"))
        for folder in (self.done, self.current):
            with self.subTest(folder=folder.name):
                self.assertNotIn(("folder", str(folder)), self.plan)
        self.assertEqual(self.issues_read(), ["12", "5", "50", "51", "52"])

    def test_case_31_a_kept_folder_later_in_the_order_keeps_the_worktree_and_its_folders(self):
        self.assert_kept("folder", self.late, "issue #5 is open")
        self.assert_kept_with_branches(self.feat_k, "holds the kept planning folder",
                                       str(self.late))
        self.assertNotIn(("folder", str(self.early)), self.plan)


def lead_state(folder: Path, *tasks: dict) -> None:
    """Write a lead state with schema 1 and the tasks; the worktrees of a task are paths. A task is a work
    task of batch 1 unless it names another kind or batch."""
    (folder / "state.json").write_text(json.dumps({"schema": 1, "tasks": [
        {"kind": "work", "batch": 1, **task, "worktrees": [str(path) for path in task["worktrees"]]}
        for task in tasks]}))


@NEEDS_LSOF_AND_GIT
class LeadStateCases(PlanTestCase):
    """Cases 17, 18, 26-28, 48, R1-3, R1-5, and R1-6: merged worktrees and lead states, with and without --main-only.

    The lead state in the main checkout records task-a, task-b, and the branch
    of task-c. The lead state in lead-a records task-d, task-e of batch 2,
    whose close-out task runs, and task-f of batch 3, whose close-out task is
    planned. It records shared-g for a settled task and a running task, and
    shared-h for a settled task and a verified task of batch 2. task-b has a
    session log of 90 minutes ago.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("lead-a", "lead-b", "task-a", "task-b", "task-c", "task-d",
                                       "task-e", "task-f", "shared-g", "shared-h"), start=70):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
        (cls.lead_a, cls.lead_b, cls.task_a, cls.task_b, cls.task_c, cls.task_d, cls.task_e,
         cls.task_f, cls.shared_g, cls.shared_h) = worktrees.values()
        repo.session_log(cls.task_b, minutes_ago=90)
        cls.state = repo.folder(cls.lead_a, "20261122-lead-batch")
        lead_state(cls.state, {"name": "check-574", "state": "pr-open", "worktrees": [cls.task_d]},
                   {"name": "fix-639", "state": "verified", "batch": 2, "worktrees": [cls.task_e]},
                   {"name": "close-2", "state": "running", "kind": "closeout", "batch": 2,
                    "worktrees": []},
                   {"name": "fix-640", "state": "verified", "batch": 3, "worktrees": [cls.task_f]},
                   {"name": "close-3", "state": "planned", "kind": "closeout", "batch": 3,
                    "worktrees": []},
                   {"name": "fix-641", "state": "settled", "batch": 2, "worktrees": [cls.shared_g]},
                   {"name": "fix-642", "state": "running", "batch": 3, "worktrees": [cls.shared_g]},
                   {"name": "fix-643", "state": "settled", "batch": 2, "worktrees": [cls.shared_h]},
                   {"name": "fix-644", "state": "verified", "batch": 2, "worktrees": [cls.shared_h]})
        repo.folder(cls.lead_b, "20261122-lead-old")
        cls.main_state = repo.folder(repo.path, "20261124-lead-main")
        lead_state(cls.main_state,
                   {"name": "grill-571", "state": "verified", "worktrees": [cls.task_a]},
                   {"name": "fix-572", "state": "settled", "worktrees": [cls.task_b]},
                   # A task with a branch and no worktree path.
                   {"name": "fix-573", "state": "running", "branch": "task-c", "worktrees": []})
        cls.plans = {"default": repo.plan(), "--main-only": repo.plan("--main-only")}

    def test_case_17_keeps_a_merged_worktree_that_holds_a_lead_state_in_every_mode(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept_with_branches(self.lead_a, "holds a lead state", str(self.state))

    def test_case_18_a_lead_folder_without_state_json_keeps_no_worktree_by_this_rule(self):
        # The folder still has no issue key, so the planning folder rule keeps the worktree.
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept("worktree", self.lead_b, "holds the kept planning folder",
                                 "no issue key")
                self.assertNotIn("holds a lead state", self.line("worktree", self.lead_b)[1])

    def test_case_26_keeps_the_worktree_of_a_task_that_is_not_settled_in_every_mode(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept_with_branches(
                    self.task_a, f"task grill-571 of the lead state {self.main_state} is verified, "
                    "not settled")
                self.assert_kept_with_branches(
                    self.task_d, f"task check-574 of the lead state {self.state} is pr-open, "
                    "not settled")

    def test_case_27_r1_05_removes_the_worktree_of_a_settled_task_with_an_old_session_log(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_removed_with_branches(self.task_b, "merged PR #73")

    def test_case_28_a_task_matches_no_worktree_by_its_branch(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_removed_with_branches(self.task_c, "merged PR #74")

    def test_case_48_r1_03_a_started_close_out_keeps_the_worktrees_of_its_verified_tasks(self):
        # A task that is not settled keeps its worktree, also after its batch close-out starts: the worker of a
        # verified task can still wait on the user (#744).
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept_with_branches(
                    self.task_e, f"task fix-639 of the lead state {self.state} is verified, "
                    "not settled")
                self.assert_kept_with_branches(
                    self.task_f, f"task fix-640 of the lead state {self.state} is verified, "
                    "not settled")

    def test_r1_06_a_task_that_is_not_settled_keeps_a_path_that_it_shares_with_a_settled_task(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept_with_branches(
                    self.shared_g, f"task fix-642 of the lead state {self.state} is running, "
                    "not settled")
                self.assert_kept_with_branches(
                    self.shared_h, f"task fix-644 of the lead state {self.state} is verified, "
                    "not settled")


@NEEDS_LSOF_AND_GIT
class SettledTaskLogCases(PlanTestCase):
    """Cases 36-41 and R1-4: merged worktrees with a session log of 10 minutes ago.

    Session logs keep these worktrees for their window, also when only `settled` tasks record them. The lead
    state in the main checkout records done-a, done-b, and dirty-f for settled tasks, and gone-c for a task that
    was cancelled and then settled. It records shared-e for a settled task and for a cancelled task. No lead state
    records free-d. A process also runs in done-b, and dirty-f has uncommitted changes.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("done-a", "done-b", "gone-c", "free-d", "shared-e",
                                       "dirty-f"), start=120):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
            repo.session_log(worktrees[name], minutes_ago=10)
        (cls.done_a, cls.done_b, cls.gone_c, cls.free_d, cls.shared_e,
         cls.dirty_f) = worktrees.values()
        repo.start(cls.done_b)
        (cls.dirty_f / "wip.txt").write_text("unsaved work\n")
        cls.state = repo.folder(repo.path, "20261124-lead-main")
        lead_state(cls.state,
                   {"name": "fix-610", "state": "settled", "worktrees": [cls.done_a]},
                   {"name": "fix-611", "state": "settled", "worktrees": [cls.done_b]},
                   {"name": "drop-612", "state": "settled", "cancelled": True,
                    "worktrees": [cls.gone_c]},
                   {"name": "fix-613", "state": "settled", "worktrees": [cls.shared_e]},
                   {"name": "drop-614", "state": "settled", "cancelled": True,
                    "worktrees": [cls.shared_e]},
                   {"name": "fix-615", "state": "settled", "worktrees": [cls.dirty_f]})
        cls.plan = repo.plan()

    def test_case_36_r1_04_a_session_log_keeps_the_worktree_of_a_settled_task_for_its_window(self):
        self.assert_kept_with_branches(self.done_a, "live session: session log",
                                       "its 60-minute window ends at")
        self.assertNotIn("fix-610", self.line("worktree", self.done_a)[1])

    def test_case_37_a_process_still_keeps_the_worktree_of_a_settled_task(self):
        self.assert_kept_with_branches(self.done_b, "live session", "process", "session log")
        self.assertNotIn("window", self.line("worktree", self.done_b)[1])

    def test_case_38_a_session_log_keeps_the_worktree_of_a_cancelled_task(self):
        self.assert_kept_with_branches(self.gone_c, "live session: session log",
                                       "its 60-minute window ends at")

    def test_case_39_the_reason_gives_the_end_of_the_window(self):
        self.assert_kept_with_branches(self.free_d, "live session: session log")
        self.assertRegex(self.line("worktree", self.free_d)[1],
                         r"; its 60-minute window ends at \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_case_40_a_cancelled_task_that_records_the_worktree_keeps_its_session_log(self):
        self.assert_kept_with_branches(self.shared_e, "live session: session log",
                                       "its 60-minute window ends at")

    def test_case_41_r1_04_the_session_log_keeps_a_dirty_worktree_and_the_reason_names_no_task(self):
        self.assert_kept_with_branches(self.dirty_f, "live session: session log",
                                       "its 60-minute window ends at")
        self.assertNotIn("fix-615", self.line("worktree", self.dirty_f)[1])


@NEEDS_LSOF_AND_GIT
class IgnoredLogCases(PlanTestCase):
    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        (repo.path / ".git" / "info" / "exclude").write_text("*.log\nlogs/\nLogs/\n!public/logs/\n*.pyc\n.venv/\n")
        cls.settled = repo.worktree("settled")
        repo.squash_merge("settled", 140)
        (cls.settled / "logs").mkdir()
        (cls.settled / "logs" / "only.log").touch()
        repo.session_log(cls.settled)
        lead_state(repo.folder(repo.path, "20261220-lead-main"),
                   {"name": "fix", "state": "settled", "worktrees": [cls.settled]})
        cls.output = repo.worktree("output")
        repo.squash_merge("output", 144)
        (cls.output / "build").mkdir()
        (cls.output / "build" / "run.log").touch()
        cls.report = repo.worktree("report")
        repo.squash_merge("report", 141)
        folder = cls.report / "app" / "logs" / "run"
        folder.mkdir(parents=True)
        (folder / "stdout.txt").touch()
        cls.cache = repo.worktree("cache")
        repo.squash_merge("cache", 142)
        (cls.cache / "logs").mkdir()
        for folder in (cls.cache / ".venv", cls.cache / "public" / "logs"):
            folder.mkdir(parents=True)
            (folder / "cache.pyc").touch()
        cls.unreadable = repo.worktree("unreadable")
        repo.squash_merge("unreadable", 143)
        folder = cls.unreadable / "logs"
        folder.mkdir()
        (folder / "only.log").touch()
        folder.chmod(0)
        cls.addClassCleanup(folder.chmod, 0o755)
        cls.tracked = repo.worktree("tracked")
        folder = cls.tracked / "logs"
        folder.mkdir()
        (folder / ".gitkeep").touch()
        repo.git("add", "-f", "logs/.gitkeep", cwd=cls.tracked)
        repo.git("commit", "-qm", "Track placeholder", cwd=cls.tracked)
        repo.squash_merge("tracked", 145)
        (folder / "stdout.txt").touch()
        cls.nested = repo.worktree("nested")
        repo.squash_merge("nested", 146)
        nested = cls.nested / ".venv" / "nested"
        repo.git("init", "-q", str(nested))
        (nested / "only.log").touch()
        cls.mixed = repo.worktree("mixed")
        repo.squash_merge("mixed", 147)
        (cls.mixed / "app" / "Logs").mkdir(parents=True)
        (cls.mixed / "app" / "Logs" / "stderr.txt").touch()
        current = repo.worktree("here")
        cls.planning = [repo.folder(root, "148-run") for root in (repo.path, current)]
        repo.issue(148, "CLOSED", "COMPLETED")
        for folder in cls.planning:
            (folder / "only.log").touch()
        repo.env["GIT_LITERAL_PATHSPECS"] = "1"
        cls.plan = repo.plan("--ended", str(cls.settled), cwd=current)

    def test_ended_keeps_the_only_ignored_log_of_a_settled_task(self):
        self.assertEqual(self.line("worktree", self.settled), ("KEEP", "holds ignored log files"))
        self.assert_kept_with_branches(self.settled)

    def test_an_ignored_log_outside_logs_folders_keeps_its_worktree(self):
        self.assert_kept_with_branches(self.output, "holds ignored log files")

    def test_a_file_under_an_ignored_logs_folder_keeps_its_worktree(self):
        self.assert_kept_with_branches(self.report, "holds ignored log files")

    def test_tracked_siblings_and_case_do_not_hide_an_ignored_logs_folder(self):
        for path in (self.tracked, self.mixed):
            with self.subTest(path=path):
                self.assert_kept_with_branches(path, "holds ignored log files")

    def test_git_listing_only_an_ignored_directory_keeps_its_worktree(self):
        self.assert_kept_with_branches(self.nested, "cannot check for ignored log files")

    def test_ignored_logs_keep_completed_planning_folders_in_main_and_current_checkouts(self):
        for folder in self.planning:
            with self.subTest(folder=folder):
                self.assertEqual(self.line("folder", folder), ("KEEP", "holds ignored log files"))

    def test_an_empty_logs_folder_and_ignored_caches_keep_no_worktree(self):
        self.assert_removed_with_branches(self.cache, "merged PR #142")

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root reads every folder")
    def test_an_unreadable_ignored_folder_keeps_its_worktree(self):
        self.assert_kept_with_branches(self.unreadable, "cannot check for ignored log files")


@NEEDS_LSOF_AND_GIT
class EndedCases(PlanTestCase):
    """R1-10 to R1-12: the caller states with --ended that each session in a worktree has ended (#819).

    Each worktree has a session log of 10 minutes ago, and each but plain-b is named with --ended; ended-a through
    a symlink to its parent folder. A settled task records ended-a. locked-c has a Git lock, a process runs in
    proc-d, dirty-e has uncommitted changes, and unmerged-f has a commit of its own and no merged PR. A verified task
    of batch 2, whose close-out task runs, records verified-g, and an unsettled T3 Code thread owns thread-h. The
    session runs in here-i, which is named with --ended too, as are the main checkout, a folder that is not a
    worktree, and a path that does not exist. old-j has no session log and is named with --ended. Also named are
    plain-b through a folder that does not exist (plain-b/missing/..) and the main checkout a second time
    (<main checkout>/.). One plan runs. Then one run for each value with a tab or a line break.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        names = ("ended-a", "plain-b", "locked-c", "proc-d", "dirty-e", "unmerged-f", "verified-g", "thread-h",
                 "here-i")
        worktrees = {}
        for number, name in enumerate(names, start=130):
            worktrees[name] = repo.worktree(name)
            if name != "unmerged-f":
                repo.squash_merge(name, number)
            repo.session_log(worktrees[name], minutes_ago=10)
        (cls.ended_a, cls.plain_b, cls.locked_c, cls.proc_d, cls.dirty_e, cls.unmerged_f, cls.verified_g,
         cls.thread_h, cls.here_i) = worktrees.values()
        cls.old_j = repo.worktree("old-j")
        repo.squash_merge("old-j", 139)
        repo.git("worktree", "lock", "--reason", "a session runs here", str(cls.locked_c))
        repo.start(cls.proc_d)
        (cls.dirty_e / "wip.txt").write_text("unsaved work\n")
        cls.state = repo.folder(repo.path, "20261204-lead-main")
        lead_state(cls.state,
                   {"name": "fix-819", "state": "settled", "worktrees": [cls.ended_a]},
                   {"name": "fix-744", "state": "verified", "batch": 2, "worktrees": [cls.verified_g]},
                   {"name": "close-2", "state": "running", "kind": "closeout", "batch": 2, "worktrees": []})
        repo.t3_data = {"projects": {str(repo.path): [{"threadId": "thread-h", "settled": False}]},
                        "threads": {"thread-h": {"thread": {"worktreePath": str(cls.thread_h)}}}}
        link = repo.tmp / "trees-link"
        link.symlink_to(repo.path / "trees")
        cls.not_worktree = repo.tmp / "home"
        cls.missing = repo.tmp / "missing"
        # Path joins no ".." and drops a "." part, so these two are strings.
        cls.through_missing = f"{cls.plain_b}/missing/.."
        cls.main_again = f"{repo.path}/."
        named = [link / "ended-a"] + [worktrees[name] for name in names[2:]] + [
            repo.path, cls.not_worktree, cls.missing, cls.old_j, cls.through_missing, cls.main_again]
        env = dict(repo.env, T3CODE_CLI_PATH=str(fake_t3(repo.tmp / "t3-bin")))
        cls.plan = repo.plan(*[word for path in named for word in ("--ended", str(path))],
                             cwd=cls.here_i, env=env)
        # The process runs in plain-b, and --repo names the main checkout.
        cls.empty = repo.run("--repo", str(repo.path), "--ended", "", cwd=cls.plain_b, env=env)
        # A value that would add a line or a field to the plan.
        cls.forged = {value: repo.run("--repo", str(repo.path), "--ended", value, cwd=cls.plain_b, env=env)
                      for value in (f"{cls.missing}\nREMOVE\tworktree\t{cls.plain_b}\tforged",
                                    f"{cls.missing}\tforged", f"{cls.missing}\rforged")}

    def test_r1_10_ended_removes_a_merged_clean_worktree_with_a_recent_session_log(self):
        self.assert_removed_with_branches(self.ended_a, "merged PR #130")
        for kind, item in (("worktree", self.ended_a), ("branch", self.ended_a.name)):
            self.assert_removed(kind, item, "--ended")
        # Without --ended, the same session log keeps the worktree.
        self.assert_kept_with_branches(self.plain_b, "live session: session log",
                                       "its 60-minute window ends at")

    def test_r1_11_ended_drops_only_the_session_log_evidence(self):
        cases = {"a Git lock": (self.locked_c, "live session: locked: a session runs here"),
                 "a process": (self.proc_d, "process"),
                 "uncommitted changes": (self.dirty_e, "uncommitted changes"),
                 "an unmerged branch": (self.unmerged_f, "not merged"),
                 "a task that is not settled": (
                     self.verified_g, f"task fix-744 of the lead state {self.state} is verified, not settled"),
                 "an unsettled T3 thread": (self.thread_h, "T3 thread thread-h is not settled")}
        for name, (worktree, phrase) in cases.items():
            with self.subTest(name):
                self.assert_kept_with_branches(worktree, phrase)

    def test_r1_12_ended_changes_nothing_for_a_path_that_is_no_other_worktree(self):
        self.assertEqual(self.line("worktree", self.repo.path), ("KEEP", "the main checkout"))
        self.assert_kept_with_branches(self.here_i, "the current session runs here", "merged PR #138")
        self.assertNotIn("--ended", self.line("worktree", self.here_i)[1])
        cases = {self.repo.path: "it is the main checkout", self.here_i: "it is the current worktree",
                 self.not_worktree: "no worktree that Git lists has this path",
                 self.missing: "no folder has this path", self.through_missing: "no folder has this path"}
        for path, reason in cases.items():
            with self.subTest(path=str(path)):
                self.assertEqual(self.line("ended", path), ("KEEP", f"--ended changes nothing: {reason}"))
        self.assertEqual(sorted(item for kind, item in self.plan if kind == "ended"),
                         sorted(str(path) for path in cases))

    def test_r1_12_ended_matches_no_worktree_through_a_folder_that_does_not_exist(self):
        # The system finds no folder at plain-b/missing/.., so the path names no worktree.
        self.assert_kept_with_branches(self.plain_b, "live session: session log", "its 60-minute window ends at")
        self.assertEqual(self.line("ended", self.through_missing),
                         ("KEEP", "--ended changes nothing: no folder has this path"))

    def test_r1_12_ended_prints_one_line_for_each_folder(self):
        # The main checkout is named twice, as <main checkout> and as <main checkout>/.
        self.assertEqual([item for kind, item in self.plan
                          if kind == "ended" and os.path.realpath(item) == str(self.repo.path)],
                         [str(self.repo.path)])

    def test_r1_10_the_removal_names_ended_also_without_a_recent_session_log(self):
        # The REMOVE reason names --ended, but no session log, because old-j has none.
        self.assert_removed_with_branches(self.old_j, "merged PR #139")
        for kind, item in (("worktree", self.old_j), ("branch", self.old_j.name)):
            self.assert_removed(kind, item, "; --ended: each session in it has ended")
            self.assertNotIn("session logs", self.line(kind, item)[1])

    def test_ended_refuses_a_tab_or_a_line_break(self):
        # The plan prints the path as given in a line of tab-separated fields.
        for value, result in self.forged.items():
            with self.subTest(value=value):
                self.assertEqual((result.returncode, result.stdout), (2, ""), result.stderr)
                self.assertIn("--ended needs a path without a tab or a line break", result.stderr)

    def test_ended_refuses_an_empty_value(self):
        # An empty value names no path, but its real path is the process's folder, which can be a worktree
        # other than the checkout that --repo names. A plan with it could remove that worktree.
        self.assertEqual((self.empty.returncode, self.empty.stdout), (2, ""), self.empty.stderr)
        self.assertIn("--ended needs a path", self.empty.stderr)


@NEEDS_LSOF_AND_GIT
class GoneWorktreeCases(PlanTestCase):
    """T3 Code or the user deleted merged worktrees, and --ended still names them (#1193)."""

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        cls.removed, cls.deleted = repo.worktree("removed"), repo.worktree("deleted")
        for number, path in enumerate((cls.removed, cls.deleted), start=150):
            repo.squash_merge(path.name, number)
        repo.git("worktree", "remove", str(cls.removed))
        # Git still lists this worktree.
        shutil.rmtree(cls.deleted)
        cls.plan = repo.plan("--ended", str(cls.removed), "--ended", str(cls.deleted))

    def test_the_merged_branch_of_a_gone_worktree_gets_the_normal_cleanup(self):
        for kind, item in (("branch", "removed"), ("remote-branch", "origin/removed")):
            self.assert_removed(kind, item, "merged PR #150")
        self.assert_removed_with_branches(self.deleted, "merged PR #151")

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root reads every folder")
    def test_a_worktree_that_cannot_be_checked_is_not_gone(self):
        self.addCleanup(self.deleted.parent.chmod, 0o755)
        self.deleted.parent.chmod(0)
        self.assertEqual(self.repo.plan()[("branch", "deleted")][0], "KEEP")


@NEEDS_LSOF_AND_GIT
class CurrentWorktreePathCases(PlanTestCase):
    """The session runs in a merged worktree whose folder name ends in a space, and names it with --ended.

    The worktree has a session log of 10 minutes ago, and a folder with the same name without the space exists
    beside it. One plan runs.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        cls.here = repo.path / "trees" / "here-s "
        repo.git("worktree", "add", "-q", "-b", "here-s", str(cls.here), "master")
        repo.commit(cls.here, "here-s.txt")
        repo.git("push", "-q", "origin", "here-s")
        repo.squash_merge("here-s", 140)
        repo.session_log(cls.here, minutes_ago=10)
        (repo.path / "trees" / "here-s").mkdir()
        cls.plan = repo.plan("--ended", str(cls.here), cwd=cls.here)

    def test_keeps_the_current_worktree_whose_path_ends_in_a_space(self):
        # git rev-parse --show-toplevel ends its line with a line break, after the space of the path.
        self.assert_kept("worktree", self.here, "the current session runs here", "merged PR #140")
        self.assert_kept("branch", "here-s", "the current session runs here")
        self.assertEqual(self.line("ended", self.here),
                         ("KEEP", "--ended changes nothing: it is the current worktree"))


def escaped(text: str) -> str:
    """Return the text with each line break and tab as the plan prints it."""
    return (text.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
            .replace("\u2028", "\\u2028"))


@NEEDS_LSOF_AND_GIT
class NameWithTabOrLineBreakCases(PlanTestCase):
    """A path or name with a tab or a line break adds no line and no field to the plan (#831).

    The branch victim has a commit of its own and was created two hours ago. The branch
    w<U+2028>refs/heads/victim, at master and pushed, would give victim the tip of master in
    `git for-each-ref`, and so a REMOVE line. In the main checkout, the folder
    45-x<LF>REMOVE<TAB>branch<TAB>victim<TAB>forged would add a REMOVE line for it,
    46-y<TAB>forged would add a field, and 47-z<U+2028>forged would add a line for a
    reader that ends a line there. 48-café is a normal name. The issues of all four are
    closed as completed. The dated folder 20261204-x<LF>REMOVE<TAB>branch<TAB>victim<TAB>forged
    holds a finished matt-automode run (#792). The detached worktree wt<LF>branch refs/heads/victim would give
    the attribute "branch victim" in `git worktree list --porcelain`, and wt<CR>2 holds a
    carriage return. The config section branch.a<TAB>b would read as branch.a, the section
    of the branch a, and branch.c<CR>d holds a carriage return. One plan runs, and one with
    --config-sections.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        old = dict(repo.env, GIT_COMMITTER_DATE=f"{int(time.time()) - 7200} +0000")
        repo.git("switch", "-q", "-c", "victim", env=old)
        repo.commit(repo.path, "victim.txt", env=old)
        repo.git("switch", "-q", "master")
        cls.forging_branch = "w\u2028refs/heads/victim"
        repo.git("branch", cls.forging_branch, env=old)
        repo.git("push", "-q", "origin", cls.forging_branch)
        names = ("45-x\nREMOVE\tbranch\tvictim\tforged", "46-y\tforged", "47-z\u2028forged", "48-café")
        cls.folders = [repo.folder(repo.path, name) for name in names]
        cls.folders.insert(3, run_state(repo.folder(
            repo.path, "20261204-x\nREMOVE\tbranch\tvictim\tforged"), FINISHED))
        for number in (45, 46, 47, 48):
            repo.issue(number, "CLOSED", "COMPLETED")
        cls.worktree = repo.path / "trees" / "wt\nbranch refs/heads/victim"
        cls.carriage_return = repo.path / "trees" / "wt\r2"
        for path in (cls.worktree, cls.carriage_return):
            repo.git("worktree", "add", "-q", "--detach", str(path), "master")
        repo.git("branch", "a")
        repo.git("config", "branch.a.remote", "origin")
        repo.git("config", "branch.a\tb.remote", "origin")
        repo.git("config", "branch.c\rd.remote", "origin")
        cls.sections = repo.run("--config-sections")
        cls.result = repo.run()
        cls.lines = [tuple(line.split("\t")) for line in cls.result.stdout.splitlines()]
        # A forged line can have fewer or more fields than four.
        cls.plan = {line[1:3]: (line[0], line[3]) for line in cls.lines if len(line) >= 4}

    def test_each_line_has_four_fields(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertEqual(self.result.stdout.split("\n")[:-1], self.result.stdout.splitlines())
        self.assertEqual([line for line in self.lines if len(line) != 4], [], self.result.stdout)

    def test_a_folder_name_cannot_forge_a_line(self):
        self.assertNotIn(("REMOVE", "branch", "victim"), [line[:3] for line in self.lines])
        self.assert_kept("branch", "victim", "not merged")
        for folder in self.folders[:4]:
            with self.subTest(folder=escaped(folder.name)):
                self.assertEqual(self.line("folder", escaped(str(folder))),
                                 ("KEEP", "its path or name holds a tab or a line break, "
                                          "which a plan line cannot hold"))

    def test_a_branch_name_cannot_forge_the_tip_of_another_branch(self):
        self.assertNotIn(("REMOVE", "branch", "victim"), [line[:3] for line in self.lines])
        self.assert_kept("branch", "victim", "not merged", self.repo.tip("victim")[:7])
        for kind, item in (("branch", self.forging_branch),
                           ("remote-branch", f"origin/{self.forging_branch}")):
            with self.subTest(kind=kind):
                self.assertEqual(self.line(kind, escaped(item)),
                                 ("KEEP", "its path or name holds a tab or a line break, "
                                          "which a plan line cannot hold"))

    def test_a_worktree_path_cannot_forge_an_attribute(self):
        reason = "the worktree path holds a tab or a line break, which a plan line cannot hold"
        for worktree in (self.worktree, self.carriage_return):
            with self.subTest(worktree=escaped(worktree.name)):
                self.assertEqual(self.line("worktree", escaped(str(worktree))), ("KEEP", reason))
        self.assertNotIn(("worktree", str(self.worktree.parent / "wt")), self.plan)

    def test_a_config_section_with_a_tab_cannot_name_another_section(self):
        for result in (self.result, self.sections):
            with self.subTest(config_sections=result is self.sections):
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("KEEP\tconfig-section\tbranch.a\\tb\tits path or name holds a tab or a "
                              "line break, which a plan line cannot hold; the plan would remove it: "
                              "no local branch a\\tb\n", result.stdout)
                self.assertNotIn("branch.a\t", result.stdout)
                self.assertIn("KEEP\tconfig-section\tbranch.c\\rd\t", result.stdout)

    def test_a_normal_name_prints_as_before(self):
        self.assertEqual(self.line("folder", self.folders[4]),
                         ("REMOVE", "issue #48 is closed as completed"))


@NEEDS_LSOF_AND_GIT
class UnreadableLeadStateCases(PlanTestCase):
    """Cases 19, 29, and 30: a .scratch or a lead state that the plan cannot read.

    feat-m would be removed, and feat-n has uncommitted changes. One plan runs
    for each mode with the .scratch of lead-c that the plan cannot list, then
    one for each lead state in the main checkout that cannot be read: not
    JSON, another schema, and a settled task with no name or a null name that
    records feat-m.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("feat-m", "feat-n", "lead-c"), start=90):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
        cls.feat_m, cls.feat_n, cls.lead_c = worktrees.values()
        (cls.feat_n / "wip.txt").write_text("unsaved work\n")
        unreadable = cls.lead_c / ".scratch"
        unreadable.mkdir()
        unreadable.chmod(0)
        cls.addClassCleanup(unreadable.chmod, 0o755)
        cls.plans = {"default": repo.plan(), "--main-only": repo.plan("--main-only")}
        unreadable.chmod(0o755)
        cls.state = repo.folder(repo.path, "20261124-lead-main")
        task = {"kind": "work", "batch": 1, "state": "settled", "worktrees": [str(cls.feat_m)]}
        no_name = json.dumps({"schema": 1, "tasks": [task]})
        null_name = json.dumps({"schema": 1, "tasks": [dict(task, name=None)]})
        for name, text in (("invalid JSON", "{\n"), ("schema 2", '{"schema": 2, "tasks": []}\n'),
                           ("no name", no_name), ("null name", null_name)):
            (cls.state / "state.json").write_text(text)
            cls.plans[name] = repo.plan()

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root reads every folder")
    def test_case_19_keeps_every_worktree_when_a_scratch_cannot_be_read(self):
        for mode in ("default", "--main-only"):
            with self.subTest(mode=mode):
                self.plan = self.plans[mode]
                for worktree in (self.lead_c, self.feat_m):
                    self.assert_kept_with_branches(worktree, "cannot look for a lead state",
                                                   str(self.lead_c / ".scratch"))
                self.assert_kept_with_branches(self.feat_n, "uncommitted changes")

    def test_case_29_keeps_every_worktree_when_a_lead_state_is_not_json(self):
        self.plan = self.plans["invalid JSON"]
        for worktree in (self.feat_m, self.lead_c):
            self.assert_kept_with_branches(worktree, f"cannot read the lead state {self.state}",
                                           "JSONDecodeError")
        self.assert_kept_with_branches(self.feat_n, "uncommitted changes")

    def test_case_30_keeps_every_worktree_when_a_lead_state_has_another_schema(self):
        self.plan = self.plans["schema 2"]
        self.assert_kept_with_branches(self.feat_m, f"cannot read the lead state {self.state}",
                                       "unknown lead state schema")

    def test_keeps_every_worktree_when_a_task_of_a_lead_state_has_no_name(self):
        # A task with no name is a lead state that the plan cannot read, also when it is settled.
        self.plan = self.plans["no name"]
        self.assert_kept_with_branches(self.feat_m, f"cannot read the lead state {self.state}",
                                       "KeyError: 'name'")
        self.plan = self.plans["null name"]
        self.assert_kept_with_branches(self.feat_m, f"cannot read the lead state {self.state}",
                                       "TypeError: a task has the name None")


@NEEDS_LSOF_AND_GIT
class PlanningEntryCases(PlanTestCase):
    """Cases 42 and 43: planning_folder.py lists the entries of the planning location (#599).

    feat-p holds a file, not a folder, in its .scratch, and feat-r is a merged worktree with no
    planning folder. One plan runs; then the .scratch of feat-r becomes a file, and a second plan runs.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        cls.feat_p, cls.feat_r = repo.worktree("feat-p"), repo.worktree("feat-r")
        repo.squash_merge("feat-p", 96)
        repo.squash_merge("feat-r", 97)
        cls.notes = cls.feat_p / ".scratch" / "notes.md"
        cls.notes.parent.mkdir()
        cls.notes.write_text("notes\n")
        cls.plans = {"file in .scratch": repo.plan()}
        (cls.feat_r / ".scratch").write_text("not a folder\n")
        cls.plans[".scratch is a file"] = repo.plan()

    def test_case_42_a_file_in_the_planning_location_keeps_its_worktree(self):
        # The plan reads every entry, not only the folders that planning_folder.py --list prints.
        self.plan = self.plans["file in .scratch"]
        self.assert_kept("folder", self.notes, "no issue key")
        self.assert_kept_with_branches(self.feat_p, f"holds the kept planning folder {self.notes}")
        self.assert_removed_with_branches(self.feat_r, "merged PR #97")

    def test_case_43_a_scratch_that_is_a_file_keeps_every_worktree(self):
        # A .scratch that is a file cannot be listed, as in case 19.
        self.plan = self.plans[".scratch is a file"]
        for worktree in (self.feat_r, self.feat_p):
            self.assert_kept_with_branches(worktree, "cannot look for a lead state",
                                           str(self.feat_r / ".scratch"))


FINISHED = "2026-12-03T20:04:32Z"


def run_state(folder: Path, finished: object) -> Path:
    """Write the matt-automode run state of schema 1 with the finish time in the folder, and return the folder."""
    (folder / "automode.json").write_text(json.dumps({
        "schema": 1, "slug": folder.name[len("YYYYMMDD-"):], "created": "2026-12-03T18:00:00Z",
        "owner": None, "finished": finished, "phases": {}, "tickets": []}))
    return folder


@NEEDS_LSOF_AND_GIT
class RunStateFolderCases(PlanTestCase):
    """Cases 49-56: the matt-automode run state in a dated planning folder (#792).

    The session runs in the main checkout. Its dated folders hold a finished
    run, an open run, no run state, a run state that cannot be read, a
    finished value in another form, and a lead state with a finished run
    state. Its dated entries also include a file and a link to a folder with a
    finished run. The merged worktree dispatch holds a completed issue folder
    and a dated folder with a finished run, as in #792. The merged worktree
    open-run holds a dated folder with an open run.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        cls.dispatch, cls.open_tree = repo.worktree("dispatch"), repo.worktree("open-run")
        repo.squash_merge("dispatch", 768)
        repo.squash_merge("open-run", 769)
        cls.finished = run_state(repo.folder(repo.path, "20261201-finished-run"), FINISHED)
        cls.open_run = run_state(repo.folder(repo.path, "20261201-open-run"), None)
        cls.notes = repo.folder(repo.path, "20261201-notes")
        # A finished run state outside every planning location, for the links.
        elsewhere = run_state(repo.folder(repo.tmp, "20261201-elsewhere"), FINISHED)
        cls.unreadable = {"not JSON": repo.folder(repo.path, "20261201-broken-run"),
                          "a link": repo.folder(repo.path, "20261201-linked-state"),
                          "a folder": repo.folder(repo.path, "20261201-state-folder")}
        (cls.unreadable["not JSON"] / "automode.json").write_text('{"schema": 1, "finished": ')
        (cls.unreadable["a link"] / "automode.json").symlink_to(elsewhere / "automode.json")
        (cls.unreadable["a folder"] / "automode.json").mkdir()
        # Values that strptime takes, but matt_automode.py never writes, keep the folder too.
        cls.not_a_time = {
            value: run_state(repo.folder(repo.path, f"20261201-not-a-time-{index}"), value)
            for index, value in enumerate(("yesterday", "2026-12-03", 1764792272, True, "",
                                           "2026-12-03t20:04:32z", "2026-1-3T2:4:3Z",
                                           "\uff12\uff10\uff12\uff16-12-03T20:04:32Z"))}
        cls.dated_file = repo.path / ".scratch" / "20261201-notes.md"
        cls.dated_file.write_text("notes\n")
        cls.dated_link = repo.path / ".scratch" / "20261201-linked-run"
        cls.dated_link.symlink_to(elsewhere)
        # A run with a slug that starts with lead- reuses the dated folder of a lead with that slug.
        cls.lead = run_state(repo.folder(repo.path, "20261201-lead-batch"), FINISHED)
        lead_state(cls.lead)
        cls.issue_folder = repo.folder(cls.dispatch, "694-codex-usage-dispatch")
        repo.issue(694, "CLOSED", "COMPLETED")
        cls.dispatch_run = run_state(repo.folder(cls.dispatch, "20261203-codex-usage-dispatch"),
                                     FINISHED)
        cls.open_tree_run = run_state(repo.folder(cls.open_tree, "20261203-open-run"), None)
        cls.plan = repo.plan()

    def test_case_49_removes_a_dated_folder_whose_run_finished(self):
        self.assertEqual(self.line("folder", self.finished),
                         ("REMOVE", f"its matt-automode run finished at {FINISHED}"))

    def test_case_50_a_dated_folder_whose_run_finished_keeps_no_worktree(self):
        # #792: the issue folder exists, so the dated folder kept its name.
        self.assert_removed("folder", self.issue_folder, "issue #694 is closed as completed")
        self.assert_removed("folder", self.dispatch_run, f"run finished at {FINISHED}")
        self.assert_removed_with_branches(self.dispatch, "merged PR #768")

    def test_case_51_keeps_a_dated_folder_whose_run_is_not_finished(self):
        self.assertEqual(self.line("folder", self.open_run), (
            "KEEP", "no issue key: 20261201 is a date, and its matt-automode run is not finished"))
        self.assert_kept("folder", self.open_tree_run, "run is not finished")
        self.assert_kept_with_branches(self.open_tree, "holds the kept planning folder",
                                       str(self.open_tree_run), "run is not finished")

    def test_case_52_keeps_a_dated_folder_with_no_run_state(self):
        self.assertEqual(self.line("folder", self.notes), (
            "KEEP", "no issue key: 20261201 is a date, and it holds no matt-automode run state"))

    def test_case_53_keeps_a_dated_folder_whose_run_state_cannot_be_read(self):
        for kind, folder in self.unreadable.items():
            with self.subTest(automode_json=kind):
                self.assert_kept("folder", folder, "no issue key: 20261201 is a date",
                                 "its matt-automode run state cannot be read",
                                 str(folder / "automode.json"))

    def test_case_54_keeps_a_dated_folder_whose_finished_value_is_in_another_form(self):
        for value, folder in self.not_a_time.items():
            with self.subTest(finished=value):
                self.assert_kept("folder", folder, "no issue key: 20261201 is a date",
                                 "the finished value of its matt-automode run state is not a time "
                                 f"in the form %Y-%m-%dT%H:%M:%SZ: {json.dumps(value)}")

    def test_case_55_keeps_a_dated_folder_that_holds_a_lead_state_also_when_its_run_finished(self):
        self.assertEqual(self.line("folder", self.lead), (
            "KEEP", "no issue key: 20261201 is a date, and it holds a lead state"))

    def test_case_56_keeps_a_dated_entry_that_is_a_file_or_a_link(self):
        # A deletion through the link could delete the folder that it names.
        for entry in (self.dated_file, self.dated_link):
            with self.subTest(entry=entry.name):
                self.assertEqual(self.line("folder", entry), (
                    "KEEP", "no issue key: 20261201 is a date, and it is not a folder"))


@NEEDS_LSOF_AND_GIT
class IssueRunStateCases(PlanTestCase):
    """Cases 57-61: the matt-automode run state in a planning folder with an issue number (#846).

    A run names its folder with the issue number once the issue exists, so the
    folder of a merged run that has not finished belongs to an issue closed as
    completed. The session runs in the main checkout. Its folders of issues
    closed as completed hold an open run, a finished run, a run state that
    cannot be read, and a finished value in another form. Its folders of open
    issues hold an open run and a finished run. The merged worktree waiting
    holds the folder of an issue closed as completed with an open run. A folder
    with no run state is cases 1, 12, 14, and 50: the issue state decides it.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        cls.waiting = repo.worktree("waiting")
        repo.squash_merge("waiting", 770)
        cls.waiting_run = run_state(repo.folder(cls.waiting, "900-waiting"), None)
        cls.open_run = run_state(repo.folder(repo.path, "901-open-run"), None)
        cls.finished = run_state(repo.folder(repo.path, "902-finished-run"), FINISHED)
        elsewhere = run_state(repo.folder(repo.tmp, "20261201-elsewhere"), None)
        cls.unreadable = {"not JSON": repo.folder(repo.path, "903-broken-run"),
                          "a link": repo.folder(repo.path, "904-linked-state"),
                          "a folder": repo.folder(repo.path, "905-state-folder")}
        (cls.unreadable["not JSON"] / "automode.json").write_text('{"schema": 1, "finished": ')
        (cls.unreadable["a link"] / "automode.json").symlink_to(elsewhere / "automode.json")
        (cls.unreadable["a folder"] / "automode.json").mkdir()
        cls.not_a_time = {value: run_state(repo.folder(repo.path, f"{906 + index}-not-a-time"), value)
                          for index, value in enumerate(("yesterday", 1764792272, ""))}
        for number in (900, 901, 902, 903, 904, 905, 906, 907, 908):
            repo.issue(number, "CLOSED", "COMPLETED")
        cls.open_issue_run = run_state(repo.folder(repo.path, "910-open-issue-run"), None)
        cls.open_issue_finished = run_state(repo.folder(repo.path, "911-open-issue-finished"),
                                            FINISHED)
        repo.issue(910, "OPEN")
        repo.issue(911, "OPEN")
        cls.plan = repo.plan()

    def test_case_57_an_open_run_keeps_the_folder_of_a_completed_issue_and_a_finished_run_does_not(self):
        self.assertEqual(self.line("folder", self.open_run), (
            "KEEP", "the state of issue #901 does not decide it, because its matt-automode run is "
                    "not finished"))
        self.assertEqual(self.line("folder", self.finished),
                         ("REMOVE", "issue #902 is closed as completed"))

    def test_case_58_keeps_the_folder_of_a_completed_issue_whose_run_state_cannot_be_read(self):
        for kind, folder in self.unreadable.items():
            with self.subTest(automode_json=kind):
                self.assert_kept("folder", folder, "does not decide it, because its matt-automode "
                                 "run state cannot be read", str(folder / "automode.json"))

    def test_case_59_keeps_the_folder_of_a_completed_issue_whose_finished_value_is_in_another_form(self):
        for value, folder in self.not_a_time.items():
            with self.subTest(finished=value):
                self.assert_kept("folder", folder, "does not decide it, because the finished value "
                                 "of its matt-automode run state is not a time in the form "
                                 f"%Y-%m-%dT%H:%M:%SZ: {json.dumps(value)}")

    def test_case_60_a_completed_issue_folder_with_an_open_run_keeps_its_merged_worktree(self):
        self.assert_kept("folder", self.waiting_run, "issue #900", "run is not finished")
        self.assert_kept_with_branches(self.waiting, "holds the kept planning folder",
                                       str(self.waiting_run), "run is not finished")

    def test_case_61_the_run_state_is_read_before_the_issue_state(self):
        # A folder that its run keeps needs no issue state, so a tracker failure cannot hide the run.
        self.assert_kept("folder", self.open_issue_run, "issue #910 does not decide it",
                         "run is not finished")
        self.assertEqual(self.line("folder", self.open_issue_finished),
                         ("KEEP", "issue #911 is open"))
        self.assertNotIn("910", self.issues_read())
        self.assertIn("911", self.issues_read())


@NEEDS_LSOF_AND_GIT
class T3ThreadCases(PlanTestCase):
    """Cases 32-35: merged worktrees and the T3 Code threads that a fake t3 lists.

    An unsettled thread owns owned, through a symlink to its parent folder. A
    settled thread owns done, and no thread owns free. An unsettled thread
    without a worktree path owns no worktree. One plan runs for each case.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        worktrees = {}
        for number, name in enumerate(("owned", "done", "free"), start=110):
            worktrees[name] = repo.worktree(name)
            repo.squash_merge(name, number)
        cls.owned, cls.done, cls.free = worktrees.values()
        link = repo.tmp / "trees-link"
        link.symlink_to(repo.path / "trees")
        repo.t3_data = {
            "projects": {str(repo.path): [
                {"threadId": "thread-a", "settled": False, "status": "running"},
                {"threadId": "thread-b", "settled": True, "status": "completed"},
                {"threadId": "thread-c", "settled": False, "status": "waiting"}]},
            "threads": {"thread-a": {"thread": {"worktreePath": str(link / "owned")}},
                        "thread-b": {"thread": {"worktreePath": str(cls.done)}},
                        "thread-c": {"thread": {"worktreePath": None}}}}
        # T3CODE_CLI_PATH comes before PATH, whose t3 fails.
        wrong = repo.tmp / "t3-wrong"
        wrong.mkdir()
        (wrong / "t3").write_text("#!/bin/sh\necho wrong t3 >&2\nexit 3\n")
        (wrong / "t3").chmod(0o755)
        named = dict(repo.env, T3CODE_CLI_PATH=str(fake_t3(repo.tmp / "t3-named")),
                     PATH=f"{wrong}{os.pathsep}{repo.env['PATH']}")
        on_path = dict(repo.env, PATH=f"{fake_t3(repo.tmp / 't3-bin').parent}{os.pathsep}"
                                      f"{repo.env['PATH']}")
        cls.plans = {"threads": repo.plan(env=named)}
        cls.calls = repo.t3_calls()
        cls.plans["no CLI"] = repo.plan()
        cls.calls_without_cli = repo.t3_calls()[len(cls.calls):]
        repo.t3_data["projects"] = {}
        cls.plans["no project"] = repo.plan(env=on_path)
        repo.t3_data = {"fail": [1, "No running T3 Code server uses /home/.t3. "
                                    "Start T3 Code, then retry."]}
        cls.plans["no server"] = repo.plan(env=on_path)

    def test_case_32_keeps_the_merged_worktree_of_an_unsettled_thread(self):
        self.plan = self.plans["threads"]
        self.assert_kept_with_branches(self.owned, "T3 thread thread-a is not settled")
        self.assert_removed_with_branches(self.done, "merged PR #111")
        self.assert_removed_with_branches(self.free, "merged PR #112")
        self.assertEqual(self.calls, [
            ["thread", "list", "--json", "--project", str(self.repo.path)],
            ["thread", "show", "--json", "--messages", "1", "thread-a"],
            ["thread", "show", "--json", "--messages", "1", "thread-c"]])

    def test_case_33_without_a_t3_cli_the_other_rules_decide(self):
        self.plan = self.plans["no CLI"]
        self.assert_removed_with_branches(self.owned, "merged PR #110")
        self.assertEqual(self.calls_without_cli, [])

    def test_case_34_a_repository_that_is_no_t3_code_project_gives_no_evidence(self):
        self.plan = self.plans["no project"]
        self.assert_removed_with_branches(self.owned, "merged PR #110")

    def test_case_35_keeps_every_worktree_when_t3_fails(self):
        # The t3 CLI fails so while the T3 Code app is closed.
        self.plan = self.plans["no server"]
        for worktree in (self.owned, self.done, self.free):
            self.assert_kept_with_branches(
                worktree, "cannot read the T3 Code threads: t3 thread list exited with status 1: "
                "No running T3 Code server uses")


class T3FailureCases(unittest.TestCase):
    """Case 35 for each other failure of t3: no worktree, and the error.

    The checks call unsettled_thread_worktrees of cleanup_plan.py with a fake t3
    that T3CODE_CLI_PATH names.
    """

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
        cls.addClassCleanup(sys.path.remove, str(PLUGIN_ROOT / "scripts"))
        import cleanup_plan
        cls.module = cleanup_plan
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.t3 = fake_t3(cls.tmp / "bin")

    def threads(self, data: dict, cli: Path | None = None) -> tuple[dict[str, str], str | None]:
        (self.tmp / "t3.json").write_text(json.dumps(data))
        with mock.patch.dict(os.environ, T3CODE_CLI_PATH=str(cli or self.t3),
                             FAKE_T3_DATA=str(self.tmp / "t3.json"),
                             FAKE_T3_LOG=str(self.tmp / "t3.log")):
            return self.module.unsettled_thread_worktrees("/project")

    def test_case_35_each_failure_gives_the_error_and_no_worktree(self):
        row = {"threadId": "thread-a", "settled": False}
        listed = {"/project": [row]}
        cases = {
            "the launcher finds no app": (
                {"fail": [127, "T3 Code has moved or been removed. Open the app once to update "
                               "this command."]},
                "t3 thread list exited with status 127: T3 Code has moved or been removed"),
            "the list is no JSON": ({"projects": {"/project": "not JSON"}},
                                    "t3 thread list printed no JSON"),
            "a row has no threadId": ({"projects": {"/project": [{"settled": False}]}},
                                      "KeyError: 'threadId'"),
            "a row has no settled": ({"projects": {"/project": [{"threadId": "thread-a"}]}},
                                     "KeyError: 'settled'"),
            "settled is no boolean": ({"projects": {"/project": [dict(row, settled="no")]}},
                                      "TypeError: thread thread-a has settled 'no'"),
            "show fails": ({"projects": listed},
                           "t3 thread show exited with status 1: Thread thread-a is no longer"),
            "a thread has no worktreePath": (
                {"projects": listed, "threads": {"thread-a": {"thread": {}}}},
                "KeyError: 'worktreePath'"),
        }
        for name, (data, phrase) in cases.items():
            with self.subTest(name):
                kept, error = self.threads(data)
                self.assertEqual(kept, {})
                self.assertIn("cannot read the T3 Code threads: ", error)
                self.assertIn(phrase, error)

    def test_case_35_a_timeout_gives_the_error(self):
        with mock.patch.object(self.module, "T3_TIMEOUT", 0.5):
            kept, error = self.threads({"sleep": 5, "projects": {}})
        self.assertEqual((kept, error), ({}, "cannot read the T3 Code threads: "
                                             "t3 thread list timed out after 0.5 seconds"))

    def test_case_35_a_t3code_cli_path_that_cannot_run_gives_the_error(self):
        kept, error = self.threads({}, cli=self.tmp / "missing" / "t3")
        self.assertEqual(kept, {})
        self.assertIn("cannot read the T3 Code threads: t3 thread list cannot run: ", error)


@NEEDS_LSOF_AND_GIT
class MergedTipCases(PlanTestCase):
    """Cases 20-25: branches with no commit of their own, and a worktree in a worktree.

    The t3-* branches have no commit of their own. Their tip is the head of
    merged PR #80 of feat-p, which is not in the Default Branch, or the tip
    of the Default Branch. An old branch was created two hours ago.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        repo.worktree("feat-p")
        repo.squash_merge("feat-p", 80)
        cls.queued = repo.worktree("feat-q", old=True)
        repo.record_pr("feat-q", 81, repo.tip("feat-q"), state="OPEN")
        made = {}
        for name, start, old in (("t3-pr-old", "feat-p", True), ("t3-main-old", "master", True),
                                 ("t3-pr-new", "feat-p", False), ("t3-main-new", "master", False),
                                 ("t3-pr-live", "feat-p", True), ("t3-main-live", "master", True),
                                 ("t3-outer", "master", True)):
            made[name] = repo.worktree(name, own_commit=False, start=start, old=old)
        (cls.pr_old, cls.main_old, cls.pr_new, cls.main_new, cls.pr_live, cls.main_live,
         cls.outer) = made.values()
        cls.inner = repo.worktree("t3-inner", own_commit=False, old=True,
                                  parent=cls.outer / "trees")
        repo.start(cls.pr_live)
        repo.start(cls.main_live)
        cls.plans = {"default": repo.plan(), "--main-only": repo.plan("--main-only")}
        cls.plan = cls.plans["default"]

    def test_case_20_removes_an_old_branch_at_the_head_of_another_branchs_merged_pr(self):
        self.assert_removed_with_branches(self.pr_old, "no commit of its own",
                                          "head commit of merged PR #80")

    def test_case_21_removes_an_old_branch_at_a_default_branch_commit(self):
        self.assert_removed_with_branches(self.main_old, "no commit of its own",
                                          "in the Default Branch")

    def test_case_22_keeps_such_a_branch_created_less_than_60_minutes_ago(self):
        for worktree in (self.pr_new, self.main_new):
            with self.subTest(worktree=worktree.name):
                self.assert_kept_with_branches(worktree, "no commit of its own",
                                               "less than 60 minutes ago",
                                               "a later cleanup run removes it; do not wait for it")

    def test_case_23_keeps_such_a_branch_with_a_live_session(self):
        for worktree in (self.pr_live, self.main_live):
            with self.subTest(worktree=worktree.name):
                self.assert_kept_with_branches(worktree, "live session", "process")

    def test_case_24_keeps_a_worktree_that_contains_another_worktree_in_every_mode(self):
        for mode, plan in self.plans.items():
            with self.subTest(mode=mode):
                self.plan = plan
                self.assert_kept_with_branches(self.outer, "contains the worktree",
                                               str(self.inner))
                self.assert_removed_with_branches(self.inner, "in the Default Branch")

    def test_case_25_keeps_a_branch_whose_tip_is_the_head_of_an_open_pr(self):
        self.assert_kept_with_branches(self.queued, "not merged")


@NEEDS_LSOF_AND_GIT
class MergedPullRequestCases(PlanTestCase):
    """Cases 72-79: the exact line of each branch that the merged PRs decide, and one read of them for the plan.

    The branches have no worktree, and their reflog entries are of two hours ago. A branch with a commit of
    its own has a commit that the Default Branch lacks. The plan has more than 30 branches.
    """

    MANY = 30

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        old = dict(repo.env, GIT_COMMITTER_DATE=f"{int(time.time()) - 7200} +0000")

        def branch(name: str, start: str = "master", own_commit: bool = True) -> str:
            """Make the branch at start, or at a commit of its own on start; return its tip."""
            tip = repo.tip(start)
            if own_commit:
                tip = repo.git("commit-tree", f"{tip}^{{tree}}", "-p", tip, "-m", name, env=old).strip()
            repo.git("branch", name, tip, env=old)
            return tip

        first = repo.tip()
        repo.commit(repo.path, "second.txt")
        repo.git("push", "-q", "origin", "master")
        tips = cls.tips = {"first": first, "master": repo.tip()}
        tips["merged-head"] = branch("merged-head")
        repo.record_pr("merged-head", 101, tips["merged-head"])
        tips["reused"] = branch("reused")
        repo.record_pr("reused", 102, first)
        repo.record_pr("reused", 103, tips["master"])
        tips["at-default"] = branch("at-default", own_commit=False)
        repo.record_pr("at-default", 104, first)
        tips["at-other-head"] = branch("at-other-head", start="merged-head", own_commit=False)
        tips["open-head"] = branch("open-head")
        repo.record_pr("open-head", 105, tips["open-head"], state="OPEN")
        tips["no-pr"] = branch("no-pr")
        # A remote branch with no local branch.
        tips["remote-only"] = branch("remote-only")
        repo.git("push", "-q", "origin", "remote-only")
        repo.git("branch", "-q", "-D", "remote-only")
        repo.record_pr("remote-only", 106, tips["remote-only"])
        for number in range(cls.MANY):
            branch(f"many-{number:02}")
        cls.plan = repo.plan()

    def short(self, name: str) -> str:
        return self.tips[name][:7]

    def test_case_72_removes_a_branch_whose_merged_pr_has_its_tip_as_its_head(self):
        self.assertEqual(self.line("branch", "merged-head"),
                         ("REMOVE", f"merged PR #101 has the tip {self.short('merged-head')} as its head commit"))

    def test_case_73_keeps_a_branch_whose_merged_prs_have_other_heads_and_names_them_newest_first(self):
        self.assertEqual(self.line("branch", "reused"),
                         ("KEEP", f"not merged: no merged PR has the tip {self.short('reused')} as its head "
                                  f"commit; merged PR #103 has head {self.short('master')}; merged PR #102 "
                                  f"has head {self.short('first')}"))

    def test_case_74_removes_an_old_branch_in_the_default_branch_and_names_its_other_merged_prs(self):
        self.assertEqual(self.line("branch", "at-default"),
                         ("REMOVE", f"no commit of its own: the tip {self.short('master')} is in the Default "
                                    f"Branch; merged PR #104 has head {self.short('first')}"))

    def test_case_75_removes_an_old_branch_at_the_head_of_the_merged_pr_of_another_branch(self):
        self.assertEqual(self.line("branch", "at-other-head"),
                         ("REMOVE", f"no commit of its own: the tip {self.short('at-other-head')} is the head "
                                    "commit of merged PR #101"))

    def test_case_76_keeps_a_branch_whose_tip_is_the_head_of_an_open_pr_only(self):
        self.assertEqual(self.line("branch", "open-head"),
                         ("KEEP", f"not merged: no merged PR has the tip {self.short('open-head')} as its head "
                                  "commit"))

    def test_case_77_keeps_a_branch_with_a_commit_of_its_own_and_no_pr(self):
        self.assertEqual(self.line("branch", "no-pr"),
                         ("KEEP", f"not merged: no merged PR has the tip {self.short('no-pr')} as its head commit"))

    def test_case_78_removes_a_remote_branch_whose_merged_pr_has_its_tip_as_its_head(self):
        self.assertEqual(self.line("remote-branch", "origin/remote-only"),
                         ("REMOVE", f"merged PR #106 has the tip {self.short('remote-only')} as its head commit"))

    def test_case_79_one_read_of_the_merged_prs_serves_a_plan_of_many_branches(self):
        for number in range(self.MANY):
            self.assert_kept("branch", f"many-{number:02}", "not merged")
        calls = self.repo.gh_calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(calls[0][:2], ["pr", "list"])
        self.assertNotIn("--head", calls[0])


class MergedLimitCase(unittest.TestCase):
    """Case 80: a read of the merged PRs that returns as many PRs as its limit may miss some.

    The check calls Planner.branch of cleanup_plan.py with a fake gh on PATH and a limit of 2.
    """

    def branch(self, limit: int) -> tuple[str, str]:
        sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
        self.addCleanup(sys.path.remove, str(PLUGIN_ROOT / "scripts"))
        import cleanup_plan
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / "bin").mkdir()
        fake_gh(tmp / "bin")
        tip = "b" * 40
        (tmp / "gh.json").write_text(json.dumps({"prs": {"feat": [{"number": 2, "headRefOid": tip}],
                                                         "old": [{"number": 1, "headRefOid": "a" * 40}]}}))
        with mock.patch.dict(os.environ, PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}",
                             FAKE_GH_DATA=str(tmp / "gh.json"), FAKE_GH_LOG=str(tmp / "gh.log")), \
                mock.patch.object(cleanup_plan, "MERGED_LIMIT", limit):
            planner = cleanup_plan.Planner(str(tmp), "refs/heads/master", cleanup_plan.GitHub(str(tmp)))
            return planner.branch("feat", tip, "refs/heads/feat")

    def test_case_80_a_read_that_reaches_its_limit_keeps_the_branch(self):
        self.assertEqual(self.branch(limit=2),
                         ("KEEP", "PR state cannot be read: gh pr list read 2 merged PRs, its limit, so it "
                                  "may miss some"))

    def test_case_80_a_read_below_its_limit_decides_the_branch(self):
        self.assertEqual(self.branch(limit=3), ("REMOVE", f"merged PR #2 has the tip {'b' * 7} as its head commit"))


@NEEDS_LSOF_AND_GIT
class ConfigSectionCases(PlanTestCase):
    """Cases 44-47: branch.<name> config sections whose local branch does not exist (#643).

    While .git/config.lock exists, `git branch -D` cannot write the config, as
    in a sandbox that makes the config read-only. It deletes feat-gone, exits
    0, and leaves the section branch.feat-gone. feat-v1.2 has a section and no
    branch; feat-kept and master have a branch and a section.
    """

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        for name in ("feat-gone", "feat-kept"):
            repo.git("branch", "--track", name, "origin/master")
        repo.git("config", "branch.feat-v1.2.remote", "origin")
        repo.git("config", "branch.autoSetupMerge", "always")
        lock = repo.path / ".git" / "config.lock"
        lock.write_text("")
        cls.branch_delete = subprocess.run(["git", "branch", "-D", "feat-gone"], cwd=repo.path,
                                           env=repo.env, capture_output=True, text=True)
        lock.unlink()
        cls.sections = repo.run("--config-sections")
        cls.gh_calls_of_config_sections_run = repo.gh_calls()
        cls.plan = repo.plan()

    def config_lines(self) -> dict[str, tuple[str, str]]:
        return {item: line for (kind, item), line in self.plan.items() if kind == "config-section"}

    def test_case_44_lists_the_section_that_git_branch_d_leaves_on_a_locked_config(self):
        self.assertEqual(self.branch_delete.returncode, 0, self.branch_delete.stderr)
        self.assertIn("could not lock config file", self.branch_delete.stderr)
        self.assertEqual(self.line("config-section", "branch.feat-gone"),
                         ("REMOVE", "no local branch feat-gone"))

    def test_case_45_lists_no_section_of_an_existing_branch_and_no_branch_setting(self):
        self.assertEqual(sorted(self.config_lines()), ["branch.feat-gone", "branch.feat-v1.2"])

    def test_case_46_config_sections_prints_only_these_lines_and_calls_no_gh(self):
        self.assertEqual(self.sections.returncode, 0, self.sections.stderr)
        self.assertEqual(self.sections.stdout.splitlines(),
                         [f"{action}\tconfig-section\t{item}\t{reason}"
                          for item, (action, reason) in self.config_lines().items()])
        self.assertEqual(self.gh_calls_of_config_sections_run, [])

    def test_case_47_git_config_remove_section_removes_each_listed_section(self):
        for item in self.config_lines():
            self.repo.git("config", "--remove-section", item)
        result = self.repo.run("--config-sections")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertIn("origin", self.repo.git("config", "branch.feat-kept.remote"))


@NEEDS_LSOF_AND_GIT
class DefaultBranchCases(PlanTestCase):
    """Cases 62-67, 70, and 71: the local Default Branch against its remote branch origin/master (#847).

    Each case moves the local master of the main checkout, then runs the plan
    once. origin/master is 2 commits ahead of the first state. The checks run
    the two fast-forward commands of the repo-cleanup skill. The upstream of
    master is origin/trunk, an old remote branch that the plan would remove
    if master were not kept.
    """

    plans: dict[str, dict[tuple[str, str], tuple[str, str]]]

    @classmethod
    def setUpClass(cls):
        repo = cls.repo = cls.make_repo()
        for name in ("one.txt", "two.txt"):
            repo.commit(repo.path, name)
        repo.git("push", "-q", "origin", "master")
        repo.git("reset", "-q", "--hard", "HEAD~2")
        old = dict(repo.env, GIT_COMMITTER_DATE=f"{int(time.time()) - 7200} +0000")
        repo.git("push", "-q", "origin", "master:trunk", env=old)
        repo.git("branch", "-q", "--set-upstream-to=origin/trunk", "master")
        # An untracked file keeps nothing: the merge command of the skill refuses to overwrite one.
        (repo.path / "notes.txt").write_text("notes\n")
        cls.plans = {"behind": repo.plan()}
        gitignore = repo.path / ".gitignore"
        gitignore.write_text(gitignore.read_text() + "/build/\n")
        cls.plans["uncommitted"] = repo.plan()
        repo.git("checkout", "--", ".gitignore")
        repo.git("switch", "-q", "-c", "feat-side")
        cls.plans["no checkout"] = repo.plan()
        # The command of the skill for a FAST-FORWARD line of a branch that no worktree has checked out.
        repo.git("fetch", "-q", ".", "refs/remotes/origin/master:refs/heads/master")
        cls.fetched = (repo.tip("master"), repo.tip("origin/master"))
        repo.git("switch", "-q", "master")
        repo.git("reset", "-q", "--hard", "HEAD~2")
        # The command of the skill for a FAST-FORWARD line, in the checkout that its reason names.
        action, reason = cls.plans["behind"].get(("branch", "master"), ("", ""))
        cls.checkout = (reason.rpartition("; the checkout ")[2].removesuffix(" holds it")
                        if action == "FAST-FORWARD" else None)
        merge = ["git", "-C", str(cls.checkout), "merge", "-q", "--ff-only", "--no-overwrite-ignore",
                 "refs/remotes/origin/master"]
        # two.txt of origin/master is an ignored local file here: the merge must refuse to overwrite it.
        exclude = repo.path / ".git" / "info" / "exclude"
        exclude.write_text("/two.txt\n")
        ignored = repo.path / "two.txt"
        ignored.write_text("local data\n")
        cls.ignored_merge = (subprocess.run(merge, cwd=repo.path, env=repo.env, capture_output=True,
                                            text=True).returncode if cls.checkout else None)
        cls.ignored_text = ignored.read_text()
        ignored.unlink()
        exclude.write_text("")
        if cls.checkout:
            subprocess.run(merge, cwd=repo.path, env=repo.env, check=True)
        cls.plans["up to date"] = repo.plan()
        repo.git("reset", "-q", "--hard", "origin/master~1")
        repo.commit(repo.path, "own.txt")
        cls.plans["diverged"] = repo.plan()
        repo.git("reset", "-q", "--hard", "origin/master")
        repo.commit(repo.path, "own.txt")
        cls.plans["ahead"] = repo.plan()

    def default_line(self, state: str) -> tuple[str, str]:
        self.plan = self.plans[state]
        return self.line("branch", "master")

    def test_case_62_a_behind_default_branch_in_a_clean_checkout_gets_a_fast_forward_line(self):
        self.assertEqual(self.default_line("behind"), (
            "FAST-FORWARD", "the Default Branch is behind origin/master by 2 commits and has no commit "
                            f"of its own; the checkout {self.repo.path} holds it"))

    def test_case_64_keeps_a_behind_default_branch_whose_checkout_has_uncommitted_changes(self):
        self.assertEqual(self.default_line("uncommitted"), (
            "KEEP", "the Default Branch is behind origin/master by 2 commits and has no commit of "
                    f"its own, but the checkout {self.repo.path} that holds it has uncommitted changes"))

    def test_case_65_a_behind_default_branch_that_no_worktree_has_checked_out_gets_a_fast_forward_line(self):
        self.assertEqual(self.default_line("no checkout"), (
            "FAST-FORWARD", "the Default Branch is behind origin/master by 2 commits and has no commit "
                            "of its own; no worktree has it checked out"))
        master, upstream = self.fetched
        self.assertEqual(master, upstream, "the fetch command of the skill did not fast-forward master")

    def test_case_63_the_merge_command_in_the_checkout_of_the_reason_makes_the_line_as_before(self):
        self.assertEqual(self.checkout, str(self.repo.path), "the FAST-FORWARD line names no checkout")
        self.assertEqual(self.default_line("up to date"), ("KEEP", "the Default Branch"))

    def test_case_66_keeps_a_default_branch_with_a_commit_of_its_own_that_is_behind(self):
        self.assertEqual(self.default_line("diverged"), (
            "KEEP", "the Default Branch has 1 commit of its own that origin/master does not have, "
                    "and is behind origin/master by 1 commit"))

    def test_case_67_keeps_a_default_branch_with_a_commit_of_its_own_that_is_not_behind(self):
        self.assertEqual(self.default_line("ahead"), (
            "KEEP", "the Default Branch has 1 commit of its own that origin/master does not have"))

    def test_case_70_the_merge_command_refuses_to_overwrite_an_ignored_file(self):
        self.assertIsNotNone(self.ignored_merge, "the FAST-FORWARD line names no checkout")
        self.assertNotEqual(self.ignored_merge, 0)
        self.assertEqual(self.ignored_text, "local data\n")

    def test_case_71_a_fast_forward_line_keeps_the_remote_branch_of_the_upstream(self):
        self.plan = self.plans["behind"]
        self.assert_kept("remote-branch", "origin/trunk", "its local branch master is kept: "
                         "the Default Branch is behind origin/master by 2 commits")


@unittest.skipUnless(shutil.which("git"), "needs git")
class DefaultBranchFailureCases(unittest.TestCase):
    """Case 68: each check of the Default Branch that cannot decide keeps it (#847).

    The checks call default_branch_line and print_plan of cleanup_plan.py. The
    local master is 1 commit behind origin/master.
    """

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))
        cls.addClassCleanup(sys.path.remove, str(PLUGIN_ROOT / "scripts"))
        import cleanup_plan
        cls.module = cleanup_plan
        repo = cls.repo = Repo()
        cls.addClassCleanup(repo.cleanup)
        repo.commit(repo.path, "one.txt")
        repo.git("push", "-q", "origin", "master")
        repo.git("reset", "-q", "--hard", "HEAD~1")

    def line(self, *holders: str, name: str = "master",
             default_ref: str = "refs/remotes/origin/master") -> tuple[str, str]:
        return self.module.default_branch_line(str(self.repo.path), name, default_ref, "origin",
                                               list(holders))

    def test_case_68_keeps_it_when_the_checkout_path_holds_a_line_break(self):
        action, reason = self.line(f"{self.repo.tmp}/a\nb")
        self.assertEqual(action, "KEEP")
        self.assertIn("the path of the checkout that holds it holds a tab or a line break", reason)
        self.assertNotIn("\n", reason)

    def test_case_68_keeps_it_when_the_status_of_its_checkout_cannot_be_read(self):
        gone = self.repo.tmp / "gone"
        self.assertEqual(self.line(str(gone)), (
            "KEEP", "the Default Branch is behind origin/master by 1 commit and has no commit of its "
                    f"own, but the status of the checkout {gone} that holds it cannot be read: "
                    f"fatal: cannot change to '{gone}': No such file or directory"))

    def test_case_68_keeps_it_when_more_than_one_checkout_holds_it(self):
        other = self.repo.tmp / "other"
        self.assertEqual(self.line(str(self.repo.path), str(other)), (
            "KEEP", "the Default Branch is behind origin/master by 1 commit and has no commit of its "
                    f"own, but more than one checkout holds it: {self.repo.path}, {other}"))

    def test_case_68_keeps_it_when_the_commit_counts_cannot_be_read(self):
        self.assertEqual(self.line(name="main", default_ref="refs/remotes/origin/main"), (
            "KEEP", "the Default Branch; the commits that it and origin/main do not share cannot be "
                    "read: fatal: bad revision 'refs/heads/main...refs/remotes/origin/main'"))

    def test_keeps_it_as_before_without_a_remote_branch(self):
        self.assertEqual(self.line(default_ref="refs/heads/master"), ("KEEP", "the Default Branch"))

    def test_case_68_an_action_line_with_a_line_break_in_its_item_prints_as_keep(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.module.print_plan([("FAST-FORWARD", "branch", "ma\u2028ster", "behind")])
        action, kind, item, reason = out.getvalue().rstrip("\n").split("\t")
        self.assertEqual((action, kind, item), ("KEEP", "branch", "ma\\u2028ster"))
        self.assertIn("which a plan line cannot hold; the plan would fast-forward it: behind", reason)


@unittest.skipUnless(shutil.which("git"), "needs git")
class NoPlanCases(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.addCleanup(self.repo.cleanup)

    def test_fails_when_ps_cannot_start(self):
        # A private PATH prevents fallback to the system ps.
        (self.repo.bin / "git").symlink_to(shutil.which("git"))
        (self.repo.bin / "ps").touch()
        env = dict(self.repo.env, PATH=str(self.repo.bin))

        result = self.repo.run(env=env)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("cannot start ps", result.stderr)
        self.assertIn("Run the plan again outside the sandbox", result.stderr)
        self.assertEqual(result.stderr.count("outside the sandbox"), 1)

        self.repo.git("config", "branch.gone.remote", "origin")
        sections = self.repo.run("--config-sections", env=env)
        self.assertEqual(sections.returncode, 0, sections.stderr)
        self.assertEqual(sections.stdout, "REMOVE\tconfig-section\tbranch.gone\tno local branch gone\n")

    def test_reports_a_live_check_error_even_when_its_encoding_differs(self):
        lsof = self.repo.bin / "lsof"
        lsof.write_text("#!/bin/sh\nprintf 'lsof failed\\n\\303\\251 denied\\n' >&2\nexit 7\n")
        lsof.chmod(0o755)
        # The child reads UTF-8 from lsof but writes its diagnostic in Latin-1.
        env = dict(self.repo.env, PYTHONUTF8="1", PYTHONIOENCODING="latin-1")

        result = self.repo.run(env=env)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("lsof failed", result.stderr)
        self.assertIn("denied", result.stderr)
        self.assertIn("Run the plan again outside the sandbox", result.stderr)

    def test_fails_without_a_known_default_branch(self):
        self.repo.git("remote", "set-head", "origin", "-d")

        result = self.repo.run()

        self.assertEqual(result.returncode, 1)
        self.assertIn("cleanup_plan: cannot find the Default Branch", result.stderr)
        self.assertEqual(result.stdout, "")

    @unittest.skipUnless(shutil.which("lsof"), "needs lsof")
    def test_takes_the_default_branch_from_the_option_when_the_remote_names_none(self):
        self.repo.git("remote", "set-head", "origin", "-d")

        plan = self.repo.plan("--default-branch", "master")

        self.assertEqual(plan[("branch", "master")], ("KEEP", "the Default Branch"))

    def test_fails_outside_a_repository(self):
        result = self.repo.run("--repo", str(self.repo.tmp / "home"))

        self.assertEqual(result.returncode, 1)
        self.assertIn("cleanup_plan:", result.stderr)
        self.assertEqual(result.stdout, "")


class HostCopyTests(unittest.TestCase):
    """Every host copy runs the scripts (issue #459)."""

    def test_every_repo_cleanup_copy_runs_both_scripts(self):
        for folder, root in HOSTS.items():
            text = (PLUGIN_ROOT / folder / "repo-cleanup" / "SKILL.md").read_text(encoding="utf-8")
            for script in ("cleanup_plan.py", "open_closing_issues.py"):
                command = f'python3 "{root}/scripts/{script}"'
                with self.subTest(folder=folder, script=script):
                    self.assertTrue(command in text,
                                    f"{folder}/repo-cleanup does not run {command}")

    def test_every_repo_cleanup_copy_states_the_parent_lines(self):
        for folder in HOSTS:
            text = " ".join((PLUGIN_ROOT / folder / "repo-cleanup" / "SKILL.md").read_text(
                encoding="utf-8").split())
            with self.subTest(folder=folder):
                self.assertIn("After a closing issue, it prints the state of its parent issue, once for each "
                              "parent.", text)
                self.assertIn("It exits 1 when a closing issue or a parent is still open,", text)

    def skill_words(self, folder: str) -> str:
        return " ".join((PLUGIN_ROOT / folder / "repo-cleanup" / "SKILL.md").read_text(encoding="utf-8").split())

    def test_r1_01_no_copy_waits_for_the_window_or_runs_the_plan_again_for_it(self):
        # No run waits for a window end: a later run removes the worktree, and a standalone run reads no batch state.
        rule = ("When only session logs and Antigravity conversations keep a worktree, report the time when their "
                "window ends, and leave the worktree: a later run removes it. Do not wait, and do not ask the user to "
                "remove it.")
        for folder in HOSTS:
            text = self.skill_words(folder)
            with self.subTest(folder=folder):
                self.assertIn(rule, text)
                for line in ("Wait until the latest such time", "Do these steps once"):
                    self.assertNotIn(line, text)

    def test_every_repo_cleanup_copy_documents_ended_and_reads_no_batch_state(self):
        # repo-cleanup reads no batch state of t3-project-lead (#819, items 3 and 4).
        for folder in HOSTS:
            text = self.skill_words(folder)
            with self.subTest(folder=folder):
                self.assertIn("Add `--ended <path>` for each worktree", text)
                for line in ("accepted state", "removes the worktrees of its verified tasks",
                             "close-out task of its batch has started"):
                    self.assertNotIn(line, text)

    def test_case_69_every_repo_cleanup_copy_acts_on_the_fast_forward_line(self):
        # Cases 63 and 65 run these two commands (#847).
        for folder in HOSTS:
            text = self.skill_words(folder)
            with self.subTest(folder=folder):
                self.assertIn("Act only on its `REMOVE` lines and its `FAST-FORWARD` line", text)
                self.assertIn("run `git -C <checkout> merge --ff-only --no-overwrite-ignore "
                              "refs/remotes/<remote>/<name>`", text)
                self.assertIn("run `git fetch . refs/remotes/<remote>/<name>:refs/heads/<name>`", text)
                self.assertNotIn("Fast-forward a clean Default Branch when it is behind.", text)

    def test_the_matt_automode_rules_run_the_closure_check_in_phase_7(self):
        # The phase rules of matt-automode are one file for the three hosts (#773).
        text = (PLUGIN_ROOT / "references" / "matt-automode-rules.md").read_text(encoding="utf-8")
        self.assertIn("7. **Cleanup", text)
        phase = text.partition("7. **Cleanup")[2].partition("8. **Retro")[0]
        command = 'python3 "<plugin-root>/scripts/open_closing_issues.py"'
        self.assertTrue(command in phase, f"phase 7 of the matt-automode rules does not run {command}")


if __name__ == "__main__":
    unittest.main()
