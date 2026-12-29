"""A posting's closing date where it gives two, where a date near its closing words is another one, and once a date with no
year has gone by. A date read wrongly leaves an open job out for good, so each table has its look-alikes beside it."""
import itertools
import tempfile
import unittest
from datetime import date
from pathlib import Path

from support import CFG, Base, assert_linear  # Also sets up the throwaway workspace every path points into.

from pyrite import deadline, discover, pagestate, pipeline, signals, store

BEFORE, BETWEEN, AFTER = date(2026, 12, 10), date(2026, 12, 27), date(2027, 2, 2)


class ReadsDates(unittest.TestCase):
    def reads(self, table, today, around="About us. {} Benefits."):
        for text, want in table:
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(around.format(text), today, "Madison, WI"), want)

    def keeps(self, texts, today, around="About us. {} Benefits."):
        for text in texts:
            with self.subTest(text):
                self.assertEqual(discover.gate(around.format(text), today, "Madison, WI"), "")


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
    # Each gives a day to show, and leaves no job out once it's gone by (OnlyShown).
    def test_due_and_accepted_through_are_closing_dates(self):
        due = ("2027-01-08", True)
        self.reads([(text, due) for text in (
            "Applications due January 8, 2027.",
            "Applications are due by January 8.",
            "Applications due: January 8.",
            "All applications are due on Friday, January 8, 2027 at 5pm.",
            "Completed applications are due no later than January 8, 2027.",
            "Application due date: January 8, 2027.",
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
            "Application window closes January 8, 2027.",
            "The application period closes January 8, 2027.",
            "Posted December 1, 2026 | Closes January 8, 2027.",
            "Closes 8 January 2027", "Closes January 8, 2027.", "Closes Friday, January 8, 2027.", "Open until January 8, 2027.",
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
            "You'll support our applications through December 31, 2026.",
        )], BETWEEN)


class NotItsOwn(ReadsDates):
    """A date gone by leaves a job out for good, so its words have to say it's the job's own, and with no later day beside it."""

    def test_something_else_applied_for_leaves_no_job_out(self):
        self.keeps((
            "Grant applications are accepted through December 1, 2026.",
            "Tuition assistance applications are accepted through December 15, 2026 for the spring term.",
            "You'll run our grants program, whose applications are accepted through December 1, 2026.",
            "Scholarships: applications are due December 1, 2026.",
            "For our scholarship fund, applications are accepted through December 1, 2026.",
            "We run a summer camp. Applications are accepted through December 1, 2026.",
            "Do you run a food truck? Applications are open through December 15, 2026.",
            "Tool library\nApplications are open through December 15, 2026.",
            "We are accepting applications through December 1, 2026 for our youth program.",
            "The grant application window closes December 20, 2026.",
            "Paper submissions accepted through December 15, 2026.",
            "You'll process the applications due December 15, 2026 for our benefits team.",
            "Visit our pop-up lab in Madison! Open until December 24, 2026.",
            "Our Madison showroom\nCloses December 24, 2026",
        ), BETWEEN)

    def test_a_date_said_to_be_open_ended_is_a_floor(self):
        self.reads([(text, ("2026-12-20", False)) for text in (
            "Application window closes December 20, 2026 at the earliest.",
            "Applications close December 20, 2026, at the earliest.",
            "Applications close no earlier than December 20, 2026.",
            "This posting will close on or after December 20, 2026.",
            "Applications are accepted through December 20, 2026, and after that on our careers page.",
            "Applications are due December 20, 2026. Late applications are welcome.",
            "Applications close December 20, 2026.\nApplications will be accepted until the position is filled.",
        )], BETWEEN)

    def test_a_sentence_that_says_we_moved_it_gives_the_new_date(self):
        moved = tuple(f"Application deadline: December 20, 2026. {then}" for then in (
            "We have extended the deadline to January 31, 2027.", "We've extended it to January 31, 2027.",
            "We are extending the deadline to January 31, 2027.", "New date: January 31, 2027.",
            "Good news: we have extended the deadline for this position to January 31, 2027!", "We've pushed the closing date back to January 31, 2027.",
            "Deadline extension: January 31, 2027.", "The new date is January 31, 2027."))
        self.reads([(text, ("2027-01-31", True)) for text in moved], BETWEEN)
        self.reads([(text, ("2027-01-31", True)) for text in moved], BEFORE)
        # Two sentences on, or with only the banner to say so, it isn't as sure, and the job stays.
        self.keeps(("Application deadline: December 20, 2026\nWe've extended this!\nNew date: January 31, 2027",
                    "We have extended the deadline to January 31, 2027.\nWe build pumps.\nApplications close December 20, 2026."), BETWEEN)

    def test_a_date_for_some_gives_way_to_the_later_one_for_others(self):
        self.reads([(text, ("2027-01-31", True)) for text in (
            "Application deadline: December 20, 2026 for internal candidates and January 31, 2027 for all others.",
            "Application deadline: December 20, 2026 (early) and January 31, 2027 (regular).",
            "Application deadline: December 20, 2026 (internal), January 31, 2027 (external).",
            "Application deadline: December 20, 2026 or January 31, 2027.",
            "Apply by December 20, 2026 for a January start or by January 31, 2027 for a March start.",
            "Closing date: 12/20/26 for staff and 1/31/27 for everyone else.",
            "Round 1 closes on December 20, 2026. Round 2 closes on January 31, 2027.",
        )], BETWEEN)
        self.reads([(text, ("2027-01-20", True)) for text in (
            "Apply by December 20, 2026 to start January 4, 2027, or by January 20, 2027 to start in February.",
        )], BETWEEN)
        self.keeps((
            "Application deadline: December 20, 2026. Because of the holidays, we'll take applications until January 8, 2027.",
            "Applications accepted through December 1, 2026 for the winter cohort and through March 1, 2027 for the spring cohort.",
            "Application deadline: December 20, 2026 for employees; everyone else has until January 31, 2027.",
            "Application deadline: December 20, 2026 for US applicants; January 31, 2027 for Canada.",
            "Applications close December 20, 2026, though we may take them until January 31, 2027.",
            "Application deadline: December 20, 2026. You can still apply until January 31, 2027.",
        ), BETWEEN)
        # The first counts until it has gone by, and both gone by is closed.
        text = "Application deadline: December 20, 2026 for internal candidates and January 31, 2027 for all others."
        self.reads([(text, ("2026-12-20", True))], BEFORE)
        self.assertEqual(discover.gate(text, AFTER, "Madison, WI"), "expired")

    def test_a_later_day_of_something_else_is_no_closing_date(self):
        gone = ("2026-12-20", True)
        self.reads([(text, gone) for text in (
            "Closing date 20 December 2026; interviews moved to 12 January 2027.",
            "Closing date 20 December 2026; interviews now 12 January 2027.",
            "Closing date 20 December 2026; interviews changed to 12 January 2027.",
            "Applications close December 20, 2026, with interviews on January 12, 2027.",
            "Applications close December 20, 2026, and the role starts February 1, 2027.",
            "Applications close December 20, 2026. Candidates must submit references by January 15, 2027.",
        )], BETWEEN)
        self.reads([
            ("Candidates must submit references by January 15, 2027.", (None, True)),
            ("Applicants must submit a CV and references by January 15, 2027.", ("2027-01-15", True)),
            ("Candidates must submit all documents by January 15, 2027.", ("2027-01-15", True)),
        ], BETWEEN)


