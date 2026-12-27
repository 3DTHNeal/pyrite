"""Looking after Pyrite without a terminal (#167): stopping the dashboard, putting a backup back, and a backup a day."""
import ast
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from contextlib import closing, contextmanager, redirect_stdout
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.
from support import called_soon

from pyrite import allowed, backup, cli, discover, drafthold, health, launch, notices, profile, refresh, secondcopy, server, store, tasks


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "data" / "pyrite.db"
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "DB_PATH", self.db),
                        mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        with closing(store.connect()) as conn:
            self.add(conn, "1")
            conn.commit()

    def add(self, conn, sid):
        ts = store.now()
        conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at) "
                     "VALUES ('greenhouse:acme', ?, 'Acme', 'Engineer', ?, ?, 'new', ?)", (sid, ts, ts, ts))

    def ids(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return [row[0] for row in conn.execute("SELECT source_id FROM jobs ORDER BY source_id")]


def damage(path):
    """Write over the events table's first page, so the file still opens and reads its jobs but fails SQLite's check."""
    with closing(sqlite3.connect(path)) as conn:
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        page = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'events'").fetchone()[0]
    with open(path, "r+b") as file:
        file.seek((page - 1) * size)
        file.write(b"\xff" * size)


class PutBack(Workspace):
    def test_it_saves_the_database_as_it_is_first_then_puts_the_copy_back(self):
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        done = backup.restore(self.root, old["name"])
        self.assertEqual(self.ids(), ["1"])
        names = [copy["name"] for copy in backup.copies(self.root)]
        self.assertIn(done["saved_first"]["name"], names)
        # The copy saved first has the job the restore took away, so the restore can itself be undone.
        with closing(sqlite3.connect(self.root / backup.FOLDER / done["saved_first"]["name"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)

    def test_it_works_while_another_connection_has_the_database_open(self):
        old = backup.make(self.root)
        with closing(store.connect()) as held:
            self.add(held, "2")
            held.commit()
            backup.restore(self.root, old["name"])
            self.assertEqual([row[0] for row in held.execute("SELECT source_id FROM jobs")], ["1"])

    def test_the_oldest_of_a_full_folder_can_be_put_back(self):
        oldest = backup.make(self.root)
        for _ in range(backup.KEEP - 1):
            backup.make(self.root)
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        backup.restore(self.root, oldest["name"])
        self.assertEqual(self.ids(), ["1"])

    def test_reading_copies_leaves_nothing_beside_them(self):
        old = backup.make(self.root)
        backup.restore(self.root, old["name"])
        extras = [path.name for path in (self.root / backup.FOLDER).iterdir() if path.name.endswith(("-wal", "-shm"))]
        self.assertEqual(extras, [])

    def test_a_database_that_wont_open_is_set_aside_and_the_copy_takes_its_place(self):
        old = backup.make(self.root)
        self.db.write_bytes(b"SQLite format 3\x00" + b"\xff" * 4000)
        done = backup.restore(self.root, old["name"])
        self.assertIsNone(done["saved_first"])
        self.assertTrue((self.root / "data" / done["set_aside"]).exists())
        self.assertEqual(self.ids(), ["1"])

    def test_only_a_copy_in_the_backups_folder_by_its_own_name(self):
        backup.make(self.root)
        for name in ("../pyrite.db", "pyrite.db", "/etc/passwd", "pyrite-20990101-000000-000000.db"):
            with self.assertRaises(ValueError):
                backup.restore(self.root, name)

    def test_a_copy_that_isnt_a_pyrite_database_is_refused_and_nothing_changes(self):
        bad = self.root / backup.FOLDER / "pyrite-20260101-000000-000000.db"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"not a database")
        with self.assertRaisesRegex(ValueError, "can't be put back"):
            backup.restore(self.root, bad.name)
        self.assertEqual(self.ids(), ["1"])

    def test_a_copy_that_opens_but_fails_sqlites_check_is_refused(self):
        old = backup.make(self.root)
        damage(self.root / backup.FOLDER / old["name"])
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        with self.assertRaisesRegex(ValueError, "can't be put back"):
            backup.restore(self.root, old["name"])
        self.assertEqual(self.ids(), ["1", "2"])

    def test_refused_while_a_run_is_going(self):
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            tasks.begin(conn, tasks.SWEEP)
        with self.assertRaisesRegex(ValueError, "board check"):
            backup.restore(self.root, old["name"])

    def test_a_check_pyrite_started_by_itself_gives_way(self):
        # It stops, and starts again on the copy put back if that needs it (#813).
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            run = tasks.begin(conn, tasks.RECHECK)
        real, did = tasks.recheck_aside, []

        @contextmanager
        def aside(conn):
            tasks._finish(conn, run, True, "1 ready draft is still to be checked again.")
            with real(conn):
                with closing(store.connect()) as other:
                    did.append(tasks.refusal(other, tasks.RECHECK))
                yield
        with mock.patch.object(tasks, "recheck_aside", aside):
            backup.restore(self.root, old["name"])
        self.assertIsNotNone(did[0])  # None starts meanwhile.
        with closing(store.connect()) as conn:
            self.assertIsNone(tasks.refusal(conn, tasks.RECHECK))
            self.assertEqual(conn.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_a_run_that_starts_after_the_first_check_is_caught_by_the_second(self):
        old = backup.make(self.root)
        real = tasks.going
        checks = []

        def going(conn):
            checks.append(1)
            if len(checks) == 1:  # The pan starts just after the first look.
                with closing(store.connect()) as other:
                    tasks.begin(other, tasks.SWEEP)
                    other.commit()
                return None
            return real(conn)

        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        with mock.patch.object(tasks, "going", side_effect=going):
            with self.assertRaisesRegex(ValueError, "board check"):
                backup.restore(self.root, old["name"])
        self.assertEqual(self.ids(), ["1", "2"])

    def draft(self, conn):
        """The job "1" as a ready draft with a folder, on a workspace of its own."""
        conn.execute("UPDATE jobs SET status = 'ready', app_folder = 'applications/acme' WHERE source_id = '1'")
        conn.commit()
        job = conn.execute("SELECT * FROM jobs WHERE source_id = '1'").fetchone()
        return job["id"], job["company"]

    def test_refused_while_a_draft_is_rewritten_or_checked_and_names_it(self):
        # Put back, the older database has no hold on the draft, so a run would take it too (#652).
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            job, company = self.draft(conn)
            for which, kind in refresh.KINDS.items():
                with self.subTest(which):
                    store.log_event(conn, job, kind.started, "")  # Asked for, and its worker not yet at the draft.
                    conn.commit()
                    with self.assertRaises(ValueError) as refused:
                        backup.restore(self.root, old["name"])
                    self.assertEqual(str(refused.exception), f"{kind.label} is rewriting the {company} draft, so nothing "
                                                             "was put back. Try again once it's done.")
                    with drafthold.holding(conn, job, drafthold.REWRITE), self.assertRaisesRegex(ValueError, kind.label):
                        backup.restore(self.root, old["name"])
                    store.log_event(conn, job, refresh.DONE, "")
                    conn.commit()
            for by, says in ((drafthold.CHECK, f"The {company} draft is being checked"), (drafthold.RUN, f"A run is writing the {company} draft")):
                with self.subTest(by), drafthold.holding(conn, job, by), self.assertRaisesRegex(ValueError, says):
                    backup.restore(self.root, old["name"])
            self.assertEqual(conn.execute("SELECT status FROM jobs WHERE id = ?", (job,)).fetchone()[0], "ready")
        backup.restore(self.root, old["name"])  # Nothing going, so it goes back.

    def test_a_rewrite_that_starts_after_the_first_check_is_caught_by_the_second(self):
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            job, _ = self.draft(conn)
        real, looks = refresh.going, []

        def going(conn, but=None):
            looks.append(1)
            if len(looks) == 1:
                with closing(store.connect()) as other:
                    store.log_event(other, job, refresh.STARTED, "")
                    other.commit()
                return None
            return real(conn)
        with mock.patch.object(refresh, "going", side_effect=going), self.assertRaisesRegex(ValueError, "Refresh resume is rewriting"):
            backup.restore(self.root, old["name"])
        self.assertEqual(len(looks), 2)

    def test_a_copy_made_during_a_check_holds_no_draft_once_its_put_back(self):
        # The check ran in the dashboard, which is still going, so its note would hold the draft until a restart.
        with closing(store.connect()) as conn:
            job, _ = self.draft(conn)
            with drafthold.holding(conn, job, drafthold.CHECK):
                old = backup.make(self.root)
        backup.restore(self.root, old["name"])
        with closing(store.connect()) as conn:
            self.assertIsNone(drafthold.holder(conn, job))

    def test_a_locked_database_is_never_set_aside(self):
        # A run writing in a database that isn't yet in WAL mode keeps Pyrite from even opening it (#277).
        old = backup.make(self.root)
        with mock.patch.object(backup.store, "connect", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaisesRegex(ValueError, "Try again"):
                backup.restore(self.root, old["name"])
        self.assertEqual(sorted(path.name for path in self.db.parent.glob("pyrite-broken-*")), [])
        self.assertEqual(self.ids(), ["1"])

    def test_a_whole_database_pyrite_cant_use_for_another_reason_isnt_set_aside(self):
        old = backup.make(self.root)
        with mock.patch.object(backup.store, "connect", side_effect=store.Unusable(f"{self.db} is read-only.")):
            with self.assertRaisesRegex(ValueError, "read-only"):
                backup.restore(self.root, old["name"])
        self.assertEqual(sorted(path.name for path in self.db.parent.glob("pyrite-broken-*")), [])

    def test_a_write_held_by_another_connection_says_try_again_rather_than_waiting_for_ever(self):
        old = backup.make(self.root)
        held = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(held.close)
        held.execute("BEGIN IMMEDIATE")
        held.execute("INSERT INTO meta (key, value) VALUES ('held', '1')")
        said = []

        def put_back():
            try:
                backup.restore(self.root, old["name"])
            except ValueError as err:
                said.append(str(err))

        with mock.patch.object(backup, "WAIT", 0.2):
            thread = threading.Thread(target=put_back, daemon=True)
            thread.start()
            thread.join(10)
        self.assertFalse(thread.is_alive(), "Put back is still waiting")
        self.assertRegex(said[0], "Try again")
        held.execute("COMMIT")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT value FROM meta WHERE key = 'held'").fetchone(), ("1",))

    def test_nothing_can_write_between_the_copy_saved_first_and_the_put_back(self):
        old = backup.make(self.root)
        real = backup.make
        wrote = []

        def make(*args, **kwargs):
            made = real(*args, **kwargs)
            try:
                with closing(sqlite3.connect(self.db, timeout=0.1)) as other:
                    self.add(other, "late")
                    other.commit()
                wrote.append("written")
            except sqlite3.OperationalError as err:
                wrote.append(str(err))
            return made

        with mock.patch.object(backup, "make", side_effect=make):
            backup.restore(self.root, old["name"])
        # Had it gone in, it would be in neither the copy saved first nor the database put back.
        self.assertEqual(wrote, ["database is locked"])

    def test_a_database_not_in_wal_mode_can_be_put_back(self):
        # Where WAL can't be turned on, as on some network shares, the backup holds the database whole from its first
        # page, so nothing can read it to make the copy saved first then (#313).
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0], "delete")
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        real = store.connect

        def no_wal(*args, **kwargs):
            conn = real(*args, **kwargs)
            conn.execute("PRAGMA journal_mode=DELETE")
            return conn

        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
        with mock.patch.object(backup.store, "connect", no_wal), mock.patch.object(backup, "WAIT", 0.5):
            done = backup.restore(self.root, old["name"])
        self.assertEqual(self.ids(), ["1"])
        with closing(sqlite3.connect(self.root / backup.FOLDER / done["saved_first"]["name"])) as conn:
            self.assertEqual([row[0] for row in conn.execute("SELECT source_id FROM jobs ORDER BY source_id")], ["1", "2"])
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")

    def test_a_write_held_in_a_database_not_in_wal_mode_still_says_try_again(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
        old = backup.make(self.root)
        real = store.connect

        def no_wal(*args, **kwargs):
            conn = real(*args, **kwargs)
            conn.execute("PRAGMA journal_mode=DELETE")
            return conn

        with mock.patch.object(backup.store, "connect", no_wal):
            with closing(store.connect()) as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            held = sqlite3.connect(self.db, isolation_level=None)
            self.addCleanup(held.close)
            held.execute("BEGIN IMMEDIATE")
            held.execute("INSERT INTO meta (key, value) VALUES ('held', '1')")
            said = []

            def put_back():
                try:
                    backup.restore(self.root, old["name"])
                except ValueError as err:
                    said.append(str(err))

            with mock.patch.object(backup, "WAIT", 0.2):
                thread = threading.Thread(target=put_back, daemon=True)
                thread.start()
                thread.join(20)
        self.assertFalse(thread.is_alive(), "Put back is still waiting")
        self.assertRegex(said[0], "Try again")
        held.execute("COMMIT")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT value FROM meta WHERE key = 'held'").fetchone(), ("1",))

    def no_wal(self):
        """store.connect, patched as where WAL can't be had, and the database as it would be there."""
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
        real = store.connect

        def connect(*args, **kwargs):
            conn = real(*args, **kwargs)
            conn.execute("PRAGMA journal_mode=DELETE")
            return conn
        return mock.patch.object(backup.store, "connect", connect)

    def test_outside_wal_nothing_can_write_between_the_copy_saved_first_and_the_put_back(self):
        # The write lock is held from before the copy is made until the backup takes the database (#344).
        old = backup.make(self.root)
        real = backup.make
        wrote = []

        def make(*args, **kwargs):
            made = real(*args, **kwargs)
            try:
                with closing(sqlite3.connect(self.db, timeout=0.1)) as other:
                    self.add(other, "late")
                    other.commit()
                wrote.append("written")
            except sqlite3.OperationalError as err:
                wrote.append(str(err))
            return made

        with self.no_wal(), mock.patch.object(backup, "make", side_effect=make):
            done = backup.restore(self.root, old["name"])
        self.assertEqual(wrote, ["database is locked"])
        self.assertEqual(self.ids(), ["1"])
        self.assertTrue((self.root / backup.FOLDER / done["saved_first"]["name"]).is_file())

    def test_outside_wal_a_write_that_slips_in_as_the_lock_passes_to_the_backup_stops_it(self):
        # Between letting go of the lock and the backup taking it, a write could land, in neither the copy saved first
        # nor the database put back. The file's change counter says one did, and nothing is put back.
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        real = backup._change_counter
        calls = []

        def counter(path):
            calls.append(path)
            if len(calls) == 2:  # As the backup takes the database: a write came in after the first look.
                return real(path) + 1
            return real(path)

        with self.no_wal(), mock.patch.object(backup, "_change_counter", side_effect=counter):
            with self.assertRaisesRegex(ValueError, "Try again"):
                backup.restore(self.root, old["name"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.ids(), ["1", "2"])

    def test_the_demo_has_nothing_to_put_back(self):
        with mock.patch.object(backup.store, "EXAMPLE_ROOT", self.root.resolve()):
            with self.assertRaisesRegex(ValueError, "demo"):
                backup.restore(self.root, "pyrite-20260101-000000-000000.db")


class PutBackOverADamagedOne(Workspace):
    """A damaged database is replaced in one step, and a file in use leaves everything as it was (#824)."""

    def setUp(self):
        super().setUp()
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        self.old = backup.make(self.root)
        self.data = self.db.parent
        with closing(store.connect()) as conn:  # A write still in the -wal file, as when the computer went off.
            conn.execute("PRAGMA wal_autocheckpoint = 0")
            self.add(conn, "3")
            conn.commit()
            left = {path.name: path.read_bytes() for path in self.data.glob("pyrite.db*")}
        for name, held in left.items():
            (self.data / name).write_bytes(held)
        with open(self.db, "r+b") as file:
            file.write(b"\xff" * 100)
        self.was = self.files(self.data)
        self.assertGreater(len(self.was["pyrite.db-wal"]), 0)

    def files(self, folder):
        """What each file holds, but for -shm, which SQLite writes in when it only reads."""
        return {path.name: b"" if path.name.endswith("-shm") else path.read_bytes() for path in folder.iterdir() if path.is_file()}

    def at_each_step(self, before):
        """Each call that changes the folder, as restore() makes it, goes to `before` first, with its number."""
        steps = []
        real = {name: getattr(os, name) for name in ("replace", "link", "unlink")} | {"copyfile": shutil.copyfile}

        def step(name):
            def call(*args, **kwargs):
                steps.append(name)
                before(len(steps), name, args)
                return real[name](*args, **kwargs)
            return call
        with mock.patch.multiple(os, **{name: step(name) for name in ("replace", "link", "unlink")}), \
                mock.patch.object(shutil, "copyfile", step("copyfile")):
            return backup.restore(self.root, self.old["name"])

    def test_the_copy_takes_its_place_and_all_of_the_damaged_one_is_kept(self):
        done = backup.restore(self.root, self.old["name"])
        self.assertEqual(self.ids(), ["1", "2"])  # Not "3": the old -wal is never read into the copy.
        for extra in ("", "-wal"):
            self.assertEqual((self.data / (done["set_aside"] + extra)).read_bytes(), self.was["pyrite.db" + extra])
        self.assertEqual([path.name for path in self.data.glob("*.partial*")], [])

    def test_a_journal_left_by_a_write_that_stopped_goes_with_the_damaged_one(self):
        # SQLite would roll it back into whatever database it finds beside it.
        (self.data / "pyrite.db-journal").write_bytes(b"a journal of the damaged database")
        done = backup.restore(self.root, self.old["name"])
        self.assertFalse((self.data / "pyrite.db-journal").exists())
        self.assertTrue((self.data / (done["set_aside"] + "-journal")).exists())

    def test_stopped_at_any_step_the_old_file_or_the_copy_is_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            def snapshot(number, name, args):
                folder = Path(tmp) / f"{number:02}-{name}" / "data"
                (folder / "backups").mkdir(parents=True)
                for inside in ("", "backups"):
                    for file, held in self.files(self.data / inside).items():
                        (folder / inside / file).write_bytes(held)
            self.at_each_step(snapshot)
            stopped = sorted(Path(tmp).iterdir())
            self.assertGreaterEqual(len(stopped), 3)
            for root in stopped:
                with self.subTest(root.name):
                    data = root / "data"
                    left = self.files(data)
                    if left["pyrite.db"] == self.was["pyrite.db"]:
                        wal = [held for name, held in left.items() if name.endswith("-wal") and held == self.was["pyrite.db-wal"]]
                        self.assertTrue(wal, "what the damaged one had in its -wal file was lost")
                    else:
                        with closing(sqlite3.connect(data / "pyrite.db")) as conn:
                            self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 2)
                    # And pressed again, it goes through.
                    with mock.patch.object(store, "DB_PATH", data / "pyrite.db"):
                        backup.restore(root, self.old["name"])
                    with closing(sqlite3.connect(data / "pyrite.db")) as conn:
                        self.assertEqual(conn.execute("SELECT count(*) FROM jobs").fetchone()[0], 2)

    def test_a_file_in_use_leaves_everything_as_it_was_and_says_to_close_it(self):
        for held in ("pyrite.db", "pyrite.db-wal", "pyrite.db-shm"):
            def refuse(number, name, args, held=held):
                if name == "replace" and self.data / held in map(Path, args):
                    raise PermissionError(13, "The process cannot access the file because it is being used by another process")
            with self.subTest(held), mock.patch.object(backup.util.time, "sleep"):
                with self.assertRaises(ValueError) as said:
                    self.at_each_step(refuse)
                self.assertEqual(str(said.exception), "data/pyrite.db is in use by another program, so nothing was put back. "
                                                      "Close that program and try again.")
                self.assertEqual(self.files(self.data), self.was)

    def test_a_disk_with_no_room_says_so_and_leaves_everything_as_it_was(self):
        def full(number, name, args):
            if name in ("copyfile", "link"):
                raise OSError(28, "No space left on device")
        with self.assertRaisesRegex(ValueError, "No space left on device.*Nothing was changed"):
            self.at_each_step(full)
        self.assertEqual(self.files(self.data), self.was)

    def test_a_damaged_file_that_cant_be_read_through_is_still_kept(self):
        def bad_sector(number, name, args):
            if name == "copyfile":
                raise OSError(5, "Input/output error")
        done = self.at_each_step(bad_sector)
        self.assertEqual((self.data / done["set_aside"]).read_bytes(), self.was["pyrite.db"])
        self.assertEqual(self.ids(), ["1", "2"])


class ACopyMadeDuringARun(Workspace):
    """What was going when a copy was made isn't once it's put back, and it didn't fail either (#798)."""

    def going(self, conn, kind, args=None):
        """A run of this kind as its worker claims it, whose process has ended by the time the copy is put back."""
        run = tasks.begin(conn, kind, args)
        conn.execute("UPDATE tasks SET pid = '999999', pid_started = 'another boot' WHERE id = ?", (run,))
        conn.commit()
        return run

    def put_back(self, name):
        with closing(store.connect()) as conn:  # What was going has ended since.
            conn.execute("UPDATE tasks SET finished_at = ?, ok = 1 WHERE finished_at IS NULL", (store.now(),))
            conn.execute("UPDATE runs SET finished_at = ? WHERE finished_at IS NULL", (store.now(),))
            conn.commit()
        backup.restore(self.root, name)

    def assertNothingFailed(self, conn, kind):
        run = tasks.latest(conn)[kind]
        self.assertEqual((run["state"], run["problem"]), ("cleared", None))
        self.assertIsNone(tasks.going(conn))
        with mock.patch.object(health, "_own_tasks", return_value={"pan": {"time": "00:00"}, "run": {"time": "00:00"}}), \
                mock.patch.object(health.notify, "send") as told, mock.patch.object(notices, "_send") as told_too:
            found = {check["id"]: check["state"] for check in health.report(conn, support.CFG, root=self.root)["checks"]}
            health.watch(conn, support.CFG, root=self.root)
        self.assertNotIn(health.FAIL, found.values())
        told.assert_not_called()
        told_too.assert_not_called()

    def test_a_board_check_that_rescored(self):
        with closing(store.connect()) as conn:
            self.going(conn, tasks.CLAUDE)
            conn.execute("UPDATE tasks SET finished_at = ?, ok = 1", (store.now(),))
            conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                         ("2026-01-05T07:00:00+00:00", "2026-01-05T07:09:00+00:00", json.dumps({"partial": False, "sources": 9})))
            self.going(conn, tasks.SWEEP)
            conn.execute("INSERT INTO runs (started_at) VALUES (?)", (store.now(),))
            conn.commit()
            copy = discover.copy_first(conn)["name"]
        self.put_back(copy)
        with closing(store.connect()) as conn:
            self.assertNothingFailed(conn, tasks.SWEEP)
            self.assertEqual(conn.execute("SELECT count(*) FROM runs WHERE finished_at IS NULL").fetchone()[0], 0)
            # The page still goes by the last check that read every board, and the one cut short counts as today's start.
            self.assertEqual(discover.last_full_sweep(conn)["stats"]["sources"], 9)
            self.assertIsNone(tasks.refusal(conn, tasks.SWEEP))

    def test_any_other_run(self):
        for kind in (tasks.CLAUDE, tasks.TAILOR, tasks.CHECK, tasks.GENERIC):
            with self.subTest(kind):
                with closing(store.connect()) as conn:
                    self.going(conn, kind)
                    self.assertEqual(tasks.latest(conn)[kind]["state"], "failed")  # As the copy would say.
                    copy = backup.make(self.root)["name"]
                self.put_back(copy)
                with closing(store.connect()) as conn:
                    self.assertNothingFailed(conn, kind)

    def test_one_that_did_fail_still_says_so(self):
        with closing(store.connect()) as conn:
            tasks._finish(conn, self.going(conn, tasks.SWEEP), False, "No board answered.")
        copy = backup.make(self.root)["name"]
        backup.restore(self.root, copy)
        with closing(store.connect()) as conn:
            run = tasks.latest(conn)[tasks.SWEEP]
        self.assertEqual((run["state"], run["detail"]), ("failed", "No board answered."))

    def test_a_copy_an_older_pyrite_made(self):
        with closing(store.connect()) as conn:
            self.going(conn, tasks.SWEEP)
        copy = backup.make(self.root)["name"]
        with closing(sqlite3.connect(self.root / backup.FOLDER / copy)) as old:
            for column in ("cleared_at", "problem", "pid", "pid_started", "args"):  # From before any of these.
                old.execute(f"ALTER TABLE tasks DROP COLUMN {column}")
            old.execute("PRAGMA user_version = 0")
            old.commit()
        self.put_back(copy)
        with closing(store.connect()) as conn:
            self.assertNothingFailed(conn, tasks.SWEEP)

    def test_a_copy_from_before_runs_were_kept(self):
        copy = backup.make(self.root)["name"]
        with closing(sqlite3.connect(self.root / backup.FOLDER / copy)) as old:
            old.execute("DROP TABLE tasks")
            old.execute("PRAGMA user_version = 0")
            old.commit()
        self.put_back(copy)
        self.assertEqual(self.ids(), ["1"])

    def test_over_a_damaged_database_too(self):
        with closing(store.connect()) as conn:
            self.going(conn, tasks.SWEEP)
        copy = backup.make(self.root)["name"]
        damage(self.db)
        backup.restore(self.root, copy)
        with closing(store.connect()) as conn:
            self.assertNothingFailed(conn, tasks.SWEEP)


class DamagedOrUnfinished(Workspace):
    """A copy is only worth keeping if it's whole (#276)."""

    def names(self):
        return sorted(path.name for path in (self.root / backup.FOLDER).iterdir())

    def test_a_damaged_database_isnt_copied_and_pushes_out_no_good_copy(self):
        for _ in range(backup.KEEP):
            backup.make(self.root)
        good = self.names()
        damage(self.db)
        with self.assertRaisesRegex(ValueError, "damaged"):
            backup.make(self.root)
        with self.assertRaisesRegex(ValueError, "damaged"):
            backup.daily(self.root, now=datetime.now() + timedelta(days=2))
        self.assertEqual(self.names(), good)

    def test_a_daily_copy_refused_is_told_in_workspace_and_backup_until_a_copy_is_made(self):
        # The pan never fails for its daily copy, so without this, a damaged database would go unseen.
        whole = self.db.read_bytes()
        damage(self.db)
        with self.assertRaisesRegex(ValueError, "damaged"):
            backup.daily(self.root, now=datetime.now() + timedelta(days=2))
        ok, said = profile._workspace_summary()
        self.assertFalse(ok)
        self.assertIn("The daily backup failed: data/pyrite.db is damaged", said)
        self.db.write_bytes(whole)  # Put back as the summary says, or fixed: the next copy is made, and it's cleared.
        backup.make(self.root)
        # #395: in the dashboard's one way of writing a date, "Dec 12, 2026", not "12 Dec 2026".
        today = datetime.now()
        self.assertEqual(profile._workspace_summary(), (True, f"Last backup {today:%b} {today.day}, {today.year}"))

    def test_a_copy_left_unfinished_long_ago_is_cleared_and_one_being_made_is_left(self):
        folder = self.root / backup.FOLDER
        folder.mkdir(parents=True)
        stale = [folder / "pyrite-20260101-000000-000000.db.partial", folder / "pyrite-20260101-000000-000000.db.partial-journal"]
        for path in stale:
            path.write_bytes(b"half a copy")
            os.utime(path, (0, 0))
        making = folder / "pyrite-20260102-000000-000000.db.partial"
        making.write_bytes(b"a copy being made now")
        made = backup.make(self.root)
        self.assertEqual(self.names(), sorted([made["name"], making.name]))

    def test_a_copy_that_fails_partway_leaves_nothing_behind(self):
        real = sqlite3.connect

        class Failing:
            def __init__(self, conn):
                self.conn = conn

            def backup(self, *args, **kwargs):
                raise sqlite3.OperationalError("disk I/O error")

            def close(self):
                self.conn.close()

        def connect(path, *args, **kwargs):
            conn = real(path, *args, **kwargs)
            return Failing(conn) if Path(path) == self.db else conn

        with mock.patch.object(backup.sqlite3, "connect", connect):
            with self.assertRaisesRegex(ValueError, "couldn't be copied"):
                backup.make(self.root)
        self.assertEqual(self.names(), [])


class CopiesPyriteMakes(Workspace):
    """The copies Pyrite makes itself, before a pan's rescore and before a Put back, are kept apart from yours (#279)."""

    def names(self):
        return [copy["name"] for copy in backup.copies(self.root)]

    def test_they_never_push_out_a_copy_you_made(self):
        mine = [backup.make(self.root)["name"] for _ in range(backup.KEEP)]
        backup.restore(self.root, mine[-1])
        with closing(store.connect()) as conn:
            self.assertTrue(discover.copy_first(conn))
        self.assertTrue(set(mine) <= set(self.names()))
        self.assertEqual(len(self.names()), backup.KEEP + 2)

    def test_putting_back_the_oldest_copy_keeps_that_copy(self):
        mine = [backup.make(self.root)["name"] for _ in range(backup.KEEP)]
        backup.restore(self.root, mine[0])
        self.assertIn(mine[0], self.names())

    def test_putting_back_the_oldest_of_its_own_keeps_that_copy_too(self):
        old = backup.make(self.root)["name"]
        made = [backup.restore(self.root, old)["saved_first"]["name"] for _ in range(backup.KEEP_AUTO)]
        backup.restore(self.root, made[0])
        self.assertIn(made[0], self.names())
        self.assertEqual(sum(copy["auto"] for copy in backup.copies(self.root)), backup.KEEP_AUTO + 1)


@contextmanager
def clock_at(when):
    """The clock at another time, for the names copies get and for what counts as recent."""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when.astimezone(tz) if tz else when.astimezone().replace(tzinfo=None)
    with mock.patch.object(backup, "datetime", Clock):
        yield


@contextmanager
def zone(name):
    """This computer in another time zone. Windows can't move a running program, so there it stays where it is."""
    moved = getattr(time, "tzset", lambda: None)
    try:
        with mock.patch.dict(os.environ, {"TZ": name}):
            moved()
            yield
    finally:
        moved()


EAST, WEST = "EST5EDT,M3.2.0,M11.1.0", "PST8PDT,M3.2.0,M11.1.0"


class ByTheClock(Workspace):
    """What's newest, and what's recent, whatever the clock or the time zone was when a copy was made (#799)."""

    def names(self):
        return [copy["name"] for copy in backup.copies(self.root)]

    def old_form(self, at, kind=""):
        """A copy named as Pyrite named them before: in local time, with no mark."""
        made = backup.make(self.root)
        path = self.root / backup.FOLDER / f"pyrite-{at:%Y%m%d-%H%M%S-%f}{kind}.db"
        (self.root / backup.FOLDER / made["name"]).rename(path)
        return path.name

    def test_a_name_is_in_utc_and_says_so(self):
        at = datetime(2026, 7, 4, 1, 30, tzinfo=UTC)
        for where in (EAST, WEST):
            with self.subTest(where), zone(where), clock_at(at):
                made = backup.make(self.root)
                self.assertRegex(made["name"], r"^pyrite-20260704-013000-00000\dZ\.db$")
                self.assertEqual(datetime.fromisoformat(made["at"]).replace(microsecond=0), at)
                self.assertRegex(backup.make(self.root, "daily")["name"], r"Z-daily\.db$")

    def test_a_name_from_before_is_still_read_as_local_time(self):
        with zone(WEST):
            name = self.old_form(datetime(2026, 7, 4, 1, 30))
            (found,) = backup.copies(self.root)
            self.assertEqual((found["name"], datetime.fromisoformat(found["at"])), (name, datetime(2026, 7, 4, 1, 30).astimezone()))
            self.assertEqual(backup.latest(self.root), datetime(2026, 7, 4, 1, 30).astimezone())
            backup.restore(self.root, name)

    def test_a_copy_dated_next_year_stops_no_daily_copy_and_health_says_so(self):
        now = datetime.now(UTC)
        ahead = now + timedelta(days=365)
        for form in ("old", "new"):
            with self.subTest(form):
                if form == "old":
                    wrong = self.old_form(ahead.astimezone(), "-daily")
                else:
                    with clock_at(ahead):
                        wrong = backup.make(self.root, "daily")["name"]
                self.assertIsNone(backup.latest(self.root))
                self.assertFalse(backup.is_fresh(self.root))
                found = health._backup(self.root, now, None, {})
                self.assertEqual((found["state"], found["cause"]), (health.WARN, "ahead"))
                self.assertIn(wrong, found["detail"])
                self.assertTrue(backup.daily(self.root))
                self.assertFalse(backup.daily(self.root))  # Today's counts now.
                self.assertEqual(self.names()[-1], wrong)  # It isn't the newest, so Put back doesn't offer it first.
                self.assertEqual(health._backup(self.root, datetime.now(UTC), None, {})["cause"], "ahead")  # It's still there.
                shutil.rmtree(self.root / backup.FOLDER)

    def test_health_has_nothing_to_say_of_a_copy_a_few_hours_ahead(self):
        # One named before, once you've moved west.
        now = datetime.now(UTC)
        self.old_form((now + timedelta(hours=3)).astimezone())
        self.assertEqual(health._backup(self.root, now, None, {})["state"], health.OK)

    def test_health_says_an_old_backup_before_one_dated_ahead(self):
        now = datetime.now(UTC)
        for days in (-9, 90):
            with clock_at(now + timedelta(days=days)):
                backup.make(self.root)
        self.assertEqual(health._backup(self.root, now, None, {})["cause"], "old")

    def test_the_copy_made_after_a_move_west_is_the_newest(self):
        now = datetime.now(UTC).replace(microsecond=0)
        with zone(EAST), clock_at(now - timedelta(minutes=1)):
            backup.make(self.root)
        with zone(WEST), clock_at(now):
            second = backup.make(self.root)
            self.assertEqual(self.names()[0], second["name"])
            self.assertEqual(backup.latest(self.root), now)
        # And after one named before, which reads as three hours ahead.
        self.old_form((now + timedelta(hours=3)).astimezone())
        with clock_at(now + timedelta(minutes=1)):
            self.assertEqual(backup.make(self.root)["name"], self.names()[0])

    def test_the_hour_that_comes_twice_in_autumn(self):
        with zone(EAST):
            made = []
            for minute in (0, 40, 70):  # 05:20 to 06:30 in UTC: 01:20, then 02:00 becomes 01:00.
                with clock_at(datetime(2026, 11, 1, 5, 20, tzinfo=UTC) + timedelta(minutes=minute)):
                    made.insert(0, backup.make(self.root)["name"])
            self.assertEqual(self.names(), made)

    def test_a_clock_thats_behind_never_loses_the_copy_just_made(self):
        for kind, most in (("", backup.KEEP), ("daily", backup.KEEP_DAILY), ("auto", backup.KEEP_AUTO)):
            with self.subTest(kind):
                for _ in range(most):
                    backup.make(self.root, kind)
                with clock_at(datetime(2020, 1, 1, 12, tzinfo=UTC)):
                    for _ in range(3):
                        made = backup.make(self.root, kind)
                        self.assertTrue((self.root / backup.FOLDER / made["name"]).is_file())
                        self.assertEqual(len(self.names()), most)
                    self.assertEqual(sum(name.startswith("pyrite-2020") for name in self.names()), 3)
                shutil.rmtree(self.root / backup.FOLDER)

    def test_copies_dated_ahead_go_before_the_ones_made_since(self):
        with clock_at(datetime.now(UTC) + timedelta(days=365)):
            for _ in range(backup.KEEP_DAILY):
                backup.make(self.root, "daily")
        since = [backup.make(self.root, "daily")["name"] for _ in range(backup.KEEP_DAILY)]
        self.assertEqual(self.names(), since[::-1])


class ANumberIsNeverReused(Workspace):
    """Put back takes the highest job number back with it, so the copy is given it first: what names a job outside the
    database, such as a warning you allowed, would hold for the next job to get its number (#806)."""

    def setUp(self):
        super().setUp()
        self.old = backup.make(self.root)["name"]
        self.was = (self.root / backup.FOLDER / self.old).read_bytes()

    def next_one(self):
        """The number a posting added now gets."""
        ts = store.now()
        with closing(store.connect()) as conn:
            row = conn.execute("INSERT INTO jobs (id, source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at) "
                               f"VALUES ({store.NEW_JOB_ID}, 'manual', ?, 'Quillmesh', 'Engineer', ?, ?, 'new', ?)", (os.urandom(4).hex(), ts, ts, ts))
            conn.commit()
            return row.lastrowid

    def put_back(self):
        backup.restore(self.root, self.old)
        self.assertEqual((self.root / backup.FOLDER / self.old).read_bytes(), self.was)  # The backup is as it was.
        self.assertEqual(self.ids(), ["1"])

    def test_a_posting_added_after_doesnt_get_a_lost_jobs_allowed_warning(self):
        lost = self.next_one()
        allowed.allow(lost, "It runs long.", "fine for this one")
        self.put_back()
        new = self.next_one()
        self.assertGreater(new, lost)
        self.assertEqual(allowed.sort_out({"warnings": ["It runs long."]}, new)["warnings"], ["It runs long."])

    def test_nor_when_a_zip_newer_than_the_copy_put_back_brings_the_warning_after_it(self):
        """After a lost disk: the second folder's zip has a warning allowed for a job the copy never had (#938)."""
        lost, old = self.next_one(), store.now()
        with mock.patch.object(store, "now", return_value=old):
            allowed.allow(1, "It runs long.", "fine for the one that's there")
            allowed.allow(lost, "It runs long.", "fine for this one")
        zipped = (self.root / backup.ALLOWED).read_bytes()
        (self.root / backup.ALLOWED).unlink()
        self.db.unlink()
        self.put_back()
        (self.root / backup.ALLOWED).write_bytes(zipped)
        later = (datetime.now(UTC) + timedelta(hours=1)).isoformat(timespec="seconds")
        with mock.patch.object(store, "now", return_value=later):
            self.assertEqual(self.next_one(), lost, "the copy doesn't know the number was used")
        with closing(store.connect()) as conn:
            for number, asked in ((1, []), (lost, ["It runs long."])):
                conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps({"ok": True, "errors": [], "warnings": ["It runs long."]}), number))
                job = store.get_job(conn, number)
                self.assertEqual(store.job_dict(job)["check_result"]["warnings"], asked)
                self.assertEqual(allowed.of_job({"warnings": ["It runs long."]}, job)["warnings"], asked)

    def test_nor_the_number_of_one_removed_before_the_put_back(self):
        lost = [self.next_one() for _ in range(3)][-1]
        with closing(store.connect()) as conn:
            store.forget_job(conn, lost)
            conn.commit()
        self.put_back()
        self.assertGreater(self.next_one(), lost)
        self.put_back()  # Nor after a second one.
        self.assertGreater(self.next_one(), lost + 1)

    def test_where_the_database_is_damaged_or_gone(self):
        def gone(lost):
            allowed.allow(lost, "It runs long.", "fine for this one")
            self.db.unlink()

        def unreadable(lost):
            allowed.allow(lost, "It runs long.", "fine for this one")
            self.db.write_bytes(b"not a database at all" * 400)

        def damaged(lost):  # Its jobs can still be read, so no file has to say.
            damage(self.db)
        for harm in (gone, unreadable, damaged):
            with self.subTest(harm.__name__):
                lost = [self.next_one() for _ in range(3)][-1]
                harm(lost)
                self.put_back()
                self.assertGreater(self.next_one(), lost)

    def test_for_a_copy_thats_only_in_the_second_folder(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as drive:
            cfg = {"backup": {"second_folder": drive}}
            secondcopy.send(self.root, cfg)
            (self.root / backup.FOLDER / self.old).unlink()
            lost = self.next_one()
            secondcopy.fetch(self.root, cfg, self.old)
            self.put_back()
            self.assertGreater(self.next_one(), lost)

    def test_a_job_added_as_the_copy_goes_in_stops_it(self):
        """Between the look at the numbers and the write. Nothing is put back, and the job stays."""
        real, late = backup._highest, []

        def highest(root):
            found = real(root)
            if not late:
                late.append(None)
                late.append(self.next_one())
            return found
        with mock.patch.object(backup, "_highest", highest), self.assertRaisesRegex(ValueError, "nothing was put back. Try again"):
            backup.restore(self.root, self.old)
        self.assertEqual(len(self.ids()), 2)

    def test_a_file_of_allowed_warnings_that_says_nothing_usable_stops_nothing(self):
        path = self.root / "data" / "allowed-findings.json"
        for text in ("not json", "[]", '{"allowed": 3}', '{"allowed": [3, {"job": "x"}, {"job": true}, {"job": 1e400}, {"job": 99999999999999999999}]}'):
            with self.subTest(text):
                path.write_text(text, encoding="utf-8")
                self.put_back()
        self.assertEqual(self.next_one(), 2)


class WhatTheGuideRemoves(unittest.TestCase):
    """One list of what's outside the workspace, for someone who removes Pyrite or passes the computer on (#814)."""

    GUIDE = (store.CODE_ROOT / "docs" / "upkeep.md").read_text(encoding="utf-8")
    READ_ONLY = {"~/.local/bin"}  # Where Claude Code is looked for.

    def outside(self):
        """Each path under your home folder that the code names, as the guide would write it."""
        def path(node):
            if isinstance(node, ast.Call) and ast.unparse(node) == "Path.home()":
                return "~"
            if isinstance(node, ast.IfExp):
                return path(node.body) or path(node.orelse)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and (left := path(node.left)):
                return f"{left}/{node.right.value}" if isinstance(node.right, ast.Constant) else left
            return None
        found = set()
        for source in (store.CODE_ROOT / "tools" / "pyrite").glob("*.py"):
            tree = ast.parse(source.read_text(encoding="utf-8"))
            inner = {id(node.left) for node in ast.walk(tree) if isinstance(node, ast.BinOp)} | {
                id(part) for node in ast.walk(tree) if isinstance(node, ast.IfExp) for part in (node.body, node.orelse)}
            found |= {named for node in ast.walk(tree) if id(node) not in inner and (named := path(node)) and named != "~"}
        return found - self.READ_ONLY

    def test_the_list_names_every_path_outside_the_workspace(self):
        section = self.GUIDE.split("\n## Uninstalling\n")[1].split("\n## ")[0]
        named = self.outside()
        self.assertLessEqual({"~/.config/pyrite/dashboard-key", "~/.config/pyrite/imap.env", "~/.config/systemd/user"}, named)
        for path in sorted(named | {f"{secondcopy.PREFIX}…"}):
            with self.subTest(path):
                self.assertIn(f"`{path}", section)
        self.assertRegex(section, r"browser")

    def test_what_leaves_this_computer_leads_to_it_and_keeps_no_list_of_its_own(self):
        privacy = (store.CODE_ROOT / "docs" / "privacy.md").read_text(encoding="utf-8")
        (line,) = re.findall(r"^- To remove everything.*$", privacy, re.M)
        self.assertIn("(upkeep.md#uninstalling)", line)
        self.assertNotIn("imap.env", line)


class Commands(Workspace):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            try:
                cli.main(list(args))
            except SystemExit as stop:
                return stop.code, out.getvalue()
        return 0, out.getvalue()

    def test_backup_and_restore_in_a_terminal(self):
        code, said = self.run_cli("backup")
        self.assertIn(backup.FOLDER.as_posix(), said)
        name = backup.copies(self.root)[0]["name"]
        code, said = self.run_cli("restore")
        self.assertIn(name, said)  # With no name, it lists the copies.
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        code, said = self.run_cli("restore", name)
        self.assertIn(code, (0, None))
        self.assertEqual(self.ids(), ["1"])
        self.assertIn("saved first", said)


class StopTheDashboard(unittest.TestCase):
    def test_stops_only_pyrites_own_dashboard(self):
        # Listening before the stop, and gone after.
        with mock.patch.object(launch, "listener", side_effect=[4242, None]), mock.patch.object(launch, "is_dashboard", return_value=True), \
                mock.patch.object(launch, "_stop") as stop:
            self.assertIn("Stopped", launch.stop_dashboard(8787))
        stop.assert_called_once_with(4242, 8787)

    def test_another_program_on_the_port_is_left_alone(self):
        with mock.patch.object(launch, "listener", return_value=4242), mock.patch.object(launch, "is_dashboard", return_value=False), \
                mock.patch.object(launch, "_stop") as stop:
            with self.assertRaisesRegex(SystemExit, "another program"):
                launch.stop_dashboard(8787)
        stop.assert_not_called()

    def test_nothing_running_says_so(self):
        with mock.patch.object(launch, "listener", return_value=None), mock.patch.object(launch, "_stop") as stop:
            self.assertIn("isn't running", launch.stop_dashboard(8787))
        stop.assert_not_called()

    def test_stop_is_a_command(self):
        with mock.patch.object(launch, "stop_dashboard", return_value="Stopped.") as stop, redirect_stdout(io.StringIO()):
            cli.main(["stop"])
        stop.assert_called_once()


    def test_one_that_wont_stop_says_so(self):
        with mock.patch.object(launch, "listener", return_value=4242), mock.patch.object(launch, "is_dashboard", return_value=True), \
                mock.patch.object(launch, "_stop"):
            with self.assertRaisesRegex(SystemExit, "didn't stop"):
                launch.stop_dashboard(8787)


class OverHttp(Workspace):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, body):
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"
        request = urllib.request.Request(url, method="POST", headers={"Content-Type": "application/json"},
                                         data=json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_put_back_restores_then_restarts_the_dashboard(self):
        old = backup.make(self.root)
        with closing(store.connect()) as conn:
            self.add(conn, "2")
            conn.commit()
        with mock.patch.object(self.httpd, "restart_soon", create=True) as restart:
            status, said = self.call("/api/profile/restore", {"name": old["name"]})
            called_soon(restart)
        self.assertEqual(status, 200, said)
        self.assertEqual(said["restored"], old["name"])
        self.assertTrue(said["restarting"])
        self.assertEqual(self.ids(), ["1"])
        restart.assert_called_once_with()

    def test_quit_answers_then_stops(self):
        with mock.patch.object(self.httpd, "stop_soon", create=True) as stop:
            status, said = self.call("/api/quit", {})
            called_soon(stop)
        self.assertEqual((status, said["stopping"]), (200, True))
        stop.assert_called_once_with()

    def test_quit_from_another_site_is_refused(self):
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}/api/quit"
        request = urllib.request.Request(url, method="POST", data=b"{}",
                                         headers={"Content-Type": "application/json", "Origin": "https://evil.example"})
        with mock.patch.object(self.httpd, "stop_soon", create=True) as stop:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=10)
        caught.exception.close()
        self.assertEqual(caught.exception.code, 403)
        stop.assert_not_called()


