"""What a stage page does once you've said what happened to a job: a slip can be undone there as it can in the panel, and
the message says which application it was (#877). On Ready to send, the next draft is shown from its name, never at the
last one's I applied (#876)."""
import support

import test_announce
from pyrite import server, store

assert support  # imported first, for the throwaway workspace

STAGES = ("waiting", "replied", "interviewing", "offer", "ready", "tailoring")
# Presses every button on a page, each on the page as it was first drawn, with nothing sent: what each would send that
# moves its job, and what its message says and offers.
PRESS = """async (slug) => {
  const kept = structuredClone(state);
  const sent = [], said = [];
  const real = { api, toast, refresh, openJob, showTab, startRun };
  api = (path, body) => { if (body) sent.push(body); return body ? Promise.resolve({}) : new Promise(() => {}); };
  toast = (text, undo) => said.push([text, Boolean(undo)]);
  refresh = openJob = startRun = async () => {};
  const buttons = () => [...document.querySelectorAll("#stage-page button")].filter((b) => !b.closest(".stage-switcher, .stage-crumb") && !b.classList.contains("stage-open"));
  const found = [];
  const draw = () => { state = structuredClone(kept); drafts.clear(); delete stageMemos[slug]; stageAt = slug; $("view-stage").hidden = false; renderStage(true); };
  draw();
  const many = buttons().length;
  for (let n = 0; n < many; n += 1) {
    draw();
    const button = buttons()[n];
    const label = button.textContent;
    sent.length = said.length = 0;
    button.click();
    const asks = document.querySelector("dialog.applied-question");
    if (asks) {
      const shut = new Promise((done) => asks.addEventListener("close", done));
      asks.querySelector("[type=submit]").click();
      await shut;
    }
    await new Promise((done) => setTimeout(done, 0));
    await new Promise((done) => setTimeout(done, 0));
    const move = sent.find((b) => ["status", "heard_back", "accept", "reopen", "tailor_next"].includes(b.action));
    if (move) found.push([label, ...(said[0] || ["", false])]);
  }
  ({ api, toast, refresh, openJob, showTab, startRun } = real);
  state = kept;
  return found;
}"""


class EveryStatusButton(test_announce.InTheBrowser):
    def filled(self, twice):
        sent = {"applied_at": store.now(), "title": "Controls Engineer"}
        for status in ("applied", "responded", "interviewing", "offer", "ready", "shortlisted"):
            self.add(source_id=status, company=f"Brightwater {status}", status=status, **{**sent, **({"applied_at": None} if status in ("ready", "shortlisted") else {})})
            if twice:
                self.add(source_id=f"{status}-2", company=f"brightwater {status} ", status="rejected", **{**sent, "title": "Firmware Engineer"})
        self.conn.commit()

    def pressed(self):
        def look(page):
            page.wait_for_selector("#orders li")
            return {slug: page.evaluate(PRESS, slug) for slug in STAGES}
        return self.browse(look, "#todo")

    def test_each_offers_undo_and_names_the_title_only_where_its_needed(self):
        self.filled(twice=False)
        found = self.pressed()
        self.assertEqual({slug: sorted({label for label, *_ in buttons}) for slug, buttons in found.items()}, {
            "waiting": ["Ghosted", "Got a reply", "Interview", "Rejected", "Rejected, but encouraged", "Withdraw"],
            "replied": ["Interview", "Offer", "Rejected", "Rejected, but encouraged", "Withdraw"],
            "interviewing": ["Offer", "Rejected", "Rejected, but encouraged", "Withdraw"],
            "offer": ["Accept", "Decline"],
            "ready": ["I applied", "Pass"],
            "tailoring": ["Pass"]})
        for slug, buttons in found.items():
            for label, said, undo in buttons:
                with self.subTest(slug=slug, button=label):
                    self.assertTrue(undo)
                    self.assertIn("Brightwater", said)
                    if label != "Pass":  # Which names the title whatever else is there, as it always has.
                        self.assertNotIn("Controls Engineer", said)

    def test_with_two_applications_there_the_message_says_which(self):
        self.filled(twice=True)
        for slug, buttons in self.pressed().items():
            for label, said, _undo in buttons:
                with self.subTest(slug=slug, button=label):
                    self.assertIn("Controls Engineer", said)

    def test_once_an_offer_is_taken_each_it_closes_offers_undo(self):
        self.filled(twice=False)
        taken = self.conn.execute("SELECT id FROM jobs WHERE status = 'offer'").fetchone()[0]
        store.set_status(self.conn, taken, "accepted")
        self.conn.commit()
        found = {label: undo for label, _said, undo in self.pressed()["offer"]}
        self.assertEqual(found, {"Reopen as an offer": True, "Withdraw": True})

    def test_undo_on_the_page_puts_it_back(self):
        job = self.add(source_id="m", company="Marlow Packaging", title="Controls Engineer", status="applied", applied_at=store.now())
        self.conn.commit()

        def look(page):
            page.click("#stage-page button:text-is('Update status')")
            page.click("#stage-page button:text-is('Ghosted')")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#stage-page .waiting-row")
            return page.locator("#toast").is_visible()
        self.assertFalse(self.browse(look, "#pipeline/waiting"))
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")


