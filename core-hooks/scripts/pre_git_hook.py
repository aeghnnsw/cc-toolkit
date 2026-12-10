#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///
"""Cross-runtime policy hook for git operations."""

import json
import os
import re
import sys
from collections import namedtuple

try:
    from core_hooks_lib.command_texts import nested_segments
    # The text that a command receives for a shell word, without its quotes and
    # escapes. Expansions stay as written.
    from core_hooks_lib.zsh_words import unquote as received_word
    from core_hooks_lib.command_wrappers import (
        PROCESS_WRAPPERS,
        SHELL_PROGRAMS,
        SHELL_VALUE_OPTIONS,
        SIMPLE_WRAPPERS,
    )
    from core_hooks_lib.git_branches import extract_branch_name
    from core_hooks_lib.git_grep import plain_grep_escape
    from core_hooks_lib.git_words import (
        ASSIGNMENTS,
        GIT_VALUE_OPTIONS,
        GIT_WORDS,
        SEGMENT_START,
        GitOptions,
        option_value,
        raw_shell_words,
        shell_words,
        short_option_letters,
        word_matches,
    )
    from core_hooks_lib.hook_errors import exit_after_error
    # A word with `$` or a backtick: the hook cannot read the text that the
    # command receives for it.
    from core_hooks_lib.shell_commands import holds_expansion as hides_word
    from core_hooks_lib.shell_lexer import UNREADABLE_REASON, UnreadableCommand
    from hook_payload import ANTIGRAVITY, block_status, get_shell_command, host_argument
except BaseException as import_error:
    if __name__ != "__main__":
        raise
    # Without its helpers, the hook cannot check the tool call, so it blocks,
    # also when a module exits or is interrupted as it loads (#710). Status 2
    # blocks on every host: Claude Code blocks on it, and the Codex and
    # Antigravity wrappers block on each status other than 0.
    print(
        "BLOCKED: The core-hooks git policy hook failed, so it cannot check "
        f"this tool call. Error: {type(import_error).__name__}: {import_error}",
        file=sys.stderr,
    )
    sys.exit(2)


VALID_PREFIXES = ['feat-', 'bugfix-', 'doc-', 'refactor-', 'chore-', 'test-']

# Match AI tool attribution forms, not product names: a tool's name alone is
# descriptive, as in the commit subject "Add a Claude Code hook" (#236).
AI_TOOL_NAME = r'\[?(?:Claude(?:[ \t]+Code)?|Codex(?:[ \t]+CLI)?|Anthropic|OpenAI)\b'
CO_AUTHOR_TRAILER = r'Co-?Authored-?By:'
ATTRIBUTION_PATTERNS = [
    # Attribution wording, e.g. `Generated with [Claude Code](...)`.
    r'(?:Generated|Created|Written|Authored|Co-?authored)'
    r'[ \t]+(?:with|by)[ \t]+' + AI_TOOL_NAME,
    # Attribution trailer, e.g. `Co-Authored-By: Claude <noreply@...>`. A
    # trailer that names a person stays allowed. The match starts at a line
    # start and skips to the first trailer on the line; a later trailer
    # reaches no text that the first one misses. A search from every trailer
    # would read the rest of the line again from each one, which is quadratic
    # (#280). `(?:(?!X)[^\n])*` cannot pass the first X. It needs no atomic
    # group, which Python 3.11 added. The block message names the `shown`
    # group, from the trailer word on (#687).
    r'(?m)^(?:(?!' + CO_AUTHOR_TRAILER + r')[^\n])*(?P<shown>' + CO_AUTHOR_TRAILER
    + r'[^\n]*?(?:Claude|Codex|Anthropic|OpenAI)\b)',
    r'claude\.ai/code',
    r'claude\.com/claude-code',
    r'noreply@anthropic\.com',
    # The host is `openai.com` or `www.openai.com`. A docs URL on another
    # subdomain, such as `developers.openai.com/codex/hooks`, passes (#687).
    r'(?<![\w.-])(?:www\.)?openai\.com/codex',
    r'noreply@openai\.com',
]
# The most characters of the matched text that a block message names.
MAX_SHOWN_CHARS = 200

