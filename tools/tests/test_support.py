"""The suite's own safety nets, in support.py."""
import ast
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from functools import lru_cache
from pathlib import Path

import support
from support import CODE_ROOT  # Points Pyrite at a throwaway workspace before it loads.

import test_announce
from pyrite import server, store, tasks

HANGS = '''
import time
import unittest

import support  # noqa: F401


class Hangs(unittest.TestCase):
    def test_waits_forever(self):
        time.sleep(60)


unittest.main()
'''


class Linear(unittest.TestCase):
    """assert_linear, which every test that something long is read quickly uses."""

    def verdict(self, cost, slowed=(), tick=0.0, size=1000):
        """What it says of a read that takes cost(n) seconds on a clock of its own, which moves a tick at a time. The
        reads timed are numbered from 0, and one in `slowed` takes that many times as long."""
        clock, calls = [0.0], [-2]  # Two reads come before any is timed.

        def read(n):
            clock[0] += cost(n) * (dict(slowed).get(calls[0], 1))
            calls[0] += 1
        with mock.patch.object(support, "TIMED_SECONDS", 0.06), \
                mock.patch.object(support, "process_time", lambda: clock[0] // tick * tick if tick else clock[0]):
            try:
                support.assert_linear(self, read, size)
            except AssertionError as err:
                return str(err)
        return "linear"

    def test_a_quadratic_read_fails_and_a_linear_one_passes(self):
        for tick in (0.0, 1 / 64):
            for small in (0.3, 3e-3, 7e-5):  # Seconds for a small read, from longer than a timing down to far shorter.
                for shift in range(8):
                    each = small * (1 + shift / 8)
                    with self.subTest(tick=tick, each=each):
                        self.assertEqual(self.verdict(lambda n, each=each: each * n / 1000 + 1e-7, tick=tick), "linear")
                        self.assertIn("quadratically 16", self.verdict(lambda n, each=each: each * (n / 1000) ** 2, tick=tick))

    def test_a_pause_costs_a_retry_and_not_the_verdict(self):
        # A small read of 0.1 seconds is timed once, so the first four timed are small, small, small, large.
        for slowed in ({3: 5}, {3: 5, 5: 5}, {0: 5}, {0: 3, 1: 3, 3: 4}):
            with self.subTest(slowed=slowed):
                self.assertEqual(self.verdict(lambda n: 0.1 * n / 1000, slowed=slowed), "linear")
        for slowed in ({0: 5}, {1: 5, 2: 5}, {1: 9, 2: 9, 4: 9}):
            with self.subTest(slowed=slowed, quadratic=True):
                self.assertIn("quadratically 16", self.verdict(lambda n: 0.1 * (n / 1000) ** 2, slowed=slowed))

    def test_a_computer_that_slows_down_part_way_costs_a_retry_and_not_the_verdict(self):
        """One small read from a quiet moment, then everything at half speed, as on a runner that others share."""
        for quiet in (1, 2, 3):
            slowed = {number: 2.2 for number in range(quiet, 200)}
            with self.subTest(quiet=quiet):
                self.assertEqual(self.verdict(lambda n: 0.1 * n / 1000, slowed=slowed), "linear")
                self.assertIn("quadratically 16", self.verdict(lambda n: 0.1 * (n / 1000) ** 2, slowed=slowed))

    def test_a_real_quadratic_function_fails(self):
        support.assert_linear(self, lambda n: sum(map(ord, "a" * n)), 50_000)
        for name, read, size in (("each with every other", lambda n: sum(1 for _ in range(n) for _ in range(n)), 200),
                                 ("a pattern that backtracks", lambda n: re.search(r"a*b", "a" * n), 1000)):
            with self.subTest(name), self.assertRaisesRegex(AssertionError, "quadratically 16"):
                support.assert_linear(self, read, size)

    def test_a_read_pyrite_remembers_is_still_timed(self):
        # Remembered, the second read of a text takes no time, and a quadratic one would look as quick as any.
        from pyrite import nearby
        slow = lru_cache(maxsize=8)(lambda text: re.search(r"a*b", text))
        with mock.patch.object(nearby, "slow", slow, create=True), self.assertRaisesRegex(AssertionError, "quadratically 16"):
            support.assert_linear(self, lambda n: nearby.slow("a" * n), 1000)


CLOCKS = {"monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns", "process_time", "process_time_ns", "time", "time_ns"}


def seconds_counted(code: str) -> list[str]:
    """Each line that holds something to how long it took: one time off a clock less another, or a clock's time that must
    be under a limit, or any use of a clock that's only for that. When something was isn't one, such as a file's age, nor
    is a wait that must be long enough, which a busy computer only makes longer."""
    def clock(node: ast.AST) -> str:
        """Which clock a call reads, or "". Many things have a time() of their own, so that one is the time module's."""
        if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Name, ast.Attribute)):
            return ""
        named = ast.unparse(node.func).split(".")
        return named[-1] if named[-1] in CLOCKS and (named[-1] not in ("time", "time_ns") or named[-2:-1] == ["time"]) else ""

    tree = ast.parse(code)
    nodes = list(ast.walk(tree))
    begun = {ast.unparse(target) for node in nodes if isinstance(node, ast.Assign) and clock(node.value) for target in node.targets}
    held, long_enough = set(), set()  # The clocks an assertion holds under a limit, and what it holds over one.
    for node in nodes:
        name = node.func.attr if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) else ""
        if name.startswith(("assertLess", "assertGreater")) and len(node.args) > 1:
            under, over = node.args[:2] if name.startswith("assertLess") else reversed(node.args[:2])
            held |= {id(part) for part in ast.walk(under) if clock(part)}
            long_enough |= {id(part) for part in ast.walk(over)}
        elif name in ("assertTrue", "assertFalse") and node.args and isinstance(node.args[0], ast.Compare):
            held |= {id(part) for part in ast.walk(node.args[0]) if clock(part)}
    found = set()
    for node in nodes:
        took = isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and all(clock(side) or ast.unparse(side) in begun for side in (node.left, node.right))
        if id(node) in held or (took and id(node) not in long_enough) or clock(node).startswith(("perf_counter", "process_time")):
            found.add(node.lineno)
    lines = code.split("\n")  # As the parser counts them: splitlines() also ends one at a form feed.
    return [lines[line - 1].strip() for line in sorted(found)]


