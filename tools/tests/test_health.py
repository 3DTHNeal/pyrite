"""Health checks on Pyrite itself, the incidents they open and close, and the alerts they send (#509-#512)."""
import json
import tempfile
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from support import CFG, Base, ClaudeRun, OnThePage

from pyrite import answers, backup, claude_code, cli, drafthold, health, interviews, notices, outreach, prep, refresh, schedule, server, store, tasks

# A Wednesday morning, local time, well after both scheduled runs.
NOON = datetime(2026, 12, 16, 12, 0).astimezone()
SCHEDULED = {"pan": {"time": "05:15", "disabled": False}, "run": {"time": "07:00", "disabled": False}}
ON = {**CFG, "dashboard": {**CFG.get("dashboard", {}), "notify_run": False}}
EMPLOYER = "Contoso Robotics"
store_connect = store.connect


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="seconds")


class Health(Base):
    def setUp(self):
        super().setUp()
        self.db = Path(self.conn.execute("PRAGMA database_list").fetchone()["file"])
        self.root_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.root_dir.cleanup)
        self.root = Path(self.root_dir.name)
        own = mock.patch.object(health.schedule, "own_tasks", return_value=SCHEDULED)
        own.start()
        self.addCleanup(own.stop)
        # A fresh backup and plenty of disk, so only what a test sets up is wrong.
        self.backed_up = mock.patch.object(health.backup, "latest", return_value=NOON - timedelta(hours=6))
        self.backed_up.start()
        self.addCleanup(self.backed_up.stop)
        self.set_since(NOON - timedelta(days=30))
        self.sent: list[tuple[str, str]] = []
        send = mock.patch.object(health.notify, "send", side_effect=lambda title, body, line, about=(): self.sent.append((title, body)) or True)
        send.start()
        self.addCleanup(send.stop)

    def task(self, kind: str, started: datetime, ok: bool | None = True, detail: str = "Done", minutes: int = 5) -> int:
        finished = None if ok is None else iso(started + timedelta(minutes=minutes))
        row = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail) VALUES (?, ?, ?, ?, ?, ?)",
                                (kind, iso(started), finished or iso(started), finished, None if ok is None else int(ok), detail))
        self.conn.commit()
        return row.lastrowid

    def set_since(self, when: datetime | None) -> None:
        """Both runs known to be set for their times since `when`, or with None, never looked at."""
        self.conn.execute("DELETE FROM meta WHERE key LIKE ?", (schedule.SEEN + "%",))
        for run_id, planned in SCHEDULED.items() if when else ():
            schedule.note_seen(self.conn, run_id, planned["time"], iso(when))
        self.conn.commit()

    def healthy_runs(self, day: datetime = NOON) -> None:
        self.task(tasks.SWEEP, day.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, day.replace(hour=7, minute=5))

    def report(self, now: datetime = NOON, cfg=None, deep: bool = False):
        health._scheduled.clear()  # Each report asks the stood-in scheduler afresh, as a test may change its answer.
        return health.report(self.conn, cfg or ON, now=now, deep=deep, root=self.root)

    def check(self, check_id: str, now: datetime = NOON, cfg=None, deep: bool = False):
        return next(c for c in self.report(now, cfg, deep)["checks"] if c["id"] == check_id)

    def watch(self, now: datetime = NOON, cfg=None):
        health._scheduled.clear()
        health.watch(self.conn, cfg or ON, now=now, root=self.root)