# gh subcommands whose text can carry attribution: a PR or issue body or
# comment, or the squash commit message of `gh pr merge` (#455).
GH_CONTRIBUTIONS = {
    'pr': {'create', 'edit', 'comment', 'review', 'merge'},
    'issue': {'create', 'edit', 'comment'},
}
# A Markdown heading of a test-plan section, at a line start or at the start
# of a quoted body (#455).
TEST_PLAN_HEADING_RE = re.compile(r'(?im)(?:^|(?<=["\']))#{1,6}[ \t]*test plan\b')
MAX_BODY_FILE_BYTES = 1 << 20

# Commands at the start of one segment, after leading assignments, that the
# bulk-add and contribution rules read.
GIT_ADD_RE = re.compile(SEGMENT_START + ASSIGNMENTS + GIT_WORDS + r'add(?=[ \t]|$)')
GIT_COMMIT_RE = re.compile(SEGMENT_START + ASSIGNMENTS + GIT_WORDS + r'commit(?=[ \t]|$)')
GH_RE = re.compile(SEGMENT_START + ASSIGNMENTS + r'gh(?=[ \t]|$)')
COMMAND_PREFIX_RE = re.compile(SEGMENT_START + ASSIGNMENTS)
# Pathspecs that name the whole working tree.
BULK_PATHSPECS = {'.', './', ':/'}
# Programs that run the command in their arguments, such as
# `timeout 60 git commit`, and programs that run a command string.
WRAPPER_PROGRAMS = set(SIMPLE_WRAPPERS) | set(PROCESS_WRAPPERS) | {'env', 'sudo'}
LAUNCHER_PROGRAMS = SHELL_PROGRAMS | {'eval', 'trap'}
# A mention of a contribution command anywhere in the text.
CONTRIBUTION_MENTION_RE = re.compile(
    r'\b(?:commit|pr[ \t]+(?:create|edit|comment|review|merge)'
    r'|issue[ \t]+(?:create|edit|comment))\b'
)
COMMIT_FILE_OPTIONS = GitOptions(set('F'), {'--file'})
GH_BODY_FILE_OPTIONS = GitOptions(set('F'), {'--body-file'})
# Options of `gh pr merge` that take a value (gh 2.x); see read_merge.
MERGE_VALUE_OPTIONS = GitOptions(set('AbFRt'), {
    '--author-email', '--body', '--body-file', '--match-head-commit',
    '--repo', '--subject',
})
FULL_SHA_RE = re.compile(r'[0-9a-fA-F]{40}')
# The values that gh reads as true in `--flag=<value>`.
PFLAG_TRUE_VALUES = {'1', 't', 'T', 'true', 'TRUE', 'True'}
# A short flag of `gh pr merge`, also in a bundle with no value letter before
# it, as in `-ds`: `-s` (`--squash`) and `-h` (`--help`).
SHORT_BUNDLE_PREFIX = '-[^-' + ''.join(sorted(MERGE_VALUE_OPTIONS.letters)) + ']*'
SQUASH_FLAG_RE = re.compile(SHORT_BUNDLE_PREFIX + 's')
HELP_FLAG_RE = re.compile(SHORT_BUNDLE_PREFIX + 'h')
MergeReading = namedtuple('MergeReading', 'pinned squash')
PATHSPEC_FILE_OPTION = GitOptions(set(), {'--pathspec-from-file'})


def block(reason, host=None):
    print(f"BLOCKED: {reason}", file=sys.stderr)
    sys.exit(block_status(host))


def remind(message, host=None):
    """Show a reminder to the user and the agent, then allow the command.

    `systemMessage` reaches only the user; `additionalContext` reaches the
    agent. An Antigravity PreToolUse hook has no channel for a message that
    allows the command, so in Antigravity mode the reminder is dropped.
    """
    if host == ANTIGRAVITY:
        sys.exit(0)
    print(json.dumps({
        "systemMessage": message,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": message,
        },
    }))
    sys.exit(0)


def command_segments(command):
    """Return the segments of `nested_segments(command, 0)`, each once."""
    return list(dict.fromkeys(segment for segment, _ in nested_segments(command, 0)))


