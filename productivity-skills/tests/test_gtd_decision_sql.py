"""Decision queue renderer and synthetic PostgreSQL contract tests. No hosted services."""

import ast
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
import uuid

import test_gtd_sql as base

PLUGIN = base.PLUGIN
SCRIPT = PLUGIN / "scripts" / "gtd_decision_sql.py"
QUEUE = PLUGIN / "references" / "gtd-decision-queue.sql"
OWNER = base.OWNER
TABLES = ("gtd_decision_packets", "gtd_decision_queue", "gtd_decision_requests")
TRUNCATE = ("TRUNCATE public.gtd_decision_packets, public.gtd_decision_queue, public.gtd_decision_requests, "
            "public.gtd_links, public.gtd_items, public.gtd_requests;")
# The version marker of the shipped queue file, and the statement that sets it. gtd-setup offers to apply the file
# again to a database whose queue write function has a lower number.
MARKER = "gtd-decision-queue 4"
MARKER_LINE = "COMMENT ON FUNCTION public.gtd_decision_apply_v1(uuid, uuid, jsonb) IS '{}';\n"
MARKER_QUERY = ("SELECT to_jsonb(obj_description("
                "'public.gtd_decision_apply_v1(uuid, uuid, jsonb)'::regprocedure, 'pg_proc'));")


def content(count=1, **changes):
    """A valid packet content with `count` decisions of two options each, and the `changes`."""
    return {"context": "Synthetic context from the notes and issue #1.",
            "decisions": [{"question": f"Question {number}?", "options": ["Keep", "Change"], "recommended": 2,
                           "reason": "Change is smaller."} for number in range(1, count + 1)],
            "open_questions": [], "sources": ["https://example.test/issues/1"], **changes}


class QueueCase(base.DatabaseCase):
    overlays = (QUEUE,)

    def setUp(self):
        base.RendererCase.setUp(self)
        self.sql(TRUNCATE)

    def queue(self, *args, ok=True):
        return self.cli(*args, ok=ok, script=SCRIPT)

    def write(self, operations, request_id=None, ok=True):
        """Apply queue operations through the renderer; return the receipt, or the error text."""
        return self.sql(self.queue("apply", str(self.request(operations, request_id))), ok=ok)

    def status(self):
        return self.sql(self.queue("status"))

    def view(self, view="next", limit=None):
        args = ("packets", "--view", view) + (("--limit", str(limit)) if limit else ())
        return self.sql(self.queue(*args))

    def candidates(self, limit=10):
        return self.sql(self.queue("candidates", "--limit", str(limit)))

    def item(self, kind="action", title="Item", **data):
        """Create a GTD item through the GTD renderer and return its UUID."""
        item_id = str(uuid.uuid4())
        self.apply([{"op": "create", "id": item_id, "data": {"kind": kind, "title": title, **data}}])
        return item_id

    def patch(self, item_id, revision, **data):
        return self.apply([{"op": "patch", "id": item_id, "expected_revision": revision, "patch": data}])

    def lock(self, lock_id=None, minutes=30, ok=True):
        lock_id = lock_id or str(uuid.uuid4())
        receipt = self.write([{"op": "lock", "id": lock_id, "minutes": minutes}], ok=ok)
        return lock_id if ok else receipt

    def add(self, lock_id, item_id, revision=1, decisions=1, ok=True):
        packet = str(uuid.uuid4())
        receipt = self.write([{"op": "add", "id": packet, "lock_id": lock_id, "item_id": item_id,
                               "item_revision": revision, "content": content(decisions)}], ok=ok)
        return packet if ok else receipt

    def skip(self, lock_id, item_id, revision=1, ok=True):
        return self.write([{"op": "skip", "id": str(uuid.uuid4()), "lock_id": lock_id, "item_id": item_id,
                            "item_revision": revision, "reason": "No choice."}], ok=ok)

    def packet_op(self, op, packet, revision, ok=True, **fields):
        return self.write([{"op": op, "id": packet, "expected_revision": revision, **fields}], ok=ok)

    def request_count(self, command=None):
        return self.sql(f"SELECT to_jsonb(count(*)) FROM public.gtd_requests WHERE owner_id = '{OWNER}';",
                        command=command)

    def hidden_hours(self, packet, command=None):
        """The hours from now to the hidden_until time of the packet, rounded."""
        return self.sql(f"""SELECT to_jsonb(round(extract(epoch FROM hidden_until - now()) / 3600))
            FROM public.gtd_decision_packets WHERE id = '{packet}';""", command=command)


