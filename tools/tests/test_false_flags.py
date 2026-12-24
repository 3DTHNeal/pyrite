"""Honest lines the checks used to flag, each family as a table: lines that must pass, and lines like them that must
still be caught. A letter's request for a meeting, whose length measures nothing; updates given "at director and VP
level", which are the audience's titles; and a gap that's about the offer's pay, which is no requirement."""
import re
import unittest

from support import CFG, LETTER, LETTER_ROLE, SOURCES, assert_linear

from pyrite import checks, gaps

# A record whose only "30 minutes" is the meeting an earlier letter asked for, as a master letter's often is.
ASKED_BEFORE = SOURCES + "\nI am glad to walk through the test rig and its measurements in a 30-minute call.\n"


def letter(line: str, sources: str = SOURCES, kind: str = "letter") -> list[str]:
    """What the check says of a letter's line that names a length of time."""
    errors, warnings = checks.check_text(f"{LETTER}\n\n{line}\n" if kind == "letter" else line, kind, CFG, sources, *LETTER_ROLE)
    return [found for found in errors + warnings if re.search(r"minute|\b\d+ min|has numbers|hour", found)]


class MeetingAsked(unittest.TestCase):
    ASKS = (
        "Could we take 30 minutes to talk about which engineering workflows are hardest to trust today?",
        "Could we take 45 minutes to go through how I measured the test rig and what your teams are seeing today?",
        "Could we find 45 minutes to talk?",
        "Could we find 45 minutes to talk it through?",
        "Could we set up a 45-minute call?",
        "Could we set up a 45-minute call about where your programs lose the most time today?",
        "Could we schedule a 45 minute video call next week?",
        "Can we talk for 45 minutes this week?",
        "Would you have 45 minutes to talk this week?",
        "Do you have 45 minutes for a call?",
        "If you have 45 minutes this week, I would like to hear how the team tests its drives.",
        "Could you spare 45 minutes?",
        "Could we find 45 minutes this week to talk?",
        "Could we find 45 minutes together next week?",
        "Could a 45-minute call be useful?",
        "I would welcome a 45-minute call.",
        "I would welcome a 45-minute call to hear where that work stands today.",
        "I'd welcome a 45-minute conversation about it.",
        "I’d love a quick 45-minute chat with you about the role.",
        "I am in Madison, and would welcome a 45-minute call about where those handoffs slip today.",
        "I would appreciate 45 minutes of your time.",
        "I am glad to walk through the test rig and its measurements in a 45-minute call.",
        "I would be happy to walk you through the rig, its failures and its numbers in a 45-minute call.",
        "I can walk through these tools in a 45-minute call.",
        "I would like to hear how you make those calls today, and I am glad to talk it through in a 45-minute call.",
        "I would like to talk it through in a 45-minute call.",
        "I would welcome a 20- to 45-minute call.",
        "Could we find 20 to 45 minutes to talk?",
        "Would a 45-minute call next week work for you?",
        "Would you be open to a 45-minute call?",
        "I would welcome a 45-minute call to walk through how I built the rig, and to hear where your teams find this hardest.",
    )
    # Each says a length of time that's a claim, some beside a call, and one in a request.
    CLAIMS = (
        "I cut the nightly test run by 45 minutes.",
        "I cut a 45-minute call down to a page.",
        "I ran 45-minute calls with customers every week.",
        "Each review took 45 minutes to finish.",
        "I took 45 minutes off the build.",
        "I found 45 minutes of waste in every shift.",
        "Could we talk about how I cut 45 minutes from the nightly run?",
        "I would welcome a call about how I saved 45 minutes a shift.",
        "I am glad to walk through how I cut calibration to 45 minutes.",
        "I would like to show you how I took a 45-minute build down to nothing.",
        "I can close a field fault in a 45-minute call.",
        "I can fix a drive in 45 minutes.",
        "I would be glad to talk through the 45-minute outage I root-caused.",
        "I am glad to walk through how I turned a 45-minute call into a checklist.",
        "I would welcome a chance to cut your 45-minute build.",
        "We could take 45 minutes out of your nightly run.",
        "Could we take 45 minutes out of your nightly run?",
        "Could we find 45 minutes in your test cycle?",
        "Would a 45-minute build interest you?",
        "I resolve faults with each customer in a 45-minute call.",
        # What the review of this found let by: a claim between the request and the length, or after it.
        "I am glad to discuss the outage I resolved in a 45-minute call.",
        "I am glad to discuss the outage resolved in a 45-minute call.",
        "I'd like to tell you how I won over a skeptical customer in a 45-minute call.",
        "I can take a failed drive from alarm to root cause in a 45-minute call.",
        "I can walk a new operator through the full rig in a 45-minute call.",
        "I can run a design review in a 45-minute meeting.",
        "Could we take 45 minutes, as I did at Northbridge, off your build?",
        "Could we get 45 minutes, the time I saved on each build, back?",
        "Could we take 45 minutes sometime off your build?",
        "Could we take 45 minutes together off the nightly run?",
        "Could I offer 45 minutes, the time I saved on each shift?",
        "Could a 45-minute call fix a drive? Mine did.",
        "Could we take 99 hours to talk?",
    )

    def test_the_length_of_a_meeting_a_letter_asks_for_is_no_claim(self):
        for line in self.ASKS:
            for sources in (SOURCES, ASKED_BEFORE):
                with self.subTest(line, asked_before=sources is ASKED_BEFORE):
                    self.assertEqual(letter(line, sources), [])

    def test_a_length_of_time_that_is_a_claim_is_still_checked(self):
        for line in self.CLAIMS:
            with self.subTest(line):
                self.assertTrue(letter(line), "nothing said")

    def test_only_the_meetings_own_length_is_let_by(self):
        # The rest of the sentence is checked as ever, its other numbers and a second length included.
        for line in ("I am glad to walk through how I cut test time 73% in a 45-minute call.",
                     "I would welcome a 45-minute call to show how I cut the run by 45 minutes."):
            with self.subTest(line):
                self.assertTrue(letter(line) or any("73" in said for said in checks.check_text(
                    f"{LETTER}\n\n{line}\n", "letter", CFG, SOURCES, *LETTER_ROLE)[0]))

    def test_a_resume_asks_for_no_meeting(self):
        self.assertTrue(checks.set_aside_meetings("Could we find 45 minutes to talk?") != "Could we find 45 minutes to talk?")
        self.assertTrue(any("45" in said for said in checks.check_text(
            "- Would welcome a 45-minute call.", "resume", CFG, SOURCES, *LETTER_ROLE)[0]))

    def test_blanking_keeps_every_row_and_place(self):
        text = "One.\nCould we find 45 minutes to talk?\nI cut it 45 minutes."
        read = checks.set_aside_meetings(text)
        self.assertEqual([len(row) for row in read.split("\n")], [len(row) for row in text.split("\n")])
        self.assertIn("I cut it 45 minutes.", read)

    def test_a_long_line_is_read_in_little_time(self):
        for start, piece, end in (("", "I would welcome ", ""), ("", "Could we take ", "30 minutes"), ("I am glad to ", "walk through it ", ""),
                                  ("", "I would like a 45-minute ", "")):
            def read(times, start=start, piece=piece, end=end):
                checks.set_aside_meetings(start + piece * times + end)
            with self.subTest(piece):
                assert_linear(self, read, 1000)


