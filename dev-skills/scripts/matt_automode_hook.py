#!/usr/bin/env python3
"""The automode hook: point a session that loads matt-automode to its run, and record, remind, and gate the run.

It records the session of an automode run, reminds it after a compaction, and
gates its merge (#754). It also adds one line of context when a session loads
the matt-automode skill (#767).

Claude Code runs this hook; Codex and Antigravity do not (issue #754;
Antigravity stays off until #746). It reads the hook's JSON payload on stdin.
Its gates and its reminder act only in a session that has a session record for
an open automode run that the session owns. In each other session, the hook
writes nothing, blocks nothing, and exits 0; it adds only the line of a skill
load.

- Skill load (#767): when a session loads the matt-automode skill, as a Skill
  tool call that did not fail (PostToolUse) or as a typed skill command
  (UserPromptExpansion), with the exact name matt-automode or
  dev-skills:matt-automode, the hook adds one line of context in each
  session, also without a session record. With no open run in the Git
  working tree of the call, the line says to run `init <slug>` from the
  checkout where the session started, then `status`, with the command of the
  sibling step script; with an open run, it
  names the run and says to run `status`. When the hook cannot tell, such as
  outside Git or with two open runs, it says to run `status`, which names
  `init` when no run is open. The line reads only: it writes no session record
  and no run state, blocks nothing, and is never a merge call.
- Session record: when a shell call (Bash or Monitor) runs
  `python3 <script> init|status|pass|ticket|finish ...`, and the script is this
  hook's sibling matt_automode.py, the hook records the session ID with the Git
  working tree of the call, and adds the session to the run state of each
  open run of the record. The record is a file named by the session ID in the
  state folder: MATT_AUTOMODE_STATE_DIR, or
  ${XDG_STATE_HOME:-~/.local/state}/dev-skills/matt-automode/sessions. Claude
  Code keeps the session ID after a compaction and a resume, so the record
  holds. A run with an owner (a T3 thread) counts only when T3CODE_THREAD_ID
  is that owner. When the session has open runs in several work trees, the
  hook uses the run of the work tree of the call.
- Reminder: SessionStart with the source compact or resume adds one line of
  context: the run is open, and the agent runs `status` before the next step.
- Verify run: when the project's verify skill starts, the hook stores a verify
  run in the run state: the time, HEAD, and the content of each file that
  differs from HEAD. The skill starts as a typed /verify (UserPromptExpansion
  with the source projectSettings) or as a Skill tool call (PostToolUse) when
  no personal skill has the same name. A nested project skill, such as
  `apps/web:verify`, counts when its folder has .claude/skills/verify/SKILL.md.
- Merge check: the guarded command is a merge, as `gh pr merge` in a shell
  call or the T3 merge tool. The hook compares the local default branch,
  such as origin/master, with the branch on origin, then reads the gate
  settings file
  .dev-skills/automode-gates.json at that branch, in the work tree of the
  merge. It blocks a merge of a PR that changes that file in every mode: the
  user merges such a PR. Then it reads the check rollup of the head commit
  (GitHub's combined state of all the checks of a commit) on github.com, by
  its SHA, in the GitHub repository of origin (#793). In every
  mode, it blocks the merge while a check of the head is pending or failed;
  a head with no check passes. Then the merge-permit gate (#851) needs a
  merge permit of `ticket permit` for the head, and for the PR number when
  the merge names one (matt_automode.permit_for), and the verify gate needs a
  verify run. In observe mode, a failed gate stores an observation and
  allows the merge; in enforce mode, it blocks the merge; off skips it.
  matt_automode.verify_check decides the verify gate. The hook stores each
  merge check in the run state.
- Accept rule: the hook reads a shell call that names gh with exact forms.
  It accepts `gh pr merge [<PR>] --match-head-commit <40-hex SHA>` with the
  known options of gh pr merge, each as a word of its own, the SHA as a
  literal after the option, no --auto, no GH_REPO or GH_HOST, a known folder
  (no cd before it), and origin as the repository. It allows the gh calls
  that cannot merge: `gh pr <subcommand>` with a known subcommand other than
  merge, `gh api` reads, `gh api` writes that name no merge and read no file,
  and the other gh commands, which must name no merge when they can run a
  merge. A call that names `gh event` passes only when no pipe, shell, or
  interpreter of the call can run text, and the call has no command or
  process substitution, because `gh event` prints the text of its --jq or
  --template option. The words of a data command, such as
  `echo`, `grep`, or `git commit -m`, are data when no pipe, shell, or
  interpreter of the call can run them.
  The body of a commit message or a PR body in a here-document with a quoted
  delimiter, in the exact form of TEXT_HEREDOC, is data too. So is the body
  of each here-document with a quoted delimiter in a call of an exact form
  (#824): commands such as `cat`, `tee`, and `mkdir` with one-letter
  variables, as in `P=...; cat > $P/notes.md <<'EOF'`, or one `git commit`
  or `gh issue`/`gh pr` call that reads the body as text. `git merge-base`
  is a data command; in a call that the hook cannot read as plain words, it
  names no merge when each command of the call only reads. It accepts the
  T3 merge tool with a 40-hex expectedHeadSha, an integer number or none,
  origin or no repository, and no stack, auto, environmentId, or other key.
- Fail closed: in a recorded session, the hook blocks each other call that
  may merge, in every mode. These calls are:
  - an unknown gh command (an alias or an extension), and `gh extension exec`;
  - a gh call through another command that is not a complete safe form, and
    a gh call that takes words from its input, as through xargs;
  - a command that runs code from its input or from a word that names gh;
  - a call that names `gh event` when a pipe, a shell, or an interpreter of
    the call can run text, or when the call has a command or process
    substitution;
  - a command that the hook cannot read as plain words and that names gh in
    a form that may merge;
  - a gh word that the hook finds in no command: after exec, in a comment,
    or in a redirect.
  The hook also blocks a merge when the local repository lacks the head
  commit, or the local default branch differs from origin. It blocks when it
  cannot read the default branch, the gate settings file, the checks of the
  head (gh fails, GitHub lacks the head, or origin is not on GitHub), the
  session record, or the state folder, and when the hook has an error. The agent
  cannot override a block.

A block exits 2 with the reason and the next step on stderr. An observation
prints PreToolUse JSON with additionalContext and no permission decision.
"""

from __future__ import annotations

import os
import re
import sys

SCRIPT_NAME = "matt_automode.py"
STATE_VARIABLE = "MATT_AUTOMODE_STATE_DIR"
THREAD_VARIABLE = "T3CODE_THREAD_ID"
SESSION_CHARACTERS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-")
RECORD_DAYS = 30
SHELL_TOOLS = ("Bash", "Monitor")
MERGE_TOOL = "mcp__t3-code__pull_request_merge"
VERIFY = "verify"
# The names of the matt-automode skill in a Skill tool call and in a typed skill command (#767), exactly.
SKILL_NAMES = frozenset({"matt-automode", "dev-skills:matt-automode"})
SKILL_WORD = "matt-automode"
PROJECT_SOURCE = "projectSettings"
SKILL_FILE = os.path.join(".claude", "skills", VERIFY, "SKILL.md")
PERSONAL_SKILLS = (os.path.join("skills", VERIFY, "SKILL.md"), os.path.join("commands", VERIFY + ".md"))
STEPS = frozenset({"init", "status", "pass", "ticket", "finish"})
SHA = re.compile(r"[0-9a-f]{40}")
# The checks of the head commit of a merge (#793): GitHub's rollup state decides, as on the merge box of a PR. The
# step script holds the rollup fields and the rules (#851), which its merge permit shares; %s takes its ROLLUP.
CHECKS_QUERY = ("query($owner: String!, $name: String!, $head: GitObjectID!) { repository(owner: $owner, "
                "name: $name) { object(oid: $head) { ... on Commit { %s } } } }")
CHECKS_WAIT = ("wait until each check of the head finishes, then merge again. When your host gives you no PR "
              "monitoring mechanism, or your instructions forbid you to watch or poll a PR, report the PR URL and "
              "the full head SHA as waiting on checks, and end your turn; merge when the agent that delegated you "
              "resumes you")
