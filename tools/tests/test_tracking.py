"""Putting the record right from the dashboard: an application made without a draft (#157), a posting corrected,
removed or a status undone (#158), and passing or tailoring many prospects at once (#184)."""
import json
import unittest.mock as mock
from datetime import date, datetime, timedelta

import support
from support import CFG, Base

from pyrite import server, store, tracking

assert support  # imported first, for the throwaway workspace

TODAY = date.today()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()


def events(conn, job_id, kind=None):
    rows = conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (job_id,)).fetchall()
    return [(r["kind"], r["detail"]) for r in rows if kind is None or r["kind"] == kind]


class AppliedWithoutADraft(Base):
    def test_a_prospect_becomes_an_application_on_the_day_given_with_its_follow_up_from_then(self):
        job = self.add()
        tracking.record_applied(self.conn, job, YESTERDAY, "Through a referral", follow_up_days=7)
        row = store.get_job(self.conn, job)
        self.assertEqual(row["status"], "applied")
        self.assertEqual(row["applied_at"], f"{YESTERDAY}T12:00:00+00:00")
        self.assertEqual(row["next_action"], "Follow up")
        self.assertEqual(row["next_action_date"], (TODAY - timedelta(days=1) + timedelta(days=7)).isoformat())
        (kind, detail), = events(self.conn, job, "applied")
        self.assertIn("no copy of what you sent is on record", detail)
        self.assertIn("Through a referral", detail)

    def test_today_is_stamped_now(self):
        job = self.add()
        tracking.record_applied(self.conn, job, "", "", follow_up_days=7)
        applied = datetime.fromisoformat(store.get_job(self.conn, job)["applied_at"])
        self.assertLess(abs((datetime.now(applied.tzinfo) - applied).total_seconds()), 60)

    def test_a_draft_in_its_folder_is_not_frozen_as_what_was_sent(self):
        job = self.add(status="needs_fix", app_folder="applications/acme")
        with mock.patch.object(store, "freeze_sent") as freeze:
            tracking.record_applied(self.conn, job, YESTERDAY, "", follow_up_days=7)
        freeze.assert_not_called()

    def test_refused_for_a_day_to_come_a_bad_day_and_a_job_already_sent(self):
        job = self.add()
        for day, said in (((TODAY + timedelta(days=1)).isoformat(), "hasn't come yet"), ("20260102", "YYYY-MM-DD"),
                          ("2026-02-30", "YYYY-MM-DD")):
            with self.subTest(day), self.assertRaisesRegex(ValueError, said):
                tracking.record_applied(self.conn, job, day, "", follow_up_days=7)
        store.set_status(self.conn, job, "applied")
        with self.assertRaisesRegex(ValueError, "already on record as sent"):
            tracking.record_applied(self.conn, job, YESTERDAY, "", follow_up_days=7)

    def test_the_dashboard_action_takes_the_day(self):
        job = self.add()
        server.apply_action(self.conn, job, {"action": "applied_without_draft", "date": YESTERDAY, "note": "Quick apply"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["applied_at"], f"{YESTERDAY}T12:00:00+00:00")


class AddingAPostingAlreadyApplied(Base):
    def test_a_posting_added_with_a_day_applied_is_an_application(self):
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Firmware Lead", "applied_on": YESTERDAY})
        row = store.get_job(self.conn, made["id"])
        self.assertEqual((row["status"], row["applied_at"]), ("applied", f"{YESTERDAY}T12:00:00+00:00"))

    def test_an_earlier_application_takes_its_outcome(self):
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Firmware Lead", "applied_on": "2026-03-02",
                                                   "outcome": "rejected"})
        row = store.get_job(self.conn, made["id"])
        self.assertEqual(row["status"], "rejected")
        self.assertEqual(row["applied_at"], "2026-03-02T12:00:00+00:00")
        self.assertTrue(row["response_at"], "a rejection is hearing back, so the reply rate counts it")
        self.assertTrue(row["closed_out_at"])

    def test_an_outcome_needs_a_day_applied_and_one_of_the_outcomes(self):
        with self.assertRaisesRegex(ValueError, "day you applied"):
            server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "outcome": "rejected"})
        with self.assertRaisesRegex(ValueError, "outcome"):
            server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "applied_on": YESTERDAY, "outcome": "accepted"})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0, "nothing half-added")

    def test_a_plain_posting_is_still_a_prospect(self):
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Firmware Lead"})
        self.assertEqual(store.get_job(self.conn, made["id"])["status"], "new")

    def test_an_application_already_tracked_at_that_link_is_not_marked_again(self):
        first = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "url": "https://x.test/1", "applied_on": "2026-03-02"})
        again = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "url": "https://x.test/1", "applied_on": YESTERDAY})
        self.assertEqual(again["id"], first["id"])
        self.assertTrue(again["existing"])
        self.assertEqual(store.get_job(self.conn, first["id"])["applied_at"], "2026-03-02T12:00:00+00:00")


assert json  # used by later parts
