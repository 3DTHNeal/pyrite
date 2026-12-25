"""The web-research runs (an employer's culture, an industry's outlook, local taxes) share one way to start in the
background and one record of how the latest run went. And the small helpers every module shares."""
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock as mock
from datetime import UTC, datetime, timedelta
from pathlib import Path

from support import CODE_ROOT

from pyrite import claude_code, research, store, util


class Record(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.record = research.Record(Path(self.tmp.name) / "deep" / "acme.json", {"company": "Acme"}, time_limit=15)

    def test_nothing_run_yet_has_no_state(self):
        self.assertEqual(self.record.status()["state"], None)

    def test_a_run_goes_from_running_to_done_with_its_report(self):
        self.record.begin()
        self.assertEqual(self.record.status()["state"], "running")
        self.assertEqual(self.record.status()["detail"], "Searching the web")
        self.record.finish(True, "Done", {"points": 3})
        status = self.record.status()
        self.assertEqual((status["state"], status["report"]), ("done", {"points": 3}))
        self.assertIsNotNone(status["finished_at"])
        self.assertEqual(self.record.load()["company"], "Acme")

    def test_a_failed_redo_keeps_the_last_report(self):
        self.record.finish(True, "Done", {"points": 3})
        self.record.begin()
        self.assertEqual(self.record.status()["report"], {"points": 3})
        self.record.finish(False, "It broke")
        self.assertEqual((self.record.status()["state"], self.record.status()["report"]), ("failed", {"points": 3}))

    def test_a_run_running_past_its_limit_died(self):
        self.record.begin()
        old = (datetime.now(UTC) - timedelta(minutes=21)).isoformat(timespec="seconds")
        self.record.save({**self.record.load(), "started_at": old})
        self.assertEqual((self.record.status()["state"], self.record.status()["detail"]), ("failed", research.DIED))

    def test_its_process_says_whether_its_going_whatever_the_clock_says(self):
        # The clock was put right, or back, while it ran: a second one would be paid for again.
        self.record.begin()
        self.record.mine()
        for minutes in (60 * 24 * 40, 6, -21):
            with self.subTest(minutes=minutes):
                at = (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat(timespec="seconds")
                self.record.save({**self.record.load(), "started_at": at})
                self.assertEqual(self.record.status()["state"], "running")
        self.record.save({**self.record.load(), "process": {"pid": os.getpid(), "pid_started": "another's"}, "started_at": store.now()})
        self.assertEqual((self.record.status()["state"], self.record.status()["detail"]), ("failed", research.DIED))
        self.record.begin()  # The next one's process isn't known yet.
        self.assertEqual(self.record.status()["state"], "running")

    def test_a_damaged_file_reads_as_no_run(self):
        self.record.path.parent.mkdir(parents=True)
        self.record.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.record.load(), {})
        self.record.path.write_text("[1, 2]", encoding="utf-8")
        self.assertEqual(self.record.load(), {})


class Launch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.record = research.Record(Path(self.tmp.name) / "r.json", {"name": "Robotics"}, time_limit=15)

    def launch(self):
        research.launch(self.record, ["outlook", "Robotics"], cant="the outlook can't be written", what="research")

    def test_without_claude_code_it_says_so_and_records_nothing(self):
        with mock.patch.object(claude_code, "find_claude", return_value=None), self.assertRaisesRegex(ValueError, "the outlook can't be written"):
            self.launch()
        self.assertEqual(self.record.load(), {})

    def test_signed_out_it_says_how_to_sign_in(self):
        with mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=False), self.assertRaisesRegex(ValueError, "sign"):
            self.launch()
        self.assertEqual(self.record.load(), {})

    def test_it_starts_a_worker_of_its_own_and_records_the_run(self):
        with mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=True), \
                mock.patch.object(claude_code.subprocess, "Popen") as popen:
            self.launch()
        self.assertEqual(popen.call_args.args[0][-3:], ["outlook", "Robotics", "--worker"])
        self.assertEqual(self.record.status()["state"], "running")

    def test_a_worker_that_cannot_start_is_recorded_as_failed(self):
        with mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=True), \
                mock.patch.object(claude_code.subprocess, "Popen", side_effect=OSError("no python")), \
                self.assertRaisesRegex(ValueError, "Couldn't start the research: no python"):
            self.launch()
        self.assertEqual(self.record.status()["state"], "failed")

    def test_the_research_modules_start_their_runs_only_through_here(self):
        for name in ("culture.py", "outlook.py", "localtax.py"):
            text = (CODE_ROOT / "tools" / "pyrite" / name).read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertNotIn("subprocess.Popen", text)
                self.assertNotIn("find_claude()", text.split("def run(")[0])


