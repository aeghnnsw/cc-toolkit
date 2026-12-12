# Isolate host adapter discovery

> **Superseded in part (2026-11-22, issue #487).** An error that the
> safety script catches blocks the tool call in Claude Code and Codex too,
> not only in Antigravity. Read [Safety script errors](#safety-script-errors).
>
> **Superseded in part (2026-11-22, issue #535).** A failed log write after
> the safety script allows a tool call no longer blocks the call. Read
> [Log write errors](#log-write-errors).
>
> **Superseded in part (2026-12-01, issue #710).** An error of the git
> policy script blocks the tool call in Claude Code too, not only in Codex
> and Antigravity. Read [Git policy script errors](#git-policy-script-errors).
>
> **Superseded in part (2026-12-05, issue #886).** A helper module of the
> safety script that does not import blocks the tool call in Claude Code
> too. Read [Safety script import errors](#safety-script-import-errors).
>
> **Superseded in part (2026-12-11, issue #746).** Antigravity ignores
> nonzero hook exits. Read [Antigravity denials](#antigravity-denials).
>
> **Superseded in part (2026-12-12, issue #1077).** Only the squash
> reminder remains. Read [Git policy messages](#git-policy-messages).
>
> **Superseded in part (2026-12-12, issue #1078).** The safety guard runs
> only on shell tools and no longer logs allowed calls. Read
> [Tool-call logging](#tool-call-logging).
>
> **Superseded in part (2026-12-12, issue #1080).** All hosts now leave
> unmatched globs to zsh. Read [Shell diagnostics](#shell-diagnostics).

Core Hooks ships host-specific manifests and hook configurations alongside
shared scripts so each host can load its own installed copy independently.
Claude Code and Codex use their native plugin-root locators; neither adapter
searches another host's installation. The [Antigravity adapter](#antigravity-adapter)
follows the same rule. The Codex adapter has no fallback to
an executable on `PATH`. This keeps discovery independent of which other
agent tools happen to be installed.

The Codex hook configuration maps observable safety-hook failures to a
blocking result, and logging or notification failures to a warning with a
successful exit. This policy covers failures seen by the hook's shell
wrapper; it cannot cover the host failing to launch that shell or
terminating the entire hook. Claude Code retains its own hook configuration.
A native Grok Build adapter is deferred; shared-script tests cover its
payload format without guaranteeing host-level hook invocation.

The Codex safety and git policy commands pass `--host codex`. In this mode,
those scripts exit 3 for a block, and their wrappers change that status to 2
without the failure line, because `uv` also exits 2 when it cannot start a
script. Every other nonzero status of these two commands blocks with the
failure line. The wrappers keep the status in `rc`, because zsh reserves
`status` as a read-only variable
([#442](https://github.com/aeghnnsw/cc-toolkit/issues/442)).

See the [host-isolation design](https://github.com/aeghnnsw/cc-toolkit/blob/4be3c4bf74dd07eb08bde12da95f0c26f24980b6/docs/superpowers/specs/2026-08-18-core-hooks-codex-host-isolation-design.md)
and the [Codex adapter tests](../../core-hooks/tests/test_codex_host_adapter.py)
for the implementation boundaries and validation.

## Antigravity adapter

Added on 2026-11-21 for
[#430](https://github.com/aeghnnsw/cc-toolkit/issues/430).

Antigravity reads the Core Hooks configuration from a root `hooks.json`.
Antigravity runs each hook command from the plugin root, so the commands
name the shared scripts by paths relative to it, and the adapter searches no
other host's installation. Each command passes `--host antigravity`. In this
mode, the scripts read the Antigravity payload and write nothing to stdout.
A block reaches Antigravity as exit status 2 with the reason on stderr.
No script returns an `allow` decision, because `allow` skips the permission
checks of Antigravity. (These output rules are superseded. Read
[Antigravity denials](#antigravity-denials).)
Logs go under the Git top level of the payload `cwd`,
never under the plugin root or an inherited `CLAUDE_PROJECT_DIR`.

The wrappers apply the Codex failure policy: a safety or git policy hook
failure blocks, and a zsh trap, logging, or notification hook failure writes
a warning to stderr and exits 0. `uv` also exits 2 when it cannot start a
script. So the safety, git policy, and zsh trap scripts exit 3 for a block,
and their wrappers change that status to 2 without the failure line. An
Antigravity safety script error exits 1, so its wrapper blocks; in Claude
Code and Codex, a safety script error still allows the command. (Superseded
in part; read [Safety script errors](#safety-script-errors).) The wrappers
keep the status in `rc`, because zsh reserves `status` as a read-only
variable. (The PreToolUse exit and wrapper rules are superseded. Read
[Antigravity denials](#antigravity-denials).)

Antigravity has no Notification, SessionEnd, or SubagentStop event, and a
PreToolUse hook cannot warn without blocking. So the adapter drops the git
policy reminders and the branch-prefix message, and each zsh trap blocks.
(Superseded in part. Read [Git policy messages](#git-policy-messages).)
The adapter skips the unmatched-glob check. That check reads the files
before the command runs, so it can block a command that creates them
first. (Superseded. Read [Shell diagnostics](#shell-diagnostics).)
The adapter also skips the pipefail warning, which must not block a
command. No measured Antigravity contract changes the command, so the zsh
rewrite becomes a block that names the corrected command. See
[ADR 0006](0006-antigravity-plugin-layout.md#hook-failure-policy) and the
[Antigravity adapter tests](../../core-hooks/tests/test_antigravity_host_adapter.py).

## Safety script errors

Added on 2026-11-22 for
[#487](https://github.com/aeghnnsw/cc-toolkit/issues/487).

An error that the safety script catches blocks the tool call in Claude
Code, Codex, and Antigravity. Examples are unreadable input and a failed log
write. (Superseded in part: a failed log write after the script allows a
call lets the call run. The guard no longer writes that log. Read
[Tool-call logging](#tool-call-logging).) Where a
safety check cannot decide, it blocks, and an error is such a case. The
script writes the error and the host's way to turn off Core Hooks to stderr,
so that a bug in the guard does not leave the user with no way to run a
command. It exits 2 in Claude Code, which blocks on 2. In Codex and
Antigravity mode, it exits 1, and the wrapper blocks with the failure line.
(The output and exit status for Antigravity are superseded. Read
[Antigravity denials](#antigravity-denials).)

The script catches the errors after it starts. A failure before that, such
as an import error or a missing `uv`, gets no message from the script. The
Codex and Antigravity wrappers block it. The Claude Code configuration has
no wrapper, so Claude Code lets the tool call run unless the status is 2.
(Superseded in part: a helper module that does not import blocks on each
host; read [Safety script import errors](#safety-script-import-errors).)
The git policy script is unchanged: an error exits 1, so Codex and
Antigravity block, and Claude Code lets the tool call run. (Superseded in
part; read [Git policy script errors](#git-policy-script-errors).)

## Log write errors

Added on 2026-11-22 for
[#535](https://github.com/aeghnnsw/cc-toolkit/issues/535).

(Superseded by [Tool-call logging](#tool-call-logging).)
~~The safety script writes its log after it decides to allow a tool call.
When that write fails, the call runs. The script exits 0 with empty stdout
on each host and writes one warning line to stderr that names the error and
the log file. The log does not decide safety: the check has decided before
the write.~~ Before, a log folder that the script could not write blocked
every call that the script checks.

A call that the script blocks stays blocked; the script writes no log for
it. Every other error that the script catches still blocks, as
[Safety script errors](#safety-script-errors) records. The PostToolUse
logging script `post_tool_use.py` ignores a failed log write without a warning.

## Tool-call logging

The safety guard checks only shell tools. File tools supply no shell
command, so starting the guard adds delay and lets an import error
block a file operation.

Only `post_tool_use.py` logs tool calls. It appends one record to
`post_tool_use.jsonl` for each PostToolUse event. This covers shell and
file tools without a second write for calls the guard allows. The guard
still reports script errors in `hook_errors.log` when it can. A failure
to write that diagnostic does not change the block.

## Git policy script errors

An error that the git policy script catches blocks the tool call in Claude
Code, Codex, and Antigravity. After an error, the script cannot check the
call, so it cannot decide. A safety check that cannot decide blocks: it
fails closed, as the safety script does since
[#487](https://github.com/aeghnnsw/cc-toolkit/issues/487). Before this rule,
an error exited 1. Claude Code then ran the call with no git policy check.
One such check is the merge pin: `gh pr merge` must give
`--match-head-commit` a literal full head SHA. See
[#710](https://github.com/aeghnnsw/cc-toolkit/issues/710) and
[PR #715](https://github.com/aeghnnsw/cc-toolkit/pull/715).

When a check stops with an error, such as on input that is not JSON, the
script writes the error and the host's way to turn off Core Hooks to
stderr. It exits 2 in Claude Code, which blocks on 2. In Codex and
Antigravity mode, it exits 1, and the wrapper blocks with the failure line.
(The output and exit status for Antigravity are superseded. Read
[Antigravity denials](#antigravity-denials).)
When a helper module does not import, the script writes only the error and
exits 2, which blocks on each host.

A failure before the script starts, such as a missing `uv`, gets no message
from the script. The Codex and Antigravity wrappers block it. The Claude
Code configuration has no wrapper, so Claude Code lets the tool call run
unless the status is 2.

## Safety script import errors

When a helper module of the safety script does not import, the script
blocks the tool call in Claude Code, Codex, and Antigravity. The checks of
the safety script are in helper modules, so without one the script cannot
check the call. A safety check that cannot decide blocks: it fails closed,
as the git policy script does when its helper modules do not import.

The script writes the error on one `BLOCKED:` line and exits 2. Claude Code
blocks on 2, and the Codex and Antigravity wrappers block on each status
other than 0. The message does not name the host's way to turn off Core
Hooks, because that text is in a helper module.

A failure before the script starts, such as a missing `uv`, still gets no
message from the script. The Codex and Antigravity wrappers block it, and
Claude Code lets the tool call run.

## Antigravity denials

Antigravity ignores a nonzero hook exit. See the
[PreToolUse decision](0006-antigravity-plugin-layout.md#pretooluse-decision).
The safety, git policy and zsh trap scripts return a JSON denial on stdout
and exit 0 for a block. The reason includes the corrected command for a
zsh trap when the hook can supply one. A caught safety or git policy error
includes the error and the steps to disable the plugin in the reason.

The PreToolUse wrappers forward stdout only on success. A failed script
can leave partial output that would corrupt a denial. On any nonzero exit,
the safety and git policy wrappers use the shell's `printf` to return a JSON
denial with the exit status and exit 0. This works even when `uv` cannot
start. A zsh trap script failure still gives a warning on stderr and exits
0. A successful check that permits a call leaves stdout empty.

## Git policy messages

The Git policy hook allows clean contributions and valid branch creations
silently. Its blocks already explain violations. Claude Code and Codex
still recommend squash for a merge without it, because a project can
allow other merge methods. Antigravity skips this reminder because a
warning would block the merge.

## Shell diagnostics

The zsh trap hook leaves unmatched globs, zero counts for `head`, GNU
options for `cat`, and a missing `timeout` command to the shell and tools
on every host. They report these errors directly. A warning would repeat
the diagnostic and can be wrong when an earlier command creates a file.
