"""Find the branch that one command segment of a Git command creates."""
import os
import re

from core_hooks_lib.git_words import (
    GIT_COMMAND, GitOptions, option_value, shell_words, short_option_letters,
)


# A git subcommand that can create a branch, at the start of one command
# segment. Its arguments are read as shell words (see shell_words). A segment
# has no unquoted newline (see split_commands); [ \t]+ separators also keep a
# quoted newline from joining two words (#104).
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
BRANCH_RENAME_MODES = GitOptions(set('mMcC'), {'--move', '--copy'})
# `git branch` options in creation mode that can take a separate value.
BRANCH_VALUE_OPTIONS = GitOptions(set(), {'--sort', '--format'})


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
    command creates none. With a rename or copy option and two names, the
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
