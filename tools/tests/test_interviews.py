"""After the reply (#166): interview rounds with their day, kind and who, notes after each, the people on a job and
reply detection by their addresses, a calendar file for a round or a next step, and pausing the daily runs."""
import contextlib
import io
import json
import threading
import unittest.mock as mock
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import support
from support import CFG, Base, ClaudeRun, OnThePage

from pyrite import cli, inbox, interviews, mail, server, store, tracking, worksearch

assert support  # imported first, for the throwaway workspace

TODAY = date.today()
SOON = (TODAY + timedelta(days=3)).isoformat()
LATER = (TODAY + timedelta(days=10)).isoformat()


class Dated(Base):
    """Reads today again before each test, so a run that crosses midnight doesn't test against yesterday."""

    def setUp(self):
        global TODAY, SOON, LATER
        TODAY = date.today()
        SOON = (TODAY + timedelta(days=3)).isoformat()
        LATER = (TODAY + timedelta(days=10)).isoformat()
        super().setUp()


class Interviewing(Dated):
    """A job at interviews. Holds no tests of its own."""

    def setUp(self):
        super().setUp()
        self.job = self.add()
        store.set_status(self.conn, self.job, "applied")
        store.set_status(self.conn, self.job, "interviewing")

    def round(self, **kw):
        fields = {"at": f"{SOON}T14:30", "kind": "phone_screen", "with_whom": "Dana, the recruiter", **kw}
        return interviews.add_round(self.conn, self.job, fields)


class Rounds(Interviewing):
    def test_a_round_keeps_its_day_time_kind_and_who(self):
        rid = self.round()
        (found,) = interviews.rounds(self.conn, self.job)
        self.assertEqual((found["id"], found["at"], found["kind"], found["with_whom"]), (rid, f"{SOON}T14:30", "phone_screen", "Dana, the recruiter"))

    def test_the_next_round_becomes_the_next_step_unless_you_wrote_your_own(self):
        self.round(at=f"{LATER}T09:00", kind="onsite", with_whom="")
        self.round()
        row = store.get_job(self.conn, self.job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Phone screen with Dana, the recruiter, 2:30 PM", SOON))
        self.conn.execute("UPDATE jobs SET next_action = 'Send references' WHERE id = ?", (self.job,))
        self.round(at=f"{(TODAY + timedelta(days=1)).isoformat()}T10:00", kind="technical")
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "Send references")

    def test_once_a_round_is_past_the_next_one_takes_its_place(self):
        first = self.round()
        self.round(at=f"{LATER}T09:00", kind="onsite", with_whom="")
        self.conn.execute("UPDATE rounds SET at = ? WHERE id = ?", ((TODAY - timedelta(days=1)).isoformat() + "T10:00", first))
        interviews.sync_next_step(self.conn, self.job)
        self.assertEqual(store.get_job(self.conn, self.job)["next_action_date"], LATER)

    def test_notes_after_a_round_are_kept_and_a_round_can_go(self):
        rid = self.round()
        interviews.update_round(self.conn, self.job, rid, {"notes": "Asked about RTOS scheduling. Went well."})
        self.assertEqual(interviews.rounds(self.conn, self.job)[0]["notes"], "Asked about RTOS scheduling. Went well.")
        interviews.delete_round(self.conn, self.job, rid)
        self.assertEqual(interviews.rounds(self.conn, self.job), [])
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "", "the step it set goes with it")

    def test_bad_rounds_are_refused(self):
        for fields, said in (({"at": "tomorrow"}, "YYYY-MM-DD"), ({"at": f"{SOON}T25:00"}, "YYYY-MM-DD"),
                             ({"kind": "brunch"}, "kind"), ({"with_whom": "x" * 301}, "300"), ({"notes": "x" * 6000}, "5,000")):
            with self.subTest(fields=str(fields)[:30]), self.assertRaisesRegex(ValueError, said):
                self.round(**fields)
        other = self.add(source_id="2")
        with self.assertRaisesRegex(ValueError, "sent"):
            interviews.add_round(self.conn, other, {"at": SOON, "kind": "other"})

    def test_a_mistyped_year_is_refused_and_a_round_it_was_sent_before_isnt(self):
        rid, this = self.round(), TODAY.year

        def add(at):
            server.apply_action(self.conn, self.job, {"action": "add_round", "fields": {"at": at, "kind": "onsite"}}, CFG)

        def move(at, **more):
            server.apply_action(self.conn, self.job, {"action": "update_round", "id": rid, "fields": {"at": at, **more}}, CFG)
        for year in (207, 1926, this - 3, this + 3, 2072):
            for press in (add, move):
                with self.subTest(year=year, press=press.__name__), self.assertRaisesRegex(ValueError, f"The round's year, {year:04}, isn't within 2 years"):
                    press(f"{year:04}-06-15")
        self.assertEqual([row["at"] for row in interviews.rounds(self.conn, self.job)], [f"{SOON}T14:30"])
        for year in (this - 2, this + 2):
            with self.subTest(year=year):
                add(f"{year}-06-15")
        # An earlier application, put on record with its interview, and a round kept from before the years were held to.
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (f"{this - 4}-05-01T12:00:00+00:00", f"{this - 4}-05-01", self.job))
        add(f"{this - 4}-06-15")
        self.conn.execute("UPDATE rounds SET at = '2072-06-15' WHERE id = ?", (rid,))
        move("2072-06-15T09:00", notes="Went well.")
        self.assertEqual(interviews.rounds(self.conn, self.job)[-1]["notes"], "Went well.")
        move(SOON)
        self.assertNotIn("2072", str([row["at"] for row in interviews.rounds(self.conn, self.job)]))

    def test_a_round_of_another_job_cant_be_changed_through_this_one(self):
        rid = self.round()
        other = self.add(source_id="2", applied_at=store.now(), status="applied")
        with self.assertRaisesRegex(ValueError, "No such round"):
            interviews.update_round(self.conn, other, rid, {"notes": "x"})

    def test_a_round_with_only_a_day_is_all_day(self):
        self.round(at=SOON, with_whom="")
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "Phone screen")

    def test_the_prep_brief_for_the_same_employer_gets_earlier_rounds_notes(self):
        rid = self.round()
        interviews.update_round(self.conn, self.job, rid, {"notes": "They asked about CAN bus."})
        later = self.add(source_id="3", company="Acme", applied_at=store.now(), status="responded")
        text = interviews.earlier_rounds_text(self.conn, store.get_job(self.conn, later))
        self.assertIn("They asked about CAN bus.", text)
        self.assertEqual(interviews.earlier_rounds_text(self.conn, store.get_job(self.conn, self.add(source_id="4", company="Initech"))), "")

    def test_the_prep_brief_gets_notes_kept_under_another_spelling_of_the_employer(self):
        rid = self.round()
        interviews.update_round(self.conn, self.job, rid, {"notes": "They asked about CAN bus."})
        for company, given in (("ACME, Inc.", True), ("Acmé LLC", True), ("Acme Health", False)):
            with self.subTest(company):
                later = self.add(source_id=company, company=company, applied_at=store.now(), status="responded")
                text = interviews.earlier_rounds_text(self.conn, store.get_job(self.conn, later))
                self.assertEqual("They asked about CAN bus." in text, given)


