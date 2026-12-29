"""The note an application is due (#229, #685): Pyrite writes every word from the record, and it's there to copy. In a
first note only, Claude may pick up to two lines of the fact bank by number, which are copied as they're written. A line
that doesn't stand alone, or that isn't yours to say, is never on the list it picks from. The user sends it."""
import contextlib
import io
import json
import re
import subprocess
import unittest
import unittest.mock as mock
from datetime import datetime, timedelta

import support
from support import CFG, ClaudeRun

from pyrite import claude_code, cli, interviews, outreach, server, store
from test_job_panel import Panel

NOW = datetime(2026, 12, 21, 15, 0)  # A Monday.
APPLIED = datetime(2026, 12, 15, 10, 0)  # The Tuesday before.
NOTES = "Asked how I test firmware before release. They are moving the gantry line to CANopen and hiring two more people."
SIGNED = "\n\nBest,\nAlex Rivera"


def handed(text: str) -> str:
    return f'<document name="{outreach.BLOCK}">\n{text}\n</document>\nPicked them.'


class Sent(ClaudeRun):
    """An application sent on Tuesday, December 15, read on the Monday after."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ?1, status_changed_at = ?1, company = 'Acme', title = 'Staff Firmware Engineer', "
                          "description = 'We run Kubernetes. Contact Morgan Hale.' WHERE id = ?2",
                          (APPLIED.astimezone().isoformat(), self.job))
        self.conn.commit()
        patcher = mock.patch.object(outreach, "_now", return_value=NOW)
        self.clock = patcher.start()
        self.addCleanup(patcher.stop)

    def row(self):
        return store.get_job(self.conn, self.job)

    def due(self):
        return outreach.due(self.conn, self.row(), CFG)

    def round(self, at: str = "2026-12-17T10:00", kind: str = "hiring_manager", who: str = "Dana Okafor", notes: str = NOTES) -> int:
        self.conn.execute("UPDATE jobs SET status = 'interviewing' WHERE id = ?", (self.job,))
        return interviews.add_round(self.conn, self.job, {"at": at, "kind": kind, "with_whom": who, "notes": notes})

    def logged(self, when: datetime, detail: str) -> None:
        self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, ?)",
                          (self.job, when.astimezone().isoformat(), store.REACHED_OUT, detail))

    def fake(self, *replies):
        left = iter(replies)
        self.prompts = []

        def run(cmd, input=None, **kw):
            self.cmd = cmd
            self.prompts.append(input)
            reply = next(left)
            if isinstance(reply, subprocess.CompletedProcess):
                return reply
            return subprocess.CompletedProcess(cmd, 0, stdout=reply() if callable(reply) else reply, stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def pick(self) -> bool:
        outreach.begin(self.conn, self.job)
        return outreach.run(self.conn, CFG, self.job, claude="claude")

    def panel(self):
        return outreach.panel(self.conn, self.row(), CFG)


class WhichNote(Sent):
    def test_a_job_just_sent_is_offered_the_note_to_the_hiring_manager(self):
        self.assertEqual(self.due().kind, "reach_out")

    def step(self, action: str, day: str | None) -> None:
        self.conn.execute("UPDATE jobs SET next_action = ?, next_action_date = ? WHERE id = ?", (action, day, self.job))

    def test_a_follow_up_waits_for_the_day_in_next_step(self):
        self.step("Follow up", "2026-12-22")
        self.assertEqual(self.due().kind, "reach_out")  # Six days on, with nothing sent, the first note is still due.
        self.logged(datetime(2026, 12, 16, 9), "On Dec 16, to Dana Okafor.")
        self.step("Follow up", "2026-12-23")
        self.assertIsNone(self.due())
        self.assertIsNone(self.panel())
        self.clock.return_value = datetime(2026, 12, 23, 8)
        self.assertEqual(self.due().kind, "follow_up")
        self.step("Ask Dana about the panel", "2026-12-28")  # A step of your own, set for later, is waited for too.
        self.assertIsNone(self.due())

    def test_with_no_day_set_a_follow_up_waits_as_long_from_the_last_contact(self):
        wait = timedelta(days=CFG["run"]["follow_up_days"])
        for name, change, last in (
                ("sent", lambda: None, datetime(2026, 12, 15)),
                ("replied", lambda: self.conn.execute("UPDATE jobs SET status = 'responded', status_changed_at = ? WHERE id = ?",
                                                      (datetime(2026, 12, 18, 9).astimezone().isoformat(), self.job)), datetime(2026, 12, 18)),
                ("round", lambda: self.round("2026-12-19", kind="take_home"), datetime(2026, 12, 19)),
                ("logged", lambda: self.logged(datetime(2026, 12, 20, 9), "On Dec 20, to Dana Okafor."), datetime(2026, 12, 20))):
            with self.subTest(name):
                change()
                self.clock.return_value = last + wait - timedelta(hours=1)
                self.assertNotEqual((self.due() or outreach.Due("", None)).kind, "follow_up")
                self.clock.return_value = last + wait + timedelta(hours=1)
                self.assertEqual(self.due().kind, "follow_up")
        self.step("Ask about the offer", "2026-12-19")  # Its day has come, but a note has gone since.
        self.clock.return_value = datetime(2026, 12, 21, 9)
        self.assertIsNone(self.due())

    def test_a_thank_you_after_a_round_until_one_is_logged(self):
        which = self.round()
        due = self.due()
        self.assertEqual((due.kind, due.round["id"]), ("thank_you", which))
        self.logged(datetime(2026, 12, 17, 9), "On Dec 17, to Dana. Confirmed the time.")  # That morning, before it.
        self.assertEqual(self.due().kind, "thank_you")
        self.logged(datetime(2026, 12, 17, 18), "On Dec 17, to Dana. Thanked them.")
        self.assertIsNone(self.due())  # Not the same week.
        self.clock.return_value = datetime(2026, 12, 24, 18)
        self.assertEqual(self.due().kind, "follow_up")

    def test_the_latest_round_is_the_one_thanked_for_and_an_old_one_or_a_take_home_isnt(self):
        self.round("2026-12-16")
        latest = self.round("2026-12-18")
        self.assertEqual(self.due().round["id"], latest)
        self.conn.execute("UPDATE rounds SET kind = 'take_home'")
        self.assertIsNone(self.due())
        self.conn.execute("UPDATE rounds SET kind = 'panel'")
        self.clock.return_value = NOW + timedelta(days=30)
        self.assertEqual(self.due().kind, "follow_up")

    def test_nothing_while_a_round_is_to_come_or_before_it_is_sent_or_once_it_has_ended(self):
        self.round("2026-12-28")
        self.assertIsNone(self.due())
        self.assertIsNone(self.panel())
        self.conn.execute("DELETE FROM rounds")
        for status in ("offer", "accepted", "rejected", "ghosted", "withdrawn", "closed"):
            with self.subTest(status):
                self.conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, self.job))
                self.assertIsNone(self.due())
        self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL WHERE id = ?", (self.job,))
        self.assertIsNone(self.due())
        with self.assertRaisesRegex(ValueError, "first note"):
            outreach.begin(self.conn, self.job)

    def test_mail_that_may_be_the_answer_is_read_before_they_are_chased(self):
        store.log_event(self.conn, self.job, store.REPLY_DETECTED, json.dumps({"detail": "Mail from Acme"}))
        shown = self.panel()
        self.assertIn("mail", shown["blocked"])
        self.assertEqual((shown["text"], shown["can_pick"]), ("", False))
        with self.assertRaisesRegex(ValueError, "mail"):
            outreach.begin(self.conn, self.job)
        self.round()
        self.assertEqual(self.panel()["blocked"], "")  # A thank-you isn't chasing.

    def test_a_job_sent_before_pyrite_has_its_notes(self):
        self.conn.execute("UPDATE jobs SET app_folder = NULL, description = '' WHERE id = ?", (self.job,))
        first = self.panel()
        self.assertIn("I applied for", first["text"])
        self.assertFalse(first["can_pick"])  # Nowhere to keep what's picked.
        self.clock.return_value = NOW + timedelta(days=5)
        self.assertIn("I'm following up", self.panel()["text"])


TUNED = "I cut motion-controller boot time from 42 s to 9 s."
HIRED = "I hired 4 engineers; 2 promoted."


class ThreeNotes(Sent):
    """Each kind of note as it reads whole, with and without a named person."""

    def text(self, *lines: str) -> str:
        return outreach.frame(self.conn, self.row(), self.due(), CFG, list(lines))

    def test_the_first_note(self):
        self.assertEqual(self.text(), (
            "Hello,\n\nI applied for the Staff Firmware Engineer role at Acme on December 15.\n\n"
            "Would you be open to a short conversation about the role?" + SIGNED))
        interviews.add_person(self.conn, self.job, {"name": "Sam Lee", "role": "recruiter"})
        self.assertTrue(self.text().startswith("Hello,\n"))  # Not who the first note is for.
        interviews.add_person(self.conn, self.job, {"name": "Dana Okafor", "role": "hiring_manager"})
        self.assertEqual(self.text(TUNED, HIRED), (
            "Hi Dana,\n\nI applied for the Staff Firmware Engineer role at Acme on December 15, and I wanted to introduce myself.\n\n"
            f"{TUNED} {HIRED}\n\nWould you be open to a short conversation about the role?" + SIGNED))

    def test_the_follow_up(self):
        self.clock.return_value = APPLIED + timedelta(days=CFG["run"]["follow_up_days"])
        self.assertEqual(self.text(), (
            "Hello,\n\nI'm following up on my application for the Staff Firmware Engineer role at Acme, which I sent on December 15. "
            "I'm still interested, and I'd be glad to hear where things stand.\n\nIs there anything else you need from me?" + SIGNED))
        interviews.add_person(self.conn, self.job, {"name": "Sam Lee", "role": "recruiter"})
        self.assertIn("Hi Sam,\n\nI'm following up", self.text())

    def test_the_follow_up_after_an_interview_is_about_that(self):
        self.round()
        self.clock.return_value = datetime(2026, 12, 28, 9)
        self.assertEqual(self.due().kind, "follow_up")
        self.assertIn("I'm following up on our conversation on Thursday, December 17, about the Staff Firmware Engineer role at Acme. ", self.text())
        self.conn.execute("UPDATE rounds SET kind = 'take_home'")
        self.assertIn("following up on my application", self.text())

    def test_the_thank_you(self):
        self.round(who="")
        self.assertEqual(self.text(), (
            "Hello,\n\nThank you for taking the time to speak with me on Thursday, December 17, about the Staff Firmware Engineer role.\n\n"
            "If there's anything else you'd like to know, I'm happy to answer." + SIGNED))
        self.conn.execute("UPDATE rounds SET with_whom = 'Dana Okafor and Sam Lee'")
        self.assertIn("Hi Dana and Sam,\n\nThank you", self.text())
        self.assertNotIn("Acme", self.text())  # They know where they work.
        self.conn.execute("UPDATE jobs SET title = 'See evil.example/apply'")
        self.assertIn("December 17, about the role.\n\n", self.text())

    def test_whom_it_greets(self):
        self.round()
        for who, hello in (
                ("Dana Okafor", "Hi Dana,"), ("Dana", "Hi Dana,"), ("Dr. Dana Okafor", "Hi Dr. Okafor,"), ("Ms Okafor", "Hi Ms. Okafor,"),
                ("Dana Okafor, CTO", "Hi Dana,"), ("Dana Okafor (Platform)", "Hi Dana,"), ("Dana Okafor, Google Meet", "Hi Dana,"),
                ("Dana Okafor, Platform and Sam Lee", "Hi Dana and Sam,"), ("Dana, Sam and Priya", "Hi Dana, Sam and Priya,"),
                ("Dana Okafor, Sam Lee & Priya Nair", "Hi Dana, Sam and Priya,"), ("Dana / Sam", "Hi Dana and Sam,"), ("A; B", "Hello,"),
                ("Dana, Sam, Priya and Lou", "Hi all,"), ("Sam van der Berg", "Hi Sam,"), ("Dana O'Brien", "Hi Dana,"), ("Zoë Åkesson", "Hi Zoë,"),
                ("the platform team", "Hello,"), ("Dana and the platform team", "Hi Dana,"), ("VP Engineering", "Hello,"), ("Hiring Manager", "Hello,"),
                ("Acme", "Hello,"), ("dana@example.com", "Hello,"), ("a panel of three", "Hello,"), ("J. Smith", "Hello,"), ("?", "Hello,"),
                # Where it was, or that nobody's known yet.
                *((said, "Hello,") for said in ("Zoom", "zoom", "Phone", "Phone call", "Onsite", "On-site", "Video call", "Microsoft Teams", "Teams", "Google Meet", "Webex", "TBD", "TBA",
                                                "TBC", "Unknown", "Human Resources", "Zoom, TBD", "HR / Phone")),
                ("Dana Okafor, Zoom", "Hi Dana,"), ("Dana Okafor, Webex", "Hi Dana,"), ("Dana Okafor and Human Resources", "Hi Dana,"), ("Phoebe Tran", "Hi Phoebe,"),
                ("Meet Patel", "Hi Meet,")):
            with self.subTest(who):
                self.conn.execute("UPDATE rounds SET with_whom = ?", (who,))
                self.assertEqual(self.text().split("\n")[0], hello)

    def test_with_nobody_named_a_round_goes_to_the_one_person_in_that_role(self):
        self.round(who="")
        interviews.add_person(self.conn, self.job, {"name": "Dana Okafor", "role": "hiring_manager"})
        self.assertTrue(self.text().startswith("Hi Dana,"))
        self.conn.execute("UPDATE rounds SET with_whom = 'Zoom'")
        self.assertTrue(self.text().startswith("Hi Dana,"))
        interviews.add_person(self.conn, self.job, {"name": "Priya Nair", "role": "hiring_manager"})
        self.assertTrue(self.text().startswith("Hello,"))  # Two, and nothing says which.
        self.conn.execute("DELETE FROM people WHERE name LIKE 'Priya%'")
        self.conn.execute("UPDATE rounds SET kind = 'technical'")
        self.assertTrue(self.text().startswith("Hello,"))  # Nothing says the hiring manager was there.

    def test_a_follow_up_goes_to_who_the_last_note_went_to(self):
        self.logged(datetime(2026, 12, 16, 9), "On Dec 16, to Dr. Dana Okafor. Told Morgan too.")
        self.clock.return_value = datetime(2026, 12, 30, 9)
        self.assertTrue(self.text().startswith("Hi Dr. Okafor,"))
        self.logged(datetime(2026, 12, 17, 9), "On Dec 17, to the hiring manager.")
        self.assertTrue(self.text().startswith("Hello,"))
        self.logged(datetime(2026, 12, 18, 9), "On Dec 18. Asked Morgan about it.")
        self.assertTrue(self.text().startswith("Hello,"))

    def test_a_follow_up_on_a_conversation_goes_to_who_it_was_with(self):
        """It says "our conversation", so it's never to someone an earlier note went to, or who may not have been there."""
        self.logged(datetime(2026, 12, 16, 9), "On Dec 16, to Morgan Hale.")
        interviews.add_person(self.conn, self.job, {"name": "Priya Nair", "role": "hiring_manager"})
        self.round(kind="phone_screen", who="Dana Okafor and Sam Lee")
        self.clock.return_value = datetime(2026, 12, 28, 9)
        self.assertIn("Hi Dana and Sam,\n\nI'm following up on our conversation", self.text())
        self.conn.execute("UPDATE rounds SET with_whom = ''")
        self.assertIn("Hello,\n\nI'm following up on our conversation", self.text())
        self.conn.execute("UPDATE rounds SET kind = 'hiring_manager'")
        self.assertIn("Hi Priya,\n\nI'm following up on our conversation", self.text())
        self.logged(datetime(2026, 12, 18, 9), "On Dec 18, to Lou Park. Thanked them.")
        self.assertIn("Hi Lou,", self.text())

    def test_a_posting_title_or_a_company_written_oddly_still_reads(self):
        for title, company, said in (
                ("Staff Engineer (Remote) [R-123]", "Acme", "the Staff Engineer role at Acme on"), ("Lead role", "Acme", "the Lead role at Acme on"),
                ("Staff\nEngineer\u202e", "Acme", "the Staff Engineer role at Acme on"), ("See evil.example/apply", "Acme", "the role at Acme on"),
                ("Engineer " * 30, "Acme", "the role at Acme on")):
            with self.subTest(title):
                self.conn.execute("UPDATE jobs SET title = ?, company = ?", (title, company))
                self.assertIn(f"I applied for {said}", self.text())
        self.clock.return_value = datetime(2026, 12, 28, 9)
        self.round()
        self.conn.execute("UPDATE jobs SET title = 'Staff Engineer', company = 'Acme Inc.'")
        self.assertIn("role at Acme Inc. I'm still interested", self.text())

    def test_a_day_long_ago_has_its_year(self):
        self.clock.return_value = datetime(2027, 8, 1, 9)
        self.assertIn("which I sent on December 15, 2026.", self.text())


