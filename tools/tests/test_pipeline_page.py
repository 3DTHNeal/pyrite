"""What Pipeline and Being tailored say of each job, from review round 1: nothing on a card is cut off at any width
(#630), each job waiting to be written has one state in To do's words, the column counts them and Tailor these now
counts only what it would write (#575), and a draft you edited by hand is yours to finish everywhere (#628). The
header's ready count says what else is under Ready to send (#546). Nothing here changes what a run writes."""
import json
import unittest
from unittest import mock

import support
from support import CFG, LETTER, RESUME

from pyrite import drafts, refresh, server, store, tasks
from test_draft_marks import Browser

assert support  # imported first, for the throwaway workspace

WIDTHS = ((1024, 768), (1280, 800), (1440, 900), (390, 844))
LONGEST = ["Clearance or citizenship", "Pays well above similar roles", "No visa sponsorship"]
# Everything in a card that ends past the right edge of its column, with how far.
CUT = """() => [...document.querySelectorAll('.cards')].flatMap((cards) => {
  const edge = cards.getBoundingClientRect().left + cards.clientWidth;
  return [...cards.querySelectorAll('.card, .card *')].map((el) => [el.className, el.textContent, Math.round(el.getBoundingClientRect().right - edge)])
    .filter(([, , over]) => over > 0);
})"""
BLOCKED = RESUME.rstrip("\n") + "\n- Ran 12 services.\n"
# An edit of yours that a fact contradicts: the example's boot time went down to 9 s.
EDIT = "- Cut motion-controller boot time from 42 s to 13 s."


class Pipeline(Browser):
    def at(self, page, address: str, wait: str) -> None:
        page.evaluate("(address) => { location.hash = address; }", address)
        page.wait_for_selector(wait)


class CardWidth(Pipeline):
    def test_nothing_on_a_card_is_cut_off_with_its_longest_marks(self):
        self.add(source_id="1", company="Larkspur Instrumentation", title="Principal Electromechanical Instrumentation Engineer",
                 status="shortlisted", fit="strong", score=88, flags=json.dumps(LONGEST), location_kind="local")
        ready = self.job("Tidewater Sensors", RESUME)
        self.conn.execute("UPDATE jobs SET flags = ?, description = '', score = 83, fit = 'good' WHERE id = ?", (json.dumps(LONGEST), ready))
        self.conn.commit()

        def look(page, dialogs):
            self.at(page, "#pipeline", "#board .card")
            cut = {}
            for width, height in WIDTHS:
                page.set_viewport_size({"width": width, "height": height})
                self.assertEqual(page.locator(".card .pill:text-is('Pays well above similar roles')").count(), 2)
                cut[width] = page.evaluate(CUT)
            return cut
        for width, cut in self.page(look).items():
            with self.subTest(width=width):
                self.assertEqual(cut, [])