CHECKS_FIX = ("fix the failure on the PR branch, or run a check again when it failed for a cause outside the PR; "
             "merge the head after each of its checks passes. When the failure stays, stop the ticket and report "
             "it")
CHECKS_UNREAD = ("push the head when GitHub lacks it, or fix the cause, then merge again; when the cause is outside "
                 "the run, report it to the user")
QUOTES = str.maketrans("", "", "'\"\\")
GH_NAME = re.compile(r"(?<![\w.-])gh(?![\w.-])")
GH_CALL = re.compile(r"(?<![\w.-])gh[ \t]+([^\s;&|()`]+)(?:[ \t]+([^\s;&|()`]+))?")
# `gh event`, as a call or as a name in text, and a command or process substitution, in text without quotes.
GH_EVENT = re.compile(r"(?<![\w.-])gh\s+event(?![\w.-])")
SUBSTITUTION = re.compile(r"\$\(|`|[<>]\(")
TOKEN = re.compile(r"[\w.-]+")
SEPARATORS = ";&|\n()`"
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
# gh api documents these placeholders; the shell reads a brace with no comma as a plain word.
PLACEHOLDER = re.compile(r"\{(owner|repo|branch)\}")
# The form of a commit message or a PR body in a here-document: a head line, then
# "$(cat <<'EOF'", the body, the line EOF, and `)"` with a tail on the same line.
TEXT_HEREDOC = re.compile(r"(?P<head>[^\n]*?)\"\$\(cat <<(?P<quote>['\"])(?P<tag>[A-Za-z_]\w*)(?P=quote)\n"
                          r"(?P<body>(?:[^\n]*\n)*?)(?P=tag)\n\)\"(?P<tail>[^\n]*)")
# A here-document operator with a quoted delimiter, so the shell expands nothing in its body (#824).
HEREDOC_OPERATOR = re.compile(r"<<[ \t]*(?P<quote>['\"])(?P<tag>[A-Za-z_]\w*)(?P=quote)(?=[\s;&|<>]|$)")
# A ${...} expansion with no quote, escape, substitution, nested expansion, or redirect in it.
PLAIN_EXPANSION = re.compile(r"\$\{[^'\"`\\${}()<>\n]*\}")
# The word that stands for a here-document in a call without its bodies, while the hook reads the call.
HEREDOC_WORD = "_heredoc_"
# The exact forms of a call whose here-document bodies are data (#824). Each command is a command of
# HEREDOC_DATA by its name alone, with no assignment before it, or an assignment of a variable with a one-letter
# name, which no shell or tool reads; or the call is one command of HEREDOC_TEXT, which reads a body as text.
HEREDOC_DATA = frozenset({":", "cat", "echo", "head", "ls", "mkdir", "tail", "tee", "touch", "true", "wc"})
HEREDOC_TEXT = {"issue": frozenset({"comment", "create", "edit"}),
                "pr": frozenset({"comment", "create", "edit", "review"})}
LETTER_ASSIGNMENT = re.compile(r"[A-Za-z]=")
# gh calls that only read, and loop words: beside them, `git merge-base` in a text names no merge (#824).
GH_READS = {"issue": frozenset({"list", "status", "view"}),
            "pr": frozenset({"checks", "diff", "list", "status", "view"})}
LOOP_WORDS = frozenset({"done", "fi", "for"})
QUOTED = re.compile(r"'[^']*'|\"[^\"$`\\]*\"")
PLAIN = re.compile(r"[^;&|()<>`$#\\{}'\"\n]*")
TAIL = re.compile(r"(?:[ \t]*&&[^;&|()<>`$#\\{}'\"\n]+)*[ \t]*")
# A default value or another expansion in ${...} that runs a command, which the shell lexer misses.
EXPANSION_CODE = re.compile(r"\$\{[^}]*(?:\$\(|`)")
GH_EXPANSION = re.compile(r"\$\{?[^\s}]*gh", re.IGNORECASE)
MERGE_WORD = re.compile(r"merge|enqueue", re.IGNORECASE)
SHELLS = frozenset({"bash", "dash", "ksh", "sh", "zsh"})
WRAPPER_SHELLS = frozenset({"bash", "sh", "zsh"})
INTERPRETER = re.compile(r"python[\d.]*|node|perl|ruby|php")
CODE_OPTIONS = frozenset({"-c", "-e", "-E", "-m", "-p", "-r", "--eval", "--print"})
# Commands that add words from their input to the command that they run.
APPENDERS = frozenset({"xargs", "parallel"})
APPENDER_VALUES = frozenset({"-a", "-d", "-E", "-I", "-j", "-L", "-n", "-P", "-s"})
CODE_RUNNERS = frozenset({".", "eval", "source"}) | APPENDERS
CONTROL_WORDS = frozenset({"!", "{", "}", "if", "then", "elif", "else", "do", "while", "until", "time"})
# Commands that read their words as data and run no other command, and Git subcommands that do so.
DATA_COMMANDS = frozenset({":", "[", "cat", "cut", "echo", "egrep", "false", "fgrep", "grep", "head", "jq", "ls",
                           "mkdir", "printf", "rg", "tail", "tee", "test", "touch", "true", "uniq", "wc"})
GIT_DATA = frozenset({"add", "branch", "commit", "diff", "log", "ls-files", "merge-base", "notes", "rev-parse", "show",
                      "status", "tag"})
# The merge-base subcommand of a git call in text without quotes: it prints a commit and merges nothing (#824).
GIT_MERGE_BASE = re.compile(r"(?<![\w.-])git(?:[ \t]+(?:--no-pager|-C[ \t]+[^\s;&|()`]+))*[ \t]+(merge-base)"
                            r"(?![\w.-])")
LOOKUPS = frozenset({"type", "whereis", "which"})
# gh pr subcommands that cannot merge a PR.
PR_SAFE = frozenset({"checkout", "checks", "close", "comment", "create", "diff", "edit", "list", "lock", "ready",
                     "reopen", "revert", "review", "status", "unlock", "update-branch", "view"})
# gh commands that cannot merge a PR, and gh commands that can run one, as a workflow or an alias.
# A built-in gh command wins over an alias or an extension of the same name, but only from the gh
# release that adds it, such as gh 2.105.0 for `event`. event_check adds a rule for `event`.
NO_MERGE_TOPS = frozenset({"--help", "--version", "-h", "attestation", "auth", "browse", "cache", "codespace",
                           "completion", "config", "event", "gist", "gpg-key", "help", "issue", "label", "org",
                           "project", "release", "ruleset", "search", "secret", "ssh-key", "status", "variable",
                           "version"})
RUN_TOPS = frozenset({"agent-task", "alias", "copilot", "extension", "preview", "repo", "run", "workflow"})
MERGE_VALUES = frozenset({"--match-head-commit", "-R", "--repo", "-b", "--body", "-F", "--body-file", "-t",
                          "--subject", "-A", "--author-email"})
MERGE_FLAGS = frozenset({"--admin", "-d", "--delete-branch", "--disable-auto", "-m", "--merge", "-r", "--rebase",
                         "-s", "--squash"})
# The options of gh api: the short options that take a value, with their long names, and the others.
API_SHORT = {"-F": "--field", "-H": "--header", "-q": "--jq", "-X": "--method", "-p": "--preview",
             "-f": "--raw-field", "-t": "--template"}
API_SHORT_FLAGS = frozenset({"-i", "-h"})
API_VALUES = frozenset({"--cache", "--field", "--header", "--hostname", "--input", "--jq", "--method",
                        "--preview", "--raw-field", "--template"})
