#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.8"
# ///
"""Block dangerous `rm` commands, commands that print every variable, and
commands whose program or code the guard cannot read.

The checks are in helper modules of `core_hooks_lib`. When a helper module
does not import, the guard cannot check the call, so it blocks on each host.
"""

import json
import sys

try:
    from core_hooks_lib.data_forms import remove_data_heredoc_bodies
    from core_hooks_lib.env_policy import prints_environment
    from core_hooks_lib.heredoc_lexer import code_readings
    from core_hooks_lib.hidden_policy import hidden_command_reason
    from core_hooks_lib.hook_errors import exit_after_error
    from core_hooks_lib.rm_policy import dangerous_rm_reason
    from core_hooks_lib.shell_lexer import (
        UNREADABLE_REASON, UnreadableCommand, too_many_comment_continuations,
    )
    from hook_logs import append_log, host_log_dir
    from hook_payload import block_status, get_shell_command, host_argument
except BaseException as import_error:
    if __name__ != "__main__":
        raise
    # Without its checks, the guard cannot check the tool call, so it blocks,
    # also when a module exits or is interrupted as it loads. Status 2 blocks
    # on every host: Claude Code blocks on it, and the Codex and Antigravity
    # wrappers block on each status other than 0.
    print(
        "BLOCKED: The core-hooks safety guard failed, so it cannot check "
        f"this tool call. Error: {type(import_error).__name__}: {import_error}",
        file=sys.stderr,
    )
    sys.exit(2)


def _log_error(text, host, input_data):
    directory = host_log_dir(host, input_data)
    if directory is not None:
        with open(directory / 'hook_errors.log', 'a') as f:
            f.write(text)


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
