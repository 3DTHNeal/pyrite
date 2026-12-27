"""What a job's next step is once the hours go by, a step of your own is cleared or the job is reopened, and what the
Offer page makes of it: the day an offer needs you by, and the jobs still in play beside it."""
import json
from datetime import UTC, date, datetime, timedelta

import support
from support import CFG

import test_announce
from pyrite import interviews, offers, server, store

assert support  # imported first, for the throwaway workspace


class Stepped(test_announce.InTheBrowser):
    """Holds no tests of its own."""

    def day(self, days):
        return (date.today() + timedelta(days=days)).isoformat()

    def sent(self, company, status="interviewing", ago=20, **kw):
        at = (datetime.now(UTC) - timedelta(days=ago)).isoformat(timespec="seconds")
        return self.add(source_id=company, company=company, title="Controls Engineer", status=status, applied_at=at,
                        interview_at=at if status == "interviewing" else None, **kw)

    def book(self, job, at, kind="final", who=""):
        """A round, booked ahead and left to pass if its day has gone."""
        soon = max(at, self.day(1))
        number = interviews.add_round(self.conn, job, {"at": soon, "kind": kind, "with_whom": who})
        if at != soon:
            row = {"kind": kind, "with_whom": who, "at": at}
            self.conn.execute("UPDATE rounds SET at = ? WHERE id = ?", (at, number))
            if store.get_job(self.conn, job)["next_action"] == interviews.label({**row, "at": soon}):
                self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (interviews.label(row), at[:10], job))
        return number

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)

    def offered(self, company, answer=None, ago=1, **kw):
        job = self.sent(company, "offer", offer_at=(datetime.now(UTC) - timedelta(days=ago)).isoformat(timespec="seconds"), **kw)
        if answer is not None:
            self.conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps({"base": 160000, "per": "year", "answer_by": self.day(answer)}), job))
        return job

    def step(self, job):
        row = store.get_job(self.conn, job)
        return row["next_action"] or "", row["next_action_date"]


