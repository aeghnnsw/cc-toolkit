"""The command helpers that more than one check or hook uses.

They find the command word after wrappers (`command_analysis`), the commands
that `find` runs (`invocation_segments`), the code that a shell, `eval`,
`trap`, `parallel`, or `watch` runs from its words, the words of an `env -S`
string, and the code that runs beside the words (`nested_commands`).
"""
import os
import re
import shlex
from collections import namedtuple

from core_hooks_lib.command_wrappers import (
    ASSIGNMENT_RE, ATTACHED_VALUE_LETTERS, CODE_READERS, CONTROL_PREFIXES,
    ENV_VALUE_OPTIONS, FIND_PROGRAMS, GUARD_WRAPPERS, MAX_NESTED_SHELL_DEPTH,
    PARALLEL_FLAGS, PARALLEL_INPUT_SEPARATORS, PARALLEL_VALUE_OPTIONS, PROCESS_WRAPPERS,
    SHELL_PROGRAMS, SIMPLE_WRAPPERS, SUDO_VALUE_OPTIONS,
)
from core_hooks_lib.data_forms import items_in_data_pipelines
from core_hooks_lib.git_words import GIT_VALUE_OPTIONS
from core_hooks_lib.heredoc_lexer import (
    HERE_STRING_RE, heredoc_operator, heredoc_operators, heredoc_ranges, placed_heredoc_bodies,
)
from core_hooks_lib.shell_lexer import (
    PATTERN_WORD_RE, PIPE_OPERATORS, body_substitutions,
    bounded_segments, command_segments, command_substitutions, redirection_readings,
    remove_line_continuations, shell_tokens, strip_shell_comments,
)
from core_hooks_lib.substitution_ends import find_substitution_end


# The options of a shell call; see `shell_call`.
ShellCall = namedtuple(
    "ShellCall", "has_command command operand startup_files reads_stdin"
)

# A word that is only a variable, or the SUBSTITUTION_WORD. `${X:+sudo -n}`
# outside quotes is two words, so the first has no `}`.
VARIABLE_WORD_RE = re.compile(r"\$(?:\w+|\{[^}]*\}?)")
DURATION_RE = re.compile(r"[0-9.]+[smhd]?")


def holds_expansion(text, replaced=(), *, literal=False):
    """Check outer shell expansions and launcher replacements.

    Launchers can replace input markers even in literal shell code.
    """
    return (not literal and ("$" in text or "`" in text)) or any(
        pattern.search(text) for pattern in replaced
    )


def matches(word):
    """Report whether the shell can match `word` as a glob or brace pattern.
    A word that is not a `ShellWord` counts by its text."""
    value = getattr(word, "matches", None)
    if value is None:
        return PATTERN_WORD_RE.search(word) is not None
    return value


def before_parallel_inputs(segment):
    """Return the words of `segment` before its first `parallel` input
    group, such as `::: a b`."""
    for index, word in enumerate(segment):
        if word in PARALLEL_INPUT_SEPARATORS:
            return segment[:index]
    return segment


def shell_call(program, arguments):
    """Read the options of `<program> <arguments>` for a shell of
    SHELL_PROGRAMS, and return a ShellCall.

    Options end at `--`, at `-`, or at the first other word. A `-c` can
    come anywhere in them, and the first word after them is then the
    command string, as in `bash -c -x CMD`; else it is the script operand.
    Each `o` or `O` of a short option, as in `-o errexit` or `-eo errexit`,
    takes the next word, and so does a fish `C`. `--init-file` and
    `--rcfile` name a startup file, and a fish `--init-command` takes a
    value. `-s` reads the commands from standard input.
    """
    value_letters = "oOC" if program == "fish" else "oO"
    has_command = reads_stdin = False
    startup_files = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        index += 1
        if argument in ("--", "-"):
            break
        if argument.startswith("--"):
            name, equals, value = argument.partition("=")
            if name in ("--init-file", "--rcfile", "--init-command"):
                if not equals:
                    value = arguments[index] if index < len(arguments) else ""
                    index += 1
                if name != "--init-command":
                    startup_files.append(value)
            elif name == "--command":
                has_command = True
            continue
        if argument[:1] not in ("-", "+") or len(argument) == 1:
            index -= 1
            break
        letters = argument[1:]
        has_command = has_command or "c" in letters
        reads_stdin = reads_stdin or "s" in letters
        index += sum(letter in value_letters for letter in letters)
    word = arguments[index] if index < len(arguments) else None
    if has_command:
        return ShellCall(True, word, None, startup_files, reads_stdin)
    return ShellCall(False, None, word, startup_files, reads_stdin)


