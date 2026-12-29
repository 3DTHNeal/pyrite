"""A tool named in a draft that the sources have only under another name the terms check takes for it: C++ where they have C, or Go
where they have the word "go". Each only warns, so each table has lines that must and true ones that mustn't."""
import unittest

from support import CFG, assert_linear

import test_title_corpus as corpus
from pyrite import checks, toolnames

NO_CPP = corpus.RIVERA.sources.replace("C++", "C")
NO_C = corpus.RIVERA.sources.replace("C/C++", "C++")
GO_LIVE = ("Ran go-live support at 3 sites and handled access requests. We go far.", "Trained teams to react quickly, with swift reviews.")


def named(line, kind="letter", facts=(), sources=corpus.RIVERA.sources, posting=""):
    """What a draft's line is said to name that the sources have only in another form, and that none of it blocks."""
    sources = "\n".join([sources, *(f"- {fact}" for fact in facts)])
    errors, warnings = checks.check_text(line, kind, CFG, sources, record=corpus.RIVERA.record, posting=posting)
    assert not [error for error in errors if "your sources have" in error or "ordinary word" in error], errors
    return [w for w in warnings if ", and your sources have " in w or ", and no line of your sources does. If that's true" in w]


class MarkedNames(unittest.TestCase):
    """A name that ends in + or #, and C, which the sources have only in the other form."""

    def test_one_no_source_has_in_that_form_warns(self):
        for line, kind in (("## Skills\n- C, C++, FreeRTOS", "resume"), ("I have written C++ every day for years.", "letter"),
                           ("I have written C++17 every day for years.", "letter"), ("Yes, in C++/Python.", "answer")):
            with self.subTest(line):
                self.assertEqual(len(named(line, kind, sources=NO_CPP)), 1)
        self.assertEqual(named("I have written C++ for years.", sources=NO_CPP), [
            "Cover letter names C++ in 'I have written C++ for years.', and your sources have only C. If that's true, add it to your fact bank; "
            "if not, take it out."])

    def test_c_warns_where_the_sources_have_only_c_plus_plus(self):
        for line, kind in (("## Skills\n- C, Python", "resume"), ("- **Firmware:** C, FreeRTOS", "resume"), ("- **Languages:** Embedded C, FreeRTOS", "resume"),
                           ("I write firmware in C and Python.", "letter"), ("I write firmware in C.", "letter")):
            with self.subTest(line):
                self.assertIn("have only C++", "".join(named(line, kind, sources=NO_C)))

    def test_the_form_a_source_has_and_the_letter_for_another_thing_are_left_alone(self):
        for line, kind in (("I write firmware in C and C++.", "letter"), ("I wrote C/C++ firmware.", "letter"), ("## Skills\n- C++, FreeRTOS, CAN", "resume")):
            with self.subTest(line):
                self.assertEqual(named(line, kind, ("Wrote drivers in C/C++",)), [])
        for line in ("You raised a Series C and I like vitamin C and the C-suite.", "I worked with the C-suite, and with C-level staff, and on Series B and C.",
                     "I wrote it for plan C."):
            with self.subTest(line):
                self.assertEqual(named(line, sources=NO_C), [])
        self.assertEqual(named("I have written C++17 for years.", facts=("Wrote drivers in cpp",), sources=NO_CPP), [])


class OrdinaryWords(unittest.TestCase):
    """A tool with an ordinary word for a name, which the sources have only as the word."""

    def test_a_tool_the_sources_have_only_as_a_word_warns_once_for_a_line(self):
        self.assertEqual(named("## Skills\n- Go, Access, React, Swift", "resume", GO_LIVE), [
            "Resume names Go, Access, React and Swift in 'Go, Access, React, Swift', and your sources have 'go', 'access', 'react' and 'swift' only as "
            "ordinary words. If you've used them, add them to your fact bank; if not, take them out."])
        self.assertEqual(len(named("I wrote services in Go.", facts=GO_LIVE)), 1)
        self.assertEqual(len(named("## Skills\n- **Office:** Word, Excel", "resume", ("Kept word of mouth good and trained teams to excel",))), 1)

    def test_a_tool_on_record_or_a_word_that_isnt_one_is_left_alone(self):
        for line, kind, facts in (
                ("## Skills\n- Go, React", "resume", ("Wrote services in Go", "React, Python")),
                ("## Skills\n- Go, Rust", "resume", ("Wrote golang services on the go", "Cleaned rust", "**Languages:** Rust, Python")),
                ("## Skills\n- Welding, Scheduling, Robotics, Access control", "resume", ("Did welding, scheduling and robotics, and access control",)),
                ("Go is not my way.", "letter", ("go far with teams",))):
            with self.subTest(line):
                self.assertEqual(named(line, kind, facts), [])

    def test_another_word_is_a_tool_where_the_posting_always_has_it_with_a_capital(self):
        wrote = ("Wrote with a quill",)
        for posting, count in (("You will work with Quill and Python. We love Quill.", 1), ("You will work with a quill. We love Quill.", 0), ("", 0)):
            with self.subTest(posting):
                self.assertEqual(len(named("I tuned Quill for a year.", "answer", wrote, posting=posting)), count)
        self.assertEqual(named("I like Welding and it shows.", facts=("Did welding",), posting="Welding Engineer. Skills: Welding"), [])

    def test_the_table_stays_short(self):
        self.assertLessEqual(len(toolnames.WORDS), 40)

    def test_a_long_line_takes_linear_time(self):
        for piece in ("C++, ", "C, ", "Go and ", "in C and ", "embedded C (", "Series C ", "Go React "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.tool_warnings(f"## Skills\n- {piece * n}", f"go c {piece * n}", f"Go {piece * n}", "Resume", []),
                              200)


if __name__ == "__main__":
    unittest.main()
