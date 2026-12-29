"""Deadlines that pass on a job or put the decision first, pay against your floor and similar roles, skills asked for
longer than they've existed, and roles that rarely come up nearby."""
import json
import os
import unittest
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

from support import CFG, Base, assert_linear  # Also sets up the throwaway workspace every path points into.

from pyrite import daily, deadline, discover, pay, pipeline, postings, score, server, signals, skillage, sources, store

TODAY = date(2026, 11, 8)


def spelled(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


class Deadlines(unittest.TestCase):
    def test_at_least_until_is_a_floor_and_the_rest_are_firm(self):
        self.assertEqual(deadline.in_posting("Applications will be accepted at least until November 6, 2026."), ("2026-11-06", False))
        self.assertEqual(deadline.in_posting("Applications accepted until November 6, 2026."), ("2026-11-06", True))
        self.assertEqual(deadline.in_posting("Apply by November 6, 2026, or until the position is filled."), ("2026-11-06", False))
        self.assertEqual(deadline.in_posting("This posting is expected to close on November 16th, 2026."), ("2026-11-16", True))
        self.assertEqual(deadline.in_posting("No dates here."), (None, True))

    def test_a_notes_deadline_wins_and_keeps_its_own_firmness(self):
        tmp = Path(self.id().replace(".", "_"))
        folder = store.ROOT / "applications" / tmp.name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "notes.md").write_text("- **Deadline:** accepted at least until November 20, 2026\n", encoding="utf-8")
        info = deadline.for_job("Apply by November 1, 2026.", folder, TODAY)
        self.assertEqual((info["deadline"], info["deadline_firm"], info["days_to_deadline"]), ("2026-11-20", False, 12))

    def test_notes_written_twice_in_the_same_moment_are_read_again(self):
        folder = store.ROOT / "applications" / self.id().replace(".", "_")  # #902
        folder.mkdir(parents=True, exist_ok=True)
        notes, when = folder / "notes.md", None
        for text, said in (("# Acme\n", None), ("# Acme\n- **Deadline:** November 20, 2026\n", "2026-11-20")):
            notes.write_text(text, encoding="utf-8")
            when = when or notes.stat().st_mtime_ns
            os.utime(notes, ns=(when, when))
            with self.subTest(said):
                self.assertEqual(deadline.read_notes(folder)[0], said)

    def test_notes_restating_a_floor_date_dont_make_it_firm(self):
        folder = store.ROOT / "applications" / self.id().replace(".", "_")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "notes.md").write_text("- **Deadline:** November 6, 2026\n", encoding="utf-8")
        info = deadline.for_job("Applications will be accepted at least until November 6, 2026.", folder, TODAY)
        self.assertEqual((info["deadline"], info["deadline_firm"]), ("2026-11-06", False))
        self.assertFalse(deadline.expired(info))
        # A date of its own in the notes still keeps the notes' firmness.
        self.assertTrue(deadline.for_job("Applications will be accepted at least until November 1, 2026.", folder, TODAY)["deadline_firm"])

    def test_a_date_without_a_year_is_the_nearest_one_and_never_expires_a_job(self):
        self.assertEqual(deadline.in_posting("Applications accepted until Dec 1.", TODAY), ("2026-12-01", True))
        self.assertEqual(deadline.in_posting("Applications accepted until January 15th.", TODAY), ("2027-01-15", True))
        # Gone by, with its year guessed: a floor, so it doesn't pass on the job.
        self.assertEqual(deadline.in_posting("Applications accepted until November 1.", TODAY), ("2026-11-01", False))
        self.assertEqual(deadline.in_posting("Applications accepted until Dec 1."), (None, True))  # No today, no guess.

    def test_only_closing_words_make_a_deadline(self):
        self.assertEqual(deadline.in_posting("You must relocate no later than March 1, 2027."), (None, True))
        self.assertEqual(deadline.in_posting("Applications must be received no later than March 1, 2027."), ("2027-03-01", True))
        self.assertEqual(deadline.in_posting("Apply by November 20, 2026 or once filled."), ("2026-11-20", False))

    def test_notes_that_say_it_may_close_early_once_filled_keep_the_date_firm(self):
        # #426: closing early once filled leaves the date the last day.
        self.assertEqual(deadline._read("- **Deadline:** November 20, 2026 (may close early once filled)\n")[:2], ("2026-11-20", True))
        self.assertEqual(deadline._read("- **Deadline:** November 20, 2026, or until filled\n")[:2], ("2026-11-20", False))

    def test_only_a_firm_deadline_gone_by_expires(self):
        self.assertTrue(deadline.expired({"days_to_deadline": -1, "deadline_firm": True}))
        self.assertFalse(deadline.expired({"days_to_deadline": -1, "deadline_firm": False}))
        self.assertFalse(deadline.expired({"days_to_deadline": 0, "deadline_firm": True}))
        self.assertFalse(deadline.expired({"days_to_deadline": None}))

    def test_the_decision_is_due_within_the_window_or_just_past_a_floor(self):
        due = lambda days, firm=True: deadline.decide_soon({"days_to_deadline": days, "deadline_firm": firm}, 5)
        self.assertTrue(due(0))
        self.assertTrue(due(5))
        self.assertFalse(due(6))
        self.assertFalse(due(-1))
        self.assertTrue(due(-3, firm=False))
        self.assertFalse(due(-deadline.FLOOR_GRACE_DAYS - 1, firm=False))


class ExpiredJobs(Base):
    def posting(self, days: int, floor: bool = False) -> str:
        cue = "accepted at least until" if floor else "Applications accepted until"
        return f"About us. {cue} {spelled(date.today() + timedelta(days=days))}. Benefits."

    def test_the_sweep_passes_on_jobs_not_yet_sent_once_their_deadline_goes_by(self):
        gone = [self.add(source_id=str(n), status=status, description=self.posting(-2))
                for n, status in enumerate(("new", "shortlisted", "ready"))]
        floor = self.add(source_id="10", description=self.posting(-2, floor=True))
        open_ = self.add(source_id="11", description=self.posting(3))
        sent = self.add(source_id="12", status="applied", applied_at=store.now(), description=self.posting(-2))
        self.assertEqual(sorted(discover.settle_expired(self.conn)), sorted(gone))
        for job in gone:
            row = store.get_job(self.conn, job)
            self.assertEqual(row["status"], "passed")
        self.assertEqual({store.get_job(self.conn, j)["status"] for j in (floor, open_)}, {"new"})
        self.assertEqual(store.get_job(self.conn, sent)["status"], "applied")
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'passed'", (gone[0],)).fetchone()[0]
        self.assertTrue(detail.startswith(discover.AUTO_PASSED))

    def test_undo_pass_sticks(self):
        job = self.add(description=self.posting(-1))
        discover.settle_expired(self.conn)
        store.set_status(self.conn, job, "new", "Undo pass")
        self.assertEqual(discover.settle_expired(self.conn), [])
        self.assertEqual(store.get_job(self.conn, job)["status"], "new")

    def test_the_gate_drops_a_new_posting_past_its_firm_deadline(self):
        self.assertEqual(discover.gate(self.posting(-1)), "expired")
        self.assertEqual(discover.gate(self.posting(-1, floor=True)), "")
        self.assertEqual(discover.gate(self.posting(2)), "")

    def test_the_queue_judges_a_closing_job_first_and_skips_an_expired_one(self):
        best = self.add(source_id="1", score=90, description="Plenty of time.")
        closing = self.add(source_id="2", score=50, description=self.posting(3))
        self.add(source_id="3", score=95, description=self.posting(-1))
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]], [closing, best])

    def test_the_queue_doesnt_judge_a_job_paying_too_little_for_the_role_unless_you_picked_it(self):
        for n in range(6):
            self.add(source_id=f"peer{n}", status="passed", track="AI systems", title="Staff AI Engineer", comp="$240,000 - $280,000")
        fair = self.add(source_id="1", track="AI systems", title="Staff AI Engineer", comp="$230,000 - $270,000")
        low = self.add(source_id="2", track="AI systems", title="Staff AI Engineer", comp="$120,000 - $150,000")
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]], [fair])
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE id = ?", (low,))
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]], [low, fair])


