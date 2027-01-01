"""The merge-permit gate: ticket permit checks the PR of a reviewed ticket, stores its permit, and prints the
merge command, and the Next: line names the review record, the permit, then the merge. gate_tree gives
the work tree that status checks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

from matt_automode_support import COMMAND, SCRIPTS, StepScriptCase


def run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    """Return a check run as GitHub gives it in a check rollup."""
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def checks(state: str, *nodes: dict) -> dict:
    """Return the check rollup of a commit: its state and its checks."""
    return {"state": state, "contexts": {"nodes": list(nodes) or ([run("tests")] if state == "SUCCESS" else [])}}


NOT_READ = "as an existing standard of"
BRIEF_ROW = "test_steps.py / brief: now 483 words, proposed 679 words. Raises the limit by 196 words."


class AutomodeGatesTests(StepScriptCase):
    def reviewed(self) -> str:
        """Start ticket #10, commit a change, and pass its phase 5 review; return the reviewed head."""
        head = self.started()
        self.run_script("pass", "review", "10", "--head", head, "--record", str(self.review_record(head)))
        return head

    def pull(self, head: str, **changes) -> dict:
        """Return PR #30 of ticket #10 at head, as GitHub gives it to the merge permit, with changes."""
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"
        pull = {"number": 30, "state": "OPEN", "body": "Closes #10", "headRefOid": head,
                "reviews": {"totalCount": 1, "nodes": [{"body": record, "commit": {"oid": head}}]},
                "commits": {"nodes": [{"commit": {"oid": head, "statusCheckRollup": checks("SUCCESS")}}]}}
        return {**pull, **changes}

    def move_pull(self, head: str) -> None:
        """Give PR #30 a new head, with its review record and passed checks at that head."""
        pull = self.pulls[30]
        pull["headRefOid"] = pull["reviews"]["nodes"][0]["commit"]["oid"] = head
        pull["commits"]["nodes"][0]["commit"]["oid"] = head
        self.github()

    def limit_change(self, before="STEP_WORD_LIMIT = 483\nlimit = STEP_WORD_LIMIT\n",
                     after='STEP_WORD_LIMIT = 483\nlimit = 679 if name == "brief" else STEP_WORD_LIMIT\n', name="test_steps.py"):
        path = self.repo / name
        path.write_text(before)
        self.git("add", name)
        self.git("commit", "-qm", "shared limit")
        self.head = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", self.head)
        reviewed = self.reviewed()
        path.write_text(after)
        self.git("commit", "-qam", "split the brief after review")
        head = self.git("rev-parse", "HEAD")
        self.pulls[30] = self.pull(head, reviews=self.pull(reviewed)["reviews"])
        self.pulls[30]["reviews"]["nodes"][0]["commit"]["oid"] = head
        self.github()
        return {"comparison": self.head, "head": head, "tests": {path.name: [["brief", "words", 483, 679]]}}

    def test_permit_needs_a_comparison_and_the_users_answer_for_the_effective_limit(self):
        data = self.limit_change()
        permit = ("ticket", "permit", "10", "--pr", "30")
        self.assertIn("test_steps.py", self.refused(*permit))
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        reason = self.refused(*permit, "--limits", str(path))
        self.assertIn(BRIEF_ROW, reason)
        self.assertIn(f"Merge #30 at {data['head']}?", reason)
        self.assertNotIn("permits", self.state())

        listed = f"{BRIEF_ROW}\nMerge #30 at {data['head']}?"
        question = "Reply with exactly: yes\n" + listed
        self.assertIn(f"matt_automode: {question}\n", reason)
        for asked, answer in ((question, "yes if CI passes"), (question, "yes, except brief"), (question, "no"),
                              (question, True), (listed, "yes")):
            path.write_text(json.dumps(dict(data, direct={"question": asked, "answer": answer})))
            self.assertIn(question, self.refused(*permit, "--limits", str(path)))
        for answer in ("approved", "Yes.", "go with recommended", "yes"):
            data["direct"] = {"question": question, "answer": answer}
            path.write_text(json.dumps(data))
            self.assertIn("PASS: merge permit", self.run_script(*permit, "--limits", str(path)).stdout, answer)
        self.git("commit", "--allow-empty", "-qm", "new head")
        head = self.git("rev-parse", "HEAD")
        self.move_pull(head)
        self.assertIn(head, self.refused(*permit, "--limits", str(path)))
        data["head"] = head
        path.write_text(json.dumps(data))
        self.assertIn(f"Merge #30 at {head}?", self.refused(*permit, "--limits", str(path)))

    def test_limit_rows_distinguish_new_limits_and_steering_entries_from_decreases(self):
        data = self.limit_change()
        changes = data["tests"]["test_steps.py"]
        changes.extend([["start", "bytes", "no cap", 700], ["script.py", "lines", 819, 820],
                        ["CLAUDE.md", "width", 78, 80], ["new.md", "words", 1500, 1400, "added"],
                        ["old.md", "words", 1500, 1600, "added"], ["own.md", "words", "no item", 1600, "added"],
                        ["eq.md", "words", 1500, 1500, "added"],
                        ["a.md to b.md", "words", 1600, 1600, "moved"], ["c.md to d.md", "words", 1600, 1700, "moved"],
                        ["e.md to f.md", "words", 1600, 1599, "moved"], ["same", "words", 20, 20],
                        ["body", "words", 20, 19]])
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        path.write_text(json.dumps(data))
        reason = self.refused(*permit)
        for row in ("start: now no cap, proposed 700 bytes. Adds a first cap to an existing item.",
                    "script.py: now 819 lines, proposed 820 lines. Raises the limit by 1 line.",
                    "CLAUDE.md: now 78 characters of width, proposed 80 characters of width. "
                    "Raises the limit by 2 characters of width.",
                    "new.md: now 1500 words, proposed 1400 words. Lowers the limit by 100 words, and adds its own entry.",
                    "old.md: now 1500 words, proposed 1600 words. Raises the limit by 100 words, and adds its own entry.",
                    "eq.md: now 1500 words, proposed 1500 words. Keeps the limit, and adds its own entry.",
                    "own.md: now no such item, proposed 1600 words. Adds a new item with a new cap, and adds its own "
                    "entry.",
                    "a.md to b.md: now 1600 words, proposed 1600 words. Keeps the limit, and moves its entry.",
                    "c.md to d.md: now 1600 words, proposed 1700 words. Raises the limit by 100 words, and moves its "
                    "entry.",
                    "e.md to f.md: now 1600 words, proposed 1599 words. Lowers the limit by 1 word, and moves its "
                    "entry."):
            self.assertIn(f"\ntest_steps.py / {row}\n", reason)
        self.assertIn(f"\n{BRIEF_ROW}\n", reason)
        for unlisted in ("same:", "body:"):
            self.assertNotIn(unlisted, reason)
        for invalid in ({}, {"test_steps.py": {}}, {"test_steps.py": changes, "a\nb.py": changes},
                        {"test_steps.py": [["brief", "words", True, False]]}, {"test_steps.py": [["brief", "words", 10, 9, "unknown"]]}):
            path.write_text(json.dumps(dict(data, tests=invalid)))
            self.assertIn("cannot verify limits", self.refused(*permit))
        for omitted in ([], [changes[-1]], [["brief", "words", 680, 679]]):
            path.write_text(json.dumps(dict(data, tests={"test_steps.py": omitted})))
            self.assertIn("679", self.refused(*permit))

    def states_change(self) -> tuple[dict, str]:
        """Change one limit for each current state; return the limits file and the question that it must print."""
        shared = "STEP_WORD_LIMIT = 540\nLIMIT = 800\nSCRIPT_LINES = 800\n"
        shared += "assert len(script.splitlines()) <= LIMIT\n"
        data = self.limit_change(shared + "BRIEF_WORD_LIMIT = 483\n",
                                 shared + "BRIEF_WORD_LIMIT = 679\nFULL_LINES = 3\nPAGE_LINES = 10\n")
        data["tests"]["test_steps.py"] = [
            ["brief", "words", 483, 679],
            ["full due lines of one kind in start", "lines", "no cap", 3],
            ["one page of due", "lines", "no item", 10],
            ["pr step", "words", {"standard": "test_steps.py:STEP_WORD_LIMIT"}, 540],
            ["lead/due.py", "lines", {"standard": "test_steps.py:LIMIT"}, 800]]
        question = f"""\
Reply with exactly: yes
test_steps.py / brief: now 483 words, proposed 679 words. Raises the limit by 196 words.
test_steps.py / full due lines of one kind in start: now no cap, proposed 3 lines. Adds a first cap to an existing item.
test_steps.py / one page of due: now no such item, proposed 10 lines. Adds a new item with a new cap.
test_steps.py / pr step: now no such item, proposed 540 words. Uses the existing 540-word standard \
(test_steps.py:STEP_WORD_LIMIT), which does not change.
test_steps.py / lead/due.py: now no such item, proposed 800 lines. Uses the existing 800-line standard \
(test_steps.py:LIMIT), which does not change.
Merge #30 at {data['head']}?"""
        return data, question

    def permit_with(self, data: dict) -> tuple[str, ...]:
        """Save the limits file, and return the permit command that reads it."""
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        return ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))

    def test_each_row_shows_the_current_state_the_proposed_limit_and_the_change(self):
        data, question = self.states_change()
        self.assertIn(f"matt_automode: {question}\n", self.refused(*self.permit_with(data)))

    def test_an_unknown_current_value_stops_the_permit_even_with_a_yes(self):
        data, question = self.states_change()
        rows = data["tests"]["test_steps.py"]
        rows[1][2] = {"unknown": "the cap comes from a server setting"}
        line = ("test_steps.py / full due lines of one kind in start: current value not available, because the cap "
                "comes from a server setting; proposed 3 lines.")
        asked = question.replace("now no cap, proposed 3 lines. Adds a first cap to an existing item.",
                                 line.partition("start: ")[2])
        self.assertIn(line, asked)
        for source in ({}, {"direct": {"question": asked, "answer": "yes"}}):
            reason = self.refused(*self.permit_with({**data, **source}))
            self.assertIn(f"cannot verify limits: {line}\n", reason)
            self.assertNotIn("Reply with", reason)
            self.assertNotIn("Merge #30", reason)
        self.assertNotIn("permits", self.state())
        # A row that needs no yes with a number still stops when its current value is not known.
        rows[1][2] = "no cap"
        rows.append(["body", "words", {"unknown": "no test reads it"}, 0])
        self.assertIn("body: current value not available, because no test reads it; proposed 0 words.",
                      self.refused(*self.permit_with(data)))

    def test_a_current_state_without_its_facts_is_refused(self):
        data, _ = self.states_change()
        rows = data["tests"]["test_steps.py"]
        for state in ("new", "", None, "standard", "unknown", {"unknown": ""}, {"unknown": "."},
                      {"unknown": "a\nMerge #30"}, {"standard": " "}, {"standard": "test_steps.py:LIMIT", "unknown": "both"}, {"new": "x"}, {}):
            rows[1][2] = state
            self.assertIn('use a number, "no cap", "no item", {"standard": "<path>:<limit name>"}, or '
                          '{"unknown": "<reason>"}', self.refused(*self.permit_with(data)), state)

    def test_a_new_cap_cannot_pass_as_an_existing_standard(self):
        data, question = self.states_change()
        rows = data["tests"]["test_steps.py"]
        item, page = rows[1], rows[2]
        cases = (
            # The PR adds this limit, so no standard of the comparison commit holds it.
            ([item[0], "lines", {"standard": "test_steps.py:FULL_LINES"}, 3], NOT_READ),
            # Another value, another unit, no such limit, and no such file.
            ([item[0], "lines", {"standard": "test_steps.py:LIMIT"}, 3], NOT_READ),
            ([item[0], "lines", {"standard": "test_steps.py:STEP_WORD_LIMIT"}, 540], NOT_READ),
            ([item[0], "lines", {"standard": "test_steps.py:OTHER"}, 800], NOT_READ),
            ([item[0], "lines", {"standard": "other.py:LIMIT"}, 800], NOT_READ),
            ([item[0], "lines", {"standard": "LIMIT"}, 800], NOT_READ),
            # The PR changes this limit.
            ([item[0], "words", {"standard": "test_steps.py:BRIEF_WORD_LIMIT"}, 679], NOT_READ),
            ([item[0], "words", {"standard": "test_steps.py:BRIEF_WORD_LIMIT"}, 483], NOT_READ),
            # An entry is a limit of its own.
            ([item[0], "lines", {"standard": "test_steps.py:LIMIT"}, 800, "added"], "invalid limit"),
            ([item[0], "lines", {"standard": "test_steps.py:LIMIT"}, 800, "moved"], "invalid limit"),
            ([item[0], "lines", "no item", 3, "moved"], "invalid limit"),
            ([item[0], "lines", "no cap", 3, "moved"], "invalid limit"),
            # The use of LIMIT states lines.
            ([item[0], "words", {"standard": "test_steps.py:LIMIT"}, 800], NOT_READ),
            # A file of the comparison commit is no new item.
            (["test_steps.py", "lines", {"standard": "test_steps.py:LIMIT"}, 800], "no new item"),
            *(([name, "lines", "no item", 3], "no new item") for name in (
                "test_steps.py", "./test_steps.py", " test_steps.py ", "`test_steps.py`", "test_steps.py (new script)",
                "test_steps.py to other.py", "the script test_steps.py.", str(self.repo / "test_steps.py"))))
        for row, error in cases:
            with self.subTest(row=row):
                rows[1] = row
                reason = self.refused(*self.permit_with(data))
                self.assertIn("cannot verify limits", reason)
                self.assertIn(error, reason)
        rows[1] = item
        self.assertIn(question, self.refused(*self.permit_with(data)))

    def test_a_new_cap_with_the_value_of_a_standard_needs_its_own_row(self):
        shared = "LIMIT = 800\nassert len(script.splitlines()) <= LIMIT\n"
        data = self.limit_change(shared, shared + "REPORT_LINES = 800\n")
        standard = ["report", "lines", {"standard": "test_steps.py:LIMIT"}, 800]
        rows = data["tests"]["test_steps.py"] = [standard]
        self.assertIn("missing effective limit for test_steps.py REPORT_LINES", self.refused(*self.permit_with(data)))
        rows.append(["report", "lines", "no item", 800])
        self.assertIn("Adds a new item with a new cap.", self.refused(*self.permit_with(data)))

    def test_a_new_assertion_of_a_standard_needs_the_constant_and_not_its_value(self):
        shared = "STEP_WORD_LIMIT = 540\n"
        data = self.limit_change(shared, shared + "assert len(step.split()) <= STEP_WORD_LIMIT\n")
        data["tests"]["test_steps.py"] = [["pr step", "words", {"standard": "test_steps.py:STEP_WORD_LIMIT"}, 540]]
        self.assertIn("Uses the existing 540-word standard", self.refused(*self.permit_with(data)))
        (self.repo / "test_steps.py").write_text(shared + "assert len(step.split()) <= 540\n")
        self.git("commit", "-qam", "a cap of its own")
        data["head"] = self.git("rev-parse", "HEAD")
        self.move_pull(data["head"])
        self.assertIn("missing effective limit for test_steps.py len(step.split())",
                      self.refused(*self.permit_with(data)))

    def standard_reason(self, name: str, text: str, standard: str, unit: str = "lines") -> str:
        """Commit text as the file name at the head, and return the refusal of a standard of 800 in it."""
        (self.repo / name).write_text(text)
        self.git("commit", "-qam", "change the limit")
        head = self.git("rev-parse", "HEAD")
        self.move_pull(head)
        rows = [["a.js", unit, {"standard": f"{name}:{standard}"}, 800]]
        return self.refused(*self.permit_with({"comparison": self.head, "head": head, "tests": {name: rows}}))

    def test_a_python_standard_needs_one_top_level_integer_assignment(self):
        kept = "MAX_LINES = 800\n"
        self.limit_change(kept, kept + "# reviewed\n")
        self.assertIn("existing 800-line standard (test_steps.py:MAX_LINES)",
                      self.standard_reason("test_steps.py", kept + "# again\n", "MAX_LINES"))
        for text in ("MAX_LINES = 900\ndef old():\n    MAX_LINES = 800\n", kept + "MAX_LINES += 100\n",
                     kept + "MAX_LINES: int = 900\n", "if big:\n    MAX_LINES = 900\nelse:\n    MAX_LINES = 800\n",
                     "MAX_LINES = 900 if big else 800\n", kept + "from other import MAX_LINES\n",
                     kept + "from other import *\n", kept + "def check(MAX_LINES=900):\n    pass\n",
                     kept + "def check():\n    global MAX_LINES\n    MAX_LINES = 900\n", "# MAX_LINES = 800\n",
                     "if small:\n    MAX_LINES = 800\n"):
            with self.subTest(text=text):
                self.assertIn(NOT_READ, self.standard_reason("test_steps.py", text, "MAX_LINES"))

    def test_a_standard_in_a_settings_file_needs_one_line_with_the_name_and_the_number(self):
        kept = '"max-lines-per-function": 80,\n"max-lines": 800,\n'
        self.limit_change(kept, kept + "\n", name="test_lint.yml")
        self.assertIn("existing 800-line standard (test_lint.yml:max-lines)",
                      self.standard_reason("test_lint.yml", kept + "other: 1\n", "max-lines"))
        self.assertIn(NOT_READ, self.standard_reason("test_lint.yml", kept, "max-lines", "words"))
        for text in ("# max-lines: 800 by default\nmax-lines: 900\n", kept + "max-lines: 900\n",
                     "max-lines: 900 # was 800\n", "max-lines: 1,800\n", "max-lines: 800 * 2\n", "max-lines: -800\n",
                     "# max-lines: 800\n", "max-lines-per-function: 800\n", "max-lines: 800k\n"):
            with self.subTest(text=text):
                self.assertIn(NOT_READ, self.standard_reason("test_lint.yml", text, "max-lines"))

    def test_a_yes_to_several_rows_ends_when_a_row_or_the_head_changes(self):
        from test_approval_relay import answer, merge_relay, page, question as asked

        data, question = self.states_change()
        item = f"Item 394: limit approval for PR #30\n\n```\n{question}\n```\n\n1 running, 1 waiting. [Dashboard](x)"
        saved, source_page = self.folder / "relay.txt", self.folder / "page.json"

        def sources(head: str) -> tuple[dict, ...]:
            saved.write_text(merge_relay(action="merge #30", target="#30", head=head, question="q",
                                         quote="yes, for item 394"))
            source_page.write_text(json.dumps(page(asked(item), answer("yes, for item 394"))))
            return ({"direct": {"question": item, "answer": "yes, for item 394"}},
                    {"relay": {"message": str(saved), "page": str(source_page)}})

        for source in sources(data["head"]):
            self.assertIn("PASS: merge permit", self.run_script(*self.permit_with({**data, **source})).stdout)
        rows = data["tests"]["test_steps.py"]
        for index, row in ((1, [rows[1][0], "lines", "no item", 3]), (1, ["other output", "lines", "no cap", 3]),
                           (4, ["lead/due.py", "lines", {"standard": "test_steps.py:SCRIPT_LINES"}, 800]),
                           (4, ["lead/due.py", "lines", "no item", 800]), (4, ["lead/due.py", "lines", 700, 800]),
                           (4, ["lead/due.py", "words", "no item", 800])):
            changed = {**data, "tests": {"test_steps.py": [*rows[:index], row, *rows[index + 1:]]}}
            for source in sources(data["head"]):
                with self.subTest(row=row, source=list(source)):
                    reason = self.refused(*self.permit_with({**changed, **source}))
                    self.assertIn("Reply with exactly: yes\n", reason)
                    self.assertNotIn(question, reason)
        (self.repo / "test_steps.py").write_text((self.repo / "test_steps.py").read_text() + "# again\n")
        self.git("commit", "-qam", "new head")
        head = self.git("rev-parse", "HEAD")
        self.move_pull(head)
        for source in sources(head):
            self.assertIn(f"Merge #30 at {head}?", self.refused(*self.permit_with({**data, "head": head, **source})))
            self.assertIn("again", self.refused(*self.permit_with({**data, **source})))

    def test_a_decrease_alone_does_not_require_a_yes(self):
        data = self.limit_change("WORD_BUDGET = 450", "BODY_WORD_LIMIT = 449")
        data["tests"]["test_steps.py"] = [["CLAUDE.md", "words", 450, 449]]
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        path.write_text(json.dumps(data))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

    def saved_draft(self) -> tuple[tuple[str, ...], dict]:
        """Run the permit without --limits, save the draft that it prints, and return the permit with it."""
        reason = self.refused("ticket", "permit", "10", "--pr", "30")
        draft = json.loads(reason[reason.index("{"):reason.rindex("}") + 1])
        path = self.folder / "limits.json"
        path.write_text(json.dumps(draft))
        return ("ticket", "permit", "10", "--pr", "30", "--limits", str(path)), draft

    def test_without_limits_the_permit_prints_a_draft_that_approves_nothing(self):
        # #1164: a saved draft passes for a PR that changes no limit, and a raised limit still needs a row and a yes.
        data = self.limit_change(after="STEP_WORD_LIMIT = 483\nlimit = STEP_WORD_LIMIT\nassert limit\n")
        permit, draft = self.saved_draft()
        self.assertEqual(draft, dict(data, tests={"test_steps.py": []}))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

    def test_a_draft_for_a_raised_limit_is_refused(self):
        self.limit_change()
        permit, _ = self.saved_draft()
        self.assertIn("679", self.refused(*permit))

    def test_a_text_constant_named_like_a_limit_is_no_limit(self):
        text = 'PLAIN_WORDS = "Define each code in plain words."\nRULE_WORDS = {"a.md": f"{PLAIN_WORDS} Then ask."}\n'
        data = self.limit_change(after="STEP_WORD_LIMIT = 483\n" + text)
        data["tests"]["test_steps.py"] = []
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        self.assertIn("PASS: merge permit", self.run_script("ticket", "permit", "10", "--pr", "30", "--limits",
                                                            str(path)).stdout)

    def test_an_unresolved_value_of_a_limit_constant_still_stops_the_permit(self):
        # Text without a letter can be a number, as in int(PLAIN_WORDS).
        data = self.limit_change(after="STEP_WORD_LIMIT = 483\n")
        data["tests"]["test_steps.py"] = []
        path = self.folder / "limits.json"
        for value in ("OTHER_BUDGET", '"700"', 'b" 700"', 'f"{OTHER_BUDGET}00"'):
            (self.repo / "test_steps.py").write_text(f"STEP_WORD_LIMIT = 483\nPLAIN_WORDS = {value}\n")
            self.git("commit", "-qam", value)
            head = data["head"] = self.git("rev-parse", "HEAD")
            self.move_pull(head)
            path.write_text(json.dumps(data))
            self.assertIn("unresolved limit for test_steps.py PLAIN_WORDS",
                          self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path)), value)

    def test_an_incomplete_report_does_not_hide_a_limit_in_the_committed_test(self):
        data = self.limit_change('WIDTH = 78\nWORDS = {"a.md": 1700}\n',
                                 'WIDTH = 80\nWORDS = {"b.md": 1700}\nSTART_BYTE_LIMIT = 6500\n')
        (self.repo / "test_steps.py").write_text("WIDTH = 78")
        path = self.folder / "limits.json"
        rows = data["tests"]["test_steps.py"] = []
        for value, row in (("80", ["guide", "width", 78, 80]),
                           ("1700", ["a.md to b.md", "words", 1700, 1700, "moved"]),
                           ("6500", ["start", "bytes", "no cap", 6500])):
            path.write_text(json.dumps(data))
            self.assertIn(value, self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path)))
            rows.append(row)

    def test_equal_increases_need_separate_files_in_the_right_units(self):
        data = self.limit_change('WORDS = {"a.md": 10, "b.md": 10}', 'WORDS = {"a.md": 20, "b.md": 20}')
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        for rows in ([["a.md", "words", 10, 20]], [["a.md", "words", 10, 20], ["b.md", "bytes", 10, 20]]):
            data["tests"]["test_steps.py"] = rows
            path.write_text(json.dumps(data))
            self.assertIn("cannot verify limits", self.refused(*permit))

    def test_an_imported_limit_needs_a_comparison_even_if_the_test_did_not_change(self):
        (self.repo / "test_steps.py").write_text("from budgets import WORD_BUDGET")
        self.git("add", "test_steps.py")
        data = self.limit_change("WORD_BUDGET = 450", "WORD_BUDGET = 2 * 450", name="budgets.py")
        self.assertIn("budgets.py", self.refused("ticket", "permit", "10", "--pr", "30"))
        data["tests"]["budgets.py"] = []
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        self.assertIn("900", self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path)))

    def rename_script(self, extra: str = "", limit: int = 1000000000, old: str = "verify_pilot.py",
                      path: str = "data/verify_pilot.py") -> str:
        """Move a script that holds a limit from old to path in PR #30, and return path."""
        script = "import sys\n\nLARGE_FILE_BYTES = {}\nprint(sys.argv, LARGE_FILE_BYTES)\n"
        before = script.format(1000000000)
        for name in (old, path):
            (self.repo / name).parent.mkdir(exist_ok=True)
        self.limit_change(before, before + "# reviewed\n", name=old)
        self.git("mv", old, path)
        (self.repo / path).write_text(script.format(limit) + extra)
        self.git("commit", "-qam", "move the script")
        self.move_pull(self.git("rev-parse", "HEAD"))
        return path

    def test_an_unchanged_limit_in_a_script_that_only_moves_needs_no_approval(self):
        # #1178: the agent still compares the moved file, but its limit is not new.
        path = self.rename_script()
        permit, draft = self.saved_draft()
        self.assertEqual(draft["tests"], {path: [], "verify_pilot.py": []})
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

    def test_a_raised_limit_in_a_renamed_script_needs_approval(self):
        self.rename_script(limit=2000000000)
        permit, _ = self.saved_draft()
        self.assertIn("LARGE_FILE_BYTES : now no cap, proposed 2000000000 bytes", self.refused(*permit))

    def test_a_new_limit_in_a_renamed_script_needs_approval(self):
        path = self.rename_script(extra="GUIDE_WORD_LIMIT = 900\n")
        permit, draft = self.saved_draft()
        draft["tests"][path] = [["LARGE_FILE_BYTES", "bytes", "no cap", 1000000000]]
        (self.folder / "limits.json").write_text(json.dumps(draft))
        self.assertIn("GUIDE_WORD_LIMIT : now no cap, proposed 900 words", self.refused(*permit))

    def test_a_limit_in_a_script_that_a_move_makes_a_test_needs_approval(self):
        self.rename_script(path="tests/verify_pilot.py")
        permit, _ = self.saved_draft()
        self.assertIn("LARGE_FILE_BYTES : now no cap, proposed 1000000000 bytes", self.refused(*permit))

    def test_a_limit_in_a_script_that_gets_the_name_of_a_test_needs_approval(self):
        self.rename_script(old="tests/pilot.py", path="tests/test_pilot.py")
        permit, _ = self.saved_draft()
        self.assertIn("LARGE_FILE_BYTES : now no cap, proposed 1000000000 bytes", self.refused(*permit))

    def test_reassignment_of_an_assertion_to_an_existing_limit(self):
        shared = "STEP_WORD_LIMIT = 483\nBRIEF_WORD_LIMIT = 679\nself.assertLessEqual(len(brief.split()), "
        data = self.limit_change(shared + "STEP_WORD_LIMIT)", shared + "BRIEF_WORD_LIMIT)")
        path = self.folder / "limits.json"
        data["tests"]["test_steps.py"] = []
        path.write_text(json.dumps(data))
        self.assertIn("679", self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path)))

    def test_relay_needs_the_question_and_a_verified_yes_for_this_pr(self):
        from test_approval_relay import answer, merge_relay, message, page, question

        data = self.limit_change()
        prompt = f"Reply with exactly: yes\n{BRIEF_ROW}\nMerge #30 at {data['head']}?"
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        relay = merge_relay(action="merge #30", target="#30", head=data["head"], question="q", quote="yes")
        saved, source_page = self.folder / "relay.txt", self.folder / "page.json"
        saved.write_text(relay)
        data["relay"] = {"message": str(saved), "page": str(source_page)}
        path.write_text(json.dumps(data))
        for source in (page(question(prompt), answer("yes", by="user"), message(12, "later", "stop")),
                       page(question(prompt), answer("yes if approved")), page(question("File it?"), answer("yes")),
                       page(question(prompt.split("\n", 1)[1]), answer("yes")),
                       page(question("\n".join(reversed(prompt.splitlines()))), answer("yes")),
                       page(question(prompt.replace("\nMerge", "\nNot yet.\nMerge")), answer("yes")),
                       page(question(prompt), answer("yes if CI passes")), page(question(prompt), answer("no")),
                       page(question(prompt), message(11, "earlier", "no"),
                            message(12, "other", "Close instead?", "assistant_message"), answer("yes", 13))):
            source_page.write_text(json.dumps(source))
            self.assertIn(prompt, self.refused(*permit))
        for project in ("project-1", "project-2"):  # The lead's thread can be in any project (#1209).
            source_page.write_text(json.dumps(page(question(prompt), answer("yes"), project=project)))
            self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)
        source_page.write_text(json.dumps(page(question(prompt), answer("yes"), message(12, "later", "Thanks"))))
        data["relay"]["unchanged"] = ["later"]
        path.write_text(json.dumps(data))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

        later = message(12, "later", "Thanks")
        del later["textTruncated"]
        source_page.write_text(json.dumps(page(question(prompt), answer("yes"), later)))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)
        for markers in ({"textTruncated": True}, {"nextTextOffset": 20},
                        {"textTruncated": False, "nextTextOffset": 20}, {"textTruncated": 0}):
            with self.subTest(markers=markers):
                source_page.write_text(json.dumps(page(question(prompt), answer("yes"), {**later, **markers})))
                self.assertIn(prompt, self.refused(*permit))

    def test_relay_accepts_a_plain_reply_to_the_question_inside_the_leads_formatted_message(self):
        # #1138: the lead posts the question with a heading, a code fence, and its status line and Dashboard link.
        from test_approval_relay import answer, merge_relay, page, question

        data = self.limit_change()
        listed = f"{BRIEF_ROW}\nMerge #30 at {data['head']}?"
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        prompt = self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        prompt = prompt[prompt.index("matt_automode: ") + len("matt_automode: "):prompt.index(listed) + len(listed)]
        posted = (f"## D162: limit approval for PR #30\n\n```\n{prompt}\n```\n\n"
                  "Status: 1 task running, 1 decision waits on you. [Dashboard](https://example.com/dashboard)")
        saved, source_page = self.folder / "relay.txt", self.folder / "page.json"
        data["relay"] = {"message": str(saved), "page": str(source_page)}
        path.write_text(json.dumps(data))
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        for reply in ("yes", "Yes", "approve", "go with recommended"):
            saved.write_text(merge_relay(action="merge #30", target="#30", head=data["head"], question="q",
                                         quote=reply))
            source_page.write_text(json.dumps(page(question(posted), answer(reply))))
            self.assertIn("PASS: merge permit", self.run_script(*permit).stdout, reply)

    def test_a_relay_made_as_the_leads_answer_step_says_gets_the_permit(self):
        # #1185: the step told the lead to leave the question out of the relay, so the permit refused each yes.
        from test_approval_relay import answer, merge_relay, page, question

        step = " ".join(subprocess.run([sys.executable, str(SCRIPTS / "t3_project_lead.py"), "answer"], cwd=self.tmp,
                                       env=self.env, capture_output=True, text=True, check=True).stdout.split())
        shows = ("show each limit question whole, word for word, in each final message, directly below "
                 '"Item <N>: limit approval"') in step
        cites = "A limit approval needs question: cite its last copy." in step
        data = self.limit_change()
        prompt = f"Reply with exactly: yes\n{BRIEF_ROW}\nMerge #30 at {data['head']}?"
        summary = "Item 7: limit approval\n\nRaise the brief to 679 words, and merge #30?"
        whole = f"Item 7: limit approval\n\n{prompt}\n\n1 running, 1 waiting"
        path, saved, source_page = (self.folder / name for name in ("limits.json", "relay.txt", "page.json"))
        data["relay"] = {"message": str(saved), "page": str(source_page)}
        path.write_text(json.dumps(data))
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        for asked, cited, reply, passes in (
                (whole if shows else summary, cites, "yes", True), (whole if shows else summary, cites, "approve 7", True),
                (whole, False, "yes", False), (summary, True, "yes", False),
                (whole.replace(data["head"], data["head"][:8]), True, "yes", False)):
            with self.subTest(asked=asked, cited=cited, reply=reply):
                saved.write_text(merge_relay(action="merge #30", target="#30", head=data["head"],
                                             question="q" if cited else None, quote=reply))
                source_page.write_text(json.dumps(page(question(asked), answer(reply))))
                if passes:
                    self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)
                else:
                    self.assertIn(prompt, self.refused(*permit))

    def test_a_yes_can_name_the_item_number_that_labels_the_question(self):
        # #1180: the number comes from the line directly above the question, not from the relay's number line.
        from test_approval_relay import answer, merge_relay, page, question

        data = self.limit_change()
        prompt = f"Reply with exactly: yes\n{BRIEF_ROW}\nMerge #30 at {data['head']}?"
        path, saved, source_page = (self.folder / name for name in ("limits.json", "relay.txt", "page.json"))
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        item = f"Item 109: file the issue?\n\nItem 110: limit approval\n\n```\n{prompt}\n```\n\n1 running, 2 waiting"
        accepted = [(item, reply) for reply in ("yes, for item 110", "yes for 110", "Approve 110.", "110 yes",
                                                "item 110: approve", "yes")]
        accepted += [(f"## D110: limit approval for PR #30\n\n{prompt}", "yes, D110"),
                     (f"**110.** Limit approval\n{prompt}", "ok 110")]
        refused = [(prompt, "yes for 110")] + [(item, reply) for reply in (
            "yes, for item 109", "yes for 30", "approve 679", "yes, for #110", "yes, but only 50",
            "yes for 110 if CI passes", "yes for 110, but only 50", "110 yes, 111 no", "yes, for item 110?", "110",
            "no, for item 110")]
        refused += [(above + prompt, "yes for 110") for above in (
            "Item 110: file the issue?\n\n", "Item 110: limit approval\n\nItem 111: file the issue?\n\n",
            "Items 110 and 111: limit approval\n", "Item 110: limit approval for PR #31\n", "#110: limit approval\n")]
        refused.append(("Item 110: limit approval", "yes for 110"))
        for cases, passes in ((accepted, True), (refused, False)):
            for index, (asked, reply) in enumerate(cases):
                saved.write_text(merge_relay(action="merge #30", target="#30", head=data["head"], question="q",
                                             number="110", quote=reply))
                source_page.write_text(json.dumps(page(question(asked), answer(reply))))
                relay = {"message": str(saved), "page": str(source_page)}
                # One rule reads both sources, so the relay runs only the first refused case.
                sources = ({"direct": {"question": asked, "answer": reply}}, {"relay": relay})
                for source in sources if passes or not index else sources[:1]:
                    with self.subTest(asked=asked, reply=reply, source=list(source)):
                        path.write_text(json.dumps({**data, **source}))
                        if passes:
                            self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)
                        else:
                            self.assertIn(prompt, self.refused(*permit))

    def test_after_a_rebase_limits_already_on_the_default_branch_are_not_listed_again(self):
        data = self.limit_change()
        # Another PR merges a new limit to the default branch; the ticket branch then takes it with a rebase.
        self.git("checkout", "-q", "--detach", self.head)
        (self.repo / "test_other.py").write_text("OTHER_WORD_LIMIT = 900\n")
        self.git("add", "test_other.py")
        self.git("commit", "-qm", "other PR")
        merged = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", merged)
        self.git("checkout", "-q", "master")
        self.git("rebase", "-q", merged)
        head = self.git("rev-parse", "HEAD")
        self.move_pull(head)

        permit = ("ticket", "permit", "10", "--pr", "30")
        reason = self.refused(*permit)
        self.assertIn(f"compare limits from {merged} to {head} in test_steps.py\n", reason)
        path = self.folder / "limits.json"
        data.update(comparison=merged, head=head)
        path.write_text(json.dumps(data))
        reason = self.refused(*permit, "--limits", str(path))
        self.assertNotIn("OTHER_WORD_LIMIT", reason)
        question = f"Reply with exactly: yes\n{BRIEF_ROW}\nMerge #30 at {head}?"
        data["direct"] = {"question": question, "answer": "yes"}
        path.write_text(json.dumps(data))
        self.assertIn("PASS: merge permit", self.run_script(*permit, "--limits", str(path)).stdout)
        self.assertEqual(self.state()["permits"][0]["limits"], self.head)

    def test_ticket_permit_stores_a_permit_and_prints_the_merge_command(self):
        head = self.reviewed()
        self.pulls[30] = self.pull(head, body="Part of O/R#10.")
        self.github()

        result = self.run_script("ticket", "permit", "10", "--pr", "30")

        self.assertIn(f"PASS: merge permit for PR #30 at {head} (ticket #10).", result.stdout)
        self.assertIn(f"Merge in a call of its own: gh pr merge 30 --match-head-commit {head} --squash",
                      result.stdout)
        permit = self.state()["permits"][0]
        self.assertEqual((permit["ticket"], permit["pr"], permit["head"], permit["command"]),
                         (10, 30, head, f"gh pr merge 30 --match-head-commit {head} --squash"))
        self.assertIn(f"merge permit for PR #30 at {head}", self.run_script("status").stdout)
        self.methods = {"squashMergeAllowed": True, "mergeCommitAllowed": True, "rebaseMergeAllowed": False}
        self.github()
        self.assertIn(f"gh pr merge 30 --match-head-commit {head}, with the merge method that the repository "
                      "requires (--squash or --merge)", self.run_script("ticket", "permit", "10", "--pr", "30").stdout)

    def test_ticket_permit_needs_ticket_start_and_the_phase_five_record(self):
        self.through_tickets()
        self.assertIn("ticket permit needs a ticket in progress; ticket #10 is planned",
                      self.refused("ticket", "permit", "10", "--pr", "30"))
        head = self.started_after_tickets()
        self.pulls[30] = self.pull(head)
        self.github()

        reason = self.refused("ticket", "permit", "10", "--pr", "30")

        self.assertIn("ticket permit needs the phase 5 review record of #10", reason)
        self.assertIn(f"{COMMAND} pass review 10 --head", reason)
        self.assertNotIn("permits", self.state())

    def test_ticket_permit_refuses_each_merge_gate_that_fails(self):
        head = self.reviewed()
        other = "1" * 40
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"

        def last(rollup: dict | None, oid: str = head) -> dict:
            return {"nodes": [{"commit": {"oid": oid, "statusCheckRollup": rollup}}]}

        def reviews(*nodes: tuple[str, str]) -> dict:
            return {"totalCount": len(nodes), "nodes": [{"body": body, "commit": {"oid": oid}} for body, oid in nodes]}

        cases = (
            ({"state": "CLOSED"}, "PR #30 is closed; a merge permit needs an open PR"),
            ({"state": "MERGED"}, "PR #30 is merged"),
            ({"body": "Fixes #100 and #1"}, "the body of PR #30 does not name the ticket #10"),
            ({"body": "Part of other/repo#10."}, "the body of PR #30 does not name the ticket #10"),
            ({"body": "See https://github.com/other/repo/issues/1#10"}, "does not name the ticket #10"),
            ({"body": "line&#10;break, x#10, #10a"}, "does not name the ticket #10"),
            ({"commits": last(checks("SUCCESS"), other)}, f"the last commit of PR #30 is not its head {head}"),
            ({"commits": last(checks("PENDING", run("tests", "IN_PROGRESS", None)))},
             f"a check of the head {head} is pending (PENDING): tests"),
            ({"commits": last(checks("EXPECTED"))}, "is pending (EXPECTED): GitHub names no check"),
            ({"commits": last(checks("FAILURE", run("lint", conclusion="FAILURE")))}, "failed (FAILURE): lint"),
            ({"commits": last(checks("UNKNOWN"))}, "cannot decide: GitHub gives the check state UNKNOWN"),
            ({"reviews": reviews()}, f"no review of PR #30 at the head {head} names"),
            ({"reviews": reviews((record, other))}, f"no review of PR #30 at the head {head} names"),
            ({"reviews": reviews((f"- Comparison commit: {self.head}\n- Head: {head[:7]}\n", head))},
             f"names the comparison commit {self.head} and the reviewed head {head} by full SHA"),
            ({"headRefOid": None}, "cannot decide"),
        )
        for changes, text in cases:
            with self.subTest(text=text):
                self.pulls[30] = self.pull(head, **changes)
                self.github()
                self.assertIn(text, self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertIn("PR #31 does not exist in o/r", self.refused("ticket", "permit", "10", "--pr", "31"))
        self.github({"fail": "HTTP 502"})
        self.assertIn("cannot decide", self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertNotIn("permits", self.state())

    def test_the_next_line_names_the_phase_five_record_then_the_permit_then_the_merge(self):
        head = self.started()
        self.assertEqual(self.lines(self.run_script("status"), "Next:"), [
            f"Next: Do the steps above for #10. After the full review and its fix, run: {COMMAND} pass review 10 "
            "--head <reviewed head SHA> --record <review record file>"])
        self.run_script("pass", "review", "10", "--head", head, "--record", str(self.review_record(head)))
        self.assertEqual(self.lines(self.run_script("status"), "Next:"), [
            "Next: Open the PR of #10, wait for each check of its head, and post the phase 5 review record for that "
            f"head; then run: {COMMAND} ticket permit 10 --pr <PR>"])
        self.pulls[30] = self.pull(head)
        self.github()

        result = self.run_script("ticket", "permit", "10", "--pr", "30")

        self.assertEqual(self.lines(result, "Next:"), [
            f"Next: Merge in a call of its own: gh pr merge 30 --match-head-commit {head} --squash; then run: "
            f"{COMMAND} status"])
        self.run_script("ticket", "stop", "10", "--reason", "a scope choice of the user")
        self.assertEqual(self.lines(self.run_script("status"), "Next:"),
                         [f"Next: Do the steps above, then run: {COMMAND} finish"])

    def test_ticket_permit_refuses_a_head_that_changes_the_gate_settings_file(self):
        head = self.reviewed()
        record = f"- Comparison commit: {self.head}\n- Reviewed head: {head}\n"
        settings = self.repo / ".dev-skills" / "automode-gates.json"
        settings.parent.mkdir()
        settings.write_text('{"permit": "enforce"}\n')
        self.git("add", ".dev-skills")
        self.git("commit", "-q", "-m", "settings")
        added = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", added)
        self.git("mv", ".dev-skills/automode-gates.json", ".dev-skills/automode-gates.off")
        self.git("commit", "-q", "-m", "rename")
        renamed = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/master", self.head)
        for name, pr_head, master in (("added", added, self.head), ("renamed", renamed, added)):
            with self.subTest(name=name):
                self.git("update-ref", "refs/remotes/origin/master", master)
                self.pulls[30] = self.pull(pr_head, reviews={"totalCount": 1, "nodes": [
                    {"body": record + f"- Head: {pr_head}\n", "commit": {"oid": pr_head}}]})
                self.github()

                reason = self.refused("ticket", "permit", "10", "--pr", "30")

                self.assertIn("PR #30 changes the gate settings file .dev-skills/automode-gates.json", reason)
                self.assertIn("leave this merge to the user", reason)
        self.pulls[30] = self.pull("2" * 40, reviews={"totalCount": 1, "nodes": [
            {"body": record, "commit": {"oid": "2" * 40}}]})
        self.github()
        self.assertIn("cannot decide", self.refused("ticket", "permit", "10", "--pr", "30"))
        self.assertNotIn("permits", self.state())


class GateTreeTests(unittest.TestCase):
    def test_a_ticket_that_github_reports_as_done_is_not_checked(self):
        sys.path.insert(0, str(SCRIPTS))
        from dev_skills_lib.automode import gates, state as automode_state

        with tempfile.TemporaryDirectory() as tree:
            state = {"tickets": [{"number": 5, "state": automode_state.IMPLEMENTING, "worktree": tree}]}

            self.assertEqual(gates.gate_tree(state, None), tree)
            self.assertEqual(gates.gate_tree(state, {5: {"state": "closed", "merged": False}}),
                             os.getcwd())


if __name__ == "__main__":
    unittest.main()
