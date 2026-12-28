"""A figure no source gives blocks a draft however it's written, "twentyfold", "x8", "2/3" and "$3.000.000" among them, and one
the assay reads past, such as "three quarters", since a true line says the same, is worth a look (#285)."""
import re
import unittest

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES, assert_linear

from pyrite import checks, figures

SAYS = "and no line of your sources gives"

# Each line a draft may have whose figure the assay reads by what it says (1.11), what its finding calls it, and facts that
# give it in some form. By its digits alone, or not read at all, a made-up one passed with a warning.
BLOCKS = [
    ("Cut the build time twentyfold.", "20x", ("Cut the build time 20x", "Cut the build time twentyfold")),
    ("Cut the build time fiftyfold.", "50x", ("Made the build 50 times faster",)),
    ("Made the build x8 faster.", "8x", ("Made the build 8x faster", "An eightfold gain in the build", "Ran the build 8 times as often")),
    ("Made the build ×8 faster.", "8x", ("Made the build ×8 faster",)),
    ("Made the build x2.5 faster.", "2.5x", ("Made the build 2.5x faster",)),
    ("Sped up the build 8-times.", "8x", ("Made the build 8x faster",)),
    ("Paid for the bench 8 times over.", "8x", ("The bench made back 8x its cost",)),
    ("Cut the build time by 2/3.", "2/3", ("Cut the build time by two thirds", "Cut the build time 66%", "Cut the build time 66.7%")),
    ("2/3 of the fleet runs it.", "2/3", ("2 out of 3 robots run it",)),
    ("Cut the build time by about ⅔.", "2/3", ("Cut the build time by 2/3",)),
    ("Cut the build time by ¾.", "3/4", ("Cut the build time by ¾", "Cut the build time by three quarters")),
    ("Wrote 2/3 as much code.", "2/3", ("Wrote two thirds as much code",)),
    ("Cut the build time x3-x4.", "3x, 4x", ("Cut the build time threefold, even fourfold",)),
    ("Sales rose 3/4.", "3/4", ("Sales rose 75%", "Sales rose by three quarters")),
    ("Saved $3.000.000 a year.", "3000000", ("Saved $3M a year", "Saved $3,000,000 a year", "Saved $3 million a year")),
    ("Raised USD900K.", "900000", ("Raised $900K", "Raised $900,000")),
    ("Shipped 9.000.000 units.", "9000000", ("Shipped 9 million units",)),
    ("Ran it for 5.000 hours.", "5", ("Ran it for 5,000 hours", "Milled it to 5 mm")),  # To some it's five.
    ("Shipped 9_000 units.", "9000", ("Shipped 9,000 units",)),
    ("Closed a 7-figure deal.", "7-figure", ("Closed a deal worth $2.4M", "Closed a seven-figure deal", "Closed a $1,200,000 deal")),
    ("Saved 7 figures a year.", "7-figure", ("Saved $4 million a year",)),
    ("Ran 4O test benches.", "40", ("Ran 40 test benches",)),
    ("Ran 1OO test benches.", "100", ("Ran 100 test benches",)),
    ("Cut the build time 4O%.", "40%", ("Cut the build time 40%",)),
]
# A figure worked out from two others is in no source, as "2.5x" never was from "5 minutes to 2".
WORKED_OUT = [
    ("Cut the build time twentyfold.", "20x", "Cut the build time from 40 hours to 2 hours"),
    ("Made the build x2.5 faster.", "2.5x", "The build went from 5 minutes to 2"), ("2/3 of the fleet runs it.", "2/3", "8 of 12 robots run it"),
    ("Cut the build time by ¾.", "3/4", "The build went from 40 minutes to 10"),
]

