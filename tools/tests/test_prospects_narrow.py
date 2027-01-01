"""On a phone's width each posting on Prospects is a block that says which job it is before it offers to pass on it
(#633): the title, the company, place and pay, the marks, then its Priority beside Tailor and Pass."""
import json

import support

import test_announce
from pyrite import score

assert support  # imported first, for the throwaway workspace

# Each part of the first row by where it's drawn: left, top, right, bottom and its words. None when it isn't.
PARTS = """() => { const row = document.querySelector("#radar tbody tr[data-id]");
  const at = (el) => { if (!el || !el.getClientRects().length) return null; const b = el.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom, el.innerText.trim()]; };
  const cells = [...row.children];
  return { row: at(row), title: at(row.querySelector(".linkish")), company: at(cells[3]), place: at(row.querySelector(".place")), pay: at(row.querySelector(".pay")),
    marks: at(row.querySelector(".fold-signals")), priority: at(cells[1]), score: at(cells[2]), tick: at(row.querySelector("input")),
    tailor: at(row.querySelectorAll(".row-actions button")[0]), pass: at(row.querySelectorAll(".row-actions button")[1]),
    sideways: document.querySelector("#radar").parentElement.scrollWidth - document.querySelector("#radar").parentElement.clientWidth,
    page: document.documentElement.scrollWidth - innerWidth }; }"""


class Seeded(test_announce.InTheBrowser):
    LONG = "Principal Embedded Firmware Engineer, Motor Control and Functional Safety for Collaborative Robots"

    def setUp(self):
        super().setUp()
        for n, (title, comp) in enumerate([("Firmware Engineer", "$140,000 - $175,000"), (self.LONG, None)]):
            self.add(status="new", source_id=f"p{n}", company=f"Alder Motion {n}", title=title, comp=comp,
                     description="" if n else "We cannot sponsor visas. You must be able to obtain a security clearance.",
                     location="Madison, WI", location_kind="local", score=80 - n, flags=json.dumps(["No visa sponsorship", "Clearance or citizenship"] if not n else []))
        self.conn.commit()


class Narrow(Seeded):
    def parts(self, width: int, title: str = "Firmware Engineer") -> dict:
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.evaluate("(title) => document.querySelectorAll('#radar tbody tr').forEach((row) => { if (row.querySelector('.linkish').textContent !== title) row.remove(); })", title)
            page.wait_for_timeout(150)
            return page.evaluate(PARTS)
        return self.browse(look, "#radar", width=width, height=844)

    def block(self, at: dict, width: int) -> None:
        self.assertLessEqual(at["sideways"], 0)
        self.assertLessEqual(at["page"], 0)
        for name in ("title", "company", "place", "priority", "tailor", "pass", "tick"):
            left, _top, right, _bottom, _text = at[name]
            self.assertGreaterEqual(left, 0, name)
            self.assertLessEqual(right, width, name)
        # Down the block, in order, none over the next.
        self.assertLessEqual(at["title"][3], at["company"][1] + 1)
        self.assertLessEqual(at["company"][3], at["pass"][1] + 1)
        self.assertEqual(at["priority"][4].replace("\n", " "), at["priority"][4])
        self.assertIsNone(at["score"])

    def test_a_flagged_posting_says_which_job_and_why_above_its_buttons(self):
        for width in (390, 320):
            with self.subTest(width=width):
                at = self.parts(width)
                self.block(at, width)
                self.assertIn("No visa sponsorship", at["marks"][4])
                self.assertLessEqual(at["marks"][2], width)
                self.assertLessEqual(at["marks"][3], at["pass"][1] + 1)
                self.assertLessEqual(at["row"][3] - at["row"][1], 200)
                self.assertLess(abs(at["company"][1] - at["place"][1]), 60)

    def test_a_very_long_title_with_no_pay_or_marks(self):
        at = self.parts(390, self.LONG)
        self.block(at, 390)
        self.assertEqual(at["title"][4], self.LONG)
        self.assertLessEqual(at["row"][3] - at["row"][1], 200)

    def test_the_box_over_the_list_says_what_it_does_on_a_phone(self):
        # In a bar of its own, with no column of ticks under it, it was a box and nothing else.
        def look(page):
            page.wait_for_selector("#radar tbody tr[data-id]")
            words = page.locator("#radar thead").get_by_text("Select all", exact=True)
            seen = words.is_visible() if words.count() else False
            named = page.locator("#radar thead").get_by_role("checkbox", name="Select all").count()
            if seen:
                words.click()
                page.wait_for_function("() => document.querySelector('#radar thead input').checked")
            return seen, named, page.locator("#radar tbody input:checked").count(), page.evaluate("document.documentElement.scrollWidth - innerWidth")
        self.assertEqual(self.browse(look, "#radar", width=390, height=844), (True, 1, 2, 0))
        self.assertEqual(self.browse(look, "#radar", width=1280)[:3], (False, 1, 0))

    def test_a_wider_window_keeps_the_table(self):
        at = self.parts(1280)
        self.assertIsNotNone(at["score"])
        self.assertLess(abs(at["title"][1] - at["pass"][1]), 20)


