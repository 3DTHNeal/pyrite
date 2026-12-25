"""What you do between pressing Save and its answer is kept (#928, #929). A save covers what was in its boxes at the press:
what you type after it stays, unsaved, with the save's own text as where it began, and a press that records something is one
press, however often the page is drawn before it's answered. In Chromium, on the suite's workspace. Skips without Playwright.

Each answer that's late is held by the test until the page has been put to it, so none of these needs a slow server."""
import json
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import date, timedelta

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.
from support import CFG

import test_steady_page
from pyrite import offers, server, store, tracking

ACTION = "**/api/job/*/action"
UNSAVED = "Not saved yet"
NOTES = "SELECT notes FROM jobs WHERE id = ?"
REACHED = "SELECT detail FROM events WHERE job_id = ? AND kind = 'reached_out' ORDER BY id"


class Held:
    """The requests to one address, each held until the test lets them go. Only the last one made for an address holds."""

    def __init__(self, page, address=ACTION):
        self.page, self.waiting, self.open = page, [], False
        page.route(address, self.take)

    def take(self, route):
        if self.open or route.request.method != "POST":
            route.continue_()
        else:
            self.waiting.append(route)

    def out(self, count=1):
        """Once the page has sent this many that aren't answered."""
        while len(self.waiting) < count:
            self.page.evaluate("fetch('/api/alive').then((res) => res.json())")
        return self

    def go(self):
        """Lets them all go, and those to come, and waits for the page to have drawn what they answered."""
        self.open = True
        for route in self.waiting:
            route.continue_()
        support.settled(self.page)

    def refuse(self, status=400, said="The disk is full"):
        self.open = True
        for route in self.waiting:
            route.fulfill(status=status, content_type="application/json", body=json.dumps({"error": said}))
        support.settled(self.page)