class Pay(unittest.TestCase):
    def test_ranges_read_as_a_years_pay(self):
        cases = {
            "$130,700 to $205,200 USD": (130700, 205200, "USD"),
            "$168,000�$285,600 USD": (168000, 285600, "USD"),
            "$257K – $285K • Offers Equity": (257000, 285000, "USD"),
            "CA$250K – CA$535K": (250000, 535000, "CAD"),
            "$149,750.00-275,580.00 USD": (149750, 275580, "USD"),
            "$45 - $60 an hour": (93600, 124800, "USD"),
            "$150-200k": (150000, 200000, "USD"),
            "£60,000 - £80,000": (60000, 80000, "GBP"),
        }
        for text, (low, high, currency) in cases.items():
            found = pay.parse(text)
            self.assertEqual((found.low, found.high, found.currency), (low, high, currency), text)
        self.assertIsNone(pay.parse("Up to 15% bonus"))
        self.assertIsNone(pay.parse(""))

    def test_a_typo_is_read_or_refused_not_misread(self):
        # A posting wrote "$194.390", a point where the comma goes, and it was read as $194.39.
        found = pay.parse("$141,380 -$194.390")
        self.assertEqual((found.low, found.high), (141380, 194390))
        self.assertEqual(pay.parse("$1.250M").high, 1250000)  # A scaled figure keeps its point.
        self.assertIsNone(pay.parse("$150,000 - $15,000,000"))  # One end has to be wrong, and nothing says which.

    def labels(self, comp: str, known: dict[str, list[float]], track: str = "AI systems", level: str = "top") -> list[str]:
        return [s["label"] for s in pay.judge(comp, track, level, {}, known)["pay_signs"]]

    def test_judged_against_the_role_not_the_candidate(self):
        known = {"AI systems|top": [200000.0] * 10}
        self.assertEqual(self.labels("$190,000 - $230,000", known), [])
        self.assertEqual(self.labels("$140,000 - $175,000", known), ["Pays under the going rate"])
        self.assertEqual(self.labels("$300,000 - $340,000", known), ["Pays well above similar roles"])
        low = pay.judge("$110,000 - $140,000", "AI systems", "top", {}, known)
        self.assertEqual([s["label"] for s in low["pay_signs"]], ["Too low to bother"])
        self.assertTrue(low["pay_too_low"])
        self.assertLess(low["pay_points"], 0)
        self.assertEqual(self.labels("CA$100K – CA$140K", known), ["Paid in CAD"])  # Another currency isn't compared.

    def test_the_narrowest_group_with_enough_postings_is_the_yardstick(self):
        known = {"AI systems|top": [300000.0] * 2, "AI systems": [200000.0] * 9, "*": [130000.0] * 30}
        self.assertEqual(self.labels("$140,000 - $175,000", known), ["Pays under the going rate"])  # Against the track.
        self.assertEqual(self.labels("$140,000 - $175,000", known, track="Rare track"), [])  # Against every track.
        self.assertEqual(self.labels("$140,000 - $175,000", {"*": [300000.0] * 3}), [])  # Too few to say.

    def test_too_low_to_bother_takes_postings_at_its_own_level(self):
        # Against its whole track, which is mostly senior-most roles, it's only under the going rate: the run still judges it.
        widened = pay.judge("$110,000 - $140,000", "T", "", {}, {"T": [215000.0] * 30})
        self.assertEqual(([s["label"] for s in widened["pay_signs"]], widened["pay_too_low"]), (["Pays under the going rate"], False))
        self.assertTrue(pay.judge("$110,000 - $140,000", "T", "", {}, {"T|": [215000.0] * 5})["pay_too_low"])

    def test_a_wide_range_says_so(self):
        self.assertIn("Wide range", self.labels("$120,000 - $260,000", {}))

    def test_peers_take_the_middles_at_each_level(self):
        rows = ([{"comp": f"${n}0,000 - ${n + 2}0,000", "track": "T", "level": "top"} for n in (10, 12, 14)]
                + [{"comp": "$50,000 - $70,000", "track": "T", "level": "mid"}, {"comp": "", "track": "T", "level": "top"}])
        self.assertEqual(pay.peers(rows), {"T|top": [110000.0, 130000.0, 150000.0], "T|mid": [60000.0],
                                           "T": [60000.0, 110000.0, 130000.0, 150000.0], "*": [60000.0, 110000.0, 130000.0, 150000.0]})

    def test_a_posting_isnt_measured_against_itself(self):
        # Five others pay a middle of $200k. Counted in, its own $120k middle would pull the median down to $190k.
        known = {"T|top": sorted([200000.0] * 5 + [120000.0])}
        judged = pay.judge("$110,000 - $130,000", "T", "top", {}, known, counted=True)
        self.assertIn("$200k", judged["pay_signs"][0]["detail"])
        self.assertIn("5 other", judged["pay_signs"][0]["detail"])
        # With only four others it has too few to compare with, though five ranges are on file.
        self.assertEqual(pay.judge("$110,000 - $130,000", "T", "top", {}, {"T|top": [120000.0] + [200000.0] * 4}, counted=True)["pay_signs"], [])

    def near_and_far(self, near: str, near_count: int, far: str, far_count: int, near_level: str = "mid", level: str = "mid",
                     local: bool = True, comp: str = "$120,000 - $145,000") -> dict[str, Any]:
        """A posting's pay judged among `near_count` other local postings and `far_count` remote ones of its track."""
        rows = ([{"comp": near, "track": "T", "level": near_level, "location_kind": "local"}] * near_count
                + [{"comp": far, "track": "T", "level": level, "location_kind": "remote"}] * far_count
                + [{"comp": comp, "track": "T", "level": level, "location_kind": "local" if local else "remote"}])
        return pay.judge(comp, "T", level, {}, pay.peers(rows), counted=True, local=local)

    def test_a_local_postings_pay_is_judged_against_local_pay(self):
        # #757: too low to bother, which stops it being judged, takes other local postings. Remote pay alone never does it.
        national, like, more = "$180,000 - $220,000", "$120,000 - $145,000", "$190,000 - $230,000"
        too_low, under, above = "Too low to bother", "Pays under the going rate", "Pays well above similar roles"
        cases: list[tuple[str, dict[str, Any], str | None, str]] = [
            ("the review's probe: 25 remote, 5 like it here", dict(near=like, near_count=5, far=national, far_count=25), None, ""),
            ("too few here to say", dict(near=like, near_count=4, far=national, far_count=25), under, "too few near you"),
            ("none here at all", dict(near=like, near_count=0, far=national, far_count=25), under, "too few near you"),
            ("far under its neighbours", dict(near=more, near_count=5, far=like, far_count=25), too_low, "5 other senior T postings near you"),
            ("its neighbours are another level", dict(near=more, near_count=5, far=like, far_count=25, near_level="top"), under,
             "5 other T postings near you"),
            ("well over its neighbours, and like the rest", dict(near="$80,000 - $90,000", near_count=5, far=like, far_count=25), above,
             "near you"),
            ("an entry-level one among remote ones", dict(near=like, near_count=0, far=national, far_count=25, level="entry"), under,
             "entry-level T postings"),
            ("an entry-level one far under its neighbours", dict(near=more, near_count=5, far=like, far_count=25, near_level="entry",
                                                                 level="entry"), too_low, "near you"),
            ("a remote one, as before", dict(near=like, near_count=0, far=national, far_count=25, local=False), too_low,
             "25 other senior T postings Pyrite has seen"),
            ("nothing to compare with", dict(near=like, near_count=4, far=national, far_count=0), None, ""),
        ]
        for name, given, label, detail in cases:
            with self.subTest(name):
                judged = self.near_and_far(**given)
                self.assertEqual([sign["label"] for sign in judged["pay_signs"]], [label] if label else [])
                self.assertEqual(judged["pay_too_low"], label == too_low)
                if label:
                    self.assertIn(detail, judged["pay_signs"][0]["detail"])

    def test_a_product_manager_isnt_senior_most_and_entry_level_stands_apart(self):
        cfg = {"scoring": {"level_top": ["principal", "director", "manager"], "level_mid": ["senior", "sr", "lead"]}}
        self.assertEqual(pay.level("Product Manager, Software", cfg), "")
        self.assertEqual(pay.level("Technical Program Manager - Entry Level", cfg), "entry")
        self.assertEqual(pay.level("Manager, Software Engineering", cfg), "top")
        self.assertEqual(pay.level("Principal Product Manager", cfg), "top")
        self.assertEqual(pay.level("Senior Program Manager", cfg), "mid")
        # Entry-level pay is compared only with other entry-level pay, never with the senior pay of its track.
        known = {"T": [200000.0] * 20, "*": [200000.0] * 20}
        self.assertEqual(self.labels("$110,000 - $140,000", known, track="T", level="entry"), [])

    def test_the_period_and_currency_beside_the_range_count(self):
        cases = {
            "$12,000 - $15,000 per month": (144000, 180000, "USD"),
            "$400 - $450 per day": (104000, 117000, "USD"),
            "$120k-$160k/yr; contractors $90/hr": (120000, 160000, "USD"),
            "Hourly: $45 - $60": (93600, 124800, "USD"),
            "$150,000 - $200,000 CAD": (150000, 200000, "CAD"),
            "MX$400,000 - MX$500,000": (400000, 500000, "MX$"),
            "$45/hr - $60/hr": (93600, 124800, "USD"),
            "$4,000/mo": (48000, 48000, "USD"),
        }
        for text, (low, high, currency) in cases.items():
            found = pay.parse(text)
            self.assertEqual((found.low, found.high, found.currency), (low, high, currency), text)

    def test_pay_text_keeps_what_it_says_about_the_range(self):
        self.assertEqual(sources.find_comp("Pays $12,000 - $15,000 per month."), "$12,000 - $15,000 per month")
        self.assertEqual(sources.find_comp("The range is between $132,000 and $198,000 annually."), "$132,000 - $198,000 annually")
        self.assertEqual(sources.find_comp("$150,000 - $200,000 CAD plus equity"), "$150,000 - $200,000 CAD")
        # A sign-on bonus isn't the pay, whether it's named before the range or after it.
        self.assertEqual(sources.find_comp("Sign-on bonus: $10,000 - $20,000. Base salary $150,000 - $180,000."), "$150,000 - $180,000")
        self.assertEqual(sources.find_comp("A $10,000 - $20,000 sign-on bonus, and $150,000 - $180,000 base."), "$150,000 - $180,000")
        self.assertEqual(sources.find_comp("Base pay $150,000 - $180,000, plus bonus."), "$150,000 - $180,000")
        self.assertEqual(sources._lever_pay({"currency": "cad", "interval": "per-hour-wage", "min": 40, "max": 50}), "CA$40 - CA$50 CAD per hour")

    def test_pay_in_euros_pounds_and_every_dollar_format_is_read_from_the_text(self):
        # Each as pay.parse reads it, so [pay] currency and min_pay work on the boards that write pay these ways.
        cases = {
            "Salary: €60,000 - €80,000 per annum, plus bonus.": ("€60,000 - €80,000 per annum", (60000, 80000, "EUR")),
            "We pay £50,000 to £60,000 depending on experience.": ("£50,000 to £60,000", (50000, 60000, "GBP")),
            "Gehalt €60.000 - €75.000 EUR": ("€60.000 - €75.000 EUR", (60000, 75000, "EUR")),
            "between £45,000 and £55,000 a year": ("£45,000 - £55,000 a year", (45000, 55000, "GBP")),
            "Pays $8,000 - $10,000 per month.": ("$8,000 - $10,000 per month", (96000, 120000, "USD")),
            "Pays $1,200 - $1,500 per week.": ("$1,200 - $1,500 per week", (62400, 78000, "USD")),
            "Base: $100000 - $150000": ("$100000 - $150000", (100000, 150000, "USD")),
            "Contract at $45/hr - $60/hr.": ("$45/hr - $60/hr", (93600, 124800, "USD")),
            "Range: $150 - $200k.": ("$150 - $200k", (150000, 200000, "USD")),
            "Range: $90k - $120k.": ("$90k - $120k", (90000, 120000, "USD")),
            "Range: $15,000 - $18,000.": ("$15,000 - $18,000", (15000, 18000, "USD")),
        }
        for text, (comp, (low, high, currency)) in cases.items():
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), comp)
                found = pay.parse(comp)
                self.assertEqual((found.low, found.high, found.currency), (low, high, currency))
        # Still not pay: a count, a lone figure, a year.
        # A range of a few thousand that doesn't say what period it's for is a bonus or an allowance, or a month's pay
        # that says so elsewhere, never a year's: taken for one, it would make a job look too low to bother with.
        for text in ("We have 100 - 200 staff", "A $5 - $9 lunch stipend", "Founded 2010 - 2015", "A $2,000 - $5,000 annual bonus",
                     "Equity of $8,000 - $10,000", "A $5k - $8k bonus"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), "")

    def test_currency_codes_trailing_signs_and_decimal_commas(self):
        # #331: as the German and Swiss boards write pay, each read by pay.parse and found in a posting by find_comp.
        cases = {
            "Salary: EUR 60,000 - 80,000 per year.": ("EUR 60,000 - 80,000 per year", (60000, 80000, "EUR")),
            "GBP 50,000 - 60,000 per annum": ("GBP 50,000 - 60,000 per annum", (50000, 60000, "GBP")),
            "Salary CHF 120,000 - 140,000, plus equity.": ("CHF 120,000 - 140,000", (120000, 140000, "CHF")),
            "Pay: 90,000 - 110,000 EUR.": ("90,000 - 110,000 EUR", (90000, 110000, "EUR")),
            "Gehalt 60.000 € - 80.000 € per year": ("60.000 € - 80.000 € per year", (60000, 80000, "EUR")),
            "Salary: 70.000€ - 85.000€": ("70.000€ - 85.000€", (70000, 85000, "EUR")),
            "Salary: €55.000,00 - €65.000,00": ("€55.000,00 - €65.000,00", (55000, 65000, "EUR")),
            "Salary: €3.500 - €4.500 per month": ("€3.500 - €4.500 per month", (42000, 54000, "EUR")),
            "Lön SEK 45.000 - 55.000 per month": ("SEK 45.000 - 55.000 per month", (540000, 660000, "SEK")),
            "Pay: PLN 15,000 - 20,000 monthly": ("PLN 15,000 - 20,000 monthly", (180000, 240000, "PLN")),
            "Salary: CHF 120'000 - 140'000": ("CHF 120'000 - 140'000", (120000, 140000, "CHF")),
            "Salaire 45 000 € - 55 000 € par an": ("45 000 € - 55 000 €", (45000, 55000, "EUR")),
            # The period written first, as a label, goes with the range, so it isn't read as a year's pay.
            "Monthly salary: $8,000 - $10,000": ("$8,000 - $10,000 per month", (96000, 120000, "USD")),
            "Monthly: £3,000 - £3,500": ("£3,000 - £3,500 per month", (36000, 42000, "GBP")),
            "Daily rate: $600 - $800": ("$600 - $800 per day", (156000, 208000, "USD")),
            "Hourly rate: €45 - €60.": ("€45 - €60 per hour", (93600, 124800, "EUR")),
            "Annual salary: $12,000 - $15,000": ("$12,000 - $15,000 per year", (12000, 15000, "USD")),
        }
        for text, (comp, (low, high, currency)) in cases.items():
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), comp)
                found = pay.parse(comp)
                self.assertEqual((found.low, found.high, found.currency), (low, high, currency))
        # Old Lever text, stored before #331, names its currency after a dollar sign.
        self.assertEqual(pay.parse("$120,000 - $140,000 SEK per year").currency, "SEK")
        # A range with no currency at all, or one Pyrite doesn't know, is left unread rather than taken for dollars.
        for text in ("60,000 - 80,000", "XYZ 60,000 - 80,000", "We have 100 - 200 staff", "Founded 2010 - 2015 in Berlin",
                     "60,000 - 80,000 OTE", "Team of 10 - 20 people"):
            with self.subTest(text):
                self.assertIsNone(pay.parse(text))
                self.assertEqual(sources.find_comp(text), "")

    def test_what_the_review_of_331_found(self):
        # A figure followed by a comma or a small number isn't cut short: it was "$60" alone, read as an hourly rate.
        self.assertEqual(sources.find_comp("We pay $60 - $80, depending on experience."), "$60 - $80")
        self.assertEqual(sources.find_comp("Pay $45 - $60 2 days a week"), "$45 - $60")
        self.assertEqual((pay.parse("$60 - $80, DOE").low, pay.parse("$60 - $80, DOE").high), (124800, 166400))
        # A code that begins a longer word isn't a currency.
        self.assertEqual(sources.find_comp("We are 50 - 100 EUR-based staff"), "")
        self.assertIsNone(pay.parse("50 - 100 EUR-based"))
        # A long run of figures spaced as thousands is read in time, not once from every figure in it.
        for start, end in (("1", ""), ("€1", " x"), ("EUR 1", " x")):
            def read(times, start=start, end=end):
                text = start + " 000" * times + end
                sources.find_comp(text)
                pay.parse(text)
            with self.subTest(start):
                assert_linear(self, read, 5000)

    def test_a_number_before_a_range_isnt_its_pay(self):
        # #359: a sign that opens the next range was read as trailing the number before it.
        for text, want in (("Hours: 30 - 40 $25 - $30 per hour", "$25 - $30 per hour"),
                           ("Pay grade 12 - 14 $85,000 - $105,000", "$85,000 - $105,000"),
                           ("Team of 10 - 15\n$120,000 - $140,000", "$120,000 - $140,000"),
                           ("12 - 14$85,000 - $105,000", "$85,000 - $105,000"),
                           ("Levels 3 - 4 €60.000 - €70.000", "€60.000 - €70.000"),
                           ("Grades 7 - 8 EUR 60,000 - 70,000", "EUR 60,000 - 70,000")):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
        for text, want in (("Band 6 £35,392 - £42,618 per annum", (35392, 42618, "GBP")),
                           ("Tier 2 $90,000 - $110,000", (90000, 110000, "USD")),
                           ("12 - 14$85,000 - $105,000", (85000, 105000, "USD")),
                           ("Grade 7 EUR 60,000 - 70,000", (60000, 70000, "EUR"))):
            with self.subTest(text):
                found = pay.parse(text)
                self.assertEqual((found.low, found.high, found.currency), want)
        # A sign after the figures still trails them where no figure follows it.
        self.assertEqual(sources.find_comp("60.000 € - 80.000 € per year"), "60.000 € - 80.000 € per year")
        self.assertEqual(pay.parse("70.000€").low, 70000)

    def test_a_range_with_its_sign_after_keeps_it_when_a_number_follows(self):
        # #389: any digit after the sign or code, even on the next line, dropped the range, and the next figure was read
        # as hourly pay.
        for text, want, parsed in (
                ("Salary: 55,000 - 65,000 GBP\n25 days holiday", "55,000 - 65,000 GBP", (55000, 65000, "GBP")),
                ("Gehalt: 60.000 - 70.000 € 13 Gehälter", "60.000 - 70.000 €", (60000, 70000, "EUR")),
                ("90,000 - 110,000 EUR 2 bonuses", "90,000 - 110,000 EUR", (90000, 110000, "EUR")),
                ("Salary: 55,000 - 65,000 GBP\n2,000 pension", "55,000 - 65,000 GBP", (55000, 65000, "GBP"))):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
                found = pay.parse(text)
                self.assertEqual((found.low, found.high, found.currency), parsed)
        # A figure the sign or code opens on the same line is still the range's, not the number before it.
        for text, want in (("Grades 7 - 8 EUR 60k - 70k", "EUR 60k - 70k"), ("Grades 7 - 8 € 60.000 - € 70.000", "€ 60.000 - € 70.000"),
                           ("Grades 7 - 8 EUR 6000 - 7000 per month", "EUR 6000 - 7000 per month"),
                           ("Grades 7 - 8 EUR 2000 - 3000 per month", "EUR 2000 - 3000 per month"),
                           ("Salary: 55,000 - 65,000 GBP 2027 intake", "55,000 - 65,000 GBP")):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
        # A rate the sign opens, as in "€ 25 per hour", is the pay, not the hours before it.
        for text in ("Hours: 30 - 40 € 25 per hour", "Hours: 30 - 40 € 25/hr"):
            with self.subTest(text):
                found = pay.parse(text)
                self.assertEqual((found.low, found.high, found.currency), (52000, 52000, "EUR"))

    def test_working_hours_after_a_range_are_not_its_period_and_a_bonus_after_it_isnt_the_pay(self):
        # #411: "37.5 hours per week" after a range made it weekly pay, 52 times too high, and a bonus figure after a
        # range whose code trails it took the code, so the range was lost.
        for text in ("Salary: 55,000 - 65,000 GBP 37.5 hours per week", "£55,000 - £65,000 37.5 hours per week",
                     "55,000 - 65,000 GBP 40 hours/week", "55,000 - 65,000 GBP 35 hours a week", "55,000 - 65,000 EUR 4 days a week",
                     "Hours: 37.5 per week. Salary: £55,000 - £65,000", "40 hours per week, £55,000 - £65,000"):
            with self.subTest(text):
                found = pay.parse(text)
                self.assertEqual((found.low, found.high), (55000, 65000))
        for text, want, parsed in (
                ("55,000 - 65,000 GBP 5,000 bonus", "55,000 - 65,000 GBP", (55000, 65000, "GBP")),
                ("Salary 55,000 - 65,000 EUR 10,000 bonus", "55,000 - 65,000 EUR", (55000, 65000, "EUR")),
                ("60.000 - 70.000 EUR 5.000 Bonus", "60.000 - 70.000 EUR", (60000, 70000, "EUR")),
                ("55.000 - 65.000 € 5.000 € Bonus", "55.000 - 65.000 €", (55000, 65000, "EUR")),
                ("60k - 70k EUR 5k bonus", "60k - 70k EUR", (60000, 70000, "EUR"))):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
                found = pay.parse(text)
                self.assertEqual((found.low, found.high, found.currency), parsed)
        # The period still counts when it's the range's own, and a period before it in its clause still does.
        self.assertEqual(pay.parse("£25 - £30 per hour, 37.5 hours per week").low, 52000)
        self.assertEqual(pay.parse("Monthly salary: €4.000 - €5.000").low, 48000)
        self.assertEqual(pay.parse("Monthly salary (2026): €4.000 - €5.000").low, 48000)

    def test_a_range_with_its_currency_or_period_after_each_figure(self):
        # None of these was read, though large employers write pay the first way.
        for text, want, parsed in (
                ("The base salary range is 186,400 USD - 291,300 USD.", "186,400 - 291,300 USD", (186400, 291300, "USD")),
                ("$120,000 USD - $150,000 USD", "$120,000 - $150,000 USD", (120000, 150000, "USD")),
                ("Pay: $120,000 CAD to $150,000 CAD", "$120,000 to $150,000 CAD", (120000, 150000, "CAD")),
                ("Gehalt: 60.000 EUR - 80.000 EUR", "60.000 - 80.000 EUR", (60000, 80000, "EUR")),
                ("£50,000 GBP – £60,000 GBP per annum", "£50,000 – £60,000 GBP per annum", (50000, 60000, "GBP")),
                ("Pay is $45 per hour - $60 per hour.", "$45 - $60 per hour", (93600, 124800, "USD")),
                ("$120,000 per year - $150,000 per year", "$120,000 - $150,000 per year", (120000, 150000, "USD")),
                ("$45/hr. - $60/hr.", "$45 - $60/hr", (93600, 124800, "USD")),
                ("$120,000.00/Yr. - $150,000.00/Yr.", "$120,000.00 - $150,000.00/Yr", (120000, 150000, "USD")),
                ("$8,000 USD per month - $10,000 USD per month", "$8,000 - $10,000 USD per month", (96000, 120000, "USD")),
                ("Pay is $45 hourly - $60 hourly", "$45 - $60 hourly", (93600, 124800, "USD")),
                ("Pay is between $45 per hour and $60 per hour.", "$45 - $60 per hour", (93600, 124800, "USD")),
                ("Pay is between 120,000 USD and 150,000 USD.", "120,000 - 150,000 USD", (120000, 150000, "USD"))):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
                for each in (text, want):
                    found = pay.parse(each)
                    self.assertEqual((found.low, found.high, found.currency), parsed)
        # Read as they were, word for word, so a job's stored pay is still what its posting gives.
        for text in ("$45/hr - $60/hr", "120,000 - 150,000 USD", "USD 120,000 - USD 150,000", "$38.46/hr to $48.08/hr", "60.000 € - 80.000 € per year"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), text)

    def test_a_figure_with_other_words_after_it_isnt_the_other_end_of_the_range(self):
        for text, low, high in (("$45 per hour - 40 hours per week", 93600, 93600), ("$45 per hour and $60 per hour on Sundays", 93600, 93600),
                                ("$120,000 per year and 401k", 120000, 120000), ("$45 per hour - $500 per month allowance", 93600, 93600)):
            with self.subTest(text):
                found = pay.parse(text)
                self.assertEqual((found.low, found.high), (low, high))
                self.assertEqual(sources.find_comp(text), "")
        for text in ("Salary: $120,000", "Work 20 hours per week - 30 hours per week", "Travel 2 days a week - 3 days a week",
                     "Revenue of 2,000,000 USD - 4,000,000 USD", "A 10,000 USD - 20,000 USD sign-on bonus", "Grade 12 per hour - 14 per hour"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), "")
        for words in ("186,400 USD - ", "$45 per hour - ", "1 000", "between $45 per hour and "):
            with self.subTest(words):
                assert_linear(self, lambda times, words=words: sources.find_comp(words * times), 2000)

    def test_a_stipend_written_as_a_range_isnt_the_pay(self):
        text = "$1,000 per month to $2,000 per month housing stipend. Salary $90,000 - $100,000 per year"
        self.assertEqual(sources.find_comp(text), "$90,000 - $100,000 per year")
        for text in ("$50 per day - $75 per day per diem.", "$500 per month - $900 per month travel allowance", "$1,000 per month - $2,000 per month (stipend)",
                     "Housing stipend of $1,000 per month to $2,000 per month", "Travel allowance: $500 per month - $900 per month.",
                     "$5,000 USD - $10,000 USD sign-on bonus"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), "")
        # Pay with one of them beside it is still pay.
        for text in ("$45 per hour - $60 per hour plus bonus", "$45 per hour - $60 per hour. Bonuses are paid in March.", "$45 per hour - $60 per hour\nBonus: yes",
                     "Base pay plus bonus: $45 per hour - $60 per hour", "$45 per hour - $60 per hour base salary and a travel allowance"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), "$45 - $60 per hour")

    def test_lever_pay_in_any_currency_is_read_in_it_or_not_at_all(self):
        for currency in ("SEK", "NOK", "DKK", "PLN", "CZK", "ZAR", "CHF", "JPY", "INR"):
            with self.subTest(currency):
                comp = sources._lever_pay({"currency": currency, "interval": "per-year-salary", "min": 120000, "max": 140000})
                self.assertEqual(comp, f"{currency} 120,000 - 140,000 per year")
                found = pay.parse(comp)
                self.assertEqual((found.low, found.high, found.currency), (120000, 140000, currency))
        # A currency Pyrite doesn't know is no pay it can read, never pay in dollars.
        self.assertEqual(sources._lever_pay({"currency": "XYZ", "interval": "per-year-salary", "min": 120000, "max": 140000}), "")

    def test_revenue_budgets_and_funding_are_not_pay(self):
        # #321: a range of millions, or one named for revenue, a budget or funding, came before the salary and won.
        salary = " The base salary range for this role is $90,000 - $120,000 per year."
        for before in ("You'll own a territory worth $2,000,000 - $4,000,000 in annual revenue.",
                       "We raised $10,000,000 - $50,000,000 last year.",
                       "You'll manage a budget of $500,000 to $1,500,000 annually.",
                       "You'll manage a budget of $300,000 - $500,000.",
                       "Own a $400,000 - $600,000 book of business.",
                       "Close deals worth $250,000 - $500,000 each.",
                       "€2.000.000 - €4.000.000 in revenue."):
            with self.subTest(before):
                self.assertEqual(sources.find_comp(before + salary), "$90,000 - $120,000 per year")
        # A figure that size is no one's pay, so it's left unread rather than read as a year's pay of millions.
        self.assertEqual(sources.find_comp("Revenue of $2,000,000 - $4,000,000."), "")
        self.assertEqual(sources.find_comp("$1,000,000 - $2,000,000"), "")
        for text in ("$50 - $100 million in revenue", "USD 50 - 100 million", "$10 - $20M ARR", "€20 - €40 Mio. Umsatz",
                     "Salary $90,000 - $120,000. Funded with $20 - $40 billion"):
            with self.subTest(text):
                self.assertNotIn("0 - ", sources.find_comp(text).replace("$90,000 - $120,000", ""))
        # Pay still reads with the words around it.
        self.assertEqual(sources.find_comp("Annual salary range: $150,000 - $180,000 plus sales commission."), "$150,000 - $180,000 per year")
        self.assertEqual(sources.find_comp("Pay: $95,000 - $125,000. Our revenue grew 40% last year."), "$95,000 - $125,000")

    def test_pay_words_near_a_range_decide_it_not_a_list_of_bans(self):
        # #361: "M-F" isn't millions, and a budget for the hire is the pay.
        for text, want in (("Pay: $20 - $25 per hour M-F, 8am-5pm", "$20 - $25 per hour"),
                           ("Salary: $60,000 - $70,000 M-F schedule", "$60,000 - $70,000"),
                           ("Salary $85,000-$95,000 M - F day shift", "$85,000-$95,000"),
                           ("Hiring budget: $90,000 - $110,000", "$90,000 - $110,000"),
                           ("Budget for this role: $130,000 - $160,000", "$130,000 - $160,000"),
                           ("Contract rate budget: $80 - $100/hr", "$80 - $100/hr")):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), want)
        # A range in the middle of a sentence about spend, grants or projects gives way to one labelled as pay...
        salary = " The salary range for this role is $120,000 - $140,000 per year."
        for before in ("You will manage $250,000 - $400,000 in annual cloud spend.", "Projects valued at $200,000 - $600,000.",
                       "Typical grants of $250,000 - $500,000 per year.", "Oversee $400,000 - $800,000 in annual vendor costs.",
                       "Our customers save $200,000 - $400,000 per year.", "Raise $250,000 - $750,000 from donors each year.",
                       "Responsible for a P&L of $500,000 - $900,000."):
            with self.subTest(before):
                self.assertEqual(sources.find_comp(before + salary), "$120,000 - $140,000 per year")
                # ...and, with none, is left unread when the words around it name what it is.
                self.assertEqual(sources.find_comp(before), "")
        # A range on a line of its own, or after a short label, is still the first, as it always was.
        self.assertEqual(sources.find_comp("$150,000 - $180,000 USD\nCanada salary: CA$140,000 - CA$160,000"),
                         "$150,000 - $180,000 USD")
        self.assertEqual(sources.find_comp("Senior: $100,000 - $120,000\nStaff: $130,000 - $150,000", "Staff Engineer"),
                         "$130,000 - $150,000")
        self.assertEqual(sources.find_comp("Compensation\n$120,000 - $140,000 plus quarterly sales commission"),
                         "$120,000 - $140,000")
        self.assertEqual(sources.find_comp("We offer $120,000 - $140,000 depending on experience."), "$120,000 - $140,000")
        self.assertEqual(sources.find_comp("The US range for this role is $150,000 - $180,000. Canada salary range: CA$140,000 - "
                                           "CA$160,000"), "$150,000 - $180,000")
        self.assertEqual(sources.find_comp("Compensation\n\n$120,000 - $140,000 plus quarterly sales commission"),
                         "$120,000 - $140,000")
        self.assertEqual(sources.find_comp("Grants Manager: $60,000 - $70,000"), "$60,000 - $70,000")
        for text in ("$90,000 - $110,000 plus profit sharing", "$120,000 - $140,000 plus equity worth more"):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text), text.split(" plus")[0])
        # A sign after both figures trails them, whatever number comes next.
        self.assertEqual(sources.find_comp("Gehalt: 60.000 € - 70.000 € 13 Gehälter"), "60.000 € - 70.000 €")
        self.assertEqual((pay.parse("60.000 € - 70.000 € 13 Gehälter").low, pay.parse("60.000 € - 70.000 € 13 Gehälter").high),
                         (60000, 70000))

    def test_lever_pay_in_another_currency_is_written_in_its_own(self):
        for currency, written in (("eur", "€50,000 - €60,000 EUR per year"), ("GBP", "£50,000 - £60,000 GBP per year"),
                                  ("USD", "$50,000 - $60,000 USD per year"), ("AUD", "A$50,000 - A$60,000 AUD per year")):
            with self.subTest(currency):
                comp = sources._lever_pay({"currency": currency, "interval": "per-year-salary", "min": 50000, "max": 60000})
                self.assertEqual(comp, written)
                self.assertEqual(pay.parse(comp).currency, currency.upper())

    def test_pay_missed_when_found_is_read_from_the_description(self):
        job = {"comp": "", "description": "Pay is between $132,000 and $198,000.", "title": "Manager"}
        self.assertEqual(signals.comp_for(job), "$132,000 - $198,000")
        self.assertEqual(signals.comp_for({**job, "comp": "$257K – $285K • Offers Equity"}), "$257K – $285K • Offers Equity")
        older = {"comp": "$12,000 - $15,000", "description": "Pays $12,000 - $15,000 per month.", "title": ""}
        self.assertEqual(signals.comp_for(older), "$12,000 - $15,000 per month")
        # Revenue taken for the pay when it was found gives way to the salary the description gives, or to none.
        revenue = {"comp": "$2,000,000 - $4,000,000", "title": "",
                   "description": "A territory worth $2,000,000 - $4,000,000 in revenue. Base salary $90,000 - $120,000."}
        self.assertEqual(signals.comp_for(revenue), "$90,000 - $120,000")
        self.assertEqual(signals.comp_for({**revenue, "description": "Revenue of $2,000,000 - $4,000,000."}), "")


