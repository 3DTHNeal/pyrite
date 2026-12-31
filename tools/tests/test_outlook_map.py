"""The Outlook view of the map: nothing is shaded before you say what your work is; the shade, the number, the list and the
words say one thing for every state; and all of it is reached without a mouse or colours."""
import json
import re
from unittest import mock

import support  # Imported first, for the throwaway workspace.

from pyrite import demand, publicfile, score, server, wages
from test_prospect_map import Mapped

INDUSTRIAL, SOFTWARE = "17-2112", "15-1252"
TITLES = {INDUSTRIAL: "Industrial Engineers", SOFTWARE: "Software Developers", "29-1141": "Registered Nurses"}
SHARES = {"WI": 1.6, "IL": 1.3, "MI": 0.2, "OH": 0.6}
CHANGES = {"WI": -5.0, "CO": 25.0, "OH": 12.5}


def figures() -> dict:
    """Made-up figures: Alaska gives none, Wyoming's are too few, Nevada's projection is for other years, and every state not named is about the US share."""
    def engineers(state: str) -> list:
        return [90 if state == "WY" else round(9000 * SHARES.get(state, 1.0)), CHANGES.get(state, 5.0), 700]
    states = {code: {state: engineers(state) for state in score.US_STATES if state != "AK"} for code in TITLES}
    states[SOFTWARE] = {state: [2700, 5.0, 100] for state in score.US_STATES}
    for rows in states.values():
        rows["US"] = [450_000, 4.0, 40_000]
    years = {state: [2020, 2030] if state == "NV" else [2022, 2032] for state in (*score.US_STATES, "US")}
    return {"titles": TITLES, "years": years, "totals": {state: 225_000_000 if state == "US" else 4_500_000 for state in years}, "states": states}


def paid() -> dict:
    """What wages.view says, made up: Texas has three metro areas, one of them the state's figure and one small, and Alaska has none."""
    def judged(pay: int, worth: int) -> dict:
        change = round((worth / 90_000 - 1) * 100)
        return {"pay": pay, "worth": worth, "change": change, "band": wages.band(change)}

    def metro(code: str, name: str, people: int, pay: int, worth: int, level: int = 1, **more) -> dict:
        return {"code": code, "name": name, "people": people, "level": level, "home": False, "most": name[-2:], "matches": 124_000, **judged(pay, worth), **more}
    states = {state: {**judged(95_000, 91_000), "says": wages.SAID[2]} for state in score.US_STATES}
    states |= {"TX": {**judged(110_000, 112_000), "says": wages.SAID[4]}, "CA": {**judged(150_000, 70_000), "says": wages.SAID[0]}, "AK": {"none": wages.NO_FIGURE}}
    home = metro("31540", "Madison, WI", 700_000, 90_000, 90_000, home=True)
    del home["matches"]
    metros = {"WI": [home], "CA": [metro("41740", "San Diego-Chula Vista-Carlsbad, CA", 3_300_000, 160_000, 110_000)],
              "TX": [metro("19100", "Dallas-Fort Worth-Arlington, TX", 8_000_000, 111_000, 105_000), metro("10180", "Abilene, TX", 180_000, 99_000, 140_000, 3),
                     *(metro(f"9000{n}", f"Town {n}, TX", 90_000 - n, 95_000, 96_000, 2) for n in range(6))]}
    # Two states share one, which is worth more on the side fewer live on, and El Paso has the state's figure.
    across = {"code": "38900", "name": "Portland-Vancouver-Hillsboro, OR-WA", "people": 2_500_000, "level": 1, "home": False, "matches": 150_000}
    metros |= {"OR": [{**across, **judged(125_000, 102_000), "most": "OR", "side": 78}], "WA": [{**across, **judged(125_000, 135_000), "most": "OR", "side": 22}]}
    metros["TX"].append(metro("21340", "El Paso, TX", 870_000, 111_000, 139_000, 3))
    return {"works": {INDUSTRIAL: {"home": 90_000, "states": states, "metros": metros, "left": {"CT": ["Bridgeport-Stamford-Danbury, CT"]}}}, "source": {"period": "July 2026 to June 2027", "url": "https://wages.example/"},
            "failed": "", "home": "Madison, WI", "state": "WI", "mine": True, "missed": "", "whole_state": False, "for": "a single person who rents"}


