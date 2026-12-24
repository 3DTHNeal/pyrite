"""One draft, one writer: a daily run or a tailoring batch and a rewrite never both hold the same draft, whichever came
first and wherever each was started, and a run that fails never puts old files over newer ones (#616, #261)."""
import json
import sqlite3
import subprocess
import time
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import UTC, datetime, timedelta

import support
from support import CFG, ClaudeRun

from pyrite import claude_code, cli, daily, drafthold, drafts, pipeline, refresh, server, store, tasks

BAD = "\n- Raised uptime 77%.\n"
OVERLOADED = "API Error: 529 overloaded"


def ended(cmd, ok=True, said="Done."):
    return subprocess.CompletedProcess(cmd, 0 if ok else 1, stdout=said if ok else OVERLOADED, stderr="")


class Hold(ClaudeRun):
    """A blocked draft, and Claude replaced by a function."""

    def setUp(self):
        super().setUp()
        self.db = self.root / "t.db"
        self.resume = self.folder / "resume.md"
        self.blocked = self.draft + BAD
        self.resume.write_text(self.blocked, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.execute("UPDATE jobs SET fit = 'strong', priority = 1 WHERE id = ?", (self.job,))  # In the run's line.
        self.conn.commit()
        self.calls = 0

    def now(self):
        return store.get_job(self.conn, self.job)["status"], self.resume.read_text(encoding="utf-8")

    def claude_does(self, does):
        def fake(cmd, input=None, **kw):
            self.calls += 1
            return does(cmd)
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tailor(self):
        return daily.tailor(self.conn, CFG, self.job, "claude", time.monotonic() + 3600)

    def run_task(self, kind=tasks.CLAUDE):
        task = tasks.begin(self.conn, kind)
        with mock.patch.object(daily, "find_claude", return_value="claude"):
            ok = tasks.run(self.conn, CFG, task)
        return ok, tasks.latest(self.conn)[kind]["detail"]


class ARefreshCameFirst(Hold):
    def test_a_run_leaves_the_draft_to_it_and_says_so(self):
        for kind in (tasks.CLAUDE, tasks.TAILOR):
            with self.subTest(kind):
                self.conn.execute("DELETE FROM events WHERE kind = ?", (refresh.STARTED,))
                refresh.begin(self.conn, self.job)
                self.claude_does(lambda cmd: ended(cmd, ok=False))
                ok, said = self.run_task(kind)
                self.assertTrue(ok, said)
                self.assertEqual(self.calls, 0)
                self.assertIn("Left alone while you rewrite or check it: ", said)
                self.assertNotIn("Nothing was waiting", said)
                self.assertNotIn("Blocked by the assay", said)
                self.assertEqual(self.now(), ("needs_fix", self.blocked))

    def test_a_rewrite_that_passes_while_the_run_works_on_stays(self):
        # The issue's own steps: the refresh is going, the run starts, the refresh passes, and Claude fails the run.
        other = self.add(source_id="o1", company="Firm", title="Principal Firmware Engineer", status="shortlisted",
                         score=99, priority=2, fit="strong", description="We need firmware people.")
        self.conn.commit()
        refresh.begin(self.conn, self.job)

        def does(cmd):
            if self.calls == 1:  # The run's first call, on another job: the refresh hands its draft back meanwhile.
                self.resume.write_text(self.draft, encoding="utf-8")
                self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
                store.log_event(self.conn, self.job, refresh.DONE, "Rewrote the resume.")
                self.conn.commit()
            return ended(cmd, ok=False)
        self.claude_does(does)
        self.run_task()
        self.assertEqual(self.now(), ("ready", self.draft))
        self.assertEqual(store.get_job(self.conn, other)["status"], "shortlisted")

    def test_one_started_after_the_run_read_its_line_is_left_alone_too(self):
        # A ready draft whose refresh is blocked on its first try is needs_fix while the refresh still works on it.
        refresh.begin(self.conn, self.job)
        with self.assertRaises(drafthold.Held):
            self.tailor()
        self.assertEqual(self.now(), ("needs_fix", self.blocked))

    def test_a_rewrite_that_slept_past_its_limit_still_holds_the_draft(self):
        # A laptop asleep for an hour: the rewrite's process is still there, and still about to write.
        def does(cmd):
            old = (datetime.now(UTC) - timedelta(minutes=refresh.STALE_MINUTES + 30)).isoformat(timespec="seconds")
            self.conn.execute("UPDATE events SET ts = ? WHERE kind = ?", (old, refresh.STARTED))
            self.conn.commit()
            self.assertEqual(refresh.states(self.conn)[self.job]["state"], "running")
            with self.assertRaises(drafthold.Held):
                self.tailor()
            with self.assertRaisesRegex(ValueError, "already being rewritten"):
                refresh.begin(self.conn, self.job)
            return ended(cmd, said=f'<document name="resume.md">\n{self.draft}</document>\n\nTook the claim out.')
        self.claude_does(does)
        refresh.begin(self.conn, self.job)
        self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.now(), ("ready", self.draft))

    def test_a_rewrite_whose_process_is_gone_holds_nothing(self):
        refresh.begin(self.conn, self.job)
        with drafthold.holding(self.conn, self.job, drafthold.REWRITE):
            row = self.conn.execute("SELECT key, value FROM meta WHERE key LIKE 'draft_hold:%'").fetchone()
        note = {**json.loads(row["value"]), "pid_started": "another process"}
        store.set_meta(self.conn, row["key"], json.dumps(note))
        self.conn.commit()
        self.assertEqual(refresh.states(self.conn)[self.job]["state"], "failed")
        self.claude_does(lambda cmd: (self.resume.write_text(self.draft, encoding="utf-8"), ended(cmd))[1])
        self.assertTrue(self.tailor())


