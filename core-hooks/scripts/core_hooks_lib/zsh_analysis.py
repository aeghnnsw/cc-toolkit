"""Analyze a zsh command text for the traps that `zsh_traps.py` reports.

`analyze` reads a text and the code that zsh runs from it, and records what
it finds in a `Findings`. The hook turns the findings into messages.
"""
import os
import re

from core_hooks_lib.command_wrappers import MAX_NESTED_SHELL_DEPTH
from core_hooks_lib.heredoc_lexer import heredoc_operators, placed_heredoc_bodies, split_heredoc_bodies
from core_hooks_lib.heredoc_readings import restart_text
from core_hooks_lib.shell_lexer import find_substitution_end
from core_hooks_lib.zsh_tokens import (
    COMMAND_PREFIXES, end_of_expansion, equals_words_in, nested_bodies, spanned_tokens,
    substitution_end, zsh_body_end,
)
from core_hooks_lib.zsh_words import (
    brace_end, code_strings, is_glob, reads_input_code, single_quote_end, unquote,
)


ESCAPE_RE = re.compile(r"\\.", re.DOTALL)
# Builtins whose `NAME=value` arguments are assignments.
DECLARATION_COMMANDS = {
    "declare", "export", "float", "integer", "local", "private", "readonly",
    "typeset",
}
# Redirections whose target is a heredoc end word, which zsh does not expand.
HEREDOC_OPERATORS = {"<<", "<<-"}
# `NAME=`, `NAME+=`, or an element assignment such as `NAME[1]=`.
ASSIGNMENT_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\[[^\]]*\])?\+?=")
# The `[key]=` or `[key]+=` start of an element of an array assignment.
ARRAY_KEY_RE = re.compile(r"\[[^\]]*\]\+?=")
IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# The flags and modifiers after `${`, the name or special parameter, and
# the subscripts of a `${...}` expansion.
PARAMETER_START_RE = re.compile(r"\$\{(?:\([^)]*\))?[\^=~#]*")
PARAMETER_NAME_RE = re.compile(r"(?:[A-Za-z_][A-Za-z0-9_]*|[0-9]+|[@*#?$!-])")
SUBSCRIPTS_RE = re.compile(r"(?:\[[^\]]*\])*")
# The operators whose word zsh expands as a word, such as `:-` in
# `${x:-word}`. zsh does not expand an `=word` in the word of `?` or of a
# pattern operator, such as `#`.
DEFAULT_OPERATOR_RE = re.compile(r"::=|:?[-+=]")
CONDITION_EQUALS_OPERATORS = {"=", "==", "=~"}
# Precommand modifiers after which a declaration command still reads
# assignments, as in `builtin local x==y`.
DECLARATION_PRECOMMANDS = {"-", "builtin", "exec", "noglob"}
# A word that is one unquoted variable and nothing else: `$NAME` or `${NAME}`.
BARE_VARIABLE_RE = re.compile(
    r"\$(?:([A-Za-z_][A-Za-z0-9_]*)|\{([A-Za-z_][A-Za-z0-9_]*)\})"
)
# After one of these commands, a glob expands in another directory.
DIRECTORY_COMMANDS = {"cd", "popd", "pushd"}
# A zsh parameter flag after `$`, such as `{(f)` in `${(f)x}`.
FLAG_RE = re.compile(r"\{\(([^)]*)\)")
# An unbraced variable followed by `:` and a letter, after `$`.
MODIFIER_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*):([A-Za-z])")
PAGER_COMMANDS = {"head", "tail"}
TEST_PROGRAMS = {"py.test", "pytest", "validate_packages.py"}
TEST_MODULES = {"pytest", "unittest"}
# Words after which a test program is a command, as in `uv run pytest`.
RUN_WORDS = {"run", "uvx"}
PYTHON_RE = re.compile(r"python[0-9.]*")
# A `head` option that holds the count 0, such as `-0`, `-n0`, or
# `--lines=0`; and the options whose next word is the count.
HEAD_ZERO_RE = re.compile(r"-[nc]?0+|--(?:lines|bytes)=0+")
HEAD_COUNT_OPTIONS = {"-n", "-c", "--lines", "--bytes"}
# A GNU `cat` option that BSD `cat` lacks: -A, -E, -T, or a long option.
GNU_CAT_OPTION_RE = re.compile(r"-[A-Za-z]*[AET][A-Za-z]*|--.+")


