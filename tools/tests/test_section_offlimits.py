"""Off limits: what's never to be named and what's not true, and the patterns that block them."""
import re
import tomllib

import support  # Points Pyrite at a throwaway workspace before it loads.

from assay.names import term_pattern
from pyrite import factsdoc, profile, steps

lf = support.lf


class OffLimits(support.ProfileSection):
    """Off limits, drafted from the example's profile as the page sends it."""

    def test_a_contraction_denies_in_the_test_box_of_a_workspace_from_the_old_example(self):
        # The example had "n't\b", a backspace to TOML, until #377. The test box reads it as written.
        path = self.root / "profile" / "search.toml"
        text = path.read_text(encoding="utf-8")
        self.assertIn("\"n't\\\\b\"", text)
        path.write_text(text.replace("\"n't\\\\b\"", "\"n't\\b\""), encoding="utf-8")
        self.load()
        tested = self.draft("offlimits", {"test": "I haven't worked under ISO 26262 yet."})["preview"]["test"]
        self.assertFalse(tested["blocked"], tested)

    def test_a_list_with_a_word_boundary_in_double_quotes_still_takes_a_block_and_an_unblock(self):
        # Doctor says such a list needs no change, so blocking and unblocking have to work on it (#407).
        path = self.root / "profile" / "search.toml"
        text = path.read_text(encoding="utf-8")
        line = next(row for row in text.splitlines() if row.startswith("forbidden = "))
        path.write_text(text.replace(line, 'forbidden = ["Bluebird", "Falconer", "\\bhives?\\b", "SkyLift"]'),
                        encoding="utf-8")
        self.load()
        result = self.draft("offlimits", {"never": {"add": ["Project Osprey"]}})
        self.assertNotIn("error", result)
        self.assertIn('"\\bhives?\\b", "SkyLift",', lf(result, "config"))
        result = self.draft("offlimits", {"never": {"drop_patterns": ["SkyLift"]}})
        self.assertNotIn("error", result)
        self.assertIn('forbidden = ["Bluebird", "Falconer", "\\bhives?\\b"]', lf(result, "config"))
        self.assertEqual(result["code"], ["unblock the never mention pattern “SkyLift”"])

    def test_blocking_a_term_writes_the_line_and_the_pattern(self):
        result = self.draft("offlimits", {"never": {"add": ["Project Osprey"]}, "test": "Shipped Project-Ospreys."})
        self.assertIn("- Customer names\n- Project Osprey\n", lf(result, "facts"))
        forbidden = tomllib.loads(lf(result, "config"))["guard"]["forbidden"]
        self.assertEqual(forbidden[-1], "\\bProject[\\s-]?Ospreys?\\b")
        self.assertTrue(result["preview"]["test"]["blocked"])
        self.assertEqual(result["code"], [])

    def test_a_term_already_blocked_is_only_noted(self):
        result = self.draft("offlimits", {"never": {"add": ["Falconer"]}})
        self.assertEqual(result["changes"], {})
        self.assertIn("“Falconer” is blocked already.", result["notes"])

    def test_a_figure_already_blocked_in_another_spelling_is_only_noted(self):
        # Each added a second pattern, and so a second finding in every draft that has the figure.
        for first, second in (("margin of 35%", "margin of 35 percent"), ("margin of 35 percent", "margin of 35%")):
            for kind in ("never", "nottrue"):
                with self.subTest(first, second=second, kind=kind):
                    result = self.draft("offlimits", {kind: {"add": [first, second]}})
                    self.assertIn(f"“{second}” is blocked already.", result["notes"])
                    self.assertIn(first, lf(result, "facts"))
                    self.assertNotIn(second, lf(result, "facts"))
                    self.assertEqual(result["preview"]["patterns"][kind][-1], term_pattern(first))

    def test_a_listed_but_unblocked_term_gets_only_a_pattern(self):
        facts = profile.read("facts").replace("- Customer names", "- Customer names, such as Globex")
        (self.root / "profile" / "facts.md").write_bytes(facts.encode())
        self.view = {**profile.view(), **steps.view()}
        # Blocked by name already: the test box shows it, as a draft's check would.
        self.assertEqual(self.view["off_limits_lists"]["by_name"], {"blocked": ["Globex"], "shared": []})
        tested = self.draft("offlimits", {"test": "Shipped it for Globex."})["preview"]["test"]
        self.assertTrue(tested["blocked"])
        result = self.draft("offlimits", {"never": {"add": ["Globex"]}})
        self.assertEqual(set(result["changes"]), {"config"})
        self.assertEqual(result["preview"]["by_name"], {"blocked": [], "shared": []})

    def test_a_listed_name_your_sources_also_state_is_shown_as_not_blocked(self):
        facts = profile.read("facts").replace("- Customer names", "- Customer names, such as Globex").replace(
            "- Hired 4 engineers", "- Ran the Globex pilot\n- Hired 4 engineers")
        (self.root / "profile" / "facts.md").write_bytes(facts.encode())
        self.view = {**profile.view(), **steps.view()}
        self.assertEqual(self.view["off_limits_lists"]["by_name"], {"blocked": [], "shared": ["Globex"]})
        self.assertFalse(self.draft("offlimits", {"test": "Shipped it for Globex."})["preview"]["test"]["blocked"])

    def test_taking_something_off_needs_a_code(self):
        line = self.view["off_limits_lists"]["nottrue"]["items"][0]["line"]
        result = self.draft("offlimits", {"nottrue": {"drop_items": [line], "drop_patterns": ["ISO 26262"]}})
        self.assertNotIn("Safety certification, including ISO 26262", lf(result, "facts"))
        self.assertEqual(len(result["code"]), 2, result["code"])

    def test_a_line_and_one_nested_under_it_taken_off_together_take_no_other(self):
        doc = factsdoc.Doc("## Do not use\n- Project Nimbus\n  - Nimbus mark two\n- Acme Data\n- Quill\n")
        plan = steps.Plan()
        for start, end in ((1, 3), (2, 3), (1, 3)):
            plan.delete(start, end)
        plan.apply(doc)
        self.assertEqual(doc.render(), "## Do not use\n- Acme Data\n- Quill\n")

    def test_a_term_for_the_unsupported_list_goes_there(self):
        result = self.draft("offlimits", {"nottrue": {"add": ["Kubernetes"]}})
        self.assertIn("- Percentages for fleet uptime or field defect rates\n- Kubernetes\n", lf(result, "facts"))
        self.assertIn("  '\\bKubernetes\\b',\n]", lf(result, "config"))

    def test_patterns_that_would_block_everything_or_your_name_are_refused(self):
        for edits, message in (({"never": {"add_patterns": ["x?"]}}, "every draft"),
                               ({"never": {"add_patterns": ["(unclosed"]}}, "isn't a pattern"),
                               ({"never": {"add": ["Rivera"]}}, "your own name")):
            with self.assertRaises(ValueError) as caught:
                self.draft("offlimits", edits)
            self.assertIn(message, str(caught.exception))

    def test_term_patterns_catch_how_people_write_the_term(self):
        pattern = term_pattern("SkyLift 900")
        for text in ("SkyLift 900", "skylift-900", "SkyLift900"):
            self.assertTrue(re.search(pattern, text, re.I), text)
        self.assertFalse(re.search(term_pattern("the Hive"), "archive", re.I))
        self.assertTrue(re.search(term_pattern("C++"), "Wrote C++ daily", re.I))