class TakenOffAndPutBack(Interviewing):
    """Remove on a round sits beside Edit notes, so it can be undone, with everything that went with it (#677)."""

    def as_it_is(self):
        """What a round is part of: the job's rounds, its next step, the days off the work search record, the timeline."""
        row = store.get_job(self.conn, self.job)
        off = [tuple(r) for r in self.conn.execute("SELECT activity, day FROM work_search_off ORDER BY activity")]
        timeline = [tuple(r) for r in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (self.job,))]
        return interviews.rounds(self.conn, self.job), (row["next_action"], row["next_action_date"]), off, timeline

    def off(self, rid, day):
        self.conn.execute("INSERT INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)", (f"round-{rid}", day, store.now()))

    def act(self, **body):
        server.apply_action(self.conn, self.job, body, CFG)

    def test_undo_brings_back_all_of_it(self):
        past = (TODAY - timedelta(days=4)).isoformat()
        other = self.round(at=f"{past}T09:00", kind="technical", with_whom="", notes="Whiteboard.")
        over = self.round(at=f"{past}T14:00", notes="Asked about RTOS scheduling.\nWent well.")
        self.round(at=f"{LATER}T09:00", kind="onsite", with_whom="")
        soon = self.round(notes="Bring the rig.")
        self.off(over, past)
        for rid in (over, soon, other):
            with self.subTest(rid):
                before = self.as_it_is()
                self.act(action="delete_round", id=rid)
                self.assertNotEqual(self.as_it_is()[0], before[0])
                self.act(action="undo_round", id=rid)
                self.assertEqual(self.as_it_is(), before)

    def test_a_follow_up_it_took_the_place_of_comes_back_too(self):
        self.round()
        self.conn.execute("UPDATE jobs SET next_action = 'Send references', next_action_date = ? WHERE id = ?", (LATER, self.job))
        rid = self.round(at=f"{(TODAY + timedelta(days=1)).isoformat()}T10:00")
        before = self.as_it_is()
        self.act(action="delete_round", id=rid)
        self.conn.execute("UPDATE jobs SET next_action = 'Call Dana', next_action_date = ? WHERE id = ?", (SOON, self.job))
        self.act(action="undo_round", id=rid)
        self.assertEqual(self.as_it_is()[1], ("Call Dana", SOON), "a step you wrote since stays")
        self.assertEqual(self.as_it_is()[0], before[0])

    def step(self):
        row = store.get_job(self.conn, self.job)
        return row["next_action"], row["next_action_date"]

    def test_the_follow_up_reminder_a_round_stood_in_for_is_back_without_it(self):
        """A round booked on a job still waiting to hear took the reminder's place, and left none when it went (#908)."""
        store.set_status(self.conn, self.job, "applied")
        reminder = self.step()
        self.assertEqual(reminder[0], "Follow up")
        first, second = self.round(), self.round(at=f"{LATER}T09:00")
        self.act(action="delete_round", id=first)
        self.assertEqual(self.step()[1], LATER)
        self.act(action="delete_round", id=second)
        self.assertEqual(self.step(), reminder)
        self.act(action="undo_round", id=second)
        self.assertEqual(self.step()[1], LATER)
        self.act(action="delete_round", id=second)
        self.assertEqual(self.step(), reminder)

    def test_no_reminder_comes_back_that_wasnt_there(self):
        store.set_status(self.conn, self.job, "applied")
        self.act(action="delete_round", id=self.round())
        self.assertEqual(self.step()[0], "Follow up")
        self.act(action="next_action", text="", date="")
        self.act(action="delete_round", id=self.round())
        self.assertEqual(self.step(), ("", None), "cleared by you before the round")
        # Once they've answered, there's nothing to follow up: To do asks for a day instead.
        store.set_status(self.conn, self.job, "applied")
        rid = self.round()
        store.set_status(self.conn, self.job, "interviewing")
        self.act(action="delete_round", id=rid)
        self.assertEqual(self.step(), ("", None))

    def test_a_round_added_since_keeps_its_own_number(self):
        rid = self.round(notes="Mine.")
        self.act(action="delete_round", id=rid)
        again = self.round(at=LATER)
        self.assertEqual(again, rid, "SQLite gives the number again")
        self.act(action="undo_round", id=rid)
        found = interviews.rounds(self.conn, self.job)
        self.assertEqual([(r["at"], r["notes"]) for r in found], [(f"{SOON}T14:30", "Mine."), (LATER, "")])
        self.assertEqual(len({r["id"] for r in found}), 2)

    def test_only_the_one_just_taken_off_and_only_once(self):
        first, second = self.round(notes="One."), self.round(at=LATER, notes="Two.")
        self.act(action="delete_round", id=first)
        self.act(action="delete_round", id=second)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            self.act(action="undo_round", id=first)
        self.act(action="undo_round", id=second)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            self.act(action="undo_round", id=second)
        self.assertEqual([r["notes"] for r in interviews.rounds(self.conn, self.job)], ["Two."])

    def test_its_kept_for_a_few_minutes_and_not_on_a_job_no_longer_sent(self):
        rid = self.round(notes="Mine.")
        self.act(action="delete_round", id=rid)
        self.conn.execute("UPDATE jobs SET applied_at = NULL WHERE id = ?", (self.job,))
        with self.assertRaisesRegex(ValueError, "sent"):
            self.act(action="undo_round", id=rid)
        self.conn.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", (store.now(), self.job))
        later = datetime.now(UTC) + timedelta(minutes=11)
        with self.assertRaisesRegex(ValueError, "too long ago"):
            interviews.undo_round(self.conn, self.job, rid, later)
        self.assertIsNone(store.get_meta(self.conn, f"round_removed:{self.job}"), "and then your notes are gone from the database")

    def test_moving_a_round_keeps_its_notes_and_says_so(self):
        rid = self.round(notes="Bring the rig.")
        self.act(action="update_round", id=rid, fields={"at": f"{LATER}T10:00"})
        (found,) = interviews.rounds(self.conn, self.job)
        self.assertEqual((found["id"], found["at"], found["notes"]), (rid, f"{LATER}T10:00", "Bring the rig."))
        row = store.get_job(self.conn, self.job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Phone screen with Dana, the recruiter, 10:00 AM", LATER))
        kind, detail = self.as_it_is()[3][-1]
        self.assertEqual(kind, "round_moved")
        self.assertRegex(detail, r"^Phone screen with Dana, the recruiter: \w{3} \w{3} \d+(, \d{4})?, 2:30 PM → \w{3} \w{3} \d+(, \d{4})?, 10:00 AM$")
        self.act(action="update_round", id=rid, fields={"at": f"{LATER}T10:00"})
        self.act(action="update_round", id=rid, fields={"notes": "Bring both."})
        self.assertEqual(self.as_it_is()[3][-1], (kind, detail), "nothing moved, so nothing more is said")


class OnTheJobsPanel(OnThePage, ClaudeRun):
    """Remove, its Undo and Edit time, pressed (#677)."""

    def setUp(self):
        super().setUp()
        soon = (date.today() + timedelta(days=3)).isoformat()
        self.conn.execute("UPDATE jobs SET status = 'interviewing', applied_at = ?, interview_at = ? WHERE id = ?",
                          (store.now(), store.now(), self.job))
        self.first = interviews.add_round(self.conn, self.job, {"at": f"{soon}T14:30", "kind": "phone_screen", "notes": "Bring the rig."})
        self.conn.commit()

    def test_remove_offers_undo_and_what_was_typed_comes_back(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer li.round")
            page.click("#drawer li.round button:text-is('Edit notes')")
            page.keyboard.type("And ask about travel. ")
            page.click("#drawer li.round button:text-is('Remove')")
            page.wait_for_selector("#drawer li.round", state="detached")
            said = page.inner_text("#toast span")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#drawer li.round")
            page.wait_for_function("() => !document.activeElement.closest('#toast')")
            return said, page.inner_text("#drawer li.round"), page.input_value("#drawer li.round textarea"), dialogs
        said, line, typed, dialogs = self.on_page(look, f"#job-{self.job}")
        self.assertRegex(said, r"took off Phone screen, .+ 2:30.PM\.$")
        self.assertIn("Bring the rig.", line)
        self.assertIn("And ask about travel.", typed)
        self.assertEqual(dialogs, [])
        self.assertEqual([r["notes"] for r in interviews.rounds(self.conn, self.job)], ["Bring the rig."])

    def test_a_new_round_doesnt_take_on_what_was_typed_for_one_taken_off(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer li.round")
            page.click("#drawer li.round button:text-is('Edit notes')")
            page.keyboard.type("Typed for the old one. ")
            page.click("#drawer li.round button:text-is('Remove')")
            page.wait_for_selector("#drawer li.round", state="detached")
            page.click("#drawer details.add-round summary")
            page.fill("#drawer .add-round input[type=date]", (date.today() + timedelta(days=9)).isoformat())
            page.click("#drawer .add-round button:text-is('Add round')")
            page.wait_for_selector("#drawer li.round")
            return page.input_value("#drawer li.round textarea")
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), "")

    def test_an_open_box_stays_open_when_the_job_moves_in_another_tab(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer li.round")
            for button, box in (("Edit time", "Round's new day"), ("Edit notes", "What was asked and how it went")):
                page.click(f"#drawer li.round button:text-is('{button}')")
                with closing(store.connect(self.root / "t.db")) as other:
                    store.set_status(other, self.job, "offer" if button == "Edit time" else "interviewing")
                    other.commit()
                page.evaluate("() => { window.was = document.querySelector('#drawer .job-number'); }")
                page.evaluate("look()")
                self.assertFalse(page.evaluate("() => window.was.isConnected"))
                self.assertEqual(page.evaluate("() => document.activeElement.getAttribute('aria-label')"), box)
        self.on_page(look, f"#job-{self.job}")

    def test_edit_time_moves_it_and_keeps_the_notes(self):
        later = (date.today() + timedelta(days=9)).isoformat()

        def look(page, dialogs):
            page.wait_for_selector("#drawer li.round")
            page.click("#drawer li.round button:text-is('Edit time')")
            held = page.input_value("#drawer li.round input[type=date]"), page.input_value("#drawer li.round input[type=time]")
            page.fill("#drawer li.round input[type=date]", "")
            page.click("#drawer li.round button:text-is('Save time')")
            page.wait_for_function("() => document.querySelector('#drawer li.round .error').textContent")
            refused = page.inner_text("#drawer li.round .error"), page.evaluate("() => document.activeElement.type")
            page.fill("#drawer li.round input[type=date]", later)
            page.fill("#drawer li.round input[type=time]", "")
            page.click("#drawer li.round button:text-is('Save time')")
            page.wait_for_function("() => document.querySelector('#said').textContent.includes('Round moved')")
            return held, refused, page.evaluate("() => document.activeElement.dataset.round"), page.locator("#drawer li.round input[type=date]").is_visible()
        held, refused, focus, still_open = self.on_page(look, f"#job-{self.job}")
        self.assertEqual(held, ((date.today() + timedelta(days=3)).isoformat(), "14:30"))
        self.assertEqual((refused[0], refused[1]), ("Pick the round's day first. The time can stay empty.", "date"))
        self.assertEqual((focus, still_open), (str(self.first), False))
        (found,) = interviews.rounds(self.conn, self.job)
        self.assertEqual((found["at"], found["notes"]), (later, "Bring the rig."))


class MoveAndItsDay(Dated):
    """#867: Interview records the move at once and then asks its day, so its Undo takes back the two together."""

    def setUp(self):
        super().setUp()
        self.job = self.add(company="Tessellate Robotics")
        store.set_status(self.conn, self.job, "applied")
        self.before = self.seen()
        self.act(action="heard_back", kind="interview")

    def act(self, **body):
        server.apply_action(self.conn, self.job, body, CFG)

    def seen(self):
        job = store.get_job(self.conn, self.job)
        return ({key: job[key] for key in tracking.UNDO_FIELDS}, interviews.rounds(self.conn, self.job),
                [tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? AND kind != 'undone'", (self.job,))],
                store.get_meta(self.conn, f"round_step:{self.job}"))

    def test_undo_takes_back_the_move_and_the_round(self):
        for day in (SOON, (TODAY - timedelta(days=4)).isoformat()):
            with self.subTest(day=day):
                self.act(action="add_round", fields={"at": day, "kind": "phone_screen"})
                self.assertEqual(len(interviews.rounds(self.conn, self.job)), 1)
                self.act(action="undo")
                self.assertEqual(self.seen(), self.before)
                self.assertEqual(worksearch.undated(self.conn), [])
                self.act(action="heard_back", kind="interview")

    def test_a_step_written_before_is_back_too(self):
        self.act(action="undo")
        self.act(action="next_action", text="Ask Dana about travel", date=LATER)
        before = self.seen()
        self.act(action="heard_back", kind="interview")
        self.act(action="add_round", fields={"at": SOON})
        self.act(action="undo")
        self.assertEqual(self.seen(), before)

    def test_what_you_did_to_the_round_since_isnt_lost(self):
        def noted(number):
            self.act(action="update_round", id=number, fields={"notes": "Asked about CAN bus timing."})

        def moved(number):
            self.act(action="update_round", id=number, fields={"at": LATER})
        for change in (noted, moved):
            with self.subTest(change=change.__name__):
                self.act(action="add_round", fields={"at": SOON})
                (made,) = interviews.rounds(self.conn, self.job)
                change(made["id"])
                with self.assertRaisesRegex(ValueError, "changed since"):
                    self.act(action="undo")
                self.assertEqual(len(interviews.rounds(self.conn, self.job)), 1)
                self.conn.execute("DELETE FROM rounds")
                self.conn.execute("UPDATE jobs SET status = 'applied', next_action = 'Follow up'")
                self.act(action="heard_back", kind="interview")

    def test_a_round_that_isnt_the_moves_stays(self):
        # One booked before the move, and one added to a job that moved long ago, aren't part of it.
        self.act(action="undo")
        self.act(action="add_round", fields={"at": SOON, "kind": "recruiter"})
        self.act(action="heard_back", kind="interview")
        self.act(action="add_round", fields={"at": LATER, "kind": "onsite"})
        self.act(action="undo")
        self.assertEqual([r["kind"] for r in interviews.rounds(self.conn, self.job)], ["recruiter"])
        self.act(action="heard_back", kind="interview")
        kept = json.loads(store.get_job(self.conn, self.job)["undo"])
        kept["at"] = (datetime.now(UTC) - timedelta(minutes=tracking.UNDO_MINUTES + 1)).isoformat()
        self.conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps(kept), self.job))
        self.act(action="add_round", fields={"at": LATER, "kind": "final"})
        with self.assertRaises(ValueError):
            self.act(action="undo")
        self.assertEqual(len(interviews.rounds(self.conn, self.job)), 2)

    def test_a_round_after_a_change_that_moved_nothing_isnt_part_of_it(self):
        """The applied day put right on a job at Interviewing is kept for Undo too: the round's message offered to undo a move, and that
        put the applied day back, in what may be another week of the work search record."""
        self.act(action="undo")
        week_ago, before = (TODAY - timedelta(days=days) for days in (7, 9))
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (store.noon(week_ago), week_ago.isoformat(), self.job))
        self.act(action="heard_back", kind="interview")
        for day in (SOON, (TODAY - timedelta(days=4)).isoformat()):  # A round ahead sets the job's next step, and one gone by doesn't.
            with self.subTest(day=day):
                self.act(action="edit", fields={"applied_on": before.isoformat()})
                self.assertEqual(store.day_applied(store.get_job(self.conn, self.job)), before)
                self.act(action="add_round", fields={"at": day, "kind": "phone_screen"})
                self.assertIsNone(self.undone_with_move())
                with contextlib.suppress(ValueError):  # From another window, where Undo of the day still shows.
                    self.act(action="undo")
                self.assertEqual(len(interviews.rounds(self.conn, self.job)), 1, "the round stays")
                self.conn.execute("DELETE FROM rounds")
                self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (store.noon(week_ago), week_ago.isoformat(), self.job))

    def test_a_second_round_ends_the_moves_undo(self):
        # The message offering Undo named the first alone, so Undo mustn't take both.
        self.act(action="add_round", fields={"at": SOON, "kind": "phone_screen"})
        self.act(action="add_round", fields={"at": LATER, "kind": "onsite"})
        self.assertIsNone(self.undone_with_move())
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.act(action="undo")
        self.assertEqual([r["kind"] for r in interviews.rounds(self.conn, self.job)], ["phone_screen", "onsite"])

    def undone_with_move(self):
        return server.job_detail(self.conn, self.job, CFG)["undo_takes_round"]

    def test_the_panel_knows_which_round_undo_takes_back(self):
        # Nothing after another move, or too long after this one, when Undo would be refused.
        self.assertIsNone(self.undone_with_move())
        self.act(action="add_round", fields={"at": SOON})
        (made,) = interviews.rounds(self.conn, self.job)
        self.assertEqual(self.undone_with_move(), made["id"])
        for change in ("late", "rejected"):
            with self.subTest(change):
                self.act(action="undo")
                self.act(action="heard_back", kind="interview")
                if change == "late":
                    kept = json.loads(store.get_job(self.conn, self.job)["undo"])
                    kept["at"] = (datetime.now(UTC) - timedelta(minutes=tracking.UNDO_MINUTES + 1)).isoformat()
                    self.conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (json.dumps(kept), self.job))
                else:
                    self.act(action="heard_back", kind="rejected")
                self.act(action="add_round", fields={"at": SOON})
                self.assertIsNone(self.undone_with_move())
                self.conn.execute("DELETE FROM rounds")
                self.conn.execute("UPDATE jobs SET status = 'applied', undo = NULL")
                self.act(action="heard_back", kind="interview")
                self.act(action="add_round", fields={"at": SOON})

    def test_a_round_added_after_another_move_isnt_part_of_it(self):
        self.act(action="heard_back", kind="offer")
        self.act(action="add_round", fields={"at": SOON})
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.act(action="undo")
        self.assertEqual(len(interviews.rounds(self.conn, self.job)), 1)

    def test_a_round_that_cant_be_added_leaves_the_moves_undo(self):
        with self.assertRaises(ValueError):
            self.act(action="add_round", fields={"at": "soon"})
        self.act(action="undo")
        self.assertEqual(self.seen(), self.before)

    def test_an_interview_taken_off_the_record_doesnt_come_back_for_the_next_round(self):
        self.act(action="add_round", fields={"at": TODAY.isoformat()})
        (made,) = interviews.rounds(self.conn, self.job)
        self.conn.execute("INSERT INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)",
                          (f"round-{made['id']}", TODAY.isoformat(), store.now()))
        self.act(action="undo")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM work_search_off").fetchone()[0], 0)