class Findings:
    """What the analysis of one command and its substitutions found."""

    def __init__(self):
        self.equals_words = []
        # Words that are one unquoted variable, such as `$PY`.
        self.variable_words = []
        # The words of each `set` command and each `for ... in` list.
        self.split_lists = []
        # Variable name -> "array", "spaced", or "scalar".
        self.assignments = {}
        self.glob_words = []
        self.changes_directory = False
        self.flags = []
        # (name, letter) of each `$NAME:` followed by a letter.
        self.modifiers = []
        # True after a `set` or `setopt` command that turns on `pipefail`.
        self.pipefail = False
        # (test, pager) of each test command whose output goes through a
        # pipe to `tail` or `head` while `pipefail` is off.
        self.hidden_statuses = []
        self.head_zero_counts = []
        self.gnu_cat_options = []
        self.timeout = False
        # True when substitutions nest deeper than the analysis reads, and
        # the unread text holds an `=`.
        self.too_deep = False
        # True when the analysis cannot tell where a command substitution
        # ends or which lines after a heredoc operator line are code, and the
        # unread text holds an `=` (#872).
        self.unread = False
        # True when a command of the text that `analyze` reads, or of a
        # command substitution in it, makes zsh read its input as code.
        self.reads_input = False

    def add_equals_findings(self, other, start=None):
        """Add the `=word` findings of `other`; with `start`, each `=word`
        gets that index."""
        self.equals_words.extend(
            word if start is None else word._replace(start=start)
            for word in other.equals_words
        )
        self.too_deep = self.too_deep or other.too_deep
        self.unread = self.unread or other.unread


def variable_name(word):
    """Return NAME when `word` is `$NAME` or `${NAME}`, otherwise None."""
    match = BARE_VARIABLE_RE.fullmatch(word)
    return match and (match.group(1) or match.group(2))


def _expansions(text):
    """Yield (index, quoted) for each `$` that zsh expands in the word
    `text`; `quoted` is true for a `$` in double quotes.

    zsh expands a `$` in unquoted and double-quoted text, not in single
    quotes or after a backslash. The commands of a `$(...)` or backtick
    substitution are skipped; `analyze` reads them on their own.
    """
    index = 0
    double = False
    while index < len(text):
        character = text[index]
        if character == "\\":
            index += 2
        elif character == "'" and not double:
            index = single_quote_end(text, index + 1) + 1
        elif character == '"':
            double = not double
            index += 1
        elif character == "`" or text.startswith("$(", index):
            index = substitution_end(text, index, [])
        elif character == "$":
            yield index, double
            index += 1
        else:
            index += 1


def _default_word_start(text, index):
    """Return the index where the word of the `${...}` expansion at `index`
    starts, when zsh expands that word as a word, as in `${x:-word}`,
    `${:-word}`, or `${${x}:-word}`. Returns None for another expansion."""
    match = PARAMETER_START_RE.match(text, index)
    if not match:
        return None
    position = match.end()
    if text.startswith(("$", "`"), position):
        position = end_of_expansion(text, position)
    else:
        name = PARAMETER_NAME_RE.match(text, position)
        position = name.end() if name else position
    if position is None:
        return None
    position = SUBSCRIPTS_RE.match(text, position).end()
    operator = DEFAULT_OPERATOR_RE.match(text, position)
    return operator.end() if operator else None