class Outlook(Mapped):
    WORK: tuple[str, ...] = (INDUSTRIAL,)

    def setUp(self):
        super().setUp()
        self.cfg["market"] = {"state": "Wisconsin", "occupations": list(self.WORK)}
        self.paid = paid()
        self.clear()
        self.addCleanup(self.clear)
        demand.WORK.path().parent.mkdir(parents=True, exist_ok=True)
        demand.WORK.path().write_text(json.dumps(figures()), encoding="utf-8")
        for patch in (mock.patch.object(publicfile, "download", side_effect=AssertionError("Tests never reach the network.")),
                      mock.patch.object(wages, "view", side_effect=lambda *_: self.paid)):
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def clear():
        demand.WORK.forget()
        demand.WORK.path().unlink(missing_ok=True)

    def ahead(self, steps, **size):
        def look(page):
            page.click("#radar-views button:text-is('Outlook')")
            page.wait_for_selector("#radar-map .map-side > *")
            return steps(page)
        return self.look(look, **size)

    def keep(self, add=None, remove=None) -> list[str]:
        """demand.save, over this test's own settings."""
        held = self.cfg["market"]["occupations"]
        self.cfg["market"]["occupations"] = [*held, add] if add else [code for code in held if code != remove]
        return self.cfg["market"]["occupations"]

    def saving(self):
        return mock.patch.object(demand, "save", side_effect=self.keep)

    @staticmethod
    def side(page) -> str:
        return " ".join(page.locator(".map-side").inner_text().split())


SHADES = "() => Object.fromEntries([...document.querySelectorAll('.map-state')].map((s) => [s.dataset.state, [...s.classList].find((c) => /^s\\d$/.test(c))]))"
BANDS = """() => Object.fromEntries([...document.querySelectorAll('.outlook-band')].map((head) => [head.textContent,
  [...head.nextElementSibling.querySelectorAll('.outlook-row')].map((row) => row.dataset.state)]))"""