class NextOnTheDesk(test_announce.InTheBrowser):
    """After I applied or Pass on the desk, the next draft's name is in view and has focus, before the server has even
    answered with the new state, so a second press can't reach its I applied."""
    AT = """() => {
      const el = document.activeElement, box = el.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + 5, box.top + 5);
      return { text: el.textContent, seen: box.top >= 0 && box.bottom <= innerHeight && (el === top || el.contains(top)), stops: document.querySelectorAll(".ready-holds").length };
    }"""

    def drafts(self, names):
        for n, name in enumerate(names):
            self.add(source_id=name, company=name, title="Controls Engineer", status="ready", fit="strong", score=90 - n, location="Madison, WI",
                     comp="$140,000 - $175,000", fit_reason="Motion control and embedded C, as the last two roles were.")
        self.conn.commit()

    def after(self, button, width, height):
        def look(page):
            page.wait_for_selector("#stage-page .ready-desk")
            applied = page.locator("#stage-page .ready-desk button", has_text=button).first
            applied.scroll_into_view_if_needed()
            page.evaluate("() => scrollTo(0, scrollY + 200)")
            page.evaluate("() => { window.realRefresh = refresh; refresh = () => new Promise(() => {}); }")
            applied.click()
            if button == "I applied":
                page.keyboard.press("Enter")  # The question comes up with Record it in hand.
            page.wait_for_selector("#toast:not([hidden])")
            before = page.evaluate(self.AT)
            page.evaluate("async () => { refresh = realRefresh; await refresh(); }")
            return before, page.evaluate(self.AT)
        return self.browse(look, "#pipeline/ready", width=width, height=height)

    def test_the_new_jobs_name_has_focus_and_is_in_view(self):
        for width, height in ((1366, 768), (390, 844)):
            for button in ("I applied", "Pass"):
                with self.subTest(width=width, button=button):
                    self.conn.execute("DELETE FROM events")
                    self.conn.execute("DELETE FROM jobs")
                    self.drafts(("Halcyon", "Kestrel", "Quill"))
                    for at in self.after(button, width, height):
                        self.assertIn("Kestrel", at["text"])
                        self.assertTrue(at["text"].endswith("Controls Engineer"), at)
                        self.assertTrue(at["seen"], at)

    def test_with_none_left_focus_goes_to_the_empty_line(self):
        for button in ("I applied", "Pass"):
            with self.subTest(button):
                self.conn.execute("DELETE FROM events")
                self.conn.execute("DELETE FROM jobs")
                self.drafts(("Halcyon",))
                for at in self.after(button, 1366, 768):
                    self.assertEqual((at["text"], at["seen"]), ("Nothing to send. A draft comes here once it passes the assay.", True))

    def test_undone_its_back_on_the_desk(self):
        self.drafts(("Halcyon", "Kestrel"))

        def look(page):
            support.i_applied(page, "#stage-page .ready-desk button:text-is('I applied')")
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Kestrel']")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Halcyon']")
        self.browse(look, "#pipeline/ready")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status = 'ready'").fetchone()[0], 2)
        self.assertTrue(server.build_state(self.conn, self.cfg)["stats"]["to_send"])
