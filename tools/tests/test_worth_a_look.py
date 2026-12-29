"""What a draft says that its own facts don't back, shown under Worth a look beside the line it rests on: a claim a fact
limits, as "has not sat the exam" does (#870), one your facts list as unsupported, said in other words (#869), or one your
record gives another employer (#751). None blocks a draft or starts another Claude call, so each table has true lines that
mustn't warn: a warning nobody can act on is noise."""
import unittest
from unittest import mock

from support import CFG, LETTER, RESUME, SOURCES

import test_title_corpus as corpus
from pyrite import allowed, checks, drafts

LIMITED = "may say more than you did"
NEVER = "may claim what you've ruled out"
ELSEWHERE = "may credit the wrong employer"
OTHER_ROLE = "may put a line under the wrong role"
USED = "may say you've used"


class Warned(unittest.TestCase):
    """A draft with one line added, and the warnings of one kind it gains."""

    said = ""

    def warned(self, line, facts=(), kinds=("resume", "letter", "answer")):
        """The warnings of this kind, the same in every kind of draft."""
        found = []
        for kind in kinds:
            errors, warnings = corpus.draft_result(kind, f"- {line}" if kind == "resume" else line, facts)
            self.assertFalse([error for error in errors if self.said in error])
            found.append([warning.split(" ", 1)[1].removeprefix("letter ") for warning in warnings
                          if self.said in warning and line[:30] in warning])
        self.assertTrue(all(one == found[0] for one in found), found)
        return found[0]

    def held_to(self, line, fact, facts, **kw):
        """The line warns once, quoting itself and the line it's held to."""
        found = self.warned(line, facts, **kw)
        self.assertEqual(len(found), 1, found)
        self.assertIn(repr(line), found[0])
        self.assertIn(repr(fact), found[0])
        return found[0]