class AHoldWhoseWorkHasEnded(Hold):
    """Letting go is a write, and one that can't be made then, on a busy database or a full disk, mustn't leave the draft
    held for as long as the dashboard runs (#671)."""

    def ends_busy(self, fails=None):
        """A check in this process that ends while another program has the database."""
        other = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(other.close)
        with closing(store.connect(self.db)) as page:
            page.execute("PRAGMA busy_timeout = 20")
            with drafthold.holding(page, self.job, drafthold.CHECK):
                other.execute("BEGIN IMMEDIATE")
                if fails:
                    raise fails
        return other

    def kept(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'draft_hold:%'").fetchone()[0]

    def test_it_holds_nothing_from_then_on(self):
        other = self.ends_busy()  # The check ended, so it isn't said to have failed.
        self.assertEqual(self.kept(), 1)
        self.assertIsNone(drafthold.holder(self.conn, self.job), "even while the database is still busy")
        self.assertIsNone(refresh.going(self.conn))
        other.execute("ROLLBACK")
        with drafthold.holding(self.conn, self.job, drafthold.CHECK):
            self.assertEqual(drafthold.holder(self.conn, self.job), drafthold.CHECK, "a later one is a hold of its own")
        self.assertEqual(self.kept(), 0)

    def test_the_next_look_lets_go_for_every_other_program_too(self):
        # `pyrite status` in a terminal reads only that the dashboard, which has it, is still running.
        for look in (lambda: drafthold.holder(self.conn, self.job), lambda: refresh.states(self.conn), lambda: refresh.going(self.conn)):
            other = self.ends_busy()
            look()
            self.assertEqual(self.kept(), 1)
            other.execute("ROLLBACK")
            look()
            self.assertEqual(self.kept(), 0)
            self.assertFalse(self.conn.in_transaction)

    def test_a_look_never_waits_on_the_busy_database_nor_ends_a_write_of_yours(self):
        other = self.ends_busy()
        started = time.monotonic()
        drafthold.holder(self.conn, self.job)
        self.assertLess(time.monotonic() - started, store.BUSY_SECONDS / 2)
        self.assertEqual(self.conn.execute("PRAGMA busy_timeout").fetchone()[0], store.BUSY_SECONDS * 1000)
        other.execute("ROLLBACK")
        self.conn.execute("UPDATE jobs SET notes = 'Mine.' WHERE id = ?", (self.job,))
        drafthold.holder(self.conn, self.job)
        self.conn.rollback()
        self.assertNotEqual(store.get_job(self.conn, self.job)["notes"], "Mine.")
        drafthold.holder(self.conn, self.job)
        self.assertEqual(self.kept(), 0)

    def test_a_check_that_broke_says_why_not_that_the_database_was_busy(self):
        with self.assertRaisesRegex(RuntimeError, "the builder broke"):
            self.ends_busy(RuntimeError("the builder broke"))
        self.assertIsNone(drafthold.holder(self.conn, self.job))


class ARunCameFirst(Hold):
    def attempts(self):
        """What each other way of writing or judging the draft says while the run has it."""
        found = {}
        for name, act in {
            "refresh": lambda: refresh.begin(self.conn, self.job),
            "letter": lambda: refresh.begin(self.conn, self.job, refresh.LETTER_KIND),
            "again": lambda: refresh.begin(self.conn, self.job, refresh.AGAIN_KIND),
            "edit": lambda: drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\nMine.\n"}),
            "check": lambda: server.apply_action(self.conn, self.job, {"action": "recheck"}, CFG),
        }.items():
            try:
                act()
                found[name] = None
            except ValueError as err:
                found[name] = str(err)
        return found

    def test_nothing_else_takes_the_draft_from_a_run_with_no_task_of_its_own(self):
        (self.folder / "cover-letter.md").write_text(support.LETTER, encoding="utf-8")
        said = {}

        def does(cmd):
            said.update(self.attempts())
            self.resume.write_text(self.draft, encoding="utf-8")
            return ended(cmd)
        self.claude_does(does)
        self.tailor()
        for name, why in said.items():
            with self.subTest(name):
                self.assertIn("The daily run is writing this draft now.", why or "")
        self.assertIsNone(drafthold.holder(self.conn, self.job))
        refresh.begin(self.conn, self.job)  # Done, so the draft is free again.

    def test_a_ready_draft_is_held_while_its_warnings_are_cleared(self):
        # It passed, so it's ready, but the run is still writing it.
        said = []

        def does(cmd):
            self.resume.write_text(self.draft, encoding="utf-8")
            if self.calls == 2:
                self.assertEqual(self.now()[0], "ready")
                said.append(self.attempts())
            return ended(cmd)
        self.claude_does(does)
        with mock.patch.object(daily.checks, "polish_requests", return_value=["The resume copies the posting's terms."]):
            self.assertTrue(self.tailor())
        self.assertEqual(self.calls, 2)
        for name in ("refresh", "again", "edit", "check"):
            with self.subTest(name):
                self.assertIn("is writing this draft now", said[0][name] or "")

    def test_the_draft_is_free_after_a_failure(self):
        self.claude_does(lambda cmd: ended(cmd, ok=False))
        with self.assertRaises(claude_code.ClaudeFailed):
            self.tailor()
        self.assertIsNone(drafthold.holder(self.conn, self.job))

    def test_the_command_line_is_held_to_it(self):
        with drafthold.holding(self.conn, self.job, drafthold.RUN):
            for argv in (["refresh", str(self.job)], ["finish", str(self.job)]):
                with self.subTest(argv[0]), self.assertRaises(SystemExit) as stopped, \
                        mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(self.db)):
                    cli.main(argv)
                self.assertIn("is writing this draft now", str(stopped.exception.code))

    def test_another_connection_sees_it_and_the_first_claim_wins(self):
        with closing(store.connect(self.db)) as other, drafthold.holding(self.conn, self.job, drafthold.RUN):
            self.assertEqual(drafthold.holder(other, self.job), drafthold.RUN)
            with self.assertRaises(drafthold.Held), drafthold.holding(other, self.job, drafthold.REWRITE):
                self.fail("Two runs hold one draft.")
            self.assertEqual(drafthold.holder(other, self.job), drafthold.RUN)  # The loser took nothing away.


