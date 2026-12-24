"""A workspace whose database is gone, damaged or newer than the code (#753, #797): it's said, no file changes, no copy is
pushed out, the dashboard still opens, and Put back works from it."""
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.

from pyrite import backup, cli, secondcopy, server, store, tasks, workspace

FIRST = datetime(2026, 11, 2, 7, 0)


class Clock(datetime):
    at = FIRST

    @classmethod
    def now(cls, tz=None):
        return cls.at.astimezone(tz) if tz else cls.at


class Lost(unittest.TestCase):
    """A workspace that had a database, with a job in it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "my-job-search"
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        self.db = self.root / "data" / "pyrite.db"
        self.db.parent.mkdir()
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "DB_PATH", self.db),
                        mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
                        mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(cli, "ROOT", self.root)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def job(self, sent=False):
        ts = store.now()
        with closing(store.connect()) as conn:
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at, applied_at)"
                         " VALUES ('greenhouse:acme', ?, 'Acme', 'Engineer', ?, ?, ?, ?, ?)",
                         (os.urandom(4).hex(), ts, ts, "applied" if sent else "new", ts, ts if sent else None))
            conn.commit()

    def files(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes() for path in sorted(self.root.rglob("*")) if path.is_file()}

    def folders(self):
        return {path.relative_to(self.root).as_posix() for path in self.root.rglob("*") if path.is_dir()}

    def jobs(self, path=None):
        with closing(sqlite3.connect(path or self.db)) as conn:
            return conn.execute("SELECT count(*) FROM jobs").fetchone()[0]

    def run_cli(self, *argv):
        """What a command ends with, and everything it said."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                cli.main(list(argv))
                code = 0
            except SystemExit as stop:
                code = stop.code
        return code, f"{out.getvalue()}{err.getvalue()}{code}"


class Missing(Lost):
    def setUp(self):
        super().setUp()
        self.job()
        self.copy = backup.make(self.root)["name"]
        self.db.unlink()

    def test_every_command_says_so_and_makes_no_file(self):
        was = self.files(), self.folders()
        for argv in (["health"], ["queue"], ["discover"], ["sweep"], ["run"], ["rescore"], ["inbox"], ["triage", "1", "--fit", "good", "--reason", "Fits."],
                     ["gaps"], ["status", "1", "applied"], ["brief", "Morning."], ["backup"], ["export", str(self.root.parent / "sent.csv")], ["worksearch"],
                     ["usage"], ["task", "1"], ["job", "1"]):
            with self.subTest(argv[0]):
                code, said = self.run_cli(*argv)
                self.assertNotIn(code, (0, None))
                self.assertIn("database is missing", said)
                self.assertIn(str(self.db), said)
                self.assertIn("pyrite restore", said)
                self.assertIn("Workspace and backup", said)
                self.assertEqual((self.files(), self.folders()), was)

    def test_doctor_says_so_first(self):
        found = support.WORKSPACE_TODOS(self.root, store.load_config())[0]
        self.assertEqual((found["severity"], found["step"]), ("bad", "workspace"))
        self.assertIn("database is missing", found["fix"])

    def test_put_back_works_from_there(self):
        code, said = self.run_cli("restore")
        self.assertIn(self.copy, said)
        code, said = self.run_cli("restore", self.copy)
        self.assertEqual(code, 0, said)
        self.assertEqual(self.jobs(), 1)
        self.assertNotIn("moved aside", said)
        self.assertEqual([path.name for path in self.db.parent.iterdir() if path.is_file()], ["pyrite.db"])
        self.assertEqual([copy["name"] for copy in backup.copies(self.root)], [self.copy])

    def test_what_sqlite_left_beside_the_lost_one_is_never_read_into_the_copy(self):
        for extra in ("-wal", "-journal"):
            with self.subTest(extra):
                left = self.db.with_name(self.db.name + extra)
                left.write_bytes(b"what a lost database hadn't written yet")
                backup.restore(self.root, self.copy)
                self.assertFalse(left.exists())
                kept = [path.read_bytes() for path in self.db.parent.glob(f"pyrite-broken-*{extra}")]
                self.assertEqual(kept, [b"what a lost database hadn't written yet"])
                self.assertEqual(self.jobs(), 1)
                self.db.unlink()

    def test_stopped_at_any_step_put_back_works_when_pressed_again(self):
        real = os.replace
        for stop in range(1, 3):
            steps = []

            def replace(*args, steps=steps, stop=stop):
                steps.append(args)
                if len(steps) == stop:
                    raise KeyboardInterrupt
                return real(*args)
            self.db.with_name("pyrite.db-wal").write_bytes(b"left")
            with self.subTest(stop), mock.patch.object(os, "replace", replace), self.assertRaises(KeyboardInterrupt):
                backup.restore(self.root, self.copy)
            self.assertFalse(self.db.exists())
            with self.assertRaisesRegex(store.Unusable, "missing"):
                store.connect()
            backup.restore(self.root, self.copy)
            self.assertEqual(self.jobs(), 1)
            self.db.unlink()

    def test_seven_mornings_later_the_good_copies_are_still_there(self):
        second = self.root.parent / "usb"
        second.mkdir()
        cfg = {"backup": {"second_folder": str(second)}}
        shutil.rmtree(self.root / backup.FOLDER)
        self.job_back()

        def counts():
            place = next(second.iterdir())
            return [[self.jobs(folder / copy["name"]) for copy in backup.copies_in(folder)] for folder in (self.root / backup.FOLDER, place)]
        with mock.patch.object(backup, "datetime", Clock):
            for day in range(14):
                Clock.at = FIRST + timedelta(days=day)
                if day == 7:
                    self.assertEqual(counts(), [[1] * 7] * 2)
                    self.db.unlink()
                with contextlib.suppress(store.Unusable), closing(store.connect()):
                    pass
                with contextlib.suppress(ValueError):
                    backup.daily(self.root)
                secondcopy.send(self.root, cfg)
        self.assertEqual(counts(), [[1] * 7] * 2)
        self.assertFalse(self.db.exists())
        self.assertFalse((self.root / backup.DAILY_FAILED).exists())

    def job_back(self):
        """The database again, as it was before it went."""
        with mock.patch.object(store, "lost", return_value=""):
            self.job()


