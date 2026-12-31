"""What your kind of work pays in each metro area, after taxes and prices, against the same work at home: 200,000 in one
city isn't 200,000 in another."""
import csv
import io
import zipfile
import zlib
from datetime import date
from unittest import mock

from support import CFG  # noqa: F401 - Imported first, for the throwaway workspace.

from pyrite import prices, publicfile, relocate, wages
from test_relocate import FIXTURE, FictionalPrices

HEADS = ["Area", "SocCode", "GeoLvl", "Level1", "Level2", "Level3", "Level4", "Average", "Label"]
WORK, TEACHING = "17-2112", "25-2021"
# Madison's own figure, one with its neighbours', the state's for want of one, the country's for want of that, and one left blank.
HOURLY = {"90001": ("1", "50.00"), "90002": ("1", "80.00"), "90003": ("2", "50.00"), "90004": ("3", "40.00"), "90005": ("4", "55.00")}
PEOPLE = [("90001", "", "Madison, WI", "Metropolitan Statistical Area", 600), ("90001", "1", "Dane County, WI", "County or equivalent", 600),
          ("90002", "", "Sunnydale-Hill Valley, CA", "Metropolitan Statistical Area", 9), ("90002", "2", "Sunny County, CA", "County or equivalent", 9),
          ("90003", "", "Pawnee-Eagleton, IN", "Metropolitan Statistical Area", 9), ("90003", "3", "Pawnee County, IN", "County or equivalent", 9),
          ("90004", "", "Springfield-Shelbyville, MO-IL", "Metropolitan Statistical Area", 400), ("90004", "4", "Spring County, MO", "County or equivalent", 300),
          ("90004", "5", "Shelby County, IL", "County or equivalent", 60), ("90004", "6", "Ogden County, IL", "County or equivalent", 40),
          ("90005", "", "Arlen, TX", "Metropolitan Statistical Area", 9), ("90005", "7", "Heimlich County, TX", "County or equivalent", 9),
          ("90006", "", "Twin Peaks, WA", "Micropolitan Statistical Area", 9), ("90006", "8", "Twin County, WA", "County or equivalent", 9),
          ("90007", "", "Ponce, PR", "Metropolitan Statistical Area", 9), ("90007", "9", "Ponce Municipio, PR", "County or equivalent", 9)]


def pay_zip(rows=None, heads=HEADS, name="ALC_Export.csv") -> bytes:
    rows = rows if rows is not None else [
        *([area, WORK, level, "1", "2", "3", "4", hourly, ""] for area, (level, hourly) in HOURLY.items()),
        *([area, TEACHING, "1", "1", "2", "3", "4", "62000", "Annual Wage"] for area in HOURLY),
        ["90001", "11-1011", "1", "", "", "", "", "", "High Wage"], ["90006", WORK, "1", "1", "2", "3", "4", "99", ""]]
    made = io.StringIO()
    csv.writer(made).writerows([heads, *rows])
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr(name, made.getvalue())
    return blob.getvalue()


def people_csv(rows=PEOPLE) -> bytes:
    made = io.StringIO()
    csv.writer(made).writerows([["CBSA", "MDIV", "STCOU", "NAME", "LSAD", "POPESTIMATE2024", "POPESTIMATE2025"], *([code, "", county, name, kind, 1, n] for code, county, name, kind, n in rows)])
    return made.getvalue().encode("latin-1")


def served(pay: bytes | None = None, people: bytes | None = None, year: int = 2026):
    def fetch(url: str) -> bytes:
        if "OFLC_Wages" in url and f"{year}-{year % 100 + 1}" in url:
            return pay or pay_zip()
        if "popest" in url and "est2025" in url:
            return people or people_csv()
        raise publicfile.Missing("answered 404.")
    return mock.patch.object(publicfile, "download", side_effect=fetch)


