"""What search.toml may hold that isn't what a setting needs (#800): a line that's missing uses its default, a value the
dashboard never opened with is refused by name, and any other still opens it with a word about it. Every field the
Settings tab shows is tried with each kind of wrong value, so a new one is covered without a test of its own."""
import re
import tomllib
import unittest
import unittest.mock as mock

import support
from support import WORKSPACE

from pyrite import (
    companies,
    discover,
    doctor,
    health,
    notices,
    options,
    outcomes,
    pagestate,
    pipeline,
    profile,
    refresh,
    score,
    server,
    settings,
    signals,
    steps,
    store,
    tomledit,
    workspace,
)
from test_confirm_line import Dashboard

SEARCH = WORKSPACE / "profile" / "search.toml"
GOOD = SEARCH.read_text(encoding="utf-8")
# The switches that let something reach the internet: the update check, the update itself and the research of skills.
OUT = ("dashboard.check_updates", "dashboard.auto_update", "skills.research")
# Each kind of wrong value, as it's written in the file.
WRONG = {"number": ('"five"', "2.5", "true", "[]", "nan"), "switch": ('"false"', '"no"', "0", "[]"),
         "choice": ('"zz"', "3", "true"), "model": ("3", '"a b"', "true"), "folder": ("3",)}
# The settings that take nothing else: every page and run already stopped on each of these, by name.
STRICT = {"work_search.claiming", "tidy.by_itself", "claude.model", "claude.effort", "relocation.filing", "relocation.housing", options.SECOND_FOLDER}
# These two never had to be a number for the dashboard to open.
LOOSE = {"run.decide_days", "inbox.lookback_days"}
# Values that broke the part that read them, such as the run's line, and nothing else, so each default stands in.
BROKE_A_PART = {"run.triage_per_day": ("2.5", "nan", "inf"), "run.tailor_per_day": ("2.5", "nan", "inf"), "freshness.near_points": ("nan", "inf"),
                "run.decide_days": ('"five"', "[]", "nan"), "inbox.lookback_days": ('"five"', '"5"', "[]", "nan")}


def stops(field, value):
    """Whether a wrong value was always refused by name. No other may stop the pages and the runs."""
    if field["kind"] != "number":
        return field["id"] in STRICT
    if value == "nan":
        return field["id"] == "relocation.housing_share"
    return value != "2.5" and field["id"] not in LOOSE


def written(field, value, text=GOOD):
    """search.toml with one setting written as `value`, or without its line for None."""
    text = tomledit.delete_value(text, field["table"], field["key"])
    if value is None:
        return text
    lines = text.split("\n")
    heading = next((at for at, line in enumerate(lines) if line.split("#")[0].strip() == f"[{field['table']}]"), None)
    if heading is None:
        return f"{text}\n[{field['table']}]\n{field['key']} = {value}\n"
    lines.insert(heading + 1, f"{field['key']} = {value}")
    return "\n".join(lines)


class Settings(Dashboard):
    def setUp(self):
        super().setUp()
        self.addCleanup(SEARCH.write_text, GOOD, encoding="utf-8")

    def write(self, text):
        SEARCH.write_text(text, encoding="utf-8")
        tomllib.loads(text)

    def opens(self):
        """Every reader of the settings behind the pages, the runs and the health check, on the file as it is."""
        cfg = store.load_config()
        server.build_state(self.conn, cfg)
        server.job_detail(self.conn, self.job, cfg)
        server._settings_page()
        server._profile_page()
        pipeline.queue(self.conn, cfg)
        health.view(self.conn, cfg)
        return cfg

    def named(self):
        """What `pyrite doctor`, Profile and To do say of the settings."""
        return " ".join(todo["what"] for todo in support.WORKSPACE_TODOS(WORKSPACE, store.settled(store.read_config(SEARCH))))


