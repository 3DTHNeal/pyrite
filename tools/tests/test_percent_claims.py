"""An unsupported claim or a confidential figure is found however its percentage is written, "35%", "35 percent" or "35-percent",
whichever way its pattern under [guard] has it (#285). Every check that reads those patterns finds the same."""
import unittest

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES

from pyrite import checks

ROLE = ("Acme", "Principal Engineer")
WRITTEN = ("35%", "35 %", "35 percent", "35-percent", "35 per cent", "35 pct")
# The same rule as a person may have written it.
PATTERNS = (r"uptime[^.]{0,60}\d+(\.\d+)?\s*%", r"uptime by \d+[%]", r"\buptime by \d+ percent\b", r"uptime by \d+ per cent", r"uptime.*\d+ ?pct\b")
MAKES = "makes an unsupported claim"


def guarded(*unsupported, forbidden=()):
    guard = CFG["guard"]
    return {**CFG, "guard": {**guard, "unsupported": [*(pattern for pattern in guard["unsupported"] if "%" not in pattern), *unsupported], "forbidden": [*guard["forbidden"], *forbidden]}}


def judged(line, kind, cfg, unsupported=""):
    """What a document with this line is blocked and warned for. `unsupported` is a line your fact bank lists as one."""
    if kind == "brief":
        return checks.check_brief(f"## What to say\n\n{line}\n", cfg, SOURCES, *ROLE, posting=unsupported)
    text = {"resume": f"{RESUME}\n- {line}\n", "letter": f"{LETTER.rstrip()}\n\n{line}\n", "answer": line}[kind]
    return checks.check_text(text, kind, cfg, SOURCES, *(LETTER_ROLE if kind == "letter" else ROLE),
                             facts=f"## Unsupported\n- {unsupported}\n" if unsupported else None)


class HoweverItsWritten(unittest.TestCase):
    def test_the_claim_blocks_every_document_once(self):
        for pattern in PATTERNS:
            cfg = guarded(pattern)
            for written in WRITTEN:
                line = f"Raised uptime by {written} on the test rig."
                for kind in ("resume", "letter", "answer", "brief"):
                    with self.subTest(pattern, written=written, kind=kind):
                        errors, warnings = judged(line, kind, cfg)
                        self.assertEqual(len([error for error in errors if MAKES in error]), 1, errors)
                        self.assertEqual([warning for warning in warnings if "ruled out" in warning], [])
                with self.subTest(pattern, written=written, kind="the test box"):
                    self.assertTrue(checks.explain(line, cfg["guard"])["blocked"])
                with self.subTest(pattern, written=written, kind="advice"):
                    self.assertTrue([error for error in checks.check_advice(line, cfg, SOURCES, *ROLE) if MAKES in error])

    def test_the_example_s_own_rule_does(self):
        for written in WRITTEN:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(written, kind=kind):
                    self.assertTrue([error for error in judged(f"Raised uptime by {written} on the test rig.", kind, CFG)[0] if MAKES in error])

    def test_a_denial_of_it_still_passes(self):
        for pattern in PATTERNS:
            cfg = guarded(pattern)
            for written in WRITTEN:
                line = f"I have not raised uptime by {written} on a fleet."
                for kind in ("letter", "answer", "brief"):
                    with self.subTest(pattern, written=written, kind=kind):
                        self.assertEqual(judged(line, kind, cfg, "Raised uptime by 35%")[0], [])
                with self.subTest(pattern, written=written, kind="the test box"):
                    self.assertFalse(checks.explain(line, cfg["guard"])["blocked"])

    def test_a_denial_uses_only_the_numbers_of_the_line_it_denies(self):
        for listed in ("Raised uptime by 40%", "Raised uptime by 40 percent"):
            for written in ("{}%", "{} percent", "{}-percent"):
                for number, passes in ((40, True), (35, False)):  # 35% is a fact, of something else.
                    with self.subTest(listed, written=written, number=number):
                        line = f"I have not raised uptime by {written.format(number)} on a fleet."
                        errors = judged(line, "letter", guarded(PATTERNS[2]), listed)[0]
                        self.assertEqual([error for error in errors if "in its denial" not in error], [])
                        self.assertEqual(not errors, passes, errors)

    def test_two_negatives_still_claim_it(self):
        for written in WRITTEN:
            with self.subTest(written):
                errors = judged(f"I have never failed to raise uptime by {written}.", "letter", guarded(PATTERNS[2]))[0]
                self.assertEqual(len([error for error in errors if MAKES in error]), 1, errors)

    def test_a_brief_s_gap_denied_in_the_next_sentence_is_no_claim(self):
        for written in WRITTEN:
            text = f"## Gaps\n\n**Raised uptime by {written}.** I haven't done that.\n\n## Do not say\n\n- Raised uptime by {written}\n"
            with self.subTest(written):
                errors = checks.check_brief(text, guarded(*PATTERNS), SOURCES, *ROLE)[0]
                self.assertEqual([error for error in errors if MAKES in error], [])

    def test_a_confidential_figure_is_found_too_and_judged_once(self):
        cfg = guarded(forbidden=[r"margin of 35%"])
        for written in WRITTEN:
            for kind in ("resume", "letter", "answer", "brief"):
                with self.subTest(written, kind=kind):
                    errors, warnings = judged(f"Held a margin of {written} on the test rig.", kind, cfg)
                    self.assertEqual(len([error for error in errors if "confidential" in error]), 1, errors)
                    self.assertEqual([warning for warning in warnings if "35" in warning and "anything like" not in warning], [])

    def test_a_resume_that_only_says_what_you_lack_is_warned_of(self):
        for written in WRITTEN:
            with self.subTest(written):
                warnings = judged(f"Have not raised uptime by {written}.", "resume", guarded(PATTERNS[2]))[1]
                self.assertTrue([warning for warning in warnings if "what you haven't done" in warning], warnings)

    def test_a_line_that_names_it_cant_be_confirmed(self):
        for written in WRITTEN:
            draft = f"{RESUME}\n## Experience\n- As VP of Engineering, raised uptime by {written}.\n"
            with self.subTest(written):
                found = checks.confirmable({"resume.md": draft}, guarded(PATTERNS[2]), SOURCES, RESUME, *ROLE)
                [entry] = [entry for entry in found["resume.md"] if "uptime" in entry["text"]]
                self.assertTrue(entry.get("refused"), entry)

    def test_a_line_under_unsupported_is_enforced_by_either_spelling(self):
        # What `pyrite doctor` says of a line no pattern reaches: each is tried with a percentage beside it.
        for line, patterns in (("Raised uptime by 40%", [r"uptime by \d+ percent"]), ("Raised uptime by 40 percent", [r"uptime by \d+%"]),
                               ("Percentages for fleet uptime", [r"uptime \d+ percent"]), ("Percentages for fleet uptime", [r"uptime \d+ ?%"])):
            with self.subTest(line, patterns=patterns):
                cfg = guarded(*patterns)
                facts = f"## Unsupported\n- {line}\n"
                self.assertEqual(checks.unenforced_claims(cfg, lambda rel, facts=facts: facts if rel == checks.FACTS_FILE else ""), [])

    def test_another_number_isnt_the_claim(self):
        cfg = guarded(r"uptime by 12\b(?!\s?(?:%|per))")
        for line in ("Raised uptime by 12% on the test rig.", "Raised uptime by 12 percent on the test rig.", "Raised uptime by 12 percentage points."):
            with self.subTest(line):
                self.assertEqual([error for error in judged(line, "resume", cfg)[0] if MAKES in error], [])


if __name__ == "__main__":
    unittest.main()