class OnlyHere(unittest.TestCase):
    """What makes a test pass on one computer and fail on another, kept out of the suite."""
    # These time a wait, which is what each of them tests, and have room to spare. A read is held to assert_linear.
    WAITS = {
        ("test_autofill.py", "self.assertLess(time.monotonic() - started, workday.PAGE_TURN_MS / 1000)"),
        ("test_draft_hold.py", "self.assertLess(time.monotonic() - started, store.BUSY_SECONDS / 2)"),
        ("test_support.py", "self.assertLess(time.monotonic() - started, 50)"),
    }
    # The most times each file may wait a fixed time for the page. No file is added and no number goes up. Take one out
    # and lower its number: nothing fails if you don't, so a branch that began before this list still merges.
    FIXED_WAITS = {
        "test_add_boxes.py": 7,
        "test_allowed.py": 1,
        "test_announce.py": 10,
        "test_autofill.py": 4,
        "test_blocked_draft.py": 2,
        "test_call_limits.py": 1,
        "test_city_box.py": 3,
        "test_companies.py": 5,
        "test_detail_pane.py": 2,
        "test_documents_tab.py": 5,
        "test_draft_marks.py": 1,
        "test_fact_boxes.py": 5,
        "test_first_run.py": 18,
        "test_focus.py": 24,
        "test_gap_page.py": 3,
        "test_glossary.py": 1,
        "test_help.py": 1,
        "test_hide_places.py": 2,
        "test_job_panel.py": 6,
        "test_look.py": 8,
        "test_names.py": 3,
        "test_pipeline_page.py": 1,
        "test_polish.py": 3,
        "test_profile_said.py": 2,
        "test_prospects_narrow.py": 8,
        "test_resume_import.py": 1,
        "test_sub_menus.py": 10,
        "test_typed_text.py": 16,
    }

    def test_no_test_holds_a_read_to_a_number_of_seconds(self):
        found = {(path.name, line) for path in Path(__file__).parent.glob("test_*.py") for line in seconds_counted(path.read_text(encoding="utf-8"))}
        self.assertEqual(found - self.WAITS, set(), "A limit in seconds passes on a quick computer and fails on a busy one. Use support.assert_linear.")
        self.assertEqual(self.WAITS - found, set(), "Gone, so take it off the list.")

    def test_which_lines_count_seconds(self):
        begun = "import time\nbegun = time.time()\n"
        for line in ("self.assertLess(time.time() - begun, 2)", "took = time.time() - begun", "self.assertLessEqual(time.monotonic(), limit)",
                     "took = clock.monotonic() - begun", "self.begun = time.monotonic(); took = time.monotonic() - self.begun",
                     "ended = time.time(); took = ended - begun", "start = process_time()", "start = time.perf_counter_ns()",
                     "self.assertGreater(deadline, time.monotonic())", "self.assertTrue(time.monotonic() < deadline)",
                     "self.assertLess(time.time(), deadline)", 'said = "\x0c"; self.assertLess(time.monotonic() - begun, 2)'):
            with self.subTest(line):
                self.assertEqual(seconds_counted(begun + line), [line])
        for line in ("then = time.time() - 60 * minutes_ago", "os.utime(path, (time.time() - 7200,) * 2)", "later = time.time() + 5",
                     "deadline = time.monotonic() + 3600", "self.assertLess(moment.time(), noon)", "self.assertLess(took, 2)",
                     # When something was, which any computer agrees on, and a wait that's long enough, which a busy one only lengthens.
                     "self.assertLess(path.stat().st_mtime, time.time())", "self.assertLessEqual(stamp, time.time() + 1)",
                     "self.assertGreaterEqual(time.monotonic() - begun, 0.2)", "while time.monotonic() < deadline: pass"):
            with self.subTest(line):
                self.assertEqual(seconds_counted(begun + line), [])

    def test_no_new_test_waits_a_fixed_time_for_the_page(self):
        for path in sorted(Path(__file__).parent.glob("*.py")):
            with self.subTest(path.name):
                self.assertLessEqual(
                    len(re.findall(r"\.wait_for_timeout\((?!\))", path.read_text(encoding="utf-8"))), self.FIXED_WAITS.get(path.name, 0),
                    "A fixed wait passes only where the page is quicker. Wait for what the page shows instead: page.wait_for_selector(), "
                    "page.wait_for_function(), or support.settled(page) once it has drawn every answer it asked for.")