class PutOff(ReadsDates):
    """A closing date left up with a sentence that says applications are taken until a later day (#951). Both are given: the first
    is still the day to go by, and the job is passed on once the later one has gone by too."""
    FIRST = "Application deadline: December 20, 2026."
    TAKEN = (
        "Because of the holidays, we'll take applications until January 8, 2027.",
        "We'll take applications until January 8, 2027.",
        "We will still accept applications until Friday, January 8, 2027.",
        "We'll keep taking applications for this position until 5pm on Friday, January 8, 2027.",
        "You can still apply until January 8, 2027.",
        "Applications will be taken until January 8, 2027.",
        "We'll welcome resumes through January 8, 2027.",
        "Applications are welcome until 1/8/2027.",
        "Candidates can apply up to January 8, 2027.",
    )
    NOT = (
        "Interviews run until January 8, 2027.", "Internal candidates can apply until January 8, 2027.",
        "Late applications are accepted until January 8, 2027.", "We'll take applications until January 8, 2027 for priority review.",
        "We may take applications until January 8, 2027.", "We won't take applications until January 8, 2027.",
        "Applications won't be reviewed until January 8, 2027.", "We'll review applications until January 8, 2027.",
        "If we need to, we'll take applications until January 8, 2027.", "We accept grant applications until January 8, 2027.",
        "Our office is closed until January 8, 2027.", "The contract runs until January 8, 2027.", "Apply through our website. Updated January 8, 2027.",
        "Referrals can apply until January 8, 2027.", "You'll build web applications until January 8, 2027.",
        "Applications are taken until the position is filled. The role starts January 8, 2027.",
    )

    def later(self, text, today):
        found = deadline.for_job(text, None, today, place="Madison, WI")
        return found["deadline"], found["deadline_later"], deadline.expired(found)

    def test_the_later_day_is_given_beside_the_first_and_holds_the_job_until_it_goes_by(self):
        for taken in self.TAKEN:
            for text in (f"About us. {self.FIRST} {taken} Benefits.", f"{self.FIRST}\n\n{taken}\n", f"{taken} We build pumps. {self.FIRST}"):
                for today in (BEFORE, BETWEEN, date(2027, 1, 8), date(2027, 1, 9), AFTER):
                    with self.subTest(text, today=today):
                        self.assertEqual(self.later(text, today), ("2026-12-20", "2027-01-08", today > date(2027, 1, 8)))

    def test_with_two_later_days_the_one_still_to_come_holds_it(self):
        text = f"{self.FIRST} We'll take applications until January 8, 2027. We'll still take applications until January 20, 2027."
        for today, want in ((BETWEEN, ("2027-01-08", False)), (date(2027, 1, 12), ("2027-01-20", False)), (AFTER, ("2027-01-20", True))):
            with self.subTest(today=today):
                self.assertEqual(self.later(text, today)[1:], want)

    def test_once_both_have_gone_by_it_ends_as_the_first_day_alone_would(self):
        held = "We'll take applications until January 8, 2027."
        for first, expired in ((self.FIRST, True), ("Applications close December 20.", False), ("Applications due December 20, 2026.", False),
                               ("Applications are accepted at least until December 20, 2026.", False)):
            with self.subTest(first):
                alone, both = (deadline.for_job(text, None, AFTER, place="Madison, WI") for text in (first, f"{first} {held}"))
                self.assertEqual((deadline.expired(alone), deadline.expired(both)), (expired, expired))
                self.assertFalse(deadline.decide_soon(both))
        # Its year is a guess, so it may be to come.
        for first in (self.FIRST, "Applications close December 20."):
            found = deadline.for_job(f"{first} We'll take applications until January 8.", None, AFTER)
            self.assertEqual((found["deadline_later"], found["deadline_gone"], deadline.expired(found)), ("2027-01-08", True, False))

    def test_a_posting_whose_days_have_both_gone_by_isnt_taken_in(self):
        text = f"{self.FIRST} {self.TAKEN[0]}"
        self.assertEqual([discover.gate(text, today, "Madison, WI") for today in (BEFORE, BETWEEN, AFTER)], ["", "", "expired"])

    def test_a_later_day_in_words_of_a_closing_date_is_the_one_to_go_by_once_the_first_has_gone(self):
        text = f"{self.FIRST} We're keeping this role open until January 8, 2027."
        self.assertEqual(self.later(text, BEFORE), ("2026-12-20", "2027-01-08", False))
        self.assertEqual(self.later(text, BETWEEN), ("2027-01-08", None, False))

    def test_the_first_day_is_the_one_to_go_by_and_its_the_only_one_kept(self):
        text = f"{self.FIRST} {self.TAKEN[0]}"
        for today, firm in ((BEFORE, True), (BETWEEN, False), (AFTER, True)):
            with self.subTest(today=today):
                self.assertEqual(deadline.in_posting(text, today), ("2026-12-20", firm))
                self.assertEqual(deadline.to_keep(text, today), ("2026-12-20", firm))
        found = deadline.for_job(text, None, date(2026, 12, 18))
        self.assertEqual((found["days_to_deadline"], deadline.decide_soon(found)), (2, True))

    def test_a_day_with_no_year_is_read_as_the_first_is(self):
        self.assertEqual(self.later("Applications close December 20. We'll take applications until January 8.", BEFORE), ("2026-12-20", "2027-01-08", False))

    def test_a_later_day_of_something_else_or_for_some_is_not_given(self):
        for said in self.NOT:
            with self.subTest(said):
                self.assertEqual(self.later(f"{self.FIRST} {said}", BEFORE)[:2], ("2026-12-20", None))
        self.assertEqual(self.later(f"{self.FIRST} We'll take applications until December 18, 2026.", BEFORE)[1], None)
        self.assertEqual(self.later("We'll take applications until January 8, 2027.", BEFORE)[1], None)  # With no other day, as it was.

    def test_a_date_you_set_or_your_notes_give_stands_alone(self):
        text = f"{self.FIRST} {self.TAKEN[0]}"
        job = {"description": text, "location": "Madison, WI"}
        mine = deadline.for_stored({**job, "closes_on": "2026-12-15"}, None, BEFORE)
        self.assertEqual((mine["deadline"], mine["deadline_later"]), ("2026-12-15", None))
        gone = deadline.for_stored({**job, "board_closes_on": ""}, None, BEFORE)
        self.assertEqual((gone["deadline"], gone["deadline_later"]), (None, None))

    def test_to_do_and_the_page_give_both_days(self):
        text = f"{self.FIRST} {self.TAKEN[0]}"
        for today, said in ((BEFORE, "Apply by Dec 20, in 10 days. It also says it takes applications until Jan 8."),
                            (BETWEEN, "Its deadline was Dec 20, and it also says it takes applications until Jan 8."),
                            (AFTER, "It took applications until Dec 20, then until Jan 8, and both have passed: check the posting is still open.")):
            with self.subTest(today=today):
                self.assertEqual(pagestate._deadline_text(deadline.for_job(text, None, today)), said)
        floor = deadline.for_job(f"Applications are accepted at least until December 20, 2026. {self.TAKEN[0]}", None, BETWEEN)
        self.assertEqual(pagestate._deadline_text(floor), "It took applications at least until Dec 20, and it also says it takes applications until Jan 8.")
        self.assertEqual(pagestate._deadline_text(deadline.for_job(self.FIRST, None, BEFORE)), "Apply by Dec 20, in 10 days.")
        self.assertEqual(pagestate._deadline_text(deadline.for_job("We build pumps.", None, BEFORE)), "")

    def test_a_board_that_moved_the_first_day_passes_on_nothing_for_it(self):
        # Its new date is kept apart from the words, and the words have the later day.
        for kept in ({"description": f"{self.FIRST} {self.TAKEN[0]}"}, {"description": "Apply by December 10, 2026.", "board_text": f"{self.FIRST} {self.TAKEN[0]}"}):
            with self.subTest(kept):
                found = deadline.for_stored({**kept, "board_closes_on": "2026-12-20", "location": "Madison, WI"}, None, BETWEEN)
                self.assertEqual((found["deadline"], found["deadline_later"], deadline.expired(found)), ("2026-12-20", "2027-01-08", False))
                found = deadline.for_stored({**kept, "board_closes_on": "2026-12-20", "location": "Madison, WI"}, None, AFTER)
                self.assertEqual((found["deadline"], found["deadline_later"], deadline.expired(found)), ("2026-12-20", "2027-01-08", True))
        found = deadline.for_stored({"description": self.FIRST, "board_closes_on": "2026-12-20"}, None, BETWEEN)
        self.assertTrue(deadline.expired(found))

    def test_a_run_and_the_line_to_send_say_both_days(self):
        text = f"{self.FIRST} {self.TAKEN[0]}"
        for today, said in ((BEFORE, "- Deadline: Dec 20, in 10 days, and the posting also says it takes applications until Jan 8"),
                            (BETWEEN, "- Deadline: it was Dec 20, and the posting also says it takes applications until Jan 8"),
                            (AFTER, "- Deadline: the posting took applications until Dec 20, then until Jan 8, and both have gone by")):
            with self.subTest(today=today):
                self.assertEqual(signals.markings(deadline.for_job(text, None, today)), [said])
        self.assertEqual(pipeline._closes(deadline.for_job(text, None, BETWEEN)), "is past its deadline, though it says it takes applications until Jan 8")

    def test_many_days_are_read_in_time_that_grows_with_them(self):
        assert_linear(self, lambda n: deadline.in_posting(f"{self.FIRST} " + "We'll take web applications until January 8, 2027. " * n, BEFORE), 200)


