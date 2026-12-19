"""Why a job ranks where it does, said where you look (#548, #554). Send goes by fit, then Priority, which is the Score
plus points for a fresh posting and your preferred places and industries, so a Score 70 draft can be sent before a
Score 75 one. Each draft that can go says what put it where it is. And Score, how well the posting matches what you
asked for in search.toml, can disagree with Fit, Claude's read of your record against it: Overview says so when they
fall far apart. None of this changes either number or the order."""
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import pipeline, server, store
from pyrite import score as scoring


def draft(name, fit, rank, score=None, soon=False, days=None, reasons=(), seen="2026-12-01"):
    return {"id": sum(map(ord, name)), "company": name, "fit": fit, "rank": rank, "score": rank if score is None else score,
            "decide_soon": soon, "days_to_deadline": days, "freshness_reasons": list(reasons), "first_seen": seen}


class SendReasons(unittest.TestCase):
    """Each draft in line says what decided its place against its neighbour: the first against the second, every other
    one against the one just ahead. A family of cases, each key of send_order in turn, as both places see it."""

    CASES = [
        # (ahead, behind, words the first must say, words the second must say, words neither may say)
        ("closes soon", draft("Fenwick", "stretch", 40, soon=True, days=2), draft("Quill", "strong", 90),
         ["Ahead of Quill", "closes in 2 days"], ["After Fenwick", "which closes in 2 days"], ["Priority", "Score"]),
        ("closes sooner", draft("Fenwick", "good", 60, soon=True, days=1), draft("Quill", "strong", 90, soon=True, days=3),
         ["Ahead of Quill", "closes sooner, tomorrow"], ["After Fenwick", "which closes sooner, tomorrow"], ["Priority"]),
        ("closes today", draft("Fenwick", "good", 60, soon=True, days=0), draft("Quill", "strong", 90),
         ["closes today"], ["which closes today"], []),
        ("better fit", draft("Brightwater", "strong", 60), draft("Halcyon", "good", 95),
         ["Ahead of Halcyon", "a strong fit, where Halcyon is good"], ["After Brightwater", "a strong fit, where this one is good"], ["Priority"]),
        ("unjudged last", draft("Halcyon", "stretch", 30), draft("Pemberton", None, 99),
         ["a stretch fit, where Pemberton has no fit yet"], ["a stretch fit, where this one has no fit yet"], []),
        ("stretch named as one", draft("Halcyon", "strong", 75), draft("Kestrel", "stretch", 83),
         ["a strong fit, where Kestrel is a stretch"], ["a strong fit, where this one is a stretch"], ["is stretch"]),
        ("a skip goes with the unjudged", draft("Unjudged", None, 90), draft("Skipped", "skip", 80),
         ["neither a strong, good or stretch fit", "a priority of 90 to its 80"], ["its priority is 90 to this one's 80"], ["a  fit", "where"]),
        ("a pick judged skip", draft("Quill", "good", 50), draft("Skipped", "skip", 99),
         ["a good fit, where Claude said skip Skipped"], ["a good fit, where Claude said skip this one"], []),
        ("priority, scores agree", draft("Brightwater", "strong", 90, 85), draft("Halcyon", "strong", 80, 80),
         ["Ahead of Halcyon: both strong fits, and a priority of 90 to its 80."], ["After Brightwater: both strong fits, and its priority is 90 to this one's 80."],
         ["Score is lower"]),
        ("priority over a higher score", draft("Brightwater", "strong", 80, 70, reasons=["Preferred city Sunnydale +10", "Reposted 1, re-dated 0 -15"]),
         draft("Kestrel", "strong", 75, 75, reasons=["Posted 40 days ago -10", "Rare near you, 1 in 90 days +10"]),
         ["a priority of 80 to its 75", "This one's Score is lower, 70 to 75", "Preferred city Sunnydale +10",
          "Posted 40 days ago -10 at Kestrel"],
         # #561: "Its Score" read as this job's. The behind job names the one ahead instead.
         ["its priority is 80 to this one's 75", "Brightwater has the lower Score, 70 to this one's 75, but Preferred city "
          "Sunnydale +10 and Posted 40 days ago -10 here put it ahead."],
         ["Reposted", "Rare near you", "Its Score"]),
        ("one point decides it", draft("Quill Robotics", "strong", 80, 70, reasons=["Preferred industry Robotics +10"]),
         draft("Halcyon", "strong", 75, 75),
         ["This one's Score is lower, 70 to 75, and what decides it is Preferred industry Robotics +10 here."],
         ["After Quill Robotics: both strong fits, and its priority is 80 to this one's 75. Quill Robotics has the lower "
          "Score, 70 to this one's 75, but Preferred industry Robotics +10 puts it ahead."], ["Its Score"]),
        ("no points of its own to name", draft("Quill", "strong", 80, 70, reasons=["Posted 1 day ago +8"]),
         draft("Halcyon", "strong", 75, 75, reasons=["Posted 1 day ago +8"]),
         ["its priority points decide it"], ["Quill has the lower Score, 70 to this one's 75, but its priority points put it ahead."],
         ["Its Score"]),
        # Points both drafts have decide nothing between them, so only the ones they don't share are named.
        ("shared points left out", draft("Quill", "strong", 88, 70, reasons=["Preferred industry Robotics +10", "Posted 1 day ago +8"]),
         draft("Halcyon", "strong", 85, 75, reasons=["Preferred industry Robotics +10", "Posted 40 days ago -10"]),
         ["what decides it is Posted 1 day ago +8 here and Posted 40 days ago -10 at Halcyon"],
         ["but Posted 1 day ago +8 and Posted 40 days ago -10 here put it ahead"], ["Preferred industry"]),
        ("same priority, higher score", draft("Kestrel", "good", 80, 78), draft("Brightwater", "good", 80, 72),
         ["same fit and priority", "a higher Score, 78 to 72"], ["same fit and priority", "a higher Score, 78 to 72"], []),
        ("a tie down to the row", draft("Older", "good", 70, seen="2026-12-01"), dict(draft("Newer", "good", 70, seen="2026-12-01"), id=99_999),
         ["this one was added first"], ["Older was added first"], ["waited"]),
        ("a full tie", draft("Older", "good", 70, seen="2026-12-01"), draft("Newer", "good", 70, seen="2026-12-10"),
         ["same fit, priority and Score", "this one has waited longer"], ["same fit, priority and Score", "Older has waited longer"], []),
    ]

    def test_each_key_of_the_order_is_named_from_both_places(self):
        for name, ahead, behind, first_says, second_says, never in self.CASES:
            with self.subTest(name):
                ordered = pipeline.send_order([dict(behind), dict(ahead)])
                self.assertEqual([j["company"] for j in ordered], [ahead["company"], behind["company"]])
                pipeline.send_reasons(ordered)
                for words in first_says:
                    self.assertIn(words, ordered[0]["send_why"])
                for words in second_says:
                    self.assertIn(words, ordered[1]["send_why"])
                for words in never:
                    self.assertNotIn(words, ordered[0]["send_why"] + ordered[1]["send_why"])
                # A name is never made possessive, which reads badly after one ending in s ("Quill Robotics's").
                for job in (ahead, behind):
                    self.assertNotIn(f"{job['company']}'s", ordered[0]["send_why"] + ordered[1]["send_why"])

    def test_two_drafts_at_one_employer_are_told_apart_by_title(self):
        ordered = pipeline.send_order([dict(draft("Acme", "good", 80), title="Firmware Engineer"),
                                       dict(draft("Acme", "strong", 70), id=1, title="Controls Engineer")])
        pipeline.send_reasons(ordered)
        self.assertTrue(ordered[0]["send_why"].startswith("Ahead of Firmware Engineer at Acme:"))
        self.assertTrue(ordered[1]["send_why"].startswith("After Controls Engineer at Acme:"))

    def test_one_draft_alone_has_no_place_to_explain(self):
        alone = [draft("Quill", "strong", 90)]
        pipeline.send_reasons(alone)
        self.assertEqual(alone[0]["send_why"], "")

    def test_a_middle_draft_is_explained_against_the_one_just_ahead(self):
        ordered = pipeline.send_order([draft("C", "good", 50), draft("A", "strong", 90), draft("B", "strong", 80)])
        pipeline.send_reasons(ordered)
        self.assertTrue(ordered[1]["send_why"].startswith("After A:"))
        self.assertTrue(ordered[2]["send_why"].startswith("After B: a strong fit, where this one is good"))


