"""The day an application was sent: given as I applied is pressed, today unless you say, and put right later in Edit
(#770). The timeline, the work search week, the follow-up and the mail read for it all go by that day."""
import json
import re
import unittest
from datetime import date, datetime, timedelta

import support
from support import CFG, OnThePage

from pyrite import inbox, interviews, mail, postings, server, store, tracking, worksearch
from test_sent_record import Record


def ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


class Days(Record):
    """A draft that passed, of a posting found ten days ago."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET first_seen = ?, ready_at = ? WHERE id = ?",
                          (support.local_noon(ago(10)), support.local_noon(ago(9)), self.job))
        self.conn.commit()

    def act(self, **body):
        server.apply_action(self.conn, self.job, body, CFG)
        self.conn.commit()

    def day(self, key="applied_at"):
        return store.local_day(self.row()[key]).isoformat() if self.row()[key] else None

    def lines(self, kind):
        return [store.local_day(row["ts"]).isoformat() for row in
                self.conn.execute("SELECT ts FROM events WHERE job_id = ? AND kind = ? ORDER BY id", (self.job, kind))]

    def week_of(self, day):
        """The day the work search record has this application on."""
        cfg = {**CFG, "work_search": {"claim_start": ago(60)}}
        return [entry["day"] for week in worksearch.weeks(self.conn, cfg) for entry in week["activities"] if entry["kind"] == "application"]


class TheDayGiven(Days):
    def test_a_draft_sent_three_days_ago_is_on_that_day_everywhere(self):
        self.assertIsNone(self.press(date=ago(3)))
        self.assertEqual((self.day(), self.day("status_changed_at"), self.lines("applied")), (ago(3), ago(3), [ago(3)]))
        self.assertEqual((self.row()["next_action"], self.row()["next_action_date"]), ("Follow up", ago(3 - CFG["run"]["follow_up_days"])))
        self.assertEqual(store.quiet_days_since(self.row()["applied_at"]), 3)
        self.assertTrue(json.loads(self.row()["sent_files"]), "the copy is kept all the same")
        self.assertEqual(self.lines("sent_copy"), [ago(0)], "made today, and it says so")
        self.assertEqual(self.week_of(ago(3)), [ago(3)])
        job, = inbox.tracked_jobs(self.conn)
        replied = datetime.now().astimezone() - timedelta(days=2)
        self.assertGreater(replied, inbox._cutoff(job), "a reply from two days ago is read for it")

    def test_a_day_left_as_it_was_is_today(self):
        for given in ({}, {"date": ""}, {"date": ago(0)}):
            with self.subTest(given):
                self.assertIsNone(self.press(**given))
                self.assertLess(datetime.now().astimezone() - datetime.fromisoformat(self.row()["applied_at"]), timedelta(minutes=1))
                self.act(action="undo")

    def test_days_that_cant_be(self):
        for given, said in ((ago(-1), "hasn't come yet"), ("1900-01-01", "Check the year"), ("20260102", "YYYY-MM-DD"), ("soon", "YYYY-MM-DD"),
                            ("2026-02-30", "YYYY-MM-DD"), (["2026-01-02"], "should be text"), (ago(11), "found this posting on")):
            with self.subTest(given):
                self.assertIn(said, self.press(date=given) or "")
                self.assertNothingSent()
        self.assertIn("hasn't come yet", self.press(date=ago(-1), anyway=True))
        self.assertIn("found this posting on", self.press(date=ago(11), anyway="yes"))

    def test_a_day_before_it_was_found_goes_in_when_you_say_so(self):
        self.assertIsNone(self.press(date=ago(10)), "the day it was found is no question")
        self.act(action="undo")
        self.assertIsNone(self.press(date=ago(11), anyway=True))
        self.assertEqual(self.day(), ago(11))

    def test_on_the_day_the_draft_was_ready_it_comes_after_it(self):
        self.conn.execute("UPDATE jobs SET ready_at = ? WHERE id = ?", (f"{ago(4)}T20:00:00+00:00", self.job))
        self.conn.commit()
        self.assertIsNone(self.press(date=store.local_day(f"{ago(4)}T20:00:00+00:00").isoformat()))
        self.assertGreaterEqual(self.row()["applied_at"], self.row()["ready_at"])

    def test_one_sent_already_isnt_given_another_day_this_way(self):
        self.assertIsNone(self.press(date=ago(3)))
        self.act(action="heard_back", kind="reply")
        self.assertIn("already on record as sent", self.press(date=ago(5)))
        self.assertEqual(self.day(), ago(3))

    def test_undo_leaves_no_trace_of_the_day(self):
        before = dict(self.row())
        self.assertIsNone(self.press(date=ago(3)))
        self.act(action="undo")
        after = dict(self.row())
        self.assertEqual({key: after[key] for key in tracking.UNDO_FIELDS}, {key: before[key] for key in tracking.UNDO_FIELDS})
        self.assertEqual((self.lines("applied"), self.week_of(ago(3))), ([], []))
        self.assertNothingSent()


class ReadingBack(Days):
    """Mail that came between sending and recording was passed over by the checks made meanwhile, so the next one reads
    back to the day given."""

    def gmail(self, days):
        """The days back the next Gmail check reads, its last good one having been this morning."""
        self.conn.execute("INSERT OR REPLACE INTO source_status (source_key, company, last_run, last_ok) VALUES ('inbox:gmail', 'Mail', ?, ?)",
                          (store.now(), store.now()))
        since = mail.window(self.conn, {"inbox": {"lookback_days": 14}})
        self.assertAlmostEqual((datetime.now(since.tzinfo) - since).total_seconds() / 86400, days, delta=1.1)

    def test_the_next_check_reads_back_to_the_day_and_once(self):
        self.press(date=ago(0))
        self.gmail(2)
        self.act(action="undo")
        self.press(date=ago(8))
        self.gmail(9)
        back = store.mail_read_back(self.conn)
        mail.ingest(self.conn, {"inbox": {}}, [], trouble="Some mail wasn't read.", back=back)
        self.gmail(9)
        mail.ingest(self.conn, {"inbox": {}}, [], back=back)
        self.gmail(2)

    def test_a_day_asked_for_during_a_check_waits_for_the_next(self):
        store.read_mail_back(self.conn, date.today() - timedelta(days=4))
        began = store.mail_read_back(self.conn)
        store.read_mail_back(self.conn, date.today() - timedelta(days=8))
        store.mail_was_read_back(self.conn, began)
        self.assertEqual(store.mail_read_back(self.conn).isoformat(), ago(8))
        store.read_mail_back(self.conn, date.today() - timedelta(days=1000))
        self.assertEqual(store.mail_read_back(self.conn).isoformat(), ago(store.MAIL_BACK_DAYS))
        store.set_meta(self.conn, store.MAIL_READ_BACK, "nonsense")
        self.assertIsNone(store.mail_read_back(self.conn))


class PutRight(Days):
    """Edit changes the day on an application sent."""

    def setUp(self):
        super().setUp()
        self.assertIsNone(self.press())

    def edit(self, day, **more):
        self.act(action="edit", fields={"applied_on": day}, **more)

    def test_the_day_and_what_went_by_it_move_together(self):
        self.edit(ago(3), was={"applied_on": ago(0)})
        self.assertEqual((self.day(), self.day("status_changed_at"), self.lines("applied")), (ago(3), ago(3), [ago(3)]))
        self.assertEqual(self.row()["next_action_date"], ago(3 - CFG["run"]["follow_up_days"]))
        self.assertEqual(self.week_of(ago(3)), [ago(3)])
        self.assertEqual(store.mail_read_back(self.conn).isoformat(), ago(3))
        self.assertEqual([row[0] for row in self.conn.execute("SELECT detail FROM events WHERE kind = 'edited'")], [f"Applied on: {ago(0)} → {ago(3)}"])
        self.assertEqual(server.job_detail(self.conn, self.job, CFG)["applied_on"], ago(3))

    def test_undo_puts_it_all_back(self):
        before, line = dict(self.row()), self.conn.execute("SELECT ts FROM events WHERE kind = 'applied'").fetchone()[0]
        self.edit(ago(3))
        self.act(action="undo")
        after = dict(self.row())
        self.assertEqual({key: after[key] for key in tracking.UNDO_FIELDS}, {key: before[key] for key in tracking.UNDO_FIELDS})
        self.assertEqual(self.conn.execute("SELECT ts FROM events WHERE kind = 'applied'").fetchone()[0], line)
        self.assertEqual(self.conn.execute("SELECT detail FROM events WHERE kind = 'undone'").fetchone()[0], f"Applied on: {ago(3)} → {ago(0)}, undone")

    def test_an_answer_with_a_day_of_its_own_stays_on_it(self):
        self.edit(ago(5))
        self.act(action="heard_back", kind="rejected")
        self.edit(ago(3))
        self.assertEqual((self.day(), self.day("response_at"), self.day("closed_out_at"), self.day("status_changed_at")), (ago(3), ago(0), ago(0), ago(0)))
        self.assertEqual((self.lines("applied"), self.lines("rejected")), ([ago(3)], [ago(0)]))

    def test_an_earlier_applications_outcome_moves_with_its_only_day(self):
        job = self.add(source_id="old", source_key="manual", company="Brightwater Motion")
        tracking.record_applied(self.conn, job, ago(40), "")
        tracking.record_outcome(self.conn, job, "rejected")
        tracking.edit(self.conn, job, {"applied_on": ago(50)}, CFG)
        row = store.get_job(self.conn, job)
        self.assertEqual({key: store.local_day(row[key]).isoformat() for key in ("applied_at", "response_at", "closed_out_at", "status_changed_at")},
                         dict.fromkeys(("applied_at", "response_at", "closed_out_at", "status_changed_at"), ago(50)))
        self.assertFalse(interviews.closing_known(row), "still a day that's only when it was sent")

    def off_and_on(self) -> tuple[list[str], list[str]]:
        """The days the job's application is on the work search record, and those it's noted as taken off."""
        on = [str(item["day"]) for item in worksearch.activities(self.conn) if item["id"] == f"applied-{self.job}"]
        return on, [row[0] for row in self.conn.execute("SELECT day FROM work_search_off WHERE activity = ?", (f"applied-{self.job}",))]

    def test_one_taken_off_the_work_search_record_stays_off_on_its_new_day(self):
        worksearch.remove(self.conn, f"applied-{self.job}")
        self.edit(ago(3))
        self.assertEqual(self.off_and_on(), ([], [ago(3)]))
        self.act(action="undo")
        self.assertEqual((self.day(), self.off_and_on()), (ago(0), ([], [ago(0)])))
        self.edit(ago(2))
        worksearch.remove(self.conn, f"applied-{self.job}", undo=True)
        self.assertEqual(self.off_and_on(), ([ago(2)], []), "put back, it's on the day it has now")
        self.act(action="undo")
        self.assertEqual((self.day(), self.off_and_on()), (ago(0), ([ago(0)], [])))

    def test_undone_and_pressed_again_it_is_on_the_record_whatever_was_taken_off_before(self):
        for number, (steps, day) in enumerate(((("off",), 0), (("off", "on", "off"), 0), (("off", "on"), 0), (("off",), 2))):
            with self.subTest(steps, day=day):
                self.job = self.add(source_key="manual", source_id=f"again-{number}", company="Ternbase", title=f"Press Operator {number}")
                self.act(action="applied_without_draft", date=ago(day))
                for step in steps:
                    worksearch.remove(self.conn, f"applied-{self.job}", undo=step == "on")
                self.act(action="undo")
                self.assertEqual(self.off_and_on(), ([], []))
                self.act(action="applied_without_draft", date=ago(day))
                self.assertEqual(self.off_and_on(), ([ago(day)], []))
                # Taken off again, it stays off through the undo of anything else.
                worksearch.remove(self.conn, f"applied-{self.job}")
                self.act(action="heard_back", kind="rejected")
                self.act(action="undo")
                self.assertEqual(self.off_and_on(), ([], [ago(day)]))

    def test_one_on_the_record_stays_on_it(self):
        # A note left by a version that didn't move it is for a day this one no longer has.
        self.conn.execute("INSERT INTO work_search_off VALUES (?, ?, ?)", (f"applied-{self.job}", ago(3), store.now()))
        self.assertEqual(self.off_and_on()[0], [ago(0)])
        self.edit(ago(3))
        self.assertEqual(self.off_and_on(), ([ago(3)], []))
        self.act(action="undo")
        self.assertEqual(self.off_and_on(), ([ago(0)], []))

    def test_a_step_of_your_own_stays(self):
        self.act(action="next_action", text="Call Dana", date=ago(-2))
        self.edit(ago(3))
        self.assertEqual((self.row()["next_action"], self.row()["next_action_date"]), ("Call Dana", ago(-2)))

    def test_refusals_change_nothing(self):
        self.edit(ago(5))
        self.conn.execute("UPDATE jobs SET response_at = ? WHERE id = ?", (support.local_noon(ago(4)), self.job))
        self.conn.commit()
        for day, said in ((ago(-1), "hasn't come yet"), ("", "can't be empty"), (ago(11), "found this posting"), (ago(3), "can't be after the reply"), ("x", "YYYY-MM-DD"), (3, "should be text")):
            with self.subTest(day), self.assertRaisesRegex(ValueError, said):
                self.edit(day)
        with self.assertRaisesRegex(ValueError, "changed after you opened Edit"):
            self.edit(ago(6), was={"applied_on": ago(0)})
        self.conn.rollback()
        self.assertEqual(self.day(), ago(5))
        self.edit(ago(11), anyway=True)
        self.assertEqual(self.day(), ago(11))

    def test_with_the_same_day_nothing_is_logged(self):
        self.edit(ago(0))
        self.assertEqual(self.lines("edited"), [])

    def test_one_never_sent_has_none(self):
        job = self.add(source_id="2")
        with self.assertRaisesRegex(ValueError, "hasn't been sent"):
            tracking.edit(self.conn, job, {"applied_on": ago(1)}, CFG)


class OnThePageItself(OnThePage, Days):
    def test_today_is_filled_in_and_one_key_records_it(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.focus("#drawer button.primary:text-is('I applied')")
            page.keyboard.press("Enter")
            page.wait_for_selector("dialog.applied-question[open]")
            shown = page.input_value("dialog.applied-question input[type=date]")
            page.keyboard.press("Enter")
            page.wait_for_selector("#drawer button.primary:text-is('Got a reply')")
            return shown, dialogs
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), (ago(0), []))
        self.assertEqual(self.day(), ago(0))

    def test_a_day_before_from_the_panel_and_the_desk_and_put_right_in_edit(self):
        for where in ("#drawer .job-actions", ".ready-desk"):
            with self.subTest(where):
                def look(page, dialogs, where=where):
                    page.set_default_timeout(8000)
                    page.wait_for_selector(where)
                    support.i_applied(page, f"{where} button:text-is('I applied')", None)
                    page.fill("dialog.applied-question input[type=date]", ago(3))
                    page.click("dialog.applied-question button:text-is('Record it')")
                    page.wait_for_selector("#toast:not([hidden])")
                    page.wait_for_function("() => stateDrawn === stateAsked")
                    said = self.day()
                    page.evaluate(f"openJob({self.job})")
                    page.wait_for_selector("#drawer button.primary:text-is('Got a reply')")
                    page.click("#drawer details.more summary")
                    page.click("#drawer .more-menu button:text-is('Edit')")
                    box = "#drawer .edit-form label:has-text('Applied on') input"
                    shown = page.input_value(box)
                    page.fill(box, ago(12))
                    page.click("#drawer .edit-form button:text-is('Save changes')")
                    page.wait_for_selector("#toast:has-text('applied on')")
                    moved = self.day()
                    page.click("#toast button:text-is('Undo')")
                    page.wait_for_function("(day) => document.querySelector('#drawer .edit-form') && state.jobs.some((j) => shortDate(j.applied_at) === shortDate(day))", arg=ago(3))
                    return said, shown, moved, self.day(), len(dialogs), dialogs[0]
                *days, asked, question = self.on_page(look, "#pipeline/ready" if where == ".ready-desk" else f"#job-{self.job}")
                self.assertEqual((days, asked), ([ago(3), ago(3), ago(12), ago(3)], 1))
                self.assertIn("Pyrite found this posting on", question)
                self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL, sent_files = NULL, undo = NULL WHERE id = ?", (self.job,))
                self.conn.commit()

    def test_cancel_records_nothing_and_so_does_no_to_a_day_before_it_was_found(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            support.i_applied(page, answer="Cancel")
            support.i_applied(page, answer=None)
            page.fill("dialog.applied-question input[type=date]", ago(12))
            page.click("dialog.applied-question button:text-is('Record it')")
            still = page.is_visible("dialog.applied-question[open]")
            page.fill("dialog.applied-question input[type=date]", ago(-1))
            page.click("dialog.applied-question button:text-is('Record it')")
            still = still and page.is_visible("dialog.applied-question[open]")
            page.keyboard.press("Escape")
            page.wait_for_selector("dialog.applied-question", state="detached")
            return still, len(dialogs), page.evaluate("() => document.activeElement.textContent")
        self.assertEqual(self.on_page(look, f"#job-{self.job}", accept=False), (True, 1, "I applied"))
        self.assertNothingSent()


def label(day: date) -> str:
    """A day as the page shows it, in the browser's own English."""
    return f"{day:%b} {day.day}" + (f", {day.year}" if day.year != date.today().year else "")


