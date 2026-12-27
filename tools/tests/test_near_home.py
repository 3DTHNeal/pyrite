"""Jobs near home come first: points in Priority, and up to half of each run's judging kept for them (#756)."""
import json
import subprocess
import unittest
from datetime import date, timedelta
from unittest import mock

from support import CFG, Base  # Also sets up the throwaway workspace every path points into.

from pyrite import claude_code, daily, options, pipeline, score, server, signals, store
from test_settings import SettingsBase

GOOD = '{"fit": "skip", "reason": "Wrong field."}'


def config(points=None, **run):
    fresh = {key: value for key, value in CFG["freshness"].items() if key != "near_points"}
    return {**CFG, "freshness": fresh if points is None else {**fresh, "near_points": points}, "run": {**CFG["run"], **run}}


class NearBase(Base):
    def post(self, name, kind="local", days=1, score=80, **more):
        day = (date.today() - timedelta(days=days)).isoformat()
        return self.add(source_id=name, company=name, location_kind=kind, score=score, posted_at=day, first_posted_at=day,
                        **{"location": "Madison, WI" if kind == "local" else "Remote - US", **more})

    def probe(self):
        """The systems review's line: 25 fresh remote postings, and 6 local ones ten days old."""
        remote = [self.post(f"far{n}", "remote", score=80) for n in range(25)]
        near = [self.post(f"near{n}", days=10, score=85) for n in range(6)]
        self.conn.commit()
        return remote, near

    def judged(self, cfg, limit=None):
        return [job["id"] for job in pipeline.queue(self.conn, cfg, limit)["to_triage"]]

    def read(self, job_id, cfg):
        return signals.read(dict(store.get_job(self.conn, job_id)), cfg, signals.context(self.conn, cfg, date.today()), None)