class PutOffAndPassed(Base):
    """A board check passes on a job once every day its posting gives has gone by, and says each."""
    def test_a_check_passes_on_it_once_the_later_day_has_gone_by_and_undo_sticks(self):
        job = self.add(description=f"{PutOff.FIRST} {PutOff.TAKEN[0]}", location="Madison, WI")
        for today in (BETWEEN, date(2027, 1, 8)):
            self.assertEqual(discover.settle_expired(self.conn, today, CFG), [])
        self.assertEqual(discover.settle_expired(self.conn, date(2027, 1, 9), CFG), [job])
        said, = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'passed'", (job,)).fetchone()
        self.assertEqual(said, "Passed automatically: its deadline, Dec 20, has gone by, and so has the later day it gave, Jan 8. "
                               "Undo the pass if it's still taking applications.")
        store.set_status(self.conn, job, "new")
        self.assertEqual(discover.settle_expired(self.conn, AFTER, CFG), [])


class OnlyShown(ReadsDates):
    """The wordings of _SHOWN_CUE are as often about something else, or a day nobody holds to, and no list of words tells which.
    So they give a day to show and never leave out, pass on or expire a job, whatever stands around them."""
    TODAY = date(2026, 12, 28)
    # Where a sentence may stand in a posting.
    AROUND = tuple("Contoso builds pumps for farms.\n\nYou'll write firmware with a team of six." + rest for rest in (
        "\n\n{}\n\nBenefits: health and dental.", " {} We offer health and dental.", "\n\nWe're hiring for this position in Madison. {} We offer health.",
        "\n\nHow to apply\n{}\n\nBenefits\nHealth and dental.", "\n\n{}"))
    # What 0e005d4, the code before these wordings were read, made of each as of TODAY, wherever it stood. A job in the first
    # list was kept, so it has to be now.
    KEPT = (
        "Applications for this position are accepted through December 20, 2026.",
        "Applications for this position are accepted through December 20, 2026. We may keep it open longer.",
        "Applications are accepted through December 20, 2026. This date is flexible.",
        "Applications are accepted through December 20, 2026. We'll repost in January if we need to.",
        "Applications are accepted through December 20, 2026. Until filled.",
        "Applications are accepted through December 20, 2026. Internal applicants only.",
        "Applications are accepted through December 20, 2026. Contoso is an equal opportunity employer.",
        "Applications are accepted through December 20, 2026. Spring: March 1, 2027.",
        "Our counselors help seniors apply. Applications are due December 1, 2026.",
        "This position runs our summer lunch sites. Applications are accepted through December 20, 2026.",
        "We're hiring for this role now. Applications are due December 18, 2026.",
        "Please note that applications for this role are due December 18, 2026 at 11:59 PM ET.",
        "All applications are due December 20, 2026.", "Application due date: December 18, 2026.",
        "We are accepting applications through December 18, 2026.", "Resumes will be accepted through 12/18/2026.",
        "Applications due December 10, 2026. Applications accepted through December 20, 2026.",
        "Applications due December 18, 2026 for the January class; the next class takes applications in the spring.",
        "Grant applications are accepted through December 1, 2026.", "Paper submissions accepted through December 15, 2026.",
        "Do you run a food truck? Applications are open through December 15, 2026.",
        "Application window closes December 20, 2026.", "The application period closes December 20, 2026.",
        "Visit our pop-up lab in Madison! Open until December 24, 2026.", "Closes December 20, 2026.", "Open until December 20, 2026.",
        "Posted December 1, 2026 | Closes December 20, 2026", "New deadline: December 20, 2026.", "Extended deadline: December 20, 2026",
        "We have extended the deadline to December 20, 2026.", "Deadline extended to December 20, 2026.",
        "Application deadline: 12/20/26", "Closing date: 12/20/26 - may be extended", "Apply by 12/20/26.",
        "Priority deadline: December 15, 2026. Applications are due December 20, 2026.",
        "Closing date: January 31, 2027. Applications are due December 20, 2026.",
        # Here it read the day still to come.
        "The closing date has been moved from January 31, 2027 to December 20, 2026.",
        "Closing date brought forward from January 31, 2027 to December 20, 2026.",
        "Applications close 30 days after January 4, 2027. Closing date: December 20, 2026.",
    )
    LEFT_OUT = (
        "Applications close December 20, 2026.", "Application deadline: December 20, 2026.", "Closing date: 20 December 2026",
        "Apply by December 20, 2026.", "Deadline: 12/20/2026", "Last day to apply: December 20, 2026.",
        "Applications must be received by December 20, 2026.", "This posting will close on December 20, 2026.",
        "The office will close on January 31, 2027 and applications close December 20, 2026.",
        "Applications are open until December 20, 2026.", "Priority deadline: December 1, 2026. Applications close December 20, 2026.",
        "Applications close December 20, 2026. Interviews will be held on January 11, 2027.",
        "Application deadline: December 20, 2026, and the role starts February 1, 2027.",
        "Applications close December 10, 2026. Applications are accepted through December 20, 2026.",
        "Application deadline: December 10, 2026 (extended to December 20, 2026).",
        "Application deadline: December 10, 2026 for internal candidates; December 20, 2026 for Canada.",
    )
    # Left out then, though each names a later day.
    LATER = (
        "Application deadline: December 20, 2026 (extended to January 31, 2027).",
        "Application deadline: December 20, 2026. We have extended the deadline to January 31, 2027.",
        "Application deadline: December 20, 2026. Applications are accepted through January 31, 2027.",
        "Application deadline: December 20, 2026 for internal candidates and January 31, 2027 for all others.",
        "Application deadline: December 20, 2026. Because of the holidays, we'll take applications until January 8, 2027.",
    )

    def test_no_job_kept_before_these_words_were_read_is_left_out(self):
        for around in self.AROUND:
            self.keeps(self.KEPT + self.LATER, self.TODAY, around)
            for text in self.LEFT_OUT:
                with self.subTest(text, around=around):
                    self.assertEqual(discover.gate(around.format(text), self.TODAY, "Madison, WI"), "expired")

    def test_nothing_around_them_makes_one_leave_a_job_out(self):
        leads = ("", "We hire for this role now. ", "How to apply\n", "Please note: ", "Reminder | ", "- ")
        cues = ("applications are accepted through {}", "Applications due by {}", "Your application is due {}", "Submissions are open through {}",
                "Application process closes {}", "Closes {}", "Open until {}", "Deadline extended to {}", "Revised deadline: {}")
        ends = (".", " for this position.", " at 5pm.", ". No phone calls, please.", " or sooner.", ". Interviews: December 27, 2026.", "; no exceptions.")
        for lead, cue, end in itertools.product(leads, cues, ends):
            text = lead + cue.format("December 20, 2026") + end
            with self.subTest(text):
                when, firm = deadline.in_posting(self.AROUND[0].format(text), self.TODAY, "Madison, WI")
                self.assertIn((when, firm), (("2026-12-20", False), (None, True)))
                self.assertEqual(discover.gate(self.AROUND[0].format(text), self.TODAY, "Madison, WI"), "")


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
        self.assertEqual(pagestate._deadline_text(jobs[1]), "Its stated deadline, Dec 31, has passed: check the posting is still open.")
        said = "\n".join(signals.markings(jobs[1]))
        self.assertIn("closing date, and that has gone by", said)
        self.assertNotIn("floor", said)

    def test_one_in_words_that_may_be_about_something_else_may_close_any_day(self):
        text = "We build pumps. Applications are accepted through December 31, 2026."
        due, gone = self.info(text, date(2026, 12, 30)), self.info(text, date(2027, 1, 1))
        self.assertEqual((due["deadline_firm"], due["deadline_unsure"], deadline.decide_soon(due)), (True, False, True))
        self.assertEqual((gone["deadline"], gone["deadline_firm"], gone["deadline_unsure"]), ("2026-12-31", False, True))
        self.assertFalse(deadline.expired(gone))
        self.assertFalse(deadline.decide_soon(gone), "it doesn't come first")
        self.assertIn("may close any day", "\n".join(signals.markings(gone)))
        self.assertFalse(self.info(self.TEXT, date(2027, 1, 1))["deadline_unsure"], "a date with no year is the job's own")

    def test_one_a_board_moved_to_is_kept_only_in_words_that_can_pass_on_a_job(self):
        # `board_closes_on` is firm from then on, with no words beside it to say it isn't.
        for text, want in (("Applications are accepted through January 8, 2027.", (None, True)), ("Applications close January 8, 2027.", ("2027-01-08", True)),
                           ("The closing date has been moved from January 31, 2027 to January 8, 2027.", ("2027-01-31", True)),
                           ("Closing date: December 20, 2026 (extended to January 8, 2027).", ("2027-01-08", True))):
            with self.subTest(text):
                self.assertEqual(deadline.to_keep(text, BETWEEN), want)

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