class LevelReportedTo(unittest.TestCase):
    """Updates given at or to a level, whose title is the audience's."""
    # Each way of saying it, in a resume's words and a letter's.
    TRUE = (
        "Reported major product project updates regularly at director and VP level, and prepared for and passed phase-gate reviews.",
        "Reported project status regularly to director and VP level.",
        "Reported project status regularly to leadership at director and VP level.",
        "Communicated program status to director and VP level regularly, and over time to the CTO.",
        "Presented program status and phase-gate reviews at director and VP level, and later to the CTO.",
        "Prepared for and passed phase-gate reviews, and regularly presented major project updates to director and VP level.",
        "Briefed leadership at director and VP level, and later the CTO, on major product programs.",
        "Gave regular project updates at director and VP level, and later to the CTO.",
        "Took programs through phase-gate reviews at director and VP level.",
        "Reported program status and escalations to director, VP and later CTO level.",
        "Carried executive reporting: launch reviews and program status, for an audience at director and VP level that grew over time.",
        "Kept leadership at director and VP level, and later the CTO, informed.",
        "Reported program status, launch readiness and escalations to director and VP leadership, and later to the CTO.",
        "That covered six launches, regular reporting at director and VP level, and phase-gate reviews.",
        "Ran the program with regular updates at VP level.",
        "Gave director and VP leadership regular updates on major programs.",
        "I report project status to director and VP level each month.",
        "Reported status to VP-level stakeholders.",
        "I took status, escalations and proposals to director and VP level, and later to the CTO.",
        "Wrote design documents, and reported program status at director and VP level.",
        "Reported program risks to director, VP and later CTO level.",
        "Handled escalations from root cause to fix, and reported program status to director, VP and later CTO level.",
        "Reported launch reviews, status and field escalations to directors, vice presidents and later the CTO.",
        "Held phase-gate reviews with director and VP leadership, later including the CTO.",
        "Ran six launches, with status, escalations and proposals taken to director, VP and CTO audiences.",
        "Gave program updates at director and VP level, an audience that grew over time to include the company's CTO.",
        "Reported to directors, vice presidents and later the CTO through launch and phase-gate reviews.",
        "Reported regularly to directors, vice presidents and later the CTO through launch reviews.",
    )
    # A level said to be yours, or that the line leaves open.
    CLAIMED = (
        "Promoted to VP level.",
        "Moved up to VP level after reporting status for a year.",
        "Worked at VP level.",
        "Operated at director and VP level across three sites.",
        "Served at VP level and reported status weekly.",
        "Hired at VP level.",
        "Led programs at VP level.",
        "Reached director and VP level.",
        "Held VP level and reported project status weekly.",
        "Reported status as VP.",
        "Reported status in my VP level role.",
        "Reported project status weekly while at VP level.",
        "Reported to the board at VP level.",
        "Reported at VP level.",
        "Gave updates as a director and VP level leader.",
        "Reported project status, then rose to VP level.",
        "Reported project status and worked at VP level.",
        "Reported project status, managing 3 teams at VP level.",
        "Reported project status to the board as the company's VP level lead.",
        "Was VP, reported project status to the board.",
        "Presented project status to the board, a VP at the time.",
        "Was a director, VP and later the CTO.",
        "My duties grew to include the VP role.",
        "Promoted after two years of status reviews to VP level.",
        "Reported to directors as vice president.",
        # Found by the review of this: a level beside words of updates that no one is said to have given.
        "Headed corporate communications at VP level.",
        "Career in communications at VP level.",
        "Gave VP level leadership to six teams.",
        "Ten years of leadership at VP level.",
        "Recognized for leadership at director and VP level.",
        "Managed six reports at VP level.",
        "Received status updates at VP level from 6 teams.",
        "Chaired launch reviews at director and VP level.",
        "Owned escalations at VP level.",
        "Attained status at VP level.",
        "Changed status to VP level.",
        "Kept director and VP level through two mergers.",
        "Present role at VP level.",
        "Brief stint at VP level.",
        "Briefed the CEO at VP level.",
        "My mandate grew to include the CTO.",
        "My portfolio grew to include the CTO.",
        "The hats I wore grew to include the CTO.",
        "I helped the VP and eventually the CTO chair.",
    )

    def found(self, line: str, kind: str) -> list[str]:
        warnings: list[str] = []
        errors = checks.title_errors(line, SOURCES, CFG["guard"], "Draft", kind, "Principal Engineer", warnings)
        return [said for said in errors + warnings if "title" in said]

    def test_an_update_given_at_a_level_claims_no_title(self):
        for line in self.TRUE:
            for kind, text in (("resume", f"- {line}"), ("letter", line)):
                with self.subTest(line, kind=kind):
                    self.assertEqual(self.found(text, kind), [])

    def test_a_level_that_may_be_yours_is_still_said(self):
        for line in self.CLAIMED:
            for kind, text in (("resume", f"- {line}"), ("letter", line)):
                with self.subTest(line, kind=kind):
                    self.assertTrue(self.found(text, kind), "nothing said")


