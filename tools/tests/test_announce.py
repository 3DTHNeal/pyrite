"""What a screen reader is told when something finishes (customer review round 4): the live fact check as one result
for the whole draft (#578), Save and check, Add round and Interview prep saying their result and putting focus on it
(#577), and a Claude run's end said once, with focus on what it made (#576). One shared region says each
result, and what's worked out again as you type only when it has changed. And the single-letter keys can be turned off
(#581), with the Keys list saying what T does in each case (#565)."""
import json
import re
import threading
import unittest
import unittest.mock as mock
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, LETTER, RESUME, WORKSPACE, Base

from pyrite import daily, options, pipeline, prep, server, store
from test_job_panel import node

assert support  # imported first, for the throwaway workspace

CODE = Path(__file__).resolve().parents[2]
APP = (CODE / "tools" / "pyrite" / "static" / "app.js").read_text(encoding="utf-8")
# A line the assay blocks, for a number and a term the fact bank doesn't hold.
BLOCKED_LINE = "- Ran the team's Kubernetes deployment for 12 services."

# Every polite or assertive region's words as a screen reader would be handed them, each time they change to
# something non-empty, once `window.saidLog` is set to a list.
LISTEN = """() => {
  const regions = () => [...document.querySelectorAll("[aria-live]:not([aria-live=off]), [role=status], [role=alert], [role=log]")];
  new MutationObserver((changes) => {
    if (!window.saidLog) return;
    const touched = new Set();
    for (const change of changes) {
      const node = change.target.nodeType === 3 ? change.target.parentElement : change.target;
      const region = regions().find((r) => r.contains(node));
      if (region) touched.add(region);
    }
    for (const region of touched) {
      const text = region.textContent.replace(/\\s+/g, " ").trim();
      if (text && !region.closest("[hidden]")) window.saidLog.push(text);
    }
  }).observe(document, { subtree: true, childList: true, characterData: true });
}"""


class InTheBrowser(Base):
    """A job of the suite's workspace, and the dashboard on it in Chromium. Skips without Playwright."""

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"announce-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(__import__("shutil").rmtree, self.folder, True)
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        self.cfg = CFG
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
                        mock.patch.object(server, "load_config", side_effect=lambda: self.cfg),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self, status: str = "shortlisted", **kw) -> int:
        job = self.add(status=status, app_folder=self.folder.relative_to(WORKSPACE).as_posix(),
                       company=support.LETTER_ROLE[0], title=support.LETTER_ROLE[1], description="A posting.", **kw)
        self.conn.commit()
        return job

    def drafted(self) -> int:
        """A draft that passed, a resume and a letter, so the editor has both."""
        job = self.job()
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, job)["ok"])
        self.conn.commit()
        return job

    def browse(self, look, address: str, width: int = 1400, height: int = 900):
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
                    page.on("dialog", lambda dialog: dialog.accept())
                    page.add_init_script(f"({LISTEN})()")
                    page.add_init_script(support.COUNT_ASKS)
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/{address}")
                    return look(page)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    @staticmethod
    def open_panel(page, tab: str) -> None:
        page.wait_for_selector("#drawer:not([hidden]) .job-number")
        page.click(f"#drawer [role=tab]:text-is('{tab}')")

    @staticmethod
    def said(page) -> str:
        return page.evaluate("() => document.getElementById('said').textContent")

    @staticmethod
    def focused(page) -> dict:
        return page.evaluate("""() => { const el = document.activeElement;
          return { tag: el.tagName, id: el.id, cls: el.className, text: (el.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 200),
                   label: el.getAttribute("aria-label") || "" }; }""")


