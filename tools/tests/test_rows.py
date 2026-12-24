"""What one row says on a list of jobs: a single preferred city, so a screen holds more than one posting (#864); red only
for what Pyrite works out itself, not for whatever a draft's notes ask you to check (#868); and a title cut short is
whole on hover (#878)."""
import copy

import support

import test_announce
from pyrite import server, store

assert support  # imported first, for the throwaway workspace


class NearHome(test_announce.InTheBrowser):
    """Ten ordinary postings near home, with home and four towns around it preferred. Holds no tests of its own."""
    CITIES = ("Madison, WI", "Middleton, WI", "Verona, WI", "Sun Prairie, WI", "Fitchburg, WI")

    def setUp(self):
        super().setUp()
        self.cfg = copy.deepcopy(support.CFG)
        self.cfg["location"].update(home="Madison, WI", places=["Madison, WI"])
        self.cfg["promote"]["cities"] = [{"name": name} for name in self.CITIES]
        for n, title in enumerate(("Senior Firmware Engineer", "Staff Embedded Engineer", "Senior Controls Engineer", "Principal Test Engineer",
                                   "Senior Robotics Engineer") * 2):
            self.add(source_id=f"p{n}", company=f"Alder Motion {n}", title=title, comp="$140,000 - $175,000", location="Madison, WI",
                     score=80 - n, posted_at=store.now(), location_kind="local")
        self.conn.commit()


class OneCity(NearHome):
    def test_at_least_five_postings_show_at_once(self):
        def look(page):
            page.wait_for_selector("#radar tbody tr[data-id]")
            return page.evaluate("""() => ({ whole: [...document.querySelectorAll('#radar tbody tr[data-id]')].filter((row) => row.getBoundingClientRect().bottom <= innerHeight).length,
              chips: [...document.querySelectorAll('#radar tbody tr[data-id]')].map((row) => [...row.querySelectorAll('.col-signals .pill')].filter((p) => /, WI$/.test(p.textContent)).map((p) => p.textContent)) })""")
        seen = self.browse(look, "#radar", width=1366, height=768)
        self.assertEqual(seen["chips"], [["Madison, WI"]] * 10)
        self.assertGreaterEqual(seen["whole"], 5)

    def test_settings_still_counts_a_posting_under_each_city_its_near(self):
        def look(page):
            page.wait_for_function("() => typeof state !== 'undefined' && state && state.jobs")
            return page.evaluate("(names) => names.map(onRadar)", list(self.CITIES))
        self.assertEqual(self.browse(look, "#radar"), [10] * 5)


class RedMeansSomething(test_announce.InTheBrowser):
    NOTES = "## Before you apply\n\n- **Referral.** Ask Dana for a referral before you send it.\n"

    def ready(self, name, **kw):
        folder = self.folder / name
        folder.mkdir()
        (folder / "notes.md").write_text(self.NOTES, encoding="utf-8")
        return self.add(source_id=name, company=name, title="Firmware Engineer", status="ready", fit="strong", score=70,
                        app_folder=folder.relative_to(support.WORKSPACE).as_posix(), **kw)

    def setUp(self):
        super().setUp()
        self.calm = self.ready("Halcyon")
        soon = support.date.today() + support.timedelta(days=1)
        self.closing = self.ready("Kestrel", description=f"Applications accepted until {soon:%B} {soon.day}, {soon.year}.")
        self.conn.commit()

    def test_a_drafts_notes_alone_make_no_red_on_its_card_or_its_row(self):
        for where, row in (("#pipeline", "#board .card[data-id='{}']"), ("#pipeline/ready", "#stage-page .ready-list li:has([data-job='{}'])")):
            with self.subTest(where=where):
                def look(page, row=row):
                    page.wait_for_selector(row.format(self.calm))
                    red = [page.locator(f"{row.format(job)} .pill.bad").all_inner_texts() for job in (self.calm, self.closing)]
                    return red, page.locator("main").inner_text()
                (calm, closing), text = self.browse(look, where)
                self.assertEqual(calm, [])
                self.assertEqual(len(closing), 1, closing)
                self.assertIn("tomorrow", closing[0].lower())
                self.assertEqual("Check first" in text, False)

    def test_what_to_check_is_still_said_on_the_desk_in_the_panel_and_on_to_do(self):
        def look(page):
            page.wait_for_selector("#stage-page .ready-list li")
            desk = page.locator("#stage-page").inner_text()
            page.evaluate("(id) => openJob(id)", self.calm)
            return desk, page.locator("#job-panel-overview").inner_text(), page.evaluate("() => state.orders.filter((o) => o.kind === 'Send').map((o) => o.detail)")
        desk, panel, sends = self.browse(look, "#pipeline/ready")
        self.assertIn("Ask Dana for a referral", desk)
        self.assertIn("Ask Dana for a referral", panel)
        self.assertTrue(sends and all("Check first: Referral." in said for said in sends), sends)


class WholeTitle(test_announce.InTheBrowser):
    TITLES = [f"Senior/Staff Robotics Software Engineer, {team}" for team in ("Motion Planning", "Perception", "Fleet Tools")]

    def test_a_titles_hover_and_name_are_all_of_it_opened_or_not(self):
        jobs = [self.add(source_id=title, company="Quill Robotics", title=title, location="Madison, WI", score=80 - n) for n, title in enumerate(self.TITLES)]
        store.log_event(self.conn, jobs[1], server.SEEN)
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#radar tbody tr[data-id]")
            named = [page.get_by_role("button", name=title, exact=True).count() for title in self.TITLES]
            rows = page.locator("#radar tbody tr[data-id]")
            return page.eval_on_selector_all("#radar tbody .linkish", "els => els.map((el) => el.title)"), named, [
                "Not opened yet" in rows.nth(n).inner_text() for n in range(3)]
        hover, named, unopened = self.browse(look, "#radar", width=1366, height=768)
        self.assertEqual((hover, named, unopened), (self.TITLES, [1, 1, 1], [True, False, True]))
