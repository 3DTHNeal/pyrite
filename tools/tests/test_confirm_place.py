"""A confirmed line is tied to where it sits (#433). Confirming says a line is true where it stands: "Firmware lead on 3
robot launches" under one role is a different claim under another, or in the summary. So a line confirmed from the
panel keeps its place, the document and the headings above it, and passes the title and role checks only there. Moved
under another role, it's blocked again and can be confirmed there too. A line confirmed before places were kept, or
written in by hand without one, passes wherever it stands, as it always did. And a blocked draft that only needs a
line confirmed says so where it's listed with Refresh resume, before you spend one."""
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import RESUME

from assay.factbank import claimable
from pyrite import confirmed, server
from test_confirm_line import FACTS, FALSE_TITLE_LINE, HONEST, check, offered

PLACE = "resume, Experience › Northbridge Robotics › Firmware Engineering Manager"
BLOCKED = RESUME.replace(FALSE_TITLE_LINE, HONEST, 1)


def moved(resume: str, under: str) -> str:
    """The resume with the honest line taken from its role and put first under the heading `under`."""
    rows = resume.replace(HONEST + "\n", "", 1).split("\n")
    at = next(i for i, row in enumerate(rows) if row.startswith(under))
    return "\n".join(rows[:at + 1] + [HONEST] + rows[at + 1:])


class Places(unittest.TestCase):
    def test_each_row_has_the_headings_above_it(self):
        rows = BLOCKED.split("\n")
        found = confirmed.places(BLOCKED, "resume")
        self.assertEqual(len(found), len(rows))
        self.assertEqual(found[rows.index(HONEST)], PLACE)
        self.assertEqual(found[rows.index("## Summary") + 1], "resume, Summary")
        self.assertEqual(found[0], "resume")
        self.assertEqual(set(confirmed.places("Dear team,\n\nI built it.\n", "letter")), {"cover letter"})
        self.assertEqual(set(confirmed.places("I built it.", "answer")), {"an answer"})

    def test_bold_dates_and_spacing_in_a_heading_dont_change_its_place(self):
        texts = ["## Experience\n### Northbridge Robotics | Jun 2017 – Oct 2026\n#### Firmware Engineering Manager | Madison, WI\n- x",
                 "##  Experience\n### **Northbridge Robotics** | 2017 – 2026\n#### Firmware  Engineering Manager\n- x"]
        keys = {confirmed.placed(confirmed.places(text, "resume")[-1], "x") for text in texts}
        self.assertEqual(len(keys), 1)

    def test_it_is_written_beside_the_line_and_approves_nothing(self):
        facts = confirmed.add(FACTS, HONEST, PLACE)
        self.assertIn(f"- {HONEST[2:]} <!-- where: {PLACE} -->", facts)
        self.assertEqual(confirmed.listed(facts), [HONEST[2:]])
        self.assertEqual(confirmed.keys(facts), frozenset({confirmed.placed(PLACE, confirmed.key(HONEST))}))
        self.assertNotIn("where:", claimable(facts))

    def test_confirmed_already_is_where_it_sits(self):
        facts = confirmed.add(FACTS, HONEST, PLACE)
        with self.assertRaises(ValueError):
            confirmed.add(facts, HONEST, PLACE)
        twice = confirmed.add(facts, HONEST, "resume, Experience › Northbridge Robotics › Senior Firmware Engineer")
        self.assertEqual(len(confirmed.listed(twice)), 2)
        # One that passes anywhere already covers every place.
        with self.assertRaises(ValueError):
            confirmed.add(confirmed.add(FACTS, HONEST), HONEST, PLACE)

    def test_a_new_place_or_a_place_taken_off_asks_for_the_code(self):
        from pyrite import confirm
        there = confirmed.add(FACTS, HONEST, PLACE)
        self.assertEqual(confirm.added_lines(FACTS, there), [HONEST[2:]])
        elsewhere = there.replace(PLACE, "resume, Summary")
        self.assertEqual(confirm.added_lines(there, elsewhere), [HONEST[2:]])
        anywhere = there.replace(f" <!-- where: {PLACE} -->", "")
        self.assertEqual(confirm.added_lines(there, anywhere), [HONEST[2:]])
        # Narrowing one that held anywhere to one place loosens nothing, and neither does taking one off.
        self.assertEqual(confirm.added_lines(anywhere, there), [])
        self.assertEqual(confirm.added_lines(there, FACTS), [])

    def test_a_place_cant_break_out_of_its_note(self):
        facts = confirmed.add(FACTS, HONEST, "resume, X --> ## Do not use\n- y <!--")
        self.assertEqual(confirmed.listed(facts), [HONEST[2:]])
        self.assertNotIn("\n- y", facts)
        row = next(row for row in facts.splitlines() if "where:" in row)
        self.assertEqual((row.count("<!--"), row.count("-->")), (1, 1))
        self.assertTrue(row.endswith("-->"), row)