class LiveCheck(InTheBrowser):
    """#578: while you type, one region says the whole draft's verdict, each document by name, and only when it
    changes. The two verdict boxes under the editors are no longer live regions of their own."""

    def test_typing_a_blocked_line_is_said_once_and_names_the_resume(self):
        job = self.drafted()

        def look(page):
            self.open_panel(page, "Documents")
            page.click("#job-panel-documents button:text-is('Edit')")
            box = page.locator("#drawer textarea.draft-edit").first
            page.wait_for_selector("#drawer .profile-ok:has-text('Passes the fact check')")
            page.wait_for_timeout(300)
            boxes_live = page.locator("#drawer .draft-edit ~ [aria-live], #drawer .draft-edit ~ [role=status]").count()
            page.evaluate("() => { window.saidLog = []; }")
            box.press("Control+End")
            box.type(f"\n{BLOCKED_LINE}")
            page.wait_for_selector("#drawer .callout.bad:has-text('The assay would block this')")
            page.wait_for_function("() => window.saidLog.length")
            page.wait_for_timeout(800)  # Anything more said after it, such as the letter's pass.
            first = page.evaluate("() => [...window.saidLog]")
            # A change that doesn't change the verdict isn't said again.
            box.type(" ")
            page.wait_for_timeout(1500)
            return boxes_live, first, page.evaluate("() => [...window.saidLog]")

        boxes_live, first, after = self.browse(look, f"#job-{job}")
        self.assertEqual(boxes_live, 0)
        self.assertEqual(len(first), 1, first)
        said = first[0]
        # The whole draft's verdict first, and no "passes" anywhere in it while the draft is blocked (r4 adversarial 4).
        self.assertRegex(said, r"^Blocked: the resume has \d+ problems?\.")
        self.assertIn("12", said)
        self.assertIn("Kubernetes", said)
        self.assertRegex(said, r"[Ll]ine \d+")
        self.assertTrue(said.endswith("The cover letter has no problems."), said)
        self.assertNotIn("pass", said.lower())
        self.assertEqual(after, first)


class CheckSaid(unittest.TestCase):
    """The live check's line, word for word, for each shape of verdict, run in node (r4 adversarial 4)."""

    def say(self, found):
        import json
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node isn't installed")
        start = APP.index("const DRAFT_NAMES")
        end = APP.index("\nfunction draftEditor(")
        plural = APP[APP.index("const plural"):].split("\n", 1)[0]
        code = (f"{plural}\nconst DRAFT_FILES = {{ resume: 'resume.md', letter: 'cover-letter.md' }};\n"
                f"{APP[start:end]}\nconsole.log(draftCheckSaid({json.dumps(found)}));")
        return subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    BLOCK = {"errors": ["Resume has numbers not in the fact bank: 150"], "warnings": [],
             "lines": [{"line": 18, "errors": ["Resume has numbers not in the fact bank: 150"]}]}
    CLEAN = {"errors": [], "warnings": [], "lines": []}

    def test_a_blocked_resume_with_a_clean_letter_never_ends_on_a_pass(self):
        said = self.say({"resume": self.BLOCK, "letter": self.CLEAN})
        self.assertEqual(said, "Blocked: the resume has 1 problem. Line 18: Resume has numbers not in the fact bank: 150. "
                               "The cover letter has no problems.")

    def test_a_blocked_letter_is_said_first(self):
        said = self.say({"resume": self.CLEAN, "letter": {**self.BLOCK, "errors": ["Cover letter x"], "lines": []}})
        self.assertEqual(said, "Blocked: the cover letter has 1 problem. Cover letter x. The resume has no problems.")

    def test_both_blocked_and_both_passing(self):
        self.assertTrue(self.say({"resume": self.BLOCK, "letter": self.BLOCK}).startswith(
            "Blocked: the resume has 1 problem and the cover letter has 1 problem."))
        self.assertEqual(self.say({"resume": self.CLEAN, "letter": {**self.CLEAN, "warnings": ["w", "v"]}}),
                         "Passes: the resume and the cover letter. The cover letter has 2 things worth a look.")
        self.assertEqual(self.say({"resume": self.CLEAN}), "Passes: the resume.")