class Line(NearBase):
    def test_being_near_home_earns_points_that_priority_shows(self):
        near, far = self.post("near"), self.post("far", "remote")
        for points, said in ((None, "In your area +15"), (20, "In your area +20")):
            with self.subTest(points=points):
                cfg = config(points)
                self.assertIn(said, self.read(near, cfg)["signal_reasons"])
                self.assertEqual(self.read(near, cfg)["near_points"], points or signals.NEAR_POINTS)
                self.assertFalse([reason for reason in self.read(far, cfg)["signal_reasons"] if "In your area" in reason])
        job = server.job_detail(self.conn, near, config())
        self.assertIn("In your area +15", job["freshness_reasons"])

    def test_a_place_you_listed_far_from_home_isnt_called_near_it(self):
        # A place under `places` is your area however far it is from home, and it earns the same.
        cfg = {**config(), "location": {**CFG["location"], "home": "Madison, WI", "radius_miles": 25, "places": ["Madison, WI", "Indianapolis, IN"]}}
        self.assertEqual(score.classify_location("Indianapolis, IN", "", cfg), "local")
        job = server.job_detail(self.conn, self.add(location="Indianapolis, IN", location_kind="local"), cfg)
        self.assertGreater(job["miles"], 200)
        self.assertIn("In your area +15", job["freshness_reasons"])
        self.assertNotIn("near home", json.dumps(job).lower())

    def test_no_points_once_its_sent_nor_with_the_setting_at_0(self):
        near, sent = self.post("near"), self.post("sent", status="applied", applied_at=store.now())
        for name, job_id, cfg in (("sent", sent, config()), ("off", near, config(0)), ("below 0", near, config(-5))):
            with self.subTest(name):
                self.assertEqual(self.read(job_id, cfg)["near_points"], 0)
                self.assertNotIn("In your area", " ".join(self.read(job_id, cfg)["signal_reasons"]))

    def test_every_local_posting_in_the_probe_is_judged_in_the_first_run(self):
        _, near = self.probe()
        line = self.judged(config(triage_per_day=20))
        self.assertEqual((line[:6], len(line)), (near, 20))

    def test_at_most_half_is_kept_and_a_strong_local_one_past_it_still_gets_in_by_priority(self):
        for n in range(8):
            self.post(f"far{n}", "remote", score=80)
        old = [self.post(f"old{n}", days=60, score=60) for n in range(8)]
        self.assertEqual([job in old for job in self.judged(config(triage_per_day=7))], [True] * 3 + [False] * 4)
        best = [self.post(f"best{n}", score=95) for n in range(5)]
        self.assertEqual(self.judged(config(triage_per_day=6))[:5], best)  # A floor, never a cap.

    def test_your_picks_added_postings_and_near_deadlines_still_go_first(self):
        _, near = self.probe()
        soon = f"Applications close {(date.today() + timedelta(days=2)).isoformat()}. Firmware."
        closing = self.post("closing", "remote", score=50, description=soon)
        added = self.post("added", "remote", score=50, source_key="manual")
        picked = self.post("picked", "remote", score=50, priority=1)
        line = self.judged(config(triage_per_day=8))
        self.assertEqual(line[:3], [picked, added, closing])
        self.assertEqual((line[3:7], line[7] in near), (near[:4], False))
        # They can fill the run, and the kept places never push one of them out.
        self.assertEqual(self.judged(config(triage_per_day=3)), [picked, added, closing])

    def test_0_keeps_no_places_and_unused_ones_go_back(self):
        remote, near = self.probe()
        self.assertFalse(set(self.judged(config(0, triage_per_day=20))) & set(near))
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE location_kind = 'local'")
        self.assertEqual(sorted(self.judged(config(triage_per_day=20))), sorted(set(remote) & set(self.judged(config(triage_per_day=20)))))
        self.assertEqual(len(self.judged(config(triage_per_day=20))), 20)

    def test_a_remote_role_in_your_town_isnt_taken_as_near_you(self):
        # The board says it's remote apart from the place (#851), so neither its pay nor its card is read as your area's.
        cfg = config(triage_per_day=20)
        cfg["location"] = {"local": [], "local_exact": [], "places": ["Columbus, OH"], "accept_remote": False, "accept_relocation": True}
        for workplace, near in (("", True), ("remote", False)):
            with self.subTest(workplace), mock.patch.object(signals.pay, "judge", wraps=signals.pay.judge) as judge:
                job = self.post(f"c{workplace}", "unknown", location="Columbus", workplace=workplace, comp="$150,000 - $170,000")
                self.read(job, cfg)
                self.assertIs(judge.call_args.args[-1], near)
                line = pipeline.queue(self.conn, cfg, None)["to_triage"]
                self.assertIs(next(row for row in line if row["id"] == job)["your_town"], near)

    def test_your_town_with_no_state_takes_the_kept_places_local_ones_leave(self):
        # "Madison" alone may be another Madison, so it earns no points, but it isn't left waiting behind every remote one.
        remote = [self.post(f"far{n}", "remote") for n in range(25)]
        near = self.post("near", days=10)
        towns = [self.post(f"town{n}", "unknown", days=10, score=60 - n, location=place)
                 for n, place in enumerate(("Madison", "Madison HQ", "Greater Madison Area"))]
        other = [self.post(f"other{n}", "unknown", days=10, score=70, location=place)
                 for n, place in enumerate(("2 Locations", "Austin", "Austin, TX", "Madison | Austin", ""))]
        cfg = {**config(triage_per_day=6), "location": {**CFG["location"], "places": ["Madison, WI"]}}
        self.assertEqual(self.judged(cfg)[:3], [near, *towns[:2]])
        self.assertTrue(set(self.judged(cfg)[3:]) <= set(remote))
        self.assertFalse(set(self.judged({**cfg, "run": {**cfg["run"], "triage_per_day": 20}})) & set(other))
        self.assertNotIn("In your area", " ".join(self.read(towns[0], cfg)["signal_reasons"]))
        off = {**cfg, "freshness": config(0)["freshness"]}
        self.assertFalse(set(self.judged(off)) & {near, *towns})

    def test_a_small_line_judges_what_it_can(self):
        remote, near = self.probe()
        self.assertEqual(self.judged(config(triage_per_day=0)), [])
        self.assertEqual(len(self.judged(config(triage_per_day=1))), 1)
        self.assertEqual(sorted(self.judged(config(), limit=1000)), sorted(remote + near))

    def test_a_local_posting_no_run_can_judge_takes_no_kept_place(self):
        _, near = self.probe()
        self.conn.execute("UPDATE jobs SET description = '' WHERE id IN (?, ?)", near[:2])
        self.assertEqual(self.judged(config(triage_per_day=20))[:4], near[2:])


