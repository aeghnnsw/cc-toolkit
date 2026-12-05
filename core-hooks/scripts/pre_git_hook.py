#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///
"""Cross-runtime policy hook for git operations."""

import json
import os
import re
import shlex
import sys
from collections import namedtuple

try:
    from hook_payload import ANTIGRAVITY, block_status, get_shell_command, host_argument
    from safety_guard import (
        CONTROL_PREFIXES,
        MAX_NESTED_SHELL_DEPTH,
        PROCESS_WRAPPERS,
        SHELL_PROGRAMS,
        SHELL_VALUE_OPTIONS,
        SIMPLE_WRAPPERS,
        UNREADABLE_REASON,
        UnreadableCommand,
        code_readings,
        exit_after_error,
        strip_heredoc_bodies,
    )
except Exception as import_error:
    if __name__ != "__main__":
        raise
    # Without its helpers, the hook cannot check the tool call, so it blocks
    # (#710). Status 2 blocks on every host: Claude Code blocks on it, and
    # the Codex and Antigravity wrappers block on each status other than 0.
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
    # Attribution wording, e.g. `Generated with [Claude Code](...)`,
    # `Co-authored by Codex`, `🤖 Created by Claude`.
    r'(?:Generated|Created|Written|Authored|Co-?authored)'
    r'[ \t]+(?:with|by)[ \t]+' + AI_TOOL_NAME,
    # Attribution trailer, e.g. `Co-Authored-By: Claude <noreply@...>`. A
    # trailer that names a person stays allowed.
    #
    # The match starts at a line start and skips to the first trailer on the
    # line; a later trailer reaches no text that the first one misses. A
    # search from every trailer would read the rest of the line again from
    # each one, which is quadratic (#280). `(?:(?!X)[^\n])*` cannot pass the
    # first X. It needs no atomic group, which Python 3.11 added. The block
    # message names the `shown` group, from the trailer word on (#687).
    r'(?m)^(?:(?!' + CO_AUTHOR_TRAILER + r')[^\n])*(?P<shown>' + CO_AUTHOR_TRAILER
    + r'[^\n]*?(?:Claude|Codex|Anthropic|OpenAI)\b)',
    # Attribution links and addresses.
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
# The most that the hook reads of one body file.
MAX_BODY_FILE_BYTES = 1 << 20

# Shell syntax that can come before the command word of one command segment
# (see split_commands): a subshell `(`, a control prefix, or `time`, e.g.
# `(git add .)` or `if ...; then git switch -c x; fi`.
COMMAND_PREFIXES = sorted(CONTROL_PREFIXES | {"time"})
SEGMENT_START = (
    r'(?:\(\s*|(?:' + '|'.join(re.escape(p) for p in COMMAND_PREFIXES) + r')\s+)*'
)

# Git options of one kind: short option letters and long option names.
GitOptions = namedtuple('GitOptions', 'letters names')

# The words of a segment for option parsing: a redirection operator such as
# `>`, `2>&`, or `<`, or a shell word, which can contain quoted text.
REDIRECTION = r'\d*[<>]+&?'
SHELL_WORD = r'''(?:"[^"]*"|'[^']*'|[^\s;|&()<>'"])+'''
REDIRECTION_RE = re.compile(REDIRECTION)
WORD_RE = re.compile(REDIRECTION + '|' + SHELL_WORD)
# One quoted part of a shell word; a group holds the text inside the quotes.
QUOTED_PART_RE = re.compile(r'"([^"]*)"' + r"|'([^']*)'")

# Git options between `git` and its subcommand, e.g. `git -C dir` or
# `git -c key=value` (#272). The listed options can take a separate value;
# any other option is a flag with an optional `=value`. A separate value
# cannot start with `-`. Otherwise each `-C` in `git -C -C -C ...` is a flag
# or a value, and a failed match backtracks exponentially.
GIT_VALUE_OPTIONS = ('-C', '-c', '--git-dir', '--work-tree', '--namespace', '--config-env')
GIT_GLOBAL_OPTION = (
    r'(?:' + '|'.join(GIT_VALUE_OPTIONS) + r')[ \t]+(?!-)' + SHELL_WORD
    + r'|--?[A-Za-z][\w-]*(?:=' + SHELL_WORD + r')?'
)
GIT_WORDS = r'git(?:[ \t]+(?:' + GIT_GLOBAL_OPTION + r'))*[ \t]+'
GIT_COMMAND = SEGMENT_START + GIT_WORDS
# `NAME=value` assignments before a command word, e.g. `GH_REPO=x gh pr edit`.
ASSIGNMENTS = r'(?:[A-Za-z_]\w*=(?:' + SHELL_WORD + r')?[ \t]+)*'

