"""What `pyrite doctor` says of this computer's own part: the scheduled runs, notifications and the mail login, on a Mac,
which nothing else tests (#556), and for a workspace that came from another computer or folder (#254). Every system tool
is stood in for, so these say what doctor makes of an answer, not that a Mac gives it."""
import contextlib
import io
import os
import plistlib
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support

from pyrite import cli, doctor, inbox, office, schedule, store
from test_schedule_unix import Unix


class Mac(Unix):
    system = "launchd"

    def setUp(self):
        super().setUp()
        self.set_up("pan", "05:15")
        self.set_up("run", "07:00")

    def set_up(self, run, at):
        schedule.change({"run": run, "action": "set", "time": at})

    def said(self):
        return support.SCHEDULE_CHECKS()

    def test_both_loaded_are_named_with_their_times(self):
        pan, run = self.said()
        self.assertEqual((pan["ok"], run["ok"]), (True, True))
        self.assertIn("05:15", pan["what"])
        self.assertIn("launchd", pan["what"])

    def test_one_launchd_hasnt_loaded_is_to_do(self):
        self.loaded.discard("gui/501/local.pyrite.pan")
        pan, run = self.said()
        self.assertIs(pan["ok"], False)
        self.assertIn("hasn't loaded it, so it never starts", pan["what"])
        self.assertIn("docs/schedule.md", pan["fix"])
        self.assertIs(run["ok"], True)

    def test_one_launchd_wont_say_about_is_unconfirmed_not_broken(self):
        real = self.fake

        def fake(cmd, **kw):
            if cmd[:2] == ["launchctl", "print"]:  # As over SSH, with no session of your own on the screen.
                return subprocess.CompletedProcess(cmd, 125, stdout=b"", stderr=b"Domain does not support specified action")
            return real(cmd, **kw)

        def slow(cmd, **kw):
            if cmd[:2] == ["launchctl", "print"]:
                raise subprocess.TimeoutExpired(cmd, 1)
            return real(cmd, **kw)
        for answer in (fake, slow):
            with self.subTest(answer=answer.__name__), mock.patch.object(schedule.subprocess, "run", side_effect=answer):
                pan, _run = self.said()
                self.assertIsNone(pan["ok"])
                self.assertIn("couldn't be confirmed", pan["what"])
                self.assertIn("docs/schedule.md", pan["fix"])

    def test_one_that_opens_another_workspace_or_copy_is_named(self):
        # A workspace or Pyrite moved to another folder leaves the runs on the old one.
        path = self.dir / "local.pyrite.pan.plist"
        for change, said in ((lambda agent: agent["EnvironmentVariables"].update(PYRITE_HOME="/old/my-job-search"), "/old/my-job-search"),
                             (lambda agent: agent.update(ProgramArguments=["/x/python", "/x/tools/pyrite.py", "sweep"]), "another copy of Pyrite")):
            with self.subTest(said=said):
                was = path.read_bytes()
                agent = plistlib.loads(was)
                change(agent)
                path.write_bytes(plistlib.dumps(agent))
                pan, run = self.said()
                self.assertEqual((pan["ok"], run["ok"]), (False, True))
                self.assertIn(said, pan["what"])
                self.assertIn("Settings › Daily run", pan["fix"])
                path.write_bytes(was)

    def test_none_set_up_is_one_note(self):
        for run in ("pan", "run"):
            schedule.change({"run": run, "action": "remove"})
        found = self.said()
        self.assertEqual([check["ok"] for check in found], [None])
        self.assertIn("Nothing starts by itself on this computer", found[0]["what"])

    def test_one_set_up_and_one_not(self):
        schedule.change({"run": "run", "action": "remove"})
        pan, run = self.said()
        self.assertEqual((pan["ok"], run["ok"]), (True, None))
        self.assertIn("isn't scheduled", run["what"])

    def test_one_made_by_hand_is_unconfirmed(self):
        schedule.change({"run": "run", "action": "remove"})
        (self.dir / "me.pyrite.plist").write_bytes(plistlib.dumps(
            {"Label": "me.pyrite", "ProgramArguments": ["/x/python", "/x/tools/pyrite.py", "run"],
             "StartCalendarInterval": {"Hour": 6, "Minute": 30}}))
        _pan, run = self.said()
        self.assertIsNone(run["ok"])
        self.assertIn("me.pyrite.plist", run["what"])
        self.assertIn("couldn't be confirmed", run["what"])

    def test_launchd_not_there_at_all(self):
        with mock.patch.object(schedule, "_system", return_value=""):
            found = self.said()
        self.assertEqual([check["ok"] for check in found], [None])
        self.assertIn("couldn't be confirmed", found[0]["what"])

    def test_the_demo_says_nothing_of_it(self):
        with mock.patch.object(doctor, "IS_EXAMPLE", True):
            self.assertEqual(self.said(), [])


class Systemd(Unix):
    system = "systemd"

    def test_a_timer_that_opens_another_workspace_and_one_turned_off(self):
        schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        schedule.change({"run": "run", "action": "set", "time": "07:00"})
        self.assertEqual([check["ok"] for check in support.SCHEDULE_CHECKS()], [True, True])
        service = self.dir / "pyrite-pan.service"
        was, now = (schedule._quote(f"PYRITE_HOME={home}", command=False) for home in (store.ROOT, "/old/100% mine"))
        service.write_text(service.read_text(encoding="utf-8").replace(was, now), encoding="utf-8")
        self.enabled.discard("pyrite-daily-run.timer")
        pan, run = support.SCHEDULE_CHECKS()
        self.assertIs(pan["ok"], False)
        self.assertIn("/old/100% mine", pan["what"])
        self.assertIsNone(run["ok"])
        self.assertIn("turned off", run["what"])


