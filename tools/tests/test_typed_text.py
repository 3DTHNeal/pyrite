"""What you've typed and not saved isn't lost without a word: on Profile, in a job's Edit form and on Work search (#783,
#887). It's kept, or you're asked first."""
import time
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, server, settings, steps, tomledit
from test_add_boxes import SAVE, OnProfile, box
from test_job_panel import Panel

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
            self.assertEqual(set(steps.draft("history", edits, was)["changes"]), {"facts"})
        with self.subTest("the settings, which Off limits writes"), self.assertRaises(profile.Conflict):
            steps.draft("offlimits", {"never": {"add": ["Osprey"]}}, was)
        with self.subTest("the facts"):
            settings._write(self.root / "profile" / "facts.md", profile.read("facts") + "\n<!-- Two -->\n")
            with self.assertRaises(profile.Conflict):
                steps.draft("history", edits, was)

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

    def test_nothing_can_be_typed_that_a_save_on_its_way_would_drop(self):
        self.history()

        def look(page, go):
            during = self.type_during(page, go)
            page.wait_for_selector("#toast:has-text('Saved')")
            return during

        with self.slowly():
            place, said = self.browse(look)
        self.assertEqual(place, "Madison, WI")  # Shown as not taken, rather than taken and then dropped.
        self.assertIn("Saving", said)
        self.assertIn("Senior Firmware Engineer", profile.read("facts"))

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
        from pyrite import confirm, workspace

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
        from pyrite import worksearch
        add = worksearch.add

        def slow(*args, **kwargs):
            time.sleep(1)
            return add(*args, **kwargs)

        def look(page, go):
            self.work(page, go)
            page.fill(box("Employer or event"), "Acme job fair")
            page.press(box("Employer or event"), "Enter")
            page.wait_for_timeout(300)
            page.keyboard.type("Next")
            during = page.input_value(box("Employer or event"))
            page.wait_for_selector("#worksearch-view td:has-text('Acme job fair')")
            page.wait_for_timeout(300)
            return during, page.input_value(box("Employer or event")), page.evaluate("() => document.activeElement.getAttribute('aria-label')")

        with mock.patch.object(worksearch, "add", slow):
            self.assertEqual(self.browse(look), ("Acme job fair", "", "Employer or event"))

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

    def test_nothing_can_be_typed_that_saving_an_edit_would_drop(self):
        text = "#drawer .edit-form textarea"

        def look(page, _dialogs):
            self.edit(page)
            page.fill(text, "Pasted by hand.")
            page.evaluate("() => { const real = window.jobAction; window.jobAction = async (...a) => { await new Promise((r) => setTimeout(r, 800)); return real(...a); }; }")
            page.click("#drawer .edit-form button:text-is('Save changes')")
            page.wait_for_timeout(200)
            page.evaluate("(at) => document.querySelector(at).focus()", text)
            page.keyboard.type("Lost?")
            during = page.input_value(text)
            page.wait_for_function("() => !document.querySelector('#drawer .edit-form:not([hidden])')")
            return during, page.evaluate(CLOSING)

        self.assertEqual(self.panel(look), ("Pasted by hand.", False))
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
