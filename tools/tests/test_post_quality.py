"""Whether a listing is a real opening: talent pools, evergreen roles, scam tells, unconfirmed listings and reposts."""
import json
import unittest
from datetime import date, datetime

from support import CFG, Base, Clock, assert_linear, local_noon, stub_feed

from pyrite import deadline, discover, quality, score, server, sources, store

FIRMWARE = "firmware embedded c++ python robot hardware"


class NoOpening(unittest.TestCase):
    """Wording taken from real postings, with the employer left out."""

    def test_titles_that_name_no_job(self):
        for title in ("General Application", "[Expression of Interest] Research Engineer", "Join Our Talent Community!",
                      "Future Opportunities - Firmware", "Don't see the right role? Apply here"):
            self.assertTrue(quality.not_an_opening(title, ""), title)
        for title in ("Principal Firmware Engineer", "Talent Acquisition Partner", "General Manager, Robotics"):
            self.assertFalse(quality.not_an_opening(title, ""), title)

    def test_text_saying_there_is_no_opening(self):
        said = "While we don’t have an open position at the moment, we’re actively growing our network for future opportunities."
        self.assertTrue(quality.not_an_opening("Associate Technical Program Manager", said))
        self.assertTrue(quality.not_an_opening("Engineer", "This posting is for future openings on the platform team."))
        # A hedge about other teams isn't a statement that this one has nothing.
        hedge = "You may not hear back from us directly if we do not currently have an open role on any of our teams that matches."
        self.assertFalse(quality.not_an_opening("Research Engineer", hedge))
        ordinary = ("Building a talent pipeline for future hiring. Applications are reviewed on a rolling basis. "
                    "Not the right fit? Join our talent community.")
        self.assertFalse(quality.not_an_opening("Technical Recruiter", ordinary))

    def test_evergreen_wording_and_its_namesakes(self):
        self.assertTrue(quality.evergreen('Note: This is an "evergreen" role that we keep open on an ongoing basis.'))
        self.assertTrue(quality.evergreen("This is a pipeline role feeding four areas."))
        self.assertTrue(quality.evergreen("We accept applications for this role year-round."))
        for text in ("Turn winning pilots into evergreen, automated motions.", "Our office is at 100 Evergreen Road.",
                     "Monitor projects on an ongoing basis.", "Experience building pipeline in new territories.",
                     "Applications are reviewed on a rolling basis."):
            self.assertFalse(quality.evergreen(text), text)

    def test_a_posting_that_says_it_has_no_opening_is_dropped_before_one_that_looks_like_a_scam(self):
        self.assertEqual(quality.rejection("General Application", "Interviews are held over Telegram."), "not_open")
        self.assertEqual(quality.rejection("Firmware Engineer", "Interviews are held over Telegram."), "scam")
        self.assertEqual(quality.rejection("Firmware Engineer", FIRMWARE), "")


class ScamTells(unittest.TestCase):
    def test_tells(self):
        self.assertEqual(quality.scam_signs("A $75 training fee is required before your first day."), ("Asks you to pay a fee",))
        self.assertEqual(quality.scam_signs("You will pay a small registration fee to start."), ("Asks you to pay a fee",))
        self.assertEqual(quality.scam_signs("Please message our hiring manager on WhatsApp."), ("Wants you to talk over a chat app",))
        self.assertEqual(quality.scam_signs("The interview will be conducted via Telegram."), ("Wants you to talk over a chat app",))
        self.assertEqual(quality.scam_signs("We will send you a check for your home office."), ("Sends you a check to deposit",))

    def test_disclaimers_and_ordinary_work_are_not_tells(self):
        for text in ("We will never charge an application fee or ask you to pay a training fee.",
                     "We don't send checks. We will never send you a check before you start.",
                     "Our recruiters will not contact you on WhatsApp or Telegram.",
                     "Reach customers via WhatsApp and SMS campaigns.", "Experience with the Telegram Bot API.",
                     "Process vendor payments through ACH and wire transfers. Deposit the checks daily.",
                     "Tuition reimbursement. We'll order you a laptop and reimburse home office equipment.",
                     "Background in post-training feedback loops.", "We cover required certification fees."):
            self.assertEqual(quality.scam_signs(text), (), text)


