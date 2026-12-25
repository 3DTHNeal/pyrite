"""The one way Pyrite reads the web: a hard cap on what it reads and on what that unzips to, and, for an address someone
typed, a connection only ever made to the public address that was checked."""
import ast
import gzip
import select
import socket
import threading
import unittest
import unittest.mock as mock
import urllib.error
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from support import CODE_ROOT

from pyrite import discover, net, sources

PUBLIC = "93.184.216.34"


class _Pages(BaseHTTPRequestHandler):
    """Serves whatever the test put in `routes`: a status, headers and a body by path."""
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def do_GET(self):
        status, headers, body = self.routes.get(self.path, (404, {}, b"no"))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class LocalSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Pages)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def serve(self, path, body, headers=None, status=200):
        _Pages.routes[path] = (status, headers or {}, body)


class Limits(LocalSite):
    def test_a_page_is_read_whole_with_its_type_and_character_set(self):
        self.serve("/ok", "café".encode(), {"Content-Type": "text/html; charset=utf-8"})
        got = net.fetch(self.url("/ok"), max_bytes=1000)
        self.assertEqual(got.body, "café".encode())
        self.assertEqual(got.content_type, "text/html")
        self.assertEqual(got.charset, "utf-8")

    def test_gzip_is_unzipped(self):
        self.serve("/zipped", gzip.compress(b"hello " * 50), {"Content-Encoding": "gzip"})
        self.assertEqual(net.fetch(self.url("/zipped"), max_bytes=1000).body, b"hello " * 50)

    def test_gzip_in_several_members_is_read_whole(self):
        self.serve("/members", gzip.compress(b'{"a":') + gzip.compress(b"1}"), {"Content-Encoding": "gzip"})
        self.assertEqual(net.fetch(self.url("/members"), max_bytes=1000).body, b'{"a":1}')

    def test_several_small_members_still_count_toward_one_limit(self):
        member = gzip.compress(b"\0" * 60_000)
        self.serve("/many", member * 5, {"Content-Encoding": "gzip"})
        with self.assertRaises(net.TooLarge):
            net.fetch(self.url("/many"), max_bytes=100_000)

    def test_a_type_not_asked_for_is_refused_before_its_body_is_read(self):
        self.serve("/file", b"%PDF" + b"x" * 5000, {"Content-Type": "application/pdf"})
        with self.assertRaises(net.WrongType) as caught:
            net.fetch(self.url("/file"), max_bytes=1000, types=("text/html",))
        self.assertEqual(caught.exception.content_type, "application/pdf")

    def test_a_body_past_the_limit_is_refused_not_cut(self):
        self.serve("/big", b"x" * 5000)
        with self.assertRaises(net.TooLarge):
            net.fetch(self.url("/big"), max_bytes=1000)

    def test_a_small_gzip_that_unzips_past_the_limit_is_refused(self):
        bomb = gzip.compress(b"\0" * 2_000_000)
        self.assertLess(len(bomb), 10_000)
        self.serve("/bomb", bomb, {"Content-Encoding": "gzip"})
        with self.assertRaises(net.TooLarge):
            net.fetch(self.url("/bomb"), max_bytes=100_000)

    def test_broken_gzip_is_an_error_you_can_catch_as_a_failed_read(self):
        self.serve("/broken", b"not gzip at all", {"Content-Encoding": "gzip"})
        with self.assertRaises(OSError):
            net.fetch(self.url("/broken"), max_bytes=1000)

    def test_an_error_status_raises_as_urllib_does(self):
        self.serve("/gone", b"gone", status=410)
        with self.assertRaises(urllib.error.HTTPError) as caught:
            net.fetch(self.url("/gone"), max_bytes=1000)
        caught.exception.close()
        self.assertEqual(caught.exception.code, 410)

    def test_every_request_names_pyrite(self):
        seen = {}

        class Echo(_Pages):
            def do_GET(self):
                seen["ua"] = self.headers.get("User-Agent")
                super().do_GET()

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.serve("/ua", b"ok")
        net.fetch(f"http://127.0.0.1:{httpd.server_address[1]}/ua", max_bytes=10)
        self.assertEqual(seen["ua"], net.USER_AGENT)