def is_bulk_add(segment):
    """Report whether `segment` is a `git add` of the whole working tree.

    A pathspec of `.`, `./`, or `:/` names the whole tree, and so does
    `-A`/`--all` with no pathspec (#455). `-A <path>` is allowed: since Git
    2.0, `git add <path>` stages removals under the path too.
    """
    match = GIT_ADD_RE.match(segment)
    if not match:
        return False
    words = shell_words(segment[match.end():])
    add_all = False
    pathspecs = []
    for word in words:
        if word == '--':
            pathspecs.extend(words)
        elif word.startswith('--'):
            add_all = add_all or word == '--all'
            pathspec_file = option_value(word, words, PATHSPEC_FILE_OPTION)
            if pathspec_file is not None:
                pathspecs.append(pathspec_file)
        elif word.startswith('-') and word != '-':
            add_all = add_all or 'A' in short_option_letters(word)
        else:
            pathspecs.append(word)
    if any(pathspec in BULK_PATHSPECS for pathspec in pathspecs):
        return True
    return add_all and not pathspecs


def has_bulk_add(command):
    """Report whether a command that `command` runs is a bulk `git add`."""
    return any(is_bulk_add(text) for text in invocations(command))


def program_name(word):
    """Return the program that the shell word `word` names, without a folder."""
    return os.path.basename(received_word(word))


def invocations(command, depth=0):
    """Yield the text of each command that `command` runs.

    The command after a wrapper such as `timeout 60` or `sudo`, and each
    command of a substitution, a `sh -c` string, `eval`, or a `trap` word,
    counts too. A `git` or `gh` that a path or a backslash names, such as
    `/usr/bin/git`, becomes `git` or `gh`, so that the segment rules read it
    (#455).
    """
    for segment, level in dict.fromkeys(nested_segments(command, depth)):
        yield from segment_invocations(segment, level)


def segment_program(segment):
    """Return the program that one segment runs and the text after it.

    The program is a name without a folder. A wrapper such as `timeout 60`
    or `sudo` is skipped with its options and arguments, up to a git, gh,
    shell, eval, or trap word. Return (None, '') when no such word follows a
    wrapper.
    """
    start = COMMAND_PREFIX_RE.match(segment).end()
    for index, match in enumerate(word_matches(segment[start:])):
        name = program_name(match.group())
        if (
            name in ('git', 'gh')
            or name in LAUNCHER_PROGRAMS
            or (index == 0 and name not in WRAPPER_PROGRAMS)
        ):
            return name, segment[start + match.end():]
    return None, ''


def received_words(text):
    """Return the words of `text` as the command receives them."""
    return [received_word(word) for word in raw_shell_words(text)]


def segment_invocations(segment, depth):
    """Yield the text of each command that one segment runs; see invocations."""
    name, rest = segment_program(segment)
    if name == 'eval':
        yield from invocations(' '.join(received_words(rest)), depth + 1)
    elif name == 'trap':  # Each word can be the trap string (#913).
        for word in received_words(rest):
            yield from invocations(word, depth + 1)
    elif name in SHELL_PROGRAMS:
        string = shell_command_string(received_words(rest))
        if string is not None:
            yield from invocations(string, depth + 1)
    elif name:
        yield name + rest


def shell_command_string(arguments):
    """Return the `-c` command string of `<shell> <arguments>`, or None.

    Without `-c`, the shell reads a script file or standard input, whose
    commands are not in its arguments.
    """
    words = iter(arguments)
    has_string = False
    for word in words:
        if word == '--':
            break
        if word in SHELL_VALUE_OPTIONS:
            next(words, None)  # skip the option value
        elif word.startswith('-') and not word.startswith('--'):
            has_string = has_string or 'c' in word[1:]
        elif not word.startswith(('--', '+')):
            return word if has_string else None
    return next(words, None) if has_string else None


