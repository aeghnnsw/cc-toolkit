"""Checks of the modules that the two dev-skills hooks import: dev_skills_lib/lead/gate.py of t3_project_lead_hook.py,
and dev_skills_lib/automode/call_text.py and merge_check.py of matt_automode_hook.py.

Each hook imports its modules inside the functions that use them, after its fast path. The missing-module cases run
each hook from a copy of the scripts folder without one module, as a process with a JSON payload on stdin, as Claude
Code does: the hook must block the calls that the module checks, and pass the other calls.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
LIBRARY = SCRIPTS / "dev_skills_lib"
LEAD_HOOK = "t3_project_lead_hook.py"
AUTOMODE_HOOK = "matt_automode_hook.py"
MODULES = {"gate": LIBRARY / "lead" / "gate.py", "call_text": LIBRARY / "automode" / "call_text.py",
           "merge_check": LIBRARY / "automode" / "merge_check.py"}
SHA = "a" * 40
MERGE_TOOL = "mcp__t3-code__pull_request_merge"


def load(path: Path, name: str):
    sys.path.insert(0, str(SCRIPTS))
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(SCRIPTS))
    return module


def imported_names(path: Path, top_level: bool) -> set[str]:
    """Return the module names that the file imports: at the top level only, or at any depth."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = tree.body if top_level else list(ast.walk(tree))
    names = set()
    for node in nodes:
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


class LayoutTests(unittest.TestCase):
    def test_no_hook_imports_a_module_of_dev_skills_lib_at_its_top_level(self):
        for hook in (LEAD_HOOK, AUTOMODE_HOOK):
            with self.subTest(hook=hook):
                names = imported_names(SCRIPTS / hook, top_level=True)
                self.assertEqual([name for name in names if name.startswith("dev_skills_lib")], [])

    def test_no_module_imports_the_hook_that_imports_it(self):
        # The host runs a hook as __main__; a module that imported it would load a second copy with other classes.
        self.assertNotIn("t3_project_lead_hook", imported_names(MODULES["gate"], top_level=False))
        for name in ("call_text", "merge_check"):
            with self.subTest(module=name):
                self.assertNotIn("matt_automode_hook", imported_names(MODULES[name], top_level=False))

    def test_each_module_stays_within_the_size_limit(self):
        for name, path in MODULES.items():
            with self.subTest(module=name):
                self.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), 800)

    def test_the_automode_hook_and_call_text_decide_a_merge_call_alike(self):
        hook = load(SCRIPTS / AUTOMODE_HOOK, "automode_hook_under_test")
        call_text = load(MODULES["call_text"], "call_text_under_test")
        self.assertEqual(hook.QUOTES, call_text.QUOTES)
        self.assertEqual((hook.GH_NAME.pattern, hook.GH_NAME.flags),
                         (call_text.GH_NAME.pattern, call_text.GH_NAME.flags))
        for command, expected in (("ls -l", False), ("gh pr view 5", True), ("'g'h pr merge 5", True),
                                  ("echo $X", True), ("echo `x`", True), ("git log", False), ("ghost run", False)):
            with self.subTest(command=command):
                self.assertEqual((hook.may_name_gh(command), call_text.may_name_gh(command)), (expected, expected))