# Commands at the start of one segment that the bulk-add and contribution
# rules read (#455). They also allow leading assignments.
GIT_ADD_RE = re.compile(SEGMENT_START + ASSIGNMENTS + GIT_WORDS + r'add(?=[ \t]|$)')
GIT_COMMIT_RE = re.compile(SEGMENT_START + ASSIGNMENTS + GIT_WORDS + r'commit(?=[ \t]|$)')
GH_RE = re.compile(SEGMENT_START + ASSIGNMENTS + r'gh(?=[ \t]|$)')
COMMAND_PREFIX_RE = re.compile(SEGMENT_START + ASSIGNMENTS)
# Pathspecs that name the whole working tree.
BULK_PATHSPECS = {'.', './', ':/'}
# Programs that run the command in their arguments, such as
# `timeout 60 git commit`, and programs that run a command string.
WRAPPER_PROGRAMS = (
    set(SIMPLE_WRAPPERS) | set(PROCESS_WRAPPERS) | {'builtin', 'env', 'sudo', 'xargs'}
)
LAUNCHER_PROGRAMS = SHELL_PROGRAMS | {'eval', 'trap'}
# A mention of a contribution command anywhere in the text.
CONTRIBUTION_MENTION_RE = re.compile(
    r'\b(?:commit|pr[ \t]+(?:create|edit|comment|review|merge)'
    r'|issue[ \t]+(?:create|edit|comment))\b'
)
# Options that name a file with the message or body.
COMMIT_FILE_OPTIONS = GitOptions(set('F'), {'--file'})
GH_BODY_FILE_OPTIONS = GitOptions(set('F'), {'--body-file'})
# Options of `gh pr merge` that take a value (gh 2.x). The value of another
# option, such as `--body`, is not a merge pin (#710).
MERGE_VALUE_OPTIONS = GitOptions(set('AbFRt'), {
    '--author-email', '--body', '--body-file', '--match-head-commit',
    '--repo', '--subject',
})
FULL_SHA_RE = re.compile(r'[0-9a-fA-F]{40}')
# The values that gh reads as true in `--flag=<value>`.
PFLAG_TRUE_VALUES = {'1', 't', 'T', 'true', 'TRUE', 'True'}
PATHSPEC_FILE_OPTION = GitOptions(set(), {'--pathspec-from-file'})

# A git subcommand that can create a branch, at the start of one command
# segment. Its arguments are read as shell words (see shell_words). A segment
# has no unquoted newline (see split_commands); [ \t]+ separators also keep a
# quoted newline from joining two words (see issue #104).
GIT_SUBCOMMAND_RE = re.compile(
    GIT_COMMAND + r'(?P<subcommand>checkout|switch|branch|worktree[ \t]+add)(?=[ \t]|$)'
)

# Options that name the branch that checkout, switch, or `worktree add`
# creates (#281). Each takes the branch name as its value.
CREATE_OPTIONS = {
    'checkout': GitOptions(set('bB'), {'--orphan'}),
    'switch': GitOptions(set('cC'), {'--create', '--force-create', '--orphan'}),
}
WORKTREE_CREATE_OPTIONS = GitOptions(set('bB'), set())

# `git branch` options that list or delete branches or change a setting, so
# the command creates no branch (#281). git 2.52 keeps creation mode with any
# other option, such as `-f`, `--track`, `--no-color`, or `--sort=<key>`.
BRANCH_OTHER_MODES = GitOptions(set('ladDru'), {
    '--list', '--all', '--remotes', '--delete', '--contains', '--no-contains',
    '--merged', '--no-merged', '--points-at', '--set-upstream',
    '--set-upstream-to', '--unset-upstream', '--edit-description',
    '--show-current',
})
# `git branch` options that rename or copy a branch.
BRANCH_RENAME_MODES = GitOptions(set('mMcC'), {'--move', '--copy'})
# `git branch` options in creation mode that can take a separate value.
BRANCH_VALUE_OPTIONS = GitOptions(set(), {'--sort', '--format'})

