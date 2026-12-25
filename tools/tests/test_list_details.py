"""Small things met daily on a long list (#884): Go to puts the job you're working on first, two openings that read the same
are told apart, a new listing claims nothing its own mark takes back, and every mark on a picked row can be read."""
import unittest
from datetime import date, timedelta

import support
from support import CFG

import test_announce
from pyrite import server, store

assert support  # imported first, for the throwaway workspace

UP = "() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked"
# The contrast of each mark `selector` finds, against what's painted behind its words, by its words.
CONTRAST = """(selector) => {
  const at = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
  const light = () => {
    const [r, g, b] = [...at.getImageData(0, 0, 1, 1).data].map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const paint = (colour) => { at.fillStyle = colour; at.fillRect(0, 0, 1, 1); };
  return [...document.querySelectorAll(selector)].map((mark) => {
    const over = [];
    for (let el = mark; el; el = el.parentElement) over.unshift(getComputedStyle(el).backgroundColor);
    paint("white");
    over.forEach(paint);
    const ground = light();
    paint(getComputedStyle(mark).color);
    const [low, high] = [ground, light()].sort((a, b) => a - b);
    return [mark.textContent, (high + 0.05) / (low + 0.05)];
  });
}"""


class GoTo(test_announce.InTheBrowser):
    def test_an_employers_jobs_go_by_stage_then_by_priority(self):
        sent = {"applied_at": store.now()}
        # Those further along score lower, as they did when ten passed on were above the one applied to.
        for title, status, score, more in (
                ("Passed high", "passed", 99, {}), ("Rejected", "rejected", 98, sent), ("Prospect low", "new", 60, {}), ("Prospect high", "new", 95, {}),
                ("Tailored", "shortlisted", 50, {}), ("Blocked", "needs_fix", 55, {}), ("Ready", "ready", 45, {}), ("Applied", "applied", 40, sent),
                ("Replied", "responded", 35, sent), ("Interviewing", "interviewing", 30, sent)):
            self.add(source_id=title, company="Quillmesh", title=title, status=status, score=score, **more)
        self.conn.commit()

        def look(page):
            page.wait_for_function(UP)
            page.keyboard.press("Control+k")
            page.fill("#palette-input", "quillmesh")
            return [label.removeprefix("Quillmesh: ") for label in page.locator("#palette-list .palette-hit .palette-label").all_inner_texts() if ": " in label]
        found = self.browse(look, "#radar")
        self.assertEqual(found[:8], ["Interviewing", "Replied", "Applied", "Ready", "Blocked", "Tailored", "Prospect high", "Prospect low"])
        self.assertEqual(set(found[8:]), {"Passed high", "Rejected"})


class TwoAlike(test_announce.InTheBrowser):
    def test_rows_that_would_read_the_same_say_when_each_was_posted(self):
        first, second = (date.today() - timedelta(days=days) for days in (9, 3))
        kept = {"title": "Controls Engineer", "status": "shortlisted", "location": "Madison, WI", "location_kind": "local", "fit": "good"}
        for number, (company, posted) in enumerate((("Kestrel Controls", first), ("Kestrel Controls", second), ("Ternbase", second))):
            self.add(source_id=str(number), company=company, posted_at=posted.isoformat(), **kept)
        self.conn.commit()

        def look(page):
            page.wait_for_selector(".tailoring-item")
            said = page.locator(".tailoring-item").evaluate_all("(rows) => rows.map((row) => [row.querySelector('.tailoring-co').textContent, row.textContent])")
            return said, page.evaluate("(days) => days.map((day) => shortDate(day))", [first.isoformat(), second.isoformat()])
        rows, (early, late) = self.browse(look, "#pipeline/tailoring")
        alike = sorted(text for company, text in rows if company == "Kestrel Controls")
        self.assertEqual(sorted(day for text in alike for day in (early, late) if f"posted {day}" in text), sorted((early, late)))
        self.assertEqual([text for company, text in rows if company == "Ternbase" and "posted" in text.lower()], [])


class NewListing(support.Base):
    def test_it_says_when_it_was_posted_and_nothing_of_reposts(self):
        """One can also be marked May be a repost, which "never reposted" went against."""
        posted = (date.today() - timedelta(days=1)).isoformat()
        for number in (1, 2):
            self.add(source_id=f"/job/Madison/Engineer_R{number}00-1", source_key="workday:kestrel", company="Kestrel", title=f"Engineer {number}", posted_at=posted, last_seen=store.now())
        state = server.build_state(self.conn, CFG)
        self.assertTrue(any(job["may_be_repost"] and job["is_new"] for job in state["jobs"]))
        group = next(group for group in state["inbox"] if group["kind"] == "New listing")
        self.assertEqual(group["cause"], "Posted in the last few days, best first.")
        for order in group["orders"]:
            self.assertTrue(order["detail"].startswith("Posted yesterday. Score "), order["detail"])
            self.assertEqual(order.get("own", order["detail"]), order["detail"])

    def test_nor_does_the_mark(self):
        self.assertFalse("never reposted" in support.page_code())  # Not assertNotIn, which prints every script.


class MarksOnThePickedRow(test_announce.InTheBrowser):
    def test_every_mark_can_be_read_in_both_themes(self):
        posted = (date.today() - timedelta(days=200)).isoformat()
        for number in range(2):  # One alone has no list beside the desk.
            self.add(source_id=f"r{number}", company="Brightwater Motion", title=f"Controls Engineer {number}", status="ready", posted_at=posted,
                     first_seen=posted, last_seen=store.now(), ready_at=store.now(), url="https://boards.example/1")
        for number in range(3):
            self.add(source_id=f"s{number}", company="Brightwater Motion", title=f"Engineer {number}", status="rejected", applied_at=store.now())
        self.add(source_id="n", company="Brightwater Motion", title="Analyst", status="new")
        self.conn.execute("INSERT INTO companies (key, name, you) VALUES ('brightwater motion', 'Brightwater Motion', 1)")
        self.conn.commit()

        def look(page):
            found = {}
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                for name, address, row in (("ready", "pipeline/ready", ".ready-pick.on"), ("companies", "companies", ".company-row[aria-current]")):
                    page.evaluate("(address) => showTab(address)", address)
                    if name == "companies":
                        page.click(".company-lens button[data-lens=all]")
                    page.wait_for_selector(row)
                    # One of each tone a mark can have, beside those it has today.
                    page.eval_on_selector(row, "(row) => row.append(...['good', 'warn', 'bad', 'info', 'muted'].map((tone) => pill(tone, tone)))")
                    found[f"{name}, {theme}"] = page.evaluate(CONTRAST, f"{row} .pill")
            return found
        for where, marks in self.browse(look, "#pipeline/ready").items():
            self.assertGreaterEqual(len(marks), 5, where)
            for words, contrast in marks:
                with self.subTest(where, mark=words):
                    self.assertGreaterEqual(round(contrast, 2), 4.5)


if __name__ == "__main__":
    unittest.main()
