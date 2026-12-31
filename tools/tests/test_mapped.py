"""Where a job is drawn on Prospects' map, and the parts of the map that are the workspace's own."""
import json
import unittest
from pathlib import Path
from unittest import mock

import support

from pyrite import mapped, nearby, score, server

STATIC = Path(server.STATIC)
HOME = {"location": {"home": "Madison, WI", "radius_miles": 25, "places": ["Rockford, IL"], "accept_remote": True}}


def names(location: str, kind: str, cfg: dict = HOME) -> list[str]:
    return [place["name"] for place in mapped.drawn(location, kind, cfg)]


class Drawn(unittest.TestCase):
    def test_a_job_in_your_area_is_at_the_place_that_makes_it_so(self):
        """Not at the far one it lists too, and at the place its miles are measured to."""
        for location in ("Chicago, IL | Middleton, WI", "Middleton, WI | Chicago, IL"):
            with self.subTest(location=location):
                self.assertEqual(names(location, "local")[0], "Middleton, WI")
        found = mapped.drawn("Chicago, IL | Middleton, WI | Verona, WI", "local", HOME)[0]
        home = nearby.home(HOME["location"])["point"]
        self.assertAlmostEqual(nearby.miles(home, tuple(found["at"])), score.miles("Chicago, IL | Middleton, WI | Verona, WI", "local", HOME), delta=0.6)

    def test_of_places_written_together_only_those_in_your_area_count(self):
        near = {"location": {"home": "Rockford, IL", "radius_miles": 10}}
        for location in ("Janesville, WI / Rockford, IL", "Any of: Janesville (WI), Rockford (IL)", "Rockford, IL, Janesville, WI"):
            with self.subTest(location=location):
                self.assertEqual(names(location, "local", near), ["Rockford, IL"])
        self.assertEqual(names("Any of: Chicago (IL), New York (NY)", "elsewhere"), ["Chicago, IL", "New York, NY"])

    def test_the_places_a_row_names_are_the_nearest_first_and_then_as_listed(self):
        listed = nearby.places_named("New York, NY; Remote; Middleton, Wisconsin; Texas; Chicago, IL")
        self.assertEqual([place["text"] for place in mapped.nearest_first(listed, HOME)],
                         ["Middleton, Wisconsin", "Chicago, IL", "New York, NY", "Remote", "Texas"])
        self.assertEqual(mapped.nearest_first(listed, {"location": {}}), listed)

    def test_one_you_would_move_for_is_at_every_town_nearest_first(self):
        self.assertEqual(names("New York, NY | Chicago, IL | St. Louis, MO", "elsewhere"), ["Chicago, IL", "St. Louis, MO", "New York, NY"])
        self.assertEqual(names("Any of: New York (NY), Chicago (IL), Indianapolis (IN)", "elsewhere"), ["Chicago, IL", "Indianapolis, IN", "New York, NY"])

    def test_what_names_no_place_to_draw_is_drawn_nowhere(self):
        for location, kind in (("Madison, WI", "remote"), ("Springfield", "unknown"), ("", "unknown"), ("Toronto, ON", "elsewhere"),
                               ("Nowhere Atall, WI", "local"), ("Hamburg", "elsewhere")):
            with self.subTest(location=location, kind=kind):
                self.assertEqual(names(location, kind), [])

    def test_a_town_is_there_once_however_often_it_is_listed(self):
        self.assertEqual(names("Chicago, IL | Chicago, Illinois | US-IL-Chicago", "elsewhere"), ["Chicago, IL"])

    def test_without_a_home_the_places_are_in_the_order_listed(self):
        self.assertEqual(names("New York, NY | Chicago, IL", "elsewhere", {"location": {}}), ["New York, NY", "Chicago, IL"])

    def test_an_odd_place_is_read_quickly(self):
        support.assert_linear(self, lambda size: mapped.drawn("Austin, TX | " * (size // 13), "elsewhere", HOME), 1000)


class TheMap(unittest.TestCase):
    def test_it_has_home_your_miles_and_the_reach_of_each_city(self):
        found = mapped.about(HOME)
        self.assertEqual((found["measured"], found["home"]["name"], found["radius"]), (True, "Madison, WI", 25.0))
        self.assertEqual([place["name"] for place in found["cities"]], ["Rockford, IL"])
        self.assertGreaterEqual(found["cities"][0]["reach"], nearby.AREA_MILES)
        self.assertIn("Middleton", [town["name"] for town in found["towns"]])
        self.assertNotIn("New York", [town["name"] for town in found["towns"]])

    def test_without_a_home_or_a_list_it_says_so(self):
        found = mapped.about({"location": {}})
        self.assertEqual((found["home"], found["towns"], found["measured"]), (None, [], True))
        with mock.patch.object(nearby, "have", return_value=False):
            self.assertFalse(mapped.about(HOME)["measured"])

    def test_settings_that_cant_be_read_draw_no_map_and_stop_nothing(self):
        for location in (None, "Madison", {"home": 5}, {"home": "Madison, WI", "radius_miles": "far"}):
            with self.subTest(location=location):
                mapped.about({"location": location})


class Outlines(unittest.TestCase):
    def test_every_state_and_washington_are_there_with_where_they_came_from(self):
        found = json.loads((STATIC / "us-states.json").read_text(encoding="utf-8"))
        self.assertEqual(len(found["states"]), 51)
        used = {~at if at < 0 else at for state in found["states"].values() for polygon in state for ring in polygon for at in ring}
        self.assertEqual(used, set(range(len(found["arcs"]))))
        self.assertIn("ISC", found["about"])
        self.assertIn("/static/us-states.json", server.STATIC_FILES)

    def test_the_notice_names_what_ships(self):
        notices = (STATIC.parents[2] / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for words in ("us-atlas", "Copyright 2013-2019 Michael Bostock", "THE SOFTWARE IS PROVIDED"):
            self.assertIn(words, notices)


if __name__ == "__main__":
    unittest.main()
