# Limit the safety guard to mistakes of a cooperative agent

The core-hooks safety guard reads the text of a shell command before it
runs. It blocks a dangerous `rm` and a command that prints every environment
variable. The git policy hook and the zsh trap hook read the same text for
git policy and zsh traps.

A check that reads command text is a denylist. bash and zsh give many ways
to write one command, and a reviewer can always find one more. The user
decided the threat model on 2026-11-22, in a comment on
[#479](https://github.com/aeghnnsw/cc-toolkit/issues/479): "the safety
guard defends against commands that an agent runs by mistake. It is not a
sandbox against an agent that tries to get around it." No shipped file
recorded it. Later rules put forms that hide a command back in scope: the
matt-automode review of a safety check tried "a hidden or wrapped command"
([#708](https://github.com/aeghnnsw/cc-toolkit/issues/708)), and the guard
blocks a command that it cannot read
([#710](https://github.com/aeghnnsw/cc-toolkit/issues/710)). From
2026-12-04 to 2026-12-05, 33 of 35 new guard issues came from the fix run
of another guard issue. By design, the guard also allows programs that reach
the same result, such as `bash cleanup.sh`, `python3 -c` code,
`find / -delete`, and `git clean -fdx`. So no fix of its shell reading makes
it a boundary.

Decisions:

1. **Mistakes, not a sandbox.** The safety guard, the git policy hook, and
   the zsh trap hook defend against commands that a cooperative agent runs
   by mistake. They are not a sandbox against an agent that hides a command
   on purpose.
2. **The test for scope.** A form is in scope only when both statements are
   true:
   - A cooperative agent writes the form in plain words to do its task. The
     real-command log of the hooks, or a session transcript, is the
     evidence.
   - A real shell then runs an action that the hook must block.
3. **Hiding forms are out of scope.** A form that only hides a command is
   out of scope. Examples: a variable that holds an option word, an alias
   that renames `rm`, a quote that moves the end of a heredoc, and a `((`
   that the shells read as two subshells.
4. **One corpus file.**
   [core-hooks/tests/out_of_scope_forms.json](../../core-hooks/tests/out_of_scope_forms.json)
   lists the known out-of-scope forms. Each entry has the issue, the
   command, the result "out of scope", and the reason. A new out-of-scope
   form becomes one entry there. It does not become an issue: its entry
   names the issue whose work found it. The test of the file checks only
   the form of each entry, not a decision of a hook.
   The file is in the tests folder, so it is not shipped content, and a new
   entry needs no plugin version.

Statement 5 is not decided. It would say that the guard does not block a
command only because it cannot read a part of it, and blocks only when the
text that it can read names a blocked action. It changes the rule of #710.
A later issue decides it after
[#886](https://github.com/aeghnnsw/cc-toolkit/issues/886) merges. That issue
also checks the fail-closed rule of the matt-automode spec phase against its
decision. Until then, the guard keeps the #710 rule: it blocks a command
that it cannot read.

Consequences:

- The issues of the corpus forms close as not planned, with a link to this
  ADR.
- The spec of a guard change cites this ADR as its threat model. Its review
  tries only inputs inside the threat model, and opens no issue for an input
  outside it, as phases 2 and 5 of the matt-automode rules say.
- The guard still misses a hidden command. This is accepted, because the
  guard already allows programs that reach the same result.
- A defense against a hostile agent needs a host control, such as the OS
  sandbox or the permission mode of the host. A user who runs an agent
  without such a control has no defense against a hostile agent.

Rejected alternatives:

- **Fail closed on a small grammar.** The guard of b57d87c already fails
  closed on a part of the shell grammar. In a replay of 84,517 real commands
  that ran without harm, it blocked 2.9% of them. The programs that reach
  the same result stay allowed, so a guard of this kind is still no
  boundary.
- **A parser package, or the shell as the parser.** It breaks the
  standard-library rule of Core Hooks, and no parser knows the value of a
  variable or the content of a script file.