ASKS = """
import threading
import unittest.mock as mock
import urllib.request

import support
from pyrite import server

httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
with mock.patch.object(support, "sleep") as waited:
    for path, agent in (("/", "Mozilla/5.0"), ("/api/alive", "Mozilla/5.0"), ("/api/alive", "Python-urllib"), ("/static/app.js", "Mozilla/5.0")):
        waited.reset_mock()
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}{path}", headers={"User-Agent": agent})).close()
        print(path, agent, [call.args[0] for call in waited.call_args_list])
httpd.shutdown()
httpd.server_close()
"""


def never_run(sources):
    """The classes with a test of their own that unittest passes over in silence: no TestCase, and no part of one. `sources` are
    the modules' texts by name. A class a module imports is the one of that name in the module it names."""
    trees = {name: ast.parse(text) for name, text in sources.items()}
    classes = {(name, node.name): node for name, tree in trees.items() for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    from_where = {(name, alias.asname or alias.name): (node.module, alias.name) for name, tree in trees.items() for node in ast.walk(tree)
                  if isinstance(node, ast.ImportFrom) for alias in node.names}
    modules = {(name, alias.asname or alias.name): alias.name for name, tree in trees.items() for node in ast.walk(tree)
               if isinstance(node, ast.Import) for alias in node.names}

    def bases(name, node):
        for base in node.bases:
            if isinstance(base, ast.Name):
                yield (name, base.id) if (name, base.id) in classes else from_where.get((name, base.id), (name, base.id))
            elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name):
                yield modules.get((name, base.value.id), base.value.id), base.attr

    def behind(key, seen):
        """Every class one is made of, itself among them."""
        if key not in seen:
            seen.add(key)
            for base in bases(key[0], classes[key]) if key in classes else ():
                behind(base, seen)
        return seen
    made_of = {key: behind(key, set()) for key in classes}
    run = set().union(*(parts for parts in made_of.values() if any(part[1] in ("TestCase", "IsolatedAsyncioTestCase") for part in parts)))
    return sorted(key for key, node in classes.items() if key not in run
                  and any(isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and item.name.startswith("test") for item in node.body))


