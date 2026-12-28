"""The assay: the fact checker, the document builder and the interview-brief check."""
import contextlib
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

from support import BAD_DRAFT, BRIEF, CFG, CONFIDENTIAL, LETTER, LETTER_ROLE, MODEL, RESUME, SOURCES, ClaudeRun, assert_linear, resume_errors

import assay
from assay import factbank, links, names, terms
from assay import numbers as number_checks
from assay import text as reading
from pyrite import checks, pipeline, refresh, store

MASTER = (store.ROOT / "profile" / "resume.md").read_text(encoding="utf-8")

class FactChecker(unittest.TestCase):
    def test_reviewed_documents_pass(self):
        self.assertEqual(resume_errors(RESUME), [])
        errors, _ = checks.check_text(LETTER, "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertEqual(errors, [])
        self.assertEqual(checks.check_resume_structure(RESUME, CFG)[0], [])

    def test_deliberately_bad_draft_is_blocked_for_every_reason(self):
        report = checks.check_application(BAD_DRAFT, CFG, "Globex Automation", "Staff Firmware Engineer")
        self.assertFalse(report["ok"])
        found = " ".join(report["errors"])
        for reason in ("confidential term", "unsupported claim", "not in the fact bank", "differ from your record",
                       "link or domain", "unfilled placeholder", "not in your approved sources"):
            with self.subTest(reason):
                self.assertIn(reason, found)

    def test_page_count_works_without_poppler(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            two_pages = Path(folder) / "two.pdf"
            two_pages.write_bytes(b"%PDF-1.7\n1 0 obj <</Type /Page>> endobj\n2 0 obj <</Type /Page>> endobj\n3 0 obj <</Type /Pages>> endobj\n")
            with mock.patch("pyrite.checks.subprocess.run", side_effect=FileNotFoundError):
                self.assertEqual(checks._pages(two_pages), 2)
                self.assertEqual(checks._pages(MODEL / "Alex_Rivera_Cover_Letter_Acme_Robotics.pdf"), 1)

    def test_a_pdf_over_its_page_limit_is_blocked(self):
        limits = (CFG["guard"]["max_resume_pages"], CFG["guard"]["max_letter_pages"])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            for name in ("resume.md", "cover-letter.md", "notes.md", "posting.md"):
                shutil.copy(MODEL / name, folder / name)
            resume, letter = folder / "Alex_Rivera_Resume_Acme_Robotics.pdf", folder / "Alex_Rivera_Cover_Letter_Acme_Robotics.pdf"
            for pdf in (resume, letter):
                pdf.write_bytes(b"%PDF-1.7\n")

            def page_errors(counts):
                with mock.patch.object(checks, "_pages", side_effect=lambda pdf: counts[pdf.name]):
                    report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
                return [e for e in report["errors"] if "pages; the limit" in e]

            self.assertEqual(page_errors({resume.name: limits[0], letter.name: limits[1]}), [])
            self.assertEqual(page_errors({resume.name: limits[0] + 1, letter.name: limits[1]}),
                             [f"{resume.name} is {limits[0] + 1} pages; the limit is {limits[0]}."])
            self.assertEqual(page_errors({resume.name: limits[0], letter.name: limits[1] + 1}),
                             [f"{letter.name} is {limits[1] + 1} pages; the limit is {limits[1]}."])

    def test_confidential_names_blocked(self):
        for term in ("Bluebird", "Falconer", "the hive", "SkyLift 900", "bluebird"):
            with self.subTest(term):
                errors = resume_errors(RESUME + f"\n- Built {term} tooling.\n")
                self.assertTrue(any("confidential term" in e for e in errors), errors)

    def test_a_name_listed_only_under_do_not_use_is_blocked_by_name(self):
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        listed = facts.replace("## Do not use\n", "## Do not use\n- Codename Nightjar (an internal name)\n")
        self.assertFalse(any(re.search(pattern, "Nightjar", re.I) for pattern in CFG["guard"]["forbidden"]))  # No pattern of its own.

        def read(text):
            return lambda rel: text if rel == "profile/facts.md" else (store.ROOT / rel).read_text(encoding="utf-8")

        blocked = checks.blocked_patterns(CFG, read(listed))
        errors, _ = checks.check_text(RESUME + "\n- Shipped nightjars on time.\n", "resume", CFG, SOURCES, "Acme", "Principal Engineer",
                                      blocked=blocked)
        self.assertIn("Resume uses a confidential term: 'nightjars', which profile/facts.md lists under \"Do not use\"", errors)
        # The rest of the draft is judged as before: the name isn't named again as a term outside your sources.
        self.assertFalse([e for e in errors if "not in your approved sources" in e], errors)
        # A name your sources also state as fact can't be blocked by name, or every draft that states it would fail.
        stated = listed.replace("## Leadership\n", "## Leadership\n- Ran the Nightjar launch\n")
        self.assertEqual(checks.listed_terms(CFG, read(stated)), ([], [("Nightjar", "profile/facts.md")]))

    def test_comments_in_a_source_approve_nothing(self):
        text = "# Fact bank\n<!-- Tools such as Kubernetes, and numbers such as 2026. -->\n## Skills\n- Python\n"
        self.assertNotIn("Kubernetes", factbank.claimable(text))
        self.assertNotIn("2026", factbank.claimable(text))
        self.assertIn("- Python", factbank.claimable(text))

    def test_a_bracket_in_the_jobs_own_title_is_no_placeholder(self):
        """Some boards number an opening in its title, as "[R228]", and the letter names the title whole."""
        title = "Staff (L6) Motion Control Engineer — Tide Gate [R228]"
        letter = LETTER.replace("Principal Robotics Software Engineer", title)
        self.assertIn(title, letter)
        for draft, named, found in ((letter, title, []), (letter, "Motion Control Engineer", ["'[R228]'"]),
                                    (letter + "\nI led [X] of them.\n", title, ["'[X]'"]),
                                    (letter.replace(title, "[Job title]"), "[Job title]", ["'[Job title]'"])):
            with self.subTest(named=named, found=found):
                errors, _ = checks.check_text(draft, "letter", CFG, SOURCES, "Acme Robotics", named)
                self.assertEqual([e.partition(": ")[2] for e in errors if "unfilled placeholder" in e], found)

    def test_a_placeholder_is_named_once_not_again_as_a_term(self):
        errors = resume_errors(RESUME + "\n- Led a [X] migration.\n")
        self.assertTrue(any("unfilled placeholder: '[X]'" in e for e in errors), errors)
        self.assertFalse([e for e in errors if "not in your approved sources" in e], errors)
        # A bracket opened on one line and closed on another isn't a placeholder, so nothing between is set aside.
        errors = resume_errors(RESUME + "\n- Led a [migration of\n- the fleet to Kubernetes].\n")
        self.assertTrue(any("not in your approved sources: Kubernetes" in e for e in errors), errors)

    def test_archive_is_not_hive(self):
        self.assertEqual(resume_errors(RESUME + "\n- Moved old logs to an archive.\n"), [])

    def test_invented_numbers_blocked(self):
        self.assertTrue(any("not in the fact bank" in e for e in resume_errors(RESUME + "\n- Cut defects by 83%.\n")))
        self.assertTrue(any("not in the fact bank" in e for e in resume_errors(RESUME + "\n- Led a team of 137 engineers.\n")))

    def test_unsupported_claim_blocked_but_honest_disclaimer_allowed(self):
        self.assertTrue(any("unsupported claim" in e for e in resume_errors(RESUME + "\n- Led ISO 26262 certification for the fleet.\n")))
        self.assertTrue(any("unsupported claim" in e for e in resume_errors(RESUME + "\n- Validated by replaying field failures from robots.\n")))
        self.assertEqual(resume_errors(RESUME + "\n- I have not worked under ISO 26262.\n"), [])

    def test_invented_skill_blocked_on_resume_but_only_warned_in_letter(self):
        self.assertTrue(any("Kubernetes" in e for e in resume_errors(RESUME + "\n- Ran services on AWS and Kubernetes.\n")))
        errors, warnings = checks.check_text(LETTER + "\nI admire your Kubernetes work.\n", "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertEqual(errors, [])
        self.assertTrue(any("Kubernetes" in w for w in warnings))

    def test_injected_links_and_placeholders_blocked(self):
        self.assertEqual(resume_errors(RESUME + "\n- See evil-site.com for details.\n"),
                         ["Resume contains a link or domain that isn't yours: '- See evil-site.com for details.'"])
        self.assertEqual(resume_errors(RESUME + "\n- Delivered [x%] improvement.\n"), ["Resume has an unfilled placeholder: '[x%]'"])

    def test_changed_contact_line_blocked(self):
        errors = resume_errors(RESUME.replace("(555) 010-0142", "(555) 123-4567"))
        self.assertTrue(errors[0].startswith("Resume contact line doesn't match the approved one."), errors)
        # Said once, with what it reads and what would fix it, and not again as links that aren't yours and numbers
        # missing from the fact bank, which the line from before a change in Name and contact holds (#429).
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("'@ Madison, WI · (555) 123-4567 · alex.rivera@example.com · linkedin.com/in/alex-rivera-example'", errors[0])
        self.assertIn("'@ Madison, WI · (555) 010-0142 ·", errors[0])
        self.assertIn(checks.ELSEWHERE, errors[0])
        # Only that one line is let off: another line with a link of someone else's is blocked as ever.
        errors = resume_errors(RESUME.replace("(555) 010-0142", "(555) 123-4567") + "\n@ evil-site.com\n- Cut costs 93%.\n")
        self.assertTrue(any("evil-site.com" in error for error in errors), errors)
        self.assertTrue(any("93" in error for error in errors), errors)
        # A contact line that's gone is blocked too, though nothing on the page is left to check in its place.
        lines = RESUME.splitlines()
        contact = next(line for line in lines if line.startswith("@ "))
        errors = resume_errors("\n".join(line for line in lines if line != contact) + "\n")
        self.assertEqual(errors, ["Resume contact line doesn't match the approved one."])

    def test_wrong_name_blocked(self):
        self.assertTrue(any("doesn't open with" in e for e in resume_errors(RESUME.replace("# Alex Rivera", "# Someone Else"))))

    def test_rewritten_job_history_blocked(self):
        changed = RESUME.replace("#### Principal Firmware Engineer | Madison, WI | Jan 2023 – Oct 2026",
                                 "#### VP of Engineering | Madison, WI | Jan 2015 – Oct 2026")
        self.assertTrue(checks.check_resume_structure(changed, CFG)[0])

    def test_expected_item_missing_is_a_warning_not_an_error(self):
        errors, warnings = checks.check_resume_structure(RESUME.replace("University of Wisconsin", "A University"), CFG)
        self.assertEqual(errors, [])
        self.assertTrue(any("Degree isn't on this resume" in w for w in warnings))

    def test_wording_that_reads_as_machine_written_is_warned_not_blocked(self):
        draft = RESUME + "\n- Spearheaded a results-driven effort — leveraged synergies.\n"
        errors, warnings = checks.check_text(draft, "resume", CFG, SOURCES, "Acme", "Principal Engineer")
        self.assertEqual(errors, [])
        self.assertTrue(any("em dash" in w for w in warnings), warnings)
        self.assertTrue(any("spearheaded" in w and "leveraged" in w and "results-driven" in w for w in warnings), warnings)
        _, warnings = checks.check_text(RESUME, "resume", CFG, SOURCES, "Acme", "Principal Engineer")
        self.assertEqual(warnings, [])

    def test_long_letter_is_warned(self):
        padding = "\n" + " ".join(["I built the bench and ran it on every merge."] * 40) + "\n"
        _, warnings = checks.check_text(LETTER + padding, "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertTrue(any("words" in w and "350" in w for w in warnings), warnings)
        _, warnings = checks.check_text(LETTER, "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertFalse(any("words" in w for w in warnings), warnings)

    def test_polish_requests_pick_what_a_rewrite_can_clear(self):
        report = {"warnings": ["Cover letter names terms not in your approved sources: Ocean, Nodes",
                               "Resume uses an em dash, which readers now take as a sign of unedited AI text.",
                               "old.docx was built by drafter 1; the current drafter is 2."],
                  "overlap": {"pct": 100, "covered": ["embedded", "firmware", "simulation", "controls", "calibration"], "missing": []}}
        asks = checks.polish_requests(report)
        self.assertEqual(len(asks), 3, asks)
        self.assertTrue(any("100%" in a and "60 to 80%" in a and "firmware" in a for a in asks), asks)
        self.assertFalse(any("drafter" in a for a in asks))
        # A refresh can't touch the letter, so its warnings aren't asked of it.
        self.assertEqual(len(checks.polish_requests(report, letter=False)), 2)
        # Every one of two terms is no sign of copying, and 70% of many is the target.
        few = {"warnings": [], "overlap": {"pct": 100, "covered": ["embedded", "firmware"], "missing": []}}
        self.assertEqual(checks.polish_requests(few), [])
        fine = {"warnings": [], "overlap": {"pct": 70, "covered": ["a"] * 7, "missing": ["b"] * 3}}
        self.assertEqual(checks.polish_requests(fine), [])

    def test_skill_terms_are_named_as_the_posting_writes_them(self):
        cfg = {"scoring": {"keywords": [[r"manag\w+ (a |the )?(team|engineers)", 2], ["robot", 4], [r"\bc\+\+", 4],
                                        [r"\bv?llm|large language model", 5], ["firmware", 6]]}}
        posting = "Managing a team of five. Robotics in C++ with LLMs. Firmware a plus."
        overlap = checks.keyword_overlap("Built robots in C++.", posting, cfg)
        # Not "managw+ (a " or "v?llm": the posting's own words, whole, with acronyms left as written.
        self.assertEqual(overlap["missing"], ["managing a team", "LLMs", "firmware"])
        self.assertEqual(overlap["covered"], ["robotics", "C++"])
        self.assertEqual(overlap["pct"], 40)
        # Without the optional group, the label is what's there.
        self.assertEqual(checks.keyword_overlap("", "You will manage engineers.", cfg)["missing"], ["manage engineers"])

    def test_a_skill_your_facts_say_you_cant_claim_isnt_listed_as_missing(self):
        """#804: "Not on the resume: manage a team" read as advice to add what the fact bank rules out."""
        cfg = {**CFG, "scoring": {"keywords": [[r"manag\w+ (a |the )?(team|engineers)", 2], ["robot", 4], ["firmware", 6], ["iso 26262", 3],
                                               ["simulation", 2]]}}
        posting = "Manage a team of five on robotics firmware, with ISO 26262 and simulation."
        listed = "People management or hiring\nField failures reproduced in simulation"
        with mock.patch.object(checks, "unsupported_text", return_value=listed):
            overlap = checks.keyword_overlap("Built robots.", posting, cfg)
            self.assertEqual(overlap, {"pct": 20, "covered": ["robotics"], "missing": ["firmware", "simulation"], "wanted": 5})
            # What's left out still counts toward how many terms there are.
            self.assertTrue(checks.reads_as_copied({"pct": 90, "covered": ["a"] * (checks.OVERLAP_MIN_TERMS - 1), "missing": [], "wanted": checks.OVERLAP_MIN_TERMS}))
            self.assertEqual(checks.keyword_overlap("Can manage a team.", posting, cfg)["covered"], ["manage a team"])
        with mock.patch.object(checks, "unsupported_text", return_value=""):
            self.assertEqual(checks.keyword_overlap("Built robots.", posting, cfg)["missing"], ["manage a team", "firmware", "simulation"])

    def test_letter_date_can_be_any_day(self):
        errors, _ = checks.check_text(LETTER.replace("November 2, 2026", "December 17, 2026"), "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertEqual(errors, [])

    def test_only_the_approved_contact_line_is_exempt(self):
        extra = RESUME.replace("\n## Summary", "\n@ Managed 500 engineers on Kubernetes, see evil-site.com\n\n## Summary", 1)
        errors = resume_errors(extra)
        for reason in ("link or domain", "numbers not in the fact bank: 500", "Kubernetes"):
            with self.subTest(reason):
                self.assertTrue(any(reason in e for e in errors), errors)

    def test_indented_heading_is_still_a_heading(self):
        changed = RESUME.replace("## Experience", "## Experience\n  #### Director of Engineering | Madison, WI | Jan 2023 – Oct 2026", 1)
        self.assertTrue(any("differ from your record" in e for e in checks.check_resume_structure(changed, CFG)[0]))

    def test_a_negative_after_the_claim_denies_nothing(self):
        for line in ("- Led ISO 26262 safety certification with no delays.", "- Achieved safety certification without rework.",
                     "- Not only led ISO 26262 certification, also audited it."):
            with self.subTest(line):
                self.assertTrue(any("unsupported claim" in e for e in resume_errors(RESUME + f"\n{line}\n")))
        for line in ("- I have not yet worked under ISO 26262.", "- The posting asks for safety certification, and I have not done it."):
            with self.subTest(line):
                self.assertEqual(resume_errors(RESUME + f"\n{line}\n"), [])

    def test_do_not_use_and_unsupported_sections_approve_nothing(self):
        self.assertNotIn("skylift", terms.vocabulary(SOURCES))
        self.assertIn("firmware", terms.vocabulary(SOURCES))
        self.assertTrue(any("900" in e for e in resume_errors(RESUME + "\n- Shipped firmware to 900 robots.\n")))

    def test_spelled_out_numbers_blocked(self):
        errors = resume_errors(RESUME + "\n- Managed a team of forty engineers.\n")
        self.assertTrue(any("spells out numbers" in e and "forty" in e for e in errors), errors)

    def test_a_title_from_the_job_board_approves_no_skills(self):
        errors, _ = checks.check_text(RESUME + "\n- Deep experience with Kubernetes and Terraform.\n", "resume", CFG, SOURCES,
                                      "Acme", "Staff Engineer, Kubernetes and Terraform")
        self.assertTrue(any("Kubernetes, Terraform" in e for e in errors), errors)

    def test_the_job_title_is_set_aside_only_on_a_resumes_headline(self):
        # The posting's title may head a resume, as what it's applying for. In a bullet its terms need a source (#286).
        title = "Firmware Engineer - Kubernetes"
        errors, _ = checks.check_text(RESUME + "\n- Firmware Engineer - Kubernetes migration for the fleet.\n", "resume", CFG,
                                      SOURCES, "Acme", title)
        self.assertTrue(any("Kubernetes" in e for e in errors), errors)
        headline = RESUME.replace("= Principal Firmware Engineer |", f"= {title} |")
        self.assertNotEqual(headline, RESUME)
        self.assertEqual(checks.check_text(headline, "resume", CFG, SOURCES, "Acme", title)[0], [])

    def test_invented_skill_that_opens_a_bullet_is_blocked(self):
        self.assertTrue(any("FreeBSD" in e for e in resume_errors(RESUME + "\n- FreeBSD kernel work for the fleet.\n")))
        posting = "We run everything on Kubernetes and Terraform. You will lead the 3D Gives Back program."
        draft = RESUME + "\n- Kubernetes cluster administration for the fleet.\n- Came back to firmware after that.\n"
        errors, _ = checks.check_text(draft, "resume", CFG, SOURCES, "Acme", "Principal Engineer", posting=posting)
        repeated = [e for e in errors if "repeats terms from the posting" in e]
        self.assertEqual(len(repeated), 1, errors)
        self.assertIn("sources: Kubernetes. Remove", repeated[0])

    def test_a_folder_is_checked_against_its_saved_posting(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            folder = Path(folder)
            (folder / "resume.md").write_text(RESUME + "\n- Kubernetes cluster administration for the fleet.\n", encoding="utf-8")
            (folder / "posting.md").write_text("# Acme: Role\n\n- **Link:** \n- **Location:** \n- **Saved:** 2026-11-02\n\nWe run on Kubernetes.\n", encoding="utf-8")
            report = checks.check_application(folder, CFG, "Acme", "Role")
            self.assertTrue(any("Kubernetes" in e for e in report["errors"]), report["errors"])


class Requisition(unittest.TestCase):
    """A cover letter may cite the job's own requisition number, which measures nothing. It was the most common false
    alarm on numbers. A resume may not, and nothing else in a letter is let through by it."""

    WORKDAY = ("workday:acme", "/job/United-States---Remote/Lead-Software-Engineer---Embedded_REQ-14879-1")
    OPENING = "I am applying for the Principal Robotics Software Engineer role at Acme Robotics."

    def letter_errors(self, sentence, requisition):
        letter = LETTER.replace(self.OPENING, f"{self.OPENING} {sentence}")
        self.assertNotEqual(letter, LETTER)
        return checks.check_text(letter, "letter", CFG, SOURCES, *LETTER_ROLE, requisition=requisition)[0]

    def test_the_job_names_its_requisition(self):
        self.assertEqual(checks.requisitions("", *self.WORKDAY), ["REQ-14879-1", "REQ-14879"])
        self.assertEqual(checks.requisitions("", "workday:acme", "/job/Remote-CT/Program-Manager_JR2026528875"), ["JR2026528875"])
        self.assertEqual(checks.requisitions("", "greenhouse:acme", "5786075004"), ["5786075004"])
        # Pyrite makes up the id of a job you add by hand, so no one would cite it.
        self.assertEqual(checks.requisitions("", "manual:acme", "90140f979c794596"), [])
        posting = ("About the role\nRequisition ID: R-0145\nJob ID JR77001\nReq #: 5123\nJob no. 1 of 3\n"
                   "We hire 2500 people a year.")
        self.assertEqual(checks.requisitions(posting), ["JR77001", "R-0145", "5123"])

    def test_a_letter_may_cite_it(self):
        # A number glued to letters, such as JR2026528875, was never read as a number. One set apart from them was.
        idents = checks.requisitions("", *self.WORKDAY)
        for sentence in ("The requisition is REQ-14879.", "I'm applying to requisition REQ-14879-1.", "(Req #req-14879)"):
            with self.subTest(sentence):
                self.assertEqual(self.letter_errors(sentence, idents), [])
                self.assertTrue(self.letter_errors(sentence, []), "without the job's requisition it's a number from nowhere")
        idents = checks.requisitions("", "greenhouse:acme", "5786075004")
        for sentence in ("Job ID 5786075004.", "I saw the posting, 5786075004, on your site."):
            with self.subTest(sentence):
                self.assertEqual(self.letter_errors(sentence, idents), [])
                self.assertTrue(self.letter_errors(sentence, []))

    def test_its_digits_alone_only_where_a_label_says_what_they_are(self):
        idents = ["REQ-14879"]
        self.assertEqual(self.letter_errors("This is for requisition 14879.", idents), [])
        self.assertEqual(self.letter_errors("This is for Job ID: 14879.", idents), [])
        errors = self.letter_errors("I ran 14879 tests a night.", idents)
        self.assertTrue(any("14879" in e for e in errors), errors)

    def test_a_short_number_a_posting_calls_its_id_is_let_through_only_beside_a_label(self):
        # A posting can call any number its job id. On its own, 40000 reads as a measurement, so it's still checked.
        idents = checks.requisitions("About the role\nJob ID: 40000\n")
        self.assertEqual(idents, ["40000"])
        self.assertEqual(self.letter_errors("This is for Job ID 40000.", idents), [])
        errors = self.letter_errors("I cut cloud costs by $40000 a year.", idents)
        self.assertTrue(any("40000" in e for e in errors), errors)

    def test_it_approves_nothing_else(self):
        errors = self.letter_errors("The requisition is REQ-14879, and I cut defects by 91%.", ["REQ-14879"])
        self.assertTrue(any("91%" in e for e in errors), errors)
        self.assertEqual(len(errors), 1, errors)

    def test_a_resume_may_not_cite_it(self):
        resume = RESUME.replace("## Experience", "Requisition REQ-14879\n\n## Experience", 1)
        self.assertNotEqual(resume, RESUME)
        errors, _ = checks.check_text(resume, "resume", CFG, SOURCES, "Acme", "Principal Engineer", requisition=["REQ-14879"])
        self.assertTrue(any("14879" in e for e in errors), errors)

    def test_a_folders_posting_names_it(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp) / "app"
            shutil.copytree(MODEL, folder)
            letter = (folder / "cover-letter.md").read_text(encoding="utf-8").replace(self.OPENING, f"{self.OPENING} Requisition R-0145.")
            (folder / "cover-letter.md").write_text(letter, encoding="utf-8")
            report = checks.check_application(folder, CFG, *LETTER_ROLE, "Requisition ID: R-0145\nBuild motor control.")
            self.assertFalse(any("145" in e for e in report["errors"]), report["errors"])
            report = checks.check_application(folder, CFG, *LETTER_ROLE, "Build motor control.")
            self.assertTrue(any("145" in e for e in report["errors"]), report["errors"])


@unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx isn't installed: pip install -r tools/requirements.txt")
class Builder(unittest.TestCase):
    """The documents a parser sees: plain text for paste boxes, and a PDF read back the way an ATS reads it."""

    def setUp(self):
        import build_resume
        self.build = build_resume
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.folder = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_plain_text_keeps_the_content_and_drops_the_markup(self):
        out = self.folder / "resume.txt"
        self.build.build_txt(MODEL / "resume.md", out)
        text = out.read_text(encoding="utf-8")
        self.assertIn("ALEX RIVERA\nPrincipal Firmware Engineer | Motor Control", text)
        self.assertIn("Madison, WI | (555) 010-0142 | alex.rivera@example.com", text)
        self.assertIn("\nSKILLS\n• Firmware: C++", text)
        # Each role is its own block naming the employer; the employer's overall dates never print on their own.
        self.assertIn("\n\nPrincipal Firmware Engineer (Jan 2023 – Oct 2026)\nNorthbridge Robotics | Madison, WI\n", text)
        self.assertIn("\n\nSenior Firmware Engineer (Jun 2017 – Mar 2020)\nNorthbridge Robotics | Madison, WI\n", text)
        self.assertNotIn("Northbridge Robotics (", text)
        self.assertNotIn("**", text)
        self.assertNotIn("#", text)

    def test_libreoffice_converts_with_a_profile_of_its_own(self):
        # LibreOffice's own profile is locked while it's open, by you or by another conversion, and then a headless
        # one fails or hangs. So each call has a profile of its own, thrown away afterwards.
        docxs = [self.folder / "resume.docx", self.folder / "letter.docx"]
        with mock.patch.object(self.build, "find_soffice", return_value="/usr/bin/soffice"), \
                mock.patch.object(self.build.subprocess, "run") as run:
            self.build.export_pdfs(docxs)
            self.build.export_pdfs(docxs[:1])
        first, second = (call.args[0] for call in run.call_args_list)
        self.assertEqual(first[0], "/usr/bin/soffice")
        self.assertTrue(first[1].startswith("-env:UserInstallation=file://"), first)
        self.assertEqual(first[2:], ["--headless", "--convert-to", "pdf", "--outdir", str(self.folder.resolve()),
                                     *(str(d.resolve()) for d in docxs)])
        profiles = [Path(urllib.request.url2pathname(urllib.parse.urlparse(argv[1].split("=", 1)[1]).path)) for argv in (first, second)]
        self.assertNotEqual(profiles[0], profiles[1])
        for profile in profiles:
            self.assertFalse(profile.exists(), "the profile is thrown away")

    def test_plain_text_letter_is_only_the_letter(self):
        out = self.folder / "letter.txt"
        self.build.build_txt(MODEL / "cover-letter.md", out, letter=True)
        text = out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Dear Hiring Manager,\n\nI am applying"), text[:60])
        self.assertNotIn("November 2, 2026", text)
        self.assertNotIn("alex.rivera@example.com", text)
        self.assertTrue(text.rstrip().endswith("Alex Rivera"))

    def test_a_byte_order_mark_other_bullets_and_notes_build_as_plain_text(self):
        source = self.folder / "resume.md"
        source.write_text("﻿# Sam Doe\n@ sam@example.com\n<!-- a note to self\n## Not a heading -->\n## Experience\n### Acme\n"
                          "#### Staff Engineer\n* Led the team. <!-- check this -->\n+ Shipped things.\n", encoding="utf-8")
        self.build.build_txt(source, self.folder / "r.txt")
        self.assertEqual((self.folder / "r.txt").read_text(encoding="utf-8"),
                         "SAM DOE\nsam@example.com\n\nEXPERIENCE\n\nStaff Engineer\nAcme\n• Led the team.\n• Shipped things.\n")
        self.build.build_docx(source, self.folder / "r.docx")
        import docx
        paragraphs = [p.text for p in docx.Document(str(self.folder / "r.docx")).paragraphs]
        self.assertEqual(paragraphs[0], "Sam Doe", "the mark isn't part of the name, and the name is a name")
        self.assertIn("•\tLed the team.", paragraphs)
        self.assertFalse([p for p in paragraphs if "<!--" in p or "Not a heading" in p], paragraphs)

    def test_a_role_line_with_a_fourth_part_is_refused_by_name(self):
        source = self.folder / "resume.md"
        source.write_text("# Sam Doe\n## Experience\n### Acme\n#### Staff Engineer | Remote | 2019 – 2024 | extra\n- Led.\n",
                          encoding="utf-8")
        argv = ["build_resume", str(source), "--name", "R", "--no-pdf"]
        with mock.patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as caught:
            self.build.main()
        self.assertIn("at most three parts", str(caught.exception.code))
        self.assertIn("resume.md", str(caught.exception.code))

    def test_docx_has_real_bullets_headings_and_fresh_metadata(self):
        import zipfile
        out = self.folder / "resume.docx"
        self.build.build_docx(MODEL / "resume.md", out, author="Alex Rivera")
        with zipfile.ZipFile(out) as z:
            document = z.read("word/document.xml").decode("utf-8")
            core = z.read("docProps/core.xml").decode("utf-8")
        self.assertIn("•", document)
        self.assertNotIn("ListBullet", document)
        self.assertEqual(document.count('w:val="Heading1"'), 5)
        self.assertIn("Motor Control, Simulation and AI-Assisted Development", document)
        self.assertIn("Madison, WI | (555) 010-0142", document)
        # No employer header above the roles: Workday read one as a job without a title. The employer sits in each block.
        self.assertNotIn("Jun 2017 – Oct 2026", document)
        self.assertEqual(document.count("Northbridge Robotics | Madison, WI"), 3)
        for tag in ("<w:tbl>", "<w:txbxContent>", "w:headerReference", "w:footerReference"):
            self.assertNotIn(tag, document)
        self.assertNotIn("python-docx", core)
        self.assertIn("<dc:creator>Alex Rivera</dc:creator>", core)
        self.assertIn(f"<cp:version>{checks.DRAFTER_VERSION}</cp:version>", core)
        self.assertIn(f"<cp:keywords>pyrite drafter {checks.DRAFTER_VERSION}</cp:keywords>", core)
        # The stamp is in UTC, which is already tomorrow during a US evening.
        self.assertIn(f"<dcterms:created xsi:type=\"dcterms:W3CDTF\">{datetime.now(UTC).date().isoformat()}", core)
        self.assertEqual(checks.drafter_versions(self.folder), {"resume.docx": checks.DRAFTER_VERSION})

    def test_files_from_an_older_drafter_are_named(self):
        import zipfile
        old = self.folder / "old.docx"
        self.build.build_docx(MODEL / "resume.md", old, author="Alex Rivera")
        with zipfile.ZipFile(old) as z:
            parts = {name: z.read(name) for name in z.namelist()}
        parts["docProps/core.xml"] = re.sub(rb"<cp:version>[^<]*</cp:version>", b"", parts["docProps/core.xml"])
        with zipfile.ZipFile(old, "w") as z:
            for name, data in parts.items():
                z.writestr(name, data)
        self.assertEqual(checks.drafter_versions(self.folder), {"old.docx": "1"})
        shutil.copy(MODEL / "resume.md", self.folder / "resume.md")
        report = checks.check_application(self.folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
        self.assertEqual(report["drafter"], {"old.docx": "1"})
        self.assertTrue(any("old.docx was built by drafter 1" in w for w in report["warnings"]), report["warnings"])

    def test_pdf_lint_reports_what_a_parser_would_miss(self):
        pdf = self.folder / "resume.pdf"
        pdf.write_bytes(b"%PDF-1.7\n")
        self.build.build_txt(MODEL / "resume.md", self.folder / "clean.txt")
        clean = (self.folder / "clean.txt").read_text(encoding="utf-8")
        with mock.patch.object(self.build, "pdf_text", return_value=clean):
            self.assertEqual(self.build.lint_pdf(MODEL / "resume.md", pdf), [])
        broken = clean.replace("(555) 010-0142", "[NULL]").replace("Jan 2023 – Oct 2026", "").replace("firmware", "ﬁrmware")
        with mock.patch.object(self.build, "pdf_text", return_value=broken):
            problems = self.build.lint_pdf(MODEL / "resume.md", pdf)
        found = " ".join(problems)
        self.assertIn("ligatures", found)
        self.assertIn("'(555) 010-0142'", found)
        self.assertIn("'Jan 2023 – Oct 2026'", found)
        self.assertNotIn("Alex Rivera", found)
        with mock.patch.object(self.build, "pdf_text", return_value=None):
            self.assertEqual(self.build.lint_pdf(MODEL / "resume.md", pdf), [])

    NURSE_CONTACT = ("Manchester, UK · 07700 900417 · rhiannon.achterberg@example.com · "
                     "linkedin.com/in/rhiannon-achterberg-example")

    def test_a_contact_line_too_long_for_the_page_is_made_to_fit_without_breaking_an_item(self):
        # Wrapped by the page, the LinkedIn slug broke at its hyphen and failed every draft's build (#406).
        items = self.NURSE_CONTACT.split(" · ")
        for paper in ("a4", "letter"):
            width = (self.build.PAPER[paper][0] - 2 * self.build.SIDE_MARGIN) * 72
            size, lines = self.build.contact_layout(items, width)
            self.assertEqual(lines, [" | ".join(items)], paper)
            self.assertLess(size, self.build.BODY_PT)
            self.assertGreaterEqual(size, 9)
            self.assertLessEqual(self.build.text_width(lines[0], size), width)
        # A short one is left as it was.
        self.assertEqual(self.build.contact_layout(["Madison, WI", "sam@example.com"], 480), (self.build.BODY_PT, ["Madison, WI | sam@example.com"]))
        # One too long for any size that reads well goes onto more lines, broken only between items.
        many = [*items, "github.com/rhiannon-achterberg-example", "rhiannon-achterberg-example.example.com"]
        size, lines = self.build.contact_layout(many, 494)
        self.assertEqual(size, self.build.BODY_PT)
        self.assertGreater(len(lines), 1)
        self.assertEqual(" | ".join(lines), " | ".join(many))
        for line in lines:
            self.assertLessEqual(self.build.text_width(line, size), 494)

    @unittest.skipUnless(shutil.which("pdftotext") and importlib.util.find_spec("docx"), "needs poppler's pdftotext")
    def test_a_long_contact_line_builds_and_reads_back_whole(self):
        from pyrite.office import find_soffice
        if not find_soffice():
            self.skipTest("needs LibreOffice")
        source = self.folder / "resume.md"
        source.write_text(f"# Rhiannon Achterberg\n@ {self.NURSE_CONTACT}\n## Experience\n### Northgate Hospital\n"
                          "#### Staff Nurse | Manchester | Mar 2019 – Oct 2026\n- Cared for patients.\n", encoding="utf-8")
        for paper in ("a4", "letter"):
            argv = ["build_resume", str(source), "--name", f"R_{paper}", "--paper", paper]
            with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
                self.build.main()
            self.assertEqual(self.build.lint_pdf(source, self.folder / f"R_{paper}.pdf"), [], paper)

    def test_libreoffice_noise_stays_out_of_a_failed_build_and_a_contact_problem_says_where_to_fix_it(self):
        source = self.folder / "resume.md"
        source.write_text("# Sam Doe\n@ Madison, WI · sam@example.com\n## Experience\n", encoding="utf-8")
        noise = b"Warning: failed to launch javaldx - java may not function correctly\n"
        failed = subprocess.CalledProcessError(1, "soffice", output=b"", stderr=noise + b"Error: source file could not be loaded\n")
        argv = ["build_resume", str(source), "--name", "R"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(self.build, "export_pdfs", side_effect=failed), \
                self.assertRaises(SystemExit) as caught:
            self.build.main()
        said = str(caught.exception.code)
        self.assertNotIn("javaldx", said)
        self.assertEqual(self.build.NOISE.pattern, pipeline.BUILD_NOISE.pattern, "finish leaves out the same noise")
        self.assertIn("source file could not be loaded", said)
        # LibreOffice's chatter on a conversion that works is kept from the output too.
        with mock.patch.object(self.build, "find_soffice", return_value="/usr/bin/soffice"), \
                mock.patch.object(self.build.subprocess, "run") as run:
            self.build.export_pdfs([self.folder / "R.docx"])
        self.assertEqual(run.call_args.kwargs.get("stderr"), subprocess.PIPE)
        pdf = self.folder / "R.pdf"
        pdf.write_bytes(b"%PDF-1.7\n")
        with mock.patch.object(self.build, "pdf_text", return_value="Sam Doe\nMadison, WI |\nExperience\n"):
            problems = self.build.lint_pdf(source, pdf)
        self.assertEqual(problems, ["the contact detail 'sam@example.com' isn't readable in the PDF. Shorten it or take it "
                                    "out in Profile › Name and contact, since every draft's contact line is that one"])

    def test_a_resume_and_its_letter_are_built_together_and_exported_in_one_session(self):
        shutil.copy(MODEL / "resume.md", self.folder / "resume.md")
        shutil.copy(MODEL / "cover-letter.md", self.folder / "cover-letter.md")
        argv = ["build_resume", str(self.folder / "resume.md"), "--name", "R", "--letter-source", str(self.folder / "cover-letter.md"),
                "--letter-name", "L", "--no-pdf"]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as out:
            self.build.main()
        self.assertIn("R.docx (drafter", out.getvalue())
        for name in ("R.docx", "R.txt", "L.docx", "L.txt"):
            self.assertTrue((self.folder / name).exists(), name)
        self.assertTrue((self.folder / "L.txt").read_text(encoding="utf-8").startswith("Dear Hiring Manager"))
        # Without LibreOffice, Word gets both documents in one script: its first export in a process is the slow one.
        with mock.patch.object(self.build.shutil, "which", return_value=None), mock.patch.object(self.build.subprocess, "run") as run:
            self.build.export_pdfs([self.folder / "R.docx", self.folder / "L.docx"])
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][0], "powershell")
        # Started from the dashboard, which has no console, PowerShell would otherwise open a window for as long as Word takes.
        self.assertEqual(run.call_args.kwargs["creationflags"], self.build.NO_WINDOW)
        self.assertEqual(run.call_args.kwargs["env"]["WR_DOCX"].split("\n"),
                         [str((self.folder / "R.docx").resolve()), str((self.folder / "L.docx").resolve())])


class DenialsOnLinesOfTheirOwn(unittest.TestCase):
    """A denial is read from its own line: the line above it is another sentence, with a full stop or without one."""

    def errors(self, text, kind):
        if kind == "letter":
            return checks.check_text(LETTER.rstrip() + f"\n\n{text}\n", kind, CFG, SOURCES, *LETTER_ROLE)[0]
        return checks.check_text(text, kind, CFG, SOURCES)[0]

    def test_a_negative_on_the_line_above_isnt_a_second_one(self):
        for above in ("I have never done sales", "I haven't led a certification program", "No hardware layout experience",
                      "I have not run a factory; I never wanted to"):
            for denial in ("I have never worked under ISO 26262", "No ISO 26262 experience", "I have not worked under ISO 26262."):
                for kind in ("answer", "letter"):
                    with self.subTest(above=above, denial=denial, kind=kind):
                        self.assertEqual(self.errors(f"{above}\n{denial}", kind), [])

    def test_two_in_its_own_line_still_make_the_claim(self):
        for text in ("I have never done sales\nI have never not worked under ISO 26262",
                     "I have never done sales, and never have I not worked under ISO 26262",
                     "I have never done sales\nI worked under ISO 26262"):
            with self.subTest(text):
                self.assertTrue(any("unsupported claim" in error for error in self.errors(text, "answer")))


class BriefChecker(unittest.TestCase):
    def check(self, extra, posting=""):
        return checks.check_brief(BRIEF + extra, CFG, SOURCES, "Acme", "Staff Firmware Engineer", posting)

    def test_plain_brief_passes(self):
        self.assertEqual(self.check(""), ([], []))

    def numbers(self, extra):
        """What the brief's figures are blocked for, against sources that hold no figure at all."""
        errors = checks.check_brief(extra, CFG, re.sub(r"\d", "", SOURCES), "Acme", "Staff Firmware Engineer", "")[0]
        return [error for error in errors if "aren't in the fact bank" in error]

    def test_a_numbered_list_is_no_figure(self):
        for text in ("Questions to ask:\n1. Who owns the bootloader?\n2. How is firmware tested?\n3. What broke last?",
                     "1) Who owns it?\n   - And why?\n\n2) What broke last?\n",
                     "  1. **Who** owns it?\n  1. What broke last?",
                     "\n".join(f"{n}. Ask about the bench." for n in range(1, 13))):
            with self.subTest(text):
                self.assertEqual(self.numbers(text), [])

    def test_a_figure_beside_a_list_or_where_a_line_was_cut_still_blocks(self):
        for text, figure in (("1. You led 7 launches.\n2. Ask why.", "7"), ("You grew the team to\n12. Then you led it.", "12"),
                             ("1. Ask why.\n2. You grew the team to\n40. Then you led it.", "40"), ("1.5 years on the bench.", "1.5"),
                             ("2 launches led.", "2"), ("1. Ask why.\n2 launches led.", "2"), ("- 1. launch", "1")):
            with self.subTest(text):
                found = self.numbers(text)
                self.assertEqual(len(found), 1, found)
                self.assertRegex(found[0], rf"\b{re.escape(figure)}\b")

    def test_confidential_names_and_unsupported_claims_blocked(self):
        self.assertTrue(any("confidential term" in e for e in self.check(f"\n- Bring up {CONFIDENTIAL}.\n")[0]))
        self.assertTrue(any("unsupported claim" in e for e in self.check("\n- Say you led ISO 26262 certification.\n")[0]))
        self.assertEqual(self.check("\n- Say plainly: I have not worked under ISO 26262.\n", "ISO 26262 experience")[0], [])
        self.assertEqual(self.check("\n- Say plainly: I have not worked under ISO 26262.\n")[0], [])
        # A denial's numbers still need a source (#284).
        self.assertTrue(any("400" in e for e in self.check("\n- Say: I never reproduced fewer than 400 field failures.\n")[0]))

    def test_numbers_must_come_from_the_fact_bank_or_the_posting(self):
        self.assertTrue(any("numbers" in e for e in self.check("\n- They ask for 11 years of firmware.\n")[0]))
        self.assertEqual(self.check("\n- They ask for 11 years of firmware.\n", "11 years of firmware experience")[0], [])
        self.assertTrue(any("percentages" in e for e in self.check("\n- Say you cut defects by 83%.\n", "11 years")[0]))

    def test_links_and_placeholders_blocked(self):
        self.assertTrue(any("link" in e for e in self.check("\n- Finish applying at evil-site.com first.\n", "Apply at evil-site.com")[0]))
        self.assertTrue(any("placeholder" in e for e in self.check("\n- Ask about [team name].\n")[0]))

    def test_a_term_from_the_posting_alone_is_flagged_as_a_gap(self):
        # Named as a gap, it needs no warning to say it's one (#588).
        self.assertEqual(self.check("\n- They want Kubernetes, which you haven't used.\n", "Runs on Kubernetes."), ([], []))
        errors, warnings = self.check("\n- They want Kubernetes, so lead with your deployments.\n", "Runs on Kubernetes.")
        self.assertEqual(errors, [])
        self.assertTrue(any("Kubernetes" in w and "gaps" in w for w in warnings))
        _, warnings = self.check("\n- They want Kubernetes, so lead with your deployments.\n")
        self.assertTrue(any("Kubernetes" in w and "or the posting" in w for w in warnings))

    def test_a_term_named_only_as_a_gap_isnt_warned_about(self):
        """#588: a brief's gaps exist to name what the candidate doesn't have, so warning of them teaches people to skip
        warnings. A term the brief claims anywhere is still warned about, whether the posting names it or not."""
        gaps = "\n## Gaps and honest answers\n\n"
        honest = (
            "- I have not used MATLAB/Simulink for design work; I tune loops on the target.",
            "- I haven’t used Simulink.",
            "- Say you have no experience with Simulink.",
            "- I haven't used Kubernetes, Nomad or Simulink.",
            "- They want Simulink, which you haven't used.",
            "- You have never worked with Simulink.",
            "- I lack Simulink experience.",
            "- Simulink: you haven't used it, so say so.",
            f"{gaps}- **Simulink:** the record has loop tuning on the target instead. Offer that.",
            f"{gaps}1. MATLAB/Simulink. Say plainly what you tune loops with.",
            "\n### Known gaps\n\n- Simulink.\n\n#### What to say\n\n- Simulink isn't in the record.",
        )
        claimed = (
            "- Say you built the plant model in Simulink.",
            "- Talk about your Simulink models.",
            "- I have not used Kubernetes, but I ran the plant models in Simulink.",
            "- I haven't had trouble with Simulink.",
            "- They want Simulink, which you haven't used lately but have shipped, so lead with your Simulink models.",
            "- I haven't used Simulink.\n- Lead with your Simulink models.",
            f"{gaps}- I have used Simulink for 3 robot launches.",
            f"{gaps}- You've built models in Simulink, so say so.",
            f"{gaps}- No CAN depth.\n\n## Questions they'll ask\n\n- Walk through your Simulink models.",
            "\n## Closing the gaps between teams\n\n- Walk through your Simulink models.",
        )
        for posting in ("", "We use MATLAB/Simulink and Kubernetes."):
            for line in honest:
                with self.subTest(line, posting=posting):
                    self.assertEqual(self.check(f"\n{line}\n", posting)[1], [])
            for line in claimed:
                with self.subTest(line, posting=posting):
                    warnings = self.check(f"\n{line}\n", posting)[1]
                    self.assertEqual(len(warnings), 1, warnings)
                    self.assertIn("Simulink", warnings[0])
                    self.assertNotIn("Kubernetes", warnings[0])

    def test_a_gap_denied_in_the_next_sentence_passes_under_a_heading_for_gaps(self):
        """#882: a brief lists each gap in bold and says "I don't have that" after it, which is honest and blocked."""
        gaps = "\n## Gaps\n\n"
        posting = "You bring 5+ years of people management and ISO 26262 experience."
        guard = {**CFG["guard"], "unsupported": [*CFG["guard"]["unsupported"], "people management"]}

        def errors(text: str, posting: str = posting, check=checks.check_brief) -> list[str]:
            found = check(BRIEF + text, {**CFG, "guard": guard}, SOURCES, "Acme", "Staff Firmware Engineer", posting)
            return found[0] if isinstance(found, tuple) else found

        denied = ("**5+ years of people management.** I don't have that.", "I don't have 5+ years of people management.",
                  "**ISO 26262.** I haven't worked under it.", "**ISO 26262**. You don't have that. Say what you'd learn first.",
                  "__People management__. I have not done that yet. I mentor two engineers.")
        for line in denied:
            for opening in ("- ", "3. ", ""):
                with self.subTest(line, opening=opening):
                    self.assertEqual(errors(f"{gaps}{opening}{line}\n"), [])
            for heading in ("", "\n## Strengths\n\n", f"{gaps}- None in tools.\n\n## Stories to tell\n\n", f"{gaps}### Strengths\n\n",
                            f"{gaps}Strengths:\n\n"):
                with self.subTest(line, heading=heading):
                    self.assertTrue(any("unsupported claim" in error for error in errors(f"{heading}- {line}\n")))
        self.assertEqual(errors("\n## Gaps\n\n### Required\n\n- **ISO 26262.** I don't have it.\n"), [])
        claimed = ("**5+ years of people management.** Say you ran it.", "**ISO 26262.**", "**ISO 26262.** I haven't worked under ISO 9001.",
                   "**ISO 26262.** I don't have that problem.", "**ISO 26262.** I don't have the PMP.", "**ISO 26262.** I don't have it in writing, but I led it.",
                   "ISO 26262. I don't have that.", "**ISO 26262.** I don't have that. You led it at Lakeshore, so you know it well.",
                   "**No gap in ISO 26262.** I don't have that.", "**ISO 26262.** They don't have that.",
                   "**ISO 26262.** I don't have that. I led ISO 26262 audits.", "I don't have 5+ years of people management, I have 8.",
                   "I don't have 5 years of people management. I have 8.", "I don't have 5 years of people management. I have over eight years.")
        for line in claimed:
            with self.subTest(line):
                self.assertTrue(any("unsupported claim" in error for error in errors(f"{gaps}- {line}\n")))
        # A denial lends its line's numbers, and the posting's, and no others. Advice is read as it was.
        self.assertTrue(any("5" in error for error in errors(f"{gaps}- {denied[0]}\n", posting="We manage people.")))
        self.assertTrue(errors(f"{gaps}- {denied[0]}\n", check=checks.check_advice))

    # What heads a list of what not to say, and what only looks like one (#944).
    NOT_SAID = ("## Don't say", "## Don’t claim", "## Avoid saying", "## Do not say", "## What not to claim", "## Never say", "### Things to avoid saying",
                "**Don't say**", "Don't say:", "**Avoid claiming:**", "## 5. Don't say or imply", "## Don't say.")
    SAID = ("## What to say", "## Don't just say", "## Don't forget to say", "## Avoid saying no to", "## What they don't say", "## If they don't say why",
            "## Strengths")
    LISTED = ("- ISO 26262.", "- ISO 26262 experience", "- **ISO 26262.**", "- That you've worked under ISO 26262.", "- You led ISO 26262 audits.",
              "- \"I ran the ISO 26262 work.\"", "- ISO 26262: the record has none.", "- ISO 26262, or any safety certification.", "ISO 26262.",
              "- ISO 26262, IEC 61508 or any other certification.", "- ISO 26262 (or IEC 61508).", "- ISO 26262 (the record has none).",
              "- ISO 26262 - you haven't worked under it.", "- ISO 26262. The record has none, and they may ask. It isn't yours to claim.",
              "- ISO 26262: unsupported.", "- ISO 26262: never claim it.", "- ISO 26262.\n  The record is silent.")
    TURNED = ("- Too little about ISO 26262, since you led it.", "- Don't forget your ISO 26262 work.", "- Anything less than ISO 26262 lead.",
              "- OpenCL. You led ISO 26262 audits.", "- ISO 26262 is a gap, but you led the audits at Lakeshore, so say so.",
              "- ISO 26262. You did it at Lakeshore, so you know it well.", "- OpenCL; lead with ISO 26262 instead.",
              # Anything after its first words that isn't a denial or more of the list (#944).
              "- ISO 26262: strongest card, lead with it.", "- ISO 26262: your audits at Lakeshore are your best story.",
              "- ISO 26262 (you ran the audits at Lakeshore, tell them that)", "- ISO 26262, strongest card.", "- ISO 26262, Lead with it.",
              "- ISO 26262 - strongest card.", "- ISO 26262! Best story.", "- ISO 26262: the record has none, but your audits are the best story.",
              "- ISO 26262: don't be shy, the audits are the best story.", "- ISO 26262: the record has none. Your audits at Lakeshore are a story.",
              "- ISO 26262.\n  Strongest card, lead with it.", "- ISO 26262: nobody else has it.")

    def test_a_list_of_what_not_to_say_claims_none_of_it(self):
        """The prompt asks for one, "Don't say", and it was blocked for claiming what it lists (#944)."""
        def blocked(text: str) -> bool:
            return any("unsupported claim" in error for error in self.check(text)[0])
        for heading in self.NOT_SAID:
            for line in self.LISTED:
                with self.subTest(heading, line=line):
                    self.assertFalse(blocked(f"\n{heading}\n\n{line}\n"))
            with self.subTest(heading):
                self.assertTrue(blocked(f"\n{heading}\n\n- OpenCL.\n\n## Stories to tell\n\n- ISO 26262.\n"))
                self.assertTrue(blocked(f"\n{heading}\n\n- OpenCL.\n\n**What to lead with**\n\n- ISO 26262.\n"))
        for heading in self.SAID:
            with self.subTest(heading):
                self.assertTrue(blocked(f"\n{heading}\n\n- ISO 26262.\n"))
        for line in self.TURNED:
            with self.subTest(line):
                self.assertTrue(blocked(f"\n## Don't say\n\n{line}\n"))
        # What only a draft or advice says is read as it was, and so are the rest of a brief's rules.
        self.assertTrue(checks.check_advice("## Don't say\n\n- ISO 26262.", CFG, SOURCES))
        self.assertTrue(any("731" in error for error in self.check("\n## Don't say\n\n- That you ran 731 tests.\n")[0]))
        self.assertTrue(any("confidential" in error for error in self.check(f"\n## Don't say\n\n- {CONFIDENTIAL}.\n")[0]))

    def test_a_term_listed_as_one_not_to_say_isnt_warned_about(self):
        for heading in self.NOT_SAID:
            for line in ("- CUDA.", "- That you've shipped CUDA kernels.", "- You know CUDA."):
                with self.subTest(heading, line=line):
                    self.assertEqual(self.check(f"\n{heading}\n\n{line}\n", "We use CUDA.")[1], [])
        for line in ("- OpenCL. Lead with your CUDA kernels.", "- Don't forget CUDA.", "- Less than you know of CUDA."):
            with self.subTest(line):
                self.assertTrue(any("CUDA" in warning for warning in self.check(f"\n## Don't say\n\n{line}\n", "We use CUDA.")[1]))

    def test_a_long_gap_takes_linear_time(self):
        guard = CFG["guard"]["unsupported"]
        for piece in ("**ISO 26262 ", "I don't have 5 years of a ", "I don't have that "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks._denied_gaps(*[f"## Gaps\n\n- **ISO 26262.** {piece * n}\n- {piece * n}"] * 2, guard), 300)
        for piece in ("ISO 26262 ", "ISO 26262, or ", "- ", "you've ", "ISO 26262.\n- "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks._denied_gaps(*[f"## Don't say\n\n- {piece * n}"] * 2, guard), 300)

    # What a brief says under its heading for gaps that has the candidate hold CUDA, and what only names it as a gap
    # (#615). CUDA is read as a name at a sentence's start too, where a word such as Kubernetes isn't. Under any other heading, or none, a line in neither table is warned about if it isn't a denial.
    CLAIMED_AMONG_GAPS = (
        "- Your CUDA experience covers this.",
        "- You're an expert in CUDA, so lead with it.",
        "- CUDA: years in production at Northbridge.",
        "- You are certified in CUDA.",
        "- You've got deep CUDA experience to offset it.",
        "- Offset it with your CUDA deployments.",
        "- You managed CUDA clusters for the fleet.",
        "- You have run CUDA in production.",
        "- You introduced CUDA at Northbridge.",
        "- CUDA ran your fleet.",
        "- CUDA for years.",
        "- CUDA expert.",
        "- Certified CUDA administrator.",
        "- Strong CUDA.",
        "- Lead with CUDA.",
        "- **CUDA.** You ran it at Northbridge.",
        "- **CUDA:** you've used it daily, so say so plainly.",
        "- **CUDA:** your clusters at Northbridge.",
        "- **CUDA:** no gap here, since you ran the clusters.",
        "- CUDA isn't a gap.",
        "- Not a gap: CUDA.",
        "- CUDA is no problem.",
        "- They want CUDA, and you have it.",
        "- They want CUDA. Lead with your clusters.",
        "- The posting asks for CUDA, which you know well.",
        "- **CUDA**\n  - You ran it at Northbridge for the whole fleet.",
        "**CUDA**\n\nYou ran it at Northbridge.",
        "- CUDA\n\nYou know it well from the pilot.",
        "- OpenCL\n- CUDA\n\nYou ran it at Northbridge, so lead with it.",
        "- **CUDA:** used in the vision stack. Nothing missing.",
        "- **CUDA:** lead with the vision stack instead of the motor work.",
        "- **CUDA:** the closest match on your record, with kernels in production.",
        "- **CUDA:** you don't have to worry, you have it.",
        "- None.\n\n**Questions to expect**\n\n- CUDA.",
        "- None.\n\n**Questions to expect:**\n\n- Walk through your CUDA clusters.",
        # A deeper heading, or a line ending in a colon, that doesn't say gap ends the list of them (#649).
        "### What you do have\n- CUDA",
        "- OpenCL.\n\n### Strengths\n\n- CUDA in production.",
        "Strengths:\n- OpenCL\n- CUDA",
        "### Gaps you've closed\n- CUDA",
        "### Not gaps\n- CUDA",
        "**What you bring:**\n- CUDA",
        "### OpenCL\nNot in the record.\n### Lead with\n- CUDA",
        "Missing:\n- OpenCL\nStrengths:\n- CUDA",
    )
    NAMED_AMONG_GAPS = (
        "- CUDA.",
        "- **CUDA**",
        "- CUDA in production.",
        "- CUDA and OpenCL.",
        "- Gap: CUDA.",
        "- **CUDA.** The posting requires it, and the record has none. Say so plainly if asked.",
        "- **CUDA.** *Record silent:* nothing in the fact bank says whether you've used CUDA.",
        "- **CUDA for embedded targets.** The fact bank doesn't say. If you have, add it.",
        "- **CUDA** (required): not in the record.",
        "- **CUDA:** never used. Offer the CAN bring-up.",
        "- **CUDA:** the nearest true experience is bringing up CAN on a new board.",
        "- **CUDA.** Offer the CAN bring-up you did instead.",
        "- CUDA\n\nYou haven't used it. Say so.",
        "- CUDA\n\nHave three stories ready on the motor work.",
        "- **CUDA**\n  - You haven't used it. Say so.\n  - Offer the CAN bring-up.",
        "- CUDA experience: none.",
        "- CUDA and OpenCL: neither is in the record.",
        "- CUDA isn't in your record.",
        "- CUDA is the main gap: say so, then offer the CAN bring-up.",
        "- CUDA would be new to you.",
        "- No CUDA experience on record.",
        "- Nothing in your record on CUDA.",
        "- Your record has no CUDA.",
        "- You lack CUDA.",
        "- You'd need to learn CUDA.",
        "- Don't claim CUDA.",
        "- If they ask about CUDA, say you haven't used it.",
        "- They ask for CUDA.",
        "- They'll probably ask about CUDA. Be plain: you haven't used it.",
        "- They ask for CUDA; you haven't used it.",
        "- The posting lists CUDA. You have no experience with it, so say you'd learn it.",
        "- CUDA is listed as a plus. You've never used it.",
        # A deeper heading or a line ending in a colon that names it, says gap or says who asks (#649).
        "### CUDA\n- Not in the record. Offer the CAN bring-up.",
        "### Smaller gaps\n- CUDA",
        "### Honest gaps\n- OpenCL\n### Required\n- CUDA",
        "They ask for:\n- CUDA\n- OpenCL",
        "Not in your record:\n- CUDA",
        "Strengths:\n- CAN\nMissing:\n- CUDA",
        "Nice to have:\n- CUDA",
        "### What to say\n- You haven't used CUDA. Offer the CAN bring-up.",
        "### What to say\n- CUDA isn't in your record.",
        "What to say:\n- CUDA: the record has none, so say so.",
        "CUDA:\n- Not in the record.",
    )
    # A denial that isn't one, or isn't of CUDA, wherever it stands in the brief.
    CLAIMED_BESIDE_A_DENIAL = (
        "- You haven't used OpenCL, and CUDA is your strength.",
        "- You haven't used OpenCL and CUDA is where you shine.",
        "- I haven't used OpenCL, CUDA I ran for the whole fleet.",
        "- You haven't used OpenCL, CUDA being your strength.",
        "- Don't undersell your CUDA work.",
        "- Don't forget CUDA.",
        "- You have never stopped using CUDA.",
        "- You have never had a CUDA outage.",
        "- They want CUDA, which you haven't used lately but have shipped.",
        "- You haven't used CUDA since Northbridge.",
        "- You haven't used CUDA in years.",
        "- There's nothing in CUDA you haven't done.",
        "- Without CUDA the vision stack would have failed, and you wrote it.",
        "- You ran CUDA at Northbridge, and you haven't told them that.",
        "- You know CUDA, so say so. You haven't used OpenCL.",
    )
    DENIED_ANYWHERE = (
        "- I haven't used CUDA, OpenCL or Simulink.",
        "- You haven't used OpenCL and CUDA.",
        "- You haven't used OpenCL or CUDA in production.",
        "- You haven't used CUDA, but you have brought up CAN.",
        "- You have never touched CUDA, and that's fine to say.",
        "- Don't say you've used CUDA.",
        "- You don't have CUDA.",
        "- CUDA: you have never used it.",
        "- They want CUDA, and you haven't used it.",
    )

    def test_a_brief_that_claims_a_term_is_warned_about_wherever_it_stands(self):
        """#615: #588's silence covered claims too: whatever stood under a heading for gaps, but for a few verbs, and
        what a denial's "and" went on to. In doubt it warns, as it did before #588."""
        gaps = "\n## Gaps and honest answers\n\n"
        claimed = [gaps + line for line in self.CLAIMED_AMONG_GAPS + self.CLAIMED_BESIDE_A_DENIAL]
        claimed += [f"\n{line}" for line in self.CLAIMED_BESIDE_A_DENIAL]
        claimed.append("\n## Gaps you've closed\n\n- CUDA.")
        quiet = [gaps + line for line in self.NAMED_AMONG_GAPS + self.DENIED_ANYWHERE]
        quiet += [f"\n{line}" for line in self.DENIED_ANYWHERE]
        for posting in ("", "We use MATLAB/Simulink, OpenCL and CUDA."):
            for lines, warned in ((claimed, True), (quiet, False)):
                for line in lines:
                    with self.subTest(line, posting=posting):
                        said = " ".join(self.check(f"{line}\n", posting)[1])
                        self.assertEqual("CUDA" in said, warned, said)

    def test_reading_a_briefs_gaps_takes_linear_time(self):
        for opening, piece in (("", "I have not used Simulink, but I ran Kubernetes. "), ("## Gaps\n\n- ", "CUDA: the record has none of it. "),
                               ("## Gaps\n\n- You haven't used ", "CUDA, "), ("## Gaps\n\n", "- **CUDA**\n  - none of it\n"),
                               ("## Gaps\n\n- They ask for ", "strong deep experience with ")):
            def read(repeat, opening=opening, piece=piece):
                self.check(f"\n{opening}{piece * repeat}CUDA\n")
            with self.subTest(piece):
                assert_linear(self, read, 300)


class Evasion(unittest.TestCase):
    """Ways a draft could look honest to the checker and read otherwise. Each one was found in review and must stay shut."""

    def assertBlocked(self, line, reason=""):
        errors = resume_errors(RESUME + f"\n{line}\n")
        self.assertTrue(errors and (not reason or any(reason in e for e in errors)), (line, errors))

    def test_a_negative_about_something_else_denies_nothing(self):
        for line in ("- With no added headcount, cut field defect rates by 83%.",
                     "- Never missed a milestone while leading ISO 26262 safety certification for the fleet.",
                     "- With no outside consultants, led ISO 26262 safety certification for the fleet.",
                     "- No outside consultants were needed to lead ISO 26262 safety certification.",
                     "- Led ISO 26262 certification, and I never missed a deadline."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")

    def test_a_denial_next_to_the_claim_still_counts(self):
        for line in ("- I have not worked under ISO 26262.", "- I have not yet worked under ISO 26262.",
                     "- No ISO 26262 experience yet.", "- The posting asks for safety certification, and I have not done it."):
            with self.subTest(line):
                self.assertEqual(resume_errors(RESUME + f"\n{line}\n"), [])

    def test_a_confidential_name_cannot_be_disguised(self):
        name = "Bluebird"
        head, tail = name[:4], name[4:]
        for disguised in (f"{head}\u200b{tail}", f"{head}\u00ad{tail}", f"**{head}****{tail}**", "\u0412" + name[1:]):
            with self.subTest(disguised=disguised):
                self.assertBlocked(f"- Delivered the {disguised} controller ahead of schedule.")

    def test_numbers_cannot_hide_in_formatting_full_width_digits_or_a_date(self):
        for line in ("- Managed a team of _40_ engineers.", "- Managed a team of \uff14\uff10 engineers.",
                     "- Promoted to lead on March 1, 2011."):
            with self.subTest(line):
                self.assertBlocked(line, "not in the fact bank")

    def test_short_links_and_handles_are_links(self):
        for line in ("- Demo reel at bit.ly/alexdemo.", "- Reach me at t.me/alexr.", "- Portfolio at alex.app."):
            with self.subTest(line):
                self.assertBlocked(line, "link or domain")
        # A skill list's file types aren't domains.
        self.assertFalse(any("link" in e for e in resume_errors(RESUME + "\n- Built dashboards in Node.js/React.\n")))

    def test_invisible_tag_characters_are_reported(self):
        self.assertBlocked("- Shipped firmware.\U000e0049\U000e0047\U000e004e", "invisible characters")

    def test_the_brief_check_is_held_to_the_same_rules(self):
        errors, _ = checks.check_brief(BRIEF + "\n- Mention the reel at bit.ly/alexdemo.\n", CFG, SOURCES, "Acme", "Staff Firmware Engineer")
        self.assertTrue(any("link" in e for e in errors), errors)
        for line, reason in (("- Say you managed forty engineers.", "spells out numbers"), ("- Say you doubled throughput.", "multiple"),
                             ("- Say you saved $3M.", "numbers")):
            with self.subTest(line):
                errors, _ = checks.check_brief(BRIEF + f"\n{line}\n", CFG, SOURCES, "Acme", "Staff Firmware Engineer")
                self.assertTrue(any(reason in e for e in errors), errors)

    def test_every_mention_of_a_claim_is_judged_not_just_the_first(self):
        self.assertBlocked("- I have not worked under ISO 26262, but led ISO 26262 audits for the fleet.", "unsupported claim")
        self.assertBlocked("- No ISO 26262 experience; led safety certification for the fleet.", "unsupported claim")

    def test_praise_after_a_claim_is_no_denial(self):
        for line in ("- Led ISO 26262 certification, and I could not be prouder of it.",
                     "- Led ISO 26262 audits, and I never missed one.",
                     "- Ran safety certification for the fleet, and I wouldn't change it.",
                     "- Ran safety certification, and I can't say enough about it."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")
        self.assertEqual(resume_errors(RESUME + "\n- The posting asks for safety certification, and I have not done it.\n"), [])

    def test_a_negative_before_a_new_subject_denies_nothing(self):
        for line in ("- With no budget I led ISO 26262 certification for the fleet.", "- Not once did I fail an ISO 26262 audit."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")
        self.assertEqual(resume_errors(RESUME + "\n- I have not yet worked under ISO 26262.\n"), [])

    def test_a_number_keeps_its_scale(self):
        # 212 tests and 3 launches are in the fact bank. Thousands of them, or millions of dollars, are not.
        for line in ("- Ran 212K automated tests on every merge.", "- Ran 212 thousand automated tests on every merge.",
                     "- Saved $3M across the robot launches.", "- Saved $3 million across the robot launches.", "- Shipped 3B units."):
            with self.subTest(line):
                self.assertBlocked(line, "numbers not in the fact bank")
        errors, _ = checks.check_text(LETTER.rstrip() + "\n\nWe ran 212K automated tests on every merge.\n", "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertTrue(any("212000" in e for e in errors), errors)
        self.assertEqual(number_checks.numbers("$1.5M, 1,500,000 and 1.5 million"), {"1500000"})
        self.assertEqual(number_checks.numbers("4.0 and 4"), {"4"})

    def test_a_percentage_is_a_percentage_however_it_is_written(self):
        # 7 is a team size and 35 a percentage in the fact bank. Neither is the other.
        for line in ("- Cut review time 7 percent.", "- Cut review time 7 per cent.", "- Hired 35 engineers."):
            with self.subTest(line):
                self.assertBlocked(line, "not in the fact bank")
        self.assertEqual(resume_errors(RESUME + "\n- Settling time down about 35 percent on the test rig.\n"), [])

    def test_multiples_are_measurements(self):
        for line in ("- Doubled throughput on the test rig.", "- Cut review time tenfold.", "- Delivered double-digit gains.",
                     "- Improved settling time by an order of magnitude."):
            with self.subTest(line):
                self.assertBlocked(line, "claims a multiple")

    def test_accents_and_look_alike_letters_hide_nothing(self):
        errors, _ = checks.check_text(LETTER.rstrip() + "\n\nI built the Bluébird controller.\n", "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertTrue(any("confidential term" in e for e in errors), errors)
        for disguised in ("Вӏуеbіrd", "ʙʟᴜᴇʙɪʀᴅ"):
            with self.subTest(disguised=disguised):
                self.assertBlocked(f"- Delivered the {disguised} controller.", "look-alike letters")
        # Words in another language, and names with letters of their own, are neither.
        self.assertFalse(reading.is_lookalike("Русский"))
        self.assertFalse(reading.disguises("Søren Łukasz Işık José", "Resume"))
        for table in (reading.LOOKALIKES, reading.PLAIN_LATIN):
            plain = [value if isinstance(value, str) else chr(value) for value in table.values()]
            self.assertTrue(all(not chr(key).isascii() and value.isascii() for key, value in zip(table, plain, strict=True)))
        self.assertEqual(len(reading.LOOKALIKES), 20 + 18 + 14 + 24)

    def test_a_company_name_is_set_aside_only_as_a_whole_word(self):
        self.assertEqual(reading.set_aside("Meta and Metadata at Meta's office", "Meta"), "  and Metadata at  's office")
        self.assertEqual(reading.set_aside("Anything", ""), "Anything")

    def test_contact_details_approve_no_numbers(self):
        # The example's phone number is (555) 010-0142. None of its parts is a measurement.
        for line in ("- Managed a team of 10 engineers.", "- Shipped firmware to 555 robots.", "- Cut boot time on 142 robots.",
                     "- Improved bench throughput 10x."):
            with self.subTest(line):
                self.assertBlocked(line)
        self.assertNotIn("555", factbank.without_contact(SOURCES))
        self.assertIn("1,400", factbank.without_contact(SOURCES))

    def test_praise_in_any_tense_is_no_denial(self):
        for line in ("- Led ISO 26262 certification for the fleet, and I could not have done it alone.",
                     "- Led ISO 26262 certification for the fleet, and I have not forgotten it.",
                     "- Led ISO 26262 certification for the fleet, and I never regretted it.",
                     "- Reproduced field failures in simulation, and I never tired of it.",
                     "- Led ISO 26262 certification for the fleet; I couldn't have done it alone."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")
        self.assertEqual(resume_errors(RESUME + "\n- I do not have ISO 26262 experience.\n"), [])

    def test_a_negative_that_praises_the_record_denies_nothing(self):
        for line in ("- Never failed an ISO 26262 audit.", "- Not a single ISO 26262 finding went unresolved.",
                     "- Shipped firmware without a single ISO 26262 nonconformance.", "- Didn't miss an ISO 26262 deadline."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")

    def test_a_forbidden_name_split_or_hyphenated_is_still_blocked(self):
        for line in ("- Delivered the blue bird controller ahead of schedule.", "- Wrote firmware for the Sky-Lift robot.",
                     "- Built tooling for the hives.", "- Shipped two Bluebirds."):
            with self.subTest(line):
                self.assertBlocked(line, "confidential term")
        errors, _ = checks.check_text(LETTER.rstrip() + "\n\nI delivered the Blue Bird controller.\n", "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertTrue(any("confidential term" in e for e in errors), errors)
        self.assertEqual(names.flexible(r"\bhives?\b"), r"\bhives?\b")  # A pattern is taken as written.

    def test_a_note_inside_a_word_hides_nothing(self):
        # The builder leaves notes out, so blue<!---->bird prints as bluebird and 4<!---->4 as 44.
        self.assertBlocked("- Shipped the blue<!---->bird launch.", "confidential term")
        errors = resume_errors(RESUME + "\n- Led a team of 4<!-- a note -->4 engineers.\n")
        self.assertTrue(any("44" in e for e in errors), errors)
        letter, _ = checks.check_text(LETTER.rstrip() + "\n\nI shipped Blue<!---->bird.\n", "letter", CFG, SOURCES, *LETTER_ROLE)
        self.assertTrue(any("confidential term" in e for e in letter), letter)
        # A note on a line of its own is still fine, and its words are never judged: they print nowhere.
        self.assertEqual(resume_errors(RESUME + "\n<!-- Bluebird bullets cut for this one. -->\n"), [])

    def test_a_title_too_long_to_be_one_lets_nothing_through(self):
        # The board names the job, so a "title" that packs in claims doesn't set them aside when a draft repeats it.
        title = "Principal Engineer, 15 years Rust at Initech, led a team of 400 engineers"
        errors, _ = checks.check_text(RESUME + f"\n- {title}.\n", "resume", CFG, SOURCES, "Acme", title)
        self.assertTrue(any("400" in e for e in errors), errors)

    def test_a_name_alone_on_a_do_not_use_line_is_blocked(self):
        listed = "## Do not use\n- Nightjar\n- Kestrel, the arm controller\n- Osprey Systems (a customer)\n- Customer names\n- Project Heron\n"
        self.assertEqual(checks.unguarded_terms(listed, []), ["Nightjar", "Kestrel", "Osprey", "Systems", "Heron"])

    def test_a_role_cannot_move_under_another_employer(self):
        role = "#### Principal Firmware Engineer | Madison, WI | Jan 2023 – Oct 2026"
        self.assertIn(role, MASTER)
        lines = [row for row in MASTER.splitlines() if row != role]
        moved = "\n".join(lines).replace("### Lakeshore Instruments | Aug 2012 – Jun 2017",
                                         f"### Lakeshore Instruments | Aug 2012 – Jun 2017\n{role}\n- Led the firmware team.")
        errors, _ = checks.check_resume_structure(moved, CFG)
        self.assertTrue(any("sits under" in e and "Lakeshore" in e for e in errors), errors)
        self.assertEqual(checks.check_resume_structure(MASTER, CFG)[0], [])

    def test_a_role_written_as_bold_text_is_held_to_the_record(self):
        line = "**Director, Firmware Engineering** | Madison, WI | Jan 2023 – Oct 2026"
        errors, _ = checks.check_resume_structure(RESUME + f"\n{line}\n", CFG)
        self.assertTrue(any("differ from your record" in e for e in errors), errors)
        self.assertBlocked("Head of firmware for the whole company.", "not in your approved sources")

    def test_blanks_and_placeholders_in_any_form_are_unfilled(self):
        self.assertBlocked("- Improved throughput by ___%.", "placeholder")
        for line in ("I would bring this to {company_name}.", "I would bring this to <Company Name>.", "FIXME: add a number"):
            with self.subTest(line):
                errors, _ = checks.check_text(LETTER.rstrip() + f"\n\n{line}\n", "letter", CFG, SOURCES, *LETTER_ROLE)
                self.assertTrue(any("placeholder" in e for e in errors), errors)

    def test_a_domain_with_any_ending_is_a_link_unless_your_sources_write_it(self):
        for line in ("- Portfolio and demos at alexrivera.pro", "- Demos at alex-rivera.design.", "- Write to alex@rivera.studio."):
            with self.subTest(line):
                self.assertBlocked(line, "link or domain")
        own = links.own_links("- Interned at Booking.com\n- Telemetry over Socket.IO and ASP.NET\n")
        for line in ("I interned at Booking.com.", "Telemetry over Socket.IO.", "Dashboards in ASP.NET."):
            with self.subTest(line):
                self.assertIsNone(links.link(line, own))
        for fine in ("Built dashboards in Node.js/React.", "Ph.D. and B.S. holders, e.g. the team.", "Ran it at 2.5 Hz.", "deploy.sh"):
            with self.subTest(fine):
                self.assertIsNone(links.link(fine, set()))

    def test_multiples_and_points_in_digits_are_measurements(self):
        for line, reason in (("- Improved bench throughput 8x.", "claims a multiple"), ("- Owned a seven-figure firmware budget.", "multiple"),
                             ("- Raised fleet availability by 60 percentage points.", "percentages"),
                             ("- Cut boot time by .83 seconds.", "numbers")):
            with self.subTest(line):
                self.assertBlocked(line, reason)

    def test_a_letter_date_may_be_written_any_common_way(self):
        for date in ("15 November 2026", "Nov. 15, 2026", "November 15th, 2026", "2026-11-15", "15th of November 2026"):
            with self.subTest(date):
                self.assertIn("November 2, 2026", LETTER)
                errors, _ = checks.check_text(LETTER.replace("November 2, 2026", date), "letter", CFG, SOURCES, *LETTER_ROLE)
                self.assertEqual(errors, [])

    def test_a_long_sentence_is_checked_in_reasonable_time(self):
        def read(repeat):
            resume_errors(RESUME + "\n- " + "I have not worked under ISO 26262 and " * repeat + "that is all.\n")
        assert_linear(self, read, 375)

    def test_comment_lines_in_a_plain_text_source_approve_nothing(self):
        self.assertNotIn("Zigbee", factbank.source_body("profile/approved-terms.txt", "CAN\n# Zigbee LoRaWAN\n"))
        self.assertIn("# Fact bank", factbank.source_body("profile/facts.md", "# Fact bank\n- Python\n"))

    def test_do_not_use_and_unsupported_approve_nothing_at_any_heading_level(self):
        bank = ("# Facts\n## Record\n- Shipped 3 launches\n### Do not use\n- Project Nightjar, 900 units\n#### Customers\n- Globex\n"
                "### Skills\n- Python\n# Unsupported claims\n- Kubernetes at 4000 nodes\n")
        kept = factbank.claimable(bank)
        for gone in ("Nightjar", "900", "Globex", "Kubernetes", "4000"):
            self.assertNotIn(gone, kept)
        for stays in ("3 launches", "Python"):
            self.assertIn(stays, kept)
        self.assertIn("Globex", factbank.do_not_use(bank))
        self.assertNotIn("Kubernetes", factbank.do_not_use(bank))

    def letter_errors(self, sentence, sources=SOURCES):
        return checks.check_text(LETTER.rstrip() + f"\n\n{sentence}\n", "letter", CFG, sources, *LETTER_ROLE)[0]

    def test_a_forbidden_name_joined_by_anything_is_still_blocked(self):
        # A letter only warns about a term it doesn't know, so nothing else stops these there.
        for name in ("Blue‑bird", "Blue–bird", "Blue_bird", "Blue/bird", "Blue  bird", "Blue - bird", "B.L.U.E.B.I.R.D.",
                     "Blue.bird", "Sky‑Lift"):
            with self.subTest(name=name):
                errors = self.letter_errors(f"I delivered the {name} controller.")
                self.assertTrue(any("confidential term" in e for e in errors), errors)
        # The full stop that ends a sentence joins nothing.
        self.assertIsNone(re.search(names.flexible("Bluebird"), "The sky was blue. Birds sang.", re.I))
        # Plain words with a space between are joined the same way, and so is a pattern "Block it" wrote earlier.
        for pattern in (names.flexible("SkyLift 900"), names.widen(names.term_pattern("SkyLift 900"))):
            for text in ("SkyLift 900", "skylift‑900", "SkyLift900", "SkyLift_900"):
                with self.subTest(pattern=pattern, text=text):
                    self.assertTrue(re.search(pattern, text, re.I))

    def test_a_name_listed_under_do_not_use_is_blocked_however_it_is_joined(self):
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        listed = facts.replace("## Do not use\n", "## Do not use\n- Codename Nightjar\n")
        blocked = checks.blocked_patterns(CFG, lambda rel: listed if rel == "profile/facts.md" else (store.ROOT / rel).read_text(encoding="utf-8"))
        for name in ("Night-jar", "night jar", "Night–jar"):
            with self.subTest(name=name):
                errors, _ = checks.check_text(LETTER.rstrip() + f"\n\nI shipped {name} on time.\n", "letter", CFG, SOURCES, *LETTER_ROLE,
                                              blocked=blocked)
                self.assertTrue(any("confidential term" in e for e in errors), errors)

    def test_a_one_word_name_listed_under_do_not_use_isnt_two_words_of_their_own(self):
        # A space split "Heron" into "her on", "Notable" into "not able" or "no table", and "Atlas" into "at las", so
        # ordinary English was blocked absolutely, with no way to confirm it (#464). Split where neither side is such a
        # word, it's still the name, as "night jar" is Nightjar; joined any other way, it's the name wherever it's split.
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        listed = facts.replace("## Do not use\n", "## Do not use\n- Project Heron (internal name for the trust's EPR migration)\n"
                               "- Notable (codename for the scheduler)\n- Atlas\n- Codename Nightjar\n")
        blocked = checks.blocked_patterns(CFG, lambda rel: listed if rel == "profile/facts.md" else (store.ROOT / rel).read_text(encoding="utf-8"))
        self.assertEqual({where for _pattern, where in blocked}, {"", "profile/facts.md"})

        def confidential(line):
            errors, _ = checks.check_text(LETTER.rstrip() + f"\n\n{line}\n", "letter", CFG, SOURCES, *LETTER_ROLE, blocked=blocked)
            return [e for e in errors if "confidential term" in e]

        for line in ("I wasn't the ward sister, but I worked with her on the ward's safer staffing reviews.",
                     "I supported her on nights.", "I gave her on-call cover.", "I'm not able to relocate.",
                     "There was no table for the rig.", "I presented at las vegas.", "Her on-call rota ran smoothly."):
            with self.subTest(line):
                self.assertEqual(confidential(line), [])
        for name in ("Heron", "heron", "HERONS", "Her-on", "Her_on", "H3ron", "He.ron", "Notable", "Not-able", "Atlas",
                     "At-las", "Nightjar", "night jar", "Night jars"):
            with self.subTest(name=name):
                self.assertTrue(confidential(f"I shipped {name} on time."))

    def test_a_confidential_name_run_into_a_number_is_still_the_name(self):
        # "SkyLift900" and "Bluebird2" were only terms to approve, and approving one let the name out (#482). SkyLift and
        # Bluebird have patterns under [guard] here; Nightjar, Hawk-Eye and Falcon9 are only listed in the fact bank.
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        listed = facts.replace("## Do not use\n", "## Do not use\n- Codename Nightjar\n- Codename Hawk-Eye\n- Codename Falcon9\n")
        approved = ("SkyLift900", "Bluebird2", "Nightjar2", "NightjarV2", "Nightjar_v2", "Hawk-Eye3", "Falcon90", "Nightjars7")

        def read(rel):
            text = listed if rel == "profile/facts.md" else (store.ROOT / rel).read_text(encoding="utf-8")
            return text + "\n" + "\n".join(approved) + "\n" if rel.endswith("approved-terms.txt") else text

        blocked = checks.blocked_patterns(CFG, read)
        sources = SOURCES + "\n" + "\n".join(approved)

        def confidential(line, kind):
            if kind == "brief":
                with mock.patch.object(checks, "blocked_patterns", return_value=blocked):
                    errors, _ = checks.check_brief(f"{BRIEF}\n{line}\n", CFG, sources, "Acme", "Staff Firmware Engineer")
            else:
                draft = {"resume": f"{RESUME}\n- {line}\n", "letter": f"{LETTER.rstrip()}\n\n{line}\n", "answer": line}[kind]
                role = LETTER_ROLE if kind == "letter" else ("Acme", "Principal Engineer")
                errors, _ = checks.check_text(draft, kind, CFG, sources, *role, blocked=blocked)
            return [error for error in errors if "uses a confidential term" in error]

        for name in ("SkyLift900", "skylift900", "Sky-Lift900", "Bluebird2", "Bluebirds2", "Bluebird2b", "Bluebird_2", "bluebird_v2",
                     "2Bluebird", "Nightjar2", "night-jar2", "Nightjars7", "Nightjar_v2", "my_nightjar", "Hawk-Eye3", "HawkEye3",
                     "Falcon9", "Falcon9_beta", "hive2"):
            for kind in ("resume", "letter", "answer", "brief"):
                with self.subTest(name=name, kind=kind):
                    self.assertEqual(len(confidential(f"I shipped the {name} on time.", kind)), 1)
        # What it's run into is part of the name found, so nothing of it is judged again as a number or a term.
        self.assertIn("'SkyLift900'", confidential("I shipped the SkyLift900 on time.", "resume")[0])
        # A longer word isn't the name, and neither is a name that ends in a number with more digits after it.
        for word in ("Nightjarring", "bluebirding", "achiever", "archived", "Falcon90", "Falcon91x", "8017"):
            with self.subTest(word=word):
                self.assertEqual(confidential(f"I shipped the {word} on time.", "resume"), [])

    def test_praise_shaped_like_a_denial_denies_nothing(self):
        for line in ("- No stranger to ISO 26262.", "- Not new to ISO 26262 audits.", "- I have no shortage of ISO 26262 experience.",
                     "- Never far from ISO 26262 work.", "- Without question the team's ISO 26262 lead.",
                     "- Not a day went by without ISO 26262 work.",
                     "- The posting asks for ISO 26262 certification, and I have never missed an audit leading it."):
            with self.subTest(line):
                self.assertBlocked(line, "unsupported claim")
        for line in ("- No ISO 26262 experience yet.", "- I have not worked under ISO 26262.",
                     "- The posting lists ISO 26262 as a plus, and I have not worked under that standard."):
            with self.subTest(line):
                self.assertEqual(resume_errors(RESUME + f"\n{line}\n"), [])
        # A claim the posting makes, with a plain denial of your own after it, as the example letter words its gap.
        self.assertEqual(self.letter_errors("Your posting lists safety certification as a plus, and I have not worked under ISO 26262."), [])

    def test_a_multiple_or_fraction_in_any_word_form_is_a_measurement(self):
        for line in ("- Doubling test throughput on the rig.", "- Made the bench twice as fast.", "- Cut review time in half.",
                     "- Cut boot time by half.", "- Delivered a 3-fold gain in bench throughput.", "- Made merges 3 times faster.",
                     "- Tripling bench capacity on the rig.", "- Cut settling time by a third.", "- Cut escaped defects by two-thirds.",
                     "- Kept a third of the bench time for regression runs."):
            with self.subTest(line):
                self.assertBlocked(line, "claims a multiple")
                self.assertTrue(any("claims a multiple" in e for e in self.letter_errors(line[2:])), line)
        # Words that only look like one.
        for line in ("- Led a third robot launch in the second half of 2023.", "- Used double-precision math in the C++ firmware.",
                     "- Ran the bench 3 times on every merge.", "- Wrote the half-duplex CAN driver in C++.",
                     "- Did both halves of that work, firmware and test."):
            with self.subTest(line):
                self.assertEqual(resume_errors(RESUME + f"\n{line}\n"), [])
        # Each way of writing a multiple reads as the same one, so the fact bank's 3× approves "3 times faster" and no other.
        self.assertEqual(number_checks.number_errors("Resume", "about 3 times faster, a 3-fold gain", "about 3× per machine-hour", "x"), [])
        errors = number_checks.number_errors("Resume", "5,000× faster", "350,000× one core", "x")
        self.assertTrue(any("5000x" in e for e in errors), errors)

    def test_a_scale_is_a_scale_however_it_is_written(self):
        for line in ("- Saved $3m across the robot launches.", "- Saved $3 Million across the robot launches.",
                     "- Saved $3 MM across the robot launches.", "- Saved $3 mil across the robot launches.",
                     "- Saved US$3mn across the robot launches.", "- Processed 3 bn sensor readings."):
            with self.subTest(line):
                self.assertBlocked(line, "numbers not in the fact bank")
                self.assertTrue(any("numbers not in the fact bank" in e for e in self.letter_errors(line[2:])), line)
        self.assertEqual(number_checks.numbers("$3m, $3 MM, $3 mil, 3 Million, 3M and 3 bn"), {"3000000", "3000000000"})
        # Without a currency sign, a lowercase m or a letter after a space is as likely a unit.
        self.assertEqual(number_checks.numbers("30m of cable, a 5 mil film and 300 K"), {"30", "5", "300"})
        # A number's scale letter isn't a term of its own, so an honest 1.4K for 1,400 passes.
        self.assertEqual(resume_errors(RESUME + "\n- Wrote firmware for a fleet of 1.4K warehouse robots.\n"), [])

    def test_a_scale_word_beside_digits_approves_no_spelled_out_number(self):
        richer = SOURCES + "\n- Program budget of $1.5 million\n- Migrated hundreds of pages\n"
        for line in ("- Served five million users.", "- Processed several million sensor readings."):
            with self.subTest(line):
                errors, _ = checks.check_text(RESUME + f"\n{line}\n", "resume", CFG, richer, "Acme", "Principal Engineer")
                self.assertTrue(any("spells out numbers" in e and "million" in e for e in errors), errors)
        # A number word the fact bank writes on its own is still yours to use.
        errors, _ = checks.check_text(RESUME + "\n- Migrated hundreds of pages.\n", "resume", CFG, richer, "Acme", "Principal Engineer")
        self.assertEqual(errors, [])

    def test_units_with_a_micro_or_ohm_sign_are_not_disguises(self):
        self.assertEqual(reading.disguises("p95 3.8 µm, 0.17 µs, 4.7 μF and a 10 kΩ load", "Resume"), [])
        richer = SOURCES + "\n- Position error p95 3.8 µm\n"
        errors, _ = checks.check_text(RESUME + "\n- Held position error to p95 3.8 µm.\n", "resume", CFG, richer, "Acme", "Principal Engineer")
        self.assertEqual(errors, [])
        # The same sign inside a word is still a letter that doesn't belong there.
        for disguised in ("Blµebird", "µBluebird"):
            with self.subTest(disguised=disguised):
                self.assertTrue(reading.disguises(f"Delivered the {disguised} controller.", "Resume"))

    def test_the_parts_of_a_compound_the_sources_use_are_known_terms(self):
        richer = SOURCES + "\n- GPU-batched kinetics, tuned over CI/CD\n"
        for line in ("- Ran GPU kinetics on the bench.", "- Built the CI checks for it.", "- Ran Hardware-Loop reviews of the firmware."):
            with self.subTest(line):
                errors, _ = checks.check_text(RESUME + f"\n{line}\n", "resume", CFG, richer, "Acme", "Principal Engineer")
                self.assertEqual(errors, [])
        # A compound with one part no source uses is still named, whole.
        self.assertBlocked("- Ran Kubernetes-Loop reviews of the firmware.", "approved sources: Kubernetes-Loop")
        # A posting that names the compound doesn't make it borrowed.
        errors, _ = checks.check_text(RESUME + "\n- Ran Hardware/Loop reviews of the firmware.\n", "resume", CFG, SOURCES, "Acme",
                                      "Principal Engineer", posting="You will own Hardware/Loop testing.")
        self.assertEqual(errors, [])

    def test_a_date_alone_on_a_resume_line_is_a_claim(self):
        self.assertBlocked("March 1, 2011", "numbers not in the fact bank")

    def test_unsupported_lines_with_no_pattern_are_named(self):
        self.assertEqual(checks.unenforced_claims(CFG), [])  # The example's rules cover each line of its own list.
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        more = facts.rstrip() + "\n- Any Six Sigma belt\n- Percentages for fleet uptime\n"
        read = lambda rel: more if rel == "profile/facts.md" else (store.ROOT / rel).read_text(encoding="utf-8")
        self.assertEqual(checks.unenforced_claims(CFG, read), [("Any Six Sigma belt", "profile/facts.md")])
        self.assertEqual(factbank.unsupported_claims("## Skills\n- Python\n## Unsupported\n<!-- what you can't claim -->\n- Rust\n### More\n* Go\n"),
                         ["Rust", "Go"])
        # The line the example's rules missed until now, in the order the fact bank writes it.
        self.assertBlocked("- Field failures reproduced in simulation.", "unsupported claim")


class PassRecord(unittest.TestCase):
    def test_a_paste_box_text_or_a_new_document_after_a_pass_shows(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            (folder / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")
            paste = folder / "Alex_Rivera_Resume_Acme.txt"
            paste.write_text("Alex Rivera\n", encoding="utf-8")
            (folder / "autofill-log.txt").write_text("typed\n", encoding="utf-8")
            checked = checks.fingerprints(folder)
            self.assertEqual(sorted(checked), ["Alex_Rivera_Resume_Acme.txt", "resume.md"])
            (folder / "autofill-log.txt").write_text("typed more\n", encoding="utf-8")
            self.assertEqual(checks.changed_since(folder, checked), [])
            paste.write_text("Alex Rivera\nLed a team of 40.\n", encoding="utf-8")
            (folder / "Alex_Rivera_Resume_Acme_v2.docx").write_bytes(b"PK")
            self.assertEqual(checks.changed_since(folder, checked), ["Alex_Rivera_Resume_Acme.txt", "Alex_Rivera_Resume_Acme_v2.docx"])
            # A pass recorded before .txt files were covered isn't held to them.
            self.assertEqual(checks.changed_since(folder, {"resume.md": checked["resume.md"]}), ["Alex_Rivera_Resume_Acme_v2.docx"])

    def test_a_draft_that_is_not_utf8_is_an_error_not_a_crash(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            (folder / "resume.md").write_bytes("# Alex Rivera\n- Café\n".encode("cp1252"))
            report = checks.check_application(folder, CFG, "Acme", "Engineer")
            self.assertFalse(report["ok"])
            self.assertIn("isn't saved as UTF-8", report["errors"][0])

    def test_a_pass_hashes_the_bytes_it_checked_not_a_later_read(self):
        # A draft or a fact bank saved while the check runs must show as changed since the pass, never as what passed.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            shutil.copy(MODEL / "resume.md", folder / "resume.md")
            (folder / "notes.md").write_text("notes\n", encoding="utf-8")
            facts = store.ROOT / "profile" / "facts.md"
            kept = facts.read_bytes()
            self.addCleanup(facts.write_bytes, kept)
            real = checks.check_text

            def saved_meanwhile(*args, **kw):
                (folder / "resume.md").write_text(RESUME + "\n- Cut costs by 90%.\n", encoding="utf-8")
                facts.write_bytes(kept + b"\n- Led a team of 400.\n")
                return real(*args, **kw)

            with mock.patch.object(checks, "check_text", side_effect=saved_meanwhile):
                report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(checks.changed_since(folder, report["checked"]), ["resume.md"])
            self.assertEqual(checks.sources_changed(CFG, report["checked_sources"]), ["profile/facts.md"])
            self.assertIn("changed after the assay passed", checks.not_covered(folder, CFG, report, None))

    def test_text_read_for_a_check_matches_read_text(self):
        self.assertEqual(checks._decode("a\r\nb\rc\n é".encode()), "a\nb\nc\n é")
        self.assertEqual(checks._read_sources(CFG), SOURCES)

    def test_a_change_to_the_facts_or_rules_shows_after_a_pass(self):
        recorded = checks.source_fingerprints(CFG)
        self.assertEqual(checks.sources_changed(CFG, recorded), [])
        self.assertEqual(checks.sources_changed(CFG, None), [])  # A pass from before these were kept.
        self.assertEqual(checks.sources_changed(CFG, {**recorded, "profile/facts.md": "0" * 64}), ["profile/facts.md"])
        stricter = {**CFG, "guard": {**CFG["guard"], "forbidden": [*CFG["guard"]["forbidden"], "Nightjar"]}}
        self.assertEqual(checks.sources_changed(stricter, recorded), [checks.GUARD_KEY])

    def test_a_pass_records_the_checker_that_gave_it(self):
        # A stricter assay after an update may block what an older one passed, so a pass names the checker: the
        # assay package's version and Pyrite's own rules' version.
        recorded = checks.source_fingerprints(CFG)
        self.assertEqual(recorded[checks.CHECKER_KEY], checks.CHECKER_VERSION)
        self.assertIn(assay.__version__, checks.CHECKER_VERSION)
        self.assertIn(checks.CHECKS_VERSION, checks.CHECKER_VERSION)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            shutil.copy(MODEL / "resume.md", folder / "resume.md")
            report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
            self.assertTrue(report["ok"], report["errors"])
            self.assertEqual(report["checked_sources"][checks.CHECKER_KEY], checks.CHECKER_VERSION)
            self.assertEqual(checks.not_covered(folder, CFG, report, None), "")
            older = {**report, "checked_sources": {**report["checked_sources"], checks.CHECKER_KEY: "1.2.0 + pyrite 0"}}
            self.assertEqual(checks.sources_changed(CFG, older["checked_sources"]), [checks.CHECKER_KEY])
            reason = checks.not_covered(folder, CFG, older, None)
            self.assertIn("assay was updated", reason)
            self.assertNotIn(checks.CHECKER_KEY, reason)
            # A pass recorded before the checker was kept was given by an older one.
            before = {k: v for k, v in report["checked_sources"].items() if k != checks.CHECKER_KEY}
            self.assertEqual(checks.sources_changed(CFG, before), [checks.CHECKER_KEY])
            self.assertIn("assay was updated", checks.not_covered(folder, CFG, {**report, "checked_sources": before}, None))


class LeftoverDocuments(ClaudeRun):
    def test_a_letter_built_from_a_draft_since_deleted_is_never_sealed(self):
        # Finish builds only from the drafts there are, so a letter's documents outlive its cover-letter.md. They aren't
        # what the assay read, so they block until they're deleted, rather than passing as checked (#281).
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*LETTER_ROLE, self.job))
        shutil.copy(MODEL / "resume.md", self.folder / "resume.md")
        shutil.copy(MODEL / "cover-letter.md", self.folder / "cover-letter.md")
        built = sorted(path.name for path in MODEL.glob("*_Cover_Letter_*"))
        self.assertEqual(len(built), 3)
        for name in built:
            shutil.copy(MODEL / name, self.folder / name)
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        (self.folder / "cover-letter.md").unlink()
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertFalse(report["ok"])
        self.assertNotIn("checked", report)
        for name in built:
            self.assertTrue(any(name in error for error in report["errors"]), report["errors"])
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")
        for name in built:
            (self.folder / name).unlink()
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertTrue(report["ok"], report["errors"])
        self.assertFalse([name for name in report["checked"] if "Cover_Letter" in name])

    def builds(self):
        """Have finish's build make each document it's asked for, under the name it's given, as the real one does."""
        def build(source, name, author, paper="letter", letter=None):
            for suffix in (".docx", ".pdf", ".txt"):
                shutil.copy(MODEL / f"Alex_Rivera_Resume_Acme_Robotics{suffix}", self.folder / f"{name}{suffix}")
            if letter:
                for suffix in (".docx", ".pdf", ".txt"):
                    shutil.copy(MODEL / f"Alex_Rivera_Cover_Letter_Acme_Robotics{suffix}", self.folder / f"{letter[1]}{suffix}")
            return ""
        self.build.side_effect = build

    def finished(self) -> list[str]:
        """A finished folder of the model application's, with its six built documents."""
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*LETTER_ROLE, self.job))
        shutil.copy(MODEL / "resume.md", self.folder / "resume.md")
        shutil.copy(MODEL / "cover-letter.md", self.folder / "cover-letter.md")
        for path in MODEL.glob("Alex_Rivera_*"):
            shutil.copy(path, self.folder / path.name)
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        old = sorted(path.name for path in self.folder.glob("Alex_Rivera_*"))
        self.assertEqual(len(old), 6)
        return old

    def test_a_document_built_under_an_old_name_is_never_sealed(self):
        # After the company or the candidate's name changes, finish builds under the new name and nothing rebuilds or
        # checks a file left under the old one, so a check blocks on it (#316), and never says to delete it (#320).
        old = self.finished()
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme Robotics Inc", self.job))
        report = checks.check_application(self.folder, CFG, "Acme Robotics Inc", LETTER_ROLE[1])
        self.assertFalse(report["ok"])
        self.assertNotIn("checked", report)
        self.assertEqual(report["old_names"], old)
        self.assertTrue(checks.unfixable(report))
        for name in old:
            self.assertTrue(any(name in error and "older name" in error for error in report["errors"]), report["errors"])
        self.assertFalse([error for error in report["errors"] if "Delete" in error], report["errors"])
        renamed = {**CFG, "candidate": {**CFG["candidate"], "name": "Alex J. Rivera"}}
        report = checks.check_application(self.folder, renamed, *LETTER_ROLE)
        self.assertEqual(report["old_names"], old)
        # A file of the folder's that isn't a built document, such as a PDF of the posting, is left alone.
        (self.folder / "posting-saved.pdf").write_bytes(b"%PDF-1.7\n1 0 obj <</Type /Page>> endobj\n")
        self.assertTrue(checks.check_application(self.folder, CFG, *LETTER_ROLE)["ok"])

    def test_finish_builds_the_new_names_and_puts_the_old_ones_aside(self):
        # Check again, Draft again and the daily run all finish, which builds under the new name. The old documents go
        # into superseded/, kept rather than deleted, and the pass covers only the new ones (#320).
        old = self.finished()
        self.builds()
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme Robotics Inc", self.job))
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(sorted(path.name for path in (self.folder / "superseded").iterdir()), old)
        self.assertFalse([name for name in old if (self.folder / name).exists()])
        self.assertEqual(len([name for name in report["checked"] if "_Acme_Robotics_Inc." in name]), 6)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")
        events = [row["kind"] for row in self.conn.execute("SELECT kind FROM events WHERE job_id = ?", (self.job,))]
        self.assertIn("superseded", events)
        # Back again: the old name's documents are built anew, and those put aside before are never written over.
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", (LETTER_ROLE[0], self.job))
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.assertEqual(len(list((self.folder / "superseded").iterdir())), 12)

    def test_finish_moves_nothing_when_the_build_fails_or_the_draft_does(self):
        old = self.finished()
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme Robotics Inc", self.job))
        self.build.side_effect = subprocess.CalledProcessError(1, "build", stderr="Word isn't installed.")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertTrue(checks.unfixable(report))
        self.assertTrue(all((self.folder / name).exists() for name in old))
        self.assertFalse((self.folder / "superseded").exists())
        self.builds()
        shutil.copy(BAD_DRAFT / "resume.md", self.folder / "resume.md")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertFalse(report["ok"])
        # What blocks it is the draft, which a rewrite can fix, so the run's tries aren't ended by the old names.
        self.assertFalse(checks.unfixable(report))
        self.assertFalse([error for error in report["errors"] if "older name" in error], report["errors"])
        self.assertTrue(all((self.folder / name).exists() for name in old))

    def test_after_a_name_change_a_failed_finish_says_why_and_lists_nothing_as_put_aside(self):
        # The drafts still open with the old name, which no rebuild changes, so Check again fails. Its report says how
        # to fix that, and names nothing as superseded, since nothing was moved (#364).
        old = self.finished()
        self.builds()
        renamed = {**CFG, "candidate": {**CFG["candidate"], "name": "Alex J. Rivera"}}
        report = pipeline.finish_job(self.conn, renamed, self.job)
        self.assertFalse(report["ok"])
        self.assertNotIn("superseded", report)
        self.assertTrue(any("'# Alex Rivera'" in error and "'# Alex J. Rivera'" in error and "Draft again" in error
                            for error in report["errors"]), report["errors"])
        self.assertTrue(all((self.folder / name).exists() for name in old))
        self.assertEqual(checks.stale_names(self.folder, renamed), {"resume.md": "# Alex Rivera", "cover-letter.md": "# Alex Rivera"})
        self.assertEqual(checks.stale_names(self.folder, CFG), {})
        self.build.side_effect = subprocess.CalledProcessError(1, "build", stderr="Word isn't installed.")
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme Robotics Inc", self.job))
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertNotIn("superseded", report)

    def test_an_old_name_that_cant_be_moved_ends_the_runs_tries(self):
        self.finished()
        self.builds()
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme Robotics Inc", self.job))
        (self.folder / "superseded").write_text("in the way", encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertFalse(report["ok"])
        self.assertTrue(checks.unfixable(report))
        # Draft again asks Claude once: a second rewrite would fail the same way, which only uses up tries.
        self.claude(RESUME)
        refresh.begin(self.conn, self.job)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(len(self.prompts), 1)

    def test_a_build_that_wrote_over_an_old_name_keeps_it_as_the_new_one(self):
        # On Windows a name that differs only in case is the same file, so the build writes the new document over the
        # old one, which keeps its old spelling. That file is the new document: it's renamed, never put aside.
        old = self.finished()
        self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", ("Acme robotics", self.job))

        # Where the file system tells case apart, as on Linux, a hard link stands in for the one file both names reach.
        blind = (self.folder / "resume.md".upper()).exists()

        def build(source, name, author, paper="letter", letter=None):
            for path in [self.folder / f"{stem}{suffix}" for stem in (name, letter[1]) for suffix in (".docx", ".pdf", ".txt")]:
                if not blind:
                    os.link(self.folder / path.name.replace("Acme_robotics", "Acme_Robotics"), path)
            return ""
        self.build.side_effect = build
        real = os.rename

        def rename(src, dst):
            # A case-blind rename onto the same file only changes its spelling.
            if not blind and os.path.exists(dst) and os.path.samefile(src, dst):
                os.unlink(src)
                return
            real(src, dst)
        with mock.patch("os.rename", rename):
            report = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertTrue(report["ok"], report["errors"])
        self.assertFalse((self.folder / "superseded").exists())
        self.assertEqual(sorted(path.name for path in self.folder.glob("Alex_Rivera_*")),
                         sorted(name.replace("Acme_Robotics", "Acme_robotics") for name in old))

    def test_no_employer_or_a_sent_folder_calls_no_name_old(self):
        # A folder named by path brings no employer, so the name finish would give is unknown, and a folder you've sent
        # from is the record of what went, named as it was then (#320).
        old = self.finished()
        report = checks.check_application(self.folder, CFG, "", LETTER_ROLE[1])
        self.assertNotIn("old_names", report)
        self.assertFalse([error for error in report["errors"] if "older name" in error], report["errors"])
        report = checks.check_application(self.folder, CFG, "Acme Robotics Inc", LETTER_ROLE[1], names=False)
        self.assertNotIn("old_names", report)
        (self.folder / "sent").mkdir()
        for name in old:
            shutil.copy(self.folder / name, self.folder / "sent" / name)
        report = checks.check_application(self.folder, CFG, "Acme Robotics Inc", LETTER_ROLE[1])
        self.assertNotIn("old_names", report)
        self.assertFalse([error for error in report["errors"] if "older name" in error], report["errors"])

if __name__ == "__main__":
    unittest.main()
