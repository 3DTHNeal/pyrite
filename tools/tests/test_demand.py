"""Which states have more of your work, now and in ten years: read from the states' own projections, judged once here for the
map, its list and its words, and never made to look surer than the figures are."""
import contextlib
import copy
import csv
import http.client
import io
import json
import threading
import tomllib
import unittest
from unittest import mock

from support import CFG  # Imported first, for the throwaway workspace.

from pyrite import confirm, demand, prices, profile, publicfile, store, wages

HEADS = ["stfips", "areaname", "code", "name", "baseyear", "base", "projyear", "proj", "change", "percentchange", "avgannualopenings"]
TITLES = {"17-2112": "Industrial Engineers", "15-1252": "Software Developers", "11-9041": "Architectural and Engineering Managers",
          "29-1141": "Registered Nurses", "17-2141": "Mechanical Engineers", "15-2051": "Data Scientists", "39-2011": "Animal Control Workers",
          "11-3021": "Computer and Information Systems Managers", "15-1211": "Computer Systems Analysts (SOC 2018)"}
FILE = "https://files.example/longterm.csv?signed=1"
NAMES = {**demand.US_STATES, "US": " United States", "PR": "Puerto Rico"}
EVERYDAY = {"25-2021": "Elementary School Teachers", "31-1131": "Nursing Assistants", "49-9021": "Heating Mechanics", "53-3032": "Truck Drivers", "43-6014": "Secretaries",
            "53-7065": "Stockers", "35-3023": "Counter Workers", "31-1120": "Home Health Aides"}
TOTAL = 1_000_000  # Jobs of every kind in each state, and a hundred times that in the country.


def row(state: str, code: str, jobs, change=5.0, openings=700, years=(2022, 2032)) -> list:
    return ["0", NAMES[state], code, TITLES.get(code, "Total, All Occupations"), years[0], jobs, years[1], 1, 1, change, openings]


# The US has 2 industrial engineers in every 1,000 jobs, and most states about that.
ENGINEERS = {"WI": (3200, 13.5), "CO": (1800, -6.0), "WY": (90, 40.0), "CA": (900, 8.0), "TX": (2600, 1.0), "OH": (1000, 5.0)}


def table(*more: list, states: tuple[str, ...] = tuple(demand.US_STATES), leave: tuple[str, ...] = (), years: dict | None = None) -> bytes:
    """The projections as they come, for `states`: `more` rows, in place of any for the same state and work, less the columns to `leave` out."""
    rows = {}
    for state in (*states, "PR", "US"):
        between = (years or {}).get(state, (2022, 2032))
        rows[state, "00-0000"] = row(state, "00-0000", TOTAL * 100 if state == "US" else TOTAL, 3.0, 9, between)
        for code in TITLES:
            jobs, change = ENGINEERS.get(state, (2000, 5.0)) if code == "17-2112" else (2000, 5.0)
            rows[state, code] = row(state, code, 200_000 if state == "US" else jobs, change, 700, between)
    rows.pop(("NV", "17-2112"), None)
    rows |= {(next(abbr for abbr, name in NAMES.items() if name == one[1]), one[2]): one for one in more}
    made = io.StringIO()
    written = csv.writer(made)
    for line in [HEADS, *rows.values()]:
        written.writerow([cell for head, cell in zip(HEADS, line, strict=True) if head not in leave])
    return b"\xef\xbb\xbf" + made.getvalue().encode()


def served(body: bytes | None = None):
    """Projections Central's two answers: where the file is, and the file."""
    held = table() if body is None else body
    return mock.patch.object(publicfile, "download", side_effect=lambda url: json.dumps({"content": FILE}).encode() if url == demand.PROJECTIONS else held)


def refused(why: str = "no"):
    return mock.patch.object(publicfile, "download", side_effect=publicfile.Unavailable(why))


