"""Find the heredoc bodies and here strings that data pipelines read."""
import re

from core_hooks_lib.command_wrappers import SHELL_PROGRAMS
from core_hooks_lib.heredoc_lexer import HEREDOC_NAME
from core_hooks_lib.shell_lexer import (
    LIST_OPERATORS, PIPE_OPERATORS, SHELL_PUNCTUATION, shell_tokens,
    without_redirections,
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
# place of the word of each heredoc operator and here string.
ITEM_MARK = "\ue100"
# A plain list: text that bash and zsh split into the same words as the
# tokenizer, with no expansion that runs a command or sets a variable. A
# name takes all the name characters that follow `$`, so a failed match
# stays fast.
_PLAIN_PARAMETER = (
    rf"\$(?:{HEREDOC_NAME}(?![A-Za-z0-9_])|\{{{HEREDOC_NAME}\}})"
)
PLAIN_LIST_RE = re.compile(
    rf"(?:[A-Za-z0-9_@%+=:,./~ \t\n;&|<>{ITEM_MARK}-]|{_PLAIN_PARAMETER}"
    rf"|'[^'\n]*'|\"(?:[^\"$`\\!\n]|{_PLAIN_PARAMETER})*\")*"
)
# A program named by a path, which runs in a new process.
PLAIN_PATH_RE = re.compile(r"[A-Za-z0-9_@%+:,.~-]*/[A-Za-z0-9_@%+:,./~-]*")
PYTHON_PROGRAM_RE = re.compile(r"python(?:3(?:\.[0-9]+)?)?")
PYTHON_FLAGS_RE = re.compile(r"-[BEIOPSbqsuv]+")
UV_RUN_FLAGS = {
    "--no-project", "--isolated", "--no-sync", "--frozen", "--locked",
    "--offline", "-q", "--quiet",
}
UV_RUN_VALUE_OPTIONS = {"--python", "-p", "--with"}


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


def items_in_data_pipelines(code, here_matches, bodies):
    """Return the indexes of the here strings and heredoc bodies of `code`
    that a data pipeline reads.

    The items are the matches of `here_matches`, then `bodies`, as
    `placed_heredoc_bodies` returns them. The result is empty, so that the
    caller checks every item, unless the place of each body is exact, the
    text with a mark word in place of each item is a plain list (see
    `PLAIN_LIST_RE` and `_plain_pipelines`), and each mark is one word of
    its own.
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
        tokens = shell_tokens(text)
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
    another pipeline.

    Each command is a program of `DATA_PIPELINE_PROGRAMS` or
    `SHELL_PROGRAMS`, a Python program, or a program named by a path, so
    each runs in a new process. So the list holds no compound command,
    function, alias, assignment, or other builtin, such as `exec`, `hash`,
    or `set`.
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
            words = without_redirections(segment)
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
    input, and no redirection writes a file other than `/dev/null`."""
    for segment in pipeline:
        for index, token in enumerate(segment):
            target = segment[index + 1] if index + 1 < len(segment) else ""
            if ">" in token and not (
                target == "/dev/null"
                or token == ">&" and target in ("1", "2", "-")
            ):
                return False
        words = without_redirections(segment)
        if not words or not (
            words[0] in DATA_PIPELINE_PROGRAMS or _python_reads_body(words)
        ):
            return False
    return True