class PayForEachPlace(Base):
    """A posting open in several places gives the pay for each, as some states' laws ask. The first was read whatever place
    the job is in, so Pay at least hid one that pays enough where you are."""
    TWO = "Salary range: $70,000 - $80,000 in Texas; $95,000 - $115,000 in Wisconsin."

    def test_the_range_for_the_postings_own_place(self):
        for text, place, want in (
                (self.TWO, "Madison, WI", "$95,000 - $115,000"), (self.TWO, "Austin, Texas, United States", "$70,000 - $80,000"),
                ("Pay:\nTexas: $70,000 - $80,000\nWisconsin: $95,000 - $115,000", "Madison, WI", "$95,000 - $115,000"),
                ("$70,000 - $80,000 (TX), $95,000 - $115,000 (WI)", "US-WI-Madison", "$95,000 - $115,000"),
                ("The range is $70,000 - $80,000 for candidates in Texas or Ohio. It is $95,000 - $115,000 for those in Iowa, Illinois and Wisconsin.",
                 "Madison, WI", "$95,000 - $115,000"),
                ("We pay $70,000 - $80,000 in Texas, and $95,000 - $115,000 in Wisconsin.", "Madison, WI", "$95,000 - $115,000"),
                ("$110,000 - $140,000 in the United States; $95,000 - $115,000 in Canada", "Madison, WI", "$110,000 - $140,000"),
                ("$110,000 - $140,000 in the United States; $95,000 - $115,000 in Canada", "Toronto, Canada", "$95,000 - $115,000"),
                ("$110,000 - $140,000 in the US; $95,000 - $115,000 in Wisconsin", "Madison, WI", "$95,000 - $115,000"),
                ("$70,000 - $80,000 in Seattle, Washington; $95,000 - $115,000 in Washington, D.C.", "Seattle, WA", "$70,000 - $80,000"),
                ("$50 - $60 per hour in Texas; $70 - $80 per hour in Wisconsin", "Madison, WI", "$70 - $80 per hour"),
                *((text, "Madison, WI", "$95,000 - $115,000") for text in (
                    "The pay range is $70,000 - $80,000 in Texas and $95,000 - $115,000 in Wisconsin.",
                    "The pay range is $70,000 - $80,000 (Texas) and $95,000 - $115,000 (Wisconsin).",
                    "The pay range is $70,000 - $80,000 in Texas or $95,000 - $115,000 in Wisconsin.",
                    "The pay range is $70,000 - $80,000 for candidates in Texas while it's $95,000 - $115,000 for those in Wisconsin.",
                    "The pay range is $70,000 - $80,000 in Texas / $95,000 - $115,000 in Wisconsin.",
                    "The pay range is $70,000 - $80,000. For candidates in Wisconsin, the pay range is $95,000 - $115,000.",
                    "Austin: $70,000 - $80,000\nMadison: $95,000 - $115,000",
                    "The pay range is $70,000 - $80,000 in Austin and $95,000 - $115,000 in Madison.")),
                ("San Francisco Bay Area: $150,000 - $180,000\nAll other US locations: $80,000 - $95,000", "San Francisco, CA", "$150,000 - $180,000")):
            with self.subTest(text=text, place=place):
                self.assertEqual(sources.find_comp(text, "Firmware Engineer", place), want)

    def test_else_the_lowest_to_the_highest(self):
        both = "$70,000 - $115,000"
        for text, place, want in ((self.TWO, "Remote", both), (self.TWO, "", both), (self.TWO, "Boston, MA", both), (self.TWO, "Madison, WI | Austin, TX", both),
                                  ("$95,000 - $115,000 in California; $70,000 - $80,000 in all other locations", "Madison, WI", both),
                                  ("San Francisco Bay Area: $150,000 - $180,000\nAll other US locations: $80,000 - $95,000", "Madison, WI", "$80,000 - $180,000"),
                                  ("San Francisco Bay Area: $95,000 - $115,000\nAustin: $70,000 - $80,000", "Madison, WI", both),
                                  ("The pay range is $95,000 - $115,000 in Austin and $70,000 - $80,000 in Denver.", "Madison, WI", both),
                                  ("The pay range is $95,000 - $115,000. For candidates in Texas, the pay range is $70,000 - $80,000.", "Madison, WI", both),
                                  ("Zone 1: $70,000 - $80,000; Zone 2: $95,000 - $115,000", "Madison, WI", both),
                                  ("$95,000 - $115,000 in California; $70,000 - $80,000 outside California", "San Jose, CA", "$95,000 - $115,000"),
                                  ("$50 - $60 per hour in Texas; $70 - $80 per hour in Ohio", "Madison, WI", "$50 - $80 per hour")):
            with self.subTest(text=text, place=place):
                self.assertEqual(sources.find_comp(text, "Firmware Engineer", place), want)

    def test_what_isnt_a_range_for_each_place_reads_as_it_did(self):
        first = "$70,000 - $80,000"
        for text, title, want in (
                ("Engineer: $70,000 - $80,000; Senior: $95,000 - $115,000", "Firmware Engineer", first),
                ("Senior: $70,000 - $80,000 in Texas; Staff: $95,000 - $115,000 in Wisconsin", "Firmware Engineer", first),
                ("Senior: $70,000 - $80,000 in Texas; Staff: $95,000 - $115,000 in Wisconsin", "Staff Engineer", "$95,000 - $115,000"),
                ("$70,000 - $80,000 in Texas. Sign-on bonus: $10,000 - $20,000 in Wisconsin.", "Firmware Engineer", first),
                ("$70,000 - $80,000 in Texas. Relocation stipend of $5,000 - $10,000 for Wisconsin.", "Firmware Engineer", first),
                ("Base: $70,000 - $80,000 in Texas; with commission: $95,000 - $115,000 in Texas", "Firmware Engineer", first),
                ("Salary: $70,000 - $80,000 in Texas. You will manage $250,000 - $400,000 in Ohio.", "Firmware Engineer", first),
                ("Firmware Engineer: $70,000 - $80,000; Controls Engineer: $95,000 - $115,000", "Firmware Engineer", first),
                ("The base salary range is $70,000 - $80,000 for Level 4, and $95,000 - $115,000 for Level 5.", "Firmware Engineer", first),
                ("Level 4: $70,000 - $80,000; Level 5: $95,000 - $115,000", "Firmware Engineer", first),
                ("Base: $70,000 - $80,000; Target pay: $95,000 - $115,000", "Firmware Engineer", first),
                ("Pay: $70,000 - $80,000. The pay for this role was $95,000 - $115,000.", "Firmware Engineer", first),
                ("$70,000 - $80,000 in Texas; CA$95,000 - CA$115,000 in Ontario, Canada", "Firmware Engineer", first)):
            with self.subTest(text):
                self.assertEqual(sources.find_comp(text, title, "Madison, WI"), want)

    def test_one_stored_with_the_first_range_reads_by_its_place_now(self):
        job = {"title": "Firmware Engineer", "location": "Madison, WI", "description": self.TWO, "comp": "$70,000 - $80,000", "source_key": "lever:acme"}
        self.assertEqual(signals.comp_for(job), "$95,000 - $115,000")
        # What the board itself gave, or you put on one you added, stays.
        self.assertEqual(signals.comp_for({**job, "comp": "$75,000 - $85,000"}), "$75,000 - $85,000")
        self.assertEqual(signals.comp_for({**job, "source_key": "manual"}), "$70,000 - $80,000")

    def test_one_you_add_keeps_its_places_pay(self):
        job = postings.add_manual_job(self.conn, CFG, "Kestrel Controls", "Firmware Engineer", "", "Madison, WI", self.TWO)
        self.assertEqual(store.get_job(self.conn, job)["comp"], "$95,000 - $115,000")
        shown = next(one for one in server.build_state(self.conn, CFG)["jobs"] if one["id"] == job)
        self.assertEqual((shown["pay_low"], shown["pay_high"]), (95_000, 115_000))


