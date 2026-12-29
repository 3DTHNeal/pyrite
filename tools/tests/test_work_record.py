"""The work search record stays what it was: a day you applied, a contact or a week you may have certified doesn't move by
itself, whatever zone or year it's read in, and one application recorded as two jobs is one once you say so."""
import re
import time
import unittest
import unittest.mock as mock
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from support import CFG, CODE_ROOT, Base, local_noon

from pyrite import companies, discover, export, interviews, market, outcomes, outreach, postings, recorded_twice, server, store, tracking, worksearch
from test_job_panel import Panel
from test_upkeep import zone

HOME, EAST, WEST = "PST8PDT,M3.2.0,M11.1.0", "EST5EDT,M3.2.0,M11.1.0", "HST10"
RULE = {"work_search": {"per_week": 3, "week_starts": "sunday", "claim_start": "2026-12-20"}}


@contextmanager
def at(stamp: str):
    """store.now() at a time given with its offset, for what's stamped as it's pressed."""
    moment = datetime.fromisoformat(stamp).astimezone(UTC).isoformat(timespec="seconds")
    with mock.patch.object(store, "now", return_value=moment), mock.patch.object(tracking, "now", return_value=moment):
        yield


@unittest.skipUnless(hasattr(time, "tzset"), "Only POSIX can change the time zone of a running Python.")
class AnotherZone(Base):
    """An application sent late in the evening, read on a trip east or west (its day was worked out again each time)."""

    def sent(self, stamp: str, **kw) -> int:
        job = self.add(company=kw.pop("company", "Contoso"), title=kw.pop("title", "Firmware Engineer"), status="ready", **kw)
        with zone(HOME), at(stamp):
            store.set_status(self.conn, job, "applied")
        return job

    def record(self, today=date(2027, 1, 15)):
        """What each reader of the day has: the weeks' counts, the days, the file, the export and Edit."""
        weeks = {week["start"]: week["count"] for week in worksearch.weeks(self.conn, RULE, today) if week["count"]}
        days = {item["id"]: item["day"].isoformat() for item in worksearch.activities(self.conn, today)}
        jobs = self.conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
        return (weeks, days, worksearch.csv_text(self.conn, RULE, today), export.rows(self.conn, date(2026, 12, 1), date(2027, 1, 9)),
                [server._as_shown(job, tracking.APPLIED_ON) for job in jobs])

    def test_a_trip_moves_no_application(self):
        late = self.sent("2027-01-09T23:30:00-08:00")
        self.sent("2026-12-31T23:50:00-08:00", source_id="2", company="Quillmesh")
        early = self.sent("2027-01-01T00:20:00-08:00", source_id="3", company="Ternbase")
        with zone(HOME):
            home = self.record()
        self.assertEqual(home[0], {"2026-12-27": 2, "2027-01-03": 1})
        self.assertEqual((home[1][f"applied-{late}"], home[1][f"applied-{early}"]), ("2027-01-09", "2027-01-01"))
        for away in (EAST, WEST):
            with self.subTest(away), zone(away):
                self.assertEqual(self.record(), home)

    def test_how_long_ago_it_was_sent_is_counted_from_that_day(self):
        with zone(HOME):
            day = datetime.now().astimezone().date() - timedelta(days=7)
            late = datetime.combine(day, datetime.min.time().replace(hour=23, minute=30)).astimezone().isoformat()
        job = self.sent(late, first_seen="2026-12-01T12:00:00+00:00")
        for where in (HOME, EAST):
            with self.subTest(where), zone(where):
                state = server.build_state(self.conn, CFG)
                shown = next(row for row in state["jobs"] if row["id"] == job)
                self.assertEqual((state["stats"]["applied_week"], shown["days_since_applied"]),
                                 (0, (datetime.now().astimezone().date() - day).days))

    def test_undo_of_what_the_version_before_an_update_did_keeps_the_day(self):
        # What it kept for Undo has no day of its own, so the application lost its day and moved with the next trip.
        late, days = "2026-12-20T23:30:00-08:00", tuple(store.DAY_OF.values())

        def by_the_old_version(job):
            kept = store.get_job(self.conn, job)["undo"]
            for part in ("fields", "after"):
                kept = self.conn.execute(f"SELECT json_remove(?, {', '.join('?' * len(days))})", (kept, *(f"$.{part}.{day}" for day in days))).fetchone()[0]
            self.conn.execute("UPDATE jobs SET undo = ? WHERE id = ?", (kept, job))

        def day(job):
            return store.get_job(self.conn, job)["applied_day"]
        with zone(HOME):
            sent = self.sent(late, first_seen="2026-12-01T12:00:00+00:00")
            before = tracking.before_change(self.conn, sent)
            store.set_status(self.conn, sent, "rejected")
            tracking.keep_undo(self.conn, sent, before)
            by_the_old_version(sent)
            tracking.undo(self.conn, sent)
            job = store.get_job(self.conn, sent)
            self.assertEqual((job["applied_day"], job["closed_out_day"], job["status"]), ("2026-12-20", None, "applied"))
            tracking.move_day_applied(self.conn, store.get_job(self.conn, sent), "2026-12-18", None)
            by_the_old_version(sent)
            tracking.undo(self.conn, sent)
            self.assertEqual(day(sent), "2026-12-20")
            unsent = self.add(source_id="2", company="Quillmesh", status="ready")
            before = tracking.before_change(self.conn, unsent)
            store.set_status(self.conn, unsent, "applied")
            tracking.keep_undo(self.conn, unsent, before)
            by_the_old_version(unsent)
            tracking.undo(self.conn, unsent)
            self.assertIsNone(day(unsent))

    def test_one_taken_off_stays_off_and_comes_back_on_its_day(self):
        job = self.sent("2027-01-09T23:30:00-08:00")
        with zone(HOME):
            worksearch.remove(self.conn, f"applied-{job}")
        with zone(EAST):
            self.assertEqual(worksearch.activities(self.conn, date(2027, 1, 15)), [])
            worksearch.remove(self.conn, f"applied-{job}", undo=True)
            self.assertEqual([item["day"] for item in worksearch.activities(self.conn, date(2027, 1, 15))], [date(2027, 1, 9)])

    def test_the_day_put_right_away_from_home_is_the_one_on_the_record(self):
        job = self.sent("2026-12-20T23:30:00-08:00", first_seen="2026-12-01T12:00:00+00:00")
        with zone(EAST):
            self.assertEqual(server._as_shown(store.get_job(self.conn, job), tracking.APPLIED_ON), "2026-12-20")
            self.assertIsNone(tracking.move_day_applied(self.conn, store.get_job(self.conn, job), "2026-12-20", None), "no change")
            self.assertEqual(tracking.move_day_applied(self.conn, store.get_job(self.conn, job), "2026-12-21", None),
                             "Applied on: 2026-12-20 → 2026-12-21")
        with zone(HOME):
            self.assertEqual(server._as_shown(store.get_job(self.conn, job), tracking.APPLIED_ON), "2026-12-21")
            tracking.undo(self.conn, job)
            self.assertEqual(server._as_shown(store.get_job(self.conn, job), tracking.APPLIED_ON), "2026-12-20")

    def test_one_recorded_after_it_was_sent_keeps_the_day_you_gave(self):
        job = self.add(company="Contoso", source_key="manual")
        with zone("NZST-12"):
            tracking.record_applied(self.conn, job, "2026-12-15", "")
        for away in (HOME, WEST):
            with self.subTest(away), zone(away):
                self.assertEqual(server._as_shown(store.get_job(self.conn, job), tracking.APPLIED_ON), "2026-12-15")

    def test_a_round_called_off_by_a_late_rejection_isnt_counted_on_a_trip(self):
        job = self.sent("2026-12-28T10:00:00-08:00")
        with zone(HOME):
            with at("2027-01-04T09:00:00-08:00"):
                number = interviews.add_round(self.conn, job, {"at": "2027-01-10", "kind": "onsite"})
            self.conn.execute("UPDATE rounds SET created_at = '2027-01-04T17:00:00+00:00' WHERE id = ?", (number,))
            with at("2027-01-09T23:30:00-08:00"):
                store.set_status(self.conn, job, "rejected")
        for where in (HOME, EAST):
            with self.subTest(where), zone(where):
                self.assertEqual([item["kind"] for item in worksearch.activities(self.conn, date(2027, 1, 15))], ["application"])


