"""Hide places on Prospects hides what it says: a state by its name or its letters, and a town with its state alone (#889)."""
import unittest
from datetime import date
from unittest import mock

from support import CFG, assert_linear  # Imported first, for the throwaway workspace.

import test_announce
from pyrite import moving, nearby, score, server, store

TODAY = date.today().isoformat()


def named(location):
    """Each place as (state, town's names), or its text when it's in no state."""
    return [(place["state"], place["town"]) if "state" in place else place["text"] for place in nearby.places_named(location)]


class PlacesNamed(unittest.TestCase):
    def test_each_place_says_which_state_it_is_in_and_its_town(self):
        texas, colorado, remote = ("TX", ["austin"]), ("CO", ["denver"]), "Remote"
        for location, expected in {
            "Austin, TX": [texas], "Austin, Texas, United States": [texas], "Austin, TX, US": [texas], "78701 Austin TX": [texas],
            "Austin, TX (Hybrid)": [texas], "100 Main St, Austin, TX": [texas], "US-Texas-Austin": [texas], "austin, tx": [("TX", ["austin"])],
            "US-WI-Middleton-Parmenter St": [("WI", ["middleton parmenter st", "middleton"])],
            "US, WI, Madison": [("WI", ["madison"])], "Wisconsin - Madison": [("WI", ["madison"])],
            "St. Louis, MO": [("MO", ["st louis"])], "Bethesda, Montgomery County, MD": [("MD", ["bethesda"])],
            "New York, NY": [("NY", ["new york"])], "New York City": [("NY", ["new york city", "new york"])],
            "Washington, DC": [("DC", ["washington"])], "Washington, District of Columbia": [("DC", ["washington"])],
            "Bay Area, CA": [("CA", ["bay"])],
            # The country run on to the state, and a town with its state's name after it.
            "Dayton, OH United States": [("OH", ["dayton"])], "Austin TX USA": [texas], "Austin, TX. USA": [texas], "Austin, TX U.S.": [texas],
            "Austin, Texas United States of America": [texas], "Texas United States": [("TX", [])], "Remote, TX US": [("TX", [])],
            "New York, NY United States": [("NY", ["new york"])], "Washington, DC USA": [("DC", ["washington"])],
            "Dayton, OH United States | Remote United States": [("OH", ["dayton"]), "Remote United States"],
            "REMOTE IN USA": ["REMOTE IN USA"], "REMOTE OR USA": ["REMOTE", "USA"], "Gary, IN USA": [("IN", ["gary"])], "GARY, IN USA": [("IN", ["gary"])],
            "Remote IN USA": ["Remote IN USA"], "REMOTE, IN USA": ["REMOTE, IN USA"], "Anywhere IN USA": ["Anywhere IN USA"], "REMOTE OK US": ["REMOTE OK US"],
            "US, NY, New York": [("NY", ["new york"])], "US, DC, Washington": [("DC", ["washington"])], "US, New York": [("NY", [])],
            "US, NY, New York State": [("NY", [])], "US, DC, Virginia": [("DC", []), ("VA", [])], "US, DC, Washington State": [("DC", []), ("WA", [])],
            "Virginia, DC USA": [("VA", []), ("DC", [])], "Texas, FL United States": [("TX", []), ("FL", [])],
            # A state with no town, and several states in one place.
            "Remote - Texas": [("TX", [])], "Remote, US-TX": [("TX", [])], "West Virginia": [("WV", [])], "Washington State": [("WA", [])],
            "Remote (TX, FL)": [("TX", []), ("FL", [])], "Remote - US (Texas, Florida)": [("TX", []), ("FL", [])],
            # Several places, however they're set apart.
            "Austin, TX | Madison, WI": [texas, ("WI", ["madison"])], "Austin, TX and Denver, CO": [texas, colorado],
            "Austin, TX • Denver, CO": [texas, colorado], "US-TX-Austin, US-CO-Denver": [texas, colorado],
            "Austin, TX, Denver, CO": [texas, colorado], "Austin, TX or Remote": [texas, remote], "Austin, TX / Remote": [texas, remote],
            "Austin, TX/Remote": [texas, remote], "Austin, TX, Remote": [texas, remote], "Remote US, Austin, TX": [texas, remote],
            # Whatever the state doesn't surely cover is a place of its own.
            "Austin, TX, Toronto, Canada": [texas, "Toronto, Canada"], "Chicago, Austin, TX": [texas, "Chicago"], "Chicago/Austin, TX": [texas, "Chicago"],
            "Austin, TX, UK": [texas, "UK"], "SF, Austin, TX": [texas, "SF"], "New York, San Francisco": [("NY", []), "San Francisco"],
            "New York, Remote": [("NY", []), remote], "San Francisco / New York / Seattle": ["San Francisco", ("NY", []), "Seattle"],
            "Austin, TX, +2 more": [texas, "more places"], "Austin, TX, plus 3 more locations": [texas, "more places"],
            # In no state, or in another country whose code is a state's too.
            "Remote - US": ["Remote - US"], "Madison": ["Madison"], "": [], "London, Paris, Berlin": ["London", "Paris", "Berlin"],
            "Toronto, ON, CA": ["Toronto, ON, CA"], "Berlin, DE": ["Berlin, DE"], "London, England, UK": ["London, England, UK"],
            "Remote (US, Canada)": ["US", "Canada"], "Remote - US/Canada": ["US", "Canada"], "Boston, United States": ["Boston, United States"],
            "Tbilisi, Georgia": ["Tbilisi, Georgia"],
            # A place it says it isn't open to, or where its office is.
            "Remote (not available in Colorado)": [remote], "Anywhere except Texas": ["Anywhere"], "Remote (HQ: Austin, TX)": [remote],
            "Remote with travel to Austin, TX": [remote], "Remote (no TX)": [remote],
        }.items():
            with self.subTest(location=location):
                self.assertEqual(named(location), expected)

    def test_an_odd_place_is_read_quickly(self):
        """A posting's place is anyone's text. Four thousand tabs once took minutes, read again from every one."""
        for odd in ("\t", "a, ", "(no ", "+1 ", "- ", "a/", " remote", "(", "Austin, TX, ", "REMOTE IN USA, ", "US, NY, New York, "):
            def read(size, odd=odd):
                nearby.places_named(odd * (size // len(odd)))
            with self.subTest(odd=odd):
                assert_linear(self, read, 1000)

    def test_a_town_the_census_list_puts_in_the_state_is_there(self):
        """The tests' few lines of it have Rockford and Chicago in Illinois, and nothing of Calgary in California."""
        self.assertEqual(named("Rockford, Chicago, IL"), [("IL", ["rockford"]), ("IL", ["chicago"])])
        self.assertEqual(named("Rockford/Chicago, IL"), [("IL", ["rockford"]), ("IL", ["chicago"])])
        self.assertEqual(named("Calgary, CA"), ["Calgary, CA"])
        with mock.patch.object(nearby, "have", return_value=False), mock.patch.object(score, "place_code", return_value=("unsure", "California")):
            nearby.places_named.cache_clear()
            self.addCleanup(nearby.places_named.cache_clear)
            self.assertEqual(named("Fresno, CA"), [("CA", ["fresno"])])  # Without the list, the state is the likelier.
            self.assertEqual(named("Delaware, OH"), [("OH", ["delaware"])])
        with mock.patch.object(nearby, "points", lambda town, state: [(40.3, -83.1)] if (town, state) == ("Delaware", "OH") else []):
            nearby.places_named.cache_clear()
            self.assertEqual(named("Delaware, OH"), [("OH", ["delaware"])])  # As in the whole list, which has it.


# Fictional postings by place. The remote one names no state, and the last lists two places.
PLACES = {"Austin": "Austin, TX", "Dallas": "Dallas, Texas", "Remote": "Remote - US", "Madison": "Madison, WI", "Middleton": "Middleton, WI",
          "Verona": "Verona, WI", "Toronto": "Toronto, ON, CA", "Fresno": "Fresno, CA", "Calgary": "Calgary, CA", "Kansas City": "Kansas City, MO",
          "Topeka": "Topeka, KS", "Seattle": "Seattle, WA", "Capital": "Washington, DC", "Buffalo": "Buffalo, NY", "Both": "Austin, TX | Madison, WI",
          "Arch": "St. Louis, MO", "Beach": "Miami Beach, FL", "Tampa": "Tampa, FL (on-site)", "Kassel": "Kassel, DE",
          "Choice": "Austin, TX / Remote", "Several": "Chicago, Austin, TX", "Pair": "Chicago, IL, Milwaukee, WI", "Stowe": "Stowe, VT", "Burlington": "Burlington, VT", "Not Colorado": "Remote (not available in Colorado)"}


class HidePlaces(test_announce.InTheBrowser):
    def setUp(self):
        super().setUp()
        # The tests' few lines of the Census list have no Californian town, and Calgary isn't one.
        points = nearby.points
        listed = mock.patch.object(nearby, "points", lambda town, state: [(36.8, -119.8)] if (town.lower(), state) == ("fresno", "CA") else points(town, state))
        code = mock.patch.object(score, "place_code", lambda place, read=score.place_code: ("state", "California") if place == "Fresno, CA" else read(place))
        near = mock.patch.object(moving, "worth_moving", return_value=None)  # Close matches alone would hide them all at first.
        for patcher in (listed, code, near):
            patcher.start()
            self.addCleanup(patcher.stop)
        nearby.places_named.cache_clear()
        self.addCleanup(nearby.places_named.cache_clear)
        for n, (name, location) in enumerate(PLACES.items()):
            self.add(status="new", source_id=f"h{n}", company=name, title="Firmware Engineer", location=location,
                     location_kind="elsewhere")  # One group, so none is held back past the first ten.
        self.conn.commit()

    def test_what_is_hidden_is_what_it_says(self):
        cases = {
            "Texas": ({"Austin", "Dallas"}, "Hiding Texas"),
            "tx": ({"Austin", "Dallas"}, "Hiding Texas"),
            "Middleton, WI": ({"Middleton"}, "Hiding Middleton (WI)"),
            "middleton, wi": ({"Middleton"}, "Hiding middleton (WI)"),
            "Middleton WI": ({"Middleton"}, "Hiding Middleton (WI)"),
            "Texas, Middleton, WI, Seattle": ({"Austin", "Dallas", "Middleton", "Seattle"}, "Hiding Texas, Middleton (WI) and Seattle"),
            "Texas, WI": ({"Austin", "Dallas", "Madison", "Middleton", "Verona", "Both"}, "Hiding Texas and Wisconsin"),
            "California": ({"Fresno"}, "Hiding California"),
            "Missouri": ({"Kansas City", "Arch"}, "Hiding Missouri"),
            "Kansas": ({"Topeka"}, "Hiding Kansas"),
            "Washington": ({"Seattle"}, "Hiding Washington state"),
            "Washington, DC": ({"Capital"}, "Hiding Washington (DC)"),
            "New York": ({"Buffalo"}, "Hiding New York state"),
            "New York, NY": (set(), "Hiding New York (NY)"),
            "Remote": ({"Remote", "Not Colorado"}, "Hiding Remote"),
            "Texas, Remote": ({"Austin", "Dallas", "Remote", "Choice", "Not Colorado"}, "Hiding Texas and Remote"),
            "Colorado": (set(), "Hiding Colorado"),
            "Miami, FL": (set(), "Hiding Miami (FL)"),
            "Toronto, ON": ({"Toronto"}, "Hiding Toronto and ON"),
            "Kassel, DE": ({"Kassel"}, "Hiding Kassel (DE)"),
            "New York City": (set(), "Hiding New York (NY)"),
            "austin tx": ({"Austin"}, "Hiding austin (TX)"),
            "Dallas Texas": ({"Dallas"}, "Hiding Dallas (TX)"),
            "Washington D.C.": ({"Capital"}, "Hiding Washington (DC)"),
            "Port Washington": (set(), "Hiding Port Washington"),
            "Texas; Wisconsin": ({"Austin", "Dallas", "Madison", "Middleton", "Verona", "Both"}, "Hiding Texas and Wisconsin"),
            "Washington state": ({"Seattle"}, "Hiding Washington state"),
            "Middleton (WI)": ({"Middleton"}, "Hiding Middleton (WI)"),
            "Texas, .": ({"Austin", "Dallas"}, "Hiding Texas"),
            ".": (set(), ""),
            "St Louis, MO": ({"Arch"}, "Hiding St Louis (MO)"),
            "Madison": ({"Madison"}, "Hiding Madison"),
            "Burlington, Vermont": ({"Burlington"}, "Hiding Burlington (VT)"),
            "Seattle, Texas": ({"Seattle", "Austin", "Dallas"}, "Hiding Seattle and Texas"),
            "Texas or Vermont": ({"Austin", "Dallas", "Stowe", "Burlington"}, "Hiding Texas and Vermont"),
            "State of Texas": ({"Austin", "Dallas"}, "Hiding Texas"),
            "Chicago": (set(), "Hiding Chicago"),
            "Chicago, Milwaukee": ({"Pair"}, "Hiding Chicago and Milwaukee"),
        }

        def steps(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.click("#radar-limits > summary")
            found = {}
            for typed in cases:
                page.fill("#radar-hide-places", typed)
                page.wait_for_timeout(30)
                shown = page.evaluate("[...document.querySelectorAll('#radar tbody tr[data-id] td:nth-child(4)')].map((cell) => cell.innerText.trim())")
                found[typed] = (set(PLACES) - set(shown), " ".join(page.locator("#radar-count .limit-chip").all_inner_texts()).strip())
            return found

        found = self.browse(steps, "#radar", width=1366, height=768)
        for typed, expected in cases.items():
            with self.subTest(typed=typed):
                self.assertEqual(found[typed], expected)

    def test_a_page_newer_than_its_server_hides_and_says_nothing(self):
        def steps(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.evaluate("delete state.states")
            page.click("#radar-limits > summary")
            page.fill("#radar-hide-places", "Texas")
            page.wait_for_timeout(100)
            return page.locator("#radar tbody tr[data-id]").count(), page.locator("#radar-count .limit-chip").count()
        self.assertEqual(self.browse(steps, "#radar", width=1366, height=768), (len(PLACES), 0))

    def test_only_a_prospect_carries_its_places(self):
        """The page asks for nothing else's, and thousands of closed jobs would each send theirs."""
        new = self.conn.execute("SELECT id FROM jobs WHERE status = 'new' LIMIT 1").fetchone()[0]
        gone = self.add(status="passed", source_id="gone", company="Gone", location="Austin, TX")
        self.conn.commit()
        self.assertTrue(server._enrich(store.get_job(self.conn, new), CFG, TODAY)["places"])
        self.assertNotIn("places", server._enrich(store.get_job(self.conn, gone), CFG, TODAY))


if __name__ == "__main__":
    unittest.main()