class AsSoonAsItsRecorded(OnThePage, Days):
    def test_the_page_has_the_day_given_before_its_next_state(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            held = support.Held(page, "**/api/state*")
            support.i_applied(page, answer=None)
            page.fill("dialog.applied-question input[type=date]", ago(3))
            page.click("dialog.applied-question button:text-is('Record it')")
            page.wait_for_function("(id) => state.jobs.find((j) => j.id === id).status === 'applied'", arg=self.job)
            job = page.evaluate("(id) => { const j = state.jobs.find((one) => one.id === id); return [appliedDay(j), j.days_since_applied, j.next_action_date]; }", self.job)
            held.go()
            return job
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), [ago(3), 3, ago(3 - CFG["run"]["follow_up_days"])])


class AddedAgain(Days):
    def test_a_posting_already_tracked_answers_with_the_day_it_was_sent(self):
        self.conn.execute("UPDATE jobs SET url = 'https://contoso.example/jobs/1' WHERE id = ?", (self.job,))
        self.conn.commit()
        self.press(date=ago(4))
        job = self.row()
        answer = postings.add_posting(self.conn, CFG, {"company": job["company"], "title": job["title"], "url": job["url"], "applied_on": ago(2)})
        self.assertEqual((answer["application"], answer["applied_day"], answer["applied_at"]), ("kept", ago(4), job["applied_at"]))


