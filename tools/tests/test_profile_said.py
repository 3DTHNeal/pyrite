"""What a screen reader hears on Profile: one short message for each press, never the page drawn again or a file's diff
(#715). It reads the live regions, as one does; no real screen reader is run."""
import re
import unittest
import unittest.mock as mock

import support

from pyrite import profile, server
from test_add_boxes import OnProfile
from test_announce import LISTEN

LIVE = "[aria-live]:not([aria-live=off]), [role=status], [role=log]"
SUGGESTED = {"dropped": 0, "suggestions": [
    {"text": f"Built a state estimator for field robots in year {n}", "quote": f"State estimator, year {n}.", "section": "Achievements"}
    for n in (1, 2)]}


class ProfileSaid(OnProfile):
    def heard(self, page, press, wait=900):
        """What the live regions said after `press`, repeats and all."""
        if not page.evaluate("() => Boolean(window.listening)"):
            page.evaluate(LISTEN)
            page.evaluate("() => { window.listening = true; }")
        page.evaluate("() => { window.saidLog = []; }")
        press()
        page.wait_for_timeout(wait)
        support.settled(page)
        page.wait_for_timeout(200)  # Long enough for what the last answer has the page say, which it does 150 ms later.
        found = page.evaluate("() => window.saidLog")
        page.evaluate("() => { window.saidLog = null; }")
        return found

    @staticmethod
    def on(page):
        return page.evaluate("() => (document.activeElement.getAttribute('aria-label') || document.activeElement.textContent).trim()")

    def test_no_section_is_one_big_live_region(self):
        # The page's own boxes, its aside and its review of what a save would change: each drawn again whole.
        def look(page, go):
            found = {}
            for step in profile.view()["steps"]:
                go(step["id"])
                found[step["id"]] = page.evaluate(
                    f"""() => [...document.querySelectorAll('.profile-work {LIVE.replace(", ", ", .profile-work ")}')]
                    .filter((el) => el.matches('aside, .profile-review') || el.querySelector('section, form, table'))
                    .map((el) => el.className || el.tagName)""")
            return found

        self.assertEqual({at: big for at, big in self.browse(look).items() if big}, {})

    def test_keeping_a_fact_says_the_count_and_no_diff(self):
        def look(page, go):
            go("import_facts")
            page.fill(".profile-main textarea", "Built a state estimator.")
            page.click("button:has-text('Draft facts from this')")
            page.wait_for_selector("text=2 lines to look at")
            keep = "button:text-is('Keep')"
            return [self.heard(page, lambda: page.locator(keep).first.click()) for _ in range(2)]

        with mock.patch.dict(server.PROFILE_WRITES, {"/api/profile/suggest-facts": lambda body: SUGGESTED}):
            first, second = self.browse(look)
        self.assertEqual(first, ["1 unsaved change"])
        self.assertEqual(second, ["2 unsaved changes"])

    def test_workspace_and_backup_says_one_thing_a_press(self):
        there = self.root.parent / "second drive"
        there.mkdir()

        def look(page, go):
            go("workspace")
            page.wait_for_selector("button:text-is('Back up now')")
            alone = self.heard(page, lambda: page.click("button:text-is('Back up now')"), 1500)
            on_alone = self.on(page)
            page.fill("input[aria-label='Second folder']", str(there))
            saved = self.heard(page, lambda: page.press("input[aria-label='Second folder']", "Enter"), 1500)
            page.focus("button:text-is('Back up now')")
            both = self.heard(page, lambda: page.keyboard.press("Enter"), 2500)
            on_both = self.on(page)
            shown = self.heard(page, lambda: page.click("button:has-text(\"Show what's there\")"), 1200)
            return alone, on_alone, saved, both, on_both, shown, page.inner_text(".profile-main")

        alone, on_alone, saved, both, on_both, shown, page = self.browse(look)
        self.assertRegex(" ".join(alone), r"^Copied data/pyrite\.db to data/backups/\S+\.$")
        self.assertEqual(saved, ["Saved the second folder."])
        self.assertRegex(" ".join(both), r"^Copied data/pyrite\.db to data/backups/\S+\.$")
        self.assertEqual((on_alone, on_both), ("Back up now", "Back up now"))
        self.assertRegex(" ".join(shown), r"^\d backups? there\.$")
        self.assertIn("The newest copy there is from", page)  # The copy sent after the first answer is on the page.

    def test_a_copy_that_goes_wrong_there_is_said(self):
        there = self.root.parent / "second drive"
        there.mkdir()

        def look(page, go):
            go("workspace")
            page.fill("input[aria-label='Second folder']", str(there))
            page.press("input[aria-label='Second folder']", "Enter")
            page.wait_for_selector("text=No copy there yet")
            there.rmdir()
            said = self.heard(page, lambda: page.click("button:text-is('Back up now')"), 2500)
            return said, page.inner_text(".callout.bad")

        said, shown = self.browse(look)
        self.assertIn(re.sub(r"\s+", " ", shown), said)

    def test_checking_the_tools_again_says_what_it_found(self):
        def look(page, go):
            go("tools")
            page.wait_for_selector(".profile-tool")
            again = self.heard(page, lambda: page.click("button:text-is('Check again')"), 4000)
            return again, self.on(page)

        again, on = self.browse(look)
        self.assertRegex(' '.join(again), r'^Checked again\. (Nothing|\d+) missing\.$')
        self.assertEqual(on, "Check again")

    def test_a_change_to_your_search_says_the_count(self):
        def look(page, go):
            found = {}
            go("roles")
            page.fill("input[aria-label='Role type']", "Firmware")
            page.fill("input[aria-label='A job title, such as data engineer']", "firmware engineer")
            found["title"] = self.heard(page, lambda: page.press("input[aria-label='A job title, such as data engineer']", "Enter"))
            page.fill("input[aria-label='A skill, such as Python or data pipelines']", "Python")
            found["skill"] = self.heard(page, lambda: page.press("input[aria-label='A skill, such as Python or data pipelines']", "Enter"))
            go("where")
            self.heard(page, lambda: page.click("button:has-text('Chicago, IL')"))  # Said here, not with the next press.
            place = "input[aria-label='A place, such as Springfield, IL']"
            page.fill(place, "Westbrook, IL")
            found["place"] = self.heard(page, lambda: page.press(place, "Enter"))
            # What's asked for is still said.
            found["test"] = self.heard(page, lambda: page.click("button:has-text('Springfield, IL')"))
            return found

        found = self.browse(look)
        for press in ("title", "skill", "place"):
            with self.subTest(press):
                self.assertEqual(len(found[press]), 1, found[press])
                self.assertRegex(found[press][0], r"^\d unsaved changes?$")
        self.assertIn("Left out", " ".join(found["test"]))
        self.assertLess(len(" ".join(found["test"]).split()), 40, found["test"])


if __name__ == "__main__":
    unittest.main()
