"""Prospects on a map: every job is on the picture or said not to be and why, it asks nothing of anyone else, and a
keyboard gets everywhere on it that a mouse does."""
import copy
import unittest
from unittest import mock

import support
from support import CFG  # Imported first, for the throwaway workspace.

import test_announce
from pyrite import moving, nearby

HOME = {**CFG, "location": {**CFG.get("location", {}), "home": "Madison, WI", "radius_miles": 25, "places": ["Rockford, IL"], "accept_remote": True}}
# Company, place, group and status. The last three are in no town on the tests' list, remote, and unclear.
JOBS = (("Near A", "Middleton, WI", "local", "new"), ("Near B", "Chicago, IL | Middleton, WI", "local", "new"), ("Near C", "Rockford, IL", "local", "new"),
        ("Far A", "New York, NY | Chicago, IL", "elsewhere", "new"), ("Far B", "Boise, ID", "elsewhere", "new"), ("Lost", "Nowhere Atall, KS", "elsewhere", "new"),
        ("Away", "Remote - US, Madison, WI", "remote", "new"), ("Unsaid", "", "unknown", "new"), ("Held", "St. Louis, MO", "elsewhere", "shortlisted"))

TOWNS = "() => Object.fromEntries([...document.querySelectorAll('.map-town-row')].map((row) => [row.dataset.town, Number(row.querySelector('.count').innerText)]))"
DOTS = """() => [...document.querySelectorAll('.map-dot')].map((dot) => [dot.querySelector('title').textContent, dot.classList.contains('near') ? 'near' : 'far'])"""
LISTED = "() => [...document.querySelectorAll('.map-side .map-jobs > li')].map((row) => row.querySelector('.muted').innerText.split(' · ')[0])"
REST = "() => (document.querySelector('.map-rest summary') || { innerText: '' }).innerText.trim()"
ON = "() => ({ text: (document.activeElement.getAttribute('aria-label') || document.activeElement.innerText || '').trim(), tag: document.activeElement.tagName })"


class Mapped(test_announce.InTheBrowser):
    JOBS = JOBS
    CONFIG = HOME

    def setUp(self):
        super().setUp()
        self.cfg = copy.deepcopy(self.CONFIG)
        patch = mock.patch.object(moving, "worth_moving", return_value=None)  # Close matches alone would be on it at first.
        patch.start()
        self.addCleanup(patch.stop)
        for n, (company, location, kind, status) in enumerate(self.JOBS):
            self.add(status=status, source_id=f"m{n}", company=company, title=f"Firmware Engineer {n}", description="Firmware for drives.",
                     location=location, location_kind=kind, score=90 - n, comp="$150,000 - $170,000")
        self.conn.commit()

    def look(self, steps, width: int = 1366, height: int = 768, picture: bool = True):
        def look(page):
            page.set_default_timeout(8000)
            page.click("#radar-views button:text-is('Map')")
            page.wait_for_selector("#radar-map .map-picture" if picture else "#radar-map > *")
            return steps(page)
        return self.browse(look, "#radar", width=width, height=height)

    @staticmethod
    def group(page, name: str) -> None:
        page.click(f"#radar-groups button:has-text('{name}')")


