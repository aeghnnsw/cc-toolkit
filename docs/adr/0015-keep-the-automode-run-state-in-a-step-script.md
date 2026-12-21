# Keep the state of an automode run in a step script

> **Superseded in part (2026-12-03, issue #754).** The first hook slice
> guards the merge with a verify gate, which decision 6 did not plan. Each
> gate of the hook has a mode in a tracked file, and starts in observe mode.
> Read [ADR 0016](0016-gate-the-automode-merge-on-a-verify-run.md).
>
> **Superseded in part (2026-12-03, issue #766).** `status` also prints the
> fixed steps of the current phase, not only a pointer to the skill. Read
> [Steps of the current phase](#steps-of-the-current-phase).
>
> **Superseded in part (2026-12-03, issue #773).** The phase text leaves the
> skill copies for one phase rules file, which each view of the script prints,
> and matt-automode serves a GitHub tracker only. Read
> [Rules of each phase](#rules-of-each-phase).
>
> **Superseded in part (2026-12-04, issue #851).** Phase 5 has an attested
> record, the merge needs a merge permit of the script on each host, and a
> ticket can stop without a merge. Read
> [Phase 5, the merge permit, and stopped tickets](#phase-5-the-merge-permit-and-stopped-tickets).

matt-automode held its phase order, its gates, and its position only as text
in three skill copies. In 35 recorded failures, runs started coding before
the spec existed, passed a phase that they did not run, merged a head with no
review record, repeated the review, and lost their position after a context
summary. One script, `phase_gate.py`, gated one transition, and only when the
agent ran it
([#752](https://github.com/aeghnnsw/cc-toolkit/issues/752)).

The user decided on 2026-12-03, through an approval relay:

1. The first slice is the run state, the `status` view, and the phase 4
   gate, as a script with no hook (slice A).
2. The agent cannot override a blocked merge. For each other guarded
   command, the agent can record an override with a reason. No block lifts
   by itself after repeated tries. This rule is for the later hook slices.
3. In a judgment phase (phases 1 to 3), the agent states that the phase is
   complete and points to its evidence, and a script checks only the
   structure of the evidence. No separate grader checks it by default.

Decisions:

1. **The script owns the run state.** `matt_automode.py` keeps the state in
   `automode.json` in the planning folder of the working tree, with an event
   history and a lock, as ADR 0008 does for the lead state. The state
   changes only through the script's commands.
2. **A fact is read where it lives.** The script reads a fact that Git or
   GitHub holds at each check, and the read value wins over a stored value.
   The state stores only what nothing else holds: attested facts, the
   comparison commit, and, in later slices, the counts of reviews and fixes
   and the waiting items. When the script cannot read a fact, it refuses.
3. **Checked and attested facts are different records.** A checked fact
   comes from a script. An attested fact is the agent's statement with a
   pointer to its evidence. An attested fact passes a judgment phase: the
   script checks only the structure of its evidence. (Superseded in part on
   2026-12-04 by #851: an attested fact also records the reviewed head of
   phase 5 and the stop of a ticket. Read
   [Phase 5, the merge permit, and stopped tickets](#phase-5-the-merge-permit-and-stopped-tickets).)
4. **`status` computes the next action.** It prints each phase record, each
   ticket, the paths of the records, one `Current:` line, and one `Next:`
   line with the command to run. The lead script prints fixed step text;
   this script holds a pointer, because the order of the phases is the rule
   that it enforces. (Superseded in part on 2026-12-03 by #766: the script
   also prints the steps of the current phase. Read
   [Steps of the current phase](#steps-of-the-current-phase). Superseded in
   part on 2026-12-03 by #773: each view also prints the phase rules of the
   current position. Read [Rules of each phase](#rules-of-each-phase).)
5. **`ticket start` is the phase 4 gate.** It needs the records of phases 1
   to 3, and runs the checks of `phase_gate.py` by import. It records the
   comparison commit.
6. **The script comes first, and the hook comes later.** Slice A has no
   hook. Later slices add phases 5 to 8 to the script, and the script then
   prints the merge command with the full head SHA. A session-checked
   dev-skills hook then guards a few commands (the merge, the PR creation,
   the commit, and the close of a ticket) against the run state, with an
   accept rule of exact command forms, and with the override rule of the
   user's decision 2. The core-hooks merge hook keeps its own rules, and a
   merge passes both. (Superseded in part on 2026-12-03 by #754: the first
   hook slice guards the merge with a verify gate, and each gate has a mode
   that starts in observe. Read
   [ADR 0016](0016-gate-the-automode-merge-on-a-verify-run.md).)

## Considered options

- **Text rules only.** The phase gate was text first, failed, and became
  `phase_gate.py` (#458).
- **A stored state only, as the lead state.** A stored "merged" can differ
  from GitHub. The lead script asks GitHub for `task merged` only when the
  lead gives no commit (#1159).
- **No state, hooks only.** A merge hook can read the review from GitHub, but
  nothing then shows the position, and phases 1 to 5 have no gate.
- **An allowlist hook, as the lead hook.** An automode run does all of its
  work itself, so no list of allowed commands is possible.
- **The gate in core-hooks.** core-hooks would then read the state of a
  dev-skills skill.
- **A Stop hook that blocks the end of a turn.** No recorded run ended too
  early, and ADR 0005 rejected the cost of one more turn at each stop.
- **A block that lifts after repeated tries.** An agent that repeats a
  blocked command would pass the gate with no reason on record.
- **A separate grader for each judgment phase.** It costs one more agent run
  at each of phases 1 to 3, and no script can decide whether its result is
  true. It stays a later, separate decision.

## Consequences

- The run state is lost when its worktree is removed before `finish`.
- `pass spec`, `pass tickets`, and `ticket start` read GitHub, and `status`
  reads it once the spec has a record. Without `gh`, a check that reads
  GitHub cannot decide, and the command refuses; `status` still prints the
  stored records, and its `Next:` line says that it cannot decide.
- The gates stop a mistaken agent, not a hostile one. With no hook, an agent
  that does not run the script meets no gate, as with `phase_gate.py`
  before.
- The script is for a GitHub tracker. With another tracker, the skill keeps
  its text rules. (Superseded on 2026-12-03 by #773: matt-automode serves a
  GitHub tracker only, and with another tracker the agent reports a blocker.
  Read [Rules of each phase](#rules-of-each-phase).)
- The text tests of the skill lose the assertions for the sentences that
  leave the skill, and gain tests that run the script.

## Steps of the current phase

The user decided on 2026-12-03 that `status` prints the steps of the current
phase ([#766](https://github.com/aeghnnsw/cc-toolkit/issues/766)). With only
a pointer, the agent needed the text of the skill for the work of each phase,
and it can lose that text after a context summary. In phase 1, it learned the
form of the research file only from a refusal of `pass grilling`.

- The script keeps one fixed step text for each position of a run: phase 1,
  2, or 3, phase 4 of a planned ticket, phases 4 to 6 of a ticket in
  implementation, and phases 7 and 8. Each view prints the steps of the
  current position after the `Current:` line; the `Next:` line stays last.
- Each step says what to do, the skill to load, the file to write with its
  form, and the condition to leave the position. The script fills in the
  facts that it knows, such as the research file, the comparison commit, and
  the merged PRs. The text is the same for each host.
- The steps print at each call. A short block at each call costs less than a
  lost step after a context summary, the case that the steps are for.
- A rule that needs judgment, such as which review findings block, stays in
  the skill, and the step names the phase that gives it. The skill copies
  keep the other phase text, because a run with a tracker other than GitHub
  has no step script. They lose only the description of the `FAIL` lines of
  the phase 4 gate and the procedure that sets aside changes from before the
  gate. The refusal of `ticket start` now gives that procedure. (Superseded
  on 2026-12-03 by #773: the judgment rules and the other phase text move to
  the phase rules, and the step names the phase rules that the view prints.
  Read [Rules of each phase](#rules-of-each-phase).)
- The script still records no phase 5 or 6, so one block gives the steps of
  phases 4 to 6.

## Rules of each phase

The user decided on 2026-12-03
([#773](https://github.com/aeghnnsw/cc-toolkit/issues/773)): the
instructions go into the step script and the hook, and the skill holds only
brief instructions. All phase text moves to the step script word for word,
and no rule of the review or of the retrospective changes. The script prints
the rules of the current phase, and one command prints the rules of any
phase without a run, because a leader runs only the retrospective.
matt-automode serves a GitHub tracker only. A test fails when the body of a
skill copy exceeds 500 words. After a compaction, Claude Code attaches only
the first 5,000 tokens of a skill again, and the skill had about 3,400
words, so its end, with the retrospective and the finish rules, was lost.

- The phase rules are one Markdown file of the plugin,
  `references/matt-automode-rules.md`, for the three hosts. Each level 2
  heading starts a part: a phase, or a part that serves several phases (plan
  and decide, phases and completion checks, the automode hook, when work
  changes or waits, sub-agent briefs, and finish). Each view prints the
  phases and completion checks, which hold the rules for each phase. The script replaces `<plugin-root>` in the text with
  the root of the installed plugin. One file keeps one text; the three skill
  copies had kept three.
- The three sentences that differed by host stay in the one text: the
  sentence of the other hosts, then the Antigravity sentence, which starts
  with "In Antigravity,".
- Each view prints the parts of the current position before its `Current:`
  line, at each call, not a pointer to them. The move is for the case of a
  context summary, and the hook reminds the agent to run `status` after a
  compaction; a pointer to a second command adds a step that the agent can
  skip. The rules of phases 4 to 6, the largest position, have about 1,460
  words.
- `rules <part>` prints any part by its key or phase number, without a run
  and outside a Git working tree. The close-out step of the project lead
  names it for the retrospective.
- A test limits each part to 800 words and the rules of one view to 1,500
  words, beside the limit of 500 words for the body of a skill copy.
- The move changes no rule. It changes only the plugin-root paths, the links
  relative to the skill folder, which become skill names, the words that
  pointed to another place in the skill, the host sentences above, and the
  text that served only another tracker, which it removes.
- The skill copies keep what the mode delegates, how to load the other
  skills, the GitHub-only rule, and the commands `init`, `status`, and
  `rules`.

## Phase 5, the merge permit, and stopped tickets

The user decided on 2026-12-04, through an approval relay, that the script
gates phases 5 and 6 on each host ([#851](https://github.com/aeghnnsw/cc-toolkit/issues/851)). The automode hook runs in
Claude Code only (ADR 0016), so in Codex a run had no gate after
`ticket start`, and no check of the PR checks before a merge.

1. **A command of the script gives the merge permit.** `ticket permit <N>
   --pr <PR>` checks the gates of the merge of one ticket and prints
   `gh pr merge <PR> --match-head-commit <full SHA>` with the merge method
   of the repository. It runs no merge, so the hooks see the merge, and
   decision 6 holds. It is the same command in Claude Code, Codex, and
   Antigravity.
2. **Phase 5 has an attested record.** `pass review <N> --head <SHA>
   --record <file>` records the head that the full review covers and the
   review record file. The script checks only the structure: the head is a
   full SHA of a commit after the comparison commit, not the comparison
   commit itself, and the file names the
   comparison commit and the head by full SHA. A second `pass review` for
   the ticket is refused. Attested facts now serve phase 5, not only phases
   1 to 3.
3. **The permit reads its facts on GitHub.** It is refused unless the
   ticket has its `ticket start` record and its phase 5 record, the PR is
   open and its body names the ticket, the last commit of the PR is the
   head, the check rollup of the head passed or the head has no check, a
   review of the PR at that head names the comparison commit and the
   reviewed head by full SHA. In the work tree of the ticket, the head must
   not change the gate settings file since its merge base with the default
   branch; Git compares without renames, as in the hook, so a renamed
   settings file counts as a change. The script stores each permit: the
   time, ticket, PR, head, and merge command, and the `Next:` line gives that
   command.
4. **A ticket can stop without a merge.** `ticket stop <N> --reason <text>`
   records the stop of a planned ticket or a ticket in progress, as an
   attested fact. `finish` is refused while a ticket of the run is open, has
   no merged PR, and has no stop record. `ticket start` on a stopped ticket
   starts it again, with a new comparison commit, and removes the stop and
   the phase 5 record. `status` and `finish` list each stopped ticket with
   its reason. A ticket whose blocker stopped needs its own stop record.

Considered options: the automode hook in Codex (it needs the owner model of
#672, a live Codex test, and a second T3 merge tool name, and Codex has no
event when a skill loads); the check of the PR checks in core-hooks;
required status checks on `master`; and a script that runs the merge, which
neither hook would see. The second and third can come later beside the
permit.

Consequences:

- In Codex and Antigravity, the permit is a gate only when the agent runs
  it, as `ticket start` is. A direct `gh pr merge` in Codex gets no check.
- A Codex session that loads the skill and never runs `init` meets no gate,
  and nothing tells it so. Codex 0.173 has no event when a skill loads.
- `finish` reads GitHub, so without `gh` it cannot decide and refuses. A
  stricter `finish` keeps more runs open; a run that never runs `finish` is
  not affected.
- The permit reads the files of the head in the local work tree, so the
  head must be there. Like the hook, it compares the head with the default
  branch, not with the base of the PR.
- The permit accepts the ticket as `#N`, or as `owner/name#N` of the
  repository of the PR, at the start of the body or after a space or an
  opening parenthesis. A reference to another repository or a fragment of
  a URL does not name the ticket.
