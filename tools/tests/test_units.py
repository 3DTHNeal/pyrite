"""The right number in another unit, "42 ms" where the facts say 42 s, is warned about with the fact quoted (#261). The
same amount said another way, "42 seconds" for 42 s or "0.5 s" for 500 ms, isn't. A unit is read from a closed table."""
import unittest

from support import SOURCES, assert_linear

import test_title_corpus as corpus
from pyrite import checks, units

ANOTHER_UNIT = "but your sources give"
FACTS = """- Cut motion-controller boot time from 42 s to 9 s
- Trimmed planner latency to 500 ms, down from 3 s, at 1,200 requests per minute
- Reads 0.5 m ahead of the robot, at 1.5 m/s
- Fit the image in 512 KB of flash, sent over a 2 Mbps link
- Robots carry 40 kg over 5 km, 6 days a week
- Ran the control loop at 15 kHz and the camera at 60 fps
- A pilot of 8 engineers over 6 weeks, then 18 months in production
- Cut nightly builds from 90 to 25 min
- Placed parts to within 80 µm
- Shipped 3 releases a month
- Answered pages within one hour, 24 hours a day
- Moved 70 tonnes a day through 300 ft of conveyor
- Wrote 11 device drivers; 14 people use them
- Programmed 8- and 16-bit parts for 8 weeks, and ran 10 Gb Ethernet to 10 racks
"""


