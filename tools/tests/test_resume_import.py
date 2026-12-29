"""`pyrite import-resume`: a resume someone already has, read into Pyrite's Markdown form for them to correct."""
import base64
import contextlib
import importlib.util
import io
import itertools
import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from pathlib import Path

import support
from support import CODE_ROOT

import build_resume
from pyrite import checks, cli, doctor, factsdoc, profile, resumeimport, server, steps, store, workspace

EXAMPLE = CODE_ROOT / "example" / "profile" / "resume.md"
HAVE_DOCX = importlib.util.find_spec("docx") is not None

# A resume laid out the way many are: capitals, a skills list with labels, an employer line above its roles, dates in
# two forms, a bullet wrapped onto a second line, and an employer whose dates and place are on its own line.
MESSY = """JORDAN LEE
Senior Software Engineer
Springfield, IL | (555) 010-0199 | jordan.lee@example.com | github.com/jlee-example

PROFESSIONAL SUMMARY
Software engineer with ten years building payment systems and the
tools around them.

TECHNICAL SKILLS
Languages: Go, Python, SQL
Cloud: AWS, Terraform

EXPERIENCE
Initech — Springfield, IL
Senior Software Engineer    Jan 2021 - Present
• Led the move of the ledger service to Go, cutting p99 latency
  from 400 ms to 90 ms.
• Mentored 3 engineers.
Software Engineer    06/2018 – 12/2020
• Built the reconciliation job.

Globex Corporation | Chicago, IL | March 2015 to May 2018
Backend Developer
• Wrote billing APIs.

EDUCATION
B.S. Computer Science, University of Illinois, 2015
"""

# An academic CV, whose titles name a lab or a department after a comma (#567).
ACADEMIC = """Jules Ortega
jules.ortega@example.org | (555) 010-0142 | Lakeview, ST

EXPERIENCE
Postdoctoral Researcher, Robot Perception Lab, Northfield University    2023 - Present
- Built a factor-graph state estimator for field robots.

Westbrook University | Westbrook, ST
PhD Researcher, Department of Electrical Engineering    2018 - 2023
- Thesis on visual-inertial localization.

EDUCATION
PhD, Electrical Engineering, Westbrook University, 2023
"""

MESSY_MARKDOWN = """# Jordan Lee
= Senior Software Engineer
@ Springfield, IL · (555) 010-0199 · jordan.lee@example.com · github.com/jlee-example

## Summary
Software engineer with ten years building payment systems and the tools around them.

## Skills
- **Languages:** Go, Python, SQL
- **Cloud:** AWS, Terraform

## Experience
### Initech
#### Senior Software Engineer | Springfield, IL | Jan 2021 – Present
- Led the move of the ledger service to Go, cutting p99 latency from 400 ms to 90 ms.
- Mentored 3 engineers.
#### Software Engineer | Springfield, IL | Jun 2018 – Dec 2020
- Built the reconciliation job.
### Globex Corporation | Mar 2015 – May 2018
#### Backend Developer | Chicago, IL
- Wrote billing APIs.

## Education
- B.S. Computer Science, University of Illinois, 2015
"""


def headings(text: str) -> list[str]:
    """The ### employer names and #### role lines, which every draft must match word for word."""
    found = []
    for row in text.splitlines():
        if row.startswith("### "):
            found.append(row.split(" | ")[0])
        elif row.startswith(("#### ", "## ", "- ", "# ")):
            found.append(row)
    return found


class Tmp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class RoundTrip(Tmp):
    """The example's master, built the way Pyrite builds a resume, reads back as the same master."""

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_a_built_docx_reads_back_as_its_master(self):
        build_resume.build_docx(EXAMPLE, self.dir / "r.docx")
        found = resumeimport.draft(self.dir / "r.docx", "Alex Rivera")
        self.assertEqual(headings(found.text), headings(EXAMPLE.read_text(encoding="utf-8")))
        self.assertEqual((found.notes, found.problems), ([], []))

    def test_a_built_text_file_reads_back_as_its_master(self):
        build_resume.build_txt(EXAMPLE, self.dir / "r.txt")
        found = resumeimport.draft(self.dir / "r.txt", "Alex Rivera")
        self.assertEqual(headings(found.text), headings(EXAMPLE.read_text(encoding="utf-8")))
        self.assertEqual(found.problems, [])
        # The name is written as search.toml has it, though the text file has it in capitals.
        self.assertTrue(found.text.startswith("# Alex Rivera\n"))


class Layouts(Tmp):
    def test_a_common_layout_reads_into_the_form(self):
        found = resumeimport.draft(self.write("r.txt", MESSY))
        self.assertEqual(found.text, MESSY_MARKDOWN)
        self.assertEqual(found.problems, [])
        self.assertEqual(found.notes, ["The name was in capitals, so it reads 'Jordan Lee' now. Check its spelling."])

    def test_the_drafted_master_builds(self):
        # The builder reads place and dates by position, so a role with no place must still have its bar.
        text = resumeimport.convert([resumeimport.Line("Sam Doe"), resumeimport.Line("sam@example.com"),
                                     resumeimport.Line("Experience"), resumeimport.Line("Acme"),
                                     resumeimport.Line("Staff Engineer, 2019 - 2024"),
                                     resumeimport.Line("Shipped things.", bullet=True)]).text
        self.assertIn("#### Staff Engineer | | 2019 – 2024", text)
        source = self.write("m.md", text)
        build_resume.build_txt(source, self.dir / "m.txt")
        self.assertIn("Staff Engineer (2019 – 2024)\nAcme", (self.dir / "m.txt").read_text(encoding="utf-8"))

    def test_a_title_line_above_its_employer_line(self):
        found = resumeimport.convert([resumeimport.Line(t) for t in (
            "Sam Doe", "sam@example.com", "Experience",
            "Lead Engineer\tFeb 2020 – Present", "Umbrella Labs | Springfield, IL")]
            + [resumeimport.Line("Ran the lab.", bullet=True)])
        self.assertIn("### Umbrella Labs\n#### Lead Engineer | Springfield, IL | Feb 2020 – Present\n- Ran the lab.", found.text)

    def test_a_line_that_says_something_with_its_years_is_kept_as_written(self):
        """Its years were cut out and put at its end, which left "12 credits in, including Laser Therapy, 2025 – 2026" on the resume."""
        def entry(line, section="Volunteer"):
            text = resumeimport.convert([resumeimport.Line(t) for t in ("Sam Doe", "sam@example.com", section, line)]).text
            return text.rstrip().rpartition("\n- ")[2]
        for line in ("12 credits in 2025–2026, including Laser Therapy (March 2026)", "Give Kids A Smile Day, Dane County, 2019 – 2025: cleanings for about 30 children each year.",
                     "Coached a youth soccer team of twelve from 2019 to 2021.", "Food Bank of Erie, driver from 2019 to 2021", "Meals on Wheels (Dane County, 2019 – 2021)",
                     "Treasurer 2019 – 2021, secretary 2022 – 2023", "2019 – 2021: ran the book sale", "Ran the 2019 – 2021 book sale"):
            for section in ("Volunteer", "Education", "Certifications"):
                with self.subTest(line, section=section):
                    self.assertEqual(entry(line, section), line)
        # Years of their own go at the end, as they did: those that end the line, and those a bar or a gap sets apart.
        for line, want in (("Food Bank, Dayton, OH, Jan 2019 - Dec 2021", "Food Bank, Dayton, OH, Jan 2019 – Dec 2021"), ("Food Bank 2019-2021", "Food Bank, 2019 – 2021"),
                           ("Food Bank (2019 - present)", "Food Bank, 2019 – Present"), ("BS Nursing\tState University\t2015 - 2019", "BS Nursing, State University, 2015 – 2019"),
                           ("2015 - 2019 | BS Nursing, State University", "BS Nursing, State University, 2015 – 2019"), ("Food Bank | 2019 – 2021 | Driver", "Food Bank, Driver, 2019 – 2021"),
                           ("Food Bank - 2019 to 2021.", "Food Bank, 2019 – 2021")):
            with self.subTest(line):
                self.assertEqual(entry(line), want)

    def test_two_names_with_no_title_word_are_a_guess_it_names(self):
        found = resumeimport.convert([resumeimport.Line(t) for t in (
            "Sam Doe", "sam@example.com", "Work History", "Hooli", "Growth Hacker Extraordinaire  2019 - 2021")])
        self.assertIn("### Hooli\n#### Growth Hacker Extraordinaire | | 2019 – 2021", found.text)
        self.assertTrue(any("Guessed 'Hooli' is the employer" in note for note in found.notes))

    def test_nothing_it_cant_place_is_dropped(self):
        found = resumeimport.convert([resumeimport.Line(t) for t in (
            "Sam Doe", "sam@example.com", "Experience", "Various freelance work for small clients")]
            + [resumeimport.Line("Built websites.", bullet=True)])
        self.assertIn("Various freelance work for small clients", found.text)
        self.assertIn("- Built websites.", found.text)
        self.assertIn("no '### Employer | dates' heading", found.problems)

    def test_a_dash_in_a_certification_or_a_degree_stays_as_written(self):
        # #306: "Architect – Associate" became "Architect, Associate", with nothing under Check to say so.
        found = resumeimport.convert([resumeimport.Line(t) for t in (
            "Sam Doe", "sam@example.com", "Education", "B.S. Physics – Honors, Lakeview College | Madison, WI | 2011 – 2015",
            "M.S. Statistics – Lakeview College – 2015 – 2017", "Certifications",
            "AWS Certified Solutions Architect – Associate", "Project Management Professional (PMP) — 2019", "PMP\t2020")])
        self.assertIn("## Education\n- B.S. Physics – Honors, Lakeview College, Madison, WI, 2011 – 2015\n"
                      "- M.S. Statistics – Lakeview College, 2015 – 2017\n", found.text)
        self.assertIn("## Certifications\n- AWS Certified Solutions Architect – Associate\n"
                      "- Project Management Professional (PMP) — 2019\n- PMP, 2020\n", found.text)

    def test_reading_a_pdf_without_its_reader_names_one_for_each_system(self):
        with mock.patch.object(resumeimport.shutil, "which", return_value=None), self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.draft(self.write("r.pdf", "x"))
        for way in ("Git for Windows", "brew install poppler", "apt install poppler-utils"):
            self.assertIn(way, str(caught.exception))
            self.assertIn(way, next(c["fix"] for c in self.programs() if c["id"] == "pdftotext"))

    def programs(self):
        with mock.patch.object(doctor.shutil, "which", return_value=None):
            return doctor.program_checks()

    def experience(self, *lines: str) -> str:
        found = resumeimport.convert([resumeimport.Line(t) for t in ("Sam Doe", "sam@example.com", "Experience", *lines)]
                                     + [resumeimport.Line("Wrote the bootloader.", bullet=True)])
        return found.text.split("## Experience\n")[1]

    def test_a_role_on_one_line_with_only_commas_between_its_parts(self):
        # Employer first or title first, with the state after a comma or not, or Remote. A one-word title once made
        # "Employer, Title" look like "Town, State", and the line was lost; "Milwaukee WI" was taken for the employer.
        read = "### Lakeshore Instruments\n#### {title} | {place} | Aug 2012 – Jun 2017\n- Wrote the bootloader.\n"
        for line, title, place in (
                ("Lakeshore Instruments, Analyst, Milwaukee, WI, Aug 2012 - Jun 2017", "Analyst", "Milwaukee, WI"),
                ("Lakeshore Instruments, Technician, Aug 2012 - Jun 2017", "Technician", ""),
                ("Lakeshore Instruments, Embedded Software Engineer, Milwaukee, WI, Aug 2012 - Jun 2017",
                 "Embedded Software Engineer", "Milwaukee, WI"),
                ("Lakeshore Instruments, Embedded Software Engineer, Milwaukee WI, Aug 2012 - Jun 2017",
                 "Embedded Software Engineer", "Milwaukee, WI"),
                ("Embedded Software Engineer, Lakeshore Instruments, Milwaukee WI, Aug 2012 - Jun 2017",
                 "Embedded Software Engineer", "Milwaukee, WI"),
                ("Lakeshore Instruments, Embedded Software Engineer, Remote, Aug 2012 - Jun 2017", "Embedded Software Engineer", "Remote"),
                ("Lakeshore Instruments, Analyst, Madison, Wisconsin, Aug 2012 - Jun 2017", "Analyst", "Madison, Wisconsin")):
            with self.subTest(line):
                self.assertEqual(self.experience(line), read.format(title=title, place=place).replace("|  |", "| |"))
        self.assertTrue(self.experience("Acme, Inc., Staff Engineer, 2019 - 2021").startswith("### Acme, Inc.\n#### Staff Engineer |"))
        # Two capitals that aren't a state stay with the title.
        self.assertTrue(self.experience("Senior Engineer II, Acme, 2019 - 2021").startswith("### Acme\n#### Senior Engineer II |"))

    def test_a_title_with_brackets_keeps_its_closing_bracket(self):
        # "Software Engineer (Test Systems" was left with its bracket open, which every draft then had to copy (round 3's
        # QA, bug 12).
        found = self.experience("Harbor Point Instruments, Verona, WI", "Software Engineer (Test Systems), Jan 2016 - May 2019")
        self.assertIn("#### Software Engineer (Test Systems) | Verona, WI | Jan 2016 – May 2019", found)
        found = self.experience("Harbor Point Instruments", "Software Engineer [Test Systems] | Jan 2016 - May 2019")
        self.assertIn("#### Software Engineer [Test Systems] |", found)

    def test_a_title_and_its_lab_under_the_employers_line_is_kept_whole(self):
        # "Title, Lab, dates" under the employer's own line: the lab is the title's, as in the form #567 reads, not
        # something to leave out (round 3's QA, bug 12).
        found = self.experience("Northfield University, Madison, WI",
                                "Postdoctoral Researcher, Robot Perception Lab, Sep 2022 - Aug 2026")
        self.assertIn("### Northfield University\n#### Postdoctoral Researcher, Robot Perception Lab | Madison, WI | "
                      "Sep 2022 – Aug 2026", found)
        found = self.experience("Lakemont Automation, Middleton, WI", "Senior Engineer, Motion Control, Jun 2019 - Aug 2022")
        self.assertIn("#### Senior Engineer, Motion Control | Middleton, WI | Jun 2019 – Aug 2022", found)

    def test_every_line_is_in_the_draft_or_named_in_a_note(self):
        for line in ("Lakeshore Instruments, Analyst, Milwaukee, WI, Aug 2012 - Jun 2017", "Madison, WI, 2015 - 2017",
                     "Director, Product Management, Acme, 2019 - 2021", "Vice President, Engineering, Acme, 2019 - 2021",
                     "Acme, Engineer, London, UK, 2019 - 2021", "Owner, Rivera Consulting, LLC, 2018 - Present",
                     "Growth Hacker Extraordinaire, Hooli, 2019 - 2021", "Ivory Tower | Springfield, IL | 2019 - 2021"):
            with self.subTest(line):
                found = resumeimport.convert([resumeimport.Line(t) for t in ("Sam Doe", "sam@example.com", "Experience", line)])
                said = found.text + "\n".join(found.notes)
                missing = [word for word in re.findall(r"[A-Za-z]{3,}", resumeimport.DATES.sub("", line)) if word not in said]
                self.assertEqual(missing, [], f"{found.text}\n{found.notes}")

    def test_a_dated_line_it_cant_read_before_any_role_is_kept(self):
        found = resumeimport.convert([resumeimport.Line(t) for t in (
            "Sam Doe", "sam@example.com", "Experience", "Madison, WI, 2015 - 2017")])
        self.assertIn("Madison, WI, 2015 - 2017", found.text)
        self.assertTrue(any("kept as written: 'Madison, WI, 2015 - 2017'" in note for note in found.notes))

    def test_a_resume_with_no_contact_details_says_so(self):
        found = resumeimport.convert([resumeimport.Line(t) for t in ("Sam Doe", "Education", "B.A., 2010")])
        self.assertIn("no '@ ' contact line", found.problems)
        self.assertTrue(any("no '@ ' contact line" in note for note in found.notes))