class CalledOff(Base):
    """An interview called off on the morning of its day was counted that afternoon, and Reopen counted one from weeks before."""

    @contextmanager
    def pressed(self, stamp: str):
        """What's pressed at a time here."""
        with at(datetime.fromisoformat(stamp).astimezone().isoformat()), mock.patch.object(interviews, "now", side_effect=lambda: store.now()):
            yield

    def booked(self, day: str, stamp: str, applied: str = "2026-12-01", **kw) -> int:
        job = self.add(status="applied", applied_at=local_noon(applied), applied_day=applied, **{"company": "Lakeside Motors", "title": "Mechanic", **kw})
        with self.pressed(stamp):
            store.set_status(self.conn, job, "interviewing")
            interviews.add_round(self.conn, job, {"at": day, "kind": "onsite"})
        return job

    def move(self, job: int, stamp: str, status: str, **kw) -> None:
        with self.pressed(stamp):
            store.set_status(self.conn, job, status, **kw)

    def record(self, now: str) -> tuple[list[str], list[str]]:
        """The days of the interviews counted by then, and of those named as not."""
        moment = datetime.fromisoformat(now)
        return ([item["day"].isoformat() for item in worksearch.activities(self.conn, moment.date(), moment) if item["kind"] == "interview"],
                [row["day"] for row in worksearch.called_off(self.conn, None, moment.date(), moment)])

    def test_one_called_off_that_morning_isnt_counted_that_afternoon(self):
        for number, status in enumerate(("withdrawn", "rejected", "accepted")):
            with self.subTest(status):
                self.conn.execute("DELETE FROM rounds")
                job = self.booked("2027-01-04T15:00", "2027-01-04T09:05", source_id=str(number))
                self.move(job, "2027-01-04T09:06", status)
                self.assertEqual(self.record("2027-01-04T16:00"), ([], ["2027-01-04"]))

    def test_one_booked_for_after_the_day_you_took_an_offer_isnt_counted(self):
        job = self.booked("2027-01-06T10:00", "2027-01-02T09:00")
        self.move(job, "2027-01-04T09:00", "accepted")
        self.assertEqual(self.record("2027-01-07T09:00"), ([], ["2027-01-06"]))
        self.assertEqual(self.record("2027-01-05T09:00"), ([], []))

    def test_reopen_or_any_later_status_puts_none_back(self):
        job = self.booked("2026-12-15T15:00", "2026-12-08T09:00")
        self.move(job, "2026-12-08T09:05", "withdrawn")
        off = ([], ["2026-12-15"])
        self.assertEqual(self.record("2026-12-21T09:00"), off)
        for day, status in ((21, "applied"), (22, "interviewing"), (23, "rejected"), (24, "applied"), (25, "ghosted"), (26, "responded")):
            with self.subTest(status):
                self.move(job, f"2026-12-{day}T09:00", status)
                self.assertEqual(self.record(f"2026-12-{day}T10:00"), off)

    def test_a_reply_added_late_doesnt_put_one_back(self):
        # Dated before you withdrew, so its line says nothing of when the job was opened again.
        job = self.booked("2026-12-15T15:00", "2026-12-06T09:00")
        self.move(job, "2026-12-08T09:05", "withdrawn")
        self.move(job, "2026-12-21T09:00", "responded", on=date(2026, 12, 7))
        self.assertEqual(self.record("2026-12-21T10:00"), ([], ["2026-12-15"]))
        self.move(job, "2026-12-22T09:00", "interviewing")
        self.assertEqual(self.record("2026-12-22T10:00"), ([], ["2026-12-15"]))

    def test_what_was_held_still_counts(self):
        morning = self.booked("2027-01-04T10:00", "2027-01-02T09:00")
        self.move(morning, "2027-01-04T16:00", "rejected")
        self.assertEqual(self.record("2027-01-05T09:00"), (["2027-01-04"], []))
        self.conn.execute("DELETE FROM rounds")
        since = self.booked("2027-01-04T15:00", "2027-01-02T09:00", source_id="since")
        self.conn.execute("DELETE FROM rounds")
        self.move(since, "2027-01-04T09:00", "rejected")
        with self.pressed("2027-01-04T17:00"):
            interviews.add_round(self.conn, since, {"at": "2027-01-04T15:00", "kind": "onsite"})
        self.assertEqual(self.record("2027-01-05T09:00"), (["2027-01-04"], []), "one added after the closing was held")
        self.conn.execute("DELETE FROM rounds")
        back = self.booked("2026-12-22T15:00", "2026-12-05T09:00", source_id="back")
        self.move(back, "2026-12-08T09:00", "withdrawn")
        self.move(back, "2026-12-21T09:00", "applied")
        self.assertEqual(self.record("2026-12-21T10:00"), ([], []))
        self.assertEqual(self.record("2026-12-23T10:00"), (["2026-12-22"], []), "one after it was opened again was held")

    def test_with_only_the_day_known_that_day_counts(self):
        job = self.booked("2027-01-04T15:00", "2027-01-02T09:00")
        self.move(job, "2027-01-05T09:00", "rejected", on=date(2027, 1, 4))
        self.assertEqual(self.record("2027-01-05T10:00"), (["2027-01-04"], []))
        self.conn.execute("DELETE FROM rounds")
        untimed = self.booked("2027-01-04", "2027-01-02T09:00", source_id="2")
        self.move(untimed, "2027-01-04T09:00", "rejected")
        self.assertEqual(self.record("2027-01-05T10:00"), (["2027-01-04"], []))

    def test_undo_of_the_closing_puts_it_back_on(self):
        job = self.booked("2026-12-15T15:00", "2026-12-08T09:00")
        with self.pressed("2026-12-08T09:05"):
            before = tracking.before_change(self.conn, job)
            store.set_status(self.conn, job, "withdrawn")
            tracking.keep_undo(self.conn, job, before)
        with mock.patch.object(tracking, "_too_long_ago", return_value=False):
            tracking.undo(self.conn, job)
        self.assertEqual(self.record("2026-12-21T09:00"), (["2026-12-15"], []))

    def test_no_last_contact_and_no_interview_comes_of_one(self):
        job = self.booked("2026-12-15T15:00", "2026-12-08T09:00")
        self.move(job, "2026-12-08T09:05", "withdrawn")
        self.assertNotIn(job, companies._touched(self.conn)[1])
        row, = export.rows(self.conn)
        self.assertEqual((row["Outcome"], row["First interview"]), ("You withdrew after a reply", ""))
        with self.pressed("2026-12-20T09:00"):
            interviews.add_round(self.conn, job, {"at": "2026-12-07T15:00", "kind": "phone_screen"})
        self.assertEqual(companies._touched(self.conn)[1][job], "2026-12-07")
        self.assertEqual(export.rows(self.conn)[0]["Outcome"], "You withdrew after an interview")