def reads_input_path(word):
    """Report whether the file `word` can be the standard input, a pipe, or
    a process substitution: `-`, a path under /dev or /proc, a path with a
    `..` part, or a word that the guard cannot read."""
    if (
        word == "-"
        or holds_expansion(word)
        or PATTERN_WORD_RE.search(word)
        or ".." in word.split("/")
    ):
        return True
    path = os.path.normpath("/" + word.lstrip("/"))
    return word.startswith("/") and path.startswith(("/dev/", "/proc/"))


def sudo_runs_shell(arguments):
    """Report whether the `sudo` options in `arguments` hold `-s`, `-i`,
    `--shell`, or `--login`, which run a shell."""
    return any(
        word in ("--shell", "--login")
        or (
            word.startswith("-")
            and not word.startswith("--")
            and ("s" in word[1:] or "i" in word[1:])
        )
        for word in arguments
    )


def has_unknown_parallel_option(options):
    """Report whether the `parallel` option words `options` hold an option
    of neither PARALLEL_FLAGS nor PARALLEL_VALUE_OPTIONS."""
    words = iter(options)
    for word in words:
        name = word.split("=", 1)[0]
        if word == "--" or name in PARALLEL_FLAGS or ASSIGNMENT_RE.match(word):
            continue
        if name in PARALLEL_VALUE_OPTIONS:
            if "=" not in word:
                next(words, None)
            continue
        if not word.startswith("--") and word[:2] in PARALLEL_VALUE_OPTIONS | {"-i"}:
            continue
        return True
    return False


def program_name(token):
    """Return the program name of a program word: its last path part, in
    lower case. zsh expands `=NAME` to the path of the program NAME, so a
    leading `=` is dropped, as in `=bash`."""
    if token.startswith("="):
        token = token[1:]
    return token.rsplit("/", 1)[-1].lower()


def skip_wrapper_options(tokens, index, value_options, attached_letters="",
                         *, skip_assignments=True):
    """Return the index of the first word after the options of a wrapper.

    A short option of `attached_letters` takes the rest of its word as its
    value, and no separate word, as GNU `xargs -iR` does.
    """
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            return index + 1
        if skip_assignments and ASSIGNMENT_RE.match(token):
            index += 1
            continue
        if not token.startswith("-") or token == "-":
            return index
        option = token.split("=", 1)[0]
        takes_separate_value = (
            option in value_options
            and "=" not in token
        )
        if (
            token.startswith("-")
            and not token.startswith("--")
            and len(token) > 2
            and "=" not in token
        ):
            for option_index, character in enumerate(token[1:]):
                if character in attached_letters:
                    takes_separate_value = False
                    break
                if f"-{character}" not in value_options:
                    continue
                takes_separate_value = (
                    option_index == len(token[1:]) - 1
                )
                break
        index += 1
        if (
            takes_separate_value
            and index < len(tokens)
        ):
            index += 1
    return index


def _initial_command_index(segment):
    index = 0
    if len(segment) >= 2 and segment[0] == "function":
        index = 2
    while index < len(segment) and segment[index] in CONTROL_PREFIXES:
        index += 1
    while index < len(segment) and ASSIGNMENT_RE.match(segment[index]):
        index += 1
    return index