class SaveAndCheck(InTheBrowser):
    """#577: Save and check puts focus on the verdict and says it in one line."""

    def save(self, line: str | None):
        job = self.drafted()

        def look(page):
            self.open_panel(page, "Documents")
            page.click("#job-panel-documents button:text-is('Edit')")
            box = page.locator("#drawer textarea.draft-edit").first
            if line:
                box.press("Control+End")
                box.type(f"\n{line}")
            page.click("#drawer button:text-is('Save and check')")
            page.wait_for_function("() => document.activeElement && document.activeElement.classList.contains('verdict')", timeout=15000)
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Saved.')")
            # From the save on: a check the editor asked for just before may be said with it, ahead of it.
            return self.focused(page), "Saved." + self.said(page).partition("Saved.")[2]
        return self.browse(look, f"#job-{job}")

    def test_a_blocked_save_focuses_the_block_and_counts_its_lines(self):
        focused, said = self.save(BLOCKED_LINE)
        self.assertIn("The assay blocked this draft", focused["text"])
        # What for is in the box, which has focus (#686).
        self.assertIn("12", focused["text"])
        self.assertEqual(said, "Saved. 1 line is blocked.")

    def test_a_passing_save_focuses_the_pass(self):
        focused, said = self.save(None)
        self.assertIn("The assay passed this draft", focused["text"])
        self.assertTrue(said.startswith("Saved. It passes now"), said)


class AddRound(InTheBrowser):
    """#577: Add round says the round was added and puts focus on it, and an empty day says so in the picker's own
    terms, with focus on the day."""

    def test_an_empty_day_then_a_round(self):
        job = self.job("interviewing", applied_at=store.now())
        day = (date.today() + timedelta(days=3)).isoformat()

        def look(page):
            self.open_panel(page, "Overview")
            page.click("#drawer details.add-round summary")
            page.click("#drawer button:text-is('Add round')")
            page.wait_for_function("() => document.querySelector('#drawer .add-round .error').textContent")
            error = page.text_content("#drawer .add-round .error")
            empty = self.focused(page)
            page.fill("#drawer input[aria-label=\"Round's day\"]", day)
            kind = page.evaluate("() => document.querySelector('#drawer .add-round select').selectedOptions[0].text")
            page.click("#drawer button:text-is('Add round')")
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('li.round')")
            page.wait_for_function("() => document.getElementById('said').textContent")
            return error, empty, self.focused(page), self.said(page), kind

        error, empty, added, said, kind = self.browse(look, f"#job-{job}")
        self.assertIn("Pick the round's day first", error)
        self.assertNotIn("YYYY", error)
        self.assertEqual(empty["label"], "Round's day")
        self.assertEqual(added["tag"], "LI")
        self.assertTrue(said.startswith("Round added:"), said)
        self.assertIn(kind, said)
        self.assertIn(kind, added["text"])


class PrepWritten(InTheBrowser):
    """#577: when an interview prep brief is written, it's said, and focus goes to the brief."""

    def test_the_brief_written_is_said_and_focused(self):
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        job = self.job("interviewing", applied_at=store.now())
        store.log_event(self.conn, job, prep.STARTED, "Writing")
        self.conn.commit()

        def look(page):
            self.open_panel(page, "Documents")
            page.wait_for_selector("#drawer #prep-brief:has-text('Claude is writing your interview prep')")
            page.focus("#job-tab-documents")
            (self.folder / prep.BRIEF).write_text(support.BRIEF, encoding="utf-8")
            store.log_event(self.conn, job, prep.DONE, "Wrote the brief.")
            self.conn.commit()
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Interview prep brief written')",
                                   timeout=20000)
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('#prep-brief summary')")
            return self.said(page), self.focused(page)

        said, focused = self.browse(look, f"#job-{job}")
        self.assertIn(support.LETTER_ROLE[0], said)
        self.assertIn("Interview prep brief", focused["text"])


