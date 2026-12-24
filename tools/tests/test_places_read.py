"""Each place a posting lists is read alone: a town goes with the state beside it, a place is far only when all of it is,
and a job you'd relocate for says so once (#762, #763). The Census list is the few places below."""
import unittest
import unittest.mock as mock

import support
from support import Base

from pyrite import discover, nearby, score, signals, sources, store
from pyrite.sections import where
from test_areas import GOOD, WithPlaces, config

PLACES = """\
# Places, with their land in square miles
OH\tColumbus city\t39.9862\t-82.9855\t220.0
OH\tCleveland city\t41.4785\t-81.6794\t77.7
OH\tWorthington city\t40.0950\t-83.0209\t5.6
GA\tColumbus city\t32.5102\t-84.8749\t216.5
IN\tColumbus city\t39.2093\t-85.9183\t28.2
MN\tWorthington city\t43.6310\t-95.5990\t7.5
WI\tMadison city\t43.0878\t-89.4301\t79.6
MA\tBoston city\t42.3388\t-71.0184\t48.3
NY\tNew York city\t40.6627\t-73.9387\t300.4
CO\tDenver city\t39.7619\t-104.8811\t153.1
GA\tAtlanta city\t33.7629\t-84.4227\t135.7
TX\tAustin city\t30.3005\t-97.7522\t320.5
WA\tRedmond city\t47.6762\t-122.1166\t16.6
"""
HOME = {"home": "Columbus, OH", "radius_miles": 25}


class Read(WithPlaces):
    places = PLACES

    def kind(self, location, workplace="", cfg=None, **settings):
        return score.classify_location(location, workplace, cfg or config(**settings))

    def table(self, want, rows, workplace="", **settings):
        for row in rows:
            with self.subTest(row, **settings):
                self.assertEqual(self.kind(row, workplace, **settings), want)


class EachTownWithItsOwnState(Read):
    """#762: a town took the state of another town in the same list."""
    FAR = ("Columbus, GA / Cleveland, OH", "Columbus, IN / Cleveland, OH", "Cleveland, OH, Worthington, MN", "Columbus, GA; Cleveland, OH",
           "Cleveland, OH, Columbus, GA", "Columbus, GA and Cleveland, OH")
    NEAR = ("Columbus, OH / Cleveland, OH", "Cleveland, OH, Columbus, OH", "Worthington, OH, Worthington, MN", "Columbus, Ohio", "OH - Columbus",
            "US, OH, Columbus", "US-OH-Columbus", "United States, Ohio, Columbus", "Hybrid, OH, Columbus", "Ohio (Columbus)")

    def test_a_town_beside_another_state_isnt_yours(self):
        for settings in (HOME, {"places": ["Columbus, OH"]}):
            self.table("out", self.FAR, **settings)
            self.table("local", self.NEAR, **settings)

    def test_miles_come_only_from_a_place_that_makes_the_job_local(self):
        cfg = config(home="Madison, WI", radius_miles=25, places=["Madison, WI"])
        location = "US, TX, Austin | US, WI, Remote | US, WA, Redmond"
        kind = self.kind(location, cfg=cfg)
        self.assertEqual((kind, score.miles(location, kind, cfg)), ("remote", None))
        both = "Austin, TX | Madison, WI"
        self.assertEqual((self.kind(both, cfg=cfg), score.miles(both, "local", cfg)), ("local", 0.0))
        self.assertGreater(score.miles("Austin, TX", "out", cfg), 900)

    def test_a_place_your_pattern_makes_local_shows_its_own_miles(self):
        cfg = config(home="Madison, WI", radius_miles=25, local=["redmond"])
        location = "Boston, MA | Redmond, WA"
        self.assertEqual(self.kind(location, cfg=cfg), "local")
        self.assertEqual(score.miles(location, "local", cfg), score.miles("Redmond, WA", "local", cfg))

    def test_a_long_place_is_read_only_so_far(self):
        with mock.patch.object(nearby, "towns_beside", wraps=nearby.towns_beside) as beside:
            nearby.towns_and_states("Columbus, GA / Cleveland, OH | " * 20_000)
        self.assertLess(beside.call_count, nearby.MAX_READ)


