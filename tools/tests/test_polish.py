"""Small things from walks of the tools, end to end: the words the dashboard and the commands use, and where they lead.
Each class names the issue its checklist came from."""
import contextlib
import io
import tempfile
import threading
import unittest
import unittest.mock as mock
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

from support import CFG, Base

from pyrite import checks, cli, demo, profile, server, store, words, worksearch


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Command(Base):
    """Runs a command the way a person types it, on a terminal or through a pipe."""

    def command(self, *argv, terminal=False):
        out, err = (Terminal() if terminal else io.StringIO()), io.StringIO()
        code: object = 0
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                cli.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()


class Dashboard(unittest.TestCase):
    """The demo's dashboard in a browser, opened once for the class, so each test can ask the page's own functions."""

    page: object = None
    timezone = "America/Chicago"

    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("Playwright isn't installed") from None
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.db = Path(cls.tmp.name) / "t.db"
        cls.conn = store.connect(cls.db)
        demo.load(cls.conn, CFG)
        cls.conn.commit()
        cls.patches = [mock.patch.object(store, "DB_PATH", cls.db),
                       mock.patch.object(server, "update_state", return_value={"available": False, "off": True})]
        for patch in cls.patches:
            patch.start()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.pw = sync_playwright().start()
        if not Path(cls.pw.chromium.executable_path).exists():
            cls.tearDownClass()
            raise unittest.SkipTest("Playwright's Chromium isn't installed")
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.context = cls.browser.new_context(timezone_id=cls.timezone, locale="en-US", viewport={"width": 1440, "height": 900})
        cls.page = cls.context.new_page()
        cls.errors = []
        cls.page.on("pageerror", lambda err: cls.errors.append(str(err)))
        cls.page.goto(f"{cls.base}/")
        cls.page.wait_for_selector(".rail-stage", state="attached")

    @classmethod
    def tearDownClass(cls):
        for name in ("browser",):
            if getattr(cls, name, None):
                getattr(cls, name).close()
        if getattr(cls, "pw", None):
            cls.pw.stop()
        if getattr(cls, "httpd", None):
            cls.httpd.shutdown()
            cls.httpd.server_close()
        for patch in getattr(cls, "patches", []):
            patch.stop()
        if getattr(cls, "conn", None):
            cls.conn.close()
        cls.tmp.cleanup()

    def js(self, expression, arg=None):
        return self.page.evaluate(expression, arg)

    def job_at(self, status):
        return self.conn.execute("SELECT id FROM jobs WHERE status = ? ORDER BY id LIMIT 1", (status,)).fetchone()[0]

    def open_panel(self, job_id):
        self.page.evaluate("(id) => { location.hash = `#job-${id}`; }", job_id)
        self.page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=job_id)

    def tearDown(self):
        self.assertEqual(self.errors, [])


# ---- #204, from a third walk of the tools ----

class PanelWords204(Dashboard):
    def test_the_status_row_uses_the_names_the_rail_and_board_use(self):
        self.open_panel(self.job_at("responded"))
        status = self.js("""() => { const dt = [...document.querySelectorAll('#drawer .facts dt')].find((d) => d.textContent === 'Status');
                                    return dt.nextElementSibling.textContent; }""")
        self.assertEqual(status, "Replied")
        self.assertEqual(self.js("() => ['shortlisted', 'needs_fix', 'ready', 'applied', 'new', 'ghosted'].map(statusName)"),
                         ["Being tailored", "Being tailored", "Ready to send", "Waiting to hear", "Prospect", "Ghosted"])

    def test_the_timeline_says_each_event_in_words(self):
        self.open_panel(self.job_at("responded"))
        kinds = self.js("() => [...document.querySelectorAll('#drawer .timeline li')].map((li) => li.childNodes[1].textContent)")
        self.assertTrue(kinds)
        for said in kinds:
            with self.subTest(said=said):
                self.assertNotIn("_", said)
                self.assertNotIn(said, ("responded", "shortlisted", "ready", "reply detected", "sent copy", "needs fix"))
        names = self.js("""() => ['responded', 'shortlisted', 'needs_fix', 'ready', 'reply_detected', 'sent_copy',
                                  'refresh_failed', 'something_new'].map(eventName)""")
        self.assertEqual(names[:4], ["Replied", "Picked to tailor", "Needs a fix", "Ready to send"])
        self.assertEqual(names[4:6], ["Possible reply in your mail", "Kept a copy of what was sent"])
        self.assertEqual(names[6], "Rewrite failed")
        # One the page doesn't know yet still reads as words.
        self.assertEqual(names[7], "Something new")

    def test_a_possible_replys_date_is_local_and_the_rest_stays_as_stored(self):
        # This year's, so the date is written without one, as every other date this year is.
        stored = f"From Pat <pat@example.com> | Subject: Next steps | Date: {date.today().year}-12-08 10:18 UTC"
        self.assertEqual(self.js("(line) => replyDetailShown(line)", stored),
                         "From Pat <pat@example.com> | Subject: Next steps | Date: Dec 8, 4:18 AM")
        # Anything else is shown as it came.
        self.assertEqual(self.js("(line) => replyDetailShown(line)", "Something else"), "Something else")

    def test_the_offer_page_says_how_long_it_took_in_two_sentences(self):
        said = self.js("""() => {
          const day = (n) => new Date(Date.now() - n * 86400000).toISOString();
          const parts = offerProcess({ status: 'offer', applied_at: day(27), offer_at: day(5) });
          return parts.filter(Boolean).map((el) => el.textContent).pop(); }""")
        self.assertEqual(said, "It took 22 days from applying. The offer came 5 days ago.")
        alone = self.js("""() => offerProcess({ status: 'offer', offer_at: new Date().toISOString() })
                               .filter(Boolean).map((el) => el.textContent).pop()""")
        self.assertEqual(alone, "The offer came today.")

    def test_a_week_past_its_rule_says_how_many_and_how_many_were_needed(self):
        line = self.js("""() => [weekLine({ count: 5, needed: 4, contacts: 5, contacts_needed: 2, others: 0, others_needed: 1 }),
                                 weekLine({ count: 3, needed: 4, contacts: 1, contacts_needed: 2, others: 0, others_needed: 0 })]""")
        self.assertEqual(line, ["5 activities (4 needed), 5 with employers (2 needed), 0 of 1 not with employers",
                                "3 of 4 activities, 1 of 2 with employers"])

    def test_the_drafter_is_named_only_when_its_older(self):
        current = checks.DRAFTER_VERSION
        said = self.js("""(now) => {
          const say = (job, result) => checkBlock({ status: 'ready', frozen: false, older_drafter: [], ...job, check_result: result })
            .map((el) => el.textContent).join(' ');
          return [say({}, { ok: true, errors: [], warnings: [], drafter: { 'resume.docx': now } }),
                  say({ frozen: true, older_drafter: ['1'] }, { ok: true, errors: [], warnings: [], sent_drafter: { 'resume.docx': '1' } }),
                  say({ frozen: true }, { ok: true, errors: [], warnings: [], sent_drafter: { 'resume.docx': now } })]; }""", current)
        self.assertNotIn("drafter", said[0])
        self.assertIn("Sent with drafter 1. What was sent is the record, so it isn't rebuilt.", said[1])
        self.assertNotIn("drafter", said[2])