class FactsWithALimit(Warned):
    """#870: a fact that says you didn't do something approves no line that says you did."""

    said = LIMITED
    PMP = "Studied for the PMP, but has not sat the exam"
    MODULE = "Built the palletizer's vision module as a prototype only, never released to a customer"
    DEVOPS = "Used Azure DevOps; someone else administered it"

    CLAIMED = (
        ("Holds the PMP.", PMP),
        ("Passed the PMP in 2021.", PMP),
        ("Certifications: PMP.", PMP),
        ("Shipped the palletizer's vision module to customers.", MODULE),
        ("Released the vision module of the palletizer.", MODULE),
        ("Administered Azure DevOps for the plant.", DEVOPS),
        ("I administered Azure DevOps.", DEVOPS),
        ("I used and administered Azure DevOps.", DEVOPS),
        ("Ran Kubernetes in production.", "Set up a Kubernetes test cluster, never in production"),
        ("Led the Terraform rollout.", "Helped plan the Terraform rollout, which I didn't lead"),
        ("Skills: Kubernetes, Python.", "Kubernetes (coursework only)"),
        ("Took a gauge-reading system to production.", "Tested a gauge-reading system but never took it to production"),
        ("Certified in Zephyr.", "Zephyr course completed. Not certified in it"),
        ("Ran the Jenkins servers.", "Used Buildkite, not Jenkins"),
    )
    TRUE = (
        # It says what the fact does.
        ("Studied for the PMP.", PMP),
        ("Built the palletizer's vision module as a prototype.", MODULE),
        ("Used Azure DevOps for release tracking.", DEVOPS),
        ("I used Azure DevOps.", DEVOPS),
        ("I have used Azure DevOps.", DEVOPS),
        ("At the plant I used Azure DevOps.", DEVOPS),
        # It carries the limit itself.
        ("Studied for the PMP but has not sat it.", PMP),
        ("Released the palletizer's vision module as a prototype only.", MODULE),
        ("Managed releases in Azure DevOps, which someone else administered.", DEVOPS),
        # The limit is on something else in the fact, or on none of it.
        ("Shipped the Kestrel gripper.", "Built the Kestrel gripper; the Osprey arm never left the lab"),
        ("Owned the Jenkins servers.", "Ran the Jenkins servers, not only the jobs on them"),
        ("Administered Jira for the plant.", "Kept Jira running for the plant; the only other administrator was a director"),
        ("Launched the Kestrel gripper.", "Launched the Kestrel gripper (the launch date isn't on record yet)"),
        ("Launched the Kestrel gripper.", "Kestrel gripper program: which plants took it aren't on record"),
        ("Shipped the Quillon viewer.", "Built the Quillon viewer, which gives read-only reports"),
        ("Served as Staff Engineer for the robot fleet.", "Staff Engineer, not Principal Engineer"),
        ("Ran the Buildkite servers.", "Used Buildkite, not Jenkins"),
        # One ordinary word in common is no claim of the fact.
        ("Released the drive tests on every merge.", MODULE),
    )

    def test_a_claim_its_fact_limits_warns_beside_the_fact(self):
        for line, fact in self.CLAIMED:
            with self.subTest(line):
                self.held_to(line, fact, (f"- {fact}",))

    def test_a_line_that_says_what_the_fact_does_has_none(self):
        for line, fact in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.warned(line, (f"- {fact}",)), [])

    def test_another_fact_that_says_so_plainly_is_enough(self):
        for line, limited, plain in (
                ("Tracked releases in Azure DevOps.", self.DEVOPS, "Used Azure DevOps for release tracking"),
                ("Holds the PMP.", self.PMP, "PMP, 2024")):
            with self.subTest(line):
                self.assertEqual(len(self.warned(line, (f"- {limited}",))), 1)
                self.assertEqual(self.warned(line, (f"- {limited}", f"- {plain}")), [])

    def test_an_approved_term_is_no_fact(self):
        """approved-terms.txt says a word may be used, not that it was done."""
        text = checks._source_text
        with mock.patch.object(checks, "_source_text", side_effect=lambda rel: text(rel) + ("PMP\n" if rel.endswith(".txt") else "")):
            self.held_to("Holds the PMP.", self.PMP, (f"- {self.PMP}", "PMP"))

    def test_each_line_warns_once(self):
        facts = (f"- {self.PMP}", f"- {self.DEVOPS}")
        self.assertEqual(len(self.warned("Holds the PMP and administered Azure DevOps for the PMP.", facts)), 1)

    def test_the_job_applied_to_is_no_claim(self):
        """A letter names the role it's for, whatever words that shares with a limited fact."""
        fact = "- Never a Principal Robotics Software Engineer at a robotics startup"
        self.assertEqual([w for w in corpus.draft_result("letter", "I am applying for the role.", (fact,))[1] if LIMITED in w], [])


