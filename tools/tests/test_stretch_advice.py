"""A stretch names its gap and the honest material for it (#579). The judging run Pyrite already makes says, for a
stretch, what the posting asks for that the fact bank doesn't hold, which lines under "Unsupported" that touches, the
fact-bank lines closest to it and whether it's worth the try. Nothing of it is shown on trust: a quoted line must be in
facts.md word for word, an Unsupported line must be one, and Claude's own sentences pass what a draft is held to
or aren't shown. Why it ranks here marks a keyword you listed that the fact bank doesn't hold, and the Score's
arithmetic stays as it was."""
import itertools
import json
import time
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import checks, daily, demo, pipeline, server, store, stretch
from pyrite import score as scoring

POSTING = ("Staff Safety Firmware Engineer. Lead functional safety work under ISO 26262 on our motor drives. "
           "Firmware in C++, hardware-in-the-loop testing, a digital twin of the drive.")
HIL = "Hardware-in-the-loop bench with 212 automated tests, run on every merge"
UNSUPPORTED = "Safety certification, including ISO 26262"
GAP = "The record has no ISO 26262 safety certification work, which this posting asks you to lead."
WORTH = "Worth one try only if the drive work appeals, since the safety work is the core of it."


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


class ReasonHeld(Stretch):
    """#873: the one line shown on every card is held, once, to the employers on record and what's listed as unsupported."""

    SERIAL = itertools.count()

    def judged(self, fit, reason, **more):
        job = self.add(source_id=f"held {next(self.SERIAL)}", title="Staff Safety Firmware Engineer", description=POSTING)
        self.conn.commit()
        with mock.patch.object(daily, "_ask", return_value=json.dumps({"fit": fit, "reason": reason, **more})) as asked:
            daily.judge(self.conn, job, "claude", time.monotonic() + 60, cfg=CFG)
        self.assertEqual(asked.call_count, 1)  # The check asks Claude nothing.
        return store.get_job(self.conn, job)

    def test_an_employer_or_an_unsupported_line_said_as_yours_is_held_back(self):
        for reason in ("Your eight years running Kubernetes on AWS and your ISO 26262 certification are what they ask for.",
                       "You led safety certification for robots, which is the core of this.",
                       "Your safety certification work fits.",
                       "Strong match: your time with Quillmesh Robotics is the same work.",
                       "Your eight years at Contoso match the level they want.",
                       "You've worked for Ternbase, so the domain is known.",
                       "The pay is good, and your work at Contoso fits."):
            with self.subTest(reason):
                row = self.judged("strong", reason)
                self.assertEqual((row["fit"], row["fit_reason"], row["status"]), ("strong", "", "shortlisted"))
                self.assertTrue(row["reason_held"])
                self.assertEqual(store.job_dict(row)["fit_reason"], "Claude's reason was held back: it says something your facts don't.")
                told = " ".join(event["detail"] for event in self.conn.execute("SELECT detail FROM events WHERE job_id = ?", (row["id"],)))
                self.assertIn(store.REASON_HELD, told)
                self.assertNotIn(reason, told)

    def test_an_honest_reason_shows_as_it_was_given(self):
        for reason in ("Your firmware and motor control work at Northbridge Robotics is what they ask for.",
                       "The role needs ISO 26262 certification, which your record doesn't have.",
                       "No safety certification on record, and it's the core of the job.",
                       "Strong firmware match, but ISO 26262 is listed as unsupported.",
                       "Your record is firmware and simulation; safety certification is the gap.",
                       "Fits your firmware work at Staff level.", "Your firmware work suits a role like those at Series B startups.",
                       "Your firmware work at Lakeshore is close.", "Your CI work at Series B startups fits.", "You have the C++ they want, but not the ISO 26262 certification.",
                       "It asks for five years at Contoso or the like.", "Safety certification and functional safety lead roles.",
                       "Your motor control firmware fits, though the posting wants safety certification."):
            with self.subTest(reason):
                row = self.judged("good", reason)
                self.assertEqual((row["fit_reason"], row["reason_held"]), (reason, None))

    def test_a_name_on_record_that_starts_with_an_unsupported_word_is_honest(self):
        facts = "## Work\n- Shipped Control Studio 3.\n\n## Unsupported\n- Controls\n"
        for reason, held in (("You led the Control Studio release for two years.", False), ("You led controls for two years.", True),
                             ("You led Control Tower for two years.", True)):
            with self.subTest(reason):
                self.assertEqual(bool(checks.check_reason(reason, CFG, "Shipped Control Studio 3.", "Acme", facts)), held)

    def test_a_later_verdict_clears_it_and_a_reason_kept_from_before_is_left(self):
        lie = "Your eight years at Contoso match."
        held = self.judged("strong", lie)
        pipeline.apply_triage(self.conn, held["id"], "good", "Firmware match.")
        row = store.get_job(self.conn, held["id"])
        self.assertEqual((row["fit_reason"], row["reason_held"]), ("Firmware match.", None))
        self.conn.execute("UPDATE jobs SET fit_reason = ? WHERE id = ?", (lie, held["id"]))
        self.assertEqual(store.job_dict(store.get_job(self.conn, held["id"]))["fit_reason"], lie)

    def test_a_skip_and_the_pages_and_the_queue_say_it_was_held_back(self):
        lie = "Your eight years at Contoso are in another field."
        skipped, strong = self.judged("skip", lie), self.judged("strong", "Your eight years at Contoso match.")
        self.conn.commit()
        state = json.dumps(server.build_state(self.conn, CFG), default=str)
        self.assertEqual(skipped["status"], "passed")
        self.assertIn(store.REASON_HELD, state)
        self.assertNotIn("eight years at Contoso", state)
        self.assertEqual(server.job_detail(self.conn, strong["id"], CFG)["fit_reason"], store.REASON_HELD)
        self.assertNotIn("held back", pipeline.fit_disagreement({**store.job_dict(strong), "score": 5}, CFG["run"] | {"tailor_min_score": 25}))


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