class AContactsYear(Base):
    """A note logged for a day last January was counted this January (its line had no year)."""

    def test_a_note_dated_last_january_stays_there(self):
        job = self.add(company="Contoso", status="responded", applied_at="2026-01-05T17:00:00+00:00", response_at="2026-01-12T17:00:00+00:00")
        with mock.patch.object(store, "now", return_value="2027-01-20T17:00:00+00:00"), mock.patch.object(store, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2027, 1, 20, 9, tzinfo=UTC)
            store.log_outreach(self.conn, job, on="2026-01-18", to="Wen", note="Asked about the team.")
        contact = next(item for item in worksearch.activities(self.conn, date(2027, 1, 20)) if item["kind"] == "contact")
        self.assertEqual((contact["day"], contact["contact"]), (date(2026, 1, 18), "Wen. Asked about the team"))
        self.assertEqual({week["count"] for week in worksearch.weeks(self.conn, {}, date(2027, 1, 20))}, {0})
        note, = outreach._sent(self.conn, job)
        self.assertEqual(outreach._sent_day(note), date(2026, 1, 18))
        self.assertEqual(outreach.SENT_TO.match(note["detail"]).group(1), "Wen. Asked about the team.")

    def test_a_line_is_read_with_its_year_and_one_from_before_as_it_was(self):
        logged = date(2027, 1, 20)
        for line, read in (("On Jan 18, 2026, to Wen.", (date(2026, 1, 18), "Wen.")), ("On Jan 18, 2026.", (date(2026, 1, 18), "")),
                           ("On Jan 21, 2027. Sent late.", (date(2027, 1, 21), "Sent late.")), ("On Feb 29, 2027.", None),
                           ("On Jan 18, to Wen.", (date(2027, 1, 18), "Wen.")), ("On Jan 18, to 2026 Partners.", (date(2027, 1, 18), "2026 Partners.")),
                           ("On Jan 21.", (date(2026, 1, 21), ""))):
            with self.subTest(line):
                self.assertEqual(worksearch._outreach(line, logged), read)


LINK = "https://contoso.wd1.myworkdayjobs.com/careers/job/Fresno-CA/Firmware-Engineer_R-1001"
TODAY = date(2027, 1, 7)