class AskedForItsDay(OnThePage, ClaudeRun):
    """#867: the same form opens from Waiting to hear, Replied, the panel and To do, with the day in focus."""

    def setUp(self):
        super().setUp()
        # Applied a week ago, so a round three days ago comes after it.
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ?, next_action = 'Follow up', next_action_date = ? WHERE id = ?",
                          ((datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds"), (date.today() + timedelta(days=5)).isoformat(), self.job))
        self.conn.commit()

    FOCUS = "() => document.activeElement.getAttribute('aria-label')"

    def asked(self, page):
        page.wait_for_function("() => document.activeElement.getAttribute('aria-label') === \"Round's day\"")
        self.assertTrue(page.locator("#drawer .add-round button:text-is('Not yet')").is_visible())
        # The move is on record before the day is asked.
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "interviewing")

    def press(self, page, where):
        if where == "panel":
            page.click(".job-actions details.more > summary")
            page.click(".job-actions button:text-is('Interview')")
        elif where == "waiting":
            page.click("#stage-page button:text-is('Update status')")
            page.click("#stage-page button:text-is('Interview')")
        elif where == "replied":
            page.click("#stage-page button:text-is('Interview')")
        else:
            page.click("#orders button.order:has-text('Set a day')")

    def test_a_day_given_books_it_and_undo_takes_back_both(self):
        past = (date.today() - timedelta(days=3)).isoformat()
        for where, address in (("panel", f"#job-{self.job}"), ("waiting", "#pipeline/waiting")):
            with self.subTest(where=where):
                def look(page, dialogs, where=where):
                    self.press(page, where)
                    self.asked(page)
                    page.fill("#drawer .add-round input[type=date]", past)
                    page.click("#drawer .add-round button:text-is('Add round')")
                    page.wait_for_selector("#drawer li.round")
                    rounds = interviews.rounds(self.conn, self.job)
                    # It names both things Undo takes back.
                    page.wait_for_function("() => document.querySelector('#toast').textContent.includes('moved to Interviewing and added Interview,')")
                    page.click("#toast button:text-is('Undo')")
                    page.wait_for_selector("#drawer li.round", state="detached")
                    return [r["at"] for r in rounds], page.locator("#drawer .add-round[open]").count(), dialogs
                at, still_open, dialogs = self.on_page(look, address)
                self.assertEqual((at, still_open, dialogs), ([past], 0, []))
                self.assertEqual(store.get_job(self.conn, self.job)["status"], "applied")
                self.assertEqual(interviews.rounds(self.conn, self.job), [])

    def test_not_yet_closes_the_form_and_keeps_the_move(self):
        for where, status, address in (("waiting", "applied", "#pipeline/waiting"), ("replied", "responded", "#pipeline/replied"),
                                       ("to do", "interviewing", "")):
            with self.subTest(where=where):
                self.conn.execute("UPDATE jobs SET status = ?, next_action = '', next_action_date = NULL WHERE id = ?", (status, self.job))

                def look(page, dialogs, where=where):
                    self.press(page, where)
                    self.asked(page)
                    page.click("#drawer .add-round button:text-is('Not yet')")
                    focus = page.evaluate("() => document.activeElement.textContent")
                    page.evaluate("look()")
                    return focus, page.locator("#drawer .add-round[open]").count(), page.locator("#drawer button:text-is('Not yet'):visible").count()
                self.assertEqual(self.on_page(look, address), ("Add a round", 0, 0))
                self.assertEqual(store.get_job(self.conn, self.job)["status"], "interviewing")

    def test_another_answer_puts_the_question_away_and_its_undo_takes_back_only_that(self):
        # Interview was a slip: the day given next isn't part of the rejection, which Undo took back with no word of it.
        for answer, status in (("Rejected", "rejected"), ("Offer", "offer"), ("Withdraw", "withdrawn")):
            with self.subTest(answer):
                self.conn.execute("DELETE FROM rounds")
                self.conn.execute("UPDATE jobs SET status = 'applied', undo = NULL, next_action = '', next_action_date = NULL WHERE id = ?", (self.job,))

                def look(page, dialogs, answer=answer):
                    self.press(page, "panel")
                    self.asked(page)
                    if page.locator(f".job-actions button:text-is('{answer}'):visible").count() == 0:
                        page.click(".job-actions details.more > summary")
                    page.click(f".job-actions button:text-is('{answer}')")
                    page.wait_for_selector("#drawer .add-round button:text-is('Not yet')", state="detached")
                    still_open = page.locator("#drawer .add-round[open]").count()
                    page.click("#drawer .add-round > summary")
                    page.fill("#drawer .add-round input[type=date]", (date.today() + timedelta(days=3)).isoformat())
                    page.click("#drawer .add-round button:text-is('Add round')")
                    page.wait_for_selector("#drawer li.round")
                    page.wait_for_function("() => document.querySelector('#said').textContent.includes('Round added')")
                    return still_open, "added" in page.locator("#toast").text_content()
                self.assertEqual(self.on_page(look, f"#job-{self.job}"), (0, False))
                self.assertEqual(store.get_job(self.conn, self.job)["status"], status)

    def test_from_documents_it_opens_overview_where_the_form_is(self):
        def look(page, dialogs):
            page.click("#drawer [role=tab]:text-is('Documents')")
            self.press(page, "panel")
            self.asked(page)
        self.on_page(look, f"#job-{self.job}")

    def test_a_day_given_from_to_do_is_no_part_of_a_move_so_offers_no_undo(self):
        # The move may be weeks old, when its Undo would only be refused.
        self.conn.execute("UPDATE jobs SET status = 'interviewing', next_action = '', next_action_date = NULL WHERE id = ?", (self.job,))

        def look(page, dialogs):
            self.press(page, "to do")
            self.asked(page)
            page.fill("#drawer .add-round input[type=date]", (date.today() + timedelta(days=2)).isoformat())
            page.click("#drawer .add-round button:text-is('Add round')")
            page.wait_for_selector("#drawer li.round")
            page.wait_for_function("() => document.querySelector('#said').textContent.includes('Round added')")
            return page.locator("#toast button:visible").count()
        self.assertEqual(self.on_page(look), 0)

    def test_to_do_opens_a_step_at_its_box_and_an_offers_answer_day_at_its_terms(self):
        soon = (date.today() + timedelta(days=4)).isoformat()
        for status, step, day, kind, words in (("responded", "", None, "Set a day", "Next step"), ("offer", "", None, "Set a day", "Write them down on the Offer page"),
                                               ("offer", "Call Dana", None, "Set a day", "Next step"), ("interviewing", "Panel", soon, "Upcoming", "Next step")):
            with self.subTest(status=status, step=step):
                self.conn.execute("UPDATE jobs SET status = ?, next_action = ?, next_action_date = ? WHERE id = ?", (status, step, day, self.job))

                def look(page, dialogs, kind=kind):
                    page.click(f"#orders button.order:has-text('{kind}')")
                    page.wait_for_function("() => document.activeElement.closest('#next-step, #offer-terms')")
                    return page.evaluate("() => document.activeElement.getAttribute('aria-label') || document.activeElement.textContent")
                self.assertEqual(self.on_page(look), words)

    def test_a_redraw_keeps_the_question_and_closing_the_panel_drops_it(self):
        def look(page, dialogs):
            self.press(page, "panel")
            self.asked(page)
            with closing(store.connect(self.root / "t.db")) as other:
                other.execute("UPDATE jobs SET notes = 'Moved on' WHERE id = ?", (self.job,))
                other.commit()
            page.evaluate("look()")
            kept = page.evaluate(self.FOCUS), page.locator("#drawer button:text-is('Not yet')").is_visible()
            page.evaluate("async (id) => { closeDrawer(); await openJob(id); }", self.job)
            return kept, page.locator("#drawer .add-round[open]").count()
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), (("Round's day", True), 0))