class Wages(FictionalPrices):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(wages, "FEWEST_METROS", 3), mock.patch.object(wages, "_today", return_value=date(2026, 12, 31))):
            patch.start()
            self.addCleanup(patch.stop)
        self.clear()
        self.addCleanup(self.clear)

    @staticmethod
    def clear():
        wages.PAY.forget()
        wages.PAY.path().unlink(missing_ok=True)

    def view(self, code: str = WORK, cfg: dict | None = None, **relocation) -> dict:
        found = wages.view(cfg or self.config(**relocation), [code])
        return {**found, "work": found["works"].get(code)}

    def metros(self, **settings) -> dict[tuple[str, str], dict]:
        with served():
            return {(one["code"], state): one for state, some in self.view(**settings)["work"]["metros"].items() for one in some}


class Compared(Wages):
    def test_each_metro_is_what_the_work_pays_there_and_what_that_is_worth_at_home(self):
        cfg = self.config()
        here = relocate.home(cfg)
        found = self.metros()
        self.assertEqual(found["90001", "WI"], {"code": "90001", "name": "Madison, WI", "people": 600, "pay": 104000, "worth": 104000, "change": 0, "band": 3, "level": 1, "home": True, "most": "WI"})
        sunny = found["90002", "CA"]
        self.assertEqual(sunny["pay"], 166400)
        self.assertAlmostEqual(sunny["worth"], relocate.worth_at_home(here, prices.metro("90002"), "CA", "Sunnydale", 166400), delta=50)
        self.assertLess(sunny["worth"], sunny["pay"])
        self.assertEqual(sunny["change"], round((sunny["worth"] / 104000 - 1) * 100))

    def test_the_same_pay_is_worth_more_where_its_cheaper(self):
        pawnee = self.metros()["90003", "IN"]
        self.assertEqual((pawnee["pay"], pawnee["level"]), (104000, 2))
        self.assertGreater(pawnee["worth"], 104000)
        self.assertGreater(pawnee["band"], 3)

    def test_the_countrys_figure_is_no_figure_for_a_place(self):
        self.assertNotIn(("90005", "TX"), self.metros())
        with served():
            self.assertEqual(self.view()["work"]["states"]["TX"], {"none": wages.NO_FIGURE})

    def test_a_metro_across_two_states_is_taxed_by_each_and_a_state_is_its_metros_by_people(self):
        rows = [[area, WORK, "1", "", "", "", "", hourly, ""] for area, hourly in (("90001", "50"), ("90002", "80"), ("90003", "50"), ("90004", "40"), ("90005", "90"))]
        people = [*PEOPLE, ("90001", "10", "Border County, IL", "County or equivalent", 300)]
        with served(pay_zip(rows), people_csv(people)):
            work = self.view()["work"]
        self.assertEqual({state: [one["code"] for one in some] for state, some in work["metros"].items() if state in ("MO", "IL")}, {"MO": ["90004"], "IL": ["90001", "90004"]})
        illinois = work["states"]["IL"]  # 300 people round Madison and 100 round Shelbyville.
        self.assertEqual(illinois["pay"], round((300 * 104000 + 100 * 83200) / 400))
        worths = [one["worth"] for one in work["metros"]["IL"]]
        self.assertAlmostEqual(illinois["worth"], (300 * worths[0] + 100 * worths[1]) / 400, delta=60)
        self.assertNotEqual(work["metros"]["MO"][0]["worth"], work["metros"]["IL"][1]["worth"])

        self.assertEqual([(one["code"], one["most"], one.get("side")) for one in work["metros"]["IL"]], [("90001", "WI", 33), ("90004", "MO", 25)])
        self.assertEqual([one.get("side") for one in work["metros"]["MO"]], [75])

    def test_a_metro_is_taxed_as_its_first_city_and_placed_by_all_its_people(self):
        found = self.metros()["90004", "MO"]
        here = relocate.home(self.config())
        with mock.patch.object(relocate, "worth_at_home", return_value=1.0) as asked:
            self.metros()
        self.assertIn(mock.call(here, prices.metro("90004"), "MO", "Springfield", 83200), asked.call_args_list)
        self.assertEqual(found["people"], 400)
        # Few of its people are on this side of the line, and it's still the larger area.
        people = [*PEOPLE, ("90001", "10", "Border County, IL", "County or equivalent", 1)]
        rows = [[area, WORK, "1", "", "", "", "", "50", ""] for area in HOURLY]
        with served(pay_zip(rows), people_csv(people)):
            self.clear()
            self.assertEqual([one["code"] for one in self.view()["work"]["metros"]["IL"]], ["90001", "90004"])

    def test_the_states_figure_stands_only_for_the_state_its_from(self):
        """Springfield's is Missouri's, for want of one of its own, and says nothing of Illinois."""
        found = self.metros()
        self.assertEqual(found["90004", "MO"]["level"], 3)
        self.assertNotIn(("90004", "IL"), found)
        with served():
            self.assertEqual(self.view()["work"]["states"]["IL"], {"none": wages.NO_FIGURE})

    def test_a_state_mostly_on_borrowed_figures_says_so(self):
        with served():
            states = self.view()["work"]["states"]
        self.assertTrue(states["MO"]["borrowed"])
        self.assertTrue(states["IN"]["borrowed"])
        self.assertNotIn("borrowed", states["CA"])

    def high(self, *areas, home="150", others="130", people=PEOPLE, cfg=None):
        """Pay for one occupation where `areas` say only that it's high."""
        rows = [[area, WORK, "1", "", "", "", "", "" if area in areas else home if area == "90001" else others, "High Wage"] for area in HOURLY]
        with served(pay_zip(rows), people_csv(people)):
            self.clear()
            return self.view(cfg=cfg)["work"]

    def test_pay_only_said_to_be_high_is_never_ranked_as_if_it_were_the_least_that_can_be(self):
        work = self.high("90002")  # Sunnydale is dear, so $239,200 there is worth much less than $312,000 at home. It may pay twice that.
        sunny = work["metros"]["CA"][0]
        self.assertEqual((sunny["pay"], sunny["top"], "band" in sunny, "worth" in sunny), (wages.TOP, True, False, False))
        self.assertEqual(work["states"]["CA"], {"none": wages.TOO_HIGH})
        # Where even the least it can be is worth much more than home, it's sure.
        self.assertEqual(self.high("90003", home="60")["metros"]["IN"][0]["band"], 5)

    def test_a_state_is_averaged_without_the_areas_only_said_to_be_high(self):
        more = [*PEOPLE, ("90003", "11", "Border County, CA", "County or equivalent", 200)]
        said = self.high("90002", people=more)["states"]["CA"]
        self.assertEqual((said["pay"], said["without"]), (130 * 2080, ["Sunnydale-Hill Valley, CA"]))
        # With more of the state in one, the rest's average would be too low.
        more[-1] = (*more[-1][:4], 60)
        self.assertEqual(self.high("90002", people=more)["states"]["CA"], {"none": wages.TOO_HIGH})

    def test_a_home_only_said_to_be_high_leaves_nothing_to_set_the_others_against(self):
        for cfg in (None, {"market": {"state": "Wisconsin"}}):
            work = self.high("90001", cfg=cfg)
            self.assertEqual((work["home"], work["none"], work["metros"]), (None, wages.HOME_TOO_HIGH, {}))

    def test_a_home_whose_only_figure_is_the_next_states_has_none(self):
        self.assertEqual(self.metros(cfg={"market": {"metro": "Springfield-Shelbyville, MO-IL", "state": "Missouri"}})["90004", "MO"]["home"], True)
        with served():
            work = self.view(cfg={"market": {"metro": "Springfield-Shelbyville, MO-IL", "state": "Illinois"}})["work"]
        self.assertIsNone(work["home"])
        self.assertIn("is for Missouri,", work["none"])

    def test_a_split_occupation_isnt_mixed_with_one_the_projections_list(self):
        rows = [[area, code, "1", "", "", "", "", hourly, ""] for area in HOURLY for code, hourly in (("25-9042", "20"), ("25-9043", "20"), ("25-9044", "30"))]
        with served(pay_zip(rows)):
            self.assertIsNone(self.view("25-9045")["work"]["home"])
            self.assertEqual(wages.view(self.config(), ["25-9045"], listed={"25-9044": "Teaching Assistants, Postsecondary"})["works"]["25-9045"]["home"], 41600)

    def test_work_the_file_splits_finer_takes_the_figure_its_parts_share(self):
        rows = [[area, code, "1", "", "", "", "", hourly, ""] for area in HOURLY for code, hourly in (("13-1021", "40"), ("13-1022", "40"), ("51-2021", "20"), ("51-2022", "30"))]
        with served(pay_zip(rows)):
            self.assertEqual(self.view("13-1020")["work"]["home"], 83200)
            apart = self.view("51-2028")["work"]
        self.assertEqual((apart["home"], apart["none"]), (None, wages.NONE_ANYWHERE))

    def test_with_only_a_state_for_home_its_set_against_the_states_own_average(self):
        with served():
            shown = self.view(cfg={"market": {"state": "Wisconsin"}})
        self.assertEqual((shown["home"], shown["state"]), ("Wisconsin", "WI"))
        wisconsin = shown["work"]["states"]["WI"]
        self.assertEqual((wisconsin["pay"], wisconsin["change"], wisconsin["band"]), (104000, 0, 3))
        self.assertLess(shown["work"]["home"], 104000)  # Madison costs more than the state does as a whole.
        self.assertTrue(shown["whole_state"])
        with served():
            self.assertFalse(self.view()["whole_state"])

    def test_a_home_metro_with_no_price_level_leaves_its_state_and_says_so(self):
        with served():
            shown = self.view(cfg={"market": {"state": "Wisconsin", "metro": "Bedrock, WI"}})
        self.assertEqual(shown["home"], "Wisconsin")
        self.assertIn("'Bedrock, WI'", shown["missed"])
        self.assertTrue(shown["work"]["states"]["CA"]["band"])

    def test_whose_taxes_and_housing_it_goes_by(self):
        for settings, said in (({}, "a single person who rents"), ({"filing": "married", "housing": "own"}, "a married couple with one income who own their home")):
            with served():
                self.assertEqual(self.view(**settings)["for"], said)

    def test_what_would_match_your_pay_now_when_its_set(self):
        self.assertNotIn("matches", self.metros()["90002", "CA"])
        found = self.metros(current_pay=120_000)
        here = relocate.home(self.config(current_pay=120_000))
        self.assertEqual(found["90002", "CA"]["matches"], relocate.matching(here, prices.metro("90002"), "CA", "Sunnydale"))
        self.assertNotIn("matches", found["90001", "WI"])

    def test_pay_given_by_the_year_isnt_multiplied(self):
        with served():
            self.assertEqual(self.view(TEACHING)["work"]["home"], 62000)

    def test_no_figure_at_home_leaves_nothing_to_set_the_others_against(self):
        with served(pay_zip([["90001", WORK, "4", "", "", "", "", "50", ""], *([area, WORK, "1", "", "", "", "", "50", ""] for area in ("90002", "90003", "90004"))])):
            work = self.view()["work"]
        self.assertEqual(work["states"]["CA"], {"none": wages.NONE_AT_HOME})
        self.assertEqual(work["metros"], {})

    def test_work_the_file_doesnt_have(self):
        with served():
            self.assertEqual(self.view("99-9999")["work"]["states"]["CA"], {"none": wages.NO_FIGURE})

    def test_the_bands_meet_where_they_say(self):
        self.assertEqual([wages.band(change) for change in (-16, -15, -6, -5, 5, 6, 15, 16)], [1, 2, 2, 3, 3, 4, 4, 5])


