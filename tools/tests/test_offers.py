"""Offers: the terms you write down, taking one, and wrapping up the search it ends."""
import json
import re
import sqlite3
import threading
import unittest
import unittest.mock as mock
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from support import CFG, Base, answered

from pyrite import demo, offers, outcomes, pagestate, server, store, worksearch

TERMS = {"base": "158,000", "per": "year", "bonus": "10% annual target", "equity": "None", "start": "2027-01-05", "answer_by": "2026-12-14"}


class Clean(unittest.TestCase):
    """What the Offer page sends is checked before it's kept: nothing is stored some other way than it was given."""

    def test_terms_are_kept_as_given_without_the_empty_ones(self):
        self.assertEqual(offers.clean({**TERMS, "bonus": "  10%   annual  target "}, "USD"),
                         {"base": 158000, "per": "year", "currency": "USD", "bonus": "10% annual target", "equity": "None",
                          "start": "2027-01-05", "answer_by": "2026-12-14"})
        self.assertEqual(offers.clean({"base": "$158k", "currency": "cad"}, "USD"), {"base": 158000, "per": "year", "currency": "CAD"})
        for typed, base in (("98,500", 98500), ("$1,158,000.50", 1158000.5), ("12,50,000", 1250000), ("158000", 158000), ("98.5k", 98500)):
            with self.subTest(typed=typed):
                self.assertEqual((offers.clean({"base": typed}, "USD") or {})["base"], base)
        self.assertEqual(offers.clean({"base": 76.5, "per": "hour"}, "EUR"), {"base": 76.5, "per": "hour", "currency": "EUR"})
        # A period with no base says nothing.
        self.assertEqual(offers.clean({"equity": "4,000 RSUs", "per": "hour"}, "USD"), {"equity": "4,000 RSUs"})
        self.assertIsNone(offers.clean({key: "" for key in TERMS}, "USD"))
        self.assertIsNone(offers.clean({}, "USD"))

    def test_anything_that_cant_be_kept_as_it_is_is_refused(self):
        for raw, said in (
            ({"base": "75"}, "looks like an hourly rate"),
            ({"base": "about 150"}, "isn't a number"),
            *(({"base": typed, "per": per}, "isn't a number") for typed in ("98,50", "9,85", "158,00", "1,5", ",158", "158,000,") for per in ("year", "hour")),
            ({"base": -5}, "positive"),
            ({"base": 0}, "positive"),
            ({"base": True}, "should be a number"),
            ({"base": float("inf")}, "positive"),
            ({"base": 150000, "per": "week"}, "by the year or by the hour"),
            ({"base": 150000, "currency": "dollars"}, "three-letter code"),
            ({"start": "2027-02-30"}, "isn't a day on the calendar"),
            ({"answer_by": "12/14/2026"}, "Give it as YYYY-MM-DD"),
            ({"answer_by": "20261214"}, "Give it as YYYY-MM-DD"),
            ({"bonus": "x" * 121}, "at most 120 characters"),
            ({"equity": 4000}, "should be text"),
            ({"salary": "150000"}, "no field called 'salary'"),
        ):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, re.escape(said)):
                offers.clean(raw, "USD")
        with self.assertRaisesRegex(ValueError, "set of fields"):
            offers.clean(["base", 150000], "USD")

    def test_a_year_and_a_line(self):
        self.assertEqual(offers.yearly({"base": 82, "per": "hour"}), 82 * 2080)
        self.assertEqual(offers.yearly({"base": 158000, "per": "year"}), 158000)
        self.assertIsNone(offers.yearly({"bonus": "10%"}))
        self.assertIsNone(offers.yearly(None))
        self.assertEqual(offers.summary(offers.clean(TERMS, "USD")),
                         "Base $158,000 a year; bonus 10% annual target; equity None; starting Jan 5, 2027; answer by Dec 14, 2026.")
        self.assertEqual(offers.summary({"base": 82.5, "per": "hour", "currency": "CAD"}), "Base CAD 82.50 an hour.")
        self.assertEqual(offers.summary(None), "Cleared the offer's terms.")


class Offered(Base):
    def offer(self, **kw):
        job = self.add(**kw)
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "offer")
        return job

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)

    def shown(self, job):
        return next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)


