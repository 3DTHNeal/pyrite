"""The words that say where a job is, and those a letter denies: neither claims a skill, so neither costs another Claude
call, and what only the posting names still blocks an answer (#871, #872)."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import support
from support import CFG, LETTER, RESUME, SOURCES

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
