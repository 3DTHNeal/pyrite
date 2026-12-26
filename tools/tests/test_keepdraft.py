"""A draft survives whatever stops the run that was writing it (#779), and a pass to clear warnings changes only the file
a warning named (#862): one table over the daily run, the rewrites and generic resumes, stopped at each step."""
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import textwrap
import time
import unittest
import unittest.mock as mock
from datetime import UTC, datetime, timedelta

from support import CFG, CODE_ROOT, LETTER

from pyrite import checks, claude_code, daily, drafthold, drafts, generic, handedit, keepdraft, launch, pipeline, refresh, secondcopy, server, store, util
from test_build_set import DASHED, Built

HALF = "# Jordan Ellis\nhalf writ"  # What was on disk when it stopped.
BAD = "\n- Raised uptime 77%.\n"
GOOD = "\n- Kept a clean lab.\n"
STEPS = ("claude", "check", "build", "verdict")


class Killed(BaseException):
    """The process ended there and nothing after it ran, as with a power cut."""


class Stopping(Built):
    """Built, with a run that stops at a step of a chosen call to Claude, either by a signal or killed outright."""

    def runs(self, step, call, *texts, killed=False, file="resume.md"):
        """Claude hands over each of `texts` in turn, and the run stops at `step` of its `call`-th one. The text is the
        file's, both edited in place and handed back, so it does for every run."""
        end = Killed() if killed else SystemExit(143)
        calls = {"claude": 0, "ended": 0}  # A stop comes once: what cleans up after it isn't stopped too.

        def claude(cmd, input=None, **kw):
            calls["claude"] += 1
            now = calls["claude"] == call and step == "claude"
            text = HALF if now else texts[calls["claude"] - 1]
            if "--allowedTools" in cmd:  # A rewrite's Claude has no tools, so it leaves nothing half written.
                (self.folder / file).write_text(text, encoding="utf-8")
            if now:
                raise end
            return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="{file}">\n{text}</document>\nDone.', stderr="")

        def then(name, real, after):
            def run(*args, **kw):
                here = calls["claude"] == call and step == name and not calls["ended"]
                found = None if here and not after else real(*args, **kw)
                if here:
                    calls["ended"] = 1
                    raise end
                return found
            return run
        patches = [mock.patch.object(claude_code, "run_process", side_effect=claude),
                   mock.patch.object(checks, "check_application", then("check", checks.check_application, False)),
                   mock.patch.object(pipeline, "_build", then("build", self.make, True)),
                   mock.patch.object(pipeline, "_keep_verdict", then("verdict", pipeline._keep_verdict, True))]
        if killed:
            patches.append(mock.patch.object(keepdraft, "_mend", lambda *args: None))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            with self.assertRaises(type(end)):
                self.does()
        if killed:
            self.dead()

    def dead(self):
        """The holds and notes of this process read as those of one that's gone."""
        for key, value in self.conn.execute("SELECT key, value FROM meta WHERE key LIKE 'draft_hold:%' OR key LIKE 'run_process:%'").fetchall():
            store.set_meta(self.conn, key, json.dumps({**json.loads(value), "pid_started": "another"}))
        self.conn.commit()

    def lines(self):
        return [detail for kind, detail in self.said() if "stopped" in (detail or "")]

    def aside(self):
        place = self.folder / keepdraft.SET_ASIDE
        return {path.name: path.read_text(encoding="utf-8") for path in place.iterdir()} if place.is_dir() else {}

    def open(self):
        return server.job_detail(self.conn, self.job, CFG)

    def files(self):
        return {path.relative_to(self.folder).as_posix(): path.read_bytes() for path in self.folder.rglob("*") if path.is_file()}

    def assertSettled(self):
        """Nothing is left to put back, and opening the draft again changes nothing."""
        self.assertFalse((self.folder / keepdraft.KEPT).exists())
        before, said = self.files(), self.said()
        self.open()
        self.assertEqual((self.files(), self.said()), (before, said))

    def blocked_first(self):
        self.resume.write_text(self.draft + BAD, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()


class EveryStep(Stopping):
    """Each run, each step, a signal and a kill."""

    def again(self):
        """A workspace as it was before the last row of the table."""
        self.tearDown()
        self.doCleanups()
        self.setUp()

    def rows(self):
        for killed in (False, True):
            for step in STEPS:
                yield killed, step

    def start(self, which):
        refresh.begin(self.conn, self.job, which)
        self.does = lambda: refresh.run(self.conn, CFG, self.job, claude="claude")

    def test_the_first_draft(self):
        # Nothing was there before, so what's half written isn't left as the draft. One the run judged stays.
        for killed, step in self.rows():
            with self.subTest(step=step, killed=killed):
                self.again()
                self.resume.unlink()
                (self.folder / "notes.md").unlink()
                self.does = self.tailor
                self.runs(step, 1, self.draft + BAD if step == "verdict" else self.draft, killed=killed)
                self.open()
                if step == "verdict":
                    self.assertEqual((self.row()["status"], self.resume.read_text(encoding="utf-8")), ("needs_fix", self.draft + BAD))
                else:
                    self.assertEqual(self.row()["status"], "shortlisted")
                    self.assertFalse(self.resume.exists())
                    self.assertEqual(len(self.lines()), 1)
                    self.assertIn("nothing it wrote was kept", self.lines()[0])
                    self.assertEqual(self.aside(), {"resume.previous.md": HALF if step == "claude" else self.draft})
                self.assertSettled()

    def test_a_blocked_draft_the_daily_run_tries_again(self):
        for killed, step in self.rows():
            with self.subTest(step=step, killed=killed):
                self.again()
                self.blocked_first()
                was = self.verdict()
                self.does = self.tailor
                self.runs(step, 1, self.draft + "\n- Raised yield 99%.\n" if step == "verdict" else self.draft, killed=killed)
                self.open()
                self.assertEqual(self.row()["status"], "needs_fix")
                if step == "verdict":
                    self.assertIn("99%", self.resume.read_text(encoding="utf-8"))
                    self.assertIn("99%", json.dumps(self.verdict()["errors"]))
                else:
                    self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + BAD)
                    self.assertEqual(self.verdict(), was)
                    self.assertEqual(len(self.lines()), 1)
                self.assertSettled()

    def test_a_pass_to_clear_warnings(self):
        # Ready before it, so ready after it, whichever way the pass was going.
        for file in ("daily", "refresh"):
            for killed, step in self.rows():
                for good in (True, False) if step != "build" else (True,):  # A blocked draft is never built.
                    with self.subTest(file, step=step, killed=killed, good=good):
                        self.again()
                        passed = self.draft + DASHED
                        if file == "daily":
                            self.does = self.tailor
                        else:
                            self.pass_it()
                            self.start(refresh.RESUME_KIND)
                        self.runs(step, 2, passed, self.draft + (GOOD if good else BAD), killed=killed)
                        self.open()
                        self.assertEqual(self.row()["status"], "ready")
                        text = self.resume.read_text(encoding="utf-8")
                        if step == "verdict" and good:
                            self.assertEqual(text, self.draft + GOOD)  # Passed as it stands, so it stays.
                        else:
                            self.assertEqual(text, passed)
                            if step != "claude" or file == "daily":  # Else nothing had changed to go back.
                                self.assertEqual(len(self.lines()), 1, self.said())
                                self.assertIn(store.PUT_BACK, self.lines()[0])
                        # Only documents may be behind the text, and then the page says to check it again.
                        behind = checks.changed_since(self.folder, self.verdict()["checked"])
                        self.assertTrue(all(name.endswith((".pdf", ".txt", ".docx")) for name in behind), behind)
                        self.assertTrue(killed or not behind, behind)
                        self.assertSettled()

    def test_a_rewrite_you_asked_for(self):
        for blocked in (False, True):
            for killed, step in self.rows():
                with self.subTest(blocked=blocked, step=step, killed=killed):
                    self.again()
                    if blocked:
                        self.blocked_first()
                    else:
                        self.pass_it()
                    was, text = self.verdict(), self.resume.read_text(encoding="utf-8")
                    self.start(refresh.RESUME_KIND)
                    bad = step == "verdict"
                    self.runs(step, 1, self.draft + ("\n- Raised yield 99%.\n" if bad else GOOD), killed=killed)
                    self.open()
                    self.assertEqual(self.resume.read_text(encoding="utf-8"), text)
                    self.assertEqual(self.row()["status"], "needs_fix" if blocked else "ready")
                    self.assertEqual({**self.verdict(), "checked_at": ""}, {**was, "checked_at": ""})
                    self.assertEqual(self.state()["state"], "failed")
                    self.assertIn("the draft is as it was before it", self.state()["detail"])
                    self.assertSettled()

    def test_a_generic_resume(self):
        rel = "applications/generic/2026-12-01-general"
        for killed, step in self.rows():
            if step == "build":
                continue  # Its documents have names of their own, and go aside before each check.
            with self.subTest(step=step, killed=killed):
                self.again()
                first, second = self.draft + BAD, self.draft
                self.folder = folder = self.root / rel

                def made(key, folder=folder):
                    folder.mkdir(parents=True)
                    generic._write_record(folder, {"lean": None})
                    return rel
                with mock.patch.object(generic, "new_folder", made):
                    self.does = lambda: generic.write(self.conn, CFG, None, "claude", time.monotonic() + 3600)
                    if step == "verdict":  # Kept by record_check(), which is a generic resume's own.
                        real, seen = generic.record_check, []

                        def recorded(*args, real=real, seen=seen, killed=killed):
                            real(*args)
                            seen.append(1)
                            if len(seen) == 2:
                                raise Killed if killed else SystemExit(143)
                        with mock.patch.object(generic, "record_check", recorded):
                            self.runs("none", 2, first, second, killed=killed)
                    else:
                        self.runs(step, 2, first, second, killed=killed)
                if killed:
                    record = json.loads((folder / keepdraft.KEPT / keepdraft.RECORD).read_text(encoding="utf-8"))
                    listed = generic.listing(CFG)[0]  # Its process is still there, so it's left alone.
                    self.assertTrue((folder / keepdraft.KEPT).exists())
                    keepdraft._write(folder, {**record, "pid_started": "another"})
                listed = generic.listing(CFG)[0]
                self.assertEqual((folder / "resume.md").read_text(encoding="utf-8"), second if step == "verdict" else first)
                self.assertEqual(listed["verdict"], "passed" if step == "verdict" else "blocked")
                self.assertFalse((folder / keepdraft.KEPT).exists())