class Terms(Offered):
    def test_terms_are_kept_with_the_job_and_logged_in_its_timeline(self):
        job = self.offer()
        self.act(job, action="offer_terms", terms=TERMS)
        self.assertEqual(self.shown(job)["offer_terms"]["base"], 158000)
        self.assertEqual(server.job_detail(self.conn, job, CFG)["offer_terms"]["answer_by"], "2026-12-14")
        logged = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'offer_terms'", (job,)).fetchone()[0]
        self.assertTrue(logged.startswith("Base $158,000 a year;"))
        # Saving nothing clears them.
        self.act(job, action="offer_terms", terms={})
        self.assertIsNone(self.shown(job)["offer_terms"])

    def test_only_an_offer_or_the_one_you_took_has_terms(self):
        job = self.add()
        store.set_status(self.conn, job, "interviewing")
        with self.assertRaisesRegex(ValueError, "Log the offer first"):
            self.act(job, action="offer_terms", terms=TERMS)
        store.set_status(self.conn, job, "offer")
        store.set_status(self.conn, job, "accepted")
        self.act(job, action="offer_terms", terms=TERMS)  # What you agreed can still be written down.
        self.assertEqual(self.shown(job)["offer_terms"]["bonus"], "10% annual target")

    def test_the_answer_by_date_is_the_next_step_unless_you_set_your_own(self):
        job = self.offer()
        self.act(job, action="offer_terms", terms=TERMS)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["next_action"], row["next_action_date"]), (offers.ANSWER_STEP, "2026-12-14"))
        # A later date moves it, and taking the date away takes the step with it.
        self.act(job, action="offer_terms", terms={**TERMS, "answer_by": "2026-12-18"})
        self.assertEqual(store.get_job(self.conn, job)["next_action_date"], "2026-12-18")
        self.act(job, action="offer_terms", terms={**TERMS, "answer_by": ""})
        row = store.get_job(self.conn, job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("", None))
        # A step of your own stays as you set it.
        self.act(job, action="next_action", text="Ask for a higher base", date="2026-12-10")
        self.act(job, action="offer_terms", terms=TERMS)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Ask for a higher base", "2026-12-10"))

    def test_terms_that_cant_be_read_count_as_none(self):
        job = self.offer()
        self.conn.execute("UPDATE jobs SET offer_terms = 'not json' WHERE id = ?", (job,))
        self.assertIsNone(self.shown(job)["offer_terms"])
        self.assertIsNone(offers.read(store.get_job(self.conn, job)))
        self.act(job, action="offer_terms", terms=TERMS)  # Writing them again replaces them.
        self.assertEqual(offers.read(store.get_job(self.conn, job))["start"], "2027-01-05")

    def test_an_older_database_gains_the_column(self):
        path = Path(self.tmp.name) / "old.db"
        store.connect(path).close()
        old = sqlite3.connect(path)
        old.execute("ALTER TABLE jobs DROP COLUMN offer_terms")
        old.execute("PRAGMA user_version = 0")
        old.commit()
        old.close()
        conn = store.connect(path)
        try:
            self.assertIn("offer_terms", {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")})
        finally:
            conn.close()


class Accepting(Offered):
    def test_only_an_offer_can_be_accepted(self):
        job = self.add()
        store.set_status(self.conn, job, "interviewing")
        with self.assertRaisesRegex(ValueError, "Only an offer can be accepted"):
            self.act(job, action="accept")
        # Nor from the status action, which sets only what the panel's own buttons set.
        with self.assertRaisesRegex(ValueError, "can't be set from the dashboard"):
            self.act(job, action="status", status="accepted")

    def test_accepting_closes_the_offer_and_no_other_job(self):
        job = self.offer()
        other = self.add(source_id="2")
        store.set_status(self.conn, other, "applied")
        self.act(job, action="next_action", text=offers.ANSWER_STEP, date="2026-12-14")
        self.act(job, action="accept", note="Start Jan 5.")
        row = store.get_job(self.conn, job)
        self.assertEqual(row["status"], "accepted")
        self.assertTrue(row["closed_out_at"] and row["offer_at"])
        self.assertEqual((row["next_action"], row["next_action_date"]), ("", None))
        self.assertEqual(store.get_job(self.conn, other)["status"], "applied")
        state = server.build_state(self.conn, CFG)
        self.assertEqual(state["taken"], job)
        self.assertIn({"label": "accepted", "count": 1}, state["closed"])
        self.assertEqual((state["stats"]["offers"], state["stats"]["accepted"]), (1, 1))
        self.assertEqual(self.shown(job)["closing_note"], "Start Jan 5.")
        self.assertIn(job, {j["id"] for j in state["jobs"] if j["status"] in pagestate.CLOSED_STATUSES})

    def test_reopening_puts_it_back_at_offer_with_its_answer_step(self):
        job = self.offer()
        self.act(job, action="offer_terms", terms=TERMS)
        self.act(job, action="accept")
        self.act(job, action="reopen")
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["closed_out_at"]), ("offer", None))
        self.assertEqual((row["next_action"], row["next_action_date"]), (offers.ANSWER_STEP, "2026-12-14"))
        self.assertIsNone(server.build_state(self.conn, CFG)["taken"])

    def test_one_that_closed_as_an_offer_reopens_at_offer(self):
        """Declined, or withdrawn by its employer, it went back to Waiting to hear (#908)."""
        for number, status in enumerate(("withdrawn", "rejected", "ghosted")):
            with self.subTest(status):
                job = self.offer(source_id=f"closed-{number}")
                self.act(job, action="offer_terms", terms=TERMS)
                store.set_status(self.conn, job, status)
                self.act(job, action="reopen")
                row = store.get_job(self.conn, job)
                self.assertEqual((row["status"], row["next_action"], row["next_action_date"]), ("offer", offers.ANSWER_STEP, "2026-12-14"))

    def test_one_that_was_no_offer_when_it_closed_reopens_to_waiting(self):
        job = self.offer()
        self.act(job, action="back_a_stage")
        self.act(job, action="status", status="withdrawn")
        self.act(job, action="reopen")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_set_by_hand_it_still_counts_as_an_offer_heard_back(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "accepted")  # As `pyrite status <id> accepted` does.
        row = store.get_job(self.conn, job)
        self.assertTrue(row["offer_at"] and row["response_at"] and row["closed_out_at"])

    def test_the_rest_of_pyrite_reads_it_as_the_offer_you_took(self):
        job = self.offer(app_folder="", company="Initech")
        self.act(job, action="accept")
        found = [entry for entry in worksearch._from_jobs(self.conn) if entry["job_id"] == job]
        self.assertEqual({entry["result"] for entry in found}, {"Hired"})
        heard = outcomes.history(self.conn, Path(self.tmp.name), date.today())
        self.assertEqual([(entry["company"], entry["answer"]) for entry in heard], [("Initech", "interview")])


    def test_a_second_offer_cant_be_taken_while_one_stands(self):
        first = self.offer(company="Initech")
        second = self.offer(source_id="2", company="Globex")
        self.act(first, action="accept")
        with self.assertRaisesRegex(ValueError, "already took the offer from Initech"):
            self.act(second, action="accept")
        self.assertEqual(store.get_job(self.conn, second)["status"], "offer")
        self.assertEqual(server.build_state(self.conn, CFG)["taken"], first)
        # Reopened, the first no longer stands, so the second can be taken.
        self.act(first, action="reopen")
        self.act(second, action="accept")
        self.assertEqual(server.build_state(self.conn, CFG)["taken"], second)

    def test_an_offer_taken_in_an_earlier_search_doesnt_stop_a_new_one(self):
        old = self.offer(company="Initech")
        self.act(old, action="accept")
        self.conn.execute("UPDATE jobs SET status_changed_at = '2020-01-01T00:00:00+00:00', closed_out_at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (old,))
        new = self.offer(source_id="2", company="Globex")
        self.act(new, action="accept")
        self.assertEqual(store.get_job(self.conn, new)["status"], "accepted")


class MailAfterwards(Offered):
    """Mail from the employer whose offer you took (#951)."""
    LINE = "From Dana Okafor <dana@contoso.com> | Subject: Your offer | Date: 2026-12-10 16:30:00 UTC"

    def taken(self, start=None):
        job = self.offer(company="Contoso", title="Controls Engineer")
        self.act(job, action="accept")
        if start is not None:
            self.act(job, action="offer_terms", terms={"start": (date.today() + timedelta(days=start)).isoformat()})
        store.log_event(self.conn, job, store.REPLY_DETECTED, self.LINE)
        return job

    def seen(self, job):
        """Whether the job shows it, and whether To do lists it."""
        state = server.build_state(self.conn, CFG)
        shown = next(one for one in state["jobs"] if one["id"] == job)["possible_reply"]
        panel = server.job_detail(self.conn, job, CFG)["possible_reply"]
        self.assertEqual(bool(shown), bool(panel))
        return bool(shown), any(order["kind"] == "Possible reply" for order in state["orders"])

    def test_it_leaves_to_do_after_the_first_day_and_the_job_30_days_after_it(self):
        for start, expected in ((None, (True, True)), (5, (True, True)), (0, (True, True)), (-1, (True, False)), (-30, (True, False)), (-31, (False, False))):
            with self.subTest(start=start):
                job = self.taken(start)
                self.assertEqual(self.seen(job), expected)
                self.act(job, action="reopen")
                self.conn.execute("DELETE FROM events")
                self.conn.execute("DELETE FROM jobs")

    def test_an_email_that_may_be_about_another_job_stays_on_to_do_for_it(self):
        job = self.taken(-10)
        other = self.add(company="Contoso", title="Test Technician", source_id="2")
        store.set_status(self.conn, other, "applied")
        store.log_event(self.conn, other, store.REPLY_DETECTED, self.LINE)
        self.assertEqual(self.seen(job), (True, True))

    def test_logging_a_reply_never_takes_the_acceptance_back(self):
        job = self.taken()
        for kind in server.HEARD_BACK:
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "You took this offer"):
                self.act(job, action="heard_back", kind=kind, reply=self.LINE)
        self.assertEqual(store.get_job(self.conn, job)["status"], "accepted")
        self.act(job, action="dismiss_reply", reply=self.LINE)
        self.assertEqual((store.get_job(self.conn, job)["status"], self.seen(job)), ("accepted", (False, False)))


