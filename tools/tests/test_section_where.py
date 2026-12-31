"""Where you'll work's remote lists, its warning about a promoted city that isn't one of your places, and how its card
on the Profile hub counts places and patterns."""
import shutil
import tempfile
import tomllib
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path
from typing import Any

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import dealbreakers, discover, market, nearby, profile, score, steps, store, tomledit
from pyrite.sections import where as where_section

EXAMPLE_PROFILE = store.EXAMPLE_ROOT / "profile"
FORM = ("places", "local", "local_exact", "remote_home", "remote_elsewhere", "accept_remote", "accept_relocation", "market")


def lf(result: dict[str, Any], key: str) -> str:
    """A drafted file with Unix line endings. A checkout may have either, and a draft keeps whichever the file has."""
    return result["changes"][key].replace("\r\n", "\n")


class Where(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(EXAMPLE_PROFILE, self.root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.load()

    def load(self):
        self.view = {**profile.view(), **steps.view()}

    def where(self, **changes):
        """A draft of the form as the page sends it: every field as it is, with a remote list that isn't set as empty."""
        form = {key: self.view["where"][key] or [] if key in where_section.WHERE_REMOTE_LISTS else self.view["where"][key]
                for key in FORM}
        return steps.draft("where", {**form, **changes}, self.view["versions"])

    def save(self, result):
        profile.write(result["changes"], self.view["versions"], "test")
        self.load()

    def config(self) -> bytes:
        return (self.root / "profile" / "search.toml").read_bytes()

    def summary(self) -> str:
        return next(s for s in profile.view()["steps"] if s["id"] == "where")["summary"]

    # ---- The town in Name and contact ----

    def test_the_town_you_live_in_is_offered_until_it_counts(self):
        # The example's contact line is Madison, WI, which its places already count as local.
        self.assertIsNone(self.view["where"]["contact_place"])
        facts = profile.read("facts").replace("Madison, WI ·", "Springfield, IL ·", 1)
        profile.write({"facts": facts}, self.view["versions"], "test")
        self.load()
        self.assertEqual(self.view["where"]["contact_place"], "Springfield, IL")
        self.save(self.where(places=[*self.view["where"]["places"], "Springfield, IL"]))
        self.assertIsNone(self.view["where"]["contact_place"])

    def test_settings_that_cant_be_used_offer_nothing_and_still_load(self):
        for cfg in ({}, {"location": {"local": ["(unclosed"]}}, {"location": "nonsense"}):
            with self.subTest(cfg=cfg):
                self.assertIsNone(where_section._contact_place(profile.read("facts").replace("Madison, WI ·", "Springfield, IL ·", 1), cfg))
        (self.root / "profile" / "search.toml").write_text("this isn't [ toml", encoding="utf-8")
        steps.view()  # A search.toml that can't be read must not stop the Profile tab from loading.

    def test_a_contact_line_with_no_town_offers_nothing(self):
        facts = profile.read("facts").replace("Madison, WI · ", "", 1)
        profile.write({"facts": facts}, self.view["versions"], "test")
        self.load()
        self.assertIsNone(self.view["where"]["contact_place"])

    # ---- The remote lists ----

    def test_a_remote_list_is_added_in_place_of_its_example(self):
        self.assertIsNone(self.view["where"]["remote_home"])
        result = self.where(remote_home=["\\buk\\b", "united kingdom"], remote_elsewhere=["\\bus\\b"])
        config = lf(result, "config")
        self.assertIn("remote_home = ['\\buk\\b', 'united kingdom']    # a remote role naming one of these is open to you\n", config)
        self.assertIn("remote_elsewhere = ['\\bus\\b']  # one naming these, and none of yours, is not\n", config)
        location = tomllib.loads(config)["location"]
        self.assertEqual((location["remote_home"], location["remote_elsewhere"]), (["\\buk\\b", "united kingdom"], ["\\bus\\b"]))
        self.assertEqual(location["local"], self.view["where"]["local"])
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["notes"], [])
        self.save(result)
        self.assertEqual(self.view["where"]["remote_home"], ["\\buk\\b", "united kingdom"])

    def test_one_pattern_at_a_time_and_the_last_takes_the_list(self):
        self.save(self.where(remote_home=["\\buk\\b", "united kingdom"], remote_elsewhere=["\\bus\\b", "canada"]))
        result = self.where(remote_elsewhere=["canada", "\\bemea\\b"])
        config = lf(result, "config")
        self.assertEqual(tomllib.loads(config)["location"]["remote_elsewhere"], ["canada", "\\bemea\\b"])
        self.assertIn("# one naming these, and none of yours, is not\n", config)
        self.assertEqual(result["count"], 2)
        # An empty list would still replace the built-in one, so the key goes, and with it the comment on its line.
        result = self.where(remote_home=[])
        location = tomllib.loads(lf(result, "config"))["location"]
        self.assertNotIn("remote_home", location)
        self.assertEqual(location["remote_elsewhere"], ["\\bus\\b", "canada"])
        self.assertEqual(result["count"], 2)

    def test_an_unchanged_where_with_remote_lists_leaves_search_toml_byte_for_byte(self):
        before = self.config()
        result = self.where(test="Remote - UK")
        self.assertEqual((result["changes"], result["count"]), ({}, 0))
        self.save(self.where(remote_home=["\\buk\\b", "united kingdom"], remote_elsewhere=["\\bus\\b"]))
        saved = self.config()
        self.assertNotEqual(saved, before)
        result = self.where(remote_home=self.view["where"]["remote_home"][::-1], test="Remote - UK")
        self.assertEqual((result["changes"], result["count"]), ({}, 0))
        # A form without the remote lists, as an older page sends it, changes nothing either.
        form = {key: self.view["where"][key] for key in FORM if key not in where_section.WHERE_REMOTE_LISTS}
        self.assertEqual(steps.draft("where", form, self.view["versions"])["changes"], {})
        self.assertEqual(self.config(), saved)

    def test_a_bad_remote_pattern_is_refused(self):
        for changes in ({"remote_home": ["(unclosed"]}, {"remote_elsewhere": [".*"]}, {"remote_home": [""]},
                        {"remote_elsewhere": [3]}, {"remote_home": "\\buk\\b"}, {"remote_home": ["uk\nus"]}):
            with self.assertRaises(ValueError, msg=changes):
                self.where(**changes)
        self.assertNotIn("remote_home =", self.config().decode().replace("# remote_home =", ""))

    def test_one_remote_list_without_the_other_is_named(self):
        notes = self.where(remote_home=["\\buk\\b"])["notes"]
        self.assertTrue(any(note.startswith("remote_home is set and remote_elsewhere isn't") for note in notes), notes)
        notes = self.where(remote_elsewhere=["\\bus\\b"])["notes"]
        self.assertTrue(any(note.startswith("remote_elsewhere is set and remote_home isn't") for note in notes), notes)
        self.assertEqual(self.where(remote_home=["\\buk\\b"], remote_elsewhere=["\\bus\\b"])["notes"], [])
        # Without remote roles, neither list is read.
        notes = self.where(remote_home=["\\buk\\b"], accept_remote=False)["notes"]
        self.assertFalse(any("remote_elsewhere" in note for note in notes), notes)

    def test_a_location_is_judged_with_the_remote_lists_as_drafted(self):
        lists = {"remote_home": ["\\buk\\b"], "remote_elsewhere": ["\\bus\\b", "germany"]}
        for text, now, after, why in (("Remote - UK", "out", "remote", "'\\\\buk\\\\b' under remote_home"),
                                      ("Remote - US", "remote", "out", "under remote_elsewhere"),
                                      ("Remote - Japan", "out", "remote", "matches nothing under remote_home")):
            tested = self.where(**lists, test=text)["preview"]["test"]
            self.assertEqual((tested["now"], tested["after"]), (now, after), text)
            self.assertIn(why, tested["why"], text)
        # A place of yours is judged by it first, remote or not.
        tested = self.where(**lists, test="Remote - Madison, WI")["preview"]["test"]
        self.assertEqual(tested["after"], "local")

    # ---- A promoted city that isn't one of your places ----

    def test_a_promoted_city_outside_your_places_is_named(self):
        # The example promotes three made-up cities, none of them local. Hill Valley has a pattern that says which it is.
        result = self.where(places=["Verona"])
        self.assertEqual(result["preview"]["promoted_out"], ["Sunnydale", "Eagleton"])
        note = next(note for note in result["notes"] if "promoted" in note)
        self.assertIn("Sunnydale and Eagleton are promoted under Settings › Cities and industries with no state", note)
        self.assertNotIn("Hill Valley", note)
        result = self.where(places=["Sunnydale"])
        self.assertIn("Eagleton is promoted under Settings › Cities and industries with no state", " ".join(result["notes"]))
        self.assertEqual(self.where(places=["Sunnydale", "Eagleton"])["preview"]["promoted_out"], [])

    def test_a_city_with_a_pattern_or_waiting_for_the_list_is_told_right(self):
        config = profile.read("config").replace('{ name = "Eagleton", points = 5 }', r"""{ name = "Eagleton", points = 5, match = 'eagleton,?\s*(tx|texas)' }""")
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        self.load()
        self.assertEqual(self.where(area_miles=5)["preview"]["promoted_out"], ["Sunnydale"])
        config = config.replace('home = "Madison, WI"', "", 1)
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        self.load()
        with mock.patch.object(where_section.nearby, "ensure", side_effect=where_section.nearby.Unavailable("It was down")):
            tested = self.where(places=["Rockford, IL"], test="Loves Park, IL")["preview"]["test"]
            self.assertTrue(tested["unmeasured"])
            self.assertFalse(self.where(places=["Rockford, IL"], test="Rockford, IL")["preview"]["test"]["unmeasured"])

    def test_a_promoted_city_with_its_state_is_kept_outside_your_area(self):
        config = profile.read("config").replace('{ name = "Eagleton", points = 5 }', '{ name = "Milwaukee, WI", points = 5 }')
        for taken in ("'wisconsin', ", r"', WI\b', "):  # The example takes all of Wisconsin.
            self.assertIn(taken, config)
            config = config.replace(taken, "", 1)
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        self.load()
        tested = self.where(test="Milwaukee, WI")["preview"]["test"]
        self.assertEqual(tested["after"], "elsewhere")
        self.assertIn("“Milwaukee, WI”, a city you'd move to", tested["why"])
        self.assertIn("scores at least 50", tested["why"])

    def test_a_tested_place_is_answered_from_every_rule_and_names_the_one_that_decided(self):
        # #760: a preferred city could keep, and a dealbreaker refuse, a place this said the other of.
        config = profile.read("config").replace('{ name = "Eagleton", points = 5 }', '{ name = "Milwaukee, WI", points = 5 }')
        for taken in ("'wisconsin', ", r"', WI\b', "):
            self.assertIn(taken, config)
            config = config.replace(taken, "", 1)
        here, cities, refused = "Where you'll work", "Settings › Cities and industries", "Settings › Dealbreakers"
        avoid = {"places": ["Madison, WI", "Gary, IN", "Milwaukee, WI"]}
        far = {"flags": ["Outside your area"]}
        for added, changes, place, kind, said, setting, why in (
                ({}, {}, "Madison, WI", "local", "Kept, as a job in your area", here, ""),
                ({}, {}, "Remote - US", "remote", "Kept, as a remote role", here, "open to you"),
                ({}, {}, "Remote - Germany", "out", "Left out: it's remote only somewhere else", here, ""),
                ({}, {"accept_remote": False}, "Remote - US", "out", "Left out: you don't take remote roles", here, ""),
                ({}, {}, "Gary, IN", "out", "Left out: it isn't in your area", here, "you won't relocate"),
                ({}, {}, "", None, "", "", ""),
                ({}, {"accept_relocation": True}, "Gary, IN", "elsewhere", "Kept, as a job you'd relocate for", here, "you'll relocate"),
                ({}, {"accept_relocation": True, "accept_remote": False}, "Remote - US", "unknown", "Kept, as a job you'd relocate for", here, ""),
                ({}, {}, "Hybrid", "unknown", "Kept, as a place Pyrite isn't sure of", here, "names no place"),
                ({}, {}, "Milwaukee, WI", "elsewhere", "Kept, as a job you'd relocate for, in a city you prefer", cities, "gets +5 Priority for “Milwaukee, WI”"),
                ({}, {"accept_relocation": True}, "Milwaukee, WI", "elsewhere", "Kept, as a job you'd relocate for", here, "gets +5 Priority"),
                ({}, {"places": ["Milwaukee, WI"]}, "Milwaukee, WI", "local", "Kept, as a job in your area", here, "gets +5 Priority"),
                ({}, {}, "Sunnydale", "out", "Left out: it isn't in your area", here, "with no state it could be any city of that name"),
                (avoid, {}, "Madison, WI", "local", "Left out: you refuse this place", refused, "stays under Prospects, marked Dealbreaker"),
                (avoid, {}, "Milwaukee, Wisconsin", "elsewhere", "Left out: you refuse this place", refused, "Place you avoid: Milwaukee, WI."),
                (avoid, {}, "Madison, WI | Remote", "local", "Kept, as a job in your area", here, ""),
                (avoid, {}, "Gary, IN", "out", "Left out: it isn't in your area", here, "Settings › Dealbreakers refuses it too."),
                (far, {}, "Milwaukee, WI", "elsewhere", "Left out: you refuse jobs outside your area", refused, "Flagged: Outside your area."),
                (far, {}, "Madison, WI", "local", "Kept, as a job in your area", here, "")):
            with self.subTest(place=place, changes=changes, added=added):
                now = config
                for key, value in added.items():
                    now = tomledit.set_value(now, "dealbreakers", key, value)
                (self.root / "profile" / "search.toml").write_text(now, encoding="utf-8", newline="")
                self.load()
                tested = self.where(**changes, test=place)["preview"]["test"]
                if kind is None:
                    self.assertIsNone(tested)
                    continue
                self.assertEqual((tested["after"], tested["said"], tested["setting"]), (kind, said, setting))
                self.assertIn(why, tested["why"])
                self.assertEqual(tested["tab"], {here: "", cities: "settings/ranking", refused: "settings/dealbreakers"}[setting])

    def test_an_industry_kept_anywhere_is_named_for_a_place_left_out(self):
        config = profile.read("config").replace("\r\n", "\n")
        self.assertIn("[[promote.industry]]\n", config)
        (self.root / "profile" / "search.toml").write_text(config.replace("[[promote.industry]]\n", "[[promote.industry]]\nanywhere = true\n", 1),
                                                          encoding="utf-8", newline="")
        self.load()
        self.assertIn("is kept all the same, as Settings › Cities and industries keeps that industry anywhere.",
                      self.where(test="Gary, IN")["preview"]["test"]["why"])
        self.assertNotIn("kept all the same", self.where(test="Hamburg, Germany")["preview"]["test"]["why"])

    def test_no_screen_says_a_preferred_city_changes_only_the_order(self):
        why = next(step["why"] for step in profile.STEPS if step["id"] == "priorities")
        self.assertNotIn("not what's kept", why)
        self.assertIn("keeps the onsite jobs there", why)

    # ---- A city's area ----

    def test_a_city_s_area_is_shown_set_and_explained(self):
        self.census_list()
        self.assertEqual((self.view["where"]["area_miles"], self.view["where"]["nearby_any_level"]), (20, True))
        result = self.where(places=["Rockford, IL"], test="Loves Park, IL")
        self.assertEqual(result["preview"]["test"]["after"], "local")
        self.assertRegex(result["preview"]["test"]["why"], r"It's [\d.]+ miles? from “Rockford, IL”, one of your places, so it's in its area")
        self.assertNotIn("area_miles", tomllib.loads(lf(result, "config"))["location"])
        result = self.where(places=["Rockford, IL"], area_miles=0, nearby_any_level=False, test="Loves Park, IL")
        location = tomllib.loads(lf(result, "config"))["location"]
        self.assertEqual((location["area_miles"], location["nearby_any_level"], result["count"]), (0, False, 3))
        self.assertEqual(result["preview"]["test"]["after"], "out")
        self.save(result)
        self.assertEqual((self.view["where"]["area_miles"], self.view["where"]["nearby_any_level"]), (0, False))
        for bad in (-1, 101, "20", True, float("nan")):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "0 to 100"):
                self.where(area_miles=bad)
        with self.assertRaises(ValueError):
            self.where(nearby_any_level="yes")

    def test_keeping_other_titles_near_home_is_shown_and_turned_off(self):
        self.assertTrue(self.view["where"]["nearby_any_title"])
        result = self.where(nearby_any_title=False)
        self.assertEqual((tomllib.loads(lf(result, "config"))["location"]["nearby_any_title"], result["count"]), (False, 1))
        self.save(result)
        self.assertFalse(self.view["where"]["nearby_any_title"])
        with self.assertRaises(ValueError):
            self.where(nearby_any_title="yes")

    def test_a_new_place_downloads_the_list_that_measures_its_area(self):
        config = profile.read("config").replace('home = "Madison, WI"', "", 1)
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        self.load()
        with mock.patch.object(where_section.nearby, "ensure", side_effect=where_section.nearby.Unavailable("It was down")) as ensure:
            self.where(places=["Illinois"])
            ensure.assert_not_called()
            result = self.where(places=["Rockford, IL"])
            ensure.assert_called()
            # A download that just failed isn't waited on again with every change to the draft.
            with mock.patch.object(where_section.nearby, "failed", return_value=True):
                ensure.reset_mock()
                self.assertTrue(any("judged by name alone" in note for note in self.where(places=["Rockford, IL", "Illinois"])["notes"]))
                ensure.assert_not_called()
        self.assertTrue(any("judged by name alone" in note for note in result["notes"]), result["notes"])

    def test_a_promoted_city_is_named_only_when_the_filters_change_and_drop_it(self):
        # With relocation, an onsite posting anywhere is kept, so its promotion counts.
        self.assertEqual(self.where(accept_relocation=True)["preview"]["promoted_out"], [])
        # Changing only remote roles or the area for the Industries tab says nothing about it.
        for changes in ({"market": {"state": "Illinois", "metro": "", "country": ""}}, {"accept_remote": False},
                        {"remote_home": ["\\buk\\b"], "remote_elsewhere": ["\\bus\\b"]}):
            result = self.where(**changes)
            self.assertEqual(result["preview"]["promoted_out"], [], changes)
            self.assertFalse(any("promoted" in note for note in result["notes"]), result["notes"])
        local = [p for p in self.view["where"]["local"] if p != "verona"]
        self.assertEqual(self.where(local=local)["preview"]["promoted_out"], ["Sunnydale", "Eagleton"])

    # ---- Home and the miles from it ----

    def census_list(self):
        """The test workspace's few places from the Census list, as if this workspace had downloaded it."""
        shutil.copytree(support.WORKSPACE / "data" / "places", self.root / "data" / "places")

    def test_home_and_the_miles_are_written_and_the_towns_near_it_shown(self):
        self.census_list()
        self.assertEqual((self.view["where"]["home"], self.view["where"]["radius_miles"]), ("Madison, WI", 25))
        result = self.where(home="Middleton, WI", radius_miles=10)
        location = tomllib.loads(lf(result, "config"))["location"]
        self.assertEqual((location["home"], location["radius_miles"]), ("Middleton, WI", 10))
        self.assertEqual(result["count"], 2)
        near = result["preview"]["where"]["nearby"]
        self.assertEqual((near["found"], near["label"], near["state"]), (True, "Middleton, WI", "WI"))
        self.assertEqual(near["near"]["towns"][0]["name"], "Madison")
        self.assertNotIn("Stoughton", [town["name"] for town in near["near"]["towns"]])
        self.save(result)
        self.assertTrue(self.summary().startswith("Within 10 miles of Middleton, WI, "), self.summary())

    def test_a_home_the_list_does_not_have_is_refused(self):
        self.census_list()
        with self.assertRaisesRegex(ValueError, "can't find “Gotham, WI”"):
            self.where(home="Gotham, WI")

    def test_without_the_list_home_is_saved_and_the_draft_says_places_go_by_name(self):
        result = self.where(home="Middleton, WI", radius_miles=10)
        self.assertEqual(result["count"], 2)
        self.assertTrue(any("Distances from home weren't measured" in note and "by name alone" in note
                            for note in result["notes"]), result["notes"])
        self.assertEqual(result["preview"]["where"]["nearby"],
                         {"found": False, "have_list": False, "unmeasured": True, "failed": True})
        self.assertFalse((self.root / "data" / "places").exists())

    def test_with_the_miles_set_a_list_that_isnt_here_failed_to_download(self):
        # #394: the section said the list "downloads once you set the miles too" with the miles set and the download failed.
        self.save(self.where(home="Middleton, WI", radius_miles=10))
        self.assertEqual(self.view["where"]["nearby"], {"found": False, "have_list": False, "unmeasured": True, "failed": True})
        self.assertEqual(self.where(radius_miles=None)["preview"]["where"]["nearby"],
                         {"found": False, "have_list": False, "unmeasured": False, "failed": False})
        script = (Path(where_section.__file__).parents[1] / "static" / "profile" / "where.js").read_text(encoding="utf-8")
        self.assertIn("near.unmeasured", script)
        self.assertIn("couldn't be downloaded. The next check of the boards tries again.", script)

    def test_miles_set_without_a_download_tried_dont_say_it_failed(self):
        # #414: home and miles copied by init, or written by hand, said the list "couldn't be downloaded" before any
        # download was tried. Only a failed try, here or by a check of the boards, says so.
        text = self.config().decode("utf-8")
        self.assertIn('home = "Madison, WI"', text)
        self.assertIn("radius_miles = 25", text)
        self.assertEqual(self.view["where"]["nearby"], {"found": False, "have_list": False, "unmeasured": True, "failed": False})
        db = self.root / "data" / "pyrite.db"
        db.parent.mkdir(parents=True)
        patcher = mock.patch.object(store, "DB_PATH", db)
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(store.connect()) as conn:
            store.set_meta(conn, "places_missing_since", "2026-12-13T08:00:00")
            conn.commit()
        self.load()
        self.assertEqual(self.view["where"]["nearby"], {"found": False, "have_list": False, "unmeasured": True, "failed": True})
        script = (Path(where_section.__file__).parents[1] / "static" / "profile" / "where.js").read_text(encoding="utf-8")
        self.assertIn("near.failed", script)
        self.assertIn("which the next check of the boards downloads", script)

    def test_the_miles_are_a_number_in_range(self):
        for value in (0, -1, 251, "ten", True, [25]):
            with self.subTest(value), self.assertRaisesRegex(ValueError, "Miles from home"):
                self.where(radius_miles=value)
        self.census_list()
        self.assertEqual(self.where(radius_miles=25.0)["count"], 0)  # The page sends a number, as 25 or as 25.0.
        self.assertIn("radius_miles = 12.5", lf(self.where(radius_miles=12.5), "config"))
        self.assertIn("radius_miles = 30\n", lf(self.where(radius_miles=30.0), "config"))

    def test_taking_home_or_the_miles_off_says_what_is_left(self):
        self.census_list()
        result = self.where(home="")
        self.assertNotIn("home", tomllib.loads(lf(result, "config"))["location"])
        self.assertIn("Miles from home are set with no home to measure from, so they count for nothing yet.", result["notes"])
        result = self.where(radius_miles=None)
        self.assertNotIn("radius_miles", tomllib.loads(lf(result, "config"))["location"])
        self.assertTrue(any(note.startswith("Home is set with no miles") for note in result["notes"]), result["notes"])
        result = self.where(home="", radius_miles=None)
        self.assertEqual(result["count"], 2)
        self.assertFalse(any("home" in note.lower() for note in result["notes"]), result["notes"])
        self.save(result)
        self.assertFalse(self.summary().startswith("Within"), self.summary())

    def test_a_tested_place_says_how_far_it_is(self):
        self.census_list()
        within = self.where(local=[], local_exact=[], test="McFarland, WI")["preview"]["test"]
        self.assertEqual(within["after"], "local")
        self.assertRegex(within["why"], r"^It's \d\.\d miles from home, within your 25 miles\.$")
        past = self.where(local=[], local_exact=[], test="Janesville, WI")["preview"]["test"]
        self.assertEqual(past["after"], "out")
        self.assertRegex(past["why"], r"^It's 35 miles from home, past your 25 miles, and isn't one of your places\.$")

    def test_a_tested_place_says_when_miles_from_home_cannot_be_measured(self):
        # #333: no Census list here, so home itself counts by name, and anything else says why it wasn't measured.
        home = self.where(local=[], local_exact=[], test="Madison, WI")["preview"]["test"]
        self.assertEqual(home["after"], "local")
        self.assertEqual(home["why"], "It's your home town, which counts as local by name while miles from home can't be "
                                      "measured. The Census Bureau's list of places isn't downloaded yet.")
        near = self.where(local=[], local_exact=[], test="Middleton, WI")["preview"]["test"]
        self.assertEqual(near["after"], "out")
        self.assertIn("Miles from home can't be measured until the Census Bureau's list of places is downloaded", near["why"])

    # ---- The card on the hub ----

    def test_the_card_counts_places_and_patterns_apart(self):
        self.assertEqual(self.summary(), "Within 25 miles of Madison, WI, 11 location patterns, remote")
        self.save(self.where(places=["Springfield, IL", "Oak Park", "Evanston"]))
        self.assertEqual(self.summary(), "Within 25 miles of Madison, WI, 3 places and 11 patterns, remote")
        self.save(self.where(places=["Oak Park"], local=["sun prairie"], local_exact=[], accept_relocation=True))
        self.assertEqual(self.summary(), "Within 25 miles of Madison, WI, 1 place and 1 pattern, remote, will relocate")
        self.save(self.where(local=[], accept_remote=False))
        self.assertEqual(self.summary(), "Within 25 miles of Madison, WI, 1 place, no remote, will relocate")
        self.save(self.where(home="", radius_miles=None))
        self.assertEqual(self.summary(), "1 place, no remote, will relocate")


