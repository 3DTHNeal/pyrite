"""What a Claude run may spend, said before you press the button, and what one spent, said in the field report (#552,
#555). Every figure is an estimate from the limits in search.toml, the most tries each run makes and what earlier runs
recorded. Pyrite advises: nothing here stops or limits a run."""
import unittest
import unittest.mock as mock
from datetime import UTC, datetime, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import claude_code, prep, refresh, server, skillage, spend, tasks


def stamp(seconds_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")


def limits(triage=6, tailor=5, research=False):
    return {**CFG, "run": {**CFG["run"], "triage_per_day": triage, "tailor_per_day": tailor},
            "skills": {**CFG.get("skills", {}), "research": research}}


class Spend(Base):
    def call(self, kind, ago, job_id=None, tokens_in=7000, tokens_out=800, seconds=12.0):
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds, input_tokens, output_tokens, cost_usd) "
                          "VALUES (?, ?, ?, 1, ?, ?, ?, 0.04)", (job_id, stamp(ago), kind, seconds, tokens_in, tokens_out))

    def task(self, kind, began, ended):
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail) VALUES (?, ?, ?, ?, 1, 'Done')",
                          (kind, stamp(began), stamp(ended), stamp(ended)))

    def said(self, key, cfg=None, **counts):
        return spend.estimates(self.conn, cfg or limits(), **counts)["runs"][key]


class DailyRun(Spend):
    def test_the_range_comes_from_the_postings_waiting_and_the_limits(self):
        found = self.said("claude", judge=6, in_line=0)
        # Six to judge, then up to five drafts at up to four calls each: a first try, two fixes and a pass on warnings.
        self.assertEqual((found["low"], found["high"]), (6, 6 + 5 * spend.PER_DRAFT))
        self.assertIn("About 6 to 26 Claude calls: 6 postings to judge, up to 5 drafts at up to 4 calls each.", found["said"])
        self.assertEqual(spend.PER_DRAFT, 4)

    def test_drafts_already_in_line_count_at_least_once_and_judging_cant_add_past_the_limit(self):
        found = self.said("claude", cfg=limits(triage=20, tailor=5), judge=2, in_line=1)
        self.assertEqual((found["low"], found["high"]), (3, 2 + 3 * 4))  # one in line, and at most two more from judging
        self.assertIn("2 postings to judge, up to 3 drafts", found["said"])
        found = self.said("claude", cfg=limits(triage=3), judge=40, in_line=0)
        self.assertIn("3 postings to judge", found["said"])  # a run judges at most its limit

    def test_a_skill_look_up_is_counted_only_when_its_on(self):
        self.assertNotIn("skill", self.said("claude", judge=2)["said"])
        found = self.said("claude", cfg=limits(research=True), judge=2)
        self.assertIn("up to one skill look-up", found["said"])
        self.assertEqual(found["high"], 2 + 2 * 4 + 1)

    def test_nothing_waiting_says_so_rather_than_a_range(self):
        found = self.said("claude", judge=0, in_line=0)
        self.assertEqual(found["high"], 0)
        self.assertTrue(found["said"].startswith("Nothing is waiting, so it should make no Claude calls."))

    def test_with_no_earlier_run_it_says_so_rather_than_guessing(self):
        found = self.said("claude", judge=6)
        self.assertIsNone(found["last"])
        self.assertIn("No earlier run to go by.", found["said"])
        self.assertIn(f"No Claude calls in the last {claude_code.WEEK_DAYS} days.", found["said"])
        # The daily run's says where to set a limit, since yours is the one thing that stops it (#562).
        self.assertTrue(found["said"].endswith("An estimate: nothing stops a run at it unless you set a limit under "
                                               "Settings › Daily run."), found["said"])

    def test_last_time_counts_only_that_runs_own_calls(self):
        self.task(tasks.CLAUDE, began=600, ended=500)
        for ago in (590, 580, 560):
            self.call("triage", ago)
        self.call("tailor", 520, tokens_in=90_000, tokens_out=5_000, seconds=40)
        self.call("refresh", 550)  # a Refresh resume pressed while it ran isn't the run's
        self.call("tailor", 300)  # nor a call after it ended
        found = self.said("claude", judge=1)
        self.assertEqual(found["last"]["runs"], 4)
        # 3 × 7.8k + 95k = 118.4k tokens, and 76 seconds.
        self.assertIn("Last time: 4 Claude calls, 1 min, about 118k tokens.", found["said"])
        # The last 7 days count every call, whatever started it.
        self.assertIn("In the last 7 days: 6 Claude calls", found["said"])

    def test_a_run_that_made_no_call_doesnt_hide_the_one_before(self):
        self.task(tasks.CLAUDE, began=900, ended=800)
        self.call("triage", 850)
        self.task(tasks.CLAUDE, began=100, ended=90)  # failed at once, signed out
        self.assertEqual(self.said("claude", judge=1)["last"]["runs"], 1)

    def test_calls_older_than_a_week_arent_this_weeks(self):
        self.call("triage", 8 * 86400)
        self.call("triage", 60)
        self.assertIn("In the last 7 days: 1 Claude call,", self.said("claude", judge=1)["said"])

    def test_the_worst_case_under_the_limits(self):
        self.assertEqual(spend.worst_case(limits(triage=20, tailor=5)), 20 + 5 * 4)
        self.assertEqual(spend.worst_case(limits(triage=20, tailor=5, research=True)), 41)
        daily = spend.estimates(self.conn, limits(triage=10, tailor=2))["daily"]
        self.assertEqual((daily["worst"], daily["per_draft"], daily["last"]), (18, 4, ""))
        self.task(tasks.CLAUDE, began=600, ended=500)
        self.call("triage", 550)
        self.assertTrue(spend.estimates(self.conn, CFG)["daily"]["last"].startswith("The last run made 1 Claude call,"))

    def test_it_never_holds_a_run_back(self):
        # Advice only: the estimate is in the question, and starting a run asks nothing of it.
        self.assertNotIn("spend", tasks.refusal.__code__.co_names)
        self.assertNotIn("spend", tasks.start.__code__.co_names)


