# Require a project system list for remote jobs

One login can serve several projects with different permissions. A working
login or an old job script cannot tell an agent which account to charge.

The `setup` command will use a script to identify the project, validate
its list and save it. The list names the permitted systems and the
accounts for each system that needs a project code. Every agent can read
it without a project lead. As with
[provider tiers](0008-keep-project-lead-state-in-a-cli.md#tiers-for-each-project),
the project's worktrees share the list. A new project needs its own list
before the skill can select a remote system. It inherits no permissions.

When a project uses EXX, setup asks the user for the signup link. Store
it with the user's project list outside the repository. Keep the link
out of shared instructions, examples and reports.

Setup can offer to add a reminder to the project's agent instructions,
such as `AGENTS.md`. The user must approve that edit separately. The
reminder tells agents when to load the skill and keeps account details
private.

Before submission, the script reads the list again and checks the selected
system and account. This catches changes to the list since planning.
The site must still allow access. Existing
[job limits](0022-ask-the-user-only-before-jobs-longer-than-24-hours.md#d2-job-limits-in-place-of-grants)
still apply. The list gives no permission to cancel a job.
