"""The job's detail pane (#76): pinned beside the list on a wide screen and a dialog on a narrow one, one primary button
for the job's stage with the rest under More, and tabs that hold what the drawer once stacked in one long column."""
import threading
import unittest.mock as mock
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, Base

from pyrite import demo, interviews, moving, server, store, worksearch

assert support  # imported first, for the throwaway workspace


class Browsing(Base):
    """Runs `look(browser, base)` against the demo's dashboard, or skips when Playwright or its Chromium isn't here."""

    def setUp(self):
        super().setUp()
        demo.load(self.conn, CFG)
        self.conn.commit()

    def browse(self, look):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        quiet = mock.patch.object(server, "update_state", return_value={"available": False, "off": True})
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), quiet, support.answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    return look(browser, f"http://127.0.0.1:{httpd.server_address[1]}")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def until(self, page, jobs, *statuses):
        """Their statuses once the server has them, or as they stand after ten seconds. What the page shows can be from
        before the click it's waiting on, when the machine is busy (#620)."""
        for _ in range(200):
            found = [store.get_job(self.conn, int(job))["status"] for job in jobs]
            if set(found) <= set(statuses):
                break
            page.wait_for_timeout(50)
        return found

    def job_at(self, status: str) -> int:
        return self.conn.execute("SELECT id FROM jobs WHERE status = ? ORDER BY id LIMIT 1", (status,)).fetchone()[0]


LAYOUT = """() => {
  const drawer = document.getElementById("drawer").getBoundingClientRect();
  const main = document.querySelector("main").getBoundingClientRect();
  return { covers: main.right > drawer.left + 1, scrim: !document.getElementById("scrim").hidden,
           inert: document.querySelector("main").inert, modal: document.getElementById("drawer").getAttribute("aria-modal") };
}"""