class Shaded(Outlook):
    def test_every_state_is_shaded_as_the_list_and_its_name_say(self):
        def steps(page):
            tips = page.evaluate("() => Object.fromEntries([...document.querySelectorAll('.map-state')].map((s) => [s.dataset.state, s.querySelector('title').textContent]))")
            return page.evaluate(SHADES), page.evaluate(BANDS), tips, page.locator(".outlook-legend").inner_text()
        shades, bands, tips, legend = self.ahead(steps)
        self.assertEqual(set(shades), set(score.US_STATES))
        self.assertEqual([shades[state] for state in ("WI", "IL", "TX", "OH", "MI", "AK", "WY")], ["s5", "s4", "s3", "s2", "s1", "s0", "s0"])
        self.assertEqual(list(bands), ["5Much more common", "4More common", "3About the US share", "2Less common", "1Much less common", "No figure to go by"])
        for name, states in bands.items():
            for state in states:
                self.assertEqual(shades[state], f"s{name[0]}" if name[0].isdigit() else "s0", state)
        self.assertEqual(sorted(state for states in bands.values() for state in states), sorted(score.US_STATES))
        self.assertEqual((tips["WI"], tips["AK"]), ("Wisconsin: much more common", "Alaska: no figure to go by"))
        self.assertIn("Jobs in this work in 2022, against the US share", legend)

    def test_long_term_shades_by_each_states_own_projection(self):
        def steps(page):
            page.click("#radar-map button:text-is('Long term')")
            return page.evaluate(SHADES), page.evaluate(BANDS), page.locator(".outlook-legend").inner_text(), page.locator(".outlook-from").inner_text()
        shades, bands, legend, sources = self.ahead(steps)
        self.assertEqual([shades[state] for state in ("CO", "OH", "TX", "WI", "NV", "AK")], ["s5", "s4", "s3", "s1", "s0", "s0"])
        self.assertEqual(bands["1Far behind most states"], ["WI"])
        self.assertIn("Change in jobs, 2022 to 2032, against the middle state's (+5%)", legend)
        self.assertIn("each state's own projections, 2022 to 2032", sources)
        self.assertIn("Now is jobs that existed in 2022, not openings", sources)

    def test_the_list_is_in_order_of_what_it_shows(self):
        def steps(page):
            def shown():
                return [float(text.replace("−", "-").split()[0].rstrip("%")) for text in page.locator(".outlook-row .count").all_inner_texts() if text]
            now = shown()
            page.click("#radar-map button:text-is('Long term')")
            return now, shown()
        for figures_shown in self.ahead(steps):
            self.assertEqual(figures_shown, sorted(figures_shown, reverse=True))
            self.assertGreaterEqual(len(figures_shown), 48)

    def test_a_press_on_a_state_opens_its_figures_and_your_jobs_there(self):
        def steps(page):
            # Inside the outline of the state itself, so a shape under another's name would show.
            page.evaluate("() => document.querySelector('.map-state[data-state=IL]').dispatchEvent(new MouseEvent('click', { bubbles: true }))")
            first = self.side(page), page.locator(".map-side .map-jobs > li").count(), page.evaluate("() => document.activeElement.textContent")
            page.click(".map-back")
            return first, page.evaluate("() => document.activeElement.dataset.state")
        (says, jobs, focus), back = self.ahead(steps)
        for words in ("Illinois", "Now: more common than across the US. About 11,700 jobs in 2022, 2.6 in every 1,000. US: 2.0.", "Pay: averages $95,000 in its metro areas, worth $91,000 where you live. At home this work averages $90,000.",
                      "Long term: about the middle. Up 5%, 2022 to 2032, about 700 openings a year, counting people replaced.", "Your jobs here: 2"):
            self.assertIn(words, says)
        self.assertEqual((jobs, focus, back), (2, "All states", "IL"))

    def test_each_outline_goes_by_its_own_states_letters(self):
        middles = {"WI": (44.5, -89.8), "TX": (31.5, -99.3), "DE": (39.0, -75.5), "WY": (43.0, -107.5), "ME": (45.3, -69.2), "NV": (39.3, -116.6)}
        found = self.ahead(lambda page: page.evaluate("""(places) => {
          const inside = (rings, lat, lon) => rings.reduce((odd, ring) => ring.reduce((o, [y1, x1], n) => {
            const [y2, x2] = ring[(n + 1) % ring.length];
            return (y1 > lat) !== (y2 > lat) && lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1 ? !o : o; }, odd), false);
          return Object.fromEntries(Object.entries(places).map(([name, [lat, lon]]) => [name, mapShapes.filter((s) => inside(s.rings, lat, lon)).map((s) => s.state)]));
        }""", middles))
        self.assertEqual(found, {state: [state] for state in middles})

    def test_the_letters_are_in_the_order_of_the_census_bureaus_numbers(self):
        numbers = {"AL": 1, "AK": 2, "AZ": 4, "AR": 5, "CA": 6, "CO": 8, "CT": 9, "DE": 10, "DC": 11, "FL": 12, "GA": 13, "HI": 15, "ID": 16, "IL": 17, "IN": 18, "IA": 19,
                   "KS": 20, "KY": 21, "LA": 22, "ME": 23, "MD": 24, "MA": 25, "MI": 26, "MN": 27, "MS": 28, "MO": 29, "MT": 30, "NE": 31, "NV": 32, "NH": 33, "NJ": 34,
                   "NM": 35, "NY": 36, "NC": 37, "ND": 38, "OH": 39, "OK": 40, "OR": 41, "PA": 42, "RI": 44, "SC": 45, "SD": 46, "TN": 47, "TX": 48, "UT": 49, "VT": 50,
                   "VA": 51, "WA": 53, "WV": 54, "WI": 55, "WY": 56}
        script = (server.STATIC / "views" / "map.js").read_text(encoding="utf-8")
        letters = re.search(r'MAP_STATES = \("(.+?) "\s*\+ "(.+?)"\)', script)
        outlines = json.loads((server.STATIC / "us-states.json").read_text(encoding="utf-8"))
        self.assertEqual(dict(zip(" ".join(letters.groups()).split(), sorted(outlines["states"]), strict=True)), {state: f"{n:02}" for state, n in numbers.items()})

    def test_a_state_with_no_figure_says_why_and_one_with_no_jobs_says_what_pyrite_sees(self):
        def steps(page):
            said = []
            for state in ("AK", "WY", "NV"):
                page.click(f".outlook-row[data-state={state}]")
                said.append(self.side(page))
                page.click(".map-back")
            return said
        alaska, wyoming, nevada = self.ahead(steps)
        self.assertEqual(alaska.count("This state gives no figure for this work."), 1)
        self.assertIn("None. Pyrite sees only the boards you watch.", alaska)
        self.assertEqual(wyoming.count("too few of these jobs to go by"), 1)
        self.assertIn("2020 to 2030, so it isn't set beside the others", nevada)

    def test_your_filters_and_group_change_the_dots_and_never_the_shading(self):
        def steps(page):
            before = page.evaluate(SHADES), page.locator(".map-dot").count()
            self.group(page, "In your area")
            return before, (page.evaluate(SHADES), page.locator(".map-dot").count()), page.get_attribute("#radar-views button:text-is('Outlook')", "aria-pressed")
        before, after, on = self.ahead(steps)
        self.assertEqual((before[0], on), (after[0], "true"))
        self.assertGreater(before[1], after[1])

    def test_jobs_your_filters_hide_are_not_said_to_be_none(self):
        def steps(page):
            page.fill("#radar-search", "Far B")
            page.click(".outlook-row[data-state=IL]")
            return self.side(page)
        side = self.ahead(steps)
        self.assertIn("Your jobs here: 0", side)
        self.assertRegex(side, r"\d (?:more )?(?:is|are)n't on the map, by your search")
        self.assertNotIn("boards you watch", side)

    def test_every_state_is_reached_by_keyboard_and_outlined(self):
        def steps(page):
            page.locator(".outlook-row").first.focus()
            seen = []
            for _ in range(51):
                seen.append(page.evaluate("() => [document.activeElement.dataset.state, document.querySelector('.map-outline').getAttribute('d') === document.querySelector(`.map-state[data-state=${document.activeElement.dataset.state}]`).getAttribute('d')]"))
                page.keyboard.press("Tab")
            page.locator(".outlook-row[data-state=TX]").focus()
            page.keyboard.press("Enter")
            return seen, self.side(page)
        seen, side = self.ahead(steps)
        self.assertEqual((len({state for state, _ in seen}), all(lit for _, lit in seen)), (51, True))
        self.assertIn("Texas", side)

    def test_it_fits_a_phone(self):
        def steps(page):
            page.click(".outlook-row[data-state=IL]")
            support.settled(page)
            return page.evaluate("""() => [document.documentElement.scrollWidth, innerWidth,
              document.querySelector('.map-back').getBoundingClientRect().top, document.querySelector('.topbar').getBoundingClientRect().bottom]"""), self.side(page)
        (wide, room, back, bar), side = self.ahead(steps, width=390, height=844)
        self.assertLessEqual(wide, room)
        self.assertGreaterEqual(back, bar)
        self.assertIn("Illinois", side)

    def test_it_works_with_no_prospects_no_home_and_no_list_of_towns(self):
        self.conn.execute("DELETE FROM jobs")
        self.conn.commit()
        self.cfg["location"] = {}
        with mock.patch("pyrite.mapped.about", return_value={"measured": False, "home": None, "radius": None, "cities": [], "towns": []}):
            shades = self.look(lambda page: (page.click("#radar-views button:text-is('Outlook')"), page.wait_for_selector(".map-state.shaded"), page.evaluate(SHADES))[2], picture=False)
        self.assertEqual(shades["WI"], "s5")