class WhatRefreshSays(Hold):
    def test_a_job_with_nothing_sent_isnt_told_it_was(self):
        # A reason for the job's own status, and what to press (#500).
        def put(status, folder=True, applied=None):
            self.conn.execute("UPDATE jobs SET status = ?, app_folder = ?, applied_at = ? WHERE id = ?",
                              (status, self.rel if folder else None, applied, self.job))
            self.conn.commit()
        sent = "the documents on file stay the ones you sent"
        for status, folder, applied, says, not_said in (
                ("new", False, None, "There's no draft to rewrite yet. Use Tailor a resume next.", "sent"),
                ("new", True, None, "Tailor a resume next", "sent"),
                ("shortlisted", False, None, "There's no draft to rewrite yet. Use Tailor this one first.", "sent"),
                ("shortlisted", True, None, f"The assay hasn't checked this draft yet. Run `pyrite finish {self.job}` first.", "sent"),
                ("needs_fix", False, None, "There's no draft to rewrite yet. Use Tailor this one first.", "sent"),
                ("passed", True, None, "You passed on this job. Use Undo pass or Reopen first.", "sent"),
                ("closed", False, None, "This job is closed. Use Reopen first.", "sent"),
                ("applied", True, store.now(), sent, "Reopen"), ("withdrawn", True, store.now(), sent, "Reopen"),
                ("ready", True, store.now(), sent, "Tailor")):
            for which in refresh.KINDS:
                with self.subTest(status=status, folder=folder, applied=bool(applied), which=which):
                    put(status, folder, applied)
                    said = refresh.refusal(self.conn, store.get_job(self.conn, self.job), which)
                    self.assertIn(says, said or "")
                    self.assertNotIn(not_said, said)


