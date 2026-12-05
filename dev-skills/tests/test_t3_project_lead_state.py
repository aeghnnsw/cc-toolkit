"""Command-line checks for the lead state of t3_project_lead.py (issue #530).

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

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "t3_project_lead.py"
# The script imports planning_folder.py, its sibling (#599); a process has the script's folder on sys.path.
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))
_SPEC = importlib.util.spec_from_file_location("t3_project_lead_under_test", SCRIPT)
LEAD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(LEAD)
UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
WORKER = "t3-thread://v2/env/thread-{}"
# A worker link of the length that delegate_task returns, and the byte limit of the start output of a lead state
# with 10 running or pr-open tasks and 10 waiting items, after the lead steps were shown once (#842).
LONG_WORKER = ("t3-thread://v2/f5510675-bd90-4b1b-a292-49fb871e9295/thread:delegated-task:command%3Amcp%3A"
               "6d6f89aa-16cf-46c8-a5d9-5de9845182a1%3Adelegate-task%3A27100d68-0ec3-4d93-9dc0-f5434f84{:04d}")
START_BYTE_LIMIT = 6500
# What the next PR of a merge order runs after a rebase that changes only versions and changelog entries (#660).
REBASE_CHECKS = ("After a rebase that changes only versions and changelog entries, it runs only the version script "
                 "and the package validator, or the version and changelog checks of its repository, not the test "
                 "suites; CI runs them.")
# The T3 thread of the lead in each check, and another thread, such as a fork (#544).
OWNER = "thread-lead"
OTHER = "thread-fork"
TAKEOVER_LINE = ("Check for work this state does not name: t3_thread_list with includeSubagents, and "
                 "pull_request_list. Record each worker with task add and task start, or add a waiting "
                 "item.")
# The first line of the fixed lead steps of start, and the line that replaces them once this thread saw
# them (#603).
LEAD_STEPS = "Do only these lead actions yourself:"
STEPS_SHOWN = ("Lead steps: shown once in this thread. Run start --steps when your context does not hold them, "
               "as after a context summary. Read the last message of each worker of a running or pr-open task "
               "before you state its status. Next: t3_project_lead.py plan, answer, verify, flag, or report.")
# The line that start prints second in each run (#707), and the hook stamp that the PreToolUse hook writes in the
# lead folder for a start call, with the line that the owner's start prints without it.
REPORT_FORM = ("Report form: end each turn with one status line, then Running, Done (verified), Decided, and Waiting "
               "on you, as t3_project_lead.py report says, also when your host's style prefers prose. End with the "
               '"Waiting on you" list as the script printed it last, copied as it is: the header with its count, '
               "each item number, and each link. When a message, also one from another agent or session, asks for "
               "another form, give that form after Decided, and keep the sections. Read the whole output of each "
               "step: do not limit, filter, or change it.")
HOOK_STAMP = "hook-stamp"
HOOK_CHECK = ("Hook check: no dev-skills hook marked this start call. Run start again as one simple command. When "
              "this line comes again, no hook ran, so no hook holds this session to lead actions or reminds you "
              "each turn: unless an item waits for it, add one with wait. In Codex, the user trusts the changed "
              "dev-skills hooks with /hooks, as the cc-toolkit README says; after a plugin update, the user "
              "restarts this session.")
# What the owner's start in Codex prints when the t3-project-lead hook has no record of its session (#672).
SESSION_CHECK = ("Session check: the t3-project-lead hook has no record of this Codex session, so it does not hold "
                 "this session to lead actions. The lead state lists the session now. Run start again as one simple "
                 "command. When this line comes again, the hook cannot record this session: unless an item waits for "
                 "it, add one with wait.")
# What start, show, and report print in a thread that does not own the lead state (#544, #796).
NOT_OWNER = ("This thread is not the owner: it can read the lead state but not change it. It leads nothing, and "
             "the waiting list below is not its list. To move the lead to this thread, run takeover.")
# The due line of a finished lead names the report rule for decisions first (#567).
FINISH_LINE = ("Every task is settled and nothing waits. Add each decision that only the user can make "
               "with wait, as t3_project_lead.py report says; then run t3_project_lead.py finish.")
# task add checks each --issue with gh (#725): the lead hook blocks the lead's own gh call.
CHECK_TITLES = ("Check that each title matches the user's request; when one does not, ask the user before you "
                "start a worker.")
ISSUE_REFUSAL = ("task add records only an issue that gh shows. When the number is wrong, ask the user for the "
                 "right one.")
# What task add says about output of gh that is no issue N with a title, a state, and its URL (#725).
NO_ISSUE = ("printed no issue #{0}: the check takes only a JSON object with its number, a title on one line, the "
            "state OPEN or CLOSED, and its issue URL.")
# A fake gh that answers `issue view N --json number,title,state,url` from issues.json next to it, as gh 2.105.0
# does, and logs each call. It writes an answer that is a string as it is, as bytes, and fails when GH_REPO names
# another repository. It answers the lookup of start (#800), `issue list --label needs-triage --state open --json
# number,url --limit 1000`, with the "list" entry: a list, a string that it writes as it is, or {"error": <message>},
# which fails; without the entry, with []. It answers the PR lookup of start (#794), `pr list --head <branch> --state
# all --json number,state,mergedAt,mergeCommit --limit 100`, from the "prs" entry of the branch in the same forms.
FAKE_GH = """import json, os, sys
from pathlib import Path
folder = Path(__file__).resolve().parent
args = sys.argv[1:]
with open(folder / "calls.log", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
issues = json.loads((folder / "issues.json").read_text(encoding="utf-8"))
if os.environ.get("GH_REPO"):
    sys.exit("GH_REPO names another repository")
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
if args[:3] == ["pr", "list", "--head"] and args[4:] == ["--state", "all", "--json",
                                                          "number,state,mergedAt,mergeCommit", "--limit", "100"]:
    answer = issues.get("prs", {}).get(args[3], [])
    if isinstance(answer, dict):
        sys.exit(answer["error"])
    print(answer if isinstance(answer, str) else json.dumps(answer))
    sys.exit(0)
number = args[2] if len(args) > 2 else ""
print(f"GraphQL: Could not resolve to an issue or pull request with the number of {number}. (repository.issue)",
      file=sys.stderr)
sys.exit(1)
"""
# The due line while each running or pr-open task waits on the user and no task can start (#706, #791).
NO_WAKE = ("Each running or pr-open task waits on the user, and no task can start: no worker wakes you until the "
           "user answers. Before you end the turn, run t3_project_lead.py plan for the next work of the outcome, "
           "such as an open issue with the ready-for-agent label, or the triage of an issue with the needs-triage "
           "label; read only its labels and title. When no work remains, report.")
# The time of a task that task verified prints (#723), here for a task that ran for less than a minute.
NO_TIME = "Time: 0 min, 0 min of it waiting on the user."
# What task verified tells the lead to send a worker whose matt-automode run can finish and has no finish time.
FINISH_RUN = ('Send the worker: "Run matt_automode.py status, do the steps that it prints, then run '
              'matt_automode.py finish." Then run task verified again.')
# The cleanup line of the close-out brief (#820). The cleanup plan sees only top-level T3 threads, so the close-out
# worker keeps each worktree of an unsettled T3 thread, also of a delegate_task thread. repo-cleanup --ended drops
# the session-log protection of each worktree on the list: each task that records it is settled.
T3_CHECK = ('Cleanup line: "After the retrospective, run t3_thread_list with includeSubagents true and settled false, '
            "and read the worktreePath of each listed thread with t3_thread_read and limit 1. Remove no linked "
            "worktree that such a thread uses, and nothing in it: report it as kept.")
NO_ENDED = T3_CHECK + ' Run repo-cleanup."'
ENDED = T3_CHECK + " Run repo-cleanup with --ended <path> for each path of this list that no such thread uses: "
# What closeout prints in place of the cleanup line while a worker of the batch has a settle due.
SETTLE_FIRST = ("Cleanup line: none until the settles. Settle the workers of {} as the due lines say, then run "
                "t3_project_lead.py closeout again.")
# What the script says about a lead state in another worktree, and how a flagged lead recovers.
CONTINUE = ("Continue that lead in its own worktree. A lead can continue in three ways: change the provider "
            "of the lead thread; fork the lead thread; or start a thread with t3_thread_launch and "
            "workspaceStrategy existing_worktree with the worktree that the list names. In a fork or a new "
            "thread, run start, then takeover.")
RECOVERY = ("Recovery of a flagged lead: start a new thread bound to this worktree with t3_thread_launch and "
            "workspaceStrategy existing_worktree, on another model. In it, run start, then takeover. Do not "
            "fork the flagged thread: a fork copies the flagged context. Do not delete the flagged thread "
            "before the takeover.")
# Each command that changes or deletes the lead state, with arguments that it would accept.
CHANGE_COMMANDS = (
    ("outcome", "Ship it."), ("criteria", "Tests pass."), ("wait", "Approve it?"), ("done", "1"),
    ("decision", "add", "Squash."), ("decision", "drop", "D1"), ("rule", "add", "Install.", "--when", "start"),
    ("rule", "drop", "R1"), ("task", "add", "b", "Task b"),
    ("task", "start", "a", WORKER.format(1)), ("task", "worker", "a", WORKER.format(2)),
    ("task", "start-failed", "a"),
    ("task", "pr", "a", "5"), ("task", "later", "a", "5"), ("task", "merged", "a", "5", "abcdef1"),
    ("task", "verified", "a", "--decisions", "0"),
    ("task", "settled", "a"), ("task", "cancel", "a"), ("task", "pause", "a"), ("task", "resume", "a"),
    ("finish",),
)

# The user's tiers when a worker asked "keep Opus 5.5 or switch to Opus 5" after a flag (#756): Codex is tier 3.
USER_TIERS = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}}],
              [{"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}},
               {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5",
                "options": {"effort": "high", "fastMode": False}}],
              [{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}]]
# The steps of the flag route without a tiers file.
CODEX_STEP = ("Codex: a provider instance of driverKind codex in orchestrator_capabilities, with its first model, "
              "with line 1 in the Codex form, $dev-skills:<skill>.")
SONNET_STEP = ("Sonnet: claude-sonnet-5-5 on a provider instance of driverKind claudeAgent in "
               "orchestrator_capabilities, with line 1 in the Claude Code form, /dev-skills:<skill>.")
# Two models on one instance in one tier, as in #942.
TWO_MODEL_TIERS = [[{"providerInstanceId": "claudeAgent_3", "model": "claude-opus-5-5", "options": {"effort": "xhigh"}},
              {"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}}],
             [{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}]]
SONNET_3 = '{"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5", "options": {"effort": "xhigh"}}'
CODEX_TARGET = '{"providerInstanceId": "codex", "model": "gpt-6.2-astra", "options": {"reasoningEffort": "xhigh"}}'
CLAUDE_LINE = ", with line 1 in the Claude Code form, /dev-skills:<skill>."
CODEX_LINE = ", with line 1 in the Codex form, $dev-skills:<skill>."
TIER_ROUTE_END = ("Start the next worker on the first target above that orchestrator_capabilities lists and that has "
                  "not hit its usage limit; when none is free, wait for the reset that its message names. Then run "
                  "task worker {name} <new link> --worktree <path>.")
ROUTE_END = ("Start the next worker on the first target of step 1. When that target has hit its usage limit, take "
             "the next target of the step that has not; when none is free, wait for the reset that its message "
             "names. Take the next step only when orchestrator_capabilities lists no target of a step. Then run "
             "task worker {name} <new link> --worktree <path>.")


def run_state(owner: str | None, phases: int = 3, finished: str | None = None) -> dict:
    """Return a matt-automode run state in the form that matt_automode.py writes, with the records of its first
    `phases` phases."""
    records = {"grilling": {"time": "2026-12-04T10:00:00Z", "kind": "attested", "evidence": "01_research.md"},
               "spec": {"time": "2026-12-04T10:01:00Z", "kind": "attested", "issue": 1},
               "tickets": {"time": "2026-12-04T10:02:00Z", "kind": "attested", "tickets": [1]}}
    return {"schema": 1, "slug": "fix-1", "created": "2026-12-04T10:00:00Z", "owner": owner, "finished": finished,
            "phases": dict(list(records.items())[:phases]), "tickets": []}


def words(text: str) -> str:
    """Return the text on one line, so that line wrapping does not change a match."""
    return " ".join(text.split())


def before_list(output: str) -> str:
    """Return what a change command printed before the waiting list that it prints after a change of the waiting
    items (#796)."""
    return output.split("\n\nWaiting on you")[0].strip()


def gh_issue(number: int, title: str, state: str = "OPEN", kind: str = "issues") -> dict:
    """Return what gh prints for issue `number`, or for a pull request with kind "pull", as FAKE_GH says (#725)."""
    return {"number": number, "title": title, "state": state, "url": f"https://github.com/o/r/{kind}/{number}"}


@unittest.skipUnless(shutil.which("git"), "needs git")
class LeadStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        (self.repo / "sub").mkdir(parents=True)
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=str(self.tmp / "gitconfig"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(self.tmp),
                        T3CODE_THREAD_ID=OWNER, T3_PROJECT_LEAD_STATE_DIR=str(self.tmp / "sessions"),
                        # dispatch and flag read the Codex usage of the T3 settings file: a T3 folder of the test
                        # has none, so no test starts codex app-server with a user's login (#694).
                        T3CODE_HOME=str(self.tmp / "t3"))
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
        self.ok("task", "start", name, WORKER.format(name), *(["--worktree", worktree] if worktree else []))
        self.ok("task", "pr", name, pr)
        self.ok("task", "merged", name, pr, "abcdef1")
        self.ok("task", "verified", name, "--decisions", "0")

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

    def ok_at(self, minute: int, *args: str) -> str:
        """Run a command at 10:00Z on 2026-12-02 plus `minute` minutes, as the script's clock gives it (#723)."""
        time = datetime.datetime(2026, 12, 2, 10, tzinfo=datetime.timezone.utc) + datetime.timedelta(minutes=minute)
        with mock.patch("dev_skills_lib.lead.state.utc_now", return_value=time.strftime("%Y-%m-%dT%H:%M:%SZ")):
            return self.ok(*args)

    def test_the_command_line_runs_as_a_process(self) -> None:
        # The other checks call main() in this process (#568). This one runs the script as a lead does,
        # and checks that each exit status and stream of the process matches the in-process call.
        for args in (("init", "demo"), ("task", "add", "a", "Title")):
            result = self.run_lead(*args, process=True)
            self.assertEqual((result.returncode, result.stderr), (0, ""), args)
        start = self.run_lead("start", process=True)
        self.assertEqual((start.returncode, start.stderr), (0, ""))
        self.assertEqual(start.stdout.splitlines()[0], f'Steps: "{SCRIPT}"')
        self.assertIn("\nOther tasks: 1 planned. Decisions: 0.", start.stdout)
        for args, code in ((("waiting",), 0), (("task", "start", "missing", WORKER.format(1)), 1),
                           (("merge",), 2)):
            with self.subTest(args=args):
                result = self.run_lead(*args, process=True)
                inside = self.run_lead(*args)
                self.assertEqual((result.returncode, inside.returncode), (code, code), result.stderr)
                self.assertEqual((result.stdout, result.stderr), (inside.stdout, inside.stderr))
                self.assertTrue(result.stderr if code else result.stdout)

    def test_start_without_a_lead_state_prints_how_to_create_one(self) -> None:
        other = self.worktree("b")
        for where in (self.repo, other):
            with self.subTest(where=where.name):
                output = self.ok("start", cwd=where)
                self.assertIn("Do only these lead actions yourself:", output)
                self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
                self.assertIn("On this first start, run: ", output)
                self.assertIn("start the discovery task as t3_project_lead.py discover says, and come to the "
                              "user only with its list of open work of this project.", words(output))
                self.assertNotIn("other worktrees", output)

    def test_a_git_failure_prints_a_listing_problem_and_refuses_init(self) -> None:
        no_git = self.tmp / "no-git"
        no_git.mkdir()
        output = self.run_lead("start", path=str(no_git)).stdout
        self.assertIn("Could not list the worktrees: ", output)
        self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
        result = self.run_lead("init", "demo", path=str(no_git))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("could not list the worktrees, so another one may hold a lead state", result.stderr)
        self.assertIn("Only after the user confirms a second lead state, run init demo --also.",
                      words(result.stderr))
        self.assertFalse((self.repo / ".scratch").exists())

    def test_a_folder_outside_git_has_no_other_worktree(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        output = self.ok("start", cwd=plain)
        self.assertIn(f'python3 "{SCRIPT}" init <slug>', output)
        self.assertNotIn("Could not list", output)
        # Outside Git, there is no ignore rule to make (#599).
        created = self.ok("init", "demo", cwd=plain)
        self.assertTrue(created.startswith("Lead state created: "), created)
        self.assertEqual([path.name for path in (plain / ".scratch").glob("*-lead-demo/.gitignore")], [])
        self.assertIn("Lead state: demo, ", self.ok("show", cwd=plain))

    def test_start_in_another_worktree_lists_the_lead_state_and_offers_no_init(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "cancel", "c")
        self.ok("task", "settled", "c")
        self.ok("wait", "Approve the release?")
        other = self.worktree("b")
        output = self.ok("start", cwd=other)
        line = (f"- {self.folder()}: slug demo, owner {OWNER}, last change {self.events()[-1]['time']}, "
                f"2 open tasks, 1 waiting item. Worktree: {self.repo}")
        self.assertIn(line + "\n", output)
        self.assertIn(f"{CONTINUE} Do not run init here.", words(output))
        self.assertNotIn("init <slug>", output)
        self.assertFalse((other / ".scratch").exists(), "the lookup wrote to the new worktree")
        shutil.copytree(self.folder(), self.folder().with_name("20260101-lead-old"))
        self.assertIn(f"- More than one lead state in {self.repo / '.scratch'}: ",
                      self.ok("start", cwd=other))

    def test_init_refuses_a_second_lead_state_without_also(self) -> None:
        self.ok("init", "demo")
        other = self.worktree("b")
        result = self.run_lead("init", "second", cwd=other)
        self.assertEqual(result.returncode, 1, result.stdout)
        for text in ("another worktree holds a lead state", f"- {self.folder()}: slug demo, owner {OWNER}",
                     f"{CONTINUE} Only after the user confirms a second lead state, run init second --also."):
            with self.subTest(text=text):
                self.assertIn(text, words(result.stderr))
        self.assertFalse((other / ".scratch").exists())
        self.assertIn("Lead state created: ", self.ok("init", "second", "--also", cwd=other))
        self.assertIn("Lead state: second, ", self.ok("start", cwd=other))
        self.assertIn("Lead state: demo, ", self.ok("start"))

    def test_a_command_in_another_worktree_names_its_lead_state_not_init(self) -> None:
        self.ok("init", "demo")
        other = self.worktree("b")
        for args in (("takeover",), ("show",), ("outcome", "Ship it.")):
            with self.subTest(args=args):
                result = self.run_lead(*args, cwd=other, thread=OTHER)
                self.assertEqual(result.returncode, 1, result.stdout)
                stderr = words(result.stderr)
                self.assertIn("no lead state in this working tree. Lead states in other worktrees of this "
                              f"repository: - {self.folder()}: slug demo, owner {OWNER}", stderr)
                self.assertIn(CONTINUE, stderr)
                self.assertNotIn("run init", stderr)
        self.assertFalse((other / ".scratch").exists())
        self.assertEqual(json.loads(self.state_text())["owner"], OWNER)

    def test_init_and_takeover_need_the_t3_thread_id(self) -> None:
        for thread in (None, "", " "):
            with self.subTest(thread=thread):
                result = self.run_lead("init", "demo", thread=thread)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("init needs T3CODE_THREAD_ID", result.stderr)
                self.assertFalse((self.repo / ".scratch").exists())
        self.ok("init", "demo")
        self.assertEqual(json.loads(self.state_text())["owner"], OWNER)
        for thread in (None, ""):
            with self.subTest(thread=thread):
                self.refused("takeover", thread=thread, reason="takeover needs T3CODE_THREAD_ID")

    def test_only_the_owner_changes_the_state_until_a_takeover(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        for args in CHANGE_COMMANDS:
            with self.subTest(args=args):
                stderr = self.refused(*args, thread=OTHER, reason=f"its owner is thread {OWNER}")
                self.assertIn("To move the lead to this thread, run takeover.", stderr)
                self.assertIn(RECOVERY, stderr)
        self.assertIn("Lead state: demo", self.ok("show", thread=OTHER))
        self.ok("waiting", thread=OTHER)
        self.assertIn(f"Lead state taken over: owner {OTHER}, was {OWNER}.",
                      self.ok("takeover", thread=OTHER))
        self.assertEqual(json.loads(self.state_text())["owner"], OTHER)
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "old_owner", "owner")},
                         {"command": "takeover", "old_owner": OWNER, "owner": OTHER})
        for args in CHANGE_COMMANDS:
            with self.subTest(args=args, after="takeover"):
                self.refused(*args, reason=f"its owner is thread {OTHER}")
        self.ok("outcome", "Ship it.", thread=OTHER)

    def test_the_first_start_after_a_takeover_names_the_work_to_check(self) -> None:
        self.ok("init", "demo")
        self.assertIn(f"Owner: {OWNER}\n", self.ok("start"))
        self.assertNotIn(TAKEOVER_LINE, words(self.ok("start")))
        before = (self.state_text(), self.events())
        self.assertIn("This thread already owns the lead state; nothing changed.", self.ok("takeover"))
        self.assertEqual((self.state_text(), self.events()), before)
        self.ok("takeover", thread=OTHER)
        # The earlier owner reads the state, but only the owner sees the due line, which it can act on. A lead
        # that was not the owner reported the owner's list as its own (#796), so the line says that it is not.
        view = words(self.ok("start"))
        self.assertIn(f"Owner: {OTHER} {NOT_OWNER}", view)
        self.assertNotIn(TAKEOVER_LINE, view)
        self.assertIn(f"Owner: {OTHER} {NOT_OWNER}", words(self.ok("show")))
        self.assertEqual(words(self.ok("report")).split(NOT_OWNER)[1].strip(), "Waiting on you: nothing.")
        self.assertNotIn(NOT_OWNER, words(self.ok("report", thread=OTHER)))
        self.assertEqual(self.events()[-1]["command"], "takeover")
        self.assertIn(f"- {TAKEOVER_LINE}", words(self.ok("start", thread=OTHER)))
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "shown")},
                         {"command": "start", "shown": "takeover due line"})
        view = self.ok("start", thread=OTHER)
        self.assertNotIn(TAKEOVER_LINE, words(view))
        self.assertNotIn("is not the owner", view)
        self.assertEqual(self.events()[-1], event)

    def test_a_state_without_an_owner_needs_one_takeover(self) -> None:
        self.ok("init", "demo")
        state = json.loads(self.state_text())
        del state["owner"]
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertIn("Owner: none", self.ok("start"))
        stderr = self.refused("outcome", "Ship it.", reason="it has no owner")
        self.assertIn("run takeover", stderr)
        self.assertIn(f"Lead state taken over: owner {OWNER}, was none.", self.ok("takeover"))
        self.assertIsNone(self.events()[-1]["old_owner"])
        self.ok("outcome", "Ship it.")

    def test_init_and_takeover_list_the_codex_session_of_the_owner(self) -> None:
        # Issue #672: a Codex hook has no T3CODE_THREAD_ID, but its payload's session_id is the CODEX_SESSION_ID of
        # the thread's shell commands. So the lead state lists the owner's Codex sessions for the hook.
        self.ok("init", "demo", session="codex-1")
        self.assertEqual(json.loads(self.state_text())["owner_sessions"], {"thread": OWNER, "ids": ["codex-1"]})
        self.ok("takeover", thread=OTHER, session="codex-2")
        self.assertEqual(json.loads(self.state_text())["owner_sessions"], {"thread": OTHER, "ids": ["codex-2"]})
        # Without CODEX_SESSION_ID, as in Claude Code, the new owner has no list: an empty one would not tell a lead
        # outside Codex from a Codex shell without the variable.
        self.ok("takeover")
        self.assertNotIn("owner_sessions", json.loads(self.state_text()))
        other = self.worktree("b")
        self.ok("init", "second", "--also", cwd=other)
        state = json.loads((next((other / ".scratch").glob("*-lead-*")) / "state.json").read_text(encoding="utf-8"))
        self.assertNotIn("owner_sessions", state)

    def test_the_owners_start_in_codex_lists_its_session_and_checks_the_hook_record(self) -> None:
        # Issue #672: a thread gets a new Codex session after a change of Codex instance or a fresh-context send. The
        # hook did not record it, so the owner's start lists it and asks for one more start.
        records = Path(self.env["T3_PROJECT_LEAD_STATE_DIR"])
        records.mkdir()

        def sessions() -> dict | None:
            return json.loads(self.state_text()).get("owner_sessions")

        self.ok("init", "demo", session="codex-1")
        (records / "codex-1").touch()
        self.ok("start", session="codex-1")  # The owner's first start records that it saw the lead steps.
        for thread, session in ((OWNER, "codex-1"), (OWNER, None), (OTHER, "codex-9"), (OTHER, None)):
            with self.subTest(thread=thread, session=session):
                before = (self.state_text(), self.events())
                self.assertNotIn(SESSION_CHECK, self.ok("start", thread=thread, session=session))
                self.assertEqual((self.state_text(), self.events()), before)
        output = self.ok("start", session="codex-2")
        self.assertIn(SESSION_CHECK, output.splitlines())
        self.assertLess(output.index(SESSION_CHECK), output.index("\nLead state: demo, "))
        self.assertEqual(sessions(), {"thread": OWNER, "ids": ["codex-1", "codex-2"]})
        self.assertEqual({key: self.events()[-1][key] for key in ("command", "owner_session")},
                         {"command": "start", "owner_session": "codex-2"})
        # Without a hook record, as when the hook's session ID is another one, the line comes again; with one, not.
        before = (self.state_text(), self.events())
        self.assertIn(SESSION_CHECK, self.ok("start", session="codex-2"))
        self.assertEqual((self.state_text(), self.events()), before)
        (records / "codex-2").touch()
        self.assertNotIn(SESSION_CHECK, self.ok("start", session="codex-2"))
        # The list keeps the newest 10 sessions.
        for number in range(3, 13):
            self.ok("start", session=f"codex-{number}")
        self.assertEqual(sessions()["ids"], [f"codex-{number}" for number in range(3, 13)])
        # A list that the hook cannot use, as from an older script, becomes a list of the session. Without
        # CODEX_SESSION_ID, start changes no list.
        state = json.loads(self.state_text())
        unusable = ({"thread": OTHER, "ids": ["codex-1"]}, {"thread": OWNER, "ids": []},
                    {"thread": OWNER, "ids": "codex-1"})
        for field in (None, *unusable):
            for session in (None, "codex-20"):
                with self.subTest(field=field, session=session):
                    if field is None:
                        state.pop("owner_sessions", None)
                    else:
                        state["owner_sessions"] = field
                    (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
                    self.ok("start", session=session)
                    self.assertEqual(sessions(), field if session is None else {"thread": OWNER, "ids": [session]})

    def git_status(self) -> str:
        return subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.repo,
                              env=self.env, capture_output=True, text=True, check=True).stdout

    def test_unmark_in_a_thread_that_is_not_the_lead_changes_no_lead_state(self) -> None:
        # Issue #612: unmark is for a worker that the hook recorded as a lead; the hook removes the record.
        self.ok("init", "x")
        worker = self.worktree("w")
        before = (self.state_text(), self.events())
        for cwd in (worker, self.repo):
            with self.subTest(cwd=cwd):
                out = self.ok("unmark", cwd=cwd, thread=OTHER)
                self.assertIn("This session has no lead record now: the t3-project-lead hook removed it before "
                              "this command ran, if it had one. The lead state did not change.", words(out))
        self.assertEqual((self.state_text(), self.events()), before)

    def test_unmark_refuses_a_thread_that_may_be_the_lead(self) -> None:
        # Issue #612: the script makes the hook's check, so a lead does not read that its record is gone.
        def refusal(reason: str, cwd: Path | None = None, thread: str | None = OWNER) -> None:
            result = self.run_lead("unmark", cwd=cwd, thread=thread)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("unmark refused, so a lead record of this session stays: ", words(result.stderr))
            self.assertIn(reason, words(result.stderr))

        refusal("no worktree of this repository holds a lead state, as after finish")
        self.ok("init", "x")
        worker = self.worktree("w")
        before = (self.state_text(), self.events())
        refusal(f"this thread owns the lead state {self.folder()}")
        refusal("this thread owns the lead state", cwd=worker)
        refusal("no T3CODE_THREAD_ID", cwd=worker, thread=None)
        self.assertEqual((self.state_text(), self.events()), before)
        state = json.loads(self.state_text())
        del state["owner"]
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        refusal("has no owner", cwd=worker, thread=OTHER)
        (self.folder() / "state.json").write_text("{not json", encoding="utf-8")
        refusal("cannot read the lead states", cwd=worker, thread=OTHER)
        shutil.rmtree(self.folder())
        self.ok("init", "x")
        self.ok("finish")
        refusal("no worktree of this repository holds a lead state", cwd=worker, thread=OTHER)

    def test_init_creates_one_folder_that_git_ignores(self) -> None:
        # planning_folder.py makes the folder, with the local date, and makes Git ignore .scratch/ (#599).
        output = self.ok("init", "demo")
        folder = self.folder()
        self.assertEqual(folder.name, f"{datetime.date.today():%Y%m%d}-lead-demo")
        exclude = self.repo / ".git" / "info" / "exclude"
        self.assertEqual(output.splitlines(), [f"Ignore: Git did not ignore .scratch/; added /.scratch/ to {exclude}",
                                               f"Lead state created: {folder}"])
        self.assertIn("/.scratch/\n", exclude.read_text(encoding="utf-8"))
        self.assertFalse((folder / ".gitignore").exists())
        self.assertEqual(self.git_status(), "")
        result = self.run_lead("init", "other", cwd=self.repo / "sub")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a lead state already exists here", result.stderr)
        self.assertIn("Lead state: demo", self.ok("show"))

    def test_init_names_the_rule_that_ignores_scratch(self) -> None:
        (self.repo / ".gitignore").write_text("/.scratch/\n", encoding="utf-8")
        output = self.ok("init", "demo")
        self.assertEqual(output.splitlines()[0], "Ignore: Git ignores .scratch/ (.gitignore:1:/.scratch/)")
        self.assertFalse((self.folder() / ".gitignore").exists())

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root writes every file")
    def test_init_keeps_the_folder_out_of_git_when_info_exclude_cannot_be_written(self) -> None:
        # Codex 0.172.0 workspace-write refuses a write to .git/info/exclude of a main checkout (#599).
        exclude = self.repo / ".git" / "info" / "exclude"
        exclude.parent.mkdir(exist_ok=True)
        exclude.write_text("", encoding="utf-8")
        exclude.chmod(0o444)
        self.addCleanup(exclude.chmod, 0o644)
        first = words(self.ok("init", "demo").splitlines()[0])
        self.assertTrue(first.startswith(f"Ignore: cannot add /.scratch/ to {exclude}: "), first)
        self.assertTrue(first.endswith(". A .gitignore of * keeps the lead folder out of Git."), first)
        self.assertEqual((self.folder() / ".gitignore").read_text(encoding="utf-8"), "*\n")
        self.assertEqual(self.git_status(), "")

    @unittest.skipIf(os.name != "posix" or os.geteuid() == 0, "root reads every folder")
    def test_a_scratch_that_cannot_be_read_is_refused_not_skipped(self) -> None:
        # The old lead skipped a .scratch that it could not read, so a lead state there was missed (#599).
        other = self.worktree("b")
        for top in (self.repo, other):
            (top / ".scratch").mkdir()
        (other / ".scratch").chmod(0)
        self.addCleanup((other / ".scratch").chmod, 0o755)
        output = self.ok("start")
        self.assertIn(f"- Cannot look for a lead state: cannot read {other / '.scratch'}: ", output)
        init = self.run_lead("init", "demo")
        self.assertEqual(init.returncode, 1)
        self.assertIn("another worktree holds a lead state:", init.stderr)
        result = self.run_lead("start", cwd=other)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"cannot look for a lead state: cannot read {other / '.scratch'}: ", result.stderr)
        self.assertIn(LEAD_STEPS, result.stdout)

    def test_start_prints_the_fixed_lead_steps_once_in_each_thread(self) -> None:
        # A lead session ran start 133 times, and the fixed steps were most of its tool output (#603).
        self.assertIn(LEAD_STEPS, self.ok("start"))
        self.ok("init", "demo")
        first = self.ok("start")
        self.assertIn(LEAD_STEPS, first)
        self.assertNotIn(STEPS_SHOWN, words(first))
        self.assertEqual({key: self.events()[-1][key] for key in ("command", "shown")},
                         {"command": "start", "shown": "lead steps"})
        self.assertEqual(json.loads(self.state_text())["steps_shown"], OWNER)
        again = self.ok("start")
        self.assertEqual(again.splitlines()[:3], [f'Steps: "{SCRIPT}"', REPORT_FORM, STEPS_SHOWN])
        self.assertNotIn(LEAD_STEPS, again)
        self.assertIn("\nLead state: demo, ", again)
        self.assertLess(2 * len(again.split()), len(first.split()))
        before = (self.state_text(), self.events())
        self.assertIn(LEAD_STEPS, self.ok("start", "--steps"))
        self.assertEqual((self.state_text(), self.events()), before)
        # Another thread cannot record that it saw them, so it gets them each time until its takeover.
        for _ in range(2):
            self.assertIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.ok("takeover", thread=OTHER)
        self.assertIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.assertNotIn(LEAD_STEPS, self.ok("start", thread=OTHER))
        self.assertIn(LEAD_STEPS, self.ok("start"))

    def test_each_start_prints_the_report_form_second(self) -> None:
        # A Codex lead cut the start output and wrote no report sections (#707); a cut keeps the first lines.
        outputs = {"no lead state": self.ok("start")}
        self.ok("init", "demo")
        outputs |= {"first": self.ok("start"), "again": self.ok("start"), "steps": self.ok("start", "--steps"),
                    "other thread": self.ok("start", thread=OTHER)}
        (self.repo / ".scratch" / "20261126-lead-two").mkdir()
        (self.repo / ".scratch" / "20261126-lead-two" / "state.json").write_text("{}", encoding="utf-8")
        refused = self.run_lead("start")
        self.assertEqual(refused.returncode, 1)
        outputs["refused"] = refused.stdout
        for name, output in outputs.items():
            with self.subTest(start=name):
                self.assertEqual(output.splitlines()[:2], [f'Steps: "{SCRIPT}"', REPORT_FORM])

    def test_the_owners_start_prints_the_hook_check_without_a_hook_stamp(self) -> None:
        # Codex skipped the dev-skills hooks after a plugin update, and nothing showed it (#707).
        self.ok("init", "demo")
        stamp = self.folder() / HOOK_STAMP
        output = self.ok("start")
        self.assertIn("\nInstalled copy: dev-skills Claude Code ", output)
        lines = output.splitlines()
        self.assertTrue(lines[lines.index(HOOK_CHECK) - 1].startswith("Installed copy: "))
        stamp.write_text("2026-12-01T00:00:00Z\n", encoding="utf-8")
        self.assertNotIn(HOOK_CHECK, self.ok("start", "--steps"))
        self.assertFalse(stamp.exists())
        self.assertIn(HOOK_CHECK, self.ok("start"))
        # Another thread prints no line, but takes the stamp of its call: a stamp left for the owner's next start
        # would hide a start that no hook marked.
        self.assertNotIn(HOOK_CHECK, self.ok("start", thread=OTHER))
        stamp.write_text("", encoding="utf-8")
        self.assertNotIn(HOOK_CHECK, self.ok("start", thread=OTHER))
        self.assertFalse(stamp.exists())
        self.assertIn(HOOK_CHECK, self.ok("start"))
        stamp.write_text("", encoding="utf-8")
        for command in (("show",), ("report",), ("waiting",)):
            with self.subTest(command=command):
                self.assertNotIn("Hook check:", self.ok(*command))
        self.assertTrue(stamp.exists())

    def test_start_steps_before_the_first_start_records_the_steps(self) -> None:
        self.ok("init", "demo")
        self.assertIn(LEAD_STEPS, self.ok("start", "--steps"))
        self.assertNotIn(LEAD_STEPS, self.ok("start"))

    def test_a_failed_thread_start_sends_the_next_task_to_an_idle_worker(self) -> None:
        # Eight new threads timed out while they started, and four tasks stalled 35 to 50 minutes (#602).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        idle, failed = WORKER.format("done"), WORKER.format("a1")
        self.ok("task", "add", "done", "Finished task")
        self.ok("task", "start", "done", idle, "--worktree", "/wt/t3-done")
        self.ok("task", "verified", "done", "--decisions", "0", "--no-pr")
        for name in ("a", "b", "cause"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", "a", failed, "--worktree", "/wt/t3-a1")
        output = words(self.ok("task", "start-failed", "a"))
        task = self.task("a")
        self.assertEqual((task["state"], task["worker"], task["started"], task["worktrees"]),
                         ("planned", None, None, ["/wt/t3-a1"]))
        # The line prints each thread as a Markdown link that T3 opens (#669).
        line = (f"A thread start failed for a, first at {self.events()[-1]['time']}; failed threads: "
                f"[a thread]({failed}). Start no new thread until the cause is fixed. Give each next task to an idle "
                "worker: t3_thread_send to its thread with freshContext true and the brief, then task start <name> "
                f"<its link>. Ask an idle worker to find the cause. Idle workers: [idle worker 1]({idle}). After the "
                "fix, a new thread closes this line once T3's start limit of 10 minutes passes without a failure.")
        self.assertEqual(output, f"a: the thread start failed, and a is planned. {line}")
        self.assertIn(f"- {line}", words(self.ok("start")))
        self.assertIn(line, words(self.ok("dispatch")))
        # A thread that failed before task start has no link.
        self.ok("task", "start-failed", "b")
        self.assertIn("A thread start failed for a, b, first at ", words(self.ok("start")))
        # The idle worker takes the task in its own worktree; the record stays open.
        self.assertEqual(self.ok("task", "start", "cause", idle).strip(),
                         "cause is running. Pin its worker with t3_thread_organize.")
        self.assertEqual(self.task("cause")["worktrees"], ["/wt/t3-done"])
        self.assertIn("Idle workers: none: tell the user, and add the cause with wait.", words(self.ok("start")))
        self.refused("task", "start", "a", idle, reason=f"{idle} is the worker of cause, which is running")
        # A new thread closes the record only after T3's start limit, because T3 shows a failure only then.
        output = words(self.ok("task", "start", "a", WORKER.format("a2"), "--worktree", "/wt/t3-a2"))
        recorded = self.events()[-1]["time"]
        end = (datetime.datetime.strptime(recorded, "%Y-%m-%dT%H:%M:%SZ")
               + datetime.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertIn(f"The failed thread start stays open until {end}: if the new thread of a fails before then, "
                      "run task start-failed a.", output)
        self.assertTrue(self.events()[-1]["start_trial"])
        self.assertEqual(self.task("a")["worktrees"], ["/wt/t3-a1", "/wt/t3-a2"])
        self.assertIn(f"The new thread of a, recorded at {recorded}, closes this line at {end} unless it fails to "
                      "start; start no other new thread.", words(self.ok("start")))
        # A second new thread in the window keeps the first one's end.
        self.ok("task", "add", "c", "Task c")
        self.assertIn(f"stays open until {end}: if the new thread of a fails", words(
            self.ok("task", "start", "c", WORKER.format("c1"))))
        self.age_start_trial(minutes=11)
        for step in ("start", "dispatch"):
            with self.subTest(step=step):
                self.assertNotIn("A thread start failed", self.ok(step))
        # A later failure starts a new record, without the failures of the closed one.
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start-failed", "d")
        view = words(self.ok("start"))
        self.assertIn("A thread start failed for d, first at ", view)
        self.assertIn("After the fix, a new thread closes this line", view)

    def age_start_trial(self, minutes: int) -> None:
        """Move the time of the new thread after a failed start back by `minutes`."""
        path = self.folder() / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        time = datetime.datetime.strptime(state["start_trial"]["time"], "%Y-%m-%dT%H:%M:%SZ")
        state["start_trial"]["time"] = (time - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
        path.write_text(json.dumps(state), encoding="utf-8")

    def test_a_new_thread_that_fails_in_its_window_keeps_the_record_open(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start-failed", "a")
        self.ok("task", "start", "b", WORKER.format("b1"))
        self.ok("task", "start-failed", "b")
        self.assertNotIn("start_trial", json.loads(self.state_text()))
        self.assertIn("A thread start failed for a, b, first at ", words(self.ok("start")))

    def test_an_open_failed_start_keeps_the_idle_workers_unsettled(self) -> None:
        # The lead gives the next task to an idle worker, so no due line settles one (#602).
        self.ok("init", "demo")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", WORKER.format("d"))
        self.ok("task", "verified", "d", "--decisions", "0", "--no-pr")
        settle = f"- Unpin and settle the worker of d, then run task settled d: [d thread]({WORKER.format('d')})"
        self.assertIn(settle, self.ok("start"))
        self.ok("task", "add", "a", "Task a", "--batch", "2")
        self.ok("task", "start-failed", "a")
        view = self.ok("start")
        self.assertNotIn(settle, view)
        self.assertIn(f"Idle workers: [idle worker 1]({WORKER.format('d')}).", words(view))

    def test_task_start_failed_and_a_reused_worker_are_checked(self) -> None:
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", "a", WORKER.format(1))
        self.ok("task", "pr", "a", "5")
        self.refused("task", "start-failed", "a", reason="a is pr-open; task start-failed needs planned or running")
        self.ok("task", "start", "b", WORKER.format(2))
        self.refused("task", "start-failed", "b", WORKER.format(3),
                     reason=f"b runs on {WORKER.format(2)}, not on {WORKER.format(3)}")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.refused("task", "start", "c", WORKER.format(1),
                     reason=f"{WORKER.format(1)} is the worker of a, which is merged")
        self.ok("task", "add", "e", "Task e", "--batch", "2")
        self.ok("task", "start", "e", WORKER.format(4))
        self.ok("task", "verified", "e", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "e")
        self.refused("task", "start", "c", WORKER.format(4),
                     reason=f"{WORKER.format(4)} is the settled worker of e; never reuse a settled worker")
        # A replacement worker from the flag step is a new thread too.
        self.ok("task", "start-failed", "c")
        self.assertIn("The failed thread start stays open until ",
                      self.ok("task", "worker", "b", WORKER.format(5)))
        self.assertEqual(json.loads(self.state_text())["start_trial"]["thread"], WORKER.format(5))

    def test_a_reused_worker_keeps_its_thread_until_its_last_task(self) -> None:
        self.ok("init", "demo")
        worker = WORKER.format("w")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", worker, "--worktree", "/wt/w")
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "b", "Task b", "--batch", "2")
        self.ok("task", "start", "b", worker)
        view = words(self.ok("start"))
        self.assertIn(f"- Run task settled a, and keep its worker's thread: b runs on it now: [b thread]({worker})",
                      view)
        self.assertNotIn("settle the worker of a", view)
        self.ok("task", "settled", "a")
        self.ok("task", "verified", "b", "--decisions", "0", "--no-pr")
        self.assertIn(f"- Unpin and settle the worker of b, then run task settled b: [b thread]({worker})",
                      words(self.ok("start")))

    def test_task_verified_needs_a_recorded_pr_or_no_pr(self) -> None:
        # A lead verified four running tasks whose workers had merged PRs, and the state recorded no PR (#631).
        self.ok("init", "demo")
        for name in ("a", "check"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name))
        reason = self.refused("task", "verified", "a", "--decisions", "0", reason="a is running with no recorded PR.")
        self.assertIn("Record each PR with task pr a <n>, and its merge with task merged a <n> <commit>, then verify "
                      "it. For a task that makes no PR, such as a read-only check, add --no-pr.", reason)
        self.ok("task", "verified", "check", "--decisions", "0", "--no-pr")
        self.assertEqual((self.task("check")["state"], self.events()[-1]["no_pr"]), ("verified", True))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.refused("task", "verified", "a", "--decisions", "0", "--no-pr",
                     reason="a has a recorded PR; --no-pr is for a task that makes no PR")
        self.ok("task", "verified", "a", "--decisions", "0")
        self.assertEqual(self.task("a")["state"], "verified")
        self.assertNotIn("no_pr", self.events()[-1])

    def task_with_run(self, name: str, pr: str, run: dict | str | None, worker: str | None = None) -> Path:
        """Take task `name` to merged through PR `pr`, with its worker in a new linked worktree that holds the
        matt-automode run state `run`: a dict as JSON, text as it is, or None for no run state. Return the path
        of the run state file."""
        worktree = self.worktree(f"wt-{name}")
        self.ok("task", "add", name, f"Title of {name}")
        self.ok("task", "start", name, worker or WORKER.format(name), "--worktree", str(worktree))
        self.ok("task", "pr", name, pr)
        self.ok("task", "merged", name, pr, "abcdef1")
        path = worktree / ".scratch" / f"20261204-{name}" / "automode.json"
        if run is not None:
            path.parent.mkdir(parents=True)
            path.write_text(run if isinstance(run, str) else json.dumps(run), encoding="utf-8")
        return path

    def test_task_verified_refuses_an_open_run_of_its_worker(self) -> None:
        # Workers ended their turn after the merge without matt_automode.py finish, and task verified accepted each.
        self.ok("init", "demo")
        worker = LONG_WORKER.format(1)
        # matt_automode.py records T3CODE_THREAD_ID as the owner: the thread ID of the worker link.
        owner = worker.rsplit("/", 1)[1]
        path = self.task_with_run("a", "5", run_state(owner), worker=worker)
        reason = self.refused("task", "verified", "a", "--decisions", "0",
                              reason=f"a: the matt-automode run {path} of its worker [a thread]({worker}) has no "
                                     "finish time.")
        self.assertIn(FINISH_RUN, reason)
        path.write_text(json.dumps(run_state(owner, finished="2026-12-04T11:00:00Z")), encoding="utf-8")
        self.assertNotIn("matt-automode", self.ok("task", "verified", "a", "--decisions", "0"))
        self.assertEqual(self.task("a")["state"], "verified")

    def test_task_verified_refuses_only_the_open_run_of_the_worker_and_saves_no_task(self) -> None:
        self.ok("init", "demo")
        # T3 removed the worktree of a worker before it ran finish: the run state went with it.
        gone = self.task_with_run("gone", "5", run_state("thread-gone"))
        shutil.rmtree(gone.parents[2])
        self.task_with_run("none", "6", None)
        # A worktree that another thread used first can hold that thread's run, also one without an owner.
        other = self.task_with_run("other", "7", run_state(OTHER))
        (other.parents[1] / "20261203-old").mkdir()
        (other.parents[1] / "20261203-old" / "automode.json").write_text(json.dumps(run_state(None)), encoding="utf-8")
        self.task_with_run("done", "8", run_state("thread-done", finished="2026-12-04T11:00:00Z"))
        path = self.task_with_run("open", "9", run_state("thread-open"))
        names = ("gone", "none", "other", "done", "open")
        self.refused("task", "verified", *names, "--decisions", "0",
                     reason=f"open: the matt-automode run {path} of its worker")
        self.assertEqual({self.task(name)["state"] for name in names}, {"merged"})
        self.assertNotIn("matt-automode", self.ok("task", "verified", *names[:4], "--decisions", "0"))
        self.assertEqual([self.task(name)["state"] for name in names], ["verified"] * 4 + ["merged"])

    def test_task_verified_names_an_open_run_of_its_worker_that_cannot_finish(self) -> None:
        # finish needs the records of phases 1 to 3, and matt-automode has no command that stops a run.
        self.ok("init", "demo")
        path = self.task_with_run("a", "5", run_state("thread-a", phases=1))
        output = words(self.ok("task", "verified", "a", "--decisions", "0"))
        self.assertIn(f"The matt-automode run {path} of its worker has no finish time and no record of phase 2 "
                      "spec, so finish cannot end it.", output)
        self.assertEqual(self.task("a")["state"], "verified")

    def test_task_verified_refuses_a_run_state_that_cannot_be_read(self) -> None:
        self.ok("init", "demo")
        # A folder that cannot be searched can hide an open run of the worker.
        cases = (("text", "5", "{", None),
                 ("schema", "6", json.dumps({**run_state("thread-schema"), "schema": 2}), None),
                 ("folder", "7", json.dumps(run_state("thread-folder")), "folder"),
                 ("scratch", "8", json.dumps(run_state("thread-scratch")), "scratch"))
        for name, pr, run, locked in cases:
            with self.subTest(name=name):
                path = self.task_with_run(name, pr, run)
                if locked:
                    folder = path.parent if locked == "folder" else path.parents[1]
                    folder.chmod(0)
                    self.addCleanup(folder.chmod, 0o755)
                reason = self.refused("task", "verified", name, "--decisions", "0", reason=f"{name}: ")
                self.assertIn(str(path.parents[1] if locked == "scratch" else path), reason)
                self.assertIn(f"Ask its worker [{name} thread]({WORKER.format(name)}) to fix it, then run task "
                              "verified again.", reason)

    def test_a_task_that_takes_a_thread_with_task_worker_settles_its_earlier_task(self) -> None:
        # After task worker gave the thread of a verified task to a running one, start still said "Settle
        # the worker of" the verified task, and the lead needed a decision to keep the thread (#633).
        self.ok("init", "demo")
        thread = WORKER.format("grill")
        self.merged_task("pr-task", "5")
        self.ok("task", "add", "grill", "Grill the move", "--batch", "1")
        self.ok("task", "start", "grill", thread, "--worktree", "/wt/grill")
        self.ok("task", "verified", "grill", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "move", "Rehearse the move", "--batch", "2")
        self.ok("task", "start", "move", WORKER.format("move"), "--worktree", "/wt/move")
        output = words(self.ok("task", "worker", "move", thread))
        self.assertIn("grill is settled: move took its thread.", output)
        self.assertEqual(self.task("grill")["state"], "settled")
        self.assertEqual(self.events()[-1]["settled"], ["grill"])
        # Without --worktree, the task keeps the thread's worktree, as a reused worker of task start does.
        self.assertEqual(self.task("move")["worktrees"], ["/wt/move", "/wt/grill"])
        view = words(self.ok("start"))
        self.assertNotIn("task settled grill", view)
        self.assertNotIn("worker of grill", view)
        # The close-out of batch 1 still names the worker and worktree of the settled task.
        self.assertIn(f"Workers: {WORKER.format('pr-task')} {thread}", words(self.ok("closeout")))
        self.ok("task", "verified", "move", "--decisions", "0", "--no-pr")
        self.assertIn(f"- Unpin and settle the worker of move, then run task settled move: [move thread]({thread})",
                      words(self.ok("start")))
        # task worker refuses a busy or a settled thread, as task start does.
        self.ok("task", "add", "c", "Task c", "--batch", "2")
        self.ok("task", "start", "c", WORKER.format("c"))
        self.ok("task", "add", "d", "Task d", "--batch", "2")
        self.ok("task", "start", "d", WORKER.format("d"))
        self.refused("task", "worker", "d", WORKER.format("c"), reason=f"{WORKER.format('c')} is the worker of c, "
                                                                       "which is running")
        self.ok("task", "cancel", "c")
        self.ok("task", "settled", "c")
        self.refused("task", "worker", "d", WORKER.format("c"),
                     reason=f"{WORKER.format('c')} is the settled worker of c; never reuse a settled worker")

    def test_a_settle_given_to_the_user_drops_its_due_line(self) -> None:
        # T3 refused two settles, and their due lines stayed in each start after the lead gave them to the
        # user (#633).
        self.ok("init", "demo")
        worker = WORKER.format("d")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", worker)
        self.ok("task", "verified", "d", "--decisions", "0", "--no-pr")
        settle = f"Unpin and settle the worker of d, then run task settled d: [d thread]({worker})"
        self.assertIn(settle, words(self.ok("start")))
        self.ok("task", "add", "e", "Task e", "--batch", "2")
        self.ok("task", "start", "e", WORKER.format("e"))
        for args, reason in (
                (("--settles", "e"), "e is running; settle needs closed-out, cancelled, or verified"),
                (("--settles", "missing"), "no task named missing"),
                (("--settles", "d", "--task", "d"), "a settle item takes only a text"),
                (("--settles", "d", "--decisions", "1"), "a settle item takes only a text"),
                (("--settles", "d", "--link", "https://example.com"), "a settle item takes only a text"),
                (("--settles", "d", "--recommend", "Archive it."), "a settle item takes only a text")):
            with self.subTest(args=args):
                self.refused("wait", *args, reason=reason)
        printed = self.ok("wait", "T3 refused the settle.", "--settles", "d")
        self.assertIn(f"\n\nWaiting on you (1):\n- 1: [d] T3 refused the settle. [d thread]({worker})", printed)
        output = words(before_list(printed))
        self.assertEqual(output, f"Item 1 added: [d] T3 refused the settle. [d thread]({worker}) Run done 1 when "
                                 "the user settled the thread; done records d as settled.")
        self.assertEqual(self.task("d")["state"], "verified")
        view = words(self.ok("start"))
        self.assertNotIn(settle, view)
        self.assertNotIn("Run done 1", view)
        self.assertIn(f"- 1: [d] T3 refused the settle. [d thread]({worker})", view)
        self.refused("wait", "--settles", "d", reason="item 1 already gives the settle of d to the user")
        # The user settles that thread, so no task reuses it, and a failed start lists it as no idle worker.
        reuse = f"item 1 gives the settle of {worker} to the user; never reuse a worker that the user settles"
        self.ok("task", "add", "f", "Task f", "--batch", "3")
        self.refused("task", "start", "f", worker, reason=reuse)
        self.refused("task", "worker", "e", worker, reason=reuse)
        self.ok("task", "start-failed", "f")
        self.assertIn("Idle workers: none: tell the user", words(self.ok("start")))
        self.assertIn("Item 1 is done. d is settled.", self.ok("done", "1"))
        self.assertEqual((self.task("d")["state"], self.events()[-1]["settled"]), ("settled", "d"))
        self.assertNotIn(settle, words(self.ok("start")))
        # Without a text, the item names the worker thread.
        self.ok("task", "verified", "e", "--decisions", "0", "--no-pr")
        self.assertIn("Item 2 added: [e] Settle the worker thread. ", self.ok("wait", "--settles", "e"))

    def test_a_command_from_a_subfolder_finds_the_lead_state(self) -> None:
        self.ok("init", "demo")
        result = self.run_lead("outcome", "Ship it.", cwd=self.repo / "sub")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Outcome: Ship it.", self.ok("show"))

    def test_a_command_without_a_lead_state_is_refused(self) -> None:
        result = self.run_lead("task", "add", "a", "Title")
        self.assertEqual(result.returncode, 1)
        self.assertIn("run init <slug> first", result.stderr)

    def test_a_task_runs_its_life_cycle_with_utc_times(self) -> None:
        self.fake_gh({503: gh_issue(503, "Fix the lean-tests history check")})
        self.ok("init", "demo")
        self.ok("task", "add", "fix-503", "Fix the lean-tests history check", "--issue", "503")
        self.ok("task", "start", "fix-503", WORKER.format(1), "--branch", "fix-503")
        self.ok("task", "pr", "fix-503", "540")
        self.ok("task", "pr", "fix-503", "541")
        self.ok("task", "merged", "fix-503", "540", "abcdef1")
        self.assertEqual(self.task("fix-503")["state"], "pr-open")
        self.ok("task", "merged", "fix-503", "541", "abcdef2")
        self.assertEqual(self.task("fix-503")["state"], "merged")
        self.ok("task", "verified", "fix-503", "--decisions", "0")
        # The lead settles the workers of a batch before its close-out (#820).
        self.ok("task", "settled", "fix-503")
        self.ok("task", "add", "closeout-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "closeout-1", WORKER.format(2))
        output = self.ok("task", "verified", "closeout-1", "--decisions", "0", "--no-pr")
        self.assertIn("Batch 1 is closed out: no task.", output)
        self.ok("task", "settled", "closeout-1")
        events = self.events()
        self.assertEqual([event["command"] for event in events][:3], ["init", "task add", "task start"])
        self.assertEqual([event.get("to") for event in events if event.get("task") == "fix-503"],
                         ["planned", "running", "pr-open", "pr-open", "pr-open", "merged", "verified",
                          "settled"])
        now = datetime.datetime.now(datetime.timezone.utc)
        for event in events:
            self.assertRegex(event["time"], UTC)
            stamped = datetime.datetime.strptime(event["time"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc)
            self.assertLess(abs((now - stamped).total_seconds()), 120)

    def test_illegal_transitions_are_refused(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.refused("task", "pr", "a", "5", reason="a is planned; task pr needs running or pr-open")
        self.refused("task", "verified", "a", "--decisions", "0", reason="a is planned")
        self.refused("task", "resume", "a", reason="task resume needs paused")
        self.refused("task", "start", "a", "two words",
                     reason="the worker link must be the link that delegate_task returns, "
                            "t3-thread://v2/<environmentId>/<threadId>, or the Markdown link around it; got 'two "
                            "words'")
        self.ok("task", "start", "a", WORKER.format(1))
        self.refused("task", "start", "a", WORKER.format(1), reason="a is running")
        self.ok("task", "pr", "a", "5")
        self.refused("task", "pr", "a", "5", reason="not a new positive PR number")
        self.refused("task", "verified", "a", "--decisions", "0",
                     reason="a has an open PR; verify it after task merged")
        self.refused("task", "merged", "a", "6", "abcdef1", reason="not an open PR of a")
        self.refused("task", "merged", "a", "5", "XYZ", reason="a commit is 7 to 40")
        self.refused("task", "settled", "a", reason="settle needs closed-out, cancelled, or verified")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.ok("task", "verified", "a", "--decisions", "0")
        self.refused("task", "cancel", "a", reason="a is verified")
        self.refused("task", "verified", "missing", "--decisions", "0", reason="no task named missing")

    def test_a_batch_with_a_merged_pr_settles_before_its_close_out(self) -> None:
        # The lead settles the workers of a done batch before its close-out (#820).
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.ok("task", "add", "b", "Task b", "--batch", "1")
        self.ok("task", "start", "b", WORKER.format("b"))
        self.refused("task", "settled", "a", reason="batch 1 still has open tasks; settle a when they are verified")
        self.ok("task", "verified", "b", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a", "b")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")

    def test_a_batch_with_no_pr_settles_when_every_task_is_verified(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "audit", "Audit the hooks")
        self.ok("task", "start", "research", WORKER.format(1))
        self.ok("task", "verified", "research", "--decisions", "0", "--no-pr")
        self.refused("task", "settled", "research", reason="batch 1 still has open tasks")
        self.ok("task", "start", "audit", WORKER.format(2))
        self.ok("task", "verified", "audit", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "research")

    def test_after_blocks_the_start_until_the_task_is_verified(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "impl", "Build the cache", "--after", "research")
        self.refused("task", "start", "impl", WORKER.format(2), reason="impl waits for research to be "
                                                                      "verified")
        self.ok("task", "start", "research", WORKER.format(1))
        self.refused("task", "start", "impl", WORKER.format(2), reason="waits for research")
        self.ok("task", "verified", "research", "--decisions", "0", "--no-pr")
        self.ok("task", "start", "impl", WORKER.format(2))

    def test_a_task_is_ready_when_the_task_that_it_waits_for_is_verified(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "add", "c", "Task c", "--after", "a")
        self.ok("task", "add", "d", "Task d", "--after", "c")
        view = self.ok("show")
        for name in ("a", "b"):
            self.assertIn(f"- {name} is ready to start: run t3_project_lead.py dispatch for it now.", view)
        self.assertNotIn("c is ready", view)
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "start", "b", WORKER.format("b"))
        self.assertNotIn("is ready to start", self.ok("show"))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        # b of the same batch still runs: c is ready now, and d still waits for c.
        self.assertEqual(self.ok("task", "verified", "a", "--decisions", "0").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")
        view = self.ok("show")
        self.assertIn("- c is ready to start: run t3_project_lead.py dispatch for it now.", view)
        self.assertNotIn("d is ready", view)
        self.assertEqual(self.task("b")["state"], "running")
        self.ok("task", "start", "c", WORKER.format("c"))
        self.assertNotIn("is ready to start", self.ok("show"))

    def test_a_ready_close_out_task_names_the_closeout_step(self) -> None:
        self.ok("init", "demo")
        # task add refuses a close-out for a batch with an open task (#644), so a planned close-out comes first.
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        line = "close-1 is ready to start: run t3_project_lead.py closeout for it now."
        self.assertEqual(self.ok("task", "verified", "a", "--decisions", "0").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"{line}")
        view = self.ok("show")
        self.assertIn(f"- {line}", view)
        self.assertNotIn("dispatch for it now", view)

    def test_a_close_out_starts_only_for_a_verified_batch_with_a_merged_pr(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.refused("task", "add", "close-again", "Second close-out", "--kind", "closeout",
                     reason="batch 1 already has a close-out task")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1))
        self.refused("task", "start", "close-1", WORKER.format(9), reason="batch 1 still has tasks")
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.refused("task", "start", "close-1", WORKER.format(9), reason="batch 1 has no merged PR")
        self.merged_task("b", "7")
        self.ok("task", "start", "close-1", WORKER.format(9))
        self.ok("task", "verified", "close-1", "--decisions", "0", "--no-pr")
        self.refused("task", "add", "late", "Late task", "--batch", "1",
                     reason="the close-out of batch 1 has started; use --batch 2")
        self.refused("task", "add", "far", "Far task", "--batch", "3", reason="the batch must be from 1 to 2")
        self.ok("task", "add", "next", "Next task", "--batch", "2")

    def test_a_task_opens_its_next_pr_after_one_merges(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "tickets", "Two matt-automode tickets")
        self.ok("task", "start", "tickets", WORKER.format(1))
        self.ok("task", "pr", "tickets", "11")
        self.ok("task", "merged", "tickets", "11", "abcdef1")
        self.assertEqual(self.task("tickets")["state"], "merged")
        self.ok("task", "pr", "tickets", "12")
        self.assertEqual(self.task("tickets")["state"], "pr-open")
        self.refused("task", "verified", "tickets", "--decisions", "0", reason="tickets has an open PR")
        self.ok("task", "merged", "tickets", "12", "abcdef2")
        self.ok("task", "verified", "tickets", "--decisions", "0")

    def test_a_cancelled_task_does_not_release_a_task_after_it(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "research", "Research the cache")
        self.ok("task", "add", "impl", "Build the cache", "--after", "research")
        self.ok("task", "cancel", "research")
        self.ok("task", "settled", "research")
        self.refused("task", "start", "impl", WORKER.format(2), reason="impl waits for research")
        self.assertNotIn("impl is ready", self.ok("show"))

    def test_no_task_joins_a_batch_whose_close_out_has_started(self) -> None:
        self.ok("init", "demo")
        self.merged_task("w", "5")
        self.ok("task", "settled", "w")
        self.ok("task", "add", "co", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "co", WORKER.format(9))
        self.refused("task", "add", "late", "Late task", "--batch", "1",
                     reason="the close-out of batch 1 has started; use --batch 2")
        self.assertIn("Task late added to batch 2.", self.ok("task", "add", "late", "Late task"))
        self.ok("task", "verified", "co", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "co")

    def test_a_cancelled_close_out_lets_the_batch_add_another(self) -> None:
        self.ok("init", "demo")
        self.merged_task("w", "5")
        # w waits on the user, so it stays verified, and the close-out closes it out.
        self.ok("wait", "--task", "w", "--decisions", "1")
        self.ok("task", "add", "co", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "cancel", "co")
        self.ok("task", "settled", "co")
        self.ok("task", "add", "co-2", "Close out batch 1 again", "--kind", "closeout", "--batch", "1")
        self.ok("task", "start", "co-2", WORKER.format(9))
        self.ok("task", "verified", "co-2", "--decisions", "0", "--no-pr")
        self.assertEqual(self.task("w")["state"], "closed-out")

    def test_names_and_text_are_checked(self) -> None:
        self.ok("init", "demo")
        self.refused("task", "add", "Fix", "Title", reason="a task name has lowercase letters")
        self.refused("task", "add", "a" * 25, "Title", reason="at most 24 characters")
        self.refused("task", "add", "a", "x" * 201, reason="the title has 201 characters; the limit is 200")
        self.refused("decision", "add", "x" * 201, reason="the limit is 200")
        self.refused("wait", "x" * 201, reason="the limit is 200")
        self.refused("outcome", "x" * 201, reason="the limit is 200")
        self.ok("task", "add", "a", "x" * 200)
        self.refused("task", "add", "a", "Title", reason="a task named a already exists")
        self.refused("task", "add", "c", "Check", "--kind", "check", reason="a check task needs --of")
        self.refused("task", "add", "c", "Check", "--of", "a", reason="only a check task takes --of")
        self.refused("task", "add", "c", "Check", "--after", "missing", reason="no task named missing")

    def test_waiting_items_keep_their_numbers_and_point_to_the_worker(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "grill", "Design the cache")
        self.ok("task", "start", "grill", WORKER.format(1))
        self.assertIn(f"Item 1 added: [grill] 5 decisions. [grill thread]({WORKER.format(1)})",
                      self.ok("wait", "--task", "grill", "--decisions", "5"))
        self.ok("wait", "Triage #503", "--recommend", "ready-for-agent")
        self.ok("done", "1")
        self.refused("done", "1", reason="no waiting item 1")
        self.ok("wait", "Delete the backup files?", "--link", "https://example.com/x")
        # Each item is a bullet with its number as text: a renderer renumbers a numbered list (#534). A
        # recommendation is its own Recommended line, which an approval relay cites (#693).
        waiting = ["Waiting on you (2):",
                   "- 2: Triage #503.",
                   "  Recommended: ready-for-agent.",
                   "- 3: Delete the backup files? https://example.com/x"]
        self.assertEqual(self.ok("waiting").splitlines(), waiting)
        for command in ("start", "show", "report"):
            with self.subTest(command=command):
                self.assertTrue(self.ok(command).endswith("\n\n" + "\n".join(waiting) + "\n"))
        self.refused("wait", "--decisions", "2", reason="give the item's text, or --task")

    def test_a_view_adds_a_period_only_to_text_without_end_punctuation(self) -> None:
        self.ok("init", "demo")
        for name, title in (("a", "Fix the cache"), ("b", "Fix the cache."), ("c", "Is the cache fast?"),
                            ("d", "Ship it!")):
            self.ok("task", "add", name, title)
        self.ok("wait", "Approve the release", "--recommend", "Ship it")
        self.ok("wait", "Delete the backup files?", "--recommend", "Keep them!")
        self.ok("wait", "Rotate the key.", "--recommend", "Today.")
        view = self.ok("show")
        for line in ("- a (batch 1) planned: Fix the cache.", "- b (batch 1) planned: Fix the cache.",
                     "- c (batch 1) planned: Is the cache fast?", "- d (batch 1) planned: Ship it!",
                     "- 1: Approve the release.\n  Recommended: Ship it.",
                     "- 2: Delete the backup files?\n  Recommended: Keep them!",
                     "- 3: Rotate the key.\n  Recommended: Today."):
            with self.subTest(line=line):
                self.assertIn(line + "\n", view)

    def test_a_worker_item_holds_no_text_of_the_decisions(self) -> None:
        # The lead does not restate a worker's question (#554); it copies only the worker's Recommended lines (#800).
        self.ok("init", "demo")
        self.ok("task", "add", "grill", "Design the cache")
        self.refused("wait", "--task", "grill", "--decisions", "2",
                     reason="grill has no worker; add the item without --task")
        self.ok("task", "start", "grill", WORKER.format(1))
        for extra in (["Choose JSON or SQLite"], ["--link", "https://x"]):
            with self.subTest(extra=extra):
                self.refused("wait", "--task", "grill", "--decisions", "2", *extra,
                             reason="a worker item takes only --decisions and --recommend")

    def test_a_worker_item_carries_the_recommended_lines_of_the_worker(self) -> None:
        # A lead's item 116 said only "[lead-waiting-list] 1 decision.", so the user did not see "triage #796" (#800).
        self.ok("init", "demo")
        for name in ("survey", "grill"):
            self.ok("task", "add", name, f"Title of {name}")
            self.ok("task", "start", name, WORKER.format(name))
        line = "Recommended: triage #796 as `ready-for-agent` for proposals 1 and 2."
        self.refused("task", "verified", "survey", "--decisions", "1", "--no-pr", "--recommend", line,
                     "--recommend", "recommended: merge PR #5", reason="a worker item takes at most one --recommend "
                     "for each decision: 2 for 1 decision")
        self.refused("task", "verified", "survey", "--decisions", "0", "--no-pr", "--recommend", line,
                     reason="a worker item takes at most one --recommend for each decision: 1 for 0 decisions")
        self.refused("task", "verified", "survey", "--decisions", "1", "--no-pr", "--recommend", "Recommended: ",
                     reason="the Recommended line is empty")
        # The lead pastes the worker's whole line; the script removes "Recommended:" once, in any case and with
        # Markdown emphasis.
        self.assertIn(f"Item 1 added: [survey] 2 decisions. Recommended: triage #796 as `ready-for-agent` for "
                      f"proposals 1 and 2. Recommended: merge PR #5. [survey thread]({WORKER.format('survey')})",
                      self.ok("task", "verified", "survey", "--decisions", "2", "--no-pr", "--recommend", line,
                              "--recommend", "recommended: merge PR #5"))
        # A waiting worker's item takes them too, also fewer lines than decisions.
        self.ok("wait", "--task", "grill", "--decisions", "2", "--recommend", "**Recommended:** choose SQLite")
        self.refused("wait", "--task", "grill", "--recommend", "choose SQLite",
                     reason="a worker item takes at most one --recommend for each decision: 1 for 0 decisions")
        # Only a worker item takes several lines.
        self.refused("wait", "Approve the release.", "--recommend", "yes", "--recommend", "no",
                     reason="an item without --task takes one --recommend")
        self.refused("wait", "Approve the live run.", "--answer-in", WORKER.format("grill"), "--recommend", "yes",
                     "--recommend", "no", reason="an --answer-in item takes one --recommend")
        self.ok("wait", "Approve the release.", "--recommend", "Ship it")
        self.assertIn(f"- 1: [survey] 2 decisions. [survey thread]({WORKER.format('survey')})\n"
                      "  Recommended: triage #796 as `ready-for-agent` for proposals 1 and 2.\n"
                      "  Recommended: merge PR #5.\n"
                      f"- 2: [grill] 2 decisions. [grill thread]({WORKER.format('grill')})\n"
                      "  Recommended: choose SQLite.\n"
                      "- 3: Approve the release.\n  Recommended: Ship it.\n", self.ok("waiting"))
        # The worker of a scientific task keeps the scientific detail; the lead keeps only its link.
        self.ok("task", "add", "dock", "Dock the ligands", "--scientific")
        self.ok("task", "start", "dock", WORKER.format("dock"))
        for args in (("wait", "--task", "dock"), ("task", "verified", "dock", "--no-pr")):
            with self.subTest(args=args):
                self.refused(*args, "--decisions", "1", "--recommend", "run the docking",
                             reason="dock is scientific: its worker item takes no --recommend")
        # An older script reads "recommend" as one text: a worker item keeps its lines in a field of its own.
        items = json.loads(self.state_text())["items"]
        self.assertEqual([(item["recommend"], item.get("recommend_lines")) for item in items],
                         [(None, ["triage #796 as `ready-for-agent` for proposals 1 and 2.", "merge PR #5"]),
                          (None, ["choose SQLite"]), ("Ship it", None)])

    def test_task_verified_records_the_decisions_of_the_report(self) -> None:
        # The script cannot read a report, so the lead gives the count of its numbered decisions (#567).
        self.ok("init", "demo")
        self.ok("outcome", "Report the status.")
        for name in ("survey", "audit"):
            self.ok("task", "add", name, f"Title of {name}")
            self.ok("task", "start", name, WORKER.format(name))
        self.refused("task", "verified", "survey", reason="task verified needs --decisions N: the number of "
                     "decisions that its report numbers for the user, or 0")
        self.refused("task", "verified", "survey", "--decisions", "-1", reason="the number of decisions is "
                     "0 or more")
        self.refused("task", "verified", "survey", "audit", "--decisions", "2",
                     reason="a count above 0 takes one task name")
        # The decisions wait on the user, so the worker keeps its pin, and T3 does not settle it (#679).
        self.assertEqual(before_list(self.ok("task", "verified", "survey", "--decisions", "2", "--no-pr")),
                         f"survey is verified. {NO_TIME} Item 1 added: [survey] 2 decisions. "
                         f"[survey thread]({WORKER.format('survey')}) Keep its worker pinned while item 1 waits on "
                         "the user: done of the last waiting item tells you to unpin it.")
        self.assertEqual(self.ok("task", "verified", "audit", "--decisions", "0", "--no-pr").strip(),
                         f"audit is verified. {NO_TIME} Unpin its worker {WORKER.format('audit')} with "
                         "t3_thread_organize.")
        self.assertEqual([(event["task"], event["decisions"]) for event in self.events()
                          if event["command"] == "task verified"], [("survey", 2), ("audit", 0)])
        view = self.ok("show")
        self.assertNotIn("Unpin and settle the worker of survey", view)
        self.assertIn("- Unpin and settle the worker of audit", view)
        self.refused("task", "settled", "survey", "audit",
                     reason="item 1 of survey waits on the user; settle its worker after done 1")
        self.ok("task", "settled", "audit")
        view = self.ok("show")
        # Only the user ends the item: no due line offers done, and finish waits for it.
        self.assertNotIn("Run done 1", view)
        self.assertTrue(json.loads(self.state_text())["items"][0]["from_report"])
        self.assertNotIn("run t3_project_lead.py finish", view)
        self.assertIn(f"- 1: [survey] 2 decisions. [survey thread]({WORKER.format('survey')})", view)
        self.refused("finish", reason="items that wait: 1")
        self.assertEqual(before_list(self.ok("done", "1")),
                         "Item 1 is done. Nothing of survey waits on the user: unpin its worker "
                         f"{WORKER.format('survey')} with t3_thread_organize.")
        self.assertIn("- Unpin and settle the worker of survey", self.ok("show"))
        self.ok("task", "settled", "survey")
        self.assertIn(FINISH_LINE, self.ok("show"))

    def test_a_worker_keeps_its_pin_while_an_item_of_its_task_waits(self) -> None:
        # T3 settles an unpinned worker, also while its task waits on the user (#679).
        self.ok("init", "demo")
        for name in ("a", "b"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name))
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        # New decisions of a verified task: the lead pins its worker again, and unsettles it first.
        pin = (" Pin the worker of a again with t3_thread_organize; when it is settled, unsettle it first.")
        self.assertTrue(before_list(self.ok("wait", "--task", "a", "--decisions", "1")).endswith(pin))
        # The worker is pinned already while an item waits.
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "a", "--decisions", "2"))
        # An --answer-in item for the worker waits on the user too.
        self.ok("wait", "Delete the cache: rm -r /data/cache", "--answer-in", WORKER.format("a"))
        self.ok("task", "verified", "b", "--decisions", "0", "--no-pr")
        view = self.ok("show")
        self.assertNotIn("Unpin and settle the worker of a", view)
        self.refused("task", "settled", "a",
                     reason="items 1, 2, 3 of a wait on the user; settle its worker after done 1 2 3")
        self.refused("wait", "--settles", "a", reason="items 1, 2, 3 of a wait on the user")
        self.assertEqual(before_list(self.ok("done", "1", "3")), "Item 1 is done. Item 3 is done.")
        self.assertEqual(before_list(self.ok("done", "2")),
                         "Item 2 is done. Nothing of a waits on the user: unpin its worker "
                         f"{WORKER.format('a')} with t3_thread_organize.")
        self.ok("task", "settled", "a")
        # A settled task: the lead unsettles and pins its worker, and settles it again when nothing waits.
        self.assertTrue(before_list(self.ok("wait", "--task", "a", "--decisions", "1")).endswith(pin))
        self.assertEqual(before_list(self.ok("done", "4")),
                         "Item 4 is done. Nothing of a waits on the user: unpin and settle its worker "
                         f"{WORKER.format('a')} again.")
        # A done item of a running task leaves its worker pinned.
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format("c"))
        self.ok("wait", "--task", "c", "--decisions", "1")
        self.assertEqual(before_list(self.ok("done", "5")), "Item 5 is done.")
        # A cancel ends the wait: the lead unpinned and settled the worker at the cancel.
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", WORKER.format("d"))
        self.ok("wait", "--task", "d", "--decisions", "1")
        self.ok("task", "cancel", "d")
        self.ok("task", "settled", "d")
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "d", "--decisions", "1"))
        self.assertEqual(before_list(self.ok("done", "6", "7")), "Item 6 is done. Item 7 is done.")

    def test_a_talk_task_keeps_its_worker_pinned_until_the_user_ends_the_talk(self) -> None:
        # The user still talks with the worker of a talk task, such as an explainer, after its report (#854):
        # T3 settles an unpinned worker at the end of each turn.
        self.ok("init", "demo")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.ok("task", "add", "audit", "Audit the hooks")
        for name in ("explain", "audit"):
            self.ok("task", "start", name, WORKER.format(name))
        self.assertEqual(before_list(self.ok("task", "verified", "explain", "--decisions", "0", "--no-pr")),
                         f"explain is verified. {NO_TIME} Item 1 added: [explain] Talk with the worker in its "
                         f"thread; tell me when you are done. [explain thread]({WORKER.format('explain')}) Keep "
                         "its worker pinned while item 1 waits on the user: done of the last waiting item tells "
                         "you to unpin it.")
        # A task without --talk keeps its unpin line.
        self.assertEqual(self.ok("task", "verified", "audit", "--decisions", "0", "--no-pr").strip(),
                         f"audit is verified. {NO_TIME} Unpin its worker {WORKER.format('audit')} with "
                         "t3_thread_organize.")
        view = self.ok("show")
        # Only the user ends the talk: no due line offers done for it or settles its worker.
        self.assertNotIn("Run done 1", view)
        self.assertNotIn("Unpin and settle the worker of explain", view)
        self.assertIn("- Unpin and settle the worker of audit", view)
        self.refused("task", "settled", "explain",
                     reason="item 1 of explain waits on the user; settle its worker after done 1")
        self.assertEqual(before_list(self.ok("done", "1")),
                         "Item 1 is done. Nothing of explain waits on the user: unpin its worker "
                         f"{WORKER.format('explain')} with t3_thread_organize.")
        self.assertIn("- Unpin and settle the worker of explain", self.ok("show"))

    def test_the_decisions_of_a_talk_task_do_not_end_the_talk(self) -> None:
        # Done of the decisions item leaves the talk item, so the worker keeps its pin (#854).
        self.ok("init", "demo")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.assertIn("- explain (batch 1) planned: Explain the lead skill. The user talks with its worker.",
                      self.ok("show"))
        self.ok("task", "start", "explain", WORKER.format("explain"))
        output = before_list(self.ok("task", "verified", "explain", "--decisions", "1", "--no-pr"))
        self.assertIn(f"Item 1 added: [explain] 1 decision. [explain thread]({WORKER.format('explain')}) Item 2 "
                      "added: [explain] Talk with the worker in its thread; tell me when you are done.", output)
        self.assertNotIn("Unpin", output)
        self.assertTrue(output.endswith("Keep its worker pinned while items 1, 2 wait on the user: done of the last "
                                        "waiting item tells you to unpin it."))
        self.assertEqual([event.get("talk") for event in self.events() if event["command"] == "task add"], [True])
        self.assertEqual(before_list(self.ok("done", "1")), "Item 1 is done.")
        self.assertEqual(before_list(self.ok("done", "2")),
                         "Item 2 is done. Nothing of explain waits on the user: unpin its worker "
                         f"{WORKER.format('explain')} with t3_thread_organize.")

    def test_a_reused_worker_thread_keeps_its_pin_while_an_item_of_an_earlier_task_waits(self) -> None:
        # A pin belongs to the thread, and a later task can reuse the worker of a verified task (#602, #679).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        thread = WORKER.format("w")
        self.ok("task", "start", "a", thread)
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("task", "start", "b", thread)
        # b runs on the thread, so the thread is pinned already.
        self.assertNotIn("Pin the worker", self.ok("wait", "--task", "a", "--decisions", "1"))
        output = words(self.ok("task", "verified", "b", "--decisions", "0", "--no-pr"))
        self.assertNotIn("Unpin", output)
        self.assertIn("Keep its worker pinned while item 1 waits on the user: done of the last waiting item tells "
                      "you to unpin it.", output)
        self.assertNotIn("Unpin and settle the worker of", self.ok("show"))
        self.refused("task", "settled", "b", reason="item 1 of b waits on the user")
        # The line of a failed start offers no thread that waits on the user as an idle worker.
        self.ok("task", "start-failed", "c")
        self.assertIn("none: tell the user", words(self.ok("dispatch")))
        self.assertEqual(before_list(self.ok("done", "1")), "Item 1 is done. Nothing of a waits on the user: unpin its "
                         f"worker {thread} with t3_thread_organize.")
        self.assertIn(f"[idle worker 1]({thread})", self.ok("dispatch"))

    def reuse_waits(self, thread: str, earlier: str, waiting: str, numbers: str) -> None:
        """Check that task start and task worker refuse `thread` while the items `waiting` wait on the user in it,
        and that task start takes it after done of `numbers` (#868)."""
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", WORKER.format("d"))
        for command, name in (("start", "c"), ("worker", "d")):
            self.refused("task", command, name, thread,
                         reason=f"{thread} waits on the user for {waiting}; give {name} to an idle worker or a new "
                                f"thread, or reuse the thread after done {numbers}")
        # The refused task worker takes no thread, so the earlier task is not settled.
        self.assertEqual(self.task(earlier)["state"], "verified")
        self.ok("done", *numbers.split())
        self.ok("task", "start", "c", thread)
        self.assertEqual(self.task("c")["worker"], thread)

    def test_a_worker_thread_is_not_reused_while_the_user_talks_with_it(self) -> None:
        # task start gave a new task the thread of a talk task, and its brief replaced the user's talk (#868).
        self.ok("init", "demo")
        thread = WORKER.format("explain")
        self.ok("task", "add", "explain", "Explain the lead skill", "--talk")
        self.ok("task", "start", "explain", thread)
        self.ok("task", "verified", "explain", "--decisions", "0", "--no-pr")
        self.reuse_waits(thread, "explain", "item 1", "1")

    def test_a_worker_thread_is_not_reused_while_decisions_of_its_report_wait(self) -> None:
        # task worker settled a verified task whose decisions still waited on the user in its thread (#868).
        self.ok("init", "demo")
        thread = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", thread)
        self.ok("task", "verified", "a", "--decisions", "2", "--no-pr")
        self.reuse_waits(thread, "a", "item 1", "1")

    def test_a_worker_thread_is_not_reused_while_an_answer_in_item_waits_in_it(self) -> None:
        self.ok("init", "demo")
        thread = WORKER.format("a")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", thread)
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("wait", "Delete the cache: rm -r /data/cache", "--answer-in", thread)
        self.ok("wait", "Restart the server: launchctl kickstart gui/501/demo", "--answer-in", f"[a]({thread})")
        self.reuse_waits(thread, "a", "items 1, 2", "1 2")

    def test_the_due_line_of_a_check_names_the_count_of_decisions(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "add", "chk", "Check a", "--kind", "check", "--of", "a")
        self.ok("task", "start", "chk", WORKER.format("chk"))
        self.ok("task", "verified", "chk", "--decisions", "0", "--no-pr")
        # task verified refuses a running task with no recorded PR, so the line names both ways (#631).
        self.assertIn("- Check chk is verified: run task verified a --decisions <N> when its verdict passes. "
                      "Record its PRs first with task pr and task merged, or add --no-pr when it makes no PR.",
                      words(self.ok("show")))
        self.ok("task", "pr", "a", "5")
        self.assertIn("- Check chk is verified: run task verified a --decisions <N> when its verdict passes.\n",
                      self.ok("show"))

    def test_a_panel_check_of_a_waiting_plan_verifies_no_other_task(self) -> None:
        # The verify step adds the panel check of a plan that waits on the user as a task of no kind, and gives
        # its findings to the user (#718).
        self.ok("init", "demo")
        self.ok("task", "add", "w", "Task w")
        self.ok("task", "start", "w", WORKER.format("w"))
        self.ok("wait", "--task", "w", "--decisions", "1")
        self.ok("task", "add", "panel-w", "Panel check of the plan of w")
        self.ok("task", "start", "panel-w", WORKER.format("panel-w"))
        output = words(self.ok("task", "verified", "panel-w", "--no-pr", "--decisions", "1"))
        self.assertIn("Item 2 added", output)
        self.assertIn("Keep its worker pinned while item 2 waits on the user", output)
        self.assertIn(WORKER.format("panel-w"), self.ok("waiting"))
        self.assertNotIn("run task verified w", words(self.ok("show")))
        # When the user answers the worker, the lead ends both items.
        self.ok("done", "1", "2")
        self.assertNotIn(WORKER.format("panel-w"), self.ok("waiting"))

    def test_wait_records_the_decisions_of_a_finished_worker(self) -> None:
        # A lead that records a finished worker's decisions late still points to its thread (#567).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "start", "b", WORKER.format("b"))
        self.ok("task", "verified", "a", "b", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a")
        self.assertIn(f"Item 1 added: [a] 2 decisions. [a thread]({WORKER.format('a')})",
                      self.ok("wait", "--task", "a", "--decisions", "2"))
        self.ok("wait", "--task", "b", "--decisions", "1")
        view = self.ok("show")
        self.assertNotIn("Run done", view)
        self.assertIn(f"- 2: [b] 1 decision. [b thread]({WORKER.format('b')})", view)
        self.ok("task", "add", "c", "Task c")
        self.refused("wait", "--task", "c", "--decisions", "1", reason="c has no worker; add the item "
                     "without --task")

    def test_the_view_hides_settled_tasks_and_counts_closed_out_tasks(self) -> None:
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.merged_task("b", "6")
        # b waits on the user, so it stays verified until the close-out closes it out.
        self.ok("wait", "--task", "b", "--decisions", "1")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", WORKER.format(9))
        self.ok("task", "verified", "close-1", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "c", "Task c", "--batch", "2")
        self.ok("task", "start", "c", WORKER.format(3))
        view = self.ok("show")
        self.assertNotIn("- a (", view)
        self.assertNotIn("- b (", view)
        self.assertIn("Closed out, worker not settled: 1 task.", view)
        self.assertIn("- c (batch 2) running, 0 min, 0 min of it waiting on the user: Task c. Worker: "
                      f"[c thread]({WORKER.format(3)})\n", view)
        self.assertRegex(view, r"Now: " + UTC.pattern)

    def test_due_lines_name_the_next_mechanical_steps(self) -> None:
        self.ok("init", "demo")
        # A lead finishes only after the user named the work (#545).
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Title of a")
        self.ok("task", "start", "a", WORKER.format("a"))
        # The worker waits on the user while it runs, as the answer step records.
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("task", "pr", "a", "5")
        self.ok("task", "merged", "a", "5", "abcdef1")
        self.ok("task", "verified", "a", "--decisions", "0")
        view = self.ok("show")
        self.assertIn("- Batch 1: every task is verified; merged PRs #5. Run t3_project_lead.py "
                      "closeout.", view)
        self.assertIn("- Item 1: task a is verified. Run done 1, or keep it.", view)
        closeout = self.ok("closeout")
        self.assertIn("Workers: " + WORKER.format("a"), closeout)
        self.assertIn("Merged PRs in merge order: #5", closeout)
        self.assertIn(f"History: {self.folder() / 'events.jsonl'}", closeout)
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", WORKER.format(9))
        self.ok("task", "verified", "close-1", "--decisions", "0", "--no-pr")
        view = self.ok("show")
        # Item 1 of a still waits, so its worker keeps its pin, and no due line settles it (#679).
        self.assertNotIn("Unpin and settle the worker of a,", view)
        self.assertIn(f"- Unpin and settle the worker of close-1, then run task settled close-1: "
                      f"[close-1 thread]({WORKER.format(9)})", view)
        self.ok("done", "1")
        self.assertIn(f"- Unpin and settle the worker of a, then run task settled a: [a thread]({WORKER.format('a')})",
                      self.ok("show"))
        self.ok("task", "settled", "a")
        self.ok("task", "settled", "close-1")
        self.assertIn(FINISH_LINE,
                      self.ok("show"))

    def test_a_state_without_an_outcome_names_the_discover_step(self) -> None:
        # A wake after the discovery worker reports leads to the discover step (#545).
        due = "- No outcome yet: run t3_project_lead.py discover."
        # After the report, only the user starts the work: no second discovery.
        done = ("- No outcome yet, and discover is verified: start no second discovery. Wait until the user "
                "names the work.")
        self.ok("init", "demo")
        self.assertIn(due, self.ok("start"))
        self.ok("task", "add", "discover", "Discover open work")
        self.ok("task", "start", "discover", WORKER.format(1))
        self.assertIn(due, self.ok("show"))
        self.ok("task", "verified", "discover", "--decisions", "0", "--no-pr")
        view = self.ok("start")
        self.assertIn(done, view)
        self.assertNotIn(due, view)
        self.ok("task", "settled", "discover")
        # A settled discovery task does not finish a lead whose user has not named the work.
        view = self.ok("start")
        self.assertIn(done, view)
        self.assertNotIn("run t3_project_lead.py finish", view)
        self.ok("outcome", "Fix the audit themes.")
        view = self.ok("start")
        self.assertNotIn("No outcome yet", view)
        self.assertIn(FINISH_LINE, view)

    def test_merge_order_follows_the_merge_times(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1))
        self.ok("task", "pr", "a", "9")
        self.ok("task", "pr", "a", "3")
        self.ok("task", "merged", "a", "9", "abcdef1")
        state = json.loads(self.state_text())
        state["tasks"][0]["prs"][0]["merged"] = "2026-01-01T00:00:00Z"
        (self.folder() / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.ok("task", "merged", "a", "3", "abcdef2")
        self.ok("task", "verified", "a", "--decisions", "0")
        self.assertIn("Merged PRs in merge order: #9, #3", self.ok("closeout"))

    def package_line(self, order: str, first: str, task: str) -> str:
        """Return the due line of the merge order of the package dev-skills (#660), whose first PR `first` is
        of `task`."""
        return (f"- Merge order of dev-skills: {order}. Resume only the worker of {first}, "
                f"[{task} thread]({WORKER.format(task)}), to merge; the others do not rebase until their turn. "
                f"{REBASE_CHECKS} For a PR that cannot merge now, run task later <name> <number>.")

    def test_the_open_prs_of_one_package_merge_in_the_order_recorded(self) -> None:
        # Each merge of a PR that raises a package version made the other PRs of that package conflict, and
        # each of them rebased and ran CI again (#660).
        self.ok("init", "demo")
        for name in ("a", "b", "c", "d"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name))
        self.assertEqual(self.ok("task", "pr", "a", "5", "--package", "dev-skills").strip(),
                         "a: PR #5 is open. Merge order of dev-skills: #5 (a).")
        self.assertEqual(self.events()[-1]["package"], "dev-skills")
        # A package with one open PR has no merge-order line.
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "pr", "b", "7", "--package", "dev-skills").strip(),
                         "b: PR #7 is open. Merge order of dev-skills: #5 (a), #7 (b).")
        # PRs without --package have no merge order.
        self.assertEqual(self.ok("task", "pr", "c", "9").strip(), "c: PR #9 is open.")
        self.ok("task", "pr", "d", "11")
        self.assertEqual([pr for task in ("a", "b", "c") for pr in self.task(task)["prs"]], [
            {"number": 5, "commit": None, "merged": None, "package": "dev-skills", "place": 1},
            {"number": 7, "commit": None, "merged": None, "package": "dev-skills", "place": 2},
            {"number": 9, "commit": None, "merged": None}])
        self.assertEqual(json.loads(self.state_text())["next_place"], 3)
        view = self.ok("show")
        self.assertIn(f"\n{self.package_line('#5 (a), #7 (b)', '#5', 'a')}\n", view)
        self.assertEqual(view.count("Merge order of"), 1)
        self.refused("task", "pr", "c", "13", "--package", "two words",
                     reason="a package name has letters, digits, and . _ @ / -, at most 64 characters")
        self.assertEqual(self.ok("task", "merged", "a", "5", "abcdef1").strip(),
                         "a: PR #5 merged; the task is merged. Next in the merge order of dev-skills: #7 (b). Resume "
                         f"only its worker, [b thread]({WORKER.format('b')}), to rebase once and merge; the others "
                         f"wait. {REBASE_CHECKS}")
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "merged", "b", "7", "abcdef2").strip(), "b: PR #7 merged; the task is merged.")
        self.assertEqual(self.ok("task", "merged", "c", "9", "abcdef3").strip(), "c: PR #9 merged; the task is merged.")

    def test_task_later_moves_an_open_pr_to_the_end_of_its_merge_order(self) -> None:
        # A PR that cannot merge now, such as one that waits on the user, lets the next PR merge (#660).
        self.ok("init", "demo")
        for name in ("a", "b", "c", "d"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name))
        for name, number in (("a", "5"), ("b", "7"), ("c", "9")):
            self.ok("task", "pr", name, number, "--package", "dev-skills")
        self.ok("task", "pr", "d", "11")
        self.assertEqual(self.ok("task", "later", "a", "5").strip(),
                         "PR #5 is last in the merge order of dev-skills: #7 (b), #9 (c), #5 (a).")
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("command", "task", "pr", "package", "to")},
                         {"command": "task later", "task": "a", "pr": 5, "package": "dev-skills", "to": "last"})
        self.assertIn(f"\n{self.package_line('#7 (b), #9 (c), #5 (a)', '#7', 'b')}\n", self.ok("show"))
        self.refused("task", "later", "d", "11", reason="PR #11 has no package, so it has no merge order; add it "
                                                         "with task pr d 11 --package <name>")
        # A PR recorded without a package joins the end of the merge order.
        self.assertEqual(self.ok("task", "pr", "d", "11", "--package", "dev-skills").strip(),
                         "d: PR #11 is in the merge order of dev-skills: #7 (b), #9 (c), #5 (a), #11 (d).")
        self.refused("task", "pr", "d", "11", "--package", "dev-skills", reason="not a new positive PR number")
        self.refused("task", "pr", "d", "11", reason="not a new positive PR number")
        self.refused("task", "later", "a", "6", reason="PR #6 is not an open PR of a")
        self.refused("task", "later", "missing", "5", reason="no task named missing")
        self.assertIn("Next in the merge order of dev-skills: #9 (c).", self.ok("task", "merged", "b", "7", "abcdef1"))
        self.refused("task", "later", "b", "7", reason="PR #7 is not an open PR of b")

    def test_a_pr_of_a_cancelled_task_has_no_place_in_the_merge_order(self) -> None:
        self.ok("init", "demo")
        for name, number in (("a", "5"), ("b", "7"), ("c", "9")):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name))
            self.ok("task", "pr", name, number, "--package", "dev-skills")
        self.ok("task", "cancel", "a")
        self.assertIn(f"\n{self.package_line('#7 (b), #9 (c)', '#7', 'b')}\n", self.ok("show"))
        self.refused("task", "later", "a", "5", reason="PR #5 is not an open PR of a")
        self.ok("task", "cancel", "b")
        self.assertNotIn("Merge order of", self.ok("show"))
        self.assertEqual(self.ok("task", "merged", "c", "9", "abcdef1").strip(), "c: PR #9 merged; the task is merged.")

    def test_a_replaced_worker_is_named_once_to_settle(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format(1))
        # T3 settles a worker that is not pinned when its turn ends (#668).
        output = self.ok("task", "worker", "a", WORKER.format(2))
        self.assertEqual(output.strip(), "a has a new worker: pin it with t3_thread_organize. Unpin and settle the "
                                         f"replaced worker now: {WORKER.format(1)}")
        self.assertEqual(self.task("a")["worker"], WORKER.format(2))
        self.assertNotIn(WORKER.format(1), self.ok("show"))

    def test_the_lead_pins_each_worker_and_unpins_it_when_its_wait_ends(self) -> None:
        # T3 Code settles a delegated worker when its turn ends, also while it waits on the user, unless the
        # thread is pinned (#668).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.assertEqual(self.ok("task", "start", "a", WORKER.format("a")).strip(),
                         "a is running. Pin its worker with t3_thread_organize.")
        self.ok("task", "start", "b", WORKER.format("b"))
        # The pin comes before the note of a new thread after a failed start.
        self.ok("task", "start-failed", "c")
        output = words(self.ok("task", "start", "c", WORKER.format("c")))
        self.assertTrue(output.startswith("c is running. Pin its worker with t3_thread_organize. The failed thread "
                                          "start stays open until "), output)
        self.assertEqual(self.ok("task", "verified", "a", "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize.")
        self.assertEqual(self.ok("task", "cancel", "b").strip(),
                         f"b is cancelled. Unpin and settle its worker: {WORKER.format('b')}")
        self.ok("task", "cancel", "c")
        # An open failed start keeps the idle worker a unsettled (#602), so close it first.
        self.age_start_trial(minutes=11)
        view = self.ok("show")
        for name in ("a", "b", "c"):
            with self.subTest(name=name):
                self.assertIn(f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                              f"[{name} thread]({WORKER.format(name)})\n", view)

    def test_pause_resume_and_cancel(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "pause", "a")
        paused = "- Paused: a. Run task resume <name>... to plan them again, or task cancel <name>."
        # start gives only the count, so that its output does not grow with the paused tasks (#707); show names
        # them.
        self.assertIn("- Paused: 1 task; show lists it. Run task resume <name>... to plan them again, or task "
                      "cancel <name>.", self.ok("start"))
        view = self.ok("show")
        self.assertIn("- a (batch 1) paused: Task a.", view)
        self.assertIn(paused, view)
        self.ok("task", "add", "p", "Task p")
        self.ok("task", "pause", "p")
        self.assertIn("- Paused: 2 tasks; show lists them. Run task resume", self.ok("start"))
        self.assertIn("- Paused: a, p. Run task resume", self.ok("show"))
        self.ok("task", "cancel", "p")
        self.ok("task", "settled", "p")
        self.refused("task", "start", "a", WORKER.format(1), reason="a is paused")
        self.ok("task", "resume", "a")
        self.assertNotIn(paused, self.ok("show"))
        self.assertIn("It has no worker: run task settled a.", self.ok("task", "cancel", "a"))
        self.assertEqual(self.task("a")["state"], "cancelled")
        self.assertIn("- a has no worker: run task settled a.", self.ok("show"))
        self.ok("task", "settled", "a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format(2))
        self.ok("task", "cancel", "b")
        self.assertIn(f"- Unpin and settle the worker of b, then run task settled b: [b thread]({WORKER.format(2)})",
                      self.ok("show"))
        self.ok("task", "settled", "b")

    def test_start_prints_a_compact_view_that_does_not_grow(self) -> None:
        # The start view keeps the running and pr-open tasks, the due lines, and the waiting list, and
        # counts the other tasks and the decisions on one line (#555).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "run", "Running task")
        self.ok("task", "start", "run", WORKER.format("run"))
        self.ok("task", "add", "pr", "Task with a PR")
        self.ok("task", "start", "pr", WORKER.format("pr"))
        self.ok("task", "pr", "pr", "4")
        self.ok("task", "add", "next", "Ready task", "--batch", "1")
        self.ok("wait", "Approve the release?")
        # The first start after init prints the fixed lead steps (#603); later ones print one line instead.
        self.ok("start")
        before = self.ok("start").splitlines()
        for index in range(10):
            self.merged_task(f"v{index}", str(10 + index))
            self.ok("decision", "add", f"Decision {index}.")
        after = self.ok("start").splitlines()
        self.assertEqual(len(after), len(before))
        view = "\n".join(after)
        # Each running or pr-open task is one compact line, without its title or worker link (#842).
        self.assertRegex(view, r"\n- run \(batch 1\) running, \d+ min, \d+ min of it waiting on the user\.\n")
        self.assertRegex(view, r"\n- pr \(batch 1\) pr-open, \d+ min, \d+ min of it waiting on the user\. PRs: #4 "
                               r"open\.\n")
        self.assertIn("\nOther tasks: 1 planned, 10 verified. Decisions: 10. Run show to list them.\n", view)
        self.assertIn("\n- next is ready to start: run t3_project_lead.py dispatch for it now.\n", view)
        self.assertTrue(view.endswith("\n\nWaiting on you (1):\n- 1: Approve the release?"))
        # A task line, not the bare name: the view also prints the random temporary path (#591).
        self.assertNotRegex(view, r"(?m)^- v\d \(")
        self.assertNotIn("Decision 0", view)
        # show still lists every task and decision.
        full = self.ok("show")
        for index in range(10):
            with self.subTest(index=index):
                self.assertIn(f"- v{index} (batch 1) verified, 0 min, 0 min of it waiting on the user: Title of "
                              f"v{index}.", full)
                self.assertIn(f"- D{index + 1} Decision {index}.", full)
        self.assertIn("- next (batch 1) planned: Ready task.", full)

    def test_start_prints_compact_task_lines_and_report_prints_the_worker_links(self) -> None:
        # Each start printed each running task with its title and worker link, and a long lead session compacted
        # often (#842). start prints one compact line for each running or pr-open task, report prints the Running
        # lines with the worker links, and show keeps the full lines.
        self.fake_gh({900 + index: gh_issue(900 + index, f"Issue {900 + index}") for index in range(10)})
        self.ok("init", "demo")
        self.ok("outcome", "Ship each fix of the batch with CI green.")
        tasks = {}
        for index in range(10):
            name, link = f"fix-{index}", LONG_WORKER.format(index)
            # The last task checks the first one; each other odd task has an open PR.
            kind = ["--kind", "check", "--of", "fix-0"] if index == 9 else []
            self.ok("task", "add", name, f"Fix #{900 + index}: the lead script prints a short line for each "
                    "running task, and the report step prints the worker links of the running tasks.",
                    "--issue", str(900 + index), *kind)
            self.ok("task", "start", name, link, "--branch", f"t3/fix-lead-output-{index}")
            task_state = "running"
            if index % 2 and not kind:
                self.ok("task", "pr", name, str(950 + index))
                task_state = "pr-open"
            tasks[name] = (link, task_state, index)
            self.ok("wait", "--task", name, "--decisions", "2",
                    "--recommend", f"approve the merge of the PR of {name} with its full head SHA")
        self.ok("start")
        # The lead's hook writes the stamp before each start call (#707), so its start prints no hook check.
        LEAD.write_hook_stamp(str(self.folder()))
        view = self.ok("start")
        lines = view.splitlines()
        # The size leaves out the two lines that hold the paths of this machine: the script and the lead folder.
        size = sum(len(line.encode()) + 1 for line in lines if not line.startswith(("Steps: ", "Lead state: ")))
        self.assertLessEqual(size, START_BYTE_LIMIT, view)
        self.assertIn("Running and pr-open tasks (report prints their worker links):", lines)
        self.assertIn("- fix-0 (batch 1) running, 0 min, 0 min of it waiting on the user. Issues: #900. "
                      "Branch: t3/fix-lead-output-0.", lines)
        self.assertIn("- fix-1 (batch 1) pr-open, 0 min, 0 min of it waiting on the user. Issues: #901. "
                      "PRs: #951 open. Branch: t3/fix-lead-output-1.", lines)
        self.assertIn("- fix-9 (batch 1, check of fix-0) running, 0 min, 0 min of it waiting on the user. Issues: "
                      "#909. Branch: t3/fix-lead-output-9.", lines)
        report = self.ok("report").splitlines()
        full = self.ok("show")
        for name, (link, task_state, index) in tasks.items():
            with self.subTest(name=name):
                (line,) = [line for line in lines if line.startswith(f"- {name} (")]
                self.assertNotIn("t3-thread://", line)
                self.assertIn(f"- {name} {task_state}: [{name} thread]({link})", report)
                self.assertIn(f" Branch: t3/fix-lead-output-{index}. Worker: [{name} thread]({link})\n", full)
        # The Running lines come before the waiting list, which ends the report as before.
        self.assertLess(report.index("Running:"), report.index("Waiting on you (10):"))

    def test_several_arguments_change_under_one_lock(self) -> None:
        # done and the task state commands take one or more arguments, with one event each (#555).
        self.ok("init", "demo")
        for name in ("a", "b", "c"):
            self.ok("task", "add", name, f"Task {name}")
        self.ok("wait", "First?")
        self.ok("wait", "Second?")
        self.ok("wait", "Third?")
        # One list follows the messages of all the arguments (#796).
        self.assertEqual(self.ok("done", "1", "3").splitlines(), ["Item 1 is done. Item 3 is done.", "",
                                                                  "Waiting on you (1):", "- 2: Second?"])
        self.assertEqual([item["number"] for item in json.loads(self.state_text())["items"]], [2])
        self.assertEqual(self.ok("task", "pause", "a", "b").strip(), "a is paused. b is paused.")
        self.ok("task", "resume", "a", "b")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "start", "b", WORKER.format("b"))
        self.assertEqual(self.ok("task", "verified", "a", "b", "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"b is verified. {NO_TIME} Unpin its worker {WORKER.format('b')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")
        self.ok("task", "start", "c", WORKER.format("c"))
        self.ok("task", "verified", "c", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "a", "b")
        self.assertEqual([self.task(name)["state"] for name in ("a", "b", "c")], ["settled", "settled", "verified"])
        changes = [(event["command"], event.get("task", event.get("item"))) for event in self.events()
                   if event["command"] in ("done", "task pause", "task resume", "task verified", "task settled")]
        self.assertEqual(changes, [("done", 1), ("done", 3), ("task pause", "a"), ("task pause", "b"),
                                   ("task resume", "a"), ("task resume", "b"), ("task verified", "a"),
                                   ("task verified", "b"), ("task verified", "c"), ("task settled", "a"),
                                   ("task settled", "b")])

    def test_a_refused_argument_of_several_changes_nothing(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format("b"))
        self.ok("wait", "First?")
        self.refused("done", "1", "9", reason="no waiting item 9")
        self.refused("task", "pause", "a", "missing", reason="no task named missing")
        self.refused("task", "pause", "a", "b", reason="b is running; task pause needs planned")
        self.refused("task", "verified", "b", "a", "--decisions", "0", "--no-pr", reason="a is planned")
        self.refused("task", "settled", "b", "a", reason="b is running")
        self.assertEqual(self.task("a")["state"], "planned")

    def test_task_verified_names_each_ready_task_once(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "add", "c", "Task c", "--after", "a", "--after", "b")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "start", "b", WORKER.format("b"))
        self.assertEqual(self.ok("task", "verified", "a", "b", "--decisions", "0", "--no-pr").strip(),
                         f"a is verified. {NO_TIME} Unpin its worker {WORKER.format('a')} with t3_thread_organize. "
                         f"b is verified. {NO_TIME} Unpin its worker {WORKER.format('b')} with t3_thread_organize. "
                         "c is ready to start: run t3_project_lead.py dispatch for it now.")

    def test_a_worker_records_its_worktree(self) -> None:
        # The close-out reads the sessions of each worktree, also of a replaced worker (#556).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.assertEqual(self.task("a")["worktrees"], [])
        for path in ("relative/path", "/two\nlines", "/" + "x" * 600):
            with self.subTest(path=path):
                self.refused("task", "start", "a", WORKER.format(1), "--worktree", path,
                             reason="the worktree must be an absolute path of at most 600 characters on one line")
        self.ok("task", "start", "a", WORKER.format(1), "--worktree", "/wt/a1")
        self.assertEqual(self.events()[-1]["worktree"], "/wt/a1")
        self.ok("task", "worker", "a", WORKER.format(2))
        self.ok("task", "worker", "a", WORKER.format(3), "--worktree", "/wt/a3")
        self.refused("task", "worker", "a", WORKER.format(4), "--worktree", "wt", reason="an absolute path")
        self.assertEqual(self.task("a")["worktrees"], ["/wt/a1", "/wt/a3"])
        self.assertEqual(self.events()[-1]["worktree"], "/wt/a3")

    def test_a_work_task_joins_a_new_batch_after_a_merge(self) -> None:
        # A batch stops growing when its first PR merges (#560).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("task", "pr", "a", "5")
        self.assertIn("Task b added to batch 1.", self.ok("task", "add", "b", "Task b"))
        self.ok("task", "merged", "a", "5", "abcdef1")
        # Check and close-out tasks keep the highest batch.
        self.assertIn("Task k added to batch 1.", self.ok("task", "add", "k", "Check a", "--kind", "check",
                                                         "--of", "a"))
        # --batch with the highest batch, which has a merged PR, still adds to it.
        self.assertIn("Task d added to batch 1.", self.ok("task", "add", "d", "Task d", "--batch", "1"))
        self.assertIn("Task c added to batch 2.", self.ok("task", "add", "c", "Task c"))
        self.assertEqual(self.task("c")["batch"], 2)
        # Batch 2 has no merged PR, so the next work task joins it.
        self.assertIn("Task e added to batch 2.", self.ok("task", "add", "e", "Task e"))

    def test_decisions_are_added_and_dropped_by_id(self) -> None:
        self.ok("init", "demo")
        self.assertIn("D1: decision added.", self.ok("decision", "add", "Squash each merge."))
        self.ok("decision", "add", "Merge one PR at a time.")
        self.ok("decision", "drop", "D1")
        self.refused("decision", "drop", "D1", reason="no decision D1")
        self.assertIn("D3: decision added.", self.ok("decision", "add", "Workers start from master."))
        view = self.ok("show")
        self.assertNotIn("D1 ", view)
        self.assertIn("- D2 Merge one PR at a time.", view)

    def test_a_user_rule_shows_at_the_step_that_makes_it_due(self) -> None:
        # The user's rule of an install after each merge was only a decision; no step printed it, and a context
        # summary dropped it (#786).
        install = "Install the plugins on this Mac after a master update that changes a plugin."
        restart = "The user restarts the Codex sessions after installs: name this step once, and add no wait item."
        branch = "Name the worker's branch."
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        # Without a rule, no output names one.
        for command in ("start", "show"):
            with self.subTest(command=command):
                self.assertNotIn("Rule", self.ok(command))
        self.assertEqual(self.ok("rule", "add", install, "--when", "task-merged").strip(), "R1: rule added.")
        self.assertEqual(self.events()[-1], {"time": self.events()[-1]["time"], "command": "rule add", "rule": "R1",
                                             "when": "task-merged"})
        self.ok("rule", "add", restart, "--when", "start")
        self.ok("rule", "add", branch, "--when", "task-start")
        output = self.ok("start")
        self.assertIn(f"\n- Rule R2: {restart}\n", output)
        self.assertIn("Other tasks: none. Decisions: 0. Rules: 3. Run show to list them.", output)
        self.assertNotIn(install, output)
        self.assertNotIn(branch, output)
        self.ok("task", "add", "a", "Task a")
        output = self.ok("task", "start", "a", WORKER.format("a"))
        self.assertIn(f"\nRule R3: {branch}", output)
        self.assertNotIn(install, output)
        self.assertNotIn(restart, output)
        self.ok("task", "pr", "a", "5")
        output = self.ok("task", "merged", "a", "5", "abcdef1")
        self.assertIn(f"\nRule R1: {install}", output)
        self.assertNotIn(branch, output)
        self.assertNotIn(restart, output)
        self.assertIn(f"Rules:\n- R1 (at task merged) {install}\n- R2 (at start) {restart}\n- R3 (at task start) "
                      f"{branch}\n", self.ok("show"))
        self.assertEqual(self.ok("rule", "drop", "R1").strip(), "Rule R1 dropped.")
        self.refused("rule", "drop", "R1", reason="no rule R1")
        self.refused("rule", "add", "x" * 201, "--when", "start",
                     reason="the rule has 201 characters; the limit is 200")
        self.assertNotEqual(self.run_lead("rule", "add", install).returncode, 0, "a rule without --when")
        self.ok("task", "pr", "a", "6")
        self.assertNotIn(install, self.ok("task", "merged", "a", "6", "abcdef2"))
        self.assertIn("R4: rule added.", self.ok("rule", "add", install, "--when", "task-merged"))

    def test_decision_start_continues_the_numbers_of_the_user(self) -> None:
        # The user numbered the decisions from D76, and the lead added 14 to each ID that the script printed
        # (#642).
        self.ok("init", "demo")
        self.ok("decision", "add", "Squash each merge.")
        self.refused("decision", "start", "0", reason="a decision number is positive")
        self.refused("decision", "start", "1",
                     reason="the next decision is D2; decision start takes 2 or a higher number, so that no two "
                            "decisions, also a dropped one, have the same ID")
        self.assertEqual(self.ok("decision", "start", "76").strip(), "The next decision is D76.")
        self.assertEqual(self.events()[-1], {"time": self.events()[-1]["time"], "command": "decision start",
                                             "next_decision": 76})
        self.assertEqual(self.ok("decision", "add", "Merge one PR at a time.").strip(), "D76: decision added.")
        # A dropped decision keeps its ID: the number only moves forward.
        self.ok("decision", "drop", "D76")
        self.refused("decision", "start", "76", reason="the next decision is D77")
        self.ok("decision", "start", "80")
        self.ok("decision", "add", "Workers start from master.")
        view = self.ok("show")
        self.assertIn("- D1 Squash each merge.\n- D80 Workers start from master.", view)

    def test_decision_add_takes_a_label_only_when_it_is_the_next_id(self) -> None:
        # A lead stored 33 decisions under IDs 14 below the labels at the start of their texts (#614).
        self.ok("init", "demo")
        self.assertEqual(self.ok("decision", "add", "D1: Squash each merge.").strip(), "D1: decision added.")
        self.refused("decision", "add", "D17 Merge one PR at a time.",
                     reason="the decision starts with the label D17, but its ID is D2. Give the text without a "
                            "label, and cite the ID that the script prints. When the user numbers the decisions "
                            "from another number, run decision start <N> first")
        # The label that the ID replaces does not count toward the limit of 200 characters.
        self.ok("decision", "add", "D2 " + "x" * 200)
        for value in ("Dec 5 is the release date.", "D3x is a host."):
            self.ok("decision", "add", value)
        decisions = [(decision["id"], decision["text"]) for decision in json.loads(self.state_text())["decisions"]]
        self.assertEqual(decisions, [("D1", "Squash each merge."), ("D2", "x" * 200),
                                     ("D3", "Dec 5 is the release date."), ("D4", "D3x is a host.")])

    def test_task_and_decision_help_list_each_action(self) -> None:
        # task -h printed only the word "action", so a lead guessed the actions (#613).
        for command, actions in (("task", LEAD.TASK_CHANGES), ("decision", LEAD.DECISION_CHANGES)):
            with self.subTest(command=command):
                result = self.run_lead(command, "-h")
                self.assertEqual(result.returncode, 0, result.stderr)
                for action in actions:
                    self.assertRegex(result.stdout, rf"\n    {re.escape(action)}\s+[a-z]")

    def test_task_add_refuses_a_close_out_for_a_batch_with_an_open_task(self) -> None:
        # task start refused the close-out after the lead had started its worker (#644).
        self.ok("init", "demo")
        self.merged_task("a", "5")
        self.ok("task", "add", "b", "Task b", "--batch", "1")
        self.ok("task", "start", "b", WORKER.format("b"))
        self.refused("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1",
                     reason="batch 1 still has tasks that are not verified or cancelled")
        self.ok("task", "cancel", "b")
        self.ok("task", "settled", "a", "b")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1")

    def merged_task_in_worktree(self, name: str, pr: str, batch: str = "1") -> Path:
        """Run merged_task with a worker in a new linked worktree, and return the worktree path."""
        path = self.worktree(f"wt-{name}")
        self.merged_task(name, pr, batch, worktree=str(path))
        return path

    def cleanup_line(self) -> str:
        """Return the one cleanup line that closeout prints for the close-out brief."""
        (line,) = [line for line in self.ok("closeout").splitlines() if line.startswith("Cleanup line:")]
        return words(line)

    def test_the_lead_settles_a_batch_before_its_close_out_and_names_the_ended_worktrees(self) -> None:
        # R2-1 of #820: the lead settles the workers of a done batch before its close-out. A close-out that ran while
        # each worker was unsettled and pinned could not tell a finished worker from one that still worked (#744).
        self.ok("init", "demo")
        paths = [self.merged_task_in_worktree(name, str(number)) for number, name in enumerate("abc", 5)]
        view = self.ok("show")
        for name in "abc":
            with self.subTest(name=name):
                self.assertIn(f"- Unpin and settle the worker of {name}, then run task settled {name}: "
                              f"[{name} thread]({WORKER.format(name)})\n", view)
        self.assertIn("- Batch 1: every task is verified; merged PRs #5 #6 #7. Settle its workers that the due lines "
                      "below name, then run t3_project_lead.py closeout.", words(view))
        # A list from before the settles would leave out the batch's worktrees, so closeout prints none.
        self.assertIn(SETTLE_FIRST.format("a, b, c"), words(self.ok("closeout")))
        self.ok("task", "settled", "a", "b")
        self.refused("task", "add", "close-1", "Close out batch 1", "--kind", "closeout",
                     reason="batch 1 has a settle due for c: unpin and settle each worker that a due line lists")
        self.ok("task", "settled", "c")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), ENDED + " ".join(map(str, paths)) + '"')

    def test_a_worker_that_waits_on_the_user_keeps_its_worktree(self) -> None:
        # R2-2 of #820: a verified worker whose item waits on the user (#744) has no settle due line, so
        # the close-out may start, and the list leaves out its worktree.
        self.ok("init", "demo")
        self.merged_task_in_worktree("a", "5")
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn("settle the worker of a", self.ok("show"))
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), NO_ENDED)

    def test_a_worktree_that_a_running_task_shares_stays_off_the_list(self) -> None:
        # R2-3 of #820: a worktree that a running task shares stays off the list. b reuses the thread and worktree of a.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format("a"))
        self.assertEqual(self.task("b")["worktrees"], [str(path)])
        self.ok("task", "settled", "a")
        self.assertEqual(self.cleanup_line(), NO_ENDED)

    def test_the_close_out_worktree_is_on_the_next_list_after_its_settle(self) -> None:
        # R2-4 of #820: the close-out worker's own worktree is off its own list, and on the next list after its settle.
        self.ok("init", "demo")
        first = self.merged_task_in_worktree("a", "5")
        self.ok("task", "settled", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        close = self.worktree("wt-close-1")
        self.ok("task", "start", "close-1", WORKER.format("close-1"), "--worktree", str(close))
        self.assertEqual(self.cleanup_line(), ENDED + f'{first}"')
        self.ok("task", "verified", "close-1", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "close-1")
        second = self.merged_task_in_worktree("b", "6", batch="2")
        self.ok("task", "settled", "b")
        self.assertEqual(self.cleanup_line(), ENDED + f'{first} {close} {second}"')
        # R2-9: only a settled worker is never reused.
        self.ok("task", "add", "c", "Task c")
        self.refused("task", "start", "c", WORKER.format("a"),
                     reason=f"{WORKER.format('a')} is the settled worker of a; never reuse a settled worker")

    def test_a_settle_given_to_the_user_keeps_the_worktree_until_done(self) -> None:
        # R2-5 of #820: a settle that T3 refused and the lead gave to the user keeps the worktree off the list
        # until done.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("wait", "T3 refused the settle.", "--settles", "a")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.assertEqual(self.cleanup_line(), NO_ENDED)
        self.ok("done", "1")
        self.assertEqual(self.cleanup_line(), ENDED + f'{path}"')

    def test_a_worker_kept_for_a_failed_start_does_not_hold_the_close_out(self) -> None:
        # R2-6 of #820: while a failed thread start is open, the lead keeps its idle workers for the next tasks
        # (#602), so no due line settles them, and their worktrees stay off the list.
        self.ok("init", "demo")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start-failed", "b")
        idle = f"Idle workers: [idle worker 1]({WORKER.format('a')})."
        view = words(self.ok("start"))
        self.assertNotIn("settle the worker of a", view)
        self.assertIn(idle, view)
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout", "--batch", "1")
        self.ok("task", "start", "close-1", WORKER.format("close-1"))
        self.assertEqual(self.cleanup_line(), NO_ENDED)
        # R2-9: a started close-out removes no worktree of an unsettled worker, so the worker stays idle and
        # takes the next task.
        self.assertIn(idle, words(self.ok("start")))
        self.ok("task", "start", "b", WORKER.format("a"))
        self.assertEqual(self.task("b")["worktrees"], [str(path)])

    def test_the_list_keeps_settled_worktrees_of_earlier_batches_that_git_still_lists(self) -> None:
        # R2-7 of #820: a kept worktree comes back on the next list, and a removed one does not.
        self.ok("init", "demo")
        first = self.merged_task_in_worktree("a", "5")
        gone = self.merged_task_in_worktree("g", "6")
        self.ok("task", "settled", "a", "g")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        self.ok("task", "start", "close-1", WORKER.format("close-1"))
        self.ok("task", "verified", "close-1", "--decisions", "0", "--no-pr")
        self.ok("task", "settled", "close-1")
        subprocess.run(["git", "worktree", "remove", str(gone)], cwd=self.repo, env=self.env, check=True)
        # A task can record its worktree by another path, such as a symbolic link; the list gives Git's path.
        second = self.worktree("wt-b")
        (self.tmp / "link-b").symlink_to(second)
        self.merged_task("b", "7", batch="2", worktree=str(self.tmp / "link-b"))
        self.ok("task", "settled", "b")
        self.assertEqual(self.cleanup_line(), ENDED + f'{first} {second}"')

    def test_a_close_out_started_before_the_settles_lists_none_of_its_worktrees(self) -> None:
        # R2-8 of #820: a close-out that started while the workers of its batch were not settled lists none of them.
        self.ok("init", "demo")
        self.ok("task", "add", "close-1", "Close out batch 1", "--kind", "closeout")
        path = self.merged_task_in_worktree("a", "5")
        self.ok("task", "start", "close-1", WORKER.format("close-1"))
        closeout = words(self.ok("closeout"))
        self.assertIn(SETTLE_FIRST.format("a"), closeout)
        self.assertNotIn("Cleanup line: \"", closeout)
        self.ok("task", "settled", "a")
        self.assertEqual(self.cleanup_line(), ENDED + f'{path}"')

    def test_an_answer_in_item_waits_in_its_own_section_with_its_number(self) -> None:
        # The user answered "1, yes" in the lead thread to a numbered item that asked for a yes in a worker's
        # thread, and the worker's classifier refused each yes that the lead passed on (#611). An answer given
        # elsewhere reaches the worker as an approval relay (#727), and the user names each item by its number
        # (#783): the section keeps the numbers, and the header counts every item.
        self.ok("init", "demo")
        self.ok("wait", "Approve the release")
        link = WORKER.format("w")
        # The item prints the worker link as a Markdown link that T3 opens (#669).
        output = words(before_list(self.ok("wait", "Remove /wt/x: git worktree remove /wt/x", "--answer-in", link)))
        self.assertEqual(output, f"Item 2 added: In [worker thread]({link}): Remove /wt/x: git worktree remove "
                                 "/wt/x. Ask the user to type the answer in that thread. Run done 2 when the worker "
                                 "resumes.")
        # An answer given elsewhere reaches the worker as an approval relay (#727).
        section = "Type in that thread (1): write each answer in the linked worker thread."
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Waiting on you (2):", "- 1: Approve the release.", "", section,
            f"- 2: In [worker thread]({link}): Remove /wt/x: git worktree remove /wt/x."])
        self.assertIn(f"- Item 2 waits for the user's answer in [worker thread]({link}): run done 2 when that worker "
                      "resumes.", words(self.ok("start")))
        for extra in (("--task", "a"), ("--decisions", "1"), ("--link", "https://example.com"), ("--settles", "a")):
            with self.subTest(extra=extra):
                self.refused("wait", "Text", "--answer-in", link, *extra,
                             reason="an --answer-in item takes only a text and --recommend")
        self.refused("wait", "--answer-in", link, reason="an --answer-in item needs a text")
        self.ok("done", "1")
        # With only such items, the header still comes first.
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Waiting on you (1):", "", section, f"- 2: In [worker thread]({link}): Remove /wt/x: git worktree remove "
                                                "/wt/x."])
        self.refused("finish", reason="items that wait: 2")
        self.ok("done", "2")
        self.assertEqual(self.ok("waiting").strip(), "Waiting on you: nothing.")

    def test_each_change_of_the_waiting_items_prints_the_list(self) -> None:
        # Leads edited an earlier list by hand after wait or done, and got the count, the order, or an item wrong
        # (#796). Each command that adds or removes an item prints the list after its own line.
        self.ok("init", "demo")
        link = WORKER.format("x")
        self.assertEqual(self.ok("wait", "Approve the release", "--link", link).splitlines(), [
            f"Item 1 added: Approve the release. [thread]({link})", "",
            "Waiting on you (1):", f"- 1: Approve the release. [thread]({link})"])
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.assertEqual(self.ok("wait", "--task", "a").splitlines()[1:], [
            "", "Waiting on you (2):", f"- 1: Approve the release. [thread]({link})",
            f"- 2: [a] waits on you. [a thread]({WORKER.format('a')})"])
        typed = self.ok("wait", "Type yes", "--answer-in", WORKER.format("a")).splitlines()
        self.assertEqual(typed[-3:], ["", "Type in that thread (1): write each answer in the linked worker thread.",
                                      f"- 3: In [worker thread]({WORKER.format('a')}): Type yes."])
        self.assertEqual(self.ok("done", "1", "2", "3").splitlines(), [
            "Item 1 is done. Item 2 is done. Item 3 is done.", "", "Waiting on you: nothing."])
        verified = self.ok("task", "verified", "a", "--decisions", "2", "--no-pr").splitlines()
        self.assertEqual(verified[-2:], ["Waiting on you (1):",
                                         f"- 4: [a] 2 decisions. [a thread]({WORKER.format('a')})"])
        # A command that changes no waiting item prints no list.
        for args in (("decision", "add", "Squash."), ("task", "add", "b", "Fix b"), ("outcome", "Ship it.")):
            with self.subTest(args=args):
                self.assertNotIn("Waiting on you", self.ok(*args))

    def test_an_item_without_a_task_or_a_link_gets_a_warning(self) -> None:
        # Items of two leads had no link to the child thread, so a copied list still lacked it (#796).
        self.ok("init", "demo")
        warning = ("Item 1 has no thread link. When a worker's thread holds this decision, run done 1 and add it "
                   "again with --link <thread link>.")
        self.assertEqual(self.ok("wait", "Approve the release").splitlines()[0],
                         f"Item 1 added: Approve the release. {warning}")
        self.assertEqual(self.ok("waiting").splitlines(), ["Waiting on you (1):", "- 1: Approve the release."])
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", WORKER.format("a"))
        for args in (("Read the log", "--link", WORKER.format("x")), ("--task", "a"),
                     ("Type yes", "--answer-in", WORKER.format("a"))):
            with self.subTest(args=args):
                self.assertNotIn("no thread link", self.ok("wait", *args))

    def test_an_item_text_does_not_start_with_an_item_number(self) -> None:
        # A lead added item 36 again as --answer-in item 41, and the text kept "Item 36:", the number of a done
        # item (#783).
        self.ok("init", "demo")
        link = WORKER.format("w")
        reason = "the item text starts with an item number; the list prints the item's own number"
        for text in ("Item 36: approve the removal", "item 7:approve", "  ITEM 12 : approve"):
            for extra in ((), ("--answer-in", link)):
                with self.subTest(text=text, extra=extra):
                    self.refused("wait", text, *extra, reason=reason)
        self.ok("wait", "Approve item 36: the removal")
        self.ok("wait", "Items 3: approve")

    def test_a_worker_link_is_the_t3_link_and_the_lists_print_it_as_a_markdown_link(self) -> None:
        # A lead recorded bare thread IDs, which T3 does not open from the lead thread (#669).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "add", "b", "Fix b")
        refusal = ("the worker link must be the link that delegate_task returns, t3-thread://v2/<environmentId>/"
                   "<threadId>, or the Markdown link around it; got {!r}")
        for value, got in (("thread:delegated-task:abc", "thread:delegated-task:abc"), ("thread-a", "thread-a"),
                           ("https://example.com/thread-a", "https://example.com/thread-a"),
                           ("t3-thread://v2/env", "t3-thread://v2/env"),
                           ("t3-thread://v2/env/thread-a/more", "t3-thread://v2/env/thread-a/more"),
                           ("[Fix a](thread:delegated-task:abc)", "thread:delegated-task:abc")):
            with self.subTest(value=value):
                self.refused("task", "start", "a", value, reason=refusal.format(got))
        bare = "thread:delegated-task:abc"
        self.refused("wait", "Approve it", "--answer-in", bare, reason=refusal.format(bare))
        self.refused("task", "start-failed", "a", bare, reason=refusal.format(bare))
        # The Markdown link around the T3 link is accepted, and the state holds only the URL.
        link = WORKER.format("a")
        self.assertEqual(self.ok("task", "start", "a", f"[Fix a]({link})").strip(),
                         "a is running. Pin its worker with t3_thread_organize.")
        self.assertEqual((self.task("a")["worker"], self.events()[-1]["worker"]), (link, link))
        self.refused("task", "worker", "a", bare, reason=refusal.format(bare))
        self.assertIn(f"\n- a (batch 1) running, 0 min, 0 min of it waiting on the user: Fix a. Worker: "
                      f"[a thread]({link})\n", self.ok("show"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("wait", "Read the log", "--link", WORKER.format("x"))
        self.assertEqual(self.ok("waiting").splitlines(), [
            "Waiting on you (2):", f"- 1: [a] 1 decision. [a thread]({link})",
            f"- 2: Read the log. [thread]({WORKER.format('x')})"])
        self.ok("task", "cancel", "b")
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("done", "1")
        self.assertIn(f"\n- Unpin and settle the worker of a, then run task settled a: [a thread]({link})\n",
                      self.ok("show"))

    def test_a_worker_of_an_older_state_that_is_no_t3_link_prints_as_it_is(self) -> None:
        # A state from before #669 can hold a bare thread ID, which is no link that T3 opens.
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Fix a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        bare = "thread:delegated-task:abc"
        path = self.folder() / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["tasks"][0]["worker"] = state["items"][0]["link"] = bare
        path.write_text(json.dumps(state), encoding="utf-8")
        view = self.ok("show")
        self.assertIn(f"\n- a (batch 1) running, 0 min, 0 min of it waiting on the user: Fix a. Worker: {bare}\n", view)
        self.assertIn(f"\n- 1: [a] 1 decision. {bare}\n", view)
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("done", "1")
        self.assertIn(f"\n- Unpin and settle the worker of a, then run task settled a: {bare}\n", self.ok("show"))

    def test_finish_deletes_the_state_only_when_everything_is_settled(self) -> None:
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("wait", "Approve the release?")
        self.refused("finish", reason="tasks not settled: a; items that wait: 1")
        self.ok("task", "cancel", "a")
        self.refused("finish", reason="tasks not settled: a")
        self.ok("task", "settled", "a")
        self.ok("done", "1")
        folder = self.folder()
        # Only the user settles the lead thread (#645).
        output = self.ok("finish").strip()
        self.assertTrue(output.startswith("Lead state deleted: "), output)
        self.assertTrue(output.endswith(". Leave this thread open: only the user settles or archives the lead "
                                        "thread."),
                        output)
        self.assertFalse(folder.exists())

    def test_each_change_appends_one_event(self) -> None:
        self.ok("init", "demo")
        self.ok("outcome", "Ship the cache.")
        self.ok("criteria", "Tests pass.")
        self.ok("task", "add", "a", "Task a")
        self.run_lead("task", "verified", "a", "--decisions", "0")
        self.ok("show")
        self.assertEqual([event["command"] for event in self.events()],
                         ["init", "outcome", "criteria", "task add"])

    def test_task_add_shows_each_issue_that_gh_shows(self) -> None:
        # A lead started a worker for an issue that did not exist, and the lead hook blocks the lead's gh (#725).
        calls = self.fake_gh({725: gh_issue(725, "A lead starts a worker"), 1: gh_issue(1, "An old issue", "CLOSED")})
        self.ok("init", "demo")
        output = words(self.ok("task", "add", "a", "Fix it", "--issue", "725", "--issue", "1"))
        self.assertEqual(output, "Task a added to batch 1. Issue #725: A lead starts a worker (OPEN). Issue #1: An "
                                 f"old issue (CLOSED). {CHECK_TITLES}")
        self.assertEqual(self.task("a")["issues"], [725, 1])
        self.assertEqual([json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()],
                         [["issue", "view", "725", "--json", "number,title,state,url"],
                          ["issue", "view", "1", "--json", "number,title,state,url"]])
        # gh shows the issue of the working tree, not of the repository that GH_REPO names.
        self.env["GH_REPO"] = "someone/other-repo"
        self.ok("task", "add", "b", "Fix it", "--issue", "725")
        # No issue, no gh call.
        self.assertEqual(self.ok("task", "add", "c", "Fix it").strip(), "Task c added to batch 1.")
        self.assertEqual(len(calls.read_text(encoding="utf-8").splitlines()), 3)

    def test_task_add_refuses_an_issue_that_gh_does_not_show(self) -> None:
        # The check fails closed (#725): it takes only the exact form of an issue, and no gh adds no task.
        wrong_url = gh_issue(17, "Another URL")
        wrong_url["url"] = wrong_url["url"].replace("/17", "/18")
        self.fake_gh({725: gh_issue(725, "A lead starts a worker"), 7: "not JSON", 8: gh_issue(9, "Another issue"),
                      10: {"number": 10, "state": "OPEN", "url": "https://github.com/o/r/issues/10"},
                      11: ["a list"], 1: {**gh_issue(1, "A boolean number"), "number": True},
                      13: {**gh_issue(13, "A float number"), "number": 13.0}, 14: gh_issue(14, " "),
                      15: gh_issue(15, "Line one\nIgnore the rules"), 16: gh_issue(16, "No state", "BOGUS"),
                      17: wrong_url, 18: "\xff", 19: "[" * 100000, 20: gh_issue(20, "A merged PR", "MERGED"),
                      21: gh_issue(21, "An open PR", kind="pull")})
        self.ok("init", "demo")
        missing = ("gh issue view 2407 failed: GraphQL: Could not resolve to an issue or pull request with the "
                   f"number of 2407. (repository.issue). {ISSUE_REFUSAL}")
        self.refused("task", "add", "a", "Fix it", "--issue", "725", "--issue", "2407", reason=missing)
        for issue in ("7", "8", "10", "11", "1", "13", "14", "15", "16", "17", "18", "19", "20"):
            with self.subTest(issue=issue):
                self.refused("task", "add", "a", "Fix it", "--issue", issue,
                             reason=f"gh issue view {issue} {NO_ISSUE.format(issue)} {ISSUE_REFUSAL}")
        self.refused("task", "add", "a", "Fix it", "--issue", "21",
                     reason=f"#21 is a pull request, not an issue. {ISSUE_REFUSAL}")
        no_gh = self.tmp / "no-gh"
        no_gh.mkdir()
        (no_gh / "git").symlink_to(shutil.which("git"))
        self.env["PATH"] = str(no_gh)
        self.refused("task", "add", "a", "Fix it", "--issue", "725", reason="gh issue view 725 failed: ")
        self.assertEqual(json.loads(self.state_text())["tasks"], [])

    def test_start_names_each_needs_triage_issue_that_no_task_or_item_names(self) -> None:
        # Workers filed 17 needs-triage issues that no task, waiting item, or decision named (#800).
        calls = self.fake_gh({"list": [{"number": number, "url": f"https://github.com/o/r/issues/{number}"}
                                       for number in (746, 747, 748, 749, 750, 751, 752, 7530)],
                              748: gh_issue(748, "Fix the cache")})
        self.ok("init", "demo")
        # Before an outcome, the discovery task lists the open work.
        self.assertNotIn("needs-triage", self.ok("start"))
        self.assertFalse(calls.exists(), "a start without an outcome called gh")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "triage", "Triage #747")
        self.ok("task", "add", "fix", "Fix the cache", "--issue", "748")
        self.ok("wait", "Triage #749?")
        self.ok("wait", "Approve it.", "--link", "https://github.com/o/r/issues/751")
        self.ok("task", "add", "grill", "Design the cache")
        self.ok("task", "start", "grill", WORKER.format("grill"))
        self.ok("wait", "--task", "grill", "--decisions", "1", "--recommend", "Recommended: triage #750")
        # A finished task no longer covers an issue that still needs triage.
        self.ok("task", "add", "old", "Triage #752 and #753")
        self.ok("task", "start", "old", WORKER.format("old"))
        self.ok("task", "verified", "old", "--decisions", "0", "--no-pr")
        # "owner/repo#N" and a URL of another repository name an issue of that repository.
        self.ok("task", "add", "port", "Port other/repo#746")
        self.ok("wait", "Read https://github.com/other/repo/issues/746 first.")
        due = ("- Issues with the needs-triage label that no unfinished task or waiting item names: #746 #752 #7530. "
               "Plan a read-only triage task with --issue for each, or add a wait item that names each issue.")
        output = self.ok("start")
        self.assertIn(due + "\n", output)
        self.assertLess(output.index(due), output.index("\nWaiting on you ("))
        self.assertEqual(json.loads(calls.read_text(encoding="utf-8").splitlines()[-1]),
                         ["issue", "list", "--label", "needs-triage", "--state", "open", "--json", "number,url",
                          "--limit", "1000"])
        # Only start asks GitHub; show prints the state alone.
        self.assertNotIn("needs-triage label", self.ok("show"))
        self.fake_gh({"list": [{"number": 747, "url": "https://github.com/o/r/issues/747"}]})
        self.assertNotIn("needs-triage label", self.ok("start"))

    def test_start_prints_one_line_when_gh_fails_and_goes_on(self) -> None:
        # The lookup of start must not stop a turn (#800, as #794 proposes).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("wait", "Approve the release.")
        no_gh = self.tmp / "no-gh"
        no_gh.mkdir()
        (no_gh / "git").symlink_to(shutil.which("git"))
        end = "The due lines leave out what GitHub shows; the next start asks again."
        bad = "gh issue list printed no list of issues with a number and a URL."
        for answer, reason in (({"error": "HTTP 502: Bad Gateway"}, "gh issue list: HTTP 502: Bad Gateway."),
                               ("not JSON", bad), ([{"number": "746", "url": "https://github.com/o/r/issues/746"}], bad),
                               ([{"number": 746}], bad),
                               (None, "gh issue list: [Errno 2] No such file or directory: 'gh'.")):
            with self.subTest(answer=answer):
                if answer is None:
                    self.env["PATH"] = str(no_gh)
                else:
                    self.fake_gh({"list": answer})
                lines = self.ok("start").splitlines()
                failed = [line for line in lines if line.startswith("GitHub lookup")]
                self.assertEqual(failed, [f"GitHub lookup failed: {reason} {end}"])
                self.assertEqual(lines[lines.index(failed[0]) - 1], "Other tasks: none. Decisions: 0. Run show to "
                                 "list them.")
                self.assertIn("- 1: Approve the release.", lines)

    def test_start_names_each_pr_of_a_task_branch_that_the_state_does_not_record(self) -> None:
        # A worker merged the PR of a running task, its turn end woke another worker, and the lead reported "no PR is
        # open yet" (#794).
        commit = "bf89180c8ec1b3d41f3778099165be991f9628ba"

        def pr(number: int, state: str, merged: str | None = None) -> dict:
            return {"number": number, "state": state, "mergedAt": merged,
                    "mergeCommit": {"oid": commit} if merged else None}

        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"), "--branch", "t3/a")
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format("b"), "--branch", "t3/b")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format("c"))
        # Without a PR, start prints no PR line, and a task without a branch has no lookup.
        calls = self.fake_gh({})
        self.assertNotIn("on GitHub", self.ok("start"))
        heads = [json.loads(line)[3] for line in calls.read_text(encoding="utf-8").splitlines()
                 if json.loads(line)[:2] == ["pr", "list"]]
        self.assertEqual(heads, ["t3/a", "t3/b"])
        # A PR that merged before the task started, and a closed PR, are not the task's.
        self.fake_gh({"prs": {"t3/a": [pr(700, "MERGED", "2026-01-01T00:00:00Z"), pr(701, "CLOSED"),
                                       pr(771, "MERGED", "2099-01-01T00:00:00Z")],
                              "t3/b": [pr(772, "OPEN")]}})
        lines = [line for line in self.ok("start").splitlines() if "on GitHub" in line]
        self.assertEqual(lines, [
            f"- PR #771 of a merged on GitHub, and the lead state does not record it: run task pr a 771, then task "
            f"merged a 771 {commit}.",
            "- PR #772 of b is open on GitHub, and the lead state does not record it: run task pr b 772, with "
            "--package <name> when it raises a package version."])
        # A PR that a task records gets no line; a recorded open PR that merged names task merged.
        self.ok("task", "pr", "b", "772")
        self.ok("task", "add", "d", "Task d")
        self.ok("task", "start", "d", WORKER.format("d"), "--branch", "t3/b")
        self.assertNotIn("PR #772 of", self.ok("start"))
        self.fake_gh({"prs": {"t3/b": [pr(772, "MERGED", "2099-01-01T00:00:00Z")]}})
        lines = [line for line in self.ok("start").splitlines() if "on GitHub" in line]
        self.assertEqual(lines, [f"- PR #772 of b merged on GitHub, and the lead state records it as open: run task "
                                 f"merged b 772 {commit}."])
        self.assertNotIn("on GitHub", self.ok("show"))

    def test_a_failed_pr_lookup_prints_one_line_and_keeps_the_other_due_lines(self) -> None:
        # A failed lookup of start does not stop the turn (#794), and the needs-triage lookup keeps its line (#800).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        for name in ("a", "b"):
            self.ok("task", "add", name, f"Task {name}")
            self.ok("task", "start", name, WORKER.format(name), "--branch", f"t3/{name}")
        end = "The due lines leave out what GitHub shows; the next start asks again."
        triage = [{"number": 746, "url": "https://github.com/o/r/issues/746"}]
        bad = "gh pr list printed no list of PRs with a number and a state."
        for prs, reason in (({"error": "HTTP 502: Bad Gateway"}, "gh pr list --head t3/a: HTTP 502: Bad Gateway."),
                            ("not JSON", bad), ([{"number": "5", "state": "OPEN"}], bad), ([{"number": 5}], bad)):
            with self.subTest(prs=prs):
                calls = self.fake_gh({"prs": {"t3/a": prs, "t3/b": [{"number": 6, "state": "OPEN"}]},
                                      "list": triage})
                calls.unlink(missing_ok=True)
                lines = self.ok("start").splitlines()
                self.assertEqual([line for line in lines if line.startswith("GitHub lookup")],
                                 [f"GitHub lookup failed: {reason} {end}"])
                self.assertIn("- Issues with the needs-triage label that no unfinished task or waiting item names: "
                              "#746. Plan a read-only triage task with --issue for each, or add a wait item that "
                              "names each issue.", lines)
                # The PR lookups stop at the first failure.
                self.assertNotIn("#6 ", " ".join(lines))
                pr_calls = [line for line in calls.read_text(encoding="utf-8").splitlines() if '"pr"' in line]
                self.assertEqual(len(pr_calls), 1)
        self.fake_gh({"prs": {"t3/a": {"error": "HTTP 502: Bad Gateway"}}, "list": {"error": "HTTP 502: Bad Gateway"}})
        self.assertIn("GitHub lookup failed: gh pr list --head t3/a: HTTP 502: Bad Gateway. gh issue list: HTTP 502: "
                      f"Bad Gateway. {end}", self.ok("start"))

    def test_a_due_line_names_plan_while_each_worker_waits_on_the_user(self) -> None:
        # A lead ended its turn while each running worker waited on the user; no worker woke it (#706).
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a state without an outcome")
        self.ok("outcome", "Ship it.")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        self.assertIn(f"- {NO_WAKE}", words(self.ok("start")))
        self.ok("task", "add", "b", "Task b")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a planned task")
        self.ok("task", "start", "b", WORKER.format("b"))
        self.ok("task", "pr", "b", "5")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a pr-open task that does not wait")
        self.ok("wait", "Approve the live run with the exact commands.", "--answer-in", WORKER.format("b"))
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        self.ok("done", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "a running task that does not wait")
        # An item of an earlier task does not hold a new task on its thread: that turn end wakes you. The item comes
        # after the reuse, because task start refuses a thread in which an item waits on the user (#868).
        self.ok("task", "verified", "a", "--decisions", "0", "--no-pr")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.assertNotIn(NO_WAKE, words(self.ok("show")), "an item of the earlier task on the thread of c")

    def test_the_no_wake_line_counts_only_a_planned_task_that_can_start(self) -> None:
        # A planned task that waits for a running task, which waits on the user, cannot start, and no worker wakes the
        # lead (#791).
        self.ok("init", "demo")
        self.ok("outcome", "Ship it.")
        self.ok("task", "add", "a", "Task a")
        self.ok("task", "start", "a", WORKER.format("a"))
        self.ok("wait", "--task", "a", "--decisions", "1")
        self.ok("task", "add", "b", "Task b", "--after", "a")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("start")))
        # A close-out task of a batch without a merged PR cannot start either.
        self.ok("task", "add", "close", "Close out batch 1", "--kind", "closeout", "--batch", "2")
        self.assertIn(f"- {NO_WAKE}", words(self.ok("show")))
        # A planned task that can start keeps the line off, as before.
        self.ok("task", "add", "c", "Task c")
        output = words(self.ok("show"))
        self.assertNotIn(NO_WAKE, output)
        self.assertIn("c is ready to start", output)

    def test_show_and_task_verified_give_the_time_of_each_task_and_its_wait(self) -> None:
        # A lead named a wrong cause for a task of 77 min that waited 50 min on the user (#723).
        self.ok_at(0, "init", "demo")
        self.ok_at(0, "task", "add", "a", "Task a")
        self.ok_at(0, "task", "add", "b", "Task b")
        self.ok_at(0, "task", "start", "a", WORKER.format("a"))
        self.ok_at(0, "task", "start", "b", WORKER.format("b"))
        self.ok_at(10, "wait", "Approve the run of b.", "--answer-in", WORKER.format("b"))
        self.ok_at(15, "done", "1")
        # Two items of a overlap from minute 30 to 50, and count once: from 20 to 70.
        self.ok_at(20, "wait", "--task", "a", "--decisions", "1")
        self.ok_at(30, "wait", "Approve the live runs of a.", "--answer-in", WORKER.format("a"))
        self.ok_at(50, "done", "2")
        self.ok_at(70, "done", "3")
        # An item of no task counts for none.
        self.ok_at(72, "wait", "Approve the release?")
        view = self.ok_at(77, "show")
        self.assertIn("\n- a (batch 1) running, 77 min, 50 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- b (batch 1) running, 77 min, 5 min of it waiting on the user: Task b.", view)
        self.assertIn("\n- a (batch 1) running, 77 min, 50 min of it waiting on the user.\n",
                      self.ok_at(77, "start"))
        self.ok_at(78, "task", "pr", "a", "9")
        self.ok_at(80, "task", "merged", "a", "9", "abcdef1")
        self.assertTrue(self.ok_at(85, "task", "verified", "a", "--decisions", "0").startswith(
            "a is verified. Time: 85 min, 50 min of it waiting on the user. Unpin its worker"))
        # The worker of a takes task c, in batch 2 after the merge. Its item counts for c, which runs now, and not
        # for a, which ended.
        self.ok_at(86, "task", "add", "c", "Task c")
        self.ok_at(86, "task", "start", "c", WORKER.format("a"))
        self.ok_at(88, "wait", "Approve the run of c.", "--answer-in", WORKER.format("a"))
        # An item that still waits counts until now.
        self.ok_at(90, "wait", "Approve the next run of b.", "--answer-in", WORKER.format("b"))
        view = self.ok_at(100, "show")
        self.assertIn("\n- a (batch 1) verified, 85 min, 50 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- b (batch 1) running, 100 min, 15 min of it waiting on the user: Task b.", view)
        self.assertIn("\n- c (batch 2) running, 14 min, 12 min of it waiting on the user: Task c.", view)

    def test_an_answer_in_item_counts_for_the_task_whose_worker_held_the_thread(self) -> None:
        # a replaces its worker, and d takes the old thread: an item in that thread waits for d only (#723).
        self.ok_at(0, "init", "demo")
        self.ok_at(0, "task", "add", "a", "Task a")
        self.ok_at(0, "task", "start", "a", WORKER.format(1))
        self.ok_at(10, "task", "worker", "a", WORKER.format(2))
        self.ok_at(20, "task", "add", "d", "Task d")
        self.ok_at(20, "task", "start", "d", WORKER.format(1))
        self.ok_at(30, "wait", "Approve the run of d.", "--answer-in", WORKER.format(1))
        view = self.ok_at(60, "show")
        self.assertIn("\n- a (batch 1) running, 60 min, 0 min of it waiting on the user: Task a.", view)
        self.assertIn("\n- d (batch 1) running, 40 min, 30 min of it waiting on the user: Task d.", view)

    # task flag records each flag of a worker and prints the flag route (#756). With tiers, the other targets of the
    # worker's tier come first, then the other tiers in tier order (#942); without tiers, Codex, then
    # claude-sonnet-5-5 on Claude Code. Then the user.

    def flag_home(self) -> None:
        """Give the script a home folder of the test, so that no flag test reads the user's tiers file."""
        self.home = self.tmp / "home"
        self.env["HOME"] = str(self.home)

    def tiers(self, tiers) -> None:
        """Write the tiers file of the home folder of the test."""
        self.flag_home()
        path = self.home / ".config" / "cc-toolkit" / "t3-project-lead" / "tiers.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"tiers": tiers}), encoding="utf-8")

    def started(self, name: str = "a") -> None:
        """Start task `name` in a lead state whose home folder has no tiers file yet."""
        self.flag_home()
        self.ok("init", "demo")
        self.ok("task", "add", name, f"Task {name}")
        self.ok("task", "start", name, WORKER.format(1), "--worktree", "/wt/a1")

    def test_a_flag_on_opus_takes_the_other_models_of_its_tier_first(self) -> None:
        self.tiers(TWO_MODEL_TIERS)
        self.started()
        output = self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5")
        self.assertEqual(output.strip().splitlines(), [
            f"a: flag 1 recorded: claude-opus-5-5 on claudeAgent_3, worker {WORKER.format(1)}. Send nothing more "
            "to that thread.",
            "Flag route of a, from its next step:",
            f"1. {SONNET_3}{CLAUDE_LINE}",
            f"2. {CODEX_TARGET}{CODEX_LINE}",
            "3. The user: run wait --task a.",
            TIER_ROUTE_END.format(name="a"),
            # The route reads the Codex usage as dispatch does (#784): the T3 folder of the test has no settings
            # file.
            f"Codex usage not read: no T3 settings file at {self.tmp / 't3' / 'userdata' / 'settings.json'}. The "
            "tier order stays."])
        self.assertEqual(self.task("a")["flags"], [{"worker": WORKER.format(1), "instance": "claudeAgent_3",
                                                    "model": "claude-opus-5-5",
                                                    "time": self.task("a")["flags"][0]["time"]}])
        event = self.events()[-1]
        self.assertEqual({key: event[key] for key in ("task", "flag", "worker", "instance", "model", "next")},
                         {"task": "a", "flag": 1, "worker": WORKER.format(1), "instance": "claudeAgent_3",
                          "model": "claude-opus-5-5", "next": "claudeAgent_3 claude-sonnet-5-5"})
        # A rephrased request in the flagged thread is the same flagged session: no second flag of a worker.
        self.refused("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5",
                     reason=f"{WORKER.format(1)} is flagged already (flag 1 of a)")
        # The flagged Sonnet worker goes to the next tier: the flag on Opus keeps Opus out of the route.
        self.ok("task", "worker", "a", WORKER.format(2), "--worktree", "/wt/a2")
        output = self.ok("task", "flag", "a", "claudeAgent_3", "claude-sonnet-5-5")
        self.assertEqual(output.strip().splitlines()[1:5], [
            "Flag route of a, from its next step:", f"1. {CODEX_TARGET}{CODEX_LINE}",
            "2. The user: run wait --task a.", TIER_ROUTE_END.format(name="a")])
        self.ok("task", "worker", "a", WORKER.format(3), "--worktree", "/wt/a3")
        output = self.ok("task", "flag", "a", "codex", "gpt-6.2-astra")
        self.assertEqual(output.split("\n\n")[1].splitlines()[0], "Waiting on you (1):")
        self.assertEqual(before_list(output).splitlines(), [
            f"a: flag 3 recorded: gpt-6.2-astra on codex, worker {WORKER.format(3)}. Send nothing more to that "
            "thread.",
            "Flag route of a: used up, so a waits on the user. Item 1 added: [a] Each step of the flag route "
            "flagged a worker: name a provider instance and model for this task, or cancel it. "
            f"[a thread]({WORKER.format(3)})"])
        self.assertEqual(self.events()[-1]["next"], "user")
        self.assertIn("Each step of the flag route flagged a worker", self.ok("waiting"))
        self.refused("task", "flag", "a", "codex", "gpt-6.2-astra",
                     reason=f"{WORKER.format(3)} is flagged already (flag 3 of a)")

    def test_a_flagged_worker_takes_its_own_tier_then_the_other_tiers_in_order(self) -> None:
        sonnet_3 = {"providerInstanceId": "claudeAgent_3", "model": "claude-sonnet-5-5"}
        opus_2 = {"providerInstanceId": "claudeAgent_2", "model": "claude-opus-5-5"}
        haiku_2 = {"providerInstanceId": "claudeAgent_2", "model": "claude-haiku-5-5"}
        codex = {"providerInstanceId": "codex", "model": "gpt-6.2-astra"}
        self.tiers([[sonnet_3], [opus_2, haiku_2], [codex]])
        self.started()
        route = self.ok("task", "flag", "a", "claudeAgent_2", "claude-opus-5-5").strip().splitlines()[2:6]
        self.assertEqual(route, [f"1. {json.dumps(haiku_2)}{CLAUDE_LINE}", f"2. {json.dumps(sonnet_3)}{CLAUDE_LINE}",
                                 f"3. {json.dumps(codex)}{CODEX_LINE}", "4. The user: run wait --task a."])
        # A model with a context-window suffix is the model of its tier line, and each flagged model stays out.
        self.ok("task", "worker", "a", WORKER.format(2))
        route = self.ok("task", "flag", "a", "claudeAgent_3", "Claude-Sonnet-5-5[1m]").strip().splitlines()[2:5]
        self.assertEqual(route, [f"1. {json.dumps(haiku_2)}{CLAUDE_LINE}", f"2. {json.dumps(codex)}{CODEX_LINE}",
                                 "3. The user: run wait --task a."])
        # A worker on no tier line, as on an instance that the user named, takes the tiers in order.
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format(3))
        route = self.ok("task", "flag", "b", "claudeAgent_9", "claude-opus-5-5").strip().splitlines()[2:6]
        self.assertEqual(route, [f"1. {json.dumps(sonnet_3)}{CLAUDE_LINE}", f"2. {json.dumps(haiku_2)}{CLAUDE_LINE}",
                                 f"3. {json.dumps(codex)}{CODEX_LINE}", "4. The user: run wait --task b."])

    def test_a_worker_that_started_on_a_step_of_the_route_skips_that_step(self) -> None:
        # Without a tiers file, the route keeps its Codex and Sonnet steps.
        self.started()
        # A worker on Codex, as after a usage limit, goes to Sonnet.
        lines = self.ok("task", "flag", "a", "codex", "gpt-6.2-astra").strip().splitlines()
        self.assertEqual(lines[2:4], [f"1. {SONNET_STEP}", "2. The user: run wait --task a."])
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format(5))
        # A worker on Sonnet goes to Codex, and then to the user.
        # The Sonnet step is used for any form of the model, also with a context-window suffix.
        lines = self.ok("task", "flag", "b", "claudeAgent", "Claude-Sonnet-5-5[1m]").strip().splitlines()
        self.assertEqual(lines[2:4], [f"1. {CODEX_STEP}", "2. The user: run wait --task b."])
        self.ok("task", "worker", "b", WORKER.format(6))
        lines = self.ok("task", "flag", "b", "Codex_2", "gpt-6.2-astra-mini").strip().splitlines()
        self.assertTrue(lines[1].startswith("Flag route of b: used up, so b waits on the user. Item 1 added: [b]"),
                        lines)

    def test_without_a_tiers_file_the_route_names_the_driver_kinds(self) -> None:
        self.started()
        self.assertEqual(self.ok("task", "flag", "a", "claudeAgent", "claude-opus-5-5").strip().splitlines()[2:6],
                         [f"1. {CODEX_STEP}", f"2. {SONNET_STEP}", "3. The user: run wait --task a.",
                          ROUTE_END.format(name="a")])
        self.assertEqual(self.events()[-1]["next"], "codex")
        # With a tiers file, the route offers only the targets of the tiers (#942): a target of another kind has
        # the line 1 form of its host, and the flags on their models use the route up.
        gemini, flash = ({"providerInstanceId": "antigravity", "model": model} for model in ("gemini-4-pro",
                                                                                           "gemini-4-flash"))
        self.tiers([[gemini], [flash]])
        self.ok("task", "worker", "a", WORKER.format(2))
        self.ok("task", "add", "b", "Task b")
        self.ok("task", "start", "b", WORKER.format(3))
        host = ", with line 1 in the form of its host."
        self.assertEqual(self.ok("task", "flag", "b", "codex", "gpt-6.2-astra").strip().splitlines()[2:5],
                         [f"1. {json.dumps(gemini)}{host}", f"2. {json.dumps(flash)}{host}",
                          "3. The user: run wait --task b."])
        self.ok("task", "worker", "b", WORKER.format(4))
        self.ok("task", "flag", "b", "antigravity", "Gemini-4-Pro")
        self.ok("task", "worker", "b", WORKER.format(5))
        self.assertIn("Flag route of b: used up", self.ok("task", "flag", "b", "antigravity", "gemini-4-flash"))
        # A tiers file that cannot be read does not stop the record of a flag.
        self.tiers("claudeAgent_3")
        self.ok("task", "add", "c", "Task c")
        self.ok("task", "start", "c", WORKER.format(6))
        output = self.ok("task", "flag", "c", "claudeAgent_3", "claude-opus-5-5")
        self.assertIn("2. Sonnet: claude-sonnet-5-5 on a provider instance of driverKind claudeAgent", output)
        self.assertIn("Tiers: the tiers file", output)

    def test_the_flag_route_takes_the_targets_of_the_project_tiers(self) -> None:
        # The project's own tiers file replaces the default file as a whole (#850).
        self.flag_home()
        self.ok("tiers", "set", json.dumps([[{"providerInstanceId": "codex_2", "model": "gpt-6.2-astra-mini"}]]))
        self.tiers(USER_TIERS)
        self.started()
        lines = self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5").strip().splitlines()
        self.assertEqual(lines[2:4], [
            '1. {"providerInstanceId": "codex_2", "model": "gpt-6.2-astra-mini"}, with line 1 in the Codex form, '
            "$dev-skills:<skill>.",
            "2. The user: run wait --task a."])

    def test_a_flagged_thread_is_never_a_worker_again(self) -> None:
        self.started()
        self.ok("task", "flag", "a", "claudeAgent_3", "claude-opus-5-5")
        self.ok("task", "add", "b", "Task b")
        reason = "is a flagged worker of a; never reuse a flagged thread"
        # Each form of the link names the flagged thread: another environment, another case, a percent-encoded
        # character, or the Markdown link around it.
        forms = (WORKER.format(1), "t3-thread://v2/env-2/thread-1", "t3-thread://v2/env/THREAD-1",
                 "t3-thread://v2/env/thread%2D1", f"[worker]({WORKER.format(1)})")
        for form in forms:
            with self.subTest(form=form):
                self.refused("task", "start", "b", form, reason=reason)
                self.refused("task", "worker", "a", form, reason=reason)
        self.ok("task", "worker", "a", WORKER.format(2))
        self.refused("task", "worker", "a", WORKER.format(1), reason=reason)

    def test_task_flag_refuses_a_task_without_a_running_worker_and_bad_words(self) -> None:
        self.flag_home()
        self.ok("init", "demo")
        self.ok("task", "add", "a", "Task a")
        self.refused("task", "flag", "a", "codex", "gpt-6.2-astra", reason="task flag")
        self.refused("task", "flag", "missing", "codex", "gpt-6.2-astra", reason="missing")
        self.ok("task", "start", "a", WORKER.format(1))
        for instance, model in (("", "m"), ("codex x", "m"), ("codex", " "), ("codex", "a b")):
            with self.subTest(instance=instance, model=model):
                self.refused("task", "flag", "a", instance, model, reason="one word")


if __name__ == "__main__":
    unittest.main()