class RefillTests(QueueCase):
    def test_status_before_any_write_shows_the_table_defaults(self):
        before = self.status()
        self.assertEqual({key: before[key] for key in ("target_size", "refill_level", "max_age_hours")},
                         {"target_size": 10, "refill_level": 8, "max_age_hours": 72})
        self.assertEqual((before["lock"], before["last_refill"], before["fresh_count"], before["refill_needed"]),
                         (None, None, 0, True))
        self.write([{"op": "finish", "lock_id": self.lock(), "outcome": "stopped", "gtd_request_count": 0}])
        after = self.status()
        self.assertEqual(self.sql(f"""SELECT jsonb_build_object('target_size', target_size, 'refill_level',
            refill_level, 'max_age_hours', max_age_hours) FROM public.gtd_decision_queue
            WHERE owner_id = '{OWNER}';"""), {key: before[key] for key in ("target_size", "refill_level",
                                                                            "max_age_hours")})
        self.assertEqual(after["last_refill"]["outcome"], "stopped")

    def test_a_refill_adds_packets_under_its_lock_and_records_its_result(self):
        first, second = self.item(title="First"), self.item(title="Second")
        lock_id = self.lock()
        self.assertEqual(self.status()["lock"]["id"], lock_id)
        packet = self.add(lock_id, first)
        receipt = self.write([{"op": "skip", "id": str(uuid.uuid4()), "lock_id": lock_id, "item_id": second,
                               "item_revision": 1, "reason": "A purchase with no choice for the user."}])
        self.assertEqual(receipt["results"][0]["state"], "skipped")
        count = self.request_count()
        self.write([{"op": "finish", "lock_id": lock_id, "outcome": "no_more_candidates",
                     "gtd_request_count": count}])
        status = self.status()
        self.assertEqual((status["lock"], status["fresh_count"], status["gtd_request_count"]), (None, 1, count))
        self.assertEqual({key: status["last_refill"][key] for key in ("outcome", "gtd_request_count")},
                         {"outcome": "no_more_candidates", "gtd_request_count": count})
        # One fresh packet is below the refill level, but nothing changed since the last refill.
        self.assertFalse(status["refill_needed"])
        self.item(title="Third")
        self.assertTrue(self.status()["refill_needed"])
        self.assertEqual([row["id"] for row in self.view()["rows"]], [packet])

    def test_a_second_refill_stops_while_the_lock_is_held(self):
        item_id = self.item()
        first = self.lock()
        second = str(uuid.uuid4())
        self.assertIn("refill lock held until", self.lock(second, ok=False))
        self.assertIn("refill lock not held", self.add(second, item_id, ok=False))
        self.assertEqual(self.lock(first, minutes=60), first)
        self.sql("UPDATE public.gtd_decision_queue SET lock_until = now() - interval '1 second';")
        self.assertIn("refill lock not held", self.add(first, item_id, ok=False))
        self.assertEqual(self.lock(second), second)
        self.assertIn("refill lock not held", self.write([{"op": "finish", "lock_id": first, "outcome": "filled",
                                                            "gtd_request_count": 0}], ok=False))
        self.add(second, item_id)

    def test_add_and_skip_take_only_a_live_open_action_at_its_revision_without_a_current_packet(self):
        lock_id = self.lock()
        action, project = self.item(), self.item(kind="project")
        inbox = self.item(kind="inbox")
        capture = self.item(kind="inbox", notes="Source: x\nOptions: A or B\nRecommendation: B")
        done, gone = self.item(), self.item()
        self.apply([{"op": "complete", "id": done, "expected_revision": 1},
                    {"op": "delete", "id": gone, "expected_revision": 1}])
        other = str(uuid.uuid4())
        self.sql(f"""INSERT INTO public.gtd_items (id, owner_id, data)
            VALUES ('{other}', '{base.OTHER_OWNER}', '{{"kind":"action","title":"Other owner"}}');""")
        for item_id, revision in ((project, 1), (inbox, 1), (capture, 1), (done, 2), (gone, 2), (other, 1),
                                  (str(uuid.uuid4()), 1)):
            with self.subTest(item_id=item_id):
                self.assertIn("owned open action missing", self.add(lock_id, item_id, revision, ok=False))
                self.assertIn("owned open action missing", self.skip(lock_id, item_id, revision, ok=False))
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_decision_packets;"), 0)
        self.assertIn("item revision conflict", self.add(lock_id, action, 2, ok=False))
        packet = self.add(lock_id, action)
        self.assertIn("item already has a current packet", self.add(lock_id, action, ok=False))
        self.packet_op("answer", packet, 1, decision=1, answer="Change it.")
        self.assertIn("item already has a current packet", self.add(lock_id, action, ok=False))
        self.patch(action, 1, notes="Decided: Question 1? -> Change it.")
        self.add(lock_id, action, 2)
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_decision_packets;"), 2)


