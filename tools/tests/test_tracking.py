"""Putting the record right from the dashboard: an application made without a draft (#157), a posting corrected,
removed or a status undone (#158), and passing or tailoring many prospects at once (#184)."""
import unittest.mock as mock
from datetime import date, datetime, timedelta
from pathlib import Path

import support
from support import CFG, Base

from pyrite import postings, recorded_twice, server, store, tracking

assert support  # imported first, for the throwaway workspace

TODAY = date.today()
YESTERDAY = (TODAY - timedelta(days=1)).isoformat()


class Dated(Base):
    """Reads today again before each test, so a run that crosses midnight doesn't test against yesterday."""

    def setUp(self):
        global TODAY, YESTERDAY
        TODAY = date.today()
        YESTERDAY = (TODAY - timedelta(days=1)).isoformat()
        super().setUp()


def events(conn, job_id, kind=None):
    rows = conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (job_id,)).fetchall()
    return [(r["kind"], r["detail"]) for r in rows if kind is None or r["kind"] == kind]


class AppliedWithoutADraft(Dated):
    def test_a_prospect_becomes_an_application_on_the_day_given_with_its_follow_up_from_then(self):
        job = self.add()
        tracking.record_applied(self.conn, job, YESTERDAY, "Through a referral", follow_up_days=7)
        row = store.get_job(self.conn, job)
        self.assertEqual(row["status"], "applied")
        self.assertEqual(row["applied_at"], f"{YESTERDAY}T12:00:00+00:00")
        self.assertEqual(row["next_action"], "Follow up")
        self.assertEqual(row["next_action_date"], (TODAY - timedelta(days=1) + timedelta(days=7)).isoformat())
        (kind, detail), = events(self.conn, job, "applied")
        when = self.conn.execute("SELECT ts FROM events WHERE job_id = ? AND kind = 'applied'", (job,)).fetchone()[0]
        self.assertEqual(when, f"{YESTERDAY}T12:00:00+00:00", "the timeline line is on the day applied")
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

    def test_a_day_long_before_any_job_search_is_refused(self):
        # As a date box gives it when its year is mistyped: "No reply in 46365 days" helps nobody.
        job = self.add()
        oldest = tracking.oldest_day(TODAY)
        for day in ("1900-01-01", "0001-01-01", (oldest - timedelta(days=1)).isoformat()):
            with self.subTest(day), self.assertRaisesRegex(ValueError, "Check the year"):
                tracking.record_applied(self.conn, job, day, "", follow_up_days=7)
        with self.assertRaisesRegex(ValueError, "Check the year"):
            server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Firmware Lead", "applied_on": "1900-01-01"})
        self.assertIsNone(store.get_job(self.conn, job)["applied_at"])
        # The oldest it takes still goes in, as an earlier application would: the same day five years ago.
        tracking.record_applied(self.conn, job, oldest.isoformat(), "", follow_up_days=7)
        self.assertEqual(store.get_job(self.conn, job)["applied_at"][:10], oldest.isoformat())
        self.assertEqual((oldest.month, oldest.day), (TODAY.month, TODAY.day) if (TODAY.month, TODAY.day) != (2, 29) else (2, 28))
        self.assertEqual(tracking.oldest_day(date(2028, 2, 29)), date(2023, 2, 28))
        self.assertEqual(tracking.oldest_day(date(2029, 3, 1)), date(2024, 3, 1))

    def test_the_dashboard_action_takes_the_day(self):
        job = self.add()
        server.apply_action(self.conn, job, {"action": "applied_without_draft", "date": YESTERDAY, "note": "Quick apply"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["applied_at"], f"{YESTERDAY}T12:00:00+00:00")


class AddingAPostingAlreadyApplied(Dated):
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



class EditingAPosting(Dated):
    def test_a_posting_you_added_takes_every_field_and_each_change_is_in_its_timeline(self):
        job = self.add(source_key="manual", company="Acme", title="Firmware Engineer", url="https://x.test/a")
        tracking.edit(self.conn, job, {"company": "Acme Robotics", "title": "Firmware Engineer", "location": "Austin, TX",
                                       "url": "https://x.test/b", "description": "Build things.", "comp": "$150,000 - $180,000",
                                       "closes_on": "2026-12-24"}, CFG)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["company"], row["location"], row["url"], row["description"], row["comp"], row["closes_on"]),
                         ("Acme Robotics", "Austin, TX", "https://x.test/b", "Build things.", "$150,000 - $180,000", "2026-12-24"))
        details = [detail for _, detail in events(self.conn, job, "edited")]
        self.assertIn("Company: Acme → Acme Robotics", details)
        self.assertIn("Closing date: none → 2026-12-24", details)
        self.assertFalse([d for d in details if d.startswith("Title")], "an unchanged field isn't logged")

    def test_a_new_title_or_place_is_scored_again(self):
        job = self.add(source_key="manual", title="Barista", score=0)
        tracking.edit(self.conn, job, {"title": "Staff Firmware Engineer"}, CFG)
        self.assertGreater(store.get_job(self.conn, job)["score"], 0)

    def test_a_boards_posting_takes_only_what_the_board_left_out(self):
        job = self.add(comp="")
        tracking.edit(self.conn, job, {"comp": "$140k", "closes_on": "2026-12-31"}, CFG)
        tracking.edit(self.conn, job, {"comp": "$145k"}, CFG)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["comp"], row["closes_on"]), ("$145k", "2026-12-31"), "pay you wrote in can be put right")
        for field in ("company", "title", "url", "description", "location"):
            with self.subTest(field), self.assertRaisesRegex(ValueError, "board"):
                tracking.edit(self.conn, job, {field: "Changed"}, CFG)
        stated = self.add(source_id="2", comp="$100k - $120k")
        with self.assertRaisesRegex(ValueError, "board"):
            tracking.edit(self.conn, stated, {"comp": "$1"}, CFG)

    def test_bad_values_are_refused(self):
        job = self.add(source_key="manual")
        other = self.add(source_key="manual", source_id="2", url="https://x.test/taken")
        for fields, said in (({"company": " "}, "Company"), ({"title": "x" * 300}, "Title"), ({"closes_on": "soon"}, "YYYY-MM-DD"),
                             ({"url": "https://x.test/taken"}, f"job {other}"), ({"url": "javascript:alert(1)"}, "web address"),
                             ({"nonsense": "1"}, "can't be changed")):
            with self.subTest(fields), self.assertRaisesRegex(ValueError, said):
                tracking.edit(self.conn, job, fields, CFG)

    def test_your_closing_date_wins_over_the_notes_and_the_posting(self):
        from pyrite import deadline
        info = deadline.for_job("Applications accepted until November 8, 2026.", None, TODAY, closes_on="2026-12-24")
        self.assertEqual((info["deadline"], info["deadline_firm"]), ("2026-12-24", True))

    def test_a_cleared_closing_date_falls_back_to_the_posting(self):
        job = self.add(source_key="manual")
        tracking.edit(self.conn, job, {"closes_on": "2026-12-24"}, CFG)
        tracking.edit(self.conn, job, {"closes_on": ""}, CFG)
        self.assertIsNone(store.get_job(self.conn, job)["closes_on"])