class PrepFromInterviewing(InTheBrowser):
    """r4 QA 1: Write the brief on the Interviewing page says it started and keeps focus on the note where the button
    was, and when the brief is written, says so and puts focus on Read the brief, there on the page."""

    def test_with_no_resume_in_its_folder_the_button_is_off_and_says_why(self):
        self.job("interviewing", applied_at=store.now(), next_action="Phone screen",
                 next_action_date=(date.today() + timedelta(days=2)).isoformat())

        def look(page):
            button = page.wait_for_selector("button:text-is('Write the brief')")
            return button.is_disabled(), page.inner_text(".interviewing-why"), page.locator(".pill.warn:text-is('No brief yet')").count()
        self.assertEqual(self.browse(look, "#pipeline/interviewing"),
                         (True, "This job has no application folder with a resume, so there's nothing to prepare from.", 0))

    def test_the_start_and_the_end_are_said_with_focus_kept_on_the_page(self):
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        job = self.job("interviewing", applied_at=store.now(), next_action="Phone screen",
                       next_action_date=(date.today() + timedelta(days=2)).isoformat())

        def started(conn, job_id):
            store.log_event(conn, job_id, prep.STARTED, "Writing")
            conn.commit()

        def look(page):
            page.wait_for_selector("button:text-is('Write the brief')")
            page.focus("button:text-is('Write the brief')")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('.interviewing-writing')",
                                   timeout=10000)
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Claude is writing')")
            began = self.said(page)
            (self.folder / prep.BRIEF).write_text(support.BRIEF, encoding="utf-8")
            store.log_event(self.conn, job, prep.DONE, "Wrote the brief.")
            self.conn.commit()
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Interview prep brief written')",
                                   timeout=20000)
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('.interviewing-read')",
                                   timeout=10000)
            return began, self.said(page), self.focused(page)

        with mock.patch.object(prep, "start", side_effect=started):
            began, said, focused = self.browse(look, "#pipeline/interviewing")
        self.assertIn("Claude is writing the brief", began)
        self.assertIn("Read the brief is here", said)
        self.assertNotIn("Documents", said)
        self.assertEqual(focused["text"], "Read the brief")


class OfferSaves(InTheBrowser):
    """Saving on the Offer page turned the boxes into what was saved without a word, and left the keyboard on another
    part's Save, where Enter would press it (#707)."""

    def test_terms_and_notes_say_theyre_saved_and_keep_the_keyboard(self):
        self.add(source_id="first", status="offer", company="Alder Motion", title="Firmware Engineer")
        job = self.job("offer")

        def look(page):
            card = page.locator(f".offer-card[data-offer='{job}']")
            card.wait_for()
            support.settled(page)
            found = []
            for box, value, save, part in (("input[aria-label^='Base pay from']", "158,000", "Save terms", "terms"),
                                           ("textarea[aria-label^='Your notes on the offer']", "Four day week.", "Save notes", "notes")):
                card.locator(box).fill(value)
                card.get_by_role("button", name=save).focus()
                page.evaluate("() => { window.saidLog = []; }")
                page.keyboard.press("Enter")
                card.locator(f"[data-open={part}]").wait_for()
                support.settled(page)
                page.wait_for_timeout(200)  # What's said is, 150 ms after what it's about.
                found.append(page.evaluate("""() => [window.saidLog, document.activeElement.dataset.open || document.activeElement.textContent,
                  document.activeElement.closest(".offer-card")?.dataset.offer]"""))
            return found
        self.assertEqual(self.browse(look, "#pipeline/offer"), [[["Terms saved."], "terms", str(job)], [["Notes saved."], "notes", str(job)]])

    def test_a_save_drawn_again_while_its_out_keeps_the_keyboard_on_its_part(self):
        # Focus was on the new Save, which wasn't the one pressed, so it went to another part's (#930).
        self.add(source_id="first", status="offer", company="Alder Motion", title="Firmware Engineer")
        job = self.job("offer")

        def look(page):
            card = page.locator(f".offer-card[data-offer='{job}']")
            card.wait_for()
            support.settled(page)
            found = []
            for box, value, save, part in (("input[aria-label^='Base pay from']", "158,000", "Save terms", "terms"),
                                           ("textarea[aria-label^='Your notes on the offer']", "Four day week.", "Save notes", "notes")):
                held = support.Held(page, "**/action")
                card.locator(box).fill(value)
                card.get_by_role("button", name=save).focus()
                page.keyboard.press("Enter")
                held.out()
                page.evaluate("() => renderStage()")
                held.go()
                card.locator(f"[data-open={part}]").wait_for()
                support.settled(page)
                found.append(page.evaluate("""() => [document.activeElement.dataset.open || document.activeElement.textContent,
                  document.activeElement.closest(".offer-card")?.dataset.offer]"""))
            return found
        self.assertEqual(self.browse(look, "#pipeline/offer"), [["terms", str(job)], ["notes", str(job)]])

    def test_a_button_off_the_page_you_went_on_to_keeps_the_keyboard(self):
        job = self.job("offer")

        def look(page):
            card = page.locator(f".offer-card[data-offer='{job}']")
            card.wait_for()
            support.settled(page)
            card.locator("input[aria-label^='Base pay from']").fill("158,000")
            held = support.Held(page, "**/api/state")
            card.get_by_role("button", name="Save terms").focus()
            page.keyboard.press("Enter")
            held.out()
            page.focus(".rail-nav button[data-tab='pipeline']")
            held.go()
            page.wait_for_function("() => document.getElementById('said').textContent === 'Terms saved.'")
            return page.evaluate("() => document.activeElement.dataset.tab")
        self.assertEqual(self.browse(look, "#pipeline/offer"), "pipeline")

    def test_a_box_you_went_on_to_while_it_saved_keeps_the_keyboard(self):
        job = self.job("offer")

        def look(page):
            held = []
            page.route("**/action", lambda route: held.append(route))
            card = page.locator(f".offer-card[data-offer='{job}']")
            card.wait_for()
            card.locator("input[aria-label^='Base pay from']").fill("158,000")
            card.get_by_role("button", name="Save terms").click()
            card.locator("textarea[aria-label^='Your notes on the offer']").focus()
            page.keyboard.type("Four")
            held[0].continue_()
            # The page isn't drawn again under what you're typing, so what says it's saved is the announcement.
            page.wait_for_function("() => document.getElementById('said').textContent === 'Terms saved.'")
            return page.evaluate("() => [document.activeElement.tagName, document.activeElement.value]")
        self.assertEqual(self.browse(look, "#pipeline/offer"), ["TEXTAREA", "Four"])


