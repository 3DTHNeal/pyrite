"""A stretch names its gap and the honest material for it (#579). The judging run Pyrite already makes says, for a
stretch, what the posting asks for that the fact bank doesn't hold, which lines under "Unsupported" that touches, the
fact-bank lines closest to it and whether it's worth the try. Nothing of it is shown on trust: a quoted line must be in
facts.md word for word, an Unsupported line must be one, and Claude's own sentences pass what a draft is held to
or aren't shown. Why it ranks here marks a keyword you listed that the fact bank doesn't hold, and the Score's
arithmetic stays as it was."""
import argparse
import contextlib
import io
import json
import time
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import checks, cli, daily, demo, pipeline, server, store, stretch
from pyrite import score as scoring

POSTING = ("Staff Safety Firmware Engineer. Lead functional safety work under ISO 26262 on our motor drives. "
           "Firmware in C++, hardware-in-the-loop testing, a digital twin of the drive.")
HIL = "Hardware-in-the-loop bench with 212 automated tests, run on every merge"
UNSUPPORTED = "Safety certification, including ISO 26262"
GAP = "The record has no ISO 26262 safety certification work, which this posting asks you to lead."
WORTH = "Worth one try only if the drive work appeals, since the safety work is the core of it."


@contextlib.contextmanager
def rewritten(name, was, now):
    """A profile file with some of its words changed, for as long as this lasts."""
    path = store.ROOT / "profile" / name
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(was, now), encoding="utf-8")
    try:
        yield
    finally:
        path.write_text(text, encoding="utf-8")


def advised(**kw):
    return {"gap": GAP, "unsupported": [UNSUPPORTED], "lead_with": [HIL], "worth": WORTH, **kw}


class Stretch(Base):
    def stretch_job(self, advice=None, **kw):
        fields = {"title": "Staff Safety Firmware Engineer", "status": "shortlisted", "fit": "stretch",
                  "fit_reason": "One big gap: safety work.", "description": POSTING,
                  "fit_advice": json.dumps(advised() if advice is None else advice), **kw}
        job = self.add(**fields)
        self.conn.commit()
        return job

    def shown(self, job, cfg=CFG):
        return server.job_detail(self.conn, job, cfg)


class Judging(Stretch):
    """The judging run's reply carries the advice for a stretch, and it's kept with the verdict."""

    REPLY = json.dumps({"fit": "stretch", "reason": "One big gap: safety work.", **advised()})

    def judge(self, reply):
        job = self.add(source_id="fresh", title="Staff Safety Firmware Engineer", description=POSTING)
        self.conn.commit()
        with mock.patch.object(daily, "_ask", return_value=reply):
            daily.judge(self.conn, job, "claude", time.monotonic() + 60)
        return store.get_job(self.conn, job)

    def test_a_stretch_keeps_what_the_judging_run_said_of_its_gap(self):
        row = self.judge(self.REPLY)
        self.assertEqual((row["fit"], row["fit_reason"]), ("stretch", "One big gap: safety work."))
        kept = json.loads(row["fit_advice"])
        self.assertEqual(kept, advised())

    def test_the_verdict_still_reads_as_before(self):
        self.assertEqual(daily.parse_verdict(self.REPLY), ("stretch", "One big gap: safety work."))

    def test_another_fit_keeps_none(self):
        row = self.judge(json.dumps({"fit": "good", "reason": "Firmware work.", **advised()}))
        self.assertEqual((row["fit"], row["fit_advice"] or ""), ("good", ""))

    def test_a_stretch_with_no_advice_still_counts(self):
        row = self.judge('{"fit": "stretch", "reason": "One big gap."}')
        self.assertEqual((row["fit"], row["fit_advice"] or ""), ("stretch", ""))

    def test_odd_shapes_are_left_out_and_long_text_is_cut(self):
        advice = stretch.from_reply({"gap": "x " * 2000, "unsupported": "not a list", "lead_with": [HIL, 7, None, "", HIL],
                                     "worth": ["not text"]})
        self.assertLessEqual(len(advice["gap"]), stretch.TEXT_LIMIT + 1)
        self.assertEqual((advice["unsupported"], advice["lead_with"], advice["worth"]), ([], [HIL], ""))
        self.assertIsNone(stretch.from_reply({"gap": "", "lead_with": []}))
        # Control characters and line breaks are spacing: a posting can't lay out the page through the reply.
        self.assertEqual(stretch.from_reply({"gap": "A\x00gap\nhere."})["gap"], "A gap here.")

    def test_judging_again_replaces_it_and_a_fit_by_hand_clears_it(self):
        job = self.stretch_job()
        pipeline.apply_triage(self.conn, job, "good", "Fine after all.")
        self.assertEqual(store.get_job(self.conn, job)["fit_advice"] or "", "")

    def test_the_judge_is_asked_for_it_in_the_answer(self):
        prompt = daily.TRIAGE_INSTRUCTIONS.read_text(encoding="utf-8")
        answer = prompt[prompt.index("## Answer"):]
        for said in ('"gap"', '"unsupported"', '"lead_with"', '"worth"', "word for word", "Unsupported", "denies"):
            self.assertIn(said, answer)