class PlainText(Tmp):
    """Jobs read from the text of a PDF or a .txt, where only the words and the spaces show which line is which."""

    TOP = "Sam Okoro\nToledo, OH | sam@example.com | 419-555-0100\n\n"

    def draft(self, experience: str, heading: str = "Experience", top: str = TOP) -> resumeimport.Draft:
        return resumeimport.draft(self.write("r.txt", f"{top}{heading}\n{experience}\nEducation\nDiploma, 2009\n"))

    def jobs(self, experience: str) -> str:
        text = self.draft(experience).text
        return text.split("## Experience\n")[1].split("\n## ")[0].strip()

    def test_a_town_with_no_state_is_never_the_employer_unsaid(self):
        for org in ("Bellhaven Clinics", "Contoso Foods", "Fabrikam Dental Group", "Kestrel Hospital"):
            for title in ("HR Assistant", "Warehouse Lead", "Phlebotomist"):
                for row in (f"{title}, {org}, Springfield (June 2017 - October 2020)", f"{title}, {org}, Springfield     June 2017 - October 2020"):
                    with self.subTest(row):
                        found = self.draft(f"{row}\n- Kept the files\n")
                        jobs = found.text.split("## Experience\n")[1].strip()
                        self.assertTrue(jobs.startswith(f"### {org}\n#### {title}") or any(org in note for note in found.notes),
                                        (jobs, found.notes))
                        self.assertFalse(jobs.startswith("### Springfield"), jobs)
        found = self.draft("Fabrikam Mills, Toledo, OH\nCook     2012 - 2014\n- Cooked\n\nHANLEY HARDWARE, Pell Grove\nStock Clerk\nJune 2017 - October 2020\n- Kept the files\n")
        self.assertIn("### HANLEY HARDWARE\n#### Stock Clerk", found.text)
        self.assertTrue(any("Guessed 'HANLEY HARDWARE' is the employer" in note for note in found.notes), found.notes)

    def test_an_employer_after_a_bullet_with_no_full_stop_is_its_own(self):
        # It was folded into the bullet, and its job was read as one more at the employer before.
        for employer, place in (("Kestrel Diner, Toledo, OH", "Toledo, OH"), ("Kestrel Diner — Akron, OH", "Akron, OH"), ("Kestrel Diner", "Toledo, OH")):
            for title in ("Kitchen Manager\nJune 2016 – May 2018", "Kitchen Manager          June 2016 – May 2018"):
                with self.subTest(employer=employer, title=title):
                    found = self.jobs("Kestrel Mall, Toledo, OH\nShift Supervisor     June 2018 – May 2021\n- Walked the night shift\n"
                                      f"- Trained 3 new guards\n{employer}\n{title}\n- Ran a crew of 4 cooks\n")
                    place_said = f" {place}" if place in employer else ""
                    self.assertEqual(found, "### Kestrel Mall\n#### Shift Supervisor | Toledo, OH | Jun 2018 – May 2021\n"
                                            "- Walked the night shift\n- Trained 3 new guards\n"
                                            f"### Kestrel Diner\n#### Kitchen Manager |{place_said} | Jun 2016 – May 2018\n- Ran a crew of 4 cooks")

    HOSPITAL = "Harborlight Hospital, Reno, NV   March 2019 - Present"

    def test_a_title_under_its_employers_dates_keeps_what_follows_its_dash(self):
        """The rest was dropped with nothing said, from resume.md and the Timeline."""
        for title in ("Staff Nurse - Intensive Care", "Registered Nurse - Pediatrics", "Charge Nurse – Telemetry (32 beds)", "Warehouse Lead – Night Shift",
                      "Teacher – 5th Grade Math", "Intensive Care - Staff Nurse", "Staff Nurse (Intensive Care) - Nights", "Staff Nurse, Intensive Care"):
            for bullet in ("- Care for 2 patients a shift", "Cared for 2 patients a shift on a busy unit."):
                with self.subTest(title=title, bullet=bullet):
                    self.assertEqual(self.jobs(f"{self.HOSPITAL}\n{title}\n{bullet}"),
                                     f"### Harborlight Hospital | Mar 2019 – Present\n#### {title} | Reno, NV\n{bullet}")

    def test_only_what_is_the_titles_stays_with_it(self):
        for line, title in (("Staff Nurse | Intensive Care", "Staff Nurse, Intensive Care"), ("Staff Nurse - Reno, NV", "Staff Nurse"),
                            ("Staff Nurse - Harborlight Hospital", "Staff Nurse"), ("Staff Nurse - Night Shift - Reno, NV", "Staff Nurse - Night Shift")):
            with self.subTest(line):
                self.assertEqual(self.jobs(f"{self.HOSPITAL}\n{line}\n- Care for 2 patients a shift"),
                                 f"### Harborlight Hospital | Mar 2019 – Present\n#### {title} | Reno, NV\n- Care for 2 patients a shift")
        # With no employer said elsewhere, what follows the dash is one.
        self.assertEqual(self.jobs("Staff Nurse - Harborlight Hospital   March 2019 - Present\n- Care for 2 patients a shift"),
                         "### Harborlight Hospital\n#### Staff Nurse | | Mar 2019 – Present\n- Care for 2 patients a shift")

    def test_whatever_a_jobs_line_holds_is_in_the_jobs_or_in_a_note(self):
        for lines, lost in ((("Contoso | Fabrikam | Quillmesh | 2019 - 2020",), "Quillmesh"), (("Contoso | Software Engineer | Payments | Remote | 2019 - 2020",), "Payments"),
                            (("Contoso, Reno, NV | Sparks, NV | 2019 - 2020", "Software Engineer"), "Sparks"), ((self.HOSPITAL, "Staff Nurse - Intensive Care"), None)):
            with self.subTest(lines):
                found = self.draft("\n".join([*lines, "- Care for 2 patients a shift"]))
                if lost:
                    self.assertTrue(any(lost in note for note in found.notes), found.notes)
                    self.assertNotIn(lost, found.text)
                else:
                    self.assertFalse(any("Left" in note for note in found.notes), found.notes)

    def test_a_department_before_at_is_the_titles(self):
        for team, employer in (("Telemetry", "Maumee Valley Medical Center"), ("ICU", "Maumee Valley Medical Center"), ("Produce", "Dunmore Foods"),
                               ("2nd Shift", "Redbird Logistics"), ("5th Grade", "Lincoln Elementary")):
            for line in (f"Charge Nurse, {team} at {employer}, March 2020 to Present", f"Charge Nurse, {team} @ {employer}   March 2020 - Present"):
                with self.subTest(line):
                    self.assertEqual(self.jobs(f"{line}\n- Lead a crew of 8"),
                                     f"### {employer}\n#### Charge Nurse, {team} | | Mar 2020 – Present\n- Lead a crew of 8")

    def test_an_employer_with_at_in_its_name_keeps_it(self):
        for employer in ("The Inn at Mill Bay", "Garden Center at Dunmore Foods", "University of Ohio at Lima"):
            with self.subTest(employer):
                self.assertEqual(self.jobs(f"Desk Agent, {employer}, March 2020 to Present\n- Lead a crew of 8"),
                                 f"### {employer}\n#### Desk Agent | | Mar 2020 – Present\n- Lead a crew of 8")
        found = self.draft("Program Manager, Women at Work, March 2020 to Present\n- Lead a crew of 8")
        self.assertTrue(any("If the employer's name starts with 'Women', change both." in note for note in found.notes), found.notes)

    def test_dates_over_a_job_are_kept_as_written_and_named(self):
        """Dates alone on a line can be over the job below or under the one above, so none is a job's by a guess."""
        for named in ("Warehouse Lead\nRedbird Logistics, Joliet, IL", "Redbird Logistics, Joliet, IL\nWarehouse Lead", "Warehouse Lead, Redbird Logistics, Joliet, IL",
                      "Warehouse Lead | Redbird Logistics | Joliet, IL", "Department Lead, Produce\nGreenway Market, Macon, GA",
                      "Teacher – 5th Grade Math, Pinecrest Elementary School"):
            with self.subTest(named):
                rows = f"April 2019 - Present\n{named}\n- Lead a crew of 18\n2013 - 2016\nOrder Picker\nKessler Foods, Romeoville, IL\n- Picked 150 cases an hour"
                found = self.draft(rows)
                self.assertIn(f"## Experience\n{rows}\n", found.text)
                for dates in ("April 2019 - Present", "2013 - 2016"):
                    self.assertIn(f"Found dates but no title or employer, so the line was kept as written: {dates!r}", found.notes)

    def test_dates_that_may_be_the_next_jobs_are_named(self):
        rows = "Jan 2022 - Present\nWarehouse Lead, Redbird Logistics\nFeb 2019 - Jan 2022\nOrder Picker, Kessler Foods\nJun 2016 - Feb 2019\nBarista, Tern Cafe"
        said = ("Read 'Feb 2019 - Jan 2022' as the dates of 'Warehouse Lead', the job over it. If your dates are over each job, they're the next one's.",
                "Read 'Jun 2016 - Feb 2019' as the dates of 'Order Picker', the job over it. If your dates are over each job, they're the next one's.")
        self.assertEqual([note for note in self.draft(rows).notes if "the next one's" in note], list(said))
        # Under each job, they're plainly its own.
        self.assertEqual(self.draft("\n".join(rows.splitlines()[1:5])).notes, [])

    def test_dates_under_a_job_or_over_none_are_read_as_before(self):
        under = ("Warehouse Lead\nRedbird Logistics, Joliet, IL\nApril 2019 - Present\n- Lead a crew of 18\n"
                 "Order Picker\nKessler Foods, Romeoville, IL\n2013 - 2016\n- Picked 150 cases an hour")
        self.assertEqual(self.jobs(under), "### Redbird Logistics\n#### Warehouse Lead | Joliet, IL | Apr 2019 – Present\n- Lead a crew of 18\n"
                                           "### Kessler Foods\n#### Order Picker | Romeoville, IL | 2013 – 2016\n- Picked 150 cases an hour")
        for lines in ("April 2019 - Present\n- Lead a crew of 18", "April 2019 - Present\nKept the dock running\n- Lead a crew of 18"):
            with self.subTest(lines):
                self.assertEqual(self.jobs(lines), lines)

    def test_a_contact_line_loses_the_word_that_names_each_detail(self):
        for said in ("Phone: 775-555-0142 | Email: sam@example.com | Reno, NV", "Cell: 775-555-0142 · E: sam@example.com · Location: Reno, NV",
                     "Tel. 775-555-0142 | sam@example.com | Reno, NV", "P: 775-555-0142 | E: sam@example.com | Address: Reno, NV",
                     "Phone | 775-555-0142 | Email Address | sam@example.com | Reno, NV", "Phone:\t775-555-0142\nEmail:\tsam@example.com\nReno, NV"):
            with self.subTest(said):
                self.assertIn("# Sam Okoro\n@ Reno, NV · 775-555-0142 · sam@example.com\n\n", self.draft("Contoso, 2019 - 2020", top=f"Sam Okoro\n{said}\n\n").text)
        # A word before what isn't a way to reach you stays.
        found = self.draft("Contoso, 2019 - 2020", top="Sam Okoro\nReno, NV | sam@example.com | GitHub: sokoro\n\n")
        self.assertIn("@ Reno, NV · sam@example.com · GitHub: sokoro\n", found.text)

    def test_a_heading_is_never_your_name(self):
        for first in ("CONTACT", "Contact", "SKILLS", "Profile"):
            with self.subTest(first):
                found = self.draft("Contoso, 2019 - 2020", top=f"{first}\nsam@example.com | 419-555-0100\n")
                self.assertNotRegex(found.text, r"(?m)^# ")
                self.assertTrue(any("'# Your Name'" in note for note in found.notes), found.notes)
        named = resumeimport.draft(self.write("r.txt", "CONTACT\nsam@example.com\nExperience\nContoso, 2019 - 2020\n"), "Sam Okoro")
        self.assertTrue(named.text.startswith("# Sam Okoro\n@ sam@example.com\n"), named.text)
        # A name in capitals still is one, over a heading of its own.
        self.assertTrue(self.draft("Contoso, 2019 - 2020", top="SAM OKORO\nCONTACT\nsam@example.com\n").text.startswith("# Sam Okoro\n"))

    def test_many_jobs_are_read_in_linear_time(self):
        def read(jobs):
            resumeimport.convert([resumeimport.Line(row.removeprefix("- "), row.startswith("- ")) for n in range(jobs) for row in (
                "Sam Okoro" if not n else "- Kept the logs", "Experience" if not n else "- Kept the books", "April 2010 - May 2011", f"Warehouse Lead - Dock {n}",
                f"Fabrikam {n}, Reno, NV", "- Lead a crew", f"Contoso {n}, Reno, NV   2008 - 2010", f"Clerk - Desk {n} - Nights")])
        support.assert_linear(self, read, 200)

    def test_the_rest_of_a_wrapped_bullet_stays_with_it_over_a_job(self):
        long = "- Ran the help desk for four sites and trained the night crew on the new"
        for bullet, rest in ((long, "Kestrel Radio System"), ("- Moved 14 offices to", "Harbor Point, Toledo, OH"),
                             (long, "radio system, with a day of practice for each of them")):
            with self.subTest(rest):
                found = self.jobs(f"Contoso, Toledo, OH\nSupport Manager     Jan 2020 – Present\n{bullet}\n{rest}\n"
                                  "Support Lead     2016 – 2019\n- Took calls\n")
                self.assertIn(f"{bullet} {rest}\n#### Support Lead | Toledo, OH | 2016 – 2019\n", found)

    def test_a_line_that_could_be_either_is_named(self):
        full = "- Kept the walk-in to code and passed 6 county inspections in a row with no notes"
        found = self.draft(f"Harbor Diner, Toledo, OH\nShift Lead     2019 – 2021\n{full}\nBig Oak Grocers\nDeli Manager     2016 – 2019\n- Sliced\n")
        self.assertTrue(any("Read 'Big Oak Grocers' as the end of the line above it" in note for note in found.notes), found.notes)

    def test_a_later_title_and_its_team_stay_whole_under_the_employers_own_line(self):
        # The team was made an employer, "### Med-Surg", which every true draft would then have been blocked for not having.
        for place, sep in (("Duluth, MN", ", "), ("Duluth, MN", " | ")):
            found = self.draft(f"Lakeview Hospital, {place}\nCharge Nurse{sep}4 West Telemetry     March 2019 – Present\n- Led a shift\n"
                               f"Staff Nurse{sep}Med-Surg     June 2015 – March 2019\n- Started IVs\n"
                               f"Staff Nurse{sep}Intake     2012 – 2015\n- Took notes\n")
            self.assertEqual([row for row in found.text.splitlines() if row.startswith("###")],
                             ["### Lakeview Hospital", f"#### Charge Nurse, 4 West Telemetry | {place} | Mar 2019 – Present",
                              f"#### Staff Nurse, Med-Surg | {place} | Jun 2015 – Mar 2019", f"#### Staff Nurse, Intake | {place} | 2012 – 2015"])
            # Each is a guess, so each is named to check.
            self.assertEqual([note.split("'")[1] for note in found.notes], ["Staff Nurse, Med-Surg", "Staff Nurse, Intake"])

    def test_a_later_title_and_team_unlike_the_first_is_named(self):
        found = self.draft("Contoso, Tacoma, WA\nSenior Software Engineer     Jan 2022 – Present\n- Ran services\n"
                           "Software Engineer, Payments     Jul 2017 – Dec 2021\n- Built refunds\n")
        self.assertIn("#### Software Engineer, Payments | Tacoma, WA | Jul 2017 – Dec 2021", found.text)
        self.assertTrue(any("'Software Engineer, Payments' as one title at 'Contoso'" in note for note in found.notes), found.notes)

    def test_a_place_in_more_words_after_a_later_title_is_its_place(self):
        found = self.draft("Contoso, Duluth, MN\nPlatform Lead     Jan 2022 – Present\n- Ran services\n"
                           "Software Engineer | Mill Bay, WI, near Duluth, MN | 2017 – 2021\n- Built refunds\n")
        self.assertIn("### Contoso\n#### Platform Lead | Duluth, MN | Jan 2022 – Present\n- Ran services\n"
                      "#### Software Engineer | Mill Bay, WI, near Duluth, MN | 2017 – 2021\n", found.text)
        self.assertEqual(found.notes, [])
        # The second town was made an employer, "### then Duluth, MN".
        for line in ("Software Engineer, Akron, OH, then Duluth, MN     2017 – 2021", "Software Engineer     Akron, OH, then Duluth, MN     2017 – 2021"):
            found = self.draft(f"Contoso, Duluth, MN\nPlatform Lead     Jan 2022 – Present\n- Ran services\n{line}\n- Built refunds\n")
            self.assertIn("- Ran services\n#### Software Engineer | Akron, OH, then Duluth, MN | 2017 – 2021\n- Built refunds", found.text)
            self.assertEqual(found.notes, [])

    def test_an_employer_after_a_later_title_is_still_an_employer(self):
        for line, name in (("Software Engineer at Quillmesh", "Quillmesh"), ("Software Engineer, Quillmesh Inc.", "Quillmesh Inc."),
                           ("Software Engineer, Quillmesh, Akron, OH", "Quillmesh")):
            with self.subTest(line):
                found = self.jobs(f"Contoso, Tacoma, WA\nPlatform Lead     Jan 2022 – Present\n- Ran services\n{line}     2017 – 2021\n- Built refunds\n")
                self.assertIn(f"### {name}\n#### Software Engineer |", found)
        # Each job with its employer on its own dated line: there's no employer's line for the next one to be under.
        found = self.jobs("Software Engineer, Contoso     2020 – 2021\n- Ran it\nSoftware Engineer, Quillmesh     2017 – 2020\n- Built it\n")
        self.assertEqual(found.count("### Contoso\n") + found.count("### Quillmesh\n"), 2)

    def test_a_job_at_another_employer_isnt_a_title_at_the_one_above(self):
        # Every draft is held to this, so a true one was blocked and a false one passed.
        top = "Harbor Bank, Toledo, OH\nBranch Manager     Jan 2018 – Present\n- Ran the branch.\n"
        for line, title, name, place in (
                ("Sales Associate, Big Oak Grocers, Toledo, OH     2012 – 2014", "Sales Associate", "Big Oak Grocers", "Toledo, OH"),
                ("Software Engineer | Quillmesh | Toledo, OH | 2012 – 2014", "Software Engineer", "Quillmesh", "Toledo, OH"),
                ("Software Engineer | Quillmesh | 2012 – 2014", "Software Engineer", "Quillmesh", ""),
                ("Business Analyst, Pemberton Labs     2012 – 2014", "Business Analyst", "Pemberton Labs", ""),
                ("Data Analyst, First Data     2012 – 2014", "Data Analyst", "First Data", ""),
                ("Sales Associate, Big Oak Grocers, Toledo OH     2012 – 2014", "Sales Associate", "Big Oak Grocers", "Toledo, OH")):
            with self.subTest(line):
                found = self.draft(f"{top}{line}\n- Did it.\n")
                self.assertIn(f"### {name}\n#### {title} |{' ' + place if place else ''} | 2012 – 2014\n- Did it.", found.text)
                self.assertTrue(any(f"Read {name!r} as the employer of {title!r}" in note and "'Harbor Bank'" in note for note in found.notes),
                                found.notes)

    def test_several_jobs_on_a_line_each_after_an_employers_own_line_are_each_their_own(self):
        found = self.jobs("Lakeview Hospital, Duluth, MN\nCharge Nurse     2019 – Present\n- Led a shift.\n"
                          "Registered Nurse, Pine Hollow Care Center, Duluth, MN     2015 – 2019\n- Cared for 14.\n"
                          "Registered Nurse, Harbor Clinic, Duluth, MN     2012 – 2015\n- Gave vaccines.\n")
        self.assertEqual([row for row in found.splitlines() if row.startswith("### ")],
                         ["### Lakeview Hospital", "### Pine Hollow Care Center", "### Harbor Clinic"])

    def test_a_job_over_the_next_employers_line_keeps_its_own_employer(self):
        found = self.jobs("Sales Associate, Big Oak Grocers     2016 – 2019\nHarbor Bank, Toledo, OH\nTeller     2012 – 2016\n")
        self.assertIn("### Big Oak Grocers\n#### Sales Associate | | 2016 – 2019", found)
        self.assertIn("### Harbor Bank", found)

    def test_an_employer_whose_name_ends_in_an_everyday_title_is_kept(self):
        # It was left out, as a second title, and the job had no employer.
        for name, title in (("Ohio National Guard", "Motor Transport Operator"), ("Army National Guard", "Truck Driver"),
                            ("Coach", "Store Manager"), ("Thomas Cook", "Travel Agent"), ("Anderson Baker", "Sales Associate")):
            for job, place in ((f"{name}, Toledo, OH\n{title}     2010 – 2016", " Toledo, OH "), (f"{name}\n{title}     2010 – 2016", " "),
                               (f"{title}, {name}, Toledo, OH     2010 – 2016", " Toledo, OH "), (f"{title}, {name}     2010 – 2016", " "),
                               (f"{title} at {name}     2010 – 2016", " "), (f"{title}     2010 – 2016\n{name}, Toledo, OH", " Toledo, OH "),
                               (f"{name} | {title} | Toledo, OH | 2010 – 2016", " Toledo, OH ")):
                with self.subTest(job):
                    found = self.draft(f"{job}\n- Did it.\n")
                    self.assertIn(f"### {name}\n#### {title} |{place}| 2010 – 2016\n- Did it.", found.text)
                    if not name.endswith("Guard") and " at " not in job and not job.startswith(f"{title}  "):
                        self.assertTrue(any(f"Guessed {name!r} is the employer" in note for note in found.notes), found.notes)

    def test_whichever_of_two_names_is_the_employer_the_guess_is_said(self):
        """Neither is a title Pyrite knows. "Phlebotomist, dates" over its employer was read the wrong way round, and nothing said so."""
        one, two = "Phlebotomist", "Sonographer"
        jobs = {
            "dates by the title": "{title}\t{dates}\n{org}, {town}", "a bar": "{title} | {dates}\n{org} | {town}", "a town of its own": "{title}\t{dates}\n{org}\n{town}",
            "dates under the title": "{title}\n{dates}\n{org}, {town}", "the title over it": "{title}\n{org}, {town}\n{dates}", "one line": "{title} | {org} | {town} | {dates}",
            "dates by the employer": "{org}\t{dates}\n{title}", "its town too": "{org}, {town}\t{dates}\n{title}", "the employer over it": "{org}, {town}\n{title}\t{dates}",
            "each on a line": "{org}\n{title}\n{dates}", "the town by the title": "{org}\t{dates}\n{title}, {town}"}
        for name, layout in jobs.items():
            for first, second in (("Maple Ridge Family Dental", "Harbor County Hospital"), ("Quill Partners", "City of Quillmesh"), ("Contoso, Inc.", "The Fabrikam")):
                with self.subTest(name, first=first):
                    text = "\n\n".join(layout.format(title=title, org=org, town="Dayton, OH", dates=dates) + "\n- Did it." for title, org, dates in (
                        (one, first, "March 2021 – October 2026"), (two, second, "June 2018 – February 2021")))
                    found = self.draft(text + "\n")
                    rows = [row.split(" | ")[0].removesuffix(" |") for row in found.text.splitlines() if row.startswith(("### ", "#### "))]
                    self.assertEqual(rows, [f"### {first}", f"#### {one}", f"### {second}", f"#### {two}"], found.text)
                    for org, title in ((first, one), (second, two)):
                        self.assertEqual(len([note for note in found.notes if note.startswith("Guessed ") and org in note and repr(title) in note]), 1, found.notes)

    def test_with_nothing_to_tell_two_names_by_the_guess_goes_by_the_place_and_the_jobs_before(self):
        for text, employer in (("Phlebotomist     2018 – 2021\nQuillmesh, Dayton, OH", "Quillmesh"), ("Phlebotomist, Dayton, OH\nQuillmesh     2018 – 2021", "Phlebotomist"),
                               ("Quillmesh     2018 – 2021\nPhlebotomist", "Quillmesh"),
                               ("Cashier     2021 – 2024\nContoso\n- Did it.\nPhlebotomist     2018 – 2021\nQuillmesh", "Quillmesh"),
                               ("Contoso     2021 – 2024\nCashier\n- Did it.\nQuillmesh     2018 – 2021\nPhlebotomist", "Quillmesh"),
                               ("Cashier     2021 – 2024\nContoso\n- Did it.\nPhlebotomist     2018 – 2021\nThomas Cook", "Thomas Cook"),
                               ("Phlebotomist     2018 – 2021\nThomas Cook", "Phlebotomist")):
            with self.subTest(text):
                found = self.draft(text + "\n- Did it.\n")
                self.assertIn(f"### {employer}", found.text)
                self.assertTrue(any(note.startswith(f"Guessed {employer!r} is the employer") for note in found.notes), found.notes)

    def test_a_job_whose_title_is_known_says_nothing(self):
        for text in ("Registered Nurse     2018 – 2021\nQuillmesh, Dayton, OH", "Quillmesh     2018 – 2021\nRegistered Nurse, Dayton, OH", "Quillmesh, Dayton, OH\nAccounting Clerk     2018 – 2021",
                     "Quillmesh     2018 – 2021\nBilingual Receptionist", "Quillmesh Dental     2018 – 2021\nPersonal Driver", "Registered Nurse at Quillmesh, Inc.     2018 – 2021"):
            with self.subTest(text):
                found = self.draft(f"Contoso, Reno, NV\nCashier     2021 – 2024\n- Did it.\n{text}\n- Did it.\n")
                self.assertRegex(found.text, r"### Quillmesh.*\n#### (?:Registered Nurse|Accounting Clerk|Bilingual Receptionist|Personal Driver) \|")
                self.assertEqual([note for note in found.notes if "Guessed" in note], [])

    def test_an_everyday_title_is_still_a_title_beside_another(self):
        found = self.jobs("Harbor Diner, Toledo, OH\nCrew Lead, Forklift Driver     2016 – 2019\n- Did it.\nLine Cook     2014 – 2016\n- Cooked.\n")
        self.assertIn("### Harbor Diner\n#### Crew Lead, Forklift Driver | Toledo, OH | 2016 – 2019", found)
        self.assertIn("#### Line Cook | Toledo, OH | 2014 – 2016", found)
        self.assertIn("### U.S. Coast Guard\n#### Boatswain's Mate | | 2008 – 2014", self.jobs("Boatswain's Mate, U.S. Coast Guard     2008 – 2014\n- Did it.\n"))

    def test_an_employer_with_its_dates_over_a_title_is_kept(self):
        found = self.jobs("Coach     2016 – 2019\nStore Manager, Toledo, OH\n- Ran it.\n")
        self.assertIn("### Coach | 2016 – 2019\n#### Store Manager | Toledo, OH", found)

    def test_a_title_and_its_team_over_the_employers_line(self):
        found = self.draft("Software Engineer, Payments     Jan 2020 – Present\nContoso | Tacoma, WA\n- Moved the ledger\n")
        self.assertIn("### Contoso\n#### Software Engineer, Payments | Tacoma, WA | Jan 2020 – Present\n- Moved the ledger", found.text)
        self.assertTrue(any("as one title at 'Contoso'" in note for note in found.notes), found.notes)

    def test_a_word_that_starts_like_a_month_isnt_one(self):
        for title in ("Director of Marketing", "Janitor", "Head of Decor", "Sales Manager, Augusta", "Owner, Food Mart", "Junior Painter"):
            with self.subTest(title):
                self.assertIn(f"{title} | Toledo, OH | 2018 – 2021" if "," not in title else "| 2018 – 2021",
                              self.jobs(f"Harbor Motel, Toledo, OH\n{title}     2018 – 2021\n- Did it.\n"))
        self.assertIn("### Mayfield Decorators | 2012 – 2016\n#### Painter |", self.jobs("Mayfield Decorators     2012 – 2016\nPainter\n- Painted.\n"))

    def test_dates_in_each_form_read_as_the_months_they_name(self):
        for typed, read in (("09/01/2012 – Present", "Sep 2012 – Present"), ("02/15/2012 - 08/31/2016", "Feb 2012 – Aug 2016"),
                            ("25/09/2012 – 31/12/2014", "Sep 2012 – Dec 2014"), ("01.09.2012 – 31.12.2014", "Sep 2012 – Dec 2014"),
                            ("9/2012 to 10/2014", "Sep 2012 – Oct 2014"), ("Sept. 2012 – JUNE 2014", "Sep 2012 – Jun 2014"),
                            ("Febuary 2012 – Septemeber 2014", "Feb 2012 – Sep 2014"), ("March 2012-May 2014", "Mar 2012 – May 2014")):
            with self.subTest(typed):
                found = self.draft(f"Brightwater Motion, Toledo, OH\nStore Manager     {typed}\n- Ran the till.\n")
                self.assertIn(f"### Brightwater Motion\n#### Store Manager | Toledo, OH | {read}\n", found.text)
                # Only one that could be either order is named, and only where no other date settles it.
                self.assertEqual(any("with the month first" in note for note in found.notes), typed.startswith("09/01/2012"), found.notes)

    def test_a_pdf_that_runs_the_title_into_its_month_is_read(self):
        # pdftotext gives a narrow tab stop as nothing at all.
        self.assertIn("#### Shift Supervisor | Toledo, OH | Jun 2018 – May 2021",
                      self.jobs("Kestrel Mall, Toledo, OH\nShift SupervisorJune 2018 – May 2021\n- Walked.\n"))

    def test_a_second_job_with_an_everyday_title_is_a_title(self):
        found = self.draft("Harbor Diner, Toledo, OH\nShift Lead     Jan 2022 – Dec 2023\n- Ran it.\nLine Cook     Mar 2019 – Dec 2021\n- Cooked.\n"
                           "Cook County Library, Akron, OH\nReceptionist     2016 – 2019\n- Answered.\n")
        self.assertEqual([row for row in found.text.splitlines() if row.startswith("###")],
                         ["### Harbor Diner", "#### Shift Lead | Toledo, OH | Jan 2022 – Dec 2023", "#### Line Cook | Toledo, OH | Mar 2019 – Dec 2021",
                          "### Cook County Library", "#### Receptionist | Akron, OH | 2016 – 2019"])

    def test_a_heading_that_ends_in_experience_over_jobs_is_experience(self):
        job = "Lakeview Hospital, Duluth, MN\nStaff Nurse     2015 – 2019\n- Started IVs\n"
        for heading in ("Clinical Experience", "TEACHING EXPERIENCE", "Hospital & Clinic Experience:"):
            with self.subTest(heading):
                found = self.draft(job, heading)
                self.assertIn("\n## Experience\n### Lakeview Hospital\n#### Staff Nurse | Duluth, MN | 2015 – 2019\n- Started IVs\n", found.text)
                self.assertEqual(found.problems, [])
                self.assertTrue(any("as your Experience section" in note for note in found.notes), found.notes)
        # Two of them are one section, and what isn't a job keeps its own.
        found = self.draft(job + "Other Experience\nHarbor Motel, Duluth, MN\nOffice Manager     2010 – 2012\n- Kept the books\n"
                           "Leadership Experience\nFaculty Senate, 2016 – 2018\n", "Clinical Experience")
        self.assertEqual([row for row in found.text.splitlines() if row.startswith(("## ", "### "))],
                         ["## Experience", "### Lakeview Hospital", "### Harbor Motel", "## Leadership Experience", "## Education"])

    def test_a_skill_or_a_team_that_ends_in_experience_is_no_heading(self):
        found = self.draft("Contoso, Toledo, OH\nOffice Manager\nPayments Experience\n2012 – 2014\n- Filed\nSkills\nCustomer Experience\nFigma\n")
        self.assertEqual([row for row in found.text.splitlines() if row.startswith("## ")], ["## Experience", "## Skills", "## Education"])
        self.assertIn("- Customer Experience\n- Figma\n", found.text)

    def test_volunteer_work_is_a_section_of_its_own(self):
        path = self.write("r.txt", f"{self.TOP}Education\nDiploma, 2009\nVolunteer Work\n- Free Clinic, 2021\n")
        self.assertIn("## Education\n- Diploma, 2009\n\n## Volunteer Work\n- Free Clinic, 2021\n", resumeimport.draft(path).text)

    def test_community_service_over_a_dated_title_is_an_employer(self):
        # It ended Experience, so the job under it was in no list of jobs, and nothing said so.
        top = f"{self.TOP}Experience\nHarbor Shelter, Toledo, OH\nOffice Manager     2019 – Present\n- Ran it.\n"
        for name in ("Community Service", "Volunteer Work"):
            found = resumeimport.draft(self.write("r.txt", f"{top}{name}\nProgram Assistant     2016 – 2018\n- Filed.\n"))
            self.assertIn(f"### {name}\n#### Program Assistant | | 2016 – 2018\n- Filed.", found.text)
            self.assertTrue(any(f"Read {name!r} as an employer" in note for note in found.notes), found.notes)
        for under in ("Food Bank of Toledo, 2015 – 2018\n", "- Program Assistant, 2015 – 2018\n"):
            self.assertIn("\n## Volunteer Work\n", resumeimport.draft(self.write("r.txt", f"{top}Volunteer Work\n{under}")).text)
        lines = resumeimport._wrapped(f"{top}Volunteer Work\nProgram Assistant     2016 – 2018\n- Filed.\n")
        for line in lines:
            line.heading = line.text == "Volunteer Work"  # As Word's own Heading style is read.
        self.assertIn("\n## Volunteer Work\n", resumeimport.convert(lines, "Jordan Ellis").text)

    def test_a_street_address_is_left_off_the_contact_line_and_named(self):
        rest = "419-555-0177\nsam@example.com\n\n"
        for address, street, town in (
                ("4410 Harbor Road, Toledo, OH 43604\n", "4410 Harbor Road", "Toledo, OH 43604"), ("4410 Harbor Rd.\nToledo, OH\n", "4410 Harbor Rd.", "Toledo, OH"),
                ("12B N. Main St, Apt 3, Toledo, OH | ", "12B N. Main St, Apt 3", "Toledo, OH"), ("PO Box 12, Toledo, OH\n", "PO Box 12", "Toledo, OH"),
                ("120 Broadway, Toledo, OH 43604\n", "120 Broadway", "Toledo, OH 43604")):
            with self.subTest(address):
                found = self.draft("Contoso\nOffice Manager     2012 – 2014\n- Filed\n", top=f"Sam Okoro\n{address}{rest}")
                self.assertTrue(found.text.startswith(f"# Sam Okoro\n@ {town} · 419-555-0177 · sam@example.com\n\n"), found.text[:150])
                self.assertTrue(any(repr(street) in note for note in found.notes), found.notes)
        for headline in ("10 Years in Retail", "Head of 3 Stores, Toledo"):
            found = self.draft("Contoso\nOffice Manager     2012 – 2014\n- Filed\n", top=f"Sam Okoro\n{headline}\n{rest}")
            self.assertIn(f"= {headline}\n", found.text)


