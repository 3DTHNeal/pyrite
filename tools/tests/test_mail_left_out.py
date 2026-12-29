"""Which of an employer's mail shows, and what's said of the mail that doesn't. Over IMAP and through Gmail alike."""
import json
import unittest.mock as mock
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

from support import CFG, assert_linear

from mail_wordings import A_MACHINES_ANSWERS, A_MACHINES_RECEIPTS
from pyrite import hosts, inbox, interviews, server, store, words
from pyrite import mail as mailcheck
from test_inbox import FAR_FUTURE_LOOKBACK, FakeImap, InboxBase, MailBase, exported, mail

SOON = "Fri, 06 Nov 2026 16:30:00 +0000"
GOT_IT = "Hi Jordan, we got your application."


class BothWays(InboxBase):
    """Reads the same mail over IMAP and through Gmail, each on its own."""

    def through_gmail(self, *messages):
        entries = []
        for number, (sender, subject, body) in enumerate(messages):
            name, _, address = sender.removesuffix(">").rpartition("<")
            entries.append(exported(address, subject, id=f"m{number}", from_name=name.strip(), body=body, snippet=body[:200]))
        self.prompts = []
        return MailBase.scan(self, *entries)

    def imap(self, *messages):
        # As the board check reads it (mail.check), with its scam rules.
        companies = mailcheck.known_companies(self.conn, {})
        fake = [mail(sender, subject, SOON, body=body) for sender, subject, body in messages]
        self.fake = FakeImap(fake)
        return inbox.run(self.conn, FAR_FUTURE_LOOKBACK, self.creds, lambda creds: self.fake,
                         scam=lambda message: mailcheck.is_a_scam(message, companies),
                         lookalike=lambda message, jobs: mailcheck.only_looks_like(message, jobs, companies))

    def clear(self):
        for table in ("events", "reply_mail", "mail_alerts", "source_status", "meta"):
            self.conn.execute(f"DELETE FROM {table}")

    def none_applied(self):
        self.clear()
        self.conn.execute("DELETE FROM jobs")

    def both(self, *messages):
        """What each way in makes of these: the subjects shown as (subject, kind), and the result."""
        for way in (self.imap, self.through_gmail):
            self.clear()
            result = way(*messages)
            rows = self.conn.execute("SELECT DISTINCT detail FROM events WHERE kind = 'reply_detected' ORDER BY id").fetchall()
            kinds = {row["detail"]: row["kind"] for row in self.conn.execute("SELECT detail, kind FROM reply_mail")}
            yield [(inbox.subject_of(row["detail"]), kinds[row["detail"]]) for row in rows], result

    def said(self, job):
        return [(row["kind"], inbox.subject_of(row["detail"])) for row in self.conn.execute(
            "SELECT kind, detail FROM events WHERE job_id = ? AND kind IN (?, ?) ORDER BY id", (job, store.READ_AS_RECEIPT, store.CAME_BEFORE))]


