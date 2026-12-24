"""Companies to watch, the Profile tab section: Check by hand changed an entry at a time, the board addresses a pasted
careers page may name, and how many pages each Workday search reads. Nothing here reaches the network."""
import re
import shutil
import tempfile
import tomllib
import unittest
import unittest.mock as mock
import urllib.error
from contextlib import closing
from pathlib import Path
from typing import Any

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import discover, profile, server, sources, steps, store

EXAMPLE_PROFILE = store.EXAMPLE_ROOT / "profile"
lf = support.lf

# Three companies checked by hand, with comments above, between and after them.
MANUAL = """\
# Employers worth watching with no public feed.
[[manual_check]]
name = "LinkedIn"
url = "https://www.linkedin.com/jobs/"
why = "Its terms forbid automated collection"

# Initech posts only on its own site.
[[manual_check]]
name = "Initech"  # the parent company
url = "https://careers.initech.example/"
# Asked about this one in October.
why = "No board"

# Globex: check Mondays.
[[manual_check]]
name = "Globex"
url = "https://globex.example/jobs"

"""


class Section(unittest.TestCase):
    """A throwaway copy of the example profile, and the section's form as the page first sends it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(EXAMPLE_PROFILE, self.root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.view = {**profile.view(), **steps.view()}

    def draft(self, edits: dict[str, Any]) -> dict[str, Any]:
        return steps.draft("companies", edits, self.view["versions"])

    def save(self, result: dict[str, Any]) -> None:
        profile.write(result["changes"], self.view["versions"], "test")
        self.view = {**profile.view(), **steps.view()}

    def config(self) -> str:
        return profile.read("config")

    def rewrite(self, text: str) -> None:
        (self.root / "profile" / "search.toml").write_bytes(text.encode())
        self.view = {**profile.view(), **steps.view()}

    def form(self, **change) -> dict[str, Any]:
        companies = self.view["companies"]
        return {
            "boards": [{part: board[part] for part in ("was", "kind", "key", "name", "wd", "site", "eu")} for board in companies["boards"]],
            "manual": [dict(entry) for entry in companies["manual"]],
            "queries": list(companies["queries"]),
            "paste": "",
            **change,
        }


class CheckByHand(Section):
    """[[manual_check]] changed an entry at a time: the comments between entries stay."""

    def setUp(self):
        super().setUp()
        text = self.config().replace("\r\n", "\n")
        start = text.index("# Employers worth watching")
        end = text.index("# Company watchlist")
        self.before = text[:start] + MANUAL + text[end:]
        self.rewrite(self.before)

    def written(self, result: dict[str, Any]) -> str:
        return result["changes"]["config"]

    def test_an_unchanged_form_changes_nothing(self):
        result = self.draft(self.form())
        self.assertEqual((result["changes"], result["count"]), ({}, 0))

    def test_changing_one_entry_keeps_every_other_byte(self):
        manual = self.form()["manual"]
        manual[1]["why"] = "Its own site only"
        result = self.draft(self.form(manual=manual))
        self.assertEqual(result["count"], 1)
        self.assertEqual(self.written(result), self.before.replace('why = "No board"', 'why = "Its own site only"'))
        manual[1]["why"] = ""
        manual[2]["why"] = "Mondays"
        result = self.draft(self.form(manual=manual))
        self.assertEqual(result["count"], 2)
        self.assertEqual(self.written(result), self.before.replace('why = "No board"\n', "").replace(
            'url = "https://globex.example/jobs"\n', 'url = "https://globex.example/jobs"\nwhy = "Mondays"\n'))
        # A key the form doesn't show stays, and so does the comment beside a key it changes.
        manual = self.form()["manual"]
        manual[1]["name"] = "Initech Labs"
        result = self.draft(self.form(manual=manual))
        self.assertIn('name = "Initech Labs"  # the parent company\n', self.written(result))

    def test_one_taken_off_goes_with_its_own_lines(self):
        manual = self.form()["manual"]
        result = self.draft(self.form(manual=[manual[0], manual[2]]))
        self.assertEqual(result["count"], 1)
        middle = self.before.index("# Initech posts")
        self.assertEqual(self.written(result),
                         self.before[:middle] + self.before[self.before.index("# Globex: check Mondays."):])
        result = self.draft(self.form(manual=manual[:2]))
        self.assertEqual(self.written(result), self.before.replace(
            '# Globex: check Mondays.\n[[manual_check]]\nname = "Globex"\nurl = "https://globex.example/jobs"\n\n', ""))
        result = self.draft(self.form(manual=manual[1:]))
        self.assertEqual(self.written(result), self.before.replace(
            '[[manual_check]]\nname = "LinkedIn"\nurl = "https://www.linkedin.com/jobs/"\n'
            'why = "Its terms forbid automated collection"\n\n', "", 1))

    def test_a_new_one_goes_after_the_last(self):
        manual = [{"at": None, "name": "Hooli", "url": "hooli.example/careers", "why": ""}] + self.form()["manual"]
        result = self.draft(self.form(manual=manual))
        self.assertEqual(result["count"], 1)
        last = 'url = "https://globex.example/jobs"\n'
        self.assertEqual(self.written(result), self.before.replace(
            last, last + '\n[[manual_check]]\nname = "Hooli"\nurl = "https://hooli.example/careers"\n'))
        self.assertEqual([m["name"] for m in tomllib.loads(self.written(result))["manual_check"]],
                         ["LinkedIn", "Initech", "Globex", "Hooli"])

    def test_emptied_and_filled_again_the_list_stays_where_it_was(self):
        result = self.draft(self.form(manual=[]))
        self.assertEqual(result["count"], 3)
        self.assertNotIn("manual_check", tomllib.loads(self.written(result)))
        self.assertIn("# Employers worth watching with no public feed.\n# [[manual_check]]\n", self.written(result))
        self.save(result)
        result = self.draft(self.form(manual=[{"at": None, "name": "Hooli", "url": "", "why": ""}]))
        self.assertIn('# Employers worth watching with no public feed.\n[[manual_check]]\nname = "Hooli"\n\n'
                      "# Company watchlist", self.written(result))
        self.assertNotIn("# [[manual_check]]", self.written(result))

    def test_every_one_replaced_keeps_the_list_where_it_was(self):
        result = self.draft(self.form(manual=[{"at": None, "name": "Hooli", "url": "", "why": ""}]))
        self.assertEqual(result["count"], 4)
        self.assertIn('# Employers worth watching with no public feed.\n[[manual_check]]\nname = "Hooli"\n\n'
                      "# Company watchlist", self.written(result))

    def test_windows_line_endings_stay(self):
        self.rewrite(self.before.replace("\n", "\r\n"))
        manual = self.form()["manual"]
        manual[0]["why"] = "Terms"
        manual.append({"at": None, "name": "Hooli", "url": "", "why": ""})
        result = self.draft(self.form(manual=manual))
        self.assertNotIn("\n", self.written(result).replace("\r\n", ""))
        self.assertEqual(self.written(result).replace("\r\n", "\n"), self.before.replace(
            'why = "Its terms forbid automated collection"', 'why = "Terms"').replace(
            'url = "https://globex.example/jobs"\n', 'url = "https://globex.example/jobs"\n\n[[manual_check]]\nname = "Hooli"\n'))

    def test_a_table_inside_an_entry_is_refused_rather_than_lost(self):
        self.rewrite(self.before.replace("# Globex: check Mondays.\n", "[manual_check.extra]\nnote = 1\n\n# Globex: check Mondays.\n"))
        manual = self.form()["manual"]
        manual[0]["why"] = "Terms"
        with self.assertRaisesRegex(ValueError, "a table inside"):
            self.draft(self.form(manual=manual))


class BoardAddresses(unittest.TestCase):
    """Workday's myworkdaysite.com host, Lever's EU site and Ashby board names with spaces, read from the address
    alone. The address is never fetched: only the board it names is."""

    def test_more_addresses_are_read_as_the_board_they_name(self):
        for address, board in (
            ("https://umbrella.wd5.myworkdaysite.com/recruiting/umbrella/Careers",
             {"kind": "workday", "key": "umbrella", "wd": "wd5", "site": "Careers", "name": "Umbrella"}),
            ("wd1.myworkdaysite.com/en-US/recruiting/umbrella/External/job/Madison-WI/Engineer_R-1234",
             {"kind": "workday", "key": "umbrella", "wd": "wd1", "site": "External", "name": "Umbrella"}),
            ("https://wd3.myworkdaysite.com/wday/cxs/umbrella/External/jobs",
             {"kind": "workday", "key": "umbrella", "wd": "wd3", "site": "External", "name": "Umbrella"}),
            ("https://jobs.eu.lever.co/hooli/5f7e-41ab/apply", {"kind": "lever", "key": "hooli", "eu": True, "name": "Hooli"}),
            ("https://api.eu.lever.co/v0/postings/hooli?mode=json", {"kind": "lever", "key": "hooli", "eu": True, "name": "Hooli"}),
            ("https://jobs.ashbyhq.com/Initech%20Labs/4f1c", {"kind": "ashby", "key": "Initech Labs", "name": "Initech Labs"}),
            ("https://jobs.ashbyhq.com/globex%20robotics", {"kind": "ashby", "key": "globex robotics", "name": "Globex Robotics"}),
        ):
            with self.subTest(address):
                self.assertEqual(discover.board_from_url(address), board)

    def test_what_they_cant_name_is_refused_saying_why(self):
        for address, said in (
            ("https://umbrella.wd5.myworkdaysite.com/recruiting/globex/Careers", "two Workday tenants"),
            ("https://wd5.myworkdaysite.com/en-US/umbrella", "no Workday tenant and site"),
            ("https://wd5.myworkdaysite.com/recruiting/evil.test/Careers", "isn't a Workday tenant"),
            ("https://wd5.myworkdaysite.com/recruiting/umbrella/..%2Fevil", "isn't a Workday site"),
            ("https://umbrella.wd5.myworkdaysite.com.evil.test/recruiting/umbrella/Careers", "isn't one of them"),
            ("https://jobs.eu.lever.co.evil.test/hooli", "isn't one of them"),
            ("https://jobs.eu.lever.co/hooli%2F..%2Fevil", "isn't a Lever board"),
            ("https://jobs.ashbyhq.com/a%2F..%2Fevil", "isn't an Ashby board"),
            ("https://jobs.ashbyhq.com/..", "isn't an Ashby board"),
            ("https://jobs.ashbyhq.com/Initech%3Fx%3D1", "isn't an Ashby board"),
            ("https://jobs.ashbyhq.com/%20Initech", "isn't an Ashby board"),
            ("https://jobs.ashbyhq.com/Initech%25", "isn't an Ashby board"),
            # Workday on a company's own domain: the address doesn't say which tenant, and Pyrite won't open it to find out.
            ("https://careers.initech.example/en-US/Careers/job/Madison-WI/Engineer_R-1234", "Workday careers site on the company's own domain"),
            ("https://careers.initech.example/wday/cxs/initech/External/jobs", "names the tenant initech and the site External"),
            ("https://careers.initech.example/jobs/1234", "isn't one of them"),
        ):
            with self.subTest(address):
                with self.assertRaisesRegex(ValueError, said):
                    discover.board_from_url(address)

    def test_testing_reads_only_the_feed_of_the_board_named(self):
        asked = []

        def answer(url, payload=None, retries=3):
            asked.append(url)
            if "myworkdayjobs" in url:
                return {"total": 3}
            return [] if "lever.co" in url else {"jobs": []}

        with mock.patch.object(sources, "_request", side_effect=answer):
            self.assertTrue(server._test_board({"url": "https://jobs.eu.lever.co/hooli"})["ok"])
            found = server._test_board({"kind": "lever", "key": "hooli", "name": "Hooli", "eu": True})
            self.assertEqual((found["ok"], found["board"]["eu"]), (True, True))
            server._test_board({"kind": "lever", "key": "hooli", "name": "Hooli", "eu": "yes"})  # Only true is true.
            server._test_board({"kind": "ashby", "key": "Initech Labs", "name": "Initech Labs"})
            found = server._test_board({"url": "https://wd5.myworkdaysite.com/recruiting/umbrella/Careers"})
            self.assertEqual(found["count"], 3)
        self.assertEqual(asked, [
            "https://api.eu.lever.co/v0/postings/hooli?mode=json",
            "https://api.eu.lever.co/v0/postings/hooli?mode=json",
            "https://api.lever.co/v0/postings/hooli?mode=json",
            "https://api.ashbyhq.com/posting-api/job-board/Initech%20Labs?includeCompensation=true",
            "https://umbrella.wd5.myworkdayjobs.com/wday/cxs/umbrella/Careers/jobs",
        ])

    def test_testing_refuses_a_board_that_could_name_another_site(self):
        with mock.patch.object(sources, "_request") as fetch:
            for body in (
                {"kind": "ashby", "key": "a/../evil"},
                {"kind": "ashby", "key": ".."},
                {"kind": "ashby", "key": "x?y=1"},
                {"kind": "ashby", "key": "x#y"},
                {"kind": "ashby", "key": "@evil.test"},
                {"kind": "ashby", "key": "x\\y"},
                {"kind": "lever", "key": "evil.test/x", "eu": True},
                {"url": "https://jobs.eu.lever.co@evil.test/hooli"},
                {"url": "https://wd1.myworkdaysite.com/recruiting/umbrella/../../evil"},
                {"url": "https://careers.initech.example/wday/cxs/initech/External/jobs"},
            ):
                with self.subTest(body):
                    with self.assertRaises(ValueError):
                        server._test_board(body)
            fetch.assert_not_called()

    def test_a_watched_lever_board_on_the_eu_site_is_read_from_the_eu_feed(self):
        self.assertEqual(discover.watch_problem("lever", "hooli", {"name": "Hooli", "eu": True}), "")
        self.assertEqual(discover.watch_problem("lever", "hooli", {"name": "Hooli"}), "")
        for spec in ({"name": "Hooli", "eu": "yes"}, {"eu": True}, {"name": ""}):
            with self.subTest(spec):
                self.assertIn("eu = true", discover.watch_problem("lever", "hooli", spec))
        self.assertIn("should be the company's name", discover.watch_problem("greenhouse", "hooli", {"name": "Hooli"}))
        with mock.patch.object(sources, "_request", return_value=[]) as fetch:
            self.assertTrue(discover.check_source("lever", "hooli", {"name": "Hooli", "eu": True})["ok"])
            discover.check_source("lever", "hooli", "Hooli")
        self.assertEqual([call.args[0] for call in fetch.call_args_list],
                         ["https://api.eu.lever.co/v0/postings/hooli?mode=json", "https://api.lever.co/v0/postings/hooli?mode=json"])


class Boards(Section):
    """Writing the new kinds of board: a Lever board on its EU site, and an Ashby board whose name has a space."""

    def test_a_lever_board_on_the_eu_site_is_written_as_a_table(self):
        new = {"was": None, "kind": "lever", "key": "hooli", "name": "Hooli", "eu": True}
        result = self.draft(self.form(boards=self.form()["boards"] + [new]))
        self.assertIn('hooli = { name = "Hooli", eu = true }\n', result["changes"]["config"].replace("\r\n", "\n"))
        self.save(result)
        board = next(b for b in self.view["companies"]["boards"] if b["key"] == "hooli")
        self.assertEqual((board["eu"], board["name"], board["problem"]), (True, "Hooli", ""))
        self.assertEqual(self.draft(self.form())["changes"], {})
        # A page that doesn't say keeps the board where it is.
        boards = [{part: value for part, value in b.items() if part != "eu"} for b in self.form()["boards"]]
        self.assertEqual(self.draft(self.form(boards=boards))["changes"], {})
        boards = self.form()["boards"]
        next(b for b in boards if b["key"] == "hooli")["eu"] = False
        result = self.draft(self.form(boards=boards))
        self.assertEqual(result["count"], 1)
        self.assertEqual(tomllib.loads(result["changes"]["config"])["watch"]["lever"], {"hooli": "Hooli"})
        next(b for b in boards if b["key"] == "hooli")["eu"] = "no"
        with self.assertRaisesRegex(ValueError, "true or false"):
            self.draft(self.form(boards=boards))

    def test_an_ashby_board_whose_name_has_a_space_is_written_and_read_back(self):
        new = {"was": None, "kind": "ashby", "key": "Initech Labs", "name": "Initech Labs"}
        result = self.draft(self.form(boards=self.form()["boards"] + [new]))
        self.assertIn('"Initech Labs" = "Initech Labs"\n', result["changes"]["config"].replace("\r\n", "\n"))
        self.save(result)
        self.assertEqual(self.draft(self.form())["changes"], {})
        result = self.draft(self.form(boards=[b for b in self.form()["boards"] if b["key"] != "Initech Labs"]))
        self.assertNotIn("Initech Labs", result["changes"]["config"])
        with self.assertRaisesRegex(ValueError, "isn't an Ashby board"):
            self.draft(self.form(boards=self.form()["boards"] + [{**new, "key": "Initech/../Labs"}]))


class WorkdayPages(Section):
    """[workday] max_pages, set from the section, within discover.WORKDAY_PAGES."""

    def test_the_number_of_pages_is_changed_where_it_is(self):
        self.assertEqual((self.view["companies"]["max_pages"], self.view["companies"]["pages_range"]), (2, [1, 10]))
        self.assertEqual(self.draft(self.form(max_pages=2))["changes"], {})
        before = self.config().replace("\r\n", "\n")
        result = self.draft(self.form(max_pages=5))
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["changes"]["config"].replace("\r\n", "\n"), before.replace("max_pages = 2\n", "max_pages = 5\n"))
        sites = sum(b["kind"] == "workday" for b in self.view["companies"]["boards"])
        queries = len(self.view["companies"]["queries"])
        self.assertTrue(any(f"up to {sites * queries * 5} requests" in note for note in result["notes"]), result["notes"])
        # Fewer pages costs nothing to say.
        self.assertFalse(any("requests" in note for note in self.draft(self.form(max_pages=1))["notes"]))

    def test_a_number_out_of_range_is_refused(self):
        for value in (0, 11, -1, "3", 2.5, True, None):
            with self.subTest(value):
                with self.assertRaisesRegex(ValueError, "whole number from 1 to 10"):
                    self.draft(self.form(max_pages=value))

    def test_a_number_out_of_range_already_in_the_file_stays_while_it_isnt_changed(self):
        self.rewrite(self.config().replace("max_pages = 2", "max_pages = 25"))
        self.assertEqual(self.view["companies"]["max_pages"], 25)
        self.assertEqual(self.draft(self.form())["changes"], {})
        self.assertIn("max_pages = 10", self.draft(self.form(max_pages=10))["changes"]["config"])

    def test_a_file_without_it_reads_the_default_and_gets_the_key_when_its_changed(self):
        self.rewrite(self.config().replace("max_pages = 2\n", "").replace("max_pages = 2\r\n", ""))
        self.assertEqual(self.view["companies"]["max_pages"], discover.DEFAULT_WORKDAY_PAGES)
        self.assertEqual(self.draft(self.form())["changes"], {})
        result = self.draft(self.form(max_pages=3))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["workday"]["max_pages"], 3)


if __name__ == "__main__":
    unittest.main()


class Companies(support.ProfileSection):
    """Companies to watch: [watch.*], [[manual_check]] and [workday] queries, a key at a time, and the boards a
    pasted address names. Nothing here reaches the network: Test's reads are stood in for."""

    def setUp(self):
        super().setUp()
        # The example watches no company, since its own are made up (#447), so these watch a fictional one.
        self.rewrite(re.sub(r"\[watch\.greenhouse\](\r?\n)", lambda m: f'[watch.greenhouse]{m[1]}sunnydale = "Sunnydale Labs"{m[1]}',
                            self.config(), count=1))

    def config(self) -> str:
        return profile.read("config")

    def form(self, **change) -> dict[str, Any]:
        """The section's form as the page first sends it, with `change` in place of any part."""
        companies = self.view["companies"]
        return {
            "boards": [{part: board[part] for part in ("was", "kind", "key", "name", "wd", "site")} for board in companies["boards"]],
            "manual": [dict(entry) for entry in companies["manual"]],
            "queries": list(companies["queries"]),
            "paste": "",
            **change,
        }

    def rewrite(self, text: str) -> None:
        (self.root / "profile" / "search.toml").write_bytes(text.encode())
        self.view = {**profile.view(), **steps.view()}

    def test_an_unchanged_form_leaves_search_toml_byte_for_byte(self):
        result = self.draft("companies", self.form())
        self.assertEqual((result["changes"], result["count"]), ({}, 0))
        companies = self.view["companies"]
        self.assertEqual([(b["kind"], b["key"], b["name"]) for b in companies["boards"]], [("greenhouse", "sunnydale", "Sunnydale Labs")])
        self.assertEqual([m["name"] for m in companies["manual"]], ["LinkedIn"])
        self.assertTrue(companies["queries"])
        # A Workday entry written the wrong way is shown as it is, and left alone while it isn't touched.
        self.rewrite(self.config().replace("[watch.workday]", '[watch.workday]\nglobex = "Globex"', 1))
        board = next(b for b in self.view["companies"]["boards"] if b["key"] == "globex")
        self.assertIn("needs a name, wd and site", board["problem"])
        self.assertEqual(self.draft("companies", self.form())["changes"], {})

    def test_each_kind_of_board_is_added_and_taken_off_and_the_file_comes_back_as_it_was(self):
        before = self.config()
        new = [
            {"was": None, "kind": "greenhouse", "key": "initech", "name": "Initech"},
            {"was": None, "kind": "lever", "key": "globex-robotics", "name": "Globex Robotics"},
            {"was": None, "kind": "ashby", "key": "Hooli", "name": "Hooli"},
            {"was": None, "kind": "workday", "key": "umbrella", "wd": "wd5", "site": "Careers", "name": "Umbrella"},
        ]
        result = self.draft("companies", self.form(boards=self.form()["boards"] + new))
        self.assertEqual(result["count"], 4)
        watch = tomllib.loads(result["changes"]["config"])["watch"]
        self.assertEqual(watch["greenhouse"], {"sunnydale": "Sunnydale Labs", "initech": "Initech"})
        self.assertEqual(watch["lever"], {"globex-robotics": "Globex Robotics"})
        self.assertEqual(watch["ashby"], {"Hooli": "Hooli"})
        self.assertEqual(watch["workday"], {"umbrella": {"name": "Umbrella", "wd": "wd5", "site": "Careers"}})
        # Only lines were added: every comment, and the commented-out example under [watch.workday], is still there.
        after = lf(result, "config").splitlines()
        self.assertTrue(all(line in after for line in before.replace("\r\n", "\n").splitlines()))
        self.assertIn('# acme = { name = "Acme", wd = "wd1", site = "External" }', after)
        self.assertEqual([d["path"] for d in result["diffs"]], ["profile/search.toml"])
        self.save(result)

        result = self.draft("companies", self.form(boards=[b for b in self.form()["boards"] if b["key"] == "sunnydale"]))
        self.assertEqual(result["count"], 4)
        self.assertIn("stops reading Initech, Globex Robotics, Hooli and Umbrella's boards", result["notes"][0])
        self.assertEqual(result["changes"]["config"], before)

    def test_a_name_or_key_changes_in_its_own_line(self):
        boards = self.form()["boards"]
        boards[0]["name"] = "Sunnydale Labs Inc"
        result = self.draft("companies", self.form(boards=boards))
        self.assertIn('sunnydale = "Sunnydale Labs Inc"\n', lf(result, "config"))
        self.assertEqual(result["count"], 1)
        boards[0]["key"] = "sunnydale-labs"
        result = self.draft("companies", self.form(boards=boards))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["watch"]["greenhouse"], {"sunnydale-labs": "Sunnydale Labs Inc"})

    def test_a_workday_site_keeps_what_else_its_table_holds(self):
        self.rewrite(self.config().replace(
            "[watch.workday]", '[watch.workday]\nglobex = { name = "Globex", wd = "wd1", site = "Ext", note = "kept" }', 1))
        boards = self.form()["boards"]
        next(b for b in boards if b["key"] == "globex")["site"] = "External"
        result = self.draft("companies", self.form(boards=boards))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["watch"]["workday"]["globex"],
                         {"name": "Globex", "wd": "wd1", "site": "External", "note": "kept"})

    def test_a_company_written_as_a_table_of_its_own_is_refused_rather_than_half_changed(self):
        self.rewrite(self.config() + '\n[watch.workday.globex]\nname = "Globex"\nwd = "wd1"\nsite = "Ext"\n')
        with self.assertRaisesRegex(ValueError, "a table of its own"):
            self.draft("companies", self.form(boards=[b for b in self.form()["boards"] if b["key"] != "globex"]))

    def test_companies_checked_by_hand_are_added_changed_and_taken_off(self):
        before = self.config()
        manual = self.form()["manual"] + [{"at": None, "name": "Initech", "url": "careers.initech.example/jobs", "why": "Its own site"}]
        result = self.draft("companies", self.form(manual=manual))
        config = tomllib.loads(result["changes"]["config"])
        self.assertEqual(config["manual_check"][1], {"name": "Initech", "url": "https://careers.initech.example/jobs", "why": "Its own site"})
        self.assertEqual(config["manual_check"][0]["name"], "LinkedIn")
        # The comments above and below the list stay where they were.
        self.assertIn("# Employers worth watching with no public feed.", lf(result, "config"))
        self.assertIn("# Company watchlist, checked with `pyrite sources`.", lf(result, "config"))
        self.assertEqual(config["watch"], tomllib.loads(before)["watch"])

        manual = self.form()["manual"]
        manual[0]["why"] = ""
        result = self.draft("companies", self.form(manual=manual))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["manual_check"],
                         [{"name": "LinkedIn", "url": "https://www.linkedin.com/jobs/"}])

        result = self.draft("companies", self.form(manual=[]))
        self.assertNotIn("manual_check", tomllib.loads(result["changes"]["config"]))
        self.assertIn("# [[manual_check]]\n", lf(result, "config"))
        self.save(result)
        result = self.draft("companies", self.form(manual=[{"at": None, "name": "Globex", "url": "", "why": ""}]))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["manual_check"], [{"name": "Globex"}])

    def test_workday_searches_are_added_and_taken_off_an_item_at_a_time(self):
        queries = self.form()["queries"]
        result = self.draft("companies", self.form(queries=queries[1:] + ["robotics", "robotics", " "]))
        self.assertEqual(tomllib.loads(result["changes"]["config"])["workday"]["queries"], queries[1:] + ["robotics"])
        self.assertEqual(result["count"], 2)
        self.assertIn("'robotics'", result["changes"]["config"])
        boards = self.form()["boards"] + [{"was": None, "kind": "workday", "key": "umbrella", "wd": "wd1", "site": "Ext", "name": "Umbrella"}]
        result = self.draft("companies", self.form(boards=boards, queries=[]))
        self.assertTrue(any("only their jobs in your area" in note for note in result["notes"]), result["notes"])

    def test_what_cant_be_written_is_refused(self):
        boards = self.form()["boards"]
        for board, said in (
            ({"kind": "greenhouse", "key": "acme/../evil", "name": "Acme"}, "isn't a Greenhouse board"),
            ({"kind": "lever", "key": "evil.test#", "name": "Acme"}, "isn't a Lever board"),
            ({"kind": "ashby", "key": "", "name": "Acme"}, "isn't an Ashby board"),
            ({"kind": "workday", "key": "evil.test", "wd": "wd1", "site": "Ext", "name": "Acme"}, "isn't a Workday tenant"),
            ({"kind": "workday", "key": "acme", "wd": "wd1.evil.test", "site": "Ext", "name": "Acme"}, "isn't a Workday server"),
            ({"kind": "workday", "key": "acme", "wd": "wd1", "site": "Ext?x=1", "name": "Acme"}, "isn't a Workday site"),
            ({"kind": "greenhouse", "key": "acme", "name": ""}, "Name the company"),
            ({"kind": "indeed", "key": "acme", "name": "Acme"}, "Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Personio, Teamtailor, Workable, Oracle or Workday"),
            ({"kind": "greenhouse", "key": "sunnydale", "name": "Again"}, "listed twice"),
            ({"kind": "greenhouse", "key": "acme", "name": "Acme\nInc"}, "line break"),
            ({"was": "greenhouse:gone", "kind": "greenhouse", "key": "gone", "name": "Gone"}, "since the page read it"),
        ):
            with self.subTest(board):
                with self.assertRaisesRegex(ValueError, said):
                    self.draft("companies", self.form(boards=boards + [{"was": None, **board}]))
        for manual, said in (
            ([{"at": None, "name": "Evil", "url": "javascript:alert(1)", "why": ""}], "isn't a web address"),
            ([{"at": None, "name": "", "url": "https://example.com", "why": ""}], "needs a name"),
            ([{"at": 5, "name": "LinkedIn", "url": "", "why": ""}], "since the page read"),
            ([{"at": True, "name": "LinkedIn", "url": "", "why": ""}], "since the page read"),
        ):
            with self.subTest(manual):
                with self.assertRaisesRegex(ValueError, said):
                    self.draft("companies", self.form(manual=manual))
        for edits in ({"boards": "nope"}, {"boards": [1]}, {"queries": [1]}, {"queries": "x"}, {"manual": [["x"]]}):
            with self.subTest(edits):
                with self.assertRaises(ValueError):
                    self.draft("companies", edits)
        self.assertFalse((self.root / "data" / "history").exists())

    def test_a_pasted_address_is_read_as_the_board_it_names(self):
        for address, board in (
            ("boards.greenhouse.io/initech", {"kind": "greenhouse", "key": "initech", "name": "Initech"}),
            ("https://job-boards.greenhouse.io/initech/jobs/4012345", {"kind": "greenhouse", "key": "initech", "name": "Initech"}),
            ("https://boards.greenhouse.io/embed/job_board?for=globex-robotics",
             {"kind": "greenhouse", "key": "globex-robotics", "name": "Globex Robotics"}),
            ("https://boards-api.greenhouse.io/v1/boards/initech/jobs", {"kind": "greenhouse", "key": "initech", "name": "Initech"}),
            ("https://jobs.lever.co/hooli/5f7e-41ab/apply", {"kind": "lever", "key": "hooli", "name": "Hooli"}),
            ("http://jobs.ashbyhq.com/Umbrella", {"kind": "ashby", "key": "Umbrella", "name": "Umbrella"}),
            ("https://umbrella.wd5.myworkdayjobs.com/en-US/Careers/job/Madison-WI/Engineer_R-1234",
             {"kind": "workday", "key": "umbrella", "wd": "wd5", "site": "Careers", "name": "Umbrella"}),
            ("UMBRELLA.WD1.myworkdayjobs.com/External", {"kind": "workday", "key": "umbrella", "wd": "wd1", "site": "External", "name": "Umbrella"}),
            ("https://umbrella.wd1.myworkdayjobs.com/wday/cxs/umbrella/External/jobs",
             {"kind": "workday", "key": "umbrella", "wd": "wd1", "site": "External", "name": "Umbrella"}),
        ):
            with self.subTest(address):
                self.assertEqual(discover.board_from_url(address), board)
        for address, said in (
            ("https://careers.initech.example/jobs", "isn't one of them"),
            ("https://boards.greenhouse.io@evil.test/initech", "evil.test isn't one of them"),
            ("https://boards.greenhouse.io.evil.test/initech", "isn't one of them"),
            ("https://boards.greenhouse.io/", "no board after the slash"),
            ("https://umbrella.wd1.myworkdayjobs.com/en-US", "no Workday site"),
            ("https://boards.greenhouse.io/a%2F..%2Fevil", "isn't a Greenhouse board"),
            ("ftp://boards.greenhouse.io/initech", "isn't a web address"),
            ("", "Paste"),
        ):
            with self.subTest(address):
                with self.assertRaisesRegex(ValueError, said):
                    discover.board_from_url(address)
        # The section's draft reads one too, and changes nothing for it.
        result = self.draft("companies", self.form(paste="  https://jobs.lever.co/hooli  "))
        self.assertEqual((result["count"], result["preview"]["pasted"]), (0, {"ok": True, "kind": "lever", "key": "hooli", "name": "Hooli"}))
        result = self.draft("companies", self.form(paste="careers.initech.example"))
        self.assertFalse(result["preview"]["pasted"]["ok"])

    def test_the_view_shows_how_each_board_answered_at_the_last_run(self):
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db"):
            with closing(store.connect()) as conn:
                conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) "
                             "VALUES ('greenhouse:sunnydale', 'Sunnydale Labs', '2026-11-08T06:00', '2026-11-08T06:00', '', 42)")
                conn.commit()
            board = steps.view()["companies"]["boards"][0]
        self.assertEqual((board["status"]["count"], board["status"]["error"], board["status"]["gone"], board["problem"]), (42, "", "", ""))
        # A board taken down since says what that means, as the Sources tab does.
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "pyrite.db"):
            with closing(store.connect()) as conn:
                conn.execute("UPDATE source_status SET last_error = 'HTTPError: HTTP Error 404: Not Found'")
                conn.commit()
            board = steps.view()["companies"]["boards"][0]
        self.assertIn("No Greenhouse board answers at this address any more", board["status"]["gone"])

    # ---- Test this board ----

    def test_testing_a_board_reads_only_that_boards_own_feed(self):
        asked = []

        def answer(url, payload=None, retries=3):
            asked.append(url)
            return {"total": 7} if "myworkdayjobs" in url else {"jobs": [{"id": 1, "title": "Engineer"}, {"id": 2, "title": "Lead"}]}

        with mock.patch.object(sources, "_request", side_effect=answer):
            found = server._test_board({"kind": "greenhouse", "key": "initech", "name": "Initech"})
            self.assertEqual((found["ok"], found["count"]), (True, 2))
            found = server._test_board({"url": "https://umbrella.wd5.myworkdayjobs.com/en-US/Careers"})
            self.assertEqual((found["ok"], found["count"], found["board"]["site"]), (True, 7, "Careers"))
        self.assertEqual(asked, ["https://boards-api.greenhouse.io/v1/boards/initech/jobs",
                                 "https://umbrella.wd5.myworkdayjobs.com/wday/cxs/umbrella/Careers/jobs"])

    def test_testing_a_board_that_cant_be_reached_says_so_in_words(self):
        with mock.patch.object(sources, "_request", side_effect=urllib.error.URLError("[Errno 11001] getaddrinfo failed")):
            found = server._test_board({"kind": "greenhouse", "key": "initech", "name": "Initech"})
        self.assertFalse(found["ok"])
        self.assertIn("couldn't reach", found["hint"])

    def test_testing_refuses_anything_but_a_board_on_the_four_hosts(self):
        with mock.patch.object(sources, "_request") as fetch:
            for body in (
                {"url": "https://evil.test/initech"},
                {"url": "https://boards.greenhouse.io@evil.test/initech"},
                {"url": "http://127.0.0.1:8787/api/state"},
                {"url": ["https://boards.greenhouse.io/initech"]},
                {"kind": "greenhouse", "key": "evil.test/x"},
                {"kind": "greenhouse", "key": "@evil.test"},
                {"kind": "lever", "key": "../../evil"},
                {"kind": "workday", "key": "evil.test#", "wd": "wd1", "site": "Ext"},
                {"kind": "workday", "key": "umbrella", "wd": "wd1.evil.test/", "site": "Ext"},
                {"kind": "workday", "key": "umbrella", "wd": "wd1", "site": "../../evil"},
                {"kind": "https://evil.test", "key": "initech"},
                {"kind": "greenhouse", "key": 5},
                {},
            ):
                with self.subTest(body):
                    with self.assertRaises(ValueError):
                        server._test_board(body)
            fetch.assert_not_called()

    def test_a_board_that_doesnt_answer_says_so(self):
        missing = urllib.error.HTTPError("https://boards-api.greenhouse.io/v1/boards/nobody/jobs", 404, "Not Found", {}, None)  # type: ignore[arg-type]
        self.addCleanup(missing.close)
        with mock.patch.object(sources, "_request", side_effect=missing):
            found = server._test_board({"kind": "greenhouse", "key": "nobody"})
        self.assertFalse(found["ok"])
        self.assertIn("No Greenhouse board answers", found["hint"])
