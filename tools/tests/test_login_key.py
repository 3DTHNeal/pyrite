"""The dashboard's key: a secret only this computer's user can read, which the launcher hands the browser once and the
browser keeps. Without it, nothing under /api/ or /files/ answers, so another program or another user on this computer,
or a page a research run was steered to, can't read the search or change it."""
import contextlib
import io
import json
import socket
import stat
import sys
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # noqa: F401  Points the suite at its throwaway workspace before anything from pyrite loads.

from pyrite import cli, dashkey, launch, server


class KeyFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(dashkey, "PATH", Path(self.tmp.name) / "conf" / "dashboard-key")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_key_is_made_once_and_kept(self):
        key = dashkey.get()
        self.assertGreaterEqual(len(key), 40)
        self.assertEqual(dashkey.get(), key)
        self.assertTrue(dashkey.matches(key))
        self.assertFalse(dashkey.matches(key[:-1] + ("A" if key[-1] != "A" else "B")))
        self.assertFalse(dashkey.matches(""))
        self.assertFalse(dashkey.matches(None))

    @unittest.skipIf(sys.platform == "win32", "Windows keeps a file in the user's own profile, readable by them alone.")
    def test_only_this_user_can_read_it(self):
        dashkey.get()
        self.assertEqual(stat.S_IMODE(dashkey.PATH.stat().st_mode), 0o600)

    def test_a_new_key_replaces_the_old_one(self):
        old = dashkey.get()
        new = dashkey.new()
        self.assertNotEqual(old, new)
        self.assertEqual(dashkey.get(), new)
        self.assertFalse(dashkey.matches(old))

    def test_a_damaged_file_is_replaced_by_a_good_key(self):
        dashkey.PATH.parent.mkdir(parents=True)
        dashkey.PATH.write_text("short\n", encoding="utf-8")
        self.assertGreaterEqual(len(dashkey.get()), 40)

    def test_the_link_carries_the_key(self):
        self.assertEqual(dashkey.link("http://127.0.0.1:8787/"), f"http://127.0.0.1:8787/?key={dashkey.get()}")


class Locked(server.Handler):
    """The suite runs its other servers without the key, as support.py says. This one asks for it."""
    require_key = True