class Workplace(Read):
    """#763: a board's own words for where the work is done."""
    KINDS = (("remote", ("remote", "Fully Remote", "100% remote", "Remote - US", "Remote Eligible", "Work from home", "Virtual", "Telecommute",
                         "Remote or hybrid", "fully_remote")),
             ("hybrid", ("Hybrid", "Hybrid remote", "Partially remote", "50% remote", "Remote 2 days a week", "Occasionally remote")),
             ("onsite", ("Not remote", "Non-Remote", "Non-remote posting", "No remote work", "Remote: No", "On-site", "OnSite", "In office",
                         "Not eligible for remote", "Remote ineligible")),
             ("", ("", "Flexible", "Unspecified", "Full time")))

    def test_each_wording(self):
        for want, rows in self.KINDS:
            for said in rows:
                with self.subTest(said):
                    self.assertEqual(sources.Posting("lever:x", "1", "Initech", "Engineer", "Austin, TX", said).workplace, want)
                    self.assertEqual(self.kind("Austin, TX", said, **HOME), "remote" if want == "remote" else "out")

    def test_a_fully_remote_workday_hit_in_a_far_town_has_its_text_fetched(self):
        def read(said):
            hits = {"/job/1": {"title": "Senior AI Engineer", "locationsText": "Austin, TX", "remoteType": said}}
            with (mock.patch.object(sources, "workday_search", return_value=hits), mock.patch.object(sources, "workday_near", return_value=({}, True)),
                  mock.patch.object(sources, "workday_detail", side_effect=lambda spec, company, path: "fetched")):
                spec = {"name": "Contoso", "wd": "wd1", "site": "Ext"}
                return discover._fetch_one(("workday", "contoso", spec), config(**HOME), set(), set(), float("inf"))["postings"]
        self.assertEqual(read("Fully Remote"), ["fetched"])
        for said in ("Not remote", "Hybrid", ""):
            with self.subTest(said):
                self.assertNotEqual(read(said), ["fetched"])


class FarOnlyWhenAllOfItIs(Read):
    UNCLEAR = ("", "3 Locations", "Multiple Locations", "Various Locations", "Several Locations", "Multiple", "United States", "USA", "Nationwide",
               "United States of America", "Columbus", "Greater Columbus", "Ohio", "Austin, TX | 3 locations", "Boston, MA +2 more",
               "Austin, TX | Columbus")
    FAR = ("Austin, TX", "Multiple Locations, Germany", "Germany", "Berlin, Germany", "Canada", "Texas", "Austin, TX | Berlin, Germany",
           "Boston, MA & New York, NY", "Austin", "Remote - Germany", "Dublin")

    def test_a_place_that_leaves_it_open_is_unclear(self):
        self.table("unknown", self.UNCLEAR, **HOME)
        self.table("out", self.FAR, **HOME)

    def test_an_unclear_place_is_neither_marked_nor_marked_down(self):
        for relocate in (False, True):
            for location in self.UNCLEAR:
                with self.subTest(location, relocate=relocate):
                    cfg = config(**HOME, accept_relocation=relocate)
                    kept = score.evaluate("Senior AI Engineer", location, "", GOOD, cfg)
                    self.assertEqual((kept.keep, kept.location_kind, kept.flags), (True, "unknown", []))

    def test_home_abroad_leaves_its_own_country_open_and_not_the_us(self):
        settings = {"places": ["Berlin, Germany"]}
        self.table("unknown", ("Germany", "Multiple Locations"), **settings)
        self.table("out", ("United States", "Austin, TX"), **settings)

    def test_a_list_counts_a_town_in_it_however_its_written(self):
        for settings in ({"places": ["Boston, MA"]}, {"home": "Boston, MA", "radius_miles": 25}):
            self.table("local", ("Boston, MA +2 more", "Boston, MA & New York, NY", "New York, NY & Boston, MA", "boston, ma", "Boston, MA and 3 others"),
                       **settings)

    def test_a_preferred_city_counts_wherever_it_is_in_a_list(self):
        cfg = config(["Denver, CO"], **HOME)
        for location in ("Boston | Atlanta | Denver (United States)", "Boston, MA | Atlanta, GA | Denver, CO"):
            with self.subTest(location):
                self.assertEqual(score.kept_for_city(location, cfg), ["Denver, CO"])
                kept = score.evaluate("Principal AI Engineer", location, "", GOOD, cfg)
                self.assertEqual((kept.keep, kept.location_kind), (True, score.ELSEWHERE))
        self.assertEqual(score.kept_for_city("Boston | Atlanta | Austin (United States)", cfg), [])


