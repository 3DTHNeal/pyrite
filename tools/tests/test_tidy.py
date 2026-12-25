"""Tidying the applications folder: what's ready to send stays in it, what you sent goes to an archive, and a draft for a
job that's over and was never sent waits in to-delete, where it can still come back, and then goes for good."""
import contextlib
import io
import json
import os
import shutil
import unittest.mock as mock
from datetime import date, datetime, timedelta
from pathlib import Path

import support
from support import CFG, Base

from pyrite import cli, discover, drafthold, drafts, gaps, pipeline, places, secondcopy, server, store, tidy, tracking, words

assert support  # imported first, for the throwaway workspace

NOTES = "# Acme: Engineer\n\n## Fit\n\nFine.\n\n## Gaps to prepare for\n\n1. **Kubernetes operators.** The record is silent.\n2. **Rust.** None.\n\n## Other\n\nMore.\n"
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
        shutil.rmtree(store.ROOT / "data" / "gap-notes", ignore_errors=True)

    def job(self, title, status, at="applications", files=None, **kw):
        """A job with a folder of its own, as a draft leaves it."""
        self.count += 1
        rel = f"{at}/2026-11-acme-{title.lower().replace(' ', '-')}"
        folder = store.ROOT / rel
        folder.mkdir(parents=True)
        for name, text in {"posting.md": "# Acme\n\n- **Saved:** today\n\nThe work.\n", "resume.md": "# Me\n", "notes.md": NOTES,
                           "Me_Resume_Acme.pdf": "%PDF", **(files or {})}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        job_id = self.add(source_id=f"t{self.count}", title=title, status=status, app_folder=rel,
                          files=json.dumps([f"{rel}/resume.md", f"{rel}/Me_Resume_Acme.pdf"]), **kw)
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

    def tidy(self, today=None, **kw):
        return tidy.run(self.conn, CFG, today=today, **kw)

    def look(self, today=None):
        return tidy.look(self.conn, CFG, today=today)

    def later(self, days):
        return date.today() + timedelta(days=days)


class Places(Tidying):
    def test_only_a_draft_ready_to_send_stays_at_the_top(self):
        ts = store.now()
        for title, status, more, place in (
                ("Ready", "ready", {}, places.READY), ("Blocked", "needs_fix", {}, places.IN_PROGRESS),
                ("Picked", "shortlisted", {}, places.IN_PROGRESS), ("Sent", "applied", {"applied_at": ts}, places.ARCHIVE),
                ("Talking", "interviewing", {"applied_at": ts}, places.ARCHIVE), ("Turned down", "rejected", {"applied_at": ts}, places.ARCHIVE),
                ("Withdrawn", "withdrawn", {"applied_at": ts}, places.ARCHIVE), ("Passed", "passed", {}, places.LEAVING),
                ("Down", "closed", {}, places.LEAVING)):
            with self.subTest(title):
                job = self.job(title, status, **more)
                name = self.at(job).rpartition("/")[2]
                self.tidy()
                self.assertEqual(self.place(job), place)
                self.assertEqual(self.at(job), f"{place}/{name}")
                self.assertEqual(json.loads(self.row(job)["files"]), [f"{place}/{name}/resume.md", f"{place}/{name}/Me_Resume_Acme.pdf"])
        self.assertEqual(sorted(path.name for path in APPS.iterdir()), ["2026-11-acme-ready", "archive", "in-progress", "to-delete"])

    def test_it_says_what_it_would_do_first_and_does_nothing(self):
        self.job("Ready", "ready")
        sent, passed = self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")
        found = self.look()
        self.assertEqual({row["id"]: row["to"] for row in found["moves"]}, {sent: places.ARCHIVE, passed: places.LEAVING})
        self.assertEqual((found["delete"], found["waiting"], found["kept"]), ([], [], []))
        self.assertEqual({self.place(sent), self.place(passed)}, {places.READY})

    def test_a_second_tidy_finds_nothing_to_do(self):
        for title, status in (("Ready", "ready"), ("Blocked", "needs_fix"), ("Passed", "passed")):
            self.job(title, status)
        self.tidy()
        events = self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        done = self.tidy()
        self.assertEqual((done["moved"], done["deleted"]), ([], []))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], events)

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
                    self.tidy(self.later(90))
                    self.assertEqual({self.place(sent), self.place(passed)}, {places.READY})
                    self.assertEqual(self.place(other), places.LEAVING)
                    self.assertIn("names it", next(row["why"] for row in self.look()["left"] if row["id"] == sent))
                finally:
                    path.write_text(was, encoding="utf-8")

    def test_what_is_not_a_jobs_folder_is_left_alone(self):
        for rel in ("applications/generic/2026-12-01", "applications/mine", "applications/archive/older"):
            (store.ROOT / rel).mkdir(parents=True)
            (store.ROOT / rel / "resume.md").write_text("# Me\n", encoding="utf-8")
        deep = self.job("Deep", "passed", at="applications/2025/spring")
        shared = [self.job("Shared", "passed"), self.add(source_id="s2", title="Shared 2", status="applied", applied_at=store.now())]
        self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (self.at(shared[0]), shared[1]))
        gone = self.add(source_id="g", title="Gone", status="passed", app_folder="applications/not-there")
        self.conn.commit()
        self.tidy(self.later(90))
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


