"""Dismiss is beside every possible reply the dashboard lists, above the email's text, and one press settles it, on every
job the page names beside it and no other."""
import unittest

import support  # First, before anything from pyrite.

import test_announce
from pyrite import store

LINE = "From Dana <dana@brightwater.example> | Subject: {} | Date: 2026-12-0{} 16:30 UTC"
TEXT = "A line of the email.\n" * 60
DISMISS = "button:text-is('Dismiss')"


class Dismiss(test_announce.InTheBrowser):
    def replied(self, status="applied", count=1, company="Brightwater Motion", title="Controls Engineer", **kw):
        job = self.add(source_id=f"{company}-{title}", company=company, title=title, status=status, applied_at=store.now(), **kw)
        for number in range(1, count + 1):
            line = LINE.format(f"Message {number} from {company}", number)
            store.log_event(self.conn, job, store.REPLY_DETECTED, line)
            self.conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, '', ?)", (line, store.now(), TEXT))
        self.conn.commit()
        return job

    def left(self, job):
        return len(store.open_replies(self.conn).get(job, []))

    def shared(self, *titles, company="Brightwater Motion", status="applied"):
        """One email on several jobs, which nothing in it tells apart."""
        jobs = [self.add(source_id=f"{company}-{n}", company=company, title=title, status=status, applied_at=store.now()) for n, title in enumerate(titles)]
        line = LINE.format("Your application", 5)
        for job in jobs:
            store.log_event(self.conn, job, store.REPLY_DETECTED, line)
        self.conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, '', ?)", (line, store.now(), TEXT))
        self.conn.commit()
        return jobs

    THREE = ("Controls Engineer", "Test Engineer", "Drive Engineer")

    def test_on_to_do_each_email_is_its_own_item(self):
        job = self.replied(count=2)

        def look(page):
            page.locator("#orders li li " + DISMISS).first.wait_for()
            before = page.inner_text("#orders")
            page.locator("#orders li li", has_text="Message 1").locator(DISMISS).click()
            page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('Message 1')")
            return before, page.inner_text("#orders"), page.locator("#drawer").is_visible()
        before, after, panel = self.browse(look, "#todo")
        self.assertIn("Message 1", before)
        self.assertIn("Message 2", before)
        self.assertIn("Message 2", after)
        self.assertEqual(self.left(job), 1)
        self.assertFalse(panel)

    def test_an_item_opens_the_email_it_names(self):
        self.replied(count=2)

        def look(page):
            page.locator("#orders li li", has_text="Message 1").locator("button.order").click()
            page.wait_for_selector("#drawer .reply-detail")
            return page.inner_text("#drawer .reply-detail")
        self.assertIn("Message 1", self.browse(look, "#todo"))

    def test_an_email_on_three_jobs_names_them_and_one_press_settles_it(self):
        for width, height in ((1400, 900), (390, 800)):
            with self.subTest(width=width):
                jobs = self.shared(*self.THREE, company=f"Brightwater {width}")

                def look(page):
                    item = page.locator("#orders li", has_text="Possible reply")
                    item.wait_for()
                    said = item.inner_text()
                    item.locator("button:text-is('Dismiss for all 3 jobs')").click()
                    page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('Possible reply')")
                    return item.count(), said, page.inner_text("#toast"), page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
                count, said, toast, fits = self.browse(look, "#todo", width, height)
                self.assertEqual((count, [self.left(job) for job in jobs]), (0, [0, 0, 0]))
                for title in self.THREE:
                    self.assertIn(title, said)
                self.assertIn(f"Dismissed for all 3 jobs at Brightwater {width}.", toast)
                self.assertTrue(fits)

    def test_undo_brings_it_back_on_all_of_them(self):
        jobs = self.shared(*self.THREE)

        def look(page):
            page.click("button:text-is('Dismiss for all 3 jobs')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#orders button:text-is('Dismiss for all 3 jobs')")
        self.browse(look, "#todo")
        self.assertEqual([self.left(job) for job in jobs], [1, 1, 1])

    def test_each_job_it_names_opens(self):
        jobs = self.shared(*self.THREE)

        def look(page):
            page.click("#orders .reply-jobs button:text-is('Test Engineer')")
            page.wait_for_selector("#drawer .reply-detail")
            return page.inner_text("#drawer")
        drawer = self.browse(look, "#todo")
        self.assertIn("Test Engineer", drawer)
        self.assertIn("The same email is also on:", drawer)
        self.assertEqual([self.left(job) for job in jobs], [1, 1, 1])

    def test_more_than_five_are_cut_to_four_that_open_in_place(self):
        self.shared(*(f"Engineer {number}" for number in range(7)))

        def look(page):
            page.locator("#orders .reply-jobs").wait_for()

            def shown():
                return page.locator("#orders .reply-jobs li:visible").count()
            before = shown(), page.inner_text("#orders .reply-more")
            page.click("#orders .reply-more")
            return before, shown(), page.evaluate("() => document.activeElement.textContent")
        self.assertEqual(self.browse(look, "#todo"), ((5, "3 more"), 7, "Engineer 4"))

    def test_two_with_one_title_are_told_apart(self):
        self.shared("Controls Engineer", "Controls Engineer")
        said = self.browse(lambda page: page.inner_text("#orders .reply-jobs"), "#todo")
        self.assertEqual(said.count("applied "), 2)

    PLACED = """(label) => {
        const button = [...document.querySelectorAll('#stage-page button, #drawer button')].find((b) => b.textContent === label);
        let box = button;
        while (!box.querySelector('.reply-jobs')) box = box.parentElement;
        const top = (what) => { const el = box.querySelector(what); return el && el.getClientRects().length ? el.getBoundingClientRect().top : Infinity; };
        return top('.reply-jobs') < button.getBoundingClientRect().top && button.getBoundingClientRect().bottom <= top('.mail-text');
    }"""

    def test_a_jobs_own_pages_offer_both_and_name_the_others(self):
        for status, at in (("applied", "#pipeline/waiting"), ("responded", "#pipeline/replied"), ("interviewing", "#pipeline/interviewing"),
                           ("offer", "#pipeline/offer"), ("applied", "#job-{}")):
            for label, left, said in (("Not about this job", [0, 1, 1], "Still listed for 2 other jobs."), ("Dismiss for all 3 jobs", [0, 0, 0], "Dismissed for all 3 jobs")):
                with self.subTest(at=at, label=label):
                    jobs = self.shared(*self.THREE, company=f"Brightwater {at} {label}", status=status)

                    def look(page, label=label):
                        button = page.locator(f"#stage-page button:text-is('{label}'), #drawer button:text-is('{label}')").first
                        button.wait_for()
                        placed = page.evaluate(self.PLACED, label)
                        button.click()
                        page.wait_for_function("() => !document.querySelector('#toast').hidden")
                        return placed, page.inner_text("#toast")
                    placed, toast = self.browse(look, at.format(jobs[0]))
                    self.assertTrue(placed)
                    self.assertIn(said, toast)
                    self.assertEqual(sorted(self.left(job) for job in jobs), left)
                    self.conn.execute("UPDATE jobs SET status = 'withdrawn'")
                    self.conn.execute("DELETE FROM events")
                    self.conn.commit()

    def test_logging_it_on_one_says_its_still_on_the_others(self):
        jobs = self.shared(*self.THREE)
        self.conn.execute("UPDATE reply_mail SET kind = 'rejection'")
        self.conn.commit()

        def look(page):
            page.click("#drawer button:text-is('Log the rejection')")
            page.wait_for_function("() => !document.querySelector('#toast').hidden")
            said = page.inner_text("#toast")
            support.settled(page)
            return said, page.locator("#toast button").count(), page.evaluate("() => state.orders.filter((o) => o.reply).map((o) => o.jobs.length)")
        said, undo, listed = self.browse(look, f"#job-{jobs[0]}")
        self.assertIn("Logged the rejection for Brightwater Motion (Controls Engineer). The email is still listed for 2 other jobs.", said)
        self.assertEqual((undo, listed), (1, [2]))
        self.assertEqual([self.left(job) for job in jobs], [0, 1, 1])

    def test_each_in_a_group_on_to_do_has_its_own(self):
        jobs = [self.replied(company=name) for name in ("Brightwater Motion", "Halcyon Labs")]

        def look(page):
            page.wait_for_selector("#orders [data-kind='Possible reply']")
            if page.get_attribute("#orders [data-kind='Possible reply']", "aria-expanded") == "false":
                page.click("#orders [data-kind='Possible reply']")
            buttons = page.locator("#orders .group-items li", has_text="Dana").locator(DISMISS)
            count = buttons.count()
            page.locator("#orders li li", has_text="Halcyon").locator(DISMISS).click()
            page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('Halcyon')")
            return count
        self.assertEqual(self.browse(look, "#todo"), 2)
        self.assertEqual([self.left(job) for job in jobs], [1, 0])

    def test_every_page_that_marks_one_has_it_above_the_text(self):
        for status, page_name in (("applied", "waiting"), ("responded", "replied"), ("interviewing", "interviewing"), ("offer", "offer")):
            with self.subTest(status):
                job = self.replied(status, company=f"Brightwater {status}")

                def look(page, job=job):
                    button = page.locator("#stage-page " + DISMISS)
                    button.wait_for()
                    page.evaluate("() => document.querySelectorAll('#stage-page details').forEach((fold) => { fold.open = true; })")
                    above = page.evaluate("""() => [...document.querySelectorAll('#stage-page button')].find((b) => b.textContent === 'Dismiss')
                        .getBoundingClientRect().bottom <= document.querySelector('#stage-page .mail-text').getBoundingClientRect().top""")
                    button.click()
                    page.wait_for_function("() => ![...document.querySelectorAll('#stage-page button')].some((b) => b.textContent === 'Dismiss')")
                    return above
                self.assertTrue(self.browse(look, f"#pipeline/{page_name}"))
                self.assertEqual(self.left(job), 0)
                self.conn.execute("UPDATE jobs SET status = 'withdrawn'")
                self.conn.commit()

    def test_in_the_panel_its_on_screen_without_scrolling_on_a_phone_too(self):
        job = self.replied()

        def look(page):
            self.open_panel(page, "Overview")
            box = page.locator("#drawer " + DISMISS).bounding_box()
            text = page.locator("#drawer .mail-text").bounding_box()
            page.click("#drawer " + DISMISS)
            page.wait_for_function("() => !document.querySelector('#drawer .reply-actions')")
            return box["y"] + box["height"], text["y"]
        for width, height in ((1400, 900), (390, 800)):
            with self.subTest(width=width):
                bottom, text = self.browse(look, f"#job-{job}", width, height)
                self.assertLess(bottom, min(height, text))
                self.conn.execute("DELETE FROM events WHERE kind = 'reply_dismissed'")
                self.conn.commit()

    def test_a_pipeline_card_opens_at_the_message_whichever_tab_was_open_last(self):
        other, job = self.add(source_id="other", company="Halcyon Labs", status="applied", applied_at=store.now()), self.replied()
        self.conn.commit()

        def look(page):
            page.click(f".card[data-id='{other}']")
            self.open_panel(page, "Documents")
            page.keyboard.press("Escape")
            page.wait_for_selector("#drawer", state="hidden")
            page.click(f".card[data-id='{job}']")
            page.locator("#drawer " + DISMISS).wait_for()
            page.click("#drawer " + DISMISS)
            page.wait_for_function("() => document.querySelector('#toast').innerText.includes('Dismissed for Brightwater Motion')")
        self.browse(look, "#pipeline")
        self.assertEqual(self.left(job), 0)

    def test_a_double_click_settles_one_message_however_slow(self):
        for pause, left in ((120, 2), (400, 2), (900, 1)):  # The last is a second press that's meant.
            with self.subTest(pause=pause):
                job = self.replied(count=3, company=f"Brightwater {pause}")

                def look(page, pause=pause):
                    page.evaluate("() => { window.at = 5000; performance.now = () => window.at; }")
                    spot = page.locator("#orders " + DISMISS).first.bounding_box()
                    at = spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2
                    page.mouse.click(*at)
                    page.wait_for_function("() => state.orders.filter((o) => o.reply).length === 2")
                    support.settled(page)
                    page.evaluate("(pause) => { window.at += pause; }", pause)
                    page.mouse.click(*at)
                    support.settled(page)
                self.browse(look, "#todo")
                self.assertEqual(self.left(job), left)
                self.conn.execute("DELETE FROM events WHERE job_id = ?", (job,))
                self.conn.commit()

    def test_on_a_phone_to_do_shows_the_whole_line_and_starts_open(self):
        for number in range(5):
            self.replied(company=f"Brightwater {number}")

        def look(page):
            page.locator("#orders li li " + DISMISS).first.wait_for()
            return page.evaluate("""() => { const why = document.querySelector('#orders li li .why');
                return [why.scrollHeight <= why.clientHeight + 1, why.innerText]; }""")
        whole, said = self.browse(look, "#todo", 390, 800)
        self.assertTrue(whole)
        self.assertIn("Message 1", said)
        self.assertNotIn("UTC", said)  # In your own time, as every other page has it.

    def test_from_the_keyboard_focus_stays_by_the_offer(self):
        job = self.replied("offer")

        def look(page):
            page.locator("#stage-page " + DISMISS).focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('#stage-page .reply-strip')")
            support.settled(page)
            return page.evaluate("() => document.activeElement.dataset.job || document.activeElement.outerHTML.slice(0, 200)")
        self.assertEqual(self.browse(look, "#pipeline/offer"), str(job))


if __name__ == "__main__":
    unittest.main()