def _record_expansions(text, start, findings):
    """Add the parameter flags, modifiers, and default-word `=word`s of the
    word `text`, which starts at the index `start` of the whole command, to
    `findings`.

    zsh expands the word of an unquoted `${x:-word}` as a word, so an
    `=word` there is a trap, as in `${x:-==}`.
    """
    for index, quoted in _expansions(text):
        expansion = text[index + 1:]
        flag = FLAG_RE.match(expansion)
        if flag:
            findings.flags.append("${(" + flag.group(1) + ")...}")
        modifier = MODIFIER_RE.match(expansion)
        if modifier:
            findings.modifiers.append(modifier.groups())
        word_start = None if quoted else _default_word_start(text, index)
        if word_start is not None:
            close = brace_end(text, index + 2)
            findings.equals_words.extend(equals_words_in(text, start, word_start, close))


def _record_array(text, start, base, findings, depth, equals_words):
    """Add the `=word`s of the array assignment whose `(` is at the index
    `start` of the word `text` to `equals_words`, and read the commands of
    its elements.

    `base` is the index of `text` in the whole command. zsh expands each
    element as a word, with the parts after a `:`, and the value after a
    `[key]=` start.
    """
    close = find_substitution_end(text, start + 1)
    body_start = start + 1
    body = text[body_start:len(text) if close is None else close]
    bodies = []
    for kind, token, token_start, _ in spanned_tokens(body, bodies):
        if kind != "word":
            continue
        key = ARRAY_KEY_RE.match(token.text)
        equals_words.extend(equals_words_in(
            token.text, base + body_start + token_start,
            key.end() if key else 0, colon=True,
        ))
    _analyze_bodies(body, bodies, findings, depth, base + body_start)


def _record_condition(words, findings):
    """Add the `=word`s of one `[[ ... ]]` primary to `findings`.

    `words` are (text, start) pairs; a binary operator such as `<`, and a
    pattern group such as `(a|b)`, has no start. zsh does no brace expansion
    in a test. zsh reads three words as an operand, a binary operator, and an
    operand, and fewer words as a test and its operand. So `==` is an
    operand in `[[ -n == ]]` and an operator in `[[ a == b ]]`.
    """
    for position, (text, start) in enumerate(words):
        operator = position == 1 and len(words) >= 3 and text in CONDITION_EQUALS_OPERATORS
        if start is not None and not operator:
            findings.equals_words.extend(equals_words_in(text, start, braces=False))


def _record_assignment(word, start, findings, depth, equals_words):
    """Add the assignment `word`, which starts at the index `start` of the
    whole command, to `findings`, and its `=word`s to `equals_words`.

    zsh expands the value and each part after a `:` in it as a word, as in
    `PATH=$PATH:=x`, but does no brace expansion in a scalar value.
    """
    match = ASSIGNMENT_RE.match(word.text)
    value = word.text[match.end():]
    if value.startswith("("):
        _record_array(word.text, match.end(), start, findings, depth, equals_words)
        kind = "array"
    else:
        equals_words.extend(equals_words_in(
            word.text, start, match.end(), colon=True, braces=False,
        ))
        kind = "spaced" if word.quoted_space else "scalar"
    # An element assignment does not change the kind of the variable.
    if match.group(2) is None:
        findings.assignments[match.group(1)] = kind


def _command_words(words):
    """Return `words` from the command name on, without prefixes such as
    `time` and without assignments."""
    index = 0
    while index < len(words) and (
        words[index] in COMMAND_PREFIXES or ASSIGNMENT_RE.match(words[index])
    ):
        index += 1
    return words[index:]


