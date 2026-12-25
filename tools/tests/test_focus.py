"""Focus is never dropped at the top of the page (#590): closing a dialog or a job's panel gives it back to what opened
it, or to the job's card where that moved, or to the view's heading, and a redraw leaves it on the control it was on.
Every action is pressed by keyboard, as a screen reader's user would. static/focus.js is the one place that does it."""
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import support

import test_announce
from pyrite import guide, interviews, prep, store

assert support  # imported first, for the throwaway workspace

STATIC = Path(__file__).resolve().parents[1] / "pyrite" / "static"

# What has focus: its tag, its words, and the job whose card or row it's in.
ON = """() => { const el = document.activeElement; const row = el.closest("[data-id], [data-job]");
  return [el.tagName, (el.getAttribute("aria-label") || el.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 120), row ? Number(row.dataset.id || row.dataset.job) : null]; }"""


class Focus(test_announce.InTheBrowser):
    def setUp(self):
        super().setUp()
        self.jobs = {name: self.add(status=status, source_id=f"f{n}", company=name, title="Firmware Engineer", description="A posting.")
                     for n, (name, status) in enumerate([("Alder", "applied"), ("Birch", "ready"), ("Cedar", "ready"), ("Dogwood", "new"), ("Elm", "new")])}
        self.conn.execute("UPDATE jobs SET applied_at = '2026-01-05T12:00:00+00:00' WHERE id = ?", (self.jobs["Alder"],))
        self.conn.commit()

    def keyboard(self, steps, address: str = "#pipeline", ready: str = "#board .card", **size):
        """What `steps(page)` returns on the page at `address`, once `ready` is on it."""
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector(ready)
            page.wait_for_function("() => state")  # Profile and Help are drawn without it, and until it's in, Go to doesn't open.
            return steps(page)
        return self.browse(look, address, **size)

    def card(self, page, name: str) -> None:
        page.focus(f"#board .card[data-id='{self.jobs[name]}']")

    def enter(self, page, name: str) -> None:
        """Opens a job's panel from its card."""
        self.card(page, name)
        page.keyboard.press("Enter")
        self.panel_is(page, name)

    def panel_is(self, page, name: str) -> None:
        page.wait_for_function("(id) => openJobId === id && document.getElementById('drawer').contains(document.activeElement)", arg=self.jobs[name])

    @staticmethod
    def press(page, words: str, within: str = "#drawer") -> None:
        """Presses the button with those words, by keyboard."""
        page.locator(f"{within} button:visible:text-is('{words}')").first.focus()
        page.keyboard.press("Enter")

    @staticmethod
    def on(page) -> list:
        page.wait_for_timeout(120)
        return page.evaluate(ON)


