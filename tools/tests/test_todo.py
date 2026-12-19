"""The To do list as a morning's advice: which draft to send first, where sending sits among everything else, and what
to do with postings no run has judged yet. Pyrite advises here and never acts: each item says what to do and opens
where it's done."""
import unittest
import unittest.mock as mock
from datetime import date, timedelta

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, Base

from pyrite import daily, doctor, pipeline, server, store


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

    def test_a_draft_with_no_verdict_comes_after_the_judged_ones(self):
        # One tailored by hand before any run judged it has no fit to go by.
        self.ready("Unjudged", None, 99)
        self.ready("Stretch", "stretch", 10)
        self.assertEqual([o["text"].split(":")[0] for o in self.sends()], ["Stretch", "Unjudged"])

    def test_a_close_deadline_still_leads_whatever_the_fit(self):
        tomorrow = date.today() + timedelta(days=1)
        self.ready("Strong", "strong", 90)
        self.ready("Closing", "stretch", 40, description=f"Applications accepted until {spelled(tomorrow)}.")
        sends = self.sends()
        self.assertEqual([o["text"].split(":")[0] for o in sends], ["Closing", "Strong"])
        self.assertIn("Apply by tomorrow", sends[0]["detail"])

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


class FieldReport(unittest.TestCase):
    """#526: the report's "send first" is the top of every draft that can go, whichever run wrote it."""
    NOTHING = dict.fromkeys(daily.FITS, 0)

    def test_a_run_that_wrote_nothing_still_names_the_draft_waiting_to_go_first(self):
        said = daily.briefing(self.NOTHING, 0, [], [], [], ("Brightwater (Firmware Engineer)", "Motor control is the core.", True))
        self.assertEqual(said, "No new postings to judge. Nothing was waiting to be tailored. Send Brightwater (Firmware "
                               "Engineer) first, a draft from an earlier run that is still waiting. Motor control is the core.")

    def test_one_of_todays_drafts_is_named_after_the_list_of_them(self):
        said = daily.briefing({**self.NOTHING, "strong": 1}, 0, ["Quill (Engineer)"], [], [], ("Quill (Engineer)", "", False))
        self.assertEqual(said, "Judged 1 new posting: 1 strong, 0 good, 0 a stretch and 0 skipped. 1 resume is ready: "
                               "Quill (Engineer). Send Quill (Engineer) first.")

    def test_nothing_to_send_says_nothing_of_sending(self):
        self.assertNotIn("Send", daily.briefing(self.NOTHING, 0, [], ["Pemberton (Engineer)"], [], None))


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

    def test_with_nothing_ready_setup_still_comes_first(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE status = 'ready'")
        self.assertEqual(self.kinds()[0], "Finish setup")

    def test_every_item_is_in_the_lists_order_of_urgency(self):
        orders = server.build_state(self.conn, CFG)["orders"]
        self.assertEqual([o["rank"] for o in orders], sorted(o["rank"] for o in orders))

    def test_send_stays_open_for_all_it_lists(self):
        for n in range(4):
            self.add(source_id=f"more{n}", company=f"More{n}", status="ready", fit="good", score=50)
        group = next(g for g in server.build_state(self.conn, CFG)["inbox"] if g["kind"] == "Send")
        self.assertEqual(len(group["orders"]), server.SEND_LISTED)
        self.assertEqual(group["open_up_to"], server.SEND_LISTED)
        # Other groups keep the page's own limit.
        self.assertIsNone(next(g for g in server.build_state(self.conn, CFG)["inbox"] if g["kind"] == "Finish setup")["open_up_to"])
        self.assertTrue("group.open_up_to" in (server.STATIC / "app.js").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