class ADayOfBackups(Workspace):
    def test_the_pan_makes_one_a_day(self):
        self.assertTrue(backup.daily(self.root))
        self.assertFalse(backup.daily(self.root))
        self.assertEqual(len(backup.copies(self.root)), 1)
        later = datetime.now() + timedelta(days=1, hours=1)
        self.assertTrue(backup.daily(self.root, now=later))

    def test_a_daily_copy_never_crowds_out_ones_you_made(self):
        mine = [backup.make(self.root)["name"] for _ in range(3)]
        for day in range(1, 15):
            backup.daily(self.root, now=datetime.now() + timedelta(days=day))
        names = [copy["name"] for copy in backup.copies(self.root)]
        self.assertTrue(set(mine) <= set(names))
        self.assertEqual(sum(copy["daily"] for copy in backup.copies(self.root)), backup.KEEP_DAILY)

    def test_the_pan_calls_it_and_a_failure_never_fails_the_pan(self):
        with closing(store.connect()) as conn:
            task = tasks.begin(conn, tasks.SWEEP)
            with mock.patch.object(tasks.discover, "run", return_value={"postings": 0, "sources": 0, "new": 0, "failed": 0}), \
                    mock.patch.object(tasks.mail, "check", return_value={"state": "not_configured"}), \
                    mock.patch.object(tasks.backup, "daily", side_effect=OSError("disk full")) as daily:
                self.assertTrue(tasks.run(conn, {**support.CFG}, task))
        daily.assert_called_once()


if __name__ == "__main__":
    unittest.main()
