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


if __name__ == "__main__":
    unittest.main()
