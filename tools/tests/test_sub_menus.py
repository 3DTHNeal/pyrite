"""The sub menus: Profile's overview and side list, and Settings' list of sections. Each shows where you are, goes where
it says in one press, says only what's out of the ordinary, and uses the width it has."""
from unittest import mock

import support

import test_announce
from pyrite import pagestate, profile, store

assert support  # imported first, for the throwaway workspace

SECTIONS = [step["id"] for step in profile.STEPS]
IN_SETTINGS = {step["id"]: step["fallback"] for step in profile.STEPS if step.get("settings")}
RAIL = """() => { const rail = document.querySelector(".profile-rail"), at = rail.querySelector(".current");
  const r = rail.getBoundingClientRect(), a = at.getBoundingClientRect();
  return { name: at.innerText.split(",")[0].trim(), whole: a.top >= r.top - 1 && a.bottom <= Math.min(r.bottom, innerHeight) + 1, page: scrollY, list: rail.scrollTop }; }"""
WIDE = """() => { const box = (s) => { const el = document.querySelector(s); if (!el || !el.offsetParent) return null; const b = el.getBoundingClientRect(); return [b.left, b.right]; };
  return { work: box(".profile-work"), main: box(".profile-main"), aside: box(".profile-aside"), over: document.documentElement.scrollWidth - innerWidth }; }"""


class SubMenus(test_announce.InTheBrowser):
    def browse(self, look, address, width=1400, height=900):
        def soon(page):
            page.set_default_timeout(5000)
            return look(page)
        return super().browse(soon, address, width, height)


