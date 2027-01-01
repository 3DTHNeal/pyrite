"""A city you name counts as its area, the towns around it included; a preferred city outside your area is kept as a
place you'd move to; and near home a role type takes titles it leaves out elsewhere. The Census list is the few places
below, so nothing is downloaded."""
import json
import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from pyrite import discover, nearby, score, signals, store

# The Census Bureau's own points and land areas, rounded. Chicago's 228 square miles put its edge about 8.5 miles out.
PLACES = """\
# Places, with their land in square miles
WI\tMadison city\t43.0878\t-89.4301\t79.6
WI\tMiddleton city\t43.1058\t-89.5048\t9.2
WI\tSun Prairie city\t43.1825\t-89.2362\t12.3
WI\tJanesville city\t42.6855\t-89.0185\t34.0
WI\tMilwaukee city\t43.0642\t-87.9673\t96.2
IL\tChicago city\t41.8376\t-87.6818\t227.7
IL\tEvanston city\t42.0463\t-87.6942\t7.8
IL\tNaperville city\t41.7492\t-88.1620\t39.1
IL\tRockford city\t42.2597\t-89.0641\t64.5
AL\tMadison city\t34.7108\t-86.7449\t30.2
"""


class WithPlaces(unittest.TestCase):
    places = PLACES

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "places.tsv").write_text(self.places, encoding="utf-8")
        patcher = mock.patch.object(nearby, "folder", lambda: self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)


def config(cities=(), run=None, tracks=None, **location):
    """A search for AI roles that need a senior word, with only the places a test gives it."""
    return {"location": {"local": [], "local_exact": [], "accept_remote": True, "accept_relocation": False,
                         "nearby_any_title": False, **location},  # test_wide_net.py has what's kept for its words alone.
            "promote": {"city_points": 10, "cities": [c if isinstance(c, dict) else {"name": c} for c in cities], "industry": []},
            "track": tracks or [{"name": "AI", "titles": ["AI", "machine learning"], "needs_level": True}],
            "scoring": {"level_top": ["principal", "staff"], "level_mid": ["senior"], "exclude_titles": ["interns?"],
                        "keywords": [["python", 10], ["agents?", 10], ["claude", 10]], "flags": []},
            "run": {"min_score": 40, "tailor_min_score": 55, **(run or {})}, "freshness": {}}


GOOD = "You'll build agents on Claude in Python."