# Where the first job starts, which boxes show, and what the fold says.
FILTERS = """() => { const seen = (id) => Boolean(document.getElementById(id).getClientRects().length && document.getElementById(id).checkVisibility());
  const top = (el) => Math.round(el.getBoundingClientRect().top);
  return { first: top(document.querySelector("#radar tbody tr[data-id]")), fold: document.querySelector("#radar-limits summary").innerText.trim(),
    line: Math.abs(top(document.querySelector("#radar-sort")) - top(document.querySelector("#radar-limits summary"))) < 6,
    shown: ["radar-search", "radar-group", "radar-track", "radar-manages", "radar-show", "radar-sort", "radar-min-score"].filter(seen),
    chips: [...document.querySelectorAll("#radar-count .limit-chip")].map((el) => el.innerText.trim()), order: [...document.querySelectorAll("#view-radar :is(input, select, summary)")]
      .filter((el) => el.checkVisibility() && !el.closest("table")).map((el) => el.id || el.tagName),
    page: document.documentElement.scrollWidth - innerWidth }; }"""


class Filters(Seeded):
    """On a phone the first job is near the top: Search, then the groups and Sort beside one fold that holds every filter (#691)."""

    def filters(self, steps, width: int = 390):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.wait_for_timeout(150)
            return steps(page)
        return self.browse(look, "#radar", width=width, height=844)

    def test_the_first_job_starts_near_the_top(self):
        for width in (390, 320):
            with self.subTest(width=width):
                at = self.filters(lambda page: page.evaluate(FILTERS), width)
                self.assertLessEqual(at["first"], 370)
                self.assertEqual((at["shown"], at["fold"], at["line"], at["page"]), (["radar-search", "radar-group", "radar-sort"], "Filters", True, 0))

    def test_the_views_stay_beside_the_heading_in_a_wider_font(self):
        """Each phone and computer has its own system font, and some are a good deal wider."""
        for font, spacing in (("Verdana, 'DejaVu Sans', system-ui", "normal"), ("system-ui", "1.2px")):
            with self.subTest(font=font):
                def steps(page, font=font, spacing=spacing):
                    page.evaluate("""([font, spacing]) => document.querySelectorAll("#view-radar h2, #radar-views button")
                      .forEach((el) => { el.style.fontFamily = font; el.style.letterSpacing = spacing; })""", [font, spacing])
                    return page.evaluate("""() => { const box = (el) => el.getBoundingClientRect(), all = [...document.querySelectorAll("#radar-views button")];
                      return { line: new Set(all.map((el) => Math.round(box(el).top))).size, beside: box(all[0]).top < box(document.querySelector("#view-radar h2")).bottom,
                        cut: all.filter((el) => el.scrollWidth > el.clientWidth).length, page: document.documentElement.scrollWidth - innerWidth }; }""")
                self.assertEqual(self.filters(steps, 320), {"line": 1, "beside": True, "cut": 0, "page": 0})

    def test_the_fold_holds_the_rest_and_counts_what_is_set(self):
        def steps(page):
            page.select_option("#radar-group", "local")
            page.click("#radar-limits summary")
            opened = page.evaluate(FILTERS)
            page.select_option("#radar-show", "clean")
            page.fill("#radar-min-score", "10")
            two = page.evaluate(FILTERS)
            page.click("#radar-limits-clear")
            return opened, two, page.evaluate(FILTERS), page.input_value("#radar-show")
        opened, two, cleared, listing = self.filters(steps)
        self.assertEqual(opened["order"][:7], ["radar-search", "radar-group", "radar-sort", "SUMMARY", "radar-track", "radar-manages", "radar-show"])
        self.assertTrue(opened["line"])  # Opening it leaves Sort and the fold's own line where they were.
        self.assertEqual(opened["page"], 0)
        # What's set and folded away is named under it, each a press from off.
        self.assertEqual((two["fold"], sorted(two["chips"])), ("Filters (2)", ["Never reposted", "Score 10+"]))
        self.assertEqual((cleared["fold"], cleared["chips"], listing), ("Filters", [], ""))

    def test_a_wide_window_is_as_it_was_and_so_is_one_made_wide_again(self):
        def steps(page):
            page.click("#radar-groups button:has-text('In your area')")
            page.fill("#radar-search", "alder")
            page.click("#radar-limits summary")
            page.fill("#radar-min-score", "10")
            wide = page.evaluate(FILTERS)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            narrow = page.evaluate(FILTERS)
            page.set_viewport_size({"width": 1280, "height": 844})
            page.wait_for_timeout(200)
            return wide, narrow, page.evaluate(FILTERS)
        wide, narrow, again = self.filters(steps, 1280)
        self.assertEqual(wide["order"][:7], ["radar-search", "radar-track", "radar-manages", "radar-show", "radar-sort", "SUMMARY", "radar-min-score"])
        self.assertEqual((wide["fold"], wide["chips"]), ("Filters for In your area", ["Score 10+"]))
        self.assertEqual((narrow["fold"], narrow["chips"]), ("Filters (1)", ["Score 10+"]))
        self.assertEqual(again, wide)