class CountedAsInterviews(Dated):
    def test_a_job_with_a_round_booked_counts_as_an_interview(self):
        # Booked after Got a reply, the job's status says replied, but To do's header counts the interview as Upcoming
        # does (round 3's QA, bug 13).
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "responded")
        self.conn.commit()
        self.assertEqual(server.build_state(self.conn, CFG)["stats"]["interviews"], 0)
        interviews.add_round(self.conn, job, {"at": f"{SOON}T14:30", "kind": "phone_screen"})
        interviews.add_round(self.conn, job, {"at": f"{LATER}T09:00", "kind": "onsite"})
        self.conn.commit()
        self.assertEqual(server.build_state(self.conn, CFG)["stats"]["interviews"], 1)


class People(Dated):
    def setUp(self):
        super().setUp()
        self.job = self.add(applied_at=store.now(), status="applied")

    def test_a_person_keeps_their_name_role_and_address(self):
        pid = interviews.add_person(self.conn, self.job, {"name": "Dana Reyes", "role": "recruiter", "email": "Dana.Reyes@Example.com"})
        (person,) = interviews.people(self.conn, self.job)
        self.assertEqual((person["id"], person["name"], person["role"], person["email"]), (pid, "Dana Reyes", "recruiter", "dana.reyes@example.com"))
        interviews.delete_person(self.conn, self.job, pid)
        self.assertEqual(interviews.people(self.conn, self.job), [])

    def test_bad_people_are_refused(self):
        for fields, said in (({"name": ""}, "name"), ({"name": "D", "email": "not an address"}, "address"),
                             ({"name": "D", "role": "boss"}, "role")):
            with self.subTest(fields=str(fields)), self.assertRaisesRegex(ValueError, said):
                interviews.add_person(self.conn, self.job, fields)

    def test_reply_detection_matches_a_persons_own_address_even_at_a_personal_domain(self):
        interviews.add_person(self.conn, self.job, {"name": "Dana", "role": "recruiter", "email": "dana@example.com"})
        jobs = inbox.tracked_jobs(self.conn)
        contacts = interviews.addresses(self.conn)
        when = datetime.now(UTC) + timedelta(minutes=5)
        mine = inbox.Message(name="Dana", local="dana", domain="example.com", subject="Next steps", date=when)
        stranger = inbox.Message(name="Sam", local="sam", domain="example.com", subject="Next steps", date=when)
        domains = inbox.all_domains(jobs, CFG, contacts)
        self.assertTrue(inbox.may_answer(mine, jobs, domains))
        self.assertFalse(inbox.may_answer(stranger, jobs, domains))
        found = inbox.record_matches(self.conn, jobs, [mine], CFG, contacts)
        self.assertEqual([f["job_id"] for f in found], [self.job])

    def test_the_gmail_check_matches_a_persons_own_address_too(self):
        # #444: the Gmail connector's messages were judged without the people on a job, so mail from a recruiter's
        # personal address matched only where its domain would anyway.
        interviews.add_person(self.conn, self.job, {"name": "Dana", "role": "recruiter", "email": "dana@example.com"})
        when = datetime.now(UTC) + timedelta(minutes=5)
        item = mail.Item(name="Dana", local="dana", domain="example.com", subject="Next steps", date=when, message_id="m1")
        stranger = mail.Item(name="Sam", local="sam", domain="example.com", subject="Next steps", date=when, message_id="m2")
        found = mail.ingest(self.conn, CFG, [item, stranger])["found"]
        self.assertEqual([f["job_id"] for f in found], [self.job])

    def test_an_outside_recruiter_for_one_application_counts_for_that_employer_only(self):
        interviews.add_person(self.conn, self.job, {"name": "Ana", "role": "recruiter", "email": "ana@talentfirm.example"})
        contacts = interviews.addresses(self.conn)
        self.assertEqual(contacts, {"acme": {"ana@talentfirm.example"}})