class Area(WithPlaces):
    def kind(self, location, **settings):
        return score.classify_location(location, "", config(**settings))

    def test_a_city_s_suburbs_count_with_it(self):
        for location in ("Middleton, WI", "Sun Prairie, Wisconsin", "US-WI-Middleton", "Madison, WI",
                         "Austin, TX | Middleton, WI"):
            with self.subTest(location):
                self.assertEqual(self.kind(location, places=["Madison, WI"]), "local")
        for location in ("Milwaukee, WI", "Madison, AL", "Middleton", "Austin, TX", ""):
            with self.subTest(location):
                self.assertNotEqual(self.kind(location, places=["Madison, WI"]), "local")

    def test_a_big_city_reaches_farther_than_a_small_one(self):
        # Naperville is 25 miles from Chicago's middle, past 20 miles, and 17 from its edge.
        self.assertEqual(self.kind("Naperville, IL", places=["Chicago, IL"]), "local")
        # Janesville is 34 miles from Rockford's middle and 30 from its edge.
        self.assertEqual(self.kind("Janesville, WI", places=["Rockford, IL"]), "out")

    def test_how_far_an_area_reaches_is_yours_to_set(self):
        self.assertEqual(self.kind("Middleton, WI", places=["Madison, WI"], area_miles=0), "out")
        self.assertEqual(self.kind("Madison, WI", places=["Madison, WI"], area_miles=0), "local")
        self.assertEqual(self.kind("Janesville, WI", places=["Rockford, IL"], area_miles=40), "local")
        for bad in ("20", True, -1, nearby.MAX_AREA + 1):
            with self.subTest(bad=bad):
                self.assertTrue(nearby.problems({"location": {"area_miles": bad}}))
                self.assertEqual(nearby.area_miles({"area_miles": bad}), nearby.AREA_MILES)
        self.assertEqual(nearby.problems({"location": {"area_miles": 0}}), [])

    def test_a_place_that_is_no_one_town_has_no_area(self):
        for place in ("Wisconsin", "Madison", "Berlin, Germany", "Toronto, ON"):
            with self.subTest(place):
                self.assertEqual(self.kind("Middleton, WI", places=[place]), "local" if place == "Wisconsin" and
                                 score.your_place("Middleton, WI", config(places=[place])) else "out")

    def test_a_town_is_read_with_the_state_beside_it_and_no_other(self):
        for location, kind in (("Madison, AL / Chicago, IL", "out"), ("Chicago, IL, Madison, AL", "out"), ("Chicago, IL / Madison, WI", "local"),
                               ("WI - Middleton", "local"), ("US, WI, Middleton", "local"), ("Middleton, Dane County, WI", "local"),
                               ("IL - Chicago / AL - Madison", "out"), ("Chicago / Middleton, WI", "local")):
            with self.subTest(location):
                self.assertEqual(self.kind(location, places=["Madison, WI"]), kind)
        for location, towns in (("New York, NY", [("New York", "NY")]), ("Washington, DC", [("Washington", "DC")]),
                                ("Chicago, Illinois / Washington, DC", [("Chicago", "IL"), ("Washington", "DC")]),
                                ("New York, New York", [("New York", "NY")]), ("Wisconsin", []), ("", [])):
            with self.subTest(location):
                self.assertEqual(nearby.towns_beside(location), towns)

    def test_a_place_that_goes_on_and_on_is_read_only_so_far(self):
        many = " | ".join(["Austin, TX"] * 100 + ["Madison, WI"])
        self.assertEqual(self.kind(many, places=["Middleton, WI"]), "local")
        self.assertLess(len(nearby.towns_beside(", ".join(f"Town{n}, WI" for n in range(20000)))), 500)

    def test_a_list_kept_before_it_had_sizes_is_downloaded_again(self):
        fresh = (self.folder / "places.tsv").read_text(encoding="utf-8")
        old = "\n".join("\t".join(line.split("\t")[:4]) for line in fresh.splitlines()) + "\n"
        (self.folder / "places.tsv").write_text(old, encoding="utf-8")
        cfg = config(places=["Chicago, IL"])
        with mock.patch.object(nearby, "fetch", side_effect=nearby.Unavailable("Down.")) as fetch:
            nearby.ensure_for(config(home="Madison, WI", radius_miles=20))
            fetch.assert_not_called()
            self.assertIsNone(nearby.ensure_for(cfg))  # The old list still measures from each city's middle.
        self.assertEqual(self.kind("Naperville, IL", places=["Chicago, IL"]), "out")
        before = score.settings_used(cfg)

        when = (self.folder / "places.tsv").stat().st_mtime_ns

        def again(kind):
            (self.folder / "places.tsv").write_text(fresh + "WI\tVerona city\t42.98\t-89.53\t7.0\n", encoding="utf-8")
            os.utime(self.folder / "places.tsv", ns=(when, when))  # As Windows can write two a moment apart.
            return self.folder / "places.tsv"
        with mock.patch.object(nearby, "fetch", side_effect=again) as fetch:
            nearby.ensure_for(cfg)
            nearby.ensure_for(cfg)
        fetch.assert_called_once()
        self.assertEqual(self.kind("Naperville, IL", places=["Chicago, IL"]), "local")
        # What was left out by the old list is read again.
        self.assertNotEqual(score.settings_used(cfg), before)
        self.assertIsNone(score.settings_judged(before))

    def test_a_list_changed_within_a_tick_of_the_clock_is_read_again(self):
        # Windows can give two writes a moment apart the same time, so the time alone can't tell a new list from the old.
        file = self.folder / "places.tsv"
        when = file.stat().st_mtime_ns
        self.assertEqual(self.kind("Verona, WI", places=["Madison, WI"]), "out")
        file.write_text(PLACES + "WI\tVerona city\t42.98\t-89.53\t7.0\n", encoding="utf-8")
        os.utime(file, ns=(when, when))
        self.assertEqual(self.kind("Verona, WI", places=["Madison, WI"]), "local")

    def test_a_list_kept_before_it_had_sizes_still_measures(self):
        old = "\n".join("\t".join(line.split("\t")[:4]) for line in PLACES.splitlines()) + "\n"
        (self.folder / "places.tsv").write_text(old, encoding="utf-8")
        self.assertEqual(self.kind("Middleton, WI", places=["Madison, WI"]), "local")
        self.assertEqual(self.kind("Naperville, IL", places=["Chicago, IL"]), "out")

    def test_san_francisco_is_on_land_wherever_the_list_puts_it(self):
        # As the 2024 and 2025 lists have it, out by the Farallon Islands.
        (self.folder / "places.tsv").write_text(PLACES + "CA\tSan Francisco city\t37.72724\t-123.03223\t46.9\nCA\tOakland city\t37.76980\t-122.22560\t55.9\n", encoding="utf-8")
        found = nearby.points("San Francisco", "CA")[0]
        self.assertLess(nearby.miles(found, (37.7793, -122.4193)), 1)
        self.assertEqual(nearby.town_shown("CA", found), "San Francisco, CA")
        self.assertEqual(self.kind("Oakland, CA", places=["San Francisco, CA"]), "local")

    def test_the_land_is_kept_when_the_list_has_it(self):
        row = {"USPS": "WI", "NAME": "Madison city", "INTPTLAT": "43.0878", "INTPTLONG": "-89.4301"}
        self.assertEqual(nearby._trim("place", [{**row, "ALAND_SQMI": "79.6"}]), ["WI\tMadison city\t43.08780\t-89.43010\t79.60"])
        for missing in ({}, {"ALAND_SQMI": "?"}, {"ALAND_SQMI": "-3"}):
            with self.subTest(missing):
                self.assertEqual(nearby._trim("place", [{**row, **missing}]), ["WI\tMadison city\t43.08780\t-89.43010"])

    def test_the_list_is_downloaded_for_a_city_you_name(self):
        (self.folder / "places.tsv").unlink()
        for cfg, wanted in ((config(places=["Madison, WI"]), True), (config(cities=["Chicago, IL"]), True), (config(), False),
                            (config(places=["Wisconsin"], cities=["Chicago"]), False),
                            (config(places=["Madison, WI"], area_miles=0), False)):
            with self.subTest(cfg["location"]), mock.patch.object(nearby, "ensure", side_effect=nearby.Unavailable("It was down")) as ensure:
                said = nearby.ensure_for(cfg)
                self.assertEqual(ensure.called, wanted)
                self.assertEqual(bool(said), wanted)
                self.assertEqual(nearby.waiting(cfg), wanted)


