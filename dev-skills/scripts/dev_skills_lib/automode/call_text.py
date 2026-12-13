"""How the merge check of matt_automode_hook.py reads the text of a shell call that may name gh.

It holds the commands that read their words as data and those that run code, the here-document bodies that are data,
and the text check of a call that the shell lexer cannot read as plain words. Each check raises Unreadable for a call
that may merge in a form that the hook cannot read. merge_check.py reads the merges of a call with these checks.
"""
from __future__ import annotations

import os
import re
from urllib.parse import unquote

from dev_skills_lib import shellwords

# The hook decides that a call may merge with its own copy of may_name_gh and these two patterns, before it imports
# a module, so that a missing module blocks a merge call and passes each other call.
QUOTES = str.maketrans("", "", "'\"\\")
GH_NAME = re.compile(r"(?<![\w.-])gh(?![\w.-])")
GH_CALL = re.compile(r"(?<![\w.-])gh[ \t]+([^\s;&|()`]+)(?:[ \t]+([^\s;&|()`]+))?")
# `gh event`, as a call or as a name in text, and a command or process substitution, in text without quotes.
GH_EVENT = re.compile(r"(?<![\w.-])gh\s+event(?![\w.-])")
SUBSTITUTION = re.compile(r"\$\(|`|[<>]\(")
TOKEN = re.compile(r"[\w.-]+")
SEPARATORS = ";&|\n()`"
ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
# Only unwrap a standalone assignment. Nested substitutions and other shell commands need the full check.
LOG_ARGUMENT = r"""(?:[-\w./%:=@^~+]+|(?:--[\w-]+=)?(?P<quote>['"])[-\w./%:=@^~+ #]*(?P=quote))"""
LOG_ASSIGNMENT = re.compile(r'(?P<start>^|[;\n])[ \t]*[A-Za-z_]\w*=("?)\$\('
                            rf'(?P<log>git[ \t]+log(?:[ \t]+{LOG_ARGUMENT})*)[ \t]*\)\2(?=[ \t]*(?:[;\n]|$))')
# The form of a commit message or a PR body in a here-document: a head line, then
# "$(cat <<'EOF'", the body, the line EOF, and `)"` with a tail on the same line.
TEXT_HEREDOC = re.compile(r"(?P<head>[^\n]*?)\"\$\(cat <<(?P<quote>['\"])(?P<tag>[A-Za-z_]\w*)(?P=quote)\n"
                          r"(?P<body>(?:[^\n]*\n)*?)(?P=tag)\n\)\"(?P<tail>[^\n]*)")
# A here-document operator with a quoted delimiter, so the shell expands nothing in its body (#824).
HEREDOC_OPERATOR = re.compile(r"<<[ \t]*(?P<quote>['\"])(?P<tag>[A-Za-z_]\w*)(?P=quote)(?=[\s;&|<>]|$)")
# A ${...} expansion with no quote, escape, substitution, nested expansion, or redirect in it.
PLAIN_EXPANSION = re.compile(r"\$\{[^'\"`\\${}()<>\n]*\}")
# The word that stands for a here-document in a call without its bodies, while the hook reads the call.
HEREDOC_WORD = "_heredoc_"
# Only literal commands that cannot run a file written by another command in the call.
HEREDOC_DATA = frozenset({":", "cat", "echo", "grep", "head", "ls", "mkdir", "tail", "tee", "touch", "true", "wc"})
HEREDOC_TEXT = {"issue": frozenset({"comment", "create", "edit"}),
                "pr": frozenset({"comment", "create", "edit", "review"})}
LETTER_ASSIGNMENT = re.compile(r"[A-Za-z]=")
# gh calls that only read, and loop words: beside them, `git merge-base` in a text names no merge (#824).
GH_READS = {"issue": frozenset({"list", "status", "view"}),
            "pr": frozenset({"checks", "diff", "list", "status", "view"})}
