"""Two gaps the probe found, closed by decision (#78): a job title put together from words the sources use, and the
company being applied to approving its own name as a skill. docs/assay.md records the decisions."""
import functools
import re
import tomllib
import unittest
import unittest.mock as mock
from collections.abc import Callable

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES, assert_linear

from pyrite import checks, findings, store

MASTER = (store.ROOT / CFG["guard"]["heading_source"]).read_text(encoding="utf-8")


def resume_check(line, company="Acme", title="Principal Engineer", cfg=CFG, sources=SOURCES, record=None):
    return checks.check_text(RESUME + f"\n{line}\n", "resume", cfg, sources, company, title, record=record)


def letter_check(text, company=LETTER_ROLE[0], title=LETTER_ROLE[1]):
    return checks.check_text(text, "letter", CFG, SOURCES, company, title)


OPENING = "I am applying for the Principal Robotics Software Engineer role at Acme Robotics."
MIDDLE = "At Northbridge Robotics I wrote motor-control firmware"
CLOSING = "I would welcome a conversation about the role."


class Titles(unittest.TestCase):
    """A title is a claim of its own. Each word of "Senior Principal Firmware Engineer" is in the sources, but the
    candidate never held it. A title-shaped phrase has to be one the record holds, or that one with words left out."""

    INVENTED = (
        "= Senior Principal Firmware Engineer | Motor Control",
        "- Promoted to Senior Principal Firmware Engineer.",
        "- promoted to senior principal firmware engineer.",
        "- Certified Firmware Engineer.",
        "- Senior Firmware Engineering Manager for the robot fleet.",
        "- Director of Firmware for the robot fleet.",
        "- As Staff Firmware Engineers, we shipped 3 robot launches.",
        "**Senior Principal Firmware Engineer** | Madison, WI | Present",
        # Found by an adversarial pass over the first version of the check.
        "- Senior principal firmware engineer with motor-control experience.",
        "- Served as senior principal firmware engineer.",
        "- Promoted from senior firmware engineer to staff firmware engineer.",
        "- Served as Senior Principal Firmware Engineer's lead.",
        "- Served as Senior Principal Firmware Engineer’s lead.",
        "- Sr. Principal Firmware Engineer for the robot fleet.",
        "- Senior/Principal Firmware Engineer for the robot fleet.",
        "- Senior Principal-Firmware-Engineer for the robot fleet.",
        "- Founder of the motor-control practice, as Firmware Founder.",
    )

    def test_a_title_the_record_never_held_blocks_a_resume(self):
        for line in self.INVENTED:
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("title" in error.lower() for error in errors), errors)

    def test_the_target_role_is_no_title_held_on_a_resume_body(self):
        # The job's own title may head a resume, as what it's applying for. In a bullet it's a claim of having held it.
        title = "Principal Robotics Software Engineer"
        for line in ("- As Principal Robotics Software Engineer at Northbridge Robotics, built a simulation.",
                     "- Senior Principal Robotics Software Engineer at Northbridge Robotics."):
            with self.subTest(line):
                self.assertTrue(resume_check(line, title=title)[0])
        self.assertTrue(resume_check("- Served as Senior Principal Engineer.")[0])

    def test_a_title_others_hold_in_the_sources_is_not_yours(self):
        sources = SOURCES + "\n- Reported to the VP of Engineering and the Director of Robotics.\n"
        for line in ("- VP of Engineering at Northbridge Robotics.", "= Director of Robotics | Motor Control"):
            with self.subTest(line):
                self.assertTrue(resume_check(line, sources=sources)[0])

    def test_a_target_title_with_a_comma_may_head_a_resume(self):
        title = "Staff Engineer, Robotics"
        self.assertEqual(resume_check("= Staff Engineer, Robotics | Motor Control", title=title)[0], [])
        self.assertEqual(resume_check("= Staff Engineer | Motor Control", title=title)[0], [])

    def test_a_headline_title_that_is_not_text_is_ignored(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "headline_titles": 5}}
        self.assertTrue(resume_check("= Robotics Software Engineer | Motor Control", cfg=cfg)[0])

    def test_a_headline_title_given_as_one_string_still_counts(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "headline_titles": "Robotics Software Engineer"}}
        self.assertEqual(resume_check("= Robotics Software Engineer | Motor Control", cfg=cfg)[0], [])

    def test_the_error_names_the_title(self):
        errors, _ = resume_check("- Promoted to Senior Principal Firmware Engineer.")
        self.assertTrue(any("Senior Principal Firmware Engineer" in error for error in errors), errors)

    def test_the_error_quotes_the_title_as_written(self):
        for line, written in (("- Staff-level firmware engineer for the fleet.", "Staff-level firmware engineer"),
                              ("- Sr. Principal Firmware Engineer for the fleet.", "Sr. Principal Firmware Engineer")):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any(repr(written) in error for error in errors), errors)

    def test_a_title_on_record_or_shortened_passes(self):
        for line in (
            "= Firmware Engineering Manager | Motor Control and Launches",
            "= Principal Engineer | AI-Assisted Development",
            "= Senior Engineer | Motor Control",
            "- As Principal Firmware Engineer, built a simulation of drive, battery and wheel slip.",
            "- Principal firmware engineer and former engineering manager.",
            "- Firmware Engineering Manager for a team of 7.",
            "- Principal Firmware Engineer and Firmware Engineering Manager at Northbridge Robotics.",
            "= Firmware Engineering Manager and Principal Firmware Engineer | Motor Control",
            "- Hired 4 Test Engineers.",
            "- Led a team of 7 Firmware and Test Engineers.",
            "- Mentored 4 Senior Engineers.",
            "- Hired senior engineers and staff engineers.",
            "- Cut Lead Time on the test rig.",
            "- Built the Battery Manager module for the drive simulation.",
            "- Promoted to lead the firmware team.",
            "- Software Lead on 3 robot launches.",
        ):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])

    def test_a_title_the_facts_state_in_prose_is_on_record(self):
        line = "- Acting Firmware Director during the reorganization."
        self.assertTrue(resume_check(line)[0])
        sources = SOURCES + "\n- Served as Acting Firmware Director during the reorganization.\n"
        self.assertEqual(resume_check(line, sources=sources)[0], [])

    def test_a_title_the_sources_give_someone_else_is_not_yours(self):
        # Only a role heading, the headline, or a title the sources claim for the candidate counts as held (#283).
        for fact, line in (
            ("- Hired 4 engineers; 2 promoted to Staff Engineer.", "- Promoted to Staff Engineer at Northbridge Robotics."),
            ("- Reported to VP of Engineering.", "- VP of Engineering at Northbridge Robotics."),
            ("- Mentored by Distinguished Engineer Avery Lin.", "- Distinguished Engineer at Northbridge Robotics."),
            ("- Interviewed candidates for Staff Engineer roles.", "- Staff Engineer at Northbridge Robotics."),
            ("- Worked with Chief Robotics Officer Avery Lin on 3 robot launches.", "- Chief Robotics Officer for 3 robot launches."),
            # Found in review of the first version.
            ("- VP of Engineering approved the bench.", "- VP of Engineering for the robot fleet."),
            ("- Worked with the firmware team as well as VP of Engineering Lin.", "- VP of Engineering for the robot fleet."),
            ("- Promoted 2 engineers to Staff Engineer.", "- Staff Engineer for the robot fleet."),
            ("- My manager, VP of Engineering, approved the bench.", "- VP of Engineering for the robot fleet."),
        ):
            with self.subTest(line):
                errors, _ = resume_check(line, sources=SOURCES + f"\n{fact}\n")
                self.assertTrue(any("title your record doesn't hold" in error for error in errors), errors)

    def test_a_title_the_sources_claim_for_the_candidate_is_held(self):
        for fact, line in (
            ("- Promoted to Staff Engineer at Northbridge Robotics.", "- Staff Engineer for the robot fleet."),
            ("- I was promoted to Staff Engineer.", "- Promoted to Staff Engineer."),
            ("- Joined as Staff Engineer and later became Engineering Director.", "- Engineering Director for the robot fleet."),
            ("- Formerly Staff Engineer on the robot fleet.", "- Staff Engineer on the robot fleet."),
            ("- Shipped 3 robot launches. Staff Engineer on each.", "- Staff Engineer on 3 robot launches."),
            ("- Staff engineer focused on motor control.", "- Staff Engineer for the robot fleet."),
            ("- **Northbridge Robotics,** Staff Engineer, Madison, WI, 2017 – 2020", "- Staff Engineer for the robot fleet."),
            # Said of someone else, a draft may still say it as the sources do.
            ("- Hired 4 engineers; 2 promoted to Staff Engineer.", "- Hired 4 engineers; 2 promoted to Staff Engineer."),
            ("- Reported to VP of Engineering.", "- Reported to VP of Engineering."),
        ):
            with self.subTest(line):
                self.assertEqual(resume_check(line, sources=SOURCES + f"\n{fact}\n")[0], [])

    def test_the_heading_source_counts_when_it_is_not_an_approved_source(self):
        line = "- As Lead Firmware Engineer, ran the bench."
        record = "### Northbridge Robotics | Jun 2017 – Oct 2026\n#### Lead Firmware Engineer | Madison, WI | 2017 – 2018\n"
        self.assertTrue(resume_check(line)[0])
        self.assertEqual(resume_check(line, record=record)[0], [])

    def test_a_headline_title_you_approve_passes_only_on_the_headline(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "headline_titles": ["Robotics Software Engineer"]}}
        headline = "= Robotics Software Engineer | Motor Control"
        self.assertTrue(resume_check(headline)[0])
        self.assertEqual(resume_check(headline, cfg=cfg)[0], [])
        self.assertTrue(resume_check("- Robotics Software Engineer for the fleet.", cfg=cfg)[0],
                        "approving a headline title doesn't make it a role held")

    def test_the_target_role_stays_set_aside(self):
        # The job's own title from the board is the one title a draft may name without a source, as before.
        self.assertEqual(resume_check("= Principal Robotics Software Engineer | Motor Control",
                                      title="Principal Robotics Software Engineer")[0], [])
        self.assertEqual(letter_check(LETTER)[0], [])

    def test_a_letter_claiming_an_invented_title_is_blocked(self):
        letter = LETTER.replace(OPENING, f"{OPENING} I was promoted to Senior Principal Firmware Engineer.")
        self.assertNotEqual(letter, LETTER)
        errors, _ = letter_check(letter)
        self.assertTrue(any("Senior Principal Firmware Engineer" in error for error in errors), errors)

    def test_a_level_after_a_title_is_part_of_it(self):
        # "Principal Firmware Engineer III" claims a level the record doesn't hold (#286).
        letter = LETTER.replace(OPENING, f"{OPENING} I was Principal Firmware Engineer III at Northbridge Robotics.")
        self.assertNotEqual(letter, LETTER)
        errors, _ = letter_check(letter)
        self.assertTrue(any("'Principal Firmware Engineer III'" in error for error in errors), errors)
        for line in ("- Principal Firmware Engineer II at Northbridge Robotics.", "- Served as senior firmware engineer IV."):
            with self.subTest(line):
                self.assertTrue(resume_check(line)[0])
        # The posting's own title, levels and all, may be named in a letter, and a pronoun after a title isn't a level.
        self.assertEqual(letter_check(LETTER.replace(OPENING, "I am applying for the Principal Robotics Software Engineer II role."),
                                      title="Principal Robotics Software Engineer II")[0], [])
        self.assertEqual(resume_check("- As Senior Firmware Engineer I wrote motor-control firmware.")[0], [])

    def test_a_letter_may_name_the_reader_or_their_people(self):
        for extra in ("Your Staff Engineers would gain a bench like this.", "Their Firmware Directors asked for it."):
            with self.subTest(extra):
                letter = LETTER.replace(CLOSING, f"{extra} {CLOSING}")
                self.assertEqual(letter_check(letter)[0], [])
        self.assertIn("Dear Hiring Manager,", LETTER)

    def test_a_letter_may_greet_a_reader_by_title(self):
        for greeting in ("Dear Head of Engineering,", "To the Director of Robotics Software,", "Dear Engineering Hiring Manager,"):
            with self.subTest(greeting):
                self.assertEqual(letter_check(LETTER.replace("Dear Hiring Manager,", greeting))[0], [])

    def test_a_heading_is_held_to_the_titles_on_record(self):
        # A heading prints as large as a role does, so a title in it is a claim. Only the name line, and a resume's
        # role headings, which are compared with the record whole, are left out of the title check (#282).
        for heading in ("## Senior Principal Firmware Engineer", "# Senior Principal Firmware Engineer",
                        "##### Senior Principal Firmware Engineer", "## Director of Firmware, 2020 – 2023"):
            with self.subTest(heading):
                errors, _ = resume_check(heading)
                self.assertTrue(any("title your record doesn't hold" in error for error in errors), errors)
                errors, _ = letter_check(LETTER.rstrip() + f"\n\n{heading}\n")
                self.assertTrue(any("title your record doesn't hold" in error for error in errors), errors)
        for heading in ("## Principal Firmware Engineer", "## Experience"):
            with self.subTest(heading):
                self.assertEqual(resume_check(heading)[0], [])
        self.assertEqual(letter_check(LETTER.rstrip() + "\n\n## Re: Principal Robotics Software Engineer\n")[0], [])

def title_errors_of(errors):
    return [error for error in errors if "title your record doesn't hold" in error]


def letter_titles(sentence, sources=SOURCES):
    letter = LETTER.replace(CLOSING, f"{sentence} {CLOSING}")
    assert letter != LETTER
    errors, _ = checks.check_text(letter, "letter", CFG, sources, *LETTER_ROLE)
    return title_errors_of(errors)


def answer_titles(text, sources=SOURCES):
    errors, _ = checks.check_text(text, "answer", CFG, sources, "Acme", "Staff Firmware Engineer")
    return title_errors_of(errors)