# How far down the page the list starts, and the words under "How these work" that can be read.
LIST_AT = "() => Math.round(document.querySelector('#radar').getBoundingClientRect().top + scrollY)"
HOW = """() => [...document.querySelectorAll("#radar-how > :not(summary)")].filter((el) => el.checkVisibility()).map((el) => el.innerText).join(" ")"""


class OpenFilters(Seeded):
    """Opening the filters keeps the list on the screen, with what each box does one press away."""

    def look(self, steps, width: int, height: int):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.wait_for_timeout(150)
            return steps(page)
        return self.browse(look, "#radar", width=width, height=height)

    def test_opening_them_moves_the_list_only_a_little(self):
        def steps(page):
            page.evaluate("pickGroup('local')")  # In All, there are only the filters every group shares.
            before = page.evaluate(LIST_AT)
            page.click("#radar-limits > summary")
            opened, shut = page.evaluate(LIST_AT), page.evaluate(HOW)
            page.click("#radar-how > summary")
            return opened - before, shut, page.evaluate(HOW), page.evaluate("document.documentElement.scrollWidth - innerWidth")
        for width, height, most in ((1366, 768, 90), (1920, 1080, 90), (390, 844, 360)):
            with self.subTest(width=width):
                moved, shut, how, page = self.look(steps, width, height)
                self.assertLessEqual(moved, most)
                self.assertGreater(moved, 0)
                self.assertEqual((shut, page), ("", 0))
                self.assertIn("A posting with no pay stated is kept", how)
                self.assertIn("A posting with no place stated is kept", how)
                self.assertIn("Priority is the score", how)
                self.assertIn("Tailor puts a job in line for Claude to write its resume and letter. Pass takes it off this list.", how)

    def test_a_short_window_shows_a_posting(self):
        """A laptop's window at 200% zoom, and a phone on its side."""
        for width, height in ((683, 340), (844, 390)):
            with self.subTest(width=width):
                at = self.look(lambda page: page.evaluate(FILTERS), width, height)
                self.assertLess(at["first"], height - 50)
                self.assertEqual((at["shown"], at["line"], at["page"]), (["radar-search", "radar-group", "radar-sort"], True, 0))


    def test_zooming_in_with_the_filters_shut_leaves_you_at_them(self):
        def steps(page):
            page.focus("#radar-show")
            page.set_viewport_size({"width": 683, "height": 384})
            page.wait_for_timeout(200)
            return page.evaluate("document.activeElement.parentElement.id")
        self.assertEqual(self.look(steps, 1366, 768), "radar-limits")

    def test_zooming_in_or_turning_a_phone_keeps_your_place_in_the_filters(self):
        def steps(page):
            page.click("#radar-groups button:has-text('In your area')")
            page.click("#radar-limits > summary")
            kept = []
            for box in ("radar-min-pay", "radar-show", "radar-search"):
                page.focus(f"#{box}")
                for size in ((683, 384), (1366, 768)):
                    page.set_viewport_size({"width": size[0], "height": size[1]})
                    page.wait_for_timeout(200)
                    kept.append(page.evaluate("document.activeElement.id"))
            return kept
        self.assertEqual(self.look(steps, 1366, 768), ["radar-min-pay"] * 2 + ["radar-show"] * 2 + ["radar-search"] * 2)


# Each column's width by its heading, and which columns are folded in under the title.
COLUMNS = """() => { const table = document.querySelector("#radar"); const row = table.querySelector("tbody tr[data-id]");
  return { title: row.children[4].getBoundingClientRect().width, folds: [...table.classList].filter((name) => name.endsWith("-folded")),
    sideways: table.parentElement.scrollWidth - table.parentElement.clientWidth }; }"""