class ScheduledRuns(Health):
    def test_runs_that_ran_today_are_ok(self):
        self.healthy_runs()
        found = self.report()
        self.assertEqual(self.check("pan")["state"], health.OK)
        self.assertEqual(self.check("run")["state"], health.OK)
        self.assertEqual(found["state"], health.OK)

    def test_a_daily_run_missed_today_is_overdue(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        run = self.check("run")
        self.assertEqual(run["state"], health.FAIL)
        self.assertEqual(run["cause"], "overdue")
        self.assertIn("07:00", run["detail"])

    def test_not_overdue_until_the_grace_period_has_passed(self):
        # 08:30 is past 07:00 but inside the grace the run has to wait for the pan, so yesterday's run is the one judged.
        self.healthy_runs(NOON - timedelta(days=1))
        self.assertEqual(self.check("run", now=NOON.replace(hour=8, minute=30))["state"], health.OK)
        self.assertEqual(self.check("run", now=NOON.replace(hour=10, minute=30))["state"], health.FAIL)

    def test_a_run_by_hand_today_counts(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=9, minute=0))
        self.assertEqual(self.check("run")["state"], health.OK)

    def test_a_pan_from_pyrite_discover_counts(self):
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5))
        self.conn.execute("INSERT INTO runs (started_at, finished_at) VALUES (?, ?)",
                          (iso(NOON.replace(hour=5, minute=30)), iso(NOON.replace(hour=5, minute=40))))
        self.assertEqual(self.check("pan")["state"], health.OK)

    def test_the_latest_run_failed(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False, detail=f"Claude Code isn't signed in. ({EMPLOYER})")
        run = self.check("run")
        self.assertEqual((run["state"], run["cause"]), (health.FAIL, "failed"))

    def test_a_failure_cleared_from_the_dashboard_is_ok(self):
        task_id = self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False)
        self.conn.execute("UPDATE tasks SET cleared_at = ? WHERE id = ?", (iso(NOON), task_id))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.assertEqual(self.check("run")["state"], health.OK)

    def test_a_run_going_now_is_ok(self):
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON - timedelta(minutes=2), ok=None)
        with mock.patch.object(health.tasks, "_died", return_value=False):
            self.assertEqual(self.check("run")["state"], health.OK)

    def hung(self) -> int:
        """A board check going, whose process lives, that last said something at 05:20."""
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5))
        task_id = self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20), ok=None)
        self.conn.execute("UPDATE tasks SET pid = 4321, pid_started = 'then' WHERE id = ?", (task_id,))
        self.conn.commit()
        lives = mock.patch.object(tasks.launch, "process_started", return_value="then")
        lives.start()
        self.addCleanup(lives.stop)
        return task_id

    def test_a_run_silent_past_its_limit_warns_on_the_second_look_and_is_ok_once_it_moves_on(self):
        task_id = self.hung()
        self.watch(NOON)
        self.assertEqual(self.check("pan", NOON + timedelta(minutes=5))["state"], health.OK)  # As right after a computer wakes.
        later = NOON + timedelta(minutes=15)
        for windows, command in ((True, "taskkill /T /F /PID 4321"), (False, "kill 4321")):
            with self.subTest(windows=windows), mock.patch.object(health.os, "name", "nt" if windows else "posix"):
                found = self.check("pan", later)
            self.assertEqual((found["state"], found["cause"]), (health.WARN, "silent"))
            self.assertIn("process 4321", found["detail"])
            self.assertIn(command, found["detail"])
        self.watch(later)
        self.assertEqual(self.sent, [])
        # A board read is a word from it, whatever its row says, and so is its next step.
        self.conn.execute("INSERT INTO source_status (source_key, company, last_run) VALUES ('greenhouse:acme', 'Acme', ?)", (iso(later),))
        self.assertEqual(self.check("pan", later)["state"], health.OK)
        self.conn.execute("DELETE FROM source_status")
        self.conn.execute("UPDATE tasks SET updated_at = ? WHERE id = ?", (iso(later), task_id))
        self.assertEqual(self.check("pan", later)["state"], health.OK)
        self.watch(later)
        self.assertEqual(health._open(self.conn), {})
        # Silent again later is a new silence, so it takes two looks of its own.
        self.watch(later + timedelta(hours=2))
        self.assertEqual(self.check("pan", later + timedelta(hours=2))["state"], health.OK)
        self.assertEqual(self.check("pan", later + timedelta(hours=3))["state"], health.WARN)
        self.assertIsNone(self.conn.execute("SELECT finished_at FROM tasks WHERE id = ?", (task_id,)).fetchone()[0])

    def on_a_job(self, kind: str, started: datetime, pid: int | None = 4321, company: str = EMPLOYER) -> int:
        """A run on one job that `kind` starts, begun then and still going, whose process lives."""
        job = self.add(company=company, source_id=f"{kind}-{company}")
        self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, '')", (job, iso(started), kind))
        if pid:
            with mock.patch.object(claude_code.launch, "process_started", return_value="then"):
                claude_code.note_process(self.conn, job, kind, pid)
        self.conn.commit()
        lives = mock.patch.object(claude_code.launch, "process_started", return_value="then")
        lives.start()
        self.addCleanup(lives.stop)
        return job

    def test_a_run_on_one_job_silent_past_its_limit_is_named_with_what_to_do(self):
        for kind, name in ((prep.STARTED, "Interview prep"), (answers.STARTED, "Draft answers"),
                           (outreach.STARTED, "Picking facts for a first note"), *((k.started, k.label) for k in refresh.KINDS.values())):
            with self.subTest(kind=kind):
                self.conn.execute("DELETE FROM meta")
                self.conn.execute("DELETE FROM events")
                self.on_a_job(kind, NOON - timedelta(days=3), company=f"{EMPLOYER} {kind}")
                # As right after a computer wakes, one look says nothing.
                self.assertEqual(self.check("jobs")["state"], health.OK)
                self.watch(NOON)
                self.assertEqual(self.check("jobs", NOON + timedelta(minutes=5))["state"], health.OK)
                later = NOON + timedelta(minutes=15)
                for windows, command in ((True, "taskkill /T /F /PID 4321"), (False, "kill 4321")):
                    with mock.patch.object(health.os, "name", "nt" if windows else "posix"):
                        found = self.check("jobs", later)
                    self.assertEqual((found["state"], found["cause"]), (health.WARN, "silent"))
                    for said in (name, command, "Sun 13 Dec", "updates wait", "or restart the computer"):
                        self.assertIn(said, found["detail"])
                    self.assertNotIn(EMPLOYER, found["detail"])
                self.watch(later)
                self.assertEqual([row["check_id"] for row in health._open(self.conn).values() if row["check_id"] == "jobs"], ["jobs"])
                # Once it's over, so is the warning.
                with mock.patch.object(claude_code.launch, "process_started", return_value=None):
                    drafthold._gone.clear()
                    self.assertEqual(self.check("jobs", later)["state"], health.OK)
                    self.watch(later)
                drafthold._gone.clear()
                self.assertNotIn("jobs", health._open(self.conn))
        self.assertEqual(self.sent, [])

    def test_a_run_on_one_job_within_its_limit_or_of_no_known_process_isnt_called_stuck(self):
        self.on_a_job(prep.STARTED, NOON - timedelta(minutes=prep.STALE_MINUTES - 1))
        self.on_a_job(answers.STARTED, NOON - timedelta(days=3), pid=None)
        for minutes in (0, 0, 0):
            self.watch(NOON + timedelta(minutes=minutes))
        self.assertEqual(self.check("jobs")["state"], health.OK)
        looks = health._looks(self.conn, "jobs")
        self.assertEqual((len(looks), [look for look in looks.values() if "past" in look]), (1, []))

    def test_a_rewrite_started_in_a_terminal_is_known_by_its_hold(self):
        job = self.on_a_job(refresh.STARTED, NOON - timedelta(days=2), pid=None)
        store.set_meta(self.conn, f"{drafthold.KEY}{job}", json.dumps({"by": drafthold.REWRITE, "pid": 77, "pid_started": "then",
                                                                       "since": iso(NOON - timedelta(days=2))}))
        self.watch(NOON)
        self.assertIn("77", self.check("jobs", NOON + timedelta(minutes=15))["detail"])

    def test_two_runs_stuck_are_both_named(self):
        self.on_a_job(prep.STARTED, NOON - timedelta(days=3))
        self.on_a_job(refresh.STARTED, NOON - timedelta(days=2), pid=99)
        self.watch(NOON)
        said = self.check("jobs", NOON + timedelta(minutes=15))["detail"]
        for part in ("Interview prep", "4321", "Refresh resume", " 99 "):
            self.assertIn(part, said)

    def test_each_run_past_its_limit_gets_a_second_look_of_its_own(self):
        # #915: only the longest did, so another was named at the first look that found it.
        self.on_a_job(prep.STARTED, NOON - timedelta(days=3))
        later = NOON + timedelta(minutes=15)
        self.on_a_job(refresh.STARTED, later - timedelta(minutes=refresh.STALE_MINUTES + 1), pid=99)
        self.watch(NOON)
        found = self.check("jobs", later)
        self.assertIn("Interview prep", found["detail"])
        self.assertNotIn("Refresh resume", found["detail"])
        self.watch(later)
        self.assertIn("Refresh resume", self.check("jobs", later + timedelta(minutes=15))["detail"])

    def sleeps(self, check: str, limit: int, seen: bool) -> None:
        """A run that started at noon, with the computer asleep for eight hours from five past. `seen`: a look had found it
        going by then."""
        if seen:
            self.watch(NOON + timedelta(minutes=2))
        woke = NOON + timedelta(hours=8, minutes=5)
        with mock.patch.object(health.util, "slept", return_value=8 * 3600.0):
            for minutes in range(0, limit - 5, 15):
                self.watch(woke + timedelta(minutes=minutes))
                self.assertEqual(self.check(check, woke + timedelta(minutes=minutes))["state"], health.OK, minutes)
            self.watch(woke + timedelta(minutes=limit))
            self.assertEqual(self.check(check, woke + timedelta(minutes=limit + 5))["state"], health.OK)
            self.assertEqual(self.check(check, woke + timedelta(minutes=limit + 15))["cause"], "silent")
        # Asleep for an hour between the two looks, it's as if that hour hadn't passed.
        with mock.patch.object(health.util, "slept", return_value=9 * 3600.0):
            self.assertEqual(self.check(check, woke + timedelta(minutes=limit + 65))["state"], health.OK)

    def test_the_time_a_computer_slept_counts_for_no_run_on_one_job(self):
        for seen in (True, False):
            with self.subTest(seen=seen):
                self.watch(NOON - timedelta(minutes=10))
                self.conn.execute("DELETE FROM events")
                self.on_a_job(prep.STARTED, NOON, company=f"{EMPLOYER} {seen}")
                self.sleeps("jobs", prep.STALE_MINUTES, seen)

    def test_the_time_a_computer_slept_counts_for_no_board_check(self):
        for seen in (True, False):
            with self.subTest(seen=seen):
                self.watch(NOON - timedelta(minutes=10))
                task_id = self.hung()
                self.conn.execute("UPDATE tasks SET started_at = ?, updated_at = ? WHERE id = ?", (iso(NOON), iso(NOON), task_id))
                self.sleeps("pan", tasks.STALE_MINUTES[tasks.SWEEP], seen)

    def test_one_seen_first_after_a_restart_or_a_long_time_unwatched_is_still_found_stuck(self):
        self.watch(NOON - timedelta(days=9))
        with mock.patch.object(health.util, "slept", return_value=300 * 3600.0):
            self.watch(NOON - timedelta(days=8))
        self.on_a_job(prep.STARTED, NOON - timedelta(hours=5))
        # Started again since, it has slept two of those hours. Or it has slept far longer than this has been going.
        for slept, wait in ((2, 0), (900, prep.STALE_MINUTES + 1)):
            with self.subTest(slept=slept), mock.patch.object(health.util, "slept", return_value=slept * 3600.0):
                self.conn.execute("DELETE FROM meta WHERE key LIKE ?", (f"{health.SILENT}%",))
                self.watch(NOON)
                self.watch(NOON + timedelta(minutes=wait))
                self.assertEqual(self.check("jobs", NOON + timedelta(minutes=wait + 15))["cause"], "silent")

    def test_what_an_older_pyrite_noted_of_a_run_is_looked_at_afresh(self):
        self.on_a_job(prep.STARTED, NOON - timedelta(days=3))
        store.set_meta(self.conn, f"{health.SILENT}:jobs", json.dumps({"mark": "1 2026-12-16", "at": iso(NOON - timedelta(days=1))}))
        self.watch(NOON)
        self.assertEqual(self.check("jobs", NOON + timedelta(minutes=15))["cause"], "silent")

    def test_how_long_this_computer_has_slept_is_told_by_its_own_clocks(self):
        before = health.util.slept()
        self.assertGreaterEqual(before, 0)
        self.assertLess(health.util.slept() - before, 60, "It counts time awake.")

    def test_one_refused_since_one_was_going_shows_until_that_one_ends(self):
        task_id = self.hung()
        soon = NOON.replace(hour=5, minute=40)
        with mock.patch.object(tasks, "IS_EXAMPLE", False), mock.patch.object(tasks, "now", return_value=iso(soon)):
            tasks.record_refusal(self.conn, tasks.SWEEP, "A board check is already going.")
        found = self.check("pan", soon)
        self.assertEqual((found["state"], found["cause"]), (health.WARN, "refused"))
        self.assertIn("today at 05:40", found["detail"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tasks WHERE kind = 'sweep'").fetchone()[0], 1)
        self.conn.execute("UPDATE tasks SET finished_at = ?, ok = 1 WHERE id = ?", (iso(soon), task_id))
        self.assertEqual(self.check("pan", soon)["state"], health.OK)

    def test_a_failed_pan_isnt_hidden_by_its_own_runs_row(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20), ok=False, minutes=2)
        self.conn.execute("INSERT INTO runs (started_at) VALUES (?)", (iso(NOON.replace(hour=5, minute=20, second=4)),))
        self.assertEqual((self.check("pan")["state"], self.check("pan")["cause"]), (health.FAIL, "failed"))

    def test_a_pan_by_hand_after_a_failed_one_counts(self):
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20), ok=False, minutes=2)
        self.conn.execute("INSERT INTO runs (started_at, finished_at) VALUES (?, ?)",
                          (iso(NOON.replace(hour=9)), iso(NOON.replace(hour=9, minute=5))))
        self.assertEqual(self.check("pan")["state"], health.OK)

    def test_a_run_waiting_its_turn_isnt_overdue(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        with mock.patch.object(health.tasks, "waiting", return_value={tasks.CLAUDE: {"behind": "board check"}}):
            self.assertEqual(self.check("run")["state"], health.OK)

    def test_a_pause_that_ended_today_doesnt_make_runs_overdue(self):
        self.healthy_runs(NOON - timedelta(days=6))
        self.conn.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (interviews.PAUSE_KEY, NOON.date().isoformat()))
        self.assertEqual(self.check("run", now=NOON.replace(hour=0, minute=10))["state"], health.OK)
        self.assertEqual(self.check("run", now=NOON + timedelta(days=1))["state"], health.FAIL)

    def test_runs_started_again_by_hand_arent_overdue_until_their_next_time(self):
        self.healthy_runs(NOON - timedelta(days=6))
        interviews.pause(self.conn, "")
        with mock.patch.object(interviews, "now", return_value=iso(NOON.replace(hour=11))):
            interviews.resume(self.conn)
        self.assertEqual(self.check("run")["state"], health.OK)
        self.assertEqual(self.check("run", now=NOON + timedelta(days=1))["state"], health.FAIL)

    def test_a_run_scheduled_another_way_is_judged_by_its_history(self):
        for days in range(2, 6):
            self.healthy_runs(NOON - timedelta(days=days))
        with mock.patch.object(health.schedule, "own_tasks", return_value={"pan": None, "run": None}):
            self.assertEqual(self.check("run")["state"], health.FAIL)

    def test_paused_runs_are_off_not_overdue(self):
        self.healthy_runs(NOON - timedelta(days=5))
        interviews.pause(self.conn, "")
        self.assertEqual(self.check("pan")["state"], health.OFF)
        self.assertEqual(self.check("run")["state"], health.OFF)
        self.assertIn("paused", self.check("run")["detail"].lower())

    def test_a_run_not_scheduled_is_off(self):
        with mock.patch.object(health.schedule, "own_tasks", return_value={"pan": SCHEDULED["pan"], "run": None}):
            self.assertEqual(self.check("run")["state"], health.OFF)

    def test_a_scheduled_task_turned_off_warns(self):
        self.healthy_runs()
        own = {**SCHEDULED, "run": {"time": "07:00", "disabled": True}}
        with mock.patch.object(health.schedule, "own_tasks", return_value=own):
            run = self.check("run")
            self.watch()
        self.assertEqual((run["state"], run["cause"]), (health.WARN, "disabled"))
        self.assertIn("turned off", run["detail"])
        self.assertEqual(self.sent, [])

    def test_one_turned_off_that_never_ran_says_so(self):
        with mock.patch.object(health.schedule, "own_tasks", return_value={**SCHEDULED, "run": {"time": "07:00", "disabled": True}}):
            run = self.check("run")
        self.assertEqual((run["state"], run["cause"]), (health.WARN, "disabled"))
        self.assertEqual(run["detail"], "Its scheduled task is turned off, so it won't run by itself. It hasn't run yet.")

    def test_scheduled_but_never_run_is_not_a_failure_until_a_time_it_was_set_for_has_passed(self):
        for since in (None, NOON - timedelta(hours=1)):
            self.set_since(since)
            self.assertEqual(self.check("run")["state"], health.OFF)
        found = self.check("run", NOON + timedelta(days=1))
        self.assertEqual((found["state"], found["cause"]), (health.FAIL, "overdue"))
        self.assertTrue(found["detail"].startswith("Hasn't run yet, though it's set for 07:00"), found["detail"])

    def set_from_settings(self, run_id: str, at: str, when: datetime) -> None:
        """Settings › Daily run sets a run up, or with no time takes it away, on a computer whose scheduler takes it."""
        with mock.patch.object(schedule, "why_not", return_value=""), mock.patch.object(schedule, "_change"), \
                mock.patch.object(schedule, "view", dict), mock.patch.object(store, "now", return_value=iso(when)), \
                mock.patch.object(store, "connect", side_effect=lambda: store_connect(self.db)):
            schedule.change({"run": run_id, "action": "set" if at else "remove", "time": at})

    def test_runs_set_up_after_their_time_of_day_arent_overdue_until_the_next(self):
        # #784: both run by hand at 19:00, and set up the next morning at 11:00.
        self.set_since(None)
        for kind in (tasks.SWEEP, tasks.CLAUDE):
            self.task(kind, NOON.replace(hour=19) - timedelta(days=1))
        for run_id, planned in SCHEDULED.items():
            self.set_from_settings(run_id, planned["time"], NOON.replace(hour=11))
        for minutes in (0, 15, 60 * 14):
            self.watch(NOON + timedelta(minutes=minutes))
        for run_id in SCHEDULED:
            self.assertEqual(self.check(run_id)["state"], health.OK)
        self.assertEqual(self.sent, [])
        tomorrow = NOON.replace(hour=8, minute=10) + timedelta(days=1)
        self.assertEqual(self.check("pan", tomorrow)["state"], health.OK)
        self.assertEqual(self.check("pan", tomorrow + timedelta(minutes=5))["state"], health.FAIL)
        self.assertEqual(self.check("run", tomorrow + timedelta(hours=3))["state"], health.FAIL)

    def test_one_moved_to_a_time_that_has_passed_isnt_overdue_until_the_next(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.CLAUDE, NOON.replace(hour=20) - timedelta(days=1))
        late = {**SCHEDULED, "run": {"time": "20:00", "disabled": False}}
        with mock.patch.object(health.schedule, "own_tasks", return_value=late):
            self.watch(NOON.replace(hour=9))
        self.set_from_settings("run", "07:00", NOON.replace(hour=10, minute=30))
        self.assertEqual(self.check("run", NOON.replace(hour=11))["state"], health.OK)
        self.assertEqual(self.check("run", NOON + timedelta(days=1))["state"], health.FAIL)
        # Set shortly before its time, it's expected at that time.
        self.set_from_settings("run", "07:00", NOON.replace(hour=6, minute=55))
        self.assertEqual(self.check("run")["state"], health.FAIL)

    def test_one_already_set_when_first_seen_is_judged_from_its_next_time(self):
        self.set_since(None)
        self.healthy_runs(NOON - timedelta(days=3))
        self.watch()
        self.assertEqual((self.check("run")["state"], self.check("run")["cause"]), (health.OK, "set"))
        self.watch(NOON + timedelta(hours=5))
        self.assertEqual(self.check("run", NOON + timedelta(days=1))["state"], health.FAIL)

    def test_one_turned_off_or_taken_away_and_set_again_is_judged_from_then(self):
        self.healthy_runs(NOON - timedelta(days=3))
        for own in ({**SCHEDULED, "run": {"time": "07:00", "disabled": True}}, {**SCHEDULED, "run": None}):
            with self.subTest(own=own["run"]):
                self.set_since(NOON - timedelta(days=30))
                with mock.patch.object(health.schedule, "own_tasks", return_value=own):
                    self.watch(NOON - timedelta(hours=1))
                self.assertEqual(self.check("run")["state"], health.OK)
        # A scheduler that can't be asked has said nothing of either.
        self.set_since(NOON - timedelta(days=30))
        with mock.patch.object(health.schedule, "own_tasks", return_value=None):
            self.watch(NOON - timedelta(hours=1))
        self.assertEqual(self.check("run")["state"], health.FAIL)

    def test_a_note_from_a_clock_that_was_ahead_is_made_again(self):
        self.healthy_runs(NOON - timedelta(days=3))
        self.set_since(NOON + timedelta(days=300))
        self.watch()
        self.assertEqual(self.check("run", NOON + timedelta(days=1))["state"], health.FAIL)

    def test_moving_an_overdue_run_doesnt_say_its_working_again(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.watch()
        self.watch(NOON + timedelta(minutes=15))
        self.assertEqual(len(self.sent), 1)
        self.set_from_settings("run", "07:00", NOON + timedelta(minutes=20))
        self.watch(NOON + timedelta(minutes=30))
        self.assertEqual((len(self.sent), health._open(self.conn)), (1, {}))

    def test_an_answer_about_the_runs_never_outlives_a_change(self):
        # #821: the scheduler's answer is kept for minutes, and one asked for before a change may come after it.
        answer = {"pan": None, "run": None}

        def slowly():
            self.set_from_settings("run", "07:00", NOON)
            return answer
        health._scheduled.clear()
        with mock.patch.object(health.schedule, "own_tasks", side_effect=slowly):
            self.assertEqual(health._own_tasks(), answer)
        self.assertEqual(health._own_tasks(), SCHEDULED)
        self.set_from_settings("run", "", NOON)
        with mock.patch.object(health.schedule, "own_tasks", return_value=answer):
            self.assertEqual(health._own_tasks(), answer)

    def test_without_a_scheduler_a_regular_run_that_stops_is_overdue(self):
        for days in range(2, 6):
            self.healthy_runs(NOON - timedelta(days=days))
        with mock.patch.object(health.schedule, "own_tasks", return_value=None):
            self.assertEqual(self.check("run")["state"], health.FAIL)
            self.assertEqual(self.check("run", now=NOON - timedelta(days=1, hours=2))["state"], health.OK)

    def test_without_a_scheduler_a_run_stopped_for_a_week_is_still_overdue(self):
        for days in range(8, 12):
            self.healthy_runs(NOON - timedelta(days=days))
        with mock.patch.object(health.schedule, "own_tasks", return_value=None):
            found = self.check("run")
        self.assertEqual(found["state"], health.FAIL)
        self.assertNotIn("since on", found["detail"])

    def test_without_a_scheduler_an_occasional_run_is_never_overdue(self):
        self.healthy_runs(NOON - timedelta(days=6))
        with mock.patch.object(health.schedule, "own_tasks", return_value=None):
            self.assertEqual(self.check("run")["state"], health.OFF)

    def test_a_scheduler_that_cant_be_asked_never_stops_the_report(self):
        with mock.patch.object(health.schedule, "own_tasks", side_effect=OSError("schtasks is missing")):
            self.assertIn(self.check("run")["state"], (health.OK, health.OFF))

    def test_overdue_is_judged_in_local_time_across_midnight(self):
        # Just after midnight, yesterday's 07:00 run is what's judged, and it ran.
        self.healthy_runs(NOON - timedelta(days=1))
        self.assertEqual(self.check("run", now=NOON.replace(hour=0, minute=10))["state"], health.OK)


class ClaudeCalls(Health):
    def call(self, ok: bool, when: datetime = NOON) -> None:
        self.conn.execute("INSERT INTO claude_runs (ts, kind, ok) VALUES (?, 'triage', ?)", (iso(when), int(ok)))

    def test_three_failed_in_a_row_fails(self):
        self.call(True, NOON - timedelta(hours=3))
        for minutes in (30, 20, 10):
            self.call(False, NOON - timedelta(minutes=minutes))
        self.assertEqual(self.check("claude")["state"], health.FAIL)

    def test_one_failure_warns_and_a_success_after_clears_it(self):
        self.call(False, NOON - timedelta(minutes=20))
        self.assertEqual(self.check("claude")["state"], health.WARN)
        self.call(True, NOON - timedelta(minutes=10))
        self.assertEqual(self.check("claude")["state"], health.OK)

    def test_old_failures_dont_count_but_dont_say_its_fixed_either(self):
        for days in (5, 5, 5):
            self.call(False, NOON - timedelta(days=days))
        found = self.check("claude")
        self.assertEqual((found["state"], found["cause"]), (health.OFF, health.UNCHECKED))

    def test_no_calls_keep_a_failure_open_until_one_works(self):
        for minutes in (30, 20, 10):
            self.call(False, NOON - timedelta(minutes=minutes))
        self.healthy_runs()
        self.watch()
        self.healthy_runs(NOON + timedelta(days=4))
        self.watch(NOON + timedelta(days=4))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM health_incidents WHERE check_id = 'claude' "
                                           "AND resolved_at IS NULL").fetchone()[0], 1)
        self.assertEqual(len(self.sent), 1)