class AnotherNumber(unittest.TestCase):
    """A short form on record in the singular may be written in the plural, and the other way, and nothing else may that
    couldn't before (#860)."""

    # (a fact on record, a line of a draft, the term it's blocked for or "")
    CASES = (
        ("Programmed a PLC for 3 lines", "- Programmed PLCs for three lines.", ""),
        ("Programmed PLCs for 3 lines", "- Programmed the PLC for three lines.", ""),
        ("Wrote PLC-based controls", "- Wrote the PLCs behind the controls.", ""),
        ("Wired an HMI and a PLC", "- Wired HMI/PLCs for three lines.", ""),
        ("Wrote firmware", "- Programmed PLCs for three lines.", "PLCs"),
        ("Wrote firmware", "- Programmed a PLC for three lines.", "PLC"),
        ("Programmed a PLC for 3 lines", "- Programmed PACs for three lines.", "PACs"),
        ("Programmed a PLC for 3 lines", "- Programmed PLCs-DCS for three lines.", "PLCs-DCS"),
        # The same letters in capitals are another name, and so may a plain word's other form be.
        ("Wrote software for a GP", "- Wrote software for GPS.", "GPS"),
        ("Mounted GPS on 3 robots", "- Wrote software for a GP.", "GP"),
        ("Ran each robot on a rail", "- Wrote the tools in Rails.", "Rails"),
        ("Sized the springs", "- Wrote the tools in Spring.", "Spring"),
        # A plural of a title may claim it.
        ("Reported to the VP of Engineering", "- One of two VPs of Engineering.", "VPs"),
        ("Worked with the TPM", "- One of two TPMs on the launch.", "TPMs"),
        ("Fitted a window sensor", "- Wrote the tools for Windows.", "Windows"),
        # Held as a thing used: made or worked on, "-based", before a part of one, or an item under skills.
        ("Designed, built and debugged four-layer PCBs", "- Laid out the PCB for the drive.", ""),
        ("Wrote a Python API for 3 teams", "- Wrote APIs for three teams.", ""),
        ("Wrote PLC ladder logic", "- Programmed PLCs for three lines.", ""),
        ("Moved GPU-batched runs to the bench", "- Ran the bench on GPUs.", ""),
        ("Skills: C++, PLC, HMI", "- Programmed PLCs for three lines.", ""),
        ("**Controls and tools:** motor control, PLC (ladder logic), HMI", "- Wired HMIs for three lines.", ""),
        # Named, but not as a thing used, so only in the number on record, as before #860.
        ("Moved the line off its PLC", "- Programmed PLCs for three lines.", "PLCs"),
        ("Never programmed a PLC", "- Programmed PLCs for three lines.", "PLCs"),
    )
    # A person, a title or a licence, whatever its letters: a list of them is never whole.
    PEOPLE = (
        ("Reported to the PE", "PEs"), ("Worked with a PMP and a CPA", "PMPs"), ("Worked with a PMP and a CPA", "CPAs"),
        ("Rode with an EMT", "EMTs"), ("Worked beside the LPN on nights", "LPNs"), ("Holds an MBA", "MBAs"),
        ("Asked the DBA for a copy", "DBAs"), ("Wrote the guide with an SME", "SMEs"), ("Took notes for the CSM", "CSMs"),
        ("Supported the AE on 9 accounts", "AEs"), ("Handed leads to an SDR", "SDRs"), ("Passed on calls to a BDR", "BDRs"),
        ("Shadowed the CNA on the ward", "CNAs"), ("Certified CISSP", "CISSPs"), ("PE license, Wisconsin", "PEs"),
        ("Trained 4 CNAs", "CNA"), ("Led and hired SDRs", "SDR"), ("Built tools the QAE used", "QAEs"),
        ("Wrote CISSP exam questions", "CISSPs"), ("Built the BDR team", "BDRs"), ("Built reports for the BDR", "BDRs"),
        ("Wired the bench and the CPE signed it", "CPEs"), ("Wired the PLC and the CPE signed it", "CPEs"),
        ("Wrote notes CPE reviewers used", "CPEs"), ("Designed drives with the CPE", "CPEs"),
        ("Certifications: CISSP, CCNA", "CISSPs"), ("Skills: PMP, PLC", "PMPs"), ("Skills: licensed CPE", "CPEs"),
        ("Assembled 3 CPEs for the review", "CPE"),
    )

    def blocked(self, line, sources, cfg=CFG):
        errors, _ = resume_check(line, sources=sources, cfg=cfg)
        return ", ".join(error.split(": ", 1)[1].split(".")[0] for error in errors if "names terms not in your approved" in error)

    def test_a_term_on_record_in_either_number(self):
        for fact, line, term in self.CASES:
            with self.subTest(line, fact=fact):
                self.assertEqual(self.blocked(line, f"{SOURCES}\n- {fact}\n"), term)

    def test_a_person_a_title_or_a_licence_never_passes_in_another_number(self):
        for fact, term in self.PEOPLE:
            line = f"- One of two {term} on the conveyor project." if term.endswith("s") else f"- The {term} on the conveyor project."
            with self.subTest(fact, line=line):
                self.assertEqual(self.blocked(line, f"{SOURCES}\n- {fact}\n"), term)

    def test_a_skills_section_holds_things_used(self):
        sources = f"{SOURCES}\n## Skills\nPLC, HMI\n- CNC mills\n\n## Education\nCISSP, CCNA\n"
        for line, term in (("- Programmed PLCs for three lines.", ""), ("- One of two CISSPs on the project.", "CISSPs")):
            with self.subTest(line):
                self.assertEqual(self.blocked(line, sources), term)

    def test_reading_what_is_used_takes_time_in_step_with_the_text(self):
        for part in ("Built PLC, wrote and designed a big ", "wired PLC, ", "Skills: PLC, "):
            with self.subTest(part):
                assert_linear(self, lambda n, part=part: checks._things_used.__wrapped__("- " + part * n), 2000)

    def test_what_asks_for_approval_agrees(self):
        # Blocked words leaves out a term that would pass now.
        with mock.patch.object(checks, "_read_sources", return_value=f"{SOURCES}\n- Programmed a PLC\n"):
            known = checks.known_terms(CFG)
        self.assertFalse(checks.still_blocked("PLCs", known))
        self.assertTrue(checks.still_blocked("DCSs", known))

    def test_the_posting_naming_the_plural_changes_nothing(self):
        for fact, blocks in (("Programmed a PLC", False), ("Wrote firmware", True)):
            errors, _ = checks.check_text("- PLCs are what I program.", "answer", CFG, f"{SOURCES}\n- {fact}\n", "Acme", "Engineer",
                                          posting="You know our PLCs well.")
            with self.subTest(fact):
                self.assertEqual(any("PLCs" in error for error in errors), blocks, errors)

    def test_one_you_said_not_to_use_or_claim_still_blocks_in_either_number(self):
        line, sources = "- Programmed PLCs for three lines.", f"{SOURCES}\n- Programmed a PLC for 3 lines\n"
        guard = CFG["guard"]
        for name, change in (("forbidden", [r"\bPLC\b"]), ("unsupported", [r"\bPLC\b"])):
            with self.subTest(name):
                cfg = {**CFG, "guard": {**guard, name: [*guard[name], *change]}}
                self.assertEqual(self.blocked(line, sources, cfg), "PLCs")
        with self.subTest("Unsupported in the facts"):
            real = checks.unsupported_text
            with mock.patch.object(checks, "unsupported_text", lambda *a: real(*a) + "\nPLC ladder logic"):
                self.assertEqual(self.blocked(line, sources), "PLCs")