class OnATrip(OnThePage, Days):
    """The page read in another time zone than you applied in shows the day you applied, as the work search record has it,
    and not the day the stamp falls on there (#951)."""

    SENT = date.today() - timedelta(days=20)
    # Sent from Chicago late in the evening and read in Tokyo, and sent from Tokyo in the morning and read in Los Angeles.
    TRIPS = (("Asia/Tokyo", f"{SENT + timedelta(days=1)}T04:30:00+00:00", SENT + timedelta(days=1)),
             ("America/Los_Angeles", f"{SENT - timedelta(days=1)}T23:00:00+00:00", SENT - timedelta(days=1)))

    @staticmethod
    def day(on):
        """A day without its year, which the page adds to one in another year than its own. Around New Year that's another one
        in Tokyo than here, so read() takes the year out."""
        return f"{on:%b} {on.day}"

    TODAY = "() => new Date().toLocaleDateString('en-CA')"

    def setUp(self):
        super().setUp()
        self.conn.execute("DELETE FROM events")
        self.conn.execute("DELETE FROM jobs")
        heard = support.local_noon(ago(6))
        self.sent = {}
        for number, (status, more) in enumerate({
                "applied": {}, "responded": {"response_at": heard}, "interviewing": {"response_at": heard, "interview_at": heard},
                "offer": {"response_at": heard, "interview_at": heard, "offer_at": heard},
                "rejected": {"response_at": heard, "closed_out_at": heard}}.items(), 10):
            self.sent[status] = self.add(source_id=str(number), company="Contoso", title=f"Data Engineer {number}", status=status,
                                         first_seen=support.local_noon(ago(40)), status_changed_at=heard, applied_day=self.SENT.isoformat(), **more)
            store.log_event(self.conn, self.sent[status], "applied")
        # Two the page tells apart by the day each was sent, and a draft of a third listing of theirs.
        self.conn.execute("UPDATE jobs SET title = 'Data Engineer' WHERE id IN (?, ?)", (self.sent["applied"], self.sent["responded"]))
        store.log_event(self.conn, self.sent["applied"], "reply_detected", 'a@contoso.example: "Your application"')
        store.log_event(self.conn, self.sent["responded"], "reply_detected", 'a@contoso.example: "Your application"')
        self.draft = self.add(source_id="30", company="Contoso", title="Data Engineer", status="ready", first_seen=support.local_noon(ago(5)))
        self.new = self.add(source_id="31", company="Contoso", title="Data Engineer", first_seen=support.local_noon(ago(5)))

    def read(self, places, zone):
        """What the page at each place says, its tooltips too, in a browser in that time zone."""
        def look(page, dialogs):
            away = page.context.browser.new_context(timezone_id=zone, locale="en-US", viewport={"width": 1400, "height": 1000})
            there = away.new_page()
            there.add_init_script(support.COUNT_ASKS)
            there.set_default_timeout(10000)
            said = {}
            self.today = date.fromisoformat(there.evaluate(self.TODAY))
            for name, (where, ready) in places.items():
                there.goto("about:blank")
                there.goto(page.url.split("#")[0] + where)
                there.wait_for_function("() => typeof state !== 'undefined' && state && state.jobs")
                there.wait_for_selector(ready)
                support.settled(there)
                if name in ("overview", "documents", "activity"):  # The panel's parts.
                    there.click(f"#drawer [role=tab][data-tab={name}]")
                said[name] = there.evaluate("""() => [document.body.innerText, ...[...document.querySelectorAll('[title]')]
                    .filter((el) => el.offsetParent).map((el) => el.title)].join('\\n').replace(/\\s+/g, ' ')""")
            away.close()
            return {name: re.sub(r"\b([A-Z][a-z]{2} \d{1,2}), \d{4}(?!\d)", r"\1", words) for name, words in said.items()}
        return self.on_page(look)

    def test_every_page_has_the_day_the_record_has(self):
        panel = (f"#job-{self.sent['applied']}", "#drawer .job-number")
        right = self.day(self.SENT)
        places = {
            "Companies": ("#companies/contoso", ".company-detail"), "Closed": ("#archive", "#archive tbody tr[data-id]"),
            "Waiting": ("#pipeline/waiting", ".waiting-row"), "Replied": ("#pipeline/replied", ".replied-card .replied-entry"),
            "Interviewing": ("#pipeline/interviewing", ".interviewing-story"), "Offer": ("#pipeline/offer", ".offer-steps"),
            "Ready": ("#pipeline/ready", ".ready-desk"), "overview": panel, "documents": panel, "activity": panel,
            "prospect": (f"#job-{self.new}", "#drawer .job-number"),
        }
        words = {"Companies": f"applied {right}", "Closed": right, "Waiting": f"Applied {right}", "Replied": f"{right} You applied",
                 "Interviewing": f"{right} Applied", "Offer": f"Applied {right}", "Ready": f"here on {right}",
                 "overview": f"Applied {right} (", "documents": f"You applied on {right}", "activity": f"{right}Applied", "prospect": f"here on {right}"}
        for zone, stamp, wrong in self.TRIPS:
            self.conn.execute("UPDATE jobs SET applied_at = ? WHERE applied_day IS NOT NULL", (stamp,))
            self.conn.execute("UPDATE events SET ts = ? WHERE kind = 'applied'", (stamp,))
            for name, said in self.read(places, zone).items():
                with self.subTest(name, zone=zone):
                    self.assertIn(words[name], said)
                    self.assertNotRegex(said, rf"{self.day(wrong)}\b")

    def test_a_reply_an_interview_or_an_offer_recorded_with_it_is_on_its_day(self):
        right = self.day(self.SENT)
        places = {"Replied": ("#pipeline/replied", ".replied-card .replied-entry"), "Interviewing": ("#pipeline/interviewing", ".interviewing-story"),
                  "Offer": ("#pipeline/offer", ".offer-steps"), "Companies": ("#companies/contoso", ".company-detail")}
        words = {"Replied": [f"Heard back {right}, the day you applied · {{ago}}"], "Interviewing": [f"Interviewing since {right}"],
                 "Offer": [f"Interviewing since {right}", f"Replied {right}", "The offer came {ago}."], "Companies": [f"applied {right}"]}
        for zone, stamp, wrong in self.TRIPS:
            self.conn.execute("UPDATE jobs SET applied_at = ? WHERE applied_day IS NOT NULL", (stamp,))
            self.conn.execute("UPDATE jobs SET status_changed_at = applied_at, response_at = applied_at WHERE id IN (?, ?, ?)",
                              (self.sent["responded"], self.sent["interviewing"], self.sent["offer"]))
            self.conn.execute("UPDATE jobs SET interview_at = applied_at WHERE id IN (?, ?)", (self.sent["interviewing"], self.sent["offer"]))
            self.conn.execute("UPDATE jobs SET offer_at = applied_at WHERE id = ?", (self.sent["offer"],))
            self.conn.execute("UPDATE events SET ts = ? WHERE kind = 'applied'", (stamp,))
            for name, said in self.read(places, zone).items():
                with self.subTest(name, zone=zone):
                    for each in words[name]:
                        self.assertIn(each.replace("{ago}", f"{(self.today - self.SENT).days} days ago"), said)
                    self.assertNotRegex(said, rf"{self.day(wrong)}\b")

    def test_a_job_closed_on_a_trip_is_on_the_day_it_closed_there(self):
        day = date.today() - timedelta(days=9)
        panel = (f"#job-{self.sent['rejected']}", "#drawer .job-number")
        places = {"Closed": ("#archive", "#archive tbody tr[data-id]"), "Companies": ("#companies/contoso", ".company-detail"),
                  "overview": panel, "activity": panel, "Offer": ("#pipeline/offer", ".offer-steps")}
        words = {"Closed": self.day(day), "Companies": f"closed {self.day(day)}", "overview": f"Heard back {self.day(day)}",
                 "activity": f"{self.day(day)}Rejected", "Offer": f"Accepted {self.day(day)}"}
        self.conn.execute("DELETE FROM events")
        self.conn.execute("UPDATE jobs SET applied_at = ? WHERE applied_day IS NOT NULL", (support.local_noon(self.SENT),))
        self.conn.execute("UPDATE jobs SET status = 'accepted' WHERE id = ?", (self.sent["offer"],))
        store.log_event(self.conn, self.sent["rejected"], "rejected")
        for (zone, _, _), clock, off in zip(self.TRIPS, ("04:30", "23:00"), (1, -1), strict=True):
            wrong = day + timedelta(days=off)
            stamp = f"{wrong}T{clock}:00+00:00"
            self.conn.execute("UPDATE jobs SET closed_out_at = ?, closed_out_day = ?, status_changed_at = ? WHERE id IN (?, ?)",
                              (stamp, day.isoformat(), stamp, self.sent["rejected"], self.sent["offer"]))
            self.conn.execute("UPDATE jobs SET response_at = ? WHERE id = ?", (stamp, self.sent["rejected"]))
            self.conn.execute("UPDATE events SET ts = ?", (stamp,))
            for name, said in self.read(places, zone).items():
                with self.subTest(name, zone=zone):
                    self.assertIn(words[name], said)
                    self.assertNotRegex(said, rf"{self.day(wrong)}\b")
        # A day an earlier closing left behind isn't this one's.
        self.conn.execute("UPDATE jobs SET closed_out_day = ? WHERE id = ?", ((day - timedelta(days=30)).isoformat(), self.sent["rejected"]))
        self.assertIn(f"closed {self.day(wrong)}", self.read({"Companies": places["Companies"]}, zone)["Companies"])

    def test_one_passed_on_a_trip_and_never_sent_is_on_the_day_you_passed_there(self):
        day = date.today() - timedelta(days=9)
        stamp = f"{day + timedelta(days=1)}T04:30:00+00:00"
        self.conn.execute("UPDATE jobs SET status = 'passed', status_changed_at = ?, closed_out_at = ?, closed_out_day = ? WHERE id = ?",
                          (stamp, stamp, day.isoformat(), self.new))
        said = self.read({"Closed": ("#archive", "#archive tbody tr[data-id]")}, "Asia/Tokyo")["Closed"]
        self.assertIn(self.day(day), said)
        self.assertNotRegex(said, rf"{self.day(day + timedelta(days=1))}\b")

    def test_one_from_before_the_day_was_kept_goes_by_its_stamp(self):
        zone, stamp, read = self.TRIPS[0]
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = NULL WHERE applied_day IS NOT NULL", (stamp,))
        said = self.read({"Companies": ("#companies/contoso", ".company-detail"), "Waiting": ("#pipeline/waiting", ".waiting-row"),
                          "Closed": ("#archive", "#archive tbody tr[data-id]")}, zone)
        self.assertIn(f"applied {self.day(read)}", said["Companies"])
        self.assertIn(f"Applied {self.day(read)}", said["Waiting"])
        self.assertIn(self.day(read), said["Closed"])


if __name__ == "__main__":
    unittest.main()