class ToMoveFor(NearBase):
    """Jobs outside your area: a deadline moves one past others like it, not past a local one, and a few of the best are
    judged each day (#848)."""
    SOON = "Applications close {day}. Firmware."

    def far(self, name, soon=False, **more):
        close = {"description": self.SOON.format(day=(date.today() + timedelta(days=2)).isoformat())} if soon else {}
        return self.post(name, score.ELSEWHERE, **{"location": "Austin, TX", "score": 60, **close, **more})

    def test_a_deadline_moves_a_far_one_only_past_others_not_near_you(self):
        near = [self.post(f"near{n}", score=70 - n) for n in range(6)]
        remote = [self.post(f"remote{n}", "remote", score=95) for n in range(3)]
        weak = self.far("weak", soon=True, score=40)
        line = self.judged(config(triage_per_day=50))
        self.assertEqual(line[:7], [*near, weak], "it's one of the best far ones, but after every local one")
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE location_kind = 'local'")
        self.assertEqual(self.judged(config(triage_per_day=2)), [weak, remote[0]])

    def test_a_weak_far_one_with_a_deadline_doesnt_take_a_local_ones_place(self):
        near = [self.post(f"near{n}", score=70) for n in range(4)]
        self.far("weak", soon=True, score=40)
        self.assertEqual(sorted(self.judged(config(triage_per_day=2))), near[:2])
        # A local one's own deadline, a remote one's, and your picks go first as ever.
        closing = self.post("closing", "remote", score=40, description=self.SOON.format(day=(date.today() + timedelta(days=2)).isoformat()))
        picked = self.far("picked", soon=True, priority=1)
        added = self.far("added", source_key="manual")
        self.assertEqual(self.judged(config(triage_per_day=4))[:3], [picked, added, closing])

    def test_the_best_far_ones_are_judged_and_take_the_last_places_not_near_you(self):
        near = [self.post(f"near{n}", score=70) for n in range(5)]
        remote = [self.post(f"remote{n}", "remote", score=95) for n in range(20)]
        far = [self.far(f"far{n}", days=30, score=50 + n) for n in range(5)]
        line = self.judged(config(triage_per_day=8))
        self.assertEqual(line[:6], [*near[:4], far[4], far[3]])
        self.assertEqual(len(set(line) & set(remote)), 2)
        for places, share in ((0, 0), (1, 0), (2, 0), (3, 1), (5, 1), (6, 2), (50, 5)):
            with self.subTest(places=places):
                line = self.judged(config(triage_per_day=places)) if places else pipeline.judging_line([], config(), 0)
                self.assertEqual(len(line), min(places, 30))
                self.assertEqual(len(set(line) & set(far)), share)

    def test_with_the_setting_at_0_a_deadline_counts_the_same_anywhere(self):
        for n in range(4):
            self.post(f"near{n}", score=70)
        weak = self.far("weak", soon=True, score=40)
        self.assertEqual(self.judged(config(0, triage_per_day=2))[0], weak)

    def days(self, cfg, days=8):
        """The day each posting is judged on, as `days` of new ones come in: more than a run takes, most of them remote."""
        for n in range(30):
            self.far(f"wait{n}", days=5, score=55 + n % 10)
        when = {}
        strong = self.far("strong", days=5, score=97)
        for day in range(days):
            for n in range(4):
                self.post(f"near{day}-{n}", days=0, score=70 + n)
            for n in range(10):
                self.post(f"remote{day}-{n}", "remote", days=0, score=75 + n)
            self.far(f"soon{day}", soon=True, days=0, score=45)
            for job in self.judged(cfg):
                when[job] = day
                self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (job,))
        near = {row["id"]: (when.get(row["id"]), int(row["source_id"][4:].split("-")[0]))
                for row in self.conn.execute("SELECT id, source_id FROM jobs WHERE location_kind = 'local'")}
        return when.get(strong), near

    def test_over_eight_days_the_strong_far_one_is_judged_in_its_first_week_and_local_ones_the_day_they_come(self):
        strong, near = self.days(config(triage_per_day=8))
        self.assertIsNotNone(strong)
        self.assertLess(strong, 7)
        self.assertEqual({judged - came for judged, came in near.values()}, {0})

    def test_a_draft_isnt_written_ahead_of_a_local_one_for_its_deadline(self):
        made = {name: self.post(name, status="shortlisted", fit="good", score=70) for name in ("near", "near2")}
        made["remote"] = self.post("remote", "remote", status="shortlisted", fit="strong", score=60, days=40)
        made["far"] = self.far("far", soon=True, status="shortlisted", fit="good", score=60)
        names = {number: name for name, number in made.items()}

        def line(cfg):
            return [names[job["id"]] for job in pipeline.queue(self.conn, cfg)["to_tailor"]]
        self.assertEqual(line(config(tailor_per_day=9)), ["remote", "near", "near2", "far"])
        self.assertEqual(line(config(0, tailor_per_day=9))[0], "far")
        state = server.build_state(self.conn, config(tailor_per_day=9))
        placed = {names[job["id"]]: job["queue_place"] for job in state["jobs"] if job.get("queue_place")}
        self.assertEqual(sorted(placed, key=lambda name: placed[name]), ["remote", "near", "near2", "far"], "In line numbers them so too")
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE location_kind = 'local'")
        self.assertEqual(line(config(tailor_per_day=9)), ["far", "remote"])