class RecordedTwice(Base):
    """One posting on record as two applications counted twice everywhere, and one answer settles all of it (#942)."""

    def sent(self, source_id, day, status="applied", **kw):
        kw = {"company": "Contoso", "title": "Firmware Engineer", "url": LINK, **kw}
        return self.add(source_id=str(source_id), status=status, applied_at=local_noon(day), applied_day=day, **kw)

    def two(self, **second):
        return self.sent(1, "2026-12-15"), self.sent(2, "2026-12-29", **{"url": f"{LINK}/apply", **second})

    def asked(self):
        return [pair["jobs"] for pair in recorded_twice.pairs(self.conn)]

    def counted(self):
        """Each count the pair was in: the page's own, the reply rate's, the company's, the export's and the record's."""
        state = server.build_state(self.conn, {**CFG, **RULE})
        company = companies.of_job(self.conn, {"company": "Contoso"})
        return {"applied": state["stats"]["applied"], "awaiting": state["stats"]["awaiting"], "listed": len([j for j in state["jobs"] if j["company"] == "Contoso"]),
                "company": company["sent"], "export": len(export.rows(self.conn, date(2026, 12, 1), TODAY)),
                "record": len([i for i in worksearch.activities(self.conn, TODAY) if i["kind"] == "application"]),
                "file": worksearch.csv_text(self.conn, RULE, TODAY).count("Applied for a job"),
                "before": len(server._applied_by_company(self.conn)[outcomes.company_key("Contoso")])}

    def test_to_do_and_work_search_ask_it_in_the_same_words(self):
        first, second = self.two()
        said = f"Contoso, Firmware Engineer: jobs {first} and {second} are the same posting, so it counts as two applications."
        orders = [order for order in server.build_state(self.conn, {**CFG, **RULE})["orders"] if order["kind"] == "Recorded twice"]
        self.assertEqual([(order["text"], order["pair"], order["can_join"], order["detail"]) for order in orders], [(said, [first, second], True, "")])
        self.assertEqual([pair["said"] for pair in worksearch.view(self.conn, RULE, TODAY)["twice"]], [said])

    def test_one_answer_settles_every_count_and_undo_puts_it_all_back(self):
        first, second = self.two()
        store.log_event(self.conn, second, store.REPLY_DETECTED, "From: Wen | Subject: Your application | Date: 2027-01-05 10:00 UTC")
        self.assertEqual(set(self.counted().values()), {2})
        before = self.everything()
        answer = recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual(answer["said"], f"Recorded as one application, job {first}. This changes the week of Dec 27, 2026 on your work search record.")
        self.assertEqual(set(self.counted().values()), {1})
        self.assertEqual(self.asked(), [])
        self.assertEqual([event["detail"] for event in self.conn.execute("SELECT * FROM events WHERE job_id = ? AND kind = 'recorded_twice'", (second,))],
                         [f"The application is job {first}."])
        self.assertEqual(sorted(store.open_replies(self.conn)), [first], "its mail still waits, on the one that's kept")
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(set(self.counted().values()), {2})
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.asked(), [[first, second]])

    def everything(self):
        return [[tuple(row) for row in self.conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2")] for table in ("jobs", "events", "rounds", "work_search_off", "meta")]

    def taken(self):
        return sorted(tuple(row) for row in self.conn.execute("SELECT activity, day FROM work_search_off"))

    def test_applied_twice_is_never_asked_again_unless_undone(self):
        first, second = self.two()
        counts = self.counted()
        self.assertEqual(recorded_twice.answer(self.conn, RULE, [first, second], False, TODAY)["said"], "Kept as two applications. You won't be asked again.")
        self.assertEqual((self.asked(), self.counted()), ([], counts))
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(self.asked(), [[first, second]])

    def test_the_one_that_got_further_is_kept(self):
        for number, (one, other, kept) in enumerate((
                ({}, {}, 0), ({"response_at": local_noon("2027-01-02")}, {}, 0), ({}, {"status": "responded", "response_at": local_noon("2027-01-02")}, 1),
                ({"status": "responded", "response_at": local_noon("2027-01-02")}, {"status": "interviewing", "response_at": local_noon("2027-01-02"), "interview_at": local_noon("2027-01-03")}, 1),
                ({"status": "withdrawn", "closed_out_at": local_noon("2026-12-20")}, {}, 1))):
            with self.subTest(number):
                link = LINK.replace("1001", f"20{number}")
                pair = [self.sent(f"{number}a", "2026-12-15", url=link, **one), self.sent(f"{number}b", "2026-12-29", url=link, **other)]
                recorded_twice.answer(self.conn, {}, pair, True, TODAY)
                self.assertEqual([store.get_job(self.conn, job)["joined_to"] for job in pair],
                                 [None, pair[0]] if not kept else [pair[1], None])

    def test_one_still_open_is_kept_over_a_closed_one_however_far_that_got(self):
        replied = {"response_at": local_noon("2026-12-20")}
        for number, (one, other, kept) in enumerate((
                ({"status": "withdrawn", **replied}, {}, 1), ({}, {"status": "rejected", **replied}, 0),
                ({"status": "rejected", **replied, "interview_at": local_noon("2026-12-21")}, {"status": "responded", "response_at": local_noon("2027-01-02")}, 1),
                ({"status": "ghosted"}, {"status": "rejected", **replied}, 1), ({"status": "ghosted"}, {"status": "ghosted"}, 0),
                # An offer you took is no longer open, and it's still the application.
                ({}, {"status": "accepted", **replied, "offer_at": local_noon("2027-01-02")}, 1))):
            with self.subTest(number):
                link = LINK.replace("1001", f"50{number}")
                pair = [self.sent(f"{number}a", "2026-12-15", url=link, **one), self.sent(f"{number}b", "2026-12-16", url=link, **other)]
                recorded_twice.answer(self.conn, {}, pair, True, TODAY)
                self.assertEqual([job for job in pair if store.get_job(self.conn, job)["joined_to"] is None], [pair[kept]])

    def test_the_one_kept_takes_the_others_reply_so_no_count_loses_it(self):
        """Withdrawn after a reply, then found waiting under its other link: the waiting one is kept, and it was answered."""
        first, second = self.two()
        store.set_status(self.conn, first, "responded", at=local_noon("2026-12-31"))
        store.set_status(self.conn, first, "withdrawn")
        self.conn.execute("UPDATE jobs SET undo = NULL")
        before, stats = self.everything(), server.build_state(self.conn, CFG)["stats"]
        self.assertEqual((stats["heard"], stats["replied"], stats["awaiting"]), (1, 1, 1))
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        kept, stats = store.get_job(self.conn, second), server.build_state(self.conn, CFG)["stats"]
        self.assertEqual((kept["joined_to"], kept["status"], kept["response_at"]), (None, "applied", local_noon("2026-12-31")))
        self.assertEqual((stats["heard"], stats["replied"], stats["awaiting"], stats["applied"], stats["reply_rate"]), (1, 1, 1, 1, 100))
        industry, = market.view(self.conn, {"promote": {"mentions_needed": 1, "industry": [{"name": "Motion", "companies": ["Contoso"]}]}}, TODAY)["industries"]
        self.assertEqual([industry["seen"][key] for key in ("applied", "replied")], [1, 1])
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(self.everything(), before)

    def test_a_closed_ones_interview_goes_with_it_and_isnt_asked_for_again(self):
        first, second = self.two()
        interviews.add_round(self.conn, first, {"at": "2026-12-18", "kind": "onsite"})
        self.conn.execute("UPDATE rounds SET created_at = ?", (local_noon("2026-12-17"),))
        store.set_status(self.conn, first, "rejected", at=local_noon("2026-12-20"))
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual(store.get_job(self.conn, first)["joined_to"], second)
        self.assertIn(second, interviews.interviewed(self.conn))
        self.assertEqual(worksearch.undated(self.conn), [], "its round is on the other's record")
        self.assertEqual([item["kind"] for item in worksearch.activities(self.conn, TODAY)], ["interview", "application"])

    def test_undo_keeps_a_reply_logged_since_and_an_earlier_one_there_before(self):
        for number, (had, moved, left) in enumerate(((None, True, "2027-01-06"), (None, False, None), ("2027-01-03", True, "2027-01-03"))):
            with self.subTest(number):
                link = LINK.replace("1001", f"60{number}")
                closed = self.sent(f"{number}a", "2026-12-15", url=link, status="rejected", response_at=local_noon("2026-12-20"))
                waiting = self.sent(f"{number}b", "2026-12-16", url=link, response_at=local_noon(had) if had else None)
                recorded_twice.answer(self.conn, RULE, [closed, waiting], True, TODAY)
                self.assertEqual(store.get_job(self.conn, waiting)["response_at"], local_noon("2026-12-20"))
                if moved:
                    store.set_status(self.conn, waiting, "responded", at=local_noon("2027-01-06"))
                recorded_twice.undo(self.conn, [closed, waiting])
                self.assertEqual(store.get_job(self.conn, waiting)["response_at"], local_noon(left) if left else None)

    def test_a_reply_with_no_day_on_record_gives_the_one_kept_none(self):
        """One added after it ended has the day it was sent for its reply, which says nothing of when that came."""
        first, second = self.two(status="rejected", response_at=local_noon("2026-12-29"))
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        kept = store.get_job(self.conn, first)
        self.assertEqual(kept["response_at"], kept["applied_at"])

    def test_the_day_applied_isnt_held_to_a_reply_the_other_came_to(self):
        """One turned down in November, and one sent in December: the day it was sent can still be put right."""
        first = self.sent(1, "2026-11-10", status="rejected", response_at=local_noon("2026-11-20"))
        second = self.sent(2, "2026-12-10", url=f"{LINK}/apply", first_seen=local_noon("2026-11-01"))
        move = lambda day: tracking.move_day_applied(self.conn, store.get_job(self.conn, second), day, None)
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual(move("2026-12-08"), "Applied on: 2026-12-10 → 2026-12-08")
        third = self.sent(3, "2026-11-05", status="rejected", response_at=local_noon("2026-11-15"))
        recorded_twice.answer(self.conn, RULE, [second, third], True, TODAY)
        self.assertEqual(store.get_job(self.conn, second)["response_at"], local_noon("2026-11-15"))
        self.assertEqual(move("2026-12-07"), "Applied on: 2026-12-08 → 2026-12-07")
        # Nor is the day of a move.
        self.assertEqual(tracking.day_moved(self.conn, store.get_job(self.conn, second), "rejected", "2026-12-07"), date(2026, 12, 7))

    def test_the_day_applied_is_still_held_to_a_reply_of_its_own(self):
        first = self.sent(1, "2026-11-10", status="rejected", response_at=local_noon("2026-11-20"))
        second = self.sent(2, "2026-12-10", url=f"{LINK}/apply", status="responded", response_at=local_noon("2026-12-14"), first_seen=local_noon("2026-11-01"))
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual(store.get_job(self.conn, second)["response_at"], local_noon("2026-11-20"))
        with self.assertRaisesRegex(ValueError, "can't be after the reply on record, Dec 14"):
            tracking.move_day_applied(self.conn, store.get_job(self.conn, second), "2026-12-15", None)
        self.assertTrue(tracking.move_day_applied(self.conn, store.get_job(self.conn, second), "2026-12-13", None))

    def test_two_that_both_moved_on_cant_be_joined(self):
        first = self.sent(1, "2026-12-15", status="interviewing", interview_at=local_noon("2027-01-02"))
        second = self.sent(2, "2026-12-29")
        interviews.add_round(self.conn, second, {"at": "2027-01-06", "kind": "onsite"})
        pair, = recorded_twice.pairs(self.conn)
        self.assertEqual((pair["can_join"], pair["why"]), (False, "Both have moved on, so Pyrite can't join them."))
        with self.assertRaisesRegex(ValueError, "Both have moved on"):
            recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        recorded_twice.answer(self.conn, RULE, [first, second], False, TODAY)
        self.assertEqual(self.asked(), [])

    def test_which_pairs_are_asked_about(self):
        text = "Write firmware for the controllers on our line, in C, with a scope on the bench. " * 3
        elsewhere = "https://jobs.example.com/contoso/firmware"
        for number, (one, other, same) in enumerate((
                ({"company": "Contoso, Inc.", "description": text}, {"url": elsewhere, "description": text}, True),
                ({"description": text}, {"url": elsewhere, "description": ""}, False),
                ({"description": ""}, {"url": elsewhere, "description": ""}, False),
                ({"description": text}, {"url": elsewhere, "description": text, "company": "Quillmesh"}, False),
                ({"description": text}, {"url": elsewhere, "description": text, "title": "Test Engineer"}, False),
                ({"description": text}, {"url": LINK.replace("1001", "1002"), "description": text}, False),  # Another opening, by its number.
                ({}, {"url": ""}, False), ({"url": "not a link"}, {"url": "not a link"}, False))):
            with self.subTest(number):
                self.conn.execute("DELETE FROM events")
                self.conn.execute("DELETE FROM jobs")
                pair = [self.sent("a", "2026-12-15", **{"description": "", **one}), self.sent("b", "2026-12-29", **{"description": "", **other})]
                self.assertEqual(self.asked(), [pair] if same else [])

    def test_three_are_asked_about_two_at_a_time_and_lead_to_the_one_kept(self):
        first, second = self.two()
        third = self.sent(3, "2027-01-02", status="responded", response_at=local_noon("2027-01-05"))
        self.assertEqual(self.asked(), [[first, second]])
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual(self.asked(), [[first, third]])
        recorded_twice.answer(self.conn, RULE, [first, third], True, TODAY)
        self.assertEqual((self.asked(), set(self.counted().values()) - {0}), ([], {1}))
        self.assertEqual(store.application_of(self.conn, second), third)
        self.assertEqual(postings.tracked_by_url(self.conn, LINK)["id"], third)
        self.assertEqual(postings.tracked_by_role(self.conn, "Contoso", "Firmware Engineer")["id"], third)

    def test_one_already_taken_off_the_record_leaves_the_other_on_it(self):
        for gone in (0, 1):
            with self.subTest(gone):
                pair = [self.sent(f"{gone}{n}", day, url=LINK.replace("1001", f"30{gone}")) for n, day in enumerate(("2026-12-15", "2026-12-29"))]
                worksearch.remove(self.conn, f"applied-{pair[gone]}")
                before = self.taken()
                recorded_twice.answer(self.conn, RULE, pair, True, TODAY)
                self.assertEqual([item["id"] for item in worksearch.activities(self.conn, TODAY) if item["job_id"] in pair], [f"applied-{pair[0]}"])
                recorded_twice.undo(self.conn, pair)
                self.assertEqual(self.taken(), before)

    def test_the_day_put_right_while_they_are_one_leaves_one_on_the_record(self):
        """The one kept was off the record, and goes off it again on the day it has by then, not the day it had."""
        first, second = self.two()
        worksearch.remove(self.conn, f"applied-{first}")
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        tracking.edit(self.conn, first, {"applied_on": "2026-12-17"}, {**CFG, **RULE})
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual([item["id"] for item in worksearch.activities(self.conn, TODAY)], [f"applied-{second}"])
        self.assertEqual(self.taken(), [(f"applied-{first}", "2026-12-17")])
        tracking.undo(self.conn, first)
        self.assertEqual(self.taken(), [(f"applied-{first}", "2026-12-15")])
        # And the second record's own note stays its own.
        worksearch.remove(self.conn, f"applied-{first}", undo=True)
        worksearch.remove(self.conn, f"applied-{second}")
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        tracking.edit(self.conn, first, {"applied_on": "2026-12-18"}, {**CFG, **RULE})
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual([(item["id"], str(item["day"])) for item in worksearch.activities(self.conn, TODAY)], [(f"applied-{first}", "2026-12-18")])

    def test_the_weeks_are_named_only_with_work_search_on_and_once_past(self):
        for number, (days, rule, said) in enumerate(((("2026-12-15", "2027-01-05"), RULE, ""), (("2026-12-15", "2026-12-29"), {"work_search": {"claiming": False}}, ""),
                                 (("2025-12-15", "2025-12-23"), RULE, " This changes the week of Dec 21, 2025 on your work search record."))):
            with self.subTest(days=days, rule=rule):
                pair = [self.sent(f"{number}{day}", day, url=LINK.replace("1001", f"400{number}")) for day in days]
                self.assertEqual(recorded_twice.answer(self.conn, rule, pair, True, TODAY)["said"], f"Recorded as one application, job {pair[0]}.{said}")

    def test_a_reached_out_note_on_either_stays_on_the_record(self):
        first, second = self.two()
        store.log_outreach(self.conn, second, on=date.today().isoformat(), to="Wen")
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual([item["job_id"] for item in worksearch.activities(self.conn, date.today()) if item["kind"] == "contact"], [second])

    def test_nothing_moves_the_one_put_aside(self):
        first, second = self.two(status="ghosted", closed_out_at=local_noon("2027-01-03"))
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        row = tuple(store.get_job(self.conn, second))
        with self.assertRaisesRegex(ValueError, f"This was recorded twice. The application is job {first}."):
            store.set_status(self.conn, second, "rejected")
        for action in ({"action": "status", "status": "rejected"}, {"action": "note", "notes": "x"}, {"action": "undo"}):
            with self.subTest(action), self.assertRaisesRegex(ValueError, f"The application is job {first}"):
                server.apply_action(self.conn, second, action, CFG)
        discover._reopen_if_closed(self.conn, store.get_job(self.conn, second), store.now())
        self.assertEqual(tuple(store.get_job(self.conn, second)), row)

    def ahead(self, days, job, kind="take_home", **fields):
        """A round this many days from now, which is what To do goes by."""
        return interviews.add_round(self.conn, job, {"at": (date.today() + timedelta(days=days)).isoformat(), "kind": kind, **fields})

    def to_do(self, job):
        return sorted((order["kind"], order.get("round_id")) for order in server.build_state(self.conn, {**CFG, **RULE})["orders"]
                      if order.get("job_id") == job and order["kind"] in ("Upcoming", "Act now", "How it went"))

    def test_the_rounds_of_the_job_put_aside_go_to_the_one_kept(self):
        # Its panel has no rounds, so one that's over asked how it went with nowhere to write it.
        first, second = self.two()
        soon, over = self.ahead(1, second), self.ahead(-2, second)
        before = self.everything()
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual((self.to_do(first), self.to_do(second)), ([("How it went", over), ("Upcoming", soon)], []))
        self.assertEqual(store.get_job(self.conn, first)["next_action"], "Take-home")
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(self.everything(), before)

    def test_what_you_did_with_them_meanwhile_goes_back_with_them(self):
        first, second = self.two()
        soon, over = self.ahead(1, second), self.ahead(-2, second)
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        interviews.update_round(self.conn, first, over, {"notes": "Asked for a driver."})
        own = self.ahead(3, first)
        later = (date.today() + timedelta(days=5)).isoformat()
        interviews.update_round(self.conn, first, soon, {"at": later})
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual([(row["id"], row["notes"]) for row in interviews.rounds(self.conn, second)], [(over, "Asked for a driver."), (soon, "")])
        self.assertEqual([row["id"] for row in interviews.rounds(self.conn, first)], [own])
        self.assertEqual([store.get_job(self.conn, job)["next_action_date"] for job in (first, second)],
                         [(date.today() + timedelta(days=3)).isoformat(), later])

    def test_a_next_step_goes_where_the_one_kept_has_none_and_is_told_of_where_it_has(self):
        day = (date.today() + timedelta(days=1)).isoformat()
        said = f" Job {{}}'s next step stays on it, since job {{}} has its own: Send the portfolio, {interviews._day_words(day)}."
        for at, (ours, moves) in enumerate(((("", None), True), (("Follow up", "2027-01-20"), True), (("Call Wen", "2027-01-20"), False),
                                            (("Send the portfolio", day), False))):
            with self.subTest(ours):
                link = f"https://careers.contoso.example/jobs/{at}"
                first, second = (self.sent(f"{at}-{n}", f"2026-12-{15 + n}", "responded", title=f"Engineer {at}", url=link) for n in (1, 2))
                self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (*ours, first))
                self.conn.execute("UPDATE jobs SET next_action = 'Send the portfolio', next_action_date = ? WHERE id = ?", (day, second))
                before = self.everything()
                answer = recorded_twice.answer(self.conn, {}, [first, second], True, TODAY)["said"]
                kept = store.get_job(self.conn, first)
                self.assertEqual((kept["next_action"], kept["next_action_date"]), ("Send the portfolio", day) if moves else ours)
                week = " This changes the week of Dec 13, 2026 on your work search record."
                self.assertEqual(answer, f"Recorded as one application, job {first}.{week}" + (said.format(second, first) if ours[0] == "Call Wen" else ""))
                recorded_twice.undo(self.conn, [first, second])
                self.assertEqual(self.everything(), before)

    def test_a_next_step_you_changed_since_stays_on_undo(self):
        first, second = self.two()
        self.ahead(1, second)
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.conn.execute("UPDATE jobs SET next_action = 'Call Wen', next_action_date = '2027-01-20' WHERE id = ?", (first,))
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual([store.get_job(self.conn, job)["next_action"] for job in (first, second)], ["Call Wen", "Take-home"])

    def test_removing_the_one_kept_leaves_the_other_its_rounds(self):
        first = self.sent(1, "2026-12-15", source_key="manual")
        second = self.sent(2, "2026-12-29")
        theirs, own = self.ahead(1, second), self.ahead(2, first)
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        self.assertEqual([row["id"] for row in interviews.rounds(self.conn, first)], [theirs, own])
        tracking.remove(self.conn, first)
        self.assertEqual([row["id"] for row in interviews.rounds(self.conn, second)], [theirs])

    def test_removing_the_one_kept_makes_the_other_the_application_again(self):
        first = self.sent(1, "2026-12-15", source_key="manual")
        second = self.sent(2, "2026-12-29")
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        tracking.remove(self.conn, first)
        self.assertIsNone(store.get_job(self.conn, second)["joined_to"])
        self.assertEqual(self.conn.execute("SELECT detail FROM events WHERE job_id = ? ORDER BY id DESC", (second,)).fetchone()[0],
                         f"Job {first} was removed, so this is the application again.")
        self.assertEqual(self.asked(), [])

    def test_a_second_press_says_it_was_answered(self):
        first, second = self.two()
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        with self.assertRaisesRegex(ValueError, "already"):
            recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        recorded_twice.undo(self.conn, [first, second])
        with self.assertRaisesRegex(ValueError, "already"):
            recorded_twice.undo(self.conn, [first, second])

    def test_the_first_ones_i_applied_cant_be_undone_under_it(self):
        first = self.add(source_id="1", company="Contoso", title="Firmware Engineer", url=LINK, status="ready")
        server.apply_action(self.conn, first, {"action": "status", "status": "applied"}, CFG)
        second = self.sent(2, date.today().isoformat())
        kept = store.get_job(self.conn, first)["undo"]
        recorded_twice.answer(self.conn, RULE, [first, second], True, TODAY)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            tracking.undo(self.conn, first)
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(store.get_job(self.conn, first)["undo"], kept)

    def test_only_the_store_asks_what_was_sent(self):
        """Each module that asked for itself was one more place to count the same application twice."""
        package = CODE_ROOT / "tools" / "pyrite"
        asks = [path.relative_to(package).as_posix() for path in sorted(package.rglob("*.py"))
                if re.search(r"applied_at IS NOT NULL", path.read_text(encoding="utf-8"))]
        self.assertEqual(asks, ["store.py"])


class RecordedTwiceOnThePage(Panel):
    """To do asks it once, and the job put aside says which is the application and takes it back (#942)."""

    def test_to_do_settles_it_and_the_job_put_aside_takes_it_back(self):
        day = local_noon(date.today() - timedelta(days=1))
        first, second = (self.add(source_id=f"r{at}", company="Contoso", title="Firmware Engineer", status="applied", applied_at=day, url=url)
                         for at, url in enumerate((LINK, f"{LINK}/apply")))
        self.conn.commit()
        item = "#orders li:has(.kind-recorded-twice)"

        def look(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('todo'); }")
            page.wait_for_selector(item)
            asked, fits = page.inner_text(item), page.evaluate("document.body.scrollWidth <= innerWidth")
            page.click(f"{item} button:text-is('It was one application')")
            page.wait_for_selector(item, state="detached")
            said = page.inner_text("#toast span")
            listed = page.evaluate("() => state.jobs.filter((j) => j.company === 'Contoso').map((j) => j.id)")
            # The job put aside is in no list, so the line that names it is the way to it, and to its Undo.
            page.evaluate(f"() => openJob({first})")
            page.click("#drawer [role=tab]:text-is('Activity')")
            page.focus(f".timeline button:text-is('Job {second}')")
            line = page.inner_text(f".timeline li:has(button:text-is('Job {second}')) .detail")
            page.keyboard.press("Enter")
            page.wait_for_selector("#recorded-twice")
            aside = page.inner_text("#recorded-twice p"), page.locator("#drawer .job-actions").count()
            page.click("#recorded-twice button:text-is('Undo')")
            page.wait_for_selector("#recorded-twice", state="detached")
            page.wait_for_selector("#drawer .job-actions")
            page.evaluate("() => closeDrawer()")
            page.wait_for_selector(item)
            return asked, fits, said, listed, aside, line
        asked, fits, said, listed, aside, line = self.panel(look, "Overview", width=390)
        self.assertTrue(fits)
        self.assertIn(f"Contoso, Firmware Engineer: jobs {first} and {second} are the same posting, so it counts as two applications.", asked)
        self.assertTrue(said.startswith(f"Recorded as one application, job {first}."), said)
        self.assertEqual(line, f"Job {second} is a second record of this application.")
        self.assertEqual((listed, aside), ([first], (f"Recorded twice. The application is job {first}.", 0)))


class PastMidnight(Panel):
    """A page left open past midnight kept yesterday as today: what you did went under yesterday, and the real day was refused."""

    def setUp(self):
        super().setUp()
        self.today = date.today()
        self.last_night = datetime.combine(self.today - timedelta(days=1), datetime.min.time().replace(hour=23, minute=58))

    def look(self, page, do):
        """The tab drawn just before midnight, and `do`, just after it."""
        def drawn(route):
            answer = route.fetch()
            route.fulfill(response=answer, json={**answer.json(), "today": (self.today - timedelta(days=1)).isoformat()})
        page.route("**/api/work-search", drawn)
        page.clock.set_fixed_time(self.last_night)
        page.evaluate("() => { closeDrawer(); showTab('worksearch'); }")
        page.wait_for_selector("#work-log-panel")
        self.assertEqual(page.input_value("#work-log-panel [aria-label='When']"), (self.today - timedelta(days=1)).isoformat())
        page.fill("#work-log-panel [aria-label='Employer or event']", "Dane job fair")
        page.select_option("#work-log-panel [aria-label='What you did']", "job_fair")
        page.clock.set_fixed_time(self.last_night + timedelta(minutes=5))
        do(page)
        page.click("#work-log-panel button:text-is('Log it')")
        page.wait_for_function("() => !document.querySelector(\"#work-log-panel [aria-label='Employer or event']\").value")
        page.unroute_all(behavior="ignoreErrors")

    def logged(self, do=lambda page: None) -> list[str]:
        with mock.patch.object(server, "load_config", return_value={**CFG, "work_search": {**RULE["work_search"], "claiming": True, "claim_start": None}}):
            self.panel(lambda page, _dialogs: self.look(page, do), "Overview")
        return [row["day"] for row in self.conn.execute("SELECT day FROM work_search ORDER BY id")]

    def test_an_activity_left_on_today_goes_under_the_day_you_press(self):
        self.assertEqual(self.logged(), [self.today.isoformat()])

    def test_the_new_day_can_be_picked(self):
        def pick(page):
            page.fill("#work-log-panel [aria-label='When']", self.today.isoformat())
        self.assertEqual(self.logged(pick), [self.today.isoformat()])

    def test_a_day_you_picked_stays(self):
        def pick(page):
            page.fill("#work-log-panel [aria-label='When']", (self.today - timedelta(days=3)).isoformat())
            page.fill("#work-log-panel [aria-label='When']", (self.today - timedelta(days=1)).isoformat())
        self.assertEqual(self.logged(pick), [(self.today - timedelta(days=1)).isoformat()])

    def test_reached_out_is_on_the_day_you_press(self):
        job = self.add(source_id="sent", company="Contoso", status="applied", applied_at=local_noon(self.today - timedelta(days=2)))
        self.conn.commit()

        def look(page, _dialogs):
            page.clock.set_fixed_time(self.last_night)
            page.evaluate(f"() => openJob({job})")
            page.wait_for_selector("#reaching-out input[type=date]")
            before = page.input_value("#reaching-out input[type=date]")
            page.clock.set_fixed_time(self.last_night + timedelta(minutes=3))
            page.click("#reaching-out button:text-is('Reached out')")
            page.wait_for_selector("#reaching-out p:has-text('Logged in the timeline')")
            return before
        self.assertEqual(self.panel(look, "Overview"), (self.today - timedelta(days=1)).isoformat())
        note, = outreach._sent(self.conn, job)
        self.assertEqual(outreach._sent_day(note), self.today)


if __name__ == "__main__":
    unittest.main()
