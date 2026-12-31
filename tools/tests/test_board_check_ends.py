"""A board check ends by itself, whatever a board or a mail server does, and holds the database only while it writes
(#820, #822)."""
import socket
import sqlite3
import threading
import unittest
import unittest.mock as mock
from contextlib import closing, suppress
from pathlib import Path

from support import BY_TITLE as CFG
from support import Base

from pyrite import discover, inbox, nearby, net, sources, store, tasks

DESC = "firmware embedded c++ python robot hardware"


def posting(board, sid="1", title="Principal Firmware Engineer"):
    return sources.Posting(board, sid, "Acme", title, "Madison, WI", "", "https://x.test/1", f"{DESC} team {sid}")


class GivesUp(Base):
    def setUp(self):
        super().setUp()
        self.now = 0.0
        self.release, self.saved = threading.Event(), threading.Event()
        self.addCleanup(self.release.set)
        for patcher in (mock.patch.object(net, "clock", lambda: self.now), mock.patch.dict(sources.FEEDS)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cfg = {**CFG, "watch": {"greenhouse": {"acme": "Acme"}, "lever": {"hangs": "Hangs"}, "ashby": {}, "workday": {}}}

    def test_a_board_that_hangs_is_recorded_as_not_reached_and_the_check_ends(self):
        def hangs(board, company):
            self.saved.wait(30)
            self.now = 45 * 60 + discover.MARGIN_MINUTES * 60 + 1
            self.release.wait(60)
            return [posting("lever:hangs", "9")]

        def save(conn, result, *args):
            real(conn, result, *args)
            self.saved.set()
        real = discover._save_result
        sources.FEEDS["greenhouse"] = lambda board, company: [posting("greenhouse:acme")]
        sources.FEEDS["lever"] = hangs
        with mock.patch.object(discover, "_save_result", save):
            stats = discover.run(conn=self.conn, cfg=self.cfg)
        self.assertEqual((stats["new"], stats["failed"]), (1, 1))
        said = {row["source_key"]: row["last_error"] for row in self.conn.execute("SELECT * FROM source_status")}
        self.assertEqual(said, {"greenhouse:acme": "", "lever:hangs": discover.NOT_REACHED})
        self.assertTrue(self.conn.execute("SELECT finished_at FROM runs").fetchone()[0])
        self.assertIsNone(tasks.going(self.conn))
        # What it was waiting on can't keep the process from ending either.
        self.assertTrue(all(thread.daemon for thread in threading.enumerate() if thread is not threading.main_thread()))

    def test_its_limit_and_margin_come_before_it_counts_as_silent(self):
        self.assertLess(45 + discover.MARGIN_MINUTES, tasks.STALE_MINUTES[tasks.SWEEP])
        self.assertLess(net.WITHIN, discover.MARGIN_MINUTES * 60)

    def test_a_mail_server_that_trickles_is_given_up_on(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(theirs.close)

        def serve():
            with suppress(OSError):
                theirs.sendall(b"* OK ready")
                for _ in range(5000):
                    self.now += 30
                    theirs.sendall(b"x")
                    self.release.wait(0.002)
        ours.settimeout(20)
        with mock.patch.object(inbox.imaplib.IMAP4_SSL, "_create_socket", return_value=ours):
            threading.Thread(target=serve, daemon=True).start()
            with self.assertRaises(net.TooSlow):
                inbox.open_client(inbox.Credentials("u", "p"))
        self.assertLess(self.now, 5000 * 30)


class HoldsTheDatabaseOnlyToWrite(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(sources.FEEDS, {"greenhouse": lambda board, company: [
            posting("greenhouse:acme"), posting("greenhouse:acme", "2", "Staff Embedded Engineer")]})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = {**CFG, "location": {**CFG["location"], "home": "Testville, WI", "radius_miles": 20},
                    "watch": {"greenhouse": {"acme": "Acme"}, "lever": {}, "ashby": {}, "workday": {}}}
        discover.run(conn=self.conn, cfg=self.cfg)
        self.conn.execute("DELETE FROM runs")
        self.conn.commit()

    def writes(self):
        """Another process writing now, which waits for nothing."""
        self.assertFalse(self.conn.in_transaction)
        with closing(sqlite3.connect(Path(self.tmp.name) / "t.db", timeout=0)) as other:
            other.execute("UPDATE source_status SET last_count = last_count")
            other.commit()
        self.looked += 1

    def watched(self, act):
        """`act`, with another process writing each time a list is asked for and each time a prospect is judged before
        the last write."""
        self.looked, fetched = 0, []
        real = discover.judge

        def judge(conn, row, cfg):
            self.writes()
            return real(conn, row, cfg)

        def fetch(kind="place"):
            fetched.append(kind)
            self.writes()
            raise nearby.Unavailable("no route")
        with mock.patch.object(nearby, "fetch", fetch), mock.patch.object(nearby, "have", return_value=False), \
                mock.patch.object(discover, "judge", judge):
            act()
        self.assertGreater(self.looked, len(fetched))
        return fetched

    def test_a_board_check_downloads_once_and_before_it_writes(self):
        store.set_meta(self.conn, store.SCORING_VERSION, "1")
        self.conn.commit()
        self.assertEqual(self.watched(lambda: discover.run(conn=self.conn, cfg=self.cfg)), ["place"])

    def test_rescore_now_does_too(self):
        self.assertEqual(self.watched(lambda: discover.rescore(self.conn, self.cfg)), ["place"])

    def test_a_job_you_changed_while_it_judged_is_left_as_you_put_it(self):
        job = self.conn.execute("SELECT id FROM jobs WHERE source_id = '1'").fetchone()[0]
        real = discover.judge

        def judge(conn, row, cfg):
            with closing(sqlite3.connect(Path(self.tmp.name) / "t.db", timeout=0)) as other:
                other.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (job,))
                other.commit()
            return real(conn, row, cfg)
        elsewhere = {**self.cfg, "track": [{**track, "title": ["gardener"], "titles": []} for track in self.cfg["track"]]}
        with mock.patch.object(discover, "judge", judge):
            done = discover.rescore(self.conn, elsewhere)
        self.assertEqual(done["dropped"], 1)  # The other.
        self.assertEqual(store.get_job(self.conn, job)["status"], "shortlisted")


if __name__ == "__main__":
    unittest.main()
