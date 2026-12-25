"""Blocked drafts checked again once after an update to the fact check (#895), so a true line an older version refused isn't
left blocked, and no run pays Claude to write that draft again."""
import contextlib
import json
import os
import time
import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

from support import CFG, RESUME, WORKSPACE

from pyrite import checks, claude_code, daily, drafthold, pipeline, recheck, server, store, tasks, words
from test_recheck import FACT, Ready, a_newer_checker

NEWER = "9.9.9 + pyrite 99"
RULE = "Halcyon is too short a name for an employer."


class Blocked(Ready):
    """The two drafts of the suite's workspace, the second blocked by a rule of an older checker."""

    def setUp(self):
        super().setUp()
        self.ready, self.job = self.jobs
        self.block()

    def refusing(self, *refused: int):
        """The checker with a rule that blocks these drafts, whatever they say."""
        real, folders = checks.check_application, [self.folder(job) for job in refused]

        def older(folder, *args, **kwargs):
            report = real(folder, *args, **kwargs)
            if folder not in folders:
                return report
            return {**{key: value for key, value in report.items() if key not in ("checked", "checked_sources")}, "ok": False, "errors": [RULE]}
        return mock.patch.object(checks, "check_application", side_effect=older)

    def block(self) -> None:
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (self.job,))
        self.conn.execute("DELETE FROM events WHERE job_id = ?", (self.job,))
        self.conn.commit()
        with self.refusing(self.job):
            self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])

    def row(self) -> dict:
        return dict(store.get_job(self.conn, self.job))

    def verdict(self) -> dict:
        return json.loads(self.row()["check_result"])

    def as_an_older_version_left_it(self) -> None:
        """A verdict with nothing of what it was given on, made just after every file it read was saved."""
        verdict = {key: value for key, value in self.verdict().items() if key != pipeline.JUDGED_ON}
        verdict["checked_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(verdict), self.job))
        self.conn.execute("UPDATE events SET ts = ? WHERE job_id = ?", (verdict["checked_at"], self.job))
        self.conn.commit()

    def in_line(self) -> tuple[list[int], str | None]:
        """What the daily run would write, and why the state says this one isn't in its line."""
        written = [job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]]
        shown = next(job for job in server._state_now()["jobs"] if job["id"] == self.job)
        return written, shown["queue_skip"]

    def said(self) -> str:
        return tasks.latest(self.conn)[tasks.RECHECK]["detail"]


