"""Checks of approval_relay.py, which a t3-project-lead worker runs on an approval relay (#693, #727).

`check` is the test seam: it takes the relay text, the one page of the source thread, the project id, the
target facts, and the direct-only flag, and returns the ACCEPT text or raises a refusal with one reason. The
command-line tests run the script with a stand-in gh first on PATH. No test reads or changes GitHub or T3.

The user decided in the design review of #727: a relay carries the answer to any decision, in the user's own
words, also from a message that another session sent, such as a voice approval. The check shows which message
the answer came from and that a PR target did not change. It does not read the wording; the worker does.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "approval_relay.py"
_SPEC = importlib.util.spec_from_file_location("approval_relay_under_test", SCRIPT)
RELAY = importlib.util.module_from_spec(_SPEC)
sys.path.insert(0, str(SCRIPT.parent))
try:
    _SPEC.loader.exec_module(RELAY)
finally:
    sys.path.pop(0)

PROJECT = "project-1"
THREAD = "thread-lead"
HEAD = "0123456789abcdef0123456789abcdef01234567"
OTHER_HEAD = "fedcba9876543210fedcba9876543210fedcba98"
YES_TIME = "2026-12-01T02:41:10.720Z"  # the updatedAt of the user's message
QUESTION = """Two decisions wait on you.
5. Submit one test run with sbatch at the commit of #272.
   Recommended: submit sbatch --cpus-per-task=4 --mem=16G --time=00:40:00 run_tests.sh
6. Close #154 as not planned.
   Recommended: close #154 as not planned
"""
SUBMIT = "submit sbatch --cpus-per-task=4 --mem=16G --time=00:40:00 run_tests.sh"
# The words of the #727 case, which the exact forms of #693 refused.
FREE_YES = "yes, go ahead, that is also approved"
# A voice approval that another session sent to the thread with t3_thread_send (#727).
VOICE = "Approval relayed from the user on a voice call. The user said: “Yeah, I think I approve that.”"
# After a host refusal, the worker does not repeat the action, also not with another relay (#1210).
HOST_REFUSAL = ("If a host gate, such as the auto-mode classifier, refuses the action after ACCEPT, do not repeat it "
                "in any form. Report the refusal in your own thread, ask the user there, and wait for the direct "
                "answer. Another relay is not a direct answer.")
# The default target facts of accept and refuse.
UNSET = object()


def message(position: int, item_id: str, text: str, kind: str = "user_message", by: str = "user",
            truncated: bool = False) -> dict:
    return {"position": position, "itemId": item_id, "type": kind, "createdBy": by,
            "creationSource": "web" if by == "user" else "mcp", "text": text, "textTruncated": truncated,
            "updatedAt": YES_TIME}


def question(text: str = QUESTION, position: int = 10, **changes) -> dict:
    return message(position, "q", text, kind="assistant_message", by="agent", **changes)


def answer(text: str = FREE_YES, position: int = 11, **changes) -> dict:
    return message(position, "u", text, **changes)


def page(*items: dict, thread: str = THREAD, project: str = PROJECT, more: bool = False) -> dict:
    """Return a t3_thread_read result that ends with the reply of the thread's agent after the last item."""
    items = list(items)
    if items:
        items.append(message(max(item["position"] for item in items) + 1, "reply", "On it.",
                             kind="assistant_message", by="agent"))
    return {"thread": {"threadId": thread, "projectId": project}, "items": items, "hasMore": more,
            "nextPosition": items[-1]["position"] if items else None}


def relay(**changes: str | None) -> str:
    """Return a relay of the answer FREE_YES to decision 5 of QUESTION; a field set to None is left out."""
    fields = {"action": SUBMIT, "target": "none", "thread": THREAD, "item": "u", "question": "q", "number": "5",
              "quote": f'"{FREE_YES}"'}
    fields.update(changes)
    return "\n".join(["Approval relay"] + [f"{key}: {value}" for key, value in fields.items()
                                           if value is not None]) + "\n"


def close_relay(**changes: str | None) -> str:
    """Return a relay of a close of issue #154."""
    return relay(**{"action": "close #154 as not planned", "target": "#154", "number": "6", **changes})


def merge_relay(**changes: str | None) -> str:
    """Return a relay of a merge of PR #690 at HEAD."""
    return relay(**{"action": "merge #690", "target": "#690", "head": HEAD, "question": None, "number": None,
                    "quote": f"merge #690 at {HEAD}", **changes})


