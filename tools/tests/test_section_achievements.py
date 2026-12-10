"""Achievements: facts a line at a time, the builder that words one, and the wording rules."""

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite.sections import achievements as achievements_section

lf = support.lf


class Achievements(support.ProfileSection):
    """Achievements, drafted from the example's profile as the page sends it."""

    def fact_sections(self):
        return [{"line": s["line"], "title": s["title"],
                 "items": [{"line": i["line"], "text": i["text"]} for i in s["items"] if i["level"] == 0]}
                for s in self.view["sections"] if s["kind"] == "facts"]

    def test_facts_change_one_line_at_a_time(self):
        sections = self.fact_sections()
        sections[0]["items"][1]["text"] = "Cut motion-controller boot time from 42 s to 9 s on the production fleet"
        del sections[1]["items"][2]
        sections[1]["items"].insert(0, {"line": None, "text": "Mentored 3 interns"})
        result = self.draft("achievements", {"sections": sections})
        facts = lf(result, "facts")
        self.assertIn("- Cut motion-controller boot time from 42 s to 9 s on the production fleet\n", facts)
        self.assertIn("## Leadership\n- Mentored 3 interns\n- Managed a team of 7", facts)
        self.assertNotIn("Software lead on 3 robot launches", facts)
        self.assertEqual(result["count"], 3)
        self.assertEqual(set(result["changes"]), {"facts"})

    def test_a_new_section_goes_before_the_ones_that_approve_nothing(self):
        sections = [*self.fact_sections(), {"line": None, "title": "Patents", "items": [{"line": None, "text": "US 1,234,567"}]}]
        facts = lf(self.draft("achievements", {"sections": sections}), "facts")
        self.assertLess(facts.index("## Patents\n- US 1,234,567\n"), facts.index("## Do not use"))

    def test_sections_that_would_read_as_something_else_are_refused(self):
        for title, message in (("Do not use either", "may not claim"), ("Timeline 2", "timeline section"),
                               ("Leadership", "already")):
            sections = [*self.fact_sections(), {"line": None, "title": title, "items": [{"line": None, "text": "x"}]}]
            with self.assertRaises(ValueError) as caught:
                self.draft("achievements", {"sections": sections})
            self.assertIn(message, str(caught.exception))

    def test_a_fact_naming_a_blocked_term_is_noted(self):
        sections = self.fact_sections()
        sections[0]["items"].append({"line": None, "text": "Brought up the SkyLift 900 drive"})
        notes = self.draft("achievements", {"sections": sections})["notes"]
        self.assertTrue(any("Never mention" in note for note in notes), notes)

    def test_the_builder_writes_one_line_and_its_wording_rule(self):
        built = achievements_section.compose({"did": "Cut nightly regression time", "before": "6 hours", "after": "50 minutes",
                               "where": "on the shared CI farm", "role": "Senior Firmware Engineer"})
        self.assertEqual(built["text"], "Cut nightly regression time from 6 hours to 50 minutes on the shared CI farm")
        self.assertEqual(built["flags"], [])
        sections = self.fact_sections()
        sections[0]["items"].append({"line": None, "text": built["text"]})
        result = self.draft("achievements", {"sections": sections, "wording": [{"keep": built["where"], "fact": built["text"]}]})
        notes = lf(result, "run_notes")
        self.assertIn('in a pilot of 8 engineers".\n  - Keep “on the shared CI farm” with “Cut nightly regression time', notes)
        self.save(result)
        self.assertEqual(len(self.view["wording"]), 2)

    def test_the_builder_flags_what_reads_badly(self):
        flags = achievements_section.compose({"did": "Helped significantly", "after": "30%", "role": "Senior Firmware Engineer"})["flags"]
        self.assertEqual(len(flags), 2, flags)
        flags = achievements_section.compose({"did": "Managed the bench", "after": "212 tests", "role": "Senior Firmware Engineer"})["flags"]
        self.assertTrue(any("management title" in flag for flag in flags), flags)
        self.assertEqual(achievements_section.compose({"did": "Led 3 launches", "role": "Firmware Engineering Manager"})["flags"], [])

    def test_wording_rules_start_run_notes_when_there_are_none(self):
        self.assertEqual(achievements_section._add_wording("", ["Keep “x” with “y”."]), "# Run notes\n\n- **Wording:**\n  - Keep “x” with “y”.\n")
        self.assertIn("\n- **Wording:**\n  - r\n", achievements_section._add_wording("# Run notes\n\n- **Who:** me\n", ["r"]))