class NotClose(Mapped):
    def setUp(self):
        super().setUp()
        far = {"close": False, "why": [], "against": [{"label": "Asks for less of what you listed", "detail": ""}], "employer": {"says": "silent", "quote": ""}}
        patch = mock.patch.object(moving, "worth_moving", side_effect=lambda job, *_: far if job["company"] == "Far B" else {**far, "close": True, "against": []} if job["location_kind"] == "elsewhere" else None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_what_close_matches_keeps_off_is_said_and_a_press_away(self):
        def steps(page):
            before = "Boise City, ID" in page.evaluate(TOWNS), page.locator(".map-close").inner_text()
            page.click(".map-close button")
            return *before, "Boise City, ID" in page.evaluate(TOWNS), page.locator(".map-close").count()
        self.assertEqual(self.look(steps), (False, "1 job you'd move for isn't a close match, so it isn't on the map. Show it", True, 0))


class Picture(Mapped):
    def test_every_job_is_on_it_or_counted_as_not_and_why(self):
        towns, dots, rest, table = self.look(lambda page: (page.evaluate(TOWNS), page.evaluate(DOTS), page.evaluate(REST), page.is_visible("#radar")))
        # One in your area is only where that's so. One you'd move for is at each of its towns.
        self.assertEqual(towns, {"Middleton, WI": 2, "Boise City, ID": 1, "Chicago, IL": 1, "New York, NY": 1, "Rockford, IL": 1})
        self.assertIn(["New York, NY: 1 job", "far"], dots)
        self.assertIn(["Boise City, ID: 1 job", "far"], dots)
        self.assertEqual(rest, "3 not on the map: 1 remote, 1 with no clear place, 1 in a town Pyrite couldn't find")
        self.assertFalse(table)

    def test_the_picture_is_one_image_that_says_what_is_on_it(self):
        def steps(page):
            image = page.get_by_role("img", name="A map of the United States")
            return image.count(), image.get_attribute("aria-label"), page.locator(".map-picture .map-state").count()
        count, says, states = self.look(steps)
        self.assertEqual((count, states), (1, 51))
        self.assertIn("5 jobs in 5 towns", says)
        self.assertIn("The list beside it has every town", says)

    def test_your_area_opens_close_in_with_its_miles_and_cities(self):
        def steps(page):
            self.group(page, "In your area")
            near = page.evaluate(DOTS), page.locator(".map-reach").count(), page.locator(".map-home").count(), page.locator(".map-name").all_text_contents()
            page.click("#radar-map button:text-is('Whole country')")
            wide = page.get_by_role("img", name="A map of the United States").count()
            self.group(page, "Would mean a move")
            return near, wide, page.get_attribute("#radar-map button:text-is('Whole country')", "aria-pressed"), page.evaluate(TOWNS)
        (dots, reaches, home, named), wide, pressed, far = self.look(steps)
        self.assertEqual(sorted(dots), [["Middleton, WI: 2 jobs", "near"], ["Rockford, IL: 1 job", "near"]])
        self.assertEqual((reaches, home, sorted(named), wide, pressed), (2, 1, ["Middleton", "Rockford"], 1, "true"))
        self.assertEqual(sorted(far), ["Boise City, ID", "Chicago, IL", "New York, NY"])

    def test_jobs_past_the_near_view_are_counted_and_listed(self):
        def steps(page):
            page.click("#radar-map button:text-is('Near home')")
            rest = page.evaluate(REST)
            page.click(".map-rest summary")
            return rest, page.locator(".map-rest li").count()
        rest, listed = self.look(steps)  # Chicago is near enough to be on it, so only Boise's job is off it.
        self.assertEqual(rest, "4 not on the map: 1 farther than this view, 1 remote, 1 with no clear place, 1 in a town Pyrite couldn't find")
        self.assertEqual(listed, 4)

    def test_the_jobs_off_it_stay_open_through_a_redraw_and_can_be_worked_through(self):
        def steps(page):
            page.click(".map-rest summary")
            page.locator(".map-rest [aria-label^='Pass Away']").focus()
            top = page.evaluate("scrollY")
            page.evaluate("renderRadar()")
            again = page.locator(".map-rest li").count(), page.evaluate("scrollY") == top, page.evaluate(ON)["text"]
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelectorAll('.map-rest li').length === 2")
            page.wait_for_function("() => document.activeElement.closest('.map-rest')")
            return again, page.evaluate(REST)
        again, rest = self.look(steps, height=500)
        self.assertEqual(again, (3, True, "Pass Away: Firmware Engineer 6"))
        self.assertTrue(rest.startswith("2 not on the map"), rest)

    def test_it_opens_on_the_whole_country_when_nothing_is_near_home(self):
        self.conn.execute("UPDATE jobs SET location = 'New York, NY' WHERE location_kind = 'local'")
        self.conn.commit()

        def steps(page):
            self.group(page, "In your area")
            return page.get_by_role("img", name="A map of the United States").count(), page.evaluate(TOWNS)
        self.assertEqual(self.look(steps), (1, {"New York, NY": 3}))

    def test_home_is_marked_and_named_and_a_dot_of_both_kinds_says_so(self):
        self.conn.execute("UPDATE jobs SET location = 'Madison, WI' WHERE company = 'Near A'")
        self.conn.execute("UPDATE jobs SET location = 'Verona, WI' WHERE company = 'Far B'")
        self.conn.commit()

        def steps(page):
            both = page.locator(".map-dot.both").count(), page.evaluate("getComputedStyle(document.querySelector('.map-dot.far .map-press')).stroke")
            self.group(page, "In your area")
            return *both, page.locator(".map-picture > :last-child").get_attribute("class"), page.locator(".map-name").all_text_contents(), page.inner_text(".map-key")
        both, press, last, named, key = self.look(steps)
        self.assertEqual((both, press, last), (1, "none", "map-home"))
        self.assertTrue(any(name.startswith("Madison") for name in named), named)
        self.assertIn("Within your miles", key)

    def test_the_filters_are_the_lists_own(self):
        def steps(page):
            page.fill("#radar-search", "Boise")
            return page.evaluate(TOWNS), page.evaluate(REST)
        self.assertEqual(self.look(steps), ({"Boise City, ID": 1}, ""))

    def test_it_asks_nobody_but_pyrite(self):
        def steps(page):
            asked = []
            page.on("request", lambda request: asked.append(request.url))
            self.group(page, "In your area")
            page.click(".map-dot")
            page.wait_for_selector(".map-back")
            page.reload()  # Which opens on the map again.
            page.wait_for_selector(".map-picture")
            here = page.evaluate("location.origin")
            return here, asked
        here, asked = self.look(steps)
        self.assertTrue(asked)
        self.assertEqual([url for url in asked if not url.startswith(here + "/")], [])

    def test_it_is_drawn_to_its_room_at_every_size(self):
        for width, height in ((1920, 1000), (1366, 768), (820, 900), (683, 384), (390, 844), (320, 568)):
            with self.subTest(width=width):
                page, frame, drawn, town, below = self.look(lambda page: page.evaluate("""() => { const box = (s) => document.querySelector(s).getBoundingClientRect();
                  return [document.documentElement.scrollWidth - innerWidth, box('.map-frame').width, box('.map-picture').width, box('.map-town-row').width, box('.map-side').top >= box('.map-frame').bottom]; }"""), width, height)
                self.assertLessEqual(page, 0)
                self.assertLessEqual(abs(frame - drawn), 3)
                self.assertGreater(town, 200)
                self.assertEqual(below, width <= 900)

    def test_it_is_drawn_again_when_its_room_changes(self):
        def steps(page):
            page.set_viewport_size({"width": 700, "height": 900})
            page.wait_for_function("() => Math.abs(document.querySelector('.map-frame').clientWidth - document.querySelector('.map-picture').getAttribute('width')) < 2")
            return page.evaluate("document.documentElement.scrollWidth - innerWidth")
        self.assertLessEqual(self.look(steps), 0)


class Beside(Mapped):
    def test_a_dot_lists_its_jobs_and_the_way_back(self):
        def steps(page):
            page.locator(".map-dot", has=page.locator("title", has_text="New York")).click()
            one = page.evaluate(LISTED), page.inner_text(".map-side h3")
            page.click(".map-back")
            return one, page.locator(".map-town-row").count()
        self.assertEqual(self.look(steps), ((["Far A"], "New York, NY"), 5))

    def test_the_keyboard_gets_to_a_job_and_back(self):
        def steps(page):
            page.focus(".map-town-row[data-town='Boise City, ID']")
            page.keyboard.press("Enter")
            back = page.evaluate(ON)["text"]
            page.keyboard.press("Enter")
            where = page.evaluate(ON)["text"]
            page.keyboard.press("Enter")
            page.keyboard.press("j")
            job = page.evaluate(ON)["text"]
            page.keyboard.press("Enter")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return back, where.split("\n")[0], job, page.inner_text("#drawer h2")
        back, where, job, opened = self.look(steps)
        self.assertEqual((back, where), ("All towns", "Boise City, ID"))
        self.assertEqual(job, "Firmware Engineer 4")
        self.assertIn("Firmware Engineer 4", opened)

    def test_pass_from_the_list_leaves_you_in_the_town(self):
        def steps(page):
            page.click(".map-town-row[data-town='Middleton, WI']")
            page.focus("[aria-label='Pass Near A: Firmware Engineer 0']")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelectorAll('.map-side .map-jobs > li').length === 1")
            support.settled(page)  # The page is drawn again once the server has answered, with focus put back just after.
            left, on = page.evaluate(LISTED), page.evaluate(ON)
            page.click(".map-side button:text-is('Pass')")
            page.wait_for_selector(".map-side :text('Nothing left here.')")
            page.click(".map-back")
            return left, on, page.evaluate(TOWNS)
        left, on, towns = self.look(steps)
        self.assertEqual(left, ["Near B"])
        self.assertNotEqual(on["tag"], "BODY")
        self.assertNotIn("Middleton, WI", towns)

    def test_a_redraw_for_a_new_width_leaves_focus_where_it_was(self):
        """The page's scrollbar going, as a list gets shorter, is enough for one."""
        def steps(page):
            page.click(".map-town-row[data-town='Middleton, WI']")
            page.focus("[aria-label='Pass Near B: Firmware Engineer 1']")
            page.evaluate("() => { document.querySelector('.map-picture').dataset.old = '1'; }")
            page.set_viewport_size({"width": 1340, "height": 768})
            page.wait_for_function("() => !document.querySelector('.map-picture').dataset.old")
            return page.evaluate(ON)["text"]
        self.assertEqual(self.look(steps), "Pass Near B: Firmware Engineer 1")

    def test_the_key_pressed_again_passes_the_next_job_and_no_other(self):
        """The list is drawn too, out of sight, so counting its buttons sent focus to a job further down (as did a list off the map)."""
        for n in range(5):
            self.add(status="new", source_id=f"more{n}", company=f"More {n}", title="Firmware Engineer", location="Middleton, WI", location_kind="local", score=50 - n)
        self.conn.commit()

        def steps(page):
            page.click(".map-town-row[data-town='Middleton, WI']")
            before = page.evaluate(LISTED)
            page.focus(f"[aria-label^='Pass {before[0]}']")
            page.keyboard.press("Enter")
            page.wait_for_function("(count) => document.querySelectorAll('.map-side .map-jobs > li').length < count", arg=len(before))
            page.wait_for_function("() => document.activeElement !== document.body")
            return before, page.evaluate(ON)["text"]
        before, on = self.look(steps)
        self.assertEqual(len(before), 7)
        self.assertTrue(on.startswith(f"Pass {before[1]}:"), (before, on))

    def test_a_dot_of_several_towns_says_which_each_job_is_in_and_what_is_wrong_with_it(self):
        self.conn.execute("UPDATE jobs SET location = 'Verona, WI', flags = '[\"No visa sponsorship\"]', description = 'We cannot sponsor visas.' WHERE company = 'Near B'")
        self.conn.commit()

        def steps(page):
            page.evaluate("pickGroup('local')")
            page.click("#radar-map button:text-is('Whole country')")
            page.click(".map-dot")
            return page.inner_text(".map-side")
        said = self.look(steps)
        for words in ("Near A · Middleton, WI", "Near B · Verona, WI", "No visa sponsorship"):
            self.assertIn(words, said)

    def test_the_filtered_out_say_why(self):
        def steps(page):
            page.evaluate("pickGroup('local')")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "90")
            page.click("#radar-count button:text-is('Show the filtered out')")
            page.click(".map-town-row[data-town='Rockford, IL']")
            return page.inner_text(".map-side")
        self.assertIn("Score under 90", self.look(steps))

    def test_ticks_and_filters_are_there_when_you_come_back_to_the_list(self):
        def steps(page):
            page.click("#radar-views button:text-is('List')")
            page.locator("#radar tbody td.tick input").first.check()
            page.fill("#radar-search", "firmware")
            page.click("#radar-views button:text-is('Map')")
            bulk = page.is_visible("#radar-bulk")
            page.click("#radar-views button:text-is('List')")
            return bulk, page.locator("#radar tbody td.tick input:checked").count(), page.inner_text("#radar-bulk strong"), page.input_value("#radar-search")
        self.assertEqual(self.look(steps), (False, 1, "1 posting ticked", "firmware"))