class Saving(test_steady_page.Steady):
    def clear(self):
        self.conn.execute("DELETE FROM rounds")
        super().clear()

    def setUp(self):
        super().setUp()
        # A run would write to the workspace, and nothing here is about one.
        patcher = mock.patch.object(server, "IS_EXAMPLE", False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def one(self, status="interviewing", **kw):
        times = {"applied_at": store.now(), "offer_at": store.now() if status == "offer" else None}
        [job] = self.jobs(status, 1, **{**times, **kw})
        return job

    def round(self, job):
        tracking.add_round(self.conn, job, {"at": (date.today() + timedelta(days=9)).isoformat(), "kind": "phone_screen"})
        self.conn.commit()

    def told(self, sql, job):
        with closing(store.connect(store.DB_PATH)) as conn:
            return [row[0] for row in conn.execute(sql, (job,)).fetchall()]

    def ready(self, page):
        self.up(page)
        support.settled(page)


# Every box that has a Save of its own: where it is, what opens it, the box, its Save, and what's on file for it.
BOXES = {
    "a job's notes": ("interviewing", "#job-{}", [], "#drawer textarea[aria-label='Your notes']", "#drawer button:text-is('Save notes'):visible", NOTES),
    "a job's next step": ("interviewing", "#job-{}", [], "#drawer input[aria-label='Next step']", "#next-step button:text-is('Save')", "SELECT next_action FROM jobs WHERE id = ?"),
    "a round's notes": ("interviewing", "#job-{}", ["#drawer li.round button:text-is('How it went'), #drawer li.round button:text-is('Edit notes')"],
                        "#drawer li.round textarea", "#drawer li.round button:text-is('Save notes')", "SELECT notes FROM rounds WHERE job_id = ?"),
    "the edit form": ("interviewing", "#job-{}", ["#drawer details.more > summary", "#drawer .job-actions button:text-is('Edit')"],
                      "#drawer .edit-form label:has-text('Pay') input", "#drawer .edit-form button:text-is('Save changes')", "SELECT comp FROM jobs WHERE id = ?"),
    "an offer's notes": ("offer", "#pipeline/offer", ["[data-open=notes]"], "[data-edit=notes] textarea", "[data-edit=notes] button:text-is('Save notes')", NOTES),
    "an offer's terms": ("offer", "#pipeline/offer", ["[data-open=terms]"], "[data-edit=terms] input[aria-label^='Bonus']", "[data-edit=terms] button:text-is('Save terms')",
                         "SELECT json_extract(offer_terms, '$.bonus') FROM jobs WHERE id = ?"),
    "a stage's next step": ("offer", "#pipeline/offer", ["[data-open=next]"], ".stage-next input[aria-label^='Next step for']", ".stage-next button:text-is('Save')",
                            "SELECT next_action FROM jobs WHERE id = ?"),
}


class TypedAfterThePress(Saving):
    def test_it_stays_unsaved_and_the_next_save_takes_it(self):
        for name, (status, address, opens, box, save, filed) in BOXES.items():
            with self.subTest(name):
                self.clear()
                job = self.one(status)
                self.round(job)

                def look(page, job=job, opens=opens, box=box, save=save, filed=filed):
                    self.ready(page)

                    def there():
                        for press in opens:
                            if not page.locator(box).locator("visible=true").count() and page.locator(press).count():
                                page.locator(press).first.click()
                        return page.locator(box).first
                    there().fill("First")
                    held = Held(page)
                    page.locator(save).first.click()
                    held.out()
                    there().focus()
                    page.keyboard.press("End")
                    page.keyboard.type(" and more")
                    held.go()
                    first = page.locator(box).first.input_value(), page.get_by_text(UNSAVED, exact=True).count() > 0, self.told(filed, job)
                    page.keyboard.type(" still")  # The keyboard is where it was, in what's drawn now.
                    page.locator(save).first.click()
                    support.settled(page)
                    page.wait_for_function("() => !unsavedWork()")
                    second = self.told(filed, job)
                    page.reload()
                    self.ready(page)
                    return first, second, there().input_value()
                unsaved = name not in ("a round's notes", "the edit form")  # Those say it by staying open.
                text = "First and more still"
                self.assertEqual(self.browse(look, address.format(job)), (("First and more", unsaved, ["First"]), [text], text))

    def test_a_refused_save_keeps_all_of_it(self):
        for name, (status, address, opens, box, save, filed) in BOXES.items():
            with self.subTest(name):
                self.clear()
                job = self.one(status)
                self.round(job)

                def look(page, job=job, opens=opens, box=box, save=save, filed=filed):
                    self.ready(page)
                    for press in opens:
                        if not page.locator(box).locator("visible=true").count() and page.locator(press).count():
                            page.locator(press).first.click()
                    page.locator(box).first.fill("First")
                    held = Held(page)
                    page.locator(save).first.click()
                    page.locator(box).first.focus()
                    page.keyboard.press("End")
                    page.keyboard.type(" and more")
                    held.out().refuse()
                    kept = page.locator(box).first.input_value()
                    page.locator(save).first.click()
                    support.settled(page)
                    page.wait_for_function("() => !unsavedWork()")
                    return kept, self.told(filed, job)
                self.assertEqual(self.browse(look, address.format(job)), ("First and more", ["First and more"]))

    def test_typed_before_the_panel_is_drawn_with_the_save_it_isnt_a_clash(self):
        # The save is on file, but the page hasn't read the job again.
        job = self.one()

        def look(page):
            self.ready(page)
            reads, go = [], []
            page.route(f"**/api/job/{job}", lambda route: route.continue_() if go else reads.append(route))
            page.fill(BOXES["a job's notes"][3], "First")
            page.click(BOXES["a job's notes"][4])
            while not reads:
                page.evaluate("fetch('/api/alive').then((res) => res.json())")
            page.focus(BOXES["a job's notes"][3])
            page.keyboard.press("End")
            page.keyboard.type(" and more")
            go.append(True)
            for route in reads:
                route.continue_()
            support.settled(page)
            page.click(BOXES["a job's notes"][4])
            support.settled(page)
            return page.input_value(BOXES["a job's notes"][3]), page.inner_text("#refresh-error"), self.told(NOTES, job)
        self.assertEqual(self.browse(look, f"#job-{job}"), ("First and more", "", ["First and more"]))

    def test_typing_back_to_what_was_on_file_is_an_edit_too(self):
        for name in ("a job's notes", "an offer's notes"):
            for refused in (False, True):
                with self.subTest(name, refused=refused):
                    status, address, opens, box, save, _filed = BOXES[name]
                    self.clear()
                    job = self.one(status, notes="Before")

                    def look(page, job=job, opens=opens, box=box, save=save, refused=refused):
                        self.ready(page)
                        for press in opens:
                            page.locator(press).first.click()
                        page.fill(box, "After")
                        held = Held(page)
                        page.click(save)
                        page.fill(box, "Before")
                        held.out()
                        if refused:
                            held.refuse()
                            return page.input_value(box), page.evaluate("unsavedWork()"), self.told(NOTES, job)
                        held.go()
                        found = page.input_value(box), page.evaluate("unsavedWork()"), self.told(NOTES, job)
                        page.click(save)
                        support.settled(page)
                        return *found, self.told(NOTES, job)
                    self.assertEqual(self.browse(look, address.format(job)), ("Before", False, ["Before"]) if refused else ("Before", True, ["After"], ["Before"]))

    def test_one_of_two_boxes_saved_together_changed_since(self):
        job = self.one()
        step, day = "#drawer input[aria-label='Next step']", "#drawer input[aria-label='Next step date']"

        def look(page):
            self.ready(page)
            page.fill(step, "Send the times")
            held = Held(page)
            page.click("#next-step button:text-is('Save')")
            held.out()
            page.fill(day, "2027-03-04")
            held.go()
            found = page.input_value(step), page.input_value(day)
            page.click("#next-step button:text-is('Save')")
            support.settled(page)
            return found, page.inner_text("#refresh-error"), self.told("SELECT next_action || ' ' || next_action_date FROM jobs WHERE id = ?", job)
        self.assertEqual(self.browse(look, f"#job-{job}"), (("Send the times", "2027-03-04"), "", ["Send the times 2027-03-04"]))

    def test_an_edit_made_in_another_tab_still_stops_the_second_save(self):
        job = self.one()
        _, _, _, box, save, _ = BOXES["a job's notes"]

        def look(page):
            self.ready(page)
            page.fill(box, "First")
            held = Held(page)
            page.click(save)
            held.out()
            page.focus(box)
            page.keyboard.press("End")
            page.keyboard.type(" and more")
            held.go()
            self.conn.execute("UPDATE jobs SET notes = 'Another tab' WHERE id = ?", (job,))
            self.conn.commit()
            page.click(save)
            support.settled(page)
            return page.input_value(box), "changed after you opened them" in page.inner_text("#refresh-error")
        self.assertEqual(self.browse(look, f"#job-{job}"), ("First and more", True))
        self.assertEqual(self.told(NOTES, job), ["Another tab"])

    def test_the_draft_you_are_editing(self):
        job = self.drafted()

        def look(page):
            self.open_panel(page, "Documents")
            page.click("#job-panel-documents button:text-is('Edit')")
            box = page.locator("#drawer textarea.draft-edit").nth(1)
            letter = box.input_value()
            box.fill(f"{letter}\nFirst.")
            held = Held(page)
            page.click("#drawer button:text-is('Save and check')")
            held.out()
            box.focus()
            page.keyboard.press("Control+End")
            page.keyboard.type(" And more.")
            held.go()
            first = box.input_value().endswith("First. And more."), (self.folder / "cover-letter.md").read_text(encoding="utf-8").rstrip().endswith("First.")
            page.keyboard.type(" Still.")
            page.click("#drawer button:text-is('Save and check')")
            page.locator("#drawer textarea.draft-edit").first.wait_for(state="detached")
            support.settled(page)
            return first, (self.folder / "cover-letter.md").read_text(encoding="utf-8").rstrip().endswith("First. And more. Still.")
        self.assertEqual(self.browse(look, f"#job-{job}"), ((True, True), True))

    def test_a_draft_rewritten_after_the_save_isnt_written_over(self):
        # You went on to another job while it saved, so its panel wasn't there to be drawn with what the save left.
        job = self.drafted()
        [other] = self.jobs("interviewing", 1, applied_at=store.now())
        box = "#drawer textarea.draft-edit >> nth=1"

        def look(page):
            self.open_panel(page, "Documents")
            page.click("#job-panel-documents button:text-is('Edit')")
            page.fill(box, page.input_value(box) + "\nFirst.")
            held = Held(page)
            page.click("#drawer button:text-is('Save and check')")
            held.out()
            page.fill(box, page.input_value(box) + " And more.")
            page.evaluate("(id) => openJob(id)", other)
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {other}')")
            held.go()
            (self.folder / "cover-letter.md").write_text("Rewritten by a run.\n", encoding="utf-8")
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector(box)
            page.click("#drawer button:text-is('Save and check')")
            page.wait_for_selector("#refresh-error .callout, #toast:visible")
            support.settled(page)
            return page.inner_text("#refresh-error"), page.input_value(box).endswith("First. And more.")
        said, kept = self.browse(look, f"#job-{job}")
        self.assertIn("changed since you opened the editor", said)
        self.assertTrue(kept)
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), "Rewritten by a run.\n")

    def test_a_box_whose_text_has_another_systems_line_endings(self):
        # What a script or another program put there. The box holds plain newlines, so typing and undoing it is no edit.
        job = self.one(notes="One\r\nTwo")
        _, _, _, box, save, _ = BOXES["a job's notes"]

        def look(page):
            self.ready(page)
            page.focus(box)
            page.keyboard.press("Control+End")
            page.keyboard.type("x")
            page.keyboard.press("Backspace")
            undone = page.evaluate("unsavedWork()"), page.inner_text(f"{save} + span")
            page.keyboard.type(" more")
            page.click(save)
            support.settled(page)
            return undone, self.told(NOTES, job), page.evaluate("unsavedWork()")
        self.assertEqual(self.browse(look, f"#job-{job}"), ((False, ""), ["One\nTwo more"], False))


