"""A posting that names your town and leaves out its state, as "Boston" when your place is "Boston, MA", is kept as a place
Pyrite isn't sure of, unless something says it's another Boston (#695)."""
import time
import unittest

import support
from support import Base

from pyrite import discover, nearby, score, store

BOTH = (lambda town: {"places": [town]}, lambda town: {"home": town, "radius_miles": 25})


def kind(location, town="Boston, MA", description="", link="", workplace="", answer=BOTH[0], **more):
    loc = {"local": [], "local_exact": [], **answer(town), **more}
    return score.classify_location(location, workplace, {"location": loc}, description, link)


class TownAlone(unittest.TestCase):
    def table(self, rows, want, **more):
        for town, locations in rows:
            for location in locations:
                for answer in BOTH:
                    with self.subTest(town=town, location=location, answer=tuple(answer(town))):
                        self.assertEqual(kind(location, town, answer=answer, **more), want)

    def test_your_town_with_no_state_is_kept_as_a_place_it_isnt_sure_of(self):
        self.table((
            ("Boston, MA", ("Boston", "boston", "Boston Office", "Boston HQ", "Boston (HQ)", "HQ - Boston", "Greater Boston",
                            "Greater Boston Area", "Boston Headquarters", "Boston, United States", "Boston, USA", "Hybrid - Boston",
                            "Boston | Boston Office")),
            ("Boston, Massachusetts", ("Boston",)),
            ("New York, NY", ("New York", "New York City", "NYC", "New York Office", "New York, United States")),
            ("Washington, DC", ("Washington",)),
            ("St. Louis, MO", ("Saint Louis", "St Louis Office")),
        ), "unknown")
        self.assertEqual(kind("San Francisco Bay Area", "San Francisco, CA", answer=BOTH[1]), "unknown")

    def test_with_its_state_its_still_local(self):
        self.table((("Boston, MA", ("Boston, MA", "Boston, Massachusetts", "US-MA-Boston", "Boston, MA | London")),), "local")

    def test_another_state_country_or_city_stays_out(self):
        self.table((
            ("Boston, MA", ("Boston, TX", "Boston, Texas", "Boston, Lincolnshire", "Boston, UK", "Boston, England", "Boston, Canada",
                            "US-NY-Boston", "New York", "Boston, NY", "South Boston", "New Boston", "Boston Heights", "Bostonia",
                            "Boston, Chicago", "Boston / Chicago", "Boston | Chicago", "Boston; Austin, TX", "Boston or New York",
                            "Boston and Austin", "East Boston Mills", "Massachusetts", "Office", "HQ", "United States", "Greater")),
            ("Madison, WI", ("Madison, AL", "Madison, Alabama", "Madison County", "Madison Heights", "Fort Madison")),
            ("New York, NY", ("York", "New York Mills", "Albany, New York")),
        ), "out")

    def test_a_town_better_known_abroad_stays_out(self):
        self.table((("Dublin, OH", ("Dublin", "Dublin Office", "Greater Dublin")), ("London, KY", ("London", "London HQ")),
                    ("Paris, TX", ("Paris",)), ("Melbourne, FL", ("Melbourne",)), ("Hamburg, NY", ("Hamburg",))), "out")

    def test_what_the_posting_says_decides_where_it_can(self):
        far = ("Pay: £55,000 - £65,000 a year.", "Salary CAD 90,000 a year.", "You'll work from our Boston, TX plant.",
               "Based in Boston, Lincolnshire. €60.000 a year.")
        near = ("", "Pay: $120,000 - $150,000 a year.", "US pay is $120,000, and £70,000 in London.", "We raised £2 million. Pay is $120,000.",
                "You'll work from our Boston, MA office, with trips to Boston, TX.", "Offices in Boston, Austin and Denver.",
                "Teams in Boston, India and Germany.")
        for description in far:
            with self.subTest(description):
                self.assertEqual(kind("Boston", description=description), "out")
        for description in near:
            with self.subTest(description):
                self.assertEqual(kind("Boston", description=description), "unknown")
        self.assertEqual(kind("Boston", link="https://careers.acme.de/jobs/1"), "out")
        self.assertEqual(kind("Boston", link="https://boards.greenhouse.io/acme/jobs/1"), "unknown")

    def test_only_a_town_you_named_with_its_state_counts(self):
        self.assertEqual(kind("Illinois", "Illinois"), "local")
        self.assertEqual(kind("Chicago", "Illinois"), "out")
        self.assertEqual(kind("Boston", "02110", answer=BOTH[1]), "out")
        # Home without the miles says where you live, not that onsite jobs there count.
        self.assertEqual(kind("Boston", answer=lambda town: {"home": town}), "out")
        self.assertEqual(kind("Boston", "Somewhere | Boston, MA", answer=BOTH[0]), "unknown")
        self.assertEqual(kind("Boston", "Boston"), "local")  # As you wrote it, with no state.

    def test_a_remote_role_is_judged_as_one(self):
        self.assertEqual(kind("Boston", workplace="remote"), "remote")
        self.assertEqual(kind("Remote - Boston"), "remote")
        for location, workplace in (("Boston", "remote"), ("Boston (Remote)", "")):
            self.assertEqual(kind(location, workplace=workplace, accept_remote=False), "out")

    def test_where_youll_work_says_why(self):
        from pyrite.sections import where
        why = where._why_place("Boston Office", {"location": {"local": [], "local_exact": [], "places": ["Boston, MA"]}})
        self.assertEqual(why, "It names your town but no state, so it's kept as a place Pyrite isn't sure of.")

    def test_a_long_place_or_posting_is_read_quickly(self):
        # It runs on every posting left out for its place, whatever a board put there.
        def timed(place, description):
            nearby.towns_alone.cache_clear()
            start = time.perf_counter()
            kind(place, description=description)
            return time.perf_counter() - start

        kind("Boston")
        for place, line in (("Boston Office, Greater Boston ", ""), ("Boston", "Boston, Boston Boston , "), ("Boston", "Boston          ")):
            with self.subTest(place=place, line=line):
                small, big = (min(timed(place * (count if not line else 1), line * count) for _ in range(5)) for count in (2000, 8000))
                self.assertLess(big, max(0.02, 8 * small))


class LeftOutBefore(Base):
    def test_one_left_out_before_this_is_read_again_once(self):
        cfg = {**support.CFG, "location": {"places": ["Boston, MA"], "local": [], "local_exact": []}}
        for ident, location, reason in (("1", "Boston", "location"), ("2", "Boston, TX", "location"), ("3", "Boston", "title"),
                                        ("4", "Boston Office", "location"), ("5", None, "location")):
            self.conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, title, location) VALUES ('greenhouse:acme', ?, ?, ?, 'x', ?)",
                              (ident, reason, store.now(), location))
        left = lambda: [row[0] for row in self.conn.execute("SELECT source_id FROM rejected ORDER BY source_id")]
        store.set_meta(self.conn, store.SCORING_VERSION, str(score.VERSION))
        discover._read_newer_scoring(self.conn, cfg)
        self.assertEqual(left(), ["1", "2", "3", "4", "5"])
        self.conn.execute("DELETE FROM meta WHERE key = ?", (discover.LEFT_OUT_VERSION,))
        store.set_meta(self.conn, store.SCORING_VERSION, "9")
        discover.rescore(self.conn, cfg)  # By hand first, which removes nothing (#815) and leaves it to the next check.
        self.assertEqual(left(), ["1", "2", "3", "4", "5"])
        discover._read_newer_scoring(self.conn, cfg)
        self.assertEqual(left(), ["2", "3", "5"])


if __name__ == "__main__":
    unittest.main()
