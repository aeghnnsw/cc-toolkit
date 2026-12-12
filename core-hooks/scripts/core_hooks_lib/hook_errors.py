"""Blocking responses for Core Hooks.

An error that a hook catches blocks the tool call on each host, with the error
and the host's way to turn off the plugin. The zsh trap hook names the same
ways in its own error message.
"""
import json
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


def exit_blocked(host, reason, *, codex_status=3):
    """Deny a tool call using the host's PreToolUse protocol."""
    if host == ANTIGRAVITY:
        print(json.dumps({"decision": "deny", "reason": reason}))
        sys.exit(0)
    print(reason, file=sys.stderr)
    # The Codex wrapper distinguishes a policy block from a uv failure (exit 2).
    sys.exit(codex_status if host == CODEX else 2)


def exit_after_error(hook, error, host):
    """Deny a call that the hook cannot check and explain how to disable it."""
    steps = TURN_OFF_PLUGIN_STEPS.get(host, TURN_OFF_PLUGIN_STEPS[None])
    exit_blocked(
        host,
        f"BLOCKED: The core-hooks {hook} failed, so it cannot check this "
        f"tool call. Error: {type(error).__name__}: {error}\n"
        f"To turn off the core-hooks plugin, {steps}, then start a new session.",
        codex_status=1,
    )
