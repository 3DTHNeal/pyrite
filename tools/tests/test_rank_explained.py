"""Why a job ranks where it does, said where you look (#548, #554). Send goes by fit, then Priority, which is the Score
plus points for a fresh posting and your preferred places and industries, so a Score 70 draft can be sent before a
Score 75 one. Each draft that can go says what put it where it is. And Score, how well the posting matches what you
asked for in search.toml, can disagree with Fit, Claude's read of your record against it: Overview says so when they
fall far apart. None of this changes either number or the order."""
import re
import unittest
import unittest.mock as mock
from datetime import date, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

import test_announce
from pyrite import pipeline, server, store
from pyrite import score as scoring


def draft(name, fit, rank, score=None, soon=False, days=None, reasons=(), seen="2026-12-01"):
    return {"id": sum(map(ord, name)), "company": name, "fit": fit, "rank": rank, "score": rank if score is None else score,
            "decide_soon": soon, "days_to_deadline": days, "freshness_reasons": list(reasons), "first_seen": seen}


def doubted(name, fit, rank, ghost="", unseen=False, read=True):
    """A draft whose posting may not be open, by the marks Pyrite works out itself (score.freshness, signals.read).
    `read` is whether the check that didn't see it could read its board."""
    return {**draft(name, fit, rank), "ghost_risk": bool(ghost), "ghost_reason": ghost, "unconfirmed": unseen, "off_its_board": unseen and read}


def closed(name, fit, rank, place="Remote - TX", **kw):
    """A draft whose place today's rules read as closed to you (pipeline.place_now)."""
    return {**draft(name, fit, rank, **kw), "location": place, "location_kind": scoring.ELSEWHERE, "out_of_reach": True}