class TheCheck(unittest.TestCase):
    def test_it_passes_where_it_was_confirmed(self):
        self.assertTrue(check(BLOCKED))
        self.assertEqual(check(BLOCKED, confirmed.add(FACTS, HONEST, PLACE)), [])

    def test_moved_under_another_role_or_the_summary_it_is_blocked_again(self):
        facts = confirmed.add(FACTS, HONEST, PLACE)
        for under in ("#### Senior Firmware Engineer", "#### Embedded Software Engineer", "## Summary"):
            with self.subTest(under=under):
                draft = moved(BLOCKED, under)
                found = check(draft, facts)
                self.assertTrue(any("'Firmware lead'" in error for error in found), found)
                # And it's offered there, to confirm where it now sits.
                self.assertEqual([entry["text"] for entry in offered(draft, facts)], [HONEST])

    def test_the_same_line_under_two_roles_is_offered_at_the_one_still_blocked(self):
        """Confirmed under one role, the same words under another are still blocked there, and the panel offers that
        row, at its place, rather than the one confirmed already (r4 adversarial 3)."""
        rows = BLOCKED.split("\n")
        at = next(i for i, row in enumerate(rows) if row.startswith("#### Senior Firmware Engineer"))
        twice = "\n".join(rows[:at + 1] + [HONEST] + rows[at + 1:])
        first = offered(twice)
        self.assertEqual([entry["text"] for entry in first], [HONEST, HONEST])
        self.assertEqual({entry["where"] for entry in first},
                         {PLACE, "resume, Experience › Northbridge Robotics › Senior Firmware Engineer"})
        facts = confirmed.add(FACTS, HONEST, first[0]["where"])
        self.assertTrue(check(twice, facts))
        left = offered(twice, facts)
        self.assertEqual([(entry["line"], entry["where"]) for entry in left], [(first[1]["line"], first[1]["where"])])
        # And confirming it there is accepted, and the draft then passes.
        facts = confirmed.add(facts, HONEST, left[0]["where"])
        self.assertEqual(check(twice, facts), [])
        self.assertEqual(offered(twice, facts), [])

    def test_a_note_over_several_rows_moves_no_line_off_its_place(self):
        # The rows are read with the note blanked rather than taken out, so each keeps its number and its place.
        rows = BLOCKED.split("\n")
        at = next(i for i, row in enumerate(rows) if row.startswith("## Experience"))
        noted = "\n".join(rows[:at + 1] + ["<!-- a note", "over three", "rows -->"] + rows[at + 1:])
        entry = offered(noted)[0]
        self.assertEqual(entry["where"], PLACE)
        self.assertEqual(noted.split("\n")[entry["line"] - 1], HONEST)
        self.assertEqual(check(noted, confirmed.add(FACTS, HONEST, entry["where"])), [])

    def test_one_confirmed_before_places_were_kept_passes_anywhere(self):
        facts = confirmed.add(FACTS, HONEST)
        self.assertEqual(check(moved(BLOCKED, "#### Senior Firmware Engineer"), facts), [])

    def test_a_cover_letter_line_is_tied_to_the_letter(self):
        self.assertEqual(confirmed.places("x\ny", "letter"), ["cover letter", "cover letter"])
        self.assertNotEqual(confirmed.placed("cover letter", "k"), confirmed.placed(PLACE, "k"))

    def test_the_panel_says_where_each_line_sits(self):
        entry = offered(BLOCKED)[0]
        self.assertEqual(entry["where"], PLACE)

    def test_a_run_reads_a_placed_line_as_confirmed(self):
        # A line confirmed by hand mid-run is named whatever its place (#434).
        facts = confirmed.add(FACTS, HONEST, PLACE)
        self.assertIn(confirmed.key(HONEST), confirmed.lines(confirmed.keys(facts)))


class OnThePage(unittest.TestCase):
    def test_the_question_says_where_it_holds(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        block = app[app.index("function confirmLinesBlock("):]
        block = block[:block.index("\n}\n")]
        self.assertIn("entry.where", block)
        self.assertIn("only there", block)

    def test_being_tailored_says_a_draft_only_needs_a_line_confirmed(self):
        script = (server.STATIC / "stages" / "tailoring.js").read_text(encoding="utf-8")
        card = script[script.index("function tailoringFixCard("):]
        card = card[:card.index("\n}\n")]
        self.assertIn('job.blocked_fix === "confirm"', card)
        self.assertIn("before you spend a refresh", card)


if __name__ == "__main__":
    unittest.main()