class UnsupportedInOtherWords(Warned):
    """#869: a line under "Unsupported" is read by its words in a draft, as it is in Claude's advice about a stretch."""

    said = NEVER
    PEOPLE = "People management or hiring"

    CLAIMED = (
        ("Managed two firmware managers and owned the group's hiring.", PEOPLE),
        ("Was the hiring manager for six roles.", PEOPLE),
        ("Sat on the hiring panel for the controls group.", PEOPLE),
        ("Interviewed new hires for the robot group.", PEOPLE),
        ("Brought in 12 new hires for the robot group.", PEOPLE),
        ("Spoke with your hiring manager about the staff hired under me.", PEOPLE),
        ("I served as your hiring manager.", PEOPLE),
        ("Grew the group with four new hires.", PEOPLE),
        ("Landed new hires for the controls team.", PEOPLE),
        ("Built the team from new hires.", PEOPLE),
        ("Staffed the lab with new hires.", PEOPLE),
        ("Interviewed and trained new hires.", PEOPLE),
        ("Led a team of firmware engineers.", PEOPLE),
        ("Recruited for the robot group.", PEOPLE),
        ("Run daily stand-ups for the drive group.", "Experience as a manager"),
        ("I run the drive group, nightly and at weekends.", "Experience as a manager"),
        ("Runs the plant every day.", "Experience as a manager"),
        ("Never failed to manage people well.", PEOPLE),
        ("Supervised two managers.", "Managing managers"),
        ("Managed the tooling budget.", "Managing a budget (she contributed to planning; asked 2026-11-09)"),
        ("Took the drives through medical device software standards.", "Medical device software standards beyond code review"),
        ("Produced the drives at high volume in production.", "High volume production"),
        ("Tuned loops in TwinCAT.", "Beckhoff, TwinCAT"),
        ("Ran CAPA for the plant.", "Root-cause methods such as 8D or CAPA"),
    )
    TRUE = (
        ("Have not managed people, but the launch team was about that size.", PEOPLE),
        ("Has never worked in aerospace or defense.", "Aerospace work or defense customers"),
        ("Launched robots in a plant whose hiring someone else owned.", PEOPLE),
        ("Would like to manage people next.", PEOPLE),
        ("Wrote the Copilot rollout plan.", "Copilot rollout"),
        # The reader's own hiring, and people someone else hired.
        ("Dear Hiring Manager,", PEOPLE),
        ("To the Hiring Committee:", PEOPLE),
        ("Would welcome a call with your hiring manager.", PEOPLE),
        ("Looking forward to speaking with the hiring team.", PEOPLE),
        ("Glad to meet your hiring panel in person.", PEOPLE),
        ("Trained new hires on the rig.", PEOPLE),
        # Tests that run are managed by no one (#910).
        ("Built a rig with 140 automated tests, run nightly.", "Experience as a manager"),
        ("Wrote a suite that runs every night on the rig.", "Experience as a manager"),
        ("Taught new hires to solder and mentored one.", PEOPLE),
        ("Wrote the bench guide that new hires read first.", PEOPLE),
        # A note about the line, one ordinary word, and a word that only starts the same.
        ("Contributed to planning the launches.", "Managing a budget (she contributed to planning; asked 2026-11-09)"),
        ("Tested the materials of the gripper.", "Materials"),
        ("Added capability to the test bench.", "Root-cause methods such as 8D or CAPA"),
        ("Reported to a manager who managed the fleet.", "Managing managers"),
        # Its words are far apart, on two subjects.
        ("Kept the drives in production through a long week of tests in the plant, at low cost and with the volume high.",
         "High volume production"),
    )

    def warned(self, line, facts=(), kinds=("resume", "letter", "answer")):
        with mock.patch.object(checks, "unsupported_text", return_value="\n".join(facts)):
            return super().warned(line, (), kinds)

    def test_a_claim_in_other_words_warns_and_quotes_the_line(self):
        for line, listed in self.CLAIMED:
            with self.subTest(line):
                self.held_to(line, listed, (listed,))

    def test_what_it_doesnt_claim_has_none(self):
        for line, listed in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.warned(line, (listed,)), [])

    def test_what_a_pattern_blocks_is_said_once(self):
        errors, warnings = corpus.draft_result("resume", "- Led ISO 26262 safety certification.")
        self.assertTrue(any("makes an unsupported claim" in error for error in errors))
        self.assertEqual([warning for warning in warnings if NEVER in warning], [])

    def test_the_same_claim_blocks_as_advice(self):
        """The advice is held to the same reading, and what it plainly denies no longer blocks it."""
        def held(said):
            with mock.patch.object(checks, "unsupported_text", return_value=self.PEOPLE):
                return [error for error in checks.check_advice(said, CFG, SOURCES) if "lists as unsupported" in error]
        for said in ("You managed two firmware managers and owned the group's hiring.",
                     "You have not hired anyone, but you managed people on the launch.",
                     "You have not managed people, but you ran a team that size."):
            with self.subTest(said):
                self.assertTrue(held(said))
        for said in ("You have not managed people, but the launch team was about that size.",
                     "You have not managed people or hired anyone."):
            with self.subTest(said):
                self.assertEqual(held(said), [])

    def test_a_long_line_is_read_in_linear_steps(self):
        read = []
        claimed = checks._claimed
        with mock.patch.object(checks, "_claimed", side_effect=lambda text, *rest: read.append(len(text)) or claimed(text, *rest)):
            checks.unsupported_warnings(["Managed people. " * 500], self.PEOPLE, "Resume", str, [r"\bnot\b"], [])
        self.assertLess(sum(read), 2 * 500 * 20)


