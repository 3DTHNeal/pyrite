"""What a stage page does once you've said what happened to a job: a slip can be undone there as it can in the panel, and
the message says which application it was (#877). On Ready to send, the next draft is shown from its name, never at the
last one's I applied (#876), and a draft stays on the desk until you or its own status takes it off."""
import shutil
import unittest.mock as mock
from datetime import date, timedelta

import support

import test_announce
from pyrite import doctor, interviews, schedule, server, store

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


class NoInterviewingYet(test_announce.InTheBrowser):
    """Interviewing with no job at it: a round booked on one at an earlier stage is said, and not that there's none."""

    def said(self, *booked):
        for table in ("rounds", "events", "jobs"):
            self.conn.execute(f"DELETE FROM {table}")
        for at, (company, status, days) in enumerate(booked):
            job = self.add(source_id=f"r{at}", company=company, status=status, applied_at=store.now())
            if days is not None:
                interviews.add_round(self.conn, job, {"at": (date.today() + timedelta(days=days)).isoformat(), "kind": "phone_screen"})
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#stage-page .stage-head")
            return page.locator("#stage-page").inner_text()
        return self.browse(look, "#pipeline/interviewing")

    def test_a_round_booked_at_an_earlier_stage_is_named(self):
        one = self.said(("Fabrikam", "applied", 1), ("Contoso", "applied", None))
        self.assertIn("Fabrikam has a round booked and is at Waiting to hear. Log Interview on it and it comes here.", one)
        self.assertNotIn("No interviews in progress", one)
        two = self.said(("Fabrikam", "applied", 1), ("Contoso", "responded", 2))
        self.assertIn("2 jobs at earlier stages have a round booked: ", two)
        self.assertIn("Fabrikam", two)
        self.assertIn("Contoso", two)

    def test_with_none_to_come_there_are_none(self):
        for booked in ((), (("Fabrikam", "applied", -1),), (("Fabrikam", "rejected", 1),)):
            with self.subTest(booked=booked):
                self.assertIn("No interviews in progress.", self.said(*booked))


class CheckMailAndBoards(test_announce.InTheBrowser):
    """Check mail and boards on Waiting to hear starts the run Check boards now does, so it says the same of what that uses."""

    def titles(self, source):
        self.add(status="applied", applied_at=store.now())
        self.conn.commit()
        self.cfg = {**support.CFG, "inbox": {"source": source}}

        def look(page):
            page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked")
            page.wait_for_selector("#stage-page button:text-is('Check mail and boards')")
            return page.evaluate("""() => [document.getElementById("run-sweep"),
              [...document.querySelectorAll("#stage-page button")].find((b) => b.textContent === "Check mail and boards")].map((b) => b.title)""")
        return self.browse(look, "#pipeline/waiting")

    def test_with_gmail_it_says_the_check_uses_your_claude_plan(self):
        top, waiting = self.titles("gmail")
        self.assertIn("uses your Claude plan", waiting)
        self.assertEqual(waiting, top)

    def test_the_schedule_in_settings_says_it_by_the_way_mail_is_read_now(self):
        runs = [{**{key: run[key] for key in ("id", "label", "default", "does")}, "set": False, "time": None, "elsewhere": []} for run in schedule.RUNS]
        found = {"available": True, "why_not": "", "runs": runs, "scheduler": "systemd", "note": "Each runs as you."}

        def look(page):
            page.wait_for_selector(".schedule-run")
            return page.locator(".schedule-run .hint").all_inner_texts()
        for source, uses, never in (("gmail", "uses your Claude plan", "It uses no AI."), ("imap", "It uses no AI.", "Claude")):
            with self.subTest(source=source), mock.patch.object(schedule, "view", return_value=found):
                self.cfg = {**support.CFG, "inbox": {"source": source}}
                board, daily = self.browse(look, "#settings/run")
                self.assertTrue(board.startswith("Reads the job boards, then checks mail for replies. "), board)
                self.assertIn(uses, board)
                self.assertNotIn(never, board)
                self.assertEqual(daily, schedule.BY_ID["run"]["does"])
        # And the scheduler, which keeps what it was given when mail is read another way, isn't told either.
        self.assertNotIn("AI", schedule.BY_ID["pan"]["does"])

    def test_with_imap_it_says_no_ai(self):
        top, waiting = self.titles("imap")
        self.assertIn("No AI", waiting)
        self.assertNotIn("Claude", waiting)
        self.assertEqual(waiting, top)