class EveryField(Settings):
    def test_a_missing_line_uses_its_default(self):
        for id, field in options.FIELDS.items():
            with self.subTest(id):
                self.write(written(field, None))
                cfg = self.opens()
                if field.get("required"):
                    self.assertEqual(cfg[field["table"]][field["key"]], field["default"])
                    self.assertIn(f"{field['key']} under [{field['table']}] isn't there, so Pyrite uses {field['default']}", self.named())

    def test_a_wrong_value_is_refused_by_name_or_opens_with_a_word_about_it(self):
        for id, field in options.FIELDS.items():
            for value in WRONG[field["kind"]]:
                with self.subTest(id, value=value):
                    self.write(written(field, value))
                    if stops(field, value):
                        with self.assertRaisesRegex(store.ConfigError, field["key"]):
                            store.load_config()
                        continue
                    self.opens()
                    self.assertIn(f"{field['key']} under [{field['table']}] is ", self.named())

    def test_one_that_broke_a_part_of_pyrite_uses_its_default_and_says_so(self):
        for id, values in BROKE_A_PART.items():
            field = options.FIELDS[id]
            for value in values:
                with self.subTest(id, value=value):
                    self.write(written(field, value))
                    cfg = self.opens()
                    self.assertEqual((cfg.get(field["table"]) or {}).get(field["key"], field["default"]), field["default"])
                    self.assertRegex(self.named(), rf"{field['key']} under \[{field['table']}\] is .*, which needs to be a whole number .*"
                                                   rf"Until then Pyrite uses {field['default']}\.")

    def test_days_written_as_text_have_always_done(self):
        self.write(written(options.FIELDS["run.decide_days"], '"5"'))
        self.opens()
        self.assertIn('decide_days under [run] is "5", which needs to be a whole number', self.named())

    def test_a_number_out_of_range_still_opens_and_says_so(self):
        for id, field in options.FIELDS.items():
            if field["kind"] == "number" and id != "relocation.housing_share":  # A share outside 0 to 100 was always refused.
                for value in (field["min"] - 1, field["max"] + 1):
                    with self.subTest(id, value=value):
                        self.write(written(field, value))
                        self.assertEqual(self.opens()[field["table"]][field["key"]], value)
                        meanwhile = "it counts as 0" if value < 0 and id in options.NEVER_UNDER_0 else "Pyrite uses it as written"
                        self.assertIn(f"{field['key']} under [{field['table']}] is {value}, which needs to be a whole number "
                                      f"from {field['min']} to {field['max']}, written without quotes. Until then {meanwhile}.", self.named())

    def test_the_file_as_it_comes_has_nothing_to_say(self):
        self.write(GOOD)
        self.assertNotRegex(self.named(), "which needs to be|isn't there, so Pyrite uses")


class ARunTableThatIsnt(Settings):
    def test_a_heading_thats_gone_or_misspelled_is_the_numbers_a_new_workspace_has(self):
        run = tomllib.loads(workspace.blank_config(GOOD, "Alex Rivera"))["run"]
        for name, text in (("misspelled", GOOD.replace("\n[run]\n", "\n[runs]\n", 1)),
                           ("gone", re.sub(r"(?ms)^\[run\]\n.*?(?=^\[)", "", GOOD, count=1))):
            with self.subTest(name):
                self.assertNotEqual(text, GOOD)
                self.write(text)
                cfg = self.opens()
                for key in ("triage_per_day", "tailor_per_day", "min_score", "tailor_min_score", "follow_up_days", "quiet_days"):
                    self.assertEqual(cfg["run"][key], run[key])
                self.assertIn("There's no [run] heading with settings under it, so Pyrite uses its own: triage_per_day = 20", self.named())

    def test_a_table_written_as_a_value_is_refused_by_name(self):
        for table in ("run", "dashboard", "skills", "freshness", "location", "scoring"):
            with self.subTest(table):
                rest = re.sub(rf"(?ms)^\[{table}\]\n.*?(?=^\[)", "", GOOD, count=1)
                self.write(f"{table} = 5\n{rest}")
                with self.assertRaisesRegex(store.ConfigError, rf"{table} is 5, which needs to be a table: a \[{table}\] heading"):
                    store.load_config()