class RemovingAPosting(Dated):
    def test_a_posting_you_added_and_never_sent_goes_with_everything_about_it(self):
        job = self.add(source_key="manual")
        store.log_event(self.conn, job, "found", "Added by you")
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind) VALUES (?, ?, 'triage')", (job, store.now()))
        tracking.remove(self.conn, job)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job,)).fetchone())
        self.assertEqual(events(self.conn, job), [])
        self.assertEqual(self.conn.execute("SELECT job_id FROM claude_runs").fetchone()[0], None, "the run's cost still counts")

    def test_one_added_as_applied_by_mistake_can_go(self):
        job = self.add(source_key="manual", source_id="s", applied_at=store.now(), status="applied")
        tracking.remove(self.conn, job)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job,)).fetchone())

    def test_refused_for_a_boards_posting_and_one_with_a_folder(self):
        cases = ((self.add(source_id="b"), "board"), (self.add(source_key="manual", source_id="f", app_folder="applications/x"), "folder"))
        for job, said in cases:
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                tracking.remove(self.conn, job)


class UndoingAStatus(Dated):
    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)

    def test_undo_puts_back_the_status_and_every_stamp_it_moved(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        before = dict(store.get_job(self.conn, job))
        self.act(job, action="heard_back", kind="rejected")
        self.assertEqual(store.get_job(self.conn, job)["status"], "rejected")
        self.act(job, action="undo")
        after = dict(store.get_job(self.conn, job))
        for field in tracking.UNDO_FIELDS:
            with self.subTest(field):
                self.assertEqual(after[field], before[field])
        kinds = [kind for kind, _ in events(self.conn, job)]
        self.assertNotIn("rejected", kinds, "the undone change leaves the numbers and the work search record")
        self.assertIn("undone", kinds)

    def test_only_the_last_change_and_only_once(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        self.act(job, action="heard_back", kind="reply")
        self.act(job, action="undo")
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            self.act(job, action="undo")

    def test_too_late_to_undo(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        self.act(job, action="status", status="ghosted")
        self.conn.execute("UPDATE jobs SET undo = json_set(undo, '$.at', '2020-01-01T00:00:00+00:00') WHERE id = ?", (job,))
        with self.assertRaisesRegex(ValueError, "too long ago"):
            self.act(job, action="undo")

    def test_a_change_since_makes_the_undo_stale(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        self.act(job, action="heard_back", kind="interview")
        store.set_status(self.conn, job, "offer")  # Such as from a terminal.
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.act(job, action="undo")

    def test_undoing_i_applied_takes_the_sent_copy_it_made_away(self):
        job = self.add(status="ready", app_folder="applications/acme")
        folder = store.ROOT / "applications" / "acme"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            (folder / "resume.md").write_text("# Resume\n", encoding="utf-8")
            with mock.patch.object(store, "IS_EXAMPLE", False):
                self.act(job, action="status", status="applied")
                self.assertTrue((folder / store.SENT_FOLDER).is_dir())
                self.act(job, action="undo")
            row = store.get_job(self.conn, job)
            self.assertEqual((row["status"], row["applied_at"], row["sent_files"] or ""), ("ready", None, ""))
            self.assertFalse((folder / store.SENT_FOLDER).exists())
        finally:
            import shutil
            if (folder / store.SENT_FOLDER).exists():
                store._remove_folder(folder / store.SENT_FOLDER)
            shutil.rmtree(folder)


class BackAStage(Dated):
    def test_a_job_goes_back_to_the_stage_it_came_from(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "interviewing")
        server.apply_action(self.conn, job, {"action": "back_a_stage"}, CFG)
        row = store.get_job(self.conn, job)
        self.assertEqual(row["status"], "applied")
        self.assertIsNone(row["interview_at"])
        self.assertIsNone(row["response_at"])

    def test_without_history_it_goes_to_the_stage_before(self):
        job = self.add(status="offer", applied_at=store.now(), response_at=store.now(), offer_at=store.now())
        server.apply_action(self.conn, job, {"action": "back_a_stage"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["status"], "interviewing")

    def test_only_after_a_reply(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        with self.assertRaisesRegex(ValueError, "back a stage"):
            server.apply_action(self.conn, job, {"action": "back_a_stage"}, CFG)


class FromAnOlderPage(Dated):
    """A page sends the stage it showed with a press. One that would take a job back a stage, bring back one that closed, or
    close it another way, since another window moved it on, is refused. Nothing else is, nor is a request that names no stage."""

    def at(self, *statuses):
        job = self.add(company="Halcyon Instruments", source_id=f"older-{len(self.conn.execute('SELECT id FROM jobs').fetchall())}")
        for status in statuses:
            store.set_status(self.conn, job, status)
        self.conn.commit()
        return job

    def press(self, job, stage, **body):
        server.apply_action(self.conn, job, {**body, **({"stage": stage} if stage else {})}, CFG)

    def as_kept(self, job):
        row = dict(store.get_job(self.conn, job))
        return row, events(self.conn, job)

    LOSES = (
        ("applied", ("applied", "interviewing", "offer"), {"action": "heard_back", "kind": "interview"}, "at Offer"),
        ("applied", ("applied", "responded", "rejected"), {"action": "heard_back", "kind": "reply"}, "rejected"),
        ("responded", ("applied", "responded", "withdrawn"), {"action": "heard_back", "kind": "interview"}, "withdrawn"),
        ("interviewing", ("applied", "interviewing", "ghosted"), {"action": "heard_back", "kind": "offer"}, "ghosted"),
        ("interviewing", ("applied", "interviewing", "offer"), {"action": "back_a_stage"}, "at Offer"),
        ("rejected", ("applied", "rejected", "interviewing"), {"action": "reopen"}, "at Interviewing"),
        ("offer", ("applied", "offer", "accepted"), {"action": "status", "status": "withdrawn"}, "accepted"),
        ("ready", ("applied", "responded"), {"action": "status", "status": "applied"}, "at Replied"),
        ("ready", ("ready", "passed"), {"action": "status", "status": "applied"}, "passed"),
        ("new", ("passed",), {"action": "tailor_next"}, "passed"),
        ("new", ("passed",), {"action": "applied_without_draft"}, "passed"),
        # Closed one way, and pressed closed another way.
        ("applied", ("applied", "rejected"), {"action": "status", "status": "withdrawn"}, "rejected"),
        ("applied", ("applied", "rejected"), {"action": "status", "status": "ghosted"}, "rejected"),
        ("applied", ("applied", "withdrawn"), {"action": "status", "status": "ghosted"}, "withdrawn"),
        ("applied", ("applied", "ghosted"), {"action": "heard_back", "kind": "rejected"}, "ghosted"),
    )

    def test_a_press_that_would_lose_where_it_is_now_changes_nothing(self):
        for stage, now, body, where in self.LOSES:
            with self.subTest(stage=stage, now=now[-1], **body):
                job = self.at(*now)
                kept = self.as_kept(job)
                with self.assertRaises(server.settings.Conflict) as refused:
                    self.press(job, stage, **body)
                self.conn.rollback()
                self.assertEqual(str(refused.exception), f"Halcyon Instruments is {where} now, and this page was older. Nothing was changed.")
                self.assertEqual(self.as_kept(job), kept)

    def test_pressed_on_a_page_that_shows_it_as_it_is_it_goes_through(self):
        for _, now, body, _ in self.LOSES:
            with self.subTest(now=now[-1], **body):
                job = self.at(*now)
                self.press(job, now[-1], **body)
                self.assertNotEqual(store.get_job(self.conn, job)["status"], now[-1])

    def test_a_request_that_names_no_stage_is_done_as_asked(self):
        for _, now, body, _ in self.LOSES:
            with self.subTest(now=now[-1], **body):
                job = self.at(*now)
                self.press(job, None, **body)
                self.assertNotEqual(store.get_job(self.conn, job)["status"], now[-1])

    def test_a_reply_it_wouldnt_log_isnt_said_to_be(self):
        job = self.at("applied", "offer")
        with self.assertRaisesRegex(server.settings.Conflict, "at Offer now"):
            self.press(job, "applied", action="heard_back", kind="reply")
        self.press(job, "offer", action="heard_back", kind="reply")
        self.assertEqual(store.get_job(self.conn, job)["status"], "offer")

    def test_undo_takes_back_the_move_it_was_offered_for_and_no_later_one(self):
        """Undo I applied, in a panel left open, took off the interview another window had logged since."""
        job = self.at("shortlisted")
        applied = server.apply_action(self.conn, job, {"action": "applied_without_draft"}, CFG)["move"]
        heard = server.apply_action(self.conn, job, {"action": "heard_back", "kind": "interview"}, CFG)["move"]
        added = server.apply_action(self.conn, job, {"action": "add_round", "fields": {"at": date.today().isoformat(), "kind": "technical"}}, CFG)["move"]
        self.assertEqual(added, heard)  # The day asked for after Interview goes with it.
        kept = self.as_kept(job)
        with self.assertRaisesRegex(ValueError, "changed since"):
            server.apply_action(self.conn, job, {"action": "undo", "move": applied}, CFG)
        self.assertEqual(self.as_kept(job), kept)
        # Pressed again elsewhere it moves nothing, so there's no move of its own to name.
        self.assertIsNone(server.apply_action(self.conn, job, {"action": "heard_back", "kind": "interview"}, CFG)["move"])
        server.apply_action(self.conn, job, {"action": "undo", "move": heard}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")
        with self.assertRaisesRegex(ValueError, "Say which move"):
            server.apply_action(self.conn, job, {"action": "undo", "move": "1"}, CFG)

    def test_the_undo_of_a_press_that_moved_nothing_takes_back_nothing(self):
        """It took back what another window had done since, as if it had named no move."""
        day = (date.today() - timedelta(days=2)).isoformat()
        for at, press, since in (
                (("applied",), {"action": "heard_back", "kind": "rejected"}, {"action": "reopen"}),
                (("applied",), {"action": "heard_back", "kind": "reply"}, {"action": "heard_back", "kind": "offer"}),
                (("applied",), {"action": "edit", "fields": {"applied_on": day}}, {"action": "heard_back", "kind": "reply"}),
                (("shortlisted",), {"action": "status", "status": "passed"}, {"action": "unpass"}),
                (("shortlisted",), {"action": "posting_gone"}, {"action": "reopen"}), (("passed",), {"action": "tailor_next"}, {"action": "status", "status": "passed"})):
            with self.subTest(press):
                job = self.at(*at)
                first = server.apply_action(self.conn, job, press, CFG)["move"]
                self.assertIsInstance(first, int)
                again = server.apply_action(self.conn, job, press, CFG)["move"]
                self.assertIsNone(again)
                server.apply_action(self.conn, job, since, CFG)
                kept = self.as_kept(job)
                with self.assertRaisesRegex(ValueError, "changed nothing"):
                    server.apply_action(self.conn, job, {"action": "undo", "move": again}, CFG)
                self.assertEqual(self.as_kept(job), kept)
                # An older page and the command line name no move, and take back the last.
                server.apply_action(self.conn, job, {"action": "undo"}, CFG)
                self.assertNotEqual(self.as_kept(job), kept)

    def test_the_undo_of_a_day_put_right_names_itself(self):
        job = self.at("shortlisted")
        server.apply_action(self.conn, job, {"action": "applied_without_draft"}, CFG)
        day = (date.today() - timedelta(days=2)).isoformat()
        move = server.apply_action(self.conn, job, {"action": "edit", "fields": {"applied_on": day}}, CFG)["move"]
        server.apply_action(self.conn, job, {"action": "undo", "move": move}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["applied_day"], date.today().isoformat())

    def test_one_that_loses_nothing_goes_through_from_an_older_page_too(self):
        for stage, now, body, then in (
                ("applied", ("applied", "responded"), {"action": "heard_back", "kind": "interview"}, "interviewing"),
                ("applied", ("applied", "offer"), {"action": "heard_back", "kind": "offer"}, "offer"),
                ("applied", ("applied", "interviewing"), {"action": "heard_back", "kind": "rejected"}, "rejected"),
                ("applied", ("applied", "offer"), {"action": "status", "status": "withdrawn"}, "withdrawn"),
                ("applied", ("applied", "rejected"), {"action": "heard_back", "kind": "rejected"}, "rejected"),
                ("new", ("shortlisted",), {"action": "status", "status": "passed"}, "passed"),
                ("new", ("shortlisted",), {"action": "tailor_next"}, "shortlisted")):
            with self.subTest(stage=stage, now=now[-1], **body):
                job = self.at(*now)
                self.press(job, stage, **body)
                self.assertEqual(store.get_job(self.conn, job)["status"], then)

    def test_undo_takes_it_back_whatever_the_page_shows(self):
        job = self.at("applied")
        self.press(job, "applied", action="heard_back", kind="offer")
        self.press(job, "applied", action="undo")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_a_stage_there_is_none_of_is_refused(self):
        job = self.at("applied")
        for stage in ("soon", 3, None, ["applied"]):
            with self.subTest(stage), self.assertRaisesRegex(ValueError, "stage"):
                server.apply_action(self.conn, job, {"action": "heard_back", "kind": "reply", "stage": stage}, CFG)
            self.conn.rollback()
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")


class UndoingTailorNext(Dated):
    def test_a_draft_moved_up_the_line_goes_back_to_where_it_was(self):
        job = self.add(status="shortlisted", priority=0)
        server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["priority"], 1)
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["priority"], 0)
        self.assertNotIn(store.TAILOR_REQUESTED, [kind for kind, _ in events(self.conn, job)])

    def test_a_button_that_changed_nothing_leaves_nothing_to_undo(self):
        job = self.add()
        server.apply_action(self.conn, job, {"action": "note", "notes": "hi"}, CFG)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            server.apply_action(self.conn, job, {"action": "undo"}, CFG)


class UndoAfterAnotherChange(Dated):
    def test_a_next_step_set_after_the_move_makes_it_stale(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        server.apply_action(self.conn, job, {"action": "heard_back", "kind": "interview"}, CFG)
        server.apply_action(self.conn, job, {"action": "next_action", "text": "Panel", "date": "2026-12-20"}, CFG)
        with self.assertRaisesRegex(ValueError, "changed since"):
            server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["next_action"], "Panel")


class ManyProspectsAtOnce(Dated):
    def setUp(self):
        super().setUp()
        self.jobs = [self.add(source_id=str(n), company="Acme" if n < 3 else "Initech") for n in range(4)]

    def test_pass_on_the_ticked_ones_and_undo_the_lot(self):
        done = server.bulk_action(self.conn, {"action": "pass", "ids": self.jobs[:3]}, CFG)
        self.assertEqual(done["done"], self.jobs[:3])
        self.assertEqual([store.get_job(self.conn, j)["status"] for j in self.jobs], ["passed"] * 3 + ["new"])
        server.bulk_action(self.conn, {"action": "undo", "ids": done["done"]}, CFG)
        self.assertEqual([store.get_job(self.conn, j)["status"] for j in self.jobs], ["new"] * 4)

    def test_tailor_the_ticked_ones(self):
        server.bulk_action(self.conn, {"action": "tailor", "ids": self.jobs[:2]}, CFG)
        rows = [store.get_job(self.conn, j) for j in self.jobs[:2]]
        self.assertEqual({(r["status"], r["priority"]) for r in rows}, {("shortlisted", 1)})

    def test_a_job_already_sent_is_skipped_and_said_why(self):
        store.set_status(self.conn, self.jobs[1], "applied")
        done = server.bulk_action(self.conn, {"action": "pass", "ids": self.jobs[:2]}, CFG)
        self.assertEqual(done["done"], [self.jobs[0]])
        self.assertEqual([s["id"] for s in done["skipped"]], [self.jobs[1]])
        self.assertEqual(store.get_job(self.conn, self.jobs[1])["status"], "applied")

    def test_pass_on_every_posting_from_an_employer(self):
        ready = self.add(source_id="r", company="Acme", status="ready")
        done = server.bulk_action(self.conn, {"action": "pass", "company": "acme"}, CFG)
        self.assertEqual(done["done"], self.jobs[:3])
        self.assertEqual(store.get_job(self.conn, ready)["status"], "ready", "a draft ready to send is yours to pass on by hand")

    def test_an_employer_is_the_one_companies_lists_however_its_spelled(self):
        # Every spelling My companies puts under one name, and no other company that shares a word with it.
        spelled = [self.add(source_id=name, company=name) for name in ("Acme, Inc.", "ACME LLC", "Acmé")]
        other = self.add(source_id="other", company="Acme Health")
        listed = [job["id"] for job in server.build_state(self.conn, CFG)["jobs"] if job["company_key"] == "acme"]
        done = server.bulk_action(self.conn, {"action": "pass", "company": "Acme, Inc."}, CFG)
        self.assertEqual(done["done"], self.jobs[:3] + spelled)
        self.assertEqual(sorted(listed), done["done"])
        self.assertEqual(store.get_job(self.conn, other)["status"], "new")

    def test_bad_requests_are_refused(self):
        for body, said in (({"action": "pass"}, "Tick"), ({"action": "pass", "ids": ["1"]}, "Tick"),
                           ({"action": "shred", "ids": [1]}, "Unknown"), ({"action": "pass", "ids": list(range(1000))}, "at once")):
            with self.subTest(body=str(body)[:40]), self.assertRaisesRegex(ValueError, said):
                server.bulk_action(self.conn, body, CFG)


class StatusForManyFromTheCommandLine(Dated):
    def test_pyrite_status_takes_more_than_one_id(self):
        import contextlib
        import io

        from pyrite import cli
        jobs = [self.add(source_id=str(n)) for n in range(3)]
        self.conn.commit()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["status", *map(str, jobs[:2]), "passed"])
        self.conn.rollback()
        self.assertEqual([store.get_job(self.conn, j)["status"] for j in jobs], ["passed", "passed", "new"])
        self.assertIn(f"{jobs[1]} Acme - Staff Firmware Engineer: passed.", out.getvalue())


class ReviewFindings(Dated):
    """What an adversarial read of the first version found."""

    def test_an_earlier_applications_outcome_is_dated_the_day_it_was_sent(self):
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "applied_on": "2026-03-02", "outcome": "interviewing"})
        row = store.get_job(self.conn, made["id"])
        self.assertEqual((row["response_at"], row["interview_at"], row["status_changed_at"]), ("2026-03-02T12:00:00+00:00",) * 3)

    def test_already_applied_on_a_link_already_tracked_records_it_on_that_job(self):
        # #315: a job you never applied to has no application yet, so this one is it, on the job you have.
        job = self.add(company="Acme", title="Lead", status="ready", url="https://x.test/r")
        made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": "https://x.test/r",
                                                   "applied_on": YESTERDAY, "outcome": "rejected"})
        self.assertEqual((made["id"], made["existing"], made["application"], made["was"]), (job, True, "recorded", "ready"))
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["applied_at"]), ("rejected", f"{YESTERDAY}T12:00:00+00:00"))
        self.assertEqual(made["status"], "rejected")