class MailNotReadYet(test_announce.InTheBrowser):
    """Before a check has read mail the way it's read now, as after a change from one way to the other, Waiting to hear says
    it hasn't been read yet, and that Pyrite isn't reading it only when no way is set up."""

    def line(self, source, set_up):
        for table in ("events", "jobs", "source_status"):
            self.conn.execute(f"DELETE FROM {table}")
        self.add(status="applied", applied_at=store.now())
        self.conn.execute("INSERT OR REPLACE INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) VALUES (?, 'Mail', ?, ?, '', 1)",
                          ("inbox:imap" if source == "gmail" else "inbox:gmail", store.now(), store.now()))
        self.conn.commit()
        self.cfg = {**support.CFG, "inbox": {"source": source}}

        def look(page):
            page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked")
            return page.text_content(".waiting-mail-line")
        with mock.patch.object(doctor, "mail_check", return_value={"ok": True if set_up else None, "what": "Mail", "for": ""}):
            return self.browse(look, "#pipeline/waiting")

    def test_it_says_which(self):
        for source, set_up in (("gmail", True), ("imap", True), ("imap", False)):
            with self.subTest(source=source, set_up=set_up):
                self.assertIn("Mail hasn't been read yet." if set_up else "Pyrite isn't reading your mail", self.line(source, set_up))


class TailorThisOneFirst(test_announce.InTheBrowser):
    """The job goes to the front of the line and focus goes with it. Focus went to whichever button was next, often on a
    blocked draft's card at the side (#741)."""

    def test_focus_stays_with_the_job_moved(self):
        for n, (status, fit) in enumerate((("shortlisted", "strong"), ("shortlisted", "strong"), ("shortlisted", "good"), ("needs_fix", "good"),
                                           ("needs_fix", "stretch"))):
            self.add(source_id=str(n), company=f"Quillmesh {n}", title="Controls Engineer", status=status, fit=fit, score=90 - n)
        # Your pick already, for the same employer's fit and a better score than the one asked for next.
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE source_id = '0'")
        self.conn.commit()

        def look(page):
            page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt && stateDrawn === stateAsked")
            found = {}
            for company, button in (("Quillmesh 2", ".tailoring-item button"), ("Quillmesh 4", ".tailoring-fix button")):
                page.locator(f"{button}[aria-label^='Tailor this one first: {company},']").press("Enter")
                page.wait_for_function("(name) => document.querySelector('.tailoring-item .tailoring-co').textContent === name", arg=company)
                support.settled(page)
                found[company] = page.evaluate("""() => { const on = document.activeElement, row = on.closest('.tailoring-item, .tailoring-fix');
                  return row ? row.querySelector('.tailoring-co').textContent : on.tagName; }""")
            return found
        self.assertEqual(self.browse(look, "#pipeline/tailoring"), {"Quillmesh 2": "Quillmesh 2", "Quillmesh 4": "Quillmesh 4"})


class ReadyDrafts(test_announce.InTheBrowser):
    def drafts(self, names):
        for n, name in enumerate(names):
            self.add(source_id=name, company=name, title="Controls Engineer", status="ready", fit="strong", score=90 - n, location="Madison, WI",
                     comp="$140,000 - $175,000", fit_reason="Motion control and embedded C, as the last two roles were.")
        self.conn.commit()


class NextOnTheDesk(ReadyDrafts):
    """After I applied or Pass on the desk, the next draft's name is in view and has focus, before the server has even
    answered with the new state, so a second press can't reach its I applied."""
    AT = """() => {
      const el = document.activeElement, box = el.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + 5, box.top + 5);
      return { text: el.textContent, seen: box.top >= 0 && box.bottom <= innerHeight && (el === top || el.contains(top)), stops: document.querySelectorAll(".ready-holds").length };
    }"""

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


