"""The hidden command check of the safety guard: `hidden_command_reason`.

It blocks a command whose program or code the guard cannot read, such as a
program word that the shell expands, or code from a pipe or an expanded
heredoc. Each such command can run `rm` or print every variable, so the check
fails closed.
"""
import re
from collections import namedtuple

from core_hooks_lib.command_wrappers import (
    CODE_READERS, FIND_PROGRAMS, MAX_COMMAND_STARTS, MAX_NESTED_SHELL_DEPTH,
    PARALLEL_INPUT_SEPARATORS, PARALLEL_VALUE_OPTIONS, SHELL_PROGRAMS,
    XARGS_VALUE_OPTIONS,
)
from core_hooks_lib.data_forms import (
    items_in_data_pipelines, later_program_and_reduced_command,
    remove_data_heredoc_bodies,
)
from core_hooks_lib.heredoc_lexer import (
    HERE_STRING_RE, executable_text, heredoc_delimiter_candidates,
    placed_heredoc_bodies, code_readings, strip_heredoc_bodies,
)
from core_hooks_lib.shell_commands import (
    before_parallel_inputs, command_analysis, command_index,
    command_starts, env_split_invocations, expands,
    has_unknown_parallel_option, holds_expansion, invocation_segments,
    launcher_templates, matches, nested_commands, nested_launcher_commands,
    next_wrapped_command_index, program_name, reads_input_path,
    shell_call, shell_code_strings, sudo_runs_shell,
)
from core_hooks_lib.shell_lexer import (
    AMBIGUOUS_PID_RE, PATTERN_WORD_RE, PROCESS_SUBSTITUTION_WORD,
    SUBSTITUTION_WORD, UNREADABLE_REASON, UnreadableCommand,
    command_segments, segments_with_boundaries, shell_tokens,
    without_substitutions,
)


HIDDEN_PROGRAM_REASON = (
    "hidden program: the program word holds `$`, a backtick, a glob or "
    "brace pattern, or a word that `xargs`, `find`, or `parallel` replaces, "
    "or `xargs` or `parallel` takes the program from its input, so the guard "
    "cannot read the program"
)
FIND_WORD_REASON = (
    "hidden program: the `find` word `{}` holds a `$(...)` or backtick "
    "substitution, or a glob or brace pattern that can start with `-`, "
    "outside quotes, so the shell can turn it into `-exec` and a program; "
    "quote the word, as in `find \"$(pwd)\"` or `find . -name '*.py'`"
)
HIDDEN_CODE_REASON = (
    "hidden code: a shell, `source`, `eval`, `trap`, `watch`, or `parallel` "
    "runs code from `$`, a backtick, a glob or brace pattern, a word that "
    "`xargs`, `find`, or `parallel` replaces, a pipe, a process substitution, "
    "or an expanded heredoc or here string, so the guard cannot read the code"
)
# `{}` and the other words that `find -exec`, `xargs -i`, `parallel`, and
# `fd -x` replace with input text.
PLACEHOLDER_RE = re.compile(r"\{(?:[0-9]*(?:\.|/|//|/\.)?|#|%)\}")
# An array element assignment, such as `a[0]=x`, is not a program word.
ARRAY_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]]*\]\+?=")
PIPE_RE = re.compile(r"(?<!\|)\|(?!\|)")
# Variables that name a file of startup code for a shell.
STARTUP_FILE_VARIABLES = {"BASH_ENV", "ENV"}
# Long options of `xargs` and `parallel` that set a word to replace with
# input text. `--replace` without `=` replaces `{}`.
REPLACE_OPTIONS = {
    "--replace", "--er", "--extensionreplace", "--bnr", "--basenamereplace",
    "--dnr", "--dirnamereplace", "--bner", "--basenameextensionreplace",
    "--seqreplace", "--slotreplace",
}
# The input of the hidden command check: `program_input` tells
# whether the standard input of the command is a program's output, and
# `replaced` holds the patterns of the words that a program replaces with
# input text.
HiddenInput = namedtuple("HiddenInput", "program_input replaced")