MISSED = json.dumps({"count": 3, "of": 3, "late": 0, "why": "The board answered 403 when asked for the text.", "titles": ["Engineer"]})


class Boards(Health):
    def setUp(self):
        super().setUp()
        self.cfg = {**ON, "watch": {}}

    def board(self, key: str, ok_days_ago: float | None, error: str = "", tried_days_ago: float = 0.1, **more) -> None:
        last_ok = iso(NOON - timedelta(days=ok_days_ago)) if ok_days_ago is not None else None
        row = {"source_key": key, "company": EMPLOYER, "last_run": iso(NOON - timedelta(days=tried_days_ago)), "last_ok": last_ok,
               "last_error": error, "tracked_since": iso(NOON - timedelta(days=30)), **more}
        self.conn.execute(f"INSERT INTO source_status ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        kind, _, ident = key.partition(":")
        self.cfg["watch"].setdefault(kind, {})[ident] = EMPLOYER

    def found(self):
        return self.check("boards", cfg=self.cfg)

    def test_one_board_failing_for_days_warns_without_naming_it(self):
        self.board("greenhouse:contoso", 4, "HTTP 404")
        self.board("lever:fabrikam", 0.1)
        found = self.found()
        self.assertEqual(found["state"], health.WARN)
        self.assertIn("1 of 2", found["detail"])
        self.assertNotIn(EMPLOYER, json.dumps(self.report(cfg=self.cfg)))

    def test_every_board_failing_fails(self):
        self.board("greenhouse:contoso", 4, "HTTP 500")
        self.board("lever:fabrikam", None, "HTTP 500")
        self.assertEqual(self.found()["state"], health.FAIL)

    def test_a_board_failing_since_today_is_ok(self):
        self.board("greenhouse:contoso", 1, "HTTP 500")
        self.assertEqual(self.found()["state"], health.OK)
        self.assertEqual(self.found()["detail"], "All 1 read in the last 3 days.")

    def test_boards_nobody_has_tried_lately_arent_called_read(self):
        # Paused, or a few days away: nothing failed, and nothing was read either (#821).
        for key in ("greenhouse:contoso", "lever:fabrikam", "ashby:tailspin"):
            self.board(key, 10, tried_days_ago=10)
        found = self.found()
        self.assertEqual((found["state"], found["cause"]), (health.OFF, health.UNCHECKED))
        self.assertEqual(found["detail"], "No job board has been read in the last 3 days, or tried.")
        self.board("lever:northwind", 0.1)
        found = self.found()
        self.assertEqual((found["state"], found["detail"]), (health.OK, "1 of 4 read in the last 3 days. 3 not tried in that time."))

    def test_a_new_board_that_gives_no_text_yet_isnt_said_to_have_gone_days_unread(self):
        # Its list was read, so it's never called unread.
        self.board("greenhouse:contoso", None, "3 of 3 postings that fit by title and place couldn't be read.", tracked_since=iso(NOON), missed=MISSED)
        self.assertEqual((self.found()["state"], self.found()["detail"]), (health.OK, "All 1 read in the last 3 days."))
        self.board("lever:fabrikam", 0.1)
        self.assertEqual((self.found()["state"], self.found()["detail"]), (health.OK, "All 2 read in the last 3 days."))

    def test_a_board_never_read_isnt_said_to_have_gone_days_unread(self):
        self.board("greenhouse:contoso", None, "HTTP 404", tracked_since=None)
        found = self.found()
        self.assertEqual((found["state"], found["cause"], found["detail"]), (
            health.FAIL, "unread", "1 of 1 job boards couldn't be read yet. The Sources tab says why."))
        # Beside one that was read and then stopped, each is said as it is.
        self.board("lever:fabrikam", 4, "HTTP 500")
        self.board("ashby:tailspin", 0.1)
        found = self.found()
        self.assertEqual((found["state"], found["detail"]), (
            health.WARN, "1 of 3 job boards haven't been read for 3 days. 1 of 3 job boards couldn't be read yet. The Sources tab says why."))

    def test_a_failure_is_still_told_beside_boards_not_tried(self):
        self.board("greenhouse:contoso", 10, tried_days_ago=10)
        self.board("lever:fabrikam", 5, "HTTP 500")
        found = self.found()
        self.assertEqual(found["state"], health.WARN)
        self.assertIn("1 of 2 job boards haven't been read for 3 days", found["detail"])

    def test_a_board_you_stopped_watching_isnt_counted(self):
        self.board("greenhouse:contoso", 0.1)
        self.board("lever:fabrikam", 10, "HTTP 404")
        del self.cfg["watch"]["lever"]
        self.assertEqual((self.found()["state"], self.found()["detail"]), (health.OK, "All 1 read in the last 3 days."))
        # One you've just added isn't called read.
        self.cfg["watch"]["ashby"] = {"tailspin": EMPLOYER}
        self.assertIn("1 of 2 read", self.found()["detail"])
        del self.cfg["watch"]["greenhouse"]
        self.assertEqual((self.found()["state"], self.found()["detail"]), (health.OFF, "The boards you watch haven't been read yet."))
        del self.cfg["watch"]["ashby"]
        self.assertEqual((self.found()["state"], self.found()["detail"]), (health.OFF, "No job boards are watched yet."))

    def test_settings_that_cant_be_read_dont_say_the_boards_are_fixed(self):
        self.board("greenhouse:contoso", 5, "HTTP 500")
        self.watch(cfg=self.cfg)
        self.assertEqual(len(self.sent), 1)
        health.watch(self.conn, {}, now=NOON + timedelta(hours=1), root=self.root)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM health_incidents WHERE check_id = 'boards' AND resolved_at IS NULL").fetchone()[0], 1)

    def test_a_board_that_lists_nothing_is_no_failure_and_one_that_gives_no_text_is(self):
        self.board("greenhouse:contoso", 0.1, last_count=0, listed_at=iso(NOON - timedelta(days=9)), empty_since=iso(NOON - timedelta(days=8)))
        self.board("lever:fabrikam", 0.1, last_count=0, empty_since=iso(NOON - timedelta(days=8)))
        self.assertEqual(self.found()["state"], health.OK)
        self.board("ashby:tailspin", 5, "30 of 30 postings that fit by title and place couldn't be read.", last_count=40, missed=MISSED)
        self.assertEqual((self.found()["state"], self.found()["detail"]),
                         (health.WARN, "1 of 3 job boards gave no text for any posting that fits in the last 3 days. The Sources tab says why."))
        self.board("ashby:northwind", 5, "HTTP 500")
        self.assertEqual(self.found()["detail"], "1 of 4 job boards haven't been read for 3 days. 1 of 4 job boards gave no text "
                                                 "for any posting that fits in the last 3 days. The Sources tab says why.")

    def test_mail_rows_arent_boards(self):
        self.board("inbox:imap", 9, "login failed")
        self.assertEqual(self.found()["state"], health.OFF)


class Mail(Health):
    def test_not_set_up_is_off(self):
        with mock.patch.object(health.doctor, "mail_check", return_value={"ok": None}):
            self.assertEqual(self.check("mail")["state"], health.OFF)

    def test_set_up_but_not_read_for_days_warns(self):
        key = health.inbox.SOURCE_KEY
        self.conn.execute("INSERT INTO source_status (source_key, last_ok, last_error) VALUES (?, ?, 'login failed')",
                          (key, iso(NOON - timedelta(days=3))))
        with mock.patch.object(health.doctor, "mail_check", return_value={"ok": False}):
            self.assertEqual(self.check("mail")["state"], health.WARN)

    def test_read_today_is_ok(self):
        key = health.inbox.SOURCE_KEY
        self.conn.execute("INSERT INTO source_status (source_key, last_ok) VALUES (?, ?)", (key, iso(NOON - timedelta(hours=5))))
        with mock.patch.object(health.doctor, "mail_check", return_value={"ok": True}):
            self.assertEqual(self.check("mail")["state"], health.OK)


class Backups(Health):
    def test_none_yet_warns(self):
        with mock.patch.object(health.backup, "latest", return_value=None):
            self.assertEqual(self.check("backup")["state"], health.WARN)

    def test_old_warns(self):
        with mock.patch.object(health.backup, "latest", return_value=NOON - timedelta(days=4)):
            self.assertEqual(self.check("backup")["state"], health.WARN)

    def test_old_is_fine_while_paused_for_a_week(self):
        interviews.pause(self.conn, "")
        with mock.patch.object(health.backup, "latest", return_value=NOON - timedelta(days=4)):
            self.assertEqual(self.check("backup")["state"], health.OK)

    def test_a_failed_daily_copy_warns_with_why(self):
        (self.root / backup.DAILY_FAILED).parent.mkdir(parents=True)
        (self.root / backup.DAILY_FAILED).write_text("disk full", encoding="utf-8")
        found = self.check("backup")
        self.assertEqual(found["state"], health.WARN)
        self.assertIn("disk full", found["detail"])


class Disk(Health):
    def usage(self, free: int):
        return mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(total=10**12, used=0, free=free))

    def test_plenty_is_ok(self):
        with self.usage(50 * 2**30):
            self.assertEqual(self.check("disk")["state"], health.OK)

    def test_low_warns_and_very_low_fails(self):
        with self.usage(600 * 2**20):
            self.assertEqual(self.check("disk")["state"], health.WARN)
        with self.usage(100 * 2**20):
            self.assertEqual(self.check("disk")["state"], health.FAIL)