class TitleOwnership(unittest.TestCase):
    """Whose title a line names. In the sources a title is the candidate's only where they claim it for them; in a
    draft a title is a claim unless the line plainly gives it to someone else."""

    def assertBlocked(self, line, sources=SOURCES):
        errors, _ = resume_check(line, sources=sources)
        self.assertTrue(title_errors_of(errors), errors)

    def assertPasses(self, line, sources=SOURCES):
        errors, _ = resume_check(line, sources=sources)
        self.assertEqual(title_errors_of(errors), [])

    def assertFlagged(self, line, sources=SOURCES):
        """Blocked, or warned about: a line that doesn't say plainly that a title is yours is shown for you to judge
        (s2-warn)."""
        errors, warnings = resume_check(line, sources=sources)
        self.assertTrue(title_errors_of(errors) or title_errors_of(warnings), (errors, warnings))

    def test_a_possessive_after_a_claim_is_a_claim(self):
        # #318: "its", "their" after "as", "became", "named" or "me" claims the title.
        sources = SOURCES + "\n- Reported to Chief Technology Officer on 3 robot launches.\n"
        self.assertTrue(letter_titles("Lakeshore Instruments named me its Chief Technology Officer.", sources))
        for line in ("- Lakeshore Instruments hired me as its Chief Technology Officer.",
                     "- Became their Chief Technology Officer.",
                     "- Named its Chief Technology Officer in 2020.",
                     "- Remained their Chief Technology Officer.",
                     "- Made me their Chief Technology Officer."):
            with self.subTest(line):
                self.assertBlocked(line, sources)
        for line in ("- Reported to their Chief Technology Officer on 3 robot launches.",
                     "- Presented the bench to its Chief Technology Officer."):
            with self.subTest(line):
                self.assertPasses(line, sources)

    def test_the_before_a_title_is_a_claim_unless_it_names_someone_else(self):
        # #318: "Also the VP of Engineering" claims it; "reported to the VP of Engineering" doesn't.
        sources = SOURCES + "\n- Reported to the VP of Engineering.\n"
        for line in ("- Also the VP of Engineering at Northbridge Robotics.",
                     "- Then the VP of Engineering, led 3 robot launches.",
                     "- Later the VP of Engineering myself.",
                     "- Reported to the VP of Engineering, later the VP of Engineering myself.",
                     "- The VP of Engineering for 3 robot launches.",
                     "- Was, in 2020, the VP of Engineering.",
                     "- Rose to the VP of Engineering role.",
                     "- Moved up to the VP of Engineering role in 2020.",
                     "- Remained the VP of Engineering until 2026."):
            with self.subTest(line):
                self.assertBlocked(line, sources)
        for line in ("- Reported to the VP of Engineering.",
                     "- Reported to VP of Engineering.",
                     "- Worked with the VP of Engineering on 3 robot launches.",
                     "- The VP of Engineering approved the bench.",
                     "- Built the bench for the VP of Engineering."):
            with self.subTest(line):
                self.assertPasses(line, sources)

    def test_copying_the_words_before_someone_elses_title_approves_nothing(self):
        # #319: three words of the source's context are no proof the draft gives the title to someone else.
        sources = SOURCES + "\n- Hired 4 engineers; 2 promoted to Staff Engineer.\n"
        for line in ("- One of 2 promoted to Staff Engineer.",
                     "- Among the 2 promoted to Staff Engineer.",
                     "- Of 4 engineers, 2 promoted to Staff Engineer, me included.",
                     "- Hired 4 engineers; 2 promoted to Staff Engineer; me included.",
                     "- Hired 4 engineers; 2 promoted to Staff Engineer, and I was one.",
                     "- Hired 4 engineers; 2 promoted to Staff Engineer, then I followed.",
                     "- 2 of us promoted to Staff Engineer.",
                     "- Promoted to Staff Engineer with 2 others.",
                     "- Firmware engineer promoted to Staff Engineer."):
            with self.subTest(line):
                self.assertFlagged(line, sources)
        letter = LETTER.replace(CLOSING, f"I was one of two engineers promoted to Staff Engineer. {CLOSING}")
        self.assertTrue(title_errors_of(sum(checks.check_text(letter, "letter", CFG, sources, *LETTER_ROLE), [])))

    def test_someone_elses_promotion_may_be_reworded(self):
        # #319: a promotion the draft plainly gives to others, of a title the sources name, isn't a claim.
        sources = SOURCES + "\n- Hired 4 engineers; 2 promoted to Staff Engineer.\n"
        for line in ("- Hired 4 engineers; 2 promoted to Staff Engineer.",
                     "- Hired 4 engineers, and 2 were promoted to Staff Engineer.",
                     "- Hired 4 engineers; 2 of them were later promoted to Staff Engineer.",
                     "- Promoted 2 engineers to Staff Engineer."):
            with self.subTest(line):
                self.assertPasses(line, sources)
        self.assertEqual(letter_titles("Two engineers I hired were promoted to Staff Engineer.", sources), [])
        # The title still has to be one the sources name.
        self.assertFlagged("- Hired 4 engineers, and 2 were promoted to Distinguished Engineer.", sources)

    def test_a_fact_that_names_someone_elses_title_approves_nothing(self):
        # #322: a label, a name, an aside or a noun after the title gives it to someone else.
        for fact, title in (
            ("- Mentor: Distinguished Engineer Lin", "Distinguished Engineer"),
            ("- Staff Engineer hiring panel: interviewed 30 candidates", "Staff Engineer"),
            ("- VP of Engineering, my skip-level, signed off on the plan", "VP of Engineering"),
            ("- Staff Engineer Priya Shah reviewed my designs", "Staff Engineer"),
            ("- Shipped 3 robot launches (VP of Engineering sponsor)", "VP of Engineering"),
            ("- References: Head of Firmware Dana Lee", "Head of Firmware"),
            ("- Director of Product signs off on roadmaps", "Director of Product"),
            ("- VP of Engineering and Director of Product signed off on the plan", "Director of Product"),
            ("- Hired Lin as Staff Engineer", "Staff Engineer"),
            ("- Lin served as Staff Engineer on the bench", "Staff Engineer"),
            ("- Lin, whom I hired as Staff Engineer, ran the bench", "Staff Engineer"),
            ("- Staff Engineer, Dana Lee, approved the bench", "Staff Engineer"),
        ):
            with self.subTest(fact):
                self.assertBlocked(f"- Promoted to {title}.", SOURCES + f"\n{fact}\n")
        reference = "\n- Reference: Dana Lee, VP of Engineering, Northbridge Robotics, 2017 – 2026\n"
        self.assertBlocked("= VP of Engineering | Motor Control", SOURCES + reference)

    def test_honest_fact_lines_approve_their_title(self):
        # #323: common ways to write a fact claim the title for the candidate.
        line = "- Acting Firmware Director during a reorganization."
        for fact in ("- In 2022 I became Acting Firmware Director",
                     "- In March 2020 I was named Acting Firmware Director",
                     "- After the reorganization, I was named Acting Firmware Director",
                     "- My title was Acting Firmware Director",
                     "- My official title at Northbridge Robotics was Acting Firmware Director",
                     "- Held the title of Acting Firmware Director",
                     "- Became the team's Acting Firmware Director",
                     "- Stepped up to Acting Firmware Director",
                     "- In 2022 became Acting Firmware Director",
                     "- Joined Northbridge Robotics as Acting Firmware Director",
                     "- Acting Firmware Director (2022 – 2023)",
                     "- Acting Firmware Director, 2022 – 2023"):
            with self.subTest(fact):
                self.assertPasses(line, SOURCES + f"\n{fact}\n")

    def test_someone_elses_title_in_those_forms_approves_nothing(self):
        # Found while fixing #323: the same forms with someone else as the subject.
        line = "- Acting Firmware Director during a reorganization."
        for fact in ("- In 2022 Lin became Acting Firmware Director",
                     "- My manager's title was Acting Firmware Director",
                     "- Lin held the title of Acting Firmware Director",
                     "- Lin, whom I hired, was named Acting Firmware Director",
                     "- I hired Lin, who later became Acting Firmware Director",
                     "- I think Lin was named Acting Firmware Director",
                     "- Lin stepped up to Acting Firmware Director"):
            with self.subTest(fact):
                self.assertBlocked(line, SOURCES + f"\n{fact}\n")

    def test_a_lowercase_title_opening_a_sentence_is_a_claim(self):
        # #338: "Lead data engineer with eight years" claims a title as "Staff data engineer" does.
        for line in ("Lead firmware engineer with nine years in motor control.",
                     "Firmware engineering director with nine years in motor control.",
                     "- Served as lead firmware engineer for 3 robot launches.",
                     "- Shipped 3 robot launches. Lead firmware engineer on each.",
                     "I'm a firmware engineering director with nine years in motor control."):
            with self.subTest(line):
                self.assertBlocked(line)
        for line in ("Firmware engineer with nine years in motor control.",
                     "Principal firmware engineer and former engineering manager.",
                     "- Software lead on 3 robot launches.",
                     "- Promoted to lead the firmware team.",
                     "- Test engineers ran the bench.",
                     "Hiring manager feedback shaped the bench."):
            with self.subTest(line):
                self.assertPasses(line)


    def test_holes_found_in_review(self):
        # Found by an adversarial pass over the fixes for #318, #319, #322, #323 and #338.
        vp = SOURCES + "\n- Reported to the VP of Engineering.\n"
        for line in ("- Assumed the VP of Engineering role in 2020.", "- Earned the VP of Engineering title in 2020.",
                     "- Accepted the VP of Engineering role in 2020."):
            with self.subTest(line):
                self.assertBlocked(line, vp)
        self.assertFlagged("- Served under the VP of Engineering title for 3 robot launches.", vp)
        self.assertPasses("- Interviewed candidates for the VP of Engineering role.", vp)
        self.assertEqual(letter_titles("Their VP of Engineering, Dana Lee, hired me.", vp), [])
        promoted = SOURCES + "\n- Hired 4 engineers; 2 promoted to Staff Engineer.\n"
        for line in ("- Hired 4 engineers; 2 promoted to Staff Engineer, Alex Rivera first.",
                     "- Hired 4 engineers; 2 promoted to Staff Engineer; joined them in 2021.",
                     "- Promoted with 2 engineers to Staff Engineer.",
                     "- Engineers I joined were promoted to Staff Engineer.",
                     "- 3 of 4 promoted to Staff Engineer, my own promotion first.",
                     "- Was promoted, as 2 others were promoted to Staff Engineer."):
            with self.subTest(line):
                self.assertFlagged(line, promoted)
        for line in ("- Hired 4 engineers, 2 of whom were promoted to Staff Engineer.", "- Grew 2 engineers to Staff Engineer."):
            with self.subTest(line):
                self.assertPasses(line, promoted)
        acting = "- Acting Firmware Director during a reorganization."
        for fact in ("- Acting Firmware Director: Lin", "- Acting Firmware Director for whom I built the bench",
                     "- Became the Acting Firmware Director's deputy"):
            with self.subTest(fact):
                self.assertBlocked(acting, SOURCES + f"\n{fact}\n")
        self.assertPasses(acting, SOURCES + "\n- Took on the role of Acting Firmware Director\n")
        for line in ("- Was the robotics software engineer for 3 robot launches.", "= Robotics software engineer | Motor Control"):
            with self.subTest(line):
                self.assertBlocked(line)
        for line in ("- Cut lead time on the test rig.", "- Would lead firmware engineer hiring."):
            with self.subTest(line):
                self.assertPasses(line)

    def test_a_fact_that_denies_a_title_or_gives_it_away_approves_nothing(self):
        # #351: a source approves a title only where it plainly says the candidate held it, never where it denies or
        # hedges it, or goes on to give it to someone else.
        vp, staff = "- VP of Engineering for 3 robot launches.", "- Staff Engineer for the robot fleet."
        for fact, line in (
            ("- Never VP of Engineering, though I did the work", vp),
            ("- Not VP of Engineering; Dana Lee was", vp),
            ("- Almost VP of Engineering", vp),
            ("- Aspiring VP of Engineering", vp),
            ("- Staff Engineer at Lakeshore Instruments was my first mentor", staff),
            ("- Staff Engineer on my team built the simulator", staff),
            ("- VP of Engineering at the time, Dana Lee, approved the plan", vp),
            ("- VP of Engineering in 2021 approved the bench budget", vp),
            ("- I was Staff Engineer Lin's mentor", staff),
            ("- Was interviewed as Staff Engineer at Globex", staff),
        ):
            with self.subTest(fact):
                self.assertBlocked(line, SOURCES + f"\n{fact}\n")

    def test_more_honest_fact_lines_approve_their_title(self):
        # #366: the ways a fact bank says the candidate held a title, including those that passed already.
        line = "- Acting Firmware Director during a reorganization."
        for fact in ("- Held the Acting Firmware Director role for 9 months",
                     "- Held the Acting Firmware Director title for 9 months",
                     "- At Northbridge Robotics I became Acting Firmware Director",
                     "- For 9 months I was Acting Firmware Director",
                     "- During the reorganization I was Acting Firmware Director",
                     "- Acting Firmware Director of the robotics group",
                     "- Acting Firmware Director, a role I held for 9 months",
                     "- Acting Firmware Director (interim, 9 months)",
                     "- In 2022 I became Acting Firmware Director",
                     "- Held the title of Acting Firmware Director",
                     "- At Northbridge Robotics, I was Acting Firmware Director",
                     "- Acting Firmware Director for 9 months"):
            with self.subTest(fact):
                self.assertPasses(line, SOURCES + f"\n{fact}\n")

    def test_a_lowercase_title_is_a_claim_wherever_it_stands(self):
        # #352: in lowercase, with "of" after a head such as director, after "a", "former" or "ex-", or after words
        # that only describe, a title is a claim like one in capitals.
        for line in ("I served as director of firmware at Northbridge Robotics.",
                     "At Northbridge Robotics I was vp of engineering for 3 robot launches.",
                     "I am an experienced firmware director with nine years in motor control.",
                     "Seasoned firmware director with nine years in motor control.",
                     "A firmware director with nine years in motor control.",
                     "Principal firmware engineer and firmware director with nine years in motor control.",
                     "Principal firmware engineer and former engineering director with experience in motor control.",
                     "Principal firmware engineer and former firmware director with experience in motor control.",
                     "Principal firmware engineer and former engineering vice president with experience in motor control.",
                     "Principal firmware engineer, formerly engineering director, with experience in motor control.",
                     "Principal firmware engineer and ex-engineering director with experience in motor control.",
                     "Former engineering director and principal firmware engineer with experience in motor control.",
                     "Principal firmware engineer and former Engineering Director with experience in motor control.",
                     "- Promoted to engineering director.",
                     "- Served as head of firmware for 3 robot launches."):
            with self.subTest(line):
                self.assertBlocked(line)
        for sentence in ("I served as director of firmware at Northbridge Robotics.",
                         "At Northbridge Robotics I was vp of engineering for 3 robot launches.",
                         "I am an experienced firmware director with nine years in motor control."):
            with self.subTest(sentence):
                self.assertTrue(letter_titles(sentence))
                self.assertTrue(answer_titles(sentence))
        for line in ("Principal firmware engineer and former engineering manager with experience in motor control.",
                     "I am an experienced firmware engineer with nine years in motor control.",
                     "Principal firmware engineer and ex-engineering manager with experience in motor control."):
            with self.subTest(line):
                self.assertPasses(line)

    def test_the_error_says_how_to_write_a_title_that_isnt_held(self):
        # #352: a title is a claim unless the line plainly gives it away, so the message says how to write either.
        errors = title_errors_of(resume_check("- Head of firmware for 3 robot launches.")[0])
        self.assertIn("reported to or worked with the Head of firmware", errors[0])
        self.assertIn("Served as Head of firmware", errors[0])
        # "Built tools that field technicians use" says who they are, so passes (#397); "We were" claims it.
        errors = title_errors_of(resume_check("- We were field technicians for 3 robot launches.")[0])
        self.assertIn("worked with the field technicians", errors[0])
        self.assertEqual(title_errors_of(resume_check("- Built tools that field technicians use.")[0]), [])

    def test_a_title_named_twice_is_quoted_where_it_is_claimed(self):
        # #397: a title a line names twice, given away once, is quoted with the words around the one claimed.
        errors = letter_titles("I worked with finance analysts, and later we were finance analysts too.")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("where it says 'and later we were finance analysts too.'", errors[0])

    def test_a_promotion_with_no_one_else_named_is_the_candidates(self):
        # #355: a year, a span of time, a count of launches or "levels" before "promoted to" names no one else.
        sources = SOURCES + "\n- Hired 4 engineers; 2 promoted to Staff Engineer\n"
        for line in ("- In 2020 promoted to Staff Engineer.",
                     "- Two years later promoted to Staff Engineer.",
                     "- Within 2 years promoted to Staff Engineer.",
                     "- After 3 robot launches promoted to Staff Engineer.",
                     "- Software lead on 3 launches, then promoted to Staff Engineer.",
                     "- Moved through 3 levels to Staff Engineer.",
                     "- Advanced quickly through levels to Staff Engineer."):
            with self.subTest(line):
                self.assertBlocked(line, sources)
        for sentence in ("Within 2 years promoted to Staff Engineer.", "After 3 robot launches, promoted to Staff Engineer."):
            with self.subTest(sentence):
                self.assertTrue(letter_titles(sentence, sources))

    def test_standing_in_for_someone_claims_their_title(self):
        # #368: succeeding, replacing or standing in for someone says the candidate held their title.
        vp = SOURCES + "\n- Reported to the VP of Engineering\n"
        for line in ("- Succeeded the VP of Engineering in 2020.",
                     "- Replaced the VP of Engineering in 2020.",
                     "- Took over from the VP of Engineering in 2020.",
                     "- Stepped in for the VP of Engineering for 3 robot launches.",
                     "- Covered for the VP of Engineering for 3 robot launches."):
            for sources in (SOURCES, vp):
                with self.subTest(line, vp=sources is vp):
                    self.assertFlagged(line, sources)

    def test_someone_elses_title_doing_something_to_the_candidate_is_theirs(self):
        # #368: a title followed by what it did, "asked me", "made me", is the subject, so it's someone else's.
        vp = SOURCES + "\n- Reported to the VP of Engineering\n"
        self.assertPasses("- Later, the VP of Engineering made me software lead on 3 robot launches.", vp)
        for sentence in ("Later, the VP of Engineering asked me to lead 3 robot launches.",
                         "Then the VP of Engineering asked me to lead 3 robot launches."):
            with self.subTest(sentence):
                self.assertEqual(letter_titles(sentence, vp), [])

    def test_holes_found_in_review_of_the_redesign(self):
        # Found by an adversarial pass over the fail-safe title rules.
        vp = SOURCES + "\n- Reported to the VP of Engineering\n"
        for line in ("- Director at Northbridge Robotics.", "- CTO at Northbridge Robotics.", "- Promoted to director.",
                     "- VP Engineering at Northbridge Robotics.", "- We were Staff Engineers on the fleet.",
                     "- Ran firmware as its director.", "- Software lead and director for 3 robot launches.",
                     "- Software lead and former director.", "- Served as the firmware team's director.",
                     "- Self-employed consultant since 2026.", "- The VP of Engineering was me."):
            with self.subTest(line):
                self.assertBlocked(line, vp)
        for line in ("- Took responsibility for the VP of Engineering duties.", "- Wrote firmware, which led me to CTO.",
                     "- One of two VPs of Engineering."):
            with self.subTest(line):
                self.assertFlagged(line, vp)
        # "The VP of Engineering and I" names someone beside the candidate, as #397 asks of "The billing operations
        # manager and I wrote the checks".
        for line in ("- The VP of Engineering and I built the bench.",
                     "- Hired 4 engineers, including 2 test engineers.", "- Hired a lead, a designer and a director.",
                     "- Reported to the VP of Engineering, then to the CTO.", "- Hired 2 Staff Engineers and 1 Director.",
                     "- Worked with Lin, our VP of Engineering, on 3 launches.", "- Lead firmware reviews for 3 launches.",
                     "- Firmware Engineering Manager for Northbridge Robotics."):
            with self.subTest(line):
                self.assertPasses(line, vp)
        for sentence in ("Lin's manager approved the plan.", "Directors and managers asked me to run the bench.",
                         "I am applying for the Director of Firmware role."):
            with self.subTest(sentence):
                self.assertEqual(letter_titles(sentence), [])
        draft = "- Director of Firmware for 3 robot launches."
        for fact in ("- Director of Firmware - never held", "- I was Director of Firmware. Not really; I was acting.",
                     "- I was Director of Firmware's deputy", "- I was director of firmware's deputy",
                     "- Acted as Director of Firmware", "- Northbridge Robotics, Director of Firmware (never), 2017 – 2026"):
            with self.subTest(fact):
                self.assertBlocked(draft, SOURCES + f"\n{fact}\n")
        self.assertPasses(draft, SOURCES + "\n- Was hired as Director of Firmware\n")

    def test_a_long_line_is_read_in_linear_time(self):
        # #369: each title is placed by the words near it, so a long line costs what its length does. Read
        # quadratically, the draft alone took over 20 seconds. The longer read here is a 150,000-character draft line and
        # a 285,000-character fact.
        def read(unit, size):
            checks.title_errors("- " + unit * (size // len(unit)), SOURCES, CFG["guard"], "Resume")
            checks.known_titles(f"{SOURCES}\n- {unit * (size * 19 // 10 // len(unit))}\n")
        for unit in ("2 were promoted to Staff Engineer and the VP of Engineering, ", "Staff Engineer. "):
            with self.subTest(unit):
                assert_linear(self, functools.partial(read, unit), 37_500)

    def test_the_titles_on_record_are_read_once_for_a_set_of_sources(self):
        # Reading them was three quarters of a check, done again for each document of each ready draft (#792).
        facts = "\n- Held the title of Director of Firmware\n"
        with mock.patch.object(checks, "_sections_elsewhere", wraps=checks._sections_elsewhere) as read:
            for sources in (SOURCES + "\n- Wrote it.\n", SOURCES + facts, SOURCES + "\n- Wrote it.\n", SOURCES + facts):
                resume_check("- Director of Firmware for 3 robot launches.", sources=sources)
                checks.prose_role_errors(OPENING, CFG, None, sources=sources)
            self.assertEqual(read.call_count, 2)
        # Kept, so no caller may add a title to it that the next would take for one on record.
        self.assertIsInstance(checks.known_titles(SOURCES), frozenset)

    def test_a_long_letter_or_answer_line_is_read_in_linear_time(self):
        # #385: a letter's or an answer's roles are paired with employers, read for the application and for dates by
        # bisection over what the line names, and a clause only as far as it can be read, so a 285,000-character line
        # costs a few seconds. Read quadratically, the first took 65 seconds.
        self.reads_long_lines(("letter", lambda i: "Principal Robotics Software Engineer role and "),
                              ("answer", lambda i: "Principal Robotics Software Engineer role and "),
                              ("answer", lambda i: "Senior Firmware Engineer at Acme Robotics and "))

    # In three tests, since each has a time limit of its own.
    def test_a_long_answer_line_of_dates_and_employers_is_read_in_linear_time(self):
        self.reads_long_lines(("answer", lambda i: "Principal Firmware Engineer since 2017, "),
                              ("answer", lambda i: f"Senior Firmware Engineer at Globex{i} Automation and "))

    def test_a_long_answer_line_with_no_end_to_a_clause_is_read_in_linear_time(self):
        self.reads_long_lines(("answer", lambda i: "V.P. of Engineering and "),
                              # A clause that never ends, read for an employer named later in it.
                              ("answer", lambda i: "Senior Firmware Engineer in Madison "))

    def reads_long_lines(self, *units: tuple[str, Callable[[int], str]]) -> None:
        company, title = LETTER_ROLE
        for kind, unit in units:
            def read(size: int, kind: str = kind, unit: Callable[[int], str] = unit) -> None:
                line = "".join(unit(i) for i in range(size // len(unit(0))))
                text = LETTER.replace("I would welcome", f"{line} I would welcome") if kind == "letter" else line
                checks.check_text(text, kind, CFG, SOURCES, company, title)
                checks.prose_role_errors(text, CFG, None, company, title, SOURCES)

            with self.subTest(unit(0), kind=kind):
                assert_linear(self, read, 36_000)

    def test_a_long_run_of_capitals_is_read_in_linear_time(self):
        # #432: a line that's one run of capitalized words is read as one title, its head noun found once. Found once a
        # word, 208,000 characters took 27 seconds.
        company, title = LETTER_ROLE
        for unit in ("Senior Firmware Engineer ", "Senior Physiotherapist ", "Board Member "):
            def read(size: int, unit: str = unit) -> None:
                line = unit * (size // len(unit))
                checks.check_text(LETTER.replace("I would welcome", f"{line}I would welcome"), "letter", CFG, SOURCES,
                                  company, title)
                checks.prose_role_errors(line, CFG, None, company, title, SOURCES)

            with self.subTest(unit):
                assert_linear(self, read, 36_000)


class RoleLines(unittest.TestCase):
    """A role printed as a heading, or as a line shaped like one, says who held what, where and when. Each has to be a
    role the record holds, in a letter as on a resume, however its parts are set apart (#282)."""

    FALSE = (
        "**Principal Firmware Engineer**, Lakeshore Instruments, Aug 2012 – Jun 2017",
        "**Principal Firmware Engineer** — Lakeshore Instruments — Aug 2012 – Jun 2017",
        "Principal Firmware Engineer · Lakeshore Instruments · Aug 2012 – Jun 2017",
        "Principal Firmware Engineer – Lakeshore Instruments – Aug 2012 – Jun 2017",
        "**Principal Firmware Engineer** | Lakeshore Instruments | Aug 2012 – Jun 2017",
        "- Principal Firmware Engineer | Milwaukee, WI | Aug 2012 – Jun 2017",
        "**Director**, Northbridge Robotics, Jan 2023 – Oct 2026",
        # The employer's dates aren't the role's.
        "**Principal Firmware Engineer**, Madison, WI, Jun 2017 – Oct 2026",
        "**Principal Firmware Engineer**, Aug 2012 – Jun 2017",
        # Found in review of the first version (#312): any order, any separator, any dash, and no date at all.
        "Lakeshore Instruments, Principal Firmware Engineer, Aug 2012 – Jun 2017",
        "Principal Firmware Engineer at Lakeshore Instruments (Aug 2012 – Jun 2017)",
        "Principal Firmware Engineer, Lakeshore Instruments, Aug 2012 to Jun 2017",
        "Principal Firmware Engineer, Lakeshore Instruments, Aug 2012 to Jun 2017.",
        "Principal Firmware Engineer / Lakeshore Instruments / Aug 2012 – Jun 2017",
        "Principal Firmware Engineer; Lakeshore Instruments; Aug 2012 – Jun 2017",
        "Principal Firmware Engineer: Lakeshore Instruments: Aug 2012 – Jun 2017",
        "Principal Firmware Engineer\tLakeshore Instruments\tAug 2012 – Jun 2017",
        "Principal Firmware Engineer \u2012 Lakeshore Instruments \u2012 Aug 2012 \u2012 Jun 2017",
        "Principal Firmware Engineer \u2212 Lakeshore Instruments \u2212 Aug 2012 \u2212 Jun 2017",
        "Principal Firmware Engineer \uff5c Lakeshore Instruments \uff5c Aug 2012 – Jun 2017",
        "Principal Firmware Engineer, Lakeshore Instruments",
        "Principal Firmware Engineer at Lakeshore Instruments",
        "Principal Firmware Engineer, built the test bench, Aug 2012 – Jun 2017",
        # In a sentence, a title and an employer still have to be one role on record.
        "As Principal Firmware Engineer at Lakeshore Instruments, I built the test bench.",
        "- Principal Engineer at Lakeshore, wrote embedded software for industrial instruments.",
    )
    TRUE = (
        "**Principal Firmware Engineer**, Northbridge Robotics, Jan 2023 – Oct 2026",
        "Principal Firmware Engineer · Madison, WI · Jan 2023 – Oct 2026",
        "**Embedded Software Engineer** — Lakeshore Instruments — Aug 2012 – Jun 2017",
        "- Embedded Software Engineer | Milwaukee, WI | Aug 2012 – Jun 2017",
        "Northbridge Robotics, Principal Firmware Engineer, Jan 2023 – Oct 2026",
        "Principal Firmware Engineer at Northbridge Robotics (Jan 2023 – Oct 2026)",
        "Principal Firmware Engineer, Northbridge Robotics, January 2023 to October 2026.",
        "Embedded Software Engineer / Lakeshore Instruments / Aug 2012 – Jun 2017",
        "Embedded Software Engineer at Lakeshore Instruments",
        "Embedded Software Engineer \uff5c Milwaukee, WI \uff5c Aug 2012 \u2212 Jun 2017",
    )
    # Prose with commas and years isn't shaped like a role.
    PROSE = (
        "- Wrote firmware in C++, Python and FreeRTOS, 2017 – 2020.",
        "- Senior Firmware Engineer, then manager, from 2017 on.",
        "- B.S., Computer Engineering, University of Wisconsin–Madison, 2012",
        "As Senior Firmware Engineer, 2017, I wrote motor-control firmware.",
        "- As Principal Firmware Engineer at Northbridge Robotics, built a simulation of drive, battery and wheel slip.",
        "Before Northbridge Robotics, I was an Embedded Software Engineer at Lakeshore Instruments.",
        "At Northbridge Robotics I wrote firmware as Senior Firmware Engineer, then led the team as Firmware Engineering Manager.",
        "- Hired 4 Test Engineers at Northbridge Robotics.",
        "- Scope: a team of 7 firmware and test engineers. Hired 4 engineers, and 2 were promoted.",
    )

    # The role is held only from Jan 2023, and Senior only to Mar 2020, however the dates are written (#337).
    WRONG_DATES = (
        "Principal Firmware Engineer, Northbridge Robotics, since 2017",
        "Principal Firmware Engineer, Northbridge Robotics, from 2017",
        "Principal Firmware Engineer, Northbridge Robotics, 2017 onward",
        "Principal Firmware Engineer at Northbridge Robotics from 2017 to 2026",
        "Senior Firmware Engineer, Northbridge Robotics 2017 – 2026",
        "I was Principal Firmware Engineer at Northbridge Robotics from Mar 2023 to Oct 2026.",
        "From 2017 to 2026 I was Principal Firmware Engineer at Northbridge Robotics.",
        "Principal Firmware Engineer, since 2017",
    )
    # A date far from the role, or nearer another employer, is about something else.
    OTHER_DATES = (
        "As Principal Firmware Engineer, I maintained the instrument firmware my old team had written 2012 – 2017.",
        "As Principal Firmware Engineer at Northbridge Robotics since 2023, I built on my work at Lakeshore Instruments from 2012 to 2017.",
        "As Principal Firmware Engineer at Northbridge Robotics, I built X. Before that, from 2012 to 2017, I wrote firmware at Lakeshore Instruments.",
    )
    # Years without the record's months, "Sr." for Senior and a state's name for its abbreviation are the same role.
    RIGHT_DATES = (
        "Embedded Software Engineer at Lakeshore Instruments (2012 – 2017)",
        "Northbridge Robotics, Principal Firmware Engineer, 2023 – 2026",
        "Principal Firmware Engineer, Northbridge Robotics, since 2023",
        "I was Principal Firmware Engineer at Northbridge Robotics from 2023 to 2026.",
        "Sr. Firmware Engineer, Northbridge Robotics, Madison, Wisconsin, Jun 2017 – Mar 2020",
        "Senior Firmware Engineer | Madison, Wisconsin | Jun 2017 – Mar 2020",
        "Sr. Firmware Engineer | Madison, WI | Jun 2017 – Mar 2020",
        "As Principal Firmware Engineer at Northbridge Robotics since Jan 2023, I led the firmware team.",
    )

    def test_a_roles_dates_are_held_to_the_record_however_written(self):
        for line in self.WRONG_DATES:
            with self.subTest(line):
                for errors in (self.resume_errors(line), self.letter_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        errors = self.resume_errors("Principal Firmware Engineer, Northbridge Robotics, since 2017")
        self.assertTrue(any("Jan 2023 – Oct 2026" in error for error in errors), errors)
        for line in self.RIGHT_DATES + self.OTHER_DATES:
            with self.subTest(line):
                self.assertEqual(self.resume_errors(line), [])
                self.assertEqual(self.letter_errors(line), [])

    # The employer's own dates beside a role named in the same sentence, true of Northbridge from Jun 2017 (#357).
    EMPLOYER_DATES = (
        "I have been at Northbridge Robotics since 2017, most recently as Principal Firmware Engineer.",
        "At Northbridge Robotics since 2017, I became Principal Firmware Engineer in 2023.",
        "Principal Firmware Engineer at Northbridge Robotics, where I have worked since 2017.",
        "From 2017 to 2026 I worked at Northbridge Robotics, finishing as Principal Firmware Engineer.",
        "At Northbridge Robotics (Jun 2017 – Oct 2026) I rose to Principal Firmware Engineer.",
        "I joined Northbridge Robotics in 2017 and became Principal Firmware Engineer in 2023.",
    )
    # Role dates that are right, however the sentence puts them.
    MORE_RIGHT_DATES = (
        "I became Principal Firmware Engineer at Northbridge Robotics in 2023.",
        "In 2017 I joined Northbridge Robotics as Senior Firmware Engineer.",
        "I joined Northbridge Robotics in 2017 as Senior Firmware Engineer.",
        "I was Principal Firmware Engineer at Northbridge Robotics between 2023 and 2026.",
        "Principal Firmware Engineer at Northbridge Robotics since early 2023.",
        "Principal Firmware Engineer, Northbridge Robotics, 2023 –",
        "As Principal Firmware Engineer in 2023, I led the firmware team.",
        "From 2023 I was Principal Firmware Engineer at Northbridge Robotics.",
        "As Principal Firmware Engineer at Northbridge Robotics, I led the firmware team in 2023 and 2026.",
        "In 2023, I became Principal Firmware Engineer at Northbridge Robotics.",
        "In 2017 I joined Northbridge Robotics and in 2023 became Principal Firmware Engineer.",
        "I joined Northbridge Robotics in 2017 and was promoted to Principal Firmware Engineer in 2023.",
        "I joined Northbridge Robotics in Jun 2017 as Senior Firmware Engineer.",
    )
    # Principal Firmware Engineer is held only from Jan 2023, in sentences that put the date before the title, give
    # one year with "in", "between", a part of the year, "to the present" or an open dash.
    MORE_WRONG_DATES = (
        "In 2017 I joined Northbridge Robotics as Principal Firmware Engineer.",
        "I became Principal Firmware Engineer at Northbridge Robotics in 2017.",
        "I was Principal Firmware Engineer at Northbridge Robotics between 2017 and 2026.",
        "Principal Firmware Engineer at Northbridge Robotics since early 2017.",
        "Principal Firmware Engineer at Northbridge Robotics since mid-2017.",
        "Principal Firmware Engineer at Northbridge Robotics since the start of 2017.",
        "Principal Firmware Engineer, Northbridge Robotics, Jun 2017 to the present",
        # The role ended in Oct 2026, so it isn't held to the present.
        "Principal Firmware Engineer, Northbridge Robotics, Jan 2023 to the present",
        "Principal Firmware Engineer, Northbridge Robotics, 2017 –",
        "In 2017 I became Principal Firmware Engineer at Northbridge Robotics.",
        "From 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "I joined Northbridge Robotics in 2017 as Principal Firmware Engineer.",
        "- Joined Northbridge Robotics in 2017 as Principal Firmware Engineer.",
        "In 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        # The employer's dates are held to its own heading.
        "I have been at Northbridge Robotics since 2012, most recently as Principal Firmware Engineer.",
        # Found by an adversarial pass.
        "In 2026, I became Principal Firmware Engineer at Northbridge Robotics.",
        "I have worked at Northbridge Robotics since 2017 as Principal Firmware Engineer.",
        "Principal Firmware Engineer (Northbridge Robotics, since 2017)",
        "I joined Northbridge Robotics in Jul 2017 as Senior Firmware Engineer.",
    )

    def test_a_roles_dates_in_a_sentence_are_held_to_the_record(self):
        for line in self.MORE_WRONG_DATES:
            with self.subTest(line):
                for errors in (self.resume_errors(line), self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.EMPLOYER_DATES + self.MORE_RIGHT_DATES:
            with self.subTest(line):
                self.assertEqual(self.resume_errors(line), [])
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    # Principal Firmware Engineer is held from Jan 2023 to Oct 2026, Senior Firmware Engineer from Jun 2017 to Mar 2020
    # and Firmware Engineering Manager from Mar 2020 to Jan 2023, in the date forms of #384.
    EVEN_MORE_WRONG_DATES = (
        "I was Principal Firmware Engineer at Northbridge Robotics as of 2017.",
        "As of 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "By 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "In Q3 2017 I became Principal Firmware Engineer at Northbridge Robotics.",
        "In H2 2017 I became Principal Firmware Engineer at Northbridge Robotics.",
        "Around 2017 I became Principal Firmware Engineer at Northbridge Robotics.",
        "Circa 2017 I became Principal Firmware Engineer at Northbridge Robotics.",
        "I became Principal Firmware Engineer at Northbridge Robotics in the summer of 2017.",
        "I became Principal Firmware Engineer at Northbridge Robotics in the year 2017.",
        "I became Principal Firmware Engineer at Northbridge Robotics in 06/2017.",
        "I became Principal Firmware Engineer at Northbridge Robotics in 2017-06.",
        "I was Principal Firmware Engineer at Northbridge Robotics for 9 years.",
        "- Principal Firmware Engineer as of 2017.",
        "- Became Principal Firmware Engineer around 2017.",
        "I was Senior Firmware Engineer at Northbridge Robotics until 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics through 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics up to 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics till 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics until Jan 2023.",
        "I remained Senior Firmware Engineer at Northbridge Robotics until 2023.",
        "I was Principal Firmware Engineer at Northbridge Robotics for a decade.",
        "I was Firmware Engineering Manager at Northbridge Robotics until 2026.",
    )
    EVEN_MORE_RIGHT_DATES = (
        "I was Senior Firmware Engineer at Northbridge Robotics until 2020.",
        "I was Senior Firmware Engineer at Northbridge Robotics until Mar 2020.",
        "As of 2026 I was Principal Firmware Engineer at Northbridge Robotics.",
        "By 2020 I was Senior Firmware Engineer at Northbridge Robotics.",
        "I became Principal Firmware Engineer at Northbridge Robotics in the first quarter of 2023.",
        "I was Principal Firmware Engineer at Northbridge Robotics for 3 years.",
        "I was Principal Firmware Engineer at Northbridge Robotics for nearly four years.",
        "I have been at Northbridge Robotics for 9 years, most recently as Principal Firmware Engineer.",
        "I stayed at Northbridge Robotics until 2026, finishing as Principal Firmware Engineer.",
    )

    def test_a_roles_dates_in_more_forms_are_held_to_the_record(self):
        for line in self.EVEN_MORE_WRONG_DATES:
            with self.subTest(line):
                for errors in (self.resume_errors(line), self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.EVEN_MORE_RIGHT_DATES:
            with self.subTest(line):
                self.assertEqual(self.resume_errors(line), [])
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    # Principal Firmware Engineer is held for under 4 years, Senior Firmware Engineer from Jun 2017 to Mar 2020 and
    # Firmware Engineering Manager from Mar 2020 to Jan 2023: a length before the title, two roles in a sentence, and the
    # date forms of #402.
    YET_MORE_WRONG_DATES = (
        "7 years as Principal Firmware Engineer taught me to plan.",
        "My 7 years as Principal Firmware Engineer taught me to plan.",
        "After 7 years as Principal Firmware Engineer, I know launches.",
        "I bring 7 years of experience as Principal Firmware Engineer.",
        "A Principal Firmware Engineer of seven years, I know launches.",
        "Seven-year Principal Firmware Engineer with launch experience.",
        "I was Senior Firmware Engineer from 2017 to 2023 and Firmware Engineering Manager from 2023 to 2026.",
        "I was Senior Firmware Engineer for 7 years and later Firmware Engineering Manager for 6 years.",
        "I was Senior Firmware Engineer until 2023 and Firmware Engineering Manager until 2026.",
        "I was Senior Firmware Engineer until 2023 and Senior Firmware Engineer until 2023 and Senior Firmware Engineer until 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics into 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics well into 2023.",
        "I stayed Senior Firmware Engineer at Northbridge Robotics into 2023.",
        "I was Principal Firmware Engineer at Northbridge Robotics from 2017 and led 3 robot launches.",
        "In fiscal 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "In FY2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "In FY 2017 I was Principal Firmware Engineer at Northbridge Robotics.",
        "In FY17 I was Principal Firmware Engineer at Northbridge Robotics.",
        "- Senior Firmware Engineer into 2023.",
    )
    YET_MORE_RIGHT_DATES = (
        "3 years as Principal Firmware Engineer taught me to plan.",
        "After nearly four years as Principal Firmware Engineer, I know launches.",
        "I bring 7 years of experience, most recently as Principal Firmware Engineer.",
        "I was Senior Firmware Engineer from 2017 to 2020 and Firmware Engineering Manager from 2020 to 2023.",
        "I was Senior Firmware Engineer until 2020 and Firmware Engineering Manager until 2023.",
        "I was Senior Firmware Engineer at Northbridge Robotics into 2020.",
        "I was Principal Firmware Engineer at Northbridge Robotics from 2023 and led 3 robot launches.",
        "In fiscal 2023 I was Principal Firmware Engineer at Northbridge Robotics.",
        "As Principal Firmware Engineer, I planned a 7-year roadmap.",
        "I was Senior Firmware Engineer and then Firmware Engineering Manager at Northbridge Robotics from 2017 to 2023.",
        "I was Embedded Software Engineer until 2017, and in 2023, Principal Firmware Engineer.",
        "I worked as Senior Firmware Engineer from Jun 2017 to Mar 2020, then as Firmware Engineering Manager until Jan 2023.",
        "Embedded Software Engineer at Lakeshore Instruments for five years, then Senior Firmware Engineer at Northbridge Robotics.",
    )

    # Firmware Engineering Manager is held from Mar 2020 to Jan 2023: "not ... until" gives its start, and a length in
    # months, half a decade, "five-plus", a stint or set off after the title is a length (#422).
    NOT_UNTIL_WRONG = (
        "I wasn't Firmware Engineering Manager until 2023.",
        "I didn't become a manager until 2023.",
        "It wasn't until 2023 that I became Firmware Engineering Manager.",
        "Not until 2023 did I become Firmware Engineering Manager.",
        "I was not made Firmware Engineering Manager until 2022.",
        "I was Firmware Engineering Manager for 60 months.",
        "I was Firmware Engineering Manager for half a decade.",
        "I was Firmware Engineering Manager for five-plus years.",
        "I was Firmware Engineering Manager for 5+ years.",
        "My five-year stint as Firmware Engineering Manager taught me hiring.",
        "Firmware Engineering Manager, five years.",
        "Firmware Engineering Manager (five years), I hired engineers.",
    )
    NOT_UNTIL_RIGHT = (
        "I didn't become Firmware Engineering Manager until 2020.",
        "Not until 2020 did I become Firmware Engineering Manager.",
        "It wasn't until 2020 that I became Firmware Engineering Manager.",
        "I wasn't a manager until 2020.",
        "I wasn't Firmware Engineering Manager until Mar 2020.",
        "I didn't leave Firmware Engineering Manager until 2023.",
        "I was Firmware Engineering Manager for 6 months.",
        "I was Firmware Engineering Manager for nearly three years.",
        "My three-year stint as Firmware Engineering Manager taught me hiring.",
        "Firmware Engineering Manager, three years.",
        "Firmware Engineering Manager (three years), I hired engineers.",
        "I wasn't happy with the tools, so I stayed Firmware Engineering Manager until 2023.",
        "I wasn't only Firmware Engineering Manager until 2023; I also led hiring.",
        "I didn't stay Firmware Engineering Manager into 2023.",
    )

    def test_not_until_gives_a_start_and_lengths_in_other_words_are_held_to_the_record(self):
        for line in self.NOT_UNTIL_WRONG:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.NOT_UNTIL_RIGHT:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    def test_role_lengths_and_dates_in_prose_are_held_to_the_record(self):
        for line in self.YET_MORE_WRONG_DATES:
            with self.subTest(line):
                for errors in (self.resume_errors(line), self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.YET_MORE_RIGHT_DATES:
            with self.subTest(line):
                self.assertEqual(self.resume_errors(line), [])
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])
        # FY2018 is a year, and 2018 is in no fact, so a letter can't hide it as a fiscal year.
        errors = self.letter_errors("In FY2018 I led 3 robot launches.")
        self.assertTrue(errors, errors)
        # One the sources give approves it.
        errors, _ = checks.check_text(LETTER.replace(CLOSING, "In FY2018 I led 3 robot launches. " + CLOSING), "letter",
                                      CFG, SOURCES + "\n- In FY2018 I led 3 robot launches.\n", *LETTER_ROLE)
        self.assertFalse([error for error in errors if "2018" in error], errors)

    def answer_errors(self, line):
        # How the lines here give a title is what's judged. That an answer may name the employer in only a few wordings,
        # whoever's title is beside it, is a rule of its own, held by test_answer_employer.py (#744).
        errors = checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE, record=MASTER)[0]
        return [error for error in errors if "the employer you're applying to" not in error]

    def test_a_letter_names_no_title_at_an_employer_that_didnt_give_it(self):
        # The job's own title may be named anywhere in a letter, but not as held at a past employer, and no title is
        # held at the company applied to or at an employer the record doesn't have (#324).
        for line in ("As Principal Robotics Software Engineer at Northbridge Robotics, I built motor-control firmware.",
                     "I was Senior Firmware Engineer at Acme Robotics from 2017 to 2020.",
                     "Before that, I was Senior Firmware Engineer at Globex Automation.",
                     "Before that, I was Principal Robotics Software Engineer at Globex Automation."):
            with self.subTest(line):
                errors = self.letter_errors(line)
                self.assertTrue(any("isn't an employer on your record" in error or "your record doesn't hold" in error
                                    for error in errors), errors)
        for line in ("I am applying for the Principal Robotics Software Engineer role at Acme Robotics.",
                     "I would bring that work to Principal Robotics Software Engineer at Acme Robotics.",
                     "As Senior Firmware Engineer at Northbridge Robotics, I wrote motor-control firmware.",
                     "I worked with the Principal Firmware Engineer at Globex Automation on a shared driver."):
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])

    # A title held at the company applied to, or at an employer the record doesn't have, however the sentence puts the
    # employer, and the job's own title given as one held (#353). The job is Principal Robotics Software Engineer.
    HELD_ELSEWHERE = (
        "At Acme Robotics I was Senior Firmware Engineer from 2017 to 2020.",
        "I previously worked at Acme Robotics as Principal Robotics Software Engineer.",
        "I served as Principal Robotics Software Engineer at Acme Robotics from 2017 to 2020.",
        "I was Principal Robotics Software Engineer at Acme Robotics.",
        "As a former Principal Robotics Software Engineer at Acme Robotics, I know your stack.",
        "I was a Robotics Software Engineer at Acme Robotics.",
        "I joined Globex Automation as Senior Firmware Engineer.",
        "At Globex Automation, I served as Senior Firmware Engineer.",
        "Senior Firmware Engineer — Globex Automation",
        "Senior Firmware Engineer (Globex Automation)",
        "I was Senior Firmware Engineer with Globex Automation.",
        "I was Senior Firmware Engineer at 3D Motion Labs.",
        "At Globex Automation I was Senior Firmware Engineer.",
        "I worked for Globex Automation as Senior Firmware Engineer.",
        "I was Senior Firmware Engineer at iRobotix.",
        "I have worked as a Principal Robotics Software Engineer for three years.",
        "I already work as a Principal Robotics Software Engineer.",
        "I have been a Principal Robotics Software Engineer since 2023.",
        "I am a Principal Robotics Software Engineer.",
        "Principal Robotics Software Engineer at Acme Robotics",
        # Found by an adversarial pass.
        "I was Senior Firmware Engineer at globex automation.",
        "I was Senior Firmware Engineer, Globex Automation.",
        "I was a Senior Firmware Engineer over at Globex Automation.",
        "I held the Senior Firmware Engineer title at Globex Automation.",
        "I worked as Senior Firmware Engineer inside Globex Automation.",
        "I would say I was a Principal Robotics Software Engineer at Acme Robotics.",
        "I'd love to return to Acme Robotics as Principal Robotics Software Engineer.",
    )
    # The job's title as the role applied for, and titles held where the record has them.
    APPLYING = (
        "I am applying for the Principal Robotics Software Engineer role at Acme Robotics.",
        "I would bring that work to Principal Robotics Software Engineer at Acme Robotics.",
        "As Principal Robotics Software Engineer, I would lead the simulation work.",
        "The Principal Robotics Software Engineer role at Acme Robotics fits my work.",
        "I'd like to join Acme Robotics as Principal Robotics Software Engineer.",
        "I am eager to work as a Principal Robotics Software Engineer at Acme Robotics.",
        "Your posting for a Principal Robotics Software Engineer asks for simulation experience.",
        "At Northbridge Robotics I was Senior Firmware Engineer from 2017 to 2020.",
        "I joined Northbridge Robotics as Senior Firmware Engineer in 2017.",
        "As Senior Firmware Engineer at Northbridge Robotics, I wrote motor-control firmware with FreeRTOS.",
        "As Senior Firmware Engineer, I worked with Claude Code daily.",
        "As Senior Firmware Engineer, I wrote firmware for Acme Robotics customers.",
        # Found by an adversarial pass.
        "Acme Robotics needs a Principal Robotics Software Engineer who can ship firmware.",
        "The Principal Robotics Software Engineer owns the simulation stack.",
        "Re: Principal Robotics Software Engineer",
        "I have spent years preparing to become a Principal Robotics Software Engineer.",
        "I was Senior Firmware Engineer at Northbridge Robotics in Madison.",
        "I was Senior Firmware Engineer at the time, at Northbridge Robotics.",
    )

    def test_a_title_is_held_only_where_the_record_has_it_however_the_employer_is_named(self):
        for line in self.HELD_ELSEWHERE:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        errors = self.letter_errors("I already work as a Principal Robotics Software Engineer.")
        self.assertTrue(any("the role you're applying for" in error for error in errors), errors)
        for line in self.APPLYING:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    def test_a_long_line_is_read_as_its_last_sentence_alone_is(self):
        # #385: reading by bisection and clause by clause gives a sentence the verdict it has alone, after thousands of
        # others on its line. A clause or sentence too long to read with confidence isn't the application.
        lead = "I wrote motor-control firmware for warehouse robots, and it shipped. " * 1000
        for line in self.HELD_ELSEWHERE:
            with self.subTest(line):
                errors = self.answer_errors(lead + line)
                self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.APPLYING:
            with self.subTest(line):
                self.assertEqual(self.answer_errors(lead + line), [])
        # A clause too long to read with confidence isn't read as the application: its title is warned about (s2-warn).
        filler = "with care for every detail of the work and the people " * 20
        for line in (f"I am applying for {filler}the Principal Robotics Software Engineer role at Acme Robotics.",
                     f"As Principal Robotics Software Engineer, I would lead the simulation work {filler}."):
            with self.subTest(line):
                errors, warnings = checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE, record=MASTER)
                self.assertTrue(any("'Principal Robotics Software Engineer'" in note for note in errors + warnings),
                                (errors, warnings))
        self.assertEqual(self.answer_errors(f"I worked {filler}. As Principal Robotics Software Engineer, I would lead "
                                            "the simulation work."), [])

    # The job's own title given as held, in a sentence that also says "you", "fit", "bring", "role" or "would" (#378).
    JOB_TITLE_HELD = (
        "As a Principal Robotics Software Engineer for the past three years, I'd bring deep firmware skill.",
        "I lead firmware as a Principal Robotics Software Engineer, so I know your needs.",
        "I've spent three years as a Principal Robotics Software Engineer, and I'm excited by your posting.",
        "Three years as a Principal Robotics Software Engineer have made me a strong fit.",
        "In my current Principal Robotics Software Engineer role I lead launches.",
        "In my previous role as Principal Robotics Software Engineer, I shipped 3 robot launches.",
        "In my last job as a Principal Robotics Software Engineer, I shipped 3 robot launches.",
        "My experience as a Principal Robotics Software Engineer fits your posting.",
        "I spent three years as a Principal Robotics Software Engineer and would bring that to you.",
        "Over three years as a Principal Robotics Software Engineer, I shipped 3 robot launches like the ones you need.",
        "I would note that I spent three years as a Principal Robotics Software Engineer.",
        "I would bring the work I did as Principal Robotics Software Engineer to your team.",
        "I hope you will consider me, a Principal Robotics Software Engineer with 3 robot launches.",
        "I'd bring my years as a Principal Robotics Software Engineer to your team.",
        "I hope to keep growing as a Principal Robotics Software Engineer.",
    )
    # And as the role applied for, in the ways a letter says so.
    JOB_TITLE_APPLIED = (
        "I'm excited about the Principal Robotics Software Engineer role.",
        "Thank you for considering me for the Principal Robotics Software Engineer position.",
        "I am writing about your Principal Robotics Software Engineer opening.",
        "Principal Robotics Software Engineer is the role I am applying for.",
        "I hope to join your team as Principal Robotics Software Engineer.",
        "As Principal Robotics Software Engineer, I'd focus on simulation first.",
        "I am applying for the role of Principal Robotics Software Engineer.",
    )

    def test_the_jobs_title_is_named_only_as_the_role_applied_for(self):
        for line in self.JOB_TITLE_HELD:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("the job's own title" in error for error in errors), errors)
        for line in self.JOB_TITLE_APPLIED:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    # A title held at the company applied to, or at an employer the record doesn't have, with the employer as the
    # subject, after "by", as a possessive, after a team or group, or after the time it was held (#379).
    EMPLOYER_ANYWHERE = (
        "Acme Robotics hired me as Senior Firmware Engineer in 2017.",
        "Acme Robotics employed me as a Senior Firmware Engineer from 2017 to 2020.",
        "Yes, I was previously employed by Acme Robotics as Senior Firmware Engineer.",
        "I was Senior Firmware Engineer for three years at Acme Robotics.",
        "I was Senior Firmware Engineer in Acme Robotics' motor group.",
        "I was Senior Firmware Engineer on the Acme Robotics motor team.",
        "As Acme Robotics' former Senior Firmware Engineer, I know the stack.",
        "As Acme Robotics's Senior Firmware Engineer from 2017 to 2020, I built the stack.",
        "Globex Automation hired me as Senior Firmware Engineer in 2017.",
        "I was hired by Globex Automation as Senior Firmware Engineer.",
        "I was Senior Firmware Engineer for three years at Globex Automation.",
        "I was Senior Firmware Engineer in Globex Automation's motor group.",
        "I was Senior Firmware Engineer on the Globex Automation motor team.",
        "I was Globex Automation's Senior Firmware Engineer.",
        "My time as Senior Firmware Engineer at Globex Automation taught me CAN.",
        "I was Senior Firmware Engineer from 2017 to 2020 at Globex Automation.",
        # Found by an adversarial pass.
        "I was Senior Firmware Engineer, for three years, at Globex Automation.",
        "I served Globex Automation as Senior Firmware Engineer.",
        "Globex Automation promoted me to Senior Firmware Engineer in 2017.",
    )
    # The same shapes where the record has the role, or about someone else's employer.
    EMPLOYER_RIGHT = (
        "Northbridge Robotics hired me as Senior Firmware Engineer in 2017.",
        "I was hired by Northbridge Robotics as Senior Firmware Engineer.",
        "I was Senior Firmware Engineer for three years at Northbridge Robotics.",
        "I was Senior Firmware Engineer on the Northbridge Robotics firmware team.",
        "As Senior Firmware Engineer, I spoke at ROS meetups.",
        "I was Senior Firmware Engineer and spoke at ROS meetups.",
        "As Senior Firmware Engineer at Northbridge Robotics, I studied FreeRTOS's scheduler.",
    )

    def test_a_title_is_paired_with_an_employer_however_the_sentence_names_it(self):
        for line in self.EMPLOYER_ANYWHERE:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.EMPLOYER_RIGHT:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    # The job's title framed as the application, with the clause going on to say it's held (#400).
    APPLYING_BUT_HELD = (
        "I am applying for the Principal Robotics Software Engineer role, which I held at Northbridge Robotics for three years.",
        "I am applying for the Principal Robotics Software Engineer role, which I held at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role, my current title.",
        "I am applying for the Principal Robotics Software Engineer role, the same title I've had since 2023.",
        "I'm applying for the Principal Robotics Software Engineer role I already hold at Northbridge Robotics.",
        "I'd like to join Acme as Principal Robotics Software Engineer, the title I hold today.",
        "The Principal Robotics Software Engineer role is my current role.",
        "Your Principal Robotics Software Engineer role matches mine at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role, a title I have held before.",
    )
    # And as the application, with something you did at an employer in a clause of its own.
    APPLYING_BESIDE_A_ROLE = (
        "In the Principal Robotics Software Engineer role, I would build on the bench I built at Northbridge Robotics.",
        "As Principal Robotics Software Engineer, I would build on the bench I built at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role, which matches my work at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role, which I had hoped to see open.",
        "The Principal Robotics Software Engineer role I had in mind builds robots.",
        "I am applying for the Principal Robotics Software Engineer role, building on my current role at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role because it builds on the role I held at Northbridge Robotics.",
    )

    def test_the_jobs_title_is_no_application_when_the_clause_says_its_held(self):
        for line in self.APPLYING_BUT_HELD:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.APPLYING_BESIDE_A_ROLE + self.JOB_TITLE_APPLIED:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])
        # A title the job's title is held at an employer on record in the same clause is still a claim.
        for line in ("In the Principal Robotics Software Engineer role at Northbridge Robotics, I built the bench.",
                     "In the Principal Robotics Software Engineer role, I built the bench at Northbridge Robotics."):
            with self.subTest(line):
                errors = self.letter_errors(line)
                self.assertTrue(any("differ from your record" in error for error in errors), errors)

    # The job's title, which the record doesn't hold, named as the application and then said to be held, in the next
    # clause or sentence, by a word pointing back at it (#420).
    APPLYING_THEN_HELD = (
        "I am applying for the Principal Robotics Software Engineer role; I held that title at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role. I have held that exact title since 2023.",
        "I am applying for the Principal Robotics Software Engineer role. It's the title I hold today.",
        "I am applying for the Principal Robotics Software Engineer role, having held it at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role, as I was one at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role and have held it for three years.",
        "I am applying for the Principal Robotics Software Engineer role, which is also my title at Northbridge Robotics.",
        "The Principal Robotics Software Engineer role is the role I hold now.",
        "The Principal Robotics Software Engineer role is the same job I do today.",
        "Your Principal Robotics Software Engineer role is exactly what I do now.",
        "I am applying for the Principal Robotics Software Engineer role. I already hold the same title.",
    )
    APPLYING_THEN_SOMETHING_ELSE = (
        "I am applying for the Principal Robotics Software Engineer role. I have held the Principal Firmware Engineer title since 2023.",
        "I am applying for the Principal Robotics Software Engineer role. I had one interview with your team last year.",
        "I am applying for the Principal Robotics Software Engineer role. I had that conversation with your recruiter.",
        "I am applying for the Principal Robotics Software Engineer role, and I have had it in mind for months.",
        "I am applying for the Principal Robotics Software Engineer role. I have never held that title.",
        "I am applying for the Principal Robotics Software Engineer role. I haven't held it before.",
        "I am applying for the Principal Robotics Software Engineer role. It's the role I want next.",
        "I am applying for the Principal Robotics Software Engineer role. I have had it on my list for weeks.",
        "I am applying for the Principal Robotics Software Engineer role. It's the role I have wanted for years.",
        "Your Principal Robotics Software Engineer role asks for motor control, which is what I do now.",
        "I am applying for the Principal Robotics Software Engineer role. That is what I do now at Northbridge Robotics.",
        "I am applying for the Principal Robotics Software Engineer role. I was Principal Firmware Engineer, and I have "
        "held that title since 2023.",
    )

    def test_the_jobs_title_said_to_be_held_in_the_next_clause_or_sentence_is_a_claim(self):
        for line in self.APPLYING_THEN_HELD:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.APPLYING_THEN_SOMETHING_ELSE:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])

    def test_the_jobs_title_held_at_another_employer_is_held_to_the_record(self):
        # Senior Firmware Engineer is held at Northbridge Robotics only, so the application can't say it was held at
        # Lakeshore Instruments or at an employer the record doesn't have (#420).
        target = ("Acme Robotics", "Senior Firmware Engineer")

        def errors_of(line):
            letter = LETTER.replace("I would welcome a conversation", f"{line}\n\nI would welcome a conversation")
            return (checks.check_drafts({"cover-letter.md": letter}, CFG, SOURCES, MASTER, *target)["cover-letter.md"][0],
                    checks.check_text(line, "answer", CFG, SOURCES, *target, record=MASTER)[0])
        for line in ("I am applying for the Senior Firmware Engineer role, which I held at Lakeshore Instruments.",
                     "I am applying for the Senior Firmware Engineer role, a title I held at Lakeshore Instruments.",
                     "I am applying for the Senior Firmware Engineer role, which I held at Globex Automation.",
                     "I am applying for the Senior Firmware Engineer role, a title I held at Globex Automation.",
                     "I am applying for the Senior Firmware Engineer role; I held that title at Globex Automation.",
                     "I am applying for the Senior Firmware Engineer role, which I held at Acme Robotics."):
            with self.subTest(line):
                for errors in errors_of(line):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in ("I am applying for the Senior Firmware Engineer role, which I held at Northbridge Robotics.",
                     "I am applying for the Senior Firmware Engineer role; I held that title at Northbridge Robotics.",
                     "I am applying for the Senior Firmware Engineer role, a title I held from 2017 to 2020.",
                     "I am applying for the Senior Firmware Engineer role. Before that I was Embedded Software Engineer, "
                     "and I held that title at Lakeshore Instruments."):
            with self.subTest(line):
                for errors in errors_of(line):
                    self.assertEqual(errors, [])

    # A title before "experience", after "my" or "years of", or opening a resume's bullet, claims it (#400).
    TITLE_EXPERIENCE = (
        ("letter", "My Principal Robotics Software Engineer experience makes me a fit."),
        ("letter", "I bring years of Principal Robotics Software Engineer experience."),
        ("letter", "My VP of Engineering experience makes me a fit."),
        ("letter", "My Director of Firmware experience makes me a fit."),
        ("answer", "My Principal Robotics Software Engineer experience makes me a fit."),
        ("answer", "I bring years of Principal Robotics Software Engineer experience."),
        ("resume", "- 6 years of Principal Robotics Software Engineer experience."),
        ("resume", "- Engineering director experience on 3 robot launches."),
        ("resume", "- 6 years of VP of Engineering experience."),
    )
    TITLE_EXPERIENCE_RIGHT = (
        ("letter", "My Principal Firmware Engineer experience makes me a fit."),
        ("letter", "My firmware experience makes me a fit."),
        ("letter", "My Northbridge Robotics experience makes me a fit."),
        ("resume", "- Firmware Engineering Manager experience on 3 robot launches."),
        ("answer", "My motor-control experience fits the Principal Robotics Software Engineer role."),
    )

    def test_a_title_before_experience_is_a_claim(self):
        for kind, line in self.TITLE_EXPERIENCE + self.TITLE_EXPERIENCE_RIGHT:
            with self.subTest(line, kind=kind):
                if kind == "letter":
                    errors = self.letter_errors(line)
                elif kind == "answer":
                    errors = self.answer_errors(line)
                else:
                    errors = resume_check(line, title=LETTER_ROLE[1], company=LETTER_ROLE[0])[0]
                if (kind, line) in self.TITLE_EXPERIENCE:
                    self.assertTrue(any("doesn't hold" in error for error in errors), errors)
                else:
                    self.assertEqual(errors, [])

    def test_the_new_readings_of_a_long_line_take_linear_time(self):
        # #398, #400, #401 and #402 read a few words around each title, employer and claim, so a 285,000-character line
        # still costs a few seconds. Timed as a ratio, since a slow runner took 15 s at 285,000 characters.
        company, title = LETTER_ROLE
        units = ["Principal Robotics Software Engineer role, which I held and ",
                 "My VP of Engineering experience and my ",
                 "Globex Automation, where I was Senior Firmware Engineer, and ",
                 "7 years as Principal Firmware Engineer and Senior Firmware Engineer into 2023 and ",
                 "I can't count how many field failures I reproduced and ",
                 "Who hasn't reproduced field failures and "]
        for unit in units:
            def read(n: int, unit: str = unit) -> None:
                line = unit * (n // len(unit))
                checks.check_text(line, "answer", CFG, SOURCES, company, title, record=MASTER)
                checks.check_text(RESUME + f"\n- {line}\n", "resume", CFG, SOURCES, company, title)
            with self.subTest(unit):
                assert_linear(self, read, 36_000)

    def test_the_readings_of_this_round_take_linear_time_on_a_long_line(self):
        # #420, #422, #423 and #425 read a few words around each title, date, employer and claim, so a 285,000-character
        # line still costs a few seconds. Timed as a ratio, since a slow runner took 15 s at 285,000 characters.
        company, title = LETTER_ROLE
        units = ["Principal Robotics Software Engineer role. I have held that title and ",
                 "Senior Firmware Engineer role, which I held at Globex Automation and ",
                 "I wasn't Firmware Engineering Manager until 2023 and for 60 months and ",
                 "Not everyone has ISO 26262 certification, but I do and ",
                 "I wouldn't trade my ISO 26262 certification and no ISO 26262 audit stumped me so ",
                 "It was at Globex Automation that On Globex's lab At globex, I was Senior Firmware Engineer ",
                 "On Globex On Globex's Big ", "It Was At A B C D E F G H I J K L M N O P Q R S T U V W X Y Z "]
        for unit in units:
            def read(n: int, unit: str = unit) -> None:
                line = unit * (n // len(unit))
                checks.check_text(line, "answer", CFG, SOURCES, company, title, record=MASTER)
                checks.check_text(RESUME + f"\n- {line}\n", "resume", CFG, SOURCES, company, title)
            with self.subTest(unit):
                assert_linear(self, read, 36_000)

    # The employer as the subject before a relative clause, or before "had me as" (#401).
    EMPLOYER_BEFORE_CLAUSE = (
        "Acme Robotics, where I was Senior Firmware Engineer, taught me CAN.",
        "Acme Robotics had me as its Senior Firmware Engineer for three years.",
        "Globex Automation, where I worked as Senior Firmware Engineer, taught me CAN.",
        "Globex Automation (where I was Senior Firmware Engineer) taught me CAN.",
        "Globex Automation had me as Senior Firmware Engineer.",
        "Globex Automation, where I served as Senior Firmware Engineer from 2017 to 2020, taught me CAN.",
    )
    EMPLOYER_BEFORE_CLAUSE_RIGHT = (
        "Northbridge Robotics, where I was Senior Firmware Engineer, taught me CAN.",
        "Northbridge Robotics had me as its Senior Firmware Engineer for three years.",
        "I moved to Madison, where I was Senior Firmware Engineer at Northbridge Robotics.",
        "Acme Robotics, where I hope to work as Principal Robotics Software Engineer, builds warehouse robots.",
    )

    def test_an_employer_before_a_where_clause_or_had_me_as_is_the_titles(self):
        for line in self.EMPLOYER_BEFORE_CLAUSE:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("isn't an employer on your record" in error for error in errors), errors)
        for line in self.EMPLOYER_BEFORE_CLAUSE_RIGHT:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])
        # A place after "in" or "to" is no employer, whatever the sources say of it.
        for line in ("In Boston, where I was Senior Firmware Engineer, I built a test bench.",
                     "I moved to Boston, where I was Senior Firmware Engineer, and built a test bench."):
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertFalse([error for error in errors if "differ from your record" in error], errors)

    # The record holds Senior Firmware Engineer only at Northbridge Robotics: an employer it doesn't have, named in
    # "X is where I was", a cleft, "my employer when", a secondment, in lowercase, before a lab, or after "a startup
    # called", pairs with the title (#425).
    EMPLOYER_IN_MORE_FORMS = (
        "Globex Automation is where I was Senior Firmware Engineer.",
        "It was at Globex Automation that I was Senior Firmware Engineer.",
        "It was Globex Automation that hired me as Senior Firmware Engineer.",
        "Globex Automation was my employer when I was Senior Firmware Engineer.",
        "I was seconded to Globex Automation as Senior Firmware Engineer.",
        "I was on loan to Globex Automation as Senior Firmware Engineer.",
        "At globex automation, I was Senior Firmware Engineer.",
        "At Globex's robotics lab, I was Senior Firmware Engineer.",
        "I was a Senior Firmware Engineer at a startup called Globex Automation.",
    )
    EMPLOYER_IN_MORE_FORMS_RIGHT = (
        "Northbridge Robotics is where I was Senior Firmware Engineer.",
        "It was at Northbridge Robotics that I was Senior Firmware Engineer.",
        "It was Northbridge Robotics that hired me as Senior Firmware Engineer.",
        "Northbridge Robotics was my employer when I was Senior Firmware Engineer.",
        "At northbridge robotics, I was Senior Firmware Engineer.",
        "At northbridge, I was Senior Firmware Engineer.",
        "At Northbridge's robotics lab, I was Senior Firmware Engineer.",
        "At first, I was Senior Firmware Engineer at Northbridge Robotics.",
        "At that point, I was Senior Firmware Engineer at Northbridge Robotics.",
        "Madison is where I was Senior Firmware Engineer at Northbridge Robotics.",
        "It was Claude Code that made me a better Senior Firmware Engineer at Northbridge Robotics.",
        "It was Claude Code that made me a better Senior Firmware Engineer.",
        "At bottom, I was a Senior Firmware Engineer at heart.",
    )

    def test_an_unrecorded_employer_pairs_with_a_title_in_more_forms(self):
        for line in self.EMPLOYER_IN_MORE_FORMS:
            with self.subTest(line):
                for errors in (self.letter_errors(line), self.answer_errors(line)):
                    self.assertTrue(any("isn't an employer on your record" in error for error in errors), errors)
        for line in self.EMPLOYER_IN_MORE_FORMS_RIGHT:
            with self.subTest(line):
                self.assertEqual(self.letter_errors(line), [])
                self.assertEqual(self.answer_errors(line), [])
        # One on record that held no such title is named too.
        for line in ("Lakeshore Instruments is where I was Senior Firmware Engineer.",
                     "It was at Lakeshore Instruments that I was Senior Firmware Engineer."):
            with self.subTest(line):
                errors = self.letter_errors(line)
                self.assertTrue(any("differ from your record" in error for error in errors), errors)

    def test_the_jobs_title_at_the_company_is_no_past_role_when_its_held_elsewhere(self):
        # The candidate holds the job's own title at an employer on record, and still never worked at the company.
        title = ("Nordlicht Logistics", "Senior Firmware Engineer")
        for line in ("I was Senior Firmware Engineer at Nordlicht Logistics.",
                     "As a former Senior Firmware Engineer at Nordlicht Logistics, I know your stack.",
                     "I previously worked at Nordlicht Logistics as Senior Firmware Engineer."):
            with self.subTest(line):
                errors = checks.check_text(line, "answer", CFG, SOURCES, *title, record=MASTER)[0]
                self.assertTrue(any("differ from your record" in error for error in errors), errors)
        self.assertEqual(checks.check_text("I am applying for the Senior Firmware Engineer role at Nordlicht Logistics.",
                                           "answer", CFG, SOURCES, *title, record=MASTER)[0], [])

    def resume_errors(self, line):
        return checks.check_resume_structure(RESUME.replace("## Education", f"{line}\n\n## Education"), CFG)[0]

    def letter_errors(self, line):
        letter = LETTER.replace("I would welcome a conversation", f"{line}\n\nI would welcome a conversation")
        self.assertNotEqual(letter, LETTER)
        return checks.check_drafts({"cover-letter.md": letter}, CFG, SOURCES, MASTER, *LETTER_ROLE)["cover-letter.md"][0]

    def test_a_role_line_in_any_form_is_held_to_the_record(self):
        for line in self.FALSE:
            with self.subTest(line):
                for errors in (self.resume_errors(line), self.letter_errors(line)):
                    self.assertTrue(any("differ from your record" in error for error in errors), errors)
        for line in self.TRUE + self.PROSE:
            with self.subTest(line):
                self.assertEqual(self.resume_errors(line), [])
                self.assertEqual(self.letter_errors(line), [])

    def test_a_licence_under_certifications_is_held_to_the_records_licences_not_its_roles(self):
        # #459: a licence with the year it was granted reads as a licence held, under a heading that lists them, and
        # passes as the master resume lists it there. Anywhere else it reads as a role, as do the parts it doesn't hold.
        for licence in ("- Registered Nurse (NMC), 2012 – present", "- Certified Public Accountant (CPA), 2015",
                        "- Professional Engineer (PE), Ohio, 2019", "- Licensed Clinical Social Worker, 2018",
                        "- Registered Dietitian, 2014"):
            for heading in ("## Certifications", "## Licenses and Certifications", "## Licences & Registrations",
                            "## Professional Accreditations"):
                master = MASTER.replace("## Education", f"{heading}\n{licence}\n\n## Education")
                with self.subTest(licence, heading=heading):
                    self.assertEqual(checks.check_resume_structure(master, CFG, master)[0], [])
                    self.assertEqual(checks.check_resume_structure(
                        RESUME.replace("## Education", f"## Certifications\n{licence}\n\n## Education"), CFG, master)[0], [])
                    title, *_rest = checks._role_parts(licence)
                    for draft in (RESUME.replace("## Education", f"{licence}\n\n## Education"),
                                  RESUME.replace("## Education", f"## Certifications\n{licence.replace('20', '19', 1)}\n\n## Education"),
                                  RESUME.replace("## Education", f"## Certifications\n- {title}, Northbridge Robotics, 2012\n\n## Education"),
                                  RESUME.replace("## Education", f"{heading}\n- Principal Firmware Engineer, 2012 – 2017\n\n## Education")):
                        errors = checks.check_resume_structure(draft, CFG, master)[0]
                        self.assertTrue(any("differ from your record" in error for error in errors), (draft, errors))
                    # Under another heading, the message says where it passes.
                    errors = checks.check_resume_structure(RESUME.replace("## Education", f"{licence}\n\n## Education"), CFG, master)[0]
                    self.assertIn("lists it as a licence, so put it under a heading for them", errors[0])
        # A licence the record doesn't list is held to its roles, under any heading.
        draft = RESUME.replace("## Education", "## Certifications\n- Registered Nurse (NMC), 2012 – present\n\n## Education")
        self.assertTrue(any("differ from your record" in error for error in checks.check_resume_structure(draft, CFG)[0]))

    def test_a_line_of_the_masters_own_that_reads_as_a_role_says_the_way_past(self):
        line = "- Quillmesh Free Clinic, vaccination nurse, 2021"
        extra = lambda resume, said=line: resume.replace("## Education", f"## Volunteer Work\n{said}\n\n## Education")
        for draft in (extra(MASTER), extra(RESUME)):  # The master itself, and a draft that copies it.
            errors = checks.check_resume_structure(draft, CFG, extra(MASTER))[0]
            self.assertEqual(len(errors), 1, errors)
            self.assertIn("If it was a job, add it under Work history. If it wasn't, such as volunteer work, write it as a sentence", errors[0])
            told = findings.for_claude(errors[0])  # Which may change no record of yours.
            self.assertNotIn("Work history", told)
            self.assertIn('heads no role with it. Write it as a sentence, as in "Volunteer usher', told)
        for said in ("- Vaccination nurse at the Quillmesh Free Clinic in 2021", "- Volunteer usher at the Riverside Theatre in 2021"):
            self.assertEqual(checks.check_resume_structure(extra(MASTER, said), CFG, extra(MASTER, said))[0], [])
        # A line only a draft has is blocked as before, with no such way past.
        errors = checks.check_resume_structure(extra(RESUME), CFG, MASTER)[0]
        self.assertEqual(errors, [f"Employer, title or dates differ from your record: {line!r}"])

    def test_a_licence_only_the_fact_bank_lists_says_where_it_has_to_be(self):
        # #475: a licence in facts.md but not the master resume was blocked under Certifications with no word of why.
        # Only the master resume vouches for a line shaped like a role, so it's still blocked, and says to add it there.
        licence = "- Registered Nurse (NMC), 2012 – present"
        facts_md = (store.ROOT / checks.FACTS_FILE).read_text(encoding="utf-8")
        for facts in (facts_md.replace("- **Certifications:** Certified ScrumMaster",
                                       "- **Certifications:** Certified ScrumMaster; Registered Nurse (NMC), 2012 – present"),
                      facts_md.replace("- **Certifications:** Certified ScrumMaster",
                                       "- **Certifications:**\n  - Registered Nurse (NMC), 2012 – present"),
                      facts_md.replace("## Robotics and firmware", f"## Licences\n{licence}\n\n## Robotics and firmware")):
            self.assertNotEqual(facts, facts_md)
            for heading in ("## Certifications", "## Experience extras"):
                draft = RESUME.replace("## Education", f"{heading}\n{licence}\n\n## Education")
                with self.subTest(facts=facts[-300:], heading=heading):
                    errors = checks.check_resume_structure(draft, CFG, MASTER, facts=facts)[0]
                    self.assertEqual(len(errors), 1, errors)
                    self.assertIn("differ from your record", errors[0])
                    self.assertIn("Your fact bank lists it as a licence", errors[0])
                    self.assertIn("master resume", errors[0])
        # One the fact bank doesn't list as a licence gets no such word, nor does a role the fact bank lists elsewhere.
        for line in ("- Registered Nurse (NMC), 2010 – present", "- Certified ScrumMaster, Northbridge Robotics, 2012 – 2017"):
            draft = RESUME.replace("## Education", f"## Certifications\n{line}\n\n## Education")
            with self.subTest(line):
                errors = checks.check_resume_structure(draft, CFG, MASTER, facts=facts_md.replace(
                    "## Robotics and firmware", f"## Licences\n{licence}\n\n## Robotics and firmware"))[0]
                self.assertTrue(errors)
                self.assertFalse(any("fact bank lists it" in error for error in errors), errors)

    def test_a_letters_role_headings_are_held_to_the_record(self):
        lakeshore = "### Lakeshore Instruments | Aug 2012 – Jun 2017"
        for headings, found in ((f"{lakeshore}\n#### Principal Firmware Engineer | Milwaukee, WI | Aug 2012 – Jun 2017", "differ from your record"),
                                (f"{lakeshore}\n#### Principal Firmware Engineer | Madison, WI | Jan 2023 – Oct 2026", "sits under")):
            with self.subTest(headings):
                errors = self.letter_errors(headings)
                self.assertTrue(any(found in error for error in errors), errors)
        # A role as the record has it is fine, and a letter isn't warned for the roles it leaves out.
        errors, warnings = checks.check_drafts(
            {"cover-letter.md": LETTER.rstrip() + f"\n\n{lakeshore}\n#### Embedded Software Engineer | Milwaukee, WI | Aug 2012 – Jun 2017\n"},
            CFG, SOURCES, MASTER, *LETTER_ROLE)["cover-letter.md"]
        self.assertEqual(errors, [])
        self.assertFalse([warning for warning in warnings if "timeline" in warning], warnings)