class APersonsAnswer(BothWays):
    ANSWERS = ("Come by Tuesday at 10 and ask for me. Pat", "The job was filled last week, sorry.", "Sorry, we just hired someone.", "You can start Monday.",
               "We can do $24 an hour.", "Any chance you could come in Monday?", "My number is 608 555 0142.", "Is $22 an hour OK?", "First shift or second?",
               "Can we talk Monday?", "Do you have a forklift license?", "Dana will take it from here.", "The position is yours.", "Your position is with us.", "The job is with our team.",
               "We reviewed it.", "Not for us.")

    def test_an_answer_that_starts_as_a_receipt_shows_with_no_mark(self):
        self.applied("Fernhill Dental", title="Front Desk Lead")
        for said in self.ANSWERS:
            for shown, _ in self.both(("Pat Vance <pat@fernhilldental.com>", "Front Desk Lead", f"{GOT_IT} {said}")):
                self.assertEqual([subject for subject, _ in shown], ["Front Desk Lead"], said)
        for shown, _ in self.both(("Dana Lee <dana@fernhilldental.com>", "Re: Front Desk Lead",
                                   "Got your application, thanks. Are mornings ok for a quick chat?")):
            self.assertEqual(len(shown), 1)

    def test_a_receipt_from_its_first_word_to_its_last_stays_out_and_is_said(self):
        job = self.applied(title="Shift Lead")
        for sender, subject, body in (
                ("Contoso <sam@contoso.com>", "Your application", "Thank you for applying! We received your application. The Contoso team"),
                ("Sam Lee <sam@contoso.com>", "Shift Lead", "Hi Jordan,\n\nThanks for applying to Contoso. We've received your application for Shift Lead "
                                                            "and will be in touch soon.\n\nBest regards,\nSam Lee"),
                ("Sam Lee <sam@contoso.com>", "Application received", "We successfully received your application for the Shift Lead position. "
                                                                      "It's being reviewed."),
                ("Contoso <no-reply@contoso.com>", "Your application", "We received your application. If your experience matches, we'll reach out in 2 weeks."),
                ("Contoso <no-reply@us.greenhouse-mail.io>", "Thank you for applying to Contoso", "We received your application. Contoso, 200 Oak St."),
                ("Sam Lee <sam@contoso.com>", "Your verification code", "Use this code: 884213.")):
            for shown, result in self.both((sender, subject, body)):
                self.assertEqual(shown, [])
                self.assertEqual(self.said(job), [("read_as_receipt", subject)])
                self.assertIn("0 possible replies. Left out: 1 receipt.", mailcheck.summary(result))

    def test_one_with_a_word_of_its_own_shows(self):
        self.applied(title="Shift Lead")
        received = "Thank you for applying! We received your application."
        for subject, body in (("Shift Lead, Tuesday at 10", received), ("Shift Lead", f"{received}\nMonday\nSam"), ("Shift Lead", f"{received}\nApproved"),
                              ("Shift Lead", f"{received} Call 608 555 0142."), ("Shift Lead", f"{received} Is the team in touch?")):
            for shown, _ in self.both(("Sam Lee <sam@contoso.com>", subject, body)):
                self.assertEqual([one for one, _ in shown], [subject], body)

    def test_a_person_whose_preview_is_cut_short_shows(self):
        self.applied()
        body = "Thank you for applying to Contoso. We received your application and will review it. Thank you for applying to Contoso. We received"
        self.prompts = []
        self.assertEqual(len(MailBase.scan(self, exported("sam@contoso.com", "Your application", snippet=body))["found"]), 1)


class AMachinesReceipt(BothWays):
    JOB = {"id": 1, "company": "Contoso", "title": "Shift Welder", "url": "", "source_key": "manual"}
    SENT = datetime(2027, 1, 4, 20, tzinfo=UTC)

    def left_out(self, subject, body, sender="no-reply@contoso.com", applied=SENT):
        local, _, domain = sender.partition("@")
        return inbox.is_receipt(inbox.Message(name="Contoso", local=local, domain=domain, subject=subject, date=self.SENT, body=body), [applied], [self.JOB])

    def test_it_is_one_in_whatever_words(self):
        for subject, body in A_MACHINES_RECEIPTS:
            for sender in ("no-reply@contoso.com", "contoso@myworkday.com", "notifications@icims.com"):
                self.assertTrue(self.left_out(subject, body, sender), (sender, subject, body))

    def test_an_answer_from_the_same_address_shows(self):
        for subject, body in A_MACHINES_ANSWERS:
            self.assertFalse(self.left_out(subject, body), (subject, body))

    def test_a_persons_address_and_a_shared_one_are_read_as_they_were(self):
        subject, body = "Application Received", "Hi Jordan, your application for Shift Welder reached us. Our recruiting team looks at every one."
        self.assertTrue(self.left_out(subject, body))
        for sender in ("dana@contoso.com", "hr@contoso.com", "careers@contoso.com"):
            self.assertFalse(self.left_out(subject, body, sender), sender)

    def test_only_near_the_day_you_applied_and_with_its_text_at_hand(self):
        subject, body = A_MACHINES_RECEIPTS[0]
        self.assertFalse(self.left_out(subject, body, applied=self.SENT - timedelta(days=5)))
        cut = inbox.Message(name="Contoso", local="no-reply", domain="contoso.com", subject=subject, date=self.SENT, snippet=(body * 3)[:200])
        self.assertFalse(inbox.is_receipt(cut, [self.SENT], [self.JOB]))

    def test_its_line_says_so_both_ways_and_an_answer_is_on_to_do(self):
        job = self.applied(title="Shift Welder")
        subject, body = A_MACHINES_RECEIPTS[0]
        for shown, result in self.both(("Contoso <no-reply@contoso.com>", subject, body)):
            self.assertEqual((shown, self.said(job)), ([], [("read_as_receipt", subject)]))
            self.assertIn("Left out: 1 receipt.", mailcheck.summary(result))
        for shown, _ in self.both(("Contoso <no-reply@contoso.com>", *A_MACHINES_ANSWERS[0])):
            self.assertEqual(len(shown), 1)

    def test_its_time_grows_with_its_length(self):
        for said in ("your application ", "  ", " \t", "please and we ", "how we ", "the team - ", "monday to ", "1/4 "):
            assert_linear(self, lambda n, said=said: self.left_out("Your application", f"Your application has been received. {said * n}"), 500)