class AFreshnessOrScoringTableThatIsnt(Settings):
    def without(self, table):
        return (("misspelled", GOOD.replace(f"\n[{table}]\n", f"\n[{table}s]\n", 1)),
                ("gone", re.sub(rf"(?ms)^\[{table}\]\n.*?(?=^\[)", "", GOOD, count=1)))

    def test_freshness_is_the_numbers_a_new_workspace_has(self):
        fresh = tomllib.loads(GOOD)["freshness"]
        self.assertEqual(store.FRESHNESS_DEFAULTS, {key: fresh[key] for key in store.FRESHNESS_DEFAULTS})
        for name, text in self.without("freshness"):
            with self.subTest(name):
                self.assertNotEqual(text, GOOD)
                self.write(text)
                self.assertEqual(self.opens()["freshness"], store.FRESHNESS_DEFAULTS)
                self.assertIn("There's no [freshness] heading with settings under it, so Pyrite uses its own: new_days = 7", self.named())

    def test_a_missing_line_under_freshness_uses_its_default(self):
        for key, value in store.FRESHNESS_DEFAULTS.items():
            with self.subTest(key):
                self.write(tomledit.delete_value(GOOD, "freshness", key))
                self.assertEqual(self.opens()["freshness"][key], value)
                self.assertIn(f"{key} under [freshness] isn't there, so Pyrite uses {value}", self.named())

    def test_a_number_under_freshness_that_isnt_one_uses_pyrites_own_and_is_named(self):
        fresh = tomllib.loads(GOOD)["freshness"]
        for key in ("elsewhere_penalty", "rare_points", "rare_max", "turned_down_penalty", "turned_down_days", "interest_points"):
            for value in ("nan",) if key == "interest_points" else ('"five"', "[]", "nan"):
                with self.subTest(key, value=value):
                    self.write(re.sub(rf"(?m)^{key} = .*$", f"{key} = {value}", GOOD))
                    cfg = self.opens()
                    self.assertNotIn(key, cfg["freshness"])
                    own = {"elsewhere_penalty": signals.DEFAULT_ELSEWHERE_PENALTY, "rare_points": signals.DEFAULT_RARE_POINTS,
                           "rare_max": signals.DEFAULT_RARE_MAX, "interest_points": companies.INTEREST_POINTS,
                           "turned_down_penalty": outcomes.TURNED_DOWN_PENALTY, "turned_down_days": outcomes.TURNED_DOWN_DAYS}
                    self.assertEqual(own[key], fresh[key])
                    self.assertRegex(self.named(), rf"{key} under \[freshness\] is .*, which needs to be a whole number, written without quotes\. "
                                                   r"Until then Pyrite uses its own\.")

    def test_without_scoring_the_pages_open_and_a_board_check_stops_by_name(self):
        """A check would leave out every posting that counted on the points, so it waits, as it did."""
        for name, text in self.without("scoring"):
            with self.subTest(name):
                self.assertNotEqual(text, GOOD)
                self.write(text)
                cfg = self.opens()
                said = "There's no [scoring] heading with settings under it"
                self.assertIn(said, self.named())
                with self.assertRaisesRegex(store.ConfigError, re.escape(said)):
                    discover.check_patterns(cfg)

    def test_a_missing_line_under_scoring_is_named_too(self):
        for key in ("level_top", "level_mid", "exclude_titles", "keywords", "flags"):
            with self.subTest(key):
                self.write(tomledit.delete_value(GOOD, "scoring", key))
                cfg = self.opens()
                self.assertIn(f"{key} under [scoring] isn't there", self.named())
                with self.assertRaisesRegex(store.ConfigError, rf"{key} under \[scoring\] isn't there"):
                    discover.check_patterns(cfg)