class UndoPass(InTheBrowser):
    """r4 QA 2: Undo after P puts the open panel back as it was, says so, and keeps focus in the panel."""

    def test_undo_redraws_the_panel_and_says_so(self):
        job = self.job("new")
        store.set_status(self.conn, job, "shortlisted", "Picked")
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.keyboard.press("p")
            page.wait_for_selector("#toast:not([hidden]) button:text-is('Undo')")
            page.wait_for_selector("#drawer :text('Undo pass')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Undone')")
            page.wait_for_function("() => !document.querySelector('#drawer').textContent.includes('Undo pass')")
            return self.said(page), self.focused(page), page.locator("#drawer").inner_text()

        said, focused, panel = self.browse(look, f"#job-{job}")
        self.assertEqual(store.get_job(self.conn, job)["status"], "shortlisted")
        self.assertIn("Passed on", said)
        self.assertEqual(focused["tag"], "H2")
        self.assertIn("Being tailored", panel)


class SettingsSave(InTheBrowser):
    """r4 QA 3: saving a Settings panel by keyboard keeps focus on what it says, and says only that it saved."""

    def test_focus_stays_and_nothing_else_is_read_again(self):
        toml = WORKSPACE / "profile" / "search.toml"
        self.addCleanup(toml.write_bytes, toml.read_bytes())

        def look(page):
            page.wait_for_selector("label:has-text('Single-letter keys') input")
            page.wait_for_timeout(1500)  # The connection checks and the estimate are drawn by now.
            page.focus("label:has-text('Single-letter keys') input")
            page.keyboard.press("Space")
            page.evaluate("() => { window.saidLog = []; }")
            page.keyboard.press("Tab")
            page.keyboard.press("Enter")
            page.wait_for_function("() => [...document.querySelectorAll('.part-status')].some((el) => el.textContent === 'Saved')")
            page.wait_for_timeout(2000)
            return self.focused(page), page.evaluate("() => [...window.saidLog]")

        focused, said = self.browse(look, "#settings/dashboard")
        self.assertEqual(focused["text"], "Saved", focused)
        self.assertEqual([text for text in said if text not in ("Saving…", "Saved")], [], said)