class OneSentence(unittest.TestCase):
    """#775: a real opening was dropped for good over one sentence that only sounded like no opening, a scam or a past
    deadline. Each kind has its wordings that must drop a posting, and those that share their words and mustn't."""
    NO_OPENING = ("This is a talent pool.", "This is a talent pool for future roles.", "This is our talent pool!", "This is our talent community, not a job.", "This posting is a talent pool requisition.", "This posting is for our talent pool.",
                  "This is a talent pool posting.", "This requisition is for an ongoing talent network.", "Please note: this is a general application.",
                  "We have no current openings, but we'd love to hear from you.", "There are currently no active vacancies on this team.", "We have no immediate openings.",
                  "While we don't have an open position at the moment, tell us about yourself.", "This posting is for future openings.",
                  "This position is for our talent network, so apply today to hear of open roles.", "This posting is for our talent pool, not for an open role.",
                  "This posting is for our talent network. Apply on our site for our open Reno role.", "Use this posting to submit a general application.", "This role is not tied to a specific opening.")
    AN_OPENING = ("Not the right fit? Submit a general application and we'll keep you in mind.", "If there are no current openings that match your skills, join our newsletter.",
                  "Don't see your role? Submit a general application.", "You can also submit a general application on our careers page.",
                  "If you see no current openings for you, check back soon.", "When there are no active vacancies in your city, we keep your resume.",
                  "There are no current openings that match every resume, so apply to this one.", "Even if we don't have an open role for you today, we'll keep in touch.",
                  "You'll hear from us if, after the interview, we do not have an open position that suits you.", "This is not a talent pool: we're hiring now.",
                  "This is a talent community manager role.", "You will build a talent pool.", "This is a talent pool partner position.",
                  "We're hiring now. Not ready to apply? Join our talent community. This is our talent community, where we share news.",
                  "This position is for our talent network, so apply today for our open Reno role.", "This posting is for our talent pool, but you can also apply here for the open controls position.",
                  "This is a talent network used by 4,000 employers.", "This is a talent community platform.", "This role is for our talent network platform team.",
                  "This position is a talent community manager role.", "This role is in our talent pool team.", "This job is for a talent community manager.",
                  "Not ready to apply? Join us here. This is our talent community.", "This posting is not for our talent pool.", "Join our talent community. This is a talent network.")
    SCAM = ("A $75 training fee is required before your first day.", "You will pay a small registration fee to start.", "Pay a registration fee to hold your place.",
            "Please pay the application fee by bank transfer.", "To begin, pay a training fee of $40.", "Applicants must pay the processing fee first.",
            "Candidates pay an application fee.", "We ask that you pay the background check fee.", "We'll train you once you pay the starter kit fee.",
            "You will receive a check to deposit into your account.", "You'll get a check for mobile deposit.", "You will get a check to purchase equipment from our vendor.",
            "We will send you a check for your home office.", "You will receive a check for your supplies. Deposit it and send the rest to our vendor.",
            "You'll get a check for your equipment! Cash it the same day.", "New Agents will pay a training fee of $99.", "Remote Associates will pay a registration fee.",
            "Drivers will pay a training fee.", "Agents will pay a training fee.", "You will receive a check for mileage. Deposit it and return the balance to our agent.", "New Staff will pay a processing fee.")
    NO_SCAM = ("Benefits: we pay the registration fee for your professional engineer license.", "You will get a check to cover your home office.",
               "We'll pay the application fee for your visa.", "The company will pay the processing fee for your work permit.", "Contoso will pay the registration fee.",
               "You'll love that we pay the training fees.", "We gladly pay a training fee for every hire.", "Our team reimburses any registration fee required for your license.",
               "We cover the application fee due with your permit.", "Contoso covers every training fee required.", "You will receive a check for each referral.",
               "You will receive a check for each referral. Buy yourself something nice.", "You will get a check for travel. Our tellers deposit checks for customers.",
               "Globex Robotics will pay the registration fee.", "Initech Systems will pay the application fee.",
               "You will get a check to cover travel to the interview.", "We never ask you to pay an application fee.", "No application fee is required.")
    # An employer's notice of recruitment fraud, which it puts on every posting: the frauds are who the sentence is about.
    FRAUD_NOTICE = ("If anyone claiming to be from Fabrikam asks you to pay a processing fee, please report it.",
                    "(Beware of scams.) Fraudulent recruiters may conduct interviews over Telegram.",
                    "Beware of scams. Fraudulent recruiters may conduct interviews over Telegram.",
                    "If someone claiming to be from Fabrikam, Inc. contacts you and asks you to pay a training fee, tell us.",
                    "Scammers may ask you to pay an application fee.", "Scammers, posing as Fabrikam recruiters, may ask candidates to pay a registration fee.",
                    "Please be aware that individuals impersonating our staff are asking applicants to pay a processing fee.",
                    "We are aware that scammers are telling people that a training fee is required.", "Fraud alert: fake recruiters say you must pay a starter kit fee.",
                    "There have been reports of fraudsters asking you to message our hiring manager on WhatsApp.",
                    "Beware of anyone claiming to represent Fabrikam who says you will receive a check to deposit.",
                    "Some fake job offers say we will send you a check for a home office.", "Unauthorized third-party agencies may hold online interviews via WhatsApp.",
                    "People pretending to be Fabrikam recruiters often request that you pay the background check fee.",
                    # And what an employer says around one: that it never asks, how to report it, and the job's own pay.
                    "If anyone claiming to be from Fabrikam asks you to pay a processing fee, please report it. Fabrikam will never ask for payment, gift cards or bank details at any stage.",
                    "Scammers may ask you to pay an application fee or for your bank details. We never charge a fee, and our recruiters only write from @fabrikam.com addresses.",
                    "Fraudulent recruiters may conduct interviews over Telegram or WhatsApp. Fabrikam does not conduct interviews over chat apps. Pay range: $95,000 - $115,000 a year.",
                    "Scammers may ask you to pay an application fee. If you get such a message, report it to security@fabrikam.com. Fabrikam pays competitive wages, $22 an hour, with paid time off.",
                    "Scammers may ask you to pay an application fee, please report it to fraud@fabrikam.com or call us. Lift 50 pounds. $500 sign-on bonus. No fee will be paid to agencies.",
                    "If someone claiming to be from Fabrikam asks you to pay a processing fee, do not respond and report it to the police. We do not ask candidates to pay any fees. We cover the license fee for engineers.",
                    "Fake recruiters may conduct interviews via WhatsApp, Telegram, or text. We never interview over WhatsApp or Telegram. We offer equal pay and a $50 a month phone stipend.",
                    "Individuals impersonating our recruiters are asking applicants to pay a training fee up front. This is a scam. All real openings are on our careers page. You'll work on signal processing.")
    # A scam can mention scams too. Whoever the frauds are, it's the posting that asks.
    FRAUD_BESIDE = ("Beware of scams. You must pay a processing fee of $50 to start.", "Interviews are conducted over Telegram. Report scams to us.",
                    "Scammers are about, so we ask you to pay a processing fee.", "Scammers are about and you must pay a processing fee to show you're real.",
                    "Scammers target our industry and Fabrikam asks you to pay a processing fee.", "Because of scammers, you must pay a registration fee.",
                    "To avoid fraudulent recruiters, interviews are conducted over Telegram.", "Scammers beware: interviews are conducted over Telegram.",
                    "Unlike scammers, we ask you to pay a training fee only once.", "Fraudulent recruiters may email you, but interviews are held on Telegram.",
                    "If anyone claiming to be from Fabrikam contacts you, message our recruiter on WhatsApp.", "If you suspect scammers, contact us on WhatsApp.",
                    "If anyone claiming to be from Fabrikam asks, you must pay a processing fee first.", "Beware of scammers and pay a processing fee of $50 to hold your place.",
                    "Anyone claiming to be certified must pay a processing fee.", "Report fraudulent recruiters. Please pay the application fee by bank transfer.",
                    "Scammers may ask you to pay a training fee. Message our hiring manager on WhatsApp.",
                    "Scammers may ask you to pay a training fee, so message our hiring manager on WhatsApp.",
                    "Anyone posing questions may contact us on Telegram.", "We conduct interviews via Telegram to keep out scammers.",
                    "Fake recruiters are common while our team asks you to pay a processing fee.",
                    "Scammers may ask you to pay a processing fee, but ours is refunded.", "Scammers ask you to pay a training fee twice, not $50 once as we do.",
                    "Impersonators conduct interviews on Telegram under similar names. Our official Telegram is @fabrikam_hr.",
                    "Beware of fake accounts that offer interviews on Telegram, the real one is @fabrikam_hr.",
                    "Scammers ask you to pay the processing fee by gift card; always pay it by Zelle to the number below.",
                    "Fraudulent emails tell you to pay the processing fee to another account. Pay only to the account in your offer letter.",
                    "Scammers ask you to pay a processing fee of 200 dollars, the real one is 50 dollars.",
                    "Fraudulent emails tell you to pay the processing fee to another account.", "Scammers ask you to pay the official processing fee.",
                    "Impersonators conduct interviews on Telegram under similar names.", "If anyone claiming to be from Fabrikam asks you to pay a processing fee, tell us before you pay.",
                    "If anyone claiming to be from Fabrikam asks you to pay a processing fee, call us and we'll take it over the phone.",
                    "If anyone claiming to be from Fabrikam asks you to pay a processing fee, report it to our Telegram.",
                    "Beware of anyone claiming to be from Fabrikam who asks you to pay a registration fee without a receipt.")
    # What a posting asks for itself, in the same sentence as a notice, beside it or further on. The notice then excuses nothing.
    NOTICES = ("Scammers may ask you to pay a processing fee", "Fraudulent recruiters may conduct interviews over Telegram",
               "If anyone claiming to be from Fabrikam asks you to pay a processing fee, please report it", "Fake job offers say we will send you a check to deposit")
    ITS_OWN = ("Our official Telegram is @fabrikam_hr", "The real one is @fabrikam_hr", "Always pay it by Zelle", "Pay only to the account in your offer letter", "The real one is 50 dollars",
               "Ours is $50", "It costs just $50", "Find us on WhatsApp", "Our Signal is +1 775 555 0142", "We only take bank transfers", "Your payment goes to our HR desk", "Bring $50 in cash on day one",
               "The fee is refunded after 90 days", "Text us at 775-555-0142", "You pay on day one", "Never pay the fee by gift card, use Zelle", "Never pay anyone but our trainer",
               "Do not use any other Telegram than @fabrikam_hr", "We never use WhatsApp, we use Telegram", "No fee is due if you pay today", "Send the money to our trainer", "Yours can be paid by card")
    # Right beside one, what only points back to it.
    POINTS_BACK = ("We ask for it only once you are hired", "Training is billed at your first shift", "At Fabrikam it is half that", "Real ones have a blue tick there", "Look for the verified badge on our channel",
                   "Dana will collect that at orientation, and take cards", "Make sure you are paying Fabrikam", "We only do so from our business line", "Tuition for our course is modest", "Get the app and look up FabrikamHR")
    # What says less still, after a notice that neither says to report it nor that the employer never asks.
    SPEAKS_TO_YOU = ("We do the same, but honestly", "Dana will write to you there tonight", "Send a voice note to Dana to start", "Order your starter pack from our shop first",
                     "Dana mails hers on Mondays", "Expect to spend a little on the certificate")
    SOMETHING_ELSE = ("Our acquisition by Globex is expected to close on November 30, 2026", "Our plant in Shelbyville is scheduled to close on November 30, 2026.",
                      "The sale of our Shelbyville plant will close on November 30, 2026.", "The merger with Initech, announced in May, is expected to close on November 30, 2026.",
                      "Our office on Main Street will close on November 30, 2026.", "The warehouse at the airport closes on November 30, 2026.",
                      "The takeover of Initech by Globex is expected to close on November 30, 2026.", "The transaction is expected to close on November 30, 2026.",
                      "The deal closes on November 30, 2026, and applications close January 15, 2027.", "Our plant will close on November 30, 2026, but you can apply by January 15, 2027.",
                      "The deal closes on November 30, 2026 and applications are accepted until January 15, 2027.",
                      "The office closes on November 30, 2026, while this posting closes on January 15, 2027.")
    THE_POSTING = ("This opportunity closes on November 30, 2026.", "Our plant in Shelbyville is hiring, and this opportunity will close on November 30, 2026.",
                   "This opportunity at our plant in Shelbyville will close on November 30, 2026.", "The window for our plant in Shelbyville will close on November 30, 2026.",
                   "The posting for our office in Austin will close on November 30, 2026.", "Applications to our plant in Shelbyville will close on November 30, 2026.",
                   "Based at our plant in Shelbyville, this listing closes on November 30, 2026.", "Location: our plant in Shelbyville. Closes on November 30, 2026.",
                   "Apply by November 30, 2026.", "Applications close November 30, 2026, and the deal closes on January 15, 2027.",
                   "The deal closes on January 15, 2027, and applications close November 30, 2026.", "Our office will close on November 30, 2026 to applications.", "This posting is expected to close on November 30, 2026.")

    def test_each_wording(self):
        text = lambda said: f"{FIRMWARE}. {said} Benefits."
        for said in self.NO_OPENING:
            with self.subTest(said):
                self.assertEqual(quality.rejection("Firmware Engineer", text(said)), "not_open")
        for said in (*self.SCAM, *self.FRAUD_BESIDE):
            with self.subTest(said):
                self.assertEqual(quality.rejection("Firmware Engineer", text(said)), "scam")
        for said in (*self.AN_OPENING, *self.NO_SCAM, *self.FRAUD_NOTICE):
            with self.subTest(said):
                self.assertEqual(quality.rejection("Firmware Engineer", text(said)), "")
        for gone, rows in (("expired", self.THE_POSTING), ("", self.SOMETHING_ELSE)):
            for said in rows:
                with self.subTest(said):
                    self.assertEqual(discover.gate(text(said), date(2026, 12, 23), place="Austin, TX"), gone)

    def test_a_notice_excuses_only_what_its_own_sentence_gives_to_the_frauds(self):
        self.assertEqual([said for said in self.NOTICES if quality.rejection("Data Entry Clerk", f"{FIRMWARE}. {said}. Benefits.")], [])
        for notice in self.NOTICES:
            for own in self.ITS_OWN:
                then = own[0].lower() + own[1:]
                for text in (f"{notice}. {own}.", f"{own}. {notice}.", f"{notice}, {then}.", f"{notice}; {then}.", f"{notice} - {then}.", f"{notice} and {then}.", f"{notice}, but {then}.",
                             f"{notice} ({then}).", f"{notice} while {then}.", f"{notice}.\n\n{own}", f"{own}.\nWe are a remote team. You'll love it here. We train you. {notice}."):
                    with self.subTest(text):
                        self.assertEqual(quality.rejection("Data Entry Clerk", text), "scam")
            for own in self.POINTS_BACK:
                for text in (f"{notice}. {own}.", f"{own}. {notice}.", f"{notice}.\nWe are a remote team.\n{own}."):
                    with self.subTest(text):
                        self.assertEqual(quality.rejection("Data Entry Clerk", text), "scam")

    def test_one_that_clears_nothing_up_is_a_scams_where_the_posting_goes_on_to_you(self):
        for notice in ("Scammers may ask you to pay a processing fee.", "Fraudulent recruiters may conduct interviews over Telegram."):
            for then in self.SPEAKS_TO_YOU:
                with self.subTest(notice, then=then):
                    self.assertEqual(quality.rejection("Data Entry Clerk", f"{notice} {then}."), "scam")
            # Where it does, the posting may go on to its own business.
            for clears in ("Fabrikam never asks for money.", "We do not charge candidates.", "Please report it to security@fabrikam.com.", "This is a scam.", "Do not reply to them."):
                with self.subTest(notice, clears=clears):
                    self.assertEqual(quality.rejection("Data Entry Clerk", f"{notice} {clears} We build robots, and you'll love it here."), "")

    def test_the_date_beside_applying_is_the_deadline(self):
        for said, day in (("The deal closes on November 30, 2026, and applications close January 15, 2027.", "2027-01-15"),
                          ("The deal closes on November 30, 2026.", None), ("The deal closes on January 15, 2027, and applications close November 30, 2026.", "2026-11-30")):
            with self.subTest(said):
                self.assertEqual(deadline.from_posting(said), day)

    def test_a_long_posting_is_read_quickly(self):
        for line in ("The deal closes on November 30, 2026, and applications close ", "If there are no current openings ", "We pay the registration fee ", "You will receive a check ", "You will receive a check for it. Deposit ", "This is our talent pool ", " \t ",
                     "Scammers may ask you to pay a processing fee. ", "Scammers may ask you to pay a processing fee, ", "Scammers may ask you to pay a processing fee or your bank details or ", "We never ask for payment, gift cards ",
                     "New Agents will pay a training fee ", "Our plant in Shelbyville by the lake at the end closes on "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: (quality.not_an_opening.__wrapped__("", line * count), quality.scam_signs.__wrapped__(line * count),
                                                             discover.gate(line * count, date(2026, 12, 23))), 1000)


