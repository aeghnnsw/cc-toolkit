---
name: matt-automode
description: Run the Matt planning-to-merge workflow with code review and a navigation retrospective when the user delegates a task fully to the agent without human checkpoints. Requires Matt Pocock's skills plugin.
---

# Matt Automode

This mode delegates design decisions, issue publication, implementation, review,
PR merge, issue closure, cleanup, and retro within the user's task scope.
Make routine decisions from evidence and continue without human checkpoints.
Respect tool permissions and repository protections.

**If grilling is complete, skip it.** Use the agreed decisions in the available
context. Do not repeat grilling for those decisions unless phase 2 reopens
phase 1.

## Load skills as needed

This invocation covers the skills needed for the active phases that the step
script prints. Load them when reached, including their referenced
instructions. Skip skills for completed phases.

In Codex, open listed skills' `SKILL.md` files. If the skill list omits one,
resolve its path and read its `SKILL.md`:

```bash
python3 "<plugin-root>/scripts/resolve_skill.py" --host codex --model-invoked \
  mattpocock-skills:tdd mattpocock-skills:code-review mattpocock-skills:pr
```
`<plugin-root>` is this plugin's root, two levels above the skill folder.

Pass only the skills needed now. Use the same resolver for nested skills.
Report a missing required skill or tracker configuration as a blocker. When
the resolver exits with status 3 because a skill is user-invoked, also report
a blocker, and use no other workflow for that skill.

## Run the step script

matt-automode serves a GitHub tracker only. With another tracker, report a
blocker, and start no phase.

The step script keeps the run state of the automode run, and it prints the
phase rules and the steps of the current phase. Run each of its commands from
the checkout where the session started:

1. Run `python3 "<plugin-root>/scripts/matt_automode.py" init <slug>` once.
2. Run `python3 "<plugin-root>/scripts/matt_automode.py" status` first, after each
   context summary, and when the next action is unclear.
3. Follow the phase rules and do the steps that `status` prints, and do what
   its `Next:` line says.

To read the phase rules without a run, as when a leader runs only the
retrospective, run `python3 "<plugin-root>/scripts/matt_automode.py" rules <part>`,
such as `rules retro`. `rules` alone lists the parts.
