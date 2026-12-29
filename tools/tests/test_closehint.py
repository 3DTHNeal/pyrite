"""A posting that gives when it closes in words no closing date is read from (pyrite.closehint): what's shown of it, and what isn't.
The lines are written every which way on purpose. One missed belongs in a table here, with its look-alike."""
import unittest
from datetime import date

from support import CFG, Base, OnThePage, assert_linear, settled

from pyrite import closehint, deadline, discover, signals, store

TODAY = date(2027, 1, 20)
PASSED = (
    "Applications were due by January 5, 2027.",
    "Email your resume by January 5 to jobs@contoso.example.",
    "The new deadline is January 5, 2027 at noon.",
    "Application window: December 1, 2026 to January 5, 2027.",
    "Paper forms must be turned in by January 5.",
    "Final filing date: January 5, 2027",
    "Closing date\nJanuary 5, 2027",
    "This position was filled on January 5, 2027.",
    "UPDATE January 5, 2027: this job has been cancelled.",
    "We stopped taking applications on January 5.",
    "As of January 5, 2027, we are no longer hiring for this role.",
    "If you're interested, get in touch with a CV before 5 January 2027.",
    "Applications received after January 5, 2027 will not be considered.",
    "The last day to send us your materials is January 5.",
    "Hiring for this opening ended January 5, 2027.",
    "Resumes in by 1/5/27 please.",
    "Vacancy closed: 5 January 2027.",
    "Recruitment ends January 5.",
    "You have until January 5 to throw your hat in the ring and apply.",
    "Cutoff is January 5, 2027.",
    "Contoso must have your application by January 5.",
    "Interested parties should have replied by January 5, 2027.",
    "Closed January 5, 2027",
    "Position closed 1/5/2027 at 5 p.m.",
    "Priority filing ends January 5, 2027.",
    "Our search ended on January 5, 2027, when we hired someone.",
    "To be considered, get your packet to the clerk by 4 PM on January 5, 2027.",
    "This announcement expired January 5, 2027.",
    "Due date: 2027-01-05",
    "We'll take letters of interest up to January 5.",
    "Filled as of January 5, 2027. Thank you!",
    "We accepted applications from December 1, 2026 to January 5, 2027.",
    "The window to apply shut on January 5.",
    "Note: hiring for this role is paused since January 5, 2027.",
    "Applicants had until 5 January 2027.",
    "NO LONGER ACCEPTING APPLICATIONS (January 5, 2027)",
    "Get your application in the mail so it reaches us by January 5, 2027.",
    "Applicants: the filing period ended January 5, 2027.",
    "Open competitive exam. File by January 5, 2027.",
    "Position no longer available (closed 01/05/2027).",
    "This req was closed on Jan 5.",
    "Send resumes through January 5, 2027.",
    "Your letter must be postmarked by January 5, 2027.",
    "Accepting candidates until 5 Jan.",
    "We made a hire on January 5, 2027 and the job is no longer open.",
    "How to apply: drop off a paper form at the front desk before the end of the day on January 5, 2027.",
    "Consideration ends January 5, 2027.",
    "Posting removed January 5, 2027.",
    "Status: Closed as of 1/5/2027",
    "Opening filled 1/5/27, thanks to all who wrote in.",
    "This recruitment will remain open until January 5, 2027.",
    "Open: 12/14/2026 Close: 1/5/2027",
    "Period of posting: December 14, 2026 - January 5, 2027",
    "Applicants need to be in the system no later than Tuesday, January 5.",
    "Your packet is due January 5.",
    "We need your resume in hand by January 5, 2027.",
    "The committee will accept materials until January 5, 2027.",
    "Announcement closes: 11:59 pm 01/05/2027",
    "Job closed. Candidate selected on January 5, 2027.",
)
AHEAD = (
    "Email your resume by February 5 to jobs@contoso.example.",
    "Paper forms must be turned in by February 5.",
    "Final filing date: February 5, 2027",
    "The last day to send us your materials is February 5.",
    "February 5 is the last day for resumes.",
    "Cutoff is February 5, 2027.",
    "Send a CV to Dana before 5 February 2027.",
)
NO_DAY = (
    "Applications close this Friday.",
    "Apply by the end of the month.",
    "Closing date: mid-February.",
    "Applications are due in two weeks.",
)
# A day beside applying, closing or the job that's something else's.
QUIET = (
    "Posted January 5, 2027.",
    "Job posted on January 5, 2027 and updated January 8.",
    "Applications opened January 5, 2027.",
    "Review of applications begins January 5, 2027 and goes on until the job is filled.",
    "Interviews will be held January 5, 2027.",
    "We closed our Series B on January 5, 2026.",
    "Founded on March 3, 2009, Contoso builds pumps.",
    "Our offices are closed on January 1, 2027.",
    "Candidates must be available to start work on January 5, 2027.",
    "Applicants should be able to start by January 5, 2027.",
    "Meet us at the January 5 job fair and bring a resume.",
    "You will meet the April 15 tax filing deadline.",
    "Candidates must have graduated by January 5, 2027.",
    "Benefits enrollment closes January 5, 2027.",
    "The plant opened January 5, 2010 and has 300 jobs.",
    "Our application launched on January 5, 2025.",
    "Contoso filed for a patent on January 5, 2026.",
    "Applicants must be born before January 5, 2006.",
    "Contract runs until January 5, 2027.",
    "Training starts January 5, 2027, and we hire all year.",
    "This position reports to the plant manager.",
    "We've hired 200 people since January 5, 2026.",
    "Applications are taken from January 5, 2027.",
    "The season ended January 5, 2027.",
    "Referral bonus for applications made by January 5, 2027.",
    "Internal applicants: please apply by January 5, 2027.",
    "Pay ranges effective January 5, 2027 for this position.",
    "On January 5, 2026 we moved to a new building.",
    "You'll work to weekly deadlines and close the books by the 5th.",
    "Open until filled.",
    "Submit monthly reports by January 5.",
    "The role was created on January 5, 2027.",
    "Visit us January 5 or January 12 and apply in person.",
    "We expect to notify applicants by January 5, 2027.",
    "Deadline driven team, est. January 5, 2001.",
    "Apply on our site; we answer in 5 days.",
    "As of January 5, 2027 this position pays $22 an hour.",
    "Equal opportunity policy, revised January 5, 2021: all applicants are considered.",
    "Holiday schedule: closed December 25 and January 1.",
    "Date: January 5, 2027",
    "Schedule: Monday to Friday, starting January 5, 2027. Apply online.",
    "Our store on Main Street closed January 5, 2027 for repairs.",
    "You need a license issued after January 5, 2020.",
    "The team grew by 40 jobs between January 5, 2025 and now.",
    "Applicants with a certificate dated before January 5, 2024 must renew it.",
    "Hours are due for payroll each Friday.",
    "Candidates applying since January 5 have had to pass a new test.",
    "Candidates vaccinated by January 5, 2022 only.",
    "We were named a top employer on January 5, 2026; apply to join us.",
    "Employees hired before January 5, 2020 keep the old plan.",
    "Employees hired after January 5, 2020 pay less for it.",
    "In the January 5, 2026 storm, we kept every job.",
    "Salary is reviewed on January 5 each year.",
    "Published January 5, 2027. Apply now.",
    "Next paid training class: January 5 and January 19. Apply today to join it.",
    "Our new CEO, hired January 5, 2027, wants to grow the team.",
    "Apply through our site, new as of January 5, 2027.",
    "Season runs January 5 to March 30; apply now.",
    "Job ID 2027-01-05-A",
    "The position requires travel to Reno on January 5, 2027.",
    "We hired our 500th person on January 5, 2026.",
    "The role supports a plant that closed for upgrades on January 5, 2027.",
    "Candidates should know the filing rules that took effect January 5, 2026.",
    "Our building was closed January 5, 2027 for snow, but we're hiring.",
    "Applicants must have two years of experience as of January 5, 2027.",
    "The job was approved in our January 5, 2027 budget.",
    "Apply for the February 1 class; the January 5 class is full.",
    "Submit your timesheet by January 5.",
    "The bank you'd work in has served the town since January 5, 1910.",
    "Posting date: 01/05/2027",
    "Posted 01/05/2027 - Apply now",
    "Date posted January 5, 2027, closing when filled.",
    "First day of work would be January 5, 2027 or later.",
    "Paid holidays: January 1, July 4 and December 25.",
    "Pay periods end January 5 and January 20.",
    "Applications from our December 3 fair are still being read.",
    "We've been hiring since January 5.",
    "Interviews start February 5, 2027 and applicants will hear by February 20.",
    "Join our open house on February 5 and bring a resume.",
    "Candidates must be able to start by February 5, 2027.",
    "We expect to hire three people by June 5, 2027.",
    "Applications open February 5, 2027.",
    "Our customers get orders by February 5.",
    "Training begins February 5; apply today.",
    "Deadline: open until filled.",
    "We meet tight deadlines every Friday.",
    "Apply today and start Monday.",
    "Applications are reviewed every Monday.",
    "Books close at the end of the month.",
    "We answer applications in two weeks.",
    "The office will reopen January 5, 2027 and we'll answer resumes then.",
    "Contoso won a contract on January 5, 2027 and needs 20 welders to apply now.",
    "Anyone who applied before January 5, 2026 may apply again.",
    "Our apprentices finish on January 5, 2027.",
    "New minimum wage as of January 5, 2027: $17.",
    "We ran out of seats at our January 5 hiring day, so apply online.",
    "The lease on our old site ended January 5, 2027.",
    "Salary and closing costs were set January 5, 2027.",
    "This job was first listed on December 5, 2026.",
    "Close date for the sale was January 5, 2027.",
    "Driver must have a clean record since January 5, 2024.",
    "We are closing the gap in care since January 5, 2020.",
    "Position start date: January 5, 2027",
    "Shift bids close January 5 and July 5 each year for staff.",
    "Posting ID: 1/5/2027-22",
    "Candidate must have lived in Reno since January 5, 2026.",
)