FILTERS = frozenset({"cat", "cut", "grep", "head", "jq", "tail", "uniq", "wc"})
LOOP_WORDS = frozenset({"done", "fi", "for"})
QUOTED = re.compile(r"'[^']*'|\"[^\"$`\\]*\"")
PLAIN = re.compile(r"[^;&|()<>`$#\\{}'\"\n]*")
TAIL = re.compile(r"(?:[ \t]*&&[^;&|()<>`$#\\{}'\"\n]+)*[ \t]*")
# A default value or another expansion in ${...} that runs a command, which the shell lexer misses.
EXPANSION_CODE = re.compile(r"\$\{[^}]*(?:\$\(|`)")
MERGE_WORD = re.compile(r"merge|enqueue", re.IGNORECASE)
SHELLS = frozenset({"bash", "dash", "ksh", "sh", "zsh"})
INTERPRETER = re.compile(r"python[\d.]*|node|perl|ruby|php")
CODE_OPTIONS = frozenset({"-c", "-e", "-E", "-m", "-p", "-r", "--eval", "--print"})
# Commands that add words from their input to the command that they run.
APPENDERS = frozenset({"xargs", "parallel"})
APPENDER_VALUES = frozenset({"-a", "-d", "-E", "-I", "-j", "-L", "-n", "-P", "-s"})
CODE_RUNNERS = frozenset({".", "eval", "source"}) | APPENDERS
CONTROL_WORDS = frozenset({"!", "{", "}", "if", "then", "elif", "else", "do", "while", "until", "time"})
# Commands that read their words as data and run no other command, and Git subcommands that do so.
DATA_COMMANDS = frozenset({":", "[", "cat", "cut", "echo", "egrep", "false", "fgrep", "grep", "head", "jq", "ls",
                           "mkdir", "printf", "rg", "tail", "tee", "test", "touch", "true", "uniq", "wc"})
GIT_DATA = frozenset({"add", "branch", "commit", "diff", "log", "ls-files", "merge-base", "notes", "rev-parse", "show",
                      "status", "tag"})
# The merge-base subcommand of a git call in text without quotes: it prints a commit and merges nothing (#824).
GIT_MERGE_BASE = re.compile(r"(?<![\w.-])git(?:[ \t]+(?:--no-pager|-C[ \t]+[^\s;&|()`]+))*[ \t]+(merge-base)"
                            r"(?![\w.-])")
LOOKUPS = frozenset({"type", "whereis", "which"})
# gh pr subcommands that cannot merge a PR.
PR_SAFE = frozenset({"checkout", "checks", "close", "comment", "create", "diff", "edit", "list", "lock", "ready",
                     "reopen", "revert", "review", "status", "unlock", "update-branch", "view"})
# gh commands that cannot merge a PR, and gh commands that can run one, as a workflow or an alias.
# A built-in gh command wins over an alias or an extension of the same name, but only from the gh
# release that adds it, such as gh 2.105.0 for `event`. event_check adds a rule for `event`.
NO_MERGE_TOPS = frozenset({"--help", "--version", "-h", "attestation", "auth", "browse", "cache", "codespace",
                           "completion", "config", "event", "gist", "gpg-key", "help", "issue", "label", "org",
                           "project", "release", "ruleset", "search", "secret", "ssh-key", "status", "variable",
                           "version"})
RUN_TOPS = frozenset({"agent-task", "alias", "copilot", "extension", "preview", "repo", "run", "workflow"})


class Unreadable(Exception):
    """A call that may merge in a form that the hook cannot check."""


def may_name_gh(command: str) -> bool:
    """Return whether a shell command can name gh: as a word after quote removal, or through an expansion."""
    return bool(GH_NAME.search(command.translate(QUOTES))) or "$" in command or "`" in command


def names_merge(text: str) -> bool:
    """Return whether text names a merge, also with percent-encoded letters."""
    for _ in range(3):
        if MERGE_WORD.search(text):
            return True
        decoded = unquote(text)
        if decoded == text:
            return False
        text = decoded
    return bool(MERGE_WORD.search(text))


def command_words(text: str) -> list[str]:
    """Return the words of a piece of a command without quotes, after its control words and assignments."""
    words = text.split()
    while words and (words[0] in CONTROL_WORDS or ASSIGNMENT.match(words[0])):
        words.pop(0)
    return words


