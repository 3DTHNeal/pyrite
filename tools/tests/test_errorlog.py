"""The log of what broke in the dashboard, or in a run with no window to say it in (#789). It must never hold anything
private: the key, or a word of a posting, a mail or your profile."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import __main__ as entry
from pyrite import cli, dashkey, errorlog, server, store

PRIVATE = "Quillmesh pays $180,000 and Sam Doe wrote to dana@contoso.example"


class Log(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for patcher in (mock.patch.object(dashkey, "PATH", self.root / "Sam Doe" / "dashboard-key"),
                        mock.patch("traceback.print_exc")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def log(self) -> str:
        return errorlog.path().read_text(encoding="utf-8") if errorlog.path().is_file() else ""

    def caught(self, call, *args) -> Exception:
        try:
            call(*args)
        except Exception as err:
            return err
        raise AssertionError("Nothing was raised")

    def assert_private(self) -> None:
        said = self.log()
        for word in (*PRIVATE.split(), dashkey.get(), str(self.root), str(Path.home()), "Sam"):
            if len(word) > 3 and word not in ("pays", "wrote", "and"):
                self.assertNotIn(word, said)


class FromTheDashboard(Log):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path: str) -> tuple[int, dict]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.httpd.server_address[1]}{path}", timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_an_error_is_in_the_log_the_message_names_by_its_type_and_place(self):
        for err in (RuntimeError(PRIVATE), store.sqlite3.OperationalError(f"no such column: {PRIVATE}")):
            with self.subTest(type(err).__name__):
                with mock.patch.object(server.STATE, "get", side_effect=err):
                    status, said = self.get(f"/api/state?asked={PRIVATE.split()[0]}")
                self.assertEqual(status, 500)
                self.assertIn(str(errorlog.path()), said["error"])
                self.assertNotIn(PRIVATE, said["error"])
                self.assertIn(f"  {type(err).__name__}\n", self.log())
                self.assertRegex(self.log(), r"\n    tools/pyrite/server\.py:\d+ in Handler\._get\n")
                self.assert_private()

    def test_with_no_log_to_be_had_the_message_names_the_window(self):
        with mock.patch.object(dashkey, "PATH", self.root / "a file" / "dashboard-key"), \
                mock.patch.object(server.STATE, "get", side_effect=RuntimeError(PRIVATE)):
            (self.root / "a file").write_text("", encoding="utf-8")
            status, said = self.get("/api/state")
        self.assertEqual(status, 500)
        self.assertIn("in the window the dashboard is running in", said["error"])


class FromARun(Log):
    def ends(self, *argv: str, window: bool = True, **modules) -> None:
        with mock.patch.object(sys, "argv", ["pyrite.py", *argv]), mock.patch.dict(sys.modules, modules), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO() if window else None), \
                contextlib.suppress(BaseException):
            entry.run()

    def test_one_that_cant_import_says_so(self):
        self.ends("tailor", "7", "--worker", **{"pyrite.cli": None})
        self.assertIn("A run the dashboard started, `tailor`, ended\n  ModuleNotFoundError\n", self.log())
        self.assertRegex(self.log(), r"\n    tools/pyrite/__main__\.py:\d+ in _run\n")
        self.assert_private()

    def test_a_dashboard_that_cant_start_says_so(self):
        for err in (OSError(PRIVATE), SystemExit(PRIVATE)):
            with self.subTest(type(err).__name__), mock.patch.object(cli, "main", side_effect=err):
                self.ends("serve", "--port", "8790")
                self.assertIn(f"The dashboard ended\n  {type(err).__name__}\n", self.log())
        self.assert_private()

    def test_one_with_a_window_or_that_was_stopped_or_ended_by_itself_writes_nothing(self):
        for argv, err in ((("tailor", "7"), RuntimeError("x")), (("tailor", "7", "--worker"), SystemExit(1)), (("tailor", "7", "--worker"), SystemExit()),
                          (("serve",), KeyboardInterrupt()), (("doctor",), SystemExit("No workspace."))):
            with self.subTest(argv=argv, err=repr(err)), mock.patch.object(cli, "main", side_effect=err):
                self.ends(*argv)
                self.assertEqual(self.log(), "")

    def test_a_scheduled_one_with_no_window_says_so_and_one_in_a_terminal_doesnt(self):
        # pythonw, which Task Scheduler starts them with on Windows, gives a program no streams at all.
        for command in ("sweep", "run"):
            for err in (SystemExit(PRIVATE), RuntimeError(PRIVATE)):
                with self.subTest(command, err=type(err).__name__), mock.patch.object(cli, "main", side_effect=err):
                    self.ends(command)
                    self.assertNotIn(f"`{command}`, ended\n  {type(err).__name__}\n", self.log())
                    self.ends(command, window=False)
                    self.assertIn(f"A run with no window, `{command}`, ended\n  {type(err).__name__}\n", self.log())
        self.assert_private()

    def test_a_scheduled_one_that_was_stopped_or_said_how_it_went_writes_nothing(self):
        for err in (KeyboardInterrupt(), SystemExit(1), SystemExit()):
            with self.subTest(repr(err)), mock.patch.object(cli, "main", side_effect=err):
                self.ends("sweep", window=False)
                self.assertEqual(self.log(), "")

    def test_a_run_of_its_own_process_says_so_too(self):
        # The real thing: started as the dashboard starts one, with its output going nowhere.
        env = {**os.environ, "HOME": str(self.root), "USERPROFILE": str(self.root), "PYRITE_HOME": str(self.root / "none")}
        done = subprocess.run([sys.executable, str(support.CODE_ROOT / "tools" / "pyrite.py"), "tailor", "7", "--worker"], env=env, check=False,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
        self.assertNotEqual(done.returncode, 0)
        said = (self.root / ".config" / "pyrite" / errorlog.NAME).read_text(encoding="utf-8")
        self.assertIn("`tailor`, ended\n  SystemExit\n", said)
        self.assertNotIn(str(self.root), said)


class WhatItHolds(Log):
    def test_only_a_text_of_pyrites_own_is_kept(self):
        with mock.patch.object(store, "NEEDS_SETUP", False):
            own = self.caught(server.make_workspace, {})
        errorlog.note(own, "The dashboard")
        self.assertIn("  ValueError: Pyrite already has a workspace, so setup can't make another.", self.log())
        # Raised in Pyrite with something put into the words, by Python, and by code that isn't Pyrite's.
        for call, args in ((store.get_job, (None, PRIVATE)), (int, (PRIVATE,)), (json.loads, (PRIVATE,))):
            with self.subTest(call):
                errorlog.note(self.caught(call, *args), "The dashboard")
        self.assert_private()

    def test_what_an_error_came_from_is_first(self):
        def fails():
            try:
                int(PRIVATE)
            except ValueError as err:
                raise RuntimeError(PRIVATE) from err
        errorlog.note(self.caught(fails), "The dashboard")
        said = self.log()
        self.assertLess(said.index("  ValueError\n"), said.index("  RuntimeError\n"))
        self.assert_private()

    def test_the_same_one_again_is_written_once_and_another_after_it_is_too(self):
        first, second = self.caught(int, "x"), self.caught(json.loads, "x")
        for err in (first, first, second, first):
            errorlog.note(err, "The dashboard")
        self.assertEqual(self.log().count("The dashboard\n"), 3)

    def test_it_stays_small_with_the_newest_kept_and_is_cut_where_it_is(self):
        def deep(left):
            return deep(left - 1) if left else int(PRIVATE)
        errors = [self.caught(deep, 20), self.caught(json.loads, "x")]
        with mock.patch.object(errorlog, "LIMIT", 6000):
            errorlog.note(errors[0], "The first")
            before = errorlog.path().stat().st_ino
            with open(errorlog.path(), encoding="utf-8"), mock.patch("os.replace", side_effect=AssertionError), \
                    mock.patch("os.rename", side_effect=AssertionError):
                for turn in range(40):
                    self.assertIsNotNone(errorlog.note(errors[turn % 2], f"Turn {turn}"))
                    self.assertLessEqual(errorlog.path().stat().st_size, 6000)
        self.assertEqual(errorlog.path().stat().st_ino, before)
        said = self.log()
        self.assertIn("Turn 39\n", said)
        self.assertNotIn("The first\n", said)
        # Cut between two errors, so each that's left is whole.
        for one in said.strip().split("\n\n"):
            self.assertRegex(one, r"^\d{4}-\d\d-\d\dT\S+ Turn \d+\n  ")

    def test_only_this_account_can_read_it(self):
        errorlog.note(self.caught(int, "x"), "The dashboard")
        if os.name != "nt":  # Windows has no such mode: the folder is the account's own.
            self.assertEqual(errorlog.path().stat().st_mode & 0o777, 0o600)

    def test_its_beside_the_key_outside_the_workspace_so_no_backup_takes_it(self):
        with mock.patch.object(dashkey, "PATH", dashkey.DEFAULT_PATH):
            self.assertEqual(errorlog.path(), dashkey.DEFAULT_PATH.parent / "errors.log")
            self.assertFalse(errorlog.path().resolve().is_relative_to(store.ROOT.resolve()))
        guide = (support.CODE_ROOT / "docs" / "upkeep.md").read_text(encoding="utf-8")
        self.assertIn("~/.config/pyrite/errors.log", guide.split("## Uninstalling")[1])

    def test_doctor_says_where_it_is_and_whether_theres_anything_in_it(self):
        for there in (False, True):
            if there:
                errorlog.note(self.caught(int, "x"), "The dashboard")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
                cli.main(["doctor"])
            self.assertIn(str(errorlog.path()), " ".join(out.getvalue().split()))
            self.assertEqual("None so far." in out.getvalue(), not there)


if __name__ == "__main__":
    unittest.main()
