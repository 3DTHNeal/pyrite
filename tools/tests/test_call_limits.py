"""Limits you set on what a run spends (#562): stop a run after so many Claude calls, and skip runs once the last 7 days
made so many. Both are off unless you set them, Pyrite never sets them itself, a run stops between calls, never halfway
through checking a draft, and the field report says it stopped and what waits."""
import argparse
import contextlib
import io
import subprocess
import unittest.mock as mock
from datetime import UTC, datetime, timedelta
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, CONFIDENTIAL, ClaudeRun, OnThePage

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


MONDAY = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)  # Fixed, so the day a limit lifts can be named.


class WhenItLifts(Calls):
    """The weekly limit lifts once enough calls are over 7 days old (#586)."""

    def made(self, *days_ago):
        for ago in days_ago:
            self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds) VALUES (NULL, ?, 'refresh', 1, 5)",
                              ((MONDAY - timedelta(days=ago)).isoformat(timespec="seconds"),))
        self.conn.commit()

    def until(self, per_week):
        return calllimit.until(self.conn, limited(per_week=per_week), MONDAY)

    def test_it_lifts_when_the_call_that_brings_it_under_leaves(self):
        self.made(6, 5, 5, 3, 1)
        # Five made. A limit of 5 has room once the oldest leaves tomorrow; of 4, once two have; of 1, once all have.
        for per_week, days in ((5, 1), (4, 2), (3, 2), (2, 4), (1, 6)):
            with self.subTest(per_week=per_week):
                lifts = (MONDAY + timedelta(days=days)).astimezone()
                self.assertEqual(self.until(per_week), f"until about {lifts:%a %b} {lifts.day}")

    def test_later_today_it_says_the_time(self):
        self.made(6.9)
        lifts = (MONDAY + timedelta(days=0.1)).astimezone()
        self.assertEqual(calllimit.until(self.conn, limited(per_week=1), MONDAY),
                         f"until about {lifts.strftime('%I:%M %p').lstrip('0')} today" if lifts.date() == MONDAY.astimezone().date()
                         else f"until about {lifts:%a %b} {lifts.day}")

    def test_with_room_or_no_limit_there_is_no_date(self):
        self.made(6, 8)
        self.assertEqual((self.until(0), self.until(2)), ("", ""))

    def test_the_field_report_says_when(self):
        self.earlier_calls(5)
        self.claude_says()
        lifts = (datetime.now(UTC) + timedelta(days=4)).astimezone()
        when = f"until about {lifts:%a %b} {lifts.day}"
        said = daily.run(self.conn, limited(per_week=5), claude="claude")
        self.assertTrue(said.startswith("Skipped:"))
        self.assertIn(f"The limit holds {when}.", said)
        # One that reached it on the way too, and Tailor these now. A run's own limit lifts with the next run.
        self.conn.execute("DELETE FROM claude_runs WHERE id = (SELECT MAX(id) FROM claude_runs)")
        said = daily.run(self.conn, limited(per_week=5, tailor_per_day=0), claude="claude")
        self.assertIn(f"wait for the next run. The limit holds {when}.", said)
        self.assertNotIn("The limit holds", daily.run(self.conn, limited(per_run=1, tailor_per_day=0), claude="claude"))
        self.assertIn(f"The limit holds {when}.", daily.tailor_batch(self.conn, limited(per_week=5), claude="claude"))


class OneJobQuestions(Calls):
    """The limits don't hold a run on one job, so its question says when it passes the week's (#586)."""

    def lead(self, key, per_week):
        return spend.estimates(self.conn, limited(per_week=per_week))["runs"][key]["lead"]

    def test_past_or_at_the_limit_it_says_so(self):
        self.earlier_calls(17)
        for key in ("refresh", "refresh_letter", "redraft", "prep", "answers", "note"):
            with self.subTest(key=key):
                self.assertTrue(self.lead(key, 15).endswith("You're past your weekly limit of 15 (17 so far); this one-job "
                                                            "run isn't held by it."), self.lead(key, 15))
        self.assertTrue(self.lead("prep", 17).endswith("You've reached your weekly limit of 17; this one-job run isn't held by it."))

    def test_one_that_would_pass_it_says_so(self):
        self.earlier_calls(13)
        self.assertTrue(self.lead("prep", 15).endswith("This could take you past your weekly limit of 15 (13 so far); a one-job "
                                                       "run isn't held by it."), self.lead("prep", 15))

    def test_with_room_or_no_limit_it_says_nothing(self):
        self.earlier_calls(12)
        for per_week in (0, 15, 100):
            self.assertNotIn("limit", self.lead("prep", per_week))

    def test_a_run_on_no_job_doesnt_call_itself_one(self):
        self.earlier_calls(3)
        found = spend.estimates(self.conn, limited(per_week=2))["runs"]
        self.assertIn("this run isn't held by it", found["generic"]["lead"])
        # A search that starts without a question says it in the line beside its button.
        self.assertIn("You're past your weekly limit of 2 (3 so far)", found["outlook"]["short"])