class InHand(Mapped):
    def test_the_jobs_you_have_in_hand_are_a_tick_away(self):
        def steps(page):
            before = page.is_checked("#map-in-hand"), page.evaluate(TOWNS)
            page.check("#map-in-hand")
            page.click(".map-town-row[data-town='St. Louis, MO']")
            return before, page.evaluate(LISTED), page.locator(".map-side .map-jobs button:text-is('Pass')").count()
        (ticked, towns), listed, passes = self.look(steps)
        self.assertFalse(ticked)
        self.assertNotIn("St. Louis, MO", towns)
        self.assertEqual((listed, passes), (["Held"], 0))


    def test_the_search_is_over_them_too(self):
        def steps(page):
            page.check("#map-in-hand")
            page.fill("#radar-search", "Middleton")
            some = page.evaluate(TOWNS), page.is_checked("#map-in-hand")
            page.fill("#radar-search", "Louis")
            return some, page.evaluate(TOWNS)
        self.assertEqual(self.look(steps), (({"Middleton, WI": 2}, True), {"St. Louis, MO": 1}))


class ManyJobs(Mapped):
    JOBS = tuple((f"Away {n}", "Remote - US", "remote", "new") for n in range(310)) + (("Near", "Madison, WI", "local", "new"),)

    def test_a_list_too_long_to_draw_says_how_much_of_it_there_is(self):
        def steps(page):
            page.click(".map-rest summary")
            off = page.locator(".map-rest li").count(), page.inner_text(".map-rest .map-cut")
            page.click("#radar-views button:text-is('List')")
            page.fill("#radar-search", "firmware")
            return *off, page.inner_text("#radar-count")
        drawn, cut, count = self.look(steps)
        self.assertEqual((drawn, cut), (300, "The first 300 of 310. Search, or filter them, for the rest."))
        self.assertTrue(count.startswith("Showing 301 of 311 postings"), count)


