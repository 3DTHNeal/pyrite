"""The double-click launchers for macOS and Linux, Pyrite.command and Pyrite.desktop, which both start Pyrite.sh: it
does what Pyrite.cmd does on Windows. Each test runs the real script in a throwaway copy of the code folder, with a
stand-in for Python on PATH, so nothing here makes a real venv, installs anything or starts a server."""
import os
import shlex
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
    case "$2" in
        *"import docx"*) [ -e "$here/../installed" ] && exit 0; exit 1 ;;
    esac
    [ "$(basename "$0")" = "${FAKE_OLD_NAME:-none}" ] && exit 1
    exit "${FAKE_VERSION_OLD:-0}"
fi
echo "run $*" >> "$log"
if [ "$2" = "pip" ] && [ "${FAKE_EXIT:-0}" = 0 ]; then
    : > "$here/../installed"
fi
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
        (self.code / "tools" / "pyrite.py").write_text("", encoding="utf-8")
        self.bin = Path(tmp.name) / "bin"
        self.bin.mkdir()
        self.calls = Path(tmp.name) / "calls.txt"
        self.calls.touch()
        # The tools a script this small uses, and nothing else from this computer, so no real Python is found.
        for tool in ("sh", "dirname", "basename", "mkdir", "cp", "chmod", "rm", "cat", "pwd", "readlink", "uname"):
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
        for name in ("Pyrite.sh", "Pyrite.command", "Pyrite.desktop"):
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

    def test_a_first_start_says_libreoffice_is_needed_for_pdfs_and_how_to_get_it(self):
        self.python()
        code, said, _calls = self.launch()
        self.assertEqual(code, 0, said)
        self.assertIn("LibreOffice isn't installed", said)
        self.assertIn("libreoffice", said.split("LibreOffice isn't installed", 1)[1].lower())
        self.assertLess(said.index("LibreOffice"), said.index("Done."))

    def test_with_libreoffice_there_is_no_note(self):
        self.python()
        soffice = self.bin / "soffice"
        soffice.write_text("#!/bin/sh\n", encoding="utf-8")
        soffice.chmod(0o755)
        code, said, _calls = self.launch()
        self.assertEqual(code, 0, said)
        self.assertNotIn("LibreOffice", said)

    def test_a_later_start_only_opens(self):
        self.python()
        self.launch()
        self.calls.write_text("", encoding="utf-8")
        code, said, calls = self.launch()
        self.assertEqual((code, calls), (0, ["run tools/pyrite.py open"]))
        self.assertNotIn("first time", said)

    def test_an_update_that_was_cut_off_is_put_right_before_anything_of_pyrites_runs(self):
        self.python()
        self.launch()
        left = self.code / ".git" / "pyrite-update"
        left.mkdir(parents=True)
        (self.code / "tools" / "pyrite.py").unlink()  # The file git was cut off writing.
        for marker, first in ((False, None), (True, "run .git/pyrite-update/finish.py .")):
            with self.subTest(marker=marker):
                if marker:
                    (left / "marker.json").write_text("{}", encoding="utf-8")
                self.calls.write_text("", encoding="utf-8")
                _code, _said, calls = self.launch()
                self.assertEqual(calls[0] if calls else None, first)
        (self.code / "tools" / "pyrite.py").write_text("", encoding="utf-8")
        self.calls.write_text("", encoding="utf-8")
        self.assertEqual(self.launch(), (0, "", ["run .git/pyrite-update/finish.py .", "run tools/pyrite.py open"]))
        self.calls.write_text("", encoding="utf-8")
        code, said, calls = self.launch(FAKE_EXIT="1")
        self.assertEqual((code, calls), (1, ["run .git/pyrite-update/finish.py ."]))
        self.assertIn("Pyrite couldn't open, as it says above.", said)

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

    def test_an_older_python3_is_passed_over_for_a_newer_one(self):
        self.python("python3")
        self.python("python3.12")
        code, said, calls = self.launch(FAKE_OLD_NAME="python3")
        self.assertEqual(code, 0, said)
        self.assertEqual(calls[-1], "run tools/pyrite.py open")

    def test_an_install_cut_short_is_made_again(self):
        # Closing the window during pip leaves a venv with nothing installed, which the next start finishes.
        self.python()
        self.launch()
        (self.code / ".venv" / "installed").unlink()
        self.calls.write_text("", encoding="utf-8")
        code, said, calls = self.launch()
        self.assertEqual(code, 0, said)
        self.assertIn("-m pip install", " ".join(calls))
        self.assertEqual(calls[-1], "run tools/pyrite.py open")

    def test_started_through_a_link_it_works_in_the_folder_it_lives_in(self):
        self.python()
        link = self.bin / "Pyrite.sh"
        os.symlink(self.code / "Pyrite.sh", link)
        result = subprocess.run([str(link)], cwd=self.bin, capture_output=True, text=True, timeout=30,
                                stdin=subprocess.DEVNULL, env={"PATH": str(self.bin), "CALLS": str(self.calls), "HOME": str(self.bin)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.code / ".venv").exists())
        self.assertFalse((self.bin / ".venv").exists())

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
        self.assertIn("couldn't open", said)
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

    def test_the_desktop_file_linked_from_the_desktop_starts_the_launcher_beside_the_real_file(self):
        # %k is the link's own path, as a file manager passes it, so the launcher is looked for beside what it links to.
        shutil.copy2(CODE_ROOT / "Pyrite.desktop", self.code / "Pyrite.desktop")
        started = self.code / "started"
        (self.code / "Pyrite.sh").write_text(f"#!/bin/sh\n: > '{started}'\n", encoding="utf-8")
        desktop = self.bin.parent / "Desktop"
        desktop.mkdir()
        os.symlink(self.code / "Pyrite.desktop", desktop / "Pyrite.desktop")
        exec_line = next(line for line in (self.code / "Pyrite.desktop").read_text(encoding="utf-8").splitlines()
                         if line.startswith("Exec="))
        args = [str(desktop / "Pyrite.desktop") if arg == "%k" else arg for arg in shlex.split(exec_line.removeprefix("Exec="))]
        result = subprocess.run(args, cwd=desktop, capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL,
                                env={"PATH": str(self.bin), "HOME": str(self.bin)})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(started.exists())