class Pays(Outlook):
    """Pay is shaded by what it's worth where you live, and a state opens onto its metro areas, since cities differ."""

    def paying(self, steps, **size):
        return self.ahead(lambda page: (page.click("#radar-map button:text-is('Pay')"), steps(page))[1], **size)

    def test_states_are_shaded_by_what_the_pay_is_worth_at_home(self):
        def steps(page):
            counts = page.evaluate("() => Object.fromEntries([...document.querySelectorAll('.outlook-row')].map((row) => [row.dataset.state, row.querySelector('.count').textContent]))")
            return page.evaluate(SHADES), page.evaluate(BANDS), counts, page.locator(".outlook-legend").inner_text(), page.locator(".outlook-from").inner_text()
        shades, bands, counts, legend, sources = self.paying(steps)
        self.assertEqual([shades[state] for state in ("TX", "WI", "CA", "AK")], ["s5", "s3", "s1", "s0"])
        self.assertEqual((bands["5Worth much more than at home"], bands["No figure to go by"]), (["TX"], ["AK"]))
        self.assertEqual((counts["TX"], counts["AK"]), ("$112,000", ""))
        self.assertIn("What the pay is worth in Madison, WI, against $90,000 there", legend)
        self.assertIn("Labor Department's wage files for July 2026 to June 2027", sources)

    def test_states_of_one_band_go_by_what_the_pay_is_worth_not_by_the_pay(self):
        states = self.paid["works"][INDUSTRIAL]["states"]
        states["NY"] |= {"pay": 130_000, "worth": 86_000, "change": -4}
        states["KS"] |= {"pay": 88_000, "worth": 93_000, "change": 3}
        same = self.paying(lambda page: page.evaluate(BANDS))["3Worth about the same as at home"]
        self.assertEqual((same[0], same[-1]), ("KS", "NY"))

    def test_the_best_large_metro_areas_come_first_and_open_their_state(self):
        def steps(page):
            best = [" ".join(row.split()) for row in page.locator(".outlook-best").all_inner_texts()]
            page.click(".outlook-best >> nth=0")
            return best, self.side(page)
        best, side = self.paying(steps)
        # Abilene's is worth the most, and rests on few jobs. El Paso's is the state's. Portland's is by where most of it lives.
        self.assertEqual(best, ["5 San Diego-Chula Vista-Carlsbad, CA $110,000", "5 Dallas-Fort Worth-Arlington, TX $105,000", "4 Portland-Vancouver-Hillsboro, OR-WA $102,000",
                                "3 Madison, WI $90,000"])
        self.assertIn("All states California Pay: averages $150,000", side)

    def test_a_state_lists_its_metro_areas_and_says_where_a_figure_is_from(self):
        def steps(page):
            page.click(".outlook-row[data-state=TX]")
            few = page.locator(".outlook-metros > li").count(), self.side(page)
            page.click("#outlook-whole")
            every = page.locator(".outlook-metros > li").count(), page.evaluate("() => document.activeElement.className")
            page.click(".map-back")
            page.click(".outlook-row[data-state=CA]")
            return few, every, page.locator("#outlook-whole").count()
        (few, side), every, again = self.paying(steps)
        self.assertEqual((few, every, again), (6, (9, "outlook-metros"), 0))
        self.assertIn("Dallas-Fort Worth-Arlington, TX Averages $111,000, worth $105,000 where you live. You'd need about $124,000 to live as well as on your own pay. 5 Abilene, TX", side)
        self.assertEqual(side.count("Its pay is the state's figure, as there's none for the area."), 1)
        self.assertIn("Town 0, TX Averages $95,000, worth $96,000 where you live. You'd need about $124,000 to live as well as on your own pay. Its pay is counted with the areas next to it.", side)

    def test_show_all_is_for_one_state_and_a_metro_pressed_for_is_marked_in_its_own(self):
        def steps(page):
            page.click(".outlook-row[data-state=TX]")
            page.click("#outlook-whole")
            page.click(".map-back")
            page.click(".outlook-row[data-state=TX]")
            again = page.locator(".outlook-metros > li").count(), page.locator(".outlook-metros .picked").count()
            page.click(".map-back")
            page.click(".outlook-best >> nth=1")
            first = page.locator(".outlook-metros .picked").get_attribute("data-metro")
            # Past the first few, the rest are opened to show it.
            page.evaluate("() => outlookGo('TX', '21340')")
            support.settled(page)
            return again, first, page.evaluate("""() => { const box = document.querySelector('.map-side').getBoundingClientRect(), one = document.querySelector('.outlook-metros .picked').getBoundingClientRect();
              return [document.querySelector('.outlook-metros .picked').dataset.metro, one.top >= box.top - 1 && one.bottom <= box.bottom + 1]; }""")
        self.assertEqual(self.paying(steps), ((6, 0), "19100", ["21340", True]))

    def test_an_area_over_two_states_says_whose_taxes_and_one_left_out_is_named(self):
        def steps(page):
            page.click(".outlook-row[data-state=WA]")
            side = self.side(page)
            page.click(".map-back")
            page.click(".outlook-row[data-state=CT]")
            return side, self.side(page)
        washington, connecticut = self.paying(steps)
        self.assertIn("With the taxes on this side of the state line, where 22% of its people live.", washington)
        self.assertIn("Left out: Bridgeport-Stamford-Danbury, CT, as the price levels don't cover it.", connecticut)

    def test_borrowed_and_topped_figures_say_so(self):
        work = self.paid["works"][INDUSTRIAL]
        work["states"]["TX"] |= {"borrowed": True, "without": ["Abilene, TX"]}
        work["metros"]["TX"][0]["top"] = True
        for key in ("band", "worth", "change"):
            del work["metros"]["TX"][1][key]
        work["metros"]["TX"][1] |= {"top": True, "pay": 239_200}
        work["home_level"] = 2
        side, under = self.paying(lambda page: ((page.click(".outlook-row[data-state=TX]"), self.side(page))[1],
                                                        page.locator(".outlook-from").inner_text()))
        self.assertIn("It leaves out Abilene, TX, where the wage files say only that it's $239,200 or more.", side)
        self.assertIn("Abilene, TX Averages at least $239,200. The wage files give no more than that, so it isn't ranked.", side)
        self.assertNotIn("$NaN", side)
        self.assertIn("Most of that rests on figures for wider areas", side)
        self.assertIn("Averages at least $111,000, worth $105,000 or more where you live.", side)
        self.assertIn("There's no figure for your own metro area alone", under)

    def test_with_a_whole_state_for_home_it_says_what_the_others_are_set_against(self):
        self.paid |= {"home": "Wisconsin", "whole_state": True, "missed": "The price levels have no metro area called 'Madson, WI', so Wisconsin's average prices stand for home."}
        self.paid["works"][INDUSTRIAL]["home"] = 88_000

        def steps(page):
            legend, under = page.locator(".outlook-legend").inner_text(), page.locator(".outlook-from").inner_text()
            page.click(".outlook-row[data-state=WI]")
            home = self.side(page)
            page.click(".map-back")
            page.click(".outlook-row[data-state=TX]")
            return legend, under, home, self.side(page)
        legend, under, home, texas = self.paying(steps)
        self.assertIn("What the pay is worth at Wisconsin's average prices, against $88,000 there", legend)
        self.assertIn("'Madson, WI'", under)
        self.assertIn("averages $95,000 in its metro areas, and $88,000 at the state's average prices, which is what the others are set against.", home)
        self.assertNotIn("where you live", home.split("Its metro areas")[0])
        self.assertIn("Your own state's comes to $88,000.", texas)

    def test_whose_taxes_it_goes_by_and_where_the_shades_change(self):
        def steps(page):
            page.wait_for_selector(".outlook-from")
            said = page.locator(".outlook-from").inner_text(), page.get_attribute(".map-picture", "aria-label")
            page.click(".outlook-from button:text-is('Change that under Relocation')")
            return *said, page.evaluate("() => location.hash")
        under, label, at = self.paying(steps)
        self.assertIn("after taxes and prices, for a single person who rents.", under)
        self.assertIn("About the same is within 5% of home.", under)
        self.assertIn("by what this work's pay there is worth where you live", label)
        self.assertEqual(at, "#settings/relocation")

    def test_your_own_metro_is_marked_and_not_set_against_itself(self):
        side = self.paying(lambda page: (page.click(".outlook-row[data-state=WI]"), self.side(page))[1])
        self.assertIn("Madison, WI (home) Averages $90,000. Your jobs here", side)

    def test_with_no_current_pay_it_links_to_where_it_goes(self):
        self.paid["mine"] = False
        for some in self.paid["works"][INDUSTRIAL]["metros"].values():
            for one in some:
                one.pop("matches", None)

        def steps(page):
            page.click(".outlook-row[data-state=TX]")
            side = self.side(page)
            page.click(".map-side button:text-is('Open Relocation')")
            return side, page.evaluate("() => location.hash")
        side, at = self.paying(steps)
        self.assertNotIn("You'd need", side)
        self.assertIn("Set your current or last pay to see what you'd need in each to live as well.", side)
        self.assertEqual(at, "#settings/relocation")

    def test_with_no_home_it_says_what_to_set_and_the_other_two_still_shade(self):
        self.paid = {"works": {}, "source": None, "failed": "", "home": None, "state": None, "needs": "Set the metro area or state you live in.", "tab": "profile/where"}

        def steps(page):
            none = page.locator(".map-state.shaded").count(), self.side(page)
            page.click("#radar-map button:text-is('Now')")
            shade = page.evaluate(SHADES)["WI"]
            page.click("#radar-map button:text-is('Pay')")
            page.click(".outlook-row[data-state=TX]") if page.locator(".outlook-row").count() else None
            page.click(".map-side button:text-is(\"Open Where you'll work\")")
            return none, shade, page.evaluate("() => location.hash")
        self.assertEqual(self.paying(steps), ((0, "Set the metro area or state you live in. Open Where you'll work"), "s5", "#profile/where"))

    def test_pay_that_couldnt_be_had_is_said_and_leaves_the_rest(self):
        self.paid = {"works": {}, "source": None, "failed": "wages.example answered 503.", "home": "Madison, WI", "state": "WI", "mine": True}

        def steps(page):
            page.click("#radar-map button:text-is('Pay')")
            said = self.side(page), page.locator(".outlook-from").inner_text()
            page.click("#radar-map button:text-is('Now')")
            page.click(".outlook-row[data-state=IL]")
            return *said, self.side(page)
        side, under, illinois = self.ahead(steps)
        self.assertIn("There are no figures to shade by.", side)
        self.assertIn("Couldn't get what the work pays, or the prices to scale it by. wages.example answered 503.", under)
        self.assertIn("Now: more common", illinois)
        self.assertNotIn("Pay:", illinois)

    def test_an_occupation_with_no_pay_figures_says_so(self):
        self.paid["works"][INDUSTRIAL] = {"home": None, "none": wages.NONE_ANYWHERE, "states": {state: {"none": wages.NO_FIGURE} for state in score.US_STATES}, "metros": {}}
        bands, side, legend = self.paying(lambda page: (page.evaluate(BANDS), self.side(page), page.locator(".outlook-legend").inner_text()))
        self.assertEqual((bands, side), ({}, wages.NONE_ANYWHERE))
        self.assertNotIn("goes furthest", side)
        self.assertNotIn("$", legend)

    def test_it_fits_a_phone(self):
        def steps(page):
            page.click(".outlook-row[data-state=TX]")
            support.settled(page)
            return page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        self.assertLessEqual(self.paying(steps, width=390, height=844), 0)