class SwitchesOut(Settings):
    def test_one_that_isnt_true_or_false_is_off_and_says_so(self):
        for id in OUT:
            field = options.FIELDS[id]
            for value in ('"false"', '"no"', '"true"', "0", "1", "[]"):
                with self.subTest(id, value=value):
                    text = GOOD if id != "dashboard.check_updates" else written(options.FIELDS["dashboard.auto_update"], "true")
                    self.write(written(field, value, text))
                    cfg = store.load_config()
                    if id == "dashboard.check_updates":
                        self.assertFalse(server.updates_on(cfg))
                    if id != "skills.research":
                        self.assertFalse(server.auto_updates_on(cfg))
                    self.assertIs(cfg[field["table"]][field["key"]], False)
                    self.assertRegex(self.named(), rf"{field['key']} under \[{field['table']}\] is .*, which needs to be true or false, "
                                                   r"written without quotes\. Until then it counts as off\.")
                    self.assertIs(self.shown(id), False)

    def shown(self, id):
        return next(field["value"] for section in options.view()["sections"] for panel in section["panels"]
                    for field in panel["fields"] if field["id"] == id)

    def reminded(self, cfg):
        """Whether To do was asked to remind you to write to someone about a job you applied to."""
        with mock.patch.object(pagestate, "_chase", return_value="") as chase:
            server.build_state(self.conn, cfg)
        return chase.call_args.args[3]

    def test_true_and_false_and_no_line_mean_what_they_did(self):
        for id, bare in ((OUT[0], True), (OUT[1], False)):
            for value, on in (("true", True), ("false", False), (None, bare)):
                with self.subTest(id, value=value):
                    self.write(written(options.FIELDS[id], value))
                    cfg = store.load_config()
                    self.assertIs((server.updates_on if id == OUT[0] else server.auto_updates_on)(cfg), on)

    def test_every_other_switch_is_said_to_be_as_its_reader_takes_it(self):
        readers = {
            "run.cover_letters": refresh.letters_on,
            "dashboard.reach_out": self.reminded,
            "dashboard.letter_keys": lambda cfg: server.build_state(self.conn, cfg)["letter_keys"],
        }
        for what in ("run", "mail", "closing"):
            readers[f"dashboard.notify_{what}"] = lambda cfg, what=what: notices.enabled(cfg, what)
        readers["dashboard.notify_health"] = health.alerts_on
        for id, reads in readers.items():
            for value in ('"false"', '"no"', "0"):
                with self.subTest(id, value=value):
                    self.write(written(options.FIELDS[id], value))
                    on = bool(reads(store.load_config()))
                    self.assertIn(f"Until then it counts as {'on' if on else 'off'}.", self.named())
                    self.assertIs(self.shown(id), on)


