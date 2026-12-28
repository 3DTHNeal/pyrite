"""An email you've logged a status over, or dismissed, can still be read: under its line in Activity, in Replied's exchange,
and beside whatever asks for the day or the step it gave. Interviewing goes by a round's hour, as To do does."""
import json
import unittest
from datetime import datetime, timedelta

import support
from support import CFG, Base

import test_announce
from pyrite import inbox, interviews, mailtext, server, store

assert support  # imported first, for the throwaway workspace

SENT = "2026-12-28 16:{:02}:00 UTC"
CALL = "Hi Jordan, I look forward to our interview on Wednesday, December 30 at 9:40 AM. Please bring two code samples."
MORE = "One more thing: could you send me your salary range? <b>Thanks</b>"


class Mailed(Base):
    def mailed(self, *texts, status="applied", company="Brightwater Motion", **kw):
        """An application with an email of each text waiting on it, and their lines, oldest first."""
        job = self.add(source_id=company, company=company, title="Controls Engineer", status="applied", applied_at="2026-12-10T12:00:00+00:00", **kw)
        self.log(job, "applied")
        lines = [f"From Ana Field <ana@brightwater.example> | Subject: {company}, message {number} | Date: {SENT.format(number)}" for number in range(1, len(texts) + 1)]
        for line, text in zip(lines, texts, strict=True):
            self.log(job, store.REPLY_DETECTED, line)
            self.conn.execute("INSERT INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, 'response', ?)", (line, store.now(), text))
        self.conn.commit()
        return job, lines

    def log(self, job, kind, detail=""):
        store.log_event(self.conn, job, kind, detail)

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)
        self.conn.commit()


class KeptInReach(Mailed):
    def read(self, job):
        """The text beside what asks for the day: on the job's record, held to be To do's own."""
        found = server.job_detail(self.conn, job, CFG)["mail_read"]
        asked = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Set a day" and o["job_id"] == job]
        for order in asked:
            self.assertEqual(order["mail"], found)
        return [mail["excerpt"] for mail in found], len(asked)

    def test_what_a_status_settled_is_still_there_to_read(self):
        for kind in ("reply", "interview", "offer"):
            with self.subTest(kind=kind):
                job, _ = self.mailed(CALL, MORE, company=f"Brightwater {kind}")
                self.assertEqual(self.read(job), ([], 0))  # It waits, and shows with its text as it did.
                self.act(job, action="heard_back", kind=kind)
                self.assertEqual(self.read(job), ([MORE, CALL], 1))

    def test_only_the_mail_the_last_one_settled_and_none_you_dismissed(self):
        job, lines = self.mailed("An old one.", CALL)
        self.act(job, action="dismiss_reply", reply=lines[0])
        self.act(job, action="heard_back", kind="reply")
        self.act(job, action="heard_back", kind="interview")
        self.assertEqual(self.read(job), ([CALL], 1))  # Interview settled none of its own, so it's what the reply settled.
        later = lines[1].replace("message 2", "message 3")
        self.log(job, store.REPLY_DETECTED, later)
        self.conn.execute("INSERT INTO reply_mail (detail, ts, kind, excerpt) VALUES (?, ?, '', ?)", (later, store.now(), MORE))
        self.assertEqual(self.read(job)[0], [CALL])
        self.act(job, action="heard_back", kind="reply")
        self.assertEqual(self.read(job)[0], [MORE])

    def test_every_line_of_the_timeline_has_its_text_while_its_kept(self):
        job, lines = self.mailed(CALL, MORE)
        self.act(job, action="dismiss_reply", reply=lines[1])
        self.act(job, action="heard_back", kind="interview")

        def texts():
            return {event["detail"]: event.get("mail_text") for event in server.job_detail(self.conn, job, CFG)["events"] if event["kind"] == store.REPLY_DETECTED}
        self.assertEqual(texts(), {lines[0]: CALL, lines[1]: MORE})
        self.assertTrue(all("mail_text" not in event for event in server.job_detail(self.conn, job, CFG)["events"] if event["kind"] != store.REPLY_DETECTED))
        self.conn.execute("UPDATE reply_mail SET ts = ?", ((datetime.now().astimezone() - timedelta(days=mailtext.KEEP_DAYS + 1)).isoformat(),))
        inbox.forget_old_text(self.conn)
        self.assertEqual((texts(), self.read(job)), ({lines[0]: "", lines[1]: ""}, ([], 1)))


class OverByTheHour(Mailed):
    def test_a_round_is_over_once_its_time_has_come(self):
        now = datetime.now()
        for name, at, over in (("this minute", now, True), ("late tonight", now.replace(hour=23, minute=59), False), ("today, at no time", None, False)):
            if name == "late tonight" and (now.hour, now.minute) == (23, 59):
                continue
            with self.subTest(name):
                job, _ = self.mailed(company=name)
                self.act(job, action="heard_back", kind="interview")
                self.act(job, action="add_round", fields={"at": at.isoformat(timespec="minutes") if at else now.date().isoformat(), "kind": "phone_screen"})
                state = server.build_state(self.conn, CFG)
                self.assertEqual(next(row for row in state["jobs"] if row["id"] == job)["step_over"], over)
                self.assertEqual("How it went" in [o["kind"] for o in state["orders"] if o["job_id"] == job], over)


