"""Gaps to answer as you'd use it: one list with a chip for each size, one or many sized at once, and the chat with your
agent beside it, whose proposals go through the same save (#856, #857)."""
import re
import shutil
import threading
import unittest.mock as mock
from pathlib import Path

import support  # First, since it points Pyrite at a throwaway workspace.

from pyrite import claude_code, gapchat, gaps, server, store, workspace
from test_gap_chat import FACT, SAID, reply
from test_gaps import Workspace
from test_typed_text import CLOSING
from test_while_saving import Held

LINE = "Simulation of drive, battery and wheel slip in Python, compared against 60 logged runs"
WHERE = "#profile/gaps"


class Page(support.OnThePage, Workspace):
    def setUp(self):
        super().setUp()
        # on_page opens the database beside the workspace's folders.
        self.conn.close()
        shutil.copy(store.DB_PATH, self.root / "t.db")
        patchers = [mock.patch.object(store, "DB_PATH", self.root / "t.db"), mock.patch.object(server, "IS_EXAMPLE", False),
                    mock.patch.object(claude_code, "require_ready", return_value="claude"),
                    mock.patch.object(claude_code, "ask", side_effect=self.answer)]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.conn = store.connect()
        self.answers: list = []  # What the agent says next, oldest first. An exception is raised.
        self.prompts: list[str] = []

    def answer(self, conn, job_id, kind, cmd, text, *rest, **more):
        self.prompts.append(text)
        said = self.answers.pop(0)
        if callable(said):
            said = said()
        if isinstance(said, Exception):
            raise said
        return claude_code.Answer(said)

    def look(self, act, accept=True):
        def opened(page, dialogs):
            page.set_default_timeout(8000)  # A page that stops answering says so soon.
            page.wait_for_selector(".chip-row")
            return act(page, dialogs)
        return self.on_page(opened, WHERE, accept=accept)

    @staticmethod
    def chips(page):
        return {chip.get_attribute("data-size"): chip.locator(".chip-count").inner_text() for chip in page.locator(".chip[data-size]").all()}

    @staticmethod
    def rows(page):
        return page.locator(".gap-row h3").all_inner_texts()

    @staticmethod
    def row(page, label):
        return page.locator(f".gap-row[aria-label='{label}']")

    @staticmethod
    def save_it(page):
        with page.expect_response(lambda response: response.url.endswith("/api/profile") and response.request.method == "POST"):
            page.locator(".profile-foot .btn.primary").click()
        page.wait_for_selector(".profile-dirty:has-text('No changes')")

    def saved(self):
        return {row["id"]: row for row in gaps.answers()}

    @staticmethod
    def label(gap_id):
        return next(g["label"] for g in gaps.view()["groups"] if g["id"] == gap_id)


