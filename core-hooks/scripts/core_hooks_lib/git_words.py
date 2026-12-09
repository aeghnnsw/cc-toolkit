"""Read the words and options of one command segment.

The Git policy hook reads its commands with these patterns and functions,
and so do its branch and grep readers. A segment is one command of a
command line, as `command_texts.nested_segments` returns it.
"""
import re
from collections import namedtuple

from core_hooks_lib.command_wrappers import CONTROL_PREFIXES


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
SHELL_WORD = r'''(?:"(?:[^"\\]|\\.)*"|'[^']*'|\\.|[^\s;|&()<>'"\\])+'''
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


def word_matches(text):
    """Yield the match of each shell word of `text`.

    A redirection operator and its target are skipped, and a word that starts
    with `#` starts a comment, which ends the words.
    """
    matches = WORD_RE.finditer(text)
    for match in matches:
        if match.group().startswith('#'):
            return
        if REDIRECTION_RE.fullmatch(match.group()):
            next(matches, None)  # skip the redirection target
        else:
            yield match


def raw_shell_words(text):
    """Yield the words of `text` as written, with their quotes."""
    for match in word_matches(text):
        yield match.group()


def shell_words(text):
    """Yield the words of `text` as the command receives them.

    As in the shell, each quoted part of a word loses one level of quotes, so
    `"feat-1-x"` and `feat-"1"-x` give `feat-1-x` (#281). Variables and
    backslash escapes are not expanded.
    """
    for word in raw_shell_words(text):
        yield QUOTED_PART_RE.sub(r'\1\2', word)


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