class CalendarFile(Dated):
    def test_a_round_is_an_event_at_its_local_time(self):
        job = self.add(applied_at=store.now(), status="interviewing", company="Acme, Inc.")
        rid = interviews.add_round(self.conn, job, {"at": "2026-12-14T14:30", "kind": "onsite", "with_whom": "Panel; team"})
        text = interviews.calendar(self.conn, job, rid)
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertIn("DTSTART:20261214T143000\r\n", text)
        self.assertIn("DTEND:20261214T153000\r\n", text)
        self.assertIn("SUMMARY:Onsite with Panel\\; team: Acme\\, Inc.\r\n", text)
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))

    def test_the_next_step_is_an_all_day_event(self):
        job = self.add(next_action="Follow up", next_action_date="2026-12-20")
        text = interviews.calendar(self.conn, job, None)
        self.assertIn("DTSTART;VALUE=DATE:20261220\r\n", text)
        self.assertIn("DTEND;VALUE=DATE:20261221\r\n", text)
        with self.assertRaisesRegex(ValueError, "no date"):
            interviews.calendar(self.conn, self.add(source_id="2"), None)

    def test_long_lines_are_folded(self):
        job = self.add(applied_at=store.now(), status="interviewing", title="T" * 200)
        rid = interviews.add_round(self.conn, job, {"at": "2026-12-14", "kind": "other"})
        lines = interviews.calendar(self.conn, job, rid).split("\r\n")
        self.assertTrue(all(len(line.encode()) <= 75 for line in lines))

    def test_accented_text_folds_without_hanging(self):
        # Folding once counted characters against a byte limit, and looped forever on text like this.
        job = self.add(next_action="Follow up", next_action_date="2026-12-20", company="Nestlé Purina", title="Ingénieur é" * 30)
        worker = threading.Thread(target=interviews._fold, args=("DESCRIPTION:Nestlé Purina: " + "Ingénieur é" * 30,), daemon=True)
        worker.start()
        worker.join(10)
        self.assertFalse(worker.is_alive(), "Folding the calendar file never finished")
        lines = interviews.calendar(self.conn, job, None).split("\r\n")
        self.assertTrue(all(len(line.encode()) <= 75 for line in lines))
        self.assertIn("Ingénieur é" * 30, "".join(line[1:] if line.startswith(" ") else line for line in lines))
        # The last two leave exactly 75 bytes after the first line: with its leading space, that's one line too long.
        for text in ("é" * 200, "a" + "€" * 100, "😀" * 80, "a" * 150, "a" * 75 + "é" * 37 + "a"):
            parts = interviews._fold(text)
            self.assertTrue(all(len(part.encode()) <= 75 for part in parts), [len(part.encode()) for part in parts])
            self.assertEqual(parts[0] + "".join(part[1:] for part in parts[1:]), text)