if __name__ == "__main__":
    unittest.main()


class WhereForm(support.ProfileSection):
    """Where you'll work, drafted from the example's profile as the page sends it."""

    def where(self, **changes):
        form = {key: self.view["where"][key] for key in
                ("places", "local", "local_exact", "accept_remote", "accept_relocation", "market")}
        return self.draft("where", {**form, **changes})

    def test_where_shows_the_patterns_and_the_area(self):
        where = self.view["where"]
        self.assertEqual(where["places"], [])
        self.assertIn("sun prairie", where["local"])
        self.assertIn(", WI\\b", where["local_exact"])
        self.assertEqual((where["accept_remote"], where["accept_relocation"]), (True, False))
        self.assertEqual(where["market"], {"state": "Wisconsin", "metro": "Madison, WI", "country": ""})
        self.assertIsNone(where["remote_home"])

    def test_an_unchanged_where_leaves_search_toml_byte_for_byte(self):
        before = (self.root / "profile" / "search.toml").read_bytes()
        result = self.where(test="Remote - US")
        self.assertEqual((result["changes"], result["count"]), ({}, 0))
        # The hand-written patterns, given back in another order, are no change either.
        self.assertEqual(self.where(local=self.view["where"]["local"][::-1])["changes"], {})
        self.assertEqual((self.root / "profile" / "search.toml").read_bytes(), before)

    def test_a_place_whose_code_could_be_a_state_or_a_country_says_how_its_read(self):
        # #404: "Kassel, DE" is Kassel, Delaware until something says it's in Germany, so the draft says so and how to
        # write the other. A city Pyrite knows abroad, or a town the Census list places in the state, needs no note.
        result = self.where(places=["Kassel, DE", "Hamburg, DE", "Madison, WI"], test="Kassel, Germany")
        notes = " ".join(result["notes"])
        self.assertIn("“Kassel, DE” matches a posting that writes “Kassel, DE” and one in Kassel, Delaware", notes)
        self.assertIn("write “Kassel, Germany”", notes)
        self.assertNotIn("Hamburg", notes)
        self.assertEqual(result["preview"]["test"]["after"], "out")
        self.assertEqual(self.where(places=["Hamburg, DE"], test="Hamburg, Germany")["preview"]["test"]["after"], "local")
        shutil.copytree(support.WORKSPACE / "data" / "places", self.root / "data" / "places")
        result = self.where(places=["Madison, WI", "Springfield, IL", "Kassel, DE"], test="Kassel, Germany")
        self.assertNotIn("is read as", " ".join(result["notes"]))
        # With the list here, a town it doesn't place in Delaware counts in Germany and in Delaware, since the list has
        # no neighbourhoods or areas, and the draft says how to choose.
        self.assertEqual(result["preview"]["test"]["after"], "local")
        self.assertIn("“Kassel, DE” counts as Kassel in Germany and in Delaware", " ".join(result["notes"]))
        self.assertNotIn("Springfield", " ".join(result["notes"]))

    def test_a_well_known_us_town_gets_no_note_before_the_census_list(self):
        # #427: before the list was downloaded, every IL, IN, CO, AR, ID and DE place was "read as ... since nothing says
        # it's in Israel", Chicago and Denver included. A town Pyrite knows in the state needs no note.
        self.assertFalse((self.root / "data" / "places").exists())
        towns = ["Chicago, IL", "Denver, CO", "Indianapolis, IN", "Boise, ID", "Little Rock, AR", "Wilmington, DE",
                 "Naperville, IL", "Fort Collins, CO", "Coeur d'Alene, ID", "Bentonville, AR", "Newark, DE", "Carmel, IN"]
        notes = " ".join(self.where(places=[*towns, "Kassel, DE"])["notes"])
        self.assertIn("“Kassel, DE” matches a posting that writes “Kassel, DE” and one in Kassel, Delaware", notes)
        for town in towns:
            with self.subTest(town):
                self.assertNotIn(town, notes)

    def test_adding_places_keeps_the_patterns_and_comments(self):
        result = self.where(places=["Springfield, IL", "Oak Park", "oak park", " "])
        config = lf(result, "config")
        self.assertIn('accept_relocation = false # onsite roles elsewhere are dropped\nplaces = ["Springfield, IL", "Oak Park"]\n', config)
        self.assertIn("# Either or both will do. Madison is tied to Wisconsin here", config)
        self.assertEqual(tomllib.loads(config)["location"]["local"], self.view["where"]["local"])
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["code"], [])  # Where you'll work never lets a draft say more.
        self.save(result)
        self.assertEqual(self.view["where"]["places"], ["Springfield, IL", "Oak Park"])
        config = lf(self.where(places=["Oak Park"]), "config")
        self.assertIn('places = ["Oak Park"]\n', config)

    def test_a_place_written_without_brackets_becomes_a_list(self):
        path = self.root / "profile" / "search.toml"
        path.write_bytes(path.read_bytes().replace(b"accept_remote = true", b'places = "Oak Park"\naccept_remote = true'))
        self.view = {**profile.view(), **steps.view()}
        self.assertEqual(self.view["where"]["places"], ["Oak Park"])
        self.assertEqual(tomllib.loads(lf(self.where(places=["Oak Park", "Evanston"]), "config"))["location"]["places"],
                         ["Oak Park", "Evanston"])

    def test_patterns_and_toggles_change_a_key_at_a_time(self):
        local = [p for p in self.view["where"]["local"] if p != "verona"] + ["\\bfitchburg\\b"]
        result = self.where(local=local, accept_remote=False, accept_relocation=True)
        config = lf(result, "config")
        self.assertIn("accept_remote = false      # US remote roles count\n", config)
        self.assertIn("accept_relocation = true # onsite roles elsewhere are dropped\n", config)
        self.assertIn("  '\\bfitchburg\\b',\n]", config)
        self.assertNotIn("'verona'", config)
        self.assertEqual(result["count"], 4)

    def test_the_area_for_the_industries_tab(self):
        result = self.where(market={"state": "Illinois", "metro": "", "country": "United States"})
        config = lf(result, "config")
        self.assertIn('[market]\nstate = "Illinois"\ncountry = "United States"\n', config)
        self.assertNotIn("metro =", config)
        self.assertIn('# model = "claude-sonnet-5-5"', config)  # Settings' key, left alone.
        notes = self.where(market={"state": "Ontario", "metro": "", "country": "Canada"})["notes"]
        self.assertTrue(any("United States only" in note for note in notes), notes)

    def test_a_bad_area_is_named_from_the_bls_list_when_pyrite_has_it(self):
        titles = {"17000": "Illinois -- Statewide", "C4418": "Springfield, IL MSA"}
        with mock.patch.object(market, "_fresh", return_value=True), \
                mock.patch.object(market, "area_titles", return_value=titles):
            self.assertEqual(self.where(market={"state": "Illinois", "metro": "Springfield, IL"})["notes"], [])
            notes = self.where(market={"state": "Illinoise", "metro": "Springfield"})["notes"]
        self.assertTrue(any("no state is called 'Illinoise'" in note for note in notes), notes)

    def test_a_location_is_judged_with_the_settings_as_drafted(self):
        for text, kind, why in (("Remote - US", "remote", "remote role open to you"),
                                ("Madison, Wisconsin", "local", "madison"),
                                ("Springfield, Illinois", "out", "won't relocate"),
                                ("Remote - Germany", "out", "open only somewhere else")):
            tested = self.where(test=text)["preview"]["test"]
            self.assertEqual((tested["now"], tested["after"]), (kind, kind), text)
            self.assertIn(why, tested["why"], text)
        tested = self.where(places=["Springfield, IL"], test="Springfield, Illinois")["preview"]["test"]
        self.assertEqual((tested["now"], tested["after"]), ("out", "local"))
        self.assertIn("“Springfield, IL”", tested["why"])
        tested = self.where(accept_remote=False, test="Remote - US")["preview"]["test"]
        self.assertEqual((tested["now"], tested["after"]), ("remote", "out"))

    def test_the_prospects_are_counted_before_and_after(self):
        path = self.root / "data" / "pyrite.db"
        with closing(store.connect(path)) as conn:
            for index, (location, status, source) in enumerate((
                    ("Madison, WI", "new", "greenhouse:a"), ("Remote - US", "new", "greenhouse:a"),
                    ("Springfield, IL", "new", "lever:b"), ("Springfield, IL", "applied", "lever:b"),
                    ("Springfield, IL", "new", "manual"))):
                conn.execute("INSERT INTO jobs (source_key, source_id, company, title, location, status, first_seen, last_seen) "
                             "VALUES (?, ?, 'Acme', 'Staff Engineer', ?, ?, '', '')", (source, str(index), location, status))
            conn.commit()
        with mock.patch.object(store, "DB_PATH", path):
            found = self.where(places=["Springfield, IL"], accept_remote=False)["preview"]["prospects"]
            self.assertEqual(found["total"], 3)  # Only prospects from the boards: not sent, and not added by hand.
            self.assertEqual((found["now"]["local"], found["now"]["remote"], found["now"]["out"]), (1, 1, 1))
            self.assertEqual((found["after"]["local"], found["after"]["remote"], found["after"]["out"]), (2, 0, 1))
            self.assertEqual([(m["location"], m["now"], m["after"]) for m in found["moves"]],
                             [("Remote - US", "remote", "out"), ("Springfield, IL", "out", "local")])
            notes = self.where(places=["Springfield, IL"])["notes"]
            self.assertTrue(any("pyrite rescore" in note for note in notes), notes)
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "none.db"):
            self.assertIsNone(self.where()["preview"]["prospects"])
        self.assertFalse((self.root / "data" / "none.db").exists())

    def test_bad_where_input_is_refused(self):
        for changes in ({"places": "Oak Park"}, {"places": ["Oak\nPark"]}, {"places": ["--"]}, {"places": ["x" * 200]},
                        {"local": ["(unclosed"]}, {"local": [".*"]}, {"local_exact": [3]}, {"accept_remote": "yes"},
                        {"market": "Illinois"}, {"market": {"state": "Illi\nnois"}}):
            with self.assertRaises(ValueError, msg=changes):
                self.where(**changes)
        # A hand-written pattern already in the file is kept as it is, even one the form wouldn't take today.
        self.assertEqual(self.where(local=self.view["where"]["local"])["changes"], {})

    def test_where_says_what_it_holds_on_the_hub(self):
        step = next(s for s in profile.view()["steps"] if s["id"] == "where")
        self.assertEqual(step["summary"], "Within 25 miles of Madison, WI, 11 location patterns, remote")
        self.assertNotIn("Until it's built", step["meanwhile"])


