"""Prospects is grouped by place, and each group keeps limits of its own, so a list that misses nothing near home sits
beside a strict one of jobs you'd move for."""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import support

import test_announce
import test_relocate
from pyrite import moving, pagestate, relocate

assert support  # imported first, for the throwaway workspace

# The jobs under each heading as they're drawn, by company. "" holds rows with no heading over them.
GROUPS = """() => { const found = {}; for (const body of document.querySelectorAll("#radar tbody")) {
  const head = body.querySelector(".place-head h3"); const rows = [...body.querySelectorAll("tr[data-id] td:nth-child(4)")].map((el) => el.innerText.trim());
  if (head || rows.length) found[head ? head.innerText.trim() : ""] = rows; } return found; }"""
LENSES = "() => [...document.querySelectorAll('#radar-groups button')].map((el) => [el.innerText.replace(/\\s+/g, ' ').trim(), el.getAttribute('aria-pressed')])"
CHIPS = "() => [...document.querySelectorAll('#view-radar .limit-chip')].filter((el) => el.checkVisibility()).map((el) => el.innerText.replace(/\\s+/g, ' ').trim())"
STORED = "() => JSON.parse(localStorage.getItem('pyrite.radar-filters') || '{}')"
COMPANIES = "() => [...document.querySelectorAll('#radar tbody tr[data-id] td:nth-child(4)')].map((el) => el.innerText.trim())"


class Grouped(test_announce.InTheBrowser):
    """Two jobs in your area, two you'd move for, one remote, and two whose place says nothing."""
    JOBS = (("Near A", "local", 60, "$100,000 - $120,000"), ("Near B", "local", 40, None), ("Far A", "elsewhere", 75, "$200,000 - $220,000"),
            ("Far B", "elsewhere", 55, None), ("Away", "remote", 70, None), ("Unsaid", "unknown", 50, None), ("Blank", "", 45, None))

    JUDGED = False  # Whether the server says which far jobs are close matches, which hides the rest at first.

    def setUp(self):
        super().setUp()
        if not self.JUDGED:
            patch = mock.patch.object(moving, "worth_moving", return_value=None)
            patch.start()
            self.addCleanup(patch.stop)
        for n, (company, kind, score, comp) in enumerate(self.JOBS):
            self.add(status="new", source_id=f"g{n}", company=company, title=f"Firmware Engineer {n}", description="Firmware for drives.",
                     location={"local": "Madison, WI", "elsewhere": "Austin, TX", "remote": "Remote - US"}.get(kind, ""), location_kind=kind, score=score, comp=comp)
        self.conn.commit()

    def look(self, steps, width: int = 1366, height: int = 768, stored: dict | None = None, address: str = "#radar"):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            if stored is not None:
                page.evaluate("(kept) => localStorage.setItem('pyrite.radar-filters', JSON.stringify(kept))", stored)
                page.reload()
                page.wait_for_selector("#radar tbody tr")
            support.settled(page)
            return steps(page)
        return self.browse(look, address, width=width, height=height)

    @staticmethod
    def pick(page, name: str) -> None:
        page.click(f"#radar-groups button:has-text('{name}')")