class EveryTestRuns(unittest.TestCase):
    def test_no_class_with_tests_is_passed_over(self):
        here = Path(__file__).parent
        self.assertEqual(never_run({path.stem: path.read_text(encoding="utf-8") for path in here.glob("*.py")}), [])

    def test_which_classes_are(self):
        helpers = "import unittest\nclass Base(unittest.TestCase): pass\nclass Page:\n    def look(self): pass\nclass Mixed:\n    def test_a(self): pass\n"
        self.assertEqual(never_run({"helpers": helpers, "test_one": (
            "import unittest as u\nimport helpers as h\nfrom helpers import Base, Page as P, Mixed\n"
            "class Runs(Base):\n    def test_a(self): pass\nclass RunsToo(P, u.TestCase):\n    def test_a(self): pass\n"
            "class AndThis(Runs):\n    def test_b(self): pass\nclass Both(Mixed, h.Base): pass\n"
            "class Never(P):\n    def test_a(self): pass\nclass NorThis(h.Page):\n    async def test_a(self): pass\n"
            "class Alone:\n    def test_a(self): pass\nclass Helper:\n    def look(self): pass\n")}),
            [("test_one", "Alone"), ("test_one", "Never"), ("test_one", "NorThis")])


class Servers(unittest.TestCase):
    def test_slow_answers_hold_back_what_a_page_asks_for(self):
        for seconds, held in (("", "[]"), ("0.6", "[0.6]")):
            with self.subTest(seconds):
                env = {**os.environ, "PYRITE_TEST_SLOW_ANSWERS": seconds, "PYTHONPATH": str(CODE_ROOT / "tools" / "tests")}
                ran = subprocess.run([sys.executable, "-c", ASKS], env=env, capture_output=True, text=True, encoding="utf-8", timeout=50)
                self.assertEqual(ran.stdout.splitlines(), ["/ Mozilla/5.0 []", f"/api/alive Mozilla/5.0 {held}", "/api/alive Python-urllib []",
                                                           "/static/app.js Mozilla/5.0 []"], ran.stderr)

    def test_a_request_still_going_as_its_test_ends_ends_with_it(self):
        # Left to itself, a panel's note that its job was seen landed in the next test's database, on another job.
        begun, go, done = threading.Event(), threading.Event(), threading.Event()

        class Slow(server.Handler):
            def do_POST(self):
                begun.set()
                go.wait(30)
                done.set()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        with socket.create_connection(httpd.server_address) as asked:
            asked.sendall(b"POST / HTTP/1.0\r\n\r\n")
            self.assertTrue(begun.wait(30))
        httpd.shutdown()
        threading.Timer(0.2, go.set).start()
        httpd.server_close()
        self.assertTrue(done.is_set())


class AsItsServed(support.ClaudeRun, support.OnThePage):
    def test_a_request_still_going_as_the_page_closes_is_answered_with_what_the_test_stood_in(self):
        # Its database and its stand-ins for a run were taken away before the server was waited for.
        begun, seen = threading.Event(), []

        def late(handler):
            begun.set()
            time.sleep(0.5)
            seen.append((store.DB_PATH, tasks.start))
        real = tasks.start

        def look(page, dialogs):
            page.evaluate("() => { fetch('/api/late', { method: 'POST', body: '{}' }); }")
            self.assertTrue(begun.wait(30))
        with mock.patch.object(server.Handler, "_post", late):
            self.on_page(look)
        self.assertEqual([path for path, _start in seen], [self.root / "t.db"])
        self.assertIsNot(seen[0][1], real)