class Kept(unittest.TestCase):
    """Each test starts with no figures, and none of them reach the web."""

    def setUp(self):
        self.addCleanup(self._clear)
        self._clear()
        for patch in (mock.patch.object(prices, "data", side_effect=prices.Unavailable("off")), mock.patch.object(wages.PAY, "get", return_value=(None, "off"))):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    @contextlib.contextmanager
    def old():
        """What's kept is past its month, and newer figures are looked for at once rather than behind the page."""
        class AtOnce:
            def __init__(self, target, daemon):
                self.start = target
        with mock.patch.object(demand.WORK, "old", return_value=True), mock.patch.object(publicfile.threading, "Thread", AtOnce):
            yield

    @staticmethod
    def _clear():
        demand.WORK.forget()
        demand.WORK.path().unlink(missing_ok=True)

    def view(self, occupations=("17-2112",), cfg: dict | None = None, again: bool = False) -> dict:
        held = copy.deepcopy(cfg or CFG)
        held["market"] = {"state": "Wisconsin", **(held.get("market") or {}), "occupations": list(occupations)}
        return demand.view(held, [], again=again)

    def states(self, half: str, body: bytes | None = None) -> dict:
        """What's said of each state for industrial engineers, now or later."""
        with served(body):
            return {state: said[half] for state, said in self.view()["occupations"][0]["states"].items()}


class Now(Kept):
    def test_a_state_is_shaded_by_how_common_the_work_is_against_the_whole_country(self):
        with served():
            shown = self.view()["occupations"][0]
        self.assertEqual((shown["code"], shown["title"], shown["us"]["per"]), ("17-2112", "Industrial Engineers", 2.0))
        states = {state: said["now"] for state, said in shown["states"].items()}
        self.assertEqual({state: states[state]["band"] for state in ("WI", "TX", "CO", "OH", "CA")}, {"WI": 5, "TX": 4, "CO": 3, "OH": 2, "CA": 1})
        self.assertEqual(states["WI"], {"band": 5, "says": "Much more common", "jobs": 3200, "per": 3.2, "share": 1.6})

    def test_every_state_is_there_and_one_with_no_figure_or_few_jobs_is_never_the_lowest_shade(self):
        with served():
            states = self.view()["occupations"][0]["states"]
        self.assertEqual((set(states), len(states)), (set(demand.US_STATES), 51))
        self.assertEqual(states["NV"], {"now": {"none": demand.NO_FIGURE}, "later": {"none": demand.NO_FIGURE}})
        self.assertEqual(states["WY"], {"now": {"none": demand.FEW, "jobs": 90, "per": 0.09}, "later": {"none": demand.FEW}})

    def test_few_is_under_a_hundred(self):
        self.assertEqual(["band" in demand._now([jobs, 1.0, 1], TOTAL, 2.0) for jobs in (90, 99.9, 100)], [False, False, True])
        self.assertEqual(["band" in demand._later([jobs, 1.0, 1], [1, 2], [1, 2], 0.0) for jobs in (90, 100)], [False, True])

    def test_nothing_of_the_persons_own_is_in_a_request(self):
        with served() as asked:
            self.view(("17-2112", "15-1252"))
        self.assertEqual([call.args[0] for call in asked.call_args_list], [demand.PROJECTIONS, FILE])


