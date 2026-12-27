"""The work search record stays what it was: a day you applied, a contact or a week you may have certified doesn't move by
itself, whatever zone or year it's read in, and one application recorded as two jobs is one once you say so."""
import time
import unittest
import unittest.mock as mock
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

from support import CFG, Base, local_noon

from pyrite import export, interviews, outreach, server, store, tracking, worksearch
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
