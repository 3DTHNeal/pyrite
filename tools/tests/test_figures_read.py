"""Figures the assay reads past, "twentyfold", "x8", "three quarters" and "2/3" among them, are worth a look when no source gives
them, and none blocks, since a true line says the same. A number written in a way that can't be anything else, "$3.000.000" or
"USD900K", is held to the sources as any other is (#285)."""
import re
import unittest

from support import CFG, LETTER, LETTER_ROLE, RESUME, SOURCES, assert_linear

from pyrite import checks, figures

SAYS = "and no line of your sources gives"

# Each line a draft may have whose number the assay reads by what it says (1.11), what its finding calls it, and facts that
# give it. By its digits alone, or not read at all, a made-up one passed.
BLOCKS = [
    ("Saved $3.000.000 a year.", "3000000", ("Saved $3M a year", "Saved $3,000,000 a year", "Saved $3 million a year")),
    ("Raised USD900K.", "900000", ("Raised $900K", "Raised $900,000")),
    ("Ran it for 5.000 hours.", "5", ("Ran it for 5,000 hours", "Milled it to 5 mm")),  # To some it's five.
    ("Shipped 9_000 units.", "9000", ("Shipped 9,000 units",)),
]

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
    # The words between "by" and a part, and a part that a cut left. "By half" and "by a third" block.
    ("Cut the build time by more than half.", "more than half, or 50%", ("Cut the build time by half", "Cut the build time 55%", "The build time fell 60 percent")),
    ("Cut the build time by nearly half.", "nearly half, or 50%", ("Cut the build time 45%", "The build went from 40 minutes to 22")),
    ("Cut the build time by at least half.", "at least half, or 50%", ("Halved the build time", "Cut the build time 58%")),
    ("Cut the build time by just over half.", "just over half, or 50%", ("Cut the build time 52%",)),
    ("Cut the build time by up to half.", "up to half, or 50%", ("Cut the build time 45%",)),
    ("Cut the build time by about a third.", "about a third, or 33%", ("Cut the build time by a third", "Cut the build time about 35%", "Cut the build time 30%")),
    ("Cut the build time by almost a fifth.", "almost a fifth, or 20%", ("Cut the build time 17%",)),
    ("Cut the build time to a third.", "a third, or 33%", ("Cut the build time by two thirds", "Cut the build time 67%", "The build went from 42 minutes to 14")),
    ("Cut the build time to one third.", "one third, or 33%", ("Cut the build time to a third", "Cut the build time 67%")),
    ("Cut the build time to about a third.", "about a third, or 33%", ("Cut the build time 65%",)),
    ("Cut the build time to half.", "half, or 50%", ("Cut the build time 50%",)),
    ("Made the build three times faster.", "three times, or 3x", ("Made the build 3x faster", "Made the build 3 times faster", "Tripled the build's speed", "The build went from 30 minutes to 10")),
    ("Ran five times as many builds.", "five times, or 5x", ("Ran 5x the builds", "Ran five times as many builds")),
    ("Handled three times the volume.", "three times, or 3x", ("Tripled the volume",)),
    ("Cut the build time by 2/3.", "2/3, or 67%", ("Cut the build time by two thirds", "Cut the build time 66%", "Cut the build time 66.7%")),
    ("2/3 of the fleet runs it.", "2/3, or 67%", ("8 out of 12 robots run it",)),
    ("Cut the build time by about ⅔.", "2/3, or 67%", ("Cut the build time by 2/3",)),
    ("Cut the build time by ¾.", "3/4, or 75%", ("Cut the build time by ¾",)),
    ("Wrote 2/3 as much code.", "2/3, or 67%", ("Wrote two thirds as much code",)),
    ("Cut the build time x3-x4.", "x3, or 3x", ("Cut the build time threefold",)),
    ("Nine-tenths of the fleet runs it.", "Nine-tenths, or 90%", ("90% of the fleet runs it",)),
    ("Raised uptime by seven eighths.", "seven eighths, or 88%", ("Raised uptime 87.5%",)),
    ("Saved €9.000 a year.", "€9.000, or 9,000", ("Saved €9,000 a year", "Saved €9K a year")),
    ("Shipped 9.000.000 units.", "9.000.000, or 9,000,000", ("Shipped 9 million units",)),
    ("Set the count to 7_000.", "7_000, or 7,000", ("Counted 7,000 of them",)),  # A part's name as easily, with nothing after it.
    ("Closed a 7-figure deal.", "7-figure, a sum 7 figures long", ("Closed a deal worth $2.4M", "Closed a seven-figure deal", "Closed a $1,200,000 deal")),
    ("Saved 7 figures a year.", "7 figures, a sum 7 figures long", ("Saved $4 million a year",)),
    ("Ran 4O test benches.", "4O, or 40", ("Ran 40 test benches",)),
    ("Ran 1OO test benches.", "1OO, or 100", ("Ran 100 test benches",)),
    ("Cut the build time 4O%.", "4O, or 40", ("Cut the build time 40%",)),
    # A share in a word, of what came of the work, yours or others'.
    ("Most of the assemblers I hired had been promoted within a year.", "most of, or over half",
     ("Promoted 5 of 7 assemblers within a year", "Promoted 71% of the assemblers I hired", "Every assembler I hired was promoted")),
    ("Nearly all of our patients said in surveys they'd come back.", "nearly all of, or close to all", ("96% of patients said in surveys they'd come back",)),
    ("By June almost all of my students had graduated.", "almost all of, or close to all", ("22 of 24 students graduated by June",)),
    ("Resolved most of the open tickets.", "most of, or over half", ("Resolved most of the open tickets in a month", "Resolved 9 of 12 open tickets")),
    ("The vast majority of our customers renewed.", "the vast majority of, or over half", ("Renewed 80% of customers",)),
]

