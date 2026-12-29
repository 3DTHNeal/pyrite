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
    "I am a firmware engineer with a master's degree.", "I have held a top secret clearance.",
    "I finished my master's degree in the fall.", "I started at Oak College and I have a master's degree.", "I hold a master's degree and start my own firm.")
# Somebody else's, asked for, hoped for, denied, or yours by the record.
NO_CLAIM = (
    "I am a certified ScrumMaster.", "I mentored master's students.", "I have mentored two master's students.",
    "You ask for a master's degree, and I have a bachelor's degree.", "I don't have a master's degree.", "I have no security clearance.",
    "I hold a bachelor's degree in computer engineering.", "My manager holds a doctorate.", "I hope to earn a master's degree.",
    "I worked with a colleague with a doctorate.", "I have worked for people with a master's degree.", "I was honored to lead the team.",
    "I treat every deadline with honor.", "I have reviewed theses by master's candidates.", "I am eligible for a security clearance.",
    "I would welcome a security clearance process.", "The role needs a secret clearance.",
    # Under way, still to come, or not yours to hold.
    "I hold a bachelor's degree and am working on my master's degree.", "I start my master's degree in the fall.", "I have started a master's degree.",
    "My next step is a master's degree.", "My goal is a doctorate.", "I hold neither a master's nor a doctorate.", "I have begun the security clearance process.",
    "Precepted nurses with a master's degree.", "I studied with honors students.")

# The record's degree in letters that hold its field, then the same degree spelled out, and one it doesn't give.
SPELLED_OUT = (
    ("BSN, Oak College, 2017", "Bachelor of Science in Nursing, Oak College, 2017", "Bachelor of Science in Biology, Oak College, 2017"),
    ("B.S.N., Oak College, 2017", "B.S. in Nursing, Oak College, 2017", "B.S. in Nursing, Oak College, 2019"),
    ("MSN, Oak College", "Master of Science in Nursing, Oak College", "Master of Science in Public Health, Oak College"),
    ("BSEE, Oak College", "B.S. in Electrical Engineering, Oak College", "B.S. in Mechanical Engineering, Oak College"),
    ("BSME, Oak College", "Bachelor of Science in Mechanical Engineering, Oak College", "M.S. in Mechanical Engineering, Oak College"),
    ("BSCS, Oak College", "B.S., Computer Science, Oak College", "B.S., Computer Engineering, Oak College"),
    ("BSBA, Oak College", "B.S. in Business Administration, Oak College", "MBA, Oak College"),
    ("BSW, Oak College", "Bachelor of Social Work, Oak College", "Master of Social Work, Oak College"),
    ("ADN, Oak College", "Associate Degree in Nursing, Oak College", "Bachelor of Science in Nursing, Oak College"),
    ("A.A.S., Welding, Oak College", "Associate of Applied Science in Welding, Oak College", "Associate of Applied Science in Nursing, Oak College"),
    ("B.Tech, Mechanical, Oak College", "Bachelor of Technology in Mechanical, Oak College", "Bachelor of Technology in Civil, Oak College"),
    ("Culinary Arts Certificate, Oak College, 2020", "Certificate in Culinary Arts, Oak College, 2020", "Certificate in Culinary Management, Oak College, 2020"),
    ("High School Diploma, Oak High School, 2013", "Oak High School, diploma, 2013", "Pine High School, diploma, 2013"),
    ("GED, 2017", "High school equivalency (GED), 2017", "High school equivalency (GED), 2019"),
    ("Oak College, Reno, NV. B.A. in Mathematics, 2015", "B.A. in Mathematics, Oak College, 2015", "B.A. in Physics, Oak College, 2015"))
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

    def test_letters_that_hold_a_field_give_it_spelled_out(self):
        for held, same, other in SPELLED_OUT:
            record, sources = (text.replace(DEGREE, f"- {held}") for text in (RIVERA.record, RIVERA.sources))
            for line, count in ((held, 0), (same, 0), (other, 1)):
                with self.subTest(held, line=line):
                    self.assertEqual(len(self.listed(f"- {line}", record, sources)), count)

    def test_two_degrees_on_one_line_are_each_held_to_the_record(self):
        sources = RIVERA.sources.replace(DEGREE, SEVERAL)
        for line, count in (("- M.S., Robotics, Iowa State University. B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012", 0),
                            ("- M.S., Robotics, Iowa State University | B.S., Computer Engineering, 2012", 0),
                            ("- M.S., Robotics, Iowa State University. B.S., Electrical Engineering, 2012", 1),
                            ("- M.S., Robotics, Iowa State University. B.S., Computer Engineering. Physics", 1)):
            with self.subTest(line):
                self.assertEqual(len(self.listed(line, RIVERA.record.replace(DEGREE, SEVERAL), sources)), count)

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


