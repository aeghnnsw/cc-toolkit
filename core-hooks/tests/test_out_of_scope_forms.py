"""Check the form of the corpus of out-of-scope forms.

ADR 0019 limits the safety guard, the git policy hook, and the zsh trap hook
to commands that a cooperative agent runs by mistake. A form that only hides
a command is out of scope, and out_of_scope_forms.json lists the known ones.
Each entry names the issue that reported its form, or the issue whose work
found it. This test checks only the form of each entry. It runs no hook, so
a change of a hook needs no change of the corpus.
"""

import json
import unittest
from pathlib import Path


CORPUS = Path(__file__).resolve().parent / "out_of_scope_forms.json"
ENTRY_KEYS = {"issue", "command", "result", "reason"}
# The issues that closed as not planned when ADR 0019 was accepted.
CLOSED_ISSUES = {917, 922, 935, 941, 946, 948, 949, 950, 951, 955}


class OutOfScopeFormsTest(unittest.TestCase):
    def setUp(self):
        self.entries = json.loads(CORPUS.read_text(encoding="utf-8"))

    def test_each_entry_names_its_issue_and_the_result_out_of_scope(self):
        self.assertIsInstance(self.entries, list)
        for index, entry in enumerate(self.entries):
            with self.subTest(index=index):
                self.assertIsInstance(entry, dict)
                self.assertEqual(set(entry), ENTRY_KEYS)
                self.assertIs(type(entry["issue"]), int)
                self.assertGreater(entry["issue"], 0)
                self.assertEqual(entry["result"], "out of scope")
                for key in ("command", "reason"):
                    self.assertIsInstance(entry[key], str)
                    self.assertTrue(entry[key].strip())

    def test_each_closed_issue_has_an_entry(self):
        self.assertLessEqual(CLOSED_ISSUES, {entry["issue"] for entry in self.entries})

    def test_no_command_is_listed_twice(self):
        commands = [entry["command"] for entry in self.entries]
        self.assertEqual(len(commands), len(set(commands)))


if __name__ == "__main__":
    unittest.main()