class Pausing(Dated):
    def test_a_pause_until_a_day_holds_the_scheduled_runs_till_then(self):
        interviews.pause(self.conn, LATER)
        self.assertEqual(interviews.paused(self.conn), {"until": LATER})
        interviews.pause(self.conn, "")
        self.assertEqual(interviews.paused(self.conn), {"until": None})
        interviews.resume(self.conn)
        self.assertIsNone(interviews.paused(self.conn))

    def test_a_pause_that_has_run_out_is_over(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, (TODAY - timedelta(days=1)).isoformat())
        self.assertIsNone(interviews.paused(self.conn))

    def test_a_day_gone_by_is_refused(self):
        with self.assertRaisesRegex(ValueError, "after today"):
            interviews.pause(self.conn, TODAY.isoformat())

    def test_sweep_and_run_from_a_schedule_do_nothing_while_paused(self):
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        for command in ("sweep", "run"):
            with self.subTest(command), mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), \
                    mock.patch.object(cli, "_run_task") as ran, contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main([command])
            ran.assert_not_called()
            self.assertIn("paused", out.getvalue())
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), \
                    mock.patch.object(cli, "_run_task") as ran, contextlib.redirect_stdout(io.StringIO()):
                cli.main([command, "--anyway"])
            ran.assert_called_once()

    def test_the_settings_page_sets_and_lifts_it(self):
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"):
            self.assertEqual(server._pause({"until": LATER}), {"paused": {"until": LATER}})
            self.assertEqual(server._pause({"resume": True}), {"paused": None})


