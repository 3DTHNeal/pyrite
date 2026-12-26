"""Settings › Daily run on macOS (launchd) and Linux (systemd user timers), #164. launchctl and systemctl are never
reached: each test stands in for them and reads what they were asked, and the files go to a throwaway folder."""
import plistlib
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # Points PYRITE_HOME at a copy of the example before Pyrite loads.

from pyrite import office, schedule, store


class Unix(unittest.TestCase):
    system = ""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.calls: list[list[str]] = []
        self.refuse: set[str] = set()
        self.enabled: set[str] = set()
        # What launchd holds, as gui/501/<label>, and how many more times `print` finds one after its bootout.
        self.loaded: set[str] = set()
        self.lingers = 0
        for patcher in (mock.patch.object(schedule.Path, "home", return_value=self.dir),
                        mock.patch.object(schedule, "WINDOWS", False),
                        mock.patch.object(schedule, "_system", return_value=self.system),
                        mock.patch.object(schedule, "_unit_dir", return_value=self.dir),
                        mock.patch.object(schedule, "_gui", return_value="gui/501"),
                        mock.patch.object(store, "IS_EXAMPLE", False),
                        mock.patch.object(schedule.subprocess, "run", side_effect=self.fake)):
            patcher.start()
            self.addCleanup(patcher.stop)
        schedule._own.clear()

    def fake(self, cmd, **kw):
        self.assertIn("timeout", kw)
        self.calls.append(list(cmd))
        said = " ".join(cmd)
        if any(word in said for word in self.refuse):
            return subprocess.CompletedProcess(cmd, 1, stdout=b"", stderr=b"refused here")
        out = b""
        if cmd[:2] == ["crontab", "-l"]:
            out = getattr(self, "crontab", "").encode()
        if "is-enabled" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if cmd[-1] in self.enabled else 1, stdout=b"", stderr=b"")
        if "enable" in cmd:
            self.enabled.add(cmd[-1])
        if cmd[:2] == ["launchctl", "bootstrap"]:
            self.loaded.add(f"{cmd[2]}/{Path(cmd[3]).stem}")
        if cmd[:2] == ["launchctl", "bootout"]:
            self.loaded.discard(cmd[2])
        if cmd[:2] == ["launchctl", "print"] and cmd[2] not in self.loaded:
            if not self.lingers:
                return subprocess.CompletedProcess(cmd, 113, stdout=b"", stderr=b"Could not find service")
            self.lingers -= 1
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr=b"")

    def launchctl(self):
        return [call[1] for call in self.calls if call[0] == "launchctl"]

    def runs(self):
        return {run["id"]: run for run in schedule.view()["runs"]}