class CitiesAndIndustries(Settings):
    """What's under [promote] only orders what you see, so nothing there may stop the dashboard."""
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = 'Ternbase', title = 'Widget Engineer', location = 'Sunnydale' WHERE id = ?", (self.job,))
        self.conn.commit()

    def cities(self, value):
        self.write(re.sub(r"(?ms)^cities = \[.*?^\]", lambda _found: f"cities = {value}", GOOD, count=1))
        self.assertEqual(tomllib.loads(SEARCH.read_text(encoding="utf-8"))["promote"]["cities"], tomllib.loads(f"c = {value}")["c"])

    def industry(self, lines, heading="[[promote.industry]]"):
        rest = re.sub(r"(?ms)^\[\[promote\.industry\]\]\n.*?(?=^\[)", "", GOOD)
        self.write(f"{rest}\n{heading}\n{lines}\n")

    def named_under(self, cfg):
        return score.promotion(dict(store.get_job(self.conn, self.job)), cfg)

    def test_a_city_that_cant_be_used_as_written_counts_by_its_name(self):
        for value, says in (("[{name = 'Sunnydale', match = 3}]", r'match for the city "Sunnydale" under \[promote\] is 3, .* counts by its name'),
                            ("[{name = 'Sunnydale', match = '('}]", r'match for the city "Sunnydale" under \[promote\] is "\(", .* counts by its name'),
                            ("[{name = 'Sunnydale', points = 'a'}]", r'points for the city "Sunnydale" under \[promote\] is "a", .* uses city_points'),
                            ("[{name = 'Sunnydale', points = '5'}]", r'points for the city "Sunnydale" under \[promote\] is "5", .* uses city_points'),
                            ("[{name = 'Sunnydale', points = 2.5}]", r'points for the city "Sunnydale" under \[promote\] is 2.5, .* uses city_points')):
            with self.subTest(value):
                self.cities(value)
                self.assertEqual(self.named_under(self.opens())[:2], (10, ["Sunnydale"]))
                self.assertRegex(self.named(), says)

    def test_a_list_or_a_city_that_isnt_one_opens_and_says_it_doesnt_count(self):
        for value in ("3", "['Ternbase']", "'Ternbase'", "[{points = 5}]", "[{match = 3}]", "[{match = '('}]"):
            with self.subTest(value):
                self.cities(value)
                self.assertEqual(self.named_under(self.opens())[1], [])
                self.assertRegex(self.named(), r"(cities|the city .*) under \[promote\] .*(doesn't count|none counts\.)")

    def test_a_pattern_that_cant_be_read_is_left_out_and_stops_no_board_check(self):
        for write, whole in ((self.cities, "[{name = 'Sunnydale', match = '('}, {match = '('}, {name = 'Hill Valley', match = 'hill'}]"),
                             (self.industry, "name = 'Widgets'\nterms = ['(', 'widget']")):
            with self.subTest(whole):
                write(whole)
                cfg = store.load_config()
                discover.check_patterns(cfg)
                self.assertNotIn("a board check stops", " ".join(todo["fix"] for todo in support.WORKSPACE_TODOS(WORKSPACE, cfg)))
                said = [todo for todo in support.WORKSPACE_TODOS(WORKSPACE, cfg) if "pattern" in todo["what"]]
                self.assertTrue(said)
                for todo in said:  # It's mended where it's shown, and Settings shows it as it's written.
                    self.assertEqual(todo["tab"], "settings/ranking")
                    self.assertIn("Settings › Cities and industries", todo["detail"])
                self.assertIn("'('", str(settings.view()["promote"]))

    def test_an_industry_that_cant_be_used_as_written_counts_by_the_rest(self):
        for line, says in (("terms = ['(', 'widget']", r'terms for the industry "Widgets" has "\(", which isn.t a valid pattern'),
                           ("terms = 'widget'\ncompanies = ['Ternbase']", r'terms for the industry "Widgets" is "widget", which needs to be a list'),
                           ("companies = 3\nterms = ['widget']", r'companies for the industry "Widgets" is 3, which needs to be a list'),
                           ("companies = {}\nterms = ['widget']", r'companies for the industry "Widgets" is \{\}, which needs to be a list'),
                           ("points = 'a'\nterms = ['widget']", r'points for the industry "Widgets" is "a", .* uses industry_points'),
                           ("points = '5'\nterms = ['widget']", r'points for the industry "Widgets" is "5", .* uses industry_points'),
                           ("points = 2.5\nterms = ['widget']", r'points for the industry "Widgets" is 2.5, .* uses industry_points'),
                           ("wants = [{match = 'x'}, {name = 'Python'}]\nterms = ['widget']", r'wants for the industry "Widgets" has .*, which needs a name'),
                           ("wants = 3\nterms = ['widget']", r'wants for the industry "Widgets" is 3, which needs to be a list')):
            with self.subTest(line):
                self.industry(f"name = 'Widgets'\n{line}")
                self.assertEqual(self.named_under(self.opens())[:2], (20, ["Sunnydale", "Widgets"]))
                self.assertRegex(self.named(), says)

    def test_an_industry_with_no_name_or_the_wrong_heading_doesnt_count(self):
        for lines, heading, says in (("terms = ['widget']", "[[promote.industry]]", r"\[\[promote.industry\]\] number 1 has no name"),
                                     ("", "[[promote.industry]]", r"\[\[promote.industry\]\] number 1 has no name"),
                                     ("name = 3\nterms = ['widget']", "[[promote.industry]]", r"\[\[promote.industry\]\] number 1 has no name"),
                                     ("name = 'Widgets'\nterms = ['widget']", "[promote.industry]", r"the industries need a \[\[promote.industry\]\] heading each")):
            with self.subTest(says, lines=lines):
                self.industry(lines, heading)
                self.assertEqual(self.named_under(self.opens())[1], ["Sunnydale"])
                self.assertRegex(self.named(), says)

    def test_points_for_every_city_or_industry_that_arent_whole_count_as_none(self):
        for key, left in (("city_points", 0), ("industry_points", 10)):  # The job is in a city, and in none of the industries.
            with self.subTest(key):
                self.write(re.sub(rf"(?m)^{key} = 10", f"{key} = 2.5", GOOD))
                self.assertEqual(self.named_under(self.opens())[0], left)
                self.assertRegex(self.named(), rf"{key} under \[promote\] is 2.5, which needs to be a whole number, .* counts as 0")

    def test_promote_written_as_a_value_is_named(self):
        self.write("promote = 3\n" + re.sub(r"(?ms)^\[promote\]\n.*(?=^\[dealbreakers\])", "", GOOD))
        self.assertEqual(self.named_under(self.opens())[1], [])
        self.assertIn("promote is 3, which needs to be a table: a [promote] heading", self.named())

    def test_a_save_doesnt_take_out_what_the_tab_couldnt_show(self):
        with mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(settings.store, "IS_EXAMPLE", False):
            self.industry("name = 'Widgets'\nterms = 'widget'\ncompanies = ['Acme']")
            was, shown = SEARCH.read_text(encoding="utf-8"), settings.view()
            with self.assertRaisesRegex(ValueError, r'terms for the industry "Widgets" is "widget".*nothing was saved'):
                settings.save({"version": shown["version"], "promote": shown["promote"]})
            self.assertEqual(SEARCH.read_text(encoding="utf-8"), was)


