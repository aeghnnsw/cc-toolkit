#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///
"""Block dangerous `rm` commands, and commands that print every variable.

This module also owns shell-parsing code that other hooks import. For
example, `pre_git_hook.py` imports `strip_heredoc_bodies` and
`CONTROL_PREFIXES`.
"""

import codecs
import json
import os
import re
import shlex
import sys
from collections import namedtuple
from pathlib import Path

from core_hooks_lib import arithmetic, heredoc_readings
from hook_logs import append_log, host_log_dir
from hook_payload import ANTIGRAVITY, CODEX, block_status, get_shell_command, host_argument


SHELL_PUNCTUATION = ";&|()<>\n`"
COMMAND_BOUNDARY_PUNCTUATION = ";&|()\n`"
# The operators of bash and zsh of more than one punctuation character
# that can be part of a run that joins a separator character and `<` or
# `>`. The shells read a run of punctuation by longest match, so `;<` is `;`
# then `<`, and `&&<<<` is `&&` then `<<<`, but `&>` is one operator (#867).
# zsh reads `>&|`, `&>|`, `>>|`, `>>&`, `>>&|`, and `&>>|` as one
# redirection; bash reads each of them as a syntax error. The list leaves
# out separators such as `;;` and `;&`: the split joins adjacent separator
# pieces into one token.
JOINED_OPERATORS = sorted({
    "&&", "||", "|&", "<<<", "<<", ">>", "<>", "&>", "&>>", ">&", "<&",
    ">|", "<(", ">(", ">&|", "&>|", ">>|", ">>&", ">>&|", "&>>|",
}, key=len, reverse=True)
# Quoted `$` and glob and brace characters stay protected too, so that each
# `ShellWord` can tell whether the shell expands it.
QUOTED_PUNCTUATION = {
    character: chr(0xE000 + index)
    for index, character in enumerate(SHELL_PUNCTUATION + "$*?[{")
}
# zsh reads an unquoted `!` right after an operator that ends in `>` or `>&`,
# but not `<>`, as part of the operator, as in `2>! FILE`; bash 3.2 reads it
# as a word (#926). The tokens hold this mark in place of such a `!`.
ZSH_CLOBBER_MARK = "\ue101"
ZSH_CLOBBER_START_RE = re.compile(r"(?:^|[^<])>&?$")
RESTORED_PUNCTUATION = {protected: character for character, protected in [
    *QUOTED_PUNCTUATION.items(), ("!", ZSH_CLOBBER_MARK)]}
# The forms of a `$` in double quotes that stay one word. Other forms, such
# as `"$@"`, `"${a[@]}"`, and the zsh `"${(f)a}"`, can make several words.
ONE_WORD_EXPANSION_RE = re.compile(
    r"\$\{?[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_\[])|\$[0-9(]"
)
CONTROL_PREFIXES = {
    "!",
    "{",
    "if",
    "then",
    "elif",
    "else",
    "while",
    "until",
    "do",
}
SIMPLE_WRAPPERS = {
    "command": set(),
    "exec": {"-a"},
    "nohup": set(),
    "time": {"-f", "--format", "-o", "--output"},
    "builtin": set(),
    "noglob": set(),  # zsh precommand modifiers
    "nocorrect": set(),
}
SHELL_PROGRAMS = {"bash", "csh", "dash", "fish", "ksh", "sh", "tcsh", "zsh"}
FIND_PROGRAMS = {"bfs", "find", "gfind"}
ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SUDO_VALUE_OPTIONS = {
    "-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt",
    "-C", "--close-from", "-D", "--chdir", "-R", "--chroot",
    "-T", "--command-timeout", "-r", "--role", "-t", "--type",
}
ENV_VALUE_OPTIONS = {
    "-u", "--unset", "-C", "--chdir", "-P",
    "-S", "--split-string",
}
SHELL_VALUE_OPTIONS = {
    "-O", "+O", "-o", "+o", "--init-file", "--rcfile",
}
XARGS_VALUE_OPTIONS = {
    "-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-J",
    "-L", "--max-lines", "-n", "--max-args",
    "-P", "--max-procs", "--process-slot-var", "-R", "-S",
    "-s", "--max-chars",
}
# `parallel` options that take a value, and options that take none. With
# another option, the guard cannot tell where the command of `parallel`
# starts, so it reads each input as a command too (#710).
PARALLEL_VALUE_OPTIONS = {
    "-a", "--arg-file", "-C", "--colsep", "-d", "--delimiter", "--delay",
    "-E", "--env", "--halt", "--halt-on-error", "--header", "-I", "-j",
    "--jobs", "-J", "--profile", "--joblog", "-L", "--max-lines", "--load",
    "--memfree", "-N", "--number-of-args", "-n", "--max-args", "--nice",
    "-P", "--results", "--res", "--retries", "-S", "--sshlogin",
    "--sshloginfile", "--slf", "-s", "--max-chars", "--tagstring",
    "--timeout", "--tmpdir", "--workdir", "--wd", "--er",
    "--extensionreplace", "--bnr", "--basenamereplace", "--dnr",
    "--dirnamereplace", "--bner", "--basenameextensionreplace",
    "--seqreplace", "--slotreplace", "--block", "--block-size",
    "--recstart", "--recend", "--basefile", "--bf", "--return",
    "--transferfile", "--tf", "--termseq", "--limit", "--ssh", "--rpl",
}
PARALLEL_FLAGS = {
    "-0", "--null", "-k", "--keep-order", "-q", "--quote", "-u",
    "--ungroup", "-v", "--verbose", "-t", "--bar", "--progress", "--eta",
    "--lb", "--line-buffer", "--tag", "--dry-run", "--dryrun", "-X", "-m",
    "--xargs", "--pipe", "--pipe-part", "--pipepart", "--group", "--shuf",
    "-r", "--no-run-if-empty", "--will-cite", "--plus", "-i", "--replace",
    "--cleanup", "--resume", "--resume-failed", "--onall", "--nonall",
    "--fg", "--bg", "--files", "--compress", "--round-robin", "--round",
    "--tty", "--no-notice",
}
PROCESS_WRAPPERS = {
    "chroot": (
        {"--groups", "--userspec"},
        1,
    ),
    "ionice": (
        {
            "-c", "--class", "-n", "--classdata", "-p", "--pid",
            "-P", "--pgid", "-u", "--uid",
        },
        0,
    ),
    "nice": (
        {"-n", "--adjustment"},
        0,
    ),
    "parallel": (
        PARALLEL_VALUE_OPTIONS,
        0,
    ),
    "stdbuf": (
        {"-e", "--error", "-i", "--input", "-o", "--output"},
        0,
    ),
    "timeout": (
        {"-k", "--kill-after", "-s", "--signal"},
        1,
    ),
    "watch": (
        {
            "-n", "--interval", "-q", "--equexit",
            "-s", "--shotsdir",
        },
        0,
    ),
    "xargs": (
        XARGS_VALUE_OPTIONS,
        0,
    ),
}
# Short options whose value can only follow them in the same word, such as
# GNU `xargs -i{}`, `-e<eof>`, and `-l<lines>`.
ATTACHED_VALUE_LETTERS = {"parallel": "i", "xargs": "eil"}
MAX_NESTED_SHELL_DEPTH = 8
# The most lines with a `#` and a line continuation in a text, and the most
# characters that their scans read; see `too_many_comment_continuations`.
MAX_COMMENT_CONTINUATIONS = 64
MAX_COMMENT_SCAN = 2 ** 17
MAX_UNREAD_LINES = 16  # see `code_readings`
# `<<WORD`, `<<-WORD`, and the quoted or escaped delimiter forms. The word
# can mix quoted and plain parts, as in `<<'E'OF` (#479). It stops at
# whitespace and at shell punctuation that cannot be part of a delimiter, so a
# following redirection or operator is not consumed.
HEREDOC_OPERATOR_RE = re.compile(
    r"<<-?[ \t]*"
    r"(?P<word>(?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s'\"<>|&;()`\\])+)"
)
# One heredoc operator: `quoted` tells whether its word holds a quote or a
# backslash, as in `<<'EOF'` or `<<\EOF`, so that the shell expands nothing
# in the body. `tabs` tells whether it is `<<-`, which removes the leading
# tabs of each body line.
HeredocOperator = namedtuple("HeredocOperator", "quoted tabs")
# The mark of a heredoc operator that the guard cannot place: (no delimiter
# words, no flag, an empty span). The split of the text stops at its line,
# and the rest of the text stays code (#867).
UNREADABLE_OPERATOR = ((), None, (0, 0))
# `${...}` and `$[...]`: bash and zsh read a `<<` inside them as part of the
# expansion, and a `#` inside them starts no comment (#867).
EXPANSION_OPENERS = ("${", "$[")
# A `<<` that is not part of `<<<`.
HEREDOC_MARK_RE = re.compile(r"(?<!<)<<(?!<)")
# The quotes in which a `"` and a `$` are plain characters. In `$'...'`, a
# backslash escapes the next character, as in `$'it\'s'`.
SINGLE_QUOTES = ("'", "$'")
# `$$` before one of these characters: bash reads the process ID `$$` and
# then the character, and zsh reads `$` and then `$'`, `${`, `$[`, or `$(`,
# so the guard cannot read the text after it (#867).
AMBIGUOUS_AFTER_PID = ("'", "{", "[", "(")
AMBIGUOUS_PID_RE = re.compile(r"\$\$['{\[(]")
HEREDOC_WORD_PART_RE = re.compile(r"'([^']*)'|\"([^\"]*)\"|\\(.)|([^'\"\\]+)")
ANSI_C_STRING_RE = re.compile(r"\$'((?:[^'\\]|\\.)*)'")
# `<<< WORD`: a here string, whose word a shell reads as code (#479).
HERE_STRING_RE = re.compile(
    r"<<<[ \t]*('[^']*'|\"(?:[^\"\\]|\\.)*\"|(?:\\.|[^\s;&|()<>'\"])+)"
)
# Programs that read a heredoc body or a substitution as shell code (#479).
CODE_READERS = SHELL_PROGRAMS | {"eval", "source", "."}
# A data pipeline keeps its heredoc body or here string as data, also when
# another command of the text reads code (#844). Each of its commands is one
# of these programs or a Python form (see `_python_reads_body`). Each reads
# its input or its files and prints; none writes a file or runs its input.
DATA_PIPELINE_PROGRAMS = {"cat", "grep", "head", "tail", "wc"}
# The redirection operators that a plain list of simple commands can hold.
REDIRECTION_OPERATORS = {
    "<", ">", ">>", "<<", "<<<", "<>", ">|", ">&", "<&", "&>", "&>>",
}
ZSH_FD_WORD_RE = re.compile(r"[0-9]+|\{\w+\}")
# Separators of a plain list, without newlines: those in a pipeline, and
# those between pipelines.
PIPE_OPERATORS = {"|", "|&"}
LIST_OPERATORS = {"", ";", "&", "&&", "||"}
# The guard puts one mark word, this character around the item's number, in
# place of the word of each heredoc operator and here string (#844).
ITEM_MARK = "\ue100"
# Text that the tokenizer rejects can still print every variable.
VARIABLE_LISTING_MENTION_RE = re.compile(
    r"(?<![\w./$-])(?:env|printenv)(?![\w./=-])"
    r"|(?:^|[\n;&|(`])[ \t]*(?:export|declare|typeset|set)[ \t]*(?:$|[\n;&|)`])"
)
# Whole-command forms whose quoted heredoc body is data (#445), or a Python
# program (#671). The checks also read such a body as data when safe lines
# follow the form (#731, #878). The first line uses a strict grammar, so the
# shell ends it in top-level state and reads each word as one argument:
# words of plain characters, `'...'` strings, and `"..."`
# strings without expansions other than `$NAME`; redirections with their
# targets; `&&`; `;`; and one heredoc operator. A line outside this grammar
# is not an allowed form.
_HEREDOC_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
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
# A heredoc operator whose body bash and zsh end at the same line as the
# guard (#844): the word is a name, plain, quoted, or escaped.
EXACT_HEREDOC_RE = re.compile(
    rf"<<(?P<tabs>-?)[ \t]*(?:'(?P<single>{_HEREDOC_NAME})'"
    rf"|\"(?P<double>{_HEREDOC_NAME})\"|\\?(?P<plain>{_HEREDOC_NAME}))"
)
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
RM_MENTION_RE = re.compile(r"\brm\b", re.IGNORECASE)
PROTECTED_SYSTEM_PATHS = (
    "/usr", "/var", "/private/var", "/etc", "/bin", "/sbin", "/lib", "/opt",
    "/sys", "/proc", "/dev", "/boot",
)
# Words that stand for a `$(...)` or backtick substitution, and for a
# `<(...)` or `>(...)` process substitution, in the text that the rm and
# hidden command checks split into words (#710). `_nested_commands` reads the
# text inside each substitution.
SUBSTITUTION_WORD = "$_substitution_"
PROCESS_SUBSTITUTION_WORD = "/dev/fd/_substitution_"
# Programs that the guard reads. After a program that is not a known wrapper
# and not in `NO_COMMAND_PROGRAMS`, a word that names one of them starts a
# command that the guard reads too, because the guard cannot tell whether the
# program before it runs it, as `doas rm -rf /` does (#710).
READ_PROGRAMS = (
    {"rm", "eval", "env", "printenv", "sudo", "source"}
    | FIND_PROGRAMS
    | SHELL_PROGRAMS
    | set(SIMPLE_WRAPPERS)
    | set(PROCESS_WRAPPERS)
)
# Programs that run no command from their words, so that `echo rm /var/x`
# stays allowed (#182). `git` is not one: `git bisect run` runs a command.
NO_COMMAND_PROGRAMS = {
    "[", "cat", "echo", "false", "gh", "grep", "head", "ls", "printf",
    "tail", "test", "true", "type", "wc", "which",
}
# A segment with more command starts than this blocks, so that a long
# command cannot run the guard out of time (#710).
MAX_COMMAND_STARTS = 64
HIDDEN_PROGRAM_REASON = (
    "hidden program: the program word holds `$`, a backtick, a glob or "
    "brace pattern, or a word that `xargs`, `find`, or `parallel` replaces, "
    "or `xargs` or `parallel` takes the program from its input, so the guard "
    "cannot read the program"
)
FIND_WORD_REASON = (
    "hidden program: the `find` word `{}` holds `$`, or a glob or brace "
    "pattern that can start with `-`, outside quotes, so the shell can turn "
    "it into `-exec` and a program; quote the word, as in `find \"$DIR\"`"
)
HIDDEN_CODE_REASON = (
    "hidden code: a shell, `source`, `eval`, `trap`, `watch`, or `parallel` "
    "runs code from `$`, a backtick, a glob or brace pattern, a word that "
    "`xargs`, `find`, or `parallel` replaces, a pipe, a process substitution, "
    "or an expanded heredoc or here string, so the guard cannot read the code"
)
UNREADABLE_REASON = (
    "unreadable command: the guard cannot split the command into words, or "
    "the command holds too many nested or chained commands, more than "
    f"{MAX_COMMENT_CONTINUATIONS} continued lines with a `#`, such lines whose "
    f"text up to each of them adds up to more than {MAX_COMMENT_SCAN} "
    "characters, or heredoc lines that the guard cannot read and the lines "
    f"after them: more than {MAX_UNREAD_LINES} in all, or any in nested code"
)
# `{}` and the other words that `find -exec`, `xargs -i`, `parallel`, and
# `fd -x` replace with input text (#710).
PLACEHOLDER_RE = re.compile(r"\{(?:[0-9]*(?:\.|/|//|/\.)?|#|%)\}")
# A glob or a brace expansion in a program word, as in `/bin/r?` or
# `{rm,-rf,/}`, hides the program (#710). An array element assignment, such
# as `a[0]=x`, is not a program word.
PATTERN_WORD_RE = re.compile(r"[*?]|\[[^\]]*\]|\{[^{}]*(?:,|\.\.)[^{}]*\}")
ARRAY_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\[[^\]]*\]\+?=")
# A `|` that is not part of `||`, in the boundary text before a segment.
PIPE_RE = re.compile(r"(?<!\|)\|(?!\|)")
# Variables that name a file of startup code for a shell.
STARTUP_FILE_VARIABLES = {"BASH_ENV", "ENV"}
# Words that start a `parallel` input group.
PARALLEL_INPUT_SEPARATORS = {":::", ":::+", "::::", "::::+"}
# Long options of `xargs` and `parallel` that set a word to replace with
# input text. `--replace` without `=` replaces `{}`.
REPLACE_OPTIONS = {
    "--replace", "--er", "--extensionreplace", "--bnr", "--basenamereplace",
    "--dnr", "--dirnamereplace", "--bner", "--basenameextensionreplace",
    "--seqreplace", "--slotreplace",
}
# The input of the hidden command check (#710): `program_input` tells
# whether the standard input of the command is a program's output, and
# `replaced` holds the patterns of the words that a program replaces with
# input text.
HiddenInput = namedtuple("HiddenInput", "program_input replaced")
# The options of a shell call; see `_shell_call`.
ShellCall = namedtuple(
    "ShellCall", "has_command command operand startup_files reads_stdin hides_code"
)
# The shared temporary directory of the host. An rm of it is blocked even when
# TMPDIR names another folder, such as a sandbox folder below /tmp.
SYSTEM_TEMP_DIRS = ("/tmp", "/private/tmp")


