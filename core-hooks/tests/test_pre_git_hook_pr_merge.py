"""Tests of the `gh pr merge` rules of the git policy hook.

A merge must pin the reviewed head with `--match-head-commit <full head SHA>`.
A merge without `--squash` gets the merge strategy reminder.
"""
import unittest

from pre_git_hook_support import (
    SHA,
    PreGitHookTestCase,
    codex_payload,
    run_blocked_hook,
    run_hook,
    run_hook_process,
    run_hook_raw,
)


class PullRequestMergeTests(PreGitHookTestCase):
    def test_merge_without_squash_gets_a_reminder(self):
        response = run_hook(
            {"tool_name": "Bash", "tool_input": {"command": f"gh pr merge 1 --merge --match-head-commit {SHA}"}}
        )
        self.assertReminds(response, "Merge Strategy")

    def test_squash_merge_gets_no_reminder(self):
        result = run_hook_raw(
            {"tool_name": "Bash", "tool_input": {"command": f"gh pr merge 1 --squash --match-head-commit {SHA}"}}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def test_blocks_a_merge_that_is_not_pinned_to_the_full_head_sha(self):
        # W1-04: a merge must name the reviewed head.
        for command in [
            "gh pr merge 1 --squash",
            "gh pr merge 1 --squash --match-head-commit abc1234",
            "gh -R owner/repo pr merge 1 --squash",
            "cd repo && gh pr merge 1 --squash",
            # A value that the hook cannot read pins nothing that it can
            # check (#710).
            'gh pr merge 1 --squash --match-head-commit "$SHA"',
            "gh pr merge 1 --squash --match-head-commit=${SHA}",
            'gh pr merge 1 --squash --match-head-commit "$(git rev-parse HEAD)"',
            "gh pr merge 1 --squash --match-head-commit `git rev-parse HEAD`",
            f"gh pr merge 1 --squash --match-head-commit {SHA[:-1]}\\{SHA[-1]}",
            # gh uses the last value of a repeated option.
            f'gh pr merge 1 --squash --match-head-commit {SHA} --match-head-commit "$X"',
            # A word that the hook cannot read can add a pin or an option,
            # the value of another option is not a pin, and a word after
            # `--` is an argument (found by the review of #710).
            f"gh pr merge 1 --squash --match-head-commit={SHA} $EXTRA",
            f'gh pr merge 1 --squash --match-head-commit {SHA} "$@"',
            f"gh pr merge 1 --squash --body --match-head-commit={SHA}",
            f"gh pr merge 1 --squash -t --match-head-commit={SHA}",
            "gh pr merge 1 --squash -b --disable-auto",
            "gh pr merge 1 --squash --disable-auto --disable-auto=false",
            f"gh pr merge 1 --squash -- --match-head-commit {SHA}",
            "gh pr $SUB 1 --squash",
        ]:
            for payload in (
                {"tool_name": "Bash", "tool_input": {"command": command}},
                codex_payload(command),
            ):
                with self.subTest(command=command, tool=payload["tool_name"]):
                    result = run_blocked_hook(payload)
                    self.assertIn("--match-head-commit", result.stderr)

    def test_allows_a_merge_pinned_to_the_head_sha(self):
        for command in [
            f"gh pr merge 1 --squash --match-head-commit {SHA}",
            f"gh pr merge 1 --squash --match-head-commit={SHA}",
            f"gh pr merge 1 --squash --match-head-commit '{SHA}'",
            f"gh pr merge 1 --squash --match-head-commit {SHA} --match-head-commit {SHA}",
            # It turns auto-merge off and merges nothing.
            "gh pr merge 1 --disable-auto",
            # A word after `--` is an argument, such as the PR number.
            f'gh pr merge --squash --match-head-commit {SHA} -- "$PR"',
            f"gh pr merge 1 --squash --match-head-commit {SHA} --body 'Fixes #5'",
        ]:
            with self.subTest(command=command):
                result = run_hook_process({"tool_name": "Bash", "tool_input": {"command": command}})
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