class AppliedWithNoAnswer(ReadyDrafts):
    """I applied, pressed as the connection goes, may have been recorded or not, and the page can't know which (#734)."""
    UNSURE = "Pyrite didn't answer, so this may not be recorded. Look at the job once it's back."

    def test_it_says_it_may_not_be_recorded_wherever_its_pressed(self):
        other = self.add(source_id="other", company="Kestrel", status="shortlisted")
        self.drafts(("Halcyon",))
        job = self.conn.execute("SELECT id FROM jobs WHERE company = 'Halcyon'").fetchone()[0]

        def look(page):
            def lost(route):
                if recorded:
                    route.fetch()  # The server hears it, and its answer is what's lost.
                route.abort()
            page.route("**/api/job/*/action", lost)
            recorded = False
            support.i_applied(page, "#stage-page .ready-desk button:text-is('I applied')")
            page.wait_for_selector("#toast:not([hidden])")
            desk = page.inner_text("#toast")
            page.evaluate("(id) => openJob(id)", other)
            page.click("#drawer .job-actions details.more summary")
            page.click("#drawer button:text-is('I applied without a draft')")
            page.click("#drawer .applied-form button:text-is('Record it')")
            page.wait_for_function("() => document.querySelector('#drawer .applied-form .error').textContent")
            without = page.inner_text("#drawer .applied-form .error")
            recorded = True
            page.evaluate("(id) => openJob(id)", job)
            support.i_applied(page)
            page.wait_for_selector("#refresh-error .callout")
            return desk, without, page.inner_text("#refresh-error")
        desk, without, panel = self.browse(look, "#pipeline/ready")
        self.assertEqual(desk, f"Halcyon: {self.UNSURE}")
        self.assertEqual(without, self.UNSURE)
        self.assertIn(self.UNSURE, panel)
        self.assertNotIn("didn't go through", panel)
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")


