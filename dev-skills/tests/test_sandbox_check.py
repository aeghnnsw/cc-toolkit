"""Checks for sandbox_check.py, which the test modules that need ps call first."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sandbox_check import require_ps  # noqa: E402


@mock.patch("sandbox_check.pytest_checked_ps", False)
class RequirePsTest(unittest.TestCase):
    def test_ps_that_cannot_start_raises_one_error_with_the_sandbox_and_the_fix(self):
        with tempfile.TemporaryDirectory() as folder:
            # Starting a file without the execute bit raises PermissionError,
            # as starting /bin/ps does in the Claude Code sandbox.
            (Path(folder) / "ps").write_text("#!/bin/sh\n")
            with mock.patch.dict(os.environ, {"PATH": folder}), \
                    self.assertRaises(RuntimeError) as raised:
                require_ps()

        message = str(raised.exception)
        self.assertRegex(message, r"^a sandbox blocks ps \(\[Errno \d+\] .+\), and these tests")
        self.assertIn("outside the sandbox: python3 dev-skills/scripts/run_suite.py --", message)

    def test_missing_ps_raises_nothing(self):
        # Without ps, the modules' own guards decide, as before the check.
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, {"PATH": folder}):
            require_ps()


@unittest.skipUnless(importlib.util.find_spec("pytest"), "needs pytest")
class DirectPytestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tests = self.root / "dev-skills" / "tests"
        tests.mkdir(parents=True)
        (tests / "test_other.py").write_text("def test_other(): pass\n")
        source = Path(__file__).resolve().parent
        (tests.parent / "scripts").symlink_to(source.parent / "scripts")
        for name in ("conftest.py", "sandbox_check.py"):
            shutil.copy(source / name, tests)
        (tests / "test_limit_call.py").write_text(
            "from pathlib import Path\n"
            "from sandbox_check import require_ps as setUpModule\n"
            "def test_example(): Path('ran').touch()\n"
        )

    def run_pytest(self, body, *args, target="dev-skills/tests"):
        ps = self.root / "ps"
        ps.write_text(f'#!/bin/sh\necho "$@" >> probes\n{body}\n')
        ps.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
        env["PATH"] = str(self.root) + os.pathsep + env["PATH"]
        return subprocess.run([sys.executable, "-m", "pytest", "-q", *args, target],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=30)

    def test_denied_ps_stops_before_tests_and_prints_the_suite_command(self):
        result = self.run_pytest("exit 1")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.root / "ran").exists())
        self.assertIn("sandbox blocks ps", result.stderr)
        self.assertIn("python3 dev-skills/scripts/run_suite.py -- uv run", result.stderr)
        self.assertIn("-n auto dev-skills/tests", result.stderr)

    def test_plugin_directory_also_stops_before_tests(self):
        result = self.run_pytest("exit 1", target="dev-skills")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse((self.root / "ran").exists())

    def test_affected_node_needs_ps_only_for_execution(self):
        node = "dev-skills/tests/test_limit_call.py::test_example"
        collected = self.run_pytest("exit 1", "--collect-only", target=node)
        self.assertEqual(collected.returncode, 0, collected.stdout + collected.stderr)
        self.assertFalse((self.root / "probes").exists())
        result = self.run_pytest("exit 1", target=node)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_filtered_suite_needs_no_ps_for_unrelated_tests(self):
        for args in (("-k", "test_other"), ("--ignore=dev-skills/tests/test_limit_call.py",)):
            with self.subTest(args=args):
                result = self.run_pytest("exit 1", *args)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse((self.root / "probes").exists())

    @unittest.skipUnless(importlib.util.find_spec("xdist"), "needs pytest-xdist")
    def test_parallel_filter_checks_only_selected_modules(self):
        other = self.run_pytest("exit 1", "-n", "2", "-k", "test_other")
        self.assertEqual(other.returncode, 0, other.stdout + other.stderr)
        self.assertFalse((self.root / "probes").exists())
        affected = self.run_pytest("exit 1", "-n", "2", "-k", "test_example")
        self.assertEqual(affected.returncode, 2, affected.stdout + affected.stderr)
        self.assertIn("run_suite.py", affected.stdout + affected.stderr)
        self.assertFalse((self.root / "ran").exists())
        self.assertEqual((self.root / "probes").read_text().splitlines(), ["-o pid= -p 1"])

    def test_unrelated_file_needs_no_ps(self):
        target = "dev-skills/tests/test_other.py"
        result = self.run_pytest("exit 1", target=target)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.root / "probes").exists())

    @unittest.skipUnless(importlib.util.find_spec("xdist"), "needs pytest-xdist")
    def test_parallel_run_probes_once_before_workers_run_tests(self):
        result = self.run_pytest("echo 1", "-n", "2")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.root / "ran").exists())
        self.assertEqual((self.root / "probes").read_text().splitlines(), ["-o pid= -p 1"])


if __name__ == "__main__":
    unittest.main()