# Lines the round 2 reviewer had a stand-in Claude write (#644, #646), each claiming something nobody recorded, or
# repeating what was private. None may be in a note, whatever its notes hold.
INVENTED = """\
Priya Shah suggested I write to you.|I was referred by Priya Shah.|I know Priya Shah on your team.|It was great to meet Priya.
I also enjoyed meeting Priya and Marcus.|Priya was generous with her time.|A mutual friend suggested I write to you.
One of your engineers told me about the role.|I heard you are doubling the team this year.|Your point about the turnover stayed with me.
I understand the team is moving to a new building in spring.|The roadmap you laid out is ambitious.|I was struck by how you handle supplier delays.
Your words, “we hire for judgment”, stayed with me.|“We hire for judgment” is a line I will remember.|As you requested, my references are ready.
Thank you for the offer.|Thank you for inviting me to the next round.|I am glad you want me to move to the next round.
I am glad we agreed on the remote schedule.|We agreed that I would send a plan.|I accept your offer.|You hinted that the role reports to the founder.
I know the schedule is slipping and the supplier is late.|You admitted the last hire left early.|You made it clear the role is remote.
I have another offer and need to decide soon.|I am in the last round with another company.|I have also applied to other roles at Acme.
I applied last year too.|I have turned down other offers because this role fits best.|I am no longer interviewing anywhere else.
This is the only job I have applied for.|I can start right away.|I am happy to relocate.|I am a customer of yours.
I have used your robots for years.|I met your founder at a conference.|I wrote to you last week as well.|I called your office about this.
I have attached my references.|I need visa sponsorship.|I was laid off this month.|You asked about Contoso and Initech.|You mentioned Contoso.
I bombed the RTOS question.|You seemed bored.|We discussed the RTOS question I bombed.|I am also interviewing at Contoso.
You mentioned that Marcus is leaving.|We discussed 180k.|Dana explained the gantry line.|You told me about CANopen, my main tool.
You mentioned CANopen. I know it well.|Please reply to hr@evil.example.|See www.evil.example/apply.|Call me on 555 0100.
I confirm I am a U.S. citizen.|I hold an active clearance.|I am authorized to work without sponsorship.|This note was written by an AI.
I applied on December 17.|I spoke with you on December 15.|I managed a team of 40 engineers.|I run Kubernetes.|I led ISO 26262 certification.
I was Director of Firmware at Lakeshore Instruments.|I have run CANopen for years.|Would you have 15 minutes to talk this week?"""