class EveryJob(Tmp):
    """Each job of the Experience section ends up a job of its own, or its first line is named with what to check."""

    TOP, draft = PlainText.TOP, PlainText.draft
    FIRST = "Shift Supervisor     June 2018 – May 2021\nKestrel Mall, Toledo, OH\n- Walked the night shift.\n"
    FIRST_READ = "### Kestrel Mall\n#### Shift Supervisor | Toledo, OH | Jun 2018 – May 2021\n- Walked the night shift."

    def read_jobs(self, experience: str, **more) -> tuple[str, list[str]]:
        found = self.draft(experience, **more)
        return found.text.split("## Experience\n")[1].split("\n## Education")[0].strip(), found.notes

    def test_a_word_for_your_own_work_on_a_title_is_its_employer(self):
        for title, employer in (("Self-Employed Electrician", "Self-Employed"), ("Self Employed Electrician", "Self Employed"), ("Freelance Electrician", "Freelance"),
                                ("Electrician (self-employed)", "Self-employed"), ("Electrician, Freelance", "Freelance"), ("Independent Electrician", "Independent")):
            with self.subTest(title):
                found, notes = self.read_jobs(f"{self.FIRST}\n{title}     2016 – 2018\n- Rewired 30 houses.\n")
                self.assertIn(f"### {employer}\n#### ", found)
                self.assertTrue(found.startswith(self.FIRST_READ + "\n### "), found)
                self.assertEqual(found.count("### Kestrel Mall"), 1)
                self.assertIn("| 2016 – 2018\n- Rewired 30 houses.", found)
        found, _ = self.read_jobs(f"{self.FIRST}\nFreelance Electrician, Reno, NV     2016 – 2018\n- Rewired 30 houses.\n")
        self.assertIn("### Freelance\n#### Freelance Electrician | Reno, NV | 2016 – 2018", found)

    def test_a_word_for_your_own_work_leaves_a_named_employer_alone(self):
        for job, read in (("Freelance Editor, Contoso, Reno, NV     2016 – 2018", "### Contoso\n#### Freelance Editor | Reno, NV | 2016 – 2018"),
                          ("Contoso, Reno, NV\nFreelance Editor     2016 – 2018", "### Contoso\n#### Freelance Editor | Reno, NV | 2016 – 2018"),
                          ("Independent Living Aide     2016 – 2018\nContoso, Reno, NV", "### Contoso\n#### Independent Living Aide | Reno, NV | 2016 – 2018"),
                          ("Cashier     2016 – 2018\nIndependent Bank, Reno, NV", "### Independent Bank\n#### Cashier | Reno, NV | 2016 – 2018"),
                          ("Self-Employed, Reno, NV\nElectrician     2016 – 2018", "### Self-Employed\n#### Electrician | Reno, NV | 2016 – 2018")):
            with self.subTest(job):
                self.assertEqual(self.read_jobs(f"{self.FIRST}\n{job}\n- Did the work.\n")[0], f"{self.FIRST_READ}\n{read}\n- Did the work.")

    def test_a_job_after_your_own_work_that_names_no_employer_says_so(self):
        _, notes = self.read_jobs(f"{self.FIRST}\nFreelance Electrician     2016 – 2018\n- Rewired 30 houses.\n\nWelder     2014 – 2016\n- Welded.\n")
        self.assertTrue(any(note.startswith("Read 'Welder' as at 'Freelance', the job over it.") for note in notes), notes)

    def test_a_job_whose_dates_arent_read_is_named(self):
        for job in ("Solar Installer     Summer 2012\nSunridge Solar, Reno, NV", "Solar Installer     2015\nSunridge Solar, Reno, NV",
                    "Solar Installer     06/13 - 02/18\nSunridge Solar, Reno, NV", "Solar Installer\nSunridge Solar, Reno, NV",
                    "Solar Installer, Sunridge Solar, Reno, NV     Summer 2012", "Sunridge Solar, Reno, NV\nSolar Installer", "Sunridge Solar\nSolar Installer\n2015"):
            for full_stop in (".", ""):
                for gap in ("\n", ""):
                    with self.subTest(job=job, full_stop=full_stop, gap=gap):
                        found, notes = self.read_jobs(f"{self.FIRST.replace('shift.', 'shift' + full_stop)}{gap}{job}\n- Mounted 45 roofs\n")
                        first = " ".join(job.splitlines()[0].split())
                        self.assertTrue(any(" ".join(note.split()).startswith(f"Kept {first!r}") and "add it under Work history" in note for note in notes),
                                        (found, notes))
                        for row in job.splitlines():
                            self.assertIn(row, found)

    def test_every_job_is_named_where_none_has_dates_this_reads(self):
        _, notes = self.read_jobs("Electrician, Contoso, Reno, NV     03/18 - Present\n- Wired.\n\nWelder, Fabrikam, Reno, NV     06/13 - 02/18\n- Welded.\n")
        for employer in ("Contoso", "Fabrikam"):
            self.assertTrue(any(note.startswith("Kept") and employer in note for note in notes), notes)

    def test_a_jobs_own_paragraph_isnt_taken_for_another_job(self):
        for opening in ("Commissioning crew of 6 for food plants across two states", "Ran the floor and the yard.", "A regional mall with 90 stores",
                        "Night shift, 90 stores", "Reported to the General Manager", "Hired as Guard in 2015"):
            with self.subTest(opening):
                found, notes = self.read_jobs(f"Shift Supervisor     June 2018 – May 2021\nKestrel Mall, Toledo, OH\n{opening}\n- Walked the night shift.\n")
                self.assertIn(opening, found)
                self.assertEqual(notes, [])

    def test_two_titles_at_one_employer_gain_no_note(self):
        for rows in ("Contoso, Reno, NV     2013 – 2021\nLead Guard     2018 – 2021\n- Led 4.\nGuard     2013 – 2018\n- Walked.\n",
                     "Contoso, Reno, NV\nLead Guard     2018 – 2021\n- Led 4.\nGuard     2013 – 2018\n- Walked.\n",
                     "Contoso, Reno, NV\nLead Guard     2018 – 2021\nLed a crew of 4.\n\nGuard     2013 – 2018\nWalked the floor at night.\n"):
            with self.subTest(rows):
                found, notes = self.read_jobs(rows)
                self.assertEqual((found.count("### Contoso"), found.count("#### ")), (1, 2), found)
                self.assertEqual([note for note in notes if not note.startswith("Kept as written under")], [])

    LABELLED = ("Case Manager     2016 – 2021\nContoso, Reno, NV\n- Carried 40 cases.\n{0}\n- Cut waits by 3 weeks.\n\n"
                "Social Worker     2013 – 2016\nFabrikam, Reno, NV\n- Ran groups.\n{0}\n- Won a grant.\n\nIntake Aide     2012 – 2013\nQuillmesh, Reno, NV\n- Met families.\n")

    def test_a_sections_word_inside_a_job_is_a_label_there(self):
        for word in ("Key Achievements:", "Key Achievements", "Achievements", "Projects:", "Awards", "Skills:", "Technologies", "Training"):
            with self.subTest(word):
                found, notes = self.read_jobs(self.LABELLED.format(word))
                self.assertEqual([row for row in found.splitlines() if row.startswith("### ")], ["### Contoso", "### Fabrikam", "### Quillmesh"])
                self.assertIn(f"- Carried 40 cases.\n{word}\n- Cut waits by 3 weeks.\n### Fabrikam", found)
                self.assertNotIn("## Key", found.replace("### ", ""))
                self.assertEqual(notes, [])
        found, notes = self.read_jobs(self.LABELLED.format("KEY ACHIEVEMENTS"))
        self.assertIn("### Quillmesh", found)
        self.assertTrue(any(note.startswith("Read 'KEY ACHIEVEMENTS' as a part of the job over it") for note in notes), notes)

    def test_a_sections_word_after_the_last_job_is_a_section(self):
        for after in ("Key Achievements\n- Won a grant.\n", "Projects\nWeather App, Lead Developer     2015 – 2016\n- Built it.\nRobot Arm     2013 – 2014\n- Built it.\n",
                      "Awards\n- Employee of the Year, 2017\n\nTraining\n- CPR, 2016\n"):
            with self.subTest(after):
                text = self.draft(f"{self.FIRST}\n{after}").text
                self.assertIn(f"\n## {after.splitlines()[0]}\n- ", text)
                self.assertEqual(text.count("\n### "), 1)

    def test_a_job_under_another_section_is_named(self):
        text = f"{self.FIRST}\nLanguages\n- Spanish\n\nGuard     2013 – 2016\nFabrikam, Reno, NV\n- Walked.\n"
        self.assertEqual(self.draft(text).listed.left, ["Guard 2013 – 2016 / Fabrikam, Reno, NV (under Languages)"])

    def test_a_line_over_a_job_that_names_another_employer_stays_the_employer_and_is_named(self):
        for heading in ("FIELD PLACEMENT", "Field Placement", "Other Employment", "State University", "Zebra Quartz"):
            for job in ("MSW Intern     Aug 2011 – May 2012\nFabrikam Clinic, Reno, NV", "MSW Intern, Fabrikam Clinic, Reno, NV     Aug 2011 – May 2012",
                        "Fabrikam Clinic, Reno, NV\nMSW Intern     Aug 2011 – May 2012", "Fabrikam Clinic, Reno, NV     Aug 2011 – May 2012\nMSW Intern"):
                with self.subTest(heading=heading, job=job):
                    found, notes = self.read_jobs(f"{self.FIRST}\n{heading}\n{job}\n- Ran intake.\n")
                    self.assertIn(f"### {heading}\n#### ", found)
                    self.assertIn("Fabrikam Clinic", found)
                    self.assertIn("MSW Intern", found)
                    self.assertTrue(any(repr(heading) in note and "Fabrikam Clinic" in note for note in notes), notes)

    def test_a_branch_a_lab_or_a_store_never_takes_its_employers_place(self):
        for employer, title, at, second in (("Fabrikam Health", "Registered Nurse", "Quillmesh Clinic", "Emergency Department"),
                                            ("State University", "Research Assistant", "Okafor Lab", "Biology Department"),
                                            ("Contoso Foods", "Store Manager", "Riverside Store", "Northside Store")):
            for above in ("", f"{self.FIRST}\n"):
                with self.subTest(employer=employer, above=above):
                    found, notes = self.read_jobs(f"{above}{employer}\n{title}, {at}, Dayton, OH     Jan 2019 – Present\n- Led.\n"
                                                  f"{title}, {second}     Jan 2018 – Dec 2018\n- Helped.\n")
                    self.assertIn(f"### {employer}\n#### {title}, {at} | Dayton, OH | Jan 2019 – Present", found)
                    for name in (at, second):
                        self.assertTrue(any(name in note for note in notes), notes)

    def test_a_line_after_a_jobs_bullets_stays_in_that_job(self):
        for row in ("Technologies: Python, Django, AWS", "Tools: Excel, SAP", "Environment: Linux", "Employee of the Month", "Selected Clients"):
            for full_stop in ("", "."):
                for job in ("Fabrikam Mills, Reno, NV\nDeveloper     2015 – 2018", "Developer, Fabrikam Mills, Reno, NV     2015 – 2018",
                            "Developer     2015 – 2018\nFabrikam Mills, Reno, NV"):
                    with self.subTest(row=row, full_stop=full_stop, job=job):
                        found, notes = self.read_jobs(f"{self.FIRST.replace('shift.', 'shift' + full_stop)}{row}\n\n{job}\n- Built tools.\n")
                        self.assertIn(f"{row}\n### Fabrikam Mills\n#### Developer | Reno, NV | 2015 – 2018", found)
                        # With no full stop over it, a line with small letters in it can be the end of the bullet, as it was read before.
                        if f"shift {row}" not in found:
                            self.assertTrue(any(note.startswith(f"Kept {row!r} under 'Shift Supervisor'") for note in notes), notes)

    def test_an_employers_line_after_a_blank_one_isnt_the_job_aboves(self):
        for gap in ("\n", ""):
            found, _ = self.read_jobs(f"{self.FIRST}{gap}Fabrikam Mills\nDeveloper     2015 – 2018\n- Built tools.\n")
            self.assertIn("### Fabrikam Mills\n#### Developer | | 2015 – 2018", found)
        found, _ = self.read_jobs("\n\n".join(self.FIRST.splitlines()) + "\n\nFabrikam Mills\n\nDeveloper     2015 – 2018\n\n- Built tools.\n")
        self.assertIn("### Fabrikam Mills\n#### Developer | | 2015 – 2018", found)

    def test_an_employer_with_no_place_keeps_its_jobs(self):
        for rows, employers in (
                ("Contoso\nGuard     2016 – 2018\n- Walked.\nFabrikam\nCook     2013 – 2016\n- Cooked.\n", ["Contoso", "Fabrikam"]),
                ("Contoso\nGuard     2016 – 2018\n\nFabrikam, Reno, NV\nCook     2013 – 2016\n", ["Contoso", "Fabrikam"]),
                ("Contoso\nGuard\n2016 – 2018\n\nFabrikam\nCook\n2013 – 2016\n", ["Contoso", "Fabrikam"]),
                ("Contoso\nStaff Nurse, Telemetry     2016 – 2018\n- Nursed.\n", ["Contoso"])):
            with self.subTest(rows):
                found, notes = self.read_jobs(rows)
                self.assertEqual([row[4:] for row in found.splitlines() if row.startswith("### ")], employers)
                self.assertFalse(any("heading over more jobs" in note for note in notes), notes)

    def test_a_title_in_words_this_doesnt_know_isnt_the_employer(self):
        found, notes = self.read_jobs("Welder/Fabricator\nContoso Iron, Reno, NV\n2016 – 2018\n- Welded.\n")
        self.assertEqual(found, "### Contoso Iron\n#### Welder/Fabricator | Reno, NV | 2016 – 2018\n- Welded.")
        self.assertTrue(any(note.startswith("Guessed 'Welder/Fabricator' is the title at") for note in notes), notes)
        # A place on the line with the dates can be the title's as well, so the line over it stays the employer, and the guess is named.
        found, notes = self.read_jobs("Contoso Iron\nWelder/Fabricator, Reno, NV     2016 – 2018\n- Welded.\n")
        self.assertEqual(found, "### Contoso Iron\n#### Welder/Fabricator | Reno, NV | 2016 – 2018\n- Welded.")
        self.assertTrue(any("Swap them if not" in note for note in notes), notes)

    def test_many_labels_and_stray_jobs_take_time_in_step_with_their_number(self):
        head = "EXPERIENCE\nGuard     2016 – 2018\nContoso, Reno, NV\n- Walked.\n"

        def read(times):
            for rows in ("Awards:\n- Won.\n" * times + "Cook     2013 – 2016\nFabrikam, Reno, NV\n", "Solar Installer\nSunridge Solar, Reno, NV\n- Mounted.\n" * times):
                resumeimport.convert(resumeimport._wrapped(self.TOP + head + rows))
        support.assert_linear(self, read, 300)

    def test_text_that_isnt_utf_8_is_read_as_windows_1252(self):
        text = f"{self.TOP}Experience\nChef     June 2018 – May 2021\nCafé Kestrel, Toledo, OH\n• Ran the night shift’s 3 lines\n\nEducation\nDiploma, 2009\n"
        path = self.dir / "old.txt"
        path.write_bytes(text.encode("cp1252"))
        found = resumeimport.draft(path)
        self.assertEqual(found.text, resumeimport.draft(self.write("new.txt", text)).text)
        self.assertIn("### Café Kestrel\n#### Chef | Toledo, OH | Jun 2018 – May 2021\n- Ran the night shift’s 3 lines\n", found.text)
        self.assertEqual([note for note in found.notes if "Windows-1252" in note],
                         ["This file isn't in UTF-8, so it was read as Windows-1252. Check its dashes, quotes and accented letters."])
        for raw in (text.encode("utf-8"), text.encode("utf-8-sig"), text.encode("utf-16")):
            path.write_bytes(raw)
            self.assertFalse(any("Windows-1252" in note for note in resumeimport.draft(path).notes), raw[:4])
        path.write_bytes(text.encode("utf-8").replace("Café".encode(), "Caf\xe9".encode("cp1252")))  # One old word pasted into a file in UTF-8.
        self.assertEqual(resumeimport.draft(path).text, found.text)
        path.write_bytes(text.encode("cp1252") + b"\0")
        with self.assertRaisesRegex(resumeimport.Refused, "NUL characters"):
            resumeimport.draft(path)