def _test_command(words):
    """Return the test or validator word of one command, or None.

    The word is the command name, such as `pytest`; the module of
    `-m pytest` or `-m unittest`; a test program after `run` or `uvx`, as
    in `uv run pytest`; or the first argument of a Python interpreter, as
    in `python3 scripts/validate_packages.py`.
    """
    words = _command_words(words)
    for index, word in enumerate(words):
        module = words[index + 1] if word == "-m" and index + 1 < len(words) else word[2:]
        if word.startswith("-m") and module in TEST_MODULES:
            return module
    python = bool(words) and PYTHON_RE.fullmatch(os.path.basename(words[0]))
    for index, word in enumerate(words):
        if os.path.basename(word) not in TEST_PROGRAMS:
            continue
        if index == 0 or RUN_WORDS.intersection(words[:index]):
            return word
        if python and all(option.startswith("-") for option in words[1:index]):
            return word
    return None


def _record_bsd_options(words, findings):
    """Add the BSD tool traps of one command to `findings`.

    `words` start at the command name. A `--` word ends the options. A path
    to `timeout`, such as `/usr/bin/timeout`, is not a trap.
    """
    if not words:
        return
    if words[0] == "timeout":
        findings.timeout = True
    name = os.path.basename(words[0])
    if name not in ("head", "cat"):
        return
    arguments = words[1:]
    for index, word in enumerate(arguments):
        if word == "--":
            return
        following = arguments[index + 1] if index + 1 < len(arguments) else ""
        if name == "cat" and GNU_CAT_OPTION_RE.fullmatch(word):
            findings.gnu_cat_options.append(word)
        elif name == "head" and HEAD_ZERO_RE.fullmatch(word):
            findings.head_zero_counts.append(word)
        elif name == "head" and word in HEAD_COUNT_OPTIONS and re.fullmatch(r"0+", following):
            findings.head_zero_counts.append(f"{word} {following}")


def _record_codes(codes, findings, depth, offset):
    """Add the `=word` findings of each text of `codes`, which zsh reads as
    code, as in `eval '...'`, to `findings`. Each gets the index `offset`,
    outside the code, so that it gets no corrected command."""
    for code in codes:
        code_findings = Findings()
        analyze(code, code_findings, depth + 1)
        findings.add_equals_findings(code_findings, offset)


def _end_command(words, operator, piped_test, findings, depth, offset):
    """Record the pipefail, BSD tool, code string, and input code findings
    of one command that ends at `operator`.

    `piped_test` is the test word of an earlier command of the pipeline.
    `depth` and `offset` are those of the text that `analyze` reads.
    Returns the test word that the next command of the pipeline reads, or
    None.
    """
    _record_codes(code_strings(words), findings, depth, offset)
    findings.reads_input = findings.reads_input or reads_input_code(words)
    words = _command_words(words)
    name = os.path.basename(words[0]) if words else ""
    _record_bsd_options(words, findings)
    if name in ("set", "setopt", "unsetopt"):
        for previous, word in zip(words, words[1:]):
            if word.lower().replace("_", "") == "pipefail":
                findings.pipefail = name != "unsetopt" and not previous.startswith("+")
    if piped_test and name in PAGER_COMMANDS and not findings.pipefail:
        findings.hidden_statuses.append((piped_test, name))
    if operator in ("|", "|&"):
        return piped_test or _test_command(words)
    return None