class OneJob(Spend):
    def test_a_refresh_is_one_to_four_calls(self):
        found = self.said("refresh")
        self.assertEqual((found["low"], found["high"]), (1, refresh.ATTEMPTS + 1))
        self.assertIn("About 1 to 4 Claude calls: a rewrite, up to two more if the assay blocks it, and one pass to clear "
                      "its warnings.", found["said"])
        # Of its own kind, so it doesn't read as if Pyrite had never run (round 4's QA, bug 9).
        self.assertIn("No earlier run of this kind to go by.", found["said"])
        self.assertEqual(self.said("prep")["high"], prep.ATTEMPTS)
        self.assertTrue(self.said("outlook")["said"].startswith("About 1 Claude call: one, with web search."))
        # Beside a button that asks no question, the estimate fits on a line.
        self.assertEqual(self.said("outlook")["short"], "One Claude call.")
        self.assertEqual(self.said("refresh")["short"], "About 1 to 4 Claude calls.")
        self.call("outlook", 30, seconds=150)
        self.assertEqual(self.said("outlook")["short"], "One Claude call (last time 3 min, about 8k tokens).")

    def test_last_time_is_the_latest_refresh_from_the_event_that_started_it(self):
        old = self.add(source_id="old", status="ready")
        job = self.add(source_id="new", status="ready")
        self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, 'refresh_started', '')", (old, stamp(900)))
        self.call("refresh", 880, job_id=old)
        self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, 'refresh_started', '')", (job, stamp(400)))
        self.call("refresh", 390, job_id=job)
        self.call("prep", 385, job_id=job)  # another kind, on the same job
        self.call("refresh", 370, job_id=job)
        found = self.said("refresh")
        self.assertEqual(found["last"]["runs"], 2)
        self.assertIn("Last time: 2 Claude calls, under a minute, about 16k tokens.", found["said"])

    def test_tailor_these_now_counts_the_drafts_it_would_write(self):
        found = self.said("tailor", batch=3)
        self.assertEqual((found["low"], found["high"]), (3, 12))
        self.assertIn("About 3 to 12 Claude calls: 3 drafts at up to 4 calls each.", found["said"])