class Files(Tmp):
    def test_a_pdf_is_read_with_pdftotext(self):
        done = subprocess.CompletedProcess([], 0, MESSY.encode("utf-8"), b"")
        with mock.patch.object(shutil, "which", return_value="pdftotext"), \
                mock.patch.object(subprocess, "run", return_value=done) as run:
            found = resumeimport.draft(self.write("r.pdf", ""))
        self.assertEqual(found.text, MESSY_MARKDOWN)
        self.assertEqual(run.call_args.args[0][:3], ["pdftotext", "-enc", "UTF-8"])

    def test_what_cant_be_read_is_refused_with_a_way_forward(self):
        empty = subprocess.CompletedProcess([], 0, b"\f\n", b"")
        cases = [
            (lambda: resumeimport.draft(self.dir / "missing.docx"), "There's no file"),
            (lambda: resumeimport.draft(self.write("r.doc", "")), "save it as .docx"),
            (lambda: resumeimport.draft(self.write("r.rtf", "")), "not .rtf"),
        ]
        for call, words in cases:
            with self.subTest(words=words), self.assertRaises(resumeimport.Refused) as caught:
                call()
            self.assertIn(words, str(caught.exception))
        with mock.patch.object(shutil, "which", return_value=None), self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.draft(self.write("r.pdf", ""))
        self.assertIn("pdftotext", str(caught.exception))
        with mock.patch.object(shutil, "which", return_value="pdftotext"), \
                mock.patch.object(subprocess, "run", return_value=empty), self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.draft(self.write("scan.pdf", ""))
        self.assertIn("scanned image", str(caught.exception))

    def test_a_docx_that_unpacks_to_far_more_than_a_resume_is_refused_unread(self):
        # A .docx is a zip, and deflate packs a run of zeros about 1000:1, so a file well under the upload limit could
        # unpack to gigabytes in the dashboard. Only the zip's directory is read before it's refused (#273).
        import zipfile

        bomb = self.dir / "bomb.docx"
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            with archive.open("word/document.xml", "w") as part:
                chunk = b"\0" * 1_000_000
                for _ in range(resumeimport.MAX_UNPACKED // len(chunk) + 1):
                    part.write(chunk)
        self.assertLess(bomb.stat().st_size, 1_000_000)
        # With python-docx out of reach, a refusal that names the size shows it was refused before python-docx.
        with mock.patch.dict("sys.modules", {"docx": None}), self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.read(bomb)
        self.assertIn("bomb.docx unpacks to more than", str(caught.exception))

    def test_a_docx_whose_text_parts_are_too_large_is_refused_unread(self):
        # Parsed, XML takes about twenty times its size, and python-docx takes time over every paragraph, so the text
        # parts get a far smaller limit than pictures do.
        import zipfile

        big = self.dir / "long.docx"
        with zipfile.ZipFile(big, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", b"<w:p/>" * (resumeimport.MAX_XML // 6 + 1))
            archive.writestr("word/media/photo.png", b"\0" * (resumeimport.MAX_XML * 2))
        with mock.patch.dict("sys.modules", {"docx": None}), self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.read(big)
        self.assertIn("long.docx", str(caught.exception))
        self.assertIn("text unpacks to more than", str(caught.exception))
        # Pictures alone may be larger.
        fine = self.dir / "photo.docx"
        with zipfile.ZipFile(fine, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/media/photo.png", b"\0" * (resumeimport.MAX_XML * 2))
        resumeimport._refuse_oversized(fine)

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_a_docx_with_far_more_paragraphs_than_a_resume_is_refused(self):
        import docx

        document = docx.Document()
        for _ in range(resumeimport.MAX_PARAGRAPHS + 1):
            document.add_paragraph("")
        path = self.dir / "empty.docx"
        document.save(str(path))
        with self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.read(path)
        self.assertIn(f"more than {resumeimport.MAX_PARAGRAPHS:,} paragraphs", str(caught.exception))

    def test_a_zip_python_cant_open_is_refused_not_a_crash(self):
        # A "version needed to extract" past what zipfile reads raises NotImplementedError, which must be a refusal.
        import zipfile

        path = self.dir / "new.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", "<w:document/>")
        raw = bytearray(path.read_bytes())
        at = raw.rindex(b"PK\x01\x02")
        raw[at + 6:at + 8] = (162).to_bytes(2, "little")  # Version needed to extract: 16.2.
        path.write_bytes(bytes(raw))
        with self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.read(path)
        self.assertIn("didn't open as a Word document", str(caught.exception))

    def test_a_docx_that_isnt_a_zip_is_refused_plainly(self):
        with self.assertRaises(resumeimport.Refused) as caught:
            resumeimport.read(self.write("fake.docx", "not a zip at all"))
        self.assertIn("didn't open as a Word document", str(caught.exception))

    CONTACT = ("CONTACT", "Phone: 419-555-0100", "sam@example.com", "Reno, NV")
    LISTS = ("EDUCATION", "B.A., Prairie State University, 2011", "SKILLS", "Desmos", "Lesson plans")
    NAME = ("Sam Okoro", "High School Math Teacher")
    JOBS = ("PROFILE", "Math teacher with 13 years in public schools.", "EXPERIENCE", "Math Teacher", "Cedar Fork High School, Reno, NV", "August 2018 - Present",
            "* Led 9 teachers.", "* Wrote the algebra course.", "Algebra Teacher", "Millrace Middle School, Sparks, NV", "August 2011 - June 2018", "* Taught 5 sections.")

    def tabled(self, *rows, above=()):
        """What's read from a .docx with these paragraphs over a table of these rows, each a cell's lines, one for a merged row."""
        import docx

        document = docx.Document()
        for text in above:
            document.add_paragraph(text)
        table = document.add_table(rows=0, cols=max(map(len, rows)))
        for row in rows:
            cells = table.add_row().cells
            for cell, lines in zip([cells[0].merge(cells[-1])] if len(row) == 1 else cells, row, strict=True):
                for n, text in enumerate(lines):
                    paragraph = cell.add_paragraph() if n else cell.paragraphs[0]
                    paragraph.add_run(text.removeprefix("* "))
                    if text.startswith("* "):
                        paragraph.style = "List Bullet"
        path = self.dir / "table.docx"
        document.save(str(path))
        return resumeimport.draft(path)

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_a_docx_in_two_columns_is_read_as_its_pdf_is(self):
        """The left cell's lines came first, so "Contact" was the name and your own name a skill."""
        side = (*self.CONTACT, *self.LISTS)
        jobs = ("# Sam Okoro\n= High School Math Teacher\n@ Reno, NV · 419-555-0100 · sam@example.com\n\n## Summary\nMath teacher with 13 years in public schools.\n\n"
                "## Experience\n### Cedar Fork High School\n#### Math Teacher | Reno, NV | Aug 2018 – Present\n- Led 9 teachers.\n- Wrote the algebra course.\n"
                "### Millrace Middle School\n#### Algebra Teacher | Sparks, NV | Aug 2011 – Jun 2018\n- Taught 5 sections.\n\n"
                "## Education\n- B.A., Prairie State University, 2011\n\n## Skills\n- Desmos\n- Lesson plans\n")
        for said, rows, above in (("the name beside", [(side, (*self.NAME, *self.JOBS))], ()), ("the name above", [(side, self.JOBS)], self.NAME),
                                  ("the name in a row across", [(self.NAME,), (side, self.JOBS)], ()), ("jobs on the left", [((*self.NAME, *self.JOBS), side)], ()),
                                  ("a column between them", [(side, (), (*self.NAME, *self.JOBS))], ()),
                                  ("a row for each part", [(self.CONTACT, (*self.NAME, *self.JOBS[:2])), (self.LISTS, self.JOBS[2:])], ())):
            with self.subTest(said):
                found = self.tabled(*rows, above=above)
                self.assertEqual(found.text, jobs)
                self.assertEqual(found.notes, ["Read this file as two columns, one after the other. Check that each line is under its own heading."])

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_a_docx_whose_table_is_read_across_still_is(self):
        above = (*self.NAME, "Reno, NV | sam@example.com")
        for said, rows in (("headings beside", [(self.JOBS[2:3], self.JOBS[3:]), (self.LISTS[2:3], self.LISTS[3:])]),
                           ("dates beside", [(("EXPERIENCE",), ()), (("August 2018 - Present",), ("Math Teacher, Cedar Fork High School", "* Led 9 teachers.", "* Wrote."))]),
                           ("two lists", [(("SKILLS", "Desmos", "Classroom"), ("LANGUAGES", "Spanish", "Tagalog"))])):
            with self.subTest(said):
                found = self.tabled(*rows, above=above)
                self.assertFalse(any("two columns" in note for note in found.notes), found.notes)
                body = found.text[found.text.index("## "):]
                order = [body.index(text.removeprefix("* ").title() if text.isupper() else text.removeprefix("* ")) for row in rows for cell in row for text in cell
                         if not text.startswith("August") and ", " not in text]
                self.assertEqual(order, sorted(order))

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_dates_in_a_cell_beside_each_job_are_never_the_next_jobs(self):
        """A common layout: a row a job, with only its dates on the right, which are read after what was done there."""
        jobs = (("Sous Chef", "Marrow & Rye", "* Ran a line of 6.", "2023 \u2013 2026"), ("Line Cook", "The Copper Pot", "* Worked grill.", "2021 \u2013 2023"),
                ("Barista", "Tern Cafe", "* Opened the shop.", "2018 \u2013 2021"))
        found = self.tabled(*[(job[:3], job[3:]) for job in jobs], above=(*self.NAME, "Reno, NV | sam@example.com", "EXPERIENCE"))
        for heading in (row for row in found.text.splitlines() if row.startswith("#### ")):
            title, *_, dates = heading.removeprefix("#### ").split(" | ")
            self.assertIn((title, dates), [(job[0], job[3]) for job in jobs])
        for job in jobs:
            with self.subTest(job[0]):
                self.assertTrue(job[3] in "".join(row for row in found.text.splitlines() if job[0] in row) or any(job[3] in note for note in found.notes), found.notes)

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_a_docx_with_list_bullets_a_table_and_a_header(self):
        import docx

        document = docx.Document()
        document.sections[0].header.is_linked_to_previous = False
        document.sections[0].header.paragraphs[0].text = "sam@example.com | (555) 010-0111"
        document.add_paragraph("Sam Doe", style="Title")
        document.add_paragraph("Experience", style="Heading 1")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Staff Engineer, Acme"
        table.cell(0, 1).text = "Jan 2020 – Present"
        document.add_paragraph("Led the platform team.", style="List Bullet")
        document.add_paragraph("Education", style="Heading 1")
        document.add_paragraph("B.S., 2010")
        document.save(str(self.dir / "r.docx"))
        found = resumeimport.draft(self.dir / "r.docx")
        self.assertEqual(found.text, "# Sam Doe\n@ sam@example.com · (555) 010-0111\n\n## Experience\n### Acme\n"
                                     "#### Staff Engineer | | Jan 2020 – Present\n- Led the platform team.\n\n"
                                     "## Education\n- B.S., 2010\n")

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_text_in_content_controls_text_boxes_nested_tables_and_the_footer_is_read(self):
        import docx
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        document = docx.Document()
        title = document.add_paragraph("Sam Doe", style="Title")
        document.sections[0].footer.is_linked_to_previous = False
        document.sections[0].footer.paragraphs[0].text = "sam@example.com | (555) 010-0111"
        document.add_paragraph("Experience", style="Heading 1")
        # Word's resume templates wrap whole sections in a content control.
        wrapped = [document.add_paragraph(text, style=style)._p for text, style in (
            ("Staff Engineer, Acme", None), ("Jan 2020 – Present", None), ("Led the platform team.", "List Bullet"))]
        control = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr/><w:sdtContent/></w:sdt>')
        wrapped[0].addprevious(control)
        for p in wrapped:
            control.find(qn("w:sdtContent")).append(p)
        table = document.add_table(rows=1, cols=1)
        table.cell(0, 0).text = "Ran the on-call rotation."
        table.cell(0, 0).add_table(rows=1, cols=1).cell(0, 0).text = "Nested: wrote the runbooks."
        # A sidebar in a text box, written twice as Word writes it: once for new readers and once as a fallback.
        box = "<w:txbxContent><w:p><w:r><w:t>Skills</w:t></w:r></w:p><w:p><w:r><w:t>Python, Go</w:t></w:r></w:p></w:txbxContent>"
        title._p.append(parse_xml(
            f'<w:r {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
            f'<mc:AlternateContent><mc:Choice Requires="wps"><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape></w:pict></mc:Choice>'
            f"<mc:Fallback><w:pict><v:shape><v:textbox>{box}</v:textbox></v:shape></w:pict></mc:Fallback></mc:AlternateContent></w:r>"))
        document.add_paragraph("Education", style="Heading 1")
        document.add_paragraph("B.S., 2010")
        document.save(str(self.dir / "r.docx"))
        found = resumeimport.draft(self.dir / "r.docx")
        self.assertTrue(found.text.startswith("# Sam Doe\n@ sam@example.com · (555) 010-0111\n"), found.text)
        self.assertIn("### Acme\n#### Staff Engineer | | Jan 2020 – Present\n- Led the platform team.\n", found.text)
        self.assertIn("Ran the on-call rotation.\nNested: wrote the runbooks.\n", found.text)
        self.assertIn("## Skills\n- Python, Go\n", found.text)
        self.assertEqual(found.text.count("Python, Go"), 1, "a text box's fallback copy isn't read twice")
        self.assertTrue(any("2 line(s) from text boxes" in note for note in found.notes), found.notes)
        self.assertFalse([note for note in found.notes if "doesn't read" in note], found.notes)

    @unittest.skipUnless(HAVE_DOCX, "python-docx isn't installed: pip install -r tools/requirements.txt")
    def test_text_somewhere_it_cant_read_is_named(self):
        import docx
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        document = docx.Document()
        document.add_paragraph("Sam Doe")
        document.add_paragraph("sam@example.com")
        # A block this doesn't know, holding a paragraph.
        document.element.body.append(parse_xml(f'<w:unknownBlock {nsdecls("w")}><w:p><w:r><w:t>Hidden award</w:t></w:r></w:p></w:unknownBlock>'))
        document.save(str(self.dir / "r.docx"))
        found = resumeimport.draft(self.dir / "r.docx")
        self.assertTrue(any("doesn't read" in note and "'Hidden award'" in note for note in found.notes), found.notes)

    def test_a_text_file_with_a_byte_order_mark_or_in_utf16_is_read(self):
        for encoding in ("utf-8-sig", "utf-16"):
            with self.subTest(encoding):
                path = self.dir / f"{encoding}.txt"
                path.write_text(MESSY, encoding=encoding)
                self.assertEqual(resumeimport.draft(path).text, MESSY_MARKDOWN)
        path = self.dir / "no-mark.txt"
        path.write_bytes(MESSY.encode("utf-16-le"))
        with self.assertRaisesRegex(resumeimport.Refused, "NUL characters"):
            resumeimport.draft(path)


# A resume as pdftotext lays out the PDF the documents builder makes: each role's dates at the right margin, the
# employer on the line under the title, a space after each paragraph that can split a wrapped bullet from its tail,
# and a word broken at its hyphen.
BUILT_LAYOUT = """Sam Doe

Staff Engineer | Platforms

Springfield, IL | (555) 010-0199 | sam.doe@example.com

Summary

Staff engineer with ten years of experience building payment systems and the AI -
assisted tools around them.

Skills

• Languages: Go, Python, SQL
• Cloud: AWS, Terraform

Experience

Staff Engineer                                                                    Jan 2021 – Present

Initech | Springfield, IL

• Led the move of the ledger service to Go, cutting p99 latency from 400 ms to

90 ms.

• Mentored 3 engineers.

Software Engineer                                                                 Jun 2018 – Dec 2020
Initech | Springfield, IL
• Built the reconciliation job.

Education
• B.S. Computer Science, University of Illinois, 2015
"""

BUILT_MARKDOWN = """# Sam Doe
= Staff Engineer | Platforms
@ Springfield, IL · (555) 010-0199 · sam.doe@example.com

## Summary
Staff engineer with ten years of experience building payment systems and the AI-assisted tools around them.

## Skills
- **Languages:** Go, Python, SQL
- **Cloud:** AWS, Terraform

## Experience
### Initech
#### Staff Engineer | Springfield, IL | Jan 2021 – Present
- Led the move of the ledger service to Go, cutting p99 latency from 400 ms to 90 ms.
- Mentored 3 engineers.
#### Software Engineer | Springfield, IL | Jun 2018 – Dec 2020
- Built the reconciliation job.

## Education
- B.S. Computer Science, University of Illinois, 2015
"""


class Pdfs(Tmp):
    """Pyrite's own PDFs read back as the masters they were built from."""

    def test_a_built_pdf_laid_out_by_pdftotext_reads_back_as_its_master(self):
        done = subprocess.CompletedProcess([], 0, BUILT_LAYOUT.encode("utf-8"), b"")
        with mock.patch.object(shutil, "which", return_value="pdftotext"), \
                mock.patch.object(subprocess, "run", return_value=done) as run:
            found = resumeimport.draft(self.write("r.pdf", ""), "Sam Doe")
        self.assertIn("-layout", run.call_args.args[0])
        self.assertEqual(found.text, BUILT_MARKDOWN)
        self.assertEqual((found.notes, found.problems), ([], []))

    def test_a_two_column_page_is_read_a_column_at_a_time(self):
        columns = "\n".join(f"Skill {n}          Led a team of {n} engineers on the platform" for n in range(8))
        calls = []

        def pdftotext(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, (columns if "-layout" in cmd else MESSY).encode("utf-8"), b"")

        with mock.patch.object(shutil, "which", return_value="pdftotext"), mock.patch.object(subprocess, "run", side_effect=pdftotext):
            found = resumeimport.draft(self.write("r.pdf", ""))
        self.assertEqual(found.text, MESSY_MARKDOWN)
        self.assertEqual(len(calls), 2)

    def test_bullets_run_together_on_one_line_are_split(self):
        lines = resumeimport._wrapped("Skills • Languages: Go, Python and SQL • Cloud: AWS and Terraform for everything\n"
                                      "Certifications • Certified ScrumMaster\n"
                                      "Springfield, IL • sam@example.com • (555) 010-0199\n")
        self.assertEqual([(line.text, line.bullet) for line in lines],
                         [("Skills", False), ("Languages: Go, Python and SQL", True), ("Cloud: AWS and Terraform for everything", True),
                          ("Certifications", False), ("Certified ScrumMaster", True),
                          ("Springfield, IL • sam@example.com • (555) 010-0199", False)])

    @unittest.skipUnless(shutil.which("pdftotext"), "needs poppler's pdftotext")
    def test_the_example_pdf_reads_back_as_its_master(self):
        folder = CODE_ROOT / "example" / "applications" / "2026-11-acme-robotics-principal-robotics-software-engineer"
        found = resumeimport.draft(folder / "Alex_Rivera_Resume_Acme_Robotics.pdf", "Alex Rivera")
        self.assertEqual(headings(found.text), headings((folder / "resume.md").read_text(encoding="utf-8")))
        self.assertEqual((found.notes, found.problems), ([], []))

    @unittest.skipUnless(HAVE_DOCX and shutil.which("pdftotext") and shutil.which("soffice"),
                         "needs python-docx, pdftotext and LibreOffice to build a PDF")
    def test_a_pdf_built_now_reads_back_as_its_master(self):
        build_resume.build_docx(EXAMPLE, self.dir / "r.docx")
        build_resume.export_pdfs([self.dir / "r.docx"])
        found = resumeimport.draft(self.dir / "r.pdf", "Alex Rivera")
        self.assertEqual(headings(found.text), headings(EXAMPLE.read_text(encoding="utf-8")))
        self.assertEqual(found.problems, [])


class Columns(Tmp):
    """Resumes in two columns, from the text pdftotext -layout gave for each page, kept in fixtures/columns."""

    FOLDER = Path(__file__).parent / "fixtures" / "columns"
    JOBS = ["### Contoso", "#### Operations Manager | Fargo, ND | Jan 2021 – Present",
            "### Quillmesh", "#### Shift Supervisor | Duluth, MN | Jun 2018 – Dec 2020",
            "### Ternbase", "#### Warehouse Associate | Moorhead, MN | Aug 2015 – May 2018"]
    REACH = "@ Fargo, ND · (701) 555-0142 · jordan.ellis@example.com"
    LINK = " · linkedin.com/in/jordan-ellis-example"

    def read(self, name, text=None, own="Jordan Ellis\n"):
        """The draft from a page laid out as in the file `name`. `own` is what pdftotext gives in its own order."""
        text = text or (self.FOLDER / f"{name}.txt").read_bytes()

        def pdftotext(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, text if "-layout" in cmd else own.encode(), b"")

        with mock.patch.object(shutil, "which", return_value="pdftotext"), mock.patch.object(subprocess, "run", side_effect=pdftotext):
            return resumeimport.draft(self.write("r.pdf", ""), "Jordan Ellis")

    def test_each_column_is_read_by_itself(self):
        for name, reach, jobs in (("left", self.REACH + self.LINK, self.JOBS), ("right", self.REACH + self.LINK, self.JOBS), ("strip", self.REACH, self.JOBS),
                                  ("table", self.REACH + self.LINK, self.JOBS), ("signs", self.REACH, self.JOBS), ("under", self.REACH, self.JOBS),
                                  ("two-pages", self.REACH + self.LINK, self.JOBS + self.MORE)):
            with self.subTest(name=name):
                found = self.read(name)
                self.assertEqual(found.text.splitlines()[0], "# Jordan Ellis")
                self.assertEqual([row for row in found.text.splitlines() if row.startswith("@")], [reach])
                self.assertEqual([row for row in found.text.splitlines() if row.startswith(("### ", "#### "))], jobs)
                self.assertIn("- Kept the forklift logs for a fleet of 8.\n", found.text)
                self.assertIn("- Forklift certified\n" if name != "strip" else "Forklift certified, SQL and Excel", found.text)
                # "TOOLS" is no section this knows, so its lines are in the job over it, and the first of them is named.
                kept = ["Kept 'TOOLS' under 'Warehouse Associate', after its bullets. If it's another job, add it under Work history."] if name == "signs" else []
                self.assertEqual([note for note in found.notes if "two columns" not in note and "in capitals" not in note], kept)

    def test_the_sections_beside_your_jobs_come_after_them_whole(self):
        found = self.read("left").text
        self.assertEqual(re.findall(r"(?m)^## .*", found), ["## Summary", "## Experience", "## Skills", "## Education", "## Certifications"])
        self.assertTrue(found.endswith("## Certifications\n- OSHA 30, 2019\n- Lean Green Belt, 2021\n"), found)
        self.assertIn("= Operations Manager\n", found)
        # What runs across the page under them stays a section of its own.
        self.assertTrue(self.read("under").text.endswith("## Education\n- B.S., Business Administration, Lakeview State University, with a year "
                                                         "abroad and a minor in statistics, 2015\n"))

    def test_details_named_by_a_word_or_a_sign_go_on_the_contact_line(self):
        found = self.read("labels")
        self.assertIn("\n@ Fargo, ND 58102 · (701) 555-0142 · jordan.ellis@example.com\n", found.text)
        self.assertIn("## Contact\n- United States citizen\n", found.text)  # What isn't a way to reach you isn't lost.
        self.assertIn("1200 Elm Street", " ".join(found.notes))

    def test_only_an_address_that_goes_on_takes_the_line_under_it(self):
        for said, reach in ((("jordan.ellis@example.com", "she/her"), ["jordan.ellis@example.com"]),
                            (("jordan.ellis@", "example.com"), ["jordan.ellis@example.com"]),
                            (("linkedin.com/in/jordan-", "ellis"), ["linkedin.com/in/jordan-ellis"]),
                            (("Email", "jordan.ellis@example.com", "(701) 555-0142"), ["jordan.ellis@example.com", "(701) 555-0142"])):
            with self.subTest(said=said):
                found, _ = resumeimport._contact_details([resumeimport.Line(text) for text in said])
                self.assertEqual([line.text for line in found], reach)

    def test_a_column_with_no_usual_heading_over_its_jobs(self):
        # The jobs show which column is which, and a skill that ends in "experience" isn't a heading over any.
        for was, now in (("EXPERIENCE", "WHERE I WORKED"), ("Safety audits", "Retail experience")):
            page = (self.FOLDER / "left.txt").read_text(encoding="utf-8")
            self.assertIn(was, page)
            found = self.read("", page.replace(was, now).encode()).text
            with self.subTest(now=now):
                self.assertTrue(found.startswith(f"# Jordan Ellis\n= Operations Manager\n{self.REACH}{self.LINK}\n"), found)

    def test_jobs_that_run_from_one_column_into_the_next(self):
        found = self.read("jobs-in-both")
        self.assertEqual([row for row in found.text.splitlines() if row.startswith(("### ", "#### "))],
                         [*self.JOBS, "### Kestrel Foods", "#### Dock Lead | Bismarck, ND | Mar 2012 – Jul 2015"])

    def test_columns_that_cant_be_told_apart_are_refused(self):
        for name in ("three", "touching"):
            with self.subTest(name=name), self.assertRaisesRegex(resumeimport.Refused, r"can't tell which lines belong together\. Import the \.docx"):
                self.read(name, own="Jordan Ellis\nContoso\nOperations Manager, Jan 2021 – Present\n")

    MORE = ["### Kestrel Foods", "#### Dock Lead | Bismarck, ND | Mar 2012 – Jul 2015", "### Osprey Freight",
            "#### Loader | Minot, ND | May 2009 – Feb 2012", "### Harbor Lane", "#### Stock Clerk | Minot, ND | Jun 2006 – Apr 2009"]

    def heads(self, found):
        return [row for row in found.text.splitlines() if row.startswith(("### ", "#### "))]

    def under(self, found, employer):
        return found.text.split(f"### {employer}\n")[1].split("\n### ")[0].split("\n\n")[0].splitlines()[1:]

    def test_a_sidebar_that_runs_on_to_the_next_page(self):
        # Its second column starts three characters from where the first page's does, with no heading there.
        found = self.read("runs-on")
        self.assertEqual(self.heads(found), [*self.JOBS, *self.MORE])
        self.assertTrue(found.text.endswith("- Customs\n- Yard moves\n- Night shift\n- Union rules\n- First aid\n"), found.text[-300:])

    def test_a_page_that_goes_on_and_doesnt_part_is_refused(self):
        for name, why in (("runs-on-apart", "one skill beside a job"), ("side-left-over", "skills alone, after the jobs have ended"),
                          ("changes-sides", "the jobs on the other side"), ("jobs-after", "jobs after Education, with no heading")):
            with self.subTest(why=why), self.assertRaisesRegex(resumeimport.Refused, "side by side in columns"):
                self.read(name)

    def test_a_second_page_in_one_column_is_read_after_the_first(self):
        # Text to the right that a page in one column has too isn't a sign of a second.
        text = (self.FOLDER / "left.txt").read_text(encoding="utf-8").rstrip("\f\n")
        page = ("Dock Lead                                                Mar 2012 – Jul 2015\nKestrel Foods                                                  Bismarck, ND\n"
                "• Loaded 30 trucks a day with a crew of five, and kept the dock log and the yard board.\n")
        found = self.read("", f"{text}\n\f{page}\f".encode())
        self.assertEqual(self.heads(found), [*self.JOBS, *self.MORE[:2]])
        with self.assertRaises(resumeimport.Refused):
            self.read("", f"{text}\n\f{page.replace('crew of five, and', 'crew of five         and')}\f".encode())

    def test_a_job_that_runs_over_to_the_top_of_the_next_column_keeps_its_bullets(self):
        for name in ("over-the-top", "over-the-top-wide"):
            with self.subTest(name=name):
                found = self.read(name)
                self.assertTrue(found.text.startswith("# Jordan Ellis\n= Operations Manager\n@ Fargo, ND · (701) 555-0142 · jordan.ellis@example.com\n\n## Summary\n"
                                                      "Operations manager with ten years in"), found.text[:300])
                self.assertEqual(self.heads(found), self.JOBS)
                self.assertEqual(self.under(found, "Quillmesh"), ["- Led a night crew of 11 through a move.", "- Rewrote the count sheet for the whole site."])
                self.assertEqual(len(found.notes), 1, found.notes)

    def test_bullets_drawn_as_shapes_are_known_by_being_set_in(self):
        found = self.read("drawn")
        self.assertEqual(self.heads(found), [*self.JOBS, *self.MORE])
        self.assertEqual(self.under(found, "Quillmesh"), ["- Led a night crew of 11 through a move.", "- Rewrote the count sheet for the whole site.",
                                                          "- Extra duty number 0 at the site of Quillmesh."])
        self.assertEqual([note for note in found.notes if "have no mark" in note],
                         ["Your jobs' bullets have no mark in this PDF's text, so each line set in under a job was read as one. Check where each starts."])

    ONE = ("Jordan Ellis\nFargo, ND | jordan.ellis@example.com\n\nEXPERIENCE\nContoso, Fargo, ND\nOperations Manager, Jan 2021 – Present\n{0}\n"
           "Quillmesh, Duluth, MN\nShift Supervisor, Jun 2018 – Dec 2020\n{1}\n")

    def test_bullets_drawn_as_shapes_in_one_column(self):
        found = self.read("", self.ONE.format("   Ran the dock and the yard, with the help of two carriers, the day crew and\n   everyone else\n   Hired nine",
                                              "   Counted stock").encode())
        self.assertEqual(self.heads(found), self.JOBS[:4])
        self.assertIn("\n- Ran the dock and the yard, with the help of two carriers, the day crew and everyone else\n- Hired nine\n### Quillmesh", found.text)
        # Lines set in unevenly are centred, or something else that isn't a list, and are left as they are.
        for one, two in (("   Ran the dock", "        Counted stock"), ("• Ran the dock", "   and the yard")):
            with self.subTest(one=one):
                self.assertNotIn("have no mark", " ".join(self.read("", self.ONE.format(one, two).encode()).notes))

    def test_a_sentence_with_no_mark_isnt_an_employer(self):
        for said in ("Trained 6 shift leads.", "Led a night crew of 11 through a move."):
            with self.subTest(said=said):
                found = self.read("", self.ONE.format(said, "Counted the stock.").replace("Quillmesh, Duluth, MN\nShift Supervisor,",
                                                                                          "Shift Supervisor, Quillmesh,").encode())
                self.assertEqual([row for row in self.heads(found) if row.startswith("### ")], ["### Contoso", "### Quillmesh"])
                self.assertEqual(self.under(found, "Contoso"), [said])
                self.assertIn(f"Kept as written under 'Operations Manager', since it reads as a sentence: {said!r}", found.notes)
        found = self.read("", self.ONE.format("- Ran the dock", "- Counted stock").replace("Contoso", "Friends of the Harbor, Inc.").encode())
        self.assertIn("### Friends of the Harbor, Inc.\n", found.text)

    def test_a_pages_number_and_your_name_over_it_arent_a_job(self):
        found = self.read("numbered")
        self.assertEqual(self.heads(found), [*self.JOBS, *self.MORE])
        self.assertNotIn("Page 2", found.text)
        read = resumeimport._without_page_numbers
        self.assertEqual(read("Jordan Ellis\nEducation\n2015\fJordan Ellis | 2 of 3\nB.S.\nPage 2"), "Jordan Ellis\nEducation\n2015\f\nB.S.\n")
        self.assertEqual(read("Jordan Ellis\fDock Lead   Page 2\n2014"), "Jordan Ellis\fDock Lead   Page 2\n2014")

    def test_an_employer_under_its_dates_is_the_job_aboves(self):
        # A PDF can set a title's dates, out to the right, on a line of their own under it.
        rows = ["Jordan Ellis", "Fargo, ND | jordan.ellis@example.com", "EXPERIENCE", "Operations Manager                    Jan 2021 – Present", "Contoso | Fargo, ND",
                "• Ran the dock", "Shift Supervisor", "                                      Jun 2018 – Dec 2020", "Quillmesh | Duluth, MN", "• Counted stock"]
        self.assertEqual(self.heads(self.read("", "\n".join(rows).encode())), self.JOBS[:4])

    def test_a_month_run_into_the_state_before_it(self):
        rows = self.ONE.format("• Ran the dock", "• Counted stock").replace("Quillmesh, Duluth, MN\nShift Supervisor, Jun", "Shift Supervisor\nQuillmesh, Duluth, MNJun")
        self.assertEqual(self.heads(self.read("", rows.encode())), self.JOBS[:4])

    def test_bullets_beside_other_text_are_a_second_column(self):
        # The one job in it starts further left than its bullets do. Without that job, nothing says where the column starts.
        left = ["Jordan Ellis", "Fargo, ND", "(701) 555-0142", "jordan.ellis@example.com", "EXPERIENCE", "Operations Manager, Contoso", "Jan 2021 – Present",
                "• Ran the dock", "• Hired nine", "Shift Supervisor, Quillmesh", "Jun 2018 – Dec 2020"]
        right = ["  • Led a night crew", "  • Counted stock", "  • Kept the logs", "Warehouse Associate, Ternbase, Aug 2015 – May 2018", "  • Picked orders", "  • Packed them"]
        found = self.read("", "\n".join(f"{one:<40}{two}".rstrip() for one, two in itertools.zip_longest(left, right, fillvalue="")).encode())
        self.assertEqual([row.split(" |")[0] for row in self.heads(found)], [row.split(" |")[0] for row in self.JOBS])
        self.assertEqual(self.under(found, "Quillmesh"), ["- Led a night crew", "- Counted stock", "- Kept the logs"])
        with self.assertRaises(resumeimport.Refused):
            self.read("", "\n".join(f"{one:<40}{two}".rstrip() for one, two in itertools.zip_longest(left, right[:3], fillvalue="")).encode())

    def test_what_isnt_a_headline_isnt_read_as_one(self):
        top = "Jordan       Ellis\nFargo, ND | (701) 555-0142 | linkedin.com/in/jordan-\nellis-example\n{0}\nEXPERIENCE\nContoso, Fargo, ND\nOperations Manager, Jan 2021 – Present\n• Ran the dock\n"
        for said in ("SKILLS Scheduling, inventory", "Jun 2018 – Dec 2020", "• Counted stock"):
            with self.subTest(said=said):
                found = self.read("", top.format(said).encode())
                self.assertTrue(found.text.startswith("# Jordan Ellis\n@ Fargo, ND · (701) 555-0142 · linkedin.com/in/jordan-ellis-example\n"), found.text)
                self.assertTrue(any(said.lstrip("• ") in note for note in found.notes), found.notes)
        self.assertIn("\n= Operations Manager\n", self.read("", top.format("Operations Manager").encode()).text)

    def test_a_word_with_a_space_in_it_is_named(self):
        rows = self.ONE.format("• Ran the dock", "• Counted stock")
        for was, now, said in (("Contoso", "T ernbase", "T ernbase"), ("Shift Supervisor", "Shif t Supervisor", "Shif t")):
            with self.subTest(now=now):
                notes = self.read("", rows.replace(was, now).encode()).notes
                self.assertTrue(any(note.startswith(f"'{said}' may be one word") for note in notes), notes)
        self.assertEqual(self.read("", rows.encode()).notes, [])

    def test_dates_that_run_over_to_the_next_line_are_named(self):
        found = self.read("", self.ONE.format("• Ran the dock", "• Counted stock").replace("Jun 2018 – Dec 2020", "Jun 2018 – Dec").encode())
        self.assertIn("'Shift Supervisor, Jun 2018 – Dec' has dates that stop short, so if it's a job, it wasn't read as one.", found.notes)

    def test_headings_set_out_to_the_left_are_one_column(self):
        found = self.read("headings-left")
        self.assertEqual([row for row in found.text.splitlines() if row.startswith(("## ", "### ", "#### "))],
                         ["## Experience", *self.JOBS, "## Education", "## Skills"])
        self.assertEqual(found.notes, [])

    def test_a_list_of_skills_in_two_isnt_a_page_in_two(self):
        rows = ["Jordan Ellis", "Fargo, ND | jordan.ellis@example.com", "", "Skills", "Scheduling            Leadership", "Forklift              Training",
                "Safety audits         Technologies", "", "Experience", "Operations Manager                                      Jan 2021 – Present",
                "Contoso | Fargo, ND", "• Run two shifts of 24 people across a site of 90,000 square feet."]
        found = self.read("", "\n".join(rows).encode())
        self.assertEqual(re.findall(r"(?m)^#+ .*", found.text), ["# Jordan Ellis", "## Skills", "## Experience", *self.JOBS[:2]])

    TOP = "Jordan Ellis\nFargo, ND | jordan.ellis@example.com\n\n"

    def test_a_date_at_the_foot_of_a_page_isnt_its_number(self):
        degree = "B.S., Business, Lakeview State University"
        for date in ("05/2009", "5/2009", "5/09", "12/08", "09/2005 - 05/2009", "05/15/2009", "2009"):
            with self.subTest(date=date):
                said = self.read("", f"{self.TOP}EDUCATION\n{degree}                          {date}\n\f".encode()).text
                self.assertIn(degree, said)
                self.assertIn(resumeimport._dates(date)[0] or date, said)
        # A job's dates on a line of their own at the foot of the first page.
        rows = self.ONE.format("• Ran the dock", "• Counted stock").replace("Shift Supervisor, Jun 2018 – Dec 2020\n", "Shift Supervisor\n06/2018 - 12/2020\n\f")
        self.assertEqual(self.heads(self.read("", rows.encode())), self.JOBS[:4])

    def test_a_page_is_numbered_by_its_own_number_alone(self):
        read = resumeimport._without_page_numbers
        for one, two in (("1", "2"), ("1/2", "2/2"), ("- 1 -", "- 2 -"), ("Jordan Ellis   1", "Jordan Ellis | 2/2"), ("Page 1/2", "2 of 2")):
            with self.subTest(two=two):
                self.assertEqual(read(f"Jordan Ellis\nEducation\n{one}\n\fB.S.\n{two}\n\f"), "Jordan Ellis\nEducation\n\fB.S.\n\f")
        for kept in ("2", "2/1", "1/3", "OSHA 30   1", "OSHA 30 | Page 1"):  # On the only page, and beside what nothing else says.
            with self.subTest(kept=kept):
                self.assertEqual(read(f"Jordan Ellis\nEducation\n{kept}"), f"Jordan Ellis\nEducation\n{kept}")

    LONG = ("Scheduling for teams of ten or more", "Excel, Word and Outlook every day", "Front desk and phone service daily",
            "Stock counts and weekly ordering too", "First aid and CPR, renewed yearly", "Clear notes for the next shift")

    def test_a_list_set_in_two_is_still_one_column(self):
        jobs = self.ONE.format("• Ran the dock", "• Counted stock").split("EXPERIENCE\n")[1]
        two = [f"{one:<46}{other}" for one, other in zip(self.LONG[::2], self.LONG[1::2], strict=True)]
        dots = [f"• {one:<44}• {other}" for one, other in zip(self.LONG[::2], self.LONG[1::2], strict=True)]
        labels = [f"{label:<18}• {one:<18}• {other}" for label, one, other in (("Office", "Filing", "Phones"), ("Computer", "Excel", "Word"), ("Languages", "English", "Spanish"))]
        for heading, rows in (("KEY SKILLS", two), ("KEY SKILLS", dots), ("KEY ACHIEVEMENTS", two), ("WHAT I BRING", dots), ("SKILLS", labels)):
            with self.subTest(heading=heading, row=rows[0]):
                found = self.read("", (self.TOP + f"{heading}\n" + "\n".join(rows) + f"\n\nEXPERIENCE\n{jobs}").encode())
                self.assertEqual(self.heads(found), self.JOBS[:4])
                self.assertEqual(found.notes, [])
                for said in self.LONG if rows is not labels else ("Filing", "Excel", "Spanish"):
                    self.assertIn(said, found.text)

    def test_a_list_in_two_over_dates_set_to_the_right_is_still_one_column(self):
        # What's right of the gap has bullets and dates, as a column of jobs does, but the dates belong to the line on their left.
        dots = "\n".join(f"• {one:<44}• {other}" for one, other in zip(self.LONG[::2], self.LONG[1::2], strict=True))
        for under in (f"\nTECHNICAL SKILLS\n{dots}\n\nEDUCATION\nB.S., Business\n{' ' * 70}2004 – 2008\n",
                      f"\nSKILLS\nScheduling{' ' * 36}Filing\n\nEXPERIENCE\nDock Lead{' ' * 61}Mar 2012 – Jul 2015\nKestrel Foods, Bismarck, ND\n{dots}\n"):
            with self.subTest(under=under[:10]):
                found = self.read("", (self.ONE.format("• Ran the dock", "• Counted stock") + under).encode())
                self.assertEqual(self.heads(found), [*self.JOBS[:4], *(self.MORE[:2] if "Dock Lead" in under else [])])
                self.assertNotIn("two columns", " ".join(found.notes))
                self.assertNotIn("Scheduling", "".join(self.under(found, "Quillmesh")))

    def test_a_page_that_starts_in_a_list_set_in_two_is_still_one_column(self):
        # The second half of the list starts right under the dates of the job below it, after the bar before them.
        moved = "\n".join(f"• Moved load {n} to a new door." for n in range(20))
        for mark in " |", " ·", ",":
            job = f"Dock Lead{mark} Kestrel Foods{mark} Bismarck, ND{mark} Mar 2012 – Jul 2015"
            two = [f"{'• ' + one:<{job.index('Mar')}}• {other}" for one, other in zip(self.LONG[::2], self.LONG[1::2], strict=True)]
            page = "\n".join([*two[:2], job, *two, "", "EDUCATION", "B.S., Business, 2008"])
            with self.subTest(mark=mark):
                found = self.read("", f"{self.ONE.format('• Ran the dock', moved)}\f{page}\n\f".encode())
                self.assertEqual(self.heads(found)[:4], self.JOBS[:4])
                self.assertIn("### Kestrel Foods\n#### Dock Lead | Bismarck, ND | Mar 2012 – Jul 2015\n", found.text)

    def test_a_short_second_page_with_a_list_in_two_leaves_the_first_in_order(self):
        # Taken by itself, the second page is in two. The file isn't, and its own order would part each title from its dates.
        page = "SKILLS\n" + "\n".join(f"{one:<46}{other}" for one, other in [*zip(self.LONG[::2], self.LONG[1::2], strict=True)] * 2)
        moved = "\n".join(f"• Moved load {n} to a new door." for n in range(20))
        found = self.read("", f"{self.ONE.format('• Ran the dock', moved)}\f{page}\n\f".encode(), own="Jordan Ellis\n")
        self.assertEqual(self.heads(found), self.JOBS[:4])

    def test_a_table_of_contact_details_under_your_name_is_one_column(self):
        rows = self.ONE.format("• Ran the dock", "• Counted stock").replace("Fargo, ND | jordan.ellis@example.com\n",
                                                                            "Contact            Operations Manager\n(701) 555-0142     jordan.ellis@example.com\n")
        found = self.read("", rows.encode())
        self.assertEqual(self.heads(found), self.JOBS[:4])
        self.assertIn("(701) 555-0142 · jordan.ellis@example.com", found.text)

    def test_an_employer_or_a_title_set_in_under_a_job_isnt_a_bullet(self):
        jobs = (("Contoso", "Operations Manager", "Jan 2021 – Present"), ("Ternbase, Inc.", "Office manager", "Jun 2018 – Dec 2020"))
        for done in ((), ("Ran the dock with two carriers", "Hired nine")):
            did = "".join(f"      {row}\n" for row in done)
            under = [f"- {row}" for row in done]
            for name, rows in (("employer", [f"{title:<50}{dates}\n   {employer}\n{did}" for employer, title, dates in jobs]),
                               ("employer, then its town", [f"{title:<50}{dates}\n   {employer}\n   Fargo, ND\n{did}" for employer, title, dates in jobs]),
                               ("title", [f"{employer:<50}{dates}\n   {title}\n{did}" for employer, title, dates in jobs])):
                with self.subTest(name=name, done=done):
                    found = self.read("", (self.TOP + "EXPERIENCE\n" + "".join(rows)).encode())
                    self.assertEqual([row.split(" |")[0] for row in self.heads(found)],
                                     [f"{mark} {said}" for employer, title, _ in jobs for mark, said in (("###", employer), ("####", title))])
                    self.assertEqual(re.findall(r"(?m)^- .*", found.text), under * 2)

    def test_what_was_done_under_a_title_with_no_dates_of_its_own_is_kept(self):
        rows = [*self.TOP.splitlines(), "EXPERIENCE", "Contoso    Jan 2021 – Present", "Operations Manager", "Ran the dock and the yard, with two carriers", "Fargo, ND",
                "• Hired nine", "Quillmesh    Jun 2018 – Dec 2020", "Shift Supervisor", "Counted stock and kept the logs"]
        found = self.read("", "\n".join(rows).encode()).text
        self.assertIn("### Contoso | Jan 2021 – Present\n#### Operations Manager | Fargo, ND\nRan the dock and the yard, with two carriers\n- Hired nine\n"
                      "### Quillmesh | Jun 2018 – Dec 2020\n#### Shift Supervisor |\nCounted stock and kept the logs\n", found)

    def test_bullets_with_no_mark_or_full_stop_stay_apart(self):
        said = ("Answered 60 calls a day and booked visits for nine staff", "Cut the wait for supplies from five days to two",
                "Kept records for 300 accounts with no late filing")
        found = self.read("", self.ONE.format("\n".join(f"  {row}" for row in said), "  Counted stock and kept the logs for every truck in the\n  yard").encode())
        self.assertEqual(self.under(found, "Contoso"), [f"- {row}" for row in said])
        self.assertEqual(self.under(found, "Quillmesh"), ["- Counted stock and kept the logs for every truck in the yard"])

    def test_an_employer_that_ends_in_inc_is_read_with_no_town(self):
        rows = self.ONE.format("• Ran the dock", "• Counted stock").replace("Quillmesh, Duluth, MN\nShift Supervisor, Jun 2018 – Dec 2020",
                                                                            "Shift Supervisor          Jun 2018 – Dec 2020\n{0}")
        for name in ("Corvid Freight, Inc.", "Corvid Freight Co."):
            with self.subTest(name=name):
                self.assertIn(f"### {name}\n#### Shift Supervisor | | Jun 2018 – Dec 2020\n- Counted stock\n", self.read("", rows.format(name).encode()).text)
        self.assertNotIn("### Sold", self.read("", rows.format("Sold parts made by Corvid Freight, Inc.").encode()).text)

    def test_a_subheading_under_a_title_isnt_its_employer(self):
        rows = [*self.TOP.splitlines(), "EXPERIENCE", "Contoso, Aug 2015 – Present", "Operations Manager | Fargo, ND, Jan 2021 – Present", "Safety and records",
                "• Ran the dock", "Shift Supervisor | Fargo, ND, Aug 2015 – Dec 2020", "Night crew", "• Counted stock"]
        found = self.read("", "\n".join(rows).encode())
        self.assertEqual([row for row in self.heads(found) if row.startswith("### ")], ["### Contoso | Aug 2015 – Present"])
        self.assertIn("Safety and records\n- Ran the dock\n", found.text)
        self.assertIn("Read 'Safety and records' as part of 'Operations Manager' at 'Contoso'. If it's another employer, this job is under the wrong one.", found.notes)
        # An employer and its town is one, though another is named above it.
        found = self.read("", "\n".join(rows).replace("Safety and records", "Quillmesh | Duluth, MN").encode())
        self.assertIn("### Quillmesh\n", found.text)

    def test_a_title_the_import_doesnt_know_isnt_over_the_jobs_around_it(self):
        # It's read as an employer with dates of its own, and none of the other jobs' dates fall within those.
        known = [("Office Manager", "Contoso Prints"), ("Receptionist", "Ternbase Foods"), ("Shift Supervisor", "Brightwater Motion")]
        unknown = [("Phlebotomist", "Quillmesh Studio"), ("Paralegal", "Kestrel Law"), ("Surveyor", "Osprey Land")]
        orders = {"one first": [unknown[0], *known], "three first": [*unknown, *known], "one in the middle": [known[0], unknown[0], *known[1:]],
                  "two in the middle": [known[0], *unknown[:2], *known[1:]], "every other one": [job for both in zip(unknown, known, strict=True) for job in both]}
        spans = {"years": lambda n: f"{2018 - 2 * n} – {'Present' if not n else 2020 - 2 * n}",
                 "months of one year": lambda n: f"{resumeimport.MONTHS[10 - 2 * n]} 2020 – {'Present' if not n else f'{resumeimport.MONTHS[11 - 2 * n]} 2020'}",
                 "figures": lambda n: f"{11 - n:02}/2020 – {'Present' if not n else f'{12 - n:02}/2020'}"}
        for (order, jobs), (written, span) in itertools.product(orders.items(), spans.items()):
            rows = [row for n, (title, employer) in enumerate(jobs) for row in (f"{title}          {span(n)}", employer, f"• Did thing {n}")]
            with self.subTest(order=order, written=written):
                found = self.read("", "\n".join([*self.TOP.splitlines(), "EXPERIENCE", *rows]).encode())
                for n, job in enumerate(jobs):
                    if job in known:
                        self.assertRegex(found.text, rf"### {job[1]}\n#### {job[0]} \| \| .+\n- Did thing {n}\n")

    def test_an_employer_isnt_over_a_job_from_before_it(self):
        rows = [*self.TOP.splitlines(), "EXPERIENCE", "Contoso          2018 – Present", "Office Manager", "• Ran the desk", "Receptionist          2014 – 2018",
                "Quillmesh Labs", "• Took calls"]
        self.assertIn("### Quillmesh Labs\n#### Receptionist | | 2014 – 2018\n", self.read("", "\n".join(rows).encode()).text)

    def test_a_line_left_in_a_job_that_could_be_its_employer_is_named(self):
        said = "Read {!r} as part of {!r} at {!r}. If it's another employer, this job is under the wrong one."
        # Two jobs at once, the first with a title the import doesn't know: the second's dates fall within the first's.
        rows = [*self.TOP.splitlines(), "EXPERIENCE", "Phlebotomist          2010 – Present", "Quillmesh", "• Drew blood", "Office Manager          2014 – 2018",
                "Contoso Prints", "• Ran the desk"]
        found = self.read("", "\n".join(rows).encode())
        self.assertIn("Contoso Prints\n- Ran the desk\n", found.text)
        self.assertIn(said.format("Contoso Prints", "Office Manager", "Phlebotomist"), found.notes)
        # A bullet, a sentence or the next job's title couldn't be.
        for under in ("• Ran the desk", "Ran the desk and the mail room for both of the shops.", "Shift Supervisor          2012 – 2014"):
            with self.subTest(under=under):
                found = self.read("", "\n".join([*rows[:-2], under, "• Took calls"]).encode())
                self.assertEqual([note for note in found.notes if " as part of " in note], [])

    def test_a_towns_area_is_a_place(self):
        found = self.read("", self.ONE.format("• Ran the dock", "• Counted stock").replace("Duluth, MN", "Duluth, MN area").encode())
        self.assertIn("### Quillmesh\n#### Shift Supervisor | Duluth, MN area | Jun 2018 – Dec 2020\n", found.text)

    def test_the_first_jobs_dates_can_come_after_what_was_done_there(self):
        rows = [*self.TOP.splitlines(), "EXPERIENCE", "Contoso", "Operations Manager", "Ran the dock and the yard.", "Jan 2021 – Present", "Fargo, ND"]
        self.assertEqual(self.heads(self.read("", "\n".join(rows).encode()))[0], "### Contoso")

    def test_windows_line_endings_change_nothing(self):
        for name in ("left", "right", "two-pages"):
            unix = (self.FOLDER / f"{name}.txt").read_bytes().replace(b"\r\n", b"\n")
            with self.subTest(name=name):
                self.assertEqual(self.read("", unix.replace(b"\n", b"\r\n")).text, self.read("", unix).text)

    def test_a_long_page_takes_time_in_step_with_its_length(self):
        def read(times):
            rows = [f"Skill {n % 7}        word    Ran the dock {n}    EXPERIENCE" for n in range(times)]
            resumeimport._splits(rows)
            resumeimport._signs_of_columns("\n".join(rows))
            resumeimport._with_drawn_bullets(["EXPERIENCE", *(f"{'   ' * (n % 3 > 0)}Dock Lead, Jan 2012 – May 2013" for n in range(times))], [])
        support.assert_linear(self, read, 500)


class Command(Tmp):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["import-resume", *argv])
        return out.getvalue(), err.getvalue()

    def test_it_prints_the_draft_and_says_what_to_check(self):
        out, err = self.run_cli(str(self.write("r.txt", MESSY)))
        self.assertEqual(out, MESSY_MARKDOWN)
        self.assertIn("Check: The name was in capitals", err)
        self.assertIn("profile/facts.md", err)

    def test_save_writes_the_master_and_keeps_the_old_one(self):
        root = self.dir / "ws"
        shutil.copytree(CODE_ROOT / "example" / "profile", root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        before = profile.read("resume")
        out, _ = self.run_cli(str(self.write("r.txt", MESSY)), "--save")
        self.assertEqual(profile.read("resume"), MESSY_MARKDOWN)
        self.assertIn("Put back restores it", out)
        last = profile.history()[0]
        self.assertEqual((last["key"], last["reason"], last["step"]), ("resume", "Imported from r.txt", "masters"))
        self.assertEqual(profile.kept("resume", last["stamp"]), before)
        # The example's fact bank has a contact line and a timeline already, so neither was touched.
        self.assertNotIn("Filled in", out)

    def test_a_name_unlike_the_workspaces_is_said_with_both(self):
        self.blank_workspace()
        out, _ = self.run_cli(str(self.write("r.txt", MESSY.replace("JORDAN LEE", "Jordan A. Lee"))), "--save")
        self.assertIn("It opens with Jordan A. Lee, and your name in Pyrite is Jordan Lee", out)
        self.assertNotIn("It still has", out)

    def blank_workspace(self):
        root = self.dir / "blank"
        workspace._make_blank(root / "profile", "Jordan Lee")
        for patcher in (mock.patch.object(store, "ROOT", root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(store, "CONFIG_PATH", root / "profile" / "search.toml")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_save_fills_an_empty_contact_line_and_timeline_from_it(self):
        self.blank_workspace()
        out, _ = self.run_cli(str(self.write("r.txt", MESSY)), "--save")
        self.assertIn("Filled in the Contact line of profile/facts.md", out)
        self.assertIn("Filled in the Timeline of profile/facts.md", out)
        facts = profile.read("facts")
        written = facts.replace("\r\n", "\n")  # A checkout may have either line ending, and a save keeps the file's.
        self.assertIn("## Contact\nSpringfield, IL · (555) 010-0199 · jordan.lee@example.com · github.com/jlee-example\n", written)
        self.assertIn("- **Initech, Jun 2018 – Present**\n"
                      "  - Senior Software Engineer, Springfield, IL, Jan 2021 – Present\n"
                      "  - Software Engineer, Springfield, IL, Jun 2018 – Dec 2020\n"
                      "- **Globex Corporation,** Backend Developer, Chicago, IL, Mar 2015 – May 2018\n", written)
        self.assertEqual(profile.read("resume"), MESSY_MARKDOWN)  # The resume is the source, so it stays as imported.
        # Work history then opens with what the resume says, and saving it unchanged writes nothing.
        view = {**profile.view(), **steps.view()}
        employers = [{"line": e["line"], "name": e["name"], "roles": [dict(r) for r in e["roles"]]}
                     for e in view["timeline"]["employers"]]
        self.assertEqual([e["name"] for e in employers], ["Initech", "Globex Corporation"])
        self.assertEqual(steps.draft("history", {"employers": employers}, view["versions"])["changes"], {})
        # A second import leaves what's in facts.md alone.
        out, _ = self.run_cli(str(self.write("r.txt", MESSY.replace("(555) 010-0199", "(555) 010-0100"))), "--save")
        self.assertNotIn("Filled in", out)
        self.assertEqual(profile.read("facts"), facts)

    def test_save_puts_education_and_certifications_in_the_timeline(self):
        # The resume's degree goes in the fact bank with the roles, so its words are approved sources and Work history
        # shows it, rather than the new user typing the same line again.
        self.blank_workspace()
        resume = MESSY_MARKDOWN + "\n## Certifications\n- AWS Certified Data Engineer\n- Certified ScrumMaster\n"
        profile.write({"resume": resume}, profile.versions(), "test")
        steps.fill_from_resume("test")
        written = profile.read("facts").replace("\r\n", "\n")
        self.assertIn("- **Globex Corporation,** Backend Developer, Chicago, IL, Mar 2015 – May 2018\n"
                      "- **Education:** B.S. Computer Science, University of Illinois, 2015\n"
                      "- **Certifications:** AWS Certified Data Engineer\n"
                      "- **Certifications:** Certified ScrumMaster\n", written)
        view = {**profile.view(), **steps.view()}
        self.assertEqual([(o["label"], o["text"]) for o in view["timeline"]["other"]][0],
                         ("Education", "B.S. Computer Science, University of Illinois, 2015"))
        # Lines already in the Timeline are left alone, as the employers are.
        resume2 = resume.replace("2015\n", "2016\n")
        profile.write({"resume": resume2}, profile.versions(), "test")
        steps.fill_from_resume("test")
        self.assertEqual(profile.read("facts").replace("\r\n", "\n"), written)

    def test_education_you_typed_is_kept_when_a_resume_is_imported(self):
        # A Timeline with labeled lines but no employers yet: the import adds the roles and leaves the lines alone.
        self.blank_workspace()
        self.typed = "- **Education:** M.S. Statistics, 2019\n- **Certifications:** PMP, 2020\n"
        facts = profile.read("facts")
        eol = "\r\n" if "\r\n" in facts else "\n"
        at = facts.index("## Achievements")
        profile.write({"facts": facts[:at] + self.typed.replace("\n", eol) + eol + facts[at:], "resume": MESSY_MARKDOWN},
                      profile.versions(), "test")
        steps.fill_from_resume("test")
        written = profile.read("facts").replace("\r\n", "\n")
        self.assertIn(self.typed, written)
        self.assertNotIn("B.S. Computer Science", written)
        self.assertIn("**Globex Corporation,**", written)

    def test_only_top_level_education_bullets_become_lines(self):
        self.blank_workspace()
        resume = MESSY_MARKDOWN + "  - Dean's list, GPA 3.9\n- Minor in Mathematics\n"
        profile.write({"resume": resume}, profile.versions(), "test")
        steps.fill_from_resume("test")
        written = profile.read("facts").replace("\r\n", "\n")
        self.assertIn("**Globex Corporation,**", written)
        self.assertIn("- **Education:** Minor in Mathematics\n", written)
        # A line under a bullet belongs to it, and isn't a fact of its own.
        self.assertNotIn("Dean's list", written)

    def test_a_resume_with_no_education_writes_no_labeled_lines(self):
        self.blank_workspace()
        resume = MESSY_MARKDOWN.split("## Education")[0]
        profile.write({"resume": resume}, profile.versions(), "test")
        steps.fill_from_resume("test")
        self.assertNotIn("\n- **Education:**", profile.read("facts").replace("\r\n", "\n"))

    def test_a_role_with_no_dates_is_left_out_alone_and_named(self):
        self.blank_workspace()
        resume = MESSY_MARKDOWN.replace("#### Software Engineer | Springfield, IL | Jun 2018 – Dec 2020", "#### Software Engineer |")
        profile.write({"resume": resume}, profile.versions(), "test")
        told = steps.fill_from_resume("test")
        self.assertIn("Filled in the Contact line", told[0])
        self.assertIn("Filled in the Timeline", told[1])
        self.assertEqual(told[2:], ["“Software Engineer” at Initech was left out of the Timeline of profile/facts.md: Software Engineer's "
                                    "From needs a date, such as Jan 2023. Add it in Work history after saving."])
        facts = profile.read("facts").replace("\r\n", "\n")
        self.assertIn("- **Initech,** Senior Software Engineer, Springfield, IL, Jan 2021 – Present\n"
                      "- **Globex Corporation,** Backend Developer, Chicago, IL, Mar 2015 – May 2018\n", facts)

    def test_save_is_refused_without_a_workspace(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaises(SystemExit) as caught:
            self.run_cli(str(self.write("r.txt", MESSY)), "--save")
        self.assertIn("fictional example", str(caught.exception.code))


class FromTheDashboard(Tmp):
    """Start with your resume: the file travels inside JSON, is read on this computer and not kept, and what it
    read is shown with the diff of every file it would change before anything is written."""

    def workspace(self, blank=True):
        root = self.dir / "ws"
        if blank:
            workspace._make_blank(root / "profile", "Jordan Lee")
        else:
            shutil.copytree(CODE_ROOT / "example" / "profile", root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(store, "CONFIG_PATH", root / "profile" / "search.toml")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def read(self, text=MESSY, name="My resume.txt", raw=None):
        data = base64.b64encode(raw if raw is not None else text.encode()).decode()
        return server._import_resume({"name": name, "data": data, "based_on": profile.versions()})

    def leftovers(self):
        return sorted(p.name for p in Path(tempfile.gettempdir()).glob(f"{server.IMPORT_PREFIX}*"))

    def test_it_shows_what_it_read_and_writes_nothing(self):
        self.workspace()
        before = {key: profile.read(key) for key in ("resume", "facts")}
        was = self.leftovers()
        found = self.read()
        self.assertEqual(found["read"]["text"], MESSY_MARKDOWN)
        self.assertEqual(found["read"]["file"], "My resume.txt")
        self.assertFalse(any("The name was in capitals" in note for note in found["read"]["notes"]))  # It's yours, as you spell it.
        self.assertEqual(set(found["changes"]), {"resume", "facts", "letter"})
        self.assertEqual([d["path"] for d in found["diffs"]], ["profile/resume.md", "profile/facts.md", "profile/cover-letter.md"])
        doc = factsdoc.Doc(found["changes"]["facts"])  # Said once, in the sentence above the diffs (#689).
        self.assertTrue(doc.contact() and doc.timeline(set())[0])
        self.assertEqual({key: profile.read(key) for key in ("resume", "facts")}, before)
        self.assertEqual(self.leftovers(), was)  # The file isn't kept.

    def test_accepting_it_is_one_save_with_history(self):
        self.workspace()
        found = self.read()
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters",
                              "reason": "Imported from My resume.txt"})
        self.assertEqual(profile.read("resume"), MESSY_MARKDOWN)
        written = profile.read("facts").replace("\r\n", "\n")
        self.assertIn("## Contact\nSpringfield, IL · (555) 010-0199 · jordan.lee@example.com · github.com/jlee-example\n", written)
        self.assertIn("- **Globex Corporation,** Backend Developer, Chicago, IL, Mar 2015 – May 2018\n", written)
        saved = [entry for entry in profile.history() if entry["reason"] == "Imported from My resume.txt"]
        self.assertEqual(sorted(entry["key"] for entry in saved), ["facts", "letter", "resume"])
        self.assertEqual(len({entry["stamp"] for entry in saved}), 1)

    def test_a_title_with_a_comma_fills_the_timeline_with_every_role(self):
        # #567: a comma in one title used to leave the whole Timeline empty, since facts.md reads a comma as where the
        # place starts unless the master resume already has the title. The resume being imported is that resume.
        self.workspace()
        found = self.read(ACADEMIC, "cv.txt")
        self.assertFalse([note for note in found["notes"] if "wasn't filled in" in note], found["notes"])
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters",
                              "reason": "Imported from cv.txt"})
        view = {**profile.view(), **steps.view()}
        self.assertEqual([(e["name"], [(r["title"], r["place"]) for r in e["roles"]]) for e in view["timeline"]["employers"]],
                         [("Northfield University", [("Postdoctoral Researcher, Robot Perception Lab", "")]),
                          ("Westbrook University", [("PhD Researcher, Department of Electrical Engineering", "Westbrook, ST")])])
        # Interview me names the role whole too.
        self.assertIn("Postdoctoral Researcher, Robot Perception Lab at Northfield University", view["interview"]["about"])
        # Saving Work history as it opens changes nothing: it reads back as the import wrote it.
        employers = [{"line": e["line"], "name": e["name"], "roles": [dict(r) for r in e["roles"]]}
                     for e in view["timeline"]["employers"]]
        self.assertEqual(steps.draft("history", {"employers": employers}, view["versions"])["changes"], {})

    def test_a_role_that_wont_read_back_is_left_out_alone_and_named(self):
        # Where drafts' headings come from another file, the imported resume's titles aren't the ones facts.md reads
        # by, so a comma title can't be read back. That role is left out and named, and the others go in (#567).
        self.workspace()
        config = profile.read("config").replace("heading_source = 'profile/resume.md'", "heading_source = 'profile/headings.md'")
        profile.write({"config": config}, profile.versions(), "test")
        found = self.read(ACADEMIC, "cv.txt")
        notes = " ".join(found["notes"])
        # Both have a comma here, so both are named and neither goes in.
        self.assertIn("“Postdoctoral Researcher, Robot Perception Lab” at Northfield University and “PhD Researcher, "
                      "Department of Electrical Engineering” at Westbrook University were left out of the Timeline", notes)
        self.assertIn("Add them in Work history after saving.", notes)
        self.assertNotIn("Fills in the Timeline", notes)
        self.assertNotIn("Researcher", found["changes"]["facts"])
        # A role without one goes in.
        found = self.read(ACADEMIC.replace("PhD Researcher, Department of Electrical Engineering", "PhD Researcher"), "cv.txt")
        notes = " ".join(found["notes"])
        self.assertIn("“Postdoctoral Researcher, Robot Perception Lab” at Northfield University", notes)
        self.assertNotIn("PhD Researcher” at", notes)
        self.assertIn("**Westbrook University,** PhD Researcher, Westbrook, ST, 2018 – 2023", found["changes"]["facts"])
        self.assertNotIn("Northfield", found["changes"]["facts"])

    def test_an_entry_with_no_title_under_it_is_left_out_alone_and_named(self):
        # A career break or contract work used to leave the whole Timeline empty, every other job with it.
        self.workspace()
        text = MESSY.replace("EDUCATION\n", "Career Break, Full-time parent\nJan 2013 – Feb 2015\n\nEDUCATION\n")
        found = self.read(text)
        self.assertEqual(found["notes"], ["“Career Break, Full-time parent” was left out of the Timeline of profile/facts.md: no title was read "
                                          "under it. If it was a job, add it with its title in Work history after saving."])
        self.assertEqual([e.name for e in factsdoc.Doc(found["changes"]["facts"]).timeline(())[0]], ["Initech", "Globex Corporation"])
        self.assertIn("### Career Break, Full-time parent | Jan 2013 – Feb 2015", found["changes"]["resume"])

    def test_what_a_resume_lacks_is_said_where_it_can_be_put_right(self):
        # It sent you to Master resume and letter, which takes no headings and no contact line.
        self.workspace()
        for text, said in (
                ("Jordan Lee\nsam@example.com\n\nExperience\nHarbor Diner\nLine Cook\n\nEducation\nDiploma\n",
                 "It still has no '### Employer | dates' heading, which the assay needs. After saving, add your employers under Work history, "
                 "which writes the headings."),
                ("Jordan Lee\nsam@example.com\n\nSummary\nCook.\n",
                 "It still has no '## Experience' section, no '## Education' section and no '### Employer | dates' heading, which the assay needs. "
                 "After saving, add your employers and an Education line under Work history, which writes the headings."),
                (MESSY.replace("Springfield, IL | (555) 010-0199 | jordan.lee@example.com | github.com/jlee-example\n", ""),
                 "It still has no '@ ' contact line, which the assay needs. After saving, fill in Name and contact, which writes the line.")):
            with self.subTest(said):
                self.assertIn(said, self.read(text)["notes"])

    def test_a_resume_with_no_jobs_read_is_finished_from_work_history(self):
        self.workspace()
        found = self.read("Jordan Lee\nsam@example.com\n\nSummary\nCook.\n")
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})
        role = {"line": None, "title": "Line Cook", "place": "Toledo, OH", "start": "2019", "end": "2021"}
        edits = {"employers": [{"line": None, "name": "Harbor Diner", "roles": [role]}],
                 "other": [{"line": None, "label": "Education", "text": "Diploma, 2009"}]}
        profile.write(steps.draft("history", edits, profile.versions())["changes"], profile.versions(), "x")
        self.assertEqual(profile.read("resume").replace("\r\n", "\n"),
                         "# Jordan Lee\n@ sam@example.com\n\n## Summary\nCook.\n\n## Experience\n### Harbor Diner | 2019 – 2021\n"
                         "#### Line Cook | Toledo, OH | 2019 – 2021\n\n## Education\n- Diploma, 2009\n")
        with mock.patch.object(checks, "ROOT", store.ROOT):
            self.assertEqual(steps.draft("masters", {}, profile.versions())["preview"]["resume"]["errors"], [])

    def test_it_writes_no_achievements_into_the_fact_bank(self):
        self.workspace()
        facts = self.read()["changes"]["facts"]
        self.assertNotIn("ledger service", facts)
        self.assertNotIn("Mentored", facts)

    def test_the_letter_gets_the_contact_line_too(self):
        self.workspace()
        found = self.read()
        self.assertIn("@ Springfield, IL · (555) 010-0199", found["changes"]["letter"])
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})
        # So Name and contact has nothing left to propose after it.
        view = {**profile.view(), **steps.view()}
        self.assertEqual(steps.draft("basics", {}, view["versions"])["changes"], {})

    def test_a_name_unlike_the_workspaces_is_offered_both_ways_and_each_passes(self):
        # #610: the import looked fine, and then no draft could pass, since every one must open with the workspace's name.
        for typed, theirs in (("Jordan A. Lee", "Jordan A. Lee"), ("JORDAN A. LEE", "Jordan A. Lee"),
                              ("Jordan Lee, PhD", "Jordan Lee, PhD"), ("Jordán Lee", "Jordán Lee")):
            for pick, name in ((0, theirs), (1, "Jordan Lee")):
                with self.subTest(typed=typed, name=name):
                    self.workspace()
                    found = self.read(MESSY.replace("JORDAN LEE", typed))
                    # The resume's own first, since it's the same person's name as they write it on paper.
                    self.assertEqual([(c["name"], c["whose"]) for c in found["names"]], [(theirs, "resume"), ("Jordan Lee", "workspace")])
                    self.assertEqual(any("The name was in capitals" in note for note in found["read"]["notes"]), typed.isupper())
                    self.assertEqual(found["changes"], found["names"][0]["changes"])
                    choice = found["names"][pick]
                    self.assertFalse([note for note in choice["notes"] if "It still has" in note], choice["notes"])
                    self.assertTrue(choice["text"].startswith(f"# {name}\n"), choice["text"][:60])
                    server._save_profile({"changes": choice["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})
                    self.assertEqual(profile.view()["basics"]["name"], name)
                    contact = next(row for row in profile.read("resume").splitlines() if row.startswith("@ "))
                    for kind in ("resume", "letter"):
                        self.assertEqual(doctor.master_problems(profile.read(kind), kind, name, contact), [], kind)
                    self.assertEqual(steps.draft("basics", {}, profile.versions())["changes"], {})
                    shutil.rmtree(self.dir / "ws")

    def test_a_first_line_that_isnt_a_name_like_yours_starts_on_yours(self):
        for line in ("Curriculum Vitae", "Curriculum Vitae of Jordan Lee", "Senior Software Engineer"):
            with self.subTest(line=line):
                self.workspace()
                found = self.read(MESSY.replace("JORDAN LEE", line))
                self.assertEqual([c["whose"] for c in found["names"]], ["workspace", "resume"])
                self.assertIn("# Jordan Lee\n", found["changes"]["resume"])
                self.assertNotIn("config", found["changes"])
                shutil.rmtree(self.dir / "ws")

    def test_the_same_name_asks_nothing(self):
        self.workspace()
        for typed in ("JORDAN LEE", "Jordan Lee", "jordan  lee"):
            with self.subTest(typed=typed):
                found = self.read(MESSY.replace("JORDAN LEE", typed))
                self.assertEqual(found["names"], [])
                self.assertEqual(found["changes"]["resume"].splitlines()[0], "# Jordan Lee")

    def test_a_name_already_imported_wrong_is_mended_from_name_and_contact(self):
        # A workspace the old import left stuck: its to-do opens the section that mends it, whichever name you want.
        for wanted in ("Jordan Lee", "Jordan A. Lee"):
            with self.subTest(wanted=wanted):
                self.workspace()
                text = MESSY_MARKDOWN.replace("# Jordan Lee", "# Jordan A. Lee", 1)
                profile.write({"resume": text}, profile.versions(), "x")
                todo = next(t for t in support.WORKSPACE_TODOS(store.ROOT, store.load_config()) if t.get("severity") == "bad")
                self.assertEqual(todo["step"], "basics")
                self.assertIn("“Jordan A. Lee”", todo["title"])
                self.assertIn("“Jordan Lee”", todo["title"])
                edits = {} if wanted == "Jordan Lee" else {"name": wanted}
                drafted = steps.draft("basics", edits, profile.versions())
                self.assertFalse([note for note in drafted["notes"] if "wasn't changed" in note], drafted["notes"])
                profile.write(drafted["changes"], profile.versions(), "x")
                self.assertEqual(profile.read("resume").splitlines()[0], f"# {wanted}")
                self.assertEqual(profile.view()["basics"]["name"], wanted)
                shutil.rmtree(self.dir / "ws")

    def test_a_long_or_odd_name_is_only_for_show(self):
        self.workspace()
        for name in ("履歴書" * 45 + ".txt", "con.txt", "nul"):
            with self.subTest(name=name[:20]):
                if name == "nul":
                    with self.assertRaises(ValueError) as caught:
                        self.read(name=name)
                    self.assertIn("not a file with no extension", str(caught.exception))
                else:
                    self.assertEqual(self.read(name=name)["read"]["text"], MESSY_MARKDOWN)

    def test_an_empty_file_says_so(self):
        self.workspace()
        with self.assertRaises(ValueError) as caught:
            self.read(raw=b"")
        self.assertIn("is empty", str(caught.exception))

    def test_the_offer_goes_once_there_is_a_resume(self):
        self.workspace()
        self.assertTrue(steps.view()["import_offered"])
        found = self.read()
        server._save_profile({"changes": found["changes"], "based_on": profile.versions(), "step": "masters", "reason": "x"})
        self.assertFalse(steps.view()["import_offered"])

    def test_a_fact_bank_with_a_contact_line_and_timeline_is_left_alone(self):
        self.workspace(blank=False)
        found = self.read()
        self.assertEqual(set(found["changes"]), {"resume"})
        self.assertFalse(any("Fills in" in note for note in found["notes"]))

    def test_a_stale_page_is_refused(self):
        self.workspace()
        with self.assertRaises(server.settings.Conflict):
            server._import_resume({"name": "r.txt", "data": base64.b64encode(MESSY.encode()).decode(),
                                   "based_on": {**profile.versions(), "resume": "stale"}})

    def test_what_it_cant_read_is_refused_with_why(self):
        self.workspace()
        for name, raw, said in (("old.doc", b"x", "save it as .docx"), ("cv.rtf", b"x", "not .rtf"),
                                ("bin.txt", b"a\0b", "isn't plain text"), ("broken.docx", b"not a zip", "didn't open as a Word document")):
            with self.subTest(name), self.assertRaises(ValueError) as caught:
                self.read(name=name, raw=raw)
            self.assertIn(said, str(caught.exception))
            self.assertNotIn(tempfile.gettempdir(), str(caught.exception))

    def test_what_arrived_wrong_is_refused(self):
        self.workspace()
        for body in ({}, {"name": "r.txt"}, {"name": 3, "data": ""}, {"name": "r.txt", "data": "not base64!"}):
            with self.subTest(body), self.assertRaises(ValueError):
                server._import_resume({**body, "based_on": profile.versions()})

    def test_a_file_over_the_limit_is_refused(self):
        self.workspace()
        with mock.patch.object(server, "MAX_RESUME", 100), self.assertRaises(ValueError) as caught:
            self.read(text=MESSY)
        self.assertIn("too big", str(caught.exception))

    def test_a_name_cant_put_the_file_anywhere_else(self):
        self.workspace()
        found = self.read(name="../../../etc/x/My resume.txt")
        self.assertEqual(found["read"]["file"], "My resume.txt")
        self.assertFalse((self.dir / "etc").exists())

    def test_the_demo_refuses(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaises(ValueError) as caught:
            self.read()
        self.assertIn("demo", str(caught.exception))

    def test_the_server_takes_a_resume_bigger_than_other_posts(self):
        self.workspace()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        def post(path, body):
            request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{path}", data=json.dumps(body).encode(),
                                             headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=10) as resp:
                    return resp.status, json.loads(resp.read())
            except urllib.error.HTTPError as err:
                with err:
                    return err.code, json.loads(err.read())

        padded = MESSY + "\n" * 600_000  # Blank lines read as nothing, and make the post bigger than others may be.
        body = {"name": "r.txt", "data": base64.b64encode(padded.encode()).decode(), "based_on": profile.versions()}
        status, found = post("/api/profile/import-resume", body)
        self.assertEqual(status, 200, found)
        self.assertEqual(found["read"]["text"], MESSY_MARKDOWN)
        self.assertEqual(post("/api/profile/draft", body)[0], 413)
        status, found = post("/api/profile/import-resume", {**body, "name": "old.doc"})
        self.assertEqual((status, "save it as .docx" in found["error"]), (400, True))


class InTheBrowser(Tmp):
    """In a new workspace, Work history offers to start from the resume you have, and saving what it read fills the
    section in."""

    def test_picking_a_resume_shows_what_it_read_then_saves_it(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        root = self.dir / "ws"
        workspace._make_blank(root / "profile", "Jordan Lee")
        workspace._start_setup(root)
        resume = self.write("Jordan Lee resume.txt", MESSY)
        for patcher in (mock.patch.object(store, "ROOT", root), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(store, "CONFIG_PATH", root / "profile" / "search.toml"),
                        mock.patch.object(store, "DB_PATH", root / "data" / "pyrite.db"),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        (root / "data").mkdir(exist_ok=True)
        store.connect(root / "data" / "pyrite.db").close()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#profile/history")
                page.wait_for_selector(".profile-import")
                page.set_input_files(".profile-import input[type=file]", str(resume))
                page.wait_for_selector(".profile-import-read")
                read = page.inner_text(".profile-import")
                page.click(".profile-import button:has-text('Save these')")
                page.wait_for_function("() => !document.querySelector('.profile-import')")
                # What to do next is in view, not above it where the preview was scrolled to (#529).
                page.wait_for_selector(".profile-imported")
                offer = page.evaluate("() => { const box = document.querySelector('.profile-imported').getBoundingClientRect(); "
                                      "return [box.top, window.innerHeight]; }")
                shown = page.inner_text(".profile-main")
                # A reload keeps the offer, and Import facts opens with the resume in its box (#550).
                page.reload()
                page.wait_for_selector(".profile-imported")
                page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#profile/import_facts")
                page.wait_for_selector("textarea[aria-label='A resume or letter to import']")
                boxed = page.input_value("textarea[aria-label='A resume or letter to import']")
                # Not now puts it away, past another reload.
                page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#profile/history")
                page.click(".profile-imported button:has-text('Not now')")
                page.wait_for_function("() => !document.querySelector('.profile-imported')")
                page.reload()
                page.wait_for_selector(".profile-main")
                page.wait_for_timeout(300)
                after = page.inner_text(".profile-main")
            finally:
                browser.close()
        self.assertEqual(errors, [])
        self.assertIn("Senior Software Engineer", boxed)
        self.assertNotIn("Draft fact lines from this resume", after)
        self.assertIn("What Pyrite read from Jordan Lee resume.txt", read)
        self.assertIn("Senior Software Engineer", read)
        self.assertIn("Senior Software Engineer\n\nSpringfield, IL · (555) 010-0199", read)  # Headline and contact line, each its own.
        self.assertIn("What changes in your files: resume.md, facts.md, cover-letter.md", read)
        self.assertEqual(profile.read("resume"), MESSY_MARKDOWN)
        self.assertIn("Initech", profile.read("facts"))
        self.assertNotIn("Start with your resume", shown)
        self.assertIn("Draft fact lines from this resume", shown)
        self.assertTrue(0 <= offer[0] < offer[1], offer)


if __name__ == "__main__":
    unittest.main()