class Drafter204(unittest.TestCase):
    def test_older_drafters_are_those_not_current(self):
        now = checks.DRAFTER_VERSION
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": now}}), [])
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": "1", "b.docx": "2", "c.docx": now}}), ["1", "2"])
        # Once sent, what was sent is the one that counts.
        self.assertEqual(checks.older_drafters({"drafter": {"a.docx": "1"}, "sent_drafter": {"a.docx": now}}), [])
        self.assertEqual(checks.older_drafters(None), [])

    def test_the_verdict_on_a_terminal_names_the_drafter_only_when_its_older(self):
        now = checks.DRAFTER_VERSION
        base = {"ok": True, "errors": [], "warnings": []}
        self.assertNotIn("drafter", words.check({**base, "drafter": {"resume.docx": now}}))
        self.assertNotIn("drafter", words.check({**base, "drafter": {"resume.docx": now}, "sent_drafter": {"resume.docx": now}}))
        self.assertIn("Sent with drafter 1.", words.check({**base, "drafter": {"resume.docx": "1"}, "sent_drafter": {"resume.docx": "1"}}))


class Words204(unittest.TestCase):
    def test_a_week_past_its_rule_on_a_terminal(self):
        week = {"count": 5, "needed": 4, "contacts": 5, "contacts_needed": 2, "others": 0, "others_needed": 1}
        self.assertEqual(worksearch.week_line(week), "5 activities (4 needed), 5 with employers (2 needed), 0 of 1 not with employers")
        self.assertEqual(worksearch.week_line({**week, "count": 4, "contacts": 2}), "4 of 4 activities, 2 of 2 with employers, 0 of 1 not with employers")

    def test_role_types_are_listed_apart_from_commas_in_their_names(self):
        said = profile.roles_summary(["AI systems", "Embedded, controls and simulation", "Engineering leadership", "Other"])
        self.assertEqual(said, "4 role types: AI systems · Embedded, controls and simulation · Engineering leadership…")
        self.assertEqual(profile.roles_summary([]), "No role types yet")


class CommandLine204(Command):
    def test_an_option_is_never_taken_for_a_longer_one_it_starts(self):
        code, out, err = self.command("add", "--company", "Acme", "--title", "Firmware", "--descr", "x")
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --descr", err)

    def test_add_takes_the_postings_text_in_description(self):
        code, out, err = self.command("add", "--company", "Acme", "--title", "Firmware Engineer", "--description", "Firmware in C++ for robots.")
        self.assertIn(code, (0, None), err)
        row = self.conn.execute("SELECT description FROM jobs WHERE title = 'Firmware Engineer'").fetchone()
        self.assertEqual(row[0], "Firmware in C++ for robots.")

    def test_add_takes_one_description_not_both(self):
        code, _, err = self.command("add", "--company", "Acme", "--title", "Firmware", "--description", "x", "--description-file", "y")
        self.assertEqual(code, 2)
        self.assertIn("not allowed with argument", err)

    def test_status_takes_the_dashboards_names_too(self):
        job = self.add(status="applied", applied_at=store.now())
        self.conn.commit()
        code, out, err = self.command("status", str(job), "replied")
        self.assertIn(code, (0, None), err)
        self.assertEqual(store.get_job(self.conn, job)["status"], "responded")
        code, out, err = self.command("status", str(job), "Waiting")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_status_help_lists_both_names(self):
        _, out, _ = self.command("status", "--help")
        for name in ("responded", "replied", "shortlisted", "tailoring", "waiting", "prospect"):
            self.assertIn(name, out)


if __name__ == "__main__":
    unittest.main()