class RunButtons(OnThePage, Calls):
    def test_the_state_says_why_a_run_would_make_none_and_until_when(self):
        self.earlier_calls(4)
        lifts = (datetime.now(UTC) + timedelta(days=4)).astimezone()
        when = f"until about {lifts:%a %b} {lifts.day}"
        found = spend.estimates(self.conn, limited(per_week=3), judge=2)
        self.assertEqual(found["held"], f"The last 7 days made 4 Claude calls, over your limit of 3 a week, so a run makes none {when}. "
                                        "Settings › Daily run sets the limit.")
        self.assertIn(f"so it would make none {when}.", found["runs"][tasks.CLAUDE]["lead"])
        self.assertEqual(spend.estimates(self.conn, limited(per_week=5), judge=2)["held"], "")
        self.assertEqual(spend.estimates(self.conn, CFG, judge=2)["held"], "")

    def buttons(self, cfg):
        """Each button that starts a writing run, by where it is: its words, whether it says it's off, and what pressing
        it does, as the toast it shows and the questions asked."""
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE id = ?", (self.postings[0],))
        self.conn.commit()

        def look(page, dialogs):
            found = {}
            for name, where, button in (("status", "#orders", "#run-claude"), ("board", "#pipeline", "#run-tailor"),
                                        ("stage", "#pipeline/tailoring", "#stage-page button.primary:has-text('Tailor these now')")):
                page.goto(page.url.split("#")[0] + where)
                if name == "status":
                    page.click("#status")
                page.wait_for_selector(button)
                page.evaluate("document.getElementById('toast').hidden = true")
                off, words = page.get_attribute(button, "aria-disabled"), page.text_content(button)
                before = len(dialogs)
                page.locator(button).evaluate("(b) => { b.focus(); b.click(); }")  # A press, whatever covers it.
                page.wait_for_timeout(150)
                toast = "" if page.is_hidden("#toast") else page.text_content("#toast")
                found[name] = (words, off, toast, dialogs[before:])
            return found
        return self.on_page(look, cfg=cfg, accept=False)

    def test_past_the_limit_every_one_says_so_and_asks_nothing(self):
        self.earlier_calls(4)
        cfg = limited(per_week=3)
        why = spend.estimates(self.conn, cfg, judge=2)["held"]
        for name, (words, off, toast, dialogs) in self.buttons(cfg).items():
            with self.subTest(name):
                self.assertTrue(words.endswith(" now (limit reached)"), words)
                self.assertEqual(off, "true")  # Not disabled: it stays in the tab order, to say why.
                self.assertIn(why, toast)
                self.assertEqual(dialogs, [])
        self.assertEqual(self.started, [])

    def test_under_it_every_one_asks(self):
        for name, (words, off, _, dialogs) in self.buttons(limited(per_week=30)).items():
            with self.subTest(name):
                self.assertNotIn("limit reached", words)
                self.assertIsNone(off)
                self.assertEqual(len(dialogs), 1)


class Doctor(ClaudeRun):
    def test_it_has_one_line_for_the_limits(self):
        for cfg, said in ((limited(4, 15), "Claude call limits: 4 a run, 15 a week"), (limited(4, 0), "Claude call limits: 4 a run"),
                          (limited(0, 15), "Claude call limits: 15 a week")):
            with self.subTest(said):
                found = calllimit.check(cfg, 26)
                self.assertEqual((found["ok"], found["what"]), (True, said))
        found = calllimit.check(limited(), 26)
        self.assertEqual(found["what"], "Claude call limits: no limit set")
        self.assertIn("up to 26 Claude calls", found["fix"])
        self.assertIsNone(found["ok"])  # Worth knowing, and nothing to do.

    def test_doctor_prints_it(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit), mock.patch.object(cli, "load_config", return_value=limited(4, 15)):
            cli.main(["doctor"])
        self.assertIn("ok     Claude call limits: 4 a run, 15 a week", out.getvalue().replace("ok    ", "ok     ").replace("ok      ", "ok     "))