class Later(Kept):
    def test_a_state_is_shaded_by_its_change_against_the_middle_states(self):
        states = self.states("later")
        self.assertEqual(states["WI"], {"band": 5, "says": "Far ahead of most states", "change": 13.5, "openings": 700, "years": [2022, 2032]})
        self.assertEqual({state: states[state]["band"] for state in ("CO", "TX", "OH", "CA")}, {"CO": 1, "TX": 2, "OH": 3, "CA": 3})
        with served():
            self.assertEqual(self.view()["occupations"][0]["middle"], 5.0)

    def test_openings_that_werent_given_are_left_out_not_said_to_be_none(self):
        states = self.states("later", table(row("OH", "17-2112", 1000, 5.0, 0), row("CA", "17-2112", 1000, 5.0, 40)))
        self.assertNotIn("openings", states["OH"])
        self.assertEqual(states["OH"]["change"], 5.0)
        self.assertEqual(states["CA"]["openings"], 40)

    def test_a_state_whose_openings_are_growth_alone_gives_none(self):
        """New York counts no one replaced, so its openings are the yearly growth, and nothing like the other states'."""
        rows = [row("NY", code, 20_000, 10.0, 200) for code in TITLES]
        said = self.states("later", table(*rows))
        self.assertNotIn("openings", said["NY"])
        self.assertEqual((said["NY"]["change"], said["WI"]["openings"]), (10.0, 700))
        self._clear()
        said = self.states("later", table(row("NY", "17-2112", 20_000, 10.0, 200)))
        self.assertEqual(said["NY"]["openings"], 200, "one such row is chance")

    def test_the_middle_leaves_out_the_country_small_counts_and_other_years(self):
        few = {"WI": [5000, 4.0, 1], "OH": [5000, 6.0, 1], "US": [9, 90.0, 1], "WY": [90, 90.0, 1], "NV": [5000, 90.0, 1], "CO": [5000, None, 1]}
        years = {state: [2022, 2032] for state in few} | {"NV": [2020, 2030]}
        self.assertEqual(demand._middle(few, years, [2022, 2032]), 5.0)
        self.assertIsNone(demand._middle({}, years, [2022, 2032]))

    def test_one_for_other_years_than_most_is_given_but_not_shaded(self):
        wisconsin = self.states("later", table(years={"WI": (2020, 2030)}))["WI"]
        self.assertNotIn("band", wisconsin)
        self.assertEqual((wisconsin["change"], wisconsin["years"]), (13.5, [2020, 2030]))
        self.assertIn("2020 to 2030", wisconsin["none"])

    def test_the_bands_meet_where_they_say(self):
        self.assertEqual([demand.band(change, demand.LATER_CUTS) for change in (-8.1, -8.0, -3.1, -3.0, 3.0, 3.1, 8.0, 8.1)], [1, 2, 2, 3, 3, 4, 4, 5])
        self.assertEqual([demand.band(share, demand.NOW_CUTS) for share in (0.49, 0.5, 0.79, 0.8, 1.25, 1.26, 1.5, 1.51)], [1, 2, 2, 3, 3, 4, 4, 5])


