"""A stretch names its gap and the honest material for it (#579). The judging run Pyrite already makes says, for a
stretch, what the posting asks for that the fact bank doesn't hold, which lines under "Unsupported" that touches, the
fact-bank lines closest to it and whether it's worth the try. Nothing of it is shown on trust: a quoted line must be in
facts.md word for word, an Unsupported line must be one, and Claude's own sentences pass the fact checks a prep brief
does or aren't shown. Why it ranks here marks a keyword you listed that the fact bank doesn't hold, and the Score's
arithmetic stays as it was."""
import json
import time
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import daily, demo, pipeline, server, store, stretch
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
        # And nothing at all when nothing of it holds.
        empty = advised(gap="You led ISO 26262 certification.", worth="", unsupported=["Invented"], lead_with=["Invented"])
        self.assertIsNone(self.shown(self.stretch_job(empty, source_id="none"))["stretch_advice"])

    def test_the_cards_dont_carry_it(self):
        self.stretch_job()
        job = server.build_state(self.conn, CFG)["jobs"][0]
        self.assertNotIn("fit_advice", job)

    def test_overview_shows_it(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        overview = app[app.index("    overview: ["):app.index("    documents: [")]
        self.assertIn("stretchBlock(job)", overview)
        block = app[app.index("function stretchBlock("):]
        block = block[:block.index("\n}\n")]
        for said in ("job.stretch_advice", "lead_with", "unsupported", "worth", "held_back"):
            self.assertIn(said, block)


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

    def test_a_keyword_the_fact_bank_doesnt_hold_is_marked(self):
        verdict, shown = self.scored()
        said = self.keywords_said(shown["score_reasons"])
        self.assertIn("digital twin (not in your fact bank)", said)
        self.assertIn("firmware,", said)
        self.assertNotIn("firmware (not", said)
        self.assertEqual(shown["score"], verdict.score)
        self.assertEqual(said.split(":")[0], self.keywords_said(verdict.reasons).split(":")[0])  # Same points.

    def test_one_held_only_under_unsupported_counts_as_not_held(self):
        cfg = {**CFG, "scoring": {**CFG["scoring"], "keywords": [*CFG["scoring"]["keywords"], ["safety certifi\\w+|iso 26262", 2]]}}
        _, shown = self.scored(cfg)
        self.assertIn("iso 26262 (not in your fact bank)", self.keywords_said(shown["score_reasons"]))

    def test_the_cards_reasons_stay_as_scored(self):
        verdict, _ = self.scored()
        listed = server.build_state(self.conn, CFG)["jobs"][0]
        self.assertEqual(listed["score_reasons"], verdict.reasons)

    def test_help_says_so(self):
        text = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("not in your fact bank", text)


if __name__ == "__main__":
    unittest.main()
