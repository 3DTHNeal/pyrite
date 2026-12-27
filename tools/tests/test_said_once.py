"""What the page says when something won't open or can't be drawn: a job that can't be read says why wherever you opened
it from, once (#811), notes that aren't UTF-8 are shown and marked, an error in the drawing isn't called a server that's
gone (#850), and a profile file that can't be read leaves the way to Put back open (#767). In Chromium, on the suite's
workspace. Skips without Playwright."""
import json
import unittest

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.
from support import WORKSPACE

import test_announce

assert support

WHY = "applications/ternbase/posting.md can't be read, since it isn't saved as UTF-8 text."
NO_ANSWER = "Pyrite didn't answer."
# What sends something typed and saves nothing.
ASKS = ("/api/settings/dealbreakers/preview", "/api/profile/draft", "/api/profile/import-resume", "/api/profile/backup/there", "/api/gaps/chat")
UNSURE = "Pyrite didn't answer, so this may not be saved. Look again once it's back."
# The page has drawn what the server has, not the copy it keeps.
DRAWN = "() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked"


class OpeningAJob(test_announce.InTheBrowser):
    def toasts(self, page):
        return [said for said in page.evaluate("() => window.saidLog") if said in (WHY, NO_ANSWER) or "no job" in said]

    def fails(self, page, job, how=None):
        """The job's page answers with an error, as for a file in its folder that can't be read, or not at all."""
        page.route(f"**/api/job/{job}", how or (lambda route: route.fulfill(status=500, content_type="application/json", body=json.dumps({"error": WHY}))))
        page.evaluate("() => { window.saidLog = []; }")

    def said_once(self, page, words=WHY):
        page.wait_for_function("(words) => !document.getElementById('toast').hidden && document.getElementById('toast').textContent === words", arg=words)
        support.settled(page)
        self.assertEqual(self.toasts(page), [words])
        self.assertTrue(page.is_hidden("#drawer"))

    def test_from_the_to_do_list(self):
        job = self.drafted()

        def look(page):
            page.wait_for_function(DRAWN)
            self.fails(page, job)
            page.locator(".order").filter(has_text=support.LETTER_ROLE[0]).first.click()
            self.said_once(page)
        self.browse(look, "#todo")

    def test_from_a_card_on_the_board(self):
        job = self.job()

        def look(page):
            page.wait_for_function(DRAWN)
            self.fails(page, job)
            page.click(f"button.card[data-id='{job}']")
            self.said_once(page)
        self.browse(look, "#pipeline")

    def test_from_its_address(self):
        job = self.job()

        def look(page):
            page.wait_for_function(DRAWN)
            self.fails(page, job)
            page.evaluate("(job) => { location.hash = `#job-${job}`; }", job)
            self.said_once(page)
        self.browse(look, "#radar")

    def test_with_no_answer_it_says_the_server_is_gone(self):
        job = self.job()

        def look(page):
            page.wait_for_function(DRAWN)
            self.fails(page, job, lambda route: route.abort())
            page.click(f"button.card[data-id='{job}']")
            self.said_once(page, NO_ANSWER)
        self.browse(look, "#pipeline")

    def test_a_save_with_no_answer_says_it_may_not_be_saved(self):
        # #938: "Failed to fetch" said nothing of whether it had been.
        job = self.job()

        def look(page):
            page.wait_for_function(DRAWN)
            page.evaluate("(job) => openJob(job)", job)
            page.wait_for_selector("#drawer h2")
            said = {}
            page.route("**/api/**", lambda route: route.abort())
            for path, body in (("/api/settings", {}), *((path, {}) for path in ASKS), ("/api/settings", None)):
                said[path, body is None] = page.evaluate("([path, body]) => api(path, body || undefined).catch((err) => [err.message, err.status])", [path, body])
            page.evaluate("(job) => tryAct(job, { action: 'undo' })", job)
            return said, page.inner_text("#refresh-error")
        said, panel = self.browse(look, "#pipeline")
        self.assertEqual(said, {("/api/settings", False): [UNSURE, None], **{(path, False): [NO_ANSWER, None] for path in ASKS},
                                ("/api/settings", True): [NO_ANSWER, None]})
        self.assertEqual(panel.split("\n", 1)[0], "No answer")
        self.assertIn(UNSURE, panel)

    def test_a_job_thats_gone_is_still_said_by_its_address_alone(self):
        def look(page):
            page.wait_for_function(DRAWN)
            page.evaluate("() => { window.saidLog = []; location.hash = '#job-987654'; }")
            page.wait_for_function("() => document.getElementById('toast').textContent.startsWith(\"There's no job 987654 here\")")
            support.settled(page)
            self.assertEqual(len(self.toasts(page)), 1, self.toasts(page))
        self.browse(look, "#radar")