class TheWrongEmployer(Warned):
    """#751: a true line under an employer your record doesn't give it to is worth a look, and both are named."""

    said = ELSEWHERE
    FLEET = "Wrote motor-control firmware in C++ for a fleet of 1,400 warehouse robots."
    TEAM = "Scope: a team of 7 firmware and test engineers."

    def moved(self, line):
        """The warnings of a resume whose first bullet under Lakeshore Instruments is this line."""
        at = "| Milwaukee, WI | Aug 2012 – Jun 2017\n"
        draft = RESUME.replace(at, f"{at}- {line}\n")
        self.assertNotEqual(draft, RESUME)
        errors, warnings = checks.check_drafts({"resume.md": draft}, CFG, SOURCES, corpus.RIVERA.record,
                                               *corpus.RIVERA.resume_role)["resume.md"]
        self.assertEqual(errors, [])
        return [warning for warning in warnings if ELSEWHERE in warning]

    def test_a_moved_bullet_warns_and_names_both(self):
        bullets = [row[2:] for row in corpus.RIVERA.record.split("### Lakeshore")[0].split("### Northbridge")[1].splitlines()
                   if row.startswith("- ") and row in RESUME]
        self.assertIn(self.FLEET, bullets)
        for line in bullets:
            with self.subTest(line):
                found = self.moved(line)
                self.assertTrue(found)
                self.assertIn("Lakeshore Instruments", found[0])
                self.assertIn("Northbridge Robotics", found[0])

    CLAIMED = (
        ("At Lakeshore Instruments I led a team of 7 engineers.", TEAM),
        ("At Lakeshore Instruments I wrote motor-control firmware for 1,400 warehouse robots.", FLEET),
        ("I led a team of 7 engineers at Lakeshore Instruments.", TEAM),
        ("At Lakeshore I wrote motor-control firmware in C++ for warehouse robots.", FLEET),
        ("At Lakeshore Instruments, I led a team of 7 engineers, and at Northbridge Robotics I wrote firmware.", TEAM),
    )
    TRUE = (
        "At Northbridge Robotics I led a team of 7 engineers.",
        "At Lakeshore Instruments I wrote embedded software for industrial instruments.",
        "I led a team of 7 engineers.",
        "After Lakeshore Instruments, I led a team of 7 engineers.",
        "Before I left Lakeshore Instruments for Northbridge Robotics, I led no team of 7 engineers.",
        "At Lakeshore Instruments I wrote embedded software, and led a team of 7 engineers at Northbridge Robotics.",
        "I led a team of 7 engineers at Northbridge Robotics, after five years at Lakeshore Instruments.",
        "At Lakeshore Instruments I wrote firmware in 7 languages.",
        "At Lakeshore Instruments I worked from 2012 to 2017.",
    )

    def test_a_letter_that_moves_one_warns_and_names_both(self):
        for line, held in self.CLAIMED:
            with self.subTest(line):
                found = self.warned(line, kinds=("letter", "answer"))
                self.assertEqual(len(found), 1, found)
                self.assertIn(repr(held), found[0])
                self.assertIn("Lakeshore Instruments", found[0])
                self.assertIn("under Northbridge Robotics", found[0])

    def test_a_line_that_moves_nothing_has_none(self):
        for line in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.warned(line, kinds=("letter",)), [])

    def test_what_your_facts_give_that_employer_is_its_own(self):
        line = "At Lakeshore Instruments I led a team of 7 engineers."
        for fact in ("- Led a team of 7 engineers at Lakeshore Instruments", "## Lakeshore Instruments\n- Led a team of 7 engineers"):
            with self.subTest(fact):
                self.assertEqual(self.warned(line, (fact,), kinds=("letter",)), [])

    def test_two_stints_at_one_employer_are_one(self):
        record = corpus.RIVERA.record.replace("### Lakeshore Instruments", "### Northbridge Robotics, Inc.")
        found = checks.employer_warnings(["### Northbridge Robotics, Inc. | Aug 2012 – Jun 2017", f"- {self.FLEET}"], record, "", "", "Resume", str)
        self.assertEqual(found, [])

    def test_a_cited_fact_that_names_another_employer_is_compared(self):
        bank = "- Managed a team of 7 at Northbridge Robotics, 2020 to 2023 {#team}"
        record = "### Northbridge Robotics | 2017 – 2026\n### Lakeshore Instruments | 2012 – 2017\n"
        found = checks.employer_warnings(["At Lakeshore Instruments I managed people [#team]."], record, "", bank, "Letter", str)
        self.assertEqual(len(found), 1, found)
        self.assertIn("under Northbridge Robotics", found[0])
        self.assertEqual(checks.employer_warnings(["At Northbridge Robotics I managed people [#team]."], record, "", bank, "Letter", str), [])

    def test_a_long_draft_reads_each_sentence_once(self):
        rows, read = ["At Lakeshore Instruments I led a team of 7 engineers. " * 200], []
        checks.employer_warnings(rows, corpus.RIVERA.record, SOURCES, "", "Letter", lambda text: read.append(text) or text)
        self.assertEqual(len(read), 200)