class TwoAtOnce(Saving):
    def both(self, page, job):
        """The Offer page with the job's panel pinned beside it."""
        self.ready(page)
        page.click(f".offer-card[data-offer='{job}'] .stage-open")
        page.wait_for_selector("#drawer:not([hidden]) .job-number")
        support.settled(page)
        return "#stage-page [data-edit=notes] textarea", "#stage-page [data-edit=notes] button:text-is('Save notes')", *BOXES["a job's notes"][3:5]

    def test_a_job_open_in_its_panel_and_on_offer_has_one_unsaved_text(self):
        job = self.one("offer")

        def look(page):
            page_box, page_save, box, _save = self.both(page, job)
            page.fill(box, "Typed in the panel")
            shown = page.input_value(page_box)
            page.click(page_save)  # What it shows, not what it was drawn with.
            support.settled(page)
            return shown, page.input_value(box), self.told(NOTES, job)
        self.assertEqual(self.browse(look, "#pipeline/offer", width=1800), ("Typed in the panel", "Typed in the panel", ["Typed in the panel"]))

    def test_two_saves_out_for_one_box_go_in_the_order_you_pressed_them(self):
        for third in ("", " third"):
            with self.subTest(third=third):
                self.clear()
                job = self.one("offer")

                def look(page, job=job, third=third):
                    page_box, page_save, box, save = self.both(page, job)
                    page.fill(box, "First")
                    held = Held(page)
                    page.click(save)
                    held.out()
                    page.focus(page_box)
                    page.keyboard.press("End")
                    page.keyboard.type(" second")
                    page.click(page_save)
                    if third:
                        page.focus(page_box)
                        page.keyboard.press("End")
                        page.keyboard.type(third)
                    held.go()
                    return page.input_value(box), page.evaluate("unsavedWork()"), page.locator("#toast:visible, #refresh-error .callout").count(), self.told(NOTES, job)
                self.assertEqual(self.browse(look, "#pipeline/offer", width=1800), (f"First second{third}", bool(third), 0, ["First second"]))

    def test_typed_back_to_the_first_of_two_saves_out_stays_unsaved(self):
        # The second save is still to land, so the first one's text isn't what will be on file.
        job = self.one("offer")

        def look(page):
            page_box, page_save, box, save = self.both(page, job)
            page.fill(box, "First")
            held = Held(page)
            page.click(save)
            held.out()
            page.fill(page_box, "Second")
            page.click(page_save)
            page.fill(page_box, "First")
            held.go()
            page.wait_for_function("() => !savesOut.size")
            support.settled(page)
            return page.input_value(box), page.evaluate("unsavedWork()"), self.told(NOTES, job)
        self.assertEqual(self.browse(look, "#pipeline/offer", width=1800), ("First", True, ["Second"]))

    def test_a_round_added_while_you_went_on_to_another_job(self):
        # What's said and where focus goes are for the job it was added to, not the one on show.
        first, second = self.jobs("interviewing", 2, applied_at=store.now())
        self.round(second)

        def look(page):
            self.ready(page)
            page.evaluate("() => { window.said = []; const was = announce; announce = (text) => { said.push(text); was(text); }; }")
            page.click("#drawer .add-round > summary")
            page.fill("#drawer .add-round input[aria-label=\"Round's day\"]", (date.today() + timedelta(days=3)).isoformat())
            held = Held(page)
            page.click("#drawer button:text-is('Add round')")
            held.out()
            page.evaluate("(id) => openJob(id)", second)
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {second}')")
            page.focus("#drawer button:text-is('Save notes'):visible")
            held.go()
            return page.evaluate("document.activeElement.textContent"), page.evaluate("said.filter((text) => text.startsWith('Round added'))")
        self.assertEqual(self.browse(look, f"#job-{first}"), ("Save notes", []))
        self.assertEqual(len(self.told("SELECT id FROM rounds WHERE job_id = ?", first)), 1)

    def test_a_refusal_for_a_form_thats_been_drawn_again_is_still_said(self):
        first, second = self.jobs("interviewing", 2, applied_at=store.now())

        def look(page):
            self.ready(page)
            page.click("#drawer .add-person > summary")
            page.fill("#drawer input[aria-label='Their name']", "Ann Ode")
            held = Held(page)
            page.click("#drawer button:text-is('Add person')")
            held.out()
            for job in (second, first):  # Away and back, so the form that sent it is gone.
                page.evaluate("(id) => openJob(id)", job)
                page.wait_for_selector(f"#drawer .job-number:text-is('Job {job}')")
            held.refuse()
            return page.locator("#toast:visible:has-text('The disk is full')").count(), page.input_value("#drawer input[aria-label='Their name']")
        self.assertEqual(self.browse(look, f"#job-{first}"), (1, "Ann Ode"))

    def test_a_save_out_for_one_job_leaves_the_next_ones_panel_alone(self):
        for refused in (False, True):
            with self.subTest(refused=refused):
                self.clear()
                first, second = self.jobs("interviewing", 2, applied_at=store.now())
                box, save = BOXES["a job's notes"][3:5]

                def look(page, first=first, second=second, refused=refused, box=box, save=save):
                    self.ready(page)
                    page.evaluate("(id) => openJob(id)", first)
                    page.wait_for_selector(f"#drawer .job-number:text-is('Job {first}')")
                    page.fill(box, "First")
                    held = Held(page)
                    page.click(save)
                    held.out()
                    page.focus(box)
                    page.keyboard.press("End")
                    page.keyboard.type(" and more")
                    page.evaluate("(id) => openJob(id)", second)
                    page.wait_for_selector(f"#drawer .job-number:text-is('Job {second}')")
                    page.fill(box, "The other one")
                    if refused:
                        held.refuse()
                    else:
                        held.go()
                    at = page.inner_text("#drawer .job-number"), page.input_value(box), page.inner_text("#refresh-error"), page.locator("#toast:visible").count()
                    page.evaluate("(id) => openJob(id)", first)
                    page.wait_for_selector(f"#drawer .job-number:text-is('Job {first}')")
                    return at, page.input_value(box), page.inner_text(f"{save} + span")
                self.assertEqual(self.browse(look, "#pipeline/interviewing", width=1800),
                                 ((f"Job {second}", "The other one", "", int(refused)), "First and more", UNSAVED))
                self.assertEqual(self.told(NOTES, first), ["" if refused else "First"])

    def test_a_panel_you_closed_while_it_saved_stays_closed(self):
        job = self.one()

        def look(page):
            self.ready(page)
            page.fill(BOXES["a job's notes"][3], "First")
            held = Held(page)
            page.click(BOXES["a job's notes"][4])
            held.out()
            page.keyboard.press("Escape")
            page.wait_for_selector("#drawer", state="hidden")
            held.go()
            return page.locator("#drawer:visible").count(), page.evaluate("unsavedWork()")
        self.assertEqual(self.browse(look, f"#job-{job}"), (0, False))
        self.assertEqual(self.told(NOTES, job), ["First"])

    def test_a_board_check_that_ends_while_it_saves(self):
        for name in ("a job's notes", "an offer's notes"):
            with self.subTest(name):
                status, address, _opens, box, save, _filed = BOXES[name]
                self.clear()
                job = self.one(status)

                def look(page, job=job, box=box, save=save):
                    self.ready(page)
                    page.fill(box, "First")
                    held = Held(page)
                    page.click(save)
                    held.out()
                    page.focus(box)
                    page.keyboard.press("End")
                    page.keyboard.type(" and more")
                    page.evaluate("document.activeElement.blur()")  # So nothing is kept for being typed in.
                    self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), job))
                    self.conn.commit()
                    self.again(page)
                    page.evaluate("renderStage(true)")
                    during = page.input_value(box)
                    held.go()
                    return during, page.input_value(box), page.evaluate("unsavedWork()"), self.told(NOTES, job)
                self.assertEqual(self.browse(look, address.format(job)), ("First and more", "First and more", True, ["First"]))


