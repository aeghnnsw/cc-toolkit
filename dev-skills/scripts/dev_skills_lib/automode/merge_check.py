"""The merge check of matt_automode_hook.py: the merges of a call, and the checks of each merge.

A merge is (PR selector or None, pinned head SHA, folder of the merge). shell_merges reads the merges of a shell call,
and tool_merge reads the merge of a call of the T3 merge tool; each raises Unreadable for a call that may merge in a
form that the hook cannot read. check_merges checks each merge in its run: the default branch, the gate settings file,
the checks of the head, and the merge-permit and verify gates.

The hook imports this module inside the functions that use it, after its fast path. The host runs the hook as
__main__, so check_merges gets the hook module as an argument for block, runs_of, and store_check. pr_merge and
origin_slug import t3_project_lead_hook, a sibling of the hook, for its git helpers, as the hook does.
"""
from __future__ import annotations

import json
import os
import re
import subprocess

from dev_skills_lib import shellwords
from dev_skills_lib.automode.limits import limits_checked
from dev_skills_lib.automode.call_text import (
    APPENDER_VALUES, APPENDERS, EXPANSION_CODE, GH_NAME, NO_MERGE_TOPS, PR_SAFE, QUOTES, RUN_TOPS, Unreadable,
    call_commands, command_words, data_command, data_reaches_code, event_check, may_name_gh, names_merge, read_call,
    risky_prefix, safe_gh, stdin_runner, strip_data_heredocs, strip_heredoc, text_check, word_check)

