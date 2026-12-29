"""What a job with an interview booked, or an offer with a day to answer by, asks of you: the same on To do, Waiting to
hear, the Pipeline card and the header's counts (#894, #810). And each thing to do is on To do once (#875)."""
import json
import unittest.mock as mock
from datetime import UTC, date, datetime, timedelta

import support
from support import CFG

import test_announce
from pyrite import gaps, interviews, offers, pagestate, server, store

assert support  # imported first, for the throwaway workspace

QUIET = CFG["run"]["quiet_days"]
FOLLOW_UP = ("Follow up", -3)
# Each case: its status, the days since it was sent, its next step and that step's day, and its rounds, as (days from
# today, at midnight or at any time, notes). Then what To do lists for it, its group on Waiting to hear, and which of
# the pills that ask for something its card has. A round that's over had set the next step, as one does.
ROUNDS = {
    "no round, not due": ("applied", 5, ("Follow up", 2), [], [], "", []),
    "no round, due": ("applied", 10, FOLLOW_UP, [], ["Follow up"], "due", ["Follow up"]),
    "no round, quiet": ("applied", QUIET + 4, ("", None), [], ["Gone quiet"], "quiet", ["Gone quiet"]),
    "no round, a step of your own is due": ("applied", 10, ("Send references", 0), [], ["Follow up"], "due", ["Next step due"]),
    "a round today": ("applied", 10, FOLLOW_UP, [(0, False, "")], ["Act now"], "", []),
    "a round in 3 days": ("applied", 10, FOLLOW_UP, [(3, False, "")], ["Upcoming"], "", []),
    "a round in 3 days, quiet": ("applied", QUIET + 4, FOLLOW_UP, [(3, False, "")], ["Upcoming"], "", []),
    "a round in 12 days, quiet": ("applied", QUIET + 4, FOLLOW_UP, [(12, False, "")], [], "", []),
    "a round in 3 days, a step of your own is due": ("applied", 10, ("Send references", 0), [(3, False, "")], ["Act now", "Upcoming"], "", ["Next step due"]),
    "a round in 3 days, just sent": ("applied", 2, ("Follow up", 5), [(3, False, "")], ["Upcoming"], "", []),
    "two rounds in a week": ("applied", QUIET + 4, FOLLOW_UP, [(2, False, ""), (5, False, "")], ["Upcoming", "Upcoming"], "", []),
    "one round over, another ahead": ("applied", QUIET + 4, FOLLOW_UP, [(-6, False, ""), (3, False, "")], ["Upcoming"], "", []),
    "a round over today": ("applied", QUIET + 4, FOLLOW_UP, [(0, True, "")], ["How it went"], "", []),
    "a round over yesterday": ("applied", 10, FOLLOW_UP, [(-1, False, "")], ["How it went"], "", []),
    "a round over 5 days ago": ("applied", 10, FOLLOW_UP, [(-5, False, "")], ["Follow up"], "due", ["Follow up"]),
    "a round over 5 days ago, quiet": ("applied", QUIET + 4, FOLLOW_UP, [(-5, False, "")], ["Gone quiet"], "quiet", ["Gone quiet"]),
    "a round written up": ("applied", QUIET + 4, FOLLOW_UP, [(-5, False, "Went well.")], [], "", []),
    "a round written up long ago": ("applied", QUIET * 2 + 4, FOLLOW_UP, [(-QUIET - 1, False, "Went well.")], ["Gone quiet"], "quiet", ["Gone quiet"]),
    "replied, a round in 3 days": ("responded", 10, ("", None), [(3, False, "")], ["Upcoming"], None, []),
    "replied, a round over 5 days ago": ("responded", 10, ("", None), [(-5, False, "")], ["Set a day"], None, []),
}
# Each case: the days until an offer's answer is due, its rounds, a next step of your own and its day, what To do lists
# for it, and whether the answer is the first thing on the list.
ANSWERS = {
    "8 days off": (8, [], None, [], False),
    "in a week": (7, [], None, ["Upcoming"], False),
    "tomorrow": (1, [], None, ["Upcoming"], True),
    "today": (0, [], None, ["Act now"], True),
    "3 days ago": (-3, [], None, ["Act now"], True),
    "tomorrow, with a round in 3 days": (1, [3], None, ["Upcoming", "Upcoming"], True),
    "tomorrow, with a round tomorrow": (1, [1], None, ["Upcoming", "Upcoming"], True),
    "today, with a round in 3 days": (0, [3], None, ["Act now", "Upcoming"], True),
    "3 days ago, with a round in 12 days": (-3, [12], None, ["Act now"], True),
    "in 5 days, with a step of your own in 2": (5, [], ("Ask for a higher base", 2), ["Upcoming", "Upcoming"], False),
    "in 12 days, with a step of your own and no day": (12, [], ("Ask for a higher base", None), [], False),
}
ASKING = ("Follow up", "Next step due", "Gone quiet", "Reach out")


