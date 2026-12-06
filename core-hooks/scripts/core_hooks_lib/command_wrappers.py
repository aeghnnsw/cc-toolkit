"""The program and wrapper tables of the safety guard.

They name the shells, the programs that read code, the wrappers that run a
command after their options and the options that take a value, the programs
that the guard reads after a program that it does not know, and the limits of
nesting and command starts. The git policy hook and the zsh trap hook read some
of them too.
"""
import re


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
# Programs that read a heredoc body or a substitution as shell code (#479).
CODE_READERS = SHELL_PROGRAMS | {"eval", "source", "."}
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
# Words that start a `parallel` input group.
PARALLEL_INPUT_SEPARATORS = {":::", ":::+", "::::", "::::+"}