def hint(text, today=TODAY, **job):
    job = {"description": f"You will test pumps.\n{text}\nWe pay well.", **job}
    return closehint.for_job(job, deadline.for_stored(job, None, today), today)


class ReadsNoClosingDate(unittest.TestCase):
    def test_a_day_gone_by_beside_applying_or_closing_is_shown_with_its_sentence(self):
        for text in PASSED:
            with self.subTest(text):
                found = hint(text)
                self.assertEqual((found or {}).get("how"), closehint.PASSED)
                self.assertTrue(found["text"].startswith("Has a date that's passed (Jan 5): check it's still open. “"), found["text"])
                self.assertIn(found["said"], " ".join(text.split()))

    def test_so_is_a_last_day_still_to_come_and_one_in_words(self):
        for texts, how in ((AHEAD, closehint.AHEAD), (NO_DAY, closehint.NO_DAY)):
            for text in texts:
                with self.subTest(text):
                    self.assertEqual((hint(text) or {}).get("how"), how)
        self.assertTrue(hint(AHEAD[0])["text"].startswith("May close Feb 5: check the posting. “"))

    def test_any_other_day_is_not(self):
        for text in QUIET:
            with self.subTest(text):
                self.assertIsNone(hint(text))

    def test_a_day_still_to_come_wins_and_an_old_one_has_its_year(self):
        self.assertEqual(hint(f"{PASSED[0]} {AHEAD[0]}")["short"], "May close Feb 5")
        self.assertEqual(hint("Email your resume by March 3, 2025.")["short"], "Has a date that's passed (Mar 3, 2025)")

    def test_nothing_is_said_where_there_is_a_date_or_the_board_took_it_back(self):
        for job in ({"closes_on": "2027-02-01"}, {"board_closes_on": "2027-02-01"}, {"board_closes_on": ""},
                    {"board_closes_on": "", "board_text": "We pay well."}):
            with self.subTest(job):
                self.assertIsNone(hint(PASSED[0], **job))
        self.assertEqual(hint("We pay well.", board_closes_on="", board_text=PASSED[0])["how"], closehint.PASSED)
        self.assertIsNone(hint("Apply by January 5, 2027."))

    def test_a_long_text_is_read_quickly(self):
        for line in ("Email your resume by January 5. ", "apply by January 5 and ", "January 5, ", "the last day to apply is ", "Applications close "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: closehint._read.__wrapped__(line * count, TODAY, "", closehint.nearby._stamp("place"), (), "", ""), 400)