class Moving(WithPlaces):
    def judged(self, title, location, description=GOOD, **settings):
        return score.evaluate(title, location, "", description, config(**settings), "Initech")

    def test_a_preferred_city_and_its_suburbs_are_kept_outside_your_area(self):
        for location in ("Chicago, IL", "Evanston, IL", "Chicago, Illinois, United States"):
            with self.subTest(location):
                verdict = self.judged("Senior AI Engineer", location, cities=["Chicago, IL"])
                self.assertTrue(verdict.keep)
                self.assertEqual((verdict.location_kind, verdict.flags), (score.ELSEWHERE, [score.ELSEWHERE_FLAG]))
                self.assertIn("outside your area, kept for Chicago, IL +0", verdict.reasons)
        for location in ("Milwaukee, WI", "Chicago Heights", "Austin, TX"):
            with self.subTest(location):
                self.assertEqual(self.judged("Senior AI Engineer", location, cities=["Chicago, IL"]).reason, "location")

    def test_a_city_that_could_be_any_state_s_keeps_nothing(self):
        self.assertEqual(self.judged("Senior AI Engineer", "Chicago, IL", cities=["Chicago"]).reason, "location")
        # A pattern says which you mean.
        self.assertTrue(self.judged("Senior AI Engineer", "Chicago, IL", cities=[{"name": "Chicago", "match": r"chicago,?\s*il"}]).keep)

    def test_moving_asks_for_a_better_score(self):
        # 25 for the title, 5 for senior, 10 for Python: enough near home, and not to move for.
        weak = "Some Python."
        self.assertEqual(self.judged("Senior AI Engineer", "Chicago, IL", weak, cities=["Chicago, IL"]).reason, "score")
        self.assertTrue(self.judged("Senior AI Engineer", "Madison, WI", weak, cities=["Chicago, IL"], places=["Madison, WI"]).keep)
        self.assertTrue(self.judged("Senior AI Engineer", "Chicago, IL", weak, cities=["Chicago, IL"],
                                    run={"relocate_min_score": 40}).keep)
        self.assertEqual(self.judged("Senior AI Engineer", "Chicago, IL", cities=["Chicago, IL"],
                                     run={"relocate_min_score": 90}).reason, "score")

    def test_an_industry_kept_anywhere_is_not_held_to_it(self):
        cfg = config(cities=["Chicago, IL"])
        cfg["promote"]["industry"] = [{"name": "Robots", "companies": ["Initech"], "anywhere": True}]
        verdict = score.evaluate("Senior AI Engineer", "Chicago, IL", "", "Some Python.", cfg, "Initech")
        self.assertTrue(verdict.keep)

    def test_the_points_for_a_city_go_to_its_suburbs_too(self):
        cfg = config(cities=[{"name": "Chicago, IL", "points": 25}])
        for location, points in (("Chicago, Illinois", 25), ("Evanston, IL", 25), ("Milwaukee, WI", 0)):
            with self.subTest(location):
                self.assertEqual(score.promotion({"location": location}, cfg)[0], points)

    def test_a_posting_in_several_of_your_cities_names_the_one_that_counts(self):
        # #864: each made a chip on its row, its card and its panel, though only one gives points.
        near = ["Middleton, WI", "Sun Prairie, WI", "Madison, WI"]
        evanston = {"name": "Evanston, IL", "points": 25}
        for location, cities, one, points in (
                ("Madison, WI", near, "Madison, WI", 10),
                ("Middleton, Wisconsin", near, "Middleton, WI", 10),
                ("Madison, WI", [*near[:2], {"name": "Dane County", "match": "madison|verona", "points": 5}], "Middleton, WI", 10),
                # The most points win, even over the city it's in.
                ("Chicago, IL", ["Chicago, IL", evanston], "Evanston, IL", 25),
                ("Chicago, IL", ["Chicago, IL", {**evanston, "points": 10}], "Chicago, IL", 10),
                # In neither, so the nearest: Evanston is 14 miles from Chicago's middle and 33 from Naperville's.
                ("Evanston, IL", ["Naperville, IL", "Chicago, IL"], "Chicago, IL", 10),
                # It names both, and is as near to one as the other: the first on your list.
                ("Madison, WI; Middleton, WI", near, "Middleton, WI", 10),
                # Without a state it still names yours.
                ("Chicago", ["Naperville, IL", "Chicago, IL"], "Chicago, IL", 10),
                # A pattern's place has no point on the map to measure from.
                ("Sun Prairie, WI", [{"name": "Dane County", "match": "prairie"}, "Sun Prairie, WI"], "Sun Prairie, WI", 10),
                ("Milwaukee, WI", near, None, 0)):
            with self.subTest(location=location, cities=cities):
                cfg = config(cities=cities)
                gained, names, reasons, too = score.promotion({"location": location}, cfg)
                self.assertEqual((gained, names, reasons), (points, [one], [f"Preferred city {one} +{points}"]) if one else (0, [], []))
                # Settings counts a posting under each city it's in the area of, as before.
                self.assertEqual(sorted([*names, *too]), sorted(c["name"] for c in score.preferred_cities(location, cfg)))

    def test_it_ranks_under_the_same_job_near_home_until_its_a_strong_fit(self):
        cfg = config(cities=["Chicago, IL"], places=["Madison, WI"])
        far = signals.elsewhere({"location_kind": score.ELSEWHERE, "source_key": "lever:x"}, cfg)
        self.assertLess(far["elsewhere_points"], 0)
        strong = signals.elsewhere({"location_kind": score.ELSEWHERE, "source_key": "lever:x", "fit": "strong"}, cfg)
        self.assertEqual(strong["elsewhere_points"], 0)

    def test_a_city_named_without_its_state_may_be_yours(self):
        for location in ("Chicago", "Greater Chicago Area", "Chicago HQ", "Chicago, United States"):
            with self.subTest(location):
                self.assertEqual(self.judged("Senior AI Engineer", location, cities=["Chicago, IL"]).location_kind, score.ELSEWHERE)
                self.assertEqual(score.promotion({"location": location}, config(cities=["Chicago, IL"]))[0], 10)
        self.assertFalse(self.judged("Senior AI Engineer", "Evanston", cities=["Chicago, IL"]).keep)

    def test_a_pattern_or_a_remote_role_keeps_nothing_you_ruled_out(self):
        cambridge = config(cities=[{"name": "Cambridge", "match": "cambridge"}])
        self.assertTrue(score.kept_for_city("Cambridge, MA", cambridge))
        self.assertFalse(score.kept_for_city("Cambridge, United Kingdom", cambridge))
        for name in ("Toronto, Canada", "Berlin, Germany"):
            self.assertTrue(score.kept_for_city(name, config(cities=[name])), name)
        no_remote = config(cities=["Chicago, IL"], accept_remote=False)
        self.assertFalse(score.evaluate("Senior AI Engineer", "Chicago, IL", "remote", GOOD, no_remote, "Initech").keep)
        self.assertFalse(discover._is_candidate("Senior AI Engineer", "Chicago, IL", no_remote, "remote"))
        self.assertTrue(discover._is_candidate("Senior AI Engineer", "Chicago, IL", no_remote, "onsite"))

    def test_a_job_abroad_in_a_namesake_stays_out(self):
        self.assertEqual(self.judged("Senior AI Engineer", "Madison, Canada", cities=["Madison, WI"]).reason, "location")