class Fetched(Kept):
    def test_the_years_are_the_files_own_and_a_name_loses_the_lists_year(self):
        with served():
            shown = self.view(("15-1211",))
        self.assertEqual(shown["sources"]["later"], {"years": [2022, 2032], "url": demand.PROJECTIONS_ABOUT})
        self.assertEqual(shown["occupations"][0]["title"], "Computer Systems Analysts")

    def test_a_failed_download_is_said_and_an_older_copy_stays(self):
        with refused("projections.example answered 403."):
            shown = self.view()
        self.assertEqual((shown["failed"]["work"], shown["sources"]["now"], shown["listed"], shown["occupations"][0]["states"]["WI"]), ("projections.example answered 403.", None, False, {}))
        demand.WORK.forget()
        with served():
            self.view()
        demand.WORK.forget()
        with self.old(), refused("projections.example answered 403."):
            self.view()
            again = self.view()
        self.assertEqual((again["failed"]["work"], again["sources"]["later"]["years"]), ("projections.example answered 403.", [2022, 2032]))
        self.assertEqual(again["occupations"][0]["states"]["WI"]["now"]["band"], 5)

    def test_a_file_that_isnt_what_it_should_be_is_never_kept(self):
        wrong = {"a page": b"<html>Access denied</html>", "empty": b"", "few states": table(states=("WI", "OH")), "no counts": table(leave=("base",)), "no change": table(leave=("percentchange",)),
                 "no totals": table(*(row(state, "00-0000", "") for state in demand.US_STATES)), "years": table(row("WI", "17-2112", 5, years=("x", "y")))}
        for name, body in wrong.items():
            with self.subTest(name), served(body):
                demand.WORK.forget()
                self.assertIn("public.projectionscentral.org", self.view()["failed"]["work"])
                self.assertFalse(demand.WORK.path().exists())

    def test_an_answer_that_doesnt_say_where_the_file_is_is_a_failure(self):
        for body in (b"", b"[]", b"{}", b'{"content": 5}', b'{"content": "file:///etc/passwd"}'):
            with self.subTest(body=body), mock.patch.object(publicfile, "download", return_value=body):
                demand.WORK.forget()
                self.assertIn("didn't say where its file is", self.view()["failed"]["work"])

    def test_an_occupation_only_some_states_list_is_left_out(self):
        with served(table(["55", "Wisconsin", "15-1133", "Software Developers, Systems", 2022, 9, 2032, 1, 1, 1, 1])):
            self.assertEqual(self.view(("15-1133", "17-2112"))["gone"], ["15-1133"])

    def test_a_kept_file_broken_since_is_fetched_again(self):
        with served():
            self.view()
        whole = json.loads(demand.WORK.path().read_text(encoding="utf-8"))
        broken = ['{"years": ', "[]", '{"states": {}}', *(json.dumps({**whole, **change}) for change in (
            {"states": {"17-2112": {"WI": [1, 2]}}}, {"states": {"17-2112": {"WI": ["x"] * 3}}}, {"states": {"17-2112": 5}}, {"states": {"00-0001": {}}},
            {"years": {"US": [2022, 2032], "WI": 5}}, {"years": {}}, {"totals": {}}))]
        for text in broken:
            with self.subTest(text=text[:60]), served() as asked:
                demand.WORK.forget()
                demand.WORK.path().write_text(text, encoding="utf-8")
                self.assertEqual(self.view()["occupations"][0]["states"]["WI"]["now"]["band"], 5)
                self.assertEqual(asked.call_count, 2)

    def test_a_download_cut_short_is_one_that_failed(self):
        with mock.patch.object(publicfile.net, "fetch", side_effect=http.client.IncompleteRead(b"")):
            self.assertIn("Couldn't reach public.projectionscentral.org", self.view()["failed"]["work"])

    def test_figures_that_cant_be_written_down_are_still_shown(self):
        with served(), mock.patch.object(publicfile.util, "write_atomic", side_effect=OSError(28, "No space left on device")):
            shown = self.view()
        self.assertEqual(shown["occupations"][0]["states"]["WI"]["now"]["band"], 5)
        self.assertIn("No space left", shown["failed"]["work"])

    def test_figures_are_looked_for_again_after_a_month(self):
        with served() as asked:
            self.view()
            self.view()
            self.assertEqual(asked.call_count, 2)
            with self.old():
                self.view()
            self.assertEqual(asked.call_count, 4)

    def test_after_a_failure_it_waits_an_hour_unless_asked(self):
        with refused() as asked:
            self.view()
            self.view()
            self.assertEqual(asked.call_count, 1)
            self.view(again=True)
            self.assertEqual(asked.call_count, 2)
            with mock.patch.object(publicfile.time, "monotonic", return_value=publicfile.time.monotonic() + publicfile.RETRY_SECONDS + 1):
                self.view()
            self.assertEqual(asked.call_count, 3)
        with served():
            shown = self.view(again=True)
        self.assertEqual((shown["failed"]["work"], shown["sources"]["later"]["years"]), ("", [2022, 2032]))

    def test_an_older_copy_is_never_waited_for(self):
        with served():
            self.view()
        going, done = threading.Event(), threading.Event()

        def slow(_url: str) -> bytes:
            going.set()
            done.wait(30)
            raise publicfile.Unavailable("no")
        with mock.patch.object(demand.WORK, "old", return_value=True), mock.patch.object(publicfile, "download", side_effect=slow) as asked:
            try:
                self.assertEqual(self.view()["sources"]["later"]["years"], [2022, 2032])
                self.assertTrue(going.wait(30))
                self.assertEqual(self.view()["occupations"][0]["title"], "Industrial Engineers")
                self.assertEqual(asked.call_count, 1)
            finally:
                done.set()
                with demand.WORK.fetching:  # Its thread is done before the next test begins.
                    pass

    def test_people_outside_the_us_are_shown_none_and_nothing_is_asked_for(self):
        with served() as asked:
            self.assertEqual(self.view(cfg={"market": {"country": "Canada"}}), {"us": False})
        self.assertEqual(asked.call_count, 0)

    def test_an_occupation_the_file_no_longer_has_says_so(self):
        with served():
            shown = self.view(("99-9999", "17-2112"))
        self.assertEqual(([one["code"] for one in shown["occupations"]], shown["gone"]), (["17-2112"], ["99-9999"]))