class NothingOlderOverNewer(Hold):
    """Behind the hold: whatever got past it, a failure looks before it puts a file back."""

    def test_a_failed_run_keeps_a_draft_that_passed_since_it_read_it(self):
        def does(cmd):
            self.resume.write_text(self.draft, encoding="utf-8")
            self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
            return ended(cmd, ok=False)
        self.claude_does(does)
        with self.assertRaises(claude_code.ClaudeFailed):
            self.tailor()
        self.assertEqual(self.now(), ("ready", self.draft))

    def test_a_job_checked_meanwhile_is_judged_on_what_is_put_back(self):
        # Checked while the draft was half written, so that verdict is of text that's gone.
        def does(cmd):
            self.resume.write_text(self.draft, encoding="utf-8")
            pipeline.finish_job(self.conn, CFG, self.job)
            self.resume.write_text(self.draft + "\nHalf a li", encoding="utf-8")
            return ended(cmd, ok=False)
        self.claude_does(does)
        tries = store.fix_attempts(self.conn).get(self.job, 0)
        with self.assertRaises(claude_code.ClaudeFailed):
            self.tailor()
        self.assertEqual(self.now(), ("needs_fix", self.blocked))
        self.assertLessEqual(store.fix_attempts(self.conn).get(self.job, 0), tries + 1)

    def test_a_half_written_draft_still_goes_back(self):
        def does(cmd):
            self.resume.write_text("Half", encoding="utf-8")
            return ended(cmd, ok=False)
        self.claude_does(does)
        with self.assertRaises(claude_code.ClaudeFailed):
            self.tailor()
        self.assertEqual(self.now(), ("needs_fix", self.blocked))

    def test_a_rewrite_doesnt_write_over_a_file_changed_on_disk_meanwhile(self):
        # Edited in a text editor while Claude wrote: Pyrite can't hold that back, so it keeps it.
        mine = self.draft + "\nMine.\n"

        def does(cmd):
            self.resume.write_text(mine, encoding="utf-8")
            return ended(cmd, said=f'<document name="resume.md">\n{self.draft}</document>\n\nDone.')
        self.claude_does(does)
        refresh.begin(self.conn, self.job)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.resume.read_text(encoding="utf-8"), mine)
        self.assertEqual(self.calls, 1)
        said = refresh.states(self.conn)[self.job]["detail"]
        self.assertIn("resume.md changed on disk", said)
        self.assertNotIn("The earlier draft is still in place", said)

    def test_a_rewrite_that_fails_keeps_a_file_changed_on_disk_meanwhile(self):
        mine = self.draft + "\nMine.\n"

        def does(cmd):
            self.resume.write_text(mine, encoding="utf-8")
            return ended(cmd, ok=False)
        self.claude_does(does)
        refresh.begin(self.conn, self.job)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.resume.read_text(encoding="utf-8"), mine)


if __name__ == "__main__":
    unittest.main()