class RefreshEnds(InTheBrowser):
    """r4 QA 13: a rewrite's end is said, what it did included, as the other runs' ends are."""

    def test_a_letter_refresh_ending_is_said(self):
        from pyrite import refresh
        job = self.drafted()
        store.log_event(self.conn, job, refresh.KINDS[refresh.LETTER_KIND].started, "")
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.wait_for_timeout(500)
            store.log_event(self.conn, job, refresh.DONE, "Claude left the cover letter as it was.")
            self.conn.commit()
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Refresh cover letter')",
                                   timeout=20000)
            return self.said(page)

        said = self.browse(look, f"#job-{job}")
        self.assertIn("finished. Claude left the cover letter as it was.", said)
        from pyrite import words
        self.assertNotIn("kept", words.event_name(refresh.DONE))


class RunEnds(InTheBrowser):
    """#576: a run's end is said once, with what it made, and focus goes to the field report, not to whatever item
    took the Judge item's place."""

    def running(self, kind: str) -> int:
        ts = store.now()
        task = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, detail) VALUES (?, ?, ?, 'Judging')",
                                 (kind, ts, ts)).lastrowid
        self.conn.commit()
        return task

    def finish(self, task: int, detail: str) -> None:
        ts = store.now()
        self.conn.execute("UPDATE tasks SET finished_at = ?, updated_at = ?, ok = 1, detail = ? WHERE id = ?", (ts, ts, detail, task))
        self.conn.commit()

    def test_a_claude_run_ending_is_said_and_focus_goes_to_the_field_report(self):
        self.job("new")
        task = self.running("claude")
        body = "Judged 1 new posting: 1 strong, 0 good, 0 a stretch and 0 skipped. 1 resume is ready: Acme."

        def look(page):
            page.wait_for_selector("#orders li[data-key^='Judge|'] .order")
            page.focus("#orders li[data-key^='Judge|'] .order")
            page.evaluate("() => { window.saidLog = []; }")
            self.finish(task, body)
            daily.save_briefing(self.conn, body, {}, None, said="judged 1 posting, 1 draft ready")
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Claude run finished')", timeout=20000)
            page.wait_for_timeout(5500)  # The next look, which mustn't say it again.
            return self.said(page), self.focused(page), page.evaluate("() => window.saidLog.filter((s) => s.includes('finished'))")

        said, focused, log = self.browse(look, "#todo")
        self.assertEqual(said, "Claude run finished: judged 1 posting, 1 draft ready. The field report is on To do.")
        self.assertEqual(focused["id"], "briefing")
        self.assertEqual(len(log), 1, log)

    def judged(self, name: str, status: str, at: str | None = None) -> int:
        """A draft the batch wrote, checked just now."""
        job = self.add(status=status, source_id=name, company=name, title="Firmware Engineer", description="A posting.")
        errors = [] if status == "ready" else ["Resume has numbers not in the fact bank: 77"]
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?",
                          (json.dumps({"ok": not errors, "errors": errors, "warnings": [], "checked_at": at or store.now()}), job))
        self.conn.commit()
        return job

    USED = " Used 2 Claude calls, under a minute, about 8k tokens; in the last 7 days, 3 Claude calls."

    def batch(self, drafts: dict[str, str], detail: str, address: str, before=lambda page: None) -> tuple[str, dict, str]:
        """A Tailoring batch that ends having left those drafts at those stages: what was said, what has focus, the toast."""
        waiting = self.job("shortlisted")
        self.judged("Long Ready", "ready", "2026-01-02T08:00:00+00:00")
        task = self.running("tailor")

        def look(page):
            page.wait_for_function("() => state && state.tasks && state.tasks.tailor")
            before(page)
            for name, status in drafts.items():
                self.judged(name, status)
            self.conn.execute("DELETE FROM jobs WHERE id = ?", (waiting,))
            self.finish(task, detail + self.USED)
            page.wait_for_function("() => document.getElementById('said').textContent", timeout=20000)
            page.wait_for_timeout(200)
            return self.said(page), self.focused(page), page.locator("#toast").inner_text()
        return self.browse(look, address)

    def test_a_tailoring_batch_ending_on_the_pipeline_focuses_ready_to_send(self):
        said, focused, toast = self.batch({"Acme Robotics": "ready"}, "Tailored 1 of 1 waiting draft: 1 ready.", "#pipeline",
                                          lambda page: page.evaluate("() => document.activeElement.blur()"))
        self.assertEqual((said, toast), ("Acme Robotics is ready to send.",) * 2)
        self.assertIn("Ready to send", focused["text"])

    def test_on_being_tailored_the_way_on_is_there_and_has_focus(self):
        # The page emptied to "Nothing is waiting to be written", and nothing said the draft was ready (#684).
        said, focused, _toast = self.batch({"Acme Robotics": "ready"}, "Tailored 1 of 1 waiting draft: 1 ready.", "#pipeline/tailoring")
        self.assertEqual(said, "Acme Robotics is ready to send.")
        self.assertEqual((focused["tag"], focused["text"]), ("BUTTON", "Ready to send"))