class SideList(SubMenus):
    def test_the_section_youre_in_shows_in_the_list_however_you_got_there(self):
        # At 1366 by 768 the list is longer than the window, and it opened at its top with the last sections out of sight.
        def look(page):
            seen = []
            for section in SECTIONS:
                page.evaluate("(at) => { location.hash = `#profile/${at}`; }", section)
                page.wait_for_selector(f".profile-rail-step.current[data-section='{section}']", state="attached")
                seen.append((section, page.evaluate(RAIL)))
            return seen
        for section, at in self.browse(look, f"#profile/{SECTIONS[0]}", width=1366, height=640):
            with self.subTest(section=section):
                self.assertTrue(at["whole"], at)
                self.assertEqual(at["page"], 0)

    def test_a_section_gone_to_as_the_last_one_is_drawn_isnt_lost(self):
        # The address is followed a moment after it changes. One drawn in between put its own name back, and there it stayed.
        def look(page):
            page.wait_for_selector(".profile-aside")
            seen = []
            for view, there, then, drawn in (("profile", "where", "gaps", "renderProfile()"), ("settings", "mail", "dealbreakers", "settingsShow('mail')")):
                page.evaluate("(at) => { location.hash = at; }", f"#{view}/{there}")
                page.wait_for_function("(at) => { const s = document.querySelector('.settings-section:not([hidden])'); return addressAt === at "
                                       "&& (!at.startsWith('#settings') || (settings && s && at.endsWith(s.dataset.section))); }", arg=f"#{view}/{there}")
                support.settled(page)
                page.evaluate(f"(at) => {{ location.hash = at; {drawn}; }}", f"#{view}/{then}")
                page.evaluate("() => new Promise((done) => { setTimeout(done); })")  # The address is followed by then.
                support.settled(page)
                seen.append(page.evaluate("() => location.hash"))
            return seen
        self.assertEqual(self.browse(look, "#profile/where"), ["#profile/gaps", "#settings/dealbreakers"])

    def test_the_list_stays_where_it_was_when_you_pick_from_it(self):
        def look(page):
            page.wait_for_selector(".profile-rail-step.current")
            before = page.evaluate("() => document.querySelector('.profile-rail').scrollTop")
            page.click(".profile-rail-step[data-section='tools']")
            page.wait_for_selector(".profile-rail-step.current[data-section='tools']")
            return before, page.evaluate("() => document.querySelector('.profile-rail').scrollTop")
        before, after = self.browse(look, "#profile/workspace", width=1366, height=640)
        self.assertGreater(before, 0)
        self.assertEqual(before, after)

    def test_a_section_kept_on_settings_opens_there_in_one_press(self):
        def look(page):
            went = {}
            for section in IN_SETTINGS:
                page.evaluate("() => { location.hash = '#profile/skills'; }")
                page.wait_for_selector(".profile-rail-step.current[data-section='skills']")
                page.click(f".profile-rail-step[data-section='{section}']")
                page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
                went[section] = page.evaluate("() => location.hash.slice(1)")
            return went
        self.assertEqual(self.browse(look, "#profile/skills"), IN_SETTINGS)

    def test_leaving_for_another_view_and_coming_straight_back_keeps_what_you_typed(self):
        def look(page):
            page.wait_for_selector("#profile-view input[type=text]")
            page.locator("#profile-view input[type=text]").first.fill("Someone Else")
            page.click(".rail [data-tab=settings]")
            page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
            page.click(".rail [data-tab=profile]")
            page.wait_for_selector("#view-profile:not([hidden]) #profile-view input[type=text]")
            page.wait_for_timeout(900)
            return page.locator("#profile-view input[type=text]").first.input_value()
        self.assertEqual(self.browse(look, "#profile/basics"), "Someone Else")

    def test_a_section_on_settings_asks_before_edits_here_are_lost(self):
        # A save there writes the same file, so edits left open here could never be saved.
        def look(page):
            seen = []
            for pause in (0, 900):  # Before the edit has its answer, and after.
                page.wait_for_selector("#profile-view input[type=text]")
                was = page.locator("#profile-view input[type=text]").first.input_value()
                page.locator("#profile-view input[type=text]").first.fill("Someone Else")
                page.wait_for_timeout(pause)
                page.evaluate("() => { window.asked = 0; window.confirm = () => { window.asked += 1; return false; }; }")
                page.click(".profile-rail-step[data-section='avoid']")
                page.wait_for_timeout(900)
                stayed = page.evaluate("() => [location.hash, window.asked]") + [page.locator("#profile-view input[type=text]").first.input_value()]
                page.evaluate("() => { window.confirm = () => true; }")
                page.click(".profile-rail-step[data-section='avoid']")
                page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
                page.go_back()
                page.wait_for_selector("#view-profile:not([hidden]) #profile-view input[type=text]")
                page.wait_for_timeout(900)
                seen.append((stayed, page.locator("#profile-view input[type=text]").first.input_value() == was, page.inner_text(".profile-dirty")))
            return seen
        self.assertEqual(self.browse(look, "#profile/basics"), [(["#profile/basics", 1, "Someone Else"], True, "No changes")] * 2)

    def test_back_from_settings_returns_to_the_section(self):
        def look(page):
            seen = []
            page.wait_for_selector(".profile-rail-step.current[data-section='skills']")
            page.click(".profile-rail-step[data-section='avoid']")
            page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
            page.go_back()
            page.wait_for_selector("#view-profile:not([hidden]) .profile-rail-step.current[data-section='skills']")
            seen.append(page.evaluate("() => location.hash"))
            page.click(".profile-back")
            page.click(".profile-card[data-section='priorities']")
            page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
            page.go_back()
            page.wait_for_selector("#view-profile:not([hidden]) .profile-card")
            return [*seen, page.evaluate("() => location.hash")]
        self.assertEqual(self.browse(look, "#profile/skills"), ["#profile/skills", "#profile"])

    def test_an_edit_refused_on_the_way_back_isnt_taken_for_none(self):
        # A save on Settings writes the same file, so the edit kept meanwhile was refused, and the page offered to go on.
        config = store.ROOT / "profile" / "search.toml"
        was = config.read_bytes()
        self.addCleanup(config.write_bytes, was)

        def look(page):
            page.wait_for_selector("#profile-view input[type=text]")
            miles = page.get_by_label("Miles from home")
            miles.fill("41")
            page.wait_for_function("() => document.querySelector('.profile-dirty').textContent.includes('unsaved')")
            page.click(".rail [data-tab=settings]")
            page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
            config.write_bytes(was + b"\n# Changed meanwhile.\n")
            page.click(".rail [data-tab=profile]")
            page.wait_for_selector("#profile-view .profile-review [role=alert]")
            page.wait_for_timeout(200)
            page.evaluate("() => { window.asked = []; window.confirm = (say) => { window.asked.push(say); return false; }; }")
            page.click(".profile-rail-step[data-section='roles']")
            page.wait_for_function("() => window.asked.length")  # The page hears of a new address a moment after the click.
            reload = page.evaluate("() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))")
            return page.get_by_label("Miles from home").input_value(), page.evaluate("() => [location.hash, window.asked.length]"), page.inner_text(".profile-dirty"), reload
        self.assertEqual(self.browse(look, "#profile/where"), ("41", ["#profile/where", 1], "Unsaved changes", True))

    def test_a_tested_location_names_the_setting_that_decided_and_links_to_it(self):
        def look(page):
            answer = "[aria-label='Test a location'] [aria-live]"
            page.get_by_label("A location to test").fill("Shelbyville")
            page.wait_for_selector(f"{answer}:has-text('Left out')")
            seen = [page.locator(f"{answer} p").first.inner_text()]
            page.get_by_label("I'll relocate for an onsite role").check()
            page.wait_for_selector(f"{answer}:has-text('you refuse this place')")
            seen += page.locator(f"{answer} p").all_inner_texts()[:2]
            page.evaluate("() => { window.confirm = () => true; }")
            page.locator(f"{answer} a").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => location.hash === '#settings/dealbreakers'")
            return seen
        self.assertEqual(self.browse(look, "#profile/where"), [
            "Left out: it isn't in your area (Where you'll work).", "Left out: you refuse this place (Settings › Dealbreakers).",
            "Before this change: Left out: it isn't in your area (Where you'll work)."])

    def test_the_notes_go_under_the_form_where_a_pinned_panel_leaves_no_room(self):
        def look(page):
            page.wait_for_selector(".profile-aside")
            page.evaluate("() => document.body.classList.add('pane-pinned')")
            page.wait_for_timeout(150)
            return page.evaluate(WIDE)
        at = self.browse(look, "#profile/where", width=1600)
        self.assertGreater(at["main"][1] - at["main"][0], 420)

    def test_a_sections_page_uses_the_width_it_has(self):
        # At 1920 the form stopped at 707 pixels of 1330, with a hole between it and the notes beside it.
        def look(page):
            seen = {}
            for section in ("history", "gaps", "where", "offlimits", "roles"):
                page.evaluate("(at) => { location.hash = `#profile/${at}`; }", section)
                # The list marks a section from the press, and what's in it is drawn once the profile is read.
                page.wait_for_selector(f".profile-step:has(.profile-rail-step.current[data-section='{section}']) .profile-aside", state="attached")
                support.settled(page)
                seen[section] = page.evaluate(WIDE)
            return seen
        for width in (1920, 1366, 1000, 390):
            for section, at in self.browse(look, "#profile/history", width=width, height=900).items():
                with self.subTest(section=section, width=width):
                    self.assertLessEqual(at["over"], 0)
                    self.assertIsNotNone(at["aside"])
                    if width == 1920:
                        self.assertLessEqual(at["aside"][0] - at["main"][1], 40)
                        self.assertGreater(at["main"][1] - at["main"][0], 800)
                    if width >= 1366:
                        self.assertGreater(at["main"][1] - at["main"][0], at["aside"][1] - at["aside"][0])