class ByHand(Page):
    def test_new_gaps_wait_in_triage_and_the_rare_ones_behind_a_button(self):
        def act(page, dialogs):
            first = self.chips(page), self.rows(page)
            page.click(".gap-once")
            return *first, self.rows(page)

        chips, rows, more = self.look(act)
        self.assertEqual(chips, {"triage": "2", "no": "1"})
        self.assertEqual(sorted(rows), sorted([self.label("rust"), self.label("team-size")]))
        self.assertEqual(set(more) - set(rows), {self.label("travel")})

    def test_a_size_with_a_fact_and_a_note_is_saved_and_moves_to_its_chip(self):
        rust = self.label("rust")

        def act(page, dialogs):
            row = self.row(page, rust)
            row.locator("select").select_option("partial")
            row.locator("select").nth(1).select_option("new")
            row.get_by_label("What you did").fill("Wrote a CAN driver in Rust for the test bench")
            row.locator("select").nth(2).select_option("Robotics and firmware")
            row.get_by_label("What's still missing").fill("Nothing shipped")
            self.save_it(page)
            chips = self.chips(page)
            page.click(".chip[data-size=partial]")
            return chips, self.rows(page), page.inner_text(".gap-kept")

        chips, rows, kept = self.look(act)
        self.assertEqual(chips, {"triage": "1", "partial": "1", "no": "1"})
        self.assertEqual(rows, [rust])
        self.assertIn("Wrote a CAN driver in Rust for the test bench", kept)
        self.assertIn("Nothing shipped", kept)
        self.assertIn("- Wrote a CAN driver in Rust for the test bench", self.facts())
        self.assertEqual(self.saved()["rust"]["answer"], "partial")

    def test_a_gap_sized_while_another_saves_waits_and_the_first_is_recorded_once(self):
        rust, team = self.label("rust"), self.label("team-size")
        recorded = []
        real = gaps.record

        def record(conn, found, wanted, after):
            recorded.append([answer["id"] for answer in wanted])
            return real(conn, found, wanted, after)

        def act(page, dialogs):
            held = Held(page, "**/api/profile")
            self.row(page, rust).locator("select").select_option("dismissed")
            self.row(page, rust).get_by_label("Why it isn't one").fill("A preference")
            page.locator(".profile-foot .btn.primary").click()
            held.out()
            self.row(page, team).locator("select").select_option("dismissed")
            self.row(page, team).get_by_label("Why it isn't one").fill("Not a skill")
            held.go()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            marks = [self.row(page, label).get_by_text("not saved yet").is_visible() for label in (rust, team)]
            first = set(self.saved())
            self.save_it(page)
            return marks, first

        with mock.patch.object(gaps, "record", record):
            self.assertEqual(self.look(act), ([False, True], {"rust"}))
        self.assertEqual({row["id"]: row["reason"] for row in gaps.answers()}, {"rust": "A preference", "team-size": "Not a skill"})
        self.assertEqual(recorded, [["rust"], ["team-size"]])

    def test_a_complete_gap_that_shares_its_name_is_offered_by_its_plain_name(self):
        for folder, rest in (("a", "Data center power infrastructure, which the posting asks for more than once."), ("b", "Consumer wearables.")):
            path = self.root / "applications" / f"2026-12-{folder}"
            path.mkdir()
            (path / "notes.md").write_text(f"# Hooli: Lead\n\n## Gaps to prepare for\n\n1. **Domain.** {rest}\n", encoding="utf-8")

        def act(page, dialogs):
            page.click(".gap-once")
            row = page.locator(".gap-row[aria-label^='Domain (']").first
            row.locator("select").select_option("no")
            offered = page.locator("[aria-label^=\"What you haven't done: Domain\"]").input_value()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            self.save_it(page)
            return offered

        self.assertEqual(self.look(act), "Domain")
        self.assertIn("- Domain", self.facts().splitlines())  # However its lines end.

    def test_many_at_once(self):
        def act(page, dialogs):
            page.click(".gap-once")
            page.get_by_label("Select all 3").click()
            page.get_by_label("Set the selected gaps to").select_option("dismissed")
            page.get_by_label("A note to keep with each").fill("Not skills")
            page.click(".gap-bulk button:text-is('Set')")
            editors = page.locator(".gap-editor").count()
            self.save_it(page)
            empty = page.inner_text(".gap-list")
            chips = self.chips(page)
            page.click(".chip[data-size=dismissed]")
            self.assertEqual(editors, 0, "a row set with others stays one line until you open it")
            return empty, chips, len(self.rows(page))

        empty, chips, shown = self.look(act)
        self.assertIn("No new gaps to size", empty)
        self.assertEqual((chips, shown), ({"triage": "0", "no": "1", "dismissed": "3"}, 3))
        self.assertEqual({(row["answer"], row["reason"]) for row in gaps.answers()}, {("dismissed", "Not skills")})

    def test_na_can_be_edited_and_put_back_in_triage(self):
        self.save({"id": "rust", "answer": "dismissed", "note": "Not needed"}, {"id": "team-size", "answer": "dismissed"})
        rust, team = self.label("rust"), self.label("team-size")

        def act(page, dialogs):
            page.click(".chip[data-size=dismissed]")
            self.row(page, rust).get_by_role("button", name="Edit").click()
            unchanged = page.inner_text(".profile-dirty")
            self.row(page, rust).get_by_label("Why it isn't one").fill("A preference")
            self.save_it(page)
            self.row(page, team).get_by_role("button", name="Back to triage").click()
            page.wait_for_selector(".chip[data-size=triage]:has-text('1')")
            return unchanged

        self.assertEqual(self.look(act), "No changes")
        self.assertEqual({gap: row["reason"] for gap, row in self.saved().items()}, {"rust": "A preference"})

    def test_a_change_of_size_keeps_the_fact(self):
        self.save({"id": "rust", "answer": "partial", "fact": LINE, "note": "Not on a target"})

        def act(page, dialogs):
            page.click(".chip[data-size=partial]")
            self.row(page, self.label("rust")).get_by_role("button", name="Edit").click()
            page.locator(".gap-editor select").first.select_option("yes")
            self.save_it(page)

        self.look(act)
        row = self.saved()["rust"]
        self.assertEqual((row["answer"], row["lines"], self.facts().count(f"- {LINE}")), ("yes", [LINE], 1))

    def test_closing_by_typing_a_fact_you_already_have_is_saved(self):
        def act(page, dialogs):
            row = self.row(page, self.label("rust"))
            row.locator("select").select_option("yes")
            row.get_by_label("What you did").fill(f" {LINE}")
            self.save_it(page)

        self.look(act)
        self.assertEqual((self.saved()["rust"]["answer"], self.facts().count(f"- {LINE}")), ("yes", 1))

    def test_a_gap_renamed_while_you_work_refuses_the_save_and_keeps_your_words(self):
        def act(page, dialogs):
            row = self.row(page, self.label("rust"))
            row.locator("select").select_option("partial")
            row.get_by_label("What's still missing").fill("Bench only")
            page.wait_for_function("() => !profileDrafting() && JSON.stringify((profilePending || {}).changes || '').includes('Bench only')")
            for name in "abc":
                folder = self.root / "applications" / f"2026-12-{name}"
                folder.mkdir()
                (folder / "notes.md").write_text("# X: Y\n\n## Gaps to prepare for\n\n1. **Systems Rust.** x\n", encoding="utf-8")
            page.locator(".profile-foot .btn.primary").click()
            page.wait_for_selector(".profile-foot .error:has-text('nothing was saved')")
            # A further edit is refused in the same words, not the terminal's.
            row.get_by_label("What's still missing").press("End")
            page.keyboard.type(" ")
            page.wait_for_selector(".profile-review [role=alert]:has-text('Your gaps changed')")
            return row.get_by_label("What's still missing").input_value()

        before = self.facts()
        self.assertEqual(self.look(act), "Bench only ")
        self.assertEqual((self.facts(), gaps.answers()), (before, []))

    def test_closed_with_no_fact_isnt_saved(self):
        def act(page, dialogs):
            self.row(page, self.label("rust")).locator("select").select_option("yes")
            page.wait_for_selector(".profile-review:has-text('Nothing to save yet')")
            support.settled(page)
            return page.inner_text(".profile-dirty"), page.inner_text(".gap-editor"), page.inner_text(".profile-review")

        dirty, editor, review = self.look(act)
        self.assertIn("needs the fact that closes it", review)
        self.assertEqual(dirty, "No changes")
        self.assertIn("It needs the fact that shows it", editor)

    def test_long_words_never_push_the_page_sideways(self):
        self.save({"id": "rust", "answer": "dismissed", "note": "x" * 290})

        def act(page, dialogs):
            page.set_viewport_size({"width": 360, "height": 780})
            wide = []
            for size in ("triage", "dismissed"):
                page.click(f".chip[data-size={size}]")
                wide.append(page.evaluate("() => document.documentElement.scrollWidth - innerWidth"))
            page.click(".chip[data-mode=agent]")
            return [*wide, page.evaluate("() => document.documentElement.scrollWidth - innerWidth")]

        self.assertLessEqual(max(self.look(act)), 0)