def _watch_exec(options):
    return any(
        word == "--exec"
        or (word.startswith("-") and not word.startswith("--") and "x" in word[1:])
        for word in options
    )


def next_wrapped_command_index(segment, index):
    program = program_name(segment[index])
    if program in SIMPLE_WRAPPERS:
        return skip_wrapper_options(segment, index + 1, SIMPLE_WRAPPERS[program])
    if program == "env":
        return skip_wrapper_options(segment, index + 1, ENV_VALUE_OPTIONS)
    if program == "sudo":
        return skip_wrapper_options(segment, index + 1, SUDO_VALUE_OPTIONS)
    if program == "git":
        subcommand = skip_wrapper_options(segment, index + 1, GIT_VALUE_OPTIONS)
        if segment[subcommand:subcommand + 2] == ["bisect", "run"]:
            return subcommand + 2
        return None
    if program == "fd":
        for marker in range(index + 1, len(segment)):
            if segment[marker] in {"-x", "-X", "--exec", "--exec-batch"}:
                return marker + 1
        return None
    start = index + 1
    if program in GUARD_WRAPPERS:
        prefix, value_options, positional_arguments = GUARD_WRAPPERS[program]
        if program == "uv":
            start = skip_wrapper_options(segment, start, value_options)
        if segment[start:start + len(prefix)] != prefix:
            return None
        start += len(prefix)
    elif program in PROCESS_WRAPPERS:
        value_options, positional_arguments = PROCESS_WRAPPERS[program]
    else:
        return None
    # A watch command can start with an assignment, as in 'n=$1; echo "$n"'.
    options_end = skip_wrapper_options(
        segment, start, value_options, ATTACHED_VALUE_LETTERS.get(program, ""),
        skip_assignments=program != "watch",
    )
    # A literal watch string is shell code. Keep watch as the program
    # so that the checks read the string only in shell_code_strings.
    if (
        program == "watch" and options_end == len(segment) - 1
        and getattr(segment[-1], "single_quoted", False)
        and not _watch_exec(segment[start:options_end])
    ):
        return None
    return min(len(segment), options_end + positional_arguments)


def command_analysis(segment):
    positions = []
    index = _initial_command_index(segment)
    while index < len(segment):
        positions.append(index)
        next_index = next_wrapped_command_index(segment, index)
        if next_index is None:
            break
        index = next_index
    return positions, index


def command_index(segment):
    _, index = command_analysis(segment)
    return index


def variable_program_readings(segment):
    """Yield `segment`, then the command after each program word that is only
    a variable, such as `$SUDO`: it can be empty or hold a wrapper (#1057).
    That command starts after the options of `sudo` and a `timeout` duration."""
    while segment:
        yield segment
        index = command_index(segment)
        if index >= len(segment) or not VARIABLE_WORD_RE.fullmatch(segment[index]):
            return
        index = skip_wrapper_options(segment, index + 1, SUDO_VALUE_OPTIONS)
        if DURATION_RE.fullmatch("".join(segment[index:index + 1])):
            index += 1
        segment = segment[index:]


def invocation_segments(segment):
    """Yield `segment`, then the `variable_program_readings` of each command
    that its `find` runs: the words after an `-exec`, `-execdir`, `-ok`, or `-okdir` word, up to the next
    `;` or `+`.

    Each such word starts a command, also one inside an earlier command or
    the value of a test, as in `find . -name -exec -o -exec env \\;`. The
    guard does not know the arguments of each test, so it reads more
    commands than `find` runs, and the checks fail closed (#871).
    """
    yield segment
    index = command_index(segment)
    if index >= len(segment) or program_name(segment[index]) not in FIND_PROGRAMS:
        return
    for marker_index in range(index + 1, len(segment)):
        if segment[marker_index] not in {"-exec", "-execdir", "-ok", "-okdir"}:
            continue
        command_end = marker_index + 1
        while command_end < len(segment) and segment[command_end] not in {";", "+"}:
            command_end += 1
        yield from variable_program_readings(segment[marker_index + 1:command_end])