class Overview(SubMenus):
    def test_a_label_shows_only_where_something_is_out_of_the_ordinary(self):
        def look(page):
            page.wait_for_selector(".profile-card")
            return page.evaluate("""() => [...document.querySelectorAll(".profile-card")].map((card) => ({ section: card.dataset.section,
              pill: card.querySelector(".pill")?.innerText || "", said: card.textContent }))""")
        cards = {card["section"]: card for card in self.browse(look, "#profile")}
        self.assertEqual(sorted(cards), sorted(SECTIONS))
        steps = {step["id"]: step for step in profile.view()["steps"]}
        self.assertTrue([s for s in steps.values() if s["status"] == "set"])
        for section, step in steps.items():
            with self.subTest(section=section):
                if step["status"] == "set":
                    self.assertEqual(cards[section]["pill"], "")
                    self.assertIn(", set", cards[section]["said"])  # Still said to a screen reader.
                if step["status"] == "attention" or (step["status"] == "not_set" and step["required"]):
                    self.assertNotEqual(cards[section]["pill"], "")

    def test_the_whole_overview_fits_a_desktop_window(self):
        def look(page):
            page.wait_for_selector(".profile-card")
            return page.evaluate("""() => { const at = [...document.querySelectorAll(".profile-card")].map((c) => c.getBoundingClientRect());
              return { seen: at.filter((b) => b.bottom <= innerHeight).length, all: at.length, short: Math.min(...at.map((b) => b.height)), over: document.documentElement.scrollWidth - innerWidth }; }""")
        for width, height in ((1920, 1080), (1366, 900), (390, 844)):
            with self.subTest(width=width):
                at = self.browse(look, "#profile", width=width, height=height)
                self.assertLessEqual(at["over"], 0)
                self.assertGreaterEqual(at["short"], 24)
                if width == 1920:
                    self.assertEqual(at["seen"], at["all"])

    def test_while_setting_up_each_section_says_how_it_stands(self):
        def look(page):
            page.wait_for_selector(".profile-card")
            return page.evaluate("""() => { profileData.guide = { active: true, set: 1, required: 7, next: "" }; renderProfile();
              document.querySelector(".profile-optional").open = true;
              return [...document.querySelectorAll(".profile-card")].filter((c) => !c.querySelector(".pill")).map((c) => c.dataset.section); }""")
        self.assertEqual(self.browse(look, "#profile"), [])

    def test_a_note_marks_no_section(self):
        found = [{"severity": severity, "title": "x", "detail": "x", "step": step} for severity, step in (("info", "history"), ("warn", "basics"), ("bad", "skills"))]
        with mock.patch.object(profile, "needs", return_value=found):
            steps = {step["id"]: step["status"] for step in profile.view()["steps"]}
        self.assertEqual([steps[name] for name in ("history", "basics", "skills")], ["set", "attention", "attention"])

    def test_a_list_of_notes_isnt_headed_as_none(self):
        def look(page):
            page.wait_for_selector(".profile-needs h2")
            return page.evaluate("""() => { const say = (needs) => { profileData.needs = needs; renderProfile(); return document.querySelector(".profile-needs h2").textContent; };
              const note = { severity: "info", title: "A note", detail: "Of no hurry.", step: null };
              return [say([]), say([note]), say([note, { ...note, severity: "warn" }])]; }""")
        self.assertEqual(self.browse(look, "#profile"), ["Needs you · 0", "Worth knowing", "Needs you · 1"])

    def test_no_group_is_most_of_the_list_and_each_keeps_together(self):
        order = [step["group"] for step in profile.STEPS]
        groups = list(dict.fromkeys(order))
        self.assertEqual([g for n, g in enumerate(order) if not n or order[n - 1] != g], groups)
        self.assertLessEqual(max(order.count(group) for group in groups), 8)