class HandEditedDraft(Pipeline):
    """Being tailored says of a blocked draft you edited what the job's panel does: the run leaves it to you, editing
    comes before the rewrite that would throw the edit away, and it's listed once (#628)."""

    def setUp(self):
        super().setUp()
        self.edited = self.job("Halcyon Instruments", BLOCKED)
        report = drafts.save(self.conn, CFG, self.edited, {"resume": RESUME.rstrip("\n") + f"\n{EDIT}\n"})
        self.assertFalse(report["ok"])

    def card(self, page, name: str):
        self.at(page, "#pipeline/tailoring", ".tailoring-page")
        card = page.locator(f".tailoring-fix:has-text('{name}')")
        card.locator("button:text-is('Check again'):enabled").wait_for()  # Its whole record is in.
        return card

    def test_it_leads_with_your_edit_and_is_listed_once(self):
        def look(page, dialogs):
            card = self.card(page, "Halcyon Instruments")
            return (card.inner_text(), card.locator(".near-fact").all_inner_texts(), card.locator(".row button").all_inner_texts(),
                    page.locator(f".stage-open[data-job='{self.edited}']").count(), page.locator("#stage-page").inner_text())
        said, facts, buttons, listed, page = self.page(look)
        self.assertIn("You edited this one, so the daily run leaves it to you.", said)
        self.assertNotIn("tries", said)
        self.assertEqual(buttons, ["Edit the draft", "Check again", "Pass", "Refresh resume"])
        self.assertTrue(facts and facts[0].startswith("Your facts say:") and "9 s" in facts[0], facts)
        self.assertEqual(listed, 1)
        self.assertNotIn("tries each again", page)

    def test_edit_opens_the_editor_and_refresh_says_the_edit_goes(self):
        def look(page, dialogs):
            card = self.card(page, "Halcyon Instruments")
            card.locator("button:text-is('Refresh resume')").click()
            asked = list(dialogs)
            card.locator("button:text-is('Edit the draft')").click()
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('#drawer textarea.draft-edit')")
            return asked, page.locator("#drawer textarea.draft-edit").first.input_value()
        asked, text = self.page(look)
        self.assertEqual(len(asked), 1)
        self.assertIn("so your edits won't be kept", asked[0])
        self.assertIn(EDIT, text)

    def test_a_draft_of_claudes_keeps_the_rewrite_first(self):
        self.job("Pemberton Labs", BLOCKED)

        def look(page, dialogs):
            card = self.card(page, "Pemberton Labs")
            said = card.inner_text(), card.locator(".row button").all_inner_texts()
            card.locator("button:text-is('Refresh resume')").click()
            return *said, list(dialogs)
        said, buttons, asked = self.page(look)
        self.assertIn("Tried 1 time of 6.", said)
        self.assertEqual(buttons, ["Refresh resume", "Edit the draft", "Check again", "Tailor this one first", "Pass"])
        self.assertNotIn("your edits", asked[0])