class WholeState(support.ProfileSection):
    """A whole state under places counts every town in it, by its name or its code, and none of another's."""

    where = Where.where

    READ = (  # What's listed, the postings' places in it, and those that aren't.
        (("Ohio", "OH", "ohio", "US-OH", "State of Ohio", "Ohio, USA"),
         ("Dayton, OH", "US-OH-Dayton", "Dayton, OH, United States", "Columbus, Ohio", "dayton, oh", "Dayton OH 45402", "OH - Dayton", "OH-Dayton",
          "DAYTON, OHIO", "Dayton or Columbus, OH", "Austin, TX | Dayton, OH", "Austin, TX / Dayton, OH", "Cincinnati, OH/KY", "Delaware, OH", "Ohio",
          "Central Ohio", "Remote - Ohio"),
         ("Ohio City, TX", "Fargo, ND", "Oh, hello", "Remote - US", "Hybrid", "")),
        (("Georgia", "GA"), ("Atlanta, GA", "Macon, Georgia", "Peachtree Center, Georgia", "Georgia"),
         ("Tbilisi, Georgia", "Batumi, Georgia | Berlin, Germany", "Republic of Georgia", "Georgia, AL")),
        (("Indiana", "IN"), ("Gary, IN", "Indianapolis, Indiana", "Fort Wayne IN Plant 4"), ("Bengaluru, IN", "WORK IN OFFICE", "Indiana, PA")),
        (("Delaware", "DE"), ("Wilmington, DE", "Dover, Delaware"), ("Berlin, DE", "Hamburg, DE", "Delaware, OH", "DE PERE, WI")),
        (("Colorado", "CO"), ("Denver, CO", "Colorado Springs, CO"), ("Bogota, CO", "Colorado City, TX")),
        (("California", "CA"), ("Fresno, CA", "Los Angeles, California"), ("Toronto, CA", "Toronto, ON, CA", "CA-ON-Toronto", "Tijuana, Baja California, Mexico")),
        (("Tennessee", "TN"), ("Nashville, TN", "Nashville, TN / Bengaluru, India"), ("Chennai, TN", "Chennai, TN, India")),
        (("South Carolina", "SC"), ("Charleston, SC",), ("Joinville, SC, Brazil", "BR-SC-Joinville")),
        (("Virginia", "VA"), ("Richmond, VA", "Virginia Beach"), ("Charleston, West Virginia", "West Virginia University", "VA Hospital, Dayton, OH")),
        (("Kansas", "KS"), ("Wichita, KS",), ("Kansas City, MO",)),
        (("Oregon", "OR"), ("Salem, OR", "Salem, OR USA"), ("REMOTE OR OFFICE", "Salem, OR, India", "Oregon, WI")),
        (("New Mexico", "NM"), ("Santa Fe, NM",), ("New Cairo, Egypt", "New Orleans, LA")),
        (("NY", "New York State", "State of New York"), ("Buffalo, NY", "Buffalo, New York", "New York, NY"), ("Newark, NJ",)),
        (("WA", "Washington State"), ("Seattle, WA", "Spokane, Washington"), ("Washington, DC", "Perth, WA, Australia", "AU-WA-Perth")),
        # By name alone, these two are the city, as they were.
        (("New York",), ("New York, NY",), ("Buffalo, NY",)),
        (("Washington",), ("Washington, DC",), ("Seattle, WA",)),
    )

    def test_every_town_in_a_state_you_list_is_local(self):
        # The towns called what a state is, which the whole list has and the tests' few lines of it don't.
        folder = self.root / "places"
        folder.mkdir()
        named = "".join(f"{state}\t{town} city\t{at}.5\t-85.5\n" for at, (town, state) in enumerate(
            (("Delaware", "OH"), ("Indiana", "PA"), ("Oregon", "WI"), ("Georgia", "AL")), 40))
        (folder / "places.tsv").write_text(support.PLACES + named, encoding="utf-8", newline="\n")
        places = mock.patch.object(nearby, "folder", lambda: folder)
        places.start()
        self.addCleanup(places.stop)
        for listed, inside, outside in self.READ:
            for place in listed:
                cfg = {"location": {"places": [place], "accept_remote": False}}
                for location, found in (*((each, place) for each in inside), *((each, None) for each in outside)):
                    with self.subTest(place=place, location=location):
                        self.assertEqual(score.your_place(location, cfg), found)
                        self.assertEqual(score.classify_location(location, "", cfg) == "local", found is not None)

    def test_every_state_is_read_by_its_name_and_by_its_code(self):
        # Before the Census list is here and after, with a town Pyrite knows where the code is a country's too.
        towns = {"DE": "Wilmington", "IN": "Indianapolis", "IL": "Chicago", "CO": "Denver", "AR": "Little Rock", "ID": "Boise"}
        for folder in (support.WORKSPACE / "data" / "places", Path("/nonexistent-places")):
            with mock.patch.object(nearby, "folder", lambda folder=folder: folder):
                self.assertEqual(nearby.have(), folder.name == "places")
                for code, name in score.US_STATES.items():
                    town, other = towns.get(code, "Fairview"), "WI" if code != "WI" else "OH"
                    for place in (code, f"{name} State" if name in ("New York", "Washington") else name):
                        with self.subTest(place=place, listed=nearby.have()):
                            cfg = {"location": {"places": [place]}}
                            kinds = [score.classify_location(each, "", cfg) for each in (
                                f"{town}, {code}", f"{town}, {name}", f"US-{code}-{town}", f"Fairview, {other}")]
                            self.assertEqual(kinds, ["local", "local", "local", "out"])

    def test_a_town_a_list_of_places_or_a_dealbreaker_reads_as_before(self):
        self.assertIsNone(score.your_place("Dayton, OH", {"location": {"places": ["Columbus, OH"]}}))
        cfg = {"location": {"places": ["OH"]}, "dealbreakers": {"places": ["Ohio"]}}
        self.assertEqual(dealbreakers.check({"location": "Dayton, OH"}, cfg), [])
        self.assertEqual([hit["rule"] for hit in dealbreakers.check({"location": "Columbus, Ohio"}, cfg)], ["places"])

    def test_the_page_answers_the_same_and_says_how_to_write_the_two_that_are_cities(self):
        tested = self.where(places=["Ohio"], test="Dayton, OH")["preview"]["test"]
        self.assertEqual((tested["now"], tested["after"], tested["said"]), ("out", "local", "Kept, as a job in your area"))
        self.assertEqual(tested["why"], "It matches “Ohio”, one of your places.")
        self.assertEqual(self.where(places=["Ohio"], test="Ohio City, TX")["preview"]["test"]["after"], "out")
        page = (support.CODE_ROOT / "tools/pyrite/static/profile/where.js").read_text(encoding="utf-8")
        self.assertIn("For all of New York or Washington state, write NY or WA: the name alone is the city.", page)

    def test_what_the_older_rules_left_out_in_your_state_is_read_again_once(self):
        cfg = {**support.CFG, "location": {"places": ["Ohio"], "accept_remote": True}}
        with closing(store.connect(self.root / "data" / "pyrite.db")) as conn:
            store.set_meta(conn, store.SCORING_VERSION, "14")
            for sid, place in (("1", "Dayton, OH"), ("2", "Fargo, ND")):
                conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                             "VALUES ('lever:b', ?, 'location', ?, 'Initech', 'Principal Firmware Engineer', ?, '')", (sid, store.now(), place))
            self.assertEqual(discover._read_newer_scoring(conn, cfg), {("lever:b", "1")})
            self.assertEqual(discover._read_newer_scoring(conn, cfg), set())


