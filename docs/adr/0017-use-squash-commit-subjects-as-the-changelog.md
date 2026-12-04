# Use the squash commit subjects as the changelog

[ADR 0010](0010-use-entry-files-and-a-version-script.md) made each feature
pull request add its changelog bullets in an entry file in `changelog.d/`,
and a release step move the entry files into `CHANGELOG.md`. The changelog
review of [#799](https://github.com/aeghnnsw/cc-toolkit/issues/799) found
these costs:

- The release step did not run for 10 days and 72 commits. `CHANGELOG.md`
  was 71 changes behind, and no reader noticed. The repository has no
  release; the hosts install from `master`.
- Each bullet repeated the squash commit subject and the pull request body.
  The median bullet had 423 characters. In a sample of 8 pull requests, 5
  had a review fix to the bullet text, and one of these fixes blocked the
  merge.
- Every squash commit subject in those 10 days already had the form
  `<plugin>: <change> (#<issue>) (#<PR>)`.

Decisions:

1. **The squash commit subjects are the changelog.** The pull request
   title has the form `<plugin>: <change> (#<issue>)`, with the name of
   each plugin that it changes, or `Repository: <change> (#<issue>)`, and
   so has the subject of the commit of a one-commit pull request. The
   repository merges only by squash, and its squash title setting takes the
   commit subject for one commit and the pull request title for more.
   GitHub adds the pull request number. No check enforces the form, because
   GitHub writes the subject at the merge, after CI.
2. **No entry files and no release step.** `changelog.d/` and the release
   script are removed. The release step ran once before the removal, so no
   bullet was lost.
3. **`CHANGELOG.md` is frozen.** It keeps the changes up to 2026-12-03,
   under a dated heading in place of `## [Unreleased]`, so that no tool
   adds bullets under an `[Unreleased]` heading. Its first lines point to
   the squash commit subjects. Validation does not check the file, so a fix
   of a broken link passes.
4. **Release validation checks no changelog bullet.** It fails a branch
   that adds or changes a file in `changelog.d/`: a session that started
   before this change has the old rule in its context, and its branch could
   put an entry file back. A branch that deletes such a file passes.
5. **The version script writes no bullet.** It keeps the version rules of
   ADR 0010 decision 3. A change only to contributor-only files of a plugin,
   such as its tests, gets no version increase.

Rejected alternatives:

- **Keep the entry files and run the release step after each batch.** All
  bullet rules and their review fixes stay.
- **Each pull request edits `CHANGELOG.md`.** This was the state before ADR
  0010: parallel pull requests add a line at the same place and conflict.
- **Delete `CHANGELOG.md`.** The history up to 2026-12-03 leaves the tree.
- **A check that fails each change to `CHANGELOG.md`.** It fails the change
  that adds the pointer, and a later link fix.

Consequences:

- A changelog line names no version. The manifest history and the pull
  request hold the versions.
- Parallel pull requests of one plugin still conflict in versions. ADR 0010
  decisions 3 and 4 still handle them.
- Plugin texts that name "changelog entries" for the checks after a rebase
  in any repository stay unchanged; they name no file of this repository.