class Paid(Kept):
    """What the work pays is wages.py's, and goes beside the other two."""

    def test_each_works_pay_goes_with_it_and_home_is_where_its_measured_from(self):
        work = {"home": 90000, "states": {"WI": {"band": 3}}, "metros": {}}
        said = {"works": {"17-2112": work}, "source": {"period": "x"}, "failed": "", "home": "Rockford, IL", "state": "IL", "mine": False}
        with served(), mock.patch.object(wages, "view", return_value=said) as asked:
            shown = self.view(("17-2112", "15-1252"), again=True)
        self.assertEqual(asked.call_args.args[1:3], (["17-2112", "15-1252"], True))
        self.assertIn("17-2112", asked.call_args.args[3])
        self.assertEqual([one["pay"] for one in shown["occupations"]], [work, None])
        self.assertEqual((shown["home"], shown["pay"], shown["sources"]["pay"]), ("IL", {"home": "Rockford, IL"}, {"period": "x"}))

    def test_one_failing_never_blanks_the_other(self):
        with served():
            shown = self.view()
        self.assertEqual((shown["failed"]["work"], shown["sources"]["pay"]), ("", None))
        self.assertTrue(shown["failed"]["pay"])
        self.assertEqual(shown["occupations"][0]["states"]["WI"]["now"]["band"], 5)
        work = {"home": 90000, "states": {"WI": {"band": 3}}, "metros": {}}
        self._clear()
        with refused(), mock.patch.object(wages, "view", return_value={"works": {"17-2112": work}, "source": {"period": "x"}, "failed": ""}):
            shown = self.view()
        self.assertEqual((shown["failed"]["work"], shown["occupations"][0]["pay"]), ("no", work))

    def test_try_again_asks_for_the_price_levels_too(self):
        with served(), mock.patch.object(prices, "try_again") as tried:
            self.view()
            tried.assert_not_called()
            self.view(again=True)
        tried.assert_called_once_with()

    def test_with_no_home_it_says_what_to_set(self):
        with served():
            shown = self.view(cfg={"market": {"state": ""}})
        self.assertEqual((shown["pay"]["tab"], shown["failed"]["pay"]), ("profile/where", ""))
        with served(), mock.patch.object(wages, "view", side_effect=AssertionError("Nothing is asked for before there's work to look up.")):
            self.assertEqual(self.view(())["pay"], {})