class IntegrationFindings(Dated):
    def run_cli(self, *argv, **patches):
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(list(argv))
        return out.getvalue()

    def test_a_pause_still_makes_the_daily_backup(self):
        from pyrite import backup
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        with mock.patch.object(cli, "_run_task") as ran, mock.patch.object(backup, "daily") as copied, \
                mock.patch.object(backup, "latest", return_value=None):
            said = self.run_cli("sweep")
        ran.assert_not_called()
        copied.assert_called_once()
        self.assertIn("paused", said)

    def test_a_long_pause_backs_up_once_a_week_not_every_day(self):
        from pyrite import backup
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        for days, made in ((2, False), (8, True)):
            with self.subTest(days), mock.patch.object(cli, "_run_task"), mock.patch.object(backup, "daily") as copied, \
                    mock.patch.object(backup, "latest", return_value=datetime.now().astimezone() - timedelta(days=days)):
                self.run_cli("sweep")
            self.assertEqual(copied.called, made)

    def test_a_pause_holds_discover_and_inbox_too_unless_anyway(self):
        from pyrite import discover, mail
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        stats = {"new_ids": [], "sources": 0, "postings": 0, "new": 0}
        for command, module, name in (("discover", discover, "run"), ("inbox", mail, "check")):
            with self.subTest(command), mock.patch.object(module, name, return_value=stats) as ran:
                said = self.run_cli(command)
                ran.assert_not_called()
                self.assertIn("paused", said)
            with self.subTest(command + " --anyway"), mock.patch.object(module, name, side_effect=RuntimeError("ran")) as ran:
                with self.assertRaisesRegex(RuntimeError, "ran"):
                    self.run_cli(command, "--anyway")

    def test_a_rounds_timeline_line_has_its_day(self):
        job = self.add(applied_at=store.now(), status="interviewing")
        interviews.add_round(self.conn, job, {"kind": "onsite", "at": f"{LATER}T09:00", "with_whom": "the team"})
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'round_added'", (job,)).fetchone()[0]
        day = date.fromisoformat(LATER)
        self.assertIn(f"{day:%b} {day.day}", detail)
        self.assertIn("9:00 AM", detail)


