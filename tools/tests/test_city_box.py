"""The Cities box under Settings: what it offers, and what it says a name would match. Without its state a city could be
any of that name, so its suburbs don't count and its onsite jobs outside your area aren't kept."""
import json
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

import test_announce
from pyrite import score, settings
from test_job_panel import node

PLACES = ["Madison, WI", "Madison, Wisconsin, United States", "US-WI-Madison", "Toronto, ON", "Austin, Texas (Hybrid)", "Remote - US",
          "Rockford", "US, Madison"]


def page(expression, places=PLACES):
    jobs = [{"status": "new", "location": place, "promoted": []} for place in places]
    names = ["knownPlaces", "cityParts", "cityNamed", "cityFeedback", "onRadar", "plural", "escapeRegExp"]
    page_has = f"globalThis.state = {json.dumps({'jobs': jobs})}; globalThis.settings = {json.dumps({'states': score.US_STATES})};"
    return node(names, f"(() => {{ {page_has} return {expression}; }})()")


class CityBox(unittest.TestCase):
    def test_the_page_is_given_the_states(self):
        self.assertEqual(settings.view()["states"]["WI"], "Wisconsin")

    def test_a_city_is_offered_with_its_state(self):
        self.assertEqual(page("knownPlaces().map(([place]) => cityNamed(place))"),
                         ["Madison, WI", "Madison, WI", "Madison, WI", "Toronto", "Austin, TX", "Rockford", "Madison"])
        for place, city in (("US, WI, Madison", "Madison, WI"), ("United States, Wisconsin, Madison", "Madison, WI"),
                            ("Madison, WI 53703", "Madison, WI"), ("New York, NY", "New York, NY"), ("New York, New York", "New York, NY"),
                            ("Washington, DC", "Washington, DC"), ("Wisconsin", "Wisconsin")):
            with self.subTest(place):
                self.assertEqual(page(f"cityNamed({json.dumps(place)})"), city)

    def test_a_name_with_its_state_counts_every_way_a_board_writes_it(self):
        said = page('cityFeedback("Madison, WI", "", 10)')
        self.assertIn("Adds 10 to 3 prospects", said)
        self.assertIn("towns around it", said)
        self.assertIn("Adds 10 to 3 prospects", page('cityFeedback("madison, wisconsin", "", 10)'))
        self.assertIn("No posting names", page('cityFeedback("Madison, AL", "", 10)'))

    def test_a_name_alone_says_to_add_its_state(self):
        for name in ("Madison", "Nowhere"):
            self.assertIn("Add its state", page(f'cityFeedback("{name}", "", 10)'), name)
        self.assertNotIn("Add its state", page('cityFeedback("Madison", "madison,? wi", 10)'))
        self.assertEqual(page('cityFeedback("", "", 10)'), "")