# A `git grep` call at the start of one command segment (#389).
GIT_GREP_RE = re.compile(GIT_COMMAND + r'grep(?=[ \t]|$)')
# The pattern-type options of git grep; the last one decides the type.
GREP_PATTERN_TYPES = {
    '-E': 'E', '--extended-regexp': 'E', '-G': 'G', '--basic-regexp': 'G',
    '-P': 'P', '--perl-regexp': 'P', '-F': 'F', '--fixed-strings': 'F',
}
# git grep options that take a value. `-e` gives a pattern, and `-f` a file
# of patterns.
GREP_VALUE_OPTIONS = GitOptions(set('efABCm'), {
    '--max-depth', '--context', '--before-context', '--after-context',
    '--threads', '--max-count',
})
# On macOS, `git grep -E` reads these escapes as plain characters and gives
# no error (git 2.52.0). `-P` reads them as escapes, except `\<` and `\>`.
GREP_PLAIN_ESCAPES = set('bBsSdDwW<>')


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


def split_commands(command):
    """Split a shell command line into its individual commands.

    Splits on the unquoted control operators `;`, `&`, `|` and newlines (so
    `&&`, `||` and pipelines all break a command boundary). Quote- and
    escape-aware: a separator inside '...' or "..." (e.g. a commit message or
    PR body) does not create a spurious segment, and a backslash-escaped quote
    does not prematurely close the surrounding string. `&` splits only as a
    control operator, not when it is part of a redirection token such as
    `2>&1` or `&>file`. This is a heuristic, not a full shell parser.
    """
    segments = []
    buf = []
    quote = None
    escaped = False
    for i, ch in enumerate(command):
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if ch == '\\' and quote != "'" and command[i + 1:i + 2] != '\n':
            # A backslash escapes the next char except inside single quotes,
            # where bash reads it literally (#107). A line continuation is not
            # escaped: bash joins the lines, but each segment stays one
            # command, as check_branch_names reads only its first verb.
            escaped = True
            buf.append(ch)
            continue
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in (';', '|', '\n'):
            segments.append(''.join(buf))
            buf = []
        elif ch == '&' and command[i - 1:i] != '>' and command[i + 1:i + 2] != '>':
            segments.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
    segments.append(''.join(buf))
    return [seg.strip() for seg in segments if seg.strip()]


def command_segments(command):
    """Split each text of `code_readings(command)` into command segments, each
    once, after removing heredoc bodies; too many texts raise UnreadableCommand.

    A heredoc body is data, and a quoted argument stays inside its segment.
    So text that only mentions a git command is not read as one (#262).
    """
    texts = code_readings(command)
    if texts is None:
        raise UnreadableCommand(UNREADABLE_REASON)
    parts = (part for text in texts for part in split_commands(strip_heredoc_bodies(text)))
    return list(dict.fromkeys(parts))  # so a nested string is read once


def raw_shell_words(text):
    """Yield the words of `text` as written, with their quotes.

    A redirection operator and its target are skipped, and a word that starts
    with `#` starts a comment, which ends the words.
    """
    words = iter(WORD_RE.findall(text))
    for word in words:
        if word.startswith('#'):
            return
        if REDIRECTION_RE.fullmatch(word):
            next(words, None)  # skip the redirection target
        else:
            yield word


def shell_words(text):
    """Yield the words of `text` as the command receives them.

    As in the shell, each quoted part of a word loses one level of quotes, so
    `"feat-1-x"` and `feat-"1"-x` give `feat-1-x` (#281). Variables and
    backslash escapes are not expanded.
    """
    for word in raw_shell_words(text):
        yield QUOTED_PART_RE.sub(r'\1\2', word)


def received_word(word):
    """Return the text that a command receives for the shell word `word`.

    Unlike shell_words, this also applies backslash escapes, so an unquoted
    `\\b` gives `b`. Variables are not expanded.
    """
    try:
        return ''.join(shlex.split(word))
    except ValueError:
        return QUOTED_PART_RE.sub(r'\1\2', word)


def short_option_letters(word):
    """Return the letters of a short option or bundle such as `-fq`, or ''."""
    return word[1:] if word.startswith('-') and not word.startswith('--') else ''


