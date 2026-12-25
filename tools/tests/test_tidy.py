"""Tidying the applications folder: what's ready to send stays in it, what you sent goes to an archive, and a draft for a
job that's over and was never sent is moved aside, where it can still come back. Nothing is ever deleted."""
import contextlib
import errno
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest.mock as mock
from pathlib import Path

import support
from support import CFG as SHARED
from support import Base

from pyrite import claude_code, cli, daily, discover, drafthold, gaps, pipeline, places, secondcopy, server, store, tasks, tidy, tracking, words

assert support  # imported first, for the throwaway workspace

CFG = {key: value for key, value in SHARED.items() if key != "tidy"}  # As it is until you've said how to tidy.
NOTES = "# Acme: Engineer\n\n## Fit\n\nFine.\n\n## Gaps to prepare for\n\n1. **Kubernetes operators.** The record is silent.\n2. **Rust.** None.\n\n## Other\n\nMore.\n"
RESUME = f"{pipeline.document_names(CFG, 'Acme')[0]}.pdf"
APPS = store.ROOT / "applications"


def names(rows):
    return [row["title"] for row in rows]


class Tidying(Base):
    def setUp(self):
        super().setUp()
        self.kept = store.ROOT.parent / "applications-kept"
        shutil.rmtree(self.kept, ignore_errors=True)
        shutil.copytree(APPS, self.kept)
        self.addCleanup(self.back)
        for path in APPS.iterdir():
            shutil.rmtree(path)
        self.count = 0

    def back(self):
        shutil.rmtree(APPS, onerror=lambda fn, path, _err: (os.chmod(path, 0o700), fn(path)))
        self.kept.rename(APPS)

    def job(self, title, status, at="applications", files=None, **kw):
        """A job with a folder of its own, as Claude's draft leaves it. `files` are what else is put there, by you."""
        self.count += 1
        rel = f"{at}/2026-11-acme-{title.lower().replace(' ', '-')}"
        folder = store.ROOT / rel
        folder.mkdir(parents=True)
        for name, text in {"resume.md": "# Me\n", "notes.md": NOTES, RESUME: "%PDF", **(files or {})}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(text.encode("utf-8"))
        job_id = self.add(source_id=f"t{self.count}", title=title, status=status, app_folder=rel,
                          files=json.dumps([f"{rel}/resume.md", f"{rel}/{RESUME}"]), **kw)
        pipeline.write_posting(folder, self.row(job_id), overwrite=False)
        store.log_event(self.conn, job_id, status)
        self.conn.commit()
        return job_id

    def row(self, job_id):
        return store.get_job(self.conn, job_id)

    def at(self, job_id):
        return self.row(job_id)["app_folder"]

    def place(self, job_id):
        folder = self.at(job_id)
        self.assertTrue((store.ROOT / folder / "resume.md").is_file(), folder)
        return places.where(folder)

    def tidy(self):
        return tidy.run(self.conn, CFG)

    def look(self):
        return tidy.look(self.conn, CFG)

    def programs(self):
        """Has the commands and the dashboard open this test's database."""
        path = self.conn.execute("PRAGMA database_list").fetchone()["file"]
        for at, name, value in ((store, "DB_PATH", Path(path)), (cli, "_open_db", lambda: store.connect(Path(path))),
                                (server, "connect", lambda: store.connect(Path(path)))):
            patched = mock.patch.object(at, name, value)
            patched.start()
            self.addCleanup(patched.stop)