class WindowsLauncher(unittest.TestCase):
    """Pyrite.cmd, read rather than run, since cmd.exe is only on Windows."""

    def test_a_venv_whose_install_was_cut_short_is_made_again(self):
        # As Pyrite.sh does: a venv with python.exe but not what Pyrite needs, such as one whose pip was closed halfway,
        # is taken away and made again, rather than opened and failing on the first draft.
        text = (CODE_ROOT / "Pyrite.cmd").read_text(encoding="utf-8")
        before_open = text.split(":open", 1)[0]
        self.assertIn('".venv\\Scripts\\python.exe" -c "import docx"', before_open)
        check = before_open.split('-c "import docx"', 1)[1]
        self.assertIn("if errorlevel 1 goto remakevenv", check)
        remake = text.split(":remakevenv", 1)[1]
        self.assertEqual(remake.split("goto makevenv", 1)[0].strip().splitlines()[-1].strip(), "rmdir /s /q .venv")


    def test_what_is_left_after_a_mend_is_in_one_block(self):
        # Putting a cut-off update right can change Pyrite.cmd, and cmd.exe goes on from the same place in the changed file. A
        # bracketed block it has read whole, up to where it ends for good.
        rows = (CODE_ROOT / "Pyrite.cmd").read_text(encoding="utf-8").split("\n:open\n", 1)[1].split("\n:", 1)[0].splitlines()
        rows = [row for row in rows if row and not row.strip().startswith("rem ")]
        self.assertEqual((rows[0], rows[-2:]), ("(", ["    exit /b 0", ")"]))
        inside = "\n".join(rows[1:-1])
        self.assertTrue(all(row.startswith("    ") for row in rows[1:-1]), rows)
        self.assertLess(inside.index("finish.py"), inside.index("tools\\pyrite.py open"))
        self.assertNotIn("%", inside)  # A variable in a block is read before any of it runs.
        self.assertNotIn("goto", inside)


class SystemdUnits(unittest.TestCase):
    """The units docs/schedule.md has you copy on Linux: one service and timer for each run, as Settings › Daily run
    makes on Windows."""

    units = CODE_ROOT / "tools" / "pyrite" / "systemd"

    def test_the_daily_run_has_a_unit_and_a_timer_after_the_pan(self):
        service = (self.units / "pyrite-run.service").read_text(encoding="utf-8")
        timer = (self.units / "pyrite-run.timer").read_text(encoding="utf-8")
        self.assertIn("tools/pyrite.py run", service)
        self.assertIn("Type=oneshot", service)
        self.assertIn("OnCalendar=*-*-* 07:00:00", timer)
        # A user unit's PATH has no ~/.local/bin, where Claude Code's installer puts it.
        self.assertIn("%h/.local/bin", service)
        self.assertIn("Persistent=true", timer)
        pan = (self.units / "pyrite-sweep.timer").read_text(encoding="utf-8")
        self.assertIn("OnCalendar=*-*-* 05:15:00", pan)

    def test_the_pan_finds_claude_code_too(self):
        # Checking mail through the Gmail connector runs Claude Code, from ~/.local/bin as the daily run does.
        service = (self.units / "pyrite-sweep.service").read_text(encoding="utf-8")
        self.assertIn("Environment=PATH=%h/.local/bin:", service)

    def test_the_dashboard_stays_under_systemd_after_it_restarts_itself(self):
        # Update, Put back and setup replace the dashboard's process with the new one under systemd, rather than start
        # a separate one, so `systemctl --user stop` and `restart` still reach it and stopping the unit stops it (#314).
        service = (self.units / "pyrite-dashboard.service").read_text(encoding="utf-8")
        self.assertIn("tools/pyrite.py serve", service)
        self.assertNotIn("KillMode", service)


if __name__ == "__main__":
    unittest.main()
