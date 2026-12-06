"""The error exit of the core-hooks safety guard and git policy hook.

An error that a hook catches blocks the tool call on each host, with the error
and the host's way to turn off the plugin. The zsh trap hook names the same
ways in its own error message.
"""
import sys

from hook_payload import ANTIGRAVITY, CODEX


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