def replaced(table, line, text=GOOD):
    """search.toml with a table and those under it taken out, and `line` in its place: a value first, or a table last."""
    rest = re.sub(rf"(?ms)^\[+{table}(?:\.\w+)?\]+\n.*?(?=^\[|\Z)", "", text)
    return f"{rest}\n{line}\n" if line.startswith("[") else f"{line}\n{rest}"


class WatchPayNameAndByHand(Settings):
    """#938: a value of the wrong type in any of these stopped every page, with an error that named nothing in the file."""

    def drafts(self):
        """The Profile sections whose drafts read them, on the file as it is."""
        view = {**profile.view(), **steps.view()}
        form = {key: view["where"][key] for key in ("places", "local", "accept_remote", "accept_relocation")}
        steps.draft("where", {**form, "test": "Remote"}, view["versions"])
        steps.draft("basics", {"name": "Jordan Ellis"}, view["versions"])

    def test_one_of_the_wrong_type_opens_and_is_named(self):
        self.addCleanup(setattr, store, "IS_EXAMPLE", store.IS_EXAMPLE)
        for table, lines, said in (
                ("watch", ("watch = 5", 'watch = "acme"', 'watch = ["acme"]', "watch = []"), r"watch is .*Until then no board is checked\."),
                ("watch", ("[watch]\ngreenhouse = 5", '[watch]\ngreenhouse = "acme"', '[watch]\ngreenhouse = ["acme"]'),
                 r"greenhouse under \[watch\] is .*such as \[watch\.greenhouse\].*Until then it isn't checked\."),
                ("watch", ('[watch]\nacme = "Acme"',), r'acme under \[watch\] is "Acme", and \[watch\] needs a heading for each kind of board'),
                ("watch", ("[watch.greenhouse]\nacme = 5", "[watch.workday]\nacme = []", "[watch.lever]\nacme = true"), r"\[watch\.\w+\] acme in profile/search\.toml"),
                ("pay", ("pay = 5", 'pay = "USD"', "pay = [1]"), r"pay is .*, which needs to be a table: a \[pay\] heading"),
                ("pay", ("[pay]\ncurrency = 5", '[pay]\ncurrency = ["USD"]'), r"currency under \[pay\] is .*Until then Pyrite uses USD\."),
                ("pay", ('[pay]\npoints = "five"', "[pay]\npoints = []", "[pay]\npoints = nan"), r"points under \[pay\] is .*Until then Pyrite uses its own\."),
                ("manual_check", ("manual_check = 5", 'manual_check = "Contoso"', '[manual_check]\nname = "Contoso"'), r"manual_check is .*\[\[manual_check\]\] heading each"),
                ("manual_check", ('manual_check = ["Contoso"]', "[[manual_check]]\nname = 5", "[[manual_check]]\nwhy = 'By hand'"), r"manual_check has .*Until then it isn't listed\."),
                ("manual_check", ('[[manual_check]]\nname = "Contoso"\nurl = 5',), r'url for "Contoso" under \[\[manual_check\]\] is 5'),
                ("candidate", ("[candidate]\nname = 5", '[candidate]\nname = ["Jordan Ellis"]'), r"name under \[candidate\] in profile/search\.toml is ")):
            for line in lines:
                with self.subTest(line):
                    self.write(replaced(table, line))
                    self.opens()
                    self.assertRegex(self.named(), said)
                    store.IS_EXAMPLE = False
                    if "nan" not in line:  # Which is never the same as itself, so no save there is sure of the rest.
                        self.drafts()
                    store.IS_EXAMPLE = True

    def test_a_name_that_isnt_text_leaves_no_draft_ready(self):
        # Its top line and the letter's sign-off are held to it, so a draft can't be checked without it.
        for line in ("candidate = 5", '[candidate]\nname = ["Jordan Ellis"]'):
            with self.subTest(line):
                self.write(replaced("candidate", line))
                cfg = self.opens()
                self.assertIn("candidate", store.unread_sources(cfg)[store.CONFIG])
                with self.assertRaisesRegex(store.UnreadableFile, "candidate"):
                    store.refuse_unread(cfg)

    def test_no_name_at_all_opens_as_a_blank_one_does(self):
        for line in ("[candidate]", "[candidate]\nname = ''", "[candidates]\nname = 'Jordan Ellis'"):
            with self.subTest(line):
                self.write(replaced("candidate", line))
                self.assertEqual(self.opens()["candidate"]["name"], "")

    def test_two_ways_to_write_one_city_are_named_before_a_save_is_refused(self):
        self.write(tomledit.set_value(GOOD, "promote", "cities", [{"name": "Chicago, IL"}, {"name": "Chicago, Illinois"}, {"name": "Chicago Heights, IL"}]))
        self.opens()
        todo = next(todo for todo in support.WORKSPACE_TODOS(WORKSPACE, store.settled(store.read_config(SEARCH))) if "same city" in todo["what"])
        self.assertEqual(todo["what"], "“Chicago, IL” and “Chicago, Illinois” are the same city. Take one out.")
        self.assertEqual(todo["tab"], "settings/ranking")