class StaysOnTheDesk(ReadyDrafts):
    """The page looks at the server by itself each minute. The draft you're sending stays on the desk through it, whatever
    has become of the order, and one that can't stay is named with where it went."""
    DESK = """() => {
      const text = (at) => (document.querySelector(at)?.textContent || "").trim();
      const top = document.querySelector(".ready-desk-title h4")?.getBoundingClientRect();
      return { desk: text(".ready-desk-co"), gone: text(".ready-gone"), why: text(".ready-main .stage-hint"), empty: text("#stage-page .empty-state"),
               line: [...document.querySelectorAll(".ready-pick-co")].map((el) => el.textContent), on: text(".ready-pick.on .ready-pick-co"),
               ticks: [...document.querySelectorAll(".ready-checklist input")].map((el) => el.checked), scroll: scrollY,
               seen: Boolean(top) && top.top >= 0 && top.bottom <= innerHeight, focus: document.activeElement.textContent.slice(0, 200) };
    }"""
    NAMES = ("Halcyon", "Kestrel", "Quill")

    def elsewhere(self, sql, *args):
        """A change this page didn't make: a board check's, a run's or another window's."""
        self.conn.execute(sql, args)
        self.conn.commit()

    def seen(self, act, width=1366, height=768, names=NAMES):
        self.conn.execute("DELETE FROM events")
        self.conn.execute("DELETE FROM jobs")
        self.drafts(names)

        def look(page):
            page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt")
            page.wait_for_selector("#stage-page .ready-desk")
            return act(page)
        return self.browse(look, "#pipeline/ready", width=width, height=height)

    def test_a_refresh_changes_the_line_and_never_the_desk(self):
        def act(page):
            page.locator(".ready-checklist input").nth(1).check()
            before = page.evaluate(self.DESK)
            self.elsewhere("UPDATE jobs SET score = 99 WHERE company = 'Quill'")
            page.evaluate("look()")
            moved = page.evaluate(self.DESK)
            page.evaluate("look()")
            again = page.evaluate(self.DESK)
            page.click(".ready-back")
            picked = page.evaluate(self.DESK)
            page.click(".ready-pick:has-text('Halcyon')")
            return before, moved, again, picked, page.evaluate(self.DESK)
        for width, height in ((1366, 768), (390, 844)):
            with self.subTest(width=width):
                before, moved, again, picked, back = self.seen(act, width, height)
                self.assertEqual((before["desk"], before["line"]), ("Halcyon", ["Halcyon", "Kestrel", "Quill"]))
                for now in (moved, again):
                    self.assertEqual((now["desk"], now["on"], now["line"]), ("Halcyon", "Halcyon", ["Quill", "Halcyon", "Kestrel"]))
                    self.assertEqual((now["ticks"], now["scroll"], now["gone"]), (before["ticks"], before["scroll"], ""))
                    self.assertIn("Number 2 in line, which puts Quill first.", now["why"])
                self.assertEqual((picked["desk"], any(picked["ticks"])), ("Quill", False))
                self.assertEqual((back["desk"], back["ticks"]), ("Halcyon", before["ticks"]))

    def test_one_that_changed_or_came_down_stays_and_says_so(self):
        def act(page):
            self.elsewhere("UPDATE jobs SET posting_closed_at = ? WHERE company = 'Halcyon'", store.now())
            page.evaluate("look()")
            return page.evaluate(self.DESK), page.text_content(".ready-held strong")
        now, said = self.seen(act)
        self.assertEqual((now["desk"], now["gone"], said), ("Halcyon", "", "The posting came down"))

    def test_one_that_left_is_named_with_where_it_went_and_the_next_is_shown_from_its_name(self):
        closed = "UPDATE jobs SET status = 'passed' WHERE company = 'Halcyon'"
        for name, sql, said in (
                ("sent in another window", "UPDATE jobs SET status = 'applied', applied_at = '2026-12-01T09:00:00+00:00' WHERE company = 'Halcyon'",
                 "Halcyon: Controls Engineer left the desk. It's now Waiting to hear."),
                ("blocked", "UPDATE jobs SET status = 'needs_fix' WHERE company = 'Halcyon'",
                 "Halcyon: Controls Engineer left the desk. It's now Being tailored, blocked by the assay."),
                ("to be written again", "UPDATE jobs SET status = 'shortlisted' WHERE company = 'Halcyon'",
                 "Halcyon: Controls Engineer left the desk. It's now Being tailored."),
                ("passed", closed, "Halcyon: Controls Engineer left the desk. It's now Passed: Its deadline passed."),
                ("passed with no reason given", closed, "Halcyon: Controls Engineer left the desk. It's now Passed."),
                ("removed", "DELETE FROM jobs WHERE company = 'Halcyon'", "Halcyon: Controls Engineer left the desk. It's no longer in Pyrite.")):
            for width, height in ((1366, 768), (390, 844)):
                with self.subTest(name, width=width):
                    def act(page, sql=sql, name=name):
                        page.locator(".ready-checklist input").nth(1).check()
                        page.locator(".ready-desk button:text-is('Pass')").focus()
                        if name == "passed":
                            self.elsewhere("INSERT INTO events (job_id, ts, kind, detail) SELECT id, ?, 'passed', 'Its deadline passed.' FROM jobs WHERE company = 'Halcyon'", store.now())
                        self.elsewhere(sql)
                        page.evaluate("look()")
                        now = page.evaluate(self.DESK)
                        page.evaluate("look()")
                        still = page.evaluate(self.DESK)
                        page.click(".ready-pick:has-text('Quill')")
                        return now, still, page.evaluate(self.DESK)
                    now, still, picked = self.seen(act, width, height)
                    self.assertEqual((now["desk"], now["gone"], any(now["ticks"])), ("Kestrel", said, False))
                    self.assertTrue(now["seen"], now)
                    self.assertTrue(now["focus"].startswith("Kestrel"), now)
                    self.assertEqual((still["desk"], still["gone"]), ("Kestrel", said))
                    self.assertEqual((picked["desk"], picked["gone"]), ("Quill", ""))

    def test_the_last_one_to_leave_is_named_too(self):
        def act(page):
            self.elsewhere("UPDATE jobs SET status = 'needs_fix'")
            page.evaluate("look()")
            return page.evaluate(self.DESK)["empty"]
        self.assertEqual(self.seen(act, names=("Halcyon",)), "Halcyon: Controls Engineer left the desk. It's now Being tailored, blocked by the "
                         "assay. Nothing to send. A draft comes here once it passes the assay.")

    def test_what_you_sent_yourself_isnt_said_again_and_comes_back_only_by_your_undo(self):
        def act(page):
            support.i_applied(page, "#stage-page .ready-desk button:text-is('I applied')")
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Kestrel']")
            page.wait_for_function("() => stateDrawn === stateAsked")
            page.evaluate("look()")
            sent = page.evaluate(self.DESK)
            # Another window reopens it, while Kestrel's form is being filled in.
            self.elsewhere("UPDATE jobs SET status = 'ready', applied_at = NULL WHERE company = 'Halcyon'")
            page.evaluate("look()")
            return sent, page.evaluate(self.DESK)
        sent, back = self.seen(act)
        self.assertEqual((sent["desk"], sent["gone"]), ("Kestrel", ""))
        self.assertEqual((back["desk"], back["line"], back["gone"]), ("Kestrel", ["Halcyon", "Kestrel", "Quill"], ""))

    def test_with_its_panel_open_the_next_is_at_its_name_when_the_panel_closes(self):
        def act(page):
            page.click(".ready-desk button:text-is('Open job panel')")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.evaluate("scrollTo(0, 900)")
            page.locator("#drawer .job-actions button:text-is('Pass')").click()
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Kestrel']", state="attached")
            page.wait_for_function("() => stateDrawn === stateAsked")
            page.keyboard.press("Escape")
            return page.evaluate(self.DESK)
        for width, height in ((1366, 600), (390, 844)):
            with self.subTest(width=width):
                now = self.seen(act, width, height)
                self.assertEqual((now["desk"], now["gone"], now["seen"]), ("Kestrel", "", True), now)

    def test_undo_puts_a_pass_back_on_the_desk_too(self):
        def act(page):
            # As a real draft has it, which is how the server knows where a pass came from.
            self.elsewhere("INSERT INTO events (job_id, ts, kind) SELECT id, ?, 'ready' FROM jobs", store.now())
            page.click("#stage-page .ready-desk button:text-is('Pass')")
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Kestrel']")
            page.click("#toast button:text-is('Undo')")
            page.wait_for_selector("#stage-page .ready-desk[aria-label^='Halcyon']")
            page.evaluate("look()")
            return page.evaluate(self.DESK)
        now = self.seen(act)
        self.assertEqual((now["desk"], now["gone"]), ("Halcyon", ""))

    def test_the_copy_kept_from_last_time_doesnt_pick_for_you(self):
        # A page drawn from yesterday's state, until today's comes, starts with today's first in line.
        def act(page):
            self.elsewhere("UPDATE jobs SET score = 99 WHERE company = 'Quill'")
            page.reload()
            page.wait_for_function("() => typeof state !== 'undefined' && state && !keptAt")
            page.wait_for_selector("#stage-page .ready-desk")
            return page.evaluate(self.DESK)
        now = self.seen(act)
        self.assertEqual((now["desk"], now["gone"]), ("Quill", ""))


