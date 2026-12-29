"""The page holds still under you: one press acts on one thing, what a press did shows as soon as the server has it, and
what the page does by itself (its refresh each minute, a run's end) takes nothing away that you opened, selected or were
about to press (the UX engineer's cycle 2). In Chromium, on the suite's workspace. Skips without Playwright.

Nothing here waits on the clock: a slow server is one whose answer the test holds, and the page's own timers are Playwright's."""
import json
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import date, timedelta

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.
from support import CFG

import test_announce
from pyrite import backup, gaps, pagestate, recheck, server, store

assert support

STATUS = "SELECT status FROM jobs WHERE id = ?"
# The middle of what `selector` finds, where a mouse would press it, scrolled into view.
MIDDLE = "(el) => { el.scrollIntoView({ block: 'center' }); const box = el.getBoundingClientRect(); return [box.x + box.width / 2, box.y + box.height / 2]; }"


class Steady(test_announce.InTheBrowser):
    def jobs(self, status="new", count=4, **kw):
        names = ("Halcyon", "Kestrel", "Quill", "Pemberton", "Fenwick", "Alder")[:count]
        ids = [self.add(source_id=f"{status}-{name}", company=name, title="Controls Engineer", status=status, score=90 - at, fit="strong",
                        first_seen=store.now(), location="Madison, WI", location_kind="local", description="A posting.", **kw)
               for at, name in enumerate(names)]
        self.conn.commit()
        return ids

    def clear(self):
        for table in ("events", "jobs"):
            self.conn.execute(f"DELETE FROM {table}")

    def answered_since(self, job):
        """A gap this draft lists was answered after it was written, which marks it Rework."""
        self.conn.execute("UPDATE jobs SET app_folder = 'applications/none' WHERE id = ?", (job,))
        store.log_event(self.conn, job, gaps.ANSWERED, f"{gaps._flagged_for('Team size')}, which this draft's notes list as a gap: seven people. "
                        "It was written without that, so it may be worth reworking.")
        self.conn.commit()

    def status(self, job):
        with closing(store.connect(store.DB_PATH)) as conn:
            return conn.execute(STATUS, (job,)).fetchone()[0]

    def statuses(self, ids):
        return [self.status(job) for job in ids]

    @staticmethod
    def up(page):
        """The page drawn from the server's own state, not the copy it keeps, with no newer one on its way: drawn between a
        press and its release, that takes the button away, and the press with it."""
        page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked")

    @staticmethod
    def again(page):
        """The page's own look at the server, as it does each minute."""
        page.evaluate("look()")

    @staticmethod
    def second_click(page, selector, gone):
        """A double-click on `selector`, whose second press comes once the first has taken `gone` off the page."""
        x, y = page.locator(selector).first.evaluate(MIDDLE)
        page.mouse.click(x, y)
        page.wait_for_selector(gone, state="detached")
        page.mouse.down(click_count=2)
        page.mouse.up(click_count=2)

    @staticmethod
    def held(page):
        """Holds each answer to /api/state asked for from here on, until the function returned is called."""
        waiting, open_ = [], []

        def hold(route):
            if open_:
                route.continue_()
            else:
                waiting.append(route)
        page.route("**/api/state", hold)

        def go():
            open_.append(True)
            for route in waiting:
                route.continue_()
        return go


