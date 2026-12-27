"""A posting's closing date where it gives two, where a date near its closing words is another one, and once a date with no
year has gone by. A date read wrongly leaves an open job out for good, so each table has its look-alikes beside it."""
import unittest
from datetime import date

from support import Base, assert_linear  # Also sets up the throwaway workspace every path points into.

from pyrite import deadline, discover, pipeline, server, signals

BEFORE, BETWEEN, AFTER = date(2026, 12, 10), date(2026, 12, 27), date(2027, 2, 2)


class ReadsDates(unittest.TestCase):
    def reads(self, table, today):
        for text, want in table:
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Madison, WI"), want)


class TwoDates(ReadsDates):
    MOVED = (
        "The application deadline has been extended from December 20, 2026 to January 31, 2027.",
        "Application deadline: December 20, 2026 (extended to January 31, 2027).",
        "Application deadline extended from December 20, 2026 to January 31, 2027.",
        "Application deadline extended from December 20 to January 31, 2027.",
        "Application deadline extended from December 20 to January 31.",
        "Application deadline: 12/20/2026, now extended until 1/31/2027.",
        "Applications close December 20, 2026. Update: extended to January 31, 2027.",
        "Applications close December 20, 2026. The deadline has been extended to January 31, 2027.",
        "Applications close December 20, 2026.\n\nNow extended by six weeks to Sunday, January 31, 2027.",
        "The closing date has been moved from December 20, 2026 to January 31, 2027.",
        "The closing date was December 20, 2026 and is now January 31, 2027.",
        "The application deadline, originally December 20, 2026, is now January 31, 2027.",
        "Original application deadline: December 20, 2026. Revised application deadline: January 31, 2027.",
        "Application deadline: December 20, 2026. New application deadline: January 31, 2027.",
        # The later one written first, as it was read before.
        "Application deadline extended to January 31, 2027.",
        "Application deadline extended to January 31, 2027 from December 20, 2026.",
        "Deadline extended: apply by January 31, 2027 (was December 20, 2026).",
        "Application deadline: January 31, 2027 (previously December 20, 2026).",
    )

    def test_a_closing_date_that_moved_is_the_new_one(self):
        self.reads([(text, ("2027-01-31", True)) for text in self.MOVED], BETWEEN)
        self.reads([(text, ("2027-01-31", True)) for text in self.MOVED], BEFORE)  # Not only once the old one has gone by.
        for text in self.MOVED:
            with self.subTest(text):
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", BETWEEN, "Madison, WI"), "")

    def test_one_moved_up_is_the_new_one_too(self):
        self.reads([("The closing date has been moved from January 31, 2027 to January 15, 2027.", ("2027-01-15", True))], BETWEEN)

    def test_the_words_of_a_move_about_something_else_move_nothing(self):
        close = ("2027-01-05", True)
        self.reads([(text, close) for text in (
            "Applications close January 5, 2027. The contract may be extended to June 30, 2027.",
            "Applications close January 5, 2027. The position is funded to June 30, 2027 and may be extended to June 30, 2028.",
            "Applications close January 5, 2027. This is a one-year contract, extended to June 30, 2028 by agreement.",
            "Applications close January 5, 2027 for a contract extended to June 30, 2028.",
            "Applications close January 5, 2027. The deadline may be extended to January 31, 2027 if needed.",
            "Applications close January 5, 2027. We have moved to a new office, open from March 1, 2027.",
            "Applications close January 5, 2027. Our benefits, updated January 20, 2027, are below.",
            "Apply by January 5, 2027 and tell us what you do now. On March 1, 2027 we open a second lab.",
            "Applications close January 5, 2027. Interviews will be held on January 20, 2027.",
        )], BETWEEN)

    def test_of_two_closing_dates_the_first_counts_until_it_has_gone_by(self):
        text = "Applications close December 20, 2026. Benefits. This vacancy closes January 31, 2027."
        self.reads([(text, ("2026-12-20", True))], BEFORE)
        self.reads([(text, ("2027-01-31", True))], BETWEEN)
        self.reads([(text, ("2027-01-31", True))], AFTER)  # Both gone by, so it's expired as ever.
        self.assertEqual(discover.gate(text, AFTER, "Madison, WI"), "expired")
        # A later one that's a floor keeps the job, as a floor does.
        self.reads([("Applications close December 20, 2026. Benefits. Applications will be accepted at least until January 31, 2027.",
                     ("2027-01-31", False))], BETWEEN)
        # A later date of something else isn't one.
        for text in ("Applications close December 20, 2026. Our offices will close on January 31, 2027.",
                     "Applications close December 20, 2026. The project deadline is January 31, 2027 for phase one.",
                     "Applications close December 20, 2026. Interviews are on January 31, 2027. The role starts March 1, 2027.",
                     "Applications close December 20, 2026, and the deal closes on January 31, 2027.",
                     "Applications close December 20, 2026."):
            with self.subTest(text):
                self.reads([(text, ("2026-12-20", True))], BETWEEN)
                self.assertEqual(discover.gate(text, BETWEEN, "Madison, WI"), "expired")

    def test_a_banner_at_the_top_that_the_deadline_was_extended_keeps_the_job(self):
        text = "UPDATE: Deadline extended to January 31, 2027!\nWe build pumps.\nApplications close December 20, 2026."
        self.assertEqual(deadline.in_posting(text, BETWEEN)[0], "2027-01-31")
        self.assertEqual(discover.gate(text, BETWEEN, "Madison, WI"), "")