class AsTheHoursGoBy(Stepped):
    def moved(self, *rounds, at, status="interviewing"):
        """The step a job with these rounds has at `at`, having had the first one's."""
        job = self.sent(f"Quillmesh {rounds} {at}", status)
        for when, kind in rounds:
            self.conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, ?, '', '', ?)", (job, when, kind, store.now()))
        first = {"at": rounds[0][0], "kind": rounds[0][1], "with_whom": ""}
        self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (interviews.label(first), rounds[0][0][:10], job))
        interviews.move_on(self.conn, at)
        return self.step(job)

    def test_after_the_first_of_two_rounds_the_second_is_the_step(self):
        noon = datetime.combine(date.today(), datetime.min.time()).replace(hour=12)
        today, later = noon.date().isoformat(), self.day(2)
        for rounds, said in (
                ([(f"{today}T09:00", "panel"), (f"{today}T14:00", "technical")], ("Technical, 2:00 PM", today)),
                ([(f"{today}T09:00", "panel"), (f"{today}T10:00", "onsite"), (f"{today}T14:00", "technical")], ("Technical, 2:00 PM", today)),
                ([(f"{self.day(-1)}T09:00", "panel"), (f"{later}T14:00", "technical")], ("Technical, 2:00 PM", later)),
                ([(f"{today}T09:00", "panel"), (later, "technical")], ("Technical", later)),
                # The first is still ahead, may still be ahead, or was the last.
                ([(f"{today}T13:00", "panel"), (f"{today}T14:00", "technical")], ("Panel, 1:00 PM", today)),
                ([(today, "panel"), (f"{today}T14:00", "technical")], ("Panel", today)),
                ([(f"{today}T09:00", "panel"), (f"{today}T10:00", "technical")], ("Panel, 9:00 AM", today)),
                ([(f"{self.day(-3)}T09:00", "panel")], ("Panel, 9:00 AM", self.day(-3)))):
            with self.subTest(rounds):
                self.assertEqual(self.moved(*rounds, at=noon), said)

    def test_a_step_you_changed_isnt_the_rounds_any_more(self):
        noon = datetime.combine(date.today(), datetime.min.time()).replace(hour=12)
        today = noon.date().isoformat()
        for text, on in (("Send references", today), ("Panel, 9:00 AM", self.day(4))):
            with self.subTest(text):
                job = self.sent(text)
                for at, kind in ((f"{today}T09:00", "panel"), (f"{today}T14:00", "technical")):
                    self.conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, ?, '', '', ?)", (job, at, kind, store.now()))
                self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (text, on, job))
                interviews.move_on(self.conn, noon)
                self.assertEqual(self.step(job), (text, on))

    def test_the_page_has_it_the_next_time_its_read(self):
        # The first was yesterday at midnight, so it's over whatever the hour, and the second is days off.
        job = self.sent("Quillmesh")
        self.book(job, f"{self.day(-1)}T00:00", "panel")
        self.conn.execute("INSERT INTO rounds (job_id, at, kind, with_whom, notes, created_at) VALUES (?, ?, 'technical', '', '', ?)",
                          (job, f"{self.day(2)}T10:00", store.now()))
        self.conn.commit()
        found = next(one for one in server._state_now()["jobs"] if one["id"] == job)
        self.assertEqual((found["next_action"], found["next_action_date"]), ("Technical, 10:00 AM", self.day(2)))
        # And it stays the round's, so taking that round off takes the step with it.
        last = interviews.rounds(self.conn, job)[-1]["id"]
        interviews.delete_round(self.conn, job, last)
        self.assertEqual(self.step(job), ("", None))

    def test_an_offers_answer_day_takes_the_place_of_a_round_thats_over(self):
        held, ahead, none, own = (self.offered(name, answer=answer) for name, answer in (
            ("Brightwater Motion", 9), ("Halcyon Instruments", 9), ("Ternbase", None), ("Quillmesh", 9)))
        self.book(held, f"{self.day(-4)}T10:00")
        self.book(ahead, f"{self.day(2)}T10:00")
        self.book(none, f"{self.day(-4)}T10:00")
        self.conn.execute("UPDATE jobs SET next_action = 'Send references', next_action_date = ? WHERE id = ?", (self.day(1), own))
        self.conn.commit()
        server._state_now()
        self.assertEqual({job: self.step(job) for job in (held, ahead, none, own)}, {
            held: (offers.ANSWER_STEP, self.day(9)), ahead: ("Final round, 10:00 AM", self.day(2)),
            none: ("Final round, 10:00 AM", self.day(-4)), own: ("Send references", self.day(1))})

    def test_terms_saved_after_the_last_round_set_the_step(self):
        job = self.offered("Brightwater Motion")
        self.book(job, f"{self.day(-4)}T10:00")
        self.act(job, action="offer_terms", terms={"base": 160000, "answer_by": self.day(9)})
        self.assertEqual(self.step(job), (offers.ANSWER_STEP, self.day(9)))


class BackOnceCleared(Stepped):
    def own_and_cleared(self, job):
        self.act(job, action="next_action", text="Send references", date=self.day(1))
        self.assertEqual(self.step(job), ("Send references", self.day(1)))
        self.act(job, action="next_action", text="", date="")
        return self.step(job)

    def test_with_your_own_step_cleared_the_booked_round_is_the_step_again(self):
        job = self.sent("Halcyon Instruments")
        self.book(job, f"{self.day(9)}T10:00", "onsite")
        self.assertEqual(self.own_and_cleared(job), ("Onsite, 10:00 AM", self.day(9)))

    def test_and_an_offers_day_to_answer_by(self):
        job = self.offered("Halcyon Instruments")
        self.act(job, action="offer_terms", terms={"answer_by": self.day(9)})
        self.assertEqual(self.own_and_cleared(job), (offers.ANSWER_STEP, self.day(9)))
        # A round with them before it comes first.
        self.book(job, f"{self.day(3)}T10:00")
        self.assertEqual(self.own_and_cleared(job), ("Final round, 10:00 AM", self.day(3)))

    def test_with_neither_it_stays_cleared(self):
        for name, status, rounds in (("Quillmesh", "interviewing", []), ("Ternbase", "interviewing", [self.day(-3)]), ("Contoso", "applied", [])):
            with self.subTest(name):
                job = self.sent(name, status)
                for at in rounds:
                    self.book(job, at)
                self.assertEqual(self.own_and_cleared(job), ("", None))

    def test_a_day_alone_is_still_a_step_of_your_own(self):
        job = self.sent("Halcyon Instruments")
        self.book(job, f"{self.day(9)}T10:00", "onsite")
        self.act(job, action="next_action", text="", date=self.day(1))
        self.assertEqual(self.step(job), ("", self.day(1)))

    def test_withdrawn_by_mistake_and_reopened_the_booked_round_is_there(self):
        job = self.sent("Halcyon Instruments")
        self.book(job, f"{self.day(9)}T10:00", "onsite")
        self.act(job, action="status", status="withdrawn")
        self.assertEqual(self.step(job), ("", None))
        self.act(job, action="reopen", note="")
        self.assertEqual(self.step(job), ("Onsite, 10:00 AM", self.day(9)))
        self.act(job, action="heard_back", kind="interview")
        self.assertEqual(self.step(job), ("Onsite, 10:00 AM", self.day(9)))
        # The same from a terminal, which goes straight there.
        store.set_status(self.conn, job, "withdrawn")
        store.set_status(self.conn, job, "interviewing")
        self.assertEqual(self.step(job), ("Onsite, 10:00 AM", self.day(9)))

    def test_reopened_with_only_a_round_thats_over_it_follows_up_as_before(self):
        job = self.sent("Halcyon Instruments")
        self.book(job, f"{self.day(-2)}T10:00", "onsite")
        self.act(job, action="status", status="withdrawn")
        self.act(job, action="reopen", note="")
        self.assertEqual(self.step(job)[0], "Follow up")