# The same shapes, saying something else.
SOMETHING_ELSE = [
    "Kept the bench running 24/7.", "Split the work 50/50.", "Moved the tools from Python 2/3 to one version.", "Bridged ROS 1/2 nodes.",
    "Led phase 2/3 of the rollout.", "Drilled 3/8-inch holes.", "Built a 1/4 scale model.", "Wired I/O and SPI/I2C.", "Shipped it on 3/4.",
    "Ran the lab for three quarters.", "Beat the plan in the last three quarters.", "Planned over three quarters of growth.",
    "Grew the team in one quarter.", "Worked a half day.", "Moved the start by a half hour.", "Fitted a PCIe x8 card.", "Built for x86 and x64.",
    "Printed 3 x 4 grids.", "Set the address to 192.168.100.200.", "Drew a report with 7 figures and 3 tables.", "Fixed Figure 7.",
    "Measured 3.300 V rails.", "Used GPT-4o and CO2 sensors.", "Read H2O levels.", "Ran a third-party audit.", "Tuned the l2 norm.",
    "Led more than half the team.", "Ran the bench three times a week.", "Expanded to a third site.", "Worked with a third party.", "Expanded to a third.",
    "Cut the cost to a third party.", "Moved the line to a third shift.", "Cut the crew down to a third shift.", "Beat the plan for three quarters running.",
    "Cut the start by about half an hour.", "Moved the date by nearly half a day.", "Served three times as chair.", "Won it three times the year I joined.",
    # What most of them were or did all day, most of a time, or most of one thing.
    "Most of my patients were elderly.", "I know most of the tools in your posting.", "I spent most of my days on the phone.", "Most of the calls came before nine.",
    "Most of my career has been at a front desk.", "I did most of the wiring myself.", "Most of the trucks came in before dawn.", "Most of the crew spoke two languages.",
    "I learned most of what I know from the night crew.", "Most of my students walked to school.", "Almost all of my mornings began with a song.",
    "Most of all, I like the people.", "I stayed calm most of the time.", "Most people never call twice.", "Most of the bugs were typos.",
    "Most of the nurses who trained me said the same thing: slow down.", "I wrote most of the tests.",
    "Moved up to half-time work.", "Turned manifold data into maps.", "Released v1.200.300.", "Launched the third quarter's plan.", "Ran it 8 times.", "Kept I2C and O2 lines.",
]