API_FLAGS = frozenset({"--help", "--include", "--paginate", "--silent", "--slurp", "--verbose"})
GH_VARIABLES = ("GH_REPO", "GH_HOST")
T3_KEYS = frozenset({"expectedHeadSha", "method", "number", "repository", "stack", "auto", "environmentId"})
REPO_FORM = re.compile(r"(?:(?:https?://)?(?:www\.)?github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?/?", re.IGNORECASE)
PR_URL = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)/?", re.IGNORECASE)
ORIGIN_FORM = re.compile(r"(?:https?://(?:[^@/\s]+@)?(?:www\.)?github\.com/|(?:ssh://)?git@github\.com[:/])"
                         r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?", re.IGNORECASE)
ACCEPTED = ("The hook accepts `gh pr merge [<PR>] --match-head-commit <40-hex head SHA>` in a call of its own, "
            "with the known options of gh pr merge, each as a word of its own, in the folder of the work tree, "
            "and the T3 merge tool with a 40-hex expectedHeadSha and no stack, auto, environmentId, or other "
            "repository.")
WAY_OUT = ("if this call does not merge, write the text that names gh to a file and give the file, as in "
           "`git commit -F <file>` or `gh pr create --body-file <file>`, or split the call into plain commands. "
           "If it merges, use the form that the hook reads. " + ACCEPTED)


class Unreadable(Exception):
    """A call that may merge in a form that the hook cannot check."""


def state_dir() -> str:
    folder = os.environ.get(STATE_VARIABLE)
    if folder:
        return folder
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "dev-skills", "matt-automode", "sessions")


def sibling() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), SCRIPT_NAME)


def session_id(payload: dict) -> str | None:
    value = payload.get("session_id")
    if (not isinstance(value, str) or not value or value.strip(".") == ""
            or not SESSION_CHARACTERS.issuperset(value)):
        return None
    return value


def payload_cwd(payload: dict) -> str | None:
    cwd = payload.get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None


def shell_command(payload: dict) -> str | None:
    arguments = payload.get("tool_input")
    command = arguments.get("command") if isinstance(arguments, dict) else None
    return command if isinstance(command, str) else None


# Session records.