def _hides_program(segment, replaced):
    """Report whether the program word of `segment` names a program that
    the guard cannot read, as in `$RM -rf /`, `"$(which rm)" -rf /`,
    `{} -rf /`, `/bin/r? -rf /`, or `{rm,-rf,/}`."""
    index = command_index(segment)
    if index >= len(segment):
        return False
    word = segment[index]
    return holds_expansion(word, replaced) or (
        PATTERN_WORD_RE.search(word) is not None
        and ARRAY_ASSIGNMENT_RE.match(word) is None
    )


def _find_action_word(segment):
    """Return the first word after the `find` of `segment` that can become
    `-exec` and a program, or None: it holds a `$(...)` or backtick
    substitution, or a glob or brace pattern that can start with `-`,
    outside quotes.

    A variable does not count: one that holds an action word only hides a
    command (#1008). A substitution counts, because the environment check
    splits the command at it and cannot read a later `-exec`."""
    index = command_index(segment)
    if index >= len(segment) or program_name(segment[index]) not in FIND_PROGRAMS:
        return None
    for word in segment[index + 1:]:
        if expands(word) and SUBSTITUTION_WORD in word:
            return word
        if matches(word) and word[:1] in "-*?[{":
            return word
    return None


def _takes_program_from_input(segment):
    """Report whether `xargs` or `parallel` in `segment` takes the program
    word from its input, as in `xargs sudo` or `parallel nice ::: rm`: a
    wrapper comes after it, with no program word after that wrapper.
    """
    words = before_parallel_inputs(segment)
    positions, index = command_analysis(words)
    return index >= len(words) and any(
        program_name(words[position]) in ("xargs", "parallel")
        for position in positions[:-1]
    )


def _replace_patterns(segment):
    """Return patterns of the words that `xargs` or `parallel` in `segment`
    replace with input text, other than those of PLACEHOLDER_RE: the word
    of `-I`, `-J`, `-i<word>`, or a REPLACE_OPTIONS option, also in a bundle
    such as `-0I{}`."""
    words = set()
    positions, index = command_analysis(segment)
    for number, position in enumerate(positions):
        if program_name(segment[position]) not in ("xargs", "parallel"):
            continue
        end = positions[number + 1] if number + 1 < len(positions) else index
        options = segment[position + 1:end]
        for option_index, option in enumerate(options):
            following = options[option_index + 1:option_index + 2]
            words.update(_replace_option_words(option, following))
    words.discard("")
    return tuple(re.compile(re.escape(word)) for word in sorted(words))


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


def _parallel_hides_commands(segment):
    """Report whether `parallel` in `segment` builds each command from more
    than one input group, as in `parallel ::: sh ::: -c ::: CMD`, so that
    the guard cannot read the commands."""
    positions, _ = command_analysis(segment)
    for position in positions:
        if program_name(segment[position]) != "parallel":
            continue
        wrapped_index = next_wrapped_command_index(segment, position)
        arguments = segment[wrapped_index:]
        groups = sum(word in PARALLEL_INPUT_SEPARATORS for word in arguments)
        if groups > 1 and (
            arguments[0] in PARALLEL_INPUT_SEPARATORS
            or has_unknown_parallel_option(segment[position + 1:wrapped_index])
        ):
            return True
    return False


def _lacks_command_string(segment):
    """Report whether `segment` runs a shell with `-c` and no code string,
    so that the code comes from words that `xargs` adds."""
    index = command_index(segment)
    if index >= len(segment):
        return False
    program = program_name(segment[index])
    return (
        program in SHELL_PROGRAMS
        and shell_call(program, segment[index + 1:]).has_command
        and next(shell_code_strings(segment), None) is None
    )


def _writes_program_output(segment, input_is_program):
    """Report whether `segment` can write a program's output to a pipe.

    `cat` writes the text of its files, or of its input: a heredoc, a here
    string, or a file, which the guard reads or treats as a named file. Its
    output is a program's output when it reads a process substitution, or
    when its input is a program's output and it reads that input, with no
    operand or with an operand such as `-` or `/dev/stdin` (see
    `reads_input_path`). Each other program writes a program's output.
    """
    index = command_index(segment)
    if index >= len(segment) or program_name(segment[index]) != "cat":
        return True
    operands = [
        word for word in segment[index + 1:]
        if word == "-" or not word.startswith("-")
    ]
    if any(PROCESS_SUBSTITUTION_WORD in word for word in operands):
        return True
    return input_is_program and (
        not operands or any(reads_input_path(word) for word in operands)
    )