class Settled(test_announce.InTheBrowser):
    def test_an_answer_nobody_reads_is_over_too(self):
        def look(page):
            support.settled(page)
            page.set_default_timeout(5000)
            page.evaluate("() => fetch('/api/nothing-here').then((res) => res.ok)")
            support.settled(page)
            page.evaluate("() => new Response('{}').json()")  # Not an answer, so counted off as one it would leave less than none.
            page.evaluate("() => new Promise((done) => setTimeout(done))")
            support.settled(page)
        self.browse(look, "#radar")

    def test_a_page_opened_without_the_count_says_so(self):
        with self.assertRaisesRegex(AssertionError, "COUNT_ASKS"):
            support.settled(mock.Mock(**{"evaluate.return_value": False}))

    def test_its_once_every_answer_asked_for_is_drawn(self):
        def look(page):
            support.settled(page)
            held = []
            page.route("**/api/state", lambda route: held.append(route))
            page.evaluate("() => { refresh(); }")
            page.wait_for_function("() => stateAsked > stateDrawn")
            asking = page.evaluate("() => window.asking")
            page.evaluate("fetch('/api/alive').then((res) => res.json())")  # By its answer, the test has the other to let go.
            held[0].continue_()
            support.settled(page)
            return asking, page.evaluate("() => stateDrawn === stateAsked")
        self.assertEqual(self.browse(look, "#radar"), (1, True))


class TestTimeLimit(unittest.TestCase):
    def test_a_hung_test_prints_its_stack_and_fails_the_run(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            script = Path(tmp) / "hangs.py"
            script.write_text(HANGS, encoding="utf-8")
            env = {**os.environ, "PYRITE_TEST_LIMIT": "2", "PYTHONPATH": str(CODE_ROOT / "tools" / "tests")}
            started = time.monotonic()
            ran = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=50)
        self.assertLess(time.monotonic() - started, 50)
        self.assertNotEqual(ran.returncode, 0)
        self.assertIn("Timeout", ran.stderr)
        self.assertIn("test_waits_forever", ran.stderr)  # The stack names the test that hung.

    @unittest.skipIf(os.environ.get("PYRITE_TEST_LIMIT"), "PYRITE_TEST_LIMIT sets another limit for this run.")
    def test_the_limit_is_far_under_the_ci_job_limit(self):
        import support

        self.assertGreater(support.TEST_LIMIT_SECONDS, 60)
        self.assertLessEqual(support.TEST_LIMIT_SECONDS, 10 * 60)


# Tests that stamp a time on a day and read back the day. CI runs in UTC, where both are the same day.
STAMP_DAYS = ["test_worksearch.Activities", "test_post_quality.FreshnessSignals", "test_outcomes.FromTheDatabase"]


@unittest.skipUnless(hasattr(time, "tzset"), "Only POSIX can change the time zone of a running Python.")
class FarFromUTC(unittest.TestCase):
    # In POSIX's spelling, which needs no time zone database: XST-14 is 14 hours east of UTC, where noon in UTC is
    # tomorrow's 2 a.m., and YST11 is 11 hours west.
    ZONES = ("XST-14", "YST11")

    def test_tests_that_stamp_days_pass_far_from_utc(self):
        for zone in self.ZONES:
            result = unittest.TestResult()
            try:
                with mock.patch.dict(os.environ, {"TZ": zone}):
                    time.tzset()
                    unittest.defaultTestLoader.loadTestsFromNames(STAMP_DAYS).run(result)
            finally:
                time.tzset()
            with self.subTest(zone):
                self.assertGreater(result.testsRun, 10)
                self.assertEqual([f"{test.id()}\n{trace}" for test, trace in result.failures + result.errors], [])


if __name__ == "__main__":
    unittest.main()
