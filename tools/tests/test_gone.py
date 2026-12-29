"""A posting that says it's no longer open to you (pyrite.gone): filled, closed, on hold, or only for those who work there. There's no end
to the ways to say it, so one missed belongs in a table here, with its look-alike."""
import unittest

from support import assert_linear

from pyrite import closehint, gone

CLOSED = (
    "This vacancy has now been filled, thank you for your interest.",
    "We are no longer seeking candidates for this role.",
    "The position has been put on hold.",
    "This role is currently on pause.",
    "Recruitment for this post has finished.",
    "We have now appointed to this role.",
    "Interviews are complete and a hire has been made.",
    "Please note that this opportunity is no longer open.",
    "HIRING IS PAUSED",
    "The posting period for this job is over.",
    "No more applications, please.",
    "We have enough applicants, thank you.",
    "An offer has been accepted.",
    "Another candidate has been chosen.",
    "This requisition was posted in error.",
    "Someone's been hired.",
    "JOB CLOSED",
    "We've received all the applications we can handle and have closed the posting.",
    "The city is not hiring for this position at this time.",
    "The program was defunded and the job is cancelled.",
    "We have suspended hiring until further notice.",
    "This position was filled last week.",
    "Unfortunately the job has been withdrawn by the client.",
    "The role has gone to an internal candidate.",
    "Filled!",
    "Sorry, no longer available.",
    "This opening is now closed to new applicants.",
    "The team has finished hiring for this role.",
    "All shifts are filled.",
    "At this time we are not accepting applications.",
    "** HIRED - thank you to everyone who came to the job fair **",
    "STATUS CHANGE 01/12: OPEN -> FILLED",
    "WITHDRAWN ON 01/13/2027",
    "UPDATE 1/12: All positions have been filled.",
    "All positions have been filled as of January 12, 2027 at 5 p.m.",
    "Req 26-1187 cancelled.",
    "EDIT 1/9: got one, thx!!",
    "We've got our Pump Tester! We'll post here again when summer comes round.",
    "Because of a hiring freeze, this requisition is not moving forward at present.",
    "Search status: finalist has accepted.",
    "Applications for Pump Tester closed Friday at 5.",
    "Applications are now shut.",
    "All six have been given out for 2027.",
    "This job no longer exists.",
    "This req is dead as of the reorg, please ignore until HR takes it down.",
    "We hired two folks from the first round so please hold your applications for next time.",
    "Thank you for your interest, but our 2027 crew is complete.",
    "We're all set for staff now.",
    "We won't be going ahead with this hire in 2027.",
    "Contoso invited applications for Pump Tester in the fall.",
    "Dr. Ortiz begins in the post on February 1.",
    "Ms. Alvarez will be joining us in this role in January.",
    "[This job has expired and is shown for information only]",
    "We are happy to say that we have found someone for this job!",
    "The Board appointed a new Pump Tester at its January 6 meeting.",
    "We have chosen not to fill this position this year.",
    "Thanks to everyone who applied.",
)
STAFF = (
    "Open to current city employees only.",
    "Applicants must be current employees of Contoso.",
    "You must already work for the county to apply.",
    "This is a transfer opportunity for existing staff.",
    "External candidates will not be considered.",
    "For internal candidates only.",
    "Union members only.",
    "This vacancy is restricted to members of the bargaining unit.",
    "Only Teamsters Local 5 members can bid.",
    "Outside applicants need not apply.",
    "Posting open to Contoso associates only.",
    "To be eligible you must be a permanent employee of the State.",
    "Applications are accepted from current employees only.",
    "This posting is for employees on the recall list.",
    "INTERNAL TRANSFER ONLY",
    "We can only consider people who work here now.",
    "Open to members of AFSCME Local 88 for the first ten days.",
    "Applications from the public can't be taken.",
    "This posting is open to current Tidemark employees only.",
    "current Contoso employees only",
    "Bid sheet 27-03. Open to members of Local 412 on the seniority list through January 22.",
    "Posting type: Interagency (current permanent state employees)",
    "This opportunity is reserved for Contoso team members whose positions were affected by the move.",
    "Under the contract, this posting is open for five days to CSEA unit members.",
    "Consideration for this vacancy is confined to Port employees holding regular status.",
    "Civil service list 26-118 holders only.",
    "Recruitment scope: University staff in the clerical unit.",
    "This is not an entry position and is not open to other agencies.",
    "Internal posting: open to current State University staff through January 22.",
    "Only members of County Fire Rescue who have completed probation may apply.",
    "Promotional process for Captains with three years in grade.",
)
# What an open posting says in the same words: a duty, one opening of several, a rule for some, hiring that goes on.
OPEN = (
    "You must be a current member of the bar to apply.",
    "Applicants must be current CPR card holders.",
    "Only applicants with a license will be considered.",
    "Only those selected for an interview will be contacted.",
    "Only candidates who meet the requirements will be contacted.",
    "Only shortlisted candidates will be notified.",
    "This position is not open to remote applicants.",
    "Applicants from outside the US can't be considered.",
    "Current employees should apply through the internal portal.",
    "This position is not eligible for sponsorship.",
    "We accept only online applications.",
    "Internal and external candidates may apply.",
    "This is a union position.",
    "Members of the team work only days.",
    "Your search is over! Join Contoso.",
    "Your job hunt is over.",
    "Once your application is complete, we'll call.",
    "This job is taken seriously here.",
    "This role is over 50% travel.",
    "The job is finished when the floor is clean.",
    "This position is complete with benefits.",
    "This position is not available in Colorado.",
    "This position is not available for remote work.",
    "This position is currently available.",
    "Is this position filled?",
    "We do not accept applications from staffing firms.",
    "Not accepting calls about this job.",
    "We don't take walk-in applications.",
    "We've hired 40 people this year and need 10 more.",
    "We found our name on an old map.",
    "We hired a new chef in May, and she's building her team.",
    "One of our two openings has been filled.",
    "Applications are accepted until the position is filled.",
    "This role has been open since fall.",
    "You'll make sure positions are filled and postings are closed.",
    "Track which requisitions are closed, on hold or filled.",
    "Report on roles filled and cancelled each month.",
    "All positions are filled on a first-come basis.",
    "Positions fill fast.",
    "These seats go quickly.",
    "Close out tickets once the job is complete.",
    "Our staff only work weekdays.",
    "Employees only pay $20 a month for health cover.",
    "The pool is open to members only, and you'll check cards.",
    "Rooms for staff only are marked in red.",
    "You'll post jobs on our internal site.",
    "We promote from within, and most managers started here.",
    "Must be eligible to join Local 12 after 30 days.",
    "Union membership is required after 60 days.",
    "Local candidates only, please.",
    "Serious applicants only.",
    "U.S. citizens only.",
    "W-2 only, no C2C.",
    "We consider all qualified applicants, inside and outside the company.",
    "Applications close when we have enough.",
    "The restaurant is closed on Mondays.",
    "We're not looking for a rock star.",
    "We're not hiring robots, we're hiring people.",
    "The hiring process is over in a week.",
    "This position has been newly created.",
    "This position was vacated when our cook retired.",
    "The last person in this role was promoted.",
    "The previous search was cancelled, and this is a new one.",
    "We've paused outside sales, so this role is all inside sales.",
    "Work is complete by 3 each day.",
    "Students only need a permit.",
    "Only employees with a badge may enter the lab.",
    "Internal customers include finance and HR.",
    "Transfer students and staff between campuses.",
    "Applicants not selected will be told by email.",
    "An offer has been a long time coming for some, and we move fast.",
    "Eligible employees get health insurance on day one.",
    "This is a full-time position for permanent residents only.",
    "Limited to 20 hours a week.",
    "Travel is limited to company sites.",
    "Review goes on till we've hired two people.",
    "We've hired 200 people since January 5, 2026.",
    "The long-term position has been filled, all other needs stay open.",
    "We're a full crew of nice people with one gap at 4 a.m.",
    "The spring crew is hired; this is for the stand only.",
    "Keep an eye on the climber.",
    "Call the vet before it's too late.",
    "We're sorry, but we can't offer part time yet.",
    "Sorry, we can't sponsor visas.",
    "Please ignore offers that do.",
    "This job is exempt from the hiring freeze.",
    "Close dead requisitions and take down old ads.",
    "We had to shut the old studio.",
    "Our last page left for college.",
    "Assignments are given out at 6 a.m.",
    "Internal applicants have the same closing date as everyone else, January 29.",
    "Posted to staff January 4 to 8 and now open to all.",
    "Internal applicants: please apply by January 5.",
    "Clerical unit staff may ask for a transfer, and everyone else applies online.",
    "Current employees should tell their supervisor before they apply.",
    "After probation you join Local 412.",
    "Open to applicants from any state.",
    "We are hiring for several positions, and some have already been filled.",
    "Handle claims from first call to payment, and close files once they're complete.",
    "See our careers page and LinkedIn only for jobs, as our employees never write first.",
)
AD = """Pump Tester
{}
You will test pumps, log flow and write up what fails for the shift lead. It's a steady crew and the work is on the floor.
We run three lines and have since 1974. You report to Dana, who has done every job here.
{}
We pay well. Send a resume with two references and the days you can work.
Health, dental and a pension from the first of the month."""