class BlockedCards(Pipeline):
    """A blocked draft's card quotes each line once, as the job's panel does, names the rewrite that fixes it, and has
    the job's only buttons (#661, #654)."""
    MADE_UP = "- Led IEC 62304 compliance for 14 devices and raised yield 70%, with Kubernetes."

    def card(self, page, name="Pemberton Labs"):
        self.at(page, "#pipeline/tailoring", ".tailoring-page")
        card = page.locator(f".tailoring-fix:has-text('{name}')")
        card.locator("button:text-is('Check again'):enabled").wait_for()
        return card

    def test_each_line_is_quoted_once_with_every_reason(self):
        self.job("Pemberton Labs", RESUME.rstrip("\n") + f"\n{self.MADE_UP}\n")
        said, items = self.page(lambda page, dialogs: (self.card(page).inner_text(), self.card(page).locator(".blocked-lines > li").all_inner_texts()))
        self.assertEqual(said.count("Led IEC 62304 compliance"), 1, said)
        self.assertEqual(len(items), 1)
        self.assertIn("Blocked for: ", items[0])
        for reason in ("70%", "Kubernetes"):
            self.assertEqual(items[0].split("Blocked for: ")[1].count(reason), 1, items)
        self.assertNotIn("What the assay found", said)

    def test_a_long_list_shows_four_and_opens_and_stays_open(self):
        self.job("Pemberton Labs", RESUME.rstrip("\n") + "".join(f"\n- Ran {n} services." for n in range(1201, 1207)) + "\n")

        def look(page, dialogs):
            card = self.card(page)
            before = card.locator(".blocked-line").count()
            card.locator("button:text-is('Show 2 more')").click()
            page.evaluate("renderStage(true)")
            return before, card.locator(".blocked-line").count(), card.locator("button:text-is('Show fewer')").count()
        self.assertEqual(self.page(look), (4, 6, 1))

    def test_a_job_in_line_has_one_set_of_buttons_and_says_its_tries_once(self):
        for name in ("Pemberton Labs", "Second Labs"):
            job = self.job(name, BLOCKED)
            self.conn.execute("UPDATE jobs SET fit = 'strong', score = ? WHERE id = ?", (90 if name.startswith("P") else 70, job))
        self.conn.commit()

        def look(page, dialogs):
            first, second = self.card(page), self.card(page, "Second Labs")
            rows = page.locator(".tailoring-line .tailoring-item")
            return (rows.count(), rows.locator("button.btn").count(), first.locator(".row button").all_inner_texts(),
                    second.locator(".row button").all_inner_texts(), first.inner_text())
        rows, row_buttons, first, second, said = self.page(look)
        self.assertEqual((rows, row_buttons), (2, 0))
        self.assertEqual(first, ["Refresh resume", "Edit the draft", "Check again", "Pass"])  # Already first in line.
        self.assertEqual(second, ["Refresh resume", "Edit the draft", "Check again", "Tailor this one first", "Pass"])
        self.assertIn("Tried 1 time of 6. The next run tries again.", said)
        self.assertNotIn("in line", said)

    def test_a_draft_blocked_only_for_its_letter_offers_the_letters_rewrite(self):
        for edited in (False, True):
            with self.subTest(edited=edited):
                name = f"Letter Labs {edited}"
                job = self.job(name, RESUME, LETTER + ("" if edited else "\nI coached 7000 interns.\n"))
                if edited:
                    self.assertFalse(drafts.save(self.conn, CFG, job, {"letter": LETTER + "\nI coached 7000 interns.\n"})["ok"])

                def look(page, dialogs, name=name):
                    card = self.card(page, name)
                    buttons = card.locator(".row button").all_inner_texts()
                    page.evaluate("""() => { window.asked = []; window.confirm = (said) => { asked.push(said); return true; };
                        jobAction = async (id, body) => { asked.push(body.action); }; }""")
                    card.locator("button:text-is('Refresh cover letter')").click()
                    page.wait_for_function("() => asked.length === 2")
                    return buttons, page.evaluate("asked")
                buttons, (asked, sent) = self.page(look)
                self.assertNotIn("Refresh resume", buttons)
                self.assertIn("Have Claude rewrite this cover letter", asked)
                self.assertEqual(sent, "refresh_letter")

    def test_a_letter_being_rewritten_is_said_as_that(self):
        job = self.job("Letter Labs", RESUME, LETTER + "\nI coached 7000 interns.\n")
        store.log_event(self.conn, job, refresh.KINDS[refresh.LETTER_KIND].started, "")
        self.conn.commit()

        def look(page, dialogs):
            self.at(page, "#pipeline/tailoring", ".tailoring-fix")
            page.locator(".tailoring-fix button:text-is('Refreshing letter…')").wait_for()
            return page.locator("#stage-page").inner_text()
        said = self.page(look)
        self.assertIn("Claude is rewriting this cover letter now.", said)
        self.assertNotIn("Refreshing resume", said)

    def test_a_line_to_confirm_beside_another_finding_is_still_pointed_to(self):
        self.job("Pemberton Labs", RESUME.rstrip("\n") + "\n- Ran 1200 services.\n- Firmware lead on 3 robot launches.\n")

        def look(page, dialogs):
            card = self.card(page)
            said = card.inner_text()
            card.locator("button:text-is('See the line to confirm')").click()
            page.wait_for_selector("#drawer .confirm-lines")
            return said
        said = self.page(look)
        self.assertIn("1 line is blocked for a title or a role.", said)
        self.assertNotIn("below", said)