class Found(Outlook):
    """It's a press from Prospects, by name from Go to, and as it was left."""

    def test_go_to_finds_it_by_what_it_is(self):
        def steps(page):
            found = []
            for words in ("heat map", "outlook", "best", "relocate"):
                page.keyboard.press("Control+k")
                page.fill("#palette-input", words)
                found.append("Where your prospects are best" in page.locator("#palette-list").inner_text())
                page.keyboard.press("Escape")
            page.click("#radar-views button:text-is('List')")
            page.keyboard.press("Control+k")
            page.fill("#palette-input", "heat map")
            page.keyboard.press("Enter")
            page.wait_for_selector(".map-state.shaded")
            return found, page.get_attribute("#radar-views button:text-is('Outlook')", "aria-pressed")
        self.assertEqual(self.ahead(steps), ([True] * 4, "true"))

    def test_a_reload_keeps_it_and_what_its_shaded_by(self):
        def steps(page):
            page.click("#radar-map button:text-is('Pay')")
            page.reload()
            page.wait_for_selector(".map-state.shaded")
            return page.get_attribute("#radar-map button:text-is('Pay')", "aria-pressed"), page.locator(".outlook-best").count() > 0
        self.assertEqual(self.ahead(steps), ("true", True))

    def test_coming_back_to_it_asks_anew(self):
        def steps(page):
            page.click("#radar-map button:text-is('Pay')")
            page.click("#radar-views button:text-is('List')")
            self.paid["works"][INDUSTRIAL]["home"] = 77_000
            page.click("#radar-views button:text-is('Outlook')")
            page.wait_for_function("() => document.querySelector('.outlook-legend').textContent.includes('$77,000')")
        self.ahead(steps)