class FitDisagreement(unittest.TestCase):
    """#554: a high Score and a stretch or skip, or a low Score and a strong fit, gets one line naming Claude's reason.
    Score measures the posting against your own asks, Fit your record against the posting, so neither overrides the
    other. With tailor_min_score 55 a high Score is 78 or more, the upper half of the scores a draft is written for."""

    RUN = {"tailor_min_score": 55}

    def line(self, score, fit, reason="A level above anything on the record."):
        return pipeline.fit_disagreement({"score": score, "fit": fit, "fit_reason": reason}, self.RUN)

    def test_a_high_score_and_a_stretch(self):
        said = self.line(83, "stretch", "No management on record.")
        self.assertEqual(said, "Scores high on what you asked for (83), but Claude calls it a stretch: No management on record.")

    def test_a_high_score_and_a_skip(self):
        self.assertIn("but Claude says skip it: ", self.line(90, "skip"))

    def test_a_low_score_and_a_strong_fit(self):
        said = self.line(48, "strong", "Ten years of the same firmware work")
        self.assertEqual(said, "Scores low on what you asked for (48, under the 55 a draft is written for), "
                               "but Claude calls it a strong fit: Ten years of the same firmware work.")

    def test_agreement_and_the_middle_say_nothing(self):
        for score, fit in ((83, "strong"), (83, "good"), (77, "stretch"), (60, "stretch"), (54, "good"), (54, "stretch"),
                           (40, "skip"), (55, "strong"), (95, None), (10, None)):
            with self.subTest(score=score, fit=fit):
                self.assertEqual(self.line(score, fit), "")

    def test_no_reason_still_reads_as_a_sentence(self):
        self.assertEqual(self.line(90, "stretch", ""), "Scores high on what you asked for (90), but Claude calls it a stretch.")
        self.assertEqual(self.line(90, "stretch", None), "Scores high on what you asked for (90), but Claude calls it a stretch.")


