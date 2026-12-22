"""The unreadable command check of the safety guard,
`unreadable_command_reason`, and what a command takes from its input: the
words that it replaces (`replacement_patterns`) and code (`reads_input_code`).
"""
import re

from core_hooks_lib.command_wrappers import (
    MAX_NESTED_SHELL_DEPTH, PARALLEL_INPUT_SEPARATORS, PARALLEL_VALUE_OPTIONS,
    SHELL_PROGRAMS, XARGS_VALUE_OPTIONS,
)
from core_hooks_lib.heredoc_lexer import (
    code_readings, executable_text, strip_heredoc_bodies,
)
from core_hooks_lib.shell_commands import (
    command_analysis, env_split_invocations, has_unknown_parallel_option,
    invocation_segments, nested_commands, nested_launcher_commands,
    next_wrapped_command_index, program_name, reads_input_path, shell_call,
    sudo_runs_shell, variable_program_readings,
)
from core_hooks_lib.shell_lexer import (
    AMBIGUOUS_PID_RE, UNREADABLE_REASON, UnreadableCommand, command_segments,
    shell_tokens, without_substitutions,
)


# `{}` and the other words that `find -exec`, `xargs -i`, `parallel`, and
# `fd -x` replace with input text.
PLACEHOLDER_RE = re.compile(r"\{(?:[0-9]*(?:\.|/|//|/\.)?|#|%)\}")
# Only parallel or an explicit replacement option can replace the braces
# of `${1}` or `${#}`. Keep the plain {} marker even after a dollar sign.
DEFAULT_PLACEHOLDER_RE = re.compile(r"\{\}|(?<!\$)" + PLACEHOLDER_RE.pattern)
# Variables that name a file of startup code for a shell.
STARTUP_FILE_VARIABLES = {"BASH_ENV", "ENV"}
# Long options of `xargs` and `parallel` that set a word to replace with
# input text. `--replace` without `=` replaces `{}`.
REPLACE_OPTIONS = {
    "--replace", "--er", "--extensionreplace", "--bnr", "--basenamereplace",
    "--dnr", "--dirnamereplace", "--bner", "--basenameextensionreplace",
    "--seqreplace", "--slotreplace",
}


def replacement_patterns(segment):
    """Return patterns of the words that `xargs` or `parallel` in `segment`
    replace with input text, including parallel's numbered markers and the word
    of `-I`, `-J`, `-i<word>`, or a REPLACE_OPTIONS option, also in a bundle
    such as `-0I{}`."""
    patterns = []
    words = set()
    positions, index = command_analysis(segment)
    for number, position in enumerate(positions):
        program = program_name(segment[position])
        if program == "parallel":
            patterns.append(PLACEHOLDER_RE)
        elif program != "xargs":
            continue
        end = positions[number + 1] if number + 1 < len(positions) else index
        options = segment[position + 1:end]
        for option_index, option in enumerate(options):
            following = options[option_index + 1:option_index + 2]
            words.update(_replace_option_words(option, following))
    words.discard("")
    patterns.extend(re.compile(re.escape(word)) for word in sorted(words))
    return tuple(patterns)


def _replace_option_words(option, following):
    """Return the replace words that one `xargs` or `parallel` option word
    sets. `following` is a list of the next word, or an empty list."""
    if option.startswith("--"):
        name, equals, value = option.partition("=")
        if name not in REPLACE_OPTIONS:
            return []
        if equals:
            return [value]
        return [] if name == "--replace" else following
    if not option.startswith("-"):
        return []
    for letter_index, letter in enumerate(option[1:], start=2):
        rest = option[letter_index:]
        if letter in "IJ":
            return [rest] if rest else following
        if letter == "i":
            return [rest]
        if f"-{letter}" in XARGS_VALUE_OPTIONS | PARALLEL_VALUE_OPTIONS:
            return []
    return []


def reads_input_code(segment):
    """Report whether the command that starts `segment`, a list of words
    without redirections, can read code from its standard input.

    This is a shell with no `-c` string and no script operand, or with
    `-s`; a shell, `source`, or `.` whose script, `--init-file`,
    `--rcfile`, `BASH_ENV`, or `ENV` file can be its input (see
    `reads_input_path`); `sudo` with `-s` or `-i` and no command; and
    `parallel` that reads its commands from standard input. A named file
    stays out of scope, as for `./script.sh`.
    """
    positions, index = command_analysis(segment)
    for position in positions:
        program = program_name(segment[position])
        if program == "parallel" and _parallel_reads_commands(segment, position):
            return True
        if (
            program == "sudo"
            and index >= len(segment)
            and sudo_runs_shell(segment[position + 1:])
        ):
            return True
    if index >= len(segment):
        return False
    program = program_name(segment[index])
    arguments = segment[index + 1:]
    if program in ("source", "."):
        operands = arguments[1:] if arguments[:1] == ["--"] else arguments
        return bool(operands) and reads_input_path(operands[0])
    if program not in SHELL_PROGRAMS:
        return False
    call = shell_call(program, arguments)
    startup_files = call.startup_files + [
        word.split("=", 1)[1] for word in segment[:index]
        if "=" in word and word.split("=", 1)[0] in STARTUP_FILE_VARIABLES
    ]
    if any(reads_input_path(path) for path in startup_files):
        return True
    return not call.has_command and (
        call.reads_stdin
        or call.operand is None
        or reads_input_path(call.operand)
    )


def _parallel_reads_commands(segment, position):
    """Report whether `parallel` at `position` of `segment` can read its
    commands from standard input: it has no input group and no `-a` file,
    and no command or an option that the guard does not know."""
    wrapped_index = next_wrapped_command_index(segment, position)
    options = segment[position + 1:wrapped_index]
    arguments = segment[wrapped_index:]
    if any(word in PARALLEL_INPUT_SEPARATORS for word in arguments) or any(
        option.startswith(("-a", "--arg-file")) for option in options
    ):
        return False
    return not arguments or has_unknown_parallel_option(options)


def _is_unreadable(command, depth):
    """Report whether `command`, or code nested in it, does not split into
    words, holds a `$$` before a character of AMBIGUOUS_AFTER_PID outside
    heredoc bodies, or is nested deeper than MAX_NESTED_SHELL_DEPTH or with
    other `code_readings` than itself."""
    # Bash and zsh read `$$'`, `$${`, `$$[`, and `$$(` in other ways, and a
    # reading can change where a comment, a quote, or a line ends (#867).
    if (
        depth > MAX_NESTED_SHELL_DEPTH
        or AMBIGUOUS_PID_RE.search(strip_heredoc_bodies(command))
        or depth and code_readings(command) != [command]
        or any(_is_unreadable(nested, depth + 1) for nested in nested_commands(command))
    ):
        return True
    try:
        tokens = shell_tokens(without_substitutions(executable_text(command)))
    except ValueError:
        return True
    return any(_runs_unreadable(words, depth) for words in command_segments(tokens))


def _runs_unreadable(segment, depth):
    """Report whether `segment` runs code that `_is_unreadable`."""
    return any(
        any(_is_unreadable(code, depth + 1) for code in nested_launcher_commands(words))
        or any(_runs_unreadable(split, depth + 1) for split in env_split_invocations(words))
        for reading in variable_program_readings(segment)
        for words in invocation_segments(reading)
    )


def unreadable_command_reason(command):
    """Return the reason the guard cannot split `command` into words, or
    None. A part that only hides a program or code gives None (ADR 0019)."""
    try:
        return UNREADABLE_REASON if _is_unreadable(command, 0) else None
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"