class ReaddedAsApplied315(Dated):
    """Adding again, as Already applied, a posting that's tracked. It's a new application only once the job was taken
    away entirely, or for the same application to a new posting. Otherwise it's the one application on record, which
    you closed in Pyrite while it was still live, so that one is put back rather than a second recorded."""

    LINK = "https://x.test/jobs/1"

    def readd(self, outcome="", **extra):
        return server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": self.LINK,
                                                   "applied_on": YESTERDAY, "outcome": outcome, **extra})

    def applications(self):
        return self.conn.execute("SELECT COUNT(*) FROM jobs WHERE applied_at IS NOT NULL").fetchone()[0]

    def test_a_withdrawn_application_is_put_back_rather_than_a_second_recorded(self):
        applied = "2026-11-02T12:00:00+00:00"
        job = self.add(company="Acme", title="Lead", url=self.LINK, status="withdrawn", applied_at=applied,
                       closed_out_at=store.now())
        made = self.readd()
        self.assertEqual((made["id"], made["existing"], made["application"], made["was"], made["status"]),
                         (job, True, "moved", "withdrawn", "applied"))
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["applied_at"], row["closed_out_at"]), ("applied", applied, None))
        self.assertEqual(row["next_action"], "Follow up")
        self.assertEqual(self.applications(), 1)
        (_, detail), = events(self.conn, job, "applied")
        self.assertIn("one application", detail)
        # From the job's panel, Undo takes it back, as after any status button.
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["status"], "withdrawn")

    def test_what_came_of_it_moves_the_one_application_dated_the_day_it_was_sent(self):
        applied = "2026-11-02T12:00:00+00:00"
        job = self.add(company="Acme", title="Lead", url=self.LINK, status="ghosted", applied_at=applied)
        made = self.readd("interviewing")
        self.assertEqual((made["application"], made["status"]), ("moved", "interviewing"))
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["applied_at"], row["interview_at"]), ("interviewing", applied, applied))
        self.assertEqual(self.applications(), 1)

    def test_a_live_application_or_an_offer_taken_is_left_as_it_is(self):
        applied = "2026-11-02T12:00:00+00:00"
        for status in ("applied", "interviewing", "accepted"):
            with self.subTest(status):
                job = self.add(source_id=status, company="Acme", title="Lead", url=f"{self.LINK}/{status}",
                               status=status, applied_at=applied)
                before = dict(store.get_job(self.conn, job))
                made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": f"{self.LINK}/{status}",
                                                           "applied_on": YESTERDAY, "outcome": "rejected"})
                self.assertEqual((made["id"], made["application"], made["status"], made["applied_at"]), (job, "kept", status, applied))
                self.assertEqual(dict(store.get_job(self.conn, job)), before)

    def test_the_employers_rejection_stands(self):
        # #371: a rejection came from the employer, not from closing the job in Pyrite, so re-adding it doesn't undo it.
        applied, replied = "2026-11-02T12:00:00+00:00", "2026-12-05T12:00:00+00:00"
        for outcome in ("", "applied", "interviewing"):
            with self.subTest(outcome=outcome):
                job = self.add(source_id=f"r{outcome}", company="Acme", title="Lead", url=f"{self.LINK}/r{outcome}",
                               status="rejected", applied_at=applied, response_at=replied, closed_out_at=replied)
                before = dict(store.get_job(self.conn, job))
                made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": f"{self.LINK}/r{outcome}",
                                                           "applied_on": YESTERDAY, "outcome": outcome})
                self.assertEqual((made["id"], made["application"], made["status"], made["applied_at"]),
                                 (job, "kept", "rejected", applied))
                self.assertEqual(dict(store.get_job(self.conn, job)), before)
        # The toast says the rejection was kept, and where to change it.
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("the employer's rejection on record stands", script)

    def test_the_same_outcome_again_changes_nothing(self):
        job = self.add(company="Acme", title="Lead", url=self.LINK, status="rejected", applied_at="2026-11-02T12:00:00+00:00")
        self.assertEqual(self.readd("rejected")["application"], "kept")
        self.assertEqual(store.get_job(self.conn, job)["status"], "rejected")

    def test_once_the_job_was_taken_away_entirely_it_is_a_new_application(self):
        job = self.add(source_key="manual", source_id="gone", company="Acme", title="Lead", url=self.LINK,
                       status="withdrawn", applied_at="2026-11-02T12:00:00+00:00")
        tracking.remove(self.conn, job)
        made = self.readd()
        self.assertNotIn("existing", made)
        self.assertEqual(store.get_job(self.conn, made["id"])["applied_at"], f"{YESTERDAY}T12:00:00+00:00")
        self.assertEqual(self.applications(), 1)

    def test_the_same_application_to_a_new_posting_is_a_new_application(self):
        job = self.add(company="Acme", title="Lead", url=self.LINK, status="withdrawn", applied_at="2026-11-02T12:00:00+00:00")
        asked = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": "https://x.test/jobs/2",
                                                    "applied_on": YESTERDAY})
        self.assertEqual(asked["same"]["id"], job)
        made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": "https://x.test/jobs/2",
                                                   "applied_on": YESTERDAY, "anyway": True})
        self.assertNotEqual(made["id"], job)
        self.assertEqual(self.applications(), 2)
        self.assertEqual(store.get_job(self.conn, job)["status"], "withdrawn")

    def test_the_same_link_with_a_tracking_parameter_is_the_same_posting(self):
        # #365: a board's link as shared from elsewhere carries ?gh_src= or utm_*, and is still the one posting.
        applied = "2026-11-02T12:00:00+00:00"
        link = "https://boards.greenhouse.io/acme/jobs/4012"
        job = self.add(company="Acme", title="Lead", url=link, status="withdrawn", applied_at=applied)
        for url in (f"{link}?gh_src=linkedin", f"{link}?utm_source=newsletter&utm_medium=email", f"{link}/?lever-source%5B%5D=x",
                    "https://job-boards.greenhouse.io/acme/jobs/4012?gh_src=1a2b", f"{link}?UTM_Campaign=fall&fbclid=abc"):
            with self.subTest(url):
                self.assertEqual(postings.tracked_by_url(self.conn, url)["id"], job)
        made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": f"{link}?gh_src=linkedin",
                                                   "applied_on": YESTERDAY, "anyway": True})
        self.assertEqual((made["id"], made["application"], made["status"]), (job, "moved", "applied"))
        self.assertEqual(self.applications(), 1)

    def test_a_workday_link_from_linkedin_or_without_its_locale_is_the_same_posting(self):
        # #391: Workday tags a link it was reached by with ?source= or ?src=, and serves it with or without /en-US.
        link = "https://acme.wd5.myworkdayjobs.com/en-US/External/job/Austin-TX/Firmware-Engineer_R12345"
        job = self.add(company="Acme", title="Firmware Engineer", url=link, status="applied")
        bare = "https://acme.wd5.myworkdayjobs.com/External/job/Austin-TX/Firmware-Engineer_R12345"
        for url in (f"{link}?source=LinkedIn", f"{link}?src=JB-10060", bare, f"{bare}?source=LinkedIn",
                    "https://acme.wd5.myworkdayjobs.com/de-DE/External/job/Austin-TX/Firmware-Engineer_R12345",
                    "https://ACME.wd5.myworkdayjobs.com/en-us/External/job/Austin-TX/Firmware-Engineer_R12345/"):
            with self.subTest(url):
                self.assertEqual(postings.tracked_by_url(self.conn, url)["id"], job)
        # Stored without the locale, it's found with one too. Another posting, or ?source= elsewhere, is still told apart.
        other = self.add(source_id="w2", company="Acme", title="Lead", url=f"{bare[:-6]}R99999", status="applied")
        self.assertEqual(postings.tracked_by_url(self.conn, f"{link[:-6]}R99999?source=LinkedIn")["id"], other)
        self.assertIsNone(postings.tracked_by_url(self.conn, f"{link[:-6]}R55555"))
        self.add(source_id="w3", url="https://jobs.example.com/view?source=7")
        self.assertIsNone(postings.tracked_by_url(self.conn, "https://jobs.example.com/view?source=8"))

    WORKDAY = "https://brightwater.wd1.myworkdayjobs.com/careers/job/Madison-WI/Controls-Lead_R-1001"
    LEVER = "https://jobs.lever.co/brightwater/6d1c2f0e-1111-4a4a-9b9b-000000000001"
    ASHBY = "https://jobs.ashbyhq.com/Brightwater%20Motion/6d1c2f0e-2222-4a4a-9b9b-000000000002"

    def test_a_postings_apply_page_is_the_same_posting_in_either_order(self):
        # #866: added again from the address bar while applying, a job became a second application.
        for number, (posting, apply) in enumerate((
                (self.WORKDAY, f"{self.WORKDAY}/apply"), (self.WORKDAY, f"{self.WORKDAY}/apply/applyManually?source=LinkedIn"),
                (self.WORKDAY, f"{self.WORKDAY.replace('/careers/', '/en-US/careers/')}/apply/autofillWithResume/"),
                ("https://wd1.myworkdaysite.com/recruiting/brightwater/careers/job/Madison-WI/Controls-Lead_R-1001",
                 "https://wd1.myworkdaysite.com/en-US/recruiting/brightwater/careers/job/Madison-WI/Controls-Lead_R-1001/apply"),
                (self.LEVER, f"{self.LEVER}/apply"), (self.LEVER, f"{self.LEVER}/apply/?lever-source=LinkedIn"),
                (self.LEVER.replace("jobs.", "jobs.eu."), f"{self.LEVER.replace('jobs.', 'jobs.eu.')}/apply"),
                (self.ASHBY, f"{self.ASHBY}/application"), (self.ASHBY, f"{self.ASHBY}/application?utm_source=x"))):
            for first, second in ((posting, apply), (apply, posting)):
                with self.subTest(first=first, second=second):
                    self.conn.executescript("DELETE FROM events; DELETE FROM jobs")
                    job = self.add(source_id=f"p{number}", company="Brightwater Motion", title="Controls Lead", url=first)
                    made = server.add_posting(self.conn, CFG, {"company": "Brightwater Motion, Inc.", "title": "Controls Lead", "url": second})
                    self.assertEqual((made["id"], made.get("existing")), (job, True))

    def test_only_an_apply_page_is_taken_for_its_posting(self):
        other = self.WORKDAY.replace("Controls-Lead_R-1001", "Learn-to-Apply_R-1002")
        for number, (one, two) in enumerate((
                (self.WORKDAY, other), (f"{self.WORKDAY}/apply", f"{other}/apply"), (self.LEVER, f"{self.LEVER[:-1]}9/apply"),
                (self.ASHBY, f"{self.ASHBY[:-1]}9/application"),
                # A title, a place or a board of that name is no apply page, and nor is another site's.
                (other, other.removesuffix("-Apply_R-1002")), ("https://jobs.lever.co/apply", "https://jobs.lever.co"),
                (self.WORKDAY.replace("Madison-WI", "apply"), self.WORKDAY.rsplit("/", 2)[0]),
                ("https://jobs.lever.co/apply/6d1c2f0e", "https://jobs.lever.co/6d1c2f0e"), (self.LEVER, f"{self.LEVER}/application"),
                ("https://jobs.example.com/roles/7", "https://jobs.example.com/roles/7/apply"),
                ("https://evil.example/jobs.lever.co/brightwater/7", "https://evil.example/jobs.lever.co/brightwater/7/apply"))):
            with self.subTest(one=one, two=two):
                self.conn.execute("DELETE FROM jobs")
                self.add(source_id=f"d{number}", url=one)
                self.assertIsNone(postings.tracked_by_url(self.conn, two))

    def test_a_parameter_that_names_the_posting_still_tells_two_apart(self):
        # A careers page that shows a board's posting by ?gh_jid=, or any other parameter, is another posting per value.
        first = self.add(source_id="a", url="https://careers.acme.example/jobs?gh_jid=101&utm_source=x")
        self.add(source_id="b", url="https://careers.acme.example/jobs?gh_jid=202")
        self.assertEqual(postings.tracked_by_url(self.conn, "https://careers.acme.example/jobs?gh_jid=101")["id"], first)
        self.assertIsNone(postings.tracked_by_url(self.conn, "https://careers.acme.example/jobs?gh_jid=303"))
        self.assertIsNone(postings.tracked_by_url(self.conn, "https://careers.acme.example/jobs"))
        # The order the parameters come in doesn't make it another posting.
        two = self.add(source_id="c", url="https://jobs.example.com/view?team=hw&id=9")
        self.assertEqual(postings.tracked_by_url(self.conn, "https://jobs.example.com/view?id=9&team=hw")["id"], two)

    def test_without_a_day_applied_a_tracked_posting_is_only_opened(self):
        job = self.add(company="Acme", title="Lead", url=self.LINK, status="withdrawn", applied_at="2026-11-02T12:00:00+00:00")
        made = server.add_posting(self.conn, CFG, {"company": "Acme", "title": "Lead", "url": self.LINK})
        self.assertEqual((made["id"], made["existing"], made.get("application")), (job, True, None))
        self.assertEqual(store.get_job(self.conn, job)["status"], "withdrawn")

    def test_undo_of_i_applied_keeps_a_sent_copy_made_by_hand(self):
        job = self.add(status="ready", app_folder="applications/hand")
        folder = store.ROOT / "applications" / "hand"
        (folder / store.SENT_FOLDER).mkdir(parents=True, exist_ok=True)
        try:
            (folder / "resume.md").write_text("# Resume\n", encoding="utf-8")
            (folder / store.SENT_FOLDER / "as-sent.pdf").write_bytes(b"%PDF-1.4")
            # Whichever you say was sent, since the PDF isn't the draft's (#673).
            for keep, kept in (("draft", "resume.md"), ("sent", "as-sent.pdf")):
                with self.subTest(keep), mock.patch.object(store, "IS_EXAMPLE", False):
                    server.apply_action(self.conn, job, {"action": "status", "status": "applied", "keep": keep}, CFG)
                    self.assertEqual([p.name for p in (folder / store.SENT_FOLDER).iterdir()], [kept])
                    server.apply_action(self.conn, job, {"action": "undo"}, CFG)
                    self.assertEqual([p.name for p in (folder / store.SENT_FOLDER).iterdir()], ["as-sent.pdf"])
        finally:
            import shutil
            store._remove_folder(folder / store.SENT_FOLDER)
            shutil.rmtree(folder)

    def test_a_page_from_before_a_job_was_sent_cant_pass_on_it_or_tailor_it(self):
        # A tab up to a minute old still has the buttons of the draft it was. A sent one passed on is brought up by nothing.
        job = self.add(status="ready")
        self.enterContext(mock.patch.object(store, "IS_EXAMPLE", False))
        server.apply_action(self.conn, job, {"action": "status", "status": "applied"}, CFG)
        before = dict(store.get_job(self.conn, job))
        self.assertTrue(before["next_action_date"])
        day = store.day_applied(before)
        for body, said in (({"action": "status", "status": "passed"}, f"This one was sent on {day}, so it can't be passed. Withdraw takes it"),
                           ({"action": "tailor_next"}, f"This one was sent on {day}, so it can't be tailored again.")):
            with self.subTest(body), self.assertRaisesRegex(ValueError, said):
                server.apply_action(self.conn, job, body, CFG)
            self.assertEqual(dict(store.get_job(self.conn, job)), before)
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)  # What I applied left to undo is still there.
        server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["status"], "passed")

    def test_undo_pass_can_itself_be_undone(self):
        job = self.add()
        server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        server.apply_action(self.conn, job, {"action": "unpass"}, CFG)
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["status"], "passed")

    def test_a_button_that_changed_nothing_leaves_the_older_undo_as_it_was(self):
        # The change before it is still the last one, so Undo takes that back, and only that (#302).
        job = self.add(status="shortlisted", priority=0)
        server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)
        kept = store.get_job(self.conn, job)["undo"]
        server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["undo"], kept)
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["priority"], 0)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            server.apply_action(self.conn, job, {"action": "undo"}, CFG)

    def test_back_a_stage_keeps_a_next_step_you_wrote(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "responded")
        self.conn.execute("UPDATE jobs SET next_action = 'Send portfolio', next_action_date = '2026-12-30' WHERE id = ?", (job,))
        tracking.back_a_stage(self.conn, job)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["next_action"], row["next_action_date"]), ("applied", "Send portfolio", "2026-12-30"))

    def test_an_application_with_rounds_cant_be_unsent(self):
        from pyrite import interviews
        job = self.add(status="ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "applied"}, CFG)
        interviews.add_person(self.conn, job, {"name": "Ana", "email": "ana@example.com"})
        with self.assertRaisesRegex(ValueError, "rounds or people"):
            server.apply_action(self.conn, job, {"action": "undo"}, CFG)


class SeveralOpeningsAtOneLink(Dated):
    """A small employer's careers page, a search page, and a site that names its postings after the "#" hold several
    openings at what is one link. A posting with another company or title there was taken for the first one added."""

    CAREERS = "https://brightwater.example/careers"
    SEARCH = "https://www.google.com/search?q=controls+jobs&ibp=htl;jobs#htidocid="

    def ask(self, company, title, url, **extra):
        return server.add_posting(self.conn, CFG, {"company": company, "title": title, "url": url, **extra})

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    def test_another_company_or_title_at_a_tracked_link_asks_and_records_nothing(self):
        for first, second in (
                (("Brightwater Motion", "Firmware Engineer", self.CAREERS), ("Brightwater Motion", "Test Technician", self.CAREERS)),
                (("Offcut Tools", "Controls Engineer", f"{self.SEARCH}AAA1"), ("Tern Avionics", "Systems Engineer", f"{self.SEARCH}BBB2")),
                (("Quillmesh", "Buyer", "https://quill.example/jobs/#/job/42"), ("Quillmesh", "Planner", "https://quill.example/jobs/#/job/43"))):
            with self.subTest(second=second):
                self.conn.executescript("DELETE FROM events; DELETE FROM jobs; DELETE FROM meta")
                job = self.ask(*first)["id"]
                before = dict(store.get_job(self.conn, job))
                asked = self.ask(*second, applied_on=YESTERDAY)
                self.assertEqual(asked, {"same": {"id": job, "company": first[0], "title": first[1], "status": "new", "at_link": True}})
                self.assertEqual((dict(store.get_job(self.conn, job)), self.count()), (before, 1))
                added = self.ask(*second, applied_on=YESTERDAY, anyway=True)["id"]
                self.assertEqual((dict(store.get_job(self.conn, job)), self.count()), (before, 2))
                row = store.get_job(self.conn, added)
                self.assertEqual((row["company"], row["title"], row["status"]), (*second[:2], "applied"))
                self.assertIn(f"beside job {job}, which has the same link", events(self.conn, added, "found")[0][1])

    def test_what_is_asked_names_the_job(self):
        job = self.ask("Offcut Tools", "Controls Engineer", f"{self.SEARCH}AAA1")["id"]
        with self.assertRaises(postings.SameRole) as asked:
            server.add_manual_job(self.conn, CFG, "Tern Avionics", "Systems Engineer", f"{self.SEARCH}BBB2")
        self.assertEqual(str(asked.exception), f"You already have Offcut Tools: Controls Engineer at this link, as job {job} (Prospect). "
                         "This may be the same job under another name, or another opening on the same page.")

    def test_each_of_several_at_one_link_is_found_by_its_own_company_and_title(self):
        first = self.ask("Brightwater Motion", "Firmware Engineer", self.CAREERS)["id"]
        second = self.ask("Brightwater Motion", "Test Technician", self.CAREERS, anyway=True)["id"]
        for company, title, job in (("Brightwater Motion", "Firmware Engineer", first), ("Brightwater Motion, Inc.", "test technician", second)):
            for anyway in (False, True):
                with self.subTest(title=title, anyway=anyway):
                    made = self.ask(company, title, f"{self.CAREERS}/?utm_source=x", anyway=anyway)
                    self.assertEqual((made["id"], made.get("existing")), (job, True))
        made = self.ask("Brightwater Motion", "Test Technician", self.CAREERS, applied_on=YESTERDAY)
        self.assertEqual((made["id"], made["application"]), (second, "recorded"))
        self.assertEqual((store.get_job(self.conn, first)["status"], self.count()), ("new", 2))

    def test_another_spelling_of_the_same_job_is_that_job(self):
        job = self.ask("Contoso, Inc.", "Senior Controls Engineer", "https://contoso.example/jobs/7")["id"]
        for company, title in (("Contoso", "Sr. Controls Engineer"), ("CONTOSO LLC", "Senior Controls Engineer")):
            with self.subTest(company=company, title=title):
                self.assertEqual(self.ask(company, title, "https://contoso.example/jobs/7"), {"id": job, "existing": True, "status": "new"})

    def test_a_job_at_another_link_with_that_company_and_title_is_the_one_asked_about(self):
        self.ask("Brightwater Motion", "Firmware Engineer", self.CAREERS)
        elsewhere = self.ask("Brightwater Motion", "Test Technician", "https://jobs.example.com/view/3")["id"]
        same = self.ask("Brightwater Motion", "Test Technician", self.CAREERS)["same"]
        self.assertEqual((same["id"], "at_link" in same), (elsewhere, False))

    def test_two_sent_from_one_page_are_not_asked_about_as_one_application(self):
        # You said they were two openings when the second was added.
        first = self.ask("Brightwater Motion", "Firmware Engineer", self.CAREERS, applied_on=YESTERDAY)["id"]
        self.ask("Brightwater Motion", "Test Technician", self.CAREERS, applied_on=YESTERDAY, anyway=True)
        self.ask("Brightwater Motion", "Buyer", self.CAREERS, applied_on=YESTERDAY, anyway=True)
        self.assertEqual(recorded_twice.pairs(self.conn), [])
        # Two that Pyrite's boards or an older version put there still are.
        other = self.add(source_id="old", company="Brightwater Motion", title="Firmware Eng", url=self.CAREERS, status="applied", applied_at=store.now())
        self.assertIn([first, other], [pair["jobs"] for pair in recorded_twice.pairs(self.conn)])

    def test_one_your_filters_left_out_comes_back_only_as_itself(self):
        job = self.ask("Brightwater Motion", "Firmware Engineer", self.CAREERS)["id"]
        self.conn.execute("UPDATE jobs SET status = 'skipped', left_out = 'location' WHERE id = ?", (job,))
        self.assertEqual(self.ask("Brightwater Motion", "Test Technician", self.CAREERS)["same"]["id"], job)
        self.assertEqual(store.get_job(self.conn, job)["left_out"], "location")
        self.assertEqual(self.ask("Brightwater Motion", "Firmware Engineer", self.CAREERS)["id"], job)
        self.assertIsNone(store.get_job(self.conn, job)["left_out"])


class IntegrationFindings(Dated):
    """What the review of the combined main found."""

    def test_a_removed_jobs_number_is_never_given_to_the_next_one(self):
        job = self.add(source_key="manual", source_id="gone")
        tracking.remove(self.conn, job)
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead"})
        self.assertGreater(made["id"], job)

    def test_a_prospect_a_rescore_drops_doesnt_give_its_number_away_either(self):
        job = self.add(source_key="manual", source_id="top")
        store.forget_job(self.conn, job)
        made = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead"})
        self.assertGreater(made["id"], job)

    def test_the_number_is_worked_out_in_the_insert_from_what_is_in_the_database(self):
        import sqlite3
        self.conn.commit()
        other = sqlite3.connect(Path(self.tmp.name) / "t.db")
        try:
            ts = store.now()
            sql = (f"INSERT INTO jobs (id, source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at) "
                   f"VALUES ({store.NEW_JOB_ID}, 'manual', ?, 'A', 'B', ?, ?, 'new', ?)")
            first = self.conn.execute(sql, ("x", ts, ts, ts)).lastrowid
            self.conn.commit()
            second = other.execute(sql, ("y", ts, ts, ts)).lastrowid
            other.commit()
        finally:
            other.close()
        self.assertEqual(second, first + 1)

    def test_removing_a_job_takes_its_activities_off_the_taken_off_list(self):
        job = self.add(source_key="manual", source_id="gone", applied_at=store.now(), status="applied")
        store.log_outreach(self.conn, job, to="the recruiter")
        outreach = self.conn.execute("SELECT id FROM events WHERE job_id = ? AND kind = ?", (job, store.REACHED_OUT)).fetchone()[0]
        other = self.add(source_key="manual", source_id="kept")
        for name in (f"applied-{job}", f"interview-{job}", f"outreach-{outreach}", f"applied-{other}"):
            self.conn.execute("INSERT INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)", (name, "2026-12-01", store.now()))
        tracking.remove(self.conn, job)
        left = [r[0] for r in self.conn.execute("SELECT activity FROM work_search_off")]
        self.assertEqual(left, [f"applied-{other}"])

    def test_a_later_outreach_isnt_hidden_by_a_removed_jobs_taken_off_one(self):
        # Event numbers are given again once the last is deleted, so a row left behind would take off the next outreach.
        from pyrite import worksearch
        gone = self.add(source_key="manual", source_id="gone", applied_at=store.now(), status="applied")
        kept = self.add(source_key="manual", source_id="kept", applied_at=store.now(), status="applied")
        store.log_outreach(self.conn, gone, to="the recruiter")
        event = self.conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        day = datetime.now().astimezone().date().isoformat()
        self.conn.execute("INSERT INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)", (f"outreach-{event}", day, store.now()))
        tracking.remove(self.conn, gone)
        store.log_outreach(self.conn, kept, to="the hiring manager")
        later = self.conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        self.assertIn(f"outreach-{later}", [item["id"] for item in worksearch.activities(self.conn)])

    def test_undos_timeline_line_uses_the_dashboards_names(self):
        job = self.add(status="applied", applied_at=store.now())
        server.apply_action(self.conn, job, {"action": "status", "status": "ghosted"}, CFG)
        server.apply_action(self.conn, job, {"action": "undo"}, CFG)
        (_, detail), = events(self.conn, job, "undone")
        self.assertEqual(detail, "Undid the move to Ghosted, back to Waiting to hear")

    def test_the_timeline_lists_by_date_newest_first(self):
        job = self.add(status="new")
        tracking.record_applied(self.conn, job, "2026-03-02", "", follow_up_days=7)
        store.log_event(self.conn, job, "note", "Later")
        self.conn.execute("UPDATE events SET ts = '2026-01-01T09:00:00+00:00' WHERE job_id = ? AND kind = 'note'", (job,))
        kinds = [e["kind"] for e in server.job_detail(self.conn, job, CFG)["events"]]
        self.assertLess(kinds.index("applied"), kinds.index("note"))


class StatusFromTheCommandLineAgain(Dated):
    def status(self, *argv):
        import contextlib
        import io

        from pyrite import cli
        self.conn.commit()
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                cli.main(["status", *argv])
            except SystemExit as stop:
                code = stop.code if isinstance(stop.code, int) else 1
                err.write(str(stop.code))
        self.conn.rollback()
        return code, out.getvalue() + err.getvalue()

    def test_a_status_a_job_already_has_is_said_and_changes_nothing(self):
        job = self.add(status="responded", applied_at=store.now(), response_at="2026-12-01T12:00:00+00:00")
        code, said = self.status(str(job), "replied")
        self.assertEqual(code, 0)
        self.assertIn("already replied", said)
        row = store.get_job(self.conn, job)
        self.assertEqual(row["response_at"], "2026-12-01T12:00:00+00:00")
        self.assertEqual(events(self.conn, job, "responded"), [])

    def test_a_sent_job_cant_be_passed_and_is_pointed_at_withdrawn(self):
        job = self.add(status="applied", applied_at=store.now())
        code, said = self.status(str(job), "passed")
        self.assertNotEqual(code, 0)
        self.assertIn("withdrawn", said)
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_a_sent_job_already_passed_is_said_as_such(self):
        job = self.add(status="passed", applied_at=store.now())
        code, said = self.status(str(job), "passed")
        self.assertEqual(code, 0)
        self.assertIn("already passed", said)

    def test_a_note_with_no_move_says_it_wasnt_saved(self):
        job = self.add(status="applied", applied_at=store.now())
        code, said = self.status(str(job), "applied", "--note", "Called them")
        self.assertIn("wasn't saved", said)


class JobActionFindings(Dated):
    """What the QA pass of 2026-12-11 found in the job actions (#302)."""

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)

    def test_setting_the_status_a_job_already_has_changes_nothing(self):
        job = self.add(status="ready")
        self.act(job, action="status", status="applied")
        before = store.get_job(self.conn, job)
        self.conn.execute("UPDATE jobs SET next_action_date = '2026-01-01' WHERE id = ?", (job,))
        # A stale second tab's I applied, and the same reply logged twice.
        self.act(job, action="status", status="applied", note="Again")
        self.assertEqual(len(events(self.conn, job, "applied")), 1)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["applied_at"], row["status_changed_at"], row["next_action_date"]),
                         ("applied", before["applied_at"], before["status_changed_at"], "2026-01-01"))
        self.act(job, action="heard_back", kind="interview")
        self.act(job, action="heard_back", kind="interview")
        self.assertEqual(len(events(self.conn, job, "interviewing")), 1)

    def test_a_posting_added_again_without_a_link_says_its_already_tracked(self):
        first = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead"})
        again = server.add_posting(self.conn, CFG, {"company": "Initech", "title": "Lead", "applied_on": YESTERDAY})
        self.assertEqual({key: again[key] for key in ("id", "existing", "application", "was")},
                         {"id": first["id"], "existing": True, "application": "recorded", "was": "new"})
        # As for one at a link already tracked, the application goes on the job you have, not a second job (#315).
        self.assertEqual(store.get_job(self.conn, first["id"])["applied_at"], f"{YESTERDAY}T12:00:00+00:00")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs WHERE company = 'Initech'").fetchone()[0], 1)

    def test_a_press_that_changes_nothing_leaves_undo_for_the_one_that_did(self):
        # A stale second tab's I applied changes nothing, so the first tab's Undo still takes its own back.
        job = self.add(status="ready")
        self.act(job, action="status", status="applied")
        self.act(job, action="status", status="applied")
        self.act(job, action="undo")
        self.assertEqual(store.get_job(self.conn, job)["status"], "ready")
        # An Undo refused after all says why where it was pressed, not only behind the status line.
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("toast(`Couldn't undo that: ${err.message}`);", script)

    def test_an_action_that_isnt_text_is_refused(self):
        job = self.add()
        for action in (["pass"], {"a": 1}, 3, None):
            with self.assertRaisesRegex(ValueError, "Unknown action"):
                self.act(job, action=action)
