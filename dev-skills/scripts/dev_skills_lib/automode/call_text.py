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
# The exact forms of a call whose here-document bodies are data (#824). Each command is a command of
# HEREDOC_DATA by its name alone, with no assignment before it, or an assignment of a variable with a one-letter
# name, which no shell or tool reads; or the call is one command of HEREDOC_TEXT, which reads a body as text.
HEREDOC_DATA = frozenset({":", "cat", "echo", "head", "ls", "mkdir", "tail", "tee", "touch", "true", "wc"})
HEREDOC_TEXT = {"issue": frozenset({"comment", "create", "edit"}),
                "pr": frozenset({"comment", "create", "edit", "review"})}
LETTER_ASSIGNMENT = re.compile(r"[A-Za-z]=")
# gh calls that only read, and loop words: beside them, `git merge-base` in a text names no merge (#824).
GH_READS = {"issue": frozenset({"list", "status", "view"}),
            "pr": frozenset({"checks", "diff", "list", "status", "view"})}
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
    return os.path.basename(words[0]) == "gh" and safe_gh(words) or data_command(words)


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


def call_commands(command: str) -> tuple[list[list[str]], bool]:
    """Return the words of each command of a shell call, also after exec, without quotes, and whether it has a pipe."""
    commands, words, piped = [], [], False
    for kind, value in (shellwords.command_tokens(command) or []) + [("op", None)]:
        if kind == "word":
            words.append(value.translate(QUOTES))
            continue
        piped = piped or value in ("|", "|&")
        if words:
            commands.append(command_words(" ".join(words)) or words)
        words = []
    return commands, piped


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
    """Return whether a command of a call with here-documents is a HEREDOC_DATA command or a one-letter assignment."""
    return words[0] in HEREDOC_DATA or all(LETTER_ASSIGNMENT.match(word) for word in words)


def heredoc_text(words: list[str]) -> bool:
    """Return whether a command is `git commit` or a gh call of HEREDOC_TEXT, which reads a body as text."""
    if words[0] == "gh":
        return len(words) > 2 and words[2] in HEREDOC_TEXT.get(words[1], ())
    return words[:2] == ["git", "commit"]


def strip_data_heredocs(command: str) -> str:
    """Return command without the bodies of its here-documents when they are data, else command (#824).

    The body of a here-document with a quoted delimiter is data in a call of
    one of two exact forms. Each command is a HEREDOC_DATA command, by its
    name and with no assignment before it, or an assignment of a one-letter
    variable, as in `P=...; cat > $P/notes.md <<'EOF'`; these commands run
    nothing that a body or a file can hold. Or the call is one `git commit`
    or gh call of HEREDOC_TEXT, which reads the body as the text of a commit,
    an issue, a PR, or a comment. A here-document of a command with no
    command word blocks, as zsh then runs NULLCMD or READNULLCMD. The call
    without its bodies must also parse as plain words and hold no expansion
    that runs a command. In each other case, the hook reads the call with
    its bodies, as text.
    """
    if HEREDOC_WORD in command:
        return command
    marked = heredoc_scan(command)
    if marked is None or marked == command or EXPANSION_CODE.search(marked):
        return command
    tokens = shellwords.command_tokens(marked)
    if tokens is None:
        return command
    calls, words = [], []
    for kind, value in tokens + [("op", None)]:
        if kind == "word":
            words.append(value.translate(QUOTES))
        elif words:
            calls.append(words)
            words = []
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


def word_check(word: str) -> None:
    """Raise Unreadable when a word that a command other than gh gets names gh in a form that may merge."""
    if not GH_NAME.search(word):
        return
    if names_merge(word):
        raise Unreadable("the command names gh and a merge in a form that the hook cannot read")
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
        return len(words) > 2 and words[2] in GH_READS.get(words[1], ())
    return words[0] in LOOP_WORDS or "/" not in words[0] and data_command(words)


def text_check(text: str) -> None:
    """Raise Unreadable when text, a command that the hook cannot read as plain words, may merge.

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
        raise Unreadable("the command names gh and a merge in a form that the hook cannot read")
    for words in commands:
        if runs_code(words):
            raise Unreadable(f"`{words[0]}` runs code that the hook cannot read, and the command names gh")
