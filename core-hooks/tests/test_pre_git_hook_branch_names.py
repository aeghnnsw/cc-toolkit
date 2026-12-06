"""Tests of the branch name rule of the git policy hook.

A new branch must start with a valid prefix. The tests cover each creation
form of `git checkout`, `git switch`, `git branch`, and `git worktree add`,
with options, git global options, quoted names, and a commit-ish.
"""
import unittest

from pre_git_hook_support import PreGitHookTestCase, run_blocked_hook, run_hook, run_hook_raw


class BranchNameTests(PreGitHookTestCase):
    def test_rename_to_invalid_branch_is_blocked(self):
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch -m old-name badname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_rename_to_valid_branch_is_allowed(self):
        # A valid branch name emits the "good practice" advisory (non-empty
        # JSON, no deny), so run_hook is safe here — the path is not silent.
        response = run_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git branch -m old-name feat-42-new"},
            }
        )
        self.assertNotIn("hookSpecificOutput", response)

    def test_tab_separator_is_still_detected(self):
        result = run_blocked_hook(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "git switch -c\tbadname"},
            }
        )
        self.assertIn("badname", result.stderr)

    def test_allows_valid_worktree_branch_after_options(self):
        # An option or a redirection is not the path or the commit-ish, so the
        # valid name is checked and the naming advisory fires.
        for command in [
            "git worktree add -q trees/bugfix-1-x -b bugfix-1-x",
            "git worktree add -f --lock trees/x -b feat-1-x",
            "git worktree add --lock --reason 'ci build' trees/feat-1-x",
            "git worktree add --quiet -b feat-1-x trees/x",
            "git worktree add -q trees/feat-1-x/",
            "git worktree add -q trees/feat-1-x > log.txt 2>&1",
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch Naming Convention", response.get("systemMessage", ""))

    def test_allows_detached_worktree(self):
        # A detached worktree creates no branch.
        for command in [
            "git worktree add --detach trees/x",
            "git worktree add -d trees/x HEAD~1",
            "git worktree add -fd trees/badname",
        ]:
            with self.subTest(command=command):
                result = run_hook_raw(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertEqual(result.stdout.strip(), "")

    def test_blocks_invalid_worktree_branch_after_options(self):
        for command in [
            "git worktree add -q trees/x -b badname",
            "git worktree add -q -B badname trees/feat-1-x",
            "git worktree add -q trees/badname",
            "git worktree add --lock --reason 'keep it' trees/badname",
            "git worktree add trees/badname/",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_blocks_invalid_branch_after_git_global_options(self):
        for command in [
            "git -C /repo checkout -b badname",
            "git -C /repo switch -c badname",
            "git -C /repo worktree add trees/x -b badname",
            'git -C "my repo" branch badname',
            "git -c core.hooksPath=/dev/null checkout -b badname",
            "git --git-dir=/repo/.git --work-tree=/repo branch badname",
            "git --git-dir /repo/.git branch -m old badname",
            "git --no-pager -C /repo switch -c badname",
            "cd /repo && git -C sub checkout -b badname",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_allows_valid_branch_after_git_global_options(self):
        for command in [
            "git -C /repo checkout -b feat-1-x",
            "git -C /repo worktree add -q trees/bugfix-1-x -b bugfix-1-x",
            "git -c user.name=x switch -c doc-1-x",
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch Naming Convention", response.get("systemMessage", ""))

    def test_allows_read_only_branch_commands_after_git_global_options(self):
        for command in [
            "git -C /repo branch -l",
            "git -C /repo branch --delete feat-1-x",
            "git -C /repo checkout master",
        ]:
            with self.subTest(command=command):
                result = run_hook_raw(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertEqual(result.stdout.strip(), "")

    def test_reads_many_git_global_options_quickly(self):
        # Option words that could also be option values must not make a
        # pattern that fails (here, checkout) backtrack exponentially.
        command = "git " + "-C -c --git-dir " * 30 + "branch badname"
        result = run_blocked_hook({"tool_name": "Bash", "tool_input": {"command": command}})
        self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_blocks_invalid_name_in_checkout_and_switch_creation_forms(self):
        # Options can come before or after the creating option, and its value
        # can be separate, stuck, or follow a bundle of flags.
        for command in [
            "git checkout -B badname",
            "git checkout --orphan badname",
            "git checkout --orphan=badname",
            "git checkout -q -b badname",
            "git checkout --track -b badname origin/main",
            "git checkout -bbadname",
            "git checkout -qb badname",
            "git switch -C badname",
            "git switch --create badname",
            "git switch --create=badname",
            "git switch --force-create badname",
            "git switch --orphan badname",
            "git switch -q -c badname",
            "git switch --no-guess -c badname",
            "git switch -qc badname",
            "git -C /repo switch --create badname",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_allows_valid_name_in_checkout_and_switch_creation_forms(self):
        for command in [
            "git checkout -B feat-1-x",
            "git checkout -q -b bugfix-2-y",
            "git checkout --orphan=doc-3-z",
            "git switch --create refactor-4-w",
            "git switch -qc chore-5-v",
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch Naming Convention", response.get("systemMessage", ""))

    def test_allows_checkout_and_switch_without_a_branch_creation(self):
        # After `--`, checkout reads paths, not options.
        for command in [
            "git checkout -q main",
            "git checkout -- -b",
            "git switch --detach HEAD~1",
            "git switch -",
        ]:
            with self.subTest(command=command):
                result = run_hook_raw(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertEqual(result.stdout.strip(), "")

    def test_blocks_invalid_name_after_git_branch_creation_options(self):
        # git creates a branch for each of these forms (git 2.52).
        for command in [
            "git branch -f badname",
            "git branch --force badname",
            "git branch --force badname HEAD~1",
            "git branch --no-color badname",
            "git branch -i badname",
            "git branch --abbrev=7 badname",
            "git branch --sort=refname badname",
            "git branch --sort refname badname",
            "git branch --no-create-reflog badname",
            "git branch --track badname origin/main",
            "git branch --track=inherit badname origin/main",
            "git branch -t badname origin/main",
            "git branch --no-track badname origin/main",
            "git branch -q badname",
            "git branch -fq badname",
            "git branch -v badname",
            "git branch --create-reflog badname",
            "git branch -- badname",
            "git branch -f -m old badname",
            "git -C /repo branch -f badname",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_allows_valid_name_after_git_branch_creation_options(self):
        for command in [
            "git branch -f feat-1-x",
            "git branch --track bugfix-2-y origin/main",
            "git branch -M old doc-3-z",
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch Naming Convention", response.get("systemMessage", ""))

    def test_allows_git_branch_commands_without_a_branch_creation(self):
        # These list, delete, or change upstream or description settings.
        for command in [
            "git branch -l",
            "git branch -l 'bad*'",
            "git branch --list 'bad*'",
            "git branch -vv",
            "git branch -D old",
            "git branch -D badname",
            "git branch -dr origin/badname",
            "git branch -a",
            "git branch -r",
            "git branch --contains HEAD",
            "git branch --no-contains HEAD",
            "git branch --merged main",
            "git branch --sort=-committerdate",
            "git branch --format '%(refname:short)'",
            "git branch -u origin/main",
            "git branch --set-upstream-to=origin/main badname",
            "git branch --unset-upstream badname",
            "git branch --edit-description",
            "git branch --show-current",
        ]:
            with self.subTest(command=command):
                result = run_hook_raw(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertEqual(result.stdout.strip(), "")

    def test_blocks_quoted_invalid_name_without_its_quotes(self):
        # The shell removes one level of quotes, so git sees `badname`.
        for command in [
            'git checkout -b "badname"',
            "git switch -c 'badname'",
            'git branch "badname"',
            "git branch -m old 'badname'",
            'git worktree add -b "badname" trees/x',
            'git worktree add "trees/badname"',
            "git checkout -b bad\"name\"",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_allows_quoted_valid_name(self):
        for command in [
            'git checkout -b "feat-1-x"',
            "git switch -c 'bugfix-2-y'",
            'git branch -m old "doc-3-z"',
            "git checkout -b feat-\"1\"-x",
            'git worktree add "trees/feat-1-x"',
            "git worktree add -b 'feat-1-x' \"trees/x\"",
            'git checkout "-b" feat-1-x',
        ]:
            with self.subTest(command=command):
                response = run_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch Naming Convention", response.get("systemMessage", ""))

    def test_allows_worktree_from_a_commit_ish(self):
        # With a commit-ish, git makes a local branch only by copying the name
        # of an existing remote-tracking branch, which is not a branch
        # creation, and it ignores the path name.
        for command in [
            "git worktree add trees/x HEAD",
            "git worktree add trees/x origin/main",
            "git worktree add trees/x HEAD~1",
            "git worktree add trees/badname 1a2b3c4",
            "git worktree add trees/x main",
            "git worktree add -f trees/x main",
            "git worktree add trees/x v1.2.0",
        ]:
            with self.subTest(command=command):
                result = run_hook_raw(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertEqual(result.stdout.strip(), "")

    def test_blocks_named_worktree_branch_with_a_commit_ish(self):
        for command in [
            "git worktree add -b badname trees/x origin/main",
            "git worktree add -qB badname trees/x HEAD",
            "git worktree add --orphan trees/badname",
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)

    def test_reads_many_options_and_quoted_parts_quickly(self):
        # Long runs of options or quoted parts must be read in linear time.
        for command in [
            "git checkout " + "-q " * 5000 + "-b badname",
            "git switch " + "--no-guess " * 5000 + "--create=badname",
            "git branch " + "-f " * 5000 + "badname",
            "git worktree add " + "--lock " * 5000 + "trees/badname",
            "git checkout -b bad" + '""' * 5000 + "name",
            "git checkout -b badname " + "'\"" * 5000,
        ]:
            with self.subTest(command=command[:40]):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn("Branch name 'badname' is invalid", result.stderr)
        # A long bundle of short options is read in linear time too; `-d` in
        # the bundle detaches the worktree.
        command = "git worktree add -" + "d" * 100000 + "1 trees/badname"
        result = run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})
        self.assertEqual(result.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