class NotesThatDontRead(test_announce.InTheBrowser):
    def test_they_open_marked(self):
        job = self.drafted()
        (self.folder / "notes.md").write_bytes(b"Led the bench work \x96 for Ternbase.\n")

        def look(page):
            page.wait_for_function(DRAWN)
            page.evaluate("(job) => openJob(job)", job)
            self.open_panel(page, "Documents")
            page.wait_for_selector("#drawer .notes-unread")
            self.assertIn("notes.md can't be read, since it isn't saved as UTF-8 text", page.inner_text("#drawer .notes-unread"))
            self.assertIn("Led the bench work \ufffd for Ternbase.", page.locator("#drawer details", has=page.locator(".notes-unread")).inner_text())
        self.browse(look, "")


class DrawingThePage(test_announce.InTheBrowser):
    def test_an_error_in_the_drawing_isnt_a_server_thats_gone(self):
        self.job()

        def look(page):
            page.wait_for_function(DRAWN)
            said = "() => document.getElementById('status-text').textContent"
            page.evaluate("() => { window.drawn = render; render = () => { throw new TypeError('x is undefined'); }; return refresh(); }")
            text = page.evaluate(said)
            self.assertIn("The page couldn't be drawn", text)
            self.assertNotIn("didn't answer", text)
            page.evaluate("() => { render = window.drawn; return refresh(); }")
            self.assertNotIn("couldn't be drawn", page.evaluate(said))
            page.route("**/api/state", lambda route: route.abort())
            page.evaluate("() => refresh()")
            self.assertEqual(page.evaluate(said), NO_ANSWER)
        self.browse(look, "#radar")


class ProfileWithAFileUnread(test_announce.InTheBrowser):
    def test_the_to_do_item_leads_to_what_to_do_and_workspace_still_opens(self):
        facts = WORKSPACE / "profile" / "facts.md"
        self.addCleanup(facts.write_bytes, facts.read_bytes())
        facts.write_bytes(facts.read_bytes() + b"\x96\n")

        def look(page):
            page.on("pageerror", lambda err: broke.append(str(err)))
            page.wait_for_function(DRAWN)
            page.locator(".order", has_text="profile/facts.md can't be read").first.click()
            page.wait_for_selector(".profile-needs")
            for look_saved in ("", "new"):
                page.evaluate("(saved) => { localStorage.setItem('pyrite-look', saved); location.hash = '#profile'; }", look_saved)
                page.reload()
                page.wait_for_selector(".profile-needs :text(\"profile/facts.md can't be read, since it isn't saved as UTF-8 text.\")")
                self.assertIn("Save it as UTF-8", page.inner_text(".profile-needs"))
                page.evaluate("() => { location.hash = '#profile/workspace'; }")
                page.wait_for_selector("#profile-view :text('Put back copies the database as it is first')")
                self.assertEqual(page.inner_text("#profile-error"), "")
        broke = []
        self.browse(look, "#todo")
        self.assertEqual(broke, [])


if __name__ == "__main__":
    unittest.main()