def read_record(folder: str, session: str) -> dict | None:
    import json

    try:
        with open(os.path.join(folder, session), encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    tops = record.get("tops") if isinstance(record, dict) else None
    if not isinstance(tops, list) or not all(isinstance(top, str) for top in tops):
        return None
    return record


def record_exists(path: str) -> bool:
    """Return whether a session record file exists; True when the hook cannot tell."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def write_record(folder: str, session: str, top: str) -> None:
    """Add top to the session record, and delete records older than RECORD_DAYS."""
    import json
    import tempfile
    import time

    os.makedirs(folder, mode=0o700, exist_ok=True)
    record = read_record(folder, session) or {"session": session, "tops": []}
    if top not in record["tops"]:
        record["tops"].append(top)
    descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=".record.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
        os.replace(temporary, os.path.join(folder, session))
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    oldest = time.time() - RECORD_DAYS * 24 * 60 * 60
    for entry in os.scandir(folder):
        try:
            if entry.is_file(follow_symlinks=False) and entry.stat().st_mtime < oldest:
                os.unlink(entry.path)
        except OSError:
            pass


def record_session(payload: dict, folder: str, session: str) -> bool:
    """Write the session record when the shell call runs a step of this hook's sibling step script.

    Return whether the call runs a step.
    """
    from dev_skills_lib import shellwords
    import t3_project_lead_hook as lead

    command = shell_command(payload)
    if command is None:
        return False
    script = os.path.realpath(sibling())
    for words, cwd in shellwords.command_list(command, payload_cwd(payload)) or []:
        if (len(words) >= 3 and None not in words[:3] and words[0] in ("python3", "python")
                and words[2] in STEPS and lead.resolve(words[1], cwd) == script):
            top = lead.git_top(cwd)
            if top:
                write_record(folder, session, os.path.realpath(top))
            return True
    return False


def owned_runs(automode, record: dict, session: str) -> list[tuple[str, dict, str]]:
    """Return the planning folder, state, and work tree of each open run of the record that the session owns.

    The hook adds the session to each run state that does not list it yet.
    """
    thread = os.environ.get(THREAD_VARIABLE, "").strip() or None
    runs = []
    for top in record["tops"]:
        if not os.path.isdir(top):
            continue
        folder = automode.find_run(top)
        if folder is None:
            continue
        state = automode.load(folder)
        if state.get("owner") and state["owner"] != thread:
            continue
        if session not in [entry.get("session") for entry in automode.records(state, "sessions")]:
            state = automode.add_record(folder, "sessions", {"time": automode.utc_now(), "session": session,
                                                             "host": "claude", "tree": top})
        runs.append((folder, state, top))
    return runs


def runs_of(runs: list, top: str) -> list:
    """Return the runs of the work tree top: the one run, or the runs whose tree or ticket work tree is top."""
    if len(runs) == 1:
        return runs
    real = os.path.realpath(top)
    return [run for run in runs
            if real == os.path.realpath(run[2])
            or real in {os.path.realpath(ticket["worktree"]) for ticket in run[1]["tickets"]
                        if ticket.get("worktree")}]


def call_runs(automode, runs: list, cwd: str | None) -> list:
    """Return the runs of the work tree of cwd, or each run when the hook cannot tell."""
    try:
        return (runs_of(runs, automode.working_tree(cwd)) if cwd else []) or runs
    except Exception:
        return runs


# Merge calls. A merge is (PR selector or None, pinned head SHA, folder of the merge).

def may_name_gh(command: str) -> bool:
    """Return whether a shell command can name gh: as a word after quote removal, or through an expansion."""
    return bool(GH_NAME.search(command.translate(QUOTES))) or "$" in command or "`" in command


def names_merge(text: str) -> bool:
    """Return whether text names a merge, also with percent-encoded letters."""
    from urllib.parse import unquote

    for _ in range(3):
        if MERGE_WORD.search(text):
            return True
        decoded = unquote(text)
        if decoded == text:
            return False
        text = decoded
    return bool(MERGE_WORD.search(text))


def origin_slug(cwd: str) -> str | None:
    """Return owner/name of the GitHub repository of origin, from its configured URL or its URL after rewrites."""
    import t3_project_lead_hook as lead

    for url in (lead.git(cwd, "config", "--get", "remote.origin.url"), lead.git(cwd, "remote", "get-url", "origin")):
        match = ORIGIN_FORM.fullmatch(url)
        if match:
            return f"{match.group(1)}/{match.group(2)}".lower()
    return None


def same_repository(value: str, cwd: str) -> bool:
    """Return whether a --repo value, a repository name, or a PR URL names the GitHub repository of origin."""
    match = PR_URL.fullmatch(value) or REPO_FORM.fullmatch(value)
    slug = origin_slug(cwd)
    return bool(match) and slug is not None and f"{match.group(1)}/{match.group(2)}".lower() == slug


def command_words(text: str) -> list[str]:
    """Return the words of a piece of a command without quotes, after its control words and assignments."""
    words = text.split()
    while words and (words[0] in CONTROL_WORDS or ASSIGNMENT.match(words[0])):
        words.pop(0)
    return words


def data_command(words: list[str | None]) -> bool:
    """Return whether a command reads its words as data and runs no other command."""
    name = os.path.basename(words[0]) if words and words[0] else None
    if name == "rg":
        return not any(word is None or word.startswith("--pre") for word in words)
    if name == "git":
        rest = list(words[1:])
        while rest[:1] == ["--no-pager"] or rest[:1] == ["-C"] and len(rest) > 1:
            rest = rest[1:] if rest[0] == "--no-pager" else rest[2:]
        return bool(rest) and rest[0] in GIT_DATA
    return name in DATA_COMMANDS or name in LOOKUPS


def safe_gh(words: list[str | None]) -> bool:
    """Return whether gh words are a complete call that cannot merge, also when more words follow."""
    top = words[1] if len(words) > 1 else None
    return top in NO_MERGE_TOPS or top == "pr" and len(words) > 2 and words[2] in PR_SAFE


def safe_command(words: list[str | None]) -> bool:
    """Return whether a command uses its input and its words as data: a data command or a safe gh call."""
    if not words:
        return False
    return os.path.basename(words[0]) == "gh" and safe_gh(words) or data_command(words)


def code_option(name: str, word: str | None) -> bool:
    """Return whether a word is an option that gives a shell or an interpreter its code, such as -c."""
    if word is None:
        return False
    if name in SHELLS:
        return word[:1] == "-" and word[1:2] != "-" and "c" in word[1:]
    return word in CODE_OPTIONS


def stdin_runner(words: list[str | None]) -> bool:
    """Return whether a command is a shell or an interpreter that runs code from its input."""
    name, args = os.path.basename(words[0]), words[1:]
    if name not in SHELLS and not INTERPRETER.fullmatch(name):
        return False
    if "-" in args or name in SHELLS and "-s" in args:
        return True
    return not any(code_option(name, arg) for arg in args) and all(
        arg is not None and arg.startswith("-") for arg in args)


def code_runner(words: list[str | None]) -> bool:
    """Return whether a command is a shell, an interpreter, or a command that runs code, with any words."""
    name = os.path.basename(words[0]) if words and words[0] else ""
    return name in SHELLS or name in CODE_RUNNERS or bool(INTERPRETER.fullmatch(name))


def data_reaches_code(commands: list, piped: bool) -> bool:
    """Return whether the words of a data command can reach code.

    They can reach code through a pipe into a command that is not safe, or
    through a shell or an interpreter of the same call, also as a word of
    another command, such as `env sh`, which can run a file that a data
    command writes.
    """
    return (any(code_runner([word]) for words in commands for word in words)
            or piped and not all(map(safe_command, commands)))


def call_commands(command: str) -> tuple[list[list[str]], bool]:
    """Return the words of each command of a shell call, also after exec, without quotes, and whether it has a pipe."""
    from dev_skills_lib import shellwords

    commands, words, piped = [], [], False
    for kind, value in (shellwords.command_tokens(command) or []) + [("op", None)]:
        if kind == "word":
            words.append(value.translate(QUOTES))
            continue
        piped = piped or value in ("|", "|&")
        if words:
            commands.append(command_words(" ".join(words)) or words)
        words = []
    return commands, piped


def event_check(text: str, risky: bool) -> None:
    """Raise Unreadable when text, a call without quotes, names `gh event` and can use the text that it prints.

    `gh event` prints the text of its --jq or --template option, which can
    hold a merge, and the hook does not read that text. So a call that names
    `gh event` passes only when no pipe, shell, or interpreter of the call
    can run text (data_reaches_code gives risky), and the call has no
    command or process substitution, which can make the text a word of
    another command.
    """
    if GH_EVENT.search(text) and (risky or SUBSTITUTION.search(text)):
        raise Unreadable("the command names `gh event`, and a pipe, a shell, an interpreter, or a substitution of "
                         "the command can use the text that `gh event` prints; run `gh event` in a command without "
                         "them")


def runs_code(words: list[str | None]) -> bool:
    """Return whether a command of a text that the hook cannot read runs code that the hook cannot read.

    It runs code from its input, or code that an expansion gives, as in `sh -c "$(...)"`.
    """
    name = os.path.basename(words[0])
    if name in CODE_RUNNERS or stdin_runner(words):
        return True
    return (name in SHELLS or bool(INTERPRETER.fullmatch(name))) and any(
        code_option(name, word) and "$" in following for word, following in zip(words[1:], words[2:]))


def strip_heredoc(command: str) -> str:
    """Return command without the body of its commit message or PR body in a here-document, when that body is data.

    The call must have the exact form of TEXT_HEREDOC, with a quoted
    delimiter, so the shell expands nothing in the body. The head must be a
    safe command, such as `git commit -m` or `gh pr create --body`, with plain
    words and quoted strings that expand nothing. The tail may only add
    plain commands after `&&`, with no shell or interpreter. In each other
    case, the result is command.
    """
    match = TEXT_HEREDOC.fullmatch(command.rstrip("\n"))
    if match is None or match["tag"] in match["body"].split("\n"):
        return command
    head, tail = match["head"], match["tail"]
    if not PLAIN.fullmatch(QUOTED.sub("_", head)) or not TAIL.fullmatch(tail):
        return command
    tail_words = tail.replace("&&", " ").split()
    if not safe_command(head.translate(QUOTES).split()) or any(code_runner([word]) for word in tail_words):
        return command
    quote, tag = match["quote"], match["tag"]
    return f'{head}"$(cat <<{quote}{tag}{quote}\n{tag}\n)"{tail}'


def heredoc_scan(command: str) -> str | None:
    """Return command with each here-document as the word HEREDOC_WORD and without its body, or None.

    The scan follows quotes and backslashes as the shell does, so a `<<` in a
    quoted word is no here-document. A body starts after the next new line
    outside quotes and ends at the first line that is its delimiter. The
    result is None for a form that the scan does not read: a `#` outside
    quotes, which can start a comment, a delimiter without quotes, `<<-`, a
    body without its end line, a command or process substitution, a
    subshell, a backtick, ANSI-C quoting, `$[`, or a `${...}` that is not a
    plain expansion.
    """
    out, pending, index, length = [], [], 0, len(command)
    while index < length:
        char = command[index]
        if char in "()`#" or command.startswith(("$'", "$[", "$("), index):
            return None
        if command.startswith("${", index):
            expansion = PLAIN_EXPANSION.match(command, index)
            if expansion is None:
                return None
            out.append(expansion.group())
            index = expansion.end()
        elif char == "\\":
            out.append(command[index:index + 2])
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                return None
            out.append(command[index:end + 1])
            index = end + 1
        elif char == '"':
            end = index + 1
            while end < length and command[end] != '"':
                if command[end] == "`" or command.startswith("$(", end) or (
                        command.startswith("${", end) and not PLAIN_EXPANSION.match(command, end)):
                    return None
                end += 2 if command[end] == "\\" else 1
            if end >= length:
                return None
            out.append(command[index:end + 1])
            index = end + 1
        elif command.startswith("<<<", index):
            out.append("<<<")
            index += 3
        elif command.startswith("<<", index):
            operator = HEREDOC_OPERATOR.match(command, index)
            if operator is None:
                return None
            pending.append(operator["tag"])
            out.append(f" {HEREDOC_WORD} ")
            index = operator.end()
        elif char == "\n" and pending:
            index += 1
            for tag in pending:
                while True:
                    end = command.find("\n", index)
                    line = command[index:] if end < 0 else command[index:end]
                    if end < 0 and line != tag:
                        return None
                    index = length if end < 0 else end + 1
                    if line == tag:
                        break
            pending = []
            out.append("\n")
        else:
            out.append(char)
            index += 1
    return None if pending else "".join(out)


def heredoc_data(words: list[str]) -> bool:
    """Return whether a command of a call with here-documents is a HEREDOC_DATA command or a one-letter assignment."""
    return words[0] in HEREDOC_DATA or all(LETTER_ASSIGNMENT.match(word) for word in words)


def heredoc_text(words: list[str]) -> bool:
    """Return whether a command is `git commit` or a gh call of HEREDOC_TEXT, which reads a body as text."""
    if words[0] == "gh":
        return len(words) > 2 and words[2] in HEREDOC_TEXT.get(words[1], ())
    return words[:2] == ["git", "commit"]


def strip_data_heredocs(command: str) -> str:
    """Return command without the bodies of its here-documents when they are data, else command (#824).

    The body of a here-document with a quoted delimiter is data in a call of
    one of two exact forms. Each command is a HEREDOC_DATA command, by its
    name and with no assignment before it, or an assignment of a one-letter
    variable, as in `P=...; cat > $P/notes.md <<'EOF'`; these commands run
    nothing that a body or a file can hold. Or the call is one `git commit`
    or gh call of HEREDOC_TEXT, which reads the body as the text of a commit,
    an issue, a PR, or a comment. A here-document of a command with no
    command word blocks, as zsh then runs NULLCMD or READNULLCMD. The call
    without its bodies must also parse as plain words and hold no expansion
    that runs a command. In each other case, the hook reads the call with
    its bodies, as text.
    """
    from dev_skills_lib import shellwords

    if HEREDOC_WORD in command:
        return command
    marked = heredoc_scan(command)
    if marked is None or marked == command or EXPANSION_CODE.search(marked):
        return command
    tokens = shellwords.command_tokens(marked)
    if tokens is None:
        return command
    calls, words = [], []
    for kind, value in tokens + [("op", None)]:
        if kind == "word":
            words.append(value.translate(QUOTES))
        elif words:
            calls.append(words)
            words = []
    if not (len(calls) == 1 and heredoc_text(calls[0]) or all(map(heredoc_data, calls))):
        return command
    return marked.replace(f" {HEREDOC_WORD} ", "</dev/null")


def mention_check(top: str | None, sub: str | None, text: str) -> None:
    """Raise Unreadable when `gh <top> <sub>`, in a word that another command gets as code, may merge."""
    if top is None or top in NO_MERGE_TOPS or top == "pr" and (sub is None or sub in PR_SAFE):
        return
    if top == "api" and "@" not in text and "--input" not in text:
        return
    if top in RUN_TOPS and not (top == "extension" and sub == "exec"):
        return
    raise Unreadable(f"the command holds `gh {top}{' ' + sub if sub else ''}`, a form that the hook cannot read")


def word_check(word: str) -> None:
    """Raise Unreadable when a word that a command other than gh gets names gh in a form that may merge."""
    if not GH_NAME.search(word):
        return
    if names_merge(word):
        raise Unreadable("the command names gh and a merge in a form that the hook cannot read")
    for match in GH_NAME.finditer(word):
        tokens = TOKEN.findall(word[match.end():].split("\n", 1)[0])
        mention_check(tokens[0] if tokens else None, tokens[1] if len(tokens) > 1 else None, word)


def call_span(text: str, start: int) -> list[int]:
    """Return the indexes of the gh call at start up to the end of its command, without its nested groups."""
    indexes, depth = [], 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and char in ";&|\n`":
            break
        elif depth == 0:
            indexes.append(index)
    return indexes


def reads_only(words: list[str]) -> bool:
    """Return whether a command of a text only reads, so that it sends no merge word (#824).

    It is a data command named without a path, a gh call of GH_READS, or a
    loop word.
    """
    if words[0] == "gh":
        return len(words) > 2 and words[2] in GH_READS.get(words[1], ())
    return words[0] in LOOP_WORDS or "/" not in words[0] and data_command(words)


def text_check(text: str) -> None:
    """Raise Unreadable when text, a command that the hook cannot read as plain words, may merge.

    text has no quotes. For each gh word, the hook reads the command that
    holds it. A gh call that cannot merge passes, also when its words name a
    merge. gh in the words of a data command is data. Each other gh word must
    not be an unknown gh command or a `gh pr` call other than a safe one.
    The rest of the text must name no merge, and no command may run code from
    its input or from a word that the hook cannot know. The words of a data
    command are data only when they cannot reach code (data_reaches_code).
    The merge-base subcommand of a git call names no merge when each command
    of the text only reads (reads_only). Then no command can send a merge
    word, also one that the shell builds from merge-base, as with
    `${_%-base}` (#824).
    """
    if not GH_NAME.search(text):
        return
    commands = [words for words in map(command_words, re.split(r"[;&|\n()`]", text)) if words]
    risky = data_reaches_code(commands, "|" in text)
    event_check(text, risky)
    blank = set()
    for match in GH_NAME.finditer(text):
        start = max(text.rfind(char, 0, match.start()) for char in SEPARATORS) + 1
        words = command_words(text[start:match.start()])
        end = min([index for index in (text.find(char, match.end()) for char in SEPARATORS) if index >= 0]
                  or [len(text)])
        if words:
            if not (os.path.basename(words[0]) == "gh" and safe_gh(words) or not risky and data_command(words)):
                tokens = TOKEN.findall(text[match.end():end])
                mention_check(tokens[0] if tokens else None, tokens[1] if len(tokens) > 1 else None,
                              text[match.end():end])
            continue
        call = GH_CALL.match(text, match.start())
        top, sub = (call.group(1), call.group(2)) if call else (None, None)
        if top in NO_MERGE_TOPS or top == "pr" and sub in PR_SAFE:
            blank.update(call_span(text, match.start()))
        elif top == "api":
            if "@" in text[match.end():end] or "--input" in text[match.end():end]:
                raise Unreadable("the command holds a `gh api` call that reads its request from a file")
        elif top == "extension" and sub == "exec":
            raise Unreadable("`gh extension exec` runs an extension, which can merge")
        elif top is not None and top not in RUN_TOPS and not (top == "pr" and sub is None):
            raise Unreadable(f"the command holds `gh {top}{' ' + sub if sub else ''}`, a form that the hook "
                             "cannot read")
    if all(map(reads_only, commands)):
        for found in GIT_MERGE_BASE.finditer(text):
            blank.update(range(found.start(1), found.end(1)))
    if names_merge("".join(" " if index in blank else char for index, char in enumerate(text))):
        raise Unreadable("the command names gh and a merge in a form that the hook cannot read")
    for words in commands:
        if runs_code(words):
            raise Unreadable(f"`{words[0]}` runs code that the hook cannot read, and the command names gh")


def pr_merge(words: list[str | None], cwd: str | None, command: str) -> tuple[str | None, str, str] | None:
    """Return the merge of `gh pr merge` words, or None for --disable-auto and --help; raise Unreadable."""
    import t3_project_lead_hook as lead

    if None in words:
        raise Unreadable("a word of the merge has a value that the hook cannot know, such as an unset variable")
    shas, selector, repository, disable = [], None, None, False
    rest, index = words[3:], 0
    while index < len(rest):
        word = rest[index]
        index += 1
        if word == "--":
            positional = rest[index:]
            if len(positional) + (selector is not None) > 1:
                raise Unreadable("the merge names more than one PR")
            selector = positional[0] if positional else selector
            break
        if word in ("-h", "--help"):
            return None
        name, equals, value = word.partition("=") if word.startswith("--") else (word, "", "")
        if name == "--auto":
            raise Unreadable("--auto turns on auto-merge, which merges later pushes that the hook cannot check")
        if name in MERGE_VALUES:
            if not equals:
                if index >= len(rest):
                    raise Unreadable(f"the option {name} has no value")
                value = rest[index]
                index += 1
            if name == "--match-head-commit":
                shas.append(value)
            elif name in ("-R", "--repo"):
                repository = value
        elif word in MERGE_FLAGS:
            disable = disable or word == "--disable-auto"
        elif word.startswith("-"):
            raise Unreadable(f"`{word}` is not an option of gh pr merge in the form that the hook reads; give "
                             "each option as a word of its own")
        elif selector is None:
            selector = word
        else:
            raise Unreadable("the merge names more than one PR")
    if disable:
        return None
    if len(shas) != 1 or not SHA.fullmatch(shas[0]):
        raise Unreadable("the merge has no single 40-character --match-head-commit SHA in lowercase")
    if not re.search(r"--match-head-commit(?:=|[ \t]+)(['\"]?)" + shas[0] + r"\1(?![0-9A-Za-z])", command):
        raise Unreadable("the --match-head-commit SHA is not a literal in the command, such as a variable")
    named = [variable for variable in GH_VARIABLES if variable in command or os.environ.get(variable)]
    if named:
        raise Unreadable(f"{' and '.join(named)} can make gh merge a PR of another repository")
    if cwd is None:
        raise Unreadable("the hook cannot tell the folder of the merge, such as after cd")
    if repository is not None:
        if not same_repository(repository, cwd):
            raise Unreadable(f"the merge names the repository {repository}, and the hook checks only the "
                             "GitHub repository of origin")
    elif lead.git(cwd, "remote").split() != ["origin"] and lead.git(
            cwd, "config", "--get", "remote.origin.gh-resolved") != "base":
        raise Unreadable("the work tree has a remote other than origin, so gh can merge a PR of another "
                         "repository; add --repo with the repository of origin")
    if selector is not None and ":" in selector:
        url = PR_URL.fullmatch(selector)
        if url is None or not same_repository(selector, cwd):
            raise Unreadable(f"the merge names {selector}, and the hook checks only the PRs of the GitHub "
                             "repository of origin")
        selector = url.group(3)
    return selector, shas[0], cwd


def api_options(words: list[str | None]) -> list[tuple[str, str]]:
    """Return the options of a `gh api` call as (long name, value), and each argument as ("", word).

    Short options group as gh reads them: `-iXPUT` is --include and --method
    PUT. Raise Unreadable for an unknown option or a word that the hook
    cannot know.
    """
    found, rest, index = [], words[2:], 0
    while index < len(rest):
        word = rest[index]
        index += 1
        if word is None:
            raise Unreadable("a word of the `gh api` call has a value that the hook cannot know")
        if word == "--":
            found += [("", value) for value in rest[index:]]
            if None in rest[index:]:
                raise Unreadable("a word of the `gh api` call has a value that the hook cannot know")
            break
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            if name in API_VALUES:
                if not equals:
                    if index >= len(rest) or rest[index] is None:
                        raise Unreadable(f"the option {name} of gh api has no value that the hook can read")
                    value = rest[index]
                    index += 1
                found.append((name, value))
            elif name in API_FLAGS and not equals:
                found.append((name, ""))
            else:
                raise Unreadable(f"`{word}` is not an option of gh api that the hook reads")
        elif word.startswith("-") and len(word) > 1:
            letters = word[1:]
            while letters:
                option, letters = "-" + letters[0], letters[1:]
                if option in API_SHORT_FLAGS:
                    found.append((option, ""))
                    continue
                if option not in API_SHORT:
                    raise Unreadable(f"`{word}` is not an option of gh api that the hook reads")
                if len(letters) > 1 and letters[0] == "=":
                    letters = letters[1:]
                if letters:
                    value, letters = letters, ""
                elif index < len(rest) and rest[index] is not None:
                    value = rest[index]
                    index += 1
                else:
                    raise Unreadable(f"the option {option} of gh api has no value that the hook can read")
                found.append((API_SHORT[option], value))
        else:
            found.append(("", word))
    return found


def api_call(words: list[str | None]) -> None:
    """Raise Unreadable for a `gh api` write that names a merge or reads its request from a file."""
    method, write, files, values = None, False, False, []
    for name, value in api_options(words):
        values.append(value)
        if name == "--method":
            method = value.upper()
        elif name in ("--field", "--raw-field"):
            write = True
            files = files or name == "--field" and value.partition("=")[2].startswith("@")
        elif name == "--input":
            write = files = True
    if method == "GET" or method is None and not write:
        return
    if files:
        raise Unreadable("the `gh api` write reads its request from a file, which the hook cannot read")
    if any(names_merge(value) for value in values):
        raise Unreadable("the `gh api` write names a merge; merge with gh pr merge")


def gh_call(words: list[str | None], cwd: str | None, command: str, wrapper: str | None = None):
    """Check the words of one gh call; return its merge or None; raise Unreadable.

    Through a wrapper, such as env or timeout, only a complete call that
    cannot merge passes.
    """
    if len(words) < 2:
        return None
    top = words[1]
    if top == "pr":
        sub = words[2] if len(words) > 2 else ""
        if sub == "merge":
            merge = pr_merge(words, cwd, command)
            if merge is not None and wrapper is not None:
                raise Unreadable(f"the merge runs through `{wrapper}`, which the hook cannot check")
            return merge
        if sub == "" or sub in PR_SAFE:
            return None
        raise Unreadable(f"`gh pr {sub or '<unknown word>'}` is not a form that the hook reads; it reads `gh pr "
                         "<subcommand>` with the subcommand as the third word")
    if top in NO_MERGE_TOPS:
        return None
    if top == "api" or top in RUN_TOPS:
        if wrapper is not None:
            raise Unreadable(f"`gh {top}` runs through `{wrapper}`, which the hook cannot check")
        if top == "api":
            api_call(words)
            return None
        if top == "extension" and len(words) > 2 and words[2] == "exec":
            raise Unreadable("`gh extension exec` runs an extension, which can merge")
        if None in words or any(names_merge(word) for word in words[2:]):
            raise Unreadable(f"`gh {top}` names a merge in a form that the hook cannot check")
        return None
    if top is None:
        raise Unreadable("the gh command is a word that the hook cannot know, such as an unset variable")
    raise Unreadable(f"`gh {top}` is not a known gh command, so it can be an alias or an extension that merges")


def appender_call(words: list[str | None], text: str) -> None:
    """Raise Unreadable for xargs or parallel when the command that it runs can take a merge from its input."""
    name = os.path.basename(words[0])
    index = 1
    while index < len(words) and words[index] is not None and words[index].startswith("-"):
        index += 2 if words[index] in APPENDER_VALUES else 1
    program = words[index:]
    if program and program[0] is not None and os.path.basename(program[0]) == "gh":
        if not safe_gh(program):
            call = " ".join(map(str, program[:3]))
            raise Unreadable(f"`{name}` adds words from its input to `{call}`, so the hook cannot check the gh call")
    elif not (program and program[0] is not None and data_command(program)) and GH_NAME.search(text):
        raise Unreadable(f"`{name}` runs a command with words from its input, and the command names gh")


def command_merge(words: list[str | None], cwd: str | None, command: str, text: str, wrapper: str | None,
                  risky: bool):
    """Check one simple command of a shell call; return its merge or None; raise Unreadable.

    risky is whether the words of a data command can reach code.
    """
    known = [word for word in words if word is not None]
    joined = " ".join(known)
    if words[0] is None:
        if (GH_NAME.search(joined) or names_merge(joined) or GH_EXPANSION.search(command)
                or len(words) > 1 and words[1] in RUN_TOPS | {"api", "pr"}):
            raise Unreadable("the command word has a value that the hook cannot know, such as an unset variable, "
                             "and the command may be a gh call")
        return None
    name = os.path.basename(words[0])
    if name == "gh":
        return gh_call(words, cwd, command, wrapper)
    if data_command(words):
        for word in words[1:] if risky else []:
            if word is not None:
                word_check(word)
        return None
    if None in words:
        if GH_NAME.search(joined) or names_merge(joined) and GH_NAME.search(text):
            raise Unreadable("a word of the command has a value that the hook cannot know, such as an unset "
                             "variable, a glob, or ANSI-C quoting")
        return None
    if name in WRAPPER_SHELLS and len(words) == 3 and words[1] in ("-c", "-lc"):
        if shell_merges(words[2], cwd, wrapper=name):
            raise Unreadable(f"the merge runs through `{name}`, which the hook cannot check")
        return None
    if name in APPENDERS:
        appender_call(words, text)
        return None
    if stdin_runner(words):
        if GH_NAME.search(text):
            raise Unreadable(f"`{name}` runs code from its input, and the command names gh")
        return None
    for index, word in enumerate(words[1:], 1):
        if os.path.basename(word) == "gh":
            gh_call(words[index:], cwd, command, wrapper=name)
            return None
        word_check(word)
    return None


def shell_merges(command: str, cwd: str | None, wrapper: str | None = None) -> list[tuple[str | None, str, str]]:
    """Return each merge of a shell command; raise Unreadable for a call that may merge and that the hook cannot read."""
    from dev_skills_lib import shellwords

    if not may_name_gh(command):
        return []
    command = strip_data_heredocs(PLACEHOLDER.sub(r"\1", command))
    commands = None if EXPANSION_CODE.search(command) else shellwords.command_list(command, cwd)
    if commands is None:
        text_check(strip_heredoc(command).translate(QUOTES))
        return []
    text = command.translate(QUOTES)
    risky = data_reaches_code(*call_commands(command))
    event_check(strip_heredoc(command).translate(QUOTES), risky)
    merges, seen = [], 0
    for words, word_cwd in commands:
        seen += sum(len(GH_NAME.findall(word)) for word in words if word is not None)
        merge = command_merge(words, word_cwd, command, text, wrapper, risky)
        if merge is not None:
            merges.append(merge)
    if seen < len(GH_NAME.findall(text)):
        raise Unreadable("the hook finds a gh word in no command of this call, such as after exec or exit, in a "
                         "comment, or in a redirect")
    return merges


def tool_merge(arguments: object, cwd: str | None) -> tuple[str | None, str, str]:
    """Return the merge of a call of the T3 merge tool; raise Unreadable."""
    if not isinstance(arguments, dict):
        raise Unreadable("the merge tool call has no arguments")
    unknown = sorted(set(arguments) - T3_KEYS)
    if unknown:
        raise Unreadable(f"the T3 merge has the argument {', '.join(unknown)}, which the hook does not read")
    for name in ("stack", "auto"):
        if arguments.get(name):
            raise Unreadable(f"a T3 merge with {name} merges commits that the hook cannot check")
    if arguments.get("environmentId"):
        raise Unreadable("a T3 merge on another environment cannot be checked here")
    head = arguments.get("expectedHeadSha")
    if not isinstance(head, str) or not SHA.fullmatch(head):
        raise Unreadable("the T3 merge has no 40-character expectedHeadSha in lowercase")
    number = arguments.get("number")
    if number is not None and (type(number) is not int or number < 1):
        raise Unreadable("the T3 merge has a number that is not a positive integer")
    if cwd is None:
        raise Unreadable("the call has no absolute working folder")
    repository = arguments.get("repository")
    if repository not in (None, "") and not (isinstance(repository, str) and same_repository(repository, cwd)):
        raise Unreadable(f"the T3 merge names the repository {repository}, and the hook checks only the GitHub "
                         "repository of origin")
    return (str(number) if number is not None else None), head, cwd


def call_merges(payload: dict, tool: object, command: str | None) -> list:
    """Return the merges of a merge call; raise Unreadable."""
    if tool == MERGE_TOOL:
        return [tool_merge(payload.get("tool_input"), payload_cwd(payload))]
    return shell_merges(command, payload_cwd(payload))


# Checks.

def block(reason: str, next_step: str) -> int:
    print(f"matt-automode hook: blocked the merge: {reason}.", file=sys.stderr)
    print(f"Next: {next_step}", file=sys.stderr)
    print("The agent cannot override a blocked merge, and a merge in another form gets the same check.",
          file=sys.stderr)
    return 2


def block_call(reason: str) -> int:
    """Block a call that may merge and that the hook cannot read."""
    print(f"matt-automode hook: blocked this call, because it may merge: {reason}.", file=sys.stderr)
    print(f"Next: {WAY_OUT}", file=sys.stderr)
    print("The agent cannot override this block, and a merge in another form gets the same check.", file=sys.stderr)
    return 2


def store_check(automode, folder: str, session: str, pr: str | None, head: str | None, decision: str,
                gate: str, mode: str | None, text: str) -> None:
    automode.add_record(folder, "merge_checks", {"time": automode.utc_now(), "session": session, "pr": pr,
                                                 "head": head, "decision": decision, "gate": gate,
                                                 "mode": mode, "text": text})


def origin_difference(automode, top: str, default: str) -> str | None:
    """Return why the local default branch differs from the branch on origin, or None when it is the same."""
    phase_gate = automode.phase_gate
    if not default.startswith("origin/"):
        raise phase_gate.CannotDecide(f"the default branch {default} is not a branch of origin")
    branch = default[len("origin/"):]
    local = automode.gate_git(top, "rev-parse", "--verify", f"refs/remotes/{default}^{{commit}}").strip()
    os.environ["GIT_TERMINAL_PROMPT"] = "0"
    remote = None
    for line in automode.gate_git(top, "ls-remote", "--heads", "origin", f"refs/heads/{branch}").splitlines():
        oid, _, ref = line.partition("\t")
        if ref == f"refs/heads/{branch}":
            remote = oid
    if remote is None:
        raise phase_gate.CannotDecide(f"origin has no branch {branch}")
    if remote != local:
        return (f"{default} is {local} here, but {branch} on origin is {remote}, so the hook would read old gate "
                "settings")
    return None


class Unchecked(Exception):
    """The hook cannot read the checks of a head commit on GitHub."""


def head_checks(automode, top: str, head: str) -> tuple[str | None, list[str]]:
    """Return the check rollup state of a head commit on GitHub, or None for a head without checks, and the names of
    its checks that did not pass; raise Unchecked.

    The query names the commit by its SHA, so it needs no PR number, and names the GitHub repository of origin.
    """
    import json
    import subprocess

    slug = origin_slug(top)
    if slug is None:
        raise Unchecked("origin is not a GitHub repository")
    owner, name = slug.split("/")
    # origin is on github.com (ORIGIN_FORM), so GH_HOST or the default host of gh must not choose another host.
    command = ["gh", "api", "graphql", "--hostname", "github.com", "-f", f"owner={owner}", "-f", f"name={name}",
               "-f", f"head={head}", "-f", f"query={CHECKS_QUERY % automode.ROLLUP}"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, cwd=top, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unchecked(f"gh cannot run: {error}") from None
    if result.returncode:
        raise Unchecked("gh api graphql failed: " + (" ".join((result.stderr or result.stdout).split())
                                                     or f"exit {result.returncode}"))
    try:
        answer = json.loads(result.stdout)
        if answer.get("errors"):
            raise Unchecked("GitHub answered with errors: " + " ".join(str(answer["errors"]).split())[:300])
        commit = answer["data"]["repository"]["object"]
        if commit is None:
            raise Unchecked(f"GitHub has no commit {head} in {slug}")
        return automode.rollup_checks(commit["statusCheckRollup"])
    except automode.phase_gate.CannotDecide as error:
        raise Unchecked(str(error)) from None
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Unchecked(f"gh gave an answer without the expected fields ({type(error).__name__}: {error})") from None


def check_merges(automode, runs: list, session: str, merges) -> int:
    """Check each merge of the call, in the work tree of its folder and in its run; return the exit status."""
    import json

    phase_gate = automode.phase_gate
    notes = []
    for pr, head, cwd in merges:
        top = automode.working_tree(cwd)
        matched = runs_of(runs, top)
        if len(matched) != 1:
            text = (f"this session has open automode runs in {len(runs)} work trees, and the hook cannot tell "
                    f"the run of a merge in {top}")
            for folder, _, _ in runs:
                store_check(automode, folder, session, pr, head, "blocked", "run", None, text)
            return block(text, "run the merge in the work tree of its run, or in the work tree of its ticket")
        folder, state, _ = matched[0]
        default = phase_gate.default_ref(top)
        stale = origin_difference(automode, top, default)
        if stale:
            store_check(automode, folder, session, pr, head, "blocked", "origin", None, stale)
            return block(stale, "run `git fetch origin`, then merge again")
        modes, _ = automode.gate_modes(top, default)
        try:
            automode.gate_git(top, "cat-file", "-e", f"{head}^{{commit}}")
        except phase_gate.CannotDecide:
            raise phase_gate.CannotDecide(f"the head commit {head} is not in the local repository") from None
        if automode.SETTINGS_FILE in automode.changed_files(top, default, head):
            text = f"the PR changes the gate settings file {automode.SETTINGS_FILE}"
            store_check(automode, folder, session, pr, head, "blocked", "settings", None, text)
            return block(text, "leave this merge to the user, and report the PR as waiting for the user's merge")
        # The checks of the head (#793) block in every mode: the gate settings file has no key for them.
        try:
            rollup_state, names = head_checks(automode, top, head)
        except Unchecked as error:
            text = f"the hook cannot read the checks of the head {head}: {error}"
            store_check(automode, folder, session, pr, head, "blocked", "checks", None, text)
            return block(text, CHECKS_UNREAD)
        if rollup_state not in (None, "SUCCESS"):
            text = automode.checks_text(head, rollup_state, names)
            store_check(automode, folder, session, pr, head, "blocked", "checks", None, text)
            return block(text, CHECKS_WAIT if rollup_state in automode.PENDING_STATES else CHECKS_FIX)
        # The merge-permit gate (#851): the step script stores a merge permit after its checks of the ticket.
        mode = modes["permit"]
        if mode == "off":
            store_check(automode, folder, session, pr, head, "passed", "permit", mode, "the merge-permit gate is off")
        else:
            permitted, text = automode.permit_for(state, pr, head)
            if permitted:
                store_check(automode, folder, session, pr, head, "passed", "permit", mode, text)
            elif mode == "observe":
                store_check(automode, folder, session, pr, head, "observed", "permit", mode, text)
                notes.append(f"The merge-permit gate of matt-automode is in observe mode, so this merge goes through. "
                             f"In enforce mode it would block the merge of {head}: {text}. Before a merge, run "
                             f"{automode.COMMAND} ticket permit <N> --pr <PR>. The run state records this "
                             "observation; report it in the final report.")
            else:
                store_check(automode, folder, session, pr, head, "blocked", "permit", mode, text)
                return block(f"the merge-permit gate failed for {head}: {text}",
                             f"get the merge permit of the ticket: {automode.COMMAND} ticket permit <N> --pr <PR>, "
                             "then merge with the command that it prints")
        mode = modes["verify"]
        if mode == "off":
            store_check(automode, folder, session, pr, head, "passed", "verify", mode, "the verify gate is off")
            continue
        passed, text = automode.verify_check(top, default, head, state)
        if passed:
            store_check(automode, folder, session, pr, head, "passed", "verify", mode, text)
        elif mode == "observe":
            store_check(automode, folder, session, pr, head, "observed", "verify", mode, text)
            notes.append(f"The verify gate of matt-automode is in observe mode, so this merge goes through. In "
                         f"enforce mode it would block the merge of {head}: {text}. The run state records "
                         "this observation; report it in the final report.")
        else:
            store_check(automode, folder, session, pr, head, "blocked", "verify", mode, text)
            return block(f"the verify gate failed for {head}: {text}",
                         "run the project's verify skill on the content that you merge, commit and push any "
                         "change, then merge again with the new head SHA")
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "additionalContext": " ".join(notes)}}))
    return 0


def verify_skill_name(payload: dict, event: object, tool: object) -> str | None:
    """Return the name of the verify skill that started, such as verify or apps/web:verify, or None."""
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        if isinstance(response, dict) and response.get("success") is False:
            return None
        name = arguments.get("skill") if isinstance(arguments, dict) else None
    elif event == "UserPromptExpansion" and payload.get("command_source") == PROJECT_SOURCE:
        name = payload.get("command_name")
    else:
        return None
    return name if isinstance(name, str) and (name == VERIFY or name.endswith(":" + VERIFY)) else None


def skill_loaded(payload: dict, event: object, tool: object) -> bool:
    """Return whether the session loads the matt-automode skill: a Skill tool call that did not fail, or a typed
    skill command."""
    if event == "PostToolUse" and tool == "Skill":
        arguments, response = payload.get("tool_input"), payload.get("tool_response")
        if isinstance(response, dict) and response.get("success") is False:
            return False
        name = arguments.get("skill") if isinstance(arguments, dict) else None
    elif event == "UserPromptExpansion":
        name = payload.get("command_name")
    else:
        return False
    return isinstance(name, str) and name in SKILL_NAMES


def skill_load_line(payload: dict) -> str:
    """Return the line of context for a session that loads the matt-automode skill (#767).

    It names init when the working tree of the call has no open automode run,
    and status when it has one. When the hook cannot tell, it names status,
    which names init when no run is open. It reads only.
    """
    command = f'python3 "{sibling()}"'
    status_only = (f"matt-automode: run {command} status from the checkout where the session started, and follow "
                   "its steps and its Next: line; it names init when no automode run is open.")
    cwd = payload_cwd(payload)
    if cwd is None:
        return status_only
    try:
        import matt_automode as automode

        top = automode.working_tree(cwd)
        folder = automode.find_run(top)
        slug = automode.load(folder)["slug"] if folder else None
    except Exception:
        return status_only
    if folder is None:
        return (f"matt-automode: no automode run is open in {top}. Run {command} init <slug> from the checkout "
                f"where the session started, then {command} status, and follow its steps and its Next: line.")
    return (f"matt-automode: the automode run {slug} is open in {folder}. Run {command} status, and follow its "
            "steps and its Next: line.")


def verify_problem(name: str, event: object, top: str) -> str | None:
    """Return why a start of the verify skill is not a run of the project's verify skill, or None."""
    if name != VERIFY:
        prefix = name[:-len(":" + VERIFY)]
        import t3_project_lead_hook as lead

        parts = prefix.split("/")
        path = os.path.join(prefix, SKILL_FILE)
        if (not prefix or os.path.isabs(prefix) or ".." in parts or not os.path.isfile(os.path.join(top, path))
                or not lead.git(top, "ls-files", "--", path)):
            return f"{path} is not a tracked file of the work tree {top}"
        return None
    if event == "PostToolUse":
        home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        for path in (os.path.join(home, personal) for personal in PERSONAL_SKILLS):
            if os.path.exists(path):
                return (f"the personal skill {path} has the name {VERIFY} too, so the hook cannot tell which "
                        "skill ran; type /verify, which names its source")
    return None


def handle(automode, payload: dict, event: str, session: str, runs: list, merges, skill: str | None) -> int:
    import json

    if event == "SessionStart":
        opened = " ".join(f"An automode run is open: {state.get('slug')}, in {folder}." for folder, state, _ in runs)
        text = f'{opened} Before the next step, run: python3 "{sibling()}" status, and follow its Next: line.'
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}))
        return 0
    if skill is not None:
        cwd = payload_cwd(payload)
        if cwd is None:
            return 0
        top = automode.working_tree(cwd)
        problem = verify_problem(skill, event, top)
        if problem is not None:
            if event == "PostToolUse":
                print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                                  f"The automode hook stores no verify run for this skill: {problem}."}}))
            return 0
        run = automode.verify_run(top, session)
        for folder, _, _ in call_runs(automode, runs, cwd):
            automode.add_record(folder, "verify_runs", run)
        return 0
    if merges:
        return check_merges(automode, runs, session, merges)
    return 0