class OnThePages(Mailed, test_announce.InTheBrowser):
    FITS = "() => document.documentElement.scrollWidth <= innerWidth"

    def opened(self, page, fold):
        """What a closed fold holds once it's pressed, with no markup of the mail's drawn."""
        fold.wait_for()
        self.assertFalse(fold.locator(".mail-text").first.is_visible())
        fold.locator("summary").click()
        self.assertEqual(fold.locator("b").count(), 0)
        return fold.locator(".mail-text").all_inner_texts()

    def test_the_text_is_in_reach_wherever_the_day_or_the_step_is_asked(self):
        job, _ = self.mailed(CALL, MORE)
        for status, address, fold in (
                ("interviewing", "#todo", "#orders .mail-read"), ("interviewing", "#pipeline/interviewing", "#stage-page .interviewing-after .mail-read"),
                ("interviewing", "#job-{}", "#drawer .rounds-block .mail-read"), ("offer", "#pipeline/offer", "#stage-page .mail-read"),
                ("offer", "#job-{}", "#drawer #next-step .mail-read"), ("responded", "#job-{}", "#drawer #next-step .mail-read")):
            for width, height in ((1400, 900), (400, 800)):
                with self.subTest(address=address, status=status, width=width):
                    self.log(job, status)
                    self.conn.execute("DELETE FROM events WHERE job_id = ? AND kind IN ('responded', 'interviewing', 'offer') AND id < (SELECT MAX(id) FROM events)", (job,))
                    self.conn.execute("UPDATE jobs SET status = ?, response_at = ?, interview_at = ?, offer_at = ? WHERE id = ?", (status, *[store.now()] * 3, job))
                    self.conn.commit()

                    def look(page, fold=fold):
                        adding = page.locator("#drawer .add-round > summary")
                        if "rounds-block" in fold:
                            adding.click()
                        return self.opened(page, page.locator(fold)), page.evaluate(self.FITS)
                    self.assertEqual(self.browse(look, address.format(job), width, height), ([MORE, CALL], True))

    def test_activity_and_the_exchange_open_each_email(self):
        job, _ = self.mailed(CALL, MORE)
        self.act(job, action="heard_back", kind="reply")

        def activity(page):
            page.click("#drawer [role=tab]:has-text('Activity')")
            return self.opened(page, page.locator("#drawer .timeline li", has_text="message 1").locator("details"))
        self.assertEqual(self.browse(activity, f"#job-{job}"), [CALL])

        def exchange(page):
            return self.opened(page, page.locator("#stage-page .replied-entry", has_text="message 2").locator("details"))
        self.assertEqual(self.browse(exchange, "#pipeline/replied", 400, 800), [MORE])

    def test_logging_one_says_there_was_another_and_where_to_read_it(self):
        for count, address, said in ((2, "#pipeline/waiting", "1 more email here was settled too: read it under Activity."),
                                     (3, "#job-{}", "2 more emails here were settled too: read them under Activity."), (1, "#job-{}", "")):
            with self.subTest(count=count):
                job, _ = self.mailed(*[CALL] * count, company=f"Brightwater {count}")

                def look(page, address=address):
                    page.click(f"{'#drawer' if address.startswith('#job') else '#stage-page'} button:text-is('Log the reply')")
                    page.wait_for_function("() => !document.querySelector('#toast').hidden")
                    return page.inner_text("#toast")
                toast = self.browse(look, address.format(job))
                self.assertIn(said, toast)
                self.assertEqual("Activity" in toast, bool(said))
                self.conn.execute("UPDATE jobs SET status = 'withdrawn' WHERE id = ?", (job,))
                self.conn.commit()

    def test_a_scam_warning_shows_beside_the_possible_reply(self):
        # The panel said to update the status if the email was real, and nothing of the warning To do had about it.
        job, _ = self.mailed("Sign within 24 hours. <b>Now</b>")
        why = ["Names Brightwater Motion but was sent from docusign.net", 'Pushes for speed: "within 24 <b>hours</b>"']
        self.conn.execute("INSERT INTO mail_alerts (message_id, ts, job_id, sender, subject, date, reasons, excerpt) VALUES ('a1', ?, ?, 'x', 'y', ?, ?, '')",
                          (store.now(), job, store.now(), json.dumps(why)))
        self.conn.commit()

        def panel(page):
            page.wait_for_selector("#drawer .drawer-head")
            return (page.locator("#drawer").get_by_text("Mail naming").all_inner_texts(), page.locator("#drawer b").count(), page.evaluate(self.FITS),
                    page.locator("#drawer .callout", has_text="Possible reply").count())
        said = f"Possible scam Mail naming Brightwater Motion looked like a scam: {'; '.join(why)}."
        for width, height in ((1400, 900), (400, 800)):
            with self.subTest(width=width):
                self.assertEqual(self.browse(panel, f"#job-{job}", width, height), ([said], 0, True, 1))
        self.conn.execute("UPDATE jobs SET status = 'responded', response_at = ? WHERE id = ?", (store.now(), job))
        self.conn.commit()

        def replied(page):
            page.locator("#stage-page .replied-mail").wait_for()
            return page.locator("#stage-page .replied-head .pill").all_inner_texts()
        self.assertEqual(self.browse(replied, "#pipeline/replied"), ["New mail", "Possible scam"])
        self.conn.execute("UPDATE mail_alerts SET dismissed_at = ?", (store.now(),))
        self.conn.commit()
        self.assertEqual(self.browse(panel, f"#job-{job}")[0], [])

    def test_a_background_check_after_an_offer_says_to_ask_the_employer_on_every_page(self):
        """#951: the job's mark, its panel and its stage's page all say so, not that it's a scam and no more."""
        job = self.add(company="Brightwater Motion", status="offer", applied_at=store.now(), offer_at=store.now())
        self.conn.execute("INSERT INTO mail_alerts (message_id, ts, job_id, sender, subject, date, reasons, excerpt) VALUES ('a1', ?, ?, ?, ?, ?, ?, '')",
                          (store.now(), job, "Checkr <no-reply@checkr.com>", "Background check for Brightwater Motion", store.now(),
                           json.dumps(["Names Brightwater Motion but was sent from checkr.com", "Pushes for speed: \"within 24 hours\""])))
        self.conn.commit()
        ask = "Ask Brightwater Motion if they use Checkr before you reply, click or share anything. You never pay for your own background check."

        def look(page):
            page.wait_for_selector("#drawer .scam-warning")
            return [page.inner_text("#drawer .scam-warning"), *page.evaluate("""() => {
                const job = state.jobs[0];
                const marks = [cardMeta(job), waitingPills(job), interviewingPills(job, null, null), repliedHead(job), offerHead(job, "h3")];
                const box = h("div", {}, marks);
                return [...box.querySelectorAll(".pill")].filter((one) => one.textContent === "Possible scam").map((one) => one.title);
            }""")]
        said = self.browse(look, f"#job-{job}")
        self.assertEqual(len(said), 6, said)
        for words in said:
            self.assertTrue(words.endswith(ask), words)

    def test_the_panel_opens_on_the_warning_reply_or_not_whatever_tab_you_are_on(self):
        job = self.add(company="Brightwater Motion", status="offer", applied_at=store.now(), offer_at=store.now())
        self.conn.execute("INSERT INTO mail_alerts (message_id, ts, job_id, sender, subject, date, reasons, excerpt) VALUES ('a1', ?, ?, 'x', 'y', ?, ?, '')",
                          (store.now(), job, store.now(), json.dumps(["Asks you to buy gift cards"])))
        self.conn.commit()
        said = "Possible scam Mail naming Brightwater Motion looked like a scam: Asks you to buy gift cards."

        def look(page):
            page.wait_for_selector("#drawer .drawer-head")
            found = []
            for tab in ("Overview", "Documents", "Posting", "Activity"):
                page.get_by_role("tab", name=tab).click()
                warning = page.locator("#drawer").get_by_text("Mail naming")
                above = page.evaluate("() => { const at = (css) => document.querySelector(css).getBoundingClientRect().top;"
                                      " return at('#drawer .drawer-title') < at('#drawer .scam-warning') && at('#drawer .scam-warning') < at('#drawer .drawer-tabs'); }")
                found.append((warning.count(), warning.first.is_visible(), warning.first.inner_text(), above))
            return found
        for width, height in ((1400, 900), (390, 800)):
            with self.subTest(width=width):
                self.assertEqual(self.browse(look, f"#job-{job}", width, height), [(1, True, said, True)] * 4)

    def test_interviewing_asks_how_it_went_once_todays_round_is_over(self):
        job, _ = self.mailed()
        self.act(job, action="heard_back", kind="interview")
        now = datetime.now()
        self.act(job, action="add_round", fields={"at": now.isoformat(timespec="minutes"), "kind": "phone_screen"})

        def look(page):
            page.wait_for_selector("#stage-page .interviewing-entry")
            return page.inner_text("#stage-page")
        page = self.browse(look, "#pipeline/interviewing")
        self.assertIn("Log what came of it", page)
        self.assertNotIn("before it starts", page)
        self.assertNotIn("Next: Brightwater Motion", page)
        self.act(job, action="update_round", id=interviews.rounds(self.conn, job)[0]["id"], fields={"at": now.date().isoformat()})
        self.assertIn("before it starts", self.browse(look, "#pipeline/interviewing"))


if __name__ == "__main__":
    unittest.main()
