"""Tests of the contribution message checks of the git policy hook.

Commit messages, issue and pull request text, and body files must have no
AI tool attribution. A pull request description must have no test plan
section. A clean contribution command gets the contribution reminder.
"""
import tempfile
import unittest
from pathlib import Path

from pre_git_hook_support import (
    SHA,
    PreGitHookTestCase,
    codex_payload,
    run_blocked_hook,
    run_hook,
    run_hook_raw,
)


class ContributionMessageTests(PreGitHookTestCase):
    def test_blocks_attribution_in_gh_pr_edit(self):
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr edit 1 --body "Generated with Claude Code"'},
            }
        )
        self.assertIn("AI tool attribution detected", result.stderr)

    def test_blocks_attribution_in_gh_pr_comment(self):
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr comment 1 --body "noreply@anthropic.com"'},
            }
        )
        self.assertIn("AI tool attribution detected", result.stderr)

    def test_clean_gh_pr_edit_is_allowed(self):
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr edit 1 --body "Fix typo in README"'},
            }
        )
        # Advisory message fires, but the operation is not denied.
        self.assertReminds(response, "Contribution Guidelines")

    def test_blocks_attribution_despite_spaces_and_global_flags(self):
        # The guard must survive extra whitespace and gh global flags placed
        # before the `pr` subcommand (e.g. `gh -R owner/repo pr edit`).
        for command in [
            'gh  pr  edit 1 --body "Generated with Claude Code"',
            'gh -R owner/repo pr edit 1 --body "Generated with Claude Code"',
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("AI tool attribution detected", result.stderr)

    def test_clean_git_commit_gets_advisory(self):
        # The other half of is_contribution_cmd: a clean commit is allowed with
        # the advisory, not denied or silently passed.
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'git commit -m "Fix typo in README"'},
            }
        )
        self.assertReminds(response, "Contribution Guidelines")

    def test_blocks_attribution_in_gh_pr_review(self):
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr review 1 --comment --body "Generated with Claude Code"'},
            }
        )
        self.assertIn("AI tool attribution detected", result.stderr)

    def test_blocks_attribution_in_compound_edit_then_merge(self):
        # A merge advisory must not short-circuit the attribution deny when both
        # appear in one compound command.
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr edit 1 --body "Generated with Claude Code" && gh pr merge 1'},
            }
        )
        self.assertIn("AI tool attribution detected", result.stderr)

    def test_allows_descriptive_ai_tool_mention_in_commit(self):
        # This repository develops Claude Code and Codex plugins, so a tool
        # name in a commit message describes the change (issue #236).
        for command in [
            'git commit -m "Add a skill that backs up the global Claude Code instruction file"',
            'git commit -m "core-hooks: document the Codex CLI hook payload"',
            'git commit -m "Support Claude Code and Codex marketplace registries"',
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertReminds(response, "Contribution Guidelines")

    def test_allows_descriptive_ai_tool_mention_in_pull_request_body(self):
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {
                    "command": 'gh pr create --title "Add Codex CLI support" --body "Ship the Claude Code hooks for the Codex CLI."'
                },
            }
        )
        self.assertReminds(response, "Contribution Guidelines")

    def test_reminder_reaches_the_agent_after_a_valid_branch(self):
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'git checkout -b feat-1-x && git commit -m "Fix typo"'},
            }
        )
        self.assertReminds(response, "Contribution Guidelines")

    def test_blocks_attribution_forms(self):
        # The message names the matched text, so that the agent need not read
        # the hook source (#687).
        for message, shown in [
            (
                "Generated with [Claude Code](https://claude.com/claude-code)",
                "Generated with [Claude Code",
            ),
            ("Created by Claude", "Created by Claude"),
            ("Written with Codex CLI", "Written with Codex CLI"),
            ("Co-authored by Codex", "Co-authored by Codex"),
            ("Co-Authored-By: Claude <claude@example.invalid>", "Co-Authored-By: Claude"),
            ("See https://claude.ai/code for details", "claude.ai/code"),
            ("See https://claude.com/claude-code", "claude.com/claude-code"),
            ("Reported-by: agent <noreply@anthropic.com>", "noreply@anthropic.com"),
            ("Reported-by: agent <noreply@openai.com>", "noreply@openai.com"),
        ]:
            with self.subTest(message=message):
                result = run_blocked_hook(
                    {
                        "tool_name": "Bash",
                        "tool_input": {
                            "command": f'git commit -m "Fix typo" -m "{message}"'
                        },
                    }
                )
                self.assertIn(f"AI tool attribution detected in git operation: '{shown}'.", result.stderr)

    def test_block_message_cuts_a_long_matched_text(self):
        trailer = "Co-Authored-By: " + "x " * 200 + "Claude"
        result = run_blocked_hook(
            {"tool_name": "Bash", "tool_input": {"command": f'git commit -m "Fix" -m "{trailer}"'}}
        )
        self.assertIn(f"'{trailer[:200]}...'", result.stderr)
        self.assertNotIn("x Claude", result.stderr)

    def test_blocks_the_codex_attribution_link_on_its_host(self):
        for text, shown in [
            ("https://openai.com/codex", "openai.com/codex"),
            ("https://www.openai.com/codex", "www.openai.com/codex"),
            ("Made with [Codex](https://openai.com/codex)", "openai.com/codex"),
            ("Made with [Codex](https://WWW.OpenAI.com/codex)", "WWW.OpenAI.com/codex"),
        ]:
            with self.subTest(text=text):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": f'git commit -m "Fix" -m "{text}"'}}
                )
                self.assertIn(f"'{shown}'", result.stderr)

    def test_allows_a_codex_docs_url_on_another_subdomain(self):
        url = "https://developers.openai.com/codex/hooks"
        with tempfile.TemporaryDirectory() as cwd:
            Path(cwd, "body.md").write_text(f"See the [Codex hooks docs]({url}).\n")
            for command in [
                f'git commit -m "Fix the hook" -m "See {url}"',
                'git commit -m "Fix" -m "See https://platform.openai.com/codex"',
                f'gh issue create --title "Fix the hook" --body "See [the docs]({url})."',
                "gh pr create --title x --body-file body.md",
                f'echo {url} && git commit -m "Fix the hook"',
            ]:
                with self.subTest(command=command):
                    response = run_hook(
                        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
                    )
                    self.assertReminds(response, "Contribution Guidelines")

    def test_allows_human_co_author_trailer(self):
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {
                    "command": 'git commit -m "Fix typo" -m "Co-Authored-By: Jamie Doe <jamie@example.invalid>"'
                },
            }
        )
        self.assertReminds(response, "Contribution Guidelines")

    def test_blocks_attribution_after_an_earlier_trailer_or_gh_word(self):
        # The patterns search on from the first trailer on a line and the first
        # `gh` word in a command segment, so later text must still count.
        for command in [
            'git commit -m "Fix typo" -m "Co-Authored-By: Jamie Doe, Co-Authored-By: Claude"',
            'echo gh; gh pr edit 1 --body "Generated with Claude Code"',
            'GH_REPO=cli/gh gh pr edit 1 --body "Generated with Claude Code"',
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("AI tool attribution detected", result.stderr)

    def test_reads_long_attribution_lookalikes_quickly(self):
        # A failed search must not rescan the rest of the line or segment from
        # each trailer or `gh` word. That quadratic search took about 200 s on
        # each command, past the process timeout.
        with self.subTest("trailers"):
            command = 'git commit -m "' + "Co-Authored-By: x " * 25000 + '"'
            response = run_hook({"tool_name": "Bash", "tool_input": {"command": command}})
            self.assertIn("Contribution Guidelines", response.get("systemMessage", ""))
        with self.subTest("gh words"):
            command = "gh pr " * 50000
            result = run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})
            self.assertEqual(result.stdout.strip(), "")

    def test_allows_attribution_text_outside_a_contribution_command(self):
        # W3-04 g11 and x11: a search or a script that only mentions a commit
        # and a trailer commits nothing.
        for command in [
            "git grep -n -E 'git commit.*Co-Authored-By: Claude' -- '*.md'",
            "python3 - <<'EOF'\nprint(\"git commit -m 'x' -m 'Co-Authored-By: Claude'\")\nEOF",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_blocks_attribution_in_each_contribution_command(self):
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
        link = "Generated with [Claude Code](https://claude.com/claude-code)"
        for command in [
            f"git commit -F - <<'EOF'\nFix typo\n\n{trailer}\nEOF",
            f'git -C trees/doc-x commit -m "Fix typo" -m "{trailer}"',
            f'GIT_AUTHOR_DATE=now git commit -m "Fix typo" -m "{trailer}"',
            f'MSG="{trailer}"; git commit -m "$MSG"',
            f"bash -c 'git commit -m \"Fix typo\" -m \"{trailer}\"'",
            # W3-15 g18 and g19: issue text and the squash commit message.
            f'gh issue create --title "Fix typo" --body "{link}"',
            f'gh issue comment 1 --body "{link}"',
            f'gh issue edit 1 --body "{link}"',
            f'gh pr merge 12 --squash --match-head-commit {SHA} --body "{trailer}"',
            f'gh pr merge 12 --squash --match-head-commit {SHA} --subject "{link}"',
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("AI tool attribution detected", result.stderr)

    def test_reads_body_files_against_the_payload_cwd(self):
        # W3-08 g26 and g27: the form that the repository recommends.
        with tempfile.TemporaryDirectory() as cwd:
            Path(cwd, "sub").mkdir()
            Path(cwd, "bad.md").write_text("Fix typo\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
            Path(cwd, "sub", "bad.md").write_text("Generated with Claude Code\n")
            Path(cwd, "clean.md").write_text("Fix typo\n\nCo-Authored-By: Jamie Doe <jamie@example.invalid>\n")
            Path(cwd, "plan.md").write_text("## Summary\n\nFix.\n\n## Test plan\n\n- Run it.\n")
            for command, reason in [
                ("gh pr create --title x --body-file bad.md", "AI tool attribution"),
                ("gh pr comment 1 -F bad.md", "AI tool attribution"),
                ("gh issue create --title x --body-file=bad.md", "AI tool attribution"),
                ("git commit -F bad.md", "AI tool attribution"),
                ("git commit --file=bad.md", "AI tool attribution"),
                ("git -C sub commit -F bad.md", "AI tool attribution"),
                ("gh pr create --title x --body-file plan.md", "Test plan"),
            ]:
                for payload in (
                    {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd},
                    dict(codex_payload(command), cwd=cwd),
                ):
                    with self.subTest(command=command, tool=payload["tool_name"]):
                        result = run_blocked_hook(payload)
                        self.assertIn(reason, result.stderr)
            for command in [
                "gh pr create --title x --body-file clean.md",
                "git commit -F clean.md",
                # A missing file can be one that the same command writes.
                "git commit -F missing.md",
                "git commit -F -",
            ]:
                with self.subTest(command=command):
                    run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd})

    def test_blocks_a_test_plan_heading_in_a_pull_request_body(self):
        # W3-16 g20.
        for command in [
            'gh pr create --title x --body "## Summary\nFix.\n\n## Test plan\n- Run it."',
            'gh pr edit 1 --body "### Test Plan\n- Run it."',
            "gh pr create --title x --body-file - <<'EOF'\nFix.\n\n## Test plan\nEOF",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Test plan", result.stderr)
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": 'gh pr create --title x --body "No test plan is needed for a typo."'},
            }
        )
        self.assertReminds(response, "Contribution Guidelines")


if __name__ == "__main__":
    unittest.main()
