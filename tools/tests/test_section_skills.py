"""Skills and terms: the approved terms, a line per group."""

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, steps

lf = support.lf


class Terms(support.ProfileSection):
    """Skills and terms, drafted from the example's profile as the page sends it."""

    def test_approving_a_term_appends_it_and_needs_a_code(self):
        result = self.draft("skills", {"add": ["Rust", "Zephyr RTOS", "CAN"]})
        self.assertTrue(lf(result, "terms").endswith("GitHub\nRust\nZephyr RTOS\n"))
        self.assertEqual(result["code"], ["approve “Rust” for every draft", "approve “Zephyr” for every draft"])
        self.assertTrue(any("a word at a time" in note for note in result["notes"]))
        self.assertIn("“CAN” is approved already.", result["notes"])

    def test_taking_a_term_off_leaves_the_others_on_its_line(self):
        (self.root / "profile" / "approved-terms.txt").write_bytes(b"# Tools\nGit, Jira Confluence\nRust\n")
        self.view = {**profile.view(), **steps.view()}
        groups = self.view["term_groups"]
        self.assertEqual(groups[0]["note"], "Tools")
        result = self.draft("skills", {"drop": [{"line": 1, "term": "Jira"}, {"line": 2, "term": "Rust"}]})
        self.assertEqual(lf(result, "terms"), "# Tools\nGit, Confluence\n")
        self.assertEqual(result["code"], [])
        with self.assertRaises(ValueError):
            self.draft("skills", {"drop": [{"line": 0, "term": "Tools"}]})