class Leaving(Tidying):
    def test_a_draft_waits_before_it_is_deleted_and_the_job_stays(self):
        job = self.job("Passed", "passed", check_result=json.dumps({"ok": True}))
        self.tidy()
        self.assertEqual(self.look()["waiting"][0]["on"], self.later(tidy.DAYS).isoformat())
        self.tidy(self.later(tidy.DAYS - 1))
        self.assertEqual(self.place(job), places.LEAVING)
        folder = store.ROOT / self.at(job)
        self.assertEqual(names(self.look(self.later(tidy.DAYS))["delete"]), ["Passed"])
        done = self.tidy(self.later(tidy.DAYS))
        self.assertEqual(names(done["deleted"]), ["Passed"])
        self.assertFalse(folder.exists())
        row = self.row(job)
        self.assertEqual((row["app_folder"], row["files"], row["check_result"], row["status"]), ("", "[]", "", "passed"))
        self.assertEqual((row["source_id"], row["title"]), ("t1", "Passed"))

    def test_how_long_it_waits_is_yours_to_set(self):
        self.job("Passed", "passed")
        cfg = {**CFG, "tidy": {"delete_after_days": 3}}
        tidy.run(self.conn, cfg)
        self.assertEqual(names(tidy.look(self.conn, cfg, today=self.later(2))["delete"]), [])
        self.assertEqual(names(tidy.look(self.conn, cfg, today=self.later(3))["delete"]), ["Passed"])

    def test_the_wait_is_counted_from_when_it_was_put_there_however_long_ago_you_passed(self):
        self.job("Old", "passed", status_changed_at="2026-01-01T12:00:00+00:00")
        found = self.look()
        self.assertEqual((names(found["moves"]), found["delete"]), (["Old"], []))
        done = self.tidy()
        self.assertEqual(done["deleted"], [])
        self.assertEqual(self.look()["delete"], [])

    def test_one_nothing_says_was_put_there_starts_its_wait_now(self):
        # As after an older database is put back.
        job = self.job("Passed", "passed", at=places.LEAVING, status_changed_at="2026-01-01T12:00:00+00:00")
        self.assertEqual(self.look()["delete"], [])
        self.tidy()
        self.assertEqual(self.place(job), places.LEAVING)
        self.assertEqual(names(self.look(self.later(tidy.DAYS))["delete"]), ["Passed"])

    def test_undo_pass_brings_the_draft_back_with_it(self):
        job = self.job("Passed", "ready")
        store.set_status(self.conn, job, "passed")
        self.tidy()
        server.apply_action(self.conn, job, {"action": "unpass"}, CFG)
        self.assertEqual(self.row(job)["status"], "ready")
        self.tidy(self.later(90))
        self.assertEqual(self.place(job), places.READY)

    def test_passed_again_the_wait_starts_again(self):
        job = self.job("Passed", "ready")
        store.set_status(self.conn, job, "passed")
        self.tidy()
        with mock.patch.object(store, "now", lambda: (datetime.now().astimezone() + timedelta(days=10)).isoformat(timespec="seconds")):
            store.set_status(self.conn, job, "ready")
            store.set_status(self.conn, job, "passed")
        self.conn.commit()
        self.assertEqual(self.look(self.later(tidy.DAYS))["delete"], [])
        self.assertEqual(names(self.look(self.later(tidy.DAYS + 10))["delete"]), ["Passed"])

    def test_once_the_draft_is_gone_a_job_that_comes_back_is_tailored_again(self):
        # Ready with no draft would be a job that can't be sent, opened or fixed.
        undone = self.job("Undone", "ready")
        reopened = self.job("Reopened", "ready")
        posted = self.job("Posted again", "ready")
        store.set_status(self.conn, undone, "passed")
        store.set_status(self.conn, reopened, "passed")
        tracking.posting_gone(self.conn, posted)
        self.conn.commit()
        self.tidy()
        self.tidy(self.later(tidy.DAYS))
        self.assertEqual({self.at(job) for job in (undone, reopened, posted)}, {""})
        server.apply_action(self.conn, undone, {"action": "unpass"}, CFG)
        server.apply_action(self.conn, reopened, {"action": "reopen"}, CFG)
        discover._reopen_if_closed(self.conn, self.row(posted), store.now())
        self.assertEqual([self.row(job)["status"] for job in (undone, reopened, posted)], ["shortlisted"] * 3)

    def test_undo_cannot_put_back_ready_once_the_draft_is_gone(self):
        job = self.job("Passed", "ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        self.conn.commit()
        self.tidy()
        self.tidy(delete=[job])
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            tracking.undo(self.conn, job)

    def test_deleting_now_takes_only_what_you_were_shown_and_only_what_was_waiting(self):
        shown, other = self.job("Shown", "passed"), self.job("Other", "passed")
        ready, sent = self.job("Ready", "ready"), self.job("Sent", "applied", applied_at=store.now())
        self.tidy(delete=[shown])  # Not waiting yet, so it's only put there.
        self.assertEqual(self.place(shown), places.LEAVING)
        done = self.tidy(delete=[shown, ready, sent, 999])
        self.assertEqual(names(done["deleted"]), ["Shown"])
        self.assertEqual((self.place(other), self.place(ready), self.place(sent)), (places.LEAVING, places.READY, places.ARCHIVE))

    def test_with_none_named_nothing_is_deleted_though_it_is_due(self):
        self.job("Passed", "passed")
        self.tidy()
        self.assertEqual(self.tidy(self.later(90), delete=[])["deleted"], [])

    def test_the_posting_is_kept_for_a_job_that_had_it_only_in_its_folder(self):
        job = self.job("Seeded", "passed", description="")
        self.tidy()
        self.tidy(delete=[job])
        self.assertIn("The work.", self.row(job)["description"])

    def test_the_timeline_says_what_happened_in_words(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.tidy(delete=[job])
        said = self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? AND kind IN (?, ?)", (job, tidy.PUT_THERE, tidy.DELETED)).fetchall()
        self.assertEqual([row["kind"] for row in said], [tidy.PUT_THERE, tidy.DELETED])
        self.assertTrue(set(tidy.EVENTS) <= set(words.EVENT_NAMES))


class NeverDeleted(Tidying):
    """What's more than a draft you turned down goes to the archive instead, and says why."""

    def kept_why(self, job):
        self.tidy()
        self.tidy(self.later(90))
        self.assertEqual(self.place(job), places.ARCHIVE)
        return next(row["why"] for row in self.look()["kept"] if row["id"] == job)

    def test_anything_ever_sent(self):
        dated = self.job("Dated", "passed", applied_at=store.now())
        copy = self.job("Copy", "passed", files={"sent/resume.md": "# Me\n"})
        aside = self.job("Aside", "passed", files={"sent-set-aside-2026-12-01/resume.md": "# Me\n"})
        recorded = self.job("Recorded", "closed", sent_files=json.dumps({"resume.md": "x"}))
        replied = self.job("Replied", "passed", response_at=store.now())
        withdrew = self.job("Withdrew", "withdrawn")
        self.tidy()
        self.tidy(self.later(90))
        for job in (dated, copy, aside, recorded, replied, withdrew):
            self.assertEqual(self.place(job), places.ARCHIVE)

    def test_one_marked_sent_and_undone(self):
        job = self.job("Undone", "ready")
        server.apply_action(self.conn, job, {"action": "status", "status": "applied"}, CFG)
        tracking.undo(self.conn, job)
        store.set_status(self.conn, job, "passed")
        self.conn.commit()
        self.assertIn("sent", self.kept_why(job))

    def test_one_with_an_interview_a_person_or_a_note_sent(self):
        round_, person, note = (self.job(title, "passed") for title in ("Round", "Person", "Note"))
        self.conn.execute("INSERT INTO rounds (job_id, at, kind, created_at) VALUES (?, '2026-12-01T10:00', 'phone', ?)", (round_, store.now()))
        self.conn.execute("INSERT INTO people (job_id, name, created_at) VALUES (?, 'Sam Doe', ?)", (person, store.now()))
        store.log_event(self.conn, note, store.REACHED_OUT, "On Dec 1, to Sam")
        self.conn.commit()
        for job in (round_, person, note):
            self.kept_why(job)

    def test_a_draft_you_edited_on_the_dashboard(self):
        job = self.job("Edited", "passed")
        with mock.patch.object(drafts, "hand_edited", side_effect=lambda conn, job_id: job_id == job):
            self.assertIn("edited", self.kept_why(job))

    def test_a_draft_you_edited_in_another_program(self):
        for verdict in ("checked", "judged_on"):
            with self.subTest(verdict):
                job = self.job(f"Edited {verdict[:3]}", "passed")
                prints = {"resume.md": "sha256:not-this"}
                self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?",
                                  (json.dumps({"checked": prints} if verdict == "checked" else {"judged_on": {"files": prints}}), job))
                self.conn.commit()
                self.assertIn("edited", self.kept_why(job))

    def test_a_folder_with_a_file_of_yours(self):
        for number, name in enumerate(("portfolio.pdf", "Letter from Sam.docx", "keep/this.txt", "salary.xlsx")):
            with self.subTest(name):
                self.assertIn(name.partition("/")[0], self.kept_why(self.job(f"Yours {number}", "passed", files={name: "mine"})))

    def test_what_pyrite_writes_in_a_folder_is_not_yours(self):
        ours = ("cover-letter.md", "resume.previous.md", "cover-letter.previous.md", "Me_Cover_Letter_Acme.docx", "Me_Resume_Acme.txt", "answers.json",
                "answers.md", "fill-sheet.md", "fill-sheet.json", "outreach-note.json", "interview-prep.md", "interview-prep.previous.md", "autofill-log.txt",
                "superseded/Me_Resume_Old.pdf", "set-aside/resume.previous.md", ".kept/abc.previous.md", ".DS_Store", "Thumbs.db", "desktop.ini")
        job = self.job("Ours", "passed", files=dict.fromkeys(ours, "x"))
        self.tidy()
        self.assertEqual(self.place(job), places.LEAVING)

    def test_one_you_asked_to_keep(self):
        job = self.job("Kept", "passed")
        self.tidy()
        tidy.keep(self.conn, job)
        self.assertIn("asked", self.kept_why(job))

    def test_only_a_draft_that_is_waiting_can_be_kept(self):
        for job in (self.job("Ready", "ready"), self.job("Sent", "applied", applied_at=store.now())):
            with self.assertRaises(ValueError):
                tidy.keep(self.conn, job)


class Busy(Tidying):
    def test_a_draft_something_is_writing_is_left_for_the_next_time(self):
        held, free = self.job("Held", "passed"), self.job("Free", "passed")
        with drafthold.holding(self.conn, held, drafthold.RUN):
            with mock.patch.object(tidy, "busy", return_value=""):  # Claimed just after the tidy asked.
                done = self.tidy()
        self.assertEqual((self.place(held), self.place(free)), (places.READY, places.LEAVING))
        self.assertEqual(names(done["skipped"]), ["Held"])
        self.tidy()
        self.assertEqual(self.place(held), places.LEAVING)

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
        self.assertEqual((self.place(stuck), self.place(free)), (places.READY, places.LEAVING))
        self.assertIn("open", done["skipped"][0]["why"])

    def test_a_job_that_moved_on_since_the_list_was_made_is_left(self):
        job = self.job("Passed", "passed")
        self.tidy()
        found = tidy.look(self.conn, CFG, today=self.later(90))
        store.set_status(self.conn, job, "ready")
        self.conn.commit()
        with mock.patch.object(tidy, "look", return_value=found):
            self.assertEqual(self.tidy(self.later(90))["deleted"], [])
        self.assertTrue((store.ROOT / self.at(job)).is_dir())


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

    def test_an_error_recording_it_puts_the_folder_back(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        with mock.patch.object(tidy, "_record_move", side_effect=RuntimeError("no")), self.assertRaises(RuntimeError):
            self.tidy()
        self.assertEqual(self.place(job), places.READY)

    def test_before_a_deletion_is_recorded_the_draft_is_whole_and_comes_back(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_deleted"), self.assertRaises(KeyboardInterrupt):
            self.tidy(delete=[job])
        self.conn.rollback()
        tidy.heal(self.conn)
        self.assertEqual(self.place(job), places.LEAVING)

    def test_after_a_deletion_is_recorded_what_is_left_goes_the_next_time(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with self.stop(tidy, "_remove"), self.assertRaises(KeyboardInterrupt):
            self.tidy(delete=[job])
        self.assertEqual(self.at(job), "")
        self.assertTrue(any((APPS / "to-delete").iterdir()))
        self.conn.execute("DELETE FROM meta WHERE key LIKE 'draft_hold:%'")  # Its process has ended.
        self.conn.commit()
        self.tidy()
        self.assertEqual(list((APPS / "to-delete").iterdir()), [])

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


class EveryReader(Tidying):
    """Whatever finds a folder without asking the database finds it in every place."""

    def test_gaps_are_read_wherever_the_folder_is_and_after_it_is_gone(self):
        jobs = [self.job("Ready", "ready"), self.job("Blocked", "needs_fix"), self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")]

        def shown():
            found = gaps.view(self.conn)
            return [(group["id"], group["count"], sorted((m["job_id"], m["number"], m["text"]) for m in group["members"])) for group in found["groups"]]
        before = shown()
        self.assertEqual([count for _, count, _ in before], [4, 4])
        self.tidy()
        self.assertEqual(shown(), before)
        self.tidy(delete=[jobs[3]])
        self.assertEqual(self.at(jobs[3]), "")
        self.assertEqual(shown(), before)

    def test_gaps_kept_from_a_deleted_draft_go_once_the_job_has_a_new_folder(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.tidy(delete=[job])
        self.assertEqual(gaps.view(self.conn)["applications"], 1)
        pipeline.ensure_folder(self.conn, job)
        self.assertEqual(gaps.view(self.conn)["applications"], 0)

    def test_kept_gaps_hold_nothing_else_of_the_notes(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.tidy(delete=[job])
        kept = [path.read_text(encoding="utf-8") for path in (store.ROOT / "data" / "gap-notes").iterdir()]
        self.assertEqual(len(kept), 1)
        self.assertIn("Kubernetes", kept[0])
        self.assertNotIn("Fine.", kept[0])
        self.assertNotIn("More.", kept[0])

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
        import sqlite3
        copy = sqlite3.connect(database)
        self.conn.backup(copy)
        copy.close()
        self.tidy()
        self.assertEqual(list(secondcopy._sent_files(database, store.ROOT)), [f"{self.at(job)}/sent/resume.md"])

    def test_a_lost_database_is_told_by_what_was_sent_in_the_archive(self):
        self.job("Sent", "applied", at=places.ARCHIVE, files={"sent/resume.md": "# Me\n"})
        self.assertTrue([folder for folder in places.folders(store.ROOT) if (folder / store.SENT_FOLDER).is_dir()])

    def test_the_fill_sheets_paths_follow_the_folder(self):
        job = self.job("Blocked", "needs_fix")
        folder = store.ROOT / self.at(job)
        (folder / "fill-sheet.json").write_text(json.dumps({"files": {"resume": str(folder / "Me_Resume_Acme.pdf")}, "skills": ["C"]}), encoding="utf-8")
        self.tidy()
        folder = store.ROOT / self.at(job)
        self.assertEqual(json.loads((folder / "fill-sheet.json").read_text(encoding="utf-8")),
                         {"files": {"resume": str(folder / "Me_Resume_Acme.pdf")}, "skills": ["C"]})


class ByItself(Tidying):
    def test_a_board_check_tidies_only_once_you_turn_it_on(self):
        job = self.job("Passed", "passed")
        self.assertEqual(tidy.after_check(self.conn, CFG), "")
        self.assertEqual(self.place(job), places.READY)
        said = tidy.after_check(self.conn, {**CFG, "tidy": {"by_itself": True}})
        self.assertEqual(self.place(job), places.LEAVING)
        self.assertIn("1 draft", said)

    def test_trouble_tidying_never_fails_the_check(self):
        with mock.patch.object(tidy, "run", side_effect=OSError("disk")):
            self.assertIn("couldn't", tidy.after_check(self.conn, {**CFG, "tidy": {"by_itself": True}}))

    def test_settings_of_the_wrong_kind_are_named(self):
        for table, ok in (({"by_itself": True, "delete_after_days": 30}, True), ({"by_itself": "yes"}, False), ({"delete_after_days": 0}, False),
                          ({"delete_after_days": "14"}, False), ({"delete_after_days": True}, False), ([], False)):
            with self.subTest(str(table)):
                self.assertEqual(not store.config_problems({**CFG, "tidy": table}), ok)


class AskedFor(Tidying):
    """What the page and the command ask for."""

    def setUp(self):
        super().setUp()
        path = self.conn.execute("PRAGMA database_list").fetchone()["file"]
        for at, name, value in ((store, "DB_PATH", Path(path)), (cli, "_open_db", lambda: store.connect(Path(path))),
                                (server, "connect", lambda: store.connect(Path(path)))):
            patched = mock.patch.object(at, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def ask(self, **body):
        with mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "load_config", return_value=CFG):
            return server._tidy(body)

    def test_delete_now_takes_that_draft_and_moves_nothing_else(self):
        waiting, other, sent = self.job("Passed", "passed"), self.job("Closed", "closed"), self.job("Blocked", "needs_fix")
        tidy._move(self.conn, self.row(waiting), self.at(waiting), places.LEAVING, 14)
        tidy._move(self.conn, self.row(other), self.at(other), places.LEAVING, 14)
        done = self.ask(action="delete", id=waiting)
        self.assertEqual((names(done["done"]["deleted"]), names(done["waiting"])), (["Passed"], ["Closed"]))
        self.assertEqual((self.at(waiting), self.place(sent)), ("", places.READY))

    def test_tidy_now_deletes_only_the_drafts_it_names(self):
        jobs = [self.job(title, "passed") for title in ("One", "Two")]
        self.tidy()
        with mock.patch.object(tidy, "_on", return_value=date.today()):
            self.assertEqual(len(self.ask(action="tidy", delete=[])["delete"]), 2)
            self.assertEqual(names(self.ask(action="tidy", delete=[jobs[0]])["done"]["deleted"]), ["One"])

    def test_what_it_does_not_understand_does_nothing(self):
        job = self.job("Passed", "passed")
        self.tidy()
        for body in ({}, {"action": "tidy"}, {"action": "tidy", "delete": "all"}, {"action": "tidy", "delete": [str(job)]},
                     {"action": "delete"}, {"action": "delete", "id": True}, {"action": "keep", "id": None}):
            with self.subTest(str(body)), self.assertRaises(ValueError):
                self.ask(**body)
        self.assertEqual(self.place(job), places.LEAVING)

    def test_the_command_shows_first_and_tidies_with_go(self):
        job, output = self.job("Passed", "passed"), io.StringIO()
        for argv, place, says in (([], places.READY, "Set to be deleted in 14 days"), (["--go"], places.LEAVING, "1 draft set to be deleted")):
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
