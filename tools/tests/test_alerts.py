"""Alerts that don't pile up on Windows: one that collects the unread ones, one code at a time, and none from the tests."""
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path
from time import sleep

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import confirm, health, notices, notify, server, store


class Screen:
    """Stands in for Windows PowerShell and the notifications it holds: what each script Pyrite runs would do to them, as
    measured on Windows 11. A tag shown again while its last is still there makes no popup, so that's a fault here."""

    def __init__(self):
        self.up: list[dict[str, str]] = []  # Oldest first.
        self.popups = 0
        self.fails = self.unreadable = False
        self.slow = 0.0  # Seconds between reading what's there and changing it, as PowerShell takes.
        self.guard = threading.Lock()

    def run(self, command, env, **_):
        before = list(self.up)
        sleep(self.slow)
        with self.guard:
            said = {name.removeprefix("PYRITE_NOTIFY_").lower(): value for name, value in env.items() if name.startswith("PYRITE_NOTIFY_")}
            script = notify.decoded(command)
            if script == notify.WINDOWS_REMOVE:
                self.up = [a for a in self.up if not (a["group"] == said["group"] and said["tag"] in ("", a["tag"]))]
                return subprocess.CompletedProcess(command, 0, b"", b"")
            assert script == notify.WINDOWS_SCRIPT
            if self.fails:
                return subprocess.CompletedProcess(command, 1, b"", b"")
            unread = bool(said["last"]) and not self.unreadable and any(
                (a["tag"], a["group"]) == (said["last"], said["group"]) for a in before)
            shown = {part: said[f"with_{part}" if unread else part] for part in ("title", "body", "close")}
            if unread:
                self.up = [a for a in self.up if (a["tag"], a["group"]) != (said["last"], said["group"])]
            if said["only"]:
                self.up = [a for a in self.up if a["group"] != said["group"]]
            assert not any((a["tag"], a["group"]) == (said["tag"], said["group"]) for a in self.up), "shown with no popup"
            self.up.append({**shown, "tag": said["tag"], "group": said["group"]})
            self.popups += 1
            return subprocess.CompletedProcess(command, 0, b"with\r\n" if unread else b"alone\r\n", b"")

    def titles(self):
        return [a["title"] for a in self.up]


