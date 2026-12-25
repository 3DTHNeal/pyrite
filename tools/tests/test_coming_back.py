"""Postings and jobs that come back: one you added that the filters had left out, a prospect whose posting is up again or
that you put back, one whose board moved its closing date, and one dropped for its wording by rules since mended."""
import copy
import unittest
import unittest.mock as mock

from support import CFG, Base, Clock

from pyrite import discover, postings, score, server, sources, store, tracking

TEXT = "firmware embedded c++ python robot hardware"
TITLE = "Principal Firmware Engineer"
SETTINGS = {**copy.deepcopy(CFG), "watch": {"lever": {"acme": "Acme"}}, "workday": {"queries": [], "max_pages": 1}}
HOME, FAR = "Madison, WI", "Denver, CO"
# The same search after a move: Madison is out of its area, and Denver in.
MOVED = {**SETTINGS, "location": {**SETTINGS["location"], "places": [FAR], "local": [], "local_exact": [], "home": "", "accept_remote": False}}
# And with nothing listed that a posting might ask for, so the same one scores less.
FEWER = {**SETTINGS, "scoring": {**SETTINGS["scoring"], "keywords": []}}


class Boards(Base):
    """A board check on boards a test fills. Holds no tests of its own."""

    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.enterContext(mock.patch.dict(sources.FEEDS))

    def posting(self, sid="1", location=HOME, text=TEXT, title=TITLE, board="lever"):
        return sources.Posting(f"{board}:acme", sid, "Acme", title, location, "", f"https://{board}.test/{sid}", text)

    def check(self, *listed, cfg=SETTINGS, board="lever", also=None, **kw):
        """A board check that finds these postings on the board, or fails as an error given in their place does. `also` is
        what other boards list."""
        def feed(found):
            def read(ident, company, **_):
                if isinstance(found, Exception):
                    raise found
                # One of its own that no filter takes, so the board is never read as empty.
                return [*found, sources.Posting("x", "other", "Acme", "Head Gardener", HOME, "", "https://x.test/other", "Roses.")]
            return read
        for name, found in {board: listed[0] if listed and isinstance(listed[0], Exception) else listed, **(also or {})}.items():
            sources.FEEDS[name] = feed(found)
        self.clock.advance()
        stats = discover.run(self.conn, cfg=cfg, **kw)
        self.clock.advance()
        return stats

    def job(self, job_id=1):
        return store.get_job(self.conn, job_id)

    def said(self, kind, job_id=1):
        return [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ? AND job_id = ? ORDER BY id", (kind, job_id))]

    def left_out(self):
        return {row["source_id"]: row["reason"] for row in self.conn.execute("SELECT source_id, reason FROM rejected WHERE source_id != 'other'")}


class AddedAfterItWasLeftOut(Boards):
    """#771: the board is read, the filters leave a posting out, and then you add it."""

    def test_it_is_linked_and_then_closes_with_its_posting(self):
        listed = [self.posting("1", FAR), self.posting("2", "Boise, ID"), self.posting("3", FAR, title="Head Baker")]
        self.check(*listed)
        self.assertEqual(self.left_out(), {"1": "location", "2": "location", "3": "title"})
        # As you'd write it: another spelling of the title, and the town alone.
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", "principal firmware engr", location="Denver")
        self.assertEqual(self.left_out(), {"2": "location", "3": "title"})
        self.check(*listed)
        self.assertEqual((self.job(job)["source_key"], self.job(job)["source_id"]), ("lever:acme", "1"))
        self.assertEqual(self.left_out(), {"2": "location", "3": "title"})
        self.assertEqual(self.check(listed[1])["closed"], 1)
        self.assertTrue(self.job(job)["posting_closed_at"])

    def test_one_added_with_no_town_or_for_another_company_changes_nothing(self):
        self.check(self.posting("1", FAR))
        postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE)
        postings.add_manual_job(self.conn, SETTINGS, "Ternbase", TITLE, location=FAR)
        self.assertEqual(self.left_out(), {"1": "location"})

    def test_a_rescore_never_leaves_it_out(self):
        self.check(self.posting("1", FAR))
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, location=FAR)
        self.check(self.posting("1", FAR))
        self.assertEqual(self.job(job)["source_key"], "lever:acme")
        discover.rescore(self.conn, SETTINGS)
        self.assertEqual((self.job(job)["status"], self.job(job)["left_out"]), ("new", None))