class Closing(Focus):
    """What closes gives focus back."""

    def test_escape_on_a_panel_goes_back_to_its_card(self):
        def steps(page):
            self.enter(page, "Birch")
            page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps)[::2], ["BUTTON", self.jobs["Birch"]])

    def test_escape_after_i_applied_goes_to_the_card_where_it_moved(self):
        def steps(page):
            self.enter(page, "Birch")
            self.press(page, "I applied")
            page.keyboard.press("Enter")  # Record it has focus, so it's one key as it was.
            page.wait_for_function("(id) => state.jobs.find((j) => j.id === id).status === 'applied'", arg=self.jobs["Birch"])
            page.wait_for_selector("#drawer .job-actions button:text-is('Got a reply')")
            inside = page.evaluate("() => document.getElementById('drawer').contains(document.activeElement)")
            page.keyboard.press("Escape")
            return inside, self.on(page), page.evaluate("() => document.activeElement.closest('.column').querySelector('.column-title').textContent")
        inside, on, column = self.keyboard(steps)
        self.assertTrue(inside)
        self.assertEqual((on[::2], column), (["BUTTON", self.jobs["Birch"]], "Waiting to hear"))

    def test_a_job_that_left_the_view_gives_its_heading(self):
        def steps(page):
            self.enter(page, "Birch")
            self.press(page, "Pass")
            page.wait_for_function("(id) => !document.querySelector(`#board .card[data-id='${id}']`)", arg=self.jobs["Birch"])
            page.wait_for_timeout(200)
            if page.locator("#drawer").is_visible():
                page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps)[:2], ["H2", "Pipeline"])

    def test_a_panel_opened_by_its_address_closes_onto_the_jobs_card(self):
        def steps(page):
            page.evaluate("() => { document.activeElement.blur(); }")
            page.evaluate("(id) => openJob(id)", self.jobs["Cedar"])
            self.panel_is(page, "Cedar")
            page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps)[::2], ["BUTTON", self.jobs["Cedar"]])

    def test_a_to_do_item_thats_gone_gives_the_heading(self):
        def steps(page):
            page.locator("#orders .order:has-text('Birch')").first.focus()
            page.keyboard.press("Enter")
            self.panel_is(page, "Birch")
            self.press(page, "Pass")
            page.wait_for_function("(id) => state.jobs.find((j) => j.id === id).status === 'passed'", arg=self.jobs["Birch"])
            page.wait_for_timeout(300)
            if page.locator("#drawer").is_visible():
                page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps, "", "#orders .order")[0], "H2")

    def test_keys_closes_onto_what_opened_it(self):
        def steps(page):
            page.focus("#help-keys")
            page.keyboard.press("Enter")
            page.wait_for_selector("#keys-dialog[open]")
            page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps, "#help", "#help-page h1")[0], "BUTTON")

    def test_keys_and_go_to_opened_from_nowhere_close_onto_the_heading(self):
        def steps(page):
            seen = []
            for key, dialog in (("?", "#keys-dialog"), ("Control+k", "#palette")):
                page.evaluate("() => { document.activeElement.blur(); }")
                page.keyboard.press(key)
                page.wait_for_selector(f"{dialog}[open]")
                page.keyboard.press("Escape")
                seen.append(self.on(page)[:2])
            return seen
        self.assertEqual(self.keyboard(steps), [["H2", "Pipeline"]] * 2)

    def test_go_to_over_a_list_drawn_again_goes_back_to_the_same_card(self):
        def steps(page):
            self.card(page, "Cedar")
            page.keyboard.press("Control+k")
            page.wait_for_selector("#palette[open]")
            page.evaluate("() => refresh()")
            page.wait_for_timeout(200)
            page.keyboard.press("Escape")
            return self.on(page)
        self.assertEqual(self.keyboard(steps)[::2], ["BUTTON", self.jobs["Cedar"]])

    def test_go_to_over_a_panel_goes_back_into_it_and_then_to_the_card(self):
        def steps(page):
            self.enter(page, "Cedar")
            page.focus("#job-tab-posting")
            page.keyboard.press("Control+k")
            page.wait_for_selector("#palette[open]")
            page.keyboard.press("Escape")
            first = self.on(page)
            page.keyboard.press("Escape")
            return first, self.on(page)
        first, then = self.keyboard(steps)
        self.assertEqual(first[1], "Posting")
        self.assertEqual(then[::2], ["BUTTON", self.jobs["Cedar"]])

    def test_going_somewhere_with_go_to_lands_on_its_heading(self):
        def steps(page):
            seen = {}
            for word in ("Sources", "Closed", "Ready to send", "Work history", "Mail"):
                self.card(page, "Cedar")
                page.keyboard.press("Control+k")
                page.wait_for_selector("#palette[open]")
                page.keyboard.type(word)
                page.wait_for_timeout(100)
                page.keyboard.press("Enter")
                page.wait_for_timeout(700)
                seen[word] = self.on(page)[:2]
                page.evaluate("() => showTab('pipeline')")
            return seen
        for word, (tag, words) in self.keyboard(steps).items():
            with self.subTest(word=word):
                self.assertEqual(tag, "BUTTON" if word == "Mail" else "H2")
                self.assertTrue(words.startswith(word), words)


    def test_go_to_from_the_side_menu_lands_on_the_title_too(self):
        # The button it was opened from is still there, so focus went back to it, on a page it isn't about (#732).
        def steps(page):
            seen = {}
            for word, address in (("export", "#profile/workspace"), ("prospects", "#radar"), ("glossary", "#help/words"), ("work history", "#profile/history"),
                                  ("closed", "#archive"), ("claude usage", "#sources")):
                page.evaluate("() => showTab('sources')")
                page.focus(".rail [data-tab=sources]")
                page.keyboard.press("Control+k")
                page.wait_for_selector("#palette[open]")
                page.keyboard.type(word)
                page.wait_for_timeout(100)
                page.keyboard.press("Enter")
                page.wait_for_timeout(700)
                seen[word] = (page.evaluate("() => location.hash").startswith(address), self.on(page)[:2], page.evaluate("""() => {
                  const el = document.activeElement, box = el.getBoundingClientRect(); return !el.closest(".rail") && box.top >= 0 && box.bottom <= innerHeight; }"""))
            return seen
        for word, (there, (tag, words), seen) in self.keyboard(steps).items():
            with self.subTest(word=word):
                self.assertTrue(there)
                self.assertIn(tag, ("H1", "H2"), words)
                self.assertTrue(seen, words)

    def test_go_to_you_took_back_leaves_you_in_the_box_you_were_typing_in(self):
        def steps(page):
            page.wait_for_selector("#profile-view input[type=text]")
            page.locator("#profile-view input[type=text]").first.focus()
            page.keyboard.type("x")
            page.evaluate("() => { window.confirm = () => false; }")
            page.keyboard.press("Control+k")
            page.wait_for_selector("#palette[open]")
            page.keyboard.type("work history")
            page.wait_for_timeout(100)
            page.keyboard.press("Enter")
            page.wait_for_timeout(300)
            return page.evaluate("() => location.hash"), self.on(page)[0]
        self.assertEqual(self.keyboard(steps, "#profile/basics", "#profile-view h2"), ("#profile/basics", "INPUT"))

    def test_a_link_out_of_a_job_opened_from_the_side_menu_lands_on_what_it_names(self):
        # Closing the panel gave focus back to the menu button, and the page scrolled without it (#727).
        def steps(page):
            seen = []
            for _again in (1, 2):  # The guide's page isn't loaded the first time, and is the second.
                page.evaluate("() => showTab('pipeline')")
                page.focus(".rail [data-tab=pipeline]")
                page.evaluate("(id) => openJob(id)", self.jobs["Birch"])
                self.panel_is(page, "Birch")
                page.evaluate("() => { document.querySelector('#drawer').append(h('a', { href: '#help/dashboard/documents', id: 'out' }, 'assay')); }")
                page.focus("#out")
                page.keyboard.press("Enter")
                page.wait_for_function("() => document.activeElement.closest('#help-page')")
                seen.append(self.on(page)[:2])
            return seen
        self.assertEqual(self.keyboard(steps), [["H3", "Documents"]] * 2)

    def test_closing_a_job_opened_from_the_side_menu_by_going_back_gives_the_button(self):
        def steps(page):
            page.focus(".rail [data-tab=pipeline]")
            page.evaluate("(id) => { location.hash = `#job-${id}`; }", self.jobs["Birch"])
            self.panel_is(page, "Birch")
            page.go_back()
            page.wait_for_function("() => !openJobId")
            return self.on(page)[0]
        self.assertEqual(self.keyboard(steps), "BUTTON")