class PublicOnly(LocalSite):
    def test_this_computer_is_refused_before_anything_is_sent(self):
        self.serve("/secret", b"state")
        with self.assertRaises(net.NotPublic):
            net.fetch(self.url("/secret"), max_bytes=1000, public_only=True)

    def test_a_name_that_answers_public_then_private_never_reaches_the_private_one(self):
        # DNS rebinding: the first lookup says public, the next says this computer. The connection goes to the address
        # that was checked, or to none, never to one looked up afterwards.
        self.serve("/secret", b"state")
        answers = iter([[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC, self.port))],
                        [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", self.port))]] * 3)
        connected = []

        def connect(address, *args, **kwargs):
            connected.append(address[0])
            raise OSError("stopped here")

        with mock.patch.object(net.socket, "getaddrinfo", side_effect=lambda *a, **k: next(answers)), \
                mock.patch.object(net.socket, "create_connection", side_effect=connect):
            with self.assertRaises((OSError, ValueError)):
                net.fetch(f"http://jobs.example.com:{self.port}/secret", max_bytes=1000, public_only=True)
        self.assertNotIn("127.0.0.1", connected)

    def test_a_redirect_to_a_private_address_is_refused(self):
        self.serve("/hop", b"", {"Location": "http://10.0.0.5/admin"}, status=302)
        # The first address is public as far as the check knows; the redirect's is not.
        real = socket.getaddrinfo

        def lookup(host, *args, **kwargs):
            if host == "jobs.example.com":
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", self.port))]
            return real(host, *args, **kwargs)

        with mock.patch.object(net, "_is_public", side_effect=lambda ip: ip == "127.0.0.1"), \
                mock.patch.object(net.socket, "getaddrinfo", side_effect=lookup):
            with self.assertRaises(net.NotPublic):
                net.fetch(f"http://jobs.example.com:{self.port}/hop", max_bytes=1000, public_only=True)

    def test_only_web_addresses(self):
        for url in ("file:///etc/passwd", "ftp://example.com/x", "example.com/jobs"):
            with self.subTest(url), self.assertRaises(net.NotWeb):
                net.fetch(url, max_bytes=10, public_only=True)


class Trickle(unittest.TestCase):
    """A server that sends a byte before each read's timeout runs out is given up on once the whole answer is late (#820)."""

    def setUp(self):
        self.now = 0.0
        patcher = mock.patch.object(net, "clock", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.listening = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.listening.close)

    def fetch(self, first: bytes, path="/", public=False):
        """Fetch from a server that sends `first` and then a byte each minute by the clock, for as long as anyone reads."""
        sent = []

        def serve():
            with suppress(OSError):
                while True:
                    conn, _ = self.listening.accept()
                    with conn, suppress(OSError):
                        asked = conn.recv(65536)
                        if b"/moved" in asked:
                            self.now += 200
                            conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: /\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                            continue
                        conn.sendall(first)
                        while len(sent) < 1000:
                            self.now += 60
                            sent.append(1)
                            conn.sendall(b"x")
                            conn.recv(1) if select.select([conn], [], [], 0.01)[0] else None
        threading.Thread(target=serve, daemon=True).start()
        url = f"http://127.0.0.1:{self.listening.getsockname()[1]}{path}"
        with mock.patch.object(net, "_is_public", return_value=True):
            try:
                net.fetch(url, max_bytes=10**6, timeout=30, public_only=public, within=300)
            finally:
                self.sent = len(sent)

    def test_a_body_that_trickles_is_given_up_on(self):
        for public in (False, True):
            with self.subTest(public=public), self.assertRaisesRegex(net.TooSlow, "timed out"):
                self.fetch(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n", public=public)
            self.assertLess(self.sent, 1000)
            self.now = 0.0

    def test_so_are_headers_that_trickle_and_a_page_behind_a_slow_redirect(self):
        with self.assertRaises(net.TooSlow):
            self.fetch(b"HTTP/1.1 200 OK\r\nX-Slow: ")
        self.now = 0.0
        with self.assertRaises(net.TooSlow):
            self.fetch(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n", path="/moved")

    def test_a_board_is_not_asked_again_after_one(self):
        with mock.patch.object(net, "_open", side_effect=net.TooSlow) as opened, self.assertRaises(net.TooSlow):
            sources._request("https://x.test")
        self.assertEqual(opened.call_count, 1)
        self.assertIn("took too long", discover.error_words(f"TooSlow: {net.TooSlow()}"))


class OneWayToTheWeb(unittest.TestCase):
    def test_only_net_opens_web_addresses(self):
        # launch.py asks the dashboard on this computer whether it's up, which is not the web.
        allowed = {"net.py", "launch.py"}
        found = []
        for path in sorted((CODE_ROOT / "tools" / "pyrite").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in ("urlopen", "build_opener") and path.name not in allowed:
                    found.append(f"{path.name}:{node.lineno}")
                if (isinstance(node, ast.Attribute) and node.attr == "decompress" and path.name != "net.py"
                        and isinstance(node.value, ast.Name) and node.value.id in ("gzip", "zlib")):
                    found.append(f"{path.name}:{node.lineno}")
        self.assertEqual(found, [])

    def test_no_module_names_its_own_user_agent(self):
        for path in sorted((CODE_ROOT / "tools" / "pyrite").glob("*.py")):
            if path.name == "net.py":
                continue
            with self.subTest(path.name):
                self.assertNotIn("USER_AGENT =", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