class OnTheDashboard(Spend):
    def test_the_state_carries_the_estimates_and_the_judge_item_leads_with_one(self):
        for n in range(3):
            self.add(source_id=f"p{n}", company=f"Posting{n}", description="Firmware for motor drives.")
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}):
            state = server.build_state(self.conn, CFG)
        run = state["spend"]["runs"]["claude"]
        self.assertEqual(run["low"], 3)
        item = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertTrue(item["detail"].startswith(f"Uses your Claude plan: about 3 to {run['high']} Claude calls by Pyrite's "
                                                  "estimate, and can take a while."), item["detail"])
        self.assertEqual(state["spend"]["daily"]["worst"], spend.worst_case(CFG))

    def test_every_claude_question_on_the_page_carries_its_estimate(self):
        static = server.STATIC
        app = (static / "app.js").read_text(encoding="utf-8")
        self.assertTrue("function spendSaid(" in app)
        questions = app[app.index("const RUN_QUESTIONS"):app.index("// A writing run stops when")]
        self.assertTrue("spendSaid(" in questions)
        for path, key in (("app.js", '"prep"'), ("app.js", '"answers"'), ("stages/tailoring.js", "kind.spend"),
                          ("stages/interviewing.js", '"prep"'), ("stages/replied.js", '"prep"')):
            with self.subTest(path=path, key=key):
                self.assertTrue(f"spendSaid({key}" in (static / path).read_text(encoding="utf-8"))


class FieldReportLine(Spend):
    def test_the_line_counts_the_runs_calls_and_the_weeks(self):
        since = stamp(100)
        self.call("triage", 8 * 86400)  # not this week
        self.call("refresh", 50)  # this week, but not the run's
        self.call("triage", 40)
        self.call("tailor", 30, tokens_in=100_000, tokens_out=4_200)
        said = spend.run_said(self.conn, since)
        self.assertEqual(said, "Used 2 Claude calls, under a minute, about 112k tokens; in the last 7 days, 3 Claude calls, "
                               "under a minute, about 120k tokens.")

    def test_a_run_with_the_weeks_only_calls_says_so_once(self):
        self.call("triage", 40)
        self.assertEqual(spend.run_said(self.conn, stamp(100)),
                         "Used 1 Claude call, under a minute, about 8k tokens, the only Claude calls in the last 7 days.")

    def test_a_run_that_made_none_says_so(self):
        self.assertEqual(spend.run_said(self.conn, stamp(10)), "Used no Claude calls.")


class Words(unittest.TestCase):
    def test_tokens_as_the_usage_table_shows_them(self):
        for count, said in ((950, "950"), (1000, "1k"), (112_400, "112k"), (999_600, "1.0M"), (2_340_000, "2.3M")):
            with self.subTest(count=count):
                self.assertEqual(spend.tokens(count), said)

    def test_minutes(self):
        self.assertEqual(spend.minutes(0.4), "under a minute")
        self.assertEqual(spend.minutes(2.6), "3 min")

    def test_every_action_counts_a_kind_the_usage_table_names(self):
        for key, action in spend.ACTIONS.items():
            with self.subTest(key=key):
                self.assertTrue(set(action.kinds) <= set(claude_code.KIND_LABELS), action.kinds)
                self.assertGreaterEqual(action.most, 1)
        self.assertIn(skillage.KIND, spend.RUN_KINDS)

    def test_sources_says_every_run_counts_with_no_list_to_keep(self):
        # A list went out of date with each new kind of run, and the table under it names each kind that has run (#655).
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn('const counted = "Every Claude run Pyrite starts is counted. A Claude Code session of your own isn\'t.";', app)


if __name__ == "__main__":
    unittest.main()
