"""The right number in another unit, "42 ms" where the facts say 42 s, is warned about with the fact quoted (#261). The
same amount said another way, "42 seconds" for 42 s or "0.5 s" for 500 ms, isn't. A unit is read from a closed table."""
import time
import unittest

from support import SOURCES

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
                     "- Robots carry 40 kilograms over 5 kilometres.", "- Reads 0.5 seconds ahead of the robot.",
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
        for piece in ("2 TB of logs ", "2 TB of a ", "42 s down ", "42 down to ", "42 ms ", "42 to ", "42-", "9 a ", "42 requests planner served per ", "42 ms to 9 ms and ", "9/"):
            with self.subTest(piece):
                timed = []
                for size in (4000, 16000):
                    line = "- " + piece * (size // len(piece))
                    start = time.perf_counter()
                    checks.count_warnings(line, FACTS, "Resume")
                    timed.append(time.perf_counter() - start)
                self.assertLess(timed[1], max(12 * timed[0], 0.5))


class Table(unittest.TestCase):
    def test_no_symbol_is_a_word_too(self):
        """A short unit that's also a word would read "9 in production" as nine inches."""
        self.assertEqual(units.SYMBOLS.keys() & checks.COUNT_STOP, set())


if __name__ == "__main__":
    unittest.main()
