"""Shared code of the command-line checks for the lead state of t3_project_lead.py: the script module,
the constants and the fake gh of more than one test_lead_*.py file, and LeadStateTestCase, their base
test case.

Each check builds a temporary Git repository and runs the script in it, as a
project lead does. The checks read the script's output, exit status, and the
files of the lead folder: the life cycle and its refusals, UTC times, the
view, the due lines, what waits on the user, and finish. Issue #493 adds the
tasks that are ready to start: a task starts as soon as each task that it waits
for is verified, and does not wait for the rest of its batch. Issue #534 prints
the waiting list as Markdown bullets that keep the item numbers, and adds a
period only to text that does not end in ".", "?", or "!". Issue #544 binds
the lead state to its T3 thread (`T3CODE_THREAD_ID`), adds `takeover`, and
lists the lead states of the other worktrees, which the checks make with
`git worktree add`. Issue #545 tells a new lead to run `init` and the
discovery task, and names the `discover` step while no outcome is set.
Issue #555 makes the view of `start` compact, gives all paused tasks one due
line, and lets `done` and `task pause|resume|verified|settled` take several
arguments. Issue #556 records each worker's worktree, and issue #560 starts a
new batch for a work task once a PR of the highest batch merged. Issue #631
makes `task verified` refuse a running task with no recorded PR unless
`--no-pr` is given. Issue #633 settles the earlier task of a thread that
`task worker` takes, and adds `wait --settles`. Issue #660 puts the open PRs
of one package in one merge order (`task pr --package`, `task later`), issue
#668 tells the lead to pin each worker and to unpin it, and issue #669 takes
only the T3 link as a worker link and prints it as a Markdown link. Issue
#707 prints the report form as the second line of each `start`, gives the
count of paused tasks in `start`, and prints the hook check when no hook
stamp is in the lead folder.

Issue #568: most checks call the script's `main()` in this process, with the
check's environment and folder, because a new Python process for each of
about 530 commands made the module slow. So the script must read its
environment and folder when a command runs, not when it is imported.
`test_the_command_line_runs_as_a_process` runs the script as a process, as a
lead does.
"""

from __future__ import annotations

import contextlib
import datetime
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_t3 import fake_t3

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "t3_project_lead.py"
# The script imports planning_folder.py, its sibling (#599); a process has the script's folder on sys.path.
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))
_SPEC = importlib.util.spec_from_file_location("t3_project_lead_under_test", SCRIPT)
LEAD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(LEAD)
UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
WORKER = "t3-thread://v2/env/thread-{}"
# The line that follows each new waiting item, unless wait --capture printed the guidance.
CAPTURE = ("When your instructions ask for agent captures, add one for this item, as start --steps says in action "
           "8.")
BATCH_ONE_RECORD = "## Navigation retrospective for batch 1\n\n**Reviewed through:** 2026-12-11T11:59:50Z"
# A worker link of the length that delegate_task returns.
LONG_WORKER = ("t3-thread://v2/f5510675-bd90-4b1b-a292-49fb871e9295/thread:delegated-task:command%3Amcp%3A"
               "6d6f89aa-16cf-46c8-a5d9-5de9845182a1%3Adelegate-task%3A27100d68-0ec3-4d93-9dc0-f5434f84{:04d}")