class Asked(Wages):
    def test_with_no_home_it_says_what_to_set_and_asks_for_nothing(self):
        with served() as asked:
            shown = self.view(cfg={"market": {}})
        self.assertEqual((shown["tab"], shown["works"], asked.call_count), ("profile/where", {}, 0))
        self.assertIn("Set your metro area or state", shown["needs"])
        self.assertIn("'Bedrock, WI'", wages.view({"market": {"metro": "Bedrock, WI"}}, [WORK])["needs"])

    def test_no_price_levels_is_said(self):
        self.prices_path.unlink()
        with served(), mock.patch.object(prices, "_download", side_effect=prices.Unavailable("apps.bea.gov answered 503.")):
            shown = self.view()
        self.assertIn("apps.bea.gov answered 503.", shown["failed"])
        self.assertEqual(shown["works"], {})

    def test_try_again_asks_at_once_after_a_failure(self):
        with mock.patch.object(publicfile, "download", side_effect=publicfile.Unavailable("flag.dol.gov answered 503.")):
            self.assertIn("503", self.view()["failed"])
        with served():
            self.assertIn("503", self.view()["failed"], "it waits an hour by itself")
            again = wages.view(self.config(), [WORK], True)
        self.assertEqual((again["failed"], again["works"][WORK]["home"]), ("", 104000))

    def test_the_newest_year_out_and_what_its_called(self):
        with served() as asked:
            shown = self.view()
            self.view()
        self.assertEqual(shown["source"], {"period": "July 2026 to June 2027", "url": wages.ABOUT})
        self.assertEqual([call.args[0].rsplit("/", 1)[1] for call in asked.call_args_list], ["OFLC_Wages_2026-27.zip", "cbsa-est2026-alldata.csv", "cbsa-est2025-alldata.csv"])
        self.assertFalse([call for call in asked.call_args_list if WORK in call.args[0] or "WI" in call.args[0]])

    def test_before_july_or_with_this_years_not_out_its_the_year_before(self):
        for today, expected in ((date(2027, 6, 30), "July 2026 to June 2027"), (date(2027, 7, 2), "July 2026 to June 2027")):
            with self.subTest(today=today), mock.patch.object(wages, "_today", return_value=today), served():
                self.clear()
                self.assertEqual(self.view()["source"]["period"], expected)

    def test_a_file_that_isnt_what_it_should_be_is_never_kept(self):
        cases = {"no zip": (b"<html>", None), "other files": (pay_zip(name="readme.csv"), None), "no average": (pay_zip(heads=[*HEADS[:7], "X", "Label"]), None),
                 "no level": (pay_zip(heads=["Area", "SocCode", "X", *HEADS[3:]]), None), "no rows": (pay_zip([]), None), "no people": (None, b"a,b\n1,2\n"), "few metros": (None, people_csv(PEOPLE[:4]))}
        for name, (pay, people) in cases.items():
            with self.subTest(name), served(pay, people):
                self.clear()
                shown = self.view()
                self.assertTrue(shown["failed"])
                self.assertIsNone(shown["source"])
                self.assertFalse(wages.PAY.path().exists())

    def test_one_that_would_unpack_to_more_than_a_file_of_figures_is_refused(self):
        with served(), mock.patch.object(wages, "MOST_UNPACKED", 100):
            self.assertIn("wasn't the", self.view()["failed"])

    def test_a_kept_file_broken_since_is_fetched_again(self):
        for text in ("{", "[]", '{"start": 2026}', '{"start": 2026, "metros": {"1": {"WI": 5}}, "pay": {"17-2112": [1, 2]}, "level": {"17-2112": "1"}}',
                     '{"start": 2026, "metros": {"1": {"WI": "x"}}, "pay": {"17-2112": [1]}, "level": {"17-2112": "1"}}'):
            with self.subTest(text=text), served() as asked:
                wages.PAY.forget()
                wages.PAY.path().parent.mkdir(parents=True, exist_ok=True)
                wages.PAY.path().write_text(text, encoding="utf-8")
                self.assertEqual(self.view()["work"]["home"], 104000)
                self.assertTrue(asked.call_count)

    def test_a_metro_the_price_levels_dont_have_is_passed_over(self):
        self.assertEqual({code for code, _state in self.metros()} - {metro[0] for metro in FIXTURE["metros"]}, set())
        extra = [*PEOPLE, ("90009", "", "Bedrock, WI", "Metropolitan Statistical Area", 9), ("90009", "9", "Bedrock County, WI", "County or equivalent", 9)]
        rows = [*([area, WORK, "1", "", "", "", "", "50", ""] for area in HOURLY), ["90009", WORK, "1", "", "", "", "", "50", ""]]
        with served(pay_zip(rows), people_csv(extra)):
            self.clear()
            work = self.view()["work"]
        self.assertEqual([one["code"] for one in work["metros"]["WI"]], ["90001"])
        self.assertEqual(work["left"], {"WI": ["Bedrock, WI"]})

    def test_a_zip_damaged_inside_is_said_like_any_other(self):
        with served(), mock.patch.object(wages, "_rows", side_effect=zlib.error("bad")):
            self.assertIn("wasn't the table", self.view()["failed"])


if __name__ == "__main__":
    import unittest
    unittest.main()
