"""Postings and jobs that come back: one you added that the filters had left out, a prospect whose posting is up again or
that you put back, one whose board moved its closing date, and one dropped for its wording by rules since mended."""
import copy
import dataclasses
import json
import re
import tempfile
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from support import BY_TITLE as CFG
from support import Base, ClaudeRun, Clock, OnThePage, page_code

from pyrite import discover, mail, nearby, pagestate, pipeline, postings, score, server, signals, sources, store, tasks, tracking, words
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


class AtItsOwnLink(Boards):
    """A job you added at the link a board lists is that posting, whatever you called it and whatever has come of it."""

    def added(self, title=TITLE, status="new", company="Acme", sid="1", applied=None):
        job = postings.add_manual_job(self.conn, SETTINGS, company, title, url=f"https://lever.test/{sid}/?utm_source=mail", location=HOME, anyway=True)
        if status != "new":
            store.set_status(self.conn, job, status, "")
        self.conn.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", (applied, job))
        self.conn.commit()
        return job

    def test_it_is_the_same_posting_in_any_state_and_under_any_title(self):
        for status, applied in (("passed", None), ("rejected", "2026-12-01"), ("withdrawn", "2026-12-01"), ("closed", None), ("applied", "2026-12-01"),
                                ("ready", None), ("new", None)):
            for title, company in ((TITLE, "Acme"), ("Firmware Engineer (Meters team)", "Acme"), (TITLE, "Acme Robotics of Madison")):
                with self.subTest(status=status, title=title, company=company):
                    self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                    job = self.added(title, status, company, applied=applied)
                    for _ in range(2):
                        self.assertEqual(self.check(self.posting())["new"], 0)
                        row = self.job(job)
                        self.assertEqual((row["source_key"], row["source_id"], row["status"], row["title"], row["company"], row["left_out"]),
                                         ("lever:acme", "1", status, title, company, None))
                    self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)

    def test_another_link_with_that_title_is_another_opening(self):
        self.added(status="passed")
        self.assertEqual(self.check(self.posting("2"))["new"], 1)

    def test_one_page_for_several_of_its_postings_is_only_the_one_with_your_title(self):
        page = [dataclasses.replace(self.posting(sid, title=title, text=f"{TEXT} {title}"), url="https://lever.test/1")
                for sid, title in (("1", "Staff Embedded Engineer"), ("2", TITLE), ("3", "Senior Controls Engineer"))]
        job = self.added(status="passed")
        self.assertEqual(self.check(*page)["new"], 2)
        self.assertEqual((self.job(job)["source_id"], self.job(job)["status"]), ("2", "passed"))

    def at_one_page(self, *titles, page="https://acme.test/careers"):
        return [dataclasses.replace(self.posting(f"p{number}", title=title, text=f"{TEXT} {title}"), url=page) for number, title in enumerate(titles)]

    def add_at(self, link, status):
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", "Firmware Test Lead", url=link, location=HOME, anyway=True)
        if status == "applied":
            tracking.record_applied(self.conn, job, date.today().isoformat(), "", 7)
        else:
            store.set_status(self.conn, job, status, "")
        self.conn.commit()
        return job

    def test_an_opening_that_comes_up_later_at_a_page_of_them_all_is_new(self):
        job, later = self.add_at("https://acme.test/careers", "passed"), ("Staff Embedded Engineer", "Senior Controls Engineer", "Principal Firmware Engineer")
        self.assertEqual(self.check(*self.at_one_page(*later[:2]))["new"], 2)
        self.assertEqual(self.check(*self.at_one_page(*later))["new"], 1)
        self.assertEqual((self.job(job)["source_key"], self.job(job)["status"]), ("manual", "passed"))

    def test_the_only_opening_there_under_another_title_isnt_the_one_you_sent(self):
        job = self.add_at("https://acme.test/careers", "applied")
        self.assertEqual(self.check(*self.at_one_page("Staff Embedded Engineer"))["new"], 1)
        self.assertEqual(self.said("linked", job), [])
        self.assertEqual(self.check()["new"], 0)
        self.assertIsNone(self.job(job)["posting_closed_at"])

    def test_a_link_with_the_postings_title_in_place_of_its_id_is_its_own(self):
        for link in ("https://acme.recruitee.test/o/staff-embedded-engineer", "https://careers.acme.test/jobs/99-staff_embedded_engineer"):
            with self.subTest(link):
                self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                job = self.add_at(link, "passed")
                self.assertEqual(self.check(*self.at_one_page("Staff Embedded Engineer", page=link))["new"], 0)
                self.assertEqual((self.job(job)["source_id"], self.job(job)["status"]), ("p0", "passed"))

    def test_a_workday_link_ends_in_its_id(self):
        path = "/job/Madison/Staff-Engineer_R-1234"
        for url, its_own in ((f"https://acme.wd1.myworkdayjobs.test/en-US/External{path}", True), ("https://acme.wd1.myworkdayjobs.test/External", False)):
            self.assertEqual(discover._its_own_link(dataclasses.replace(self.posting(path, title="Buyer"), url=url)), its_own)

    def test_so_is_one_the_filters_left_out_before_you_added_it_under_another_title(self):
        self.check(self.posting("abc-1", FAR))
        self.assertEqual(self.left_out(), {"abc-1": "location"})
        job = self.added("Firmware Engineer (Meters team)", "passed", sid="abc-1")
        self.assertEqual(self.check(self.posting("abc-1", FAR))["new"], 0)
        self.assertEqual((self.job(job)["source_id"], self.left_out()), ("abc-1", {}))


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

    def test_one_added_for_another_company_changes_nothing(self):
        self.check(self.posting("1", FAR))
        postings.add_manual_job(self.conn, SETTINGS, "Ternbase", TITLE)
        postings.add_manual_job(self.conn, SETTINGS, "Ternbase", TITLE, location=FAR, anyway=True)
        self.assertEqual(self.left_out(), {"1": "location"})

    def linked(self, job):
        return self.job(job)["source_key"], self.job(job)["source_id"]

    def test_one_added_with_no_place_is_linked_when_only_one_listing_fits(self):
        for place in (FAR, "Lyon, France"):  # A place that names no town Pyrite knows is no less the only one.
            with self.subTest(place):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected")
                listed = [self.posting("1", place, text="Bake bread."), self.posting("3", FAR, title="Head Baker")]
                self.check(*listed)
                self.assertIn("1", self.left_out())
                job = postings.add_manual_job(self.conn, SETTINGS, "Acme", "principal firmware engr")
                self.check(*listed)
                self.assertEqual((self.linked(job), self.job(job)["location"]), (("lever:acme", "1"), place))
                self.assertEqual(self.check(listed[1])["closed"], 1)

    def test_a_link_to_another_posting_on_the_board_isnt_this_one(self):
        for link, linked in (("https://lever.test/999", "manual"), ("https://acme.example/careers", "lever:acme")):
            for read_first in (True, False):
                with self.subTest(link=link, read_first=read_first):
                    self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected")
                    if read_first:
                        self.check(self.posting("1", FAR))
                    job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, url=link)
                    self.check(self.posting("1", FAR))
                    self.assertEqual(self.linked(job)[0], linked)

    def test_nor_need_the_board_have_been_read_before(self):
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE)
        self.check(self.posting("1", FAR))
        self.assertEqual(self.linked(job), ("lever:acme", "1"))

    def test_with_two_that_fit_it_waits_for_the_place(self):
        listed = [self.posting("1", FAR), self.posting("2", "Boise, ID")]
        for read_first in (True, False):
            with self.subTest(read_first=read_first):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected")
                if read_first:
                    self.check(*listed)
                job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE)
                self.check(*listed)
                self.assertEqual(self.linked(job)[0], "manual")
                self.assertEqual(self.left_out(), {"1": "location", "2": "location"})
                tracking.edit(self.conn, job, {"location": "Boise"}, SETTINGS)
                self.check(*listed)
                self.assertEqual(self.linked(job), ("lever:acme", "2"))

    def test_one_on_another_board_or_already_a_job_counts_too(self):
        cfg = {**SETTINGS, "watch": {"lever": {"acme": "Acme"}, "ashby": {"acme": "Acme"}}}
        for other in (self.posting("9", "Boise, ID", board="ashby"), self.posting("9", board="ashby", text="Another team's text.")):
            with self.subTest(other.location):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected")
                self.check(self.posting("1", FAR), cfg=cfg, also={"ashby": [other]})
                job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, anyway=True)
                self.check(self.posting("1", FAR), cfg=cfg, also={"ashby": [other]})
                self.assertEqual(self.linked(job)[0], "manual")

    def test_its_link_says_which_of_two_it_is(self):
        listed = [self.posting("11", FAR), self.posting("2", "Boise, ID"), self.posting("1", "Boise, ID")]
        for place in ("", "Boise"):
            with self.subTest(place):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM rejected")
                self.check(*listed)
                job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, url="https://lever.test/1?utm_source=mail", location=place)
                self.check(*listed)
                self.assertEqual(self.linked(job), ("lever:acme", "1"))
                self.assertIn("11", self.left_out())

    def test_one_added_with_a_place_is_never_linked_to_another(self):
        self.check(self.posting("1", FAR))
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, location="Boise, ID")
        self.check(self.posting("1", FAR))
        self.assertEqual((self.linked(job)[0], self.left_out()), ("manual", {"1": "location"}))

    def test_the_form_says_what_the_place_is_for(self):
        page = (Path(server.STATIC) / "index.html").read_text(encoding="utf-8")
        form = page[page.index('id="add-form"'):page.index('id="add-save"')]
        self.assertIn("lists that title in more than one place", form)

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
        """Whether its posting is down after a check a day for so many days."""
        for _ in range(days):
            self.clock.advance(DAY)
            self.both(lever, ashby, cfg)
        return bool(self.job()["posting_closed_at"])

    def test_three_weeks_with_no_checks_and_then_one_failed_read_mark_nothing(self):
        self.on_both()
        self.clock.advance(21 * DAY)
        self.assertFalse(self.after(1))
        # Counted from the first check that couldn't read it.
        self.assertFalse(self.after(13))
        self.assertTrue(self.after(2))

    def test_nor_does_one_failed_read_after_reads_that_said_nothing_of_it(self):
        class Short(list):
            complete = False
        self.on_both()
        other = Short([self.posting("8", FAR, title="Head Baker", board="ashby")])
        with mock.patch.object(discover, "_read_feed", side_effect=lambda kind, *_: other if kind == "ashby" else
                               [self.posting("7", FAR, title="Head Baker")]):
            for _ in range(20):
                self.clock.advance(DAY)
                discover.run(self.conn, cfg=self.CFG)
        self.assertFalse(self.after(1))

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
        self.assertEqual(words.rescored(done), "Scoring changed in this version, so 1 prospect got new scores.")
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.VERSION - 1))
        done = discover.rescore_if_outdated(self.conn, SETTINGS)
        self.assertEqual((done["kept"], done["moved"], words.rescored({**done, "backup": "a.db"})), (2, 0, ""))

    def test_with_none_moved_it_still_says_what_was_left_out_and_why(self):
        said = words.rescored({"kept": 3, "moved": 0, "dropped": 1, "held": 1, "back": 0, "settings": True, "removed": ["Acme: Lead (location)"]})
        self.assertEqual(said, "Your search settings changed since the prospects were scored. Left out 1 prospect that no longer passes: "
                               "Acme: Lead (location). Kept 1 prospect you've acted on that no longer passes.")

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


    def full_disk(self):
        return mock.patch.object(discover, "copy_first", side_effect=OSError(28, "No space left on device", "pyrite.db"))

    def test_while_it_is_put_off_nothing_that_came_back_is_scored_or_left_out(self):
        self.check(self.posting())
        had = self.job()["score"]
        self.check()
        self.assertEqual(self.job()["status"], "closed")
        for settings in (MOVED, FEWER):
            with self.full_disk():
                stats = self.check(self.posting(), cfg=settings)
            self.assertEqual((stats["rescore_put_off"], self.job()["status"], self.job()["score"]), (self.PUT_OFF, "new", had))
        self.check(self.posting(), cfg=MOVED)
        self.assertEqual(self.job()["left_out"], "location")

    def test_nor_one_that_follows_another_listing_of_it(self):
        cfg = lambda settings: {**settings, "watch": {"lever": {"acme": "Acme"}, "ashby": {"acme": "Acme"}}}
        far = {"ashby": [self.posting("9", REMOTE, board="ashby")]}
        self.check(self.posting(), cfg=cfg(SETTINGS), also=far)
        had = self.job()["score"]
        with self.full_disk():
            self.check(cfg=cfg(MOVED), also=far)
        self.assertEqual((self.job()["location"], self.job()["status"], self.job()["score"]), (REMOTE, "new", had))
        self.check(cfg=cfg(MOVED), also=far)
        self.assertEqual(self.job()["left_out"], "location")

    def test_nor_one_whose_text_came_at_last(self):
        light = {**MOVED, "watch": {"greenhouse": {"acme": "Acme"}}}
        self.check(self.posting(board="greenhouse"), cfg={**SETTINGS, "watch": light["watch"]}, board="greenhouse")
        self.conn.execute("UPDATE jobs SET description = ''")
        self.conn.commit()
        with self.full_disk(), mock.patch.object(sources, "greenhouse_detail", return_value=self.posting(board="greenhouse")):
            self.check(self.posting(text="", board="greenhouse"), cfg=light, board="greenhouse")
        self.assertEqual((self.job()["description"], self.job()["status"]), (TEXT, "new"))


