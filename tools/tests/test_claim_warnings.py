"""What a draft says of a true number or a real honour that its sources don't: a percentage, or a count with no noun after
it, that measures something else (#595), and a win over an event the record gives as less than one, whatever the verb
(#603). Each only warns, quoting the source line, so each table has lines that must warn and true ones that mustn't."""
import datetime
import re
import unittest
from unittest import mock

from support import CFG, SOURCES, assert_linear

import test_title_corpus as corpus
from pyrite import checks

ELSEWHERE = "only for something else"
# The record the review found this in, with a drive engineer's facts.
DRIVES = """- Tuned current and velocity loops; cut belt start-up overshoot about 40% on the test line
- Built a hardware-in-the-loop rig with 140 automated tests, run nightly
- Cut drive firmware image size from 512 KB to 300 KB to fit a cheaper microcontroller
- Mentored 3 junior firmware engineers
- Renegotiated two vendor contracts, saving 18% on the tooling budget
- Drives come up 22% faster at start-up
- Raised line coverage from 60% to 85%
- Co-wrote a grant proposal funded at $450K; the lab director was PI
"""


class MeasuredElsewhere(unittest.TestCase):
    """#595: the number is in the record, and what it's said to measure isn't what the record measured with it."""

    # (the line, what the warning says the number is given for)
    MADE_UP = (
        ("- Automated hardware-in-the-loop regression tests for the drive line, cutting test time by 40%.", "test time"),
        ("- Cut test time 40%.", "test time"),
        ("- Reduced field defects by about 40%.", "field defects"),
        ("- Test time down 40% with nightly runs.", "Test time"),
        ("- Test time fell by 40%.", "Test time"),
        ("- Achieved a 40% reduction in build time.", "build time"),
        ("- 40% fewer field failures.", "field failures"),
        ("- Made releases 40% faster.", "releases"),
        ("- Improved team productivity by 40%.", "team productivity"),
        # The rest of the sentence is the fact's, and what's measured still isn't.
        ("- Tuned current and velocity loops on the belt drives, cutting energy use by 40%.", "energy use"),
        # The test line is where it was measured, not what was.
        ("- Cut test cost 40% on the new rig.", "test cost"),
        ("- Cut cloud costs 18%.", "cloud costs"),
        ("- Raised customer satisfaction from 60% to 85%.", "customer satisfaction"),
    )
    TRUE = (
        "- Tuned current and velocity loops; cut belt start-up overshoot about 40% on the test line.",
        "- Cut start-up overshoot 40%.",
        "- Cut startup overshoot by 40%.",
        "- Overshoot at start up fell 40%.",
        "- Belt overshoot down 40% after retuning the velocity loops.",
        "- A 40% drop in belt overshoot.",
        "- Achieved a 40% reduction in start-up overshoot on the test line.",
        "- Retuned the loops for 40% less overshoot.",
        "- Tuned the belt's velocity loops, a 40% improvement over the old controller.",
        "- Tuned belt start-up, with overshoot on the test line falling by about 40%.",
        "- Overshoot, measured on the test line, is down 40%.",
        "- Made belt starts 40% smoother by tuning the velocity loops.",
        "- Reduced how far the belt overshoots at start-up by 40%.",
        "I tuned the drive's current and velocity loops, which cut start-up overshoot by about 40%.",
        "I tuned the belt's velocity loops. That was a 40% improvement.",
        "- Saved 18% on tooling by renegotiating vendor contracts.",
        "- Cut the tooling budget 18%.",
        "- Made drive start-up 22% faster.",
        "- Line coverage rose from 60% to 85%.",
        "- Improved line coverage to 85%.",
        "My tuning of the velocity loops reduced it by about 40%.",
        "- Tuned the velocity loops for a 40% improvement on the test line.",
    )

    def warned(self, line, sources=DRIVES):
        return checks.count_warnings(line, sources, "Resume")

    def test_a_percentage_the_sources_give_for_something_else_warns_and_says_for_what(self):
        for line, measured in self.MADE_UP:
            with self.subTest(line):
                found = self.warned(line)
                self.assertTrue(found, "no warning")
                self.assertIn(ELSEWHERE, found[-1])
                self.assertIn(repr(measured), found[-1])

    def test_a_true_restatement_has_no_warning(self):
        for line in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.warned(line), [])

    def test_every_source_line_said_again_has_no_warning(self):
        for sources in (DRIVES, SOURCES):
            for row in sources.splitlines():
                with self.subTest(row):
                    self.assertEqual(self.warned(row, sources), [])

    def test_the_warning_quotes_the_facts_line(self):
        self.assertEqual(self.warned("- Automated regression tests, cutting test time by 40%."), [
            "Resume gives 40% for 'test time' in 'Automated regression tests, cutting test time by 40%.', but your sources "
            "give 40% only for something else: 'Tuned current and velocity loops; cut belt start-up overshoot about 40% on the "
            "test line'. If 40% is true of test time, add it to your fact bank; if not, change the line."])

    def test_a_fact_the_resume_says_in_nearly_the_same_words_is_quoted_once(self):
        again = DRIVES + "- Tuned current and velocity loops, cutting belt start-up overshoot about 40% on the test line.\n"
        self.assertEqual(self.warned("- Cut test time 40%.", again)[0].count("overshoot"), 1)
        other = DRIVES + "- Cut nightly build time 40%.\n"
        self.assertIn("nightly build time", self.warned("- Cut field defects 40%.", other)[0])

    def test_a_count_with_no_noun_after_it(self):
        for line in ("- Grew the customer base to 140.", "- Took boot time down to 140.", "- Raised $450K for robot arms."):
            with self.subTest(line):
                found = self.warned(line)
                self.assertEqual(len(found), 1, found)
        for line in ("- Built a rig and grew its automated tests to 140.", "- Junior engineers mentored: 3.",
                     "- Helped win a grant of $450K.", "- There were 3.", "- 3."):
            with self.subTest(line):
                self.assertEqual(self.warned(line), [])

    def test_a_number_and_the_one_it_came_from_are_one_warning(self):
        facts = "- Cut motion-controller boot time from 42 s to 9 s\n"
        self.assertEqual(len(self.warned("- Cut test time from 42 s to 9 s.", facts)), 1)
        self.assertEqual(self.warned("- The controller boots in 9 s instead of 42 s.", facts), [])

    def test_a_number_missing_from_the_sources_is_left_to_the_block(self):
        self.assertEqual(self.warned("- Cut test time by 35%."), [])

    def test_it_never_blocks_a_draft(self):
        facts = ("- Tuned current and velocity loops; cut belt start-up overshoot about 40% on the test line",)
        for kind in ("resume", "letter", "answer"):
            with self.subTest(kind=kind):
                errors, warnings = corpus.draft_result(kind, "- Automated regression tests, cutting test time by 40%.", facts)
                self.assertEqual(errors, [])
                self.assertEqual(len([warning for warning in warnings if ELSEWHERE in warning]), 1, warnings)

    def test_a_long_line_takes_linear_time(self):
        for piece in ("Cut test time by 40%, ", "cut test time and build time and more time ", "40% ", "a 40% cut in the time of ",
                      "test-time-", "reduced by 40 ", "Cut "):
            def read(size, piece=piece):
                checks.count_warnings(piece * (size // len(piece)) + "40%.", DRIVES, "Resume")
            with self.subTest(piece):
                assert_linear(self, read, 30_000)


class OnlyInADate(unittest.TestCase):
    """#905: a date's day and month back no count, and a number in words backs the same one in digits."""

    SAYS = "only in a date"
    WARNS = (
        # (the facts, the line, what it says is given)
        ("- Mentored junior engineers on the belt line (confirmed 2026-11-06)", "- Mentored 11 junior engineers on the belt line.", "11 engineers"),
        ("- Mentored junior engineers on the belt line (confirmed 2026-11-06)", "- Mentored 6 junior engineers on the belt line.", "6 engineers"),
        ("- Built test rigs (asked 2026-11-09)", "- Built 9 test rigs.", "9 rigs"),
        ("- Built test rigs (asked November 9, 2026)", "- Built 9 test rigs.", "9 rigs"),
        ("- Built test rigs (asked 9 Nov 2026)", "- Built 9 test rigs.", "9 rigs"),
        ("- Built test rigs (asked on Nov. 9th)", "- Built 9 test rigs.", "9 rigs"),
        ("- Built test rigs (asked 11/9/2026)", "- Built 9 test rigs.", "9 rigs"),
        ("- Built test rigs since 2026-07", "- Built test rigs for 7 months.", "7 months"),
        ("- Built test rigs (asked 2026-11-09)", "- Grew the rigs to 11.", "11"),
        # A range's end, and a count of them in brackets (#915).
        ("- Mentored junior engineers, 5 at first (confirmed 2026-11-06)", "- Mentored 5-11 engineers.", "11 engineers"),
        ("- Mentored junior engineers, 5 at first (confirmed 2026-11-06)", "- Mentored 5–11 engineers.", "11 engineers"),
        ("- Mentored junior engineers (confirmed 2026-11-06)", "- Mentored engineers (11 of them).", "11"),
        ("- On March 11 staff moved to the new line", "- Hired 11 staff.", "11 staff"),
        # A timeline backs only as long as it is.
        ("- Brightwater Motion, 2017 – 2026 (confirmed 2026-11-04)", "- Built controllers for 4 years.", "4 years"),
        # Each by itself: a degree's years aren't work, and months that are named aren't rounded past a year.
        ("- BS, Lakeshore, 2005 – 2009\n- Brightwater Motion, 2021 – 2026 (confirmed 2026-11-20)", "- 20 years of robotics.", "20 years"),
        ("- Brightwater Motion, Dec 2017 – Jan 2026 (confirmed 2026-11-10)", "- 10 years at Brightwater.", "10 years"),
        ("- Brightwater Motion, Nov 2025 – Jan 2026 (confirmed 2026-11-02)", "- Built controllers for 2 years.", "2 years"),
    )
    PASSES = (
        # In words, whole or in part of a bigger one.
        ("- Ran a pilot for seven months (confirmed 2026-07-04)", "- Ran a 7-month pilot."),
        ("- Ran a pilot for seven months (confirmed 2026-07-04)", "- Ran a pilot for 7 months."),
        ("- Mentored eleven engineers (confirmed 2026-11-06)", "- Mentored 11 engineers."),
        ("- Built twenty-five rigs (confirmed 2026-11-25)", "- Built 25 rigs."),
        # In digits beside a date.
        ("- Mentored 11 engineers (confirmed 2026-11-06)", "- Mentored 11 engineers."),
        ("- In May 5 engineers joined the belt line", "- Hired 5 engineers."),
        ("- In March 11 staff joined the belt line", "- Hired 11 staff."),
        ("- In March 11 people joined the belt line", "- Hired 11 people."),
        ("- Mentored 5-11 engineers (confirmed 2026-11-06)", "- Mentored 5-11 engineers."),
        ("- Supported the belt line (confirmed 2026-11-07)", "- Gave the belt line 24-7 support."),
        ("- Wrote the bus driver (confirmed 2026-11-06)", "- Wrote the RFC 5-11 driver."),
        ("- Wrote the test plan (confirmed 2026-11-04)", "- Lists 2-4 carry the higher rate."),
        # A draft's own dates, and a year a timeline gives.
        ("- Shipped the belt line (confirmed 2026-11-06)", "- Shipped the belt line on November 6, 2026."),
        ("- Shipped the belt line (confirmed 2026-11-06)", "- Shipped the belt line on 2026-11-06."),
        ("- Shipped the belt line (confirmed 2026-11-06)", "- Shipped the belt line on 6 Nov."),
        ("- Brightwater Motion, 2017 – 2026", "- Built controllers from 2017 to 2026."),
        ("- Brightwater Motion, 2017 – 2026", "- Joined in 2017."),
        # How long a timeline says.
        ("- Brightwater Motion, 2017 – 2026 (confirmed 2026-11-09)", "- Built controllers for 9 years."),
        ("- Brightwater Motion, Mar 2017 – Nov 2026 (confirmed 2026-11-09)", "- 9+ years of controllers."),
        ("- Brightwater Motion, Mar 2026 – Nov 2026 (confirmed 2026-11-08)", "- Built controllers for 8 months."),
        ("- Brightwater Motion, Dec 2017 – Jan 2026 (confirmed 2026-11-08)", "- 8 years at Brightwater."),
        # A number that's a name's, a list's or a label's.
        ("- Shipped the belt line (confirmed 2026-11-06)", "11. Shipped the belt line."),
        ("- Shipped the belt line (confirmed 2026-11-06)", "- Shipped phase 6."),
    )

    def warned(self, line, facts):
        return checks.count_warnings(checks.matchable(line), checks.matchable(facts), "Resume")

    def test_a_count_only_a_date_backs_warns(self):
        for facts, line, given in self.WARNS:
            with self.subTest(facts=facts, line=line):
                found = self.warned(line, facts)
                self.assertEqual(len(found), 1, found)
                self.assertIn(self.SAYS, found[0])
                self.assertIn(f"gives {given!r} in ", found[0])
                self.assertNotIn("2026", found[0].split(" in ", 1)[1])  # The date is never quoted as evidence.

    def test_what_the_sources_do_give_passes(self):
        for facts, line in self.PASSES:
            with self.subTest(facts=facts, line=line):
                self.assertEqual(self.warned(line, facts), [])

    def test_a_date_has_a_day_a_month_can_have(self):
        for says, date in (("May 31 opening", True), ("May 9th opening", True), ("May 40 opening", False), ("40 May opening", False)):
            with self.subTest(says):
                self.assertEqual(checks.IN_DATE.search(says) is not None, date)

    def test_one_as_a_pronoun_is_no_count(self):
        for says, counts in (("No one filed a patent", False), ("Known as one of the engineers people ask", False),
                             ("One-on-one coaching", False), ("The one who filed it", False), ("Filed one patent", True)):
            with self.subTest(says):
                self.assertEqual("1" in checks._worded(says), counts)

    def test_a_number_the_sources_never_give_is_still_the_blocks(self):
        facts = ("- Mentored junior engineers on the belt line (confirmed 2026-11-06)",)
        errors, warnings = corpus.draft_result("resume", "- Mentored 14 junior engineers on the belt line.", facts)
        self.assertTrue(any("14" in error for error in errors), errors)
        self.assertFalse(any(self.SAYS in warning for warning in warnings), warnings)

    def test_it_warns_and_never_blocks_nor_asks_claude_again(self):
        facts = ("- Mentored junior engineers on the belt line (confirmed 2026-11-06)",)
        for kind in ("resume", "letter", "answer"):
            with self.subTest(kind=kind):
                errors, warnings = corpus.draft_result(kind, "- Mentored 11 junior engineers on the belt line.", facts)
                self.assertEqual(errors, [])
                found = [warning for warning in warnings if self.SAYS in warning]
                self.assertEqual(len(found), 1, warnings)
                self.assertEqual(checks.polish_requests({"warnings": found}), [])

    def test_the_line_nearest_in_words_is_quoted_first_and_a_date_never(self):
        facts = """- Moved the office (confirmed 2026-11-06)
- Ran the rota (confirmed 2026-11-07)
- Drove the van (confirmed 2026-11-08)
- Ran 11 sprints
- Wrote 11 manuals
- Visited 11 sites
- Mentored 11 people who built test benches
"""
        found = self.warned("- Built 11 rigs for the test benches.", facts)
        self.assertEqual(len(found), 1, found)
        self.assertIn("only for something else: 'Mentored 11 people who built test benches'", found[0])
        self.assertNotIn("2026", found[0])

    def test_a_number_in_words_that_counts_something_else_is_said(self):
        found = self.warned("- Mentored 7 engineers.", "- Ran a pilot for seven months (confirmed 2026-07-04)")
        self.assertEqual(len(found), 1, found)
        self.assertIn("'Ran a pilot for seven months (confirmed 2026-07-04)'", found[0])

    def test_a_long_source_line_of_numbers_takes_linear_time(self):
        """#915: whether each number is shared was read over the whole line again."""
        for piece in ("11 rigs, ", "11 ", "cut 11 rigs by 12%, ", "Led 11 rigs, ", "11 rigs; ", "11 rigs in 42 ms, "):
            with self.subTest(piece):
                assert_linear(self, lambda size, piece=piece: checks.count_warnings(
                    "- Built 11 rigs, 12% in 42 seconds.", "- " + piece * (size // len(piece)), "Resume"), 4_000)

    def test_a_long_line_of_dates_takes_linear_time(self):
        for piece in ("2026-11-06 ", "Nov 6 ", "May ", "6 of ", "Nov 6 a", "2017 – ", "Mar 2017 – ", "11 rigs, ", "twenty "):
            def read(size, piece=piece):
                text = piece * (size // len(piece))
                checks.count_warnings("- Built 11 rigs. " + text, "- Built rigs (asked 2026-11-06)", "Resume")
                if piece in ("2026-11-06 ", "Nov 6 ", "May ", "twenty "):
                    checks.count_warnings("- Built 11 rigs.", text + " 2026-11-06", "Resume")
            with self.subTest(piece):
                assert_linear(self, read, 20_000)


class WinsOverALesserHonour(unittest.TestCase):
    """#603: a line that names an honour the sources call a finalist, nominee, shortlisting or runner-up claims it won,
    whatever the verb, unless the line says otherwise."""

    RECORD = """- Best Paper finalist, ICRA 2024, for work on visual-inertial odometry
- Nominated for the Lakeshore Engineering Excellence Award, 2021
- Shortlisted for Engineer of the Year, Kestrel Institute, 2023
- Runner-up, 2022 Madison robotics hackathon
- Finalist for the Osprey Fellowship, 2019
- Received Best Poster at IROS 2022
- Wrote the odometry paper presented at ICRA 2024
"""
    # (the line, what the sources call it)
    CLAIMED = (
        *((f"- {verb} Best Paper at ICRA 2024.", "finalist") for verb in (
            "Took", "Received", "Earned", "Was awarded", "Awarded", "Recipient of", "Won", "Got", "Secured", "Claimed", "Landed",
            "Took home", "Honored with", "Named", "Picked up", "Given", "Recognized with", "Presented with")),
        ("- Best Paper, ICRA 2024.", "finalist"),
        ("- ICRA 2024 Best Paper for work on visual-inertial odometry.", "finalist"),
        ("- Wrote the visual-inertial odometry paper that took best paper at ICRA.", "finalist"),
        ("- My odometry work received Best-Paper honors at ICRA 2024.", "finalist"),
        ("- Earned the 2021 Lakeshore Engineering Excellence honor.", "nominated"),
        ("- Named Engineer of the Year by the Kestrel Institute in 2023.", "shortlisted"),
        ("- Engineer of the Year, Kestrel Institute, 2023.", "shortlisted"),
        ("- Took the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Placed first at the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Champion, 2022 Madison robotics hackathon.", "runner-up"),
        ("- Came first in the Madison robotics hackathon.", "runner-up"),
        ("- Took top honors at the 2022 Madison robotics hackathon.", "runner-up"),
        ("The ICRA 2024 committee gave my odometry work Best Paper.", "finalist"),
        ("- Held an Osprey Fellowship.", "finalist"),
        # How many were beaten, or that it was sought first, doesn't say it was missed (#619).
        ("- Among 400 submissions, took Best Paper at ICRA 2024.", "finalist"),
        ("- Selected from among 400 papers for Best Paper at ICRA 2024.", "finalist"),
        ("- Competed for and took Best Paper at ICRA 2024.", "finalist"),
        ("- Among hundreds of papers, mine was named Best Paper at ICRA 2024.", "finalist"),
        ("- One of 400 submissions, my paper took Best Paper at ICRA 2024.", "finalist"),
        ("- One of 3 papers awarded Best Paper at ICRA 2024.", "finalist"),
        ("- Ran for 3 rounds against 40 teams, taking Best Paper at ICRA 2024.", "finalist"),
        ("- Almost missed the deadline but received Best Paper at ICRA 2024.", "finalist"),
        ("- Judged the 2023 demos, and was given Best Paper at ICRA 2024.", "finalist"),
        ("- Applied for and received the Osprey Fellowship.", "finalist"),
        ("- Entered twice for Engineer of the Year, Kestrel Institute, then earned Engineer of the Year in 2023.", "shortlisted"),
        # A lower placing said beside a win takes nothing from it (#719).
        ("- Won the ICRA 2024 Best Paper Award and a bronze medal at the 2023 fair.", "finalist"),
        ("- Won a bronze medal at the 2023 fair and the ICRA 2024 Best Paper Award.", "finalist"),
        ("- Won a bronze medal and Best Paper at ICRA 2024.", "finalist"),
        ("- Won Best Paper at ICRA 2024; ranked third in my graduating class.", "finalist"),
        ("- Took second place in 2021 and won the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won the 2022 Madison robotics hackathon, after we came third in 2021.", "runner-up"),
        ("- Won first place in the 2022 Madison robotics hackathon and 3rd place in 2023.", "runner-up"),
        ("- Won the 2022 Madison robotics hackathon, ahead of the second-place team by 40 points.", "runner-up"),
        ("- Won the 2022 Madison robotics hackathon over the second place team.", "runner-up"),
        ("- Won second place in 2021 and the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won second place, third place and the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won second place in 2021 and first at the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won second place in 2021 and top honors at the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won a silver medal in 2021 as well as the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Won silver medals in 2020 and the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Placed second in 2021 and first place in the 2022 Madison robotics hackathon.", "runner-up"),
        ("- Third place in 2021, champion of the 2022 Madison robotics hackathon.", "runner-up"),
        # "Among" those who didn't is still a win when it's what you were given.
        ("- Recognised among peers with the Lakeshore Engineering Excellence Award.", "nominated"),
        ("- Recognized among peers with the ICRA 2024 Best Paper Award.", "finalist"),
        ("- Among my awards: the ICRA 2024 Best Paper Award.", "finalist"),
        ("- Organized the team behind the ICRA 2024 Best Paper Award.", "finalist"),
        ("- Cited in the press for the ICRA 2024 Best Paper Award.", "finalist"),
        ("- Honored among 40 engineers with the Lakeshore Engineering Excellence Award.", "nominated"),
    )
    TRUE = (
        "- Best Paper finalist, ICRA 2024.",
        "- Finalist for Best Paper at ICRA 2024.",
        "- Named a Best Paper finalist at ICRA 2024.",
        "- Took a Best Paper nomination at ICRA 2024.",
        "- Received a nomination for the Lakeshore Engineering Excellence Award.",
        "- Earned a place on the Best Paper shortlist at ICRA 2024.",
        "- Up for Best Paper at ICRA 2024.",
        "- Considered for Best Paper at ICRA 2024.",
        "- One of 4 Best Paper candidates at ICRA 2024.",
        "- In the running for Engineer of the Year, 2023.",
        "- Didn't take Best Paper at ICRA 2024.",
        "- Narrowly missed Best Paper at ICRA 2024.",
        "- Presented the odometry paper at ICRA 2024.",
        "- Had a paper on visual-inertial odometry accepted at ICRA 2024.",
        "- Published at ICRA 2024 on visual-inertial odometry.",
        "- Took part in the 2022 Madison robotics hackathon.",
        "- Took a team to the 2022 Madison robotics hackathon.",
        "- Took second place at the 2022 Madison robotics hackathon.",
        "- Won second place at the 2022 Madison robotics hackathon.",
        "- Second place, 2022 Madison robotics hackathon.",
        "- Second-place winner, 2022 Madison robotics hackathon.",
        "- Won the second-place award at the 2022 Madison robotics hackathon.",
        "- Won the 2022 Madison robotics hackathon's second prize.",
        "- Won a silver medal at the 2022 Madison robotics hackathon.",
        "- Won second prize and a travel grant at the 2022 Madison robotics hackathon.",
        "- Took home 2nd place in the 2022 Madison robotics hackathon with a 3-person team.",
        "- Our team was awarded second place at the 2022 Madison robotics hackathon.",
        "- Cited the ICRA 2024 Best Paper Award paper in my thesis.",
        "- Organized the ICRA 2024 Best Paper Award ceremony.",
        "- Among peers with a paper up for Best Paper at ICRA 2024.",
        "- Built a line-following robot at the 2022 Madison robotics hackathon.",
        "- Judged Best Paper at ICRA 2024.",
        "- Served on the ICRA Best Paper committee.",
        "- Reviewed papers for the Best Paper session at ICRA 2024.",
        "- Received Best Poster at IROS 2022.",
        "- Won Best Poster at IROS 2022.",
        "- Received the travel grant for ICRA 2024.",
        "- Lakeshore engineering lead for 3 years.",
        "- Applied for the Osprey Fellowship.",
        "- Judged entries for the Lakeshore Engineering Excellence Award.",
        "- Served on the Lakeshore Engineering Excellence Award committee.",
        "- Mentored the engineer who runs the Kestrel Institute's year two course.",
        "- Got the best paper towels for the lab.",
        "My best paper on visual-inertial odometry was presented at ICRA 2024.",
        "- Came close to Best Paper at ICRA 2024.",
        "- Was among the finalists for Best Paper at ICRA 2024.",
        "- Among the 4 papers considered for Best Paper at ICRA 2024.",
        "- Among 4 candidates for Best Paper at ICRA 2024.",
        "- One of 4 papers in contention for Best Paper at ICRA 2024.",
        "- Competed for Best Paper at ICRA 2024 against 400 submissions.",
        "- Among 400 submissions, came close to Best Paper at ICRA 2024.",
        "- Competed for and nearly took Best Paper at ICRA 2024.",
        "- Applied for but did not receive the Osprey Fellowship.",
        "- Reproduced the odometry paper that took Best Paper at ICRA 2024.",
        "- Judged the papers and picked Best Paper at ICRA 2024.",
    )

    def found(self, line, sources=None):
        return checks.award_errors(line, self.RECORD if sources is None else sources, "Resume")

    def test_a_win_claimed_with_any_verb_is_found_and_quotes_the_finalist_line(self):
        for line, called in self.CLAIMED:
            with self.subTest(line):
                warnings = self.found(line)
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("claims a win in", warnings[0])
                self.assertIn(f"your sources say {called}: ", warnings[0])

    def test_it_quotes_the_whole_line_with_the_placing_in_it(self):
        line = "Took second place in 2021 and won the 2022 Madison robotics hackathon."
        self.assertIn(repr(line), self.found(f"- {line}")[0])

    def test_a_line_that_says_what_the_record_does_has_no_warning(self):
        for line in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.found(line), [])

    def test_every_source_line_said_again_has_no_warning(self):
        for row in self.RECORD.splitlines():
            with self.subTest(row):
                self.assertEqual(self.found(row), [])

    def test_an_approved_term_is_no_record_of_a_win(self):
        # #626: approving "Best Paper Award" says the words may be used, and the finalist warning went with it.
        fact = "- Best Paper finalist, ICRA 2024"
        read = checks._source_text
        for term in ("Best Paper Award", "Best Paper", "Award", "ICRA 2024 Best Paper Award", "- Best Paper Award, ICRA 2024"):
            def approved(rel, term=term):
                return read(rel) + (f"\nAward\n{term}\n" if rel == "profile/approved-terms.txt" else "")

            for line in ("- Won the Best Paper Award.", "- Took Best Paper.", "- Won the Best Paper Award at ICRA 2024."):
                with self.subTest(term=term, line=line), mock.patch.object(checks, "_source_text", approved):
                    errors, warnings = corpus.draft_result("resume", line, (fact, "Award", term))
                    self.assertEqual(len([error for error in errors if "claims a win" in error]), 1, errors)
                    self.assertFalse([error for error in errors if "Award" in error and "claims a win" not in error], errors)
        # The same words in the fact bank are a record of it.
        errors, warnings = corpus.draft_result("resume", "- Won the Best Paper Award at ICRA 2024.",
                                               (fact, "- Best Paper Award at ICRA 2024, for the second paper"))
        self.assertFalse([found for found in errors + warnings if "claims a win" in found], errors + warnings)

    def test_a_win_the_sources_hold_in_any_words_is_left_alone(self):
        for won in ("- Took Best Paper at IROS 2022", "- Best Paper, IROS 2022", "- Received Best Paper at IROS"):
            with self.subTest(won):
                self.assertEqual(self.found("- Received Best Paper at IROS.", self.RECORD + won + "\n"), [])

    BOTH = "- Won Best Paper at IROS 2022\n- Runner-up in the 2022 Robotics Hackathon\n"

    def test_a_true_win_hides_no_false_one_in_the_same_sentence(self):
        """#840: each thing a sentence says was won is judged, not the sentence once."""
        for line in ("Won the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon.",
                     "Won the 2022 Robotics Hackathon and Best Paper at IROS 2022.",
                     "Won Best Paper at IROS 2022, and won the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 as well as the Robotics Hackathon.",
                     "Winner of Best Paper at IROS 2022 and of the 2022 Robotics Hackathon.",
                     "I won Best Paper at IROS 2022 and I also won the Robotics Hackathon.",
                     "Won Best Paper at IROS 2022, first place at the 2022 Robotics Hackathon and a travel grant.",
                     "Never won a grant but won Best Paper at IROS 2022 and the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 for a slip model and the 2022 Robotics Hackathon.",
                     "Came second in 2021 at the Madison Open; won Best Paper at IROS 2022 and the 2022 Robotics Hackathon."):
            with self.subTest(line):
                found = self.found(f"- {line}", self.BOTH)
                self.assertEqual(len(found), 1, found)
                self.assertIn("your sources say runner-up: 'Runner-up in the 2022 Robotics Hackathon'", found[0])

    def test_a_first_after_a_lower_placing_is_a_win(self):
        """#734: "first at" with no verb of its own is a win where a placing stands before it."""
        for line in ("Won a silver medal in 2021, first at the 2022 Robotics Hackathon.",
                     "Took silver in 2021, first in the 2022 Robotics Hackathon.",
                     "Placed second in 2021; first at the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022, first at the 2022 Robotics Hackathon."):
            with self.subTest(line):
                found = self.found(f"- {line}", self.BOTH)
                self.assertEqual(len(found), 1, found)
                self.assertIn("your sources say runner-up: 'Runner-up in the 2022 Robotics Hackathon'", found[0])
        for line in ("Won a silver medal in 2021, second at the 2022 Robotics Hackathon.",
                     "Won a silver medal in 2021, first attended the 2022 Robotics Hackathon.",
                     "Won a silver medal for a robot shown twice, first at the 2022 Robotics Hackathon and then at Automate.",
                     "Showed the robot in 2 cities, first at the 2022 Robotics Hackathon."):
            with self.subTest(line):
                self.assertEqual(self.found(f"- {line}", self.BOTH), [])

    def test_a_win_that_isnt_said_to_be_yours_is_left_alone(self):
        """#734: the people you taught won it, or you ran its awards."""
        for line in ("Mentored the team that won the 2022 Robotics Hackathon.",
                     "Coached a student team which won the 2022 Robotics Hackathon.",
                     "Mentored two students who later won the 2022 Robotics Hackathon.",
                     "Mentoring the team that took the 2022 Robotics Hackathon was a joy.",
                     "Advised a group of students who went on to win the 2022 Robotics Hackathon.",
                     "I also taught the interns who won the 2022 Robotics Hackathon.",
                     "I've coached the robotics group that won the 2022 Robotics Hackathon in Madison.",
                     "Coached the team that won the 2022 Robotics Hackathon in Madison, WI, 2022.",
                     "Hosted the 2022 Robotics Hackathon awards.",
                     "I hosted the 2022 Robotics Hackathon awards for 200 guests.",
                     "Hosting the 2022 Robotics Hackathon awards was a joy."):
            with self.subTest(line):
                self.assertEqual(self.found(f"- {line}", self.BOTH), [])
        for line in ("Led the team that won the 2022 Robotics Hackathon.",
                     "Mentored and led the team that won the 2022 Robotics Hackathon.",
                     "Mentored my team that won the 2022 Robotics Hackathon.",
                     "Mentored juniors and won the 2022 Robotics Hackathon.",
                     "Mentored the team that won the 2022 Robotics Hackathon, and won the 2022 Robotics Hackathon myself.",
                     "Was mentored on the team that won the 2022 Robotics Hackathon.",
                     "Hosted the team that won the 2022 Robotics Hackathon awards.",
                     "Hosted and won the 2022 Robotics Hackathon awards.",
                     # What goes on after the event may be yours.
                     "Coached the team that won the 2022 Robotics Hackathon, and first at the 2022 Robotics Hackathon.",
                     "Coached the team that won the 2022 Robotics Hackathon, First at the 2022 Robotics Hackathon.",
                     "Coached the team that won the 2022 Robotics Hackathon, writing its firmware.",
                     "Coached the team that won the 2022 Robotics Hackathon while competing on it.",
                     "Coached the team that won the 2022 Robotics Hackathon in Madison, writing its firmware.",
                     "Hosted the 2022 Robotics Hackathon awards, first at the 2022 Robotics Hackathon.",
                     "Trained a multi-agent team that won the 2022 Robotics Hackathon.",
                     # A thing you made won it, or people you were one of. In doubt, it blocks.
                     "Supervised the project that won the 2022 Robotics Hackathon.",
                     "Supervised the team that won the 2022 Robotics Hackathon.",
                     "Trained the robot that won the 2022 Robotics Hackathon.",
                     "Trained the network which took the 2022 Robotics Hackathon.",
                     "Mentored a startup that won the 2022 Robotics Hackathon.",
                     "Led and mentored the team that won the 2022 Robotics Hackathon.",
                     "Built and coached the team that won the 2022 Robotics Hackathon.",
                     "Led, then mentored, then coached the team that won the 2022 Robotics Hackathon.",
                     "Captained/mentored the team that won the 2022 Robotics Hackathon.",
                     "As captain, I mentored the team that won the 2022 Robotics Hackathon.",
                     "I led the build and I mentored the team that won the 2022 Robotics Hackathon.",
                     "Mentored the team that won the 2022 Robotics Hackathon with me.",
                     "Mentored the team that won the 2022 Robotics Hackathon as its driver.",
                     "Coached the team that won the 2022 Robotics Hackathon, and flew its robot.",
                     "Coached the team that won the 2022 Robotics Hackathon and tuned its controller.",
                     "Coached the group that won the 2022 Robotics Hackathon for us.",
                     "Mentored students on the team that won the 2022 Robotics Hackathon.",
                     "Trained alongside the team that won the 2022 Robotics Hackathon.",
                     "Hosted a demo earning 2022 Robotics Hackathon awards.",
                     "Hosted a booth winning 2022 Robotics Hackathon awards.",
                     "Hosted the demo to take the 2022 Robotics Hackathon awards.",
                     "Hosted the site behind the 2022 Robotics Hackathon awards.",
                     "Hosted the 2022 Robotics Hackathon awards we earned.",
                     "Earned and hosted the 2022 Robotics Hackathon awards.",
                     "Hosted the 2022 Robotics Hackathon awards and took first place."):
            with self.subTest(line):
                self.assertEqual(len(self.found(f"- {line}", self.BOTH)), 1)

    def test_those_readings_take_linear_time(self):
        for piece in ("Mentored the team that won the 2022 Robotics Hackathon, ", "Won silver, first at the 2022 Robotics Hackathon, ",
                      "mentored the team the team ", "I mentored the team that won; ", "hosted the 2022 Robotics "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: self.found("- " + piece * n, self.BOTH), 200)

    def test_a_long_list_of_wins_is_read_once_over(self):
        read = []
        words = checks._event_words
        with mock.patch.object(checks, "_event_words", side_effect=lambda text: read.append(len(text)) or words(text)):
            self.found("- " + "Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon, " * 500, self.BOTH + "- Won the Osprey Cup\n")
        self.assertLess(sum(read), 3 * 500 * 62)

    def test_a_win_beside_something_not_won_is_left_alone(self):
        for line in ("Won Best Paper at IROS 2022.",
                     "Won Best Paper at IROS 2022 and was runner-up in the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 and second place at the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 and coached students for the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022, then organized the Madison Open and the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 for work shown at Automate and the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022 but never won the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022, not the 2022 Robotics Hackathon.",
                     "After the 2022 Robotics Hackathon, won Best Paper at IROS 2022.",
                     "Won Best Paper at IROS 2022, ahead of the 2022 Robotics Hackathon winners.",
                     "Won Best Paper at IROS 2022 and entered the 2022 Robotics Hackathon.",
                     "Won Best Paper at IROS 2022; the 2022 Robotics Hackathon came second.",
                     "Won Best Paper at IROS 2022, and the 2022 Robotics Hackathon finished third."):
            with self.subTest(line):
                self.assertEqual(self.found(f"- {line}", self.BOTH), [])
        won = self.BOTH + "- Won the 2023 Robotics Hackathon\n"
        for line, count in (("Won Best Paper at IROS 2022 and the 2023 Robotics Hackathon.", 0),
                            ("Won Best Paper at IROS and the Robotics Hackathon in 2023.", 0),
                            ("Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon.", 1)):
            with self.subTest(line):
                self.assertEqual(len(self.found(f"- {line}", won)), count)
        same = "- Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon\n- Runner-up in the 2021 Robotics Hackathon\n"
        self.assertEqual(self.found("- Won Best Paper at IROS 2022 and the 2022 Robotics Hackathon.", same), [])
        joined = "- Won the 2022 Robotics and Automation Challenge\n- Finalist, 2021 Automation Challenge\n"
        self.assertEqual(self.found("- Won the 2022 Robotics and Automation Challenge.", joined), [])

    def test_it_blocks_a_draft_and_only_warns_on_an_answer(self):
        # #736: deliberate. An answer has no line to confirm, so it would have no way past.
        facts = ("- Best Paper finalist, ICRA 2024",)
        for kind, blocks in (("resume", 1), ("letter", 1), ("answer", 0)):
            with self.subTest(kind=kind):
                found = [len([said for said in part if "claims a win" in said])
                         for part in corpus.draft_result(kind, "- Took Best Paper at ICRA 2024.", facts)]
                self.assertEqual(found, [blocks, 1 - blocks])

    def test_a_long_line_takes_linear_time(self):
        for piece in ("Took Best Paper at ICRA 2024, ", "best ", "Best Paper ", "took the ", "Engineer of the ", "first Lakeshore ",
                      "won second place in ", "won a silver medal and ", "won the second "):
            def read(size, piece=piece):
                self.found(piece * (size // len(piece)))
            with self.subTest(piece):
                assert_linear(self, read, 30_000)


class GapsOnAResume(unittest.TestCase):
    """#927: a resume line that says you haven't done something under "Unsupported" is worth taking out."""

    GAPS = ("I have not worked under ISO 26262.", "Have not worked under ISO 26262.", "Not certified to ISO 26262.", "No ISO 26262 experience.",
            "**No ISO 26262 certification yet.**", "I haven’t led safety certification.", "Never led safety certification.",
            "Wrote motor-control firmware, though I have never worked under ISO 26262.", "ISO 26262 was a plus, and I have not done it.",
            "I have never reproduced field failures in simulation.", "I have not claimed any field failures reproduced in simulation.")
    OTHERS = ("Supported a team whose products were not certified to ISO 26262.", "Wrote test plans for a customer with no ISO 26262 process.",
              "Kept the bench running for the ISO 26262 team, not the drives team.", "Not only wrote firmware, but tested it.",
              "I have not missed a release.", "Never missed a date the ISO 26262 team set.", "I have not used an outside lab.", "No ISO 26262 work was needed on the drives.", "Never shipped a drive that failed its bench test.",
              # A denial that says it was held to.
              "Did not let ISO 26262 slip.", "Never let ISO 26262 lapse on the drives.", "Have not missed an ISO 26262 date.", "Never once compromised on ISO 26262.",
              "Cannot be faulted on ISO 26262.", "Not new to ISO 26262.")
    CLAIMS = ("Worked under ISO 26262.", "Led safety certification to ISO 26262.")

    def found(self, line, kind="resume"):
        errors, warnings = checks.check_text(f"- {line}", kind, CFG, SOURCES)
        return ([error for error in errors if "unsupported claim" in error], [warning for warning in warnings if "what you haven't done" in warning])

    def test_a_gap_is_warned_about_and_only_on_a_resume(self):
        for line in self.GAPS:
            with self.subTest(line):
                errors, warnings = self.found(line)
                self.assertEqual((errors, len(warnings)), ([], 1))
                self.assertEqual(checks.polish_requests({"warnings": warnings}), [])
                for kind in ("letter", "answer"):
                    self.assertEqual(self.found(line, kind)[1], [])

    def test_a_line_that_names_it_for_another_reason_isnt(self):
        for line in self.OTHERS:
            with self.subTest(line):
                self.assertEqual(self.found(line)[1], [])

    def test_a_claim_still_blocks(self):
        for line in self.CLAIMS:
            with self.subTest(line):
                errors, warnings = self.found(line)
                self.assertEqual((len(errors), warnings), (1, []))

    def test_a_long_line_takes_linear_time(self):
        patterns = CFG["guard"]["unsupported"]
        for piece in ("I have not worked under ISO 26262, ", "I have not worked, and ", "ISO 26262 "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.gap_warnings([piece * n], patterns, "", "Resume", []), 400)


class Overdue(unittest.TestCase):
    """#880: what's still "expected" by a month that has passed."""

    TODAY = datetime.date(2026, 7, 1)
    PASSED = ("M.S., Iowa State University, expected June 2026", "M.S., Iowa State University (expected Jun 2026)", "M.S., expected graduation: May 2026",
              "M.S., anticipated 06/2026", "M.S., June 2026 (expected)", "M.S. in progress, June 2026", "M.S., expected 2025", "**M.S.** | Expected in June 2026",
              "M.S., expected to finish in June 2026.", "M.S., completion expected June 2026", "Course in motor control, expected June 2026",
              "Expected graduation: May 2026", "I will finish my master's degree, expected June 2026.", "Certified ScrumMaster (expected Jan 2023)")
    LEFT = ("M.S., Iowa State University, expected July 2026", "M.S., expected August 2026", "M.S., expected 2026", "M.S., completed June 2026",
            "M.S. in progress since June 2025", "M.S. in progress, June 2025 – present", "M.S., Jun 2025 – Jun 2026 (expected)", "Shipped a month before the expected June 2026 date",
            "Beat the 9 s expected of the 2025 controller", "Anticipated June 2026 demand and staffed for it", "M.S., June 2026",
            # Work, not a degree or a course.
            "Finished the launch anticipated by Mar 2020.", "Shipped 3 robot launches, first expected 2020.", "Drive firmware (in progress, Jan 2023)",
            "Principal Firmware Engineer, promotion expected Jan 2023, granted early.", "Of course it shipped, expected Mar 2020.")

    def found(self, line, kind="resume", today=TODAY):
        return [warning for warning in checks.check_text(f"- {line}", kind, CFG, SOURCES, today=today)[1] if "which has passed" in warning]

    def test_each_gets_one_line_that_quotes_it_and_starts_no_call(self):
        for line in self.PASSED:
            with self.subTest(line):
                found = self.found(line)
                self.assertEqual(len(found), 1, found)
                self.assertIn(repr(line.replace("**", "")), found[0])
                self.assertEqual(checks.polish_requests({"warnings": found}), [])

    def test_a_month_to_come_or_a_start_gets_nothing(self):
        for line in self.LEFT:
            with self.subTest(line):
                self.assertEqual(self.found(line), [])

    def test_a_line_with_only_the_month_is_read_under_its_heading(self):
        month = "- Expected June 2026"
        for above, count in (("## Education\n- M.S., Iowa State University", 1), ("## Education\n\n### Iowa State\n#### Robotics", 1),
                             ("## Education\n- M.S., Iowa State University\n\n## Experience\n### Quillmesh", 0), ("### Quillmesh", 0),
                             ("# Alex Rivera, M.S.\n\n## Experience", 0)):
            with self.subTest(above):
                self.assertEqual(len(checks.overdue_warnings(f"{above}\n{month}", "Resume", self.TODAY)), count)

    def test_the_day_is_the_callers(self):
        self.assertEqual(self.found(self.PASSED[0], today=datetime.date(2026, 6, 30)), [])
        self.assertEqual(self.found(self.PASSED[0], today=None), [])
        drafts = {"resume.md": self.PASSED[0], "cover-letter.md": "I expect no more: M.S., expected June 2026."}
        for today, count in ((datetime.date(2026, 6, 30), 0), (self.TODAY, 1)):
            found = checks.check_drafts(drafts, CFG, SOURCES, None, "", "", today=today)
            for name, (errors, warnings) in found.items():
                with self.subTest(name, today=today):
                    self.assertEqual(sum("which has passed" in warning for warning in warnings), count)
                    self.assertFalse([error for error in errors if "which has passed" in error])

    def test_a_long_line_takes_linear_time(self):
        for piece in ("expected ", "June 2026 ", "expected June 2026 and ", "in progress in "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.overdue_warnings(piece * n, "Resume", self.TODAY), 2000)


class NotOnRecord(unittest.TestCase):
    """A letter's or an answer's sentence saying you did work with something out in the world that your record never names: a paper, an award, an
    app, a client. A letter also tells much that's true and on no record, so all else is left alone, and it only ever warns."""

    MADE_UP = (("I negotiated supplier contracts that saved two plants from closing.", ("plants",)), ("I rewrote the payroll system for a hospital group.", ("hospital",)),
               ("I gave keynote talks at three robotics conferences.", ("keynote", "conferences")), ("I published a paper on battery chemistry.", ("paper",)),
               ("We won the national design award twice.", ("award",)), ("I've audited pharmacies and written up what they stored wrongly.", ("pharmacies",)),
               ("I shipped firmware for infusion pumps used in hospitals.", ("hospitals",)), ("I designed the mobile app for an airline.", ("airline",)),
               ("I hold a patent on gear teeth.", ("patent",)), ("I consulted for law firms on storage.", ("firms",)), ("I wrote a book on lean warehousing.", ("book",)),
               ("I founded a startup that sold to a larger company.", ("startup", "company")), ("We launched a skincare line sold in pharmacies.", ("pharmacies",)))
    # True of somebody with the record they're beside, though it says none of them.
    NURSE = ("- Ran the unit's flu clinic", "- Trained 6 new nurses", "- Cared for 5 patients a shift", "- Charted vitals", "- Bathed and fed residents", "- Ran a register",
             "- B.S. in Nursing, State University, 2014")
    CREW = ("- Led a crew of 9 on second shift", "- Routed 14 trucks a day", "- Rewrote the pick list so orders ship the same day", "- Picked 120 lines an hour",
            "- Counted stock each month", "- High school diploma, 2013")
    TRUE = ((NURSE, ("I took over the flu clinic when nobody else wanted it.", "I taught new nurses to look at the person before the monitor.",
                     "I started as an aide, and I earned my nursing degree at night.", "I moved from a register to a hospital floor in two years.",
                     "I sat with families on the hardest days and explained what came next.", "I caught a medication error before it reached a patient.",
                     "I volunteered at a food pantry during the pandemic.", "I decided to become a nurse after my grandmother's stroke.",
                     "I gave a short talk to the new hires on hand washing.", "I trained the whole unit on the new software.", "I trained at a hospital across town.",
                     "I opened the clinic doors at six so shift workers could come.", "I handled angry visitors without calling security.")),
            (CREW, ("I built a shelf for the scanners so nobody lost one again.", "I designed a simple board that showed which trucks were waiting.",
                    "I wrote the closing checklist that is still taped to the door.", "I saved the company a trailer rental by moving two racks.",
                    "I drove a forklift in the rain more nights than I can count.", "I built my first website for my uncle's restaurant.", "I ran a book club at lunch.",
                    "I managed three people twice my age and learned from all of them.", "I negotiated with drivers who wanted to jump the line.")),
            (tuple(SOURCES.splitlines()), (
                "I managed a team of 7 firmware and test engineers.", "I built the hardware-in-the-loop bench that now runs 212 tests on every merge.",
                "We ran those tests on each merge, which kept bad builds off the robots.", "Before that I spent five years at Lakeshore Instruments writing embedded software.",
                "I sketched the first version on a whiteboard with two mechanics.", "I wrote the document new hires still read in their first week.",
                "I presented our results to the board twice.", "I turned down a promotion to stay close to the code.", "I rebuilt an old motorcycle, wiring harness and all.",
                "I wrote firmware for the small motors in the wheels.", "I presented the failure to our customers in person.", "I handled press interviews after the recall.")))
    NO_SUCH_CLAIM = ("I heard about the role from a former colleague.", "I read your posting twice, and the bench work caught my eye.", "I have never worked for a hospital, but I learn fast.",
                     "I met two of your engineers at a conference in May.", "I launched an app like yours once.", "Patients trust a pharmacy that explains its paperwork.",
                     "I would like to publish a paper on battery chemistry one day.", "I read a book on gears.")

    def said(self, line, kind, sources=SOURCES):
        errors, warnings = checks.check_text(line, kind, CFG, sources, "Acme", "Staff Engineer", record=SOURCES)
        self.assertFalse([one for one in warnings if "anything like it" in one])
        return [one for one in warnings if "Pyrite can't find" in one], errors

    def test_what_the_record_never_names_warns_by_its_name_and_blocks_nothing(self):
        for line, names in self.MADE_UP:
            for kind in ("letter", "answer"):
                with self.subTest(line, kind=kind):
                    found, errors = self.said(line, kind)
                    self.assertEqual([re.findall(r'"([^"]+)"', one.partition("Pyrite can't find")[2]) for one in found], [list(names)])
                    self.assertFalse([error for error in errors if "can't find" in error])
        self.assertEqual(self.said("I published a paper on battery chemistry.", "letter")[0], [
            "Cover letter says 'I published a paper on battery chemistry.', and Pyrite can't find \"paper\" on your record. If the line is true, add it to your "
            "fact bank; if not, take it out."])

    def test_a_true_line_and_one_that_claims_no_such_thing_are_quiet(self):
        for record, lines in (*self.TRUE, (tuple(SOURCES.splitlines()), self.NO_SUCH_CLAIM)):
            for line in lines:
                for kind in ("letter", "answer"):
                    with self.subTest(line, kind=kind):
                        self.assertEqual(self.said(line, kind, "\n".join(record))[0], [])

    def test_a_record_that_names_it_in_any_form_settles_it(self):
        for fact, line in (("Published 2 papers on gears", "I published a paper on battery chemistry."), ("Sold to 40 hospitals", "I sold pumps to a hospital."),
                           ("Ran campaigns for 3 agencies", "I launched a campaign for an agency.")):
            with self.subTest(line):
                self.assertEqual(self.said(line, "letter", f"{SOURCES}\n- {fact}")[0], [])

    def test_too_short_a_record_to_judge_by_says_nothing(self):
        self.assertEqual(self.said(self.MADE_UP[0][0], "letter", "- Wrote firmware in C\n")[0], [])

    def test_a_long_letter_takes_linear_time(self):
        for piece in ("I published a paper on battery chemistry. ", "I published papers ", "I have ", "I built two large new ", "I sold a "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.unfound_warnings([piece * n], SOURCES, "Cover letter", [], str), 40)


class StillThere(unittest.TestCase):
    """A sentence that says you work where your record has you leaving. The record is the example's: Northbridge Robotics to Oct 2026 and
    Lakeshore Instruments to Jun 2017."""

    TODAY = datetime.date(2026, 12, 1)
    SAYS = "says you still work at"
    THERE = (
        "I currently lead firmware at Northbridge Robotics.", "My current employer, Northbridge Robotics, runs 1,400 robots.",
        "I have been Principal Firmware Engineer at Northbridge Robotics since 2023.", "I have worked at Lakeshore Instruments since 2012.",
        "I am currently employed at Northbridge Robotics.", "I've been at Northbridge Robotics since June 2017.",
        "Since 2017, I have worked at Northbridge Robotics.", "I still work at Northbridge Robotics.", "I am still at Northbridge Robotics.",
        "I'm now the Principal Firmware Engineer at Northbridge Robotics.",
        "In my current role as Principal Firmware Engineer at Northbridge Robotics, I built a bench.",
        "In my current role at Northbridge Robotics I lead firmware.", "At Northbridge Robotics, I currently lead firmware.",
        "Northbridge Robotics, my current employer, runs 1,400 robots.", "I work at Northbridge Robotics.",
        "I work full time for Northbridge Robotics.", "I am a Principal Firmware Engineer at Northbridge Robotics.",
        "I am employed by Northbridge Robotics.", "I have led firmware at Northbridge since 2017.",
        "I currently lead firmware, hardware and test at Northbridge Robotics.", "My current job is at Northbridge Robotics.",
        "I am Head of Firmware at Northbridge Robotics.",
        # Any verb that isn't in the past, with "currently" or without.
        "As Principal Firmware Engineer at Northbridge Robotics, I currently lead firmware for 3 robots.",
        "Today I lead firmware at Northbridge Robotics.", "I lead a team of 7 at Northbridge Robotics.",
        "At Northbridge Robotics, I own the firmware roadmap.", "At Northbridge Robotics, where I lead firmware, we built a bench.",
        "I lead the Northbridge Robotics firmware team.", "I am leading firmware at Northbridge Robotics.",
        "I'm responsible for firmware at Northbridge Robotics.", "I mentor two engineers at Northbridge Robotics.",
        "I led firmware at Lakeshore Instruments and now lead controls at Northbridge Robotics.",
        # A summary, which has no "I".
        "Principal firmware engineer currently leading firmware at Northbridge Robotics.",
        "Currently Principal Firmware Engineer at Northbridge Robotics.",
        "Principal firmware engineer leading a team of 7 at Northbridge Robotics.")
    # In the past, of someone or something else, or only said beside the name.
    NOT_THERE = (
        "The bench I built at Northbridge Robotics is still in use.", "Northbridge currently runs 1,400 robots.",
        "I was Principal Firmware Engineer at Northbridge Robotics.", "I still use what I learned at Northbridge Robotics.",
        "I still keep in touch with colleagues at Northbridge Robotics.", "I no longer work at Northbridge Robotics.",
        "I am no longer at Northbridge Robotics.", "I am not currently employed at Northbridge Robotics.",
        "I am now looking for a new role after nine years at Northbridge Robotics.",
        "I am currently between jobs after leaving Northbridge Robotics.", "I am proud of the bench I built at Northbridge Robotics.",
        "I am the engineer who built the bench at Northbridge Robotics.", "I am a former Principal Firmware Engineer at Northbridge Robotics.",
        "I have used Python at Northbridge Robotics since 2019.",
        "I have written C++ since 2012, first at Lakeshore Instruments and then at Northbridge Robotics.",
        "I have worked at Lakeshore Instruments and Northbridge Robotics since 2012.",
        "I have worked in firmware since 2012, most recently at Northbridge Robotics.",
        "I worked at Lakeshore Instruments, and I now want to lead a team.", "My present work as a volunteer grew out of Northbridge Robotics.",
        "My current search follows nine years at Northbridge Robotics.",
        "I now see how much I learned at Northbridge Robotics.", "At Northbridge Robotics I led firmware, and I still write it.",
        "When I still worked at Northbridge Robotics, I led firmware.", "The team I led at Northbridge Robotics still uses it.",
        "I work best with teams like the one at Northbridge Robotics.", "I have built benches at Northbridge Robotics and Lakeshore Instruments.",
        "My current portfolio includes the bench at Northbridge Robotics.",
        "I have been writing C++ at Northbridge Robotics and elsewhere since 2012.",
        "Currently I am free to start, having left Northbridge Robotics in October.",
        "I now live in Madison, near my old team at Northbridge Robotics.", "I am a firmware engineer with 9 years at Northbridge Robotics.",
        "I am a principal firmware engineer, most recently at Northbridge Robotics.", "I still maintain the tool built at Northbridge Robotics.",
        "I now bring nine years at Northbridge Robotics.", "I had been at Northbridge Robotics since 2017.",
        "I had worked at Northbridge Robotics since 2017 when it closed.",
        "I have been at Northbridge Robotics since 2017 and left in October 2026.",
        "I was leading firmware at Northbridge Robotics when it grew.", "I write firmware, and at Northbridge Robotics I built the bench for it.",
        "I bring experience leading firmware at Northbridge Robotics.", "I want to do for you what I did at Northbridge Robotics.",
        "I design controllers, most recently at Northbridge Robotics.", "I would bring my Northbridge Robotics experience to your team.",
        "I am eager to bring my work at Northbridge Robotics to your team.",
        "I am confident the bench work at Northbridge Robotics fits this role.", "I use the test methods we set up at Northbridge Robotics.",
        "I write motor-control firmware, and I make the team around it faster. At Northbridge Robotics I wrote firmware.",
        "As Principal Firmware Engineer at Northbridge Robotics, I built a bench I still think about.",
        "As a manager at Northbridge Robotics, I hired 4 engineers.",
        "Principal firmware engineer with nine years leading firmware at Northbridge Robotics.",
        "Wrote the scheduler now running at Northbridge Robotics.",
        "Principal firmware engineer, most recently leading firmware at Northbridge Robotics.",
        "Engineer experienced in leading teams at Northbridge Robotics.",
        "I care about tests that run on every merge, which is why I built the bench at Northbridge Robotics.",
        "What drew me here is the work: I built the same thing at Northbridge Robotics.",
        "Your bench reminds me of the one at Northbridge Robotics.",
        "I see the same problem here that my team solved at Northbridge Robotics.",
        "My last role, at Northbridge Robotics, ended in October, and I am looking for the next.")
    NO_NAME = (
        "In my current role as Principal Firmware Engineer, I build test rigs.", "In my current role I lead a team of 7.",
        "My current employer runs 1,400 robots.", "I currently lead a team of 7.", "I lead a team of 7.", "Currently managing two offices.",
        "Operations manager currently managing two offices.", "I am currently managing two offices.", "I'm managing a crew of 9 today.", "I lead the firmware team.", "I now run the test lab.",
        "I manage 12 people and two shifts.", "Firmware manager who leads a team of 7.", "My team ships firmware every two weeks.",
        "My team of 7 currently runs the bench.", "Today I supervise six technicians.", "I run three stores.", "I am now the operations manager.",
        "I work full time as a manager.", "I am currently responsible for two sites.", "In the lab I currently own the release process.",
        "I write firmware and currently lead a team of 7.", "Practice manager, now overseeing 3 clinics.", "I supervise a crew of 14.",
        "I currently write motor-control firmware for robots.")
    # Out of work, and saying what you do for a living, what you want, or what you do besides.
    NOT_AT_WORK = (
        "I write motor-control firmware, and I make the team around it faster.", "I build test benches.", "I am a firmware engineer.", "I am currently looking for a new role.",
        "I am now ready for a larger team.", "I currently live in Madison.", "I now want to lead a team of my own.", "I led a team of 7.", "I have led teams of 7.",
        "I am writing about the firmware role.", "I am applying for the manager job.", "I am available now.", "I currently hold a Certified ScrumMaster certificate.",
        "I would lead your team of 7 the same way.", "I like a small team.", "I know what a team of 7 needs.", "I am good at leading a team.", "I bring a team together.",
        "My team shipped firmware every two weeks.", "My team was 7 people.", "The bench is now running at two sites.", "The team I led now runs the bench by itself.",
        "The company now has 1,400 robots.", "I am currently studying for a certificate.", "I am volunteering at a food bank.", "I currently volunteer with a team of 5.",
        "I am excited about your team.", "I am now based in Madison.", "I work well with a team.", "I work best in small teams.", "I lead by example.",
        "I can start now.", "Firmware engineer with 14 years on robots.", "Manager experienced in leading teams of 7.", "I see a team that ships.", "I want to manage people again.",
        "I hope to lead a team.", "I was managing a team of 7 when we launched.", "I am the person a team calls at 2 a.m.", "I still write code every week.",
        "I am relocating to Madison now.", "I keep a small lab at home.", "I manage by asking questions.", "I run marathons.", "I write clear handoffs for the next shift.",
        "Your team now runs on three sites, which is why I am writing.", "I am currently between jobs.", "I am finishing a course now.", "I meet people where they are.",
        # Beside a job, or how you'd do one.
        "I coach a youth soccer team of 12.", "I currently write open-source code on weekends.", "I lead a team best when I write code too.",
        "I run a team the way I run a test bench: with data.", "I build small robots at home these days.", "I currently teach Sunday school to a group of ten.",
        "I train a crew of volunteers at the shelter.", "I currently restore old trucks.", "I currently play on two teams.", "I organize a crew of friends for trail cleanup.",
        "I run a meetup for 3 teams of developers.", "I currently help two neighbors with their taxes.", "I mentor three interns through a course.")

    def test_work_said_as_going_on_warns_only_once_every_job_is_over(self):
        for line in self.NOT_AT_WORK:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(self.others(line, kind), [])
        still = corpus.RIVERA.record.replace("Oct 2026", "Present")
        for line in self.NO_NAME:
            with self.subTest(line, still=True):
                self.assertEqual(self.others(line, record=still), [])

    def others(self, line, kind="letter", today=TODAY, record=None):
        warnings = checks.check_text(line, kind, CFG, SOURCES, record=record or corpus.RIVERA.record, today=today)[1]
        return [w for w in warnings if "speaks of a job you have now" in w]

    def found(self, line, kind="letter", today=TODAY, record=None):
        record = record or corpus.RIVERA.record
        return [warning for warning in checks.check_text(line, kind, CFG, SOURCES, record=record, today=today)[1] if self.SAYS in warning]

    def test_a_job_you_left_said_as_one_you_hold_warns(self):
        for line in self.THERE:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(len(self.found(line, kind)), 1)
        self.assertEqual(self.found(self.THERE[0]), [
            "Cover letter says you still work at Northbridge Robotics in 'I currently lead firmware at Northbridge Robotics.', and your record has you "
            "leaving in Oct 2026. Put it in the past, or correct your record."])
        self.assertIn("leaving in Jun 2017", self.found("I have worked at Lakeshore Instruments since 2012.")[0])

    def test_it_never_blocks(self):
        for line in self.THERE[:5]:
            errors = corpus.draft_errors("letter", line)
            with self.subTest(line):
                self.assertEqual([error for error in errors if self.SAYS in error], [])

    def test_a_true_line_is_left_alone(self):
        for line in self.NOT_THERE:
            for kind in ("resume", "letter", "answer"):
                with self.subTest(line, kind=kind):
                    self.assertEqual(self.found(line, kind), [])

    def test_a_current_job_that_names_no_employer_warns_once_every_job_is_over(self):
        over = "Cover letter speaks of a job you have now in"
        for line in self.NO_NAME:
            with self.subTest(line):
                self.assertEqual([re.split(r" ['\"]", w)[0] for w in self.found(line) + self.others(line)], [over])
                for end in ("Present", "Jan 2027"):
                    self.assertEqual(self.others(line, record=corpus.RIVERA.record.replace("Oct 2026", end)), [])
        for line in ("Your current role is a good one.", "I left my last role in October.", "I built rigs in my role as Principal Firmware Engineer."):
            with self.subTest(line):
                self.assertEqual(self.others(line), [])

    def test_no_verb_your_own_record_puts_in_the_past_is_read_as_now(self):
        """The first word of each bullet in the example's resume, and every irregular past the checks know."""
        opens = {m[1].lower() for m in re.finditer(r"^- ([A-Z][a-z-]+) (?!lead\b)", corpus.RIVERA.record.split("## Education")[0], re.M)}
        self.assertGreater(len(opens), 4)
        for verb in sorted(opens | {"demo'd", "demo’d"} | set(checks.PAST) | checks._IRREGULAR_PAST - {"been", "gone", "seen", "known", "broken", "fallen", "rewritten"}):
            for line in (f"I {verb} the bench at Northbridge Robotics.", f"At Northbridge Robotics, I {verb} the bench."):
                with self.subTest(line):
                    self.assertEqual(self.found(line), [])

    def test_a_job_that_goes_on_or_ends_later_is_left_alone(self):
        ends = corpus.RIVERA.record
        for record, today in ((ends.replace("Oct 2026", "present"), self.TODAY), (ends, datetime.date(2026, 9, 30)), (ends, datetime.date(2026, 10, 31)),
                              # One role over and another at the same employer that isn't, under one heading or two.
                              (ends.replace("### Northbridge Robotics | Jun 2017 \u2013 Oct 2026", "### Northbridge Robotics | Jun 2017 \u2013 present"), self.TODAY),
                              (f"{ends}\n## Experience\n### Northbridge Robotics\n#### Adviser | Madison, WI | Nov 2026 \u2013 present\n", self.TODAY)):
            for line in (self.THERE[0], self.THERE[1], self.THERE[2]):
                with self.subTest(line, today=today):
                    self.assertEqual(self.found(line, record=record, today=today), [])

    def test_a_long_line_takes_linear_time(self):
        for piece in ("I currently lead firmware at Northbridge Robotics, ", "Northbridge Robotics ", "my current and very good ", "now and leading ", "currently, ",
                      "and now lead ", "lead at the ", "in my role, "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.still_there_warnings(["I " + piece * n], corpus.RIVERA.record, "Answer", str, self.TODAY), 300)


class InDecades(unittest.TestCase):
    """A length of time in decades is a number of years. The record's dates come to 14, nine of them leading no one."""

    TODAY = datetime.date(2026, 12, 29)
    SAYS = " years"
    # (the line, the start of what's said of it)
    TOO_LONG = (
        ("I have more than two decades of firmware experience.", "more than two decades, or 20 years, in"),
        ("With two decades in firmware, I know its faults.", "two decades, or 20 years, in"),
        ("I bring decades of experience.", "decades, or 20 years or more, in"),
        ("I have spent the last two decades building robots.", "two decades, or 20 years, in"),
        ("I have a decade and a half of firmware experience.", "a decade and a half, or 15 years, in"),
        ("Engineer with nearly two decades in motor control.", "nearly two decades, or 20 years, in"),
        # Long enough in all, and not of that.
        ("I have a decade of nursing behind me.", "a decade, or 10 years, in"),
        ("Principal firmware engineer with a decade of people management.", "a decade, or 10 years, in"),
        ("I have led teams for a decade.", "a decade, or 10 years, in"), ("For over a decade I have led teams.", "over a decade, or 10 years, in"))
    TRUE = (
        "I have over a decade of experience.", "I have more than a decade of firmware experience.",
        "Firmware engineer with a decade of experience in motor control.",
        # A time, not a length of it, or somebody else's.
        "Over the past decade I have written firmware.", "I replaced a decade-old system.", "Two decades ago I was at school.",
        "Contoso has spent two decades on this and I admire it.", "Your two decades in robotics drew me here.",
        "For two decades, Contoso Motion has built drives.")

    def found(self, line, fact="", kind="letter"):
        errors, warnings = checks.check_text(line, kind, CFG, f"{SOURCES}\n- {fact}", record=corpus.RIVERA.record, today=self.TODAY)
        self.assertEqual([e for e in errors if "decade" in e], [])
        return [w for w in warnings if " decade" in w and " or " in w]

    def test_one_longer_than_the_record_is_said_in_years(self):
        for line, says in self.TOO_LONG:
            for kind in ("letter", "resume", "answer"):
                with self.subTest(line, kind=kind):
                    found = self.found(line, kind=kind)
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f" gives {says}", found[0])

    def test_one_the_dates_make_true_or_nobody_says_of_you_is_left_alone(self):
        for line in self.TRUE:
            with self.subTest(line):
                self.assertEqual(self.found(line), [])

    def test_a_source_that_gives_the_length_for_it_settles_it(self):
        for fact, count in (("Welding since 2005, 21 years of it", 0), ("Two decades of welding", 0), ("21 years in sales", 1), ("Welding, 12 years", 1)):
            with self.subTest(fact):
                self.assertEqual(len(self.found("I have two decades of welding.", fact)), count)

    # An office manager for 6 years at a dentist's, after 9 in a freight yard.
    OFFICES = ("# Jordan Ellis\n\n## Experience\n### Quill Dental Group\n#### Office Manager | Dayton, OH | Jan 2020 \u2013 Dec 2025\n- Ran the front desk and billing.\n"
               "### Contoso Freight\n#### Dispatch Manager | Dayton, OH | Jan 2011 \u2013 Dec 2019\n- Ran 40 trucks.\n#### Clerk | Dayton, OH | Jan 2008 \u2013 Dec 2010\n- Filed.\n")
    WORDS = (
        ("I have worked for over ten years in dental offices.", 1), ("Over ten years in dental offices taught me patience.", 1), ("I spent eight years at Quill Dental Group.", 1),
        ("I ran dispatch for twelve years at Contoso Freight, and loved it.", 0), ("I spent ten years at Quill Dental Group.", 1), ("With ten years in dental billing, I know it.", 1),
        ("I spent six years in dental offices.", 0), ("I spent almost six years at Quill Dental Group.", 0), ("I have worked for over ten years.", 0),
        ("I have seventeen years of experience.", 0), ("I bring more than ten years of experience.", 0), ("I spent nine years at Contoso Freight.", 0),
        ("Two years ago I moved to billing.", 0), ("Your ten years in dental care drew me here.", 0), ("I replaced a ten-year-old system.", 0),
        ("I plan to stay for the next ten years.", 0), ("I met the goal three years in a row.", 0), ("I wrote a five years' plan.", 0), ("I spent five years at the freight yard.", 0),
        ("I have ten years of nursing behind me.", 1))

    def test_years_in_words_are_held_to_the_roles_that_were_that_work(self):
        for line, count in self.WORDS:
            for kind in ("letter", "resume", "answer"):
                with self.subTest(line, kind=kind):
                    warnings = checks.check_text(line, kind, CFG, self.OFFICES, record=self.OFFICES, today=self.TODAY)[1]
                    self.assertEqual(len([w for w in warnings if " gives " in w and "no line of your sources gives that" in w]), count, warnings)
        warnings = checks.check_text(self.WORDS[0][0], "letter", CFG, self.OFFICES, record=self.OFFICES, today=self.TODAY)[1]
        self.assertIn("Cover letter gives over ten years in 'I have worked for over ten years in dental offices.', and no line of your sources gives that. Your "
                      "record's dates for that work come to 6. If it's true, add it to your fact bank; if not, change the line.", warnings)

    def test_an_employers_dates_are_those_of_a_role_with_none(self):
        """The import writes a job so where the dates are beside the employer's name, and every length of time then warned."""
        record = ("# Jordan Ellis\n\n## Experience\n### Quill County Hospital | Mar 2015 \u2013 Oct 2025\n#### Registered Nurse | Dayton, OH\n- Cared for 5 patients a shift.\n"
                  "### Contoso Clinic | Jun 2012 \u2013 Feb 2015\n#### Medical Assistant | Dayton, OH\n- Took vitals.\n#### Registered Nurse | Dayton, OH\n- Ran a ward.\n"
                  "### Fabrikam Freight\n#### Clerk | Dayton, OH | Jan 2008 \u2013 Dec 2010\n- Filed.\n### Ternbase Foods | Jan 2004 \u2013 Dec 2007\n- Loaded trucks.\n")
        lines = (("I have more than ten years as a registered nurse.", ""), ("I have over a decade of nursing experience.", ""), ("I spent ten years at Quill County Hospital.", ""),
                 ("I spent two years at Contoso Clinic.", ""), ("I have more than twenty years of experience.", ""), ("I spent four years at Ternbase Foods.", ""),
                 ("I spent ten years at Contoso Clinic.", "come to 3."), ("I spent ten years at Fabrikam Freight.", "come to 3."), ("I spent twenty years as a registered nurse.", "come to 13."))
        for line, says in lines:
            with self.subTest(line):
                warnings = [w for w in checks.check_text(line, "letter", CFG, record, record=record, today=self.TODAY)[1] if "no line of your sources gives that" in w]
                self.assertEqual(len(warnings), bool(says), warnings)
                self.assertIn(says, "".join(warnings))

    def test_a_long_line_takes_linear_time(self):
        for piece in ("ten years in firmware, ", "for ten years at Contoso, I have led ", "two decades of ", "a decade in firmware, ", "more than a ", "decade and ", "Contoso "):
            with self.subTest(piece):
                assert_linear(self, lambda n, piece=piece: checks.decade_warnings([f"I have {piece * n}"], corpus.RIVERA.record, SOURCES, "Resume", self.TODAY), 200)


if __name__ == "__main__":
    unittest.main()