class NothingNew(Mapped):
    """You've been through every prospect, so the map has the jobs you're working on."""
    JOBS = tuple(job for job in JOBS if job[3] != "new")

    def test_the_jobs_in_hand_are_on_it_from_the_start(self):
        self.assertEqual(self.look(lambda page: (page.is_checked("#map-in-hand"), page.evaluate(TOWNS))), (True, {"St. Louis, MO": 1}))

    def test_the_list_says_what_the_map_has(self):
        def steps(page):
            page.uncheck("#map-in-hand")
            off = page.inner_text(".map-side")
            page.click("#radar-views button:text-is('List')")
            said = page.inner_text("#radar tbody")
            page.click("#radar tbody button:text-is('The map')")
            return off, said, page.is_visible(".map-picture")
        off, said, drawn = self.look(steps)
        self.assertIn("Tick Jobs in hand to see", off)
        self.assertIn("come in groups by place, each with filters of its own. The map shows the one you have in hand.", said)
        self.assertTrue(drawn)

    def test_a_group_picked_before_hides_none_of_them(self):
        """The groups go with the last prospect, so one couldn't be changed."""
        def steps(page):
            page.evaluate("pickGroup('remote')")
            return page.evaluate(TOWNS)
        self.assertEqual(self.look(steps), {"St. Louis, MO": 1})


class NoHome(Mapped):
    CONFIG = {**CFG, "location": {"home": "", "accept_remote": True}}

    def test_the_whole_country_with_where_to_set_home(self):
        def steps(page):
            self.group(page, "In your area")
            seen = page.get_by_role("img", name="A map of the United States").count(), page.locator("#radar-map button:text-is('Near home')").count()
            page.click("#radar-map .map-bar button:has-text(\"Where you'll work\")")
            page.wait_for_selector("#view-profile:not([hidden])")
            return *seen, page.evaluate("location.hash")
        self.assertEqual(self.look(steps), (1, 0, "#profile/where"))


class NoList(Mapped):
    def test_without_the_towns_it_says_so_and_the_list_is_still_there(self):
        patcher = mock.patch.object(nearby, "have", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

        def steps(page):
            words = page.inner_text("#radar-map")
            page.click("#radar-views button:text-is('List')")
            return words, page.locator("#radar tbody tr[data-id]").count()
        words, rows = self.look(steps, picture=False)
        self.assertIn("Census Bureau's list of towns", words)
        self.assertEqual(rows, 8)


if __name__ == "__main__":
    unittest.main()
