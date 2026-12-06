"""Find the heredoc bodies and here strings that the guard reads as data.

A data form is a whole command whose quoted heredoc body is data, such as a
`cat` file write, a `git commit` message, a `gh` body, or a Python program on
standard input; `remove_data_heredoc_bodies` removes such bodies.
`_items_in_data_pipelines` finds the bodies and here strings that a data
pipeline reads.
"""
import re
from collections import namedtuple

from core_hooks_lib.command_wrappers import SHELL_PROGRAMS
from core_hooks_lib.heredoc_lexer import _HEREDOC_NAME
from core_hooks_lib.shell_lexer import (
    LIST_OPERATORS, PIPE_OPERATORS, SHELL_PUNCTUATION, _shell_tokens,
    _without_redirections,
)


# A data pipeline keeps its heredoc body or here string as data, also when
# another command of the text reads code (#844). Each of its commands is one
# of these programs or a Python form (see `_python_reads_body`). Each reads
# its input or its files and prints; none writes a file or runs its input.
DATA_PIPELINE_PROGRAMS = {"cat", "grep", "head", "tail", "wc"}
# The redirection operators that a plain list of simple commands can hold.
REDIRECTION_OPERATORS = {
    "<", ">", ">>", "<<", "<<<", "<>", ">|", ">&", "<&", "&>", "&>>",
}
# The guard puts one mark word, this character around the item's number, in
# place of the word of each heredoc operator and here string (#844).
ITEM_MARK = "\ue100"
# Whole-command forms whose quoted heredoc body is data (#445), or a Python
# program (#671). The checks also read such a body as data when safe lines
# follow the form (#731, #878). The first line uses a strict grammar, so the
# shell ends it in top-level state and reads each word as one argument:
# words of plain characters, `'...'` strings, and `"..."`
# strings without expansions other than `$NAME`; redirections with their
# targets; `&&`; `;`; and one heredoc operator. A line outside this grammar
# is not an allowed form.
_PARAMETER = rf"\${_HEREDOC_NAME}|\$\{{{_HEREDOC_NAME}\}}"
_QUOTED_DELIMITER = rf"'{_HEREDOC_NAME}'|\"{_HEREDOC_NAME}\"|\\{_HEREDOC_NAME}"
_FORM_WORD = (
    r"(?:[A-Za-z0-9_@%+=:,./~-]|'[^'\n]*'"
    rf"|\"(?:[^\"$`\\!\n]|{_PARAMETER})*\")+"
)
DATA_FORM_TOKEN_RE = re.compile(
    r"(?:"
    rf"(?P<substitution>\"\$\(cat[ \t]+<<(?P<inner>{_QUOTED_DELIMITER})[ \t]*$)"
    rf"|(?P<heredoc><<(?P<outer>{_QUOTED_DELIMITER}))"
    r"|(?P<separator>&&|;)"
    rf"|(?P<redirection>[0-9]?>&[0-9]|[0-9]?>>?[ \t]*{_FORM_WORD})"
    rf"|(?P<word>{_FORM_WORD})"
    r")(?=[ \t;]|&&|$)"
)
# A plain list (#844): text that bash and zsh split into the same words as
# the tokenizer, with no expansion that runs a command or sets a variable.
# Outside quotes it holds the characters of `_FORM_WORD`, blanks, newlines,
# the characters of separators and redirections, item marks, and
# `$NAME`; `"..."` strings hold no expansion other than `$NAME`. A name
# takes all the name characters that follow `$`, so a failed match stays
# fast.
_PLAIN_PARAMETER = (
    rf"\$(?:{_HEREDOC_NAME}(?![A-Za-z0-9_])|\{{{_HEREDOC_NAME}\}})"
)
PLAIN_LIST_RE = re.compile(
    rf"(?:[A-Za-z0-9_@%+=:,./~ \t\n;&|<>{ITEM_MARK}-]|{_PLAIN_PARAMETER}"
    rf"|'[^'\n]*'|\"(?:[^\"$`\\!\n]|{_PLAIN_PARAMETER})*\")*"
)
# A program named by a path, which runs in a new process (#844).
PLAIN_PATH_RE = re.compile(r"[A-Za-z0-9_@%+:,.~-]*/[A-Za-z0-9_@%+:,./~-]*")
GH_DATA_SUBCOMMANDS = {
    "pr": {"create", "edit", "comment", "review"},
    "issue": {"create", "edit", "comment"},
}
PYTHON_PROGRAM_RE = re.compile(r"python(?:3(?:\.[0-9]+)?)?")
PYTHON_FLAGS_RE = re.compile(r"-[BEIOPSbqsuv]+")
UV_RUN_FLAGS = {
    "--no-project", "--isolated", "--no-sync", "--frozen", "--locked",
    "--offline", "-q", "--quiet",
}
UV_RUN_VALUE_OPTIONS = {"--python", "-p", "--with"}
# Git subcommands that may share the first line with a form. Without a
# redirection or `--output`, which `_is_shared_segment` refuses, none of them
# changes how a later `git commit` reads its message.
GIT_SEGMENT_SUBCOMMANDS = {"add", "diff", "log", "show", "status"}
# An allowed form: `lines` are its command lines without the body, `kind` is
# "heredoc" or "substitution" (`"$(cat <<'EOF'`), and `rest` are the lines
# after the form.
DataForm = namedtuple("DataForm", "lines kind rest")
# Programs that may run on the lines after an allowed form, so that the
# checks still read its body as data (#731). A later quoted heredoc of one
# of them other than `sed` is data too (#878). Other than `sed`, none of
# them runs a program that its words name, or code from a file that the form
# can write, such as a `gh` alias or a `git` hook. `sed` and Python can run
# a shell command from their program text, from their input, or from a file
# that a form wrote, as GNU `sed e` does, and the guard reads neither
# program (#671). So after a `sed` or Python line, only the hidden command
# check reads the bodies as data (#878).
LATER_LINE_PROGRAMS = {
    "[", "cat", "cd", "echo", "false", "grep", "head", "ls", "mkdir",
    "printf", "sed", "tail", "test", "true", "wc",
}
DATA_BODY_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _data_form_segments(line):
    """Split a form's first line into segments of (kind, text) tokens.

    Return None when the line is outside the grammar of
    `DATA_FORM_TOKEN_RE` or has an empty segment. A heredoc token also
    carries its delimiter word. A redirection token holds its target, so
    the target is never read as a program word.
    """
    segments = [[]]
    index = len(line) - len(line.lstrip(" \t"))
    while index < len(line):
        match = DATA_FORM_TOKEN_RE.match(line, index)
        if match is None:
            return None
        kind = match.lastgroup
        if kind == "separator":
            segments.append([])
        else:
            delimiter = match.group("inner") or match.group("outer")
            segments[-1].append(
                (kind, match.group(kind), delimiter and delimiter.strip("'\"\\"))
            )
        index = match.end()
        while index < len(line) and line[index] in " \t":
            index += 1
    if not all(segment and segment[0][0] == "word" for segment in segments):
        return None
    return segments