class Redrawn(Focus):
    """A page drawn again keeps focus on the same control."""

    def test_a_card_and_a_prospect_keep_focus_through_a_refresh(self):
        def steps(page):
            self.card(page, "Cedar")
            page.evaluate("() => refresh()")
            page.wait_for_timeout(200)
            board = self.on(page)
            page.evaluate("() => showTab('radar')")
            page.locator(f"#radar tr[data-id='{self.jobs['Elm']}'] button:text-is('Pass')").focus()
            page.evaluate("() => refresh()")
            page.wait_for_timeout(200)
            return board, self.on(page)
        board, row = self.keyboard(steps)
        self.assertEqual(board[::2], ["BUTTON", self.jobs["Cedar"]])
        self.assertEqual(row, ["BUTTON", "Pass", self.jobs["Elm"]])

    def test_pass_on_a_prospects_row_goes_on_to_the_next_row(self):
        def steps(page):
            rows = page.locator("#radar tbody tr[data-id]").evaluate_all("(rows) => rows.map((r) => Number(r.dataset.id))")
            page.locator("#radar tbody tr[data-id]").first.locator("button:text-is('Pass')").focus()
            page.keyboard.press("Enter")
            page.wait_for_function("(id) => !document.querySelector(`#radar tr[data-id='${id}']`)", arg=rows[0])
            page.wait_for_timeout(300)
            return rows, self.on(page)
        rows, on = self.keyboard(steps, "#radar", "#radar tbody tr[data-id]")
        self.assertEqual(on, ["BUTTON", "Pass", rows[1]])

    def test_enter_held_down_on_pass_passes_one(self):
        # Focus goes on to the next row's Pass, which the same press must not reach.
        def steps(page):
            second = page.locator("#radar tbody tr[data-id]").nth(1).get_attribute("data-id")
            page.locator("#radar tbody tr[data-id]").first.locator("button:text-is('Pass')").focus()
            new = "() => state.jobs.filter((j) => j.status === 'new').length"
            page.keyboard.down("Enter")
            page.keyboard.down("Enter")  # Still held, while the pass is on its way.
            page.wait_for_function("(id) => document.activeElement.matches(`#radar tr[data-id='${id}'] button`)", arg=second)
            for _ in range(4):  # And once focus is on the next row.
                page.keyboard.down("Enter")
            page.keyboard.up("Enter")
            support.settled(page)
            left = page.evaluate(new)
            page.keyboard.press("Enter")
            page.wait_for_selector(f"#radar tr[data-id='{second}']", state="detached")
            return left, page.evaluate(new)
        self.assertEqual(self.keyboard(steps, "#radar", "#radar tbody tr[data-id]"), (1, 0))

    def test_save_the_rule_keeps_focus(self):
        def steps(page):
            page.route("**/api/work-search/rule", lambda route: route.fulfill(status=200, content_type="application/json", body="{}"))
            self.press(page, "Save the rule", "#worksearch-view")
            page.wait_for_timeout(700)
            return self.on(page)
        self.assertEqual(self.keyboard(steps, "#worksearch", "#worksearch-view button")[:2], ["BUTTON", "Save the rule"])

    def test_a_save_thats_refused_gives_its_button_back(self):
        def steps(page):
            page.route("**/api/work-search/rule", lambda route: route.fulfill(status=400, content_type="application/json", body='{"error": "Not now."}'))
            self.press(page, "Save the rule", "#worksearch-view")
            page.wait_for_function("() => document.querySelector('#worksearch-view .error').textContent")
            return self.on(page)
        self.assertEqual(self.keyboard(steps, "#worksearch", "#worksearch-view button")[:2], ["BUTTON", "Save the rule"])

    def test_a_panels_button_and_a_box_being_typed_in_keep_focus(self):
        def steps(page):
            self.enter(page, "Cedar")
            page.focus("#drawer textarea[aria-label='Your notes']")
            page.keyboard.type("Asked about rigs")
            page.keyboard.press("Home")
            page.evaluate("(id) => openJob(id)", self.jobs["Cedar"])
            page.wait_for_timeout(300)
            page.keyboard.type("I ")
            box = self.on(page)[1], page.evaluate("() => document.activeElement.value")
            self.press(page, "Save notes")
            support.settled(page)
            return box, self.on(page)
        box, button = self.keyboard(steps)
        self.assertEqual(box, ("Your notes", "I Asked about rigs"))
        self.assertEqual(button[:2], ["BUTTON", "Save notes"])

    def test_another_jobs_panel_is_said_from_its_top(self):
        # Next in the panel is another dialog's worth of page, so focus is on the panel, which its job names.
        def steps(page):
            self.enter(page, "Birch")
            page.keyboard.press("j")
            page.wait_for_timeout(500)
            return page.evaluate("() => document.activeElement.id")
        self.assertEqual(self.keyboard(steps), "drawer")

    def test_a_click_on_the_page_itself_isnt_undone(self):
        def steps(page):
            self.card(page, "Cedar")
            page.mouse.click(700, 78)
            page.wait_for_timeout(100)
            before = self.on(page)[0]
            page.evaluate("() => refresh()")
            page.wait_for_timeout(200)
            return before, self.on(page)[0]
        self.assertEqual(self.keyboard(steps), ("BODY", "BODY"))

    def test_a_removed_fact_goes_on_to_the_next_ones_cross(self):
        def steps(page):
            crosses = page.locator("#profile-view .profile-fact button")
            names = crosses.evaluate_all("(els) => els.slice(0, 2).map((el) => el.getAttribute('aria-label'))")
            crosses.first.focus()
            page.keyboard.press("Enter")
            return names, self.on(page)
        names, on = self.keyboard(steps, "#profile/achievements", "#profile-view .profile-fact button")
        self.assertEqual(on[1], names[1])


