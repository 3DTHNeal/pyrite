"""What a posting asks of you before there's a job (pyrite.asks), and which marks hold a run back (quality.sure)."""
import unittest

from support import assert_linear

from pyrite import asks, pipeline, quality, server, store
from test_coming_back import SETTINGS, TEXT, Boards

ORDINARY = (
    "Deliver packages to customers' doors using your own vehicle.",
    "You'll pick up supplies from the warehouse and deliver them to the job site.",
    "We buy your uniform and your first pair of boots.",
    "Employees get a free gym membership and a $50 monthly phone allowance.",
    "Cash out the register at the end of each shift and make the bank deposit.",
    "Must pass a drug test and a background check before starting work.",
    "Must have a valid Social Security card and a state ID.",
    "You will be paid every Friday by direct deposit or paycard.",
    "We offer daily pay: get your money the same day through our app.",
    "Teachers must submit fingerprints; the $52 fee is paid by the district.",
    "Applicants must hold a CPR certification or get one within 30 days.",
    "Tuition assistance of up to $5,250 a year.",
    "Ability to lift 50 pounds and stand for 8 hours.",
    "Processes payments, prepares deposits and answers billing questions.",
    "Accept payments by cash, card, Venmo and Zelle.",
    "Bring a copy of your resume and your driver's license to the open interview.",
    "Open interviews Tuesday from 9 to 12. Bring ID.",
    "Provide your own transportation to the job site.",
    "You will need your own tools; we provide the big equipment.",
    "Lab fees and course materials are free for apprentices.",
    "Union initiation fee is $150, deducted from your first two checks.",
    "Pay your way through college: we cover tuition.",
    "Send your cover letter and resume to jobs@contoso.example.",
    "Text APPLY to 55512 to get started.",
    "Text us at 555-0100 to schedule your interview.",
    "Call or text Dana at 555-0100.",
    "We'll text you a link to finish your application.",
    "Create an account and enter your email and a password to apply.",
    "You may be asked for your date of birth for the background check.",
    "We will order a credit check for jobs that handle cash.",
    "Candidates must authorize a credit check, which uses their Social Security number.",
    "Sign-on bonus of $2,000: half is paid at 30 days, the rest at 90.",
    "Drivers earn $1,200 to $1,600 a week, with a $500 orientation payment.",
    "Orientation is paid, and we pay your travel to it.",
    "Purchase orders over $500 need your manager's approval.",
    "Buy supplies for the kitchen and keep receipts.",
    "Reserve rooms for guests and take a deposit for each booking.",
    "Hold a security clearance or be able to get one; we sponsor the cost.",
    "Certification exam fees are paid once you pass.",
    "Reports on gift card sales to the store manager.",
    "Social security administration experience is a plus.",
    "Help people apply for Social Security and Medicaid benefits.",
    "Complete an ID badge photo on your first day.",
    "Upload your resume and a copy of your nursing license.",
    "Upload a photo of yourself for the staff page once you start.",
    "Interviews are held on Zoom or by phone.",
    "Our team keeps in touch on Slack and WhatsApp.",
    "Drivers get routes by WhatsApp or text.",
    "Answer guest messages on WhatsApp and Facebook.",
    "You'll run our WhatsApp and Telegram channels.",
    "Signal processing experience with Python.",
    "The deposit you leave for your locker key is $5.",
    "Employees may buy company stock at a 15% discount.",
    "Meal plan: $3 a shift is taken from pay.",
    "Make change, count cash and transfer funds to the safe.",
    "Employees contribute to a flexible spending account and get a debit card for it.",
    "We're a bank: help customers open an account and order their debit card.",
    "Accounts payable: verify vendor bank details before each payment.",
    "Get reimbursed for the cost of your license renewal.",
    "Housing is provided for $75 a week.",
    "Camp counselors get room and board plus $400 a week.",
    "No fees, ever: we're paid by the employer.",
    "Agency note: we don't charge candidates a fee.",
    "Any fee is paid by the client company, not by you.",
    "Pay: $17.50/hr. Shift: nights. Deposit slips and safe counts.",
    "The company will send you a laptop before your start date.",
    "Return your equipment when you leave or its cost is taken from your last check.",
    "Must provide proof of auto insurance.",
    "Successful candidates provide two forms of ID for employment eligibility verification.",
    "To apply, email your resume and three references to the office manager.",
    "Vacancy open to those with the right to work; passport or ID will be checked at the interview.",
    "This is a crypto exchange: you'll look after wallets and bitcoin custody.",
    "Employees are paid in dollars; no crypto.",
    "Selling prepaid cards, money orders and wire transfers at the service desk.",
    "Fundraisers ask people to send money for clean water.",
    "Ask each caller for the last four digits of their Social Security number.",
    "You'll be trained to spot fraud, such as callers who ask for gift cards.",
    "Teller: open accounts, order debit cards and answer questions about routing numbers.",
    "We're a family bakery and pay $16 an hour plus free bread.",
    "Seasonal staff get a $100 bonus for finishing the season.",
    "Your place in the training class is confirmed by email.",
    "We hold your seat in the next class when you accept.",
    "Course costs of $1,500 are paid by us if you stay a year.",
    "If you leave within a year you repay the $1,500 training cost.",
    "Tools, a phone and a laptop are yours from day one.",
    "A $300 boot allowance each year.",
    "You need a phone with a data plan; we pay $40 a month toward it.",
    "Interview travel is refunded with receipts.",
    "A refundable $20 key deposit applies to dorm rooms for camp staff.",
    "Volunteers pay no registration fee.",
    "Take payments for class registration and hand out badges.",
    "Seat guests, take their deposits and hold their place in line.",
    "Register online, then pick an interview slot.",
    "Interview slots are $0, of course.",
    "Your account, your start date and your badge are set up by IT.",
    "We've raised $40 million to change how people start a business.",
    "Salary: $52,000, with training in your first month.",
    "Our training costs less than a coffee: it's free.",
    "A background check costs us $60, so please be honest first.",
    "Send us your resume and a photo of your work.",
    "Attach photos of three cakes you've made.",
    "Please include your phone number and the best time to call.",
    "Your Social Security benefits aren't affected by part-time work.",
    "Your bank holidays are paid.",
    "Your uniform, badge and training are free.",
    "The class costs $75 and we give it back on your first check.",
    "We cover your $75 class fee up front.",
    "Candidates pay for their own travel to the interview.",
    "Certified drivers get $2 more an hour.",
    "Ask our recruiter for the salary range before the interview.",
    "Contact our HR team by phone or email.",
    "Apply on our site or in person at the store.",
    "Message your recruiter on LinkedIn.",
    "Contact the office by text or email.",
    "Contact Dana Reed at 555 0100 or dana@contoso.example.",
    "Follow us @contosofoods on Instagram.",
    "Our drivers check in by Telegram each morning.",
    "You will contact leads on WhatsApp and book demos.",
    "Message parents on WhatsApp about pickup times.",
    "Hiring for our Telegram bot team.",
    "Applications for WhatsApp partners are reviewed weekly.",
    "Write content for our WhatsApp newsletter.",
    "Interviews are held in person at 12 Main Street.",
    "We're hiring on LinkedIn, Indeed and our own site.",
    "Cash handling and deposit experience needed.",
    "Security deposit and rent are due on the first for staff housing.",
    "The offer includes a $10,000 deposit into your retirement plan.",
    "Food handler card needed; it costs $10 online.",
    "A $12 fee applies to the state's food handler test.",
    "Get your guard card first; the state charges $55.",
    "Nurses pay their own license renewal.",
    "You'll provide your bank details in Workday.",
    "HR collects your Social Security number after you accept.",
    "Payroll will ask for a voided check in your first week.",
    "Bring a voided check to orientation.",
    "We'll need your ID and Social Security card to complete the I-9.",
    "We need two pieces of ID to run your police check.",
    "Upload your ID to our screening partner after your offer.",
    "Interviewers may ask to see a photo ID.",
    "DBS check paid by us; bring your passport.",
    "Passport needed: this job travels.",
    "Send a copy of your teaching license and transcripts.",
    "Benefits: PTO, 401(k) and gift cards at the holidays.",
    "Order office supplies and keep your work area tidy.",
    "Interviews by phone or Skype.",
    "We use Google Chat.",
    "Checks are mailed every other Friday.",
    "$500 to purchase equipment for your home office.",
    "We are a leading crypto startup.",
    "Certification fee reimbursed after 90 days.",
)
ASKING = (
    "Before we book your interview, we ask each person for a $30 screening payment.",
    "Put $75 down for your kit and we'll post it the same day.",
    "The company laptop ships after your $99 insurance payment clears.",
    "Your ID, both sides, and your bank card should be texted to the hiring desk.",
    "We hire on Telegram only: message Mark there.",
    "You'll be given a check for office supplies; cash it, keep $300 and send the rest on.",
    "Please have your bank app open during the call so we can set up your pay.",
    "Your employment file needs a photo of your debit card.",
    "For the credit report, pay $1 at this link and send us the PDF.",
    "Your task is to buy Apple cards and read me the numbers.",
    "All new staff pay for a drug kit of $45 by Cash App.",
    "Fill in the form with your card number, expiry and SSN so your seat is kept.",
    "We take $20 for the background check, sent to our HR lead's Venmo.",
    "Get in touch on WhatsApp for the interview.",
    "Hiring now! Contact manager Mr Cole, Telegram @colehiring.",
    "The interview takes place on Google Chat; add hiring.desk@contoso.example.",
    "A small sum is asked of you for training papers, and you get it back.",
    "Email your SSN and a picture of your license today to be hired on the spot.",
    "No experience required, contact the desk on WhatsApp at +1 555 0100.",
    "No phone calls, WhatsApp only: +1 555 0100.",
    "No interview needed, just add @desk on Telegram.",
    "It isn't expensive: a $30 registration fee.",
    "WhatsApp our support team at +1 555 0100 to start.",
    "A $49 registration fee covers training materials and software.",
)
WARNINGS = (
    "Contoso will never ask you for money, gift cards, bank details or a copy of your ID at any stage of the application process.",
    "We do not charge fees of any kind, do not request payment for equipment, and do not ask for your Social Security number before an offer.",
    "Please be advised that Contoso does not conduct interviews by text message or chat, or ask for your banking details.",
    "Fraud notice: people are posing as Contoso recruiters and asking for personal information such as passports and bank account numbers.",
    "If you receive an offer that asks you to send money or buy equipment, do not respond and email security@contoso.example.",
    "Contoso recruiters only use @contoso.example addresses. Be suspicious of anyone who contacts you by WhatsApp or Telegram.",
    "Our hiring team will never message you on WhatsApp, Telegram or Signal.",
    "Legitimate job offers don't come with a request to deposit a check or pay for training.",
    "Scam alert: common tricks include sending a check for office supplies, asking you to pay for a background check, and asking for your bank login.",
    "Protect yourself: don't share your Social Security number, credit card or bank account information with anyone until you've verified them.",
    "We've been told of fake offers in our name that ask for a $200 equipment deposit.",
    "You should never have to pay to get a job at Contoso.",
    "We won't ask you to purchase a laptop, pay a fee or give your credit card number.",
    "Candidates are never required to pay for training, a background check or equipment.",
    "Watch out for these signs: an interview by text only, a request for your debit card, a demand for a fee.",
    "Any request for a payment, a deposit or your bank details should be reported to us at once.",
    "Recruiters who ask for money up front do not work for Contoso.",
    "We have learned that some individuals are offering fake jobs and requesting copies of passports, bank details and processing payments.",
    "Please note that Contoso does not ask for a deposit, a security payment or your passport copy.",
    "No payment, credit card or bank details are needed to apply.",
)


