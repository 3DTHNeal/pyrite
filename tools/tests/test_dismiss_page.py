"""Dismiss is beside every possible reply the dashboard lists, above the email's text, and one press settles it, on every
job the page names beside it and no other."""
import unittest
from datetime import UTC, datetime, timedelta

import support  # First, before anything from pyrite.

import test_announce
from pyrite import interviews, store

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

    def test_every_job_a_press_settles_is_named_however_many(self):
        titles = [f"Engineer {number}" for number in range(9)]
        self.shared(*titles)
        said = self.browse(lambda page: page.inner_text("#orders .reply-jobs"), "#todo")
        self.assertEqual([title for title in titles if title not in said], [])

    def test_two_with_one_title_are_told_apart(self):
        self.shared("Controls Engineer", "Controls Engineer")
        said = self.browse(lambda page: page.inner_text("#orders .reply-jobs"), "#todo")
        self.assertEqual(len({line for line in said.splitlines() if line}), 2, said)  # Applied the same day, so by number.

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
            for label, left, said in (("Dismiss for this job only", [0, 1, 1], "Still listed for 2 other jobs."), ("Dismiss for all 3 jobs", [0, 0, 0], "Dismissed for all 3 jobs")):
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
            text = page.locator("#drawer .mail-text:visible").bounding_box()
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

    def test_a_double_click_never_logs_what_is_drawn_under_it(self):
        # The email you opened is dismissed, and Log the rejection for the other lands where Dismiss was.
        for pause, status in ((120, "applied"), (400, "applied")):
            with self.subTest(pause=pause):
                job = self.replied(count=2, company=f"Brightwater {pause}")
                self.conn.execute("UPDATE reply_mail SET kind = 'rejection' WHERE detail LIKE '%Message 2%'")
                self.conn.commit()

                def look(page, pause=pause):
                    page.evaluate("() => { window.at = 5000; performance.now = () => window.at; }")
                    page.locator("#orders li li", has_text="Message 1").locator("button.order").click()
                    page.locator("#drawer " + DISMISS).wait_for()
                    spot = page.locator("#drawer " + DISMISS).bounding_box()
                    at = spot["x"] + spot["width"] / 2, spot["y"] + spot["height"] / 2
                    page.mouse.click(*at)
                    page.wait_for_selector("#drawer button:text-is('Log the rejection')")
                    page.evaluate("(pause) => { window.at += pause; }", pause)
                    under = page.evaluate("([x, y]) => document.elementFromPoint(x, y).textContent", at)
                    page.mouse.click(*at)
                    page.evaluate("(pause) => { window.at += pause + 250; }", pause)
                    page.mouse.click(*at)  # A third, after the time is up since the first.
                    support.settled(page)
                    return under
                self.assertIn("Log the rejection", self.browse(look, "#todo"))
                self.assertEqual((store.get_job(self.conn, job)["status"], self.left(job)), (status, 1))
                self.conn.execute("DELETE FROM events WHERE job_id = ?", (job,))
                self.conn.commit()

    def test_a_reply_logged_where_one_was_already_offers_no_undo(self):
        # Nothing moved, so Undo would take back an older move.
        job = self.replied("responded")
        self.conn.execute("UPDATE reply_mail SET kind = ''")
        interviews.add_round(self.conn, job, {"at": "2026-11-05T10:00", "kind": "phone_screen"})
        self.conn.commit()

        def look(page):
            page.click("#drawer .callout button:text-is('Log the reply')")
            page.wait_for_function("() => !document.querySelector('#toast').hidden")
            return page.inner_text("#toast")
        self.assertNotIn("Undo", self.browse(look, f"#job-{job}"))

    def test_a_rejection_logged_on_an_email_is_dated_by_that_one(self):
        # Neither email reads as an answer, so only the one the button is on says when it came.
        now = datetime.now(UTC).replace(microsecond=0)
        for where, days, button in (("#todo", 9, "#drawer .callout button:text-is('Log the rejection')"),
                                    ("#pipeline/replied", 4, "#stage-page .replied-mail button:text-is('Log the rejection')")):
            with self.subTest(where):
                job = self.replied("responded", count=0, company=f"Brightwater {days}")
                self.conn.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", ((now - timedelta(days=20)).isoformat(), job))
                for ago in (9, 4):
                    line = f"From Dana <dana@brightwater.example> | Subject: Sent {ago} days ago | Date: {now - timedelta(days=ago):%Y-%m-%d %H:%M:%S} UTC"
                    store.log_event(self.conn, job, store.REPLY_DETECTED, line)
                    self.conn.execute("INSERT OR REPLACE INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, '', ?)", (line, store.now(), TEXT))
                interviews.add_round(self.conn, job, {"at": f"{now - timedelta(days=12):%Y-%m-%dT10:00}", "kind": "phone_screen"})
                self.conn.commit()

                def look(page, where=where, button=button):
                    page.on("dialog", lambda dialog: dialog.accept())
                    if where == "#todo":
                        page.locator("#orders li li", has_text="Sent 9 days ago").locator("button.order").click()
                    page.click(button)
                    page.wait_for_function("() => !document.querySelector('#toast').hidden")
                self.browse(look, where)
                self.assertEqual(store.get_job(self.conn, job)["closed_out_at"], (now - timedelta(days=days)).isoformat())

    def test_an_item_settled_since_says_so(self):
        job = self.replied(count=2)

        def look(page):
            page.locator("#orders li li " + DISMISS).first.wait_for()
            store.dismiss_reply(self.conn, job, next(one["detail"] for one in store.open_replies(self.conn)[job] if "Message 1" in one["detail"]))
            self.conn.commit()
            page.locator("#orders li li", has_text="Message 1").locator("button.order").click()
            page.wait_for_selector("#drawer .reply-detail")
            first = page.inner_text("#drawer .callout:has(.reply-detail)")
            page.click("#drawer " + DISMISS)
            page.wait_for_function("() => !document.querySelector('#drawer .reply-detail')")
            return first
        self.assertIn("The email you opened was settled already.", self.browse(look, "#todo"))

    def test_from_the_keyboard_dismiss_and_undo_keep_your_place(self):
        self.replied(count=3)
        self.shared(*self.THREE, company="Halcyon Labs")
        where = "() => [document.activeElement.textContent, (document.activeElement.closest('li[data-key]') || { dataset: { key: '' } }).dataset.key]"

        def look(page):
            page.locator("#orders li li", has_text="Message 3").locator(DISMISS).focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('#orders').innerText.includes('Message 3')")
            support.settled(page)
            after = page.evaluate(where)
            page.locator("#toast button").focus()
            page.keyboard.press("Enter")  # At once, which isn't a second press of Dismiss.
            page.wait_for_function("() => document.querySelector('#orders').innerText.includes('Message 3')")
            support.settled(page)
            return after, page.evaluate(where)
        after, back = self.browse(look, "#todo")
        self.assertIn("Message 2", after[1])
        self.assertEqual((back[0], "Message 3" in back[1]), ("Dismiss", True))

    def test_on_waiting_to_hear_the_next_with_mail_is_where_you_land(self):
        jobs = self.shared(*self.THREE)
        later = self.replied(company="Halcyon Labs")
        self.assertGreater(later, max(jobs))

        def look(page):
            page.locator("#stage-page button:text-is('Dismiss for all 3 jobs')").last.focus()
            page.keyboard.press("Enter")
            page.wait_for_function("() => !document.querySelector('#stage-page').innerText.includes('Dismiss for all 3 jobs')")
            support.settled(page)
            self.assertEqual(page.evaluate("() => [document.activeElement.textContent, document.activeElement.dismisses]"), ["Dismiss", later])
            box = page.evaluate("() => { const b = document.activeElement.getBoundingClientRect(); return [b.top, b.bottom, innerHeight]; }")
            return box
        top, bottom, height = self.browse(look, "#pipeline/waiting")
        self.assertTrue(0 <= top < bottom <= height)

    def test_a_key_held_on_dismiss_takes_one_message(self):
        job = self.replied(count=3)
        others = [self.replied(company=name) for name in ("Halcyon Labs", "Contoso")]

        def look(page):
            page.evaluate("() => { window.at = 5000; performance.now = () => window.at; }")
            page.locator("#stage-page " + DISMISS).first.focus()
            for _press in range(6):
                page.keyboard.down("Enter")  # Down again without up: a repeat.
                support.settled(page)
                page.evaluate("() => { window.at += 100; }")
        self.browse(look, "#pipeline/waiting")
        self.assertEqual(sum(map(self.left, (job, *others))), 4)

    def test_every_way_of_logging_says_its_still_on_the_others(self):
        for status, at, button in (("applied", "#job-{}", ".job-actions button:text-is('Got a reply')"), ("interviewing", "#pipeline/interviewing", "#stage-page button:text-is('Rejected')"),
                                   ("applied", "#pipeline/waiting", "#stage-page button:text-is('Got a reply')")):
            with self.subTest(at=at):
                jobs = self.shared(*self.THREE, company=f"Brightwater {at}", status=status)

                def look(page, button=button):
                    page.locator(button).first.click()
                    page.wait_for_function("() => !document.querySelector('#toast').hidden")
                    return page.inner_text("#toast")
                self.assertIn("The email is still listed for 2 other jobs.", self.browse(look, at.format(jobs[0])))
                self.conn.execute("DELETE FROM events")
                self.conn.execute("UPDATE jobs SET status = 'withdrawn'")
                self.conn.commit()

    def test_logging_says_what_its_other_emails_leave(self):
        # Logging settles every email on the job, so one that's still on others is named even where another is shown.
        first, *_rest = self.shared(*self.THREE)
        store.log_event(self.conn, first, store.REPLY_DETECTED, LINE.format("Only here", 9))
        self.conn.commit()

        def look(page):
            page.click(".job-actions button:text-is('Got a reply')")
            page.wait_for_function("() => !document.querySelector('#toast').hidden")
            return page.inner_text("#drawer"), page.inner_text("#toast")
        _panel, said = self.browse(look, f"#job-{first}")
        self.assertIn("Another of its emails is still listed for other jobs.", said)

    def test_a_dismiss_is_said_once_to_a_screen_reader(self):
        self.replied(company="Halcyon Labs")
        self.replied()

        def look(page):
            page.locator("#stage-page " + DISMISS).first.click()
            page.wait_for_function("() => document.querySelector('#said').textContent.includes('Dismissed for')")
            return page.get_attribute("#toast", "aria-live")
        self.assertEqual(self.browse(look, "#pipeline/waiting"), "off")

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
