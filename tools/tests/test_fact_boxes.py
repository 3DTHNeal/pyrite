"""Profile's one-line boxes read whole: a fact on Achievements and Master resume's Headline wrap, grow as you type and
never hold a line break (#656), and a line a blocked draft sends there is in view above the save bar (#653)."""
import support

import test_job_panel

assert support  # imported first, for the throwaway workspace

LONG = "- Rebuilt the bench that measures motor torque on every nightly build and cut its setup from 6 hours to 50 minutes for all 14 teams"

# Each box's text beside what it can show: text it hides by scrolling, down or across, is cut.
CUT = """(boxes) => boxes.filter((el) => el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1)
  .map((el) => [el.value, el.scrollHeight, el.clientHeight, el.scrollWidth, el.clientWidth])"""


class Boxes(test_job_panel.BlockedPanel):
    FACT = "#profile-view .profile-fact textarea[aria-label=Fact]"

    def setUp(self):
        super().setUp()
        text = self.facts.read_text(encoding="utf-8")
        self.facts.write_text(text.replace("## Research and teaching\n", f"## Research and teaching\n{LONG}\n", 1), encoding="utf-8")

    def section(self, look, name: str, wait: str, width: int = 1280):
        def go(page, dialogs):
            page.set_viewport_size({"width": width, "height": 800})
            page.keyboard.press("Escape")
            page.evaluate("(name) => showTab(name)", f"profile/{name}")
            page.wait_for_selector(wait)
            page.wait_for_timeout(150)
            return look(page)
        return self.panel(go)

    def test_every_fact_reads_whole_at_each_width(self):
        def look(page):
            seen = {}
            for width in (1440, 1280, 390):
                page.set_viewport_size({"width": width, "height": 800})
                page.wait_for_timeout(200)
                boxes = page.locator(self.FACT)
                long = boxes.evaluate_all("(els, text) => els.find((el) => el.value === text).clientHeight", LONG[2:])
                short = boxes.evaluate_all("(els) => Math.min(...els.map((el) => el.clientHeight))")
                seen[width] = boxes.count(), boxes.evaluate_all(CUT), long > short
            return seen
        for width, (count, cut, wrapped) in self.section(look, "achievements", self.FACT).items():
            with self.subTest(width=width):
                self.assertGreater(count, 3)
                self.assertEqual(cut, [])
                self.assertTrue(wrapped, "the long fact takes more than one row")

    def test_a_box_grows_and_shrinks_as_you_type(self):
        def look(page):
            box = page.locator(self.FACT).first
            tall = "(el) => [el.clientHeight, el.scrollHeight <= el.clientHeight + 1]"
            before = box.evaluate(tall)
            box.focus()
            page.keyboard.press("Control+A")
            page.keyboard.type("Ran a rig. " * 40)
            grown = box.evaluate(tall)
            page.keyboard.press("Control+A")
            page.keyboard.type("Short")
            return before, grown, box.evaluate(tall)
        before, grown, after = self.section(look, "achievements", self.FACT)
        self.assertGreater(grown[0], before[0] * 2)
        self.assertLess(after[0], grown[0])
        self.assertTrue(grown[1] and after[1])

    def test_no_line_break_gets_into_a_fact(self):
        def look(page):
            box = page.locator(self.FACT).first
            box.focus()
            page.keyboard.press("Control+A")
            page.keyboard.type("Ran 3 rigs")
            page.keyboard.press("Enter")
            page.keyboard.press("Shift+Enter")
            typed = box.input_value()
            # Pasted, a break becomes a space, and the caret stays where typing goes on.
            page.keyboard.press("Home")
            page.evaluate("() => document.execCommand('insertText', false, 'In 2024,\\r\\nin the lab,\\n')")
            page.keyboard.type("we ")
            return typed, box.input_value(), page.evaluate("() => document.activeElement.getAttribute('aria-label')")
        self.assertEqual(self.section(look, "achievements", self.FACT), ("Ran 3 rigs", "In 2024, in the lab, we Ran 3 rigs", "Fact"))

    def test_the_headline_reads_whole_and_takes_no_break(self):
        def look(page):
            box = page.get_by_label("Headline")
            box.focus()
            page.keyboard.press("Control+A")
            page.keyboard.type("Robotics software lead, motor control and simulation. " * 4)
            page.keyboard.press("Enter")
            return box.evaluate_all(CUT), "\n" in box.input_value(), box.evaluate("(el) => el.clientHeight")
        for width in (1280, 390):
            with self.subTest(width=width):
                cut, broken, height = self.section(look, "masters", "#profile-view .profile-field textarea", width)
                self.assertEqual((cut, broken), ([], False))
                self.assertGreater(height, 40)


class InView(test_job_panel.BlockedPanel):
    """The line you're asked to check is above the bar with Save and go back to the job on it (#653)."""

    def test_the_added_line_is_above_the_save_bar(self):
        self.blocked("- Coached 77 interns.")
        place = """() => { const box = document.activeElement.getBoundingClientRect();
          return [box.top, box.bottom, document.querySelector(".profile-foot").getBoundingClientRect().top]; }"""

        def look(page, dialogs):
            page.set_viewport_size({"width": 1280, "height": 800})
            self.add_facts(page)
            page.wait_for_timeout(200)
            seen = {"as it opened": page.evaluate(place)}
            # Wherever the page stands when it's focused, the line isn't left behind the bar: here its bottom edge starts
            # just inside the window, which is where it was found.
            for width, height in ((1280, 800), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(200)
                page.evaluate("""() => { const el = document.activeElement; el.blur();
                  window.scrollBy(0, el.getBoundingClientRect().bottom - innerHeight + 2); el.focus(); }""")
                page.wait_for_timeout(100)
                seen[width] = page.evaluate(place)
            return seen
        for case, (top, bottom, bar) in self.panel(look).items():
            with self.subTest(case=case):
                self.assertGreaterEqual(top, 60)
                self.assertLessEqual(bottom, bar)