class Places(Tidying):
    def test_only_a_draft_ready_to_send_stays_at_the_top(self):
        ts = store.now()
        for title, status, more, place in (
                ("Ready", "ready", {}, places.READY), ("Blocked", "needs_fix", {}, places.IN_PROGRESS),
                ("Picked", "shortlisted", {}, places.IN_PROGRESS), ("Sent", "applied", {"applied_at": ts}, places.ARCHIVE),
                ("Talking", "interviewing", {"applied_at": ts}, places.ARCHIVE), ("Turned down", "rejected", {"applied_at": ts}, places.ARCHIVE),
                ("Withdrawn", "withdrawn", {"applied_at": ts}, places.ARCHIVE), ("Passed", "passed", {}, places.OLD),
                ("Down", "closed", {}, places.OLD)):
            with self.subTest(title):
                job = self.job(title, status, **more)
                name = self.at(job).rpartition("/")[2]
                self.tidy()
                self.assertEqual(self.place(job), place)
                self.assertEqual(self.at(job), f"{place}/{name}")
                self.assertEqual(json.loads(self.row(job)["files"]), [f"{place}/{name}/resume.md", f"{place}/{name}/{RESUME}"])
        self.assertEqual(sorted(path.name for path in APPS.iterdir()), ["2026-11-acme-ready", "archive", "in-progress", "old-drafts"])

    def test_it_says_what_it_would_do_first_and_does_nothing(self):
        self.job("Ready", "ready")
        sent, passed = self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")
        found = self.look()
        self.assertEqual({row["id"]: row["to"] for row in found["moves"]}, {sent: places.ARCHIVE, passed: places.OLD})
        self.assertEqual({self.place(sent), self.place(passed)}, {places.READY})

    def test_a_second_tidy_finds_nothing_to_do(self):
        for title, status in (("Ready", "ready"), ("Blocked", "needs_fix"), ("Passed", "passed")):
            self.job(title, status)
        self.tidy()
        self.assertEqual(self.tidy(), {"moved": [], "skipped": []})

    def test_a_draft_goes_back_to_the_top_once_it_is_ready_again(self):
        job = self.job("Blocked", "needs_fix")
        self.tidy()
        store.set_status(self.conn, job, "ready")
        self.tidy()
        self.assertEqual(self.place(job), places.READY)

    def test_a_folder_your_settings_or_run_notes_name_stays_where_it_is(self):
        # Its resume is a source every draft is checked against, so moving it would take back every pass.
        for file in ("search.toml", "run-notes.md"):
            path = store.ROOT / "profile" / file
            was = path.read_text(encoding="utf-8")
            with self.subTest(file):
                sent = self.job(f"Model {file[:3]}", "applied", applied_at=store.now())
                passed = self.job(f"Old {file[:3]}", "passed")
                other = self.job(f"Old {file[:3]} two", "passed")  # Its name starts with another's.
                try:
                    path.write_text(f"{was}\n# `{self.at(sent)}/resume.md`, `{self.at(passed)}/`\n", encoding="utf-8")
                    self.tidy()
                    self.assertEqual({self.place(sent), self.place(passed)}, {places.READY})
                    self.assertEqual(self.place(other), places.OLD)
                    self.assertIn("names it", next(row["why"] for row in self.look()["left"] if row["id"] == sent))
                finally:
                    path.write_text(was, encoding="utf-8")

    def test_however_the_file_spells_it(self):
        path = store.ROOT / "profile" / "run-notes.md"
        was = path.read_text(encoding="utf-8")
        self.addCleanup(path.write_text, was, encoding="utf-8")
        job = self.job("Model", "applied", applied_at=store.now())
        rel = self.at(job)
        for text, stays in ((f"Write like {rel}.", True), (f"See {rel}/resume.md.", True), (rel.replace("/", "//"), True), (rel.replace("/", "\\"), True),
                            (f"`{rel.rpartition('/')[2]}` is the model", True), (f"{rel}-two is another", False), (f"{rel}.old is another", False)):
            with self.subTest(text):
                path.write_text(was + "\n" + text + "\n", encoding="utf-8")
                self.assertEqual(names(self.look()["left"]), ["Model"] if stays else [])

    def test_what_is_not_a_jobs_folder_is_left_alone(self):
        for rel in ("applications/generic/2026-12-01", "applications/mine", "applications/archive/older"):
            (store.ROOT / rel).mkdir(parents=True)
            (store.ROOT / rel / "resume.md").write_text("# Me\n", encoding="utf-8")
        deep = self.job("Deep", "passed", at="applications/2025/spring")
        shared = [self.job("Shared", "passed"), self.add(source_id="s2", title="Shared 2", status="applied", applied_at=store.now())]
        self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (self.at(shared[0]), shared[1]))
        gone = self.add(source_id="g", title="Gone", status="passed", app_folder="applications/not-there")
        self.conn.commit()
        self.tidy()
        self.assertEqual((self.at(deep), self.at(gone)), ("applications/2025/spring/2026-11-acme-deep", "applications/not-there"))
        self.assertEqual(self.at(shared[0]), self.at(shared[1]))
        for rel in ("applications/generic/2026-12-01", "applications/mine", "applications/archive/older"):
            self.assertTrue((store.ROOT / rel / "resume.md").is_file())

    def test_a_name_already_taken_there_gets_a_number(self):
        (APPS / "archive" / "2026-11-acme-sent").mkdir(parents=True)
        job = self.job("Sent", "applied", applied_at=store.now())
        self.tidy()
        self.assertEqual(self.at(job), "applications/archive/2026-11-acme-sent-2")

    def test_a_new_folder_never_takes_a_name_in_use_in_another_place(self):
        job = self.add(status="shortlisted")
        name = pipeline.ensure_folder(self.conn, job).rpartition("/")[2]
        (APPS / "archive").mkdir()
        (APPS / name).rename(APPS / "archive" / name)
        other = self.add(source_id="2", status="shortlisted")
        self.assertEqual(pipeline.ensure_folder(self.conn, other), f"applications/{name}-2")

    def test_the_demo_is_never_tidied(self):
        self.job("Passed", "passed")
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            self.tidy()