class PayIsNoGap(unittest.TestCase):
    ABOUT_PAY = ("Level and pay", "Pay", "Pay range", "Pay level", "Pay band and title", "Salary", "Salary expectations",
                 "Compensation", "Total compensation", "Base pay range", "Base salary", "Seniority and compensation",
                 "Pay and level fit", "The pay")
    REQUIREMENTS = ("Compensation planning", "Onboarding and compensation planning", "Payroll systems", "Pay equity analysis",
                    "Level", "Director-level title", "Title and band", "Senior manager level", "Payments", "Rust",
                    "Sales compensation design", "Salary benchmarking", "Range safety", "Relocation and pay")

    def notes(self, *names: str) -> str:
        return "## Gaps to prepare for\n\n" + "".join(f"{i}. **{name}.** Decide your floor.\n" for i, name in enumerate(names, 1))

    def test_a_gap_about_the_offers_pay_is_left_out(self):
        for name in self.ABOUT_PAY:
            with self.subTest(name):
                found = gaps.parse(self.notes("Rust", name, "Team size"))
                self.assertEqual([(gap.number, gap.name) for gap in found], [(1, "Rust"), (3, "Team size")])

    def test_a_requirement_that_names_pay_is_still_a_gap(self):
        for name in self.REQUIREMENTS:
            with self.subTest(name):
                self.assertEqual([gap.name for gap in gaps.parse(self.notes(name))], [name])

    def test_the_tailoring_run_is_told_pay_is_no_gap(self):
        for name in ("tailor.md", "daily_run.md"):
            with self.subTest(name):
                self.assertRegex((gaps.store.CODE_ROOT / "tools" / "pyrite" / name).read_text(encoding="utf-8"),
                                 r"[Pp]ay is never a gap")


if __name__ == "__main__":
    unittest.main()