class NearHome(WithPlaces):
    def judged(self, title, location, **settings):
        return score.evaluate(title, location, settings.pop("workplace", ""), GOOD,
                              config(places=["Madison, WI"], cities=["Chicago, IL"], **settings), "Initech")

    def test_a_title_with_no_senior_word_is_kept_near_home_and_in_a_preferred_city(self):
        for location in ("Madison, WI", "Middleton, WI", "Evanston, IL"):
            with self.subTest(location):
                verdict = self.judged("AI Integration Engineer", location)
                self.assertTrue(verdict.keep)
                self.assertEqual(verdict.track, "AI")
                self.assertIn("no senior word, taken for its place +0", verdict.reasons)
        for location in ("Austin, TX", ""):
            with self.subTest(location):
                self.assertEqual(self.judged("AI Integration Engineer", location).reason, "title")
        self.assertEqual(self.judged("AI Intern", "Madison, WI").reason, "title")  # Never these titles still are.

    def test_it_scores_under_the_senior_one(self):
        self.assertLess(self.judged("AI Engineer", "Madison, WI").score, self.judged("Senior AI Engineer", "Madison, WI").score)

    def test_it_can_be_turned_off(self):
        self.assertEqual(self.judged("AI Engineer", "Madison, WI", nearby_any_level=False).reason, "title")

    def test_a_role_type_that_takes_the_title_as_it_is_comes_first(self):
        tracks = [{"name": "AI", "titles": ["AI"], "needs_level": True}, {"name": "Product", "titles": ["product manager"]}]
        self.assertEqual(self.judged("AI Product Manager", "Madison, WI", tracks=tracks).track, "Product")
        self.assertEqual(self.judged("Senior AI Product Manager", "Madison, WI", tracks=tracks).track, "AI")

    def test_a_role_type_can_be_for_your_area_alone(self):
        tracks = [{"name": "AI", "titles": ["AI"], "needs_level": True},
                  {"name": "Software near home", "titles": ["software"], "needs_level": True, "local_only": True}]
        self.assertEqual(self.judged("Senior Software Engineer", "Middleton, WI", tracks=tracks).track, "Software near home")
        # Your own town with no state is as near as Pyrite can tell.
        self.assertEqual(self.judged("Senior Software Engineer", "Madison", tracks=tracks).track, "Software near home")
        for location in ("Remote - US", "Chicago, IL", "Austin, TX"):
            with self.subTest(location):
                self.assertEqual(self.judged("Senior Software Engineer", location, tracks=tracks).reason, "title")

    def test_the_listing_is_read_in_full_only_when_it_may_be_kept(self):
        cfg = config(places=["Madison, WI"], cities=["Chicago, IL"])
        for title, location, wanted in (("AI Engineer", "Middleton, WI", True), ("AI Engineer", "Evanston, IL", True),
                                        ("AI Engineer", "Austin, TX", False), ("Senior AI Engineer", "Austin, TX", False),
                                        ("AI Engineer", "Remote - US", True), ("Senior AI Engineer", "Remote - US", True),
                                        ("AI Engineer", "3 Locations", True), ("Accountant", "Madison, WI", False)):
            with self.subTest(title=title, location=location):
                self.assertEqual(discover._is_candidate(title, location, cfg), wanted)