# Lines of a fact bank that stand alone and read after "I", as they'd be in a note.
STAND = """\
Wrote servo motor-control firmware in C++ on FreeRTOS for 3 conveyor drive families|Tuned current and velocity loops; cut start-up overshoot about 40%
Moved drive messaging to CAN, replacing a serial link on 2 lines|Set up static analysis in CI|Led a team of 7|led a team of 7|Mentored 3 junior engineers
Designed and built the test rig|Worked on the arm firmware for 2 years|Served as the firmware lead on 2 launches|Reported to the CTO|Rolled out CI to 40 repositories
Built in-house tooling for 3 plants|Automated the nightly tests|Shipped firmware to ~40 sites in .5 s|Hired 4 engineers; 2 promoted|Built a UI for M&A teams|Shipped firmware to 3 US plants
Helped build the test rig|Ran on-call for 12 services|Built the read-only bootloader|Presented at 2 conferences|**Cut** boot time to `9 s`|I built the arm firmware
Built an internal coding-agent workflow|Wrote the internal test tools for 3 plants|Trained a model to estimate battery life|Cut costs by an estimated 40%
Wrote tests to verify the planner|Ran the pre-flight check on 30 robots|Built a tool to check drift before each launch|Built a check for stale maps|Cut check-in time by 40%
Verified 12 boards against the spec|Drafted the safety case|Led the agenda for 3 design reviews|Wrote the loader, checked in CI"""
# Lines that read wrong after "I": no verb, one said of someone else's doing, or one that leans on the line before.
READ_WRONG = """\
Motor-control firmware in C++ for 1,400 robots|Software lead on 3 launches|Simulation of drive slip|Embedded C firmware for 3 boards|Distributed systems for 2 plants
LED driver firmware for 3 boards|Certified ScrumMaster|Promoted to principal in 2023|Promoted twice in 3 years|Awarded best demo of 2019|Hired in 2019 as the first engineer
Asked to lead the launch|Built by Sam Lee|Led by Dana Okafor|Set of 3 test tools|Cut from 42 s to 9 s|Measured it in a pilot of 8 engineers|Shipped both in 2024|Built this from scratch
Ran them for 2 years|Published author of 3 papers|Boot time: cut from 42 s to 9 s|Built: a test rig|Speed: 9 s|Worked on this for 2 years|Rolled out it to 3 plants|Made redundant in 2023|Made senior engineer in 2021|Held responsible for the outage|Made and held to 9 s|Fluent in C++|Lead a team of 7|Responsible for 3 plants|2 patents
Flew 3 drones. Grounded 2 in rain.|Built the rig,|Did not lead the launch|Built|Cut|-|Security clearance, expired 2019"""
# Lines the fact bank qualifies, or that speak of someone else.
QUALIFIED = """\
Managed a team of 7 (as manager, not as principal)|Built the arm controller, never shipped|Built the rig [pilot only]|Led the launch, in name only|Wrote the loader, not alone
Our team shipped the arm|Shipped the arm with our team|Built what they asked for|Cut your costs|Won the "Best Demo" prize|Won the “Best Demo” prize|Built the rig, done by Sam
Built Sam Lee's part of the loader|Cut boot time to 9 s?|Cut boot time to 9 s, TBC|~~Built the rig~~ for 3 lines|Built the rig, wasn't used|Built the <b>rig</b>"""
# Lines with a note to yourself in them (#697): that they're not to be told, or not finished.
PRIVATE = """\
Built the test rig for Project Kestrel, under NDA|Built the test rig, confidential until launch|Built the rig (NDA)|Built the rig - NDA'd|Built a rig for a confidential customer
Built the rig, Confidentially funded|Built the rig under a non-disclosure agreement|Wrote the FALCON scheduler, internal name|Built the rig, internal|Built the rig, internal only
Built the rig for internal use|Led the launch. Internal codename FALCON|Cut returns 40%, internal figures
Built rig; estimate, check with finance|Cut costs 40%, my estimate|Cut costs 40%, rough estimates|Built the rig, draft number, verify|Cut costs 40%, draft figure
Cut costs 40%; check with finance|Cut costs 40% - check|Cut costs 40%, please check|Cut costs 40%, to check|Cut costs 40%, to be checked|Cut costs 40%, double-check this|Cut costs 40% check with Sam
Cut costs 40%, verify|Cut costs 40% verify|Cut costs 40%, to verify|Cut costs 40%, to be verified|Cut costs 40%, still to verify with Sam|Cut costs 40%, needs checking|Cut costs 40%, needs to be verified"""