class Denials(unittest.TestCase):
    """A sentence that denies an unsupported claim is set aside from the claims check, but its numbers still need a
    source: the fact bank, or the line under "Unsupported" it denies (#284)."""

    def test_a_number_in_a_denial_needs_a_source(self):
        for line in ("- Never reproduced fewer than 400 field failures in a quarter.",
                     "- I have not reproduced 400 field failures in simulation."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                # "Never ... fewer than" claims 400 or more, which is blocked as a claim before its number is read.
                self.assertTrue(any("doesn't hold: 400" in error or "unsupported claim" in error and "400" in error
                                    for error in errors), errors)

    def test_a_denials_numbers_are_only_those_of_the_line_it_denies(self):
        # A number borrowed from another fact, or from another line under "Unsupported", would let a misread denial
        # hide its claim, as "never fewer than 212" claims 212 or more (#326).
        for line, number in (("- Never reproduced fewer than 212 field failures in a quarter.", "212"),
                             ("- Never reproduced fewer than 60 field failures in simulation", "60"),
                             ("- Never reproduced fewer than 26262 field failures", "26262")):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any(f"doesn't hold: {number}" in error and "denies" in error
                                    or "unsupported claim" in error for error in errors), errors)
        for line in ("- I have not reproduced 212 field failures in simulation.", "- I have not reproduced 26262 field failures."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("doesn't hold" in error and "denies" in error for error in errors), errors)
        for line in ("- I have not worked under ISO 26262.", "- No ISO 26262 experience."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])

    def test_a_double_negative_is_a_claim(self):
        for line in ("- No field failures went unreproduced in simulation.",
                     "- Not once missed: reproduced every field failure in simulation.",
                     "- Never left a field failure non-reproducible in simulation.",
                     # A comparison with a number claims at least, or at most, that many.
                     "- Never reproduced fewer than field failures, 212 a quarter, in simulation.",
                     "- I have not reproduced more than a few field failures in simulation."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)

    def test_two_negatives_anywhere_before_the_claim_make_it(self):
        # A second negative, in its own word or before the claim, cancels the first: each of these claims field
        # failures reproduced in simulation, or a safety certification, which facts.md lists as unsupported (#354).
        for line in ("- There were no field failures that weren't reproduced in simulation.",
                     "- No field failures I could not reproduce in simulation.",
                     "- No field failures failed to be reproduced in simulation.",
                     "- Never not reproduced field failures in simulation.",
                     "- No field failure stayed un-reproduced in simulation.",
                     "- No field failures went irreproducible in simulation.",
                     "- Not under 60 field failures reproduced in simulation.",
                     "- At no point failed to reproduce field failures in simulation.",
                     "- Never once failed to reproduce field failures in simulation.",
                     "- There was no field failure I couldn't reproduce in simulation.",
                     "- Never short of reproducing field failures in simulation.",
                     "- Never lacked ISO 26262 safety certification.",
                     "- Not lacking safety certification.",
                     "- No project lacked safety certification.",
                     "- No field failures escaped reproduction in simulation.",
                     # Found by an adversarial pass: a new subject, or a word that denies, doesn't start a new clause.
                     "- Never have I not reproduced field failures in simulation.",
                     "- It is untrue that I have not reproduced field failures in simulation.",
                     "- No field failure was beyond reproduction in simulation.",
                     "- I don't lack ISO 26262 experience."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
        errors, _ = resume_check("- Never once failed to reproduce field failures in simulation.")
        self.assertTrue(any("one plain negative" in error for error in errors), errors)
        # One negative, or one in a clause of its own, still denies.
        for line in ("- I have not worked under ISO 26262.",
                     "- No ISO 26262 experience.",
                     "- I have no ISO 26262 experience and no safety certification.",
                     "- Without a budget for it, I have not reproduced field failures in simulation.",
                     "- I have never held a safety certification.",
                     "- No safety certification yet."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])

    def test_a_negative_before_a_word_for_difficulty_or_inexperience_is_a_claim(self):
        # Each affirms what facts.md lists as unsupported, as "no stranger to" does (#382).
        for line in ("- Never had trouble reproducing field failures in simulation.",
                     "- Never struggled to reproduce field failures in simulation.",
                     "- Never hesitated to reproduce field failures in simulation.",
                     "- Not inexperienced in safety certification.",
                     "- No newcomer to safety certification.",
                     "- Never short on safety certification experience.",
                     "- Not a beginner at safety certification.",
                     "- No gaps in safety certification.",
                     "- Never had any difficulty reproducing field failures in simulation.",
                     "- Not a novice at safety certification.",
                     "- Never shied away from safety certification.",
                     "- Never afraid of safety certification work.",
                     "- Not unacquainted with safety certification.",
                     "- Never reluctant to reproduce field failures in simulation.",
                     "- No shortage of safety certification experience."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
        errors, _ = resume_check("- Never had trouble reproducing field failures in simulation.")
        self.assertTrue(any("never had trouble" in error and "one plain negative" in error for error in errors), errors)
        # One negative still denies, a word that only looks like one included, and so does one before a claim whose own
        # words are about a gap.
        cfg = {**CFG, "guard": {**CFG["guard"], "unsupported": CFG["guard"]["unsupported"] + ["gap analys[ie]s"]}}
        self.assertEqual(resume_check("- I have not led a gap analysis.", cfg=cfg)[0], [])
        for line in ("- I have not troubleshot field failures in simulation.",
                     "- I have no safety certification, a gap I am closing.",
                     "- I have never held a safety certification.",
                     "- I have not reproduced field failures in simulation."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])

    def test_a_contraction_denies(self):
        # "n't\b" in a TOML basic string is "n't" and a backspace, so a contraction never denied anything (#377).
        for line in ("- I haven't worked under ISO 26262.", "- I didn't hold a safety certification.",
                     "- I don't have ISO 26262 experience.", "- I haven't reproduced field failures in simulation yet."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])
        # A second negative after the claim, about it, still affirms it, now that "haven't" denies.
        for line in ("- I haven't met an ISO 26262 audit I couldn't pass.",
                     "- I haven't seen a safety certification that I couldn't earn.",
                     "- There's no ISO 26262 audit we haven't passed."):
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
        for line in ("- I haven't worked under ISO 26262, and I don't claim to.",
                     "- I haven't worked under ISO 26262 and I don't claim to.",
                     "- I have not worked under ISO 26262 that I know of."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])
        raw = tomllib.loads((store.EXAMPLE_ROOT / "profile" / "search.toml").read_text(encoding="utf-8"))
        self.assertIn("n't\\b", raw["guard"]["disclaimers"])
        # A workspace copied from the example before the fix reads as it was written.
        old = store.parse_config('[guard]\ndisclaimers = [\'\\bnot\\b\', "n\'t\\b"]\n', "search.toml")
        self.assertEqual(old["guard"]["disclaimers"], ["\\bnot\\b", "n't\\b"])
        errors, _ = checks.check_text(RESUME + "\n- I haven't worked under ISO 26262.\n", "resume",
                                      {**CFG, "guard": {**CFG["guard"], **old["guard"]}}, SOURCES, "Acme", "Principal Engineer")
        self.assertEqual(errors, [])

    # Each affirms what facts.md lists as unsupported: a negated verb of forgetting, regretting, counting, waiting,
    # expecting, doubting or worrying, a word for difficulty after a negative, a lapse after one, a lie, and a question
    # with a negative in it (#398).
    AFFIRMING_IDIOMS = (
        "I can't count how many field failures I reproduced in simulation.",
        "I haven't forgotten my ISO 26262 certification.",
        "I have not forgotten my ISO 26262 certification.",
        "I don't regret earning my ISO 26262 certification.",
        "I didn't expect to reproduce field failures in simulation so often.",
        "I can't wait to keep reproducing field failures in simulation.",
        "I never expected to reproduce field failures in simulation so often.",
        "I'd be lying if I said I hadn't reproduced field failures in simulation.",
        "Isn't reproducing field failures in simulation what I did every week?",
        "Who hasn't reproduced field failures? I did it weekly.",
        "I never let my ISO 26262 certification lapse.",
        "I never once let a safety certification expire.",
        "I never doubted my safety certification would help.",
        "Never had a problem reproducing field failures.",
        "Never had an issue reproducing field failures.",
        "I never worried about reproducing field failures.",
        "I have no problem reproducing field failures in simulation.",
        "- No problem reproducing field failures in simulation.",
        "- No issues reproducing field failures in simulation.",
        "- Not a problem to reproduce field failures in simulation.",
        "- Never a problem reproducing field failures in simulation.",
        "- No challenge reproducing field failures in simulation.",
        "- No problem with safety certification.",
        "- Not green in safety certification.",
        "- Never found safety certification hard.",
        "- I haven’t forgotten my ISO 26262 certification.",
    )
    # One plain negative still denies, beside words that only look like those.
    PLAIN_DENIALS = (
        "- I have not worked under ISO 26262 or other hard real-time standards.",
        "- I have not held a safety certification, which is hard to earn.",
        "- I haven't worked under ISO 26262, and I don't expect the role needs it.",
        "- I have not built greenfield ISO 26262 programs.",
        "- I have not reproduced field failures in simulation; the challenge is the data.",
        "I haven't worked under ISO 26262, would that matter for this role?",
        "I have not held a safety certification. Is that a requirement?",
        "- I don't count safety certification among my skills.",
        "- My strengths don't lie in safety certification.",
        "- No green-energy or safety certification work.",
        "- I have not handled issues in ISO 26262 audits.",
        "- I wasn't expected to hold safety certification.",
        "- I was never expected to hold safety certification.",
    )

    def test_an_idiom_that_affirms_with_a_negative_is_a_claim(self):
        for line in self.AFFIRMING_IDIOMS:
            with self.subTest(line):
                errors, _ = resume_check(line)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
                errors, _ = letter_check(LETTER.replace(CLOSING, line.removeprefix("- ") + " " + CLOSING))
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
                # The Off limits test box reads it as the draft's check does.
                self.assertTrue(checks.explain(line, CFG["guard"])["blocked"], line)
        for line in self.PLAIN_DENIALS:
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])
                self.assertFalse(checks.explain(line, CFG["guard"])["blocked"], line)
        errors, _ = resume_check("- Who hasn't reproduced field failures? I did it weekly.")
        self.assertTrue(any("question" in error for error in errors), errors)

    # Each claims what facts.md lists as unsupported, with the negative on others, on losing the claim or on what it
    # never did to you (#423).
    NEGATIVE_ELSEWHERE = (
        "Not everyone has ISO 26262 certification, but I do.",
        "Many candidates don't have ISO 26262 certification. I do.",
        "Others lack ISO 26262 certification; I don't.",
        "Few engineers have safety certification, and I do too.",
        "I never had ISO 26262 certification before, but now I do.",
        "I wouldn't trade my ISO 26262 certification for anything.",
        "Without my ISO 26262 certification, I couldn't have led the audit.",
        "No ISO 26262 audit has ever stumped me.",
        "Not one ISO 26262 audit got past me.",
        "No ISO 26262 audit ever got the better of me.",
        "I never tire of reproducing field failures in simulation.",
        "I never got tired of reproducing field failures in simulation.",
        "I'd be remiss not to mention my ISO 26262 certification.",
        "I don't take my ISO 26262 certification lightly.",
        "I would never give up my safety certification.",
        "I haven't met an ISO 26262 audit as a lead that I couldn't pass.",
        "I never took my safety certification for granted.",
        "Most teams don't use ISO 26262; we do.",
        # #476: a denial taken back later in its sentence, and praise in a negative before a word for difficulty.
        "I don't have ISO 26262 certification that I earned in 2019.",
        "I lack ISO 26262 certification, but I do have it in practice.",
        "I have had no ISO 26262 issues.",
    )
    # One plain negative, followed by "so" or "as" and a word for difficulty about something else, denies (#423). So do
    # negatives on others with a denial of your own, and a certification you're still working on.
    PLAIN_DENIALS_WITH_DIFFICULTY = (
        "I have never worked under ISO 26262 so it would be a stretch.",
        "I have not worked under ISO 26262 so audits would be hard at first.",
        "I have not reproduced field failures in simulation as the logs were too hard to get.",
        "I never had safety certification so it was a problem in one bid.",
        "I have not held a safety certification, since the exam is hard to schedule.",
        "Many candidates have ISO 26262 certification; I don't.",
        "Not every role needs ISO 26262 certification, and I don't have it.",
        "Many candidates don't have ISO 26262 certification. I don't either.",
        "I haven't finished my ISO 26262 certification.",
        "I have not completed my safety certification yet.",
        "I don't have my ISO 26262 certification yet.",
        "No ISO 26262 audit has involved me.",
        "I haven't taken my ISO 26262 exam yet.",
        "I don't have ISO 26262 experience, but I will.",
        "I didn't take the ISO 26262 course lightly.",
        "I have not worked under ISO 26262, but I do know what it asks of firmware.",
        "I have no ISO 26262 experience. I do, however, know what it asks of firmware.",
        # #476: what you'd like or could do with it, or what others had, after a denial, still denies.
        "I don't have ISO 26262 certification, but I'd like to earn it.",
        "I don't have ISO 26262 certification that I could point to.",
        "I don't have ISO 26262 certification, but I have worked with teams that had it.",
        "I have not solved ISO 26262 problems.",
    )

    def test_a_negative_on_others_or_on_losing_a_claim_makes_it(self):
        for line in self.NEGATIVE_ELSEWHERE:
            with self.subTest(line):
                errors, _ = letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
                errors, _ = checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE)
                self.assertTrue(any("unsupported claim" in error for error in errors), errors)
                self.assertTrue(checks.explain(line, CFG["guard"])["blocked"], line)
        for line in self.PLAIN_DENIALS_WITH_DIFFICULTY:
            with self.subTest(line):
                self.assertEqual(letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))[0], [])
                self.assertEqual(checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE)[0], [])
                self.assertFalse(checks.explain(line, CFG["guard"])["blocked"], line)

    # A plain lack in the first person, opening its clause, denies as "I have not" does, and so does a claim said to be
    # something you don't have, and "Neither I nor ..." (#463).
    LACKS = (
        "I lack ISO 26262 certification.",
        "I still lack ISO 26262 certification.",
        "I am missing ISO 26262 certification.",
        "I lack experience with ISO 26262.",
        "ISO 26262 certification is something I don't have.",
        "Neither I nor my team held ISO 26262 certification.",
        "I'm missing a safety certification.",
        "I currently lack formal experience with ISO 26262.",
        "Honestly, I lack ISO 26262 certification.",
        "I know CAN well, but I lack ISO 26262 experience.",
        "We lack ISO 26262 experience on my current team.",
        "Neither my team nor I have held ISO 26262 certification.",
        "Neither I nor my team has ever held ISO 26262 certification.",
        "Safety certification is something I don't have yet.",
    )
    # A lack that isn't plainly yours, isn't plain or is negated again still claims, and the message says how to deny.
    LACKS_THAT_CLAIM = (
        "Teams that lack ISO 26262 certification hire me to lead their audits.",
        "Clients who lack ISO 26262 certification hire me to run their audits.",
        "Few would say I lack ISO 26262 experience.",
        "Nobody would say I lack ISO 26262 experience.",
        "Who says I lack ISO 26262 certification?",
        "Do I lack ISO 26262 experience? No.",
        "I am missing ISO 26262 certification? Hardly.",
        "I never lack ISO 26262 support.",
        "I lack nothing in ISO 26262 experience.",
        "I lack ISO 26262 certification but have led ISO 26262 audits.",
        "ISO 26262 certification is something I don't lack.",
        "ISO 26262 certification is something I don't have to prove.",
        "Neither I nor my team ever failed an ISO 26262 audit.",
        "Neither I nor my team lacked ISO 26262 certification.",
        "I lack ISO 26262 certification like I lack a pulse.",
        "I lack ISO 26262 certification as much as I lack firmware skills.",
        "I'm missing ISO 26262 certification like I'm missing a pulse.",
    )

    def test_a_plain_lack_of_your_own_denies(self):
        for line in self.LACKS:
            with self.subTest(line):
                self.assertEqual(letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))[0], [])
                self.assertEqual(checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE)[0], [])
                self.assertEqual(resume_check("- " + line)[0], [])
                self.assertFalse(checks.explain(line, CFG["guard"])["blocked"], line)
        for line in self.LACKS_THAT_CLAIM:
            with self.subTest(line):
                for errors in (letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))[0],
                               checks.check_text(line, "answer", CFG, SOURCES, *LETTER_ROLE)[0]):
                    claimed = [error for error in errors if "unsupported claim" in error]
                    self.assertEqual(len(claimed), 1, errors)
                    self.assertTrue("\"I don't have ...\"" in claimed[0] or "one plain negative" in claimed[0], claimed)
                self.assertTrue(checks.explain(line, CFG["guard"])["blocked"], line)
        # A claim with no negative in it isn't told how to deny one, nor is one with a word that only negates a little.
        for line in ("I led ISO 26262 audits.", "I led ISO 26262 audits to avoid recalls."):
            with self.subTest(line):
                errors, _ = letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))
                self.assertEqual([error for error in errors if "unsupported claim" in error],
                                 [f"Cover letter makes an unsupported claim: {line!r}"])

    def test_a_claim_is_reported_once(self):
        # The plain finding and the one saying why the denial makes the claim were both given for one line (#423).
        for line in ("Never had an issue with ISO 26262 audits.", "Never had an issue reproducing field failures.",
                     "I led ISO 26262 audits and I can't count how many field failures I reproduced in simulation."):
            with self.subTest(line):
                errors, _ = letter_check(LETTER.replace(CLOSING, line + " " + CLOSING))
                claimed = [error for error in errors if "unsupported claim" in error]
                self.assertEqual(len(claimed), 1, claimed)
                errors, _ = resume_check("- " + line)
                claimed = [error for error in errors if "unsupported claim" in error]
                self.assertEqual(len(claimed), 1, claimed)
        # A denial elsewhere in the letter of what that line claims still denies, and isn't reported for the claim. The
        # line's negative doesn't deny it, so the message says how to (#463).
        letter = LETTER.replace(CLOSING, "I have not worked under ISO 26262. Never had an issue with ISO 26262 audits. " + CLOSING)
        errors, _ = letter_check(letter)
        self.assertEqual([error for error in errors if "unsupported claim" in error],
                         ["Cover letter makes an unsupported claim: 'Never had an issue with ISO 26262 audits.'" + checks.PLAINLY])

    def test_the_test_box_reads_a_double_negative_as_the_draft_does(self):
        # "Never had trouble" was a denial in the box and a claim in every draft (#398).
        guard = {"forbidden": [], "unsupported": ["Spark in production"], "disclaimers": ["\\bnever\\b", "\\bnot\\b"]}
        seen = checks.explain("Never had trouble with Spark in production.", guard)
        self.assertEqual([hit["kind"] for hit in seen["hits"]], ["claim"])
        self.assertTrue(seen["blocked"])
        seen = checks.explain("I have never run Spark in production.", guard)
        self.assertEqual([hit["kind"] for hit in seen["hits"]], ["denied"])
        self.assertFalse(seen["blocked"])

    def test_a_typographic_apostrophe_denies_as_a_straight_one_does(self):
        # Word, Google Docs and a pasted master letter write ’, and the example's "n't\b" has only ' (#408).
        for line in ("- I haven’t worked under ISO 26262.", "- I didn’t do safety certification.",
                     "- I haven’t reproduced field failures in simulation yet."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])
                self.assertFalse(checks.explain(line, CFG["guard"])["blocked"])
        self.assertEqual(letter_check(LETTER.replace(CLOSING, "I haven’t worked under ISO 26262 yet. " + CLOSING))[0], [])
        # And a second negative after it still affirms the claim.
        errors, _ = resume_check("- I haven’t met an ISO 26262 audit I couldn’t pass.")
        self.assertTrue(any("unsupported claim" in error for error in errors), errors)

    def test_a_denial_may_use_the_numbers_it_denies_or_the_facts_hold(self):
        for line in ("- I have not worked under ISO 26262.",
                     "- I have not reproduced field failures in simulation, only on the 212-test bench."):
            with self.subTest(line):
                self.assertEqual(resume_check(line)[0], [])