class CandidateTests(QueueCase):
    def test_candidates_are_open_actions_in_order_and_never_inbox_items(self):
        def date(day):
            return {"kind": "date_only", "date": day}

        low = self.item(title="Low", priority=9)
        none = self.item(title="None", priority=0)
        medium_late = self.item(title="Medium late", priority=5, due=date("2026-12-20"))
        medium_early = self.item(title="Medium early", priority=5, due={
            "kind": "zoned_datetime", "local": "2026-12-10T09:00:00", "time_zone": "America/New_York"})
        medium_undated = self.item(title="Medium undated", priority=5)
        high = self.item(title="High", priority=1, due=date("2027-01-31"))
        # An inbox item is not processed yet, so it is never a candidate, also with the decision lines of an agent
        # capture.
        options = self.item(kind="inbox", title="Inbox options", priority=1, notes="Source: x\n  Options: A or B")
        self.item(kind="inbox", title="Inbox recommendation", notes="Recommendation: B", priority=9)
        self.item(kind="inbox", title="Inbox plain", notes="Call the office.")
        self.item(kind="project", title="Project")
        done, gone = self.item(title="Done"), self.item(title="Gone")
        self.apply([{"op": "complete", "id": done, "expected_revision": 1},
                    {"op": "delete", "id": gone, "expected_revision": 1}])
        result = self.candidates(limit=50)
        self.assertEqual([row["data"]["title"] for row in result["rows"]], [
            "High", "Medium early", "Medium late", "Medium undated", "None", "Low"])
        self.assertEqual((result["has_more"], result["gtd_request_count"]), (False, self.request_count()))
        page = self.candidates(limit=2)
        self.assertEqual(([row["id"] for row in page["rows"]], page["has_more"]), ([high, medium_early], True))
        lock_id = self.lock()
        self.add(lock_id, high)
        self.write([{"op": "skip", "id": str(uuid.uuid4()), "lock_id": lock_id, "item_id": low,
                     "item_revision": 1, "reason": "No choice."}])
        stale = self.add(lock_id, medium_late)
        self.packet_op("stale", stale, 1)
        titles = [row["data"]["title"] for row in self.candidates(limit=50)["rows"]]
        self.assertNotIn("High", titles)
        self.assertNotIn("Low", titles)
        self.assertIn("Medium late", titles)
        self.patch(low, 1, title="Low changed")
        self.assertIn("Low changed", [row["data"]["title"] for row in self.candidates(limit=50)["rows"]])
        ids = {row["id"] for row in self.candidates(50)["rows"]}
        self.assertEqual(({none, medium_undated} - ids, options in ids), (set(), False))

    def test_a_hidden_packet_keeps_its_item_out_until_the_end_of_the_hide_also_when_it_is_stale(self):
        item_id = self.item()
        lock_id = self.lock()
        packet = self.add(lock_id, item_id)
        self.packet_op("hide", packet, 1, hours=72)
        hidden_until = self.view("open")["rows"][0]["hidden_until"]
        self.patch(item_id, 1, title="Changed while hidden")
        self.assertEqual(self.view("open")["rows"][0]["stale_reason"], "item_changed")
        self.assertEqual(self.status()["stale_count"], 1)
        self.packet_op("stale", packet, 2)
        read = self.sql(self.queue("packet", packet))["packet"]
        self.assertEqual((read["state"], read["hidden_until"]), ("stale", hidden_until))
        self.assertEqual(self.candidates()["rows"], [])
        self.assertIn("item already has a current packet", self.add(lock_id, item_id, 2, ok=False))
        self.sql(f"UPDATE public.gtd_decision_packets SET hidden_until = now() - interval '1 second' "
                 f"WHERE id = '{packet}';")
        self.assertEqual([row["id"] for row in self.candidates()["rows"]], [item_id])
        fresh = self.add(lock_id, item_id, 2)
        self.assertEqual([row["id"] for row in self.view()["rows"]], [fresh])

    def test_a_hide_that_ends_after_a_refill_with_no_more_candidates_needs_a_refill(self):
        item_id = self.item()
        lock_id = self.lock()
        packet = self.add(lock_id, item_id)
        self.packet_op("hide", packet, 1, hours=72)
        self.patch(item_id, 1, title="Changed while hidden")
        self.packet_op("stale", packet, 2)
        self.write([{"op": "finish", "lock_id": lock_id, "outcome": "no_more_candidates",
                     "gtd_request_count": self.request_count()}])
        # The hidden_until time is in the future, so the item is not a candidate, and the refill found every one.
        self.assertFalse(self.status()["refill_needed"])
        # A last_refill that an older queue write function wrote has no started_at: status compares with finished_at.
        self.sql(f"""UPDATE public.gtd_decision_queue SET last_refill = jsonb_set(
                last_refill - 'started_at', '{{finished_at}}', to_jsonb(now() - interval '1 hour'))
            WHERE owner_id = '{OWNER}';""")
        # A hidden_until time that passed before the last refill adds no candidate.
        self.sql(f"UPDATE public.gtd_decision_packets SET hidden_until = now() - interval '2 hours' "
                 f"WHERE id = '{packet}';")
        self.assertFalse(self.status()["refill_needed"])
        # A hidden_until time that passed after the last refill makes the item a candidate again.
        self.sql(f"UPDATE public.gtd_decision_packets SET hidden_until = now() - interval '1 second' "
                 f"WHERE id = '{packet}';")
        self.assertTrue(self.status()["refill_needed"])
        self.assertEqual([row["id"] for row in self.candidates()["rows"]], [item_id])

    def test_a_hide_that_ends_during_a_refill_with_no_more_candidates_needs_a_refill(self):
        item_id = self.item()
        first = self.lock()
        packet = self.add(first, item_id)
        self.write([{"op": "finish", "lock_id": first, "outcome": "filled",
                     "gtd_request_count": self.request_count()}])
        self.packet_op("hide", packet, 1, hours=72)
        self.patch(item_id, 1, title="Changed while hidden")
        # The next refill takes its lock, marks the packet stale, and reads no candidate, because the hide goes on.
        lock_id = self.lock()
        self.packet_op("stale", packet, 2)
        self.assertEqual(self.candidates()["rows"], [])
        count = self.request_count()
        # The hide ends after the candidate read and before the finish, while the refill does its research.
        self.sql(f"UPDATE public.gtd_decision_packets SET hidden_until = now() WHERE id = '{packet}';")
        self.write([{"op": "finish", "lock_id": lock_id, "outcome": "no_more_candidates", "gtd_request_count": count}])
        status = self.status()
        self.assertTrue(status["refill_needed"])
        self.assertEqual([row["id"] for row in self.candidates()["rows"]], [item_id])
        # A hide that ended before the refill took its lock adds no candidate that the refill did not see.
        self.sql(f"""UPDATE public.gtd_decision_packets
            SET hidden_until = '{status["last_refill"]["started_at"]}'::timestamptz - interval '1 second'
            WHERE id = '{packet}';""")
        self.assertFalse(self.status()["refill_needed"])

    def test_a_new_lock_records_its_start_and_finish_writes_it_to_the_last_refill(self):
        lock_start = f"SELECT to_jsonb(lock_started_at) FROM public.gtd_decision_queue WHERE owner_id = '{OWNER}';"
        lock_id = self.lock()
        started = self.sql(lock_start)
        self.assertIsNotNone(started)
        # A lock with the UUID of the held lock extends it and keeps its start.
        self.lock(lock_id, minutes=60)
        self.assertEqual(self.sql(lock_start), started)
        self.write([{"op": "finish", "lock_id": lock_id, "outcome": "stopped", "gtd_request_count": 0}])
        self.assertIsNone(self.sql(lock_start))
        self.assertEqual(self.status()["last_refill"]["started_at"], started)
        self.assertTrue(self.sql(f"""SELECT to_jsonb((last_refill->>'started_at')::timestamptz
                < (last_refill->>'finished_at')::timestamptz)
            FROM public.gtd_decision_queue WHERE owner_id = '{OWNER}';"""))
        # The next refill takes a new lock with a new start.
        self.lock()
        self.assertTrue(self.sql(f"""SELECT to_jsonb(lock_started_at > (last_refill->>'finished_at')::timestamptz)
            FROM public.gtd_decision_queue WHERE owner_id = '{OWNER}';"""))