# What the Offer page says of the days: its line, each card's next step, and each row still in play.
DAYS = """() => ({
  lede: document.querySelector("#stage-page .stage-lede").textContent,
  steps: [...document.querySelectorAll("#stage-page .offer-card")].map((card) => card.querySelector('[data-edit="next"] .offer-body > p').textContent),
  cards: [...document.querySelectorAll("#stage-page .offer-card")].map((card) => card.querySelector(".offer-co").textContent),
  rows: Object.fromEntries([...document.querySelectorAll("#stage-page .offer-play-row")].map((row) => [row.querySelector(".offer-co").textContent,
    [...row.querySelectorAll(".offer-play-meta .pill")].map((pill) => pill.textContent).filter((text) => text.startsWith("After "))])),
})"""


class OfferDays(Stepped):
    def said(self):
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#stage-page .offer-card")
            return page.evaluate(DAYS)
        return self.browse(look, "#pipeline/offer")

    def short(self, days):
        day = date.today() + timedelta(days=days)
        return f"{day:%b} {day.day}" + (f", {day.year}" if day.year != date.today().year else "")

    def test_a_round_thats_over_isnt_the_offers_day(self):
        job = self.offered("Brightwater Motion", answer=9)
        self.book(job, f"{self.day(-4)}T10:00")
        for name, days in (("Halcyon Instruments", 8), ("Quillmesh", 12)):
            self.book(self.sent(name), f"{self.day(days)}T10:00", "onsite")
        found = self.said()
        self.assertIn("with your answer due in 9 days", found["lede"].replace("its next step", "your answer due"))
        self.assertNotIn("ago", found["lede"] + found["steps"][0])
        self.assertEqual(found["rows"], {"Halcyon Instruments": [], "Quillmesh": [f"After {self.short(9)}"]})

    def test_an_offer_whose_step_was_cleared_before_has_its_day_again(self):
        # Clearing a step used to leave the job with none, and the card then asked for the day its terms have.
        self.offered("Brightwater Motion", answer=5)
        found = self.said()
        self.assertIn("In 5 days", found["steps"][0])
        self.assertNotIn("No date yet", found["steps"][0])

    def test_with_no_day_to_answer_by_it_asks_for_one(self):
        job = self.offered("Brightwater Motion")
        self.book(job, f"{self.day(-4)}T10:00")
        self.book(self.sent("Halcyon Instruments"), f"{self.day(8)}T10:00", "onsite")
        found = self.said()
        self.assertTrue(found["lede"].startswith("An offer from Brightwater Motion. Set the day they need an answer by"), found["lede"])
        self.assertTrue(found["steps"][0].startswith("No date yet."), found["steps"])
        self.assertEqual(found["rows"], {"Halcyon Instruments": []})

    def test_two_offers_go_by_their_answers_and_a_round_ahead_marks_no_job_late(self):
        first, second = self.offered("Brightwater Motion", answer=9), self.offered("Ternbase", answer=6)
        self.book(first, f"{self.day(-4)}T10:00")
        self.book(second, f"{self.day(-1)}T10:00")
        self.book(self.sent("Halcyon Instruments"), f"{self.day(5)}T10:00", "onsite")
        found = self.said()
        self.assertEqual(found["cards"], ["Ternbase", "Brightwater Motion"])
        self.assertIn("in 6 days", found["lede"])
        # A call with one of them tomorrow is the first date, and still nothing a job has to beat.
        self.book(self.offered("Quillmesh", answer=12), f"{self.day(1)}T10:00", "hiring_manager")
        found = self.said()
        self.assertEqual((found["cards"][0], found["rows"]), ("Quillmesh", {"Halcyon Instruments": []}))
        self.assertIn("tomorrow", found["lede"])