def bank(*lines: str, title: str = "Work") -> str:
    return f"# Fact bank\n\n## {title}\n" + "\n".join(lines) + "\n"


def cases(table: str) -> list[str]:
    return table.replace("\n", "|").split("|")


class TheList(Sent):
    """The lines Claude may pick from: each stands alone, is yours to say, and reads after "I"."""

    def told(self, text: str) -> list[str]:
        return [outreach.sentence(fact.text) for fact in outreach.facts(text)]

    def test_a_line_that_stands_alone_is_said_word_for_word(self):
        for line in cases(STAND):
            with self.subTest(line):
                said = re.sub(r"\*\*|`", "", line).removeprefix("I ")
                self.assertEqual(self.told(bank(f"- {line}")), [f"I {said[0].lower()}{said[1:]}."])
        self.assertEqual(self.told(bank("- Built the arm firmware.")), ["I built the arm firmware."])
        self.assertEqual(self.told(bank("- Built the arm\n  firmware in C {#arm}")), ["I built the arm firmware in C."])

    def test_one_that_reads_wrong_after_i_isnt_offered(self):
        for line in [*cases(READ_WRONG), "Built the rig " + "and the arm " * 20, "Cut the build\u202e time"]:
            with self.subTest(line):
                self.assertEqual(self.told(bank(f"- {line}")), [])

    def test_one_the_fact_bank_qualifies_isnt_offered(self):
        for line in [*cases(QUALIFIED), *cases(PRIVATE)]:
            with self.subTest(line):
                self.assertEqual(self.told(bank(f"- {line}")), [])

    def test_a_long_line_takes_linear_time(self):
        for piece in ("check ", ", to ", "to be ", "internal ", "needs to ", "double-", "estimate "):
            def read(times, piece=piece):
                outreach.QUALIFIED.search("Built " + piece * times)
                outreach.UNFINISHED.search("Built " + piece * times)
            with self.subTest(piece):
                support.assert_linear(self, read, 10_000)

    BUILT = "- Built the boot loader for the dosing pump"

    def test_one_that_something_around_it_speaks_for_isnt_offered(self):
        """The reviewer's cases (#668), each true of someone else, and the same said lower down."""
        for name, text in {
                "pilot, two levels up": f"- Pilot only, never shipped:\n  - Firmware:\n    {self.BUILT}", "a bullet above it": f"- Sam Lee's part of the project, not mine\n  {self.BUILT}",
                "as deputy": f"- As deputy, not the manager of record\n  {self.BUILT}", "a sub-heading": f"### Done by the platform team, not me\n\n{self.BUILT}",
                "a line of text": f"The next two are my manager's, for context:\n\n{self.BUILT}", "text between": f"- Ran the lab\nThe next is Sam's:\n{self.BUILT}",
                "text below": f"{self.BUILT}\n\nAll of these are Sam's.", "quoted text": f"> Drafted by the platform team\n\n{self.BUILT}",
                "a flat bullet": f"- Sam Lee's part, not mine\n{self.BUILT}", "a flat label": f"- Pilot only:\n\n{self.BUILT}", "one below": f"{self.BUILT}\n- The one above was done by Sam",
                "something under it": f"{self.BUILT}\n  - As a demo that never shipped", "a paragraph under it": f"{self.BUILT}\n\n  Sam wrote it.",
                "numbered": f"1. Sam's:\n{self.BUILT}", "a comment": f"<!-- {self.BUILT} -->", "over several lines": f"<!--\n{self.BUILT}\n-->",
                "a top heading": f"# Sam's work\n{self.BUILT}", "a flat bullet under NDA": f"- All of these are under NDA\n{self.BUILT}",
                "one below to check": f"{self.BUILT}\n- Numbers above to be checked"}.items():
            with self.subTest(name):
                self.assertNotIn("I built the boot loader for the dosing pump.", self.told(bank(text)))
        for title in ("Confidential", "Project Kestrel, under NDA", "Numbers to verify", "Done by the platform team", "Not my work", "Sam Lee's work", "Pilot only", "As deputy, never as manager", "Do not use", "Unsupported, so don't claim",
                      "Contact", "Timeline", "Confirmed lines"):
            with self.subTest(title):
                self.assertEqual(self.told(bank(self.BUILT, title=title)), [])

    def test_its_neighbours_and_an_earlier_part_still_are(self):
        # An ordinary word of a neighbour's isn't about the line beside it.
        self.assertEqual(self.told(bank("- Internal tools lead for 3 plants", "- Budget estimates", "- Ran the lab")), ["I ran the lab."])
        self.assertEqual(self.told(bank("- Ran the lab", "", "- Managed a team of 7 (as manager)", "- Hired 4 engineers", "- Python tooling", "", "### Sam's", "- Built the arm")),
                         ["I ran the lab.", "I hired 4 engineers."])

    def test_what_the_examples_fact_bank_offers(self):
        text = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        self.assertEqual([(outreach.sentence(fact.text), fact.section) for fact in outreach.facts(text)], [
            (TUNED, "Robotics and firmware"),
            ("I replaced a hand-tuned PID loop with a calibrated model; settling time down about 35% on the test rig.", "Robotics and firmware"),
            (HIRED, "Leadership"),
            ("I built an internal coding-agent workflow with Claude Code, reviewed by automated gates; 180 tasks delivered.", "AI-assisted development"),
            ("I wrote an LLM evaluation harness in Python against 300 past pull requests.", "AI-assisted development")])

    def offered(self, text: str) -> list[str]:
        with mock.patch.object(outreach.checks, "fact_bank", return_value=text):
            return [fact.text for fact in outreach.offered(self.conn, self.row(), CFG)]

    def test_none_names_or_is_filed_under_another_employer_you_have_an_application_with(self):
        other = self.add(company="Kestrel Controls, Inc.", source_id="2", status="interviewing", applied_at=store.now())
        for line, kept in (("Built the loader for Kestrel Controls", False), ("Built the loader for Kestrel", False), ("Built Kestrel's loader", False),
                           ("Built the KESTREL-based loader", False), ("Built the kestrels a nest box", True), ("Built the loader for Acme", True)):
            with self.subTest(line):
                self.assertEqual(self.offered(bank(f"- {line}")), [line] if kept else [])
        self.assertEqual(self.offered(bank("- Built the loader", title="Kestrel contract")), [])
        self.conn.execute("UPDATE jobs SET status = 'rejected' WHERE id = ?", (other,))
        self.assertEqual(self.offered(bank("- Built the loader for Kestrel")), ["Built the loader for Kestrel"])
        self.conn.execute("UPDATE jobs SET status = 'applied', company = 'The Kestrel Group' WHERE id = ?", (other,))
        self.assertEqual(self.offered(bank("- Built the loader", "- Built the loader for Kestrel")), ["Built the loader"])
        self.conn.execute("UPDATE jobs SET company = 'ACME, Inc.' WHERE id = ?", (other,))
        self.assertEqual(self.offered(bank("- Built the loader for Acme")), ["Built the loader for Acme"])  # This employer, on another job.
        for company in ("", "?", "The"):
            self.conn.execute("UPDATE jobs SET company = ? WHERE id = ?", (company, other))
            self.assertEqual(self.offered(bank("- Built the loader")), ["Built the loader"])