class NotAnOrder(BothWays):
    ABOUT_WORK = {
        "Delivery Driver": ("Your delivery driver road test", "Your Delivery Driver start date"), "Order Picker": ("Your order picker trial",),
        "Package Handler": ("Your package handler start date",), "Purchase Ledger Clerk": ("Your purchase ledger clerk test",),
        "Invoice Clerk": ("Your invoice clerk test",),
        "Cashier": ("Your return to work date", "When can you drop off your I-9?", "Your uniform order"),
    }
    ORDERS = ("Your order has shipped", "Refund issued for order #4021")

    def test_the_employers_mail_about_the_job_shows(self):
        for title, subjects in self.ABOUT_WORK.items():
            self.none_applied()
            job = self.applied("Quarrystone Parcel", title=title)
            for subject in subjects:
                for sender in ("Quarrystone Parcel Hiring <hr@quarrystoneparcel.com>", "Kim Orr <kim@quarrystoneparcel.com>"):
                    for shown, _ in self.both((sender, subject, "Jordan, it's Monday at 9. Bring your license.")):
                        self.assertEqual([one for one, _ in shown], [subject], sender)
            self.assertEqual(self.said(job), [])

    def test_the_jobs_own_title_is_no_order_from_any_address(self):
        self.applied("Quarrystone Parcel", title="Delivery Driver")
        for shown, _ in self.both(("Quarrystone Parcel <no-reply@quarrystoneparcel.com>", "Your delivery driver road test", "It's Monday at 9.")):
            self.assertEqual(len(shown), 1)

    def test_an_order_stays_out_is_counted_once_and_isnt_on_the_job(self):
        job = self.applied()
        for local in ("orders", "shop", "no-reply"):
            letters = [(f"Contoso <{local}@contoso.com>", subject, "Thanks for shopping.") for subject in self.ORDERS]
            for shown, result in self.both(*letters):
                self.assertEqual((shown, self.said(job)), ([], []))
                self.assertIn("Left out: 2 orders or deliveries.", mailcheck.summary(result))
                again = self.imap(*letters) if "folder" in result else self.through_gmail(*letters)
                self.assertNotIn("Left out", mailcheck.summary(again))

    def test_the_two_places_that_ask_agree(self):
        job = self.applied(title="Delivery Driver")
        jobs = inbox.tracked_jobs(self.conn)
        domains = inbox.all_domains(jobs, {})
        for local in ("orders", "hr", "kim", "no-reply", "store12", "bishop"):
            for subject in (*self.ORDERS, "Your delivery driver road test", "Your package handler start date"):
                message = inbox.Message("", local, "contoso.com", subject, datetime(2026, 11, 6, 16, tzinfo=UTC), body="See you there.")
                with self.subTest(local=local, subject=subject):
                    self.assertEqual(inbox.may_answer(message, jobs, domains), not inbox.is_receipt(message, [], jobs))
        self.assertTrue(job)