class MissingModuleTests(unittest.TestCase):
    """Run each hook from copies of the scripts folder that each lack one module."""

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.work = cls.root / "work"
        cls.work.mkdir()
        ignore = shutil.ignore_patterns("__pycache__")
        cls.copies = {}
        for name in ("full", *MODULES):
            copy = cls.root / name
            shutil.copytree(SCRIPTS, copy, ignore=ignore)
            if name in MODULES:
                os.remove(copy / MODULES[name].relative_to(SCRIPTS))
            cls.copies[name] = copy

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

    def run_hook(self, copy, hook, session, tool="Bash", tool_input=None, command=None):
        payload = {"session_id": session, "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": tool_input if tool_input is not None else {"command": command},
                   "cwd": str(self.work)}
        arguments = ["--host", "claude"] if hook == LEAD_HOOK else []
        return subprocess.run([sys.executable, str(self.copies[copy] / hook), *arguments], input=json.dumps(payload),
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=60, check=False)

    def lead_step(self, copy, step):
        return f"python3 {self.copies[copy] / 't3_project_lead.py'} {step}"

    def test_lead_hook_blocks_each_call_of_a_recorded_session_without_its_gate(self):
        (self.lead_state / "lead").touch()
        allowed = self.run_hook("full", LEAD_HOOK, "lead", command=self.lead_step("full", "status"))
        self.assertEqual((allowed.returncode, allowed.stderr), (0, ""))
        other = self.run_hook("full", LEAD_HOOK, "lead", tool="TodoWrite", tool_input={})
        self.assertEqual((other.returncode, other.stderr), (0, ""))
        for tool, tool_input in (("Bash", {"command": self.lead_step("gate", "status")}), ("TodoWrite", {})):
            with self.subTest(tool=tool):
                result = self.run_hook("gate", LEAD_HOOK, "lead", tool=tool, tool_input=tool_input)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("The hook could not check this call (ImportError: cannot import name 'gate'",
                              result.stderr)

    def test_lead_hook_records_a_session_without_its_gate(self):
        # The record path of a session without a record imports no gate.
        result = self.run_hook("gate", LEAD_HOOK, "one", command=self.lead_step("gate", "init x"))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertTrue((self.lead_state / "one").is_file())

    def test_automode_hook_blocks_a_merge_call_of_a_recorded_session_without_a_module(self):
        (self.auto_state / "auto").write_text(json.dumps({"session": "auto", "tops": [str(self.work)]}))
        merges = ((("Bash", {"command": f"gh pr merge 5 --squash --match-head-commit {SHA}"})),
                  (MERGE_TOOL, {"expectedHeadSha": SHA, "number": 5}))
        for tool, tool_input in merges:
            with self.subTest(copy="full", tool=tool):
                # With the modules, the hook reads the call; the session has no run in the folder, so the call passes.
                allowed = self.run_hook("full", AUTOMODE_HOOK, "auto", tool=tool, tool_input=tool_input)
                self.assertEqual((allowed.returncode, allowed.stderr), (0, ""))
            for name in ("call_text", "merge_check"):
                with self.subTest(copy=name, tool=tool):
                    result = self.run_hook(name, AUTOMODE_HOOK, "auto", tool=tool, tool_input=tool_input)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("the hook cannot check this merge: ", result.stderr)
                    self.assertIn(name, result.stderr)

    def test_automode_hook_passes_other_calls_without_a_module(self):
        (self.auto_state / "auto").write_text(json.dumps({"session": "auto", "tops": [str(self.work)]}))
        for name in ("call_text", "merge_check"):
            for command in (f"python3 {self.copies[name] / 'matt_automode.py'} status", "ls -l"):
                with self.subTest(copy=name, command=command):
                    result = self.run_hook(name, AUTOMODE_HOOK, "auto", command=command)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_the_fast_path_of_each_hook_imports_no_module_of_dev_skills_lib(self):
        payload = json.dumps({"session_id": "none", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                              "tool_input": {"command": "ls -l"}, "cwd": str(self.work)})
        for hook, arguments in ((LEAD_HOOK, ["--host", "claude"]), (AUTOMODE_HOOK, [])):
            with self.subTest(hook=hook):
                result = subprocess.run([sys.executable, "-X", "importtime", str(self.copies["full"] / hook),
                                         *arguments], input=payload, cwd=self.root, env=self.env, capture_output=True,
                                        text=True, timeout=60, check=False)
                self.assertEqual((result.returncode, result.stdout), (0, ""))
                self.assertIn("import time:", result.stderr)
                self.assertNotIn("dev_skills_lib", result.stderr)


if __name__ == "__main__":
    unittest.main()