class DetailPane(Browsing):
    def test_a_wide_screen_pins_the_pane_beside_the_list_and_a_narrow_one_keeps_the_dialog(self):
        job = self.job_at("applied")

        def look(browser, base):
            seen = {}
            for width, height in ((1920, 1080), (1100, 800)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.goto(f"{base}/#pipeline")
                page.click(f"#board .card[data-id='{job}']")
                page.wait_for_selector("#drawer:not([hidden]) .job-number")
                seen[width] = page.evaluate(LAYOUT)
                # The list stays usable beside a pinned pane: another card opens in the same pane.
                if width == 1920:
                    other = page.locator(f"#board .card:not([data-id='{job}'])").first
                    other_id = other.get_attribute("data-id")
                    other.click()
                    page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=other_id)
                    seen["switched"] = True
                page.close()
            return seen

        seen = self.browse(look)
        self.assertEqual(seen[1920], {"covers": False, "scrim": False, "inert": False, "modal": "false"})
        self.assertTrue(seen["switched"])
        self.assertEqual(seen[1100], {"covers": True, "scrim": True, "inert": True, "modal": "true"})

    def test_one_primary_button_and_the_rest_under_more(self):
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            actions = page.locator("#drawer .job-actions")
            primary = actions.locator(".btn.primary").all_text_contents()
            shown = actions.locator(":scope > .row > button:visible").all_text_contents()
            menu_hidden = not page.is_visible("#drawer .job-actions .more-menu button:text-is('Rejected')")
            page.click("#drawer .job-actions summary:text-is('More')")
            menu_shown = page.is_visible("#drawer .job-actions .more-menu button:text-is('Rejected')")
            return primary, shown, menu_hidden, menu_shown

        primary, shown, menu_hidden, menu_shown = self.browse(look)
        self.assertEqual(primary, ["Got a reply"])
        self.assertEqual(shown, ["Got a reply"])
        self.assertTrue(menu_hidden and menu_shown, "Rejected sits under More until it's opened")

    def test_a_job_not_yet_sent_keeps_pass_beside_its_primary_button(self):
        job = self.job_at("new")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return page.locator("#drawer .job-actions > .row > button").all_text_contents()

        self.assertEqual(self.browse(look), ["Tailor a resume next", "Pass"])

    def test_documents_says_so_while_nothing_is_written(self):
        job = self.job_at("new")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer [role=tab]:text-is('Documents')")
            return page.inner_text("#job-panel-documents")

        self.assertEqual(self.browse(look), "Nothing written for this job yet. Its resume and letter show here once they are.")

    def test_tabs_split_the_panel_and_the_choice_carries_to_the_next_job(self):
        jobs = [self.job_at("applied"), self.job_at("interviewing")]

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{jobs[0]}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            tabs = page.locator("#drawer [role=tab]").all_text_contents()
            first = page.get_attribute("#drawer [role=tab][aria-selected=true]", "data-tab")
            timeline_before = page.is_visible("#drawer .timeline")
            overview_height = page.evaluate("document.getElementById('drawer').scrollHeight")
            page.click("#drawer [role=tab]:text-is('Activity')")
            timeline_after = page.is_visible("#drawer .timeline")
            facts_after = page.is_visible("#drawer dl.facts")
            page.goto(f"{base}/#job-{jobs[1]}")
            page.wait_for_function("(id) => document.querySelector('#drawer .job-number')?.textContent === `Job ${id}`", arg=str(jobs[1]))
            carried = page.get_attribute("#drawer [role=tab][aria-selected=true]", "data-tab")
            # Arrow keys move along the tabs, as a tab list should.
            page.focus("#drawer [role=tab][aria-selected=true]")
            page.keyboard.press("ArrowLeft")
            moved = page.get_attribute("#drawer [role=tab][aria-selected=true]", "data-tab")
            return tabs, first, timeline_before, timeline_after, facts_after, carried, moved, overview_height

        tabs, first, before, after, facts_after, carried, moved, height = self.browse(look)
        self.assertEqual(tabs, ["Overview", "Documents", "Posting", "Activity"])
        self.assertEqual(first, "overview")
        self.assertFalse(before)
        self.assertTrue(after)
        self.assertFalse(facts_after)
        self.assertEqual(carried, "activity")
        self.assertEqual(moved, "posting")
        # The drawer once ran to about 2,600 px. The Overview tab fits in about a screen and a half at 1080p.
        self.assertLess(height, 1600)

    def test_escape_closes_a_pinned_pane_and_the_address_goes_back(self):
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#pipeline")
            page.click(f"#board .card[data-id='{job}']")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.keyboard.press("Escape")
            page.wait_for_selector("#drawer[hidden]", state="attached")
            return page.evaluate("location.hash"), page.evaluate("document.querySelector('main').getBoundingClientRect().right")

        hash_after, right = self.browse(look)
        self.assertEqual(hash_after, "#pipeline")
        self.assertGreater(right, 1800, "the list takes the room back once the pane closes")


