"""The rm check of the safety guard: `dangerous_rm_reason`.

It blocks an `rm` of a wildcard, `/`, `.`, a path with `..`, a home path, the
temporary directory root, or a protected system path, also in the commands that
`find`, a shell, or a launcher runs.
"""
import os
import re
from pathlib import Path

from core_hooks_lib.command_wrappers import (
    FIND_PROGRAMS, MAX_COMMAND_STARTS, MAX_NESTED_SHELL_DEPTH,
)
from core_hooks_lib.heredoc_lexer import _executable_text
from core_hooks_lib.shell_commands import (
    _command_index, _command_starts, _env_split_invocations,
    _invocation_segments, _nested_commands, _nested_launcher_commands,
    _program_name,
)
from core_hooks_lib.shell_lexer import (
    UnreadableCommand, _command_segments, _remove_line_continuations,
    _shell_tokens, _without_substitutions,
)


RM_MENTION_RE = re.compile(r"\brm\b", re.IGNORECASE)
PROTECTED_SYSTEM_PATHS = (
    "/usr", "/var", "/private/var", "/etc", "/bin", "/sbin", "/lib", "/opt",
    "/sys", "/proc", "/dev", "/boot",
)
# The shared temporary directory of the host. An rm of it is blocked even when
# TMPDIR names another folder, such as a sandbox folder below /tmp.
SYSTEM_TEMP_DIRS = ("/tmp", "/private/tmp")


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


def _rm_arguments(segment):
    index = _command_index(segment)
    if index < len(segment) and _program_name(segment[index]) == "rm":
        return segment[index + 1:]
    return None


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


def dangerous_rm_reason(command):
    try:
        return _dangerous_rm_reason(command, 0)
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"