class OpenUntilFilled(ReadsDates):
    """A posting that says before its date that it's open until filled, or that the date is for the best consideration, stays
    open once the day has gone by, with the day still shown."""
    FLOORS = (
        "This position is open until filled. For best consideration, apply by December 20, 2026.",
        "Open until filled. Application deadline: December 20, 2026.",
        "This position will remain open until filled. Please apply by December 20, 2026.",
        "Open until filled, but please apply by December 20, 2026.",
        "Applications will be accepted until the position is filled. The application deadline is December 20, 2026.",
        "Open until filled.\n\nApplication deadline: December 20, 2026",
        "For best consideration, apply by December 20, 2026.",
        "Apply by December 20, 2026 for best consideration.",
        "To receive the best consideration, applications must be received by December 20, 2026.",
    )
    CLOSED = (
        "Applications must be received by December 20, 2026. Late applications will not be considered.",
        "This vacancy may close early once filled. Applications close December 20, 2026.",
        "We may close this posting early when it is filled. Applications close December 20, 2026.",
        "Interviews will be held until the role is filled. Applications close December 20, 2026.",
        "Open until filled or the closing date, whichever comes first. Closing date: December 20, 2026.",
        "The posting stays open for 30 days or until filled. Applications close December 20, 2026.",
        "Open Until Filled: No. Closing date: December 20, 2026.",
        "This role is not open until filled. Applications close December 20, 2026.",
        "Take the best jobs into consideration. Applications close December 20, 2026.",
        "Summer Internship. Application deadline: December 20, 2026.",
    )

    def test_the_day_is_shown_and_never_closes_the_job(self):
        self.reads([(text, ("2026-12-20", False)) for text in self.FLOORS], BEFORE)
        self.reads([(text, ("2026-12-20", False)) for text in self.FLOORS], BETWEEN)
        self.keeps(self.FLOORS, BETWEEN)

    def test_a_job_that_closes_that_day_still_does(self):
        for text in self.CLOSED:
            with self.subTest(text):
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", BETWEEN, "Madison, WI"), "expired")
        self.keeps(("Open until December 20, 2026 or until filled, whichever comes first.",), BETWEEN)
        # A last day of its own after the one for best consideration is still the last day.
        text = "Open until filled. For best consideration, apply by December 10, 2026. "
        self.assertEqual(discover.gate(text + "Benefits. All applications close December 20, 2026.", BETWEEN, "Madison, WI"), "expired")