# Each line whose figure the assay leaves, since a true line reads the same, what the warning calls it, and facts that give it.
FIGURES = [
    ("Cut the build time by three quarters.", "three quarters, or 75%", ("Cut the build time 75%", "Cut the build time by 3/4", "The build went from 40 minutes to 10")),
    ("Three quarters of the fleet runs it.", "Three quarters, or 75%", ("9 of 12 robots run it", "About 75 percent of the fleet runs it")),
    ("Cut the build time by three-fourths.", "three-fourths, or 75%", ("Cut the build time by three-quarters",)),
    ("Cut the build time by one-third.", "one-third, or 33%", ("Cut the build time by a third", "Cut the build time 33%")),
    ("Cut the build time by a half.", "a half, or 50%", ("Halved the build time", "Cut the build time by half", "Cut the build time 50%")),
    ("Nine-tenths of the fleet runs it.", "Nine-tenths, or 90%", ("90% of the fleet runs it",)),
    ("Raised uptime by seven eighths.", "seven eighths, or 88%", ("Raised uptime 87.5%",)),
    ("Ran the new build on the bench x8.", "x8, or 8x", ("Ran the build 8 times",)),
    ("Cut call volume 2/3.", "2/3, or 67%", ("Cut call volume by two thirds", "Cut call volume 67%")),
    ("Cut the review's cost 7/8 in a year.", "7/8, or 88%", ("Cut the review's cost 87.5%",)),
    ("Saved 7 figures for the client.", "7 figures, a sum 7 figures long", ("Saved the client $2.4M",)),
    ("Bought x19 servers.", "x19, or 19", ("Bought 19 servers",)),  # A count, so a 19 is enough.
    ("Passed the audit (x19).", "x19, or 19", ("Passed the audit 19 times",)),
    ("Saved €9.000 a year.", "€9.000, or 9,000", ("Saved €9,000 a year", "Saved €9K a year")),  # The sources have a 9 already.
]

# The same shapes, saying something else.
SOMETHING_ELSE = [
    "Kept the bench running 24/7.", "Split the work 50/50.", "Moved the tools from Python 2/3 to one version.", "Bridged ROS 1/2 nodes.",
    "Led phase 2/3 of the rollout.", "Drilled 3/8-inch holes.", "Built a 1/4 scale model.", "Wired I/O and SPI/I2C.", "Shipped it on 3/4.",
    "Ran the lab for three quarters.", "Beat the plan in the last three quarters.", "Planned over three quarters of growth.",
    "Grew the team in one quarter.", "Worked a half day.", "Moved the start by a half hour.", "Fitted a PCIe x8 card.", "Built for x86 and x64.",
    "Printed 3 x 4 grids.", "Set the address to 192.168.100.200.", "Drew a report with 7 figures and 3 tables.", "Fixed Figure 7.",
    "Measured 3.300 V rails.", "Used GPT-4o and CO2 sensors.", "Read H2O levels.", "Ran a third-party audit.", "Tuned the l2 norm.",
    "Cut the shaft by 3/4 of an inch.", "Tuned layer 2/3 of the network.",
    "Delivered the rig by 1/5.", "Cut scrap 10% by 2/3.", "Shipped the build on 2/3.", "Rated 4/5 after the change.", "Drew 7 figures for the report.",
    "Turned manifold data into maps.", "Released v1.200.300.", "Launched the third quarter's plan.", "Ran it 8 times.", "Kept I2C and O2 lines.",
]


def judged(line, facts=(), kind="resume"):
    text = f"{RESUME}\n- {line}\n" if kind == "resume" else LETTER.replace("\n\n", f"\n\n{line}\n\n", 1) if kind == "letter" else line
    sources = "\n".join([SOURCES, *(f"- {fact}" for fact in facts)])
    company, title = LETTER_ROLE if kind == "letter" else ("Acme", "Principal Engineer")
    return checks.check_text(text, kind, CFG, sources, company, title)


def warned(line, facts=(), kind="resume"):
    return judged(line, facts, kind)[1]


def blocked(line, facts=(), kind="resume"):
    """What the number check blocks a line for."""
    return [error for error in judged(line, facts, kind)[0] if " not in the fact bank: " in error]