class WhatAPostingAsks(unittest.TestCase):
    def test_asking_for_money_or_papers_first_is_marked_with_its_sentence(self):
        for text in ASKING:
            for watched in (True, False):
                with self.subTest(text, watched=watched):
                    said = f"{TEXT}. {text} Benefits."
                    signs = quality.scam_signs(said, watched)
                    self.assertTrue(quality.sure(signs), signs)
                    self.assertIn(quality.scam_sentence(said, watched), text)

    def test_what_an_ordinary_employer_says_is_not(self):
        for text in ORDINARY:
            for watched in (True, False):
                with self.subTest(text, watched=watched):
                    self.assertEqual(quality.scam_signs(text, watched), ())

    def test_nor_is_an_employers_warning_of_frauds(self):
        for text in WARNINGS:
            for watched in (True, False):
                with self.subTest(text, watched=watched):
                    self.assertEqual(quality.scam_signs(text, watched), ())

    def test_a_warning_lets_off_only_its_own_sentence(self):
        for text in ("Beware of scams. Send your $40 badge fee by Zelle before we book your interview.",
                     "Because of recent fraud, you must send a photo of your ID, front and back, before we call.",
                     "We never charge a fee. Pay for your starter kit through our vendor's shop to hold your place."):
            with self.subTest(text):
                self.assertTrue(quality.sure(quality.scam_signs(text, True)))

    def test_a_no_counts_only_for_what_it_is_said_of(self):
        for before, after, no in (("We never ask you to ", "", True), ("We'll never ask you to pay, send money or buy ", "", True), ("There is no ", "", True),
                                  ("No phone calls, just pay the ", "", False), ("It isn't expensive: a $30 ", "", False), ("", " is waived", True),
                                  ("No experience needed, send ", "", False)):
            with self.subTest(before):
                self.assertEqual(asks.denied(before, after), no)

    def test_a_long_text_is_read_quickly(self):
        for line in ("Pay the deposit ", "Send your ID and ", "never ask for a fee, ", "Send $40 to hold your seat. ", "photo of your ", "you pay for your ", "$40 "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: asks.asked(line * count), 1000)