class NotTheClosingDate(ReadsDates):
    def test_a_date_that_other_words_count_from_isnt_the_closing_date(self):
        nothing = (None, True)
        self.reads([(text, nothing) for text in (
            "This posting expires 30 days after December 20, 2026.",
            "This posting will close 30 days after the posting date of December 1, 2026.",
            "The application deadline is 30 days from the date of posting, December 1, 2026.",
            "Applications close 14 days after December 20, 2026.",
            "Applications close two weeks after December 20, 2026.",
            "The posting closes within thirty (30) calendar days of December 1, 2026.",
            "Closing date: 30 days from December 1.",
            "Closing date: ongoing (updated 12/01/2026)",
            "Closing date: none. Last updated December 1, 2026",
            "Application deadline: open (last updated December 1, 2026)",
            "Closing date: N/A, listed 12/01/2026",
        )], BETWEEN)
        # A date of its own beside it still counts.
        self.reads([
            ("This posting will close 30 days after the posting date of December 1, 2026, on December 31, 2026.", ("2026-12-31", True)),
            ("Applications close January 5, 2027, 30 days after December 6, 2026.", ("2027-01-05", True)),
            ("Closing date: January 5, 2027 (updated December 1, 2026)", ("2027-01-05", True)),
            ("Closing date (updated December 1, 2026): January 5, 2027", ("2027-01-05", True)),
            ("Closing date: open until January 5, 2027", ("2027-01-05", True)),
            ("Applications close 5 days after the holidays, on January 5, 2027.", ("2027-01-05", True)),
        ], BETWEEN)

    def test_an_office_that_closes_isnt_the_posting(self):
        self.reads([(text, (None, True)) for text in (
            "Note: our offices will close on December 24, 2026 and applications will be reviewed in January.",
            "Please note that our office will close on December 24, 2026, and applicants will hear from us in January.",
            "Applications are reviewed weekly, but our offices will close on December 24, 2026.",
            "Offices will close on December 24, 2026; the hiring team is back on January 4, 2027.",
            "The plant will close on December 24, 2026 and the position starts after it.",
        )], BETWEEN)
        self.reads([(text, ("2027-01-05", True)) for text in (
            "Applications for our Madison office will close on January 5, 2027.",
            "The position in our Austin, TX office will close on January 5, 2027.",
            "The posting for our plant in Shelbyville will close on January 5, 2027.",
            "This job, in our lab, will close on January 5, 2027.",
            "Our office manager role will close on January 5, 2027.",
            "This opportunity closes on January 5, 2027.",
            "Our offices will close on December 24, 2026, and applications close January 5, 2027.",
            "The office will close on January 5, 2027 for applications.",
            "Our office will close on January 5, 2027 to new applicants.",
        )], BETWEEN)