class OnThePage(Base):
    """What the dashboard gets: each draft that can go carries its reason, To do's Send items say it, and every job carries
    the disagreement line, if any."""

    def ready(self, name, fit, score, **kw):
        return self.add(source_id=name, company=name, title="Firmware Engineer", status="ready", fit=fit, score=score,
                        fit_reason=f"{name} is a {fit} fit.", **kw)

    def test_priority_over_a_higher_score_is_said_on_the_job_and_on_to_do(self):
        self.ready("Kestrel", "strong", 75)
        self.ready("Brightwater", "strong", 70, location="Sunnydale")  # Preferred city +10, so priority 80.
        state = server.build_state(self.conn, CFG)
        jobs = {j["company"]: j for j in state["jobs"]}
        self.assertEqual([jobs["Brightwater"]["send_place"], jobs["Kestrel"]["send_place"]], [1, 2])
        self.assertIn("This one's Score is lower, 70 to 75", jobs["Brightwater"]["send_why"])
        self.assertIn("Preferred city Sunnydale +10", jobs["Brightwater"]["send_why"])
        self.assertIn("After Brightwater", jobs["Kestrel"]["send_why"])
        sends = {o["text"].split(":")[0]: o for o in state["orders"] if o["kind"] == "Send"}
        self.assertIn(jobs["Kestrel"]["send_why"], sends["Kestrel"]["detail"])
        self.assertIn(jobs["Brightwater"]["send_why"], sends["Brightwater"]["detail"])

    def test_the_job_panel_says_what_the_list_does(self):
        # The panel loads the job on its own, so it works out the same reason the page's list has.
        kestrel = self.ready("Kestrel", "strong", 75)
        bright = self.ready("Brightwater", "strong", 70, location="Sunnydale")
        listed = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        with mock.patch.object(pipeline.discover, "last_full_sweep", return_value=None):
            for job in (kestrel, bright):
                self.assertEqual(server.job_detail(self.conn, job, CFG)["send_why"], listed[job]["send_why"])
        stretch = self.add(source_id="m", company="Initech", title="Firmware Engineering Manager", status="shortlisted", score=83,
                           fit="stretch", fit_reason="A level above anything on the record.")
        self.assertIn("calls it a stretch", server.job_detail(self.conn, stretch, CFG)["fit_gap"])
        self.assertEqual(server.job_detail(self.conn, stretch, CFG)["send_why"], "")

    def test_a_draft_that_cant_go_has_no_place_to_explain(self):
        self.ready("Gone", "strong", 99, posting_closed_at="2026-01-01T00:00:00+00:00")
        self.ready("Up", "good", 50)
        jobs = {j["company"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual((jobs["Gone"]["send_why"], jobs["Up"]["send_why"]), ("", ""))

    def test_every_job_carries_the_disagreement_line(self):
        self.add(source_id="m", company="Initech", title="Firmware Engineering Manager", status="shortlisted", score=83,
                 fit="stretch", fit_reason="A level above anything on the record.")
        self.add(source_id="p", company="Acme", title="Principal Engineer", status="shortlisted", score=83, fit="strong",
                 fit_reason="Same work, ten years.")
        jobs = {j["company"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertIn("Claude calls it a stretch: A level above anything on the record.", jobs["Initech"]["fit_gap"])
        self.assertEqual(jobs["Acme"]["fit_gap"], "")

    def test_overview_says_why_it_ranks_here_and_the_posting_tab_doesnt_repeat_it(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        overview = app[app.index("    overview: ["):app.index("    documents: [")]
        posting = app[app.index("    posting: ["):app.index("    activity: [")]
        self.assertTrue("rankBlock(job)" in overview)
        self.assertFalse("Why it scored" in posting)
        block = app[app.index("function rankBlock("):]
        block = block[:block.index("\n}\n")]
        for said in ("Why it ranks here", "job.fit_gap", "job.send_why", "job.score_reasons", "job.freshness_reasons"):
            self.assertTrue(said in block, said)

    def test_keyword_points_say_the_posting_asks_for_what_you_listed(self):
        # #561: "skills +33: ..., manage a team" read as skills on your record. They're the posting's words that match
        # the keywords you listed in search.toml, which is what Score measures.
        verdict = scoring.evaluate("Principal Firmware Engineer", "Madison, WI", "", "Embedded firmware in C++.", CFG)
        said = next(reason for reason in verdict.reasons if "embedded" in reason)
        self.assertRegex(said, r"^asks for what you listed \+\d+: ")
        self.assertNotIn("skills", " ".join(verdict.reasons))
        # A reason stored in the old words, on a job a rescore leaves alone, reads in the new ones.
        job = self.add(source_id="old", status="shortlisted", score_reasons='["local +15", "skills +33: embedded, manage a team"]')
        self.assertEqual(store.job_dict(store.get_job(self.conn, job))["score_reasons"], ["local +15", "asks for what you listed +33: embedded, manage a team"])
        self.assertEqual(next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)["score_reasons"][1],
                         "asks for what you listed +33: embedded, manage a team")
        # And postings scored in the old words are scored again by the next sweep.
        self.assertGreater(scoring.VERSION, 7)

    def test_a_ready_card_names_its_priority_when_it_isnt_the_score(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        meta = app[app.index("function cardMeta("):app.index("const sendPlace")]
        self.assertTrue("job.send_place" in meta and "Priority ${job.rank}" in meta)

    def test_help_says_what_score_and_fit_each_measure(self):
        text = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("**Score** measures", text)
        self.assertIn("**Fit** is Claude's read", text)


if __name__ == "__main__":
    unittest.main()
