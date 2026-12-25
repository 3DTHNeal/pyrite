"""The new look (Settings › Dashboard › New look): off until you turn it on in this browser, and nothing about the page
differs while it's off. On, it draws Profile, Settings and Sources another way, with everything they hold still there."""
import json
import re
import shutil
import subprocess
import unittest

import support

import test_announce
from pyrite import profile, server, store

assert support  # imported first, for the throwaway workspace

CSS = (server.STATIC / "look.css").read_text(encoding="utf-8")
SCRIPT = (server.STATIC / "look.js").read_text(encoding="utf-8")
ON = ':root[data-look="new"]'
HERE = [step["id"] for step in profile.STEPS if not step.get("settings")]
# Everything on show that you can press, type in or pick from, by its name, folds opened first.
CONTROLS = """() => {
  document.querySelectorAll("main details").forEach((d) => { d.open = true; });
  document.querySelectorAll("main .look-edit[aria-expanded=false]").forEach((b) => b.click());
  const name = (el) => (el.getAttribute("aria-label") || (el.labels && el.labels[0] ? el.labels[0].innerText : "") || el.placeholder || el.innerText || "").replace(/\\s+/g, " ").trim();
  return [...document.querySelectorAll("main button, main input, main select, main textarea, main summary, main a[href]")]
    .filter((el) => el.checkVisibility() && !el.matches(".look-edit, .look-more, .new-look *, .profile-rail-step, .profile-card, .subnav button, select.subnav-select, select.profile-rail-select"))
    .map((el) => `${el.tagName} ${name(el)}`).sort();
}"""
SIDEWAYS = """() => ({ over: document.documentElement.scrollWidth - innerWidth,
  out: [...document.querySelectorAll("main *")].filter((el) => el.checkVisibility() && !el.closest(".table-wrap, pre, .visually-hidden, svg")
    && el.getBoundingClientRect().right > innerWidth + 1).slice(0, 3).map((el) => el.outerHTML.slice(0, 90)) })"""