class WithTheAgent(Page):
    def start(self, page):
        page.click(".chip[data-mode=agent]")
        page.click("button:text-is('Start')")
        page.wait_for_selector(".gap-said.agent")

    def tell(self, page, text=SAID):
        had = page.locator(".gap-said.agent").count()
        page.get_by_label("Your message").fill(text)
        page.click("button:text-is('Send')")
        page.wait_for_function("(n) => document.querySelectorAll('.gap-said.agent').length === n", arg=had + 1)

    def test_what_it_proposes_is_saved_only_when_you_accept_and_save(self):
        self.answers = [reply(), reply(FACT, {"gap": "team-size", "size": "yes"}, message="Here's the first.")]

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            card = page.inner_text(".gap-proposal")
            left = page.locator(".gap-left").text_content()
            before = page.inner_text(".profile-dirty"), self.facts()
            page.locator(".gap-proposal").get_by_role("button", name="Accept").click()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            unsaved = self.facts()
            self.save_it(page)
            page.wait_for_selector(".gap-proposal .pill:text-is('saved')")
            return card, left, before, unsaved, page.locator(".gap-said").count()

        card, left, (dirty, facts), unsaved, said = self.look(act)
        self.assertIn(FACT["text"], card)
        self.assertIn(FACT["note"], card)
        self.assertIn(gapchat.NO_FACT, left)
        self.assertEqual((dirty, unsaved, said), ("No changes", facts, 3))
        self.assertEqual(self.saved()["rust"]["answer"], "partial")
        self.assertIn(f"- {FACT['text']}", self.facts())
        self.assertIn(SAID, self.prompts[1])

    def test_you_can_edit_turn_down_or_undo(self):
        team = {"gap": "team-size", "size": "no", "text": "Led a team of 10", "quotes": ["never shipped"]}
        self.answers = [reply(), reply(FACT, team), reply()]

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            cards = page.locator(".gap-proposal")
            shown = []
            cards.nth(1).get_by_role("button", name="Turn down").click()
            cards.nth(0).get_by_role("button", name="Accept").click()
            cards.nth(0).get_by_role("button", name="Edit").click()
            cards.nth(0).get_by_label("What you did").fill("Wrote a CAN driver in Rust")
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            self.tell(page, "What next?")
            kept = cards.nth(0).get_by_label("What you did").input_value()
            cards.nth(0).get_by_role("button", name="Done").click()
            shown.append(cards.nth(0).inner_text())
            cards.nth(0).get_by_role("button", name="Undo").click()
            page.wait_for_selector(".profile-dirty:has-text('No changes')")
            again = cards.nth(0).get_by_role("button", name="Accept").count()
            cards.nth(0).get_by_role("button", name="Accept").click()
            cards.nth(0).get_by_role("button", name="Edit").click()
            cards.nth(0).get_by_label("What you did").fill("Wrote a CAN driver in Rust")
            page.wait_for_timeout(400)
            self.save_it(page)
            return kept, again, cards.nth(1).inner_text(), shown[0]

        kept, again, down, done = self.look(act)
        self.assertIn("Wrote a CAN driver in Rust\n", done)
        self.assertIn("not saved yet", done)
        self.assertEqual((kept, again), ("Wrote a CAN driver in Rust", 1))
        self.assertIn("turned down", down)
        self.assertIn("They turned down", self.prompts[2])
        self.assertEqual(list(self.saved()), ["rust"])
        self.assertIn("- Wrote a CAN driver in Rust\n", self.facts().replace("\r\n", "\n"))

    def test_accept_all_leaves_new_facts_and_warnings_for_you(self):
        said = "I led a team of 10 for a year. Travel is fine, and I've never touched Kotlin."
        for folder in ("2026-12-one", "2026-12-two"):  # Raised by two, so the chat starts with them.
            (self.root / "applications" / folder).mkdir()
            (self.root / "applications" / folder / "notes.md").write_text(
                "# Hooli: Lead\n\n## Gaps to prepare for\n\n1. **Kotlin.** x\n2. **Travel.** x\n", encoding="utf-8")
        self.answers = [reply(), reply(
            {"gap": "team-size", "size": "yes", "text": "Led a team of 10 for a year", "section": "Leadership", "quotes": ["I led a team of 10 for a year"]},
            {"gap": "travel", "size": "dismissed", "quotes": ["Travel is fine"]},
            {"gap": "kotlin", "size": "no", "text": "Kotlin", "quotes": ["I've never touched Kotlin"]})]

        def act(page, dialogs):
            self.start(page)
            self.tell(page, said)
            told = page.locator(".gap-every").inner_text()
            page.click(".gap-every button")
            page.wait_for_selector(".profile-dirty:has-text('2 unsaved changes')")
            left = page.locator(".gap-proposal").filter(has=page.get_by_role("button", name="Accept")).all_inner_texts()
            self.save_it(page)
            return told, left, page.locator(".gap-every button").count()

        told, left, again = self.look(act)
        self.assertIn("Accept each new fact by itself", told)
        self.assertIn("Accept all 2", told)
        self.assertEqual((len(left), again), (1, 0))
        self.assertIn("Led a team of 10 for a year", left[0])
        self.assertEqual({gap: row["answer"] for gap, row in self.saved().items()}, {"travel": "dismissed", "kotlin": "no"})

    def test_taken_then_resized_together_is_saved_and_not_offered_again(self):
        self.answers = [reply(), reply(FACT)]

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            page.locator(".gap-proposal").get_by_role("button", name="Accept").click()
            page.click(".chip[data-mode=hand]")
            page.get_by_label("Select all 2").click()
            page.get_by_label("Set the selected gaps to").select_option("dismissed")
            page.click(".gap-bulk button:text-is('Set')")
            self.save_it(page)
            page.click(".chip[data-mode=agent]")
            return page.locator(".gap-proposal .pill").all_inner_texts(), page.locator(".gap-proposal button").count()

        pills, buttons = self.look(act)
        self.assertIn("saved", pills)
        self.assertEqual(buttons, 0)

    def test_a_long_message_is_kept_whole_and_said_to_be_too_long(self):
        self.answers = [reply()]

        def act(page, dialogs):
            self.start(page)
            page.get_by_label("Your message").fill("x" * 4500)
            page.click("button:text-is('Send')")
            page.wait_for_selector(".gap-chat .error:has-text('4,500')")
            return len(page.get_by_label("Your message").input_value()), page.locator(".gap-said.you").count()

        self.assertEqual(self.look(act), (4500, 0))

    def test_an_answer_reads_out_only_itself_and_leaves_its_start_and_your_box_in_view(self):
        self.answers = [reply(), reply(FACT), reply(message="And the other?")]

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            page.locator(".gap-proposal").get_by_role("button", name="Turn down").dblclick()
            down = page.inner_text(".gap-proposal")
            page.evaluate("""() => { window.added = 0; new MutationObserver((all) => all.forEach((one) => { window.added += one.addedNodes.length; }))
                .observe(document.querySelector('.gap-log'), { childList: true, subtree: true }); }""")
            self.tell(page, "What next?")
            page.wait_for_timeout(200)
            return down, page.evaluate("""() => {
              const [last] = [...document.querySelectorAll('.gap-said')].slice(-1);
              const box = document.querySelector('.gap-chat textarea').getBoundingClientRect();
              return [window.added, last.getBoundingClientRect().top > 60, box.bottom <= document.querySelector('.profile-foot').getBoundingClientRect().top];
            }""")

        down, seen = self.look(act)
        self.assertIn("turned down", down)
        self.assertEqual(seen, [2, True, True])  # Your message and the answer.

    def test_a_chat_that_couldnt_start_says_why_where_you_are(self):
        self.answers = [claude_code.ClaudeFailed("Claude Code stopped.")]

        def act(page, dialogs):
            page.click(".chip[data-mode=agent]")
            page.click("button:text-is('Start')")
            page.wait_for_selector(".gap-chat .error:has-text('stopped')")
            return page.evaluate("() => document.activeElement.textContent")

        self.assertIn("stopped", self.look(act))

    def test_a_turn_that_fails_gives_your_message_back(self):
        self.answers = [reply(), claude_code.ClaudeFailed("Claude Code stopped."), reply(message="Got it.")]

        def act(page, dialogs):
            self.start(page)
            page.get_by_label("Your message").fill(SAID)
            page.click("button:text-is('Send')")
            page.wait_for_selector(".gap-chat .error:has-text('stopped')")
            back = page.get_by_label("Your message").input_value()
            page.click("button:text-is('Send')")
            page.wait_for_selector(".gap-said.agent:has-text('Got it.')")
            return back, page.locator(".gap-said.you").count(), page.locator(".gap-chat .error").all_inner_texts()

        self.assertEqual(self.look(act), (SAID, 1, [""]))

    def test_the_chat_outlives_leaving_the_section_and_an_answer_meanwhile_is_said(self):
        hold = threading.Event()
        self.answers = [reply(), lambda: (hold.wait(10), reply(FACT))[1]]

        def act(page, dialogs):
            self.start(page)
            page.get_by_label("Your message").fill(SAID)
            page.click("button:text-is('Send')")
            page.wait_for_selector(".gap-said.you")
            page.evaluate("() => profileGo('skills')")
            page.wait_for_function("() => profileAt === 'skills' && !document.querySelector('.gap-chat')")
            hold.set()
            page.wait_for_selector("#toast:has-text('Your agent answered')")
            page.evaluate("() => profileGo('gaps')")
            page.wait_for_selector(".gap-proposal")
            return page.locator(".gap-said").count(), dialogs

        self.assertEqual(self.look(act), (3, []))

    def guided(self):
        """The workspace is still being set up, with its resume to write, so its sections lead on to one another."""
        (self.root / "profile" / "resume.md").unlink()
        workspace._start_setup(self.root)

    def test_a_save_during_setup_stays_with_a_chat_that_isnt_finished(self):
        self.guided()
        self.answers = [reply(), reply(FACT, {"gap": "team-size", "size": "no", "quotes": ["It never shipped"]})]

        def save(page):
            with page.expect_response(lambda response: response.url.endswith("/api/profile") and response.request.method == "POST"):
                page.click(".profile-foot button:text-is('Save and continue')")
            page.wait_for_selector("#toast:has-text('Saved')")
            support.settled(page)
            return page.evaluate("() => profileAt"), page.locator("#toast").inner_text()

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            cards = page.locator(".gap-proposal")
            cards.nth(0).get_by_role("button", name="Accept").click()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            seen = [save(page)]  # The other card is still waiting.
            cards.nth(1).get_by_role("button", name="Accept").click()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            page.get_by_label("Your message").fill("One more thing")
            seen += [save(page), page.get_by_label("Your message").input_value()]
            page.get_by_label("Your message").fill("")
            page.click(".chip[data-mode=hand]")
            page.click(".gap-once")
            self.row(page, "Travel").locator("select").select_option("no")
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            return [*seen, save(page)[0]]

        first, second, typed, last = self.look(act)
        for at, said in (first, second):
            self.assertEqual(at, "gaps")
            self.assertIn("your chat isn't finished", said)
        self.assertEqual(typed, "One more thing")
        self.assertNotEqual(last, "gaps")
        self.assertEqual(set(self.saved()), {"rust", "team-size", "travel"})

    def test_a_reload_asks_until_the_chat_is_finished(self):
        self.answers = [reply(), reply(FACT, {"gap": "team-size", "size": "no", "quotes": ["It never shipped"]})]

        def act(page, dialogs):
            asks = lambda: page.evaluate(CLOSING)
            page.click(".chip[data-mode=agent]")
            boxes = page.locator(".gap-choose input")
            page.evaluate("() => document.querySelectorAll('.gap-choose details').forEach((d) => { d.open = true; })")
            for box in boxes.all():
                if box.is_checked():
                    box.uncheck()
            for name in ("Rust", "Team size"):
                page.locator(".gap-choice", has_text=name).locator("input").first.check()
            seen = [asks()]
            page.click("button:text-is('Start')")
            page.wait_for_selector(".gap-said.agent")
            seen.append(asks())
            page.get_by_label("Your message").fill("Half a")
            page.evaluate("() => profileGo('skills')")
            page.wait_for_function("() => profileAt === 'skills' && !document.querySelector('.gap-chat')")
            support.settled(page)
            seen.append(asks())
            page.evaluate("() => profileGo('gaps')")
            page.wait_for_selector(".gap-chat textarea")
            support.settled(page)
            self.tell(page)
            seen.append(asks())
            for card in page.locator(".gap-proposal").all():
                card.get_by_role("button", name="Accept").click()
            page.wait_for_selector(".profile-dirty:has-text('2 unsaved changes')")
            self.save_it(page)
            return [*seen, asks()], dialogs

        self.assertEqual(self.look(act), ([False, True, True, True, False], []))

    def test_after_discard_a_proposal_waits_again(self):
        self.answers = [reply(), reply(FACT)]

        def act(page, dialogs):
            self.start(page)
            self.tell(page)
            page.locator(".gap-proposal").get_by_role("button", name="Accept").click()
            page.wait_for_selector(".profile-dirty:has-text('1 unsaved change')")
            page.click(".profile-foot button:has-text('Discard')")
            page.wait_for_selector(".profile-dirty:has-text('No changes')")
            return page.locator(".gap-proposal").get_by_role("button", name="Accept").count()

        self.assertEqual(self.look(act), 1)
        self.assertEqual(gaps.answers(), [])

    def test_gaps_selected_in_the_list_are_the_ones_in_the_chat(self):
        self.answers = [reply()]

        def act(page, dialogs):
            page.get_by_label(f"Select {self.label('team-size')}").check()
            page.click("button:has-text('Work on these with my agent')")
            chosen = page.locator(".gap-choose input:checked").count()
            page.click("button:text-is('Start')")
            page.wait_for_selector(".gap-said.agent")
            return chosen

        self.assertEqual(self.look(act), 1)
        self.assertIn("id: team-size", self.prompts[0])
        self.assertNotIn("id: rust", self.prompts[0])

    def test_gaps_raised_once_are_folded_in_the_chats_list(self):
        self.answers = [reply()]
        travel = self.label("travel")

        def act(page, dialogs):
            page.click(".chip[data-mode=agent]")
            fold = page.locator(".gap-choose-once")
            first = page.locator(".gap-choice:visible").count(), fold.locator("summary").inner_text(), page.locator(".gap-choose input:checked").count()
            fold.locator("summary").click()
            fold.get_by_label(travel).check()
            chosen = fold.locator("summary").inner_text()
            page.click(".chip[data-mode=hand]")
            page.click(".chip[data-mode=agent]")
            again = fold.get_by_label(travel).is_visible()  # One you chose is never hidden.
            page.click("button:text-is('Start')")
            page.wait_for_selector(".gap-said.agent")
            return first, chosen, again

        self.assertEqual(self.look(act), ((2, "Raised by only one application (1)", 2), "Raised by only one application (1), 1 chosen", True))
        self.assertIn("id: travel", self.prompts[0])

    def test_an_answer_you_take_back_takes_its_card_and_the_reason_for_a_gap_shows(self):
        self.answers = [reply(), reply(FACT), reply(message="Thanks for putting that right.")]

        def act(page, dialogs):
            why = self.row(page, self.label("rust")).locator(".gap-why").inner_text()
            self.start(page)
            self.tell(page, SAID)
            card = page.locator(".gap-proposal")
            before = card.locator("button:has-text('Accept')").count()
            self.tell(page, "No, that was my brother.")
            card.locator("text=taken back").wait_for()
            after = card.locator("button:has-text('Accept')").count()
            card.locator("button:text-is('Undo')").click()
            return why, before, after, card.locator("button:has-text('Accept')").count()

        why, *counts = self.look(act)
        self.assertTrue(why)
        self.assertEqual(counts, [1, 0, 1])

    def test_a_wish_is_left_out_with_why_in_view_and_saying_it_plainly_works(self):
        ran = {**FACT, "text": "Ran a Rust test bench at home"}
        self.answers = [reply(), reply({**ran, "quotes": ["I wish I had run a Rust test bench"]}), reply({**ran, "quotes": ["I ran a Rust test bench at home"]})]

        def act(page, dialogs):
            self.start(page)
            self.tell(page, "I wish I had run a Rust test bench at home.")
            left = page.locator(".gap-left li").inner_text(), page.locator(".gap-proposal").count()
            self.tell(page, "I ran a Rust test bench at home for a year.")
            return *left, page.locator(".gap-proposal").count(), page.locator(".gap-proposal .callout").count(), page.evaluate("document.activeElement.tagName")

        why, refused, taken, marked, focus = self.look(act)
        self.assertIn("“Ran a Rust test bench at home”", why)
        self.assertIn("say so in one sentence", why)
        self.assertEqual((refused, taken, marked, focus), (0, 1, 0, "TEXTAREA"))

    def test_words_that_look_like_markup_are_only_words(self):
        said = "<img src=x onerror=alert(1)> <b>bold</b>"
        self.answers = [reply(message=said)]

        def act(page, dialogs):
            self.start(page)
            return page.inner_text(".gap-said.agent p"), page.locator(".gap-said img").count()

        self.assertEqual(self.look(act), (said, 0))

    def test_the_page_and_the_server_agree_on_the_limits(self):
        text = (Path(server.STATIC) / "profile" / "gap_chat.js").read_text(encoding="utf-8")
        self.assertEqual({name: int(n) for name, n in re.findall(r"const (GAP_CHAT_(?:MOST|LONGEST)) = (\d+)", text)},
                         {"GAP_CHAT_MOST": gapchat.MAX_GAPS, "GAP_CHAT_LONGEST": gapchat.MAX_MESSAGE})