class PacketTests(QueueCase):
    def test_views_show_fresh_packets_in_order_and_open_packets_with_their_state(self):
        lock_id = self.lock()
        low, high, changed, done, gone, old = (self.item(title=title, priority=priority) for title, priority in (
            ("Low", 9), ("High", 1), ("Changed", 5), ("Done", 5), ("Gone", 5), ("Old", 5)))
        packets = {name: self.add(lock_id, item_id) for name, item_id in (
            ("low", low), ("high", high), ("changed", changed), ("done", done), ("gone", gone), ("old", old))}
        self.patch(changed, 1, title="Changed title")
        self.apply([{"op": "complete", "id": done, "expected_revision": 1},
                    {"op": "delete", "id": gone, "expected_revision": 1}])
        self.sql(f"""UPDATE public.gtd_decision_packets SET created_at = now() - interval '73 hours'
            WHERE id = '{packets["old"]}';""")
        nxt = self.view(limit=5)
        self.assertEqual([row["id"] for row in nxt["rows"]], [packets["high"], packets["low"]])
        self.assertEqual(nxt["rows"][0]["item"]["title"], "High")
        self.assertEqual(nxt["rows"][0]["content"], content())
        self.assertEqual(self.view()["returned_count"], 1)
        self.assertTrue(self.view()["has_more"])
        reasons = {row["id"]: row["stale_reason"] for row in self.view("open")["rows"]}
        self.assertEqual(reasons, {packets["high"]: None, packets["low"]: None,
                                   packets["changed"]: "item_changed", packets["done"]: "item_completed",
                                   packets["gone"]: "item_deleted", packets["old"]: "too_old"})
        status = self.status()
        self.assertEqual((status["fresh_count"], status["stale_count"]), (2, 4))
        for name in ("changed", "done", "gone", "old"):
            self.packet_op("stale", packets[name], 1)
        self.assertEqual(len(self.view("open")["rows"]), 2)
        self.assertIn("only an open packet can become stale", self.packet_op("stale", packets["old"], 2, ok=False))
        self.assertEqual(self.status()["stale_count"], 0)

    def test_not_now_hides_an_open_packet_for_24_hours(self):
        packet = self.add(self.lock(), self.item())
        receipt = self.packet_op("hide", packet, 1)
        self.assertEqual(receipt["results"], [{"op": "hide", "id": packet, "revision": 2, "state": "open"}])
        self.assertEqual(self.view()["rows"], [])
        row = self.view("open")["rows"][0]
        self.assertEqual((row["fresh"], self.hidden_hours(packet)), (False, 24))
        status = self.status()
        self.assertEqual((status["fresh_count"], status["hidden_count"]), (0, 1))
        self.sql("UPDATE public.gtd_decision_packets SET hidden_until = now() - interval '1 second';")
        self.assertEqual([row["id"] for row in self.view()["rows"]], [packet])

    def test_hidden_count_counts_each_packet_that_not_now_hides_also_after_a_refill_marks_it_stale(self):
        item_id = self.item()
        packet = self.add(self.lock(), item_id)
        self.packet_op("hide", packet, 1, hours=72)
        self.patch(item_id, 1, title="Changed while hidden")

        def counts():
            status = self.status()
            return status["hidden_count"], status["stale_count"]

        # An open hidden packet with a stale reason counts as stale until a refill marks it.
        self.assertEqual(counts(), (0, 1))
        self.packet_op("stale", packet, 2)
        self.assertEqual(counts(), (1, 0))
        self.sql(f"UPDATE public.gtd_decision_packets SET hidden_until = now() - interval '1 second' "
                 f"WHERE id = '{packet}';")
        self.assertEqual(counts(), (0, 0))

    def test_not_now_takes_hours_from_1_to_720(self):
        lock_id = self.lock()
        for hours in (1, 720):
            with self.subTest(hours=hours):
                packet = self.add(lock_id, self.item(title=f"Hidden {hours}"))
                self.packet_op("hide", packet, 1, hours=hours)
                self.assertEqual(self.hidden_hours(packet), hours)
        packet = self.add(lock_id, self.item())
        self.assertEqual([row["id"] for row in self.view()["rows"]], [packet])
        for hours in (0, 721, 1.5, "24", True, None):
            with self.subTest(hours=hours):
                request_id = str(uuid.uuid4())
                payload = json.dumps([{"op": "hide", "id": packet, "expected_revision": 1, "hours": hours}])
                error = self.sql(f"SELECT public.gtd_decision_apply_v1('{OWNER}'::uuid, '{request_id}'::uuid, "
                                 f"$payload${payload}$payload$::jsonb);", ok=False)
                self.assertRegex(error, "hours must be (1 through 720|a nonnegative integer)")
                self.assertEqual(self.sql(self.queue("receipt", request_id))["status"], "missing")
        self.assertIn("unsupported or missing operation fields", self.sql(
            f"SELECT public.gtd_decision_apply_v1('{OWNER}'::uuid, '{uuid.uuid4()}'::uuid, "
            f"""'[{{"op": "stale", "id": "{packet}", "expected_revision": 1, "hours": 24}}]'::jsonb);""",
            ok=False))
        self.assertEqual(self.view()["rows"][0]["revision"], 1)

    def test_answers_track_the_item_and_deliveries_close_the_packet(self):
        item_id = self.item()
        packet = self.add(self.lock(), item_id, decisions=2)
        self.assertIn("the packet has no decision 3",
                      self.packet_op("answer", packet, 1, ok=False, decision=3, answer="Keep."))
        receipt = self.packet_op("answer", packet, 1, decision=2, answer="Keep it, as before.")
        self.assertEqual(receipt["results"][0]["state"], "open")
        self.assertIn("decision 2 already has an answer",
                      self.packet_op("answer", packet, 2, ok=False, decision=2, answer="Again."))
        self.patch(item_id, 1, notes="Decided: Question 2? -> Keep it, as before.")
        self.assertEqual(self.view("open")["rows"][0]["stale_reason"], "item_changed")
        self.assertIn("item_revision is not the current revision of the item",
                      self.packet_op("track", packet, 2, ok=False, item_revision=3))
        self.packet_op("track", packet, 2, item_revision=2)
        row = self.view()["rows"][0]
        self.assertEqual((row["fresh"], row["item_revision"], [a["decision"] for a in row["answers"]]),
                         (True, 2, [2]))
        self.packet_op("deliver", packet, 3, decision=2)
        self.assertEqual(self.view("undelivered")["rows"], [])
        receipt = self.packet_op("answer", packet, 4, decision=1, answer="Change it.")
        self.assertEqual(receipt["results"][0]["state"], "answered")
        undelivered = self.view("undelivered")["rows"]
        self.assertEqual([(a["decision"], a["answer"], a["delivered_at"] is None) for a in undelivered[0]["answers"]],
                         [(2, "Keep it, as before.", False), (1, "Change it.", True)])
        self.assertEqual(self.status()["undelivered_count"], 1)
        self.assertIn("decision 2 has no undelivered answer",
                      self.packet_op("deliver", packet, 5, ok=False, decision=2))
        self.assertEqual(self.packet_op("deliver", packet, 5, decision=1)["results"][0]["state"], "delivered")
        self.assertIn("only an open or stale packet takes an answer",
                      self.packet_op("answer", packet, 6, ok=False, decision=1, answer="Late."))
        self.assertIn("only an open packet can be hidden", self.packet_op("hide", packet, 6, ok=False))
        self.assertEqual(self.candidates()["rows"], [])

    def test_an_answer_and_its_track_reach_a_packet_that_a_refill_marked_stale(self):
        item_id = self.item()
        packet = self.add(self.lock(), item_id)
        self.patch(item_id, 1, notes="Decided: Question 1? -> Keep.")
        self.packet_op("stale", packet, 1)
        read = self.sql(self.queue("packet", packet))
        self.assertEqual((read["status"], read["packet"]["state"], read["packet"]["revision"]), ("ok", "stale", 2))
        self.assertEqual(read["packet"]["item"]["revision"], 2)
        missing = self.sql(self.queue("packet", str(uuid.uuid4())))
        self.assertEqual((missing["status"], missing["packet"]), ("missing", None))
        receipt = self.write([
            {"op": "answer", "id": packet, "expected_revision": 2, "decision": 1, "answer": "Keep."},
            {"op": "track", "id": packet, "expected_revision": 3, "item_revision": 2}])
        self.assertEqual([(result["op"], result["state"]) for result in receipt["results"]],
                         [("answer", "answered"), ("track", "answered")])
        self.assertEqual([row["id"] for row in self.view("undelivered")["rows"]], [packet])

    def test_a_failed_operation_saves_nothing_and_a_replay_returns_the_receipt(self):
        packet = self.add(self.lock(), self.item())
        request_id = str(uuid.uuid4())
        operations = [{"op": "hide", "id": packet, "expected_revision": 1},
                      {"op": "answer", "id": packet, "expected_revision": 1, "decision": 1, "answer": "Keep."}]
        self.assertIn("packet revision conflict", self.write(operations, request_id, ok=False))
        self.assertEqual(self.sql(self.queue("receipt", request_id))["status"], "missing")
        self.assertIsNone(self.view("open")["rows"][0]["hidden_until"])
        operations[1]["expected_revision"] = 2
        receipt = self.write(operations, request_id)
        self.assertEqual([(r["op"], r["revision"], r["state"]) for r in receipt["results"]],
                         [("hide", 2, "open"), ("answer", 3, "answered")])
        self.assertEqual(self.write(operations, request_id), receipt)
        self.assertEqual(self.sql(self.queue("receipt", request_id)), receipt)
        operations[1]["answer"] = "Changed."
        self.assertIn("request payload mismatch", self.write(operations, request_id, ok=False))
        self.assertIn("owned packet missing", self.packet_op("hide", str(uuid.uuid4()), 1, ok=False))

    def test_queue_writes_leave_the_gtd_request_count_unchanged(self):
        item_id = self.item()
        count = self.request_count()
        lock_id = self.lock()
        packet = self.add(lock_id, item_id)
        self.packet_op("hide", packet, 1)
        self.write([{"op": "settings", "target_size": 12, "refill_level": 9, "max_age_hours": 48},
                    {"op": "finish", "lock_id": lock_id, "outcome": "filled", "gtd_request_count": count}])
        self.assertEqual(self.request_count(), count)
        status = self.status()
        self.assertEqual((status["target_size"], status["refill_level"], status["max_age_hours"]), (12, 9, 48))

    def test_the_write_function_rejects_payloads_that_bypass_the_renderer(self):
        item_id, packet = self.item(), str(uuid.uuid4())
        lock_id = self.lock()
        add = {"op": "add", "id": packet, "lock_id": lock_id, "item_id": item_id, "item_revision": 1,
               "content": content()}
        decision = content()["decisions"][0]
        invalid = [None, {}, [], [{"op": "settings", "target_size": 10, "refill_level": 8,
                                    "max_age_hours": 72}] * 21, [None], [{**add, "extra": 1}],
                   [{**add, "op": "create"}], [{**add, "id": "not-a-uuid"}], [{**add, "item_revision": "1"}],
                   [{**add, "item_revision": 0}], [{**add, "item_revision": 1.5}],
                   [{**add, "content": {**content(), "extra": []}}], [{**add, "content": content(context=" ")}],
                   [{**add, "content": content(0)}], [{**add, "content": content(11)}],
                   [{**add, "content": content(decisions=[{**decision, "recommended": 3}])}],
                   [{**add, "content": content(decisions=[{**decision, "recommended": 0}])}],
                   [{**add, "content": content(decisions=[{**decision, "options": ["Only"]}])}],
                   [{**add, "content": content(decisions=[{**decision, "options": ["A", " "]}])}],
                   [{**add, "content": content(decisions=[{**decision, "question": ""}])}],
                   [{**add, "content": content(sources=[1])}], [{**add, "content": content(open_questions="x")}],
                   [{"op": "settings", "target_size": 5, "refill_level": 6, "max_age_hours": 72}],
                   [{"op": "settings", "target_size": 51, "refill_level": 6, "max_age_hours": 72}],
                   [{"op": "lock", "id": str(uuid.uuid4()), "minutes": 0}],
                   [{"op": "finish", "lock_id": lock_id, "outcome": "done", "gtd_request_count": 0}],
                   [{"op": "finish", "lock_id": lock_id, "outcome": "filled", "gtd_request_count": -1}],
                   [{"op": "answer", "id": packet, "expected_revision": 1, "decision": 0, "answer": "A"}],
                   [{"op": "answer", "id": packet, "expected_revision": 1, "decision": 1, "answer": "\n"}],
                   [{"op": "skip", "id": packet, "lock_id": lock_id, "item_id": item_id, "item_revision": 1,
                     "reason": " "}]]
        for payload in invalid:
            with self.subTest(payload=payload):
                request_id = str(uuid.uuid4())
                query = (f"SELECT public.gtd_decision_apply_v1('{OWNER}'::uuid, '{request_id}'::uuid, "
                         f"$payload${json.dumps(payload)}$payload$::jsonb) AS result;")
                self.assertIn("ERROR:", self.sql(query, ok=False))
                self.assertEqual(self.sql(self.queue("receipt", request_id))["status"], "missing")
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_decision_packets;"), 0)
        self.assertEqual(self.write([add])["results"][0]["id"], packet)