def main() -> int:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    merge_call = False
    try:
        raw = sys.stdin.read()
        folder = state_dir()
        try:
            names = [name for name in os.listdir(folder) if not name.startswith(".")]
        except (FileNotFoundError, NotADirectoryError):
            names = []
        except OSError:
            names = None  # The folder cannot be listed; the hook looks for the record of the session.
        # Fast path, with no JSON import: a session with a record has its ID in the payload.
        if (names is not None and SCRIPT_NAME not in raw and SKILL_WORD not in raw
                and not any(name in raw for name in names)):
            return 0
        import json

        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return 0
        event, tool = payload.get("hook_event_name"), payload.get("tool_name")
        # A skill load is a PostToolUse or a UserPromptExpansion event, never a merge call; the line blocks nothing.
        if skill_loaded(payload, event, tool):
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                                     "additionalContext": skill_load_line(payload)}}))
            return 0
        session = session_id(payload)
        if session is None:
            return 0
        stepped = False
        if event == "PreToolUse" and tool in SHELL_TOOLS and SCRIPT_NAME in raw:
            try:
                stepped = record_session(payload, folder, session)
            except Exception:
                pass
        record = read_record(folder, session)
        command = shell_command(payload) if tool in SHELL_TOOLS else None
        merge_call = event == "PreToolUse" and (tool == MERGE_TOOL or (command is not None
                                                                      and may_name_gh(command)))
        if record is None:
            path = os.path.join(folder, session)
            if not (merge_call and record_exists(path)):
                return 0
            try:
                if not call_merges(payload, tool, command):
                    return 0
            except Exception:
                pass
            return block(f"the session record {path} cannot be read",
                         "report the file to the user; the user checks it or removes it")
        skill = verify_skill_name(payload, event, tool)
        resumed = event == "SessionStart" and payload.get("source") in ("compact", "resume")
        if not (merge_call or stepped or resumed or skill):
            return 0
    except Exception:
        return 0
    try:
        merges, unreadable = None, None
        if merge_call:
            try:
                merges = call_merges(payload, tool, command)
            except Unreadable as error:
                unreadable = str(error)
            if not merges and unreadable is None and not stepped:
                return 0
        import matt_automode as automode

        runs = owned_runs(automode, record, session)
        if not runs:
            return 0
        if unreadable is not None:
            for run_folder, _, _ in call_runs(automode, runs, payload_cwd(payload)):
                store_check(automode, run_folder, session, None, None, "blocked", "read", None, unreadable)
            return block_call(unreadable)
        try:
            return handle(automode, payload, event, session, runs, merges, skill)
        except Exception as error:
            if merge_call and merges:
                text = f"the hook cannot check this merge: {type(error).__name__}: {error}"
                try:
                    for run_folder, _, _ in runs:
                        store_check(automode, run_folder, session, None, None, "blocked", "error", None, text)
                except Exception:
                    pass
            raise
    except Exception as error:
        if merge_call and (merges is None or merges or unreadable is not None):
            return block(f"the hook cannot check this merge: {type(error).__name__}: {error}",
                         "fix the cause, then merge again; when the cause is outside the run, report it to the user")
        return 0


if __name__ == "__main__":
    sys.exit(main())