def data_command(words: list[str | None]) -> bool:
    """Return whether a command reads its words as data and runs no other command."""
    name = os.path.basename(words[0]) if words and words[0] else None
    if name == "rg":
        return not any(word is None or word.startswith("--pre") for word in words)
    if name == "git":
        rest = list(words[1:])
        while rest[:1] == ["--no-pager"] or rest[:1] == ["-C"] and len(rest) > 1:
            rest = rest[1:] if rest[0] == "--no-pager" else rest[2:]
        return bool(rest) and rest[0] in GIT_DATA
    return name in DATA_COMMANDS or name in LOOKUPS


def safe_gh(words: list[str | None]) -> bool:
    """Return whether gh words are a complete call that cannot merge, also when more words follow."""
    top = words[1] if len(words) > 1 else None
    return top in NO_MERGE_TOPS or top == "pr" and len(words) > 2 and words[2] in PR_SAFE


def safe_command(words: list[str | None]) -> bool:
    """Return whether a command uses its input and its words as data: a data command or a safe gh call."""
    if not words:
        return False
    if os.path.basename(words[0]) == "gh":
        # gh codespace ssh can run its input on the remote host.
        return safe_gh(words) and words[1] != "codespace"
    return data_command(words)


def code_option(name: str, word: str | None) -> bool:
    """Return whether a word is an option that gives a shell or an interpreter its code, such as -c."""
    if word is None:
        return False
    if name in SHELLS:
        return word[:1] == "-" and word[1:2] != "-" and "c" in word[1:]
    return word in CODE_OPTIONS


def stdin_runner(words: list[str | None]) -> bool:
    """Return whether a command is a shell or an interpreter that runs code from its input."""
    name, args = os.path.basename(words[0]), words[1:]
    if name not in SHELLS and not INTERPRETER.fullmatch(name):
        return False
    if "-" in args or name in SHELLS and "-s" in args:
        return True
    return not any(code_option(name, arg) for arg in args) and all(
        arg is not None and arg.startswith("-") for arg in args)


def code_runner(words: list[str | None]) -> bool:
    """Return whether a command is a shell, an interpreter, or a command that runs code, with any words."""
    name = os.path.basename(words[0]) if words and words[0] else ""
    return name in SHELLS or name in CODE_RUNNERS or bool(INTERPRETER.fullmatch(name))


def data_reaches_code(commands: list, piped: bool) -> bool:
    """Return whether the words of a data command can reach code.

    They can reach code through a pipe into a command that is not safe, or
    through a shell or an interpreter of the same call, also as a word of
    another command, such as `env sh`, which can run a file that a data
    command writes.
    """
    return (any(code_runner([word]) for words in commands for word in words)
            or piped and not all(map(safe_command, commands)))


def call_commands(command: str) -> tuple[list[list[str]], list[str]]:
    """Return raw command words and operators, including commands after exec."""
    commands, words, operators = [], [], []
    for kind, value in (shellwords.command_tokens(command) or []) + [("op", None)]:
        if kind == "word":
            words.append(value)
            continue
        # A blank line or a newline just after a pipe separates no commands.
        if value is not None and (value != "\n" or words):
            operators.append(value)
        if words:
            commands.append(words)
        words = []
    return commands, operators


def gh_read(words: list[str]) -> bool:
    return len(words) > 2 and words[2] in GH_READS.get(words[1], ())


def literal_read(words: list[str]) -> bool:
    """Recognize reads by their literal command words, before removing quotes from their arguments."""
    if words[0] == "gh":
        return gh_read(words)
    if words[0] == "printf":
        # printf -v can set a variable that affects the rest of the call.
        fmt = shellwords.word_value(words[1], {}) if len(words) > 1 else None
        return fmt is not None and not fmt.startswith("-v")
    if len(words) == 1 and re.fullmatch(r'[A-Za-z_]\w*=(?:_date_|"_date_")', words[0]):
        return True
    return (words[:2] in (["command", "ls"], ["command", "grep"], ["git", "log"])
            or words[0] in FILTERS or words[0] in {"date", "echo", "ls"})