class MoreWordings(ReadsDates):
    def test_due_and_accepted_through_are_closing_dates(self):
        due = ("2027-01-08", True)
        self.reads([(text, due) for text in (
            "Applications due January 8, 2027.",
            "Applications are due by January 8.",
            "Applications due: January 8",
            "All applications are due on Friday, January 8, 2027 at 5pm.",
            "Completed applications are due no later than January 8, 2027.",
            "Application due date: January 8, 2027",
            "Your application is due January 8, 2027.",
            "Applications accepted through January 8.",
            "Applications will be accepted through January 8, 2027.",
            "Applications are accepted through 5pm on Friday, January 8.",
            "We are accepting applications through January 8, 2027.",
            "Applications are open through January 8, 2027.",
            "Resumes will be accepted through 1/8/2027.",
        )], BETWEEN)
        self.reads([
            ("Applications will be accepted through at least January 8, 2027.", ("2027-01-08", False)),
            ("Applications due January 8, 2027 will receive priority consideration.", ("2027-01-08", False)),
            ("Applications due January 8, 2027 or until the position is filled.", ("2027-01-08", False)),
            ("Applications are due by December 1.", ("2026-12-01", False)),  # Its year is a guess, so it drops nothing.
        ], BETWEEN)

    def test_wordings_read_only_with_a_year(self):
        due = ("2027-01-08", True)
        self.reads([(text, due) for text in (
            "Application deadline: 1/8/27",
            "Closing date: 1/8/27",
            "Apply by 01/08/27.",
            "Closes 8 January 2027",
            "Closes January 8, 2027.",
            "Closes Friday, January 8, 2027.",
            "Application window closes January 8, 2027.",
            "The application period closes January 8, 2027.",
            "Open until January 8, 2027.",
        )], BETWEEN)
        self.reads([(text, (None, True)) for text in (
            "Closes 1/8", "Closing date: 1/8", "Apply by 1/8", "Closes 8 January", "Application window closes January 8.", "Open until January 8.",
        )], BETWEEN)

    def test_the_same_words_about_something_else(self):
        self.reads([(text, (None, True)) for text in (
            "You'll track when grant applications are due January 8, 2026.",
            "Our NIH applications due January 8, 2026 are your first job.",
            "Applications are accepted through our website. Contoso was founded January 8, 2020.",
            "Applications accepted through LinkedIn. Updated January 8, 2026",
            "Insurance is accepted through January 8, 2026.",
            "Payment is due January 8, 2026.",
            "The kitchen closes 8 January 2026 for repairs.",
            "The museum is open until January 8, 2026.",
            "We ship 24/7/36 hours a week.",
            "Rev 1/8/27 of the drawing.",
            "Apply by email. Version 1.8.27 is out.",
            "Apply before 9/80 schedules are set.",
        )], BETWEEN)


class GoneBy(Base):
    TEXT = "We build pumps. Applications close Dec 31."

    def info(self, text, today, **more):
        return deadline.for_job(text, None, today, place="Madison, WI", **more)

    def test_a_closing_date_with_no_year_that_went_by_isnt_a_floor(self):
        due = self.info(self.TEXT, date(2026, 12, 31))
        self.assertEqual((due["deadline"], due["deadline_firm"], due["deadline_gone"], deadline.decide_soon(due)), ("2026-12-31", True, False, True))
        gone = self.info(self.TEXT, date(2027, 1, 1))
        self.assertEqual((gone["deadline"], gone["deadline_gone"]), ("2026-12-31", True))
        self.assertFalse(deadline.expired(gone), "its year is a guess, so it's kept")
        self.assertFalse(deadline.decide_soon(gone), "and it's no reason to come first")

    def test_it_isnt_the_first_to_send_or_said_to_be_open(self):
        today = date(2027, 1, 4)
        job = lambda number, text: {**self.info(text, today), "id": number, "rank": 100 - number, "score": 70, "fit": "good", "first_seen": "a"}
        jobs = [job(1, "Applications close February 26, 2027."), job(2, self.TEXT)]
        for each in jobs:
            each["decide_soon"] = deadline.decide_soon(each)
        self.assertEqual([each["id"] for each in pipeline.send_order(jobs)], [1, 2])
        self.assertEqual(server._deadline_text(jobs[1]), "Its stated deadline, Dec 31, has passed: check the posting is still open.")
        said = "\n".join(signals.markings(jobs[1]))
        self.assertIn("closing date, and that has gone by", said)
        self.assertNotIn("floor", said)

    def test_a_floor_that_went_by_is_still_one(self):
        for text in ("Applications will be accepted at least until December 31.", "Applications will be accepted at least until December 31, 2026.",
                     "Applications close December 31, or once filled.", "Priority deadline: December 31."):
            with self.subTest(text):
                info = self.info(text, date(2027, 1, 1))
                self.assertEqual((info["deadline"], info["deadline_firm"], info["deadline_gone"]), ("2026-12-31", False, False))
                self.assertTrue(deadline.decide_soon(info))
        firm = self.info("Applications close December 31, 2026.", date(2027, 1, 1))
        self.assertTrue(deadline.expired(firm))
        self.assertFalse(firm["deadline_gone"])

    def test_a_date_you_set_says_it_all(self):
        info = self.info(self.TEXT, date(2027, 1, 1), closes_on="2027-01-15")
        self.assertEqual((info["deadline"], info["deadline_firm"], info["deadline_gone"]), ("2027-01-15", True, False))


class LongText(unittest.TestCase):
    def test_a_long_run_of_closing_words_is_read_in_time(self):
        for words in ("Applications close December 20, 2026. ", "extended from ", "Applications due ", "closes 30 days after ", "our offices "):
            with self.subTest(words):
                assert_linear(self, lambda times, words=words: deadline.in_posting(words * times, BETWEEN), 400)


if __name__ == "__main__":
    unittest.main()