class ToldOfTheOffer(Stepped):
    TOLD = """() => Object.fromEntries([...document.querySelectorAll("#stage-page .offer-play-row")].map((row) =>
        [row.querySelector(".offer-co").textContent, row.querySelector(".offer-play-act").textContent.replace(/ \\w{3} \\d+(, \\d+)?$/, "")]))"""

    def acts(self, page):
        """What each row still in play has at its end, once the records it asks for are in."""
        page.wait_for_function("() => [...stageDetailCache.values()].every((one) => one.detail) && [...document.querySelectorAll('.offer-play-row')].length")
        return page.evaluate(self.TOLD)

    def test_only_what_i_told_them_logs_says_so(self):
        self.offered("Brightwater Motion")
        thanked, told, both = (self.sent(name) for name in ("Quill Robotics", "Halcyon Instruments", "Ternbase"))
        note = "Told them about an offer."
        for job, said in ((thanked, "Thanked them for the interview."), (told, note), (both, note), (both, "Thanked them for the interview.")):
            self.act(job, action="reached_out", date="", to="Sam Lee" if said != note else "", note=said)
        self.conn.commit()
        self.assertEqual(self.browse(self.acts, "#pipeline/offer"), {"Quill Robotics": "I told them", "Halcyon Instruments": "Told them", "Ternbase": "Told them"})

    def test_a_second_offer_is_news_to_tell_again(self):
        self.offered("Brightwater Motion", ago=5)
        told = self.sent("Quill Robotics")
        self.act(told, action="reached_out", date="", to="", note="Told them about an offer.")
        self.conn.execute("UPDATE events SET ts = ? WHERE kind = 'reached_out'", ((datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds"),))
        self.conn.commit()
        self.assertEqual(self.browse(self.acts, "#pipeline/offer"), {"Quill Robotics": "Told them"})
        self.offered("Ternbase", ago=1)
        self.conn.commit()
        self.assertEqual(self.browse(self.acts, "#pipeline/offer"), {"Quill Robotics": "I told them"})

    def test_enter_twice_tells_one_employer(self):
        self.offered("Brightwater Motion")
        for days, name in enumerate(("Quill Robotics", "Halcyon Instruments", "Ternbase"), start=2):
            self.book(self.sent(name), f"{self.day(days)}T10:00")
        self.conn.commit()

        def look(page):
            page.wait_for_selector(".offer-play-row button:text-is('I told them')")
            page.locator(".offer-play-row", has_text="Quill Robotics").locator("button:text-is('I told them')").focus()
            page.keyboard.press("Enter")
            page.wait_for_selector(".offer-play-row .pill:has-text('Told them')")
            support.settled(page)
            row = page.evaluate("() => (document.activeElement.closest('.offer-play-row') || { textContent: '' }).textContent")
            page.keyboard.press("Enter")
            support.settled(page)
            return row
        self.assertIn("Quill Robotics", self.browse(look, "#pipeline/offer"))
        told = [row["company"] for row in self.conn.execute("SELECT company FROM events JOIN jobs ON jobs.id = job_id WHERE kind = 'reached_out'")]
        self.assertEqual(told, ["Quill Robotics"])


if __name__ == "__main__":
    import unittest
    unittest.main()


class TheOldYear(Stepped):
    """A round typed with last year's number, as in January: it reads right but for the weekday."""

    def setUp(self):
        super().setUp()
        self.job = self.sent("Contoso", ago=4)
        self.applied = date.today() - timedelta(days=4)
        self.conn.commit()

    def page_day(self, day):
        return f"{day:%b} {day.day}, {day.year}"

    def pressed(self, answer, *steps):
        """What was asked, what the last of `steps` found and the job's rounds, as they're done on the job's panel."""
        def look(page):
            page.wait_for_selector("#drawer .rounds-block")
            page.evaluate("(yes) => { window.wasAsked = []; window.confirm = (said) => { window.wasAsked.push(said); return yes; }; }", answer)
            found = [step(page) for step in steps]
            return page.evaluate("() => window.wasAsked"), found[-1]
        asked, last = self.browse(look, f"#job-{self.job}")
        return asked, last, [row["at"] for row in interviews.rounds(self.conn, self.job)]

    FOCUSED = "() => [document.activeElement.getAttribute('aria-label'), document.activeElement.value]"

    def test_one_before_the_day_you_applied_is_asked_about_and_kept_if_you_say_so(self):
        early = (self.applied - timedelta(days=355)).isoformat()
        question = (f"That round is on {self.page_day(date.fromisoformat(early))}, before the day you applied, {self.page_day(self.applied)}. "
                    "Check the year. Add it anyway?")

        def add(page):
            if not page.locator("#drawer .add-round[open]").count():
                page.click("#drawer .add-round summary")
            page.fill("#drawer .add-round input[type=date]", early)
            page.click("#drawer .add-round button:text-is('Add round')")

        def focused(page):
            return page.evaluate(self.FOCUSED)

        def shown(page):
            page.wait_for_selector("#drawer li.round")
        self.assertEqual(self.pressed(False, add, focused), ([question], ["Round's day", early], []))
        asked, _, at = self.pressed(True, add, shown)
        self.assertEqual((asked, at), ([question], [early]))

    def test_moving_one_there_asks_too_and_a_day_since_doesnt(self):
        number = interviews.add_round(self.conn, self.job, {"at": self.day(0), "kind": "onsite"})
        self.conn.commit()
        early = (date.today() - timedelta(days=360)).isoformat()

        def move(to):
            def step(page):
                if not page.locator("#drawer [aria-label=\"Round's new day\"]").is_visible():
                    page.click("#drawer li.round button:text-is('Edit time')")
                page.fill("#drawer [aria-label=\"Round's new day\"]", to)
                page.click("#drawer li.round button:text-is('Save time')")
                return page.evaluate(self.FOCUSED)
            return step

        def closed(page):
            page.locator("#drawer [aria-label=\"Round's new day\"]").wait_for(state="hidden")
            return ""
        asked, focused, at = self.pressed(False, move(early))
        self.assertEqual((focused, at), (["Round's new day", early], [self.day(0)]))
        self.assertRegex(asked[0], r"^That round is on .+, before the day you applied, .+\. Check the year\. Move it there anyway\?$")
        for to in (self.applied.isoformat(), self.day(3)):
            with self.subTest(to=to):
                self.assertEqual(self.pressed(False, move(to), closed), ([], "", [to]))
        # One already there is asked about as it's moved, not each time its time is set.
        self.conn.execute("UPDATE rounds SET at = ? WHERE id = ?", (early, number))
        self.conn.commit()

        def timed(page):
            page.click("#drawer li.round button:text-is('Edit time')")
            page.fill("#drawer [aria-label=\"Round's new time (optional)\"]", "10:00")
            page.click("#drawer li.round button:text-is('Save time')")
        self.assertEqual(self.pressed(False, timed, closed), ([], "", [f"{early}T10:00"]))

    def test_a_day_in_another_year_says_so_on_the_page_and_the_timeline(self):
        for year in (date.today().year - 1, date.today().year, date.today().year + 1):
            at = f"{year}-06-09"
            said = "" if year == date.today().year else str(year)
            row = {"kind": "onsite", "with_whom": "", "at": f"{at}T10:00"}
            with self.subTest(year=year):
                words = f"{date.fromisoformat(at):%a} Jun 9{said and ', '}{said}, 10:00 AM"
                self.assertEqual((interviews.label(row, day=True), interviews._at_words(row["at"])), (f"Onsite, {words}", words))
                self.assertEqual(self.browse(lambda page, at=at: page.evaluate(f"() => dayName('{at}')"), "#today").endswith(str(year)), bool(said))
        self.assertEqual(interviews.label({"kind": "onsite", "with_whom": "", "at": "2099-06-09T10:00"}), "Onsite, 10:00 AM")