def read_call(command: str) -> bool:
    """Recognize literal reads when a builtin or command substitution prevents ordinary command parsing."""
    text = command.translate(QUOTES)
    if "_date_" in command or EXPANSION_CODE.search(command) or GH_EVENT.search(text):
        return False
    unwrapped = LOG_ASSIGNMENT.sub(r"\g<start>\g<log>", command)
    calls, _ = call_commands(unwrapped.replace("$(date)", "_date_"))
    # The lexer drops comments and redirects. A gh word there still needs the full check.
    seen = sum(len(GH_NAME.findall(word.translate(QUOTES))) for words in calls for word in words)
    return bool(calls) and seen == len(GH_NAME.findall(text)) and all(map(literal_read, calls))


def risky_prefix(commands: list, operators: list[str], command: str) -> int:
    """Count commands that may feed code. Only downstream commands receive a pipeline's output."""
    count = len(commands)
    # A redirect can give a producer the output as a file. Keep the whole-call check in that case.
    if (not operators or ">" in command.replace("2>&1", "") or len(operators) != count - 1
            or any(op not in ("|", "|&") for op in operators)):
        return count
    for index in reversed(range(1, count)):
        words, _ = commands[index]
        if words[0] not in FILTERS:
            return index
    return 0


def event_check(text: str, risky: bool) -> None:
    """Raise Unreadable when text, a call without quotes, names `gh event` and can use the text that it prints.

    `gh event` prints the text of its --jq or --template option, which can
    hold a merge, and the hook does not read that text. So a call that names
    `gh event` passes only when no pipe, shell, or interpreter of the call
    can run text (data_reaches_code gives risky), and the call has no
    command or process substitution, which can make the text a word of
    another command.
    """
    if GH_EVENT.search(text) and (risky or SUBSTITUTION.search(text)):
        raise Unreadable("the command names `gh event`, and a pipe, a shell, an interpreter, or a substitution of "
                         "the command can use the text that `gh event` prints; run `gh event` in a command without "
                         "them")


def runs_code(words: list[str | None]) -> bool:
    """Return whether a command of a text that the hook cannot read runs code that the hook cannot read.

    It runs code from its input, or code that an expansion gives, as in `sh -c "$(...)"`.
    """
    name = os.path.basename(words[0])
    if name in CODE_RUNNERS or stdin_runner(words):
        return True
    return (name in SHELLS or bool(INTERPRETER.fullmatch(name))) and any(
        code_option(name, word) and "$" in following for word, following in zip(words[1:], words[2:]))


def strip_heredoc(command: str) -> str:
    """Return command without the body of its commit message or PR body in a here-document, when that body is data.

    The call must have the exact form of TEXT_HEREDOC, with a quoted
    delimiter, so the shell expands nothing in the body. The head must be a
    safe command, such as `git commit -m` or `gh pr create --body`, with plain
    words and quoted strings that expand nothing. The tail may only add
    plain commands after `&&`, with no shell or interpreter. In each other
    case, the result is command.
    """
    match = TEXT_HEREDOC.fullmatch(command.rstrip("\n"))
    if match is None or match["tag"] in match["body"].split("\n"):
        return command
    head, tail = match["head"], match["tail"]
    if not PLAIN.fullmatch(QUOTED.sub("_", head)) or not TAIL.fullmatch(tail):
        return command
    tail_words = tail.replace("&&", " ").split()
    if not safe_command(head.translate(QUOTES).split()) or any(code_runner([word]) for word in tail_words):
        return command
    quote, tag = match["quote"], match["tag"]
    return f'{head}"$(cat <<{quote}{tag}{quote}\n{tag}\n)"{tail}'


