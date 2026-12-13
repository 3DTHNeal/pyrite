"""Each number in a draft bound to the fact it comes from (#210). Once the fact bank gives its facts ids, a sentence
that uses a number has to cite, as [#id], a fact that holds it: a real number on the wrong claim is blocked."""
import re
import tempfile
import unittest
from pathlib import Path

import support
from support import CFG, LETTER, LETTER_ROLE, RESUME

import build_resume
from assay import binding
from pyrite import checks, fill

# The example's fact bank with an id on each fact that holds a number, as a person would add them.
IDS = {
    "fleet of 1,400 warehouse robots": "fleet",
    "boot time from 42 s to 9 s": "boot",
    "settling time down about 35%": "settling",
    "212 automated tests": "hil-bench",
    "compared against 60 logged runs": "sim",
    "team of 7 firmware": "team",
    "Hired 4 engineers": "hiring",
    "3 robot launches": "launches",
    "180 tasks delivered": "agent",
    "pilot of 8 engineers over 6 weeks": "pilot",
    "300 past pull requests": "eval",
}
PLAIN_FACTS = (support.store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")


def with_ids(facts: str) -> str:
    out = []
    for line in facts.splitlines():
        found = next((name for phrase, name in IDS.items() if phrase in line), None)
        out.append(f"{line} {{#{found}}}" if found and line.lstrip().startswith("-") else line)
    return "\n".join(out) + "\n"


FACTS = with_ids(PLAIN_FACTS)


def resume_errors(text: str, facts: str = FACTS) -> list[str]:
    return checks.check_text(text, "resume", CFG, support.SOURCES, "Acme", "Principal Engineer", facts=facts)[0]


NUMBER = re.compile(r"\d[\d,.]*\d|\d")


def cite_all(text: str) -> str:
    """The example draft with the fact behind each of its numbers cited, as the drafter would write it: every fact that
    shares a number with the line."""
    facts = binding.fact_ids(FACTS)
    out = []
    for line in text.splitlines():
        if line.startswith(("#", "@")):
            out.append(line)
            continue
        sentences = []
        for sentence in checks._sentences(line):
            found = set(NUMBER.findall(sentence))
            cites = [name for name, fact in facts.items() if found & set(NUMBER.findall(fact))]
            sentences.append(sentence + "".join(f" [#{name}]" for name in cites))
        out.append(" ".join(sentences))
    return "\n".join(out) + "\n"


class Binding(unittest.TestCase):
    def test_ids_turn_it_on_and_an_uncited_number_blocks(self):
        line = "- Ran 212 automated tests on every merge."
        self.assertEqual(resume_errors(RESUME + line, PLAIN_FACTS), [])
        errors = resume_errors(RESUME + line)
        self.assertTrue(any("212" in e and "no fact cited" in e for e in errors), errors)

    def test_a_real_number_on_the_wrong_claim_is_blocked(self):
        errors = resume_errors(cite_all(RESUME) + "- Managed a team of 212 engineers. [#team]\n")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("[#team]", errors[0])
        self.assertIn("212", errors[0])

    def test_the_right_citation_passes_and_isnt_read_as_a_placeholder_or_term(self):
        self.assertEqual(resume_errors(cite_all(RESUME) + "- Ran 212 automated tests on every merge. [#hil-bench]\n"), [])

    def test_an_id_the_fact_bank_doesnt_have_blocks(self):
        errors = resume_errors(cite_all(RESUME) + "- Ran 212 automated tests. [#bench]\n")
        self.assertTrue(any("[#bench]" in e and "no fact" in e for e in errors), errors)

    def test_headings_contact_years_and_denials_need_no_citation(self):
        self.assertEqual(resume_errors(cite_all(RESUME) + "- I have not worked under ISO 26262.\n- Joined in 2017.\n"), [])

    def test_only_a_year_written_as_one_needs_no_citation(self):
        # Any number from 1900 to 2100 passed as a year (#286). A count is a count, whatever its value.
        for line in ("- Ran 2017 automated tests on every merge.", "- Shipped 2023 robots to the fleet.",
                     "- Cut 2017 defects, in 2020.", "- Wrote firmware for a fleet of 2017 robots.",
                     "- Grew the test suite to 2017.", "- Cut boot time by 2017 ms."):
            with self.subTest(line):
                errors = resume_errors(cite_all(RESUME) + line + "\n")
                self.assertTrue(any("no fact cited" in e for e in errors), errors)
        for line in ("- Joined in 2017.", "- Since 2017, wrote motor-control firmware.", "- Wrote firmware from 2017 to 2020.",
                     "- Wrote firmware 2017 – 2020.", "- Wrote firmware (2017–2020).", "- Wrote firmware between 2017 and 2020.",
                     "- Wrote firmware in Jun 2017.", "- B.S., Computer Engineering, 2012", "**Senior Firmware Engineer**, 2017 – 2020",
                     "- Wrote firmware through 2020, then led the team.", "- 2017: joined the firmware team.",
                     "- Wrote firmware in 2017, 2020 and 2023.", "- In 2017 we shipped the firmware.",
                     "- Wrote firmware by the end of 2017.", "- Wrote firmware in Jun. 2017 and later."):
            with self.subTest(line):
                self.assertEqual(resume_errors(cite_all(RESUME) + line + "\n"), [])

    def test_years_read_by_their_place_in_more_forms(self):
        # Honest years that needed a citation, and counts that passed as years (#336).
        for line in ("- Led the 2020 robot launch.", "- Joined in mid-2017.", "- Graduated 2012 with a B.S.",
                     "- B.S. Computer Engineering 2012", "- Northbridge Robotics, 2017 to 2026",
                     "- Wrote motor-control firmware. [#settling] (2020 to 2023)",
                     "- Wrote firmware pre-2020.", "- Led the firmware team (2017 to 2020)."):
            with self.subTest(line):
                self.assertEqual(resume_errors(cite_all(RESUME) + line + "\n"), [])
        for line in ("- Wrote firmware for a fleet of 2017.", "- Wrote firmware for a fleet of 2017 in Madison.",
                     "- Grew the fleet by 2017.", "- Grew the fleet (2017).", "- Ran 2017–2020 automated tests.",
                     "- Ran tests in 2017 and 2020 robots.", "- Shipped the 2017 automated tests.",
                     "- Ran 2017 to 2020 tests a night.", "- Robot Fleet 2017"):
            with self.subTest(line):
                errors = resume_errors(cite_all(RESUME) + line + "\n")
                self.assertTrue(any("no fact cited" in e for e in errors), errors)

    def test_years_read_by_their_place_in_still_more_forms(self):
        # A quarter or a half before a year, "onward", "as of" and a list of years naming launches are years, and a
        # number after a label for an amount, such as "Fleet size, 2017", is a count (#367).
        for line in ("- Wrote firmware in Q3 2017.", "- Wrote firmware in H2 2017.", "- Wrote firmware in q3 2017."):
            with self.subTest(line):
                # "Q3" isn't in the example's approved terms, which is another check's to say.
                errors = resume_errors(cite_all(RESUME) + line + "\n")
                self.assertFalse([e for e in errors if "no fact cited" in e], errors)
        for line in ("- Wrote firmware 2017 onward.", "- Wrote firmware 2017 onwards.",
                     "- Led firmware for the 2020 and 2023 robot launches.", "- Wrote firmware as of 2020.",
                     "- Joined Northbridge Robotics, 2017", "- B.S., Computer Engineering, University of Wisconsin–Madison (2012)"):
            with self.subTest(line):
                self.assertEqual(resume_errors(cite_all(RESUME) + line + "\n"), [])
        for line in ("- Fleet size, 2017", "- Robots in fleet (2017)", "- Test count | 2017",
                     "- Automated tests, 2017"):
            with self.subTest(line):
                errors = resume_errors(cite_all(RESUME) + line + "\n")
                self.assertTrue(any("no fact cited" in e for e in errors), errors)
        # Where a number could be a year, the message says how to write it as one.
        errors = resume_errors(cite_all(RESUME) + "- Fleet size, 2017\n")
        self.assertTrue(any("in 2017" in e for e in errors), errors)

    def test_a_number_in_a_denial_is_still_bound(self):
        # A denial needs no citation for what it denies, but a number in it does need a source (#284), and citing the
        # fact it's borrowed from doesn't help: a denial's numbers are the line it denies (#326).
        for line in ("- I have not reproduced 212 field failures in simulation.",
                     "- I have not reproduced 212 field failures in simulation. [#hil-bench]"):
            with self.subTest(line):
                errors = resume_errors(cite_all(RESUME) + line + "\n")
                self.assertTrue(any("212" in e and "denies" in e for e in errors), errors)
        self.assertEqual(resume_errors(cite_all(RESUME) + "- I have not worked under ISO 26262. [#hil-bench]\n"), [])

    def test_the_example_draft_cited_passes_and_uncited_does_not(self):
        self.assertEqual(resume_errors(cite_all(RESUME)), [])
        self.assertTrue(resume_errors(RESUME))

    def test_a_letter_is_bound_too(self):
        errors = checks.check_text(LETTER, "letter", CFG, support.SOURCES, *LETTER_ROLE, facts=FACTS)[0]
        self.assertTrue(any("no fact cited" in e for e in errors), errors)
        cited = checks.check_text(cite_all(LETTER), "letter", CFG, support.SOURCES, *LETTER_ROLE, facts=FACTS)[0]
        self.assertEqual(cited, [])

    def test_every_wrong_claim_in_the_probe_is_stopped_once_cited(self):
        wrong = [("- Managed a team of 212 engineers. [#team]"), ("- Hired 7 engineers, and 4 were promoted. [#hiring]"),
                 ("- Software lead on 8 robot launches. [#launches]"), ("- Delivered 1,400 tasks with the coding-agent workflow. [#agent]"),
                 ("- Median review time fell about 35%. [#pilot]")]
        for line in wrong:
            with self.subTest(line):
                self.assertTrue(resume_errors(cite_all(RESUME) + line + "\n"), line)
        # The one it still misses: the right numbers in another unit. A number keeps its value and scale, not its unit.
        self.assertEqual(resume_errors(cite_all(RESUME) + "- Cut motion-controller boot time from 42 ms to 9 ms. [#boot]\n"), [])

    def test_an_id_given_twice_is_named(self):
        errors = resume_errors(cite_all(RESUME), FACTS.replace("## Leadership\n", "## Leadership\n- Another fact {#team}\n"))
        self.assertTrue(any("team" in e and "more than one" in e for e in errors), errors)


    def test_a_headline_or_a_line_like_contact_isnt_exempt(self):
        for line in ("= Managed 212 engineers", "@ Managed a team of 212 engineers", "### Managed a team of 212 engineers"):
            with self.subTest(line):
                self.assertTrue(resume_errors(cite_all(RESUME) + line + "\n"), line)

    def test_abbreviations_dont_end_a_sentence(self):
        for line in ("- Wrote firmware for 1,400 warehouse robots, e.g. motor control. [#fleet]",
                     "- Ran 212 automated tests, i.e. one per requirement, on every merge. [#hil-bench]",
                     "- Cut boot time from 42 s to 9 s vs. the old loader. [#boot]"):
            with self.subTest(line):
                self.assertEqual(resume_errors(cite_all(RESUME) + line + "\n"), [])

    def test_each_sentence_of_a_bullet_cites_its_own(self):
        line = "- Ran 212 automated tests. Cut boot time from 42 s to 9 s. [#hil-bench] [#boot]"
        self.assertTrue(resume_errors(cite_all(RESUME) + line + "\n"))

    def test_locate_points_at_a_wrong_citation(self):
        text = cite_all(RESUME) + "- Managed a team of 212 engineers. [#team]\n"
        errors = resume_errors(text)
        marks = checks.locate(text, errors)
        self.assertEqual([m["line"] for m in marks], [len(text.splitlines())])


class OldContactLine(unittest.TestCase):
    def test_a_contact_line_from_before_a_change_isnt_held_to_citations_too(self):
        # Blocked once for not being the approved line, and not again for the numbers in it (#429).
        draft = cite_all(RESUME).replace("(555) 010-0142", "(555) 010-0143")
        errors = resume_errors(draft)
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith("Resume contact line doesn't match"), errors)