class Figures(unittest.TestCase):
    def test_one_no_source_gives_blocks_and_is_said_once(self):
        for line, said, _facts in BLOCKS:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    [error] = blocked(line, kind=kind)
                    self.assertRegex(error, rf": {re.escape(said)}(?:[.,]|$)")
                    quoted = line.replace("⅔", "2/3").replace("¾", "3/4")[:-1]
                    self.assertEqual([warning for warning in warned(line, kind=kind) if SAYS in warning or quoted in warning and "your sources give" in warning], [])

    def test_one_a_source_gives_in_any_form_blocks_nothing(self):
        clean = checks.check_text(RESUME, "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0]
        for line, _said, facts in BLOCKS:
            for fact in facts:
                with self.subTest(line, fact=fact):
                    errors, warnings = judged(line, [fact])
                    self.assertEqual((errors, [warning for warning in warnings if SAYS in warning]), (clean, []))

    def test_one_worked_out_from_two_others_blocks(self):
        for line, said, fact in WORKED_OUT:
            with self.subTest(line, fact=fact):
                self.assertIn(said, blocked(line, [fact])[0])

    def test_one_given_only_for_something_else_still_blocks(self):
        # Each blocked by its digits, or for its letter O as a term, and mustn't pass because a source has the same amount of something
        # else. The example's facts have 60 logged runs, a fleet of 1,400 robots and 300 past pull requests.
        for line, said, facts, kinds in (
                ("Hired 6O engineers.", "6O, or 60,", (), ("resume", "answer")), ("Shipped 1,4OO invoices to a fleet.", "1,4OO, or 1,400,", (), ("resume", "letter", "answer")),
                ("Raised revenue 3OO points.", "3OO, or 300,", (), ("resume", "answer")), ("Raised output by 4O%.", "4O%, or 40%,", ("Cut scrap by 40%",), ("resume", "answer")),
                ("Raised output by 4O percent.", "4O percent, or 40 percent,", ("Cut scrap by 40%",), ("resume", "answer")),
                ("Raised USD3M for payroll.", "USD3M", ("Held a $3 million tooling budget",), ("resume", "answer")),
                ("Shipped 7_000 robots.", "7_000, or 7,000,", ("Shipped 7,000 crates",), ()),
                ("Shipped 17.000 robots.", "17.000, or 17,000,", ("Shipped 17,000 crates",), ("resume", "letter", "answer")),
                ("Ran a $3.000.000 payroll.", "$3.000.000, or $3,000,000,", ("Held a $3 million tooling budget",), ()),
                ("Ran a $7.300.000 payroll.", "$7.300.000, or $7,300,000,", ("Held a $7.3 million tooling budget",), ("resume", "letter", "answer")),
                ("Made the build x137 faster.", "x137", ("Ran the bench 137 times as often",), ()), ("Made the build x137 faster.", "x137", ("Ran the bench 137x as often",), ()),
                ("Cut the build time twentyfold.", "twentyfold", ("Ran the bench 20 times",), ()), ("Made the build 5O faster.", "5O, or 50,", ("Made the bench 50 faster",), ("resume", "letter", "answer")),
                ("Cut the build time by ⅚.", "5/6", ("Five of six robots run it",), ("resume", "letter", "answer")),
                ("Cut the build time by 5/6.", "5/6", ("Five of six robots run it",), ("resume", "letter", "answer")),
                ("Closed an 11-figure deal.", "11-figure", ("Held a $24,000,000,000 tooling budget",), ("resume", "letter", "answer"))):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, facts=facts, kind=kind):
                    errors, warnings = judged(line, facts, kind)
                    found = [message for message in errors + warnings if "only for something else" in message]
                    self.assertEqual(len(found), 1, (errors, warnings))
                    self.assertIn(f" gives {said}", found[0])
                    self.assertEqual(found[0] in errors, kind in kinds, found)

    def test_one_given_for_the_same_thing_is_said_nothing_of(self):
        for line, facts in (
                ("Compared it against 6O logged runs.", ()), ("Shipped firmware to 1,4OO robots.", ()), ("Cut nightly test time by 4O%.", ("Cut nightly test time 40%",)),
                ("Held a USD3M tooling budget.", ("Held a $3 million tooling budget",)), ("Shipped 7_000 crates.", ("Shipped 7,000 crates",)),
                ("Shipped 7.000 crates.", ("Shipped 7,000 crates",)), ("Ran a 7-figure tooling budget.", ("Held a $2.4M tooling budget",)),
                ("Made the bench x137 faster.", ("Made the bench 137x faster",)), ("Ran the spindle at 6O rpm.", ("Spindle speed of 60 rpm",))):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, facts=facts, kind=kind):
                    errors, warnings = judged(line, facts, kind)
                    self.assertEqual([message for message in errors + warnings if "something else" in message or "not in " in message], [])

    def test_a_brief_or_advice_says_a_figure_once(self):
        def brief(line, facts=()):
            sources = "\n".join([SOURCES, *(f"- {fact}" for fact in facts)])
            return checks.check_brief(f"## What to say\n\n{line}\n", CFG, sources, "Acme", "Principal Engineer")
        for line, said in (("Shipped 4O robots.", "40"), ("Raised USD900K.", "900000"), ("Raised yield 1O%.", "10%")):
            with self.subTest(line):
                errors, warnings = brief(line)
                self.assertEqual(warnings, [])
                [error] = errors
                self.assertTrue(error.endswith(said), error)
        self.assertEqual(brief("Shipped 9O robots.", ["Shipped 90 robots"]), ([], []))
        errors, warnings = brief("Shipped 9O invoices.", ["Shipped 90 robots"])
        self.assertEqual((len(errors + warnings), "only for something else" in (errors + warnings)[0]), (1, True))
        for line in ("Shipped 4O robots.", "Hired 6O engineers.", "Raised USD900K for payroll."):
            with self.subTest(line, kind="advice"):
                self.assertTrue(checks.check_advice(line, CFG, SOURCES, "Acme", "Principal Engineer"))

    def test_a_percentage_before_a_noun_and_a_one_to_one_are_true(self):
        self.assertEqual(blocked("Cut settling time in a 35-percent improvement."), [])
        self.assertEqual(blocked("Held weekly 1:1s with the engineers."), [])
        self.assertIn("36%", blocked("Cut settling time in a 36-percent improvement.")[0])

    def test_one_no_source_gives_is_worth_one_look(self):
        for line, said, _facts in FIGURES:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    found = [warning for warning in warned(line, kind=kind) if SAYS in warning]
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f" gives {said}, in ", found[0])
                    self.assertIn(line.replace("⅔", "2/3").replace("¾", "3/4")[:-1], found[0])

    def test_one_a_source_gives_has_none(self):
        for line, _said, facts in FIGURES:
            for fact in facts:
                with self.subTest(line, fact=fact):
                    self.assertEqual([warning for warning in warned(line, [fact]) if SAYS in warning], [])

    def test_a_figure_isnt_also_asked_about_by_its_digits(self):
        """"¾" was asked about as a 3, and "7-figure" as 7 of something else."""
        for line, _said, facts in [*FIGURES, *BLOCKS]:
            for given in ((), facts[:1]):
                with self.subTest(line, facts=given):
                    self.assertEqual([warning for warning in warned(line, given) if "but your sources give" in warning], [])
        # The rest of the line is read as before.
        self.assertTrue(any("but your sources give 8 only" in warning for warning in warned("Cut the build time by three quarters on 8 satellites.")))
        self.assertTrue(any("but your sources give 8 only" in warning for warning in warned("Cut the build time by ¾ on 8 satellites.", ["Cut the build time by ¾"])))

    def test_the_same_shapes_saying_something_else_have_none(self):
        for line in SOMETHING_ELSE:
            with self.subTest(line):
                self.assertEqual([warning for warning in warned(line) if SAYS in warning], [])

    def test_what_the_assay_reads_is_left_to_it(self):
        for line in ("Cut the build time tenfold.", "Cut the build time by two thirds.", "Halved the build time.", "Cut the build time 20x.",
                     "Closed a seven-figure deal.", "Cut the build time by three-quarters."):
            with self.subTest(line):
                self.assertEqual([warning for warning in warned(line) if SAYS in warning], [])
                errors = checks.check_text(f"{RESUME}\n- {line}\n", "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0]
                self.assertTrue(any("multiple not in the fact bank" in error for error in errors))

    def test_nothing_blocks_for_one_it_reads_past(self):
        clean = checks.check_text(RESUME, "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0]
        for line, _said, _facts in FIGURES:
            with self.subTest(line):
                self.assertEqual(checks.check_text(f"{RESUME}\n- {line}\n", "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0], clean)

    def test_a_long_line_is_read_in_linear_time(self):
        for piece in ("three quarters of ", "2/3 ", "9.000.000", "4O ", "1O", "x8 ", "from 4 to 2 "):
            with self.subTest(piece):
                assert_linear(self, lambda size, piece=piece: figures.unread(piece * size), 400)
                assert_linear(self, lambda size, piece=piece: figures.given(piece * size), 400)
        for piece in ("Hired 6O engineers and ", "7_000 robots, ", "made it x8 faster and "):
            with self.subTest(piece, read="against the sources"):
                assert_linear(self, lambda size, piece=piece: checks.figures_elsewhere(piece * size, f"{SOURCES}\n- Shipped 7,000 crates\n- Ran 8x the runs", "Resume"), 40)


if __name__ == "__main__":
    unittest.main()