class Launchd(Unix):
    system = "launchd"

    def test_setting_one_up_writes_an_agent_that_opens_this_workspace_and_loads_it(self):
        found = schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        path = self.dir / "local.pyrite.pan.plist"
        agent = plistlib.loads(path.read_bytes())
        self.assertEqual(agent["Label"], "local.pyrite.pan")
        self.assertEqual(agent["ProgramArguments"][1:], [str(store.CODE_ROOT / "tools" / "pyrite.py"), "sweep"])
        self.assertEqual(agent["StartCalendarInterval"], {"Hour": 5, "Minute": 15})
        self.assertEqual(agent["EnvironmentVariables"]["PYRITE_HOME"], str(store.ROOT))
        self.assertEqual(agent["WorkingDirectory"], str(store.CODE_ROOT))
        self.assertEqual(Path(agent["StandardErrorPath"]), self.dir / "Library" / "Logs" / "Pyrite" / "pan.log")
        self.assertIn(["launchctl", "bootstrap", "gui/501", str(path)], self.calls)
        pan = {run["id"]: run for run in found["runs"]}["pan"]
        self.assertTrue(pan["set"])
        self.assertEqual(pan["time"], "05:15")
        self.assertEqual(found["scheduler"], "launchd")

    def test_removing_one_unloads_it_and_deletes_only_its_file(self):
        schedule.change({"run": "run", "action": "set", "time": "07:00"})
        other = self.dir / "com.example.other.plist"
        other.write_bytes(plistlib.dumps({"Label": "com.example.other", "ProgramArguments": ["/bin/true"]}))
        schedule.change({"run": "run", "action": "remove"})
        self.assertFalse((self.dir / "local.pyrite.run.plist").exists())
        self.assertTrue(other.exists())
        self.assertIn(["launchctl", "bootout", "gui/501/local.pyrite.run"], self.calls)
        self.assertFalse(self.runs()["run"]["set"])

    def test_changing_one_unloads_it_and_waits_until_launchd_lets_go(self):
        schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        # Nothing was loaded, so nothing was unloaded first. The last is the page's view asking whether it's on.
        self.assertEqual(self.launchctl(), ["print", "bootstrap", "print"])
        self.calls.clear()
        self.lingers = 2
        with mock.patch.object(schedule.time, "sleep") as slept:
            schedule.change({"run": "pan", "action": "set", "time": "06:00"})
        # Asked again after the bootout until it's gone, then loaded afresh.
        self.assertEqual(self.launchctl(), ["print", "bootout", "print", "print", "print", "bootstrap", "print"])
        self.assertEqual(slept.call_count, 2)
        self.assertEqual(self.loaded, {"gui/501/local.pyrite.pan"})

    def test_one_made_by_hand_is_named_and_left_alone(self):
        hand = self.dir / "me.pyrite.plist"
        hand.write_bytes(plistlib.dumps({"Label": "me.pyrite", "ProgramArguments": ["/x/python", "/x/tools/pyrite.py", "run"],
                                         "StartCalendarInterval": {"Hour": 6, "Minute": 30}}))
        self.crontab = "15 5 * * * cd ~/pyrite && .venv/bin/python tools/pyrite.py sweep\n"
        runs = self.runs()
        self.assertEqual(runs["run"]["elsewhere"], [{"name": "me.pyrite.plist", "time": "06:30"}])
        self.assertEqual(runs["pan"]["elsewhere"], [{"name": "crontab", "time": "05:15"}])
        schedule.change({"run": "run", "action": "set", "time": "07:00"})
        self.assertTrue(hand.exists())

    def test_a_hand_made_agent_at_its_name_is_never_overwritten_or_removed(self):
        mine = plistlib.dumps({"Label": "local.pyrite.pan", "ProgramArguments": ["/x/pyrite.py", "sweep"]})
        (self.dir / "local.pyrite.pan.plist").write_bytes(mine)
        self.assertEqual(self.runs()["pan"]["elsewhere"][0]["name"], "local.pyrite.pan.plist")
        self.assertFalse(self.runs()["pan"]["set"])
        for action in ({"action": "set", "time": "05:15"}, {"action": "remove"}):
            with self.assertRaisesRegex(ValueError, "wasn't set up by Pyrite"):
                schedule.change({"run": "pan", **action})
        self.assertEqual((self.dir / "local.pyrite.pan.plist").read_bytes(), mine)

    def test_one_that_isnt_loaded_shows_as_turned_off(self):
        schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        self.refuse = {"print"}
        self.assertTrue(self.runs()["pan"]["disabled"])

    def test_launchctl_refusing_is_said_plainly(self):
        self.refuse = {"bootstrap"}
        with mock.patch.object(schedule.time, "sleep") as slept, self.assertRaisesRegex(ValueError, "refused here"):
            schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        # Asked once more after a moment, in case launchd was still letting go of the old one.
        self.assertEqual(self.launchctl().count("bootstrap"), 2)
        slept.assert_called_once_with(1)

    def test_the_profile_tab_reads_the_files(self):
        schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        schedule._own.clear()
        tasks = support.OWN_TASKS()
        self.assertEqual(tasks["pan"]["time"], "05:15")
        self.assertIsNone(tasks["run"])