class OnePressOneJob(Steady):
    """A double-click, or Enter held down, acts on what it was pressed on and never on what took its place."""

    def test_a_double_click_in_prospects_acts_on_one(self):
        for label, moved in (("Pass", "passed"), ("Tailor", "shortlisted")):
            with self.subTest(label):
                self.clear()
                ids = self.jobs()

                def look(page, label=label, ids=ids):
                    self.up(page)
                    self.second_click(page, f"#radar tr[data-id='{ids[0]}'] button:text-is('{label}')", f"#radar tr[data-id='{ids[0]}']")
                    page.wait_for_selector("#toast button:text-is('Undo')")
                    # A press of its own after it does act.
                    page.click(f"#radar tr[data-id='{ids[2]}'] button:text-is('{label}')")
                    page.wait_for_selector(f"#radar tr[data-id='{ids[2]}']", state="detached")
                    return page.locator("#drawer:visible").count()
                self.assertEqual(self.browse(look, "#radar"), 0)
                self.assertEqual(self.statuses(ids), [moved, "new", moved, "new"])

    def test_nor_does_it_pass_the_next_posting_in_the_panel(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.click(f"#radar tr[data-id='{ids[0]}'] .linkish")
            page.wait_for_selector("#drawer h2")
            x, y = page.locator("#drawer .job-actions button:text-is('Pass')").evaluate(MIDDLE)
            page.mouse.click(x, y)
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[1]}')")
            page.mouse.down(click_count=2)
            page.mouse.up(click_count=2)
            # Next, pressed quickly, still steps through the list, though each press draws it again.
            x, y = page.locator("#drawer .nav button:has-text('Next')").evaluate(MIDDLE)
            page.mouse.click(x, y)
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[2]}')")
            page.mouse.down(click_count=2)
            page.mouse.up(click_count=2)
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[3]}')")
        self.browse(look, "#radar")
        self.assertEqual(self.statuses(ids), ["passed", "new", "new", "new"])

    def test_a_pass_whose_panel_cant_be_read_isnt_said_with_the_old_stage(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.evaluate("(id) => openJob(id)", ids[0])
            page.wait_for_selector("#drawer h2")
            page.route(f"**/api/job/{ids[0]}", lambda route: route.abort() if route.request.method == "GET" else route.continue_())
            page.evaluate("(id) => act(id, { action: 'status', status: 'passed' }, [], () => { window.movedShown = true; })", ids[0])
            page.wait_for_function("(id) => state.jobs.find((job) => job.id === id).status === 'passed'", arg=ids[0])
            return page.evaluate("Boolean(window.movedShown)")
        self.assertFalse(self.browse(look, "#radar"))

    def test_nor_in_the_lists_of_the_stages_and_to_do(self):
        old = (date.today() - timedelta(days=9)).isoformat() + "T12:00:00+00:00"
        due = {"applied_at": old, "next_action": "Follow up", "next_action_date": date.today().isoformat()}
        for where, address, status, more, button in (
                ("Being tailored", "#pipeline/tailoring", "shortlisted", {}, "Pass"), ("Ready", "#pipeline/ready", "ready", {"ready_at": store.now()}, "Pass"),
                ("Waiting", "#pipeline/waiting", "applied", due, "I followed up"), ("Replied", "#pipeline/replied", "responded", {"applied_at": old}, "Offer")):
            with self.subTest(where):
                self.clear()
                ids = self.jobs(status, **more)

                def look(page, button=button):
                    self.up(page)
                    first = page.locator(f"#stage-page button:text-is('{button}')").first
                    first.click()  # Once it has stopped moving.
                    page.wait_for_selector("#toast:not([hidden])")
                    page.wait_for_function("() => stateDrawn === stateAsked")
                    # Wherever the next one is drawn, the second click is on it.
                    page.mouse.move(*first.evaluate(MIDDLE))
                    page.mouse.down(click_count=2)
                    page.mouse.up(click_count=2)
                    page.evaluate("refresh()")
                self.browse(look, address)
                with closing(store.connect(store.DB_PATH)) as conn:
                    acted = [conn.execute("SELECT COUNT(*) FROM events WHERE job_id = ?", (job,)).fetchone()[0] for job in ids]
                self.assertEqual(sum(map(bool, acted)), 1, acted)

    def test_enter_held_down_acts_once(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.focus(f"#radar tr[data-id='{ids[0]}'] button:text-is('Pass')")
            page.keyboard.down("Enter")
            page.wait_for_selector(f"#radar tr[data-id='{ids[0]}']", state="detached")
            # The page may put focus on the next row's Pass by itself: the test does, so it's sure to be there.
            page.focus(f"#radar tr[data-id='{ids[1]}'] button:text-is('Pass')")
            page.keyboard.down("Enter")  # Playwright marks a key pressed while down as a repeat.
            page.keyboard.up("Enter")
            page.evaluate("refresh()")
        self.browse(look, "#radar")
        self.assertEqual(self.statuses(ids), ["passed", "new", "new", "new"])


class MovedInAnotherWindow(Steady):
    """A button pressed on a page from before another window moved the job on takes nothing back: it's refused, with where the
    job is now, and the page shows it there."""
    BEHIND = "is at Offer now, and this page was older. Nothing was changed."
    MOVES = {"applied": ("applied", "interviewing", "offer"), "new": ("passed",)}

    def moved(self, look, address, status="applied", **kw):
        """`look` on a page whose first job goes on to what MOVES says once it's drawn."""
        self.clear()
        ids = self.jobs(status, count=2, **({"applied_at": "2026-12-01T12:00:00+00:00", "applied_day": "2026-12-01"} if status == "applied" else {}))

        def elsewhere(page):
            self.up(page)
            page.wait_for_selector(".stage-open, #radar tr[data-id]")

            def move():
                for to in self.MOVES[status]:
                    store.set_status(self.conn, ids[0], to)
                self.conn.commit()
            return look(page, ids[0], move)
        return ids[0], self.browse(elsewhere, address, **kw)

    @staticmethod
    def press(page, where, label):
        """The first button so named there, with the menu it's in open."""
        button = page.locator(f"{where} button:text-is('{label}')").first
        button.evaluate("(el) => { for (let fold = el.closest('details'); fold; fold = fold.parentElement.closest('details')) fold.open = true; }")
        button.click()

    def test_on_a_stages_page_its_refused_and_then_shown_as_it_is(self):
        def look(page, job, move):
            page.click(f"[aria-controls='waiting-status-{job}']")
            move()
            self.press(page, f"#waiting-status-{job}", "Interview")
            page.wait_for_selector("#toast:not([hidden])")
            said = page.locator("#toast").inner_text()
            page.wait_for_function("(id) => state.jobs.find((job) => job.id === id).status === 'offer'", arg=job)
            page.wait_for_selector(f"#stage-page .stage-open[data-job='{job}']", state="detached")
            return said
        job, said = self.moved(look, "#pipeline/waiting")
        self.assertEqual(said.strip(), f"Halcyon {self.BEHIND}")
        self.assertEqual(self.status(job), "offer")

    def test_undo_i_applied_leaves_what_another_window_logged_since(self):
        self.clear()
        job = self.jobs("shortlisted", count=2)[0]
        server.apply_action(self.conn, job, {"action": "applied_without_draft"}, CFG)
        self.conn.commit()

        def look(page):
            self.up(page)
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector("#drawer .job-actions summary")
            server.apply_action(self.conn, job, {"action": "heard_back", "kind": "interview"}, CFG)
            self.conn.commit()
            self.press(page, "#drawer", "Undo I applied")
            page.wait_for_function("() => document.querySelector('#refresh-error').innerText.includes('changed since')")
        self.browse(look, "#pipeline/waiting")
        self.assertEqual(self.status(job), "interviewing")

    def test_undo_in_a_message_leaves_another_windows_move(self):
        self.clear()
        job = self.jobs("applied", count=2, applied_at="2026-12-01T12:00:00+00:00", applied_day="2026-12-01")[0]

        def look(page):
            self.up(page)
            page.click(f"[aria-controls='waiting-status-{job}']")
            self.press(page, f"#waiting-status-{job}", "Got a reply")
            page.wait_for_selector("#toast button:text-is('Undo')")
            server.apply_action(self.conn, job, {"action": "heard_back", "kind": "offer"}, CFG)
            self.conn.commit()
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("() => document.querySelector('#toast').innerText.includes('changed since')")
        self.browse(look, "#pipeline/waiting")
        self.assertEqual(self.status(job), "offer")

    def test_a_press_that_moved_nothing_offers_no_undo(self):
        """It was pressed in another window first, so what Undo would take back is that window's."""
        for where, label, body in (("panel", "Rejected", {"action": "heard_back", "kind": "rejected"}), ("card", "Got a reply", {"action": "heard_back", "kind": "reply"}),
                                   ("card", "Rejected", {"action": "heard_back", "kind": "rejected"}), ("panel", "Pass", {"action": "status", "status": "passed"}),
                                   ("panel", "Posting is gone", {"action": "posting_gone"})):
            for first in (True, False):
                with self.subTest(label, where=where, first=first):
                    self.conn.execute("DELETE FROM listings")  # Posting is gone gives a job one.
                    self.clear()
                    sent = body["action"] == "heard_back"
                    job = self.jobs("applied" if sent else "shortlisted", count=2, **({"applied_at": "2026-12-01T12:00:00+00:00", "applied_day": "2026-12-01"} if sent else {}))[0]

                    def look(page, job=job, where=where, label=label, body=body, first=first):
                        self.up(page)
                        if where == "panel":
                            page.evaluate("(id) => openJob(id)", job)
                            page.wait_for_selector("#drawer .job-actions summary")
                        else:
                            page.click(f"[aria-controls='waiting-status-{job}']")
                        if not first:
                            server.apply_action(self.conn, job, body, CFG)
                            self.conn.commit()
                        self.press(page, "#drawer" if where == "panel" else f"#waiting-status-{job}", label)
                        page.wait_for_selector("#toast:not([hidden])")
                        said = page.locator("#toast").inner_text()
                        return "Halcyon" in said, page.locator("#toast button").count()
                    self.assertEqual(self.browse(look, "#pipeline/waiting" if sent else "#radar"), (True, int(first)))

    def test_in_its_panel_too(self):
        def look(page, job, move):
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector("#drawer .job-actions summary")
            move()
            self.press(page, "#drawer .job-actions", "Interview")
            page.wait_for_selector("#refresh-error .callout")
            page.wait_for_selector("#drawer .job-actions button:text-is('Accept')")
            said = page.locator("#refresh-error").inner_text()
            # Meant after all, it's the panel's own way back, from a page that shows where it is.
            self.press(page, "#drawer .job-actions", "Back a stage")
            page.wait_for_selector("#toast button:text-is('Undo')")
            return said
        job, said = self.moved(look, "#pipeline/waiting")
        self.assertIn(f"Halcyon {self.BEHIND}", said)
        self.assertEqual(self.status(job), "interviewing")

    def test_a_press_refused_for_a_reason_of_its_own_shows_where_the_job_is_too(self):
        """An offer taken in another window: a reply logged there says why it can't be, on a page that shows it taken."""
        def look(page, job, move):
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector("#drawer .job-actions summary")
            move()
            self.press(page, "#drawer .job-actions", "Got a reply")
            page.wait_for_selector("#refresh-error .callout")
            page.wait_for_selector("#drawer .job-actions button:text-is('Reopen')")
            return page.locator("#refresh-error").inner_text()
        with mock.patch.dict(self.MOVES, {"applied": ("offer", "accepted")}):
            job, said = self.moved(look, "#pipeline/waiting")
        self.assertIn("You took this offer", said)
        self.assertEqual(self.status(job), "accepted")

    def test_ghosted_leaves_a_rejection_alone(self):
        def look(page, job, move):
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector("#drawer .job-actions summary")
            move()
            self.press(page, "#drawer .job-actions", "Ghosted")
            page.wait_for_selector("#refresh-error .callout")
            page.wait_for_selector("#drawer .job-actions button:text-is('Reopen')")
            # The menu it was in is shut, or it would hang over the reason.
            self.assertEqual(page.locator("#drawer .job-actions details[open]").count(), 0)
            return page.locator("#refresh-error").inner_text()
        with mock.patch.dict(self.MOVES, {"applied": ("applied", "rejected")}):
            job, said = self.moved(look, "#pipeline/waiting")
        self.assertIn("Halcyon is rejected now, and this page was older. Nothing was changed.", said)
        self.assertEqual(self.status(job), "rejected")

    def test_tailor_in_prospects_leaves_a_pass_alone(self):
        def look(page, job, move):
            move()
            page.click(f"#radar tr[data-id='{job}'] button:text-is('Tailor')")
            page.wait_for_selector(f"#radar tr[data-id='{job}']", state="detached")
            return page.locator("#toast").inner_text()
        job, said = self.moved(look, "#radar", "new")
        self.assertIn("Halcyon is passed now, and this page was older. Nothing was changed.", said)
        self.assertEqual(self.status(job), "passed")

    def test_i_applied_without_a_draft_leaves_a_pass_alone(self):
        def look(page, job, move):
            page.evaluate("(id) => openJob(id)", job)
            page.wait_for_selector("#drawer .job-actions summary")
            move()
            self.press(page, "#drawer .job-actions", "I applied without a draft")
            page.click("#drawer .applied-form button:text-is('Record it')")
            page.wait_for_selector("#refresh-error .callout")
            page.wait_for_selector("#drawer .job-actions button:text-is('Undo pass')")
            return page.locator("#refresh-error").inner_text()
        job, said = self.moved(look, "#radar", "new")
        self.assertIn("Halcyon is passed now, and this page was older. Nothing was changed.", said)
        self.assertEqual(self.status(job), "passed")

    def test_a_press_that_moves_it_on_goes_through(self):
        def look(page, job, move):
            page.click(f"[aria-controls='waiting-status-{job}']")
            move()
            self.press(page, f"#waiting-status-{job}", "Rejected")
            page.wait_for_selector("#toast button:text-is('Undo')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("(id) => state.jobs.find((job) => job.id === id).status === 'offer'", arg=job)
        job, _ = self.moved(look, "#pipeline/waiting")
        self.assertEqual(self.status(job), "offer")


class AMessageWithUndoStays(Steady):
    def test_a_check_that_ends_by_itself_waits_its_turn(self):
        ids = self.jobs()

        def look(page):
            page.clock.install()
            page.reload()
            self.up(page)
            ended = """() => runEnded("recheck", { state: "done", detail: "Your 3 ready drafts still pass." }, "")"""
            page.click(f"#radar tr[data-id='{ids[0]}'] button:text-is('Pass')")
            page.wait_for_selector("#toast button:text-is('Undo')")
            page.evaluate(ended)
            stays = page.inner_text("#toast"), page.locator("#toast button:visible").count()
            page.clock.run_for(9000)
            still = page.locator("#toast button:visible").count()
            page.clock.run_for(1500)
            after = page.inner_text("#toast")
            page.clock.run_for(10500)
            gone = page.locator("#toast:visible").count()
            # With nothing to undo on show, it's said at once, and Undo pressed leaves it its turn.
            page.evaluate(ended)
            at_once = page.inner_text("#toast")
            page.click(f"#radar tr[data-id='{ids[1]}'] button:text-is('Pass')")
            page.wait_for_selector("#toast button:text-is('Undo')")
            page.evaluate(ended)
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#toast:has-text('still pass')")
            return stays, still, after, gone, at_once
        (words, undo), still, after, gone, at_once = self.browse(look, "#radar")
        self.assertIn("Passed on Halcyon", words)
        self.assertEqual((undo, still, gone), (1, 1, 0))
        self.assertEqual((after, at_once), ("Your 3 ready drafts still pass.",) * 2)
        self.assertEqual(self.statuses(ids), ["passed", "new", "new", "new"])


    @mock.patch.object(store, "IS_EXAMPLE", False)
    def test_so_does_what_claude_answered_on_a_section_you_left(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.set_default_timeout(5000)
            said = []
            for at, (press, heard) in enumerate((
                    ("() => { gapChat.draw = () => false; gapChatTurn(''); }", "Your agent answered, on Profile › Gaps to answer."),
                    ("() => [...document.querySelectorAll('.my-role[open] button')].find((b) => b.textContent === 'Suggest picks').click()",
                     "My roles has Claude's picks for Staff Firmware Engineer."))):
                waiting = []
                page.route("**/api/gaps/chat", lambda route, *, waiting=waiting: waiting.append(route))
                page.route("**/api/profile/suggest-picks", lambda route, *, waiting=waiting: waiting.append(route))
                if at:
                    page.evaluate("location.hash = '#profile/my_roles'")
                    page.click("button:has-text('+ Add a role')")
                    page.fill(".my-role[open] [aria-label='Role name']", "Staff Firmware Engineer")
                with page.expect_request(lambda request: "gaps/chat" in request.url or "suggest-picks" in request.url):
                    page.evaluate(press)
                page.evaluate("location.hash = '#radar'")
                page.click(f"#radar tr[data-id='{ids[at]}'] button:text-is('Pass')")
                page.wait_for_selector("#toast button:text-is('Undo')")
                with page.expect_response(lambda response: "gaps/chat" in response.url or "suggest-picks" in response.url):
                    waiting[0].fulfill(json={"message": "How many?", "proposals": [], "taken_back": [], "left_out": 0, "lead": [], "also": []})
                page.wait_for_function("(heard) => toastsWaiting.some(([text]) => text === heard) || document.getElementById('toast').textContent === heard", arg=heard)
                said.append(page.locator("#toast button:visible").count())
                page.evaluate("toastDone()")
                said.append(page.inner_text("#toast"))
                page.evaluate("toastDone()")
            return said
        self.assertEqual(self.browse(look, "#radar"), [1, "Your agent answered, on Profile › Gaps to answer.", 1,
                                                       "My roles has Claude's picks for Staff Firmware Engineer."])


class WhatYouOpenedStays(Steady):
    """Over the page's refresh, a fold you opened stays open, with focus where it was and the page where it was."""
    AT = "() => [document.querySelector(FOLD).open, document.activeElement.textContent, window.scrollY]"

    def through(self, page, fold):
        at = self.AT.replace("FOLD", json.dumps(fold))
        page.focus(f"{fold} > summary")
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{fold}[open]")
        before = page.evaluate(at)
        self.again(page)
        page.evaluate("() => new Promise((done) => { setTimeout(done); })")
        self.assertEqual(page.evaluate(at), before)
        self.assertTrue(before[0])
        # And shut, it stays shut.
        page.keyboard.press("Enter")
        page.wait_for_selector(f"{fold}:not([open])")
        self.again(page)
        self.assertFalse(page.evaluate(at)[0])

    def test_the_field_report_that_is_out_of_date(self):
        job, *_ = self.jobs("ready", ready_at=store.now())
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES (?, ?)", (store.now(), "Send first: Halcyon, Controls Engineer. " * 12))
        store.set_status(self.conn, job, "applied")
        self.conn.commit()
        state = server.build_state(self.conn, CFG)
        state["briefing"]["since"] = {"applied": 1}
        with mock.patch.object(server, "build_state", return_value=state):
            self.browse(lambda page: (self.up(page), self.through(page, "#briefing details")), "#todo")

    def test_the_text_of_mail_on_to_do(self):
        self.jobs("ready", count=2, ready_at=store.now())
        state = server.build_state(self.conn, CFG)
        order = {"rank": 0, "kind": "Possible scam", "job_id": None, "alert_id": 7, "text": "careers@example.net: Your offer", "detail": "Asks for money.",
                 "mail_text": "Send a deposit for your laptop.\n" * 6, "badge": "now"}
        state["orders"].insert(0, order)
        state["inbox"] = pagestate._inbox(state["orders"])
        with mock.patch.object(server, "build_state", return_value=state):
            self.browse(lambda page: (self.up(page), self.through(page, "#orders .mail-fold")), "#todo")

    def test_add_another_sign_on_companies(self):
        self.jobs("applied", count=2, applied_at=store.now())

        def look(page):
            self.up(page)
            self.through(page, "#company-page .add-sign")
            # Adding one shuts it, as it did.
            page.click("#company-page .add-sign > summary")
            page.click("#company-page .add-sign button:text-is('Add')")
            page.wait_for_selector("#company-page .company-signs")
            page.wait_for_selector("#company-page .add-sign:not([open])")
            page.click("#company-page .add-sign > summary")
            page.click("#company-page .add-sign button:text-is('Cancel')")
            self.again(page)
            return page.locator("#company-page .add-sign[open]").count()
        self.assertEqual(self.browse(look, "#companies"), 0)


class AsSoonAsItsSaved(Steady):
    """#panel: what a press in the panel did shows once the server has said yes, before the whole list has come again."""

    def test_pass_opens_the_next_posting_and_undo_at_once_brings_it_back(self):
        for press, moved, there in (("Pass", "passed", "new"), ("Tailor a resume next", "shortlisted", "new")):
            with self.subTest(press):
                self.clear()
                ids = self.jobs()

                def look(page, press=press, ids=ids):
                    self.up(page)
                    page.click(f"#radar tr[data-id='{ids[0]}'] .linkish")
                    page.wait_for_selector("#drawer h2")
                    go = self.held(page)
                    page.click(f"#drawer .job-actions button:text-is('{press}')")
                    page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[1]}')")
                    enabled = page.locator("#drawer .job-actions button:text-is('Pass')").is_enabled()
                    rail = page.locator("[data-tab=radar] .rail-count").first.text_content()
                    saved = self.status(ids[0])
                    page.click("#toast button:text-is('Undo')")
                    page.wait_for_function("(id) => fetch(`/api/job/${id}`).then((r) => r.json()).then((job) => job.status === 'new')", arg=ids[0])
                    go()
                    page.wait_for_function("() => document.getElementById('said').textContent.includes('Undone')")
                    page.wait_for_selector(f"#radar tr[data-id='{ids[0]}']")
                    return enabled, rail, saved
                self.assertEqual(self.browse(look, "#radar"), (True, "3", moved))
                self.assertEqual(self.statuses(ids), [there, "new", "new", "new"])

    def test_a_list_asked_for_before_the_second_of_two_passes_puts_nothing_back(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.click(f"#radar tr[data-id='{ids[0]}'] .linkish")
            page.wait_for_selector("#drawer h2")
            lists, panels = [], []
            page.route("**/api/state", lambda route: lists.append(route))
            page.click("#drawer .job-actions button:text-is('Pass')")
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[1]}')")
            page.wait_for_function("() => stateAsked > stateDrawn")
            before = [route.fetch() for route in lists]  # What the server says now, with only the first passed.
            page.route(f"**/api/job/{ids[2]}", lambda route: panels.append(route))
            page.click("#drawer .job-actions button:text-is('Pass')")
            page.wait_for_selector(f"#radar tr[data-id='{ids[1]}']", state="detached")
            for route, response in zip(lists, before, strict=True):
                with page.expect_response("**/api/state"):
                    route.fulfill(response=response)
            page.evaluate("fetch('/api/alive')")
            back = page.locator(f"#radar tr[data-id='{ids[1]}']").count()
            page.unroute("**/api/state")
            panels[0].continue_()
            page.wait_for_selector(f"#drawer .job-number:text-is('Job {ids[2]}')")
            page.wait_for_function("() => stateDrawn === stateAsked")
            return back, page.locator("#radar tbody tr").count()
        self.assertEqual(self.browse(look, "#radar"), (0, 2))

    def test_a_panel_from_before_another_tab_sent_the_job_shows_that_it_was(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.click(f"#radar tr[data-id='{ids[0]}'] .linkish")
            page.wait_for_selector("#drawer h2")
            store.set_status(self.conn, ids[0], "applied")
            self.conn.commit()
            page.click("#drawer .job-actions button:text-is('Pass')")
            page.wait_for_selector("#toast:has-text(\"so it can't be passed\")")
            page.wait_for_selector("#drawer .job-actions button:text-is('Pass')", state="detached")
            return page.inner_text("#drawer .job-number"), page.locator("#drawer .job-actions button:enabled").count() > 0
        self.assertEqual(self.browse(look, "#radar"), (f"Job {ids[0]}", True))

    def test_nothing_shows_as_saved_until_the_server_says_so(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.click(f"#radar tr[data-id='{ids[0]}'] .linkish")
            page.wait_for_selector("#drawer h2")
            asked = []
            page.route("**/action", lambda route: asked.append(route))
            page.click("#drawer .job-actions button:text-is('Pass')")
            page.wait_for_function("() => document.querySelector('#drawer .job-actions button').disabled")
            page.evaluate("fetch('/api/alive')")  # By its answer, the pass has been asked for too.
            before = page.inner_text("#drawer .job-number"), page.locator("#toast:visible").count(), page.locator(f"#radar tr[data-id='{ids[0]}']").count()
            asked[0].fulfill(status=409, content_type="application/json", body='{"error": "No."}')
            page.wait_for_selector("#toast:has-text('No.')")
            return before, page.inner_text("#drawer .job-number"), page.locator("#drawer .job-actions button:text-is('Pass')").is_enabled()
        shown = f"Job {ids[0]}"
        self.assertEqual(self.browse(look, "#radar"), ((shown, 0, 1), shown, True))

    def test_interview_asks_its_day(self):
        job, *_ = self.jobs("applied", count=2, applied_at=store.now())

        def look(page, panel):
            self.up(page)
            go = self.held(page)
            if panel:
                page.click("#drawer details.more > summary")
                page.click("#drawer .job-actions button:text-is('Interview')")
            else:
                page.locator("#stage-page button:text-is('Interview')").first.evaluate("(el) => el.click()")
            page.wait_for_selector("#drawer .add-round[open] input[type=date]")
            page.wait_for_selector("#toast button:text-is('Undo')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("(id) => fetch(`/api/job/${id}`).then((r) => r.json()).then((job) => job.status === 'applied')", arg=job)
            go()
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Undone')")
            return page.locator("#drawer .add-round[open]").count()
        self.assertEqual(self.browse(lambda page: look(page, True), f"#job-{job}"), 0)
        self.assertEqual(self.browse(lambda page: look(page, False), "#pipeline/waiting"), 0)

    def test_i_followed_up_leaves_the_list_and_got_it_takes_the_mark_off(self):
        old = (date.today() - timedelta(days=9)).isoformat() + "T12:00:00+00:00"
        self.jobs("applied", count=1, applied_at=old, next_action="Follow up", next_action_date=date.today().isoformat())
        [draft] = self.jobs("ready", count=1, ready_at=store.now())
        self.answered_since(draft)

        def look(page):
            self.up(page)
            go = self.held(page)
            page.click("#stage-page button:text-is('I followed up')")
            page.wait_for_selector("#stage-page button:text-is('I followed up')", state="detached")
            page.click("[data-tab=todo]")
            follow = page.locator("#orders :text-is('Follow up')").count()
            page.click("#orders button:text-is('Got it')")
            page.wait_for_selector("#orders button:text-is('Got it')", state="detached")
            shown = page.inner_text("#orders")
            go()
            page.evaluate("refresh()")
            return follow, shown, page.inner_text("#orders")
        follow, shown, after = self.browse(look, "#pipeline/waiting")
        self.assertEqual(follow, 0)
        self.assertNotIn("Written before you answered", shown)
        self.assertNotIn("Rework", shown)
        self.assertEqual(shown, after)  # What the page said by itself is what the server then says.


class WhatTheReportSays(Steady):
    """The line over a field report that's out of date tells what you did since from what Pyrite did."""

    def test_your_moves_and_pyrites_own_are_said_apart(self):
        self.jobs()
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES (?, 'Judged 4 postings.')", (store.now(),))
        self.conn.commit()

        def look(page):
            self.up(page)
            return [page.evaluate("""(since) => { state.briefing.since = since; state.briefing.changed = []; state.briefing.pick = null; renderBriefing();
                return document.querySelector("#briefing").textContent; }""", since) for since in
                ({"applied": 2, "passed": 1, "expired": 1}, {"expired": 1}, {"expired": 2, "judged": 1}, {"judged": 3}, {"applied": 1}, {})]
        both, one, more, judged, yours, none = self.browse(look, "#todo")
        self.assertIn("is out of date: since then you applied to 2 jobs and passed on 1, and Pyrite passed on 1 whose closing date has gone by.", both)
        self.assertIn("is out of date: since then Pyrite passed on 1 whose closing date has gone by.", one)
        self.assertIn("is out of date: since then Pyrite passed on 2 whose closing dates have gone by and 1 it judged a skip.", more)
        self.assertIn("is out of date: since then Pyrite passed on 3 it judged a skip.", judged)
        self.assertIn("is out of date: since then you applied to 1 job.", yours)
        self.assertNotIn("out of date", none)


class SelectedText(Steady):
    """The page's refresh leaves the view alone while text on it is selected, and draws it once the text is let go."""

    def test_it_stays_selected_and_what_came_meanwhile_shows_after(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.evaluate("""(id) => { const el = document.querySelector(`#radar tr[data-id='${id}'] .linkish`); getSelection().selectAllChildren(el); }""", ids[0])
            store.set_status(self.conn, ids[3], "passed")
            self.conn.commit()
            self.again(page)
            kept = page.evaluate("() => getSelection().toString()"), page.locator("#radar tbody tr").count()
            rail = page.locator("[data-tab=radar] .rail-count").first.text_content()
            page.evaluate("() => getSelection().removeAllRanges()")
            page.wait_for_function("() => document.querySelectorAll('#radar tbody tr').length === 3")
            # Something you press draws at once, text selected or not.
            page.evaluate("""(id) => { const el = document.querySelector(`#radar tr[data-id='${id}'] .linkish`); getSelection().selectAllChildren(el); }""", ids[1])
            page.locator(f"#radar tr[data-id='{ids[0]}'] button:text-is('Pass')").evaluate("(el) => el.click()")
            page.wait_for_selector(f"#radar tr[data-id='{ids[0]}']", state="detached")
            return kept, rail
        self.assertEqual(self.browse(look, "#radar"), (("Controls Engineer", 4), "3"))

    def test_letting_go_by_a_press_on_a_button_still_presses_it(self):
        ids = self.jobs()

        def look(page):
            self.up(page)
            page.evaluate("""(id) => { const el = document.querySelector(`#radar tr[data-id='${id}'] .linkish`); getSelection().selectAllChildren(el); }""", ids[0])
            store.set_status(self.conn, ids[3], "passed")
            self.conn.commit()
            self.again(page)
            x, y = page.locator(f"#radar tr[data-id='{ids[1]}'] button:text-is('Pass')").evaluate(MIDDLE)
            page.mouse.move(x, y)
            page.mouse.down()
            page.evaluate("() => { getSelection().removeAllRanges(); return new Promise((done) => { setTimeout(done, 50); }); }")
            page.mouse.up()
            page.wait_for_selector(f"#radar tr[data-id='{ids[1]}']", state="detached")
        self.browse(look, "#radar")
        self.assertEqual(self.statuses(ids), ["new", "passed", "new", "passed"])


class APressThatEndsUnseen(Steady):
    """A refresh waits for a press on the view, so one whose end the page never hears of mustn't count as held (#908)."""

    def test_only_the_main_button_holds_the_view_and_a_menu_or_another_window_lets_go(self):
        self.jobs()
        held = "() => viewInHand()"

        def look(page):
            self.up(page)
            page.hover("#radar-count")
            seen = {}
            for button in ("right", "middle"):
                page.mouse.down(button=button)
                seen[button] = page.evaluate(held)
                page.mouse.up(button=button)
                page.evaluate("() => new Promise((done) => { setTimeout(done); })")
            for name, at, event in (("menu", "document", "contextmenu"), ("window", "window", "blur")):
                page.mouse.down()
                before = page.evaluate(held)
                page.evaluate(f"{at}.dispatchEvent(new Event('{event}'))")
                seen[name] = before, page.evaluate(held)
                page.mouse.up()
                # What the page does with a press let go, it does in a timer, which mustn't come after the next press.
                page.evaluate("() => new Promise((done) => { setTimeout(done); })")
            return seen
        self.assertEqual(self.browse(look, "#radar"), {"right": "", "middle": "", "menu": ("view-radar", ""), "window": ("view-radar", "")})


class OnAPhone(Steady):
    def test_the_strip_of_stages_shows_the_one_you_are_on(self):
        self.jobs("offer", count=1, applied_at=store.now(), offer_at=store.now())
        shown = """() => { const strip = document.querySelector('.stage-switcher').getBoundingClientRect();
          const at = document.querySelector('.stage-switcher [aria-current]').getBoundingClientRect();
          return [at.left >= strip.left - 1 && at.right <= strip.right + 1, window.scrollY]; }"""

        def look(page):
            self.up(page)
            seen = {}
            for slug in ("offer", "waiting", "tailoring"):
                page.evaluate("(slug) => showTab(`pipeline/${slug}`)", slug)
                seen[slug] = page.evaluate(shown)
            # Scrolled by hand, it stays there over a refresh.
            page.evaluate("() => { document.querySelector('.stage-switcher').scrollLeft = 120; }")
            self.again(page)
            return seen, page.evaluate("() => document.querySelector('.stage-switcher').scrollLeft")
        seen, left = self.browse(look, "#pipeline", width=390, height=800)
        self.assertEqual(seen, {slug: [True, 0] for slug in ("offer", "waiting", "tailoring")})
        self.assertEqual(left, 120)

    def test_why_a_draft_is_marked_rework_leads_its_reason(self):
        first, second = self.jobs("ready", count=2, ready_at=store.now())
        self.answered_since(second)
        order = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["job_id"] == second)
        self.assertTrue(order["rework"])
        self.assertTrue(order["detail"].startswith("Written before you answered “Team size”. "), order["detail"])
        self.assertGreater(len(order["detail"]), len("Written before you answered “Team size”. "))


class WhatItSays(Steady):
    def test_undo_pass_on_one_your_filters_left_out_says_what_it_does(self):
        out, passed = self.jobs(count=2)
        for job in (out, passed):
            store.set_status(self.conn, job, "passed")
        self.conn.commit()

        def look(page):
            self.up(page)
            titles = []

            def marked(route):  # As the server marks one your filters left out (#815).
                route.fulfill(json={**route.fetch().json(), "left_out": True})
            page.route(f"**/api/job/{out}", marked)
            for job in (out, passed):
                page.evaluate("(id) => openJob(id)", job)
                titles.append(page.locator("#drawer button:text-is('Undo pass')").get_attribute("title") or "")
            return titles
        self.assertEqual(self.browse(look, "#archive"), ["Puts it back and keeps it there, whatever your filters say.", ""])

    def test_a_follow_up_names_the_job_where_an_employer_has_two(self):
        old = (date.today() - timedelta(days=9)).isoformat() + "T12:00:00+00:00"
        due = {"status": "applied", "applied_at": old, "next_action": "Follow up", "next_action_date": date.today().isoformat(), "company": "Pemberton Labs"}
        for title in ("Firmware Engineer", "Controls Engineer"):
            self.add(source_id=title, title=title, **due)
        self.conn.commit()

        def look(page):
            self.up(page)
            page.locator("#stage-page button:text-is('I followed up')").first.click()
            page.wait_for_selector("#toast:not([hidden])")
            return page.inner_text("#toast")
        self.assertRegex(self.browse(look, "#pipeline/waiting"),
                         r"^Logged your follow-up to Pemberton Labs \((Firmware|Controls) Engineer\)\. The next reminder counts from today\.$")

    def test_a_check_names_the_job_where_an_employer_has_two(self):
        two = [("Pemberton Labs", "Firmware Engineer"), ("pemberton labs", "Controls Engineer")]
        for rows, said in (
                (two, "Pemberton Labs (Firmware Engineer) and pemberton labs (Controls Engineer)"),
                ([*two, ("Quill", "Test Engineer")], "Pemberton Labs (Firmware Engineer), pemberton labs (Controls Engineer) and Quill"),
                ([("Quill", "Test Engineer")], "Quill"), ([("Quill", "A"), ("Kestrel", "A")], "Quill and Kestrel")):
            with self.subTest(said):
                self.assertEqual(recheck._names(recheck._named([{"company": company, "title": title} for company, title in rows])), said)


class ALostDatabase(Steady):
    def test_workspace_and_backup_says_what_the_server_does(self):
        real = backup.about
        for lost, words in (("Pyrite's database is missing. Put back a copy below.",) * 2, ("", "There's no data/pyrite.db yet. The first board check or dashboard start makes it.")):
            with self.subTest(words):
                def about(root, lost=lost):
                    with mock.patch.object(store, "lost", return_value=lost):
                        return {**(found := real(root)), "database": {**found["database"], "exists": False}}

                def look(page):
                    page.wait_for_selector("#profile-view section[aria-label='Copies'] > p")
                    return page.locator("#profile-view section[aria-label='Copies'] > p").first.inner_text()
                with mock.patch.object(backup, "about", side_effect=about):
                    self.assertEqual(self.browse(look, "#profile/workspace"), words)


if __name__ == "__main__":
    unittest.main()
