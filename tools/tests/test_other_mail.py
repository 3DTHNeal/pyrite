"""Mail no address ties to an application: shown as a possible reply where its names leave little doubt, and otherwise listed on To do
by its sender and subject (store.MAY_BE_ABOUT). And whose address is a department's, whose receipt is no person's answer."""
import unittest
from datetime import UTC, date, datetime, timedelta

from support import CFG, ClaudeRun, OnThePage, settled

from pyrite import inbox, server, store
from pyrite import mail as mailcheck
from test_mail_left_out import BothWays

JOBS = (("Contoso Metal Works", "Shift Welder"), ("Fabrikam", "Cook"), ("Tessera Home Care", "Night Aide"), ("Quillmesh", "Line Lead"),
        ("The Ternbase Group", "Field Tech (nights)"))
SHOWN = (
    ("Pat Vance <pat@contoso.com>", "Re: Shift Welder", "Are you free Monday?"),
    ("Pat <pat@contoso.com>", "Your application", "Contoso Metal Works would like to meet you Tuesday."),
    ("Hiring <no-reply@greenhouse.io>", "Interview invitation", "Tessera Home Care would like to talk with you. Pick a time."),
    ("Notifications <notice@paylocity.com>", "An update on your application", "Hello, thank you for talking with Contoso Metal Works. We chose another person."),
    ("Indeed <noreply@indeedemail.com>", "Contoso Metal Works sent you a message about Shift Welder", "Can you call me? Dana"),
    ("Indeed <alert@indeed.com>", "New message from an employer", "Dana at Tessera Home Care replied about Night Aide: when can you start?"),
    ("Snagajob <msg@snagajob.com>", "Tessera Home Care replied to you about Night Aide", "Log in to read it."),
    ("Dana Lee <dana@teamstaffers.com>", "Tessera Home Care - Night Aide interview", "Can you do 3 pm Tuesday?"),
    ("LinkedIn <messages-noreply@linkedin.com>", "Dana Lee sent you a message", "Hi, I'm with Contoso Metal Works. Your application for Shift Welder looks good. Call me."),
    ("Workable <noreply@workablemail.com>", "Invitation: Line Lead", "Quillmesh invites you to a call."),
    ("ZipRecruiter <mail@ziprecruiter.com>", "Quillmesh wants to talk to you about Line Lead", "Reply in the app"),
    ("Kim <kim@ternbase.com>", "Interview on Thursday", "The Ternbase Group, 4 pm. Kim"),
    ("Handshake <no-reply@joinhandshake.com>", "Quillmesh invited you to interview for Line Lead", "Open it"),
    ("Olivia <olivia@paradox.ai>", "Schedule your interview", "Hi, this is the assistant for Fabrikam. Which day is best?"),
    ("Dana <dana@tesserahomecare.org>", "Night shift", "Still looking?"),
    ("Dana <dana@workstream.us>", "Cook interview at Fabrikam", "Tomorrow 3 pm"),
    ("Monster <m@monster.com>", "A recruiter sent you a message", "Tessera Home Care is interested in you for Night Aide. Reply today."),
    ("HireVue <no-reply@hirevue.com>", "Your video interview", "Contoso Metal Works invites you to record your answers."),
    ("Rippling <no-reply@rippling.com>", "Offer from Quillmesh", "Sign here"),
    ("ZipRecruiter <r@ziprecruiter.com>", "You have a new message", "From Fabrikam about Cook: can you call us?"),
)
LISTED = (
    ("Dana <dana@contosojobs.com>", "A quick question", "Are you free?"),
    ("Dana Lee <dana.lee@" + "gmail.com>", "Shift Welder", "Come by the shop on Monday."),
    ("Dana Lee <d.lee@summitstaffing.com>", "Night Aide", "Can you start at 7?"),
    ("Reception <front@tessera-care.net>", "Hello", "We have a spot"),
    ("ADP <donotreply@adp.com>", "Action needed", "Contoso Metal Works has sent you a form."),
    ("Contoso Metal Works <dana@cmwshop.net>", "Monday", "See you at 8?"),
    ("Kim <kim@ternbasehq.com>", "Thursday", "4 pm?"),
    ("Lee <lee@quillmeshinc.com>", "Hi", "Call me"),
    ("iCIMS <noreply@icims.com>", "A message for you", "Ternbase has a question. Log in."),
    ("Lee <lee@pinestaff.com>", "Field Tech opening", "Is it still of interest?"),
    ("Quillmesh HR <x@qmteam.net>", "Paperwork", "See attached"),
    ("Sam <sam.ortiz@" + "gmail.com>", "Welder job", "Saw your application. Can you come by Thursday?"),
    ("Jobcase <no-reply@jobcase.com>", "Fabrikam replied to your application", "See the message"),
    ("Kim Roe <kroe@ternbase.net>", "Your resume", "Got a minute today?"),
    ("Text relay <sms@textrelay.example>", "New text from Contoso Metal", "Can you start Monday?"),
    ("ZipRecruiter <r@ziprecruiter.com>", "Good news about your application to Fabrikam", "The employer wants to talk"),
    ("Recruiter Lee <lee@bridgehire.net>", "Line Lead role", "My client Quillmesh asked me to call you. When is good?"),
    ("JazzHR <reply@applytojob.com>", "Message regarding Shift Welder", "Hi, are nights ok?"),
    ("Ternbase Group Recruiting <x@pmail.jobvite.com>", "Can we talk?", "Tuesday?"),
    ("Lee Kerr <lkerr@" + "yahoo.com>", "Night Aide opening", "Still free?"),
    ("Tessera <hello@tesseracare.example>", "Your interview on Friday", "9 am"),
    ("Deputy <no-reply@deputy.com>", "You've been invited to join Fabrikam", "Set up your account"),
    ("Indeed <x@indeed.com>", "Tessera Home Care wants to interview you", "Pick a time"),
    ("Culver Staffing <ann@culverstaff.net>", "Quillmesh - can you start Monday?", "Call me"),
    ("Pat <pat@ternbase-group.com>", "Truck and tools", "What do you have?"),
    ("When I Work <no-reply@wheniwork.com>", "Contoso Metal Works added you", "Join"),
    ("Gusto <no-reply@gusto.com>", "Tessera Home Care invited you to onboard", "Start"),
    ("Checkr <n@checkr.com>", "Your background check for Fabrikam", "Start"),
    ("Bo <bo@shopfloor.net>", "Re: Line Lead", "Yes, still open."),
)
# News, lists of jobs, receipts, orders and everybody else's mail.
QUIET = (
    ("Indeed <alert@indeed.com>", "Shift Welder at Contoso Metal Works and 12 more new jobs", "See them"),
    ("Indeed <alert@indeed.com>", "30+ new jobs for you", "Contoso Metal Works: Shift Welder. Fabrikam: Cook"),
    ("Indeed <alert@indeed.com>", "Your application was sent to Contoso Metal Works", "Shift Welder at Contoso Metal Works"),
    ("LinkedIn <jobs@linkedin.com>", "Your application was viewed by Contoso Metal Works", "Shift Welder"),
    ("LinkedIn <jobs@linkedin.com>", "Contoso Metal Works is hiring a Shift Welder", "Apply now"),
    ("Mom <mom@" + "gmail.com>", "How to cook a turkey", "Call me"),
    ("Cook's Corner <news@cookscorner.com>", "The cook who never quits", "Recipes"),
    ("Pat Oh <pat@randomplace.com>", "Lunch?", "Noon at the usual?"),
    ("Workday <no-reply@myworkday.com>", "Your application to Northwind", "Northwind has moved on."),
    ("Greenhouse <no-reply@greenhouse.io>", "Thank you for applying", "Thank you for applying to Contoso Metal Works. We received your application."),
    ("City News <news@citynews.com>", "Local plants add jobs", "Contoso Metal Works adds 40 jobs"),
    ("Store <orders@contosostore.com>", "Your order has shipped", "Track it"),
    ("DocuSign <dse@docusign.net>", "Your lease is ready to sign", "Oak Apartments"),
    ("Lee <lee@friend.com>", "Leading the line dance", "haha"),
    ("Glassdoor <noreply@glassdoor.com>", "New review of Quillmesh", "A Line Lead says"),
    ("Indeed <a@indeed.com>", "Similar to Line Lead at Quillmesh", "more"),
    ("Indeed <a@indeed.com>", "Message from Indeed: finish your profile", "Quillmesh Line Lead"),
    ("Bank <alerts@mybank.com>", "Your statement", "ready"),
    ("Lever <no-reply@hire.lever.co>", "Interview with Northwind", "Tuesday at 9"),
    ("Calendly <n@calendly.com>", "Confirmed: haircut", "Tuesday"),
    ("ADP <donotreply@adp.com>", "Your pay stub is ready", "Northwind"),
    ("Uber <r@uber.com>", "Your trip", "Thanks"),
    ("Netflix <info@netflix.com>", "Now showing: The Cook", "Watch"),
    ("Indeed <alert@indeed.com>", "Cook jobs near you", "Fabrikam and 8 others"),
    ("Fabrikam Fabrics <sale@fabrikamfabrics.com>", "40% off wool", "Shop now"),
    ("LinkedIn <updates@linkedin.com>", "Contoso Metal Works posted an update", "Our new plant"),
    ("LinkedIn <updates@linkedin.com>", "You appeared in 4 searches", "Quillmesh and others"),
    ("Coursera <c@coursera.org>", "Become a line lead", "New course"),
    ("Landlord <kim@oakapts.com>", "Rent", "Due the first"),
    ("USPS <x@usps.com>", "Your package from Contoso", "Delivered"),
    ("Bank <alerts@mybank.com>", "Payment to Fabrikam", "$20"),
    ("Glassdoor <g@glassdoor.com>", "Contoso Metal Works salaries", "See pay"),
    ("ZipRecruiter <r@ziprecruiter.com>", "New jobs like Night Aide", "Apply"),
    ("Reddit <r@reddit.com>", "r/welding: shift welder pay", "Top post"),
    ("Friend <jo@" + "gmail.com>", "Movie night", "7?"),
    ("Facebook <f@facebookmail.com>", "Contoso Metal Works fans", "2 new posts"),
    ("Temp agency <jobs@tempsnow.com>", "We have 50 openings this week", "Cook, welder, aide"),
    ("Eventbrite <e@eventbrite.com>", "Cook-off tickets", "Sunday"),
    ("Indeed <a@indeed.com>", "You applied to Night Aide", "Application sent to Tessera Home Care"),
    ("Fidelity <f@fidelity.com>", "Your plan", "Statement"),
    ("Quora <d@quora.com>", "How long is a shift welder's day?", "Read"),
    ("PayPal <p@paypal.com>", "Receipt from Tessera", "You paid $9"),
    ("LinkedIn <n@linkedin.com>", "Quillmesh is looking for a Line Lead", "Apply"),
    ("LinkedIn <n@linkedin.com>", "3 people from Contoso Metal Works viewed you", "See who"),
    ("Indeed <n@indeed.com>", "Fabrikam: Cook - $19 an hour. Apply now", "Easy apply"),
    ("Spotify <s@spotify.com>", "Night drive mix", "Play"),
    ("City <c@cityhall.gov>", "Water work on Main Street", "Monday"),
    ("Best Buy <b@bestbuy.com>", "Deals on cook tops", "Save"),
    ("AMC <a@amc.com>", "Quills: tickets now on sale", "Friday"),
    ("Lynn <lynn@" + "gmail.com>", "Work party Friday", "Bring chips"),
    ("School <s@school.org>", "Field trip (nights)", "Sign the form"),
    ("DoorDash <d@doordash.com>", "Your cook is on it", "Order"),
    ("Coach <coach@club.org>", "Shift the game to 5", "ok?"),
)