class SendReasons(unittest.TestCase):
    """Each draft in line says what decided its place against its neighbour: the first against the second, every other
    one against the one just ahead. A family of cases, each key of send_order in turn, as both places see it."""

    CASES = [
        # (what decides it, ahead, behind, what both say after "Ahead of …" or "After …": the same words, naming both)
        ("closes soon", draft("Fenwick", "stretch", 40, soon=True, days=2), draft("Quill", "strong", 90),
         "Fenwick closes in 2 days."),
        ("closes sooner", draft("Fenwick", "good", 60, soon=True, days=1), draft("Quill", "strong", 90, soon=True, days=3),
         "Fenwick closes tomorrow; Quill closes in 3 days."),
        ("closes today", draft("Fenwick", "good", 60, soon=True, days=0), draft("Quill", "strong", 90), "Fenwick closes today."),
        ("a floor date just past", dict(draft("Fenwick", "good", 60, soon=True, days=-2), deadline_firm=False),
         draft("Quill", "strong", 90, soon=True, days=3), "Fenwick is past its date, so may close any day; Quill closes in 3 days."),
        ("better fit", draft("Brightwater", "strong", 60), draft("Halcyon", "good", 95), "Brightwater is a strong fit, Halcyon is a good fit."),
        # One nobody judged, such as a posting you had tailored by hand, goes with the good fits: no verdict is no doubt.
        ("strong before unjudged", draft("Halcyon", "strong", 30), draft("Pemberton", None, 99), "Halcyon is a strong fit, Pemberton has no fit yet."),
        ("unjudged and good go by priority", draft("Pemberton", None, 90), draft("Halcyon", "good", 80), "Pemberton has the higher priority (90 to 80)."),
        ("good and unjudged go by priority", draft("Halcyon", "good", 90), draft("Pemberton", None, 80), "Halcyon has the higher priority (90 to 80)."),
        ("unjudged before a stretch", draft("Pemberton", None, 30), draft("Halcyon", "stretch", 99), "Pemberton has no fit yet, Halcyon is a stretch."),
        ("stretch named as one", draft("Halcyon", "strong", 75), draft("Kestrel", "stretch", 83), "Halcyon is a strong fit, Kestrel is a stretch."),
        ("a pick judged skip", draft("Quill", "good", 50), draft("Skipped", "skip", 99), "Quill is a good fit, Claude said skip Skipped."),
        ("a skip goes last of all", draft("Halcyon", "stretch", 50), draft("Skipped", "skip", 99), "Halcyon is a stretch, Claude said skip Skipped."),
        ("a skip goes after the unjudged", draft("Unjudged", None, 50), draft("Skipped", "skip", 90),
         "Unjudged has no fit yet, Claude said skip Skipped."),
        ("priority, scores agree", draft("Brightwater", "strong", 90, 85), draft("Halcyon", "strong", 80, 80),
         "Brightwater has the higher priority (90 to 80)."),
        ("two stretches", draft("Kestrel", "stretch", 90), draft("Fenwick", "stretch", 80), "Kestrel has the higher priority (90 to 80)."),
        ("two skips", draft("Kestrel", "skip", 90), draft("Fenwick", "skip", 80), "Kestrel has the higher priority (90 to 80)."),
        ("two unjudged", draft("Kestrel", None, 90), draft("Fenwick", None, 80), "Kestrel has the higher priority (90 to 80)."),
        # What decided it over a higher Score comes first, in one sentence with one pair of figures (#635): the point that
        # weighs most of those the two don't share, either job's.
        ("priority over a higher score", draft("Brightwater", "strong", 80, 70, reasons=["Preferred city Sunnydale +10", "Reposted 1, re-dated 0 -15"]),
         draft("Kestrel", "strong", 75, 75, reasons=["Posted 40 days ago -10", "Rare near you, 1 in 90 days +10"]),
         "Sunnydale is a city you prefer (priority 80 to 75)."),
        ("one point decides it", draft("Quill Robotics", "strong", 80, 70, reasons=["Preferred industry Robotics +10"]),
         draft("Halcyon Instruments", "strong", 75, 75),
         "Robotics is an industry you prefer (priority 80 to 75)."),
        ("no points of its own to name", draft("Quill", "strong", 80, 70, reasons=["Posted 1 day ago +8"]),
         draft("Halcyon", "strong", 75, 75, reasons=["Posted 1 day ago +8"]),
         "Quill has the higher priority (80 to 75)."),
        # A point both drafts have decides nothing between them, so only one they don't share is named.
        ("shared points left out", draft("Quill", "strong", 88, 70, reasons=["Preferred industry Robotics +10", "Posted 1 day ago +8"]),
         draft("Halcyon", "strong", 85, 75, reasons=["Preferred industry Robotics +10", "Posted 40 days ago -10"]),
         "Halcyon was posted 40 days ago (priority 88 to 85)."),
        # A posting that may not be open goes after one that looks live, whatever its fit and priority (#865).
        ("a possible ghost", draft("Quill", None, 58), doubted("Brightwater", None, 61, ghost="listed for 90 days"),
         "Brightwater may be a ghost (listed for 90 days)."),
        ("a possible ghost of a better fit", draft("Quill", "stretch", 58), doubted("Brightwater", "strong", 90, ghost="reposted or re-dated 3 times"),
         "Brightwater may be a ghost (reposted or re-dated 3 times)."),
        ("not seen by the last check", draft("Quill", "good", 58), doubted("Brightwater", "strong", 90, unseen=True),
         "the last board check didn't see Brightwater."),
        ("both marks, said once", draft("Quill", "good", 58), doubted("Brightwater", "strong", 90, ghost="listed for 90 days", unseen=True),
         "Brightwater may be a ghost (listed for 90 days)."),
        ("two possible ghosts go by fit", doubted("Brightwater", "strong", 60, ghost="listed for 90 days"),
         doubted("Quill", "good", 90, ghost="listed for 80 days"), "Brightwater is a strong fit, Quill is a good fit."),
        ("not seen is less doubt than a possible ghost", doubted("Quill", "good", 60, unseen=True),
         doubted("Brightwater", "strong", 90, ghost="listed for 90 days"), "Brightwater may be a ghost (listed for 90 days)."),
        ("not seen, as its board couldn't be read", doubted("Brightwater", "strong", 60, unseen=True, read=False), draft("Quill", "good", 90),
         "Brightwater is a strong fit, Quill is a good fit."),
        ("a deadline leads a live posting", dict(doubted("Fenwick", "good", 60, ghost="listed for 90 days"), decide_soon=True, days_to_deadline=2),
         draft("Quill", "strong", 90), "Fenwick closes in 2 days."),
        ("the same deadline", draft("Quill", "good", 60, soon=True, days=2),
         dict(doubted("Fenwick", "strong", 90, ghost="listed for 90 days"), decide_soon=True, days_to_deadline=2),
         "Fenwick may be a ghost (listed for 90 days)."),
        ("closed to you, whatever its fit", draft("Brightwater", None, 40), closed("Quill", "strong", 90), "Quill is outside your area (Remote - TX)."),
        ("closed to you, though it closes today", draft("Brightwater", "stretch", 40), closed("Quill", "strong", 90, soon=True, days=0),
         "Quill is outside your area (Remote - TX)."),
        ("closed to you, behind a possible ghost", doubted("Brightwater", "good", 40, ghost="listed for 90 days"), closed("Quill", "strong", 90),
         "Quill is outside your area (Remote - TX)."),
        ("both outside your area, one you'd move for", {**draft("Brightwater", "good", 40), "location_kind": scoring.ELSEWHERE}, closed("Quill", "strong", 90),
         "you'd move for Brightwater, not for Quill (Remote - TX)."),
        ("two closed to you go as before", closed("Brightwater", "strong", 60), closed("Quill", "good", 90), "Brightwater is a strong fit, Quill is a good fit."),
        ("same priority, higher score", draft("Kestrel", "good", 80, 78), draft("Brightwater", "good", 80, 72),
         "the same priority; Kestrel has the higher Score (78 to 72)."),
        ("a tie down to the row", draft("Older", "good", 70, seen="2026-12-01"), dict(draft("Newer", "good", 70, seen="2026-12-01"), id=99_999),
         "the same priority and Score; Older was added first."),
        ("a full tie", draft("Older", "good", 70, seen="2026-12-01"), draft("Newer", "good", 70, seen="2026-12-10"),
         "the same priority and Score; Older has waited longer."),
    ]

    def test_each_key_of_the_order_is_named_from_both_places(self):
        # #609: each comparison names both jobs, so nobody works out which one "its" and "this one's" are, and it reads
        # the same through a browser's translation. The first in line and the one behind it say the same.
        for name, ahead, behind, said in self.CASES:
            with self.subTest(name):
                ordered = pipeline.send_order([dict(behind), dict(ahead)])
                self.assertEqual([j["company"] for j in ordered], [ahead["company"], behind["company"]])
                pipeline.send_reasons(ordered)
                self.assertEqual(ordered[0]["send_why"], f"Ahead of {behind['company']}: {said}")
                self.assertEqual(ordered[1]["send_why"], f"After {ahead['company']}: {said}")
                # Nor is a name made possessive, which reads badly after one ending in s ("Quill Robotics's").
                self.assertNotRegex(said, r"(?i)\bthis one|'s\b|\bits (?:priority|score|\d)")

    def test_two_drafts_at_one_employer_are_told_apart_by_title(self):
        ordered = pipeline.send_order([dict(draft("Acme", "good", 80), title="Firmware Engineer"),
                                       dict(draft("Acme", "strong", 70), id=1, title="Controls Engineer")])
        pipeline.send_reasons(ordered)
        said = "Controls Engineer at Acme is a strong fit, Firmware Engineer at Acme is a good fit."
        self.assertEqual(ordered[0]["send_why"], f"Ahead of Firmware Engineer at Acme: {said}")
        self.assertEqual(ordered[1]["send_why"], f"After Controls Engineer at Acme: {said}")

    def test_two_listings_of_one_title_are_told_apart_by_number(self):
        # The same title in two cities: with "this one" gone, the names alone would say "Acme 80, Acme 70".
        ordered = pipeline.send_order([dict(draft("Acme", "good", rank), id=job, title="Firmware Engineer") for job, rank in ((7, 80), (9, 70))])
        pipeline.send_reasons(ordered)
        self.assertEqual(ordered[1]["send_why"], "After Firmware Engineer at Acme (job 7): Firmware Engineer "
                                                 "at Acme (job 7) has the higher priority (80 to 70).")

    def test_every_kind_of_point_has_its_words(self):
        for reason, on_ahead, said in (
            ("Preferred city Oak Park +10", True, "Oak Park is a city you prefer"),
            ("Preferred city Chicago, IL +10", True, "Chicago, IL is a city you prefer"),
            ("Preferred industry Robotics, Medical devices +8", True, "Robotics and Medical devices are industries you prefer"),
            ("Posted yesterday +8", True, "Ahead was posted yesterday"),
            ("Rare near you, 1 in 90 days +10", True, "Ahead is a kind of job that's rare near you"),
            ("In your area +15", True, "Ahead is in your area"),
            ("Reposted 1, re-dated 0 -15", False, "Behind has been reposted or re-dated"),
            ("Outside your area -10", False, "Behind is outside your area"),
            ("Turned down here before, 20 days ago -10", False, "Behind turned you down before"),
            ("Pay $90,000 to $100,000 -5", False, "Behind pays under the going rate")):
            with self.subTest(reason=reason):
                ahead = draft("Ahead", "good", 80, 60, reasons=[reason] if on_ahead else [])
                behind = draft("Behind", "good", 70, 75, reasons=[] if on_ahead else [reason])
                ordered = pipeline.send_reasons(pipeline.send_order([behind, ahead]))
                self.assertEqual(ordered[1]["send_why"], f"After Ahead: {said} (priority 80 to 70).")
        # One it has no words for, as from a newer Pyrite's reasons, is left to the figures.
        ordered = pipeline.send_reasons(pipeline.send_order([draft("Behind", "good", 70, 75), draft("Ahead", "good", 80, 60, reasons=["Something new +20"])]))
        self.assertEqual(ordered[1]["send_why"], "After Ahead: Ahead has the higher priority (80 to 70).")

    def test_a_line_speaks_of_fit_only_when_it_decides(self):
        for name, ahead, behind, said in self.CASES:
            with self.subTest(name):
                same = (ahead["fit"] or "") == (behind["fit"] or "")
                self.assertFalse(same and re.search(r"\bfits?\b|stretch|skip", said), said)

    def test_one_draft_alone_has_no_place_to_explain(self):
        alone = [draft("Quill", "strong", 90)]
        pipeline.send_reasons(alone)
        self.assertEqual(alone[0]["send_why"], "")

    def test_a_middle_draft_is_explained_against_the_one_just_ahead(self):
        ordered = pipeline.send_order([draft("C", "good", 50), draft("A", "strong", 90), draft("B", "strong", 80)])
        pipeline.send_reasons(ordered)
        self.assertTrue(ordered[1]["send_why"].startswith("After A:"))
        self.assertTrue(ordered[2]["send_why"].startswith("After B: B is a strong fit, C is a good fit."))


