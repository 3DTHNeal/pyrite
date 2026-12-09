"""The first run in a new workspace, in the browser: To do says what happens next, Where you'll work offers your town,
Roles you want takes skills in plain words, and Setup done names what makes Pyrite run by itself."""
import tempfile
import threading
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from pyrite import doctor, profile, server, store, workspace


class FirstRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "ws"
        workspace._make_blank(self.root / "profile", "Jordan Lee")
        workspace._start_setup(self.root)
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "ROOT", self.root),
                        mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
                        mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db"),
                        mock.patch.object(doctor, "mail_check", return_value={"ok": None, "what": "Reply detection isn't set up", "fix": ""}),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.root / "data").mkdir(exist_ok=True)
        store.connect(self.root / "data" / "pyrite.db").close()

    def facts(self, old, new):
        # A Windows checkout writes the blank files with \r\n, so the lines are matched in the file's own endings.
        text = profile.read("facts")
        eol = "\r\n" if "\r\n" in text else "\n"
        old, new = old.replace("\n", eol), new.replace("\n", eol)
        self.assertIn(old, text)
        profile.write({"facts": text.replace(old, new, 1)}, profile.versions(), "test")

    def browse(self, look):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                found = look(page, f"http://127.0.0.1:{httpd.server_address[1]}")
            finally:
                browser.close()
        self.assertEqual(errors, [])
        return found

    def test_an_empty_to_do_says_what_happens_next(self):
        def look(page, base):
            page.goto(f"{base}/")
            page.wait_for_selector("#orders li")
            return page.inner_text("#orders")

        # A new workspace has setup items, so To do isn't empty; with none, it says what comes next.
        with mock.patch.object(server, "_setup_orders", return_value=[]):
            shown = self.browse(look)
        self.assertIn("The boards haven't been checked", shown)
        self.assertIn("Check the boards now", shown)
        self.assertIn("Your first week", shown)

    def test_where_youll_work_offers_your_town(self):
        self.facts("## Contact\n", "## Contact\nSpringfield, IL · (555) 010-0199 · jordan.lee@example.com\n")

        def look(page, base):
            page.goto(f"{base}/#profile/where")
            page.wait_for_selector(".profile-town")
            offered = page.inner_text(".profile-town")
            page.click(".profile-town button:has-text('Add Springfield, IL as a place')")
            page.wait_for_function("() => !document.querySelector('.profile-town')")
            return offered, page.inner_text(".profile-main")

        offered, after = self.browse(look)
        self.assertIn("Onsite jobs in Springfield, IL", offered)
        self.assertIn("Springfield, IL", after)

    def test_roles_you_want_takes_skills_in_plain_words(self):
        def look(page, base):
            page.goto(f"{base}/#profile/roles")
            page.wait_for_selector("[aria-label=\"Skills you'd like to use\"]")
            section = "[aria-label=\"Skills you'd like to use\"]"
            page.fill(f"{section} input", "Kubernetes")
            page.press(f"{section} input", "Enter")
            page.wait_for_selector(".profile-review details")
            return page.inner_text(section), page.inner_text(".profile-review")

        section, review = self.browse(look)
        self.assertIn("Kubernetes", section)
        self.assertIn("search.toml", review)

    def test_setup_done_names_what_makes_it_run_by_itself(self):
        def look(page, base):
            page.goto(f"{base}/#profile")
            page.wait_for_selector(".profile-hub, .profile-top")
            page.evaluate("() => { profileDone = true; renderProfile(); }")
            page.wait_for_selector(".profile-by-itself")
            return page.inner_text(".profile-by-itself")

        shown = self.browse(look)
        for said in ("Runs every morning by itself", "Notices replies in your mail", "A backup of what it tracks", "Set it up"):
            self.assertIn(said, shown)

    def first_steps(self, page, base, last_run, sources, jobs=()):
        """To do's first steps for a search with these boards and postings, as the page would draw them."""
        page.goto(f"{base}/")
        page.wait_for_selector("#orders li")
        page.evaluate("""([run, sources, jobs]) => {
            state.orders = []; state.last_run = run; state.sources = sources; state.jobs = jobs; renderOrders();
        }""", [last_run, sources, list(jobs)])
        return page.inner_text("#orders")

    def test_to_do_says_when_no_board_could_be_read_rather_than_blaming_the_filters(self):
        run = {"finished_at": "2026-12-09T12:00:00+00:00", "stats": {"postings": 0, "sources": 1, "new": 0}, "left_out": 0}
        failing = [{"source_key": "greenhouse:acme", "company": "Acme", "last_error": "URLError: <urlopen error timed out>"}]
        mail = {"source_key": "inbox:imap", "company": "Mail", "last_error": ""}

        def look(page, base):
            unread = self.first_steps(page, base, run, [failing[0], mail])
            page.click("#orders button:has-text('Open Sources')")
            page.wait_for_function("() => location.hash === '#sources'")
            # Postings read and all left out is the filters' doing, as before.
            read = {**run, "stats": {**run["stats"], "postings": 40}, "left_out": 40}
            filtered = self.first_steps(page, base, read, [{**failing[0], "last_error": ""}])
            return unread, filtered

        unread, filtered = self.browse(look)
        self.assertIn("couldn't read", unread)
        self.assertNotIn("filters", unread)
        self.assertIn("kept no postings", filtered)
        self.assertIn("Open Roles you want", filtered)

    def test_to_do_counts_prospects_without_saying_where_they_came_from(self):
        run = {"finished_at": "2026-12-09T12:00:00+00:00", "stats": {"postings": 0, "sources": 0, "new": 0}, "left_out": 0}
        added = {"id": 1, "status": "new", "company": "Acme", "title": "Data Engineer", "source_key": "manual"}

        def look(page, base):
            return self.first_steps(page, base, run, [], [added])

        shown = self.browse(look)
        self.assertIn("Prospects has 1 posting.", shown)
        self.assertNotIn("board checks", shown)

    def test_a_run_that_cant_start_shows_why_where_you_pressed_it(self):
        def look(page, base):
            page.route("**/api/run", lambda route: route.fulfill(
                status=400, content_type="application/json",
                body='{"error": "Claude Code isn\'t signed in for background use."}'))
            page.on("dialog", lambda dialog: dialog.accept())
            self.first_steps(page, base, {"finished_at": "2026-12-09T12:00:00+00:00",
                                          "stats": {"postings": 0, "sources": 0, "new": 0}, "left_out": 0}, [],
                             [{"id": 1, "status": "new", "company": "Acme", "title": "Data Engineer", "source_key": "manual"}])
            page.click("#orders button:has-text('Run Claude now')")
            page.wait_for_selector("#status-pop:not([hidden])")
            return page.inner_text("#status-pop")

        self.assertIn("isn't signed in", self.browse(look))

    def test_a_save_takes_the_edit_typed_just_before_it(self):
        def look(page, base):
            # A slow preview, so the save comes while the last edit's is still on its way.
            def slow(route):
                page.wait_for_timeout(600)
                route.continue_()
            page.route("**/api/profile/draft", slow)
            page.goto(f"{base}/#profile/achievements")
            page.wait_for_selector("button:has-text('+ Add a fact')")
            page.click("button:has-text('+ Add a fact')")
            page.keyboard.type("Cut nightly batch time from 6 hours to 2 hours.")
            page.click(".profile-foot .btn.primary")
            page.wait_for_function("() => !location.hash.endsWith('achievements')", timeout=15000)
            page.unroute_all(behavior="ignoreErrors")

        self.browse(look)
        self.assertIn("Cut nightly batch time from 6 hours to 2 hours.", profile.read("facts"))


if __name__ == "__main__":
    unittest.main()