class FreshnessSignals(unittest.TestCase):
    TODAY = date(2026, 11, 5)
    SWEPT = "2026-11-05T06:00:00+00:00"

    def view(self, swept_at=None, **job):
        row = {"score": 60, "reposts": 0, "redates": 0, "source_key": "greenhouse:acme", **job}
        return score.freshness(row, CFG, self.TODAY, swept_at)

    def test_the_day_it_was_found_is_a_floor_on_age(self):
        # The board says it was posted yesterday, but the sweep has seen it since June.
        moved = self.view(posted_at="2026-11-04", first_seen=local_noon("2026-06-01"))
        self.assertEqual(moved["age_days"], 157)
        self.assertFalse(moved["is_new"])
        self.assertTrue(moved["ghost_risk"])
        self.assertEqual(self.view(posted_at="2026-11-04", first_seen=local_noon("2026-11-04"))["age_days"], 1)

    def test_with_no_date_the_day_it_was_found_only_raises_a_ghost(self):
        found_today = self.view(first_seen=local_noon("2026-11-05"))
        self.assertEqual((found_today["age_days"], found_today["rank"], found_today["is_new"], found_today["ghost_risk"]),
                         (None, 60, False, False))
        long_ago = self.view(first_seen=local_noon("2026-05-01"))
        self.assertIsNone(long_ago["age_days"])
        self.assertEqual(long_ago["ghost_reason"], "listed for at least 188 days")

    def test_a_timestamp_counts_on_the_day_it_falls_here(self):
        # Published at midnight UTC: the day before in the Americas, the same day in Europe. Whichever it is here.
        stamp = "2026-11-07T00:00:52.344+00:00"
        self.assertEqual(score.parse_date(stamp), datetime.fromisoformat(stamp).astimezone().date())
        self.assertEqual(score.parse_date("2026-11-07"), date(2026, 11, 7))  # A date alone is that date anywhere.
        self.assertEqual(score.parse_date("2026-11-07T23:00:00"), date(2026, 11, 7))  # No zone: taken as written.
        self.assertIsNone(score.parse_date("soon"))
        self.assertIsNone(score.parse_date(None))

    def test_a_job_you_added_keeps_its_own_dates(self):
        added = self.view(source_key="manual", posted_at="2026-11-04", first_seen="2026-06-01T00:00:00+00:00")
        self.assertEqual(added["age_days"], 1)

    def test_a_listing_the_last_full_sweep_did_not_see_is_unconfirmed(self):
        stale = self.view(self.SWEPT, posted_at="2026-11-03", last_seen="2026-11-01T06:00:00+00:00")
        self.assertTrue(stale["unconfirmed"])
        self.assertFalse(stale["is_new"])
        seen = self.view(self.SWEPT, posted_at="2026-11-03", last_seen="2026-11-05T06:01:00+00:00")
        self.assertEqual((seen["unconfirmed"], seen["is_new"]), (False, True))
        for job in ({"posting_closed_at": "2026-11-02T00:00:00+00:00"}, {"source_key": "manual"}):
            self.assertFalse(self.view(self.SWEPT, last_seen="2026-11-01T06:00:00+00:00", **job)["unconfirmed"])
        self.assertFalse(self.view(None, last_seen="2026-11-01T06:00:00+00:00")["unconfirmed"])

    def test_the_postings_own_words_raise_a_ghost_and_a_scam(self):
        evergreen = self.view(posted_at="2026-11-03", description='This is an "evergreen" role we keep open on an ongoing basis.')
        self.assertTrue(evergreen["ghost_risk"])
        self.assertIn("ongoing hiring", evergreen["ghost_reason"])
        self.assertFalse(evergreen["is_new"])
        scam = self.view(posted_at="2026-11-03", description="Interviews are held over Telegram.")
        self.assertEqual(scam["scam_signs"], ["Wants you to talk over a chat app"])
        self.assertEqual(self.view(posted_at="2026-11-03", description=FIRMWARE)["scam_signs"], [])


