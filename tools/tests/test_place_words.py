"""The words that say where a job is, and those a letter denies: neither claims a skill, so neither costs another Claude
call, and what only the posting names still blocks an answer (#871, #872)."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import support
from support import CFG, LETTER, RESUME, SOURCES, assert_linear

import test_title_corpus as corpus
from pyrite import answers, checks

DULUTH = "Duluth, MN"
POSTING = ("Larkspur Devices builds the Tern flight controller in Duluth, MN, and in Fargo, North Dakota, with Renesas encoders and "
           "Kubernetes. Pay is $150,000 to $180,000.")
NAMED = "names terms not in your approved sources"


def answer(text, location=DULUTH, posting=POSTING, **kw):
    return checks.check_text(text, "answer", CFG, SOURCES, "Larkspur Devices", "Staff Firmware Engineer", posting=posting,
                             location=location, **kw)


def letter(text, location=DULUTH, posting=POSTING):
    draft = LETTER.replace(corpus.CLOSING, f"{text} {corpus.CLOSING}")
    assert draft != LETTER
    return checks.check_drafts({"cover-letter.md": draft}, CFG, SOURCES, corpus.RIVERA.record, *corpus.RIVERA.letter_role,
                               posting, location=location)["cover-letter.md"]


class WhereTheJobIs(unittest.TestCase):
    """#872: the country and the job's own town and state, from its location field."""

    KNOWN = (
        ("I can work anywhere in the United States.", ""),
        ("I live an hour from Duluth and can be there three days a week.", DULUTH),
        ("I live an hour from Duluth.", "Hybrid - Duluth, Minnesota, United States"),
        ("I can move to Duluth, MN, next month.", DULUTH),
        ("I can move to Duluth, Minnesota.", DULUTH),
        ("I have family in Minnesota.", DULUTH),
        ("I am near the Duluth office twice a week.", DULUTH),
        ("I live in Duluth.", "Duluth"),
        ("I would move to New York.", "New York, NY"),
        ("I can be in Fargo or Duluth.", "Duluth, MN | Fargo, ND"),
    )
    STILL = (
        ("I live an hour from Fargo.", DULUTH, "Fargo"),
        ("I live an hour from Duluth.", "", "Duluth"),
        ("I live an hour from Duluth.", "Remote - US", "Duluth"),
        ("I have family in Iowa.", DULUTH, "Iowa"),
        ("I would like to work on Tern.", DULUTH, "Tern"),
        ("I have worked with Renesas encoders.", DULUTH, "Renesas"),
        ("I run Kubernetes in Duluth.", DULUTH, "Kubernetes"),
        # A town's name that's a tool's too, said as one.
        ("I have used Phoenix for years.", "Phoenix, AZ", "Phoenix"),
        ("I have six years of experience in Phoenix.", "Phoenix, AZ", "Phoenix"),
        ("I sold to Duluth Trading.", DULUTH, "Duluth"),
        # A location field is the board's text, and vouches for a town only.
        ("I would like to work on Tern.", "Duluth, MN, Tern", "Tern"),
    )

    # What a sentence says of living near the job, moving there or being there, and nothing else, is let by.
    LIVING = (
        ("I live in Duluth.", DULUTH),
        ("I live near Duluth, MN.", DULUTH),
        ("I currently live about 40 minutes from Duluth.", DULUTH),
        ("I'm based in the Duluth area.", DULUTH),
        ("I am within commuting distance of Duluth and can start in May.", DULUTH),
        ("I have lived in Minnesota since 2015.", DULUTH),
        ("I grew up in Duluth.", DULUTH),
        ("I do not live in Duluth, but I can move there.", DULUTH),
        ("My family lives in Duluth.", DULUTH),
        ("I am moving to Duluth in June.", DULUTH),
        ("I am open to relocating to Duluth for this role.", DULUTH),
        ("I would be happy to move to Duluth if you need it.", DULUTH),
        ("Yes, I can relocate to Minnesota within six weeks.", DULUTH),
        ("Happy to move to Duluth.", DULUTH),
        ("I can commute to Duluth every day.", DULUTH),
        ("I can travel to Duluth twice a month at my own expense.", DULUTH),
        ("I can work on site in Duluth four days a week.", DULUTH),
        ("I could be at your Duluth office two days a week.", DULUTH),
        ("I am willing to work in Duluth.", DULUTH),
        ("The drive to Duluth takes an hour.", DULUTH),
        ("I have used Python for years and live an hour from Duluth.", DULUTH),
        ("I can travel anywhere in the United States.", ""),
        ("I live in the United States.", ""),
        ("I would like to live in Ada.", "Ada, OK"),
        # Seen in letters: your own town, which your sources name, and how near the job's is.
        ("I live in Madison, close to Duluth, and four days a week in the office works for me.", DULUTH),
        ("I am in Madison, within reach of Duluth.", DULUTH),
        ("I live an hour\nfrom Duluth, and can be there\nany day.", DULUTH),
        ("I would move to New\nYork.", "New York, NY"),
        ("I live in Duluth.\n\nI built a rig in Madison and tested it there.", DULUTH),
        ("I live in Madison, Wisconsin, about an hour from Duluth, and the hybrid schedule suits me.", DULUTH),
        # The place opens its clause (#910).
        ("So Duluth is the site I'd work from.", DULUTH),
        ("Yes. Duluth, MN is the office I would work from, three days a week.", DULUTH),
        ("Duluth is where I'd like to live.", DULUTH),
        # What's said later of the employer's own, or of applying, is nothing done there.
        ("I live in Duluth. I'd love to join that team.", DULUTH),
        ("I live in Duluth. I admire your work and its care for pilots.", DULUTH),
        ("I live in Duluth. I am glad to interview here or at that office.", DULUTH),
        ("I grew up in Duluth. I built my house here.", DULUTH),
    )
    # Every other clause that names one says something of you, so it's held to your sources as any name is: work, a team,
    # a licence, a degree, a language, service, or anything that isn't plain (cycle 2's review).
    CLAIMS = (
        ("I ran a plant in Duluth.", DULUTH),
        ("I led a team of 7 engineers in Duluth.", DULUTH),
        ("I worked in the Duluth plant.", DULUTH),
        ("I am licensed in Minnesota.", DULUTH),
        ("I have a degree from Minnesota.", DULUTH),
        ("I program in Ada.", "Ada, OK"),
        ("I can program in Ada.", "Ada, OK"),
        ("I can work in Ada.", "Ada, OK"),
        ("I moved to Ada in 2019.", "Ada, OK"),
        ("I would love to get back to Ada.", "Ada, OK"),
        ("I moved the line from C to Ada.", "Ada, OK"),
        ("I served in the United States military.", ""),
        ("I can work with the United States military.", ""),
        ("I sold drives across the United States.", ""),
        ("I am in the Duluth office.", DULUTH),
        ("I am based in the Duluth plant.", DULUTH),
        ("I am a licensed engineer in Duluth.", DULUTH),
        ("I studied near Duluth.", DULUTH),
        ("I opened an office an hour from Duluth.", DULUTH),
        ("I know the Duluth plant.", DULUTH),
        ("I can run the Duluth plant.", DULUTH),
        ("The plant I ran is an hour from Duluth.", DULUTH),
        ("I ran the plant where I live in Duluth.", DULUTH),
        ("I live in Duluth, where I ran the plant.", DULUTH),
        ("I live in Duluth and ran the plant.", DULUTH),
        ("I live in Duluth and have worked there for nine years.", DULUTH),
        ("I live in Duluth. I ran the plant there.", DULUTH),
        ("I live in Duluth running a plant.", DULUTH),
        ("I live in Duluth. I managed its plant.", DULUTH),
        ("I live in Duluth. I have led that plant.", DULUTH),
        ("I live in Duluth. I ran the plant here for nine years.", DULUTH),
        ("Duluth is the site I ran.", DULUTH),
        ("Duluth is the site I'd work from while I ran the plant.", DULUTH),
        ("Duluth is the plant I'd work from as its lead.", DULUTH),
        ("I know Duluth is the site I'd run.", DULUTH),
        # A line cut anywhere is the same sentence.
        ("I live in Duluth\nand ran the plant.", DULUTH),
        ("I live in Duluth.\nI ran the plant there.", DULUTH),
        ("I travel to Duluth every week to run the plant.", DULUTH),
        ("I commute to Duluth for my job.", DULUTH),
        ("I commute to the Duluth plant.", DULUTH),
        ("I relocated to Duluth to lead a team.", DULUTH),
        ("I lived in Duluth as the plant's lead.", DULUTH),
        ("I am in Minnesota's bar.", DULUTH),
        ("I am in Robotics, close to Duluth's plant.", DULUTH),
        ("I ran plants in Madison, close to Duluth.", DULUTH),
        ("I ran the plant where I live in Madison, close to Duluth.", DULUTH),
        ("I live in Duluth, and the plant I ran works for me.", DULUTH),
        ("I live an hour from Duluth and I run a plant in Duluth.", DULUTH),
    )

    def test_a_clause_about_living_there_is_let_by(self):
        for text, location in self.LIVING:
            for check in (answer, letter):
                with self.subTest(text, check=check.__name__):
                    self.assertEqual([said for found in check(text, location) for said in found if "terms" in said], [])

    def test_a_claim_about_a_place_is_held_to_your_sources(self):
        for text, location in self.CLAIMS:
            with self.subTest(text):
                self.assertTrue([error for error in answer(text, location)[0] if "terms" in error])
                self.assertTrue([warning for warning in letter(text, location)[1] if "terms" in warning])

    def test_a_long_row_takes_no_longer_a_word(self):
        """Read near, not back: twice the row is about twice the time."""
        row = "I live an hour from Duluth every every every week and "
        for piece in (row, "I ran its plant and that plant ", "Duluth is the site I'd work from every week "):
            assert_linear(self, lambda size, piece=piece: checks.set_aside_places((piece * (size // len(piece) + 1))[:size], DULUTH), 200 * len(piece))

    def test_an_answer_and_a_letter_may_say_where_the_job_is(self):
        for text, location in self.KNOWN:
            for check in (answer, letter):
                with self.subTest(text, check=check.__name__):
                    self.assertEqual([said for found in check(text, location) for said in found if "terms" in said], [])

    def test_any_other_place_or_name_is_held_to_your_sources(self):
        for text, location, named in self.STILL:
            with self.subTest(text, location=location):
                self.assertTrue(any(named in error for error in answer(text, location)[0]))
                self.assertTrue(any(named in warning for warning in letter(text, location)[1]))

    def test_the_employers_name_and_pay_still_block(self):
        self.assertTrue(answer("I have run Larkspur Devices for years.")[0])
        self.assertTrue(answer("I would like $165,000.")[0])

    def test_a_resume_isnt_told_where_the_job_is(self):
        found = checks.check_drafts({"resume.md": f"{RESUME}\n- I live an hour from Duluth.\n"}, CFG, SOURCES, corpus.RIVERA.record,
                                    *corpus.RIVERA.resume_role, POSTING, location=DULUTH)["resume.md"]
        self.assertTrue(any("Duluth" in error for error in found[0]))

    def test_a_drafted_answer_is_checked_with_the_jobs_place(self):
        job = {"company": "Larkspur Devices", "title": "Staff Firmware Engineer", "location": DULUTH}
        errors, _ = answers._check("I live an hour from Duluth.", {"limit": None, "unit": None}, job, CFG, SOURCES, None, POSTING)
        self.assertEqual(errors, [])


class WhatABlockedAnswerIsTold(unittest.TestCase):
    """#872: it never offers to approve a word the posting alone uses."""

    def test_a_word_of_the_postings_is_only_taken_out(self):
        for text in ("I have worked with Renesas encoders.", "Kubernetes was most of my last year."):
            with self.subTest(text):
                (error,), _ = answer(text)
                self.assertNotIn("approved-terms.txt", error)
                self.assertIn("Take them out", error)

    def test_a_word_of_your_own_may_still_be_approved(self):
        (error,), _ = answer("I have worked with Zephyr.")
        self.assertIn("approved-terms.txt", error)
        errors, _ = answer("I have worked with Zephyr and Renesas encoders.")
        self.assertEqual(["Zephyr" in error for error in errors if "approved-terms.txt" in error], [True])
        self.assertEqual(["Renesas" in error for error in errors if "approved-terms.txt" not in error], [True])

    def test_the_prompt_asks_for_nothing_the_check_blocks(self):
        prompt = " ".join((support.CODE_ROOT / "tools/pyrite/answer_questions.md").read_text(encoding="utf-8").split())
        self.assertNotIn("may give what the posting says about it", prompt)
        self.assertRegex(prompt, r"question about pay[^.]*leave")


class WhatALetterDenies(unittest.TestCase):
    """#871: a gap plainly denied is what the letter's rules ask for, so it's for you to read and not for another call."""

    GAP = "I have not used Renesas encoders."

    def asks(self, text, location=DULUTH):
        errors, warnings = letter(text, location)
        self.assertEqual(errors, [])
        return warnings, checks.polish_requests({"warnings": warnings, "overlap": None})

    def test_a_denied_term_warns_and_starts_no_call(self):
        for text in (self.GAP, f"{self.GAP} I live an hour from Duluth.", "I have never run Kubernetes.",
                     "I have not used Protobuf, Kubernetes or Renesas encoders."):
            with self.subTest(text):
                warnings, asks = self.asks(text)
                self.assertEqual(len(warnings), 1, warnings)
                self.assertTrue(re.search("Renesas|Kubernetes", warnings[0]))
                self.assertEqual(asks, [])

    def test_a_claimed_term_warns_and_starts_the_call(self):
        for text in ("I have used Renesas encoders.", f"{self.GAP} I like Renesas encoders all the same.",
                     "I have not only used Renesas encoders, I chose them.", "I have used Protobuf, Kubernetes and Renesas encoders."):
            with self.subTest(text):
                warnings, asks = self.asks(text)
                self.assertEqual(asks, warnings)
                self.assertIn(NAMED, warnings[0])

    def test_one_of_each_is_told_apart(self):
        warnings, asks = self.asks("I have not used Renesas encoders, but I have run Kubernetes.")
        self.assertEqual(len(warnings), 2, warnings)
        self.assertEqual(len(asks), 1)
        self.assertIn("Kubernetes", asks[0])
        self.assertNotIn("Renesas", asks[0])

    def test_a_name_you_never_use_still_blocks(self):
        for text in (f"I have not worked on {support.CONFIDENTIAL}.", f"I worked on {support.CONFIDENTIAL}."):
            with self.subTest(text):
                self.assertTrue(letter(text)[0])

    def test_a_folders_check_passes_the_place_on(self):
        with tempfile.TemporaryDirectory() as made:
            folder = Path(made) / "app"
            shutil.copytree(corpus.checks.ROOT / "applications/2026-11-acme-robotics-principal-robotics-software-engineer", folder)
            path = folder / "cover-letter.md"
            path.write_text(path.read_text(encoding="utf-8").replace("I would welcome", f"{self.GAP} I live an hour from Duluth. I would welcome"),
                            encoding="utf-8")
            report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer", location=DULUTH)
        self.assertEqual([warning for warning in checks.polish_requests(report) if "Cover letter" in warning], [])


if __name__ == "__main__":
    unittest.main()
