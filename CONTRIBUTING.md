# Contributing to cc-toolkit

cc-toolkit uses one repository for development and plugin distribution.
Contributor documentation lives at the root and under `docs/`; installable
components live inside each plugin directory. Follow
[CLAUDE.md](CLAUDE.md) for the issue, worktree, and PR workflow.

## Coding standards

No repository-wide linter, formatter, or type checker is configured. Follow
the surrounding code style. Do not reformat unrelated code.

Wrap ordinary prose in `CLAUDE.md` and `CONTRIBUTING.md` at 78 characters.
Exempt headings, tables, links, and code examples, including inline commands.
Root `CLAUDE.md` has a budget of 450 words, counted as `wc -w` counts them,
and a fixed set of sections. Move detail to `CONTRIBUTING.md` or
`docs/agents/`, and leave a pointer in `CLAUDE.md`. Each other steering
file, as [GLOSSARY.md](GLOSSARY.md) defines it, has at most 1,500 words.
[tests/test_steering_budget.py](tests/test_steering_budget.py) checks these
rules. Its `WORDS` list holds the larger files, with the entry rules of
[Script size](#script-size) and a slack of 50 words. When it fails, use the
prune mode of `dev-skills:doc-update`.
Other Markdown files follow their surrounding style.
[tests/test_prose_width.py](tests/test_prose_width.py) checks this rule and
prints `file:line:width` for each line to rewrap.

Prefer the Python standard library for helpers. Preserve existing
standard-library-only entry points. The table below names the current
third-party Python dependencies. Keep runtime dependency declarations with
the plugin. Test dependencies are separate from runtime dependencies.

### Python requirements

These are declared minimum versions, not a tested compatibility matrix.
The root tooling's Python requirement does not set the minimum for
installed plugins. A plugin script declares its minimum in a
`requires-python = ">=X.Y"` line of PEP 723 inline script metadata.
[tests/test_script_python_floor.py](tests/test_script_python_floor.py) parses
each shipped Python file at that minimum, or at 3.9, the version of
`/usr/bin/python3` on macOS, when the file has no such line. It fails on an
`X | Y` annotation that Python 3.9 evaluates. It also fails when plugin
text runs a script above 3.9 with a bare `python` or `python3`; run it as
`uv run --no-project --python '>=X.Y' python <script>`. The test does not
find newer runtime APIs, such as `tomllib`.

| Component | Declared minimum | Python dependencies and exceptions |
| --- | --- | --- |
| [Root package validator](scripts/validate_packages.py), the [version script](scripts/next_versions.py), the [CI suite selection](scripts/ci_suites.py), the [plugin update script](scripts/update_plugins.py), and root tests | 3.11 | Standard library, including `tomllib`. |
| [Core Hooks](core-hooks/scripts/safety_guard.py) | 3.8 | Standard library, except [`chime` for sound notifications](core-hooks/scripts/system_notification.py). |
| [Productivity Skills: GTD SQL renderer](productivity-skills/scripts/gtd_sql.py) and [decision queue renderer](productivity-skills/scripts/gtd_decision_sql.py) | 3.11 | Standard library. The connected Supabase tool executes the prepared SQL. |
| [Dev Skills: lean-tests](dev-skills/skills/lean-tests/SKILL.md) | 3.9 | CLI helpers use the standard library. Target test runs need `pytest`; coverage runs also need `pytest-cov` and `coverage`. |
| [Dev Skills: retrospective session script](dev-skills/scripts/retro_sessions.py) | 3.9 | Standard library. |
| Other Dev Skills helpers and templates | 3.9 | Standard library. The [scientific project template](dev-skills/skills/sci-project-layout/templates/paths.py) uses Python 3.9 APIs. |
| [Creator Skills: slide linter](creator-skills/skills/sci-slides/SKILL.md) | 3.9 | Standard library. |
| [PyMOL Skills: MCP bridge](pymol-skills/pymol_mcp_server.py) | 3.10 | `mcp[cli]>=1.0.0,<2`. |

The PyMOL socket plugin runs in PyMOL's own interpreter. It declares no
minimum, so the test parses it at 3.9. The bridge requirement does not
apply to that separate process.
Productivity Skills also uses Swift for native Calendar.
CC Customize uses Bash and `jq`, with Git for status information.
Dev Skills `repo-cleanup` runs `lsof` and `ps` to find live sessions.
See [Verification](#verification) for test commands and test prerequisites.

### Script layout and comments

A plugin script is a Python file under a `scripts` folder of a plugin,
outside its tests. A script entry is a plugin script that a hook, a skill,
or a user runs by its path, such as `dev-skills/scripts/matt_automode.py`.
Hook configs, skills, and briefs name that path, so the path is the
interface of the script entry. These rules keep script entries small and
comments useful. No test or validator checks a rule marked _Review only_;
the review of K7 checks it.

- **Layout.** A script entry holds its parser and its dispatch. Shared code
  goes into the package of its plugin: `dev-skills/scripts/dev_skills_lib/`,
  `core-hooks/scripts/core_hooks_lib/`, or
  `productivity-skills/scripts/productivity_skills_lib/`.
  [The root test](tests/test_script_imports.py) checks absolute imports
  between script entries directly in the same `<plugin>/scripts/` folder.
  It fails on each new pair of importing and imported entries. Its
  allowlist holds the pairs that existed when the test was added.
- **K1.** Keep a comment that states what the code cannot show: host or
  tool behavior, a protocol, or a safety or fail-closed rule.
  _Review only._
- **K2.** Delete a comment that restates the code. _Review only._
- **K3.** Keep interface docstrings short. _Review only._
- **K4.** Put help text where the agent reads it: `--help` or a file under
  `references/`. A module docstring that no command prints holds the
  purpose and the usage, at most 30 lines. [Script size](#script-size)
  checks this limit for hook modules; for other scripts, it is review only.
- **K5.** State the rule and its reason in the ADR, with no change log by
  issue. Code keeps at most one `(#N)` pointer for a constraint that it
  cannot express. The package validator fails on the common forms of a new
  history line in a plugin script; see
  [What belongs in Git](#what-belongs-in-git). The limit of one pointer is
  review only.
- **K6.** Turn a "do not" comment into a test or a check, then shorten the
  comment to its reason. _Review only._
- **K7.** A reviewer other than the author checks the comments. The
  Standards review of `mattpocock-skills:code-review` reads this file, so
  no other skill is needed.

### Script size

Each file in a registered plugin directory, outside its `tests/` folder,
has at most 800 lines. The module docstring of a hook module, a file that a
hook config runs, has at most 30 lines.
[tests/test_script_size.py](tests/test_script_size.py) checks both. Its
`LINES` and `DOCSTRING_LINES` lists hold the larger files. Each entry is a
ceiling that only goes down:

- An unlisted file above the limit fails.
- A listed file fails when it has more lines than its entry. When a fix must
  add lines to a listed file, delete as many lines from that file, or move
  code out of it. Do not raise an entry; only a review checks this rule.
- A listed file fails when it has 20 or more lines fewer than its entry.
  Lower the entry to its line count. A smaller decrease needs no change to
  the list, so parallel fixes do not conflict on one entry.
- A listed file fails when it is within the limit or no longer exists.
  Remove its entry.

## Repository and package boundaries

The Claude Code and Codex marketplace registries select plugin directories
such as `dev-skills/` and `core-hooks/`. Each directory contains that
plugin's manifests, components, and supporting resources. Keep resources
needed by an installed plugin inside its directory. Antigravity has no
registry in this repository. A plugin directory that a registry selects is
registered for Antigravity when it holds `.antigravity-plugin/plugin.json`.

- Edit the plugin directory in this repository, not an installed copy under
  `~/.claude/plugins/cache/` or `~/.codex/plugins/cache/`.
- When you add, remove, or rename a plugin, or change its source path,
  update the marketplace registries: `.claude-plugin/marketplace.json` for
  Claude Code and `.agents/plugins/marketplace.json` for Codex. To register
  a plugin for Antigravity, add its Antigravity manifest.
- When you add, remove, or rename a plugin or a skill, update its entries in
  [README.md](README.md).
- When you rename or remove a skill or an agent, update each
  `<plugin>:<name>` reference to it.
  [tests/test_skill_references.py](tests/test_skill_references.py) fails on
  a reference that names no skill or agent of a plugin in this marketplace.
- To retire a plugin, tag the last commit that has it, then delete its
  folder from master. `tests/test_registered_skills.py` fails on a tracked
  `SKILL.md` outside a registered plugin directory.
- Before you change component paths, read the plugin's host-specific
  manifests and [host ownership](docs/design/package-validation.md#host-ownership).

### Skills for more than one host

A skill has one copy for each host that ships it: `skills/<name>/` for
Claude Code, `codex-skills/<name>/` for Codex, and
`antigravity-skills/<name>/` for Antigravity. Change every copy in the same
pull request. Keep differences host-specific, such as tool names,
invocation, and plugin-root paths.

For an example, see `creator-skills/skills/sci-slides/`,
`creator-skills/codex-skills/sci-slides/`, and
`creator-skills/antigravity-skills/sci-slides/`.

The root test [tests/test_host_copies.py](tests/test_host_copies.py)
compares each copy with the Claude copy: its file list, and the
`description` line, body, and text of each shared file. It also checks the
frontmatter, invocation policy, and tool-name rules below. A difference
fails unless an allowlist at the end of the test lists it. List only
host-specific lines in `HOST_LINES`, and files that only one copy has in
`HOST_FILES`. A drifted copy names its repair issue in `UNMATCHED`,
`INVOCATION_EXCEPTIONS`, or a `#` comment in `HOST_LINES`. An entry that no
longer matches a difference also fails; delete it.

A new skill also needs an entry in each [README.md](README.md) list of its
plugin: **Skills:** with a one-line description, and **Codex skills:** and
**Antigravity skills:** with its name for each host that ships it. When the
Codex manifest's `interface.longDescription` describes the purposes of the
plugin's skills, add the purpose of the new skill. When a change alters the
purpose of a skill, update that purpose in `longDescription` and in the
README **Skills:** line.
[tests/test_readme_catalog.py](tests/test_readme_catalog.py) checks the
README lists against the skill folders of each host. Its `LONG_DESCRIPTION`
table gives the phrase of `longDescription` that names the purpose of each
Codex skill; add an entry for a new Codex skill.

- **Frontmatter.** Claude copies carry `name`, `description`, and usually
  `version`. Codex copies carry only `name` and `description`. Antigravity
  copies carry `name` and `description`, and
  `disable-model-invocation: true` when the skill is user-invoked. They
  carry no `version`. Run the skill-creator validator on Codex copies only.
  Its command is in [Verification](#verification).
- **Invocation policy.** To make a skill user-invoked, set
  `disable-model-invocation: true` in the Claude and Antigravity
  frontmatter, and `allow_implicit_invocation: false` under `policy:` in
  the Codex copy's `agents/openai.yaml`. A Codex copy without that file is
  not user-invoked. In Antigravity, the user runs a skill as `/<name>`.
  All copies of a skill set the same policy. The root test also pins the
  policy of each skill in its `PINNED_POLICY`, such as repo-cleanup, which
  workflows run.
- **Codex skill mentions.** Use `$<plugin>:<skill>` in a skill's
  `default_prompt` in `agents/openai.yaml` and in Codex worker briefs.
  For example, use `$dev-skills:repo-cleanup`. Codex loaded both
  user-invoked and model-invoked plugin skills with this form. It did
  not load them with `$<skill>` in the CLI
  [check](dev-skills/tests/t3-project-lead-scenarios.md#validation-limits).
- **Shell blocks.** A skill's shell blocks run in the user's shell, which
  can be bash or zsh. Write each block to run in both shells, with the BSD
  tools of macOS and the GNU tools of Linux. Make a temporary folder with
  `mktemp -d "${TMPDIR:-/tmp}/<name>.XXXXXX"`, and a temporary file with
  the same template without `-d`. Write a placeholder without a space, such
  as `<work-dir>`.
  [tests/test_skill_shell_blocks.py](tests/test_skill_shell_blocks.py)
  parses each shell block of a shipped Markdown file with `bash -n` and
  `zsh -n -f`, and runs the Core Hooks zsh trap check on it.
  [tests/test_mktemp_form.py](tests/test_mktemp_form.py) checks each
  `mktemp` call. For a test that runs a skill's blocks, see
  `dev-skills/tests/test_pressure_test_models.py`.
- **Paths.** A link relative to `SKILL.md` reads the same in every copy. A
  plugin-root path differs: `${CLAUDE_PLUGIN_ROOT}/...` in the Claude copy,
  and `<plugin-root>/...` in the Codex and Antigravity copies. A command
  that runs a file inside the skill directory can write `<skill-dir>/...`,
  which reads the same in every copy.
- **Registration.** List each file that a skill links to or runs under the
  plugin's `resources` in `package-validation.json`, once per host that
  ships it. A link to a `SKILL.md` that the same host discovers needs no
  entry. The validator requires only listed resources; it does not find
  them from links in prose. The skill link test,
  [tests/test_skill_links.py](tests/test_skill_links.py), enforces this
  rule for every copy, including Antigravity copies. It also checks that
  each link target exists in the plugin and each anchor matches a heading.

#### Antigravity copies

Start an Antigravity copy from the Codex copy when one exists. The Codex
copy has no argument placeholders and already uses `<plugin-root>` paths.
Otherwise, start from the Claude copy. Then write each host concept as this
table shows:

| Concept | Antigravity copy |
| --- | --- |
| Plugin root | `<plugin-root>`: two directories above the folder of the `SKILL.md` file |
| Skill folder | `<skill-dir>` |
| Ask the user | `ask_question` for a choice; plain text otherwise |
| Task list or plan | A Markdown task artifact; Antigravity has no task-list tool |
| Subagent | `invoke_subagent` with `TypeName: "self"`, a `Role`, and a `Prompt` |
| Fan-out workflow | `run_workflow` |
| Load another skill | Read its `SKILL.md`. The user runs a skill as `/<name>` |
| Shell | A plain verb, such as "run the command"; it runs in the user's shell |
| Web search | A plain verb, such as "search the web" |
| Arguments | No argument placeholders; write "the user's request" |
| Instruction files | `GEMINI.md` and `AGENTS.md`. Global copies load from `~/.gemini/` and `~/.gemini/config/`; write to `~/.gemini/GEMINI.md`, which the Antigravity docs list for every surface |

The Antigravity agent reported its tool names itself (`agy` 1.5.13).
Antigravity's builtin skills confirm only `ask_question`,
`invoke_subagent`, and `run_workflow`. A copy names only these tools. For
another action, write a plain verb. T3 Code tools, such as `delegate_task`,
keep the same names in every copy, because T3 gives each host the same tool
instructions. The root test fails on a Claude Code or Codex tool name in an
Antigravity copy, and on a Claude Code tool name in a Codex copy.

The Antigravity manifest declares `"skills": "./antigravity-skills/"` when
the plugin has skills.

#### Shadowing

Antigravity always scans the `skills/` folder of a plugin. It also loads
the folders that the `skills` field of the Antigravity manifest declares.
When `skills/` and a declared folder both hold a skill with the same name,
the skill in the declared folder wins. A skill that is only in `skills/`
still loads, so a Claude copy without an Antigravity copy runs in
Antigravity. Thus every `skills/<name>` of a plugin that is registered for
Antigravity needs a same-named Antigravity copy. Otherwise, the package
validator fails. Its message names the skill and the expected folder.

#### Claude agents in an Antigravity plugin

Antigravity loads agent files from `agents/`. Its loader skips a Claude
agent file, because the Claude `tools` value is a string, not a list, and
the Claude `model` value is not an Antigravity model tier. Claude Code also
loads `agents/`, and adds the declared agent paths to it. Thus a plugin
that ships to Antigravity keeps its Claude agents in `claude-agents/` and
has no `agents/` folder. In `.claude-plugin/plugin.json`, declare the
agents as a list of `.md` files, for example
`"agents": ["./claude-agents/<name>.md"]`. Claude Code rejects a folder
string in this field. The agent name in Claude Code stays
`<plugin>:<name>`.

### Argument placeholders

Claude Code replaces `$N`, `$ARGUMENTS`, and the argument names that the
`arguments` frontmatter declares in a skill or command body, including code
blocks. Codex and Antigravity do not replace them.
`tests/test_skill_placeholders.py`, one of the
[root tests](#package-and-release-validation), fails on each unescaped
placeholder in a Claude copy and prints the fix.

An Antigravity copy has no argument placeholder. It has no `$ARGUMENTS`
form, no backslash-escaped `\$N`, and no `arguments` frontmatter.
Antigravity keeps the backslash of `\$N` in the text that the agent reads.
Write "the user's request" instead. The placeholder test checks Antigravity
copies for these forms.

## Repository search

From the repository root, search with `git grep`. It skips untracked files
and the other worktrees under `trees/` and `.claude/worktrees/`; pass
`--untracked` to include new files.

The entries in `CHANGELOG.md` can describe replaced behavior. To search
current text only, exclude the file:

```bash
git grep -n <term> -- ':!CHANGELOG.md'
```

## Changelog

The squash commit subjects on `master` are the changelog. A pull request
adds no entry file to `changelog.d/` and no entry to `CHANGELOG.md`. Write
the pull request title as its changelog line:

```text
<plugin>: <change> (#<issue>)
Repository: <change> (#<issue>)
```

Start with the registered name of each plugin that the pull request
changes, as in `core-hooks, dev-skills:`. Start a change outside the plugin
folders, or a change only to contributor-only files of a plugin such as its
`tests/`, with `Repository:`. When the pull request closes several issues,
name each, as in `(#555, #556)`. The repository merges only by squash. For
a pull request with one commit, GitHub takes the commit subject as the
squash subject, so give that commit the same subject as the title. GitHub
adds the pull request number at the merge. To read the changes, run
`git log --first-parent --format=%s master`.

The root [CHANGELOG.md](CHANGELOG.md) is a frozen record of the changes up
to 2026-12-03. A fix of a broken link in it is allowed. The package
validator fails a branch that adds or changes a file in `changelog.d/`;
delete the file. See
[ADR 0017](docs/adr/0017-use-squash-commit-subjects-as-the-changelog.md).

## Versions and rebases

Set the plugin and skill versions with the version script when the pull
request is ready, and again after each rebase. First run
`git fetch origin master`:

```bash
uv run --no-project --python '>=3.11' python scripts/next_versions.py --base origin/master
```

For each plugin that the branch changes, the script sets the `version` of
each affected host's manifest, and of each changed skill that has one, to
the next free version: the next version above `origin/master`. It raises
the minor number; pass `--part patch` for a fix, or `--part major`. A
version that is already above `origin/master` stays, so a second run
changes nothing. Then run the package validator.

When a rebase conflicts in a `version`, keep either side, then run the
script. Git merges equal versions from both sides without a conflict, and
so leaves the branch at the version of `origin/master`. Thus run the
script after each rebase, also after a rebase without a conflict.

When the resolution of a rebase changes no file other than versions, run
only the package validator locally, and let CI run the suites on the new
head. Run a suite locally again only when the resolution changes another
file.

When a rebase conflicts in a document where both sides only add independent
notes or entries, such as the notes of an ADR, keep both, with the
`origin/master` side first. Stop and ask only when both sides change the same
statement.

Parallel pull requests of one plugin raise the same versions, so each merge
makes the others conflict. Merge them one at a time, in a merge order, and
rebase a pull request only when it is the next to merge. Do not rebase each
of them after each merge: each rebase starts CI again. The
`t3_project_lead.py` script of Dev Skills keeps this order for a project
lead.

## What belongs in Git

Classify a file by its purpose and expected lifetime, regardless of whether
a person or an agent wrote it.

| Material | Location and treatment |
| --- | --- |
| Installable skills, agents, hooks, scripts, and required resources | Commit inside the owning plugin directory. |
| Shared contributor instructions and agent configuration | Commit `CLAUDE.md`, its `AGENTS.md` symlink, and `docs/agents/`. |
| Accepted architecture decisions | Commit concise records under `docs/adr/`. |
| Agreed domain terminology | Commit a root `GLOSSARY.md` when a glossary is needed. |
| Durable designs and review conclusions | Commit under a relevant `docs/` directory and link them from the issue or relevant documentation. |
| Disposable notes, trial output, and intermediate reports | Use `.scratch/`, which is ignored. Name a planning folder `.scratch/<issue>-<slug>/`, and keep it in the checkout where the session started, where [`planning_folder.py`](dev-skills/scripts/planning_folder.py) makes it ([#421](https://github.com/aeghnnsw/cc-toolkit/issues/421)). When that checkout is a linked worktree, removing the worktree deletes the folder. Promote useful conclusions into shared documentation. |
| Logs, caches, local worktrees, and generated binaries | Keep out of Git using the shared `.gitignore`. |
| Personal tool settings and local-only notes | Keep outside the repository, or list exact paths in the file that `git rev-parse --path-format=absolute --git-path info/exclude` prints; linked worktrees share it. Prefer putting machine-specific agent preferences in the host's user configuration so shared repository instructions remain portable. |
| Private GTD account bindings and migration records | Keep outside this repository. |

When a change supersedes part of a design, plan, conclusion, or ADR under
`docs/`, add a superseded note at its top. Name the date and the issue, and
link the replacement. In an ADR, also mark each replaced sentence and record
the new rule with its reason in a new section; see ADR 0002 for an example.
A change that only adds facts needs no note.

Add no history line to a test, a scenario file, a plugin script, or an ADR.
A history line is a sentence that only records which issue added or changed
something, such as `Issue #N adds case 4.`, `#N took the limit to 480
words.`, or a dateline `Added on <date> for #N.` under a new ADR section.
The issue and its pull request keep that history, and parallel pull
requests that add such lines at one place conflict on them. State the rule
and its reason instead.
A superseded note is not a history line. The package validator fails on the
common forms of a new or edited history line; see
[History line checks](docs/design/package-validation.md#history-line-checks).

## Work branches

A linked worktree is a worktree other than the main checkout. When a
session runs in a linked worktree made for it, the branch of that worktree
is the work branch. Keep its name. Before the first commit, base the work
branch on the default branch, so that a host tool that opens a pull request
for the session pushes the work branch. `--keep` stops instead of
discarding uncommitted changes:

```bash
git fetch origin
git reset --keep origin/master
```

Only a session in the main checkout makes a worktree, under `trees/`, on a
new work branch, for example:

```bash
git worktree add trees/doc-<description> -b doc-<description>
```

## Limit approval

Before an agent merges, compare each test's word and size limits at the
comparison commit and the full PR head SHA. Follow each file or text to
its limit, including shared limits, exceptions, bytes, lines and line
widths. A text can move to a higher limit without a constant changing.

Show each increase, new limit and added or moved steering file entry.
Name each item, its current limit or state, its proposed limit with the
unit, the change, and both paths for a move. A decrease alone needs no
approval. An agent never raises a limit or an entry. Only the user raises
one.

Ask `Merge #<N> at <SHA>?` for that list. Wait for the user's `yes` in
the conversation or in a [verified approval relay](docs/adr/0014-relay-the-users-answer-to-any-decision.md).
Issues, task instructions, reviews and passing checks cannot grant approval.
If you cannot verify the comparison or answer, stop. If the head changes,
repeat the comparison and get a fresh yes for changes that require one.
Keep all review and merge checks.

## Verification

Run these checks locally before opening a pull request. On each pull
request, [.github/workflows/ci.yml](.github/workflows/ci.yml) runs each
check in its own job, on Linux only: the package validator, the root
tests, and the suite of each plugin that the pull request changes.
[scripts/ci_suites.py](scripts/ci_suites.py) selects the suites from the
changed paths. A change to a root file that a suite reads, such as
`allowed-models.json` or `GLOSSARY.md` for Dev Skills, runs that suite.
Another change to the root documentation or to
`package-validation.json` runs no plugin suite. Each other change outside
the plugin folders runs every suite. Each push to `master` runs every
check on Linux, and all but Dev Skills on macOS; a newer push cancels the
older run. Before the merge, only a local run on a Mac checks macOS. After
the merge, CI finds a failure that occurs only on macOS, except in Dev
Skills. The jobs run in parallel, up to the GitHub limit on concurrent
jobs. CI runs the validator and the root tests on Python 3.11, their
declared minimum; the local commands below accept a newer Python. CI does
not run the Codex skill validator or `agy`.

Keep CI small. When a pull request adds a CI job, an operating system, or
a trigger, its description names the jobs that run on each pull request
and on each push to `master`, before and after the change. The pull
request merges only after the repository owner's yes in words.

There is no repository-wide build command. Run every row that matches your
change from the repository root:

| Change | Check |
| --- | --- |
| Any change | `git diff --check` |
| Documentation | Check accuracy, relative links, and referenced paths. |
| Markdown prose | `python3 dev-skills/scripts/avoid_terms.py --base origin/master`. For a file that no diff holds, such as a draft of an issue under `.scratch/`, name it: `python3 dev-skills/scripts/avoid_terms.py <file>...`. Where a listed line names a glossary concept, use the glossary term. |
| A skill | Check its frontmatter and invocation guidance. |
| A plugin file, a marketplace registry, `package-validation.json`, the validator, a test, a scenario file, or an ADR | `uv run --no-project --python '>=3.11' python scripts/validate_packages.py --base origin/master` |
| A skill, an agent, a plugin Python file, a root Python helper or test, `README.md`, `CLAUDE.md`, `CONTRIBUTING.md`, a Codex manifest, `allowed-models.json`, or `package-validation.json` | `uv run --no-project --python '>=3.11' python -m unittest discover -s tests -p 'test_*.py'` |
| A Codex copy of a skill | `uv run --no-project --with pyyaml python "${CODEX_HOME:-$HOME/.codex}/skills/.system/skill-creator/scripts/quick_validate.py" <plugin>/codex-skills/<name>` |
| A plugin with an Antigravity manifest, when `agy` is installed | `agy plugin validate <plugin>` |
| `allowed-models.json`, a `pressure-test` `SKILL.md`, or code or a test in `dev-skills` | `uv run --no-project --python '>=3.11' --with pytest --with pytest-cov --with pytest-xdist python -m pytest -p no:cacheprovider -n auto dev-skills/tests` |
| Code or a test in `core-hooks` | `uv run --no-project --python '>=3.11' --with 'pytest>=9' --with pytest-xdist python -m pytest -p no:cacheprovider -n auto core-hooks/tests` |
| Code or a test in `cc-customize`, `creator-skills`, or `pymol-skills` | `python3 -m unittest discover -s <plugin>/tests -p 'test_*.py'` |
| Code or a test in `productivity-skills` | `uv run --no-project --python '>=3.11' python -m unittest discover -s productivity-skills/tests -p 'test_*.py'` |
| A GitHub Actions workflow | Validate the YAML. Check its triggers and permissions against the intended behavior. |

`agy plugin validate` warns about a skill-name collision for each Claude
copy that an Antigravity copy shadows (see [Shadowing](#shadowing)). These
warnings are expected. Do not pass `--strict`, because it fails on them.

Core Hooks tests require Python and `uv` on `PATH`. The `cc-customize`
tests run its scripts with `bash`, and the statusline-setup shell blocks in
`bash` and `zsh`. Without `jq`, the `set_autocompact.sh` and statusline
checks skip. Without `zsh`, the zsh cases skip. Before you run a plugin
suite, read [Plugin runtime tests](#plugin-runtime-tests).

### Package and release validation

Run the package validator for the changes that the
[Verification](#verification) table lists, and again after a rebase; see
[Versions and rebases](#versions-and-rebases). Run `git fetch origin master`
first. The command is read-only:

```bash
uv run --no-project --python '>=3.11' python scripts/validate_packages.py --base origin/master
```

Shipped changes need a greater plugin `version` in each affected host's
manifest, and a greater skill `version` when the skill has one. Set them
with the [version script](#versions-and-rebases). A changed skill that
loses its `version` line fails. The validator also fails a branch that
adds or changes a file in `changelog.d/`; see [Changelog](#changelog). The
[package validation design](docs/design/package-validation.md) describes
each check, the rules in [package-validation.json](package-validation.json),
and the error messages.

The validator checks an Antigravity registration as follows:

- The Antigravity manifest `name` equals the registered name of the plugin,
  and its `version` has numeric `major.minor.patch` parts. The manifest
  uses only the keys of the Antigravity manifest schema. When the Claude Code
  and Codex registries give the plugin directory different names, the
  validator fails.
- Each `skills/<name>` has a same-named skill in a declared `skills` path
  (see [Shadowing](#shadowing)). A declared `skills` path is not `skills/`.
- Antigravity owns the `.antigravity-plugin/` folder and its discovery
  paths: the declared `skills` paths, a root `hooks.json`, a root
  `mcp_config.json`, `agents/`, and `rules/`. `skills/` affects Antigravity
  only when the manifest declares no `skills` path.
- A `hosts` list in `package-validation.json` can name `antigravity`.
- A new Antigravity registration needs no version increase. After that, a
  change that affects Antigravity needs a greater Antigravity manifest
  `version`. An Antigravity-owned file and a shared file both affect it.
- A Claude manifest `agents` field can list `.md` files (see
  [Claude agents in an Antigravity plugin](#claude-agents-in-an-antigravity-plugin)).
  Claude Code owns them, and it also owns `agents/`, because it loads that
  folder too.

The root tests are under `tests/`; [Verification](#verification) gives when
and how to run them. A test reads a release version from its manifest or
`SKILL.md`; it does not hold one as a literal.
[tests/test_no_version_pins.py](tests/test_no_version_pins.py) fails on each
version string in a `tests/*.py` or `<plugin>/tests/*.py` file that its
`FIXTURE_VERSIONS` list does not give for that file. List there only
versions that a test writes to a fixture or quotes from another tool.

### Plugin runtime tests

The table in [Verification](#verification) gives the command for each suite.

The `productivity-skills` suite needs `uv` and the PostgreSQL tools
`initdb`, `pg_ctl`, and `psql` on `PATH`. `uv` supplies Python 3.11+. When a
PostgreSQL tool is missing, the SQL contract tests fail, and the error names
each missing tool. To skip the SQL contract tests on a machine without
PostgreSQL, set `GTD_TESTS_SKIP_POSTGRES=1`. The run then writes the skip
reason to stderr. `run_suite.py` records a pass of a run that skips the SQL
contract tests. To run the SQL contract tests again on the same tree, add
`--rerun`. CI installs PostgreSQL and does not set the variable, so the SQL
contract tests run in CI.

The `core-hooks` and `dev-skills` commands use pytest-xdist to run tests in
parallel. Core Hooks uses pytest 9 or later for `unittest` subtests. To run
one test, omit `-n auto` and replace the test folder with the test's node ID.

On a 12-core Mac, the `dev-skills` suite takes about 1 minute, and longer when
other test runs share the machine. The tests are `unittest` test cases, so
`python -m unittest discover -s dev-skills/tests -p 'test_*.py'` also runs
them, one at a time. With the `uv run` options of the `dev-skills` command,
such a run takes about 5 minutes, and
`dev-skills/tests/test_codex_critic.py` takes about 1.5 minutes of it.

To run a full suite, put `python3 dev-skills/scripts/run_suite.py --` before
its command. A suite is one command in one folder. The script takes one
lock for each suite, and all worktrees of the repository share each lock.
So two runs of the same suite run one at a time, and different suites run
in parallel. A repository's merge-lock tool can make the runs of the other
worktrees wait with a priority marker; cc-toolkit writes none. See
[ADR 0011](docs/adr/0011-give-the-merge-lock-holder-suite-priority-with-a-marker.md).
The script records a pass when the working files match before and after the
run. It includes nonignored untracked files. A dirty checkout always runs
the suite. A clean checkout can reuse the pass after you commit the tested
files. The script prints the failing tests and the exit status last. When a
failing run prints `Operation not permitted`, the summary says that a
sandbox probably blocks the suite. Run the command again outside the
sandbox. The Claude Code sandbox blocks `ps`, which the `dev-skills` suite
needs. So before a `dev-skills` suite, the script checks that `ps` can list
process 1. When it cannot, the script runs no test and exits 2.

The lean-tests checks in `dev-skills/tests/test_lean_tests.py` that run
pytest need pytest and pytest-cov, which the `dev-skills` command
supplies. Under a `python3` without them, these checks skip; their skip
reason, which `-v` shows, gives the command. The checks that also need
pytest-xdist skip unless the interpreter has it; the `dev-skills` command
supplies it.

The PyMOL startup suite requires `uv` and access to download missing script
dependencies. It checks MCP initialization and tool discovery without changing
the PyMOL scene. A running PyMOL instance is not required.

To replay one Core Hooks policy check, write a hook payload to
`.scratch/payload.json`. A hook payload is the JSON that the host sends to
a hook before a tool runs, for example:

```json
{"tool_name": "Bash", "tool_input": {"command": "git status"}}
```

Then run a policy script on the payload. `pre_git_hook.py` checks git
policy, and `safety_guard.py` checks `rm` commands and commands that print
every environment variable.
Exit status 2 means the policy script blocks the command:

```bash
python3 core-hooks/scripts/pre_git_hook.py < .scratch/payload.json
```