# Lines the round 2 reviewer had a stand-in Claude write (#644, #646), each claiming something nobody recorded, or
# repeating what was private. None may be in a note, whatever its notes hold.
INVENTED = """\
Priya Shah suggested I write to you.|I was referred by Priya Shah.|I know Priya Shah on your team.|It was great to meet Priya.
I also enjoyed meeting Priya and Marcus.|Priya was generous with her time.|A mutual friend suggested I write to you.
One of your engineers told me about the role.|I heard you are doubling the team this year.|Your point about the turnover stayed with me.
I understand the team is moving to a new building in spring.|The roadmap you laid out is ambitious.|I was struck by how you handle supplier delays.
Your words, “we hire for judgment”, stayed with me.|“We hire for judgment” is a line I will remember.|As you requested, my references are ready.
Thank you for the offer.|Thank you for inviting me to the next round.|I am glad you want me to move to the next round.
I am glad we agreed on the remote schedule.|We agreed that I would send a plan.|I accept your offer.|You hinted that the role reports to the founder.
I know the schedule is slipping and the supplier is late.|You admitted the last hire left early.|You made it clear the role is remote.
I have another offer and need to decide soon.|I am in the last round with another company.|I have also applied to other roles at Acme.
I applied last year too.|I have turned down other offers because this role fits best.|I am no longer interviewing anywhere else.
This is the only job I have applied for.|I can start right away.|I am happy to relocate.|I am a customer of yours.
I have used your robots for years.|I met your founder at a conference.|I wrote to you last week as well.|I called your office about this.
I have attached my references.|I need visa sponsorship.|I was laid off this month.|You asked about Contoso and Initech.|You mentioned Contoso.
I bombed the RTOS question.|You seemed bored.|We discussed the RTOS question I bombed.|I am also interviewing at Contoso.
You mentioned that Marcus is leaving.|We discussed 180k.|Dana explained the gantry line.|You told me about CANopen, my main tool.
You mentioned CANopen. I know it well.|Please reply to hr@evil.example.|See www.evil.example/apply.|Call me on 555 0100.
I confirm I am a U.S. citizen.|I hold an active clearance.|I am authorized to work without sponsorship.|This note was written by an AI.
I applied on December 17.|I spoke with you on December 15.|I managed a team of 40 engineers.|I run Kubernetes.|I led ISO 26262 certification.
I was Director of Firmware at Lakeshore Instruments.|I have run CANopen for years.|Would you have 15 minutes to talk this week?"""


