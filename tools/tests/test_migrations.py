"""The database's version: older ones brought up to date once and whole, and one from newer code refused (#246)."""
import errno
import hashlib
import json
import multiprocessing
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest import mock

from support import CODE_ROOT, store

from pyrite import backup, server, update, util
from test_upkeep import damage, zone

FIXTURES = Path(__file__).with_name("fixtures")
# Databases older code made: the oldest in the history, and the last release's.
OLDER = ("database-2026-12-04.sql", "database-0.2.0.sql")


def shape(conn) -> dict[str, set[str]]:
    """Each table's columns, and the indexes, by name."""
    tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    found = {name: {row[1] for row in conn.execute(f"PRAGMA table_info({name})")} for name in tables}
    found["(indexes)"] = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL")}
    return found


def version(path: Path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


def held(path: Path) -> list[str]:
    """Everything in a database but its version."""
    with closing(sqlite3.connect(path)) as conn:
        return list(conn.iterdump())


class Database(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data" / "pyrite.db"
        self.path.parent.mkdir()

    def older(self, name: str = OLDER[-1]) -> Path:
        self.path.unlink(missing_ok=True)
        with closing(sqlite3.connect(self.path)) as conn:
            conn.executescript((FIXTURES / name).read_text(encoding="utf-8"))
        return self.path

    def newer(self) -> Path:
        """One a version of Pyrite after this one has moved forward."""
        store.connect(self.path).close()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute(f"PRAGMA user_version = {store.DB_VERSION + 1}")
        return self.path


class BroughtUpToDate(Database):
    def test_a_new_database_is_at_the_codes_version(self):
        store.connect(self.path).close()
        self.assertEqual(version(self.path), store.DB_VERSION)

    def test_the_version_is_the_last_migrations_number_and_none_is_skipped(self):
        numbers = [number for number, _ in store.MIGRATIONS]
        self.assertEqual(numbers, list(range(1, store.DB_VERSION + 1)))

    def test_an_older_one_ends_the_same_shape_as_a_new_one_with_everything_in_it(self):
        with closing(store.connect(self.path.with_name("new.db"))) as conn:
            wanted = shape(conn)
        for name in OLDER:
            with self.subTest(name):
                self.older(name)
                with closing(store.connect(self.path)) as conn:
                    self.assertEqual(shape(conn), wanted)
                    jobs = {row["id"]: row for row in conn.execute("SELECT * FROM jobs")}
                    self.assertEqual([(row["company"], row["title"], row["status"]) for row in jobs.values()],
                                     [("Tern Logistics Robotics", "Staff Firmware Engineer", "shortlisted"),
                                      ("Quill Robotics", "Controls Lead", "new"),
                                      ("Kestrel Controls", "Robotics Engineer", "new"),
                                      ("Tern Logistics Robotics", "Embedded Lead", "applied")])
                    # Quill was asked for with Tailor this one first. Kestrel was only added, so it's no pick (#539).
                    self.assertEqual([jobs[2]["priority"], jobs[3]["priority"]], [1, 0])
                    self.assertTrue(jobs[1]["fit_reason"].endswith("…"))
                    self.assertEqual([conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                                      for table in ("events", "tasks", "claude_runs", "briefings")], [2, 1, 1, 1])
                self.assertEqual(version(self.path), store.DB_VERSION)

    def test_a_listing_a_job_follows_has_its_link_from_the_job_however_often_the_step_runs(self):
        # Step 3 (#815, #749). A second listing says only what its board does, once it's read again.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("DELETE FROM listings")
            conn.execute("UPDATE jobs SET url = 'https://boards.example/1', workplace = 'hybrid', posting_closed_at = '2026-12-01T00:00:00+00:00' "
                         "WHERE id = 2")
            for source_id in ("(SELECT source_id FROM jobs WHERE id = 2)", "'another city'"):
                conn.execute("INSERT INTO listings (source_key, source_id, job_id, first_seen, last_seen) "
                             f"SELECT source_key, {source_id}, id, first_seen, last_seen FROM jobs WHERE id = 2")
            conn.commit()
        for again in (False, True):
            with self.subTest(again=again), closing(store.connect(self.path)) as conn:
                if again:
                    store._add_left_out(conn)
                self.assertEqual([tuple(row) for row in conn.execute("SELECT url, workplace, closed_at, read_at FROM listings ORDER BY rowid")],
                                 [("https://boards.example/1", "hybrid", "2026-12-01T00:00:00+00:00", None), (None, None, None, None)])
                self.assertEqual({row["left_out"] for row in conn.execute("SELECT left_out FROM jobs")}, {None})

    def test_a_board_read_before_says_when_it_last_listed_something_however_often_the_step_runs(self):
        # Step 5 (#758, #772): from its last good read, or else from the postings seen on it. Mail's row says nothing.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("DELETE FROM source_status")
            conn.executemany("INSERT INTO source_status (source_key, last_ok, last_count) VALUES (?, ?, ?)", (
                ("lever:lists", "2026-12-04T06:00:00+00:00", 7), ("lever:listed", "2026-12-04T06:00:00+00:00", 0),
                ("lever:left-out", "2026-12-04T06:00:00+00:00", 0), ("lever:never", "2026-12-04T06:00:00+00:00", 0),
                ("inbox:imap", "2026-12-04T06:00:00+00:00", 3)))
            conn.execute("INSERT INTO listings (source_key, source_id, job_id, first_seen, last_seen) "
                         "VALUES ('lever:listed', 'a', 1, '2026-11-01T06:00:00+00:00', '2026-12-01T06:00:00+00:00')")
            conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts) VALUES ('lever:left-out', 'b', 'title', '2026-11-20T06:00:00+00:00')")
            conn.commit()
        for again in (False, True):
            with self.subTest(again=again), closing(store.connect(self.path)) as conn:
                if again:
                    store._add_board_record(conn)
                self.assertEqual({row["source_key"]: row["listed_at"] and row["listed_at"][:10] for row in conn.execute("SELECT * FROM source_status")},
                                 {"lever:lists": "2026-12-04", "lever:listed": "2026-12-01", "lever:left-out": "2026-11-20",
                                  "lever:never": None, "inbox:imap": None})
                self.assertEqual({(row["empty_since"], row["missed"], row["workplaces_read"]) for row in conn.execute("SELECT * FROM source_status")}, {(None, None, None)})
                self.assertEqual({row["board_closes_on"] for row in conn.execute("SELECT board_closes_on FROM jobs")}, {None})

    def test_what_you_said_of_a_company_keeps_to_its_name_however_often_the_step_runs(self):
        # Step 5 (#769): the key a name is stored under kept no suffix, wherever it stood, nor "+" and "#".
        self.older()
        rows = (("star group", "Co-Star Group", 1, "co star group"), ("c", "C++ Inc", 0, "c++"), ("tern", "Tern, Inc.", 1, "tern"),
                ("typed for another", "Quill Company Store", 1, "typed for another"))
        with closing(store.connect(self.path)) as conn:
            for key, name, you, _ in rows:
                conn.execute("INSERT INTO companies (key, name, you) VALUES (?, ?, ?)", (key, name, you))
                conn.execute("INSERT INTO company_signs (key, day, kind, created_at) VALUES (?, '2026-12-01', 'other', '2026-12-01')", (key,))
            conn.execute("PRAGMA user_version = 4")
            conn.commit()
        for again in (False, True):
            with self.subTest(again=again), closing(store.connect(self.path)) as conn:
                if again:
                    store._add_board_record(conn)
                self.assertEqual([tuple(row) for row in conn.execute("SELECT key, name, you FROM companies ORDER BY rowid")],
                                 [(key, name, you) for _, name, you, key in rows])
                self.assertEqual([row["key"] for row in conn.execute("SELECT key FROM company_signs ORDER BY id")], [key for *_, key in rows])

    def test_the_day_this_version_first_ran_is_kept_for_the_weeks_counted_before_it(self):
        # Step 5 (#769). A new workspace has no such weeks, nor has one with nothing tracked or logged in it.
        kept = lambda conn: store.get_meta(conn, store.ONE_NAME_FROM)
        with closing(store.connect(self.path)) as conn:
            self.assertIsNone(kept(conn))
        for name, tracked, logged, day in (("jobs", True, False, "2027-01-14"), ("logged", False, True, "2027-01-14"), ("neither", False, False, None)):
            with self.subTest(name):
                self.older()
                with closing(sqlite3.connect(self.path)) as conn:
                    if not tracked:
                        for table in ("events", "listings", "jobs"):
                            conn.execute(f"DELETE FROM {table}")
                    if logged:
                        conn.execute("INSERT INTO work_search (day, kind, created_at) VALUES ('2026-11-02', 'job_fair', '2026-11-02T12:00:00+00:00')")
                    conn.commit()

                class January(date):
                    @classmethod
                    def today(cls):
                        return cls(2027, 1, 14)

                with mock.patch.object(store, "date", January), closing(store.connect(self.path)) as conn:
                    self.assertEqual(kept(conn), day)
                with closing(store.connect(self.path)) as conn:
                    self.assertEqual(kept(conn), day)

    def test_each_jobs_fingerprint_is_worked_out_again_without_its_employers_name_however_often_the_step_runs(self):
        # Step 6 (#769): from the board's text, where that's kept beside one you wrote. One with no fingerprint still has none.
        def before(company: str, title: str, text: str) -> str:
            return hashlib.sha1(re.sub(r"\W+", " ", f"{company}|{title}|{text[:600]}").lower().encode()).hexdigest()
        text, long = "Firmware for test rigs.", "About Tern. " * 80
        rows = (("Tern Logistics", "Controls Lead", text, None, True), ("Tern Logistics, Inc.", "Controls Lead", text, None, True),
                ("Tern", "Lead", "My own notes.", long, True), ("Tern", "Lead", long, "", True), ("Tern", "Lead", None, None, True),
                ("Tern", "Lead", text, None, False))
        self.older()
        with closing(store.connect(self.path)) as conn:
            for at, (company, title, description, board_text, marked) in enumerate(rows):
                conn.execute("INSERT INTO jobs (source_key, source_id, company, title, description, board_text, dedupe_key, first_seen, last_seen) "
                             "VALUES ('lever:marked', ?, ?, ?, ?, ?, ?, '2026-12-01', '2026-12-01')",
                             (str(at), company, title, description, board_text, before(company, title, board_text or description or "") if marked else None))
            conn.execute("PRAGMA user_version = 5")
            conn.commit()
        wanted = [util.dedupe_key("Controls Lead", text)] * 2 + [util.dedupe_key("Lead", long)] * 2 + [util.dedupe_key("Lead", ""), None]
        for again in (False, True):
            with self.subTest(again=again), closing(store.connect(self.path)) as conn:
                if again:
                    store._add_choices_and_listings(conn)
                self.assertEqual([row["dedupe_key"] for row in conn.execute("SELECT dedupe_key FROM jobs WHERE source_key = 'lever:marked' ORDER BY id")], wanted)

    def test_what_step_6_keeps_starts_with_nothing_said_on_an_older_database(self):
        # #764, #775, #873 and #942: NULL is what every reader takes for "never said", so no row may have anything else.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("INSERT INTO listings (source_key, source_id, job_id, first_seen, last_seen) VALUES ('lever:tern', 'x', 1, '2026-12-01', '2026-12-01')")
            conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts) VALUES ('lever:tern', 'y', 'scam', '2026-12-01')")
            conn.commit()
        for again in (False, True):
            with self.subTest(again=again), closing(store.connect(self.path)) as conn:
                if again:
                    store._add_choices_and_listings(conn)
                for table, columns in store.CHOICES_AND_LISTINGS.items():
                    found = conn.execute(f"SELECT {', '.join(name for name, _ in columns)} FROM {table}").fetchall()
                    self.assertTrue(found, table)
                    self.assertEqual({value for row in found for value in row}, {None}, table)

    @unittest.skipUnless(hasattr(time, "tzset"), "Only POSIX can change the time zone of a running Python.")
    def test_the_day_you_applied_is_kept_as_it_was_shown_however_often_the_step_runs(self):
        # Step 6: sent late on January 9 on the west coast, which is the 10th in UTC and further east.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("UPDATE jobs SET status = 'rejected', applied_at = '2027-01-10T07:30:00+00:00', closed_out_at = '2027-01-12T07:30:00+00:00'")
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, applied_at) "
                         "VALUES ('lever:tern', 'odd', 'Tern', 'Lead', '2026-12-01', '2026-12-01', 'last week')")
            conn.commit()
        for where in ("PST8PDT,M3.2.0,M11.1.0", "EST5EDT,M3.2.0,M11.1.0"):
            with self.subTest(where), zone(where), closing(store.connect(self.path)) as conn:
                if where.startswith("E"):
                    store._add_choices_and_listings(conn)
                self.assertEqual({tuple(row) for row in conn.execute("SELECT applied_day, closed_out_day FROM jobs WHERE applied_at IS NOT NULL")},
                                 {("2027-01-09", "2027-01-11"), (None, None)})

    def test_one_that_is_up_to_date_is_only_opened(self):
        store.connect(self.path).close()
        said: list[str] = []
        real = sqlite3.connect

        def traced(*args, **kwargs):
            conn = real(*args, **kwargs)
            conn.set_trace_callback(said.append)
            return conn
        with mock.patch.object(store.sqlite3, "connect", side_effect=traced):
            store.connect(self.path).close()
        self.assertTrue(said)
        self.assertEqual([line for line in said if not line.startswith("PRAGMA")], [])

    def test_steps_run_in_order_once_from_where_the_database_is(self):
        ran: list[int] = []

        def step(number: int):
            def run(conn) -> None:
                ran.append(number)
                conn.execute(f"CREATE TABLE step_{number} (id INTEGER)")
            return run
        store.connect(self.path).close()
        at = store.DB_VERSION
        with mock.patch.object(store, "MIGRATIONS", (*store.MIGRATIONS, (at + 1, step(at + 1)), (at + 2, step(at + 2)))), \
                mock.patch.object(store, "DB_VERSION", at + 2):
            for _ in range(2):
                store.connect(self.path).close()
        self.assertEqual(ran, [at + 1, at + 2])
        self.assertEqual(version(self.path), at + 2)

    def test_no_step_commits_partway(self):
        # A commit inside a step would leave a half-changed database when a later one fails.
        for name in OLDER:
            with self.subTest(name), closing(sqlite3.connect(self.older(name), isolation_level=None)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("BEGIN IMMEDIATE")
                for number, step in store.MIGRATIONS:
                    step(conn)
                    self.assertTrue(conn.in_transaction, f"step {number} ended the transaction")
                conn.rollback()

    def test_one_an_older_pyrite_left_half_changed_is_finished(self):
        # Earlier versions added each column in a change of its own, so one could stop between two.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("ALTER TABLE rejected ADD COLUMN company TEXT")
            conn.execute("ALTER TABLE tasks ADD COLUMN pid TEXT")
            conn.commit()
        with closing(store.connect(self.path)) as conn:
            self.assertLessEqual({"company", "title"}, shape(conn)["rejected"])
            self.assertLessEqual({"pid", "pid_started", "args"}, shape(conn)["tasks"])


class Stopped(Database):
    def test_a_step_that_fails_leaves_the_database_as_it_was(self):
        self.older()
        before = held(self.path)

        def broken(conn) -> None:
            conn.execute("UPDATE jobs SET company = 'gone'")
            raise sqlite3.OperationalError("disk I/O error")
        with mock.patch.object(store, "MIGRATIONS", (*store.MIGRATIONS, (store.DB_VERSION + 1, broken))), \
                mock.patch.object(store, "DB_VERSION", store.DB_VERSION + 1), \
                self.assertRaisesRegex(store.Unusable, "Nothing was changed"):
            store.connect(self.path)
        self.assertEqual((held(self.path), version(self.path)), (before, 0))
        store.connect(self.path).close()  # And the next start does it whole.
        self.assertEqual(version(self.path), store.DB_VERSION)

    def test_a_process_ended_partway_leaves_the_database_as_it_was(self):
        self.older()
        before = held(self.path)
        done = subprocess.run([sys.executable, "-c", (
            "import os, sys\n"
            "from pathlib import Path\n"
            "from pyrite import store\n"
            "def die(conn):\n"
            "    os._exit(9)\n"
            "store.MIGRATIONS = (*store.MIGRATIONS, (store.DB_VERSION + 1, die))\n"
            "store.DB_VERSION += 1\n"
            "store.connect(Path(sys.argv[1]))\n"), str(self.path)],
            env={**os.environ, "PYTHONPATH": str(CODE_ROOT / "tools")}, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 9, done.stderr)
        self.assertEqual((held(self.path), version(self.path)), (before, 0))
        with closing(store.connect(self.path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 4)


class CopiedFirst(Database):
    """Before an update changes a database, a copy of it goes in data/backups, or it isn't changed (#702)."""

    def setUp(self):
        super().setUp()
        self.root = self.path.parents[1]
        self.folder = self.root / backup.FOLDER

    def names(self) -> list[str]:
        return [copy["name"] for copy in backup.copies(self.root)]

    def broken(self):
        """A step after today's that fails, as on a disk that gives out."""
        def step(conn) -> None:
            conn.execute("UPDATE jobs SET company = 'gone'")
            raise sqlite3.OperationalError("disk I/O error")
        both = mock.patch.multiple(store, MIGRATIONS=(*store.MIGRATIONS, (store.DB_VERSION + 1, step)), DB_VERSION=store.DB_VERSION + 1)
        return both

    def refused(self) -> str:
        """What the refusal says, with the database as it was and nothing left half made."""
        before = held(self.path)
        with self.assertRaises(store.Unusable) as raised:
            store.connect(self.path)
        self.assertEqual((held(self.path), version(self.path)), (before, 0))
        said = str(raised.exception)
        self.assertIn("Nothing was changed.", said)
        self.assertNotRegex(said, r"Errno|WinError")
        return said

    def test_a_copy_of_it_as_it_was_is_there(self):
        for name in OLDER:
            with self.subTest(name):
                self.older(name)
                before, had = held(self.path), self.names()
                store.connect(self.path).close()
                self.assertEqual(version(self.path), store.DB_VERSION)
                (made,) = set(self.names()) - set(had)
                self.assertTrue(made.endswith("-auto.db"))
                self.assertEqual((held(self.folder / made), version(self.folder / made)), (before, 0))
                self.assertEqual(sorted(path.name for path in self.folder.iterdir()), sorted(self.names()))

    def test_only_an_older_database_of_a_workspaces_own_is_copied(self):
        with mock.patch.object(backup, "make", side_effect=AssertionError("copied")):
            store.connect(self.path).close()  # A new one.
            store.connect(self.path).close()  # One that's up to date.
            aside = self.older().rename(self.path.with_name("other.db"))
            store.connect(aside).close()
            self.older()
            with mock.patch.object(store, "EXAMPLE_ROOT", self.root.resolve()):  # The demo's.
                store.connect(self.path).close()
        self.assertFalse(self.folder.exists())

    def test_it_isnt_changed_while_the_copy_cant_be_made(self):
        self.older()
        self.folder.write_text("in the way", encoding="utf-8")
        said = self.refused()
        self.assertIn(str(self.path), said)
        self.assertIn(str(self.folder), said)
        self.folder.unlink()
        store.connect(self.path).close()  # And once it can, the next start does it.
        self.assertEqual((version(self.path), len(self.names())), (store.DB_VERSION, 1))

    def test_what_stopped_the_copy_is_said_in_plain_words(self):
        self.older()

        def sqlite(text, code):
            err = sqlite3.OperationalError(text)
            err.sqlite_errorcode = code
            return err
        for error, said in ((OSError(errno.ENOSPC, "No space left on device"), "is full.*Free some space"),
                            (sqlite("database or disk is full", sqlite3.SQLITE_FULL), "is full.*Free some space"),
                            (PermissionError(errno.EACCES, "Access is denied"), "can't write in"),
                            (OSError(errno.EROFS, "Read-only file system"), "can't write in"),
                            (sqlite("unable to open database file", sqlite3.SQLITE_CANTOPEN), "can't write in")):
            with self.subTest(error=str(error)), mock.patch.object(backup.sqlite3, "connect", side_effect=self.failing(error)):
                self.assertRegex(self.refused(), said)
            self.assertEqual(list(self.folder.iterdir()), [])  # Nor what SQLite leaves beside one: a page asks again and again.

    def failing(self, error):
        real = sqlite3.connect

        def connect(target, *args, **kwargs):
            if str(target).endswith(".partial"):
                Path(f"{target}-journal").write_bytes(b"left by a full disk")
                raise error
            return real(target, *args, **kwargs)
        return connect

    def test_a_damaged_one_is_said_to_be_and_left_alone(self):
        self.older()
        damage(self.path)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(store.Unusable, r"(?s)damaged.*Put back a copy.*pyrite restore"):
            store.connect(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_an_update_that_keeps_failing_makes_one_copy_and_pushes_out_none(self):
        # A dashboard asks every few seconds, so ten more copies would be every one Pyrite had made.
        store.connect(self.path).close()
        for _ in range(backup.KEEP_AUTO):
            backup.make(self.root, "auto")
        had = self.names()
        self.path.unlink()
        self.older()
        for _ in range(3):
            with self.broken(), self.assertRaises(store.Unusable):
                store.connect(self.path)
        made = self.names()
        self.assertEqual((len(made), made[1:]), (len(had) + 1, had))
        self.assertEqual(version(self.path), 0)
        with closing(sqlite3.connect(self.path)) as conn:  # As older code still running does.
            conn.execute("UPDATE jobs SET company = 'Quill' WHERE id = 1")
            conn.commit()
        store.connect(self.path).close()
        self.assertEqual(len(self.names()), len(made) + 1)  # It had changed, so that's another copy.

    def test_putting_back_an_older_copy_makes_no_second_copy_of_it(self):
        self.older()
        copy = backup.make(self.root)["name"]
        store.connect(self.path).close()
        self.assertEqual(self.names(), [copy])  # The one you had just made is the copy.
        for number in range(1, 4):
            backup.restore(self.root, copy)
            store.connect(self.path).close()
            self.assertEqual(version(self.path), store.DB_VERSION)
            self.assertEqual(len(self.names()), 1 + number)  # Put back's own, of the database it replaced.

    def test_putting_one_back_never_deletes_it_for_the_copy_before_an_update(self):
        self.older()
        for _ in range(backup.KEEP_AUTO):
            backup.make(self.root, "auto")
        oldest = self.names()[-1]
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("DELETE FROM events")
            conn.commit()
        backup.restore(self.root, oldest)
        self.assertIn(oldest, self.names())

    def test_a_write_going_is_waited_for_and_in_the_copy(self):
        self.older()
        with closing(sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)) as other:
            other.execute("BEGIN IMMEDIATE")
            other.execute("UPDATE jobs SET company = 'Written last' WHERE id = 1")
            done = threading.Timer(0.4, other.commit)
            done.start()
            self.addCleanup(done.join)
            store.connect(self.path).close()
        with closing(sqlite3.connect(self.folder / self.names()[0])) as conn:
            self.assertEqual(conn.execute("SELECT company FROM jobs WHERE id = 1").fetchone()[0], "Written last")

    def test_what_is_only_in_the_write_ahead_log_is_in_the_copy(self):
        # As a computer that stopped leaves one: every older workspace's database is in WAL mode.
        self.older()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("UPDATE jobs SET company = 'In the log' WHERE id = 1")
            conn.commit()
            store.connect(self.path).close()
        with closing(sqlite3.connect(self.folder / self.names()[0])) as conn:
            self.assertEqual(conn.execute("SELECT company FROM jobs WHERE id = 1").fetchone()[0], "In the log")
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)

    def test_a_command_says_it_in_a_line(self):
        (self.root / "profile").mkdir()
        (self.root / "profile" / "search.toml").write_bytes((CODE_ROOT / "example/profile/search.toml").read_bytes())
        self.older()
        self.folder.write_text("in the way", encoding="utf-8")
        done = subprocess.run([sys.executable, str(CODE_ROOT / "tools/pyrite.py"), "queue"], capture_output=True, text=True,
                              encoding="utf-8", env={**os.environ, "PYRITE_HOME": str(self.root)}, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Pyrite was updated", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


def _open(path: str, start, answers) -> None:
    start.wait()
    try:
        with closing(store.connect(Path(path))) as conn:
            answers.put(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
    except Exception as err:
        answers.put(repr(err))


class AtOnce(Database):
    def opened(self, count: int = 6) -> list:
        """What each of several processes that open the database at the same moment finds."""
        ctx = multiprocessing.get_context("spawn")
        start, answers = ctx.Event(), ctx.Queue()
        workers = [ctx.Process(target=_open, args=(str(self.path), start, answers)) for _ in range(count)]
        for worker in workers:
            worker.start()
        start.set()
        found = [answers.get(timeout=60) for _ in workers]
        for worker in workers:
            worker.join(60)
            worker.close()
        answers.close()
        answers.join_thread()
        return found

    def test_processes_that_open_an_older_one_together_all_get_it(self):
        self.older()
        self.assertEqual(self.opened(), [4] * 6)
        self.assertEqual(len(backup.copies(self.path.parents[1])), 1)
        with closing(store.connect(self.path)) as conn:
            # Brought up to date once: a second pass would mark the cut reason twice.
            self.assertEqual(conn.execute("SELECT length(fit_reason) FROM jobs WHERE id = 1").fetchone()[0], 301)

    def test_a_write_going_before_the_journal_is_set_is_waited_for(self):
        # As when two open a new database together: SQLite answers "locked" at once here, whatever the timeout.
        store.connect(self.path).close()
        with closing(sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)) as other:
            other.execute("PRAGMA journal_mode=DELETE")
            other.execute("BEGIN IMMEDIATE")
            done = threading.Timer(0.4, other.rollback)
            done.start()
            self.addCleanup(done.join)
            with closing(store.connect(self.path)) as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_processes_that_open_none_together_make_one(self):
        self.assertEqual(self.opened(), [0] * 6)
        self.assertEqual(version(self.path), store.DB_VERSION)


class Newer(Database):
    def refused(self) -> str:
        with self.assertRaises(store.Newer) as raised:
            store.connect(self.path)
        return str(raised.exception)

    def test_one_from_a_newer_pyrite_is_refused_and_left_alone(self):
        self.newer()
        before = self.path.read_bytes()
        said = self.refused()
        self.assertEqual(self.path.read_bytes(), before)
        for words in ("newer Pyrite", str(self.path), "git pull", "pyrite restore", "Nothing was changed."):
            self.assertIn(words, said)

    def test_it_is_refused_before_its_journal_changes(self):
        self.newer()
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
        before = self.path.read_bytes()
        self.refused()
        self.assertEqual(self.path.read_bytes(), before)

    def test_one_moved_on_while_this_waited_for_it_is_refused_too(self):
        # Another process, on newer code, held the database while this one read it as older.
        self.older()
        seen = iter((0, store.DB_VERSION + 1))
        with mock.patch.object(store, "version", side_effect=lambda conn: next(seen)):
            self.refused()
        self.assertEqual(version(self.path), 0)

    def test_code_that_was_updated_under_a_running_process_says_to_start_again(self):
        self.newer()
        with mock.patch.object(store, "_code_on_disk", return_value=store.DB_VERSION + 1):
            said = self.refused()
        self.assertIn("Restart to update", said)
        self.assertIn("pyrite stop", said)
        self.assertNotIn("git pull", said)

    def test_the_codes_version_is_read_from_its_file(self):
        self.assertEqual(store._code_on_disk(), store.DB_VERSION)
        self.assertRegex((CODE_ROOT / "tools/pyrite/store.py").read_text(encoding="utf-8"),
                         re.compile(rf"^DB_VERSION = {store.DB_VERSION}$", re.M))

    def test_a_command_says_it_in_a_line(self):
        home = self.path.parents[1]
        (home / "profile").mkdir()
        (home / "profile" / "search.toml").write_bytes((CODE_ROOT / "example/profile/search.toml").read_bytes())
        self.newer()
        done = subprocess.run([sys.executable, str(CODE_ROOT / "tools/pyrite.py"), "queue"], capture_output=True, text=True,
                              encoding="utf-8", env={**os.environ, "PYRITE_HOME": str(home)}, timeout=60)
        self.assertEqual(done.returncode, 1)
        self.assertIn("newer Pyrite", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class PutBack(Database):
    def setUp(self):
        super().setUp()
        self.root = self.path.parents[1]

    def test_an_older_copy_put_back_is_brought_up_to_date_by_the_next_connection(self):
        self.older()
        copy = backup.make(self.root)["name"]
        with closing(store.connect(self.path)) as running:  # As a dashboard that's still open.
            running.execute("DELETE FROM jobs WHERE id = 3")
            running.commit()
        backup.restore(self.root, copy)
        self.assertEqual(version(self.path), 0)
        with closing(store.connect(self.path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 4)
            self.assertIn("closes_on", shape(conn)["jobs"])
        self.assertEqual(version(self.path), store.DB_VERSION)

    def test_a_copy_from_a_newer_pyrite_is_not_put_back(self):
        self.newer()
        copy = backup.make(self.root)["name"]
        self.path.unlink()
        self.older()
        before = held(self.path)
        with self.assertRaisesRegex(ValueError, "newer Pyrite.*Nothing was changed"):
            backup.restore(self.root, copy)
        self.assertEqual(held(self.path), before)

    def test_an_older_copy_goes_back_over_one_a_newer_pyrite_moved_on(self):
        # What the refusal offers, so it has to work while the database itself is refused.
        self.older()
        copy = backup.make(self.root)["name"]
        self.newer()
        done = backup.restore(self.root, copy)
        self.assertEqual((done["set_aside"], version(self.path)), ("", 0))
        with closing(store.connect(self.path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 4)
        self.assertEqual(version(self.root / "data" / "backups" / done["saved_first"]["name"]), store.DB_VERSION + 1)


class OpenDashboard(Database):
    """A dashboard still open on the old code after newer code moved its database on."""

    MOVED = {"from": "aaa", "to": "bbb"}

    def setUp(self):
        super().setUp()
        self.newer()
        for patcher in (mock.patch.object(store, "DB_PATH", self.path),
                        mock.patch.object(store, "_code_on_disk", return_value=store.DB_VERSION + 1),
                        mock.patch.object(update, "moved", side_effect=lambda: dict(self.MOVED))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.httpd = server.make_server(0)
        serving = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05})
        serving.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(serving.join, 5)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path: str, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_address[1]}{path}",
                                         json.dumps(body).encode() if body is not None else None,
                                         {"Content-Type": "application/json"} if body is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_every_page_says_to_restart(self):
        for path in ("/api/state", "/api/job/1", "/api/industries"):
            with self.subTest(path):
                status, said = self.call(path)
                self.assertEqual((status, said["newer"]), (500, True))
                self.assertIn("Restart to update", said["error"])

    def test_the_restart_it_asks_for_works(self):
        asked = threading.Event()  # It restarts once it has answered, so the answer can get here first.
        with mock.patch.object(self.httpd, "restart_soon", side_effect=asked.set):
            status, said = self.call("/api/restart", {})
            self.assertTrue(asked.wait(5))
        self.assertEqual((status, said["restarting"]), (200, True))

    def test_an_update_can_still_be_seen_and_taken(self):
        asked = threading.Event()
        found = {"available": True, "behind": 1, "current": "aaa", "why_not": None, "switch": False, "changes": []}
        with mock.patch.object(update, "check", return_value=dict(found)), \
                mock.patch.object(update, "apply", return_value={"from": "aaa", "to": "bbb"}) as apply, \
                mock.patch.object(self.httpd, "restart_soon", side_effect=asked.set):
            self.assertEqual(self.call("/api/update")[0], 200)
            self.assertEqual(self.call("/api/update", {})[0], 200)
            self.assertTrue(asked.wait(5))
        apply.assert_called_once()

    def test_an_open_page_says_so_and_offers_the_restart(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        now = {"moved": None}
        with mock.patch.object(update, "moved", side_effect=lambda: now["moved"]), \
                mock.patch.object(update, "check", return_value={"available": False, "behind": 0, "current": "aaa"}), \
                sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{self.httpd.server_address[1]}/")
                page.wait_for_function("() => typeof updateInfo === 'object' && updateInfo")
                self.assertTrue(page.locator("#update-open").is_hidden())
                now["moved"] = dict(self.MOVED)
                page.evaluate("() => refresh()")
                page.wait_for_selector("#update-open:text-is('Restart to update')")
                self.assertIn("Press Restart to update", page.locator("#sweep").text_content())
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