class SweepDropsWhatIsNoOpening(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.saved = dict(sources.FEEDS)
        self.addCleanup(lambda: (sources.FEEDS.clear(), sources.FEEDS.update(self.saved)))
        self.cfg = {**CFG, "watch": {"greenhouse": {"acme": "Acme"}, "lever": {}, "ashby": {}, "workday": {}}}

    def posting(self, sid, desc=FIRMWARE, title="Principal Firmware Engineer"):
        return sources.Posting("greenhouse:acme", sid, "Acme", title, "Madison, WI", "", "https://x.test/1", desc)

    def test_a_talent_pool_and_a_scam_are_dropped_and_counted(self):
        stub_feed(None, [self.posting("1"),
                         self.posting("2", f"{FIRMWARE}. While we don't have an open position at the moment, we're growing our network."),
                         self.posting("3", f"{FIRMWARE}. Interviews are conducted over Telegram.")])
        stats = discover.run(conn=self.conn, cfg=self.cfg)
        self.assertEqual((stats["new"], stats["rejected"]["not_open"], stats["rejected"]["scam"]), (1, 1, 1))
        reasons = dict(self.conn.execute("SELECT source_id, reason FROM rejected").fetchall())
        self.assertEqual((reasons["2"], reasons["3"]), ("not_open", "scam"))

    def test_rescore_leaves_out_a_stored_posting_that_says_it_has_no_opening(self):
        self.add(source_id="9", title="Principal Firmware Engineer", location="Madison, WI",
                 description=f"{FIRMWARE}. This posting is for future openings.")
        self.assertEqual({k: v for k, v in discover.rescore(self.conn, self.cfg).items() if k in ("kept", "dropped")}, {"kept": 0, "dropped": 1})
        self.assertEqual(self.conn.execute("SELECT left_out FROM jobs").fetchone()[0], "not_open")


class Requisitions(Base):
    KEY = "workday:contoso"

    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.stats = {"new": 0, "reposted": 0, "rejected": {}, "new_ids": []}

    def ingest(self, path, title="Principal Firmware Engineer", desc=FIRMWARE, baseline=False, location="Madison, WI"):
        started = store.now()
        posting = sources.Posting(self.KEY, path, "Contoso", title, location, "", "", desc, "", "2026-11-01")
        discover._ingest(self.conn, posting, CFG, self.stats, store.now(), self.KEY, started, baseline)
        self.clock.advance()

    def jobs(self):
        return self.conn.execute("SELECT * FROM jobs").fetchall()

    def test_the_id_in_a_workday_link(self):
        cases = {"/job/x/Eng_R-88690": "R-88690", "/job/x/Arch_JR0000456-1": "JR0000456", "/job/x/Lead_4000123-12": "4000123",
                 "/job/x/Mgr_REQ-10001": "REQ-10001", "/job/x/Page_2": "", "/job/x/Engineer": ""}
        for path, wanted in cases.items():
            self.assertEqual(discover.requisition(self.KEY, path), wanted, path)
        self.assertEqual(discover.requisition("greenhouse:acme", "/job/x/Eng_R-88690"), "")

    def test_a_rewritten_repost_under_the_same_requisition_is_one_job(self):
        self.ingest("/job/x/Principal-Firmware-Engineer_R-12345", baseline=True)
        rewritten = "embedded firmware for robots in c++ and python, with board bring-up and hardware test " * 3
        self.ingest("/job/x/Principal-Firmware-Engr_R-12345-1", title="Principal Firmware Engr", desc=rewritten)
        jobs = self.jobs()
        self.assertEqual(len(jobs), 1)
        self.assertEqual((jobs[0]["reposts"], jobs[0]["source_id"]), (1, "/job/x/Principal-Firmware-Engr_R-12345-1"))

    def test_on_a_first_look_the_same_requisition_is_listed_once_without_a_repost(self):
        self.ingest("/job/x/Principal-Firmware-Engineer_R-12345", baseline=True)
        self.ingest("/job/y/Principal-Firmware-Engineer_R-12345-1", baseline=True, desc=f"{FIRMWARE} in our second office",
                    location="Sunnydale, WI")
        self.assertEqual([job["reposts"] for job in self.jobs()], [0])

    def test_a_reused_id_on_a_different_job_stays_separate(self):
        self.ingest("/job/x/Principal-Firmware-Engineer_R-12345", baseline=True)
        self.ingest("/job/x/Principal-Robotics-Software-Engineer_R-12345-1", title="Principal Robotics Software Engineer",
                    desc="robot software " * 20 + FIRMWARE)
        self.assertEqual(len(self.jobs()), 2)

    def test_short_forms_in_titles_read_as_the_words(self):
        self.assertEqual(discover.norm_title("Sr. Firmware Engr"), discover.norm_title("Senior Firmware Engineer"))
        self.assertEqual(discover.norm_title("TPM, Platform"), discover.norm_title("Technical Program Manager - Platform"))


class LateDates(Base):
    def test_a_date_that_turns_up_later_gives_the_job_an_age_without_a_redate(self):
        job = self.add()
        store.record_listing(self.conn, job, "greenhouse:acme", "1", "Madison, WI", None, store.now())
        stats = {"redated": 0}
        discover._note_redates(self.conn, {"source_key": "greenhouse:acme", "dates": {"1": "2026-10-01"}}, CFG, store.now(), stats)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["posted_at"], row["first_posted_at"], row["redates"], stats["redated"]), ("2026-10-01", "2026-10-01", 0, 0))


