"""Postings and jobs that come back: one you added that the filters had left out, a prospect whose posting is up again or
that you put back, one whose board moved its closing date, and one dropped for its wording by rules since mended."""
import copy
import json
import re
import unittest
import unittest.mock as mock
from contextlib import closing

from support import CFG, Base, ClaudeRun, Clock, OnThePage, page_code

from pyrite import discover, mail, postings, score, server, sources, store, tasks, tracking, words
from pyrite.sections import roles, where

TEXT = "firmware embedded c++ python robot hardware"
TITLE = "Principal Firmware Engineer"
SETTINGS = {**copy.deepcopy(CFG), "watch": {"lever": {"acme": "Acme"}}, "workday": {"queries": [], "max_pages": 1}}
HOME, FAR, REMOTE = "Madison, WI", "Denver, CO", "Remote - US"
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


DAY = 24 * 3600


class OnTwoBoards(Boards):
    """#911: a listing on a board that can't be read is up for as long as a sent job's posting may be down, and no longer."""
    CFG = {**SETTINGS, "watch": {"lever": {"acme": "Acme"}, "ashby": {"acme": "Acme"}}}
    DOWN = TimeoutError("timed out")

    def both(self, lever, ashby, cfg=None):
        return self.check(*lever, cfg=cfg or self.CFG, also={"ashby": ashby})

    def on_both(self, status="applied"):
        self.both([self.posting()], [self.posting("9", REMOTE, board="ashby")])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM listings WHERE job_id = 1").fetchone()[0], 2)
        store.set_status(self.conn, 1, status)

    def after(self, days, lever=(), ashby=DOWN, cfg=None):
        self.clock.advance(days * DAY)
        self.both(lever, ashby, cfg)
        return bool(self.job()["posting_closed_at"])

    def test_one_you_sent_comes_down_once_the_other_was_not_seen_for_that_long(self):
        self.on_both()
        self.assertFalse(self.after(1))
        self.assertFalse(self.after(12))
        self.assertTrue(self.after(2))
        self.assertEqual(self.job()["status"], "applied")  # Ghosting counts its days from here.
        # And it's up again once the other can be read and still lists it, as no repost.
        self.assertFalse(self.after(1, ashby=[self.posting("9", REMOTE, board="ashby")]))
        self.assertEqual(self.job()["reposts"], 0)

    def test_the_setting_says_how_long_and_turned_off_it_is_the_usual(self):
        for days, wait in ((3, 3), (0, 14)):
            with self.subTest(days):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status; DELETE FROM rejected")
                cfg = {**self.CFG, "run": {**self.CFG["run"], "ghost_after_down_days": days}}
                self.on_both()
                self.assertFalse(self.after(wait - 1, cfg=cfg))
                self.assertTrue(self.after(2, cfg=cfg))

    def test_a_board_read_today_that_lists_it_is_up(self):
        self.on_both()
        self.assertFalse(self.after(30, ashby=[self.posting("9", REMOTE, board="ashby")]))

    def test_one_read_today_that_leaves_out_what_it_lists_says_nothing_of_it(self):
        """As a Workday search does, and a board read short: only what it says is gone is gone."""
        class Short(list):
            complete = False
        self.on_both()
        other = Short([self.posting("8", FAR, title="Head Baker", board="ashby")])
        with mock.patch.object(discover, "_read_feed", side_effect=lambda kind, *_: other if kind == "ashby" else
                               [self.posting("7", FAR, title="Head Baker")]):
            self.clock.advance(30 * DAY)
            discover.run(self.conn, cfg=self.CFG)
        self.assertIsNone(self.job()["posting_closed_at"])

    def test_a_board_you_stopped_watching_goes_the_same_way(self):
        self.on_both()
        lever = {**self.CFG, "watch": {"lever": {"acme": "Acme"}}}
        self.assertFalse(self.after(1, [self.posting()], cfg=lever))
        self.assertTrue(self.after(20, cfg=lever))

    def test_a_prospect_does_not_follow_a_listing_not_seen_for_that_long(self):
        up = [self.posting("1", REMOTE)]
        self.both(up, [self.posting("9", HOME, board="ashby")])
        self.after(13, up)
        self.assertEqual(self.job()["location"], HOME)
        self.after(3, up)
        self.assertEqual((self.job()["location"], self.job()["posting_closed_at"]), (REMOTE, None))
        # A rescore reads the listings the same way.
        self.assertEqual(discover.rescore_due(self.conn, self.CFG)["changed"], 0)
        discover.rescore(self.conn, self.CFG)
        self.assertEqual(self.job()["location"], REMOTE)

    def test_one_whose_own_link_answers_is_up(self):
        self.on_both("shortlisted")
        with mock.patch.object(discover.link, "answer", return_value=discover.link.UP):
            for days in (10, 10):
                self.assertFalse(self.after(days))
        self.assertEqual(self.job()["status"], "shortlisted")