class Saving(test_announce.InTheBrowser):
    """A city you typed is never taken for saved when it isn't."""

    CITY = "#settings-form [aria-label='City name']"
    PANEL = "#settings-form .panel:has(h2:text-is('Cities'))"

    def on_cities(self, look, **size):
        """Runs `look` on Cities and industries with no city saved, and a save that answers when it's told to."""
        def ready(page):
            held, sent = [], []

            def answer(route):
                if route.request.method != "POST":
                    found = route.fetch().json()
                    route.fulfill(json={**found, "promote": {**(found["promote"] or {}), "cities": []}})
                    return
                sent.append(route.request.post_data_json)
                held.append(route)
            page.route("**/api/settings", answer)
            view = settings.view()

            def finish():
                for _ in range(100):
                    if held:
                        break
                    page.wait_for_timeout(20)
                held.pop().fulfill(json={**view, "promote": sent[-1]["promote"]})
            page.evaluate("() => showTab('settings/ranking')")
            page.wait_for_selector(f"{self.PANEL} button:text('Add a city')")
            page.finish, page.sent = finish, sent
            return look(page)
        return self.browse(ready, "", **size)

    def status(self, page):
        return page.locator(f"{self.PANEL} .part-status").inner_text()

    def test_nothing_lies_over_what_you_click(self):
        def look(page):
            page.locator(f"{self.PANEL} button", has_text="Add a city").click(timeout=3000)
            return page.evaluate("""(panel) => [...document.querySelectorAll('#settings-form .settings-section:not([hidden]) input, #settings-form .settings-section:not([hidden]) button')]
                .filter((el) => el.checkVisibility() && !el.disabled).filter((el) => {
                  el.scrollIntoView({ block: "center" });
                  const box = el.getBoundingClientRect();
                  const top = document.elementFromPoint(box.left + Math.min(10, box.width / 2), box.top + box.height / 2);
                  return top && !el.contains(top) && !top.contains(el);
                }).map((el) => el.getAttribute("aria-label") || el.textContent || el.type)""")
        for width in (1280, 400):
            with self.subTest(width):
                self.assertEqual(self.on_cities(look, width=width), [])

    def test_on_a_phone_what_a_city_matches_and_remove_are_in_reach(self):
        def look(page):
            page.locator(f"{self.PANEL} button", has_text="Add a city").click()
            page.keyboard.type("Rockford, IL")
            page.wait_for_function("() => document.querySelector('.city-seen').textContent")
            return page.evaluate("""(panel) => { const box = document.querySelector('.city-seen').closest('.table-wrap');
                const inside = (el) => { const at = el.getBoundingClientRect(); return at.width > 0 && at.left >= 0 && at.right <= innerWidth; };
                return [box.scrollWidth - box.clientWidth, inside(box.querySelector('.city-seen')), inside(box.querySelector("[aria-label='Remove this city']")),
                  document.documentElement.scrollWidth - innerWidth]; }""")
        for width in (390, 400, 640):
            with self.subTest(width):
                self.assertEqual(self.on_cities(look, width=width), [0, True, True, 0])

    def test_a_city_says_it_is_not_saved_until_it_is_and_enter_saves_it(self):
        def look(page):
            page.locator(f"{self.PANEL} button", has_text="Add a city").click()
            page.keyboard.type("Rockford, IL")
            typed = page.locator(".city-seen").inner_text()
            page.evaluate("() => showTab('todo')")
            marked = page.locator("#count-settings").inner_text()
            page.evaluate("() => showTab('settings/ranking')")
            page.locator(self.CITY).press("Enter")
            page.finish()
            page.wait_for_function("() => !document.querySelector('.city-seen').textContent.startsWith('Not saved')")
            return typed, marked, page.sent[-1]["promote"]["cities"][0]["name"], page.locator(".city-seen").inner_text(), self.status(page)
        typed, marked, sent, saved, status = self.on_cities(look)
        self.assertTrue(typed.startswith("Not saved yet."), typed)
        self.assertEqual((marked.lower(), sent, status), ("unsaved", "Rockford, IL", "Saved"))
        self.assertNotIn("Not saved", saved)

    def test_what_is_typed_while_a_save_is_out_stays_unsaved(self):
        def look(page):
            add = page.locator(f"{self.PANEL} button", has_text="Add a city")
            add.click()
            page.keyboard.type("Rockford, IL")
            page.locator(f"{self.PANEL} button", has_text="Save").click()
            add.click()
            page.keyboard.type("Madison, WI")
            page.finish()
            page.wait_for_function("() => /Saved/.test(document.querySelector('.settings-section:not([hidden]) .city-seen').closest('.panel').querySelector('.part-status').textContent)")
            return self.status(page), page.locator(f"{self.PANEL} button", has_text="Save").is_enabled(), page.locator("#count-settings").inner_text().lower()
        self.assertEqual(self.on_cities(look), ("Saved, but not what you changed since", True, "unsaved"))

    def test_an_edit_begun_while_settings_loads_is_kept(self):
        def look(page):
            page.locator(f"{self.PANEL} button", has_text="Add a city").click()
            page.evaluate("""() => { const was = window.fetch;
              window.fetch = async (...args) => { const answer = await was(...args); if (String(args[0]).endsWith("/api/settings")) await new Promise((go) => setTimeout(go, 400)); return answer; };
              loadSettings(); }""")
            page.locator(self.CITY).fill("Rockford, IL")
            page.wait_for_timeout(900)
            return page.locator(self.CITY).input_value()
        self.assertEqual(self.on_cities(look), "Rockford, IL")

    def test_points_with_no_city_are_refused_rather_than_dropped(self):
        def look(page):
            page.locator(f"{self.PANEL} button", has_text="Add a city").click()
            page.locator(f"{self.PANEL} [aria-label='Points']").fill("5")
            page.locator(f"{self.PANEL} button", has_text="Save").click()
            page.finish()
            return page.sent[-1]["promote"]["cities"]
        cities = self.on_cities(look)
        self.assertEqual(len(cities), 1)
        with self.assertRaisesRegex(ValueError, "City"):
            settings.validate({"city_points": 1, "industry_points": 1, "mentions_needed": 1, "cities": cities, "industry": []})


class Limit(test_announce.InTheBrowser):
    def test_the_least_for_a_move_can_be_emptied_again(self):
        def look(page):
            sent = []
            page.on("request", lambda request: sent.append(request.post_data_json) if "draft" in request.url else None)
            page.evaluate("() => showTab('profile/roles')")
            box = page.locator('[aria-label^="The least for a job you"]')
            box.wait_for(state="attached")
            page.evaluate("() => document.querySelectorAll('#view-profile details').forEach((d) => { d.open = true; })")
            for value in ("60", ""):
                sent.clear()
                box.fill(value)
                for _ in range(100):
                    if sent:
                        break
                    page.wait_for_timeout(50)
                found.append(sent[-1]["edits"]["relocate_min_score"])
        found = []
        self.browse(look, "")
        self.assertEqual(found, [60, None])


if __name__ == "__main__":
    unittest.main()