class JudgeItem(Calls):
    def test_a_week_at_its_limit_says_so_on_to_do(self):
        from pyrite import server
        self.earlier_calls(4)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}), mock.patch.object(server, "IS_EXAMPLE", False):
            state = server.build_state(self.conn, limited(per_week=4))
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        # About when it lifts comes first, since a narrow window shows two lines (#586), then why and the way out (#640).
        self.assertRegex(judge["detail"], r"^No runs until about \w{3} \w{3} \d+: you've reached your weekly limit on Claude calls "
                                          r"\(4 of 4\)\. To start sooner, raise it in Settings › Daily run\.$")
        # With no button to start a run that would make none (round 3's QA, bug 10).
        self.assertIsNone(judge["action"])
        self.assertNotIn("Run Claude now", judge["detail"])
        self.assertEqual(state["spend"]["runs"]["claude"]["room"], 0)
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(tasks, "latest", return_value={}), \
                mock.patch.object(tasks, "waiting", return_value={}), mock.patch.object(server, "IS_EXAMPLE", False):
            state = server.build_state(self.conn, limited(per_run=2))
        judge = next(o for o in state["orders"] if o["kind"] == "Judge")
        self.assertIn("Claude calls by Pyrite's estimate, which your limit stops at 2, and can take a while", judge["detail"])


class Terminal(io.StringIO):
    def isatty(self):
        return True


class EstimateOnTheCommandLine(Calls):
    """`pyrite run` says what it may spend, as Run Claude now's question does (#563)."""
    LEAD = "About 3 to 15 Claude calls: 3 postings to judge, up to 3 drafts at up to 4 calls each."

    def setUp(self):
        super().setUp()
        self.ran = mock.Mock(return_value="Judged 3.")
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(daily, "run", self.ran)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def command(self, *args, out=None):
        out = out or io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["run", *args])
        return out.getvalue()

    def test_estimate_prints_the_questions_sentence_and_runs_nothing(self):
        from pyrite import server
        said = self.command("--estimate")
        self.assertEqual(said, f"{self.LEAD}\n")
        with mock.patch.object(server, "IS_EXAMPLE", False):
            self.assertEqual(server.build_state(self.conn, CFG)["spend"]["runs"][tasks.CLAUDE]["lead"], self.LEAD)
        self.ran.assert_not_called()
        self.assertEqual(tasks.latest(self.conn), {})  # Nor does it leave a run on the dashboard.

    def test_it_says_what_a_limit_would_stop_and_works_while_paused(self):
        with mock.patch("pyrite.interviews.paused", return_value={"until": None}), \
                mock.patch.object(cli, "load_config", return_value=limited(per_run=4)):
            self.assertIn("Your limit stops it at 4 Claude calls", self.command("--estimate"))
        self.earlier_calls(2)
        with mock.patch.object(cli, "load_config", return_value=limited(per_week=2)):
            self.assertIn("so it would make none until about", self.command("--estimate"))

    def test_nothing_waiting_says_so(self):
        self.conn.execute("UPDATE jobs SET status = 'passed'")
        self.conn.commit()
        self.assertEqual(self.command("--estimate"), "Nothing is waiting, so it should make no Claude calls.\n")

    def test_a_run_that_cant_start_says_why_rather_than_a_number(self):
        with mock.patch.object(tasks, "not_ready", return_value="profile/facts.md is still blank."), self.assertRaises(SystemExit) as stop:
            self.command("--estimate")
        self.assertEqual(stop.exception.code, "profile/facts.md is still blank.")

    def test_on_a_terminal_a_run_says_it_first_and_a_scheduled_one_doesnt(self):
        self.assertEqual(self.command(out=Terminal()), f"{self.LEAD}\nJudged 3.\n")
        self.assertEqual(self.command(), "Judged 3.\n")
        self.assertEqual(self.ran.call_count, 2)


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
