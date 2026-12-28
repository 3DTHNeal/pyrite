"""Pyrite as it really starts on Windows: under pythonw, with no window and nowhere to print, from a folder whose name has a
space and an accent in it (#789). Nothing here stands in for Python, the processes or the paths, so it runs on Windows alone,
as CI's two Windows cells do."""
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path
from time import monotonic, sleep

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import launch, schedule, store

# How long a start may take before it counts as one that hangs. It's near the most the suite gives a test, so a slow computer
# never fails one: a start that broke ends its process, and that's seen at once.
PATIENCE = 240


@unittest.skipUnless(sys.platform == "win32", "pythonw is only on Windows")
class WithNoWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "Programas de búsqueda"
        self.code, self.workspace, self.home = self.root / "Pyrite ü", self.root / "Mi búsqueda", self.root / "Jordán Ellis"
        self.home.mkdir(parents=True)
        shutil.copytree(support.CODE_ROOT / "tools", self.code / "tools", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copytree(support.CODE_ROOT / "example", self.code / "example", ignore=shutil.ignore_patterns("data"))
        # What a person's own sign-in has, and none of this test run's own workspace: a task knows only what .pyrite-home says.
        env = {**os.environ, "USERPROFILE": str(self.home), "HOME": str(self.home), "LOCALAPPDATA": str(self.home), "APPDATA": str(self.home)}
        env.pop("PYRITE_HOME", None)
        for patcher in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(store, "CODE_ROOT", self.code),
                        mock.patch.object(launch, "CODE_ROOT", self.code), mock.patch.object(launch, "ROOT", self.workspace)):
            patcher.start()
            self.addCleanup(patcher.stop)
        made = subprocess.run([sys.executable, str(self.code / "tools" / "pyrite.py"), "init", str(self.workspace), "--name", "Jordan Ellis", "--blank"],
                              capture_output=True, check=False, stdin=subprocess.DEVNULL, timeout=PATIENCE)
        self.assertEqual(made.returncode, 0, made.stderr.decode("utf-8", "replace"))
        # It asks GitHub for a newer version otherwise. A new workspace watches no board and reads no mail, so nothing else is asked.
        search = self.workspace / "profile" / "search.toml"
        text, found = re.subn(r"(?m)^check_updates = true$", "check_updates = false", search.read_text(encoding="utf-8"))
        self.assertEqual(found, 1)
        search.write_text(text, encoding="utf-8", newline="\n")

    def log(self) -> str:
        kept = self.home / ".config" / "pyrite" / "errors.log"
        return kept.read_text(encoding="utf-8") if kept.is_file() else ""

    def as_scheduled(self, run_id: str) -> int:
        """Start a run with the very command line its task holds, and wait for it to end."""
        exe, arguments = schedule._command(schedule.BY_ID[run_id])
        self.assertEqual(Path(exe).name, "pythonw.exe")
        # Given nowhere to print, as the scheduler gives none. With any of the three set here, it gets this test's own for the rest.
        child = subprocess.Popen(f'"{exe}" {arguments}', cwd=self.home, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        self.addCleanup(self.end, child)
        return child.wait(PATIENCE)

    def end(self, child: subprocess.Popen) -> None:
        child.kill()  # Nothing, for one that has ended.
        child.wait(PATIENCE)

    def test_a_scheduled_board_check_runs_to_its_end(self):
        self.assertEqual(self.as_scheduled("pan"), 0, self.log())
        with closing(sqlite3.connect(self.workspace / "data" / "pyrite.db")) as conn:
            self.assertEqual(conn.execute("SELECT kind, ok FROM tasks").fetchall(), [("sweep", 1)])
        self.assertEqual(self.log(), "")

    def test_one_that_dies_before_it_opens_the_database_says_so_in_the_log(self):
        self.workspace.rename(self.root / "Moved")
        self.assertNotEqual(self.as_scheduled("pan"), 0)
        self.assertIn("A run with no window, `sweep`, ended\n  SystemExit", self.log())
        self.assertNotIn("squeda", self.log())  # No path, which can have a name in it.

    def test_the_dashboard_starts_and_answers(self):
        for _ in range(3):  # Another program can take a port between its being found free and the dashboard's asking for it.
            with closing(socket.socket()) as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            child = launch.start(port)
            self.addCleanup(self.end, child)
            self.assertEqual(Path(child.args[0]).name, "pythonw.exe")
            until = monotonic() + PATIENCE
            while child.poll() is None and monotonic() < until:
                if launch.answering(port, timeout=30):
                    self.assertEqual(self.log(), "")
                    return
                sleep(0.2)
            self.assertIsNotNone(child.poll(), "It's going and hasn't answered.")
        self.fail(f"It ended each time it was started. Its log says:\n{self.log()}")


if __name__ == "__main__":
    unittest.main()