class LeftOut(support.ProfileSection):
    """A sample of the places the filters leave out, and which a change would let in (#215)."""

    where = Where.where

    def test_the_places_left_out_are_sampled_and_a_new_place_says_what_it_lets_in(self):
        path = self.root / "data" / "pyrite.db"
        path.parent.mkdir(exist_ok=True)
        with closing(store.connect(path)) as conn:
            for sid, place, reason in (("1", "Springfield, IL", "location"), ("2", "Berlin, Germany", "location"),
                                       ("3", "Madison, WI", "title")):
                conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                             "VALUES ('lever:b', ?, ?, ?, 'Initech', 'Staff Firmware Engineer', ?, '')",
                             (sid, reason, store.now(), place))
            conn.commit()
        with mock.patch.object(store, "DB_PATH", path):
            left = self.where()["preview"]["left_out"]
            self.assertEqual((left["total"], left["let_in_count"]), (2, 0))
            self.assertEqual(sorted(row["location"] for row in left["sample"]), ["Berlin, Germany", "Springfield, IL"])
            left = self.where(places=[*self.view["where"]["places"], "Springfield, IL"])["preview"]["left_out"]
            self.assertEqual([row["location"] for row in left["let_in"]], ["Springfield, IL"])
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "none.db"):
            self.assertIsNone(self.where()["preview"]["left_out"])
