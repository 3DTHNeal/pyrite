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

import support

import test_announce
from pyrite import cli, dashkey, launch, pagestate, server, store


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


class Refused(test_announce.InTheBrowser):
    """A browser that no longer has the key: nothing of the search stays on its page or in its storage (#825)."""
    HELD = "() => Object.entries(localStorage).map(([name, text]) => `${name} ${text}`).join(' ')"

    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.object(dashkey, "PATH", Path(self.tmp.name) / "dashboard-key"), mock.patch.object(server.Handler, "require_key", True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.job = self.add(source_id="1", company="Quillmesh", title="Controls Engineer", status="ready", description="A posting.")
        self.add(source_id="2", company="Ternbase", title="Firmware Engineer", status="applied", applied_at=store.now())
        self.conn.commit()

    def opened(self, look):
        def drawn(page):
            page.wait_for_function("() => state && !keptAt")
            return look(page)
        return self.browse(drawn, f"?key={dashkey.get()}")

    def assertNothingHeld(self, page):
        for name in ("Quillmesh", "Ternbase", "Controls Engineer"):
            self.assertNotIn(name, page.evaluate("() => document.title + document.documentElement.outerHTML"))
            self.assertNotIn(name, page.evaluate(self.HELD))
        self.assertIsNone(page.evaluate("state"))

    def test_a_reload_without_the_key_leaves_no_job_on_the_page_or_in_storage(self):
        def look(page):
            self.assertIn("Quillmesh", page.evaluate(self.HELD))
            page.context.clear_cookies()
            page.reload()
            page.wait_for_selector("#key-needed")
            support.settled(page)
            self.assertNothingHeld(page)
        self.opened(look)

    def test_words_not_sent_stay_on_the_page_and_out_of_storage(self):
        broke = []

        def look(page):
            page.on("pageerror", lambda err: broke.append(str(err)))
            page.evaluate("(id) => openJob(id)", self.job)
            self.open_panel(page, "Overview")
            page.fill("#drawer textarea[data-draft$='/notes']", "Ask Dana about the travel.\nTwo weeks a month?")
            page.evaluate("$('add-dialog').showModal()")
            page.fill("#add-description", "A posting half pasted.")
            page.context.clear_cookies()
            # The press that meets it is refused, and its message names the job.
            page.evaluate("(id) => { triage(state.jobs.find((job) => job.id === id), 'pass', false); }", self.job)
            page.wait_for_selector("#key-needed")
            support.settled(page)
            self.assertNothingHeld(page)
            typed = page.locator("#key-needed textarea")
            self.assertTrue(typed.first.is_visible())
            self.assertEqual(typed.evaluate_all("(boxes) => boxes.map((box) => box.value)"),
                             ["Ask Dana about the travel.\nTwo weeks a month?", "A posting half pasted."])
            self.assertNotIn("Dana", page.evaluate(self.HELD))
            self.assertTrue(page.evaluate("unsavedWork()"))  # So closing the tab asks.
            # Its look at the server each minute goes on, and changes nothing.
            page.evaluate("look()")
            support.settled(page)
            self.assertNothingHeld(page)
        self.opened(look)
        self.assertEqual(broke, [])

    def test_words_on_profile_with_no_box_on_show_stay_too(self):
        def section(page, name):
            page.evaluate("(name) => showTab(`profile/${name}`)", name)
            page.wait_for_function("(name) => profileAt === name && document.querySelector('#profile-view .profile-foot')", arg=name)

        def look(page):
            section(page, "interview")
            page.locator("#profile-view textarea").first.fill("I led four people on the tunnel job.")
            section(page, "gaps")
            page.evaluate("""() => {
              Object.assign(gapChat, { gaps: ["cobol"], started: true, typed: "And a bit of COBOL." });
              gapChat.messages.push({ from: "agent", text: "What have you done with it?" }, { from: "you", text: "I kept two old jobs running." });
            }""")
            section(page, "skills")
            box = page.locator("#profile-view .profile-add input").first
            for skill in ("Hydroforming", "Laser welding"):
                box.fill(skill)
                box.press("Enter")
            page.wait_for_function("() => profilePending")
            page.context.clear_cookies()
            page.evaluate("() => { refresh(); }")
            page.wait_for_selector("#key-needed")
            typed = page.locator("#key-needed textarea").evaluate_all("(boxes) => boxes.map((box) => box.value)")
            self.assertEqual(typed, ["Hydroforming", "Laser welding", "I led four people on the tunnel job.",
                                     "I kept two old jobs running.", "And a bit of COBOL."])
        self.opened(look)

    def test_an_answer_on_its_way_when_the_key_was_refused_isnt_drawn(self):
        def look(page):
            held = support.Held(page, "**/api/state")
            page.evaluate("() => { refresh(); }")
            held.out()
            page.evaluate("showKeyNeeded(false)")
            held.go()
            support.settled(page)
            self.assertNothingHeld(page)
        self.opened(look)

    def test_another_workspaces_copy_is_never_drawn(self):
        def look(page):
            name = page.evaluate("lastState()")
            other = page.evaluate(self.HELD)
            with mock.patch.object(server, "ROOT", Path(self.tmp.name) / "another"), \
                    mock.patch.object(pagestate, "ROOT", Path(self.tmp.name) / "another"):
                held = support.Held(page, "**/api/state")
                page.reload()
                held.out()
                drawn, now = page.evaluate("state"), page.evaluate("lastState()")
                # Nor one an older version kept, which said nothing of whose it was.
                page.evaluate("localStorage.setItem('pyrite.last-state', JSON.stringify({ at: '2026-10-01', state: { jobs: [] } }))")
                held.go()
                page.wait_for_function("() => state && !keptAt")
                kept = page.evaluate("Object.keys(localStorage).filter((name) => name.startsWith('pyrite.last-state'))")
            return name in other, drawn, now != name, kept == [now], str(Path(self.tmp.name)) in page.content()
        self.assertEqual(self.opened(look), (True, None, True, True, False))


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