class Report(NearBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(claude_code, "run_process", side_effect=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.reply = GOOD

    def answer(self, cmd, input=None, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=self.reply, stderr="")

    def test_the_field_report_says_how_many_were_in_your_area(self):
        self.probe()
        cfg = config(triage_per_day=20)
        self.assertIn("Of those, 6 were in your area.", daily.run(self.conn, cfg, claude="claude"))
        self.assertNotIn("in your area", daily.run(self.conn, cfg, claude="claude"))  # None are left.

    def test_it_counts_every_one_judged_whatever_gave_it_its_place(self):
        # Eight local ones and eight places: four kept, the rest in by Priority, a pick or a deadline. It said four.
        soon = f"Applications close {(date.today() + timedelta(days=2)).isoformat()}. Firmware."
        for n in range(6):
            self.post(f"near{n}")
        self.post("picked", priority=1)
        self.post("closing", description=soon)
        self.assertIn("Of those, 8 were in your area.", daily.run(self.conn, config(triage_per_day=8), claude="claude"))
        self.post("last")
        self.assertIn("Of those, 1 was in your area.", daily.run(self.conn, config(triage_per_day=8), claude="claude"))

    def test_it_counts_them_with_the_setting_at_0_too(self):
        self.probe()  # 0 takes the points away, not the place (#851).
        self.assertIn("Of those, 6 were in your area.", daily.run(self.conn, config(0, triage_per_day=50), claude="claude"))

    def test_it_counts_only_the_ones_a_cut_run_reached(self):
        self.probe()
        said = daily.run(self.conn, config(triage_per_day=20, max_calls=4), claude="claude")
        self.assertIn("Of those, 4 were in your area.", said)


class Setting(SettingsBase):
    def test_settings_has_the_points_and_nothing_else_for_it(self):
        ids = [name for name in options.FIELDS if "near" in name or "local_share" in name]
        self.assertEqual(ids, ["freshness.near_points"])
        for value in (0, 25):
            options.save({"version": options.view()["version"], "values": {"freshness.near_points": value}})
            self.assertEqual(store.load_config()["freshness"]["near_points"], value)
        for wrong in (-1, "ten", 1000):
            with self.subTest(wrong), self.assertRaises(ValueError):
                options.save({"version": options.view()["version"], "values": {"freshness.near_points": wrong}})

    def test_a_number_written_as_text_is_named(self):
        self.assertTrue(any("near_points" in said for said in store.config_problems(config("ten"))))


if __name__ == "__main__":
    unittest.main()
