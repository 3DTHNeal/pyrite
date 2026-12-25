"""Tidying the applications folder: what's ready to send stays in it, what you sent goes to an archive, and a draft for a
job that's over and was never sent waits in to-delete, where it can still come back, and then goes for good."""
import contextlib
import errno
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest.mock as mock
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import support
from support import CFG as SHARED
from support import Base, ClaudeRun

from assay import seal
from pyrite import cli, discover, drafthold, drafts, gaps, keepdraft, made, pipeline, places, refresh, secondcopy, server, store, tasks, tidy, tracking, words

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
        shutil.rmtree(store.ROOT / "data" / "gap-notes", ignore_errors=True)
        (store.ROOT / places.DELETED).unlink(missing_ok=True)

    def job(self, title, status, at="applications", files=None, **kw):
        """A job with a folder of its own, as Claude's draft leaves it. `files` are what else is put there, by you."""
        self.count += 1
        rel = f"{at}/2026-11-acme-{title.lower().replace(' ', '-')}"
        folder = store.ROOT / rel
        folder.mkdir(parents=True)
        for name, text in {"resume.md": "# Me\n", "notes.md": NOTES, RESUME: "%PDF", **(files or {})}.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(text.encode("utf-8"))
        kw.setdefault("check_result", json.dumps({"ok": True, "checked": {RESUME: seal.digest(b"%PDF")}}))
        job_id = self.add(source_id=f"t{self.count}", title=title, status=status, app_folder=rel,
                          files=json.dumps([f"{rel}/resume.md", f"{rel}/{RESUME}"]), **kw)
        made.add(self.conn, job_id, made.TEXT, [seal.digest(text.encode("utf-8")) for text in ("# Me\n", NOTES)])
        made.add(self.conn, job_id, made.DOCUMENTS, [seal.digest(b"%PDF")])
        pipeline.write_posting(folder, self.row(job_id))
        made.add(self.conn, job_id, made.POSTING, [seal.digest((folder / "posting.md").read_bytes())])
        if "posting.md" in (files or {}):
            (folder / "posting.md").write_text(files["posting.md"], encoding="utf-8")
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

    def delete_now(self, *jobs):
        return self.tidy(delete=list(jobs), move=False)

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
                self.assertEqual(json.loads(self.row(job)["files"]), [f"{place}/{name}/resume.md", f"{place}/{name}/{RESUME}"])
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
        job = self.job("Passed", "passed")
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

    def test_how_long_it_waits_is_yours_to_set_but_never_less_than_two_weeks(self):
        self.job("Passed", "passed")
        self.tidy()
        for asked, days in ((30, 30), (3, 14)):
            cfg = {**CFG, "tidy": {"delete_after_days": asked}}
            with self.subTest(asked):
                self.assertEqual(names(tidy.look(self.conn, cfg, today=self.later(days - 1))["delete"]), [])
                self.assertEqual(names(tidy.look(self.conn, cfg, today=self.later(days))["delete"]), ["Passed"])
        self.assertGreaterEqual(tidy.DAYS, discover.LINK_ASKED_AGAIN_DAYS)

    def test_a_closed_jobs_draft_waits_for_as_long_as_its_link_is_asked_about(self):
        def ts(days):
            return (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds")
        for title, gone_by, closed_at, last_seen, due in (
                ("Still listed", store.BY_LINK, ts(-20), ts(15), False), ("Listed with no day", store.BY_LINK, None, ts(15), False), ("Taken off later", store.BY_YOU, ts(10), ts(9), False),
                ("Off its board", store.BY_LINK, ts(0), ts(0), True), ("Board not watched now", store.BY_LINK, None, ts(-3), True)):
            job = self.job(title, "closed")
            self.conn.execute("INSERT INTO listings (source_key, source_id, job_id, first_seen, last_seen, closed_at, gone_by) VALUES (?, ?, ?, ?, ?, ?, ?)",
                              ("greenhouse:acme", f"t{self.count}", job, ts(-30), last_seen, closed_at, gone_by))
            self.tidy()
            with self.subTest(title):
                found = self.look(self.later(15))
                self.assertEqual(title in names(found["delete"]), due)
                if not due:
                    self.assertIn("still checks", next(row["why"] for row in found["waiting"] if row["title"] == title))
                    self.assertEqual(self.tidy(self.later(15), delete=[job])["deleted"], [])

    def test_a_job_that_comes_back_says_its_draft_was_deleted(self):
        for action, status, detail in (("unpass", "passed", "Pass undone"), ("reopen", "closed", store.REOPENED)):
            job = self.job(action, "shortlisted")
            store.set_status(self.conn, job, status)
            self.tidy()
            self.delete_now(job)
            with self.subTest(action):
                self.assertTrue(server.job_detail(self.conn, job, CFG)["draft_deleted_on"])
                server._apply_action(self.conn, job, {"action": action}, CFG)
                lines = [tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id DESC LIMIT 2", (job,))]
                self.assertEqual(lines[1], ("shortlisted", detail))  # As others read it, word for word.
                self.assertEqual(lines[0][0], tracking.NEEDS_DRAFT)
                self.assertIn("Its draft was deleted on", lines[0][1])

    def test_a_posting_that_is_back_says_its_draft_was_deleted(self):
        job = self.job("Closed", "shortlisted")
        self.conn.execute("UPDATE jobs SET status = 'closed' WHERE id = ?", (job,))  # As a board check does, logging no status.
        self.conn.commit()
        self.tidy()
        self.delete_now(job)
        discover._reopen_if_closed(self.conn, self.row(job), store.now())
        lines = [tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id DESC LIMIT 2", (job,))]
        self.assertEqual((self.row(job)["status"], lines[1], lines[0][0]), ("shortlisted", ("posting_up", discover.BACK_UP), tracking.NEEDS_DRAFT))

    def test_a_job_with_its_draft_says_nothing_of_one(self):
        job = self.job("Here", "passed")
        tracking.say_needs_draft(self.conn, self.row(job))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE job_id = ? AND kind = ?", (job, tracking.NEEDS_DRAFT)).fetchone()[0], 0)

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
        self.tidy(self.later(tidy.DAYS + 1))  # A day more, since a closed job's link is still asked about on the last.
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
        self.delete_now(job)
        with self.assertRaisesRegex(ValueError, "Nothing to undo"):
            tracking.undo(self.conn, job)

    def test_deleting_now_takes_only_what_you_were_shown_and_only_what_was_waiting(self):
        shown, other = self.job("Shown", "passed"), self.job("Other", "passed")
        ready, sent = self.job("Ready", "ready"), self.job("Sent", "applied", applied_at=store.now())
        self.tidy(delete=[shown])  # Not waiting yet, so it's only put there.
        self.assertEqual(self.place(shown), places.LEAVING)
        done = self.delete_now(shown, ready, sent, 999)
        self.assertEqual(names(done["deleted"]), ["Shown"])
        self.assertEqual((self.place(other), self.place(ready), self.place(sent)), (places.LEAVING, places.READY, places.ARCHIVE))

    def test_with_none_named_nothing_is_deleted_though_it_is_due(self):
        self.job("Passed", "passed")
        self.tidy()
        self.assertEqual(self.tidy(self.later(90), delete=[])["deleted"], [])

    def test_the_posting_is_kept_for_a_job_that_had_it_only_in_its_folder(self):
        job = self.job("Seeded", "passed", description="", files={"posting.md": "# Acme\n\n- **Saved:** today\n\nThe work.\n"})
        tidy.let_go(self.conn, job)
        self.tidy()
        self.delete_now(job)
        self.assertIn("The work.", self.row(job)["description"])

    def test_the_timeline_says_what_happened_in_words(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.delete_now(job)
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

    def test_a_draft_you_wrote_or_edited_in_another_program(self):
        """Whatever the last check said of it: finish and Check again read your edit as the draft it is."""
        for name in ("resume.md", "cover-letter.md", "notes.md", "posting.md"):
            for checked in (True, False):
                with self.subTest(name=name, checked=checked):
                    title = f"Edited {name.partition('.')[0]} {checked}"
                    job = self.job(title, "passed", files={name: "# Mine\n"})
                    prints = {name: seal.digest(b"# Mine\n"), RESUME: seal.digest(b"%PDF")}
                    self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps({"ok": True, "checked": prints}) if checked else "", job))
                    self.conn.commit()
                    self.kept_why(job)

    def test_a_document_you_edited_in_word(self):
        job = self.job("Word", "passed", files={RESUME: "%PDF, and mine"})
        self.assertIn(RESUME, self.kept_why(job))

    def test_a_job_moved_on_with_no_date_it_was_sent(self):
        for status in ("rejected", "ghosted", "responded", "interviewing", "offer", "withdrawn"):
            with self.subTest(status):
                job = self.job(f"Went {status}", "passed")
                store.log_event(self.conn, job, status)
                self.conn.commit()
                self.assertIn("answered", self.kept_why(job))
            with self.subTest(f"{status} undone"):
                job = self.job(f"Undone {status}", "passed")
                store.log_event(self.conn, job, tracking.UNDONE, f"Undid the move to {words.status_name(status)}.")
                self.conn.commit()
                self.assertIn("answered", self.kept_why(job))

    def test_a_verdict_that_cannot_be_read_keeps_its_draft_and_stops_nothing(self):
        other = self.job("Sent", "applied", applied_at=store.now())
        for number, verdict in enumerate(("not json", "[1]", '"x"', '{"checked": ["resume.md"]}', '{"judged_on": 3}')):
            with self.subTest(verdict):
                job = self.job(f"Odd {number}", "passed", check_result=verdict)
                self.conn.execute("DELETE FROM meta WHERE key = ?", (made.key(job),))
                self.conn.commit()
                self.kept_why(job)
        self.assertEqual(self.place(other), places.ARCHIVE)

    def test_one_from_before_pyrite_kept_what_claude_wrote_is_told_by_when_it_was_written(self):
        def old(title, ended, **files):
            job = self.job(title, "passed", files=files)
            folder = store.ROOT / self.at(job)
            self.conn.execute("DELETE FROM meta WHERE key = ?", (made.key(job),))
            self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok, seconds) VALUES (?, ?, 'tailor', 1, 60)",
                              (job, (datetime.now(UTC) + timedelta(seconds=ended)).isoformat(timespec="seconds")))
            self.conn.commit()
            self.assertTrue((folder / "notes.md").exists())
            return job
        whole, since = old("Whole", 5), old("Since", -5)
        self.kept_why(since)
        self.assertEqual(self.at(whole), "")

    def test_a_kept_draft_goes_once_you_say_so_and_waits_like_any_other(self):
        job = self.job("Mine", "passed", files={"my story.docx": "mine"})
        sent = self.job("Sent", "passed", applied_at=store.now())
        self.tidy()
        may_go = {row["id"]: row["may_go"] for row in self.look()["kept"]}
        self.assertEqual(may_go[job], True)
        tidy.let_go(self.conn, job)
        self.tidy()
        self.assertEqual(self.place(job), places.LEAVING)
        with self.assertRaises(ValueError):
            tidy.let_go(self.conn, sent)
        self.tidy(self.later(14))
        self.assertEqual((self.at(job), self.place(sent)), ("", places.ARCHIVE))

    def test_what_you_said_could_go_is_yours_again_once_you_change_it(self):
        def add(folder):
            """Copied in with an old date, as a file manager copies one."""
            (folder / "older.docx").write_text("mine too", encoding="utf-8")
            os.utime(folder / "older.docx", (1, 1))
        for number, change in enumerate((add, lambda folder: (folder / "my story.docx").write_text("better", encoding="utf-8"),
                                         lambda folder: (folder / "my story.docx").rename(folder / "story.docx"))):
            with self.subTest(number):
                job = self.job(f"Mine {number}", "passed", files={"my story.docx": "mine"})
                self.tidy()
                tidy.let_go(self.conn, job)
                change(store.ROOT / self.at(job))
                self.kept_why(job)

    def test_a_posting_with_your_notes_in_it(self):
        for number, (was, now) in enumerate((("\n\nWhat the job", "\n- **Called:** spoke to them\n\nWhat the job"), ("**Location:** ", "**Location:** near home"),
                                             ("is.\n", "is.\n\nMy notes.\n"))):
            for since_kept in (True, False):
                with self.subTest(number=number, since_kept=since_kept):
                    job = self.job(f"Noted {number} {since_kept}", "passed")
                    path = store.ROOT / self.at(job) / "posting.md"
                    path.write_text(path.read_text(encoding="utf-8").replace(was, now), encoding="utf-8")
                    if not since_kept:
                        kept = json.loads(store.get_meta(self.conn, made.key(job)))
                        kept.pop(made.POSTING)
                        store.set_meta(self.conn, made.key(job), json.dumps(kept))
                        self.conn.commit()
                    self.assertIn("posting.md", self.kept_why(job))

    def test_a_document_of_yours_that_a_blocked_check_only_saw(self):
        for since_kept in (True, False):
            with self.subTest(since_kept):
                verdict = json.dumps({"ok": False, "judged_on": {"files": {RESUME: seal.digest(b"mine")}}})
                job = self.job(f"Blocked {since_kept}", "passed", files={RESUME: "mine"}, check_result=verdict)
                if not since_kept:
                    kept = json.loads(store.get_meta(self.conn, made.key(job)))
                    kept.pop(made.DOCUMENTS)
                    store.set_meta(self.conn, made.key(job), json.dumps(kept))
                    self.conn.commit()
                self.assertIn(RESUME, self.kept_why(job))

    def test_more_than_a_draft_is_kept(self):
        """Answers, messages and a filled form are your work on it, and what a run set aside may be your words."""
        for name in ("answers.json", "outreach-note.json", "interview-prep.md", "autofill-log.txt", "superseded/Me_Resume_Old.pdf",
                     "set-aside/resume.previous.md", ".kept/abc.previous.md", "resume.previous.md", "Me_Resume_Acme my own.docx", "ideas.tmp"):
            with self.subTest(name):
                self.kept_why(self.job(f"More {name.replace('/', ' ').replace('.', ' ')}", "passed", files={name: "x"}))

    def test_what_pyrite_or_the_computer_makes_by_itself_is_not_yours(self):
        job = self.job("Ours", "passed", files=dict.fromkeys(("fill-sheet.md", "fill-sheet.json", ".DS_Store", "Thumbs.db", "desktop.ini"), "x"))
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


    def test_a_run_that_starts_part_way_stops_the_rest(self):
        jobs = [self.job(title, "applied", applied_at=store.now()) for title in ("One", "Two", "Three")]
        said = [None, None, None, "Interview prep is going", "Interview prep is going"]
        with mock.patch.object(tidy.inuse, "going", side_effect=lambda conn, but=None: said.pop(0)):
            done = self.tidy()
        self.assertEqual((len(done["moved"]), len(done["skipped"])), (1, 2))
        self.assertEqual([self.place(job) for job in jobs].count(places.READY), 2)

    def test_a_list_read_before_the_wait_began_again_deletes_nothing(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.assertEqual(self.tidy(delete=[job])["deleted"], [])  # Shown as due once, and passed on again since.
        self.assertEqual(self.place(job), places.LEAVING)

    def test_a_folder_two_jobs_share_stays_however_each_spells_it(self):
        one = self.job("Shared", "passed")
        rel = self.at(one)
        for other in (rel.replace("/", "\\"), f"{rel}/", rel.upper()):
            with self.subTest(other):
                two = self.add(source_id=f"two{other}", title="Two", status="shortlisted", app_folder=other)
                self.conn.commit()
                self.tidy(self.later(90))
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

    def test_a_sent_copy_that_is_not_what_was_recorded_is_said_and_moves_as_it_is(self):
        job = self.job("Sent", "ready")
        store.set_status(self.conn, job, "applied")
        self.conn.commit()
        self.assertIsNone(store.sent_drift(self.row(job)))
        self.tidy()
        self.assertEqual(self.place(job), places.ARCHIVE)
        self.assertIsNone(store.sent_drift(self.row(job)))

    def test_an_error_recording_it_puts_the_folder_back(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        with mock.patch.object(tidy, "_record_move", side_effect=RuntimeError("no")), self.assertRaises(RuntimeError):
            self.tidy()
        self.assertEqual(self.place(job), places.READY)

    def test_before_a_deletion_is_recorded_the_draft_is_whole_and_comes_back(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_deleted"), self.assertRaises(KeyboardInterrupt):
            self.delete_now(job)
        self.conn.rollback()
        tidy.heal(self.conn)
        self.assertEqual(self.place(job), places.LEAVING)

    def test_after_a_deletion_is_recorded_what_is_left_goes_the_next_time(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with self.stop(tidy, "_remove"), self.assertRaises(KeyboardInterrupt):
            self.delete_now(job)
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


    def test_a_deletion_that_could_not_start_counts_its_gaps_once(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with mock.patch.object(tidy.os, "rename", side_effect=PermissionError("open")):
            self.assertEqual(names(self.delete_now(job)["skipped"]), ["Passed"])
        self.assertEqual(places.kept_gaps(store.ROOT), [])
        gaps.keep_notes(store.ROOT, job, store.ROOT / self.at(job))  # As a stop between the two leaves it.
        tidy.heal(self.conn)
        self.assertEqual(places.kept_gaps(store.ROOT), [])

    def test_a_deletion_that_could_not_start_never_reads_as_done(self):
        job = self.job("Passed", "passed")
        self.tidy()
        with mock.patch.object(tidy.os, "rename", side_effect=PermissionError("open")):
            self.delete_now(job)
        self.assertEqual(places.deleted(store.ROOT), set())

    def test_nothing_is_told_from_a_drive_that_is_not_there(self):
        job = self.job("Ready", "ready")
        places.add_deleted(store.ROOT, self.at(job).rpartition("/")[2])
        APPS.rename(APPS.with_name("away"))
        try:
            self.assertEqual(tidy.heal(self.conn), 0)
        finally:
            APPS.with_name("away").rename(APPS)
        self.assertEqual((self.place(job), self.row(job)["status"]), (places.READY, "ready"))
        tidy.heal(self.conn)
        self.assertEqual(places.deleted(store.ROOT), set())  # It's here, so it wasn't.

    def test_a_move_to_a_new_name_that_was_stopped_finds_its_own_folder(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        strange = store.ROOT / places.ARCHIVE / self.at(job).rpartition("/")[2]
        strange.mkdir(parents=True)
        with mock.patch.object(tidy, "_put_back"), self.stop(tidy, "_record_move"), self.assertRaises(KeyboardInterrupt):
            self.tidy()
        self.conn.rollback()
        tidy.heal(self.conn)
        self.assertEqual((self.place(job), self.at(job).endswith("-2")), (places.ARCHIVE, True))

    def older(self, job, change):
        """What `change` leaves of the job once a database from before it is put back."""
        was = dict(self.row(job))
        events = self.conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        change()
        self.conn.execute("UPDATE jobs SET app_folder = ?, files = ?, status = ? WHERE id = ?", (was["app_folder"], was["files"], was["status"], job))
        self.conn.execute("DELETE FROM events WHERE id > ?", (events,))
        self.conn.commit()

    def test_an_older_database_never_forgets_that_you_asked_to_keep_a_draft(self):
        job = self.job("Kept", "passed")
        self.tidy()
        self.older(job, lambda: (tidy.keep(self.conn, job), self.tidy()))
        self.tidy()
        self.tidy(self.later(90))
        self.assertEqual(self.place(job), places.ARCHIVE)

    def test_an_older_database_is_told_which_drafts_were_deleted(self):
        for status, then in (("passed", "passed"), ("ready", "shortlisted")):
            with self.subTest(status):
                job = self.job(f"Gone {status}", status)
                self.older(job, lambda job=job: (store.set_status(self.conn, job, "passed"), self.tidy(), self.delete_now(job)))
                name = self.at(job).rpartition("/")[2]
                tidy.heal(self.conn)
                self.assertEqual((self.at(job), self.row(job)["status"]), ("", then))
                self.assertNotEqual(places.free_name(store.ROOT, name), name)  # Another job's folder is never taken for it.


class CutOff(Tidying):
    """The power goes at any line of a move or a deletion: what's on the disk and saved in the database just then is
    enough to put everything right."""

    STEPS = (tidy._move, tidy._delete, tidy._record_move, tidy._record_deleted, tidy._said_there, tidy._remove, tidy._put_back, tidy._as_it_is,
             gaps.keep_notes, places.add_deleted)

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
        for name in ("gap-notes", "deleted-drafts.txt", "moving-draft.json"):
            now, then = store.ROOT / "data" / name, at / "data" / name
            shutil.rmtree(now) if now.is_dir() else now.unlink(missing_ok=True)
            if then.is_dir():
                shutil.copytree(then, now)
            elif then.exists():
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
            name = self.at(job).rpartition("/")[2]
            if taken:
                (store.ROOT / places.ARCHIVE / name).mkdir(parents=True)
            was = tidy._as_it_is(store.ROOT / self.at(job))
            for at, step in self.cut_at_every_line(self.tidy):
                with self.subTest(step, taken=taken):
                    self.as_it_was(at)
                    self.assertEqual([tidy._as_it_is(path) for path in self.copies(name) if any(path.iterdir())], [was])  # One whole copy, there and then.
                    tidy.heal(self.conn)
                    self.assertEqual(tidy._as_it_is(store.ROOT / self.at(job)), was)
                    self.tidy()
                    self.assertEqual((self.place(job), tidy._as_it_is(store.ROOT / self.at(job))), (places.ARCHIVE, was))

    def test_a_deletion(self):
        job = self.job("Passed", "passed")
        self.tidy()
        was, name = tidy._as_it_is(store.ROOT / self.at(job)), self.at(job).rpartition("/")[2]
        before = [(group["id"], group["count"]) for group in gaps.view(self.conn)["groups"]]
        ends = set()
        for at, step in self.cut_at_every_line(lambda: self.delete_now(job)):
            with self.subTest(step):
                self.as_it_was(at)
                tidy.heal(self.conn)
                self.assertEqual([(group["id"], group["count"]) for group in gaps.view(self.conn)["groups"]], before)
                self.assertEqual(self.row(job)["title"], "Passed")
                ends.add(bool(self.at(job)))
                if self.at(job):  # It's all here, or it's all gone and the row says so.
                    self.assertEqual(tidy._as_it_is(store.ROOT / self.at(job)), was)
                    self.assertEqual(places.deleted(store.ROOT), set())
                else:
                    self.assertEqual(self.copies(name), [])
                    self.assertTrue(self.conn.execute("SELECT 1 FROM events WHERE job_id = ? AND kind = ?", (job, tidy.DELETED)).fetchone())
        self.assertEqual(ends, {True, False})

    def test_a_deletion_cut_off_part_way_through_its_files_never_comes_back_as_half_a_draft(self):
        for number, older in enumerate((False, True)):
            with self.subTest(older=older):
                job = self.job(f"Passed {number}", "passed")
                self.tidy()
                name, before = self.at(job).rpartition("/")[2], Path(self.tmp.name) / f"before{number}.db"
                with contextlib.closing(sqlite3.connect(before)) as copy:
                    self.conn.backup(copy)

                def one_file(folder, **_kw):
                    (Path(folder) / "resume.md").unlink()
                    raise KeyboardInterrupt
                with mock.patch.object(tidy.shutil, "rmtree", side_effect=one_file), self.assertRaises(KeyboardInterrupt):
                    self.delete_now(job)
                self.conn.rollback()
                self.assertEqual(self.at(job), "")  # Said before the first file went.
                self.conn.execute("DELETE FROM meta WHERE key LIKE 'draft_hold:%'")  # Its process has ended.
                self.conn.commit()
                if older:
                    with contextlib.closing(sqlite3.connect(before)) as copy:
                        copy.backup(self.conn)
                tidy.heal(self.conn)
                self.assertEqual((self.at(job), self.copies(name)), ("", []))

    def test_an_older_database_put_back_after_a_move_and_after_a_deletion(self):
        moved, gone = self.job("Sent", "applied", applied_at=store.now()), self.job("Passed", "passed")
        older = Path(self.tmp.name) / "older.db"
        with contextlib.closing(sqlite3.connect(older)) as copy:
            self.conn.backup(copy)
        self.tidy()
        self.delete_now(gone)
        with contextlib.closing(sqlite3.connect(older)) as copy:
            copy.backup(self.conn)
        self.assertEqual(self.at(gone), "applications/2026-11-acme-passed")
        tidy.heal(self.conn)
        self.assertEqual((self.place(moved), self.at(gone), self.row(gone)["status"]), (places.ARCHIVE, "", "passed"))


class InTheWay(Tidying):
    """What the disk, another program or a path can put in the way. Each leaves the folder whole, and says why."""

    def left_whole(self, job, why, do):
        folder = store.ROOT / self.at(job)
        was, rel = tidy._as_it_is(folder), self.at(job)
        done = do()
        self.conn.rollback()
        self.assertEqual([(row["id"], row["why"]) for row in done["skipped"]], [(job, why)])
        self.assertEqual((self.at(job), tidy._as_it_is(folder)), (rel, was))
        self.assertEqual((places.deleted(store.ROOT), places.kept_gaps(store.ROOT)), (set(), []))

    def test_a_full_disk(self):
        def full(*_args, **_kw):
            raise OSError(errno.ENOSPC, "No space left on device")

        def full_database(*_args, **_kw):
            err = sqlite3.OperationalError("database or disk is full")
            err.sqlite_errorcode = sqlite3.SQLITE_FULL
            raise err
        for number, (target, name, raises) in enumerate(((tidy.os, "rename", full), (tidy, "_record_move", full_database), (tidy, "_said_there", full_database))):
            job = self.job(f"Moving {number}", "passed")
            with self.subTest(name), mock.patch.object(target, name, side_effect=raises):
                self.left_whole(job, tidy.FULL, self.tidy)
            self.tidy()
        for number, (target, name, raises) in enumerate(((tidy.gaps, "keep_notes", full), (tidy.places, "add_deleted", full), (tidy.os, "rename", full),
                                                         (tidy, "_record_deleted", full_database))):
            job = self.job(f"Going {number}", "passed")
            self.tidy()
            with self.subTest(name), mock.patch.object(target, name, side_effect=raises):
                self.left_whole(job, tidy.FULL, lambda job=job: self.delete_now(job))
        for err, why in ((OSError(errno.EDQUOT, "quota"), tidy.FULL), (OSError(errno.EROFS, "read-only"), tidy.STUCK), (PermissionError(13, "in use"), tidy.IN_USE),
                         (sqlite3.OperationalError("database is locked"), tidy.BUSY), (sqlite3.OperationalError("disk I/O error"), tidy.STUCK)):
            with self.subTest(str(err)):
                self.assertEqual(tidy._trouble(err), why)
        self.assertIn("since the disk is full", tidy.said({"moved": [], "deleted": [], "skipped": [{"why": tidy.FULL}]}))

    def test_a_file_open_in_another_program(self):
        """Windows won't move a folder with a file open in it, and any other computer will."""
        moving = self.job("Moving", "passed")
        with (store.ROOT / self.at(moving) / "resume.md").open(encoding="utf-8"):
            if os.name == "nt":
                self.left_whole(moving, tidy.IN_USE, self.tidy)
            else:
                self.tidy()
                self.assertEqual(self.place(moving), places.LEAVING)
        self.tidy()
        with (store.ROOT / self.at(moving) / "resume.md").open(encoding="utf-8"):
            if os.name == "nt":
                self.left_whole(moving, tidy.IN_USE, lambda: self.delete_now(moving))
        self.delete_now(moving)
        self.assertEqual(self.at(moving), "")

    def test_a_name_taken_as_it_moves(self):
        job = self.job("Passed", "passed")
        other = store.ROOT / places.LEAVING / self.at(job).rpartition("/")[2]
        other.mkdir(parents=True)
        (other / "yours.txt").write_text("yours", encoding="utf-8")
        with mock.patch.object(tidy.places, "free_name", side_effect=lambda root, name, others=(): name):  # Free as it looked, and taken since.
            self.left_whole(job, tidy.STUCK, self.tidy)
        self.assertEqual((other / "yours.txt").read_text(encoding="utf-8"), "yours")

    def test_a_folder_outside_applications_is_never_touched(self):
        outside = store.ROOT / "elsewhere" / "mine"
        outside.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, outside.parent)
        (outside / "resume.md").write_text("mine", encoding="utf-8")
        for rel in ("elsewhere/mine", "applications/../elsewhere/mine", "applications/archive/../../elsewhere/mine", str(outside), "../mine", "applications/..",
                    "applications/archive", "applications", "applications/to-delete/.."):
            with self.subTest(rel):
                job = self.job(f"Out {self.count}", "passed")
                shutil.rmtree(store.ROOT / self.at(job))
                self.conn.execute("UPDATE jobs SET app_folder = ? WHERE id = ?", (rel, job))
                self.conn.commit()
                tidy.heal(self.conn)
                self.tidy()
                done = self.tidy(self.later(90), delete=[job], move=False)
                self.assertEqual((done["moved"], done["deleted"], self.at(job)), ([], [], rel))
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
        self.link(store.ROOT / self.at(holds) / "pictures", outside)  # And one with a link in it, which is yours, so it's kept.
        self.tidy()
        self.assertEqual((self.at(linked), self.place(holds)), ("applications/2026-11-acme-linked", places.ARCHIVE))
        tidy.let_go(self.conn, holds)
        self.tidy()
        self.assertEqual(names(self.delete_now(holds)["deleted"]), ["Holds"])
        self.assertEqual((outside / "resume.md").read_text(encoding="utf-8"), "mine")

    def test_what_changed_since_the_list_was_drawn_is_not_deleted(self):
        def edited(job):
            (store.ROOT / self.at(job) / "resume.md").write_text("mine now", encoding="utf-8")

        def reopened(job):
            server.apply_action(self.conn, job, {"action": "reopen"}, CFG)

        def sent(job):
            store.set_status(self.conn, job, "applied")
            self.conn.commit()
        for change in (edited, reopened, sent):
            for day, move in ((self.later(90), True), (None, False)):  # Tidy now, and Delete now.
                with self.subTest(change.__name__, move=move):
                    job = self.job(f"{change.__name__} {move}", "passed")
                    self.tidy()
                    self.assertIn(job, [row["id"] for row in self.look(self.later(90))["delete"]])
                    change(job)
                    self.assertEqual(self.tidy(day, delete=[job], move=move)["deleted"], [])
                    self.assertTrue((store.ROOT / self.at(job) / "resume.md").is_file())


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
        self.delete_now(jobs[3])
        self.assertEqual(self.at(jobs[3]), "")
        self.assertEqual(shown(), before)

    def test_gaps_kept_from_a_deleted_draft_go_once_the_job_has_a_new_folder(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.delete_now(job)
        self.assertEqual(gaps.view(self.conn)["applications"], 1)
        pipeline.ensure_folder(self.conn, job)
        self.assertEqual(gaps.view(self.conn)["applications"], 0)

    def test_kept_gaps_hold_nothing_else_of_the_notes(self):
        job = self.job("Passed", "passed")
        self.tidy()
        self.delete_now(job)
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

    def waited(self, title):
        """A draft in to-delete whose wait was over long ago."""
        job = self.job(title, "passed")
        tidy._move(self.conn, self.row(job), self.at(job), places.LEAVING)
        self.conn.execute("UPDATE events SET ts = '2026-01-01T12:00:00+00:00' WHERE job_id = ?", (job,))
        self.conn.execute("UPDATE jobs SET status_changed_at = '2026-01-01T12:00:00+00:00' WHERE id = ?", (job,))
        self.conn.commit()
        return job

    def test_nothing_moves_by_itself_before_your_first_yes(self):
        jobs = [self.job("Passed", "passed"), self.job("Sent", "applied", applied_at=store.now()), self.job("Blocked", "needs_fix"), self.waited("Waited")]
        was = [self.at(job) for job in jobs]
        self.assertEqual(self.after(CFG), "4 application folders can be tidied. Look over the list in Profile, under Workspace and backup, and press Tidy now.")
        self.assertEqual([self.at(job) for job in jobs], was)

    def test_the_first_drafts_to_go_wait_for_a_list_that_shows_them(self):
        on = {**CFG, "tidy": {"by_itself": True}}
        passed, sent, gone = self.job("Passed", "passed"), self.job("Sent", "applied", applied_at=store.now()), self.waited("Waited")
        said = self.after(on)
        self.assertEqual([self.place(job) for job in (passed, sent, gone)], [places.READY, places.ARCHIVE, places.LEAVING])
        self.assertIn("1 application archived. 2 drafts for jobs that are over can be cleared away. Look over", said)
        self.assertNotIn("deleted", said)
        tidy.agree(self.conn)
        said = self.after(on)
        self.assertEqual((self.place(passed), self.at(gone)), (places.LEAVING, ""))
        self.assertIn("1 draft deleted. Deleted: Waited at Acme.", said)

    def test_turned_off_a_check_moves_nothing(self):
        job = self.job("Sent", "applied", applied_at=store.now())
        self.assertEqual(self.after({**CFG, "tidy": {"by_itself": False}}), "")
        self.assertEqual(self.place(job), places.READY)

    def test_a_check_names_every_draft_it_deleted(self):
        rows = [{"company": "Acme", "title": f"T{n}"} for n in range(9)]
        said = tidy.said({"moved": [], "deleted": rows, "skipped": []})
        self.assertIn(f"Deleted: {', '.join(f'T{n} at Acme' for n in range(8))} and T8 at Acme.", said)

    def test_trouble_tidying_never_fails_the_check(self):
        with mock.patch.object(tidy, "run", side_effect=OSError("disk")):
            self.assertIn("couldn't", self.after({**CFG, "tidy": {"by_itself": True}}))

    def test_a_run_goes_by_the_settings_as_they_are_when_it_ends(self):
        job = self.job("Passed", "passed")
        tidy.agree(self.conn)
        on, off = ({**CFG, "tidy": {"by_itself": value}} for value in (True, False))
        for began, ended, place, says in ((on, off, places.READY, False), (off, on, places.LEAVING, True)):
            with (self.subTest(place), mock.patch.object(store, "load_config", return_value=ended), mock.patch("pyrite.recheck.run", return_value="Checked."),
                  mock.patch.object(tasks.notices, "after_task"), mock.patch.object(tasks, "_watch")):
                task = tasks.begin(self.conn, tasks.CHECK, here=True)
                self.assertTrue(tasks.run(self.conn, began, task))
                self.assertEqual(self.place(job), place)
                detail = self.conn.execute("SELECT detail FROM tasks WHERE id = ?", (task,)).fetchone()[0]
                self.assertEqual("Tidied" in detail, says)

    def test_settings_of_the_wrong_kind_are_named(self):
        for table, ok in (({"by_itself": True, "delete_after_days": 30}, True), ({"by_itself": "yes"}, False), ({"delete_after_days": 13}, False),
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
        tidy._move(self.conn, self.row(waiting), self.at(waiting), places.LEAVING)
        tidy._move(self.conn, self.row(other), self.at(other), places.LEAVING)
        done = self.ask(action="delete", id=waiting)
        self.assertEqual((names(done["done"]["deleted"]), names(done["waiting"])), (["Passed"], ["Closed"]))
        self.assertEqual((self.at(waiting), self.place(sent)), ("", places.READY))

    def test_tidy_now_deletes_only_the_drafts_it_names(self):
        jobs = [self.job(title, "passed") for title in ("One", "Two")]
        self.tidy()
        with mock.patch.object(tidy, "_on", return_value=date.today()):
            self.assertEqual(len(self.ask(action="tidy", delete=[])["delete"]), 2)
            self.assertEqual(names(self.ask(action="tidy", delete=[jobs[0]])["done"]["deleted"]), ["One"])

    def test_the_first_tidy_now_keeps_whether_the_rest_go_by_themselves(self):
        for ticked in (True, False):
            with self.subTest(ticked):
                self.job(f"Passed {ticked}", "passed")
                with mock.patch.object(server.options, "save") as save:
                    self.ask(action="tidy", delete=[], version="v", by_itself=None)
                    save.assert_not_called()
                    self.ask(action="tidy", delete=[], version="v", by_itself=ticked)
                    self.assertEqual(save.call_args.args[0], {"version": "v", "values": {tidy.BY_ITSELF: ticked}})
        self.assertFalse(tidy.agreed(self.conn))  # Neither said there were drafts to go in the list.
        self.assertTrue(self.ask(action="tidy", delete=[], agreed=True)["agreed"])
        with mock.patch.object(server.options, "save") as save:
            self.ask(action="settings", version="v", by_itself=None, days=30)
            self.assertEqual(save.call_args.args[0]["values"], {tidy.AFTER_DAYS: 30})
            save.reset_mock()
            for value in (True, False):  # Only Tidy now under the first list says either.
                with self.assertRaises(ValueError):
                    self.ask(action="settings", version="v", by_itself=value, days=30)
            with self.assertRaises(ValueError):
                server._save_options({"version": "v", "values": {tidy.BY_ITSELF: True}})
            save.assert_not_called()

    def test_nothing_goes_when_that_cannot_be_saved(self):
        job = self.job("Passed", "passed")
        with mock.patch.object(server.options, "save", side_effect=ValueError("changed")), self.assertRaises(ValueError):
            self.ask(action="tidy", delete=[], version="old", by_itself=True)
        self.assertEqual(self.place(job), places.READY)
        with (mock.patch.object(server.options, "save") as save, mock.patch.object(tidy, "busy", return_value="A run is going."),
              self.assertRaises(ValueError)):
            self.ask(action="tidy", delete=[], version="v", by_itself=True)
        save.assert_not_called()

    def test_what_it_does_not_understand_does_nothing(self):
        job = self.job("Passed", "passed")
        self.tidy()
        for body in ({}, {"action": "tidy"}, {"action": "tidy", "delete": "all"}, {"action": "tidy", "delete": [str(job)]},
                     {"action": "delete"}, {"action": "delete", "id": True}, {"action": "keep", "id": None}, {"action": "let_go"},
                     {"action": "let_go", "id": str(job)}, {"action": "let_go", "ids": [job]}, {"action": "let_go", "id": [job]}):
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


class WhatClaudeWrote(ClaudeRun):
    """What a tidy goes by to tell Claude's draft from one that may hold your words."""

    def known(self, name):
        return seal.file_digest(self.folder / name) in (made.known(self.conn, self.job, made.TEXT) or ())

    def run_writes(self, text, put_back=False):
        with keepdraft.writing(self.conn, self.folder, keepdraft.TEXT, job_id=self.job) as kept:
            for name, content in text.items():
                (self.folder / name).write_bytes(content)
            keepdraft.writes(self.folder)
            if put_back:
                kept.put_back()

    def test_a_first_draft_and_what_follows_it_until_you_change_it(self):
        for name in ("resume.md", "notes.md"):
            (self.folder / name).unlink()
        self.run_writes({"resume.md": b"# One\n", "notes.md": b"One.\n"})
        self.run_writes({"resume.md": b"# Two\n"})
        self.assertEqual((self.known("resume.md"), self.known("notes.md")), (True, True))
        (self.folder / "notes.md").write_bytes(b"One.\n\nMine.\n")
        self.run_writes({"resume.md": b"# Three\n", "notes.md": b"Two.\n\nMine.\n"})  # Your line is in what it wrote.
        self.assertEqual((self.known("resume.md"), self.known("notes.md")), (True, False))

    def test_a_draft_there_before_is_never_claudes(self):
        self.run_writes({"resume.md": b"# Claude's\n"})  # Nothing says whose the text it started from was.
        self.assertEqual((self.known("resume.md"), self.known("notes.md")), (False, False))
        self.assertEqual(made.known(self.conn, self.job, made.TEXT), set())  # And no guess is made from the clock.

    def test_what_was_put_back_is_yours_still(self):
        (self.folder / "resume.md").write_bytes(b"# Yours\n")
        self.run_writes({"resume.md": b"# Claude's\n"}, put_back=True)
        self.assertEqual((self.folder / "resume.md").read_bytes(), b"# Yours\n")
        self.assertFalse(self.known("resume.md"))

    def test_a_rewrite_of_claudes_draft_is_claudes(self):
        made.add(self.conn, self.job, made.TEXT, [seal.file_digest(self.folder / "resume.md")])
        self.claude(self.draft.replace("\n- ", "\n-  ", 1) + "\n")
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        store.log_event(self.conn, self.job, refresh.STARTED, "resume")
        self.conn.commit()
        refresh.run(self.conn, CFG, self.job, "claude")
        self.assertNotEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft)
        self.assertEqual((self.known("resume.md"), self.known("notes.md")), (True, False))

    def test_only_a_document_the_build_wrote_is_pyrites(self):
        resume, letter = pipeline.document_names(CFG, "Acme")
        (self.folder / f"{letter}.docx").write_bytes(b"mine")

        def build(source, name, *rest):
            (self.folder / f"{name}.docx").write_bytes(b"built")
            return ""
        self.build.side_effect = build
        with mock.patch.object(pipeline.checks, "check_application", return_value={"ok": True, "errors": [], "warnings": [], "checked": {}, "documents": {}}):
            pipeline.finish_job(self.conn, CFG, self.job)
        self.assertEqual(made.known(self.conn, self.job, made.DOCUMENTS), {seal.digest(b"built")})