class WhoItMayBeAbout(BothWays):
    def each(self, messages):
        for message in messages:
            for way in (self.imap, self.through_gmail):
                self.none_applied()
                for company, title in JOBS:
                    self.applied(company, title=title)
                self.tried = f"{way.__name__}: {message}"
                yield message, way, way(message)

    def kinds(self):
        return {row["kind"] for row in self.conn.execute("SELECT kind FROM events WHERE kind IN (?, ?)", (store.REPLY_DETECTED, store.MAY_BE_ABOUT))}

    def test_what_names_the_job_all_but_surely_is_a_possible_reply_with_no_label(self):
        for _message, _way, result in self.each(SHOWN):
            self.assertEqual((self.kinds(), result["about"]), ({store.REPLY_DETECTED}, []), self.tried)
            self.assertEqual({row["kind"] for row in self.conn.execute("SELECT kind FROM reply_mail")}, {""}, self.tried)

    def test_what_has_something_of_it_is_listed_by_sender_and_subject_and_nothing_it_says(self):
        for (sender, subject, body), way, result in self.each(LISTED):
            self.assertEqual((self.kinds(), result["found"], len(result["about"])), ({store.MAY_BE_ABOUT}, [], 1), self.tried)
            company, = result["about"][0]
            self.assertIn(f"1 other may be about {company}: see To do.", mailcheck.summary(result))
            order, = (order for order in server.build_state(self.conn, CFG)["orders"] if order["kind"] == "Other mail")
            self.assertTrue(order["text"].startswith(f"May be about {company}: "), order["text"])
            self.assertIn(f"| Subject: {subject} |", order["detail"])
            self.assertNotIn(body, "\n".join(self.conn.iterdump()))
            self.assertEqual(way((sender, subject, body))["about"], [])  # Said once.

    def test_everything_else_is_neither(self):
        for _message, _way, result in self.each(QUIET):
            self.assertEqual((self.kinds(), result["about"]), (set(), []), self.tried)

    def test_an_address_that_only_looks_like_the_employers_stays_a_lookalikes(self):
        self.applied("Contoso Metal Works", title="Shift Welder")
        fake = ("Contoso Metal Works <dana@contoso-metalworks.xyz>", "Shift Welder", "Send your bank details to start.")
        self.assertEqual((self.imap(fake)["about"], self.kinds()), ([], set()))
        self.assertEqual((len(self.through_gmail(fake)["alerts"]), self.kinds()), (1, set()))

    def test_an_application_recorded_since_gets_the_mail_read_before_it(self):
        self.applied("Fabrikam", title="Cook")
        message = ("iCIMS <noreply@icims.com>", "A message for you", "Quillmesh has a question. Log in.")
        self.assertEqual(self.imap(message)["about"], [])
        self.assertIn("-", {mark[0] for mark in inbox._last_read(self.conn)[0]})
        self.applied("Quillmesh", title="Line Lead")
        store.set_meta(self.conn, "mail_back", "2026-11-01")
        with unittest.mock.patch.object(inbox, "mail_read_back", return_value=datetime(2026, 11, 1).date()):
            self.assertEqual(self.imap(message)["about"], [("Quillmesh",)])


