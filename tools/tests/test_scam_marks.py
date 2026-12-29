"""Possible scam: a mark with the sentence that earned it, which never leaves a posting out. What a watched board's own
postings get, and what a text pasted in gets."""
import unittest

from support import ClaudeRun, OnThePage, assert_linear, settled

from pyrite import daily, discover, pipeline, quality, server
from test_coming_back import SETTINGS, TEXT, TITLE, Boards

# Employers' own notices of recruitment fraud, one to a board. Pyrite can't tell the first eight from a scam's asking.
MARKED = {
    "Please be aware that scammers may ask candidates to pay a processing fee or buy equipment.": "",
    "Scammers posing as our recruiters may ask you to pay an application fee. We never do.": "Scammers posing as our recruiters may ask you to pay an application fee.",
    "We are aware of individuals impersonating our recruiters who conduct interviews via WhatsApp and send you a check.": "",
    "Fraud alert: fake recruiters are using our name to conduct interviews over WhatsApp.": "",
    "Any request to pay an application fee is fraudulent.": "",
    "If you are asked to pay a processing fee, it is a scam. Contact us at jobs@contoso.example.": "If you are asked to pay a processing fee, it is a scam.",
    "Offers that require you to pay a registration fee are not from us.": "",
    "Be cautious of anyone who asks you to pay a training fee.": "",
}
CLEAR = ("If anyone claiming to be from Fabrikam asks you to pay a processing fee, please report it.",
         "Beware of scams. Fraudulent recruiters may conduct interviews over Telegram.")
# Two plain scams, as someone would paste them in.
CLERK = ("Work from home, $38 per hour, no experience needed. Kindly contact the HR department via WhatsApp at +1 555 0100. "
         "There is a one-time $50 registration fee, paid by Zelle.")
OFFICE = ("You will be sent a cashier's check. Deposit it and forward the balance to our vendor by Zelle. "
          "Text the hiring manager on WhatsApp to apply.")


class Pasted(unittest.TestCase):
    """What a text you paste in is marked for: the words the mail check knows, unless they're the job's own work."""
    ASKS = (CLERK, OFFICE, "Interviews are held on Telegram.", "Message Dana on Telegram @dana.", "WhatsApp: +1 555 0100", "Text us on Signal to apply.",
            "Send $40 by Cash App for your background check.", "A training fee applies.", "We will mail you a check to buy your equipment.",
            "Buy gift cards and send us the codes.", "Your first week is paid in bitcoin.", "Pay for your starter kit by Zelle.",
            "Kindly add our manager on WhatsApp to manage customer accounts.")
    WORK = ("We never ask for a fee.", "We will never ask you for a registration fee or to pay by Zelle.", "There is no application fee.",
            "The application fee is waived.", "We do not interview over WhatsApp or Telegram.",
            "Process accounts payable checks and deposit checks daily.", "Accounts payable clerk: issue cashier's checks and wire transfers to vendors.",
            "Deposit checks at the bank and reconcile the ledger.", "Tellers sell gift cards, cashier's checks and money orders.",
            "Sell gift cards at the register.", "Prepare registration fee invoices for clients.", "Purchase office supplies and equipment.",
            "Purchase laptops for new hires.", "Answer customers on WhatsApp and Telegram.", "Familiarity with the WhatsApp Business API.",
            "Slack, Teams and WhatsApp integrations.", "Experience with Zelle, Venmo and Cash App payments.", "We build crypto wallets for bitcoin.")

    def test_a_scams_asking_is_marked_and_quoted(self):
        for text in self.ASKS:
            with self.subTest(text):
                self.assertTrue(quality.scam_signs(text))
                self.assertIn(quality.scam_sentence(text), text)
                self.assertNotEqual(quality.scam_sentence(text), "")

    def test_the_jobs_own_work_and_a_promise_never_to_ask_are_not(self):
        for text in self.WORK:
            with self.subTest(text):
                self.assertEqual((quality.scam_signs(text), quality.scam_sentence(text)), ((), ""))
        self.assertEqual(quality.scam_signs(" ".join(self.WORK)), ())

    def test_a_board_you_watch_is_not_held_to_the_mail_checks_words(self):
        self.assertEqual(quality.scam_signs("Your first week is paid in bitcoin.", watched=True), ())

    def test_a_long_text_is_read_quickly(self):
        for line in ("Experience with WhatsApp ", "Buy equipment ", "never a registration fee ", "Process wire transfers for customers, ", "Zelle is not "):
            with self.subTest(line):
                assert_linear(self, lambda count, line=line: quality.scam_signs.__wrapped__(line * count), 1000)


