"""Checks of approval_relay.py, which a t3-project-lead worker runs on an approval relay (#693).

`check` is the test seam: it takes the relay text, the one page of the source thread, the project id, the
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
# The text of each decision is its Recommended text, so a plain "6, yes" answers it (#693).
QUESTION = """Two decisions wait on you.
5. Label #150 bug.
   Recommended: label #150 bug
6. **Close #154** as not planned.
   ➡️ **Recommended:** close #154 as not planned
"""
# The same decisions as questions with other text: only a recommended reply takes the Recommended line (#693).
QUESTION_ASKS = """Two decisions wait on you.
5. Label #150 as a bug, or leave it?
   Recommended: label #150 bug
6. **Close #154** as not planned, or keep it open?
   ➡️ **Recommended:** close #154 as not planned
"""
ONE_DECISION = "1. Close #154 as not planned.\n   Recommended: close #154 as not planned\n"
SELF_CONTAINED = "Yes, close #154 as not planned."
MERGE = f"merge #690 at {HEAD}"
# Texts of a decision with the Recommended line "close #154 as not planned" that a word-list check of the decision
# text took as a close in review (#693).
OTHER_DECISION_TEXTS = (
    "1. I'd keep #154 open rather than close it.",
    "1. We shouldn't close #154 yet.",
    "1. Keep #154 open; we can close it later.",
    "1. Keep #154 open, or close it.",
    "1. Close #154 after the release.",
    "1. Close #154 if the reporter stays silent.",
    "1. Close #154's duplicate, keep #154 itself open.",
)
# Phrases that the word-list check of the first version accepted in review, without a question.
SELF_CONTAINED_PHRASES = (
    "Yes, close #154 as not planned if CI passes.",
    "OK, I wouldn't close #154 as not planned.",
    "Yes, close #154 as not planned. Nevermind.",
    "OK, we had not planned to close #154.",
    "Closing #154 would be premature.",
    "Closes #154",
    "Yes, close the duplicate of #154.",
    "> Yes, close #154 as not planned.\nI disagree with this.",
    "Yes, close #154 as not planned. Sorry, I meant #155.",
)
# Phrases that it accepted as an answer to decision 5 or 6 of QUESTION.
NUMBERED_PHRASES = (
    "Yes to 5, 6 later",
    "5: yes. Back at 6 pm.",
    "6: yes, close #155 rather",
    "go with recommended, skip 6",
    "I wouldn't go with recommended.",
    "Last time I said go with recommended; this time ask me first.",
)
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


def numbered(**changes: str | None) -> str:
    """Return a relay of a numbered answer to decision 6 of QUESTION, with the changes."""
    return relay(**{"question": "q", "number": "6", "quote": "6, yes", **changes})


def waiting_list(*items: dict) -> str:
    """Return the waiting list that t3_project_lead.py prints for the items, as a lead copies it (#693)."""
    # The lead script imports planning_folder.py, its sibling (#599).
    if str(SCRIPT.parent) not in sys.path:
        sys.path.insert(0, str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("lead_for_relay_test", SCRIPT.with_name("t3_project_lead.py"))
    lead = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lead)
    item = {"task": None, "decisions": None, "link": None, "answer_in": False, "recommend": None}
    return "\n".join(lead.waiting_lines({"items": [{**item, **changes} for changes in items]}))


def facts(state: str = "open", pr: bool = False, head: str | None = None, events=(), login: str = "me") -> dict:
    """Return the facts of an open issue whose timeline changed only before the yes, with the changes."""
    return {"state": state, "pr": pr, "head": head, "login": login,
            "events": [("labeled", BEFORE, "other"), ("commented", BEFORE, "other"), *events]}


def pr_facts(head: str = HEAD, **changes) -> dict:
    """Return the facts of open PR #690 at the head, with the changes."""
    return facts(pr=True, head=head, **changes)


class CheckTests(unittest.TestCase):
    def accept(self, text: str, source: dict, target=UNSET, direct_only: bool = False,
               repo: str | None = REPO) -> str:
        line = RELAY.check(text, source, PROJECT, facts() if target is UNSET else target, direct_only, repo)
        self.assertTrue(line.startswith("ACCEPT: "), line)
        return line

    def refuse(self, reason: str, text: str, source, target=UNSET, direct_only: bool = False,
               repo: str | None = REPO) -> str:
        with self.assertRaises(RELAY.Refusal) as caught:
            RELAY.check(text, source, PROJECT, facts() if target is UNSET else target, direct_only, repo)
        self.assertEqual(caught.exception.reason, reason, str(caught.exception))
        self.assertTrue(str(caught.exception).startswith(f"REFUSE ({reason}): "))
        self.assertTrue(str(caught.exception).endswith("Ask the user in this thread for a direct yes."))
        return str(caught.exception)

    # Accepted relays.

    def test_a_self_contained_close_accepts(self) -> None:
        # The whole message is a close of the target, with an optional yes word and close reason (#693).
        line = self.accept(relay(), page(answer(SELF_CONTAINED)))
        self.assertEqual(line, 'ACCEPT: close #154 (the yes covers: "Yes, close #154 as not planned."). '
                               "Do only this action now.")
        # Case, extra spaces, and a final . or ! do not count.
        for text in ("close #154 as not planned", "OK. Please close #154", "  Close   #154 as COMPLETED!  "):
            with self.subTest(text=text):
                self.accept(relay(quote=text.strip()), page(answer(text)))

    def test_unicode_spaces_markup_and_a_final_url_slash_accept(self) -> None:
        # A no-break or thin space, a zero-width character, Markdown emphasis or code, and a final / of a URL
        # change no word of the yes (#693).
        for text in ("Yes,\u00a0close #154 as not planned.", "close\u2009#154\u200b as not planned",
                     "**close #154** as not planned", "`close #154`",
                     "close https://github.com/me/this-repo/issues/154/"):
            with self.subTest(text=text):
                self.accept(relay(quote=text.strip()), page(answer(text)))
        self.accept(numbered(quote="**6**: yes"), page(question(), answer("**6**: yes")))

    def test_a_self_contained_reopen_of_a_closed_issue_accepts(self) -> None:
        # "reopen #<n>" is the exact form of a reopen, and a reopen needs a closed issue (#693).
        self.accept(relay(action="reopen", quote="reopen #154"), page(answer("reopen #154")), facts(state="closed"))

    def test_a_self_contained_merge_at_the_head_accepts_and_prints_the_merge_command(self) -> None:
        # The user's words name the head, and the worker merges with it as the match head (#693).
        line = self.accept(relay(action="merge", target="#690", head=HEAD, quote=MERGE), page(answer(MERGE)),
                           pr_facts())
        self.assertTrue(line.endswith(f"gh pr merge 690 --squash --match-head-commit {HEAD}"), line)

    def test_a_self_contained_pr_close_at_the_head_accepts(self) -> None:
        # A PR close names the head that the user saw, as a merge does (#693).
        text = f"close #690 at {HEAD}"
        self.accept(relay(target="#690", head=HEAD, quote=text), page(answer(text)), pr_facts())

    def test_a_numbered_yes_accepts_the_recommended_line(self) -> None:
        # "<N> yes" answers decision N of the question directly before it and takes its Recommended line (#693).
        for text in ("6, yes", "6: yes", "Q6 yes"):
            with self.subTest(text=text):
                line = self.accept(numbered(quote=text), page(question(), answer(text)))
                self.assertIn('(the yes covers: "close #154 as not planned")', line)

    def test_an_answer_with_an_exact_part_for_each_decision_accepts(self) -> None:
        # Each part starts with a decision of the question and is a yes, a no, or a recommended reply (#693).
        for text in ("5. no\n6. yes", "6 yes; 5: go with recommended", "6 yes, 5 skip", "5 later\n6 recommended"):
            with self.subTest(text=text):
                self.accept(numbered(quote=text.splitlines()[0]), page(question(), answer(text)))

    def test_a_go_with_recommended_reply_accepts_each_recommended_line(self) -> None:
        # A blanket "go with recommended" takes the Recommended line of each decision (#693, #690).
        source = page(question(), answer("yes, go with recommended"))
        self.accept(numbered(quote="yes, go with recommended"), source)
        line = self.accept(numbered(action="label", target="#150", number="5", quote="yes, go with recommended"),
                           source)
        self.assertIn('"label #150 bug"', line)
        for text in ("Yes, go with the recommended options.", "OK, approve all recommended.",
                     "Take the recommended ones", "yes, all recommended"):
            with self.subTest(text=text):
                self.accept(numbered(quote=text), page(question(), answer(text)))

    def test_a_recommended_reply_answers_a_decision_that_asks(self) -> None:
        # A decision may ask "or keep it open?": a reply that names the recommended option takes it (#693).
        for text in ("6: go with recommended", "6 recommended", "yes, go with recommended", "5 no\n6 recommended"):
            with self.subTest(text=text):
                self.accept(numbered(quote=text.splitlines()[0]), page(question(QUESTION_ASKS), answer(text)))

    def test_a_plain_yes_to_a_question_with_one_decision_accepts(self) -> None:
        # With one decision, one Recommended line, and no other numbered line, a plain yes names it (#693).
        self.accept(numbered(number="1", quote="ok"), page(question(ONE_DECISION), answer("ok")))

    def test_a_label_decision_accepts(self) -> None:
        # A label needs the Recommended line "label #<n> <label>[, <label>]" (#693).
        line = self.accept(numbered(action="label", target="#150", number="5", quote="5: yes"),
                           page(question(), answer("5: yes")))
        self.assertIn('(the yes covers: "label #150 bug")', line)
        ask = "1. Label #150 bug, needs-triage.\n   Recommended: label #150 bug, needs-triage\n"
        self.accept(numbered(action="label", target="#150", number="1", quote="1 yes"),
                    page(question(ask), answer("1 yes")))

    def test_a_comment_decision_accepts_without_a_check_of_its_body(self) -> None:
        # The worker writes the comment, so the check does not read its body (#693).
        ask = ("1. Comment on #154: not reproducible on master.\n"
               "   Recommended: comment on #154: not reproducible on master\n")
        self.accept(numbered(action="comment", number="1", quote="1 yes"), page(question(ask), answer("1 yes")))

    def test_a_follow_up_issue_decision_accepts_without_target_facts(self) -> None:
        # Target new has no GitHub state to read; the worker writes the issue, so its subject is not checked (#693).
        for line in ("file a follow-up issue for the flaky test", "create a new issue: flaky test", "file issue"):
            with self.subTest(line=line):
                ask = f"1. {line}.\n   Recommended: {line}\n"
                self.accept(numbered(action="file", target="new", number="1", quote="1, yes"),
                            page(question(ask), answer("1, yes")), None)

    def test_a_numbered_merge_at_the_head_accepts(self) -> None:
        # The Recommended line of a PR decision names the head (#693).
        ask = f"1. Merge #690 at {HEAD}.\n   Recommended: merge #690 at {HEAD}\n"
        line = self.accept(numbered(action="merge", target="#690", head=HEAD, number="1", quote="1 yes"),
                           page(question(ask), answer("1 yes")), pr_facts())
        self.assertTrue(line.endswith(f"--match-head-commit {HEAD}"), line)

    def test_a_url_of_this_repository_names_the_target(self) -> None:
        # The owner/name that gh reads tells this repository from another one, in any case (#693).
        for url in ("https://github.com/me/this-repo/issues/154", "https://github.com/Me/This-Repo/pull/154"):
            with self.subTest(url=url):
                text = f"Yes, close {url} as not planned."
                self.accept(relay(quote=text), page(answer(text)))

    def test_a_numbered_decision_in_a_markdown_heading_accepts(self) -> None:
        # A report may write each numbered decision as a Markdown heading (#693).
        headings = ("### 5. Label #150 as a bug\nRecommended: label #150 bug\n"
                    "### 6. Close #154 as not planned\nRecommended: `close #154` as not planned\n")
        line = self.accept(numbered(), page(question(headings), answer("6, yes")))
        self.assertIn("(the yes covers: ", line)

    def test_a_yes_to_the_waiting_list_of_the_lead_accepts(self) -> None:
        # The lead ends its message with the waiting list of t3_project_lead.py, and a wait --recommend item
        # prints its own Recommended line, so a yes to that list can pass as an approval relay (#693).
        waiting = waiting_list({"number": 1, "text": "Merge the docs PR"},
                               {"number": 2, "text": "Close #154 as not planned",
                                "recommend": "close #154 as not planned"})
        line = self.accept(numbered(number="2", quote="2, yes"), page(question(waiting), answer("2, yes")))
        self.assertIn('(the yes covers: "close #154 as not planned.")', line)

    def test_a_comment_by_the_gh_login_after_the_yes_still_accepts(self) -> None:
        # The account that gh uses is the user's own (#693).
        self.accept(relay(), page(answer(SELF_CONTAINED)), facts(events=[("commented", AFTER, "me")]))

    def test_a_later_assistant_message_keeps_the_yes(self) -> None:
        # The reply of the thread's agent is no user message, so it withdraws nothing (#693).
        later = message(12, "a", "Closing #154 now. Actually no.", kind="assistant_message", by="agent")
        self.accept(relay(), page(answer(SELF_CONTAINED), later))

    # Refused relays, in the order of the checks.

    def test_a_step_marked_direct_only_asks_the_user_even_when_all_else_holds(self) -> None:
        # A protected step, or one that the brief marks direct-only, takes no relay (#693).
        self.accept(relay(), page(answer(SELF_CONTAINED)))
        self.refuse("direct-only", relay(), page(answer(SELF_CONTAINED)), direct_only=True)

    def test_an_action_outside_the_relay_classes_refuses(self) -> None:
        # Only the issue actions, and a close or merge of a PR, take a relay (#693).
        self.refuse("outside scope", relay(action="delete"), page(answer(SELF_CONTAINED)))
        for action in ("label", "comment", "reopen"):
            with self.subTest(action=action):
                self.refuse("outside scope", relay(action=action, target="#690", head=HEAD),
                            page(answer(SELF_CONTAINED)), pr_facts(state="closed" if action == "reopen" else "open"))
        self.refuse("outside scope", relay(action="merge", head=HEAD), page(answer(SELF_CONTAINED)))

    def test_unread_target_facts_refuse(self) -> None:
        # The check fails closed when gh could not read the target (#693).
        self.refuse("target unread", relay(), page(answer(SELF_CONTAINED)), None)

    def test_a_malformed_relay_refuses(self) -> None:
        # A relay with a missing or invalid field names no exact action (#693).
        source = page(answer(SELF_CONTAINED))
        for text in (relay(item=None), relay(number="6"), relay(question="q"), relay(head="abc1234"),
                     relay(target="new"), relay(action="file"), relay(head=HEAD),
                     relay().replace("Approval relay", "Relay"), relay() + "note: x\n"):
            with self.subTest(text=text):
                self.refuse("malformed", text, source)

    def test_a_pr_relay_without_a_head_refuses(self) -> None:
        # A relay on a PR is bound to the head that the user saw, for a close and a merge (#693).
        for action, text in (("merge", MERGE), ("close", f"close #690 at {HEAD}")):
            with self.subTest(action=action):
                self.refuse("no head", relay(action=action, target="#690", quote=text), page(answer(text)),
                            pr_facts())

    def test_two_pages_refuse(self) -> None:
        # The check reads one page: across pages, the positions cannot show a gap (#693).
        self.refuse("incomplete", relay(), [page(answer(SELF_CONTAINED)), page(answer(SELF_CONTAINED))])

    def test_a_page_that_does_not_reach_the_end_refuses(self) -> None:
        # With hasMore true, a later message could withdraw the yes (#693).
        self.refuse("incomplete", relay(), page(answer(SELF_CONTAINED), more=True))

    def test_a_page_without_an_item_after_the_users_message_refuses(self) -> None:
        # A read with itemId returns that item alone, so it can hide a later message (#693).
        self.refuse("incomplete", relay(), page(answer(SELF_CONTAINED), reply=False))
        self.refuse("incomplete", numbered(), page(question(), answer("6, yes"), reply=False))

    def test_a_page_without_the_start_item_refuses(self) -> None:
        # The read starts at the question, or at the user's message without a question (#693).
        self.refuse("incomplete", relay(item="missing"), page(answer(SELF_CONTAINED)))
        self.refuse("incomplete", numbered(), page(answer("6, yes")))
        # A later read, such as one from position 40 to the end, leaves a gap.
        self.refuse("incomplete", numbered(), page(message(40, "a", "Done.", kind="assistant_message", by="agent")))

    def test_a_page_of_another_thread_refuses(self) -> None:
        # The page must be a read of the source thread that the relay names (#693).
        self.refuse("incomplete", relay(), page(answer(SELF_CONTAINED), thread="thread-other"))

    def test_a_cut_off_user_message_refuses(self) -> None:
        # A message that maxCharsPerItem cut off is not the user's whole text (#693).
        self.refuse("incomplete", relay(), page(answer(SELF_CONTAINED, truncated=True)))

    def test_a_thread_of_another_project_refuses(self) -> None:
        # Only a yes in a thread of the worker's own project counts (#693, #666).
        self.refuse("other project", relay(), page(answer(SELF_CONTAINED), project="project-2"))

    def test_a_message_that_an_agent_sent_refuses(self) -> None:
        # An agent's claim that the user said yes never counts by itself; voice approvals reach T3 this way (#693).
        self.refuse("agent-only", relay(), page(answer(SELF_CONTAINED, by="agent")))
        self.refuse("agent-only", relay(), page(answer(SELF_CONTAINED, kind="assistant_message", by="agent")))

    def test_a_quote_that_is_not_word_for_word_refuses(self) -> None:
        # The quote is the user's exact words (#693).
        self.refuse("altered", relay(quote="close #154 and #155"), page(answer(SELF_CONTAINED)))
        self.refuse("altered", relay(quote='""'), page(answer(SELF_CONTAINED)))

    def test_a_question_that_is_not_directly_before_the_answer_refuses(self) -> None:
        # A numbered answer counts only for the assistant message directly before it (#693).
        between = message(11, "a", "One more point.", kind="assistant_message", by="agent")
        self.refuse("not directly after", numbered(), page(question(), between, answer("6, yes", position=12)))
        user_question = message(10, "q", QUESTION)
        self.refuse("not directly after", numbered(), page(user_question, answer("6, yes")))

    def test_phrases_that_are_not_an_exact_form_refuse(self) -> None:
        # The word-list check of the first version accepted each of these in review; only exact forms accept (#693).
        for text in SELF_CONTAINED_PHRASES:
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(quote=text.splitlines()[0]), page(answer(text)))
        for text in NUMBERED_PHRASES:
            for number, action, target in (("5", "label", "#150"), ("6", "close", "#154")):
                with self.subTest(text=text, decision=number):
                    self.refuse("ambiguous", numbered(action=action, target=target, number=number, quote=text),
                                page(question(), answer(text)))

    def test_an_answer_with_a_part_that_is_not_exact_refuses(self) -> None:
        # Every part must start with a decision of the question and be a yes, a no, or a recommended reply, so a
        # later part cannot take the yes back (#693).
        for text in ("6: yes\n6: no", "6: yes\n5: same as 6", "6. yes\n5. no, all later",
                     "6 yes\n5 no, and don't close #154 either", "6 yes\n7 wait, I take that back", "6 yes\n7 no",
                     "6 yes, 5 no. On second thought, hold both.", "6: no"):
            with self.subTest(text=text):
                self.refuse("ambiguous", numbered(quote=text.splitlines()[0]), page(question(), answer(text)))

    def test_a_plain_yes_to_a_question_whose_text_is_its_recommended_line_accepts(self) -> None:
        # The title asks the Recommended text as a question, so a plain yes approves that text (#693).
        ask = "6. Close #154 as not planned?\n   Recommended: close #154 as not planned\n"
        self.accept(numbered(), page(question(ask), answer("6, yes")))

    def test_a_plain_yes_to_a_decision_whose_text_is_not_its_recommended_line_refuses(self) -> None:
        # A plain yes may answer the other text of the decision, which the check does not read (#693).
        for title in OTHER_DECISION_TEXTS:
            for text in ("yes", "1 yes"):
                with self.subTest(title=title, text=text):
                    ask = f"{title}\n   Recommended: close #154 as not planned\n"
                    detail = self.refuse("ambiguous", numbered(number="1", quote=text),
                                         page(question(ask), answer(text)))
                    self.assertIn('"1: recommended" or "go with recommended"', detail)
        for text in ("6, yes", "6: ok", "5 no\n6 yes"):
            with self.subTest(text=text):
                self.refuse("ambiguous", numbered(quote=text.splitlines()[0]),
                            page(question(QUESTION_ASKS), answer(text)))
        # A third line of context is text that the check does not read either.
        for ask in ("1. Close #154 as not planned.\n   Recommended: close #154 as not planned\n   It has no reply.\n",
                    "1. Close #154 as not planned.\n   It has no reply.\n   Recommended: close #154 as not planned\n"):
            with self.subTest(ask=ask):
                self.refuse("ambiguous", numbered(number="1", quote="yes"), page(question(ask), answer("yes")))

    def test_a_recommended_reply_approves_the_recommended_line_without_its_other_text(self) -> None:
        # An explicit recommended reply approves the exact Recommended line as written, which names the action and
        # the target; the other text of the decision is not read (#693).
        for title in OTHER_DECISION_TEXTS:
            for text in ("1: recommended", "yes, go with recommended"):
                with self.subTest(title=title, text=text):
                    ask = f"{title}\n   Recommended: close #154 as not planned\n"
                    line = self.accept(numbered(number="1", quote=text), page(question(ask), answer(text)))
                    self.assertIn('(the yes covers: "close #154 as not planned")', line)
        ask = "1. File a follow-up for the flaky test?\n   Recommended: file a follow-up issue for the flaky test\n"
        self.accept(numbered(action="file", target="new", number="1", quote="1: recommended"),
                    page(question(ask), answer("1: recommended")), None)

    def test_a_plain_yes_needs_one_decision_one_recommended_line_and_no_other_numbered_line(self) -> None:
        # A line that the decision pattern misses, such as "(2) ...", is a second decision (#693).
        cases = (f"{ONE_DECISION}(2) Should I reopen #150?\n", f"{ONE_DECISION}\n(2) Reopen #150.\n",
                 f"{ONE_DECISION}\nRecommended: reopen #150\n", f"{ONE_DECISION}2. Reopen #150.\n")
        for ask in cases:
            with self.subTest(ask=ask):
                self.refuse("ambiguous", numbered(number="1", quote="yes"), page(question(ask), answer("yes")))

    def test_a_recommended_line_after_a_blank_line_belongs_to_no_decision(self) -> None:
        # In the lead's waiting list, the Recommended line of a "Type in that thread" item does not belong to the
        # numbered decision before the blank line (#693).
        waiting = waiting_list({"number": 2, "text": "Approve the design of task-b"},
                               {"number": 3, "text": "Allow the close of #154 as not planned", "answer_in": True,
                                "link": "t3-thread://v2/env-1/thread-b", "recommend": "close #154 as not planned"})
        self.assertIn("\n\n", waiting)
        for text in ("2 yes", "yes, go with recommended"):
            with self.subTest(text=text):
                self.refuse("ambiguous", numbered(number="2", quote=text), page(question(waiting), answer(text)))

    def test_a_self_contained_label_comment_or_follow_up_issue_refuses(self) -> None:
        # A label, a comment, or a follow-up issue needs a numbered question with a Recommended line (#693).
        cases = (("label", "#154", "label #154 bug", UNSET), ("comment", "#154", "comment on #154", UNSET),
                 ("file", "new", "file a follow-up issue for the flaky test", None))
        for action, target, text, target_facts in cases:
            with self.subTest(action=action):
                self.refuse("ambiguous", relay(action=action, target=target, quote=text), page(answer(text)),
                            target_facts)

    def test_a_recommended_line_that_is_not_an_exact_form_refuses(self) -> None:
        # The Recommended line must fully match an exact form: words after the target can add a condition or a
        # time (#693).
        close_lines = ("close #154 as not planned after the release", "close #154 tomorrow",
                       "close #154 if CI stays red", "close #154's duplicate", "close #154-related PR",
                       "close #154 unless CI fails", "close #154 as not planned, or keep it open",
                       "close #154 as not planned?", "close #154 as a duplicate of #155", "close #155",
                       f"close #154 at {HEAD}", "close on #154", "close or label #154")
        for line in close_lines:
            with self.subTest(line=line):
                self.refuse("ambiguous", numbered(),
                            page(question(f"6. Close #154 as not planned.\n   Recommended: {line}\n"), answer("6, yes")))
        for line in ("label #154", "label #154 bug or wontfix", "label #154 bug until Monday", "close or label #154"):
            with self.subTest(line=line):
                self.refuse("ambiguous", numbered(action="label"),
                            page(question(f"6. Label #154 as a bug.\n   Recommended: {line}\n"), answer("6, yes")))

    def test_a_decision_without_one_recommended_line_refuses(self) -> None:
        # The decision needs exactly one Recommended line; "(recommended)" after an option is none (#693).
        cases = (("6. Close #154.\n   a) Close #154\n   b) Keep open (recommended)\n", "6, go with recommended"),
                 ("6. Close #154.\n   a) Close #154\n   b) Keep open (recommended)\n", "6, yes"),
                 ("6. Close #154.\n   Recommended: close #154\n   Recommended: reopen #154\n", "6, yes"))
        for ask, text in cases:
            with self.subTest(ask=ask, text=text):
                self.refuse("ambiguous", numbered(quote=text), page(question(ask), answer(text)))

    def test_a_follow_up_line_that_files_no_new_issue_refuses(self) -> None:
        # A follow-up line files or creates an issue: "create a label for issue triage" files none (#693).
        for line in ("create a branch for the flaky test", "create a label for issue triage",
                     "file the report in the existing issue"):
            with self.subTest(line=line):
                self.refuse("ambiguous", numbered(action="file", target="new", number="1", quote="1, yes"),
                            page(question(f"1. File an issue for the flaky test.\n   Recommended: {line}\n"),
                                 answer("1, yes")), None)

    def test_a_merge_line_that_is_not_the_exact_form_at_the_head_refuses(self) -> None:
        # The line names the head of the relay and nothing after it; "replaces <HEAD>" beside another SHA is no
        # yes for HEAD (#693).
        for line in (f"merge #690 at {OTHER_HEAD} (replaces {HEAD})", f"merge #690 at {OTHER_HEAD}",
                     f"merge #690 at {HEAD} after CI passes", "merge #690"):
            with self.subTest(line=line):
                self.refuse("ambiguous", numbered(action="merge", target="#690", head=HEAD, number="1", quote="1, yes"),
                            page(question(f"1. Merge #690.\n   Recommended: {line}\n"), answer("1, yes")), pr_facts())

    def test_pr_words_without_the_head_of_the_relay_refuse(self) -> None:
        # The user's words name the head, so a push after the yes cannot pass on a head that the lead took (#693).
        cases = (("merge", "merge #690"), ("merge", f"merge #690 at {OTHER_HEAD}"), ("close", "close #690"))
        for action, text in cases:
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(action=action, target="#690", head=HEAD, quote=text),
                            page(answer(text)), pr_facts())

    def test_a_reference_to_another_repository_refuses(self) -> None:
        # #154 of another repository is not #154 of this one (#693).
        for text in ("Yes, close https://github.com/someone/other-repo/issues/154 as not planned.",
                     "close someone/other-repo#154"):
            with self.subTest(text=text):
                self.refuse("ambiguous", relay(quote=text), page(answer(text)))
        ask = "1. Close #154.\n   Recommended: close https://github.com/someone/other-repo/issues/154\n"
        self.refuse("ambiguous", numbered(number="1", quote="1, yes"), page(question(ask), answer("1, yes")))
        # Without the owner/name of this repository, each URL is of another repository.
        text = "close https://github.com/me/this-repo/issues/154"
        self.refuse("ambiguous", relay(quote=text), page(answer(text)), repo=None)

    def test_a_later_user_message_withdraws_the_yes(self) -> None:
        # Any later user message may change the yes, also one that an agent sent, as a voice message reaches T3
        # this way (#693).
        later = (message(12, "l", "Actually, don't close it."), message(12, "l", "Thanks.", by="agent"),
                 message(12, "l", "Also look at #200."))
        for item in later:
            with self.subTest(text=item["text"], by=item["createdBy"]):
                self.refuse("withdrawn", relay(), page(answer(SELF_CONTAINED), item))
        self.refuse("withdrawn", numbered(), page(question(), answer("6, yes"), message(12, "l", "Thanks.")))

    def test_a_change_of_the_target_after_the_yes_refuses(self) -> None:
        # A close, a comment by another account, a moved head, or a state that does not fit makes the yes stale
        # (#693).
        source = page(answer(SELF_CONTAINED))
        self.refuse("stale", relay(), source, facts(events=[("closed", AFTER, "other"), ("reopened", AFTER, "other")]))
        self.refuse("stale", relay(), source, facts(events=[("commented", AFTER, "other")]))
        self.refuse("stale", relay(), source, facts(state="closed"))
        merge = relay(action="merge", target="#690", head=HEAD, quote=MERGE)
        self.refuse("stale", merge, page(answer(MERGE)), pr_facts(head=OTHER_HEAD))
        self.refuse("stale", merge, page(answer(MERGE)), pr_facts(events=[("head_ref_force_pushed", AFTER, "me")]))

    def test_an_event_in_the_second_of_the_yes_counts_as_after_it(self) -> None:
        # GitHub times have whole seconds, so the check fails closed in the second of the yes (#693).
        self.refuse("stale", relay(), page(answer(SELF_CONTAINED)),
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
        self.write(relay(), page(answer(SELF_CONTAINED)))

    def write(self, relay_text: str, source: dict) -> None:
        (self.tmp / "relay.txt").write_text(relay_text, encoding="utf-8")
        (self.tmp / "page.json").write_text(json.dumps(source), encoding="utf-8")

    def run_script(self, *extra: str) -> subprocess.CompletedProcess[str]:
        (self.tmp / "gh.json").write_text(json.dumps(self.data), encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt"), "--project",
                               PROJECT, *extra, str(self.tmp / "page.json")],
                              capture_output=True, text=True, env=self.env, cwd=self.tmp, check=False)

    def test_a_valid_relay_exits_0_with_accept(self) -> None:
        # The script reads the repository, the target, and the gh login, and accepts (#693).
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(result.stdout.startswith("ACCEPT: close #154 (the yes covers: "), result.stdout)
        calls = [json.loads(line) for line in (self.tmp / "gh.json.log").read_text(encoding="utf-8").splitlines()]
        self.assertIn(["api", "repos/{owner}/{repo}/issues/154"], calls)
        self.assertIn(["api", "user", "--jq", ".login"], calls)
        self.assertIn(["repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"], calls)

    def test_a_url_counts_only_for_the_repository_that_gh_reads(self) -> None:
        # The script passes the owner/name of the current repository to the check (#693).
        text = "close https://github.com/me/this-repo/issues/154 as not planned"
        self.write(relay(quote=text), page(answer(text)))
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.data["repo"] = "someone/other-repo"
        self.assertTrue(self.run_script().stdout.startswith("REFUSE (ambiguous): "))

    def test_a_close_after_the_yes_exits_1_with_refuse(self) -> None:
        # A close after the yes makes it stale (#693).
        self.data["timeline"] += f"closed\t{AFTER}\tother\n"
        self.data["issue"]["state"] = "closed"
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (stale): "), result.stdout)

    def test_a_merge_reads_the_pr_head(self) -> None:
        # The head of the PR must still be the head of the yes (#693).
        self.data["issue"] = {"number": 690, "state": "open", "pull_request": {}}
        self.data["pull"] = {"head": {"sha": HEAD}, "merged": False}
        self.write(relay(action="merge", target="#690", head=HEAD, quote=MERGE), page(answer(MERGE)))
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
        # A direct-only step needs no read of GitHub (#693).
        result = self.run_script("--direct-only")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stdout.startswith("REFUSE (direct-only): "), result.stdout)
        self.assertFalse((self.tmp / "gh.json.log").exists())

    def test_a_usage_error_exits_2(self) -> None:
        # The script takes exactly one PAGE, and the page must be JSON (#693).
        result = subprocess.run([sys.executable, str(SCRIPT), "--relay", str(self.tmp / "relay.txt")],
                                capture_output=True, text=True, env=self.env, check=False)
        self.assertEqual(result.returncode, 2)
        result = self.run_script(str(self.tmp / "page.json"))
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertFalse((self.tmp / "gh.json.log").exists())
        (self.tmp / "page.json").write_text("not json", encoding="utf-8")
        self.assertEqual(self.run_script().returncode, 2)

    def test_help_gives_the_worker_procedure(self) -> None:
        # The brief names only the script; its --help says how (#693).
        result = subprocess.run([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        text = " ".join(result.stdout.split())
        for line in ("afterPosition = the start position minus 1, limit 100, and maxCharsPerItem 20000",
                     "When hasMore is true, do not run this script: ask the user directly.",
                     "projectId of t3_thread_list", "--relay FILE --project PROJECT_ID PAGE",
                     "On ACCEPT, do only that action now.", "--direct-only", "Use a relay for one action once.",
                     "by the absolute path that your brief gives",
                     # The accepted forms, and what happens to every other wording (#693).
                     "close #<n> as not planned", "reopen #<n>", "merge #<n> at <head>", "6, yes",
                     "go with recommended", "a plain yes when the question has one decision",
                     "6: recommended", "A yes approves only the exact text of the Recommended line.",
                     "A decision runs from its numbered line to the next one or to a blank line.",
                     "The script does not read the other text of the decision.",
                     'For any other decision, the user answers "6: recommended"',
                     "Recommended: merge #<n> at <head>",
                     "Recommended: label #<n> <label>", "Recommended: file a follow-up issue",
                     "Any other wording, or a later user message",
                     "Approval relay", "head: <full head SHA>; for any PR target",
                     "number: <the decision number that the user answered>; only with question",
                     "quote: <the user's exact words>",
                     # The reasons name each refusal, also a gh failure, in the order of the checks (#693).
                     "direct-only, outside scope, target unread, malformed, no head, incomplete, other project, "
                     "agent-only, altered, not directly after, ambiguous, withdrawn, stale."):
            with self.subTest(line=line):
                self.assertIn(line, text)
        # A worker reads one page and runs the shipped copy, not a copy of its own checkout.
        for line in ("nextPosition", "PAGE...", "python3 approval_relay.py"):
            with self.subTest(line=line):
                self.assertNotIn(line, text)


if __name__ == "__main__":
    unittest.main()