def option_value(word, words, options):
    """Return the value that `word` gives one of `options`, or None.

    `options` is a GitOptions of options that take a value. As in git, a short
    option can end a bundle of flags, and its value can be stuck to it
    (`-qb name`, `-bname`). The other short options of checkout, switch, and
    `worktree add` take no separate value. A long option takes
    `--name value` or `--name=value`. A separate value is the next word in
    `words`.
    """
    if word.startswith('--'):
        name, equals, value = word.partition('=')
        if name in options.names:
            return value if equals else next(words, None)
    for index, letter in enumerate(short_option_letters(word), start=2):
        if letter in options.letters:
            return word[index:] or next(words, None)
    return None


def extract_branch_name(segment):
    """Return the branch that one command segment creates, or None.

    The pattern matches at the segment start, so a git command inside a
    quoted argument does not count (#272).
    """
    m = GIT_SUBCOMMAND_RE.match(segment)
    if not m:
        return None
    words = shell_words(segment[m.end():])
    subcommand = m.group('subcommand')
    if subcommand in CREATE_OPTIONS:
        return branch_named_by_option(words, CREATE_OPTIONS[subcommand])
    if subcommand == 'branch':
        return branch_created_by_git_branch(words)
    return branch_created_by_worktree_add(words)


def branch_named_by_option(words, options):
    """Return the branch that the first of `options` in `words` names.

    Reading stops at `--`; checkout reads paths after it.
    """
    for word in words:
        if word == '--':
            return None
        name = option_value(word, words, options)
        if name is not None:
            return name
    return None


def branch_created_by_git_branch(words):
    """Return the branch that `git branch <words>` creates, or None.

    An option that lists or deletes branches or changes a setting means the
    command creates none. Callers pass one command at a time (see
    check_branch_names), so a listing here cannot mask a creation elsewhere in
    a compound command. With a rename or copy option and two names, the
    second is the new branch.
    """
    rename = False
    names = []
    for word in words:
        if word == '--':
            names.extend(words)
        elif word.startswith('--'):
            option, equals, _ = word.partition('=')
            if option in BRANCH_OTHER_MODES.names:
                return None
            rename = rename or option in BRANCH_RENAME_MODES.names
            if option in BRANCH_VALUE_OPTIONS.names and not equals:
                next(words, None)  # skip the option value
        elif word.startswith('-'):
            letters = set(short_option_letters(word))
            if letters & BRANCH_OTHER_MODES.letters:
                return None
            rename = rename or bool(letters & BRANCH_RENAME_MODES.letters)
        else:
            names.append(word)
    if rename and len(names) > 1:
        return names[1]
    return names[0] if names else None


def branch_created_by_worktree_add(words):
    """Return the branch that `git worktree add <words>` creates, or None.

    Options can come before or after the path (#272). `-b` or `-B` names the
    branch, and `--detach` creates none. Otherwise a path alone names the
    branch after its basename. A commit-ish after the path names no branch
    (#281). With one, git makes a local branch only by copying the name of an
    existing remote-tracking branch, as `git checkout <name>` does. That is
    not a branch creation (see GLOSSARY.md).
    """
    positional = []
    detach = False
    for word in words:
        name = option_value(word, words, WORKTREE_CREATE_OPTIONS)
        if name is not None:
            return name
        if word == '--reason':
            next(words, None)  # skip the option value
        elif word == '--detach' or 'd' in short_option_letters(word):
            detach = True  # `--detach`, `-d`, or a bundle such as `-fd`
        elif not word.startswith('-'):
            positional.append(word)
    if detach or len(positional) != 1:
        return None
    return os.path.basename(positional[0].rstrip('/'))


def grep_patterns(words):
    """Return the pattern type and the patterns of `git grep <words>`.

    The type is the letter of the last pattern-type option, such as 'E', or
    None. As in git, options end at `--` or at the first other argument. The
    patterns are the `-e` values. With no `-e` or `-f`, the first argument
    that is not an option is the pattern, also when it follows `--`.
    """
    pattern_type = None
    patterns = []
    has_pattern_option = False
    for word in words:
        if word == '--' or word == '-' or not word.startswith('-'):
            pattern = next(words, None) if word == '--' else word
            if not has_pattern_option and pattern is not None:
                patterns.append(pattern)
            break
        if word.startswith('--'):
            name, equals, _ = word.partition('=')
            pattern_type = GREP_PATTERN_TYPES.get(name, pattern_type)
            if name in GREP_VALUE_OPTIONS.names and not equals:
                next(words, None)  # skip the option value
            continue
        for index, letter in enumerate(short_option_letters(word), start=2):
            if letter in GREP_VALUE_OPTIONS.letters:
                value = word[index:] or next(words, None)
                has_pattern_option = has_pattern_option or letter in 'ef'
                if letter == 'e' and value is not None:
                    patterns.append(value)
                break
            if letter == 'O':
                break  # the rest of the word is the pager
            pattern_type = GREP_PATTERN_TYPES.get('-' + letter, pattern_type)
    return pattern_type, patterns