class ReadAgain(WithPlaces):
    def setUp(self):
        super().setUp()
        self.conn = store.connect(self.folder / "test.db")
        self.addCleanup(self.conn.close)

    def left_out(self, *rows):
        for at, (reason, title, location) in enumerate(rows):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                              "VALUES ('lever:x', ?, ?, '2026-12-01', 'Initech', ?, ?, '')", (str(at), reason, title, location))

    def still_out(self):
        return {row[0] for row in self.conn.execute("SELECT title || ' ' || location FROM rejected")}

    ROWS = (("title", "AI Engineer", "Middleton, WI"), ("location", "Senior AI Engineer", "Evanston, IL"),
            ("title", "Accountant", "Madison, WI"), ("location", "Senior AI Engineer", "Austin, TX"))

    def test_postings_left_out_by_the_older_rules_are_read_again_once(self):
        cfg = config(places=["Madison, WI"], cities=["Chicago, IL"])
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.AREA_VERSION - 1))
        store.set_meta(self.conn, discover.LEFT_OUT_SETTINGS, score.settings_used(cfg))
        self.left_out(*self.ROWS)
        discover._read_newer_scoring(self.conn, cfg)
        self.assertEqual(self.still_out(), {"Accountant Madison, WI", "Senior AI Engineer Austin, TX"})
        self.left_out(self.ROWS[0])
        discover._read_newer_scoring(self.conn, cfg)
        self.assertIn("AI Engineer Middleton, WI", self.still_out())

    def test_naming_a_city_reads_its_postings_again(self):
        store.set_meta(self.conn, discover.LEFT_OUT_SETTINGS, score.settings_used(config(places=["Madison, WI"])))
        self.left_out(*self.ROWS[1:])
        self.assertEqual(discover._let_in_again(self.conn, config(places=["Madison, WI"], cities=["Chicago, IL"])), 1)
        self.assertNotIn("Senior AI Engineer Evanston, IL", self.still_out())

    def test_a_title_taken_near_home_waits_for_the_list_too(self):
        cfg = config(places=["Madison, WI"])
        rows = [{"title": title, "location": place, "company": "Initech", "description": GOOD}
                for title, place in (("AI Engineer", "Middleton, WI"), ("Accountant", "Middleton, WI"), ("AI Engineer", "Remote - US"))]
        self.assertFalse(any(discover._unmeasured_place("title", row, cfg) for row in rows))
        (self.folder / "places.tsv").unlink()
        self.assertEqual([discover._unmeasured_place("title", row, cfg) for row in rows], [True, False, False])

    def test_a_city_given_only_as_a_pattern_adds_its_points(self):
        # #900: it raised KeyError for the name it hasn't got.
        points, _, reasons, _ = score.promotion({"location": "Denver, CO", "company": "Initech", "title": "Engineer"},
                                                config(cities=[{"match": "denver"}]))
        self.assertEqual((points, reasons), (10, ["Preferred city denver +10"]))

    def test_a_city_s_points_alone_rescore_nothing(self):
        cheap, dear = (config(cities=[{"name": "Chicago, IL", "points": n}]) for n in (5, 50))
        self.assertEqual(score.settings_key(cheap), score.settings_key(dear))
        self.assertNotEqual(score.settings_key(cheap), score.settings_key(config()))
        self.assertEqual(score.settings_judged(score.settings_used(dear))["promote"]["cities"], [{"name": "Chicago, IL"}])
        json.loads(score.settings_used(dear))


if __name__ == "__main__":
    unittest.main()