# The T3 thread of the lead in each check, and another thread, such as a fork (#544).
OWNER = "thread-lead"
OTHER = "thread-fork"
# A fake gh that answers `issue view N --json number,title,state,url` from issues.json next to it, as gh 2.105.0
# does, and logs each call. It writes an answer that is a string as it is, as bytes, and fails when GH_REPO names
# another repository. It answers the lookup of start (#800), `issue list --label needs-triage --state open --json
# number,url --limit 1000`, with the "list" entry: a list, a string that it writes as it is, or {"error": <message>},
# which fails; without the entry, with []. It answers the lookup of ready-for-agent issues on an idle start from the
# "ready" entry in the same forms. It answers the PR lookup of start (#794), `pr list --head <branch> --state
# all --json number,state,mergedAt,mergeCommit --limit 100`, from the "prs" entry of the branch in the same forms.
# It answers the lookup of task merged (#1159), `pr view N --json number,state,mergeCommit`, from the "pr_view"
# entry of N: an answer, or {"error": <message>}, which fails.
FAKE_GH = """import json, os, sys
from pathlib import Path
folder = Path(__file__).resolve().parent
args = sys.argv[1:]
with open(folder / "calls.log", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
issues = json.loads((folder / "issues.json").read_text(encoding="utf-8"))
if os.environ.get("GH_REPO"):
    sys.exit("GH_REPO names another repository")
if args[:2] == ["api", "graphql"] and "blockedBy(" in args[-1]:
    number = next(arg.split("=")[1] for arg in args if arg.startswith("number="))
    answer = issues.get("blockers", {}).get(number, {})
    if "error" in answer:
        sys.exit(answer["error"])
    nodes = answer.get("nodes", [])
    native = {"nodes": nodes, "totalCount": answer.get("totalCount", len(nodes))}
    issue = {"body": answer.get("body", ""), "blockedBy": native}
    print(json.dumps({"data": {"repository": {"nameWithOwner": "o/r", "issue": issue}}}))
    sys.exit(0)
if args[:3] == ["api", "graphql", "-f"]:
    if args[-1] != issues.get("query"):
        sys.exit("Unexpected query")
    print(json.dumps({"data": issues["references"]}))
    sys.exit(0)
if args[:2] == ["issue", "view"] and args[3:] == ["--json", "number,title,state,url"] and args[2] in issues:
    answer = issues[args[2]]
    if isinstance(answer, str):
        sys.stdout.buffer.write(answer.encode("latin-1"))
    else:
        print(json.dumps(answer))
    sys.exit(0)
if args == ["issue", "list", "--label", "needs-triage", "--state", "open", "--json", "number,url", "--limit",
            "1000"]:
    answer = issues.get("list", [])
    if isinstance(answer, dict):
        sys.exit(answer["error"])
    print(answer if isinstance(answer, str) else json.dumps(answer))
    sys.exit(0)
if args == ["issue", "list", "--label", "ready-for-agent", "--state", "open", "--json", "number,title,url",
            "--limit", "1000"]:
    answer = issues.get("ready", [])
    if isinstance(answer, dict):
        sys.exit(answer["error"])
    print(answer if isinstance(answer, str) else json.dumps(answer))
    sys.exit(0)
if args[:3] == ["pr", "list", "--head"] and args[4:] == ["--state", "all", "--json",
                                                          "number,state,mergedAt,mergeCommit", "--limit", "100"]:
    answer = issues.get("prs", {}).get(args[3], [])
    if isinstance(answer, dict):
        sys.exit(answer["error"])
    print(answer if isinstance(answer, str) else json.dumps(answer))
    sys.exit(0)
views = issues.get("pr_view", {})
if args[:2] == ["pr", "view"] and args[3:] == ["--json", "number,state,mergeCommit"] and args[2] in views:
    answer = views[args[2]]
    if "error" in answer:
        sys.exit(answer["error"])
    print(json.dumps(answer))
    sys.exit(0)
if args[:3] == ["api", "--paginate", "--slurp"]:
    number = args[3].split("/")[-2]
    endpoints = {"repos/{owner}/{repo}/pulls/" + number + "/files?per_page=100": "files",
                 "repos/{owner}/{repo}/issues/" + number + "/comments?per_page=100": "comments"}
    if args[3] in endpoints:
        answer = issues.get(endpoints[args[3]], {}).get(number, [[]])
        if isinstance(answer, dict):
            sys.exit(answer["error"])
        print(json.dumps(answer))
        sys.exit(0)
number = args[2] if len(args) > 2 else ""
print(f"GraphQL: Could not resolve to an issue or pull request with the number of {number}. (repository.issue)",
      file=sys.stderr)
sys.exit(1)
"""
# The time of a task that task verified prints (#723), here for a task that ran for less than a minute.
NO_TIME = "Time: 0 min, 0 min of it waiting on the user."
# What the script says about a lead state in another worktree.
CONTINUE = ("Continue that lead in its own worktree. A lead can continue in three ways: change the provider "
            "of the lead thread; fork the lead thread; or start a thread with t3_thread_launch and "
            "workspaceStrategy existing_worktree with the worktree that the list names. In a fork or a new "
            "thread, run start, then takeover.")