class ItsOwnName(BothWays):
    def test_the_whole_name_on_record_is_the_employers_address(self):
        for company, sender, subject in (("Acme Corp", "Acme Corp Careers <careers@acmecorp.com>", "Your interview at Acme Corp"),
                                         ("Oakmont Foods, Inc.", "Kim Orr <kim@oakmontfoodsinc.com>", "Interview on Friday at Oakmont Foods"),
                                         ("Harbor & Vale", "Dana Lee <dana@harborandvale.com>", "Interview on Friday"),
                                         ("Harbor & Vale", "Harbor & Vale Careers <careers@harborandvale.com>", "Your application to Harbor & Vale"),
                                         ("Harbor & Vale", "Dana Lee <dana@harborvale.com>", "Interview on Friday"),
                                         ("Harbor and Vale", "Dana Lee <dana@harborvale.com>", "Interview on Friday"),
                                         ("Harbor and Vale", "Dana Lee <dana@harborandvale.com>", "Interview on Friday"),
                                         ("Harbor & Vale", "Harbor and Vale <no-reply@us.greenhouse-mail.io>", "Interview on Friday")):
            self.none_applied()
            self.applied(company)
            for shown, _ in self.both((sender, subject, "We would like to interview you. Which day suits you?")):
                self.assertEqual(shown, [(subject, "response")], (company, sender))
                self.assertEqual(mailcheck.open_alerts(self.conn), [])

    def test_the_same_address_for_another_name_is_a_lookalikes(self):
        for company, domain in (("Acme", "acmecorp.com"), ("Acme Corp", "acmecorp.top"), ("Acme Corp", "acmeinc.com"), ("Acme Corp", "acmecorp-jobs.com"),
                                ("Harbor & Vale", "harborandvale.top"), ("Harbor & Vale", "harborandvale-careers.com")):
            with self.subTest(company=company, domain=domain):
                self.none_applied()
                self.applied(company)
                result = self.through_gmail((f"{company} Careers <careers@{domain}>", f"Your interview at {company}", "Come in on Friday."))
                self.assertEqual((result["found"], len(result["alerts"])), ([], 1))

    def test_imap_says_how_many_only_looked_like_the_employers(self):
        self.applied("Larkspur Foods")
        letter = ("Kim Orr <kim@larkspur-foods.com>", "Interview on Friday", "Come in on Friday.")
        result = self.imap(letter)
        self.assertEqual(result["found"], [])
        self.assertIn("Left out: 1 from an address that only looks like the employer's.", mailcheck.summary(result))
        self.assertNotIn("Left out", mailcheck.summary(self.imap(letter)))
        for other in (("Kim <kim@larkspurlane.com>", "Lunch on Friday", "Hi"), ("Larkspur Foods <orders@larkspur-foods.com>", "Your order has shipped", "Hi"),
                      ("Larkspur Foods <no-reply@linkedin.com>", "Larkspur Foods is hiring", "Hi")):
            self.clear()
            self.assertNotIn("Left out", mailcheck.summary(self.imap(other)), other)