class NotSeenByTheLastCheck(ReadyDrafts):
    def test_the_mark_says_its_the_listing_that_wasnt_rechecked(self):
        """To do says each ready draft was checked again, by the fact check, so the board check's mark names the listing (#908)."""
        self.drafts(("Halcyon", "Quill"))

        def look(page):
            page.wait_for_selector(".ready-desk")
            page.evaluate("() => { state.jobs.forEach((job) => { job.unconfirmed = true; }); render(); }")
            desk = page.locator("#stage-page .ready-holds, #stage-page .ready-desk").all_inner_texts()
            return " ".join(desk), page.evaluate("() => freshnessPills(state.jobs[0]).map((mark) => mark.textContent)")
        desk, marks = self.browse(look, "#pipeline/ready")
        self.assertIn("Listing not rechecked", desk)
        self.assertEqual(marks, ["Listing not rechecked"])


class BeforeYouOpenIt(ReadyDrafts):
    """A draft nothing judged, and one whose notes say you're under a stated minimum, say so in the list (#944)."""

    def test_the_line_says_it_wasnt_judged_or_is_below_a_stated_minimum(self):
        self.drafts(("Halcyon", "Kestrel", "Quill"))
        folder = store.ROOT / "applications/2026-12-kestrel"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        (folder / "notes.md").write_text("## Gaps to prepare for\n\n1. **Ten years of robotics.** *Stated minimum.* The record has six.\n", encoding="utf-8")
        self.conn.execute("UPDATE jobs SET app_folder = 'applications/2026-12-kestrel' WHERE company = 'Kestrel'")
        self.conn.execute("UPDATE jobs SET fit = NULL, fit_reason = '' WHERE company = 'Quill'")
        self.conn.commit()

        def look(page):
            page.wait_for_selector(".ready-pick.on")
            lines = {name: page.inner_text(f".ready-pick:has-text('{name}')") for name in ("Halcyon", "Kestrel", "Quill")}
            return lines, page.get_attribute(".ready-pick .pill:has-text('Below a stated minimum')", "title"), page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth")
        for width, height in ((1366, 768), (390, 844)):
            with self.subTest(width=width):
                lines, title, fits = self.browse(look, "#pipeline/ready", width=width, height=height)
                self.assertEqual({name: ("Not judged" in said, "Below a stated minimum" in said) for name, said in lines.items()},
                                 {"Halcyon": (False, False), "Kestrel": (False, True), "Quill": (True, False)})
                self.assertIn("Ten years of robotics", title)
                self.assertTrue(fits)