# Employers whose names begin with a word anybody's mail has, or that are known to everybody, each with a title.
EVERYDAY = tuple(zip(("Good Lantern Home", "Home Haven Care", "Express Haulers", "Springfield Gas & Light", "University Clinic", "Button", "Harbor Credit Union", "Porch", "Crate",
                      "Target Tool", "Apple Crate Farms", "First Lutheran", "Lincoln Kennels", "Riverside Dental", "Green Mountain Tile", "Blue Ridge Foods", "Sunrise Bakery",
                      "Liberty Buttons", "National Freight", "American Awning", "City of Springfield", "Oak Street Hospital", "Delta Pumps", "Pioneer Lamps", "Lighthouse Kids", "Star Laundry",
                      "Prime Motors", "Fresh Start Cafe", "Golden Years", "Bright Harbor Day", "Children's Harbor", "Community Table", "Family Pharmacy", "Best Roofing", "Safe Lantern",
                      "Northwest Lumber", "Riverbend Water", "Gate", "Cloud", "Mercy Laundry", "Zellbrook", "Vexmont Foods", "Quillmesh", "Fabrikam", "Contoso", "Ternbase", "Tessera",
                      "Orlaith Coffee", "Brindlecart", "Mavenport Bank", "Kestrelle", "Dunmarrow Hotels", "Ostrava Air", "Pellucid", "Harrowgate Bank", "Junipero Grocers", "Lumenfield",
                      "Tamarind Threads", "Wexcombe", "Yarrowdale"),
                     ("Cook", "Teller", "Driver", "Office Manager", "Teacher", "Cashier", "Nurse", "Technician", "Project Manager", "Server", "Clerk", "Lead", "Analyst", "Host",
                      "Property Manager") * 4, strict=True))
