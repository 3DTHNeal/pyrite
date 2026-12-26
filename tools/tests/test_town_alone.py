"""A posting that names your town and leaves out its state, as "Boston" when your place is "Boston, MA", is kept as a place
Pyrite isn't sure of, unless something says it's another Boston (#695)."""
import unittest

import support
from support import Base

from pyrite import discover, score, store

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
                            "Boston, Chicago", "Boston / Chicago", "Boston and Austin", "East Boston Mills", "Chicago | Austin, TX",
                            "Texas", "Germany")),
            ("Madison, WI", ("Madison, AL", "Madison, Alabama", "Madison County", "Madison Heights", "Fort Madison")),
            ("New York, NY", ("York", "New York Mills", "Albany, New York")),
        ), "out")

    def test_a_town_better_known_abroad_is_kept_when_yours_has_the_name(self):
        """"Dublin" was dropped for someone in Dublin, OH, whatever the posting said."""
        self.table((("Dublin, OH", ("Dublin", "Dublin Office", "Greater Dublin", "Dublin | Austin, TX")), ("London, KY", ("London", "London HQ")),
                    ("Paris, TX", ("Paris",)), ("Melbourne, FL", ("Melbourne",)), ("Hamburg, NY", ("Hamburg",))), "unknown")
        self.table((("Boston, MA", ("Dublin", "London", "Paris Office")), ("Dublin, OH", ("Dublin, Ireland", "Remote - Dublin", "London", "Dublin | London", "Dublin | Galway, Ireland"))), "out")

    def test_a_town_you_list_beside_a_country_abroad_is_out_and_beside_a_city_there_is_kept(self):
        self.table((("Ottawa, OH", ("Ottawa | Canada | Vancouver | Toronto", "Ottawa | Canada", "Toronto | Canada | Vancouver | Ottawa | Montreal")),
                    ("Boston, MA", ("Boston | United Kingdom", "Boston | London | UK"))), "out")
        # An employer with an office here and one there, as many have.
        self.table((("Boston, MA", ("Boston | London", "Boston | London | New York", "Boston | Dublin, Ireland", "Boston | New York, NY | Canada", "Boston | EMEA")),), "unknown")

    def test_anything_abroad_in_the_posting_drops_it_unless_it_names_your_state(self):
        near = ("", "Pay: $120,000 - $150,000 a year.", "Our Dublin, OH office.", "Our Dublin, Ohio office works with Cork, Ireland.", "Dublin, OH. Pay: $120,000, or \u20ac90,000 abroad.")
        far = ("Pay: \u20ac60,000 a year.", "Pay: $120,000, or \u20ac90,000 abroad.", "Our office in Ireland.", "Based in Dublin, Ireland. $120,000 a year.", "Our Dublin, CA office.")
        for want, rows in (("unknown", near), ("out", far)):
            for said in rows:
                with self.subTest(said):
                    self.assertEqual(kind("Dublin", "Dublin, OH", said), want)
        for link, want in (("https://careers.contoso.ie/1", "out"), ("https://careers.contoso.co.uk/1", "out"), ("https://boards.greenhouse.io/contoso/jobs/1", "unknown"),
                           ("https://careers.contoso.com/1", "unknown")):
            with self.subTest(link):
                self.assertEqual(kind("Dublin", "Dublin, OH", link=link), want)
                self.assertEqual(kind("Dublin", "Dublin, OH", "Our Dublin, OH office.", link), "unknown")
        # A country's name is nothing against a town that isn't better known there.
        self.assertEqual(kind("Boston", description="Teams in Ireland."), "unknown")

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

    # What a posting that gives your town alone says of its state, in a sentence, for Portland, ME, and Columbus, OH (#723, #851).
    ANOTHER_STATE = (
        ("Portland, ME", ("Our Portland, Oregon office.", "Our Portland, OR office.", "our Portland (OR) office", "our Portland (Oregon) office",
                          "our Portland [OR] office", "our Portland OR office", "Based in Portland OR.", "in Portland Oregon", "Portland, Oregon, United States",
                          "offices in Portland, Oregon and Seattle, Washington", "PORTLAND, OR", "Portland, Oregon, where it rains")),
        ("Columbus, OH", ("You'll work in Columbus, Georgia.", "Columbus (GA)", "Columbus GA", "Columbus (Georgia)", "Columbus Georgia", "our Columbus, Indiana plant",
                          "Columbus GA-based")),
        ("Vancouver, WA", ("Our Vancouver, British Columbia office.", "Vancouver, BC", "Vancouver BC", "Vancouver (British Columbia)")),
        ("Rochester, MN", ("Rochester (New York)", "Rochester, NY")),
    )
    # Words that only look like it, and a posting that names your own state somewhere.
    NOT_SAID = (
        ("Portland, ME", ("Portland or Boston.", "Portland, or Boston.", "PORTLAND OR BOSTON", "Portland OR Boston", "PORTLAND, ME OR BOSTON", "Portland, Maine and Portland, Oregon.",
                          "Portland (ME) and Portland (OR)", "Portland ME, Portland OR")),
        ("Boston, MA", ("Offices in Boston, Texas, and California.", "Boston, New York and Denver", "Boston, New York.", "Denver, Boston, Georgia.", "Boston ID: 4512",
                        "Boston ID 4512", "Boston, Oregon, Texas and Ohio", "Boston Washington Street", "Boston Virginia Tech alumni", "Boston MS in Physics",
                        "Boston MA in Economics", "BOSTON IN PERSON", "Boston Indiana University alumni", "Boston, ON-SITE", "boston or remote")),
        ("Columbus, OH", ("the Columbus PA system", "Columbus PA systems", "our Columbus CO-OP", "Columbus CO-OP program")),
        ("New York, NY", ("New York, Texas.", "New York, Oregon and Ohio", "New York (NY)")),
    )

    def test_its_state_is_read_in_words_in_brackets_and_with_no_comma(self):
        for want, tables in (("out", self.ANOTHER_STATE), ("unknown", self.NOT_SAID)):
            for town, rows in tables:
                for said in rows:
                    for answer in BOTH:
                        with self.subTest(town=town, said=said, answer=tuple(answer(town))):
                            self.assertEqual(kind(town.split(",")[0], town, f"About us. {said} Benefits.", answer=answer), want)

    def test_a_link_abroad_counts_unless_the_posting_says_its_yours(self):
        link = "https://careers.contoso.co.uk/jobs/1"
        self.assertEqual(kind("Boston", link=link), "out")
        for said in ("Pay: $120,000 - $150,000 a year.", "Our Boston, MA office.", "Our Boston, Massachusetts office."):
            with self.subTest(said):
                self.assertEqual(kind("Boston", description=said, link=link), "unknown")

    def test_a_remote_role_isnt_maybe_yours_with_remote_off(self):
        # #851: with relocation on it's kept as unclear, and it was compared with pay near you.
        cfg = {"location": {"local": [], "local_exact": [], "places": ["Columbus, OH"], "accept_remote": False, "accept_relocation": True}}
        for location, workplace, maybe in (("Columbus (Remote)", "", False), ("Columbus", "remote", False), ("Columbus", "Fully Remote", False),
                                           ("Columbus", "", True), ("Columbus", "hybrid", True)):
            with self.subTest(location=location, workplace=workplace):
                found = score.classify_location(location, workplace, cfg)
                self.assertEqual(found, "unknown")
                self.assertIs(score.maybe_local(found, location, cfg, workplace=workplace), maybe)
                self.assertIs(score.names_your_town(location, cfg["location"], workplace=workplace), maybe)

    def test_your_state_alone_may_be_yours(self):
        # #851: "Ohio" was compared with remote pay, when relocation kept it.
        cfg = {"location": {"local": [], "local_exact": [], "places": ["Columbus, OH"], "accept_relocation": True}}
        for location, maybe in (("Ohio", True), ("Ohio, United States", True), ("OH", True), ("Texas", False), ("Austin, TX", False), ("Germany", False)):
            with self.subTest(location):
                self.assertIs(score.maybe_local(score.classify_location(location, "", cfg), location, cfg), maybe)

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
        for place, line in (("Boston Office, Greater Boston ", ""), ("Boston", "Boston, Boston Boston , "), ("Boston", "Boston          "),
                            ("Boston", "Boston, Oregon and "), ("Boston", "Boston (")):
            def read(count, place=place, line=line):
                kind(place * (count if not line else 1), description=line * count)
            with self.subTest(place=place, line=line):
                support.assert_linear(self, read, 2000)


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
