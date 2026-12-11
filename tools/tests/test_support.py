"""The suite's own safety nets, in support.py."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
from pathlib import Path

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