class TheWrongRole(unittest.TestCase):
    """#910: a bullet your record gives one role, under another at the same employer, is worth a look, and both are named."""
    MANAGER, SENIOR, PRINCIPAL = "Firmware Engineering Manager", "Senior Firmware Engineer", "Principal Firmware Engineer"
    # A line, the role a draft puts it under, and the record's line and role it is.
    MOVED = (
        ("Cut motion-controller boot time from 42 s to 9 s.", PRINCIPAL, "Cut motion-controller boot time from 42 s to 9 s.", SENIOR),
        ("Built a hardware-in-the-loop bench with 212 automated tests.", SENIOR,
         "Built a hardware-in-the-loop bench with 212 automated tests, run on every merge.", MANAGER),
        ("Led a team of 7 firmware and test engineers.", PRINCIPAL, "Scope: a team of 7 firmware and test engineers.", MANAGER),
        ("Built a simulation of drive, battery and wheel slip.", MANAGER,
         "Built a simulation of drive, battery and wheel slip, compared against 60 logged runs.", PRINCIPAL),
    )
    STAYS = (
        ("Cut motion-controller boot time from 42 s to 9 s.", SENIOR),
        ("Reviewed motor drivers for the launch robots.", MANAGER),
        ("Reviewed firmware and test plans.", PRINCIPAL),
        ("Worked with 3 vendors on test rigs.", SENIOR),  # A small count is anyone's.
        ("Measured review time over 6 weeks and cut settling time on the test rig.", PRINCIPAL),
    )

    def found(self, line, role, sources=SOURCES, record=corpus.RIVERA.record):
        """The warnings of a resume with this line first under that role."""
        rows = [row for row in RESUME.split("\n") if row.strip("- ") != line]
        at = next(i for i, row in enumerate(rows) if row.startswith(f"#### {role}"))
        draft = "\n".join([*rows[:at + 1], f"- {line}", *rows[at + 1:]])
        errors, warnings = checks.check_drafts({"resume.md": draft}, CFG, sources, record, *corpus.RIVERA.resume_role)["resume.md"]
        self.assertEqual(errors, [])
        return [warning for warning in warnings if OTHER_ROLE in warning]

    def test_a_moved_bullet_warns_and_names_both(self):
        for line, role, said, whose in self.MOVED:
            with self.subTest(line):
                found = self.found(line, role)
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"{OTHER_ROLE}, {role}, in {line!r}, but your sources say {said!r} under {whose}.", found[0])

    def test_a_line_where_the_record_has_it_or_of_no_role_has_none(self):
        for line, role in self.STAYS:
            with self.subTest(line):
                self.assertEqual(self.found(line, role), [])

    def test_what_a_source_gives_that_role_is_its_own(self):
        line = "Cut motion-controller boot time from 42 s to 9 s."
        for fact in (f"- As {self.PRINCIPAL}, cut motion-controller boot time from 42 s to 9 s",
                     f"## {self.PRINCIPAL}\n- Cut motion-controller boot time from 42 s to 9 s"):
            with self.subTest(fact):
                self.assertEqual(self.found(line, self.PRINCIPAL, f"{SOURCES}\n{fact}"), [])

    def test_a_line_the_record_has_under_both_is_eithers(self):
        line = "Cut motion-controller boot time from 42 s to 9 s."
        rows = corpus.RIVERA.record.split("\n")
        at = next(i for i, row in enumerate(rows) if row.startswith(f"#### {self.PRINCIPAL}"))
        both = "\n".join([*rows[:at + 1], f"- {line}", *rows[at + 1:]])
        self.assertEqual(self.found(line, self.PRINCIPAL, record=both), [])

    def test_only_a_bullet_under_a_role_is_judged(self):
        line = "- Cut motion-controller boot time from 42 s to 9 s."
        for rows in ([line], ["## Projects", line], ["### Northbridge Robotics | Jun 2017 – Oct 2026", line],
                     ["### Northbridge Robotics", "#### Principal Firmware Engineer | Madison, WI", "## Projects", line]):
            with self.subTest(rows):
                self.assertEqual(checks.role_warnings(rows, corpus.RIVERA.record, "", "Resume", str), [])