class OneAnswer(test_announce.InTheBrowser):
    def day(self, days):
        return (date.today() + timedelta(days=days)).isoformat()

    def book(self, job, days, midnight=False, notes=""):
        """A round, booked ahead and then left to pass if its day has gone."""
        said = interviews.add_round(self.conn, job, {"at": self.day(max(days, 0)) + ("T00:00" if midnight else ""), "kind": "panel"})
        if days < 0:
            self.conn.execute("UPDATE rounds SET at = ? WHERE id = ?", (self.day(days), said))
            if store.get_job(self.conn, job)["next_action"] == "Panel":
                self.conn.execute("UPDATE jobs SET next_action_date = ? WHERE id = ?", (self.day(days), job))
        if notes:
            interviews.update_round(self.conn, job, said, {"notes": notes})

    def sent(self, name, status, ago, step, **kw):
        at = (datetime.now(UTC) - timedelta(days=ago)).isoformat(timespec="seconds")
        text, days = step
        return self.add(source_id=name, company=name, title="Controls Engineer", status=status, applied_at=at,
                        next_action=text, next_action_date=None if days is None else self.day(days), **kw)

    def shown(self):
        """The state, and what the page makes of it: each job's group on Waiting to hear and its card's asking pills."""
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#stage-page .waiting-page")
            return page.evaluate("""(asking) => {
              const { groups, rest } = waitingSplit({ state, jobs: state.jobs.filter((j) => j.status === "applied") });
              const at = {};
              for (const [kind, jobs] of Object.entries({ ...groups, "": rest })) for (const job of jobs) at[job.company] = kind;
              const pills = {};
              for (const job of state.jobs) pills[job.company] = cardMeta(job).map((el) => el.textContent).filter((text) => asking.includes(text));
              return { at, pills, lede: document.querySelector(".stage-lede").textContent };
            }""", list(ASKING))
        return server.build_state(self.conn, CFG), self.browse(look, "#pipeline/waiting")

    @staticmethod
    def kinds(state, job):
        return sorted(o["kind"] for o in state["orders"] if o["job_id"] == job)

    def test_no_page_chases_an_application_with_a_round_ahead(self):
        jobs = {}
        for name, (status, ago, step, rounds, *_) in ROUNDS.items():
            jobs[name] = self.sent(name, status, ago, step)
            for days, midnight, notes in rounds:
                self.book(jobs[name], days, midnight, notes)
        state, page = self.shown()
        for name, (*_, kinds, group, pills) in ROUNDS.items():
            with self.subTest(name):
                self.assertEqual(self.kinds(state, jobs[name]), sorted(kinds))
                self.assertEqual(page["at"].get(name), group)
                self.assertEqual(page["pills"][name], pills)
        listed = [o["kind"] for o in state["orders"]]
        self.assertEqual(state["stats"]["follow_ups"], listed.count("Follow up"))
        self.assertEqual(sum(group == "due" for group in page["at"].values()), listed.count("Follow up"))

    def test_an_offers_answer_has_its_own_item_whatever_else_is_booked(self):
        for name, (answer, rounds, own, kinds, leads) in ANSWERS.items():
            with self.subTest(name):
                for table in ("rounds", "events", "jobs"):
                    self.conn.execute(f"DELETE FROM {table}")
                self.sent("Mail to read", "applied", 3, ("", None))
                store.log_event(self.conn, self.conn.execute("SELECT id FROM jobs").fetchone()[0], store.REPLY_DETECTED, "From Dana")
                job = self.sent("Marlow Packaging", "interviewing", 20, ("", None))
                for days in rounds:
                    self.book(job, days)
                server.apply_action(self.conn, job, {"action": "heard_back", "kind": "offer"}, CFG)
                if own:
                    server.apply_action(self.conn, job, {"action": "next_action", "text": own[0], "date": self.day(own[1]) if own[1] is not None else ""}, CFG)
                server.apply_action(self.conn, job, {"action": "offer_terms", "terms": {"answer_by": self.day(answer)}}, CFG)
                orders = server.build_state(self.conn, CFG)["orders"]
                self.assertEqual(sorted(o["kind"] for o in orders if o["job_id"] == job), sorted(kinds))
                self.assertEqual(sum("Answer the offer" in o["detail"] for o in orders), int(answer <= interviews.UPCOMING_DAYS))
                self.assertEqual("Answer the offer" in orders[0]["detail"], leads)

    def test_the_answers_item_goes_by_answer_by_and_ends_with_the_offer(self):
        job = self.sent("Marlow Packaging", "interviewing", 20, ("", None))
        self.book(job, 3)

        def act(**body):
            server.apply_action(self.conn, job, body, CFG)
            return [o["detail"] for o in server.build_state(self.conn, CFG)["orders"] if o["job_id"] == job and "Answer the offer" in o["detail"]]
        act(action="heard_back", kind="offer")
        self.assertEqual(act(action="offer_terms", terms={"answer_by": self.day(1)}), ["Tomorrow. Answer the offer."])
        self.assertEqual(act(action="offer_terms", terms={"answer_by": self.day(0)}), ["Today. Answer the offer."])
        self.assertEqual(act(action="offer_terms", terms={"answer_by": self.day(-1)}), ["Yesterday. Answer the offer."])
        self.assertEqual(act(action="offer_terms", terms={"answer_by": "", "bonus": "10%"}), [])
        for ending in ({"action": "accept"}, {"action": "status", "status": "withdrawn"}):
            with self.subTest(ending):
                self.assertEqual(act(action="offer_terms", terms={"answer_by": self.day(1)}), ["Tomorrow. Answer the offer."])
                self.assertEqual(act(**ending), [])
                self.assertEqual(act(action="undo"), ["Tomorrow. Answer the offer."])
                act(action="offer_terms", terms={"answer_by": ""})

    def test_an_answer_by_that_cant_be_read_doesnt_stop_the_page(self):
        for at in ("2026-02-30", "soon", 20261214, None, ["2026-12-14"]):
            with self.subTest(at):
                job = self.sent(f"Marlow {at}", "offer", 20, ("", None))
                self.conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps({"answer_by": at, "bonus": "10%"}), job))
                self.assertEqual(self.kinds(server.build_state(self.conn, CFG), job), ["Set a day"])

    def test_a_day_moved_nearer_under_next_step_counts_and_one_that_cant_be_read_doesnt(self):
        job = self.sent("Marlow Packaging", "offer", 20, (offers.ANSWER_STEP, 3))
        self.conn.execute("UPDATE jobs SET offer_terms = ? WHERE id = ?", (json.dumps({"answer_by": self.day(1)}), job))
        for step, said in ((self.day(3), "Tomorrow"), (self.day(0), "Today"), ("2026-02-30", "Tomorrow"), (None, "Tomorrow")):
            with self.subTest(step):
                self.conn.execute("UPDATE jobs SET next_action_date = ? WHERE id = ?", (step, job))
                self.assertEqual([o["detail"] for o in server.build_state(self.conn, CFG)["orders"] if o["job_id"] == job], [f"{said}. Answer the offer."])

    def test_i_followed_up_after_a_round_moves_the_reminder_on(self):
        # The step a round that's over left behind stands for the reminder it replaced.
        job = self.sent("Kestrel", "applied", 10, FOLLOW_UP)
        self.book(job, -5)
        self.assertEqual(self.kinds(server.build_state(self.conn, CFG), job), ["Follow up"])
        server.apply_action(self.conn, job, {"action": "reached_out", "date": "", "to": "", "note": "Followed up."}, CFG)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Follow up", self.day(CFG["run"]["follow_up_days"])))
        self.assertEqual(self.kinds(server.build_state(self.conn, CFG), job), [])
        # One still ahead keeps its place.
        self.book(job, 3)
        server.apply_action(self.conn, job, {"action": "reached_out", "date": "", "to": "", "note": ""}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["next_action"], "Panel")

    def test_waiting_to_hear_names_no_day_gone_by_as_the_next(self):
        job = self.sent("Kestrel", "applied", 10, FOLLOW_UP)
        self.book(job, -1)
        self.assertEqual(self.shown()[1]["lede"], "Out of your hands. Nothing needs you now.")


