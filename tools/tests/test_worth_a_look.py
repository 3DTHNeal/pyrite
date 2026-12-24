"""What a draft says that its own facts don't back, shown under Worth a look beside the line it rests on: a claim a fact
limits, as "has not sat the exam" does (#870). None blocks a draft or starts another Claude call, so each table has true
lines that mustn't warn: a warning nobody can act on is noise."""
import unittest
from unittest import mock

from support import CFG, LETTER, RESUME, SOURCES

import test_title_corpus as corpus
from pyrite import allowed, checks, drafts

LIMITED = "may say more than you did"


class Warned(unittest.TestCase):
    """A draft with one line added, and the warnings of one kind it gains."""

    said = ""

    def warned(self, line, facts=(), kinds=("resume", "letter", "answer")):
        """The warnings of this kind, the same in every kind of draft."""
        found = []
        for kind in kinds:
            errors, warnings = corpus.draft_result(kind, f"- {line}" if kind == "resume" else line, facts)
            self.assertFalse([error for error in errors if self.said in error])
            found.append([warning.split(" ", 1)[1].removeprefix("letter ") for warning in warnings if self.said in warning])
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
        ("Ran Kubernetes in production.", "Set up a Kubernetes test cluster, never in production"),
        ("Led the Terraform rollout.", "Helped plan the Terraform rollout, which I didn't lead"),
        ("Skills: Kubernetes, Python.", "Kubernetes (coursework only)"),
        ("Took a gauge-reading system to production.", "Tested a gauge-reading system but never took it to production"),
        ("Certified in Zephyr.", "Zephyr course completed. Not certified in it"),
    )
    TRUE = (
        # It says what the fact does.
        ("Studied for the PMP.", PMP),
        ("Built the palletizer's vision module as a prototype.", MODULE),
        ("Used Azure DevOps for release tracking.", DEVOPS),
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


class EveryNewWarning(unittest.TestCase):
    """What holds for them all."""

    def test_the_example_drafts_gain_none(self):
        for name, text, role in (("resume.md", RESUME, corpus.RIVERA.resume_role), ("cover-letter.md", LETTER, corpus.LETTER_ROLE)):
            with self.subTest(name):
                self.assertEqual(checks.check_drafts({name: text}, CFG, SOURCES, corpus.RIVERA.record, *role)[name][1], [])

    def warnings(self):
        yield corpus.draft_result("resume", "- Holds the PMP.", (f"- {FactsWithALimit.PMP}",))[1][0]

    def test_none_starts_another_claude_call(self):
        for warning in self.warnings():
            with self.subTest(warning):
                self.assertEqual(checks.polish_requests({"warnings": [warning], "overlap": None}), [])

    def test_a_line_your_record_goes_against_is_never_offered_as_a_fact(self):
        for warning in self.warnings():
            with self.subTest(warning):
                line = drafts.RECORD_SAYS.search(warning)["quote"][1:-1]
                self.assertEqual(drafts._contradicted(f"- {line}", [warning]), warning)

    def test_allowing_a_short_line_holds_for_the_one_draft(self):
        """The fact it's held to is quoted too, which doesn't make "Holds the PMP." a line long enough for every draft."""
        self.assertFalse(allowed.quotes_line(next(self.warnings())))


if __name__ == "__main__":
    unittest.main()