class SkillAges(unittest.TestCase):
    def test_an_ask_longer_than_the_skill_has_existed(self):
        found = skillage.asks("Requirements: 8+ years of experience building AI agents and LLM-based workflows.", TODAY)
        self.assertEqual([(a.skill.name, a.years, a.impossible) for a in found], [("AI agents", 8, True)])
        self.assertIn("Nobody meets that", skillage.describe(found[0]))

    def test_an_ask_within_the_skills_life(self):
        found = skillage.asks("5+ years of hands-on experience with large language models.", TODAY)
        self.assertEqual([(a.skill.name, a.impossible) for a in found], [("large language models", False)])
        self.assertIn("of its whole life", skillage.describe(found[0]))

    def test_the_skill_can_come_before_the_years(self):
        found = skillage.asks("Experience with Kubernetes (5+ years). Python required.", TODAY)
        self.assertEqual([a.skill.name for a in found], ["Kubernetes"])

    def test_years_of_something_broad_dont_land_on_a_skill_named_after_it(self):
        self.assertEqual(skillage.asks("8+ years of software engineering experience, including LLM agents.", TODAY), [])
        self.assertEqual(skillage.asks("We use LLMs daily. 8 years of software experience.", TODAY), [])
        self.assertEqual(skillage.asks("A company 25 years old.", TODAY), [])

    def test_ranges_and_spelled_numbers_count_from_the_bottom(self):
        found = {a.skill.name: a.years for a in skillage.asks("3-5 years of Rust; five (5) years of experience with React.js.", TODAY)}
        self.assertEqual(found, {"Rust": 3, "React": 5})

    def test_unknown_phrases_are_what_research_could_date(self):
        self.assertEqual(skillage.unknown_phrases("10+ years of experience with distributed storage systems and RDMA"),
                         ["distributed storage"])
        self.assertEqual(skillage.unknown_phrases("10+ years of professional software engineering experience"), [])

    def test_a_note_that_only_restates_an_impossible_ask(self):
        self.assertTrue(skillage.only_restates("The posting requires 8+ years of AI agents; the record shows one.", TODAY))
        self.assertFalse(skillage.only_restates("The posting requires 5+ years of large language models.", TODAY))
        self.assertFalse(skillage.only_restates("Requires US citizenship.", TODAY))

    def test_research_keeps_only_dated_answers_it_found_a_source_for(self):
        answer = json.dumps({"skills": [
            {"phrase": "rdma", "name": "RDMA", "kind": "dated", "since": "2000-10", "basis": "x", "source": "https://example.org/rdma"},
            {"phrase": "made up", "name": "X", "kind": "dated", "since": "2020-01", "basis": "x", "source": "https://example.org/nowhere"},
            {"phrase": "distributed storage", "kind": "general"},
            {"phrase": "not asked", "kind": "general"},
        ]})
        kept = skillage.vet(answer, ["rdma", "made up", "distributed storage"], {"https://example.org/rdma"}, TODAY)
        self.assertEqual({k: v["kind"] for k, v in kept.items()}, {"rdma": "dated", "made up": "unknown", "distributed storage": "general"})

    def test_researched_skills_are_used_and_not_asked_about_again(self):
        path = skillage.learned_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        path.write_text(json.dumps({"phrases": {
            "frobnicator": {"kind": "dated", "name": "Frobnicator", "since": "2024-01", "basis": "Released.", "source": "https://e.org"},
            "distributed storage": {"kind": "general"},
        }}), encoding="utf-8")
        found = skillage.asks("5+ years of experience with the Frobnicator platform.", TODAY)
        self.assertEqual([(a.skill.name, a.impossible) for a in found], [("Frobnicator", True)])
        self.assertEqual(skillage.to_research(["10+ years of distributed storage", "3+ years of Quuxify"]), ["quuxify"])

    def test_a_second_write_in_the_same_moment_is_read(self):
        # #902: the file was known by its time alone, and two writes a moment apart can have the same time.
        path = skillage.learned_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        asks = "5+ years of experience with the Gizmotron platform."
        when = None
        for name, found in (("Something else entirely", []), ("Gizmotron", ["Gizmotron"])):
            path.write_text(json.dumps({"phrases": {name.lower(): {"kind": "dated", "name": name, "since": "2024-01", "basis": "Released.",
                                                                    "source": "https://e.org"}}}), encoding="utf-8")
            when = when or path.stat().st_mtime_ns
            os.utime(path, ns=(when, when))
            with self.subTest(name):
                self.assertEqual([skill.name for skill in skillage.known() if skill.name == "Gizmotron"], found)
                self.assertEqual(skillage.signals(asks, TODAY)["impossible_asks"], found)

    def test_the_prompt_section_says_not_to_count_it(self):
        text = skillage.prompt_section(skillage.signals("8+ years of AI agents.", TODAY))
        self.assertIn("How old the skills it asks for are", text)
        self.assertIn("isn't the candidate's gap", text)
        self.assertEqual(skillage.prompt_section({}), "")


