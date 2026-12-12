"""Safety guard tests of the rm check (`rm_policy`): wildcard, root, home,
current directory, parent directory, temporary directory, and protected
system path targets, also in the commands that wrappers, `find`, `xargs`,
launchers, and shells run."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from safety_guard_support import SCRIPT, SafetyGuardTestCase

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import rm_policy
finally:
    sys.path.pop(0)


class RmPolicyTests(SafetyGuardTestCase):
    def test_allows_exact_home_descendants(self):
        for command in (
            "rm -f ~/Library/Preferences/local.example.plist",
            r'rm "$HOME/price-\$5.pdf"',
            'rm -f "$HOME/Downloads/old-report.pdf"',
            'rm -rf "${HOME}/old project/"',
        ):
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_exact_system_descendants(self):
        for command in (
            "rm -f /usr/local/bin/mytool",
            "rm -rf /opt/homebrew/var/run/x.pid",
            "rm -- /var/folders/8n/example/T/tool.X/file",
            "rm -rf /private/var/work/",
            "rm /etc/example",
            "rm '/opt/price$5'",
        ):
            with self.subTest(command=command):
                self.assert_allowed(command, env={"TMPDIR": "/tmp/sandbox"})

    def test_allows_explicit_file_beneath_macos_tmpdir(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_allowed(
            f"rm {temp_root}/candidate.json",
            env={"TMPDIR": temp_root},
        )

    def test_blocks_macos_tmpdir_root_itself(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_blocked(
            f"rm -rf {temp_root}",
            "temporary directory root",
            env={"TMPDIR": temp_root},
        )

    def test_blocks_macos_temp_root_when_sandbox_sets_tmpdir(self):
        for target in ("/var/folders/8n/example/T/", "/private/var/folders/8n/example/t"):
            with self.subTest(target=target):
                self.assert_blocked(
                    f"rm -rf {target}",
                    "temporary directory root",
                    env={"TMPDIR": "/tmp/sandbox"},
                )

    def test_blocks_aliases_of_home_and_temp_roots(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for variable, reason in (
                ("HOME", "home directory target"),
                ("TMPDIR", "temporary directory root"),
            ):
                root = base / variable
                root.mkdir()
                alias = base / variable.lower()
                if not alias.exists():
                    alias.symlink_to(root, target_is_directory=True)
                with self.subTest(variable=variable):
                    self.assert_blocked(
                        f'rm -rf "{alias}"', reason, env={variable: str(root)}
                    )

    def test_protected_root_inside_home_stays_blocked(self):
        self.assert_blocked(
            "rm -rf $HOME/var",
            "protected system path /private/var",
            env={"HOME": "/private"},
        )

    def test_blocks_parent_traversal_from_macos_tmpdir(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_blocked(
            f"rm {temp_root}/../outside",
            "parent directory reference",
            env={"TMPDIR": temp_root},
        )

    def test_blocks_configured_temp_root_under_protected_folder(self):
        for temp_root in (
            "/var/folders",
            "/var/log/example/T",
            "/private",
            "/var/folders/8n/example/nested/T",
        ):
            with self.subTest(temp_root=temp_root):
                self.assert_blocked(
                    f"rm -rf {temp_root}/",
                    "temporary directory root",
                    env={"TMPDIR": temp_root},
                )
                self.assert_allowed(
                    f"rm -rf {temp_root}/candidate.json",
                    env={"TMPDIR": temp_root},
                )

    def test_allows_exact_path_beside_macos_tmpdir(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_allowed(
            f"rm -rf {temp_root}-other/candidate.json",
            env={"TMPDIR": temp_root},
        )

    def test_allows_glob_in_later_command(self):
        self.assert_allowed("rm /tmp/a.txt /tmp/b.txt && ls /tmp/prefix*")

    def test_allows_rm_text_in_quoted_issue_title(self):
        self.assert_allowed(
            'gh issue create --title "safety_guard blocks rm under /var/folders"'
        )

    def test_allows_rm_text_in_nonexecuting_arguments(self):
        commands = (
            "xargs echo rm /var",
            "timeout 5 echo rm /var",
            "sudo echo rm /var",
            'env echo -S "rm -rf /var"',
            'env echo --split-string "rm -rf /var"',
            'env -S "echo ; rm /var"',
            'fish --command="echo rm /var"',
            "gh issue create --title rm --body /var",
            "find /tmp -name rm -print",
            "watch -x echo rm /var",
            "watch -x echo ';' rm /var",
            "parallel echo rm /var ::: input",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_dangerous_rm_text_in_shell_comments(self):
        commands = (
            "echo ready # rm -rf /var",
            "echo ready # $(rm -rf /var)",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_wildcard_owned_by_rm(self):
        self.assert_blocked(
            "rm -rf /tmp/prefix*",
            "wildcard rm target",
        )

    def test_blocks_protected_system_target_after_separator(self):
        self.assert_blocked(
            "echo ready && rm -rf /var",
            "protected system path /var",
        )

    def test_blocks_protected_system_target_through_sudo(self):
        self.assert_blocked(
            "sudo rm -rf /var",
            "protected system path /var",
        )

    def test_blocks_rm_after_sudo_options_with_values(self):
        commands = (
            "sudo -D /tmp rm -rf /var",
            "sudo -nD /tmp rm -rf /var",
            "sudo -R /tmp/root rm -rf /var",
            "sudo -T 5 rm -rf /var",
            "sudo --command-timeout 5 rm -rf /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_protected_system_target_through_env(self):
        commands = (
            "env MODE=test rm -rf /var",
            "env -P /bin rm -rf /var",
            "env -ivP /bin rm -rf /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_after_shell_boundaries(self):
        commands = (
            "echo ready && rm /var",
            "false || rm /var",
            "echo ready; rm /var",
            "echo ready | rm /var",
            "echo ready\nrm /var",
            "(rm /var)",
            "echo `rm /var`",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_supported_rm_program_forms(self):
        commands = (
            "command rm /var",
            "/bin/rm /var",
            "MODE=test rm /var",
            "RM /var",
            "SUDO RM /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_shell_command_string(self):
        commands = (
            'bash -c "rm /var"',
            'sudo sh -c "rm /var"',
            'env MODE=test zsh -lc "rm /var"',
            'fish --command="rm /var"',
            'fish -C "rm /var"',
            'fish --init-command="rm /var"',
            'fish -ic "rm /var"',
            'bash +O extglob -c "rm /var"',
            'zsh +o aliases -c "rm /var"',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_command_string_launchers(self):
        commands = (
            'eval "rm -rf /var"',
            'env -S "rm -rf /var"',
            'env -S "rm -rf" /var',
            'env -S"rm -rf" /var',
            "env -S \"sh -c 'rm -rf /var'\"",
            'watch "rm -rf /var"',
            'xargs sh -c "rm -rf /var"',
            r'find /tmp -exec sh -c "rm -rf /var" \;',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_after_wrapper_options_with_values(self):
        commands = (
            "exec -a cleanup rm -rf /var",
            "time -o /tmp/timing rm -rf /var",
            "time -f %E rm -rf /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_invoked_by_xargs(self):
        commands = (
            "xargs -0 rm -rf /var",
            "xargs -a /tmp/input rm -rf /var",
            "xargs --arg-file /tmp/input rm -rf /var",
            "xargs -I {} rm -rf /var/{}",
            "xargs -0I {} rm -rf /var/{}",
            "xargs -J % rm -rf /var/%",
            "xargs --replace rm -rf /var",
            "xargs --eof rm -rf /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_invoked_by_find_exec(self):
        # `build` is a find root that is safe on every host. /tmp is not: it
        # is the temporary directory root on Linux, and is always blocked.
        commands = (
            (
                r"find build -name example -exec rm -rf /var {} \;",
                "protected system path /var",
            ),
            (
                r"find /var/log/example -type f -exec rm -rf {} \;",
                "protected system path /var",
            ),
            (
                r"find build /etc/example -type f -exec rm -rf {} \;",
                "protected system path /etc",
            ),
            (
                r"find -L /var/log/example -type f -exec rm -rf {} \;",
                "protected system path /var",
            ),
            # `-exec` as the value of `-name` does not hide the real `-exec`
            # after it (#871).
            (
                r"find /var/log/example -name -exec -o -exec rm -rf {} \;",
                "protected system path /var",
            ),
        )
        for command, reason in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, reason)

    def test_allows_find_exec_rm_with_safe_placeholder_prefix(self):
        self.assert_allowed(
            r"find /var/log/example -type f "
            r"-exec rm -f /tmp/copies/{} \;"
        )

    def test_blocks_rm_through_common_process_wrappers(self):
        commands = (
            "timeout 5 rm -rf /var",
            "timeout -vk 1 5 rm -rf /var",
            "nice -n 10 rm -rf /var",
            "ionice -c 2 -n 7 rm -rf /var",
            "stdbuf -oL rm -rf /var",
            "stdbuf -o L rm -rf /var",
            "stdbuf --output L rm -rf /var",
            "chroot /tmp/root rm -rf /var",
            "watch -n 1 rm -rf /var",
            "watch -q 5 rm -rf /var",
            "watch --shotsdir /tmp rm -rf /var",
            "parallel rm -rf /var ::: input",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_shell_group_or_function(self):
        commands = (
            "{ rm /var; }",
            "cleanup() { rm /var; }; cleanup",
            "function cleanup { rm /var; }; cleanup",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_double_quoted_command_substitution(self):
        commands = (
            'echo "$(rm /var)"',
            'echo "`rm /var`"',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_process_substitution(self):
        commands = (
            "cat <(rm -rf /var)",
            "cat >(rm -rf /var)",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_allows_literal_or_nondestructive_process_substitution(self):
        commands = (
            'echo "<(rm -rf /var)"',
            "echo '>(rm -rf /var)'",
            "cat <(echo rm -rf /var)",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_rm_text_inside_single_quotes(self):
        commands = (
            "echo '$(rm /var)'",
            "echo '`rm /var`'",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_protected_target_after_quoted_hash_argument(self):
        self.assert_blocked(
            'rm "#placeholder" /var',
            "protected system path /var",
        )

    def test_blocks_protected_target_after_quoted_shell_punctuation(self):
        commands = (
            'rm ";" /var',
            'rm ">" /var',
            r"rm \; /var",
            'rm "\\`" /var',
            'echo "#"; rm -rf /var',
            "echo '# note' && rm -rf /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_protected_target_with_shell_redirections(self):
        commands = (
            "> /tmp/guard.log rm -rf /var",
            "rm -rf > /tmp/guard.log /var",
            "rm -rf 2> /dev/null /var",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_split_across_line_continuation(self):
        commands = (
            "r\\\nm -rf /var",
            "rm -rf /va\\\nr",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_allows_protected_path_used_only_as_redirection(self):
        self.assert_allowed(
            "rm /tmp/candidate.json > /var"
        )

    def test_blocks_malformed_rm_shell_text(self):
        self.assert_blocked(
            'rm "/var/log/example',
            "unparseable rm command",
        )
        self.assert_blocked(
            'r\\\nm -rf "/var/log/example',
            "unparseable rm command",
        )

    def test_blocks_tmp_itself_when_tmpdir_is_a_folder_below_it(self):
        # A sandbox can set TMPDIR to a folder below /tmp. /tmp is then not
        # the temporary directory root, but other sessions still use it.
        temp_dir = "/tmp/claude-501/example"
        commands = (
            "rm -rf /tmp",
            "rm -rf /tmp/",
            "rm -rf /private/tmp",
            r"find /tmp -type f -exec rm -f {} \;",
        )
        with mock.patch.dict(os.environ, {"TMPDIR": temp_dir}), mock.patch(
            "tempfile.gettempdir", return_value=temp_dir
        ):
            for command in commands:
                with self.subTest(command=command):
                    self.assertEqual(
                        rm_policy.dangerous_rm_reason(command),
                        "temporary directory root",
                    )
            self.assertIsNone(rm_policy.dangerous_rm_reason("rm /tmp/candidate.json"))
            self.assertIsNone(rm_policy.dangerous_rm_reason(f"rm -rf {temp_dir}/work"))

    def test_unexpected_parser_exception_fails_closed(self):
        commands = (
            "rm -rf /var/log/example",
            "r\\\nm -rf /var/log/example",
            "r\\m -rf /var/log/example",
            "r''m -rf /var/log/example",
            "rm>/tmp/out -rf /var/log/example",
            "echo ready",
        )
        with mock.patch.object(
            rm_policy,
            "shell_tokens",
            side_effect=RuntimeError("synthetic parser failure"),
        ):
            for command in commands:
                with self.subTest(command=command):
                    self.assertEqual(
                        rm_policy.dangerous_rm_reason(command),
                        "shell command safety analysis failed",
                    )

    def test_malformed_shell_input_blocks_only_removals(self):
        """Malformed input blocks a removal the tokenizer could not read.

        `ValueError` is how the tokenizer reports malformed input, including an
        obfuscated removal. Text it rejects without a removal command removes
        nothing, so it stays allowed (issue #236).
        """
        removals = (
            "rm -rf /var/log/example",
            "r\\\nm -rf /var/log/example",
            "r\\m -rf /var/log/example",
            "r''m -rf /var/log/example",
            "rm>/tmp/out -rf /var/log/example",
        )
        with mock.patch.object(
            rm_policy,
            "shell_tokens",
            side_effect=ValueError("synthetic malformed shell input"),
        ):
            for command in removals:
                with self.subTest(command=command):
                    self.assertEqual(
                        rm_policy.dangerous_rm_reason(command),
                        "unparseable rm command",
                    )
            for command in ("echo ready", "git commit -m \"it's ready\""):
                with self.subTest(command=command):
                    self.assertIsNone(rm_policy.dangerous_rm_reason(command))

    def test_allows_explicit_tmp_file_for_claude_bash(self):
        self.assert_allowed(
            "rm /tmp/candidate.json",
            tool_name="Bash",
        )

    def test_allows_similarly_named_home_variables(self):
        commands = (
            "rm -rf $HOMEBREW_CACHE/downloads/candidate.tar.gz",
            "rm -rf $HOMEBREW_PREFIX/var/log/example",
            "rm -rf $HOMEDRIVE/example",
            "rm -rf ${HOMEBREW_CACHE}/downloads/candidate.tar.gz",
            "rm -rf ${HOMEDRIVE}/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_home_variable_with_adjacent_expansion(self):
        commands = (
            "rm -rf $HOME${UNSET}/work",
            "rm -rf ${HOME}${UNSET}",
            "rm -rf $HOME$UNSET",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "home directory target")

    def test_blocks_non_exact_descendants(self):
        for command, reason in (
            ("rm ~/Downloads/*", "wildcard rm target"),
            ("rm ~/../work", "parent directory reference"),
            ('rm -rf "$HOME/$name"', "home directory target"),
            ("rm -rf ~/$(name)", "home directory target"),
            ("rm -rf /dev/<(echo name)", "protected system path /dev"),
            ("rm -rf /opt/{a,b}", "protected system path /opt"),
            ("rm -rf /var/log/?", "protected system path /var"),
            ("rm -rf /usr/[ab]", "protected system path /usr"),
            ('rm -rf /usr/local/tool "/etc/${name}"', "protected system path /etc"),
            ("xargs -I ITEM rm ~/ITEM", "home directory target"),
        ):
            with self.subTest(command=command):
                self.assert_blocked(command, reason)

    def test_blocks_home_and_temporary_roots_by_path(self):
        env = {"HOME": "/home/example", "TMPDIR": "/home/example/tmp"}
        for target in ("/home/example", "/home/example/$name"):
            with self.subTest(target=target):
                self.assert_blocked(f"rm -rf {target}", "home directory target", env=env)
        for target in ("~/tmp", "$HOME/tmp", "${HOME}/tmp/"):
            with self.subTest(target=target):
                self.assert_blocked(f"rm -rf {target}", "temporary directory root", env=env)

    def test_blocks_existing_protected_target_categories(self):
        cases = (
            ("rm -rf /", "root directory"),
            ("rm -rf .", "current directory target"),
            ("rm -rf ..", "parent directory reference"),
            ("rm -rf ~", "home directory target"),
            ("rm -rf ~/", "home directory target"),
            ("rm -rf $HOME", "home directory target"),
            ('rm -rf "${HOME}/"', "home directory target"),
            ("rm -rf ~//./", "home directory target"),
            ("rm -rf /private/var", "protected system path /private/var"),
            ("rm -rf /usr/./", "protected system path /usr"),
            ("rm -rf /usr", "protected system path /usr"),
            ("rm -rf /var", "protected system path /var"),
            ("rm -rf //var", "protected system path /var"),
            ("rm -rf /etc", "protected system path /etc"),
            ("rm -rf ///etc", "protected system path /etc"),
            ("rm -rf /bin", "protected system path /bin"),
            ("rm -rf /sbin", "protected system path /sbin"),
            ("rm -rf /lib", "protected system path /lib"),
            ("rm -rf /opt", "protected system path /opt"),
            ("rm -rf /sys", "protected system path /sys"),
            ("rm -rf /proc", "protected system path /proc"),
            ("rm -rf /dev", "protected system path /dev"),
            ("rm -rf /boot", "protected system path /boot"),
        )
        for command, reason in cases:
            with self.subTest(command=command):
                self.assert_blocked(command, reason)


if __name__ == "__main__":
    unittest.main()
