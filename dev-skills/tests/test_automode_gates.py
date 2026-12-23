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
from collections.abc import Iterator

from matt_automode_support import COMMAND, SCRIPTS, StepScriptCase


def run(name: str, status: str = "COMPLETED", conclusion: str | None = "SUCCESS") -> dict:
    """Return a check run as GitHub gives it in a check rollup."""
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def checks(state: str, *nodes: dict) -> dict:
    """Return the check rollup of a commit: its state and its checks."""
    return {"state": state, "contexts": {"nodes": list(nodes) or ([run("tests")] if state == "SUCCESS" else [])}}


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
        self.assertIn("brief: 483 -> 679 words", reason)
        self.assertIn(f"Merge #30 at {data['head']}?", reason)
        self.assertNotIn("permits", self.state())

        listed = f"test_steps.py / brief: 483 -> 679 words\nMerge #30 at {data['head']}?"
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
        changes.extend([["start", "bytes", "new", 700], ["script.py", "lines", 800, 820],
                        ["CLAUDE.md", "width", 78, 80], ["new.md", "words", 1500, 1400, "added"],
                        ["a.md to b.md", "words", 1600, 1600, "moved"], ["body", "words", 20, 19]])
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        path.write_text(json.dumps(data))
        reason = self.refused(*permit)
        for row in ("brief: 483 -> 679 words", "start: new -> 700 bytes", "script.py: 800 -> 820 lines",
                    "CLAUDE.md: 78 -> 80 width", "new.md: 1500 -> 1400 words (added)",
                    "a.md to b.md: 1600 -> 1600 words (moved)"):
            self.assertIn(row, reason)
        self.assertNotIn("body:", reason)
        for invalid in ({}, {"test_steps.py": {}}, {"test_steps.py": [["brief", "words", True, False]]},
                        {"test_steps.py": [["brief", "words", 10, 9, "unknown"]]}):
            path.write_text(json.dumps(dict(data, tests=invalid)))
            self.assertIn("cannot verify limits", self.refused(*permit))
        for omitted in ([], [changes[-1]], [["brief", "words", 680, 679]]):
            path.write_text(json.dumps(dict(data, tests={"test_steps.py": omitted})))
            self.assertIn("679", self.refused(*permit))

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
                           ("6500", ["start", "bytes", "new", 6500])):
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
        self.assertIn("LARGE_FILE_BYTES : new -> 2000000000 bytes", self.refused(*permit))

    def test_a_new_limit_in_a_renamed_script_needs_approval(self):
        path = self.rename_script(extra="GUIDE_WORD_LIMIT = 900\n")
        permit, draft = self.saved_draft()
        draft["tests"][path] = [["LARGE_FILE_BYTES", "bytes", "new", 1000000000]]
        (self.folder / "limits.json").write_text(json.dumps(draft))
        self.assertIn("GUIDE_WORD_LIMIT : new -> 900 words", self.refused(*permit))

    def test_a_limit_in_a_script_that_a_move_makes_a_test_needs_approval(self):
        self.rename_script(path="tests/verify_pilot.py")
        permit, _ = self.saved_draft()
        self.assertIn("LARGE_FILE_BYTES : new -> 1000000000 bytes", self.refused(*permit))

    def test_a_limit_in_a_script_that_gets_the_name_of_a_test_needs_approval(self):
        self.rename_script(old="tests/pilot.py", path="tests/test_pilot.py")
        permit, _ = self.saved_draft()
        self.assertIn("LARGE_FILE_BYTES : new -> 1000000000 bytes", self.refused(*permit))

    def record_size(self, *versions: str, before: str = "") -> Iterator[tuple[str, ...]]:
        """Yield the permit with an empty comparison for each version of a test that sets a size and uses it."""
        data = self.limit_change(before, before + "# reviewed\n")
        for version in versions:
            (self.repo / "test_steps.py").write_text(f"RECORD_BYTES = 16\n{version}\n")
            self.git("add", "-A")
            self.git("commit", "-qm", f"size {version}")
            data["head"] = self.git("rev-parse", "HEAD")
            self.move_pull(data["head"])
            (self.folder / "limits.json").write_text(json.dumps(dict(data, tests=dict.fromkeys(
                ("test_steps.py", "reader.py"), []))))
            yield "ticket", "permit", "10", "--pr", "30", "--limits", str(self.folder / "limits.json")

    def test_a_new_record_size_that_code_only_checks_as_exact_needs_no_approval(self):
        # #1187: a fixed record size allows no growth, so it is no limit.
        (self.repo / "reader.py").write_text("from test_steps import OTHER, RECORD_BYTES\n"
                                             "if len(record) != RECORD_BYTES:\n    raise ValueError(record)\n")
        for permit in self.record_size('assert len(record) == RECORD_BYTES, "size"  # two integers',
                                       "self.assertEqual(len(record), RECORD_BYTES)"):
            self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

    def test_a_new_record_size_with_a_use_that_can_be_a_limit_needs_approval(self):
        uses = ("assert len(record) <= RECORD_BYTES", "assert len(record) < RECORD_BYTES", "size = max(8, RECORD_BYTES)",
                "if len(record) == RECORD_BYTES:\n    stop()", "if len(record) != RECORD_BYTES:\n    grow()",
                "assert tool.most == RECORD_BYTES", "check(ready and len(record) == RECORD_BYTES)",
                "assert len(text.encode()) == RECORD_BYTES", "assert len(record) == RECORD_BYTES or force",
                "assert len(record) == (9 if big else tool.RECORD_BYTES)", "record = read(RECORD_BYTES)")
        versions = ["", *("assert len(record) == RECORD_BYTES\n" + use for use in uses)]
        for version, permit in zip(versions, self.record_size(*versions)):
            self.assertIn("missing effective limit for test_steps.py ", self.refused(*permit), version)

    def test_a_record_size_that_another_file_uses_as_a_limit_needs_approval(self):
        (self.repo / "reader.py").write_text("import test_steps\nmost = max(8, test_steps.RECORD_BYTES)\n")
        for permit in self.record_size("assert len(record) == RECORD_BYTES"):
            self.assertIn("RECORD_BYTES : new -> 16 bytes", self.refused(*permit))

    def test_an_exact_size_of_another_value_needs_approval(self):
        for permit in self.record_size("GUIDE_BYTES = 6500\nguide = read()\nassert len(guide) == GUIDE_BYTES"):
            self.assertIn("missing effective limit for test_steps.py ", self.refused(*permit))

    def check_replaced(self, before: str, start: int | str) -> None:
        for permit in self.record_size("assert len(record) == RECORD_BYTES", before=before):
            self.assertIn(f"RECORD_BYTES : {start} -> 16 bytes", self.refused(*permit))

    def test_a_raised_record_size_needs_approval(self):
        self.check_replaced("RECORD_BYTES = 8\nassert len(record) == RECORD_BYTES\n", 8)

    def test_a_record_size_that_replaces_a_literal_limit_needs_approval(self):
        self.check_replaced("assert len(record) <= 8\n", "new")

    def test_a_record_size_that_replaces_a_size_entry_needs_approval(self):
        self.check_replaced('SIZE_BYTES = {"record": 8}\n', "new")

    def test_reassignment_of_an_assertion_to_an_existing_limit(self):
        shared = "STEP_WORD_LIMIT = 483\nBRIEF_WORD_LIMIT = 679\nself.assertLessEqual(len(brief.split()), "
        data = self.limit_change(shared + "STEP_WORD_LIMIT)", shared + "BRIEF_WORD_LIMIT)")
        path = self.folder / "limits.json"
        data["tests"]["test_steps.py"] = []
        path.write_text(json.dumps(data))
        self.assertIn("679", self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path)))

    def test_relay_needs_the_question_and_a_verified_yes_for_this_pr(self):
        from test_approval_relay import PROJECT, answer, merge_relay, message, page, question

        data = self.limit_change()
        prompt = f"Reply with exactly: yes\ntest_steps.py / brief: 483 -> 679 words\nMerge #30 at {data['head']}?"
        path = self.folder / "limits.json"
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        relay = merge_relay(action="merge #30", target="#30", head=data["head"], question="q", quote="yes")
        saved, source_page = self.folder / "relay.txt", self.folder / "page.json"
        saved.write_text(relay)
        data["relay"] = {"project": PROJECT, "message": str(saved), "page": str(source_page)}
        path.write_text(json.dumps(data))
        for source in (page(question(prompt), answer("yes", by="user"), message(12, "later", "stop")),
                       page(question(prompt), answer("yes if approved")), page(question("File it?"), answer("yes")),
                       page(question(prompt.split("\n", 1)[1]), answer("yes")),
                       page(question("\n".join(reversed(prompt.splitlines()))), answer("yes")),
                       page(question(prompt.replace("\nMerge", "\nNot yet.\nMerge")), answer("yes")),
                       page(question(prompt), answer("yes if CI passes")), page(question(prompt), answer("no")),
                       page(question(prompt), answer("yes"), project="another"),
                       page(question(prompt), message(11, "earlier", "no"),
                            message(12, "other", "Close instead?", "assistant_message"), answer("yes", 13))):
            source_page.write_text(json.dumps(source))
            self.assertIn(prompt, self.refused(*permit))
        source_page.write_text(json.dumps(page(question(prompt), answer("yes"))))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)
        source_page.write_text(json.dumps(page(question(prompt), answer("yes"), message(12, "later", "Thanks"))))
        data["relay"]["unchanged"] = ["later"]
        path.write_text(json.dumps(data))
        self.assertIn("PASS: merge permit", self.run_script(*permit).stdout)

    def test_relay_accepts_a_plain_reply_to_the_question_inside_the_leads_formatted_message(self):
        # #1138: the lead posts the question with a heading, a code fence, and its status line and Dashboard link.
        from test_approval_relay import PROJECT, answer, merge_relay, page, question

        data = self.limit_change()
        listed = f"test_steps.py / brief: 483 -> 679 words\nMerge #30 at {data['head']}?"
        path = self.folder / "limits.json"
        path.write_text(json.dumps(data))
        prompt = self.refused("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        prompt = prompt[prompt.index("matt_automode: ") + len("matt_automode: "):prompt.index(listed) + len(listed)]
        posted = (f"## D162: limit approval for PR #30\n\n```\n{prompt}\n```\n\n"
                  "Status: 1 task running, 1 decision waits on you. [Dashboard](https://example.com/dashboard)")
        saved, source_page = self.folder / "relay.txt", self.folder / "page.json"
        data["relay"] = {"project": PROJECT, "message": str(saved), "page": str(source_page)}
        path.write_text(json.dumps(data))
        permit = ("ticket", "permit", "10", "--pr", "30", "--limits", str(path))
        for reply in ("yes", "Yes", "approve", "go with recommended"):
            saved.write_text(merge_relay(action="merge #30", target="#30", head=data["head"], question="q",
                                         quote=reply))
            source_page.write_text(json.dumps(page(question(posted), answer(reply))))
            self.assertIn("PASS: merge permit", self.run_script(*permit).stdout, reply)

    def test_a_relay_made_as_the_leads_answer_step_says_gets_the_permit(self):
        # #1185: the step told the lead to leave the question out of the relay, so the permit refused each yes.
        from test_approval_relay import PROJECT, answer, merge_relay, page, question

        step = " ".join(subprocess.run([sys.executable, str(SCRIPTS / "t3_project_lead.py"), "answer"], cwd=self.tmp,
                                       env=self.env, capture_output=True, text=True, check=True).stdout.split())
        shows = ("show each limit question whole, word for word, in each final message, directly below "
                 '"Item <N>: limit approval"') in step
        cites = "A limit approval needs question: cite its last copy." in step
        data = self.limit_change()
        prompt = f"Reply with exactly: yes\ntest_steps.py / brief: 483 -> 679 words\nMerge #30 at {data['head']}?"
        summary = "Item 7: limit approval\n\nRaise the brief to 679 words, and merge #30?"
        whole = f"Item 7: limit approval\n\n{prompt}\n\n1 running, 1 waiting"
        path, saved, source_page = (self.folder / name for name in ("limits.json", "relay.txt", "page.json"))
        data["relay"] = {"project": PROJECT, "message": str(saved), "page": str(source_page)}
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
        from test_approval_relay import PROJECT, answer, merge_relay, page, question

        data = self.limit_change()
        prompt = f"Reply with exactly: yes\ntest_steps.py / brief: 483 -> 679 words\nMerge #30 at {data['head']}?"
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
                relay = {"project": PROJECT, "message": str(saved), "page": str(source_page)}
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
        question = f"Reply with exactly: yes\ntest_steps.py / brief: 483 -> 679 words\nMerge #30 at {head}?"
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