class ForSomeoneElse(ReadsDates):
    """A date a posting's sentence gives to people already there, to an internship it isn't, or to a referral bonus."""
    NOT_ITS_OWN = (
        "Internal applicants: please apply by December 20, 2026.",
        "Internal candidates must apply by December 20, 2026.",
        "If you are a current employee, please apply by December 20, 2026 through Workday.",
        "Current Contoso employees should apply by December 20, 2026.",
        "Bargaining unit members must apply by December 20, 2026.",
        "Applications from bargaining unit members must be received by December 20, 2026.",
        "The application deadline for internal applicants is December 20, 2026.",
        "Applications close December 20, 2026 for internal applicants.",
        "Application deadline: December 20, 2026 (internal applicants only).",
        "Internal application deadline: December 20, 2026.",
        "Internal applicants must apply by December 20, 2026. Interviews begin January 11, 2027.",
        "Our summer internship application deadline is December 20, 2026. This full-time role stays open.",
        "The deadline to apply for our summer internships is December 20, 2026.",
        "To qualify for the referral bonus, your friend must apply by December 20, 2026.",
        "The deadline for submissions to our referral bonus program is December 20, 2026.",
        "Applications close December 20, 2026 (internal).",
        "Applications close December 20, 2026 (internal only).",
        "Applications close December 20, 2026 (internal applicants only, 5:00 PM).",
        "Applications close December 20, 2026 (internal applicants only: apply in Workday).",
        "Applications close December 20, 2026 (for internal applicants).",
        "Applications close December 20, 2026 (if you are a current employee).",
        "Application deadline: December 20, 2026 (internal candidates).",
        "Application deadline: December 20, 2026 (current Contoso employees).",
        "Application deadline: December 20, 2026 (current employees of Contoso only).",
        "Application deadline: December 20, 2026 (internal applicants in the Madison plant).",
        "Application deadline: December 20, 2026 (internal applicants, union members).",
        "Application deadline: December 20, 2026 (internal applicants' deadline).",
        "Application deadline: December 20, 2026 (internal deadline).",
        "Application deadline: December 20, 2026 (internal applicants only; please apply in Workday).",
        "Application deadline: December 20, 2026 (internal applicants only: apply in Workday).",
        "Application deadline: December 20, 2026 (5:00 PM for internal applicants).",
        "Application deadline: December 20, 2026, 5:00 PM (internal applicants only).",
    )
    ITS_OWN = (
        "Internal and external applicants must apply by December 20, 2026.",
        "Applicants and current employees must apply by December 20, 2026.",
        "All applicants, including current employees, must apply by December 20, 2026.",
        "Current employees and contractors must apply by December 20, 2026.",
        "You'll work with current employees, and applications close December 20, 2026.",
        "Internal candidates are welcome, applications close December 20, 2026.",
        "Applications close December 20, 2026; internal candidates should also tell their manager.",
        "Applications close December 20, 2026 (priority given to internal candidates).",
        "Applications close December 20, 2026, internal candidates will be told first.",
        "Open to internal applicants. Applications close December 20, 2026.",
        "We offer a referral bonus, and applications close December 20, 2026.",
        "Ask about our referral bonus and apply by December 20, 2026.",
        "Apply by December 20, 2026 and ask about our referral bonus.",
        "Internship and full-time applications close December 20, 2026.",
        "Applications must be received by December 20, 2026. Late applications will not be considered.",
        "Internal applicants must apply by December 10, 2026. Applications close December 20, 2026.",
        # What's in brackets after it is no word on who it's for.
        "Applications close December 20, 2026 (internal title: Nurse II).",
        "Closing date: December 20, 2026 (internal reference 4021).",
        "Closing date: December 20, 2026 (Internal job code 4021)",
        "Applications close December 20, 2026 (internal and external).",
        # Nor is a day of their own in it.
        "Closing date: December 20, 2026 (internal deadline: December 10).",
        "Closing date: December 20, 2026 (internal closing date: 12/10).",
        "Closing date: December 20, 2026 (internal deadline - 10 December).",
        "Closing date: December 20, 2026 (internal deadline, Thursday the 10th).",
        "Closing date: December 20, 2026 (internal applicants only: December 10).",
        "Closing date: December 20, 2026 (internal deadline: one week earlier).",
        # Nor is what it tells people already there to do.
        "Application deadline: December 20, 2026 (current employees apply through the intranet).",
        "Application deadline: December 20, 2026 (internal candidates: please apply in Workday).",
        "Application deadline: December 20, 2026 (internal applicants must also notify their supervisor).",
        "Application deadline: December 20, 2026 (internal candidates should apply through Workday).",
        "Application deadline: December 20, 2026 (current employees, please use the intranet).",
        "Application deadline: December 20, 2026 (internal applicants - see your manager first).",
        "Application deadline: December 20, 2026 (internal applicants only need an employee number).",
        "Application deadline: December 20, 2026 (current employees of Contoso apply on the intranet).",
        "Application deadline: December 20, 2026 (current employees at Contoso should ask their manager).",
        "Application deadline: December 20, 2026 (for internal applicants, apply in Workday).",
        "Application deadline: December 20, 2026 (if you are a current employee, apply through the intranet).",
        "Application deadline: December 20, 2026 (internal: apply in Workday).",
        "Application deadline: December 20, 2026, 5:00 PM (union members apply at the hall).",
        "Application deadline: December 20, 2026 (5:00 PM; internal applicants must tell their manager).",
    )

    def test_it_isnt_the_jobs_closing_date(self):
        self.reads([(text, (None, True)) for text in self.NOT_ITS_OWN], BEFORE)
        self.reads([(text, (None, True)) for text in self.NOT_ITS_OWN], BETWEEN)
        self.keeps(self.NOT_ITS_OWN, BETWEEN)

    def test_a_date_for_everyone_still_closes_it(self):
        for text in self.ITS_OWN:
            with self.subTest(text):
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", BETWEEN, "Madison, WI"), "expired")
        # The day the others have, after the first ones' day, closes it once it has gone by.
        text = "Internal applicants must apply by December 20, 2026. Everyone else has until January 31, 2027."
        self.keeps((text,), BETWEEN)
        self.assertEqual(discover.gate(text, AFTER, "Madison, WI"), "expired")

    def test_an_internships_own_deadline_is_its_own(self):
        text = "Our summer internship application deadline is December 20, 2026."
        for title, about, want in (("Firmware Intern", "", "expired"), ("Summer Internship, Firmware", "", "expired"),
                                   ("Student Engineer", "You'll join us as an intern. ", "expired"),
                                   ("Firmware Engineer", "", ""), ("Internal Tools Engineer", "", "")):
            with self.subTest(title, about=about):
                self.assertEqual(discover.gate(about + text, BETWEEN, "Madison, WI", title=title), want)
        for text in ("The application deadline for this internship is December 20, 2026.", "Summer Internship. Application deadline: December 20, 2026."):
            with self.subTest(text):
                self.assertEqual(discover.gate(text, BETWEEN, "Madison, WI", title="Firmware Intern"), "expired")
        # One whose title doesn't say intern.
        for title, text in (("Summer Analyst 2027", "Our 10-week internship starts in June. Internship applications close December 20, 2026."),
                            ("Summer Associate", "Internship applications must be submitted by December 20, 2026."),
                            ("Junior Developer", "Paid 6-month internship with a view to a permanent job. Internship application deadline: December 20, 2026."),
                            ("Developer", "This is a paid twelve-week internship. Our internship application deadline is December 20, 2026."),
                            ("Engineering Placement 2027", "Our internship application deadline is December 20, 2026."),
                            ("Industrial Placement, Software", "Our internships close to applications soon. Internship application deadline: December 20, 2026.")):
            with self.subTest(title):
                self.assertEqual(deadline.in_posting(text, BETWEEN, "Madison, WI", title=title), ("2026-12-20", True))
                self.assertEqual(discover.gate(text, BETWEEN, "Madison, WI", title=title), "expired")

    def test_one_that_may_be_the_jobs_is_shown_and_never_closes_it(self):
        for title, text in (("Firmware Engineer", "Internship applications close December 20, 2026."),
                            ("Firmware Engineer", "Our 10-week internship feeds our team. Our internship applications close December 20, 2026."),
                            ("Firmware Engineer", "Paid 6-month internship program for students. This full-time role is on site. Internship applications close December 20, 2026.")):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(text, BETWEEN, "Madison, WI", title=title), ("2026-12-20", False))
                self.assertEqual(discover.gate(text, BETWEEN, "Madison, WI", title=title), "")
        # Another job's, or one that only shares a word with a placement.
        for title in ("Firmware Engineer", "Job Placement Coordinator", "Placement Specialist", "Summer Camp Director"):
            with self.subTest(title):
                self.assertEqual(deadline.in_posting("Our summer internship application deadline is December 20, 2026.", BETWEEN, "Madison, WI", title=title), (None, True))