class OneMove(Read):
    """#763: every far job carries one mark, one penalty and one line, whichever setting kept it."""
    KEPT = (("relocation", config(**HOME, accept_relocation=True)), ("a city", config(["Austin, TX"], **HOME)),
            ("both", config(["Austin, TX"], **HOME, accept_relocation=True)),
            ("an industry", {**config(**HOME), "promote": {"cities": [], "industry": [{"name": "Robots", "companies": ["Initech"], "anywhere": True}]}}))

    def test_whichever_setting_kept_it(self):
        for name, cfg in self.KEPT:
            with self.subTest(name):
                kept = score.evaluate("Principal AI Engineer", "Austin, TX", "", GOOD, cfg, "Initech")
                self.assertEqual((kept.keep, kept.location_kind, kept.flags), (True, score.ELSEWHERE, [score.ELSEWHERE_FLAG]))
                job = {"location_kind": kept.location_kind, "source_key": "lever:x"}
                self.assertEqual(signals.elsewhere(job, cfg)["elsewhere_points"], -signals.DEFAULT_ELSEWHERE_PENALTY)
                self.assertEqual([line for line in signals.markings(job) if "area" in line],
                                 ["- Outside the candidate's area: taking it would mean a move"])
                self.assertEqual(where._place_kind("Austin, TX", "", cfg, "Initech", "Principal AI Engineer"), score.ELSEWHERE)

    def test_marking_it_drops_none_youd_relocate_for(self):
        # Its score is what it was as a place Pyrite wasn't sure of, so the limit takes the same ones.
        cfg = self.KEPT[0][1]
        far, unclear = (score.evaluate("Senior AI Engineer", place, "", GOOD, cfg) for place in ("Austin, TX", "3 Locations"))
        self.assertEqual(far.score, unclear.score)

    def test_where_youll_work_says_why(self):
        for relocate, location, said in ((True, "Austin, TX", "you'll relocate"), (True, "Multiple Locations", "names no place"),
                                         (True, "Austin, TX | Columbus", "names your town"), (False, "United States", "names no place")):
            with self.subTest(location):
                self.assertIn(said, where._why_place(location, config(**HOME, accept_relocation=relocate)))


class ReadAgain(Base):
    """Postings left out by the older reading are read once more, so many a day."""
    CFG = config(places=["Columbus, OH"])

    def left_out(self, count, location="Multiple Locations", ts="2026-12-01T00:00:00+00:00", first=0):
        for at in range(first, first + count):
            self.conn.execute("INSERT OR REPLACE INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                              "VALUES ('lever:x', ?, 'location', ?, 'Initech', 'Senior AI Engineer', ?, '')", (str(at), ts, location))

    def read(self, day):
        with mock.patch.object(discover, "now", lambda: f"2026-12-{day:02}T09:00:00+00:00"):
            return discover._read_places_again(self.conn, self.CFG)

    def left(self):
        return self.conn.execute("SELECT count(*) FROM rejected").fetchone()[0]

    def test_so_many_a_day_until_none_is_left(self):
        most = discover.PLACES_AGAIN_A_DAY
        self.left_out(most + 5)
        self.left_out(3, "Austin, TX", first=5000)
        self.assertEqual([self.read(day) for day in (10, 10, 11, 12)], [most, 0, 5, 0])
        self.assertEqual(self.left(), 3)

    def test_one_left_out_again_isnt_read_a_third_time(self):
        most = discover.PLACES_AGAIN_A_DAY
        self.left_out(most)
        self.assertEqual(self.read(10), most)
        self.left_out(most, ts="2026-12-10T09:00:00+00:00")
        self.assertEqual([self.read(day) for day in (11, 12)], [0, 0])
        self.assertEqual(self.left(), most)

    def test_a_new_workspace_has_nothing_to_read(self):
        self.assertEqual(self.read(10), 0)
        self.assertEqual(store.get_meta(self.conn, discover.PLACES_AGAIN), "done")

    def test_a_check_of_the_boards_does_it(self):
        self.left_out(1)
        with mock.patch.object(discover, "_watchlist", return_value=[]):
            discover.run(self.conn, cfg={**support.CFG, **self.CFG})
        self.assertEqual(self.left(), 0)


if __name__ == "__main__":
    unittest.main()