class BatchSaid(unittest.TestCase):
    """What a tailoring batch made, in the drafts' own terms and with no usage figures (#684)."""
    START = "2026-01-05T09:00:00+00:00"
    DETAIL = "Tailored {} of {} waiting drafts: as counted. Used 5 Claude calls, 40k tokens."

    def said(self, drafts, made=None, of=None):
        jobs = [{"company": name, "status": status, "check_result": {"checked_at": at}} for name, status, at in drafts]
        count = len(drafts) if made is None else made
        task = {"started_at": self.START, "detail": self.DETAIL.format(count, count if of is None else of)}
        return node(["plural", "toDate", "batchSaid"], f"((batch) => batch)(batchSaid({json.dumps(task)}, {json.dumps(jobs)}))")

    def test_each_mix(self):
        during, before = "2026-01-05T09:05:00+00:00", "2026-01-05T08:00:00+00:00"
        ready = [(f"R{n}", "ready", during) for n in range(3)]
        blocked = [(f"B{n}", "needs_fix", during) for n in range(2)]
        for drafts, rest, said in (
            (ready[:1], {}, "R0 is ready to send."),
            (blocked[:1], {}, "B0's draft is blocked by the fact check."),
            (ready, {}, "3 drafts are ready to send."),
            (ready + blocked[:1], {}, "3 drafts are ready to send, 1 is blocked."),
            (ready[:1] + blocked, {}, "1 draft is ready to send, 2 are blocked."),
            (blocked, {}, "2 drafts are blocked by the fact check."),
            # A draft from before the batch isn't its own.
            ([*ready[:1], ("Old", "ready", before)], {"made": 1}, "R0 is ready to send."),
            # What it didn't get to, or Claude failed on, isn't left out.
            (ready[:1], {"of": 3}, "R0 is ready to send. 2 drafts weren't written; Sources says why."),
            (ready[:1], {"of": 2}, "R0 is ready to send. 1 draft wasn't written; Sources says why."),
            # None written: the run's own words.
            ([("Old", "ready", before)], {"made": 0}, ""),
            ([], {}, ""),
        ):
            with self.subTest(drafts=drafts, rest=rest):
                self.assertEqual(self.said(drafts, **rest), said)


class Headline(unittest.TestCase):
    """The field report's result in one short line, for the run's end to say (#576). Phrase family: each part only
    when it's there."""

    def test_each_part_only_when_there(self):
        cases = [
            ((6, 3, 1, 0, ""), "judged 6 postings, 3 drafts ready, 1 blocked by the assay"),
            ((1, 1, 0, 0, ""), "judged 1 posting, 1 draft ready"),
            ((0, 0, 2, 0, ""), "2 drafts blocked by the assay"),
            ((0, 0, 0, 1, ""), "1 draft not written, since Claude failed"),
            ((4, 0, 0, 0, ""), "judged 4 postings, no drafts written"),
            ((0, 0, 0, 0, ""), "nothing new to judge or tailor"),
            ((2, 1, 0, 0, "Stopped at 20 Claude calls, your limit a run"),
             "Stopped at 20 Claude calls, your limit a run; judged 2 postings, 1 draft ready"),
        ]
        for args, said in cases:
            with self.subTest(args=args):
                self.assertEqual(daily.headline(*args), said)



class HeadlineKept(Base):
    def test_the_dashboards_state_has_the_reports_headline(self):
        conn = self.conn
        daily.save_briefing(conn, "Judged 1 new posting.", {}, None, said="judged 1 posting, no drafts written")
        self.assertEqual(server.build_state(conn, CFG)["briefing"]["said"], "judged 1 posting, no drafts written")
        # One from before it was kept says none, and the page says only that the run finished.
        conn.execute("INSERT INTO briefings (ts, body) VALUES (?, ?)", (store.now(), "Old report."))
        conn.commit()
        self.assertIsNone(server.build_state(conn, CFG)["briefing"].get("said"))