def _segment_words(segment):
    return [text for kind, text, _ in segment if kind == "word"]


def _git_subcommand(words):
    """Return the subcommand of `git [-C DIR] SUBCOMMAND ...`, or None."""
    if words[:1] != ["git"]:
        return None
    rest = words[1:]
    if rest[:1] == ["-C"] and len(rest) > 1:
        rest = rest[2:]
    return rest[0] if rest else None


def _python_reads_body(words):
    """Report whether the words of one segment are a Python form: Python
    reads its program from standard input.

    `PYTHON_PROGRAM_RE`, `PYTHON_FLAGS_RE`, and the `UV_RUN_*` options define
    the form. Any other word, such as `-c`, `-m`, a script, a path, or an
    unknown option, fails closed.
    """
    if words[:2] == ["uv", "run"]:
        index = 2
        while index < len(words) and words[index].startswith("-"):
            name, equals, _ = words[index].partition("=")
            if name in UV_RUN_VALUE_OPTIONS:
                index += 1 if equals else 2
            elif words[index] in UV_RUN_FLAGS:
                index += 1
            else:
                return False
        words = words[index:]
    if not words or not PYTHON_PROGRAM_RE.fullmatch(words[0]):
        return False
    index = 1
    while index < len(words) and PYTHON_FLAGS_RE.fullmatch(words[index]):
        index += 1
    return index == len(words) or words[index] == "-"