class SettingsList(SubMenus):
    def test_the_sections_are_a_list_down_the_side_and_one_box_on_a_phone(self):
        def look(page):
            page.wait_for_selector("#settings-form .settings-section:not([hidden])")
            return page.evaluate("""() => { const b = (s) => { const el = document.querySelector(`#settings-form ${s}`); return el && el.offsetParent ? el.getBoundingClientRect() : null; };
              const nav = b(".subnav"), select = b(".subnav-select"), body = b(".settings-section:not([hidden])");
              return { nav: nav && [nav.left, nav.top, nav.right, nav.bottom], select: select && [select.left, select.top, select.right, select.bottom],
                body: [body.left, body.top], over: document.documentElement.scrollWidth - innerWidth }; }""")
        for width in (1920, 1366, 900):
            with self.subTest(width=width):
                at = self.browse(look, "#settings", width=width, height=900)
                self.assertIsNone(at["select"])
                self.assertLessEqual(at["nav"][2], at["body"][0])
                self.assertLessEqual(at["over"], 0)
        at = self.browse(look, "#settings", width=390, height=844)
        self.assertIsNone(at["nav"])
        self.assertLess(at["body"][1], 300)
        self.assertLessEqual(at["over"], 0)

    def test_the_box_on_a_phone_opens_each_section_and_follows_the_address(self):
        def look(page):
            page.wait_for_selector(".subnav-select")
            page.locator(".subnav-select").focus()
            seen = []
            for section in page.locator(".subnav-select option").evaluate_all("(all) => all.map((o) => o.value)"):
                page.select_option(".subnav-select", section)
                seen.append((section, page.evaluate("() => [document.querySelector('.settings-section:not([hidden])').dataset.section, document.activeElement.className]")))
            page.evaluate("() => { location.hash = '#settings/mail'; }")
            page.wait_for_timeout(300)
            return seen, page.locator(".subnav-select").input_value()
        seen, after = self.browse(look, "#settings", width=390, height=844)
        self.assertGreater(len(seen), 5)
        for section, at in seen:
            self.assertEqual(at, [section, "subnav-select"])
        self.assertEqual(after, "mail")

    def test_unsaved_edits_last_from_one_section_to_another(self):
        def look(page):
            page.wait_for_selector("#settings-form .settings-section:not([hidden])")
            page.click(".subnav button[data-section=run]")
            box = page.locator(".settings-section:not([hidden]) input[type=number]").first
            box.fill("7")
            page.click(".subnav button[data-section=mail]")
            page.click(".subnav button[data-section=run]")
            return page.locator(".settings-section:not([hidden]) input[type=number]").first.input_value()
        self.assertEqual(self.browse(look, "#settings"), "7")