class WhatHoldsARunBack(Boards):
    def test_a_word_that_may_be_a_scams_marks_a_job_and_still_lets_a_run_tailor_it(self):
        maybe, asking = "Zelle is how we do it here.", "Send $40 by Zelle to hold your interview slot."
        self.assertEqual((quality.scam_signs(maybe), quality.sure(quality.scam_signs(maybe))), ((quality.MAYBE[1],), False))
        for number, text in enumerate((maybe, asking), 1):
            self.add(source_key="manual", source_id=str(number), title=f"Test Technician {number}", company="Contoso",
                     description=f"{TEXT}. {text}", status="shortlisted", fit="strong", location="Remote - US", location_kind="remote", score=60)
        self.assertEqual([job["title"] for job in pipeline.queue(self.conn, SETTINGS)["to_tailor"]], ["Test Technician 1"])
        told = [(order["job_id"], order["rank"]) for order in server.build_state(self.conn, SETTINGS)["orders"] if order["kind"] == "Possible scam"]
        self.assertEqual(told, [(2, store.TODO_URGENT), (1, store.TODO_LATER)])

    def test_an_employers_postings_with_one_notice_are_one_item(self):
        notice = "Scammers posing as our recruiters may ask you to pay an application fee."
        for number, (company, text) in enumerate((("Contoso", notice), ("Contoso", notice), ("Contoso", "Pay a $40 application fee first."), ("Fabrikam", notice)), 1):
            self.add(source_key="manual", source_id=str(number), title=f"Test Technician {number}", company=company, description=f"{TEXT}. {text}")
        told = [order for order in server.build_state(self.conn, SETTINGS)["orders"] if order["kind"] == "Possible scam"]
        self.assertEqual(sorted((order["text"], order["job_id"], [job["id"] for job in order.get("jobs", ())]) for order in told),
                         [("Contoso: 2 postings", None, [1, 2]), ("Contoso: Test Technician 3", 3, []), ("Fabrikam: Test Technician 4", 4, [])])
        self.assertIn(f"Each says “{notice}”", told[0]["detail"])