def heredoc_scan(command: str) -> str | None:
    """Return command with each here-document as the word HEREDOC_WORD and without its body, or None.

    The scan follows quotes and backslashes as the shell does, so a `<<` in a
    quoted word is no here-document. A body starts after the next new line
    outside quotes and ends at the first line that is its delimiter. The
    result is None for a form that the scan does not read: a `#` outside
    quotes, which can start a comment, a delimiter without quotes, `<<-`, a
    body without its end line, a command or process substitution, a
    subshell, a backtick, ANSI-C quoting, `$[`, or a `${...}` that is not a
    plain expansion.
    """
    out, pending, index, length = [], [], 0, len(command)
    while index < length:
        char = command[index]
        if char in "()`#" or command.startswith(("$'", "$[", "$("), index):
            return None
        if command.startswith("${", index):
            expansion = PLAIN_EXPANSION.match(command, index)
            if expansion is None:
                return None
            out.append(expansion.group())
            index = expansion.end()
        elif char == "\\":
            out.append(command[index:index + 2])
            index += 2
        elif char == "'":
            end = command.find("'", index + 1)
            if end < 0:
                return None
            out.append(command[index:end + 1])
            index = end + 1
        elif char == '"':
            end = index + 1
            while end < length and command[end] != '"':
                if command[end] == "`" or command.startswith("$(", end) or (
                        command.startswith("${", end) and not PLAIN_EXPANSION.match(command, end)):
                    return None
                end += 2 if command[end] == "\\" else 1
            if end >= length:
                return None
            out.append(command[index:end + 1])
            index = end + 1
        elif command.startswith("<<<", index):
            out.append("<<<")
            index += 3
        elif command.startswith("<<", index):
            operator = HEREDOC_OPERATOR.match(command, index)
            if operator is None:
                return None
            pending.append(operator["tag"])
            out.append(f" {HEREDOC_WORD} ")
            index = operator.end()
        elif char == "\n" and pending:
            index += 1
            for tag in pending:
                while True:
                    end = command.find("\n", index)
                    line = command[index:] if end < 0 else command[index:end]
                    if end < 0 and line != tag:
                        return None
                    index = length if end < 0 else end + 1
                    if line == tag:
                        break
            pending = []
            out.append("\n")
        else:
            out.append(char)
            index += 1
    return None if pending else "".join(out)


def heredoc_data(words: list[str]) -> bool:
    """Return whether a command can accompany a quoted here-document without running its contents."""
    if words[0] == "gh":
        return gh_read(words) or heredoc_text(words) and any(
            word.partition("=")[0] == "--body-file" for word in words[3:])
    return words[0] in HEREDOC_DATA or words[:2] == ["command", "ls"] or all(LETTER_ASSIGNMENT.match(w) for w in words)


def heredoc_text(words: list[str]) -> bool:
    """Return whether a command is `git commit` or a gh call of HEREDOC_TEXT, which reads a body as text."""
    if words[0] == "gh":
        return len(words) > 2 and words[2] in HEREDOC_TEXT.get(words[1], ())
    return words[:2] == ["git", "commit"]


def strip_data_heredocs(command: str) -> str:
    """Return command without the bodies of its here-documents when they are data, else command (#824).

    A git commit can run a hook that a previous command wrote. Accept it
    only on its own. A bare here-document can run zsh's NULLCMD or READNULLCMD.
    """
    if HEREDOC_WORD in command:
        return command
    marked = heredoc_scan(command)
    if marked is None or marked == command or EXPANSION_CODE.search(marked):
        return command
    calls, _ = call_commands(marked)
    if not calls:
        return command
    calls = [[word.translate(QUOTES) for word in words] for words in calls]
    if not (len(calls) == 1 and heredoc_text(calls[0]) or all(map(heredoc_data, calls))):
        return command
    return marked.replace(f" {HEREDOC_WORD} ", "</dev/null")


def mention_check(top: str | None, sub: str | None, text: str) -> None:
    """Raise Unreadable when `gh <top> <sub>`, in a word that another command gets as code, may merge."""
    if top is None or top in NO_MERGE_TOPS or top == "pr" and (sub is None or sub in PR_SAFE):
        return
    if top == "api" and "@" not in text and "--input" not in text:
        return
    if top in RUN_TOPS and not (top == "extension" and sub == "exec"):
        return
    raise Unreadable(f"the command holds `gh {top}{' ' + sub if sub else ''}`, a form that the hook cannot read")


def unreadable_merge(command: str) -> Unreadable:
    """Name the interpreter to run separately, ignoring commands quoted as data."""
    calls, _ = call_commands(heredoc_scan(command) or command)
    for raw in calls if len(calls) > 1 else []:
        words = [word.translate(QUOTES) for word in raw]
        while words and ASSIGNMENT.match(words[0]):
            words.pop(0)
        if words[:1] == ["env"] or words[:2] == ["uv", "run"]:
            words = words[1:] if words[0] == "env" else words[2:]
            while words and (words[0].startswith("-") or ASSIGNMENT.match(words[0])):
                words.pop(0)
        name = os.path.basename(words[0]) if words else ""
        if INTERPRETER.fullmatch(name):
            return Unreadable(f"the call runs `{name}` and names gh and a merge. "
                              f"If the call does not merge, run the `{name}` command in a separate call")
    return Unreadable("the command names gh and a merge in a form that the hook cannot read")


