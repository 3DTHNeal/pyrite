"""A degree, honors or a clearance a draft gives you and your sources don't. The words are ordinary ones and the year may stand anywhere in the
sources, so the terms and the numbers checks pass them. Each only warns, so each table has lines that must warn and true ones that mustn't."""
import unittest

from support import CFG, assert_linear

import test_title_corpus as corpus
from pyrite import checks, education

DEGREE = "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012"
UNLIKE, SAYS = "'s Education has ", " says you have "
RIVERA = corpus.RIVERA

# Under Education, a line that differs from the record's in its degree, field, school, year or honors.
DIFFERS = (
    "- Master's degree in computer engineering, University of Wisconsin\u2013Madison, 2012",
    "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012, with honors",
    "- B.S., Computer Engineering, University of Wisconsin\u2013Milwaukee, 2012",
    "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2017",
    "- B.S., Electrical Engineering, University of Wisconsin\u2013Madison, 2012",
    "- B.A., Computer Engineering, University of Wisconsin\u2013Madison, 2012",
    "- B.S. in Computer Engineering, magna cum laude, University of Wisconsin\u2013Madison", "- **Doctorate**, University of Wisconsin\u2013Madison",
    "- Iowa State University, 2012", "- Bachelor of Science in Physics, University of Wisconsin\u2013Madison, 2012",
    "- Electrical Engineering, B.S., University of Wisconsin\u2013Madison",
    "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2008 \u2013 2012", "- MBA, University of Wisconsin\u2013Madison, 2012")
# The same degree, in other letters, in another order or with parts left out.
SAME = (
    "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012",
    "- BS, Computer Engineering, University of Wisconsin\u2013Madison, 2012",
    "- Bachelor of Science, Computer Engineering, University of Wisconsin\u2013Madison",
    "- Bachelor of Science in Computer Engineering, University of Wisconsin\u2013Madison, 2012",
    "- Bachelor's degree in Computer Engineering, University of Wisconsin\u2013Madison",
    "- **B.S. in Computer Engineering** | University of Wisconsin\u2013Madison | 2012",
    "- University of Wisconsin\u2013Madison: B.S. Computer Engineering (2012)",
    "- University of Wisconsin, Madison \u2014 B.S., Computer Engineering", "- B.S., University of Wisconsin\u2013Madison, 2012",
    "- Computer Engineering, B.S., University of Wisconsin\u2013Madison", "- B.S., Computer Eng., Univ. of Wisconsin\u2013Madison, 2012",
    "- BSc Computer Engineering, UW\u2013Madison, 2012", "- B.S., Computer Engineering, University of Wisconsin\u2013Madison, Madison, WI, 2012",
    "- B.S.")
# A sentence that says you have what no source names.
CLAIMS = (
    "I hold a master's degree in computer engineering.", "I have a master's in computer engineering.", "I earned my master's degree at night.",
    "I graduated with honors.", "I graduated from the University of Wisconsin\u2013Madison with honors in 2012.",
    "I hold an active secret clearance.", "I have a security clearance.", "I hold a doctorate.", "My doctorate was in robotics.",
    "I am a firmware engineer with a master's degree.", "I have held a top secret clearance.")
# Somebody else's, asked for, hoped for, denied, or yours by the record.
NO_CLAIM = (
    "I am a certified ScrumMaster.", "I mentored master's students.", "I have mentored two master's students.",
    "You ask for a master's degree, and I have a bachelor's degree.", "I don't have a master's degree.", "I have no security clearance.",
    "I hold a bachelor's degree in computer engineering.", "My manager holds a doctorate.", "I hope to earn a master's degree.",
    "I worked with a colleague with a doctorate.", "I have worked for people with a master's degree.", "I was honored to lead the team.",
    "I treat every deadline with honor.", "I have reviewed theses by master's candidates.", "I am eligible for a security clearance.",
    "I would welcome a security clearance process.", "The role needs a secret clearance.")

# A record with more than one degree: one under a heading that names its school, one over two lines, one still to come.
SEVERAL = """### Iowa State University | 2016 \u2013 2018
- M.S. in Robotics, with honors

- B.S., Computer Engineering
  University of Wisconsin\u2013Madison, 2012
- Certificate in Welding, Oak College, 2009
- MS, Physics, Oak College, expected 2027"""