class BackToProspects(Boards):
    """#809: a job that was closed or passed while the settings changed is judged by today's once it's a prospect again."""

    def gone(self, *acts):
        """A prospect near home whose posting came down, and then the search moved to Denver."""
        self.check(self.posting())
        self.assertEqual((self.job()["location_kind"], self.job()["score"]), ("local", self.full(SETTINGS).score))
        for act in acts:
            act()
        self.check()
        self.assertEqual(self.job()["status"], "closed")
        self.check(cfg=MOVED)

    def full(self, cfg):
        return score.evaluate(TITLE, HOME, "", TEXT, cfg, "Acme", added=True)

    def scored_anew(self, status="new"):
        job, now = self.job(), self.full(MOVED)
        self.assertEqual((job["status"], job["left_out"], job["score"], job["location_kind"]), (status, None, now.score, "elsewhere"))
        self.assertNotEqual(now.score, self.full(SETTINGS).score)

    def test_one_its_board_brought_back_follows_the_rules(self):
        self.gone()
        self.check(self.posting(), cfg=MOVED)
        self.assertEqual((self.job()["status"], self.job()["left_out"]), ("passed", "location"))
        self.assertEqual((self.said("new"), self.said("left_out")), ([discover.BACK_UP], ["location"]))
        # And comes back once they take it again.
        self.check(self.posting())
        self.assertEqual((self.job()["status"], self.job()["score"]), ("new", self.full(SETTINGS).score))

    def test_so_does_one_that_came_back_as_a_repost(self):
        self.gone()
        self.check(self.posting("2"), cfg=FEWER)
        self.assertEqual((self.job()["source_id"], self.job()["reposts"]), ("2", 1))
        self.assertEqual((self.job()["status"], self.job()["score"]), ("new", self.full(FEWER).score))

    def test_one_still_taken_has_its_new_score(self):
        self.gone()
        self.check(self.posting(), cfg=FEWER)
        self.assertEqual((self.job()["status"], self.job()["score"]), ("new", self.full(FEWER).score))

    def test_one_you_had_acted_on_stays_with_its_new_score(self):
        self.gone(lambda: self.conn.execute("UPDATE jobs SET notes = 'Asked a friend there'"))
        self.check(self.posting(), cfg=MOVED)
        self.scored_anew()

    def test_a_rescore_scores_the_ones_it_keeps_for_you_too(self):
        self.check(self.posting())
        self.conn.execute("UPDATE jobs SET notes = 'Asked a friend there'")
        self.assertEqual(discover.rescore(self.conn, MOVED)["held"], 1)
        self.scored_anew()
        self.assertEqual(self.job()["track"], self.full(SETTINGS).track)

    def test_undoing_a_pass_keeps_it_with_its_new_score(self):
        self.check(self.posting())
        store.set_status(self.conn, 1, "passed", "Too far")
        self.check(self.posting(), cfg=MOVED)
        server.apply_action(self.conn, 1, {"action": "unpass"}, MOVED)
        self.scored_anew()

    def test_so_does_undo(self):
        self.check(self.posting())
        server.apply_action(self.conn, 1, {"action": "status", "status": "passed"}, SETTINGS)
        with mock.patch.object(discover, "load_config", return_value=MOVED):
            tracking.undo(self.conn, 1)
        self.scored_anew()

    def test_undo_works_with_settings_that_cannot_be_read(self):
        for broken in (store.ConfigError("Line 3 can't be read."), SystemExit("There's no profile/search.toml.")):
            with self.subTest(broken):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                self.check(self.posting())
                had = self.job()["score"]
                server.apply_action(self.conn, 1, {"action": "status", "status": "passed"}, SETTINGS)
                with mock.patch.object(discover, "load_config", side_effect=broken):
                    tracking.undo(self.conn, 1)
                self.assertEqual((self.job()["status"], self.job()["score"]), ("new", had))

    def test_adding_one_your_filters_left_out_keeps_it_with_its_new_score(self):
        self.check(self.posting())
        self.check(self.posting(), cfg=MOVED)
        self.assertEqual(self.job()["left_out"], "location")
        self.assertEqual(postings.add_manual_job(self.conn, MOVED, "Acme", TITLE, url="https://lever.test/1"), 1)
        self.scored_anew()

    def test_one_you_imported_keeps_the_score_it_was_decided_on(self):
        job = self.add(source_key="seed", source_id="s", title=TITLE, location=HOME, description=TEXT, score=12)
        store.set_status(self.conn, job, "passed", "Too far")
        server.apply_action(self.conn, job, {"action": "unpass"}, MOVED)
        self.assertEqual((self.job(job)["status"], self.job(job)["score"]), ("new", 12))


if __name__ == "__main__":
    unittest.main()