class AGenericResumeWhoseSecondTryFails(Stopping):
    def test_it_keeps_its_first_text_which_its_verdict_is_of(self):
        calls = []

        def claude(cmd, input=None, **kw):
            calls.append(1)
            here = next((self.root / generic.FOLDER).iterdir())
            (here / "resume.md").write_text(self.draft + BAD if len(calls) == 1 else HALF, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, len(calls) - 1, stdout="Done.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=claude), self.assertRaises(claude_code.ClaudeFailed):
            generic.write(self.conn, CFG, None, "claude", time.monotonic() + 3600)
        folder = next((self.root / generic.FOLDER).iterdir())
        self.assertEqual((folder / "resume.md").read_text(encoding="utf-8"), self.draft + BAD)
        self.assertEqual(generic.listing(CFG)[0]["verdict"], "blocked")


class NeverOverSomethingNewer(Stopping):
    """What a killed run left goes back only over what the run itself wrote."""

    def setUp(self):
        super().setUp()
        self.pass_it()

    def killed(self, tools=True):
        """A ready draft whose pass to clear warnings was killed half way, or without `tools`, a rewrite of it."""
        if tools:
            self.resume.write_text(self.draft + DASHED, encoding="utf-8")
            report = pipeline.finish_job(self.conn, CFG, self.job)
            self.conn.commit()
            self.does = lambda: daily.polish(self.conn, CFG, self.job, "applications/acme", ["claude", "--allowedTools"], report,
                                             time.monotonic() + 3600, claude_code.profile_snapshot(self.root))
            self.runs("claude", 1, killed=True)
        else:
            refresh.begin(self.conn, self.job)
            self.does = lambda: refresh.run(self.conn, CFG, self.job, claude="claude")
            self.runs("check", 1, self.draft + GOOD, killed=True)

    def test_a_sent_job_is_never_touched(self):
        self.killed()
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        self.conn.commit()
        before = self.files()
        self.open()
        with contextlib.suppress(drafthold.Held), drafthold.holding(self.conn, self.job, drafthold.CHECK):
            pass
        self.assertEqual(self.files(), before)

    def test_a_draft_half_written_cant_be_marked_sent(self):
        self.killed()
        with self.assertRaisesRegex(ValueError, "half written.*Check again.*I applied after that"):
            server.apply_action(self.conn, self.job, {"action": "status", "status": "applied"}, CFG)
        self.assertIsNone(self.row()["applied_at"])
        server.apply_action(self.conn, self.job, {"action": "recheck"}, CFG)
        self.assertReady(self.draft + DASHED)
        server.apply_action(self.conn, self.job, {"action": "status", "status": "applied"}, CFG)
        self.assertTrue(self.row()["applied_at"])
        self.assertEqual({path.name for path in store.sent_copies(self.folder)} & {"resume.md"}, {"resume.md"})

    def test_a_draft_saved_in_the_editor_since_stays(self):
        self.killed()
        mine = self.draft + "\n- Mine.\n"
        self.resume.write_text(mine, encoding="utf-8")
        store.log_event(self.conn, self.job, drafts.EDITED, "You edited resume.md on the dashboard.")
        self.conn.commit()
        self.open()
        self.assertEqual(self.resume.read_text(encoding="utf-8"), mine)
        self.assertSettled()

    def test_the_editor_itself_opens_and_saves_the_draft_put_back(self):
        self.killed()
        job = self.open()
        self.assertEqual(job["draft_text"]["resume"], self.draft + DASHED)
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft + GOOD, "base": job["draft_hash"]})
        self.assertReady(self.draft + GOOD)
        self.assertSettled()

    def test_a_save_from_a_page_opened_before_the_stop_is_asked_to_look_again(self):
        self.killed()
        base = drafts.hashes({"resume": HALF, "letter": None})
        with self.assertRaisesRegex(ValueError, "changed since you opened the editor"):
            drafts.save(self.conn, CFG, self.job, {"resume": HALF + "ten by me", "base": base})
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + DASHED)

    def test_a_file_changed_in_a_text_editor_since_stays_with_the_earlier_one_beside_it(self):
        for tools in (True, False):
            with self.subTest(tools=tools):
                self.killed(tools)
                earlier = self.draft + (DASHED if tools else "")
                self.resume.write_text("# Mine\n", encoding="utf-8")
                if tools:  # While Claude had the file, only the time tells: this is after it could have written.
                    later = (datetime.now(UTC) + timedelta(hours=1)).timestamp()
                    os.utime(self.resume, (later, later))
                self.open()
                self.assertEqual(self.resume.read_text(encoding="utf-8"), "# Mine\n")
                self.assertIn(earlier, self.aside().values())
                self.assertIn("your version stays", self.lines()[-1])
                self.assertIn("The earlier version is in set-aside/", self.lines()[-1])
                # Only the clock told it from the run's own, which goes on while the computer sleeps, so it says so (#898).
                self.assertEqual("If you didn't change it, the run did" in self.lines()[-1], tools)
                self.assertSettled()
                # And it stays yours to the run that comes next, as an edit saved on the dashboard does.
                self.assertEqual(handedit.edited(self.conn, store.get_job(self.conn, self.job)), ["resume.md"])
                self.assertTrue(drafts.hand_edited(self.conn, self.job), "so the page asks before a rewrite throws it away")
                self.resume.write_text(self.draft, encoding="utf-8")
                self.pass_it()

    def test_a_blocked_try_that_stays_is_a_draft_to_fix(self):
        for which in ("changed since", "copy unread"):
            with self.subTest(which):
                refresh.begin(self.conn, self.job)
                self.does = lambda: refresh.run(self.conn, CFG, self.job, claude="claude")
                self.runs("claude", 2, self.draft + BAD, killed=True)
                self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + BAD)
                if which == "changed since":
                    self.resume.write_text(self.draft + BAD + "\nA word of mine.\n", encoding="utf-8")
                else:
                    for path in (self.folder / keepdraft.KEPT).glob("*.md"):
                        path.write_bytes(b"")
                job = self.open()
                self.assertIn("77%", self.resume.read_text(encoding="utf-8"))
                self.assertEqual((job["status"], job["check_result"]["ok"]), ("needs_fix", False))
                self.assertSettled()
                self.resume.write_text(self.draft, encoding="utf-8")
                self.pass_it()

    def test_a_run_still_going_is_left_alone(self):
        self.killed()
        with mock.patch.object(drafthold, "holder", return_value=drafthold.RUN):
            self.open()
        self.assertEqual(self.resume.read_text(encoding="utf-8"), HALF)

    def test_a_file_held_open_is_put_back_the_next_time(self):
        self.killed()
        with mock.patch.object(pipeline, "_restore", side_effect=util.Busy(13, "Permission denied")):
            self.open()
            self.assertEqual(self.resume.read_text(encoding="utf-8"), HALF)
            with self.assertRaisesRegex(drafthold.Held, "Close any program that has it open"):
                drafts.save(self.conn, CFG, self.job, {"resume": "# Mine\n"})
            self.assertIsNone(drafthold.holder(self.conn, self.job))
        self.open()
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + DASHED)
        self.assertEqual(len(self.lines()), 1)
        self.assertSettled()

    def test_stopped_while_putting_it_back_it_goes_on_the_next_time(self):
        self.killed()
        with mock.patch.object(store, "log_event", side_effect=Killed), self.assertRaises(Killed):
            self.open()
        self.dead()
        self.open()
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + DASHED)
        self.assertEqual(len(self.lines()), 1)
        self.assertSettled()

    def test_a_copy_that_cant_be_read_is_never_put_back(self):
        self.killed()
        for path in (self.folder / keepdraft.KEPT).glob("*.md"):
            path.write_bytes(b"")  # As a power cut can leave a file.
        self.open()
        self.assertEqual(self.resume.read_text(encoding="utf-8"), HALF)
        self.assertIn("can't be read", self.lines()[0])
        self.assertSettled()

    def test_a_record_that_makes_no_sense_changes_nothing(self):
        for text in ("", "null", "[]", "{}", '{"files": 3}', "\x00\x00"):
            with self.subTest(text):
                place = self.folder / keepdraft.KEPT
                place.mkdir(exist_ok=True)
                (place / keepdraft.RECORD).write_text(text, encoding="utf-8")
                self.open()
                self.assertReady(self.draft)
                self.assertTrue(pipeline.check_ready_again(self.conn, CFG, self.row())["ok"])
                self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])

    def test_a_draft_that_cant_be_kept_isnt_written(self):
        self.claude(self.draft + GOOD)
        with mock.patch.object(util, "write_bytes_atomic", side_effect=OSError(28, "No space left on device")):
            self.assertFalse(self.refresh())
        self.assertEqual(self.prompts, [])
        self.assertIn("No space left", self.state()["detail"])
        self.assertReady(self.draft)


