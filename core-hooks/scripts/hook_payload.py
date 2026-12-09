"""Normalize shell commands from supported hook event payloads."""


# The input key of the shell command of each tool that runs one. The
# Claude Code `Monitor` tool runs its `command` as a shell script; its
# `ws` form has no command.
SHELL_COMMAND_KEYS = {
    "Bash": "command",
    "Monitor": "command",
    "exec_command": "cmd",
    "run_terminal_command": "command",
}
ANTIGRAVITY = "antigravity"
CODEX = "codex"
# The hosts whose hook configuration wraps each script in a shell wrapper,
# which reads the exit status of the script.
WRAPPED_HOSTS = (ANTIGRAVITY, CODEX)


def block_status(host):
    """Return the exit status of a script that blocks a tool call on `host`.

    In Antigravity mode, a script blocks with status 3. In Codex mode, the
    safety and git policy scripts block with status 3; the zsh trap script
    denies through JSON on stdout. The root `hooks.json` and
    `hooks/hooks.codex.json` change 3 to 2, the block status of both hosts,
    without their "hook failed" line. `uv` also exits 2 when it cannot start
    a script, so the wrappers must tell that failure from a block.
    """
    return 3 if host in WRAPPED_HOSTS else 2


def host_argument(argv):
    """Return the host that `--host <host>` in `argv` names, or None.

    The root `hooks.json` passes `--host antigravity` to each script.
    `hooks/hooks.codex.json` passes `--host codex` to the scripts that can
    block or that behave differently in Codex. The Claude Code hook
    configuration passes `--host claude` only to the zsh trap script.
    """
    for index, argument in enumerate(argv[:-1]):
        if argument == "--host":
            return argv[index + 1]
    return None


def _antigravity_shell_command(tool_call):
    """Return `toolCall.args.CommandLine` of an Antigravity `run_command`."""
    if not isinstance(tool_call, dict) or tool_call.get("name") != "run_command":
        return ""
    args = tool_call.get("args", {})
    if not isinstance(args, dict):
        return ""
    command = args.get("CommandLine", "")
    return command if isinstance(command, str) else ""


def get_shell_command(input_data):
    """Return the shell command from a Claude, Codex, Grok, or Antigravity
    hook event."""
    if not isinstance(input_data, dict):
        return ""

    if "tool_name" in input_data:
        tool_name = input_data.get("tool_name", "")
    elif "toolName" in input_data:
        tool_name = input_data.get("toolName", "")
    else:
        # Antigravity sends no tool name; its tool call is in `toolCall`.
        return _antigravity_shell_command(input_data.get("toolCall"))

    if "tool_input" in input_data:
        tool_input = input_data.get("tool_input", {})
    else:
        tool_input = input_data.get("toolInput", {})

    if not isinstance(tool_input, dict):
        return ""

    command_key = SHELL_COMMAND_KEYS.get(tool_name)
    if not command_key:
        return ""

    command = tool_input.get(command_key, "")
    return command if isinstance(command, str) else ""