class SignOff(unittest.TestCase):
    """A letter signs with the name it opens with, the one in Name and contact (#387)."""

    def test_a_letter_signed_with_another_name_is_blocked(self):
        name = CFG["candidate"]["name"]
        self.assertTrue(LETTER.rstrip().endswith(name), LETTER[-60:])
        for signed in ("Sincerely,\n\nAlex Rivera-Old", "Best,\nJordan Rivera", "Best, Jordan Rivera"):
            with self.subTest(signed):
                letter = LETTER.rstrip()[:-len(name)].rstrip().removesuffix("Sincerely,").rstrip() + f"\n\n{signed}\n"
                errors, _ = letter_check(letter)
                self.assertTrue(any("signs off as" in error and name in error for error in errors), errors)
        for signed in (f"Sincerely,\n\n{name}", f"Best, {name}", "Best,\nAlex", f"Thanks,\n\n**{name}**"):
            with self.subTest(signed):
                letter = LETTER.rstrip()[:-len(name)].rstrip().removesuffix("Sincerely,").rstrip() + f"\n\n{signed}\n"
                self.assertEqual(letter_check(letter)[0], [])
        # The master letter is held to it too.
        from pyrite import doctor
        self.assertIn("a sign-off signed 'Jordan Rivera', not 'Alex Rivera'",
                      doctor.master_problems(LETTER.replace(f"\n{name}", "\nJordan Rivera").replace("# Jordan Rivera", f"# {name}"),
                                             "letter", name))
        self.assertEqual(doctor.master_problems(LETTER, "letter", name), [])


    def signed(self, closing):
        name = CFG["candidate"]["name"]
        return LETTER.rstrip()[:-len(name)].rstrip().removesuffix("Sincerely,").rstrip() + f"\n\n{closing}\n"

    def test_an_old_name_after_any_closing_is_blocked(self):
        # Only a few sign-offs were known, so after any other an old name passed (#409).
        closings = ("Kindest regards,", "Warmest regards,", "Very truly yours,", "Many thanks,", "Gratefully,", "Cordially,",
                    "With appreciation,", "Warm wishes,", "Talk soon,", "Looking forward to hearing from you,",
                    "With thanks for your time,", "Sincerely,", "Hoping to hear from you soon,", "Until we speak,")
        for closing in closings:
            for old in ("Dana Lee", "Dana Lee.", "J. Rivera", "Alex Rivera-Okafor", "Alex Reyes"):
                with self.subTest(closing=closing, old=old):
                    errors, _ = letter_check(self.signed(f"{closing}\n\n{old}"))
                    self.assertTrue(any("signs off as" in error for error in errors), errors)
            with self.subTest(closing=closing, signed="own name"):
                self.assertEqual(letter_check(self.signed(f"{closing}\n\nAlex Rivera"))[0], [])
                self.assertEqual(letter_check(self.signed(f"{closing}\nAlex Rivera."))[0], [])

    def test_an_old_name_after_a_last_sentence_or_written_another_way_is_blocked(self):
        # Only a closing ending in a comma was read, so an old name after a last sentence passed (#430).
        for ending in ("Thank you for your consideration.\n\nDana Lee", "Thank you!\n\nDana Lee",
                       "I look forward to hearing from you.\n\nDana Lee", "Sincerely, Dana Lee.", "Sincerely,\n\n-- Dana Lee",
                       "Sincerely,\n\n— Dana Lee", "Sincerely,\n\ndana lee",
                       "Thank you for your consideration.\n\nDana Lee\ndana@example.com\n555-0100"):
            with self.subTest(ending):
                self.assertEqual(checks.signature(self.signed(ending)).rstrip(".").casefold(), "dana lee")
                errors, _ = letter_check(self.signed(ending))
                self.assertTrue(any("signs off as" in error for error in errors), errors)
        for ending in ("Thank you for your consideration.\n\nAlex Rivera", "Thank you!\n\nAlex Rivera", "Sincerely, Alex Rivera.",
                       "Sincerely,\n\n-- Alex Rivera", "Sincerely,\n\nalex rivera",
                       # A heading and bullets after a last paragraph are no signature.
                       "I shipped three robots.\n\nKey Projects\n- Motor control rewrite.\n- Test bench.",
                       "I shipped three robots.\n\nAlex Rivera\n\nPS: I will be in Boston next week.",
                       "Thank you for your consideration.\n\nAlex Rivera\n\nEnclosure", "I shipped three robots.\n\nEnclosures"):
            with self.subTest(ending):
                self.assertEqual(letter_check(self.signed(ending))[0], [])

    def test_an_old_name_after_a_dash_on_the_closing_line_is_blocked(self):
        # #468: only a comma after the sign-off was read on its line, so "Warm regards — Dana Lee" passed with an old name.
        letter_end = self.signed("").rstrip()
        for letter in (self.signed("Warm regards — Dana Lee"), self.signed("Kind regards - Dana Lee"),
                       self.signed("Thank you — Dana Lee"), self.signed("Best–Dana Lee"), self.signed("Thanks -- Dana Lee"),
                       self.signed("Warm regards — Dana Lee\ndana@example.com"), self.signed("Cheers — D. Lee"),
                       self.signed("Thank you — Dana Lee — Staff Engineer"), self.signed("Best — Dana Lee, Staff Engineer"),
                       f"{letter_end} Thank you — Dana Lee\n"):
            with self.subTest(letter[-60:]):
                self.assertTrue(re.match(r"D(?:ana|\.) Lee", checks.signature(letter) or ""), checks.signature(letter))
                errors, _ = letter_check(letter)
                self.assertTrue(any("signs off as 'D" in error for error in errors), errors)
        # Your own name passes, and words after a dash that aren't a name are no signature.
        for letter in (self.signed("Warm regards — Alex Rivera"), self.signed("Kind regards - Alex Rivera"),
                       f"{letter_end} Thank you — Alex Rivera\n", self.signed("Thank you — I look forward to hearing from you"),
                       f"{letter_end} I built it in Python — and it shipped\n",
                       f"{letter_end} Thank you — it was a pleasure to write\n"):
            with self.subTest(letter[-60:]):
                self.assertEqual(letter_check(letter)[0], [])

    def test_your_name_with_your_title_after_a_comma_is_no_employer(self):
        # #468: "Alex Rivera, Principal Firmware Engineer" under a sign-off read your name as the employer of the title.
        for ending in ("Kind regards,\nAlex Rivera, Principal Firmware Engineer", "Kind regards,\n\n**Alex Rivera**, Principal Firmware Engineer",
                       "Thank you for your consideration.\n\nAlex Rivera, Principal Firmware Engineer",
                       "Kind regards,\nAlex Rivera, Principal Firmware Engineer, Northbridge Robotics",
                       "Kind regards,\nAlex Rivera\nPrincipal Firmware Engineer",
                       "Sincerely,\n\nAlex Rivera — Principal Firmware Engineer", "Warm regards — Alex Rivera, Principal Firmware Engineer"):
            with self.subTest(ending):
                found = checks.check_drafts({"cover-letter.md": self.signed(ending)}, CFG, SOURCES, None, *LETTER_ROLE)
                self.assertEqual(found["cover-letter.md"][0], [])
        # A title your record doesn't hold, or one at an employer it doesn't, is still blocked beside your name.
        for ending in ("Kind regards,\nAlex Rivera, Staff Data Engineer", "Kind regards,\nAlex Rivera, Principal Firmware Engineer, Globex"):
            with self.subTest(ending):
                found = checks.check_drafts({"cover-letter.md": self.signed(ending)}, CFG, SOURCES, None, *LETTER_ROLE)
                self.assertNotEqual(found["cover-letter.md"][0], [])

    def test_a_title_after_your_name_on_the_sign_off_line_blocks_as_on_the_next(self):
        # func-signoff-title-oneline: sign-off, name and a title not on record on one line read as not saying whose the
        # title is, and only warned, and the job's own title passed.
        for ending in ("Best regards, Alex Rivera, Staff Data Engineer", "Kind regards - Alex Rivera, Staff Data Engineer",
                       "Warm regards — Alex Rivera, Staff Data Engineer", "Thank you — Alex Rivera, Staff Data Engineer",
                       "Sincerely, Alex Rivera, Staff Data Engineer", f"Best — Alex Rivera, {LETTER_ROLE[1]}",
                       f"Best regards, Alex Rivera, {LETTER_ROLE[1]}", "Kind regards,\nAlex Rivera, Staff Data Engineer"):
            with self.subTest(ending):
                found = checks.check_drafts({"cover-letter.md": self.signed(ending)}, CFG, SOURCES, None, *LETTER_ROLE)
                self.assertTrue([error for error in found["cover-letter.md"][0]
                                 if "title your record doesn't hold" in error or "reads as holding" in error])
        # Your own title after your name still passes, whatever separates the sign-off from it.
        for ending in ("Best regards, Alex Rivera, Principal Firmware Engineer", "Thank you - Alex Rivera, Principal Firmware Engineer"):
            with self.subTest(ending):
                found = checks.check_drafts({"cover-letter.md": self.signed(ending)}, CFG, SOURCES, None, *LETTER_ROLE)
                self.assertEqual(found["cover-letter.md"][0], [])

    def test_an_old_name_is_pointed_at_on_its_own_line(self):
        # The finding quoted your name too, so the draft editor marked the "# Alex Rivera" line as well (#423).
        letter = self.signed("Sincerely,\n\nDana Lee")
        errors, _ = letter_check(letter)
        marked = [mark["line"] for mark in checks.locate(letter, [e for e in errors if "signs off as" in e])]
        self.assertEqual(marked, [letter.split("\n").index("Dana Lee") + 1])

    def test_prose_that_ends_in_a_comma_isnt_taken_for_a_closing(self):
        # A line of the body broken after a comma, or a last paragraph, is no sign-off.
        for ending in ("I would welcome the chance to show how my experience,\nin motor control, fits your team.\n\nSincerely,\n\nAlex Rivera",
                       "Thank you for reading,\nand for your time.\n\nAlex Rivera",
                       "Should you have questions,\nplease reach me at the address above.",
                       "Thanks again for your time and consideration.",
                       "I am looking forward\nto meeting the team and\nlearning more about the controller.",
                       "Looking forward\nto meeting the team and\nlearning more about the controller.",
                       "Hoping to speak soon,\n\nAlex Rivera\n\nPrincipal Firmware Engineer,\nNorthbridge Robotics",
                       "Sincerely,\n\nAlex Rivera\n\nPrincipal Firmware Engineer,\nNorthbridge Robotics"):
            with self.subTest(ending):
                letter = self.signed(ending)
                self.assertEqual(letter_check(letter)[0], [], letter[-200:])

    def test_your_name_without_a_middle_name_or_suffix_or_shortened_passes(self):
        for name, signed in (("Alex Jordan Rivera", "Alex Rivera"), ("Alex Rivera Jr.", "Alex Rivera"), ("Alexandra Rivera", "Alex Rivera"),
                             ("Alex Rivera", "A. Rivera"), ("Alex Rivera", "Alex Rivera Jr."), ("Alex Rivera", "Alex Rivera, PhD"),
                             ("Alex Jordan Rivera", "Alex J. Rivera"), ("Alex Rivera", "Alex"), ("Alex Rivera", "alex rivera"), ("Alex Rivera", "Dr. Alex Rivera")):
            with self.subTest(name=name, signed=signed):
                self.assertTrue(checks.signs_as(signed, name))
        for name, signed in (("Marisol Quenby-Hart", "Marisol Quenby"), ("Alex Reyes", "Alex Rivera-Okafor"), ("Alex Reyes", "A. Rivera"),
                             ("Alex Rivera", "Dana Lee"), ("Alex Rivera", "Rivera Alex"), ("Alex Rivera", "Al Rivera Jordan"),
                             ("Alexandra Rivera", "Alexis Rivera"), ("Alex Rivera", "R. Alex")):
            with self.subTest(name=name, signed=signed):
                self.assertFalse(checks.signs_as(signed, name))
        from pyrite import doctor
        letter = LETTER.replace("# Alex Rivera", "# Alex Jordan Rivera")
        self.assertEqual(doctor.master_problems(letter, "letter", "Alex Jordan Rivera"), [])
        self.assertEqual(checks.signature_error(letter, "Alex Jordan Rivera", "Cover letter"), None)