class NotesOnSomeoneElsesDay(Base):
    """A draft's notes copy the posting's date into their Deadline line. One the posting gives only to somebody else closes no job."""
    DAY = date(2026, 12, 20)

    def read(self, posting, line="- **Deadline:** December 20, 2026", title="Firmware Engineer", closes_on=None):
        (self.folder / "notes.md").write_text(f"# Notes\n\n{line}\n", encoding="utf-8")
        deadline._cache.clear()
        info = deadline.for_job(f"About us. {posting} Benefits.", self.folder, date(2026, 12, 29), closes_on, "Madison, WI", title=title)
        return info["deadline"], deadline.expired(info)

    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def test_it_never_passes_the_job(self):
        for posting in (*ForSomeoneElse.NOT_ITS_OWN, "Internal candidates have until December 20, 2026.", "Internal applicants: please apply by December 20."):
            with self.subTest(posting):
                self.assertEqual(self.read(posting), ("2026-12-20", False))

    def test_the_jobs_own_day_counts_where_the_posting_gives_one(self):
        for own, passed in (("January 31, 2027", False), ("December 24, 2026", True)):
            for posting in (f"Internal applicants must apply by December 20, 2026. Applications close {own}.", f"Applications close December 20, 2026 for internal candidates and {own} for all others."):
                with self.subTest(posting):
                    self.assertEqual(self.read(posting), ("2027-01-31" if "2027" in own else "2026-12-24", passed))

    def test_any_other_day_in_the_notes_is_as_firm_as_before(self):
        for posting in (*ForSomeoneElse.ITS_OWN, "", "We're hiring.", "Internal applicants must apply by December 12, 2026.", "Internal applicants must apply by December 20, 2026. This posting closes December 20, 2026.",
                        "Internal applicants must apply by December 20, 2026. The job closes to everyone on December 20, 2026."):
            with self.subTest(posting):
                self.assertEqual(self.read(posting), ("2026-12-20", True))
        text = "Internal applicants must apply by December 20, 2026."
        self.assertEqual(self.read(text, closes_on="2026-12-20"), ("2026-12-20", True))  # You set it yourself.
        self.assertEqual(self.read("Our internship application deadline is December 20, 2026.", title="Firmware Intern"), ("2026-12-20", True))

    def test_a_board_check_keeps_it(self):
        passed = []
        for text in ("Internal applicants: please apply by December 20, 2026.", "Applications close December 20, 2026."):
            job = self.add(source_id=text[:8], title="Principal Firmware Engineer", company=text[:8], location="Madison, WI", description=f"{text} firmware", status="ready", app_folder=str(self.folder))
            (self.folder / "notes.md").write_text("- **Deadline:** December 20, 2026\n", encoding="utf-8")
            passed.append(discover.settle_expired(self.conn, date(2026, 12, 29), CFG) and store.get_job(self.conn, job)["status"])
        self.assertEqual(passed, [[], "passed"])