class OnTheDashboard(Base):
    def full_sweep(self, started):
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                          (started, started, json.dumps({"partial": False, "sources": 3})))

    def test_a_posting_with_scam_tells_leads_the_to_do_list(self):
        job = self.add(source_key="manual", description="Interviews are held over Telegram. A training fee is required.")
        state = server.build_state(self.conn, CFG)
        order = next(o for o in state["orders"] if o["job_id"] == job)
        self.assertEqual((order["kind"], order["rank"]), ("Possible scam", 0))
        self.assertIn("chat app", order["detail"])

    def test_a_listing_the_last_sweep_missed_is_unconfirmed_and_not_new(self):
        missed = self.add(source_id="1", posted_at=date.today().isoformat(), last_seen="2026-01-01T00:00:00+00:00")
        seen = self.add(source_id="2", posted_at=date.today().isoformat())
        self.full_sweep("2026-06-01T00:00:00+00:00")
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual((jobs[missed]["unconfirmed"], jobs[missed]["is_new"]), (True, False))
        self.assertEqual((jobs[seen]["unconfirmed"], jobs[seen]["is_new"]), (False, True))
        self.assertTrue(server.job_detail(self.conn, missed, CFG)["unconfirmed"])


if __name__ == "__main__":
    unittest.main()
