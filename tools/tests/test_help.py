"""Help: the guide in docs/ served by the dashboard, the keys, and the version it runs.

The pages here are written for each test, so the docs can change without a test noticing.
"""
import contextlib
import json
import re
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from support import CFG, Base, answered

from pyrite import __version__, demo, guide, pagestate, server, store, update

GUIDE = guide.DOCS  # The guide itself, where these tests otherwise read a small one of their own.

INDEX = """# Running Pyrite

| Page | What's in it |
|---|---|
| [Setting up](setup.md) | Setup |
| [The dashboard](dashboard.md) | The dashboard |

[Reply detection](mail.md) is last.
"""

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Something not out yet.

## [0.2.0] - 2026-12-01

### Fixed

- **Go to** finds a job by its city.

## [0.1.0] - 2026-11-09

### Added

- The first release.
"""


class Folder(unittest.TestCase):
    """A docs folder and a changelog written for each test, standing in for the code folder's."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.docs = root / "docs"
        self.docs.mkdir()
        for name, text in {"README.md": INDEX, "setup.md": "# Setting up\n\nStart here.\n",
                           "dashboard.md": "# The dashboard\n\n## Keys\n\n| Key | Does |\n|---|---|\n| **/** | Search |\n\n## Settings\n\nMore.\n",
                           "mail.md": "# Reply detection\n\nMail.\n", "operating.md": "# Running Pyrite has moved\n",
                           "extra.md": "No heading at all.\n"}.items():
            (self.docs / name).write_text(text, encoding="utf-8")
        (root / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
        for patch in (mock.patch.object(guide, "DOCS", self.docs), mock.patch.object(guide, "CHANGELOG", root / "CHANGELOG.md")):
            patch.start()
            self.addCleanup(patch.stop)


class Pages(Folder):
    def test_pages_follow_the_guides_own_index_then_the_rest(self):
        names = [p["name"] for p in guide.pages()]
        self.assertEqual(names[:4], ["README", "setup", "dashboard", "mail"])
        self.assertIn("extra", names)

    def test_a_page_is_titled_by_its_first_heading_or_its_name(self):
        titles = {p["name"]: p["title"] for p in guide.pages()}
        self.assertEqual(titles["setup"], "Setting up")
        self.assertEqual(titles["README"], "Running Pyrite")
        self.assertEqual(titles["extra"], "extra")

    def test_the_page_that_only_says_it_moved_is_left_out(self):
        self.assertNotIn("operating", [p["name"] for p in guide.pages()])

    def test_a_page_is_read_by_name(self):
        found = guide.page("setup")
        self.assertEqual((found["name"], found["title"]), ("setup", "Setting up"))
        self.assertIn("Start here.", found["text"])

    def test_only_a_page_in_the_folder_can_be_read(self):
        (self.docs.parent / "secret.md").write_text("# Not a page\n", encoding="utf-8")
        (self.docs / "images").mkdir()
        (self.docs / "images" / "inner.md").write_text("# Inner\n", encoding="utf-8")
        for name in ("../secret", "..", "", "images/inner", "SETUP", "setup.md", "nope", "operating", "a" * 200, "setup\x00"):
            with self.subTest(name=name), self.assertRaises(KeyError):
                guide.page(name)

    def test_only_a_listed_page_is_opened(self):
        for name in ("con", "nul", "aux", "com1"):
            with self.subTest(name), self.assertRaises(KeyError):
                guide.page(name)

    def test_with_no_docs_folder_there_are_no_pages(self):
        with mock.patch.object(guide, "DOCS", self.docs / "missing"):
            self.assertEqual(guide.pages(), [])
            with self.assertRaises(KeyError):
                guide.page("setup")


class About(Folder):
    def test_the_latest_release_is_the_first_with_a_version(self):
        latest = guide.about()["latest"]
        self.assertEqual(latest["heading"], "0.2.0 - 2026-12-01")
        self.assertIn("**Go to** finds a job by its city.", latest["text"])
        self.assertNotIn("first release", latest["text"])
        self.assertNotIn("not out yet", latest["text"])

    def test_the_version_and_the_commit_it_started_on(self):
        with mock.patch.object(update, "started", return_value="abc1234"):
            about = guide.about()
        self.assertEqual((about["version"], about["commit"]), (__version__, "abc1234"))

    def test_a_copy_that_isnt_a_clone_has_no_commit(self):
        with mock.patch.object(update, "started", return_value=None):
            self.assertIsNone(guide.about()["commit"])

    def test_with_no_changelog_there_is_no_latest(self):
        with mock.patch.object(guide, "CHANGELOG", self.docs / "nope.md"):
            self.assertIsNone(guide.about()["latest"])

    def test_a_changelog_with_only_unreleased_has_no_latest(self):
        (self.docs.parent / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n\n- Soon.\n", encoding="utf-8")
        self.assertIsNone(guide.about()["latest"])


class ShortParagraphs(unittest.TestCase):
    """The pages you follow while doing something stay short enough to follow (#541)."""
    PAGES = ("setup", "dashboard", "assay")
    WORDS = 120

    def test_no_paragraph_is_a_wall(self):
        for name in self.PAGES:
            text = re.sub(r"(?ms)^```.*?^```", "", (GUIDE / f"{name}.md").read_text(encoding="utf-8"))
            long = [(len(line.split()), line[:60]) for line in text.splitlines() if len(line.split()) > self.WORDS]
            self.assertEqual(long, [], f"docs/{name}.md: split it, or make it a list")

    def test_the_pages_a_newcomer_opens_say_what_a_short_command_means(self):
        # #306: the docs and Pyrite's own output say `pyrite doctor`, and nothing said that's no command of its own.
        for name in ("README", "setup", "commands", "dashboard", "upkeep"):
            self.assertIn("is `.venv/Scripts/python.exe tools/pyrite.py open`, run in Pyrite's folder.",
                          (GUIDE / f"{name}.md").read_text(encoding="utf-8"), name)

    def test_every_link_between_pages_goes_to_a_heading_there(self):
        slug = lambda heading: re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", heading.replace("`", "").lower()))
        pages = {path.name: path.read_text(encoding="utf-8") for path in GUIDE.glob("*.md")}
        heads = {name: {slug(m) for m in re.findall(r"(?m)^#+ (.+?)\s*$", text)} for name, text in pages.items()}
        lost = [f"{name}: {file or name}#{at}" for name, text in pages.items()
                for file, at in re.findall(r"\]\(([a-z0-9-]*(?:\.md)?)#([^)]+)\)", text) if at not in heads.get(file or name, ())]
        self.assertEqual(lost, [])


class Pictures(unittest.TestCase):
    """Each picture in the guide is there and described, since Help and a screen reader give only the description (#257)."""

    def test_every_picture_is_there_and_says_what_it_shows(self):
        used = set()
        for page in [*sorted(GUIDE.glob("*.md")), GUIDE.parent / "README.md"]:
            for alt, target in re.findall(r"!\[([^\]\n]*)\]\(((?!https?:)[^)\s]+)\)", page.read_text(encoding="utf-8")):
                with self.subTest(page=page.name, picture=target):
                    self.assertTrue((page.parent / target).is_file())
                    self.assertGreater(len(alt.split()), 4)
                used.add((page.parent / target).resolve())
        self.assertEqual({p.name for p in (GUIDE / "screenshots").iterdir() if p.resolve() not in used}, set())


class ScreenReader(unittest.TestCase):
    """The guide says how to use Pyrite with a screen reader (#592), in words the page still bears out."""

    def test_the_section_is_there_listed_and_true_of_the_page(self):
        text = (GUIDE / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("## Using Pyrite with a screen reader\n", text)
        part = text.split("## Using Pyrite with a screen reader\n")[1].split("\n## ")[0]
        self.assertLess(len(part.split()), 260)
        self.assertIn("(dashboard.md#using-pyrite-with-a-screen-reader)", (GUIDE / "README.md").read_text(encoding="utf-8"))
        page = "\n".join((server.STATIC / name).read_text(encoding="utf-8") for name in ("index.html", "app.js"))
        # What it names, and where the page has it, so a change to either shows here.
        for said, there in (("**Views**", '<nav class="rail" aria-label="Views">'), ("**Skip to main content**", ">Skip to main content</button>"),
                            ("**Go to**", '<dialog id="palette" class="dialog palette" aria-label="Go to">'),
                            ("dialog", 'id="drawer" class="drawer" hidden role="dialog"'), ("read out", 'id="said" class="visually-hidden" role="status"')):
            self.assertIn(said, part)
            self.assertIn(there, page)


class Served(Folder):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path):
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_help_lists_the_pages_and_the_version(self):
        status, found = self.get("/api/help")
        self.assertEqual(status, 200)
        self.assertEqual(found["version"], __version__)
        self.assertIn({"name": "setup", "title": "Setting up"}, found["pages"])
        self.assertEqual(found["latest"]["heading"], "0.2.0 - 2026-12-01")

    def test_a_page_is_served_by_name(self):
        status, found = self.get("/api/help/mail")
        self.assertEqual((status, found["title"]), (200, "Reply detection"))

    def test_nothing_outside_the_folder_is_served(self):
        for path in ("/api/help/..%2FCHANGELOG", "/api/help/../CHANGELOG", "/api/help/nope", "/api/help/setup.md", "/api/help/"):
            with self.subTest(path):
                self.assertEqual(self.get(path)[0], 404)


class InTheBrowser(Folder, Base):
    """Help opens from the rail and from the address, every docs/… the dashboard says is a link to its page, and ?
    lists the keys."""

    def setUp(self):
        Base.setUp(self)
        Folder.setUp(self)

    def browse(self, look, quiet=True):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        demo.load(self.conn, CFG)
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        off = mock.patch.object(server, "update_state", return_value={"available": False, "off": True}) if quiet else contextlib.nullcontext()
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), off, answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 860})
                    errors: list[str] = []
                    page.on("pageerror", lambda err: errors.append(str(err)))
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/")
                    page.wait_for_selector(".rail-nav button[data-tab='help']")
                    found = look(page)
                    self.assertEqual(errors, [])
                    return found
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_help_opens_a_page_and_its_heading_from_the_address(self):
        def look(page):
            page.evaluate("location.hash = '#help/dashboard/settings'")
            page.wait_for_selector("#view-help:not([hidden]) .help-page h1")
            return page.evaluate("""() => ({
                title: document.querySelector('#view-help .help-page h1').textContent,
                pages: [...document.querySelectorAll('#help-pages a')].map((a) => a.textContent),
                at: document.querySelector('#view-help [data-heading="settings"]') !== null,
                current: document.querySelector('#help-pages a[aria-current="page"]')?.textContent,
                foot: document.querySelector('#help-about').textContent,
            })""")

        found = self.browse(look)
        self.assertEqual(found["title"], "The dashboard")
        self.assertEqual(found["pages"][:3], ["Running Pyrite", "Setting up", "The dashboard"])
        self.assertTrue(found["at"])
        self.assertEqual(found["current"], "The dashboard")
        self.assertIn(__version__, found["foot"])
        self.assertIn("0.2.0", found["foot"])

    def test_help_says_when_pyrite_cant_check_for_updates_and_why(self):
        def look(page):
            page.evaluate("location.hash = '#help'")
            page.wait_for_selector("#help-about .help-updates")
            return page.inner_text("#help-about .help-updates")

        said = "This copy of Pyrite was downloaded rather than cloned with git, so it can't update itself."
        with mock.patch.object(server, "update_state", return_value={"available": False, "error": said}):
            self.assertIn(said, self.browse(look, quiet=False))
        self.assertIn("off", self.browse(look))

    def test_a_link_out_of_the_guide_goes_to_github(self):
        (self.docs / "setup.md").write_text("# Setting up\n\nSee [Get Pyrite](../README.md#get-pyrite).\n", encoding="utf-8")

        def look(page):
            page.evaluate("location.hash = '#help/setup'")
            page.wait_for_selector("#view-help .help-page a")
            link = page.query_selector("#view-help .help-page a")
            return link.get_attribute("href"), link.get_attribute("target")

        self.assertEqual(self.browse(look), ("https://github.com/3DTHNeal/pyrite/blob/main/README.md#get-pyrite", "_blank"))

    def test_help_on_its_own_opens_the_index(self):
        def look(page):
            page.click(".rail-nav button[data-tab='help']")
            page.wait_for_selector("#view-help .help-page h1")
            return page.inner_text("#view-help .help-page h1"), page.evaluate("location.hash")

        self.assertEqual(self.browse(look), ("Running Pyrite", "#help/README"))

    def test_a_link_between_pages_stays_in_help(self):
        def look(page):
            page.evaluate("location.hash = '#help/README'")
            page.wait_for_selector("#view-help .help-page h1")
            return page.evaluate("[...document.querySelectorAll('#view-help .help-page a')].map((a) => a.getAttribute('href'))")

        self.assertEqual(self.browse(look)[:3], ["#help/setup", "#help/dashboard", "#help/mail"])

    def test_each_docs_mention_is_a_link_to_its_page_and_heading(self):
        def look(page):
            return page.evaluate("""() => {
                const box = document.createElement('p');
                box.append(...withCode('See "Adding companies" in docs/prospects.md. Then `pyrite doctor`, and docs/mail.md.'));
                return { links: [...box.querySelectorAll('a')].map((a) => [a.textContent, a.getAttribute('href')]),
                         code: box.querySelector('code').textContent, text: box.textContent };
            }""")

        found = self.browse(look)
        self.assertEqual(found["links"], [['"Adding companies" in docs/prospects.md', "#help/prospects/adding-companies"],
                                          ["docs/mail.md", "#help/mail"]])
        self.assertEqual(found["code"], "pyrite doctor")
        self.assertEqual(found["text"], 'See "Adding companies" in docs/prospects.md. Then pyrite doctor, and docs/mail.md.')

    def test_question_mark_lists_the_keys_and_go_to_offers_them(self):
        def look(page):
            page.wait_for_function("() => state")  # What Go to offers is read from it below.
            page.keyboard.press("?")
            page.wait_for_selector("#keys-dialog[open] table")
            shown = page.evaluate("document.querySelector('#keys-dialog').textContent")
            page.keyboard.press("Escape")
            offered = page.evaluate("paletteMatch(paletteEntries(), 'keys').map((e) => e.label)")
            helped = page.evaluate("paletteMatch(paletteEntries(), 'help').map((e) => e.label)")
            return shown, offered, helped

        shown, offered, helped = self.browse(look)
        self.assertIn("Search", shown)
        self.assertNotIn("More.", shown)
        self.assertIn("Keys", offered)
        self.assertIn("Help", helped)

    def test_the_privacy_page_is_linked_by_its_title_and_go_to_finds_it(self):
        # Round 3's QA, bug 14: the link read "docs/privacy.md", and Go to found nothing for "privacy".
        def look(page):
            page.wait_for_function("() => state !== null")  # Help draws before the state is in, which Go to reads.
            return page.evaluate("""() => {
                const box = document.createElement('p');
                box.append(...withDocs("Help's page docs/privacy.md lists it all."));
                const link = box.querySelector('a');
                return { link: [link.textContent, link.getAttribute('href')],
                         privacy: paletteMatch(paletteEntries(), 'privacy').map((e) => e.label),
                         leaves: paletteMatch(paletteEntries(), 'what leaves').map((e) => e.label) };
            }""")

        with mock.patch.object(guide, "DOCS", GUIDE):
            found = self.browse(look)
        self.assertEqual(found["link"], ["What leaves this computer", "#help/privacy"])
        self.assertIn("What leaves this computer", found["privacy"])
        self.assertIn("What leaves this computer", found["leaves"])
        self.assertEqual(found["privacy"].count("What leaves this computer"), 1)

    def test_go_to_finds_every_panel_on_settings_and_every_page_of_the_guide(self):
        # Ctrl+K knew a Settings tab by its title alone, so "pause" and "taxes" found nothing (#664).
        def look(page):
            page.wait_for_function("() => state !== null")
            page.evaluate("showTab('settings')")
            page.wait_for_function("() => document.querySelectorAll('#settings-form .settings-section h2').length > 15")
            found = page.evaluate("""(typed) => Object.fromEntries(typed.map((words) => [words, paletteMatch(paletteEntries(), words).slice(0, 3).map((e) => e.label)]))""",
                                  ["pause", "notifications", "updates", "taxes", "password", "unemployment", "limit", "reply detection", "applying", "housing", "model",
                                   "sponsor", "visa", "ghost", "flags", "export", "spreadsheet", "csv", "excel", "download", "second folder", "restore",
                                   "git", "stop the dashboard", "glossary", "meaning"])
            panels = page.evaluate("""() => [...document.querySelectorAll('#settings-form .settings-section')].flatMap((section) =>
                [...section.querySelectorAll('h2')].map((h2) => `settings/${section.dataset.section} ${h2.textContent}`))""")
            return found, panels, page.evaluate("paletteEntries().map((e) => e.label)")

        with mock.patch.object(guide, "DOCS", GUIDE):
            found, panels, labels = self.browse(look)
            titles = [page["title"] for page in guide.pages()]
        for typed, first in (("pause", "Pause"), ("notifications", "Notifications"), ("updates", "Updates"), ("taxes", "Local taxes at home"), ("password", "Mail"),
                             ("limit", "Limits on Claude calls"), ("reply detection", "Reply detection"), ("applying", "Applying and after"), ("housing", "Housing"),
                             ("model", "Model and effort"), ("sponsor", "Dealbreakers"), ("visa", "Dealbreakers"), ("ghost", "Dealbreakers"), ("flags", "Flags")):
            with self.subTest(typed=typed):
                self.assertEqual(found[typed][0], first, found[typed])
        # What's at the foot of Workspace and backup, and the word people look a word up by (#717).
        for typed in ("export", "spreadsheet", "csv", "excel", "download", "second folder", "restore", "git", "stop the dashboard"):
            with self.subTest(typed=typed):
                self.assertIn("Workspace and backup", found[typed], found[typed])
        for typed in ("glossary", "meaning"):
            with self.subTest(typed=typed):
                self.assertEqual(found[typed][:1], ["Words Pyrite uses"])
        self.assertIn("Unemployment benefits", found["unemployment"])
        # The places come from the server and the panels are drawn by the page, so a panel added to one and not the other fails here.
        named = {f"{place['tab']} {place['label']}" for place in pagestate._places() if place.get("panel")}
        self.assertEqual({panel for panel in panels if not panel.endswith((" Connection", " Claude usage"))}, named)
        self.assertGreater(len(titles), 20)
        self.assertLessEqual(set(titles), set(labels))

    def test_a_setting_chosen_opens_its_tab_at_its_panel(self):
        def look(page):
            page.wait_for_function("() => state !== null")
            went = []
            # The first time Settings isn't loaded yet; after that it's drawn again on each visit.
            for typed in ("pause", "local taxes", "notifications"):
                page.keyboard.press("Control+k")
                page.fill("#palette-input", typed)
                page.keyboard.press("Enter")
                page.wait_for_function("() => document.activeElement.tagName === 'H2' && !settingsLoading")
                page.wait_for_timeout(300)
                went.append(page.evaluate("""() => [document.activeElement.textContent, location.hash, document.activeElement.getBoundingClientRect().top >= 0
                    && document.activeElement.getBoundingClientRect().bottom <= innerHeight]"""))
                page.evaluate("showTab('todo')")
            return went

        self.assertEqual(self.browse(look), [["Pause", "#settings/run", True], ["Local taxes at home", "#settings/relocation", True],
                                             ["Notifications", "#settings/dashboard", True]])

    def test_with_nothing_typed_go_to_lists_views_and_actions_and_says_what_it_finds(self):
        def look(page):
            page.wait_for_function("() => state !== null")
            page.keyboard.press("Control+k")
            empty = page.eval_on_selector_all("#palette-list li", "(all) => all.map((li) => [li.querySelector('.palette-kind')?.textContent || '', li.textContent])")
            page.fill("#palette-input", "zzzz")
            return empty, page.inner_text("#palette-list"), page.get_attribute("#palette-input", "placeholder")

        empty, none, hint = self.browse(look)
        self.assertEqual({kind for kind, _said in empty}, {"View", "Action"})
        # In the box, where it's seen: the list is longer than what shows of it.
        self.assertEqual(hint, "A job, a setting or a page of the guide")
        self.assertIn("Nothing goes by “zzzz”", none)


if __name__ == "__main__":
    unittest.main()
