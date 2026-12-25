"""One job on a board in several places (#749): it's worked out from the listings still up, the best place first, whatever
order they came in, moves to one still up when its own comes down, and closes once none is."""
import copy
import json
import shutil
import unittest
import unittest.mock as mock

from support import CFG, SOURCES, Base, Clock

from pyrite import checks, discover, pipeline, server, sources, store, tracking

TEXT = "firmware embedded c++ python robot hardware"
BOTH = {"greenhouse": {"acme": "Acme"}, "lever": {"acme": "Acme"}}
SETTINGS = {**copy.deepcopy(CFG), "watch": BOTH, "workday": {"queries": [], "max_pages": 1}}
# Acme's roles are kept wherever they are, so a far listing is a prospect too.
SETTINGS["promote"]["industry"] = [{"name": "Robots", "companies": ["Acme"], "anywhere": True}]
HOME, FAR, REMOTE, UNSAID = "Madison, WI", "Denver, CO", "Remote - US", "2 Locations"


class Listings(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.enterContext(mock.patch.dict(sources.FEEDS))

    def check(self, *greenhouse, lever=(), cfg=SETTINGS, **kw):
        """A board check that finds these listings, each a place, or (id, place)."""
        def feed(board, places):
            def read(ident, company, **_):
                if isinstance(places, Exception):
                    raise places
                named = [place if isinstance(place, tuple) else (place, place) for place in places]
                return [sources.Posting(f"{board}:acme", sid, "Acme", "Head Gardener" if sid == "other" else "Principal Firmware Engineer",
                                        place, "", f"https://{board}.test/{sid.replace(' ', '')}", TEXT) for sid, place in named]
            return read
        sources.FEEDS["greenhouse"] = feed("greenhouse", greenhouse[0] if greenhouse and isinstance(greenhouse[0], Exception) else greenhouse)
        sources.FEEDS["lever"] = feed("lever", lever)
        self.clock.advance()
        stats = discover.run(self.conn, cfg=cfg, **kw)
        self.clock.advance()
        return stats

    def job(self, job_id=None):
        rows = self.conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()
        if job_id is None:
            self.assertEqual(len(rows), 1)
        return store.get_job(self.conn, job_id or rows[0]["id"])

    def follows(self, place, kind, board="greenhouse"):
        job = self.job()
        self.assertEqual((job["location"], job["location_kind"], job["source_key"], job["source_id"], job["url"]),
                         (place, kind, f"{board}:acme", place, f"https://{board}.test/{place.replace(' ', '')}"))
        return job

    def said(self, kind):
        return [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ? ORDER BY id", (kind,))]

    def ready(self, letter, location=None):
        """The job's draft, ready to send, with this letter, and the place you typed for it, if any."""
        folder = store.ROOT / "applications" / "acme-place"
        folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        passed = {"ok": True, "checked": {"cover-letter.md": checks.seal.file_digest(folder / "cover-letter.md")},
                  "checked_sources": checks.source_fingerprints(CFG)}
        self.conn.execute("UPDATE jobs SET status = 'ready', app_folder = 'applications/acme-place', check_result = ?, location = COALESCE(?, location)",
                          (json.dumps(passed), location))
        self.conn.commit()

    def changed(self):
        return pipeline.changed_since_check(store.job_dict(self.job()), CFG, store.ROOT)

    def judged(self, text):
        """What an answer is blocked for, checked as the job is now."""
        job = self.job()
        return checks.check_text(text, "answer", CFG, SOURCES, job["company"], job["title"], posting=TEXT,
                                 location=store.places_listed(self.conn, job))[0]

    def test_a_draft_may_name_any_place_its_job_was_listed_in(self):
        """A move to another listing takes no honest line's pass away (#749 with #871)."""
        self.check(FAR)
        self.ready("I can relocate to Denver for this role.\n")
        self.assertEqual(self.judged("I can relocate to Denver."), [])
        self.check(HOME)
        self.follows(HOME, "local")
        for line in ("I can relocate to Denver.", "I live in Madison."):
            self.assertEqual(self.judged(line), [])
        self.assertTrue(self.judged("I ran a plant in Denver."))
        self.assertTrue(self.judged("I can relocate to Duluth."))
        self.assertEqual(self.changed(), [])

    def test_a_town_named_alone_counts_beside_one_with_its_state(self):
        self.check("Duluth", HOME)
        self.assertEqual(self.judged("I can relocate to Duluth."), [])

    def test_a_ready_draft_that_names_a_place_no_listing_has_is_checked_again(self):
        """You typed Fargo, the letter says so, and the job follows its board's listing again."""
        for letter, changed in (("I live near Fargo.\n", ["The job's place"]), ("I like robots.\n", [])):
            with self.subTest(letter):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
                self.check(FAR)
                self.ready(letter, "Fargo, ND")
                self.assertEqual(self.changed(), [])
                self.check(FAR, HOME)
                self.follows(HOME, "local")
                self.assertEqual(self.changed(), changed)

    def test_the_best_place_wins_whatever_order_they_come_in(self):
        alone = {}
        for place in (HOME, REMOTE, UNSAID, FAR):
            self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs")
            self.check(place)
            alone[place] = self.job()["score"]
        for places, best, kind in (((REMOTE, HOME), HOME, "local"), ((FAR, HOME), HOME, "local"), ((FAR, REMOTE), REMOTE, "remote"),
                                   ((FAR, UNSAID), UNSAID, "unknown"), ((UNSAID, REMOTE), REMOTE, "remote"),
                                   ((FAR, UNSAID, REMOTE, HOME), HOME, "local")):
            for order in (places, places[::-1]):
                for together in (True, False):
                    with self.subTest(order=order, together=together):
                        self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status")
                        if not together:
                            for count in range(1, len(order)):
                                self.check(*order[:count])
                        self.check(*order)
                        job = self.follows(best, kind)
                        self.assertEqual((job["score"], job["reposts"], job["status"]), (alone[best], 0, "new"))
                        self.assertEqual(sorted(discover.also_listed(self.conn, job, SETTINGS)), sorted(set(places) - {best}))
                        self.check(*order)
                        self.assertEqual(dict(self.job()) | {"last_seen": ""}, dict(job) | {"last_seen": ""})

    def test_it_moves_to_a_listing_still_up_and_closes_once_none_is(self):
        self.check(HOME, FAR)
        self.follows(HOME, "local")
        stats = self.check(FAR)
        job = self.follows(FAR, "elsewhere")
        self.assertEqual((stats["closed"], stats["reposted"], job["reposts"], job["posting_closed_at"], job["status"]), (0, 0, 0, None, "new"))
        self.assertEqual((self.said("posting_down"), len(self.said("listing_moved"))), ([], 1))
        self.assertIn(FAR, self.said("listing_moved")[0])
        self.assertEqual(discover.also_listed(self.conn, job, SETTINGS), [])
        self.assertEqual(self.check(HOME, FAR)["closed"], 0)
        self.follows(HOME, "local")
        # An empty board is taken for an outage, so another posting stands for the rest of it.
        stats = self.check(("other", "Boise, ID"))
        job = self.job(job["id"])
        self.assertTrue(job["posting_closed_at"])
        self.assertEqual((job["status"], stats["closed"], len(self.said("posting_down"))), ("closed", 1, 1))

    def test_a_check_stopped_before_it_worked_out_the_jobs_is_made_good_by_the_next(self):
        self.check(HOME)
        with mock.patch.object(discover, "_settle", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.check(("other", "Boise, ID"))
        self.assertEqual(self.job()["posting_closed_at"], None)
        self.assertEqual(self.check(("other", "Boise, ID"))["closed"], 1)
        self.assertEqual((self.job()["status"], len(self.said("posting_down"))), ("closed", 1))

    def test_a_board_you_stop_watching_closes_nothing(self):
        self.check(FAR, lever=[HOME])
        self.check(FAR, lever=[("other", "Boise, ID")])  # Its listing there comes down, and it moves to the one on Greenhouse.
        self.follows(FAR, "elsewhere")
        self.check(lever=[("other", "Boise, ID")], cfg={**SETTINGS, "watch": {"lever": {"acme": "Acme"}}})
        self.assertEqual((self.job()["posting_closed_at"], self.job()["status"]), (None, "new"))

    def test_how_long_a_check_took_does_not_make_a_listing_it_saw_older_than_one_it_missed(self):
        """Both are of one check, so neither is news to the other, however long it took between them."""
        self.check(FAR, lever=[HOME])
        closing = discover._close_missing

        def later(*args):
            self.clock.advance(60)
            closing(*args)
        with mock.patch.object(discover, "_close_missing", later):
            self.check(FAR, lever=[("other", "Boise, ID")])
        self.follows(FAR, "elsewhere")
        self.check(lever=[("other", "Boise, ID")], cfg={**SETTINGS, "watch": {"lever": {"acme": "Acme"}}})
        self.assertEqual((self.job()["posting_closed_at"], self.job()["status"]), (None, "new"))

    def test_a_board_that_could_not_be_read_still_lists_what_it_did(self):
        self.check(FAR, lever=[HOME])
        self.follows(HOME, "local", "lever")
        self.check(TimeoutError("timed out"), lever=[HOME])
        self.follows(HOME, "local", "lever")
        # Its own listing comes down while the other's board can't be read: it's up as far as anyone knows.
        self.check(TimeoutError("timed out"), lever=[("other", "Boise, ID")])
        first = self.conn.execute("SELECT * FROM jobs ORDER BY id").fetchone()
        self.assertEqual((first["location"], first["posting_closed_at"], first["status"]), (FAR, None, "new"))

    def test_a_company_that_changes_boards_takes_its_job_with_it(self):
        lever = {**SETTINGS, "watch": {"lever": {"acme": "Acme"}}}
        for status in ("new", "applied"):
            with self.subTest(status):
                self.conn.executescript("DELETE FROM events; DELETE FROM listings; DELETE FROM jobs; DELETE FROM source_status; DELETE FROM rejected")
                self.check(REMOTE, cfg={**SETTINGS, "watch": {"greenhouse": {"acme": "Acme"}}})
                job_id = self.job()["id"]
                if status == "applied":
                    store.set_status(self.conn, job_id, "applied")
                self.check(lever=[REMOTE], cfg=lever)
                self.assertEqual((self.job()["reposts"], self.job()["posting_closed_at"]), (0, None))
                if status == "new":
                    self.follows(REMOTE, "remote", "lever")
                self.check(lever=[("other", "Boise, ID")], cfg=lever)
                job = self.job(job_id)
                self.assertTrue(job["posting_closed_at"])
                self.assertEqual(job["status"], "closed" if status == "new" else "applied")

    def test_a_job_you_sent_keeps_its_record(self):
        self.check(FAR)
        job_id = self.job()["id"]
        store.set_status(self.conn, job_id, "applied")
        before = dict(self.job())
        self.check(FAR, HOME)
        self.check(HOME)
        job = dict(self.job())
        self.assertEqual(job | {"last_seen": ""}, before | {"last_seen": ""})
        self.check(("other", "Boise, ID"))
        job = dict(self.job(job_id))
        self.assertEqual({name for name in job if job[name] != before[name]}, {"last_seen", "posting_closed_at"})

    def test_one_you_are_working_on_follows_too(self):
        self.check(FAR)
        store.set_status(self.conn, self.job()["id"], "shortlisted")
        self.check(FAR, HOME)
        self.assertEqual(self.follows(HOME, "local")["status"], "shortlisted")

    def test_a_far_job_you_passed_comes_back_once_when_it_is_listed_near_you(self):
        self.check(FAR)
        job_id = self.job()["id"]
        self.conn.execute("UPDATE jobs SET fit = 'skip', fit_reason = 'Too far.' WHERE id = ?", (job_id,))
        store.set_status(self.conn, job_id, "passed", "Triage: Too far.")
        self.check(FAR, REMOTE)
        self.assertEqual(self.job()["status"], "passed")
        self.check(FAR, REMOTE, HOME)
        job = self.follows(HOME, "local")
        self.assertEqual((job["status"], job["fit"], job["closed_out_at"]), ("new", "", None))
        self.assertIn(HOME, self.said("let_in")[0])
        store.set_status(self.conn, job_id, "passed")
        self.check(FAR, HOME)
        self.check(FAR, REMOTE, HOME)
        self.assertEqual((self.job()["status"], len(self.said("let_in"))), ("passed", 1))

    def test_a_place_near_you_that_was_not_seen_brings_nothing_back(self):
        self.check(FAR)
        job_id = self.job()["id"]
        store.set_status(self.conn, job_id, "passed")
        store.record_listing(self.conn, job_id, "lever:acme", HOME, HOME, None, store.now(), "https://lever.test/1", "")
        self.check(FAR, lever=TimeoutError("timed out"))
        self.assertEqual(self.job()["status"], "passed")
        self.check(FAR, lever=[HOME])
        self.assertEqual(self.job()["status"], "new")

    def test_a_near_job_you_passed_stays_passed(self):
        self.check(REMOTE)
        store.set_status(self.conn, self.job()["id"], "passed")
        self.check(REMOTE, HOME)
        self.assertEqual((self.job()["status"], self.job()["location"]), ("passed", REMOTE))

    def test_a_job_you_added_keeps_its_place(self):
        job_id = self.add(source_key="manual", source_id="mine", title="Principal Firmware Engineer", location=REMOTE, url="https://me.test/1",
                          description=TEXT)
        store.log_event(self.conn, job_id, "added", "")
        self.check(REMOTE, HOME)
        self.check(HOME)
        job = self.job()
        self.assertEqual((job["location"], job["url"], job["source_id"], job["posting_closed_at"]), (REMOTE, "https://me.test/1", HOME, None))

    def test_a_rescore_takes_the_best_place_too_and_says_so_before(self):
        self.check(FAR, HOME)
        # As a database from before listings were compared: pinned to the first, with the other's link unknown until it's read.
        self.conn.execute("UPDATE jobs SET location = ?, location_kind = 'elsewhere', score = 71, source_id = ?, url = ?",
                          (FAR, FAR, f"https://greenhouse.test/{FAR.replace(' ', '')}"))
        self.assertEqual(discover.rescore_due(self.conn, SETTINGS)["changed"], 1)
        discover.rescore(self.conn, SETTINGS)
        self.follows(HOME, "local")
        self.assertEqual(discover.rescore_due(self.conn, SETTINGS)["changed"], 0)

    def test_listings_from_before_get_their_link_when_the_board_is_read(self):
        self.check(FAR, HOME)
        self.conn.execute("UPDATE jobs SET location = ?, location_kind = 'elsewhere', source_id = ?, url = 'https://greenhouse.test/Denver,CO'", (FAR, FAR))
        self.conn.execute("UPDATE listings SET url = NULL, workplace = NULL WHERE source_id = ?", (HOME,))
        discover.rescore(self.conn, SETTINGS)
        self.follows(FAR, "elsewhere")  # No link to go to yet.
        self.check(FAR, HOME)
        self.follows(HOME, "local")

    def test_one_your_filters_left_out_is_judged_by_its_best_listing(self):
        self.check(FAR, HOME)
        nowhere = copy.deepcopy(SETTINGS)
        nowhere["promote"]["industry"] = []
        self.check(FAR, HOME, cfg=nowhere)
        self.assertEqual((self.follows(HOME, "local")["left_out"]), None)
        self.check(FAR, cfg=nowhere)
        self.assertEqual((self.job()["left_out"], self.job()["status"]), ("location", "passed"))
        self.check(FAR, HOME, cfg=nowhere)
        self.assertEqual((self.follows(HOME, "local")["left_out"], self.job()["status"]), (None, "new"))

    def test_the_panel_names_the_other_places(self):
        self.check(FAR, HOME, REMOTE)
        self.conn.commit()
        with mock.patch.object(server, "load_config", return_value=SETTINGS):
            detail = server.job_detail(self.conn, self.job()["id"], SETTINGS)
        self.assertEqual(sorted(detail["also_listed"]), sorted([FAR, REMOTE]))
        self.assertIn("listing_moved", discover.UNPROMPTED_EVENTS)
        self.assertFalse(tracking.added_by_you(self.job()))


if __name__ == "__main__":
    unittest.main()