class Database(Health):
    def test_only_checked_when_asked(self):
        found = self.check("database")
        self.assertEqual((found["state"], found["cause"]), (health.OFF, "unchecked"))
        self.assertEqual(self.check("database", deep=True)["state"], health.OK)

    def test_a_damaged_file_fails(self):
        class Damaged:
            def execute(self, sql, *args):
                if "quick_check" in sql:
                    return mock.Mock(fetchall=lambda: [("row 12 missing from index",)])
                raise AssertionError(sql)
        self.assertEqual(health._database(Damaged(), deep=True)["state"], health.FAIL)


class Report(Health):
    def test_worst_state_wins_and_exit_codes_follow_it(self):
        self.healthy_runs()
        self.assertEqual(health.exit_code(self.report()), 0)
        with mock.patch.object(health.backup, "latest", return_value=None):
            self.assertEqual(health.exit_code(self.report()), 1)
        self.healthy_runs(NOON - timedelta(days=2))
        self.conn.execute("DELETE FROM tasks WHERE started_at > ?", (iso(NOON - timedelta(days=1)),))
        self.assertEqual(health.exit_code(self.report()), 2)

    def test_every_check_has_a_label_and_a_known_state(self):
        for found in self.report()["checks"]:
            self.assertTrue(found["label"])
            self.assertIn(found["state"], health.STATES)

    def test_a_check_that_raises_is_reported_not_raised(self):
        with mock.patch.object(health, "_disk", side_effect=RuntimeError("boom")):
            found = self.check("disk")
        self.assertEqual(found["state"], health.WARN)
        self.assertIn("boom", found["detail"])

    def test_the_demo_shows_no_checks(self):
        with mock.patch.object(health.store, "IS_EXAMPLE", True):
            self.assertEqual(health.view(self.conn, ON, now=NOON, root=self.root)["checks"], [])

    def test_the_view_never_raises(self):
        with mock.patch.object(health.interviews, "paused", side_effect=health.sqlite3.OperationalError("locked")):
            found = health.view(self.conn, ON, now=NOON, root=self.root)
        self.assertEqual(found["checks"], [])

    def test_reading_writes_nothing(self):
        self.healthy_runs(NOON - timedelta(days=2))
        before = self.conn.total_changes
        self.report()
        health.view(self.conn, ON, now=NOON, root=self.root)
        self.assertEqual(self.conn.total_changes, before)


