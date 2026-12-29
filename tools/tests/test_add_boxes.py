"""What's typed in a box that adds to a list on Profile, and left there without pressing Add: it's added when you leave the
box or save, unless it's a pattern, which may be half typed (#709). And a role type with no title says so where the title
goes, and opens ready to fill in while there are none (#714)."""
import tempfile
import threading
import tomllib
import unittest
import unittest.mock as mock
from pathlib import Path

import support

from pyrite import doctor, pagestate, profile, server, store, workspace
from pyrite.sections import roles

SAVE = ".profile-foot button:has-text('Save')"
TITLE = "A job title, such as data engineer"
SKILL = "A skill, such as Python or data pipelines"
PLACE = "A place, such as Springfield, IL"


def box(label):
    return f"input[aria-label='{label}']"


class OnProfile(unittest.TestCase):
    """A new workspace, and its Profile sections in Chromium. Skips without Playwright."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "ws"
        workspace._make_blank(self.root / "profile", "Jordan Lee")
        workspace._start_setup(self.root)
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "ROOT", self.root),
                        mock.patch.object(pagestate, "ROOT", self.root),
                        mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
                        mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db"),
                        mock.patch.object(doctor, "mail_check", return_value={"ok": None, "what": "Off", "fix": ""}),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        (self.root / "data").mkdir(exist_ok=True)
        store.connect(self.root / "data" / "pyrite.db").close()

    def config(self):
        return tomllib.loads(profile.read("config"))

    def browse(self, look):
        """`look(page, go)`, where `go(section)` opens one afresh. A question the page asks is answered yes, and kept in
        self.asked."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.asked = []
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.add_init_script(support.COUNT_ASKS)
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.on("dialog", lambda dialog: (self.asked.append(dialog.message), dialog.accept()))

                def go(section):
                    page.goto("about:blank")
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#profile/{section}")
                    page.wait_for_selector(".profile-foot")
                    page.wait_for_load_state("networkidle")
                found = look(page, go)
            finally:
                browser.close()
        self.assertEqual(errors, [])
        return found


