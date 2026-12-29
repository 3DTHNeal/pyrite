"""What's typed under Add your own, in Settings › Relocation, and in Add a posting: it outlives whatever is drawn round it,
the browser asks before it goes, and no reload comes by itself over it."""
from unittest import mock

from support import CFG, ClaudeRun, OnThePage, settled

from pyrite import options, relocate

CLOSING = "() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))"  # Whether closing the tab asks.
RESTARTED = """() => { pageServer = 'one'; return followRestart({ server: 'two' }); }"""  # Whether the page reloads onto it.
OWN = "input[placeholder='Transit district tax']"
RATE = "input[placeholder='1.5']"


class AddYourOwn(OnThePage, ClaudeRun):
    def setUp(self):
        super().setUp()
        self.own, self.named, self.research, self.refuse = [], [], None, ""

        def view():
            cfg = {"market": {"state": "Wisconsin"}, "relocation": {"own_local_taxes": self.own, "home_local_taxes": self.named}}
            return {**relocate.local_view(cfg), "version": "v", "editable": True, "research": self.research}

        def save(body):
            if self.refuse:
                raise ValueError(self.refuse)
            self.own, self.named = options._own_entries(body["own_local_taxes"]), body["home_local_taxes"]
            return view()

        def look_up(body):
            self.research = {"state": "running", "place": body["place"], "started_at": "2026-12-01T12:00:00+00:00"}
            return view()

        for name, stand_in in (("local_taxes_view", view), ("save_local_taxes", save), ("research_local_taxes", look_up)):
            patcher = mock.patch.object(options, name, side_effect=stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def typed(self, page):
        return page.input_value(OWN), page.input_value(RATE)

    def test_it_outlives_the_lookup_an_add_and_the_page_drawn_again(self):
        def look(page, _dialogs):
            seen = {}
            page.wait_for_selector(OWN)
            page.clock.install()
            page.fill("input[aria-label='Where you live, for the lookup']", "Madison, WI")
            page.click("text=Look up with Claude")
            page.wait_for_selector("text=Looking up Madison, WI")
            page.fill(RATE, "0.8")
            page.click(OWN)
            page.keyboard.type("Transit ")
            with page.expect_response("**/api/settings/local-taxes"):
                page.clock.run_for(5100)
            page.keyboard.type("tax")  # The keyboard never left it.
            seen["while it looks"] = self.typed(page)
            self.research = {"state": "done", "report": {"place": "Madison, WI", "generated_at": "2026-12-01T12:05:00+00:00", "none_found": True,
                                                        "taxes": [], "sources": []}}
            with page.expect_response("**/api/settings/local-taxes"):
                page.clock.run_for(5100)
            page.wait_for_selector("text=Claude found no local tax")
            seen["once it ends"] = self.typed(page)
            page.fill("input[aria-label=\"Search Pyrite's local taxes\"]", "philadelphia")
            page.locator(".local-taxes button:text-is('Add')").first.click()
            page.wait_for_selector(".local-taxes button:text-is('Remove')")
            seen["after an Add"] = self.typed(page)
            page.evaluate("() => { location.hash = '#todo'; }")
            page.wait_for_selector("#view-todo:not([hidden])")
            page.evaluate("() => { location.hash = '#settings/relocation'; }")
            page.wait_for_selector(OWN)
            seen["back on the page"] = self.typed(page)
            seen["asks"] = page.evaluate(CLOSING), page.evaluate(RESTARTED)
            return seen

        seen = self.on_page(look, "#settings/relocation")
        asks = seen.pop("asks")
        self.assertEqual(seen, dict.fromkeys(seen, ("Transit tax", "0.8")))
        self.assertEqual(asks, (True, False))

    def test_added_it_is_unsaved_no_more_and_refused_it_stays(self):
        def look(page, _dialogs):
            page.wait_for_selector(OWN)
            page.fill(OWN, "Transit tax")
            page.fill(RATE, "80")
            self.refuse = "Transit tax: rate is too high."
            page.click("text=Add my own")
            page.wait_for_selector(f".local-taxes .error:has-text('{self.refuse}')")
            kept = self.typed(page), page.evaluate(CLOSING)
            self.refuse = ""
            page.fill(RATE, "0.8")
            page.click("text=Add my own")
            page.wait_for_selector(".local-taxes strong:text-is('Transit tax')")
            page.wait_for_function("() => !unsavedWork()")
            return kept, self.typed(page), page.evaluate(CLOSING), page.inner_text(".local-taxes .error")

        kept, after, asks, error = self.on_page(look, "#settings/relocation")
        self.assertEqual((kept, after, asks, error), ((("Transit tax", "80"), True), ("", ""), False, ""))
        self.assertEqual([(entry["name"], entry["rate"]) for entry in self.own], [("Transit tax", 0.8)])


class AddAPosting(OnThePage, ClaudeRun):
    def test_its_text_is_asked_about_and_holds_a_reload_until_its_added(self):
        def look(page, _dialogs):
            settled(page)
            asks = [page.evaluate(CLOSING)]
            page.click("#add-open")
            page.fill("#add-description", "Firmware for motor controllers.")
            asks.append(page.evaluate(CLOSING))
            page.keyboard.press("Escape")
            asks.append((page.evaluate(CLOSING), page.evaluate(RESTARTED)))
            page.click("#add-open")
            kept = page.input_value("#add-description")
            page.fill("#add-company", "Contoso")
            page.fill("#add-title", "Firmware Engineer")
            page.click("#add-save")
            page.wait_for_selector("#add-dialog", state="hidden")
            settled(page)
            asks.append(page.evaluate(CLOSING))
            return asks, kept

        self.assertEqual(self.on_page(look, "#radar", {**CFG}), ([False, True, (True, False), False], "Firmware for motor controllers."))