class Two(Outlook):
    WORK = (INDUSTRIAL, SOFTWARE)

    def test_one_occupation_at_a_time_and_the_one_on_show_is_remembered(self):
        def steps(page):
            page.select_option("#outlook-work", label="Software Developers")
            first = page.evaluate(SHADES)["WI"]
            page.reload()
            page.click("#radar-views button:text-is('Outlook')")
            page.wait_for_selector(".map-state.shaded")
            return first, page.evaluate(SHADES)["WI"], page.locator("#outlook-work").input_value()
        self.assertEqual(self.ahead(steps), ("s1", "s1", SOFTWARE))


class Asked(Outlook):
    WORK = ()

    def setUp(self):
        super().setUp()
        patch = self.saving()
        patch.start()
        self.addCleanup(patch.stop)

    def test_nothing_is_shaded_until_you_say_what_your_work_is(self):
        def steps(page):
            before = page.locator(".map-state.shaded").count(), page.locator(".outlook-legend").count(), self.side(page)
            page.fill("#outlook-search", "indus")
            page.click("#outlook-found button:text-is('Industrial Engineers')")
            page.wait_for_selector(".map-state.shaded")
            return before, page.evaluate(SHADES)["WI"], page.evaluate("() => document.activeElement.id")
        (shaded, legend, side), after, focus = self.ahead(steps)
        self.assertEqual((shaded, legend), (0, 0))
        self.assertIn("Which of these is your work?", side)
        self.assertEqual((after, focus, self.cfg["market"]["occupations"]), ("s5", "outlook-change", [INDUSTRIAL]))

    def test_a_search_that_finds_nothing_says_so(self):
        def steps(page):
            page.fill("#outlook-search", "zzz")
            page.wait_for_selector("#outlook-found p")
            return self.side(page)
        self.assertIn("No occupation is close to that", self.ahead(steps))

    def test_a_dot_opens_its_town_before_any_work_is_picked(self):
        def steps(page):
            page.evaluate("() => document.querySelector('.map-dot').dispatchEvent(new MouseEvent('click', { bubbles: true }))")
            opened = page.locator(".map-side .map-jobs > li").count()
            page.click(".map-back")
            return opened, self.side(page)
        opened, side = self.ahead(steps)
        self.assertGreater(opened, 0)
        self.assertIn("Which of these is your work?", side)

    def test_two_picked_in_quick_succession_are_both_kept(self):
        def steps(page):
            page.evaluate("([a, b]) => { outlookKeep({ add: a }); outlookKeep({ add: b }); }", [INDUSTRIAL, SOFTWARE])
            page.wait_for_function("() => document.querySelectorAll('#outlook-work option').length === 2")
            return page.locator("#outlook-work").input_value()
        self.assertEqual(self.ahead(steps), SOFTWARE)
        self.assertEqual(self.cfg["market"]["occupations"], [INDUSTRIAL, SOFTWARE])

    def test_with_no_list_of_occupations_it_says_so_and_not_that_none_fits(self):
        self.clear()
        with mock.patch.object(publicfile, "download", side_effect=publicfile.Unavailable("projections.example answered 503.")):
            side, under, boxes = self.ahead(lambda page: (self.side(page), page.locator(".outlook-from").inner_text(), page.locator("#outlook-search").count()))
        self.assertIn("isn't here yet", side)
        self.assertNotIn("your roles", side)
        self.assertIn("projections.example answered 503.", under)
        self.assertEqual(boxes, 0)

    def test_a_refused_pick_is_said_and_changes_nothing(self):
        with mock.patch.object(demand, "save", side_effect=ValueError("This is the demo.")):
            def steps(page):
                page.fill("#outlook-search", "nurs")
                page.click("#outlook-found button")
                page.wait_for_selector("#toast:not([hidden])")
                return page.locator("#toast").inner_text(), self.side(page)
            toast, side = self.ahead(steps)
        self.assertIn("This is the demo.", toast)
        self.assertIn("Which of these is your work?", side)


