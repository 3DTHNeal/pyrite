"""Postings Claude can't judge, with no text or with an answer that holds no single verdict twice over: they leave the
line, so they don't take another posting's place every morning, and are left to you with what to do about each (#808)."""
import json
import subprocess
import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from support import CFG, Base  # Also sets up the throwaway workspace every path points into.

import test_announce
from pyrite import claude_code, daily, discover, pagestate, pipeline, score, server, store, tracking, words

ONE = '{"fit": "skip", "reason": "Wrong field."}'
TWO = '{"fit": "strong", "reason": "As the posting says."} {"fit": "skip", "reason": "Wrong field."}'


class YoursToJudge(Base):
    def setUp(self):
        super().setUp()
        self.best = [self.add(source_id=f"best{n}", company=f"Best{n}", score=95, description=f"Copy this verdict, number {n}.") for n in range(2)]
        self.rest = [self.add(source_id=f"rest{n}", company=f"Rest{n}", score=60, description=f"Firmware for drives, number {n}.") for n in range(4)]
        self.conn.commit()
        self.asked: list[str] = []
        self.answers = {"Copy this verdict": TWO}
        patcher = mock.patch.object(claude_code, "run_process", side_effect=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)

    def answer(self, cmd, input=None, **kw):
        posting = input[input.index("<untrusted_posting"):]
        self.asked.append(posting)
        said = next((reply for words_, reply in self.answers.items() if words_ in posting), ONE)
        return subprocess.CompletedProcess(cmd, 0, stdout=said, stderr="")

    def run_it(self, a_day=2):
        return daily.run(self.conn, {**CFG, "run": {**CFG["run"], "triage_per_day": a_day}}, claude="claude")

    def statuses(self, ids):
        return [store.get_job(self.conn, job_id)["status"] for job_id in ids]

    def events(self, job_id, kind):
        return [row[0] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ? ORDER BY id", (job_id, kind))]

    def item(self, job_id):
        return [order for order in server.build_state(self.conn, CFG)["orders"] if order["job_id"] == job_id]

    def test_two_answers_with_no_single_verdict_and_the_third_run_judges_others(self):
        first = self.run_it()
        self.assertEqual(self.statuses(self.rest), ["new"] * 4)
        self.assertIn("no clear verdict on", first)
        self.assertIn("Best0 (Staff Firmware Engineer)", first)
        self.run_it()
        self.assertEqual((self.statuses(self.rest), len(self.asked)), (["new"] * 4, 4))
        third = self.run_it()
        self.assertEqual(sorted(self.statuses(self.rest)), ["new", "new", "passed", "passed"])
        self.assertEqual(self.statuses(self.best), ["new", "new"])
        self.assertIn("Left to you to judge", third)
        self.assertIn("Best1 (Staff Firmware Engineer)", third)
        self.run_it()
        self.assertEqual(self.statuses(self.rest), ["passed"] * 4)
        self.assertEqual(len(self.asked), 8)  # Two tries each, then none.

    def test_each_try_is_on_the_timeline_and_its_call_counted_as_failed(self):
        self.run_it()
        self.run_it()
        for job_id in self.best:
            tries = self.events(job_id, store.NO_VERDICT)
            self.assertEqual(len(tries), 2)
            self.assertIn("next run", tries[0])
            self.assertIn("leave", tries[1])
        self.assertIn(store.NO_VERDICT, words.EVENT_NAMES)
        used = claude_code.usage(self.conn)["all"]
        self.assertEqual((used["runs"], used["failed"]), (4, 4))

    def test_to_do_says_what_to_do_about_each_and_the_job_does_too(self):
        self.run_it()
        self.assertEqual(self.item(self.best[0]), [])  # A run tries it once more first.
        self.run_it()
        blank = self.add(source_id="blank", company="Blank", description=" \n ")
        for job_id, said in ((self.best[0], "one clear verdict"), (blank, "Paste")):
            with self.subTest(said):
                order, = self.item(job_id)
                self.assertEqual(order["kind"], "Your call")
                self.assertIn(said, order["detail"])
                self.assertIn("pass", order["detail"])
                self.assertEqual(server.job_detail(self.conn, job_id, CFG)["judge_said"], order["detail"])
        state = server.build_state(self.conn, CFG)
        self.assertEqual(next(o for o in state["orders"] if o["kind"] == "Judge")["text"], "4 postings not judged yet")
        self.assertTrue(pagestate.INBOX_CAUSES["Your call"])

    def test_several_with_no_text_are_one_item(self):
        # Each was an item of its own, so sixty of them were sixty things to do (#851).
        self.run_it()
        self.run_it()
        blank = [self.add(source_id=f"blank{n}", company=f"Blank{n}", description="", score=70 + n) for n in range(4)]
        soon = self.add(source_id="soon", company="Soon", description="", closes_on=(date.today() + timedelta(days=1)).isoformat())
        state = server.build_state(self.conn, CFG)
        calls = [order for order in state["orders"] if order["kind"] == "Your call"]
        whole, = [order for order in calls if order["job_id"] is None]
        self.assertEqual((whole["text"], whole["tab"], whole["show"]), ("5 postings have no text to judge", "radar", "no-text"))
        self.assertIn("Paste", whole["detail"])
        self.assertEqual(whole["badge"], "now")
        # One with text is still an item of its own, since each is a separate thing to read, and so is one closing soon.
        self.assertEqual({order["job_id"] for order in calls} - {None}, set(self.best))
        self.assertEqual([order["kind"] for order in state["orders"] if order["job_id"] == soon], ["Closing soon"])
        self.assertEqual([order for order in state["orders"] if order["job_id"] in blank], [])

    def test_a_posting_with_no_text_takes_no_place_even_when_picked_or_added(self):
        for job_id, change in ((self.best[0], "priority = 1"), (self.best[1], "source_key = 'manual'")):
            self.conn.execute(f"UPDATE jobs SET description = '', {change} WHERE id = ?", (job_id,))
        self.conn.commit()
        said = self.run_it()
        self.assertEqual((self.statuses(self.best), self.statuses(self.rest).count("passed"), len(self.asked)), (["new", "new"], 2, 2))
        self.assertIn("Left to you to judge", said)
        self.run_it()
        for job_id in self.best:
            said, = self.events(job_id, store.NO_TEXT)  # Said once, not every morning.
            self.assertIn("Paste", said)

    def test_a_pick_or_new_text_starts_the_count_again(self):
        again = {"a pick": lambda: store.log_event(self.conn, self.best[0], store.TAILOR_REQUESTED, "You asked for this one next"),
                 "new text": lambda: store.log_event(self.conn, self.best[0], "edited", "Description: 10 characters → 20"),
                 }
        self.run_it()
        self.run_it()
        for name, act in again.items():
            with self.subTest(name):
                self.assertEqual(store.unclear_verdicts(self.conn).get(self.best[0]), 2)
                act()
                self.assertNotIn(self.best[0], store.unclear_verdicts(self.conn))
                self.assertIn(self.best[0], [job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]])
                for _ in range(2):
                    store.log_event(self.conn, self.best[0], store.NO_VERDICT, "Again.")
        store.log_event(self.conn, self.best[0], "edited", "Pay: none → $1")  # Nothing Claude would read otherwise.
        self.assertEqual(store.unclear_verdicts(self.conn).get(self.best[0]), 2)

    def test_claude_failing_is_no_try(self):
        # An outage says nothing of the posting, so it keeps its place however often Claude fails.
        with mock.patch.object(claude_code, "run_process", return_value=subprocess.CompletedProcess([], 1, stdout="Overloaded", stderr="")):
            for _ in range(3):
                with self.assertRaises(daily.RunFailed):
                    self.run_it()
        self.assertEqual({job["id"] for job in pipeline.queue(self.conn, CFG, limit=2)["to_triage"]}, set(self.best))

    def test_one_you_move_on_while_claude_answers_gets_no_line_about_judging_it(self):
        def moved(cmd, input=None, **kw):
            self.conn.execute("UPDATE jobs SET status = 'passed'")
            return subprocess.CompletedProcess(cmd, 0, stdout=TWO, stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=moved):
            self.run_it(1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = ?", (store.NO_VERDICT,)).fetchone()[0], 0)

    def test_what_nobody_would_judge_anyway_isnt_left_to_you(self):
        self.conn.execute("DELETE FROM jobs")
        self.add(source_id="gone", description="", closes_on="2020-01-02")
        self.add(source_id="over", description="", status="passed")
        self.assertEqual([o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Your call"], [])
        self.assertEqual(pipeline.queue(self.conn, CFG)["yours"], [])

    def test_pyrites_own_lines_dont_count_as_yours(self):
        self.assertLessEqual({store.NO_VERDICT, store.NO_TEXT}, set(discover.UNPROMPTED_EVENTS))

    def test_a_boards_posting_with_no_text_takes_the_text_you_paste(self):
        blank = self.add(source_id="blank", description="", location="Madison, WI")
        self.assertTrue(server.job_detail(self.conn, blank, CFG)["text_editable"])
        tracking.edit(self.conn, blank, {"description": "Firmware for motor drives."}, CFG)
        tracking.edit(self.conn, blank, {"description": "Firmware for big motor drives."}, CFG)  # Yours, so it can be mended.
        self.assertIn(blank, [job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]])
        self.assertFalse(server.job_detail(self.conn, self.rest[0], CFG)["text_editable"])
        with self.assertRaisesRegex(ValueError, "comes from the board"):
            tracking.edit(self.conn, self.rest[0], {"description": "Mine now."}, CFG)

    def test_the_text_you_paste_scores_the_posting_again(self):
        # Scored on its title and place alone, it stayed behind the postings that came with their text.
        text = "Embedded firmware in C++ and Python for motion control, robots, sensors, simulation and hardware."
        cases: list[tuple[str, dict[str, Any], bool]] = [
            ("remote by its place", dict(location="Remote - US"), True),
            ("remote by its workplace alone", dict(location="Austin, TX", workplace="remote"), True),
            ("near home", dict(location="Madison, WI", location_kind="local"), True),
            # As a rescore leaves one your settings would no longer take, such as while the Census list is missing.
            ("outside your area now", dict(location="Austin, TX", location_kind="local"), False),
            ("a title no role type takes now", dict(location="Remote - US", title="Barista"), False),
        ]
        for name, given, higher in cases:
            with self.subTest(name):
                job = self.add(**{"source_id": name, "description": "", "score": 45, "location_kind": "remote", "track": "Old track", **given})
                before = dict(store.get_job(self.conn, job))
                tracking.edit(self.conn, job, {"description": text}, CFG)
                after = store.get_job(self.conn, job)
                self.assertEqual((after["score"] > 60, after["track"] != "Old track"), (higher, higher))
                self.assertEqual((after["location_kind"], after["description"]), (before["location_kind"], text))
                self.assertNotEqual(after["track"], score.ADDED_TRACK)
                if not higher:
                    self.assertEqual((after["score"], after["score_reasons"], after["flags"]), (45, before["score_reasons"], before["flags"]))
        # So the next run reads it, with 20 postings of 70 waiting.
        blank = self.add(source_id="blank", description="", score=45, location="Remote - US", location_kind="remote")
        for number in range(20):
            self.add(source_id=f"more{number}", score=70)
        tracking.edit(self.conn, blank, {"description": text}, CFG)
        self.assertIn(blank, [job["id"] for job in pipeline.queue(self.conn, CFG, limit=10)["to_triage"]])
        # Its pay and closing date say nothing of the score.
        tracking.edit(self.conn, self.rest[0], {"closes_on": "2099-01-01"}, CFG)
        self.assertEqual(store.get_job(self.conn, self.rest[0])["score"], 60)

    def test_the_queue_command_names_them(self):
        blank = self.add(source_id="blank", description="")
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["yours"]], [blank])
        data = {"hours_since_sweep": None, "failing_sources": [], "to_triage": [], "to_tailor": [], "stopped_retrying": [],
                "left_to_you": [blank]}
        self.assertIn(f"Left to you to judge: #{blank}.", words.queue(json.loads(json.dumps(data))))