class Groups(Grouped):
    def test_all_lists_each_group_under_its_name_and_they_add_up(self):
        lenses, groups = self.look(lambda page: (page.evaluate(LENSES), page.evaluate(GROUPS)))
        self.assertEqual(lenses, [["All 7", "true"], ["In your area 2", "false"], ["Would mean a move 2", "false"], ["Remote 1", "false"], ["Place unclear 2", "false"]])
        self.assertEqual(groups, {"In your area": ["Near A", "Near B"], "Would mean a move": ["Far A", "Far B"], "Remote": ["Away"], "Place unclear": ["Unsaid", "Blank"]})

    def test_a_group_lists_its_own_with_no_headings_and_is_remembered(self):
        def steps(page):
            self.pick(page, "Would mean a move")
            one = page.evaluate(GROUPS), page.inner_text("#radar-count")
            page.reload()
            page.wait_for_selector("#radar tbody tr[data-id]")
            return *one, page.evaluate(GROUPS), page.evaluate("location.hash")
        groups, count, after, address = self.look(steps)
        self.assertEqual((groups, after, address), ({"": ["Far A", "Far B"]}, {"": ["Far A", "Far B"]}, "#radar"))
        self.assertTrue(count.startswith("2 postings."), count)

    def test_a_phone_has_one_box_with_the_same_names_and_counts(self):
        def steps(page):
            shown = page.is_visible("#radar-group"), page.is_visible("#radar-groups")
            names = page.evaluate("() => [...document.querySelector('#radar-group').options].map((one) => one.textContent)")
            page.select_option("#radar-group", "local")
            return shown, names, page.evaluate(GROUPS), page.evaluate("document.documentElement.scrollWidth - innerWidth")
        shown, names, groups, page = self.look(steps, 390, 844)
        self.assertEqual((shown, page), ((True, False), 0))
        self.assertEqual(names, ["All (7)", "In your area (2)", "Would mean a move (2)", "Remote (1)", "Place unclear (2)"])
        self.assertEqual(groups, {"": ["Near A", "Near B"]})

    def test_the_groups_share_the_search_and_the_other_filters(self):
        def steps(page):
            page.fill("#radar-search", "near")
            return page.evaluate(GROUPS), page.evaluate(LENSES)
        groups, lenses = self.look(steps)
        self.assertEqual(groups, {"In your area": ["Near A", "Near B"]})
        self.assertEqual([name for name, _ in lenses], ["All 2", "In your area 2", "Would mean a move 0", "Remote 0", "Place unclear 0"])

    def test_the_place_filter_you_had_opens_its_group(self):
        self.assertEqual(self.look(lambda page: page.evaluate(GROUPS), stored={"radar-place": "remote"}), {"": ["Away"]})


class OneGroupAlone(Grouped):
    JOBS = tuple((f"Near {n:02}", "local", 90 - n, None) for n in range(20))

    def test_it_needs_no_heading_and_nothing_is_held_back(self):
        groups = self.look(lambda page: page.evaluate(GROUPS))
        self.assertEqual({name: len(rows) for name, rows in groups.items()}, {"": 20})

    def test_a_limit_it_has_on_is_said_over_it_in_all(self):
        def steps(page):
            return page.evaluate(CHIPS), {name: len(rows) for name, rows in page.evaluate(GROUPS).items()}
        self.assertEqual(self.look(steps, stored={"radar-min-score": "80"}), (["Score 80+"], {"In your area": 11}))

    def test_an_empty_group_says_what_it_is_for(self):
        def steps(page):
            self.pick(page, "Remote")
            return page.inner_text("#radar tbody")
        self.assertIn("Nothing here now. Done from home, wherever that is.", self.look(steps))


class LongGroups(Grouped):
    JOBS = (*((f"Near {n:02}", "local", 90 - n, None) for n in range(15)), ("Away", "remote", 95, None))

    def test_all_shows_the_first_ten_and_a_press_shows_the_group(self):
        def steps(page):
            first = page.evaluate(GROUPS)
            page.fill("#radar-search", "near")
            searched = page.evaluate(GROUPS)
            page.fill("#radar-search", "")
            page.click("#radar button:has-text('Show all 15')")
            return first, searched, page.evaluate(GROUPS), page.evaluate(LENSES)[1]
        first, searched, whole, lens = self.look(steps)
        self.assertEqual({name: len(rows) for name, rows in first.items()}, {"In your area": 10, "Remote": 1})
        self.assertEqual({name: len(rows) for name, rows in searched.items()}, {"In your area": 15})
        self.assertEqual(({name: len(rows) for name, rows in whole.items()}, lens), ({"": 15}, ["In your area 15", "true"]))


