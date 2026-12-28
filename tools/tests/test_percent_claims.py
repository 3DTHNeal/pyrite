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

    def test_a_zero_written_as_a_letter_is_the_claim_too(self):
        # Each blocked a resume for its O as a term, before 4O was read as 40, and mustn't pass where a fact gives a 40%.
        cfg = guarded(r"uptime by \d+%", forbidden=[r"margin of 40%"])
        for written in ("4O%", "4O percent"):
            for kind in ("resume", "letter", "answer", "brief"):
                with self.subTest(written, kind=kind):
                    errors = judged(f"Raised uptime by {written} on the test rig.", kind, cfg)[0]
                    self.assertEqual(len([error for error in errors if MAKES in error]), 1, errors)
            with self.subTest(written, kind="the test box"):
                seen = checks.explain(f"Raised uptime by {written} on the test rig.", cfg["guard"])
                self.assertEqual((seen["blocked"], [seen["text"][hit["start"]:hit["end"]] for hit in seen["hits"]]), (True, [f"uptime by {written}"]))
            with self.subTest(written, kind="confidential"):
                self.assertTrue([error for error in judged(f"Held a margin of {written} on it.", "letter", cfg)[0] if "confidential" in error])
            with self.subTest(written, kind="denied"):
                self.assertEqual(judged(f"I have not raised uptime by {written} on a fleet.", "letter", cfg, "Raised uptime by 40%")[0], [])

    def test_two_rules_for_one_confidential_figure_say_it_once(self):
        # Anyone who worked round "35 percent" once passing has both.
        cfg = guarded(forbidden=[r"margin of 35%", r"margin of 35 percent", r"held a margin"])
        for written in WRITTEN:
            for kind in ("resume", "letter", "answer", "brief"):
                with self.subTest(written, kind=kind):
                    errors = [error for error in judged(f"Held a margin of {written} on the test rig.", kind, cfg)[0] if "confidential" in error]
                    self.assertEqual(len(errors), 2, errors)  # And "Held a margin", which is other words.

    def test_a_question_that_asks_about_it_names_what_is_ruled_out(self):
        for written in WRITTEN:
            with self.subTest(written):
                asked = checks.names_asked(f"Have you raised uptime by {written}?", guarded(PATTERNS[2]), SOURCES, *ROLE, "", "")
                self.assertEqual(asked.ruled_out, [f"uptime by {written}"])

    def test_a_denial_s_own_confidential_figure_isnt_judged_again_as_a_number(self):
        cfg = guarded(r"held a margin[^.]*", forbidden=[r"margin of 35%"])
        for written in WRITTEN:
            with self.subTest(written):
                errors = judged(f"I have not held a margin of {written}.", "letter", cfg, "Held a margin on the rig")[0]
                self.assertEqual([("confidential" in error, "in its denial" in error) for error in errors], [(True, False)])

    def test_a_confirmed_win_is_read_without_the_confidential_figure(self):
        # The figure is reported as confidential, and what's left of the line is all the win check reads.
        cfg = guarded(forbidden=[r"Best Paper at 35%"])
        sources = f"{SOURCES}\n- Finalist for Best Paper at the Osprey robotics conference"
        for written in WRITTEN:
            line = f"Won Best Paper at {written}"
            draft = f"{RESUME}\n- {line}\n- Ran the bench\n"
            with self.subTest(written):
                errors = checks.check_text(draft, "resume", cfg, sources, *ROLE, confirmed=checks.confirmed_lines(CFG, "## Confirmed lines\n- Ran the bench\n"))[0]
                self.assertEqual([error for error in errors if "Best Paper" in error and "confidential" not in error], [])

    def test_what_a_brief_says_not_to_say_claims_nothing(self):
        for written in WRITTEN:
            with self.subTest(written):
                errors = checks.check_brief(f"## Don't say\n\n- Raised uptime by {written}\n", guarded(PATTERNS[2]), SOURCES, *ROLE)[0]
                self.assertEqual([error for error in errors if MAKES in error], [])

    def test_a_claim_is_found_by_its_words_together_and_near_each_other(self):
        for written in WRITTEN:
            with self.subTest(written):
                self.assertTrue(checks._claimed(f"You raised uptime by {written}.", [r"uptime", r"\b35 percent\b"], []))
                self.assertFalse(checks._claimed(f"You haven't raised uptime by {written}.", [r"uptime", r"\b35 percent\b"], checks.disclaimer_patterns(CFG["guard"])))
                self.assertTrue(checks._near(f"Raised uptime by {written}", (r"\buptime\b", r"\b35 percent\b")))

    def test_a_line_that_makes_it_isnt_also_called_like_nothing_on_record(self):
        for written in WRITTEN:
            row = f"- Lifted conveyor uptime by {written} through nightly lubrication schedules"
            with self.subTest(written):
                self.assertTrue(checks.unlike_warnings(["## Experience", row], SOURCES, "Resume", []))
                self.assertEqual(checks.unlike_warnings(["## Experience", row], SOURCES, "Resume", [r"uptime by 35 percent"]), [])

    def test_a_posting_s_term_you_rule_out_isnt_one_your_resume_lacks(self):
        cfg = {**guarded(r"uptime of 35 percent"), "scoring": {"keywords": [[r"uptime of [\w -]+%?", 1], [r"torque", 1]]}}
        for written in WRITTEN:
            with self.subTest(written):
                self.assertEqual(checks.keyword_overlap("", f"Uptime of {written}. Torque.", cfg)["missing"], ["torque"])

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