class SecurityTests(QueueCase):
    def test_each_queue_table_has_row_level_security_and_no_policy(self):
        state = self.sql(f"""SELECT jsonb_build_object(
            'secured', (SELECT jsonb_object_agg(relname, relrowsecurity) FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
                            AND relname IN ({", ".join(f"'{table}'" for table in TABLES)})),
            'policies', (SELECT count(*) FROM pg_policies WHERE schemaname = 'public'));""")
        self.assertEqual(state, {"secured": dict.fromkeys(TABLES, True), "policies": 0})

    def test_a_second_apply_keeps_rows_and_no_data_api_role_can_use_the_queue(self):
        command = self.create_database(base.SCHEMA, base.WRITE_FUNCTION)
        self.sql(base.CREATE_API_ROLES + """
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT EXECUTE ON FUNCTIONS TO """
                 + ", ".join(base.API_ROLES) + """;
            ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated;""",
                 command=command)
        execute = ("SELECT jsonb_object_agg(r.name, has_function_privilege(r.name, "
                   "'public.gtd_decision_apply_v1(uuid, uuid, jsonb)', 'EXECUTE')) "
                   f"FROM unnest({base.API_ROLE_ARRAY}) AS r (name);")
        tables = f"""SELECT jsonb_object_agg(r.name || ' ' || t.name, has_table_privilege(
                r.name, 'public.' || t.name, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
            FROM unnest(ARRAY['anon', 'authenticated']) AS r (name)
            CROSS JOIN unnest(ARRAY[{", ".join(f"'{table}'" for table in TABLES)}]) AS t (name);"""
        for _ in range(2):
            self.sql(QUEUE.read_text(), command=command)
            self.assertEqual(self.sql(execute, command=command), dict.fromkeys(base.API_ROLES, False))
            self.assertEqual(set(self.sql(tables, command=command).values()), {False})
            self.sql(f"""INSERT INTO public.gtd_decision_queue (owner_id) VALUES ('{uuid.uuid4()}');""",
                     command=command)
        self.assertEqual(self.sql("SELECT to_jsonb(count(*)) FROM public.gtd_decision_queue;", command=command), 2)

    def test_an_older_queue_write_function_refuses_hours_and_a_second_apply_updates_it(self):
        shipped = QUEUE.read_text()
        hide_fields = """            WHEN 'hide' THEN
                v_fields := ARRAY['op', 'id', 'expected_revision'];
                IF v_operation ? 'hours' THEN
                    v_fields := v_fields || 'hours'::text;
                END IF;
"""
        marker = MARKER_LINE.format(MARKER)
        self.assertEqual((shipped.count(hide_fields), shipped.count(marker)), (1, 1))
        older = self.root / "older-queue.sql"
        older.write_text(shipped.replace(
            hide_fields, "            WHEN 'hide' THEN v_fields := ARRAY['op', 'id', 'expected_revision'];\n"
        ).replace(marker, ""))
        command = self.create_database(base.SCHEMA, base.WRITE_FUNCTION, older)
        self.assertIsNone(self.sql(MARKER_QUERY, command=command))
        item_id = str(uuid.uuid4())
        self.sql(self.cli("apply", str(self.request([{"op": "create", "id": item_id,
                                                      "data": {"kind": "action", "title": "Item"}}]))),
                 command=command)
        lock_id, packet = str(uuid.uuid4()), str(uuid.uuid4())
        self.sql(self.queue("apply", str(self.request([
            {"op": "lock", "id": lock_id, "minutes": 30},
            {"op": "add", "id": packet, "lock_id": lock_id, "item_id": item_id, "item_revision": 1,
             "content": content()}]))), command=command)
        request_id = str(uuid.uuid4())
        hide = [{"op": "hide", "id": packet, "expected_revision": 1, "hours": 72}]
        self.assertIn("unsupported or missing operation fields",
                      self.sql(self.queue("apply", str(self.request(hide, request_id))), ok=False, command=command))
        self.assertEqual(self.sql(self.queue("receipt", request_id), command=command)["status"], "missing")
        self.assertIsNone(self.sql(self.queue("packet", packet), command=command)["packet"]["hidden_until"])
        self.sql(shipped, command=command)
        self.assertEqual(self.sql(MARKER_QUERY, command=command), MARKER)
        self.assertEqual(self.sql(self.queue("packet", packet), command=command)["packet"]["revision"], 1)
        self.sql(self.queue("apply", str(self.request(hide))), command=command)
        self.assertEqual(self.hidden_hours(packet, command=command), 72)

    def test_a_second_apply_over_version_2_refuses_inbox_items_and_keeps_their_packets(self):
        shipped, marker = QUEUE.read_text(), MARKER_LINE.format(MARKER)
        kind_check = """                OR v_item.data->>'kind' IS DISTINCT FROM 'action'
            THEN
                RAISE EXCEPTION 'owned open action missing';
"""
        version_2_check = """                OR v_item.data->>'kind' NOT IN ('action', 'inbox')
            THEN
                RAISE EXCEPTION 'owned open action or inbox item missing';
"""
        self.assertEqual((shipped.count(kind_check), shipped.count(marker)), (1, 1))
        older = self.root / "version-2-queue.sql"
        older.write_text(shipped.replace(kind_check, version_2_check).replace(
            marker, MARKER_LINE.format("gtd-decision-queue 2")))
        command = self.create_database(base.SCHEMA, base.WRITE_FUNCTION, older)
        self.assertEqual(self.sql(MARKER_QUERY, command=command), "gtd-decision-queue 2")
        capture, inbox = str(uuid.uuid4()), str(uuid.uuid4())
        self.sql(self.cli("apply", str(self.request([
            {"op": "create", "id": capture, "data": {"kind": "inbox", "title": "Capture",
                                                     "notes": "Source: x\nOptions: A or B"}},
            {"op": "create", "id": inbox, "data": {"kind": "inbox", "title": "Idea"}}]))), command=command)
        # A refill of version 2 adds a packet for an inbox item.
        lock_id, packet = str(uuid.uuid4()), str(uuid.uuid4())
        self.sql(self.queue("apply", str(self.request([
            {"op": "lock", "id": lock_id, "minutes": 30},
            {"op": "add", "id": packet, "lock_id": lock_id, "item_id": capture, "item_revision": 1,
             "content": content()}]))), command=command)
        # The step "Add the decision queue" of gtd-setup applies the shipped file again.
        self.sql(shipped, command=command)
        self.assertEqual(self.sql(MARKER_QUERY, command=command), MARKER)
        self.assertEqual(self.sql(self.queue("candidates"), command=command)["rows"], [])
        for operation in ({"op": "add", "content": content()}, {"op": "skip", "reason": "No choice."}):
            with self.subTest(op=operation["op"]):
                self.assertIn("owned open action missing", self.sql(self.queue("apply", str(self.request([
                    {**operation, "id": str(uuid.uuid4()), "lock_id": lock_id, "item_id": inbox,
                     "item_revision": 1}]))), ok=False, command=command))
        # The open packet of the inbox item stays, and a stale operation still takes it, with no GTD change.
        rows = self.sql(self.queue("packets", "--view", "open"), command=command)["rows"]
        self.assertEqual([(row["id"], row["item"]["kind"], row["revision"]) for row in rows], [(packet, "inbox", 1)])
        count = self.request_count(command)
        receipt = self.sql(self.queue("apply", str(self.request([
            {"op": "stale", "id": packet, "expected_revision": 1}]))), command=command)
        self.assertEqual(receipt["results"], [{"op": "stale", "id": packet, "revision": 2, "state": "stale"}])
        self.assertEqual(self.request_count(command), count)
        self.assertEqual(self.sql(self.queue("packets", "--view", "open"), command=command)["rows"], [])

    def test_a_second_apply_over_version_3_adds_the_lock_start_and_keeps_the_queue_rows(self):
        shipped, marker = QUEUE.read_text(), MARKER_LINE.format(MARKER)
        version_4 = ("-- A queue file below version 4 made the table without this column.\n"
                     "ALTER TABLE public.gtd_decision_queue ADD COLUMN IF NOT EXISTS lock_started_at timestamptz;\n",
                     "                -- refill_needed compares each ended hide with this start: a refill reads its "
                     "candidates after it\n"
                     "                -- takes its lock. A lock with the UUID of the held lock extends it and keeps "
                     "the start.\n"
                     "                lock_started_at = CASE WHEN v_queue.lock_id = (v_operation->>'id')::uuid\n"
                     "                    THEN v_queue.lock_started_at ELSE clock_timestamp() END,\n",
                     "                    'started_at', v_queue.lock_started_at,\n")
        finish_clear = "lock_id = NULL, lock_until = NULL, lock_started_at = NULL,"
        self.assertEqual([shipped.count(text) for text in (*version_4, finish_clear, marker)], [1] * 5)
        older = shipped.replace(finish_clear, "lock_id = NULL, lock_until = NULL,").replace(
            marker, MARKER_LINE.format("gtd-decision-queue 3"))
        for text in version_4:
            older = older.replace(text, "")
        path = self.root / "version-3-queue.sql"
        path.write_text(older)
        command = self.create_database(base.SCHEMA, base.WRITE_FUNCTION, path)
        column_count = ("SELECT to_jsonb(count(*)) FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND table_name = 'gtd_decision_queue' AND column_name = 'lock_started_at';")
        self.assertEqual((self.sql(MARKER_QUERY, command=command), self.sql(column_count, command=command)),
                         ("gtd-decision-queue 3", 0))
        item_id, first, held, packet = (str(uuid.uuid4()) for _ in range(4))
        self.sql(self.cli("apply", str(self.request([{"op": "create", "id": item_id,
                                                      "data": {"kind": "action", "title": "Item"}}]))),
                 command=command)
        # A refill of version 3 adds a packet and finishes. A second refill holds its lock during the update.
        self.sql(self.queue("apply", str(self.request([
            {"op": "lock", "id": first, "minutes": 30},
            {"op": "add", "id": packet, "lock_id": first, "item_id": item_id, "item_revision": 1,
             "content": content()},
            {"op": "finish", "lock_id": first, "outcome": "filled", "gtd_request_count": 1},
            {"op": "lock", "id": held, "minutes": 30}]))), command=command)
        # The step "Add the decision queue" of gtd-setup applies the shipped file again.
        self.sql(shipped, command=command)
        self.assertEqual((self.sql(MARKER_QUERY, command=command), self.sql(column_count, command=command)),
                         (MARKER, 1))
        status = self.sql(self.queue("status"), command=command)
        self.assertEqual((status["lock"]["id"], status["fresh_count"], "started_at" in status["last_refill"]),
                         (held, 1, False))
        self.assertEqual([row["id"] for row in self.sql(self.queue("packets"), command=command)["rows"]], [packet])
        # The lock that version 3 took has no start, so its finish records a null start.
        self.sql(self.queue("apply", str(self.request([
            {"op": "finish", "lock_id": held, "outcome": "filled", "gtd_request_count": 1}]))), command=command)
        last_refill = self.sql(self.queue("status"), command=command)["last_refill"]
        self.assertEqual((last_refill["started_at"], last_refill["outcome"]), (None, "filled"))

    def test_a_queue_call_without_the_queue_fails_and_saves_nothing(self):
        command = self.create_database(base.SCHEMA, base.WRITE_FUNCTION)
        query = self.queue("apply", str(self.request([{"op": "lock", "id": str(uuid.uuid4()), "minutes": 30}])))
        self.assertIn("function public.gtd_decision_apply_v1(uuid, uuid, jsonb) does not exist",
                      self.sql(query, ok=False, command=command))
        self.assertRegex(self.sql(self.queue("status"), ok=False, command=command),
                         r'relation "public\.gtd_decision_(queue|packets)" does not exist')