class Upcoming(test_announce.InTheBrowser):
    """A round coming up opens at what there is to do for it: its brief, or the button that has one written (#604)."""

    def opened(self, brief: bool, folder: bool = True, writing: bool = False) -> dict:
        (self.folder / "resume.md").write_text(support.RESUME, encoding="utf-8")
        job = self.job("interviewing", applied_at=store.now())
        if not folder:
            self.conn.execute("UPDATE jobs SET app_folder = NULL WHERE id = ?", (job,))
        if brief:
            (self.folder / prep.BRIEF).write_text(support.BRIEF, encoding="utf-8")
        if writing:
            store.log_event(self.conn, job, prep.STARTED, "Writing")
        at = datetime.now().replace(hour=9, minute=0) + timedelta(days=1)
        interviews.add_round(self.conn, job, {"at": at.strftime("%Y-%m-%dT%H:%M"), "kind": "phone_screen", "with_whom": "Dana"})
        self.conn.commit()

        def look(page):
            page.set_default_timeout(8000)
            asked = []
            page.on("dialog", lambda dialog: asked.append(dialog.message))
            page.locator("#orders li[data-key^='Upcoming|'] .order").first.focus()
            page.keyboard.press("Enter")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.wait_for_timeout(200)
            box = page.evaluate("() => { const b = document.activeElement.getBoundingClientRect(); return [b.top, b.bottom, innerHeight]; }")
            return {**self.focused(page), "box": box, "asked": asked}
        return self.browse(look, "", width=850, height=530)  # As 1280 by 800 at 150% zoom.

    def test_with_no_brief_focus_is_on_interview_prep_in_view(self):
        on = self.opened(brief=False)
        self.assertEqual((on["tag"], on["text"]), ("BUTTON", "Interview prep"))
        top, bottom, height = on["box"]
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(bottom, height)
        self.assertEqual(on["asked"], [], "nothing is spent, or asked, until it's pressed")

    def test_with_a_brief_focus_is_on_the_brief(self):
        on = self.opened(brief=True)
        self.assertEqual(on["tag"], "SUMMARY")
        self.assertIn("Interview prep brief", on["text"])

    def test_while_its_being_written_focus_is_on_the_note_that_says_so(self):
        self.assertIn("Claude is writing your interview prep", self.opened(brief=False, writing=True)["text"])

    def test_where_one_cant_be_written_focus_stays_on_the_panel(self):
        self.assertEqual(self.opened(brief=False, folder=False)["id"], "drawer")