EVERYDAY_MAIL = (
    ("Books <mail@goodbooks.com>", "Your friends' books"), ("Home <news@homebits.com>", "New finds"), ("Tolls <no-reply@expresswaytoll.com>", "Toll due"),
    ("Library <desk@springfieldlibrary.org>", "Hold ready"), ("Schools <office@springfieldschools.org>", "No school Monday"), ("Portal <no-reply@universityhospital.org>", "Test results ready"),
    ("Pizza <hi@buttonpizza.com>", "Pizza night"), ("Dentist <front@harbordental.com>", "Reminder: cleaning Tuesday"), ("Kim <kim@example.org>", "Porch party Sunday"),
    ("Kim <kim@example.org>", "Crate for the move"), ("Landlord <office@oakapts.com>", "New property manager for our building"), ("School <news@school.org>", "Your lead teacher this year"),
    ("Union News <news@unionnews.org>", "Fabrikam union vote"), ("Deals <hot@dealsite.com>", "Hot deal: Zellbrook TV"), ("Card <alerts@mybank.com>", "New charge: Brindlecart $42"),
    ("Mom <mom@example.org>", "Meet me at Orlaith Coffee"), ("Mom <mom@example.org>", "Family dinner"), ("Dad <dad@example.org>", "Brindlecart list"),
    ("Trips <no-reply@tripsite.com>", "Ostrava Air 1482 to Denver on Friday"), ("Trips <no-reply@tripsite.com>", "Your Dunmarrow Hotels stay starts Monday"),
    ("News <brief@morningpaper.com>", "Pellucid, Contoso and Ternbase report"), ("News <brief@morningpaper.com>", "First snow by Friday"), ("PTA <pta@school.org>", "Vexmont Foods night Thursday"),
    ("Pay <no-reply@payapp.com>", "You paid Kestrelle $14"), ("Clinic <front@oakclinic.org>", "Your Yarrowdale claim"), ("Clinic <front@oakclinic.org>", "See the nurse at 3 pm"),
    ("Jo <jo@example.org>", "Gate in the fence"), ("Jo <jo@example.org>", "Tamarind Threads run Saturday?"), ("Jo <jo@example.org>", "best cook in town"), ("City <news@cityhall.gov>", "Trash pickup moved"),
    ("Water <bill@riverbendwater.gov>", "Your bill"), ("Gym <hi@libertygym.com>", "New hours"), ("Vet <front@pioneervet.com>", "Rx ready"), ("Tickets <no-reply@ticketsite.com>", "Lumenfield Center tickets"),
    ("Church <office@firstmethodist.org>", "Sunday supper"), ("Awnings <shop@americanawningstore.com>", "Wash your awning"), ("Fuel <club@nationalfuel.com>", "Statement"), ("Toys <hi@lighthousetoys.com>", "Sale"),
    ("Star <news@startribune.com>", "Morning headlines"), ("Prime <no-reply@primevideo.com>", "Now streaming"), ("Meals <hi@freshmeals.com>", "Pick your box"), ("Pat <pat@example.org>", "golden retriever"),
    ("Kids <hi@brightkids.org>", "Summer camp"), ("Museum <hi@childrensmuseum.org>", "Free day"), ("Bank <no-reply@communitybank.com>", "New sign-in"), ("Roof <sales@bestroofs.com>", "Free quote"),
    ("Pest <hi@safepest.com>", "Visit Tuesday 9 am"), ("Air <no-reply@northwestair.com>", "Your trip"), ("TV <no-reply@cloudtv.com>", "Your bill is ready"), ("Rx <no-reply@mercypharmacy.org>", "Refill due"),
    ("Games <hi@targetgames.com>", "Level up"), ("Music <hi@applemusicfans.com>", "New songs"), ("Paint <hi@greenpaint.com>", "20% off"), ("Jeans <hi@bluejeans.com>", "Your meeting notes"),
    ("Tan <hi@sunrisetan.com>", "Come back"), ("Ride <no-reply@rideapp.com>", "Your driver is arriving"), ("Food <no-reply@foodapp.com>", "Your server says thanks"),
    ("Jo <jo@example.org>", "Cloud tonight"), ("Bank <no-reply@mybank.com>", "Transfer from Harrowgate Bank"), ("Neighbors <no-reply@nextstreet.com>", "Host a cleanup"),
)


