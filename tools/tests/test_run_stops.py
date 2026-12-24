"""What a run that ends early says it left: never that nothing was waiting (#780)."""
import json
import subprocess
import time
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, CONFIDENTIAL, ClaudeRun

from pyrite import claude_code, daily, store

STRONG = '{"fit": "strong", "reason": "Firmware is the core of it."}'


class Runs(ClaudeRun):
    """Three postings to judge, and a stand-in for Claude that calls `meanwhile` with each call's number and kind."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (self.job,))  # Out of the way of the queue.
        self.postings = [self.add(source_id=f"p{n}", company=f"Firm{n}", title="Principal Firmware Engineer", score=80 - n,
                                  description="We need firmware people.") for n in range(3)]
        self.conn.commit()
        self.cfg = {**CFG, "run": {**CFG["run"], "triage_per_day": 6, "tailor_per_day": 6}}
        self.asked, self.passed = [], 0.0  # `passed` is how far the run's clock has been moved on, in seconds.
        real = time.monotonic
        patcher = mock.patch.object(time, "monotonic", side_effect=lambda: real() + self.passed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def claude_says(self, meanwhile=lambda kind, n: None, drafts=None):
        drafts = iter(drafts if drafts is not None else [self.draft] * 20)

        def fake(cmd, input=None, **kw):
            kind = "tailor" if "--allowedTools" in cmd else "triage"
            self.asked.append(kind)
            if kind == "tailor":
                allowed = cmd[cmd.index("--allowedTools") + 1]
                (self.root / allowed.split("Edit(./")[1].split(")")[0]).write_text(next(drafts), encoding="utf-8")
            meanwhile(kind, self.asked.count(kind))
            return subprocess.CompletedProcess(cmd, 0, stdout="Pitched it at firmware." if kind == "tailor" else STRONG, stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_it(self):
        return daily.run(self.conn, self.cfg, claude="claude")

    def statuses(self):
        return [store.get_job(self.conn, job)["status"] for job in self.postings]

    def report(self):
        row = self.conn.execute("SELECT body, named FROM briefings ORDER BY id DESC").fetchone()
        return (row["body"], json.loads(row["named"])) if row else (None, None)


class OutOfTime(Runs):
    """The run's two hours are up at one point or another. Nothing here waits: the clock is moved."""
    UP = "Stopped after 2 hours, the longest a run may take; "

    def late(self, kind, n):
        def pass_time(now_kind, now_n):
            if (now_kind, now_n) == (kind, n):
                self.passed += daily.TIME_LIMIT_MINUTES * 60
        return pass_time

    def says_what_waits(self, said, waits):
        self.assertTrue(said.startswith(self.UP + waits), said)
        self.assertNotIn("Nothing was waiting", said)
        self.assertNotIn("couldn't be judged", said)
        self.assertNotIn("Claude failed", said)
        self.assertTrue(self.report()[1]["said"].startswith("Stopped after 2 hours"), self.report()[1]["said"])

    def test_while_judging(self):
        self.claude_says(self.late("triage", 2))
        said = self.run_it()
        self.assertEqual(self.asked, ["triage"] * 2)
        self.says_what_waits(said, "1 posting to judge and 2 drafts wait for the next run.")
        self.assertIn("Judged 2 new postings", said)

    def test_before_anything_was_judged_doesnt_say_there_was_nothing_to_judge(self):
        self.claude_says()
        self.passed = 0.0
        with mock.patch.object(daily, "_say_no_text", side_effect=lambda *_: self.late("x", 1)("x", 1)):
            said = self.run_it()
        self.assertEqual(self.asked, [])
        self.says_what_waits(said, "3 postings to judge wait for the next run.")
        self.assertNotIn("No new postings to judge", said)

    def test_between_drafts(self):
        self.claude_says(self.late("tailor", 1))
        said = self.run_it()
        self.assertEqual(self.asked.count("tailor"), 1)
        self.says_what_waits(said, "2 drafts wait for the next run.")
        self.assertIn("1 resume is ready: Firm0", said)

    def test_between_tries(self):
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 1), drafts=[bad])
        said = self.run_it()
        self.assertEqual(self.statuses(), ["needs_fix", "shortlisted", "shortlisted"])
        self.says_what_waits(said, "3 drafts wait for the next run.")
        # The next run tries it again, so it isn't one to fix by hand, and its timeline says why it stopped.
        self.assertNotIn("Blocked by the assay: Firm0", said)
        self.assertIn("Firm0", said)
        events = {row["kind"]: row["detail"] for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ?", (self.postings[0],))}
        self.assertIn("before try 2 of 3", events[daily.LIMIT_CUT])

    def test_a_call_the_clock_cut_short_isnt_claude_failing(self):
        for kind, waits in (("triage", "3 postings to judge wait"), ("tailor", "3 drafts wait")):
            with self.subTest(kind):
                self.passed, self.asked = 0.0, []

                def cut(now_kind, n, kind=kind):
                    if now_kind == kind:
                        self.passed += daily.TIME_LIMIT_MINUTES * 60
                        raise subprocess.TimeoutExpired("claude", 600)
                    if n == 3:
                        self.passed += daily.TIME_LIMIT_MINUTES * 60 - 600  # Ten minutes left for the first draft.
                if kind == "triage":
                    with mock.patch.object(daily, "TIME_LIMIT_MINUTES", 10):
                        self.claude_says(cut)
                        said = self.run_it()
                    self.assertTrue(said.startswith("Stopped after 10 minutes, the longest a run may take; 3 postings to judge wait"), said)
                else:
                    self.claude_says(cut)
                    said = self.run_it()
                    self.says_what_waits(said, waits)
                    self.assertEqual(self.statuses(), ["shortlisted"] * 3)
                self.assertNotIn("Claude failed", said)
                kinds = {row[0] for row in self.conn.execute("SELECT kind FROM events")}
                self.assertFalse({daily.TRIAGE_FAILED, daily.TAILOR_FAILED} & kinds)

    def test_a_call_that_took_its_own_fifteen_minutes_still_is(self):
        def slow(kind, n):
            raise subprocess.TimeoutExpired("claude", 900)
        self.claude_says(slow)
        with self.assertRaises(daily.RunFailed):
            self.run_it()
        self.assertIn("Claude hadn't finished after 15 minutes", self.report()[0])

    def test_a_third_try_that_ends_at_the_limit_is_blocked_not_left(self):
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 3), drafts=[bad] * 3)
        said = self.run_it()
        self.says_what_waits(said, "2 drafts wait for the next run.")
        self.assertIn("Blocked by the assay: Firm0", said)

    def test_a_run_with_time_left_says_nothing_of_it(self):
        self.claude_says()
        self.assertNotIn("Stopped after", self.run_it())

    def test_the_batch_counts_the_same_drafts(self):
        for job in self.postings:
            self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE id = ?", (job,))
        self.conn.commit()
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 2), drafts=[self.draft, bad])
        said = daily.tailor_batch(self.conn, self.cfg, claude="claude")
        self.assertIn("1 ready", said)
        self.assertIn("2 not reached before the time limit", said)
        self.assertNotIn("Claude failed", said)