class OnWindows(unittest.TestCase):
    def setUp(self):
        self.screen = Screen()
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        for patcher in (
            mock.patch.dict(os.environ), mock.patch.object(notify.sys, "platform", "win32"),
            mock.patch.object(notify.shutil, "which", return_value="powershell.exe"),
            mock.patch.object(notify.subprocess, "run", self.screen.run),
            mock.patch.object(notify.tempfile, "gettempdir", return_value=self.folder.name),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop(notify.QUIET, None)  # What keeps the tests' alerts off a real screen: here the screen is a stand-in.
        self.addCleanup(notify._removals.clear)
        self.addCleanup(lambda: [timer.cancel() for timer in notify._removals.values()])

    def tell(self, line, about=(), adds=False, title="Pyrite needs a look"):
        return notify.send(title, f"{line} Open Pyrite to see why.", line, about, adds)

    def removed(self):
        """Wait for the threads that take a code off the screen, but for one waiting until a code expires."""
        for thread in [t for t in threading.enumerate() if t.name == notify.REMOVING and getattr(t, "interval", 0) == 0]:
            thread.join(30)


class OneAlert(OnWindows):
    def test_one_alone_keeps_its_own_words(self):
        self.assertTrue(self.tell("The daily run failed."))
        self.assertEqual([(a["title"], a["body"], a["close"]) for a in self.screen.up],
                         [("Pyrite needs a look", "The daily run failed. Open Pyrite to see why.", "Close")])

    def test_the_unread_ones_are_collected_into_one_that_one_press_closes(self):
        for line in ("The daily run failed.", "Backups are behind.", "Disk space is low."):
            self.assertTrue(self.tell(line))
        [alert] = self.screen.up
        self.assertEqual(alert["title"], "Pyrite: 3 alerts")
        self.assertEqual(alert["body"].split("\n"),
                         ["Disk space is low.", "Backups are behind.", "The daily run failed.", "Open Pyrite to see them."])
        self.assertEqual(alert["close"], "Close all")
        self.assertEqual(self.screen.popups, 3)

    def test_a_closed_one_isnt_brought_back(self):
        self.tell("The daily run failed.")
        self.tell("Backups are behind.")
        self.screen.up.clear()
        self.tell("Disk space is low.")
        self.assertEqual(self.screen.titles(), ["Pyrite needs a look"])
        self.assertNotIn("daily run", self.screen.up[0]["body"])
        self.tell("The board check failed.")
        self.assertEqual(self.screen.titles(), ["Pyrite: 2 alerts"])

    def test_the_same_line_shows_once_but_each_find_of_mail_counts(self):
        for _ in range(3):
            self.tell("The daily run failed.")
        self.assertEqual(self.screen.titles(), ["Pyrite needs a look"])
        for _ in range(2):
            self.tell("1 possible reply in mail.", adds=True)
        self.assertEqual(self.screen.titles(), ["Pyrite: 3 alerts"])

    def test_a_newer_closing_soon_replaces_the_older(self):
        self.tell("2 jobs close within two days.", ["closing"])
        self.tell("Disk space is low.")
        self.tell("1 job closes within two days.", ["closing"])
        self.assertEqual(self.screen.titles(), ["Pyrite: 2 alerts"])
        self.assertNotIn("2 jobs", self.screen.up[0]["body"])

    def test_whats_put_right_takes_the_place_of_what_was_wrong(self):
        self.tell("Backups are behind.", ["backup"])
        self.tell("Disk space is low and calls to Claude keep failing.", ["disk", "claude"])
        self.tell("Disk: back to normal.", ["disk"])  # Claude isn't, so that line stays.
        self.assertIn("Claude keep failing", self.screen.up[0]["body"])
        self.tell("Claude calls: back to normal.", ["claude"])
        self.assertEqual(self.screen.up[0]["body"].split("\n"), ["Claude calls: back to normal.", "Disk: back to normal.",
                                                                 "Backups are behind.", "Open Pyrite to see them."])

    def test_what_a_run_made_outlasts_its_recovery_and_a_later_failure(self):
        self.tell("The daily run didn't finish.", ["run"])
        self.tell("The daily run finished: 3 drafts ready to send, 0 blocked.", ["run", "finished"])
        self.assertEqual(self.screen.titles(), ["Pyrite needs a look"])
        self.tell("Daily run: back to normal.", ["run"])
        self.tell("The daily run didn't finish.", ["run"])
        self.assertEqual(self.screen.titles(), ["Pyrite: 2 alerts"])
        self.assertIn("3 drafts ready", self.screen.up[0]["body"])

    def test_more_than_fit_are_counted_never_cut_off(self):
        for number in range(5):
            self.tell(f"Alert number {number}.")
        [alert] = self.screen.up
        self.assertEqual(alert["title"], "Pyrite: 5 alerts")
        self.assertEqual(alert["body"].split("\n"), ["Alert number 4.", "Alert number 3.", "Alert number 2.",
                                                     "And 2 more. Open Pyrite to see them."])

    def test_lines_that_wrap_leave_room_for_fewer(self):
        wide = "x" * (notify.WINDOWS_ROW + 1)
        for number in range(3):
            self.tell(f"{number}{wide}")
        lines = self.screen.up[0]["body"].split("\n")
        self.assertEqual((len(lines), lines[-1]), (2, "And 2 more. Open Pyrite to see them."))
        self.tell("y" * notify.WINDOWS_ROW * 9)  # Too long for any room: still shown, since it's the news.
        self.assertTrue(self.screen.up[0]["body"].startswith("yyy"))

    def test_two_at_the_same_moment_lose_no_line(self):
        self.screen.slow = 0.1
        threads = [threading.Thread(target=self.tell, args=(f"Alert number {n}.",)) for n in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        self.assertEqual(self.screen.titles(), ["Pyrite: 3 alerts"])

    def test_when_the_earlier_ones_cant_be_read_the_new_one_is_shown_alone_and_theirs_is_left(self):
        self.tell("The daily run failed.")
        self.screen.unreadable = True
        self.tell("Disk space is low.")
        self.assertEqual(len(self.screen.up), 2)
        self.assertIn("Disk space is low.", self.screen.up[1]["body"])

    def test_with_nowhere_to_note_it_the_alert_is_still_shown(self):
        for nowhere in ({"return_value": str(Path(self.folder.name) / "gone")}, {"side_effect": FileNotFoundError("No usable temporary directory")}):
            with self.subTest(nowhere), mock.patch.object(notify.tempfile, "gettempdir", **nowhere):
                self.screen.up.clear()
                self.assertTrue(self.tell("The daily run failed."))
                self.assertTrue(self.tell("Disk space is low."))
                self.assertEqual(len(self.screen.up), 2)

    def test_a_note_that_isnt_one_is_put_right(self):
        self.tell("The daily run failed.")
        notify.note_path().write_bytes(b"not a database, and long enough to be read as a damaged one" * 20)
        for line in ("Disk space is low.", "Backups are behind."):
            self.assertTrue(self.tell(line))
        self.assertIn("Pyrite: 2 alerts", self.screen.titles())

    def test_a_note_that_holds_anything_else_is_put_right(self):
        for held in ("{", "[1]", "{}", '[{"title": "x"}]', '[{"title": 1, "body": "", "line": "", "about": []}]',
                     '[{"title": "", "body": "", "line": "", "about": [1]}]', None, "[]"):
            with self.subTest(held):
                self.screen.up.clear()
                self.tell("The daily run failed.")
                with closing(sqlite3.connect(notify.note_path())) as conn, conn:
                    conn.execute("UPDATE last SET alerts = ?", (held,))
                for line in ("Disk space is low.", "Backups are behind."):
                    self.assertTrue(self.tell(line))
                self.assertIn("Pyrite: 2 alerts", self.screen.titles())

    def test_waiting_for_another_leaves_less_time_never_more(self):
        # The health check holds the database while it tells of what failed.
        self.tell("The daily run failed.")
        with closing(sqlite3.connect(notify.note_path(), isolation_level=None)) as other, \
                mock.patch.object(notify, "NOTE_SECONDS", 0.2), mock.patch.object(notify.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, b"alone", b"")
            other.execute("BEGIN IMMEDIATE")
            self.assertTrue(self.tell("Disk space is low."))
        self.assertEqual(run.call_count, 1)
        self.assertLess(run.call_args.kwargs["timeout"], notify.TIMEOUT_SECONDS - 0.1)

    def test_one_windows_refused_isnt_counted_later(self):
        self.tell("The daily run failed.")
        self.screen.fails = True
        self.assertFalse(self.tell("Disk space is low."))
        self.screen.fails = False
        self.tell("Backups are behind.")
        self.assertEqual(self.screen.titles(), ["Pyrite: 2 alerts"])
        self.assertNotIn("Disk", self.screen.up[0]["body"])

    def test_another_workspaces_alerts_are_its_own(self):
        self.tell("The daily run failed.")
        with mock.patch.object(store, "ROOT", Path(self.folder.name)):
            self.tell("Disk space is low.")
        self.assertEqual(len(self.screen.up), 2)


class WhatEachSays(support.Base):
    """Every alert gives a line for when several are collected, a sentence that names no employer and no cause."""

    def test_every_sender_gives_a_line(self):
        on = {"dashboard": {"notify_run": True, "notify_mail": True, "notify_closing": True}}
        from pyrite import tasks

        with mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(notify, "send", return_value=True) as sent:
            notices.after_task(self.conn, on, tasks.CLAUDE, ok=False)
            notices.after_task(self.conn, on, tasks.CLAUDE, ok=True)
            notices.mail_found(on, {"state": "ok", "found": [{"company": "Contoso"}], "alerts": []})
            health.cant_open("daily run")
            check = {"id": "disk", "label": "Disk space", "cause": "low"}
            health.alert(self.conn, {}, {"failed": [check], "recovered": [check]}, store.now())
        def said(title, body, line, about=(), adds=False):
            return line, *about, *(["adds"] if adds else [])

        self.assertEqual([said(*call.args, **call.kwargs) for call in sent.call_args_list],
                         [("The daily run didn't finish.", "run"), ("The daily run finished: 0 drafts ready to send, 0 blocked.", "run", "finished"),
                          ("1 possible reply in mail.", "adds"), ("The daily run couldn't use Pyrite's database.",),
                          ("Disk space is low.", "disk"), ("Disk space: back to normal.", "disk")])


class OneCode(OnWindows):
    def setUp(self):
        super().setUp()
        for patcher in (mock.patch.object(store, "ROOT", Path(self.folder.name)), mock.patch.object(confirm, "asks", return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        confirm._pending = None
        confirm._asked.clear()
        self.addCleanup(confirm._asked.clear)
        self.addCleanup(setattr, confirm, "_pending", None)

    def ask(self, what="approve “Yocto”"):
        with self.assertRaises(confirm.CodeNeeded) as caught:
            confirm.require_for([what], what)
        return caught.exception.payload["request_id"]

    def code(self):
        return self.screen.up[-1]["title"].partition(": ")[2]

    def test_a_new_code_takes_the_place_of_the_old(self):
        first = self.ask()
        confirm.resend(first)
        self.ask("approve “Zephyr”")
        self.assertEqual(len(self.screen.up), 1)
        self.assertEqual((self.screen.popups, self.screen.up[0]["close"]), (3, "Close"))

    def test_a_code_thats_used_cancelled_or_out_of_tries_goes(self):
        for ending in ("used", "cancelled", "tries"):
            with self.subTest(ending):
                request = self.ask()
                self.assertEqual(len(self.screen.up), 1)
                if ending == "used":
                    confirm.require_for(["approve “Yocto”"], "approve “Yocto”", request, self.code())
                elif ending == "cancelled":
                    confirm.cancel(request)
                else:
                    for _ in range(confirm.TRIES):
                        with self.assertRaises(confirm.CodeError):
                            confirm.require_for(["approve “Yocto”"], "approve “Yocto”", request, "no")
                self.removed()
                self.assertEqual(self.screen.up, [])

    def test_a_code_goes_when_it_expires(self):
        with mock.patch.object(confirm, "LIFETIME_SECONDS", 0):
            self.ask()
        self.removed()
        self.assertEqual(self.screen.up, [])

    def test_removing_one_never_takes_a_newer_one_or_holds_up_a_save(self):
        old = self.ask()
        new = self.ask("approve “Zephyr”")
        notify.remove_code(old)
        self.removed()
        self.assertEqual(len(self.screen.up), 1)
        with self.screen.guard:  # Windows is slow to answer, and Cancel doesn't wait for it.
            confirm.cancel(new)
            self.assertIsNone(confirm._pending)
        self.removed()
        self.assertEqual(self.screen.up, [])

    def test_a_spent_code_stops_working_even_if_its_notification_cant_be_taken_away(self):
        request = self.ask()
        code = self.code()
        with mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("can't start new thread")):
            confirm.require_for(["approve “Yocto”"], "approve “Yocto”", request, code)
        with self.assertRaisesRegex(confirm.CodeError, "isn't waiting"):
            confirm.require_for(["approve “Yocto”"], "approve “Yocto”", request, code)
        self.assertFalse(confirm._code_file().exists())

    def test_an_old_code_still_goes_when_the_new_ones_notification_fails(self):
        with mock.patch.object(confirm, "LIFETIME_SECONDS", 0.5):
            self.ask()
            self.screen.fails = True
            self.ask("approve “Zephyr”")
            self.screen.fails = False
            for thread in [t for t in threading.enumerate() if t.name == notify.REMOVING]:
                thread.join(30)
        self.assertEqual(self.screen.up, [])

    def test_codes_and_other_alerts_leave_each_other_alone(self):
        self.tell("The daily run failed.")
        request = self.ask()
        self.tell("Disk space is low.")
        self.assertEqual(sorted(title.split(":")[0] for title in self.screen.titles()), ["Pyrite", "Pyrite code"])
        confirm.cancel(request)
        self.removed()
        self.assertEqual(self.screen.titles(), ["Pyrite: 2 alerts"])

    def test_one_left_by_a_dashboard_that_stopped_goes_at_the_next_start(self):
        self.ask()
        notify._code_sent = False  # As in a new process.
        notify.remove_old_codes()
        self.removed()
        self.assertEqual(self.screen.up, [])

    def test_the_start_never_takes_a_code_sent_since(self):
        self.ask()
        notify.remove_old_codes()
        self.removed()
        self.assertEqual(len(self.screen.up), 1)

    def test_serving_clears_them(self):
        with mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(server.notify, "remove_old_codes") as cleared, \
                mock.patch.object(server, "make_server") as made, mock.patch.object(server, "connect"), \
                mock.patch.object(server.tidy, "heal_quietly"), mock.patch.object(server.update, "remember_start"), \
                mock.patch.object(server.STATE, "warm"), mock.patch.object(server.dashkey, "link", return_value="x"), \
                mock.patch.object(server, "_auto_updates"), mock.patch.object(server, "_health_watch"), \
                mock.patch("builtins.print"):
            made.return_value.restarting = False
            server.serve(0)
        cleared.assert_called_once_with()


class Elsewhere(unittest.TestCase):
    def test_a_mac_and_linux_show_each_as_before(self):
        for platform in ("darwin", "linux"):
            with self.subTest(platform), mock.patch.dict(os.environ), mock.patch.object(notify.sys, "platform", platform), \
                    mock.patch.object(notify.shutil, "which", return_value="x"), mock.patch.object(notify.subprocess, "run") as run:
                os.environ.pop(notify.QUIET, None)
                run.return_value.returncode = 0
                self.assertTrue(notify.send("Pyrite needs a look", "One. Open Pyrite to see why.", "One."))
                self.assertTrue(notify.send_code("Pyrite code: 123 456", "Type it.", "abc"))
                notify.remove_code("abc")
                notify.remove_old_codes()
                self.assertEqual(run.call_count, 2)
                self.assertFalse([t for t in threading.enumerate() if t.name == notify.REMOVING])


class NeverFromTheTests(unittest.TestCase):
    """The suite once sent 39 real alerts each time it ran, each saying that a run had failed."""

    SENDS = "from pyrite import notify; print(notify.send('Pyrite', 'x', 'x.'), notify.send_code('Pyrite code', 'x', 'abc'))"

    def test_nothing_the_suite_runs_starts_a_notifier(self):
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform), mock.patch.object(notify.sys, "platform", platform), \
                    mock.patch.object(notify.shutil, "which", return_value="x"), mock.patch.object(notify.subprocess, "run") as run, \
                    tempfile.TemporaryDirectory() as folder, mock.patch.object(notify.tempfile, "gettempdir", return_value=folder):
                self.assertFalse(notify.send("Pyrite", "x", "x."))
                self.assertFalse(notify.send_code("Pyrite code", "x", "abc"))
                notify.remove_code("abc")
                notify.remove_old_codes()
                run.assert_not_called()
                self.assertEqual(os.listdir(folder), [])

    @unittest.skipIf(os.name == "nt" or sys.platform == "darwin", "Its stand-in is a shell script on PATH, for Linux")
    def test_nor_does_a_process_it_starts(self):
        with tempfile.TemporaryDirectory() as folder:
            told, program = Path(folder) / "told", Path(folder) / "notify-send"
            program.write_text(f'#!/bin/sh\necho told >> "{told}"\n', encoding="utf-8")
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
            env = {**os.environ, "PATH": os.pathsep.join([folder, os.environ["PATH"]]), "PYTHONPATH": str(support.CODE_ROOT / "tools")}
            for quiet, says in ((True, "False False"), (False, "True True")):
                with self.subTest(quiet=quiet):
                    if not quiet:
                        del env[notify.QUIET]  # So the stand-in is known to be what would be started.
                    ran = subprocess.run([sys.executable, "-c", self.SENDS], env=env, capture_output=True, text=True, check=True, timeout=60)
                    self.assertEqual(ran.stdout.strip(), says)
                    self.assertEqual(told.exists(), not quiet)


@unittest.skipUnless(os.name == "nt", "Windows PowerShell is only on Windows")
class TheScripts(unittest.TestCase):
    def test_windows_powershell_can_read_both(self):
        for script in (notify.WINDOWS_SCRIPT, notify.WINDOWS_REMOVE):
            ran = subprocess.run([shutil.which("powershell.exe") or "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                  "$null = [scriptblock]::Create($env:PYRITE_TEST_SCRIPT); 'read'"],
                                 env={**os.environ, "PYRITE_TEST_SCRIPT": script}, capture_output=True, text=True, timeout=120)
            self.assertEqual(ran.stdout.strip(), "read", ran.stderr)


if __name__ == "__main__":
    unittest.main()