class Phone(SubMenus):
    def test_nothing_runs_off_a_phones_screen(self):
        def look(page):
            seen = {}
            for at in [*(f"profile/{s}" for s in SECTIONS if s not in IN_SETTINGS), "sources", "settings/run", "settings/dashboard"]:
                page.evaluate("(at) => { location.hash = `#${at}`; }", at)
                page.wait_for_timeout(250)
                seen[at] = page.evaluate("""() => [...document.querySelectorAll("main select, main input, main button, main .table-wrap")].filter((el) => el.offsetParent)
                  .filter((el) => el.getBoundingClientRect().right > innerWidth + 1 || (el.matches(".table-wrap") && el.scrollWidth > el.clientWidth + 1))
                  .map((el) => el.outerHTML.slice(0, 80))""")
            return {at: out for at, out in seen.items() if out}
        with self.conn:
            self.conn.execute("INSERT INTO source_status (source_key, company, last_ok, last_error, last_count) VALUES (?, ?, ?, ?, ?)",
                              ("greenhouse/aldermotioncontrolsinternational", "Alder Motion Controls International", None, "HTTP 500 from the board", 214))
        self.assertEqual(self.browse(look, "#profile", width=390, height=844), {})


    def test_a_section_opened_by_name_on_a_phone_puts_focus_on_the_sections_box(self):
        def look(page):
            page.wait_for_function("() => state")  # Until it has something to go to, Go to doesn't open.
            page.keyboard.press("Control+k")
            page.fill("#palette-input", "Mail")
            page.locator("#palette-list [role=option]:has-text('Settings')").first.click()
            page.wait_for_selector("#view-settings:not([hidden]) .settings-section:not([hidden])")
            page.wait_for_timeout(500)
            return page.evaluate("() => [document.activeElement.className, document.activeElement.value]")
        self.assertEqual(self.browse(look, "", width=390, height=844), ["subnav-select", "mail"])


class GoTo(SubMenus):
    def test_go_to_finds_a_setting_by_the_word_youd_use(self):
        places = pagestate._places()
        for word, tab in (("miles", "profile/where"), ("remote", "profile/where"), ("phone", "profile/basics"), ("email", "profile/basics"), ("address", "profile/basics"),
                          ("commute", "profile/where"), ("salary", "settings/dealbreakers"),
                          ("linkedin", "profile/basics"), ("model", "settings/claude"), ("backup", "profile/workspace")):
            with self.subTest(word=word):
                self.assertIn(tab, [p["tab"] for p in places if word in f"{p['label']} {p.get('also', '')}".lower()])