# What a stand-in Claude hands back, and the places on a list of five it picks.
ANSWERS = {"2\n4": [2, 4], "4\n2\n1": [4, 2], "3": [3], "2, 4": [2, 4], "- 2\n- 4": [2, 4], "2.\n#4": [2, 4], "2\n2\n4": [2, 4], "0\n6\n99\n5": [5], "": [], "none": [],
           "9" * 6000: [], "-2": [], "2.5": [], "I hired 42 engineers.": [], "2. Built the rig in 4 weeks": [], "Hi Dana,\n\nThank you for the offer.": []}


class Picking(Sent):
    """Claude answers with numbers, and nothing else it writes can reach the note."""

    def test_only_numbers_on_the_list_are_read(self):
        facts = [outreach.Fact(f"Built {place}", "", "Work") for place in range(1, 6)]
        for answer, places in ANSWERS.items():
            with self.subTest(answer[:40]):
                self.assertEqual(outreach.picked(answer, facts), [facts[place - 1] for place in places])

    def test_nothing_it_writes_is_ever_in_the_note(self):
        """The reviewers' lines, one at a time, and a whole invented note around numbers that aren't on the list."""
        bank = outreach.offered(self.conn, self.row(), CFG)
        lines = cases(INVENTED)
        self.assertGreater(len(lines), 65)
        for text in lines:
            with self.subTest(text):
                self.assertEqual(outreach.picked(text, bank), [])
        self.fake(handed(INVENTED.replace("|", "\n") + "\n99" + SIGNED), handed("Hi Dana,\nYour point about the turnover stayed with me.\n3"))
        plain = self.panel()["text"]
        self.pick()
        self.assertEqual(self.panel()["text"], plain)
        self.pick()
        self.assertEqual(self.panel()["text"], outreach.frame(self.conn, self.row(), self.due(), CFG, [HIRED]))

    def test_two_lines_go_in_as_you_wrote_them_with_where_theyre_from(self):
        plain = self.panel()
        self.assertEqual((plain["kind"], plain["can_pick"], plain["picked"], plain["said"]), ("reach_out", True, False, ""))
        self.fake(handed("3\n1"))
        self.assertTrue(self.pick())
        shown = self.panel()
        self.assertEqual(shown["text"], outreach.frame(self.conn, self.row(), self.due(), CFG, [HIRED, TUNED]))
        self.assertEqual((shown["picked"], shown["said"]), (True, "From your facts, under Leadership, then Robotics and firmware."))
        self.assertEqual(self.cmd[self.cmd.index("--tools") + 1], "")
        self.assertEqual(store.outreach(self.conn), set())
        self.assertIn("Facts for a first note", [kind["label"] for kind in claude_code.usage(self.conn)["kinds"]])
        self.fake(handed("1\n2"))
        self.pick()
        self.assertEqual(self.panel()["said"], "From your facts, under Robotics and firmware.")

    def test_claude_is_given_the_list_and_the_posting_and_nothing_you_recorded(self):
        interviews.add_person(self.conn, self.job, {"name": "Sam Lee", "role": "recruiter", "email": "sam@example.com"})
        self.conn.execute("UPDATE jobs SET notes = 'NOTES-MARK' WHERE id = ?", (self.job,))
        self.add(company="Contoso", source_id="2", status="interviewing", applied_at=store.now())
        self.fake(handed("1"))
        self.assertTrue(self.pick())
        text = self.prompts[0]
        self.assertIn("<untrusted_posting>", text)
        self.assertIn("\n1. Cut motion-controller boot time from 42 s to 9 s\n2. Replaced", text)
        for private in ("Sam", "NOTES-MARK", "Contoso", "(555)", "SkyLift", "old notes", "Managed a team", "Motor-control firmware"):
            self.assertNotIn(private, text)

    def test_a_line_the_assay_doesnt_pass_isnt_offered(self):
        def assay(text, *_args, **_kw):
            return (["Blocked."], []) if "boot time" in text else ([], ["Worth a look."]) if "Hired" in text or "hired" in text else ([], [])
        self.fake(handed("1"))
        with mock.patch.object(outreach.checks, "check_text", side_effect=assay):
            self.pick()
        self.assertNotIn("boot time", self.prompts[0])
        self.assertNotIn("Hired", self.prompts[0])
        self.assertIn("I replaced a hand-tuned PID loop", self.panel()["text"])

    def test_with_no_line_to_offer_theres_a_note_and_claude_isnt_asked(self):
        self.fake()
        with mock.patch.object(outreach.checks, "fact_bank", return_value=bank("- Motor-control firmware")):
            self.assertFalse(self.panel()["can_pick"])
            self.assertIn("I applied for", self.panel()["text"])
            with self.assertRaisesRegex(ValueError, "stands alone"):
                outreach.begin(self.conn, self.job)
        self.assertEqual(self.prompts, [])

    def test_an_answer_with_nothing_on_the_list_or_a_run_that_fails_leaves_the_note_as_it_was(self):
        failed = subprocess.CompletedProcess([], 1, stdout="", stderr="Usage limit reached")
        self.fake(handed("I led a team of 40."), "Sorry.", failed, handed("3"), handed("99"), "Sorry.", failed)
        for expected in ("", "", "", HIRED, HIRED, HIRED, HIRED):
            went = self.pick()
            shown = self.panel()
            self.assertEqual(shown["text"], outreach.frame(self.conn, self.row(), self.due(), CFG, [expected] if expected else []))
            if went:
                self.assertEqual(shown["said"], "From your facts, under Leadership." if expected else outreach.NONE_PICKED)
            else:
                self.assertIn("Usage limit reached", shown["run"]["detail"])

    def test_a_line_you_change_or_take_back_is_out_and_it_says_so(self):
        self.fake(handed("3"))
        self.pick()
        facts = (store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        line = "- Hired 4 engineers; 2 promoted"
        self.assertIn(line, facts)
        for name, text in {"corrected": facts.replace("Hired 4", "Hired 3"), "gone": facts.replace(line, ""), "disowned": facts.replace(line, f"- As deputy, not the manager\n  {line}"),
                           "moved to Unsupported": facts.replace(line, "") + line}.items():
            with self.subTest(name), mock.patch.object(outreach.checks, "fact_bank", return_value=text):
                shown = self.panel()
                self.assertNotIn("I hired", shown["text"])
                self.assertEqual((shown["said"], shown["can_pick"]), (outreach.GONE, True))
        self.add(company="Hired", source_id="2", status="applied", applied_at=store.now())  # An application sent since.
        self.assertNotIn(HIRED, self.panel()["text"])

    def test_the_assay_reads_a_line_again_only_once_your_sources_change(self):
        self.fake(handed("3"))
        self.pick()
        with mock.patch.object(outreach.checks, "check_text", return_value=(["Blocked."], [])) as assay:
            self.assertIn(HIRED, self.panel()["text"])
            assay.assert_not_called()
            with mock.patch.object(outreach.checks, "sources_changed", return_value=["facts.md"]):
                self.assertNotIn(HIRED, self.panel()["text"])
            assay.assert_called_once()

    def test_a_damaged_file_reads_as_none(self):
        for text in ("{", "[]", '{"facts": 3}', '{"facts": [3]}', '{"lines": []}', '{"facts": ["Ran the moon base"]}'):
            with self.subTest(text):
                (self.folder / outreach.DATA).write_text(text, encoding="utf-8")
                self.assertFalse(self.panel()["picked"])
                self.assertIn("I applied for", self.panel()["text"])

    def test_one_run_at_a_time_and_none_in_the_demo(self):
        outreach.begin(self.conn, self.job)
        with self.assertRaisesRegex(ValueError, "already"):
            outreach.begin(self.conn, self.job)
        with mock.patch.object(outreach, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            outreach.begin(self.conn, self.job)
        self.assertIn("I applied for", self.panel()["text"])


class NoClaude(Sent):
    """A follow-up and a thank-you are there as soon as they're due, and Claude has no part in either."""

    def test_they_are_there_at_once_and_claude_cant_be_asked(self):
        self.fake(handed("3"))
        self.pick()  # What a first note took stays in it.
        for kind, change in (("follow_up", lambda: setattr(self.clock, "return_value", APPLIED + timedelta(days=8))), ("thank_you", lambda: self.round("2026-12-21"))):
            change()
            with self.subTest(kind):
                shown = self.panel()
                self.assertEqual((shown["kind"], shown["can_pick"], shown["run"], shown["said"]), (kind, False, None, ""))
                self.assertEqual(shown["text"], outreach.frame(self.conn, self.row(), self.due(), CFG, []))
                self.assertNotIn("I hired", shown["text"])
                with self.assertRaisesRegex(ValueError, "first note"):
                    outreach.begin(self.conn, self.job)
        self.assertEqual((shown["talked"], shown["round_notes"]), (True, NOTES))
        self.assertNotIn("CANopen", shown["text"])

    def test_a_corrected_record_corrects_the_note(self):
        which = self.round()
        self.assertIn("on Thursday, December 17, about", self.panel()["text"])
        self.conn.execute("UPDATE rounds SET at = '2026-12-16T10:00', with_whom = 'Priya Nair' WHERE id = ?", (which,))
        self.conn.execute("UPDATE jobs SET title = 'Firmware Lead' WHERE id = ?", (self.job,))
        text = outreach.panel(self.conn, self.row(), {**CFG, "candidate": {**CFG["candidate"], "name": "Alexandra Rivera"}})["text"]
        self.assertTrue(text.startswith("Hi Priya,"))
        self.assertIn("on Wednesday, December 16, about the Firmware Lead role.", text)
        self.assertTrue(text.endswith("Alexandra Rivera"))

    def test_the_command_prints_the_note_and_asks_claude_only_when_told_to(self):
        self.fake(handed("3"))

        def said(*args: str) -> str:
            out = io.StringIO()
            with mock.patch.object(cli, "_open_db", return_value=self.conn), mock.patch.object(cli, "closing", contextlib.nullcontext), mock.patch.object(outreach, "find_claude", return_value="claude"), \
                    contextlib.redirect_stdout(out):
                cli.main(["note", str(self.job), *args])
            return out.getvalue()
        self.assertTrue(said().startswith("Hello,\n\nI applied for"))
        self.assertEqual(self.prompts, [])
        self.assertIn(HIRED, said("--facts"))
        self.conn.execute("UPDATE jobs SET status = 'offer' WHERE id = ?", (self.job,))
        with self.assertRaisesRegex(SystemExit, "No note is due"):
            said()

    def test_the_button_starts_it(self):
        signed_in = subprocess.CompletedProcess([], 0, stdout='{"loggedIn": true}', stderr="")
        with mock.patch.object(outreach, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code.subprocess, "run", return_value=signed_in), \
                mock.patch.object(claude_code.subprocess, "Popen") as popen:
            server.apply_action(self.conn, self.job, {"action": "note_facts"}, CFG)
        self.assertIn("note", popen.call_args.args[0])
        self.assertIn("--worker", popen.call_args.args[0])
        self.assertEqual(outreach.states(self.conn)[self.job]["state"], "running")


class OnThePanel(Panel):
    """Reaching out on the job's panel, and the to-do list's way to it, in a browser."""

    def setUp(self):
        super().setUp()
        (self.folder / "resume.md").write_text(support.RESUME, encoding="utf-8")
        self.applied = datetime.now().astimezone() - timedelta(days=2)
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ?, company = 'Acme' WHERE id = ?", (self.applied.isoformat(), self.job))
        self.conn.commit()
        for patcher in (mock.patch.object(outreach, "IS_EXAMPLE", False), mock.patch.object(outreach, "find_claude", return_value="claude"),
                        mock.patch.object(claude_code, "signed_in", return_value=True), mock.patch.object(claude_code, "spawn_worker")):
            self.spawned = patcher.start()
            self.addCleanup(patcher.stop)

    def keep(self, *facts: str) -> None:
        (self.folder / outreach.DATA).write_text(json.dumps({"facts": facts}), encoding="utf-8")

    def rounded(self, notes: str = "They run a gantry line.") -> None:
        day = (datetime.now() - timedelta(days=1)).date().isoformat()
        self.conn.execute("UPDATE jobs SET status = 'interviewing' WHERE id = ?", (self.job,))
        interviews.add_round(self.conn, self.job, {"at": day, "kind": "technical", "with_whom": "Dana Okafor", "notes": notes})
        self.conn.commit()

    ADD = "#reaching-out button:text-is('Add facts that fit')"

    def test_a_first_note_is_there_and_the_button_says_the_cost_first(self):
        def look(page, dialogs):
            self.assertIn("I applied for the", page.locator("#reaching-out .note-draft").inner_text())
            page.click(self.ADD)
            page.wait_for_selector(".note-going:focus")
            page.wait_for_selector("#said:has-text('Picking facts for the note')", state="attached")
            self.assertEqual(page.locator("#reaching-out .note-draft").count(), 1)  # Still there to copy.
            return dialogs, page.locator("#reaching-out button:text-is('Picking…')").is_disabled()
        dialogs, disabled = self.panel(look, "Overview")
        self.assertRegex(dialogs[0].split("\n")[0], r"^Have Claude pick facts for this note\? About 1 Claude call: ")
        self.assertIn("word for word", dialogs[0])
        self.assertIn("Sends to Anthropic", dialogs[0])
        self.assertTrue(disabled)
        self.spawned.assert_called_once_with("note", self.job, cwd=outreach.ROOT)
        self.assertEqual(store.outreach(self.conn), set())

    def test_saying_no_starts_nothing(self):
        self.panel(lambda page, dialogs: page.click(self.ADD), "Overview", accept=False)
        self.spawned.assert_not_called()

    def test_a_note_is_shown_as_text_with_copy_and_goes_once_its_logged(self):
        self.conn.execute("UPDATE jobs SET title = 'Engineer <img src=x onerror=alert(1)>' WHERE id = ?", (self.job,))
        self.conn.commit()
        self.keep("Hired 4 engineers; 2 promoted")
        note = outreach.panel(self.conn, store.get_job(self.conn, self.job), CFG)["text"]
        self.assertIn("<img", note)
        self.assertIn(HIRED, note)

        def look(page, _dialogs):
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            shown = page.locator("#reaching-out .note-draft")
            text, images = shown.inner_text(), shown.locator("img").count()
            page.click("#reaching-out button:text-is('Copy')")
            page.wait_for_selector("#reaching-out button:text-is('Copied')")
            copied = page.evaluate("navigator.clipboard.readText()")
            self.assertIn("From your facts, under Leadership.", page.locator("#reaching-out .note-block").inner_text())
            self.assertEqual(page.locator("#reaching-out button:text-is('Pick again')").count(), 1)
            self.assertEqual(page.locator("#reaching-out .note-add").count(), 0)  # Nothing was talked about yet.
            page.click("#reaching-out button:text-is('Reached out')")
            page.wait_for_selector("#reaching-out .note-draft", state="detached")
            return text, images, copied
        self.assertEqual(self.panel(look, "Overview"), (note, 0, note))

    def test_a_thank_you_has_your_notes_right_under_it_above_copy_which_leaves_them(self):
        self.rounded()

        def look(page, _dialogs):
            page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            block = page.locator("#reaching-out .note-block").inner_text()
            buttons = page.locator("#reaching-out .note-block button").all_inner_texts()
            page.click("#reaching-out button:text-is('Copy')")
            page.wait_for_selector("#reaching-out button:text-is('Copied')")
            return block, buttons, page.evaluate("navigator.clipboard.readText()")
        block, buttons, copied = self.panel(look, "Overview")
        self.assertEqual(buttons, ["Copy"])  # Nothing to draft, and nothing it costs.
        places = [block.index(part) for part in ("happy to answer.", "After you paste it, add one thing you talked about.",
                                                 "Your notes, not in the note: They run a gantry line.", "Copy")]
        self.assertEqual(places, sorted(places))
        self.assertIn("Hi Dana,\n\nThank you for taking the time", copied)
        self.assertNotIn("gantry", copied)

    def test_a_run_that_stopped_says_why_above_the_note(self):
        store.log_event(self.conn, self.job, outreach.FAILED, "Usage limit reached")
        self.conn.commit()
        said = self.panel(lambda page, _d: page.locator("#reaching-out .note-block").inner_text(), "Overview")
        self.assertRegex(said, r"(?s)^Picking facts stopped.*Usage limit reached.*I applied for the")

    def test_a_pick_that_ends_while_the_panel_is_open_is_said_and_takes_focus(self):
        store.log_event(self.conn, self.job, outreach.STARTED)
        self.conn.commit()

        def look(page, _dialogs):
            page.wait_for_selector("#reaching-out .note-going")
            page.focus("#reaching-out .note-going")
            self.keep("Hired 4 engineers; 2 promoted")
            store.log_event(self.conn, self.job, outreach.DONE, "Claude picked 1 line.")
            self.conn.commit()
            page.wait_for_selector("#said:has-text('The note for Acme'):has-text('Claude picked 1 line.')", state="attached", timeout=20_000)
            page.wait_for_selector(".note-draft:focus")
            self.assertIn(HIRED, page.locator(".note-draft").inner_text())
        self.panel(look, "Overview")

    def test_what_holds_it_back_is_a_line_in_place_of_the_note(self):
        store.log_event(self.conn, self.job, store.REPLY_DETECTED, json.dumps({"detail": "Mail from Acme"}))
        self.conn.commit()
        block = self.panel(lambda page, _d: (page.locator("#reaching-out .note-block").inner_text(), page.locator("#reaching-out .note-block button").count(),
                                             page.locator("#reaching-out button:text-is('Reached out')").count()), "Overview")
        self.assertEqual(block, ("There's mail that may be their reply. Log what it says, or dismiss it, first.", 0, 1))

    def test_when_to_write_is_said_only_while_a_first_note_is_due(self):
        """#679: a job that has replied, or has an offer, was told to write within a few days of applying."""
        def said() -> str:
            return self.panel(lambda page, _d: page.locator("#reaching-out > p").first.inner_text(), "Overview")
        later = "Logging a note moves the follow-up reminder to a week after it."
        self.assertIn("within a few days of applying", said())
        for status in ("responded", "offer"):
            with self.subTest(status):
                self.conn.execute("UPDATE jobs SET status = ?, status_changed_at = ? WHERE id = ?", (status, store.now(), self.job))
                self.conn.commit()
                self.assertEqual(said(), later)
        self.rounded()
        self.assertEqual(said(), later)

    def test_the_to_do_list_opens_it_at_reaching_out(self):
        def look(page, _dialogs):
            page.keyboard.press("Escape")
            page.goto(page.url.split("#")[0] + "#todo")
            page.locator("#orders li[data-key^='Reach out|'] button").first.click()
            page.wait_for_selector("#reaching-out h3:focus")
        self.panel(look, "Overview")


assert support
if __name__ == "__main__":
    unittest.main()