class Help(test_announce.InTheBrowser):
    """Choosing a page in Help puts focus on that page, and a narrow window lists the pages in one box (#658)."""

    HEADING = """() => { const el = document.activeElement; const box = el.getBoundingClientRect();
      return [el.tagName, el.textContent, box.top >= 0 && box.bottom <= innerHeight, location.hash]; }"""

    def help(self, steps, width: int = 1280, address: str = "#help"):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#help-page h1")
            return steps(page)
        return self.browse(look, address, width=width, height=844)

    def there(self, page, address: str) -> list:
        page.wait_for_function("(address) => location.hash === address && /^H[1-4]$/.test(document.activeElement.tagName)", arg=address)
        page.wait_for_timeout(150)
        return page.evaluate(self.HEADING)

    def test_a_page_chosen_from_the_list_takes_focus_at_its_heading(self):
        def steps(page):
            page.evaluate("() => window.scrollTo(0, 400)")
            page.focus("#help-pages a[href='#help/mail']")
            page.keyboard.press("Enter")
            return self.there(page, "#help/mail"), page.locator("#help-page h1").inner_text()
        (tag, words, seen, _at), title = self.help(steps)
        self.assertEqual((tag, words, seen), ("H1", title, True))

    def test_a_link_to_a_heading_takes_focus_there(self):
        def steps(page):
            page.focus("#help-page a[href^='#help/']")
            page.evaluate("() => { document.activeElement.setAttribute('href', '#help/dashboard/settings'); }")
            page.keyboard.press("Enter")
            return self.there(page, "#help/dashboard/settings")
        tag, words, seen, _at = self.help(steps)
        self.assertEqual((tag, words, seen), ("H2", "Settings", True))

    def test_a_narrow_window_has_one_box_for_the_pages(self):
        def steps(page):
            box = page.get_by_role("combobox", name="Page", exact=True)
            links = page.locator("#help-pages a:visible").count()
            top = page.locator("#help-page h1").bounding_box()["y"]
            options = box.locator("option").count(), page.locator("#help-pages a").count()
            # An arrow changes a closed box at once, so focus stays on it: the next one goes on from there (#683).
            box.focus()
            seen = []
            for _press in range(3):
                page.keyboard.press("ArrowDown")
                at = page.evaluate("() => `#help/${document.querySelector('.help-pages-box').value}`")
                page.wait_for_function("(at) => location.hash === at && helpOnShow && `#help/${helpOnShow.name}` === at", arg=at)
                page.wait_for_timeout(150)
                seen.append(page.evaluate("() => [document.activeElement.className, location.hash.slice(6), document.activeElement.value]"))
            page.keyboard.press("Tab")
            inside = page.evaluate("() => document.querySelector('#help-page').contains(document.activeElement)")
            return links, top, options, seen, inside, page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
        links, top, options, seen, inside, fits = self.help(steps, 390)
        self.assertEqual(links, 0)
        self.assertLess(top, 420)
        self.assertEqual(options[0], options[1])
        names = [page["name"] for page in guide.pages()][1:4]
        self.assertEqual(seen, [["help-pages-box", name, name] for name in names])
        self.assertTrue(inside)
        self.assertTrue(fits)

    def test_profiles_section_box_keeps_focus_too(self):
        def look(page):
            page.set_default_timeout(8000)
            box = page.get_by_role("combobox", name="Section", exact=True)
            box.focus()
            seen = []
            for _press in range(2):
                before = page.evaluate("() => location.hash")
                page.keyboard.press("ArrowDown")
                page.wait_for_function("""(before) => location.hash !== before
                  && location.hash === `#profile/${document.querySelector(".profile-rail-select").value}`""", arg=before)  # The new section's own box.
                seen.append(page.evaluate("() => [document.activeElement.className, `#profile/${document.activeElement.value}` === location.hash]"))
            # A section chosen any other way still puts focus on its heading.
            page.evaluate("() => { document.activeElement.blur(); location.hash = '#profile/history'; }")
            page.wait_for_function("() => document.activeElement.tagName === 'H2'")
            return seen
        self.assertEqual(self.browse(look, "#profile/basics", width=390, height=844), [["profile-rail-select", True]] * 2)

    def test_two_quick_presses_move_profiles_section_box_two_sections(self):
        # The box went back to the section on show until the next one's answer was in, so a second press went from there (#930).
        def look(page):
            box = page.get_by_role("combobox", name="Section", exact=True)
            box.focus()
            start = box.evaluate("(el) => el.selectedIndex")
            held = support.Held(page, "**/api/profile")
            page.keyboard.press("ArrowDown")
            page.keyboard.press("ArrowDown")
            page.wait_for_function("(at) => document.activeElement.selectedIndex === at", arg=start + 2, timeout=5000)
            wanted = box.input_value()
            page.wait_for_function("(at) => location.hash === `#profile/${at}`", arg=wanted, timeout=5000)
            held.go()
            support.settled(page)
            return page.evaluate("() => [document.activeElement.className, document.activeElement.value, location.hash]") == ["profile-rail-select", wanted, f"#profile/{wanted}"]
        self.assertTrue(self.browse(look, "#profile/basics", width=390, height=844))

    def test_profiles_section_box_goes_back_when_you_keep_your_edits(self):
        def look(page):
            page.evaluate("() => { window.asked = 0; window.confirm = () => { window.asked += 1; return false; }; }")
            page.locator("#profile-view input[type=text]:visible").first.fill("Changed")
            box = page.get_by_role("combobox", name="Section", exact=True)
            box.focus()
            page.keyboard.press("ArrowDown")
            page.wait_for_function("() => window.asked")
            support.settled(page)
            return box.input_value(), page.evaluate("() => location.hash"), page.locator("#profile-view input[type=text]:visible").first.input_value()
        self.assertEqual(self.browse(look, "#profile/basics", width=390, height=844), ("basics", "#profile/basics", "Changed"))

    def test_a_wide_window_keeps_the_list(self):
        self.assertEqual(self.help(lambda page: (page.locator("#help-pages select").is_visible(), page.locator("#help-pages a").first.is_visible())),
                         (False, True))

    def test_opening_help_from_the_rail_leaves_focus_on_the_rail(self):
        def steps(page):
            page.focus(".rail-nav button[data-tab='help']")
            page.keyboard.press("Enter")
            page.wait_for_selector("#help-page h1")
            page.wait_for_timeout(200)
            return page.evaluate("() => document.activeElement.dataset.tab")

        def look(page):
            page.wait_for_selector("#board")
            return steps(page)
        self.assertEqual(self.browse(look, "#pipeline"), "help")