class CitationsArentPrinted(unittest.TestCase):
    def test_the_builder_and_the_assay_drop_the_same_citations(self):
        self.assertEqual(build_resume.CITATION.pattern, checks.CITATION.pattern)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "resume.md"
            source.write_text("# Alex\n- Ran 212 tests. [#hil-bench] [#team]\n", encoding="utf-8")
            self.assertEqual(build_resume.source_lines(source), ["# Alex", "- Ran 212 tests."])

    def test_the_fill_sheet_takes_role_text_without_them(self):
        roles = fill.resume_roles("### Northbridge Robotics | 2017\n#### Engineer | Madison, WI | 2017\n- Ran 212 tests. [#hil-bench]\n")
        self.assertNotIn("[#", str(roles))

    def test_a_citation_inside_a_note_marker_cant_hide_what_prints(self):
        # The builder takes notes out before citations, so "<!-[#id]- ... -->" isn't a note to it: once the citation is
        # gone, it prints as written. The assay reads it in the same order, so its words are judged (#280).
        line = "- Ran 212 tests. <!-[#hil-bench]- Managed 400 engineers -->"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "resume.md"
            source.write_text(f"# Alex\n{line}\n", encoding="utf-8")
            self.assertIn("Managed 400 engineers", " ".join(build_resume.source_lines(source)))
        for facts in (PLAIN_FACTS, FACTS):
            with self.subTest(ids=facts is FACTS):
                errors = resume_errors(RESUME + line + "\n", facts=facts)
                self.assertTrue(any("Managed 400 engineers" in e for e in errors), errors)
        letter, _ = checks.check_text(LETTER.rstrip() + "\n\nI ran 212 tests. <!-[#hil-bench]- I managed 400 engineers. -->\n",
                                      "letter", CFG, support.SOURCES, *LETTER_ROLE, facts=PLAIN_FACTS)
        self.assertTrue(any("400" in e for e in letter), letter)
        # A note written as one is still left out, citation and all.
        self.assertEqual(resume_errors(RESUME + "<!-- Ran 212 tests. [#hil-bench] -->\n", facts=PLAIN_FACTS), [])