# True lines, with a source that has the digits for something else, or says it another way. None blocks, and each is asked about once
# at most.
TRUE = [
    ("Ranked first in the region in sales x3.", "Top of the region for sales in 2019, 2021 and 2022. Ran 3 crews"), ("VP Sales x3.", "VP of Sales at 3 firms"),
    ("Trimmed the paper to 4 figures.", "Cut the paper from 9 figures to 4"), ("Shaved 1/8 off the flange to clear the bolt.", "Took 0.125 in off the flange; 1 bolt of 8 was hitting"),
    ("Moved the mount by 3/4 of an inch.", "Moved the mount 0.75 inch; 3 mounts, 4 bolts"), ("Tuned layer 2/3 of the network.", "Tuned layers 2 and 3"),
    ("Wrapped up the pilot by 3/4.", "Pilot ended March 4; 3 sites, 4 crews"), ("Fitted x2 larger tanks.", "Fitted 2 larger tanks"), ("Drew 7 figures in the paper.", "7 figures"),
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

    def test_one_given_only_for_something_else_still_blocks(self):
        # Most blocked by their digits, or for a USD as a term, and mustn't pass because a source has the same amount of something else.
        for line, said, facts, kinds in (
                ("Raised USD3M for payroll.", "USD3M, or $3M,", ("Held a $3 million tooling budget",), ("resume", "answer")),
                ("Shipped 7_000 robots.", "7_000, or 7,000,", ("Shipped 7,000 crates",), ()),
                ("Shipped 17.000 robots.", "17.000, or 17,000,", ("Shipped 17,000 crates",), ("resume", "letter", "answer")),
                ("Ran a $3.000.000 payroll.", "$3.000.000, or $3,000,000,", ("Held a $3 million tooling budget",), ()),
                ("Ran a $7.300.000 payroll.", "$7.300.000, or $7,300,000,", ("Held a $7.3 million tooling budget",), ("resume", "letter", "answer"))):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, facts=facts, kind=kind):
                    errors, warnings = judged(line, facts, kind)
                    found = [message for message in errors + warnings if "only for something else" in message]
                    self.assertEqual(len(found), 1, (errors, warnings))
                    self.assertIn(f" gives {said}", found[0])
                    self.assertEqual(found[0] in errors, kind in kinds, found)

    def test_two_in_a_line_each_block(self):
        errors = judged("Raised USD3M for payroll and USD2M for ads.", ["Held a $3 million tooling budget", "Held a $2 million travel budget"])[0]
        self.assertEqual([error.split(" in ")[0] for error in errors], ["Resume gives USD3M, or $3M,", "Resume gives USD2M, or $2M,"])
        # The same one twice is the same term, and neither may hide behind the other.
        errors = judged("Raised USD3M for payroll and USD3M for ads.", ["Held a $3 million tooling budget"])[0]
        self.assertEqual([error.split(" in ")[0] for error in errors], ["Resume gives USD3M, or $3M,"])

    def test_one_given_for_the_same_thing_is_said_nothing_of(self):
        for line, facts in (
                ("Held a USD3M tooling budget.", ("Held a $3 million tooling budget",)), ("Shipped 7_000 crates.", ("Shipped 7,000 crates",)),
                ("Shipped 7.000 crates.", ("Shipped 7,000 crates",)), ("Made the bench 7_000 times faster.", ("Made the bench 7,000x faster",)),
                ("Ran the spindle at 9_000 rpm.", ("Spindle speed of 9,000 rpm",))):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, facts=facts, kind=kind):
                    errors, warnings = judged(line, facts, kind)
                    self.assertEqual([message for message in errors + warnings if "something else" in message or "not in " in message], [])

    def test_a_brief_or_advice_says_a_figure_once(self):
        def brief(line, facts=()):
            sources = "\n".join([SOURCES, *(f"- {fact}" for fact in facts)])
            return checks.check_brief(f"## What to say\n\n{line}\n", CFG, sources, "Acme", "Principal Engineer")
        for line, said in (("Shipped 7_000 robots.", "7000"), ("Raised USD900K.", "900000")):
            with self.subTest(line):
                errors, warnings = brief(line)
                self.assertEqual(warnings, [])
                [error] = errors
                self.assertTrue(error.endswith(said), error)
        self.assertEqual(brief("Shipped 9_000 robots.", ["Shipped 9,000 robots"]), ([], []))
        errors, warnings = brief("Shipped 9_000 invoices.", ["Shipped 9,000 robots"])
        self.assertEqual((len(errors + warnings), "only for something else" in (errors + warnings)[0]), (1, True))
        for line in ("Shipped 7_000 robots.", "Raised USD900K for payroll."):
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

    def test_a_rough_share_is_held_to_its_own_side_and_its_own_subject(self):
        for line, fact in (
                ("Cut the build time by more than half.", "Cut the build time 45%"), ("Cut the build time by more than half.", "Cut the build time 65%"),
                ("Cut the build time by nearly half.", "Cut the build time 55%"), ("Cut the build time by nearly half.", "Cut the build time 35%"),
                ("Cut the build time by about a third.", "Cut the build time 42%"), ("Cut the build time to a third.", "Cut the build time 35%"),
                ("Cut the build time by more than half.", "Overshoot fell 55%"), ("Cut the build time by about a third.", "Overshoot fell 35%"),
                ("Made the build three times faster.", "Made the build 2x faster")):
            with self.subTest(line, fact=fact):
                self.assertEqual(len([warning for warning in warned(line, [fact]) if SAYS in warning]), 1)

    def test_a_share_two_dates_or_a_row_of_sizes_divide_to_is_given_by_neither(self):
        third, half = "I cut scrap at Northbridge Robotics by nearly a third.", "I cut scrap at Northbridge Robotics by more than half."
        dates, sizes = "Ran the pilot from Nov 8 to Dec 24, 2025", "Tested builds on 8/16/32 GB controllers"
        elsewhere = ("Cut boot time by 33% on the test rig", "Used half of the bench space for the drive tests")
        for line, facts in (*((line, facts) for line in (third, half) for facts in ((dates,), (sizes,), elsewhere)),
                            ("I cut waiting time by about a third.", ("Cared for 2 to 3 patients a shift",)), (third, ("Rebuilt 7 of 21 lines",)),
                            ("Three quarters of the fleet runs it.", ("Cut overshoot by 75%",)), ("Made it three times faster.", (dates,)),
                            ("I took over the boot code and cut it by nearly a third.", ("Cut scrap on the line by 33%",))):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, facts=facts, kind=kind):
                    self.assertEqual(len([warning for warning in warned(line, facts, kind) if SAYS in warning]), 1)
        self.assertIn("gives it for that. They have it for something else: 'Cut boot time by 33% on the test rig'.",
                      next(warning for warning in warned(third, elsewhere) if SAYS in warning))
        self.assertTrue(blocked("I cut scrap by a third.", (dates,)))

    def test_a_part_of_a_whole_and_a_before_and_after_still_give_one(self):
        for line, fact in (("Three quarters of the lines were rebuilt.", "Rebuilt 9 of 12 lines"), ("I cut scrap by nearly a third.", "Cut scrap from 9% to 6%"),
                           ("I cut the build time by about two-thirds.", "The build went from 40 minutes to 14 on Mar 3"),
                           ("I cut scrap at Northbridge Robotics by nearly a third.", "Scrap down 31% at Lakeshore Instruments")):
            with self.subTest(line, fact=fact):
                self.assertEqual([warning for warning in warned(line, [fact]) if SAYS in warning], [])

    def test_the_plain_form_still_blocks(self):
        for line in ("Cut the build time by half.", "Cut the build time by a third.", "Made the build 3 times faster."):
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertTrue(any("not in the fact bank" in error for error in judged(line, kind=kind)[0]))
                    self.assertEqual([warning for warning in warned(line, kind=kind) if SAYS in warning], [])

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
                self.assertEqual([warning for kind in ("resume", "letter", "answer") for warning in warned(line, kind=kind) if SAYS in warning], [])

    def test_a_share_in_a_word_is_held_to_its_own_side_and_its_own_subject(self):
        hired, back = "Most of the assemblers I hired had been promoted within a year.", "Nearly all of our patients said in surveys they'd come back."
        for line, fact in ((hired, "Promoted 20% of the assemblers I hired"), (hired, "Cut scrap 71%"), (back, "60% of patients said in surveys they'd come back"),
                           ("Cut the build time by three quarters.", "Most of the build time was tests")):
            with self.subTest(line, fact=fact):
                self.assertEqual(len([warning for warning in warned(line, [fact]) if SAYS in warning]), 1)

    def test_a_true_line_is_asked_about_once_at_most(self):
        for line, fact in TRUE:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(blocked(line, [fact], kind), [])
                    self.assertLessEqual(len([warning for warning in warned(line, [fact], kind) if SAYS in warning or "something else" in warning]), 1)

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
            if "4O" not in line and "1OO" not in line:  # The letter O by itself is a term no source has.
                with self.subTest(line):
                    self.assertEqual(checks.check_text(f"{RESUME}\n- {line}\n", "resume", CFG, SOURCES, "Acme", "Principal Engineer")[0], clean)

    def test_a_long_line_is_read_in_linear_time(self):
        for piece in ("three quarters of ", "2/3 ", "9.000.000", "4O ", "1O", "x8 ", "from 4 to 2 ", "most of the people ", "nearly all ", "I resolved most of "):
            with self.subTest(piece):
                assert_linear(self, lambda size, piece=piece: figures.unread(piece * size), 400)
                assert_linear(self, lambda size, piece=piece: figures.given(piece * size), 400)
        for piece in ("Raised USD900K and ", "7_000 robots, ", "made it x8 faster and "):
            with self.subTest(piece, read="against the sources"):
                assert_linear(self, lambda size, piece=piece: checks.figures_elsewhere(piece * size, f"{SOURCES}\n- Shipped 7,000 crates\n- Ran 8x the runs", "Resume"), 40)


if __name__ == "__main__":
    unittest.main()
