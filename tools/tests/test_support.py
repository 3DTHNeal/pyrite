"""The suite's own safety nets, in support.py."""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
from functools import lru_cache
from pathlib import Path

import support
from support import CODE_ROOT  # Points Pyrite at a throwaway workspace before it loads.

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

    def test_no_test_holds_a_read_to_a_number_of_seconds(self):
        # A limit in seconds passes on a quick computer and fails on a busy one. These three time a wait, not a read.
        waits = {"test_support.py", "test_draft_hold.py", "test_autofill.py"}
        found = {path.name for path in Path(__file__).parent.glob("test_*.py")
                 if re.search(r"assertLess\w*\([^\n]*\bmonotonic(?:_ns)?\(|\b(?:process_time|perf_counter)(?:_ns)?\(", path.read_text(encoding="utf-8"))}
        self.assertEqual(found - waits, set(), "Use support.assert_linear")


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
