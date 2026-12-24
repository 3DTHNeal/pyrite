"""Every Workday posting in your area is read, whatever its title says, by the site's own list of places. The searches
under [workday] read only their first pages, so on a large employer's site most jobs near home never came up."""
import unittest
import unittest.mock as mock
import urllib.error

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from pyrite import discover, sources, words
from test_areas import WithPlaces, config

SPEC = {"name": "Contoso", "tenant": "contoso", "wd": "wd1", "site": "Ext"}


def failure(code):
    return urllib.error.HTTPError("https://x.test", code, "No", None, None)


def value(name, ident, count=1):
    return {"descriptor": name, "id": ident, "count": count}


class Site:
    """A Workday site: its jobs, each at a place, answering a page of 20 at a time as Workday does."""

    def __init__(self, places, facets=None, broken=()):
        self.jobs = [(f"/job/{ident}/{at}", ident) for _, ident, count in places for at in range(count)]
        self.names = {ident: name for name, ident, _ in places}
        self.facets = facets if facets is not None else [
            {"facetParameter": "jobFamilyGroup", "descriptor": "Job Category", "values": [value("Madison, WI team", "fam")]},
            {"facetParameter": "locationMainGroup", "values": [
                {"facetParameter": "locationCountry", "descriptor": "Country", "values": [value("United States of America", "us")]},
                {"facetParameter": "locations", "descriptor": "Locations", "values": [value(*place) for place in places]}]}]
        self.broken, self.asked = broken, []

    def answer(self, url, payload=None, retries=3):
        self.asked.append(payload)
        applied = payload["appliedFacets"]
        if applied and self.broken:
            raise self.broken[0]
        wanted = set(applied.get("locations") or self.names)
        found = [path for path, ident in self.jobs if ident in wanted]
        page = found[payload["offset"]:payload["offset"] + payload["limit"]]
        # Workday gives the total and the facets on the first page only.
        first = {"total": len(found), "facets": self.facets} if not payload["offset"] else {"total": 0}
        return {**first, "jobPostings": [{"externalPath": path, "title": "AI Engineer",
                                          "locationsText": self.names[path.split("/")[2]]} for path in page]}


class Near(unittest.TestCase):
    def read(self, site, wanted=lambda place: "Madison" in place, **more):
        with mock.patch.object(sources, "_request", side_effect=site.answer):
            found, self.whole = sources.workday_near(SPEC, wanted, **more)
            return found

    def test_every_page_of_the_places_wanted_is_read_and_nothing_else(self):
        site = Site([("Madison, WI", "m", 45), ("Austin, TX", "a", 300), ("Madison, Wisconsin", "n", 3)])
        found = self.read(site)
        self.assertEqual(len(found), 48)
        self.assertEqual({path.split("/")[2] for path in found}, {"m", "n"})
        self.assertEqual([ask["appliedFacets"] for ask in site.asked], [{}] + [{"locations": ["m", "n"]}] * 3)

    def test_one_look_is_all_it_takes_when_nothing_is_near(self):
        site = Site([("Austin, TX", "a", 300)])
        self.assertEqual(self.read(site), {})
        self.assertEqual(len(site.asked), 1)

    def test_a_site_with_a_great_many_near_you_is_read_so_far(self):
        site = Site([("Madison, WI", "m", 500)])
        self.assertEqual(len(self.read(site, max_pages=4)), 80)
        self.assertFalse(self.whole)

    def test_an_exact_number_of_pages_ends(self):
        site = Site([("Madison, WI", "m", 40)])
        self.assertEqual(len(self.read(site)), 40)
        self.assertTrue(self.whole)

    def test_it_stops_at_the_board_check_s_time_limit(self):
        site = Site([("Madison, WI", "m", 500)])
        with mock.patch.object(sources.time, "monotonic", side_effect=[0, 1, 2, 99, 99, 99]):
            self.assertEqual(len(self.read(site, deadline=50)), 40)
        self.assertFalse(self.whole)

    def test_the_places_may_be_listed_at_the_top_or_only_by_region(self):
        for name in ("locations", "locationHierarchy1"):
            with self.subTest(name):
                site = Site([("Madison, WI", "m", 2)], facets=[{"facetParameter": name, "values": [value("Madison, WI", "m")]}])
                self.assertEqual(len(self.read(site)), 2)
                self.assertEqual(site.asked[1]["appliedFacets"], {name: ["m"]})

    def test_a_list_of_places_in_a_shape_it_does_not_know_finds_nothing(self):
        for facets in ([], None, "x", [None, 3], [{"facetParameter": "locations"}], [{"facetParameter": "locations", "values": [None, {"id": "m"}]}],
                       [{"facetParameter": None, "values": [value("Madison, WI", "m")]}], [{"facetParameter": "locations", "values": [value(None, "m")]}]):
            with self.subTest(facets=facets):
                site = Site([("Madison, WI", "m", 2)], facets=[] if facets is None else facets)
                self.assertEqual(self.read(site), {})

    def test_a_site_that_will_not_filter_by_place_keeps_what_its_searches_found(self):
        self.assertEqual(self.read(Site([("Madison, WI", "m", 2)], broken=(failure(400),))), {})
        self.assertTrue(self.whole)

    def test_a_page_that_fails_keeps_the_ones_read(self):
        for broken in (failure(503), OSError("reset"), ValueError("not JSON")):
            with self.subTest(broken=broken):
                site = Site([("Madison, WI", "m", 45)])
                answer = site.answer

                def late(url, payload=None, retries=3, answer=answer, broken=broken):
                    if payload["appliedFacets"] and payload["offset"] >= 20:
                        raise broken
                    return answer(url, payload, retries)
                site.answer = late
                self.assertEqual((len(self.read(site)), self.whole), (20, False))
        site = Site([("Madison, WI", "m", 45)])
        site.answer = mock.Mock(side_effect=failure(500))
        self.assertEqual((self.read(site), self.whole), ({}, False))


