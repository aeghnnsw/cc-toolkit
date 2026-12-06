"""Safety guard tests of the rm check (`rm_policy`): wildcard, root, home,
current directory, parent directory, temporary directory, and protected
system path targets, also in the commands that wrappers, `find`, `xargs`,
launchers, and shells run."""

import os
import sys
import unittest
from unittest import mock

from safety_guard_support import SCRIPT, SafetyGuardTestCase

sys.path.insert(0, str(SCRIPT.parent))
try:
    from core_hooks_lib import rm_policy
finally:
    sys.path.pop(0)


class RmPolicyTests(SafetyGuardTestCase):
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

    def test_blocks_parent_traversal_from_macos_tmpdir(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_blocked(
            f"rm {temp_root}/../outside",
            "parent directory reference",
            env={"TMPDIR": temp_root},
        )

    def test_does_not_trust_broad_protected_tmpdir(self):
        cases = (
            ("/var", "/var/log/example", "protected system path /var"),
            (
                "/var/folders",
                "/var/folders/example",
                "protected system path /var",
            ),
            (
                "/var/log/example/T",
                "/var/log/example/T/candidate.json",
                "protected system path /var",
            ),
            ("/", "/etc/example", "protected system path /etc"),
            (
                "/private",
                "/private/var/log/example",
                "protected system path /private/var",
            ),
            (
                "/var/folders/8n/example/nested/T",
                "/var/folders/8n/example/nested/T/candidate.json",
                "protected system path /var",
            ),
        )
        for temp_root, target, reason in cases:
            with self.subTest(temp_root=temp_root):
                self.assert_blocked(
                    f"rm -rf {target}",
                    reason,
                    env={"TMPDIR": temp_root},
                )

    def test_does_not_allow_macos_tmpdir_sibling_prefix(self):
        temp_root = "/var/folders/8n/example/T"
        self.assert_blocked(
            f"rm -rf {temp_root}-other/candidate.json",
            "protected system path /var",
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
            "xargs echo rm /var/log/example",
            "timeout 5 echo rm /var/log/example",
            "sudo echo rm /var/log/example",
            'env echo -S "rm -rf /var/log/example"',
            'env echo --split-string "rm -rf /var/log/example"',
            'env -S "echo ; rm /var/log/example"',
            'fish --command="echo rm /var/log/example"',
            "gh issue create --title rm --body /var/log/example",
            "find /tmp -name rm -print",
            "watch -x echo rm /var/log/example",
            "watch -x echo ';' rm /var/log/example",
            "parallel echo rm /var/log/example ::: input",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_dangerous_rm_text_in_shell_comments(self):
        commands = (
            "echo ready # rm -rf /var/log/example",
            "echo ready # $(rm -rf /var/log/example)",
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
            "echo ready && rm -rf /var/log/example",
            "protected system path /var",
        )

    def test_blocks_protected_system_target_through_sudo(self):
        self.assert_blocked(
            "sudo rm -rf /var/log/example",
            "protected system path /var",
        )

    def test_blocks_rm_after_sudo_options_with_values(self):
        commands = (
            "sudo -D /tmp rm -rf /var/log/example",
            "sudo -nD /tmp rm -rf /var/log/example",
            "sudo -R /tmp/root rm -rf /var/log/example",
            "sudo -T 5 rm -rf /var/log/example",
            "sudo --command-timeout 5 rm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_protected_system_target_through_env(self):
        commands = (
            "env MODE=test rm -rf /var/log/example",
            "env -P /bin rm -rf /var/log/example",
            "env -ivP /bin rm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_after_shell_boundaries(self):
        commands = (
            "echo ready && rm /var/log/example",
            "false || rm /var/log/example",
            "echo ready; rm /var/log/example",
            "echo ready | rm /var/log/example",
            "echo ready\nrm /var/log/example",
            "(rm /var/log/example)",
            "echo `rm /var/log/example`",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_supported_rm_program_forms(self):
        commands = (
            "command rm /var/log/example",
            "/bin/rm /var/log/example",
            "MODE=test rm /var/log/example",
            "RM /var/log/example",
            "SUDO RM /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_shell_command_string(self):
        commands = (
            'bash -c "rm /var/log/example"',
            'sudo sh -c "rm /var/log/example"',
            'env MODE=test zsh -lc "rm /var/log/example"',
            'fish --command="rm /var/log/example"',
            'fish -C "rm /var/log/example"',
            'fish --init-command="rm /var/log/example"',
            'fish -ic "rm /var/log/example"',
            'bash +O extglob -c "rm /var/log/example"',
            'zsh +o aliases -c "rm /var/log/example"',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_command_string_launchers(self):
        commands = (
            'eval "rm -rf /var/log/example"',
            'env -S "rm -rf /var/log/example"',
            'env -S "rm -rf" /var/log/example',
            'env -S"rm -rf" /var/log/example',
            "env -S \"sh -c 'rm -rf /var/log/example'\"",
            'watch "rm -rf /var/log/example"',
            'xargs sh -c "rm -rf /var/log/example"',
            r'find /tmp -exec sh -c "rm -rf /var/log/example" \;',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_after_wrapper_options_with_values(self):
        commands = (
            "exec -a cleanup rm -rf /var/log/example",
            "time -o /tmp/timing rm -rf /var/log/example",
            "time -f %E rm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_invoked_by_xargs(self):
        commands = (
            "xargs -0 rm -rf /var/log/example",
            "xargs -a /tmp/input rm -rf /var/log/example",
            "xargs --arg-file /tmp/input rm -rf /var/log/example",
            "xargs -I {} rm -rf /var/log/example/{}",
            "xargs -0I {} rm -rf /var/log/example/{}",
            "xargs -J % rm -rf /var/log/example/%",
            "xargs --replace rm -rf /var/log/example",
            "xargs --eof rm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_invoked_by_find_exec(self):
        # `build` is a find root that is safe on every host. /tmp is not: it
        # is the temporary directory root on Linux, and is always blocked.
        commands = (
            (
                r"find build -name example -exec rm -rf /var/log/example {} \;",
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
            "timeout 5 rm -rf /var/log/example",
            "timeout -vk 1 5 rm -rf /var/log/example",
            "nice -n 10 rm -rf /var/log/example",
            "ionice -c 2 -n 7 rm -rf /var/log/example",
            "stdbuf -oL rm -rf /var/log/example",
            "stdbuf -o L rm -rf /var/log/example",
            "stdbuf --output L rm -rf /var/log/example",
            "chroot /tmp/root rm -rf /var/log/example",
            "watch -n 1 rm -rf /var/log/example",
            "watch -q 5 rm -rf /var/log/example",
            "watch --shotsdir /tmp rm -rf /var/log/example",
            "parallel rm -rf /var/log/example ::: input",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_shell_group_or_function(self):
        commands = (
            "{ rm /var/log/example; }",
            "cleanup() { rm /var/log/example; }; cleanup",
            "function cleanup { rm /var/log/example; }; cleanup",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_double_quoted_command_substitution(self):
        commands = (
            'echo "$(rm /var/log/example)"',
            'echo "`rm /var/log/example`"',
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_inside_process_substitution(self):
        commands = (
            "cat <(rm -rf /var/log/example)",
            "cat >(rm -rf /var/log/example)",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_allows_literal_or_nondestructive_process_substitution(self):
        commands = (
            'echo "<(rm -rf /var/log/example)"',
            "echo '>(rm -rf /var/log/example)'",
            "cat <(echo rm -rf /var/log/example)",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_allows_rm_text_inside_single_quotes(self):
        commands = (
            "echo '$(rm /var/log/example)'",
            "echo '`rm /var/log/example`'",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_allowed(command)

    def test_blocks_protected_target_after_quoted_hash_argument(self):
        self.assert_blocked(
            'rm "#placeholder" /var/log/example',
            "protected system path /var",
        )

    def test_blocks_protected_target_after_quoted_shell_punctuation(self):
        commands = (
            'rm ";" /var/log/example',
            'rm ">" /var/log/example',
            r"rm \; /var/log/example",
            'rm "\\`" /var/log/example',
            'echo "#"; rm -rf /var/log/example',
            "echo '# note' && rm -rf /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_protected_target_with_shell_redirections(self):
        commands = (
            "> /tmp/guard.log rm -rf /var/log/example",
            "rm -rf > /tmp/guard.log /var/log/example",
            "rm -rf 2> /dev/null /var/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_blocks_rm_split_across_line_continuation(self):
        commands = (
            "r\\\nm -rf /var/log/example",
            "rm -rf /va\\\nr/log/example",
        )
        for command in commands:
            with self.subTest(command=command):
                self.assert_blocked(command, "protected system path /var")

    def test_allows_protected_path_used_only_as_redirection(self):
        self.assert_allowed(
            "rm /tmp/candidate.json > /var/log/safety-guard-output"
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
            "_shell_tokens",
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
            "_shell_tokens",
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

    def test_blocks_existing_protected_target_categories(self):
        cases = (
            ("rm -rf /", "root directory"),
            ("rm -rf .", "current directory target"),
            ("rm -rf ..", "parent directory reference"),
            ("rm -rf ~", "home directory target"),
            ("rm -rf $HOME/work", "home directory target"),
            ("rm -rf /usr/local/example", "protected system path /usr"),
            ("rm -rf /var/log/example", "protected system path /var"),
            ("rm -rf //var/log/example", "protected system path /var"),
            ("rm -rf /etc/example", "protected system path /etc"),
            ("rm -rf ///etc/example", "protected system path /etc"),
            ("rm -rf /bin/example", "protected system path /bin"),
            ("rm -rf /sbin/example", "protected system path /sbin"),
            ("rm -rf /lib/example", "protected system path /lib"),
            ("rm -rf /opt/example", "protected system path /opt"),
            ("rm -rf /sys/example", "protected system path /sys"),
            ("rm -rf /proc/example", "protected system path /proc"),
            ("rm -rf /dev/example", "protected system path /dev"),
            ("rm -rf /boot/example", "protected system path /boot"),
        )
        for command, reason in cases:
            with self.subTest(command=command):
                self.assert_blocked(command, reason)


if __name__ == "__main__":
    unittest.main()