class LimitsOfItsOwn(Grouped):
    def test_a_limit_in_one_group_changes_no_other(self):
        def steps(page):
            self.pick(page, "Would mean a move")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "70")
            far = page.evaluate(GROUPS), page.evaluate(CHIPS), page.inner_text("#radar-count"), page.inner_text("#radar-limits > summary")
            self.pick(page, "In your area")
            near = page.evaluate(GROUPS), page.input_value("#radar-min-score"), page.evaluate(CHIPS)
            self.pick(page, "All")
            every = page.evaluate(GROUPS), page.is_visible("#radar-min-score"), page.is_visible("#radar-hide-places")
            page.reload()
            page.wait_for_selector("#radar tbody tr[data-id]")
            return far, near, every, page.evaluate(GROUPS)
        far, near, every, after = self.look(steps)
        self.assertEqual((far[0], far[1], far[3].strip()), ({"": ["Far A"]}, ["Score 70+"], "Filters for Would mean a move"))
        self.assertTrue(far[2].startswith("1 of 2 postings. 1 more filtered out."), far[2])
        self.assertEqual(near, ({"": ["Near A", "Near B"]}, "", []))
        self.assertEqual((every[0]["Would mean a move"], every[0]["In your area"], every[1:]), (["Far A"], ["Near A", "Near B"], (False, True)))
        self.assertEqual(after, every[0])

    def test_a_chip_takes_its_limit_off_and_leaves_you_nearby(self):
        def steps(page):
            self.pick(page, "In your area")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "50")
            page.fill("#radar-min-pay", "110k")
            page.focus("#view-radar .limit-chip:has-text('Score 50+')")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.querySelectorAll('#view-radar .limit-chip').length === 1")
            return page.evaluate(CHIPS), page.input_value("#radar-min-score"), self.focused(page)["text"]
        chips, box, focused = self.look(steps)
        self.assertEqual((chips, box), (["Pay $110k+"], ""))
        self.assertIn("Pay $110k+", focused)

    def test_miles_are_only_asked_where_there_is_a_distance(self):
        def steps(page):
            page.click("#radar-limits > summary")
            seen = {}
            for name in ("In your area", "Would mean a move", "Remote", "Place unclear"):
                self.pick(page, name)
                seen[name] = page.is_visible("#radar-max-miles")
            return seen
        self.assertEqual(self.look(steps), {"In your area": True, "Would mean a move": True, "Remote": False, "Place unclear": False})

    def test_limits_set_before_the_groups_hold_in_each_of_them(self):
        stored = {"radar-min-score": "50", "radar-max-miles": "9", "radar-sort": "score"}

        def steps(page):
            found = {}
            for name in ("Remote", "Would mean a move"):
                self.pick(page, name)
                found[name] = page.input_value("#radar-min-score"), page.input_value("#radar-max-miles")
            return found, page.input_value("#radar-sort"), page.evaluate(STORED)
        found, sort, kept = self.look(steps, stored=stored)
        self.assertEqual((found, sort), ({"Remote": ("50", ""), "Would mean a move": ("50", "9")}, "score"))
        self.assertNotIn("radar-min-score", kept)

    def test_limits_and_the_place_from_before_the_groups_outlive_the_first_thing_changed(self):
        """Whatever is kept first takes the old boxes' place, so it keeps what they said too."""
        stored = {"radar-min-score": "50", "radar-min-pay": "150k", "radar-place": "elsewhere", "radar-sort": "score"}

        def steps(page):
            page.select_option("#radar-sort", "newest")
            page.reload()
            page.wait_for_selector("#radar tbody tr")
            sorted_by = page.input_value("#radar-sort"), page.input_value("#radar-min-score"), page.input_value("#radar-min-pay"), page.evaluate(LENSES)[2][1]
            self.pick(page, "Remote")
            page.reload()
            page.wait_for_selector("#radar tbody tr")
            return sorted_by, (page.input_value("#radar-min-score"), page.input_value("#radar-min-pay"), page.evaluate(LENSES)[3][1])
        self.assertEqual(self.look(steps, stored=stored), (("newest", "50", "150k", "true"), ("50", "150k", "true")))

    def test_clear_in_all_says_it_clears_the_hidden_places_alone(self):
        def steps(page):
            page.click("#radar-limits > summary")
            named = page.inner_text("#radar-limits-clear")
            page.click("#radar-limits-clear")
            left = page.evaluate(CHIPS)
            self.pick(page, "Remote")
            return named, left, page.inner_text("#radar-limits-clear")
        stored = {"radar-hide-places": "Texas", "limits": {"local": {"radar-min-score": "50"}}}
        self.assertEqual(self.look(steps, stored=stored), ("Clear hidden places", ["Score 50+"], "Clear"))

    def test_a_limit_named_in_all_says_whose_it_is(self):
        def steps(page):
            return [page.get_by_role("button", name=f"Score 50+ for {name}: take this filter off").count() for name in ("In your area", "Would mean a move")]
        self.assertEqual(self.look(steps, stored={"radar-min-score": "50"}), [1, 1])

    def test_broken_or_odd_things_kept_are_passed_over(self):
        for stored in ({"limits": 3}, {"limits": {"local": None, "remote": {"radar-min-score": 5}}, "group": "moon"}, [], {"group": {"a": 1}}):
            with self.subTest(stored=json.dumps(stored)):
                groups = self.look(lambda page: page.evaluate(GROUPS), stored=stored)
                self.assertEqual(sum(map(len, groups.values())), 7)

    def test_all_says_where_limits_are_set(self):
        def steps(page):
            page.click("#radar-limits > summary")
            said = page.inner_text("#radar-limits")
            page.click("#radar tbody .place-head:has-text('Remote') button:has-text('Filters')")
            return said, page.evaluate(LENSES)[3], page.is_visible("#radar-min-score")
        said, lens, box = self.look(steps)
        self.assertIn("set for each group", said)
        self.assertEqual((lens, box), (["Remote 1", "true"], True))

    def test_the_filtered_out_say_why_and_go_when_you_change_group(self):
        def steps(page):
            self.pick(page, "In your area")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "50")
            page.click("#radar-count button:text-is('Show the filtered out')")
            out = page.evaluate(GROUPS), page.inner_text("#radar tbody")
            self.pick(page, "Remote")
            self.pick(page, "In your area")
            return *out, page.evaluate(GROUPS)
        out, words, after = self.look(steps)
        self.assertEqual((out, after), ({"": ["Near B"]}, {"": ["Near A"]}))
        self.assertIn("Score under 50", words)


