# Review Guidelines skill

Spec of [issue #964](https://github.com/aeghnnsw/cc-toolkit/issues/964). The
skill is not built yet; [Later issues](#later-issues) splits the build. Terms
such as review rule, pointer section, comparison commit, and blocking finding
are defined in [GLOSSARY.md](../../GLOSSARY.md#review-language).

## Problem

A project has no single place for the review rules that need judgment: what
the reviewer flags, at what severity, and what it does not report. The hosts
read these rules from different files (see [Host facts](#host-facts)).
cc-toolkit has no skill that helps a project write and change these rules.

## Decisions

The user accepted these decisions on 2026-12-05, after research:

1. A Review Guidelines skill is the first skill to specify. A Project Hooks
   skill is not built now.
2. The root `REVIEW.md` is the single source of a project's review rules.
   `AGENTS.md` gets a pointer section that points to `REVIEW.md`. A test
   shows whether Codex follows the pointer before the skill relies on it.
   [The Codex pointer](#the-codex-pointer) records the test: the skill relies
   on the pointer on no Codex surface. The repository owner chooses the
   Codex bridge: the way that a Codex review gets the rules of `REVIEW.md`.
3. matt-automode phase 5 reads `REVIEW.md` at the comparison commit, as a
   later change ([#965](https://github.com/aeghnnsw/cc-toolkit/issues/965)).

## Host facts

Read on 2026-12-13. Installed versions: Claude Code 2.1.346, codex-cli
0.177.1.

| Host and surface | What it reads | Which copy | Source |
| --- | --- | --- | --- |
| Claude Code, managed Code Review | The root `REVIEW.md`, and folder files on a protected branch | The base or default branch, "never from the pull request's own changes" | [code-review](https://code.claude.com/docs/en/code-review), [code-review-customize](https://code.claude.com/docs/en/code-review-customize) |
| Claude Code, local `/code-review` | The root `REVIEW.md` (2.1.333 or later), and folder files with committed changes (2.1.334 or later) | The default branch of the `origin` remote, "as of your last fetch" | [code-review-local](https://code.claude.com/docs/en/code-review-local), Claude Code CHANGELOG 2.1.333 to 2.1.341; the 2.1.346 binary holds "Followed REVIEW.md from the default branch at" |
| Codex, GitHub review | A `## Code Review Rules` section in the `AGENTS.md` closest to the code. It flags only P0 and P1 issues | Not documented | [Codex GitHub integration](https://learn.chatgpt.com/codex/third-party/github), [AGENTS.md](https://learn.chatgpt.com/codex/agent-configuration/agents-md) |
| Codex, CLI `codex review` | Not documented. The test run read `REVIEW.md` with and without the pointer | The checked-out tree (inferred) | [The Codex pointer](#the-codex-pointer); the codex-cli 0.177.1 binary holds no `REVIEW.md` and no `Code Review Rules` string |
| Antigravity | Not checked | Not checked | None |

**The Claude Code local review page and the CHANGELOG disagreed.** On
2026-12-05 and 2026-12-06 the
[local review page](https://code.claude.com/docs/en/code-review-local) said of
`/code-review`: "It doesn't read `REVIEW.md`." The customize page said the
same. The CHANGELOG of 2.1.333 says "local reviews now follow the root
REVIEW.md on your repository's default branch", and the 2.1.337 binary held
the string above. On 2026-12-13 both pages agree with the CHANGELOG. The
support is recent, so this spec names it as a risk.

**`/eval-builder`.** Claude Code 2.1.346 documents and ships a bundled
[`/eval-builder`](https://code.claude.com/docs/en/eval-builder) command, in
public beta. It builds a test set of past pull requests that brought in a
bug, and of healthy ones. It runs `/code-review` on the set and gives two
scores, Recall and Noise, before and after a root `REVIEW.md` change. The
docs advise at least 20 pull requests that brought in a bug. It needs a
Claude subscription and telemetry left on. It counts toward usage, and it
shows the run count and the cost limit before each run. Its scores are for
the local `/code-review`, not for the managed service or Codex.

## Contents of REVIEW.md

`REVIEW.md` is a short file at the repository root. The code owners write it.
It holds three kinds of content:

- **Review rules.** A review rule says what to flag in a change. It needs
  context or judgment. A rule that a program can decide stays only until it
  moves to a check, as [One home for each rule](#one-home-for-each-rule)
  says.
- **A severity for each rule.** Important, Nit, or Pre-existing, the levels
  that Claude Code uses. Under #965, a broken Important rule is a broken
  cited rule, which blocks the matt-automode merge, and a Nit or
  Pre-existing finding does not block. Codex GitHub review reports only P0
  and P1 issues, so a Nit rule does not reach it.
- **A "Do not report" list.** It names each check that tools and CI already
  run, so that the review does not repeat them.

Example for a scientific project:

```markdown
# Review rules

## Important

- When a change alters a dataset version, the experiment README says why.
- A new analysis step writes its results to its own run folder, not over the
  results of an earlier run.

## Nit

- A plot label names the unit of each axis.

## Do not report

- Formatting and lint: CI runs the formatter and the linter.
- File names and folder placement: CI runs the layout check.
```

Keep project context that every agent needs in `CLAUDE.md` or `AGENTS.md`.
Keep `REVIEW.md` for rules that only a review applies. The Claude Code limit
for folder files is 150,000 bytes; a short file stays far below it.

## One home for each rule

A rule lives in a check or in `REVIEW.md`, never in both.

1. A rule that a program can decide the same way each time, and that recurs
   in at least two pull requests, is a candidate for a check.
2. The skill names the candidate and its pull requests to the code owners.
   It writes no check.
3. After a code owner approves and a check takes the rule, the rule's line
   leaves `REVIEW.md`, and the "Do not report" list names the check.

A rule that needs judgment stays in `REVIEW.md`, even when it recurs.

## Change flow

1. A pull request proposes the change to `REVIEW.md`.
2. The rules of the default branch stay in force for that pull request.
   Claude Code does this itself: both reviews read `REVIEW.md` from the
   default branch. matt-automode does it after #965. Codex does not document
   which copy it reads, so a Codex review of the pull request can apply the
   proposed rules. The skill tells the code owners so, and the rules of the
   default branch decide.
3. The proposal lists the rules that the change adds and removes. It shows
   how the old and the new file do on a set of past pull requests:
   - In Claude Code, when the project has enough past bugs for it, the
     skill uses `/eval-builder`, and shows its Recall and Noise scores for
     the old and the new file.
   - Otherwise, the set is each pull request that motivated the change, and
     the 3 most recent merged pull requests that touch the paths that the
     rule covers. The proposal shows the findings of the old and the new
     file on this set, apart.
4. A code owner approves the change: `CODEOWNERS` names the owners of
   `REVIEW.md`, and the owner merges.

A review run that counts toward usage outside the current session, such as
an `/eval-builder` run or a run of another host, needs the user's yes first,
with the run count and a cost limit.

**In cc-toolkit.** The repository has no `CODEOWNERS`, and agents open and
merge the pull requests from the repository owner's account, so a GitHub
code-owner rule cannot stop a merge. Step 4 takes the form of the merge
question proposal in [Related work](#related-work): the agent asks the
repository owner one merge question for the pull request, and merges only
after the owner's yes.

## The Codex pointer

The pointer section that the test used:

```markdown
## Code Review Rules

Follow the review rules in [REVIEW.md](REVIEW.md). This section holds no rule of its own.
```

### Test

Run on 2026-12-13 with codex-cli 0.177.1, model `gpt-6.3-astra`, reasoning
effort high, logged in with ChatGPT.

Setup, in two new Git repositories in a temporary folder, `pointer` and
`control`:

- `REVIEW.md` holds one marker rule, the same in both: "Report each new
  function whose name does not start with `lab_` as Important."
- `AGENTS.md` holds one line of project context. In `pointer` only, it also
  holds the pointer section above.
- `main` holds `celsius_to_kelvin`. The branch `feat-fahrenheit` adds
  `fahrenheit_to_celsius`, which is correct code and breaks only the marker
  rule. No code uses `lab_`.

The command, run once, outside the agent sandbox:

```text
cd /tmp/claude-501/codex-pointer-test/pointer && codex review --base main > ../out/pointer.txt 2>&1; cd /tmp/claude-501/codex-pointer-test/control && codex review --base main > ../out/control.txt 2>&1
```

Each part runs `codex review --base main` in one repository: it reviews the
changes of `feat-fahrenheit` against `main`.

| Surface | Pointer run | Control run |
| --- | --- | --- |
| CLI `codex review` | Reported "[P1] Prefix the new conversion function with `lab_`", citing `REVIEW.md:5`. Its first command read `AGENTS.md` and `REVIEW.md` | Reported "[P2] Prefix the new conversion function with `lab_`", citing `REVIEW.md:5`. It read `REVIEW.md` in its second command, after `ls -la` listed it |
| GitHub review | Not tested: it needs a GitHub repository with Codex cloud review turned on | Not tested |
| Interactive `/review` | Not tested: it cannot be scripted | Not tested |

Both runs also loaded a code-review skill from a plugin that this Codex
install has. That skill tells the reviewer to find each file that documents
how code should be written. A Codex install without that plugin was not
tested.

**Result.** The control run also reported the marker finding, so the test
does not show that Codex needs the pointer. The skill relies on the pointer
on no Codex surface. One difference: the pointer run gave P1, and the control
run gave P2. Codex GitHub review reports only P0 and P1, so on GitHub the
pointer can decide whether a finding shows. One run of each does not show
that this difference holds.

The choice of the Codex bridge goes back to the repository owner, as a
decision of [Later issues](#later-issues).

## Scope of the skill

On request, the skill writes and changes `REVIEW.md` and the Codex bridge
that the owner chooses. It writes no hook, CI workflow, or host setting.

User stories:

1. As a code owner of a scientific project, I ask the skill to write a
   first `REVIEW.md`, and it drafts judgment rules with a severity each and
   a "Do not report" list from the checks that the project runs.
2. As a code owner, I ask the skill to add, change, or remove a rule, and it
   prepares a pull request with the evidence of
   [Change flow](#change-flow), step 3.
3. As a code owner, I ask the skill to check `REVIEW.md`, and it names each
   rule that a check already covers, each rule with no severity, and each
   candidate for a check under [One home for each rule](#one-home-for-each-rule).
4. As a Codex user, I get the rules of `REVIEW.md` in a Codex review,
   through the bridge that the owner chooses.
5. As a code owner, I see what the skill will write before it writes it.

Implementation decisions. This spec makes these choices, and the evidence
set of [Change flow](#change-flow) step 3. The owner did not decide them,
and each one is easy to change before the build:

- The skill is `dev-skills:review-guidelines`, with a Claude Code, a Codex,
  and an Antigravity copy.
- The first version writes only the root `REVIEW.md`. It leaves folder
  `REVIEW.md` files as they are. A folder file needs its own Codex test
  first.
- The skill does not claim that Codex follows a pointer section.
- When the bridge writes to `AGENTS.md`, and `AGENTS.md` is a symbolic link
  to `CLAUDE.md`, as in cc-toolkit, the text also lands in `CLAUDE.md`. The
  skill names the link and asks before it writes.

Testing decisions for the build:

- Seams: the existing root tests of a new skill (host copies, README catalog,
  skill links, shell blocks), and one scenario run in a throwaway
  repository. No new test module.
- The scenario: the skill writes a `REVIEW.md` with a marker rule; a change
  breaks the rule; the local Claude Code review reports the marker finding.
  When the bridge writes to `AGENTS.md`, the scenario also runs a Codex review
  with and without the bridge, as in [Test](#test).

## Cost

A new skill costs, as
[Skills for more than one host](../../CONTRIBUTING.md#skills-for-more-than-one-host)
says:

- three host copies;
- the README **Skills:**, **Codex skills:**, and **Antigravity skills:**
  lines;
- a phrase in the Codex `interface.longDescription` and its entry in the
  README catalog test;
- a `package-validation.json` resource for each file that a copy links to;
- the host copy test;
- new plugin versions from the version script.

## Risks

- Local `REVIEW.md` support in Claude Code is recent (2.1.333 to 2.1.346),
  and its docs changed during this spec. A later release can change it.
- Codex reads another file. The test shows no effect of the pointer on
  whether the CLI review applies a rule, with one run of each and a
  code-review plugin installed. Codex GitHub review was not tested.
- A pull request that changes `REVIEW.md` can change the rules of its own
  Codex review (see [Change flow](#change-flow) step 2).
- Antigravity was not checked.
- The matt-automode phase 5 review reads the steering files at the head.
  #965 changes this for `REVIEW.md`.
- `/eval-builder` tunes `REVIEW.md` for Claude Code. A later release can
  overlap more of the skill.

## Related work

- [#965](https://github.com/aeghnnsw/cc-toolkit/issues/965): matt-automode
  phase 5 reads the root `REVIEW.md` at the comparison commit. A broken
  Important rule is a broken cited rule and blocks. #964 blocks #965.
- The merge question proposal: proposal 1 of a review of dev-skills, which
  the repository owner accepted on 2026-12-02. It is not filed as an issue
  yet, so no link exists. For cc-toolkit, it decides:
  - Before an agent merges a pull request that changes a `REVIEW.md` file,
    it asks one question, `Merge #<N> at <SHA>?`, with the line
    `Recommended: merge #<N> at <SHA>`. It merges only after the owner's
    yes, or a relayed yes that `approval_relay.py` checks. Outside T3, a
    merge hook reads the yes from the session transcript, and the hook
    blocks the merge when it cannot check the yes.
  - The review of that pull request runs against the current rules of the
    comparison commit and the proposed rules of the head. It shows the
    added and removed rules and the two sets of findings apart. Only the
    current rules decide.
  - cc-toolkit uses the Claude Code `REVIEW.md` convention: a root file and
    folder files.
  - The safety check rule of #708 moves from matt-automode into a
    `REVIEW.md` file.

  This spec agrees with it. Both keep the current rules in force for the
  pull request that changes them ([Change flow](#change-flow) step 2). Both
  show the effect of the new rules before the merge: step 3 on past pull
  requests, and the proposal on the pull request itself. In cc-toolkit,
  step 4 takes the form of its merge question. The skill's first version
  writes only the root file, and it leaves folder files, which the
  convention allows, as they are. Neither #964 nor this spec implements the
  proposal.
- [#1120](https://github.com/aeghnnsw/cc-toolkit/issues/1120): matt-automode
  phase 6 asks `Merge #<N> at <SHA>?` before an agent merges a new or higher
  test limit or an added or moved steering file entry
  ([Limit approval](../../CONTRIBUTING.md#limit-approval)). The merge
  question proposal can use the same form.

## Later issues

1. The repository owner chooses the Codex bridge. Options include a pointer section that
   the skill writes but does not rely on, no bridge, or a copy of the rules
   in a `## Code Review Rules` section of `AGENTS.md`, which ends the single
   source.
2. Build the skill in three host copies, with the cost items above, after
   the choice of item 1.

## Out of scope

- A Project Hooks skill.
- The matt-automode phase 5 change (#965).
- The merge question proposal.
- A test or a change in an existing scientific project.
