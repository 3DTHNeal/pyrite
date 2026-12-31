"""Near home a posting is kept for what it asks for, though none of your role types takes its title, and a remote one whose
title only lacks a senior word is kept when it asks for most of what you listed. Everywhere else the title decides."""
import unittest
import unittest.mock as mock

import support

import test_areas
from pyrite import discover, score, sources, store
from pyrite.sections import roles

assert support  # imported first, for the throwaway workspace

WORDS = ["firmware", "python", "simulation", "robots?", "calibration", "sensors?", "simulink", "rust", "ansible", "kafka"]
SOME = "You'll write Python against a simulation of our sensors."
MOST = "You'll write firmware in Rust and Python, with calibration of sensors against a simulation in Simulink."


def config(**settings):
    """A search for firmware roles near Madison that need a senior word: ten words, four points each, so forty in all."""
    cfg = test_areas.config(places=["Madison, WI"], cities=["Chicago, IL"], **{
        "tracks": [{"name": "Firmware", "titles": ["firmware engineer"], "needs_level": True}], "nearby_any_title": True, **settings})
    cfg["scoring"] = {**cfg["scoring"], "keywords": [[word, 4] for word in WORDS]}
    return cfg


class WideNet(test_areas.WithPlaces):
    def judged(self, title, location="Middleton, WI", said=SOME, **settings):
        return score.evaluate(title, location, "", said, config(**settings), "Initech")


class NearHome(WideNet):
    def test_a_title_no_role_type_takes_is_kept_near_home_for_what_it_asks(self):
        for location in ("Middleton, WI", "Madison, WI", "Madison"):  # Your town with no state is as near as can be told.
            with self.subTest(location):
                verdict = self.judged("Turbine Test Specialist", location)
                self.assertEqual((verdict.keep, verdict.track), (True, score.OTHER_TRACK))
                self.assertIn("no role type for this title, kept near home for what it asks for +0", verdict.reasons)
        for location in ("Remote - US", "Evanston, IL", "Austin, TX", ""):  # Nor in a city you'd move to.
            with self.subTest(location):
                self.assertEqual(self.judged("Turbine Test Specialist", location, MOST).reason, "title")

    def test_it_has_to_ask_for_enough_of_it(self):
        self.assertEqual(self.judged("Turbine Test Specialist", said="You'll write Python for our sensors.").reason, "title")
        self.assertEqual(self.judged("Office Coordinator", said="You'll order lunch.").reason, "title")

    def test_it_ranks_under_the_same_posting_with_one_of_your_titles(self):
        self.assertLess(self.judged("Turbine Test Specialist").score, self.judged("Firmware Engineer").score)

    def test_a_title_you_never_want_is_never_kept(self):
        self.assertEqual(self.judged("Turbine Test Intern", said=MOST).reason, "title")

    def test_your_least_score_holds_as_if_the_title_were_yours(self):
        # 15 for the place and 12 for the words, and the 25 a title of yours gives makes 52.
        self.assertTrue(self.judged("Turbine Test Specialist", run={"min_score": 52}).keep)
        self.assertEqual(self.judged("Turbine Test Specialist", run={"min_score": 53}).reason, "score")

    def test_it_can_be_turned_off(self):
        self.assertEqual(self.judged("Turbine Test Specialist", said=MOST, nearby_any_title=False).reason, "title")

    def test_one_with_no_senior_word_is_not_where_you_ask_for_it_even_near_home(self):
        self.assertEqual(self.judged("Turbine Test Specialist", said=MOST, nearby_any_level=False).reason, "title")
        self.assertTrue(self.judged("Senior Turbine Test Specialist", said=MOST, nearby_any_level=False).keep)

    def test_a_search_with_no_words_keeps_no_other_title(self):
        for keywords in ([], [["python", 0]], [["python", -5]]):
            with self.subTest(keywords):
                cfg = config()
                cfg["scoring"]["keywords"] = keywords
                self.assertEqual(score.evaluate("Turbine Test Specialist", "Madison, WI", "", MOST, cfg, "Initech").reason, "title")
                self.assertFalse(discover._is_candidate("Turbine Test Specialist", "Madison, WI", cfg))

    def test_one_you_added_says_so_as_before(self):
        verdict = score.evaluate("Turbine Test Specialist", "Austin, TX", "", MOST, config(), "Initech", added=True)
        self.assertEqual((verdict.keep, verdict.track), (True, ""))
        self.assertIn("no role type for this title +0", verdict.reasons)


class Remote(WideNet):
    def test_a_title_with_no_senior_word_is_kept_when_it_asks_for_most_of_your_words(self):
        verdict = self.judged("Firmware Engineer", "Remote - US", MOST)
        self.assertEqual((verdict.keep, verdict.track), (True, "Firmware"))
        self.assertIn("no senior word, taken for what it asks for +0", verdict.reasons)
        self.assertEqual(self.judged("Firmware Engineer", "Remote - US", SOME).reason, "title")
        self.assertEqual(self.judged("Firmware Engineer", "Austin, TX", MOST).reason, "title")

    def test_a_role_type_for_your_area_alone_still_takes_none(self):
        near = [{"name": "Firmware", "titles": ["firmware engineer"], "needs_level": True, "local_only": True}]
        self.assertEqual(self.judged("Firmware Engineer", "Remote - US", MOST, tracks=near).reason, "title")

    def test_asking_for_the_senior_word_everywhere_asks_it_here_too(self):
        self.assertEqual(self.judged("Firmware Engineer", "Remote - US", MOST, nearby_any_level=False).reason, "title")