class LetterKeys(InTheBrowser):
    """#581: Settings › Dashboard › Single-letter keys, on by default. Off, P in a job's panel does nothing, and no
    button says it has a letter."""

    def press_p(self, on: bool):
        self.cfg = {**CFG, "dashboard": {**CFG.get("dashboard", {}), "letter_keys": on}}
        job = self.job("new")

        def look(page):
            self.open_panel(page, "Overview")
            shortcut = page.get_attribute("#drawer .job-actions button:text-is('Pass')", "aria-keyshortcuts")
            page.focus("#drawer [role=tab]:text-is('Overview')")
            page.keyboard.press("p")
            page.wait_for_timeout(1200)
            return shortcut
        shortcut = self.browse(look, f"#job-{job}")
        status = self.conn.execute("SELECT status FROM jobs WHERE id = ?", (job,)).fetchone()[0]
        return shortcut, status

    def test_off_p_does_nothing(self):
        self.assertEqual(self.press_p(False), (None, "new"))

    def test_on_p_passes(self):
        self.assertEqual(self.press_p(True), ("P", "passed"))

    def test_the_setting_is_on_by_default(self):
        field = next(f for section in options.SECTIONS if section["id"] == "dashboard" for panel in section["panels"]
                     for f in panel["fields"] if f["id"] == "dashboard.letter_keys")
        self.assertIs(field["default"], True)
        self.assertEqual(field["kind"], "switch")
        self.assertTrue(server.build_state(self.conn, CFG)["letter_keys"])
        self.assertFalse(server.build_state(self.conn, {**CFG, "dashboard": {"letter_keys": False}})["letter_keys"])


class KeysList(unittest.TestCase):
    """#565 and #581: the Keys list, which ? shows from docs/dashboard.md, names each button T stands for, says T never
    spends a Claude call, and says how the letters go with a screen reader and where to turn them off."""

    def keys(self) -> str:
        page = (CODE / "docs" / "dashboard.md").read_text(encoding="utf-8")
        return page.split("\n## Keys\n", 1)[1].split("\n## ", 1)[0]

    def test_t_names_every_button_it_stands_for(self):
        labels = set(re.findall(r'triageButton\("([^"]+)", "tailor_next", "[^"]*", "T"\)', APP))
        labels |= set(re.findall(r'"([^"]+)"', re.search(r"const tailorFirstLabel = (.*);", APP)[1]))
        self.assertEqual(labels - {"dealbreaker", "expired", "scam"},
                         {"Tailor a resume next", "Tailor this one first", "Tailor it anyway", "Retry on the next run"})
        row = next(line for line in self.keys().splitlines() if line.startswith("| **T**"))
        for label in labels - {"dealbreaker", "expired", "scam"}:
            self.assertIn(f"**{label}**", row)
        self.assertIn("never spends a Claude call", row)

    def test_numbers_and_their_words_are_read_apart(self):
        """r4 QA 10: "1 ready to send" and "Upcoming 2", not "1ready to send" and "Upcoming2"."""
        self.assertIn('h("b", {}, value), " ", label)', APP)
        self.assertIn('group.kind, " ", h("span", { class: "group-count" }', APP)

    def test_previous_and_next_name_their_letters_only_while_on(self):
        """r4 QA 11: with the letters off, no button says it has one, Previous and Next included."""
        nav = APP[APP.index("function navBar("):]
        nav = nav[:nav.index("\n}\n")]
        self.assertNotIn('title: "Shortcut: K"', nav)
        self.assertNotIn('title: "Shortcut: J"', nav)
        self.assertEqual(nav.count('letterKeys() ? "Shortcut: '), 2)

    def test_it_says_how_to_turn_the_letters_off(self):
        said = self.keys()
        self.assertIn("screen reader", said)
        self.assertIn("Settings › Dashboard", said)
        self.assertIn("Single-letter keys", said)


if __name__ == "__main__":
    unittest.main()
