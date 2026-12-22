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
MENTORED = "- Mentored 5 graduate researchers (3 PhD, 2 MSc) through their theses."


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


if __name__ == "__main__":
    unittest.main()