def plain_grep_escape(segment):
    """Return the escape that `git grep -E` in `segment` reads as a plain
    character, such as `\\b`, or None (#389).

    Patterns are read as git receives them, and escapes are read in pairs,
    so `a\\\\bc` holds an escaped backslash, not `\\b`.
    """
    match = GIT_GREP_RE.match(segment)
    if not match:
        return None
    words = (received_word(word) for word in raw_shell_words(segment[match.end():]))
    pattern_type, patterns = grep_patterns(words)
    if pattern_type != 'E':
        return None
    for pattern in patterns:
        index = 0
        while index < len(pattern) - 1:
            if pattern[index] != '\\':
                index += 1
            elif pattern[index + 1] in GREP_PLAIN_ESCAPES:
                return pattern[index:index + 2]
            else:
                index += 2
    return None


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


def word_matches(text):
    """Yield the match of each shell word of `text`. As in raw_shell_words, a
    redirection and its target are skipped, and a comment ends the words."""
    matches = WORD_RE.finditer(text)
    for match in matches:
        if match.group().startswith('#'):
            return
        if REDIRECTION_RE.fullmatch(match.group()):
            next(matches, None)  # skip the redirection target
        else:
            yield match


def program_name(word):
    """Return the program that the shell word `word` names, without a folder."""
    return os.path.basename(received_word(word))


def invocations(command, depth=0):
    """Yield the text of each command that `command` runs.

    The command after a wrapper such as `timeout 60` or `sudo`, and each
    command of a `sh -c` string, of `eval`, or of a `trap` word, counts too.
    A `git` or `gh` that a path or a backslash names, such as `/usr/bin/git`,
    becomes `git` or `gh`, so that the segment rules read it (#455).
    """
    if depth > MAX_NESTED_SHELL_DEPTH:
        return
    for segment in command_segments(command):
        yield from segment_invocations(segment, depth)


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
    """Yield the text of each command that one segment runs (see
    invocations)."""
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


def hides_word(word):
    """Report whether the shell word `word` holds `$` or a backtick, so
    that the hook cannot read the text that the command receives (#710)."""
    return '$' in word or '`' in word


def pinned_merge(segment):
    """Report whether a `gh pr merge` segment pins the merge to a head SHA.

    gh uses the last `--match-head-commit` value, so each one must be a
    literal full 40-digit SHA. The value of another option, such as
    `--body`, and each word after `--`, such as the PR number, is not a
    pin. A word that the hook cannot read, such as `"$SHA"`, `$EXTRA`, or
    `"$(git rev-parse HEAD)"`, can add a pin or an option, so the merge
    blocks (#710). `--disable-auto` merges nothing.
    """
    words = shell_words(segment[GH_RE.match(segment).end():])
    pins = []
    disables_auto = False
    for word in words:
        if word == '--':
            break
        if hides_word(word):
            return False
        name, equals, flag = word.partition('=')
        if name == '--disable-auto':
            # gh uses the last value, as in `--disable-auto=false`.
            disables_auto = not equals or flag in PFLAG_TRUE_VALUES
            continue
        value = option_value(word, words, MERGE_VALUE_OPTIONS)
        if value is None:
            continue
        if hides_word(value):
            return False
        if name == '--match-head-commit':
            pins.append(value)
    return disables_auto or (
        bool(pins) and all(FULL_SHA_RE.fullmatch(pin) for pin in pins)
    )


def payload_cwd(input_data):
    """Return the `cwd` of the hook payload, or the process cwd."""
    cwd = input_data.get('cwd') if isinstance(input_data, dict) else None
    return cwd if isinstance(cwd, str) and cwd else os.getcwd()