def analyze(text, findings, depth, offset=0):
    """Add the traps of `text` and its command substitutions to `findings`;
    `offset` is the index of `text` in the whole command."""
    if depth > MAX_NESTED_SHELL_DEPTH:
        # The analysis reads no deeper. An `=` in the unread text can start
        # an `=word`, so the check fails closed.
        findings.too_deep = findings.too_deep or "=" in text
        return
    bodies = []
    command_start = True
    command_word = None
    # The redirection operator before the next word, such as `>` or `<<`.
    redirection = None
    # The (text, start) words of the current `[[ ... ]]` primary, or None
    # outside a test, and the depth of a pattern group such as `(b|c)` in
    # `[[ a == (b|c) ]]`.
    condition = None
    group_depth = 0
    # The state of a `for` loop before its list: "name", "in", or "list",
    # inside the parentheses of `for x (a b)`.
    for_state = None
    # The words of the current `set` command or `for ... in` list.
    split_words = None
    # The part of a `case` statement: "word", "in", "pattern", or "body";
    # None outside one. zsh does no brace expansion in the word and the
    # patterns, and a glob between `case` and `esac` can be a pattern.
    case_state = None
    # The words of the current command, without redirection targets.
    words = []
    # The test word of an earlier command of the current pipeline.
    piped_test = None
    # True after a `time` that starts the current command, and the `=word`s
    # of the assignments after it. zsh expands them only when a command, a
    # redirection, or a pipe follows, as in `time x==y true`, not in
    # `time x==y`.
    timed = False
    timed_equals = []
    # True after the word `repeat`, whose next word is a count.
    repeat_count = False
    # The code of each here string. The flag of the enclosing text waits
    # while the analysis sets the flag of this text.
    inputs, outer_reads_input = [], findings.reads_input
    findings.reads_input = False
    code, heredocs, unread = split_heredoc_bodies(text, zsh_body_end)
    if unread is not None:  # see `heredoc_readings.code_readings`
        starts, split_unread = [], unread
        unread = placed_heredoc_bodies(text, heredoc_operators, zsh_body_end, starts)[2]
        later = restart_text(text, split_unread, starts)
        if later is not None:  # a restart counts as a depth, so restarts stay bounded
            analyze(later, findings, depth + 1, offset + len(text) - len(later))
    findings.unread = findings.unread or "=" in (unread or "")
    for kind, token, start, _ in spanned_tokens(code, bodies):
        if kind == "word":
            _record_expansions(token.text, offset + start, findings)
        if condition is not None:
            if group_depth:
                if kind == "operator" and token in "()":
                    group_depth += 1 if token == "(" else -1
            elif kind == "operator" and token == "(" and condition:
                # After an operand, `(` starts a pattern group, not a group
                # of tests.
                group_depth = 1
                condition.append(("(...)", None))
            elif kind == "word" and token.text == "]]" or kind == "operator":
                _record_condition(condition, findings)
                condition = None if kind == "word" else []
            elif kind == "redirection":
                condition.append((token, None))
            elif kind == "word" and (condition or token.text != "!"):
                condition.append((token.text, offset + start))
            continue
        if kind == "operator":
            if for_state == "in" and token == "(":
                for_state, split_words = "list", []
                findings.split_lists.append(split_words)
                continue
            if for_state == "list" and token == ")":
                for_state = split_words = None
                command_start, command_word, words = True, None, []
                continue
            if case_state == "pattern" and token in ("(", "|"):
                continue
            if case_state == "pattern" and token == ")":
                case_state = "body"
            elif case_state == "body" and token in (";;", ";&", ";;&", ";|"):
                case_state = "pattern"
            if token in ("|", "|&"):
                findings.equals_words.extend(timed_equals)
            piped_test = _end_command(words, token, piped_test, findings, depth, offset)
            words = []
            command_start, command_word = True, None
            for_state = split_words = None
            timed, timed_equals = False, []
            continue
        if kind == "redirection":
            redirection = token
            findings.equals_words.extend(timed_equals)
            timed_equals = []
            continue
        if kind == "arithmetic":
            command_start = False
            continue
        word = token.text
        if redirection is not None:
            operator = redirection.lstrip("0123456789")
            if operator not in HEREDOC_OPERATORS:
                # zsh does no brace expansion in a here-string word.
                findings.equals_words.extend(
                    equals_words_in(word, offset + start, braces=operator != "<<<")
                )
            if operator == "<<<":
                inputs.append(unquote(word))
            redirection = None
            continue
        words.append(word)
        if for_state == "name":
            for_state = "in"
            continue
        if for_state == "in":
            # `for x y in ...` names more than one variable.
            if word not in ("do", "in") and IDENTIFIER_RE.fullmatch(word):
                continue
            for_state = None
            if word == "in":
                split_words = []
                findings.split_lists.append(split_words)
            continue
        if case_state in ("word", "pattern") and word != "esac":
            findings.equals_words.extend(equals_words_in(word, offset + start, braces=False))
            case_state = "in" if case_state == "word" else case_state
            continue
        if case_state == "in":
            case_state = "pattern"
            continue
        if repeat_count:
            # zsh expands the count of `repeat` too.
            findings.equals_words.extend(equals_words_in(word, offset + start))
            repeat_count = False
            command_start = True
            continue
        if command_start:
            if word == "[[":
                condition = []
                continue
            if word in COMMAND_PREFIXES:
                timed = word == "time" and all(prefix == "!" for prefix in words[:-1])
                continue
            if ASSIGNMENT_RE.match(word):
                target = timed_equals if timed else findings.equals_words
                _record_assignment(token, offset + start, findings, depth, target)
                continue
            command_start, command_word = False, word
            findings.equals_words.extend(timed_equals)
            timed_equals = []
            repeat_count = word == "repeat"
            if word in DIRECTORY_COMMANDS:
                findings.changes_directory = True
            if word in ("case", "esac"):
                case_state = "word" if word == "case" else None
            if word == "for":
                for_state = "name"
                continue
            if word == "set":
                split_words = []
                findings.split_lists.append(split_words)
                continue
        elif command_word in DECLARATION_COMMANDS and ASSIGNMENT_RE.match(word):
            _record_assignment(token, offset + start, findings, depth, findings.equals_words)
            continue
        elif command_word in DECLARATION_PRECOMMANDS and word in DECLARATION_COMMANDS:
            command_word = word
            continue
        elif command_word == "function" and word == "{":
            # The body of `function NAME {` or `function {` starts here.
            command_start, command_word = True, None
            continue
        equals = equals_words_in(word, offset + start)
        if equals:
            findings.equals_words.extend(equals)
        elif case_state is None and command_word != "noglob" and is_glob(word):
            findings.glob_words.append(word)
        if split_words is not None and not (
            command_word == "set" and word.startswith("-")
        ):
            split_words.append(word)
        # `eval` reads its arguments again as shell code, so it splits them.
        if variable_name(word) and command_word != "eval":
            findings.variable_words.append(word)
    _end_command(words, None, piped_test, findings, depth, offset)
    _analyze_bodies(code, bodies, findings, depth, offset)
    for body, operator in heredocs:
        if not operator.quoted:
            _record_heredoc_body(body, findings, depth)
    if findings.reads_input:  # zsh reads its input, so each here string and body can be code
        _record_codes(inputs + [body for body, _ in heredocs], findings, depth, offset)
    findings.reads_input = findings.reads_input or outer_reads_input


def _analyze_bodies(text, bodies, findings, depth, offset=0):
    """Read each command that `substitution_end` added to `bodies` from
    `text`, whose index in the whole command is `offset`.

    A None command marks text from its start that the analysis cannot
    read. An `=` in that text can start an `=word`, so the check fails
    closed.
    """
    for start, body in bodies:
        if body is None:
            findings.unread = findings.unread or "=" in text[start:]
        else:
            analyze(body, findings, depth + 1, offset + start)


def _record_heredoc_body(body, findings, depth):
    """Add the `=word`s of the command substitutions in a heredoc body to
    `findings`.

    zsh runs each `$(...)` and backtick substitution of the body of a
    heredoc whose end word has no quote or backslash, also in `${...}` and
    in arithmetic. Quotes are text in a body, and zsh removes each
    backslash-newline first. Other traps of the substitutions give no
    finding.
    """
    body = ESCAPE_RE.sub(
        lambda match: "" if match.group() == "\\\n" else match.group(), body
    )
    commands = []
    nested_bodies(body, 0, len(body), commands, quotes=False)
    body_findings = Findings()
    _analyze_bodies(body, commands, body_findings, depth)
    findings.add_equals_findings(body_findings)
