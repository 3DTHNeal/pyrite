"""What search.toml may hold that isn't what a setting needs (#800): a line that's missing uses its default, a value nothing
could go on with is refused by name, and any other still opens the dashboard with a word about it. Every field the
Settings tab shows is tried with each kind of wrong value, so a new one is covered without a test of its own."""
import re
import tomllib
import unittest
import unittest.mock as mock

import support
from support import WORKSPACE

from pyrite import doctor, health, notices, options, pipeline, profile, refresh, server, settings, store, tomledit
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
# The two a list is cut at, so half of one stopped every page and run.
WHOLE = {"run.triage_per_day", "run.tailor_per_day"}
# Read with int(), which takes true for 1.
LOOSE = {"run.decide_days", "inbox.lookback_days"}


def stops(field, value):
    """Whether a wrong value stopped the pages and the runs before it was refused by name. No other may stop them now."""
    if field["kind"] != "number":
        return field["id"] in STRICT
    if value == "true":
        return field["id"] not in LOOSE
    if value == "nan":
        return field["id"] in WHOLE | LOOSE | {"freshness.near_points", "relocation.housing_share"}
    return value != "2.5" or field["id"] in WHOLE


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
        return " ".join(todo["what"] for todo in support.WORKSPACE_TODOS(WORKSPACE, store.read_config(SEARCH)))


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
                        self.assertIn(f"{field['key']} under [{field['table']}] is {value}, which needs to be a whole number "
                                      f"from {field['min']} to {field['max']}", self.named())

    def test_the_file_as_it_comes_has_nothing_to_say(self):
        self.write(GOOD)
        self.assertNotRegex(self.named(), "which needs to be|isn't there, so Pyrite uses")


class ARunTableThatIsnt(Settings):
    def test_a_heading_thats_gone_or_misspelled_is_the_numbers_a_new_workspace_has(self):
        run = tomllib.loads(GOOD)["run"]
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

    def test_half_a_resume_a_day_is_refused_by_name(self):
        for key in ("triage_per_day", "tailor_per_day"):
            self.write(written(options.FIELDS[f"run.{key}"], "2.5"))
            with self.subTest(key), self.assertRaisesRegex(store.ConfigError, rf"{key} under \[run\] is 2.5, which needs to be a whole number"):
                store.load_config()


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
        with mock.patch.object(server, "_chase", return_value="") as chase:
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


class Cities(Settings):
    def cities(self, value):
        self.write(re.sub(r"(?ms)^cities = \[.*?^\]", lambda _found: f"cities = {value}", GOOD, count=1))
        self.assertEqual(tomllib.loads(SEARCH.read_text(encoding="utf-8"))["promote"]["cities"], tomllib.loads(f"c = {value}")["c"])

    def test_one_that_cant_be_used_is_refused_by_name(self):
        for value, says in (("3", r"cities under \[promote\] is 3, which needs to be a list"),
                            ("[{name = 'Ternbase', match = 3}]", 'match for the city "Ternbase"'),
                            ("[{name = 'Ternbase', match = '('}]", 'match for the city "Ternbase"'),
                            ("[{name = 'Ternbase', points = 'a'}]", 'points for the city "Ternbase"')):
            with self.subTest(value):
                self.cities(value)
                with self.assertRaisesRegex(store.ConfigError, says):
                    store.load_config()

    def test_one_with_no_name_opens_and_says_it_doesnt_count(self):
        for value in ("['Ternbase']", "'Ternbase'", "[{points = 5}]"):
            with self.subTest(value):
                self.cities(value)
                self.opens()
                self.assertRegex(self.named(), r"cities under \[promote\] .*(doesn't count|none counts)\.")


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
            self.assertEqual(settings._read(), SEARCH.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