class FitDisagreement(unittest.TestCase):
    """#554: a high Score and a stretch or skip, or a low Score and a strong fit, gets one line naming Claude's reason.
    Score measures the posting against your own asks, Fit your record against the posting, so neither overrides the
    other. With tailor_min_score 55 a high Score is 78 or more, the upper half of the scores from it to 100."""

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
        self.assertEqual(said, "Scores low on what you asked for (48, under your mark of 55), "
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
        self.ready("Brightwater", "strong", 70, location="Sunnydale | Madison, WI")  # Preferred city +10, so priority 80.
        state = server.build_state(self.conn, CFG)
        jobs = {j["company"]: j for j in state["jobs"]}
        self.assertEqual([jobs["Brightwater"]["send_place"], jobs["Kestrel"]["send_place"]], [1, 2])
        self.assertEqual(jobs["Brightwater"]["send_why"], "Ahead of Kestrel: Sunnydale is a city you prefer (priority 80 to 75).")
        self.assertIn("After Brightwater", jobs["Kestrel"]["send_why"])
        sends = {o["text"].split(":")[0]: o for o in state["orders"] if o["kind"] == "Send"}
        self.assertIn(jobs["Kestrel"]["send_why"], sends["Kestrel"]["detail"])
        # The first is tagged Send first, so the same comparison from its side isn't said as well (#635).
        self.assertTrue(sends["Brightwater"]["first"])
        self.assertNotIn("Ahead of", sends["Brightwater"]["detail"])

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

    def test_every_place_that_names_a_first_draft_names_the_same_one(self):
        # Two of your own picks, never judged: a possible ghost with the higher priority, and one posted days ago (#865).
        # Notes that say it may be closed don't count, nor do the assay's warnings: only what Pyrite works out itself.
        today = date.today()
        seen = store.now()
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                                ("2020-01-01T00:00:00+00:00", "2020-01-01T00:10:00+00:00", '{"partial": false, "sources": 1, "failed": 0, "postings": 3, "new": 0}'))
        ghost = self.ready("Brightwater Motion", "", 100, priority=1, last_seen=seen, posted_at=(today - timedelta(days=90)).isoformat())
        live = self.ready("Quill Robotics", "", 58, priority=1, last_seen=seen, posted_at=(today - timedelta(days=4)).isoformat(),
                          notes="May be closed. Check before sending.", check_result='{"ok": true, "errors": [], "warnings": ["Read this"]}')
        unseen = self.ready("Kestrel Controls", "strong", 95, last_seen="2019-12-01T00:00:00+00:00", posted_at=(today - timedelta(days=4)).isoformat())
        self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_count) SELECT source_key, company, ?, ?, 3 FROM jobs WHERE id = ?",
                          ("2020-01-01T00:05:00+00:00", "2020-01-01T00:05:00+00:00", unseen))
        state = server.build_state(self.conn, CFG)
        jobs = {j["id"]: j for j in state["jobs"]}
        self.assertGreater(jobs[ghost]["rank"], jobs[live]["rank"])
        self.assertTrue(jobs[unseen]["unconfirmed"])
        sends = [o for o in state["orders"] if o["kind"] == "Send"]
        report = pipeline.ready_to_send(self.conn, CFG)  # The field report's "send first" is the first of these.
        # To do; the Pipeline and Ready to send, which both sort by send_place; and the report: all in one order.
        self.assertEqual([o["job_id"] for o in sends], [live, unseen, ghost])
        self.assertEqual(sorted(jobs, key=lambda i: jobs[i]["send_place"]), [live, unseen, ghost])
        self.assertEqual([j["id"] for j in report], [live, unseen, ghost])
        self.assertTrue(sends[0]["first"])
        self.assertEqual(jobs[live]["send_why"], "Ahead of Kestrel Controls: the last board check didn't see Kestrel Controls.")
        self.assertEqual(server.job_detail(self.conn, live, CFG)["send_why"], jobs[live]["send_why"])
        self.conn.execute("DELETE FROM jobs WHERE id = ?", (unseen,))
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(jobs[live]["send_why"], "Ahead of Brightwater Motion: Brightwater Motion may be a ghost (listed for 90 days).")

    def everywhere(self, cfg):
        """Each place that names a draft to send, in order, held to agree: To do, the Pipeline and Ready to send, the
        field report, and each draft's panel. Answers their companies, with the page's jobs and To do's items by company."""
        state = server.build_state(self.conn, cfg)
        jobs = {j["id"]: j for j in state["jobs"]}
        sends = [o["job_id"] for o in state["orders"] if o["kind"] == "Send"]
        self.assertEqual(sorted(jobs, key=lambda i: jobs[i]["send_place"]), sends)
        report = pipeline.ready_to_send(self.conn, cfg)
        self.assertEqual([j["id"] for j in report], sends)
        for job in report:
            panel = server.job_detail(self.conn, job["id"], cfg)
            for key in ("location_kind", "flags", "rank"):
                self.assertEqual((panel[key], job[key]), (jobs[job["id"]][key],) * 2, key)
            self.assertEqual(panel["send_why"], jobs[job["id"]]["send_why"])
            self.assertIsNone(panel["relocation"])  # Nor does the mark bring Moving for it, and its download of prices.
        return [jobs[i]["company"] for i in sends], {j["company"]: j for j in jobs.values()}, {jobs[o["job_id"]]["company"]: o for o in state["orders"]}

    def test_a_draft_whose_place_is_closed_to_you_is_marked_and_goes_last_everywhere(self):
        # Stored as remote, before its posting followed another listing (#749) or by an older reading of its place.
        quill = self.ready("Quill Robotics", "strong", 95, location="Remote - TX", location_kind="remote", description="Apply by today.",
                           closes_on=date.today().isoformat())
        self.ready("Brightwater Motion", "good", 60, location="Remote - US", location_kind="remote")
        self.ready("Kestrel Controls", "stretch", 50, location="Madison, WI", location_kind="local")
        before = [tuple(row) for row in self.conn.execute("SELECT * FROM jobs ORDER BY id")]
        order, jobs, todo = self.everywhere(CFG)
        self.assertEqual(order, ["Brightwater Motion", "Kestrel Controls", "Quill Robotics"])
        self.assertEqual((jobs["Quill Robotics"]["location_kind"], jobs["Quill Robotics"]["flags"], jobs["Quill Robotics"]["status"]),
                         (scoring.ELSEWHERE, [scoring.ELSEWHERE_FLAG], "ready"))
        self.assertEqual(jobs["Quill Robotics"]["score"], 95)
        self.assertEqual((jobs["Brightwater Motion"]["location_kind"], jobs["Brightwater Motion"]["flags"]), ("remote", []))
        self.assertTrue(todo["Quill Robotics"]["detail"].startswith("Outside your area: Remote - TX."), todo["Quill Robotics"])
        self.assertIn("After Kestrel Controls: Quill Robotics is outside your area (Remote - TX).", todo["Quill Robotics"]["detail"])
        self.assertTrue(todo["Brightwater Motion"]["first"])
        self.assertNotIn("Outside", todo["Brightwater Motion"]["detail"])
        self.assertEqual([tuple(row) for row in self.conn.execute("SELECT * FROM jobs ORDER BY id")], before)
        # Alone, there's no order to keep, and it's still marked.
        self.conn.execute("DELETE FROM jobs WHERE id != ?", (quill,))
        order, jobs, todo = self.everywhere(CFG)
        self.assertEqual((order, jobs["Quill Robotics"]["flags"]), (["Quill Robotics"], [scoring.ELSEWHERE_FLAG]))

    def test_each_place_as_todays_rules_read_it(self):
        moves, nowhere = {"accept_relocation": True}, {"home": "", "local": [], "local_exact": []}
        for place, settings, kind, last in (
                ("Remote - TX", {}, scoring.ELSEWHERE, True),
                ("Austin, TX", {}, scoring.ELSEWHERE, True),
                ("Remote - TX", moves, scoring.ELSEWHERE, False),
                ("Austin, TX", moves, scoring.ELSEWHERE, False),
                # One of several places open to you is enough.
                ("Remote - TX | Remote - WI", {}, "local", False),
                ("Remote - TX; Remote - US", {}, "remote", False),
                ("Austin, TX | Madison, WI", {}, "local", False),
                ("Austin, TX | Denver, CO", {}, scoring.ELSEWHERE, True),
                ("Remote", {}, "remote", False),
                ("", {}, "unknown", False),
                ("3 Locations", {}, "unknown", False),
                ("Remote - US", nowhere, "remote", False),
                # Open to one state, and nothing says which is yours.
                ("Remote - TX", nowhere, "remote", False),
                ("Austin, TX", nowhere, scoring.ELSEWHERE, True),
                # Settings the filters can't use leave it as it was found.
                ("Remote - TX", {"local": ["("]}, "remote", False)):
            with self.subTest(place=place, settings=settings):
                self.conn.execute("DELETE FROM jobs")
                self.ready("Quill Robotics", "strong", 95, location=place, location_kind="remote")
                self.ready("Brightwater Motion", "good", 60, location="Remote - US", location_kind="remote")
                order, jobs, _todo = self.everywhere({**CFG, "location": {**CFG["location"], **settings}})
                self.assertEqual((jobs["Quill Robotics"]["location_kind"], order[-1] == "Quill Robotics"), (kind, last))
                self.assertEqual(scoring.ELSEWHERE_FLAG in jobs["Quill Robotics"]["flags"], kind == scoring.ELSEWHERE)

    def test_one_also_listed_where_you_can_take_it_isnt_closed_to_you(self):
        # Its next board check has it follow the listing in Wisconsin (#749). Until then it's no job for other states only.
        quill = self.ready("Quill Robotics", "strong", 95, location="Remote - TX", location_kind="remote")
        self.ready("Brightwater Motion", "good", 60, location="Remote - US", location_kind="remote")
        for place, closed_at, first in (("Remote - CO", None, "Brightwater Motion"), ("Remote - WI", None, "Quill Robotics"),
                                        ("Remote - WI", store.now(), "Brightwater Motion")):
            with self.subTest(place=place, closed_at=closed_at):
                self.conn.execute("DELETE FROM listings")
                self.conn.execute("INSERT INTO listings (source_key, source_id, job_id, location, first_seen, last_seen, closed_at) VALUES ('greenhouse:acme', 'w', ?, ?, ?, ?, ?)",
                                  (quill, place, store.now(), store.now(), closed_at))
                order, jobs, _todo = self.everywhere(CFG)
                self.assertEqual(order[0], first)
                self.assertEqual(scoring.ELSEWHERE_FLAG in jobs["Quill Robotics"]["flags"], first != "Quill Robotics")

    def test_a_place_that_opened_loses_the_mark_and_a_sent_one_keeps_its_own(self):
        self.ready("Quill Robotics", "strong", 95, location="Remote - US", location_kind=scoring.ELSEWHERE, flags='["Outside your area"]')
        self.add(source_id="sent", company="Halcyon", status="applied", applied_at=store.now(), location="Remote - TX", location_kind="remote")
        self.add(source_id="blocked", company="Fenwick", status="needs_fix", location="Remote - TX", location_kind="remote")
        jobs = {j["company"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual({name: (job["location_kind"], job["flags"]) for name, job in jobs.items()}, {
            "Quill Robotics": ("remote", []), "Halcyon": ("remote", []), "Fenwick": (scoring.ELSEWHERE, [scoring.ELSEWHERE_FLAG])})

    def test_a_board_that_couldnt_be_read_says_nothing_about_its_postings(self):
        # One check made offline marks every board posting Listing not rechecked. A draft added by hand has no board to miss.
        today = date.today()
        read, swept = "2026-01-02T06:00:00+00:00", "2026-01-03T06:00:00+00:00"
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                          (swept, "2026-01-03T06:10:00+00:00", '{"partial": false, "sources": 1, "failed": 1, "postings": 0, "new": 0}'))
        old, new = ((today - timedelta(days=days)).isoformat() for days in (200, 3))
        bright = self.ready("Brightwater Motion", "strong", 90, last_seen=read, posted_at=new)
        halcyon = self.ready("Halcyon Instruments", "strong", 80, last_seen=read, posted_at=new)
        quill = self.ready("Quill Robotics", "strong", 95, last_seen=read, posted_at=old)
        kestrel = self.ready("Kestrel Controls", "stretch", 50, last_seen=read, posted_at=new, source_key="manual")
        board = store.get_job(self.conn, bright)["source_key"]

        def order():
            state = server.build_state(self.conn, CFG)
            self.assertTrue(all(j["unconfirmed"] for j in state["jobs"] if j["id"] != kestrel))  # The tag stays.
            sends = [o["job_id"] for o in state["orders"] if o["kind"] == "Send"]
            self.assertEqual([j["id"] for j in pipeline.ready_to_send(self.conn, CFG)], sends)
            return sends, next(j["send_why"] for j in state["jobs"] if j["id"] == sends[0])
        live, why = [bright, halcyon, kestrel, quill], "Ahead of Halcyon Instruments: Brightwater Motion has the higher priority"
        for name, last_ok, count in (("off the watch list, or never read", None, 0), ("failed", read, 0), ("failed after a check that couldn't tell", read, 40),
                                     ("answered with nothing at all, as an outage does", "2026-01-03T06:05:00+00:00", 0)):
            with self.subTest(name):
                self.conn.execute("DELETE FROM source_status")
                if last_ok:
                    self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) VALUES (?, 'x', ?, ?, '', ?)",
                                      (board, swept, last_ok, count))
                sends, said = order()
                self.assertEqual(sends, live)
                self.assertTrue(said.startswith(why), said)
        with self.subTest("read, and they weren't on it"):
            # That's doubt, though less than a possible ghost's.
            self.conn.execute("UPDATE source_status SET last_ok = '2026-01-03T06:05:00+00:00', last_count = 40")
            sends, said = order()
            self.assertEqual(sends, [kestrel, bright, halcyon, quill])
            self.assertEqual(said, "Ahead of Brightwater Motion: the last board check didn't see Brightwater Motion.")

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

    def test_a_title_no_role_type_takes_reads_the_same_however_long_ago_it_was_scored(self):
        now = scoring.evaluate("Zookeeper", "Madison, WI", "", "Feed the otters.", CFG, added=True).reasons[0]
        for status in ("shortlisted", "needs_fix", "ready", "applied"):
            with self.subTest(status):
                job = self.add(source_id=status, status=status, score_reasons='["no track for this title +0", "local +15"]')
                self.assertEqual(store.job_dict(store.get_job(self.conn, job))["score_reasons"], [now, "local +15"])
        # A role type of your own that starts the same way is a name, and stays as you wrote it.
        self.assertEqual(scoring.said_now("no track for this title title +25"), "no track for this title title +25")

    def test_a_ready_card_names_its_priority_when_it_isnt_the_score(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        meta = app[app.index("function cardMeta("):app.index("const sendPlace")]
        self.assertTrue("job.send_place" in meta and "Priority ${job.rank}" in meta)

    def test_help_says_what_score_and_fit_each_measure(self):
        text = (store.CODE_ROOT / "docs" / "dashboard.md").read_text(encoding="utf-8")
        self.assertIn("**Score** measures", text)
        self.assertIn("**Fit** is Claude's read", text)


class InThePanel(test_announce.InTheBrowser):
    """#593: where Score and Fit agree there's no lead line, and the heading was followed by a blank one."""

    def test_nothing_under_why_it_ranks_here_is_blank_when_score_and_fit_agree(self):
        ids = [self.add(source_id=fit, company=fit, title="Firmware Engineer", status="shortlisted", score=83, fit=fit, fit_reason="Same work.",
                        score_reasons='["asks for what you listed +33: embedded"]') for fit in ("good", "stretch")]
        self.conn.commit()

        def look(page):
            found = []
            page.wait_for_function("() => state !== null")
            for job in ids:
                page.evaluate("(id) => { location.hash = `#job-${id}`; }", job)
                page.wait_for_function("(id) => openJobId === id && document.querySelector('#drawer .rank-why')", arg=job)
                found.append(page.evaluate("""() => [...document.querySelector("#drawer .rank-why").children]
                  .map((el) => [el.tagName, el.innerText.trim().length > 0, el.getBoundingClientRect().height > 0])"""))
            return found
        agree, apart = self.browse(look, "")
        self.assertEqual(agree, [["H3", True, True], ["P", True, True], ["DETAILS", True, True]])
        self.assertEqual(apart, [["H3", True, True], ["DIV", True, True], ["P", True, True], ["DETAILS", True, True]])


if __name__ == "__main__":
    unittest.main()
