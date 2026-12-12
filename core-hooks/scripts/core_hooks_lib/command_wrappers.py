"""The program and wrapper tables of the safety guard.

The guard follows known wrappers to their command word. The git policy
hook and the zsh trap hook use some of these tables too.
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
# With a `parallel` option in neither set below, the guard cannot tell
# where the command of `parallel` starts, so it reads each input as a
# command too.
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
UV_RUN_DATA_VALUE_OPTIONS = {"--python", "-p", "--with"}
UV_RUN_VALUE_OPTIONS = UV_RUN_DATA_VALUE_OPTIONS | {
    "--extra", "--no-extra", "--group", "--no-group", "--only-group",
    "--no-editable-package", "--env-file", "-w", "--with-editable",
    "--with-requirements", "--package", "--python-platform", "--index",
    "--default-index", "-i", "--index-url", "--extra-index-url", "-f",
    "--find-links", "--index-strategy", "--keyring-provider", "-P",
    "--upgrade-package", "--upgrade-group", "--resolution", "--prerelease",
    "--prerelease-package", "--fork-strategy", "--exclude-newer",
    "--exclude-newer-package", "--no-sources-package", "--reinstall-package",
    "--link-mode", "-C", "--config-setting", "--config-settings-package",
    "--no-build-isolation-package", "--no-build-package", "--no-binary-package",
    "--cache-dir", "--refresh-package", "--color", "--allow-insecure-host",
    "--directory", "--project", "--config-file",
}
# The safety guard also follows these subcommands, options with values,
# and positional arguments before the program word.
GUARD_WRAPPERS = {
    "busybox": ([], set(), 0),
    "doas": ([], {"-C", "-u"}, 0),
    "docker": (
        ["exec"],
        {"-e", "--env", "--env-file", "-u", "--user", "-w", "--workdir", "--detach-keys"},
        1,
    ),
    "ssh": ([], {f"-{letter}" for letter in "BbcDEeFIiJLlmOoPpQRSWw"}, 1),
    "uv": (["run"], UV_RUN_VALUE_OPTIONS, 0),
}
# Short options whose value can only follow them in the same word, such as
# GNU `xargs -i{}`, `-e<eof>`, and `-l<lines>`.
ATTACHED_VALUE_LETTERS = {"parallel": "i", "xargs": "eil"}
MAX_NESTED_SHELL_DEPTH = 8
# Programs that read a heredoc body or a substitution as shell code (#479).
CODE_READERS = SHELL_PROGRAMS | {"eval", "source", "."}
# Words that start a `parallel` input group.
PARALLEL_INPUT_SEPARATORS = {":::", ":::+", "::::", "::::+"}