class Choosing(Kept):
    def offered(self, *roles: str) -> list[str]:
        with served():
            return [one["title"] for one in demand.suggest(list(roles))]

    def test_offers_the_occupations_nearest_their_roles_and_no_others(self):
        self.assertEqual(self.offered("Senior Software Developer II")[0], "Software Developers")
        self.assertEqual(self.offered("Industrial Engineer", "Sr. Mechanical Engineer")[:2], ["Industrial Engineers", "Mechanical Engineers"])
        self.assertNotIn("Registered Nurses", self.offered("Data Scientist", "Industrial Engineer"))
        self.assertEqual(self.offered("Astronaut"), [])
        self.assertEqual(self.offered(), [])

    def test_a_word_many_occupations_share_is_not_enough_alone(self):
        self.assertEqual(self.offered("Sales Engineer"), [])

    def test_a_title_employers_use_brings_what_its_counted_under(self):
        for role, first in (("Senior Firmware Engineer", "Software Developers"), ("Principal Machine Learning Engineer", "Data Scientists"), ("Controls Engineer", "Mechanical Engineers"),
                            ("Engineering Manager", "Architectural and Engineering Managers"), ("Software Engineering Manager", "Computer and Information Systems Managers")):
            with self.subTest(role=role):
                self.assertEqual(self.offered(role)[0], first)

    def test_every_title_known_by_another_name_reads_as_itself(self):
        for names, codes in demand._KNOWN_AS.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertTrue(demand._words(name))
                    self.assertEqual(demand._known_as(demand._words(name)), codes)
            for code in codes:
                self.assertRegex(code, demand.CODE)

    def looked(self, words: str) -> tuple[list[str], bool]:
        with served():
            found = demand.search(words)
        return [one["title"] for one in found["found"]], found.get("near", False)

    def test_a_search_finds_an_occupation_by_part_of_a_word_or_the_nearest(self):
        for words, title, near in (("nurs", "Registered Nurses", False), ("Nursing", "Registered Nurses", False), ("software engineer", "Software Developers", True), ("rn", "Registered Nurses", False)):
            with self.subTest(words=words):
                self.assertEqual(self.looked(words), ([title], near))
        self.assertEqual(self.looked("  "), ([], False))
        self.assertEqual(self.looked("zzz"), ([], True))

    def test_everyday_words_find_the_work(self):
        for words, title in (("teacher", "Elementary School Teachers"), ("cna", "Nursing Assistants"), ("hvac", "Heating Mechanics"), ("CDL", "Truck Drivers"), ("secretary", "Secretaries"),
                             ("warehouse", "Stockers"), ("barista", "Counter Workers"), ("caregiver", "Home Health Aides")):
            with self.subTest(words=words), served(table(*[row("US", code, 2000) for code in EVERYDAY])), mock.patch.dict(TITLES, EVERYDAY):
                self._clear()
                self.assertEqual(self.looked(words)[0][0], title)

    def test_a_title_with_every_word_comes_before_a_guess_at_one_of_them(self):
        more = {**EVERYDAY, "29-1171": "Nurse Practitioners", "43-6013": "Medical Secretaries", "49-3011": "Aircraft Mechanics", "25-2012": "Kindergarten Teachers, Except Special Education"}
        with mock.patch.dict(TITLES, more), served(table()):
            for words, title in (("nurse practitioner", "Nurse Practitioners"), ("medical secretary", "Medical Secretaries"), ("aircraft mechanic", "Aircraft Mechanics"),
                                 ("kindergarten teacher", "Kindergarten Teachers, Except Special Education")):
                with self.subTest(words=words):
                    found, near = self.looked(words)
                    self.assertEqual((found[0], near), (title, False))
                    self.assertEqual(self.offered(words)[0], title)
            for role in ("Server Administrator", "Data Warehouse Architect"):
                self.assertEqual(self.offered(role), [], role)

    def test_more_than_it_lists_is_said(self):
        many = {f"25-1{n:03}": f"Teachers of Subject {n:02}" for n in range(30)}
        with mock.patch.dict(TITLES, {**many, **EVERYDAY}), served(table()):
            found = demand.search("teachers")
        self.assertEqual((len(found["found"]), found["more"]), (demand.MOST_FOUND, 31 - demand.MOST_FOUND))
        self.assertEqual(found["found"][0]["title"], "Elementary School Teachers")
        with served():
            self._clear()
            self.assertNotIn("more", demand.search("nurse"))

    def test_a_search_with_no_list_to_look_in_says_so(self):
        with refused(), self.assertRaises(publicfile.Unavailable):
            demand.search("nurse")

    def settings(self, text: str | None = None) -> str:
        """search.toml as it is, put back after the test, with `text` in its place meanwhile."""
        before = store.CONFIG_PATH.read_text(encoding="utf-8")
        self.addCleanup(store.CONFIG_PATH.write_text, before, encoding="utf-8")
        if text is not None:
            store.CONFIG_PATH.write_text(text, encoding="utf-8")
        return before

    @staticmethod
    def held() -> dict:
        return tomllib.loads(store.CONFIG_PATH.read_text(encoding="utf-8"))

    def test_one_is_added_to_or_taken_off_whats_saved_now_and_nothing_else_changes(self):
        before = tomllib.loads(self.settings())
        was = before["market"].pop("occupations")
        with served(), mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(profile, "keep") as kept:
            for code in was:
                demand.save(remove=code)
            self.assertEqual(demand.save(add="17-2112"), ["17-2112"])
            self.assertEqual(demand.save(add="29-1141"), ["17-2112", "29-1141"])
            self.assertEqual(demand.save(add="29-1141"), ["17-2112", "29-1141"])
            self.assertEqual(demand.save(remove="17-2112"), ["29-1141"])
            self.assertEqual(demand.save(remove="17-2112"), ["29-1141"])
            self.assertEqual(kept.call_count, len(was) + 3)
            held = self.held()
            self.assertEqual(held["market"].pop("occupations"), ["29-1141"])
            self.assertEqual(held, before)

    def test_ones_the_list_no_longer_has_and_notes_beside_them_stay(self):
        self.settings('[market]\nstate = "Wisconsin"\noccupations = [\n    "99-9999",  # an old one\n]\n')
        with served(), mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(profile, "keep"):
            demand.save(add="17-2112")
        self.assertIn('"99-9999",  # an old one', store.CONFIG_PATH.read_text(encoding="utf-8"))
        self.assertEqual(self.held()["market"]["occupations"], ["99-9999", "17-2112"])

    def test_one_is_taken_off_with_the_list_out_of_reach(self):
        self.settings('[market]\noccupations = ["17-2112", "15-1252"]\n')
        with refused(), mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(profile, "keep"):
            self.assertEqual(demand.save(remove="17-2112"), ["15-1252"])
            with self.assertRaisesRegex(ValueError, "isn't here"):
                demand.save(add="17-2112")

    def test_refuses_what_isnt_an_occupation_a_fourth_and_the_demo(self):
        self.settings('[market]\noccupations = ["17-2112", "15-1252", "11-9041"]\n')
        with served(), mock.patch.object(store, "IS_EXAMPLE", False):
            for change in ({"add": "99-9999"}, {"add": "x"}, {"add": 17}, {"add": ["17-2112"]}, {"remove": "x"}, {}, {"add": "17-2112", "remove": "17-2112"}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    demand.save(**change)
            with self.assertRaisesRegex(ValueError, "up to 3"):
                demand.save(add="29-1141")
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            demand.save(add="17-2112")

    def test_a_save_goes_through_the_same_checks_as_any_other(self):
        self.settings('[market]\noccupations = []\n')
        for where, name, answer in ((confirm, "loosening", True), (confirm, "file_only", True), (store, "config_problems", ["Something is wrong."])):
            with self.subTest(name=name), served(), mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(where, name, return_value=answer), \
                    self.assertRaisesRegex(ValueError, "Nothing was saved"):
                demand.save(add="17-2112")
        self.assertEqual(self.held()["market"]["occupations"], [])

    def test_a_setting_written_wrong_by_hand_is_read_past(self):
        for held in ("17-2112", 5, [5, None], ["17-2112", "17-2112", " 15-1252 "]):
            with self.subTest(held=held):
                self.assertLessEqual(len(demand.picked({"market": {"occupations": held}})), 2)
        self.assertEqual(demand.picked({"market": {"occupations": ["17-2112", "17-2112", " 15-1252 "]}}), ["17-2112", "15-1252"])


if __name__ == "__main__":
    unittest.main()
