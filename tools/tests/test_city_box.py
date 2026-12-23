"""The Cities box under Settings: what it offers, and what it says a name would match. Without its state a city could be
any of that name, so its suburbs don't count and its onsite jobs outside your area aren't kept."""
import json
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from pyrite import score, settings
from test_job_panel import node

PLACES = ["Madison, WI", "Madison, Wisconsin, United States", "US-WI-Madison", "Toronto, ON", "Austin, Texas (Hybrid)", "Remote - US",
          "Rockford", "US, Madison"]


def page(expression, places=PLACES):
    jobs = [{"status": "new", "location": place, "promoted": []} for place in places]
    names = ["knownPlaces", "cityParts", "cityNamed", "cityFeedback", "onRadar", "plural", "escapeRegExp"]
    page_has = f"globalThis.state = {json.dumps({'jobs': jobs})}; globalThis.settings = {json.dumps({'states': score.US_STATES})};"
    return node(names, f"(() => {{ {page_has} return {expression}; }})()")


class CityBox(unittest.TestCase):
    def test_the_page_is_given_the_states(self):
        self.assertEqual(settings.view()["states"]["WI"], "Wisconsin")

    def test_a_city_is_offered_with_its_state(self):
        self.assertEqual(page("knownPlaces().map(([place]) => cityNamed(place))"),
                         ["Madison, WI", "Madison, WI", "Madison, WI", "Toronto", "Austin, TX", "Rockford", "Madison"])
        for place, city in (("US, WI, Madison", "Madison, WI"), ("United States, Wisconsin, Madison", "Madison, WI"),
                            ("Madison, WI 53703", "Madison, WI"), ("New York, NY", "New York, NY"), ("New York, New York", "New York, NY"),
                            ("Washington, DC", "Washington, DC"), ("Wisconsin", "Wisconsin")):
            with self.subTest(place):
                self.assertEqual(page(f"cityNamed({json.dumps(place)})"), city)

    def test_a_name_with_its_state_counts_every_way_a_board_writes_it(self):
        said = page('cityFeedback("Madison, WI", "", 10)')
        self.assertIn("Adds 10 to 3 prospects", said)
        self.assertIn("towns around it", said)
        self.assertIn("Adds 10 to 3 prospects", page('cityFeedback("madison, wisconsin", "", 10)'))
        self.assertIn("No posting names", page('cityFeedback("Madison, AL", "", 10)'))

    def test_a_name_alone_says_to_add_its_state(self):
        for name in ("Madison", "Nowhere"):
            self.assertIn("Add its state", page(f'cityFeedback("{name}", "", 10)'), name)
        self.assertNotIn("Add its state", page('cityFeedback("Madison", "madison,? wi", 10)'))
        self.assertEqual(page('cityFeedback("", "", 10)'), "")


if __name__ == "__main__":
    unittest.main()