class Rarity(unittest.TestCase):
    def ctx(self, local: dict[str, int], watched: int = 60) -> signals.Context:
        return signals.Context(TODAY, {}, Counter(local), watched, 5)

    def job(self, **kw) -> dict[str, Any]:
        return {"track": "AI systems", "location_kind": "local", "first_seen": TODAY.isoformat(), **kw}

    def test_a_local_role_few_others_share(self):
        found = signals.rarity(self.job(), CFG, self.ctx({"AI systems": 2}))
        self.assertTrue(found["rare"])
        self.assertEqual(found["rare_reason"], "only 1 other AI systems role near you in 90 days")
        self.assertFalse(signals.rarity(self.job(), CFG, self.ctx({"AI systems": 4}))["rare"])

    def test_never_for_remote_roles_or_before_there_is_history(self):
        self.assertFalse(signals.rarity(self.job(location_kind="remote"), CFG, self.ctx({}))["rare"])
        self.assertFalse(signals.rarity(self.job(), CFG, self.ctx({}, watched=5))["rare"])


class OnTheDashboard(Base):
    def test_the_job_carries_the_signals_and_its_priority_counts_them(self):
        self.conn.execute("INSERT INTO runs (started_at) VALUES (?)", ((date.today() - timedelta(days=60)).isoformat(),))
        for n in range(5):  # Remote, so they set the going rate without making the local one any less rare.
            self.add(source_id=f"peer{n}", status="passed", track="AI systems", title="Staff AI Engineer",
                     location_kind="remote", comp="$240,000 - $280,000")
        job = self.add(track="AI systems", title="Staff AI Engineer", location_kind="local", comp="$160,000 - $200,000",
                       description="8+ years of experience building AI agents.")
        found = server._enrich(store.get_job(self.conn, job), CFG, date.today().isoformat(),
                               context=signals.context(self.conn, CFG, date.today()))
        self.assertEqual(found["impossible_asks"], ["AI agents"])
        self.assertTrue(found["rare"])
        self.assertIn("Pays under the going rate", [s["label"] for s in found["pay_signs"]])
        self.assertTrue(any(reason.startswith("Rare near you") for reason in found["freshness_reasons"]))
        self.assertTrue(any(reason.startswith("Pay ") for reason in found["freshness_reasons"]))

    def test_local_jobs_wait_to_be_judged_whatever_remote_ones_pay(self):
        # #757's probe: 25 remote postings at the national rate and 6 local ones, which used to be refused every one.
        for number in range(25):
            self.add(source_id=f"far{number}", track="T", title="Senior Firmware Engineer", location_kind="remote", comp="$180,000 - $220,000")
        near = [self.add(source_id=f"near{number}", track="T", title="Senior Firmware Engineer", location_kind="local",
                         comp="$120,000 - $145,000") for number in range(6)]
        poor = self.add(source_id="poor", track="T", title="Senior Firmware Engineer", location_kind="local", comp="$70,000 - $80,000")
        self.conn.commit()
        waiting = {job["id"] for job in pipeline.queue(self.conn, CFG, limit=100)["to_triage"]}
        self.assertLessEqual(set(near), waiting)
        self.assertNotIn(poor, waiting)  # Far under what's paid near home too.

    def test_a_place_that_may_be_yours_is_never_refused_over_remote_pay(self):
        # #757: "Madison" and "2 Locations" may be home, so remote pay can't refuse them. A place that relocation alone keeps
        # is somewhere else, and gains nothing.
        cfg = {**CFG, "location": {**CFG["location"], "places": ["Madison, WI"], "local": [], "local_exact": [], "accept_relocation": True}}
        for number in range(25):
            self.add(source_id=f"far{number}", track="T", title="Senior Firmware Engineer", location_kind="remote", comp="$180,000 - $220,000")
        spared = ("Madison", "Hybrid - Madison", "Madison HQ", "Madison, United States", "", " ", "2 Locations", "1 location", "Multiple Locations",
                  "Hybrid", "On-site | Hybrid", "United States", "Hybrid, US")
        refused = ("Austin, TX", "Austin", "Hybrid - Austin", "Madison, IN", "Madison | Austin", "Texas", "Hybrid - TX", "Toronto, Canada", "Canada",
                   "Dublin", "2 Locations in Texas")
        for place in (*spared, *refused):
            with self.subTest(place):
                self.assertEqual(score.classify_location(place, "", cfg), "unknown")
                job = self.add(source_id=f"at {place}", track="T", title="Senior Firmware Engineer", location=place, location_kind="unknown",
                               comp="$120,000 - $145,000")
                found = server.job_detail(self.conn, job, cfg)
                self.assertEqual((found["pay_too_low"], found["pay_points"]), (place in refused, -15 if place in refused else -5))
                self.assertEqual(pipeline.worth_judging(found), place in spared)
                self.assertFalse([reason for reason in found["freshness_reasons"] if "home" in reason or "area" in reason])
        other = self.add(source_id="other", track="T", title="Senior Firmware Engineer", location="Madison", location_kind="unknown",
                          comp="$120,000 - $145,000", description="Our Madison, IN plant needs you.")
        self.assertTrue(server.job_detail(self.conn, other, cfg)["pay_too_low"])

    def test_a_place_that_may_be_yours_is_compared_with_every_local_posting(self):
        # It isn't one of them, so a local posting with the same middle isn't left out as if it were the posting itself.
        like = [{"comp": "$120,000 - $145,000", "track": "T", "level": "mid", "location_kind": "local"}] * 5
        far = [{"comp": "$180,000 - $220,000", "track": "T", "level": "mid", "location_kind": "remote"}] * 25
        for comp, too_low in (("$120,000 - $145,000", False), ("$60,000 - $70,000", True)):
            rows = [*like, *far, {"comp": comp, "track": "T", "level": "mid", "location_kind": "unknown"}]
            judged = pay.judge(comp, "T", "mid", {}, pay.peers(rows), counted=True, maybe_local=True)
            self.assertEqual((judged["pay_too_low"], bool(judged["pay_signs"])), (too_low, too_low))

    def test_a_decision_within_the_window_is_on_the_to_do_list(self):
        soon = date.today() + timedelta(days=4)
        job = self.add(description=f"Applications accepted until {spelled(soon)}.")
        state = server.build_state(self.conn, CFG)
        order = next(o for o in state["orders"] if o["job_id"] == job)
        self.assertEqual(order["kind"], "Closing soon")
        self.assertEqual(order["rank"], store.TODO_BLOCKED)  # With blocked drafts, right after Send (#589).
        self.assertIn("Decide now", order["detail"])


class InThePrompts(unittest.TestCase):
    def test_triage_hears_about_the_deadline_pay_rarity_and_skill_ages(self):
        marks = {"deadline": "2026-11-12", "days_to_deadline": 4, "deadline_firm": True, "rare": True,
                 "rare_reason": "no other AI systems roles near you in 90 days",
                 "pay_signs": [{"label": "Too low to bother", "tone": "bad", "detail": "Even the top is under 75% of the norm."}],
                 **skillage.signals("8+ years of AI agents.", TODAY)}
        text = daily.markings(marks)
        for said in ("Deadline: Nov 12, in 4 days", "Pay: Too low to bother", "Rare near the candidate", "How old the skills"):
            self.assertIn(said, text)

    def test_tailoring_hears_about_skill_ages(self):
        row = {"company": "Acme", "title": "Staff Engineer", "description": "8+ years of AI agents."}
        with mock.patch.object(daily.claude_code, "files_section", return_value=""):
            text = daily.tailor_prompt(row, "applications/acme", CFG)
        self.assertIn("How old the skills it asks for are", text)


if __name__ == "__main__":
    unittest.main()