def _data_form_program(words):
    """Return the program of a form segment whose body is data or a Python
    program, or None.

    `cat` writes its input, `git commit` reads a message, and the `gh`
    subcommands read a body. None of them runs its input as code. Python
    runs its body as Python, which runs no shell substitution, and the
    guard reads no Python code (#671).
    """
    if words[:1] == ["cat"]:
        return "cat"
    if _python_reads_body(words):
        return "python"
    if _git_subcommand(words) == "commit":
        return "git"
    if (
        words[:1] == ["gh"]
        and len(words) > 2
        and words[2] in GH_DATA_SUBCOMMANDS.get(words[1], ())
    ):
        return "gh"
    return None


def _is_shared_segment(segment, before_form):
    """Report whether a segment may share the first line with a form.

    A segment before the form writes no file, so it cannot change how the
    form's program reads the body: it has no redirection other than a
    duplication such as `2>&1`, and no `--output` option of `git diff`,
    `log`, or `show`. For example, `git log ... > .git/config` can set the
    editor that `git commit -e` runs the body with (#479).
    """
    words = _segment_words(segment)
    if before_form and (
        any(
            kind == "redirection" and not re.fullmatch(r"[0-9]?>&[0-9]", text)
            for kind, text, _ in segment
        )
        or any(re.sub(r"[\\'\"]", "", word).startswith("--out") for word in words)
    ):
        return False
    if before_form and words[:1] in (["cd"], ["mkdir"]):
        return True
    return _git_subcommand(words) in GIT_SEGMENT_SUBCOMMANDS


def _data_form(command):
    """Return the DataForm that starts `command`, or None (#445, #671).

    The first line fits the grammar of `DATA_FORM_TOKEN_RE`, so the shell
    ends it in top-level state. It holds one heredoc operator, whose program
    `_data_form_program` names, and its other segments pass
    `_is_shared_segment`. The body ends at a line equal to the delimiter,
    and no body line starts with the delimiter or holds a control character.
    """
    lines = command.split("\n")
    segments = _data_form_segments(lines[0])
    if segments is None:
        return None
    operators = [
        (index, token)
        for index, segment in enumerate(segments)
        for token in segment
        if token[0] in ("heredoc", "substitution")
    ]
    if len(operators) != 1:
        return None
    position, (kind, _, delimiter) = operators[0]
    program = _data_form_program(_segment_words(segments[position]))
    if program is None or (kind == "substitution" and program in ("cat", "python")):
        return None
    if not all(
        _is_shared_segment(segment, index < position)
        for index, segment in enumerate(segments)
        if index != position
    ):
        return None
    if program in ("cat", "python") and position != len(segments) - 1:
        # A later command can run a file that `cat` or Python writes.
        return None

    end = _data_body_end(lines, 1, delimiter)
    if end is None:
        return None
    body = lines[1:end]
    after = end + 1
    if kind == "substitution":
        # Bash 3.2 reads `"$(cat <<'EOF'` to the first `)` of the body and
        # runs the text after it. Before it reads the heredoc, it also
        # deletes a backslash-newline and expands `$'...'`, which can make a
        # new terminator line. A body without `)`, a backslash, or `$`
        # reaches the heredoc unchanged.
        if any(character in line for line in body for character in ")\\$"):
            return None
        if after == len(lines) or not re.fullmatch(r"[ \t]*\)\"[ \t]*", lines[after]):
            return None
        after += 1
    return DataForm([lines[0]] + lines[end:after], kind, lines[after:])