class Check(WithPlaces):
    def fetched(self, site, cfg):
        item = ("workday", "contoso", {"name": "Contoso", "wd": "wd1", "site": "Ext"})
        read = []

        def detail(spec, company, path):
            read.append(path)
            return sources.Posting("workday:contoso", path, company, "AI Engineer", "", "", "", "Python")
        with mock.patch.object(sources, "_request", side_effect=site.answer), mock.patch.object(sources, "workday_detail", side_effect=detail):
            return discover._fetch_one(item, cfg, set(), set(), float("inf")), read

    def test_a_board_check_reads_the_jobs_in_your_area_and_your_preferred_cities(self):
        site = Site([("Middleton, WI", "mid", 25), ("Evanston, Illinois", "eva", 2), ("Austin, TX", "aus", 30)])
        result, read = self.fetched(site, config(places=["Madison, WI"], cities=["Chicago, IL"]))
        self.assertEqual(result["error"], "")
        self.assertEqual({path.split("/")[2] for path in result["seen"]}, {"mid", "eva"})
        self.assertEqual(len(read), 27)

    def test_the_searches_still_run_and_a_job_both_find_is_read_once(self):
        site = Site([("Middleton, WI", "mid", 2), ("Austin, TX", "aus", 3)])
        result, read = self.fetched(site, {**config(places=["Madison, WI"]), "workday": {"queries": ["AI"], "max_pages": 1}})
        self.assertEqual(len(result["seen"]), 5)
        self.assertEqual(sorted(read), ["/job/mid/0", "/job/mid/1"])

    def test_a_sweep_that_fails_keeps_what_the_searches_found_and_says_so(self):
        site = Site([("Middleton, WI", "mid", 2), ("Austin, TX", "aus", 3)], broken=(failure(503),))
        result, read = self.fetched(site, {**config(places=["Madison, WI"]), "workday": {"queries": ["AI"], "max_pages": 1}})
        self.assertEqual((result["error"], len(result["seen"]), len(read)), ("", 5, 2))
        self.assertFalse(result["near_whole"])
        said = words.discover({"sources": 1, "postings": 5, "new": 0, "near_unread": ["Contoso", "Initech"]}, [])
        self.assertIn("Contoso and Initech", said)

    def test_a_place_named_by_its_town_alone_or_its_site_is_read_too(self):
        site = Site([("Madison", "m", 1), ("Madison Office", "o", 1), ("US-WI-Middleton-Parmenter St", "p", 1), ("Austin", "a", 1)])
        result, _ = self.fetched(site, config(places=["Madison, WI"]))
        self.assertEqual({path.split("/")[2] for path in result["seen"]}, {"m", "o", "p"})

    def test_with_nowhere_of_your_own_no_more_is_asked(self):
        site = Site([("Middleton, WI", "mid", 2)])
        self.fetched(site, config())
        self.assertEqual(site.asked, [])


if __name__ == "__main__":
    unittest.main()