class Previews(Boards):
    """#911: Profile's previews judge a job by its best listing, as a rescore does."""

    def test_they_say_what_a_rescore_would_do(self):
        self.check(self.posting("1", HOME), self.posting("2", REMOTE))
        self.assertEqual(self.job()["location"], HOME)
        path = store.DB_PATH.parent / "previews.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.addCleanup(path.unlink, missing_ok=True)
        remote_only = {**SETTINGS, "location": {**MOVED["location"], "accept_remote": True}}
        self.conn.commit()
        with closing(store.sqlite3.connect(path)) as kept:
            self.conn.backup(kept)
        with mock.patch.object(store, "DB_PATH", path):
            found = roles._prospects(SETTINGS, remote_only, True)
            self.assertEqual((found["total"], found["kept"], found["dropped"]), (1, 1, []), found)
            self.assertEqual([job["after"] for job in found["moved"]], [score.evaluate(TITLE, REMOTE, "", TEXT, remote_only, "Acme").score])
            places = where._place_prospects(SETTINGS, remote_only)
        self.assertEqual((places["now"]["local"], places["after"]["remote"], places["after"]["out"]), (1, 1, 0))
        self.assertEqual([(move["location"], move["now"], move["after"]) for move in places["moves"]], [(REMOTE, "local", "remote")])
        done = discover.rescore(self.conn, remote_only)
        self.assertEqual((done["kept"], done["dropped"], self.job()["location"]), (1, 0, REMOTE))


class WhatARescoreSays(Boards):
    """#911 and #906: a board check says how many scores moved, nothing when none did, and when it had to put them off."""

    def test_only_scores_that_moved_are_counted(self):
        self.check(self.posting("1"), self.posting("2", title="Staff Controls Engineer", text="plc ladder controls, another team"))
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.VERSION - 1))
        self.conn.execute("UPDATE jobs SET score = score - 5 WHERE id = 1")
        done = discover.rescore_if_outdated(self.conn, SETTINGS)
        self.assertEqual((done["kept"], done["moved"]), (2, 1))
        self.assertEqual(discover.rescore_summary(done), "Scoring changed in this version, so 1 prospect got new scores.")
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.VERSION - 1))
        done = discover.rescore_if_outdated(self.conn, SETTINGS)
        self.assertEqual((done["kept"], done["moved"], discover.rescore_summary({**done, "backup": "a.db"})), (2, 0, ""))

    def test_with_none_moved_it_still_says_what_was_left_out_and_why(self):
        said = discover.rescore_summary({"kept": 3, "moved": 0, "dropped": 1, "held": 1, "back": 0, "settings": True, "removed": ["Acme: Lead (location)"]})
        self.assertEqual(said, "Your search settings changed since the prospects were scored. Left out 1 prospect that no longer pass: "
                               "Acme: Lead (location). Kept 1 prospect you've acted on that no longer pass.")

    PUT_OFF = ("Your prospects keep their old scores for now: the database couldn't be copied before scoring them again (No space left on "
               "device). The next board check tries again.")

    def test_one_put_off_for_want_of_a_copy_says_so(self):
        self.check(self.posting())
        with mock.patch.object(discover, "copy_first", side_effect=OSError(28, "No space left on device", "pyrite.db")):
            stats = self.check(self.posting(), cfg=MOVED)
        self.assertNotIn("rescored", stats)
        self.assertEqual((stats["rescore_put_off"], self.job()["status"]), (self.PUT_OFF, "new"))
        self.assertIn(self.PUT_OFF, words.discover(stats, []))
        with mock.patch.object(discover, "run", return_value=stats), mock.patch.object(mail, "check", return_value={}), \
                mock.patch.object(mail, "summary", return_value="No mail."):
            self.assertIn(self.PUT_OFF, tasks._sweep(self.conn, SETTINGS, tasks.begin(self.conn, tasks.SWEEP, here=True)))
        # And once there's room, the next check does it.
        stats = self.check(self.posting(), cfg=MOVED)
        self.assertNotIn("rescore_put_off", stats)
        self.assertEqual((stats["rescored"]["dropped"], self.job()["left_out"]), (1, "location"))


class ThePageSays(OnThePage, ClaudeRun):
    def swept(self, **stats):
        """The line about the latest board check, with these in its stats."""
        self.conn.execute("DELETE FROM runs")
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                          (store.now(), store.now(), json.dumps({"partial": False, "sources": 1, "postings": 9, "new": 0, **stats})))
        return self.on_page(lambda page, _: page.inner_text("#sweep"))

    def test_the_line_about_a_check_counts_the_scores_that_moved(self):
        rescored = {"kept": 40, "dropped": 0, "held": 0, "back": 0, "removed": []}
        for said, there in (({**rescored, "moved": 2}, "so 2 prospects got new scores."), (rescored, "so 40 prospects got new scores."),
                            ({**rescored, "moved": 0}, ""),
                            ({**rescored, "moved": 0, "dropped": 1, "removed": ["Acme: Lead (location)"]}, "1 that no longer pass was left out: Acme: Lead")):
            with self.subTest(said):
                line = self.swept(rescored=said)
                self.assertIn(there, line)
                self.assertEqual("coring changed" in line, bool(there))

    def test_a_rescore_put_off_is_said_there_too(self):
        self.assertIn(WhatARescoreSays.PUT_OFF, self.swept(rescore_put_off=WhatARescoreSays.PUT_OFF))

    def test_rescore_now_says_a_prospect_is_left_out_not_dropped(self):
        self.add(source_id="prospect", title=TITLE, location=REMOTE, description=TEXT)

        def look(page, _):
            page.evaluate("() => { const box = document.createElement('div'); box.id = 'asked'; box.append(profileRescore()); document.body.append(box); }")
            page.wait_for_selector("#asked .callout")
            return page.inner_text("#asked")
        self.assertRegex(self.on_page(look, cfg={**CFG, "location": {**CFG["location"], "accept_remote": False}}), r"1 would be left out\.")
        self.assertEqual(re.findall(r"(?i)would be dropped|rescore drops|settings now would drop", page_code()), [])


if __name__ == "__main__":
    unittest.main()