class ItOnlyShows(Base):
    def test_it_leaves_nothing_out_and_passes_on_nothing(self):
        for text in PASSED:
            with self.subTest(text):
                self.assertEqual(discover.gate(f"We test pumps.\n{text}\nWe pay well.", TODAY, "Madison, WI"), "")
        number = self.add(description=f"{TEXT} {PASSED[0]}")
        job = dict(store.get_job(self.conn, number))
        found = signals.read(job, CFG, signals.context(self.conn, CFG, TODAY), None)
        self.assertEqual((found["deadline"], found["deadline_expired"], found["decide_soon"]), (None, False, False))
        said, = (line for line in signals.markings({**job, **found}) if line.startswith("- Deadline"))
        self.assertEqual(said, "- Deadline: none read. Has a date that's passed (Jan 5), in a sentence about applying or closing")


TEXT = "You will test pumps."


class OnThePageToo(OnThePage):
    def test_its_card_its_panel_and_to_do_say_so(self):
        long_ago = "Email your resume by March 3, 2025 to jobs@contoso.example."
        self.add(company="Contoso", title="Pump Tester", description=f"{TEXT} {long_ago}", status="new", location="Remote - US", location_kind="remote", score=60)
        self.conn.commit()

        def look(page, _dialogs):
            settled(page)
            pills = page.locator("#radar tbody .pill").all_inner_texts()
            page.evaluate("() => openJob(1)")
            page.wait_for_function("() => document.querySelector('#drawer .drawer-title').textContent.includes('Job 1')")
            return pills, page.inner_text("#drawer")

        pills, panel = self.on_page(look, "#radar")
        self.assertIn("Has a date that's passed (Mar 3, 2025)", pills)
        self.assertIn(f"Has a date that's passed (Mar 3, 2025): check it's still open. “{TEXT} {long_ago}”".replace(f"{TEXT} ", ""), panel)
