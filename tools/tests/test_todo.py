"""The To do list as a morning's advice: which draft to send first, where sending sits among everything else, and what
to do with postings no run has judged yet. Pyrite advises here and never acts: each item says what to do and opens
where it's done."""
import shutil
import unittest
import unittest.mock as mock
from datetime import UTC, date, datetime, time, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import daily, demo, discover, doctor, interviews, pagestate, pipeline, prep, server, store, tasks, tracking


def spelled(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


class SendOrder(Base):
    """#526: Send, the Ready to send column and its page go by fit, then score, with a close deadline still leading, so
    the long shot isn't the first thing the morning offers."""

    def ready(self, name, fit, score, **kw):
        return self.add(source_id=name, company=name, title="Firmware Engineer", status="ready", fit=fit, score=score,
                        fit_reason=f"{name} is a {fit} fit.", **kw)

    def sends(self, state=None):
        state = state or server.build_state(self.conn, CFG)
        return [o for o in state["orders"] if o["kind"] == "Send"]

    def test_strong_before_good_before_stretch_then_by_score(self):
        self.ready("Kestrel", "stretch", 95)
        self.ready("Quill", "good", 90)
        self.ready("Brightwater", "strong", 70)
        self.ready("Halcyon", "strong", 80)
        state = server.build_state(self.conn, CFG)
        expected = ["Halcyon", "Brightwater", "Quill", "Kestrel"]
        self.assertEqual([o["text"].split(":")[0] for o in self.sends(state)], expected)
        # The Ready to send column and its page number the drafts the same way.
        placed = sorted((j for j in state["jobs"] if j.get("send_place")), key=lambda j: j["send_place"])
        self.assertEqual([j["company"] for j in placed], expected)
        self.assertEqual([j["send_place"] for j in placed], [1, 2, 3, 4])

    def test_a_draft_with_no_verdict_goes_with_the_good_ones(self):
        # You had it tailored before any run judged it, so having no fit is no doubt about it.
        for name, fit, rank in (("Unjudged", None, 50), ("Stretch", "stretch", 90), ("Better", "good", 60), ("Lesser", "good", 40), ("Strong", "strong", 10)):
            self.ready(name, fit, rank)
        self.assertEqual([o["text"].split(":")[0] for o in self.sends()], ["Strong", "Better", "Unjudged", "Lesser", "Stretch"])

    def test_a_close_deadline_still_leads_whatever_the_fit(self):
        tomorrow = date.today() + timedelta(days=1)
        self.ready("Strong", "strong", 90)
        self.ready("Closing", "stretch", 40, description=f"Applications accepted until {spelled(tomorrow)}.")
        sends = self.sends()
        self.assertEqual([o["text"].split(":")[0] for o in sends], ["Closing", "Strong"])
        self.assertIn("Apply by tomorrow", sends[0]["detail"])

    def test_one_past_its_closing_date_never_leads(self):
        gone = date.today() - timedelta(days=6)
        for said in (f"Applications accepted until {spelled(gone)}.", f"Applications close {gone:%B} {gone.day}."):
            with self.subTest(said):
                self.conn.executescript("DELETE FROM events; DELETE FROM jobs")
                self.ready("Past", "strong", 99, description=said)
                self.ready("Older", "strong", 98, description=said)
                self.assertFalse(any(o.get("first") for o in self.sends()))
                self.ready("Open", "stretch", 40)
                self.add(source_id="blocked", company="Quill", title="Test Engineer", status="needs_fix")
                state = server.build_state(self.conn, CFG)
                self.assertEqual([(o["text"].split(":")[0], bool(o.get("first"))) for o in self.sends(state)],
                                 [("Open", True), ("Past", False), ("Older", False)])
                self.assertEqual([o["kind"] for o in state["orders"]], ["Send", "Blocked", "Send", "Send"])
                self.assertIn("the deadline for Past has passed", self.sends(state)[1]["detail"])
                self.assertEqual({j["company"]: j.get("send_place") for j in state["jobs"] if j["status"] == "ready"}, {"Open": 1, "Past": 2, "Older": 3})

    def test_nor_is_one_a_new_listing_to_look_at(self):
        gone = date.today() - timedelta(days=6)
        for name, said in (("Past", f"Applications accepted until {spelled(gone)}."), ("Open", "Firmware.")):
            self.add(source_id=name, company=name, title="Firmware Engineer", description=said, posted_at=date.today().isoformat())
        self.assertEqual([o["text"] for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "New listing"], ["Open: Firmware Engineer"])

    def test_the_first_to_send_is_marked_and_only_when_there_is_a_choice(self):
        self.ready("Kestrel", "stretch", 95)
        self.assertFalse(any(o.get("first") for o in self.sends()))  # One draft is no choice.
        self.ready("Brightwater", "strong", 70)
        self.assertEqual([(o["text"].split(":")[0], bool(o.get("first"))) for o in self.sends()],
                         [("Brightwater", True), ("Kestrel", False)])

    def test_a_posting_that_came_down_has_no_place_in_line(self):
        self.ready("Gone", "strong", 99, posting_closed_at="2026-01-01T00:00:00+00:00")
        self.ready("Up", "good", 50)
        places = {j["company"]: j.get("send_place") for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(places, {"Gone": None, "Up": 1})

    def test_the_page_sorts_ready_drafts_by_the_servers_place(self):
        # The column and the stage page read the server's order rather than keeping one of their own.
        static = server.STATIC
        ready = (static / "stages" / "ready.js").read_text(encoding="utf-8")
        # Checked as booleans, so a failure doesn't print the whole script.
        self.assertTrue("send_place" in (static / "app.js").read_text(encoding="utf-8"))
        self.assertTrue("send_place" in ready)
        self.assertFalse("b.rank - a.rank" in ready)

    def test_the_order_is_one_function_the_run_and_the_page_share(self):
        jobs = [{"id": 1, "fit": "stretch", "rank": 95, "decide_soon": False, "days_to_deadline": None},
                {"id": 2, "fit": "strong", "rank": 70, "decide_soon": False, "days_to_deadline": None},
                {"id": 3, "fit": "good", "rank": 99, "decide_soon": True, "days_to_deadline": 4},
                {"id": 4, "fit": "strong", "rank": 10, "decide_soon": True, "days_to_deadline": 1}]
        self.assertEqual([j["id"] for j in pipeline.send_order(jobs)], [4, 3, 2, 1])

    def test_a_tie_is_broken_the_same_way_whatever_order_the_drafts_come_in(self):
        # Same fit, same score: the field report reads the drafts in table order and To do newest first, so the order
        # can't lean on either. The one waiting longer goes first, and the field report names the draft To do marks.
        older = self.ready("Older", "good", 70, first_seen="2026-12-01T12:00:00+00:00")
        newer = self.ready("Newer", "good", 70, first_seen="2026-12-10T12:00:00+00:00")
        jobs = [{"id": job, "fit": "good", "rank": 70, "score": 70, "first_seen": seen, "decide_soon": False, "days_to_deadline": None}
                for job, seen in ((older, "2026-12-01T12:00:00+00:00"), (newer, "2026-12-10T12:00:00+00:00"))]
        self.assertEqual([j["id"] for j in pipeline.send_order(jobs)], [older, newer])
        self.assertEqual([j["id"] for j in pipeline.send_order(reversed(jobs))], [older, newer])
        with mock.patch.object(pipeline.discover, "last_full_sweep", return_value=None):
            report = pipeline.ready_to_send(self.conn, CFG)
        sends = self.sends()
        self.assertEqual([j["company"] for j in report], ["Older", "Newer"])
        self.assertEqual([(o["text"].split(":")[0], bool(o.get("first"))) for o in sends], [("Older", True), ("Newer", False)])

    def test_a_draft_being_refreshed_isnt_one_to_send_until_its_new_verdict_is_in(self):
        # A refresh rewrites the resume and checks it when it's done: until then the pass on record covers a file
        # that's gone, so it's neither sent first, nor counted ready, nor shown as passed.
        refreshing = self.ready("Halcyon", "strong", 90)
        self.ready("Quill", "good", 70)
        self.ready("Kestrel", "stretch", 60)
        with mock.patch.object(server.refresh, "states", return_value={refreshing: {"state": "running"}}):
            state = server.build_state(self.conn, CFG)
        self.assertEqual([(o["text"].split(":")[0], bool(o.get("first"))) for o in self.sends(state)],
                         [("Quill", True), ("Kestrel", False)])
        self.assertEqual(state["stats"]["to_send"], 2)
        self.assertTrue(next(j for j in state["jobs"] if j["id"] == refreshing)["refreshing"])
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        passed = app[app.index("function passedBlock"):app.index("function othersChecked")]
        self.assertTrue("job.refreshing" in passed)  # The panel's passed box waits for the refresh's verdict too.

    def test_check_again_names_what_changed_rather_than_saying_files(self):
        # A change to the fact bank alone isn't a change to the draft's files, and saying so sends you looking for one.
        job = self.ready("Halcyon", "strong", 90)
        with mock.patch.object(pagestate, "_changed_since_check", return_value=["profile/facts.md"]):
            state = server.build_state(self.conn, CFG)
        item = next(o for o in state["orders"] if o["job_id"] == job)
        self.assertEqual(item["kind"], "Check again")
        self.assertIn("profile/facts.md changed after the assay passed it", item["detail"])
        self.assertNotIn("files", pagestate.INBOX_CAUSES["Check again"])

    def test_check_again_says_when_its_the_assay_that_moved_on(self):
        # Everyone with a ready draft sees this on the first day after an update that raises the checker's version (#705).
        assay = "The assay was updated since it passed this."
        ask = "Check it again before you send it."
        for changed, said in ((["the assay"], f"{assay} {ask}"),
                              (["resume.md"], f"resume.md changed after the assay passed it. {ask}"),
                              (["resume.md", "profile/facts.md"], f"resume.md and profile/facts.md changed after the assay passed it. {ask}"),
                              (["a.md", "b.md", "c.md"], f"a.md, b.md and c.md changed after the assay passed it. {ask}"),
                              (["the month"], f"The assay passed this in an earlier month. {ask}"),
                              (["the assay", "the month"], f"{assay} {ask}"),
                              (["profile/facts.md", "the assay"], f"{assay} profile/facts.md changed after that pass. {ask}")):
            with self.subTest(changed=changed):
                self.conn.execute("DELETE FROM jobs")
                job = self.ready("Halcyon", "strong", 90)
                with mock.patch.object(pagestate, "_changed_since_check", return_value=changed):
                    state = server.build_state(self.conn, CFG)
                item = next(o for o in state["orders"] if o["job_id"] == job)
                self.assertEqual((item["kind"], item["detail"]), ("Check again", said))
                self.assertEqual(f"{next(j for j in state['jobs'] if j['id'] == job)['changed_said']} {ask}", said)

    def test_a_draft_that_hasnt_changed_has_nothing_to_say(self):
        self.ready("Halcyon", "strong", 90)
        self.assertEqual(server.build_state(self.conn, CFG)["jobs"][0]["changed_said"], "")

    def test_documents_says_a_changed_draft_needs_checking_where_the_verdict_goes(self):
        # Documents is where the verdict is (#306): a draft whose pass no longer covers it says so there too, rather
        # than showing no verdict at all.
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        check = app[app.index("function checkBlock("):app.index("function passedBlock(")]
        self.assertTrue("changedBlock(job)" in check)

    def test_within_a_fit_the_higher_score_breaks_a_tie_in_rank(self):
        jobs = [{"id": 1, "fit": "strong", "rank": 80, "score": 70, "first_seen": "a", "decide_soon": False, "days_to_deadline": None},
                {"id": 2, "fit": "strong", "rank": 80, "score": 75, "first_seen": "b", "decide_soon": False, "days_to_deadline": None}]
        self.assertEqual([j["id"] for j in pipeline.send_order(jobs)], [2, 1])


class FieldReport(unittest.TestCase):
    """#526: the report's "send first" is the top of every draft that can go, whichever run wrote it."""
    NOTHING = dict.fromkeys(daily.FITS, 0)

    def test_a_run_that_wrote_nothing_still_names_the_draft_waiting_to_go_first(self):
        said = daily.briefing(self.NOTHING, 0, [], [], [], ("Brightwater (Firmware Engineer)", "Motor control is the core.", True, 0))
        self.assertEqual(said, "No new postings to judge. Nothing was waiting to be tailored. Send Brightwater (Firmware "
                               "Engineer) first, a draft from an earlier run that is still waiting. Motor control is the core.")

    def test_one_of_todays_drafts_is_named_after_the_list_of_them(self):
        said = daily.briefing({**self.NOTHING, "strong": 1}, 0, ["Quill (Engineer)"], [], [], ("Quill (Engineer)", "", False, 0))
        self.assertEqual(said, "Judged 1 new posting: 1 strong, 0 good, 0 a stretch and 0 skipped. 1 resume is ready: "
                               "Quill (Engineer). Send Quill (Engineer) first.")

    def test_nothing_to_send_says_nothing_of_sending(self):
        self.assertNotIn("Send", daily.briefing(self.NOTHING, 0, [], ["Pemberton (Engineer)"], [], None))


class SendFirst(Base):
    def test_a_draft_past_its_closing_date_is_never_the_one_to_send_first(self):
        jobs = [{**dict(store.get_job(self.conn, self.add(source_id=name, company=name, status="ready", fit_reason=""))), "worth_a_look": [],
                 "days_to_deadline": days, "deadline_firm": True} for name, days in (("Quillmesh", -3), ("Contoso", 0))]
        for can_go, named in ((jobs, "Send Contoso"), (jobs[:1], "")):
            with mock.patch.object(daily, "ready_to_send", return_value=can_go), self.subTest(named):
                said = daily.run(self.conn, CFG, claude="claude")
                self.assertEqual(("Send " in said, named in said, "Send Quillmesh" in said), (bool(named), True, False), said)


class GroupOrder(Base):
    """#534: once drafts are ready, sending is the morning's main action, so Send sits above setup and what's merely
    due, and stays open. Only what can't wait leads it."""

    def setUp(self):
        super().setUp()
        todos = [{"what": f"profile/file-{n}.md is still the fictional example's.", "fix": "Replace it."} for n in range(4)]
        patcher = mock.patch.object(doctor, "workspace_todos", return_value=todos)
        patcher.start()
        self.addCleanup(patcher.stop)
        past = (date.today() - timedelta(days=2)).isoformat()
        self.add(source_id="due", company="Marlow", status="applied", applied_at=store.now(), next_action="Follow up",
                 next_action_date=past)
        for n, company in enumerate(("Kestrel", "Brightwater", "Quill", "Halcyon")):
            self.add(source_id=f"r{n}", company=company, status="ready", fit="strong", score=80 - n)

    def kinds(self):
        return [group["kind"] for group in server.build_state(self.conn, CFG)["inbox"]]

    def test_send_comes_before_setup_and_follow_up(self):
        kinds = self.kinds()
        self.assertEqual([k for k in kinds if k in ("Send", "Finish setup", "Follow up")], ["Send", "Finish setup", "Follow up"])

    def test_what_cant_wait_still_leads(self):
        past = (date.today() - timedelta(days=1)).isoformat()
        self.add(source_id="int", company="Pemberton", status="interviewing", applied_at=store.now(),
                 next_action="Send the thank-you note", next_action_date=past)
        tomorrow = date.today() + timedelta(days=1)
        self.add(source_id="closing", company="Fenwick", status="shortlisted",
                 description=f"Applications accepted until {spelled(tomorrow)}.")
        kinds = self.kinds()
        self.assertEqual(kinds[:3], ["Act now", "Closing soon", "Send"])
        self.assertLess(kinds.index("Send"), kinds.index("Finish setup"))

    def test_blocked_and_closing_soon_come_right_after_send_and_the_interviews(self):
        # #589: one edit makes a blocked draft one to send today, so it isn't last, below setup and follow-ups.
        today = date.today()
        self.add(source_id="blocked", company="Pemberton", status="needs_fix", fit="good", score=75)
        self.add(source_id="closing", company="Fenwick", status="shortlisted",
                 description=f"Applications accepted until {spelled(today + timedelta(days=4))}.")
        self.add(source_id="new", company="Marlow Labs", status="new", score=60)
        talk = self.add(source_id="talk", company="Halcyon Labs", status="responded", applied_at=store.now())
        interviews.add_round(self.conn, talk, {"at": f"{today + timedelta(days=4)}T10:00", "kind": "phone_screen"})
        kinds = [kind for kind in self.kinds() if kind != "New listing"]
        self.assertEqual(kinds, ["Send", "Upcoming", "Blocked", "Closing soon", "Judge", "Finish setup", "Follow up"])

    def test_a_blocked_draft_that_closes_within_two_days_leads_and_says_when(self):
        # Like anything else that closes that soon. It's on the list once, as Blocked, so Closing soon never said its date.
        tomorrow = date.today() + timedelta(days=1)
        self.add(source_id="blocked", company="Pemberton", status="needs_fix", fit="good", score=75,
                 description=f"Applications accepted until {spelled(tomorrow)}.")
        state = server.build_state(self.conn, CFG)
        self.assertEqual([g["kind"] for g in state["inbox"]][:2], ["Blocked", "Send"])
        item = next(o for o in state["orders"] if o["kind"] == "Blocked")
        self.assertTrue(item["detail"].startswith("Apply by tomorrow"), item["detail"])
        self.assertNotIn("own", item)  # A group of them says the same of each (#636).

    def test_a_blocked_draft_outside_your_area_says_so_as_its_card_does(self):
        for source, place in (("far", "Remote - TX"), ("near", "Remote - US")):
            self.add(source_id=source, company=source.title(), status="needs_fix", location=place, location_kind="remote")
        found = {o["text"].split(":")[0]: o["detail"] for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Blocked"}
        self.assertTrue(found["Far"].startswith("Outside your area: Remote - TX. "), found)
        self.assertNotIn("Outside your area", found["Near"])

    def test_with_nothing_ready_setup_still_comes_first(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE status = 'ready'")
        self.assertEqual(self.kinds()[0], "Finish setup")

    def test_every_item_is_in_the_lists_order_of_urgency(self):
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertEqual([o["rank"] for o in orders], sorted(o["rank"] for o in orders))

    def test_send_stays_open_for_all_it_lists(self):
        for n in range(4):
            self.add(source_id=f"more{n}", company=f"More{n}", status="ready", fit="good", score=50)
        state = server.build_state(self.conn, CFG)
        group = next(g for g in state["inbox"] if g["kind"] == "Send")
        # Every draft is listed, so Send counts what the header does (#525), and up to SEND_LISTED start open.
        self.assertGreater(len(group["orders"]), pagestate.SEND_LISTED)
        self.assertEqual(len(group["orders"]), state["stats"]["to_send"])
        self.assertEqual(group["open_up_to"], pagestate.SEND_LISTED)
        # Other groups keep the page's own limit.
        self.assertIsNone(next(g for g in server.build_state(self.conn, CFG)["inbox"] if g["kind"] == "Finish setup")["open_up_to"])
        self.assertTrue("group.open_up_to" in (server.STATIC / "app.js").read_text(encoding="utf-8"))


class NotJudgedYet(Base):
    """#527: postings waiting to be judged are on To do, with Run Claude now beside them and what it costs, rather than
    only inside the status line. The button only starts what you ask for, and asks first, as the status line's does."""

    def setUp(self):
        super().setUp()
        todos = [{"what": "profile/run-notes.md is still the fictional example's.", "fix": "Replace it."}]
        for patcher in (mock.patch.object(doctor, "workspace_todos", return_value=todos),
                        mock.patch.object(tasks, "not_ready", return_value=None),
                        mock.patch.object(tasks, "latest", return_value={}),
                        mock.patch.object(tasks, "waiting", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)
        for n in range(3):
            self.add(source_id=f"p{n}", company=f"Posting{n}", description="Firmware for motor drives.")

    def item(self):
        state = server.build_state(self.conn, CFG)
        found = [o for o in state["orders"] if o["kind"] == "Judge"]
        self.assertLessEqual(len(found), 1)
        return (found or [None])[0], state

    def test_postings_waiting_are_counted_with_the_button_and_its_cost(self):
        item, state = self.item()
        self.assertEqual((item["text"], item["action"], item["tab"], item["rank"]),
                         ("3 postings not judged yet", "run-claude", "radar", store.TODO_JUDGE))
        # What it does and what it spends come first, so a narrow window's two lines of it say both (#552, #716): three to
        # judge, then up to three drafts at up to four calls each. What it sends comes after, whole in the button's question.
        self.assertEqual(item["detail"], "Claude judges them and drafts the best: about 3 to 15 calls on your plan. " + pagestate.judge_sends())
        # Above what setup still needs, since judging is what the morning is waiting on.
        kinds = [g["kind"] for g in state["inbox"]]
        self.assertLess(kinds.index("Judge"), kinds.index("Finish setup"))

    def test_one_posting_is_judged_alone_and_with_no_estimate_it_still_says_whose_plan(self):
        self.conn.execute("DELETE FROM jobs WHERE source_id != 'p0'")
        self.assertTrue(self.item()[0]["detail"].startswith("Claude judges it and drafts the best: about 1 to "), self.item()[0]["detail"])
        for estimate in (None, {}, {"low": 0, "high": 0}):
            with self.subTest(estimate=estimate):
                item, = pagestate._judge_order(self.item()[1]["jobs"], CFG, {}, {}, None, estimate)
                self.assertEqual(item["detail"], f"Claude judges it and drafts the best, on your plan. {pagestate.judge_sends()}")

    def test_more_than_a_run_takes_says_how_many_it_judges(self):
        # And which go first, since that isn't the order of Prospects, the page it opens (#756). After the cost, which a
        # narrow window's two lines must still say (#716). One a run has no place to keep for a job in your area.
        near, plain = "Near deadlines and jobs in your area go first.", "Near deadlines go first."
        for a_run, points, said in ((2, 15, near), (2, 0, plain), (1, 15, plain)):
            with (self.subTest(a_run=a_run, points=points), mock.patch.dict(CFG["run"], {"triage_per_day": a_run}),
                  mock.patch.dict(CFG["freshness"], {"near_points": points})):
                detail = self.item()[0]["detail"]
                self.assertRegex(detail, rf"^Claude judges {a_run} of them and drafts the best: about \d+ to \d+ calls on your plan\. {said} Sends ")
        self.assertNotIn("go first", self.item()[0]["detail"])  # A run takes all three.

    def test_while_a_run_is_going_it_stays_where_it_was_with_its_progress_and_no_button(self):
        # #551: the place you pressed Run Claude now is where you look for what it's doing, so the item doesn't vanish.
        started = datetime(2026, 12, 19, 15, 2, tzinfo=UTC)
        run = {"state": "running", "started_at": started.isoformat(), "detail": "Judging posting 2 of 3: Posting1"}
        with mock.patch.object(tasks, "latest", return_value={"claude": run}):
            item, state = self.item()
        clock = started.astimezone().strftime("%I:%M %p").lstrip("0")
        self.assertEqual((item["kind"], item["text"], item["tab"], item["rank"]),
                         ("Judge", f"Claude run going, started {clock}", "radar", store.TODO_JUDGE))
        self.assertIsNone(item.get("action"))  # Nothing to press: the status line has Stop.
        self.assertTrue(item["detail"].startswith("Judging posting 2 of 3: Posting1."), item["detail"])
        self.assertIn("Send", item["detail"])  # Where what it writes shows up.
        # It says what's going on, which needs no decision, so the badge doesn't count it.
        self.assertTrue(item["busy"])
        self.assertIsNone(item["badge"])
        kinds = [g["kind"] for g in state["inbox"]]
        self.assertLess(kinds.index("Judge"), kinds.index("Finish setup"))

    def test_it_stays_once_the_run_has_judged_them_all_and_is_writing_drafts(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted'")
        run = {"state": "running", "started_at": store.now(), "detail": "Tailoring 1 of 3: Posting0, checking the draft"}
        with mock.patch.object(tasks, "latest", return_value={"claude": run}):
            item, _ = self.item()
        self.assertIn("Tailoring 1 of 3", item["detail"])

    def test_a_run_waiting_its_turn_says_so(self):
        waiting = {"claude": {"since": store.now(), "detail": "The scheduled Claude run waits for the board check to finish."}}
        with mock.patch.object(tasks, "waiting", return_value=waiting):
            item, _ = self.item()
        self.assertEqual(item["text"], "Claude run waiting its turn")
        self.assertIn("waits for the board check to finish", item["detail"])
        self.assertIsNone(item.get("action"))
        self.assertTrue(item["busy"])

    def test_when_the_run_ends_it_gives_way_to_what_the_run_made(self):
        # A finished or failed run leaves the item as it was before, if anything is still waiting to be judged.
        with mock.patch.object(tasks, "latest", return_value={"claude": {"state": "failed"}}):
            self.assertEqual(self.item()[0]["action"], "run-claude")
        self.conn.execute("UPDATE jobs SET status = 'shortlisted'")
        with mock.patch.object(tasks, "latest", return_value={"claude": {"state": "done", "detail": "Judged 3."}}):
            self.assertIsNone(self.item()[0])

    def test_the_page_keeps_focus_on_the_item_when_the_list_is_drawn_again(self):
        # After Run Claude now, the list is drawn again: focus goes back to the same item, not to the page (C2-3).
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        orders = script[script.index("function renderOrders("):script.index("function runClaudeHere(")]
        self.assertIn("orderKey(", orders)
        self.assertIn("refocus(", orders)

    def test_after_a_run_that_failed_it_says_why_before_offering_it_again(self):
        # Signed out, the button fails the same way each time: the item says what stopped the last one.
        said = "Claude Code isn't signed in for background use. Run this once in a terminal: claude setup-token"
        with mock.patch.object(tasks, "latest", return_value={"claude": {"state": "failed", "detail": said}}):
            item = self.item()[0]
        self.assertIn(f"The last run failed, so fix this first: {said}", item["detail"])
        self.assertNotIn("on your plan", item["detail"])
        self.assertEqual(item["action"], "run-claude")  # Once that's fixed, it's the way to try again.
        with mock.patch.object(tasks, "latest", return_value={"claude": {"state": "failed", "detail": "", "stopped": True}}):
            self.assertIn("on your plan", self.item()[0]["detail"])  # One you stopped says nothing went wrong.

    def test_a_run_refused_before_it_starts_is_said_on_the_item_too(self):
        # Claude Code signed out refuses the run before any is recorded, so the page says it where the button was pressed.
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        start = app[app.index("async function startRun("):app.index("// One of Pyrite's own health checks")]
        self.assertTrue("claudeRefused" in start)
        items = app[app.index("function renderOrders("):app.index("function runClaudeHere(")]
        self.assertTrue("claudeRefused" in items)

    def test_it_goes_once_theyre_judged(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE source_id = 'p0'")
        self.assertEqual(self.item()[0]["text"], "2 postings not judged yet")
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE source_id != 'p0'")
        self.assertIsNone(self.item()[0])

    def test_one_the_run_wouldnt_judge_isnt_counted(self):
        gone = date.today() - timedelta(days=3)
        self.conn.execute("UPDATE jobs SET description = ? WHERE source_id = 'p0'", (f"Applications accepted until {spelled(gone)}.",))
        self.assertEqual(self.item()[0]["text"], "2 postings not judged yet")
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE source_id = 'p1'")
        self.assertEqual(self.item()[0]["text"], "1 posting not judged yet")

    def test_when_claude_cant_run_yet_it_says_why_with_no_button_after_setup(self):
        why = "profile/facts.md is still blank, so Claude has nothing true to write from."
        with mock.patch.object(tasks, "not_ready", return_value=why):
            item, state = self.item()
        self.assertIsNone(item.get("action"))
        self.assertIn(why, item["detail"])
        kinds = [g["kind"] for g in state["inbox"]]
        self.assertLess(kinds.index("Finish setup"), kinds.index("Judge"))

    def test_the_demo_has_no_button(self):
        with mock.patch.object(pagestate, "IS_EXAMPLE", True), mock.patch.object(tasks, "not_ready", return_value="The demo doesn't run Claude."):
            item, _ = self.item()
        self.assertIsNone(item.get("action"))
        self.assertIn("The demo doesn't run Claude", item["detail"])
        self.assertIn("In your own workspace, Run Claude now judges them", item["detail"])

    def test_the_page_draws_the_button_only_outside_the_demo(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertTrue('o.action === "run-claude" && !state.demo' in script)


if __name__ == "__main__":
    unittest.main()


class Rounds(Base):
    """#535: an interview round coming up in the next week is on To do with its day and time and where its prep brief
    is, one still ahead today is Act now, and one that's over asks how it went rather than calling for action."""

    def setUp(self):
        super().setUp()
        self.today = date.today()
        self.job = self.add(source_id="bw", company="Brightwater", title="Firmware Engineer", status="applied",
                            applied_at=store.now(), app_folder="applications/cr2-bw")
        store.set_status(self.conn, self.job, "interviewing")

    def round(self, at, kind="phone_screen", who="Dana", notes="", job=None):
        rid = interviews.add_round(self.conn, job or self.job, {"at": at, "kind": kind, "with_whom": who})
        if notes:
            interviews.update_round(self.conn, job or self.job, rid, {"notes": notes})
        return rid

    def orders(self, now):
        return interviews.round_orders(self.conn, now)

    def at(self, days, clock="10:00"):
        return f"{(self.today + timedelta(days=days)).isoformat()}T{clock}"

    def test_a_round_in_the_next_seven_days_is_upcoming_with_its_day_time_kind_and_who(self):
        self.round(self.at(4))
        self.round(self.at(8), kind="onsite")  # Outside the week: not yet.
        found = self.orders(datetime.combine(self.today, time(9)))
        self.assertEqual([(o["kind"], o["job_id"]) for o in found], [("Upcoming", self.job)])
        item = found[0]
        self.assertEqual(item["text"], "Brightwater: Phone screen with Dana")
        day = self.today + timedelta(days=4)
        self.assertTrue(item["detail"].startswith(f"{day:%a %b} {day.day}, 10:00 AM."), item["detail"])
        self.assertEqual(item["drawer"], "documents")  # Where the prep brief is, or Interview prep writes one.

    def test_the_seventh_day_is_in_and_a_round_without_a_time_says_only_its_day(self):
        self.round((self.today + timedelta(days=7)).isoformat(), kind="onsite", who="")
        found = self.orders(datetime.combine(self.today, time(9)))
        self.assertEqual([o["text"] for o in found], ["Brightwater: Onsite"])
        day = self.today + timedelta(days=7)
        self.assertTrue(found[0]["detail"].startswith(f"{day:%a %b} {day.day}."), found[0]["detail"])

    def test_one_still_ahead_today_is_act_now_and_one_thats_over_asks_how_it_went(self):
        self.round(self.at(0, "14:00"), kind="technical", who="")
        before = self.orders(datetime.combine(self.today, time(9)))
        self.assertEqual([(o["kind"], o["rank"]) for o in before], [("Act now", store.TODO_URGENT)])
        self.assertIn("Today, 2:00 PM", before[0]["detail"])
        after = self.orders(datetime.combine(self.today, time(15)))
        self.assertEqual([o["kind"] for o in after], ["How it went"])
        self.assertNotEqual(after[0]["rank"], store.TODO_URGENT)
        self.assertEqual(after[0]["text"], "Brightwater: Technical, 2:00 PM")
        # What to do is in the first words, before a phone cuts it off (#716).
        self.assertEqual(after[0]["detail"], "Today, 2:00 PM. Write down what was asked and how it went.")
        self.assertEqual(after[0]["own"], "Today, 2:00 PM.")

    def test_a_round_with_notes_is_done_and_one_long_past_is_left_alone(self):
        self.round(self.at(-1), notes="Asked about CAN bus timing.")
        self.round(self.at(-10), kind="recruiter")
        self.assertEqual(self.orders(datetime.combine(self.today, time(9))), [])
        rid = self.round(self.at(-1), kind="technical")
        self.assertEqual([o["kind"] for o in self.orders(datetime.combine(self.today, time(9)))], ["How it went"])
        interviews.update_round(self.conn, self.job, rid, {"notes": "Went fine."})
        self.assertEqual(self.orders(datetime.combine(self.today, time(9))), [])

    def test_a_closed_job_has_no_round_items(self):
        self.round(self.at(2))
        store.set_status(self.conn, self.job, "rejected")
        self.assertEqual(self.orders(datetime.combine(self.today, time(9))), [])

    def test_the_round_step_isnt_also_act_now_once_its_over(self):
        # The round sets the job's next step for its day, which used to make it Act now all day, over or not (C1-2).
        self.round(f"{self.today.isoformat()}T00:00", kind="technical", who="")
        state = server.build_state(self.conn, CFG)
        kinds = [o["kind"] for o in state["orders"] if o["job_id"] == self.job]
        self.assertEqual(kinds, ["How it went"])

    def test_a_next_step_of_your_own_is_still_act_now_beside_an_upcoming_round(self):
        self.round(self.at(3))
        self.conn.execute("UPDATE jobs SET next_action = 'Send the thank-you note', next_action_date = ? WHERE id = ?",
                          (self.today.isoformat(), self.job))
        kinds = sorted(o["kind"] for o in server.build_state(self.conn, CFG)["orders"] if o["job_id"] == self.job)
        self.assertEqual(kinds, ["Act now", "Upcoming"])

    def resume(self, name="cr2-bw"):
        """A resume in the job's folder, which a brief is written from."""
        folder = store.ROOT / "applications" / name
        folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")

    def upcoming(self, job):
        return next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Upcoming" and o["job_id"] == job)["detail"]

    def test_with_no_resume_to_write_a_brief_from_to_do_offers_none(self):
        by_hand = self.add(source_id="lf", company="Larkspur Foods", title="Controls Engineer")
        tracking.record_applied(self.conn, by_hand, date.today().isoformat(), "")
        for job in (by_hand, self.job):  # One with no folder, and one whose folder has no resume.
            with self.subTest(job=job):
                self.round(self.at(2), job=job)
                self.assertNotIn("prep", self.upcoming(job))
                self.assertIn("nothing to prepare from", server.job_detail(self.conn, job, CFG)["prep_blocked"])
        self.resume()
        self.assertIn("No prep brief yet: Interview prep, on Documents, has Claude write one.", self.upcoming(self.job))
        self.assertEqual(server.job_detail(self.conn, self.job, CFG)["prep_blocked"], "")

    def test_a_brief_already_there_is_named_though_the_resume_is_gone(self):
        self.round(self.at(2))
        self.resume()
        folder = store.ROOT / "applications" / "cr2-bw"
        (folder / "resume.md").unlink()
        (folder / prep.BRIEF).write_text("# Prep\n", encoding="utf-8")
        self.assertIn("Read its interview prep brief", self.upcoming(self.job))

    def test_upcoming_reaches_the_dashboards_to_do_and_says_where_the_brief_is(self):
        self.resume()
        self.round(self.at(2))
        state = server.build_state(self.conn, CFG)
        item = next(o for o in state["orders"] if o["kind"] == "Upcoming")
        self.assertIn("Interview prep", item["detail"])  # No brief yet: says what writes one.
        folder = store.ROOT / "applications" / "cr2-bw"
        folder.mkdir(parents=True, exist_ok=True)
        self.addCleanup(lambda: (folder / prep.BRIEF).unlink(missing_ok=True))
        (folder / prep.BRIEF).write_text("# Prep\n", encoding="utf-8")
        item = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Upcoming")
        self.assertIn("Read its interview prep brief", item["detail"])
        # And it opens the brief itself, on Documents, not the top of the tab (#544).
        self.assertEqual((item["drawer"], item["focus"]), ("documents", "prep"))
        self.assertIn("Upcoming", pagestate.INBOX_CAUSES)
        self.assertIn("How it went", pagestate.INBOX_CAUSES)

    def test_a_round_on_a_job_still_waiting_to_hear_offers_interview_prep(self):
        # A phone screen often comes before anyone marks the job replied: a round on record means a conversation is
        # coming, so Interview prep is offered as for any other round (QA round 2).
        other = self.add(source_id="ap", company="Fenwick", title="Controls Engineer", status="applied",
                         applied_at=store.now(), app_folder="applications/cr2-fw")
        self.resume("cr2-fw")
        self.round(self.at(3), job=other)
        item = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Upcoming" and o["job_id"] == other)
        self.assertIn("Interview prep", item["detail"])
        self.assertTrue(server.job_detail(self.conn, other, CFG)["can_prep"])
        self.assertNotIn("heard back", prep.refusal(self.conn, store.get_job(self.conn, other)) or "")
        # Without a round, an applied job has nothing to prepare for yet.
        lone = self.add(source_id="ln", company="Kestrel", title="Controls Engineer", status="applied", applied_at=store.now())
        self.assertFalse(server.job_detail(self.conn, lone, CFG)["can_prep"])
        self.assertIn("heard back", prep.refusal(self.conn, store.get_job(self.conn, lone)) or "")

    def test_with_no_brief_it_opens_documents_at_interview_prep(self):
        self.round(self.at(2))
        item = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Upcoming")
        self.assertIsNone(item.get("focus"))

    def test_the_page_opens_the_brief_an_item_names_and_documents_shows_it(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        opened = script[script.index("async function openOrder("):script.index("function renderOrders(")]
        self.assertIn('o.focus === "prep"', opened)
        block = script[script.index("function prepBlock("):]
        self.assertIn("job.prep_md", block[:block.index("\n}\n")])
        self.assertIn("job.prep_written", block[:block.index("\n}\n")])

    def test_the_page_opens_the_tab_an_item_names(self):
        # And Overview for one that names none, rather than whichever tab an earlier item left open (QA round 2).
        self.assertIn('drawerTab = o.drawer || "overview"', (server.STATIC / "app.js").read_text(encoding="utf-8"))


class FollowUpWords(Base):
    """#716: "Applied 15 days ago. Follow up" sat under a pill that says Follow up."""

    def detail(self, **fields):
        self.conn.execute("DELETE FROM jobs")
        past = (date.today() - timedelta(days=2)).isoformat()
        self.add(source_id="acme", company="Acme Robotics", next_action_date=past, **{"status": "applied", "next_action": "Follow up", **fields})
        return next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Follow up")["detail"]

    def test_it_says_when_and_adds_only_a_step_of_your_own(self):
        applied = (datetime.now().astimezone() - timedelta(days=15)).isoformat()
        for fields, said in (({"applied_at": applied}, "Applied 15 days ago."),
                             ({"applied_at": applied, "next_action": "Call Dana back"}, "Applied 15 days ago. Call Dana back"),
                             ({"applied_at": applied, "status": "responded"}, "Applied 15 days ago."),
                             # With no day on record, the line isn't left empty.
                             ({"applied_at": None}, "Follow up")):
            with self.subTest(fields=fields):
                self.assertEqual(self.detail(**fields), said)


class ReplyBeforeFollowUp(Base):
    """#536: a job with mail that may be its reply isn't also one to chase. Once the mail is dismissed, the follow-up
    is back if it's still due."""

    def setUp(self):
        super().setUp()
        past = (date.today() - timedelta(days=2)).isoformat()
        self.job = self.add(source_id="acme", company="Acme Robotics", status="applied", applied_at=store.now(),
                            next_action="Follow up", next_action_date=past)

    def kinds(self):
        state = server.build_state(self.conn, CFG)
        return sorted(o["kind"] for o in state["orders"] if o["job_id"] == self.job), state

    def test_a_possible_reply_isnt_also_a_follow_up_until_its_dismissed(self):
        self.assertEqual(self.kinds()[0], ["Follow up"])
        store.log_event(self.conn, self.job, store.REPLY_DETECTED, "From a recruiter at Acme Robotics")
        kinds, state = self.kinds()
        self.assertEqual(kinds, ["Possible reply"])
        # It opens at Overview, where the mail, Log the reply and Dismiss are.
        self.assertEqual(next(o for o in state["orders"] if o["kind"] == "Possible reply")["drawer"], "overview")
        self.assertEqual(state["stats"]["follow_ups"], 0)  # The header's count agrees.
        store.log_event(self.conn, self.job, store.REPLY_DISMISSED, "")
        kinds, state = self.kinds()
        self.assertEqual(kinds, ["Follow up"])
        self.assertEqual(state["stats"]["follow_ups"], 1)

    def test_nor_gone_quiet_nor_reach_out(self):
        long_ago = (datetime.now(UTC) - timedelta(days=CFG["run"]["quiet_days"] + 1)).isoformat(timespec="seconds")
        self.conn.execute("UPDATE jobs SET applied_at = ?, next_action = '', next_action_date = NULL WHERE id = ?",
                          (long_ago, self.job))
        self.assertEqual(self.kinds()[0], ["Gone quiet"])
        store.log_event(self.conn, self.job, store.REPLY_DETECTED, "From Acme Robotics")
        self.assertEqual(self.kinds()[0], ["Possible reply"])
        recent = (datetime.now(UTC) - timedelta(days=min(pagestate.REACH_OUT_DAYS))).isoformat(timespec="seconds")
        other = self.add(source_id="other", company="Initech", status="applied", applied_at=recent)
        store.log_event(self.conn, other, store.REPLY_DETECTED, "From Initech")
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertFalse([o for o in orders if o["kind"] == "Reach out"])


class InterviewsAboveSetup(Base):
    """#558: an interview this week, and a round that's just over, are the most time-bound things on the list, so they
    sit right under Send, above Finish setup and Follow up. The day before a round, Upcoming comes first, above Send."""

    def setUp(self):
        super().setUp()
        todos = [{"what": f"profile/file-{n}.md is still the fictional example's.", "fix": "Replace it."} for n in range(4)]
        patcher = mock.patch.object(doctor, "workspace_todos", return_value=todos)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.today = date.today()
        past = (self.today - timedelta(days=2)).isoformat()
        self.add(source_id="due", company="Marlow", status="applied", applied_at=store.now(), next_action="Follow up",
                 next_action_date=past)
        for n, company in enumerate(("Kestrel", "Quill")):
            self.add(source_id=f"r{n}", company=company, status="ready", fit="strong", score=80 - n)
        self.job = self.add(source_id="bw", company="Brightwater", status="applied", applied_at=store.now())
        store.set_status(self.conn, self.job, "interviewing")

    def round(self, at, kind="phone_screen"):
        interviews.add_round(self.conn, self.job, {"at": at, "kind": kind, "with_whom": "Dana"})

    def kinds(self):
        return [group["kind"] for group in server.build_state(self.conn, CFG)["inbox"]]

    def test_a_round_three_days_out_and_one_over_today_come_right_after_send(self):
        self.round(f"{(self.today + timedelta(days=3)).isoformat()}T10:00")
        self.round(f"{self.today.isoformat()}T00:00", kind="technical")
        kinds = self.kinds()
        shown = [k for k in kinds if k in ("Send", "Upcoming", "How it went", "Finish setup", "Follow up")]
        self.assertEqual(shown[0], "Send")
        self.assertEqual(sorted(shown[1:3]), ["How it went", "Upcoming"])
        self.assertEqual(shown[3:], ["Finish setup", "Follow up"])

    def test_the_day_before_a_round_upcoming_comes_above_send(self):
        self.round(f"{(self.today + timedelta(days=1)).isoformat()}T10:00")
        kinds = self.kinds()
        self.assertLess(kinds.index("Upcoming"), kinds.index("Send"))

    def test_send_still_comes_before_a_round_days_away(self):
        self.round(f"{(self.today + timedelta(days=5)).isoformat()}T10:00")
        kinds = self.kinds()
        self.assertLess(kinds.index("Send"), kinds.index("Upcoming"))
        self.assertLess(kinds.index("Upcoming"), kinds.index("Finish setup"))

    def test_every_item_is_still_in_the_lists_order_of_urgency(self):
        self.round(f"{(self.today + timedelta(days=1)).isoformat()}T10:00")
        self.round(f"{(self.today + timedelta(days=4)).isoformat()}T10:00", kind="onsite")
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertEqual([o["rank"] for o in orders], sorted(o["rank"] for o in orders))


class AfterTheReply(Base):
    """#754: a job that heard back is on To do once while it has nothing dated, and once when its next step is within a
    week, so an offer or an interview never first shows on the day."""

    def setUp(self):
        super().setUp()
        self.today = date.today()

    def job(self, status, step="", days=None, **kw):
        on = None if days is None else (self.today + timedelta(days=days)).isoformat()
        return self.add(source_id=f"{status}-{len(self.conn.execute('SELECT 1 FROM jobs').fetchall())}", company="Brightwater",
                        title="Firmware Engineer", description="", status=status, applied_at=store.now(), response_at=store.now(),
                        next_action=step, next_action_date=on, **kw)

    def items(self, job):
        return [o for o in server.build_state(self.conn, CFG)["orders"] if o["job_id"] == job]

    def test_each_stage_after_a_reply_has_one_item_by_when_its_step_is(self):
        due = {"responded": "Follow up", "interviewing": "Act now", "offer": "Act now"}
        for status, on_the_day in due.items():
            for step, days, kinds in (("", None, ["Set a day"]), ("Send references", None, ["Set a day"]),
                                      ("Send references", -3, [on_the_day]), ("Send references", 0, [on_the_day]),
                                      ("Send references", 1, ["Upcoming"]), ("Send references", 7, ["Upcoming"]), ("", 4, ["Upcoming"]),
                                      ("Send references", 8, [])):
                with self.subTest(status=status, step=step, days=days):
                    self.assertEqual([o["kind"] for o in self.items(self.job(status, step, days))], kinds)

    def test_other_stages_have_none(self):
        for status in ("new", "shortlisted", "applied", "rejected", "withdrawn", "ghosted", "accepted"):
            for days in (None, 3):
                with self.subTest(status=status, days=days):
                    kinds = {o["kind"] for o in self.items(self.job(status, "Send references" if days else "", days))}
                    self.assertFalse(kinds & {"Set a day", "Upcoming"})

    def test_each_says_what_to_write_down_and_opens_where(self):
        for status, step, focus, said in (
                ("responded", "", "step", "They wrote back. Write down what you owe them and by when."),
                ("interviewing", "", "round", "Add the interview's day."),
                ("offer", "", "terms", "Write down the day they need your answer by."),
                ("responded", "Send references", "step", "Send references has no day yet."),
                ("interviewing", "Send references", "round", "Send references has no day yet."),
                ("offer", "Send references", "step", "Send references has no day yet.")):
            with self.subTest(status=status, step=step):
                (item,) = self.items(self.job(status, step))
                self.assertEqual((item["detail"], item["drawer"], item["focus"]), (said, "overview", focus))

    def test_a_step_coming_up_says_its_day_and_what_it_is(self):
        (item,) = self.items(self.job("offer", "Answer the offer", 1))
        self.assertEqual((item["detail"], item["rank"]), ("Tomorrow. Answer the offer.", store.TODO_URGENT))
        day = self.today + timedelta(days=5)
        (item,) = self.items(self.job("interviewing", "Panel, with Dana?", 5))
        self.assertEqual((item["detail"], item["rank"]), (f"{day:%a %b} {day.day}. Panel, with Dana?", store.TODO_ROUND))

    def test_they_come_right_after_send_with_offers_first(self):
        self.job("responded")
        self.job("interviewing")
        self.job("offer")
        self.add(source_id="r", company="Quill", status="ready", fit="strong", score=80)
        self.add(source_id="n", company="Kestrel", status="new", description="Firmware for robots. " * 30)
        orders = server.build_state(self.conn, CFG)["orders"]
        kinds = [o["kind"] for o in orders]
        self.assertEqual(kinds[kinds.index("Send"):kinds.index("Send") + 4], ["Send", "Set a day", "Set a day", "Set a day"])
        self.assertLess(kinds.index("Set a day"), kinds.index("Judge") if "Judge" in kinds else len(kinds))
        stages = {j["id"]: j["status"] for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual([stages[o["job_id"]] for o in orders if o["kind"] == "Set a day"], ["offer", "interviewing", "responded"])

    def test_a_round_is_the_jobs_one_item_and_once_its_done_with_the_next_is_asked_for(self):
        for days, notes, kinds in ((3, "", ["Upcoming"]), (12, "", []), (-1, "", ["How it went"]), (-1, "Went well.", ["Set a day"]),
                                   (-9, "", ["Set a day"])):
            with self.subTest(days=days, notes=notes):
                job = self.job("interviewing")
                day = (self.today + timedelta(days=days)).isoformat()
                interviews.add_round(self.conn, job, {"at": day, "kind": "onsite", "notes": notes})
                self.assertEqual([o["kind"] for o in self.items(job)], kinds)

    def test_a_round_booked_covers_a_step_of_your_own_until_its_due(self):
        for step_days, round_days, kinds in ((None, 3, ["Upcoming"]), (None, 12, []), (2, 5, ["Upcoming"]), (2, 12, ["Upcoming"])):
            with self.subTest(step=step_days, round=round_days):
                job = self.job("interviewing", "Send references", step_days)
                interviews.add_round(self.conn, job, {"at": (self.today + timedelta(days=round_days)).isoformat()})
                self.assertEqual([o["kind"] for o in self.items(job)], kinds)

    def test_the_step_a_round_that_passed_left_behind_isnt_a_step(self):
        # Nothing clears a round's step the day after it, so it stood with a day gone by and the job had no item at all.
        job = self.job("interviewing")
        interviews.add_round(self.conn, job, {"at": (self.today + timedelta(days=1)).isoformat(), "kind": "technical"})
        gone = (self.today - timedelta(days=6)).isoformat()
        self.conn.execute("UPDATE rounds SET at = ?", (gone,))
        self.conn.execute("UPDATE jobs SET next_action_date = ? WHERE id = ?", (gone, job))
        (item,) = self.items(job)
        self.assertEqual((item["kind"], item["detail"]), ("Set a day", "Add the next interview's day."))

    def test_mail_to_read_comes_first(self):
        job = self.job("interviewing")
        store.log_event(self.conn, job, store.REPLY_DETECTED, "From a recruiter at Brightwater")
        self.assertEqual([o["kind"] for o in self.items(job)], ["Possible reply"])

    def test_once_an_offer_is_taken_wrap_up_covers_what_has_no_day(self):
        replied, dated = self.job("responded"), self.job("interviewing", "Panel", 2)
        self.job("accepted", closed_out_at=(datetime.now(UTC) + timedelta(minutes=1)).isoformat())
        self.assertEqual([[o["kind"] for o in self.items(job)] for job in (replied, dated)], [[], ["Upcoming"]])

    def test_the_demo_lists_its_offer_and_its_interview(self):
        demo.load(self.conn, CFG)
        state = server.build_state(self.conn, CFG)
        for status in ("offer", "interviewing"):
            for job in (j for j in state["jobs"] if j["status"] == status):
                with self.subTest(status=status, job=job["title"]):
                    kinds = [o["kind"] for o in state["orders"] if o["job_id"] == job["id"]]
                    self.assertEqual(len(kinds), 1, kinds)
                    self.assertIn(kinds[0], ("Upcoming", "Act now", "Set a day"))

    def test_a_day_that_isnt_one_doesnt_stop_the_page(self):
        job = self.job("offer", "Answer the offer")
        self.conn.execute("UPDATE jobs SET next_action_date = '2026-02-30' WHERE id = ?", (job,))
        server.build_state(self.conn, CFG)


class Badge(Base):
    """#559: the rail's To do number counts what needs a decision now. Once drafts exist, setup is told apart: a mark of
    its own beside the number, still listed under Finish setup, rather than half the number for a week."""

    def setUp(self):
        super().setUp()
        todos = [{"what": f"profile/file-{n}.md is still the fictional example's.", "fix": "Replace it."} for n in range(4)]
        patcher = mock.patch.object(doctor, "workspace_todos", return_value=todos)
        patcher.start()
        self.addCleanup(patcher.stop)
        past = (date.today() - timedelta(days=2)).isoformat()
        self.add(source_id="due", company="Marlow", status="applied", applied_at=store.now(), next_action="Follow up",
                 next_action_date=past)

    def badges(self):
        state = server.build_state(self.conn, CFG)
        counted: dict[str, list[str]] = {}
        for order in state["orders"]:
            counted.setdefault(order["badge"] or "", []).append(order["kind"])
        return counted, state

    def test_with_drafts_the_number_counts_sends_and_follow_ups_and_setup_is_apart(self):
        for n, company in enumerate(("Kestrel", "Quill", "Halcyon", "Brightwater")):
            self.add(source_id=f"r{n}", company=company, status="ready", fit="strong", score=80 - n, ready_at=store.now())
        counted, state = self.badges()
        self.assertEqual(sorted(counted["now"]), ["Follow up", "Send", "Send", "Send", "Send"])
        self.assertEqual(counted["setup"], ["Finish setup"] * 4)
        # Still listed in full under Finish setup.
        group = next(g for g in state["inbox"] if g["kind"] == "Finish setup")
        self.assertEqual(len(group["orders"]), 4)

    def test_a_blocked_first_draft_counts_as_a_draft(self):
        self.add(source_id="b", company="Pemberton", status="needs_fix")
        counted, _ = self.badges()
        self.assertEqual(counted["setup"], ["Finish setup"] * 4)
        self.assertIn("Blocked", counted["now"])

    def test_before_any_draft_setup_counts_in_the_number(self):
        counted, _ = self.badges()
        self.assertEqual(sorted(counted["now"]), ["Finish setup"] * 4 + ["Follow up"])
        self.assertNotIn("setup", counted)

    def test_a_draft_sent_long_ago_still_counts_as_drafts_existing(self):
        self.add(source_id="s", company="Fenwick", status="applied", applied_at=store.now(), ready_at=store.now())
        self.assertEqual(self.badges()[0]["setup"], ["Finish setup"] * 4)

    def test_the_rail_and_the_browser_tab_count_by_it(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        rail = script[script.index("function renderRail("):]
        self.assertIn("todoCounts()", rail)
        self.assertIn("todoCounts()", script[script.index("\nfunction render("):])
        self.assertIn('id="count-todo-setup"', (server.STATIC / "index.html").read_text(encoding="utf-8"))


class FieldReportOutOfDate(Base):
    """#547: the field report names jobs as they stood when the run ended. When one it names changes state, such as a
    blocked draft that Refresh fixed, or To do's Send first moves to another draft, the report says it's out of date
    and names the current pick, so the report and the list never disagree unsaid."""

    def setUp(self):
        super().setUp()
        self.bw = self.add(source_id="bw", company="Brightwater", title="Firmware Engineer", status="ready", fit="strong", score=80)
        self.quill = self.add(source_id="q", company="Quill", title="Controls Engineer", status="ready", fit="good", score=70)
        self.pem = self.add(source_id="pm", company="Pemberton", title="Robotics Engineer", status="needs_fix", fit="good", score=75)
        daily.save_briefing(self.conn, "Send Brightwater (Firmware Engineer) first. Blocked by the assay: Pemberton.",
                            {self.bw: "ready", self.quill: "ready", self.pem: "needs_fix"}, self.bw)
        # Written a little while ago, so what's done in the test comes after it.
        self.conn.execute("UPDATE briefings SET ts = ?", ((datetime.now(UTC) - timedelta(minutes=5)).isoformat(timespec="seconds"),))

    def report(self):
        return server.build_state(self.conn, CFG)["briefing"]

    def test_as_written_it_isnt_out_of_date(self):
        report = self.report()
        self.assertEqual((report["since"], report["changed"], report["pick"]), ({}, [], None))
        self.assertNotIn("named", report)  # What it was written against stays on the server.

    def sent_before(self, source_id, status="applied"):
        """An application recorded before the report, and what it's come to."""
        job = self.add(source_id=source_id, company=source_id.title(), title="Controls Engineer")
        long_ago = (datetime.now(UTC) - timedelta(days=20)).isoformat(timespec="seconds")
        store.set_status(self.conn, job, "applied")
        if status != "applied":
            store.set_status(self.conn, job, status)
        self.conn.execute("UPDATE events SET ts = ? WHERE job_id = ?", (long_ago, job))
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ? WHERE id = ?", (long_ago, long_ago[:10], job))
        self.conn.execute("DELETE FROM meta WHERE key = ?", (store.SENT_SINCE,))
        return job

    def test_an_application_put_back_isnt_one_you_applied_to(self):
        ghosted, replied, closed = self.sent_before("fenwick", "ghosted"), self.sent_before("alder"), self.sent_before("kestrel", "withdrawn")
        server.apply_action(self.conn, ghosted, {"action": "reopen"}, CFG)
        server.apply_action(self.conn, replied, {"action": "heard_back", "kind": "reply"}, CFG)
        server.apply_action(self.conn, replied, {"action": "back_a_stage"}, CFG)
        self.assertEqual(tracking.readd_applied(self.conn, closed, "", ""), "moved")
        self.assertEqual({store.get_job(self.conn, job)["status"] for job in (ghosted, replied, closed)}, {"applied"})
        self.assertEqual(self.report()["since"], {})
        # And one sent since still is, beside them.
        store.set_status(self.conn, self.bw, "applied")
        self.assertEqual(self.report()["since"], {"applied": 1})

    def test_one_recorded_since_counts_whatever_day_it_was_sent(self):
        earlier = (date.today() - timedelta(days=3)).isoformat()
        server.apply_action(self.conn, self.quill, {"action": "applied_without_draft", "date": earlier}, CFG)
        self.assertEqual(self.report()["since"], {"applied": 1})
        server.apply_action(self.conn, self.bw, {"action": "status", "status": "applied", "date": earlier, "anyway": True}, CFG)
        self.assertEqual(self.report()["since"], {"applied": 2})
        server.apply_action(self.conn, self.bw, {"action": "undo"}, CFG)
        self.assertEqual(self.report()["since"], {"applied": 1})
        # The next report has it.
        daily.save_briefing(self.conn, "Nothing new.", {}, None)
        self.assertEqual(self.report()["since"], {})

    def test_one_sent_before_isnt_since_for_its_day_put_right(self):
        old = self.sent_before("fenwick")
        store.set_status(self.conn, self.bw, "applied")  # So what's recorded since is on file.
        server.apply_action(self.conn, old, {"action": "edit", "fields": {"applied_on": date.today().isoformat()}}, CFG)
        self.assertEqual(self.report()["since"], {"applied": 1})

    def test_a_workspace_from_before_this_goes_by_when_each_was_first_sent(self):
        self.sent_before("fenwick")
        for job in (self.bw, self.quill):
            store.set_status(self.conn, job, "applied")
        self.conn.execute("DELETE FROM meta WHERE key = ?", (store.SENT_SINCE,))
        self.assertEqual(self.report()["since"], {"applied": 2})
        store.set_status(self.conn, self.pem, "applied")
        self.assertEqual(self.report()["since"], {"applied": 3})

    def test_a_pass_of_pyrites_own_isnt_yours(self):
        gone = date.today() - timedelta(days=1)
        expired = self.add(source_id="ex", company="Tessellate", title="Controls Engineer", source_key="manual", description=f"Build test rigs. Apply by {spelled(gone)}.")
        judged = self.add(source_id="sk", company="Alder", title="Controls Engineer")
        self.assertEqual(discover.settle_expired(self.conn, cfg=CFG), [expired])
        pipeline.apply_triage(self.conn, judged, "skip", "Needs a decade of people management.")
        self.assertEqual(self.report()["since"], {"expired": 1, "judged": 1})
        server.apply_action(self.conn, self.quill, {"action": "status", "status": "passed", "note": "Too far"}, CFG)
        self.assertEqual(self.report()["since"], {"expired": 1, "judged": 1, "passed": 1})
        # Put back and passed on by you, it's yours.
        server.apply_action(self.conn, expired, {"action": "unpass"}, CFG)
        self.assertEqual(self.report()["since"], {"judged": 1, "passed": 1})
        server.apply_action(self.conn, expired, {"action": "status", "status": "passed"}, CFG)
        self.assertEqual(self.report()["since"], {"judged": 1, "passed": 2})

    def test_a_pass_by_wrapping_up_after_an_offer_is_yours(self):
        taken = self.sent_before("fenwick", "offer")
        server.apply_action(self.conn, taken, {"action": "accept"}, CFG)
        server.apply_action(self.conn, taken, {"action": "wrap_up", "which": "drafts"}, CFG)
        self.assertEqual(self.report()["since"], {"passed": 3})

    def test_a_blocked_draft_fixed_since_is_named_with_where_it_is_now(self):
        store.set_status(self.conn, self.pem, "ready")
        self.assertEqual(self.report()["changed"], [{"name": "Pemberton (Robotics Engineer)", "now": "ready to send"}])
        # Pemberton is a good fit, so the pick stays Brightwater's.
        self.assertIsNone(self.report()["pick"])

    def test_a_draft_blocked_since_is_named_too(self):
        store.set_status(self.conn, self.quill, "needs_fix")
        self.assertEqual(self.report()["changed"], [{"name": "Quill (Controls Engineer)", "now": "blocked by the assay"}])

    def test_when_send_first_moves_the_report_names_the_current_pick(self):
        soon = date.today() + timedelta(days=1)
        self.conn.execute("UPDATE jobs SET description = ? WHERE id = ?", (f"Applications accepted until {spelled(soon)}.", self.quill))
        report = self.report()
        self.assertEqual(report["changed"], [])
        self.assertEqual(report["pick"], {"was": "Brightwater (Firmware Engineer)", "now": "Quill (Controls Engineer)"})
        # The same draft To do tags Send first.
        sends = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send"]
        self.assertEqual((sends[0]["job_id"], sends[0].get("first")), (self.quill, True))

    def test_applying_to_its_pick_is_said_once_and_the_pick_moves_on(self):
        store.set_status(self.conn, self.bw, "applied")
        report = self.report()
        self.assertEqual(report["since"], {"applied": 1})
        self.assertEqual(report["changed"], [])  # Said already, as applied.
        self.assertEqual(report["pick"], {"was": "Brightwater (Firmware Engineer)", "now": "Quill (Controls Engineer)"})

    def test_nothing_left_to_send_is_a_pick_of_none(self):
        for job in (self.bw, self.quill):
            store.set_status(self.conn, job, "applied")
        self.assertEqual(self.report()["pick"], {"was": "Brightwater (Firmware Engineer)", "now": None})

    def test_a_report_from_before_this_was_kept_says_only_what_it_did(self):
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES (?, 'An older report.')", (store.now(),))
        store.set_status(self.conn, self.pem, "ready")
        report = self.report()
        self.assertEqual((report["changed"], report["pick"]), ([], None))

    def test_the_page_says_what_changed_and_the_current_pick(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        shown = script[script.index("function drawBriefing("):script.index("// Checking again rebuilds")]
        self.assertIn("b.changed", shown)
        self.assertIn("b.pick", shown)
