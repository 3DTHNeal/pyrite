"""What a screen reader calls things (#591): counts apart from the words beside them, a status line that speaks only at
news, a verdict that's a heading in a panel named by its job, a way past the rail, a title that says the view, and a
name on each dialog and fold. The names are Chromium's own, from its accessibility tree."""
import json

import support
import test_announce

from pyrite import store

assert support  # imported first, for the throwaway workspace


def names(page) -> list[tuple[str, str]]:
    """Each thing on the page a screen reader would meet, as its role and its name."""
    tree = page.context.new_cdp_session(page).send("Accessibility.getFullAXTree")["nodes"]
    return [(node["role"]["value"], (node.get("name") or {}).get("value", "")) for node in tree if not node.get("ignored")]


class Names(test_announce.InTheBrowser):
    def setUp(self):
        super().setUp()
        for n, (name, status) in enumerate([("Alder", "ready"), ("Birch", "ready"), ("Cedar", "applied")]):
            self.add(status=status, source_id=f"n{n}", company=name, title="Firmware Engineer", description="A posting.",
                     applied_at=store.now() if status == "applied" else None)
        self.conn.commit()

    def page(self, steps, address: str = "", ready: str = "#orders .order", **size):
        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector(ready)
            return steps(page)
        return self.browse(look, address, **size)

    def test_counts_on_to_do_and_the_rail_are_apart_from_their_words(self):
        def steps(page):
            page.evaluate("""() => { state.orders.push({ kind: "Finish setup", badge: "setup", text: "a", tab: "profile" }, { kind: "Finish setup", badge: "setup", text: "b", tab: "profile" });
              state.inbox = [{ kind: "Send", cause: "Drafts that passed.", open_up_to: 9, orders: [{ kind: "Send", job_id: 1, text: "Alder: a", detail: "" }, { kind: "Send", job_id: 2, text: "Birch: b", detail: "" }] },
                { kind: "Finish setup", cause: "What's left.", open_up_to: 1, orders: [{ kind: "Finish setup", text: "a", tab: "profile" }, { kind: "Finish setup", text: "b", tab: "profile" }] }];
              render(); }""")
            return [name for role, name in names(page) if role == "button"], page.evaluate("() => todoCounts().now")
        said, now = self.page(steps)
        self.assertIn("Send, 2: Drafts that passed.", said)
        self.assertIn("Finish setup, 2 things to do. What's left.", said)
        self.assertIn(f"To do, {now}, and 2 setup items under Finish setup", said)
        self.assertIn("Ready to send, 2", said)
        for name in said:
            self.assertNotRegex(name, r"[a-z]\d|\s,|\b(\d+) \1\b")

    def test_the_status_line_speaks_at_news_and_not_at_the_clock(self):
        def steps(page):
            page.wait_for_function("() => !keptAt")
            page.evaluate("""() => { state.last_run = { finished_at: new Date(Date.now() - 5 * 60e3).toISOString(), stats: {} };
              state.tasks = {}; renderStatus(); window.saidLog = []; }""")
            page.wait_for_timeout(100)
            heard = []
            for change in ("", "state.last_run.finished_at = new Date(Date.now() - 9 * 60e3).toISOString();", "state.paused = { until: null };"):
                page.evaluate(f"() => {{ window.saidLog = []; {change} renderStatus(); }}")
                page.wait_for_timeout(80)
                heard.append(page.evaluate("() => window.saidLog"))
            return heard, page.locator("#status-text").inner_text()
        heard, shown = self.page(steps)
        self.assertEqual(heard[:2], [[], []])
        self.assertEqual(heard[2], [shown])
        self.assertIn("9m ago", shown)

    def test_the_panel_is_named_by_its_job_and_its_verdict_is_a_heading(self):
        job = self.drafted()
        self.conn.execute("UPDATE jobs SET check_result = ?, status = 'needs_fix' WHERE id = ?",
                          (json.dumps({"ok": False, "errors": ["Resume has numbers not in the fact bank: 5"], "warnings": []}), job))
        self.conn.commit()

        def steps(page):
            self.open_panel(page, "Documents")
            page.evaluate("() => { document.querySelector('#drawer details.more').open = true; }")
            return names(page)
        said = self.page(steps, f"#job-{job}", "#drawer:not([hidden]) .job-number")
        self.assertIn(("dialog", f"{support.LETTER_ROLE[1]}, {support.LETTER_ROLE[0]}"), said)
        self.assertIn(("heading", "The assay blocked this draft"), said)
        self.assertIn("More actions", [name for _role, name in said])
        self.assertNotIn("Job details", [name for _role, name in said])

    def test_the_folds_and_dialogs_have_names(self):
        job = self.job("interviewing", source_id="z", applied_at=store.now())

        def steps(page):
            fold = page.locator("#drawer details.add-round").get_attribute("aria-label")
            page.keyboard.press("Escape")
            seen = []
            for dialog in ("add-dialog", "update-dialog", "setup-dialog"):
                page.evaluate("(id) => document.getElementById(id).showModal()", dialog)
                seen += [name for role, name in names(page) if role == "dialog"]
                page.evaluate("(id) => document.getElementById(id).close()", dialog)
            return fold, seen
        fold, seen = self.page(steps, f"#job-{job}", "#drawer:not([hidden]) .job-number")
        self.assertEqual(fold, "Add a round")
        self.assertEqual(seen, ["Add a posting", "Update Pyrite", "Make your workspace"])

    def test_the_first_tab_is_a_way_past_the_rail(self):
        def steps(page):
            page.keyboard.press("Tab")
            first = page.evaluate("() => [document.activeElement.textContent, document.activeElement.getBoundingClientRect().top >= 0]")
            page.keyboard.press("Enter")
            page.wait_for_timeout(120)
            on = page.evaluate("() => [document.activeElement.tagName, document.activeElement.textContent, location.hash]")
            page.keyboard.press("Tab")
            return first, on, page.evaluate("() => document.querySelector('main').contains(document.activeElement)")
        first, on, inside = self.page(steps, "#pipeline", "#board .card")
        self.assertEqual(first, ["Skip to main content", True])
        self.assertEqual(on, ["H2", "Pipeline", "#pipeline"])
        self.assertTrue(inside)

    def test_the_way_past_the_rail_isnt_reachable_behind_a_panel(self):
        job = self.job()

        def steps(page):
            return page.evaluate("() => { const skip = document.querySelector('.skip'); skip.focus(); return document.activeElement === skip; }")
        self.assertFalse(self.page(steps, f"#job-{job}", "#drawer:not([hidden]) .job-number"))

    def test_the_title_names_the_view_and_keeps_the_count(self):
        def steps(page):
            page.wait_for_function("() => !keptAt")
            now = page.evaluate("() => todoCounts().now")
            seen = {}
            for view in ("todo", "pipeline", "pipeline/ready", "help"):
                page.evaluate("(view) => showTab(view)", view)
                seen[view] = page.title()
            page.evaluate("() => { state.orders = []; render(); showTab('sources'); }")
            return now, seen, page.title()
        now, seen, clear = self.page(steps)
        self.assertGreater(now, 0)
        self.assertEqual(seen, {"todo": f"To do ({now}) · Pyrite", "pipeline": f"({now}) Pipeline · Pyrite",
                                "pipeline/ready": f"({now}) Ready to send · Pyrite", "help": f"({now}) Help · Pyrite"})
        self.assertEqual(clear, "Sources · Pyrite")