class GuardLeftPartWritten(Settings):
    """The rules a draft is checked by matter to a draft. The dashboard, and a prospect with Claude's reason, open without them."""

    def test_the_dashboard_and_a_judged_prospect_open(self):
        self.conn.execute("UPDATE jobs SET status = 'new', app_folder = NULL, check_result = NULL, fit = 'good', "
                          "fit_reason = 'You led a team of 12 on ISO 26262 work.' WHERE id = ?", (self.job,))
        self.conn.commit()
        cases = {f"no {key}": tomledit.delete_value(GOOD, "guard", key) for key in ("unsupported", "heading_source", "approved_sources", "forbidden")}
        cases["a bad pattern"] = GOOD.replace("forbidden = [", "forbidden = ['(', ", 1)
        for name, text in cases.items():
            with self.subTest(name):
                self.assertNotEqual(text, GOOD)
                self.write(text)
                cfg = store.load_config()
                self.assertTrue(server.build_state(self.conn, cfg)["jobs"])
                pipeline.queue(self.conn, cfg)
                health.view(self.conn, cfg)
                server._settings_page()
                if name != "no approved_sources":  # A job's page reads them for its draft.
                    self.assertEqual(server.job_detail(self.conn, self.job, cfg)["fit"], "good")


class WhereItsSaid(Settings):
    def test_profile_and_to_do_name_it_with_the_way_to_the_setting(self):
        self.write(written(options.FIELDS["run.quiet_days"], 0))
        patcher = mock.patch.object(doctor, "workspace_todos", support.WORKSPACE_TODOS)
        patcher.start()
        self.addCleanup(patcher.stop)
        need = next(need for need in profile.view()["needs"] if "quiet_days" in need["title"])
        self.assertIn("Set it under Settings › Dashboard", need["detail"])
        order = next(order for order in server.build_state(self.conn, store.load_config())["orders"] if "quiet_days" in order["text"])
        self.assertEqual((order["kind"], order["tab"]), ("Finish setup", "settings/dashboard"))

    def test_a_save_on_the_settings_tab_mends_it(self):
        with mock.patch.object(store, "IS_EXAMPLE", False), mock.patch.object(options.store, "IS_EXAMPLE", False):
            self.write(written(options.FIELDS["dashboard.check_updates"], '"false"'))
            self.assertIn("check_updates", self.named())
            self.assertEqual(settings._read(), SEARCH.read_bytes().decode("utf-8"))  # Line ends and all.


if __name__ == "__main__":
    unittest.main()