class GoesOnPastIt(unittest.TestCase):
    """A date the posting's own words soften, which passes on no job once it has gone by, and the ones they don't."""
    SOFT = (
        "Apply by January 5, 2027. After that we're still hiring, just more slowly.",
        "Applications close January 5, 2027. We'll keep taking applications after that as seats come up.",
        "Application deadline: January 5, 2027. Later applications are welcome but may wait.",
        "Apply by January 5, 2027 to get the $1,500 sign-on bonus.",
        "There's a $1,000 hiring bonus for anyone who applies: apply by January 5, 2027.",
        "Apply before January 6, 2027. The job stays open after that date.",
        "Apply by January 5, 2027. Past that we continue to hire through spring.",
        "Closing: January 5, 2027",
    )
    FIRM = (
        "Apply by January 5, 2027. After that, no more applications will be taken.",
        "Apply by January 5, 2027. We're still a small team.",
        "Apply by January 5, 2027. After that we'll start interviews.",
        "Applications close January 5, 2027. Late applications will not be considered.",
        "Apply by January 5, 2027. After that, the posting closes and we open a new office.",
        "We offer a sign-on bonus, and applications close January 5, 2027.",
        "Closing date: January 5, 2027",
        "Apply by January 5, 2027. We are still hiring for other jobs.",
        "Deadline: January 5, 2027. Benefits include a yearly bonus.",
    )

    def test_a_date_hiring_goes_on_past_or_a_bonus_ends_by_is_not_firm(self):
        for texts, over in ((self.SOFT, False), (self.FIRM, True)):
            for text in texts:
                with self.subTest(text):
                    said = f"About us. {text} Benefits."
                    self.assertEqual(deadline.for_job(said, None, date(2027, 1, 2))["deadline"], "2027-01-05")
                    self.assertEqual(deadline.expired(deadline.for_job(said, None, date(2027, 1, 20))), over)

    def test_before_a_day_ends_on_the_day_before(self):
        today = date(2027, 1, 2)
        for text, want in (("Apply before January 20, 2027.", "2027-01-19"), ("Apply before: 01/20/2027 (posting is removed at 12:00 AM on this date)", "2027-01-19"),
                           ("Submit your resume on or before: 01/20/2027", "2027-01-20"), ("Apply before 01/20/2027 (removed at 12:00 AM on this date).", "2027-01-19"),
                           ("Please apply before Wednesday, January 20.", "2027-01-19"), ("Applications must be received before 1 February 2027.", "2027-01-31"),
                           ("Apply by January 20, 2027.", "2027-01-20"), ("Apply before January 20, 2027 at 5 pm.", "2027-01-20"),
                           ("Apply before noon on January 20, 2027.", "2027-01-20"), ("Submit your resume on or before January 20, 2027.", "2027-01-20")):
            with self.subTest(text):
                self.assertEqual(deadline.for_job(f"About us. {text} Benefits.", None, today)["deadline"], want)

    def test_a_day_with_dashes_and_its_month_by_name_is_read(self):
        today = date(2027, 1, 2)
        for text, want in (("Closing date: 12-Jan-2027", "2027-01-12"), ("Applications close 12-January-27", "2027-01-12"), ("Apply by 5-FEB-2027.", "2027-02-05"),
                           ("Closing date: 31-Feb-2027", None), ("Closing date: 12-Jan-2027-44", None), ("Our 5-May-2027 class is full.", None)):
            with self.subTest(text):
                self.assertEqual(deadline.for_job(f"About us.\n{text}\nBenefits.", None, today, place="Madison, WI")["deadline"], want)

    def test_a_plays_last_night_is_no_closing_date(self):
        for text in ("Opening: February 20, 2027\nClosing: March 15, 2027\nRehearsals start January 10.",
                     "Performances Thursday to Sunday. Closing: March 15, 2027."):
            with self.subTest(text):
                self.assertIsNone(deadline.for_job(text, None, date(2027, 1, 2))["deadline"])
                self.assertEqual(deadline.for_job("Closing: March 15, 2027", None, date(2027, 1, 2))["deadline"], "2027-03-15")

    def test_closing_the_books_is_the_jobs_work(self):
        for said, day in (("You will close the books by January 5, 2027.", None), ("The team will close out orders by January 5, 2027.", None),
                          ("You will close deals by January 5, 2027.", None), ("We will close the posting January 5, 2027.", "2027-01-05"),
                          ("This position will close January 5, 2027.", "2027-01-05"), ("The application window will close on January 5, 2027.", "2027-01-05")):
            with self.subTest(said):
                self.assertEqual(deadline.for_job(said, None, date(2027, 1, 2))["deadline"], day)


class LongText(unittest.TestCase):
    def test_a_long_run_of_closing_words_is_read_in_time(self):
        for words in ("Applications close December 20, 2026. ", "extended from ", "Applications due ", "closes 30 days after ", "our offices ", "Applications due December 1, 2026 ",
                      "we have extended the deadline ", "submit references ", "December 20, 2026 and ",
                      "Internal applicants and ", "Open until filled. Apply by December 20, 2026. ", "internal applicants must apply by December 20, 2026 ",
                      "our current employees apply by December 20, 2026, and ", "Internship applications close December 20, 2026. ", "Our 10-week internship "):
            with self.subTest(words):
                assert_linear(self, lambda times, words=words: deadline.in_posting(words * times, BETWEEN), 400)
        assert_linear(self, lambda times: deadline._only_for_others("Internal applicants must apply by December 20, 2026. " * times, date(2026, 12, 20), False, "", BETWEEN), 400)


if __name__ == "__main__":
    unittest.main()
