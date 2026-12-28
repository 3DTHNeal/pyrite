"""What you've typed and not saved isn't lost without a word: on Profile, in a job's Edit form and on Work search (#783,
#887). It's kept, or you're asked first."""
import re
import time
import unittest
import unittest.mock as mock

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, server, settings, steps, tomledit, workspace
from test_add_boxes import SAVE, OnProfile, box
from test_job_panel import Panel
from test_while_saving import Held

TERM = "[aria-label=\"A term that's true of you\"]"
QUERY = "A Workday search"
PASTE = "A careers page address"
CLOSING = "() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))"  # Whether closing the tab asks.
EMPLOYER = "- **Acme Robotics,** Firmware Engineer, Madison, WI, Aug 2020 – Present\n"


def refuse(page):
    """Answers every question no from here on, and gathers them in window.asks."""
    page.evaluate("() => { window.asks = []; window.confirm = (said) => { window.asks.push(said); return false; }; }")


class OnProfileTyped(OnProfile):
    def browse(self, look):
        def quickly(page, go):
            page.set_default_timeout(8000)
            return look(page, go)
        return super().browse(quickly)

    def leave(self, page):
        page.evaluate("() => { location.hash = '#profile/blocked'; }")
        page.wait_for_timeout(300)

    def test_a_term_and_a_search_left_in_their_boxes_are_saved(self):
        def look(page, go):
            for section, label, text in (("skills", TERM, "Kestrel"), ("companies", box(QUERY), "motor control")):
                go(section)
                page.click(label)
                page.keyboard.type(text)
                page.click(SAVE)
                page.wait_for_selector("#toast:has-text('Saved')")

        self.browse(look)
        self.assertIn("Kestrel", profile.read("terms"))
        self.assertIn("motor control", self.config()["workday"]["queries"])

    def test_leaving_or_closing_asks_about_text_not_added(self):
        boxes = (("skills", TERM, "Kestrel"), ("companies", box(QUERY), "motor control"), ("companies", box(PASTE), "acme"),
                 ("achievements", ".profile-builder input >> nth=2", "50 minutes"),
                 ("interview", ".profile-main textarea >> nth=0", "I built it"))

        def look(page, go):
            found = {}
            for section, at, text in boxes:
                go(section)
                page.evaluate("() => document.querySelectorAll('.profile-builder').forEach((d) => { d.open = true; })")
                before = page.evaluate(CLOSING)
                page.locator(at).fill(text)
                closing = page.evaluate(CLOSING)
                refuse(page)
                self.leave(page)
                asked, there = page.evaluate("() => window.asks.length"), page.evaluate("() => location.hash")
                if asked:
                    kept = page.locator(at).input_value()
                else:  # Interview me keeps its answers while you're elsewhere, so it asks only as the tab closes.
                    page.evaluate(f"() => {{ location.hash = '#profile/{section}'; }}")
                    page.wait_for_timeout(400)
                    kept = page.locator(at).input_value()
                found[section, at] = (before, closing, asked, there, kept)
            return found

        found = self.browse(look)
        for section, at, text in boxes:
            with self.subTest(section=section, box=at):
                asks = 0 if section == "interview" else 1
                self.assertEqual(found[section, at], (False, True, asks, "#profile/blocked" if not asks else f"#profile/{section}", text))

    def type_term(self, page):
        """What the box for a term holds once someone has tried to type in it."""
        page.evaluate("(at) => document.querySelector(at).focus()", TERM)
        page.keyboard.type("Kestrel")
        return page.locator(TERM).input_value()

    def test_nothing_is_typed_into_a_section_about_to_be_drawn_again(self):
        """Opening a section, or coming back to the one that was open, reads the profile first. What was typed meanwhile went
        with the old drawing, unasked."""
        def look(page, go):
            found = []
            for way in ("#profile/blocked", "#todo"):
                go("skills")
                held = support.Held(page, "**/api/profile")
                page.evaluate("(at) => { location.hash = at; }", way)
                if way == "#todo":
                    page.wait_for_selector(TERM, state="hidden")
                    page.evaluate("() => { location.hash = '#profile/skills'; }")
                held.out()
                # Another section takes this one's place from the press, so there's no box left to type in.
                found.append(self.type_term(page) if way == "#todo" else page.locator(TERM).count())
                held.go()
                support.settled(page)
                if way == "#todo":
                    found.append(self.type_term(page))  # Drawn again, it takes what you type.
                page.unroute("**/api/profile")
            return found

        self.assertEqual(self.browse(look), [0, "", "Kestrel"])

    def test_of_two_sections_pressed_one_after_the_other_only_the_last_is_drawn(self):
        def look(page, go):
            go("blocked")
            held = support.Held(page, "**/api/profile")
            for section in ("companies", "skills"):
                page.evaluate("(at) => { location.hash = `#profile/${at}`; }", section)
            held.out(2)
            held.waiting.pop(0).continue_()
            page.wait_for_function("() => window.asking === 1")
            early = page.locator(TERM).count()
            held.go()
            support.settled(page)
            return early, self.type_term(page)

        self.assertEqual(self.browse(look), (0, "Kestrel"))

    def test_a_save_with_a_fact_half_built_asks_and_keeps_it(self):
        def look(page, go):
            go("achievements")
            page.evaluate("() => { document.querySelector('.profile-builder').open = true; }")
            page.click("button:has-text('+ Add a section')")
            page.fill("input[aria-label='Section title']", "Robots")
            after = page.locator(".profile-builder input").nth(2)
            after.fill("50 minutes")
            refuse(page)
            page.click(".profile-foot .btn.primary")
            page.wait_for_function("() => window.asks.length")
            return page.evaluate("() => window.asks"), after.input_value(), page.evaluate("() => document.activeElement.closest('.profile-builder') !== null")

        asks, kept, there = self.browse(look)
        self.assertEqual(len(asks), 1)
        self.assertIn("achievement builder", asks[0])
        self.assertEqual((kept, there), ("50 minutes", True))
        self.assertNotIn("Robots", profile.read("facts"))

    def test_text_half_built_alone_says_what_to_do_when_you_save(self):
        def look(page, go):
            go("achievements")
            page.evaluate("() => { document.querySelector('.profile-builder').open = true; }")
            page.locator(".profile-builder input").nth(2).fill("50 minutes")
            found = []
            for guiding in (True, False):  # While setting up, the button goes on to the next section.
                if not guiding:
                    page.evaluate("() => { profileData.guide = null; renderProfile(); }")
                    page.evaluate("() => { document.querySelector('.profile-builder').open = true; toast(''); }")
                    page.locator(".profile-builder input").nth(2).fill("50 minutes")
                refuse(page)
                page.click(".profile-foot .btn.primary")
                page.wait_for_selector("#toast:has-text('achievement builder')")
                found.append((page.evaluate("() => window.asks.length"), page.locator(".profile-builder input").nth(2).input_value(), page.evaluate("location.hash")))
            return found

        self.assertEqual(self.browse(look), [(0, "50 minutes", "#profile/achievements")] * 2)

    def test_a_file_changed_elsewhere_is_said_before_a_fact_half_built(self):
        def look(page, go):
            go("achievements")
            page.evaluate("() => { document.querySelector('.profile-builder').open = true; }")
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Changed elsewhere -->\n")
            page.locator(".profile-builder input").nth(2).fill("50 minutes")
            page.click("button:has-text('+ Add a section')")
            page.fill("input[aria-label='Section title']", "Robots")
            page.wait_for_selector(".profile-review [role=alert]")
            page.click(".profile-foot .btn.primary")
            page.wait_for_timeout(500)
            return page.locator(".profile-review button:has-text('Reload')").is_visible(), "achievement builder" in page.inner_text("#toast")

        self.assertEqual(self.browse(look), (True, False))

    def test_import_facts_counts_what_you_paste(self):
        def look(page, go):
            go("import_facts")
            page.evaluate("() => { toast(''); }")
            before = page.evaluate(CLOSING)
            page.fill("textarea[aria-label='A resume or letter to import']", "I cut boot time.")
            return before, page.evaluate(CLOSING)

        self.assertEqual(self.browse(look), (False, True))

    def test_picking_a_file_leaves_what_you_pasted_counted(self):
        def look(page, go):
            go("import_facts")
            page.fill("textarea[aria-label='A resume or letter to import']", "I cut boot time.")
            page.set_input_files(".profile-main input[type=file]", {"name": "a.txt", "mimeType": "text/plain", "buffer": b"Else"})
            page.wait_for_selector(".profile-suggested")
            return page.input_value("textarea[aria-label='A resume or letter to import']"), page.evaluate(CLOSING)

        with mock.patch.dict(server.PROFILE_WRITES, {"/api/profile/suggest-facts": lambda body: {"suggestions": [], "dropped": 0}}):
            self.assertEqual(self.browse(look), ("I cut boot time.", True))

    def test_a_run_over_lines_you_kept_waits_for_them(self):
        def look(page, go):
            go("interview")
            page.evaluate("""() => { profileFactMemos.interview.suggested = { dropped: 0, suggestions: [{ text: "Built a robot.", quote: "Built a robot.", section: "Robots" }] };
                renderProfile(); }""")
            page.click(".profile-suggestions button:text-is('Keep')")
            page.fill("textarea[aria-label=\"The fact, as you'd keep it\"]", "Built a small robot.")
            page.locator(".profile-main textarea").first.fill("I built it")
            page.click("button:text-is('Draft facts from my answers')")
            page.wait_for_selector("#toast:has-text('kept first')")
            return page.input_value("textarea[aria-label=\"The fact, as you'd keep it\"]"), page.evaluate("() => profileFactMemos.interview.asking || false")

        self.assertEqual(self.browse(look), ("Built a small robot.", False))

    def test_an_answer_changed_while_claude_drafts_is_still_counted(self):
        def drafts(body):
            time.sleep(1)
            return {"suggestions": [], "dropped": []}

        def look(page, go):
            go("interview")
            answer = page.locator(".profile-main textarea").first
            answer.fill("I built it")
            page.click("button:text-is('Draft facts from my answers')")
            page.wait_for_timeout(300)
            answer.fill("I built it in a month")
            page.wait_for_function("() => !profileFactMemos.interview.asking")
            page.wait_for_timeout(200)
            return page.locator(".profile-main textarea").first.input_value(), page.evaluate(CLOSING)

        with mock.patch.dict(server.PROFILE_WRITES, {"/api/profile/suggest-facts": drafts}):
            self.assertEqual(self.browse(look), ("I built it in a month", True))

    # ---- A file that changed meanwhile ----

    # The master resume here has no employer's heading, which no draft passes without, so Work history writes that as well as the
    # Timeline (test_section_history).
    def history(self):
        before, rest = profile.read("facts").replace("\r\n", "\n").split("## Timeline\n", 1)
        settings._write(self.root / "profile" / "facts.md", f"{before}## Timeline\n{EMPLOYER}{rest}")

    def test_a_section_saves_when_only_a_file_it_doesnt_write_changed(self):
        self.history()

        def look(page, go):
            go("history")
            page.fill("input[aria-label='Title']", "Senior Firmware Engineer")
            page.wait_for_selector(".profile-dirty:has-text('unsaved change')")
            settings._write(self.root / "profile" / "search.toml", profile.read("config") + "\n# Changed on Settings\n")
            page.fill("input[aria-label='Place']", "Boston, MA")
            page.wait_for_timeout(600)
            page.click(".profile-foot .btn.primary")
            page.wait_for_selector("#toast:has-text('Saved')")

        self.browse(look)
        self.assertIn("Senior Firmware Engineer", profile.read("facts"))
        self.assertIn("Boston, MA", profile.read("facts"))
        self.assertIn("# Changed on Settings", profile.read("config"))

    def test_a_draft_over_a_changed_file_it_would_write_is_refused(self):
        self.history()
        was = profile.versions()
        view = {**profile.view(), **steps.view()}
        employers = [{"line": e["line"], "name": e["name"], "roles": [dict(r) for r in e["roles"]]} for e in view["timeline"]["employers"]]
        edits = {"employers": employers, "other": view["timeline"]["other"], "expected": view["expected"]}
        employers[0]["roles"][0]["title"] = "Staff Firmware Engineer"
        with self.subTest("the settings, which Work history only reads"):
            settings._write(self.root / "profile" / "search.toml", profile.read("config") + "\n# One\n")
            self.assertEqual(set(steps.draft("history", edits, was)["changes"]), {"facts", "resume"})
        with self.subTest("the settings, which Off limits writes"), self.assertRaises(profile.Conflict):
            steps.draft("offlimits", {"never": {"add": ["Osprey"]}}, was)
        with self.subTest("the master resume, as Master resume and letter saves it in another tab"):
            resume = profile.read("resume")
            settings._write(self.root / "profile" / "resume.md", resume.replace("## Summary", "## Profile", 1))
            self.assertNotEqual(profile.read("resume"), resume)
            with self.assertRaises(profile.Conflict):
                steps.draft("history", edits, was)
            settings._write(self.root / "profile" / "resume.md", resume)
        with self.subTest("the facts"):
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Two -->\n")
            with self.assertRaises(profile.Conflict):
                steps.draft("history", edits, was)

    def test_a_form_that_saved_once_goes_on_from_the_files_it_was_made_from(self):
        self.history()
        was = profile.versions()
        view = {**profile.view(), **steps.view()}
        employers = [{"line": e["line"], "name": e["name"], "roles": [dict(r) for r in e["roles"]]} for e in view["timeline"]["employers"]]
        edits = {"employers": employers, "other": view["timeline"]["other"], "expected": view["expected"]}
        role = employers[0]["roles"][0]
        began, headed = profile.read("facts"), steps.draft("history", edits, was)["changes"]["resume"]
        self.assertIn("#### Firmware Engineer | Madison, WI", headed)
        role["title"] = "Senior Firmware Engineer"
        first = steps.draft("history", edits, was)
        saved = {"versions": profile.write(first["changes"], was, "A test", "history"), "count": first["count"]}
        self.assertEqual(steps.draft("history", edits, was, saved)["count"], 0)
        role["title"], role["place"] = "Staff Firmware Engineer", "Boston, MA"
        rest = steps.draft("history", edits, was, saved)
        self.assertEqual((rest["count"], rest["changes"]["facts"]), (1, began.replace("Firmware Engineer, Madison, WI", "Staff Firmware Engineer, Boston, MA")))
        self.assertIn("-" + EMPLOYER.strip().replace("Firmware", "Senior Firmware"), rest["diffs"][0]["lines"])  # From what's on file now.
        role["title"], role["place"] = "Firmware Engineer", "Madison, WI"
        self.assertEqual(steps.draft("history", edits, was, saved)["changes"], {"facts": began, "resume": headed})
        for wrong in (None, {}, {"versions": "x"}, {"versions": {"facts": "x"}}, {"versions": was}):
            with self.subTest(saved=wrong), self.assertRaises(profile.Conflict):
                steps.draft("history", edits, was, wrong)
        with self.subTest("changed elsewhere since"), self.assertRaises(profile.Conflict):
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\nMore\n")
            steps.draft("history", edits, was, saved)

    def test_the_rest_of_a_form_leaves_the_settings_another_tab_saved(self):
        # Work history only reads the settings, so a save on Settings while it's open doesn't stop it. What's left of the
        # form after its own save goes on from the files that save wrote, and no others.
        self.history()

        def look(page, go):
            go("history")
            before = profile.read("config")
            profile.write({"config": before + "\n# Changed on Settings\n"}, profile.versions(), "Settings")
            held = self.on_history(page, lambda _section: None)
            page.fill("input[aria-label='Place']", "Boston, MA")
            held.go()
            self.left(page)
            changes = page.evaluate("Object.keys(profilePending.changes)")
            page.click(SAVE)
            page.wait_for_function("() => !unsavedWork()")
            return changes
        self.assertEqual(self.browse(look), ["facts", "resume"])
        self.assertIn("Senior Firmware Engineer, Boston, MA", profile.read("facts"))
        self.assertIn("# Changed on Settings", profile.read("config"))

    def test_a_file_changed_as_the_save_is_answered_isnt_taken_for_its_own(self):
        # The answer is made after the files are written, so another save can come between the two.
        self.history()
        page_of = server._profile_page

        def late():
            if "Senior" in profile.read("facts") and "Elsewhere" not in profile.read("facts"):
                settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Elsewhere -->\n")
            return page_of()

        def look(page, go):
            held = self.on_history(page, go)
            page.fill("input[aria-label='Place']", "Boston, MA")
            held.go()
            page.wait_for_selector(".profile-review button:has-text('Reload')")
            return page.input_value("input[aria-label='Place']")
        with mock.patch.object(server, "_profile_page", late):
            self.assertEqual(self.browse(look), "Boston, MA")
        self.assertIn("Elsewhere", profile.read("facts"))

    def test_an_import_read_before_the_section_saved_isnt_put_over_it(self):
        self.history()
        area = "textarea[aria-label='Text under Summary']"

        def look(page, go):
            go("masters")
            page.set_input_files(".profile-import input[type=file]", files=[{"name": "cv.txt", "mimeType": "text/plain", "buffer": b"Sam Rivera\nEngineer\n\nSummary\nBuilds rigs.\n"}])
            page.wait_for_selector(".profile-import-read")
            page.fill(area, "Mine.")
            held = Held(page, "**/api/profile")
            page.click(SAVE)
            held.out()
            page.fill(area, "Mine, and more.")
            held.go()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            support.settled(page)
            page.evaluate("document.querySelectorAll('.profile-import-name input').forEach((el) => el.dispatchEvent(new Event('change')))")
            page.click(".profile-import button:has-text('Save these')")
            page.wait_for_selector(".profile-import .error:has-text('changed after you opened it')")
            return page.input_value(area)
        self.assertEqual(self.browse(look), "Mine, and more.")
        self.assertIn("Mine.", profile.read("resume"))

    def test_a_form_made_before_a_change_the_page_has_since_read_is_refused(self):
        self.history()

        def look(page, go):
            go("history")
            page.fill("input[aria-label='Title']", "Senior Firmware Engineer")
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Elsewhere -->\n")
            page.evaluate("profileReread()")
            page.click(SAVE)
            page.wait_for_selector(".profile-conflict")
            return page.input_value("input[aria-label='Title']")
        self.assertEqual(self.browse(look), "Senior Firmware Engineer")
        self.assertIn("Elsewhere", profile.read("facts"))

    def test_a_file_saved_on_settings_is_said_in_the_footer_and_the_edit_stays(self):
        miles = "input[aria-label='Miles around a city']"

        def look(page, go):
            go("where")
            page.fill(miles, "40")
            page.wait_for_selector(".profile-dirty:has-text('unsaved change')")
            page.evaluate("() => { location.hash = '#settings/ranking'; }")
            page.wait_for_function("() => document.getElementById('view-profile').hidden")
            profile.write({"config": profile.read("config") + "\n# Changed on Settings\n"}, profile.versions(), "Settings")
            page.evaluate("() => { location.hash = '#profile/where'; }")
            page.wait_for_selector(".profile-foot .profile-conflict")
            said = page.locator(".profile-foot").inner_text()
            shown = page.locator(".profile-foot .profile-conflict").count()
            page.click(".profile-foot .btn.primary")  # It can't be saved over the other, so nothing is.
            support.settled(page)
            refuse(page)
            page.click(".profile-foot button:has-text('Reload')")
            page.wait_for_function("() => window.asks.length === 1")
            return said, shown, page.input_value(miles), page.evaluate(CLOSING)

        said, shown, kept, closing = self.browse(look)
        self.assertIn("search.toml changed after you opened it", said)
        self.assertNotIn("No changes", said)
        self.assertEqual((shown, kept, closing), (1, "40", True))
        self.assertIn("# Changed on Settings", profile.read("config"))
        self.assertNotIn("area_miles = 40", profile.read("config"))

    def test_a_refused_value_is_said_in_the_footer_until_its_put_right(self):
        why = ".profile-foot-why"

        def look(page, go):
            found = []
            for guided in (True, False):
                if not guided:
                    (self.root / workspace.SETTING_UP).unlink()
                go("where")
                before = page.locator(why).is_visible()
                page.fill("input[aria-label='Miles around a city']", "500")
                page.wait_for_selector(f"{why}:has-text('from 0 to 100')")
                page.fill("input[aria-label='Miles around a city']", "30")
                page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
                found.append((before, page.locator(why).is_visible(), page.locator(".profile-foot .btn.primary").inner_text()))
                page.click(".profile-foot button:text-is('Discard')")
                support.settled(page)
            return found

        self.assertEqual(self.browse(look), [(False, False, "Save and continue"), (False, False, "Save changes")])

    def test_reload_asks_before_it_drops_what_you_typed(self):
        self.history()

        def look(page, go):
            go("history")
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Changed elsewhere -->\n")
            page.fill("input[aria-label='Title']", "Senior Firmware Engineer")
            page.wait_for_selector(".profile-review button:has-text('Reload')")
            refuse(page)
            page.click(".profile-review button:has-text('Reload')")
            page.wait_for_timeout(300)
            kept = page.input_value("input[aria-label='Title']")
            asks = page.evaluate("() => window.asks")
            page.evaluate("() => { window.confirm = () => true; }")
            page.click(".profile-review button:has-text('Reload')")
            page.wait_for_function("() => document.querySelector(\"input[aria-label='Title']\").value === 'Firmware Engineer'")
            return kept, asks

        kept, asks = self.browse(look)
        self.assertEqual(kept, "Senior Firmware Engineer")
        self.assertEqual(len(asks), 1)
        self.assertIn("lost", asks[0])

    # ---- While a save is on its way ----

    def slowly(self, answer=None):
        write = server.PROFILE_WRITES["/api/profile"]

        def save(body):
            time.sleep(1.2)
            if answer:
                raise answer
            return write(body)
        return mock.patch.dict(server.PROFILE_WRITES, {"/api/profile": save})

    def type_during(self, page, go):
        go("history")
        title = page.locator("input[aria-label='Title']")
        title.fill("Senior Firmware Engineer")
        page.wait_for_selector(".profile-dirty:has-text('unsaved change')")
        page.click(".profile-foot .btn.primary")
        page.wait_for_timeout(300)
        page.evaluate("() => document.querySelector(\"input[aria-label='Place']\").focus()")
        page.keyboard.type("Elsewhere")
        return page.locator("input[aria-label='Place']").input_value(), page.inner_text(".profile-dirty")

    def on_history(self, page, go, title="Senior Firmware Engineer"):
        """Work history with its title changed and the save of it held."""
        go("history")
        page.fill("input[aria-label='Title']", title)
        held = Held(page, "**/api/profile")
        page.click(SAVE)
        return held.out()

    def left(self, page):
        """What's on show once a save is answered: the two boxes, what the foot says, and the section."""
        page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
        support.settled(page)
        return page.input_value("input[aria-label='Title']"), page.input_value("input[aria-label='Place']"), page.inner_text(".profile-dirty"), page.evaluate("location.hash")

    def test_a_field_changed_while_another_saves_stays_unsaved(self):
        # The save is the whole form's, so the next one goes on from what this one put on file (#893).
        for guiding in (True, False):  # Setting up, Save and continue doesn't move on over it.
            with self.subTest(guiding=guiding):
                self.history()

                def look(page, go, guiding=guiding):
                    if not guiding:
                        go("history")
                        page.evaluate("() => { profileData.guide = null; renderProfile(); }")
                    held = self.on_history(page, go)
                    page.fill("input[aria-label='Place']", "Boston, MA")
                    locked = page.locator("#profile-view [inert]").count()
                    held.go()
                    first = self.left(page), profile.read("facts")
                    page.click(SAVE)
                    page.wait_for_function("() => !unsavedWork()")
                    support.settled(page)
                    return locked, *first, profile.read("facts")

                locked, shown, first, second = self.browse(look)
                self.assertEqual((locked, shown), (0, ("Senior Firmware Engineer", "Boston, MA", "1 unsaved change", "#profile/history")))
                self.assertIn("Senior Firmware Engineer, Madison, WI", first)
                self.assertIn("Senior Firmware Engineer, Boston, MA", second)

    def test_the_same_field_changed_again_while_it_saves(self):
        self.history()

        def look(page, go):
            held = self.on_history(page, go)
            title = "input[aria-label='Title']"
            page.focus(title)
            page.keyboard.press("End")
            page.keyboard.type(" II")
            held.go()
            first = self.left(page), "Senior Firmware Engineer, Madison" in profile.read("facts")
            page.keyboard.type("I")  # The keyboard is still in it.
            page.click(SAVE)
            page.wait_for_function("() => !unsavedWork()")
            back = "Senior Firmware Engineer III, Madison" in profile.read("facts")
            return first, back
        self.assertEqual(self.browse(look), ((("Senior Firmware Engineer II", "Madison, WI", "1 unsaved change", "#profile/history"), True), True))

    def test_a_field_put_back_as_it_was_while_it_saves(self):
        self.history()

        def look(page, go):
            held = self.on_history(page, go)
            page.fill("input[aria-label='Title']", "Firmware Engineer")
            held.go()
            shown = self.left(page)
            page.click(SAVE)
            page.wait_for_function("() => !unsavedWork()")
            return shown[0], "Senior" in profile.read("facts")
        self.assertEqual(self.browse(look), ("Firmware Engineer", False))

    def test_three_saves_each_with_more_typed_since(self):
        self.history()

        def look(page, go):
            page.set_default_timeout(20000)
            held = self.on_history(page, go, "One")
            for title in ("Two", "Three"):
                page.fill("input[aria-label='Title']", title)
                held.go()
                self.left(page)
                held = Held(page, "**/api/profile")
                page.click(SAVE)
                held.out()
            held.go()
            page.wait_for_function("() => !unsavedWork()")
            return [line for line in profile.read("facts").splitlines() if "Acme Robotics" in line]
        self.assertEqual(self.browse(look), [EMPLOYER.strip().replace("Firmware Engineer", "Three")])

    def test_a_file_changed_elsewhere_after_the_save_still_refuses_the_rest(self):
        self.history()

        def look(page, go):
            held = self.on_history(page, go)
            page.fill("input[aria-label='Place']", "Boston, MA")
            held.go()
            self.left(page)
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Changed elsewhere -->\n")
            page.fill("input[aria-label='Place']", "Salem, MA")
            page.wait_for_selector(".profile-review button:has-text('Reload')")
            return page.input_value("input[aria-label='Place']")
        self.assertEqual(self.browse(look), "Salem, MA")
        self.assertIn("Changed elsewhere", profile.read("facts"))

    def test_a_refusal_loses_neither_change(self):
        self.history()

        def look(page, go):
            held = self.on_history(page, go)
            page.fill("input[aria-label='Place']", "Boston, MA")
            held.refuse()
            self.left(page)
            said = page.inner_text(".profile-foot .error")
            page.click(SAVE)
            page.wait_for_function("() => !unsavedWork()")
            return said, "Senior Firmware Engineer, Boston, MA" in profile.read("facts")
        self.assertEqual(self.browse(look), ("The disk is full", True))

    def test_a_code_asked_for_what_was_sent_loses_neither_change(self):
        from pyrite import notify
        asked = []

        def look(page, go):
            go("skills")
            page.fill(TERM, "Kestrel")
            held = Held(page, "**/api/profile")
            page.click(SAVE)
            held.out()
            page.fill(TERM, "Osprey")
            held.go()
            page.wait_for_selector(".profile-foot .error:has-text('Save again')")
            first = page.locator(".code-prompt").count(), page.input_value(TERM)
            page.click(SAVE)
            page.wait_for_selector(".code-prompt")
            number = asked[-1]
            page.fill(".code-input", number)
            held = Held(page, "**/api/profile")
            page.click(".code-prompt button:text-is('Confirm')")
            held.out()
            page.fill(TERM, "Merlin")  # And while the code is being checked.
            there = page.locator(".code-prompt").count()
            held.go()
            page.wait_for_selector("#toast:has-text('since you pressed Save')")
            support.settled(page)
            return first, there, page.locator(".code-prompt").count(), page.input_value(TERM), page.evaluate("unsavedWork()")

        def send(title, _body, _code_id):
            asked.append(re.search(r"\d{3} ?\d{3}", title)[0])
            return True

        with mock.patch.object(workspace, "setting_up", return_value=False), mock.patch.object(notify, "send_code", send), \
                mock.patch.object(notify, "private", return_value=True):
            self.assertEqual(self.browse(look), ((0, "Osprey"), 1, 0, "Merlin", True))
        self.assertIn("Osprey", profile.read("terms"))
        self.assertNotIn("Merlin", profile.read("terms"))

    def test_text_typed_into_the_file_itself_while_it_saves(self):
        self.history()

        def look(page, go):
            go("skills")
            page.click("summary:has-text('as text')")
            page.click(".facts-edit")
            area = page.locator(".facts-area")
            area.fill(area.input_value() + "\nKestrel")
            held = Held(page, "**/api/facts")
            page.click(".facts-editing button:text-is('Save')")
            held.out()
            area.focus()
            page.keyboard.press("Control+End")
            page.keyboard.type("\nOsprey")
            held.go()
            page.wait_for_selector("#toast:has-text('since you pressed Save')")
            first = area.input_value().split()[-2:], profile.read("terms").split()[-1]
            page.click(".facts-editing button:text-is('Save')")
            page.wait_for_selector(".facts-editing", state="detached")
            support.settled(page)
            return *first, profile.read("terms").split()[-2:]
        self.assertEqual(self.browse(look), (["Kestrel", "Osprey"], "Kestrel", ["Kestrel", "Osprey"]))

    def test_a_section_cant_be_left_or_discarded_while_it_saves(self):
        self.history()

        def look(page, go):
            self.type_during(page, go)
            off = page.locator(".profile-foot button:text-is('Discard')").is_disabled()
            self.leave(page)
            at = page.evaluate("location.hash")
            page.wait_for_selector("#toast:has-text('Saved')")
            return off, at

        with self.slowly():
            self.assertEqual(self.browse(look), (True, "#profile/history"))
        self.assertIn("Senior Firmware Engineer", profile.read("facts"))

    def test_a_save_answered_while_youre_in_another_view_leaves_you_there(self):
        self.history()
        for name, answer, said in (("saved", None, "Saved"), ("refused", ValueError("The disk is full"), "isn't saved yet")):
            def look(page, go, said=said):
                self.type_during(page, go)
                page.evaluate("() => { location.hash = '#todo'; }")
                page.wait_for_selector(f"#toast:has-text(\"{said}\")")
                page.wait_for_timeout(300)
                at = page.evaluate("location.hash")  # To do's own address is the bare page.
                page.evaluate("() => { location.hash = '#profile/history'; }")
                page.wait_for_timeout(500)
                return at, page.input_value("input[aria-label='Title']"), page.evaluate("() => document.querySelector('.profile-work').inert"), page.inner_text(".profile-dirty")

            with self.subTest(name), self.slowly(answer):
                at, title, inert, foot = self.browse(look)
                self.assertEqual((at, title, inert), ("", "Senior Firmware Engineer", False))
                self.assertNotIn("Saving", foot)
            settings._write(self.root / "profile" / "facts.md", profile.read("facts").replace("Senior Firmware Engineer", "Firmware Engineer"))

    def test_a_save_that_fails_gives_the_form_back(self):
        self.history()

        def look(page, go):
            self.type_during(page, go)
            page.wait_for_selector(".profile-foot .error:has-text('The disk is full')")
            page.fill("input[aria-label='Place']", "Boston, MA")
            return page.input_value("input[aria-label='Title']"), page.inner_text(".profile-dirty")

        with self.slowly(ValueError("The disk is full")):
            title, said = self.browse(look)
        self.assertEqual(title, "Senior Firmware Engineer")
        self.assertIn("nsaved change", said)

    def test_an_edit_made_while_a_code_is_asked_for_takes_the_code_away(self):
        # The code confirms what was sent. Saving that would drop what was typed since.
        from pyrite import confirm

        def look(page, go):
            go("skills")
            page.fill(TERM, "Kestrel")
            page.click(SAVE)
            page.wait_for_selector(".code-prompt")
            page.fill(TERM, "Osprey")
            page.wait_for_timeout(500)
            return page.locator(".code-prompt").count(), page.locator(SAVE).is_enabled(), page.inner_text(".profile-dirty")

        with mock.patch.object(workspace, "setting_up", return_value=False), mock.patch.object(confirm, "notify", return_value=True, create=True):
            count, able, said = self.browse(look)
        self.assertEqual((count, able), (0, True))
        self.assertIn("nsaved change", said)

    # ---- Work search ----

    def claim(self, **rule):
        text = profile.read("config")
        for key, value in {"claiming": True, **rule}.items():
            text = tomledit.set_value(text, "work_search", key, value)
        settings._write(self.root / "profile" / "search.toml", text)

    def work(self, page, go):
        go("skills")
        page.evaluate("() => { location.hash = '#worksearch'; }")
        page.wait_for_selector("#work-log-panel")

    def test_what_you_type_while_work_search_saves_isnt_dropped(self):
        self.claim()

        def look(page, go):
            self.work(page, go)
            page.fill(box("Employer or event"), "Acme job fair")
            held = Held(page, "**/api/work-search/log")
            page.press(box("Employer or event"), "Enter")
            held.out()
            page.fill(box("Employer or event"), "Osprey job fair")
            page.fill("#work-rule-panel input[aria-label='Activities a week']", "4")
            held.go()
            page.wait_for_selector("#worksearch-view td:has-text('Acme job fair')")
            kept = page.input_value(box("Employer or event")), page.evaluate("() => document.activeElement.closest('#work-rule-panel') !== null")
            page.click("button:text-is('Log it')")
            page.wait_for_selector("#worksearch-view td:has-text('Osprey job fair')")
            support.settled(page)
            return *kept, page.input_value(box("Employer or event")), page.input_value("#work-rule-panel input[aria-label='Activities a week']")
        self.assertEqual(self.browse(look), ("Osprey job fair", True, "", "4"))

    def test_the_rule_changed_again_while_it_saves(self):
        self.claim()
        week = "#work-rule-panel input[aria-label='Activities a week']"

        def look(page, go):
            self.work(page, go)
            page.fill(week, "4")
            held = Held(page, "**/api/work-search/rule")
            page.click("button:text-is('Save the rule')")
            held.out()
            page.fill(week, "5")
            held.go()
            kept = page.input_value(week), page.evaluate(CLOSING)
            page.click("button:text-is('Save the rule')")
            page.wait_for_selector("#worksearch-view strong:has-text('5 activities a week')")
            return kept, page.evaluate(CLOSING)
        self.assertEqual(self.browse(look), (("5", True), False))

    def test_a_rule_changed_elsewhere_before_the_page_reads_it_again(self):
        # What's typed since goes over the rule as this save left it, not as another tab did a moment later.
        self.claim()
        week = "#work-rule-panel input[aria-label='Activities a week']"

        def look(page, go):
            self.work(page, go)
            page.fill(week, "4")
            held = Held(page, "**/api/work-search/rule")
            page.click("button:text-is('Save the rule')")
            held.out()
            page.fill(week, "5")

            def first(route):
                config = profile.read("config")
                if "per_week = 4" in config:
                    settings._write(self.root / "profile" / "search.toml", config.replace("per_week = 4", "per_week = 9"))
                route.continue_()
            page.route("**/api/work-search", first)
            held.go()
            page.click("button:text-is('Save the rule')")
            page.wait_for_selector("#worksearch-error:has-text('changed somewhere else')")
            return page.input_value(week)
        self.assertEqual(self.browse(look), "5")
        self.assertIn("per_week = 9", profile.read("config"))

    def test_another_activitys_change_asks_first(self):
        self.claim()

        def look(page, go):
            self.work(page, go)
            for name in ("Acme fair", "Osprey fair"):
                page.fill(box("Employer or event"), name)
                page.click("button:text-is('Log it')")
                page.wait_for_selector(f"#worksearch-view td:has-text('{name}')")
            change = "#worksearch-view tr:has-text('{}') button:text-is('Change')"
            page.click(change.format("Acme"))
            page.fill(box("Employer or event"), "Acme fair, day two")
            refuse(page)
            page.click(change.format("Osprey"))
            kept = page.input_value(box("Employer or event"))
            asks = page.evaluate("() => window.asks.length")
            page.evaluate("() => { window.confirm = () => true; }")
            page.click(change.format("Osprey"))
            page.click("#work-log-panel button:text-is('Cancel')")
            return kept, asks, page.evaluate(CLOSING)

        self.assertEqual(self.browse(look), ("Acme fair, day two", 1, False))

    def test_an_activity_the_weeks_no_longer_list_keeps_your_change(self):
        self.claim(per_week=3)

        def look(page, go):
            self.work(page, go)
            page.fill(box("Employer or event"), "Acme fair")
            page.click("button:text-is('Log it')")
            page.click("#worksearch-view tr:has-text('Acme fair') button:text-is('Change')")
            page.fill(box("Employer or event"), "Acme fair, day two")
            page.evaluate("() => { workData.weeks.forEach((w) => { w.activities = []; }); renderWorkSearch(); }")
            kept = page.input_value(box("Employer or event"))
            page.click("#work-log-panel button:text-is('Save changes')")
            page.wait_for_selector("#worksearch-view td:has-text('day two')")
            return kept, page.evaluate(CLOSING)

        self.assertEqual(self.browse(look), ("Acme fair, day two", False))

    def test_an_activity_logged_while_the_tab_is_read_shows(self):
        self.claim()
        from pyrite import worksearch
        view = worksearch.view

        def slow(*args, **kwargs):
            found = view(*args, **kwargs)
            time.sleep(0.8)
            return found

        def look(page, go):
            self.work(page, go)
            page.fill(box("Employer or event"), "Acme fair")
            page.evaluate("() => { loadWorkSearch(); }")
            page.wait_for_timeout(100)
            page.click("button:text-is('Log it')")
            page.wait_for_selector("#worksearch-view td:has-text('Acme fair')")
            return page.input_value(box("Employer or event"))

        with mock.patch.object(worksearch, "view", slow):
            self.assertEqual(self.browse(look), "")

    def test_text_no_page_shows_holds_nothing_up(self):
        self.claim()

        def look(page, go):
            self.work(page, go)
            page.fill(box("Employer or event"), "Acme job fair")
            before = page.evaluate(CLOSING)
            page.evaluate("() => { state.work_search_on = false; }")
            return before, page.evaluate(CLOSING)

        self.assertEqual(self.browse(look), (True, False))

    def test_a_rule_changed_elsewhere_isnt_replaced_without_a_word(self):
        self.claim(per_week=3)

        def look(page, go):
            self.work(page, go)
            page.fill(box("Activities a week"), "4")
            page.evaluate("() => { location.hash = '#todo'; }")
            self.claim(per_week=6)
            page.evaluate("() => { location.hash = '#worksearch'; }")
            page.wait_for_selector("#work-rule-panel strong:has-text('6 activities')")
            page.click("button:text-is('Save the rule')")
            page.wait_for_selector("#worksearch-error:has-text('somewhere else')")
            self.assertEqual(page.locator("#work-rule-panel button:text-is('Cancel')").count(), 1)
            typed, held = page.input_value(box("Activities a week")), self.config()["work_search"]["per_week"]
            page.click("button:text-is('Save the rule')")
            page.wait_for_selector("#worksearch-view strong:has-text('4 activities')")
            return typed, held

        self.assertEqual(self.browse(look), ("4", 6))
        self.assertEqual(self.config()["work_search"]["per_week"], 4)

    def test_a_lookup_keeps_your_claims_first_day(self):
        self.claim(per_week=3)
        found = {"state": "running", "for": "Wisconsin", "started_at": "2026-12-01T00:00:00+00:00", "report": None, "detail": ""}
        rule = {"per_week": 4, "employer_contacts": None, "other_activities": None, "week_starts": "sunday", "sources": [1]}
        done = {**found, "state": "done", "report": {"state": "Wisconsin", "generated_at": "2026-12-01T00:00:00+00:00", "rule": rule, "sections": [],
            "sources": [{"n": 1, "title": "The state", "url": "https://example.gov/rule", "publisher": "", "date": ""}]}}

        def look(page, go):
            self.work(page, go)
            page.evaluate("(r) => { workData.research = r; renderWorkSearch(); }", found)
            claim = page.locator(box("The first day of your claim"))
            claim.focus()
            page.keyboard.type("12")
            # The look at how it's going comes round while the date is half typed.
            page.evaluate("() => workRead(true)")
            page.keyboard.type("01" + "2026")
            typed = claim.input_value()
            page.evaluate("(r) => { document.activeElement.blur(); workData.research = r; renderWorkSearch(); }", done)
            page.click("button:text-is('Use this rule')")
            page.wait_for_selector("#work-rule-panel strong:has-text('4 activities')")
            return typed, page.input_value(box("The first day of your claim")), page.evaluate(CLOSING)

        self.assertEqual(self.browse(look), ("2026-12-01", "2026-12-01", True))

    def test_work_search_keeps_what_you_typed(self):
        self.claim()
        employer, note, week = box("Employer or event"), "#worksearch-view textarea[aria-label='Notes']", box("Activities a week")

        def look(page, go):
            self.work(page, go)
            page.fill(week, "4")
            page.select_option("select[aria-label='What you did']", index=1)
            kind = page.input_value("select[aria-label='What you did']")
            page.fill(employer, "Acme job fair")
            page.fill(note, "Met two teams")
            closing = page.evaluate(CLOSING)
            page.evaluate("() => { location.hash = '#todo'; }")
            page.wait_for_timeout(300)
            page.evaluate("() => { location.hash = '#worksearch'; }")
            page.wait_for_timeout(600)
            back = (page.input_value(employer), page.input_value(note), page.input_value(week), page.input_value("select[aria-label='What you did']") == kind)
            page.click("button:text-is('Log it')")
            page.wait_for_selector("#worksearch-view td:has-text('Acme job fair')")
            logged = (page.input_value(employer), page.input_value(note), page.input_value(week))
            page.click("button:text-is('Save the rule')")
            page.wait_for_selector("#worksearch-view strong:has-text('4 activities a week')")
            saved = page.evaluate(CLOSING)
            page.click("#worksearch-view button:text-is('Change') >> nth=-1")
            page.fill(employer, "Another fair")
            page.click("#work-log-panel button:text-is('Cancel')")
            return closing, back, logged, saved, page.input_value(employer), page.evaluate(CLOSING)

        closing, back, logged, saved, cancelled, after = self.browse(look)
        self.assertTrue(closing)
        self.assertEqual(back, ("Acme job fair", "Met two teams", "4", True))
        self.assertEqual(logged, ("", "", "4"))  # What was logged is cleared, and the rule not saved yet stays.
        self.assertFalse(saved)
        self.assertEqual((cancelled, after), ("", False))