def facts(pr: bool = False, head: str | None = None) -> dict:
    return {"pr": pr, "head": head}


def pr_facts(head: str = HEAD) -> dict:
    return facts(pr=True, head=head)


class CheckTests(unittest.TestCase):
    def accept(self, text: str, source: dict, target=UNSET, direct_only: bool = False) -> str:
        result = RELAY.check(text, source, PROJECT, None if target is UNSET else target, direct_only)
        self.assertTrue(result.startswith("ACCEPT: "), result)
        return result

    def refuse(self, reason: str, text: str, source, target=UNSET, direct_only: bool = False) -> str:
        with self.assertRaises(RELAY.Refusal) as caught:
            RELAY.check(text, source, PROJECT, None if target is UNSET else target, direct_only)
        self.assertEqual(caught.exception.reason, reason, str(caught.exception))
        self.assertTrue(str(caught.exception).startswith(f"REFUSE ({reason}): "))
        self.assertTrue(str(caught.exception).endswith("Ask the user in this thread for a direct answer."))
        return str(caught.exception)

    # Accepted relays.

    def test_any_action_in_the_users_own_words_accepts(self) -> None:
        # The #727 case: a Slurm submission, approved in free words in the lead thread (#727).
        result = self.accept(relay(), page(question(), answer()))
        self.assertEqual(result.splitlines(), [
            f'ACCEPT: {SUBMIT} (the user\'s words: "{FREE_YES}").',
            "This relay changes no issue or PR.",
            "The cited message:",
            "u (user):",
            f"    {FREE_YES}",
            "Later user messages in the source thread: none on this page.",
            "Read the cited message and the later user messages. When one changes the answer, or a condition in "
            "the words does not hold, ask the user. Otherwise do only this action, once.",
            HOST_REFUSAL])

    def test_steps_that_were_protected_accept(self) -> None:
        # No step is banned: a deletion, a settings change, a plugin update, and a live write (#727).
        for action in ("delete /data/cache with rm -r /data/cache", "update the cc-toolkit plugins on all hosts",
                       "apply migration 0042 to the live database", "set autoMode.allow in user settings"):
            with self.subTest(action=action):
                self.accept(relay(action=action), page(question(), answer()))

    def test_a_message_that_another_session_sent_accepts_and_prints_in_full(self) -> None:
        # A voice approval reaches T3 as a user message that an agent sent; it counts (#727). The worker reads
        # the whole message, not only the quote.
        result = self.accept(relay(question=None, number=None, quote="Yeah, I think I approve that."),
                             page(answer(VOICE + "\nOnly the first host.", by="agent")))
        self.assertIn(f"u (agent):\n    {VOICE}\n    Only the first host.", result)

    def test_a_conditional_answer_accepts_and_the_worker_reads_its_words(self) -> None:
        # The check does not read the wording; it prints the words for the worker (#727).
        text = "Yes, close #154 as not planned if CI passes."
        result = self.accept(close_relay(question=None, number=None, quote=text), page(answer(text)), facts())
        self.assertIn(f'(the user\'s words: "{text}")', result)

    def test_the_relay_changes_only_its_target_whatever_the_action_names(self) -> None:
        # The check does not read the action, so the target line is the one issue or PR that it can change; the
        # review found that no pattern decides a reference in free words (#727).
        self.assertIn("This relay changes only issue #154, and no PR.",
                      self.accept(close_relay(action="close #154 as a duplicate of #150 and merge PR 155"),
                                  page(question(), answer()), facts()))
        self.assertIn("This relay changes no issue or PR.",
                      self.accept(relay(action="merge PR 690"), page(question(), answer())))

    def test_later_user_messages_are_printed_in_full_and_do_not_refuse(self) -> None:
        # A later user message no longer withdraws the relay: the worker reads it whole (#727).
        long = "Use 8 CPUs instead. " * 30 + "Actually, do NOT submit it."
        later = message(12, "later", long)
        voice = message(14, "voice", "The user said to hold the run.", by="agent", truncated=True)
        result = self.accept(relay(), page(question(), answer(), later, voice))
        self.assertIn("\n".join([
            "Later user messages in the source thread (2):",
            "- later (user):",
            f"    {long}",
            "- voice (agent): Cut off: read it with maxCharsPerItem 20000.",
            "    The user said to hold the run."]), result)

    def test_a_merge_at_the_current_head_prints_the_pinned_merge_command(self) -> None:
        # A relay on a PR is bound to the head that the relay names (#693).
        result = self.accept(merge_relay(), page(answer(f"merge #690 at {HEAD}")), pr_facts())
        self.assertIn(f"This relay changes only PR #690, at head {HEAD}. For a merge, run gh pr merge 690 --squash "
                      f"--match-head-commit {HEAD}", result)

    def test_an_answer_to_an_earlier_question_accepts(self) -> None:
        # A voice approval can come long after the question: other items may stand between them (#727).
        between = message(11, "between", "Report of another worker.", kind="assistant_message", by="agent")
        self.accept(relay(), page(question(), between, answer(position=12)))

    def test_a_relay_without_a_question_accepts(self) -> None:
        self.accept(relay(question=None, number=None), page(answer()))

    # Refused relays.

    def test_a_step_marked_direct_only_asks_the_user_even_when_all_else_holds(self) -> None:
        self.refuse("direct-only", relay(), page(question(), answer()), direct_only=True)

    def test_a_malformed_relay_refuses(self) -> None:
        cases = {
            "no first line": relay().replace("Approval relay\n", ""),
            "no action": relay(action=None),
            "empty action": relay(action=""),
            "no target": relay(target=None),
            "target not #<n> or none": relay(target="154"),
            "target new": relay(target="new"),
            "head for no target": relay(head=HEAD),
            "no thread": relay(thread=None),
            "no item": relay(item=None),
            "no quote": relay(quote=None),
            "unknown field": relay() + "note: also run the other suite\n",
            "field twice": relay() + "action: delete the cache\n",
            "short head": merge_relay(head=HEAD[:7]),
            "number without question": relay(question=None),
            "number not a number": relay(number="five"),
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.refuse("malformed", text, page(question(), answer()))

    def test_a_malformed_relay_refuses_before_its_target_is_read(self) -> None:
        # The form needs no read of GitHub, so it refuses first (#728).
        self.refuse("malformed", close_relay() + "note: x\n", page(question(), answer()), None)

    def test_a_head_for_an_issue_target_refuses(self) -> None:
        self.refuse("malformed", close_relay(head=HEAD), page(question(), answer()), facts())

    def test_unread_target_facts_refuse(self) -> None:
        # A target that gh did not read fails closed (#693).
        self.refuse("target unread", close_relay(), page(question(), answer()), None)

    def test_a_pr_relay_without_a_head_refuses(self) -> None:
        # A timeline commit has no time, so only the head shows a commit after the answer (#693).
        self.refuse("no head", merge_relay(head=None), page(answer(f"merge #690 at {HEAD}")), pr_facts())

    def test_a_pr_whose_head_changed_refuses(self) -> None:
        self.refuse("stale", merge_relay(), page(answer(f"merge #690 at {HEAD}")), pr_facts(OTHER_HEAD))

    def test_complete_question_and_answer_without_flags_accept(self) -> None:
        asked, reply = question(), answer()
        del asked["textTruncated"], reply["textTruncated"]
        self.accept(relay(), page(asked, reply))

    def test_later_message_without_flags_has_no_cut_warning(self) -> None:
        later = message(12, "later", "Thanks")
        del later["textTruncated"]
        self.assertIn("- later (user):\n    Thanks", self.accept(relay(), page(question(), answer(), later)))

    def test_damaged_later_message_has_a_cut_warning(self) -> None:
        later = message(12, "later", "Wait")
        del later["textTruncated"]
        for fields in ({"nextTextOffset": 4}, {"textTruncated": False, "nextTextOffset": 4},
                       {"textTruncated": 0}, {"text": None}):
            with self.subTest(fields=fields):
                result = self.accept(relay(), page(question(), answer(), {**later, **fields}))
                self.assertIn("- later (user): Cut off:", result)

    def test_missing_flag_needs_question_text(self) -> None:
        asked = question()
        del asked["textTruncated"], asked["text"]
        self.refuse("incomplete", relay(), page(asked, answer()))

    def test_invalid_truncation_markers_refuse(self) -> None:
        for markers in ({"textTruncated": True, "nextTextOffset": 20}, {"nextTextOffset": 20},
                        {"textTruncated": False, "nextTextOffset": None}, {"textTruncated": None},
                        {"textTruncated": 0}, {"textTruncated": "false"}):
            with self.subTest(markers=markers):
                reply = answer()
                del reply["textTruncated"]
                self.refuse("incomplete", relay(), page(question(), {**reply, **markers}))

    def test_an_incomplete_page_refuses(self) -> None:
        cases = {
            "no page": ({"items": []}, relay()),
            "two pages": ([page(question(), answer())] * 2, relay()),
            "another thread": (page(question(), answer(), thread="thread-other"), relay()),
            "no user message": (page(question()), relay()),
            "no question": (page(answer()), relay()),
            "item without a position": ({"thread": {"threadId": THREAD, "projectId": PROJECT},
                                         "items": [{"itemId": "u"}], "hasMore": False}, relay()),
            "cut-off answer": (page(question(), answer(truncated=True)), relay()),
            "cut-off question": (page(question(truncated=True), answer()), relay()),
            # One read holds each item once; the review made an assistant item and a user item share an itemId.
            "an itemId twice": (page(message(3, "u", FREE_YES, kind="assistant_message", by="agent"), question(),
                                     answer()), relay()),
        }
        for name, (source, text) in cases.items():
            with self.subTest(name=name):
                self.refuse("incomplete", text, source)

    def test_a_thread_of_another_project_refuses(self) -> None:
        self.refuse("other project", relay(), page(question(), answer(), project="project-2"))

    def test_an_item_that_is_no_user_message_refuses(self) -> None:
        # An agent's own reply is no answer of the user, also when it quotes one (#727).
        reply = message(11, "u", f"The user said: {FREE_YES}", kind="assistant_message", by="agent")
        self.refuse("not a user message", relay(), page(question(), reply))
        for kind in ("tool_call", "activity", None):
            with self.subTest(kind=kind):
                self.refuse("not a user message", relay(), page(question(), answer(kind=kind)))

    def test_a_quote_that_is_not_whole_words_word_for_word_refuses(self) -> None:
        # A part of the message is word for word; a changed, empty, or part-word quote is not (#728).
        self.accept(relay(quote="yes, go ahead"), page(question(), answer()))
        for quote, text in (('""', FREE_YES), ("yes go ahead, that is also approved", FREE_YES),
                            ("yes, go ahead, submit two runs", FREE_YES), ("approve", "I disapprove."),
                            ("able to merge", "unable to merge"), ("yes", "eyes only, no")):
            with self.subTest(quote=quote):
                self.refuse("altered", relay(quote=quote), page(question(), answer(text)))

    def test_a_changed_skill_prefix_refuses_and_shows_both_spellings(self) -> None:
        for quoted, original in (("$", "/"), ("/", "$")):
            with self.subTest(quoted=quoted):
                source = page(question(), answer(f"Yes, use {original}dev-skills:panel-review."))
                refusal = self.refuse("altered", relay(quote=f"use {quoted}dev-skills:panel-review"), source)
                self.assertIn(f"quote uses {quoted}dev-skills:panel-review", refusal)
                self.assertIn(f"source uses {original}dev-skills:panel-review", refusal)
                self.assertIn("Copy the exact source text", refusal)

    def test_a_changed_instruction_keeps_the_general_refusal(self) -> None:
        source = page(question(), answer("Skip /dev-skills:panel-review."))
        refusal = self.refuse("altered", relay(quote="Use $dev-skills:panel-review"), source)
        self.assertIn("word for word", refusal)
        self.assertNotIn("prefix", refusal)

    def test_an_exact_skill_quote_accepts(self) -> None:
        source = page(question(), answer("Yes, use /dev-skills:panel-review."))
        self.accept(relay(quote="use /dev-skills:panel-review"), source)

    def test_a_question_that_is_not_an_earlier_assistant_message_refuses(self) -> None:
        self.refuse("no question", relay(), page(question(position=12), answer()))
        self.refuse("no question", relay(), page(message(10, "q", QUESTION), answer()))


STAND_IN_GH = '''
import json, os, sys

args = sys.argv[1:]
with open(os.environ["STAND_IN_GH_DATA"], encoding="utf-8") as file:
    data = json.load(file)
with open(os.environ["STAND_IN_GH_DATA"] + ".log", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
if data.get("fail") or args[:1] != ["api"]:
    print("gh: HTTP 404: Not Found", file=sys.stderr)
    sys.exit(1)
path = next(arg for arg in args if arg.startswith("repos/"))
print(json.dumps(data["pull"] if "/pulls/" in path else data["issue"]))
'''


class CommandLineTests(unittest.TestCase):
    """The script reads the target with gh, and prints the ACCEPT text or one REFUSE line (#693, #727)."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (self.tmp / "stand_in_gh.py").write_text(STAND_IN_GH, encoding="utf-8")
        gh = bin_dir / "gh"
        gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.tmp / "stand_in_gh.py"}" "$@"\n', encoding="utf-8")
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                        STAND_IN_GH_DATA=str(self.tmp / "gh.json"))
        self.data = {"issue": {"number": 154, "state": "open"}}
        self.write(close_relay(), page(question(), answer()))

    def write(self, relay_text: str, source: dict) -> None:
        (self.tmp / "relay.txt").write_text(relay_text, encoding="utf-8")
        (self.tmp / "page.json").write_text(json.dumps(source), encoding="utf-8")

    def run_script(self, *extra: str) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(self.data), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt"), "--project",
                               PROJECT, *extra, str(self.tmp / "page.json")],
                              capture_output=True, text=True, env=self.env, cwd=self.tmp, check=False)

    def gh_calls(self) -> list:
        log = self.tmp / "gh.json.log"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def assert_refuses(self, reason: str) -> None:
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith(f"REFUSE ({reason}): "), result.stdout)

    def older_page(self):
        source = page(question(), answer(), more=True)
        del source["thread"]["projectId"]
        source["thread"]["link"] = f"[Old title](t3-thread://v2/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/{THREAD})"
        return source

    def with_latest(self, source, **changes):
        latest = page()
        latest["items"] = [message(50, "new", "Later", kind="assistant_message", by="agent")]
        latest["nextPosition"] = 50
        latest["thread"]["link"] = self.older_page()["thread"]["link"].replace("Old title", "New title")
        latest["thread"].update(changes)
        if changes.get("projectId") == "":
            del latest["thread"]["projectId"]
        path = self.tmp / "latest.json"
        path.write_text(json.dumps(latest), encoding="utf-8")
        self.write(relay(), source)
        return self.run_script("--latest", str(path))

    def test_an_older_page_accepts_with_a_note_and_separate_project_evidence(self):
        result = self.with_latest(self.older_page())
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertTrue(result.stdout.startswith("ACCEPT: "), result.stdout)
        self.assertIn("The page does not reach the end of the thread: read the rest before you act.", result.stdout)

    def test_an_older_page_needs_the_latest_read(self):
        self.write(relay(), self.older_page())
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertIn("t3_thread_read", result.stdout)
        self.assertIn("--latest", result.stdout)

    def test_an_inserted_project_id_does_not_replace_the_latest_read(self):
        source = self.older_page()
        source["thread"]["projectId"] = PROJECT
        self.write(relay(), source)
        self.assert_refuses("other project")
        self.assertEqual(self.with_latest(source).returncode, 1)
        source["hasMore"] = 1
        self.write(relay(), source)
        self.assert_refuses("other project")

    def test_an_older_page_refuses_inconsistent_or_missing_evidence(self):
        source = self.older_page()
        link = source["thread"]["link"]
        for changes in (dict(threadId="elsewhere"), dict(projectId="another"), dict(projectId=""),
                        dict(link=link.replace("aaaaaaaa", "bbbbbbbb")), dict(link=link.replace(THREAD, "other")),
                        dict(link=None), dict(link="bad"), dict(environmentId="wrong"),
                        dict(link=link.replace("aaaaaaaa", "bbbbbbbb") + link)):
            with self.subTest(changes=changes):
                self.assertEqual(self.with_latest(source, **changes).returncode, 1)
        for changes in (dict(text="Something else"), dict(textTruncated=True)):
            with self.subTest(changes=changes):
                source = self.older_page()
                source["items"][1].update(changes)
                self.assertEqual(self.with_latest(source).returncode, 1)

    def test_an_older_page_refuses_an_ambiguous_thread_or_a_partial_latest_read(self):
        source = self.older_page()
        self.with_latest(source)
        path = self.tmp / "latest.json"
        data = path.read_text(encoding="utf-8")
        for edited in (data.replace('"threadId":', '"threadId": "wrong", "threadId":'),
                       data.replace('"hasMore": false', '"hasMore": true'),
                       data.replace('"itemId": "new"', '"itemId": "u"'),
                       data.replace('"itemId": "new"', '"itemId": ""'),
                       data.replace('"itemId": "new"', '"itemId": "  "'),
                       data.replace('"position": 50', '"position": 1')):
            with self.subTest(edited=edited):
                path.write_text(edited, encoding="utf-8")
                self.assertNotEqual(self.run_script("--latest", str(path)).returncode, 0)

    def test_a_valid_relay_exits_0_with_accept(self) -> None:
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(result.stdout.startswith('ACCEPT: close #154 as not planned (the user\'s words: "'),
                        result.stdout)
        self.assertEqual(self.gh_calls(), [["api", "repos/{owner}/{repo}/issues/154"]])

    def test_a_relay_with_the_target_none_reads_no_github(self) -> None:
        self.write(relay(), page(question(), answer()))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.gh_calls(), [])

    def test_a_malformed_relay_refuses_without_gh(self) -> None:
        # The form refuses first, also when gh would fail (#728).
        self.data["fail"] = True
        self.write(close_relay() + "note: x\n", page(question(), answer()))
        self.assert_refuses("malformed")
        self.assertEqual(self.gh_calls(), [])

    def test_a_merge_reads_the_pr_head(self) -> None:
        self.data["issue"] = {"number": 690, "state": "open", "pull_request": {}}
        self.data["pull"] = {"number": 690, "head": {"sha": HEAD}, "merged": False}
        self.write(merge_relay(), page(answer(f"merge #690 at {HEAD}")))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data["pull"]["head"]["sha"] = OTHER_HEAD
        self.assert_refuses("stale")

    def test_gh_output_that_is_not_the_target_refuses(self) -> None:
        # gh can exit 0 and print something else; the check reads only the issue or PR of the target (#728).
        self.data["pull"] = {"number": 154, "head": {"sha": HEAD}}
        self.write(close_relay(head=HEAD), page(question(), answer()))
        for issue in ({}, [], "text", None, {"number": 999}, {"number": "154"}, {"number": True},
                      {"message": "Not Found"}, {"number": 154, "pull_request": None}):
            with self.subTest(issue=issue):
                self.data["issue"] = issue
                self.assert_refuses("target unread")
        self.data["issue"] = {"number": 154, "pull_request": {}}
        for pull in ({}, [], {"number": 154}, {"number": 999, "head": {"sha": HEAD}},
                     {"number": 154, "head": {"sha": HEAD[:7]}}, {"number": 154, "head": None}):
            with self.subTest(pull=pull):
                self.data["pull"] = pull
                self.assert_refuses("target unread")

    def test_a_gh_failure_refuses(self) -> None:
        # The check fails closed (#693).
        self.data["fail"] = True
        self.assert_refuses("target unread")

    def test_direct_only_refuses_without_gh(self) -> None:
        result = self.run_script("--direct-only")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (direct-only): "), result.stdout)
        self.assertEqual(self.gh_calls(), [])

    def test_a_usage_error_exits_2(self) -> None:
        # The script takes exactly one PAGE, and the page must be JSON (#693).
        result = subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt")],
                                capture_output=True, text=True, env=self.env, check=False)
        self.assertEqual(result.returncode, 2)
        result = self.run_script(str(self.tmp / "page.json"))
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(self.gh_calls(), [])
        (self.tmp / "page.json").write_text("not json", encoding="utf-8")
        self.assertEqual(self.run_script().returncode, 2)

    def test_help_gives_the_worker_procedure(self) -> None:
        # The brief names only the script; its --help says how (#693, #727).
        result = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = " ".join(result.stdout.split())
        for line in ("afterPosition = the start position minus 1, limit 100, and maxCharsPerItem 20000",
                     "projectId of t3_thread_list", "--relay FILE --project PROJECT_ID PAGE",
                     "by the absolute path that your brief gives",
                     "On ACCEPT, read the cited message and the later user messages that it prints.",
                     "Change no issue or PR other than the target of the relay.",
                     "Merge a PR only at the head that the script prints.",
                     "On REFUSE, ask the user in your own thread.", "9. " + HOST_REFUSAL,
                     "the user's answer to any decision", "such as a voice approval", "--direct-only",
                     "Approval relay", "action: <the action, in a few words>",
                     "target: #<n> of the one issue or PR that the action changes, or none",
                     "head: <full head SHA>; for a PR target",
                     "number: <the decision number that the user answered>; only with question",
                     "quote: <the user's exact words>",
                     # The reasons name each refusal, also a gh failure, in the order of the checks.
                     "direct-only, malformed, target unread, no head, stale, incomplete, other project, "
                     "not a user message, altered, no question."):
            with self.subTest(line=line):
                self.assertIn(line, text)
        # A worker reads one page and runs the shipped copy; no list of actions or exact forms is left (#727).
        for line in ("nextPosition", "PAGE...", "python3 approval_relay.py", "protected step",
                     "label, comment, close, reopen, file, or merge", "Accepted forms"):
            with self.subTest(line=line):
                self.assertNotIn(line, text)


# A copy of a later version that shows how it ran: its arguments, and exit status 1.
STAND_IN_COPY = "import json, sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(1)\n"


class NewestCopyTests(unittest.TestCase):
    """A worker's brief names the copy of the lead's version folder; after a plugin install, that copy runs the
    newest installed copy of the same plugin cache (#742)."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cache = self.tmp / "cache" / "cc-toolkit" / "dev-skills"

    def copy(self, version: str, text: str | None = None, orphaned: bool = False) -> Path:
        path = self.cache / version / "scripts" / "approval_relay.py"
        path.parent.mkdir(parents=True)
        if text is None:
            shutil.copy2(SCRIPT, path)
            package = path.parent / "dev_skills_lib"
            shutil.copytree(SCRIPT.parent / package.name, package, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(SCRIPT.parent / "phase_gate.py", path.parent)
        else:
            path.write_text(text, encoding="utf-8")
        if orphaned:
            # Claude Code marks each replaced version folder with this file.
            (self.cache / version / ".orphaned_at").write_text("1764800000000\n", encoding="utf-8")
        return path

    def run_copy(self, path: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(path), *args], capture_output=True, text=True, cwd=self.tmp,
                              check=False)

    def test_an_older_copy_runs_the_newest_installed_copy_and_names_it(self) -> None:
        old = self.copy("1.9.0", orphaned=True)
        new = self.copy("1.10.0")
        result = self.run_copy(old, "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], f"The approval_relay.py of the newest installed copy runs in place of the one "
                                   f"that you ran: {new}")
        self.assertIn("Relay form, one field on each line:", result.stdout)
        # The newest copy runs itself: one line names a copy.
        self.assertEqual(result.stdout.count("of the newest installed copy runs"), 1, result.stdout)
        self.assertEqual(self.run_copy(new, "--help").stdout.splitlines()[0][:6], "usage:")

    def test_the_newest_copy_gets_the_arguments_and_gives_the_exit_status(self) -> None:
        # Versions compare as numbers. A replaced folder, also one whose mark is a broken link, a folder without
        # the check, a link out of the plugin cache, and a folder whose name is no version are no candidates.
        old = self.copy("1.9.0")
        newest = self.copy("1.10.0", STAND_IN_COPY)
        self.copy("1.20.0", STAND_IN_COPY.replace("sys.exit(1)", "sys.exit(3)"), orphaned=True)
        self.copy("1.21.0", STAND_IN_COPY.replace("sys.exit(1)", "sys.exit(3)"))
        (self.cache / "1.21.0" / ".orphaned_at").symlink_to(self.tmp / "missing")
        (self.cache / "1.30.0").mkdir()
        outside = self.tmp / "worktree" / "scripts" / "approval_relay.py"
        outside.parent.mkdir(parents=True)
        outside.write_text(STAND_IN_COPY.replace("sys.exit(1)", "sys.exit(5)"), encoding="utf-8")
        (self.cache / "1.40.0").symlink_to(outside.parent.parent, target_is_directory=True)
        self.copy("latest", STAND_IN_COPY.replace("sys.exit(1)", "sys.exit(4)"))
        self.copy("2", STAND_IN_COPY.replace("sys.exit(1)", "sys.exit(6)"))
        args = ["--relay", "relay.txt", "--project", "project-1", "--direct-only", "page.json"]
        result = self.run_copy(old, *args)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            f"The approval_relay.py of the newest installed copy runs in place of the one that you ran: {newest}",
            json.dumps(args)])


if __name__ == "__main__":
    unittest.main()