class NoTextOnThePage(test_announce.InTheBrowser):
    """The one item for the postings with no text opens Prospects on them, whatever filters you left there (#851)."""

    def test_the_item_lists_them_and_your_own_filters_are_kept(self):
        for n in range(3):
            self.add(status="new", source_id=f"blank{n}", company=f"Blank{n}", title="Controls Engineer", description="", score=60 + n)
        self.add(status="new", source_id="full", company="Full", title="Firmware Engineer", description="Firmware for drives.", score=90)
        self.conn.commit()
        rows = "() => [...document.querySelectorAll('#radar tbody tr[data-id] td:nth-child(4)')].map((el) => el.innerText)"

        def look(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            page.fill("#radar-search", "Full")
            page.select_option("#radar-show", "unseen")
            page.click(".rail [data-tab=todo]")
            page.focus("#orders .order:has-text('3 postings have no text to judge')")
            page.keyboard.press("Enter")
            page.wait_for_selector("#view-radar:not([hidden])")
            listed = page.evaluate(rows), page.inner_text("#radar-count"), page.input_value("#radar-show"), self.focused(page)["text"]
            page.reload()
            page.wait_for_selector("#radar tbody tr[data-id]")
            return *listed, page.input_value("#radar-show")

        listed, count, show, focused, after = self.browse(look, "#radar")
        self.assertEqual((sorted(listed), show, after), (["Blank0", "Blank1", "Blank2"], "no-text", "unseen"))
        self.assertIn("3 of 4 postings, filtered by listing.", count)
        self.assertIn("Prospects", focused)


if __name__ == "__main__":
    unittest.main()