class ReadyOnce(test_announce.InTheBrowser):
    """#875: a ready draft written before you answered a gap it lists has one item, with Rework marked on it."""

    def draft(self, name, status="ready", gaps_answered=("Team size",), **kw):
        job = self.add(source_id=name, company=name, title="Controls Engineer", status=status, fit="strong", score=70,
                       ready_at=store.now(), app_folder=f"applications/none-{name.lower()}", **kw)
        for gap in gaps_answered:
            store.log_event(self.conn, job, gaps.ANSWERED, f"{gaps._flagged_for(gap)}, which this draft's notes list as a gap: seven people. "
                            "It was written without that, so it may be worth reworking.")
        return job

    def items(self, state, job):
        return [o for o in state["orders"] if o["job_id"] == job]

    def test_only_a_draft_that_cant_be_sent_has_an_item_for_rework(self):
        jobs = {name: self.draft(name, **kw) for name, kw in {
            "Kestrel": {}, "Quill": {"gaps_answered": ("Team size", "Rust", "Safety certification")}, "Halcyon": {"gaps_answered": ()},
            "Pemberton": {"status": "needs_fix"}, "Fenwick": {"status": "shortlisted"}, "Alder": {"posting_closed_at": store.now()}, "Orrery": {}, "Marlow": {}}.items()}
        changed = {jobs["Orrery"]}
        with mock.patch.object(pagestate, "_changed_since_check", side_effect=lambda job, cfg: ["resume.md"] if job["id"] in changed else []), \
                mock.patch.object(server.refresh, "states", return_value={jobs["Marlow"]: {"state": "running"}}):
            state = server.build_state(self.conn, CFG)
        self.assertEqual({name: [o["kind"] for o in self.items(state, job)] for name, job in jobs.items()},
                         {"Kestrel": ["Send"], "Quill": ["Send"], "Halcyon": ["Send"], "Pemberton": ["Blocked", "Rework"], "Fenwick": ["Rework"],
                          "Alder": ["Rework"], "Orrery": ["Check again"], "Marlow": []})
        said = {name: (self.items(state, job) or [{}])[0] for name, job in jobs.items()}
        # First, since a phone shows two lines of it.
        self.assertTrue(said["Kestrel"]["detail"].startswith("Written before you answered “Team size”. "), said["Kestrel"])
        self.assertIn("Written before you answered “Team size”, “Rust” and “Safety certification”.", said["Quill"]["detail"])
        self.assertIn("Written before you answered “Team size”.", said["Orrery"]["own"])
        self.assertEqual({name for name, item in said.items() if item.get("rework")}, {"Kestrel", "Quill", "Orrery"})
        self.assertNotIn("Written before", said["Halcyon"]["detail"])

    def test_got_it_is_on_the_send_item_and_the_number_counts_it_once(self):
        job, _ = self.draft("Kestrel"), self.draft("Quill", gaps_answered=())
        self.conn.commit()

        def look(page):
            page.wait_for_selector("#orders li[data-key]")
            row = page.locator(f"#orders li[data-key='Send|{job}|||']")
            before = row.locator(".pill", has_text="Rework").count(), page.evaluate("() => [todoCounts().now, state.orders.filter((o) => o.badge === 'now').length]")
            row.locator("button", has_text="Got it").click()
            row.locator(".pill", has_text="Rework").wait_for(state="detached")
            return before, row.locator("button", has_text="Got it").count(), page.evaluate("() => document.activeElement.closest('li[data-key]')?.dataset.key"), page.evaluate("() => state.orders.filter((o) => o.kind === 'Send').length")
        (pills, counts), after, focus, sends = self.browse(look, "#todo")
        self.assertEqual((pills, after, sends), (1, 0, 2))
        self.assertEqual(counts[0], counts[1])
        self.assertEqual(focus, f"Send|{job}|||")
