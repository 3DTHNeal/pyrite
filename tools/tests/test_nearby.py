"""Miles from home: reading a posting's place, finding it on the Census Bureau's list, and the distance that makes it
local. The list is the few places support.py writes into the test workspace, so nothing is downloaded."""
import io
import tempfile
import unittest
import unittest.mock as mock
import urllib.error
import zipfile
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import nearby, score, words

HOME = {"home": "Madison, WI", "radius_miles": 25}


def config(**location):
    """A search with nothing local but what home and the radius make so."""
    return {"location": {"local": [], "local_exact": [], "accept_remote": True, "accept_relocation": False, **location}}


class NoList(unittest.TestCase):
    """A workspace whose Census list hasn't been downloaded."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patcher = mock.patch.object(nearby, "folder", lambda: self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)


class Reading(unittest.TestCase):
    def test_a_place_is_read_as_its_town_and_state(self):
        for location, first in (
            ("Madison, WI", ("Madison", "WI")),
            ("Madison, Wisconsin", ("Madison", "WI")),
            ("Madison WI 53703", ("Madison", "WI")),
            ("Madison, WI 53703, United States", ("Madison", "WI")),
            ("US-WI-Madison", ("Madison", "WI")),
            ("USA - WI - Madison", ("Madison", "WI")),
            ("Wisconsin - Madison", ("Madison", "WI")),
            ("Hybrid - Middleton, WI", ("Middleton", "WI")),
            ("Greater Madison Area, WI", ("Madison", "WI")),
            ("Tulsa, OK", ("Tulsa", "OK")),  # OK is a state, not a word to drop.
            ("Winston-Salem, NC", ("Winston-Salem", "NC")),  # A dash between letters is part of the name.
        ):
            with self.subTest(location):
                self.assertEqual(nearby.towns_and_states(location)[0], first)

    def test_every_place_a_posting_names_is_read(self):
        found = nearby.towns_and_states("Madison, WI | Chicago, IL; Rockford, IL or Fitchburg, WI")
        for pair in (("Madison", "WI"), ("Chicago", "IL"), ("Rockford", "IL"), ("Fitchburg", "WI")):
            self.assertIn(pair, found)

    def test_a_town_without_its_state_is_not_guessed(self):
        for location in ("Madison", "Remote", "", "United States", "Anywhere in the US", "in Madison"):
            with self.subTest(location):
                self.assertEqual(nearby.towns_and_states(location), [])

    def test_the_towns_a_place_names_are_read_with_their_state_where_it_has_one(self):
        self.assertEqual(nearby.towns("Hybrid - Madison, Wisconsin | Toronto, ON, Canada"), [("madison", "WI"), ("toronto", "")])
        for location in ("Remote - US", "Remote (Wisconsin)", "United States", ""):
            with self.subTest(location):
                self.assertEqual(nearby.towns(location), [])
        self.assertTrue(nearby.same_town("Madison, WI 53703", "US-WI-Madison"))
        self.assertTrue(nearby.same_town("Madison", "Madison, AL"))
        self.assertFalse(nearby.same_town("Madison, WI", "Madison, AL"))
        self.assertFalse(nearby.same_town("Madison, WI", "Toronto, Ontario"))

    def test_a_town_is_the_same_however_a_board_spells_it(self):
        # How boards commonly write a town you wrote another way (#327).
        for yours, theirs in (("Madison, WI", "Hybrid in Madison, WI"), ("Austin, TX", "Onsite in Austin, Texas"),
                              ("Washington, DC", "Washington, D.C."), ("Washington, DC", "Washington D.C."),
                              ("Washington, DC", "Washington, District of Columbia"),
                              ("New York, NY", "New York City, NY"), ("New York, NY", "NYC"),
                              ("San Francisco, CA", "San Francisco Bay Area"), ("San Francisco, CA", "SF Bay Area")):
            with self.subTest(yours=yours, theirs=theirs):
                self.assertTrue(nearby.same_town(yours, theirs))
                self.assertTrue(nearby.same_town(theirs, yours))
        # Still another city, however it's written.
        for yours, theirs in (("Madison, WI", "Hybrid in Toronto, ON"), ("Washington, DC", "Seattle, Washington"),
                              ("New York, NY", "Brooklyn Park, MN"), ("San Francisco, CA", "Green Bay Area, WI"),
                              ("Jersey City, NJ", "Jersey, NJ")):
            with self.subTest(yours=yours, theirs=theirs):
                self.assertFalse(nearby.same_town(yours, theirs))
        self.assertEqual(nearby.towns_and_states("Hybrid in Madison, WI")[0], ("Madison", "WI"))
        self.assertEqual(nearby.towns_and_states("Washington, D.C.")[0], ("Washington", "DC"))
        # "in" and a country name no town.
        for location in ("Remote in US", "Remote in the United States", "Based in the U.S."):
            with self.subTest(location):
                self.assertEqual(nearby.towns(location), [])

    def test_names_are_compared_the_way_people_write_them(self):
        self.assertEqual(nearby.normalize("Saint Louis"), nearby.normalize("St. Louis"))
        self.assertEqual(nearby.normalize("Ft. Wayne"), "fort wayne")
        self.assertEqual(nearby.normalize("Mt. Pleasant"), "mount pleasant")
        self.assertEqual(nearby.normalize("Cañon City"), "canon city")
        self.assertEqual(nearby.names("Madison city"), ["madison", "madison city"])
        self.assertEqual(nearby.names("Waunakee village")[0], "waunakee")
        self.assertEqual(nearby.names("Fitchburg CDP")[0], "fitchburg")
        self.assertIn("nashville", nearby.names("Nashville-Davidson metropolitan government (balance)"))

    def test_the_census_bureau_s_odd_names_are_read_as_people_write_them(self):
        # Each is written so on the Census Bureau's own list.
        for raw, written in (
            ("San Buenaventura (Ventura) city", "ventura"),  # The name in brackets is the one people use,
            ("San Buenaventura (Ventura) city", "san buenaventura"),  # and the other still counts.
            ("Macon-Bibb County", "macon"),  # A city and county governed as one.
            ("Hartsville/Trousdale County", "hartsville"),
            ("Louisville/Jefferson County metro government (balance)", "louisville"),
            ("Lynchburg, Moore County metropolitan government", "lynchburg"),  # The part before a comma.
            ("Islamorada, Village of Islands village", "islamorada"),
            ("DeForest village", "deforest"),
            ("La Crosse city", "lacrosse"),  # Run together, as some write it.
        ):
            with self.subTest(raw=raw, written=written):
                self.assertIn(written, nearby.names(raw))
        butte = nearby.names("Butte-Silver Bow (balance)")
        self.assertEqual(butte[0], "butte silver bow")  # "(balance)" isn't another name, only the city's part.
        self.assertIn("butte", butte)


class OddNames(NoList):
    def test_a_town_is_found_however_its_name_is_spaced_or_known(self):
        (self.folder / "places.tsv").write_text(
            "# Places as the Census Bureau writes them\n"
            "WI\tDeForest village\t43.2460\t-89.3449\nWI\tLa Crosse city\t43.8241\t-91.2268\n"
            "NY\tNew York city\t40.6635\t-73.9387\nHI\tUrban Honolulu CDP\t21.3245\t-157.8459\n"
            "CA\tSan Buenaventura (Ventura) city\t34.2678\t-119.2542\nGA\tMacon-Bibb County\t32.8076\t-83.6957\n",
            encoding="utf-8")
        for town, state in (("De Forest", "WI"), ("DeForest", "WI"), ("LaCrosse", "WI"), ("La Crosse", "WI"),
                            ("Brooklyn", "NY"), ("The Bronx", "NY"), ("Honolulu", "HI"), ("Ventura", "CA"), ("Macon", "GA")):
            with self.subTest(town):
                self.assertTrue(nearby.points(town, state))
        self.assertEqual(nearby.points("Brooklyn", "NY"), nearby.points("New York", "NY"))
        self.assertFalse(nearby.points("Brooklyn", "WI"))  # An alias holds in its own state only.


class Distances(unittest.TestCase):
    def test_miles_are_as_the_crow_flies(self):
        self.assertEqual(nearby.miles((43.0878, -89.4301), (43.0878, -89.4301)), 0)
        # A degree of latitude is about 69 miles anywhere.
        self.assertAlmostEqual(nearby.miles((43, -89), (44, -89)), 69.1, delta=0.2)

    def test_a_town_near_home_is_within_the_radius_and_one_far_off_is_not(self):
        self.assertAlmostEqual(nearby.distance("Middleton, WI", HOME), 4, delta=1)
        for location in ("Middleton, WI", "Sun Prairie, Wisconsin", "US-WI-Verona", "Stoughton, WI 53589"):
            with self.subTest(location):
                self.assertTrue(nearby.within(location, HOME))
        for location in ("Janesville, WI", "Rockford, IL", "Chicago, IL", "Milwaukee, WI"):
            with self.subTest(location):
                self.assertFalse(nearby.within(location, HOME))
        self.assertTrue(nearby.within("Janesville, WI", {**HOME, "radius_miles": 40}))

    def test_the_state_tells_namesakes_apart(self):
        self.assertGreater(nearby.distance("Madison, AL", HOME), 500)
        self.assertEqual(nearby.distance("Madison, WI", HOME), 0)

    def test_the_nearest_place_a_posting_names_counts(self):
        self.assertAlmostEqual(nearby.distance("Chicago, IL | Middleton, WI", HOME), 4, delta=1)
        self.assertTrue(nearby.within("Chicago, IL or Middleton, WI", HOME))

    def test_census_names_are_found_as_people_write_them(self):
        far = {"home": "Madison, WI", "radius_miles": 250}
        for location in ("Saint Louis, MO", "St. Louis, Missouri", "Boise, ID", "Nashville, TN", "New York, NY",
                         "Washington, DC", "Winston-Salem, NC"):
            with self.subTest(location):
                self.assertIsNotNone(nearby.distance(location, far))

    def test_a_place_not_on_the_list_or_without_a_state_is_not_measured(self):
        for location in ("Springfield", "Gotham, WI", "Remote", "", "Toronto, ON"):
            with self.subTest(location):
                self.assertIsNone(nearby.distance(location, HOME))
                self.assertFalse(nearby.within(location, HOME))

    def test_nothing_is_within_without_both_home_and_miles(self):
        self.assertFalse(nearby.within("Middleton, WI", {"home": "Madison, WI"}))
        self.assertFalse(nearby.within("Middleton, WI", {"radius_miles": 25}))
        self.assertIsNone(nearby.distance("Middleton, WI", {"radius_miles": 25}))

    def test_the_radius_is_a_number_of_miles_in_range(self):
        for value in (True, 0, -5, 251, "25", None, float("nan")):
            with self.subTest(value):
                self.assertIsNone(nearby.radius({"radius_miles": value}))
        self.assertEqual(nearby.radius({"radius_miles": 25}), 25.0)
        self.assertEqual(nearby.radius({"radius_miles": 12.5}), 12.5)

    def test_home_can_be_a_zip_code(self):
        loc = {"home": "53562", "radius_miles": 10}
        self.assertEqual(nearby.home(loc)["label"], "ZIP code 53562")
        self.assertEqual(nearby.home_state(loc), "WI")  # From the place nearest it, since a ZIP code names no state.
        self.assertTrue(nearby.within("Madison, WI", loc))
        self.assertFalse(nearby.within("Stoughton, WI", loc))
        self.assertIsNone(nearby.home({"home": "99999"}))

    def test_home_is_found_as_a_town_and_its_state(self):
        self.assertEqual(nearby.home(HOME)["label"], "Madison, WI")
        self.assertEqual(nearby.home({"home": "Springfield, Illinois"})["state"], "IL")
        self.assertIsNone(nearby.home({"home": "Gotham, WI"}))
        self.assertIsNone(nearby.home({}))

    def test_the_towns_near_home_are_listed_nearest_first_without_home_itself(self):
        near = nearby.towns_near(HOME)
        names = [town["name"] for town in near["towns"]]
        self.assertEqual(names[0], "Middleton")
        self.assertNotIn("Madison", names)
        self.assertNotIn("Janesville", names)
        self.assertEqual(near["count"], 7)  # The towns around Madison, not Madison itself.
        self.assertEqual([town["miles"] for town in near["towns"]], sorted(town["miles"] for town in near["towns"]))
        self.assertEqual(len(nearby.towns_near(HOME, limit=2)["towns"]), 2)
        self.assertIsNone(nearby.towns_near({"home": "Madison, WI"}))
        # Each is named without what kind of place the Census Bureau calls it.
        far = nearby.towns_near({"home": "Madison, WI", "radius_miles": 250}, limit=50)["towns"]
        self.assertIn("Waunakee", [town["name"] for town in far])
        self.assertNotIn("Nashville-Davidson", [town["name"] for town in far])
        nashville = nearby.towns_near({"home": "Nashville, TN", "radius_miles": 250}, limit=50)
        self.assertEqual(nashville["count"], 1)  # Madison, Alabama.
        self.assertEqual([(town["name"], town["state"]) for town in nashville["towns"]], [("Madison", "AL")])
        nearer = nearby.towns_near({"home": "Madison, AL", "radius_miles": 250}, limit=50)["towns"]
        self.assertEqual([town["name"] for town in nearer], ["Nashville-Davidson"])


class WithoutTheList(NoList):
    def test_home_itself_is_local_by_name_while_nothing_is_measured(self):
        # #333: with the list missing, your own home town isn't dropped for want of miles.
        cfg = config(**HOME)
        for location in ("Madison, WI", "Madison, Wisconsin", "Hybrid in Madison, WI 53703", "US-WI-Madison"):
            with self.subTest(location):
                self.assertEqual(score.classify_location(location, "", cfg), "local")
        for location in ("Madison, AL", "Middleton, WI"):
            with self.subTest(location):
                self.assertEqual(score.classify_location(location, "", cfg), "out")
        self.assertEqual(score.classify_location("Madison", "", cfg), "unknown")  # Kept, since it may well be yours (#695).
        # Home without the miles makes nothing local, nor does a home written as a ZIP code say which town it is.
        self.assertEqual(score.classify_location("Madison, WI", "", config(home="Madison, WI")), "out")
        self.assertEqual(score.classify_location("Madison, WI", "", config(home="53703", radius_miles=25)), "out")

    def test_without_the_list_nothing_is_measured_and_nothing_is_downloaded(self):
        self.assertFalse(nearby.have("place"))
        self.assertIsNone(nearby.distance("Middleton, WI", HOME))
        self.assertIsNone(nearby.home(HOME))
        self.assertEqual(score.classify_location("Middleton, WI", "", config(**HOME)), "out")
        self.assertFalse(nearby.have("place"))

    def test_the_state_home_is_in_is_known_before_the_list_is_here(self):
        self.assertEqual(nearby.home_state(HOME), "WI")
        self.assertEqual(nearby.home_state({"home": "Springfield, Illinois"}), "IL")
        self.assertIsNone(nearby.home_state({"home": "53703"}))
        self.assertIsNone(nearby.home_state({}))

    def test_ensuring_the_list_says_why_it_could_not_be_had(self):
        cfg = config(**HOME)
        self.assertIn("Distances from home weren't measured", nearby.ensure_for(cfg))
        # #370: the network's own reason ends with no full stop, but what's said is a sentence, which the status line
        # follows with another.
        for raw, said in ((OSError("Tunnel connection failed: 403 Forbidden"),
                           "Distances from home weren't measured: Couldn't reach the Census Bureau: Tunnel connection failed: 403 Forbidden."),
                          (nearby.Unavailable("The Census Bureau answered 503."),
                           "Distances from home weren't measured: The Census Bureau answered 503.")):
            with self.subTest(said), mock.patch.object(nearby, "_download", support.NEARBY_DOWNLOAD), \
                    mock.patch.object(nearby.net, "fetch", side_effect=raw):
                self.assertEqual(nearby.ensure_for(cfg), said)
                self.assertIn(f"{said} Places were judged by name alone", words.discover(
                    {"sources": 1, "postings": 0, "new": 0, "unmeasured": nearby.ensure_for(cfg)}, []))
        # Nothing is asked for until both home and the miles are set.
        with mock.patch.object(nearby, "ensure", side_effect=AssertionError("asked")):
            self.assertIsNone(nearby.ensure_for(config(home="Madison, WI")))
            self.assertIsNone(nearby.ensure_for(config(radius_miles=25)))
            self.assertIsNone(nearby.ensure_for({}))


class Classify(unittest.TestCase):
    def test_a_town_within_the_radius_is_local(self):
        cfg = config(**HOME)
        self.assertEqual(score.classify_location("Sun Prairie, WI", "", cfg), "local")
        self.assertEqual(score.classify_location("Hybrid - Verona, Wisconsin, United States", "", cfg), "local")
        for location in ("Janesville, WI", "Chicago, IL", "Madison, AL"):
            with self.subTest(location):
                self.assertEqual(score.classify_location(location, "", cfg), "out")
        self.assertEqual(score.classify_location("Janesville, WI", "", {**cfg, "location": {**cfg["location"],
                                                                                            "accept_relocation": True}}), "unknown")

    def test_a_remote_role_open_only_to_home_state_is_open_to_you(self):
        cfg = config(**HOME)
        for location in ("Remote - WI", "Remote (Wisconsin)", "WI - Remote"):
            with self.subTest(location):
                self.assertEqual(score.classify_location(location, "", cfg), "remote")
        self.assertEqual(score.classify_location("Remote - IL", "", cfg), "out")
        # With no home, a role open to one state is no more open to you than it was.
        self.assertEqual(score.classify_location("Remote - WI", "", config()), "out")

    def test_a_named_place_still_counts_with_no_home(self):
        cfg = config(places=["Middleton, WI"])
        self.assertEqual(score.classify_location("Middleton, WI", "", cfg), "local")
        self.assertEqual(score.classify_location("Chicago, IL", "", cfg), "out")
        # Its area counts too (test_areas), unless it's set to none.
        alone = config(places=["Middleton, WI"], area_miles=0)
        self.assertEqual(score.classify_location("Sun Prairie, WI", "", alone), "out")

    def test_the_example_search_measures_from_its_home(self):
        self.assertEqual(support.CFG["location"]["home"], "Madison, WI")
        self.assertTrue(nearby.within("Fitchburg, WI", support.CFG["location"]))


class Problems(unittest.TestCase):
    def test_home_and_the_radius_are_checked_as_search_toml_holds_them(self):
        self.assertEqual(nearby.problems(config(**HOME)), [])
        self.assertEqual(nearby.problems({}), [])
        self.assertEqual(nearby.problems({"location": "x"}), [])
        self.assertIn("home under [location]", nearby.problems(config(home=53703))[0])
        for value in ("25", 0, 900, True):
            with self.subTest(value):
                self.assertIn("radius_miles under [location]", nearby.problems(config(radius_miles=value))[0])


# ---------- The download ----------

PLACE_HEADER = ["USPS", "GEOID", "ANSICODE", "NAME", "LSAD", "FUNCSTAT", "ALAND", "AWATER", "ALAND_SQMI", "AWATER_SQMI",
                "INTPTLAT", "INTPTLONG"]


def gazetteer(rows: int, separator: str = "\t", zipped: bool = True, header=PLACE_HEADER) -> bytes:
    """A Gazetteer file of so many made-up places in Wisconsin, as the Census Bureau lays one out."""
    # The last column's name comes with spaces after it in some years.
    lines = [separator.join(header) + "    "]
    for n in range(rows):
        lines.append(separator.join(["WI", f"55{n:05d}", "0", f"Testville {n} village", "47", "A", "1", "0", "1", "0",
                                     f"{43 + n / 10000:.6f}", f"{-89 - n / 10000:.6f}"]))
    text = "\n".join(lines).encode("utf-8")
    if not zipped:
        return text
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("2024_Gaz_place_national.txt", text)
    return out.getvalue()


def zip_areas(rows: int) -> bytes:
    """A Gazetteer file of so many made-up ZIP code areas, as the Census Bureau lays one out, unzipped."""
    lines = ["\t".join(("GEOID", "ALAND", "AWATER", "ALAND_SQMI", "AWATER_SQMI", "INTPTLAT", "INTPTLONG"))]
    lines += ["\t".join((f"{53000 + n:05d}", "1", "0", "1", "0", f"{43 + n / 10000:.6f}", f"{-89 - n / 10000:.6f}"))
              for n in range(rows)]
    return "\n".join(lines).encode("utf-8")


class Download(NoList):
    def test_a_file_is_read_by_its_column_names_whatever_the_separator(self):
        for separator in ("\t", "|"):
            with self.subTest(separator):
                rows = nearby.read_table(gazetteer(3, separator))
                self.assertEqual(len(rows), 3)
                self.assertEqual((rows[0]["USPS"], rows[0]["NAME"], rows[0]["INTPTLONG"]), ("WI", "Testville 0 village", "-89.000000"))
        self.assertEqual(len(nearby.read_table(gazetteer(2, zipped=False))), 2)
        self.assertEqual(nearby.read_table(b""), [])

    def test_the_newest_published_year_is_kept_trimmed(self):
        asked = []

        def download(url):
            asked.append(url)
            return None if "2025" in url else gazetteer(nearby.MIN_ROWS)
        with mock.patch.object(nearby, "_download", download):
            kept = nearby.fetch("place")
        self.assertEqual([url.split("/")[-1] for url in asked], ["2025_Gaz_place_national.zip", "2024_Gaz_place_national.zip"])
        lines = kept.read_text(encoding="utf-8").splitlines()
        self.assertIn("2024 Gazetteer", lines[0])
        self.assertEqual(lines[1], "WI\tTestville 0 village\t43.00000\t-89.00000\t1.00")
        self.assertEqual(len(lines), nearby.MIN_ROWS + 1)
        self.assertEqual(nearby.points("Testville 5", "WI"), [(43.0005, -89.0005)])
        self.assertFalse(list(self.folder.glob("*.tmp")))

    def test_a_list_that_is_not_what_it_should_be_is_not_kept(self):
        for body, said in ((gazetteer(5), "only 5 places"), (gazetteer(nearby.MIN_ROWS, header=["STATE", "PLACE"] + PLACE_HEADER[2:]),
                                                             "isn't laid out"), (b"PK not a zip", "couldn't be read")):
            with self.subTest(said), mock.patch.object(nearby, "_download", return_value=body):
                with self.assertRaisesRegex(nearby.Unavailable, said):
                    nearby.fetch("place")
            self.assertFalse(nearby.have("place"))

    def test_no_year_published_is_said(self):
        with mock.patch.object(nearby, "_download", return_value=None), self.assertRaisesRegex(nearby.Unavailable, "none of the years"):
            nearby.fetch("place")

    def test_ensure_downloads_once(self):
        with mock.patch.object(nearby, "_download", return_value=gazetteer(nearby.MIN_ROWS)) as download:
            self.assertIsNone(nearby.ensure_for(config(home="Testville 1, WI", radius_miles=5)))
            nearby.ensure("place")
        self.assertEqual(download.call_count, 1)
        self.assertTrue(nearby.within("Testville 20, WI", {"home": "Testville 1, WI", "radius_miles": 5}))

    def test_a_zip_code_home_downloads_the_zip_code_list_too(self):
        def download(url):
            if "zcta" in url:
                return zip_areas(nearby.MIN_ROWS)
            return gazetteer(nearby.MIN_ROWS)
        with mock.patch.object(nearby, "_download", side_effect=download):
            self.assertIsNone(nearby.ensure_for(config(home="53005", radius_miles=5)))
        self.assertTrue(nearby.have("place"))
        self.assertTrue(nearby.have("zcta"))
        home = {"home": "53005", "radius_miles": 5}
        self.assertEqual(nearby.home_state(home), "WI")
        self.assertTrue(nearby.within("Testville 5, WI", home))

    def test_a_missing_year_is_none_and_any_other_failure_says_why(self):
        def refuse(code):
            return urllib.error.HTTPError("https://www2.census.gov/x.zip", code, "x", {}, io.BytesIO(b""))  # type: ignore[arg-type]
        with mock.patch("urllib.request.urlopen", side_effect=refuse(404)):
            self.assertIsNone(support.NEARBY_DOWNLOAD("https://www2.census.gov/x.zip"))
        with mock.patch("urllib.request.urlopen", side_effect=refuse(503)), self.assertRaisesRegex(nearby.Unavailable, "503"):
            support.NEARBY_DOWNLOAD("https://www2.census.gov/x.zip")
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("no route")), \
                self.assertRaisesRegex(nearby.Unavailable, "Couldn't reach"):
            support.NEARBY_DOWNLOAD("https://www2.census.gov/x.zip")


if __name__ == "__main__":
    unittest.main()