class TheEmployersOwnProduct(unittest.TestCase):
    """#751: a letter that says you've used what the employer makes, which your sources never name."""

    def found(self, line, sources=SOURCES):
        letter = LETTER.replace(corpus.CLOSING, f"{line} {corpus.CLOSING}")
        self.assertNotEqual(letter, LETTER)
        errors, warnings = checks.check_drafts({"cover-letter.md": letter}, CFG, sources, corpus.RIVERA.record,
                                               *corpus.RIVERA.letter_role)["cover-letter.md"]
        self.assertEqual(errors, [])
        return [warning for warning in warnings if USED in warning]

    def test_using_it_warns(self):
        name = corpus.RIVERA.letter_role[0]
        for line in (f"I have used {name} for two years.", f"I've run {name} in a plant.", f"I use {name} arms every day.",
                     f"I have often worked with {name}."):
            with self.subTest(line):
                self.assertEqual(len(self.found(line)), 1)
                self.assertEqual(self.found(line, f"{SOURCES}\n- Ran {name} arms on a line\n"), [])

    def test_wanting_the_job_has_none(self):
        name = corpus.RIVERA.letter_role[0]
        for line in (f"I would like to work at {name}.", f"I want to use what I know at {name}.", f"I want to run tests for {name}.",
                     f"I use Python, which {name} asks for.", f"I have not used {name} arms."):
            with self.subTest(line):
                self.assertEqual(self.found(line), [])


class EveryNewWarning(unittest.TestCase):
    """What holds for them all."""

    def test_the_example_drafts_gain_none(self):
        for name, text, role in (("resume.md", RESUME, corpus.RIVERA.resume_role), ("cover-letter.md", LETTER, corpus.LETTER_ROLE)):
            with self.subTest(name):
                self.assertEqual(checks.check_drafts({name: text}, CFG, SOURCES, corpus.RIVERA.record, *role)[name][1], [])

    def warnings(self):
        yield from self.against()
        with mock.patch.object(checks, "unsupported_text", return_value="Managing managers"):
            yield corpus.draft_result("resume", "- Supervised two managers.")[1][0]

    def against(self):
        yield corpus.draft_result("resume", "- Holds the PMP.", (f"- {FactsWithALimit.PMP}",))[1][0]
        yield corpus.draft_result("letter", TheWrongEmployer.CLAIMED[0][0])[1][0]

    def test_none_starts_another_claude_call(self):
        for warning in self.warnings():
            with self.subTest(warning):
                self.assertEqual(checks.polish_requests({"warnings": [warning], "overlap": None}), [])

    def test_a_line_your_record_goes_against_is_never_offered_as_a_fact(self):
        """One that only shares words with a line under Unsupported isn't among them (test_job_panel)."""
        for warning in self.against():
            with self.subTest(warning):
                line = drafts.RECORD_SAYS.search(warning)["quote"][1:-1]
                self.assertEqual(drafts._contradicted(f"- {line}", [warning]), warning)

    def test_allowing_a_short_line_holds_for_the_one_draft(self):
        """The fact it's held to is quoted too, which doesn't make "Holds the PMP." a line long enough for every draft."""
        self.assertFalse(allowed.quotes_line(next(self.warnings())))


if __name__ == "__main__":
    unittest.main()
