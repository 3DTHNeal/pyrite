"""What Pipeline and Being tailored say of each job, from review round 1: nothing on a card is cut off at any width
(#630), each job waiting to be written has one state in To do's words, the column counts them and Tailor these now
counts only what it would write (#575), and a draft you edited by hand is yours to finish everywhere (#628). The
header's ready count says what else is under Ready to send (#546). Nothing here changes what a run writes."""
import json
import unittest
from unittest import mock

import support
from support import CFG, RESUME
from test_draft_marks import Browser

from pyrite import drafts, server, store, tasks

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
EDIT = "- Cut motion-controller boot time from 42 s to 13 s on every board."


class Pipeline(Browser):
    def at(self, page, address: str, wait: str) -> None:
        page.evaluate("(address) => { location.hash = address; }", address)
        page.wait_for_selector(wait)


class CardWidth(Pipeline):
    def test_nothing_on_a_card_is_cut_off_with_its_longest_marks(self):
        self.add(source_id="1", company="Larkspur Instrumentation", title="Principal Electromechanical Instrumentation Engineer",
                 status="shortlisted", fit="strong", score=88, flags=json.dumps(LONGEST), location_kind="local")
        ready = self.job("Tidewater Sensors", RESUME)
        self.conn.execute("UPDATE jobs SET flags = ?, score = 83, fit = 'good' WHERE id = ?", (json.dumps(LONGEST), ready))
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
        self.assertIn("Used 1 of the 6 tries the daily run gives it.", said)
        self.assertEqual(buttons, ["Refresh resume", "Edit the draft", "Check again", "Tailor this one first", "Pass"])
        self.assertNotIn("your edits", asked[0])


if __name__ == "__main__":
    unittest.main()
