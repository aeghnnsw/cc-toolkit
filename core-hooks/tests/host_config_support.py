"""Shared code of the tests of the hook configuration files: the commands of a
file, the shells that run them, and scripts that fail. The name has no `test_`
prefix, so no runner collects it."""

import json
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ANTIGRAVITY_HOOKS = ROOT / "hooks.json"
CLAUDE_HOOKS = ROOT / "hooks" / "hooks.json"
# The shells that can run a hook command: the wrappers must work in both.
SHELLS = ("/bin/sh", shutil.which("zsh")) if shutil.which("zsh") else ("/bin/sh",)


def configured_hooks(path):
    """Yield (event, matcher, command) for each command of one hook
    configuration file.

    The Antigravity file nests events under "core-hooks", and its Stop entry
    is itself a hook, with no matcher. Each other file nests events under
    "hooks", and each entry holds its hooks under "hooks": another form
    raises KeyError.
    """
    config = json.loads(path.read_text())
    antigravity = path == ANTIGRAVITY_HOOKS
    events = config["core-hooks" if antigravity else "hooks"]
    for event, entries in events.items():
        for entry in entries:
            hooks = entry.get("hooks", [entry]) if antigravity else entry["hooks"]
            for hook in hooks:
                yield event, entry.get("matcher"), hook["command"]


def command_for(path, script_name):
    """Return the first command of the file `path` that names `script_name`."""
    return next(
        command for _, _, command in configured_hooks(path) if script_name in command
    )


def write_failing_scripts(scripts_dir, script_names, script_exit):
    """Write each script of `script_names` as one that exits with `script_exit`."""
    failing_script = (
        "# /// script\n"
        '# requires-python = ">=3.8"\n'
        "# ///\n"
        "import sys\n"
        f"sys.exit({script_exit})\n"
    )
    for script_name in script_names:
        (scripts_dir / script_name).write_text(failing_script)


def antigravity_reason(test, result, *, allow_stderr=False):
    """Check a PreToolUse denial and return its decoded reason."""
    test.assertEqual(result.returncode, 0, result.stderr)
    if not allow_stderr:
        test.assertEqual(result.stderr, "")
    response = json.loads(result.stdout)
    test.assertEqual(response, {"decision": "deny", "reason": response["reason"]})
    test.assertTrue(response["reason"].startswith("BLOCKED: "), response)
    return response["reason"]


def block_reason(test, result, host, *, codex_status=3):
    """Check a safety or git block on the given host."""
    if host == "antigravity":
        return antigravity_reason(test, result)
    test.assertEqual(result.returncode, codex_status if host == "codex" else 2, result.stderr)
    test.assertEqual(result.stdout, "")
    test.assertTrue(result.stderr.startswith("BLOCKED: "), result.stderr)
    return result.stderr