class FromToDo(Grouped):
    """To do's link shows every job it counts, whatever limits you've set, and your own filters stay yours."""
    JOBS = (("Near", "local", 60, None), ("Far", "elsewhere", 40, None))

    def test_it_sets_your_limits_aside_and_keeps_them(self):
        def steps(page):
            self.pick(page, "Would mean a move")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "50")
            page.fill("#radar-hide-places", "Texas")
            page.evaluate("showProspects('unseen')")
            shown = page.evaluate(GROUPS)
            page.select_option("#radar-sort", "newest")
            kept = page.evaluate(STORED)
            page.click("#radar-count button:has-text('Back to your filters')")
            return shown, kept, page.evaluate(LENSES)[2][1], page.input_value("#radar-min-score"), page.input_value("#radar-hide-places"), page.input_value("#radar-sort")
        shown, kept, lens, score, hidden, sort = self.look(steps)
        self.assertEqual(sorted(sum(shown.values(), [])), ["Far", "Near"])
        self.assertEqual((kept["limits"]["elsewhere"]["radar-min-score"], kept["radar-hide-places"], kept["group"], kept["radar-sort"]), ("50", "Texas", "elsewhere", "newest"))
        self.assertEqual((lens, score, hidden, sort), ("true", "50", "Texas", "newest"))


    def test_nothing_done_there_touches_your_own(self):
        """Clear, a chip on a phone, a limit typed and a group picked are for that look alone."""
        own = {"limits": {"local": {"radar-min-score": "50"}, "elsewhere": {}, "remote": {}, "unknown": {}}, "group": "local", "radar-hide-places": "Texas", "radar-show": "clean"}

        def steps(page):
            page.fill("#radar-search", "near")
            page.evaluate("showProspects('unseen')")
            page.click("#view-radar .limit-chip:has-text('Not looked at yet')")
            page.set_viewport_size({"width": 1366, "height": 768})
            support.settled(page)
            self.pick(page, "In your area")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "90")
            page.fill("#radar-hide-places", "Ohio")
            page.click("#radar-limits-clear")
            kept = page.evaluate(STORED)
            page.click("#radar-count button:has-text('Back to your filters')")
            return kept, page.input_value("#radar-min-score"), page.input_value("#radar-hide-places"), page.input_value("#radar-show"), page.input_value("#radar-search")
        self.assertEqual(self.look(steps, 390, 844, stored=own), (own, "50", "Texas", "clean", "near"))

    def test_your_own_come_back_with_storage_blocked(self):
        def steps(page):
            page.evaluate("() => { Storage.prototype.setItem = () => { throw new Error('blocked'); }; }")
            self.pick(page, "Would mean a move")
            page.click("#radar-limits > summary")
            page.fill("#radar-min-score", "50")
            page.evaluate("showProspects('unseen')")
            page.click("#radar-count button:has-text('Back to your filters')")
            return page.evaluate(LENSES)[2][1], page.input_value("#radar-min-score")
        self.assertEqual(self.look(steps), ("true", "50"))