class Reason(Base):
    """The reason of any verdict, held to the fact bank as it is now wherever it's shown or repeated (#873)."""
    LIE = "Your eight years running Kubernetes on AWS and your ISO 26262 certification are what they ask for."
    TRUE = "Solid firmware match, though the posting requires safety certification experience."

    def judged(self, fit="strong", reason=LIE, **kw):
        job = self.add(source_id=kw.pop("source_id", "judged"), title="Safety Firmware Engineer", description=POSTING, **kw)
        pipeline.apply_triage(self.conn, job, fit, reason)
        self.conn.commit()
        return job

    def state(self, job):
        return next(each for each in server.build_state(self.conn, CFG)["jobs"] if each["id"] == job)

    def printed(self, job, *flags):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "_as_json", return_value=bool(flags)):
            cli.cmd_job.__wrapped__(argparse.Namespace(id=job, json=bool(flags)), self.conn)
        return out.getvalue()

    def test_one_that_fails_is_held_back_and_the_verdict_stays(self):
        job = self.judged()
        for shown in (self.state(job), server.job_detail(self.conn, job, CFG)):
            self.assertEqual((shown["fit"], shown["fit_reason"]), ("strong", stretch.REASON_HELD))
        self.assertEqual(stretch.REASON_HELD, "Claude's reason was held back: it says something your facts don't.")
        # What Claude wrote is kept as it was.
        self.assertEqual(store.get_job(self.conn, job)["fit_reason"], self.LIE)

    def test_nothing_the_page_or_the_command_line_says_repeats_it(self):
        shortlisted, skipped = self.judged(score=20), self.judged("skip", source_id="skipped")
        ready = self.judged(source_id="ready", company="Quillmesh")
        self.conn.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (ready,))
        self.conn.commit()
        said = [json.dumps(server.build_state(self.conn, CFG))]
        for job in (shortlisted, skipped, ready):
            said += [json.dumps(server.job_detail(self.conn, job, CFG)), self.printed(job), self.printed(job, "--json")]
        for text in said:
            self.assertNotIn("26262 certification", text)
            self.assertIn("reason was held back", text)
        self.assertEqual(self.state(skipped)["closing_note"], f"Triage: {stretch.REASON_HELD}")
        lines = [event["detail"] for event in server.job_detail(self.conn, shortlisted, CFG)["events"]]
        self.assertIn(f"Triage strong: {stretch.REASON_HELD}", lines)

    def test_the_field_report_doesnt_repeat_it(self):
        job = self.judged()
        self.conn.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (job,))
        self.conn.commit()
        with mock.patch.object(daily.recheck, "before_a_run"):
            report = daily.run(self.conn, CFG, claude="claude")
        self.assertIn(f"first. {stretch.REASON_HELD}", report.replace(", a draft from an earlier run that is still waiting", ""))
        self.assertNotIn("26262", report)

    def test_a_report_from_before_reasons_were_checked_is_held_to_it_too(self):
        job = self.judged()
        text = f"Send Acme first. {self.LIE}"
        daily.save_briefing(self.conn, text, {}, job, failed={"line": "The run failed.", "detail": text})
        briefing = server.build_state(self.conn, CFG)["briefing"]
        self.assertEqual(briefing["body"], f"Send Acme first. {stretch.REASON_HELD}")
        self.assertNotIn("26262", json.dumps(briefing))

    def test_what_a_reason_may_say(self):
        cases = {
            self.TRUE: True,
            "The record has no ISO 26262 work, which the posting asks for.": True,
            "A backend role in Go and Kubernetes, neither of which is in your record.": True,
            "Your 212 automated tests are what they ask for.": True,
            "Half of the job is firmware, 22 miles from home, though it has been up for 120 days.": True,
            self.LIE: False,
            "You led safety certification on two drives.": False,
            "You managed 45 engineers, which is what they want.": False,  # A number from nowhere.
            "The posting wants what the Bluebird team built.": False,  # Under Do not use, though it's the posting's clause.
            "See https://example.com for why.": False,
            "# You led safety certification on two drives.": False,
        }
        for number, (reason, shown) in enumerate(cases.items()):
            with self.subTest(reason):
                job = self.judged(reason=reason, source_id=str(number))
                self.assertEqual(self.state(job)["fit_reason"], reason if shown else stretch.REASON_HELD)

    def test_a_line_under_unsupported_counts_with_no_pattern_for_it(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "unsupported": []}}
        job = self.judged(reason="You led safety certification on two drives.")
        self.assertEqual(stretch.Reasons(cfg).of(store.get_job(self.conn, job)), stretch.REASON_HELD)

    def test_a_note_of_your_own_is_left_alone(self):
        job = self.judged(reason=self.TRUE)
        store.set_status(self.conn, job, "passed", "I'd need ISO 26262 certification.")
        self.conn.commit()
        self.assertEqual(self.state(job)["closing_note"], "I'd need ISO 26262 certification.")

    def test_its_held_to_the_fact_bank_as_it_is_now(self):
        job = self.judged(reason="You cut boot time from 42 s to 9 s.")
        self.assertNotEqual(self.state(job)["fit_reason"], stretch.REASON_HELD)
        with rewritten("facts.md", "from 42 s", "a lot, from a minute"), rewritten("resume.md", "from 42 s", "a lot, from a minute"):
            self.assertEqual(self.state(job)["fit_reason"], stretch.REASON_HELD)
        self.assertNotEqual(self.state(job)["fit_reason"], stretch.REASON_HELD)

    def test_a_source_that_cant_be_read_vouches_for_nothing(self):
        job = store.get_job(self.conn, self.judged(reason=self.TRUE))
        with mock.patch.object(checks, "_read_sources", side_effect=store.UnreadableFile("facts.md can't be read")):
            self.assertEqual(stretch.Reasons(CFG).of(job), stretch.REASON_HELD)

    def test_the_next_look_at_the_page_checks_nothing_again(self):
        for number in range(3):
            self.judged(source_id=str(number), reason=f"{self.TRUE}{' Yes.' * number}")
        self.state(1)
        with mock.patch.object(stretch.Reasons, "_passes", side_effect=AssertionError("checked again")):
            self.state(1)
            # Nor does a line added to the fact bank, but for a reason with a number in it that the rules alone don't clear.
            with rewritten("facts.md", "- Hired 4 engineers", "- Read 3 datasheets\n- Hired 4 engineers"):
                self.state(1)


