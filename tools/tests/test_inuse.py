"""What's using the code and the database now is asked in one place by an update, an automatic one, a restart, Put back and a
rescore (#794): each refuses at once and names it, gives a save under way a moment, and leaves no Claude process behind."""
import contextlib
import json
import subprocess
import sys
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from contextlib import closing
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, ClaudeRun, called_soon

from pyrite import (
    answers,
    backup,
    claude_code,
    culture,
    drafthold,
    inuse,
    launch,
    localtax,
    myroles,
    outreach,
    prep,
    refresh,
    research,
    server,
    store,
    tasks,
    update,
    workday,
    worksearch,
)

BEHIND = {"available": True, "behind": 2, "changes": [], "current": "a", "latest": "b", "branch": "main", "why_not": None, "switch": False}
DONE = {"from": "a", "to": "b", "behind": 2, "switched": False, "branch": "main", "packages": None}


class InUse(ClaudeRun):
    """A dashboard over HTTP, with GitHub ahead and a copy to put back. `restarted` counts restarts asked for."""

    def setUp(self):
        super().setUp()
        for target, name, value in ((store, "IS_EXAMPLE", False), (server, "IS_EXAMPLE", False), (store, "DB_PATH", self.root / "data" / "pyrite.db")):
            self.patch(target, name, value)
        with closing(store.connect(store.DB_PATH)) as conn:
            self.conn.commit()
            self.conn.backup(conn)
        self.conn.close()
        self.conn = store.connect(store.DB_PATH)
        self.addCleanup(self.conn.close)
        self.copy = backup.make(self.root)["name"]
        self.patch(server, "load_config", mock.Mock(return_value={**CFG, "dashboard": {"auto_update": True}}))
        self.patch(server, "STATE", server.SharedState(dict))
        self.patch(server, "_workspace_page", dict)
        self.patch(update, "check", lambda **_: dict(BEHIND))
        self.patch(update, "moved", lambda: {"from": "a", "to": "b"})

        self.applied = mock.Mock()  # Called as the code moves, once what holds the dashboard for that has let it.

        def apply(switch, around):
            with around():
                self.applied()
                return dict(DONE)
        self.patch(update, "apply", apply)
        self.patch(server.secondcopy, "fetch", lambda *_: None)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.httpd.restart_soon = self.restarted = mock.Mock()
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.httpd.server_address[1]}{path}", method="POST",
                                         headers={"Content-Type": "application/json"}, data=json.dumps(body or {}).encode())
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def refused(self, names):
        """Each of the five refuses, naming it, and changes nothing."""
        for path, body in (("/api/update", {}), ("/api/restart", {}), ("/api/profile/restore", {"name": self.copy}), ("/api/profile/rescore", {})):
            status, said = self.post(path, body)
            self.assertEqual(status, 400, (path, said))
            self.assertIn(names, said["error"], path)
        self.assertIn(names, server.update_state(server.load_config())["why_not"])
        self.assertIsNone(server.auto_update(self.httpd, server.load_config()))
        self.applied.assert_not_called()
        self.restarted.assert_not_called()

    def started(self, kind):
        store.log_event(self.conn, self.job, kind)
        self.conn.commit()

    def test_with_nothing_going_each_goes_through(self):
        for path, body in (("/api/profile/rescore", {}), ("/api/update", {}), ("/api/restart", {}), ("/api/profile/restore", {"name": self.copy})):
            with self.subTest(path):
                status, said = self.post(path, body)
                self.assertEqual(status, 200, said)
        self.assertEqual(called_soon(self.restarted, times=3).call_count, 3)
        self.assertEqual(claude_code.held_off, "")

    def test_every_run_on_one_job_is_named(self):
        for started, name in ((prep.STARTED, "Interview prep is going for Acme"), (answers.STARTED, "Draft answers is going for Acme"),
                              (outreach.STARTED, "Picking facts for a first note is going for Acme"),
                              (workday.STARTED, "Autofill is going for Acme"),
                              (refresh.KINDS[refresh.RESUME_KIND].started, "Refresh resume is rewriting the Acme draft")):
            with self.subTest(name):
                self.started(started)
                self.refused(name)
                self.conn.execute("DELETE FROM events")
                self.conn.commit()

    def test_autofill_is_waited_for_and_never_named_as_one_to_end(self):
        # #915: it notes no process, and ending one would close a form that's being filled.
        ahead = store.now()
        self.started(workday.STARTED)
        claude_code.note_process(self.conn, self.job, workday.STARTED)
        late = datetime.fromisoformat(ahead) + timedelta(days=3)
        self.assertEqual(inuse.silent(self.conn, late), [])
        self.assertIn("Autofill is going", inuse.going(self.conn))

    def test_a_start_dated_ahead_is_over_unless_its_process_is_there(self):
        # #906: noted while the clock was wrong, each counted as going until that day came.
        def at(minutes):
            return (datetime.now(UTC) + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        record = culture._record("Acme")
        self.addCleanup(record.path.unlink, missing_ok=True)

        def one_job(started):
            self.conn.execute("INSERT INTO events (job_id, ts, kind, detail) VALUES (?, ?, ?, '')", (self.job, started, prep.STARTED))

        def discover(started):
            self.conn.execute("INSERT INTO runs (started_at) VALUES (?)", (started,))

        def hold(started):
            store.set_meta(self.conn, f"{drafthold.KEY}{self.job}", json.dumps({"by": drafthold.REWRITE, "pid": 1, "pid_started": None, "since": started}))
            return drafthold.holder(self.conn, self.job)

        def task(started):
            self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, detail) VALUES ('tailor', ?, ?, '')", (started, started))

        def research_run(started):
            record.save({**record.identity, "state": "running", "started_at": started})
        for begins, look in ((one_job, lambda: inuse.going(self.conn)), (discover, lambda: inuse.going(self.conn)),
                             (hold, lambda: drafthold.holder(self.conn, self.job)), (task, lambda: inuse.going(self.conn)),
                             (research_run, lambda: inuse.going(self.conn))):
            for minutes, going in ((60 * 24 * 40, False), (6, False), (4, True), (-1, True)):
                with self.subTest(begins.__name__, minutes=minutes):
                    begins(at(minutes))
                    self.assertEqual(bool(look()), going)
                    for table in ("events", "runs", "tasks", "meta"):
                        self.conn.execute(f"DELETE FROM {table}")
                    record.path.unlink(missing_ok=True)
        # Its process says otherwise, as of a run that goes on while the clock is put right.
        one_job(at(60 * 24 * 40))
        claude_code.note_process(self.conn, self.job, prep.STARTED)
        self.assertIn("Interview prep is going", inuse.going(self.conn) or "")

    def test_research_is_named(self):
        for record, name in ((culture._record("Acme"), "Research on an employer"), (server.outlook._record("Robotics"), "An industry's outlook"),
                             (localtax._record("Madison, WI"), "Local tax research"), (worksearch._record("WI"), "Research on work search rules")):
            with self.subTest(name):
                self.addCleanup(record.path.unlink, missing_ok=True)
                record.begin()
                self.refused(name)
                record.finish(True, "Done")
                self.assertIsNone(inuse.going(self.conn))

    def test_a_batch_run_and_one_that_waits_its_turn_are_named(self):
        with closing(store.connect()) as conn:
            task = tasks.begin(conn, tasks.CHECK, "{}", here=True)
            self.refused("A check of your drafts is going")
            tasks._finish(conn, task, True, "Done")
            tasks._note_wait(conn, tasks.CLAUDE, "board check")
            self.refused("The scheduled Claude run is waiting its turn")
            tasks._note_wait(conn, tasks.CLAUDE, None)
        self.assertIsNone(inuse.going(self.conn))

    def test_a_draft_a_check_has_is_named(self):
        with closing(store.connect()) as conn, drafthold.holding(conn, self.job, drafthold.CHECK):
            self.refused("The Acme draft is being checked")

    def heard(self, pid):
        self.pid, self.pid_started = pid, launch.process_started(pid)
        claude_code.on_start.remove(self.heard)
        self.up.set()

    def test_a_suggest_call_is_named_at_once_and_ends_with_the_dashboard(self):
        blocker = self.blocked_call()
        self.refused(f"Claude is still busy with “{claude_code.KIND_LABELS[myroles.KIND]}”")
        claude_code.end_calls()
        blocker.join(30)
        self.assertFalse(blocker.is_alive())
        self.assertNotEqual(launch.process_started(self.pid), self.pid_started)
        self.assertEqual(claude_code.calls(), [])

    def blocked_call(self):
        """A Suggest picks request that waits for Claude, on a thread, with a process that never ends by itself."""
        self.up = threading.Event()

        def suggest(*_, **__):
            claude_code.on_start.append(self.heard)
            with claude_code.asking(myroles.KIND):
                claude_code.run_process([sys.executable, "-c", "import time\nwhile True: time.sleep(9)"], input="", cwd=self.root, timeout=120)
            return {}
        self.patch(claude_code, "find_claude", lambda: "claude")
        self.patch(claude_code, "signed_in", lambda _: True)
        self.patch(myroles, "suggest", suggest)
        thread = threading.Thread(target=self.post, args=("/api/profile/suggest-picks",), daemon=True)
        thread.start()
        self.assertTrue(self.up.wait(30))
        self.addCleanup(claude_code.end_calls)
        return thread

    def slow_save(self):
        """A save under way: returns what lets it finish."""
        inside, go = threading.Event(), threading.Event()

        def save(body):
            inside.set()
            go.wait(30)
            return {"saved": True}
        patcher = mock.patch.dict(server.PROFILE_WRITES, {"/api/settings": save})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(go.set)
        self.saved = []
        threading.Thread(target=lambda: self.saved.append(self.post("/api/settings")), daemon=True).start()
        self.assertTrue(inside.wait(30))
        return go

    def test_a_save_under_way_is_waited_for_and_then_the_change_goes_on(self):
        go = self.slow_save()
        real = server.STATE.settle

        def settle(seconds):
            self.assertEqual(seconds, server.SETTLE_SECONDS)
            go.set()  # The save finishes while the update waits for it.
            return real(30)
        with mock.patch.object(server.STATE, "settle", settle):
            self.assertEqual(self.post("/api/update")[0], 200)
        self.assertEqual([status for status, _ in self.saved], [200])
        called_soon(self.restarted).assert_called_once_with()

    def test_a_save_that_takes_longer_refuses_it(self):
        go = self.slow_save()
        with mock.patch.object(server, "SETTLE_SECONDS", 0):
            self.refused_for_save()
        go.set()

    def refused_for_save(self):
        for path, body in (("/api/update", {}), ("/api/restart", {}), ("/api/profile/restore", {"name": self.copy}), ("/api/profile/rescore", {})):
            status, said = self.post(path, body)
            self.assertEqual((status, "Something you saved is still being worked on" in said["error"]), (400, True), (path, said))
        self.assertIsNone(server.auto_update(self.httpd, server.load_config()))
        self.applied.assert_not_called()
        self.restarted.assert_not_called()

    def test_two_updates_at_once_dont_wait_for_each_other(self):
        state = server.SharedState(dict)
        both = threading.Barrier(2)
        settled = []

        def one():
            with state.changing():
                both.wait(30)
                settled.append(state.settle(30))
        threads = [threading.Thread(target=one) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(settled, [True, True])

    def test_a_run_that_starts_while_the_new_code_is_tried_stops_the_update(self):
        def apply(switch, around):
            with closing(store.connect()) as conn:  # As one started in a terminal would.
                store.log_event(conn, self.job, prep.STARTED)
                conn.commit()
            with around():
                self.fail("the code moved under a run")
        with mock.patch.object(update, "apply", apply):
            status, said = self.post("/api/update")
        self.assertEqual((status, "Interview prep is going for Acme" in said["error"]), (400, True))
        self.restarted.assert_not_called()

    def test_a_restart_or_put_back_waits_for_an_update_being_tried_and_names_it(self):
        with mock.patch.object(update, "going", return_value=True):
            for path, body in (("/api/restart", {}), ("/api/profile/restore", {"name": self.copy})):
                status, said = self.post(path, body)
                self.assertEqual((status, "An update is being tried" in said["error"]), (400, True), said)
            self.assertEqual(self.post("/api/update")[0], 200)  # It never waits for itself.
        self.assertFalse(update.going())

    def test_no_claude_run_or_worker_starts_while_the_code_moves(self):
        said = []

        def apply(switch, around):
            self.assertEqual(claude_code.held_off, "")  # While the new code is tried, they start as ever.
            with around():
                for start in (lambda: claude_code.run_process(["claude"], input="", cwd=self.root, timeout=1),
                              lambda: claude_code.spawn_worker("task", 1, cwd=self.root)):
                    with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started")), contextlib.suppress(OSError):
                        start()
                        self.fail("it started")
                    said.append(claude_code.held_off)
            return dict(DONE)
        with mock.patch.object(update, "apply", apply):
            self.assertEqual(self.post("/api/update")[0], 200)
        self.assertIn("being updated", said[1])
        self.assertEqual(claude_code.held_off, "")

    def test_a_damaged_or_lost_database_doesnt_hold_up_put_back_or_an_update(self):
        self.conn.close()
        path = store.DB_PATH
        for damage in (lambda: path.write_bytes(b"not a database at all, really" * 100), path.unlink):
            with self.subTest(damage):
                damage()
                self.assertEqual(self.post("/api/update")[0], 200)
                status, said = self.post("/api/profile/restore", {"name": self.copy})
                self.assertEqual(status, 200, said)

    def test_a_run_that_slept_past_its_time_with_the_pc_is_still_going_while_its_process_is(self):
        self.started(prep.STARTED)
        process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(process.stdin.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        claude_code.note_process(self.conn, self.job, prep.STARTED, process.pid)
        self.conn.execute("UPDATE events SET ts = '2026-12-01T10:00:00+00:00'")
        self.conn.commit()
        self.refused("Interview prep is going for Acme")
        with mock.patch.object(launch, "process_started", return_value="another program's"):  # Its id was taken since.
            self.assertIsNone(inuse.going(self.conn))

    def test_research_whose_file_cant_be_read_holds_nothing_up(self):
        self.addCleanup(localtax.path().unlink, missing_ok=True)
        localtax.path().parent.mkdir(parents=True, exist_ok=True)
        localtax.path().write_text('{"state": "running", "started_at": "yesterday"}', encoding="utf-8")
        self.assertIsNone(inuse.going(self.conn))
        self.assertIsInstance(localtax._record(), research.Record)


if __name__ == "__main__":
    unittest.main()