class WaitsForYourPick(Pipeline):
    def section(self):
        return self.page(lambda page, dialogs: (self.at(page, "#pipeline/tailoring", ".tailoring-page"),
                         page.locator(".stage-section:has(> h3:text-is('Waits for your pick'))").inner_text())[1])

    def test_a_stretch_says_only_claudes_reason(self):
        for n in range(2):
            self.add(source_id=f"s{n}", company=f"Kestrel {n}", status="shortlisted", fit="stretch", fit_reason=f"Gap number {n}.", score=80)
        self.conn.commit()
        said = self.section()
        self.assertIn("The daily run leaves these until you pick them. Tailor these now writes the stretch fits too.", said)
        self.assertEqual(said.count("Tailor these now"), 1)
        self.assertNotIn("A stretch fit:", said)
        self.assertIn("Gap number 1.", said)

    def test_the_stretch_fits_are_said_only_when_there_are_some(self):
        self.add(source_id="low", company="Fenwick", status="shortlisted", fit="good", score=CFG["run"]["tailor_min_score"] - 1)
        self.conn.commit()
        said = self.section()
        self.assertIn("The daily run leaves these until you pick them.", said)
        self.assertNotIn("stretch", said)
        self.assertIn("under the bar", said)


class TailoringStates(Pipeline):
    """Each job under Being tailored says what happens to it next, the column counts them, and Tailor these now's
    tooltip and question count only what it would write (#575)."""

    def setUp(self):
        super().setUp()
        for n in range(6):  # One more than a run writes, so the last waits for the run after.
            self.add(source_id=f"good{n}", company=f"Line {n}", status="shortlisted", fit="good", score=90 - n)
        self.add(source_id="stretch", company="Kestrel Controls", status="shortlisted", fit="stretch", score=80)
        self.add(source_id="low", company="Fenwick Aerospace", status="shortlisted", fit="good", score=CFG["run"]["tailor_min_score"] - 1)
        self.edited = self.job("Halcyon Instruments", BLOCKED)
        drafts.save(self.conn, CFG, self.edited, {"resume": RESUME.rstrip("\n") + f"\n{EDIT}\n"})
        self.stuck = self.job("Pemberton Labs", BLOCKED)
        for _ in range(CFG["run"].get("fix_attempts", store.DEFAULT_FIX_ATTEMPTS)):
            store.log_event(self.conn, self.stuck, "needs_fix", "Failed the assay")
        self.conn.commit()

    def test_the_column_counts_its_cards_by_what_happens_next(self):
        def look(page, dialogs):
            self.at(page, "#pipeline", "#board .card")
            column = page.locator(".column[data-column='0']")
            cards = {card.locator(".co").inner_text(): card.locator(".next-up").inner_text() for card in column.locator(".card").all()}
            others = page.locator(".column:not([data-column='0']) .next-up").count()
            note = column.locator(".column-hint").inner_text()
            # A limit that would stop the run before it writes any holds the line, and nothing else.
            page.evaluate("() => { state.demo = false; state.spend.held = 'Over your limit.'; renderBoard(); }")
            held = column.locator(".column-hint").inner_text()
            page.evaluate("() => { state.spend.held = ''; state.run.tailor_per_day = 0; renderBoard(); }")
            return cards, note, held, column.locator(".column-hint").inner_text(), others
        cards, note, held, none_a_day, others = self.page(look)
        self.assertEqual(cards, {**{f"Line {n}": "Next run" for n in range(5)}, "Line 5": "Later run", "Kestrel Controls": "Waits for your pick",
                                 "Fenwick Aerospace": "Waits for your pick", "Halcyon Instruments": "Left to you",
                                 "Pemberton Labs": "Stopped retrying"})
        self.assertEqual(note, "Next run 5 · Later run 1 · Waits for your pick 2 · Left to you 1 · Stopped retrying 1")
        self.assertEqual(held, "Held by your limit 6 · Waits for your pick 2 · Left to you 1 · Stopped retrying 1")
        self.assertEqual(none_a_day, "In line 6 · Waits for your pick 2 · Left to you 1 · Stopped retrying 1")
        self.assertEqual(others, 0)

    def test_tailor_these_now_counts_only_what_it_would_write(self):
        def look(page, dialogs):
            page.evaluate("() => { state.demo = false; state.not_ready = {}; state.spend.held = ''; }")
            self.at(page, "#pipeline", "#board .card")
            page.evaluate("renderBoard()")
            board = page.locator("#run-tailor").get_attribute("title")
            self.at(page, "#pipeline/tailoring", ".tailoring-page")
            page.evaluate("() => { state.demo = false; state.not_ready = {}; renderStage(true); }")
            return board, page.locator(".stage-actions .btn.primary").get_attribute("title"), page.evaluate("runQuestion('tailor')")
        board, stage, question = self.page(look)
        said = "Have Claude write 7 drafts now, 1 of them a stretch fit you haven't picked"
        self.assertTrue(board.startswith(f"{said}."), board)
        self.assertTrue(stage.startswith(f"{said}."), stage)
        self.assertTrue(question.startswith(f"{said}?"), question)
        self.assertIn(": 7 drafts at up to", question)  # The estimate counts the same ones.

    def test_the_count_leaves_out_a_draft_being_rewritten_and_says_which_are_a_stretch(self):
        cases = [([], "0 drafts now"), ([{"queue_place": 1}], "1 draft now"),
                 ([{"queue_skip": "stretch"}], "1 draft now, a stretch fit you haven't picked"),
                 ([{"queue_skip": "stretch"}, {"queue_skip": "stretch"}], "2 drafts now, stretch fits you haven't picked"),
                 ([{"queue_place": 1}, {"queue_skip": "stretch"}, {"queue_skip": "stretch"}], "3 drafts now, 2 of them stretch fits you haven't picked"),
                 ([{"queue_place": 1}, {"queue_place": 2, "refresh": {"state": "running"}}, {"queue_skip": "edited"}, {"queue_skip": "stuck"},
                   {"queue_skip": "score"}, {"queue_skip": "stretch", "applied_at": "2026-12-01"}], "1 draft now")]
        found = self.page(lambda page, dialogs: page.evaluate(
            "(cases) => cases.map((jobs) => { state.jobs = jobs; return tailorNowSaid(); })", [jobs for jobs, _said in cases]))
        for (jobs, said), got in zip(cases, found, strict=True):
            with self.subTest(jobs=jobs):
                self.assertEqual(got, said)

    def test_the_estimate_leaves_out_a_draft_being_rewritten(self):
        before = server.build_state(self.conn, CFG)["spend"]["runs"][tasks.TAILOR]["low"]
        blocked = self.job("Quill Robotics", BLOCKED)
        self.conn.execute("UPDATE jobs SET score = 80, fit = 'good' WHERE id = ?", (blocked,))
        self.assertEqual(server.build_state(self.conn, CFG)["spend"]["runs"][tasks.TAILOR]["low"], before + 1)
        with mock.patch.object(server.refresh, "states", return_value={blocked: {"state": "running"}}):
            self.assertEqual(server.build_state(self.conn, CFG)["spend"]["runs"][tasks.TAILOR]["low"], before)

    def test_the_stage_page_promises_only_the_line(self):
        def look(page, dialogs):
            self.at(page, "#pipeline/tailoring", ".tailoring-page")
            sections = page.locator("#stage-page .stage-section h3").all_inner_texts()
            pills = page.locator(".tailoring-fix .tailoring-meta .pill:first-child").all_inner_texts()
            page.click(".tailoring-jump")
            return page.locator(".stage-lede").inner_text(), sections, pills, page.evaluate("document.activeElement.dataset.job")
        lede, sections, pills, jumped = self.page(look)
        self.assertIn("for each job in line", lede)
        self.assertIn("2 blocked drafts need you.", lede)
        self.assertEqual([title.lower() for title in sections], ["in line", "failed the fact check", "waits for your pick"])
        self.assertEqual(sorted(pills), ["Left to you", "Stopped retrying"])
        self.assertIn(int(jumped), (self.edited, self.stuck))

    def test_a_blocked_draft_is_called_blocked_on_its_card_and_in_line(self):
        # One word for the state, as To do's tag has it (#632).
        waiting = self.job("Quill Robotics", BLOCKED)
        self.conn.execute("UPDATE jobs SET score = 99, fit = 'strong' WHERE id = ?", (waiting,))
        self.conn.commit()

        def look(page, dialogs):
            self.at(page, "#pipeline", "#board .card")
            card = page.locator("#board .card:has-text('Quill Robotics') .pill.bad").all_inner_texts()
            self.at(page, "#pipeline/tailoring", ".tailoring-page")
            return card, page.locator(".tailoring-item:has-text('Quill Robotics') .pill.bad").all_inner_texts()
        self.assertEqual(self.page(look), (["Blocked"], ["Blocked"]))