class OnePlace(unittest.TestCase):
    def test_the_panel_and_go_to_keep_no_list_of_their_own(self):
        app = (STATIC / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("drawerOpener", app)
        self.assertNotIn("paletteFrom", app)


class InsideAFold(Focus):
    """A control drawn again inside a closed fold can't take focus, so the panel's own next nearest thing does (#674)."""

    def person(self, name: str) -> int:
        added = interviews.add_person(self.conn, self.jobs["Alder"], {"name": name, "role": "recruiter"})
        self.conn.commit()
        return added

    def open_people(self, page) -> None:
        page.wait_for_selector("#drawer:not([hidden]) .people-block")
        page.click("#drawer [role=tab]:text-is('Overview')")

    def people(self, steps) -> list:
        def look(page):
            page.set_default_timeout(8000)
            self.open_people(page)
            return steps(page)
        return self.browse(look, f"#job-{self.jobs['Alder']}")

    def test_adding_a_person_leaves_you_under_people(self):
        def steps(page):
            page.focus("#drawer .add-person summary")
            page.keyboard.press("Enter")
            page.fill("#drawer [aria-label='Their name']", "Dana Reyes")
            self.press(page, "Add person")
            page.wait_for_selector("#drawer li[data-person]")
            return self.on(page)
        self.assertEqual(self.people(steps)[:2], ["H3", "People"])

    def test_removing_the_only_person_never_lands_on_another_kind_of_remove(self):
        # A round's Remove deletes the round and its notes, and Enter is still under the finger.
        self.person("Dana Reyes")
        interviews.add_round(self.conn, self.jobs["Alder"], {"at": "2026-01-20", "kind": "phone_screen"})
        self.conn.commit()

        def steps(page):
            page.focus("#drawer li[data-person] button")
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('#drawer li[data-person]')")
            return self.on(page)
        self.assertEqual(self.people(steps)[:2], ["H3", "People"])

    def test_removing_one_of_two_goes_to_the_next(self):
        self.person("Dana Reyes")
        self.person("Lin Park")

        def steps(page):
            page.focus("#drawer li[data-person] button")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelectorAll('#drawer li[data-person]').length === 1")
            return [*self.on(page), page.evaluate("() => Boolean(document.activeElement.closest('li[data-person]'))")]
        self.assertEqual(self.people(steps), ["BUTTON", "Remove", None, True])


class PlaceInThePanel(Focus):
    """The panel drawn again for the same job stays where it was, so you see what the button did (#678)."""

    def test_saving_something_low_doesnt_jump_to_the_top(self):
        def steps(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer [role=tab]:text-is('Overview')")
            found = []
            for fill, button, done in (("#drawer [aria-label='Your notes']", "Save notes", "() => state.jobs.some((job) => job.notes === 'Typed.')"),
                                       ("#drawer [aria-label='Note about reaching out']", "Reached out",
                                        "() => state.jobs.some((job) => job.company === 'Alder' && job.reached_out)")):
                page.fill(fill, "Typed.")
                target = page.locator(f"#drawer button:visible:text-is('{button}')").first
                target.scroll_into_view_if_needed()
                before = page.evaluate("() => document.getElementById('drawer').scrollTop")
                target.click()
                page.wait_for_function(done)
                page.wait_for_timeout(300)
                after, most = page.evaluate("() => { const d = document.getElementById('drawer'); return [d.scrollTop, d.scrollHeight - d.clientHeight]; }")
                # "Not saved yet" is gone, so the panel may be shorter than where you were.
                found.append((min(before, most), after))
            page.evaluate("(id) => openJob(id)", self.jobs["Birch"])
            page.wait_for_timeout(200)
            return found, page.evaluate("() => document.getElementById('drawer').scrollTop")
        found, other = self.browse(steps, f"#job-{self.jobs['Alder']}", width=1280, height=600)
        for before, after in found:
            self.assertGreater(before, 0)
            self.assertAlmostEqual(before, after, delta=2)
        self.assertEqual(other, 0, "another job's panel opens at its top")


if __name__ == "__main__":
    unittest.main()