class OnePress(Saving):
    """#929."""

    def waiting(self, **kw):
        return self.one("applied", **{"next_action": "Follow up", "next_action_date": date.today().isoformat(),
                                      "applied_at": (date.today() - timedelta(days=9)).isoformat() + "T12:00:00+00:00", **kw})

    def lately(self):
        return (date.today() - timedelta(days=2)).isoformat() + "T12:00:00+00:00"

    def rows(self):
        """Each press on Waiting that records something, as (its button, the job's fields, the events it leaves)."""
        long_ago = (date.today() - timedelta(days=200)).isoformat() + "T12:00:00+00:00"
        yield "I followed up", {}, "reached_out"
        yield "I reached out", {"applied_at": self.lately(), "next_action_date": (date.today() + timedelta(days=9)).isoformat()}, "reached_out"
        yield "I sent a last note", {"applied_at": long_ago, "next_action": None, "next_action_date": None}, "reached_out"
        yield "Got a reply", {}, "responded"
        yield "Ghosted", {}, "ghosted"
        yield "Withdraw", {}, "withdrawn"

    def test_however_often_the_page_is_drawn_two_presses_record_one(self):
        for label, fields, kind in self.rows():
            with self.subTest(label):
                self.clear()
                job = self.waiting(**fields)
                button = f"#stage-page button:text-is('{label}')"

                def look(page, button=button):
                    self.ready(page)
                    press = "(el) => el.click()"  # Whether it's folded away or not.
                    held = Held(page)
                    page.locator(button).first.evaluate(press)
                    held.out()
                    off = []
                    for _ in range(2):
                        page.evaluate("renderStage(true)")
                        off.append(page.locator(button).first.is_disabled())
                        page.locator(button).first.evaluate("(el) => { el.disabled = false; el.click(); }")
                    page.evaluate("fetch('/api/alive').then((res) => res.json())")
                    asked = len(held.waiting)
                    held.go()
                    return off, asked
                self.assertEqual(self.browse(look, "#pipeline/waiting"), ([True, True], 1))
                self.assertEqual(len(self.told(f"SELECT id FROM events WHERE job_id = ? AND kind = '{kind}'", job)), 1)

    def test_its_off_until_the_page_has_what_it_did(self):
        # The note is on the record, but the list that says so isn't in.
        self.waiting(applied_at=self.lately(), next_action_date=(date.today() + timedelta(days=9)).isoformat())

        def look(page):
            self.ready(page)
            button = page.locator("#stage-page button:text-is('I reached out')")
            go = self.held(page)
            button.click()
            page.wait_for_selector("#toast:has-text('Logged your note')")
            page.evaluate("renderStage(true)")
            off = button.is_disabled()
            go()
            button.wait_for(state="detached")
            return off
        self.assertTrue(self.browse(look, "#pipeline/waiting"))

    def test_it_stays_off_while_what_youre_typing_holds_the_page(self):
        # The page isn't drawn under a box you're typing in, so it can't yet show what the press did.
        job, other = self.jobs("applied", 2, next_action="Follow up", next_action_date=date.today().isoformat(), applied_at=self.lately())
        self.conn.execute("UPDATE jobs SET next_action = 'Send the portfolio' WHERE id = ?", (other,))
        self.conn.commit()
        row = "#stage-page li.waiting-row:has(.stage-open[data-job='{}'])"
        step = f"{row.format(other)} input[aria-label^='Next step for']"

        def look(page):
            self.ready(page)
            button = page.locator(f"{row.format(job)} button:text-is('I followed up')")
            page.click(f"{row.format(other)} button:text-is('Change next step')")
            held = Held(page)
            button.click()
            held.out()
            page.fill(step, "Ask about it")
            held.go()
            typing = button.is_disabled(), page.input_value(step)
            page.evaluate("document.activeElement.blur()")
            self.again(page)
            support.settled(page)
            return typing, button.count(), page.input_value(step)
        self.assertEqual(self.browse(look, "#pipeline/waiting"), ((True, "Ask about it"), 0, "Ask about it"))
        self.assertEqual(len(self.told(REACHED, job)), 1)

    def test_a_note_logged_while_you_type_elsewhere_on_the_page(self):
        # Its boxes are empty again and still on show, so Reached out is off until there's something new in them.
        job, other = self.jobs("responded", 2, applied_at=store.now())
        card = "#stage-page [data-replied='{}']"
        box, press = (f"{card.format(job)} {part}" for part in (".replied-outreach input[aria-label^='What you sent']", ".replied-outreach button:text-is('Reached out')"))

        def look(page):
            self.ready(page)
            page.click(f"{card.format(job)} .replied-write")
            page.fill(box, "Sent the plans.")
            held = Held(page)
            page.click(press)
            held.out()
            page.locator(f"{card.format(other)} input:visible").first.focus()
            held.go()
            off = page.locator(press).is_disabled(), page.input_value(box)
            page.fill(box, "And the drawings.")
            page.click(press)
            support.settled(page)
            return off
        self.assertEqual(self.browse(look, "#pipeline/replied"), (True, ""))
        self.assertEqual([detail.split(". ", 1)[1] for detail in self.told(REACHED, job)], ["Sent the plans.", "And the drawings."])

    def test_a_refusal_turns_it_on_again_and_says_why(self):
        job = self.waiting()

        def look(page):
            self.ready(page)
            button = page.locator("#stage-page button:text-is('I followed up')")
            for status in (400, 409):
                held = Held(page)
                button.click()
                held.out()
                page.evaluate("renderStage(true)")
                held.refuse(status, "The disk is full")
                page.wait_for_selector("#toast:has-text('The disk is full')")
                page.wait_for_function("() => ![...document.querySelectorAll('#stage-page button')].find((b) => b.textContent === 'I followed up').disabled")
            button.click()
            button.wait_for(state="detached")
        self.browse(look, "#pipeline/waiting")
        self.assertEqual(len(self.told(REACHED, job)), 1)

    def test_a_note_logged_from_the_panel_or_replied_is_logged_once_too(self):
        for name, status, address, box, press in (
                ("the panel", "applied", "#job-{}", "#reaching-out input[aria-label='Note about reaching out']", "#reaching-out button:text-is('Reached out')"),
                ("Replied", "responded", "#pipeline/replied", ".replied-outreach input[aria-label^='What you sent']", ".replied-outreach button:text-is('Reached out')")):
            with self.subTest(name):
                self.clear()
                job = self.one(status)

                def look(page, name=name, job=job, box=box, press=press):
                    self.ready(page)
                    if name == "Replied":
                        page.click(".replied-write")
                    page.fill(box, "Sent the plans.")
                    held = Held(page)
                    page.click(press)
                    held.out()
                    page.evaluate("(id) => (openJobId ? openJob(id) : renderStage(true))", job)
                    page.wait_for_function("(box) => document.querySelector(box).value === 'Sent the plans.'", arg=box)
                    page.locator(press).evaluate("(el) => { el.disabled = false; el.click(); }")
                    page.evaluate("fetch('/api/alive').then((res) => res.json())")
                    asked = len(held.waiting)
                    page.focus(box)
                    page.keyboard.press("End")
                    page.keyboard.type(" And the drawings.")
                    held.go()
                    kept = page.input_value(box)
                    page.click(press)
                    support.settled(page)
                    return asked, kept, page.evaluate("unsavedWork()")
                self.assertEqual(self.browse(look, address.format(job)), (1, "Sent the plans. And the drawings.", False))
                self.assertEqual([detail.split(". ", 1)[1] for detail in self.told(REACHED, job)], ["Sent the plans.", "Sent the plans. And the drawings."])