class ThroughAHiringSystem(BothWays):
    ORACLE = "ab.fa.sender@workflow.mail.us2.cloud.oracle.com"

    def test_workable_and_oracle_show_where_they_name_the_employer(self):
        self.applied("Brackwater Tools", url="https://apply.workable.com/brackwater-tools/j/AB12/")
        self.applied("Tidewell Labs", url="https://ab.fa.us2.oraclecloud.com/hcmUI/job/7")
        # Oracle's address is its own, by its own pages, so its mail has a mark. Workable's isn't sure, so its mail has none.
        for shown, _ in self.both(("Brackwater Tools <noreply@candidates.workablemail.com>", "Your interview at Brackwater Tools", "We'd like to interview you."),
                                  (f"Tidewell Labs <{self.ORACLE}>", "Your interview at Tidewell Labs", "We'd like to interview you.")):
            self.assertEqual(shown, [("Your interview at Brackwater Tools", ""), ("Your interview at Tidewell Labs", "response")])
            self.assertEqual(mailcheck.open_alerts(self.conn), [])

    def test_neither_address_makes_an_employer(self):
        self.applied("Brackwater Tools", url="https://apply.workable.com/brackwater-tools/j/AB12/", source_key="workable:brackwater-tools")
        self.applied("Oracle", url="https://careers.oracle.com/jobs/1")
        for shown, _ in self.both(("Hiring <brackwater-tools@candidates.workablemail.com>", "Your interview", "Come in on Friday."),
                                  (f"Hiring <{self.ORACLE}>", "Your interview", "Come in on Friday."),
                                  ("Hiring <hr@mail.us2.cloud.example>", "Your interview at Oracle", "Come in on Friday.")):
            self.assertEqual(shown, [])
        for shown, _ in self.both((f"Oracle <{self.ORACLE}>", "Your interview", "Come in on Friday."), ("Jo <jo@oracle.com>", "Hello", "Are you in?")):
            self.assertEqual(len(shown), 2)

    def test_only_oracles_is_trusted(self):
        domain = self.ORACLE.partition("@")[2]
        self.assertTrue(hosts.within(domain, hosts.TRUSTED))
        for other in ("cloud.oracle.com", "mail.us2.cloud.oracle.com", "workflow.mail.cloud.oracle.com", "workflow.mail.us2.cloud.oracle.com.evil.example",
                      "us.greenhouse-jobs.com", "candidates.workablemail.com"):
            with self.subTest(other):
                self.assertFalse(hosts.within(other, hosts.TRUSTED))
        with self.assertRaisesRegex(ValueError, "sends for many employers"):
            interviews.add_person(self.conn, self.applied("Oracle"), {"name": "Jo", "email": self.ORACLE})

    def test_greenhouses_notice_is_no_scam_and_no_reply(self):
        self.applied()
        for shown, result in self.both(("MyGreenhouse <notifications@us.greenhouse-jobs.com>",
                                        "Show recruiters you're really interested with Dream Job", "Pick your dream job.")):
            self.assertEqual((shown, result.get("alerts", [])), ([], []))
            self.assertEqual(mailcheck.open_alerts(self.conn), [])
        for shown, _ in self.both(("Contoso <no-reply@us.greenhouse-jobs.com>", "Your interview at Contoso", "We'd like to interview you.")):
            self.assertEqual(shown, [("Your interview at Contoso", "")])
            self.assertEqual(mailcheck.open_alerts(self.conn), [])
        companies = {"Contoso": {"contoso.com"}}
        asks = mailcheck._item(exported("jobs@greenhouse-jobs.com", "Your interview at Contoso", body="Message me on WhatsApp to begin."))
        fake = mailcheck._item(exported("jobs@greenhouse-careers.com", "Your interview", body="Hello"))
        self.assertTrue(mailcheck.assess(asks, companies), "it earns no trust")
        self.assertTrue(mailcheck.assess(fake, companies))