def _segment_inputs(segments, program_input):
    """Yield (readings, boundary tokens before it, input_is_program) for
    each item of `segments`.

    A segment after a pipe reads a program's output, unless the pipe comes
    straight from a `cat` that writes text (see `_writes_program_output`).
    A pipe from a group, as in `(cat x.sh) | sh`, carries a program's
    output. The guard does not track groups and loops, whose commands read
    the same input, as in `curl URL | while read l; do sh; done`. So from
    the first segment that reads a program's output on, each segment reads
    one. With `program_input`, as in the `-c` string of
    `curl URL | sh -c 'cat | sh'`, each segment reads one.
    """
    writes_program_output = False
    for readings, before in segments:
        boundary = "".join(before)
        if PIPE_RE.search(boundary) and (
            boundary not in ("|", "|&") or writes_program_output
        ):
            program_input = True
        yield readings, before, program_input
        writes_program_output = any(
            _writes_program_output(words, program_input) for words in readings)


def _hidden_reason(command, depth, context):
    """Return the hidden program, hidden code, or unreadable command reason
    of `command`, or None; see `hidden_command_reason`.

    `context` is a HiddenInput. Text that does not split into words, a
    `$$` before a character of AMBIGUOUS_AFTER_PID outside heredoc bodies,
    nesting deeper than MAX_NESTED_SHELL_DEPTH, and nested text with other
    `code_readings` than itself block, so the check fails closed.
    """
    if depth > MAX_NESTED_SHELL_DEPTH:
        return UNREADABLE_REASON
    # Bash and zsh read `$$'`, `$${`, `$$[`, and `$$(` in other ways, and a
    # reading can change where a comment, a quote, or a line ends (#867).
    unread = depth and code_readings(command) != [command]
    if AMBIGUOUS_PID_RE.search(strip_heredoc_bodies(command)) or unread:
        return UNREADABLE_REASON
    reason = _expanded_input_reason(command)
    if reason:
        return reason
    for nested_command in nested_commands(command):
        reason = _hidden_reason(nested_command, depth + 1, context)
        if reason:
            return reason
    try:
        tokens = shell_tokens(without_substitutions(executable_text(command)))
    except ValueError:
        return UNREADABLE_REASON
    if any(PROCESS_SUBSTITUTION_WORD in token for token in tokens) and (
        _runs_code_reader(command, depth)
    ):
        return HIDDEN_CODE_REASON
    segments = _segment_inputs(
        segments_with_boundaries(tokens), context.program_input
    )
    for readings, before, input_is_program in segments:
        if before and before[-1].endswith("(("):
            continue  # Arithmetic text, such as `(( $n > 1 ))`, runs no program.
        for words in readings:
            reason = _hidden_segment_reason(
                words, depth, context._replace(program_input=input_is_program)
            )
            if reason:
                return reason
    return None


def _hidden_segment_reason(segment, depth, context):
    """Return the hidden reason of the first command start of `segment`
    that has one, or None; see `_hidden_reason`."""
    starts = list(command_starts(segment))
    if len(starts) > MAX_COMMAND_STARTS:
        return UNREADABLE_REASON
    for start in starts:
        reason = _hidden_command_reason(segment[start:], depth, context)
        if reason:
            return reason
    return None