class EverydayMail(unittest.TestCase):
    def test_hardly_any_is_listed_for_everyday_names(self):
        jobs = [{"id": place, "company": company, "title": title, "url": "", "source_key": "manual"} for place, (company, title) in enumerate(EVERYDAY)]
        listed = []
        for sender, subject in EVERYDAY_MAIL:
            name, _, address = sender.removesuffix(">").partition(" <")
            local, _, domain = address.partition("@")
            message = inbox.Message(name=name, local=local, domain=domain, subject=subject, date=datetime(2027, 1, 4, tzinfo=UTC))
            if any(inbox.may_concern(job, message) for job in jobs):
                listed.append((sender, subject))
        self.assertLessEqual(len(listed), 2, listed)

    ABOUT_WORK = (
        ("Good Lantern Home", "Cook", "Office <hr@goodlanterncare.org>", "Hello"), ("Harbor Credit Union", "Teller", "Office <hr@harborcu.example>", "Your interview"),
        ("Harbor Credit Union", "Teller", "Kim <kim@harborjobs.example>", "Next steps on your application"), ("Express Haulers", "Driver", "Lee <lee@example.org>", "Express Haulers interview Monday"),
        ("Vexmont Foods", "Line Cook", "Al <al@vexmont.example>", "Hello"), ("Vexmont Foods", "Line Cook", "Al <al@example.org>", "Vexmont job offer"),
        ("Vexmont Foods", "Line Cook", "Al <al@example.org>", "Vexmont Foods"), ("Crate", "Data Analyst", "Ann <ann@example.org>", "Crate Data Analyst interview"),
        ("Home Haven Care", "Caregiver", "Home Haven Care <ann@example.org>", "Shift tonight?"), ("Zellbrook", "Barista", "Mo <mo@example.org>", "Zellbrook orientation"),
        ("Zellbrook", "Barista", "Mo <mo@example.org>", "Re: Barista"), ("Zellbrook", "Line Cook", "Mo <mo@example.org>", "Saw your resume for line cook"),
        ("Mossgate Home Care", "Aide", "Mossgate Homecare <ann@example.org>", "Welcome"),
    )

    def test_what_is_about_work_still_is(self):
        for company, title, sender, subject in self.ABOUT_WORK:
            name, _, address = sender.removesuffix(">").partition(" <")
            local, _, domain = address.partition("@")
            message = inbox.Message(name=name, local=local, domain=domain, subject=subject, date=datetime(2027, 1, 4, tzinfo=UTC))
            with self.subTest(subject, sender=sender):
                self.assertTrue(inbox.may_concern({"id": 1, "company": company, "title": title, "url": "", "source_key": "manual"}, message))

    def test_a_day_or_a_time_is_soon_for_a_week(self):
        sent, today = date(2027, 1, 4), date(2027, 1, 5)  # A Monday, and the day after.
        for subject in ("Interview Thursday", "Friday 10 am", "3 pm?", "Can you do 14:30?", "Tomorrow", "Jan 8", "8 January 2027", "1/11", "Meet Tues.", "Interview on 2027-01-12"):
            self.assertTrue(inbox.soon(subject, sent, today), subject)
        for subject in ("Hello", "Black Friday jobs", "Interview January 28", "1/29", "24/7 support", "Yesterday", "Today", "Interview Monday Jan 4", "May we talk?", "Sunday's list",
                        "2/30", "Shift lead", ""):
            self.assertFalse(inbox.soon(subject, sent, today), subject)
        self.assertFalse(inbox.soon("Interview Thursday", sent, date(2027, 1, 8)))
        self.assertTrue(inbox.soon("1/3", date(2026, 12, 29), date(2026, 12, 30)))
        self.assertFalse(inbox.soon("3 pm?", sent, date(2027, 1, 6)))