class Helpers(unittest.TestCase):
    def test_version_is_the_same_for_the_same_content_in_any_order(self):
        self.assertEqual(util.version({"a": 1, "b": [1, 2]}), util.version({"b": [1, 2], "a": 1}))
        self.assertNotEqual(util.version({"a": 1}), util.version({"a": 2}))
        self.assertEqual(len(util.version("text")), 16)

    def test_plural(self):
        self.assertEqual(util.plural(1, "source"), "1 source")
        self.assertEqual(util.plural(0, "source"), "0 sources")
        self.assertEqual(util.plural(2, "company", "companies"), "2 companies")

    def test_metro_names_match_however_each_list_writes_them(self):
        for name in ("Madison, WI MSA", "Madison, WI Metropolitan Statistical Area", "Madison, WI (Metropolitan Statistical Area)",
                     "  madison,  WI  "):
            with self.subTest(name):
                self.assertEqual(util.plain_metro_name(name), "madison, wi")

    def test_an_atomic_write_leaves_the_whole_file_and_nothing_beside_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "f.json"
            util.write_atomic(path, "one")
            util.write_atomic(path, "two")
            self.assertEqual(path.read_text(encoding="utf-8"), "two")
            self.assertEqual([p.name for p in path.parent.iterdir()], ["f.json"])

    def test_a_file_is_on_the_disk_before_it_takes_the_name(self):
        # After a power cut, some systems keep the new name with nothing in it (#824).
        with tempfile.TemporaryDirectory() as tmp:
            did = []
            fsync, replace = util.os.fsync, util.os.replace
            with mock.patch.object(util.os, "fsync", side_effect=lambda handle: (did.append("flushed"), fsync(handle))), \
                    mock.patch.object(util.os, "replace", side_effect=lambda *names: (did.append("moved"), replace(*names))):
                util.write_atomic(Path(tmp) / "facts.md", "- A fact")
            self.assertEqual(did[:2], ["flushed", "moved"])

    def test_a_disk_that_wont_take_it_leaves_the_file_as_it_was(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "facts.md"
            path.write_text("- A fact", encoding="utf-8")
            with mock.patch.object(util.os, "fsync", side_effect=OSError(5, "Input/output error")), self.assertRaises(OSError):
                util.write_atomic(path, "- Another")
            self.assertEqual(path.read_text(encoding="utf-8"), "- A fact")
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["facts.md"])

    @unittest.skipIf(sys.platform == "win32", "Windows has no permission bits beyond read-only for os.chmod to keep.")
    def test_a_rewritten_file_keeps_its_permissions_and_a_new_one_gets_the_usual(self):
        import os
        import stat
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "search.toml"
            path.write_text("old", encoding="utf-8")
            path.chmod(0o640)
            util.write_atomic(path, "new")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            fresh = Path(tmp) / "fresh.json"
            util.write_atomic(fresh, "{}")
            umask = os.umask(0)
            os.umask(umask)
            self.assertEqual(stat.S_IMODE(fresh.stat().st_mode), 0o666 & ~umask)

    def test_only_a_file_held_open_elsewhere_reads_as_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.txt"
            with mock.patch.object(util.os, "replace", side_effect=PermissionError), mock.patch.object(util.time, "sleep"), \
                    self.assertRaises(util.Busy):
                util.write_atomic(path, "x")
            with mock.patch.object(util.tempfile, "mkstemp", side_effect=PermissionError), self.assertRaises(PermissionError) as caught:
                util.write_atomic(path, "x")
            self.assertNotIsInstance(caught.exception, util.Busy)

    def test_two_writers_at_once_never_trample_each_others_temporary_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.txt"
            texts = [str(n) * 50_000 for n in range(8)]
            threads = [threading.Thread(target=util.write_atomic, args=(path, text)) for text in texts]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertIn(path.read_text(encoding="utf-8"), texts)
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["f.txt"])

    def test_no_module_writes_a_fixed_temporary_name(self):
        for path in sorted((CODE_ROOT / "tools" / "pyrite").glob("*.py")):
            with self.subTest(path.name):
                self.assertNotIn('.name + ".tmp"', path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