def _fish_shell_commands(segment):
    index = command_index(segment)
    if index >= len(segment) or program_name(segment[index]) != "fish":
        return
    arguments = segment[index + 1:]
    argument_index = 0
    while argument_index < len(arguments):
        argument = arguments[argument_index]
        if argument == "--" or not argument.startswith("-"):
            return
        if argument in {"-c", "--command", "-C", "--init-command"}:
            if argument_index + 1 < len(arguments):
                yield arguments[argument_index + 1]
            argument_index += 2
            continue
        if argument.startswith(("--command=", "--init-command=")):
            yield argument.split("=", 1)[1]
        elif argument.startswith("-") and not argument.startswith("--"):
            short_options = argument[1:]
            for option_index, option in enumerate(short_options):
                if option not in {"c", "C"}:
                    continue
                inline_command = short_options[option_index + 1:]
                if inline_command:
                    yield inline_command
                elif argument_index + 1 < len(arguments):
                    yield arguments[argument_index + 1]
                    argument_index += 1
                break
        argument_index += 1


def nested_launcher_commands(segment):
    """Yield the code that the command of `segment` runs from its words."""
    yield from shell_code_strings(segment)
    yield from launcher_templates(segment)


def shell_code_strings(segment):
    """Yield the code strings that the command of `segment` runs: the `-c`
    strings of a shell, literal watch code, and the words of `eval` and `trap`."""
    index = command_index(segment)
    if index >= len(segment):
        return
    program = program_name(segment[index])
    if program in SHELL_PROGRAMS:
        call = shell_call(program, segment[index + 1:])
        if program == "fish":
            yield from _fish_shell_commands(segment)
        elif call.command is not None:
            yield call.command
        elif getattr(call.operand, "expands", False) and (
            VARIABLE_WORD_RE.fullmatch(call.operand)
        ):
            # `$FLAGS` can hold options, as in `bash $FLAGS -c CMD`.
            rest = segment.index(call.operand, index + 1) + 1
            yield from shell_code_strings([program, *segment[rest:]])
    elif program == "watch":
        yield segment[-1]
    elif program == "eval":
        yield " ".join(segment[index + 1:])
    elif program == "trap":
        # The shells run the first word after one `--`, but a word that the
        # guard reads in another way, such as `{fd}` of zsh's `{fd}>f`, moves
        # it, so each word is code (#913).
        yield from segment[index + 1:]


def launcher_templates(segment):
    """Yield the command text that `parallel` or `watch` runs through a shell.

    With no command, `parallel` runs each input as a command. With an
    option that the guard does not know, the guard cannot tell where the
    command starts, so each input counts as a command too.
    """
    positions, _ = command_analysis(segment)
    for position in positions:
        program = program_name(segment[position])
        if program not in {"parallel", "watch"}:
            continue
        nested_index = next_wrapped_command_index(segment, position)
        if nested_index is None or nested_index >= len(segment):
            continue
        arguments = segment[nested_index:]
        if program == "watch":
            if not _watch_exec(segment[position + 1:nested_index]):
                yield " ".join(arguments)
            continue
        command_length = len(before_parallel_inputs(arguments))
        if command_length:
            yield " ".join(arguments[:command_length])
        if not command_length or has_unknown_parallel_option(
            segment[position + 1:nested_index]
        ):
            for argument in arguments[command_length:]:
                if argument not in PARALLEL_INPUT_SEPARATORS:
                    yield argument