def how(line, first=True):
    said = gone.said_gone(AD.format(line, "Bring boots.") if first else AD.format("Bring boots.", f"It's a fair place to work. {line} The shop is warm in winter."),
                          "Pump Tester")
    return said and said.how


class SaysItsGone(unittest.TestCase):
    def test_near_the_top_it_is_read_in_any_words(self):
        for lines, kind in ((CLOSED, gone.OVER), (STAFF, gone.STAFF)):
            for line in lines:
                with self.subTest(line):
                    self.assertEqual(how(line), kind)

    def test_an_open_posting_says_no_such_thing_wherever_the_line_stands(self):
        for line in OPEN:
            for first in (True, False):
                with self.subTest(line, first=first):
                    self.assertIsNone(how(line, first))

    def test_a_plain_one_is_read_in_the_middle_of_a_paragraph_too(self):
        for line in ("This position has been filled.", "All positions have been filled as of January 12, 2027.", "We are no longer taking applications for this job.",
                     "This job has been put on hold due to budget cuts."):
            with self.subTest(line):
                self.assertEqual(how(line, first=False), gone.OVER)
        for line in ("Only current Contoso employees may apply.", "External applications will not be reviewed.", "Applicants must be current employees of Contoso."):
            with self.subTest(line):
                self.assertEqual(how(line, first=False), gone.STAFF)

    def test_a_goodbye_counts_only_where_a_notice_stands(self):
        self.assertEqual((how("We're all set for staff now."), how("We're all set for staff now.", first=False)), (gone.OVER, None))

    def test_the_title_says_it_too(self):
        for title, kind in (("Line Cook [filled]", gone.OVER), ("Req 2026-8841 (CANCELLED)", gone.OVER), ("CLOSED - Line Cook", gone.OVER), ("Line Cook (internal applicants only)", gone.STAFF),
                            ("Closed Captioning Editor", None), ("Internal Auditor", None), ("Staff Accountant", None), ("Closing Shift Lead", None)):
            with self.subTest(title):
                said = gone.said_gone("Cook on the line.", title)
                self.assertEqual(said and said.how, kind)

    def test_closed_wins_over_staff_only_and_its_own_sentence_is_given(self):
        text = AD.format("This posting is for current employees only.", "Update: this position has been filled.")
        self.assertEqual(gone.said_gone(text), gone.Said(gone.OVER, "Update: this position has been filled."))

    def test_the_hint_has_its_own_words_for_each(self):
        said = {line: closehint.for_job({"description": AD.format(line, ""), "title": "Pump Tester"}, {}, closehint.date(2027, 1, 20)) for line in (STAFF[0], CLOSED[0])}
        self.assertEqual(said[STAFF[0]]["text"], "May be for staff only: check who can apply. “Open to current city employees only.”")
        self.assertEqual(said[CLOSED[0]]["short"], "May be closed")

    def test_odd_text_says_nothing(self):
        for text in ("", " \n ", "***", "\ud800", "[]", "filled" * 200, "1/12", "12/12/2027 12/12/2027"):
            with self.subTest(text[:20]):
                self.assertIsNone(gone.said_gone(text, text[:20]))

    def test_a_long_text_is_read_quickly(self):
        for line in ("this position has been ", "we have ", "the staff members of ", "1/12 ", "not ", "- ", "Filled? ", "thank you to all who ", "open to a b c "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: gone.said_gone(line * count), 400)


if __name__ == "__main__":
    unittest.main()
