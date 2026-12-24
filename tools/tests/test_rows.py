"""What one row says on a list of jobs: a single preferred city, so a screen holds more than one posting (#864)."""
import copy

import support

import test_announce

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
                     score=80 - n, posted_at=support.store.now(), location_kind="local")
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