class Changed(Outlook):
    def test_your_work_can_be_added_to_and_taken_off(self):
        def steps(page):
            page.click("#outlook-change")
            page.fill("#outlook-search", "software")
            page.click("#outlook-found button")
            page.wait_for_selector("#outlook-work")
            on = page.locator("#outlook-work").input_value()
            page.click("#outlook-change")
            page.click("[aria-label='Remove Industrial Engineers']")
            page.wait_for_selector("#outlook-work", state="detached")
            still = page.locator("#outlook-search").count()  # The panel stays open, to add another.
            page.click(".outlook-ask .map-back")
            return on, still, page.locator(".outlook-work > span").inner_text()
        with self.saving():
            self.assertEqual(self.ahead(steps), (SOFTWARE, 1, "Software Developers"))
        self.assertEqual(self.cfg["market"]["occupations"], [SOFTWARE])

    def test_what_another_tab_did_stays_and_shows_when_the_view_is_opened_again(self):
        def steps(page):
            self.cfg["market"]["occupations"].append("29-1141")  # In another tab.
            page.click("#outlook-change")
            page.fill("#outlook-search", "software")
            page.click("#outlook-found button")
            page.wait_for_selector("#outlook-work")
            three = page.locator("#outlook-work option").count()
            self.cfg["market"]["occupations"] = [INDUSTRIAL]
            page.click("#radar-views button:text-is('Map')")
            page.click("#radar-views button:text-is('Outlook')")
            page.wait_for_selector("#outlook-work", state="detached")
            return three
        with self.saving():
            self.assertEqual(self.ahead(steps), 3)

    def test_an_answer_from_before_a_change_is_let_go_of(self):
        def steps(page):
            # The first load answers last, with what was so before.
            return page.evaluate("""async () => {
              const real = api;
              const waiting = [];
              api = (path, body) => (path === "/api/demand" ? new Promise((done) => { waiting.push(done); }) : real(path, body));
              const first = loadOutlook();
              const second = loadOutlook();
              waiting[1]({ ...outlook, occupations: outlook.occupations.map((one) => ({ ...one, title: "New" })) });
              await second;
              waiting[0]({ ...outlook, occupations: outlook.occupations.map((one) => ({ ...one, title: "Old" })) });
              await first;
              return outlookWork().title;
            }""")
        self.assertEqual(self.ahead(steps), "New")

    def test_no_more_than_three_are_offered_to_be_added(self):
        self.cfg["market"]["occupations"] = [INDUSTRIAL, SOFTWARE, "29-1141"]
        side, boxes = self.ahead(lambda page: (page.click("#outlook-change"), (self.side(page), page.locator("#outlook-search").count()))[1])
        self.assertIn("That's the most the map keeps", side)
        self.assertEqual(boxes, 0)

    def test_an_occupation_off_the_list_is_named(self):
        self.cfg["market"]["occupations"] = ["99-9999", INDUSTRIAL]
        self.assertIn("99-9999 in your settings isn't on the list of occupations any more", self.ahead(lambda page: page.locator(".outlook-from").inner_text()))

    def test_outside_the_us_it_says_what_it_covers(self):
        self.cfg["market"]["country"] = "Canada"

        def steps(page):
            page.click("#radar-views button:text-is('Outlook')")
            page.wait_for_function("() => document.querySelector('.map-none').innerText.includes('United States only')")
            return page.locator(".map-state").count()
        self.assertEqual(self.look(steps), 0)