class AsSentBefore(support.Base):
    """The page sends what it last saved as you typed it, which is on file trimmed or in the form it's kept in."""

    def test_a_save_after_one_whose_text_was_trimmed_is_no_clash(self):
        job = self.add(status="offer", applied_at=store.now(), offer_at=store.now())
        tracking.add_round(self.conn, job, {"at": "2026-12-14", "kind": "phone_screen"})
        [number] = self.conn.execute("SELECT id FROM rounds").fetchone()
        typed = {"base": "$158k", "per": "year", "bonus": " 10%  a year ", "equity": "", "start": "", "answer_by": "", "currency": "USD"}
        for name, first, second, clash in (
                ("notes", {"action": "note", "notes": "First \n"}, {"action": "note", "notes": "First \nand more", "was": "First \n"}, "Other"),
                ("a round", {"action": "update_round", "id": number, "fields": {"notes": "First \n"}},
                 {"action": "update_round", "id": number, "fields": {"notes": "First \nand more"}, "was": "First \n"}, "Other"),
                ("terms", {"action": "offer_terms", "terms": typed}, {"action": "offer_terms", "terms": {**typed, "equity": "None"}, "was": typed}, {**typed, "base": "$160k"}),
                ("edit", {"action": "edit", "fields": {"closes_on": " 2027-01-05 "}}, {"action": "edit", "fields": {"closes_on": "2027-01-06"}, "was": {"closes_on": " 2027-01-05 "}},
                 {"closes_on": "2027-02-02"})):
            with self.subTest(name):
                server.apply_action(self.conn, job, first, CFG)
                with self.assertRaises(server.settings.Conflict):
                    server.apply_action(self.conn, job, {**second, "was": clash}, CFG)
                server.apply_action(self.conn, job, second, CFG)
        self.assertEqual(offers.read(store.get_job(self.conn, job))["equity"], "None")


if __name__ == "__main__":
    unittest.main()
