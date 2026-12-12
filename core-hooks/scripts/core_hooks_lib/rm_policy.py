"""The rm check of the safety guard: `dangerous_rm_reason`.

It checks each target, including those in commands that a wrapper runs.
Only exact paths below the home and protected system folders are allowed.
"""
import os
import re
from pathlib import Path

from core_hooks_lib.command_wrappers import (
    FIND_PROGRAMS, MAX_COMMAND_STARTS, MAX_NESTED_SHELL_DEPTH,
)
from core_hooks_lib.heredoc_lexer import executable_text
from core_hooks_lib.hidden_policy import DEFAULT_PLACEHOLDER_RE, replacement_patterns
from core_hooks_lib.shell_commands import (
    command_index, command_starts, env_split_invocations,
    holds_expansion, invocation_segments, matches, nested_commands,
    nested_launcher_commands, program_name,
)
from core_hooks_lib.shell_lexer import (
    PROCESS_SUBSTITUTION_WORD, UnreadableCommand, command_segments, shell_tokens,
    without_quote_characters, without_substitutions,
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

    The check is broad on purpose: a false match blocks one command, but a
    missed invocation removes files.
    """
    return bool(RM_MENTION_RE.search(without_quote_characters(command)))


def _rm_arguments(segment):
    index = command_index(segment)
    if index < len(segment) and program_name(segment[index]) == "rm":
        return segment[index + 1:]
    return None


def _find_substituted_rm_targets(segment):
    index = command_index(segment)
    if index >= len(segment) or program_name(segment[index]) not in FIND_PROGRAMS:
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

    invocations = invocation_segments(segment)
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


def _matching_protected_system_path(lowered):
    """Return the path of PROTECTED_SYSTEM_PATHS that is `lowered`, a path
    in lower case, or a parent of it, or None."""
    for protected in PROTECTED_SYSTEM_PATHS:
        if lowered == protected or lowered.startswith(protected + "/"):
            return protected
    return None


def _same_folder(candidate, root):
    if candidate == root:
        return True
    try:
        # Case-insensitive file systems can preserve both spellings.
        return candidate.samefile(root)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _is_temp_root(candidate):
    if candidate is None:
        return False
    # A sandbox can change TMPDIR while the macOS user temp folder stays shared.
    if re.fullmatch(r"/(?:private/)?var/folders/[^/]+/[^/]+/t", str(candidate).lower()):
        return True
    import tempfile  # Here, because most hook calls do not need it.
    for value in (*SYSTEM_TEMP_DIRS, os.environ.get("TMPDIR"), tempfile.gettempdir()):
        root = _resolved_absolute_path(value) if value else None
        if root is not None and _same_folder(candidate, root):
            return True
    return False


def _dangerous_target_reason(target, replaced=(), *, from_find=False):
    if "*" in target:
        return "wildcard rm target"

    normalized = str(Path(re.sub(r"^/+", "/", target)))
    if normalized == "/":
        return "root directory"
    if normalized == ".":
        return "current directory target"
    if ".." in target.split("/"):
        return "parent directory reference"

    home = str(Path.home())
    prefix, _, suffix = normalized.partition("/")
    if prefix in {"~", "$HOME", "${HOME}"}:
        normalized = str(Path(home) / suffix)
    elif (
        prefix.startswith("~")
        or re.match(r"^\$home(?:$|[^a-z0-9_])", prefix.lower())
        or prefix.lower().startswith("${home}")
    ):
        return "home directory target"

    lowered = normalized.lower()
    protected = _matching_protected_system_path(lowered)
    if lowered == protected:
        return f"protected system path {protected}"
    if lowered in SYSTEM_TEMP_DIRS:
        return "temporary directory root"
    candidate = _resolved_absolute_path(normalized)
    if normalized == home or (
        candidate is not None and _same_folder(candidate, Path(home))
    ):
        return "home directory target"
    if _is_temp_root(candidate):
        return "temporary directory root"

    # A find root stands for every match when rm receives the placeholder.
    if protected or normalized.startswith(home + "/"):
        last_variable = getattr(target, "last_variable", target.rfind("$"))
        home_variable = prefix in {"$HOME", "${HOME}"}
        if (
            from_find or matches(target) or last_variable > (0 if home_variable else -1)
            or holds_expansion(target, replaced, literal=True)
            or PROCESS_SUBSTITUTION_WORD in normalized
        ):
            return f"protected system path {protected}" if protected else "home directory target"
    return None


def _dangerous_segment_reason(segment, depth):
    """Return the rm block reason of one command segment, or None."""
    if depth > MAX_NESTED_SHELL_DEPTH:
        return "unparseable rm command"
    starts = list(command_starts(segment))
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
        reason = _dangerous_target_reason(target, from_find=True)
        if reason:
            return reason
    for invocation in invocation_segments(segment):
        arguments = _rm_arguments(invocation)
        if arguments is not None:
            replaced = (DEFAULT_PLACEHOLDER_RE,) + replacement_patterns(invocation)
            for target in _rm_targets(arguments):
                reason = _dangerous_target_reason(target, replaced)
                if reason:
                    return reason
        for nested_invocation in env_split_invocations(invocation):
            reason = _dangerous_segment_reason(nested_invocation, depth + 1)
            if reason:
                return reason
        for nested_command in nested_launcher_commands(invocation):
            reason = _dangerous_rm_reason(nested_command, depth + 1)
            if reason:
                return reason
    return None


def _dangerous_rm_reason(command, depth):
    if depth > MAX_NESTED_SHELL_DEPTH:
        return "unparseable rm command"
    for nested_command in nested_commands(command):
        reason = _dangerous_rm_reason(nested_command, depth + 1)
        if reason:
            return reason

    # `executable_text` removes the heredoc bodies before tokenizing;
    # `nested_commands` reads the bodies that run as code. The fallback below
    # reads the text without bodies, so prose cannot decide the outcome.
    text = executable_text(command)
    try:
        tokens = shell_tokens(without_substitutions(text))
        for segment in command_segments(tokens):
            reason = _dangerous_segment_reason(segment, depth)
            if reason:
                return reason
    except ValueError:
        # The tokenizer reports malformed input, usually an unbalanced quote,
        # as a ValueError. Block only when the command text can still invoke
        # `rm`; text the tokenizer rejects removes nothing on its own.
        if _mentions_removal(text):
            return "unparseable rm command"
    return None


def dangerous_rm_reason(command):
    try:
        return _dangerous_rm_reason(command, 0)
    except UnreadableCommand:
        raise
    except Exception:
        return "shell command safety analysis failed"