class AppliedWithoutADraftInThePanel(Browsing):
    def test_a_prospect_is_recorded_as_sent_on_the_day_given(self):
        job = self.job_at("new")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer .job-actions summary:text-is('More')")
            page.click("#drawer .more-menu button:text-is('I applied without a draft')")
            page.fill("#drawer .applied-form input[type=date]", "2026-11-02")
            page.click("#drawer .applied-form button:text-is('Record it')")
            page.wait_for_selector("#drawer .job-actions button:text-is('Got a reply')")
            return page.text_content("#drawer")

        text = self.browse(look)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["applied_at"]), ("applied", "2026-11-02T12:00:00+00:00"))
        self.assertIn("Pyrite has no copy of what was sent", text)

    def test_add_a_posting_can_record_an_earlier_application_and_what_came_of_it(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#pipeline")
            page.click("#add-open")
            page.fill("#add-company", "Umbrella Systems")
            page.fill("#add-title", "Controls Lead")
            outcome_hidden = not page.is_visible("#add-outcome")
            page.check("#add-applied")
            page.fill("#add-applied-on", "2026-10-01")
            page.select_option("#add-outcome", "rejected")
            page.click("#add-save")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return outcome_hidden, page.text_content("#drawer .job-number")

        outcome_hidden, number = self.browse(look)
        self.assertTrue(outcome_hidden, "the outcome shows only once Already applied is ticked")
        row = store.get_job(self.conn, int(number.split()[-1]))
        self.assertEqual((row["company"], row["status"], row["applied_at"]), ("Umbrella Systems", "rejected", "2026-10-01T12:00:00+00:00"))

    def test_adding_a_withdrawn_job_again_as_applied_puts_its_application_back_with_undo(self):
        # #315: the one application on record, closed in Pyrite while it was still live, rather than a second one.
        job = server.add_manual_job(self.conn, CFG, "Umbrella Systems", "Test Rig Lead", "https://example.com/jobs/rig-lead")
        self.conn.execute("UPDATE jobs SET status = 'withdrawn', applied_at = '2026-11-02T12:00:00+00:00' WHERE id = ?", (job,))
        self.conn.commit()
        row = store.get_job(self.conn, job)

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#pipeline")
            page.click("#add-open")
            page.fill("#add-company", row["company"])
            page.fill("#add-title", row["title"])
            page.fill("#add-url", row["url"])
            page.check("#add-applied")
            page.click("#add-save")
            page.wait_for_selector("#toast:not([hidden]) button:text-is('Undo')")
            said, status = page.text_content("#toast"), store.get_job(self.conn, job)["status"]
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("() => document.getElementById('toast').hidden")
            self.until(page, [job], "withdrawn")
            return said, status, page.text_content("#drawer .job-number")

        with mock.patch.object(server.link, "read", side_effect=server.link.Unreadable("Nothing there.")):  # The page reads a link as it's typed.
            said, status, number = self.browse(look)
        self.assertEqual(status, "applied")
        self.assertIn("one application", said)
        self.assertEqual(number, f"Job {job}")
        self.assertEqual(store.get_job(self.conn, job)["status"], "withdrawn")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs WHERE url = ?", (row["url"],)).fetchone()[0], 1)


class PuttingItRight(Browsing):
    def open(self, page, base, job):
        page.goto(f"{base}/#job-{job}")
        page.wait_for_selector(f"#drawer:not([hidden]) .job-number:text-is('Job {job}')")

    def more(self, page, label):
        page.click("#drawer .job-actions summary:text-is('More')")
        page.click(f"#drawer .more-menu button:text-is('{label}')")

    def test_a_status_clicked_by_mistake_has_undo_and_a_way_back(self):
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            self.open(page, base, job)
            page.click("#drawer .job-actions button:text-is('Got a reply')")
            page.wait_for_selector("#toast:not([hidden]) button:text-is('Undo')")
            page.wait_for_selector("#drawer .job-actions button:text-is('Interview')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#drawer .job-actions button:text-is('Got a reply')")
            [undone] = self.until(page, [job], "applied")
            page.click("#drawer .job-actions button:text-is('Got a reply')")
            page.wait_for_selector("#drawer .job-actions button:text-is('Interview')")
            self.more(page, "Back a stage")
            page.wait_for_selector("#drawer .job-actions button:text-is('Got a reply')")
            return undone, store.get_job(self.conn, job)["status"]

        self.assertEqual(self.browse(look), ("applied", "applied"))

    def test_undo_draws_the_panel_once(self):
        # Drawn a second time a moment later, it shut a More menu you'd opened in between, on a slow machine.
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            self.open(page, base, job)
            page.click("#drawer .job-actions button:text-is('Got a reply')")
            page.wait_for_selector("#drawer .job-actions button:text-is('Interview')")
            drawn = []
            page.on("request", lambda request: drawn.append(request.url) if request.url.endswith(f"/api/job/{job}") else None)
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#drawer .drawer-title h2:focus")
            page.wait_for_selector("#drawer .job-actions button:text-is('Got a reply')")
            return len(drawn)

        self.assertEqual(self.browse(look), 1)

    def late(self, first, then):
        """The panel's address and whether it's open, once an answer about its job that was asked for by `first` comes in
        after `then`: each is JavaScript that may name `job` and `other`."""
        job, other = self.job_at("applied"), self.job_at("interviewing")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            self.open(page, base, job)
            held = []
            page.route(f"**/api/job/{job}", lambda route: held.append(route))
            with page.expect_request(f"**/api/job/{job}"):
                page.evaluate(f"([job, other]) => {{ {first}; }}", [job, other])
            page.evaluate(f"async ([job, other]) => {{ {then}; }}", [job, other])
            with page.expect_response(f"**/api/job/{job}"):
                held[0].continue_()
            page.wait_for_timeout(200)
            return page.evaluate("[location.hash, !document.getElementById('drawer').hidden]")
        return self.browse(look), job, other

    def test_a_panel_you_closed_stays_closed_when_a_late_answer_comes(self):
        # On a slow machine the panel opened itself again, and took the address with it.
        for closed in ("closeDrawer()", "location.hash = '#pipeline'; await new Promise((done) => setTimeout(done, 100))"):
            with self.subTest(closed):
                (address, shown), job, _other = self.late("openJob(job)", closed)
                self.assertFalse(shown)
                self.assertNotEqual(address, f"#job-{job}")

    def test_a_late_answer_never_takes_the_place_of_a_job_opened_since(self):
        (address, shown), _job, other = self.late("openJob(job)", "await openJob(other)")
        self.assertEqual((address, shown), (f"#job-{other}", True))
        # Nor does one for a job you asked for and then closed, or passed over for another.
        (address, shown), _job, _other = self.late("closeDrawer(); openJob(job)", "closeDrawer()")
        self.assertFalse(shown)
        (address, shown), _job, _other = self.late("closeDrawer(); location.hash = `#job-${job}`", "location.hash = '#pipeline'")
        self.assertEqual((address, shown), ("#pipeline", False))
        (address, shown), _job, other = self.late("closeDrawer(); location.hash = `#job-${job}`", "await openJob(other)")
        self.assertEqual((address, shown), (f"#job-{other}", True))

    def test_a_posting_you_added_can_be_edited_and_removed(self):
        job = server.add_manual_job(self.conn, CFG, "Umbrela Systems", "Controls Lead")
        self.conn.commit()

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("dialog", lambda dialog: dialog.accept())
            self.open(page, base, job)
            self.more(page, "Edit")
            page.fill("#drawer .edit-form label:has-text('Company') input", "Umbrella Systems")
            page.fill("#drawer .edit-form input[type=date]", "2026-12-24")
            page.click("#drawer .edit-form button:text-is('Save changes')")
            page.wait_for_selector("#drawer .drawer-title p:has-text('Umbrella Systems')")
            edited = (store.get_job(self.conn, job)["company"], store.get_job(self.conn, job)["closes_on"])
            self.more(page, "Remove")
            page.wait_for_selector("#drawer[hidden]", state="attached")
            return edited

        self.assertEqual(self.browse(look), ("Umbrella Systems", "2026-12-24"))
        self.assertIsNone(self.conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job,)).fetchone())

    def test_remove_says_when_its_activities_come_off_the_work_search_record(self):
        def look(browser, base, job):
            page, asked = browser.new_page(viewport={"width": 1920, "height": 1080}), []
            page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.dismiss()))
            self.open(page, base, job)
            self.more(page, "Remove")
            return asked
        for name, sent, on, says in (("sent", True, True, True), ("never sent", False, True, False), ("with Work search off", True, False, False)):
            with self.subTest(name):
                job = server.add_manual_job(self.conn, CFG, "Umbrella Systems", f"Controls Lead {name}")
                if sent:
                    server.apply_action(self.conn, job, {"action": "applied_without_draft"}, CFG)
                self.conn.commit()
                with mock.patch.object(worksearch, "on", return_value=on):
                    asked, = self.browse(lambda browser, base, job=job: look(browser, base, job))
                self.assertEqual("Its activities come off your work search record." in asked, says, asked)

    def test_a_boards_posting_offers_only_its_closing_date_and_missing_pay(self):
        job = self.conn.execute("SELECT id FROM jobs WHERE status = 'new' AND source_key NOT IN ('manual', 'seed') LIMIT 1").fetchone()[0]
        self.conn.execute("UPDATE jobs SET comp = '$120,000 - $140,000' WHERE id = ?", (job,))
        self.conn.commit()

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            self.open(page, base, job)
            self.more(page, "Edit")
            return page.locator("#drawer .edit-form label").all_text_contents(), page.is_visible("#drawer .more-menu button:text-is('Remove')")

        labels, remove = self.browse(look)
        self.assertEqual(labels, ["Closing date"])
        self.assertFalse(remove)


