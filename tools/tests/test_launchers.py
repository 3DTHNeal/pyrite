"""The double-click launchers for macOS and Linux, Pyrite.command and Pyrite.desktop, which both start Pyrite.sh: it
does what Pyrite.cmd does on Windows. Each test runs the real script in a throwaway copy of the code folder, with a
stand-in for Python on PATH, so nothing here makes a real venv, installs anything or starts a server."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CODE_ROOT

# A stand-in python3: `-m venv DIR` makes DIR/bin/python as a copy of itself, `-c` answers the version check with
# FAKE_VERSION_OK, and anything else is written to calls.txt, so a test can see what the launcher ran.
FAKE_PYTHON = """#!/bin/sh
here="$(cd "$(dirname "$0")" && pwd)"
log="$CALLS"
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
    mkdir -p "$3/bin" && cp "$0" "$3/bin/python" && chmod +x "$3/bin/python"
    echo "venv $3" >> "$log"
    exit 0
fi
if [ "$1" = "-c" ]; then
    exit "${FAKE_VERSION_OLD:-0}"
fi
echo "run $*" >> "$log"
exit "${FAKE_EXIT:-0}"
"""


@unittest.skipIf(sys.platform == "win32", "the macOS and Linux launchers are shell scripts")
class Launcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.code = Path(tmp.name) / "pyrite"
        (self.code / "tools").mkdir(parents=True)
        for name in ("Pyrite.sh", "Pyrite.command"):
            shutil.copy2(CODE_ROOT / name, self.code / name)
        (self.code / "tools" / "requirements.txt").write_text("python-docx\n", encoding="utf-8")
        self.bin = Path(tmp.name) / "bin"
        self.bin.mkdir()
        self.calls = Path(tmp.name) / "calls.txt"
        self.calls.touch()
        # The tools a script this small uses, and nothing else from this computer, so no real Python is found.
        for tool in ("sh", "dirname", "mkdir", "cp", "chmod", "rm", "cat", "pwd"):
            found = shutil.which(tool, path=os.pathsep.join(("/bin", "/usr/bin"))) or shutil.which(tool)
            if found:
                os.symlink(found, self.bin / tool)

    def python(self, name="python3"):
        path = self.bin / name
        path.write_text(FAKE_PYTHON, encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)

    def launch(self, script="Pyrite.sh", **env):
        result = subprocess.run([str(self.code / script)], cwd=self.bin, capture_output=True, text=True, timeout=30,
                                stdin=subprocess.DEVNULL,
                                env={"PATH": str(self.bin), "CALLS": str(self.calls), "HOME": str(self.bin), **env})
        return result.returncode, result.stdout + result.stderr, self.calls.read_text(encoding="utf-8").splitlines()

    def test_both_launchers_are_executable(self):
        for name in ("Pyrite.sh", "Pyrite.command"):
            self.assertTrue(os.access(CODE_ROOT / name, os.X_OK), f"{name} needs its executable bit for a double-click")

    def test_a_first_start_makes_the_venv_installs_and_opens(self):
        self.python()
        code, said, calls = self.launch()
        self.assertEqual(code, 0, said)
        self.assertEqual(calls[0], "venv .venv")
        self.assertIn("-m pip install", calls[1])
        self.assertIn("-r tools/requirements.txt", calls[1])
        self.assertEqual(calls[2], "run tools/pyrite.py open")
        self.assertIn("for the first time", said)
        self.assertIn("making your workspace", said)

    def test_a_later_start_only_opens(self):
        self.python()
        self.launch()
        self.calls.write_text("", encoding="utf-8")
        code, said, calls = self.launch()
        self.assertEqual((code, calls), (0, ["run tools/pyrite.py open"]))
        self.assertNotIn("first time", said)

    def test_the_mac_launcher_does_the_same(self):
        self.python()
        code, said, calls = self.launch("Pyrite.command")
        self.assertEqual(code, 0, said)
        self.assertEqual(calls[-1], "run tools/pyrite.py open")

    def test_a_newer_versioned_python_is_used_when_python3_is_missing(self):
        self.python("python3.12")
        code, said, calls = self.launch()
        self.assertEqual(code, 0, said)
        self.assertEqual(calls[-1], "run tools/pyrite.py open")

    def test_no_python_says_where_to_get_one_and_changes_nothing(self):
        code, said, calls = self.launch()
        self.assertEqual(code, 1)
        self.assertIn("Python 3.11 or newer", said)
        self.assertIn("python.org", said)
        self.assertFalse((self.code / ".venv").exists())
        self.assertEqual(calls, [])

    def test_an_old_python_is_taken_away_so_the_next_start_tries_again(self):
        self.python()
        code, said, calls = self.launch(FAKE_VERSION_OLD="1")
        self.assertEqual(code, 1)
        self.assertIn("older", said)
        self.assertFalse((self.code / ".venv").exists())
        self.assertNotIn("run tools/pyrite.py open", calls)

    def test_a_failed_install_is_taken_away_and_says_so(self):
        self.python()
        code, said, calls = self.launch(FAKE_EXIT="1")
        self.assertEqual(code, 1)
        self.assertIn("couldn't install", said)
        self.assertFalse((self.code / ".venv").exists())

    def test_a_failed_open_keeps_its_message_and_the_venv(self):
        self.python()
        self.launch()
        code, said, calls = self.launch(FAKE_EXIT="2")
        self.assertEqual(code, 1)
        self.assertTrue((self.code / ".venv" / "bin" / "python").exists())

    def test_the_desktop_file_starts_the_launcher_beside_it(self):
        text = (CODE_ROOT / "Pyrite.desktop").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("[Desktop Entry]\n"))
        self.assertIn("Type=Application\n", text)
        self.assertIn("Terminal=true\n", text)
        # %k is where the desktop file is, so it works wherever Pyrite was cloned.
        exec_line = next(line for line in text.splitlines() if line.startswith("Exec="))
        self.assertIn("%k", exec_line)
        self.assertIn("Pyrite.sh", exec_line)



class SystemdUnits(unittest.TestCase):
    """The units docs/schedule.md has you copy on Linux: one service and timer for each run, as Settings › Daily run
    makes on Windows."""

    def test_the_daily_run_has_a_unit_and_a_timer_after_the_pan(self):
        units = CODE_ROOT / "tools" / "pyrite" / "systemd"
        service = (units / "pyrite-run.service").read_text(encoding="utf-8")
        timer = (units / "pyrite-run.timer").read_text(encoding="utf-8")
        self.assertIn("tools/pyrite.py run", service)
        self.assertIn("Type=oneshot", service)
        self.assertIn("OnCalendar=*-*-* 07:00:00", timer)
        self.assertIn("Persistent=true", timer)
        pan = (units / "pyrite-sweep.timer").read_text(encoding="utf-8")
        self.assertIn("OnCalendar=*-*-* 05:15:00", pan)


if __name__ == "__main__":
    unittest.main()
