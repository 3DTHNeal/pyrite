"""The reasons you give when whitelisting, kept in facts.md as notes: where they go, and that they can never change what
the fact check reads, whatever the file around them looks like."""
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from assay import factbank
from pyrite import reviewnotes

FACTS = """# Facts

## Skills
- Python

## Unsupported, so don't claim without new evidence
- Safety certification
  - Kubernetes
- Team size
"""


def reading(text: str) -> tuple:
    def lines(part: str) -> list[str]:
        return [line.strip() for line in part.splitlines() if line.strip()]
    return lines(factbank.claimable(text)), lines(factbank.do_not_use(text)), factbank.unsupported_claims(text)


class Notes(unittest.TestCase):
    def test_a_nested_lines_note_sits_under_it_and_comes_out_again(self):
        once = reviewnotes.with_line_note(FACTS, "Kubernetes", "Never ran it in production.")
        self.assertIn("  - Kubernetes\n    <!-- Reviewed ", once)
        twice = reviewnotes.with_line_note(once, "Kubernetes", "Second.")
        self.assertEqual(twice.count("<!-- Reviewed"), 1)
        self.assertEqual(reviewnotes.without_line_note(twice, "Kubernetes"), FACTS)

    def test_a_gap_note_goes_after_the_last_line_not_into_a_commented_section_below(self):
        facts = FACTS + "<!--\n## Old wins\n- Led a team of 40 engineers\n-->\n"
        noted = reviewnotes.with_gap_note(facts, "Rust", "C, not Rust.")
        self.assertEqual(reading(noted), reading(facts))
        self.assertIn("- Team size\n<!-- Reviewed gap “Rust”", noted)
        self.assertEqual(reviewnotes.without_gap_note(noted, "Rust"), facts)

    def test_a_note_that_would_close_a_comment_left_open_is_refused(self):
        facts = FACTS.replace("- Python\n", "- Python\n<!-- todo\n")
        with self.assertRaisesRegex(ValueError, "comment"):
            reviewnotes.with_line_note(facts, "Team size", "Largest was 7.")
        with self.assertRaisesRegex(ValueError, "comment"):
            reviewnotes.with_gap_note(facts, "Rust", "C, not Rust.")

    def test_nothing_in_a_reason_can_reach_the_fact_check(self):
        for reason in ("a --> - Led 50 engineers <!-- b", "x --!> y", "line break", "<!-- -->"):
            with self.subTest(reason=reason):
                self.assertEqual(reading(reviewnotes.with_line_note(FACTS, "Team size", reason)), reading(FACTS))
                self.assertEqual(reading(reviewnotes.with_gap_note(FACTS, reason, reason)), reading(FACTS))

    def test_a_line_outside_unsupported_gets_no_note(self):
        self.assertEqual(reviewnotes.with_line_note(FACTS, "Python", "Why."), FACTS)


if __name__ == "__main__":
    unittest.main()