class ManyProspects(Browsing):
    def test_tick_pass_and_undo_the_lot(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#radar")
            page.wait_for_selector("#radar tbody tr[data-id]")
            bar_hidden = page.is_hidden("#radar-bulk")
            boxes = page.locator("#radar tbody tr[data-id] td.tick input")
            boxes.nth(0).check()
            boxes.nth(1).check()
            ticked = [page.locator("#radar tbody tr[data-id]").nth(n).get_attribute("data-id") for n in (0, 1)]
            drawer_shut = page.evaluate("document.getElementById('drawer').hidden")
            count = page.text_content("#radar-bulk strong")
            page.click("#radar-bulk button:text-is('Pass on these')")
            page.wait_for_selector("#toast:not([hidden]) button:text-is('Undo')")
            passed = self.until(page, ticked, "passed")
            # Gone from the page before Undo, or the wait for them to be back is over before Undo has done anything.
            page.wait_for_function("(ids) => !ids.some((id) => document.querySelector(`#radar tr[data-id='${id}']`))", arg=ticked)
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("(ids) => ids.every((id) => document.querySelector(`#radar tr[data-id='${id}']`))", arg=ticked)
            back = self.until(page, ticked, "new")
            page.locator("#radar thead th.tick input").check()
            all_ticked = page.text_content("#radar-bulk strong")
            return bar_hidden, drawer_shut, count, passed, back, all_ticked

        with mock.patch.object(moving, "worth_moving", return_value=None):  # Close matches alone would leave a far one out.
            bar_hidden, drawer_shut, count, passed, back, all_ticked = self.browse(look)
        shown = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'new'").fetchone()[0]
        self.assertTrue(bar_hidden)
        self.assertTrue(drawer_shut, "a tick doesn't open the job")
        self.assertEqual(count, "2 postings ticked")
        self.assertEqual(passed, ["passed", "passed"])
        self.assertEqual(back, ["new", "new"])
        self.assertEqual(all_ticked, f"{shown} postings ticked")

    def test_pass_on_every_posting_from_an_employer(self):
        job = self.job_at("new")
        company = store.get_job(self.conn, job)["company"]
        twin = server.add_manual_job(self.conn, CFG, company, "Another Role Entirely")
        spelled = server.add_manual_job(self.conn, CFG, f"{company}, Inc.", "A Third Role")
        self.conn.commit()

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer .job-actions summary:text-is('More')")
            asked.append(page.text_content("#drawer .more-menu button:has-text('Pass on all')"))
            page.click("#drawer .more-menu button:has-text('Pass on all')")
            page.wait_for_selector("#toast:not([hidden]) button:text-is('Undo')")
            return page.text_content("#toast")

        asked: list[str] = []
        said = self.browse(look)
        self.assertIn(f"from {company}", said)
        self.assertEqual({store.get_job(self.conn, j)["status"] for j in (job, twin, spelled)}, {"passed"})
        # The button counts what it then passes on.
        count = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'passed' AND company IN (?, ?)",
                                  (company, f"{company}, Inc.")).fetchone()[0]
        self.assertEqual((asked, f"Passed on {count} postings" in said), ([f"Pass on all {count} from {company}"], True))


