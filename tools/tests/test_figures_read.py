"""Figures the assay reads past, "twentyfold", "x8", "three quarters", "2/3" and "$3.000.000" among them, are worth a look when
no source gives them (#285). None blocks: that's the assay's to do, and once it does these say nothing."""
import unittest

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES, assert_linear

from pyrite import checks, figures

SAYS = "and no line of your sources gives"

# Each line a draft may have, what the warning calls the figure, and facts that give it.
FIGURES = [
    ("Cut the build time twentyfold.", "twentyfold, or 20x", ("Cut the build time 20x", "Cut the build time from 40 hours to 2 hours", "Cut the build time twentyfold")),
    ("Cut the build time fiftyfold.", "fiftyfold, or 50x", ("Made the build 50 times faster",)),
    ("Made the build x8 faster.", "x8, or 8x", ("Made the build 8x faster", "An eightfold gain in the build", "Ran the build 8 times as often")),
    ("Made the build ×8 faster.", "×8, or 8x", ("Made the build ×8 faster",)),
    ("Made the build x2.5 faster.", "x2.5, or 2.5x", ("The build went from 5 minutes to 2",)),
    ("Sped up the build 8-times.", "8-times, or 8x", ("Made the build 8x faster",)),
    ("Paid for the bench 8 times over.", "8 times over, or 8x", ("The bench made back 8x its cost",)),
    ("Cut the build time by three quarters.", "three quarters, or 75%", ("Cut the build time 75%", "Cut the build time by 3/4", "The build went from 40 minutes to 10")),
    ("Three quarters of the fleet runs it.", "Three quarters, or 75%", ("9 of 12 robots run it", "About 75 percent of the fleet runs it")),
    ("Cut the build time by three-fourths.", "three-fourths, or 75%", ("Cut the build time by three-quarters",)),
    ("Cut the build time by one-third.", "one-third, or 33%", ("Cut the build time by a third", "Cut the build time 33%")),
    ("Cut the build time by a half.", "a half, or 50%", ("Halved the build time", "Cut the build time by half", "Cut the build time 50%")),
    ("Cut the build time by 2/3.", "2/3, or 67%", ("Cut the build time by two thirds", "Cut the build time 66%", "Cut the build time 66.7%")),
    ("2/3 of the fleet runs it.", "2/3, or 67%", ("8 out of 12 robots run it",)),
    ("Cut the build time by about ⅔.", "2/3, or 67%", ("Cut the build time by 2/3",)),
    ("Cut the build time by ¾.", "3/4, or 75%", ("Cut the build time by ¾",)),
    ("Wrote 2/3 as much code.", "2/3, or 67%", ("Wrote two thirds as much code",)),
    ("Cut the build time x3-x4.", "x3, or 3x", ("Cut the build time threefold",)),
    ("Nine-tenths of the fleet runs it.", "Nine-tenths, or 90%", ("90% of the fleet runs it",)),
    ("Raised uptime by seven eighths.", "seven eighths, or 88%", ("Raised uptime 87.5%",)),
    ("Saved $3.000.000 a year.", "$3.000.000, or 3,000,000", ("Saved $3M a year", "Saved $3,000,000 a year", "Saved $3 million a year")),
    ("Saved €9.000 a year.", "€9.000, or 9,000", ("Saved €9,000 a year", "Saved €9K a year")),
    ("Shipped 9.000.000 units.", "9.000.000, or 9,000,000", ("Shipped 9 million units",)),
    ("Shipped 9_000 units.", "9_000, or 9,000", ("Shipped 9,000 units",)),
    ("Closed a 7-figure deal.", "7-figure, a sum 7 figures long", ("Closed a deal worth $2.4M", "Closed a seven-figure deal", "Closed a $1,200,000 deal")),
    ("Saved 7 figures a year.", "7 figures, a sum 7 figures long", ("Saved $4 million a year",)),
    ("Ran 4O test benches.", "4O, or 40", ("Ran 40 test benches",)),
    ("Ran 1OO test benches.", "1OO, or 100", ("Ran 100 test benches",)),
    ("Cut the build time 4O%.", "4O, or 40", ("Cut the build time 40%",)),
]

# The same shapes, saying something else.
SOMETHING_ELSE = [
    "Kept the bench running 24/7.", "Split the work 50/50.", "Moved the tools from Python 2/3 to one version.", "Bridged ROS 1/2 nodes.",
    "Led phase 2/3 of the rollout.", "Drilled 3/8-inch holes.", "Built a 1/4 scale model.", "Wired I/O and SPI/I2C.", "Shipped it on 3/4.",
    "Ran the lab for three quarters.", "Beat the plan in the last three quarters.", "Planned over three quarters of growth.",
    "Grew the team in one quarter.", "Worked a half day.", "Moved the start by a half hour.", "Fitted a PCIe x8 card.", "Built for x86 and x64.",
    "Printed 3 x 4 grids.", "Set the address to 192.168.100.200.", "Drew a report with 7 figures and 3 tables.", "Fixed Figure 7.",
    "Measured 3.300 V rails.", "Used GPT-4o and CO2 sensors.", "Read H2O levels.", "Ran a third-party audit.", "Tuned the l2 norm.",
    "Turned manifold data into maps.", "Released v1.200.300.", "Launched the third quarter's plan.", "Ran it 8 times.", "Kept I2C and O2 lines.",
]


def warned(line, facts=(), kind="resume"):
    text = f"{RESUME}\n- {line}\n" if kind == "resume" else LETTER.replace("\n\n", f"\n\n{line}\n\n", 1) if kind == "letter" else line
    sources = "\n".join([SOURCES, *(f"- {fact}" for fact in facts)])
    company, title = LETTER_ROLE if kind == "letter" else ("Acme", "Principal Engineer")
    return checks.check_text(text, kind, CFG, sources, company, title)[1]


class Figures(unittest.TestCase):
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

    def test_a_misread_figure_isnt_also_asked_about_by_its_digits(self):
        """"¾" was asked about as a 3, and "7-figure" as 7 of something else."""
        for line, _said, _facts in FIGURES:
            with self.subTest(line):
                self.assertEqual([warning for warning in warned(line) if "but your sources give" in warning], [])
        # The rest of the line is read as before.
        self.assertTrue(any("but your sources give 8 only" in warning for warning in warned("Cut the build time by ¾ on 8 satellites.")))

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

    def test_nothing_blocks_for_it(self):
        clean = checks.check_text(RESUME, "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0]
        for line, _said, _facts in FIGURES:
            if "4O" not in line and "1OO" not in line:  # The letter O by itself is a term no source has, as it was before.
                with self.subTest(line):
                    self.assertEqual(checks.check_text(f"{RESUME}\n- {line}\n", "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0], clean)

    def test_a_long_line_is_read_in_linear_time(self):
        for piece in ("three quarters of ", "2/3 ", "9.000.000", "4O ", "1O", "x8 ", "from 4 to 2 "):
            with self.subTest(piece):
                assert_linear(self, lambda size, piece=piece: figures.unread(piece * size), 400)
                assert_linear(self, lambda size, piece=piece: figures.given(piece * size), 400)


if __name__ == "__main__":
    unittest.main()