def contribution_kind(segment):
    """Return the contribution command that `segment` starts with, or None.

    The kinds are 'commit' for `git commit`, and 'pr <subcommand>' or
    'issue <subcommand>' for the gh subcommands in GH_CONTRIBUTIONS. As for
    the branch rule, the command must start the segment, so text that only
    mentions it, such as a `git grep` pattern, does not count (#455).
    """
    if GIT_COMMIT_RE.match(segment):
        return 'commit'
    match = GH_RE.match(segment)
    if not match:
        return None
    words = list(shell_words(segment[match.end():]))
    if words[:1] == ['help']:  # `gh help <command>` prints help and runs nothing.
        return None
    if words and hides_word(words[0]):
        # The hook cannot read the gh command, as in `gh $CMD`, so it reads
        # it as a merge, the command with the strictest rule (#710).
        return 'pr merge'
    for index, word in enumerate(words[:-1]):
        if word in GH_CONTRIBUTIONS:
            subcommand = words[index + 1]
            if word == 'pr' and hides_word(subcommand):
                return 'pr merge'
            if subcommand in GH_CONTRIBUTIONS[word]:
                return f'{word} {subcommand}'
            return None
    return None


def runs_hidden_commands(segment):
    """Report whether `segment` runs `eval` or `trap`, whose words can hide
    commands, or a shell with no `-c` string, which reads a script file or
    standard input, such as a heredoc (#455)."""
    name, rest = segment_program(segment)
    return name in ('eval', 'trap') or (
        name in SHELL_PROGRAMS and shell_command_string(received_words(rest)) is None
    )


def git_directory(segment, cwd):
    """Return the folder where the git command of `segment` runs: `cwd`
    after each `git -C <dir>` option."""
    words = shell_words(segment)
    for word in words:
        if word == 'git':
            break
    for word in words:
        if word == '-C':
            cwd = os.path.join(cwd, os.path.expanduser(next(words, '')))
        elif not word.startswith('-'):
            break
        elif word in GIT_VALUE_OPTIONS:
            next(words, None)  # skip the option value
    return cwd


def read_body_file(path):
    """Return the start of the regular file at `path`, or '' when it cannot
    be read. A FIFO or device is not read, so the hook cannot hang."""
    try:
        if not os.path.isfile(path):
            return ''
        with open(path, encoding='utf-8', errors='replace') as body_file:
            return body_file.read(MAX_BODY_FILE_BYTES)
    except OSError:
        return ''


def body_file_texts(segment, kind, cwd):
    """Yield the text of each file that a contribution segment reads its
    message or body from (#455).

    A path resolves against `cwd`, and for git after `-C`. `-` reads
    standard input, whose heredoc is in the command text. A missing file can
    be one that the same command writes, so it is skipped.
    """
    if kind == 'commit':
        options = COMMIT_FILE_OPTIONS
        cwd = git_directory(segment, cwd)
        words = shell_words(segment[GIT_COMMIT_RE.match(segment).end():])
    else:
        options = GH_BODY_FILE_OPTIONS
        words = shell_words(segment[GH_RE.match(segment).end():])
    for word in words:
        if word == '--':
            return
        path = option_value(word, words, options)
        if path and path != '-':
            yield read_body_file(os.path.join(cwd, os.path.expanduser(path)))


def read_merge(segment):
    """Return the MergeReading of a `gh pr merge` segment.

    gh uses the last value of an option, so each `--match-head-commit` value
    must be a literal full 40-digit SHA. `--disable-auto` merges nothing. With
    `--help` or `-h`, gh prints help and merges nothing, so the reading needs
    no pin and gets no squash reminder. The value of another option, such as
    `--body`, and each word after `--` is not a pin or a flag. A word that
    the hook cannot read, such as `"$SHA"`, can add a pin or an option, so
    the merge blocks (#710).
    """
    words = shell_words(segment[GH_RE.match(segment).end():])
    pins = []
    flags = {}
    for word in words:
        if word == '--':
            break
        if hides_word(word):
            return MergeReading(False, False)
        name, equals, flag = word.partition('=')
        if name in ('--disable-auto', '--help', '--squash'):
            flags[name] = not equals or flag in PFLAG_TRUE_VALUES
            continue
        if SQUASH_FLAG_RE.match(word):
            flags['--squash'] = True
        if HELP_FLAG_RE.match(word):
            flags['--help'] = True
        value = option_value(word, words, MERGE_VALUE_OPTIONS)
        if value is None:
            continue
        if hides_word(value):
            return MergeReading(False, False)
        if name == '--match-head-commit':
            pins.append(value)
    if flags.get('--help'):
        return MergeReading(True, True)
    pinned = bool(pins) and all(FULL_SHA_RE.fullmatch(pin) for pin in pins)
    return MergeReading(flags.get('--disable-auto') or pinned, flags.get('--squash', False))


