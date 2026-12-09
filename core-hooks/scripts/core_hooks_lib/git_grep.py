"""Find a `git grep -E` escape that macOS reads as a plain character."""
import re

from core_hooks_lib.git_words import GIT_COMMAND, GitOptions, raw_shell_words, short_option_letters
# The text that a command receives for a shell word, without its quotes and
# escapes. Expansions stay as written.
from core_hooks_lib.zsh_words import unquote as received_word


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