class Judged(Grouped):
    JUDGED = True

    def test_on_a_phone_the_line_comes_after_the_title(self):
        said = {"close": True, "why": ["asks for 11 things you listed"], "against": [], "employer": {"says": "silent", "quote": ""}}
        with mock.patch.object(moving, "worth_moving", side_effect=lambda job, *_: said if job["location_kind"] == "elsewhere" else None):
            tops = self.look(lambda page: page.evaluate("""() => { const row = document.querySelector('.move-line').closest('tr');
              return ['.linkish', '.move-line'].map((part) => row.querySelector(part).getBoundingClientRect().top); }"""), 390, 844)
        self.assertLess(*tops)

    def test_the_server_says_which_far_jobs_are_close_and_no_others(self):
        said = {"close": True, "why": ["asks for 11 things you listed"], "against": [], "employer": {"says": "silent", "quote": ""}}
        with mock.patch.object(moving, "worth_moving", side_effect=lambda job, text, _cfg: said if job["company"] == "Far A" and text == "Firmware for drives." else None):
            moves = {job["company"]: job.get("move") for job in pagestate.build_state(self.conn, self.cfg)["jobs"]}
        self.assertEqual(moves, {**dict.fromkeys(moves), "Far A": said})
        moves = {job["company"]: job.get("move") for job in pagestate.build_state(self.conn, self.cfg)["jobs"]}
        self.assertEqual({company for company, move in moves.items() if move}, {"Far A", "Far B"})

    def test_a_far_jobs_pay_is_said_as_posted_and_as_what_its_worth_at_home(self):
        with mock.patch.object(pagestate.prices, "here", return_value=True), mock.patch.object(relocate, "home", return_value="home"), \
                mock.patch.object(relocate, "pay_at_home", side_effect=lambda job, _here: {"low": 150_600, "high": 166_400, "place": "Boise, ID"} if job["company"] == "Far A" else None), \
                mock.patch.object(moving, "worth_moving", return_value=None):
            shown = self.look(lambda page: page.evaluate("() => [...document.querySelectorAll('#radar tbody tr[data-id]')].map((row) => [row.cells[3].innerText.trim(), row.querySelector('.pay').innerText.split('\\n')])"))
        self.assertEqual({company: pay for company, pay in shown if pay != [""]}, {"Near A": ["$100k–$120k"], "Far A": ["$200k–$220k", "$151k–$166k at home, if it's in Boise, ID"]})

    def far_panel(self, **settings):
        """A far job's panel, with made-up price levels, on Overview and then after pressing its pay at home."""
        test_relocate.forget()
        self.addCleanup(test_relocate.forget)
        file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "rpp.json"
        file.write_text(json.dumps(test_relocate.FIXTURE), encoding="utf-8")
        self.enterContext(mock.patch.object(pagestate.prices, "path", return_value=file))
        self.cfg |= {"market": {"state": "Wisconsin", "metro": "Madison, WI"}, "relocation": settings}
        self.conn.execute("UPDATE jobs SET location = 'Hill Valley, CA' WHERE company = 'Far A'")
        self.conn.commit()

        def steps(page):
            row = page.locator("#radar tr:has-text('Far A') .pay-home").inner_text()
            page.click("#radar tr:has-text('Far A') .linkish")
            overview = page.locator(".pay-worth").inner_text()
            # Red is for what's wrong, and this isn't.
            self.assertNotEqual(*page.evaluate("""() => { const probe = document.body.appendChild(document.createElement("i")); probe.style.color = "var(--bad)";
                return [getComputedStyle(probe).color, getComputedStyle(document.querySelector(".pay-worth")).color]; }"""))
            page.click(".pay-worth")
            support.settled(page)
            return row, overview, " ".join(page.locator(".relocation").inner_text().split()), page.evaluate("() => { const box = document.querySelector('.relocation').getBoundingClientRect(); return box.top >= 0 && box.top < innerHeight; }")
        with mock.patch.object(moving, "worth_moving", return_value=None):
            return self.look(steps)

    def test_the_row_the_overview_and_the_panel_give_one_figure(self):
        row, overview, panel, seen = self.far_panel(current_pay=150_000)
        self.assertEqual(row, overview)
        low, high = re.findall(r"\$\d+k", row)
        self.assertIn(f"Bottom of range, $200k {low} (", panel)
        self.assertIn(f"Top of range, $220k {high} (", panel)
        self.assertIn("Break-even pay", panel)
        self.assertTrue(seen)

    def test_with_no_pay_of_yours_the_panel_still_works_it_out(self):
        row, _overview, panel, _seen = self.far_panel()
        self.assertIn(f"Bottom of range, $200k {re.findall(r'[$][0-9]+k', row)[0]}", panel)
        self.assertIn("Open Relocation", panel)
        for word in ("NaN", "null", "$0k", "Break-even", "%)"):
            self.assertNotIn(word, panel)

    def test_role_types_come_before_other_titles_near_you(self):
        self.conn.execute("UPDATE jobs SET track = 'Other titles near you' WHERE company = 'Near A'")
        self.conn.execute("UPDATE jobs SET track = 'Zymurgy' WHERE company = 'Far A'")
        self.conn.commit()
        names = self.look(lambda page: page.locator("#radar-track option").all_inner_texts())
        self.assertGreater(names.index(next(name for name in names if name.startswith("Other titles"))), names.index(next(name for name in names if name.startswith("Zymurgy"))))

    def test_up_to_a_figure_stays_so_at_home(self):
        self.assertEqual(self.look(lambda page: page.evaluate("() => [payWorth({ low: 186200, high: 186200, up_to: true }), payWorth({ low: 99600, high: 120400 })]")),
                         ["Up to $186k at home", "$100k–$120k at home"])