class WrapUp(Offered):
    def setUp(self):
        super().setUp()
        self.taken = self.offer(company="Wonka")
        self.jobs = {}
        for at, status in enumerate(("applied", "responded", "interviewing", "offer", "shortlisted", "needs_fix", "ready", "new", "rejected"), 2):
            self.jobs[status] = job = self.add(source_id=str(at), company=f"Co {status}")
            if status in offers.IN_PLAY or status == "rejected":
                store.set_status(self.conn, job, "applied")
            store.set_status(self.conn, job, status)
        self.act(self.taken, action="accept")

    def status(self, job):
        return store.get_job(self.conn, job)["status"]

    def test_the_applications_in_play_are_withdrawn_with_a_note_naming_the_offer(self):
        self.act(self.taken, action="wrap_up", which="applications")
        for status, job in self.jobs.items():
            with self.subTest(status=status):
                self.assertEqual(self.status(job), "withdrawn" if status in offers.IN_PLAY else status)
        notes = {j["id"]: j["closing_note"] for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(notes[self.jobs["interviewing"]], "Took the offer from Wonka.")
        self.assertEqual(self.status(self.taken), "accepted")

    def test_the_drafts_are_passed_on_and_each_can_be_put_back(self):
        closed = offers.wrap_up(self.conn, self.taken, "drafts")
        self.assertEqual(closed, 3)
        for status in offers.UNSENT:
            with self.subTest(status=status):
                self.assertEqual(self.status(self.jobs[status]), "passed")
                self.assertTrue(server.job_detail(self.conn, self.jobs[status], CFG)["can_unpass"])
        self.assertEqual((self.status(self.jobs["new"]), self.status(self.jobs["applied"])), ("new", "applied"))
        self.act(self.jobs["ready"], action="unpass")
        self.assertEqual(self.status(self.jobs["ready"]), "ready")

    def test_only_after_taking_an_offer(self):
        with self.assertRaisesRegex(ValueError, "isn't taken"):
            self.act(self.jobs["offer"], action="wrap_up", which="applications")
        with self.assertRaisesRegex(ValueError, "still in play, or the drafts"):
            self.act(self.taken, action="wrap_up", which="everything")

    def test_the_to_do_list_says_whats_left_until_its_done(self):
        def wrap():
            return [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Wrap up"]

        [order] = wrap()
        self.assertEqual((order["tab"], order["job_id"], order["text"]), ("pipeline/offer", None, "You took the offer from Wonka"))
        self.assertEqual(order["detail"], "4 applications are still in play and 3 drafts haven't been sent. Tell each employer you're "
                                          "withdrawing, then record it on the Offer page.")
        self.act(self.taken, action="wrap_up", which="applications")
        self.assertEqual(wrap()[0]["detail"], "3 drafts haven't been sent. Pass on them on the Offer page.")
        self.act(self.taken, action="wrap_up", which="drafts")
        self.assertEqual(wrap(), [])
        self.assertIn("Wrap up", pagestate.INBOX_CAUSES)

    def test_wrapping_up_starts_with_mail_that_may_take_the_offer_back(self):
        store.log_event(self.conn, self.taken, store.REPLY_DETECTED, "From HR <hr@wonka.com> | Subject: Your offer | Date: 2026-12-10 16:30:00 UTC")
        said = [order["detail"] for order in server.build_state(self.conn, CFG)["orders"] if order["kind"] == "Wrap up"]
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("Read the mail from Wonka first. 4 applications are still in play"), said)

    def test_the_offer_stands_until_you_apply_somewhere_again(self):
        # The applications from before it was taken don't count, however close: they were part of the search it ended.
        self.assertEqual(server.build_state(self.conn, CFG)["taken"], self.taken)
        self.conn.execute("UPDATE jobs SET applied_at = '2999-01-01T00:00:00+00:00' WHERE id = ?", (self.jobs["applied"],))
        state = server.build_state(self.conn, CFG)
        self.assertIsNone(state["taken"])
        self.assertEqual([o for o in state["orders"] if o["kind"] == "Wrap up"], [])


class Shown(unittest.TestCase):
    """The page names the new status everywhere a status is named."""

    def test_every_closed_status_has_a_label_a_filter_and_an_icon(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        labels = set(re.findall(r"(\w+): \"", re.search(r"const CLOSED_LABELS = \{(.*?)\};", script, re.S).group(1)))
        icons = set(re.findall(r"(\w+): \"", re.search(r"const STAGE_ICONS = \{(.*?)\};", script, re.S).group(1)))
        page = (server.STATIC / "index.html").read_text(encoding="utf-8")
        filters = set(re.findall(r'<option value="(\w+)">', re.search(r'<select id="archive-outcome".*?</select>', page, re.S).group(0)))
        self.assertEqual(labels, set(pagestate.CLOSED_STATUSES))
        # Two aren't statuses: a reason for being passed on, and a rejection that came with encouragement.
        self.assertEqual(filters, {*pagestate.CLOSED_STATUSES, "left_out", "encouraged"})
        self.assertEqual(icons, set(store.STATUSES))


class Demo(Base):
    def test_the_demo_offer_has_its_terms_written_down(self):
        demo.load(self.conn, CFG)
        row = self.conn.execute("SELECT * FROM jobs WHERE company = 'Wonka Industries'").fetchone()
        terms = offers.read(row)
        self.assertEqual((row["status"], terms["base"], terms["per"]), ("offer", 158000, "year"))
        self.assertEqual(terms["answer_by"], row["next_action_date"])
        self.assertEqual(offers.clean(terms, "USD"), terms)  # The page could have saved them as they are.


# What the Offer page shows: its cards, the terms table's columns and rows, and what the lede says.
OFFER_SHOWN = """() => ({
  cards: [...document.querySelectorAll("#stage-page .offer-card")].map((c) => c.querySelector(".offer-co").textContent),
  columns: [...document.querySelectorAll("#stage-page .offer-compare thead th")].map((th) => th.querySelector(".offer-co").textContent),
  rows: [...document.querySelectorAll("#stage-page .offer-compare tbody th")].map((th) => th.textContent),
  lede: document.querySelector("#stage-page .stage-lede").textContent,
  sections: [...document.querySelectorAll("#stage-page .stage-section > h3")].map((h) => h.textContent),
  wider: document.documentElement.scrollWidth - window.innerWidth,
})"""


class OfferPage(Base):
    """The Offer page in a browser, on the demo: two offers compared, then one taken and the search wrapped up."""

    def browse(self, look):
        """`look(browser, base)` against the dashboard serving this test's database, as it stands."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        quiet = mock.patch.object(server, "update_state", return_value={"available": False, "off": True})
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), quiet, answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    return look(browser, f"http://127.0.0.1:{httpd.server_address[1]}")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def id_of(self, company):
        return self.conn.execute("SELECT id FROM jobs WHERE company = ?", (company,)).fetchone()[0]

    def test_the_panel_offers_no_accept_while_another_offer_stands(self):
        demo.load(self.conn, CFG)

        def look(browser, base):
            page = browser.new_page()
            page.goto(f"{base}/")
            page.wait_for_selector("#orders li")
            return page.evaluate("""() => {
                const shown = (taken) => { state.taken = taken; return actionButtons({ id: 2, status: "offer", company: "Globex" }, h("input")).map((b) => b.textContent); };
                return [shown(null), shown(2), shown(1)];
            }""")

        free, own, other = self.browse(look)
        self.assertEqual((free, own), (["Accept", "Withdraw or decline"],) * 2)
        self.assertEqual(other, ["Withdraw or decline"])

    def test_without_your_own_pay_the_move_says_where_to_set_it(self):
        demo.load(self.conn, CFG)

        def look(browser, base):
            page = browser.new_page()
            page.goto(f"{base}/")
            page.wait_for_selector("#orders li")
            return page.evaluate("""() => [null, 100000].map((pay) => {
                const points = [{ label: "Low", change: null }, { label: "High", change: null }].map((p) => pay ? { ...p, change: 0.1 } : p);
                const block = offerMoving({ location_kind: "far" }, { relocation: { summary: "Worth $90k at home.", home: { pay }, views: [{ points }] } });
                return [block.querySelectorAll("button").length, block.textContent.includes("Against your own pay")];
            })""")

        self.assertEqual(self.browse(look), [[1, False], [0, True]])

    def test_withdrawing_from_all_says_how_many_have_mail_not_read(self):
        asked = []
        self.add(company="Wonka", source_id="w", status="accepted", applied_at=store.now(), closed_out_at=store.now())
        jobs = {status: self.add(company=f"Co {status}", source_id=status, status=status, applied_at=store.now())
                for status in ("applied", "responded", "interviewing", "offer", "rejected")}

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
            page.goto(f"{base}/#pipeline/offer")
            page.click("#stage-page button:text-is('Withdraw from all 4')")
            page.close()

        for heard, said in (((), None), (("applied",), "1 of them has mail you haven't read"),
                            (("interviewing", "rejected"), "2 of them have mail you haven't read")):
            for status in heard:
                store.log_event(self.conn, jobs[status], store.REPLY_DETECTED,
                                f"From HR <hr@co.example> | Subject: About {status} | Date: 2026-12-10 16:30:00 UTC")
            self.conn.commit()
            with self.subTest(said=said):
                self.browse(look)
                self.assertIn("Record that you withdrew from all 4", asked[-1])
                self.assertIn(said, asked[-1]) if said else self.assertNotIn("mail you haven't read", asked[-1])

    def test_the_answer_day_isnt_called_the_day_of_a_later_step(self):
        """With a round after it as the next step, the page said that step was tomorrow (#908)."""
        tomorrow, later = ((date.today() + timedelta(days=days)).isoformat() for days in (1, 5))
        job = self.add(company="Quillmesh", status="offer", applied_at=store.now(), offer_at=store.now(),
                       offer_terms=json.dumps({"answer_by": tomorrow}), next_action="Technical, 9:00 AM", next_action_date=later)

        def look(browser, base):
            page = browser.new_page()
            said = []
            for step, day in (("Technical, 9:00 AM", later), (offers.ANSWER_STEP, tomorrow), ("Technical, 9:00 AM", tomorrow)):
                self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (step, day, job))
                self.conn.commit()
                page.goto("about:blank")
                page.goto(f"{base}/#pipeline/offer")
                page.wait_for_function("(day) => state && !keptAt && state.jobs[0].next_action_date === day && document.querySelector('#stage-page .stage-lede')", arg=day)
                said.append(page.inner_text("#stage-page .stage-lede").split(". ")[0])
            return said
        self.assertEqual(self.browse(look), ["An offer from Quillmesh, with your answer due tomorrow"]
                         + ["An offer from Quillmesh, with its next step tomorrow"] * 2)

    def test_mail_about_the_offer_you_took_shows_there_with_dismiss_alone(self):
        """#951: whatever it says, nothing on the page logs it over the acceptance."""
        job = self.add(company="Contoso", title="Controls Engineer", status="offer", applied_at="2026-12-01T12:00:00+00:00", offer_at=store.now())
        offers.accept(self.conn, job)
        line = MailAfterwards.LINE
        store.log_event(self.conn, job, store.REPLY_DETECTED, line)
        self.conn.execute("INSERT INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, 'response', 'Your start has to move.')", (line, store.now()))

        def look(browser, base):
            page = browser.new_page()
            page.goto(f"{base}/#pipeline/offer")
            strip = page.wait_for_selector(".offer-taken .reply-strip")
            wrap = page.inner_text(".offer-split-side")
            said = [strip.query_selector(".reply-actions").inner_text().split("\n")]
            page.click(".offer-taken .offer-name")
            page.wait_for_selector("#drawer .reply-actions")
            said += [page.inner_text("#drawer .reply-actions").split("\n"), page.inner_text("#drawer .callout:has(.reply-actions)")]
            page.click("#drawer .reply-actions button")
            page.wait_for_selector("#drawer .reply-actions", state="detached")
            page.wait_for_selector(".offer-taken .reply-strip", state="detached")
            return *said, wrap, page.inner_text(".offer-split-side")

        strip, panel, words, wrap, after = self.browse(look)
        first = "Read the mail from Contoso first"
        self.assertTrue(wrap.startswith(first), wrap)
        self.assertIn("Reopen as an offer", wrap)
        self.assertNotIn(first, after)
        self.assertEqual((strip, panel), (["Dismiss"], ["Dismiss"]))
        self.assertIn("If the offer fell through, press Reopen.", words)
        self.assertEqual(store.get_job(self.conn, job)["status"], "accepted")

    def test_two_offers_are_compared_and_taking_one_wraps_up_the_rest(self):
        demo.load(self.conn, CFG)
        second = self.id_of("Contoso Machines")
        store.set_status(self.conn, second, "offer")
        self.conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps({"base": 82, "per": "hour", "currency": "USD"}), second))
        errors: list[str] = []

        def look(browser, base):
            seen = {}
            for width, height in ((1440, 900), (375, 812)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"{base}/#pipeline/offer")
                page.wait_for_selector("#stage-page .offer-compare")
                seen[width] = page.evaluate(OFFER_SHOWN)
                page.close()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"{base}/#pipeline/offer")
            card = page.locator(".offer-card", has_text="Wonka Industries")
            card.locator("summary", has_text="Accept this offer").click()
            card.locator("input[aria-label^='A note on taking']").fill("Start in January.")
            card.locator("button", has_text="Accept").click()
            page.wait_for_selector("#stage-page .offer-taken")
            seen["taken"] = page.evaluate(OFFER_SHOWN)
            page.click("#stage-page button:text-is('Withdraw from all 4')")
            page.wait_for_selector("#stage-page :text('every application you sent is closed')")
            page.click("#stage-page button:text-is('Pass on all 4')")
            page.wait_for_selector("#stage-page .stage-lede:text('Nothing else is open.')")
            page.goto(f"{base}/#todo")
            page.wait_for_selector("#orders li", state="attached")
            seen["kinds"] = page.evaluate("() => [...document.querySelectorAll('.order .kind, .group-toggle .kind')].map((k) => k.firstChild.textContent)")
            page.close()
            return seen

        seen = self.browse(look)
        self.assertEqual(errors, [])
        for width in (1440, 375):
            with self.subTest(width=width):
                self.assertEqual(sorted(seen[width]["cards"]), ["Contoso Machines", "Wonka Industries"])
                self.assertEqual(sorted(seen[width]["columns"]), ["Contoso Machines", "Wonka Industries"])
                self.assertEqual(seen[width]["rows"], ["Base pay", "Bonus", "Equity", "Start date", "Answer by", "Posted range"])
                self.assertEqual(seen[width]["sections"][:3], ["Terms", "Pay", "Side by side"])
                self.assertLessEqual(seen[width]["wider"], 0)
        self.assertEqual(seen["taken"]["cards"], ["Wonka Industries"])
        self.assertTrue(seen["taken"]["lede"].startswith("You took the offer from Wonka Industries, starting "))
        self.assertEqual(seen["taken"]["sections"], ["Still in play", "Drafts not sent", "The daily run"])
        self.assertNotIn("Wrap up", seen["kinds"])
        statuses = dict(self.conn.execute("SELECT company, status FROM jobs"))
        self.assertEqual(statuses["Wonka Industries"], "accepted")
        self.assertEqual({statuses[c] for c in ("Contoso Machines", "Tyrell Systems", "Acme Robotics", "Sirius Cybernetics")}, {"withdrawn"})
        self.assertEqual({statuses[c] for c in ("Initech Controls", "Stark Dynamics", "Globex Automation", "Wayne Aerospace")}, {"passed"})
        note = self.conn.execute("SELECT detail FROM events WHERE kind = 'accepted'").fetchone()[0]
        self.assertEqual(note, "Start in January.")


if __name__ == "__main__":
    unittest.main()
