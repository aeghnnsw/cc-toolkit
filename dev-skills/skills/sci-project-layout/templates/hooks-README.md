# Hooks

This folder holds the hooks of this project. A hook is the project's own
entry point that a tool runs on an event, such as a Git commit or an
agent's tool call. The project layout is in `docs/agents/layout.md`.

Set up added only this README, and it connects no hook. To use a hook,
review it, then connect it yourself in the settings of Git, of an agent
host, or of CI.

## Rules

1. **Hook and check.** A hook only starts a check. The check is a script
   in `scripts/`, such as `scripts/check_file_sizes.py`, with its logic in
   `src/myproj/`. The project runs the same check by itself and in CI,
   with no hook.
2. **Names.** Name a hook in lowercase kebab-case for what it does, with
   its extension: `check-file-sizes.sh`. Do not name it for its event,
   such as `pre-commit`: one event can run several hooks, and when Git's
   hooks path is this folder, Git runs an executable file with an event
   name by itself. Do not rename a hook, because settings call it by its
   path.
3. **Entries.** In the commit that adds a hook, add its entry under Hooks
   below. In the commit that deletes a hook, delete its entry.
4. **Failure.** The entry says what the hook does when its check fails,
   and when the check cannot run, for example because a tool is missing:
   block the event, or allow it with a warning.

## Hooks

<!-- One entry for each hook, in this form:

### check-file-sizes.sh

- Purpose: what the hook checks, and the script in scripts/ that it runs.
- Event: the tool and the event that run it, such as a Git pre-commit.
- Inputs: the arguments, standard input, environment variables, and files
  that it reads.
- On failure: what it does when its check fails, and when the check cannot
  run: block the event, or allow it with a warning.
-->