class OldDrafts(Tidying):
    """A draft for a job that's over is moved aside, whole, and comes back with its job. Nothing is ever deleted."""

    def everything(self):
        """Each file under applications/, by its folder's name and its path there, wherever the folder is."""
        return {(folder.name, path): digest for folder in places.folders(store.ROOT) for path, digest in tidy._as_it_is(folder).items()}

    def test_no_file_is_deleted_or_changed_however_long_ago_the_job_ended(self):
        for number, status in enumerate(store.STATUSES):
            self.job(f"One {number}", status, status_changed_at="2025-01-01T12:00:00+00:00",
                     files={"my story.docx": "mine", "superseded/old.pdf": "%PDF", "sent/resume.md": "# Me\n"} if number % 2 else {"answers.json": "{}"})
        before = self.everything()
        self.assertGreater(len(before), 50)
        self.tidy()
        self.tidy()
        self.assertEqual(self.everything(), before)

    def test_undo_pass_brings_the_draft_back_with_it(self):
        job = self.job("Passed", "ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        self.tidy()
        self.assertEqual(self.place(job), places.OLD)
        server.apply_action(self.conn, job, {"action": "unpass"}, CFG)
        self.assertEqual(self.row(job)["status"], "ready")
        self.assertTrue((store.ROOT / self.at(job) / "resume.md").is_file())  # Before the next tidy too.
        self.tidy()
        self.assertEqual(self.place(job), places.READY)

    def test_undo_after_it_was_moved_leaves_it_where_it_is_found(self):
        job = self.job("Passed", "ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        self.tidy()
        tracking.undo(self.conn, job)
        self.assertEqual((self.row(job)["status"], self.place(job)), ("ready", places.OLD))
        self.tidy()
        self.assertEqual(self.place(job), places.READY)

    def test_a_posting_that_is_back_brings_its_draft(self):
        job = self.job("Closed", "ready")
        self.conn.execute("UPDATE jobs SET status = 'closed' WHERE id = ?", (job,))  # As a board check does, logging no status.
        self.conn.commit()
        self.tidy()
        self.assertEqual(self.place(job), places.OLD)
        discover._reopen_if_closed(self.conn, self.row(job), store.now())
        self.conn.commit()
        self.assertEqual(self.row(job)["status"], "ready")
        self.tidy()
        self.assertEqual(self.place(job), places.READY)


class Archived(Tidying):
    """What went to an employer, or had an answer, is archived, whatever became of the job."""

    def archived(self, job):
        self.tidy()
        self.assertEqual(self.place(job), places.ARCHIVE)

    def test_anything_ever_sent(self):
        dated = self.job("Dated", "passed", applied_at=store.now())
        copy = self.job("Copy", "passed", files={"sent/resume.md": "# Me\n"})
        aside = self.job("Aside", "passed", files={"sent-set-aside-2026-12-01/resume.md": "# Me\n"})
        recorded = self.job("Recorded", "closed", sent_files=json.dumps({"resume.md": "x"}))
        replied = self.job("Replied", "passed", response_at=store.now())
        withdrew = self.job("Withdrew", "withdrawn")
        self.tidy()
        for job in (dated, copy, aside, recorded, replied, withdrew):
            self.assertEqual(self.place(job), places.ARCHIVE)

    def test_one_pyrite_kept_a_sent_copy_of(self):
        self.archived(self.job("Copied", "passed", files={store.MADE: "{}"}))

    def test_one_marked_sent_and_undone(self):
        job = self.job("Undone", "ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "applied"}, CFG)
        tracking.undo(self.conn, job)
        store.set_status(self.conn, job, "passed")
        self.conn.commit()
        self.archived(job)

    def test_one_with_an_interview_a_person_or_a_note_sent(self):
        round_, person, note = (self.job(title, "passed") for title in ("Round", "Person", "Note"))
        self.conn.execute("INSERT INTO rounds (job_id, at, kind, created_at) VALUES (?, '2026-12-01T10:00', 'phone', ?)", (round_, store.now()))
        self.conn.execute("INSERT INTO people (job_id, name, created_at) VALUES (?, 'Sam Doe', ?)", (person, store.now()))
        store.log_event(self.conn, note, store.REACHED_OUT, "On Dec 1, to Sam")
        self.conn.commit()
        for job in (round_, person, note):
            self.archived(job)

    def test_a_job_moved_on_with_no_date_it_was_sent(self):
        for status in ("rejected", "ghosted", "responded", "interviewing", "offer", "withdrawn"):
            with self.subTest(status):
                job = self.job(f"Went {status}", "passed")
                store.log_event(self.conn, job, status)
                self.conn.commit()
                self.archived(job)
            with self.subTest(f"{status} undone"):
                job = self.job(f"Undone {status}", "passed")
                store.log_event(self.conn, job, tracking.UNDONE, f"Undid the move to {words.status_name(status)}.")
                self.conn.commit()
                self.archived(job)


class Busy(Tidying):
    def test_a_draft_something_is_writing_is_left_for_the_next_time(self):
        held, free = self.job("Held", "passed"), self.job("Free", "passed")
        with drafthold.holding(self.conn, held, drafthold.RUN):
            with mock.patch.object(tidy, "busy", return_value=""):  # Claimed just after the tidy asked.
                done = self.tidy()
        self.assertEqual((self.place(held), self.place(free)), (places.READY, places.OLD))
        self.assertEqual(names(done["skipped"]), ["Held"])
        self.tidy()
        self.assertEqual(self.place(held), places.OLD)

    def test_a_run_on_one_job_holds_the_tidy_too(self):
        # It keeps the path of the folder it's at work in, a sent one's as well.
        job = self.job("Prep", "interviewing", applied_at=store.now())
        for kind in ("prep_started", "note_started", "autofill_started", "answers_started", "refresh_started"):
            with self.subTest(kind):
                store.log_event(self.conn, job, kind)
                self.conn.commit()
                with self.assertRaisesRegex(ValueError, "once it's done"):
                    self.tidy()
                self.conn.execute("DELETE FROM events WHERE kind = ?", (kind,))
        self.conn.commit()

    def test_nothing_moves_while_a_run_is_going(self):
        self.job("Passed", "passed")
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at) VALUES ('claude', ?, ?)", (store.now(), store.now()))
        self.conn.commit()
        self.assertTrue(self.look()["busy"])
        with self.assertRaisesRegex(ValueError, "run"):
            self.tidy()

    def test_a_folder_that_cannot_be_moved_is_said_and_the_rest_go_on(self):
        stuck, free = self.job("Stuck", "passed"), self.job("Free", "passed")
        rename = os.rename

        def locked(old, new):
            if "stuck" in str(old):
                raise PermissionError(13, "in use", str(old))
            return rename(old, new)
        with mock.patch.object(tidy.os, "rename", side_effect=locked):
            done = self.tidy()
        self.assertEqual((self.place(stuck), self.place(free)), (places.READY, places.OLD))
        self.assertIn("open", done["skipped"][0]["why"])

    def test_a_job_that_moved_on_since_the_list_was_made_is_left(self):
        job = self.job("Passed", "passed")
        found = self.look()
        store.set_status(self.conn, job, "ready")
        self.conn.commit()
        with mock.patch.object(tidy, "look", return_value=found):
            self.assertEqual(self.tidy(), {"moved": [], "skipped": []})
        self.assertEqual(self.place(job), places.READY)

    def test_nothing_moves_a_job_between_the_last_look_and_the_record(self):
        job, real, tried = self.job("Passed", "passed"), tidy._move, []

        def moves(*args):
            with contextlib.closing(sqlite3.connect(self.conn.execute("PRAGMA database_list").fetchone()["file"], timeout=0)) as you:
                try:
                    you.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (job,))
                except sqlite3.OperationalError as err:
                    tried.append(str(err))
            return real(*args)
        with mock.patch.object(tidy, "_move", side_effect=moves):
            self.tidy()
        self.assertEqual((tried, self.place(job)), (["database is locked"], places.OLD))

    def test_a_draft_a_run_writes_is_held_before_its_folder_is_asked_for(self):
        job, seen = self.job("Blocked", "needs_fix"), []

        def folder(_conn, _job):
            with contextlib.suppress(ValueError):  # Just then, from another window, where it says a run is going.
                self.tidy()
            seen.append(self.place(job))
            raise KeyboardInterrupt
        with mock.patch.object(daily, "ensure_folder", side_effect=folder), self.assertRaises(KeyboardInterrupt):
            daily.tailor(self.conn, SHARED, job, "claude", time.monotonic() + 60)
        self.assertEqual(seen, [places.READY])

    def test_a_run_may_not_read_the_other_places(self):
        rules = claude_code.other_reads(store.ROOT, f"{places.IN_PROGRESS}/2026-11-acme-mine")
        self.assertLessEqual({f"Read(./{place}/**)" for place in (places.ARCHIVE, places.OLD)}, set(rules))
        self.assertNotIn(f"Read(./{places.IN_PROGRESS}/**)", rules)

    def test_a_run_that_starts_part_way_stops_the_rest(self):
        jobs = [self.job(title, "applied", applied_at=store.now()) for title in ("One", "Two", "Three")]
        said = [None, None, None, "Interview prep is going", "Interview prep is going"]
        with mock.patch.object(tidy.inuse, "going", side_effect=lambda conn, but=None: said.pop(0)):
            done = self.tidy()
        self.assertEqual((len(done["moved"]), len(done["skipped"])), (1, 2))
        self.assertEqual([self.place(job) for job in jobs].count(places.READY), 2)

    def test_a_folder_two_jobs_share_stays_however_each_spells_it(self):
        one = self.job("Shared", "passed")
        rel = self.at(one)
        for other in (rel.replace("/", "\\"), f"{rel}/", rel.upper()):
            with self.subTest(other):
                two = self.add(source_id=f"two{other}", title="Two", status="shortlisted", app_folder=other)
                self.conn.commit()
                self.tidy()
                self.assertEqual(self.place(one), places.READY)
                self.conn.execute("DELETE FROM jobs WHERE id = ?", (two,))

    def test_a_path_windows_wrote_moves_like_any_other(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        rel = self.at(job)
        self.conn.execute("UPDATE jobs SET app_folder = ?, files = ? WHERE id = ?",
                          (rel.replace("/", "\\"), json.dumps([f"{rel}/resume.md".replace("/", "\\")]), job))
        self.conn.commit()
        self.tidy()
        self.assertEqual(self.place(job), places.ARCHIVE)
        self.assertEqual(json.loads(self.row(job)["files"]), [f"{self.at(job)}/resume.md"])


class Stopped(Tidying):
    """Stopped at any step, the next tidy finds every folder and finishes."""

    def stop(self, target, name, after=False):
        real = getattr(target, name)

        def ends(*args, **kw):
            if after:
                real(*args, **kw)
            raise KeyboardInterrupt
        return mock.patch.object(target, name, side_effect=ends)

    def test_between_the_move_and_the_record_of_it(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_move"), self.assertRaises(KeyboardInterrupt):
            self.tidy()
        self.conn.rollback()
        self.assertFalse((store.ROOT / self.at(job)).exists())
        self.assertEqual(tidy.heal(self.conn), 1)
        self.assertEqual(self.place(job), places.ARCHIVE)

    def test_a_folder_that_does_not_arrive_as_it_was_goes_back_and_the_rest_go_on(self):
        job, other = self.job("Sent", "applied", applied_at=store.now()), self.job("Waiting", "needs_fix")
        real, was = tidy._record_move, tidy._as_it_is

        def as_it_is(folder):
            return {**was(folder), **({"resume.md": "cut short"} if folder.parent.name == "archive" else {})}
        with mock.patch.object(tidy, "_as_it_is", side_effect=as_it_is), mock.patch.object(tidy, "_record_move", side_effect=real):
            done = self.tidy()
        self.assertEqual((names(done["skipped"]), names(done["moved"])), (["Sent"], ["Waiting"]))
        self.assertEqual(done["skipped"][0]["why"], tidy.NOT_WHOLE)
        self.assertEqual((self.place(job), self.place(other)), (places.READY, places.IN_PROGRESS))

    def test_what_was_sent_still_matches_its_record_once_it_moved(self):
        job = self.job("Sent", "ready")
        store.set_status(self.conn, job, "applied")
        self.conn.commit()
        self.assertIsNone(store.sent_drift(self.row(job)))
        self.tidy()
        self.assertEqual(self.place(job), places.ARCHIVE)
        self.assertIsNone(store.sent_drift(self.row(job)))

    def test_an_error_recording_it_puts_the_folder_back(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        folder = store.ROOT / self.at(job)
        sheet = {"files": {"resume": str(folder / RESUME)}}
        (folder / "fill-sheet.json").write_text(json.dumps(sheet), encoding="utf-8")
        with mock.patch.object(tidy, "_record_move", side_effect=RuntimeError("no")), self.assertRaises(RuntimeError):
            self.tidy()
        self.assertEqual(self.place(job), places.READY)
        self.assertEqual(json.loads((folder / "fill-sheet.json").read_text(encoding="utf-8")), sheet)

    def test_an_older_database_put_back_finds_its_folders(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        was = self.at(job)
        self.tidy()
        self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (was, job))
        self.conn.commit()
        tidy.heal(self.conn)
        self.assertEqual(self.place(job), places.ARCHIVE)

    def test_a_folder_another_job_has_is_never_taken_for_a_lost_one(self):
        theirs = self.job("Same", "applied", at=places.ARCHIVE, applied_at=store.now())
        lost = self.add(source_id="lost", status="passed", app_folder="applications/2026-11-acme-same")
        self.conn.commit()
        tidy.heal(self.conn)
        self.assertEqual(self.at(lost), "applications/2026-11-acme-same")
        self.assertEqual(self.place(theirs), places.ARCHIVE)

    def test_nothing_is_told_from_a_drive_that_is_not_there(self):
        job = self.job("Ready", "ready")
        APPS.rename(APPS.with_name("away"))
        try:
            self.assertEqual(tidy.heal(self.conn), 0)
        finally:
            APPS.with_name("away").rename(APPS)
        self.assertEqual((self.place(job), self.row(job)["status"]), (places.READY, "ready"))

    def test_a_move_to_a_new_name_that_was_stopped_finds_its_own_folder(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        strange = store.ROOT / places.ARCHIVE / self.at(job).rpartition("/")[2]
        strange.mkdir(parents=True)
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_move"), self.assertRaises(KeyboardInterrupt):
            self.tidy()
        self.conn.rollback()
        tidy.heal(self.conn)
        self.assertEqual((self.place(job), self.at(job).endswith("-2")), (places.ARCHIVE, True))

    def test_a_folder_renamed_as_it_moved_is_followed_by_its_new_names(self):
        """An older database put back says the first name, and what has that name now is someone else's."""
        jobs = [self.job(title, "passed") for title in ("One", "Two")]
        was = [self.at(job) for job in jobs]
        for rel in was:
            (store.ROOT / places.OLD / rel.rpartition("/")[2]).mkdir(parents=True)
        self.tidy()
        for job in jobs:
            store.set_status(self.conn, job, "needs_fix")
            (store.ROOT / places.IN_PROGRESS / self.at(job).rpartition("/")[2]).mkdir(parents=True)
        self.tidy()
        for job, rel in zip(jobs, was, strict=True):
            self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (rel, job))
        self.conn.commit()
        self.assertEqual(tidy.heal(self.conn), 2)
        self.assertEqual([self.at(job) for job in jobs], [f"{places.IN_PROGRESS}/{rel.rpartition('/')[2]}-2-2" for rel in was])

    def test_a_folder_made_later_under_an_old_name_is_not_taken_for_the_one_renamed(self):
        first = self.job("Same", "passed")
        (store.ROOT / places.OLD / "2026-11-acme-same").mkdir(parents=True)
        self.tidy()
        (store.ROOT / places.OLD / "2026-11-acme-same").rmdir()
        second = self.job("Same", "applied", applied_at=store.now())
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_move"), self.assertRaises(KeyboardInterrupt):
            self.tidy()
        self.conn.rollback()
        tidy.heal(self.conn)
        self.assertEqual((self.at(second), self.at(first)), (f"{places.ARCHIVE}/2026-11-acme-same", f"{places.OLD}/2026-11-acme-same-2"))

    def older(self):
        """A sent job whose folder was archived, and the database from before that put back."""
        self.programs()
        job = self.job("Sent", "applied", applied_at=store.now())
        was = self.at(job)
        self.tidy()
        self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (was, job))
        self.conn.commit()
        return job

    def test_a_copy_put_back_finds_its_folders_at_once(self):
        """With the dashboard open, which only looks for them as it starts."""
        job = self.older()
        done = {"restored": "a.db", "set_aside": "", "saved_first": {"name": "b.db"}}
        with (mock.patch("pyrite.backup.restore", return_value=done), mock.patch.object(secondcopy, "fetch"), contextlib.redirect_stdout(io.StringIO())):
            cli.main(["restore", "a.db"])
        self.assertEqual(self.place(job), places.ARCHIVE)

    def test_the_page_and_a_run_find_them_too(self):
        job = self.older()
        with mock.patch.object(server, "load_config", return_value=CFG), mock.patch.object(server, "IS_EXAMPLE", False):
            server._tidy_page()
        self.assertEqual(self.place(job), places.ARCHIVE)
        job = self.job("Blocked", "needs_fix", at=places.IN_PROGRESS)
        self.conn.execute("UPDATE jobs SET app_folder = 'applications/2026-11-acme-blocked' WHERE id = ?", (job,))
        self.conn.commit()
        self.assertEqual(pipeline.ensure_folder(self.conn, job), f"{places.IN_PROGRESS}/2026-11-acme-blocked")

    def test_a_run_finds_them_before_it_starts(self):
        job, seen = self.older(), []
        task = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at) VALUES (?, ?, ?)", (tasks.SWEEP, store.now(), store.now())).lastrowid
        self.conn.commit()
        with mock.patch.object(tasks, "_sweep", side_effect=lambda *_: seen.append(self.place(job)) or "Done."):
            tasks.run(self.conn, SHARED, task)
        self.assertEqual(seen, [places.ARCHIVE])


class ByHand(Tidying):
    """`pyrite folder` prints a path to write in, so nothing may move it until the draft is finished."""

    def setUp(self):
        super().setUp()
        self.programs()

    def folder(self, job, by_itself=True):
        out, err = io.StringIO(), io.StringIO()
        cfg = {**SHARED, "tidy": {"by_itself": by_itself}}
        with (contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(store, "load_config", return_value=cfg),
              mock.patch.object(cli, "load_config", return_value=cfg), mock.patch.object(store, "IS_EXAMPLE", False)):
            cli.main(["folder", str(job)])
        return Path(out.getvalue().strip()), err.getvalue()

    def test_a_new_folder_is_made_where_a_tidy_would_leave_it(self):
        job = self.add(source_id="new", title="Fresh", status="shortlisted")
        self.conn.commit()
        with mock.patch.object(tidy, "busy", return_value="A board check is going."):  # Which ends with a tidy.
            path, said = self.folder(job)
        self.assertEqual((path, self.place(job)), (store.ROOT / self.at(job), places.IN_PROGRESS))
        self.assertNotIn("board check", said)
        self.assertEqual(self.tidy()["moved"], [])

    def test_and_at_the_top_until_you_have_said_it_may_tidy_by_itself(self):
        for number, value in enumerate((None, False)):
            job = self.add(source_id=f"new{number}", title=f"Fresh {number}", status="shortlisted")
            self.conn.commit()
            self.folder(job, value)
            self.assertEqual(self.place(job), places.READY)

    def test_one_that_is_there_moves_before_its_path_is_printed(self):
        job, other = self.job("Blocked", "needs_fix", at=places.OLD), self.job("Passed", "passed")
        path, _ = self.folder(job)
        self.assertEqual((path, self.place(job)), (store.ROOT / self.at(job), places.IN_PROGRESS))
        self.assertEqual(self.place(other), places.READY)  # Only the one asked for.

    def test_while_a_run_is_going_it_says_the_path_may_change(self):
        job = self.job("Blocked", "needs_fix")
        with mock.patch.object(tidy, "busy", return_value="A board check is going."):
            path, said = self.folder(job)
        self.assertEqual((path, self.place(job)), (store.ROOT / self.at(job), places.READY))
        self.assertIn("A board check is going. This folder moves after that, so run this again then", said)


class CutOff(Tidying):
    """The power goes at any line of a move: what's on the disk and saved in the database just then is
    enough to put everything right."""

    STEPS = (tidy._move, tidy._record_move, tidy._put_back, tidy._as_it_is)

    def cut_at_every_line(self, change):
        """The workspace and the saved database as they stand before each line of STEPS that `change` runs, and the line."""
        kept, codes = [], {step.__code__ for step in self.STEPS}
        path = self.conn.execute("PRAGMA database_list").fetchone()["file"]
        held = Path(tempfile.mkdtemp(dir=self.tmp.name))

        def line(frame, event, _arg):
            if event == "line":
                at = held / str(len(kept))
                shutil.copytree(APPS, at / "applications", symlinks=True)
                shutil.copytree(store.ROOT / "data", at / "data", ignore=shutil.ignore_patterns("*.db*")) if (store.ROOT / "data").is_dir() else None
                with contextlib.closing(sqlite3.connect(path)) as saved, contextlib.closing(sqlite3.connect(at / "saved.db")) as copy:
                    saved.backup(copy)
                kept.append((at, f"{frame.f_code.co_name}:{frame.f_lineno - frame.f_code.co_firstlineno}"))
            return line
        was = sys.gettrace()
        sys.settrace(lambda frame, event, arg: line if frame.f_code in codes else None)
        try:
            change()
        finally:
            sys.settrace(was)
        self.assertGreater(len(kept), 8)
        return kept

    def as_it_was(self, at):
        """Put the workspace and the database back as they were cut off, and start again."""
        shutil.rmtree(APPS)
        shutil.copytree(at / "applications", APPS, symlinks=True)
        now, then = store.ROOT / tidy.MOVING, at / tidy.MOVING
        now.unlink(missing_ok=True)
        if then.exists():
            shutil.copy2(then, now)
        self.conn.commit()
        with contextlib.closing(sqlite3.connect(at / "saved.db")) as saved:
            saved.backup(self.conn)
        self.conn.execute("DELETE FROM meta WHERE key LIKE 'draft_hold:%'")  # Its process has ended.
        self.conn.commit()

    def copies(self, name):
        return [path for path in APPS.rglob(f"*{name}*") if path.is_dir()]

    def test_a_move(self):
        for taken in (False, True):  # A name that's taken there takes a few more steps.
            job = self.job(f"Sent {taken}", "applied", applied_at=store.now(), files={"sent/resume.md": "# Me\n"})
            name, sheet = self.at(job).rpartition("/")[2], "fill-sheet.json"
            (store.ROOT / self.at(job) / sheet).write_text(json.dumps({"files": {"resume": str(store.ROOT / self.at(job) / RESUME)}}), encoding="utf-8")
            if taken:
                (store.ROOT / places.ARCHIVE / name).mkdir(parents=True)
            was = tidy._as_it_is(store.ROOT / self.at(job))
            for at, step in self.cut_at_every_line(self.tidy):
                with self.subTest(step, taken=taken):
                    self.as_it_was(at)
                    self.assertEqual([tidy._as_it_is(path) for path in self.copies(name) if any(path.iterdir())], [was])  # One whole copy, there and then.
                    tidy.heal(self.conn)
                    folder = store.ROOT / self.at(job)
                    self.assertEqual(tidy._as_it_is(folder), was)
                    self.assertEqual(json.loads((folder / sheet).read_text(encoding="utf-8")), {"files": {"resume": str(folder / RESUME)}})
                    self.tidy()
                    self.assertEqual((self.place(job), tidy._as_it_is(store.ROOT / self.at(job))), (places.ARCHIVE, was))

    def test_an_older_database_put_back(self):
        jobs = [self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")]
        older = Path(self.tmp.name) / "older.db"
        with contextlib.closing(sqlite3.connect(older)) as copy:
            self.conn.backup(copy)
        self.tidy()
        with contextlib.closing(sqlite3.connect(older)) as copy:
            copy.backup(self.conn)
        self.assertEqual(self.at(jobs[1]), "applications/2026-11-acme-passed")
        tidy.heal(self.conn)
        self.assertEqual([self.place(job) for job in jobs], [places.ARCHIVE, places.OLD])


class InTheWay(Tidying):
    """What the disk, another program or a path can put in the way. Each leaves the folder whole, and says why."""

    def left_whole(self, job, why):
        folder = store.ROOT / self.at(job)
        was, rel = tidy._as_it_is(folder), self.at(job)
        done = self.tidy()
        self.conn.rollback()
        self.assertEqual([(row["id"], row["why"]) for row in done["skipped"]], [(job, why)])
        self.assertEqual((self.at(job), tidy._as_it_is(folder)), (rel, was))

    def test_a_full_disk(self):
        def full(*_args, **_kw):
            raise OSError(errno.ENOSPC, "No space left on device")

        def full_database(*_args, **_kw):
            err = sqlite3.OperationalError("database or disk is full")
            err.sqlite_errorcode = sqlite3.SQLITE_FULL
            raise err
        for number, (target, name, raises) in enumerate(((tidy.os, "rename", full), (tidy, "_record_move", full_database))):
            job = self.job(f"Moving {number}", "passed")
            with self.subTest(name), mock.patch.object(target, name, side_effect=raises):
                self.left_whole(job, tidy.FULL)
            self.tidy()
        for err, why in ((OSError(errno.EDQUOT, "quota"), tidy.FULL), (OSError(errno.EROFS, "read-only"), tidy.STUCK), (PermissionError(13, "in use"), tidy.IN_USE),
                         (sqlite3.OperationalError("database is locked"), tidy.BUSY), (sqlite3.OperationalError("disk I/O error"), tidy.STUCK)):
            with self.subTest(str(err)):
                self.assertEqual(tidy._trouble(err), why)
        self.assertIn("since the disk is full", tidy.said({"moved": [], "skipped": [{"why": tidy.FULL}]}))

    def test_a_file_open_in_another_program(self):
        """Windows won't move a folder with a file open in it, and any other computer will."""
        job = self.job("Moving", "passed")
        with (store.ROOT / self.at(job) / "resume.md").open(encoding="utf-8"):
            if os.name == "nt":
                self.left_whole(job, tidy.IN_USE)
        self.tidy()
        self.assertEqual(self.place(job), places.OLD)

    def test_a_name_taken_as_it_moves(self):
        job = self.job("Passed", "passed")
        other = store.ROOT / places.OLD / self.at(job).rpartition("/")[2]
        other.mkdir(parents=True)
        (other / "yours.txt").write_text("yours", encoding="utf-8")
        with mock.patch.object(tidy.places, "free_name", side_effect=lambda root, name, others=(): name):  # Free as it looked, and taken since.
            self.left_whole(job, tidy.STUCK)
        self.assertEqual((other / "yours.txt").read_text(encoding="utf-8"), "yours")

    def test_a_folder_outside_applications_is_never_touched(self):
        outside = store.ROOT / "elsewhere" / "mine"
        outside.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, outside.parent)
        (outside / "resume.md").write_text("mine", encoding="utf-8")
        for rel in ("elsewhere/mine", "applications/../elsewhere/mine", "applications/archive/../../elsewhere/mine", str(outside), "../mine", "applications/..",
                    "applications/archive", "applications", "applications/old-drafts/.."):
            with self.subTest(rel):
                job = self.job(f"Out {self.count}", "passed")
                shutil.rmtree(store.ROOT / self.at(job))
                self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (rel, job))
                self.conn.commit()
                tidy.heal(self.conn)
                self.assertEqual((self.tidy(), self.at(job)), ({"moved": [], "skipped": []}, rel))
                self.assertTrue((outside / "resume.md").is_file())

    def link(self, at, to):
        try:
            at.symlink_to(to, target_is_directory=to.is_dir())
        except OSError:
            self.skipTest("Making links needs a permission this account hasn't got.")

    def test_a_link_is_never_followed(self):
        outside = store.ROOT / "elsewhere" / "mine"
        outside.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, outside.parent)
        (outside / "resume.md").write_text("mine", encoding="utf-8")
        linked, holds = self.job("Linked", "passed"), self.job("Holds", "passed")
        folder = store.ROOT / self.at(linked)
        shutil.rmtree(folder)
        self.link(folder, outside)  # The folder itself is a link.
        self.link(store.ROOT / self.at(holds) / "pictures", outside)  # And one with a link in it goes with it, as a link.
        self.tidy()
        self.assertEqual((self.at(linked), self.place(holds)), ("applications/2026-11-acme-linked", places.OLD))
        self.assertTrue((store.ROOT / self.at(holds) / "pictures").is_symlink())
        self.assertEqual([path.name for path in outside.iterdir()], ["resume.md"])

    def test_nothing_goes_through_a_place_that_is_a_link(self):
        outside = store.ROOT.parent / "outside"
        outside.mkdir()
        self.addCleanup(shutil.rmtree, outside)
        self.link(store.ROOT / places.ARCHIVE, outside)
        self.addCleanup((store.ROOT / places.ARCHIVE).unlink)
        sent, passed = self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")
        self.assertEqual([row["why"] for row in self.look()["left"]], ["applications/archive is a link to somewhere else, and nothing goes through it."])
        self.tidy()
        self.assertEqual((self.place(sent), self.place(passed), list(outside.iterdir())), (places.READY, places.OLD, []))

    def test_a_folder_with_a_link_that_would_break_stays_and_says_so(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        self.link(store.ROOT / self.at(job) / "master.md", Path("..") / ".." / "profile" / "facts.md")
        self.link(store.ROOT / self.at(job) / "same.md", Path("resume.md"))
        found = self.look()
        self.assertEqual((found["moves"], [row["why"] for row in found["left"]]), ([], ["Its master.md is a link that would break if it moved."]))
        self.assertEqual(self.tidy(), {"moved": [], "skipped": []})


class EveryReader(Tidying):
    """Whatever finds a folder without asking the database finds it in every place."""

    def test_gaps_are_read_wherever_the_folder_is(self):
        for title, status, at in (("Ready", "ready", None), ("Blocked", "needs_fix", None), ("Sent", "applied", store.now()), ("Passed", "passed", None)):
            self.job(title, status, applied_at=at)

        def shown():
            found = gaps.view(self.conn)
            return [(group["id"], group["count"], sorted((m["job_id"], m["number"], m["text"]) for m in group["members"])) for group in found["groups"]]
        before = shown()
        self.assertEqual([count for _, count, _ in before], [4, 4])
        self.tidy()
        self.assertEqual(shown(), before)

    def test_a_blocked_drafts_verdict_still_holds_after_it_moves(self):
        # What a block was judged on names the folder, and a change to it has the draft checked again (#895).
        job = self.job("Blocked", "needs_fix")
        before = pipeline.posting_digest(self.row(job))
        self.tidy()
        self.assertEqual(self.place(job), places.IN_PROGRESS)
        self.assertEqual(pipeline.posting_digest(self.row(job)), before)

    def test_a_backup_made_before_the_move_finds_what_was_sent_after_it(self):
        job = self.job("Sent", "applied", applied_at=store.now(), files={"sent/resume.md": "# Me\n"})
        self.conn.execute("UPDATE jobs SET sent_files = ? WHERE id = ?", (json.dumps({"resume.md": "x"}), job))
        self.conn.commit()
        database = store.ROOT.parent / "older.db"
        self.addCleanup(database.unlink, missing_ok=True)
        copy = sqlite3.connect(database)
        self.conn.backup(copy)
        copy.close()
        self.tidy()
        self.assertEqual(list(secondcopy._sent_files(database, store.ROOT)), [f"{self.at(job)}/sent/resume.md"])

    def test_a_lost_database_is_told_by_what_was_sent_in_the_archive(self):
        job = self.job("Sent", "applied", files={"sent/resume.md": "# Me\n"}, applied_at=store.now())
        self.tidy()
        self.assertEqual(self.place(job), places.ARCHIVE)
        from pyrite import backup
        with mock.patch.object(backup, "copies", return_value=[]), mock.patch.object(secondcopy, "has_one", return_value=False):
            self.assertIn("is missing", store.lost(store.ROOT / "data" / "pyrite.db"))
            shutil.rmtree(store.ROOT / places.ARCHIVE)
            self.assertEqual(store.lost(store.ROOT / "data" / "pyrite.db"), "")

    def test_the_fill_sheets_paths_follow_the_folder(self):
        job = self.job("Blocked", "needs_fix")
        folder = store.ROOT / self.at(job)
        (folder / "fill-sheet.json").write_text(json.dumps({"files": {"resume": str(folder / RESUME)}, "skills": ["C"]}), encoding="utf-8")
        self.tidy()
        folder = store.ROOT / self.at(job)
        self.assertEqual(json.loads((folder / "fill-sheet.json").read_text(encoding="utf-8")),
                         {"files": {"resume": str(folder / RESUME)}, "skills": ["C"]})


class ByItself(Tidying):
    def after(self, cfg):
        with mock.patch.object(store, "load_config", return_value=cfg):
            return tidy.after_check(self.conn)

    def test_nothing_moves_by_itself_before_your_first_yes(self):
        jobs = [self.job("Passed", "passed"), self.job("Sent", "applied", applied_at=store.now()), self.job("Blocked", "needs_fix")]
        said = "3 application folders can be tidied. Look over the list in Profile, under Workspace and backup, and press Tidy now."
        self.assertEqual(self.after(CFG), said)
        self.assertEqual([self.place(job) for job in jobs], [places.READY] * 3)
        self.assertEqual(self.after({**CFG, "tidy": {"by_itself": True}}),
                         "Tidied applications: 1 application archived, 1 draft moved to in-progress, 1 old draft moved aside.")
        self.assertEqual([self.place(job) for job in jobs], [places.OLD, places.ARCHIVE, places.IN_PROGRESS])
        self.assertEqual((self.after(CFG), self.after({**CFG, "tidy": {"by_itself": True}})), ("", ""))

    def test_turned_off_a_check_moves_nothing(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        self.assertEqual(self.after({**CFG, "tidy": {"by_itself": False}}), "")
        self.assertEqual(self.place(job), places.READY)

    def test_trouble_tidying_never_fails_the_check(self):
        with mock.patch.object(tidy, "run", side_effect=OSError("disk")):
            self.assertIn("couldn't", self.after({**CFG, "tidy": {"by_itself": True}}))

    def test_a_run_goes_by_the_settings_as_they_are_when_it_ends(self):
        job = self.job("Passed", "passed")
        on, off = ({**CFG, "tidy": {"by_itself": value}} for value in (True, False))
        for began, ended, place, says in ((on, off, places.READY, False), (off, on, places.OLD, True)):
            with (self.subTest(place), mock.patch.object(store, "load_config", return_value=ended), mock.patch("pyrite.recheck.run", return_value="Checked."),
                  mock.patch.object(tasks.notices, "after_task"), mock.patch.object(tasks, "_watch")):
                task = tasks.begin(self.conn, tasks.CHECK, here=True)
                self.assertTrue(tasks.run(self.conn, began, task))
                self.assertEqual(self.place(job), place)
                detail = self.conn.execute("SELECT detail FROM tasks WHERE id = ?", (task,)).fetchone()[0]
                self.assertEqual("Tidied" in detail, says)

    def test_settings_of_the_wrong_kind_are_named(self):
        for table, ok in (({"by_itself": True}, True), ({"by_itself": False}, True), ({}, True), ({"by_itself": "yes"}, False), ([], False)):
            with self.subTest(str(table)):
                self.assertEqual(not store.config_problems({**CFG, "tidy": table}), ok)


class AskedFor(Tidying):
    """What the page and the command ask for."""

    def setUp(self):
        super().setUp()
        self.programs()

    def ask(self, **body):
        with mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "load_config", return_value=CFG):
            return server._tidy(body)

    def test_the_first_tidy_now_keeps_whether_the_rest_go_by_themselves(self):
        for ticked in (True, False):
            with self.subTest(ticked):
                job = self.job(f"Passed {ticked}", "passed")
                with mock.patch.object(server.options, "save") as save:
                    self.assertEqual(names(self.ask(action="tidy", version="v", by_itself=ticked)["done"]["moved"]), [f"Passed {ticked}"])
                self.assertEqual(save.call_args.args[0], {"version": "v", "values": {tidy.BY_ITSELF: ticked}})
                self.assertEqual(self.place(job), places.OLD)
        with mock.patch.object(server.options, "save") as save:
            self.ask(action="tidy", version="v")
            for value in (True, False):  # Only Tidy now under the first list says either.
                with self.assertRaises(ValueError):
                    self.ask(action="settings", version="v", by_itself=value)
            with self.assertRaises(ValueError):
                server._save_options({"version": "v", "values": {tidy.BY_ITSELF: True}})
            save.assert_not_called()

    def test_once_you_have_said_it_is_set_like_any_other(self):
        with (mock.patch.object(server, "load_config", return_value={**CFG, "tidy": {"by_itself": True}}), mock.patch.object(server.options, "save") as save,
              mock.patch.object(server, "IS_EXAMPLE", False)):
            server._tidy({"action": "settings", "version": "v", "by_itself": False})
            self.assertEqual(save.call_args.args[0]["values"], {tidy.BY_ITSELF: False})
            save.reset_mock()
            server._tidy({"action": "tidy", "version": "v", "by_itself": False})  # From a page drawn before you said.
            save.assert_not_called()

    def test_nothing_moves_when_that_cannot_be_saved(self):
        job = self.job("Passed", "passed")
        with mock.patch.object(server.options, "save", side_effect=ValueError("changed")), self.assertRaises(ValueError):
            self.ask(action="tidy", version="old", by_itself=True)
        with (mock.patch.object(server.options, "save") as save, mock.patch.object(tidy, "busy", return_value="A run is going."),
              self.assertRaises(ValueError)):
            self.ask(action="tidy", version="v", by_itself=True)
        save.assert_not_called()
        for body in ({}, {"action": "delete", "id": job}):
            with self.assertRaises(ValueError):
                self.ask(**body)
        self.assertEqual(self.place(job), places.READY)

    def test_the_command_shows_first_and_tidies_with_go(self):
        job, output = self.job("Passed", "passed"), io.StringIO()
        for argv, place, says in (([], places.READY, "Move aside to old-drafts"), (["--go"], places.OLD, "1 old draft moved aside")):
            with (self.subTest(str(argv)), contextlib.redirect_stdout(output), mock.patch.object(cli, "_as_json", return_value=False),
                  mock.patch.object(store, "IS_EXAMPLE", False)):
                cli.main(["tidy", *argv])
                self.assertEqual(self.place(job), place)
                self.assertIn(says, output.getvalue())

    def test_a_tidy_that_was_stopped_is_put_right_as_the_dashboard_starts(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        (store.ROOT / places.ARCHIVE).mkdir(parents=True)
        (store.ROOT / self.at(job)).rename(store.ROOT / places.ARCHIVE / "2026-11-acme-sent")
        with (mock.patch.object(server, "make_server", side_effect=KeyboardInterrupt), mock.patch.object(server, "IS_EXAMPLE", False),
              self.assertRaises(KeyboardInterrupt)):
            server.serve()
        self.assertEqual(self.place(job), places.ARCHIVE)