def worker_args(name: str | int, worktree: str | None = None) -> tuple[str, str, str]:
    """Return a worker link and its worktree option for task start or task worker."""
    return WORKER.format(name), "--worktree", worktree if worktree is not None else f"/wt/{name}"


def words(text: str) -> str:
    """Return the text on one line, so that line wrapping does not change a match."""
    return " ".join(text.split())


def gh_issue(number: int, title: str, state: str = "OPEN", kind: str = "issues") -> dict:
    """Return what gh prints for issue `number`, or for a pull request with kind "pull", as FAKE_GH says (#725)."""
    return {"number": number, "title": title, "state": state, "url": f"https://github.com/o/r/{kind}/{number}"}


def full_access_t3(folder: Path) -> Path:
    """Write a t3 CLI that shows each thread as a full-access worker, so that no test reaches the user's T3 Code."""
    cli = folder / "full-access-t3"
    cli.write_text("""#!/bin/sh
for id; do :; done
printf '{"thread":{"threadId":"%s","runtimeMode":"full-access"}}' "$id"
""", encoding="utf-8")
    cli.chmod(0o755)
    return cli


@unittest.skipUnless(shutil.which("git"), "needs git")
class LeadStateTestCase(unittest.TestCase):
    """Run t3_project_lead.py in a temporary Git repository, as a project lead does."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "sub").mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.tmp), GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(self.tmp),
                        T3CODE_THREAD_ID=OWNER, T3_PROJECT_LEAD_STATE_DIR=str(self.tmp / "sessions"),
                        # dispatch and flag read the Codex usage of the T3 settings file: a T3 folder of the test
                        # has none, so no test starts codex app-server with a user's login (#694).
                        T3CODE_HOME=str(self.tmp / "t3"), T3CODE_CLI_PATH=str(full_access_t3(self.tmp)))
        subprocess.run(["git", "init", "-q"], cwd=self.repo, env=self.env, check=True)
        # start asks gh for the needs-triage issues (#800): no check reaches GitHub.
        self.fake_gh({})

    def run_lead(self, *args: str, cwd: Path | None = None, thread: str | None = OWNER,
                 path: str | None = None, process: bool = False,
                 session: str | None = None) -> subprocess.CompletedProcess[str]:
        """Run the script in the T3 thread `thread`; None runs it without T3CODE_THREAD_ID. `session` sets
        CODEX_SESSION_ID, as in a Codex shell command (#672); None runs it without, as in Claude Code. `path`
        replaces PATH. The script's `main()` runs in this process, with the environment and the folder
        of a process (#568); `process` runs the script as a process instead."""
        env = {key: value for key, value in self.env.items()
               if key not in ("T3CODE_THREAD_ID", "CODEX_SESSION_ID", "CODEX_THREAD_ID")}
        if thread is not None:
            env["T3CODE_THREAD_ID"] = thread
        if session is not None:
            env["CODEX_SESSION_ID"] = session
        if path is not None:
            env["PATH"] = path
        if process:
            return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd or self.repo,
                                  env=env, capture_output=True, text=True, check=False)
        stdout, stderr = io.StringIO(), io.StringIO()
        folder = os.getcwd()
        try:
            os.chdir(cwd or self.repo)
            # argparse names the program from sys.argv[0], and newer Pythons from the spec of __main__,
            # which is None when a script runs as a process.
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "argv", [str(SCRIPT)]), \
                    mock.patch.object(sys.modules["__main__"], "__spec__", None, create=True), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                try:
                    code = LEAD.main(list(args))
                except SystemExit as exit_:
                    # As a process: None exits 0, and another value that is not a number prints and exits 1.
                    code = 0 if exit_.code is None else exit_.code if isinstance(exit_.code, int) else 1
                    if not isinstance(exit_.code, (int, type(None))):
                        print(exit_.code, file=sys.stderr)
        finally:
            os.chdir(folder)
        return subprocess.CompletedProcess([str(SCRIPT), *args], code, stdout.getvalue(), stderr.getvalue())

    def ok(self, *args: str, cwd: Path | None = None, thread: str | None = OWNER, session: str | None = None) -> str:
        result = self.run_lead(*args, cwd=cwd, thread=thread, session=session)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout

    def refused(self, *args: str, reason: str, thread: str | None = OWNER) -> str:
        before = (self.state_text(), self.events())
        result = self.run_lead(*args, thread=thread)
        self.assertEqual(result.returncode, 1, f"{args}: {result.stdout}")
        self.assertIn(reason, words(result.stderr))
        self.assertEqual((self.state_text(), self.events()), before, "a refused command changed the state")
        return words(result.stderr)

    def worktree(self, name: str) -> Path:
        """Add a linked worktree of the repository, as T3 Code makes for a new thread."""
        if not subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=self.repo, env=self.env,
                              capture_output=True, check=False).stdout:
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                            "--allow-empty", "-m", "init"], cwd=self.repo, env=self.env, check=True)
        path = self.tmp / name
        subprocess.run(["git", "worktree", "add", "-q", "-b", name, str(path)], cwd=self.repo,
                       env=self.env, check=True)
        return path

    def thread_reply(self, thread: str, reply: dict) -> None:
        """Make the fake t3 CLI show `reply` for `thread`; it has no other thread."""
        data = self.tmp / "threads.json"
        self.env.update(T3CODE_CLI_PATH=str(fake_t3(self.tmp / "bin")), FAKE_T3_DATA=str(data),
                        FAKE_T3_LOG=str(self.tmp / "calls"))
        data.write_text(json.dumps({"threads": {thread: {"thread": reply}}}), encoding="utf-8")

    def folder(self) -> Path:
        (folder,) = (self.repo / ".scratch").glob("*-lead-*")
        return folder

    def state_text(self) -> str:
        return (self.folder() / "state.json").read_text(encoding="utf-8")

    def task(self, name: str) -> dict:
        state = json.loads(self.state_text())
        return next(task for task in state["tasks"] if task["name"] == name)

    def events(self) -> list[dict]:
        lines = (self.folder() / "events.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]

    def merged_task(self, name: str, pr: str, batch: str = "1", worktree: str | None = None) -> None:
        """Add a task and take it to verified through one merged PR; `worktree` is the path of its worker."""
        self.ok("task", "add", name, f"Title of {name}", "--batch", batch)
        self.ok("task", "start", name, *worker_args(name, worktree))
        self.ok("task", "pr", name, pr)
        self.ok("task", "merged", name, pr, "abcdef1")
        self.ok("task", "verified", name, "--result", "Passed.", "--decisions", "0")

    def publish_retro(self, number: int) -> None:
        self.fake_gh({"comments": {number: [[{"body": BATCH_ONE_RECORD}]]}})

    def fake_gh(self, issues: dict) -> Path:
        """Put FAKE_GH first on PATH with the issues that it shows, and return its log of calls (#725)."""
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        (folder / "issues.json").write_text(json.dumps({str(number): answer for number, answer in issues.items()}),
                                            encoding="utf-8")
        script = folder / "gh"
        script.write_text(f"#!{sys.executable}\n{FAKE_GH}", encoding="utf-8")
        script.chmod(0o755)
        self.env["PATH"] = f"{folder}{os.pathsep}{self.env['PATH']}"
        return folder / "calls.log"

    def age_start_trial(self, minutes: int) -> None:
        """Move the time of the new thread after a failed start back by `minutes`."""
        path = self.folder() / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        time = datetime.datetime.strptime(state["start_trial"]["time"], "%Y-%m-%dT%H:%M:%SZ")
        state["start_trial"]["time"] = (time - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        path.write_text(json.dumps(state), encoding="utf-8")