class SayingItsPaused(Dated):
    """A pause is set in Settings, so the to-do list says on the day it ends that the runs are back on, for someone who
    paused for a holiday and has forgotten."""

    def items(self):
        return [o for o in interviews.orders(self.conn)]

    def test_the_day_a_pause_ends_puts_an_item_on_the_to_do_list(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, TODAY.isoformat())
        [item] = self.items()
        self.assertEqual((item["kind"], item["job_id"], item["tab"]), ("Runs back on", None, "settings/run"))
        self.assertIn("start again today", item["text"])

    def test_no_item_while_paused_after_the_day_or_with_no_pause(self):
        for value in (LATER, (TODAY - timedelta(days=1)).isoformat(), interviews.FOREVER, None):
            with self.subTest(value):
                if value:
                    store.set_meta(self.conn, interviews.PAUSE_KEY, value)
                else:
                    interviews.resume(self.conn)
                self.assertEqual(self.items(), [])

    def test_the_item_reaches_the_dashboards_to_do_list(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, TODAY.isoformat())
        state = server.build_state(self.conn, CFG)
        self.assertIn("Runs back on", [o["kind"] for o in state["orders"]])
        self.assertIn("Runs back on", [g["kind"] for g in state["inbox"]])


class ReviewFindings(Dated):
    def setUp(self):
        super().setUp()
        self.job = self.add(applied_at=store.now(), status="interviewing")

    def test_a_shared_sender_cant_be_a_person(self):
        for email in ("no-reply@greenhouse.io", "jobs-noreply@linkedin.com"):
            with self.subTest(email), self.assertRaisesRegex(ValueError, "applicant tracker"):
                interviews.add_person(self.conn, self.job, {"name": "Bot", "email": email})

    def test_someone_at_the_hiring_system_itself_can_be_a_person_there(self):
        board = self.add(source_id="li", company="LinkedIn", applied_at=store.now(), status="interviewing")
        with self.assertRaisesRegex(ValueError, "job board"):
            interviews.add_person(self.conn, board, {"name": "Jane Doe", "email": "jane.doe@linkedin.com"})
        job = self.add(source_id="adp", company="ADP", applied_at=store.now(), status="interviewing")
        self.assertTrue(interviews.add_person(self.conn, job, {"name": "Jane Doe", "email": "jane.doe@adp.com"}))
        with self.assertRaisesRegex(ValueError, "applicant tracker"):
            interviews.add_person(self.conn, self.job, {"name": "Jane Doe", "email": "jane.doe@adp.com"})

    def test_a_kind_or_role_that_isnt_text_is_refused_as_such(self):
        with self.assertRaisesRegex(ValueError, "kind"):
            interviews.add_round(self.conn, self.job, {"at": SOON, "kind": ["onsite"]})
        with self.assertRaisesRegex(ValueError, "role"):
            interviews.add_person(self.conn, self.job, {"name": "D", "role": {"x": 1}})

    def test_a_carriage_return_cant_start_a_line_in_a_calendar_file(self):
        rid = interviews.add_round(self.conn, self.job, {"at": "2026-12-14", "kind": "other", "with_whom": "Ann\rEND:VEVENT\rBEGIN:VEVENT"})
        text = interviews.calendar(self.conn, self.job, rid)
        self.assertEqual(text.split("\r\n").count("BEGIN:VEVENT"), 1)
        self.assertNotIn("\r", text.replace("\r\n", ""))

    def test_a_round_on_a_closed_job_sets_no_next_step(self):
        closed = self.add(source_id="c", applied_at=store.now(), status="rejected")
        interviews.add_round(self.conn, closed, {"at": SOON, "kind": "onsite"})
        self.assertEqual(store.get_job(self.conn, closed)["next_action"], "")