def find_attribution(texts):
    """Return the attribution text of the first pattern that one of `texts`
    matches, or None.

    The text is the `shown` group of the pattern, or else the whole match,
    cut at MAX_SHOWN_CHARS characters (#687).
    """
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
    """Inspect every sub-command for a branch being created.

    Evaluating each command separately stops an invalid creation from being
    masked by a read-only/delete invocation or an earlier valid creation in the
    same compound command (issue #107). Returns (invalid_name, saw_valid_name):
    the first invalid-prefix branch found (or None) and whether any valid branch
    name was seen.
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


def check_tool_call(host):
    """Read the hook payload on stdin, then block, remind, or allow.

    In Antigravity mode, stdout stays empty: a block is exit 3 with the
    reason on stderr, which the root hooks.json changes to 2, and an
    allowed command prints nothing.
    """
    input_data = json.loads(sys.stdin.read())

    command = get_shell_command(input_data)
    if command:
        if has_bulk_add(command):
            block(
                "Bulk git add operations are prohibited. "
                "Use specific file names instead of 'git add .', 'git add -A', "
                "or 'git add --all'.",
                host,
            )

        # AI attribution blocks before the reminders below, so that a reminder
        # exit for `gh pr edit ... && gh pr merge` cannot skip the block.
        #
        # Once the command runs a contribution command, the whole command is
        # searched, heredoc bodies included, so a message built in an earlier
        # segment is checked too. When the text mentions a contribution
        # command, `eval`, `trap`, or a shell with no `-c` string, which reads
        # a script file or standard input, also starts the search (#455).
        contributions = []
        for text in invocations(command):
            kind = contribution_kind(text)
            if kind:
                contributions.append((text, kind))
        is_contribution_cmd = bool(contributions) or (
            bool(CONTRIBUTION_MENTION_RE.search(command))
            and any(runs_hidden_commands(segment) for segment in command_segments(command))
        )
        cwd = payload_cwd(input_data)
        texts = [command]
        pull_request_texts = [command]
        for segment, kind in contributions:
            for text in body_file_texts(segment, kind, cwd):
                texts.append(text)
                if kind in ('pr create', 'pr edit'):
                    pull_request_texts.append(text)
        attribution = find_attribution(texts) if is_contribution_cmd else None
        if attribution:
            block(
                f"AI tool attribution detected in git operation: '{attribution}'. "
                "Remove AI contribution messages from commit messages, "
                "issues, and PR descriptions/comments.",
                host,
            )

        if any(kind in ('pr create', 'pr edit') for _, kind in contributions) and any(
            TEST_PLAN_HEADING_RE.search(text) for text in pull_request_texts
        ):
            block(
                "Test plan section detected in a PR description. A PR description "
                "must have no test plan section; drop the section.",
                host,
            )

        for segment, kind in contributions:
            if kind == 'pr merge' and not pinned_merge(segment):
                block(
                    "`gh pr merge` needs `--match-head-commit <full head SHA>`, so "
                    "that it merges only the reviewed head. Write the 40-character "
                    "SHA itself, and write no `gh pr` word with `$` or a backtick, "
                    "because the hook cannot read it. Get the SHA with "
                    "`gh pr view <PR> --json headRefOid --jq .headRefOid`.",
                    host,
                )

        invalid_branch, saw_valid_branch = check_branch_names(command)
        if invalid_branch:
            block(
                f"Branch name '{invalid_branch}' is invalid. "
                f"Branch name must start with one of: {', '.join(VALID_PREFIXES)}",
                host,
            )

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

        if "gh pr merge" in command and "--squash" not in command:
            remind("Merge Strategy: Prefer --squash when merging PRs to keep history clean.", host)

        # A merge alone writes no new text in most cases, so it gets no reminder.
        merges_only = contributions and all(kind == 'pr merge' for _, kind in contributions)
        if is_contribution_cmd and not merges_only:
            remind(
                "Contribution Guidelines: Keep messages concise and accurate. "
                "Avoid AI attribution in commit messages, issues, or PR descriptions/comments.",
                host,
            )

        # The praise goes last: it is for the user, and the reminders above
        # must reach the agent. Antigravity mode drops it, as it drops the
        # reminders.
        if saw_valid_branch and host != ANTIGRAVITY:
            response = {
                "systemMessage": "Branch Naming Convention: Using approved prefix - good practice!"
            }
            print(json.dumps(response))
            sys.exit(0)

    sys.exit(0)


def main():
    """Check the tool call. A text that the hook cannot read, as the guard
    (`UnreadableCommand`), blocks with the guard's unreadable reason, not as a
    hook failure. Another error blocks it on every host (#710): Claude Code
    runs the hook with no wrapper and blocks only on status 2, and the Codex
    and Antigravity wrappers block on status 1 with their "hook failed"
    line; see `safety_guard.error_status`."""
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