class ItsClosingDateMoved(Boards):
    """#764: a job its board still lists isn't passed on for a date the board has since moved."""
    LIGHT = {**SETTINGS, "watch": {"greenhouse": {"acme": "Acme"}}}

    def setUp(self):
        super().setUp()
        self.days = 0
        test = self

        class Later(date):
            @classmethod
            def today(cls):
                return date.today() + timedelta(days=test.days)
        self.enterContext(mock.patch.object(discover, "date", Later))
        self.first = date.today() + timedelta(days=3)
        self.later = date.today() + timedelta(days=60)

    def wait(self, days):
        self.days += days
        self.clock.advance(days * DAY)

    def closing(self, on, sid="1", title=TITLE, **kw):
        said = f" Applications accepted until {on:%B} {on.day}, {on.year}." if on else ""
        return self.posting(sid, text=f"{TEXT}.{said}", title=title, **kw)

    def found(self, status="new", **fields):
        self.assertEqual(self.check(self.closing(self.first))["new"], 1)
        if status != "new":
            store.set_status(self.conn, 1, status)
        for name, value in fields.items():
            self.conn.execute(f"UPDATE jobs SET {name} = ?", (value,))
        self.conn.commit()
        self.had = dict(self.job())
        self.wait(5)

    def shown(self):
        """The job's deadline as the dashboard and the queue read it, and whether it has gone by."""
        today = date.today() + timedelta(days=self.days)
        folder = store.ROOT / self.job()["app_folder"] if self.job()["app_folder"] else None
        found = signals.read(dict(self.job()), CFG, signals.context(self.conn, CFG, today), folder)
        return found["deadline"], found["deadline_expired"]

    def test_a_board_that_sends_the_whole_text_is_read_for_todays(self):
        for status in ("new", "shortlisted", "ready"):
            with self.subTest(status):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                self.days = 0
                self.found(status)
                self.assertTrue(self.shown()[1])
                self.assertEqual(self.check(self.closing(self.later, title=f"{TITLE}, Robots"))["expired"], 0)
                self.assertEqual(self.job()["status"], status)
                self.assertEqual(self.shown(), (self.later.isoformat(), False))
                self.assertEqual(len(self.said("closing_moved")), 1)
                for day in (self.first, self.later):
                    self.assertIn(f"{day:%b} {day.day}", self.said("closing_moved")[0])
                # The job has its posting as it is now, and what its draft was written from is in its folder.
                self.assertEqual({name for name in self.had if self.job()[name] != self.had[name]},
                                 {"board_closes_on", "last_seen", "title", "description", "dedupe_key", "score_reasons"})
        # Said once, and marked once that day has gone by too.
        self.assertEqual((self.check(self.closing(self.later))["expired"], len(self.said("closing_moved"))), (0, 1))
        self.wait(70)
        self.assertEqual((self.check(self.closing(self.later))["expired"], self.shown()), (0, (self.later.isoformat(), True)))

    def test_it_can_move_again(self):
        self.found()
        self.check(self.closing(self.later))
        self.wait(70)
        last = self.later + timedelta(days=90)
        self.assertEqual(self.check(self.closing(last))["expired"], 0)
        self.assertEqual((self.shown(), len(self.said("closing_moved"))), ((last.isoformat(), False), 2))

    def test_it_says_nothing_of_whether_you_acted_on_the_job(self):
        self.found()
        self.check(self.closing(self.later))
        self.assertFalse(discover.acted_on(self.conn, self.job()))
        self.assertIn("closing_moved", words.EVENT_NAMES)

    # Each gives a date for some who apply, or for somebody else, in words no list has.
    NOT_THE_LAST_DAY = ("Apply by {} for preferred consideration.", "To receive preferred consideration, apply by {}.",
                        "Preference will be given to applicants who apply by {}.", "Applicants who apply by {} will be given preference.",
                        "Early application deadline: {}.", "To be in the first batch, apply by {}.", "Until filled. Apply by {}.",
                        "SEIU members must apply by {}.", "Applications accepted until {}.")

    def listed_past(self, said=NOT_THE_LAST_DAY[-1], status="new"):
        """The posting of a job at `status` whose date went by, and which its board lists still."""
        self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
        self.days = 0
        listing = self.posting(text=f"{TEXT}. {said.format(f'{self.first:%B} {self.first.day}, {self.first.year}')}")
        self.assertEqual(self.check(listing)["new"], 1)
        if status != "new":
            store.set_status(self.conn, 1, status)
        self.wait(9)
        return listing

    def state(self):
        """What the page has of the job, and its items on To do, as of the day the test stands at."""
        test = self

        class Later(date):
            @classmethod
            def today(cls):
                return date.today() + timedelta(days=test.days)
        with mock.patch.object(pagestate, "date", Later):
            found = server.build_state(self.conn, SETTINGS)
        return next(job for job in found["jobs"] if job["id"] == 1), [order for order in found["orders"] if order["job_id"] == 1]

    LISTED = "Its board still lists it, so Pyrite didn't pass on it."

    def test_one_its_board_still_lists_stays_with_its_date_marked(self):
        for said in self.NOT_THE_LAST_DAY:
            for status in ("new", "shortlisted", "ready"):
                with self.subTest(said, status=status):
                    listing = self.listed_past(said, status)
                    self.assertEqual(self.check(listing)["expired"], 0)
                    self.assertEqual((self.job()["status"], self.said("closing_moved"), self.said("passed")), (status, [], []))
                    self.assertEqual(self.shown(), (self.first.isoformat(), True))
                    job, orders = self.state()
                    self.assertEqual((job["kept_past"], job["decide_soon"]), (self.LISTED, False))
                    self.assertEqual([(order["kind"], self.LISTED in order["detail"]) for order in orders], [("Send", True)] if status == "ready" else [])

    def test_and_closes_once_its_board_takes_it_down(self):
        listing = self.listed_past()
        self.check(listing)
        self.assertEqual((self.check()["expired"], self.job()["status"]), (0, "closed"))

    def test_a_date_you_set_passes_on_it_all_the_same(self):
        listing = self.listed_past()
        self.conn.execute("UPDATE jobs SET closes_on = ?", (self.first.isoformat(),))
        self.assertEqual((self.check(listing)["expired"], self.job()["status"]), (1, "passed"))

    def test_a_board_that_could_not_be_read_isnt_said_to_list_it(self):
        self.listed_past()
        self.assertEqual(self.check(TimeoutError("timed out"))["expired"], 0)
        self.assertEqual(self.state()[0]["kept_past"], "The last board check couldn't tell whether it's still listed, so Pyrite didn't pass on it.")

    def test_no_run_judges_or_tailors_it_unless_you_ask(self):
        test = self
        for status, waiting in (("new", "to_triage"), ("shortlisted", "to_tailor")):
            with self.subTest(status):
                listing = self.listed_past(status=status)
                self.check(listing)

                class Later(date):
                    @classmethod
                    def today(cls):
                        return date.today() + timedelta(days=test.days)
                with mock.patch.object(pipeline, "date", Later):
                    self.assertEqual(pipeline.queue(self.conn, SETTINGS)[waiting], [])
                    self.conn.execute("UPDATE jobs SET priority = 1")
                    self.assertEqual([job["id"] for job in pipeline.queue(self.conn, SETTINGS)[waiting]], [1])

    def test_an_old_date_isnt_asked_about_at_every_check(self):
        listed = self.closing(self.first, board="greenhouse")
        self.light(listed, answer=lambda *_: listed)
        self.wait(5)
        self.assertEqual([self.light(listed, answer=lambda *_: listed)[1] for _ in range(2)], [["1"], ["1"]])
        for _ in range(3):  # Checked as the weeks go by, so its listing never goes unseen for long.
            self.wait(10)
            self.light(listed, answer=lambda *_: listed)
        self.wait(10)
        stats, asked = self.light(listed, answer=lambda *_: listed)
        self.assertEqual((stats["expired"], asked, self.job()["status"]), (0, [], "new"))

    def test_a_date_taken_off_is_no_deadline(self):
        self.found()
        self.assertEqual(self.check(self.closing(None))["expired"], 0)
        self.assertEqual((self.job()["status"], self.shown(), len(self.said("closing_moved"))), ("new", (None, False), 1))
        self.assertEqual((self.check(self.closing(None))["expired"], len(self.said("closing_moved"))), (0, 1))

    def test_the_date_you_set_wins(self):
        gone = (date.today() + timedelta(days=1)).isoformat()
        self.found(closes_on=gone)
        self.assertEqual(self.check(self.closing(self.later))["expired"], 1)
        self.assertEqual((self.shown()[0], self.said("closing_moved")), (gone, []))

    def test_and_it_wins_over_one_the_board_moved(self):
        self.found()
        self.check(self.closing(self.later))
        for day, expired in ((date.today() + timedelta(days=30), 0), (date.today(), 1)):
            self.conn.execute("UPDATE jobs SET closes_on = ?", (day.isoformat(),))
            self.assertEqual(self.shown(), (day.isoformat(), bool(expired)))
            self.assertEqual(self.check(self.closing(self.later))["expired"], expired)

    def test_the_boards_new_date_beats_the_one_in_the_notes(self):
        with tempfile.TemporaryDirectory(dir=store.ROOT) as folder:
            (store.ROOT / folder / "notes.md").write_text(f"- **Deadline:** {self.first.isoformat()}\n", encoding="utf-8")
            self.found("ready", app_folder=store.Path(folder).name)
            self.assertEqual(self.check(self.closing(self.later))["expired"], 0)
            self.assertEqual(self.shown(), (self.later.isoformat(), False))

    def noted(self, on):
        """A draft ready to send whose notes give this closing date, and the board's text the one it was found with."""
        folder = tempfile.TemporaryDirectory(dir=store.ROOT)
        self.addCleanup(folder.cleanup)
        (Path(folder.name) / "notes.md").write_text(f"- **Deadline:** {on.isoformat()}\n", encoding="utf-8")
        self.conn.execute("UPDATE jobs SET status = 'ready', app_folder = ?", (Path(folder.name).name,))
        self.conn.commit()

    def test_a_date_in_the_notes_gives_way_to_one_ahead_that_its_board_never_moved(self):
        self.check(self.closing(self.later))
        self.noted(self.first)
        self.wait(5)
        self.assertEqual(self.shown(), (self.first.isoformat(), True))
        self.assertEqual(self.check(self.closing(self.later))["expired"], 0)
        self.assertEqual((self.job()["status"], self.shown()), ("ready", (self.later.isoformat(), False)))
        self.assertEqual(self.said("closing_moved"), [f"Its board says {self.later:%b} {self.later.day}, not {self.first:%b} {self.first.day}"])

    def test_a_date_in_the_notes_passes_no_job_its_board_still_lists(self):
        self.check(self.closing(None))
        self.noted(self.first)
        self.wait(5)
        self.assertEqual(self.check(self.closing(None))["expired"], 0)
        self.assertEqual((self.job()["status"], self.said("closing_moved"), self.shown()), ("ready", [], (self.first.isoformat(), True)))

    def test_one_whose_text_did_not_come_waits_for_the_next_check(self):
        listed = self.closing(self.first, board="greenhouse")
        self.assertEqual(self.light(listed, answer=lambda *_: listed)[0]["new"], 1)
        self.wait(5)
        stats, asked = self.light(listed, answer=lambda *_: dataclasses.replace(listed, description=" "))
        self.assertEqual((stats["expired"], asked, self.job()["status"], self.said("closing_moved")), (0, ["1"], "new", []))
        moved = self.closing(self.later, board="greenhouse")
        self.assertEqual(self.light(moved, answer=lambda *_: moved)[0]["expired"], 0)
        self.assertEqual(len(self.said("closing_moved")), 1)

    def light(self, *listed, answer):
        """A check of a board that sends each posting's text apart, and the ids it was asked for."""
        with mock.patch.object(sources, "greenhouse_detail", side_effect=answer) as detail:
            stats = self.check(*(dataclasses.replace(each, description="") for each in listed), cfg=self.LIGHT, board="greenhouse")
        return stats, [call.args[2] for call in detail.call_args_list]

    def test_a_light_board_is_asked_only_for_a_job_past_its_date(self):
        texts = {"1": self.closing(self.first, board="greenhouse"),
                 "2": self.closing(self.later, "2", "Staff Firmware Engineer", board="greenhouse")}
        texts["2"] = dataclasses.replace(texts["2"], description=f"Another team entirely. {texts['2'].description}")
        read = lambda board, company, sid: texts[sid]
        self.assertEqual(self.light(*texts.values(), answer=read)[0]["new"], 2)
        self.wait(5)
        texts["1"] = self.closing(self.later, board="greenhouse")
        # It can't be read, so the job waits for the next check, as it does for the daily run in between.
        stats, asked = self.light(*texts.values(), answer=TimeoutError("timed out"))
        self.assertEqual((stats["expired"], asked, self.job()["status"]), (0, ["1"], "new"))
        self.assertEqual(discover.settle_expired(self.conn, cfg=self.LIGHT), [])
        stats, asked = self.light(*texts.values(), answer=read)
        self.assertEqual((stats["expired"], asked, self.shown()), (0, ["1"], (self.later.isoformat(), False)))
        self.assertEqual(self.light(*texts.values(), answer=read)[1], [])

    def test_a_job_the_board_cannot_be_asked_about_waits_no_longer_than_its_listing_counts(self):
        self.found()
        self.assertEqual(self.check(TimeoutError("timed out"))["expired"], 0)
        self.assertEqual(self.job()["status"], "new")
        self.wait(14)
        self.assertEqual(self.check(TimeoutError("timed out"))["expired"], 1)

    def test_after_weeks_with_no_checks_one_failed_read_passes_on_nothing(self):
        self.found()
        self.wait(21)
        self.assertEqual((self.check(TimeoutError("timed out"))["expired"], self.job()["status"]), (0, "new"))
        self.assertEqual(self.check(self.closing(self.later))["expired"], 0)
        self.assertEqual(self.shown(), (self.later.isoformat(), False))

    def test_one_the_board_took_down_closes_and_one_on_no_board_you_watch_passes(self):
        self.found()
        self.assertEqual((self.check()["expired"], self.job()["status"]), (0, "closed"))
        self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
        self.days = 0
        self.found()
        mine = self.add(source_key="manual", source_id="mine", title="Mine", description=self.closing(self.first).description)
        self.assertEqual(self.check(cfg=self.LIGHT, board="greenhouse")["expired"], 2)
        self.assertEqual((self.job()["status"], self.job(mine)["status"]), ("passed", "passed"))

    def test_workday_is_asked_about_one_it_lists_or_says_is_up(self):
        spec = ("workday", "acme", {"name": "Acme", "wd": "wd1", "site": "External"})
        cfg = {**SETTINGS, "watch": {}, "location": {}, "workday": {"queries": ["firmware"]}}
        links = {f"/job/{name}": f"https://acme.wd1.myworkdayjobs.com/External/job/{name}" for name in ("Listed_1", "Up_2", "Gone_3")}
        with mock.patch.object(sources, "workday_search", return_value={"/job/Listed_1": {"title": TITLE}}), \
                mock.patch.object(sources, "workday_near", return_value=({}, True)), \
                mock.patch.object(sources, "is_workday_closed", side_effect=lambda spec, path: path.endswith("3")), \
                mock.patch.object(sources, "workday_detail", side_effect=lambda spec, company, path: path) as detail:
            found = discover._fetch_one(spec, cfg, set(links), set(), float("inf"), links, overdue=list(links))
        self.assertEqual(found["error"], "")
        self.assertEqual(found["closing"], {"/job/Listed_1": "/job/Listed_1", "/job/Up_2": "/job/Up_2"})
        self.assertEqual(detail.call_count, 2)