def env_split_invocations(segment):
    positions, _ = command_analysis(segment)
    for position in positions:
        if program_name(segment[position]) != "env":
            continue
        split_string = None
        remaining_index = None
        argument_index = position + 1
        while argument_index < len(segment):
            argument = segment[argument_index]
            if argument == "--" or ASSIGNMENT_RE.match(argument):
                break
            if argument in {"-S", "--split-string"}:
                if argument_index + 1 < len(segment):
                    split_string = segment[argument_index + 1]
                    remaining_index = argument_index + 2
                break
            if argument.startswith("--split-string="):
                split_string = argument.split("=", 1)[1]
                remaining_index = argument_index + 1
                break
            if argument.startswith("-S") and argument != "-S":
                split_string = argument[2:].lstrip("=")
                remaining_index = argument_index + 1
                break
            if not argument.startswith("-") or argument == "-":
                break
            option = argument.split("=", 1)[0]
            argument_index += 1
            if (
                option in ENV_VALUE_OPTIONS
                and "=" not in argument
                and argument_index < len(segment)
            ):
                argument_index += 1
        if split_string is None or remaining_index is None:
            continue
        # `env -S` also splits at `\_` and drops the text after `\c`, but
        # not in single quotes. Each check reads both splits: it fails closed.
        with_escapes = split_string.split("\\c")[0].replace("\\_", " ")
        for text in dict.fromkeys((split_string, with_escapes)):
            yield from variable_program_readings(
                shlex.split(text, posix=True) + segment[remaining_index:]
            )


def _reads_code(code):
    """Report whether a command of `code` reads its input or an argument as
    shell code: a shell, `eval`, `source`, `.`, or a program named by a
    path, such as a script that the command writes and runs as `./f.sh`.

    Text that does not tokenize counts as code, so the check fails closed.
    """
    try:
        tokens = shell_tokens(
            strip_shell_comments(remove_line_continuations(code))
        )
    except ValueError:
        return True
    return any(
        "/" in program or program_name(program) in CODE_READERS
        for segment in command_segments(tokens)
        for program, _ in _variable_programs(segment)
    )


def _variable_programs(command):
    """Yield the program and arguments of `command`, and those of each shell,
    `eval`, or `source` after a program word that is only a variable. Another
    word there can be an argument, as in `$PY ./x.py`."""
    for words in variable_program_readings(command):
        index = command_index(words)
        if index < len(words) and (
            words is command or program_name(words[index]) in CODE_READERS
        ):
            yield words[index], words[index + 1:]


def _heredoc_programs(words):
    """Yield the program and arguments of each invocation."""
    for command in invocation_segments(words):
        yield from _variable_programs(command)


def _script_files(program, args, depth=0):
    """Yield script operands, including those in shell and eval strings."""
    name = program_name(program)
    if name in ("source", "."):
        operands = args[1:] if args[:1] == ["--"] else args
        yield from operands[:1]
    elif name in SHELL_PROGRAMS:
        operand = shell_call(name, args).operand
        if operand:
            yield operand
    elif "/" in program:
        yield program
    if depth >= MAX_NESTED_SHELL_DEPTH:
        return
    for code in shell_code_strings([program] + args):
        for words in command_segments(shell_tokens(code)):
            for nested, arguments in _heredoc_programs(words):
                yield from _script_files(nested, arguments, depth + 1)


