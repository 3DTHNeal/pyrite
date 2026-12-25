"""Dismiss is beside every possible reply the dashboard lists, above the email's text, and one press settles it."""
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
            line = LINE.format(f"Message {number}", number)
            store.log_event(self.conn, job, store.REPLY_DETECTED, line)
            self.conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, '', ?)", (line, store.now(), TEXT))
        self.conn.commit()
        return job

    def left(self, job):
        return len(store.open_replies(self.conn).get(job, []))

    def test_on_to_do_it_clears_the_message_and_then_the_item(self):
        job = self.replied(count=2)

        def look(page):
            item = page.locator("#orders li", has_text="Possible reply").first
            item.locator(DISMISS).wait_for()
            before = item.inner_text()
            item.locator(DISMISS).click()
            page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('One of 2')")
            left = self.left(job)
            page.evaluate("() => { replyPress.at = -Infinity; }")  # A press this soon is taken for a double click's second.
            page.locator("#orders li", has_text="Possible reply").first.locator(DISMISS).click()
            page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('Possible reply')")
            return before, left, page.locator("#drawer").is_visible()
        before, left, panel = self.browse(look, "#todo")
        self.assertIn("One of 2 messages", before)
        self.assertEqual((left, self.left(job)), (1, 0))
        self.assertFalse(panel)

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
                    spot = page.locator("#orders li", has_text="Possible reply").first.locator(DISMISS).bounding_box()
                    at = spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2
                    page.mouse.click(*at)
                    page.wait_for_function("() => document.querySelector('#orders').innerText.includes('One of 2')")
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
