"""What a stage page does once you've said what happened to a job: a slip can be undone there as it can in the panel, and
the message says which application it was (#877)."""
import support

import test_announce
from pyrite import store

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