class FromBeforeYourPress(BothWays):
    """What came before you logged a call, and what a press made by mistake settled."""

    def setUp(self):
        super().setUp()
        self.start = datetime.now(UTC).replace(microsecond=0)
        self.sent = (self.start - timedelta(days=4)).isoformat()

    def letter(self, hours, subject="Details for Tuesday", sender="Kim Orr <kim@northwind.com>", body="It's Tuesday at 10 at 200 Oak St. Bring your ID."):
        return mail(sender, subject, format_datetime(self.start - timedelta(hours=hours)), body=body)

    def waiting(self, **kw):
        job = self.applied("Northwind", title="Driver", applied_at=self.sent, status_changed_at=self.sent, **kw)
        store.log_event(self.conn, job, "applied", "")
        self.conn.execute("UPDATE events SET ts = ?", (self.sent,))
        return job

    def press(self, job, **action):
        return server.apply_action(self.conn, job, action, CFG)

    def test_mail_no_check_had_read_is_said_and_is_no_reply(self):
        job = self.waiting()
        self.press(job, action="heard_back", kind="interview")
        before = dict(store.get_job(self.conn, job)), server.build_state(self.conn, CFG)
        result = self.scan(self.letter(1))
        self.assertEqual((result["found"], self.said(job)), ([], [("came_before", "Details for Tuesday")]))
        self.assertIn("0 possible replies. Left out: 1 from before your last update.", mailcheck.summary(result))
        self.assertNotIn("Left out", mailcheck.summary(self.scan(self.letter(1))))
        self.assertEqual(len(self.said(job)), 1)
        after = dict(store.get_job(self.conn, job)), server.build_state(self.conn, CFG)
        self.assertEqual(after[0], before[0])
        for key in ("stats", "orders"):
            self.assertEqual(after[1][key], before[1][key])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM reply_mail").fetchone()[0], 0, "its text isn't kept")
        event = next(event for event in server.job_detail(self.conn, job, CFG)["events"] if event["kind"] == "came_before")
        self.assertEqual(event["label"], "Came before you logged this")
        self.assertRegex(event["detail"], r"\AFrom Kim Orr <kim@northwind.com> \| Subject: Details for Tuesday \| Date: [\d-]+ [\d:]+ UTC\Z")

    def test_gmail_says_the_same_once(self):
        job = self.waiting()
        self.press(job, action="heard_back", kind="interview")
        letter = exported("kim@northwind.com", "Details for Tuesday", date=(self.start - timedelta(hours=1)).isoformat(), body="It's Tuesday at 10.")
        self.prompts = []
        for count in (1, 0):
            result = MailBase.scan(self, letter)
            self.assertEqual(result["not_shown"].get(inbox.BEFORE, 0), count)
        self.assertEqual(len(self.said(job)), 1)

    def test_what_a_check_had_read_and_what_came_before_you_applied_get_no_line(self):
        job = self.waiting()
        self.scan(self.letter(2, "Read already"))
        self.assertEqual(len(self.replies(job)), 1)
        self.press(job, action="heard_back", kind="interview")
        result = self.scan(self.letter(2, "Read already"), self.letter(24 * 9, "Before you applied"))
        self.assertEqual((self.said(job), result["not_shown"]), ([], {}))

    def test_a_receipt_from_before_the_press_is_a_receipt(self):
        job = self.waiting()
        self.press(job, action="heard_back", kind="interview")
        self.scan(self.letter(24 * 3.5, "Your application", "Northwind <no-reply@northwind.com>", "We received your application."))
        self.assertEqual(self.said(job), [("read_as_receipt", "Your application")])

    def test_a_check_after_days_without_one_still_says_it(self):
        job = self.waiting()
        self.press(job, action="heard_back", kind="interview")
        self.scan(self.letter(60))
        self.assertEqual(len(self.said(job)), 1)

    def test_a_second_applications_receipt_is_said_on_the_second(self):
        old = self.waiting()
        now = self.start.isoformat()
        new = self.applied("Northwind", title="Loader", applied_at=now, status_changed_at=now)
        self.scan(self.letter(0, "Your application", "Northwind <no-reply@northwind.com>", "We received your application."))
        self.assertEqual((self.said(old), self.said(new)), ([], [("read_as_receipt", "Your application")]))

    def test_back_a_stage_gives_back_what_the_mistake_settled(self):
        job = self.waiting()
        self.scan(self.letter(3, "Interview on Friday"))
        self.press(job, action="heard_back", kind="interview")
        self.assertNotIn(job, store.possible_replies(self.conn))
        self.scan(self.letter(3, "Interview on Friday"), self.letter(1, "Where to park"))
        self.assertEqual(self.said(job), [("came_before", "Where to park")])
        self.press(job, action="back_a_stage")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")
        self.assertEqual(store.possible_replies(self.conn)[job]["count"], 1)
        self.scan(self.letter(3, "Interview on Friday"), self.letter(1, "Where to park"))
        self.assertEqual(store.possible_replies(self.conn)[job]["count"], 2)
        self.assertEqual(self.said(job), [], "it's a possible reply now")
        orders = [item for item in server.build_state(self.conn, CFG)["orders"] if item["kind"] == "Possible reply"]
        self.assertEqual(len(orders), 2)

    def test_back_a_stage_leaves_settled_what_an_earlier_press_settled(self):
        job = self.waiting()
        self.scan(self.letter(5, "First"))
        self.press(job, action="heard_back", kind="reply")
        self.conn.execute("UPDATE jobs SET status_changed_at = ? WHERE id = ?", ((self.start - timedelta(hours=4)).isoformat(), job))
        self.conn.execute("UPDATE events SET ts = ? WHERE kind = 'responded'", ((self.start - timedelta(hours=4)).isoformat(),))
        self.scan(self.letter(5, "First"), self.letter(2, "Second"))
        self.press(job, action="heard_back", kind="interview")
        self.press(job, action="heard_back", kind="offer")
        self.assertNotIn(job, store.possible_replies(self.conn))
        self.press(job, action="back_a_stage")
        self.assertNotIn(job, store.possible_replies(self.conn), "the interview you logged still stands")
        self.press(job, action="back_a_stage")
        self.assertEqual([inbox.subject_of(one["detail"]) for one in store.possible_replies(self.conn)[job]["waiting"]], ["Second"])
        self.press(job, action="heard_back", kind="interview")
        self.assertNotIn(job, store.possible_replies(self.conn), "a new press settles it again")

    def test_gmail_reads_back_to_what_the_mistake_left_out(self):
        job = self.waiting()
        self.press(job, action="heard_back", kind="interview")
        self.scan(self.letter(60, "Interview on Friday"))
        self.press(job, action="back_a_stage")
        self.assertEqual(store.mail_read_back(self.conn), store.local_day((self.start - timedelta(hours=60)).isoformat()))

    def test_an_older_version_shows_the_lines_as_plain_events(self):
        self.assertEqual([words.event_name(kind) for kind in (store.READ_AS_RECEIPT, store.CAME_BEFORE)], ["Read as a receipt", "Came before you logged this"])
        # One that doesn't know them makes their names of the kinds themselves.
        self.assertEqual([kind.replace("_", " ").capitalize() for kind in (store.READ_AS_RECEIPT, store.CAME_BEFORE)], ["Read as receipt", "Came before"])


