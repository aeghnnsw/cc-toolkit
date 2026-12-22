"""The environment check of the safety guard: `prints_environment`.

It blocks a command that prints every environment variable, unless a names-only
pipe, such as `env | cut -d= -f1`, keeps only the names.
"""
import re
import shlex

from core_hooks_lib.command_wrappers import (
    ENV_VALUE_OPTIONS, MAX_NESTED_SHELL_DEPTH,
)
from core_hooks_lib.heredoc_lexer import executable_text
from core_hooks_lib.shell_commands import (
    command_analysis, command_index,
    env_split_invocations, invocation_segments, nested_commands,
    nested_launcher_commands, program_name, skip_wrapper_options,
    variable_program_readings,
)
from core_hooks_lib.shell_lexer import (
    PIPE_OPERATORS, bounded_segments, is_redirection, redirection_readings,
    shell_tokens, without_quote_characters, without_substitutions,
)


# Text that the tokenizer rejects can still print every variable.
VARIABLE_LISTING_MENTION_RE = re.compile(
    r"(?<![\w./$-])(?:env|printenv)(?![\w./=-])"
    r"|(?:^|[\n;&|(`])[ \t]*(?:export|declare|typeset|set)[ \t]*(?:$|[\n;&|)`])"
)
VARIABLE_LISTING_BUILTINS = {"declare", "export", "typeset"}
HELP_OR_VERSION_OPTIONS = {"--help", "--version"}
AWK_NAMES_ONLY_PROGRAM = r"\{\s*print\s+\$1\s*\}"
AWK_NAMES_ONLY_RE = re.compile(AWK_NAMES_ONLY_PROGRAM)
QUOTED_AWK_NAMES_ONLY_RE = re.compile(f"'{AWK_NAMES_ONLY_PROGRAM}'")


def _shows_help_or_version(segment, start, value_options):
    """Report whether an option word from `segment[start]` on is `--help`
    or `--version`, which print no variable. The value of an option before
    it, as in `env -u --help`, does not count."""
    return any(
        segment[index] in HELP_OR_VERSION_OPTIONS
        and skip_wrapper_options(
            segment[:index] + ["word"], start, value_options
        ) == index
        for index in range(start, len(segment))
    )


def _prints_environment(segment):
    """Report whether `segment` prints every environment variable: `env`
    with only options and assignments, `printenv` with no name, `export`,
    `declare`, or `typeset` with only options, or `set` with no argument.
    `env -S` runs a command, and `command -v env` only looks it up.
    """
    positions, index = command_analysis(segment)
    if any(
        program_name(segment[position]) == "command"
        and re.match(r"-[A-Za-z]*[vV]", segment[position + 1])
        for position in positions
        if position + 1 < len(segment)
    ):
        return False
    if index < len(segment):
        program = program_name(segment[index])
        arguments = segment[index + 1:]
        if program == "set":
            return not arguments
        if program in VARIABLE_LISTING_BUILTINS:
            return all(
                argument.startswith(("-", "+")) for argument in arguments
            )
        return (
            program == "printenv"
            and all(argument.startswith("-") for argument in arguments)
            and not _shows_help_or_version(segment, index + 1, set())
        )
    return (
        bool(positions)
        and program_name(segment[positions[-1]]) == "env"
        and next(env_split_invocations(segment), None) is None
        and not _shows_help_or_version(
            segment, positions[-1] + 1, ENV_VALUE_OPTIONS
        )
    )


def _keeps_names_only(segment, text):
    """Report whether `segment` keeps only the name before the first `=` of
    each line: `cut -d= -f1` in any option form, or `awk -F= '{print $1}'`.
    Tokens lose their quotes, so the awk form counts only when each `$1` of
    `text` is in a single-quoted `{print $1}`. The shell expands any other
    `$1`, usually to nothing, and awk then prints each whole line.
    """
    index = command_index(segment)
    if index >= len(segment):
        return False
    program = program_name(segment[index])
    arguments = segment[index + 1:]
    if program == "awk":
        return (
            arguments[:-1] in (["-F="], ["-F", "="])
            and AWK_NAMES_ONLY_RE.fullmatch(arguments[-1]) is not None
            and text.count("$1") == len(QUOTED_AWK_NAMES_ONLY_RE.findall(text))
        )
    if program != "cut":
        return False
    options = {}
    words = iter(arguments)
    for word in words:
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            key = {"--delimiter": "d", "--fields": "f"}.get(name)
            if key:
                options[key] = value if equals else next(words, None)
        elif word[:2] in ("-d", "-f"):
            options[word[1]] = word[2:] or next(words, None)
    return options == {"d": "=", "f": "1"}


def _moves_output(segment):
    """Report whether a redirection of `segment` can move its standard
    output. Only `2>/dev/null` and `2>&1` cannot: tokens lose their spaces,
    so the `2` can be an argument, and these two keep the output then too."""
    return any(
        ">" in word and is_redirection(word)
        and not (
            segment[index - 1:index] == ["2"]
            and segment[index:index + 2] in ([">", "/dev/null"], [">&", "1"])
        )
        for index, word in enumerate(segment)
    )


def _invocation_prints_environment(invocation, depth, names_only):
    """Report whether the command of `invocation` prints every environment
    variable, also through the command that it runs, as `bash -c env` and
    `env -S '-u X sh -c env'` do: an `env -S` split holds `env` arguments.
    With `names_only`, the output goes to a names-only pipe."""
    nested = list(nested_launcher_commands(invocation)) + [
        shlex.join(["env", *words]) for words in env_split_invocations(invocation)
    ]
    return (not names_only and _prints_environment(invocation)) or any(
        prints_environment(command, depth + 1, names_only) for command in nested
    )


def prints_environment(command, depth=0, names_only=False):
    """Report whether `command` prints every environment variable (#391).

    A value can be a token. Output piped straight into `cut -d= -f1` or
    `awk -F= '{print $1}'` keeps the names only, and so does nested code
    with `names_only`. A redirection that can move the output ends the
    exception: of its segment for a pipe, and of all the text for
    `names_only`, as in `{ env; } >&2`. Command substitutions count too.
    """
    if depth > MAX_NESTED_SHELL_DEPTH:
        return False
    if any(prints_environment(nested, depth + 1) for nested in nested_commands(command)):
        return True
    text = executable_text(command)
    # A substitution outside quotes splits `find $(pwd) -exec env \;` below.
    plain = without_substitutions(text)
    if plain != text and prints_environment(plain, depth, names_only):
        return True
    try:
        segments = list(bounded_segments(shell_tokens(text)))
    except ValueError:
        # Fail closed as the rm check does: rejected text, such as `$'it\'s'`,
        # blocks when it names a program or builtin that prints (#479).
        collapsed = without_quote_characters(text)
        return VARIABLE_LISTING_MENTION_RE.search(collapsed) is not None
    names_only = names_only and not any(_moves_output(raw) for raw, _ in segments)
    for index, (segment, boundary) in enumerate(segments):
        if boundary in PIPE_OPERATORS:
            following = segments[index + 1][0] if index + 1 < len(segments) else []
            output_names_only = all(_keeps_names_only(words, text)
                                    for words in redirection_readings(following))
        else:
            output_names_only = names_only
        output_names_only = output_names_only and not _moves_output(segment)
        for words in redirection_readings(segment):
            if any(
                _invocation_prints_environment(invocation, depth, output_names_only)
                for reading in variable_program_readings(words)
                for invocation in invocation_segments(reading)
            ):
                return True
    return False