def payload_cwd(input_data):
    """Return the `cwd` of the hook payload, or the process cwd."""
    cwd = input_data.get('cwd') if isinstance(input_data, dict) else None
    return cwd if isinstance(cwd, str) and cwd else os.getcwd()


def find_attribution(texts):
    """Return the attribution text of the first pattern that one of `texts`
    matches, cut at MAX_SHOWN_CHARS characters, or None."""
    for pattern in ATTRIBUTION_PATTERNS:
        for text in texts:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                shown = match.groupdict().get('shown') or match.group(0)
                if len(shown) > MAX_SHOWN_CHARS:
                    shown = shown[:MAX_SHOWN_CHARS] + '...'
                return shown
    return None


def check_branch_names(command):
    """Return (invalid, saw_valid): the first created branch with no valid
    prefix, or None, and whether a created branch has a valid prefix.

    Each command is read on its own, so that a listing, a deletion, or an
    earlier valid creation in a compound command cannot mask an invalid
    creation (#107).
    """
    invalid = None
    saw_valid = False
    for segment in command_segments(command):
        name = extract_branch_name(segment)
        if not name:
            continue
        if any(name.startswith(p) for p in VALID_PREFIXES):
            saw_valid = True
        elif invalid is None:
            invalid = name
    return invalid, saw_valid


def block_bulk_add(command, host):
    """Block a `git add` of the whole working tree."""
    if has_bulk_add(command):
        block(
            "Bulk git add operations are prohibited. "
            "Use specific file names instead of 'git add .', 'git add -A', "
            "or 'git add --all'.",
            host,
        )


def read_contributions(command):
    """Return (contributions, is_contribution_cmd): each (text, kind) of a
    contribution command that `command` runs, and whether the attribution
    rule and the contribution reminder apply.

    They apply once the command runs a contribution command. When the text
    only mentions one, a segment that can hide commands
    (runs_hidden_commands) also makes them apply.
    """
    contributions = []
    for text in invocations(command):
        kind = contribution_kind(text)
        if kind:
            contributions.append((text, kind))
    is_contribution_cmd = bool(contributions) or (
        bool(CONTRIBUTION_MENTION_RE.search(command))
        and any(runs_hidden_commands(segment) for segment in command_segments(command))
    )
    return contributions, is_contribution_cmd


def contribution_texts(command, contributions, cwd):
    """Return (texts, pull_request_texts) for the attribution and test plan
    rules: the whole command, heredoc bodies included, so that a message
    built in an earlier segment is checked too, then the text of each body
    file. The second list holds the command and the body files of a PR
    description."""
    texts = [command]
    pull_request_texts = [command]
    for segment, kind in contributions:
        for text in body_file_texts(segment, kind, cwd):
            texts.append(text)
            if kind in ('pr create', 'pr edit'):
                pull_request_texts.append(text)
    return texts, pull_request_texts


def block_attribution(is_contribution_cmd, texts, host):
    """Block AI attribution in one of `texts`, for a contribution command."""
    attribution = find_attribution(texts) if is_contribution_cmd else None
    if attribution:
        block(
            f"AI tool attribution detected in git operation: '{attribution}'. "
            "Remove AI contribution messages from commit messages, "
            "issues, and PR descriptions/comments.",
            host,
        )


def block_test_plan(contributions, pull_request_texts, host):
    """Block a test plan heading in a PR description."""
    if any(kind in ('pr create', 'pr edit') for _, kind in contributions) and any(
        TEST_PLAN_HEADING_RE.search(text) for text in pull_request_texts
    ):
        block(
            "Test plan section detected in a PR description. A PR description "
            "must have no test plan section; drop the section.",
            host,
        )