class Failing(Outlook):
    def setUp(self):
        super().setUp()
        demand.WORK.path().unlink()

    def test_no_figures_is_said_with_a_way_to_try_again(self):
        with mock.patch.object(demand, "_projections", side_effect=[publicfile.Unavailable("projections.example answered 503."), figures()]):
            def steps(page):
                said = page.locator(".outlook-from").inner_text(), page.locator(".map-state.shaded").count(), self.side(page)
                page.click("#outlook-again")
                page.wait_for_selector(".map-state.shaded")
                return said, page.evaluate(SHADES)["WI"], page.locator(".outlook-from .alert").count()
            (sources, shaded, side), after, alerts = self.ahead(steps)
        self.assertIn("Couldn't get the states' figures. projections.example answered 503.", sources)
        self.assertEqual((shaded, side), (0, "There are no figures to shade by. The line under the map says why."))
        self.assertEqual((after, alerts), ("s5", 0))

    def test_a_state_with_no_figures_still_shows_your_jobs(self):
        with mock.patch.object(demand, "_projections", side_effect=publicfile.Unavailable("projections.example answered 503.")):
            def steps(page):
                page.evaluate("() => outlookGo('IL')")
                return self.side(page)
            self.assertIn("Your jobs here: 2", self.ahead(steps))

    def test_a_try_again_that_fails_says_so_and_leaves_what_was_there(self):
        with mock.patch.object(demand, "_projections", side_effect=publicfile.Unavailable("projections.example answered 503.")):
            def steps(page):
                with mock.patch.object(demand, "view", side_effect=ValueError("It broke.")):
                    page.click("#outlook-again")
                    page.wait_for_selector("#toast:not([hidden])")
                return page.locator("#toast").inner_text(), page.locator(".outlook-from").inner_text(), page.is_enabled("#outlook-again")
            toast, said, on = self.ahead(steps)
        self.assertIn("It broke.", toast)
        self.assertIn("answered 503", said)
        self.assertTrue(on)


class Roles(support.Base):
    def test_occupations_are_offered_from_your_roles_then_your_jobs_in_hand(self):
        cfg = {"track": [{"name": "Data", "titles": ["data engineer"]}, {"name": "Broken", "titles": 5}, "x"]}
        self.add(status="applied", title="Controls Engineer")
        self.add(status="new", source_id="n", title="Never Asked For")
        with mock.patch.object(server.myroles, "read", return_value=[{"name": "Leading", "titles": ["engineering manager"], "lead": [], "also": [], "extra": []}]):
            said = server._your_roles(self.conn, cfg)
        self.assertEqual(said, ["engineering manager", "Leading", "data engineer", "Data", "Broken", "Controls Engineer"])


if __name__ == "__main__":
    import unittest
    unittest.main()
