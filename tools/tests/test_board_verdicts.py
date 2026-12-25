"""What Pyrite says of a board is what came of reading it: how many postings that fit couldn't be read (#758), a board that
has gone quiet (#772), and one broken posting that no longer costs the rest (#819). Sources, Companies to watch and the
health report all go by the same verdict (#821)."""
import json
import unittest
import unittest.mock as mock
import urllib.error
from pathlib import Path

from support import CFG, Base, Clock

import test_announce
from pyrite import discover, net, sources, store, tasks, words
from pyrite.sections import companies

DESC = "firmware embedded c++ python robot hardware"
FITS = "Principal Firmware Engineer"
KEY = "greenhouse:acme"


def failure(code):
    return urllib.error.HTTPError("https://x.test", code, "No", None, None)


class Boards(Base):
    """One Greenhouse board, whose list and texts a test sets: a text that's an error is raised."""

    def setUp(self):
        super().setUp()
        self.clock, self.db = Clock(self), Path(self.tmp.name) / "t.db"
        self.cfg = {**CFG, "watch": {"greenhouse": {"acme": "Acme"}, "lever": {}, "ashby": {}, "workday": {}}}
        self.listed, self.texts, self.asked = [], {}, []
        for patcher in (mock.patch.dict(sources.FEEDS, {"greenhouse": self.feed}),
                        mock.patch.object(sources, "greenhouse_detail", side_effect=self.detail)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def feed(self, board, company):
        if isinstance(self.listed, Exception):
            raise self.listed
        return list(self.listed)

    def detail(self, board, company, source_id):
        self.asked.append(source_id)
        answer = self.texts.get(source_id, "")
        if isinstance(answer, Exception):
            raise answer
        return self.post(source_id, desc=answer or f"{DESC} team {source_id}")

    def post(self, sid, title="", desc="", **more):
        return sources.Posting(KEY, str(sid), "Acme", title or f"{FITS} {sid}", "Madison, WI", "", f"https://x.test/{sid}", desc, **more)

    def check(self, days=1):
        self.clock.advance(days * 86400)
        return discover.run(conn=self.conn, cfg=self.cfg)

    def row(self, key=KEY):
        return next(row for row in discover.watched_status(self.conn, self.cfg, demo=False) if row["source_key"] == key)


class Unread(Boards):
    def test_a_board_none_of_whose_texts_can_be_read_is_failing_with_the_count(self):
        self.listed = [self.post(n) for n in range(30)]
        self.texts = {str(n): failure(403) for n in range(30)}
        stats = self.check()
        row = self.row()
        self.assertEqual((row["state"], row["state_said"]), ("failing", "Failing"))
        self.assertIn("30 of 30 postings that fit by title and place couldn't be read", row["last_error"])
        self.assertIn("403", row["last_error"])
        self.assertIn(f"{FITS} 0", row["about"])
        self.assertIn("and 20 more", row["about"])
        self.assertEqual((stats["failed"], stats["new"], row["last_ok"]), (1, 0, None))
        # Said as it is, not as a board that refused its list or isn't there.
        self.assertEqual(discover.error_words(row["last_error"]), row["last_error"])
        self.assertIn("Acme: 30 of 30 postings that fit", words.discover(stats, []))
        # None is recorded as left out, so each is asked for again.
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 0)
        self.texts = {}
        self.assertEqual(self.check()["new"], 30)
        self.assertEqual((self.row()["state"], self.row()["about"], self.row()["last_error"]), ("working", "", ""))

    def test_a_board_some_of_whose_texts_can_be_read_is_working_and_names_the_rest(self):
        self.listed = [self.post(n) for n in range(4)]
        self.texts = {"1": failure(429), "3": failure(500)}
        stats = self.check()
        row = self.row()
        self.assertEqual((row["state"], row["state_said"], row["last_error"], stats["failed"], stats["new"]), ("working", "Working", "", 0, 2))
        for said in ("2 of 4 postings that fit", f"{FITS} 1; {FITS} 3", "500", "next board check tries again"):
            self.assertIn(said, row["about"])
        self.assertTrue(row["last_ok"])
        self.assertIn("Acme: 2 of 4 postings that fit", words.discover(stats, []))

    def test_the_time_limit_cutting_some_says_so(self):
        now = 0.0

        def detail(*args):
            nonlocal now
            now += 60 * 30
            return self.detail(*args)
        self.listed = [self.post(n) for n in range(5)]
        with mock.patch.object(net, "clock", lambda: now), mock.patch.object(sources, "greenhouse_detail", side_effect=detail):
            self.check()
        row = self.row()
        self.assertEqual((row["state"], self.asked), ("working", ["0", "1"]))
        self.assertIn("3 of 5 postings that fit", row["about"])
        self.assertIn("time limit", row["about"])

    def test_one_that_came_down_between_the_two_calls_is_quiet(self):
        for gone in (failure(404), failure(410), ValueError("Oracle's answer had no posting in it")):
            with self.subTest(gone=gone):
                self.listed = [self.post(1)]
                self.texts = {"1": gone}
                self.assertEqual(self.check()["failed"], 0)
                self.assertEqual((self.row()["state"], self.row()["about"]), ("working", ""))
        # Two at once are no coincidence.
        self.listed, self.texts = [self.post(1), self.post(2)], {"1": failure(404), "2": failure(404)}
        self.check()
        self.assertEqual(self.row()["state"], "failing")

    def test_a_board_whose_texts_fail_still_closes_what_came_down_and_keeps_what_is_up(self):
        self.listed = [self.post(1), self.post(2)]
        self.check()
        good = self.row()["last_ok"]
        self.listed, self.texts = [self.post(1), self.post(3)], {"3": failure(403)}
        self.check()
        up = {row["source_id"]: row["posting_closed_at"] is None for row in self.conn.execute("SELECT * FROM jobs")}
        self.assertEqual(up, {"1": True, "2": False})
        self.assertEqual((self.row()["state"], self.row()["last_ok"]), ("failing", good))
        # A board that then can't be read at all says only that.
        self.listed = failure(503)
        self.check()
        self.assertEqual((self.row()["state"], self.row()["about"]), ("failing", ""))

    def test_workday_says_the_same(self):
        self.cfg = {**self.cfg, "watch": {"workday": {"contoso": {"name": "Contoso", "wd": "wd1", "site": "Ext"}}}}
        hits = {f"/job/{n}": {"title": FITS, "locationsText": "Madison, WI"} for n in range(20)}
        taken_down = failure(403)
        taken_down.read = lambda *_: json.dumps({"errorCode": sources.WORKDAY_TAKEN_DOWN}).encode()
        for broken, state in ({path: failure(429) for path in hits}, "failing"), ({"/job/3": taken_down}, "working"):
            def detail(spec, company, path, broken=broken):
                if path in broken:
                    raise broken[path]
                return sources.Posting("workday:contoso", path, company, FITS, "Madison, WI", "", "", f"{DESC} {path}")
            with self.subTest(state=state), mock.patch.object(sources, "workday_search", return_value=hits), \
                    mock.patch.object(sources, "workday_near", return_value=({}, True)), \
                    mock.patch.object(sources, "workday_detail", side_effect=detail):
                self.check()
                row = self.row("workday:contoso")
                self.assertEqual(row["state"], state)
                self.assertEqual("20 of 20" in row["last_error"], state == "failing")
                self.assertEqual(bool(row["about"]), state == "failing")

    def test_the_board_checks_summary_says_it(self):
        self.listed = [self.post(n) for n in range(3)]
        self.texts = {"1": failure(403)}
        task = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at) VALUES (?, ?, ?)", (tasks.SWEEP, store.now(), store.now())).lastrowid
        with mock.patch.object(tasks.mail, "check", return_value={}), mock.patch.object(tasks.mail, "summary", return_value=""), \
                mock.patch.object(tasks, "notices"):
            said = tasks._sweep(self.conn, self.cfg, task)
        self.assertIn("Acme: 1 of 3 postings that fit by title and place couldn't be read.", said)
        self.assertIn(f"Not read: {FITS} 1.", said)

        # As Sources and Companies to watch have it.
        with mock.patch.object(store, "DB_PATH", self.db):
            board = companies._companies_view(self.cfg)["boards"][0]
        self.assertEqual((board["status"]["state"], board["status"]["about"]), ("working", self.row()["about"]))


