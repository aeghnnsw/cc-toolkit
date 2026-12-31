"""The job setup commands with a private home and offline inputs."""
import argparse
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dev_skills_lib import job_setup  # noqa: E402


class SetupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        env = mock.patch.dict(os.environ, HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, Path.cwd())
        self.repo = self.home / "project"
        self.repo.mkdir()
        os.chdir(self.repo)
        self.parser = argparse.ArgumentParser()
        job_setup.add_commands(self.parser.add_subparsers(required=True))

    def command(self, *argv):
        args = self.parser.parse_args(argv)
        return args.run(args)

    def test_only_current_system_and_account_pairs_permit_use(self):
        with self.assertRaisesRegex(ValueError, "setup"):
            self.command("list")
        self.command("setup", "ascend:A", "ascend:B", "cardinal:C")
        self.assertEqual(self.command("list")["systems"], {"ascend": ["A", "B"], "cardinal": ["C"]})
        job_setup.require("ascend", "B")
        for system, account in (("ascend", None), ("cardinal", "A"), ("polaris", "C")):
            with self.assertRaises(ValueError):
                job_setup.require(system, account)
        self.command("setup", "cardinal:C")
        with self.assertRaises(ValueError):
            job_setup.require("ascend", "B")
        self.command("setup", "--clear")
        with self.assertRaises(ValueError):
            job_setup.require("cardinal", "C")
        other = self.home / "other"
        other.mkdir()
        os.chdir(other)
        with self.assertRaisesRegex(ValueError, "setup"):
            self.command("list")

    def test_invalid_entries_preserve_existing_account(self):
        self.command("setup", "polaris:active")
        for entries in ((), ("ascend",), ("polaris:",), ("exx01:code",), ("exx05",),
                        ("--clear", "cardinal:C"), ("ascend:A", "ascend:A"), ("ascend:a b",), ("site:X",)):
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                self.command("setup", *entries)
        job_setup.require("polaris", "active")

    def test_only_authorized_exx_use_receives_the_private_signup_link(self):
        secret = "https://example.invalid/signup?key=SECRETKEY"
        with mock.patch("sys.stdin", io.StringIO(secret + "\n")):
            result = self.command("setup", "exx01", "exx04", "ascend:A")
        self.assertEqual(job_setup.signup_link("exx04"), secret)
        job_setup.require("exx01", None)
        with self.assertRaises(ValueError):
            job_setup.require("exx01", "A")
        for denied in ("exx02", "ascend"):
            with self.assertRaises(ValueError):
                job_setup.signup_link(denied)
        self.assertNotIn("SECRETKEY", json.dumps([result, self.command("list")]))
        self.assertEqual(list(self.repo.iterdir()), [])
        _, config = job_setup.project()
        self.assertEqual(config.stat().st_mode & 0o077, 0)
        for bad in ("", "SECRETKEY", "https://SECRETKEY@", "https://[SECRETKEY", "https://host/SECRETKEY data"):
            with mock.patch("sys.stdin", io.StringIO(bad)), self.assertRaises(ValueError) as error:
                self.command("setup", "exx02")
            self.assertNotIn("SECRETKEY", str(error.exception))
        self.assertEqual(job_setup.signup_link("exx04"), secret)
        self.command("setup", "ascend:A")
        self.assertNotIn(secret, config.read_text())

    def test_refuses_shared_storage_and_untrusted_file_content(self):
        with mock.patch.dict(os.environ, HOME=str(self.repo)):
            with self.assertRaises(ValueError):
                self.command("setup", "ascend:A")
        self.command("setup", "ascend:A")
        key, config = job_setup.project()
        for data in ({"project": "other", "systems": {"ascend": ["A"]}},
                     {"project": key, "systems": {"ascend": "A"}},
                     {"project": key, "systems": {"ascend": ["A"], "exx01": []}}):
            config.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                job_setup.require("ascend", "A")
        config.write_text('{"project":' + json.dumps(key) + ',"systems":{},"systems":{"ascend":["A"]}}')
        with self.assertRaises(ValueError):
            job_setup.require("ascend", "A")

    def test_reminder_needs_separate_approval_and_stays_in_the_worktree(self):
        self.command("setup", "cardinal:A100")
        instructions = self.repo / "AGENTS.md"
        proposed = self.command("reminder")["text"]
        self.assertIn("job-submit", proposed)
        self.assertNotIn("A100", proposed)
        self.assertFalse(instructions.exists())
        instructions.write_text("Keep this.")
        self.command("reminder", "--approved")
        self.command("reminder", "--approved")
        self.assertEqual(instructions.read_text(), f"Keep this.\n\n{proposed}\n")
        outside = self.home / "outside"
        instructions.rename(outside)
        instructions.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.command("reminder", "--approved")

    def test_can_remove_a_system_and_retain_a_valid_signup_link_only_by_request(self):
        with self.assertRaises(ValueError):
            self.command("setup", "exx01", "--keep-link")
        secret = "https://example.invalid/slot"
        with mock.patch("sys.stdin", io.StringIO(secret)):
            self.command("setup", "exx01", "exx02", "ascend:A")
        self.command("setup", "--keep-link", "exx01")
        self.assertEqual(job_setup.signup_link("exx01"), secret)
        with self.assertRaises(ValueError):
            job_setup.require("exx02", None)
        with self.assertRaises(ValueError):
            self.command("setup", "--keep-link", "ascend:A")

    def test_abbreviated_flags_do_not_grant_approval_or_clear_the_list(self):
        self.command("setup", "cardinal:lab")
        for args in (("reminder", "--a"), ("setup", "--c")):
            with mock.patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit):
                self.command(*args)
        self.assertFalse((self.repo / "AGENTS.md").exists())
        job_setup.require("cardinal", "lab")