def _data_body_end(lines, start, delimiter):
    """Return the index of the line that ends the quoted heredoc body that
    starts at `lines[start]`, or None.

    The body ends at a line equal to `delimiter`. A body line that starts
    with the delimiter or holds a control character fails, because bash 3.2
    and ksh end a heredoc at a line such as `EOF)`.
    """
    end = next(
        (index for index in range(start, len(lines)) if lines[index] == delimiter),
        None,
    )
    if end is None or any(
        line.lstrip().startswith(delimiter) or DATA_BODY_CONTROL_RE.search(line)
        for line in lines[start:end]
    ):
        return None
    return end


def _command_without_data_bodies(command, after_code):
    """Return `command` without each quoted heredoc body that is data, or
    None when the guard must read the whole command (#445, #731, #878).

    The command starts with an allowed form (`_data_form`). A
    `"$(cat <<'EOF'` form must end the command: in a substitution, bash 3.2
    reads a quote of the body and can go on past the closing line. After a
    heredoc form, `_later_line_delimiter` checks each later line that is not
    blank, and passes a `sed` or Python line only when `after_code` is true.
    A later line can start one quoted heredoc, whose body ends as a form
    body ends. So no later command reads a body as shell code, and the guard
    reads the whole command after any other line, such as `bash f.sh`,
    `./f.sh`, `find -exec`, or a `git commit -e` heredoc.
    """
    form = _data_form(command)
    if form is None:
        return None
    lines = list(form.lines)
    rest = form.rest
    index = 0
    while index < len(rest):
        line = rest[index]
        lines.append(line)
        index += 1
        if not line.strip(" \t"):
            continue
        delimiter = (
            _later_line_delimiter(line, after_code) if form.kind == "heredoc" else None
        )
        if delimiter is None:
            return None
        if delimiter:
            end = _data_body_end(rest, index, delimiter)
            if end is None:
                return None
            lines.append(rest[end])
            index = end + 1
    return "\n".join(lines)


def _later_line_delimiter(line, after_code):
    """Return the delimiter of the quoted heredoc that a later line starts,
    "" when it starts none, or None when the line can read a body as code.

    The line fits the grammar of `DATA_FORM_TOKEN_RE`, and each of its
    programs is in `LATER_LINE_PROGRAMS` or is Python, with words and
    redirections only (#731). A `sed` or Python program passes only when
    `after_code` is true, because it can run a file that a form wrote as
    shell code. One segment of another program can hold a heredoc operator,
    so that its body is data too (#878). A `sed`, Python, `git`, or `gh`
    heredoc after a form fails: `sed` and Python can run their input, and a
    form can write a file, such as `.git/config`, that makes `git` run it.
    """
    segments = _data_form_segments(line)
    if segments is None:
        return None
    delimiters = []
    for segment in segments:
        program = _segment_words(segment)[0]
        runs_code = program == "sed" or bool(PYTHON_PROGRAM_RE.fullmatch(program))
        if runs_code and not after_code:
            return None
        if not runs_code and program not in LATER_LINE_PROGRAMS:
            return None
        for kind, _, delimiter in segment:
            if kind == "heredoc" and not runs_code:
                delimiters.append(delimiter)
            elif kind not in ("word", "redirection"):
                return None
    if len(delimiters) > 1:
        return None
    return delimiters[0] if delimiters else ""


def remove_data_heredoc_bodies(command, after_code=False):
    """Return `command` without each quoted heredoc body that is data (see
    `_command_without_data_bodies`), else unchanged, so the guard scans it in
    full. Only the hidden command check passes `after_code`."""
    try:
        reduced = _command_without_data_bodies(command, after_code)
    except Exception:
        return command
    return command if reduced is None else reduced