class AfterTheReply(Browsing):
    def test_a_round_and_a_person_go_on_the_job_and_the_round_is_the_next_step(self):
        job, next_year = self.job_at("interviewing"), date.today().year + 1
        self.conn.execute("UPDATE jobs SET next_action = 'Follow up' WHERE id = ?", (job,))
        self.conn.commit()

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer [role=tab]:text-is('Overview')")
            page.click("#drawer .add-round summary")
            page.fill("#drawer .add-round input[type=date]", f"{next_year}-01-05")
            page.fill("#drawer .add-round input[type=time]", "14:30")
            page.select_option("#drawer .add-round select", "onsite")
            page.fill("#drawer .add-round input[placeholder^='With whom']", "the firmware team")
            page.click("#drawer .add-round button:text-is('Add round')")
            # The demo's job already has a round it held (#528), so these find the one added here by who it's with.
            added = "#drawer .round:has-text('the firmware team')"
            page.wait_for_selector(added)
            page.click(f"{added} button:text-is('How it went')")
            page.fill(f"{added} textarea", "Asked about bootloaders.")
            page.click(f"{added} button:text-is('Save notes')")
            page.wait_for_selector(f"{added} .round-notes")
            page.click("#drawer .add-person summary")
            page.fill("#drawer .add-person input[placeholder=Name]", "Ana Ruiz")
            page.select_option("#drawer .add-person select", "outside_recruiter")
            page.fill("#drawer .add-person input[type=email]", "ana@talent.example")
            page.click("#drawer .add-person button:text-is('Add person')")
            page.wait_for_selector("#drawer .people li")
            href = page.get_attribute(f"{added} a:text-is('Calendar')", "href")
            ics = page.evaluate("(href) => fetch(href).then((r) => r.text())", href)
            return page.input_value("#drawer input[aria-label='Next step']"), ics

        step, ics = self.browse(look)
        self.assertEqual(step, "Onsite with the firmware team, 2:30 PM")
        self.assertIn(f"DTSTART:{next_year}0105T143000", ics)
        from pyrite import interviews
        added = [r for r in interviews.rounds(self.conn, job) if r["with_whom"] == "the firmware team"]
        self.assertEqual([r["notes"] for r in added], ["Asked about bootloaders."])
        self.assertEqual(interviews.addresses(self.conn)[store.get_job(self.conn, job)["company"].lower()], {"ana@talent.example"})

    def test_settings_pause_the_daily_runs_and_start_them_again(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#settings/run")
            page.wait_for_selector("#pause-panel")
            page.fill("#pause-panel input[type=date]", "2099-01-01")
            page.click("#pause-panel button:text-is('Pause')")
            page.wait_for_selector("#pause-panel button:text-is('Start them again')")
            said = page.text_content("#pause-panel")
            page.click("#pause-panel button:text-is('Start them again')")
            page.wait_for_selector("#pause-panel button:text-is('Start them again')", state="detached")
            return said

        said = self.browse(look)
        self.assertIn("Paused", said)
        from pyrite import interviews
        self.assertIsNone(interviews.paused(self.conn))


class QAFindings(Browsing):
    def test_a_tick_keeps_focus_and_escape_closes_more_before_the_panel(self):
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(f"{base}/#radar")
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.locator("#radar tbody td.tick input").first.focus()
            page.keyboard.press("Space")
            kept = page.evaluate("document.activeElement.closest('td.tick') !== null")
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer .job-actions summary:text-is('More')")
            page.keyboard.press("Escape")
            menu_shut = page.evaluate("!document.querySelector('#drawer details.more').open")
            panel_open = page.evaluate("!document.getElementById('drawer').hidden")
            return kept, menu_shut, panel_open

        self.assertEqual(self.browse(look), (True, True, True))


class PausedRuns(Browsing):
    def test_the_status_line_says_the_daily_runs_are_paused_and_till_when(self):
        later = (date.today() + timedelta(days=10)).isoformat()

        def look(browser, base):
            said = []
            for until in (later, interviews.FOREVER, None):
                if until:
                    store.set_meta(self.conn, interviews.PAUSE_KEY, until)
                else:
                    interviews.resume(self.conn)
                self.conn.commit()
                page = browser.new_page()
                page.goto(f"{base}/#todo")
                page.wait_for_selector("#orders")
                page.wait_for_function("document.getElementById('status-text').textContent.startsWith('Boards checked')")
                said.append(page.text_content("#status-text"))
                page.close()
            return said

        till, open_ended, running = self.browse(look)
        self.assertRegex(till, r"Daily runs paused until \w+, \w+ \d+(, \d{4})?$")
        self.assertTrue(open_ended.endswith("Daily runs paused"), open_ended)
        self.assertNotIn("paused", running)


class IntegrationFindings(Browsing):
    def test_escape_in_a_text_box_leaves_the_panel_open(self):
        job = self.job_at("applied")

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(f"{base}/#job-{job}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.locator("#drawer textarea").first.focus()
            page.keyboard.press("Escape")
            return page.evaluate("!document.getElementById('drawer').hidden")

        self.assertTrue(self.browse(look))

    def test_pass_on_an_employer_is_offered_only_when_it_has_more_than_this_one(self):
        self.conn.execute("UPDATE jobs SET company = 'Solo Works' WHERE id = ?", (self.job_at("new"),))
        self.conn.commit()
        solo = self.conn.execute("SELECT id FROM jobs WHERE company = 'Solo Works'").fetchone()[0]

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.goto(f"{base}/#job-{solo}")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer .job-actions summary:text-is('More')")
            return page.locator("#drawer .more-menu button", has_text="Pass on").count()

        self.assertEqual(self.browse(look), 0)