def _shell_tokens(command):
    command = _protect_quoted_punctuation(command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SHELL_PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    return [piece for token in lexer for piece in _split_joined_operators(token)]


def _split_joined_operators(token):
    """Split a punctuation token that joins a separator character and `<`
    or `>` into the operators that the shells read (#867).

    `shlex` joins a run of punctuation into one token, so `;<` would be one
    redirection word that hides the separator and the program after it.
    The split takes the longest operator of `JOINED_OPERATORS`, or one
    character, at each place, and joins adjacent separator pieces, so `;\\n`
    and `((` stay one token. Any other token comes back unchanged.
    """
    if not (
        token
        and all(character in SHELL_PUNCTUATION for character in token)
        and any(character in "<>" for character in token)
        and any(character in COMMAND_BOUNDARY_PUNCTUATION for character in token)
    ):
        return [token]
    pieces = []
    index = 0
    while index < len(token):
        piece = next(
            (
                operator for operator in JOINED_OPERATORS
                if token.startswith(operator, index)
            ),
            token[index],
        )
        if pieces and _is_boundary(piece) and _is_boundary(pieces[-1]):
            pieces[-1] += piece
        else:
            pieces.append(piece)
        index += len(piece)
    return pieces


def _protect_quoted_punctuation(command):
    result = []
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            if index + 1 >= len(command):
                result.append(character)
                break
            escaped = command[index + 1]
            if quote is None and escaped in QUOTED_PUNCTUATION:
                result.append(QUOTED_PUNCTUATION[escaped])
            elif escaped in "$*?[{":
                result.extend((character, QUOTED_PUNCTUATION[escaped]))
            else:
                result.extend((character, escaped))
            index += 2
            continue
        if character in {"'", '"'}:
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
            result.append(character)
            index += 1
            continue
        if quote is not None and character in QUOTED_PUNCTUATION and not (
            character == "$" and quote == '"'
            and not ONE_WORD_EXPANSION_RE.match(command, index)
        ):
            result.append(QUOTED_PUNCTUATION[character])
        elif character == "!" and not quote and ZSH_CLOBBER_START_RE.search("".join(result[-2:])):
            result.append(ZSH_CLOBBER_MARK)
        else:
            result.append(character)
        index += 1
    return "".join(result)


class ShellWord(str):
    """A word of a segment; `expands` is true when it holds `$`, or a glob
    or brace pattern, outside quotes, so the shell can split or match it."""


def _restore_quoted_punctuation(token):
    word = ShellWord("".join(
        RESTORED_PUNCTUATION.get(character, character) for character in token
    ))
    word.expands = "$" in token or PATTERN_WORD_RE.search(token) is not None
    return word


def _is_redirection(token):
    return not token.strip(SHELL_PUNCTUATION) and ("<" in token or ">" in token)


def _is_boundary(token):
    return token and not token.strip(COMMAND_BOUNDARY_PUNCTUATION)


def _without_redirections(segment, zsh=False):
    """Return the words of `segment` without redirections and fd words, as
    bash 3.2 reads them or, with `zsh`, as zsh does: `{NAME}` is an fd word
    (#907), and a lone `ZSH_CLOBBER_MARK` is part of the operator before it."""
    fd_word = ZSH_FD_WORD_RE.fullmatch if zsh else str.isdigit
    result = []
    target = False
    for word, following in zip(segment, segment[1:] + [""]):
        if target:
            target = zsh and word == ZSH_CLOBBER_MARK
        elif _is_redirection(word):
            target = True
        elif not (fd_word(word) and _is_redirection(following)):
            result.append(_restore_quoted_punctuation(word))
    return result


def _redirection_readings(segment):
    """Return the words of `segment` as bash 3.2 reads them and, when they
    differ, as zsh reads them."""
    words = _without_redirections(segment)
    zsh_words = _without_redirections(segment, zsh=True)
    return [words] if zsh_words == words else [words, zsh_words]


def _remove_line_continuations(command):
    """Remove each line continuation of `command`: a backslash before a
    newline that `_joins_next_line` joins."""
    lines = _continued_lines(command)
    joined = lines[0]
    for previous, line in zip(lines, lines[1:]):
        if _joins_next_line(joined, previous):
            joined = joined[:-1] + line
        else:
            joined += "\n" + line
    return joined


class UnreadableCommand(Exception):
    """A text, at any depth, that `main` blocks with UNREADABLE_REASON."""


def too_many_comment_continuations(command):
    """Report whether more than MAX_COMMENT_CONTINUATIONS lines hold a `#` and
    end in a line continuation, or whether the scans for them read more than
    MAX_COMMENT_SCAN characters: each reads the text up to its line's end."""
    ends = [
        match.end() for match in re.finditer(r"^[^\n#]*#.*", command, re.M)
        if _ends_in_backslash(match.group())
    ]
    return len(ends) > MAX_COMMENT_CONTINUATIONS or sum(ends) > MAX_COMMENT_SCAN


def _continued_lines(command):
    """Return the lines of `command`, or raise UnreadableCommand."""
    if too_many_comment_continuations(command):
        raise UnreadableCommand(UNREADABLE_REASON)
    return command.split("\n")


def _ends_in_backslash(line):
    """Report whether `line` ends in an odd number of backslashes."""
    return (len(line) - len(line.rstrip("\\"))) % 2 == 1


def _joins_next_line(code, line):
    """Report whether the backslash at the end of `code` joins the next
    line, as the shell joins it (#867). `code` holds the code lines so far
    with their line continuations removed, and `line` is its last line as
    the text has it.

    The shell joins the lines unless the backslash is in a comment. A
    comment that holds it starts on `line`, because a comment that starts
    on an earlier line ends at the newline of that line, so only a `line`
    with a `#` needs a scan of `code`. In single quotes the shell keeps the
    backslash and the newline. The guard joins them there too, which only
    removes the two characters from a string.
    """
    if not _ends_in_backslash(line):
        return False
    if "#" not in line:
        return True
    return _strip_shell_comments(code).endswith("\\")


def _substitution_parts(command, index, quote):
    """Split a `$(`, `<(`, `>(`, or backtick part that starts at `index`.

    Return (opener, inner text, closer, end index), or None when no such
    part starts there. An unclosed part runs to the end of `command`.
    """
    if command[index] == "`":
        opener, end = "`", _find_backtick_end(command, index + 1)
    elif (
        command.startswith("(", index + 1)
        and (command[index] == "$" or quote is None and command[index] in "<>")
    ):
        opener, end = command[index:index + 2], _find_substitution_end(
            command, index + 2
        )
    else:
        return None
    start = index + len(opener)
    if end is None:
        return opener, command[start:], "", len(command)
    return opener, command[start:end], command[end], end + 1


def _strip_shell_comments(command):
    """Remove the comments of `command`.

    A `#` starts a comment only at the start of a word. A `#` right after a
    `$(...)` or backtick substitution is part of the same word (#479). The
    text of a substitution loses its own comments. A `#` inside `${...}` or
    `$[...]` starts no comment, as in `${x:- #}`, and a backslash escapes a
    `'` in `$'...'` (#867). The text from a `$$` before a character of
    AMBIGUOUS_AFTER_PID keeps its comments, because bash and zsh read it in
    other ways.
    """
    result = []
    quote = None
    can_start_comment = True
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            result.append(character)
            if index + 1 < len(command):
                result.append(command[index + 1])
            can_start_comment = False
            index += 2
            continue
        if quote not in SINGLE_QUOTES and command.startswith("$$", index):
            if command[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                result.append(command[index:])
                break
            result.append("$$")
            can_start_comment = False
            index += 2
            continue
        if quote not in SINGLE_QUOTES and command.startswith(
            EXPANSION_OPENERS, index
        ):
            end = _expansion_end(command, index) or len(command)
            result.append(command[index:end])
            can_start_comment = False
            index = end
            continue
        parts = (
            None if quote in SINGLE_QUOTES
            else _substitution_parts(command, index, quote)
        )
        if parts is not None:
            opener, inner, closer, index = parts
            result.extend((opener, _strip_shell_comments(inner), closer))
            can_start_comment = False
            continue
        if quote is not None:
            result.append(character)
            if character == quote[-1]:
                quote = None
            index += 1
            continue
        if command.startswith("$'", index) or character in {"'", '"'}:
            quote = "$'" if character == "$" else character
            result.append(quote)
            can_start_comment = False
            index += len(quote)
            continue
        if character == "#" and can_start_comment:
            newline = command.find("\n", index + 1)
            if newline < 0:
                break
            result.append("\n")
            can_start_comment = True
            index = newline + 1
            continue
        result.append(character)
        can_start_comment = (
            character.isspace()
            or character in SHELL_PUNCTUATION
        )
        index += 1
    return "".join(result)


def _heredoc_operators(line, state):
    """Return the heredoc operators that one command line opens.

    Each operator is (delimiters, nested, span): the words that can end its
    body, whether it is inside a command substitution, and the start and end
    of the operator and its word in `line` (#844). Operators come in the
    order the shell reads their bodies. Also returns the state at the end of
    the line: the open quotes and substitutions. Pass it with the next line,
    so a quoted string that spans lines cannot be read as a heredoc
    operator, and an operator in `"$(...)"` is found (#479).

    Detection stays conservative, because a delimiter found where the shell
    reads none would drop the following commands from inspection. `<<` is not
    a heredoc operator in a here string (`<<<`), in a comment, in arithmetic
    (`$((1 << 3))`), or where the delimiter it would name closes one.

    The guard cannot always tell where the shell reads a body (#867). Then
    the line gets an UNREADABLE_OPERATOR: for a `<<` inside `${...}` or
    `$[...]`, for such an expansion that is still open at the end of the
    line, for a `((` that `arithmetic.read_double_paren` cannot read or that
    stays open (with an "open" state), for an operator word that the shell
    reads past the end that the guard finds (see `_whole_heredoc_word`), for
    a `$$` before a character of AMBIGUOUS_AFTER_PID, and when the open
    quotes and substitutions at the end of the line differ from those at
    the last operator. A quote or a substitution that opens after the
    operator and is still open delays the bodies until it closes, and one
    that closes after the operator leaves the shells free to differ.
    """
    stack = list(state or ())
    operators = []
    operator_stack = None
    closed_word_at = None
    index = 0
    while index < len(line):
        character = line[index]
        top = stack[-1] if stack else None
        if top in SINGLE_QUOTES:
            if character == "\\" and top == "$'":
                index += 2
                continue
            if character == "'":
                stack.pop()
                closed_word_at = index
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if top == '"' and character not in '"`$':
            index += 1
            continue
        if character == '"':
            if top == '"':
                stack.pop()
                closed_word_at = index
            else:
                stack.append('"')
            index += 1
            continue
        if line.startswith("$$", index):
            if line[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            index += 2
            continue
        if line.startswith(EXPANSION_OPENERS, index):
            end = _readable_expansion_end(line, index)
            if end is None:
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            index = end
            continue
        if line.startswith("((", index) or line.startswith("$((", index):
            start = index + (character == "$")
            kind, end = arithmetic.read_double_paren(line, start)
            if kind in ("open", None):
                state = (*stack, kind) if kind else tuple(stack) or None
                return operators + [UNREADABLE_OPERATOR], state
            if kind == "arithmetic":
                closed_word_at, index = end - 1, end
                continue
            stack.append("$(" if character == "$" else "(")  # two subshells
            index = start + 1
            continue
        if line.startswith("$(", index):
            stack.append("$(")
            index += 2
            continue
        if character == "`":
            if top == "`":
                stack.pop()
                closed_word_at = index
            else:
                stack.append("`")
            index += 1
            continue
        if top == '"':
            index += 1
            continue
        if line.startswith("$'", index):
            stack.append("$'")
            index += 2
            continue
        if character in "<>" and line.startswith("(", index + 1):
            # A process substitution reads its text as a command, as `$(` does.
            stack.append("$(")
            index += 2
            continue
        if character == "'":
            stack.append("'")
        elif character == "(":
            stack.append("(")
        elif character == ")" and top in ("(", "$("):
            stack.pop()
            if top == "$(":
                closed_word_at = index
        elif (
            character == "#"
            and top != "`"
            and closed_word_at != index - 1
            and _can_start_comment(line, index)
        ):
            break
        elif line.startswith("<<<", index):
            index += 3
            continue
        elif line.startswith("<<", index):
            match = HEREDOC_OPERATOR_RE.match(line, index)
            if match is None or line[match.end():match.end() + 1] in (")", "]"):
                index += 2
                continue
            if not _whole_heredoc_word(line, match):
                return operators + [UNREADABLE_OPERATOR], tuple(stack) or None
            nested = any(item in ("$(", "`") for item in stack)
            operators.append(
                (_heredoc_delimiter_words(match), nested, match.span())
            )
            operator_stack = tuple(stack)
            index = match.end()
            continue
        index += 1
    if operators and tuple(stack) != operator_stack:
        operators.append(UNREADABLE_OPERATOR)
    return operators, tuple(stack) or None


def _expansion_end(text, index):
    """Return the index after the `${...}` or `$[...]` that starts at
    `text[index]`, or None when it does not close in `text` (#867).

    Bash ends `${` at the first `}` outside a nested expansion, and zsh at
    the `}` that matches it when the braces inside are counted. The end here
    is the one of zsh, the later one. Both shells count the brackets of
    `$[...]`. Quotes and command substitutions inside are skipped. A `$$`
    before a character of AMBIGUOUS_AFTER_PID also gives None.
    """
    stack = []
    while index < len(text):
        character = text[index]
        top = stack[-1] if stack else None
        if top in SINGLE_QUOTES:
            if character == "\\" and top == "$'":
                index += 1
            elif character == "'":
                stack.pop()
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if character == '"':
            if top == '"':
                stack.pop()
            else:
                stack.append('"')
            index += 1
            continue
        if text.startswith("$$", index):
            if text[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return None
            index += 2
            continue
        if text.startswith(EXPANSION_OPENERS, index):
            stack.append("}" if text[index + 1] == "{" else "]")
            index += 2
            continue
        parts = _substitution_parts(text, index, '"' if top == '"' else None)
        if parts is not None:
            if not parts[2]:
                return None
            index = parts[3]
            continue
        if top == '"':
            index += 1
            continue
        if text.startswith("$'", index):
            stack.append("$'")
            index += 2
            continue
        if character == "'":
            stack.append("'")
        elif character == top:
            stack.pop()
            if not stack:
                return index + 1
        elif character == {"}": "{", "]": "["}.get(top):
            stack.append(top)
        index += 1
    return None


def _readable_expansion_end(line, index):
    """Return the index after the `${...}` or `$[...]` that starts at
    `line[index]`, or None when the guard cannot read it: it does not close
    in `line`, or it holds a `<<`, which bash and zsh read in other ways
    (#867)."""
    end = _expansion_end(line, index)
    if end is None or HEREDOC_MARK_RE.search(line, index, end):
        return None
    return end


def _whole_heredoc_word(line, match):
    """Report whether the HEREDOC_OPERATOR_RE `match` holds the whole word
    of the operator, as the shell reads it (#867).

    The word of the pattern stops at a `(`, a backtick, a quote that does
    not close, or a `\\r`, and it stops at a blank inside `${...}`. The word
    of the shell goes on there, as in `<<$(echo A)` or `<<${x:-A B}`, so its
    body ends at another line than the guard would find.
    """
    following = line[match.end():match.end() + 1]
    if following not in ("", " ", "\t") and following not in "<>|&;":
        return False
    word = match.group("word")
    return all(
        _expansion_end(word, index) is not None
        for index in range(len(word))
        if word.startswith(EXPANSION_OPENERS, index)
    )


def _opens_unclosed_part(line, index, quote):
    """Report whether a `$(`, `$((`, `<(`, `>(`, zsh `=(`, or backtick part
    starts at `line[index]` and does not close in `line` (#867)."""
    if quote is None and line.startswith("=(", index):
        return _find_substitution_end(line, index + 2) is None
    parts = _substitution_parts(line, index, quote)
    return parts is not None and not parts[2]


def _heredoc_delimiter_candidates(line, quote):
    """Return the delimiter words of each heredoc that one command line
    opens, in the order the shell reads their bodies.

    Each item is (words, operator, span): the words that can end one body
    (see `_heredoc_delimiter_words`), a HeredocOperator, and the start and
    end of the operator and its word in `line` (#844). Also returns the
    quote state at the end of the line, so a quoted string that spans lines
    cannot be read as a heredoc operator. It works as `_heredoc_operators`,
    but a `<<` in double quotes is no operator here, and at the end of the
    line only a quote or a substitution that opens after an operator and
    stays open gives an UNREADABLE_OPERATOR.
    """
    delimiters = []
    index = 0
    while index < len(line):
        character = line[index]
        if quote in SINGLE_QUOTES:
            if character == "\\" and quote == "$'":
                index += 2
                continue
            if character == "'":
                quote = None
            index += 1
            continue
        if character == "\\":
            index += 2
            continue
        if character == '"':
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if line.startswith("$$", index):
            if line[index + 2:index + 3] in AMBIGUOUS_AFTER_PID:
                return delimiters + [UNREADABLE_OPERATOR], quote
            index += 2
            continue
        if line.startswith(EXPANSION_OPENERS, index):
            end = _readable_expansion_end(line, index)
            if end is None:
                return delimiters + [UNREADABLE_OPERATOR], quote
            index = end
            continue
        if delimiters and _opens_unclosed_part(line, index, quote):
            return delimiters + [UNREADABLE_OPERATOR], quote
        if quote is not None:
            index += 1
            continue
        if line.startswith("$'", index):
            quote = "$'"
            index += 2
            continue
        if character == "'":
            quote = "'"
            index += 1
            continue
        if character == "#" and _can_start_comment(line, index):
            break
        if line.startswith("((", index):
            kind, end = arithmetic.read_double_paren(line, index)
            if kind in ("open", None):
                return delimiters + [UNREADABLE_OPERATOR], kind or quote
            index = end if kind == "arithmetic" else index + 2
            continue
        if line.startswith("<<<", index):
            index += 3
            continue
        if line.startswith("<<", index):
            match = HEREDOC_OPERATOR_RE.match(line, index)
            if match is None or line[match.end():match.end() + 1] in (")", "]"):
                index += 2
                continue
            if not _whole_heredoc_word(line, match):
                return delimiters + [UNREADABLE_OPERATOR], quote
            delimiters.append((
                _heredoc_delimiter_words(match),
                _heredoc_operator(match.group()),
                match.span(),
            ))
            index = match.end()
            continue
        index += 1
    if delimiters and quote is not None:
        delimiters.append(UNREADABLE_OPERATOR)
    return delimiters, quote


def _can_start_comment(line, index):
    if index == 0:
        return True
    previous = line[index - 1]
    return previous.isspace() or previous in SHELL_PUNCTUATION


def _heredoc_delimiter_words(match):
    """Return the words that can end the body of a heredoc operator.

    The first word is the operator's word after quote removal, as in
    `<<'E'OF`, which ends at `EOF`. Bash 3.2 and zsh 5.9 end `<<$'EOF'` at
    `EOF` too. The other candidates are the word with that `$` kept, and the
    word with the escapes of each `$'...'` part decoded, so the body ends at
    the earliest of these lines.
    """
    word = match.group("word")
    candidates = [re.sub(r"\$(?=['\"])", "", word), word]
    try:
        candidates.append(ANSI_C_STRING_RE.sub(
            lambda part: codecs.decode(part.group(1), "unicode_escape"), word
        ))
    except UnicodeDecodeError:
        pass
    words = []
    for candidate in candidates:
        unquoted = _unquoted_heredoc_word(candidate)
        if unquoted not in words:
            words.append(unquoted)
    return words


def _unquoted_heredoc_word(word):
    # Only one group of each match takes part; the others are empty.
    return "".join(
        "".join(parts) for parts in HEREDOC_WORD_PART_RE.findall(word)
    )


def _heredoc_operator(text):
    """Return the HeredocOperator of an operator and its word, such as
    `<<-'EOF'`."""
    word = HEREDOC_OPERATOR_RE.match(text).group("word")
    return HeredocOperator(
        quoted=any(mark in word for mark in "'\"\\"),
        tabs=text.startswith("<<-"),
    )


def _heredoc_body_end(lines, start, words, operator):
    """Return the index of the line that ends the body that starts at
    `lines[start]`, as bash and zsh read it, or None (#867).

    `operator` is a HeredocOperator. The line must be the delimiter exactly,
    after the leading tabs for `<<-`. When the word has no quote or
    backslash, a line that ends in an odd number of backslashes joins the
    next line, and the joined line must be the delimiter. Bash removes the
    leading tabs of the joined line, and zsh those of its first line only.
    When the shells or the candidate words of `words` end the body at
    different lines, as for `<<$'A'`, the result is None.
    """
    ends = {
        _body_end_line(lines, start, word, operator, first_line_tabs)
        for word in words
        for first_line_tabs in (False, True)
    }
    return ends.pop() if len(ends) == 1 else None


def _body_end_line(lines, start, word, operator, first_line_tabs):
    """Return the index of the first line from `lines[start]` that is
    `word`, as `_heredoc_body_end` describes, or None. For `<<-`, remove
    the leading tabs of the first line of each joined line when
    `first_line_tabs` is true (zsh), else of the joined line (bash)."""
    line = ""
    first = True
    for index in range(start, len(lines)):
        part = lines[index]
        if operator.tabs and first_line_tabs and first:
            part = part.lstrip("\t")
        line += part
        first = False
        if not operator.quoted and (len(line) - len(line.rstrip("\\"))) % 2:
            line = line[:-1]
            continue
        if operator.tabs and not first_line_tabs:
            line = line.lstrip("\t")
        if line == word:
            return index
        line = ""
        first = True
    return None


def _read_heredoc_lines(command, scan, body_end, starts=None):
    """Split `command` into its command lines and heredoc bodies.

    `scan(line, state)` returns the operators of one command line, each as
    (words that can end its body, a flag, its span in the line), and the
    state for the next line. It runs for each command line, in order.
    A line that ends in a line continuation outside a comment is joined
    with the next line first, as the shell joins them (#867). A line on
    which a `((` stays open (an "open" state) is joined with a newline, as
    the shell reads the bodies after the line where the `((` closes.
    `body_end(lines, start, words, flag)` returns the index of the line that
    ends the body that starts at `lines[start]`, or None when it never ends.
    Return (code, bodies, unread), with each body as (text, flag, span):
    `span` is the start and end of the operator and its word in `code`, or
    None when the operator line was joined from several lines. A `starts`
    list gets the index of each code line where the scan state holds no
    open quote or substitution, only subshells: there a command line starts.

    The split fails closed (#867). When the guard cannot place the bodies
    of a line (an UNREADABLE_OPERATOR, and then `unread` is the rest, else
    None), or a body never ends, the rest of `command` stays code, and no
    later operator opens a body that could hide a command line.
    """
    lines = _continued_lines(command)
    kept = []
    bodies = []
    state = None
    # The code lines so far with their line continuations removed, and the
    # place in the result where the next code line starts.
    code = None
    offset = 0
    index = 0
    while index < len(lines):
        if starts is not None and set(state or ()) <= {"("}:
            starts.append(index)
        line = lines[index]
        line_offset = offset
        code = line if code is None else code + "\n" + line
        kept.append(line)
        offset += len(line) + 1
        index += 1
        joined = False
        while True:
            if index < len(lines) and _joins_next_line(code, lines[index - 1]):
                line, code, cut = line[:-1], code[:-1], ""
            else:
                operators, next_state = scan(line, state)
                if index == len(lines) or "open" not in (next_state or ()):
                    break
                cut = "\n"
            line, code = line + cut + lines[index], code + cut + lines[index]
            kept.append(lines[index])
            offset += len(lines[index]) + 1
            index += 1
            joined = True
        state = next_state
        if any(not words for words, _, _ in operators):
            return "\n".join(kept + lines[index:]), bodies, "\n".join(lines[index:])
        for words, flag, (start, stop) in operators:
            end = body_end(lines, index, words, flag)
            if end is None:
                return "\n".join(kept + lines[index:]), bodies, None
            span = None if joined else (
                line_offset + start, line_offset + stop
            )
            bodies.append(("\n".join(lines[index:end]), flag, span))
            index = end + 1
    return "\n".join(kept), bodies, None


def strip_heredoc_bodies(command):
    """Remove heredoc bodies so their text is never parsed as shell code.

    A body is data, but the shell expands `$(...)` in an unquoted body, and
    a shell can read a body as code, so the checks also read the bodies
    (#479). A body ends only where bash and zsh end it, so that no body line
    can become an operator line whose body hides a command line.
    """
    return split_heredoc_bodies(command)[0]


def split_heredoc_bodies(command, body_end=None):
    """Split `command` into its command lines and its heredoc bodies.

    Return (code, bodies, unread), as `_read_heredoc_lines` does, with each
    body as (text, HeredocOperator). `body_end` replaces `_heredoc_body_end`.
    """
    code, bodies, unread = _read_heredoc_lines(
        command, _heredoc_delimiter_candidates, body_end or _heredoc_body_end
    )
    return code, [(text, operator) for text, operator, _ in bodies], unread


def code_readings(command):
    """Return the texts that the checks read for `command`, or None; see
    `heredoc_readings.code_readings`. More than MAX_UNREAD_LINES texts after
    `command` give None, so the time stays linear."""
    return heredoc_readings.code_readings(
        command,
        lambda text: split_heredoc_bodies(text)[2],
        lambda text, starts: _placed_heredoc_bodies(
            text, _heredoc_operators, starts=starts
        )[2],
        MAX_UNREAD_LINES,
    )


def _placed_heredoc_bodies(command, scan, body_end=_heredoc_body_end, starts=None):
    """Split `command` as `_read_heredoc_lines` does with `scan`, `body_end`,
    and `starts`, and give each body the place of its operator (#844).

    Return (code, bodies, unread), with each body as (text, flag, span):
    `span` is the start and end of its operator and word in `code`, or None
    when bash and zsh can end the body at another line than the guard (see
    `_ends_body_exactly`) or when the operator line was joined.
    """

    def placed_scan(line, state):
        operators, state = scan(line, state)
        return [
            (words, [flag, line[start:end], True], (start, end))
            for words, flag, (start, end) in operators
        ], state

    def placed_end(lines, start, words, placed):
        operator = placed[1]
        end = body_end(lines, start, words, _heredoc_operator(operator))
        if end is not None and not _ends_body_exactly(
            operator, lines[start:end + 1]
        ):
            placed[2] = False
        return end

    code, bodies, rest = _read_heredoc_lines(command, placed_scan, placed_end, starts)
    return code, [
        (text, flag, span if exact else None)
        for text, (flag, _, exact), span in bodies
    ], rest


def _ends_body_exactly(operator, lines):
    """Report whether bash and zsh end the body of `operator` at the last
    of `lines`, as the guard does (#844).

    The operator word is a name, plain, quoted, or escaped; the last line
    is that name, after the leading tabs that `<<-` removes. A plain word
    lets the shell join a body line that ends in a backslash to the next
    line, so no body line ends in one.
    """
    match = EXACT_HEREDOC_RE.fullmatch(operator)
    if match is None:
        return False
    name = match.group("single") or match.group("double") or match.group("plain")
    last = lines[-1].lstrip("\t") if match.group("tabs") else lines[-1]
    return last == name and not (
        match.group("plain")
        and "\\" not in operator
        and any(line.endswith("\\") for line in lines[:-1])
    )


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


def _mentions_removal(command):
    """Report whether text that failed tokenization can still invoke `rm`.

    Quote characters and escaping backslashes are removed first, so a
    quote- or backslash-obfuscated invocation (`r''m`, `r\\m`) still counts.
    The check is deliberately broad: it runs only for text the tokenizer
    rejected, where a false match blocks one command but a missed invocation
    removes files.
    """
    collapsed = _remove_line_continuations(command)
    collapsed = re.sub(r"[\\'\"]", "", collapsed)
    return bool(RM_MENTION_RE.search(collapsed))


def _bounded_segments(tokens):
    """Yield each raw segment and the boundary token after it, or None."""
    segment = []
    for token in tokens:
        if _is_boundary(token):
            if segment:
                yield segment, token
                segment = []
        else:
            segment.append(token)
    if segment:
        yield segment, None


def _command_segments(tokens):
    for segment, _ in _bounded_segments(tokens):
        yield from _redirection_readings(segment)


def _without_substitutions(command):
    """Return `command` with each substitution replaced by one word (#710).

    A `$(...)` or backtick substitution becomes `SUBSTITUTION_WORD`, which
    holds `$`, so a program word or code that the shell takes from a
    program's output stays a word that the guard cannot read. A `<(...)` or
    `>(...)` process substitution becomes `PROCESS_SUBSTITUTION_WORD`, a file
    path, and a `<` redirection from it becomes an operand. A substitution in
    single quotes, or one that is not closed, stays text.
    """
    result = []
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            result.append(command[index:index + 2])
            index += 2
            continue
        parts = None if quote == "'" else _substitution_parts(command, index, quote)
        if parts is not None and not parts[2]:
            result.append(command[index:])
            break
        if parts is not None:
            opener, _, _, index = parts
            if opener == "<(":
                # `bash < <(cmd)` reads the output as `bash <(cmd)` does.
                _drop_input_redirection(result)
            result.append(
                SUBSTITUTION_WORD if opener in ("$(", "`")
                else PROCESS_SUBSTITUTION_WORD
            )
            continue
        if character in {"'", '"'}:
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
        result.append(character)
        index += 1
    return "".join(result)

def _drop_input_redirection(parts):
    """Change a `<` at the end of `parts`, before spaces or tabs, to a
    space, unless it ends `<<`. Each item of `parts` holds one character,
    one escape, or one substitution word, so the scan reads only the end."""
    index = len(parts) - 1
    while index >= 0 and parts[index] in (" ", "\t"):
        index -= 1
    if index >= 0 and parts[index] == "<" and (index == 0 or parts[index - 1] != "<"):
        parts[index] = " "


def _holds_expansion(text, replaced=()):
    """Report whether `text` holds a `$`, a backtick, or a match of a
    pattern of `replaced`, which become text that the guard cannot read
    (#710).

    Tokens lose their quotes, so a `$` in single quotes counts too: the
    check fails closed.
    """
    return "$" in text or "`" in text or any(
        pattern.search(text) for pattern in replaced
    )


def _hides_program(segment, replaced):
    """Report whether the program word of `segment` names a program that
    the guard cannot read, as in `$RM -rf /`, `"$(which rm)" -rf /`,
    `{} -rf /`, `/bin/r? -rf /`, or `{rm,-rf,/}` (#710)."""
    index = _command_index(segment)
    if index >= len(segment):
        return False
    word = segment[index]
    return _holds_expansion(word, replaced) or (
        PATTERN_WORD_RE.search(word) is not None
        and ARRAY_ASSIGNMENT_RE.match(word) is None
    )


def _expands(word):
    """Report whether the shell can split or match `word`. A word that is not
    a `ShellWord`, as of an `env -S` string, counts by its text."""
    expands = getattr(word, "expands", None)
    if expands is None:
        return "$" in word or PATTERN_WORD_RE.search(word) is not None
    return expands


def _find_action_word(segment):
    """Return the first word after the `find` of `segment` that can become
    `-exec` and a program, or None: it holds `$` outside quotes, or a glob
    or brace pattern that can start with `-`."""
    index = _command_index(segment)
    if index >= len(segment) or _program_name(segment[index]) not in FIND_PROGRAMS:
        return None
    for word in segment[index + 1:]:
        if _expands(word) and ("$" in word or word[:1] in "-*?[{"):
            return word
    return None


def _takes_program_from_input(segment):
    """Report whether `xargs` or `parallel` in `segment` takes the program
    word from its input, as in `xargs sudo` or `parallel nice ::: rm`: a
    wrapper comes after it, with no program word after that wrapper (#710).
    """
    words = _before_parallel_inputs(segment)
    positions, index = _command_analysis(words)
    return index >= len(words) and any(
        _program_name(words[position]) in ("xargs", "parallel")
        for position in positions[:-1]
    )


def _before_parallel_inputs(segment):
    """Return the words of `segment` before its first `parallel` input
    group, such as `::: a b`."""
    for index, word in enumerate(segment):
        if word in PARALLEL_INPUT_SEPARATORS:
            return segment[:index]
    return segment


def _replace_patterns(segment):
    """Return patterns of the words that `xargs` or `parallel` in `segment`
    replace with input text, other than those of PLACEHOLDER_RE: the word
    of `-I`, `-J`, `-i<word>`, or a REPLACE_OPTIONS option, also in a bundle
    such as `-0I{}` (#710)."""
    words = set()
    positions, index = _command_analysis(segment)
    for number, position in enumerate(positions):
        if _program_name(segment[position]) not in ("xargs", "parallel"):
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


def _shell_call(program, arguments):
    """Read the options of `<program> <arguments>` for a shell of
    SHELL_PROGRAMS, and return a ShellCall (#710).

    Options end at `--`, at `-`, or at the first other word. A `-c` can
    come anywhere in them, and the first word after them is then the
    command string, as in `bash -c -x CMD`; else it is the script operand.
    Each `o` or `O` of a short option, as in `-o errexit` or `-eo errexit`,
    takes the next word, and so does a fish `C`. `--init-file` and
    `--rcfile` name a startup file, and a fish `--init-command` takes a
    value. `-s` reads the commands from standard input. `hides_code` is true
    when an option, its value, the command string, or an operand that starts
    with `$`, `*`, `?`, `[`, or `{` holds a `$`, glob, or brace pattern
    outside quotes: the shell can expand it to `-c` and code (#927).
    """
    value_letters = "oOC" if program == "fish" else "oO"
    has_command = reads_stdin = may_be_option = False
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
            may_be_option = argument[:1] in "$*?[{"
            index -= 1
            break
        letters = argument[1:]
        has_command = has_command or "c" in letters
        reads_stdin = reads_stdin or "s" in letters
        index += sum(letter in value_letters for letter in letters)
    word = arguments[index] if index < len(arguments) else None
    end = index + 1 if has_command or may_be_option else index
    hides_code = any(_expands(argument) for argument in arguments[:end])
    if has_command:
        return ShellCall(True, word, None, startup_files, reads_stdin, hides_code)
    return ShellCall(False, None, word, startup_files, reads_stdin, hides_code)


def _reads_input_path(word):
    """Report whether the file `word` can be the standard input, a pipe, or
    a process substitution: `-`, a path under /dev or /proc, a path with a
    `..` part, or a word that the guard cannot read (#710)."""
    if (
        word == "-"
        or _holds_expansion(word)
        or PATTERN_WORD_RE.search(word)
        or ".." in word.split("/")
    ):
        return True
    path = os.path.normpath("/" + word.lstrip("/"))
    return word.startswith("/") and path.startswith(("/dev/", "/proc/"))


def _reads_input_code(segment):
    """Report whether the command that starts `segment` can read code from
    its standard input (#710).

    This is a shell with no `-c` string and no script operand, or with
    `-s`; a shell, `source`, or `.` whose script, `--init-file`,
    `--rcfile`, `BASH_ENV`, or `ENV` file can be its input (see
    `_reads_input_path`); `sudo` with `-s` or `-i` and no command; and
    `parallel` that reads its commands from standard input. A named file
    stays out of scope, as for `./script.sh`.
    """
    positions, index = _command_analysis(segment)
    for position in positions:
        program = _program_name(segment[position])
        if program == "parallel" and _parallel_reads_commands(segment, position):
            return True
        if (
            program == "sudo"
            and index >= len(segment)
            and _sudo_runs_shell(segment[position + 1:])
        ):
            return True
    if index >= len(segment):
        return False
    program = _program_name(segment[index])
    arguments = segment[index + 1:]
    if program in ("source", "."):
        operands = arguments[1:] if arguments[:1] == ["--"] else arguments
        return bool(operands) and _reads_input_path(operands[0])
    if program not in SHELL_PROGRAMS:
        return False
    call = _shell_call(program, arguments)
    startup_files = call.startup_files + [
        word.split("=", 1)[1] for word in segment[:index]
        if "=" in word and word.split("=", 1)[0] in STARTUP_FILE_VARIABLES
    ]
    if any(_reads_input_path(path) for path in startup_files):
        return True
    return not call.has_command and (
        call.reads_stdin
        or call.operand is None
        or _reads_input_path(call.operand)
    )


def _sudo_runs_shell(arguments):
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


def _parallel_reads_commands(segment, position):
    """Report whether `parallel` at `position` of `segment` can read its
    commands from standard input: it has no input group and no `-a` file,
    and no command or an option that the guard does not know (#710)."""
    command_index = _next_wrapped_command_index(segment, position)
    options = segment[position + 1:command_index]
    arguments = segment[command_index:]
    if any(word in PARALLEL_INPUT_SEPARATORS for word in arguments) or any(
        option.startswith(("-a", "--arg-file")) for option in options
    ):
        return False
    return not arguments or _has_unknown_parallel_option(options)


def _has_unknown_parallel_option(options):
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


def _parallel_hides_commands(segment):
    """Report whether `parallel` in `segment` builds each command from more
    than one input group, as in `parallel ::: sh ::: -c ::: CMD`, so that
    the guard cannot read the commands (#710)."""
    positions, _ = _command_analysis(segment)
    for position in positions:
        if _program_name(segment[position]) != "parallel":
            continue
        command_index = _next_wrapped_command_index(segment, position)
        arguments = segment[command_index:]
        groups = sum(word in PARALLEL_INPUT_SEPARATORS for word in arguments)
        if groups > 1 and (
            arguments[0] in PARALLEL_INPUT_SEPARATORS
            or _has_unknown_parallel_option(segment[position + 1:command_index])
        ):
            return True
    return False


def _lacks_command_string(segment):
    """Report whether `segment` runs a shell with `-c` and no code string,
    so that the code comes from words that `xargs` adds (#710)."""
    index = _command_index(segment)
    if index >= len(segment):
        return False
    program = _program_name(segment[index])
    return (
        program in SHELL_PROGRAMS
        and _shell_call(program, segment[index + 1:]).has_command
        and next(_shell_code_strings(segment), None) is None
    )


def _writes_program_output(segment, input_is_program):
    """Report whether `segment` can write a program's output to a pipe.

    `cat` writes the text of its files, or of its input: a heredoc, a here
    string, or a file, which the guard reads or treats as a named file. Its
    output is a program's output when it reads a process substitution, or
    when its input is a program's output and it reads that input, with no
    operand or with an operand such as `-` or `/dev/stdin` (see
    `_reads_input_path`). Each other program writes a program's output
    (#710).
    """
    index = _command_index(segment)
    if index >= len(segment) or _program_name(segment[index]) != "cat":
        return True
    operands = [
        word for word in segment[index + 1:]
        if word == "-" or not word.startswith("-")
    ]
    if any(PROCESS_SUBSTITUTION_WORD in word for word in operands):
        return True
    return input_is_program and (
        not operands or any(_reads_input_path(word) for word in operands)
    )


def _segments_with_boundaries(tokens):
    """Yield the `_redirection_readings` of each command segment with the
    list of boundary tokens before it, such as `["|"]`, `[")", "|"]`, or
    `["(("]`. A boundary token loses its newlines, and a token of only
    newlines is left out, so that a `|` at the end of a line reads as `|`."""
    before = []
    segment = []
    for token in tokens:
        if _is_boundary(token):
            if segment:
                yield _redirection_readings(segment), before
                segment = []
                before = []
            token = token.replace("\n", "")
            if token:
                before.append(token)
        else:
            segment.append(token)
    if segment:
        yield _redirection_readings(segment), before


def _segment_inputs(segments, program_input):
    """Yield (readings, boundary tokens before it, input_is_program) for
    each item of `segments` (#710).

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


def _program_name(token):
    """Return the program name of a program word: its last path part, in
    lower case. zsh expands `=NAME` to the path of the program NAME, so a
    leading `=` is dropped, as in `=bash` (#867)."""
    if token.startswith("="):
        token = token[1:]
    return token.rsplit("/", 1)[-1].lower()


def _skip_wrapper_options(tokens, index, value_options, attached_letters=""):
    """Return the index of the first word after the options of a wrapper.

    A short option of `attached_letters` takes the rest of its word as its
    value, and no separate word, as GNU `xargs -iR` does (#710).
    """
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            return index + 1
        if ASSIGNMENT_RE.match(token):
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


def _next_wrapped_command_index(segment, index):
    program = _program_name(segment[index])
    if program in SIMPLE_WRAPPERS:
        return _skip_wrapper_options(segment, index + 1, SIMPLE_WRAPPERS[program])
    if program == "env":
        return _skip_wrapper_options(segment, index + 1, ENV_VALUE_OPTIONS)
    if program == "sudo":
        return _skip_wrapper_options(segment, index + 1, SUDO_VALUE_OPTIONS)
    if program in PROCESS_WRAPPERS:
        value_options, positional_arguments = PROCESS_WRAPPERS[program]
        command_index = _skip_wrapper_options(
            segment, index + 1, value_options, ATTACHED_VALUE_LETTERS.get(program, "")
        )
        return min(len(segment), command_index + positional_arguments)
    return None


def _command_analysis(segment):
    positions = []
    index = _initial_command_index(segment)
    while index < len(segment):
        positions.append(index)
        next_index = _next_wrapped_command_index(segment, index)
        if next_index is None:
            break
        index = next_index
    return positions, index


def _command_index(segment):
    _, index = _command_analysis(segment)
    return index


def _rm_arguments(segment):
    index = _command_index(segment)
    if index < len(segment) and _program_name(segment[index]) == "rm":
        return segment[index + 1:]
    return None


def _invocation_segments(segment):
    """Yield `segment`, then each command that its `find` runs: the words
    after an `-exec`, `-execdir`, `-ok`, or `-okdir` word, up to the next
    `;` or `+`.

    Each such word starts a command, also one inside an earlier command or
    the value of a test, as in `find . -name -exec -o -exec env \\;`. The
    guard does not know the arguments of each test, so it reads more
    commands than `find` runs, and the checks fail closed (#871).
    """
    yield segment
    index = _command_index(segment)
    if index >= len(segment) or _program_name(segment[index]) not in FIND_PROGRAMS:
        return
    for marker_index in range(index + 1, len(segment)):
        if segment[marker_index] not in {"-exec", "-execdir", "-ok", "-okdir"}:
            continue
        command_end = marker_index + 1
        while command_end < len(segment) and segment[command_end] not in {";", "+"}:
            command_end += 1
        yield segment[marker_index + 1:command_end]


def _find_substituted_rm_targets(segment):
    index = _command_index(segment)
    if index >= len(segment) or _program_name(segment[index]) not in FIND_PROGRAMS:
        return
    argument_index = index + 1
    while argument_index < len(segment):
        argument = segment[argument_index]
        if argument in {"-H", "-L", "-P"}:
            argument_index += 1
            continue
        if argument == "-D" and argument_index + 1 < len(segment):
            argument_index += 2
            continue
        if argument.startswith("-O") and len(argument) > 2:
            argument_index += 1
            continue
        if argument == "--":
            argument_index += 1
        break

    find_paths = []
    for argument in segment[argument_index:]:
        if argument.startswith("-") or argument in {"!", "(", ")", ","}:
            break
        find_paths.append(argument)
    if not find_paths:
        find_paths.append(".")

    invocations = _invocation_segments(segment)
    next(invocations)  # The `find` command itself.
    for invocation in invocations:
        arguments = _rm_arguments(invocation)
        if arguments is not None and any(
            target.startswith("{}") for target in _rm_targets(arguments)
        ):
            yield from find_paths


def _fish_shell_commands(segment):
    index = _command_index(segment)
    if index >= len(segment) or _program_name(segment[index]) != "fish":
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


def _nested_launcher_commands(segment):
    """Yield the code that the command of `segment` runs from its words."""
    yield from _shell_code_strings(segment)
    yield from _launcher_templates(segment)


def _shell_code_strings(segment):
    """Yield the code strings that the command of `segment` runs: the `-c`
    strings of a shell, and the words of `eval` and `trap`."""
    index = _command_index(segment)
    if index >= len(segment):
        return
    program = _program_name(segment[index])
    if program in SHELL_PROGRAMS:
        call = _shell_call(program, segment[index + 1:])
        if program == "fish":
            yield from _fish_shell_commands(segment)
        elif call.command is not None:
            yield call.command
        if call.hides_code:
            yield SUBSTITUTION_WORD
    elif program == "eval":
        yield " ".join(segment[index + 1:])
        # A `$`, glob, or brace pattern can turn the words into other code.
        if any(_expands(word) for word in segment[index + 1:]):
            yield SUBSTITUTION_WORD
    elif program == "trap":
        # The shells run the first word after one `--`, but a word that the
        # guard reads in another way, such as `{fd}` of zsh's `{fd}>f`, moves
        # it, so each word is code. A word with an unquoted `$`, glob, or brace
        # pattern, or a leading `~`, becomes code that the guard cannot read
        # (#913).
        for word in segment[index + 1:]:
            hidden = getattr(word, "expands", True) or word.startswith("~")
            yield SUBSTITUTION_WORD if hidden else word


def _launcher_templates(segment):
    """Yield the command text that `parallel` or `watch` in `segment` runs
    through a shell.

    With no command, `parallel` runs each input as a command. With an
    option that the guard does not know, the guard cannot tell where the
    command starts, so each input counts as a command too (#710).
    """
    positions, _ = _command_analysis(segment)
    for position in positions:
        program = _program_name(segment[position])
        if program not in {"parallel", "watch"}:
            continue
        nested_index = _next_wrapped_command_index(segment, position)
        if nested_index is None or nested_index >= len(segment):
            continue
        arguments = segment[nested_index:]
        if program == "watch":
            if not any(
                argument == "--exec"
                or (
                    argument.startswith("-")
                    and not argument.startswith("--")
                    and "x" in argument[1:]
                )
                for argument in segment[position + 1:nested_index]
            ):
                yield " ".join(arguments)
            continue
        command_length = len(_before_parallel_inputs(arguments))
        if command_length:
            yield " ".join(arguments[:command_length])
        if not command_length or _has_unknown_parallel_option(
            segment[position + 1:nested_index]
        ):
            for argument in arguments[command_length:]:
                if argument not in PARALLEL_INPUT_SEPARATORS:
                    yield argument


def _env_split_invocations(segment):
    positions, _ = _command_analysis(segment)
    for position in positions:
        if _program_name(segment[position]) != "env":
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
            yield shlex.split(text, posix=True) + segment[remaining_index:]


def _find_backtick_end(command, start):
    index = start
    while index < len(command):
        if command[index] == "\\":
            index += 2
        elif command[index] == "`":
            return index
        else:
            index += 1
    return None


def _find_substitution_end(command, start):
    depth = 1
    quote = None
    index = start
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            index += 2
            continue
        if character == "'" and quote != '"':
            quote = None if quote == "'" else "'"
            index += 1
            continue
        if character == '"' and quote != "'":
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if quote is not None:
            index += 1
            continue
        if character == "`":
            end = _find_backtick_end(command, index + 1)
            if end is None:
                return None
            index = end + 1
            continue
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return None


def _command_substitutions(command):
    quote = None
    index = 0
    while index < len(command):
        character = command[index]
        if character == "\\" and quote != "'":
            index += 2
            continue
        if character == "'":
            if quote is None:
                quote = "'"
            elif quote == "'":
                quote = None
            index += 1
            continue
        if character == '"' and quote != "'":
            quote = None if quote == '"' else '"'
            index += 1
            continue
        if quote == "'":
            index += 1
            continue
        if (
            quote is None
            and character in {"<", ">"}
            and index + 1 < len(command)
            and command[index + 1] == "("
        ):
            end = _find_substitution_end(command, index + 2)
            if end is None:
                return
            yield command[index + 2:end]
            index = end + 1
            continue
        if (
            character == "$"
            and index + 1 < len(command)
            and command[index + 1] == "("
            and not command.startswith("$((", index)
        ):
            end = _find_substitution_end(command, index + 2)
            if end is None:
                return
            yield command[index + 2:end]
            index = end + 1
            continue
        if character == "`":
            end = _find_backtick_end(command, index + 1)
            if end is None:
                return
            yield command[index + 1:end]
            index = end + 1
            continue
        index += 1


def _rm_targets(arguments):
    options_finished = False
    for argument in arguments:
        if not options_finished and argument == "--":
            options_finished = True
        elif (
            not options_finished
            and argument.startswith("-")
            and argument != "-"
        ):
            continue
        else:
            yield argument


def _resolved_absolute_path(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        return None
    return path.resolve(strict=False)


def _matching_protected_system_path(path):
    lowered = path.as_posix().rstrip("/").lower()
    for protected in PROTECTED_SYSTEM_PATHS:
        if lowered == protected or lowered.startswith(protected + "/"):
            return protected
    return None


def _is_macos_user_temp_root(root):
    for parent_value in ("/var/folders", "/private/var/folders"):
        parent = _resolved_absolute_path(parent_value)
        try:
            relative = root.relative_to(parent)
        except ValueError:
            continue
        if len(relative.parts) == 3 and relative.parts[-1] == "T":
            return True
    return False


def _is_trusted_temp_root(root):
    for protected_value in PROTECTED_SYSTEM_PATHS:
        protected_path = _resolved_absolute_path(protected_value)
        try:
            protected_path.relative_to(root)
        except ValueError:
            continue
        return False

    protected = _matching_protected_system_path(root)
    if protected is None:
        return True
    if protected in {"/var", "/private/var"}:
        return _is_macos_user_temp_root(root)
    return False


def _temp_roots():
    import tempfile  # Here, because most hook calls do not need it.
    roots = []
    for value in (os.environ.get("TMPDIR"), tempfile.gettempdir()):
        if not value:
            continue
        root = _resolved_absolute_path(value)
        if (
            root is not None
            and _is_trusted_temp_root(root)
            and root not in roots
        ):
            roots.append(root)
    return roots


def _is_system_temp_dir(normalized):
    if normalized.lower() in SYSTEM_TEMP_DIRS:
        return True
    candidate = _resolved_absolute_path(normalized)
    return candidate is not None and any(
        candidate == _resolved_absolute_path(value) for value in SYSTEM_TEMP_DIRS
    )


def _temp_relationship(target):
    candidate = _resolved_absolute_path(target)
    if candidate is None:
        return None
    roots = _temp_roots()
    if candidate in roots:
        return "root"
    for root in roots:
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        return "descendant"
    return None


def _dangerous_target_reason(target):
    if "*" in target:
        return "wildcard rm target"

    normalized = target.rstrip("/") or "/"
    if normalized.startswith("/"):
        normalized = re.sub(r"/+", "/", normalized)
    lowered = normalized.lower()
    if normalized == "/":
        return "root directory"
    if normalized == ".":
        return "current directory target"
    if ".." in target.split("/"):
        return "parent directory reference"
    if (
        lowered.startswith("~")
        or re.match(r"^\$home(?:$|[^a-z0-9_])", lowered)
        or lowered.startswith("${home}")
    ):
        return "home directory target"

    temp_relationship = _temp_relationship(target)
    if temp_relationship == "root" or _is_system_temp_dir(normalized):
        return "temporary directory root"
    if temp_relationship == "descendant":
        return None

    for protected in PROTECTED_SYSTEM_PATHS:
        if lowered == protected or lowered.startswith(protected + "/"):
            return f"protected system path {protected}"
    return None


def _command_starts(segment):
    """Yield 0, the start of the command of `segment`, and, unless its
    program is in `NO_COMMAND_PROGRAMS`, each later word that names a program
    of `READ_PROGRAMS`: the guard cannot tell whether the program runs it,
    as `doas rm -rf /` does (#710)."""
    yield 0
    index = _command_index(segment)
    if index < len(segment) and _program_name(segment[index]) in NO_COMMAND_PROGRAMS:
        return
    for start in range(index + 1, len(segment)):
        if _program_name(segment[start]) in READ_PROGRAMS:
            yield start


def _dangerous_segment_reason(segment, depth):
    """Return the rm block reason of one command segment, or None."""
    if depth > MAX_NESTED_SHELL_DEPTH:
        return "unparseable rm command"
    starts = list(_command_starts(segment))
    if len(starts) > MAX_COMMAND_STARTS:
        return "unparseable rm command"
    for start in starts:
        reason = _command_rm_reason(segment[start:], depth)
        if reason:
            return reason
    return None


def _command_rm_reason(segment, depth):
    """Return the rm block reason of the command that starts `segment`, and
    of the commands that it runs, or None."""
    for target in _find_substituted_rm_targets(segment):
        reason = _dangerous_target_reason(target)
        if reason:
            return reason
    for invocation in _invocation_segments(segment):
        arguments = _rm_arguments(invocation)
        if arguments is not None:
            for target in _rm_targets(arguments):
                reason = _dangerous_target_reason(target)
                if reason:
                    return reason
        for nested_invocation in _env_split_invocations(invocation):
            reason = _dangerous_segment_reason(nested_invocation, depth + 1)
            if reason:
                return reason
        for nested_command in _nested_launcher_commands(invocation):
            reason = _dangerous_rm_reason(nested_command, depth + 1)
            if reason:
                return reason
    return None


def _dangerous_rm_reason(command, depth):
    if depth > MAX_NESTED_SHELL_DEPTH:
        return "unparseable rm command"
    for nested_command in _nested_commands(command):
        reason = _dangerous_rm_reason(nested_command, depth + 1)
        if reason:
            return reason

    # Strip heredoc bodies before tokenizing; `_nested_commands` reads the
    # bodies that run as code. Keep the stripped text for the fallback below
    # so prose cannot decide the outcome.
    executable_text = _executable_text(command)
    try:
        tokens = _shell_tokens(_without_substitutions(executable_text))
        for segment in _command_segments(tokens):
            reason = _dangerous_segment_reason(segment, depth)
            if reason:
                return reason
    except ValueError:
        # The tokenizer reports malformed input, usually an unbalanced quote,
        # as a ValueError. Block only when the command text can still invoke
        # `rm`; text the tokenizer rejects removes nothing on its own.
        if _mentions_removal(executable_text):
            return "unparseable rm command"
    return None


def _hidden_reason(command, depth, context):
    """Return the hidden program, hidden code, or unreadable command reason
    of `command`, or None; see `hidden_command_reason` (#710).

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
    for nested_command in _nested_commands(command):
        reason = _hidden_reason(nested_command, depth + 1, context)
        if reason:
            return reason
    try:
        tokens = _shell_tokens(_without_substitutions(_executable_text(command)))
    except ValueError:
        return UNREADABLE_REASON
    if any(PROCESS_SUBSTITUTION_WORD in token for token in tokens) and (
        _runs_code_reader(command, depth)
    ):
        return HIDDEN_CODE_REASON
    segments = _segment_inputs(
        _segments_with_boundaries(tokens), context.program_input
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
    starts = list(_command_starts(segment))
    if len(starts) > MAX_COMMAND_STARTS:
        return UNREADABLE_REASON
    for start in starts:
        reason = _hidden_command_reason(segment[start:], depth, context)
        if reason:
            return reason
    return None


def _hidden_command_reason(segment, depth, context):
    """Return the hidden reason of the command that starts `segment`, and
    of the commands that it runs, or None (#710).

    The code that the command runs is read before its program word, so that
    `watch "$X"` gets the hidden code reason. Each `find -exec` command
    counts as a command too.
    """
    if context.program_input and _reads_input_code(segment):
        return HIDDEN_CODE_REASON
    if _takes_program_from_input(segment):
        return HIDDEN_PROGRAM_REASON
    replaced = context.replaced + _replace_patterns(segment)
    nested_context = context._replace(replaced=replaced)
    for invocation in _invocation_segments(segment):
        word = _find_action_word(invocation)
        if word is not None:
            shown = word.replace(SUBSTITUTION_WORD, "$(...)")
            return FIND_WORD_REASON.format(shown)
        if _lacks_command_string(invocation) or _parallel_hides_commands(invocation):
            return HIDDEN_CODE_REASON
        for code in _shell_code_strings(invocation):
            if _holds_expansion(code, replaced):
                return HIDDEN_CODE_REASON
            reason = _hidden_reason(code, depth + 1, nested_context)
            if reason:
                return reason
        for command in _launcher_templates(invocation):
            # `parallel` gives each input to its command as one quoted word,
            # so a `{}` argument there hides nothing.
            if _holds_expansion(command):
                return HIDDEN_CODE_REASON
            reason = _hidden_reason(command, depth + 1, nested_context)
            if reason:
                return reason
        if _hides_program(invocation, replaced):
            return HIDDEN_PROGRAM_REASON
        for nested_invocation in _env_split_invocations(invocation):
            reason = _hidden_segment_reason(
                nested_invocation, depth + 1, nested_context
            )
            if reason:
                return reason
    return None


def _expanded_input_reason(command):
    """Return the hidden code reason when a shell, `source`, or `eval` of
    `command` can read a here string or an unquoted heredoc body that holds
    `$` or a backtick, as in `bash <<< "$X"`; else None (#710).

    The shell expands such text before the reader runs it. A here string
    in single quotes and a quoted heredoc body expand nothing. A data
    pipeline reads its text as data (#844).
    """
    code, bodies, _ = _placed_heredoc_bodies(command, _heredoc_delimiter_candidates)
    here_matches = list(HERE_STRING_RE.finditer(code))
    expanded = [
        index
        for index, match in enumerate(here_matches)
        if not match.group(1).startswith("'") and _holds_expansion(match.group(1))
    ] + [
        index
        for index, (body, operator, _) in enumerate(bodies, len(here_matches))
        if not operator.quoted and _holds_expansion(body)
    ]
    if expanded and _runs_code_reader(code, 0):
        data = _items_in_data_pipelines(code, here_matches, bodies)
        if any(index not in data for index in expanded):
            return HIDDEN_CODE_REASON
    return None


def _runs_code_reader(command, depth):
    """Report whether `command`, or a command nested in it, runs a program
    that can read code from its input or a file: a shell, `source`, `.`,
    `eval`, `parallel`, or `sudo` with no command (#710).

    Text that does not split into words counts, so the check fails closed.
    """
    if depth > MAX_NESTED_SHELL_DEPTH:
        return True
    if any(
        _runs_code_reader(nested_command, depth + 1)
        for nested_command in _nested_commands(command)
    ):
        return True
    try:
        tokens = _shell_tokens(_without_substitutions(_executable_text(command)))
    except ValueError:
        return True
    for segment in _command_segments(tokens):
        starts = list(_command_starts(segment))
        if len(starts) > MAX_COMMAND_STARTS:
            return True
        for start in starts:
            words = segment[start:]
            positions, index = _command_analysis(words)
            names = {_program_name(words[position]) for position in positions}
            if index < len(words):
                names.add(_program_name(words[index]))
            elif "sudo" in names:
                return True
            if names & (CODE_READERS | {"parallel"}):
                return True
            if any(
                _runs_code_reader(code, depth + 1)
                for code in _nested_launcher_commands(words)
            ):
                return True
    return False


def _body_substitutions(body):
    """Yield the command substitutions of a heredoc body.

    The shell expands `$(...)` and backticks in an unquoted body, and quotes
    there are text, so an apostrophe hides nothing (#479). The shell also
    removes each backslash-newline there. The guard reads a quoted body
    outside an allowed form the same way, so it fails closed. An unclosed
    substitution yields the rest of the body.
    """
    body = body.replace("\\\n", "")
    index = 0
    while index < len(body):
        if body[index] == "\\":
            index += 2
            continue
        # The `"` state finds `$(` and backticks, not `<(` or `>(`.
        parts = _substitution_parts(body, index, '"')
        if parts is None:
            index += 1
            continue
        opener, inner, closer, end = parts
        yield inner
        index = end if closer else index + len(opener)


def _reads_code(code):
    """Report whether a command of `code` reads its input or an argument as
    shell code: a shell, `eval`, `source`, `.`, or a program named by a
    path, such as a script that the command writes and runs as `./f.sh`
    (#479).

    Text that does not tokenize counts as code, so the check fails closed.
    """
    try:
        tokens = _shell_tokens(
            _strip_shell_comments(_remove_line_continuations(code))
        )
    except ValueError:
        return True
    for segment in _command_segments(tokens):
        index = _command_index(segment)
        if index < len(segment) and (
            "/" in segment[index]
            or _program_name(segment[index]) in CODE_READERS
        ):
            return True
    return False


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


def _nested_commands(command):
    """Return the text that `command` runs as code beside its own words,
    without repeats.

    This is each command substitution and each substitution in a heredoc
    body. When a command reads code, each body and each here string is code
    too, as in `bash <<'EOF'`, `eval "$(cat <<'EOF' ...)"`, or
    `bash <<< WORD`, unless a data pipeline reads it (#844). Bash 3.2 ends a
    substitution at the first unbalanced `)` of a body inside it and runs
    the text after that `)` (#479).
    """
    code, bodies, _ = _placed_heredoc_bodies(command, _heredoc_operators)
    found = []
    # The whole command is read as well, so a body that the split misreads
    # stays under inspection.
    for text in (code, command):
        found.extend(_command_substitutions(
            _strip_shell_comments(_remove_line_continuations(text))
        ))
    here_matches = list(HERE_STRING_RE.finditer(code))
    reads_code = bool(bodies or here_matches) and _reads_code(code)
    data = (
        _items_in_data_pipelines(code, here_matches, bodies)
        if reads_code else set()
    )
    for index, match in enumerate(here_matches):
        word = match.group(1)
        if reads_code and index not in data:
            found.append(word[1:-1] if word[0] in "'\"" else word)
    for index, (body, nested, _) in enumerate(bodies, len(here_matches)):
        found.extend(_body_substitutions(body))
        if reads_code and index not in data:
            found.append(body)
        end = _find_substitution_end(body, 0) if nested else None
        if end is not None:
            found.append(body[end + 1:])
    return list(dict.fromkeys(found))


def _executable_text(command):
    """Return `command` without heredoc bodies, line continuations, and
    comments, ready to tokenize."""
    return _strip_shell_comments(
        _remove_line_continuations(strip_heredoc_bodies(command))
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
        and _skip_wrapper_options(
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
    positions, index = _command_analysis(segment)
    if any(
        _program_name(segment[position]) == "command"
        and re.match(r"-[A-Za-z]*[vV]", segment[position + 1])
        for position in positions
        if position + 1 < len(segment)
    ):
        return False
    if index < len(segment):
        program = _program_name(segment[index])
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
        and _program_name(segment[positions[-1]]) == "env"
        and next(_env_split_invocations(segment), None) is None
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
    index = _command_index(segment)
    if index >= len(segment):
        return False
    program = _program_name(segment[index])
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
        ">" in word and _is_redirection(word)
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
    nested = list(_nested_launcher_commands(invocation)) + [
        shlex.join(["env", *words]) for words in _env_split_invocations(invocation)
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
    nested_commands = _nested_commands(command)
    if any(prints_environment(nested, depth + 1) for nested in nested_commands):
        return True
    text = _executable_text(command)
    try:
        segments = list(_bounded_segments(_shell_tokens(text)))
    except ValueError:
        # Fail closed as the rm check does: rejected text, such as `$'it\'s'`,
        # blocks when it names a program or builtin that prints (#479).
        collapsed = re.sub(r"[\\'\"]", "", _remove_line_continuations(text))
        return VARIABLE_LISTING_MENTION_RE.search(collapsed) is not None
    names_only = names_only and not any(_moves_output(raw) for raw, _ in segments)
    for index, (segment, boundary) in enumerate(segments):
        if boundary in PIPE_OPERATORS:
            following = segments[index + 1][0] if index + 1 < len(segments) else []
            output_names_only = all(_keeps_names_only(words, text)
                                    for words in _redirection_readings(following))
        else:
            output_names_only = names_only
        output_names_only = output_names_only and not _moves_output(segment)
        for words in _redirection_readings(segment):
            starts = list(_command_starts(words))
            if len(starts) > MAX_COMMAND_STARTS or any(
                _invocation_prints_environment(invocation, depth, output_names_only)
                for start in starts
                for invocation in _invocation_segments(words[start:])
            ):
                return True
    return False


def dangerous_rm_reason(command):
    try:
        return _dangerous_rm_reason(command, 0)
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"


def hidden_command_reason(command):
    """Return HIDDEN_PROGRAM_REASON, HIDDEN_CODE_REASON, or UNREADABLE_REASON
    when the guard cannot read a program or code that `command` runs, or
    None (#710). Each such command can run `rm` or print every variable, so
    the guard fails closed. A shell or `source` that runs a named file stays
    allowed, as `./script.sh` does. A quoted heredoc body that
    `remove_data_heredoc_bodies` removes is data. This check runs after the
    rm and environment checks, so that their reasons come first."""
    try:
        return _hidden_reason(
            remove_data_heredoc_bodies(command, after_code=True),
            0,
            HiddenInput(False, (PLACEHOLDER_RE,)),
        )
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"


def _log_error(text, host, input_data):
    directory = host_log_dir(host, input_data)
    if directory is not None:
        with open(directory / 'hook_errors.log', 'a') as f:
            f.write(text)


# How to turn off the plugin on each host, so that a bug in the guard does
# not leave the user with no way to run a command (#487).
TURN_OFF_PLUGIN_STEPS = {
    None: "run `claude plugin disable core-hooks@cc-toolkit` in a terminal",
    CODEX: (
        "set `enabled = false` in the `[plugins.\"core-hooks@cc-toolkit\"]` "
        "table of `~/.codex/config.toml`"
    ),
    ANTIGRAVITY: "run `agy plugin disable core-hooks` in a terminal",
}


def error_status(host):
    """Return the exit status after a script error on `host`.

    An error that `main()` catches blocks the tool call on every host,
    because the guard cannot decide (#487). Claude Code blocks on status 2. In Codex and
    Antigravity mode, the status is 1, and the `hooks/hooks.codex.json` and
    root `hooks.json` wrappers block with their "hook failed" line.
    """
    return 1 if host in (ANTIGRAVITY, CODEX) else 2


def exit_after_error(hook, error, host):
    """Block the tool call after an error of the core-hooks `hook`, such as
    "safety guard", with a message that names `error` and tells how to turn
    off the plugin. The hook cannot decide, so it fails closed (#487, #710).
    """
    print(
        f"BLOCKED: The core-hooks {hook} failed, so it cannot check this "
        f"tool call. Error: {type(error).__name__}: {error}",
        file=sys.stderr,
    )
    steps = TURN_OFF_PLUGIN_STEPS.get(host, TURN_OFF_PLUGIN_STEPS[None])
    print(
        f"To turn off the core-hooks plugin, {steps}, then start a new session.",
        file=sys.stderr,
    )
    sys.exit(error_status(host))


def block_on_error(error, host, input_data):
    """Log `error`, then block the tool call; see `exit_after_error`."""
    try:
        import traceback  # Inside the try: an import error must still block.
        _log_error(
            f"{type(error).__name__}: {error}\n{traceback.format_exc()}\n",
            host,
            input_data,
        )
    except Exception:
        pass  # The block must not depend on the log.
    exit_after_error("safety guard", error, host)


def exit_hidden_command(reason, host):
    """Block a command whose program or code the guard cannot read."""
    print(
        "BLOCKED: The core-hooks safety guard cannot read a program or code "
        "that this command runs, so it cannot tell whether the command "
        "removes files or prints every variable.",
        file=sys.stderr,
    )
    print(f"Reason: {reason}", file=sys.stderr)
    print(
        "Write the program and its code in the command itself: run "
        "`python3 x.py`, not `\"$PY\" x.py`, and run the commands of an "
        "`eval` or `sh -c` string directly, and give `trap` a function, as in "
        "`cleanup() { rm -rf \"$tmp\"; }; trap cleanup EXIT`. To run a "
        "downloaded script, save it to a file, read the file, and then run "
        "it. With `find -exec`, `xargs`, or `parallel`, give `{}` to a "
        "program as an argument, not inside `sh -c` code.",
        file=sys.stderr,
    )
    sys.exit(block_status(host))


def log_allowed_call(host, input_data):
    """Append the allowed tool call to `pre_tool_use.jsonl`.

    The guard has already decided, and the log does not decide safety. So
    when the write fails, the call still runs, and one warning line on
    stderr names the error and the log file (#535). Stdout stays empty,
    because Antigravity reads text on stdout as a decision.
    """
    log_file = None
    try:
        directory = host_log_dir(host, input_data, create=False)
        if directory is None:
            return
        log_file = directory / 'pre_tool_use.jsonl'
        directory.mkdir(parents=True, exist_ok=True)
        append_log(log_file.name, input_data, directory)
    except Exception as error:
        print(
            "WARNING: The core-hooks safety guard allowed this tool call but "
            f"could not write its log. Log: {log_file or 'unknown'}. "
            f"Error: {type(error).__name__}: {error}",
            file=sys.stderr,
        )


def main():
    # In Antigravity mode, stdout stays empty, because Antigravity reads text
    # on stdout as a decision. In Antigravity and Codex mode, a block is exit 3
    # with the reason on stderr, and the root hooks.json and
    # hooks/hooks.codex.json change it to 2.
    host = host_argument(sys.argv[1:])
    input_data = None
    try:
        input_data = json.load(sys.stdin)

        command = get_shell_command(input_data)
        if command:
            command = remove_data_heredoc_bodies(command)

        # No check can read such a command, so the rm reason does not fit.
        if command and too_many_comment_continuations(command):
            exit_hidden_command(UNREADABLE_REASON, host)
        readings = code_readings(command) if command else []
        if readings is None:
            exit_hidden_command(UNREADABLE_REASON, host)

        reason = next(filter(None, map(dangerous_rm_reason, readings)), None)
        if reason:
            print("BLOCKED: Potentially dangerous rm command detected", file=sys.stderr)
            print(f"Reason: {reason}", file=sys.stderr)
            print("Safe explicit removals like 'rm -rf specific_folder' are allowed", file=sys.stderr)
            # The root hooks.json and hooks/hooks.codex.json map 3 to 2.
            sys.exit(block_status(host))

        if any(map(prints_environment, readings)):
            print(
                "BLOCKED: The command prints every environment variable, and "
                "a value can be a token. This applies to `env` or `printenv` "
                "with no command, `export`, `declare`, or `typeset` with no "
                "name, and `set` with no argument. To list the names only, "
                "run `env | cut -d= -f1`. To read one variable, run "
                "`printenv NAME`.",
                file=sys.stderr,
            )
            sys.exit(block_status(host))

        reason = next(filter(None, map(hidden_command_reason, readings)), None)
        if reason:
            exit_hidden_command(reason, host)

        log_allowed_call(host, input_data)
        sys.exit(0)

    except UnreadableCommand:
        exit_hidden_command(UNREADABLE_REASON, host)
    except Exception as error:
        block_on_error(error, host, input_data)

if __name__ == '__main__':
    main()