class Standing(unittest.TestCase):
    """Whether you may work somewhere, and hold a clearance: only you know, so a draft that says so where no source does warns."""

    ONLY_YOU = "Only you can say that."
    # (the line, what it's said to say)
    CLAIMED = (
        ("I am a US citizen and do not need sponsorship.", "you're a US citizen and you don't need sponsorship"), ("I hold a green card.", "you have a green card"),
        ("I am legally authorized to work in the US.", "you're authorized to work"), ("I am a permanent resident.", "you're a permanent resident"),
        ("I'm a citizen of Canada and would need sponsorship.", "you're a citizen and you need sponsorship"),
        ("I am on an H-1B visa.", "you're on a visa or need one"), ("I became an American citizen in 2020.", "you're an American citizen"),
        ("No sponsorship needed.", "you don't need sponsorship"), ("I will not require visa sponsorship now or in the future.", "you don't need sponsorship"),
        ("I have the right to work in the UK.", "you're authorized to work"), ("I am eligible to work in the United States.", "you're authorized to work"),
        ("I graduated in 2012, am a US citizen, and write firmware.", "you're a US citizen"), ("I hold dual citizenship.", "you're a citizen"),
        ("Firmware engineer, U.S. citizen, authorized to work in the United States without sponsorship.",
         "you're a U.S. citizen, you don't need sponsorship and you're authorized to work"))
    CLEARED = ("I have an active clearance.", "I am cleared at the secret level.", "I hold a secret clearance.", "US citizen with an active clearance.")
    # Somebody else's, work done on it, or the word for another thing.
    NOT_YOURS = (
        "I like your visa sponsorship program.", "I helped 40 nurses with green card applications.",
        "I processed visa sponsorship cases and led sponsorship of the hackathon.", "I set clearance between the gears to 0.2 mm.",
        "You ask for a US citizen, and I can answer that on the form.", "I built Visa payments for citizen developers.", "I have no security clearance.",
        "I am authorized to work on live circuits.", "I am eager to work with you.", "Cleared a backlog of 60 defects.",
        "I am eligible for a security clearance.", "The clearance process is familiar to me.", "I would welcome a security clearance process.")

    def said(self, line, kind="letter", fact=""):
        errors, warnings = checks.check_text(line, kind, CFG, f"{RIVERA.sources}\n- {fact}", record=RIVERA.record)
        self.assertEqual([error for error in errors if self.ONLY_YOU in error], [])
        return [warning for warning in warnings if self.ONLY_YOU in warning]

    def test_what_no_source_says_of_you_warns_in_every_draft(self):
        for line, says in self.CLAIMED:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    found = self.said(line, kind)
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f" says {says} in ", found[0])
        self.assertEqual(self.said("I hold a green card."), [
            "Cover letter says you have a green card in 'I hold a green card.', and no line of your sources does. Only you can say that."])

    def test_a_clearance_is_said_once_however_its_put(self):
        for line in self.CLEARED:
            with self.subTest(line):
                warnings = checks.check_text(line, "letter", CFG, RIVERA.sources, record=RIVERA.record)[1]
                self.assertEqual(len([w for w in warnings if "clearance, and" in w or "a clearance in" in w or "a security clearance in" in w]), 1, warnings)

    def test_somebody_elses_or_another_thing_by_the_name_doesnt(self):
        for line in self.NOT_YOURS:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(self.said(line, kind), [])

    def test_a_source_that_has_it_settles_it_and_one_that_says_the_opposite_doesnt(self):
        for line, fact, count in (
                ("I am a US citizen and need no sponsorship.", "US citizen", 0),
                ("I am authorized to work in the US.", "Work authorization: US citizen, no sponsorship needed", 0),
                ("I have an active clearance.", "Secret clearance, active", 0), ("I hold a green card.", "Permanent resident since 2019", 0),
                ("I do not need sponsorship.", "Needs H-1B sponsorship", 1), ("I am a US citizen.", "Permanent resident since 2019", 1),
                ("I am a US citizen.", "Not a US citizen", 1), ("I hold a green card.", "Helped 40 nurses with green card applications", 1)):
            with self.subTest(line, fact=fact):
                self.assertEqual(len(self.said(line, fact=fact)), count)

    def test_another_countrys_another_levels_or_somebody_elses_doesnt_settle_it(self):
        for fact, line, count in (
                ("Canadian citizen", "I am a U.S. citizen.", 1), ("Citizen of Canada", "I am an American citizen.", 1),
                ("Canadian citizen", "I am authorized to work in the United States and need no sponsorship.", 1),
                ("Authorized to work in Canada", "I am authorized to work in the United States.", 1), ("Right to work in the UK", "I may be new, and I am eligible to work in the US.", 1),
                ("Canadian citizen", "I need no sponsorship.", 1), ("US citizen", "I am authorized to work in the US and Canada.", 1),
                ("Checked each customer's U.S. citizen status", "I am a U.S. citizen.", 1), ("Processed Secret clearance renewals", "I hold a Secret clearance.", 1),
                ("Secret clearance, lapsed in 2019", "I hold an active Top Secret clearance.", 1), ("Secret clearance, lapsed in 2019", "I hold an active Secret clearance.", 1),
                ("Secret clearance", "I hold a Top Secret clearance.", 1), ("Top Secret clearance", "I hold a TS/SCI clearance.", 1),
                ("Work permit expired in 2019", "I have a work permit.", 1), ("CPT and ICD-10 coding", "I have a work visa.", 1),
                ("Citizenship: Canada", "I am a US citizen.", 1), ("Dual citizen of Canada and France", "I am a U.S. citizen.", 1),
                ("US citizen", "I am a citizen of the US and Canada.", 1), ("Helped each H-1B visa holder with forms", "I am on an H-1B visa.", 1),
                # A label or a noun that says it.
                ("Citizenship: United States", "I am a US citizen.", 0), ("Citizenship: Canadian", "I am a Canadian citizen.", 0),
                ("Citizenship: U.S. and Canada", "I am a US citizen.", 0), ("Dual citizen of Canada and the United States", "I am a U.S. citizen.", 0),
                ("Dual citizen of the United States and Canada", "I am a Canadian citizen.", 0), ("H-1B visa holder", "I am on an H-1B visa.", 0),
                ("Visa status: H-1B", "I am on an H-1B visa.", 0), ("H-1B visa", "I am on an H-1B visa.", 0),
                # The same thing in other words, less of it, or with a part neither side gives.
                ("Canadian citizen", "I am a citizen of Canada.", 0), ("Canadian citizen", "I am authorized to work in Canada.", 0),
                ("United States citizen", "I'm a US citizen and can work in the United States without sponsorship.", 0),
                ("Citizen of the United States", "As an American citizen, I need no sponsorship.", 0), ("Authorized to work in the U.S.", "I am authorized to work in Ohio.", 0),
                ("Authorized to work without sponsorship", "I am authorized to work in the United States without sponsorship.", 0),
                ("US and Canadian citizen", "I am authorized to work in Canada.", 0), ("US and Canadian citizen", "I am a US citizen.", 0),
                ("US citizen", "I'm a US citizen and moved to Astoria for the harbour work.", 0),
                ("US citizen", "Based in Astoria as a US citizen, I can start in May.", 0), ("US citizen", "I am a US citizen living in Portugal.", 0),
                ("US citizen", "I am authorized to work in the US for any employer in Salem.", 0),
                ("US citizen", "I am authorized to work in the US and in Canada.", 1),
                ("British citizen", "I have the right to work in the UK.", 0),
                ("Top Secret clearance, active", "I hold a Secret clearance.", 0), ("Held a Secret clearance until 2019", "I held a Secret clearance until 2019.", 0),
                ("Maintained an active TS/SCI clearance", "I have a Top Secret clearance.", 0), ("Secret clearance (active)", "I have an active security clearance.", 0),
                ("Lawful permanent resident", "I am a permanent resident of the United States.", 0), ("Green card holder", "I am a permanent resident.", 0),
                ("Nurse", "I have CPT and ICD-10 experience.", 0), ("Nurse", "I have 6 years with CPT coding and billing.", 0)):
            with self.subTest(line, fact=fact):
                self.assertEqual(len(self.said(line, fact=fact)), count)

    def test_a_long_line_takes_linear_time(self):
        for piece in ("US citizen ", "no visa ", "need ", "secret top secret ", "authorized to ", "not a permanent ", "and cleared at the "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: education.standing(f"I am {piece * n}", f"{RIVERA.sources}\n- {piece * n}"), 200)


if __name__ == "__main__":
    unittest.main()