class Checked(Stretch):
    """What's shown is held to the fact bank as it is now."""

    def test_a_stretch_whose_gap_is_on_the_unsupported_list(self):
        shown = self.shown(self.stretch_job())["stretch_advice"]
        self.assertEqual(shown["gap"], GAP)
        self.assertEqual(shown["unsupported"], [UNSUPPORTED])
        self.assertEqual(shown["lead_with"], [HIL])
        self.assertEqual(shown["worth"], WORTH)
        self.assertFalse(shown["held_back"])

    def test_a_quote_must_be_a_whole_line_of_the_fact_bank_as_written(self):
        quotes = [HIL, "Built a safety case for ISO 26262 drives",  # Not in it.
                  "Hardware-in-the-loop bench with 212 automated tests",  # Cut short.
                  HIL.replace("212", "312"),  # Changed.
                  "Internal names: Bluebird, Falconer, the Hive",  # Under Do not use.
                  UNSUPPORTED,  # Under Unsupported, never material to lead with.
                  "Madison, WI"]  # Contact.
        shown = self.shown(self.stretch_job(advised(lead_with=quotes)))["stretch_advice"]
        self.assertEqual(shown["lead_with"], [HIL])

    def test_a_quote_may_drop_its_bullet_id_bold_and_full_stop(self):
        facts = store.ROOT / "profile" / "facts.md"
        was = facts.read_text(encoding="utf-8")
        self.addCleanup(facts.write_text, was, encoding="utf-8")
        facts.write_text(was.replace(f"- {HIL}", f"- **{HIL}.** {{#hil-bench}}"), encoding="utf-8")
        shown = self.shown(self.stretch_job(advised(lead_with=[f"- {HIL}", f"{HIL}."])))["stretch_advice"]
        self.assertEqual(shown["lead_with"], [f"{HIL}."])

    def test_a_confirmed_line_is_no_material(self):
        facts = store.ROOT / "profile" / "facts.md"
        was = facts.read_text(encoding="utf-8")
        self.addCleanup(facts.write_text, was, encoding="utf-8")
        facts.write_text(was + "\n## Confirmed lines\n- Safety lead for a drive family\n", encoding="utf-8")
        shown = self.shown(self.stretch_job(advised(lead_with=["Safety lead for a drive family", HIL])))["stretch_advice"]
        self.assertEqual(shown["lead_with"], [HIL])

    def test_an_unsupported_line_must_be_one(self):
        shown = self.shown(self.stretch_job(advised(unsupported=[UNSUPPORTED, "People management or hiring"])))["stretch_advice"]
        self.assertEqual(shown["unsupported"], [UNSUPPORTED])

    def test_claudes_own_sentences_pass_the_fact_checks_or_arent_shown(self):
        cases = [
            ("a claim it never denies", "You led ISO 26262 safety certification on two drives."),
            ("a number from nowhere", "The posting asks for 14 years of firmware, and the record has fewer."),
            ("a name under Do not use", "The record has no Bluebird work, which it asks for."),
            ("a link", "The record has no safety work; see https://example.com/safety for more."),
        ]
        for name, said in cases:
            with self.subTest(name):
                shown = self.shown(self.stretch_job(advised(gap=said, worth=said), source_id=name))["stretch_advice"]
                self.assertEqual((shown["gap"], shown["worth"]), ("", ""))
                self.assertTrue(shown["held_back"])
                # The fact bank's own lines still show.
                self.assertEqual((shown["lead_with"], shown["unsupported"]), ([HIL], [UNSUPPORTED]))

    def test_a_line_taken_out_of_the_fact_bank_since_isnt_quoted(self):
        job = self.stretch_job()
        facts = store.ROOT / "profile" / "facts.md"
        was = facts.read_text(encoding="utf-8")
        self.addCleanup(facts.write_text, was, encoding="utf-8")
        facts.write_text(was.replace(f"- {HIL}\n", ""), encoding="utf-8")
        self.assertEqual(self.shown(job)["stretch_advice"]["lead_with"], [])

    def test_nothing_for_another_fit_or_a_stretch_judged_before_this(self):
        self.assertIsNone(self.shown(self.stretch_job(fit="good"))["stretch_advice"])
        self.assertIsNone(self.shown(self.stretch_job(advice={}, source_id="old"))["stretch_advice"])
        self.assertIsNone(self.shown(self.stretch_job(advice={}, fit_advice="{not json", source_id="bad"))["stretch_advice"])
        # When nothing of it holds, the page still says something was held back, and which (r4 adversarial 6).
        empty = advised(gap="You led ISO 26262 certification.", worth="", unsupported=["Invented"], lead_with=["Invented"])
        shown = self.shown(self.stretch_job(empty, source_id="none"))["stretch_advice"]
        self.assertEqual(shown, {"gap": "", "worth": "", "unsupported": [], "lead_with": [], "held_back": True, "held": ["gap"]})

    def test_the_cards_dont_carry_it(self):
        self.stretch_job()
        job = server.build_state(self.conn, CFG)["jobs"][0]
        self.assertNotIn("fit_advice", job)

    def test_overview_shows_it(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        overview = app[app.index("    overview: ["):app.index("    documents: [")]
        self.assertIn("stretchBlock(job)", overview)
        block = app[app.index("function stretchBlock("):app.index("function beforeSendBlock(")]
        for said in ("stretchGap(advice)", "job.stretch_advice", "lead_with", "unsupported", "worth", "held_back"):
            self.assertIn(said, block)


class HeldAsADraftIs(Stretch):
    """Claude's sentences are shown as checked, so they're held to what a draft is held to, not a private brief: a term
    neither the fact bank nor the posting holds, one only the posting holds unless the sentence denies it, a number the
    fact bank doesn't hold, and anything a line under "Unsupported" names unless it's denied (r4 adversarial 1). A
    clause that only says what the posting asks for claims nothing, so it may name the posting's terms and numbers."""

    DESCRIPTION = ("Firmware Engineering Manager. Manage a team of 8 firmware engineers. Hiring, roadmaps, Yocto "
                   "experience a plus. Kubernetes for the fleet tools.")

    def setUp(self):
        super().setUp()
        facts = store.ROOT / "profile" / "facts.md"
        was = facts.read_text(encoding="utf-8")
        self.addCleanup(facts.write_text, was, encoding="utf-8")
        # This candidate has never managed anyone: their leadership lines go, and the claim is listed as unsupported.
        lines = [row for row in was.splitlines() if not row.startswith(("- Managed a team", "- Hired 4"))]
        facts.write_text("\n".join(lines).replace("- Field failures reproduced", "- People management or hiring\n- Field failures reproduced")
                         + "\n", encoding="utf-8")

    def verdict(self, said):
        job = self.stretch_job(advised(gap="", worth=said), source_id=said, description=self.DESCRIPTION)
        return self.shown(job)["stretch_advice"]

    def assertHeld(self, cases, held):
        for said in cases:
            with self.subTest(said):
                shown = self.verdict(said)
                if held:
                    self.assertEqual(shown["worth"], "")
                    self.assertTrue(shown["held_back"])
                    self.assertEqual(shown["held"], ["worth"])
                else:
                    self.assertEqual(shown["worth"], said)
                    self.assertFalse(shown["held_back"])

    def test_terms_from_nowhere_are_held_back(self):
        self.assertHeld(["You shipped Rust firmware on Zephyr for six robots.",
                         "Worth it: your Simulink model-based design work fits."], held=True)

    def test_a_term_only_the_posting_holds_is_held_back_unless_denied(self):
        self.assertHeld(["You ran Kubernetes clusters for the firmware team.",
                         "Lead with your Yocto build work.",
                         "The posting asks for Kubernetes, which you've used."], held=True)
        self.assertHeld(["The record has no Kubernetes work, which the posting asks for.",
                         "You haven't used Yocto, so say so and point to the C++ work.",
                         "The posting asks for Yocto and Kubernetes; your record has neither."], held=False)

    def test_a_number_only_the_posting_holds_is_held_back(self):
        self.assertHeld(["You have led 8 firmware engineers before, so lead with that.",
                         "The posting asks for 8 engineers managed, which you have done."], held=True)
        self.assertHeld(["The record has no people management, which this role is built around: it asks you to "
                         "manage 8 firmware engineers."], held=False)

    def test_each_unsupported_line_must_be_denied(self):
        """A phrase family: managed, led, hired, ran and built with each line under "Unsupported"."""
        self.assertHeld([
            "Worth it: you managed engineers and hired two at Northbridge.",
            "Worth it, since you led a team of firmware engineers.",
            "You hired engineers for the robot group.",
            "You ran hiring for the firmware group.",
            "You built the team and ran its hiring.",
            "You never failed to manage people.",
            "You built the safety certification process.",
            "You managed safety certification for the drives.",
            "You ran simulations that reproduced field failures.",
            "You built a report of fleet uptime percentages.",
        ], held=True)
        self.assertHeld([
            "The record has no people management or hiring, which this role is built around.",
            "You haven't managed people or hired anyone.",
            "The record has no safety certification work.",
            "The posting asks for people management and hiring.",
            "Without people management on the record, lead with the simulation work.",
            WORTH,
            "Worth it: the simulation work on the drive fits.",
        ], held=False)

    def test_what_was_held_back_is_named(self):
        shown = self.shown(self.stretch_job(advised(worth="Talk about Bluebird."), source_id="named"))["stretch_advice"]
        self.assertEqual((shown["gap"], shown["worth"], shown["held"]), (GAP, "", ["worth"]))
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        block = app[app.index("function stretchBlock("):]
        block = block[:block.index("\n}\n")]
        self.assertIn("advice.held", block)
        self.assertNotIn("about the gap didn't pass", block)

    def test_only_fact_lines_are_material_to_lead_with(self):
        """Not the fact bank's opening prose nor its timeline's role and date lines (r4 adversarial 7)."""
        quotes = ["Alex Rivera is a fictional candidate, and every employer and number here is invented.",
                  "Principal Firmware Engineer, Madison, WI, Jan 2023 – Oct 2026",
                  "Northbridge Robotics, Jun 2017 – Oct 2026",
                  "Fact bank", HIL]
        shown = self.shown(self.stretch_job(advised(lead_with=quotes), source_id="prose"))["stretch_advice"]
        self.assertEqual(shown["lead_with"], [HIL])


class InTheDemo(Base):
    """The demo's stretch shows what it's missing, and every line of it holds against the example's fact bank."""

    def test_the_demos_stretch_names_its_gap(self):
        demo.load(self.conn, CFG)
        job = self.conn.execute("SELECT id FROM jobs WHERE fit = 'stretch'").fetchone()["id"]
        shown = server.job_detail(self.conn, job, CFG)["stretch_advice"]
        kept = demo.FIT_ADVICE["Tyrell Systems"]
        self.assertEqual((shown["gap"], shown["lead_with"], shown["held_back"]), (kept["gap"], kept["lead_with"], False))
        self.assertGreaterEqual(len(shown["lead_with"]), 2)

    def test_once_sent_it_stays_for_the_interview_without_the_try(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        block = app[app.index("function stretchBlock("):]
        block = block[:block.index("\n}\n")]
        self.assertIn("advice.worth && NOT_SENT.includes(job.status)", block)


class Keywords(Stretch):
    """Why it ranks here marks a keyword you listed that the fact bank doesn't hold. The Score doesn't change."""

    def scored(self, cfg=CFG):
        verdict = scoring.evaluate("Staff Firmware Engineer", "Madison, WI", "", POSTING, cfg)
        job = self.stretch_job(score=verdict.score, score_reasons=json.dumps(verdict.reasons))
        return verdict, self.shown(job, cfg)

    def keywords_said(self, reasons):
        return next(reason for reason in reasons if reason.startswith(scoring.KEYWORDS_SAID))

    def missing(self, reasons):
        lead = "not found as written in your fact bank: "
        self.assertEqual(sum(reason.count(lead) for reason in reasons), 1, reasons)
        self.assertTrue(reasons[-1].startswith(lead), reasons)
        return reasons[-1].removeprefix(lead).split(", ")

    def test_the_keywords_the_fact_bank_doesnt_hold_are_listed_once(self):
        # Not after each keyword, where the same words came four times in one line (#638).
        verdict, shown = self.scored()
        self.assertEqual(self.keywords_said(shown["score_reasons"]), self.keywords_said(verdict.reasons))  # As scored.
        missing = self.missing(shown["score_reasons"])
        self.assertIn("digital twin", missing)
        self.assertNotIn("firmware", missing)
        self.assertEqual(shown["score"], verdict.score)

    def test_with_every_keyword_held_nothing_is_added(self):
        reasons = [f"{scoring.KEYWORDS_SAID} +5: firmware", "local +15"]
        self.assertEqual(stretch.marked_reasons(reasons, set()), reasons)
        self.assertEqual(stretch.marked_reasons(reasons, {"cobol"}), reasons)  # One no reason lists isn't said.

    def test_one_held_only_under_unsupported_counts_as_not_held(self):
        cfg = {**CFG, "scoring": {**CFG["scoring"], "keywords": [*CFG["scoring"]["keywords"], ["safety certifi\\w+|iso 26262", 2]]}}
        _, shown = self.scored(cfg)
        self.assertIn("iso 26262", self.missing(shown["score_reasons"]))

    def unheld(self, pattern, posting, record):
        cfg = {**CFG, "scoring": {**CFG["scoring"], "keywords": [[pattern, 4]]}}
        with mock.patch.object(stretch, "_facts", return_value=f"# Facts\n\n## Work\n- {record}\n"):
            return stretch.unheld_keywords({"title": "Engineer", "description": posting}, cfg)

    def test_a_keyword_held_in_the_singular_or_plural_is_held(self):
        # Marking a controls engineer's own skill as missing invites padding the fact bank with plurals (#601).
        for pattern, posting, record in (
                ("controls", "Controls for motors.", "Motor control and firmware"), ("controls?", "A control job.", "Controls bench"),
                ("motion controllers?", "Tune motion controllers.", "Wrote a motion controller"), ("controllers", "Controllers.", "One line-controller"),
                ("controller\\b", "The controller.", "Two controllers"), ("control loops", "Tune control loops.", "Closed the control loop."),
                ("batteries", "Batteries.", "A battery pack"), ("battery", "A battery.", "Batteries tested"), ("switches", "Switches.", "A switch"),
                ("process", "A process.", "Processes"), ("plcs", "PLCs.", "Programmed a PLC"), ("motor-controls", "Motor-controls.", "Motor control")):
            with self.subTest(pattern=pattern, record=record):
                self.assertEqual(self.unheld(pattern, posting, record), set())

    def test_a_different_word_is_still_marked(self):
        for pattern, posting, record in (
                ("controls", "Controls.", "Firmware"), ("motion control", "Motion control.", "Motor control"),
                ("controls", "Controls.", "Uncontrolled growth"), ("aws", "AWS.", "Aw shucks"), ("ros", "ROS.", "A ro"),
                ("customers?", "Customers.", "Custom boards"), ("news", "News.", "New boards"), ("c\\+\\+", "C++.", "C and Python"),
                ("control loops", "Control loops.", "Control of the loop"), ("analysis", "Analysis.", "Analyst"), ("bus", "Bus.", "Bu")):
            with self.subTest(pattern=pattern, record=record):
                self.assertEqual(len(self.unheld(pattern, posting, record)), 1)

    def test_a_form_held_only_as_unsupported_is_not_held(self):
        with mock.patch.object(stretch, "_facts", return_value="# Facts\n\n## Work\n- Firmware\n\n## Unsupported\n- Motor control\n"):
            cfg = {**CFG, "scoring": {**CFG["scoring"], "keywords": [["controls", 4]]}}
            self.assertEqual(stretch.unheld_keywords({"title": "Controls Engineer", "description": ""}, cfg), {"controls"})

    def test_the_cards_reasons_stay_as_scored(self):
        verdict, _ = self.scored()
        listed = server.build_state(self.conn, CFG)["jobs"][0]
        self.assertEqual(listed["score_reasons"], verdict.reasons)

    def test_help_says_so(self):
        text = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("not found as written in your fact bank", text)


if __name__ == "__main__":
    unittest.main()