class CloseMatches(Grouped):
    """A job you'd move for says why it's a close match, and one that isn't is a press away with why."""
    MOVE = """(moves) => { state.jobs.forEach((job) => { job.move = moves[job.company] || null; }); prospectsAnew(); }"""
    MOVES = {"Far A": {"close": True, "why": ["asks for 11 things you listed", "says it helps you move"], "against": [], "employer": {"says": "helps", "quote": "We offer relocation assistance."}},
             "Far B": {"close": False, "why": [], "against": [{"label": "Wants local candidates", "detail": "“Local candidates only.”"}],
                       "employer": {"says": "local_only", "quote": "Local candidates only."}}}

    def test_only_close_matches_show_at_first_and_the_rest_say_why(self):
        def steps(page):
            page.evaluate(self.MOVE, self.MOVES)
            self.pick(page, "Would mean a move")
            close = page.evaluate(GROUPS), page.inner_text("#radar tbody"), page.evaluate(CHIPS)
            page.click("#radar-count button:text-is('Show the filtered out')")
            out = page.evaluate(GROUPS), page.inner_text("#radar tbody")
            page.click("#view-radar .limit-chip:has-text('Close matches only')")
            return close, out, page.evaluate(GROUPS)
        close, out, every = self.look(steps)
        self.assertEqual((close[0], close[2]), ({"": ["Far A"]}, ["Close matches only"]))
        self.assertIn("Close match: asks for 11 things you listed, says it helps you move.\n", close[1])
        self.assertEqual(out[0], {"": ["Far B"]})
        self.assertIn("Wants local candidates", out[1])
        self.assertEqual(every, {"": ["Far A", "Far B"]})

    def test_a_job_the_server_says_nothing_of_is_never_hidden(self):
        def steps(page):
            page.evaluate(self.MOVE, {})
            return page.evaluate(GROUPS)["Would mean a move"], page.evaluate(CHIPS)
        self.assertEqual(self.look(steps), (["Far A", "Far B"], []))

    def test_none_left_says_so_and_offers_the_others(self):
        def steps(page):
            page.evaluate(self.MOVE, {name: self.MOVES["Far B"] for name in ("Far A", "Far B")})
            self.pick(page, "Would mean a move")
            return page.inner_text("#radar tbody"), page.evaluate(LENSES)[2][0]
        said, lens = self.look(steps)
        self.assertIn("No close matches now. 2 others would mean a move.", said)
        self.assertEqual(lens, "Would mean a move 0")


