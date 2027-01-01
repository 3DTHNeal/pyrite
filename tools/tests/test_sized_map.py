"""Sized by jobs, the experiment on Prospects' map that gives each place room for the jobs in an industry: off until it's
turned on, every prospect still on it in the place it's in, and the figures it's drawn from what the Census Bureau counted."""
import itertools
import json
import math
import unittest

import support
from support import CFG  # Imported first, for the throwaway workspace.

import test_prospect_map
from pyrite import options, server
from test_prospect_map import ON, REST, TOWNS

JOBS = server.STATIC / "jobs"
INDUSTRIES = ("all", "software", "electronics", "manufacturing", "finance", "health")


def ring_area(points) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(points, [*points[1:], points[0]], strict=True)) / 2


def lines(held) -> list[list[tuple[int, int]]]:
    """Each run of a file as its points, which it holds as a first point and the steps after it."""
    return [list(zip(itertools.accumulate(run[::2]), itertools.accumulate(run[1::2]), strict=True)) for run in held["runs"]]


def read(name: str) -> dict:
    return json.loads((JOBS / f"{name}.json").read_text(encoding="utf-8"))


class Files(unittest.TestCase):
    """What art/map/stretch.py wrote, checked against itself: nobody can read two megabytes of borders in a review."""
    @classmethod
    def setUpClass(cls):
        cls.ground = read("ground")
        cls.held = {name: read(name) for name in INDUSTRIES}

    def sizes(self, held) -> list[float]:
        runs = lines(held)
        out = []
        for rings in self.ground["rings"]:
            points = [[point for at in ring for point in (runs[at] if at >= 0 else runs[~at][::-1])[:-1]] for ring in rings]
            out.append(sum(map(ring_area, points)))
        return out

    def test_each_is_served_and_ships(self):
        self.assertEqual({path.stem for path in JOBS.iterdir()}, {"ground", *INDUSTRIES})
        for name in ("ground", *INDUSTRIES):
            self.assertIn(f"/static/jobs/{name}.json", server.STATIC_FILES)
        self.assertIn('"static/jobs/*"', (support.CODE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        notices = (support.CODE_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for words in ("tools/pyrite/static/jobs/", "County Business Patterns", "art/map/stretch.py"):
            self.assertIn(words, notices)

    def test_every_county_has_a_border_that_closes_and_a_figure_in_each(self):
        ground = self.ground
        for name in ("counties", "states", "area"):
            self.assertEqual(len(ground[name]), len(ground["rings"]), name)
        self.assertEqual(len(set(ground["states"])), 49)
        runs = lines(ground)
        for rings in ground["rings"]:
            for ring in rings:
                ends = [(runs[at][0], runs[at][-1]) if at >= 0 else (runs[~at][-1], runs[~at][0]) for at in ring]
                self.assertTrue(all(one[1] == after[0] for one, after in zip(ends, [*ends[1:], ends[0]], strict=True)))
        for name, held in self.held.items():
            self.assertEqual(len(held["jobs"]), len(ground["rings"]), name)
            self.assertEqual([len(run) for run in held["runs"]], [len(run) for run in ground["runs"]], name)

    def test_the_jobs_add_up_to_no_more_than_the_country_has(self):
        for name, held in self.held.items():
            with self.subTest(name):
                placed = sum(held["jobs"]) + sum(held["far"].values())
                self.assertLessEqual(placed, held["total"])
                self.assertGreater(placed, .9 * held["total"])
        # From the Bureau's own table for the country, so a wrong code or a column read twice shows.
        self.assertEqual((self.held["all"]["total"], self.held["software"]["total"], self.held["electronics"]["total"]), (139831742, 4060660, 815444))

    def test_each_place_is_as_large_as_its_jobs_say(self):
        land = self.sizes(self.ground)
        self.assertGreater(min(land), 0)
        for name, held in self.held.items():
            with self.subTest(name):
                sizes, jobs = self.sizes(held), held["jobs"]
                want = [sum(sizes) * ((1 - held["land"]) * count / sum(jobs) + held["land"] * each / sum(land)) for count, each in zip(jobs, land, strict=True)]
                by_area = {}
                for area, size, due, count in zip(self.ground["area"], sizes, want, jobs, strict=True):
                    if area >= 0:
                        by_area[area] = [a + b for a, b in zip(by_area.get(area, (0, 0, 0)), (size, due, count), strict=True)]
                off = {self.ground["areas"][area][0]: size / due - 1 for area, (size, due, count) in by_area.items() if count >= held["least"] * sum(jobs)}
                self.assertGreater(len(off), 50)
                self.assertEqual({place: by for place, by in off.items() if abs(by) > .12}, {})
                large = [size / due - 1 for size, due, count in zip(sizes, want, jobs, strict=True) if count >= .01 * sum(jobs)]
                self.assertLess(max(map(abs, large)), .07)
                # A border that crosses itself has a place inside out, where nothing could be drawn.
                self.assertLess(-sum(size for size in sizes if size < 0) / sum(sizes), .005)


SIZED = "#radar-map button:text-is('Sized by jobs')"
# Which of the city areas each dot is over, from the shapes themselves.
OVER = """() => Object.fromEntries([...document.querySelectorAll('.map-dot')].map((dot) => {
  const [x, y] = dot.getAttribute('transform').match(/-?[\\d.]+/g).map(Number);
  const point = Object.assign(document.querySelector('.map-picture').createSVGPoint(), { x, y });
  const on = [...document.querySelectorAll('.sized-area')].find((area) => area.isPointInFill(point));
  return [dot.querySelector('title').textContent, on ? on.dataset.area : ''];
}))"""
# How much of the picture's land is a city area's, from its shape's points.
SHARE = """(name) => { const size = (path) => path.getAttribute('d').split('Z').filter(Boolean).reduce((sum, ring) => {
    const points = ring.slice(1).split('L').map((point) => point.split(',').map(Number));
    return sum + points.reduce((twice, [x, y], n) => { const [x2, y2] = points[(n + 1) % points.length]; return twice + x * y2 - x2 * y; }, 0) / 2; }, 0);
  const all = [...document.querySelectorAll('.sized-area, .sized-rest')].map((path) => [path.dataset.area, size(path)]);
  return all.filter(([area]) => area === name)[0][1] / all.reduce((sum, [, each]) => sum + each, 0); }"""


class Sized(test_prospect_map.Mapped):
    ON = True

    def setUp(self):
        super().setUp()
        self.cfg["dashboard"] = {**self.cfg.get("dashboard", {}), "sized_map": self.ON}

    def sized(self, steps, **size):
        def look(page):
            page.click(SIZED)
            page.wait_for_selector(".sized-area")
            return steps(page)
        return self.look(look, **size)

    @staticmethod
    def shown(page, industry: str) -> None:
        page.wait_for_function("(by) => sizedDrawn.key.startsWith(`${by} `) && document.querySelector('.sized-area')", arg=industry)


class Off(Sized):
    ON = False

    def test_nothing_shows_until_it_is_turned_on(self):
        def steps(page):
            return page.locator("#radar-map .map-bar button").all_inner_texts(), page.evaluate("performance.getEntriesByType('resource').filter((one) => one.name.includes('/static/jobs/')).length")
        self.assertEqual(self.look(steps), (["Near home", "Whole country"], 0))

    def test_it_is_a_switch_in_settings_that_starts_off(self):
        field = options.FIELDS["dashboard.sized_map"]
        self.assertEqual((field["kind"], field["default"]), ("switch", False))
        for value, on in ((None, False), (True, True), (False, False), ("true", False), (1, False)):
            with self.subTest(value=value):
                board = {} if value is None else {"sized_map": value}
                self.assertIs(server.build_state(self.conn, {**CFG, "dashboard": board})["sized_map"], on)
                if value is not None:
                    self.assertIs(options.read_as(field, value), on)


class Picture(Sized):
    def test_every_prospect_is_on_it_in_the_place_it_is_in(self):
        def steps(page):
            page.click("#radar-map button:text-is('Whole country')")
            wide = page.evaluate(TOWNS), page.evaluate(REST)
            page.click(SIZED)
            return wide, (page.evaluate(TOWNS), page.evaluate(REST)), page.evaluate(OVER), page.locator(".map-home").count()
        wide, sized, over, home = self.sized(steps)
        self.assertEqual(sized, wide)
        self.assertEqual(over, {"Middleton, WI: 2 jobs": "Madison", "Boise City, ID: 1 job": "Boise", "Chicago, IL: 1 job": "Chicago",
                                "New York, NY: 1 job": "New York", "Rockford, IL: 1 job": ""})  # Too few jobs to be a place of its own.
        self.assertEqual(home, 1)

    def test_a_dot_opens_its_jobs_as_on_the_real_map(self):
        def steps(page):
            page.click(".map-dot:has(title:text-matches('^Boise'))")
            return page.locator(".map-side .map-jobs > li").count(), page.evaluate(ON)["text"], page.locator(".sized-area").count() > 50
        self.assertEqual(self.sized(steps), (1, "All towns", True))

    def test_places_are_sized_by_the_industry_picked_which_is_remembered(self):
        def steps(page):
            whole = page.evaluate(SHARE, "San Francisco Bay Area")
            page.select_option("#sized-by", "software")
            self.shown(page, "software")
            software = page.evaluate(SHARE, "San Francisco Bay Area")
            page.reload()
            page.wait_for_selector("#radar-map .map-picture")
            page.click(SIZED)
            page.wait_for_selector(".sized-area")
            return whole, software, page.input_value("#sized-by"), page.evaluate(ON)["text"]
        whole, software, kept, _ = self.sized(steps)
        ground, jobs = read("ground"), read("software")
        bay = [name for name, _ in ground["areas"]].index("San Francisco Bay Area")
        due = (1 - jobs["land"]) * sum(count for count, area in zip(jobs["jobs"], ground["area"], strict=True) if area == bay) / sum(jobs["jobs"])
        self.assertTrue(math.isclose(software, due, abs_tol=.01), (software, due))
        self.assertLess(whole, software / 3)
        self.assertEqual(kept, "software")

    def test_it_says_what_size_means_and_what_is_left_out(self):
        def steps(page):
            first = " ".join(page.inner_text(".sized-says").split())
            page.click(".sized-about summary")
            page.wait_for_function("() => sizedTold")
            page.evaluate("renderRadar()")
            return first, " ".join(page.inner_text(".sized-says").split())
        first, says = self.sized(steps)
        self.assertIn("jobs people had there, not openings", first)
        held = read("all")
        missing = held["total"] - sum(held["jobs"]) - sum(held["far"].values())
        for words in ("had jobs in March 2023", "every kind but farms", "anyone who works for themselves", "whole commuting region", "distances mean nothing", "8% of the picture", "Midwest", f"{missing:,} jobs ({missing / held['total']:.0%})", "County Business Patterns"):
            self.assertIn(words, says)

    def test_the_places_are_listed_in_words_with_their_figures(self):
        def steps(page):
            page.click(".sized-places summary")
            return page.locator(".sized-places tbody tr").first.inner_text().split("\t"), page.locator(".sized-places tbody tr").count(), page.get_by_role("img", name="sized by its jobs").count()
        first, count, image = self.sized(steps)
        ground, held = read("ground"), read("all")
        york = [name for name, _ in ground["areas"]].index("New York")
        jobs = sum(each for each, area in zip(held["jobs"], ground["area"], strict=True) if area == york)
        self.assertEqual([each.strip() for each in first], ["New York", f"{jobs:,}", f"{jobs / held['total']:.1%}"])
        self.assertGreater(count, 50)
        self.assertEqual(image, 1)

    def test_home_and_its_jobs_stay_put_however_often_it_is_drawn(self):
        self.conn.execute("UPDATE jobs SET location = 'Madison, WI' WHERE company = 'Near A'")
        self.conn.commit()

        def steps(page):
            where = """() => [[...document.querySelectorAll('.map-dot')].map((dot) => dot.getAttribute('transform')), document.querySelector('.map-home').getAttribute('d')]"""
            first = page.evaluate(where)
            page.evaluate("() => { for (let n = 0; n < 8; n += 1) renderRadar(); }")
            return first, page.evaluate(where)
        first, after = self.sized(steps)
        self.assertEqual(after, first)

    def test_no_place_has_its_figure_while_a_larger_one_has_not(self):
        def steps(page):
            shown = []
            for industry in INDUSTRIES:
                page.select_option("#sized-by", industry)
                self.shown(page, industry)
                shown.append(page.evaluate("() => [...document.querySelectorAll('.sized-name.figure')].map((text) => text.textContent)"))
            return shown
        for width in (1366, 390):
            for industry, figures in zip(INDUSTRIES, self.sized(steps, width=width), strict=True):
                with self.subTest(industry, width=width):
                    held, area = read(industry), read("ground")["area"]
                    jobs = sorted((sum(each for each, at in zip(held["jobs"], area, strict=True) if at == one) for one in set(area) - {-1}), reverse=True)
                    self.assertEqual(figures, [f"{each:,}" for each in jobs[:len(figures)]])
                    if width == 1366:
                        self.assertGreater(len(figures), 1)

    def test_a_place_pressed_says_its_figure(self):
        def steps(page):
            page.locator(".sized-area[data-area='Dallas']").dispatch_event("click")
            pressed = page.inner_text(".sized-pressed")
            page.evaluate("renderRadar()")
            return pressed, page.inner_text(".sized-pressed"), page.locator(".sized-area[data-area='Dallas'] title").text_content()
        pressed, after, title = self.sized(steps)
        self.assertTrue(pressed.startswith("Dallas: "), pressed)
        self.assertEqual((pressed, pressed), (after, title))

    def test_go_to_finds_it(self):
        def steps(page):
            found = page.evaluate("() => paletteEntries().filter((entry) => entry.label === 'Map sized by jobs' && entry.kind === 'Section').length")
            page.evaluate("() => { showTab('todo'); paletteEntries().find((entry) => entry.label === 'Map sized by jobs' && entry.kind === 'Section').go(); }")
            page.wait_for_selector(".sized-area")
            page.evaluate("state.sized_map = false")
            return found, page.get_attribute(SIZED, "aria-pressed"), page.evaluate("() => paletteEntries().filter((entry) => entry.label === 'Map sized by jobs' && entry.kind === 'Section').length")
        self.assertEqual(self.look(steps), (1, "true", 0))

    def test_another_group_stays_on_it(self):
        def steps(page):
            self.group(page, "Would mean a move")
            return page.get_attribute(SIZED, "aria-pressed"), sorted(page.evaluate(TOWNS))
        self.assertEqual(self.sized(steps), ("true", ["Boise City, ID", "Chicago, IL", "New York, NY"]))

    def test_a_town_on_the_shore_is_on_the_nearest_land(self):
        """San Francisco, where nearby.py puts it, and towns whose points the smoothed shore leaves in the water."""
        def steps(page):
            return page.evaluate("""() => [[37.7749, -122.4194], [42.2870, -70.8774], [24.5548, -81.8021], [41.2835, -70.0995]].map((point) => {
              const [x, y] = sizedLay.at(point);
              const at = Object.assign(document.querySelector('.map-picture').createSVGPoint(), { x, y });
              const on = [...document.querySelectorAll('.sized-area, .sized-rest')].find((land) => land.isPointInFill(at) || land.isPointInStroke(at));
              return on ? on.dataset.area : `${x}, ${y}`; })""")
        found = self.sized(steps)
        self.assertEqual(found[:2], ["San Francisco Bay Area", "Boston"])
        self.assertEqual([each for each in found[2:] if each.startswith("-10000")], [])

    def test_each_place_says_its_own_figure_and_wears_its_regions_colour(self):
        def steps(page):
            return page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('.sized-area, .sized-rest, .sized-far')].map((land) =>
              [land.dataset.area, [land.querySelector('title').textContent, getComputedStyle(land).fill]]))""")
        land, held = self.sized(steps), read("all")
        for name, abbr in (("Alaska", "AK"), ("Hawaii", "HI")):  # The whole state's, from the state's own row: a county left out is in it.
            self.assertEqual(land[name][0], f"{name}: {held['far'][abbr]:,} jobs, {held['far'][abbr] / held['total']:.1%} of the country's")
        self.assertEqual(held["far"], {"AK": 263691, "HI": 520043})
        self.assertIn("The rest of Texas", land)
        ground = read("ground")
        area = [name for name, _ in ground["areas"]]
        own = {n for n in range(len(area)) if sum(jobs for jobs, at in zip(held["jobs"], ground["area"], strict=True) if at == n) >= held["least"] * sum(held["jobs"])}
        rest = sum(jobs for jobs, at, state in zip(held["jobs"], ground["area"], ground["states"], strict=True) if state == "TX" and at not in own)
        self.assertEqual(land["The rest of Texas"][0], f"The rest of Texas: {rest:,} jobs in the counties with a figure")
        self.assertEqual(len({land[name][1] for name in ("Seattle", "Chicago", "Dallas", "Boston", "The rest of Texas")}), 5)
        self.assertEqual(land["Seattle"][1], land["Los Angeles"][1])
        self.assertTrue({"Portland, OR", "Portland, ME"} <= set(land), "Two cities of a name say which is which.")

    def test_the_table_and_the_list_of_the_rest_stay_open_through_another_industry(self):
        def steps(page):
            page.click(".sized-places summary")
            page.click(".map-rest summary")
            page.evaluate("renderRadar()")
            again = page.locator(".sized-places[open]").count(), page.locator(".map-rest[open]").count()
            tall = page.locator(".map-picture").bounding_box()["height"]
            waiting = []
            page.route("**/static/jobs/software.json", lambda route: waiting.append(route))
            with page.expect_request("**/static/jobs/software.json"):
                page.select_option("#sized-by", "software")
            page.wait_for_selector(".sized-waits")
            during = page.locator(".map-rest[open]").count(), page.evaluate(REST), page.locator(".map-frame").bounding_box()["height"] >= tall
            waiting[0].continue_()
            page.wait_for_selector(".sized-area")
            return again, during, (page.locator(".sized-places[open]").count(), page.locator(".map-rest[open]").count())
        again, during, after = self.sized(steps)
        self.assertEqual((again, after), ((1, 1), (1, 1)))
        self.assertEqual(during, (1, "3 not on the map: 1 remote, 1 with no clear place, 1 in a town Pyrite couldn't find", True))

    def test_an_industry_picked_in_a_look_from_to_do_goes_with_the_look(self):
        def steps(page):
            page.select_option("#sized-by", "finance")
            self.shown(page, "finance")
            page.evaluate("showProspects(Object.keys(RADAR_SHOWS)[0])")
            page.click("#radar-views button:text-is('Map')")
            page.select_option("#sized-by", "health")
            self.shown(page, "health")
            page.evaluate("backToYourFilters()")
            self.shown(page, "finance")
            return page.input_value("#sized-by")
        self.assertEqual(self.sized(steps), "finance")

    def test_turned_off_while_on_it_the_real_map_is_back(self):
        def steps(page):
            page.evaluate("() => { state.sized_map = false; renderRadar(); }")
            return page.locator(SIZED).count(), page.locator(".map-state").count(), page.locator(".sized-area, #sized-by").count()
        self.assertEqual(self.sized(steps), (0, 51, 0))

    def test_alaska_and_hawaii_are_beside_it_and_the_sea_is_nowhere(self):
        def steps(page):
            return page.evaluate("""() => { const at = sizedLay.at;
              const on = (point) => [...document.querySelectorAll('.sized-far')].filter((far) => far.isPointInFill(Object.assign(document.querySelector('.map-picture').createSVGPoint(),
                { x: at(point)[0], y: at(point)[1] }))).map((far) => far.dataset.area);
              return [on([64, -150]), on([21.45, -158]), at([18.4, -66.1])[0] < -100, at([35, -60])[0] < -100]; }""")
        self.assertEqual(self.sized(steps), [["Alaska"], ["Hawaii"], True, True])

    def test_towns_keep_to_their_own_county_however_it_is_bent(self):
        """Every county's middle point in, and where it's put out, for the industry that bends them most."""
        def steps(page):
            page.select_option("#sized-by", "software")
            self.shown(page, "software")
            return page.evaluate("""() => { let [on, off] = [0, 0];
              const kept = sizedFiles.get('software');
              sizedFiles.get('ground').rings.forEach((rings, county) => {
                const shape = sizedRings(sizedFiles.get('ground'), county);
                const middle = [0, 1].map((axis) => shape[0].reduce((sum, point) => sum + point[axis], 0) / shape[0].length);
                if (!sizedWithin([shape[0]], middle) || !sizedWithin(shape, middle)) return;
                const bent = sizedRings(kept, county);
                const [x, y] = sizedMove(kept, middle);
                // In it, or on it where it's a sliver, which is a fraction of a pixel wide.
                if (sizedWithin([bent[0]], [x, y]) || bent[0].some((point) => Math.hypot(point[0] - x, point[1] - y) < 5)) on += 1;
                else if (Math.abs(sizedArea(bent)) > 400) off += 1;
              });
              return [on, off]; }""")
        on, off = self.sized(steps)
        self.assertGreater(on, 2000)
        self.assertEqual(off, 0)


class Trouble(Sized):
    def test_files_that_do_not_come_leave_the_rest_working(self):
        def steps(page):
            page.route("**/static/jobs/*", lambda route: route.abort())
            page.click(SIZED)
            page.wait_for_selector(".map-frame:has-text('Try again')")
            said = page.inner_text(".map-frame")
            towns = page.evaluate(TOWNS)
            page.unroute("**/static/jobs/*")
            page.click(".map-frame button:text-is('Try again')")
            page.wait_for_selector(".sized-area")
            page.click("#radar-map button:text-is('Whole country')")
            return said, len(towns), page.locator(".map-state").count(), page.locator(".sized-area").count()
        said, towns, states, sized = self.look(steps)
        self.assertIn("didn't load", said)
        self.assertEqual((towns, states, sized), (5, 51, 0))

    def test_one_industry_late_or_lost_holds_up_no_other(self):
        def steps(page):
            held = []
            page.route("**/static/jobs/software.json", lambda route: held.append(route))
            page.click(SIZED)
            page.wait_for_selector(".sized-area")
            page.select_option("#sized-by", "software")
            page.wait_for_selector(".sized-waits:has-text('Drawing')")
            page.select_option("#sized-by", "health")
            self.shown(page, "health")
            held[0].abort()
            page.wait_for_function("() => sizedFailed.has('software')")
            health = page.locator(".sized-area").count() > 50, page.locator(".sized-waits").count()
            page.unroute("**/static/jobs/software.json")
            page.select_option("#sized-by", "software")  # Picked again, it's asked for again.
            self.shown(page, "software")
            return health
        self.assertEqual(self.look(steps), (True, 0))

    def test_it_fits_a_phone_in_light_and_dark(self):
        def steps(page):
            found = []
            for scheme in ("light", "dark"):
                page.emulate_media(color_scheme=scheme)
                found.append(page.evaluate("""() => [document.documentElement.scrollWidth <= innerWidth, document.querySelectorAll('.sized-name').length > 2,
                  getComputedStyle(document.querySelector('.sized-area')).fill !== getComputedStyle(document.querySelector('.sized-name')).fill]"""))
            return found
        self.assertEqual(self.sized(steps, width=360, height=740), [[True, True, True]] * 2)


if __name__ == "__main__":
    unittest.main()