class Requests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patcher = mock.patch.object(dashkey, "PATH", Path(cls.tmp.name) / "dashboard-key")
        cls.patcher.start()
        cls.key = dashkey.get()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Locked)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.patcher.stop()
        cls.tmp.cleanup()

    def call(self, path, method="GET", headers=None, body=None):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers or {}, data=body)
        try:
            with opener.open(request, timeout=5) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read(), err.headers

    def cookie(self, key=None):
        return {"Cookie": f"{dashkey.COOKIE}={key or self.key}"}

    def test_the_page_itself_needs_no_key_so_it_can_say_how_to_get_one(self):
        self.assertEqual(self.call("/")[0], 200)
        self.assertEqual(self.call("/static/app.js")[0], 200)

    def test_data_and_documents_need_the_key(self):
        for path in ("/api/state", "/api/alive", "/files/applications/2026-11-acme-robotics-principal-robotics-software-engineer/notes.md"):
            with self.subTest(path):
                status, body, _ = self.call(path)
                self.assertEqual(status, 401)
                self.assertTrue(json.loads(body)["key_needed"])
                self.assertEqual(self.call(path, headers=self.cookie("wrong"))[0], 401)
        self.assertEqual(self.call("/api/alive", headers=self.cookie())[0], 200)

    def test_the_demo_s_locked_page_points_to_the_link_the_demo_printed(self):
        # `pyrite open` and `pyrite key` are for a workspace: someone who ran the demo needs its own keyed link.
        with mock.patch.object(server, "IS_EXAMPLE", True):
            said = json.loads(self.call("/api/state")[1])
        self.assertTrue(said["demo"])
        self.assertIn("Started with `pyrite demo`? Open the link it printed", said["error"])
        with mock.patch.object(server, "IS_EXAMPLE", False):
            said = json.loads(self.call("/api/state")[1])
        self.assertFalse(said["demo"])
        self.assertNotIn("pyrite demo", said["error"])

    def test_a_change_needs_the_key(self):
        status, _, _ = self.call("/api/jobs", "POST", {"Content-Type": "application/json"}, b"{}")
        self.assertEqual(status, 401)

    def test_the_launchers_link_gives_the_browser_the_key_to_keep_and_takes_it_out_of_the_address(self):
        status, _, headers = self.call(f"/?key={self.key}")
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        cookie = headers["Set-Cookie"]
        self.assertIn(f"{dashkey.COOKIE}={self.key}", cookie)
        for part in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age="):
            self.assertIn(part, cookie)

    def test_a_wrong_key_in_the_link_sets_nothing(self):
        status, _, headers = self.call("/?key=guess")
        self.assertEqual(status, 200)
        self.assertIsNone(headers["Set-Cookie"])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class FrontEnds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(dashkey, "PATH", Path(self.tmp.name) / "dashboard-key")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_pyrite_open_hands_the_browser_the_key(self):
        opened = []
        with mock.patch.object(launch, "answering", return_value=True), contextlib.redirect_stdout(io.StringIO()) as out:
            launch.open_dashboard(8790, browse=opened.append)
        self.assertEqual(opened, [f"http://127.0.0.1:8790/?key={dashkey.get()}"])
        self.assertNotIn(dashkey.get(), out.getvalue())

    def test_pyrite_key_prints_the_link_for_another_device_and_can_make_a_new_one(self):
        with mock.patch.object(cli, "load_config", return_value={}), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["key"])
        self.assertIn(f"/?key={dashkey.get()}", out.getvalue())
        old = dashkey.get()
        with mock.patch.object(cli, "load_config", return_value={}), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["key", "--new"])
        self.assertNotEqual(dashkey.get(), old)
        self.assertIn(dashkey.get(), out.getvalue())

    def test_the_key_lives_outside_the_workspace_where_no_claude_run_can_read_it(self):
        self.assertFalse(dashkey.DEFAULT_PATH.resolve().is_relative_to(server.ROOT.resolve()))
        self.assertTrue(str(dashkey.DEFAULT_PATH).startswith(str(Path.home())))

    def test_the_page_says_how_to_get_the_key(self):
        text = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertIn("key_needed", text)
        self.assertIn("pyrite open", text)
        self.assertIn("Started with ", text)  # The demo's own line, shown when the server says it's the demo.

    def serve_demo(self, *argv):
        """`pyrite demo` as far as its server starting: what it printed and what it opened in the browser."""
        opened: list[str] = []
        fake = mock.MagicMock()
        asked = threading.Event()

        def serving():
            asked.wait(1)  # The browser is opened beside the server, not before it, so give it a moment.
            raise KeyboardInterrupt
        fake.serve_forever.side_effect = serving

        def browse(link):
            opened.append(link)
            asked.set()
        with mock.patch.object(cli.demo, "load", return_value="Loaded."), mock.patch.object(server, "make_server", return_value=fake), \
                mock.patch.object(server, "connect"), mock.patch.object(server.update, "remember_start"), \
                mock.patch.object(server.STATE, "warm"), mock.patch.object(cli, "connect"), \
                mock.patch.object(cli, "load_config", return_value={}), mock.patch.object(cli.store, "IS_EXAMPLE", True), \
                mock.patch.object(server.webbrowser, "open", side_effect=browse), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["demo", "--port", "8799", *argv])
        return out.getvalue(), opened

    def test_the_demo_opens_its_keyed_link_in_the_browser_and_prints_it(self):
        link = f"http://127.0.0.1:8799/?key={dashkey.get()}"
        out, opened = self.serve_demo()
        self.assertEqual(opened, [link])
        self.assertIn(link, out)
        out, opened = self.serve_demo("--no-browser")
        self.assertEqual(opened, [])
        self.assertIn(link, out)

    def test_a_browser_that_waits_for_the_page_gets_it(self):
        # A console browser, or one named in BROWSER, runs until it's closed, so the server must already be answering
        # while it waits: opened before serving, each would wait for the other for good.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        made: list[server.DashboardServer] = []
        answered: list[int] = []
        real = server.make_server

        def make(at):
            made.append(real(at))
            return made[0]

        def browse(link):
            try:
                with urllib.request.urlopen(link, timeout=30) as reply:
                    answered.append(reply.status)
            finally:
                made[0].shutdown()
        with mock.patch.object(server, "make_server", side_effect=make), mock.patch.object(server.STATE, "warm"), \
                mock.patch.object(server, "IS_EXAMPLE", True), mock.patch.object(server.update, "remember_start"), \
                mock.patch.object(server.webbrowser, "open", side_effect=browse), contextlib.redirect_stdout(io.StringIO()):
            runner = threading.Thread(target=server.serve, args=(port, True), daemon=True)
            runner.start()
            runner.join(10)
        self.assertFalse(runner.is_alive(), "the server never stopped: the browser was still waiting for it")
        self.assertEqual(answered, [200])


if __name__ == "__main__":
    unittest.main()