def _script_heredocs(code, count):
    """Return the indexes of bodies that can reach a shell, source or eval."""
    code = strip_shell_comments(remove_line_continuations(code))
    scripts = set()
    files = set()
    body_segments = []
    first = index = depth = 0
    reader = compound = False
    for segment, boundary in bounded_segments(shell_tokens(code)):
        boundary = (boundary or "").strip("\n")
        readings = redirection_readings(segment)
        index += segment.count("<<")
        # A double-quoted substitution is one argument of the outer program.
        for word in readings[0]:
            if "<<" in word:
                for part in command_substitutions(word):
                    if "<<" in part:
                        after = index + part.count("<<")
                        if _reads_code(part):
                            scripts.update(range(index, after))
                        index = after
        flowing = range(first, index)
        if flowing:
            body_segments.append((flowing, segment))
            compound |= bool(depth) or ")" in boundary
        # A group can receive a redirection or feed a pipe as a unit.
        if segment[0] in ("}", "done", "fi", "esac"):
            compound |= bool(flowing) or boundary in PIPE_OPERATORS
        compound |= segment[0] in ("exec", "function") or "()" in boundary
        for words in readings:
            for program, args in _heredoc_programs(words):
                name = program_name(program)
                if name in CODE_READERS:
                    reader = True
                    scripts.update(flowing)
                    files.update(
                        os.path.normpath(word) for op, word in zip(segment, segment[1:])
                        if op == "<"
                    )
                files.update(os.path.normpath(path) for path in _script_files(program, args))
                # An editor can run a commit message as a shell script.
                if name == "git" and "commit" in args and ("-e" in args or "--edit" in args):
                    scripts.update(flowing)
        depth += boundary.count("(") - boundary.count(")")
        if boundary not in PIPE_OPERATORS:
            first = index
    if reader and (compound or index != count):
        return set(range(count))
    # A shell may read a file that an earlier pipeline wrote.
    for indexes, segment in body_segments:
        if any(os.path.normpath(word) in files for word in segment[1:] if word):
            scripts.update(indexes)
    return scripts


def remove_data_heredoc_bodies(command, depth=0):
    """Remove quoted data before the checks, keeping each delimiter in place."""
    if "<<" not in command or depth > MAX_NESTED_SHELL_DEPTH:
        return command
    code, ranges = heredoc_ranges(command)
    if not any(body.quoted for body in ranges):
        return command
    try:
        scripts = _script_heredocs(code, len(ranges))
    except ValueError:
        return command
    lines = command.split("\n")
    kept = []
    previous = 0
    for index, body in enumerate(ranges):
        if not body.quoted:
            continue
        text = "\n".join(lines[body.start:body.end])
        # Bash 3.2 runs the text after an unbalanced closing parenthesis.
        if body.nested and find_substitution_end(text, 0, case_patterns=False) is not None:
            continue
        kept.extend(lines[previous:body.start])
        if index in scripts:
            kept.extend(remove_data_heredoc_bodies(text, depth + 1).split("\n"))
        previous = body.end
    return "\n".join(kept + lines[previous:])


def nested_commands(command):
    """Return the text that `command` runs as code beside its own words,
    without repeats.

    This is each command substitution and each substitution in a heredoc
    body. When a command reads code, each body and each here string is code
    too, as in `bash <<'EOF'`, `eval "$(cat <<'EOF' ...)"`, or
    `bash <<< WORD`, unless a data pipeline reads it. Bash 3.2 ends a
    substitution at the first unbalanced `)` of a body inside it and runs
    the text after that `)` (#479).
    """
    code, bodies, _ = placed_heredoc_bodies(command, heredoc_operators)
    found = []
    # The whole command is read as well, so a body that the split misreads
    # stays under inspection.
    for text in (code, command):
        found.extend(command_substitutions(
            strip_shell_comments(remove_line_continuations(text))
        ))
    here_matches = list(HERE_STRING_RE.finditer(code))
    reads_code = bool(bodies or here_matches) and _reads_code(code)
    data = (
        items_in_data_pipelines(code, here_matches, bodies)
        if reads_code else set()
    )
    for index, match in enumerate(here_matches):
        word = match.group(1)
        if reads_code and index not in data:
            found.append(word[1:-1] if word[0] in "'\"" else word)
    for index, (body, nested, span) in enumerate(bodies, len(here_matches)):
        found.extend(body_substitutions(body))
        # The initial pass keeps quoted input for a shell behind a launcher
        # even when the launcher itself is not a code reader.
        quoted = span is not None and heredoc_operator(code[span[0]:span[1]]).quoted
        if quoted or reads_code and index not in data:
            found.append(body)
        end = find_substitution_end(body, 0, case_patterns=False) if nested else None
        if end is not None:
            found.append(body[end + 1:])
    return list(dict.fromkeys(found))