class ACopyOfTheDatabasePutBack(Stopping):
    """A verdict that came back with a copy of the database isn't the stopped run's, so it doesn't settle the draft (#779)."""

    def test_the_text_last_judged_goes_back(self):
        first = self.draft + "\n- Raised yield 99%.\n"
        yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat(timespec="seconds")
        for stamp in (yesterday, None):  # None as a verdict from before Pyrite kept when it was made.
            with self.subTest(checked_at=stamp), contextlib.closing(sqlite3.connect(":memory:")) as copy:
                self.tearDown()
                self.doCleanups()
                self.setUp()
                self.blocked_first()
                old = {key: value for key, value in {**self.verdict(), "checked_at": stamp}.items() if value}
                self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(old), self.job))
                self.conn.commit()
                self.conn.backup(copy)
                self.does = self.tailor
                self.runs("claude", 2, first, killed=True)  # Try 1 was judged and blocked, and try 2 is half written.
                judged = self.verdict()
                copy.backup(self.conn)
                self.assertEqual(self.verdict(), old)
                with self.assertRaisesRegex(ValueError, "half written"):
                    server.apply_action(self.conn, self.job, {"action": "status", "status": "applied"}, CFG)
                self.open()
                self.assertEqual(self.resume.read_text(encoding="utf-8"), first)
                self.assertEqual((self.row()["status"], self.verdict()), ("needs_fix", judged))
                self.assertEqual(self.aside(), {"resume.previous.md": HALF})
                self.assertEqual(len(self.lines()), 1, self.said())
                self.assertSettled()