class DroppedForItsWording(Boards):
    """#775: postings dropped as no opening, a scam or past their date are read again once, by the rules as they are now."""
    LIGHT = {**SETTINGS, "watch": {"greenhouse": {"acme": "Acme"}}}
    TITLES = {"1": TITLE, "2": "Staff Embedded Engineer", "3": "Senior Controls Engineer", "4": "Firmware Architect", "5": "General Application"}

    def setUp(self):
        super().setUp()
        self.texts = {"1": f"{TEXT}. Not the right fit? Submit a general application and we'll keep you in mind.",
                      "2": f"embedded python controls. We pay the registration fee for your license. {TEXT}",
                      "3": f"{TEXT}. Applications accepted until {date.today() + timedelta(days=30):%B %d, %Y}. A plant all its own.",
                      "4": f"This is a talent pool. {TEXT}", "5": TEXT}
        store.set_meta(self.conn, discover.LEFT_OUT_SETTINGS, score.settings_used(self.LIGHT))  # No setting changed.
        for sid, reason in (("1", "not_open"), ("2", "scam"), ("3", "expired"), ("4", "not_open"), ("5", "not_open"), ("6", "score")):
            self.dropped(sid, reason)

    def dropped(self, sid, reason, on="2026-12-01T00:00:00+00:00"):
        self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                          "VALUES ('greenhouse:acme', ?, ?, ?, 'Acme', ?, ?, '')", (sid, reason, on, self.TITLES.get(sid, TITLE), HOME))
        self.conn.commit()

    def sweep(self):
        """A check of a light board that lists them all, and the ids it asked for the text of."""
        listed = [self.posting(sid, title=title, text="", board="greenhouse") for sid, title in self.TITLES.items()]
        read = lambda board, company, sid: self.posting(sid, title=self.TITLES[sid], text=self.texts[sid], board="greenhouse")
        with mock.patch.object(sources, "greenhouse_detail", side_effect=read) as detail:
            stats = self.check(*listed, cfg=self.LIGHT, board="greenhouse")
        return stats, sorted(call.args[2] for call in detail.call_args_list)

    def test_they_are_read_once_more_and_the_ones_still_dropped_stay_so(self):
        stats, asked = self.sweep()
        self.assertEqual((asked, stats["new"]), (["1", "2", "3", "4"], 3))
        self.assertEqual(self.left_out(), {"4": "not_open", "5": "not_open", "6": "score"})
        for _ in range(2):
            self.clock.advance(DAY)
            stats, asked = self.sweep()
            self.assertEqual((asked, stats["new"]), ([], 0))

    def test_the_check_says_how_many_were_read_again_and_why(self):
        # No setting changed, so without this new prospects turned up with nothing said of where from.
        self.dropped("8", "scam")  # The board no longer lists it, so there's nothing to read.
        stats, _ = self.sweep()
        self.assertEqual((stats["rules_again"], "read_again" in stats), (4, False))
        said = "4 postings left out before were read again, as Pyrite's own rules changed."
        self.assertIn(said, words.discover(stats, []).splitlines())
        with mock.patch.object(discover, "run", return_value=stats), mock.patch.object(mail, "check", return_value={}), \
                mock.patch.object(mail, "summary", return_value="No mail."):
            self.assertIn(said, tasks._sweep(self.conn, self.LIGHT, tasks.begin(self.conn, tasks.SWEEP, here=True)))
        self.assertEqual(server.build_state(self.conn, self.LIGHT)["last_run"]["again"], said)
        self.clock.advance(DAY)
        self.assertNotIn("rules_again", self.sweep()[0])

    def test_so_are_the_ones_a_newer_scoring_or_the_reading_of_their_place_lets_in(self):
        for reason, key in (("title", discover.PLACES_AGAIN), ("location", discover.LEFT_OUT_VERSION)):
            with self.subTest(reason):
                self.conn.executescript("DELETE FROM rejected; DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                for meta, value in ((discover.PLACES_AGAIN, "done"), (discover.WORDING_AGAIN, "done"), (discover.LEFT_OUT_VERSION, str(score.VERSION))):
                    store.set_meta(self.conn, meta, value)
                self.conn.execute("DELETE FROM meta WHERE key = ?", (key,))
                if key == discover.LEFT_OUT_VERSION:
                    store.set_meta(self.conn, key, "0")
                self.dropped("1", reason)
                self.assertEqual(self.sweep()[0].get("rules_again"), 1)

    def test_so_many_a_day_and_no_more_with_the_ones_left_out_for_their_place(self):
        self.dropped("7", "location", "2026-12-02T00:00:00+00:00")
        self.TITLES = {**self.TITLES, "7": "Principal Robotics Engineer"}
        self.texts["7"] = f"robots. {TEXT}. A third team."
        read = []
        with mock.patch.object(discover, "PLACES_AGAIN_A_DAY", 2):
            for _ in range(3):
                read.append(self.sweep()[1])
                self.assertEqual(self.sweep()[1], [])  # The same day.
                self.clock.advance(DAY)
        # The one left out for its place is one of the first day's two.
        self.assertEqual([len(asked) for asked in read], [2, 2, 1])
        self.assertIn("7", read[0])
        self.assertEqual(sorted(sum(read, [])), ["1", "2", "3", "4", "7"])

    def test_one_dropped_after_this_began_is_not_read_again(self):
        self.conn.execute("DELETE FROM rejected")
        self.sweep()
        self.assertEqual(self.left_out(), {"4": "not_open", "5": "title"})
        self.assertEqual(self.sweep()[1], [])


class AWorkplaceReadByOlderRules(Boards):
    """#763: "Remote; not hybrid" was stored as hybrid, and a board check never looks again at the workplace of a listing it knows."""

    def older(self, *listed, cfg=SETTINGS):
        """The jobs on a board as an older version left them, each hybrid."""
        self.check(*(dataclasses.replace(posting, workplace="hybrid") for posting in listed), cfg=cfg)
        self.conn.execute("UPDATE source_status SET workplaces_read = NULL")
        self.conn.commit()

    def says(self, workplace, **more):
        return dataclasses.replace(self.posting(**more), workplace=workplace)

    def workplaces(self, job_id=1):
        return (self.job(job_id)["workplace"], self.conn.execute("SELECT workplace FROM listings WHERE job_id = ?", (job_id,)).fetchone()[0])

    def test_one_left_out_for_it_comes_back(self):
        taken = {**SETTINGS, "location": {**SETTINGS["location"], "places": [FAR]}}
        self.older(self.posting(location=FAR), cfg=taken)
        self.assertEqual(self.workplaces(), ("hybrid", "hybrid"))
        discover.rescore(self.conn, SETTINGS)
        self.assertEqual(self.job()["left_out"], "location")
        self.check(self.says("Remote; not hybrid", location=FAR))
        self.assertEqual(self.workplaces(), ("remote", "remote"))
        self.assertEqual((self.job()["left_out"], self.job()["location_kind"]), (None, "remote"))

    def test_so_does_the_kind_of_place_of_a_draft_and_nothing_of_one_you_sent(self):
        taken = {**SETTINGS, "location": {**SETTINGS["location"], "places": [FAR]}}
        listed = [{"sid": str(at), "location": FAR, "title": f"{TITLE} {team}", "text": f"{TEXT} {team}"} for at, team in enumerate(("Radar", "Sonar"), 1)]
        self.older(*(self.posting(**one) for one in listed), cfg=taken)
        for job, status in ((1, "ready"), (2, "applied")):
            store.set_status(self.conn, job, status)
        had = [self.job(job)["score"] for job in (1, 2)]
        self.check(*(self.says("Remote; not hybrid", **one) for one in listed), cfg=SETTINGS)
        self.assertEqual([(*self.workplaces(job), self.job(job)["location_kind"], self.job(job)["status"]) for job in (1, 2)],
                         [("remote", "remote", "remote", "ready"), ("hybrid", "remote", "local", "applied")])
        self.assertEqual([self.job(job)["score"] for job in (1, 2)], had)

    def test_a_board_that_says_nothing_or_the_same_changes_nothing(self):
        for says in ("", "Hybrid", "Flexible"):
            with self.subTest(says=says):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                self.older(self.posting())
                self.check(self.says(says))
                self.assertEqual({tuple(row) for row in self.conn.execute("SELECT workplace, (SELECT workplace FROM listings) FROM jobs")},
                                 {("hybrid", "hybrid")})

    def test_each_board_is_read_so_once_and_a_failed_read_is_none(self):
        self.older(self.posting())
        self.check(TimeoutError("timed out"))
        self.assertEqual(self.workplaces(), ("hybrid", "hybrid"))
        self.check(self.says("Remote; not hybrid"))
        self.assertEqual((self.workplaces(), self.said("posting_changed")), (("remote", "remote"), []))
        # From then on it's the board that changed it (#764).
        self.check(self.says("On-site"))
        self.assertEqual((self.workplaces(), len(self.said("posting_changed"))), (("onsite", "onsite"), 1))

    def test_one_you_added_keeps_the_workplace_you_gave_it(self):
        job = postings.add_manual_job(self.conn, SETTINGS, "Acme", TITLE, location=HOME)
        had = self.job(job)["workplace"]
        self.older(self.posting())
        self.assertEqual(self.job(job)["source_key"], "lever:acme")
        self.check(self.says("Remote; not hybrid"))
        self.assertEqual(self.workplaces(job), (had, "remote"))

    def test_with_scoring_put_off_it_keeps_its_score_until_the_next_check(self):
        self.older(self.posting(location=FAR), cfg={**SETTINGS, "location": {**SETTINGS["location"], "places": [FAR]}})
        had = self.job()["score"]
        with mock.patch.object(discover, "copy_first", side_effect=OSError(28, "No space left on device", "pyrite.db")):
            self.check(self.says("Remote; not hybrid", location=FAR), cfg=FEWER)
        self.assertEqual((self.workplaces()[0], self.job()["score"], self.job()["location_kind"]), ("remote", had, "local"))
        self.check(self.says("Remote; not hybrid", location=FAR), cfg=FEWER)
        self.assertEqual((self.job()["left_out"], self.job()["location_kind"]), (None, "remote"))


class CountsAndSuburbs(Boards):
    def test_a_repost_that_could_not_be_saved_is_not_counted(self):
        self.check(self.posting())
        self.check()
        with mock.patch.object(discover, "_reopen_if_closed", side_effect=ValueError("no")):
            stats = self.check(self.posting("2"))
        self.assertEqual((stats["reposted"], self.job()["reposts"]), (0, 0))
        self.assertEqual((self.check(self.posting("2"))["reposted"], self.job()["reposts"]), (1, 1))

    def test_a_suburb_with_no_state_left_out_before_it_counted_is_read_again(self):
        # Nothing about the settings changed, only how a place is read.
        cfg = {**SETTINGS, "location": {"places": [HOME], "local": [], "local_exact": []}}
        self.check(cfg=cfg)
        for sid, location in (("1", "Middleton"), ("2", "Boise")):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                              "VALUES ('lever:acme', ?, 'location', ?, 'Acme', ?, ?, '')", (sid, store.now(), TITLE, location))
        listed = [self.posting("1", "Middleton"), self.posting("2", "Boise")]
        self.assertEqual(self.check(*listed, cfg=cfg)["new"], 0)
        store.set_meta(self.conn, discover.LEFT_OUT_VERSION, "12")
        self.assertEqual(self.check(*listed, cfg=cfg)["new"], 1)
        self.assertEqual(self.left_out(), {"2": "location"})

    def test_an_update_lets_a_suburb_the_old_rules_dropped_in_again(self):
        """From the check that left it out to the update's first, with the towns round Columbus and without them yet."""
        cfg = {**SETTINGS, "location": {"places": ["Columbus, OH"], "local": [], "local_exact": []}}
        listed = [self.posting("1", "Westerville"), self.posting("2", "Westerville, PA", title="Staff Firmware Engineer", text=f"{TEXT} two")]
        with tempfile.TemporaryDirectory() as folder:
            self.enterContext(mock.patch.object(nearby, "folder", lambda: Path(folder)))
            towns = Path(folder) / "places.tsv"
            for before_list in (False, True):
                with self.subTest(before_list=before_list):
                    self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status; DELETE FROM rejected; DELETE FROM meta")
                    towns.write_text("# Places, with their land in square miles\nOH\tColumbus city\t39.9862\t-82.9855\t220.0\n"
                                     "OH\tWesterville city\t40.1262\t-82.9200\t12.6\n", encoding="utf-8")
                    with mock.patch.object(score, "VERSION", 12), mock.patch.object(nearby, "names_around", return_value={}):
                        self.assertEqual(self.check(*listed, cfg=cfg)["new"], 0)
                    self.assertEqual(self.left_out(), {"1": "location", "2": "location"})
                    self.assertEqual(store.get_meta(self.conn, discover.LEFT_OUT_VERSION), "12")
                    if before_list:  # The update's first check can't have the towns, and its second has them.
                        towns.unlink()
                        with mock.patch.object(nearby, "fetch", side_effect=nearby.Unavailable("no network")):
                            self.assertEqual(self.check(*listed, cfg=cfg)["new"], 0)
                        towns.write_text("# Places, with their land in square miles\nOH\tColumbus city\t39.9862\t-82.9855\t220.0\n"
                                         "OH\tWesterville city\t40.1262\t-82.9200\t12.6\n", encoding="utf-8")
                    self.assertEqual(self.check(*listed, cfg=cfg)["new"], 1)
                    self.assertEqual(self.left_out(), {"2": "location"})
                    self.assertEqual([row["location"] for row in self.conn.execute("SELECT location FROM jobs")], ["Westerville"])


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
                            ({**rescored, "moved": 0, "dropped": 1, "removed": ["Acme: Lead (location)"]}, "1 that no longer passes was left out: Acme: Lead")):
            with self.subTest(said):
                line = self.swept(rescored=said)
                self.assertIn(there, line)
                self.assertEqual("coring changed" in line, bool(there))

    def test_a_rescore_put_off_is_said_there_too(self):
        self.assertIn(WhatARescoreSays.PUT_OFF, self.swept(rescore_put_off=WhatARescoreSays.PUT_OFF))

    def test_postings_read_again_are_counted_with_why(self):
        for stats, said in (({"rules_again": 1}, "1 posting left out before was read again, as Pyrite's own rules changed."),
                            ({"read_again": 3}, "3 postings left out before were read again, as your filters changed."),
                            ({"read_untitled": 1}, "1 posting left out before Pyrite kept titles was read again, so today's filters judged it.")):
            with self.subTest(stats):
                self.assertIn(said, self.swept(**stats))

    def test_an_old_check_points_to_where_its_run_is_set_up(self):
        long_ago = "2026-01-05T06:00:00+00:00"
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                          (long_ago, long_ago, json.dumps({"partial": False, "sources": 1, "postings": 9, "new": 0})))

        def look(page, _):
            page.evaluate("() => { healthCheck('pan').state = 'off'; renderSweep(); }")  # No schedule Pyrite can see.
            return page.inner_text("#sweep")
        line = self.on_page(look)
        self.assertIn("Out of date: see Settings › Daily run.", line)
        self.assertNotIn("Pyrite Sweep", line)  # What an old setup by hand named its task: nothing is called that now.

    def test_prospects_has_the_new_scores_once_rescore_now_is_done(self):
        job = self.add(source_id="prospect", title=TITLE, location=REMOTE, description=TEXT)
        due = {"error": "", "changed": 1, "dropped": 0, "held": 0, "total": 1}

        def answer(route):
            done = route.request.method == "POST"
            if done:
                with closing(store.connect()) as conn:
                    conn.execute("UPDATE jobs SET score = 87 WHERE id = ?", (job,))
                    conn.commit()
            route.fulfill(json={"due": {**due, "changed": 0} if done else due, "why_not": "", "said": "1 scored differently.",
                                "backup": {"folder": "backups", "name": "a.zip"}})

        def look(page, _):
            page.route("**/api/profile/rescore", answer)
            page.evaluate("() => { const box = document.createElement('div'); box.id = 'asked'; box.append(profileRescore()); document.body.append(box); }")
            before = page.evaluate("(id) => state.jobs.find((one) => one.id === id).score", job)
            page.locator("#asked button").evaluate("(button) => button.click()")
            page.wait_for_function("(id) => state.jobs.find((one) => one.id === id).score === 87", arg=job)
            return before
        self.assertNotEqual(self.on_page(look), 87)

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