class ReadyCounts(Pipeline):
    """The header's counts of drafts under Ready to send add up to the rail's, without hovering (#546)."""

    def setUp(self):
        super().setUp()
        self.drafts = [self.job(name, RESUME) for name in ("Brightwater Motion", "Quill Robotics", "Halcyon Instruments", "Kestrel Controls")]

    def counts(self) -> tuple[list[str], int]:
        def look(page, dialogs):
            stats = page.locator("#kpis .stat").all_inner_texts()
            return stats[:stats.index(next(stat for stat in stats if stat.endswith(" applied")))], page.locator("[data-stage=ready] .rail-count").inner_text()
        stats, rail = self.page(look)
        return stats, int(rail)

    def test_every_draft_ready_shows_one_count(self):
        self.assertEqual(self.counts(), (["4 ready to send"], 4))

    def test_the_others_are_counted_beside_it_and_add_up(self):
        again, down, rewriting, _ready = self.drafts
        with open(store.ROOT / store.get_job(self.conn, again)["app_folder"] / "resume.md", "a", encoding="utf-8") as resume:
            resume.write("\n")
        self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), down))
        self.conn.commit()
        with mock.patch.object(server.refresh, "states", return_value={rewriting: {"state": "running", "which": "resume"}}):
            stats, rail = self.counts()
        self.assertEqual(stats, ["1 ready to send", "1 to check again", "1 being rewritten", "1 posting down"])
        self.assertEqual(sum(int(stat.split()[0]) for stat in stats), rail)