class TitleRoom(Seeded):
    def columns(self, width: int, title: str | None = None):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.evaluate("""(title) => { state.jobs.forEach((job) => { job.title = title || job.title; job.comp = "$140,000 - $175,000";
              job.track = "Embedded, controls and simulation"; }); renderRadar(); }""", title)
            page.wait_for_timeout(150)
            return page.evaluate(COLUMNS)
        return self.browse(look, "#radar", width=width, height=768)

    def test_a_title_of_three_lines_gets_room_before_the_track_does(self):
        at = self.columns(1366)
        self.assertGreaterEqual(at["title"], 220)
        self.assertEqual(at["folds"][:1], ["track-folded"])
        self.assertLessEqual(at["sideways"], 0)

    def test_a_short_title_or_a_wide_window_keeps_every_column(self):
        for title in ("Engineer", "Firmware Engineer"):  # Two words are two lines at most, whatever the fonts.
            self.assertEqual(self.columns(1366, title)["folds"], [], title)
        self.assertEqual(self.columns(1920)["folds"], [])


class RoleTypeFilter(Seeded):
    def test_added_by_you_isnt_a_role_type_to_pick(self):
        def look(page):
            page.wait_for_selector("#radar tbody tr[data-id]")
            return page.evaluate("""(added) => {
              const job = state.jobs.find((one) => one.status === "new");
              job.track = added;
              state.jobs.push({ ...job, id: -1, track: "Firmware" });
              $("radar-track").dataset.saved = added;
              renderRadar();
              return [[...$("radar-track").options].map((one) => one.textContent), $("radar-track").value];
            }""", score.ADDED_TRACK)
        options, picked = self.browse(look, "#radar")
        self.assertEqual((options, picked), (["Any role type", "Firmware"], ""))


class HeadedRoleType(Seeded):
    def test_the_longer_heading_takes_no_more_room_than_track_did(self):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            found = {}
            for name in ("QA", "Robotics", "Embedded, controls and simulation"):
                found[name] = page.evaluate("""(name) => {
                  state.jobs.forEach((job) => { job.track = name; job.title = "Engineer"; });
                  renderRadar();
                  const head = document.querySelector("#radar th.col-track"), wide = () => head.getBoundingClientRect().width;
                  const said = head.innerText.replace(/\\s+/g, " "), now = wide();
                  const cut = [...head.children].some((el) => el.scrollWidth > el.clientWidth);
                  head.textContent = "Track";
                  return [said, cut, now, wide()];
                }""", name)
            return found
        for name, (said, cut, now, before) in self.browse(look, "#radar", width=1600, height=900).items():
            with self.subTest(name):
                self.assertEqual((said, cut), ("ROLE TYPE", False))
                self.assertLessEqual(now, before)


class NothingUnderTheButtons(Seeded):
    """Past its last fold the table scrolled sideways with Tailor and Pass over it, so Pay read "$1" until it was (#889)."""
    # The words of each cell the first row's buttons lie over, and whether the list has to be scrolled sideways.
    UNDER = """() => [...document.querySelectorAll("#radar tbody tr[data-id]")].flatMap((row) => {
      const over = row.querySelector(".row-actions").getBoundingClientRect();
      return [...row.querySelectorAll("td:not(.row-actions) *, td.pay, td.nowrap")].filter((el) => [...el.childNodes].some((node) => node.nodeType === 3 && node.data.trim()))
        .filter((el) => [...el.getClientRects()].some((box) => box.right > over.left + 1 && box.left < over.right - 1 && box.bottom > over.top + 1 && box.top < over.bottom - 1))
        .map((el) => el.textContent.trim());
    })"""

    def test_a_laptop_at_twice_its_size_shows_every_column(self):
        def look(page):
            page.wait_for_selector("#radar tbody tr[data-id]")
            found = {}
            for width, height in ((683, 384), (660, 384), (820, 600), (1366, 768)):
                page.set_viewport_size({"width": width, "height": height})
                page.evaluate("""() => { state.jobs.forEach((job, at) => { job.comp = "$140,000 - $175,000"; job.track = "Embedded, controls and simulation";
                  job.company = "Brightwater Motion Technologies"; }); renderRadar(); }""")
                sideways = page.evaluate("() => { const frame = document.querySelector('#radar').parentElement; return frame.scrollWidth > frame.clientWidth; }")
                found[width] = [page.evaluate(self.UNDER), sideways, page.evaluate(PARTS)["pay"][4]]
            # Wider again, it's the table it was.
            return found, page.evaluate(COLUMNS)["folds"], page.evaluate(PARTS)["score"] is not None
        found, _folds, table = self.browse(look, "#radar", width=1366, height=768)
        for width, (under, sideways, pay) in found.items():
            with self.subTest(width=width):
                self.assertEqual((under, sideways), ([], False))
                self.assertIn("175k", pay)
        self.assertTrue(table)
