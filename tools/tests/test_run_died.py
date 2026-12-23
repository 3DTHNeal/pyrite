"""A run of Claude on one job whose process is gone says so at once, not when its time limit is up (#650)."""
import json
import subprocess
import sys
import unittest
import unittest.mock as mock

import support
from support import CFG, ClaudeRun

from pyrite import answers, claude_code, launch, outreach, prep, store


class RunDied(ClaudeRun):
    KINDS = (outreach, prep, answers)

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'interviewing', applied_at = ?, status_changed_at = ? WHERE id = ?",
                          ("2026-12-01T10:00:00+00:00", "2026-12-01T10:00:00+00:00", self.job))
        self.conn.commit()

    def worker(self) -> subprocess.Popen:
        """A process that waits to be ended, as a worker in the middle of a call would."""
        process = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)

        def end():
            process.kill()
            process.wait()
            process.stdin.close()
        self.addCleanup(end)
        return process

    def state(self, kind) -> str:
        return kind.states(self.conn)[self.job]["state"]

    def test_it_runs_while_its_process_does_and_has_stopped_once_thats_gone(self):
        for kind in self.KINDS:
            with self.subTest(kind.__name__):
                process = self.worker()
                store.log_event(self.conn, self.job, kind.STARTED)
                claude_code.note_process(self.conn, self.job, kind.STARTED, process.pid)
                self.assertEqual(self.state(kind), "running")
                process.kill()
                process.wait()
                self.assertEqual(self.state(kind), "failed")
                self.assertIn("The run stopped without finishing", kind.states(self.conn)[self.job]["detail"])

    def test_the_job_can_be_claimed_again_and_the_new_run_isnt_taken_for_the_dead_one(self):
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ?1, status_changed_at = ?1 WHERE id = ?2", (store.now(), self.job))
        process = self.worker()
        outreach.begin(self.conn, self.job)
        claude_code.note_process(self.conn, self.job, outreach.STARTED, process.pid)
        with self.assertRaisesRegex(ValueError, "already"):
            outreach.begin(self.conn, self.job)
        process.kill()
        process.wait()
        outreach.begin(self.conn, self.job)
        self.assertEqual(self.state(outreach), "running")  # Its own process isn't noted yet, so the clock decides.

    def test_a_run_that_noted_no_process_or_a_damaged_note_goes_by_the_clock(self):
        store.log_event(self.conn, self.job, prep.STARTED)
        self.assertEqual(self.state(prep), "running")
        event = self.conn.execute("SELECT MAX(id) FROM events").fetchone()[0]
        for note in ("", "[]", "{", json.dumps({"event": event}), json.dumps({"event": event, "pid": "x", "pid_started": "1", "since": "?"})):
            with self.subTest(note):
                store.set_meta(self.conn, f"{claude_code.RUN_PROCESS}{self.job}:{prep.STARTED}", note)
                self.assertEqual(self.state(prep), "running")
        self.conn.execute("UPDATE events SET ts = '2026-12-01T10:00:00+00:00'")
        self.assertEqual(self.state(prep), "failed")

    def test_the_button_notes_the_process_it_started(self):
        process = self.worker()
        with mock.patch.object(prep, "find_claude", return_value="claude"), mock.patch.object(claude_code, "signed_in", return_value=True), \
                mock.patch.object(claude_code.subprocess, "Popen", return_value=process):
            prep.start(self.conn, self.job)
        self.assertEqual(self.state(prep), "running")
        process.kill()
        process.wait()
        self.assertEqual(self.state(prep), "failed")

    def test_each_run_notes_its_own_process_before_it_asks_claude(self):
        started = launch.process_started(support.os.getpid())
        for kind in self.KINDS:
            with self.subTest(kind.__name__):
                store.log_event(self.conn, self.job, kind.STARTED)
                noted = []

                def ask(*_args, kind=kind, noted=noted, **_kw):
                    noted.append(json.loads(store.get_meta(self.conn, f"{claude_code.RUN_PROCESS}{self.job}:{kind.STARTED}")))
                    raise claude_code.ClaudeFailed("Stopped here.")
                (self.folder / answers.DATA).write_text(json.dumps({"questions": [{"question": "Why us?", "limit": None}]}), encoding="utf-8")
                with mock.patch.object(claude_code, "ask", side_effect=ask):
                    kind.run(self.conn, CFG, self.job, claude="claude")
                self.assertEqual([(note["pid"], note["pid_started"]) for note in noted], [(support.os.getpid(), started)])


if __name__ == "__main__":
    unittest.main()