class StoppedAsAClearingPassBegins(Stopping):
    def test_the_rewrite_that_passed_stays_with_its_verdict(self):
        # The clearing pass's record is the one on disk, and the rewrite's block is the one that hears the stop.
        self.pass_it()
        rewrite, real, records = self.draft + DASHED, keepdraft._keep, []
        refresh.begin(self.conn, self.job)
        self.claude(rewrite)

        def keep(*args):
            kept = real(*args)
            records.append(kept)
            if len(records) == 2:
                raise SystemExit(143)
            return kept
        with mock.patch.object(keepdraft, "_keep", keep), self.assertRaises(SystemExit):
            refresh.run(self.conn, CFG, self.job, claude="claude")
        self.assertReady(rewrite)
        self.assertEqual(self.said()[-1], (refresh.DONE, "Rewrote the resume."))
        self.assertSettled()


class CheckedAgainAfterAKill(Stopping):
    """A ready draft whose pass to clear warnings was killed before Claude changed anything, then checked by itself."""

    def setUp(self):
        super().setUp()
        self.facts = checks.ROOT / checks.FACTS_FILE
        self.addCleanup(self.facts.write_bytes, self.facts.read_bytes())
        self.text = self.draft + DASHED + "- Kept the kestrel running.\n"
        self.resume.write_text(self.text, encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        self.does = lambda: daily.polish(self.conn, CFG, self.job, "applications/acme", ["claude"], report, time.monotonic() + 3600,
                                         claude_code.profile_snapshot(self.root))
        self.runs("claude", 1, killed=True)
        self.assertReady(self.text)
        self.assertTrue((self.folder / keepdraft.KEPT).exists())

    def again(self):
        return pipeline.check_ready_again(self.conn, CFG, self.row())

    def test_a_block_stands_when_the_job_is_opened(self):
        text = self.facts.read_text(encoding="utf-8")
        self.facts.write_text(text.replace("## Do not use\n", "## Do not use\n- Codename Kestrel\n", 1), encoding="utf-8")
        self.assertFalse(self.again()["ok"])
        blocked = self.verdict()
        self.open()
        self.assertEqual((self.row()["status"], self.verdict()), ("needs_fix", blocked))
        self.assertSettled()

    def test_one_that_still_passes_is_ready(self):
        self.assertTrue(self.again()["ok"])
        self.assertReady(self.text)
        self.assertSettled()

    def test_one_that_cant_be_put_back_yet_isnt_judged(self):
        self.resume.write_text(HALF, encoding="utf-8")
        was = self.verdict()
        with mock.patch.object(pipeline, "_restore", side_effect=util.Busy(13, "Permission denied")):
            self.assertIsNone(self.again())
        self.assertEqual((self.row()["status"], self.verdict()), ("ready", was))
        self.open()
        self.assertReady(self.text)


class TheListAfterAKill(Stopping):
    """Where each draft stands is settled before To do and the run's queue read it, not when its panel opens (#898)."""

    def killed_clearing(self, step="verdict"):
        self.does = self.tailor
        self.runs(step, 2, self.draft + DASHED, self.draft + BAD, killed=True)

    def test_the_draft_that_passed_is_ready_without_its_panel_opened(self):
        for step in ("claude", "check", "verdict"):
            with self.subTest(step):
                self.killed_clearing(step)
                keepdraft.mend_all(self.conn)
                self.assertReady(self.draft + DASHED)
                self.assertSettled()
                self.tearDown()
                self.doCleanups()
                self.setUp()

    def test_the_dashboards_state_settles_it_first(self):
        self.killed_clearing()
        self.assertEqual(self.row()["status"], "needs_fix")
        with mock.patch.object(server, "connect", return_value=self.conn), \
                mock.patch.object(server, "closing", contextlib.nullcontext), mock.patch.object(server, "load_config", return_value=CFG), \
                mock.patch.object(server.recheck, "by_itself", return_value=False):
            job = next(job for job in server._state_now()["jobs"] if job["id"] == self.job)
        self.assertEqual(job["status"], "ready")
        self.assertSettled()

    def test_the_daily_run_asks_claude_nothing_about_it(self):
        self.killed_clearing()
        with mock.patch.object(claude_code, "run_process", side_effect=AssertionError("asked")):
            daily.run(self.conn, CFG, claude="claude")
        self.assertReady(self.draft + DASHED)

    def test_a_run_still_going_keeps_its_draft(self):
        with drafthold.holding(self.conn, self.job, drafthold.RUN), \
                keepdraft.writing(self.conn, self.folder, ["resume.md"], job_id=self.job):
            self.resume.write_text(HALF, encoding="utf-8")
            keepdraft.mend_all(self.conn)
            self.assertEqual(self.resume.read_text(encoding="utf-8"), HALF)

    def test_one_that_cant_be_put_back_yet_stops_no_state(self):
        self.killed_clearing()
        with mock.patch.object(pipeline, "_restore", side_effect=PermissionError("open in Word")):
            keepdraft.mend_all(self.conn)
        keepdraft.mend_all(self.conn)
        self.assertReady(self.draft + DASHED)

    def test_a_record_that_cant_be_followed_stops_no_run(self):
        self.killed_clearing()
        record = self.folder / keepdraft.KEPT / keepdraft.RECORD
        whole = json.loads(record.read_text(encoding="utf-8"))
        for broken in ({key: value for key, value in whole.items() if key != "event"}, {**whole, "names": None}):
            record.write_text(json.dumps(broken), encoding="utf-8")
            with contextlib.redirect_stderr(io.StringIO()):
                keepdraft.mend_all(self.conn)


class ARewriteAfterAKilledOne(Stopping):
    """A new rewrite is going while it goes, though what the killed one left is said as it starts (#898)."""

    def test_it_says_running_and_the_old_ones_line_comes_before_it(self):
        self.does = lambda: (refresh.begin(self.conn, self.job), refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertReadyFirst()
        self.runs("check", 1, self.draft + GOOD, killed=True)
        refresh.begin(self.conn, self.job)
        self.assertEqual(refresh.states(self.conn)[self.job]["state"], "running")
        kinds = [kind for kind, _ in self.said()]
        self.assertLess(len(kinds) - 1 - kinds[::-1].index(refresh.FAILED), len(kinds) - 1 - kinds[::-1].index(refresh.KINDS[refresh.RESUME_KIND].started))
        with drafthold.holding(self.conn, self.job, drafthold.REWRITE):  # As its run claims the draft.
            self.assertEqual(refresh.states(self.conn)[self.job]["state"], "running")
        self.assertEqual(kinds, [kind for kind, _ in self.said()])

    def assertReadyFirst(self):
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()


class WhatReadsTheFolder(Stopping):
    def test_nothing_that_reads_a_draft_reads_the_copies(self):
        self.pass_it()
        listed, prints = pipeline.collect_files(self.folder), checks.fingerprints(self.folder)
        with keepdraft.writing(self.conn, self.folder, ("resume.md", "notes.md"), job_id=self.job):
            keepdraft._aside(self.folder, "resume.md", b"half")
            self.assertEqual((pipeline.collect_files(self.folder), checks.fingerprints(self.folder)), (listed, prints))
            self.assertEqual(checks.changed_since(self.folder, self.verdict()["checked"]), [])
            made = [path for path in self.folder.rglob("*") if path.is_file() and path.parent != self.folder]
            self.assertEqual(len(made), 4)
            for path in made:
                self.assertTrue(secondcopy.LEFT_OUT.fullmatch(path.name), path.name)
        self.assertFalse((self.folder / keepdraft.KEPT).exists())

    def test_a_draft_nothing_was_writing_is_only_looked_at(self):
        self.pass_it()
        before = self.files()
        self.open()
        self.assertEqual(self.files(), before)


class APassChangesOnlyWhatAWarningNamed(Stopping):
    """#862. The letter has the warning, and the pass changes something else as well."""
    CLAIM = "\n- Managed two firmware managers and owned the group's hiring.\n"
    DASHED_LETTER = LETTER.replace("\n\n", "\n\nI build — and I test.\n\n", 1)

    def test_every_other_file_goes_back_and_the_timeline_says_so(self):
        letter = self.DASHED_LETTER.replace("build — and I test", "build and I test")
        self.assertNotEqual(letter, self.DASHED_LETTER)
        table = {
            "the letter alone": ({"cover-letter.md": letter}, []),
            "the resume too": ({"cover-letter.md": letter, "resume.md": self.draft + self.CLAIM}, ["resume.md"]),
            "the notes too": ({"cover-letter.md": letter, "notes.md": "new notes"}, ["notes.md"]),
            "notes there were none of": ({"cover-letter.md": letter, "notes.md": "new notes"}, ["notes.md"]),
            "both": ({"cover-letter.md": letter, "resume.md": self.draft + self.CLAIM, "notes.md": "new"}, ["resume.md", "notes.md"]),
        }
        for run in ("daily", "again"):
            for name, (wrote, back) in table.items():
                with self.subTest(run, case=name):
                    self.tearDown()
                    self.doCleanups()
                    self.setUp()
                    notes = self.folder / "notes.md"
                    if name == "notes there were none of":
                        if run == "again":
                            continue  # Draft again always hands back notes.
                        notes.unlink()
                    self.letter.write_text(self.DASHED_LETTER, encoding="utf-8")
                    was_notes = notes.read_text(encoding="utf-8") if notes.exists() else None
                    calls = []

                    def claude(cmd, input=None, calls=calls, wrote=wrote, was_notes=was_notes, **kw):
                        calls.append(1)
                        now = {"resume.md": self.draft, "cover-letter.md": self.DASHED_LETTER, "notes.md": was_notes or "none"}
                        now = {**now, **wrote} if len(calls) == 2 else now
                        if "--allowedTools" in cmd and len(calls) == 2:
                            for file, text in wrote.items():
                                (self.folder / file).write_text(text, encoding="utf-8")
                        blocks = "".join(f'<document name="{file}">\n{text.strip()}\n</document>\n' for file, text in now.items())
                        return subprocess.CompletedProcess(cmd, 0, stdout=f"{blocks}Done.", stderr="")
                    with mock.patch.object(claude_code, "run_process", side_effect=claude):
                        if run == "daily":
                            self.assertTrue(self.tailor())
                        else:
                            self.pass_it()
                            self.assertTrue(self.refresh(refresh.AGAIN_KIND), self.said())
                    self.assertEqual(len(calls), 2, self.said())
                    self.assertReady()
                    self.assertEqual(self.letter.read_text(encoding="utf-8").strip(), letter.strip())
                    self.assertEqual(self.resume.read_text(encoding="utf-8").strip(), self.draft.strip())
                    self.assertEqual(notes.read_text(encoding="utf-8").strip() if notes.exists() else None, was_notes)
                    said = next(detail for kind, detail in self.said() if kind == "polished")
                    self.assertIn(". It changed 1 line in cover-letter.md.", said)  # A sentence of its own.
                    self.assertNotIn("..", said)
                    self.assertEqual("no warning named" in said, bool(back), said)
                    for file in back:
                        self.assertIn(file, said.partition("It also changed ")[2])
                    if run == "daily":
                        self.assertIn("The version before is in cover-letter.previous.md.", said)
                        self.assertEqual((self.folder / "cover-letter.previous.md").read_text(encoding="utf-8"), self.DASHED_LETTER)

    def test_which_file_a_request_is_about(self):
        report = {"documents": {"resume.md": {"warnings": ["odd words"]}, "cover-letter.md": {"warnings": ["Cover letter runs long"]}}}
        for asks, files in ((["odd words"], {"resume.md"}), (["Cover letter runs long"], {"cover-letter.md"}),
                            (["The resume uses 90% of the posting's skill terms"], {"resume.md"}),
                            (["Something else"], {"resume.md", "cover-letter.md"}), (["odd words", "Cover letter x"], {"resume.md", "cover-letter.md"})):
            with self.subTest(asks):
                self.assertEqual(keepdraft.asked_of(report, asks), files)
        self.assertEqual(keepdraft.asked_of({}, ["Resume uses an em dash"]), {"resume.md"})  # A verdict from before documents were noted.

    def test_lines_changed(self):
        for before, after, count in (("a\nb\nc", "a\nb\nc", 0), ("a\nb\nc", "a\nB\nc", 1), ("a\nb", "a\nb\nc", 1), ("a\nb\nc", "c", 2),
                                     (None, "a\nb", 2), ("a\r\nb", "a\nb", 0), ("", "", 0), ("a", None, 1)):
            with self.subTest(before=before, after=after):
                self.assertEqual(keepdraft.lines_changed(*(None if text is None else text.encode() for text in (before, after))), count)


class KilledForReal(Stopping):
    """A process of its own, killed outright while its Claude, also a real process, goes on writing."""

    def test_its_claude_is_ended_and_the_draft_goes_back(self):
        self.pass_it()
        self.resume.write_text(self.draft + DASHED, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        fake = self.root / "fake_claude.py"
        fake.write_text(textwrap.dedent(f"""
            import pathlib, time
            draft = pathlib.Path({str(self.resume)!r})
            for n in range(600):
                draft.with_suffix(".new").write_bytes(({HALF!r} + str(n)).encode())
                try:  # Whole each time, and again if the test is reading it, which Windows refuses.
                    draft.with_suffix(".new").replace(draft)
                except PermissionError:
                    pass
                time.sleep(0.05)
            """), encoding="utf-8")
        worker = self.root / "worker.py"
        worker.write_text(textwrap.dedent(f"""
            import sys
            sys.path.insert(0, {str(CODE_ROOT / "tools")!r})
            from pathlib import Path
            from pyrite import claude_code, drafthold, keepdraft, store
            store.ROOT = Path({str(self.root)!r})
            conn = store.connect(Path({str(self.root / "t.db")!r}))
            with drafthold.holding(conn, {self.job}, drafthold.RUN), keepdraft.writing(
                    conn, Path({str(self.folder)!r}), ("resume.md", "notes.md"), job_id={self.job}, said=(keepdraft.stopped_clearing("draft"),)):
                claude_code.run_process([sys.executable, {str(fake)!r}], "", store.ROOT, 60)
            """), encoding="utf-8")
        run = subprocess.Popen([sys.executable, str(worker)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        for _ in range(200):  # Until it has written, and is on record, which can come just after on a slow computer.
            if HALF.encode() in self.resume.read_bytes() and (keepdraft._read(self.folder) or {}).get("claude"):
                break
            time.sleep(0.1)
        self.open()  # While it's going, it's left alone.
        self.assertIn(HALF.encode(), self.resume.read_bytes())
        claude = json.loads((self.folder / keepdraft.KEPT / keepdraft.RECORD).read_text(encoding="utf-8"))["claude"]
        run.kill()
        run.wait()
        self.assertEqual(launch.process_started(claude["pid"]), claude["pid_started"])  # Going on alone.
        self.open()
        self.assertNotEqual(launch.process_started(claude["pid"]), claude["pid_started"])
        time.sleep(0.3)
        self.assertReady(self.draft + DASHED)
        self.assertTrue(next(iter(self.aside().values())).startswith(HALF))
        self.assertSettled()


if __name__ == "__main__":
    unittest.main()