def word_check(word: str, command: str = "") -> None:
    """Raise Unreadable when a word that a command other than gh gets names gh in a form that may merge."""
    if not GH_NAME.search(word):
        return
    if names_merge(word):
        raise unreadable_merge(command)
    for match in GH_NAME.finditer(word):
        tokens = TOKEN.findall(word[match.end():].split("\n", 1)[0])
        mention_check(tokens[0] if tokens else None, tokens[1] if len(tokens) > 1 else None, word)


def call_span(text: str, start: int) -> list[int]:
    """Return the indexes of the gh call at start up to the end of its command, without its nested groups."""
    indexes, depth = [], 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and char in ";&|\n`":
            break
        elif depth == 0:
            indexes.append(index)
    return indexes


def reads_only(words: list[str]) -> bool:
    """Return whether a command of a text only reads, so that it sends no merge word (#824).

    It is a data command named without a path, a gh call of GH_READS, or a
    loop word.
    """
    if words[0] == "gh":
        return gh_read(words)
    return words[0] in LOOP_WORDS or "/" not in words[0] and data_command(words)


def text_check(command: str) -> None:
    """Raise Unreadable when a command that the hook cannot read as plain words may merge.

    text has no quotes. For each gh word, the hook reads the command that
    holds it. A gh call that cannot merge passes, also when its words name a
    merge. gh in the words of a data command is data. Each other gh word must
    not be an unknown gh command or a `gh pr` call other than a safe one.
    The rest of the text must name no merge, and no command may run code from
    its input or from a word that the hook cannot know. The words of a data
    command are data only when they cannot reach code (data_reaches_code).
    The merge-base subcommand of a git call names no merge when each command
    of the text only reads (reads_only). Then no command can send a merge
    word, also one that the shell builds from merge-base, as with
    `${_%-base}` (#824).
    """
    text = command.translate(QUOTES)
    if not GH_NAME.search(text):
        return
    commands = [words for words in map(command_words, re.split(r"[;&|\n()`]", text)) if words]
    risky = data_reaches_code(commands, "|" in text)
    event_check(text, risky)
    blank = set()
    for match in GH_NAME.finditer(text):
        start = max(text.rfind(char, 0, match.start()) for char in SEPARATORS) + 1
        words = command_words(text[start:match.start()])
        end = min([index for index in (text.find(char, match.end()) for char in SEPARATORS) if index >= 0]
                  or [len(text)])
        if words:
            if not (os.path.basename(words[0]) == "gh" and safe_gh(words) or not risky and data_command(words)):
                tokens = TOKEN.findall(text[match.end():end])
                mention_check(tokens[0] if tokens else None, tokens[1] if len(tokens) > 1 else None,
                              text[match.end():end])
            continue
        call = GH_CALL.match(text, match.start())
        top, sub = (call.group(1), call.group(2)) if call else (None, None)
        if top in NO_MERGE_TOPS or top == "pr" and sub in PR_SAFE:
            blank.update(call_span(text, match.start()))
        elif top == "api":
            if "@" in text[match.end():end] or "--input" in text[match.end():end]:
                raise Unreadable("the command holds a `gh api` call that reads its request from a file")
        elif top == "extension" and sub == "exec":
            raise Unreadable("`gh extension exec` runs an extension, which can merge")
        elif top is not None and top not in RUN_TOPS and not (top == "pr" and sub is None):
            raise Unreadable(f"the command holds `gh {top}{' ' + sub if sub else ''}`, a form that the hook "
                             "cannot read")
    if all(map(reads_only, commands)):
        for found in GIT_MERGE_BASE.finditer(text):
            blank.update(range(found.start(1), found.end(1)))
    if names_merge("".join(" " if index in blank else char for index, char in enumerate(text))):
        raise unreadable_merge(command)
    for words in commands:
        if runs_code(words):
            raise Unreadable(f"`{words[0]}` runs code that the hook cannot read, and the command names gh")