class TargetCompany(unittest.TestCase):
    """The company being applied to was set aside wherever it was named, so "Built data pipelines on Acme" passed.
    A resume now names it only as the sources do. A letter names it freely in its greeting, opening and closing, and
    gets a warning for naming it anywhere else."""

    def test_a_resume_naming_the_company_as_experience_is_blocked(self):
        errors, _ = resume_check("- Built data pipelines on Acme.")
        self.assertTrue(any("Acme" in error for error in errors), errors)

    def test_a_resume_may_name_it_as_the_sources_do(self):
        sources = SOURCES + "\n- Contributed a driver to the Acme SDK.\n"
        self.assertEqual(resume_check("- Contributed a driver to the Acme SDK.", sources=sources)[0], [])

    def test_a_letter_names_it_in_greeting_opening_and_closing(self):
        letter = (LETTER.replace("Dear Hiring Manager,", "Dear Acme Robotics team,")
                  .replace(CLOSING, "I would welcome a conversation about the role at Acme Robotics."))
        errors, warnings = letter_check(letter)
        self.assertEqual(errors, [])
        self.assertFalse(any("Acme" in warning for warning in warnings), warnings)

    def test_a_letter_naming_it_in_the_body_warns(self):
        letter = LETTER.replace(MIDDLE, f"I built data pipelines on Acme Robotics. {MIDDLE}")
        self.assertNotEqual(letter, LETTER)
        errors, warnings = letter_check(letter)
        self.assertEqual(errors, [])
        self.assertTrue(any("Acme Robotics" in warning and "opening" in warning for warning in warnings), warnings)

    def test_a_letter_naming_it_short_or_split_warns(self):
        for named in ("Acme", "Acme\nRobotics"):
            with self.subTest(named):
                letter = LETTER.replace(MIDDLE, f"I built data pipelines on {named}. {MIDDLE}")
                errors, warnings = letter_check(letter)
                self.assertEqual(errors, [])
                self.assertTrue(any("Acme Robotics" in warning and "opening" in warning for warning in warnings), warnings)

    def test_a_resume_says_why_the_company_is_blocked(self):
        errors, _ = resume_check("- Built data pipelines on Acme.", company="Acme Robotics")
        self.assertTrue(any("the company you're applying to" in error for error in errors), errors)

    def test_an_ordinary_word_that_starts_the_name_is_not_the_company(self):
        letter = LETTER.replace(MIDDLE, f"In general, I write firmware. {MIDDLE}")
        _, warnings = letter_check(letter, company="General Atomics")
        self.assertFalse(any("General Atomics" in warning for warning in warnings), warnings)

    def test_a_former_employer_the_sources_name_is_not_warned(self):
        _, warnings = letter_check(LETTER, company="Northbridge Robotics")
        self.assertFalse(any("outside its opening" in warning for warning in warnings), warnings)

    def test_a_company_with_a_number_in_its_name_is_no_number_in_a_letter(self):
        letter = (LETTER.replace(OPENING, "I am applying for the Principal Robotics Software Engineer role at 3M.")
                  .replace(MIDDLE, f"I would bring the same to 3M. {MIDDLE}"))
        errors, warnings = letter_check(letter, company="3M")
        self.assertEqual(errors, [])
        self.assertTrue(any("3M" in warning for warning in warnings), warnings)


if __name__ == "__main__":
    unittest.main()