class TheCheckItself(BothWays):
    def test_the_board_checks_imap_read_counts_a_lookalike(self):
        self.applied("Larkspur Foods")
        seen = {}
        with mock.patch.object(inbox, "run", lambda conn, cfg, **kw: seen.update(kw) or {"state": "ok", "found": []}):
            mailcheck.check(self.conn, {})
        message = inbox.Message("", "kim", "larkspur-foods.com", "Interview on Friday", datetime(2026, 11, 6, 16, tzinfo=UTC))
        self.assertTrue(seen["lookalike"](message, inbox.tracked_jobs(self.conn)))

    def test_a_partial_check_says_what_it_left_out_too(self):
        self.assertEqual(mailcheck.summary({"state": "error", "found": [], "not_shown": {"receipts": 2}}),
                         "Some mail couldn't be read: see the Sources tab. Left out: 2 receipts.")

    def test_a_damaged_list_of_what_was_left_out_is_started_again(self):
        self.applied()
        for damaged in ("{", "7", '{"a": 1}', "[3]"):
            store.set_meta(self.conn, mailcheck.LEFT_OUT_META, damaged)
            self.assertEqual(self.through_gmail(("Contoso <orders@contoso.com>", "Your order has shipped", "Hi"))["not_shown"], {"orders": 1})
            self.assertEqual(len(json.loads(store.get_meta(self.conn, mailcheck.LEFT_OUT_META))), 1)