class WhatSaysThereWasOne(Lost):
    """An empty database looks just like a lost one, so what's left in the workspace tells them apart."""

    def sent(self):
        folder = self.root / "applications" / "2026-11-acme-engineer" / "sent"
        folder.mkdir(parents=True)
        (folder / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")

    def second(self):
        (self.root / secondcopy.STATE).write_text(json.dumps({"id": "a", "folder": "/media/usb", "at": "2026-11-02T07:00:00+00:00"}),
                                                  encoding="utf-8")

    def test_each_sign(self):
        for name, sign, words in (
                ("a broken one set aside", lambda: self.db.with_name("pyrite-broken-20261102-070000-000000.db").write_bytes(b"x"), "pyrite-broken-"),
                ("changes it hadn't written yet", lambda: self.db.with_name("pyrite.db-wal").write_bytes(b"x"), "no copy"),
                ("a copy in the second folder", self.second, "pyrite restore"),
                ("what was sent", self.sent, "no copy")):
            for empty in (False, True):
                with self.subTest(name, empty=empty):
                    sign()
                    if empty:
                        self.db.write_bytes(b"")  # As a disk that filled, or a sync that didn't finish, leaves one.
                    was = self.files()
                    with self.assertRaises(store.Unusable) as said:
                        store.connect()
                    self.assertIn(words, str(said.exception))
                    self.assertIn("is empty" if empty else "is missing", str(said.exception))
                    self.assertEqual(self.files(), was)
                    shutil.rmtree(self.root / "data")
                    shutil.rmtree(self.root / "applications", ignore_errors=True)
                    self.db.parent.mkdir()

    def test_an_empty_file_is_never_copied_over_good_ones(self):
        self.job()
        backup.make(self.root)
        self.db.write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "is empty"):
            backup.make(self.root)
        self.assertEqual(len(backup.copies(self.root)), 1)
        backup.restore(self.root, backup.copies(self.root)[0]["name"])
        self.assertEqual(self.jobs(), 1)

    def test_a_new_workspace_opens(self):
        def by_hand():
            shutil.rmtree(self.root / "data")

        def with_applications_from_before():  # Put there for seed.toml to name, before Pyrite has run once.
            (self.root / "applications" / "acme").mkdir(parents=True)
            (self.root / "applications" / "acme" / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")

        def being_set_up():
            workspace._start_setup(self.root)

        def set_up_before_a_job_was_found():
            workspace.finish_setup(self.root)

        def a_second_folder_with_nothing_there_yet():
            (self.root / secondcopy.STATE).write_text(json.dumps({"id": "a", "folder": "/media/usb", "at": ""}), encoding="utf-8")

        def another_process_is_making_it():  # As it stands partway through the other's first write.
            self.db.write_bytes(b"")
            self.db.with_name("pyrite.db-journal").write_bytes(b"\xd9\xd5\x05\xf9 cut short")

        def a_note_that_isnt_one():
            (self.root / secondcopy.STATE).write_text("[", encoding="utf-8")
        for make in (by_hand, with_applications_from_before, being_set_up, set_up_before_a_job_was_found,
                     a_second_folder_with_nothing_there_yet, another_process_is_making_it, a_note_that_isnt_one):
            with self.subTest(make.__name__):
                make()
                store.connect().close()
                self.assertEqual(self.jobs(), 0)
                shutil.rmtree(self.root / "data")
                self.db.parent.mkdir()

    def test_the_demo_opens(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            demo = Path(tmp).resolve()
            (demo / "applications" / "acme" / "sent").mkdir(parents=True)
            with mock.patch.object(store, "EXAMPLE_ROOT", demo):
                store.connect(demo / "data" / "pyrite.db").close()


class CopiesOfLess(Lost):
    """A copy with nothing in it never pushes out one that has your jobs, or what you sent."""

    def many(self, days, start=0, kind="daily"):
        with mock.patch.object(backup, "datetime", Clock):
            for day in range(start, start + days):
                Clock.at = FIRST + timedelta(days=day)
                backup.make(self.root, kind)

    def held(self):
        return [self.jobs(self.root / backup.FOLDER / copy["name"]) for copy in backup.copies(self.root)]

    def emptied(self, but=""):
        with closing(store.connect()) as conn:
            conn.execute(f"DELETE FROM jobs {but}")
            conn.commit()

    def test_none_with_jobs_goes_for_one_without(self):
        for kind, most in (("daily", backup.KEEP_DAILY), ("", backup.KEEP), ("auto", backup.KEEP_AUTO)):
            with self.subTest(kind):
                self.job()
                self.many(most, kind=kind)
                self.emptied()
                self.many(most + 3, start=most, kind=kind)
                self.assertEqual(self.held(), [0] * most + [1] * most)
                shutil.rmtree(self.root / backup.FOLDER)

    def test_none_with_what_you_sent_goes_for_one_that_only_has_prospects(self):
        self.job(sent=True)
        self.many(7)
        self.emptied()
        self.job()
        self.many(8, start=7)
        with contextlib.ExitStack() as opened:
            sent = 0
            for copy in backup.copies(self.root):
                conn = opened.enter_context(closing(sqlite3.connect(self.root / backup.FOLDER / copy["name"])))
                sent += conn.execute("SELECT count(*) FROM jobs WHERE applied_at IS NOT NULL").fetchone()[0]
        self.assertEqual(sent, 7)

    def test_otherwise_the_newest_are_kept_as_before(self):
        for sent in (None, False, True):
            with self.subTest(sent=sent):
                store.connect().close()
                if sent is not None:
                    self.job(sent=sent)
                self.many(9)
                self.assertEqual(len(self.held()), 7)
                shutil.rmtree(self.root / backup.FOLDER)

    def test_one_that_cant_be_read_is_left(self):
        self.job()
        self.many(1)
        bad = next((self.root / backup.FOLDER).iterdir())
        bad.write_bytes(b"not a database")
        self.emptied()
        self.many(8, start=1)
        self.assertTrue(bad.exists())


class Unusable(Lost):
    """Each way a database can't be used, and the dashboard served on it."""

    def setUp(self):
        super().setUp()
        self.job()
        self.copy = backup.make(self.root)["name"]

    def missing(self):
        self.db.unlink()

    def empty(self):
        self.db.write_bytes(b"")

    def damaged(self):
        self.db.write_bytes(b"not a database at all" * 400)

    def damaged_inside(self):
        """The jobs table's first page is gone, so the file opens and its version reads."""
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("PRAGMA journal_mode=DELETE")
            size = conn.execute("PRAGMA page_size").fetchone()[0]
            page = conn.execute("SELECT rootpage FROM sqlite_master WHERE name = 'jobs'").fetchone()[0]
            conn.execute("PRAGMA journal_mode=WAL")
        with open(self.db, "r+b") as file:
            file.seek((page - 1) * size)
            file.write(b"\xff" * size)

    def newer(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute(f"PRAGMA user_version = {store.DB_VERSION + 1}")
            conn.commit()

    WAYS = (("missing", "is missing"), ("empty", "is empty"), ("damaged", "file is not a database"),
            ("damaged_inside", "malformed"), ("newer", "A newer Pyrite has used this database"))

    @contextlib.contextmanager
    def serving(self):
        """serve(), as `pyrite serve` runs it, on a port of its own, with its address."""
        made: list = []
        ready = threading.Event()

        def make_server(port):
            httpd = server.DashboardServer(("127.0.0.1", 0), server.Handler)
            made.append(httpd)
            ready.set()
            return httpd
        with mock.patch.object(server, "make_server", make_server), mock.patch.object(server, "IS_EXAMPLE", False), \
                mock.patch.object(server.launch, "restart", return_value=True) as restart, \
                mock.patch.object(server.launch, "supervised", return_value=False), \
                mock.patch.object(server.update, "remember_start"), mock.patch.object(server, "print", create=True) as said, \
                mock.patch.object(server.traceback, "print_exc"):
            failed: list = []

            def run():
                try:
                    server.serve(8790)
                except BaseException as err:
                    failed.append(err)
                    ready.set()
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            ready.wait(30)
            self.assertEqual(failed, [])
            try:
                yield f"http://127.0.0.1:{made[0].server_address[1]}", restart, said
            finally:
                made[0].shutdown()
                thread.join(30)

    def ask(self, url, body=None):
        request = urllib.request.Request(url, headers={"Content-Type": "application/json"},
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())


class Opens(Unusable):
    """The dashboard starts on a database it can't use, says why, changes nothing and puts a copy back (#797)."""

    def test_it_opens_says_why_changes_nothing_and_puts_a_copy_back(self):
        good = self.db.read_bytes()
        for way, words in self.WAYS:
            with self.subTest(way):
                getattr(self, way)()
                was = self.files()
                with self.serving() as (url, restart, said):
                    status, state = self.ask(f"{url}/api/state")
                    self.assertEqual(status, 500)
                    self.assertIn(words, state["error"])
                    self.assertIn("Profile › Workspace and backup", state["error"])
                    self.assertTrue(state["put_back"])
                    self.assertEqual(self.ask(f"{url}/api/profile")[0], 200)
                    status, page = self.ask(f"{url}/api/profile/workspace")
                    self.assertEqual([copy["name"] for copy in page["backups"]["copies"]], [self.copy])
                    self.assertEqual({name: held for name, held in self.files().items() if not name.endswith(("-wal", "-shm"))}, was)
                    status, done = self.ask(f"{url}/api/profile/restore", {"name": self.copy})
                    self.assertEqual((status, done["restored"], done["restarting"]), (200, self.copy, True), done)
                    self.assertEqual(self.jobs(), 1)
                restart.assert_called_once()
                store.connect().close()
                for path in self.db.parent.glob("pyrite*"):
                    path.unlink()
                self.db.write_bytes(good)

    def test_a_restart_or_a_full_disk_isnt_a_reason_to_put_one_back(self):
        for name, broken in (("restart", mock.patch.object(store, "_code_on_disk", return_value=store.DB_VERSION + 1)),
                             ("full", mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError("database or disk is full")))):
            with self.subTest(name), broken:
                self.newer()
                with self.serving() as (url, _, _):
                    status, state = self.ask(f"{url}/api/state")
                self.assertEqual((status, state["put_back"]), (500, False))

    def test_a_busy_database_still_isnt_called_damaged(self):
        with mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError("database is locked")), \
                self.assertRaises(sqlite3.OperationalError):
            server.serve(8790)

    def test_a_command_says_it_too_rather_than_a_traceback(self):
        self.damaged_inside()
        code, said = self.run_cli("queue", "--json")
        self.assertIn("malformed", said)
        self.assertIn("pyrite restore", said)


class OnThePage(Unusable):
    """The same, as a person who only double-clicks the launcher sees it."""

    def test_it_opens_on_put_back_which_brings_it_all_back(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                for way, words in self.WAYS:
                    with self.subTest(way):
                        good = self.db.read_bytes()
                        getattr(self, way)()
                        with self.serving() as (url, _, _), mock.patch.object(tasks, "_facts_still_example", support.FACTS_STILL_EXAMPLE), \
                                mock.patch.object(server, "update_state", return_value={"available": False, "off": True}):
                            page = browser.new_page(viewport={"width": 1400, "height": 1000})
                            broke: list = []
                            page.on("pageerror", lambda err, broke=broke: broke.append(str(err)))
                            page.on("dialog", lambda dialog: dialog.accept())
                            page.goto(url)
                            page.wait_for_selector("#profile-view .profile-copies button")
                            self.assertIn(words, page.inner_text("#status-text"))
                            self.assertTrue(page.url.endswith("#profile/workspace"), page.url)
                            with page.expect_response("**/api/profile/restore") as answer:
                                page.click("#profile-view .profile-copies button")
                            self.assertTrue(answer.value.ok, answer.value.text())
                            page.close()
                            self.assertEqual(broke, [])
                        self.assertEqual(self.jobs(), 1)
                        for path in self.db.parent.glob("pyrite*"):
                            path.unlink()
                        self.db.write_bytes(good)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