class Incidents(Health):
    def overdue(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))

    def open_incidents(self):
        return self.conn.execute("SELECT * FROM health_incidents WHERE resolved_at IS NULL").fetchall()

    def test_an_overdue_run_is_told_only_once_it_stays_overdue(self):
        self.overdue()
        self.watch()
        self.assertEqual(self.sent, [])
        self.watch(NOON + timedelta(minutes=11))
        self.assertEqual(len(self.sent), 1)

    def test_a_run_that_starts_soon_after_waking_is_never_told(self):
        self.overdue()
        self.watch()
        self.task(tasks.CLAUDE, NOON + timedelta(minutes=2))
        self.watch(NOON + timedelta(minutes=5))
        self.watch(NOON + timedelta(minutes=20))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.open_incidents(), [])

    def test_a_pause_turns_a_problem_off_without_calling_it_fixed(self):
        self.overdue()
        self.watch()
        self.watch(NOON + timedelta(minutes=15))
        interviews.pause(self.conn, "")
        self.watch(NOON + timedelta(minutes=30))
        self.assertEqual(self.open_incidents(), [])
        self.assertEqual(len(self.sent), 1)

    def test_a_stopped_run_warns_and_alerts_nothing(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False, detail=tasks.STOPPED)
        self.assertEqual(self.check("run")["state"], health.WARN)
        self.watch()
        self.assertEqual(self.sent, [])

    def test_a_run_that_died_is_told_even_with_the_run_notice_on(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=None)
        with mock.patch.object(health.tasks, "_died", return_value=True):
            self.assertEqual(self.check("run")["cause"], "died")
            self.watch(cfg={**ON, "dashboard": {**ON["dashboard"], "notify_run": True}})
        self.assertEqual(len(self.sent), 1)

    def test_only_one_incident_a_check_can_be_open(self):
        add = "INSERT INTO health_incidents (check_id, state, opened_at) VALUES ('disk', 'fail', ?)"
        self.conn.execute(add, (iso(NOON),))
        with self.assertRaises(health.sqlite3.IntegrityError):
            self.conn.execute(add, (iso(NOON),))

    def test_two_watchers_at_once_open_one_incident_and_alert_once(self):
        self.healthy_runs()
        self.conn.commit()
        other = store.connect(Path(self.tmp.name) / "t.db")
        self.addCleanup(other.close)
        low = mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=10 * 2**20))
        with low:
            health.watch(self.conn, ON, now=NOON, root=self.root)
            health.watch(other, ON, now=NOON, root=self.root)
        self.assertEqual(len(self.open_incidents()), 1)
        self.assertEqual(len(self.sent), 1)

    def test_a_failure_opens_one_incident_and_alerts_once(self):
        self.overdue()
        self.watch()
        self.watch(NOON + timedelta(minutes=15))
        self.watch(NOON + timedelta(minutes=30))
        self.assertEqual([row["check_id"] for row in self.open_incidents()], ["run"])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("daily run", self.sent[0][1])
        self.assertIn("Open Pyrite", self.sent[0][1])

    def test_recovery_resolves_it_and_says_so_once(self):
        self.overdue()
        self.watch()
        self.watch(NOON + timedelta(minutes=15))
        self.task(tasks.CLAUDE, NOON + timedelta(minutes=20))
        self.watch(NOON + timedelta(minutes=30))
        self.watch(NOON + timedelta(minutes=45))
        self.assertEqual(self.open_incidents(), [])
        row = self.conn.execute("SELECT * FROM health_incidents").fetchone()
        self.assertEqual(row["resolved_at"], iso(NOON + timedelta(minutes=30)))
        self.assertEqual(len(self.sent), 2)
        self.assertIn("working again", self.sent[1][0].lower() + self.sent[1][1].lower())

    def test_a_run_going_again_isnt_yet_back_to_normal(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False)
        self.watch()
        self.assertEqual([title for title, _ in self.sent], ["Pyrite needs a look"])
        again = self.task(tasks.CLAUDE, NOON + timedelta(minutes=10), ok=None)
        self.watch(NOON + timedelta(minutes=12))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual([row["check_id"] for row in self.open_incidents()], ["run"])
        self.conn.execute("UPDATE tasks SET finished_at = ?, ok = 1 WHERE id = ?", (iso(NOON + timedelta(minutes=14)), again))
        self.conn.commit()
        self.watch(NOON + timedelta(minutes=15))
        self.assertEqual([title for title, _ in self.sent], ["Pyrite needs a look", "Pyrite is working again"])

    def test_a_warning_opens_an_incident_but_sends_nothing(self):
        self.healthy_runs()
        with mock.patch.object(health.backup, "latest", return_value=None):
            self.watch()
        self.assertEqual([row["check_id"] for row in self.open_incidents()], ["backup"])
        self.assertEqual(self.sent, [])

    def test_a_warning_that_turns_into_a_failure_alerts_then(self):
        self.healthy_runs()
        with mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=600 * 2**20)):
            self.watch()
        with mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=100 * 2**20)):
            self.watch(NOON + timedelta(minutes=15))
        rows = self.open_incidents()
        self.assertEqual([(row["check_id"], row["state"]) for row in rows], [("disk", health.FAIL)])
        self.assertEqual(len(self.sent), 1)

    def test_a_recovery_nobody_was_told_about_is_silent(self):
        self.healthy_runs()
        with mock.patch.object(health.backup, "latest", return_value=None):
            self.watch()
        self.watch(NOON + timedelta(minutes=15))
        self.assertEqual(self.open_incidents(), [])
        self.assertEqual(self.sent, [])

    def test_an_unchecked_database_leaves_its_incident_open(self):
        self.conn.execute("INSERT INTO health_incidents (check_id, state, opened_at, detail) VALUES ('database', 'fail', ?, '')",
                          (iso(NOON - timedelta(hours=1)),))
        self.healthy_runs()
        self.watch()
        self.assertEqual([row["check_id"] for row in self.open_incidents()], ["database"])

    def test_the_switch_turns_alerts_off_but_still_keeps_the_log(self):
        self.overdue()
        self.watch(cfg={**ON, "dashboard": {**ON["dashboard"], "notify_health": False}})
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.open_incidents()), 1)

    def test_never_from_the_demo(self):
        self.overdue()
        with mock.patch.object(health.store, "IS_EXAMPLE", True):
            self.watch()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.open_incidents(), [])

    def test_a_failed_run_already_told_by_the_run_notice_isnt_told_twice(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False)
        self.watch(cfg={**ON, "dashboard": {**ON["dashboard"], "notify_run": True}})
        self.assertEqual(self.sent, [])
        self.assertIsNotNone(self.open_incidents()[0]["notified_at"])

    def test_an_alert_never_names_an_employer_or_a_reason(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False, detail=f"Couldn't tailor {EMPLOYER}")
        self.watch()
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn(EMPLOYER, " ".join(self.sent[0]))

    def test_one_alert_names_every_new_failure(self):
        self.healthy_runs(NOON - timedelta(days=1))
        self.task(tasks.SWEEP, NOON.replace(hour=5, minute=20))
        self.task(tasks.CLAUDE, NOON.replace(hour=7, minute=5), ok=False)
        with mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=10 * 2**20)):
            self.watch()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("daily run", self.sent[0][1])
        self.assertIn("disk", self.sent[0][1].lower())

    def test_a_notification_that_cant_be_shown_is_tried_again_next_time(self):
        self.healthy_runs()
        low = mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=10 * 2**20))
        with low, mock.patch.object(health.notify, "send", return_value=False):
            self.watch()
        self.assertIsNone(self.open_incidents()[0]["notified_at"])
        with low:
            self.watch(NOON + timedelta(minutes=15))
            self.watch(NOON + timedelta(minutes=30))
        self.assertEqual(len(self.sent), 1)
        self.assertIsNotNone(self.open_incidents()[0]["notified_at"])

    def test_a_watch_that_breaks_never_raises(self):
        with mock.patch.object(health, "report", side_effect=RuntimeError("boom")):
            self.watch()  # nothing raised

    def test_the_view_says_since_when(self):
        self.overdue()
        self.watch()
        found = health.view(self.conn, ON, now=NOON + timedelta(hours=1), root=self.root)
        run = next(c for c in found["checks"] if c["id"] == "run")
        self.assertEqual(run["since"], iso(NOON))
        self.assertEqual(found["state"], health.FAIL)

    def test_history_lists_newest_first(self):
        self.overdue()
        self.watch()
        self.task(tasks.CLAUDE, NOON + timedelta(minutes=20))
        self.watch(NOON + timedelta(minutes=30))
        history = health.history(self.conn)
        self.assertEqual(history[0]["check_id"], "run")
        self.assertEqual(history[0]["minutes"], 30)