class EditForm(Panel):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET source_key = 'manual' WHERE id = ?", (self.job,))
        self.conn.commit()

    def edit(self, page):
        page.evaluate("() => { const more = document.querySelector('.job-actions details.more'); if (more) more.open = true; }")
        page.click("#drawer button:text-is('Edit posting'), #drawer button:text-is('Edit')")

    def described(self, text):
        self.conn.execute("UPDATE jobs SET description = ? WHERE id = ?", (text, self.job))
        self.conn.commit()

    def test_an_edit_saved_elsewhere_meanwhile_isnt_unsaved(self):
        text = "#drawer .edit-form textarea"

        def look(page, _dialogs):
            self.edit(page)
            page.fill(text, "The same words.")
            self.described("The same words.")
            page.evaluate("async () => { await refresh(); await openJob(openJobId); }")
            page.wait_for_timeout(300)
            return page.locator(text).count() and page.locator(text).is_visible(), page.evaluate(CLOSING)

        self.assertEqual([bool(each) for each in self.panel(look)], [False, False])

    def test_text_for_a_box_thats_gone_is_shown_to_copy(self):
        def look(page, _dialogs):
            self.edit(page)
            page.fill("#drawer .edit-form textarea", "Pasted by hand.")
            page.evaluate("""() => { const job = state.jobs.find((j) => j.id === openJobId);
                showEditForm({ ...job, added_by_you: false, text_editable: false }, true); }""")
            return page.input_value("#drawer .edit-form textarea"), page.evaluate("() => document.querySelector('#drawer .edit-form textarea').readOnly")

        self.assertEqual(self.panel(look), ("Pasted by hand.", True))

    def test_what_you_type_while_an_edit_saves_isnt_dropped(self):
        text = "#drawer .edit-form textarea"

        def look(page, _dialogs):
            self.edit(page)
            page.fill(text, "Pasted by hand.")
            held = Held(page, "**/api/job/*/action")
            page.click("#drawer .edit-form button:text-is('Save changes')")
            held.out()
            page.fill(text, "Pasted by hand. And the rest.")
            held.go()
            return page.input_value(text), page.evaluate(CLOSING)

        self.assertEqual(self.panel(look), ("Pasted by hand. And the rest.", True))
        self.assertEqual(self.conn.execute("SELECT description FROM jobs WHERE id = ?", (self.job,)).fetchone()[0], "Pasted by hand.")

    def test_edit_keeps_what_you_typed_until_you_save_or_cancel(self):
        text = "#drawer .edit-form textarea"

        def look(page, _dialogs):
            self.edit(page)
            page.fill(text, "A long posting, pasted by hand.")
            closing = page.evaluate(CLOSING)
            page.click("#drawer [role=tab]:text-is('Overview')")
            page.fill("#drawer textarea[aria-label='Your notes']", "Called them.")
            page.click("#drawer button:text-is('Save notes')")
            page.wait_for_timeout(800)
            redrawn = page.input_value(text) if page.locator(text).is_visible() else None
            page.click("#drawer .edit-form button:text-is('Cancel')")
            cancelled = page.evaluate(CLOSING)
            self.edit(page)
            again = page.input_value(text)
            page.fill(text, "The posting, once more.")
            page.click("#drawer .edit-form button:text-is('Save changes')")
            page.wait_for_function("() => !document.querySelector('#drawer .edit-form:not([hidden])')")
            return closing, redrawn, cancelled, again, page.evaluate(CLOSING)

        self.assertEqual(self.panel(look), (True, "A long posting, pasted by hand.", False, "A posting.", False))
        self.assertEqual(self.conn.execute("SELECT description FROM jobs WHERE id = ?", (self.job,)).fetchone()[0], "The posting, once more.")


if __name__ == "__main__":
    unittest.main()