class Windows(unittest.TestCase):
    def view(self, **pan):
        run = {"set": True, "time": "05:15", "disabled": False, "other_copy": False, "elsewhere": []}
        return {"available": True, "why_not": "", "scheduler": "Task Scheduler",
                "runs": [{"id": "pan", "label": "The pan", **run, **pan}, {"id": "run", "label": "The daily run", **run}]}

    def test_tasks_that_would_open_another_workspace(self):
        view = {**self.view(), "available": False, "why_not": "A run started by Task Scheduler would open C:\\old, not this one."}
        with mock.patch.object(schedule, "view", return_value=view), mock.patch.object(doctor, "IS_EXAMPLE", False):
            found = support.SCHEDULE_CHECKS()
        self.assertEqual([check["ok"] for check in found], [False])
        self.assertIn("C:\\old", found[0]["what"])

    def test_a_scheduler_that_doesnt_answer(self):
        view = {"available": False, "why_not": "Task Scheduler didn't answer within 60 seconds.", "error": True, "scheduler": "Task Scheduler",
                "runs": [{"id": "pan", "label": "The pan"}, {"id": "run", "label": "The daily run"}]}
        with mock.patch.object(schedule, "view", return_value=view), mock.patch.object(doctor, "IS_EXAMPLE", False):
            found = support.SCHEDULE_CHECKS()
        self.assertEqual([check["ok"] for check in found], [None])
        self.assertIn("didn't answer", found[0]["fix"])


class MacPrograms(unittest.TestCase):
    def test_notifications_are_never_called_confirmed(self):
        with mock.patch.object(doctor.sys, "platform", "darwin"), mock.patch.object(doctor.shutil, "which", return_value="/usr/bin/osascript"):
            found = doctor.notify_check()[0]
        self.assertEqual((found["ok"], found["unconfirmed"]), (None, True))
        self.assertIn("can't confirm", found["what"])
        self.assertIn("System Settings › Notifications", found["fix"])
        self.assertIn("docs/schedule.md", found["fix"])

    def test_no_osascript_means_no_notifications(self):
        with mock.patch.object(doctor.sys, "platform", "darwin"), mock.patch.object(doctor.shutil, "which", return_value=None):
            found = doctor.notify_check()[0]
        self.assertIsNone(found["ok"])
        self.assertIn("osascript isn't here", found["what"])
        self.assertNotIn("unconfirmed", found)

    def test_libreoffice_is_found_in_applications_and_missing_is_said(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "soffice"
            app.write_text("#!/bin/sh\n", encoding="utf-8")
            os.chmod(app, 0o700)
            self.assertIn("/Applications/LibreOffice.app/Contents/MacOS/soffice", office.PLACES)
            with mock.patch.object(office.shutil, "which", return_value=None), mock.patch.object(office, "PLACES", (str(app),)):
                pdf = next(check for check in doctor.program_checks() if check["id"] == "pdf")
            self.assertIs(pdf["ok"], True)
            with mock.patch.object(office.shutil, "which", return_value=None), mock.patch.object(office, "PLACES", ()), \
                    mock.patch.object(doctor, "_word_installed", return_value=False):
                pdf = next(check for check in doctor.program_checks() if check["id"] == "pdf")
            self.assertIs(pdf["ok"], False)
            self.assertIn("brew install --cask libreoffice", pdf["fix"])


class MailLogin(support.Base):
    def check(self, last_ok):
        db = Path(self.tmp.name) / "t.db"
        if last_ok:
            self.conn.execute("INSERT INTO source_status (source_key, last_run, last_ok) VALUES (?, ?, ?)", (inbox.SOURCE_KEY, last_ok, last_ok))
            self.conn.commit()
        with mock.patch.object(doctor, "DB_PATH", db), mock.patch.object(doctor, "IS_EXAMPLE", False), \
                mock.patch.object(inbox, "CREDENTIALS_PATH", Path(self.tmp.name) / "imap.env"):
            return doctor.mail_check({})

    def test_a_workspace_that_read_mail_elsewhere_says_the_login_didnt_come_with_it(self):
        self.assertNotIn("before", self.check(""))
        found = self.check("2026-12-01T12:00:00+00:00")
        self.assertIsNone(found["ok"])  # A note, since you may have stopped it on purpose.
        self.assertIn("isn't on this computer", found["what"])
        self.assertIn("imap.env", found["fix"])


class Printed(unittest.TestCase):
    def test_doctor_prints_them_and_counts_what_is_to_do(self):
        checks = [{"id": "pan", "ok": False, "what": "The pan opens another workspace.", "fix": "Set it up again."}]
        with mock.patch.object(doctor, "schedule_checks", return_value=checks), mock.patch.object(doctor, "tool_checks", return_value=[]), \
                mock.patch.object(doctor, "workspace_todos", return_value=[]), contextlib.redirect_stdout(io.StringIO()) as out, \
                self.assertRaises(SystemExit):
            cli.main(["doctor"])
        self.assertIn("The pan opens another workspace.", out.getvalue())
        self.assertIn("1 thing to do", out.getvalue())


if __name__ == "__main__":
    unittest.main()