def _items_in_data_pipelines(code, here_matches, bodies):
    """Return the indexes of the here strings and heredoc bodies of `code`
    that a data pipeline reads (#844).

    The items are the matches of `here_matches`, then `bodies`, as
    `_placed_heredoc_bodies` returns them. The guard puts the operator and
    a mark word in place of each item, and splits the text into
    pipelines. The result is empty, so that the caller reads every item as
    before, unless the place of each body is exact, the text is a plain
    list (see `PLAIN_LIST_RE` and `_plain_pipelines`), and each mark is
    one word of its own.
    """
    spans = [match.span() for match in here_matches] + [
        span for _, _, span in bodies
    ]
    if None in spans:
        return set()
    operators = ["<<<"] * len(here_matches) + ["<<"] * len(bodies)
    parts = []
    position = 0
    for (start, end), index in sorted(zip(spans, range(len(spans)))):
        if start < position:
            return set()
        parts.append(code[position:start])
        parts.append(f"{operators[index]} {ITEM_MARK}{index}{ITEM_MARK} ")
        position = end
    parts.append(code[position:])
    text = "".join(parts)
    if not PLAIN_LIST_RE.fullmatch(text):
        return set()
    try:
        tokens = _shell_tokens(text)
    except ValueError:
        return set()
    marks = {
        f"{ITEM_MARK}{index}{ITEM_MARK}": index for index in range(len(spans))
    }
    pipelines = _plain_pipelines(tokens)
    if pipelines is None or sorted(
        token for token in tokens if ITEM_MARK in token
    ) != sorted(marks):
        return set()
    return {
        marks[token]
        for pipeline in pipelines
        if _is_data_pipeline(pipeline)
        for segment in pipeline
        for token in segment
        if token in marks
    }


def _plain_pipelines(tokens):
    """Split the tokens of a plain list into pipelines, each a list of
    segments of raw tokens. Return None when a command of the list can
    change the program that a later command runs, or read the body of
    another pipeline (#844).

    Each operator is a separator of `PIPE_OPERATORS` or `LIST_OPERATORS`,
    or a redirection of `REDIRECTION_OPERATORS`, and the word after each
    `<<` and `<<<` is a mark. Each command is a program of
    `DATA_PIPELINE_PROGRAMS` or `SHELL_PROGRAMS`, a Python program, or a
    program named by a path, so each runs in a new process. So the list
    holds no compound command, function, alias, assignment, or other
    builtin, such as `exec`, `hash`, or `set`.
    """
    pipelines = [[[]]]
    for index, token in enumerate(tokens):
        if token and all(character in SHELL_PUNCTUATION for character in token):
            separator = token.replace("\n", "")
            if separator in PIPE_OPERATORS:
                pipelines[-1].append([])
                continue
            if separator in LIST_OPERATORS:
                pipelines.append([[]])
                continue
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if token not in REDIRECTION_OPERATORS or (
                "<<" in token and ITEM_MARK not in following
            ):
                return None
        pipelines[-1][-1].append(token)
    for pipeline in pipelines:
        for segment in pipeline:
            if pipeline == [[]]:
                continue
            words = _without_redirections(segment)
            if not words or not (
                words[0] in DATA_PIPELINE_PROGRAMS | SHELL_PROGRAMS
                or PYTHON_PROGRAM_RE.fullmatch(words[0])
                or _python_reads_body(words)
                or PLAIN_PATH_RE.fullmatch(words[0])
            ):
                return None
    return pipelines


def _is_data_pipeline(pipeline):
    """Report whether each command of `pipeline` only reads and prints its
    input, and no redirection writes a file other than `/dev/null` (#844)."""
    for segment in pipeline:
        for index, token in enumerate(segment):
            target = segment[index + 1] if index + 1 < len(segment) else ""
            if ">" in token and not (
                target == "/dev/null"
                or token == ">&" and target in ("1", "2", "-")
            ):
                return False
        words = _without_redirections(segment)
        if not words or not (
            words[0] in DATA_PIPELINE_PROGRAMS or _python_reads_body(words)
        ):
            return False
    return True
