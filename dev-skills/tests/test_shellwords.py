"""Checks for dev_skills_lib.shellwords, the shell lexer of the two dev-skills hooks.

The table cases call the public functions of the module. The missing-module cases run each hook from a copy of the
scripts folder without the module, as a process with a JSON payload on stdin, as Claude Code does: each safety check
must fail closed for the calls that it checks, and pass the other calls.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from dev_skills_lib import shellwords  # noqa: E402

UNSET = "SHELLWORDS_TEST_UNSET"
SHA = "a" * 40


class SplitWordsTests(unittest.TestCase):
    def test_simple_commands(self):
        cases = [
            ("echo 'a b' \"c d\"", None, ["echo", "a b", "c d"]),
            ('echo "x\\"y" a\\ b', None, ["echo", 'x"y', "a b"]),
            ("echo $NAME ${NAME}x", {"NAME": "v"}, ["echo", "v", "vx"]),
            ('echo "$NAME"', {"NAME": "a b"}, ["echo", "a b"]),
            ("echo $NAME", {"NAME": "a b"}, None),
            (f"echo ${UNSET}", None, None),
            ("echo $NAME", {"NAME": None}, None),
            ("ls ~/x ~", None, ["ls", "/home/u/x", "/home/u"]),
            ("ls ~user/x", None, None),
            ("a; b", None, None),
            ("a && b", None, None),
            ("a | b", None, None),
            ("echo $(id)", None, None),
            ('echo "$(id)"', None, None),
            ("echo `id`", None, None),
            ("cat <<EOF\nx\nEOF", None, None),
            ("cat <<'EOF'\nx\nEOF", None, None),
            ("cat <<-EOF\n\tx\n\tEOF", None, None),
            ("A=1 echo x", None, None),
            ("echo A=1", None, ["echo", "A=1"]),
            ("echo 'open", None, None),
        ]
        os.environ.pop(UNSET, None)
        with mock.patch.dict(os.environ, {"HOME": "/home/u"}):
            for command, variables, expected in cases:
                with self.subTest(command=command, variables=variables):
                    self.assertEqual(shellwords.split_words(command, variables), expected)

    def test_expand_returns_the_value_and_the_next_index(self):
        self.assertEqual(shellwords.expand("$A/x", 0, quoted=False, variables={"A": "v"}), ("v", 2))
        self.assertEqual(shellwords.expand("${A}x", 0, quoted=False, variables={"A": "v"}), ("v", 4))
        self.assertEqual(shellwords.expand("$ x", 0, quoted=False), ("$", 1))
        self.assertEqual(shellwords.expand('$"', 0, quoted=True), ("$", 1))
        self.assertEqual(shellwords.expand("${A", 0, quoted=False, variables={"A": "v"}), (None, 0))

    def test_word_value_reads_one_raw_word(self):
        self.assertEqual(shellwords.word_value('"$S"/x', {"S": "a"}), "a/x")
        self.assertEqual(shellwords.word_value("A=1", {}), "A=1")
        self.assertIsNone(shellwords.word_value("a b", {}))


class CommandTokensTests(unittest.TestCase):
    def test_tokens(self):
        cases = [
            ("a 'b c'; d", [("word", "a"), ("word", "'b c'"), ("op", ";"), ("word", "d")]),
            ("a && b || c", [("word", "a"), ("op", "&&"), ("word", "b"), ("op", "||"), ("word", "c")]),
            ("a | b |& c &", [("word", "a"), ("op", "|"), ("word", "b"), ("op", "|&"), ("word", "c"),
                              ("op", "&")]),
            ('a "$X" ${Y} # note', [("word", "a"), ("word", '"$X"'), ("word", "${Y}")]),
            ("a 2>&1 > out\nb", [("word", "a"), ("op", "\n"), ("word", "b")]),
            ("cat <<< x", [("word", "cat")]),
            ("echo $(id)", None),
            ('echo "$(id)"', None),
            ("echo `id`", None),
            ("(a)", None),
            ("cat <(a)", None),
            ("cat <<EOF\nx\nEOF", None),
            ("cat <<'EOF'\nx\nEOF", None),
            ("cat <<-EOF\n\tx\n\tEOF", None),
            ("a >", None),
            ("echo 'open", None),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(shellwords.command_tokens(command), expected)


class AssignmentTests(unittest.TestCase):
    def test_assignment_forms(self):
        for word, assignment, append in [("A=1", True, False), ("A_b2=", True, False), ("1A=x", False, False),
                                         ("A+=1", False, True), ("é=1", False, False), ("echo", False, False)]:
            with self.subTest(word=word):
                self.assertEqual(shellwords.is_assignment(word), assignment)
                self.assertEqual(shellwords.appends(word), append)


class CommandListTests(unittest.TestCase):
    def test_command_lists(self):
        os.environ.pop(UNSET, None)
        cases = [
            ("S=x; python3 $S start", [(["python3", "x", "start"], "/r")]),
            ("export S=x && python3 \"$S\" start", [(["python3", "x", "start"], "/r")]),
            (f"{UNSET}=x echo ${UNSET}", [(["echo", None], "/r")]),
            (f"{UNSET}=x | echo ${UNSET}", [(["echo", None], "/r")]),
            ("cd sub && ls; pwd", [(["cd", "sub"], "/r"), (["ls"], None), (["pwd"], None)]),
            ("a | b", [(["a"], "/r"), (["b"], "/r")]),
            ("ls; exit; rm x", [(["ls"], "/r")]),
            ("eval x", None),
            ("{ ls; }", None),
            ("IFS=: ls", None),
            ("A+=1", None),
            ("a ;; b", None),
            ("echo $(id)", None),
            ("cat <<'EOF'\nx\nEOF", None),
        ]
        for command, expected in cases:
            with self.subTest(command=command):
                self.assertEqual(shellwords.command_list(command, "/r"), expected)


class ToolArgumentTests(unittest.TestCase):
    def test_shell_words_reads_the_command_and_the_folder(self):
        self.assertEqual(shellwords.shell_words({"command": "ls -l"}, "command", "/r"), (["ls", "-l"], "/r"))
        self.assertEqual(shellwords.shell_words({"cmd": ["bash", "-lc", "python3 'a b' x"], "workdir": "sub"},
                                                "cmd", "/r"), (["python3", "a b", "x"], "/r/sub"))
        self.assertEqual(shellwords.shell_words({"command": "a; b", "Cwd": "/w"}, "command", None), (None, "/w"))
        with self.assertRaises(ValueError):
            shellwords.shell_words({"command": 5}, "command", "/r")

    def test_literal_words_expand_nothing(self):
        self.assertEqual(shellwords.literal_words({"command": "cat $HOME ~/x 'a b'"}, "command"),
                         ["cat", "$HOME", "~/x", "a b"])
        self.assertEqual(shellwords.literal_words({"command": ["sh", "-c", "cat $X"]}, "command"), ["cat", "$X"])
        self.assertIsNone(shellwords.literal_words({"command": "echo 'open"}, "command"))


class MissingModuleTests(unittest.TestCase):
    """Run each hook from a copy of the scripts folder that lacks shellwords.py."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.work = cls.root / "work"
        cls.work.mkdir()
        ignore = shutil.ignore_patterns("__pycache__")
        cls.full = cls.root / "full"
        cls.stripped = cls.root / "stripped"
        shutil.copytree(SCRIPTS, cls.full, ignore=ignore)
        shutil.copytree(SCRIPTS, cls.stripped, ignore=ignore)
        os.remove(cls.stripped / "dev_skills_lib" / "shellwords.py")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        state = Path(temp.name)
        self.lead_state = state / "lead"
        self.auto_state = state / "auto"
        self.lead_state.mkdir()
        self.auto_state.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "T3CODE_THREAD_ID",
                                   "CODEX_SESSION_ID", "CODEX_THREAD_ID", "PYTHONPATH")}
        self.env.update(T3_PROJECT_LEAD_STATE_DIR=str(self.lead_state), MATT_AUTOMODE_STATE_DIR=str(self.auto_state))

    def run_hook(self, scripts, hook, session, command):
        payload = {"session_id": session, "hook_event_name": "PreToolUse", "tool_name": "Bash",
                   "tool_input": {"command": command}, "cwd": str(self.work)}
        arguments = ["--host", "claude"] if hook == "t3_project_lead_hook.py" else []
        return subprocess.run([sys.executable, str(scripts / hook), *arguments], input=json.dumps(payload),
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60, check=False)

    def lead_step(self, scripts, step):
        return f"python3 {scripts / 't3_project_lead.py'} {step}"

    def test_lead_hook_blocks_a_shell_call_of_a_recorded_session(self):
        (self.lead_state / "lead").touch()
        allowed = self.run_hook(self.full, "t3_project_lead_hook.py", "lead", self.lead_step(self.full, "status"))
        self.assertEqual((allowed.returncode, allowed.stderr), (0, ""))
        result = self.run_hook(self.stripped, "t3_project_lead_hook.py", "lead",
                               self.lead_step(self.stripped, "status"))
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("The hook could not check this call (ImportError: cannot import name 'shellwords'", result.stderr)

    def test_lead_hook_passes_a_session_without_a_record(self):
        recorded = self.run_hook(self.full, "t3_project_lead_hook.py", "one", self.lead_step(self.full, "init x"))
        self.assertEqual((recorded.returncode, recorded.stderr), (0, ""))
        self.assertTrue((self.lead_state / "one").is_file())
        result = self.run_hook(self.stripped, "t3_project_lead_hook.py", "two",
                               self.lead_step(self.stripped, "init x"))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse((self.lead_state / "two").exists())

    def test_automode_hook_blocks_a_merge_call_of_a_recorded_session(self):
        (self.auto_state / "auto").write_text(json.dumps({"session": "auto", "tops": [str(self.work)]}))
        merge = f"gh pr merge 5 --squash --match-head-commit {SHA}"
        # With the module, the hook reads the call; the session has no run in the folder, so the call passes.
        allowed = self.run_hook(self.full, "matt_automode_hook.py", "auto", merge)
        self.assertEqual((allowed.returncode, allowed.stderr), (0, ""))
        result = self.run_hook(self.stripped, "matt_automode_hook.py", "auto", merge)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("the hook cannot check this merge: ImportError: cannot import name 'shellwords'", result.stderr)

    def test_automode_hook_passes_other_calls(self):
        (self.auto_state / "auto").write_text(json.dumps({"session": "auto", "tops": [str(self.work)]}))
        for command in (f"python3 {self.stripped / 'matt_automode.py'} status", "ls -l"):
            with self.subTest(command=command):
                result = self.run_hook(self.stripped, "matt_automode_hook.py", "auto", command)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
