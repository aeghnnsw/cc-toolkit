"""Tests of the `gh pr merge` rules of the git policy hook.

A merge must pin the reviewed head with `--match-head-commit <full head SHA>`.
A merge without a squash, `--squash` or `-s`, gets the merge strategy reminder.
"""
import json
import unittest

from pre_git_hook_support import (
    SHA,
    PreGitHookTestCase,
    antigravity_payload,
    codex_payload,
    run_blocked_hook,
    run_hook_process,
)

MERGE_REMINDER = "Merge Strategy: Prefer --squash when merging PRs to keep history clean."


class MergeReminderTests(PreGitHookTestCase):
    """The squash reminder shows for each `gh pr merge` that the hook reads as
    a merge without a squash, and for no other text (#947)."""

    def assertMergeReminder(self, command, *, expected):
        """Only Claude Code and Codex can show the squash reminder."""
        for arguments, payload in (
            ((), {"tool_name": "Bash", "tool_input": {"command": command}}),
            (("--host", "codex"), codex_payload(command)),
            (("--host", "antigravity"), antigravity_payload(command)),
        ):
            with self.subTest(command=command, host=arguments[1:]):
                result = self.run_script(json.dumps(payload), *arguments)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr, "")
                if not expected or "antigravity" in arguments:
                    self.assertEqual(result.stdout, "")
                    continue
                response = json.loads(result.stdout)
                self.assertEqual(response["systemMessage"], MERGE_REMINDER)
                output = response["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "PreToolUse")
                self.assertNotIn("permissionDecision", output)
                self.assertEqual(output["additionalContext"], MERGE_REMINDER)

    def test_text_that_only_names_a_merge_gets_no_squash_reminder(self):
        for command in (
            "echo 'gh pr merge 5'",
            "grep -n 'gh pr merge' scripts/pre_git_hook.py",
            'gh issue edit 5 --title "gh pr merge docs"',
            "git commit -m 'docs: explain gh pr merge'",
        ):
            self.assertMergeReminder(command, expected=False)

    def test_dynamic_gh_command_passes_without_a_merge_reminder(self):
        for command in (
            "gh $CMD",
            "gh $SUB view 12",
            'gh "$1" list',
            "gh `echo pr` view 12",
        ):
            self.assertMergeReminder(command, expected=False)

    def test_merge_without_squash_gets_a_reminder(self):
        for command in (
            f"gh pr merge 5 --merge --match-head-commit {SHA}",
            f"gh pr merge 5 --rebase --match-head-commit {SHA}",
            f'echo "$(gh pr merge 5 --merge --match-head-commit {SHA})"',
            f"gh pr merge 5 --match-head-commit {SHA}; echo --squash",
            f"gh pr merge 5 --merge --squash=false --match-head-commit {SHA}",
            # The value of an option is not a flag.
            f"gh pr merge 5 --rebase --body --squash --match-head-commit {SHA}",
        ):
            self.assertMergeReminder(command, expected=True)

    def test_squash_merge_gets_no_reminder(self):
        for command in (
            f"gh pr merge 5 --squash --match-head-commit {SHA}",
            f"gh pr merge 5 --squash=true --match-head-commit {SHA}",
            f"gh pr merge 5 -s --match-head-commit {SHA}",
            # gh reads a bundle of short flags, such as `-d` and `-s`.
            f"gh pr merge 5 -sd --match-head-commit {SHA}",
            f"gh pr merge 5 -ds --match-head-commit {SHA}",
        ):
            self.assertMergeReminder(command, expected=False)

    def test_a_merge_and_a_comment_get_only_the_squash_reminder(self):
        self.assertMergeReminder(
            f"gh pr merge 5 --rebase --match-head-commit {SHA} && gh pr comment 5 --body x",
            expected=True,
        )

    def test_help_request_passes_with_no_reminder(self):
        # gh prints help and merges nothing, so it needs no pin (#1001).
        for command in (
            "gh pr merge --help",
            "gh pr merge -h",
            "gh pr merge --help | head -20",
            # gh prints help when a help flag is among the other flags.
            "gh pr merge 5 --squash --help",
            "gh pr merge 5 -sh",
            "gh pr merge 5 --help=true",
            # The help command of gh runs no command.
            "gh help pr merge",
        ):
            self.assertMergeReminder(command, expected=False)


class PullRequestMergeTests(PreGitHookTestCase):
    def test_blocks_a_merge_that_is_not_pinned_to_the_full_head_sha(self):
        # W1-04: a merge must name the reviewed head.
        for command in [
            "gh pr merge 1 --squash",
            "gh pr merge 1 --squash --match-head-commit abc1234",
            "gh -R owner/repo pr merge 1 --squash",
            "gh --repo=$REPO pr merge 1 --squash",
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

    def test_blocks_a_merge_with_a_help_word_that_is_no_help_flag(self):
        # gh merges here: a help word that is an option value, after `--`, or
        # turned off later is no help flag (#1001).
        for command in [
            "gh pr merge 5 --squash --help --help=false",
            "gh pr merge 5 --squash -t -h",
            "gh pr merge 5 --squash --body --help",
            "gh pr merge 5 --squash -bh",
            "gh pr merge --squash -- --help",
            'gh pr merge 5 --squash --help "$X"',
            "gh help pr merge && gh pr merge 5 --squash",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook({"tool_name": "Bash", "tool_input": {"command": command}})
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
