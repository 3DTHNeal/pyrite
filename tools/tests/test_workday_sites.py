"""One company's Workday sites (#796). Its first is known by the tenant alone, as it always was, and another by the tenant
and the site, so both are read, and nothing done to one says anything of a job found on the other. The boards here answer
as Workday's own pages do. Nothing reaches the network."""
import io
import tomllib
import unittest
import urllib.error
from datetime import UTC, datetime
from typing import Any
from unittest import mock

from support import CFG, Base, Clock, ProfileSection

from pyrite import discover, inbox, sources, store
from test_draft_marks import Browser

EXTERNAL = {"name": "Contoso", "wd": "wd1", "site": "External"}
CAMPUS = {"name": "Contoso Labs", "wd": "wd1", "site": "Campus"}
FIRST, SECOND = "workday:contoso", "workday:contoso/Campus"
TEXT = "firmware embedded c++ python robot hardware"


class Sites(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock(self)
        self.up: dict[str, dict[str, dict[str, Any]]] = {"External": {}, "Campus": {}}
        self.asked: list[str] = []
        patcher = mock.patch.object(sources, "_request", side_effect=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.watch = {"contoso": EXTERNAL, "contoso/Campus": CAMPUS}

    def answer(self, url, payload=None, retries=3):
        self.asked.append(url)
        site, _, path = url.removeprefix("https://contoso.wd1.myworkdayjobs.com/wday/cxs/contoso/").partition("/")
        jobs = self.up[site]
        if payload is not None:
            return {"jobPostings": [{"title": job["title"], "externalPath": at, "locationsText": job["place"]} for at, job in jobs.items()],
                    "total": len(jobs), "facets": []}
        if f"/{path}" not in jobs:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO())  # type: ignore[arg-type]
        job = jobs[f"/{path}"]
        return {"jobPostingInfo": {"title": job["title"], "location": job["place"], "jobDescription": f"<p>{job['text']}</p>",
                                   "externalUrl": f"https://contoso.wd1.myworkdayjobs.com/{site}/{path}"}}

    def post(self, site: str, path: str, title="Principal Firmware Engineer", place="Madison, WI", text=TEXT) -> None:
        self.up[site][path] = {"title": title, "place": place, "text": text}

    def check(self) -> dict[str, Any]:
        self.clock.advance()
        self.asked.clear()
        return discover.run(conn=self.conn, cfg={**CFG, "watch": {"workday": self.watch}})

    def jobs(self) -> dict[str, Any]:
        return {row["url"].partition(".com/")[2]: row for row in self.conn.execute("SELECT * FROM jobs ORDER BY id")}

    def listings(self) -> set[tuple[str, str]]:
        return {(row["source_key"], row["source_id"]) for row in self.conn.execute("SELECT * FROM listings")}


class BothRead(Sites):
    def test_both_are_read_and_the_first_keeps_the_key_it_had(self):
        self.watch = {"contoso": EXTERNAL}
        self.post("External", "/job/Madison/Firmware_R-1001")
        self.check()
        self.watch = {"contoso": EXTERNAL, "contoso/Campus": CAMPUS}
        self.post("Campus", "/job/Madison/Robotics_R-2002", title="Principal Robotics Engineer", text=f"{TEXT} for the test rigs in our new lab")
        stats = self.check()
        self.assertEqual((stats["new"], stats["failed"], stats["closed"]), (1, 0, 0))
        self.assertEqual({at: (row["source_key"], row["company"]) for at, row in self.jobs().items()}, {
            "External/job/Madison/Firmware_R-1001": (FIRST, "Contoso"), "Campus/job/Madison/Robotics_R-2002": (SECOND, "Contoso Labs")})
        self.assertEqual({row["source_key"]: row["last_count"] for row in discover.watched_status(self.conn, {"watch": {"workday": self.watch}}, False)},
                         {FIRST: 1, SECOND: 1})

    def test_one_path_on_both_is_a_listing_on_each(self):
        for site in self.up:
            self.post(site, "/job/Madison/Firmware_R-1001")
        stats = self.check()
        self.assertEqual((stats["new"], stats["reposted"], self.listings()),
                         (1, 0, {(FIRST, "/job/Madison/Firmware_R-1001"), (SECOND, "/job/Madison/Firmware_R-1001")}))

    def test_one_requisition_on_both_is_one_job_until_neither_has_it(self):
        # Each site words it its own way, so only the requisition says so.
        self.post("External", "/job/Madison/Firmware_R-1001")
        self.check()
        self.post("Campus", "/job/Madison-WI/Firmware-Lead_R-1001-1", text="Join the lab. We build embedded firmware for robots in c++ and python, on hardware you can touch.")
        stats = self.check()
        self.assertEqual((stats["new"], stats["reposted"], len(self.jobs()), len(self.listings())), (0, 0, 1, 2))
        self.up["External"].clear()
        self.assertEqual(self.check()["closed"], 0)
        ((at, job),) = self.jobs().items()
        self.assertEqual((at, job["source_key"], job["status"]), ("Campus/job/Madison-WI/Firmware-Lead_R-1001-1", SECOND, "new"))
        self.up["Campus"].clear()
        self.assertEqual(self.check()["closed"], 1)

    def test_a_requisition_number_two_tenants_share_is_two_jobs(self):
        self.post("External", "/job/Madison/Firmware_R-1001")
        self.check()
        fabrikam = sources.Posting("workday:contosolabs", "/job/x/Firmware_R-1001", "Contoso Labs", "Principal Firmware Engineer", "Madison, WI")
        self.assertIsNone(discover._requisition_twin(self.conn, "workday:contosolabs", fabrikam))
        self.assertIsNotNone(discover._requisition_twin(self.conn, "workday:Contoso/Labs", fabrikam))


class OneLeft(Sites):
    def setUp(self):
        super().setUp()
        self.post("External", "/job/Madison/Firmware_R-1001")
        self.post("Campus", "/job/Madison/Robotics_R-2002", title="Principal Robotics Engineer", text=f"{TEXT} for the test rigs in our new lab")
        self.assertEqual(self.check()["new"], 2)
        store.set_status(self.conn, 1, "applied")
        store.set_status(self.conn, 2, "applied")
        self.conn.commit()

    def down(self) -> list[str]:
        return [at.partition("/")[0] for at, row in self.jobs().items() if row["posting_closed_at"]]

    def test_changing_or_removing_a_site_closes_nothing_found_on_either(self):
        self.up["Alumni"] = {}
        external, campus = {"contoso": EXTERNAL}, {"contoso/Campus": CAMPUS}
        for name, watch in (("the second changed", {**external, "contoso/Alumni": {**CAMPUS, "site": "Alumni"}}), ("the second removed", external),
                            ("the first changed", {"contoso": {**EXTERNAL, "site": "Alumni"}, **campus}), ("the first removed", campus)):
            with self.subTest(name):
                self.watch = watch
                for _ in range(2):
                    self.assertEqual(self.check()["closed"], 0)
                self.assertEqual(self.down(), [])

    def test_each_is_asked_only_about_its_own(self):
        self.up["External"].clear()
        self.check()
        self.assertEqual(self.down(), ["External"])
        self.assertFalse([url for url in self.asked if "/Campus/job/Madison/Firmware" in url or "/External/job/Madison/Robotics" in url])


class Written(Sites):
    def test_a_key_that_names_another_site_than_its_own_is_said(self):
        said = lambda ident, **change: discover.watch_problem("workday", ident, {**CAMPUS, **change})
        for ident, change in (("contoso/Campus", {}), ("contoso/campus", {}), ("contoso", {}), ("contoso", {"site": "Alumni"})):
            self.assertEqual(said(ident, **change), "", (ident, change))
        self.assertEqual(said("contoso/Campus", site="Alumni"),
                         '[watch.workday] "contoso/Campus" in profile/search.toml names the site Campus, and its site is Alumni. Write the same one in both.')
        self.assertIn('"contoso/Campus" = { name = "Company"', discover.watch_problem("workday", "contoso/Campus", "Contoso"))
        self.assertIn("isn't a Workday tenant", said("evil.test/Campus"))
        self.assertIn("isn't a Workday tenant", said("/Campus"))
        self.assertIn("names the site", said("contoso/"))

    def test_trying_the_second_asks_its_own_site(self):
        self.post("Campus", "/job/Madison/Robotics_R-2002")
        found = discover.check_source("workday", "contoso/Campus", CAMPUS)
        self.assertEqual((found["ok"], found["count"], found["source"]), (True, 1, SECOND))
        self.assertEqual(self.asked, ["https://contoso.wd1.myworkdayjobs.com/wday/cxs/contoso/Campus/jobs"])

    def test_mail_from_the_tenants_own_address_is_the_employers_on_either(self):
        for source in (FIRST, SECOND, "oracle:contoso.fa.us2/CX_1"):
            with self.subTest(source):
                job = {"company": "Northwind", "source_key": source, "url": ""}
                note = inbox.Message("Recruiting", "contoso", "myworkday.com", "Your application", datetime(2026, 12, 1, tzinfo=UTC))
                self.assertEqual(inbox.is_match(job, note, set()), not source.startswith("oracle"))


class Form(ProfileSection):
    def form(self, *boards, **more) -> dict[str, Any]:
        view = self.view["companies"]
        return {"boards": list(boards), "manual": [dict(entry) for entry in view["manual"]], "queries": list(view["queries"]), "paste": "",
                "max_pages": view["max_pages"], **more}

    def shown(self) -> list[dict[str, Any]]:
        return [{part: board[part] for part in ("was", "kind", "key", "name", "wd", "site")} for board in self.view["companies"]["boards"]]

    def workday(self, result) -> dict[str, Any]:
        return tomllib.loads(result["changes"]["config"])["watch"]["workday"]

    def test_a_second_site_is_added_changed_and_taken_off_and_the_first_stays_as_it_is(self):
        row = lambda site, name="Contoso": {"was": None, "kind": "workday", "key": "contoso", "wd": "wd1", "site": site, "name": name}
        self.save(self.draft("companies", self.form(row("External"))))
        first = self.shown()[0]
        self.assertEqual((first["was"], first["key"]), (FIRST, "contoso"))
        # A new row goes above the others on the page.
        result = self.draft("companies", self.form(row("Campus", "Contoso Labs"), first))
        self.assertEqual((self.workday(result), result["count"]), ({"contoso": EXTERNAL, "contoso/Campus": CAMPUS}, 1))
        self.save(result)
        one, two = self.shown()
        self.assertEqual((two["was"], two["key"], two["site"], self.view["companies"]["boards"][1]["problem"]), (SECOND, "contoso", "Campus", ""))
        self.assertEqual(self.draft("companies", self.form(one, two))["changes"], {})
        # Another site is another board, so what was found on the first one's stays its own.
        moved = self.draft("companies", self.form(one, {**two, "site": "Alumni"}))
        self.assertEqual(self.workday(moved), {"contoso": EXTERNAL, "contoso/Alumni": {**CAMPUS, "site": "Alumni"}})
        self.assertEqual(self.workday(self.draft("companies", self.form({**one, "site": "Alumni"}, two))),
                         {"contoso": {**EXTERNAL, "site": "Alumni"}, "contoso/Campus": CAMPUS})
        self.assertEqual(self.workday(self.draft("companies", self.form(one))), {"contoso": EXTERNAL})
        self.assertEqual(self.workday(self.draft("companies", self.form(two))), {"contoso/Campus": CAMPUS})
        # One taken off and another added at once is another board too, not the old one changed.
        self.assertEqual(self.workday(self.draft("companies", self.form(row("Alumni"), two))),
                         {"contoso/Alumni": {**EXTERNAL, "site": "Alumni"}, "contoso/Campus": CAMPUS})

    def test_two_new_ones_at_once_are_two_boards_and_one_site_twice_is_refused(self):
        row = lambda site: {"was": None, "kind": "workday", "key": "contoso", "wd": "wd1", "site": site, "name": "Contoso"}
        self.assertEqual(self.workday(self.draft("companies", self.form(row("External"), row("Campus")))),
                         {"contoso": EXTERNAL, "contoso/Campus": {**CAMPUS, "name": "Contoso"}})
        for again in ("External", "external"):
            with self.assertRaisesRegex(ValueError, "contoso/" + again + " is listed twice under Workday"):
                self.draft("companies", self.form(row("External"), row(again)))


class Page(Browser):
    def test_a_pasted_second_site_is_offered_and_one_watched_isnt(self):
        toml = store.CONFIG_PATH
        had = toml.read_bytes()
        self.addCleanup(toml.write_bytes, had)
        toml.write_bytes(had.replace(b"[watch.workday]", b'[watch.workday]\ncontoso = { name = "Contoso", wd = "wd1", site = "External" }', 1))

        def look(page, _dialogs):
            page.evaluate("location.hash = '#profile/companies'")
            box = page.get_by_label("A careers page address")
            found = page.locator(".profile-board-found")
            box.fill("contoso.wd1.myworkdayjobs.com/en-US/external")
            found.get_by_text("Watched already, as Contoso.").wait_for()
            self.assertTrue(found.get_by_role("button", name="Add to the watchlist").is_disabled())
            box.fill("contoso.wd1.myworkdayjobs.com/Campus")
            found.get_by_text("contoso.wd1.myworkdayjobs.com/Campus").wait_for()
            self.assertEqual(found.get_by_text("Watched already").count(), 0)
            found.get_by_role("button", name="Add to the watchlist").click()
            page.locator(".profile-board.new").wait_for()
            page.get_by_text('"contoso/Campus" = { name = "Contoso", wd = "wd1", site = "Campus" }').first.wait_for(state="attached")
            for site in ("Campus", "External"):  # Two with one company's name, so each button says which site is its.
                self.assertEqual(page.get_by_role("button", name=f"Stop watching Contoso, {site}", exact=True).count(), 1)
            return [row.get_attribute("aria-label") + "=" + row.input_value() for row in page.locator(".profile-board.workday input").all()]
        self.assertEqual(self.page(look), [
            "Company name=Contoso", "Workday tenant=contoso", "Workday server, such as wd1=wd1", "Workday site=Campus",
            "Company name=Contoso", "Workday tenant=contoso", "Workday server, such as wd1=wd1", "Workday site=External"])


if __name__ == "__main__":
    unittest.main()
