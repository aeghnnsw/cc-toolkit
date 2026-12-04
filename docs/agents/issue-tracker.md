# Issue tracker: GitHub

Track work in GitHub Issues for `aeghnnsw/cc-toolkit`. Use `gh` from the
repository checkout so it resolves the configured remote. Link durable
designs and decision records in `docs/` from their issue.

## Skill integration

- Before you create an issue, search the open issues with
  `gh issue list --state open --search "<key words>"`. When an open issue
  covers the finding, add the new evidence to that issue as a comment, and
  create no issue.
- When a skill says to publish to the issue tracker, create a GitHub issue.
- When a skill says to fetch a ticket, use
  `gh issue view <number> --json number,title,state,stateReason,labels,body,comments`.
  `stateReason` shows whether a closed issue is completed or not planned.
  Outside a terminal, `--comments` prints only the comments, so the command
  prints nothing for an issue without comments.
- Pull requests propose changes; they are not a separate request intake queue.
  Resolve an ambiguous number with `gh pr view <number>`, falling back to
  `gh issue view <number>`.
- For triage, use the mapping in [triage-labels.md](triage-labels.md).
- To make an issue a sub-issue of a parent issue, get the issue's REST id
  with `gh api repos/aeghnnsw/cc-toolkit/issues/<number> --jq .id`. The id
  is not the issue number. Then run
  `gh api -X POST repos/aeghnnsw/cc-toolkit/issues/<parent>/sub_issues -F sub_issue_id=<id>`.

For multiline issues, PR descriptions, and comments, write the text to a
temporary file and pass `--body-file`. Follow the branch and communication
conventions in [CLAUDE.md](../../CLAUDE.md#development-workflow).