def _hidden_command_reason(segment, depth, context):
    """Return the hidden reason of the command that starts `segment`, and
    of the commands that it runs, or None.

    The code that the command runs is read before its program word, so that
    `watch "$X"` gets the hidden code reason. Each `find -exec` command
    counts as a command too.
    """
    if context.program_input and reads_input_code(segment):
        return HIDDEN_CODE_REASON
    if _takes_program_from_input(segment):
        return HIDDEN_PROGRAM_REASON
    replaced = context.replaced + _replace_patterns(segment)
    nested_context = context._replace(replaced=replaced)
    for invocation in invocation_segments(segment):
        word = _find_action_word(invocation)
        if word is not None:
            shown = word.replace(SUBSTITUTION_WORD, "$(...)")
            return FIND_WORD_REASON.format(shown)
        if _lacks_command_string(invocation) or _parallel_hides_commands(invocation):
            return HIDDEN_CODE_REASON
        for code in shell_code_strings(invocation):
            if holds_expansion(code, replaced):
                return HIDDEN_CODE_REASON
            reason = _hidden_reason(code, depth + 1, nested_context)
            if reason:
                return reason
        for command in launcher_templates(invocation):
            # `parallel` gives each input to its command as one quoted word,
            # so a `{}` argument there hides nothing.
            if holds_expansion(command):
                return HIDDEN_CODE_REASON
            reason = _hidden_reason(command, depth + 1, nested_context)
            if reason:
                return reason
        if _hides_program(invocation, replaced):
            return HIDDEN_PROGRAM_REASON
        for nested_invocation in env_split_invocations(invocation):
            reason = _hidden_segment_reason(
                nested_invocation, depth + 1, nested_context
            )
            if reason:
                return reason
    return None


def _expanded_input_reason(command):
    """Return the hidden code reason when a shell, `source`, or `eval` of
    `command` can read a here string or an unquoted heredoc body that holds
    `$` or a backtick, as in `bash <<< "$X"`; else None.

    The shell expands such text before the reader runs it. A here string
    in single quotes and a quoted heredoc body expand nothing. A data
    pipeline reads its text as data.
    """
    code, bodies, _ = placed_heredoc_bodies(command, heredoc_delimiter_candidates)
    here_matches = list(HERE_STRING_RE.finditer(code))
    expanded = [
        index
        for index, match in enumerate(here_matches)
        if not match.group(1).startswith("'") and holds_expansion(match.group(1))
    ] + [
        index
        for index, (body, operator, _) in enumerate(bodies, len(here_matches))
        if not operator.quoted and holds_expansion(body)
    ]
    if expanded and _runs_code_reader(code, 0):
        data = items_in_data_pipelines(code, here_matches, bodies)
        if any(index not in data for index in expanded):
            return HIDDEN_CODE_REASON
    return None


def _runs_code_reader(command, depth):
    """Report whether `command`, or a command nested in it, runs a program
    that can read code from its input or a file: a shell, `source`, `.`,
    `eval`, `parallel`, or `sudo` with no command.

    Text that does not split into words counts, so the check fails closed.
    """
    if depth > MAX_NESTED_SHELL_DEPTH:
        return True
    if any(
        _runs_code_reader(nested_command, depth + 1)
        for nested_command in nested_commands(command)
    ):
        return True
    try:
        tokens = shell_tokens(without_substitutions(executable_text(command)))
    except ValueError:
        return True
    for segment in command_segments(tokens):
        starts = list(command_starts(segment))
        if len(starts) > MAX_COMMAND_STARTS:
            return True
        for start in starts:
            words = segment[start:]
            positions, index = command_analysis(words)
            names = {program_name(words[position]) for position in positions}
            if index < len(words):
                names.add(program_name(words[index]))
            elif "sudo" in names:
                return True
            if names & (CODE_READERS | {"parallel"}):
                return True
            if any(
                _runs_code_reader(code, depth + 1)
                for code in nested_launcher_commands(words)
            ):
                return True
    return False


def hidden_command_reason(command):
    """Return the reason the guard cannot read a program or its code, or
    None (#710). Each such command can run `rm` or print every variable, so
    the guard fails closed. A shell or `source` that runs a named file stays
    allowed, as `./script.sh` does. A quoted heredoc body that
    `remove_data_heredoc_bodies` removes is data. This check runs after the
    rm and environment checks, so that their reasons come first."""
    try:
        context = HiddenInput(False, (PLACEHOLDER_RE,))
        text = remove_data_heredoc_bodies(command, after_code=True)
        reason = _hidden_reason(text, 0, context)
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"
    if reason and "<<" in text:
        try:
            program, reduced = later_program_and_reduced_command(text)
            if program and not _hidden_reason(reduced, 0, context):
                return (
                    f"{reason}\nThe guard reads the quoted heredoc body as code "
                    f"because `{program}` is outside the list of programs that "
                    "can follow a data heredoc. Run the later command in a separate call."
                )
        except Exception:
            pass  # A diagnostic failure must preserve the original block.
    return reason