class Systemd(Unix):
    system = "systemd"

    def test_setting_one_up_writes_a_timer_marked_as_pyrites_and_starts_it(self):
        found = schedule.change({"run": "run", "action": "set", "time": "07:00"})
        service = (self.dir / "pyrite-daily-run.service").read_text(encoding="utf-8")
        timer = (self.dir / "pyrite-daily-run.timer").read_text(encoding="utf-8")
        self.assertTrue(service.startswith(schedule.SYSTEMD_MARK))
        self.assertTrue(timer.startswith(schedule.SYSTEMD_MARK))
        self.assertIn("OnCalendar=*-*-* 07:00:00", timer)
        self.assertIn("Persistent=true", timer)
        self.assertIn(schedule._quote(f"PYRITE_HOME={store.ROOT}", command=False), service)
        self.assertIn(f'{schedule._quote(str(store.CODE_ROOT / "tools" / "pyrite.py"))} run', service)
        self.assertIn(["systemctl", "--user", "daemon-reload"], self.calls)
        self.assertIn(["systemctl", "--user", "enable", "--now", "pyrite-daily-run.timer"], self.calls)
        run = {r["id"]: r for r in found["runs"]}["run"]
        self.assertEqual((run["set"], run["time"], run["disabled"]), (True, "07:00", False))

    def test_paths_are_quoted_so_systemd_reads_them_as_written(self):
        self.assertEqual(schedule._quote('/a b/100%/$HOME/"x"\\'), '"/a b/100%%/$$HOME/\\"x\\"\\\\"')
        self.assertEqual(schedule._quote("/a/$b", command=False), '"/a/$b"')
        with self.assertRaises(schedule.ScheduleError):
            schedule._quote("/a\nb")

    def test_removing_one_stops_it_and_deletes_its_files(self):
        schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        schedule.change({"run": "pan", "action": "remove"})
        self.assertIn(["systemctl", "--user", "disable", "--now", "pyrite-pan.timer"], self.calls)
        self.assertFalse((self.dir / "pyrite-pan.service").exists())
        self.assertFalse((self.dir / "pyrite-pan.timer").exists())

    def test_the_units_copied_by_hand_are_named_and_left_alone(self):
        shipped = store.CODE_ROOT / "tools" / "pyrite" / "systemd"
        for name in ("pyrite-sweep.service", "pyrite-sweep.timer"):
            (self.dir / name).write_text((shipped / name).read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(self.runs()["pan"]["elsewhere"], [{"name": "pyrite-sweep.service", "time": "05:15"}])
        schedule.change({"run": "pan", "action": "set", "time": "05:30"})
        self.assertEqual((self.dir / "pyrite-sweep.timer").read_text(encoding="utf-8"),
                         (shipped / "pyrite-sweep.timer").read_text(encoding="utf-8"))

    def test_a_file_at_its_name_that_pyrite_didnt_write_is_never_overwritten(self):
        (self.dir / "pyrite-pan.timer").write_text("[Timer]\nOnCalendar=daily\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "pyrite-pan.timer"):
            schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        self.assertEqual((self.dir / "pyrite-pan.timer").read_text(encoding="utf-8"), "[Timer]\nOnCalendar=daily\n")

    def test_no_user_systemd_to_reach_points_at_the_docs(self):
        self.refuse = {"show-environment"}
        found = schedule.view()
        self.assertFalse(found["available"])
        self.assertIn("docs/schedule.md", found["why_not"])

    def test_the_demo_changes_nothing(self):
        with mock.patch.object(store, "IS_EXAMPLE", True):
            with self.assertRaisesRegex(ValueError, "demo"):
                schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        self.assertEqual(list(self.dir.iterdir()), [])


class TurnedOff(Unix):
    """What health reads of a run that was turned off on purpose, or that can't be told to be (#821)."""

    def own(self, system):
        schedule._own.clear()
        self.addCleanup(schedule._own.clear)
        with mock.patch.object(schedule, "_system", return_value=system):
            return support.OWN_TASKS()

    def set_up(self, system):
        with mock.patch.object(schedule, "_system", return_value=system):
            for run, at in (("pan", "05:15"), ("run", "07:00")):
                schedule.change({"run": run, "action": "set", "time": at})
        self.assertEqual(self.own(system), {"pan": {"time": "05:15", "disabled": False}, "run": {"time": "07:00", "disabled": False}})

    def test_a_timer_systemd_calls_disabled_is(self):
        self.set_up("systemd")
        self.enabled.discard("pyrite-daily-run.timer")
        self.assertEqual(self.own("systemd"), {"pan": {"time": "05:15", "disabled": False}, "run": {"time": "07:00", "disabled": True}})

    def test_an_agent_launchd_hasnt_loaded_is(self):
        self.set_up("launchd")
        self.loaded.discard("gui/501/local.pyrite.run")
        self.assertEqual(self.own("launchd"), {"pan": {"time": "05:15", "disabled": False}, "run": {"time": "07:00", "disabled": True}})

    def test_no_answer_isnt_taken_for_off(self):
        self.set_up("launchd")
        self.refuse = {"launchctl print"}  # As over SSH, where launchd has no session to look in.
        self.assertFalse(self.own("launchd")["run"]["disabled"])
        self.refuse = set()
        self.set_up("systemd")
        run = schedule.subprocess.run

        def slow(cmd, **kw):
            if "is-enabled" in cmd:
                raise subprocess.TimeoutExpired(cmd, 60)
            return run(cmd, **kw)
        with mock.patch.object(schedule.subprocess, "run", side_effect=slow):
            self.assertFalse(self.own("systemd")["run"]["disabled"])

    def test_the_answer_is_kept_for_a_moment_and_not_past_a_change(self):
        self.set_up("systemd")
        asked = len(self.calls)
        with mock.patch.object(schedule, "_system", return_value="systemd"):
            support.OWN_TASKS()
            self.assertEqual(len(self.calls), asked)
            schedule.change({"run": "run", "action": "remove"})
            self.assertIsNone(support.OWN_TASKS()["run"])
            # A change that fails part way may have changed something too.
            self.refuse = {"daemon-reload"}
            with self.assertRaises(schedule.ScheduleError):
                schedule.change({"run": "run", "action": "set", "time": "08:00"})
            self.assertEqual((support.OWN_TASKS()["run"] or {}).get("time"), "08:00")


class NoScheduler(Unix):
    system = ""

    def test_points_at_the_docs_and_runs_nothing(self):
        found = schedule.view()
        self.assertFalse(found["available"])
        self.assertIn("docs/schedule.md", found["why_not"])
        with self.assertRaisesRegex(ValueError, "docs/schedule.md"):
            schedule.change({"run": "pan", "action": "set", "time": "05:15"})
        self.assertEqual(self.calls, [])
        self.assertIsNone(support.OWN_TASKS())


class LibreOfficeOnAMac(unittest.TestCase):
    def test_on_path_first(self):
        with mock.patch.object(office.shutil, "which", return_value="/usr/bin/soffice"):
            self.assertEqual(office.find_soffice(), "/usr/bin/soffice")

    def test_the_mac_app_where_its_not_on_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "soffice"
            app.write_text("")
            app.chmod(0o755)
            with mock.patch.object(office.shutil, "which", return_value=None), \
                    mock.patch.object(office, "PLACES", (str(app),)):
                self.assertEqual(office.find_soffice(), str(app))
            with mock.patch.object(office.shutil, "which", return_value=None), mock.patch.object(office, "PLACES", ()):
                self.assertIsNone(office.find_soffice())


if __name__ == "__main__":
    unittest.main()