class InHand(Grouped):
    def test_the_far_ones_claude_has_judged_are_a_line_over_the_group(self):
        for n, (status, fit) in enumerate((("shortlisted", "strong"), ("needs_fix", "good"))):
            self.add(status=status, source_id=f"hand{n}", company=f"Hand {n}", title="Controls Engineer", location="Austin, TX", location_kind="elsewhere", fit=fit)
        self.conn.commit()

        def steps(page):
            away = page.is_visible("#radar-in-hand")
            self.pick(page, "Would mean a move")
            line = page.inner_text("#radar-in-hand summary")
            page.click("#radar-in-hand summary")
            return away, line, page.inner_text("#radar-in-hand")
        away, line, opened = self.look(steps)
        self.assertEqual((away, line.strip()), (False, "2 more in hand: 2 being tailored"))
        for words in ("Hand 0", "strong fit", "Hand 1", "good fit"):
            self.assertIn(words, opened)


class ManyPlaces(Grouped):
    JOBS = (("Everywhere", "elsewhere", 80, None), ("Near", "local", 60, None))

    def test_a_posting_that_lists_dozens_of_towns_takes_no_more_room_than_one(self):
        towns = [f"Town{n:02} (TX)" for n in range(40)]
        self.conn.execute("UPDATE jobs SET location = ? WHERE company = 'Everywhere'", ("Any of: " + ", ".join(towns),))
        self.conn.commit()

        def steps(page):
            row = page.locator("#radar tbody tr[data-id]:has-text('Everywhere')")
            return row.bounding_box()["height"], row.locator(".place").inner_text(), row.locator(".place").get_attribute("title")
        height, place, title = self.look(steps)
        self.assertLess(height, 130)
        self.assertRegex(place, r"and \d+ more$")
        self.assertIn("Town39", title)

    def test_the_nearest_are_named_once_each_and_the_rest_counted(self):
        self.cfg = {**support.CFG, "location": {"home": "Madison, WI", "radius_miles": 25}}
        for listed, shown in (("New York, NY; Middleton, Wisconsin; Chicago, IL; St. Louis, MO", "Middleton, Wisconsin | Chicago, IL | St. Louis, MO and 1 more"),
                              ("New York, NY; US-WI-Middleton; Chicago, IL, USA; Middleton, WI; Atlantis, FL", "US-WI-Middleton | Chicago, IL, USA | New York, NY and 1 more")):
            with self.subTest(listed):
                self.conn.execute("UPDATE jobs SET location = ?, location_kind = 'local' WHERE company = 'Everywhere'", (listed,))
                self.conn.commit()
                self.assertEqual(self.look(lambda page: page.locator("#radar tbody tr[data-id]:has-text('Everywhere') .place").inner_text()), shown)


if __name__ == "__main__":
    unittest.main()