class Watchers(Health):
    def test_each_run_watches_at_its_end(self):
        with mock.patch.object(tasks, "_sweep", return_value="Read 0 boards"), \
                mock.patch.object(tasks.backup, "daily"), mock.patch("pyrite.health.watch") as watch:
            task_id = tasks.begin(self.conn, tasks.SWEEP)
            self.assertTrue(tasks.run(self.conn, CFG, task_id))
        watch.assert_called_once()

    def test_a_run_that_fails_still_watches(self):
        with mock.patch.object(tasks, "_sweep", side_effect=RuntimeError("boom")), mock.patch("pyrite.health.watch") as watch:
            task_id = tasks.begin(self.conn, tasks.SWEEP)
            self.assertFalse(tasks.run(self.conn, CFG, task_id))
        watch.assert_called_once()

    def test_a_watch_that_raises_never_fails_the_run(self):
        with mock.patch.object(tasks, "_sweep", return_value="Read 0 boards"), mock.patch.object(tasks.backup, "daily"), \
                mock.patch.object(health, "report", side_effect=RuntimeError("boom")):
            task_id = tasks.begin(self.conn, tasks.SWEEP)
            self.assertTrue(tasks.run(self.conn, CFG, task_id))

    def test_the_dashboard_watches_on_a_timer_until_stopped(self):
        stop = mock.Mock()
        stop.wait.side_effect = [False, False, True]
        with mock.patch.object(server.health, "watch") as watch, mock.patch.object(server, "connect", return_value=mock.MagicMock()):
            server._health_watch(stop)
        self.assertEqual(watch.call_count, 2)