class ReadInFull(WideNet):
    def test_a_listing_that_may_be_kept_for_its_words_is_read(self):
        for title, location, wanted in (
                ("Turbine Test Specialist", "Middleton, WI", True), ("Turbine Test Intern", "Middleton, WI", False),
                ("Turbine Test Specialist", "Remote - US", False), ("Turbine Test Specialist", "Austin, TX", False),
                # Nearly every title on a big board says only how many places it's in, so those still need a role type.
                ("Turbine Test Specialist", "3 Locations", False), ("Firmware Engineer", "3 Locations", True),
                ("Firmware Engineer", "Remote - US", True), ("Firmware Engineer", "Austin, TX", False)):
            with self.subTest(title=title, location=location):
                self.assertEqual(discover._is_candidate(title, location, config()), wanted)
        self.assertFalse(discover._is_candidate("Turbine Test Specialist", "Middleton, WI", config(nearby_any_title=False)))

    def test_ones_left_out_before_are_read_again_once(self):
        conn = store.connect(self.folder / "test.db")
        self.addCleanup(conn.close)
        cfg = config()
        store.set_meta(conn, store.SCORING_VERSION, str(score.OTHER_TITLE_VERSION - 1))
        store.set_meta(conn, discover.LEFT_OUT_SETTINGS, score.settings_used(cfg))
        for at, (title, place) in enumerate((("Turbine Test Specialist", "Middleton, WI"), ("Firmware Engineer", "Remote - US"),
                                             ("Turbine Test Specialist", "Austin, TX"), ("Turbine Test Intern", "Middleton, WI"))):
            conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                         "VALUES ('lever:x', ?, 'title', '2026-12-01', 'Initech', ?, ?, '')", (str(at), title, place))
        self.assertEqual(discover._read_newer_scoring(conn, cfg), {("lever:x", "0"), ("lever:x", "1")})
        self.assertEqual(discover._read_newer_scoring(conn, cfg), set())

    def test_a_change_that_could_keep_one_left_out_for_its_words_reads_it_again(self):
        """Its title and place could have kept it before as well, so those alone don't say the change lets it in."""
        gardens = [{"name": "Firmware", "titles": ["firmware engineer"], "needs_level": True}, {"name": "Turbines", "titles": ["turbine"]}]
        words = config()
        words["scoring"]["keywords"] = [["turbines?", 40]]
        same = config(run={"triage_per_day": 5})
        for name, changed, wanted in (("a role type", config(tracks=gardens), 1), ("a word", words, 1), ("neither", same, 0)):
            with self.subTest(name):
                conn = store.connect(self.folder / f"{name}.db")
                self.addCleanup(conn.close)
                store.set_meta(conn, discover.LEFT_OUT_SETTINGS, score.settings_used(config()))
                conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) VALUES "
                             "('lever:x', '1', 'title', ?, 'Initech', 'Turbine Test Specialist', 'Middleton, WI', '')", (store.now(),))
                shown = discover.left_out_sample(conn, "title", changed, config())
                self.assertEqual(shown["let_in_count"], int(name == "a role type"))
                self.assertEqual(discover._let_in_again(conn, changed), wanted)

    def test_one_whose_miles_cannot_be_measured_yet_is_left_as_it_was(self):
        cfg = config(home="Madison, WI", radius_miles=25)
        (self.folder / "places.tsv").unlink()
        row = {"title": "Turbine Test Specialist", "company": "Initech", "location": "Middleton, WI", "description": SOME}
        self.assertTrue(discover._unmeasured_place("title", row, cfg))
        self.assertFalse(discover._unmeasured_place("title", {**row, "description": "You'll order lunch."}, cfg))


    def test_your_role_types_are_read_first(self):
        """So a slow board's time goes to them before any other title near you."""
        listed = {path: {"title": title, "locationsText": "Middleton, WI"}
                  for path, title in (("/job/1", "Turbine Test Specialist"), ("/job/2", "Turbine Test Intern"), ("/job/3", "Firmware Engineer"))}
        read = []
        spec = {"name": "Initech", "wd": "wd1", "site": "Ext", "tenant": "initech"}

        def detail(spec, company, path):
            read.append(path)
            return sources.Posting("workday:initech", path, company, listed[path]["title"], "Middleton, WI", "", description=SOME)
        with mock.patch.multiple(sources, workday_search=lambda *args: listed, workday_near=lambda *args, **kwargs: ({}, True), workday_detail=detail):
            result = discover._fetch_one(("workday", "initech", spec), config(), set(), set(), discover.net.clock() + 60)
        self.assertEqual(result["error"], "")
        self.assertEqual(read, ["/job/3", "/job/1"])


class TryATitle(WideNet):
    def test_it_says_a_title_none_of_your_role_types_takes_may_be_kept_near_home(self):
        self.assertTrue(roles.try_title("Turbine Test Specialist", config())["other"])
        self.assertFalse(roles.try_title("Turbine Test Specialist", config(nearby_any_title=False))["other"])
        self.assertFalse(roles.try_title("Turbine Test Intern", config())["other"])
        self.assertFalse(roles.try_title("Firmware Engineer", config())["other"])


if __name__ == "__main__":
    unittest.main()