SHA = re.compile(r"[0-9a-f]{40}")
# The checks of the head commit of a merge (#793): GitHub's rollup state decides, as on the merge box of a PR.
# dev_skills_lib/automode/github.py holds the rollup fields and the rules (#851), which the merge permit of the step
# script shares; %s takes its ROLLUP, which the hook reads through the step script.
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
# gh api documents these placeholders; the shell reads a brace with no comma as a plain word.
PLACEHOLDER = re.compile(r"\{(owner|repo|branch)\}")
GH_EXPANSION = re.compile(r"\$\{?[^\s}]*gh", re.IGNORECASE)
WRAPPER_SHELLS = frozenset({"bash", "sh", "zsh"})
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
    """Return the options of a `gh api` call as (name, value), and each argument as ("", word).

    The name is the long name of an option that takes a value, also of its
    short form, and the name as written of a flag: `-iXPUT` gives ("-i", "")
    and ("--method", "PUT"). Short options group as gh reads them. Raise
    Unreadable for an unknown option or a word that the hook cannot know.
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


def graphql_read(options: list[tuple[str, str]]) -> bool:
    """Recognize one inline GraphQL query. A document can also contain a separate mutation."""
    if [value for name, value in options if not name] != ["graphql"]:
        return False
    queries = []
    for name, value in options:
        if name in ("--field", "--raw-field"):
            key, _, field = value.partition("=")
            if not re.fullmatch(r"[A-Za-z_]\w*", key):
                return False
            if key == "query":
                queries.append(field.strip())
        elif name != "--jq" and names_merge(value):
            return False
    return (len(queries) == 1 and queries[0].endswith("}")
            and bool(re.match(r"(?:query\b|\{)", queries[0])) and not re.search(r"\bmutation\b", queries[0]))


def api_call(words: list[str | None], risky: bool) -> None:
    """Raise Unreadable for a `gh api` write that names a merge or reads its request from a file."""
    method, write, files, values = None, False, False, []
    options = api_options(words)
    for name, value in options:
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
    if not risky and method in (None, "POST") and graphql_read(options):
        return
    if any(names_merge(value) for value in values):
        raise Unreadable("the `gh api` write names a merge; merge with gh pr merge")


def gh_call(words: list[str | None], cwd: str | None, command: str, wrapper: str | None, risky: bool):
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
            api_call(words, risky)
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
        return gh_call(words, cwd, command, wrapper, risky)
    if data_command(words):
        for word in words[1:] if risky else []:
            if word is not None:
                word_check(word, command)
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
            gh_call(words[index:], cwd, command, wrapper=name, risky=risky)
            return None
        word_check(word)
    return None


def shell_merges(command: str, cwd: str | None, wrapper: str | None = None) -> list[tuple[str | None, str, str]]:
    """Return each merge of a shell command; raise Unreadable for a call that may merge and that the hook cannot read."""
    if not may_name_gh(command):
        return []
    command = strip_data_heredocs(PLACEHOLDER.sub(r"\1", command))
    commands = None if EXPANSION_CODE.search(command) else shellwords.command_list(command, cwd)
    if commands is None:
        if not read_call(command):
            text_check(strip_heredoc(command))
        return []
    text = command.translate(QUOTES)
    raw, operators = call_commands(command.rstrip("\n"))
    unquoted = [command_words(" ".join(words).translate(QUOTES)) or words for words in raw]
    risky = data_reaches_code(unquoted, any(op in ("|", "|&") for op in operators))
    prefix = risky_prefix(commands, operators, command) if risky else 0
    event_check(strip_heredoc(command).translate(QUOTES), risky)
    merges, seen = [], 0
    for index, (words, word_cwd) in enumerate(commands):
        seen += sum(len(GH_NAME.findall(word)) for word in words if word is not None)
        merge = command_merge(words, word_cwd, command, text, wrapper, index < prefix)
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


def check_merges(hook, automode, runs: list, session: str, merges) -> int:
    """Check each merge of the call, in the work tree of its folder and in its run; return the exit status."""
    phase_gate = automode.phase_gate
    notes = []
    for pr, head, cwd in merges:
        top = automode.working_tree(cwd)
        matched = hook.runs_of(runs, top)
        if len(matched) != 1:
            text = (f"this session has open automode runs in {len(runs)} work trees, and the hook cannot tell "
                    f"the run of a merge in {top}")
            for folder, _, _ in runs:
                hook.store_check(automode, folder, session, pr, head, "blocked", "run", None, text)
            return hook.block(text, "run the merge in the work tree of its run, or in the work tree of its ticket")
        folder, state, _ = matched[0]
        default = phase_gate.default_ref(top)
        stale = origin_difference(automode, top, default)
        if stale:
            hook.store_check(automode, folder, session, pr, head, "blocked", "origin", None, stale)
            return hook.block(stale, "run `git fetch origin`, then merge again")
        modes, _ = automode.gate_modes(top, default)
        try:
            automode.gate_git(top, "cat-file", "-e", f"{head}^{{commit}}")
        except phase_gate.CannotDecide:
            raise phase_gate.CannotDecide(f"the head commit {head} is not in the local repository") from None
        if automode.SETTINGS_FILE in automode.changed_files(top, default, head):
            text = f"the PR changes the gate settings file {automode.SETTINGS_FILE}"
            hook.store_check(automode, folder, session, pr, head, "blocked", "settings", None, text)
            return hook.block(text, "leave this merge to the user, and report the PR as waiting for the user's merge")
        # The checks of the head (#793) block in every mode: the gate settings file has no key for them.
        try:
            rollup_state, names = head_checks(automode, top, head)
        except Unchecked as error:
            text = f"the hook cannot read the checks of the head {head}: {error}"
            hook.store_check(automode, folder, session, pr, head, "blocked", "checks", None, text)
            return hook.block(text, CHECKS_UNREAD)
        if rollup_state not in (None, "SUCCESS"):
            text = automode.checks_text(head, rollup_state, names)
            hook.store_check(automode, folder, session, pr, head, "blocked", "checks", None, text)
            return hook.block(text, CHECKS_WAIT if rollup_state in automode.PENDING_STATES else CHECKS_FIX)
        if not limits_checked(top, default, state, pr, head):
            text = f"no limit comparison for this PR at {head}"
            hook.store_check(automode, folder, session, pr, head, "blocked", "limits", None, text)
            return hook.block(text, f"run {automode.COMMAND} ticket permit <N> --pr <PR> and use its merge command")
        # The merge-permit gate (#851): the step script stores a merge permit after its checks of the ticket.
        mode = modes["permit"]
        if mode == "off":
            hook.store_check(automode, folder, session, pr, head, "passed", "permit", mode,
                             "the merge-permit gate is off")
        else:
            permitted, text = automode.permit_for(state, pr, head)
            if permitted:
                hook.store_check(automode, folder, session, pr, head, "passed", "permit", mode, text)
            elif mode == "observe":
                hook.store_check(automode, folder, session, pr, head, "observed", "permit", mode, text)
                notes.append(f"The merge-permit gate of matt-automode is in observe mode, so this merge goes through. "
                             f"In enforce mode it would block the merge of {head}: {text}. Before a merge, run "
                             f"{automode.COMMAND} ticket permit <N> --pr <PR>. The run state records this "
                             "observation; report it in the final report.")
            else:
                hook.store_check(automode, folder, session, pr, head, "blocked", "permit", mode, text)
                return hook.block(f"the merge-permit gate failed for {head}: {text}",
                                  f"get the merge permit of the ticket: {automode.COMMAND} ticket permit <N> "
                                  "--pr <PR>, then merge with the command that it prints")
        mode = modes["verify"]
        if mode == "off":
            hook.store_check(automode, folder, session, pr, head, "passed", "verify", mode, "the verify gate is off")
            continue
        passed, text = automode.verify_check(top, default, head, state)
        if passed:
            hook.store_check(automode, folder, session, pr, head, "passed", "verify", mode, text)
        elif mode == "observe":
            hook.store_check(automode, folder, session, pr, head, "observed", "verify", mode, text)
            notes.append(f"The verify gate of matt-automode is in observe mode, so this merge goes through. In "
                         f"enforce mode it would block the merge of {head}: {text}. The run state records "
                         "this observation; report it in the final report.")
        else:
            hook.store_check(automode, folder, session, pr, head, "blocked", "verify", mode, text)
            return hook.block(f"the verify gate failed for {head}: {text}",
                              "run the project's verify skill on the content that you merge, commit and push any "
                              "change, then merge again with the new head SHA")
    if notes:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                 "additionalContext": " ".join(notes)}}))
    return 0
