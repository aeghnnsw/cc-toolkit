# Hooks

This folder holds the hooks of this project. A hook is the project's own
entry point for a check on an event, such as a Git commit or an agent's
tool call. The project layout is in `docs/agents/layout.md`.

No tool reads this folder by default. The layout set-up step added only
this README to this folder and connected no hook. A person reviews each
hook, and then connects it to its event.

Section 11 of `docs/agents/layout-notes.md` says how to connect a hook. It
also says where a guard goes. A guard is a hook that blocks an unsafe
action, such as an agent's shell command. It goes outside this folder,
where a sandboxed agent cannot write.

## Rules

1. **Hook and check.** A hook only starts a check. The check is a script
   in `scripts/`, such as `scripts/check_file_sizes.py`, with its logic in
   `src/myproj/`. The project runs the same check by itself and in CI,
   with no hook.
2. **Names.** Name a hook in lowercase kebab-case for what it does, with
   its extension: `check-file-sizes.sh`. Do not name it for its event,
   such as `pre-commit`, because one event can run several hooks. Keep
   the name of a hook in this folder, because other files name the hook
   by its path.
3. **Entries.** In the commit that adds a hook to this folder, add its
   entry under Hooks below. In the commit that deletes a hook, delete its
   entry.
4. **Failure.** The entry says what the hook does when its check fails,
   and when the check cannot run, for example because a tool is missing:
   block the event, or allow it with a warning.

## Hooks

<!-- One entry for each hook, in this form:

### check-file-sizes.sh

- Purpose: what the hook checks, and the script in scripts/ that it runs.
- Event: the tool and the event that run it, such as a Git commit.
- Inputs: the arguments, standard input, environment variables, and files
  that it reads.
- On failure: what it does when its check fails, and when the check cannot
  run: block the event, or allow it with a warning.
-->
