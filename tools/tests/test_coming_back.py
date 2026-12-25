"""Postings and jobs that come back: one you added that the filters had left out, a prospect whose posting is up again or
that you put back, one whose board moved its closing date, and one dropped for its wording by rules since mended."""
import copy
import unittest
import unittest.mock as mock

from support import CFG, Base, Clock

from pyrite import discover, postings, sources, store

TEXT = "firmware embedded c++ python robot hardware"
TITLE = "Principal Firmware Engineer"
SETTINGS = {**copy.deepcopy(CFG), "watch": {"lever": {"acme": "Acme"}}, "workday": {"queries": [], "max_pages": 1}}
HOME, FAR = "Madison, WI", "Denver, CO"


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


if __name__ == "__main__":
    unittest.main()