class OnABoardYouWatch(Boards):
    def setUp(self):
        super().setUp()
        self.notices = {str(number): notice for number, notice in enumerate((*MARKED, *CLEAR), 1)}

    def test_every_notice_comes_in_and_the_ones_that_cannot_be_told_are_marked_with_their_sentence(self):
        found = [self.posting(sid, title=f"{TITLE} {sid}", text=f"{TEXT}. {notice} Benefits.") for sid, notice in self.notices.items()]
        stats = self.check(*found)
        self.assertEqual((stats["new"], sum(stats["rejected"].values()), discover.left_out_for_wording(self.conn, SETTINGS)), (10, 1, []))
        jobs = {job["id"]: job for job in server.build_state(self.conn, SETTINGS)["jobs"]}
        ids = {row["source_id"]: row["id"] for row in self.conn.execute("SELECT id, source_id FROM jobs")}
        for sid, notice in self.notices.items():
            with self.subTest(notice):
                job = jobs[ids[sid]]
                self.assertEqual((bool(job["scam_signs"]), job["scam_said"]), (notice in MARKED, (MARKED[notice] or notice) if notice in MARKED else ""))
        self.assertEqual(discover.rescore(self.conn, SETTINGS)["dropped"], 0)

    def test_a_run_judges_a_marked_one_and_tailors_it_only_when_you_ask(self):
        self.check(self.posting(text=f"{TEXT}. {next(iter(MARKED))}"))
        judged, = pipeline.queue(self.conn, SETTINGS)["to_triage"]
        self.assertIn("- Scam signs: Asks you to pay a fee\n", daily.markings(judged, SETTINGS))
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong'")
        self.assertEqual(pipeline.queue(self.conn, SETTINGS)["to_tailor"], [])
        self.conn.execute("UPDATE jobs SET priority = 1")
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, SETTINGS)["to_tailor"]], [1])


class OnThePageToo(OnThePage, ClaudeRun):
    def setUp(self):
        super().setUp()
        self.pasted = [self.add(source_key="manual", source_id=f"m{n}", company="Halcyon Supply", title=title, location="Remote - US", description=text,
                                location_kind="remote", score=60)
                       for n, (title, text) in enumerate((("Data Entry Clerk", CLERK), ("Office Assistant", OFFICE), ("Bookkeeper", "Deposit checks daily. " + TEXT)))]
        self.conn.commit()

    def test_both_are_marked_wherever_they_show_and_the_run_is_told(self):
        def look(page, _dialogs):
            settled(page)
            rows = page.locator("#radar tbody tr").all_inner_texts()
            titles = page.locator("#radar tbody .pill", has_text="Possible scam").evaluate_all("all => all.map((pill) => pill.title)")
            page.evaluate("""() => { const show = document.getElementById("radar-show"); show.value = "no-ghost"; show.dispatchEvent(new Event("input", { bubbles: true })); }""")
            settled(page)
            real = page.inner_text("#radar tbody")
            panel = []
            for number in self.pasted[1:]:
                page.evaluate("(number) => openJob(number)", number)
                page.wait_for_function("(number) => document.querySelector('#drawer .drawer-title').textContent.includes(`Job ${number}`)", arg=number)
                panel.append("Text the hiring manager on WhatsApp to apply." in page.inner_text("#drawer"))
            self.assertEqual(panel, [True, False])  # On its first tab, where To do's item opens it.
            return rows, titles, real

        rows, titles, real = self.on_page(look, "#radar")
        self.assertEqual(sum("Possible scam" in row for row in rows), 2, rows)
        self.assertTrue(any("“Kindly contact the HR department via WhatsApp at +1 555 0100.”" in title for title in titles), titles)
        self.assertIn("Bookkeeper", real)
        self.assertNotIn("Data Entry Clerk", real)
        self.assertNotIn("Office Assistant", real)
        state = server.build_state(self.conn, SETTINGS)
        told = {order["job_id"]: order["detail"] for order in state["orders"] if order["kind"] == "Possible scam"}
        self.assertEqual(sorted(told), self.pasted[:2])
        self.assertIn("“Text the hiring manager on WhatsApp to apply.”", told[self.pasted[1]])
        for job in state["jobs"]:
            if job["id"] in self.pasted[:2]:
                self.assertIn("Wants you to talk over a chat app", daily.markings(job, SETTINGS))
                self.assertEqual((job["status"], job["score"]), ("new", 60))