class AScamAboutToBeListed(BothWays):
    SCAM = ("Mossgate Homecare <ann.roe@mossgatejobs.net>", "Welcome", "We will mail you a cashier's check to deposit and buy your supplies.")

    def test_its_text_is_tested_whatever_its_subject_says(self):
        for said in (self.SCAM, ("Dana <dana@mossgatejobs.net>", "Hello", self.SCAM[2]), ("Dana <dana@mossgatejobs.net>", "A quick question", "Text me on WhatsApp.")):
            for way in (self.imap, self.through_gmail):
                self.none_applied()
                self.applied("Mossgate Home Care", title="Night Aide")
                result = way(said)
                self.assertEqual((result["about"], result["found"]), ([], []), said)
                self.assertEqual([row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ?", (store.MAY_BE_ABOUT,))], [])
                if way == self.through_gmail:
                    self.assertEqual(len(result["alerts"]), 1, said)
                else:
                    self.assertIn("with signs of a scam", mailcheck.summary(result))

    def test_one_with_no_such_word_is_listed_and_everybody_elses_mail_isnt_tested(self):
        self.applied("Mossgate Home Care", title="Night Aide")
        for way in (self.imap, self.through_gmail):
            self.clear()
            self.assertEqual(way(("Ann Roe <ann.roe@mossgatejobs.net>", "Welcome", "We look forward to meeting you."))["about"], [("Mossgate Home Care",)])
        self.assertEqual(self.through_gmail(("Bank <no-reply@mybank.com>", "Your cashier's check", self.SCAM[2]))["alerts"], [])


class OnToDo(BothWays):
    def listed(self):
        return [order for order in server.build_state(self.conn, CFG)["orders"] if order["kind"] == "Other mail"]

    def setUp(self):
        super().setUp()
        self.jobs = [self.applied(company, title=title) for company, title in JOBS[:3]]
        self.conn.execute("UPDATE events SET ts = ts")
        self.imap(LISTED[0])

    def test_dismiss_settles_it_and_undo_brings_it_back(self):
        order, = self.listed()
        self.assertEqual((order["job_id"], order["rank"]), (self.jobs[0], store.TODO_LATER))
        settled_by = store.dismiss_reply(self.conn, self.jobs[0], order["reply"], [self.jobs[0]])
        self.assertEqual((len(settled_by), self.listed()), (1, []))
        self.assertEqual(store.dismiss_reply(self.conn, self.jobs[0], order["reply"]), [])
        store.undo_dismissal(self.conn, settled_by)
        self.assertEqual(len(self.listed()), 1)
        with self.assertRaises(ValueError):
            store.dismiss_reply(self.conn, self.jobs[1], order["reply"])

    def test_many_count_as_one_and_what_says_a_day_soon_goes_first(self):
        self.imap(LISTED[1], LISTED[2], LISTED[3])
        group, = (group for group in server.build_state(self.conn, CFG)["inbox"] if group["kind"] == "Other mail")
        self.assertIsNone(group["open_up_to"])
        orders = self.listed()
        self.assertEqual((len(orders), [order["badge"] for order in orders]), (4, ["now", None, None, None]))
        now = datetime.now(UTC)
        store.log_event(self.conn, self.jobs[1], store.MAY_BE_ABOUT, f"From Lee <lee@contosojobs.com> | Subject: Tomorrow at 9 | Date: {now:%Y-%m-%d %H:%M:%S} UTC")
        orders = self.listed()
        self.assertEqual([(order["rank"], order["badge"]) for order in orders[:2]], [(store.TODO_URGENT, "now"), (store.TODO_LATER, None)])
        self.assertIn("Tomorrow at 9", orders[0]["detail"])
        group, = (group for group in server.build_state(self.conn, CFG)["inbox"] if group["kind"] == "Other mail")
        self.assertEqual((len(group["orders"]), group["open_up_to"]), (5, 10))

    def test_it_is_no_reply_and_a_status_or_two_weeks_end_it(self):
        self.assertEqual(store.open_replies(self.conn), {})
        job = next(job for job in server.build_state(self.conn, CFG)["jobs"] if job["id"] == self.jobs[0])
        self.assertIsNone(job["possible_reply"])
        self.assertEqual(store.open_mentions(self.conn, datetime.now(UTC) + timedelta(days=store.MAY_BE_DAYS + 1)), {})
        store.set_status(self.conn, self.jobs[0], "rejected")
        self.assertEqual(self.listed(), [])

    def test_back_a_stage_lists_again_what_the_mistake_settled(self):
        before = self.listed()
        self.assertEqual(len(before), 1)
        server.apply_action(self.conn, self.jobs[0], {"action": "heard_back", "kind": "interview"}, CFG)
        self.assertEqual(self.listed(), [])
        server.apply_action(self.conn, self.jobs[0], {"action": "back_a_stage"}, CFG)
        self.assertEqual([order["reply"] for order in self.listed()], [order["reply"] for order in before])
        # An earlier press that still stands settled it, and one dismissed stays so.
        for press in ({"action": "heard_back", "kind": "interview"}, {"action": "heard_back", "kind": "offer"}, {"action": "back_a_stage"}):
            server.apply_action(self.conn, self.jobs[0], press, CFG)
        self.assertEqual(self.listed(), [])
        server.apply_action(self.conn, self.jobs[0], {"action": "back_a_stage"}, CFG)
        self.assertEqual(len(self.listed()), 1)
        store.dismiss_reply(self.conn, self.jobs[0], before[0]["reply"])
        for press in ({"action": "heard_back", "kind": "interview"}, {"action": "back_a_stage"}):
            server.apply_action(self.conn, self.jobs[0], press, CFG)
        self.assertEqual(self.listed(), [])


class ADepartmentsAddress(BothWays):
    DEPARTMENTS = ("applications", "application", "applicants", "humanresources", "human.resources", "hrdept", "hr-team", "resumes", "workday", "admin", "office",
                   "contact", "system", "donotrespond", "do-not-respond", "noresponse", "onboarding", "autoresponder", "portal", "personnel", "reception")
    PEOPLE = ("dana", "hrithik", "hrvoje", "j.ellis", "bishop", "storey", "s.portales", "officer.kim", "contactor", "webber", "autumn", "shrader")
    SHOPS = ("onlineorders", "webstore", "orderconfirmation", "pharmacy", "myshop")
    RECEIPT = ("Thank you for applying to Contoso", "We have received your application and our team will review it. If your qualifications match our needs, "
               "we will contact you to schedule an interview.")

    def test_a_receipt_from_one_is_left_out_and_an_answer_isnt(self):
        self.applied(title="Shift Welder")
        for name in self.DEPARTMENTS:
            for shown, _ in self.both((f"Contoso <{name}@contoso.com>", *self.RECEIPT)):
                self.assertEqual(shown, [], name)
            for shown, _ in self.both((f"Contoso <{name}@contoso.com>", "Shift Welder", "Can you come in Tuesday at 10?")):
                self.assertEqual(len(shown), 1, name)

    def test_a_persons_address_is_still_a_persons(self):
        for name in self.PEOPLE:
            with self.subTest(name):
                self.assertIsNone(inbox.SENDS_TO_ALL.search(name))
                self.assertIsNone(inbox.SELLS.search(name))

    def test_a_shops_order_is_left_out(self):
        self.applied(title="Shift Welder")
        for name in self.SHOPS:
            for shown, _ in self.both((f"Contoso <{name}@contoso.com>", "Your order has shipped", "Track it here.")):
                self.assertEqual(shown, [], name)


class OnThePageToo(ClaudeRun, OnThePage):
    def test_to_do_lists_it_and_dismiss_takes_it_off(self):
        job = self.add(company="Contoso Metal Works", title="Shift Welder", status="applied", applied_at=store.now(), source_id="2")
        line = "From Dana <dana@contosojobs.com> | Subject: A quick question | Date: 2026-11-06 16:30:00 UTC"
        store.log_event(self.conn, job, store.MAY_BE_ABOUT, line)
        self.conn.commit()

        def look(page, _dialogs):
            settled(page)
            item = page.locator("#orders li", has_text="May be about Contoso Metal Works: Shift Welder")
            said = item.inner_text()
            item.locator("button.dismiss").click()
            page.wait_for_function("() => !document.querySelector('#orders').textContent.includes('May be about')")
            return said

        said = self.on_page(look, "#today")
        self.assertIn("Other mail", said)
        self.assertIn("A quick question", said)
        self.assertEqual(store.open_mentions(self.conn), {})
