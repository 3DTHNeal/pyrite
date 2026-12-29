"""Deadlines, what to settle before applying, and moving quickly through prospects without losing anything."""
import json
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import mock

from support import CFG, Base  # Also sets up the throwaway workspace every path points into.

from pyrite import deadline, discover, interviews, server, store


def spelled(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


class PostingDeadline(unittest.TestCase):
    def test_the_ways_boards_write_a_closing_date(self):
        cases = {
            "Applications for this job will be accepted at least until November 6, 2026.": "2026-11-06",
            "We anticipate the application window for this opening will close on - 9 Nov 2026": "2026-11-09",
            "This posting is expected to close on November 16th, 2026.": "2026-11-16",
            "Application deadline: 2026-12-01": "2026-12-01",
        }
        for text, want in cases.items():
            self.assertEqual(deadline.from_posting(f"About us. {text} Benefits."), want, text)

    def test_a_date_that_isnt_a_deadline_is_left_alone(self):
        self.assertIsNone(deadline.from_posting("Founded on March 3, 2001. Apply by sending your resume."))
        self.assertIsNone(deadline.from_posting("Start no later than 30 days after an offer."))
        self.assertIsNone(deadline.from_posting(""))

    def test_more_ways_of_writing_it(self):
        cases = {
            "Applications accepted until 11/30/2026.": "2026-11-30",
            "Closing date: 30th of November 2026": "2026-11-30",
            "The posting will close at 11:59 PM Pacific Standard Time on Monday, November 16, 2026.": "2026-11-16",
            "Applications will close at 11:59 p.m. Pacific Time on Monday, November 16, 2026.": "2026-11-16",
            "Apply by Nov. 16, 2026": "2026-11-16",
        }
        for text, want in cases.items():
            self.assertEqual(deadline.from_posting(f"About us. {text} Benefits."), want, text)

    def test_the_usual_uk_and_eu_cues(self):
        # #335: these were never read, so such a posting showed no deadline and never reached Closing soon.
        cases = {
            "Deadline: April 2, 2027": "2027-04-02",
            "Applications close: 2 April 2027": "2027-04-02",
            "Applications close 02/04/2027": "2027-04-02",
            "Applications close 15/01/2027.": "2027-01-15",
            "Apply before April 2, 2027": "2027-04-01",
            "Last date to apply: April 2, 2027": "2027-04-02",
            "Last day to apply: April 2, 2027": "2027-04-02",
            "Closing: April 2, 2027": "2027-04-02",
            "Deadline: 05/01/2027": "2027-01-05",
            "Application closing date - 2 April 2027": "2027-04-02",
            "Full time | Deadline: 2 April 2027": "2027-04-02",
            "Apply now (Deadline: 2 April 2027)": "2027-04-02",
        }
        for text, want in cases.items():
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", place="Leeds, UK")[0], want)
        # Deadlines that aren't the posting's own closing date stay unread.
        for text in ("We work to tight deadlines. Founded April 2, 2001.", "Project deadline: April 2, 2027 for the launch",
                     "You'll own closing: the books close on schedule. Founded April 2, 2001.",
                     "Apply before you start. Start date April 2, 2027",
                     "Applications closed on March 1, 2026 for the last intake.", "We review applications closely by April 2, 2027"):
            with self.subTest(text):
                self.assertIsNone(deadline.from_posting(text))

    def test_more_uk_and_eu_closing_wordings(self):
        # #372: each of these gave no deadline.
        for text in ("The deadline is 03/02/2027.", "Closes: 3 February 2027", "Applications are open until 03/02/2027.",
                     "Submit your application by 03/02/2027.", "Applications must be received by 03/02/2027",
                     "Vacancy closes 03/02/2027", "Expiry date: 03/02/2027", "Closing on 3 February 2027.",
                     "Please submit your CV and cover letter by 3 February 2027.", "We are accepting applications until 03/02/2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", place="London, UK")[0], "2027-02-03")
        # The same words about something else aren't a closing date.
        for text in ("Our office is open until 6pm. Founded 03/02/2001.", "The project deadline is tight. Founded 03/02/2001.",
                     "Submit your expenses by the 5th. Posted 03/02/2027.", "Store closes: 9pm daily. Founded 03/02/2001.",
                     "Your visa expiry date: we sponsor. Posted 03/02/2027.", "Submitted by HR on 03/02/2027."):
            with self.subTest(text):
                self.assertIsNone(deadline.in_posting(f"About us. {text} Benefits.", place="London, UK")[0])

    def test_two_more_closing_date_labels(self):
        # #393: neither gave a deadline.
        for text in ("Deadline for submissions: 03/02/2027", "Last date of application: 03.02.2027",
                     "Last date for application: 3 February 2027", "Deadline for applying: 03/02/2027"):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", place="London, UK")[0], "2027-02-03")

    def test_a_duty_date_isnt_a_closing_date(self):
        # #388: these read as the closing date, so a pan dropped the posting as expired.
        today = date(2026, 12, 12)
        for text in ("You will help the team submit our 510(k) by June 30, 2026.",
                     "Last year we had to submit the renewal before 1 March 2026.",
                     "All invoices must be received by 30 November 2026.",
                     "The deadline is 15 October 2026 for phase one.",
                     "Reports submitted no later than 1 March 2026 are reviewed."):
            with self.subTest(text):
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", today, place="Austin, TX"), "")
        for text in ("Submit the grant renewal before 1 March 2027.", "Invoices must be submitted by 1 March 2027.",
                     "The deadline is 1 March 2027 for phase one."):
            with self.subTest(text):
                self.assertIsNone(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX")[0])
        # Tied to applying, they still are.
        for text in ("Submit your résumé on or before 1 March 2027.", "Please submit your CV and cover letter by 1 March 2027.",
                     "CVs must be received by 1 March 2027.", "Completed applications must be submitted by 1 March 2027.",
                     "To apply, send your CV to the address below. The deadline is 1 March 2027 for all candidates.",
                     "Resumes received no later than 1 March 2027 will be considered."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-03-01", True))
        # A bare "the deadline is" with nothing after its date is read, but isn't sure enough to pass on the job by itself.
        self.assertEqual(deadline.in_posting("About us. The deadline is 1 March 2026. Benefits.", today, "Austin, TX"),
                         ("2026-03-01", False))
        self.assertEqual(discover.gate("About us. The deadline is 1 March 2026. Benefits.", today, place="Austin, TX"), "")
        # A time after the date is still nothing after it, and "applications" alone, as in web applications, isn't applying.
        for text in ("The deadline is March 1, 2027, 11:59 PM Pacific Time.", "The deadline is 1 March 2027 at noon (CET).",
                     "The deadline is 1 March 2027 at the latest.", "You will build web applications. The deadline is 1 March 2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-03-01", False))
        for text in ("You will review grant applications. The deadline is 1 March 2027 for phase one.",
                     "The deadline is 1 March 2027 for the audit."):
            with self.subTest(text):
                self.assertIsNone(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX")[0])
        self.assertEqual(deadline.in_posting("About us. Please submit a cover letter, résumé and three references through the "
                                             "online portal by March 1, 2027. Benefits.", today, "Austin, TX"), ("2027-03-01", True))

    def test_a_priority_date_is_a_floor_not_a_closing_date(self):
        # #405: each of these read as a firm closing date, so the pan dropped the posting and the sweep passed on it,
        # though the posting stays open past it.
        today = date(2026, 12, 13)
        for text in ("Applications received by January 15, 2027 will receive priority consideration. Applications will be "
                     "accepted until the position is filled.",
                     "For full consideration, applications should be submitted by January 15, 2027.",
                     "Priority will be given to applications received by January 15, 2027.",
                     "CVs received by 15 January 2027 will be considered in the first round.",
                     "Applications received by January 15, 2027 will be reviewed first.",
                     "Applications received before January 16, 2027 are guaranteed consideration.",
                     "Applications submitted by January 15, 2027 will be reviewed."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", False))
                info = deadline.for_job(f"About us. {text} Benefits.", None, date(2027, 1, 20), place="Austin, TX")
                self.assertFalse(deadline.expired(info))
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", date(2027, 1, 20), place="Austin, TX"), "")
        # "Until filled" in the sentence after a closing date makes it a floor too.
        self.assertEqual(deadline.in_posting("Applications close January 15, 2027. After that, applications will be accepted "
                                             "until the position is filled.", today, "Austin, TX"), ("2027-01-15", False))
        # One that must be in by then is still firm.
        for text in ("Applications must be received by January 15, 2027.", "CVs must be submitted by January 15, 2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", True))

    def test_a_firm_closing_date_after_a_priority_date_wins(self):
        # #426: the first cue returned even when it was only a floor, so the real closing date after it was lost, and
        # the job was never passed once that had gone by.
        today = date(2026, 12, 13)
        for text, want in (
                ("Applications received by January 15, 2027 will receive priority consideration. Applications close "
                 "March 1, 2027.", "2027-03-01"),
                ("For full consideration, apply by January 15, 2027. Closing date: March 1, 2027.", "2027-03-01"),
                ("Applications received by January 15, 2027 will receive priority consideration. The final closing date is "
                 "February 1, 2027.", "2027-02-01"),
                ("For full consideration, apply by January 15, 2027. Applications close February 1, 2027.", "2027-02-01"),
                ("Priority deadline: January 15, 2027. Final deadline: February 1, 2027.", "2027-02-01"),
                ("Applications will be accepted at least until January 15, 2027. Closing date: February 1, 2027.", "2027-02-01")):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), (want, True))
                gone = date.fromisoformat(want) + timedelta(days=9)
                self.assertTrue(deadline.expired(deadline.for_job(f"About us. {text} Benefits.", None, gone, place="Austin, TX")))
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", gone, place="Austin, TX"), "expired")
        # A priority date alone, or one with no firm date after it, stays a floor, and a firm date no later than the
        # floor's doesn't make it firm.
        self.assertEqual(deadline.in_posting("Priority deadline: January 15, 2027. Benefits.", today, "Austin, TX"),
                         ("2027-01-15", False))
        self.assertEqual(deadline.in_posting("Applications accepted at least until January 15, 2027. Closing date: January 15, "
                                             "2027.", today, "Austin, TX"), ("2027-01-15", False))
        self.assertEqual(deadline.in_posting("For full consideration, apply by January 15, 2027. Applications will be accepted "
                                             "until the position is filled.", today, "Austin, TX"), ("2027-01-15", False))

    def test_firm_closing_lines_that_mention_priority_or_a_first_round_stay_firm(self):
        # #426: "should" wasn't a must, and "first round" or "priority" anywhere in the sentence made the date a floor.
        today = date(2026, 12, 13)
        for text in ("Completed applications should be received by 15 January 2027.",
                     "Applications should be submitted before 15 January 2027 at 12 noon.",
                     "Applications must be received by January 15, 2027, and first round interviews begin February 1.",
                     "Closing date: 15 January 2027 (first round interviews w/c 25 January).",
                     "Applications close January 15, 2027 (priority given to internal candidates).",
                     "Applications close January 15, 2027; internal candidates will be given priority.",
                     "Applications close January 15, 2027; internal candidates will be considered with priority."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", True))
        # Priority for those who apply by then is still a floor.
        for text in ("Priority will be given to candidates who apply by January 15, 2027.",
                     "Apply by January 15, 2027 for priority consideration.",
                     "Apply by January 15, 2027 to be given priority.",
                     "CVs should be submitted by January 15, 2027 and will receive priority.",
                     "Deadline: January 15, 2027 (priority).",
                     "Applications received by January 15, 2027 will be considered in the first round of interviews."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", False))

    def test_priority_wordings_stay_floors(self):
        # #460: narrowing the priority words in #426 made these firm, so the job turned red and was passed after the
        # date, though the posting stays open.
        today = date(2026, 12, 13)
        for text in ("Priority application deadline: January 15, 2027.",
                     "Applications must be received by January 15, 2027 to ensure priority.",
                     "Apply by January 15, 2027 to be considered with priority.",
                     "Priority filing date: Applications accepted until January 15, 2027.",
                     "Apply by January 15, 2027 to guarantee priority."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", False))
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", date(2027, 1, 20), place="Austin, TX"), "")

    def test_a_later_date_beats_a_floor_only_when_its_about_applying(self):
        # #460: any later "closes on" or "will close", such as an office closure or benefits enrollment, beat the floor
        # and showed as the job's Apply by.
        today = date(2026, 12, 13)
        for text in ("Applications are accepted at least until January 15, 2027. The office closes on December 24, 2027 for "
                     "the holidays.",
                     "Applications are accepted at least until January 15, 2027. Benefits enrollment will close on March 3, 2027.",
                     "Priority deadline: January 15, 2027. Our campus is scheduled to close on March 3, 2027 for renovation."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", False))
        for text in ("Applications are accepted at least until January 15, 2027. This posting will close on March 3, 2027.",
                     "Priority deadline: January 15, 2027. The position closes on March 3, 2027.",
                     "Priority deadline: January 15, 2027. Applications will close on March 3, 2027.",
                     "Priority deadline: January 15, 2027. We will close the search on March 3, 2027; apply soon.",
                     "Applications are accepted at least until January 15, 2027. Both positions will close on March 3, 2027.",
                     "Priority deadline: January 15, 2027. This requisition closes on March 3, 2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-03-03", True))

    def test_a_bare_close_about_something_else_isnt_a_deadline_without_a_floor_either(self):
        # #474: the #460 test ran only after a floor, so with none, an office closure was the job's firm Apply by.
        today = date(2026, 12, 13)
        for text in ("The office closes on December 24, 2026 for the holidays.",
                     "Benefits enrollment will close on March 3, 2027.",
                     "Our campus is scheduled to close on March 3, 2027 for renovation.",
                     "Our Leeds site will close on March 3, 2027, and the team moves to York.",
                     # func-closes-on: what closes is plainly something else: a place, a holiday, a deal.
                     "Our offices will close on December 24, 2026 for the holidays.",
                     "The building closes on December 24, 2026.", "Holiday hours: the site closes on December 24, 2026.",
                     "The acquisition is expected to close on March 3, 2027.",
                     "The benefits enrollment window closes on March 3, 2027.",
                     "We're based in a historic building, which closes on December 24, 2026 for the holidays.",
                     "Our offices, which will close on December 24, 2026, reopen in January."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), (None, True))
                self.assertEqual(discover.gate(f"About us. {text} Benefits.", date(2027, 4, 1), place="Austin, TX"), "")
        # One about the posting, or one that is a closing date's label, still is.
        for text in ("This posting will close on March 3, 2027.", "The application window will close on March 3, 2027.",
                     "Closing on March 3, 2027.", "- Closes on March 3, 2027", "Both positions will close on March 3, 2027.",
                     "We will close the search on March 3, 2027; apply soon.", "Location: Austin. Closing on March 3, 2027.",
                     # A label after a board's separator stands alone too.
                     "Location: Austin | Closes on March 3, 2027", "Full time · Closing on March 3, 2027",
                     "Salary: 40k (Closes on March 3, 2027)", "Status: Closes on March 3, 2027", "Austin - Closing on March 3, 2027",
                     "Hiring closes on March 3, 2027.",
                     # func-closes-on: a posting calls itself many things, so a "closes on" counts unless what closes is
                     # plainly something else.
                     "This opportunity closes on March 3, 2027.", "The listing closes on March 3, 2027.",
                     "This competition closes on March 3, 2027.", "The req closes on March 3, 2027.",
                     "The window closes on March 3, 2027.", "This advertisement will close on March 3, 2027.",
                     "Based in our Austin office, this listing closes on March 3, 2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-03-03", True))

    def test_a_closing_date_that_may_come_early_once_filled_stays_firm(self):
        # #426: closing early once filled leaves the date the last day, and interviews until it's filled say nothing of
        # applications.
        today = date(2026, 12, 13)
        for text in ("Closing date: 15 January 2027. This vacancy may close early once filled.",
                     "Applications close January 15, 2027. Interviews will be held until the role is filled.",
                     "Applications close January 15, 2027. Candidates will be interviewed until the role is filled.",
                     "Closing date: 15 January 2027. We reserve the right to close the vacancy early once it is filled.",
                     "Applications close January 15, 2027, and the posting may close sooner when filled."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", True))
        for text in ("Closing date: 15 January 2027. Applications will be accepted until the position is filled.",
                     "Closing date: 15 January 2027. Open until filled.",
                     "Closing date: 15 January 2027. The vacancy will remain open until filled.",
                     "Apply by January 15, 2027 or until the position is filled.",
                     "Applications close at 5 p.m. Pacific Time on January 15, 2027 or until filled."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", False))

    def test_closing_dates_the_candidate_submits_by_are_read(self):
        # #405: tying the cues to applying in #388 lost these, so the job had no Apply by and no Closing soon.
        today = date(2026, 12, 13)
        for text in ("The deadline is 15 January 2027 for applications.", "The deadline is 15 January 2027 for all applications.",
                     "The deadline is 15 January 2027 for receipt of applications.",
                     "The deadline is 15 January 2027 for this position.", "The deadline is 15 January 2027 for this role.",
                     "To apply, submit by January 15, 2027.", "Interested candidates should submit no later than January 15, 2027.",
                     "Please submit a resume, cover letter, three references and a writing sample to the hiring committee by "
                     "January 15, 2027.",
                     "Interested applicants should submit their materials by January 15, 2027.",
                     "Applicants must submit all materials by January 15, 2027.", "Candidates must submit by January 15, 2027.",
                     "Candidates should submit a portfolio by January 15, 2027.", "To be considered, submit by January 15, 2027.",
                     "Submit your materials by January 15, 2027."):
            with self.subTest(text):
                self.assertEqual(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX"), ("2027-01-15", True))
        # A duty of the job's, even a candidate's, still isn't one.
        for text in ("The successful candidate will submit monthly reports by January 15, 2027.",
                     "Candidates will help the team submit our 510(k) by January 15, 2027.",
                     "Candidates may submit questions by January 15, 2027.",
                     "The deadline is 15 January 2027 for phase one.", "Submit your expenses by January 15, 2027."):
            with self.subTest(text):
                self.assertIsNone(deadline.in_posting(f"About us. {text} Benefits.", today, "Austin, TX")[0])

    def test_a_date_written_day_first_is_read_day_first(self):
        # 02/04/2027 is 4 February in the US and 2 April almost everywhere else. A date with dots is always day first.
        self.assertEqual(deadline.in_posting("Closing date: 15.01.2027."), ("2027-01-15", True))
        self.assertEqual(deadline.in_posting("Closing date: 02.04.2027."), ("2027-04-02", True))
        self.assertEqual(deadline.in_posting("Closing date: 15/01/2027."), ("2027-01-15", True))
        # Where it can be either, the posting's place says, then the currency it pays in, and otherwise it's the US way.
        for place in ("London, England, United Kingdom", "Berlin, Germany", "Remote - EMEA"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting("Closing date: 02/04/2027.", place=place)[0], "2027-04-02")
        for place in ("Madison, WI", "Remote - US", "Toronto, ON, Canada", ""):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting("Closing date: 02/04/2027.", place=place)[0], "2027-02-04")
        self.assertEqual(deadline.in_posting("Salary £50,000. Closing date: 02-04-2027.")[0], "2027-04-02")
        self.assertEqual(deadline.in_posting("Salary €50,000. Closing date: 02/04/2027.", place="Remote")[0], "2027-04-02")
        self.assertEqual(deadline.in_posting("Salary £50,000. Closing date: 02/04/2027.", place="Austin, TX")[0], "2027-02-04")
        self.assertEqual(deadline.in_posting("Pay $50,000. Closing date: 02/04/2027.")[0], "2027-02-04")
        # The job's place reaches the deadline the dashboard shows, and the check that drops a posting too late to apply for.
        uk = "Closing date: 02/04/2027."
        self.assertEqual(deadline.for_job(uk, None, date(2027, 3, 1), place="Leeds, UK")["days_to_deadline"], 32)
        self.assertEqual(discover.gate(uk, date(2027, 3, 1), place="Leeds, UK"), "")
        self.assertEqual(discover.gate(uk, date(2027, 3, 1)), "expired")
        # Notes that copy the posting's date in numbers are read the same way, since they win over it.
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "notes.md").write_text("- **Deadline:** 02/04/2027, from the posting.\n", encoding="utf-8")
            self.assertEqual(deadline.for_job(uk, Path(tmp), date(2027, 3, 1), place="Leeds, UK")["deadline"], "2027-04-02")
            self.assertEqual(deadline.for_job(uk, Path(tmp), date(2027, 3, 1), place="Austin, TX")["deadline"], "2027-02-04")

    def test_a_country_code_that_is_also_a_state_code_is_the_country(self):
        # #329: "DE" after Berlin is Germany, not Delaware, and "IN" after Pune is India, not Indiana.
        for place in ("Berlin, DE", "Munich, DE", "Pune, IN", "Tel Aviv, IL", "Berlin, DE | Munich, Germany"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting("Closing date: 02/04/2027.", place=place)[0], "2027-04-02")
        # The American towns of those names, and a list that names a US place too, stay month first.
        for place in ("Wilmington, DE", "Indianapolis, IN", "Chicago, IL", "Berlin, NH", "Austin, TX | Berlin, DE"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting("Closing date: 02/04/2027.", place=place)[0], "2027-02-04")

    def test_the_country_a_place_names_decides_not_a_list_of_its_cities(self):
        # #356: any city followed by a country's code or name is abroad, not only the few cities Pyrite knows.
        closing = "Closing date: 05/01/2027."
        for place in ("Lyon, FR", "Utrecht, NL", "Eindhoven, NL", "Rome, IT", "Valencia, ES", "Porto, PT", "Ghent, BE",
                      "Graz, AT", "Milan, IT", "Wien, AT", "Remote - NL", "Remote (FR)", "Hamburg, Germany",
                      "Cologne, Deutschland", "Remote - Germany", "Germany - Remote", "Remote in Spain", "Leeds, UK",
                      "Stuttgart, DE, Germany", "Utrecht, Netherlands | Remote - EU", "Mexico City, Mexico",
                      "Remote - Latin America", "Remote - LATAM"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-01-05")
        # A code that is a US state's too is the country when the posting pays in that country's money...
        for place, pay in (("Hamburg, DE", "Gehalt: 65.000 - 75.000 EUR"), ("Frankfurt, DE", "Salary: €70.000 – €80.000"),
                           ("Remote - DE", "€70.000"), ("DE", "EUR 70,000"), ("Gurgaon, IN", "₹18,00,000 a year"),
                           ("Haifa, IL", "₪30,000 a month"), ("Bogota, CO", "COP 9.000.000")):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(f"{pay}. {closing}", place=place)[0], "2027-01-05")
        # ...or, once the Census list is here, when the list has no town of that name in that state.
        for place in ("Hamburg, DE", "Cologne, DE", "Dresden, DE", "Gurgaon, IN", "Haifa, IL", "Bogota, CO"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-01-05")
        # A US town the list does place in that state stays month first, whatever money the posting names, and so does
        # one paying in dollars, or a code with no town, which could as well be the state.
        for place, text in (("Wilmington, DE", f"Berlin office: €70.000. {closing}"), ("Chicago, IL", f"£50,000. {closing}"),
                            ("Kassel, DE", f"Pay: $90,000 - $110,000. {closing}"), ("Remote - DE", closing), ("DE", closing),
                            ("Boston, MA", f"€70.000. {closing}"), ("Paris, Texas", closing), ("Toronto, CA", closing),
                            ("Manila, PH", closing), ("Remote - Canada", closing), ("Mexico, MO", closing),
                            ("Hamburg, DE | Austin, TX", f"€70.000. {closing}"), ("Kassel, DE", f"US$90,000. {closing}"),
                            ("London, ON", closing), ("Remote - North America", closing)):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(text, place=place)[0], "2027-05-01")
        # Without the list, a town Pyrite doesn't know is taken at its code's word, as before.
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            self.assertEqual(deadline.in_posting(closing, place="Kassel, DE")[0], "2027-05-01")
            self.assertEqual(deadline.in_posting(f"€70.000. {closing}", place="Kassel, DE")[0], "2027-01-05")

    def test_a_code_shared_with_a_country_doesnt_force_month_first(self):
        # #390: SK is Slovakia's as well as Saskatchewan's, MH and MP Indian states' as well as US territories', and PR
        # Paraná's as well as Puerto Rico's.
        closing = "Closing date: 05/01/2027."
        for place, text in (("Bratislava, SK", f"Salary: 30 000 - 40 000 EUR per year. {closing}"), ("Bratislava, SK", closing),
                            ("Pune, MH", closing), ("Curitiba, PR", closing), ("Indore, MP", closing),
                            ("Nitra, SK", f"Salary: 30 000 - 40 000 EUR per year. {closing}"), ("Aurangabad, MH", f"₹12,00,000. {closing}"),
                            ("Londrina, PR", f"R$ 9.000 por mês. {closing}")):
            with self.subTest(place=place, text=text):
                self.assertEqual(deadline.in_posting(text, place=place)[0], "2027-01-05")
        # Without anything that says it's abroad, the province or territory still reads month first.
        for place, text in (("Regina, SK", closing), ("Saskatoon, SK", closing), ("San Juan, PR", closing),
                            ("Saipan, MP", closing), ("Pago Pago, AS", closing), ("Regina, SK, Canada", f"€70.000. {closing}"),
                            ("San Juan, PR", f"$60,000. {closing}")):
            with self.subTest(place=place, text=text):
                self.assertEqual(deadline.in_posting(text, place=place)[0], "2027-05-01")

    def test_a_place_written_code_first_names_its_country(self):
        # #390: Workday and other boards write "NL-Utrecht" or "DE-HH-Hamburg".
        closing = "Closing date: 05/01/2027."
        for place in ("NL-Utrecht", "NL-UT-Utrecht", "FR-ARA-Lyon", "DE-Hamburg", "DE-HH-Hamburg", "IN-MH-Pune",
                      "DE-BY-Munich", "ES-Valencia | NL-Utrecht"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-01-05")
        for place in ("US-TX-Austin", "USA-WI-Madison", "TX-Austin", "CA-ON-Toronto", "DE-Wilmington", "IL-Chicago",
                      "IL-CHI-Chicago"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-05-01")
        # A region's code says the first is a country's, even for a town Pyrite doesn't know and before the Census list.
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for place in ("DE-NW-Gütersloh", "Gütersloh, NW, DE"):
                with self.subTest(place):
                    self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-01-05")

    def test_a_german_city_reads_day_first_without_euros_or_the_census_list(self):
        # #390: "Hamburg, DE" needed euro pay or the Census list, which is downloaded only once home and miles are set.
        closing = "The deadline is 12/01/2027."
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for place in ("Hamburg, DE", "Bremen, DE", "Frankfurt am Main, DE", "Düsseldorf, DE", "Gurgaon, IN", "Haifa, IL",
                          "Bogotá, CO", "Buenos Aires, AR", "Jakarta, ID"):
                with self.subTest(place):
                    self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-01-12")
            for place in ("Wilmington, DE", "Kassel, DE", "Chicago, IL", "Boise, ID", "Remote - DE"):
                with self.subTest(place):
                    self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-12-01")

    def test_a_city_alone_takes_its_country_from_the_place_of_yours_it_matched(self):
        # #412: Personio, Recruitee and Teamtailor often give the office as the city alone, so "Hamburg" was read the US
        # way though it matched your place "Hamburg, Germany", and Apply by said Dec 1 for 12 Jan.
        closing = "Deadline for submissions: 12/01/2027"
        yours = ("Hamburg, Germany", "Utrecht, NL", "Manchester, UK", "Lyon, France", "Madison, WI", "Toronto, Canada")
        for place in ("Hamburg", "Utrecht", "Manchester", "Lyon", "Hamburg (Hybrid)", "Hamburg | Lyon"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place, places=yours)[0], "2027-01-12")
                self.assertEqual(deadline.for_job(closing, None, date(2026, 12, 13), place=place, places=yours)["deadline"],
                                 "2027-01-12")
                # Pyrite knows all but Manchester abroad by name, with no place of yours to say so (#881).
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-12-01" if place == "Manchester" else "2027-01-12")
        # A place of yours in the US or Canada, or none that matches a town Pyrite doesn't know, leaves it the US way.
        for place in ("Toronto", "Calgary", "Madison", "Geneva", "Hamburg, NY", "Manchester, NH", "Hamburg | Austin, TX"):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place, places=yours)[0], "2027-12-01")
        # The pan's check of a new posting and the sweep read it the same way.
        cfg = {**CFG, "location": {**CFG["location"], "places": list(yours)}}
        self.assertEqual(discover.gate(closing, date(2027, 1, 20), place="Hamburg", places=deadline.your_places(cfg)), "expired")
        self.assertEqual(discover.gate(closing, date(2027, 1, 10), place="Hamburg", places=deadline.your_places(cfg)), "")


    def test_a_region_code_that_is_a_states_too_takes_the_country_of_the_place_of_yours_it_matched(self):
        # "Perth, WA" counts as your "Perth, Australia" for the score, since WA is Western Australia's code and Perth no
        # town Pyrite knows in Washington, but its dates were read the US way, as WA is Washington's too.
        closing = "Deadline for submissions: 12/01/2027"
        for place, yours in (("Perth, WA", ("Perth, Australia",)), ("Chennai, TN", ("Chennai, India",)),
                             ("Perth, WA (Hybrid)", ("Perth, Australia",)), ("Utrecht, UT", ("Utrecht, Netherlands",))):
            with self.subTest(place):
                self.assertEqual(deadline.in_posting(closing, place=place, places=yours)[0], "2027-01-12")
                self.assertEqual(deadline.in_posting(closing, place=place)[0], "2027-12-01")
        # A town Pyrite knows in the state stays the state's, and so does one that matches no place of yours.
        for place, yours in (("Salem, OR", ("Salem, India",)), ("Newcastle, WA", ("Newcastle, Australia",)),
                             ("Seattle, WA", ("Perth, Australia",)), ("Perth, WA", ("Perth, Scotland",))):
            with self.subTest(place, yours=yours):
                self.assertEqual(deadline.in_posting(closing, place=place, places=yours)[0], "2027-12-01")
    def test_pay_then_the_link_break_the_tie_before_the_state(self):
        # A town Pyrite doesn't know after a code a US state shares with a country, before the Census list: the pay's
        # currency decides, then the posting's link where its host is the country's own, and only then the state.
        closing = "The deadline is 12/01/2027."
        day, month = "2027-01-12", "2027-12-01"
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for place, text, link, want in (
                    ("Kassel, DE", "Gehalt: 60.000 € im Jahr.", "", day), ("Kassel, DE", "Pay: $90,000 - $110,000.", "", month),
                    ("Kassel, DE", "", "", month), ("Salem, IN", "₹12,00,000 a year.", "", day),
                    ("Salem, IN", "Pay: USD 40,000.", "", month), ("Kiryat Ono, IL", "₪30,000 a month.", "", day),
                    ("Envigado, CO", "COP 9.000.000", "", day), ("Lanus, AR", "ARS 900.000", "", day),
                    ("Depok, ID", "IDR 15.000.000", "", day), ("Remote - DE", "€70.000", "", day),
                    # The link, when the pay says nothing: a host in the country's own domain.
                    ("Kassel, DE", "", "https://karriere.example.de/jobs/42", day),
                    ("Salem, IN", "", "https://careers.example.co.in/42", day),
                    ("Ramat Yishai, IL", "", "https://jobs.example.co.il/42", day),
                    ("Envigado, CO", "", "https://empleo.example.com.co/42", day),
                    ("Kassel, DE", "", "https://de.indeed.com/viewjob?jk=42", day),
                    ("Kassel, DE", "", "https://www.usajobs.gov/job/42", month),
                    # Hosts that say nothing of the employer's country: Personio's feed is on .de for every employer,
                    # Lever's on .co, and the rest on .com.
                    ("Kassel, DE", "", "https://acme.jobs.personio.de/job/42", month),
                    ("Envigado, CO", "", "https://jobs.lever.co/acme/42", month),
                    ("Envigado, CO", "", "https://jobs.eu.lever.co/acme/42", month),
                    ("Kassel, DE", "", "https://acme.teamtailor.com/jobs/42", month),
                    ("Kassel, DE", "", "https://acme.recruitee.com/o/42", month),
                    ("Kassel, DE", "", "https://www.glassdoor.de/job-listing/42", month),
                    ("Kassel, DE", "", "https://de.linkedin.com/jobs/view/42", month),
                    # Pay comes before the link.
                    ("Kassel, DE", "Pay: $90,000 - $110,000.", "https://karriere.example.de/jobs/42", month),
                    ("Kassel, DE", "Gehalt: 60.000 €.", "https://www.usajobs.gov/job/42", day),
                    # A town Pyrite knows in the state stays the state's, whatever the pay or link says.
                    ("Dover, DE", "€70.000", "", month), ("Chicago, IL", "₪30,000 a month.", "", month),
                    ("Boise, ID", "", "https://karir.example.co.id/42", month),
                    ("Wilmington, DE", "€70.000", "https://karriere.example.de/jobs/42", month),
                    # A funding round in dollars isn't the pay, and a currency's code counts only beside a figure: ILS
                    # is an aircraft's landing system too, and RS 485 a serial link.
                    ("Kassel, DE", "We raised $40M last year.", "https://karriere.example.de/jobs/42", day),
                    ("Mattoon, IL", "Experience with ILS and GPS approaches.", "", month),
                    ("Mattoon, IL", "Salary: 30,000 NIS a month.", "", day),
                    ("Batesville, IN", "Experience with RS 485 and CAN.", "", month),
                    ("Salem, IN", "Rs. 12,00,000 a year.", "", day)):
                with self.subTest(place=place, text=text, link=link):
                    self.assertEqual(deadline.in_posting(f"{text} {closing}", place=place, link=link)[0], want)
                    self.assertEqual(deadline.for_job(f"{text} {closing}", None, date(2026, 12, 13), place=place,
                                                      link=link)["deadline"], want)

    def test_a_place_of_yours_breaks_the_tie_before_the_pay(self):
        # "Kassel, Germany" in your places says which Kassel a posting's "Kassel, DE" is, so its dates and its score agree.
        closing = "The deadline is 12/01/2027."
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for text in ("", "Pay: $90,000 - $110,000."):
                with self.subTest(text=text):
                    self.assertEqual(deadline.in_posting(f"{text} {closing}", place="Kassel, DE",
                                                         places=("Kassel, Germany",))[0], "2027-01-12")
            # A place of yours written with the same code says nothing more than the posting does.
            self.assertEqual(deadline.in_posting(closing, place="Kassel, DE", places=("Kassel, DE",))[0], "2027-12-01")
            self.assertEqual(deadline.in_posting(f"€70.000 {closing}", place="Kassel, DE",
                                                 places=("Kassel, Delaware",))[0], "2027-12-01")

    def test_dollars_another_us_place_explains_dont_make_a_town_abroad_the_state(self):
        # "Austin, TX | Kassel, DE" paying in dollars pays them in Austin. The list has no Kassel in Delaware, so Kassel
        # is in Germany, as it is when the posting pays nothing.
        self.assertTrue(deadline.nearby.have("place"))
        for place, text, want in (("Austin, TX | Kassel, DE", "Pay: $150,000 - $180,000.", "Kassel, Germany"),
                                  ("Kassel, DE | Austin, TX", "Pay: $150,000.", "Kassel, Germany"),
                                  ("Kassel, DE", "Pay: $150,000.", "Kassel, Delaware"),
                                  ("Austin, TX | Kassel, DE", "€70.000", "Kassel, Germany"),
                                  ("Kassel, DE", "", "Kassel, Germany")):
            with self.subTest(place=place, text=text):
                self.assertIn(want, deadline.written_out(place, text, states=True))
        # A posting that lists a US place is still read month first.
        self.assertFalse(deadline.day_first("€70.000", "Austin, TX | Kassel, DE"))

    def test_the_other_places_a_posting_lists_with_the_same_code_say_what_it_means(self):
        # "Munich, DE | Kassel, DE" uses DE one way: Munich is in Germany, so Kassel is too, before the Census list.
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for place in ("Munich, DE | Kassel, DE", "Kassel, DE; Hamburg, DE", "Kassel or Gütersloh, NW, DE | Bremen, DE"):
                with self.subTest(place):
                    self.assertTrue(deadline.day_first("", place))
                    self.assertNotIn("Delaware", deadline.written_out(place, states=True))
            # And "Wilmington, DE | Felton, DE" uses it for Delaware, whatever the pay. Sides that disagree say nothing.
            self.assertEqual(deadline.written_out("Wilmington, DE | Felton, DE", "€70.000", states=True),
                             "Wilmington, Delaware | Felton, Delaware")
            self.assertEqual(deadline.written_out("Munich, DE | Wilmington, DE | Felton, DE", "Pay: $90,000.", states=True),
                             "Munich, Germany | Wilmington, Delaware | Felton, Delaware")
            self.assertEqual(deadline.written_out("Munich, DE | Wilmington, DE | Felton, DE", "€70.000", states=True),
                             "Munich, Germany | Wilmington, Delaware | Felton, Germany")
            # A town Pyrite knows abroad that shares the code by a comma, as Munich does in "Munich or Kassel, DE", says
            # the same, whatever the pay.
            for text in ("", "Pay: $90,000."):
                with self.subTest(text=text):
                    self.assertTrue(deadline.day_first(text, "Munich or Kassel, DE"))
                    self.assertEqual(deadline.written_out("Munich or Kassel, DE", text, states=True), "Munich or Kassel, Germany")
            self.assertEqual(deadline.written_out("Wilmington or Felton, DE", "€70.000", states=True),
                             "Wilmington or Felton, Delaware")

    def test_pay_read_around_its_figures_is_the_pay_read_whole(self):
        # The pay is read only near a posting's figures, for speed, and must find just what reading it all would.
        import random
        rng = random.Random(7)
        words = ["$", "€", "₹", "₪", "US$", "COL$", "COP", "EUR", "NIS", "Rs.", "LPA", "lakhs", "million", "k", "120,000",
                 "60.000", "18,00,000", "5", "28", "2026", "1.5", "-", "to", "salary", "NIS2", ",", "(", "x" * 30]
        for _ in range(3000):
            text = "".join(rng.choice(words) + rng.choice(["", " "]) for _ in range(rng.randint(1, 16)))
            self.assertEqual([hit.group(0) for hit in deadline._pay_hits(text)],
                             [hit.group(0) for hit in deadline._PAY.finditer(text)], text)

    def test_only_a_figure_paid_in_a_currency_says_where(self):
        # The pay is read from figures with a sign or code written with them, as pay.parse reads them, never from a word
        # alone: NIS2 is an EU law, COP28 a climate summit and "LPA" a program's name. And a posting that pays in dollars
        # isn't moved abroad by another currency it names without a figure.
        closing = "The deadline is 12/01/2027."
        day, month = "2027-01-12", "2027-12-01"
        with mock.patch.object(deadline.nearby, "folder", lambda: Path("/nonexistent-places")):
            for place, text, want in (
                    ("Remote - IL", "Salary $150,000. NIS2 and SOC 2 experience.", month),
                    ("Mattoon, IL", "Experience with NIS2 and the NIS 2 directive.", month),
                    ("Remote - CO", "Salary $150,000. We spoke at COP28.", month),
                    ("Envigado, CO", "We spoke at COP 28 in Dubai.", month),
                    ("Salem, IN", "Our LPA program pays $90,000.", month),
                    ("Kassel, DE", "Benefits paid in EUR. Salary $120,000.", month),
                    ("Kassel, DE", "We raised €40M. Salary $120,000.", month),
                    ("Kassel, DE", "Salary A$150,000.", month),
                    # A figure in the country's money says so, written either side of its sign or code.
                    ("Salem, IN", "CTC 12 LPA.", day), ("Salem, IN", "₹ 18,00,000 per year.", day),
                    ("Mattoon, IL", "NIS 30,000 a month.", day), ("Envigado, CO", "COP$ 9.000.000", day),
                    ("Envigado, CO", "COL$9.000.000", day), ("Lanus, AR", "AR$ 900.000", day),
                    ("Kassel, DE", "70.000 EUR brutto.", day),
                    # Both: the first figure says which.
                    ("Kassel, DE", "Gehalt: 60.000 € (about $65,000).", day),
                    ("Kassel, DE", "Salary $120,000, or €110,000 if based in Europe.", month)):
                with self.subTest(place=place, text=text):
                    self.assertEqual(deadline.in_posting(f"{text} {closing}", place=place)[0], want)
            # Dollars another US place could be paid in say nothing of the other, where euros still say Germany.
            self.assertEqual(deadline.written_out("Austin, TX | Kassel, DE", "$150,000 in Austin, €90.000 in Kassel.",
                                                  states=True), "Austin, TX | Kassel, Germany")
            self.assertEqual(deadline.written_out("Remote - IL", "Salary $150,000. NIS2 and SOC 2 experience.", states=True),
                             "Remote - Illinois")

    def test_a_us_place_the_census_list_doesnt_name_stays_month_first(self):
        # #390: the list has incorporated places, not neighbourhoods or business districts, so "Chicago Loop, IL" isn't
        # on it, but Chicago is.
        for place in ("Chicago Loop, IL", "West Loop Chicago, IL", "Downtown Chicago, IL", "Chicago, IL",
                      "Indianapolis Northside, IN", "Wilmington Riverfront, DE"):
            with self.subTest(place):
                self.assertTrue(deadline.nearby.have("place"))
                self.assertFalse(deadline.day_first("Apply by 02/04/2027", place))
        # A town abroad that only shares a word with nothing on the list is still abroad.
        self.assertTrue(deadline.day_first("Apply by 02/04/2027", "Ramat Gan, IL"))

    def test_the_date_the_job_was_posted_or_starts_is_not_the_deadline(self):
        for text in ("Applications accepted until the position is filled. Posted: 2026-10-01",
                     "Apply by sending your resume. Start date: January 4, 2027",
                     "Apply by May 2026. Review begins June 1, 2026",
                     "Applications will be accepted until filled, posted October 1, 2026"):
            self.assertIsNone(deadline.from_posting(text), text)


class NotesBeforeApplying(unittest.TestCase):
    NOTES = """# Acme: Role

- **Location:** Springfield, or remote in IL. Confirm before applying from Wisconsin, since relocation is out.
- **Deadline:** applications accepted at least until November 8, 2026, two days from the save date.
- **Check before applying:** **The remote option may need Illinois residency.**
- **Referral:** none known. See "Before you apply".

## Before you apply

Some framing first.

1. **The core requirement is unmet.** Nothing on record covers lidar.
2. Location is a stretch. More words here.

## How the posting maps

| Want | Have |
|---|---|
| A thing to do before applying | Nothing |
"""

    def test_deadline_and_the_things_that_could_rule_it_out(self):
        when, blockers = deadline.from_notes(self.NOTES)
        self.assertEqual(when, "2026-11-08")
        # The referral line only points at the section, and the table is evidence, so neither is listed.
        self.assertEqual(blockers, [
            "Location: Confirm before applying from Wisconsin, since relocation is out.",
            "The remote option may need Illinois residency.",
            "The core requirement is unmet. Nothing on record covers lidar.",
            "Location is a stretch. More words here.",
        ])

    def test_each_has_a_short_label_for_lists(self):
        labels = deadline.for_job("", None, date.today())["blocker_labels"]
        self.assertEqual(labels, {})
        _, _, found = deadline._read(self.NOTES + "- **Check before applying:** **Oregon residency.** Remote is for Washington only.\n")
        self.assertEqual([label for label, _whole in found], [
            "Location", "The remote option may need Illinois…", "The core requirement is unmet", "Location is a stretch",
            "Oregon residency",
        ])
        self.assertEqual(found[-1][1], "Oregon residency. Remote is for Washington only.")

    def test_older_notes_fall_back_to_their_first_clause(self):
        for text, label in (
            ("The posting requires U.S. citizenship or a green card, and the record doesn't say.", "U.S. citizenship or a green card"),
            ("The role is hybrid from Springfield, Shelbyville or Capital City, so confirm the commute.", "Hybrid from Springfield"),
            ("it requires a robotics simulator such as Gazebo (correct me if you have used one).", "A robotics simulator such as Gazebo"),
            ("You have four Acme drafts in progress, and one team will see them all.", "You have four Acme drafts in…"),
        ):
            with self.subTest(text):
                self.assertEqual(deadline.short(text), label)

    def test_the_to_do_list_names_the_label_and_the_panel_the_reason(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            (Path(tmp) / "notes.md").write_text("- **Check before applying:** **Oregon residency.** Remote is for Washington only.\n",
                                                encoding="utf-8")
            found = deadline.for_job("", Path(tmp), date.today())
        self.assertEqual(found["blockers"], ["Oregon residency. Remote is for Washington only."])
        self.assertEqual(found["blocker_labels"], {"Oregon residency. Remote is for Washington only.": "Oregon residency"})

    def test_notes_without_any_say_nothing(self):
        self.assertEqual(deadline.from_notes("# Acme\n\n- **Posting:** https://example.com\n"), (None, []))


class Sluice(Base):
    def folder(self, name, checked=None):
        folder = store.ROOT / "applications" / name
        folder.mkdir(parents=True, exist_ok=True)
        # Opening with your name, as a draft that can pass does: one that doesn't can't be checked again (#409).
        (folder / "resume.md").write_text(f"# {CFG['candidate']['name']}\n", encoding="utf-8")
        self.addCleanup(lambda: [p.unlink() for p in folder.iterdir()] and folder.rmdir())
        return f"applications/{name}", json.dumps({"ok": True, "checked": checked or {}})

    def test_the_deadline_in_the_notes_wins_over_the_postings(self):
        folder, _ = self.folder("2026-11-acme-noted")
        (store.ROOT / folder / "notes.md").write_text("- **Deadline:** December 1, 2026, checked on the careers page.\n", encoding="utf-8")
        self.add(source_id="a", title="Noted", app_folder=folder, description="Apply by November 16, 2026.")
        self.add(source_id="b", title="Not noted", description="Apply by November 16, 2026.")
        found = {j["title"]: j["deadline"] for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(found, {"Noted": "2026-12-01", "Not noted": "2026-11-16"})

    def test_the_draft_closing_tomorrow_comes_first_and_says_so(self):
        tomorrow = date.today() + timedelta(days=1)
        self.add(source_id="a", title="Calm", status="ready", score=90)
        self.add(source_id="b", title="Urgent", status="ready", score=50,
                 description=f"Applications accepted until {spelled(tomorrow)}.")
        sends = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send"]
        self.assertEqual([o["text"] for o in sends], ["Acme: Urgent", "Acme: Calm"])
        self.assertIn("Apply by tomorrow", sends[0]["detail"])

    def test_a_floor_to_come_isnt_called_a_deadline(self):
        # #426: a date that is only a floor said "Apply by", as though the posting closed then.
        soon = date.today() + timedelta(days=2)
        self.add(source_id="a", title="Floor", status="ready", description=f"Applications accepted at least until {spelled(soon)}.")
        self.add(source_id="b", title="Priority", description=f"Applications received by {spelled(soon)} will be given full consideration.")
        orders = {o["text"]: o for o in server.build_state(self.conn, CFG)["orders"]}
        for title in ("Acme: Floor", "Acme: Priority"):
            with self.subTest(title):
                self.assertNotIn("Apply by", orders[title]["detail"])
                self.assertIn(f"at least until {deadline.label(soon.isoformat())}, in 2 days", orders[title]["detail"])
                self.assertIn("not a closing date", orders[title]["detail"])

    def test_the_to_do_list_says_what_to_check_first_by_its_label(self):
        folder, result = self.folder("2026-11-acme-labelled")
        (store.ROOT / folder / "notes.md").write_text(
            "- **Check before applying:** **Oregon residency.** The remote option is for Washington residents only.\n", encoding="utf-8")
        self.add(source_id="a", title="Labelled", status="ready", app_folder=folder, check_result=result)
        state = server.build_state(self.conn, CFG)
        send = next(o for o in state["orders"] if o["text"] == "Acme: Labelled")
        self.assertIn("Check first: Oregon residency.", send["detail"])
        self.assertNotIn("Washington", send["detail"])
        job = next(j for j in state["jobs"] if j["title"] == "Labelled")
        self.assertEqual(job["blocker_labels"][job["blockers"][0]], "Oregon residency")

    def test_a_draft_changed_after_its_pass_asks_to_be_checked_not_sent(self):
        folder, result = self.folder("2026-11-acme-changed", {"resume.md": "not the hash of what's there now"})
        self.add(source_id="a", title="Changed", status="ready", app_folder=folder, check_result=result)
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertEqual([(o["kind"], o.get("action")) for o in orders], [("Check again", "recheck")])

    def test_a_changed_draft_that_keeps_an_old_name_isnt_offered_check_again(self):
        # Check again can't pass it, and a failed check uses a try, so To do says what will (#383, #409).
        folder, result = self.folder("2026-11-acme-renamed", {"resume.md": "not the hash of what's there now"})
        (store.ROOT / folder / "cover-letter.md").write_text(f"# {CFG['candidate']['name']}\n\nHello.\n\nMany thanks,\n\nDana Lee\n",
                                                            encoding="utf-8")
        self.add(source_id="a", title="Renamed", status="ready", app_folder=folder, check_result=result)
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertEqual([(o["kind"], o.get("action")) for o in orders], [("Check again", None)])
        self.assertIn("name from before you changed it", orders[0]["detail"])

    def test_a_prospect_closing_soon_is_on_the_list_even_when_not_new(self):
        soon = date.today() + timedelta(days=2)
        old = (date.today() - timedelta(days=40)).isoformat()
        self.add(source_id="a", title="Old but closing", posted_at=old, description=f"Expected to close on {spelled(soon)}.")
        orders = server.build_state(self.conn, CFG)["orders"]
        # Not a New listing. It's also counted under Judge, with the rest waiting for a run (#527).
        self.assertEqual([o["kind"] for o in orders if o["kind"] != "Judge"], ["Closing soon"])

    def test_a_second_listing_of_a_job_you_sent_is_pointed_out(self):
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.add(source_id="sent", company="Initech Corporation", title="Seniors AI Software Development Engineer",
                 status="applied", applied_at=yesterday + "T17:00:00+00:00")
        self.add(source_id="again", company="Initech", title="Senior AI Software Development Engineer", posted_at=yesterday)
        state = server.build_state(self.conn, CFG)
        again = next(j for j in state["jobs"] if j["source_id"] == "again")
        self.assertEqual((again["applied_here"], again["same_title_applied"]["title"]), (1, "Seniors AI Software Development Engineer"))
        listing = next(o for o in state["orders"] if o["kind"] == "New listing")
        self.assertIn("You applied for Seniors AI Software Development Engineer here", listing["detail"])
        self.assertIsNone(next(j for j in state["jobs"] if j["source_id"] == "sent")["same_title_applied"])

    def test_a_different_title_at_the_same_company_is_only_counted(self):
        self.add(source_id="sent", title="Firmware Lead", status="applied", applied_at=store.now())
        self.add(source_id="other", title="Product Manager, Cloud")
        other = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["source_id"] == "other")
        self.assertEqual((other["applied_here"], other["same_title_applied"]), (1, None))

    def test_the_field_report_says_how_much_has_moved_since(self):
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES ('2000-01-01T00:00:00+00:00', 'Send Acme first.')")
        job = self.add()
        self.assertEqual(server.build_state(self.conn, CFG)["briefing"]["since"], {})
        store.set_status(self.conn, job, "applied")
        self.assertEqual(server.build_state(self.conn, CFG)["briefing"]["since"], {"applied": 1})


class Triage(Base):
    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)

    def test_opening_a_prospect_marks_it_seen_once_and_keeps_the_timeline_clean(self):
        job = self.add()
        self.assertFalse(server.build_state(self.conn, CFG)["jobs"][0]["seen"])
        self.act(job, action="seen")
        self.act(job, action="seen")
        self.assertTrue(server.build_state(self.conn, CFG)["jobs"][0]["seen"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'seen'").fetchone()[0], 1)
        self.assertNotIn("seen", [e["kind"] for e in server.job_detail(self.conn, job, CFG)["events"]])

    def test_undoing_a_pass_puts_the_job_back_where_it_was(self):
        prospect = self.add(source_id="a")
        self.act(prospect, action="status", status="passed")
        self.assertTrue(server.job_detail(self.conn, prospect, CFG)["can_unpass"])
        self.act(prospect, action="unpass")
        self.assertEqual(store.get_job(self.conn, prospect)["status"], "new")

        queued = self.add(source_id="b")
        self.act(queued, action="tailor_next")
        self.act(queued, action="status", status="passed")
        self.act(queued, action="unpass")
        self.assertEqual(store.get_job(self.conn, queued)["status"], "shortlisted")

    def test_only_a_pass_can_be_undone_this_way(self):
        sent = self.add()
        self.act(sent, action="status", status="applied")
        self.act(sent, action="status", status="withdrawn")
        with self.assertRaises(ValueError):
            self.act(sent, action="unpass")
        withdrawn_then_passed = self.add(source_id="c")
        self.act(withdrawn_then_passed, action="status", status="applied")
        with self.assertRaisesRegex(ValueError, "was sent on .* so it can't be passed"):
            self.act(withdrawn_then_passed, action="status", status="passed")
        store.set_status(self.conn, withdrawn_then_passed, "passed")  # As one passed before that was refused.
        self.assertFalse(server.job_detail(self.conn, withdrawn_then_passed, CFG)["can_unpass"])



class ReplyNumbers(Base):
    def applied(self, source_id, *then):
        job = self.add(source_id=source_id)
        for status in ("applied", *then):
            store.set_status(self.conn, job, status)
        return job

    def test_a_rejection_is_counted_beside_replies_not_inside_them(self):
        self.applied("a", "rejected")
        self.applied("b", "responded")
        self.applied("c")
        state = server.build_state(self.conn, CFG)
        stats = state["stats"]
        self.assertEqual((stats["replied"], stats["rejected"], stats["reply_rate"], stats["heard"]), (1, 1, 33, 2))
        self.assertEqual({f["stage"]: f["count"] for f in state["funnel"]}["Replied"], 1)

    def test_a_rejection_after_an_interview_still_counts_as_a_reply(self):
        self.applied("a", "interviewing", "rejected")
        stats = server.build_state(self.conn, CFG)["stats"]
        self.assertEqual((stats["replied"], stats["rejected"]), (1, 0))



def days_ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")


class PostingGone(Base):
    """A sent application whose posting disappears is counted as ghosted once you've had a fair wait and done nothing."""

    def sent(self, source_id, down_days, applied_days=None, **kw):
        """A job applied to that many days ago, or a week before its posting came down."""
        job = self.add(source_id=source_id, **kw)
        store.set_status(self.conn, job, "applied")
        applied = days_ago(down_days + 7 if applied_days is None else applied_days)
        self.conn.execute("UPDATE jobs SET posting_closed_at = ?, applied_at = ?, applied_day = ?, status_changed_at = ? WHERE id = ?",
                          (days_ago(down_days), applied, store.local_day(applied).isoformat(), applied, job))
        self.conn.execute("UPDATE events SET ts = ? WHERE job_id = ?", (applied, job))
        return job

    def told(self, job):
        """What To do says of a job under Posting down."""
        return next(o["detail"] for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Posting down" and o["job_id"] == job)

    def round(self, job, days, **kw):
        """An interview that many days ago, or ahead if it's under 0, added as the panel adds one."""
        on = date.today() - timedelta(days=days)
        return interviews.add_round(self.conn, job, {"at": on.isoformat(), "kind": "phone_screen", "with_whom": "", "notes": "", **kw})

    def status(self, job):
        return store.get_job(self.conn, job)["status"]

    def test_down_past_the_grace_period_with_nothing_heard_is_ghosted(self):
        gone = self.sent("gone", 20)
        recent = self.sent("recent", 3)
        self.assertEqual(discover.settle_gone(self.conn, CFG), [gone])
        self.assertEqual((self.status(gone), self.status(recent)), ("ghosted", "applied"))
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'ghosted'", (gone,)).fetchone()[0]
        self.assertTrue(detail.startswith(discover.AUTO_GHOSTED), detail)

    def test_anything_you_did_since_keeps_it_waiting(self):
        planned = self.sent("planned", 20)
        self.conn.execute("UPDATE jobs SET next_action = 'Phone screen' WHERE id = ?", (planned,))
        replied = self.sent("replied", 20)
        store.set_status(self.conn, replied, "responded")
        flagged = self.sent("flagged", 20)
        store.log_event(self.conn, flagged, store.REPLY_DETECTED, "From a recruiter")
        self.assertEqual(discover.settle_gone(self.conn, CFG), [])

    def test_the_days_count_from_the_last_thing_that_happened(self):
        # #746: an application sent today to a posting that came down weeks ago was ghosted by the next board check.
        def applied(days):
            return lambda: self.sent(f"applied-{days}", 20, applied_days=days)

        def held(days):
            def job():
                job = self.sent(f"round-{days}", 20)
                interviews.update_round(self.conn, job, self.round(job, days), {"notes": "Asked about motor control."})
                return job
            return job

        def wrote(days):
            def job():
                job = self.sent(f"note-{days}", 20)
                store.log_outreach(self.conn, job, on=(date.today() - timedelta(days=days)).isoformat(), to="Dana Reyes")
                return job
            return job

        def reopened(days):
            def job():
                job = self.sent(f"reopened-{days}", 20)
                store.set_status(self.conn, job, "applied", "Reopened")
                self.conn.execute("UPDATE jobs SET status_changed_at = ? WHERE id = ?", (days_ago(days), job))
                return job
            return job

        def down_after(days):
            return lambda: self.sent(f"down-{days}", days, applied_days=40)

        for name, make, days, counted in (
            ("applied today", applied(0), 0, "when you applied"), ("applied 13 days ago", applied(13), 13, "when you applied"),
            ("an interview yesterday, written up", held(1), 1, "your last interview"), ("a note yesterday", wrote(1), 1, "your last note"),
            ("reopened yesterday", reopened(1), 1, "your last update"), ("the posting is the latest", down_after(4), 4, ""),
            ("applied 14 days ago", applied(14), 14, "when you applied"), ("an interview 14 days ago", held(14), 14, "your last interview"),
            ("a note 15 days ago", wrote(15), 15, "your last note"), ("the posting, 14 days", down_after(14), 14, "")):
            with self.subTest(name):
                job = make()
                left = 14 - days
                when = "on the next board check" if left <= 0 else "tomorrow" if left == 1 else f"in {left} days"
                self.assertIn(f"It counts as ghosted {when}" + (f", counted from {counted}," if counted else "") + " unless", self.told(job))
                self.assertEqual(discover.settle_gone(self.conn, CFG), [job] if days >= 14 else [])
                if days >= 14:
                    detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'ghosted'", (job,)).fetchone()[0]
                    self.assertTrue(store.ghosted_by_board_check(self.conn, job))
                    self.assertIn("nothing came back in 14 days" + (f", counted from {counted} on " if counted else ". "), detail)
                self.conn.execute("UPDATE jobs SET status = 'withdrawn' WHERE id = ?", (job,))

    def test_the_day_you_applied_is_the_one_where_you_sent_it(self):
        # Sent in another time zone, where the day was the one before the stamp's here.
        job = self.sent("trip", 20, applied_days=13)
        self.conn.execute("UPDATE jobs SET status_changed_at = applied_at, applied_day = ? WHERE id = ?",
                          ((day := date.today() - timedelta(days=14)).isoformat(), job))
        self.assertIn("on the next board check, counted from when you applied,", self.told(job))
        self.assertEqual(discover.settle_gone(self.conn, CFG), [job])
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'ghosted'", (job,)).fetchone()[0]
        self.assertIn(f"counted from when you applied on {day:%b} {day.day}", detail)

    def test_the_day_to_do_names_is_the_day_it_happens(self):
        # The board check looks on each day from today to the one named, and marks it on that day and none before.
        job = self.sent("later", 20, applied_days=9)
        self.assertIn("in 5 days", self.told(job))
        noon = datetime.combine(date.today(), datetime.min.time()) + timedelta(hours=12)
        for ahead in range(5):
            self.assertEqual(discover.settle_gone(self.conn, CFG, clock=noon + timedelta(days=ahead)), [], ahead)
        self.assertEqual(discover.settle_gone(self.conn, CFG, clock=noon + timedelta(days=5)), [job])

    def test_a_round_still_to_come_keeps_it_waiting(self):
        job = self.sent("round", 40)
        self.round(job, -3)
        # A step of its own would hold it too, so this is one whose step went back to the follow-up reminder.
        self.conn.execute("UPDATE jobs SET next_action = 'Follow up', next_action_date = ? WHERE id = ?", (date.today().isoformat(), job))
        self.assertEqual(discover.settle_gone(self.conn, CFG), [])
        self.assertNotIn("counts as ghosted", self.told(job))

    def test_zero_days_turns_it_off(self):
        self.sent("gone", 90)
        off = {**CFG, "run": {**CFG["run"], "ghost_after_down_days": 0}}
        self.assertEqual(discover.settle_gone(self.conn, off), [])

    def test_the_to_do_list_says_when_it_will_count_as_ghosted(self):
        self.sent("gone", 4)
        order = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Posting down")
        self.assertIn("counts as ghosted in 10 days", order["detail"])

    def test_a_posting_back_up_undoes_only_the_sweeps_own_call(self):
        swept = self.sent("swept", 20)
        mine = self.sent("mine", 20)
        discover.settle_gone(self.conn, CFG)
        store.set_status(self.conn, mine, "applied")
        store.set_status(self.conn, mine, "ghosted", "I gave up on this one")
        for job in (swept, mine):
            discover._reopen_if_closed(self.conn, store.get_job(self.conn, job), store.now())
        self.assertEqual((self.status(swept), self.status(mine)), ("applied", "ghosted"))


class WhereTheyStand(Base):
    def test_each_job_counts_once_at_its_stage_now(self):
        sent = self.add(source_id="sent", status="ready")
        self.add(source_id="waiting", status="ready")
        self.add(source_id="prospect")
        store.set_status(self.conn, sent, "applied")
        passed = self.add(source_id="passed")
        store.set_status(self.conn, passed, "passed")
        state = server.build_state(self.conn, CFG)
        stages = {f["stage"]: f["count"] for f in state["funnel"]}
        self.assertEqual((stages["Prospects"], stages["Ready to send"], stages["Waiting to hear"]), (1, 1, 1))
        self.assertEqual(state["closed"], [{"label": "passed", "count": 1}])


if __name__ == "__main__":
    unittest.main()