if __name__ == "__main__":
    unittest.main()


class EndToEnd(support.ClaudeRun):
    """Binding as a person meets it: a workspace whose facts.md has ids, and a draft checked from its folder. The demo
    keeps a fact bank without ids, so this is where binding runs end to end."""

    def setUp(self):
        super().setUp()
        patcher = support.mock.patch.object(checks, "ROOT", self.root)  # The assay reads this workspace's sources.
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.root / "profile" / "facts.md").write_text(FACTS, encoding="utf-8")

    def binding_errors(self, resume: str) -> list[str]:
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        found = checks.check_application(self.folder, CFG, "Acme", "Principal Engineer")
        return [e for e in found["errors"] if "cite" in e or "fact" in e]

    def test_a_cited_draft_passes_and_a_real_number_on_the_wrong_claim_blocks(self):
        self.assertEqual(self.binding_errors(cite_all(self.draft)), [])
        uncited = self.binding_errors(self.draft)
        self.assertTrue(any("no fact cited" in e for e in uncited), uncited)
        wrong = self.binding_errors(cite_all(self.draft) + "- Managed a team of 212 engineers. [#team]\n")
        self.assertTrue(any("[#team]" in e and "212" in e for e in wrong), wrong)

    def test_without_ids_the_same_wrong_claim_gets_past_binding(self):
        (self.root / "profile" / "facts.md").write_text(PLAIN_FACTS, encoding="utf-8")
        self.assertEqual(self.binding_errors(self.draft + "- Managed a team of 212 engineers.\n"), [])
