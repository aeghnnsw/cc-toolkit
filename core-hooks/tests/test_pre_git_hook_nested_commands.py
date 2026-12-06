"""Tests of the commands that the git policy hook finds in other commands.

Each rule reads a command after a wrapper or a program path, in a shell
string, in an `eval` or `trap` string, in a shell that reads standard input,
and in a command or process substitution. Text that is nested past the limit
is unreadable.
"""
import sys
import tempfile
import unittest
from pathlib import Path

from pre_git_hook_support import SCRIPT, SHA, PreGitHookTestCase, run_blocked_hook, run_hook_raw

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import command_wrappers, shell_lexer
finally:
    sys.path.pop(0)


class NestedCommandTests(PreGitHookTestCase):
    def test_reads_commands_after_wrappers_launchers_and_program_paths(self):
        # A wrapper, a shell string, or a program path must not hide a
        # contribution command from any of the #455 checks.
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
        link = "Generated with [Claude Code](https://claude.com/claude-code)"
        with tempfile.TemporaryDirectory() as cwd:
            Path(cwd, "bad.md").write_text(f"Fix typo\n\n{trailer}\n")
            for command, reason in [
                (f'timeout 60 git commit -m "Fix" -m "{trailer}"', "AI tool attribution"),
                (f'nice -n 5 git commit -m "Fix" -m "{trailer}"', "AI tool attribution"),
                (f'/usr/bin/git commit -m "Fix" -m "{trailer}"', "AI tool attribution"),
                (f'\\git commit -m "Fix" -m "{trailer}"', "AI tool attribution"),
                (f'/opt/homebrew/bin/gh pr create --title x --body "{link}"', "AI tool attribution"),
                ("bash -c 'git commit -F bad.md'", "AI tool attribution"),
                ("env GH_TOKEN=x gh pr merge 1 --squash", "--match-head-commit"),
                ("bash -c 'gh pr merge 1 --squash'", "--match-head-commit"),
                ("timeout 60 gh pr merge 1 --squash", "--match-head-commit"),
                ("/opt/homebrew/bin/gh pr merge 1 --squash", "--match-head-commit"),
                ('timeout 60 gh pr create --title x --body "## Test plan"', "Test plan"),
                ("timeout 5 git add .", "Bulk git add"),
            ]:
                with self.subTest(command=command):
                    result = run_blocked_hook(
                        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
                    )
                    self.assertIn(reason, result.stderr)
        for command in [
            "rg -n 'git commit.*Co-Authored-By: Claude' -- docs",
            "timeout 5 rg -n 'gh pr merge 1 --squash' docs",
            "command -v gh",
            # A wrapper alone does not start the whole-command search.
            "timeout 60 git grep -n -E 'git commit.*Co-Authored-By: Claude' -- '*.md'",
            "nice rg -n 'git commit.*Co-Authored-By: Claude' -- docs",
            "timeout 10 git cat-file commit HEAD | grep -i 'Co-Authored-By: Claude'",
            "timeout 60 python3 - <<'EOF'\nprint(\"git commit -m 'x' -m 'Co-Authored-By: Claude'\")\nEOF",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_reads_shell_strings_and_shells_that_read_standard_input(self):
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
        for command, reason in [
            # A shell with no `-c` string runs commands the hook cannot read.
            (f"bash <<'EOF'\ngit commit -m Fix -m '{trailer}'\nEOF", "AI tool attribution"),
            (f"eval 'git commit -m Fix -m \"{trailer}\"'", "AI tool attribution"),
            ("bash -o pipefail -c 'gh pr merge 1 --squash'", "--match-head-commit"),
            ("bash -c -- 'gh pr merge 1 --squash'", "--match-head-commit"),
            # The shell runs the trap string as code (#913).
            ("trap 'gh pr merge 5 --squash' EXIT", "--match-head-commit"),
            ("trap -- 'gh pr merge 5 --squash' INT TERM", "--match-head-commit"),
            ("builtin trap 'gh pr merge 5 --squash' EXIT", "--match-head-commit"),
            ("trap {fd}>/dev/null 'gh pr merge 5 --squash' EXIT", "--match-head-commit"),
            (f"trap 'git commit -m Fix -m \"{trailer}\"' EXIT", "AI tool attribution"),
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook(
                    {"tool_name": "Bash", "tool_input": {"command": command}}
                )
                self.assertIn(reason, result.stderr)
        # A pinned merge in a trap string stays allowed.
        run_hook_raw({"tool_name": "Bash", "tool_input": {
            "command": f"trap 'gh pr merge 5 --squash --match-head-commit {SHA}' EXIT"}})

    def test_reads_the_commands_in_command_and_process_substitutions(self):
        # Bash and zsh run the command in each substitution, so each rule
        # reads it, as it reads a `sh -c` string.
        merge = "gh pr merge 5 --squash"
        trailer = "Co-Authored-By: Claude <noreply@anthropic.com>"
        for command, reason in [
            (f"echo `{merge}`", "--match-head-commit"),
            (f'echo "$({merge})"', "--match-head-commit"),
            (f"x=$({merge})", "--match-head-commit"),
            (f"x=`{merge}`", "--match-head-commit"),
            (f"echo $(echo $({merge}))", "--match-head-commit"),
            (f'[ -n "$({merge})" ]', "--match-head-commit"),
            (f"for i in $({merge}); do :; done", "--match-head-commit"),
            (f"echo $(sh -c '{merge}')", "--match-head-commit"),
            (f"cat <({merge})", "--match-head-commit"),
            (f"echo hi > >({merge})", "--match-head-commit"),
            (f"echo =({merge})", "--match-head-commit"),  # zsh only
            # The shell expands a body whose operator word has no quote.
            (f"cat <<EOF\nit's $({merge})\nEOF", "--match-head-commit"),
            (f"git commit -m \"$(cat <<'EOF'\nit's\nEOF\n)\" && echo $({merge})",
             "--match-head-commit"),
            # A substitution in the pin is no pin (#710).
            (f'{merge} --match-head-commit "$(gh pr view 5 --json headRefOid --jq .headRefOid)"',
             "--match-head-commit"),
            ("echo `git add .`", "Bulk git add"),
            ("echo $(git add -A)", "Bulk git add"),
            ("echo $(git checkout -b bad-name)", "Branch name 'bad-name' is invalid"),
            (f'echo $(git commit -m Fix -m "{trailer}")', "AI tool attribution"),
            ('echo $(gh pr create --title t --body "## Test plan")', "Test plan"),
            ("echo $(git grep -E '\\<foo')", "`git grep -E` reads `\\<`"),
            # A `)` in a comment, a `$((` that is no arithmetic, an escaped
            # backtick in backticks, and a `$'...'` string end no
            # substitution early, and a `\$` in a string of `eval`, `trap`,
            # or `sh -c` loses its backslash there.
            (f'echo "$(echo hi # )\n{merge})"', "--match-head-commit"),
            (f"echo $(({merge}) )", "--match-head-commit"),
            ("echo $((git add .) )", "Bulk git add"),
            (f"echo $(( $({merge}) + 1 ))", "--match-head-commit"),
            (f"echo `echo \\`{merge}\\``", "--match-head-commit"),
            (f"echo $'\\'' $({merge}) ''", "--match-head-commit"),
            (f'eval "echo \\$({merge})"', "--match-head-commit"),
            (f'sh -c "echo \\$({merge})"', "--match-head-commit"),
            (f'trap "echo \\$({merge})" EXIT', "--match-head-commit"),
            (f"eval echo \\$\\({merge}\\)", "--match-head-commit"),
            ("trap echo\\ \\$\\(git\\ add\\ .\\) EXIT", "Bulk git add"),
            # The patterns of `case` end in a `)` that closes nothing, and an
            # unclosed substitution has no end.
            (f'echo "$(case x in x) echo hi;; esac\n{merge})"', "cannot read this command"),
            (f"echo $({merge}", "cannot read this command"),
        ]:
            with self.subTest(command=command):
                result = run_blocked_hook({"tool_name": "Bash", "tool_input": {"command": command}})
                self.assertIn(reason, result.stderr)
        for command in [
            f"echo $({merge} --match-head-commit {SHA})",
            f"echo '$({merge})'",
            f"echo \\`{merge}\\`",
            "echo $(git switch -c feat-ok)",
            f"git commit -m \"$(cat <<'EOF'\nfix: say {merge}\nEOF\n)\"",
            # A quoted body is data, also where it names a command (#262).
            "git commit -F - <<'EOF'\nfix: block `git add .` and $(git add -A)\nEOF",
            f"arr=({merge})",
            f"echo hi # $({merge})",
        ]:
            with self.subTest(command=command):
                run_hook_raw({"tool_name": "Bash", "tool_input": {"command": command}})

    def test_blocks_text_past_the_nesting_limit_as_unreadable(self):
        merge = "gh pr merge 5 --squash"
        for name, nested in (
            ("eval", lambda depth: "eval " * depth + merge),
            ("substitution", lambda depth: "echo $(" * depth + merge + ")" * depth),
        ):
            for depth, reason in (
                (command_wrappers.MAX_NESTED_SHELL_DEPTH, "--match-head-commit"),
                (command_wrappers.MAX_NESTED_SHELL_DEPTH + 1, shell_lexer.UNREADABLE_REASON),
            ):
                with self.subTest(nesting=name, depth=depth):
                    result = run_blocked_hook(
                        {"tool_name": "Bash", "tool_input": {"command": nested(depth)}}
                    )
                    self.assertIn(reason, result.stderr)


if __name__ == "__main__":
    unittest.main()