class ClosedToYou(ReadyDrafts):
    """A draft whose posting is open only to people elsewhere says so wherever it's listed, and never says Remote (Remote -
    TX, read from Madison, WI)."""

    def test_the_list_the_desk_the_card_the_panel_and_to_do_say_the_same(self):
        self.drafts(("Halcyon", "Quill"))
        self.conn.execute("UPDATE jobs SET location = 'Remote - TX', location_kind = 'remote', score = 99 WHERE company = 'Quill'")
        self.conn.commit()
        quill = self.conn.execute("SELECT id FROM jobs WHERE company = 'Quill'").fetchone()[0]

        def look(page):
            page.wait_for_selector(".ready-pick.on")
            first = page.inner_text(".ready-desk-co")
            note = page.inner_text(".ready-picker .stage-hint")
            page.click(".ready-pick:has-text('Quill')")
            said = {"list": page.inner_text(".ready-pick.on"), "desk": page.inner_text(".ready-desk-head"), "why": page.inner_text(".ready-main .stage-hint")}
            title = page.get_attribute(".ready-desk-head .pill:has-text('Outside your area')", "title")
            wide = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.goto(page.url.split("#")[0] + "#pipeline")
            said["card"] = page.inner_text(f".card[data-id='{quill}']")
            page.goto(page.url.split("#")[0] + "#todo")
            said["to do"] = page.inner_text("#orders li:has-text('Quill')")
            page.goto(page.url.split("#")[0] + f"#job-{quill}")
            page.wait_for_selector("#drawer:not([hidden]) dl.facts")
            said["panel"] = page.inner_text("#drawer dl.facts")
            return first, note, said, title, wide
        for width, height in ((1366, 768), (390, 844)):
            with self.subTest(width=width):
                first, note, said, title, wide = self.browse(look, "#pipeline/ready", width=width, height=height)
                self.assertEqual((first, title, wide), ("Halcyon", "The posting gives its place as “Remote - TX”.", True))
                self.assertIn("Any closed to where you live go last.", note)
                self.assertIn("Quill is outside your area (Remote - TX).", said.pop("why"))
                for where, text in said.items():
                    self.assertIn("outside your area", text.lower(), where)
                    if where != "card":
                        self.assertIn("Remote - TX", text, where)
                    self.assertNotRegex(text, r"Remote(?! - TX)", where)