class AddBoxes(OnProfile):
    def chips(self, page, label):
        """The words in the list a box adds to."""
        return page.locator(box(label)).evaluate(
            "(el) => [...el.closest('.stack').querySelectorAll('.profile-chip > span')].map((s) => s.textContent)")

    # ---- Left without pressing Add ----

    def test_a_title_and_a_skill_left_in_their_boxes_are_saved(self):
        def look(page, go):
            go("roles")
            page.click("button:has-text('+ Add a role type')")
            page.fill("input[aria-label='Role type']", "Firmware")
            page.click(box(TITLE))
            page.keyboard.type("firmware engineer")
            page.click(SAVE)  # Straight from the box, with the mouse.
            page.wait_for_function("() => !location.hash.endsWith('roles')")
            go("roles")
            page.click(box(SKILL))
            page.keyboard.type("Python")
            page.wait_for_selector(SAVE)  # It says there's something to save as soon as there is.
            page.click(SAVE)
            page.wait_for_function("() => !location.hash.endsWith('roles')")

        self.browse(look)
        self.assertEqual([(t["name"], t["titles"]) for t in self.config()["track"]], [("Firmware", ["firmware engineer"])])
        self.assertIn("Python", str(self.config()["scoring"]["keywords"]))
        self.assertEqual(self.asked, [])

    PLAIN = (
        ("where", PLACE, "Westbrook, IL", "Add place", lambda cfg: cfg["location"]["places"]),
        ("offlimits", "A name to block", "Osprey", "Block it", lambda cfg: cfg["guard"]["forbidden"]),
        ("offlimits", "A skill or claim to block", "Fortran", "Block it", lambda cfg: cfg["guard"]["unsupported"]),
        ("ai_usage", "you@example.com", "jordan@example.com", "Add email", lambda cfg: cfg["ai_usage"]["authors"]),
        ("ai_usage", "A folder, such as ~/code/my-project", "~/code/rover", "Add repository", lambda cfg: cfg["ai_usage"]["repos"]),
    )

    def test_every_plain_box_is_saved_as_it_was_left(self):
        def look(page, go):
            for section, label, text, _button, _saved in self.PLAIN:
                go(section)
                page.click(box(label))
                page.keyboard.type(text)
                page.click(SAVE)
                page.wait_for_selector("#toast:has-text('Saved')")

        self.browse(look)
        for section, label, text, _button, saved in self.PLAIN:
            with self.subTest(section=section, box=label):
                self.assertIn(text.lower().split(",")[0], str(saved(self.config())).lower())

    def test_each_way_of_leaving_adds_it_once(self):
        def look(page, go):
            seen = {}
            for section, label, text, button, _saved in self.PLAIN:
                go(section)
                add = page.locator(".profile-add", has=page.locator(box(label))).locator("button")
                self.assertEqual(add.inner_text(), button)

                def way(name, act, label=label, text=text, section=section):
                    page.click(box(label))
                    page.keyboard.type(text)
                    act()
                    page.wait_for_timeout(60)
                    seen[section, label, name] = (self.chips(page, label).count(text), page.input_value(box(label)))
                    page.click(f"button[aria-label=\"Don't add {text}\"]")
                    self.assertEqual(self.chips(page, label).count(text), 0)

                def tab(label=label, text=text):
                    page.keyboard.press("Tab")  # To Add, which is still in the box.
                    self.assertEqual(page.input_value(box(label)), text)
                    page.keyboard.press("Tab")

                def tab_and_press():
                    page.keyboard.press("Tab")
                    page.keyboard.press("Enter")
                way("Enter", lambda: page.keyboard.press("Enter"))
                way("Add", add.click)
                way("Tab to Add, and Enter", tab_and_press)
                way("Tab past Add", tab)
                way("Shift and Tab", lambda: page.keyboard.press("Shift+Tab"))
                way("a click elsewhere", lambda: page.click(".profile-stage-head h2"))
            return seen

        for way, found in self.browse(look).items():
            with self.subTest(way):
                self.assertEqual(found, (1, ""))

    def test_a_pattern_is_never_added_half_typed(self):
        # Words to drop takes plain words and patterns both, so only what's plainly words goes in by itself.
        boxes = (("where", "A pattern, such as springfield[\\\\s,]*il\\\\b", "spring", False),
                 ("offlimits", "A pattern, such as \\\\bOsprey\\\\b", "Osp", False),
                 ("roles", "Such as sales", "sales (?:rep", False),
                 ("roles", "Such as sales", "night shift", True))

        def look(page, go):
            seen = []
            for section, label, text, _added in boxes:
                go(section)
                page.evaluate("() => document.querySelectorAll('.profile-main details').forEach((d) => { d.open = true; })")
                page.locator(box(label)).first.focus()
                page.keyboard.type(text)
                page.keyboard.press("Tab")
                page.keyboard.press("Tab")
                page.wait_for_timeout(400)
                there = page.locator(box(label)).first
                seen.append((text in page.locator(".profile-chip.new").all_inner_texts().__str__(), there.input_value()))
                there.fill("")
            return seen

        for (section, _label, text, added), found in zip(boxes, self.browse(look), strict=True):
            with self.subTest(section=section, text=text):
                self.assertEqual(found, (added, "" if added else text))

    def words_to_drop(self, page, go, text):
        """Roles you want with this typed in Words to drop, and the focus still there."""
        go("roles")
        page.evaluate("() => document.querySelectorAll('.profile-main details').forEach((d) => { d.open = true; })")
        page.locator(box("Such as sales")).first.focus()
        page.keyboard.type(text)

    def test_words_with_a_plus_or_a_bracket_are_kept_as_words(self):
        # Left in the box, or added with its button: the same words, matched as they're written (#724).
        cases = (("C++ intern", "Embedded C++ Intern", "C Intern"), ("Embedded C++", "Embedded C++ Engineer", "Embedded C Engineer"),
                 ("engineer (contract)", "Engineer (Contract), Robotics", "Engineer, Contract Robotics"),
                 ("(temp) engineer", "(Temp) Engineer", "Temp Engineer"))

        def look(page, go):
            seen = []
            for button in (False, True):
                for text, _drops, _keeps in cases:
                    self.words_to_drop(page, go, text)
                    if button:
                        page.keyboard.press("Enter")
                    page.click(".profile-foot .btn.primary")
                    page.wait_for_selector("#toast:has-text('Saved')")
                    seen.append(self.config()["scoring"]["exclude_titles"][-1])
                    go("roles")
                    chip = page.locator(".profile-chip", has=page.locator(f"span:text-is('{text}')"))
                    page.evaluate("() => document.querySelectorAll('.profile-main details').forEach((d) => { d.open = true; })")
                    seen.append(chip.count())
                    chip.get_by_role("button").click()  # Taken off again, so the next is a change.
                    page.click(".profile-foot .btn.primary")
                    page.wait_for_selector("#toast:has-text('Saved')")
            return seen

        found = self.browse(look)
        self.assertEqual(found[:8], found[8:])
        for (text, drops, keeps), pattern, shown in zip(cases, found[::2], found[1::2], strict=False):
            with self.subTest(text=text, pattern=pattern):
                self.assertEqual(shown, 1)
                excluded = lambda title, pattern=pattern: roles.try_title(title, {"scoring": {"exclude_titles": [pattern]}})["excluded"]
                self.assertTrue(excluded(drops))
                self.assertIsNone(excluded(keeps))

    def test_a_pattern_left_in_a_box_keeps_you_there_and_says_so(self):
        text = "sales (?:rep"

        def look(page, go):
            self.words_to_drop(page, go, text)
            page.evaluate("() => document.querySelectorAll('.profile-main details').forEach((d) => { d.open = false; })")
            page.click(".profile-foot .btn.primary")
            page.wait_for_selector("#toast:has-text('reads as a pattern')")
            support.settled(page)
            there = page.locator(box("Such as sales")).first
            found = (page.evaluate("() => profileAt"), there.input_value(), page.evaluate("() => document.activeElement.value"),
                     page.locator("#toast").inner_text(), there.is_visible())
            there.fill("")
            page.click(".profile-foot .btn.primary")  # Cleared, it goes on.
            page.wait_for_function("() => profileAt !== 'roles'")
            return found

        at, kept, focused, said, visible = self.browse(look)
        self.assertEqual((at, kept, focused, visible), ("roles", text, text, True))
        self.assertIn(f"“{text}” reads as a pattern", said)
        self.assertIn("press Add", said)

    def test_a_button_pressed_from_the_box_keeps_what_was_typed(self):
        # Adding it draws the list again and moves the page under the mouse, so the press must still land, and a button
        # that draws the role types again must not throw the text away.
        def look(page, go):
            go("roles")
            page.click("button:has-text('+ Add a role type')")
            page.fill("input[aria-label='Role type']", "Firmware")
            page.click(box(TITLE))
            page.keyboard.type("firmware engineer")
            page.click("button:has-text('+ Add a role type')")
            page.wait_for_timeout(100)
            return self.chips(page, TITLE) if page.locator(box(TITLE)).count() == 1 else page.locator(
                ".profile-employer .profile-chip > span").all_inner_texts(), page.locator("input[aria-label='Role type']").count()

        self.assertEqual(self.browse(look), (["firmware engineer"], 2))

    def test_a_click_on_the_words_under_the_box_doesnt_take_the_title_off_again(self):
        # They were a <label>, which passes the click on to the first button in it: the new title's own cross.
        def look(page, go):
            go("roles")
            page.click("button:has-text('+ Add a role type')")
            page.click(box(TITLE))
            page.keyboard.type("firmware engineer")
            page.click("text=Each matches as whole words")
            page.wait_for_timeout(100)
            return self.chips(page, TITLE)

        self.assertEqual(self.browse(look), ["firmware engineer"])

    def test_another_window_isnt_leaving_the_box(self):
        def look(page, go):
            go("where")
            page.click(box(PLACE))
            page.keyboard.type("West")
            # As the browser tells the page when its window stops being the one in front.
            page.locator(box(PLACE)).evaluate("(el) => el.dispatchEvent(new FocusEvent('focusout', { bubbles: true }))")
            page.wait_for_timeout(100)
            return page.input_value(box(PLACE)), self.chips(page, PLACE)

        self.assertEqual(self.browse(look), ("West", []))

    def test_going_elsewhere_with_text_in_a_box_asks_first(self):
        def look(page, go):
            go("where")
            page.click(box(PLACE))
            page.keyboard.type("Westbrook, IL")
            page.evaluate("() => { location.hash = '#profile/roles'; }")
            page.wait_for_function("() => document.querySelector('#profile-view h2').textContent === 'Roles you want'")

        self.browse(look)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("Leave without saving?", self.asked[0])

    # ---- A role type with something missing ----

    def test_a_role_with_no_title_puts_you_in_its_title_box(self):
        def look(page, go):
            go("roles")
            page.click("button:has-text('+ Add a role type')")
            page.fill("input[aria-label='Role type']", "Firmware")
            page.click(".profile-foot .btn.primary")
            page.wait_for_function("(l) => document.activeElement.getAttribute('aria-label') === l", arg=TITLE, timeout=5000)
            page.wait_for_timeout(300)
            said = page.evaluate("() => document.getElementById(document.activeElement.getAttribute('aria-describedby')).textContent")
            under = page.evaluate("""() => { const at = document.activeElement.getBoundingClientRect();
                const why = document.getElementById(document.activeElement.getAttribute('aria-describedby')).getBoundingClientRect();
                return why.top >= at.bottom - 1 && why.top - at.bottom < 40 && at.top > 0
                  && why.bottom < document.querySelector('.profile-foot').getBoundingClientRect().top; }""")
            page.keyboard.type("firmware engineer")
            page.keyboard.press("Enter")
            page.wait_for_selector(".profile-review details")
            return said, under, page.locator(".profile-employer .error").all_inner_texts(), page.evaluate("location.hash")

        said, under, after, at = self.browse(look)
        self.assertEqual(said, "Add at least one job title.")
        self.assertTrue(under)
        self.assertEqual([why for why in after if why.strip()], [])
        self.assertEqual(at, "#profile/roles")

    def test_a_title_with_no_name_puts_you_in_the_name(self):
        def look(page, go):
            go("roles")
            page.click("button:has-text('+ Add a role type')")
            page.fill(box(TITLE), "firmware engineer")
            page.click(".profile-foot .btn.primary")
            page.wait_for_function("() => document.activeElement.getAttribute('aria-label') === 'Role type'", timeout=5000)
            return (page.evaluate("() => document.getElementById(document.activeElement.getAttribute('aria-describedby')).textContent"),
                    self.chips(page, TITLE))

        self.assertEqual(self.browse(look), ("Add a name.", ["firmware engineer"]))

    # ---- The page as it opens with no role type (#714) ----

    def test_with_no_role_type_one_is_open_on_its_name(self):
        def look(page, go):
            go("roles")
            opened = page.evaluate("() => document.activeElement.getAttribute('aria-label')")
            review = page.inner_text(".profile-review")
            foot = page.inner_text(".profile-foot")
            # The boxes in sight, besides those for adding to a list and trying a title.
            boxes = page.evaluate("() => [...document.querySelectorAll('.profile-main input[type=text], .profile-main textarea')]"
                                  ".filter((el) => el.checkVisibility()).map((el) => el.getAttribute('aria-label') || el.placeholder)")
            page.click("button:has-text('+ Add a role type')")  # The one that's open is still blank, so it's that one.
            page.wait_for_timeout(100)
            again = (page.locator("input[aria-label='Role type']").count(), page.evaluate("() => document.activeElement.getAttribute('aria-label')"))
            page.click(".profile-foot .btn.primary")  # Nothing's changed, so it goes on and saves nothing.
            page.wait_for_function("() => !location.hash.endsWith('roles')")
            return opened, review, foot, boxes, again

        before = profile.versions()
        opened, review, foot, boxes, again = self.browse(look)
        self.assertEqual(opened, "Role type")
        self.assertIn("No changes yet", review)
        self.assertNotIn("Save", foot)
        self.assertEqual(boxes, ["Role type", TITLE, SKILL, "A job title to try"])
        self.assertEqual(again, (1, "Role type"))
        self.assertEqual(profile.versions(), before)
        self.assertEqual(self.asked, [])

    def test_whats_for_the_daily_run_is_under_advanced(self):
        lead = "input[aria-label='What drafts lead with for Firmware']"

        def look(page, go):
            go("roles")
            page.fill("input[aria-label='Role type']", "Firmware")
            page.click(box(TITLE))
            page.keyboard.type("firmware engineer")
            page.click(".profile-main summary:text-is('Advanced')")
            page.fill("textarea[aria-label='Roles so far']", "Staff firmware roles.")
            page.fill(lead, "the bootloader work leads")
            page.click(SAVE)
            page.wait_for_function("() => !location.hash.endsWith('roles')")
            go("roles")
            focus = page.evaluate("() => document.activeElement.tagName")
            shut = page.locator(lead).is_visible()
            page.click(".profile-main summary:text-is('Advanced')")
            said = page.input_value(lead)
            page.fill("input[aria-label='Role type']", "Embedded")  # Follows the name as you type it.
            return focus, shut, said, page.locator("input[aria-label='What drafts lead with for Embedded']").input_value()

        self.assertEqual(self.browse(look), ("H2", False, "the bootloader work leads", "the bootloader work leads"))
        notes = profile.read("run_notes")
        self.assertIn("**Roles so far:** Staff firmware roles.", notes)
        self.assertIn("*Firmware:* the bootloader work leads", notes)


if __name__ == "__main__":
    unittest.main()