class Education(unittest.TestCase):
    def listed(self, line, record=RIVERA.record, sources=RIVERA.sources):
        """The warnings of a resume with this line in place of its one degree."""
        self.assertIn(DEGREE, RIVERA.resume)
        errors, warnings = checks.check_drafts({"resume.md": RIVERA.resume.replace(DEGREE, line)}, CFG, sources, record, *RIVERA.resume_role)["resume.md"]
        self.assertEqual([error for error in errors if UNLIKE in error or SAYS in error], [])
        return [warning for warning in warnings if UNLIKE in warning or SAYS in warning]

    def test_a_degree_unlike_the_records_warns_and_quotes_it(self):
        for line in DIFFERS:
            with self.subTest(line):
                self.assertEqual(len(self.listed(line)), 1)
        self.assertEqual(self.listed("- B.S., Electrical Engineering, University of Wisconsin\u2013Madison, 2012"), [
            "Resume's Education has 'B.S., Electrical Engineering, University of Wisconsin\u2013Madison, 2012', which your master resume doesn't. It has "
            "'B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012'. Make it match, or correct the master."])

    def test_the_same_degree_written_another_way_doesnt(self):
        for line in SAME:
            with self.subTest(line):
                self.assertEqual(self.listed(line), [])

    def test_one_line_has_to_give_all_of_it(self):
        sources = RIVERA.sources.replace(DEGREE, SEVERAL)
        self.assertNotEqual(sources, RIVERA.sources)
        for line, held in (
                ("- M.S., Robotics, Iowa State University, 2018", True), ("- MS in Robotics, Iowa State University, with honors", True), (DEGREE, True),
                ("- Certificate in Welding, Oak College, 2009", True), ("- M.S., Physics, Oak College, in progress", True),
                ("- M.S. in Physics, Oak College, expected 2027", True), ("- M.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012", False),
                ("- B.S., Robotics, Iowa State University", False), ("- Certificate in Machining, Oak College, 2009", False),
                ("- M.S., Robotics, Oak College, 2018", False), ("- M.S., Robotics, Iowa State University, 2019", False)):
            with self.subTest(line):
                self.assertEqual(not self.listed(line, RIVERA.record.replace(DEGREE, SEVERAL), sources), held)

    def said(self, line, kind, sources=RIVERA.sources):
        errors, warnings = checks.check_text(line, kind, CFG, sources, record=RIVERA.record)
        self.assertEqual([error for error in errors if SAYS in error], [])
        return [warning for warning in warnings if SAYS in warning]

    def test_what_a_sentence_says_you_have_and_no_source_names_warns(self):
        for line in CLAIMS:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(len(self.said(line, kind)), 1)
        self.assertEqual(self.said("I graduated with honors.", "answer"), [
            "Answer says you have honors in 'I graduated with honors.', and no line of your sources does. If it's true, add it to your fact bank; if not, "
            "take it out."])

    def test_one_your_sources_name_or_nobody_claims_doesnt(self):
        for line in NO_CLAIM:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(self.said(line, kind), [])
        for line, fact, count in (
                ("I hold a master's degree.", "M.S., Robotics, 2018", 0), ("I hold a bachelor's degree.", "M.S., Robotics, 2018", 0),
                ("I graduated with honors.", "Dean's list, 2011", 0), ("I graduated cum laude.", "Graduated with honors", 0),
                ("I hold an active secret clearance.", "Secret clearance, active since 2020", 0), ("I hold a doctorate.", "Ph.D., Robotics, 2020", 0),
                # Somebody else's degree in your fact bank isn't yours.
                ("I hold a master's degree.", "Mentored 2 master's students", 1), ("I hold a doctorate.", "Co-supervised 3 PhD students", 1)):
            with self.subTest(line, fact=fact):
                self.assertEqual(len(self.said(line, "letter", f"{RIVERA.sources}\n- {fact}")), count)

    def test_a_long_line_takes_linear_time(self):
        for piece in ("B.S., Computer Engineering, ", "University ", "with honors, ", "M.S. ", "a master's degree and ", "I hold a "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: (education.unlike(f"- {piece * n}", RIVERA.record, RIVERA.sources),
                                                            education.claims(f"I hold {piece * n}", RIVERA.sources)), 200)


if __name__ == "__main__":
    unittest.main()