class OnSources(test_announce.InTheBrowser):
    def rows(self, **boards):
        """The Sources tab's rows, by company, with source_status holding each of `boards`."""
        self.cfg = {**CFG, "watch": {"greenhouse": {name: name.title() for name in boards}}}
        self.conn.execute("DELETE FROM source_status")
        for name, row in boards.items():
            row = {"source_key": f"greenhouse:{name}", "company": name.title(), "last_run": store.now(), "last_ok": store.now(), "last_error": "", **row}
            self.conn.execute(f"INSERT INTO source_status ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#sources tbody tr")
            return page.evaluate("() => [...document.querySelectorAll('#sources tbody tr')].map((tr) => [...tr.children].map((c) => c.innerText.trim()))")
        return {row[1]: row for row in self.browse(look, "#sources")}

    def test_a_board_whose_texts_cant_be_read_says_how_many_and_which(self):
        some = {"count": 1, "of": 3, "late": 0, "why": "The board answered 500 when asked for the text.", "titles": ["Controls Lead <b>"]}
        every = {**some, "count": 3}
        rows = self.rows(acme={"last_count": 9, "missed": json.dumps(some)}, stark={"last_count": 9, "missed": json.dumps(every), "last_error": words.missed(every, names=0)},
                         initech={"last_count": 0, "last_error": "HTTPError: HTTP Error 403: Forbidden"})
        self.assertEqual({name: row[0] for name, row in rows.items()}, {"Acme": "Working", "Stark": "Failing", "Initech": "Failing"})
        self.assertIn("1 of 3 postings that fit by title and place couldn't be read", rows["Acme"][2])
        self.assertIn("3 of 3 postings that fit by title and place couldn't be read", rows["Stark"][2])
        self.assertIn("Not read: Controls Lead <b>", rows["Stark"][2])
        # Its name under Companies to watch isn't at fault, as it may be for a board that refuses its list.
        self.assertEqual({name: "Companies to watch" in row[2] for name, row in rows.items()}, {"Acme": False, "Stark": False, "Initech": True})


if __name__ == "__main__":
    unittest.main()