class Updated(Blocked):
    """The same, after an update to the checker."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(checks, "CHECKER_VERSION", NEWER)
        patcher.start()
        self.addCleanup(patcher.stop)


class AfterAnUpdate(Updated):
    def test_one_that_passes_now_is_built_and_ready_and_its_timeline_says_why(self):
        with mock.patch.object(pipeline, "_build", return_value="") as build:
            self.look()
        self.assertEqual(self.statuses(), ["ready", "ready"])
        build.assert_called_once()
        last = self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id DESC LIMIT 1", (self.job,)).fetchone()
        self.assertEqual(tuple(last), ("ready", "The fact check was updated, and this draft passes now. The draft itself didn't change."))
        self.assertIsNone(store.passed_after(self.conn, self.job))  # No try passed, so "Passed on the 2nd try" isn't said.
        self.assertEqual(self.said(), "The fact check was updated, so your ready draft was checked again: it still passes. "
                                      "1 blocked draft passes now and is under Ready to send: Halcyon Instruments.")

    def test_one_that_still_fails_keeps_its_reasons_and_its_tries_and_isnt_checked_again(self):
        tries, events = store.fix_attempts(self.conn), self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        with self.refusing(self.job):
            self.look()
            self.assertEqual(self.row()["status"], "needs_fix")
            self.assertEqual(self.verdict()["errors"], [RULE])
            self.assertEqual(store.fix_attempts(self.conn), tries)
            self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], events)
            server._state_now()
            self.spawned.assert_not_called()
        self.assertEqual(self.said(), "The fact check was updated, so your ready draft was checked again: it still passes.")

    def test_with_none_ready_what_came_of_the_blocked_ones_is_said(self):
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (self.ready,))
        self.conn.commit()
        with self.refusing(self.job):
            self.look()
        self.assertEqual(self.said(), "The fact check was updated, so your blocked draft was checked again. It's still blocked.")
        with a_newer_checker("100"):
            self.look()
        self.assertEqual(self.said(), "The fact check was updated, and 1 blocked draft passes now and is under Ready to send: Halcyon Instruments.")

    def test_what_has_changed_since_it_was_blocked_is_left_to_you(self):
        folder, verdict = self.folder(self.job), self.row()["check_result"]

        def write(name: str, text: str):
            return lambda: (folder / name).write_text(text, encoding="utf-8")

        def job(**fields):
            def change() -> None:
                self.conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in fields)} WHERE id = ?", (*fields.values(), self.job))
                self.conn.commit()
            return change
        search = {**CFG, "guard": {**CFG["guard"], "max_resume_pages": 9}}
        for name, change, cfg in (
                ("the resume edited", write("resume.md", RESUME + "\n"), CFG), ("a letter written", write("cover-letter.md", "Hello.\n"), CFG),
                ("a document edited in Word", write("Alex_Rivera_Resume_Halcyon.docx", "Mine."), CFG),
                ("a line of facts.md edited", lambda: self.edit(FACT, "- Hired 5 engineers; 2 promoted"), CFG),
                ("a rule changed", lambda: None, search), ("the posting changed", job(description="Another posting."), CFG),
                ("the title changed", job(title="Clerk"), CFG), ("passed on", job(status="passed"), CFG),
                ("sent", job(applied_at=store.now()), CFG), ("its folder gone", job(app_folder="applications/none"), CFG)):
            with self.subTest(name):
                was, files = self.row(), {path: path.read_bytes() for path in folder.iterdir()}
                change()
                self.assertEqual(recheck.waiting(self.conn, cfg), set())
                rows = [row for row in recheck._still_to_check(self.conn, cfg, set()) if row["id"] == self.job]
                self.assertEqual(rows, [])
                self.assertEqual(self.row()["check_result"], verdict)
                self.facts.write_bytes(self.was)
                for path in folder.iterdir():
                    path.unlink()
                for path, data in files.items():
                    path.write_bytes(data)
                job(**{key: was[key] for key in ("description", "title", "status", "applied_at", "app_folder")})()
                self.assertEqual(recheck.waiting(self.conn, CFG), {self.job})  # As it was, so the row's change is what held it.

    def test_an_edit_made_before_the_block_is_no_reason_to_leave_it(self):
        # The block is of your edit, so the new check is of the same text.
        from pyrite import handedit

        handedit.remember(self.conn, self.row(), ["resume.md"])
        self.conn.commit()
        self.look()
        self.assertEqual(self.row()["status"], "ready")

    def test_lines_added_to_the_fact_bank_since_dont_hold_it_back(self):
        self.add_line()
        self.look()
        self.assertEqual(self.row()["status"], "ready")
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? ORDER BY id DESC LIMIT 1", (self.job,)).fetchone()[0]
        self.assertEqual(detail, "The fact check was updated, you added to your fact bank, and this draft passes now. The draft itself didn't change.")

    def test_a_block_from_an_older_version_is_told_by_when_its_files_were_saved(self):
        self.as_an_older_version_left_it()
        later = time.time() + 60
        for name, change in (
                ("the resume", lambda: os.utime(self.folder(self.job) / "resume.md", (later, later))),
                ("the fact bank", lambda: os.utime(self.facts, (later, later))),
                ("the posting", lambda: store.log_event(self.conn, self.job, "edited", "Description: changed"))):
            with self.subTest(name):
                self.assertEqual(recheck.waiting(self.conn, CFG), {self.job})
                with mock.patch.object(store, "now", return_value=(datetime.now(UTC) + timedelta(minutes=1)).isoformat(timespec="seconds")):
                    change()
                self.assertEqual(recheck.waiting(self.conn, CFG), set())
                now = time.time() - 60
                os.utime(self.folder(self.job) / "resume.md", (now, now))
                os.utime(self.facts, (now, now))
                self.conn.execute("DELETE FROM events WHERE job_id = ? AND kind = 'edited'", (self.job,))
        self.conn.commit()
        self.look()
        self.assertEqual(self.row()["status"], "ready")

    def test_no_run_writes_it_before_the_check_has_had_its_turn(self):
        written, skipped = self.in_line()
        self.assertEqual((written, skipped), ([], "check"))
        self.spawned.reset_mock()
        with self.refusing(self.job):
            tasks.run(self.conn, CFG, self.conn.execute("SELECT id FROM tasks WHERE kind = ?", (tasks.RECHECK,)).fetchone()[0])
            self.assertEqual(self.in_line(), ([self.job], None))

    def test_one_the_check_cant_read_is_left_to_the_run_after_it(self):
        with mock.patch.object(checks, "check_application", side_effect=PermissionError(13, "in use")):
            self.look()
        self.assertEqual(self.in_line(), ([self.job], None))

    def test_to_do_says_the_run_leaves_it_until_then(self):
        order = next(order for order in server._state_now()["orders"] if order.get("job_id") == self.job)
        self.assertIn("The fact check was updated, so the daily run leaves it until it's been checked again.", json.dumps(order))

    def test_one_being_rewritten_is_left_to_that(self):
        for by in (drafthold.REWRITE, drafthold.RUN):
            with self.subTest(by), drafthold.holding(self.conn, self.job, by):
                self.look()
                self.assertEqual(self.row()["status"], "needs_fix")
                server._state_now()
                self.spawned.assert_not_called()  # Not again and again while it's held.
        self.look()
        self.assertEqual(self.row()["status"], "ready")

    def test_one_edited_as_its_turn_comes_is_left_alone(self):
        def held(*args, **kwargs):
            (self.folder(self.job) / "resume.md").write_text(RESUME + "\nMine.\n", encoding="utf-8")
            return contextlib.nullcontext()
        verdict = self.row()["check_result"]
        with mock.patch.object(drafthold, "holding", side_effect=held):
            self.look()
        self.assertEqual((self.row()["status"], self.row()["check_result"]), ("needs_fix", verdict))

    def test_an_update_a_restart_or_put_back_stops_it_and_it_goes_on_after(self):
        real = checks.check_application

        def asked(*args, **kwargs):
            holding.enter_context(tasks.recheck_aside(self.conn))
            return real(*args, **kwargs)
        with contextlib.ExitStack() as holding, mock.patch.object(tasks, "_recheck_there", return_value=False), \
                mock.patch.object(checks, "check_application", side_effect=asked):
            self.look()
            self.assertEqual(self.row()["status"], "needs_fix")  # The ready one came first, and it stopped there.
            self.assertTrue(self.said().endswith("1 more follows."))
        self.look()
        self.assertEqual(self.row()["status"], "ready")

    def test_one_that_changes_while_its_checked_isnt_taken_for_what_was_checked(self):
        real = checks.check_application

        def saved_meanwhile(folder, *args, **kwargs):
            report = real(folder, *args, **kwargs)
            (folder / "resume.md").write_text(RESUME + "\nMine.\n", encoding="utf-8")
            return {**report, "ok": False, "errors": [RULE]}
        with mock.patch.object(checks, "check_application", side_effect=saved_meanwhile):
            pipeline.finish_job(self.conn, CFG, self.job, count_try=False)
        with a_newer_checker("100"):
            self.assertEqual(recheck.waiting(self.conn, CFG), set())

    def test_the_demo_waits_for_nothing(self):
        with mock.patch.object(recheck, "IS_EXAMPLE", True):
            self.assertEqual(recheck.waiting(self.conn, CFG), set())


class WithTheDashboardClosed(Updated):
    """`pyrite run` with nothing else to check the drafts again: the run does it first, with no Claude call."""

    def run_it(self, work=daily.run) -> tuple[str, mock.Mock]:
        """What the run said, and the stand-in for writing a draft."""
        with mock.patch.object(daily, "tailor", return_value=False) as tailor, mock.patch.object(claude_code, "ask", side_effect=AssertionError("asked")):
            said = work(self.conn, CFG, claude="claude")
        self.spawned.assert_not_called()
        return said, tailor

    def test_the_run_checks_it_first_and_writes_only_what_still_fails(self):
        for work in (daily.run, daily.tailor_batch):
            with self.subTest(work.__name__):
                said, tailor = self.run_it(work)
                tailor.assert_not_called()
                self.assertEqual(self.statuses(), ["ready", "ready"])
                self.assertNotIn("Left alone", said)
                self.conn.execute("DELETE FROM tasks")
                self.block_again()

    def block_again(self):
        with mock.patch.object(checks, "CHECKER_VERSION", "old"):
            self.block()

    def test_one_that_still_fails_is_written_in_the_same_run(self):
        with self.refusing(self.job):
            _, tailor = self.run_it()
        self.assertEqual([call.args[2] for call in tailor.call_args_list], [self.job])

    def test_the_run_keeps_nothing_waiting_for_its_process(self):
        self.run_it()
        self.assertFalse(tasks._recheck_there(self.conn))
        row = self.conn.execute("SELECT * FROM tasks WHERE kind = ?", (tasks.RECHECK,)).fetchone()
        self.assertEqual((row["ok"], row["pid"]), (1, None))

    def test_one_it_cant_check_now_is_named(self):
        for work in (daily.run, daily.tailor_batch):
            with self.subTest(work.__name__), mock.patch.object(recheck.update, "moved", return_value=True):
                said, tailor = self.run_it(work)
                tailor.assert_not_called()
                self.assertIn("Left alone until the updated fact check has read it again: Halcyon Instruments (", said)
                self.assertNotIn("Nothing was waiting", said)

    def test_a_fact_bank_being_edited_waits(self):
        self.add_line(minutes_ago=0)
        said, tailor = self.run_it()
        tailor.assert_not_called()
        self.assertEqual(self.statuses(), ["ready", "needs_fix"])
        self.assertIn("Left alone until", said)

    def test_the_queue_says_which(self):
        found = pipeline.queue(self.conn, CFG)
        self.assertEqual(found["unchecked"], [self.job])
        data = {"hours_since_sweep": None, "failing_sources": [], "to_triage": [], "to_tailor": [], "stopped_retrying": [],
                "to_check_again": found["unchecked"]}
        self.assertIn(f"so the next run checks them again first: #{self.job}.", words.queue(data))


class WithNoUpdate(Blocked):
    def test_a_block_by_this_checker_stands(self):
        self.add_line()
        self.look()
        self.assertEqual(self.row()["status"], "needs_fix")
        self.assertEqual(self.in_line(), ([self.job], None))

    def test_what_it_was_judged_on_is_no_pass(self):
        verdict = self.verdict()
        self.assertNotIn("checked", verdict)
        self.assertNotIn("checked_sources", verdict)
        self.assertTrue(checks.not_covered(self.folder(self.job), CFG, verdict, None))
        self.assertEqual(set(verdict[pipeline.JUDGED_ON]), {"files", "sources", "posting"})
        self.assertFalse(str(WORKSPACE) in json.dumps(verdict[pipeline.JUDGED_ON]))


if __name__ == "__main__":
    unittest.main()
