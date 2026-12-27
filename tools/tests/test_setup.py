"""First-run setup: the dashboard opening on making a workspace when nothing names one, and a new workspace needing no
codes until its required Profile sections are set."""
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import cli, confirm, dashkey, launch, notify, profile, server, steps, store, workspace


class NothingNamed(unittest.TestCase):
    def test_only_no_pyrite_home_and_no_pointer_is_nothing_named(self):
        with tempfile.TemporaryDirectory() as folder:
            pointer = Path(folder) / ".pyrite-home"
            with mock.patch.object(store, "HOME_POINTER", pointer):
                with mock.patch.dict(os.environ, {"PYRITE_HOME": ""}):
                    self.assertTrue(store.nothing_named())
                    pointer.write_text("# a note, and no path\n", encoding="utf-8")
                    self.assertTrue(store.nothing_named())
                    pointer.write_text(f"{folder}\n", encoding="utf-8")
                    self.assertFalse(store.nothing_named())
                pointer.unlink()
                with mock.patch.dict(os.environ, {"PYRITE_HOME": folder}):
                    self.assertFalse(store.nothing_named())


class Commands(unittest.TestCase):
    """With nothing named, the dashboard starts so it can open on setup. Everything else that writes still refuses."""

    def run_cli(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(store, "IS_EXAMPLE", True):
            cli.main(list(argv))

    def test_serve_and_open_start_the_dashboard_on_setup(self):
        # The parser is built on each run, so it picks these up.
        with mock.patch.object(store, "NEEDS_SETUP", True), mock.patch.object(cli, "cmd_serve") as serve, \
                mock.patch.object(cli, "cmd_open") as opened:
            self.run_cli("serve")
            self.run_cli("open")
        serve.assert_called_once()
        opened.assert_called_once()

    def test_with_the_example_named_on_purpose_serve_still_refuses(self):
        with mock.patch.object(store, "NEEDS_SETUP", False), self.assertRaises(SystemExit) as caught:
            self.run_cli("serve")
        self.assertIn("No workspace is set", str(caught.exception.code))

    def test_commands_that_write_still_refuse_with_nothing_named(self):
        with mock.patch.object(store, "NEEDS_SETUP", True), self.assertRaises(SystemExit) as caught:
            self.run_cli("discover")
        self.assertIn("No workspace is set", str(caught.exception.code))


class Launching(unittest.TestCase):
    def env(self, home=None):
        with mock.patch.object(launch.subprocess, "Popen") as popen:
            launch.start(8790, home)
        return popen.call_args.kwargs["env"]

    def test_with_nothing_named_the_dashboard_starts_with_nothing_named(self):
        # Naming the example would open the demo, not setup.
        with mock.patch.object(launch, "NEEDS_SETUP", True), mock.patch.dict(os.environ, {"PYRITE_HOME": ""}):
            self.assertNotIn("PYRITE_HOME", self.env())

    def test_a_workspace_just_made_is_named_whole(self):
        made = Path(tempfile.gettempdir()) / "my-job-search"
        with mock.patch.object(launch, "NEEDS_SETUP", True):
            self.assertEqual(self.env(made)["PYRITE_HOME"], str(made))

    def test_otherwise_the_workspace_in_use_is_named(self):
        with mock.patch.object(launch, "NEEDS_SETUP", False):
            self.assertEqual(self.env()["PYRITE_HOME"], str(launch.ROOT))

    def test_serve_comes_back_on_the_workspace_setup_made(self):
        made = Path(tempfile.gettempdir()) / "my-job-search"
        stopped = mock.Mock(restarting=True, restart_home=made)
        with mock.patch.object(server, "make_server", return_value=stopped), \
                mock.patch.object(launch, "restart", return_value=True) as restart, \
                mock.patch("builtins.print") as said:
            server.serve(8790)
        restart.assert_called_once_with(8790, made)
        self.assertIn(str(made), said.call_args_list[1].args[0])


class MakingAWorkspace(unittest.TestCase):
    """The page's Make your workspace, which makes one as `pyrite init` does, but only while nothing names one."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        # Resolved, as the real code folder is: macOS's /var is /private/var, and Windows can shorten a name to RUNNER~1.
        self.base = Path(tmp.name).resolve()
        # A stand-in code folder inside the temporary one, so "../mine" lands beside it and never beside the real one.
        self.code = self.base / "pyrite"
        self.code.mkdir()
        self.pointer = self.code / ".pyrite-home"
        for patcher in (mock.patch.object(store, "CODE_ROOT", self.code), mock.patch.object(store, "HOME_POINTER", self.pointer),
                        mock.patch.object(store, "NEEDS_SETUP", True), mock.patch.dict(os.environ, {"PYRITE_HOME": ""})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, body):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/setup", method="POST",
                                         headers={"Content-Type": "application/json"}, data=json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_the_page_is_told_where_to_suggest(self):
        info = server.setup_info()
        self.assertEqual(info["suggested"], str(self.base / "my-job-search"))
        self.assertEqual(info["code_folder"], str(self.code))
        with mock.patch.object(store, "NEEDS_SETUP", False):
            self.assertIsNone(server.setup_info())

    def test_makes_a_blank_workspace_beside_the_code_folder_and_points_at_it(self):
        status, said = self.post({"folder": "../mine", "name": "Sam Doe", "start": "blank", "git": False})
        mine = (self.base / "mine").resolve()
        self.assertEqual(status, 200, said)
        self.assertEqual(said["folder"], str(mine))
        # A plain server can't restart itself, so the page is told to restart it.
        self.assertFalse(said["restarting"])
        self.assertTrue((mine / "profile" / "search.toml").is_file())
        self.assertNotIn("Alex Rivera", (mine / "profile" / "facts.md").read_text(encoding="utf-8"))
        self.assertEqual(self.pointer.read_text(encoding="utf-8").strip(), str(mine))
        self.assertTrue(workspace.setting_up(mine))
        self.assertTrue(any("Made a workspace" in line for line in said["told"]))

    def test_the_example_start_copies_the_example(self):
        status, said = self.post({"folder": str(self.base / "mine"), "name": "Sam Doe", "start": "example"})
        self.assertEqual(status, 200, said)
        self.assertIn("Sam Doe", (self.base / "mine" / "profile" / "resume.md").read_text(encoding="utf-8"))

    def test_the_update_check_is_asked_once_and_the_answer_is_kept(self):
        # #566: making a workspace says Pyrite asks GitHub once an hour, and whichever answer you give is written down,
        # so nothing asks again and a later default can't change it.
        for updates, kept in ((True, True), (False, False)):
            with self.subTest(updates=updates):
                folder = self.base / f"mine-{updates}"
                status, said = self.post({"folder": str(folder), "name": "Sam Doe", "start": "blank", "updates": updates})
                self.assertEqual(status, 200, said)
                text = (folder / "profile" / "search.toml").read_text(encoding="utf-8")
                self.assertIs(tomllib.loads(text)["dashboard"]["check_updates"], kept)
                self.assertTrue(any("GitHub" in line for line in said["told"]), said["told"])
                self.pointer.unlink()
        status, said = self.post({"folder": str(self.base / "odd"), "name": "Sam Doe", "start": "blank", "updates": "yes"})
        self.assertEqual(status, 400)
        self.assertFalse((self.base / "odd").exists())

    def test_the_setup_dialog_asks_about_the_update_check(self):
        page = (server.STATIC / "index.html").read_text(encoding="utf-8")
        dialog = page[page.index('<dialog id="setup-dialog"'):page.index("</dialog>", page.index('<dialog id="setup-dialog"'))]
        self.assertIn('name="setup-updates"', dialog)
        self.assertIn("once an hour", dialog)
        self.assertIn("GitHub sees your IP address", dialog)
        self.assertIn("updates:", (server.STATIC / "app.js").read_text(encoding="utf-8").split('$("setup-form")')[1][:900])

    def test_the_first_words_say_what_pyrite_does_before_they_ask_for_a_folder(self):
        page = (server.STATIC / "index.html").read_text(encoding="utf-8")
        dialog = page[page.index('<dialog id="setup-dialog"'):page.index("</dialog>", page.index('<dialog id="setup-dialog"'))]
        does, asks = "has Claude write a resume and letter for the jobs that fit you", "First, a private folder on this computer"
        self.assertIn(does, dialog)
        self.assertLess(dialog.index(does), dialog.index(asks))
        self.assertLess(dialog.index(asks), dialog.index('id="setup-name"'))
        self.assertIn("find jobs and write your resumes", server.INBOX_CAUSES["Finish setup"])

    def test_what_init_refuses_is_refused_and_nothing_is_made(self):
        for body, says in (
            ({"folder": "inside", "name": "Sam Doe", "start": "blank"}, "inside Pyrite's code folder"),
            ({"folder": "../mine", "name": "Your Name", "start": "blank"}, "placeholder"),
            ({"folder": "../mine", "name": " ", "start": "blank"}, "Give your name"),
            ({"folder": "", "name": "Sam Doe", "start": "blank"}, "which folder"),
            ({"folder": "../mine", "name": "Sam Doe", "start": "copy"}, "blank files or from the example"),
            ({"folder": "../mine", "name": "Sam Doe", "start": "blank", "git": "yes"}, "blank files or from the example"),
            ({"folder": "../mi\nne", "name": "Sam Doe", "start": "blank"}, "line breaks"),
            ({"folder": ["../mine"], "name": "Sam Doe", "start": "blank"}, "which folder"),
        ):
            with self.subTest(body):
                status, said = self.post(body)
                self.assertEqual(status, 400)
                self.assertIn(says, said["error"])
        self.assertFalse((self.base / "mine").exists())
        self.assertFalse((self.code / "inside").exists())
        self.assertFalse(self.pointer.exists())

    def test_what_the_page_is_told_never_needs_a_terminal(self):
        # #306: the page showed `pyrite init`'s own words, such as --name "Sam Doe", --use and "leave out --git".
        blocker = self.base / "notes.txt"
        blocker.write_text("x", encoding="utf-8")
        for change, says in (({"folder": "<your folder>"}, "Put the folder you want"), ({"name": "Your Name"}, "Use your own name"),
                             ({"folder": "inside"}, "Make your workspace outside it"), ({"folder": "../notes.txt"}, "is a file"),
                             ({"folder": "../notes.txt/deeper"}, "Name a folder you can write to")):
            with self.subTest(change):
                status, said = self.post({"folder": "../mine", "name": "Sam Doe", "start": "blank", **change})
                self.assertEqual(status, 400, said)
                self.assertIn(says, said["error"])
                self.assertNotRegex(said["error"], r"--\w|`|pyrite init|this repository")
                self.assertNotIn("workspace", said)
        with mock.patch.object(workspace.shutil, "which", return_value=None):
            status, said = self.post({"folder": "../mine", "name": "Sam Doe", "start": "blank", "git": True})
        self.assertEqual(status, 400)
        self.assertNotIn("--git", said["error"])
        self.assertFalse((self.base / "mine").exists())

    def test_a_folder_that_is_a_workspace_already_can_be_used_as_it_is(self):
        # #306: one copied from another computer could only be pointed at from a terminal.
        mine = self.base / "mine"
        workspace.create(str(mine), "Sam Doe", blank=True)
        self.pointer.unlink()
        facts = (mine / "profile" / "facts.md").read_bytes()
        body = {"folder": "../mine", "name": "Sam Doe", "start": "example", "updates": False}
        status, said = self.post(body)
        self.assertEqual((status, said.get("workspace")), (400, str(mine)))
        self.assertIn("already holds a workspace", said["error"])
        self.assertNotRegex(said["error"], r"--\w|`")
        self.assertFalse(self.pointer.exists())
        # Used as it is, so nothing the form asks matters, the name least of all.
        status, said = self.post({"folder": "../mine", "use": True})
        self.assertEqual(status, 200, said)
        self.assertEqual((said["folder"], said["used"]), (str(mine), True))
        self.assertEqual(self.pointer.read_text(encoding="utf-8").strip(), str(mine))
        self.assertEqual((mine / "profile" / "facts.md").read_bytes(), facts)
        self.assertNotIn("check_updates = false", (mine / "profile" / "search.toml").read_text(encoding="utf-8"))

    def test_only_a_whole_workspace_can_be_used(self):
        (self.base / "half" / "profile").mkdir(parents=True)
        for body in ({"folder": "../half", "name": "Sam Doe", "start": "blank"}, {"folder": "../half", "use": True},
                     {"folder": "../nothing", "use": True}, {"folder": "../half", "use": "yes"}):
            with self.subTest(body):
                status, said = self.post(body)
                self.assertEqual(status, 400, said)
                self.assertNotIn("workspace", said)
                self.assertNotRegex(said["error"], r"--\w|`")
        self.assertFalse(self.pointer.exists())
        self.assertFalse((self.base / "nothing").exists())
        with mock.patch.object(store, "NEEDS_SETUP", False):
            self.assertEqual(self.post({"folder": "../half", "use": True})[0], 400)

    def test_one_named_since_the_page_opened_stops_setup_too(self):
        # #823: `pyrite init` in a terminal, with setup's page open, and the page then made a second one.
        self.assertIsNotNone(server.setup_info())
        workspace.create(str(self.base / "first"), "Sam Doe", blank=True)
        named = self.pointer.read_text(encoding="utf-8")
        self.assertIsNone(server.setup_info())
        for body in ({"folder": "../mine", "name": "Sam Doe", "start": "blank"}, {"folder": "../first", "use": True}):
            with self.subTest(body):
                status, said = self.post(body)
                self.assertEqual(status, 400, said)
                self.assertIn("`pyrite open`", said["error"])
        self.assertFalse((self.base / "mine").exists())
        self.assertEqual(self.pointer.read_text(encoding="utf-8"), named)
        # One that can't be read may name one.
        with mock.patch.object(store, "nothing_named", side_effect=SystemExit("can't be read")):
            self.assertIsNone(server.setup_info())

    def test_once_a_workspace_is_named_setup_makes_nothing(self):
        with mock.patch.object(store, "NEEDS_SETUP", False):
            status, said = self.post({"folder": "../mine", "name": "Sam Doe", "start": "blank"})
        self.assertEqual(status, 400)
        self.assertIn("already has a workspace", said["error"])
        self.assertFalse((self.base / "mine").exists())

    def test_a_page_from_elsewhere_cant_make_one(self):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/setup", method="POST",
                                         headers={"Content-Type": "application/json", "Origin": "https://evil.test"},
                                         data=b'{"folder": "../mine", "name": "Sam Doe", "start": "blank"}')
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=30)
        caught.exception.close()
        self.assertEqual(caught.exception.code, 403)
        self.assertFalse((self.base / "mine").exists())


class InitSaysTheUpdateCheck(unittest.TestCase):
    """`pyrite init` says once that Pyrite asks GitHub for a newer version, and --no-update-check turns it off (#566)."""

    def make(self, *flags):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / "search"
        out = io.StringIO()
        with mock.patch.object(store, "HOME_POINTER", Path(tmp.name) / ".pyrite-home"), \
                mock.patch.dict(os.environ, {"PYRITE_HOME": ""}), contextlib.redirect_stdout(out):
            cli.main(["init", str(folder), "--name", "Sam Doe", "--blank", *flags])
        return out.getvalue(), tomllib.loads((folder / "profile" / "search.toml").read_text(encoding="utf-8"))

    def test_left_on_it_says_so_and_how_to_turn_it_off(self):
        said, cfg = self.make()
        self.assertIn("asks GitHub once an hour", said)
        self.assertIn("check_updates = false", said)
        self.assertIn("Settings › Dashboard › Updates", said)
        self.assertNotEqual(cfg.get("dashboard", {}).get("check_updates"), False)

    def test_turned_off_its_written_down_and_said(self):
        said, cfg = self.make("--no-update-check")
        self.assertIs(cfg["dashboard"]["check_updates"], False)
        self.assertIn("never asks GitHub", said)


class SlowToSay(unittest.TestCase):
    def test_a_busy_windows_computer_has_time_to_say_what_a_process_is(self):
        def run(_command, timeout, **_):
            if timeout < 40:
                raise subprocess.TimeoutExpired("powershell", timeout)
            return subprocess.CompletedProcess([], 0, "python.exe tools/pyrite.py serve --port 8765", "")

        with mock.patch.object(launch.sys, "platform", "win32"), mock.patch.object(launch.subprocess, "run", run):
            self.assertTrue(launch.is_dashboard(4321))


class TwoWorkspaces(unittest.TestCase):
    """#823's own steps, each with a process of its own, in a copy of the code that nothing names a workspace for."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.code = self.base / "pyrite"
        skip = shutil.ignore_patterns("__pycache__", "tests", "data", "shots")
        for part in ("tools", "example"):
            shutil.copytree(support.CODE_ROOT / part, self.code / part, ignore=skip)
        self.env = {name: value for name, value in os.environ.items() if not name.startswith("PYRITE")}
        self.env |= {"HOME": str(self.base), "USERPROFILE": str(self.base), notify.QUIET: "1"}
        # A dashboard of its own looks some things up, and nothing here may leave this computer.
        self.env |= {name: "http://127.0.0.1:9" for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY")}
        patcher = mock.patch.object(dashkey, "PATH", self.base / ".config" / "pyrite" / "dashboard-key")
        patcher.start()
        self.addCleanup(patcher.stop)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.addCleanup(self.launch, "launch.stop_dashboard({port})")

    def python(self, *args):
        done = subprocess.run([sys.executable, *args], cwd=self.code / "tools", env=self.env, check=False, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def launch(self, call):
        return self.python("-c", "from pyrite import launch; " + call.format(port=self.port))

    def open(self):
        """`pyrite open`, but for the browser."""
        return self.launch("launch.open_dashboard({port}, browse=lambda link: True)")

    def init(self, folder):
        self.python(str(self.code / "tools" / "pyrite.py"), "init", str(self.base / folder), "--name", "Sam Doe", "--blank", "--no-update-check")

    def post_setup(self):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/setup", data=json.dumps({"folder": "../third", "name": "Sam Doe", "start": "blank"}).encode(),
            headers={"Content-Type": "application/json", "Cookie": f"{dashkey.COOKIE}={dashkey.get()}"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=30)
        with caught.exception as err:
            return err.code, json.loads(err.read())["error"]

    def test_pyrite_open_lands_on_the_workspace_named_last(self):
        self.open()
        self.assertEqual(launch.says(self.port)["workspace"], dashkey.mark(self.code / "example"))
        self.init("ws1")
        # The page that's still open can't make another, nor move Pyrite off that one.
        status, said = self.post_setup()
        self.assertEqual(status, 400, said)
        self.assertIn("A workspace has been named since", said)
        self.assertFalse((self.base / "third").exists())
        self.assertIn("another workspace open", self.open())
        self.assertEqual(launch.says(self.port)["workspace"], dashkey.mark(self.base / "ws1"))
        # One names a workspace already, so the file is edited, as docs/setup.md says to move to another.
        self.init("ws2")
        (self.code / ".pyrite-home").write_text(f"{self.base / 'ws2'}\n", encoding="utf-8")
        self.assertIn("another workspace open", self.open())
        self.assertEqual(launch.says(self.port)["workspace"], dashkey.mark(self.base / "ws2"))
        server_id = launch.says(self.port)["server"]
        self.open()
        self.assertEqual(launch.says(self.port)["server"], server_id)


class NoCodesWhileSettingUp(unittest.TestCase):
    """A new workspace has nothing of the person's in it yet to loosen, so its changes need no code until it's set up."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        self.sent: list[str] = []
        for patcher in (
            mock.patch.object(store, "ROOT", self.root),
            mock.patch.object(store, "IS_EXAMPLE", False),
            mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
            mock.patch.object(notify, "send_code", lambda title, body, code_id: self.sent.append(body) or True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        confirm._pending = None
        confirm._asked.clear()
        self.addCleanup(confirm._asked.clear)
        terms = profile.read("terms")
        self.change, self.current = {"terms": terms + "Kubernetes\n"}, {"terms": terms}
        self.based_on = {"terms": profile.version(terms)}

    def test_an_existing_workspace_needs_a_code_to_approve_a_term(self):
        self.assertFalse(workspace.setting_up())
        with self.assertRaises(confirm.CodeNeeded):
            confirm.require(self.change, self.current, self.based_on)
        self.assertEqual(len(self.sent), 1)

    def test_a_new_one_needs_none_and_the_preview_asks_for_none(self):
        workspace._start_setup(self.root)
        self.assertTrue(workspace.setting_up())
        confirm.require(self.change, self.current, self.based_on)
        self.assertEqual(self.sent, [])
        drafted = steps.draft("skills", {"add": ["Kubernetes"]}, profile.versions())
        self.assertEqual(drafted["code"], [])

    def test_a_new_one_asks_once_an_application_is_sent(self):
        # #788: with one section left unset, months of loosening the check asked for nothing.
        workspace._start_setup(self.root)
        (self.root / "profile" / "cover-letter.md").write_text("", encoding="utf-8")
        database = self.root / "data" / "pyrite.db"
        with mock.patch.object(store, "DB_PATH", database):
            confirm.require(self.change, self.current, self.based_on)  # With no database made yet.
            conn = store.connect(database)
            self.addCleanup(conn.close)
            job = conn.execute("INSERT INTO jobs (source_key, source_id, company, title, status, first_seen, last_seen) "
                               "VALUES ('manual', 'x', 'Contoso', 'Engineer', 'ready', 'x', 'x')").lastrowid
            conn.commit()
            confirm.require(self.change, self.current, self.based_on)
            self.assertTrue(profile.view()["setting_up"])
            self.assertEqual(self.sent, [])
            conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), job))
            conn.commit()
            with self.assertRaises(confirm.CodeNeeded) as asked:
                confirm.require(self.change, self.current, self.based_on)
            # Every place that says whether a code is needed says so, and setup goes on.
            self.assertTrue(steps.draft("skills", {"add": ["Kubernetes"]}, profile.versions())["code"])
            shown = profile.view()
            self.assertFalse(shown["setting_up"])
            self.assertNotIn("need no code", json.dumps(shown["needs"]))
            self.assertTrue(shown["guide"]["active"])
            self.assertTrue(workspace.setting_up())
            # The code can be had, whether or not a notification shows it.
            code = confirm.waiting()["code"]
            confirm.require(self.change, self.current, self.based_on, asked.exception.payload["request_id"], code)
            # Tightening still needs none.
            confirm.require(self.current, self.change, self.based_on)

    def test_one_whose_database_cant_be_read_asks(self):
        workspace._start_setup(self.root)
        database = self.root / "data" / "pyrite.db"
        database.write_bytes(b"not a database, though it's long enough to be read as one" * 100)
        with mock.patch.object(store, "DB_PATH", database), self.assertRaises(confirm.CodeNeeded):
            confirm.require(self.change, self.current, self.based_on)

    def test_whats_never_changed_from_the_dashboard_still_isnt(self):
        workspace._start_setup(self.root)
        config = profile.read("config")
        changed = config.replace("allowed_hosts = ['workstation', 'workstation.example-tailnet.ts.net']",
                                 "allowed_hosts = ['tower']")
        self.assertNotEqual(changed, config)
        with self.assertRaises(ValueError) as caught:
            confirm.require({"config": changed}, {"config": config}, {})
        self.assertIn("only be changed in the file", str(caught.exception))

    def test_the_demo_is_never_setting_up(self):
        workspace._start_setup(self.root)
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertFalse(workspace.setting_up())

    def test_setup_ends_for_good_once_every_required_section_is_set(self):
        workspace._start_setup(self.root)
        with mock.patch.object(profile, "needs", return_value=[]):
            unfinished = {step["id"]: (step["id"] != "roles", "") for step in profile.STEPS}
            with mock.patch.object(profile, "_summaries", return_value=unfinished):
                found = profile.view()
            self.assertTrue(found["setting_up"])
            self.assertTrue(any("need no code" in need["title"] for need in found["needs"]))
            self.assertTrue(workspace.setting_up())
            finished = {step["id"]: (True, "") for step in profile.STEPS}
            with mock.patch.object(profile, "_summaries", return_value=finished):
                found = profile.view()
        self.assertFalse(found["setting_up"])
        self.assertFalse(workspace.setting_up())
        self.assertFalse((self.root / workspace.SETTING_UP).exists())
        # Emptying a section afterwards doesn't start it again, so it can't be used to get round a code.
        with mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=unfinished):
            self.assertFalse(profile.view()["setting_up"])
        with self.assertRaises(confirm.CodeNeeded):
            confirm.require(self.change, self.current, self.based_on)

    def test_the_guide_reads_its_progress_from_the_files(self):
        # Nothing records which sections are done: they're read afresh, so leaving part way loses nothing.
        self.assertIsNone(profile.progress())
        workspace._start_setup(self.root)
        required = [step["id"] for step in profile.STEPS if step["required"]]
        unfinished = {step["id"]: (step["id"] not in ("history", "roles"), "") for step in profile.STEPS}
        with mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=unfinished):
            found = profile.view()["guide"]
            self.assertEqual(profile.progress(), found)
        self.assertEqual(found, {"active": True, "finished": False, "finished_at": None, "required": len(required), "set": len(required) - 2,
                                 "left": ["history", "roles"], "next": "history", "first": "history"})
        # An optional section not set doesn't hold setup up.
        optional = next(step["id"] for step in profile.STEPS if not step["required"])
        mostly = {step["id"]: (step["id"] != optional, "") for step in profile.STEPS}
        with mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=mostly):
            ended = profile.view()["guide"]
            # After the answer that ended setup there's no setup to show, but it still says setup finished, and when,
            # so a page that didn't see that answer, as when the files were finished by hand, says so too (#374).
            self.assertEqual(profile.view()["guide"], ended)
            self.assertEqual(profile.progress(), {"active": False, "finished": True, "finished_at": ended["finished_at"]})
        self.assertEqual((ended["active"], ended["finished"], ended["left"], ended["next"]), (False, True, [], None))
        self.assertTrue(ended["finished_at"])

    def test_after_a_resume_is_imported_setup_opens_import_facts_before_achievements(self):
        # #529: retyping every resume bullet by hand blows the hour setup takes. Import facts drafts them from the same
        # resume, and the user still keeps, edits or drops each line, so it comes first.
        ids = [step["id"] for step in profile.STEPS]
        self.assertLess(ids.index("import_facts"), ids.index("achievements"))
        self.assertFalse(next(step for step in profile.STEPS if step["id"] == "import_facts")["required"])
        workspace._start_setup(self.root)

        def guide(unset, resume_written=True):
            summaries = {step["id"]: (step["id"] not in unset, "") for step in profile.STEPS}
            with mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=summaries), \
                    mock.patch.object(profile.doctor, "unwritten", return_value=not resume_written):
                return profile.view()["guide"]

        # The import wrote the master resume, as Save these does, though Master resume may still need a letter.
        imported = guide(("achievements", "masters", "roles"))
        self.assertEqual((imported["next"], imported["first"]), ("achievements", "import_facts"))
        self.assertEqual(imported["left"], ["achievements", "masters", "roles"])  # Import facts is still optional.
        by_hand = guide(("achievements", "masters", "roles"), resume_written=False)  # No resume to draft from yet.
        self.assertEqual((by_hand["next"], by_hand["first"]), ("achievements", "achievements"))
        kept = guide(("roles",))  # Facts kept, so Achievements is set and setup goes on.
        self.assertEqual((kept["next"], kept["first"]), ("roles", "roles"))

    def test_saving_an_imported_resume_offers_import_facts_right_there(self):
        script = (server.STATIC / "profile.js").read_text(encoding="utf-8")
        self.assertIn("Draft fact lines from this resume", script)
        self.assertIn("Nothing goes into facts.md until you keep it and save", script)
        self.assertNotIn("Every claim still goes into your facts by hand", script)
        # It's brought into view: the preview above it was scrolled down to Save these, which left the offer above the
        # window and Open Achievements, the path it replaces, in sight.
        at = script.index("const saved = (data) => {", script.index("imported: { file"))
        saved = script[at:script.index("\n    };", at)]
        self.assertTrue("profileShowImported()" in saved)
        shown = script[script.index("function profileShowImported("):]
        self.assertTrue("scrollIntoView" in shown[:800] and ".profile-imported" in shown[:800])

    def test_setup_finished_by_hand_is_still_said_once_the_page_opens(self):
        # #374: the dashboard's first build, as it starts, can be what sees the files finished, before any page asks.
        workspace._start_setup(self.root)
        finished = {step["id"]: (True, "") for step in profile.STEPS}
        with mock.patch.object(profile, "needs", return_value=[]), mock.patch.object(profile, "_summaries", return_value=finished):
            self.assertTrue(profile.progress()["finished"])
            self.assertFalse(workspace.setting_up())
            later = profile.view()["guide"]
            self.assertEqual((later["active"], later["finished"]), (False, True))
            # Only for a while: a workspace set up long ago doesn't keep saying so.
            done = self.root / workspace.SETUP_DONE
            done.write_text('{"at": "2020-01-01T00:00:00+00:00"}\n', encoding="utf-8")
            self.assertFalse(profile.view()["guide"]["finished"])
            self.assertIsNone(profile.progress())
            # Nor one never set up here, nor the demo.
            done.write_text("not json", encoding="utf-8")
            self.assertFalse(profile.view()["guide"]["finished"])
            done.unlink()
            self.assertIsNone(workspace.setup_finished_at())

    def test_a_required_section_that_needs_you_isnt_done(self):
        workspace._start_setup(self.root)
        finished = {step["id"]: (True, "") for step in profile.STEPS}
        waiting = [{"severity": "warn", "title": "facts.md is still blank.", "detail": "", "step": "achievements"}]
        with mock.patch.object(profile, "needs", return_value=waiting), mock.patch.object(profile, "_summaries", return_value=finished):
            found = profile.view()["guide"]
        self.assertEqual((found["active"], found["next"]), (True, "achievements"))
        self.assertTrue(workspace.setting_up())

    def test_empty_run_notes_dont_hold_setup_open(self):
        # Run notes are optional: their finding opens Roles you want without counting against that section, so setup
        # still ends and a change that loosens a check then asks for a code (#305).
        (self.root / "profile" / "run-notes.md").write_text(
            (workspace.BLANK / "run-notes.md").read_text(encoding="utf-8"), encoding="utf-8")
        cfg = store.load_config()
        notes = [todo for todo in support.WORKSPACE_TODOS(self.root, cfg)
                 if todo.get("title") == "Your run notes are still empty."]
        self.assertEqual(len(notes), 1)
        workspace._start_setup(self.root)
        finished = {step["id"]: (True, "") for step in profile.STEPS}
        with mock.patch.object(profile.doctor, "workspace_todos", return_value=notes), \
                mock.patch.object(profile.doctor, "program_todos", return_value=[]), \
                mock.patch.object(profile, "_summaries", return_value=finished), \
                mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server, "ROOT", self.root):
            found = profile.view()
            orders = server._setup_orders(cfg)
        self.assertFalse(found["setting_up"])
        self.assertTrue(any(need["title"] == "Your run notes are still empty." for need in found["needs"]))
        # It's a note, so To do doesn't list it as something left to finish (#537), and it still opens what writes them.
        self.assertEqual(orders, [])
        self.assertEqual([need["tab"] for need in found["needs"] if "run notes" in need["title"]], ["profile/roles"])
        self.assertFalse(workspace.setting_up())
        with self.assertRaises(confirm.CodeNeeded):
            confirm.require(self.change, self.current, self.based_on)

    @unittest.skipIf(os.name == "nt", "Windows has no POSIX modes")
    def test_a_workspace_others_can_open_doesnt_hold_setup_open(self):
        # It's noted, with the command that fixes it, but nothing about it is a section to set (#299).
        self.root.chmod(0o755)
        noted = profile.doctor._private_todos(self.root)
        self.assertEqual(len(noted), 1)
        workspace._start_setup(self.root)
        finished = {step["id"]: (True, "") for step in profile.STEPS}
        with mock.patch.object(profile.doctor, "workspace_todos", return_value=noted), \
                mock.patch.object(profile.doctor, "program_todos", return_value=[]), \
                mock.patch.object(profile, "_summaries", return_value=finished):
            found = profile.view()
        self.assertFalse(found["setting_up"])
        self.assertEqual([(need["severity"], need["step"]) for need in found["needs"]], [("info", None)])
        with self.assertRaises(confirm.CodeNeeded):
            confirm.require(self.change, self.current, self.based_on)

    def test_a_blank_master_resume_isnt_set(self):
        # A blank workspace has resume.md from the start, as a form with nothing in it, which setup can't count as done.
        (self.root / "profile" / "resume.md").write_text("# \n\n## Experience\n\n<!-- Your roles go here. -->\n", encoding="utf-8")
        masters = next(step for step in profile.view()["steps"] if step["id"] == "masters")
        self.assertEqual((masters["status"] == "set", masters["summary"]), (False, "Still the blank form"))

    def test_every_section_says_how_to_make_the_change_by_hand(self):
        for step in profile.STEPS:
            self.assertTrue(step.get("meanwhile"), step["id"])
            self.assertNotIn("Until it's built", step["meanwhile"])

    def test_init_starts_a_workspace_in_setup(self):
        folder = self.root / "made"
        with mock.patch.object(store, "HOME_POINTER", self.root / "pointer"), mock.patch.dict(os.environ, {"PYRITE_HOME": ""}):
            workspace.create(str(folder), "Sam Doe", blank=True)
        self.assertTrue(workspace.setting_up(folder))


if __name__ == "__main__":
    unittest.main()