class RendererTests(base.RendererCase):
    def queue(self, *args, ok=True):
        return self.cli(*args, ok=ok, script=SCRIPT)

    def test_prepare_names_wrong_fields_and_accepts_optional_hours(self):
        path = self.root / "queue.json"
        operation = {"op": "hide", "id": OWNER, "hours": 2, "revision": "PRIVATE"}
        error = self.queue("prepare", str(path), json.dumps([operation]), ok=False)
        self.assertEqual(error, "gtd_decision_sql: invalid input (ValueError): unsupported operation fields: "
                         "revision; missing operation fields: expected_revision; no SQL was sent.\n")
        self.assertFalse(path.exists())

    def test_apply_names_invalid_decision_fields_without_packet_text(self):
        add = {"op": "add", "id": OWNER, "lock_id": OWNER, "item_id": OWNER, "item_revision": 1}
        for decision, reason in (
            ({"question": "PRIVATE", "choices": []},
             "unsupported decision fields: choices; missing decision fields: options, reason, recommended"),
            ({**content()["decisions"][0], "recommended": "PRIVATE"}, "recommended must be the number of one option"),
        ):
            with self.subTest(decision=decision):
                path = self.request([{**add, "content": content(decisions=[decision])}])
                error = self.queue("apply", str(path), ok=False)
                self.assertIn("(ValueError): " + reason, error)
                self.assertNotIn("PRIVATE", error)

    def test_apply_renders_one_short_call_that_checks_the_payload_digest(self):
        request_id, packet = str(uuid.uuid4()), str(uuid.uuid4())
        operations = [{"op": "hide", "id": packet, "expected_revision": 3}]
        query = self.queue("apply", str(self.request(operations, request_id)))
        self.assertIn(f"THEN public.gtd_decision_apply_v1('{OWNER}'::uuid, '{request_id}'::uuid, "
                      "convert_from(p.payload, 'UTF8')::jsonb)", query)
        payload = base64.b64decode(re.search(r"decode\('([A-Za-z0-9+/=]+)', 'base64'\)", query).group(1))
        self.assertEqual(json.loads(payload), operations)
        self.assertIn(f"sha256(p.payload) = decode('{hashlib.sha256(payload).hexdigest()}', 'hex')", query)
        self.assertLess(len(query), 1000)

    def test_prepare_fills_the_placeholders_of_a_lock_and_its_packets(self):
        path = self.root / "queue-request.json"
        item_id = str(uuid.uuid4())
        operations = [{"op": "lock", "id": "new:lock", "minutes": 30},
                      {"op": "add", "id": "new:1", "lock_id": "new:lock", "item_id": item_id, "item_revision": 4,
                       "content": content()},
                      {"op": "skip", "id": "new:2", "lock_id": "new:lock", "item_id": item_id,
                       "item_revision": 4, "reason": "No choice."}]
        query = self.queue("prepare", str(path), json.dumps(operations))
        request = json.loads(path.read_text())
        lock_id, first, second = (operation["id"] for operation in request["operations"])
        self.assertEqual(len({lock_id, first, second}), 3)
        self.assertEqual([operation["lock_id"] for operation in request["operations"][1:]], [lock_id, lock_id])
        self.assertEqual(self.queue("prepare", str(path), json.dumps(operations)), query)
        self.assertEqual(self.queue("apply", str(path)), query)
        self.assertIn("each add or skip or lock needs its own new:<label> id",
                      self.queue("prepare", str(self.root / "other.json"), json.dumps(
                          [{**operations[1], "id": str(uuid.uuid4()), "lock_id": lock_id}]), ok=False))
        error = self.queue("prepare", str(self.root / "other.json"), json.dumps(operations[1:2]), ok=False)
        self.assertIn("lock_id placeholder names no add or skip or lock of this request", error)
        self.assertNotIn("new:lock", error)

    def test_prepare_keeps_the_uuid_of_a_lock_that_extends_the_held_lock(self):
        path, lock_id = self.root / "queue-request.json", str(uuid.uuid4())
        operations = [{"op": "lock", "id": lock_id, "minutes": 30},
                      {"op": "add", "id": "new:1", "lock_id": lock_id, "item_id": str(uuid.uuid4()),
                       "item_revision": 1, "content": content()}]
        query = self.queue("prepare", str(path), json.dumps(operations))
        lock, add = json.loads(path.read_text())["operations"]
        self.assertEqual((lock["id"], add["lock_id"]), (lock_id, lock_id))
        self.assertNotIn(add["id"], ("new:1", lock_id))
        self.assertEqual(self.queue("prepare", str(path), json.dumps(operations)), query)

    def test_invalid_requests_and_reads_never_emit_sql(self):
        packet, item_id = str(uuid.uuid4()), str(uuid.uuid4())
        add = {"op": "add", "id": packet, "lock_id": str(uuid.uuid4()), "item_id": item_id, "item_revision": 1,
               "content": content()}
        decision = content()["decisions"][0]
        for operations in ([], [{**add, "extra": 1}], [{**add, "op": "delete"}], [{**add, "item_revision": True}],
                           [{**add, "content": content(decisions=[{**decision, "recommended": 3}])}],
                           [{**add, "content": content(sources="x")}],
                           [{"op": "answer", "id": packet, "expected_revision": 1, "decision": 11, "answer": "A"}],
                           [{"op": "deliver", "id": packet, "expected_revision": 0, "decision": 1}],
                           [{"op": "finish", "lock_id": packet, "outcome": "done", "gtd_request_count": 0}],
                           [{"op": "settings", "target_size": 10, "refill_level": 11, "max_age_hours": 72}],
                           [{"op": "lock", "id": packet, "minutes": 121}]):
            with self.subTest(operations=operations):
                self.queue("apply", str(self.request(operations)), ok=False)
        for args in (("packets", "--limit", "0"), ("packets", "--view", "open", "--limit", "101"),
                     ("packets", "--view", "all"), ("candidates", "--limit", "51"), ("receipt", "not-a-uuid"),
                     ("packet", "not-a-uuid")):
            with self.subTest(args=args):
                self.queue(*args, ok=False)

    def test_hide_takes_hours_as_an_integer_from_1_to_720_or_leaves_them_out(self):
        packet = str(uuid.uuid4())
        hide = {"op": "hide", "id": packet, "expected_revision": 1}
        for operation in (hide, {**hide, "hours": 1}, {**hide, "hours": 720}):
            with self.subTest(operation=operation):
                query = self.queue("apply", str(self.request([operation])))
                payload = base64.b64decode(re.search(r"decode\('([A-Za-z0-9+/=]+)', 'base64'\)", query).group(1))
                self.assertEqual(json.loads(payload), [operation])
        for hours in (0, 721, -1, 1.5, 24.0, "24", True, False, None):
            with self.subTest(hours=hours):
                self.queue("apply", str(self.request([{**hide, "hours": hours}])), ok=False)
        self.queue("apply", str(self.request([{"op": "stale", "id": packet, "expected_revision": 1, "hours": 24}])),
                   ok=False)

    def test_the_module_parses_as_python_3_6_and_older_python_stops_at_the_guard(self):
        ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 6))
        code = ("import runpy, sys; sys.version_info = (3, 10, 0, 'final', 0); sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
        process = subprocess.run([sys.executable, "-c", code, str(SCRIPT), "--config", str(self.config), "status"],
                                 text=True, capture_output=True, timeout=10)
        self.assertEqual((process.returncode, process.stdout), (1, ""), process.stderr)
        self.assertIn("needs Python 3.11 or newer", process.stderr)
        self.assertIn("No SQL was sent.", process.stderr)

    def test_the_defaults_match_the_queue_table(self):
        table = QUEUE.read_text()
        for key, value in {"target_size": 10, "refill_level": 8, "max_age_hours": 72}.items():
            with self.subTest(key=key):
                self.assertRegex(table, rf"\n    {key} integer NOT NULL DEFAULT {value}\b")
                self.assertIn(f"COALESCE(q.{key}, {value})", self.queue("status"))


if __name__ == "__main__":
    unittest.main()
