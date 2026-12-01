"""Checks of approval_relay.py, which a t3-project-lead worker runs on an approval relay (#693).

`check` is the test seam: it takes the relay text, the pages of the source thread, the project id, the
target facts, the direct-only flag, and the owner/name of the current repository, and returns the ACCEPT line
or raises a refusal with one reason. The command-line tests run the script with a stand-in gh first on PATH.
No test reads or changes GitHub or T3.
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
_SPEC.loader.exec_module(RELAY)

PROJECT = "project-1"
REPO = "me/this-repo"  # the owner/name of the current repository, which gh reads
THREAD = "thread-lead"
HEAD = "0123456789abcdef0123456789abcdef01234567"
OTHER_HEAD = "fedcba9876543210fedcba9876543210fedcba98"
BEFORE = "2026-12-01T02:40:00Z"  # a GitHub event before the yes
YES_TIME = "2026-12-01T02:41:10.720Z"  # the updatedAt of the user's message
AFTER = "2026-12-01T02:45:00Z"  # a GitHub event after the yes
QUESTION = """Two decisions wait on you.
5. Label #150 as a bug, or leave it?
   Recommended: label #150 bug
6. **Close #154** as not planned, or keep it open?
   ➡️ **Recommended:** close #154 as not planned
"""
MERGE_QUESTION = f"1. Merge #690 now?\n   Recommended: merge #690 at {HEAD}\n"
SELF_CONTAINED = "Yes, close #154 as not planned. Thanks!"
# The default target facts of accept and refuse.
UNSET = object()


def message(position: int, item_id: str, text: str, kind: str = "user_message", by: str = "user",
            updated: str = YES_TIME, truncated: bool = False) -> dict:
    return {"position": position, "itemId": item_id, "type": kind, "createdBy": by,
            "creationSource": "web" if by == "user" else "provider", "text": text, "textTruncated": truncated,
            "updatedAt": updated}


def question(text: str = QUESTION, position: int = 10) -> dict:
    return message(position, "q", text, kind="assistant_message", by="agent", updated="2026-12-01T02:30:00.000Z")


def answer(text: str, position: int = 11, **changes) -> dict:
    return message(position, "u", text, **changes)


def page(*items: dict, thread: str = THREAD, project: str = PROJECT, more: bool = False, reply: bool = True) -> dict:
    """Return a t3_thread_read result. It ends with the reply of the thread's agent after the last item, as a
    full read of the thread does; reply=False leaves the reply out."""
    items = list(items)
    if reply and items:
        items.append(message(max(item["position"] for item in items) + 1, "reply", "On it.",
                             kind="assistant_message", by="agent"))
    return {"thread": {"threadId": thread, "projectId": project}, "items": items, "hasMore": more,
            "nextPosition": items[-1]["position"] if items else None}


def relay(**changes: str | None) -> str:
    """Return a relay message; a field set to None is left out."""
    fields = {"action": "close", "target": "#154", "thread": THREAD, "item": "u",
              "quote": '"close #154 as not planned"'}
    fields.update(changes)
    return "\n".join(["Approval relay"] + [f"{key}: {value}" for key, value in fields.items()
                                           if value is not None]) + "\n"


def facts(state: str = "open", pr: bool = False, head: str | None = None, events=(), login: str = "me") -> dict:
    """Return the facts of an open issue whose timeline changed only before the yes, with the changes."""
    return {"state": state, "pr": pr, "head": head, "login": login,
            "events": [("labeled", BEFORE, "other"), ("commented", BEFORE, "other"), *events]}


class CheckTests(unittest.TestCase):
    def accept(self, text: str, pages: list, target=UNSET, direct_only: bool = False, repo: str | None = REPO) -> str:
        line = RELAY.check(text, pages, PROJECT, facts() if target is UNSET else target, direct_only, repo)
        self.assertTrue(line.startswith("ACCEPT: "), line)
        return line

    def refuse(self, reason: str, text: str, pages: list, target=UNSET, direct_only: bool = False,
               repo: str | None = REPO) -> str:
        with self.assertRaises(RELAY.Refusal) as caught:
            RELAY.check(text, pages, PROJECT, facts() if target is UNSET else target, direct_only, repo)
        self.assertEqual(caught.exception.reason, reason, str(caught.exception))
        self.assertTrue(str(caught.exception).startswith(f"REFUSE ({reason}): "))
        self.assertTrue(str(caught.exception).endswith("Ask the user in this thread for a direct yes."))
        return str(caught.exception)

    # Accepted relays.

    def test_a_self_contained_yes_accepts(self) -> None:
        # The user's own sentence names the action and one target; "not planned" is a close reason (#693).
        line = self.accept(relay(), [page(answer(SELF_CONTAINED))])
        self.assertEqual(line, 'ACCEPT: close #154 (the yes covers: "Yes, close #154 as not planned."). '
                               "Do only this action now.")

    def test_an_imperative_without_a_yes_word_accepts(self) -> None:
        # A sentence that starts with the action word asks for the action (#693).
        for text in ("Close #154 as not planned.", "Please close #154 as not planned."):
            with self.subTest(text=text):
                self.accept(relay(quote=text), [page(answer(text))])

    def test_a_url_of_this_repository_names_the_target(self) -> None:
        # The owner/name that gh reads in the current checkout tells this repository from another one (#693).
        for url in ("https://github.com/me/this-repo/issues/154", "https://github.com/Me/This-Repo/pull/154"):
            with self.subTest(url=url):
                self.accept(relay(quote=f"close {url} as not planned"),
                            [page(answer(f"Yes, close {url} as not planned."))])

    def test_a_numbered_yes_accepts_the_recommended_option(self) -> None:
        # "6, yes" answers entry 6 of the question directly before it, and takes its Recommended line (#693).
        line = self.accept(relay(question="q", number="6", quote="6, yes"),
                           [page(question(), answer("6, yes"))])
        self.assertIn('(the yes covers: "close #154 as not planned")', line)

    def test_a_go_with_recommended_reply_accepts_each_recommended_option(self) -> None:
        # A blanket "go with recommended" takes the Recommended line of each entry (#693, #690).
        pages = [page(question(), answer("yes, go with recommended"))]
        self.accept(relay(question="q", number="6", quote="yes, go with recommended"), pages)
        line = self.accept(relay(action="label", target="#150", question="q", number="5",
                                 quote="yes, go with recommended"), pages)
        self.assertIn('"label #150 bug"', line)
        for text in ("Yes, go with the recommended options.", "OK, approve all recommended.",
                     "Yes, take the recommended ones.", "yes, all recommended"):
            with self.subTest(text=text):
                self.accept(relay(question="q", number="6", quote=text), [page(question(), answer(text))])

    def test_a_numbered_entry_in_a_markdown_heading_accepts(self) -> None:
        # A report may write each numbered entry as a Markdown heading (#693).
        headings = ("### 5. Label #150 as a bug\nRecommended: label #150 bug\n"
                    "### 6. Close #154\nRecommended: close #154 as not planned\n")
        line = self.accept(relay(question="q", number="6", quote="6, yes"),
                           [page(question(headings), answer("6, yes"))])
        self.assertIn('(the yes covers: "close #154 as not planned")', line)

    def test_a_plain_yes_to_one_numbered_entry_accepts(self) -> None:
        # With one numbered entry, a plain yes names it (#693).
        self.accept(relay(question="q", number="1", quote="ok"),
                    [page(question("1. Close #154 as not planned?"), answer("ok"))])

    def test_go_is_a_yes_only_on_its_own_or_as_go_ahead(self) -> None:
        # "go" in another phrase, such as "go over", is no yes, even to one numbered entry (#693).
        one_entry = "1. Close #154 as not planned?"
        for text in ("go", "Go ahead.", "1, go for it"):
            with self.subTest(text=text):
                self.accept(relay(question="q", number="1", quote=text), [page(question(one_entry), answer(text))])
        text = "Let's go over it tomorrow."
        self.refuse("ambiguous", relay(question="q", number="1", quote=text),
                    [page(question(one_entry), answer(text))])

    def test_a_merge_with_the_matching_head_accepts_and_prints_the_merge_command(self) -> None:
        # A merge counts only for the head SHA of the yes, and the worker merges with it as the match head (#693).
        line = self.accept(relay(action="merge", target="#690", head=HEAD, question="q", number="1", quote="1, yes"),
                           [page(question(MERGE_QUESTION), answer("1, yes"))], facts(pr=True, head=HEAD))
        self.assertTrue(line.endswith(f"gh pr merge 690 --squash --match-head-commit {HEAD}"), line)

    def test_a_comment_by_the_gh_login_after_the_yes_still_accepts(self) -> None:
        # The account that gh uses is the user's own (#693).
        self.accept(relay(), [page(answer(SELF_CONTAINED))], facts(events=[("commented", AFTER, "me")]))

    def test_a_follow_up_issue_needs_no_target_facts(self) -> None:
        # Target new has no GitHub state to read (#693).
        self.accept(relay(action="file", target="new", quote="file a follow-up issue for the flaky test"),
                    [page(answer("Yes, file a follow-up issue for the flaky test."))], None)

    def test_pages_in_any_order_with_a_repeated_item_accept(self) -> None:
        # The check sorts the items of all pages by position and reads each item once (#693).
        pages = [page(answer("6, yes"), message(12, "a", "Done.", kind="assistant_message", by="agent"), reply=False),
                 page(question(), answer("6, yes"), more=True, reply=False)]
        self.accept(relay(question="q", number="6", quote="6, yes"), pages)

    # Refused relays, in the order of the checks.

    def test_a_step_marked_direct_only_asks_the_user_even_when_all_else_holds(self) -> None:
        # A protected step, or one that the brief marks direct-only, takes no relay (#693).
        self.refuse("direct-only", relay(), [page(answer(SELF_CONTAINED))], direct_only=True)

    def test_an_action_outside_the_relay_classes_refuses(self) -> None:
        # Only the six issue and PR actions take a relay (#693).
        self.refuse("outside scope", relay(action="delete"), [page(answer(SELF_CONTAINED))])

    def test_a_merge_of_an_issue_refuses(self) -> None:
        # Only a PR merges (#693).
        self.refuse("outside scope", relay(action="merge", head=HEAD, quote="close #154"),
                    [page(answer(SELF_CONTAINED))])

    def test_a_reopen_of_a_pr_refuses(self) -> None:
        # The relay classes reopen an issue, not a PR (#693).
        self.refuse("outside scope", relay(action="reopen", quote="close #154"), [page(answer(SELF_CONTAINED))],
                    facts(state="closed", pr=True, head=HEAD))

    def test_unread_target_facts_refuse(self) -> None:
        # The check fails closed when gh could not read the target (#693).
        self.refuse("target unread", relay(), [page(answer(SELF_CONTAINED))], None)

    def test_a_malformed_relay_refuses(self) -> None:
        # A relay with a missing or invalid field names no exact action (#693).
        pages = [page(answer(SELF_CONTAINED))]
        for text in (relay(item=None), relay(number="6"), relay(head="abc1234"), relay(target="new"),
                     relay(action="file"), relay().replace("Approval relay", "Relay"), relay() + "note: x\n"):
            with self.subTest(text=text):
                self.refuse("malformed", text, pages)

    def test_a_merge_without_a_head_refuses(self) -> None:
        # A merge relay counts only with the full head SHA (#693).
        self.refuse("no head", relay(action="merge", target="#690", question="q", number="1", quote="1, yes"),
                    [page(question(MERGE_QUESTION), answer("1, yes"))], facts(pr=True, head=HEAD))

    def test_a_relay_on_a_pr_without_a_head_refuses(self) -> None:
        # A relay on a PR is bound to the head of the yes: a timeline commit has no time, so only the head shows a
        # commit after the yes (#693).
        cases = (("close", "close #154 as not planned", SELF_CONTAINED),
                 ("comment", "comment on #154 with the logs", "Yes, comment on #154 with the logs."),
                 ("label", "label #154 as a bug", "Yes, label #154 as a bug."))
        for action, quote, text in cases:
            with self.subTest(action=action):
                self.refuse("no head", relay(action=action, quote=quote), [page(answer(text))],
                            facts(pr=True, head=HEAD))

    def test_pages_that_stop_early_refuse(self) -> None:
        # Without the end of the thread, a later message could withdraw the yes (#693).
        self.refuse("incomplete", relay(), [page(answer(SELF_CONTAINED), more=True)])

    def test_pages_without_an_item_after_the_users_message_refuse(self) -> None:
        # A read with itemId returns that item alone, so a page that ends at the user's message may hide a later
        # message that withdraws the yes (#693).
        self.refuse("incomplete", relay(), [page(answer(SELF_CONTAINED), reply=False)])
        self.refuse("incomplete", relay(question="q", number="6", quote="6, yes"),
                    [page(question(), answer("6, yes"), reply=False)])

    def test_a_page_of_another_thread_refuses(self) -> None:
        # Each page must be a read of the source thread that the relay names (#693).
        self.refuse("incomplete", relay(), [page(answer(SELF_CONTAINED), thread="thread-other")])

    def test_pages_without_the_cited_items_refuse(self) -> None:
        # The pages must hold the user's message, and the question when the relay names one (#693).
        self.refuse("incomplete", relay(item="missing"), [page(answer(SELF_CONTAINED))])
        self.refuse("incomplete", relay(question="q", number="6", quote="6, yes"), [page(answer("6, yes"))])

    def test_a_cut_off_user_message_refuses(self) -> None:
        # A message that maxCharsPerItem cut off is not the user's whole text (#693).
        self.refuse("incomplete", relay(), [page(answer(SELF_CONTAINED, truncated=True))])

    def test_a_thread_of_another_project_refuses(self) -> None:
        # Only a yes in a thread of the worker's own project counts (#693, #666).
        self.refuse("other project", relay(), [page(answer(SELF_CONTAINED), project="project-2")])

    def test_a_message_that_an_agent_sent_refuses(self) -> None:
        # An agent's claim that the user said yes never counts by itself; voice approvals reach T3 this way (#693).
        self.refuse("agent-only", relay(), [page(answer(SELF_CONTAINED, by="agent"))])
        self.refuse("agent-only", relay(), [page(answer(SELF_CONTAINED, kind="assistant_message", by="agent"))])

    def test_a_quote_that_is_not_word_for_word_refuses(self) -> None:
        # The quote is the user's exact words (#693).
        self.refuse("altered", relay(quote="close #154 and #155"), [page(answer(SELF_CONTAINED))])
        self.refuse("altered", relay(quote='""'), [page(answer(SELF_CONTAINED))])

    def test_a_question_that_is_not_directly_before_the_answer_refuses(self) -> None:
        # A numbered answer counts only for the message directly before it (#693).
        between = message(11, "a", "One more point.", kind="assistant_message", by="agent")
        self.refuse("not directly after", relay(question="q", number="6", quote="6, yes"),
                    [page(question(), between, answer("6, yes", position=12))])

    def test_a_yes_without_one_exact_target_refuses(self) -> None:
        # The words must name the action and exactly one target, with no negation, condition, or question (#693).
        cases = (("Yes, close it as not planned.", "close it as not planned"),
                 ("Close #154 and #155 as not planned.", "Close #154"),
                 ("Please do not close #154 yet.", "close #154"),
                 ("close #154?", "close #154"),
                 ("Close #154 only if CI passes.", "Close #154"),
                 ("Yes, label #154 as a bug.", "label #154"))
        for text, quote in cases:
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(quote=quote), [page(answer(text))])

    def test_a_sentence_without_a_yes_word_or_an_imperative_refuses(self) -> None:
        # A sentence that only names the action, as in a report of what the worker wants, is no yes (#693).
        for text in ("The worker wants to close #154 as not planned.",
                     "The worker wants to close #154 as not planned, which I reject."):
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(), [page(answer(text))])

    def test_a_word_against_the_action_refuses(self) -> None:
        # A rejection, a refusal, or a word against the action is a doubt mark (#693).
        for word in ("reject", "rejected", "refuse", "refused", "decline", "declined", "against"):
            with self.subTest(word=word):
                self.refuse("ambiguous", relay(), [page(answer(f"Yes, close #154 as not planned ({word})."))])

    def test_a_reference_to_another_repository_refuses(self) -> None:
        # #154 of another repository is not #154 of this one (#693).
        for text in ("Yes, close https://github.com/someone/other-repo/issues/154 as not planned.",
                     "Yes, close #154 as not planned, as in someone/other-repo#154."):
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(quote="close"), [page(answer(text))])
        # Without the owner/name of this repository, each URL is of another repository.
        url = "https://github.com/me/this-repo/issues/154"
        self.refuse("ambiguous", relay(quote=f"close {url}"), [page(answer(f"Yes, close {url} as not planned."))],
                    repo=None)

    def test_a_doubt_in_another_sentence_without_a_target_refuses(self) -> None:
        # A sentence that names the target, or no target, speaks of it, so its doubt counts (#693).
        self.refuse("ambiguous", relay(), [page(answer("Yes, close #154 as not planned. Actually no, wait."))])
        self.refuse("ambiguous", relay(), [page(answer("Yes, close #154 as not planned. Hold #154 until Monday."))])
        # A sentence that names the target and another number speaks of the target too.
        self.refuse("ambiguous", relay(),
                    [page(answer("Yes, close #154 as not planned. Do not close #154 before #160 merges."))])
        self.refuse("ambiguous", relay(question="q", number="6", quote="6, yes"),
                    [page(question(), answer("6, yes\n5: yes, but do not close #154 before #160 merges"))])
        self.accept(relay(), [page(answer("Yes, close #154 as not planned. Do not close #155 yet."))])

    def test_a_follow_up_issue_needs_words_that_name_an_issue(self) -> None:
        # A file word needs a word that names an issue: "keep #154 open" asks for no new issue (#693).
        self.refuse("ambiguous", relay(action="file", target="new", question="q", number="1", quote="1, yes"),
                    [page(question("1. Keep #154 open?\n   Recommended: keep #154 open\n"), answer("1, yes"))], None)
        self.accept(relay(action="file", target="new", quote="create an issue for the flaky test"),
                    [page(answer("OK, create an issue for the flaky test."))], None)
        # "open" is no file word, so "keep issue #154 open" files nothing (#693).
        self.refuse("ambiguous", relay(action="file", target="new", quote="keep issue #154 open"),
                    [page(answer("Yes, keep issue #154 open."))], None)

    def test_a_numbered_answer_that_names_no_exact_item_refuses(self) -> None:
        # A numbered answer needs the item number with a yes, a "go with recommended" reply, or one entry (#693).
        cases = (("7, yes", "number 7 only"), ("yes", "two entries and no number"), ("6, no", "a no"),
                 ("6, yes, but wait for CI", "a condition"), ("6", "no yes word"))
        for text, why in cases:
            with self.subTest(why=why):
                self.refuse("ambiguous", relay(question="q", number="6", quote=text),
                            [page(question(), answer(text))])
        no_recommended = "5. Label #150?\n6. Close #154 as not planned?\n"
        self.refuse("ambiguous", relay(question="q", number="6", quote="go with recommended"),
                    [page(question(no_recommended), answer("go with recommended"))])

    def test_a_mention_of_the_recommended_options_is_no_yes(self) -> None:
        # Only a phrase that takes the recommended options takes them; "go" in another phrase is no yes (#693).
        text = "Let's go over the recommended options tomorrow."
        for ask in (QUESTION, "1. Close #154 as not planned?\n   Recommended: close #154 as not planned\n"):
            with self.subTest(ask=ask):
                self.refuse("ambiguous", relay(question="q", number="6" if ask == QUESTION else "1", quote=text),
                            [page(question(ask), answer(text))])

    def test_a_numbered_entry_without_a_recommended_line_is_checked_for_doubt(self) -> None:
        # Without a Recommended line, the yes covers the whole entry, so a negation, a condition, or a second
        # option in it refuses (#693).
        merge = relay(action="merge", target="#690", head=HEAD, question="q", number="1", quote="1, yes")
        self.refuse("ambiguous", merge,
                    [page(question(f"1. Do not merge #690 at {HEAD} until the review ends.\n"), answer("1, yes"))],
                    facts(pr=True, head=HEAD))
        self.refuse("ambiguous", relay(question="q", number="1", quote="1, yes"),
                    [page(question("1. Close #154 as not planned, or keep it open?\n"), answer("1, yes"))])

    def test_a_merge_whose_words_name_no_head_refuses(self) -> None:
        # The head SHA must be in the approved words (#693).
        self.refuse("ambiguous", relay(action="merge", target="#690", head=HEAD, question="q", number="1",
                                       quote="1, yes"),
                    [page(question("1. Merge #690?\n   Recommended: merge #690\n"), answer("1, yes"))],
                    facts(pr=True, head=HEAD))

    def test_a_later_message_that_names_the_target_withdraws_the_yes(self) -> None:
        # A later user_message that names the target or the item number withdraws the yes, also one that an agent
        # sent (#693).
        later = (message(12, "l", "Actually, keep #154 open."),
                 message(12, "l", "Lead note: #154 got a new comment.", by="agent"))
        for item in later:
            with self.subTest(by=item["createdBy"]):
                self.refuse("withdrawn", relay(), [page(answer(SELF_CONTAINED), item)])
        self.refuse("withdrawn", relay(question="q", number="6", quote="6, yes"),
                    [page(question(), answer("6, yes"), message(12, "l", "On 6: hold on."))])

    def test_a_later_message_on_a_follow_up_issue_withdraws_a_file_relay(self) -> None:
        # A follow-up issue has no number, so a later message that speaks of filing an issue withdraws it (#693).
        file_relay = relay(action="file", target="new", quote="file a follow-up issue for the flaky test")
        yes = answer("Yes, file a follow-up issue for the flaky test.")
        for text in ("Actually, do not file that issue.", "Hold the follow-up, I will create it."):
            with self.subTest(text=text):
                self.refuse("withdrawn", file_relay, [page(yes, message(12, "l", text))], None)
        self.accept(file_relay, [page(yes, message(12, "l", "Thanks, merge #690 when it is green."))], None)

    def test_a_later_message_on_other_work_keeps_the_yes(self) -> None:
        # Only a reference to the target or the item number withdraws it (#693).
        self.accept(relay(question="q", number="6", quote="6, yes"),
                    [page(question(), answer("6, yes"), message(12, "l", "Also look at #200, 7."))])

    def test_a_change_of_the_target_after_the_yes_refuses(self) -> None:
        # A close, a comment by another account, a moved head, or a state that does not fit makes the yes stale
        # (#693).
        pages = [page(answer(SELF_CONTAINED))]
        self.refuse("stale", relay(), pages, facts(events=[("closed", AFTER, "other"), ("reopened", AFTER, "other")]))
        self.refuse("stale", relay(), pages, facts(events=[("commented", AFTER, "other")]))
        self.refuse("stale", relay(), pages, facts(state="closed"))
        merge = relay(action="merge", target="#690", head=HEAD, question="q", number="1", quote="1, yes")
        merge_pages = [page(question(MERGE_QUESTION), answer("1, yes"))]
        self.refuse("stale", merge, merge_pages, facts(pr=True, head=OTHER_HEAD))
        self.refuse("stale", merge, merge_pages, facts(pr=True, head=HEAD,
                                                       events=[("head_ref_force_pushed", AFTER, "me")]))

    def test_an_event_in_the_second_of_the_yes_counts_as_after_it(self) -> None:
        # GitHub times have whole seconds, so the check fails closed in the second of the yes (#693).
        self.refuse("stale", relay(), [page(answer(SELF_CONTAINED))],
                    facts(events=[("commented", "2026-12-01T02:41:10Z", "other")]))


STAND_IN_GH = '''
import json, os, sys

args = sys.argv[1:]
with open(os.environ["STAND_IN_GH_DATA"], encoding="utf-8") as file:
    data = json.load(file)
with open(os.environ["STAND_IN_GH_DATA"] + ".log", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
if data.get("fail") or args[:1] not in (["api"], ["repo"]):
    print("gh: HTTP 404: Not Found", file=sys.stderr)
    sys.exit(1)
if args[:2] == ["repo", "view"]:
    print(data["repo"])
elif args[1:2] == ["user"]:
    print(data["login"])
else:
    path = next(arg for arg in args if arg.startswith("repos/"))
    if path.endswith("/timeline"):
        print(data["timeline"], end="")
    elif "/pulls/" in path:
        print(json.dumps(data["pull"]))
    else:
        print(json.dumps(data["issue"]))
'''


class CommandLineTests(unittest.TestCase):
    """The script reads the target with gh and prints one line (#693)."""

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
        self.data = {"issue": {"number": 154, "state": "open"}, "login": "me", "repo": REPO,
                     "timeline": f"labeled\t{BEFORE}\tother\ncommented\t{BEFORE}\tother\n"}
        (self.tmp / "relay.txt").write_text(relay(), encoding="utf-8")
        (self.tmp / "page1.json").write_text(json.dumps(page(answer(SELF_CONTAINED))), encoding="utf-8")

    def run_script(self, *extra: str) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(self.data), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt"), "--project",
                               PROJECT, *extra, str(self.tmp / "page1.json")],
                              capture_output=True, text=True, env=self.env, cwd=self.tmp, check=False)

    def test_a_valid_relay_exits_0_with_accept(self) -> None:
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("ACCEPT: close #154 (the yes covers: "), result.stdout)
        calls = [json.loads(line) for line in (self.tmp / "gh.json.log").read_text(encoding="utf-8").splitlines()]
        self.assertIn(["api", "repos/{owner}/{repo}/issues/154"], calls)
        self.assertIn(["api", "user", "--jq", ".login"], calls)
        self.assertIn(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], calls)

    def test_a_url_counts_only_for_the_repository_that_gh_reads(self) -> None:
        # The script passes the owner/name of the current repository to the check (#693).
        url = "https://github.com/me/this-repo/issues/154"
        (self.tmp / "relay.txt").write_text(relay(quote=f"close {url} as not planned"), encoding="utf-8")
        (self.tmp / "page1.json").write_text(json.dumps(page(answer(f"Yes, close {url} as not planned."))),
                                             encoding="utf-8")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data["repo"] = "someone/other-repo"
        self.assertTrue(self.run_script().stdout.startswith("REFUSE (ambiguous): "))

    def test_a_close_after_the_yes_exits_1_with_refuse(self) -> None:
        self.data["timeline"] += f"closed\t{AFTER}\tother\n"
        self.data["issue"]["state"] = "closed"
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (stale): "), result.stdout)

    def test_a_merge_reads_the_pr_head(self) -> None:
        self.data["issue"] = {"number": 690, "state": "open", "pull_request": {}}
        self.data["pull"] = {"head": {"sha": HEAD}, "merged": False}
        (self.tmp / "relay.txt").write_text(relay(action="merge", target="#690", head=HEAD, question="q",
                                                  number="1", quote="1, yes"), encoding="utf-8")
        (self.tmp / "page1.json").write_text(json.dumps(page(question(MERGE_QUESTION), answer("1, yes"))),
                                             encoding="utf-8")
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data["pull"]["head"]["sha"] = OTHER_HEAD
        self.assertTrue(self.run_script().stdout.startswith("REFUSE (stale): "))

    def test_a_gh_failure_refuses(self) -> None:
        # The check fails closed (#693).
        self.data["fail"] = True
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (target unread): "), result.stdout)

    def test_direct_only_refuses_without_gh(self) -> None:
        result = self.run_script("--direct-only")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (direct-only): "), result.stdout)
        self.assertFalse((self.tmp / "gh.json.log").exists())

    def test_a_usage_error_exits_2(self) -> None:
        result = subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt")],
                                capture_output=True, text=True, env=self.env, check=False)
        self.assertEqual(result.returncode, 2)
        (self.tmp / "page1.json").write_text("not json", encoding="utf-8")
        self.assertEqual(self.run_script().returncode, 2)

    def test_help_gives_the_worker_procedure(self) -> None:
        # The brief names only the script; its --help says how (#693).
        result = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = " ".join(result.stdout.split())
        for line in ("maxCharsPerItem 20000", "afterPosition = nextPosition until hasMore is false",
                     "projectId of t3_thread_list", "On ACCEPT, do only that action now.", "--direct-only",
                     "Use a relay for one action once.", "by the absolute path that your brief gives",
                     "Approval relay", "head: <full head SHA>; for any PR target", "quote: <the user's exact words>",
                     # The reasons name each refusal, also a gh failure, in the order of the checks (#693).
                     "direct-only, outside scope, target unread, malformed, no head, incomplete, other project, "
                     "agent-only, altered, not directly after, ambiguous, withdrawn, stale."):
            with self.subTest(line=line):
                self.assertIn(line, text)
        # A worker runs the shipped copy, not a copy of its own checkout.
        self.assertNotIn("python3 approval_relay.py", text)


if __name__ == "__main__":
    unittest.main()