def block_unpinned_merge(merges, host):
    """Block a `gh pr merge` that does not pin the full head SHA."""
    if not all(merge.pinned for merge in merges):
        block(
            "`gh pr merge` needs `--match-head-commit <full head SHA>`, so "
            "that it merges only the reviewed head. Write the 40-character "
            "SHA itself, and write no `gh pr` word with `$` or a backtick, "
            "because the hook cannot read it. Get the SHA with "
            "`gh pr view <PR> --json headRefOid --jq .headRefOid`.",
            host,
        )


def block_branch_prefix(command, host):
    """Block a created branch with no valid prefix. Return whether a created
    branch has a valid prefix."""
    invalid_branch, saw_valid_branch = check_branch_names(command)
    if invalid_branch:
        block(
            f"Branch name '{invalid_branch}' is invalid. "
            f"Branch name must start with one of: {', '.join(VALID_PREFIXES)}",
            host,
        )
    return saw_valid_branch


def block_plain_grep_escape(command, host):
    """Block a `git grep -E` escape that macOS reads as a plain character."""
    for segment in command_segments(command):
        escape = plain_grep_escape(segment)
        if escape:
            block(
                f"`git grep -E` reads `{escape}` as the plain character "
                f"`{escape[1]}` on macOS and gives no error, so the search "
                "can miss lines or print nothing. Use `-P` instead of `-E`, "
                "and write a word boundary as `\\b`.",
                host,
            )


def remind_of_guidelines(contributions, is_contribution_cmd, merges, host):
    """Remind of the merge strategy and the contribution guidelines, where
    they apply; see `remind`."""
    reminders = []
    if not all(merge.squash for merge in merges):
        reminders.append(
            "Merge Strategy: Prefer --squash when merging PRs to keep history clean."
        )
    # A merge alone writes no new text in most cases, so it gets no contribution reminder.
    merges_only = contributions and all(kind == 'pr merge' for _, kind in contributions)
    if is_contribution_cmd and not merges_only:
        reminders.append(
            "Contribution Guidelines: Keep messages concise and accurate. "
            "Avoid AI attribution in commit messages, issues, or PR descriptions/comments."
        )
    if reminders:
        remind("\n".join(reminders), host)


def check_tool_call(host):
    """Read the hook payload on stdin, then block, remind, or allow.

    In Antigravity mode, stdout stays empty: a block is exit 3 with the
    reason on stderr, which the root hooks.json changes to 2, and an
    allowed command prints nothing.
    """
    input_data = json.loads(sys.stdin.read())

    command = get_shell_command(input_data)
    if command:
        block_bulk_add(command, host)
        # AI attribution blocks before the reminders below, so that a reminder
        # exit for `gh pr edit ... && gh pr merge` cannot skip the block.
        contributions, is_contribution_cmd = read_contributions(command)
        texts, pull_request_texts = contribution_texts(
            command, contributions, payload_cwd(input_data)
        )
        block_attribution(is_contribution_cmd, texts, host)
        block_test_plan(contributions, pull_request_texts, host)
        merges = [read_merge(segment) for segment, kind in contributions if kind == 'pr merge']
        block_unpinned_merge(merges, host)
        saw_valid_branch = block_branch_prefix(command, host)
        block_plain_grep_escape(command, host)
        remind_of_guidelines(contributions, is_contribution_cmd, merges, host)
        # The praise goes last: it is for the user, and the reminders above
        # must reach the agent. Antigravity mode drops it, as it drops the
        # reminders.
        if saw_valid_branch and host != ANTIGRAVITY:
            print(json.dumps({
                "systemMessage": "Branch Naming Convention: Using approved prefix - good practice!"
            }))

    sys.exit(0)


def main():
    """Check the tool call. A text that the hook cannot read, as the guard
    (`UnreadableCommand`), blocks with the guard's unreadable reason, not as a
    hook failure. Another error blocks it on every host, with the status of
    `hook_errors.error_status`."""
    host = None
    try:
        host = host_argument(sys.argv[1:])
        check_tool_call(host)
    except UnreadableCommand:
        block("The core-hooks git policy hook cannot read this command.\n"
              f"Reason: {UNREADABLE_REASON}", host)
    except Exception as error:
        exit_after_error("git policy hook", error, host)


if __name__ == "__main__":
    main()
