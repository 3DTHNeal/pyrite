"""What a draft's lists and questions say of it, from customer review round 4: a ready draft with warnings is marked
wherever drafts to send are listed (#582), Refresh cover letter on a draft blocked for its resume says first that a
letter can't clear it (#573), and confirming a line that gives a title names the title and the record's titles, with
saying it as the work offered first (#580). The draft to send first says so when it has warnings (#602). Nothing here changes a verdict or what can be sent."""
import shutil
import threading
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import support
from support import CFG, CONFIDENTIAL, LETTER, RESUME, WORKSPACE, Base

from pyrite import daily, options, pagestate, pipeline, server, signals, store

assert support  # imported first, for the throwaway workspace

# A line that passes with one warning, and the line the example's facts hold only as "Firmware lead" on launches.
WARNED = "- Cut motion-controller boot time from 42 s to 9 s \u2014 on every board.\n"
TITLED = "- Firmware lead on 3 robot launches."


class Browser(Base):
    """Jobs with drafts in the suite's workspace, and the dashboard drawn in Chromium. Skips without Playwright."""

    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self, name: str, resume: str, letter: str | None = None, status: str = "shortlisted") -> int:
        """A job whose draft is `resume` (and `letter`), checked as finish checks it."""
        folder = WORKSPACE / "applications" / f"marks-{name}-{id(self)}"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        (folder / "resume.md").write_text(resume, encoding="utf-8")
        if letter is not None:
            (folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        job = self.add(status=status, app_folder=folder.relative_to(WORKSPACE).as_posix(), company=name, source_id=name,
                       title=support.LETTER_ROLE[1], description="A posting.")
        self.conn.commit()
        pipeline.finish_job(self.conn, CFG, job)
        self.conn.commit()
        return job

    def page(self, look, address: str = "", width: int = 1600, height: int = 1000):
        """Runs `look(page, dialogs)` on the dashboard at `address`, and returns what it gives back. Every confirm() is
        recorded in `dialogs` and answered Cancel, so nothing it asks is done."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": width, "height": height})
                    dialogs: list[str] = []

                    def answer(dialog):
                        dialogs.append(dialog.message)
                        dialog.dismiss()
                    page.on("dialog", answer)
                    page.add_init_script(support.COUNT_ASKS)
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/{address}")
                    page.wait_for_selector("#orders li")
                    return look(page, dialogs)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def drawer(self, page, job: int, tab: str = "Documents"):
        page.evaluate(f"location.hash = '#job-{job}'")
        # By its number, since the panel shows the last job until this one's answer comes.
        page.wait_for_selector(f"#drawer:not([hidden]) .job-number:text-is('Job {job}')")
        page.click(f"#drawer [role=tab]:text-is('{tab}')")


class WarnedDrafts(Browser):
    """A ready draft with warnings carries a Worth a look mark on To do, on Pipeline's Ready to send and in the header
    count's tooltip, and its panel's verdict says so; a clean one carries none (#582)."""

    def setUp(self):
        super().setUp()
        self.warned = self.job("Brightwater Motion", RESUME + WARNED)
        self.clean = self.job("Halcyon Instruments", RESUME)
        for job in (self.warned, self.clean):
            self.assertEqual(store.get_job(self.conn, job)["status"], "ready")

    def test_the_state_counts_and_marks_the_warned_draft(self):
        state = server.build_state(self.conn, CFG)
        sends = {order["job_id"]: order for order in state["orders"] if order["kind"] == "Send"}
        self.assertEqual(sends[self.warned]["worth_a_look"], 1)
        self.assertEqual(sends[self.clean]["worth_a_look"], 0)
        self.assertEqual(state["stats"]["to_send_warned"], 1)
        group = next(group for group in state["inbox"] if group["kind"] == "Send")
        self.assertIn("1 of them has something worth a look", group["cause"])
        jobs = {job["id"]: job for job in state["jobs"]}
        self.assertEqual((jobs[self.warned]["worth_a_look"], jobs[self.clean]["worth_a_look"]), (1, 0))

    def test_the_words_for_who_has_something_worth_a_look(self):
        for warned, of, said in ((1, 1, "It has"), (2, 2, "Both have"), (3, 3, "All 3 have"), (1, 4, "1 of them has"),
                                 (2, 4, "2 of them have")):
            self.assertEqual(pagestate._warned_words(warned, of), said)

    def test_to_do_pipeline_the_header_and_the_panel_mark_it(self):
        def look(page, dialogs):
            items = {text.split("\n")[0]: text for text in page.locator("#orders .group-items li").all_inner_texts()}
            cause = page.locator("#orders .order-group:has(.kind-send) .group-toggle").inner_text()
            tooltip = page.locator("#kpis .stat:has-text('ready to send')").get_attribute("title")
            page.click("nav >> text=Pipeline")
            column = page.locator(".column:has(.column-title:text-is('Ready to send'))")
            cards = {name: column.locator(f"button.card:has-text('{name}')").inner_text()
                     for name in ("Brightwater Motion", "Halcyon Instruments")}
            label = column.locator("button.card:has-text('Brightwater Motion') .worth-a-look").text_content()
            self.drawer(page, self.warned)
            verdict = page.locator("#drawer .callout.passed strong").inner_text()
            self.drawer(page, self.clean)
            clean = page.locator("#drawer .callout.passed strong").inner_text()
            return items, cause, tooltip, cards, label, verdict, clean
        items, cause, tooltip, cards, label, verdict, clean = self.page(look)
        warned = next(text for text in items.values() if text.startswith("Brightwater Motion"))
        unwarned = next(text for text in items.values() if text.startswith("Halcyon Instruments"))
        self.assertIn("Worth a look: 1", warned)
        self.assertNotIn("Worth a look", unwarned)
        self.assertIn("1 of them has something worth a look", cause)
        self.assertIn("1 of them has something worth a look in its panel", tooltip)
        self.assertIn("Worth a look: 1", cards["Brightwater Motion"])
        self.assertNotIn("Worth a look", cards["Halcyon Instruments"])
        self.assertEqual(label, "Worth a look: 1 warning from the assay")
        self.assertEqual(verdict, "Passed, with 1 thing worth a look")
        self.assertEqual(clean, "The assay passed this draft")

    def test_a_lone_warned_draft_is_marked_on_its_own_line(self):
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (self.clean,))
        self.conn.commit()
        said = self.page(lambda page, dialogs: (page.locator("#orders li:has-text('Brightwater Motion')").inner_text(),
                                                page.locator("#kpis .stat:has-text('ready to send')").get_attribute("title")))
        self.assertIn("Worth a look: 1", said[0])
        self.assertIn("It has something worth a look in its panel", said[1])


class SendFirstOnAWarnedDraft(Browser):
    """When the draft to send first has warnings, whatever names it says to read them first: To do's Send first tag and
    the field report, as written and once it's out of date (#602). The order is still fit, then your priority, since a
    warning can be a false alarm."""

    def setUp(self):
        super().setUp()
        self.warned = self.job("Quill Robotics", RESUME + WARNED)
        self.clean = self.job("Brightwater Motion", RESUME)
        self.fits("strong", "good")

    def fits(self, warned: str, clean: str) -> None:
        for job, fit in ((self.warned, warned), (self.clean, clean)):
            self.conn.execute("UPDATE jobs SET fit = ? WHERE id = ?", (fit, job))
        self.conn.commit()

    def test_the_words_count_what_there_is_to_read(self):
        for warned, said in ((0, ""), (1, "(read its 1 thing worth a look first)"), (3, "(read its 3 things worth a look first)")):
            with self.subTest(warned=warned):
                self.assertEqual(pipeline.read_first(warned), said)

    def test_the_tag_says_it_and_the_order_stays(self):
        sends = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send"]
        self.assertEqual([(o["job_id"], bool(o.get("first")), o.get("read_first")) for o in sends],
                         [(self.warned, True, "(read its 1 thing worth a look first)"), (self.clean, False, None)])
        # A warned draft further down has its own tag, and the clean one to send first has nothing to read.
        self.fits("good", "strong")
        sends = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send"]
        self.assertEqual([(o["job_id"], o.get("read_first")) for o in sends], [(self.clean, ""), (self.warned, None)])

    def test_the_run_says_it_when_it_writes_the_report(self):
        nothing = dict.fromkeys(daily.FITS, 0)
        said = daily.briefing(nothing, 0, ["Quill (Engineer)"], [], [], ("Quill (Engineer)", "Motor control is the core.", False, 1))
        self.assertIn("Send Quill (Engineer) first (read its 1 thing worth a look first). Motor control is the core.", said)
        said = daily.briefing(nothing, 0, [], [], [], ("Quill (Engineer)", "", True, 2))
        self.assertIn("Send Quill (Engineer) first (read its 2 things worth a look first), a draft from an earlier run that is "
                      "still waiting.", said)
        # And a real run, with nothing to judge or write, counts them off the draft itself.
        self.assertRegex(daily.run(self.conn, CFG, claude="claude"), r"Send Quill Robotics \(.+\) first \(read its 1 thing worth a look first\), a draft")

    def test_a_report_out_of_date_says_it_of_the_new_pick_and_the_page_shows_both(self):
        daily.save_briefing(self.conn, "Send Brightwater Motion first.", {self.clean: "ready"}, self.clean)
        pick = server.build_state(self.conn, CFG)["briefing"]["pick"]
        self.assertEqual(pick["read_first"], "(read its 1 thing worth a look first)")
        report, item = self.page(lambda page, dialogs: (page.locator("#briefing summary").inner_text(),
                                                        page.locator("#orders .group-items li").first.inner_text()))
        self.assertRegex(report, r"Send Quill Robotics \(.+\) first now \(read its 1 thing worth a look first\), not Brightwater Motion \(")
        self.assertRegex(item, r"Send first\s+\(read its 1 thing worth a look first\)")
        # The other way round, the pick is clean and nothing is said of reading.
        self.fits("good", "strong")
        daily.save_briefing(self.conn, "Send Quill Robotics first.", {self.warned: "ready"}, self.warned)
        self.assertNotIn("read_first", server.build_state(self.conn, CFG)["briefing"]["pick"])


class WholeReason(Browser):
    """What put a draft at its place isn't cut off (#609): whole on a wide window, and on a phone's one press away, which
    a refresh of the list doesn't undo."""

    def setUp(self):
        super().setUp()
        self.quill, self.halcyon = self.job("Quill Robotics", RESUME), self.job("Halcyon Instruments", RESUME)
        for job, score, place in ((self.quill, 70, "Sunnydale | Madison, WI"), (self.halcyon, 75, "")):
            self.conn.execute("UPDATE jobs SET fit = 'strong', score = ?, location = ?, fit_reason = ? WHERE id = ?",
                              (score, place, "Motor-control firmware and test automation are the core of both the job and the "
                                             "record, down to the same field bus and the same bench.", job))
        self.conn.commit()

    CUT = "els => els.map(el => el.scrollHeight > el.clientHeight + 1)"
    WHY = "#orders .group-items .why"

    def test_a_wide_window_shows_it_all_with_nothing_to_press(self):
        for width in (1280, 900):
            with self.subTest(width=width):
                cut, said, more = self.page(lambda page, dialogs: (
                    page.locator(self.WHY).evaluate_all(self.CUT), page.locator(self.WHY).last.inner_text(),
                    page.locator("#orders button:text-is('Full reason')").first.is_visible()), width=width, height=800)
                self.assertEqual((cut, more), ([False, False], False))
                self.assertRegex(said, r"After Quill Robotics: Sunnydale is a city you prefer \(priority \d+ to \d+\)\.")

    def test_no_font_leaves_a_reason_cut_with_no_way_to_open_it(self):
        # CI's only font is wider than most, and in it the first draft's reason took a third line. So this stretches the text.
        self.conn.execute("UPDATE jobs SET fit_reason = '', notes = ? WHERE id = ?", ("Ask about the test rig. " * 40, self.halcyon))
        self.conn.commit()
        for width in (1280, 900, 390):
            with self.subTest(width=width):
                stuck = self.page(lambda page, dialogs: page.evaluate("""() => {
                  const whys = [...document.querySelectorAll("#orders .group-items .why")];
                  for (const el of whys) el.style.letterSpacing = ".15em";
                  const opens = (li) => [...li.querySelectorAll(".reason-toggle")].some((el) => el.checkVisibility());
                  return whys.map((el) => el.scrollHeight > el.clientHeight + 1 && !opens(el.closest("li")));
                }"""), width=width, height=800)
                self.assertEqual(stuck, [False, False])

    def test_a_long_note_in_a_reasons_place_is_cut_short_in_words(self):
        # Nothing cuts a Send item on the page, and the note is whole in the job's panel.
        self.conn.execute("UPDATE jobs SET fit_reason = '', notes = ?", ("Ask about the test rig. " * 40,))
        self.conn.commit()
        for order in server.build_state(self.conn, CFG)["orders"]:
            if order["kind"] == "Send":
                self.assertLess(len(order["detail"]), 400, order["detail"])

    def test_a_phone_shows_it_in_one_press_that_a_refresh_keeps(self):
        def look(page, dialogs):
            before = page.locator(self.WHY).evaluate_all(self.CUT)
            page.locator("#orders button:text-is('Full reason')").last.click()
            after = page.locator(self.WHY).evaluate_all(self.CUT)
            page.evaluate("refresh()")
            page.wait_for_timeout(300)
            focused = page.evaluate("document.activeElement.textContent")
            kept = page.locator(self.WHY).evaluate_all(self.CUT)
            wide = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator("#orders button:text-is('Less')").click()
            toggles = page.locator("#orders button:text-is('Full reason')").count()
            return before, after, kept, focused, wide, page.locator(self.WHY).evaluate_all(self.CUT), page.locator("#drawer").is_visible(), toggles
        before, after, kept, focused, wide, closed, drawer, toggles = self.page(look, width=390, height=844)
        # The first says nothing of its place, which its tag does (#635), so only the second has a reason to open.
        self.assertEqual((before[1], after[1], kept[1], closed[1]), (True, False, False, True))
        self.assertEqual(toggles, 1)
        self.assertEqual(focused, "Less")
        self.assertTrue(wide)
        self.assertFalse(drawer)  # The reason opens in place, not the job.


class FieldReport(Browser):
    def test_its_words_start_at_the_edge(self):
        # The space that keeps a screen reader from saying "nowJudged" was drawn at the start of the report's first line.
        self.job("Quill Robotics", RESUME)
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES (?, 'Judged 6 postings.')", (store.now(),))
        self.conn.commit()
        shown, read = self.page(lambda page, dialogs: (page.inner_text("#briefing"), page.text_content("#briefing")))
        self.assertRegex(shown, r"^Field report, [^\n]+\nJudged 6 postings\.$")
        self.assertRegex(read, r"\w Judged 6 postings\.$")


class CloseDeadline(Browser):
    """The order to send says how close a deadline has to be to go first, and where that's set (#607), as it's set now."""

    def setUp(self):
        super().setUp()
        self.quill, self.halcyon = self.job("Quill Robotics", RESUME), self.job("Halcyon Instruments", RESUME)

    def test_the_window_and_its_setting_are_named(self):
        # The setting's own names, so a label that moves or changes fails here rather than sending you to nothing.
        section, field = next((section["label"], field["label"]) for section in options.SECTIONS for panel in section["panels"]
                              for field in panel["fields"] if field["id"] == "run.decide_days")
        for days, within in ((5, "5 days"), (1, "1 day")):
            with self.subTest(days=days), mock.patch.object(signals, "decide_days", return_value=days):
                def look(page, dialogs):
                    first = page.locator("#orders .pill:text-is('Send first')").get_attribute("title")
                    self.drawer(page, self.quill, "Overview")
                    # The definitions are folded: the same on every job, and read once (#638).
                    page.locator("#drawer .rank-why summary:text-is('What these mean')").click()
                    return first, page.locator("#drawer .rank-why").inner_text()
                said = f"a deadline within {within} (Settings › {section} › {field}) goes first, then"
                for shown in self.page(look):
                    self.assertIn(said, shown)

    def test_what_the_numbers_mean_is_folded_and_says_the_order_only_on_a_draft_in_line(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', score_reasons = '[\"local +15\"]' WHERE id = ?", (self.halcyon,))
        self.conn.commit()

        def look(page, dialogs):
            said = []
            for job in (self.quill, self.halcyon):
                self.drawer(page, job, "Overview")
                block = page.locator("#drawer .rank-why")
                closed = block.inner_text()
                block.locator("summary").click()
                said.append((closed, block.inner_text()))
            return said
        for (closed, opened), in_line in zip(self.page(look), (True, False), strict=True):
            self.assertNotIn("out of 100", closed)
            self.assertIn("what you asked for in Roles you want, out of 100", opened)
            self.assertNotIn("search.toml", opened)
            self.assertEqual("Of the drafts ready to send" in opened, in_line)

    def test_help_and_the_setting_say_it_too(self):
        text = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("a deadline within 5 days (**Settings › Dashboard › Closing soon within**, `decide_days`) goes first", text)
        hint = next(field["hint"] for section in options.SECTIONS for panel in section["panels"] for field in panel["fields"]
                    if field["id"] == "run.decide_days")
        self.assertIn("a draft ready to send goes first", hint)

    def test_a_dated_draft_outside_the_window_shows_its_date(self):
        # It doesn't lead, and its line says the date, so you can tell the order has seen it.
        on = date.today() + timedelta(days=11)
        self.conn.execute("UPDATE jobs SET description = ? WHERE id = ?",
                          (f"Applications accepted until {on:%B} {on.day}, {on.year}.", self.halcyon))
        self.conn.commit()
        sends = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send"]
        self.assertEqual([o["job_id"] for o in sends], [self.quill, self.halcyon])
        self.assertTrue(sends[1]["detail"].startswith(f"Apply by {on:%b} {on.day}, in 11 days. After Quill Robotics"), sends[1]["detail"])


class LetterOnABlockedResume(Browser):
    """Refresh cover letter on a draft blocked for its resume asks with that first, and the main button stays on the
    resume's fix (#573)."""

    def test_the_question_says_the_resume_blocks_it_first(self):
        job = self.job("Pemberton Labs", RESUME + f"\n- Built {CONFIDENTIAL} tooling.\n", LETTER)
        self.assertEqual(store.get_job(self.conn, job)["status"], "needs_fix")

        def look(page, dialogs):
            self.drawer(page, job)
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.click("#drawer .rewrite-row button:text-is('Refresh cover letter')")
            page.click("#drawer .rewrite-row button:text-is('Refresh resume')")
            self.drawer(page, job, "Overview")
            return dialogs, page.locator("#drawer .job-actions .btn.primary").inner_text()
        dialogs, primary = self.page(look)
        self.assertTrue(dialogs[0].startswith("The resume is blocked, so this draft can't pass until the resume is fixed: "
                                              "Refresh resume or Edit the draft does that."), dialogs[0])
        self.assertIn("doesn't count against the daily run's tries", dialogs[0])
        self.assertTrue(dialogs[1].startswith("Have Claude rewrite this resume"), dialogs[1])
        self.assertEqual(primary, "Refresh resume")


class TitleConfirm(Browser):
    """Confirming a line that gives a title names the title and the record's titles, and saying it as the work, in the
    editor, is offered before it (#580). The choice stays yours."""

    def test_the_question_names_the_title_and_the_records_titles(self):
        job = self.job("Kestrel Controls", RESUME.replace("- Software lead on 3 robot launches.", TITLED, 1))
        self.assertEqual(store.get_job(self.conn, job)["status"], "needs_fix")

        def look(page, dialogs):
            self.drawer(page, job)
            item = page.locator("#drawer .confirm-list li").first
            note = item.locator(".confirm-as-work").inner_text()
            buttons = item.locator(".row button").all_inner_texts()
            item.locator("button:text-is('This line is honest')").click()
            item.locator("button:text-is('Edit the draft')").click()
            page.wait_for_selector("#drawer textarea.draft-edit")
            focused = page.evaluate("document.activeElement.classList.contains('draft-edit')")
            return note, buttons, dialogs, focused
        note, buttons, dialogs, focused = self.page(look)
        self.assertEqual(note, "This line calls you a Firmware lead, a title your record doesn't hold. If you didn't hold "
                               "it, say it as the work you did, not as the title.")
        self.assertEqual(buttons, ["Edit the draft", "This line is honest"])
        self.assertTrue(dialogs[0].startswith(
            "This line calls you a Firmware lead. Your record's titles are Principal Firmware Engineer, Firmware "
            "Engineering Manager, Senior Firmware Engineer and Embedded Software Engineer. Confirm only if you held this "
            "title.\n\nConfirm this line of resume.md as honest, exactly as written?"), dialogs[0])
        self.assertTrue(focused)
        # Cancelled, so nothing was confirmed.
        self.assertEqual(store.get_job(self.conn, job)["status"], "needs_fix")

    def test_a_win_the_record_calls_less_is_asked_about_with_the_records_line(self):
        facts = WORKSPACE / "profile" / "facts.md"
        self.addCleanup(facts.write_bytes, facts.read_bytes())
        facts.write_text(facts.read_text(encoding="utf-8").replace("## Leadership\n", "- Best Paper finalist, ICRA 2024\n\n## Leadership\n", 1), encoding="utf-8")
        job = self.job("Kestrel Controls", RESUME.replace("- Software lead on 3 robot launches.", "- Won the ICRA 2024 Best Paper Award.", 1))
        self.assertEqual(store.get_job(self.conn, job)["status"], "needs_fix")

        def look(page, dialogs):
            self.drawer(page, job)
            item = page.locator("#drawer .confirm-list li").first
            note = item.locator(".confirm-as-work").inner_text()
            buttons = item.locator(".row button").all_inner_texts()
            item.locator("button:text-is('This line is honest')").click()
            return note, buttons, dialogs, page.locator("#drawer .confirm-pointer").all_inner_texts()
        note, buttons, dialogs, pointer = self.page(look)
        self.assertEqual(note, "This line reads as claiming a win, and your record says finalist: “Best Paper finalist, ICRA 2024”. If that's right, "
                               "say so in the line instead.")
        self.assertEqual(buttons, ["Edit the draft", "This line is honest"])
        self.assertTrue(dialogs[0].startswith("Your record says finalist: “Best Paper finalist, ICRA 2024”. Confirm only if this line is true.\n\n"
                                              "Confirm this line of resume.md as honest, exactly as written?"), dialogs[0])
        self.assertEqual(pointer, ["1 line to confirm, below. It's blocked for a win your record doesn't give."])