class OnTheDashboard(Health):
    def test_the_page_state_carries_health(self):
        found = server.build_state(self.conn, CFG)["health"]
        self.assertIn(found["state"], health.STATES)
        self.assertEqual({c["id"] for c in found["checks"]}, set(health.CHECKS))

    def test_the_switch_is_on_settings_and_on_by_default(self):
        from pyrite import options

        fields = {f["id"]: f for section in options.view()["sections"] for panel in section["panels"] for f in panel["fields"]}
        self.assertIn("dashboard.notify_health", fields)
        self.assertTrue(fields["dashboard.notify_health"]["default"])


class StatusLine(OnThePage, ClaudeRun):
    def test_a_run_that_may_be_stuck_counts_as_a_problem_even_while_its_kind_is_going(self):
        # #915: it was only in the details, so nothing on the page said to look.
        stuck, other = ({"id": "jobs", "label": "Runs on one job", "state": "warn", "detail": "Past its limit.", "cause": cause, "why": ""}
                        for cause in ("silent", "old"))
        board = {**stuck, "id": "pan", "label": "Board check"}

        def look(page, _dialogs):
            said = {}
            for name, check, going in (("another warning", other, {}), ("one job", stuck, {}),
                                       ("the board check itself", board, {"sweep": {"id": 1, "state": "running", "started_at": store.now(), "detail": ""}})):
                page.evaluate("([check, tasks]) => { state.health = { checks: [check] }; state.tasks = tasks; $('health').dataset.said = '';"
                              " renderHealth(); renderStatus(); }", [check, going])
                said[name] = (" · 1 problem" in page.inner_text("#status-text"), page.evaluate("$('status').classList.contains('problem')"))
            return said
        self.assertEqual(self.on_page(look), {"another warning": (False, False), "one job": (True, True), "the board check itself": (True, True)})