class NarrowToDo(Pipeline):
    """On a phone's width, no item on To do is squeezed beside its button, alone or in a group (#543)."""

    def test_the_words_keep_room_for_20_characters_at_360(self):
        for name in ("Brightwater Motion", "Quill Robotics"):
            job = self.job(name, RESUME)
            with open(store.ROOT / store.get_job(self.conn, job)["app_folder"] / "resume.md", "a", encoding="utf-8") as resume:
                resume.write("\n")

        def look(page, dialogs):
            page.set_viewport_size({"width": 360, "height": 800})
            self.assertEqual(page.locator("#orders button:text-is('Check all 2 again')").count(), 1)
            return page.evaluate("""() => {
              const ruler = document.querySelector('#orders .what').appendChild(document.createElement('span'));
              ruler.textContent = 'What the assay reads';
              ruler.style.whiteSpace = 'nowrap';
              const need = ruler.getBoundingClientRect().width;
              ruler.remove();
              return [...document.querySelectorAll('#orders .what, #orders .why')].filter((el) => el.offsetWidth)
                .map((el) => [el.textContent, el.getBoundingClientRect().width, need]).filter(([, width, need]) => width < need);
            }""")
        self.assertEqual(self.page(look), [])


class RewriteRows(Pipeline):
    def test_the_rows_of_rewrite_or_prepare_are_as_far_apart_as_their_buttons(self):
        job = self.job("Brightwater Motion", RESUME)

        def look(page, dialogs):
            self.drawer(page, job)
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.wait_for_selector("#drawer .rewrite-row")
            return page.evaluate("""() => {
              const row = document.querySelector('#drawer .rewrite-row'), box = (el) => el.getBoundingClientRect();
              const buttons = [...row.querySelectorAll('button')].map(box);
              return [box(row.nextElementSibling).top - box(row).bottom, buttons[1].left - buttons[0].right];
            }""")
        rows, buttons = self.page(look)
        self.assertEqual((rows, buttons), (6, 6))


if __name__ == "__main__":
    unittest.main()
