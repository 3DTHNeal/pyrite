"""Limits you set on what a run spends (#562): stop a run after so many Claude calls, and skip runs once the last 7 days
made so many. Both are off unless you set them, Pyrite never sets them itself, a run stops between calls, never halfway
through checking a draft, and the field report says it stopped and what waits."""
import argparse
import contextlib
import io
import subprocess
import unittest.mock as mock
from datetime import UTC, datetime, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, CONFIDENTIAL, ClaudeRun

from pyrite import calllimit, claude_code, cli, daily, options, spend, store, tasks


def limited(per_run=0, per_week=0, **run):
    return {**CFG, "run": {**CFG["run"], "max_calls": per_run, "max_calls_week": per_week, **run}}


def stamp(seconds_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")


class Settings(ClaudeRun):
    def test_both_are_off_until_you_set_them(self):
        for key in ("run.max_calls", "run.max_calls_week"):
            with self.subTest(key=key):
                field = options.FIELDS[key]
                self.assertEqual((field["kind"], field["default"], field["min"]), ("number", 0, 0))
                self.assertIn("Off", field["unset"])
        self.assertEqual(calllimit.limits(CFG), (0, 0))
        self.assertEqual(calllimit.limits(limited(20, 100)), (20, 100))
        # Written as text, a limit is named like any other number, rather than read as no limit.
        problems = store.config_problems({**CFG, "run": {**CFG["run"], "max_calls": "twenty"}})
        self.assertTrue(any("max_calls under [run]" in problem for problem in problems))

    def test_both_sit_under_daily_run(self):
        run = next(section for section in options.SECTIONS if section["id"] == "run")
        ids = [field["id"] for panel in run["panels"] for field in panel["fields"]]
        self.assertIn("run.max_calls", ids)
        self.assertIn("run.max_calls_week", ids)


class Calls(ClaudeRun):
    """Three postings waiting to be judged, a stand-in for Claude, and calls made before the run."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (self.job,))  # Out of the way of the queue.
        self.postings = [self.add(source_id=f"p{n}", company=f"Firm{n}", title="Principal Firmware Engineer", score=80 - n,
                                  description="We need firmware people.") for n in range(3)]
        self.conn.commit()
        self.asked = []

    def claude_says(self, verdict='{"fit": "strong", "reason": "Firmware is the core of it."}', drafts=None):
        drafts = iter(drafts if drafts is not None else [self.draft] * 10)

        def fake(cmd, input=None, **kw):
            self.asked.append(cmd)
            if "--allowedTools" not in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=verdict, stderr="")
            allowed = cmd[cmd.index("--allowedTools") + 1]
            (self.root / allowed.split("Edit(./")[1].split(")")[0]).write_text(next(drafts), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Pitched it at firmware.", stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def calls(self):
        return self.conn.execute("SELECT COUNT(*) FROM claude_runs").fetchone()[0]

    def earlier_calls(self, count, ago=3 * 86400):
        for _ in range(count):
            self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds) VALUES (NULL, ?, 'refresh', 1, 5)", (stamp(ago),))
        self.conn.commit()



class DailyRun(Calls):
    def test_with_no_limit_a_run_does_all_it_would(self):
        self.claude_says()
        said = daily.run(self.conn, limited(tailor_per_day=0), claude="claude")
        self.assertEqual(self.calls(), 3)
        self.assertNotIn("Stopped", said)

    def test_a_run_stops_at_your_limit_and_says_what_waits(self):
        self.claude_says()
        said = daily.run(self.conn, limited(per_run=2, tailor_per_day=0), claude="claude")
        self.assertEqual(self.calls(), 2)
        statuses = [store.get_job(self.conn, job)["status"] for job in self.postings]
        self.assertEqual(statuses.count("new"), 1)  # The third is left for the next run, unjudged.
        self.assertTrue(said.startswith("Stopped at 2 Claude calls, your limit for a run; 1 posting to judge waits for the next run."), said)
        # Not said twice, as a posting Claude couldn't judge.
        self.assertNotIn("couldn't be judged", said)
        self.assertEqual(self.conn.execute("SELECT body FROM briefings ORDER BY id DESC").fetchone()[0], said)
        # A run started in the same second the last ended counts only its own calls, and says the drafts that wait
        # rather than that nothing did.
        again = daily.run(self.conn, limited(per_run=1), claude="claude")
        self.assertTrue(again.startswith("Stopped at 1 Claude call, your limit for a run;"), again)
        self.assertNotIn("Nothing was waiting to be tailored", again)

    def test_a_limit_reached_before_judging_says_only_what_waits(self):
        # The run's one allowed call went to the skill-age lookup, so nothing was judged or written, and the report
        # mustn't say there was nothing to judge (round 3's adversarial review, 4).
        self.claude_says()

        def research(conn, cfg, phrases, claude):
            conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds) VALUES (NULL, ?, 'skills', 1, 5)", (stamp(0),))
            conn.commit()
        with mock.patch.object(daily.skillage, "enabled", return_value=True), \
                mock.patch.object(daily.skillage, "waiting_to_research", return_value=["Rust"]), \
                mock.patch.object(daily.skillage, "research", side_effect=research):
            said = daily.run(self.conn, limited(per_run=1, tailor_per_day=0), claude="claude")
        self.assertTrue(said.startswith("Stopped at 1 Claude call, your limit for a run; 3 postings to judge wait"), said)
        self.assertNotIn("No new postings to judge", said)
        self.assertNotIn("Nothing was waiting", said)

    def test_a_draft_whose_retry_the_limit_cut_says_the_next_run_tries_it(self):
        # Blocked on its first try, with the limit falling before the second: it's not an ordinary block, since the
        # next run tries it again without your paying for a Refresh (round 3's QA, bug 9).
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(drafts=[bad, self.draft])
        said = daily.run(self.conn, limited(per_run=2, triage_per_day=1, tailor_per_day=1), claude="claude")
        self.assertNotIn("Blocked by the assay: Firm0", said)
        self.assertIn("next run", said)
        kinds = [row[0] for row in self.conn.execute("SELECT kind FROM events WHERE job_id = ?", (self.postings[0],))]
        self.assertIn(daily.LIMIT_CUT, kinds)

    def test_a_draft_is_never_left_half_checked(self):
        # Judged (1), written and blocked by the assay (2): the limit falls between that check and a second try.
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(drafts=[bad, self.draft])
        cfg = limited(per_run=2, triage_per_day=1, tailor_per_day=1)
        said = daily.run(self.conn, cfg, claude="claude")
        self.assertEqual(self.calls(), 2)
        first = store.get_job(self.conn, self.postings[0])
        self.assertEqual(first["status"], "needs_fix")  # Checked, and blocked: what it was when the limit fell.
        self.assertFalse(store.get_job(self.conn, self.postings[0])["check_result"] in (None, ""))
        self.assertIn("Stopped at 2 Claude calls, your limit for a run", said)
        self.assertIn("1 draft", said)

    def test_a_passing_draft_keeps_its_warnings_rather_than_cross_the_limit_to_clear_them(self):
        self.claude_says()
        with mock.patch.object(daily.checks, "polish_requests", return_value=["Say it plainly."]):
            daily.run(self.conn, limited(per_run=2, triage_per_day=1, tailor_per_day=1), claude="claude")
        self.assertEqual(self.calls(), 2)
        self.assertEqual(store.get_job(self.conn, self.postings[0])["status"], "ready")

    def test_a_week_past_its_limit_skips_the_run(self):
        self.earlier_calls(5)
        self.claude_says()
        said = daily.run(self.conn, limited(per_week=5), claude="claude")
        self.assertEqual(self.calls(), 5)  # Only the earlier ones: this run made none.
        self.assertTrue(said.startswith("Skipped: the last 7 days made 5 Claude calls, your limit for a week, so this run "
                                        "made none."), said)
        self.assertIn("3 postings to judge", said)
        self.earlier_calls(1)
        said = daily.run(self.conn, limited(per_week=5), claude="claude")
        self.assertTrue(said.startswith("Skipped: the last 7 days made 6 Claude calls, over your limit of 5 a week"), said)
        self.assertIn("Settings › Daily run", said)
        self.assertEqual([store.get_job(self.conn, job)["status"] for job in self.postings], ["new"] * 3)

    def test_calls_older_than_a_week_dont_count(self):
        self.earlier_calls(5, ago=8 * 86400)
        self.claude_says()
        said = daily.run(self.conn, limited(per_week=5, tailor_per_day=0), claude="claude")
        self.assertEqual(self.calls(), 8)
        self.assertNotIn("Skipped", said)

    def test_a_run_stops_when_the_week_reaches_its_limit(self):
        self.earlier_calls(3)
        self.claude_says()
        said = daily.run(self.conn, limited(per_week=4, tailor_per_day=0), claude="claude")
        self.assertEqual(self.calls(), 4)
        self.assertTrue(said.startswith("Stopped at 4 Claude calls in the last 7 days, your limit for a week; 2 postings "
                                        "to judge wait for the next run."), said)

    def test_tailor_these_now_obeys_them_too(self):
        for job in self.postings:
            self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE id = ?", (job,))
        self.conn.commit()
        self.claude_says()
        said = daily.tailor_batch(self.conn, limited(per_run=1), claude="claude")
        self.assertEqual(self.calls(), 1)
        self.assertIn("Stopped at 1 Claude call, your limit for a run; 2 drafts wait for the next run.", said)
        self.assertNotIn("not reached before the time limit", said)


class Estimates(Calls):
    def said(self, cfg, **counts):
        return spend.estimates(self.conn, cfg, **counts)["runs"]

    def test_with_no_limit_it_says_where_to_set_one(self):
        found = self.said(CFG, judge=6)[tasks.CLAUDE]["said"]
        self.assertIn("nothing stops a run at it unless you set a limit under Settings › Daily run", found)
        # A one-job run isn't held by them, so its question says nothing of them.
        self.assertNotIn("Settings › Daily run", self.said(CFG)["refresh"]["said"])

    def test_the_question_says_when_a_limit_would_cut_the_run_short(self):
        found = self.said(limited(per_run=5), judge=6)
        self.assertIn("Your limit stops it at 5 Claude calls", found[tasks.CLAUDE]["said"])
        found = self.said(limited(per_run=50), judge=6)
        self.assertNotIn("stops it at", found[tasks.CLAUDE]["said"])
        self.assertIn("within your limit", found[tasks.CLAUDE]["said"])
        self.assertIn("Your limit stops it at 2 Claude calls", self.said(limited(per_run=2), batch=3)[tasks.TAILOR]["said"])

    def test_a_week_already_at_its_limit_says_the_run_would_make_none(self):
        self.earlier_calls(4)
        found = self.said(limited(per_week=4), judge=6)[tasks.CLAUDE]["said"]
        self.assertIn("The last 7 days made 4 Claude calls, your limit for a week, so it would make none", found)
        found = self.said(limited(per_week=6), judge=6)[tasks.CLAUDE]["said"]
        self.assertIn("Your limit stops it at 2 Claude calls", found)


class JudgeItem(Calls):
    def test_a_week_at_its_limit_says_so_on_to_do(self):
        from pyrite import server
        self.earlier_calls(4)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}), mock.patch.object(server, "IS_EXAMPLE", False):
            state = server.build_state(self.conn, limited(per_week=4))
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertTrue(judge["detail"].startswith("The last 7 days reached your limit on Claude calls"), judge["detail"])
        # With no button to start a run that would make none (round 3's QA, bug 10).
        self.assertIsNone(judge["action"])
        self.assertNotIn("Run Claude now", judge["detail"])
        self.assertEqual(state["spend"]["runs"]["claude"]["room"], 0)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}), mock.patch.object(server, "IS_EXAMPLE", False):
            state = server.build_state(self.conn, limited(per_run=2))
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertIn("Claude calls by Pyrite's estimate, which your limit stops at 2, and can take a while", judge["detail"])


class CommandLine(ClaudeRun):
    def test_anyway_says_the_limits_still_hold(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["run", "--help"])
        self.assertIn("call limits still hold", " ".join(out.getvalue().split()))

    def test_a_paused_run_says_anyway_keeps_the_limits(self):
        out = io.StringIO()
        with mock.patch("pyrite.interviews.paused", return_value={"until": None}), contextlib.redirect_stdout(out):
            self.assertTrue(cli._held(argparse.Namespace(anyway=False), self.conn, limits=True))
        self.assertIn("call limits still hold", out.getvalue())