class AnotherUnit(unittest.TestCase):
    # (the line, what the draft gives, what the facts give)
    WRONG = (
        # Time.
        ("- Cut motion-controller boot time from 42 ms to 9 ms.", "42 ms and 9 ms", "42 s and 9 s"),
        ("- Cut motion-controller boot time from 42ms to 9ms.", "42ms and 9ms", "42 s and 9 s"),
        ("- Cut boot time from 42 to 9 ms.", "42 ms and 9 ms", "42 s and 9 s"),
        ("- Cut boot time from 42 minutes to 9 minutes.", "42 minutes and 9 minutes", "42 s and 9 s"),
        ("- Cut a 42-minute boot.", "42-minute", "42 s"),
        ("- Cut boot time from 42 milliseconds.", "42 milliseconds", "42 s"),
        ("- Cut planner latency to 500 s.", "500 s", "500 ms"),
        ("- Cut planner latency to 500 µs.", "500 μs", "500 ms"),
        ("- Cut planner latency to 500 us.", "500 us", "500 ms"),
        ("- Ran a 6-month pilot.", "6-month", "6 weeks"),
        ("- Ran it for 18 weeks in production.", "18 weeks", "18 months"),
        ("- Cut nightly builds from 90 s to 25 s.", "90 s and 25 s", "90 min and 25 min"),
        ("- Cut nightly builds to 25 hrs.", "25 hrs", "25 min"),
        # Size.
        ("- Fit the image in 512 MB of flash.", "512 MB", "512 KB"),
        ("- Fit the image in 512 kilobits of flash.", "512 kilobits", "512 KB"),
        # Distance and weight.
        ("- Robots carry 40 lb over 5 miles.", "40 lb and 5 miles", "40 kg and 5 km"),
        ("- Placed parts to within 80 mm.", "80 mm", "80 μm"),
        ("- Ran 300 m of conveyor.", "300 m", "300 ft"),
        ("- Robots carry 40 g each.", "40 g", "40 kg"),
        # Rates.
        ("- Served 1,200 requests per second.", "1,200 requests per second", "1,200 requests per minute"),
        ("- Served 1,200 requests/s.", "1,200 requests/s", "1,200 requests per minute"),
        ("- Served 1,200 rps.", "1,200 rps", "1,200 requests per minute"),
        ("- Sent it over a 2 Gbps link.", "2 Gbps", "2 Mbps"),
        ("- Sent it over a 2 MB/s link.", "2 MB/s", "2 Mbps"),
        ("- Ran the control loop at 15 Hz.", "15 Hz", "15 kHz"),
        ("- Drove at 1.5 km/h.", "1.5 km/h", "1.5 m/s"),
        ("- Shipped 3 releases a week.", "3 releases a week", "3 releases a month"),
        ("- Moved 70 tonnes an hour.", "70 tonnes an hour", "70 tonnes a day"),
        ("- Ran 10 MB Ethernet.", "10 MB", "10 Gb"),
        ("- Ran it for 18+ weeks.", "18+ weeks", "18 months"),
        # A kind of unit the facts give that number in nowhere.
        ("- Drove the robot 42 km.", "42 km", "42 s"),
    )
    TRUE = (
        # Short, spelled out, joined on, plural or not.
        "- Cut motion-controller boot time from 42 s to 9 s.",
        "- Cut motion-controller boot time from 42 seconds to 9 seconds.",
        "- Cut motion-controller boot time from 42 to 9 seconds.",
        "- Cut motion-controller boot time from 42 secs to 9 sec.",
        "- Cut a 42-second boot to 9s.",
        "- Trimmed planner latency to 500 milliseconds.",
        "- Trimmed planner latency to 500 msec.",
        "- Fit the image in 512 kilobytes of flash.",
        "- Fit the image in 512kB of flash.",
        "- Fit the image in 512 KiB of flash.",
        "- Sent it over a 2 Mbit/s link.",
        "- Sent it over a link of 2 megabits per second.",
        "- Robots carry 40 kilograms over 5 kilometres.",
        "- Robots carry 40 kgs over 5 kilometers.",
        "- Placed parts to within 80 microns.",
        "- Placed parts to within 80 um.",
        "- Ran the control loop at 15 kilohertz.",
        "- Ran the camera at 60 frames per second.",
        "- Ran the camera at 60 Hz.",
        "- Served 1,200 requests/min.",
        "- Served 1,200 planner requests a minute.",
        "- Drove at 1.5 metres per second.",
        "- Moved 70 tonnes per day through 300 feet of conveyor.",
        "- Shipped 3 releases every month.",
        "- Shipped 3 releases monthly.",
        "- Ran a 6-week pilot.",
        "- Worked 6 days a week.",
        "- Cut nightly builds from 90 min to 25 minutes.",
        "- Programmed 8-bit and 16-bit parts.",
        "- Programmed 8/16-bit parts.",
        "- Ran 10 Gbps Ethernet.",
        "- Ran 10 Gbit/s Ethernet.",
        "- Ran it for 18+ months in production.",
        # m is minutes or metres.
        "- Cut nightly builds from 90m to 25m.",
        "- Reads 0.5m ahead of the robot.",
        # The same amount in another unit.
        "- Trimmed planner latency to 0.5 s.",
        "- Cut planner latency from 3 s, or 3,000 ms.",
        "- Ran it 1.5 years in production.",
        "- A pilot of 42 days.",
        "- Served 20 requests a second.",
        "- Fit the image in 0.5 MB of flash.",
        "- Answered pages within 60 minutes.",
        "- Robots carry 40 kg over 3.1 miles.",
        # No unit, or no fact with one, so there's nothing to hold it to.
        "- Mentored 9 engineers.",
        "- Wrote 11 ms-accurate device drivers.",
        "- Cut boot time from 42 to 9.",
        "- Hired 14 people in 6 weeks.",
        # Not a unit.
        "- Grew sales $9 a month.",
        "- Ran builds in the 90s.",
        "- Taught 6 second-year students.",
        "- Supported 5 month-end closes.",
        "- Hired 3 engineers a month after the launch.",
        "- Cut boot time to 9 in production.",
        "- Used 5G modems and 2 D-cell packs.",
    )

    def warned(self, line, sources=FACTS):
        found = checks.count_warnings(checks.matchable(line), checks.matchable(sources), "Resume")
        return [warning for warning in found if ANOTHER_UNIT in warning and corpus.COUNTED_ELSEWHERE not in warning]

    def test_a_number_in_another_unit_warns_once_and_quotes_the_fact(self):
        for line, given, held in self.WRONG:
            with self.subTest(line):
                found = self.warned(line)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(f"Resume gives {given} in "), found[0])
                self.assertIn(f"{ANOTHER_UNIT} {held}: '", found[0])

    def test_the_same_amount_said_another_way_has_no_warning(self):
        for line in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.warned(line), [])

    def test_a_unit_spelled_another_way_is_no_other_thing(self):
        """"42 seconds" was warned about as a thing the facts, saying 42 s, never counted."""
        for line in ("- Cut motion-controller boot time from 42 seconds to 9 seconds.", "- Fit the image in 512 kilobytes of flash.",
                     "- Robots carry 40 kilograms over 5 kilometres.", "- Trimmed planner latency to 0.5 seconds.",
                     "- Ran the camera at 60 frames per second."):
            with self.subTest(line):
                self.assertEqual(checks.count_warnings(line, FACTS, "Resume"), [])

    # (the fact, lines that say no more than it does, lines that say something else)
    LOGS = "- Moved 2 TB per day of logs from 40 robots"
    LATER = (
        # How often, said later in the same clause (#698).
        (LOGS, ("Moved 2 TB of logs daily.", "Moved 2 TB of robot logs every day.", "Moved 2 TB of logs each day across 40 robots.",
                "Moved 2 TB of logs a day.", "Moved 2 TB of compressed logs per day; nothing lost.", "Moved 2 TB daily.", "Moved 2 TB daily from 40 robots."),
         ("Moved 2 TB of logs.", "Moved 2 TB of logs weekly.", "Moved 2 TB of logs every month.", "Moved 2 GB of logs daily.", "Moved 2 TB weekly.",
          "Moved 2 TB of logs, then checked them daily.", "Moved 2 TB of logs in daily batches.", "Moved 2 TB of logs in a week.",
          "Moved 2 TB of logs. Ran it daily.", "Moved 2 TB of logs and ran 3 checks a day.")),
        ("- Moved 2 TB of logs daily", ("Moved 2 TB per day of logs.", "Moved 2 TB a day.", "Moved 2 TB of logs."), ("Moved 2 TB a week.",)),
        # A flat amount said as a rate was no warning, and isn't one now.
        ("- Moved 2 TB of logs", ("Moved 2 TB of logs daily.",), ("Moved 2 GB of logs daily.",)),
        # "down" and "up" after a unit are no thing counted.
        ("- Cut boot time from 42 s to 9 s", ("Cut boot time from 42 s down to 9 s.", "Cut boot time from 42 seconds down to 9 seconds.", "Cut boot time from 42 down to 9 s.",
                                              "Cut a 42 s boot to 9 s.", "Took boot time 42 s down to 9 s."),
         ("Cut boot time from 42 ms down to 9 ms.", "Cut boot time from 42 down to 9 ms.", "Cut 42 robots down to 9 s.", "Took 42 down payments.")),
        ("- Raised the load from 40 kg to 90 kg", ("Raised the load from 40 kg up to 90 kg.", "Raised the load from 40 up to 90 kg."), ("Raised the load from 40 lb up to 90 lb.",)),
        # What was counted is still read with how often between.
        ("- Closed 300 tickets a day", ("Closed 300 daily tickets.", "Closed 300 tickets daily."), ("Closed 300 daily outages.", "Trained 300 people daily.")),
    )

    def test_how_often_said_later_in_the_clause_and_down_and_up(self):
        for fact, true, wrong in self.LATER:
            for line in true:
                with self.subTest(fact, line=line):
                    self.assertEqual(checks.count_warnings(checks.matchable(f"- {line}"), checks.matchable(fact), "Resume"), [])
            for line in wrong:
                with self.subTest(fact, line=line):
                    self.assertTrue(checks.count_warnings(checks.matchable(f"- {line}"), checks.matchable(fact), "Resume"))

    def test_the_whole_warning(self):
        self.assertEqual(self.warned("- Cut motion-controller boot time from 42 ms to 9 ms."), [
            "Resume gives 42 ms and 9 ms in 'Cut motion-controller boot time from 42 ms to 9 ms.', but your sources give "
            "42 s and 9 s: 'Cut motion-controller boot time from 42 s to 9 s'. If the line is true, add it to your fact bank; "
            "if not, write it as your record does."])

    def test_a_fact_the_resume_spells_another_way_is_said_once(self):
        found = self.warned("- Cut boot time from 42 ms.", FACTS + "- Took the boot from 42 seconds to nine.\n")
        self.assertIn("give 42 s: 'Cut", found[0])
        self.assertIn("42 seconds to nine", found[0])

    def test_two_facts_are_each_quoted(self):
        found = self.warned("- Cut planner latency from 42 ms to 500 s.")
        self.assertEqual(len(found), 2, found)
        self.assertIn("boot time", found[0])
        self.assertIn("planner latency to 500 ms", found[1])

    def test_how_often_a_thing_happened_is_no_other_unit_for_a_length_of_time(self):
        facts = "- Took charge of the ward on 3 shifts a week\n"
        found = checks.count_warnings("- Ran the ward for 3 years.", facts, "Resume")
        self.assertEqual(len(found), 1, found)
        self.assertIn("only for something else", found[0])
        self.assertEqual(len(self.warned("- Took charge of the ward on 3 shifts a month.", facts)), 1)

    def test_a_fact_in_the_same_kind_of_unit_is_the_one_quoted(self):
        facts = "- Drove 5 km a run\n- Ran 5 days of trials\n"
        found = self.warned("- Drove 5 miles a run.", facts)
        self.assertIn("give 5 km: 'Drove 5 km a run'.", found[0])
        self.assertEqual(self.warned("- Ran 5 days of trials.", facts), [])

    def test_every_source_line_said_again_has_no_warning(self):
        for sources in (FACTS, SOURCES):
            for row in sources.splitlines():
                with self.subTest(row):
                    self.assertEqual(self.warned(row, sources), [])

    def test_it_warns_and_never_blocks_in_each_kind_of_draft(self):
        for kind in ("resume", "letter", "answer"):
            with self.subTest(kind=kind):
                errors, warnings = corpus.draft_result(kind, "- Cut motion-controller boot time from 42 ms to 9 ms.")
                self.assertEqual(errors, [])
                self.assertEqual(len([warning for warning in warnings if ANOTHER_UNIT in warning]), 1, warnings)

    def test_an_amount_the_facts_never_write_still_blocks(self):
        """Numbers stay as measured: 500 ms doesn't put 0.5 in the fact bank."""
        errors, _ = corpus.draft_result("resume", "- Cut planner latency to 0.5 s.", ("- Cut planner latency to 500 ms",))
        self.assertTrue([error for error in errors if "numbers not in the fact bank: 0.5" in error], errors)

    def test_a_long_line_takes_linear_time(self):
        for piece in ("2 TB of logs ", "2 TB of a ", "42 s down ", "cut 42 seconds ", "cut by 42 seconds ", "42 down to ", "42 ms ", "42 to ", "42-", "9 a ", "42 requests planner served per ", "42 ms to 9 ms and ", "9/"):
            def read(size, piece=piece):
                checks.count_warnings("- " + piece * (size // len(piece)), FACTS, "Resume")
            with self.subTest(piece):
                assert_linear(self, read, 4000)


class TheRightAmountOfAnotherThing(unittest.TestCase):
    """#718: an amount the facts give, unit and all, is held to what it measures however either spells the unit."""

    # (the unit as the facts spell it, as the draft does)
    SPELLED = (("s", "s"), ("s", "seconds"), ("s", "secs"), ("seconds", "s"), ("seconds", "seconds"))
    FACT = "- Cut planner boot time from 42 {0} to 9 {0}"
    WRONG = ("Cut customer wait from 42 {0} to 9 {0}.", "Cut customer wait from 42 to 9 {0}.", "Cut customer wait 42–9 {0}.",
             "Cut a 42-{1} customer wait.", "Customer wait fell to 9 {0}.", "Took 42 {0} off the customer wait.",
             "Answered each customer in 9 {0}.", "Won back 9 {0} per customer.", "Saved 42 {0}.",
             # What it was before or after isn't how much it changed by.
             "Cut planner boot time by 42 {0}.", "Cut planner boot time by about 9 {0}.", "Reduced boot by 42 {0}.")
    TRUE = ("Cut planner boot time from 42 {0} to 9 {0}.", "Cut boot time from 42 to 9 {0}.", "Took planner boot from 42 {0} to 9 {0}.",
            "The planner now boots in 9 {0}.", "Brought boot time down to 9 {0}.", "Cut a 42-{1} planner boot.",
            "Boot went from 42 {0} to 9 {0}.", "Reduced planner boot to 9 {0} by loading maps late.")

    def found(self, line, facts):
        return checks.count_warnings(checks.matchable(f"- {line}"), checks.matchable(facts), "Resume")

    def test_however_each_is_spelled(self):
        for held, given in self.SPELLED:
            for lines, warned in ((self.WRONG, True), (self.TRUE, False)):
                for line in lines:
                    line = line.format(given, given.removesuffix("s") if given != "s" else "s")
                    with self.subTest(line, held=held):
                        self.assertEqual(bool(self.found(line, self.FACT.format(held))), warned)

    # (the fact, true lines, untrue ones)
    OTHERS = (
        ("- Robots carry 40 kg over 5 km", ("Built robots that carry 40 kilograms over 5 kilometers.", "Robots carry 40 kilograms each."),
         ("Lost 40 kilograms.", "Cycled 5 kilometers to the office.")),
        ("- Fit the image in 512 KB of flash", ("Fit the image in 512 kilobytes.", "Kept the flash image to 512 KB."), ("Cut the invoice export to 512 kilobytes.", "Cut the invoice export to 512 KB.")),
        ("- Ran the camera at 60 fps", ("Ran the camera at 60 frames per second.",), ("Drew the payroll charts at 60 frames per second.",)),
        # In another unit, where the facts give the same number of something else besides.
        ("- Latency of 500 ms on the arm bus\n- Kept a tolerance of 0.5 mm on the gripper",
         ("Held arm bus latency to 0.5 seconds.", "Kept a tolerance of 500 microns on the gripper."), ("Cut queueing by 0.5 seconds.", "Cut queueing by 0.5 s.", "Read 0.5 seconds ahead of the robot.")),
        # A change that's also one of the two amounts, and one the facts give as a change.
        ("- Cut release time from 12 weeks to 6 weeks", ("Cut release time by 6 weeks.",), ("Cut release time by 12 weeks.", "Saved 12 weeks.")),
        ("- Cut planner boot time by 42 s", ("Cut planner boot time by 42 seconds.",), ("Cut customer wait by 42 seconds.",)),
        # How often, with nothing counted.
        ("- Hired 4 engineers; 2 promoted", ("Hired 4 engineers.",), ("Hired 4 daily.", "Hired 4 weekly; 2 promoted.")),
        ("- Closed 300 tickets a day", ("Closed 300 daily.", "Closed 300 tickets daily."), ("Closed 300 weekly.",)),
        # How long a thing was kept is its retention (#734).
        ("- Set a 30-day retention for logs",
         ("Kept data for 30 days.", "Kept the logs for 30 days.", "Stored customer records for 30 days.", "Retains backups for up to 30 days."),
         ("Kept the plant running for 30 days.", "Trained staff for 30 days.", "Kept the data team for 30 days.", "Kept data after 30 days of tests.")),
        # A unit's full stop inside a sentence doesn't end it, and a line word for word a fact's own is about what the fact is.
        ("- Lifted up to 50 lbs. for 10-hour shifts",
         ("Lifted up to 50 lbs. for 10-hour shifts.", "Lifted 50 lbs. on every shift.", "Handled 50-lb. loads through 10-hour shifts."),
         ("Cut scrap by 50 lbs. with a new saw.", "Cut scrap by 50 lbs. Worked 10-hour shifts.", "Saved 50 lbs.")),
        ("- Lifted up to 50 lbs.", ("Lifted up to 50 lbs.", "Lifted up to 50 lbs"), ("Saved 50 lbs.", "Cut scrap by 50 lbs.")),
        ("- Drove 40 ft. trailers for 6 years", ("Drove 40 ft. trailers for 6 years.",), ("Dug a 40 ft. well.",)),
        # Years of work are said in a writer's own words. A line that says what else was measured is still held to it.
        ("- 12 years in embedded firmware and robotics",
         ("Engineer with 12 years of experience.", "I have spent 12 years building motor controllers.", "For 12 years I have shipped control software."),
         ("Cut payroll processing time to 12 years.",)),
    )

    def test_other_units_and_how_often(self):
        for facts, true, wrong in self.OTHERS:
            for lines, warned in ((wrong, True), (true, False)):
                for line in lines:
                    with self.subTest(line):
                        self.assertEqual(bool(self.found(line, facts)), warned)

    def test_what_it_says(self):
        fact = self.FACT.format("s")
        self.assertEqual(self.found("Cut customer wait from 42 seconds to 9 seconds.", fact), [
            "Resume gives 42 seconds for 'customer wait' in 'Cut customer wait from 42 seconds to 9 seconds.', but your sources give "
            "42 seconds only for something else: 'Cut planner boot time from 42 s to 9 s'. If 42 seconds is true of customer wait, "
            "add it to your fact bank; if not, change the line."])
        self.assertEqual(self.found("Cut planner boot time by 42 seconds.", fact), [
            "Resume gives 42 seconds as how much something changed in 'Cut planner boot time by 42 seconds.', but your sources give it "
            "only as what it was before or after: 'Cut planner boot time from 42 s to 9 s'. If the line is true, add it to your fact "
            "bank; if not, change the line."])
        self.assertIn("your sources give 0.5 seconds only for something else: 'Latency of 500 ms on the arm bus'",
                      self.found("Cut queueing by 0.5 seconds.", self.OTHERS[3][0])[0])


class Table(unittest.TestCase):
    def test_no_symbol_is_a_word_too(self):
        """A short unit that's also a word would read "9 in production" as nine inches."""
        self.assertEqual(units.SYMBOLS.keys() & checks.COUNT_STOP, set())


if __name__ == "__main__":
    unittest.main()