def selectors(css: str) -> list[str]:
    """Each selector in a stylesheet, through its @media and @container blocks."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found = []
    for head in re.findall(r"([^{};]+)\{", css):
        head = " ".join(head.split())
        if not head.startswith("@"):
            found += re.split(r",(?![^(]*\))", head)
    return [one.strip() for one in found]


class Stylesheet(unittest.TestCase):
    def test_every_rule_waits_for_the_look_to_be_on(self):
        self.assertGreater(len(selectors(CSS)), 40)
        self.assertEqual([one for one in selectors(CSS) if not one.startswith(ON)], [])

    def test_colours_come_from_the_variables(self):
        # Each variable has a light and a dark value, so a colour written here would be wrong in one of them.
        bare = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
        self.assertEqual(re.findall(r"#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(", bare, re.I), [])

    def test_the_look_is_set_before_the_page_draws(self):
        # From the head, so the page never shows one look and then the other.
        head = server.page().decode().split("</head>")[0]
        self.assertIn('<script src="/static/look.js"></script>', head)
        self.assertLess(head.index("/static/style.css"), head.index("/static/look.css"))
        self.assertIn("/static/look.css", server.STATIC_FILES)
        self.assertNotIn("innerHTML", SCRIPT)


class Look(test_announce.InTheBrowser):
    def browse(self, look, address, width=1400, height=900):
        def soon(page):
            page.set_default_timeout(5000)
            return look(page)
        return super().browse(soon, address, width, height)

    @staticmethod
    def turn_on(page):
        page.evaluate("() => localStorage.setItem('pyrite-look', 'new')")
        page.reload()

    @staticmethod
    def go(page, at):
        page.evaluate("(at) => { location.hash = at; }", f"#{at}")
        if at.startswith("profile/"):
            page.wait_for_selector(f".profile-rail-step.current[data-section='{at.split('/')[1]}']", state="attached")
        elif at == "profile":
            page.wait_for_selector(".profile-card")
        elif at.startswith("settings"):
            page.wait_for_selector(f"#view-settings:not([hidden]) .settings-section[data-section='{at.split('/')[1]}']:not([hidden])")
        else:
            page.wait_for_selector("#view-sources:not([hidden])")
        # A section may ask for more as it opens, and one that drafts itself does once a pause is up, or at once if asked.
        page.evaluate("() => profileSettled()")
        support.settled(page)


class Switch(Look):
    def test_its_off_until_you_turn_it_on(self):
        def look(page):
            seen = []
            for at in ("profile", "profile/roles", "sources", "settings/dashboard"):
                self.go(page, at)
                seen += page.evaluate("""() => [document.documentElement.dataset.look || "", document.querySelectorAll("[class*='look-']").length]""")
            return seen, page.get_by_label("Use the new look").is_checked()
        self.assertEqual(self.browse(look, "#profile"), (["", 0] * 4, False))

    def test_the_switch_turns_it_on_here_and_off_again(self):
        def look(page):
            seen = []
            for _ in range(2):
                page.get_by_label("Use the new look").click()
                page.wait_for_load_state("load")
                page.wait_for_selector("#view-settings:not([hidden]) .new-look")
                seen.append((page.evaluate("() => document.documentElement.dataset.look || ''"), page.get_by_label("Use the new look").is_checked(),
                             page.evaluate("() => location.hash")))
            return seen
        self.assertEqual(self.browse(look, "#settings/dashboard"), [("new", True, "#settings/dashboard"), ("", False, "#settings/dashboard")])

    def test_a_browser_that_keeps_nothing_has_todays_look_and_says_so(self):
        def look(page):
            page.add_init_script("""Object.defineProperty(window, "localStorage", { get() { throw new Error("blocked"); } })""")
            page.reload()
            page.wait_for_selector("#view-settings:not([hidden]) .new-look")
            page.get_by_label("Use the new look").click()
            return page.evaluate("() => document.documentElement.dataset.look || ''"), page.get_by_label("Use the new look").is_checked(), page.inner_text(".new-look [role=alert]")
        self.assertEqual(self.browse(look, "#settings/dashboard"), ("", False, "This browser isn't keeping settings for Pyrite, so the look can't change."))

    def test_an_edit_not_saved_is_asked_about_first(self):
        # The switch loads the page again, so it goes through the question any other way out does.
        def look(page):
            asked = []
            page.on("dialog", lambda dialog: asked.append(dialog.type))
            page.get_by_label("Closing soon within").fill("9")
            page.get_by_label("Use the new look").click()
            page.wait_for_timeout(500)
            return asked
        self.assertEqual(self.browse(look, "#settings/dashboard"), ["beforeunload"])


    def test_choosing_to_stay_with_your_edits_puts_the_switch_back(self):
        # It had flipped already, so the next time the page loaded, for any reason, it came up in the other look.
        def look(page):
            # A page of its own, since this one takes every question the browser asks.
            address, page = page.url, page.context.browser.new_context().new_page()
            page.on("dialog", lambda dialog: dialog.dismiss())
            page.goto(address)
            page.get_by_label("Closing soon within").fill("9")
            page.get_by_label("Use the new look").click()
            page.wait_for_timeout(1500)
            return page.get_by_label("Use the new look").is_checked(), page.evaluate("() => localStorage.getItem('pyrite-look')"), page.get_by_label("Closing soon within").input_value()
        self.assertEqual(self.browse(look, "#settings/dashboard"), (False, None, "9"))


class SameThings(Look):
    maxDiff = None

    def test_every_control_is_still_there_on_every_page(self):
        pages = [*(f"profile/{step}" for step in HERE), "sources", "settings/claude", "settings/mail", "settings/run",
                 "settings/dashboard", "settings/work_search", "settings/relocation", "settings/ranking", "settings/dealbreakers"]

        def look(page):
            seen = []
            for _ in range(2):
                found = {}
                for at in pages:
                    self.go(page, at)
                    found[at] = page.evaluate(CONTROLS)
                seen.append(found)
                self.turn_on(page)
            return seen
        off, on = self.browse(look, "#profile")
        self.assertGreater(sum(map(len, off.values())), 250)
        for at in pages:
            with self.subTest(page=at):
                self.assertEqual(on[at], off[at])

    def test_every_section_is_a_press_away_on_the_overview(self):
        def look(page):
            self.turn_on(page)
            page.wait_for_selector(".profile-card")
            return page.evaluate("() => [...document.querySelectorAll('.profile-card')].filter((c) => c.checkVisibility()).map((c) => c.dataset.section)")
        self.assertEqual(sorted(self.browse(look, "#profile")), sorted(step["id"] for step in profile.STEPS))

    def test_nothing_runs_past_the_side_of_the_window(self):
        for width, height in ((360, 740), (683, 384), (1024, 700), (1366, 768), (1920, 1080), (2560, 1440)):
            def look(page):
                self.turn_on(page)
                found = {}
                for at in ("profile", *(f"profile/{step}" for step in HERE), "sources", "settings/run", "settings/ranking", "settings/dealbreakers", "settings/dashboard"):
                    self.go(page, at)
                    found[at] = page.evaluate(SIDEWAYS)
                return found
            for at, seen in self.browse(look, "#profile", width, height).items():
                with self.subTest(width=width, page=at):
                    self.assertEqual(seen, {"over": 0, "out": []})


    def test_a_number_boxs_hint_fits_in_it(self):
        def look(page):
            self.turn_on(page)
            page.wait_for_selector(".settings-section:not([hidden]) .look-row")
            return page.evaluate("""() => [...document.querySelectorAll("#settings-form input[type=number][placeholder]")].filter((el) => {
              const pen = document.createElement("canvas").getContext("2d"), css = getComputedStyle(el); pen.font = css.font;
              return el.checkVisibility() && pen.measureText(el.placeholder).width > el.clientWidth - parseFloat(css.paddingLeft) - parseFloat(css.paddingRight); }).map((el) => el.placeholder)""")
        self.assertEqual(self.browse(look, "#settings/run"), [])


class Overview(Look):
    def squares(self, tracks):
        """How lookSquares shares out each track's asks, and how many asks a square stands for."""
        found = shutil.which("node")
        if not found:
            self.skipTest("node isn't installed")
        code = (f"{SCRIPT.split('// ---- Squares ----')[1].split('// ---- The overview ----')[0]}\n"
                f"const tracks = {json.dumps(tracks)}; const unit = lookUnit(tracks);"
                "console.log(JSON.stringify([unit, tracks.map((t) => lookSquares(t, unit))]));")
        return json.loads(subprocess.run([found, "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)

    def test_a_square_an_ask_and_more_asks_a_square_when_there_are_many(self):
        def ask(postings, facts):
            return {"term": "x", "postings": postings, "facts": facts}

        few = {"asks": [ask(5, 2), ask(3, 1), ask(1, 0)]}
        self.assertEqual(self.squares([few]), [1, [{"two": 5, "one": 3, "none": 1}]])
        many = {"asks": [ask(900, 4), ask(300, 1), ask(2, 0)]}
        unit, (small, big) = self.squares([few, many])
        self.assertEqual(unit, 20)
        self.assertLessEqual(sum(big.values()), 100)
        # One with any at all keeps a square, so a gap never disappears by rounding.
        self.assertEqual((small, big["none"]), ({"two": 1, "one": 1, "none": 1}, 1))
        self.assertEqual(self.squares([]), [1, []])

    def test_with_no_postings_yet_theres_no_empty_sheet(self):
        def look(page):
            self.turn_on(page)
            page.wait_for_selector(".profile-card")
            return page.locator(".look-assay").count(), page.locator(".profile-needs").is_visible()
        self.assertEqual(self.browse(look, "#profile"), (0, True))

    def overview(self, needs, saves=0):
        """The overview with one role type's postings, that many things needing you, and that many saves."""
        self.conn.execute("DELETE FROM jobs")
        self.add(status="new", track=support.CFG["track"][0]["name"], description="We use Python and C++ to test firmware.")
        self.conn.commit()

        def change(page):
            def more(route):
                found = route.fetch().json()
                found["needs"] = [{"severity": "warn", "title": f"Thing {n}", "detail": "To do.", "step": "skills"} for n in range(needs)]
                found["history"] = [{"stamp": f"{n}", "at": store.now(), "reason": f"Save {n}", "key": "facts", "path": "profile/facts.md", "kept": True} for n in range(saves)]
                route.fulfill(json=found)
            page.route("**/api/profile", more)
            self.turn_on(page)
            page.wait_for_selector(".look-assay")
        return change

    def test_neither_side_stands_empty_when_a_lot_needs_you(self):
        for needs in (0, 1, 6):
            change = self.overview(needs)

            def look(page, change=change):
                change(page)
                return page.evaluate("""() => { const at = (s) => document.querySelector(s).getBoundingClientRect(), sheet = at(".look-assay");
                  const last = [...document.querySelectorAll(".look-assay > *")].pop().getBoundingClientRect();
                  return { blank: Math.round(sheet.bottom - last.bottom), under: Math.round(at(".profile-groups").top - sheet.bottom) }; }""")
            with self.subTest(needs=needs):
                seen = self.browse(look, "#profile", width=1920, height=1080)
                self.assertLess(seen["blank"], 230)
                self.assertLess(seen["under"], 40)

    def test_a_way_to_the_saves_puts_their_heading_in_sight(self):
        change = self.overview(2, saves=12)
        for width, height in ((390, 844), (683, 384), (1366, 768)):
            def look(page):
                change(page)
                page.get_by_role("button", name="See or put back a save").click()
                page.wait_for_timeout(200)
                return page.evaluate("""() => { const el = document.activeElement, r = el.getBoundingClientRect(); return [el.textContent, document.elementFromPoint(r.left + 20, r.top + r.height / 2) === el]; }""")
            with self.subTest(width=width):
                self.assertEqual(self.browse(look, "#profile", width, height), ["History", True])

    def test_while_setting_up_the_list_shows_whats_left(self):
        def look(page):
            def guiding(route):
                found = route.fetch().json()
                found["guide"] = {**(found["guide"] or {}), "active": True, "set": 1, "required": 3, "next": "skills"}
                route.fulfill(json=found)
            page.route("**/api/profile", guiding)
            self.turn_on(page)
            page.wait_for_selector(".profile-rail-step.current")
            return page.evaluate("() => [document.querySelectorAll('.profile-rail-progress').length, [...document.querySelectorAll('.profile-rail-step .dot')].every((d) => d.checkVisibility())]")
        self.assertEqual(self.browse(look, "#profile/skills"), [1, True])

    def test_the_share_beside_each_role_type_is_coverages(self):
        track = support.CFG["track"][0]["name"]
        self.conn.execute("DELETE FROM jobs")
        self.add(status="new", track=track, description="We use Python and C++ to test firmware.")
        self.conn.commit()

        def look(page):
            self.turn_on(page)
            page.wait_for_selector(".look-assay")
            row = page.locator(".look-assay-row").first
            found = page.evaluate("async () => (await (await fetch('/api/profile')).json()).coverage.tracks.filter((t) => t.postings)")
            return row.inner_text(), row.locator(".look-squares").get_attribute("aria-label"), found
        said, squares, tracks = self.browse(look, "#profile")
        self.assertIn(track, said)
        self.assertIn(f"{tracks[0]['pct']}%", said)
        asks = tracks[0]["asks"]
        self.assertEqual(squares, f"{sum(a['postings'] for a in asks if a['facts'] > 1)} asks with two facts or more, "
                                  f"{sum(a['postings'] for a in asks if a['facts'] == 1)} with one, {sum(a['postings'] for a in asks if not a['facts'])} with none")


class Roles(Look):
    def test_a_role_type_opens_to_edit_and_stays_open_through_a_redraw(self):
        def look(page):
            self.turn_on(page)
            first = page.locator(".look-role").first
            first.wait_for()
            seen = [first.get_by_text("Job titles", exact=True).is_visible()]
            first.locator(".look-edit").click()
            seen.append(first.get_by_text("Job titles", exact=True).is_visible())
            first.get_by_label(re.compile("^Move down")).click()
            seen.append(page.locator(".look-role").nth(1).get_by_text("Job titles", exact=True).is_visible())
            seen.append(page.locator(".look-role").first.get_by_text("Job titles", exact=True).is_visible())
            return seen
        self.assertEqual(self.browse(look, "#profile/roles"), [False, True, True, False])

    def test_one_that_still_needs_something_opens_when_a_save_is_refused(self):
        def look(page):
            self.turn_on(page)
            page.get_by_role("button", name="+ Add a role type").click()
            page.wait_for_timeout(100)
            page.keyboard.type("Data platform")
            card = page.locator(".look-role").last
            shown = [card.get_by_text("Job titles", exact=True).is_visible()]
            card.locator(".look-edit").click()
            shown.append(card.get_by_text("Job titles", exact=True).is_visible())
            page.evaluate("() => profileSettled()")
            page.locator(".profile-foot .btn.primary").click()
            card.get_by_text("Add at least one job title.").wait_for()
            return [*shown, card.get_by_text("Add at least one job title.").is_visible(), page.evaluate("() => document.activeElement.placeholder")]
        self.assertEqual(self.browse(look, "#profile/roles"), [True, False, True, "A job title, such as data engineer"])


    def test_whats_wrong_inside_is_never_folded_away(self):
        # A name with no titles is refused once you leave it, and the words for it were in a row you'd closed.
        def look(page):
            self.turn_on(page)
            page.get_by_role("button", name="+ Add a role type").click()
            page.wait_for_timeout(100)
            page.keyboard.type("Data platform")
            card = page.locator(".look-role").last
            card.locator(".look-edit").click()
            page.locator(".profile-stage-head h2").click()
            page.wait_for_timeout(1200)
            shown = [card.get_by_text("Add at least one job title.").is_visible()]
            card.locator(".look-edit").click()  # And it's still yours to close.
            page.wait_for_timeout(300)
            return [*shown, card.get_by_text("Add at least one job title.").is_visible()]
        self.assertEqual(self.browse(look, "#profile/roles"), [True, False])

    def test_a_role_type_for_an_industry_there_isnt_opens_on_what_it_says(self):
        def look(page):
            def odd(route):
                found = route.fetch().json()
                found["roles"]["tracks"][0]["industries"] = ["Nowhere"]
                route.fulfill(json=found)
            page.route("**/api/profile", odd)
            self.turn_on(page)
            page.locator(".look-role").first.wait_for()
            return page.locator(".look-role").first.get_by_text("isn't an industry").is_visible(), page.locator(".look-role").nth(1).get_by_text("Job titles", exact=True).is_visible()
        self.assertEqual(self.browse(look, "#profile/roles"), (True, False))

    def test_the_row_and_its_button_follow_whats_in_it(self):
        def look(page):
            self.turn_on(page)
            card = page.locator(".look-role").first
            card.locator(".look-edit").click()
            card.get_by_placeholder("A job title, such as data engineer").fill("Test pilot")
            page.locator(".profile-stage-head h2").click()  # Added by leaving it, from outside the row.
            page.wait_for_timeout(200)
            said = card.locator(".look-said").inner_text()
            card.get_by_label("Role type").fill("Flying")
            return said, card.locator(".look-edit").inner_text()
        said, edit = self.browse(look, "#profile/roles")
        self.assertRegex(said, r"^\d+ titles?")
        self.assertEqual(" ".join(edit.split()), "Close Flying")


class Sources(Look):
    def test_the_filters_columns_add_up_to_what_was_read(self):
        self.cfg = {**support.CFG, "watch": {"greenhouse": {"acme": "Acme"}, "lever": {"stark": "Stark"}}}
        self.conn.execute("DELETE FROM source_status")
        for name, count, out in (("greenhouse:acme", 41, {"title": 30, "location": 8, "expired": 1}), ("lever:stark", 1096, {"title": 1071, "location": 20, "score": 5})):
            self.conn.execute("INSERT INTO source_status (source_key, company, last_ok, last_count, left_out) VALUES (?, ?, ?, ?, ?)",
                              (name, name.split(":")[1].title(), store.now(), count, json.dumps(out)))
        self.conn.commit()

        def look(page):
            self.turn_on(page)
            page.wait_for_selector("#sources tbody tr")
            return page.evaluate("""() => [...document.querySelectorAll("#sources tr")].map((tr) => [...tr.children].map((c) => c.innerText.trim()))""")
        def narrow(page):
            self.turn_on(page)
            page.wait_for_selector("#sources tbody tr")
            return page.evaluate("() => { const box = document.querySelector('#view-sources > .table-wrap'); return box.scrollWidth - box.clientWidth; }")
        for width in (360, 683, 820, 900, 1024, 1366):
            with self.subTest(width=width):
                self.assertEqual(self.browse(narrow, "#sources", width=width), 0)
        head, *rows = self.browse(look, "#sources")
        self.assertEqual([name.lower() for name in head[3:9]], ["read", "by title", "by place", "by score", "other", "not left out"])
        self.assertEqual({row[1]: row[3:9] for row in rows}, {"Acme": ["41", "30", "8", "·", "1", "2"], "Stark": ["1,096", "1,071", "20", "5", "·", "0"]})
        # Said in words too where the columns don't say it all: one with nothing left, and a reason with no column.
        self.assertIn("All 1,096 left out by your filters", next(row for row in rows if row[1] == "Stark")[2])
        self.assertIn("1 past their deadline", next(row for row in rows if row[1] == "Acme")[2])


if __name__ == "__main__":
    unittest.main()