class Command(Health):
    def run_cli(self, *args: str):
        from io import StringIO

        from pyrite import cli

        class Terminal(StringIO):
            def isatty(self):
                return True

        out = Terminal()
        with mock.patch("sys.stdout", out), closing(store.connect(Path(self.tmp.name) / "t.db")) as conn, \
                mock.patch.object(cli, "_open_db", return_value=conn), mock.patch.object(health, "watch_now") as watch_now:
            watch_now.side_effect = lambda conn, cfg, deep=False: health.report(conn, cfg, now=NOON, deep=deep, root=self.root)
            with self.assertRaises(SystemExit) as stopped:
                cli.main(["health", *args])
        return stopped.exception.code, out.getvalue()

    def test_json_and_exit_code(self):
        self.healthy_runs()
        self.conn.commit()
        code, out = self.run_cli("--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["state"], health.OK)

    def test_the_real_command_keeps_incidents_and_exits_two_for_a_failure(self):
        from io import StringIO

        from pyrite import cli

        self.healthy_runs()
        self.conn.commit()
        out = StringIO()
        real_report = health.report

        def at_noon(conn, cfg, now=None, deep=False, root=None):
            # The runs above are healthy as of NOON, so the command is judged then, not on whatever day the suite runs.
            return real_report(conn, cfg, now=NOON, deep=deep, root=root)

        with mock.patch("sys.stdout", out), closing(store.connect(Path(self.tmp.name) / "t.db")) as conn, \
                mock.patch.object(cli, "_open_db", return_value=conn), mock.patch.object(health, "report", at_noon), \
                mock.patch.object(health.shutil, "disk_usage", return_value=mock.Mock(free=10 * 2**20)):
            with self.assertRaises(SystemExit) as stopped:
                cli.main(["health", "--json"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.conn.execute("SELECT check_id FROM health_incidents").fetchall()[0][0], "disk")

    def test_a_database_that_wont_open_exits_three(self):
        from pyrite import cli

        with mock.patch.object(cli, "_open_db", side_effect=store.Unusable("damaged")), \
                mock.patch("sys.stderr"), self.assertRaises(SystemExit) as stopped:
            cli.main(["health"])
        self.assertEqual(stopped.exception.code, health.BROKEN)

    def test_a_database_that_cant_keep_incidents_exits_three(self):
        from io import StringIO

        from pyrite import cli

        out = StringIO()
        damaged = {"state": health.OK, "checks": [], "unrecorded": "database disk image is malformed", "broken": True}
        with mock.patch("sys.stdout", out), mock.patch("sys.stderr", StringIO()), \
                closing(store.connect(Path(self.tmp.name) / "t.db")) as conn, \
                mock.patch.object(cli, "_open_db", return_value=conn), mock.patch.object(health, "watch_now", return_value=damaged), \
                self.assertRaises(SystemExit) as stopped:
            cli.main(["health", "--json"])
        self.assertEqual(stopped.exception.code, health.BROKEN)

    def test_text_names_each_check(self):
        self.healthy_runs(NOON - timedelta(days=2))
        self.conn.commit()
        code, out = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("Daily run", out)
        self.assertIn("FAIL", out)


if __name__ == "__main__":
    unittest.main()


class ScheduledCommands(Health):
    def run_it(self, *argv, opens=None):
        with mock.patch.object(cli, "connect", side_effect=opens or (lambda: store.connect(Path(self.tmp.name) / "t.db"))), \
                mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(tasks, "IS_EXAMPLE", False), \
                mock.patch.object(notices, "after_task"), mock.patch.object(tasks, "_watch"), \
                mock.patch.object(cli, "_on_terminal", return_value=False), self.assertRaises((SystemExit, store.Unusable)) as caught:
            args = cli.build_parser().parse_args(argv)
            args.func(args)
        return str(caught.exception)

    def test_a_sweep_that_cant_start_shows_as_failed(self):
        self.task(tasks.RESCORE, datetime.now().astimezone(), ok=None)
        with mock.patch.object(tasks, "refusal", return_value="A rescore is already going."):
            self.assertIn("already going", self.run_it("sweep"))
        found = tasks.latest(self.conn)[tasks.SWEEP]
        self.assertEqual((found["state"], found["detail"]), ("failed", "A rescore is already going."))

    def test_a_scheduled_run_that_cant_open_the_database_tells_you(self):
        for command, name in (("sweep", "board check"), ("run", "daily run")):
            with self.subTest(command):
                self.sent.clear()
                self.assertIn("damaged", self.run_it(command, opens=store.Unusable("The database is damaged.")))
                self.assertEqual(self.sent, [("Pyrite needs a look", f"The {name} couldn't use Pyrite's database. Open Pyrite to see why.")])
        self.sent.clear()
        with mock.patch.object(store, "read_config", return_value={"dashboard": {health.SWITCH: False}}):
            self.run_it("sweep", opens=store.Unusable("The database is damaged."))
        self.assertEqual(self.sent, [])


class WhereTheFixIs(unittest.TestCase):
    """A finding that names where its fix is names a place the dashboard has: backups are under Profile › Workspace,
    and Settings has no Workspace section (QA round 2)."""

    def test_the_backup_and_database_findings_name_profile_workspace(self):
        source = Path(health.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Settings › Workspace", source)
        self.assertEqual(source.count("Profile › Workspace and backup"), 2)
