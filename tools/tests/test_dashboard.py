"""The dashboard server: its defenses, the job lifecycle it drives, and the demo."""
import contextlib
import http.client
import io
import json
import re
import shutil
import sqlite3
import struct
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from datetime import UTC, date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, MODEL, Base, page_code

from pyrite import checks, claude_code, cli, demo, discover, doctor, interviews, pagestate, pay, pipeline, postings, refresh, server, store, words
from pyrite import score as scoring

# The example watches no company, since its own are made up (#447), so tests of a board's line watch a fictional one.
WATCHING = {**CFG, "watch": {**CFG["watch"], "greenhouse": {"sunnydale": "Sunnydale Labs"}}}


class Lifecycle(Base):
    def test_applied_sets_follow_up_and_reply_clears_it(self):
        job = self.add()
        store.set_status(self.conn, job, "applied", follow_up_days=7)
        row = store.get_job(self.conn, job)
        self.assertTrue(row["applied_at"])
        self.assertEqual(row["next_action"], "Follow up")
        self.assertEqual(row["next_action_date"], store.today_plus(7))
        store.set_status(self.conn, job, "responded")
        row = store.get_job(self.conn, job)
        self.assertTrue(row["response_at"])
        self.assertEqual(row["next_action"], "")

    def test_rejection_counts_as_hearing_back_only_if_applied(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "rejected")
        self.assertTrue(store.get_job(self.conn, job)["response_at"])
        other = self.add(source_id="2")
        store.set_status(self.conn, other, "rejected")
        self.assertIsNone(store.get_job(self.conn, other)["response_at"])

    def test_first_applied_date_survives_reopen(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        first = store.get_job(self.conn, job)["applied_at"]
        self.conn.execute("UPDATE jobs SET applied_at = '2026-01-01T00:00:00+00:00' WHERE id = ?", (job,))
        store.set_status(self.conn, job, "applied")
        self.assertEqual(store.get_job(self.conn, job)["applied_at"], "2026-01-01T00:00:00+00:00")
        self.assertNotEqual(first, "2026-01-01T00:00:00+00:00")

    def test_unknown_status_refused(self):
        with self.assertRaises(ValueError):
            store.set_status(self.conn, self.add(), "hired?")

    def test_a_status_put_back_takes_off_the_milestones_it_undoes(self):
        job = self.add()
        for status in ("applied", "responded", "interviewing", "offer", "interviewing"):
            store.set_status(self.conn, job, status)
        row = store.get_job(self.conn, job)
        self.assertIsNone(row["offer_at"])
        self.assertTrue(row["interview_at"] and row["response_at"])
        store.set_status(self.conn, job, "responded")
        row = store.get_job(self.conn, job)
        self.assertEqual((row["interview_at"], bool(row["response_at"])), (None, True))
        store.set_status(self.conn, job, "applied")
        row = store.get_job(self.conn, job)
        self.assertEqual((row["response_at"], row["interview_at"], row["offer_at"]), (None, None, None))
        self.assertTrue(row["applied_at"])  # Applying can't be undone.
        self.assertEqual(row["next_action"], "Follow up")
        # So the key numbers no longer count an interview or a reply that didn't happen.
        stats = server.build_state(self.conn, CFG)["stats"]
        self.assertEqual(stats["interviews"], 0)

    def test_only_a_move_back_between_open_stages_undoes_a_milestone(self):
        self.assertEqual(store.undone_milestones("offer", "applied"), ["response_at", "interview_at", "offer_at"])
        self.assertEqual(store.undone_milestones("interviewing", "responded"), ["interview_at"])
        self.assertEqual(store.undone_milestones("responded", "interviewing"), [])
        self.assertEqual(store.undone_milestones("interviewing", "rejected"), [])  # It closed from there.
        self.assertEqual(store.undone_milestones("rejected", "applied"), [])  # Reopen keeps what it reached.
        self.assertEqual(store.undone_milestones("ready", "shortlisted"), [])

    def test_days_since_applying_count_from_the_day_it_was_sent(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        # Late yesterday evening here: under a day ago for most of today, and still yesterday on the page.
        midnight = datetime.combine(date.today(), datetime.min.time()).astimezone()
        late = (midnight - timedelta(hours=2)).astimezone(UTC).isoformat(timespec="seconds")
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ?, status_changed_at = ? WHERE id = ?",
                          (late, (date.today() - timedelta(days=1)).isoformat(), late, job))
        found = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)
        self.assertEqual((found["days_since_applied"], found["days_in_status"]), (1, 1))

    def test_a_day_is_counted_where_you_are(self):
        evening = datetime(2026, 11, 28, 21, 30).astimezone()
        for stamp in (evening, datetime(2026, 11, 28, 6, 0).astimezone(), evening.astimezone(UTC)):
            with self.subTest(stamp):
                self.assertEqual(store.local_day(stamp.isoformat()), date(2026, 11, 28))
                self.assertEqual(store.quiet_days_since(stamp.isoformat(), today=date(2026, 12, 8)), 10)
        self.assertEqual(store.quiet_days_since(evening.isoformat(), today=date(2026, 11, 28)), 0)
        self.assertIsNone(store.quiet_days_since(None))


class Dashboard(Base):
    def test_ready_to_send_counts_only_what_can_go(self):
        ts = store.now()
        self.add(source_id="1", status="ready")
        self.add(source_id="2", status="ready", posting_closed_at=ts)
        state = server.build_state(self.conn, CFG)
        self.assertEqual((state["stats"]["ready"], state["stats"]["ready_closed"]), (1, 1))
        # The funnel still has every job at its stage, so its stages add up to every job.
        self.assertEqual(next(f["count"] for f in state["funnel"] if f["stage"] == "Ready to send"), 2)

    def test_the_header_counts_what_to_do_lists_under_send(self):
        # #525: with five ready, four changed since checked, the header said "5 ready to send" over "Send 1". And
        # past five, To do listed only five. Every ready draft is listed now, and the header counts only those it sends.
        changed = json.dumps({"ok": True, "checked": {"resume.md": "0"}})
        folder = MODEL.relative_to(store.ROOT).as_posix()
        for number in range(7):
            self.add(source_id=str(number), company=f"Company {number}", status="ready")
        stale = self.add(source_id="8", company="Company 8", status="ready", app_folder=folder, check_result=changed)
        state = server.build_state(self.conn, CFG)
        kinds = [order["kind"] for order in state["orders"] if order.get("job_id")]
        self.assertEqual((kinds.count("Send"), kinds.count("Check again")), (7, 1))
        self.assertIn(stale, [order["job_id"] for order in state["orders"] if order["kind"] == "Check again"])
        self.assertEqual((state["stats"]["to_send"], state["stats"]["ready"], state["stats"]["ready_recheck"]), (7, 8, 1))

    def test_the_field_report_leaves_out_a_pass_you_undid(self):
        self.conn.execute("INSERT INTO briefings (ts, body) VALUES ('2000-01-01T00:00:00+00:00', 'Report')")
        kept, undone = self.add(source_id="1"), self.add(source_id="2")
        for job in (kept, undone):
            server.apply_action(self.conn, job, {"action": "status", "status": "passed"}, CFG)
        server.apply_action(self.conn, undone, {"action": "unpass"}, CFG)
        self.assertEqual(server.build_state(self.conn, CFG)["briefing"]["since"], {"passed": 1})

    def test_a_board_no_longer_watched_leaves_the_sources_list(self):
        ts = store.now()
        for key in ("greenhouse:sunnydale", "workday:dropped", "inbox:gmail"):
            self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) VALUES (?, ?, ?, ?, '', 1)",
                              (key, key, ts, ts))
        listed = [row["source_key"] for row in server.build_state(self.conn, {**WATCHING, "inbox": {"source": "gmail"}})["sources"]]
        self.assertEqual(sorted(listed), ["greenhouse:sunnydale", "inbox:gmail"])
        # The demo's boards are made up, so the example's search.toml doesn't watch them, and the demo lists them all.
        with mock.patch.object(pagestate, "IS_EXAMPLE", True):
            listed = [row["source_key"] for row in server.build_state(self.conn, WATCHING)["sources"]]
        self.assertEqual(sorted(listed), ["greenhouse:sunnydale", "inbox:gmail", "workday:dropped"])

    def test_only_the_way_mail_is_read_now_is_reported(self):
        # The other way isn't used any more, so nothing would ever clear its last error, or its last good read.
        ts = store.now()
        for error in ("Login refused", ""):
            self.conn.execute("DELETE FROM source_status")
            for key, company in (("inbox:gmail", "Email replies (Gmail)"), ("inbox:imap", "Email replies")):
                self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) VALUES (?, ?, ?, ?, ?, 1)",
                                  (key, company, ts, ts, error))
            for inbox, now_read in (({"source": "gmail"}, "inbox:gmail"), ({"source": "imap"}, "inbox:imap"), ({}, "inbox:imap"), (None, "inbox:imap")):
                with self.subTest(inbox=inbox, error=error):
                    cfg = {key: value for key, value in CFG.items() if key != "inbox"} | ({} if inbox is None else {"inbox": inbox})
                    listed = [row["source_key"] for row in server.build_state(self.conn, cfg)["sources"]]
                    self.assertEqual([key for key in listed if key.startswith("inbox:")], [now_read])
                    self.assertEqual([row["source_key"] for row in pipeline.queue(self.conn, cfg)["failing"]], [now_read] if error else [])

    def checked(self, left_out, postings=240):
        """A board and the check that last read it, with what the filters left out of its postings."""
        ts = store.now()
        self.conn.execute("DELETE FROM source_status")
        self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count, left_out) "
                          "VALUES ('greenhouse:sunnydale', 'Sunnydale Labs', ?, ?, '', ?, ?)",
                          (ts, ts, postings, None if left_out is None else json.dumps(left_out)))
        stats = {"partial": False, "sources": 1, "failed": 0, "postings": postings, "new": 0}
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)",
                          (ts, ts, json.dumps(stats if left_out is None else {**stats, "left_out": left_out})))
        return server.build_state(self.conn, WATCHING)

    def test_the_last_check_and_each_board_say_what_the_filters_leave_out(self):
        state = self.checked({"location": 15, "title": 220})
        self.assertEqual((state["last_run"]["left_out"], state["last_run"]["left_out_why"]), (235, "220 by title and 15 by location"))
        board = state["sources"][0]
        self.assertEqual((board["left_out"], board["left_out_why"], board["last_count"]), (235, "220 by title and 15 by location", 240))
        # A check from before these were counted says nothing of them, rather than that nothing was left out.
        state = self.checked(None)
        self.assertEqual((state["last_run"]["left_out"], state["last_run"]["left_out_why"]), (0, ""))
        self.assertEqual((state["sources"][0]["left_out"], state["sources"][0]["left_out_why"]), (0, ""))
        script = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (run.left_out) parts.push(`Your filters leave out ", script)
        self.assertIn("left out by your filters: ${r.left_out_why}.", script)

    def test_the_last_check_says_when_miles_were_not_measured_and_what_it_read_again(self):
        # #333 and #334: what only the terminal said before reaches the line beside Check boards now.
        ts = store.now()
        stats = {"partial": False, "sources": 1, "failed": 0, "postings": 10, "new": 2, "read_again": 2,
                 "unmeasured": "Distances from home weren't measured: Couldn't reach the Census Bureau."}
        self.conn.execute("INSERT INTO runs (started_at, finished_at, stats) VALUES (?, ?, ?)", (ts, ts, json.dumps(stats)))
        run = server.build_state(self.conn, CFG)["last_run"]
        self.assertEqual((run["again"], run["stats"]["unmeasured"]),
                         ("2 postings left out before were read again, as your filters changed.", stats["unmeasured"]))
        script = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        # #370: a reason kept by a check from before it was made a sentence gets its full stop on the page.
        self.assertIn("if (run.stats.unmeasured) parts.push(`${String(run.stats.unmeasured).replace(/([^.!?…])\\s*$/, \"$1.\")} "
                      "Places were judged by name alone", script)
        self.assertIn("if (run.again) parts.push(run.again);", script)

    def test_a_search_that_has_kept_nothing_says_so_first_on_the_to_do_list(self):
        def first(state):
            # First of what setup needs. A posting added by hand waits to be judged, which comes before setup (#527).
            return next((order for order in state["orders"] if order["kind"] != "Judge"), {})
        told = first(self.checked({"location": 15, "title": 220}))
        self.assertEqual((told["kind"], told["rank"], told["tab"]), ("Finish setup", store.TODO_SETUP, "profile/roles"))
        self.assertEqual(told["text"], "Your search keeps none of the 240 postings the boards list. It leaves out 220 by title "
                                       "and 15 by location.")
        self.assertIn("Try a title", told["detail"])
        # It opens the section most of them turn on.
        self.assertEqual(first(self.checked({"location": 200, "title": 20}))["tab"], "profile/where")
        # A posting you added yourself isn't one the search kept.
        self.add(source_key="manual", source_id="mine")
        self.assertIn("keeps none", first(self.checked({"title": 220}))["text"])
        # The demo is the example on purpose, and a check from before these were counted has nothing to say.
        with mock.patch.object(pagestate, "IS_EXAMPLE", True):
            self.assertNotIn("keeps none", first(self.checked({"title": 220})).get("text", ""))
        self.assertNotIn("keeps none", first(self.checked(None)).get("text", ""))
        # Once a board's posting has been kept, a check that finds nothing new is an ordinary one.
        self.add(source_id="kept")
        self.assertFalse([order for order in self.checked({"title": 220})["orders"] if "keeps none" in order["text"]])

    def test_numbers_and_orders_put_new_listings_first(self):
        today = date.today()
        posted = lambda days: (today - timedelta(days=days)).isoformat()
        self.add(source_id="old", title="Old", score=95, posted_at=posted(200))
        self.add(source_id="new", title="New", score=60, posted_at=posted(1))
        self.add(source_id="back", title="Back", score=70, posted_at=posted(2), reposts=1)
        state = server.build_state(self.conn, CFG)
        self.assertEqual((state["stats"]["to_triage"], state["stats"]["fresh"], state["stats"]["possible_ghosts"]), (3, 1, 1))
        self.assertEqual([o["text"] for o in state["orders"] if o["kind"] == "New listing"], ["Acme: New"])
        self.assertEqual(sorted((j["title"] for j in state["jobs"]), key=lambda t: -next(j["rank"] for j in state["jobs"] if j["title"] == t)), ["New", "Back", "Old"])

    def test_the_prospects_pay_filter_gets_each_range_as_a_year_and_the_currency_to_compare_in(self):
        self.add(source_id="hourly", comp="$60 - $70 an hour")
        self.add(source_id="euro", comp="€90,000 - €110,000")
        self.add(source_id="none")
        state = server.build_state(self.conn, CFG)
        self.assertEqual(state["pay_currency"], "USD")
        pay = {j["source_id"]: (j["pay_high"], j["pay_currency"]) for j in state["jobs"]}
        self.assertEqual(pay, {"hourly": (145600, "USD"), "euro": (110000, "EUR"), "none": (None, None)})
        # [pay] currency is the one the Prospects tab compares Pay at least in. Another currency's ranges are left alone.
        self.assertEqual(server.build_state(self.conn, {**CFG, "pay": {"currency": "eur"}})["pay_currency"], "EUR")

    def test_a_long_fit_reason_is_kept_whole_and_shortened_on_the_to_do_list(self):
        reason = "Strong on firmware and fleet tooling. " * 10 + "The gap: your record shows program rather than product management."
        job = self.add(status="ready", fit="stretch", fit_reason=reason)
        send = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Send")
        self.assertTrue(send["detail"].endswith("…"))
        self.assertLessEqual(len(send["detail"]), pagestate.ORDER_REASON + 1)
        self.assertEqual(server.job_detail(self.conn, job, CFG)["fit_reason"], reason)

    def test_adding_a_link_already_tracked_opens_that_job_instead(self):
        # Added again, it would go to the front of the next run and be tailored a second time.
        sent = self.add(source_id="r1", title="Firmware Lead", status="applied", url="https://jobs.example.com/acme/R-100")
        for url in ("https://jobs.example.com/acme/R-100", "https://JOBS.example.com/acme/R-100/", "https://jobs.example.com/acme/R-100#apply"):
            with self.subTest(url):
                self.assertEqual(server.tracked_by_url(self.conn, url)["id"], sent)
                self.assertEqual(server.add_manual_job(self.conn, CFG, "Acme", "Firmware Lead", url), sent)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
        # Another posting with the same title, or no link at all, is still added once you say it's another opening.
        self.assertIsNone(server.tracked_by_url(self.conn, "https://jobs.example.com/acme/R-200"))
        self.assertNotEqual(server.add_manual_job(self.conn, CFG, "Acme", "Firmware Lead", "https://jobs.example.com/acme/R-200",
                                                  anyway=True), sent)
        self.assertIsNone(server.tracked_by_url(self.conn, ""))

    def test_another_link_to_a_company_and_title_already_tracked_asks_first(self):
        # A board's posting, ready to send, and the same job pasted from somewhere else.
        ready = self.add(company="Initech Controls", title="Firmware Engineering Manager", status="ready",
                         url="https://careers.initech.example/jobs/1003")
        copy = ("Initech Controls ", "firmware engineering manager", "https://jobs.aggregator.example/view/88812", "Middleton, WI")
        with self.assertRaises(server.SameRole) as asked:
            server.add_manual_job(self.conn, CFG, *copy)
        self.assertEqual((asked.exception.job["id"], asked.exception.job["status"]), (ready, "ready"))
        self.assertIn(f"as job {ready} (Ready to send)", str(asked.exception))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
        # Another place or team can be another opening, so it goes in when you say so, and its timeline names the other.
        added = server.add_manual_job(self.conn, CFG, *copy, anyway=True)
        found = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'found'", (added,)).fetchone()
        self.assertIn(f"beside job {ready}", found["detail"])
        # Another title at the same employer isn't asked about.
        self.assertTrue(server.add_manual_job(self.conn, CFG, "Initech Controls", "Firmware Engineer", "https://jobs.aggregator.example/view/1"))

    def test_another_spelling_of_the_company_asks_first_and_joins_nothing(self):
        tracked = self.add(company="Contoso, Inc.", title="Firmware Lead", url="https://careers.contoso.example/jobs/7")
        for company in ("Contoso", "CONTOSO INC", "Contoso LLC"):
            with self.subTest(company), self.assertRaises(server.SameRole) as asked:
                server.add_manual_job(self.conn, CFG, company, "Firmware Lead", "https://jobs.aggregator.example/view/7")
            self.assertEqual(asked.exception.job["id"], tracked)
        added = server.add_manual_job(self.conn, CFG, "Contoso", "Firmware Lead", "https://jobs.aggregator.example/view/7", anyway=True)
        self.assertNotEqual(added, tracked)
        self.assertTrue(server.add_manual_job(self.conn, CFG, "Contoso Health", "Firmware Lead", "https://jobs.aggregator.example/view/8"))

    def test_without_a_link_another_place_or_text_is_another_opening(self):
        first = server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Madison, WI", "Builds sensors.")
        self.assertEqual(server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Madison, WI", "Builds sensors."), first)
        elsewhere = server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Remote - US", "Builds sensors.", anyway=True)
        other_text = server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Madison, WI", "Builds motors.", anyway=True)
        self.assertEqual(len({first, elsewhere, other_text}), 3)
        # One added before the place and text counted, under the old number, is still found.
        self.conn.execute("UPDATE jobs SET source_id = 'old-form' WHERE id = ?", (first,))
        self.assertEqual(server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Madison, WI", "Builds sensors."), first)

    def added(self, title, location, description="Firmware in embedded C++ for a robot."):
        job = server.add_manual_job(self.conn, CFG, "Initech", title, "", location, description, anyway=True)
        row = store.get_job(self.conn, job)
        return row["score"], row["track"], row["location_kind"], json.loads(row["score_reasons"])

    def test_a_posting_you_add_outside_your_area_is_scored_with_nothing_for_its_place(self):
        local, track, kind, _ = self.added("Principal Firmware Engineer", "Madison, WI")
        score, same_track, elsewhere, reasons = self.added("Principal Firmware Engineer", "Austin, TX")
        self.assertEqual((kind, elsewhere, same_track), ("local", "elsewhere", track))
        self.assertEqual(score, local - 15)
        self.assertIn("outside your area +0", reasons)
        self.assertEqual(reasons[0], f"{track} title +25")
        # A board's posting there is still dropped: only one you add yourself is kept.
        self.assertEqual(scoring.evaluate("Principal Firmware Engineer", "Austin, TX", "", "Firmware.", CFG).reason, "location")

    def test_a_posting_you_add_under_a_title_no_track_has_is_scored_on_the_rest(self):
        score, track, kind, reasons = self.added("Senior Test Technician", "Madison, WI")
        self.assertEqual((track, kind, reasons[:3]), ("Added by you", "local", ["no role type for this title +0", "seniority +5", "local +15"]))
        self.assertTrue(reasons[3].startswith("asks for what you listed +"))
        self.assertGreater(score, 20)
        self.assertEqual(scoring.evaluate("Senior Test Technician", "Madison, WI", "", "Firmware.", CFG).reason, "title")

    def test_a_posting_you_add_keeps_a_score_below_the_one_a_board_posting_needs(self):
        score, _, _, reasons = self.added("Test Technician", "Austin, TX", "Keeps the stockroom.")
        self.assertEqual((score, reasons), (0, ["no role type for this title +0", "outside your area +0"]))
        score, _, _, _ = self.added("Firmware Engineer", "Austin, TX", "Keeps the stockroom.")
        self.assertTrue(0 < score < CFG["run"]["min_score"])

    def test_a_posting_you_add_gets_its_pay_from_its_text(self):
        job = server.add_manual_job(self.conn, CFG, "Initech", "Firmware Lead", "", "Madison, WI", "Pays $120,000 - $150,000 a year.")
        self.assertEqual(store.get_job(self.conn, job)["comp"], "$120,000 - $150,000 a year")


class Inbox(Base):
    """The to-do list as the page lays it out: one group for each kind, with what its items share said once."""

    def test_items_of_one_kind_share_a_group_and_each_keeps_its_own_words(self):
        posted = (date.today() - timedelta(days=1)).isoformat()
        self.add(source_id="a", title="First", score=80, posted_at=posted)
        self.add(source_id="b", title="Second", score=70, posted_at=posted)
        self.add(source_id="c", title="Ready", status="ready", fit_reason="A close match.")
        state = server.build_state(self.conn, CFG)
        groups = {group["kind"]: group for group in state["inbox"]}
        fresh = groups["New listing"]
        self.assertEqual([o["text"] for o in fresh["orders"]], ["Acme: First", "Acme: Second"])
        self.assertEqual(fresh["cause"], pagestate.INBOX_CAUSES["New listing"])
        self.assertEqual([o["detail"] for o in fresh["orders"]], ["Posted yesterday. Score 80.", "Posted yesterday. Score 70."])
        self.assertEqual(len(groups["Send"]["orders"]), 1)
        # Every item is in exactly one group, in the list's own order of urgency.
        self.assertEqual([o for group in state["inbox"] for o in group["orders"]], sorted(state["orders"], key=lambda o: [
            group["kind"] for group in state["inbox"]].index(o["kind"])))

    def test_a_group_takes_an_action_only_when_every_item_shares_it(self):
        recheck = {"rank": 1, "kind": "Check again", "action": "recheck", "job_id": 1, "text": "Acme: A", "detail": ""}
        groups = pagestate._inbox([recheck, {**recheck, "job_id": 2}, {"rank": 2, "kind": "Send", "job_id": 3, "text": "Acme: C", "detail": ""}])
        self.assertEqual([(g["kind"], len(g["orders"]), g["action"]) for g in groups], [("Check again", 2, "recheck"), ("Send", 1, None)])
        mixed = pagestate._inbox([recheck, {**recheck, "action": None, "job_id": 2}])
        self.assertIsNone(mixed[0]["action"])

    def test_go_to_names_every_profile_and_settings_section(self):
        places = {place["tab"] for place in server.build_state(self.conn, CFG)["places"]}
        self.assertTrue({f"profile/{step['id']}" for step in server.profile.STEPS} <= places)
        self.assertTrue({f"settings/{section['id']}" for section in server.options.SECTIONS} <= places)
        self.assertIn("settings/ranking", places)

    def test_the_page_has_what_go_to_and_the_groups_need(self):
        static = Path(server.__file__).parent / "static"
        page = (static / "index.html").read_text(encoding="utf-8")
        for element in ("palette", "palette-open", "palette-input", "palette-list", "palette-keys"):
            self.assertIn(f'id="{element}"', page)
        # The settings section the Settings tab adds of its own, which Go to names by the same id.
        self.assertIn('id: "ranking"', (static / "app.js").read_text(encoding="utf-8"))


class Outreach(Base):
    """Reaching out after applying: logged as an event, due on the to-do list a day or so in, and the follow-up keyed to it."""

    def applied(self, days_ago: int, hours: int = 1, **kw) -> int:
        job = self.add(**kw)
        store.set_status(self.conn, job, "applied", follow_up_days=7)
        # Hours back from noon on the day, not from now: from now, they crossed into the day before in the first hours
        # after midnight, and the outreach tests failed then. Due is counted in calendar days, so the hour is what's kept.
        day = datetime.now().astimezone().date() - timedelta(days=days_ago)
        applied = (datetime.combine(day, datetime.min.time().replace(hour=12)).astimezone() - timedelta(hours=hours)).astimezone(UTC)
        # The follow-up is a week after the day the application went in, as the code works it out. Counted from today
        # instead, the hour taken off moved it a day in the first hour after midnight, and the outreach tests failed.
        follow_up = applied.astimezone().date() + timedelta(days=7)
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = ?, next_action_date = ? WHERE id = ?",
                          (applied.isoformat(timespec="seconds"), applied.astimezone().date().isoformat(), follow_up.isoformat(), job))
        return job

    def reach_out_orders(self):
        return [o["job_id"] for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Reach out"]

    def test_due_a_day_or_so_after_applying_until_logged(self):
        young, due, late = self.applied(0, source_id="a"), self.applied(2, source_id="b"), self.applied(5, source_id="c")
        self.assertEqual(self.reach_out_orders(), [due])
        server.apply_action(self.conn, due, {"action": "reached_out", "to": "the hiring manager", "note": "Asked about the team"}, CFG)
        self.assertEqual(self.reach_out_orders(), [])
        self.assertNotIn(young, self.reach_out_orders())
        self.assertNotIn(late, self.reach_out_orders())

    def test_one_item_for_all_of_them_led_by_the_one_closing_first(self):
        # An hour apart, earliest first. Applied in the same second they tie, and the order among them is then the order
        # they were added in, which changed whenever the clock's second turned over partway through adding them.
        newer = [self.applied(1, hours=5 - n, source_id=str(n), company=f"Co{n}") for n in range(5)]
        oldest = self.applied(3, source_id="old", company="Oldco")
        orders = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Reach out"]
        self.assertEqual([o["job_id"] for o in orders], [oldest])
        self.assertIn("5 more are due one too: Co0, Co1, Co2, Co3 and 1 more.", orders[0]["detail"])
        self.assertTrue(newer)

    def test_the_names_and_the_more_add_up_to_the_count(self):
        # Two applications at one employer are one name, so what's left over is counted in applications.
        self.applied(3, source_id="old", company="Oldco")
        for n, company in enumerate(["Dup", "Dup", "Co1", "Co2", "Co3", "Co4"]):
            self.applied(1, hours=6 - n, source_id=str(n), company=company)
        detail = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Reach out")["detail"]
        self.assertIn("6 more are due one too: Dup, Co1, Co2, Co3 and 1 more.", detail)

    def test_off_when_the_dashboard_says_so(self):
        self.applied(2)
        cfg = {**CFG, "dashboard": {**CFG.get("dashboard", {}), "reach_out": False}}
        self.assertEqual([o for o in server.build_state(self.conn, cfg)["orders"] if o["kind"] == "Reach out"], [])

    def test_logged_in_the_timeline_and_follow_up_moves_to_a_week_after_it(self):
        job = self.applied(2)
        yesterday = date.today() - timedelta(days=1)
        server.apply_action(self.conn, job, {"action": "reached_out", "date": yesterday.isoformat(), "to": " the  hiring manager "}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["next_action_date"], (yesterday + timedelta(days=7)).isoformat())
        detail = server.job_detail(self.conn, job, CFG)
        self.assertTrue(detail["reached_out"] and detail["can_reach_out"])
        self.assertEqual(detail["events"][0], {**detail["events"][0], "kind": "reached_out",
                                               "detail": f"On {yesterday:%b} {yesterday.day}, {yesterday.year}, to the hiring manager."})
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")

    def test_outreach_before_applying_leaves_the_follow_up_on_the_application(self):
        job = self.applied(1)
        before = store.get_job(self.conn, job)["next_action_date"]
        store.log_outreach(self.conn, job, (date.today() - timedelta(days=3)).isoformat(), "a referral")
        self.assertEqual(store.get_job(self.conn, job)["next_action_date"], before)

    def test_a_next_step_of_your_own_is_left_alone(self):
        job = self.applied(2)
        server.apply_action(self.conn, job, {"action": "next_action", "text": "Phone screen", "date": "2030-01-02"}, CFG)
        server.apply_action(self.conn, job, {"action": "reached_out"}, CFG)
        self.assertEqual(store.get_job(self.conn, job)["next_action_date"], "2030-01-02")

    def test_refused_before_applying_on_a_closed_job_or_a_day_to_come(self):
        prospect = self.add(source_id="p")
        self.assertFalse(server.job_detail(self.conn, prospect, CFG)["can_reach_out"])
        closed = self.applied(2, source_id="r")
        store.set_status(self.conn, closed, "rejected")
        job = self.applied(2, source_id="j")
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        for target, day in ((prospect, ""), (closed, ""), (job, tomorrow), (job, "next week")):
            with self.subTest(target=target, day=day), self.assertRaises(ValueError):
                server.apply_action(self.conn, target, {"action": "reached_out", "date": day}, CFG)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'reached_out'").fetchone()[0], 0)

    def test_a_day_long_before_any_job_search_is_refused(self):
        # A mistyped year, such as 1900, is refused as the day applied is (#343), so no contact is on record in a year no one searched in.
        from pyrite import tracking
        job = self.applied(2)
        oldest = tracking.oldest_day(date.today())
        for day in ("1900-01-01", "0001-01-01", (oldest - timedelta(days=1)).isoformat()):
            with self.subTest(day), self.assertRaisesRegex(ValueError, "Check the year"):
                server.apply_action(self.conn, job, {"action": "reached_out", "date": day}, CFG)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'reached_out'").fetchone()[0], 0)
        server.apply_action(self.conn, job, {"action": "reached_out", "date": oldest.isoformat()}, CFG)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'reached_out'").fetchone()[0], 1)


class WhatTheBoxesTake(Base):
    """Text from the page is refused when it's too long or isn't text, rather than cut short or stored some other way."""

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)
        return store.get_job(self.conn, job)

    def test_too_long_is_refused_and_nothing_changes(self):
        job = self.add()
        self.act(job, action="note", notes="Ask about the team")
        for body in ({"action": "note", "notes": "x" * (server.MAX_NOTES + 1)},
                     {"action": "next_action", "text": "x" * (server.MAX_NEXT_STEP + 1)},
                     {"action": "status", "status": "passed", "note": "x" * (server.MAX_NOTE + 1)}):
            with self.subTest(body["action"]), self.assertRaisesRegex(ValueError, "Shorten it"):
                self.act(job, **body)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["notes"], row["next_action"], row["status"]), ("Ask about the team", "", "new"))
        # At the limit is fine.
        self.assertEqual(self.act(job, action="note", notes="x" * server.MAX_NOTES)["notes"], "x" * server.MAX_NOTES)

    def test_only_text_is_taken(self):
        job = self.add()
        for body in ({"action": "note", "notes": ["a"]}, {"action": "next_action", "text": {"a": 1}},
                     {"action": "next_action", "text": "Call", "date": 20300102}, {"action": "status", "status": "passed", "note": 5}):
            with self.subTest(body), self.assertRaisesRegex(ValueError, "should be text"):
                self.act(job, **body)
        self.assertEqual(store.get_job(self.conn, job)["notes"], "")

    def test_a_next_step_needs_a_real_date(self):
        job = self.add()
        for day in ("2026-02-30", "2026-13-01", "20260102", "soon"):
            with self.subTest(day), self.assertRaisesRegex(ValueError, "isn't a date"):
                self.act(job, action="next_action", text="Phone screen", date=day)
        row = self.act(job, action="next_action", text="Phone screen", date="2028-02-29")
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Phone screen", "2028-02-29"))

    def test_a_reply_is_only_logged_on_a_job_that_was_sent(self):
        job = self.add()
        for kind in server.HEARD_BACK:
            with self.subTest(kind), self.assertRaisesRegex(ValueError, "hasn't been sent"):
                self.act(job, action="heard_back", kind=kind)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["status"], row["response_at"]), ("new", None))
        store.set_status(self.conn, job, "applied")
        self.assertTrue(self.act(job, action="heard_back", kind="reply")["response_at"])

    def test_a_posting_added_by_hand_has_a_name_and_title_of_sensible_length(self):
        for field in ("company", "title", "location"):
            fields = {"company": "Acme", "title": "Engineer", "location": "", field: "x" * (postings.MAX_NAME + 1)}
            with self.subTest(field), self.assertRaisesRegex(ValueError, "over 200 characters"):
                server.add_manual_job(self.conn, CFG, **fields)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)
        job = server.add_manual_job(self.conn, CFG, "Acme", "x" * postings.MAX_NAME)
        self.assertEqual(store.get_job(self.conn, job)["title"], "x" * postings.MAX_NAME)


class Security(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A database of its own: the suite's workspace has none, and what other tests sent there says it had one (#753).
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(tmp.cleanup)
        cls.enterClassContext(mock.patch.object(store, "DB_PATH", Path(tmp.name) / "t.db"))
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def call(self, path, method="GET", headers=None, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, headers=headers or {}, data=body)
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read(), dict(err.headers)

    def test_foreign_host_refused(self):
        self.assertEqual(self.call("/api/state", headers={"Host": "evil.test"})[0], 403)

    def test_private_tailscale_name_allowed_but_lookalikes_refused(self):
        self.assertEqual(self.call("/api/state", headers={"Host": "workstation.example-tailnet.ts.net:8787"})[0], 200)
        for host in ("workstation.evil.test", "workstation.example-tailnet.ts.net.evil.test", "evil.ts.net"):
            with self.subTest(host):
                self.assertEqual(self.call("/api/state", headers={"Host": host})[0], 403)

    def test_foreign_origin_refused(self):
        status, _, _ = self.call("/api/job/1/action", "POST", {"Origin": "https://evil.test", "Content-Type": "application/json"}, b'{"action":"note"}')
        self.assertEqual(status, 403)

    def test_a_negative_length_is_refused_rather_than_waited_on(self):
        status, body, _ = self.call("/api/jobs", "POST", {"Content-Type": "application/json", "Content-Length": "-1"}, b"{}")
        self.assertEqual((status, json.loads(body)["error"]), (400, "bad request"))

    def test_form_posts_refused(self):
        status, _, _ = self.call("/api/jobs", "POST", {"Content-Type": "text/plain"}, b"{}")
        self.assertEqual(status, 415)

    def test_files_stay_inside_allowed_folders(self):
        for path in ("/files/../data/pyrite.db", "/files/..%2f..%2f..%2fetc%2fpasswd", "/files/profile/facts.md",
                     "/files/applications/../profile/facts.md", "/files/data/pyrite.db", "/files/tools/pyrite.py"):
            with self.subTest(path):
                self.assertEqual(self.call(path)[0], 404)

    def test_files_are_served_however_the_workspace_path_was_spelled(self):
        # Windows can name the same folder by a short name such as RUNNER~1, and resolving a path expands it.
        # A ".." does the same on any system: the workspace is the same folder, written differently.
        notes = "applications/2026-11-acme-robotics-principal-robotics-software-engineer/notes.md"
        spelled_differently = store.ROOT / "applications" / ".."
        with mock.patch.object(server, "ROOT", spelled_differently):
            self.assertEqual(server.resolve_file(notes), (store.ROOT / notes).resolve())
            self.assertIsNone(server.resolve_file("profile/facts.md"))
            self.assertIsNone(server.resolve_file("applications/../profile/facts.md"))

    def test_document_served_with_protective_headers(self):
        status, _, headers = self.call("/files/applications/2026-11-acme-robotics-principal-robotics-software-engineer/notes.md")
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_page_forbids_inline_script(self):
        _, _, headers = self.call("/")
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-inline'; connect", headers["Content-Security-Policy"].split("script-src")[1].split(";")[0])

    def test_page_allows_no_inline_style_either(self):
        # The page sets styles through the CSSOM (el.style), which a CSP doesn't govern, so it needs no exception.
        _, _, headers = self.call("/")
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertNotIn('setAttribute("style"', page_code())

    def test_another_site_cannot_make_the_browser_fetch_data_or_start_work(self):
        # An <img> or a link on any website reaches 127.0.0.1 with this server's own Host. The browser says where it
        # came from in Sec-Fetch-Site, and anything but this page, a typed address or no header at all is refused.
        for path in ("/api/state", "/api/update", "/api/settings/status?fresh=1",
                     "/files/applications/2026-11-acme-robotics-principal-robotics-software-engineer/notes.md"):
            for site, expected in (("cross-site", 403), ("same-site", 403), ("same-origin", 200), ("none", 200)):
                with self.subTest(path=path, site=site), mock.patch.object(server, "update_state", return_value={}), \
                        mock.patch.object(server.options, "status", return_value={}):
                    self.assertEqual(self.call(path, headers={"Sec-Fetch-Site": site})[0], expected)

    def test_a_post_from_another_site_is_refused_by_its_fetch_metadata_too(self):
        status, _, _ = self.call("/api/jobs", "POST", {"Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"}, b"{}")
        self.assertEqual(status, 403)

    def test_a_client_that_stalls_mid_request_is_dropped(self):
        self.assertGreater(server.Handler.timeout or 0, 0)
        self.assertLessEqual(server.Handler.timeout, 120)

    def test_a_database_error_is_not_sent_to_the_page(self):
        with mock.patch.object(server.Handler, "_get", side_effect=server.sqlite3.OperationalError("no such column: secret_col")), \
                contextlib.redirect_stderr(io.StringIO()):
            status, body, _ = self.call("/api/state")
        self.assertEqual(status, 500)
        self.assertNotIn("secret_col", body.decode())

    def test_javascript_url_dropped(self):
        self.assertEqual(server.safe_url("javascript:alert(1)"), "")
        self.assertEqual(server.safe_url("https://x.test/a"), "https://x.test/a")

    # Every request gets an answer the page can show, even when something is broken.

    def post(self, path, body):
        return self.call(path, "POST", {"Content-Type": "application/json"}, body)

    def test_clearing_a_run_warning_needs_a_run_whose_warning_is_showing(self):
        for body in (b"{}", b'{"id": "1"}', b'{"id": true}'):
            with self.subTest(body):
                status, said, _ = self.post("/api/run/accept", body)
                self.assertEqual((status, json.loads(said)["error"]), (400, "Say which run's warning to clear."))
        status, said, _ = self.post("/api/run/accept", b'{"id": 987654, "retry": true}')
        self.assertEqual(status, 400)
        self.assertIn("isn't showing any more", json.loads(said)["error"])

    def test_the_form_is_asked_about_a_company_and_title_already_tracked(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(store, "DB_PATH", Path(tmp) / "t.db"):
            conn = store.connect(Path(tmp) / "t.db")
            try:
                first = server.add_manual_job(conn, CFG, "Initech Controls", "Firmware Engineering Manager", "https://a.example/1")
                conn.commit()
                posting = {"company": "Initech Controls", "title": "Firmware Engineering Manager", "url": "https://b.example/2"}
                status, body, _ = self.post("/api/jobs", json.dumps(posting).encode())
                self.assertEqual((status, json.loads(body)), (200, {"same": {"id": first, "company": "Initech Controls",
                                                                            "title": "Firmware Engineering Manager", "status": "new"}}))
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
                status, body, _ = self.post("/api/jobs", json.dumps({**posting, "anyway": True}).encode())
                self.assertEqual(status, 201)
                self.assertNotEqual(json.loads(body)["id"], first)
            finally:
                conn.close()

    def test_a_button_and_a_bulk_pass_are_saved_for_the_next_request(self):
        # Read back through a connection of its own, as the next request would, so a change left uncommitted shows.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(store, "DB_PATH", Path(tmp) / "t.db"):
            conn = store.connect(Path(tmp) / "t.db")
            try:
                jobs = [server.add_manual_job(conn, CFG, "Initech Controls", f"Firmware Engineer {n}", f"https://a.example/{n}")
                        for n in range(3)]
                conn.commit()
            finally:
                conn.close()

            def statuses():
                with contextlib.closing(store.connect()) as fresh:
                    return [store.get_job(fresh, job)["status"] for job in jobs]

            status, said, _ = self.post(f"/api/job/{jobs[0]}/action", b'{"action": "status", "status": "passed"}')
            answer = json.loads(said)
            self.assertEqual((status, answer), (200, {"ok": True, "move": answer.get("move")}))
            self.assertEqual(statuses(), ["passed", "new", "new"])
            status, said, _ = self.post("/api/jobs/bulk", json.dumps({"action": "pass", "ids": jobs[1:]}).encode())
            self.assertEqual((status, json.loads(said)), (200, {"done": jobs[1:], "skipped": []}))
            self.assertEqual(statuses(), ["passed", "passed", "passed"])

    def test_a_body_that_is_not_an_object_is_refused(self):
        status, body, _ = self.post("/api/jobs", b"[1]")
        self.assertEqual((status, json.loads(body)["error"]), (400, "bad request"))

    def test_reading_a_link_gives_the_form_its_posting_and_saves_nothing(self):
        found = {"company": "Acme Robotics", "title": "Firmware Engineer", "location": "Madison, WI", "description": "Builds."}
        with mock.patch.object(server.link, "read", return_value=found) as read, mock.patch.object(postings, "add_manual_job") as added:
            status, body, _ = self.post("/api/jobs/read", b'{"url": " https://jobs.example.com/1 "}')
        self.assertEqual((status, json.loads(body)), (200, found))
        read.assert_called_once_with("https://jobs.example.com/1")
        added.assert_not_called()

    def test_a_link_that_cannot_be_read_says_why(self):
        for sent, why in ((b'{"url": "http://127.0.0.1:8787/api/state"}', "private network"), (b'{"url": 7}', "should be text"),
                          (b"{}", "isn't a web address"), (json.dumps({"url": "https://x.test/" + "a" * 2000}).encode(), "at most 2,000")):
            with self.subTest(sent[:40]):
                status, body, _ = self.post("/api/jobs/read", sent)
                self.assertEqual(status, 400)
                self.assertIn(why, json.loads(body)["error"])

    def test_a_broken_search_file_is_reported_to_the_page(self):
        text = store.CONFIG_PATH.read_text(encoding="utf-8")
        try:
            store.CONFIG_PATH.write_text(text + "\n[broken\n", encoding="utf-8")
            status, body, _ = self.call("/api/state")
        finally:
            store.CONFIG_PATH.write_text(text, encoding="utf-8")
        self.assertEqual(status, 500)
        self.assertIn("search.toml", json.loads(body)["error"])
        self.assertEqual(self.call("/api/state")[0], 200)

    def test_a_busy_database_and_an_unexpected_error_are_reported(self):
        with mock.patch.object(server, "build_state", side_effect=server.sqlite3.OperationalError("database is locked")):
            status, body, _ = self.call("/api/state")
        self.assertEqual(status, 503)
        self.assertIn("busy", json.loads(body)["error"])
        with mock.patch.object(server, "build_state", side_effect=RuntimeError("boom in a private folder")), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            status, body, _ = self.call("/api/state")
        # The page hears that it failed. What failed, which can name files on this computer, goes only to the log.
        self.assertEqual(status, 500)
        self.assertIn("went wrong", json.loads(body)["error"])
        self.assertNotIn("boom", json.loads(body)["error"])
        self.assertIn("boom", log.getvalue())

    def test_a_host_list_written_as_one_string_allows_nothing_but_this_computer(self):
        cfg = {**CFG, "dashboard": {"allowed_hosts": "workstation.example-tailnet.ts.net"}}
        self.assertEqual(server.allowed_hosts(cfg), set())
        with mock.patch.object(server, "load_config", return_value=cfg):
            for host in ("workstation.example-tailnet.ts.net", "tailnet", "ts", "net"):
                with self.subTest(host):
                    self.assertEqual(self.call("/api/state", headers={"Host": host})[0], 403)
        self.assertEqual(server.allowed_hosts({"dashboard": {"allowed_hosts": [" Tower ", "", 5, ["x"]]}}), {"tower"})
        self.assertEqual(self.call("/api/state", headers={"Host": "WORKSTATION:8787"})[0], 200)
        found = support.WORKSPACE_TODOS(store.ROOT, cfg)
        self.assertTrue(any("allowed_hosts" in todo["what"] and "isn't a list" in todo["what"] for todo in found), found)

    def test_a_request_without_a_host_is_refused(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.putrequest("GET", "/api/state", skip_host=True)
            connection.endheaders()
            with connection.getresponse() as response:
                self.assertEqual(response.status, 403)
        finally:
            connection.close()

    def test_testing_a_board_fetches_only_a_board_on_its_own_host(self):
        with mock.patch.object(server.discover.sources, "_request", return_value={"jobs": [{"id": 1, "title": "Engineer"}]}) as fetch:
            for body in ({"url": "https://evil.test/initech"}, {"kind": "greenhouse", "key": "evil.test/x"},
                         {"kind": "workday", "key": "umbrella", "wd": "wd1.evil.test/", "site": "Ext"}):
                with self.subTest(body):
                    status, said, _ = self.post("/api/profile/test-board", json.dumps(body).encode())
                    self.assertEqual(status, 400, said)
            fetch.assert_not_called()
            status, said, _ = self.post("/api/profile/test-board", b'{"url": "boards.greenhouse.io/initech"}')
        self.assertEqual((status, json.loads(said)["count"]), (200, 1))
        fetch.assert_called_once()
        self.assertEqual(fetch.call_args.args[0], "https://boards-api.greenhouse.io/v1/boards/initech/jobs")
        status, _, _ = self.call("/api/profile/test-board", "POST", {"Origin": "https://evil.test", "Content-Type": "application/json"},
                                 b'{"url": "boards.greenhouse.io/initech"}')
        self.assertEqual(status, 403)

    def test_malformed_requests_are_refused_not_failed(self):
        self.assertEqual(self.call("/api/job/99999999999999999999999")[0], 404)
        self.assertEqual(self.post("/api/job/99999999999999999999999/action", b'{"action":"seen"}')[0], 404)
        self.assertEqual(self.post("/api/jobs", b"[" * 100_000 + b"]" * 100_000)[0], 400)
        versions = json.loads(self.call("/api/profile")[1])["versions"]
        for change in ({"drop_patterns": [[1]]}, {"drop_items": [[1]]}, {"drop_items": ["1"]}):
            with self.subTest(change):
                body = json.dumps({"step": "offlimits", "edits": {"never": change}, "based_on": versions}).encode()
                status, answer, _ = self.post("/api/profile/draft", body)
                self.assertEqual(status, 400, answer)

    def test_the_profile_tab_reads_the_tools_and_the_workspace(self):
        signed_in = {"ok": True, "what": "Claude Code, signed in", "fix": ""}
        with mock.patch.object(server.options, "claude_status", return_value=signed_in) as asked:
            status, said, _ = self.call("/api/profile/tools?fresh=1")
        self.assertEqual(status, 200, said)
        asked.assert_called_once_with(True)
        tools = {tool["id"]: tool for tool in json.loads(said)["tools"]}
        self.assertEqual(tools["claude"]["what"], "Claude Code, signed in")
        # notify-send is looked for only on Linux, where not every desktop has it.
        self.assertEqual(set(tools) - {"notify"}, {"docx", "pdf", "pdftotext", "claude", "mail", "updates"})
        status, said, _ = self.call("/api/profile/workspace")
        self.assertEqual(status, 200, said)
        self.assertEqual(json.loads(said)["folder"], str(store.ROOT))

    def test_an_out_of_range_port_says_so(self):
        for port in (70000, -1):
            with self.subTest(port), self.assertRaises(SystemExit) as caught:
                server.make_server(port)
            self.assertIn("isn't a port", str(caught.exception))

    def test_a_file_name_outside_latin_1_can_be_served(self):
        folder = store.ROOT / "applications" / "names"
        folder.mkdir(exist_ok=True)
        try:
            (folder / "李雷_Resume.md").write_text("x", encoding="utf-8")
            status, _, headers = self.call("/files/applications/names/" + urllib.request.quote("李雷_Resume.md"))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        self.assertEqual(status, 200)
        self.assertIn("filename*=UTF-8''%E6%9D%8E%E9%9B%B7_Resume.md", headers["Content-Disposition"])


class Noting(threading.Event):
    """An event that says when something starts waiting on it."""

    def __init__(self):
        super().__init__()
        self.waiting = threading.Event()

    def wait(self, timeout=None):
        self.waiting.set()
        return super().wait(timeout)


class OneBuildAtATime(unittest.TestCase):
    """The page's state is slow to work out after a start, so a request that comes while a build is going shares it."""

    def setUp(self):
        self.calls = 0
        self.started, self.release = threading.Event(), threading.Event()
        self.fail_with = None

    def build(self):
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            self.release.wait(5)
            if self.fail_with:
                raise self.fail_with
        return {"build": self.calls}

    def first(self, shared, results):
        thread = threading.Thread(target=lambda: results.append(self.capture(shared)))
        thread.start()
        self.assertTrue(self.started.wait(5))
        return thread

    @staticmethod
    def capture(shared):
        try:
            return shared.get()
        except ValueError as err:
            return err

    def test_a_request_during_a_build_takes_its_answer(self):
        shared, results = server.SharedState(self.build), []
        first = self.first(shared, results)
        shared._going.done = noted = Noting()
        second = threading.Thread(target=lambda: results.append(self.capture(shared)))
        second.start()
        self.assertTrue(noted.waiting.wait(5))
        self.release.set()
        first.join(5)
        second.join(5)
        self.assertEqual(results, [{"build": 1}, {"build": 1}])
        self.assertEqual(self.calls, 1)
        self.assertEqual(shared.get(), {"build": 2})  # Once it's done, the next request builds afresh.

    def test_a_build_that_fails_says_so_to_everyone_waiting(self):
        self.fail_with = ValueError("search.toml can't be read")
        shared, results = server.SharedState(self.build), []
        first = self.first(shared, results)
        shared._going.done = noted = Noting()
        second = threading.Thread(target=lambda: results.append(self.capture(shared)))
        second.start()
        self.assertTrue(noted.waiting.wait(5))
        self.release.set()
        first.join(5)
        second.join(5)
        self.assertEqual([str(r) for r in results], ["search.toml can't be read"] * 2)

    def test_a_change_since_the_build_began_gets_a_build_of_its_own(self):
        shared, results = server.SharedState(self.build), []
        first = self.first(shared, results)
        with shared.changing():
            pass
        self.assertEqual(shared.get(), {"build": 2})
        self.release.set()
        first.join(5)

    def test_a_build_begun_during_a_change_is_never_shared(self):
        shared, results = server.SharedState(self.build), []
        with shared.changing():
            first = self.first(shared, results)
        self.assertEqual(shared.get(), {"build": 2})
        self.release.set()
        first.join(5)

    def test_every_post_counts_as_a_change(self):
        shared = server.SharedState(self.build)
        with mock.patch.object(server, "STATE", shared), mock.patch.object(shared, "changing", wraps=shared.changing) as changing:
            handler = server.Handler.__new__(server.Handler)
            handler._guarded = lambda handle: None
            handler.do_POST()
        changing.assert_called_once()


class OpenedWithoutTheServer(unittest.TestCase):
    def test_template_says_where_the_dashboard_is_and_the_served_page_hides_it(self):
        static = Path(server.__file__).parent / "static"
        self.assertIn("http://127.0.0.1:8787", (static / "index.html").read_text(encoding="utf-8"))
        self.assertIn(".not-served { display: none; }", (static / "style.css").read_text(encoding="utf-8"))


class TailoringLine(Base):
    """Being tailored shows the line a run takes from the state, so it has to be the run's own order, and say why a job
    waiting there has no place in it."""

    def test_the_state_has_the_runs_order_and_why_the_rest_wait(self):
        low = self.add(source_id="1", status="shortlisted", score=CFG["run"]["tailor_min_score"] - 1, fit="good")
        picked_low = self.add(source_id="2", status="shortlisted", score=CFG["run"]["tailor_min_score"] - 1, priority=1)
        good = self.add(source_id="3", status="shortlisted", score=90, fit="good")
        strong = self.add(source_id="4", status="shortlisted", score=70, fit="strong")
        stuck = self.add(source_id="5", status="needs_fix", score=90, fit="strong")
        for _ in range(CFG["run"].get("fix_attempts", store.DEFAULT_FIX_ATTEMPTS)):
            store.log_event(self.conn, stuck, "needs_fix", "Failed the assay")
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        line = [job["id"] for job in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]]
        self.assertEqual(line, [picked_low, strong, good, low])
        self.assertEqual([jobs[i]["queue_place"] for i in line], [1, 2, 3, 4])
        self.assertEqual((jobs[stuck]["queue_place"], jobs[stuck]["queue_skip"]), (None, "stuck"))

    def test_every_judged_job_is_in_line_and_a_low_score_or_a_stretch_goes_last(self):
        """Being tailored was two steps: a job under the score mark, or a stretch, sat to the side until Tailor this one
        first picked it, even with nothing else in line. Now each has a place, after the rest."""
        under = CFG["run"]["tailor_min_score"] - 1
        soon = datetime.now().date() + timedelta(days=1)
        closes = f"Applications accepted until {soon:%B} {soon.day}, {soon.year}."
        stretch = self.add(source_id="1", status="shortlisted", score=95, fit="stretch")
        closing_stretch = self.add(source_id="2", status="shortlisted", score=70, fit="stretch", description=closes)
        low = self.add(source_id="3", status="shortlisted", score=under, fit="strong")
        low_stretch = self.add(source_id="4", status="shortlisted", score=under, fit="stretch")
        good = self.add(source_id="5", status="shortlisted", score=70, fit="good")
        closing = self.add(source_id="6", status="shortlisted", score=60, fit="good", description=closes)
        picked = self.add(source_id="7", status="shortlisted", score=60, fit="stretch", priority=1)
        line = [picked, closing, good, closing_stretch, low, stretch, low_stretch]
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]], line)
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual([jobs[i]["queue_place"] for i in line], list(range(1, 8)))
        self.assertEqual({jobs[i]["queue_skip"] for i in line}, {None})
        # Why each of the last ones is last, for its row to say. The mark comes first, since it's yours to change.
        self.assertEqual([jobs[i]["queue_last"] for i in line], [None, None, None, "stretch", "score", "stretch", "score"])

    def test_the_only_job_waiting_is_first_in_line_whatever_its_score(self):
        only = self.add(source_id="1", status="shortlisted", score=CFG["run"]["tailor_min_score"] - 14, fit="strong")
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]], [only])

    def in_line(self):
        return [job["id"] for job in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]]

    def test_the_latest_pick_goes_first_and_undo_puts_the_one_before_it_back(self):
        """Picks sorted among themselves by fit and priority, so Tailor this one first could put a job second (#741)."""
        old = self.add(source_id="1", status="shortlisted", score=95, fit="strong", priority=1)  # One from before picks had an order.
        strong = self.add(source_id="2", status="shortlisted", score=90, fit="strong")
        good = self.add(source_id="3", status="shortlisted", score=60, fit="good")
        stretch = self.add(source_id="4", status="new", score=50, fit="stretch")
        server.apply_action(self.conn, strong, {"action": "tailor_next"}, CFG)
        server.apply_action(self.conn, good, {"action": "tailor_next"}, CFG)
        self.assertEqual(self.in_line(), [good, strong, old])
        server.apply_action(self.conn, stretch, {"action": "tailor_next"}, CFG)
        self.assertEqual(self.in_line(), [stretch, good, strong, old])
        # Asked for again, an earlier one goes first again.
        server.apply_action(self.conn, strong, {"action": "tailor_next"}, CFG)
        self.assertEqual(self.in_line(), [strong, stretch, good, old])
        server.apply_action(self.conn, strong, {"action": "undo"}, CFG)
        self.assertEqual(self.in_line(), [stretch, good, strong, old])

    def test_jobs_picked_together_go_ahead_of_an_earlier_pick_in_their_own_order(self):
        earlier = self.add(source_id="1", status="shortlisted", score=95, fit="strong", priority=1)
        good = self.add(source_id="2", status="new", score=60, fit="good")
        strong = self.add(source_id="3", status="new", score=90, fit="strong")
        stretch = self.add(source_id="4", status="new", score=90, fit="stretch")
        server.bulk_action(self.conn, {"action": "tailor", "ids": [strong, good, stretch]}, CFG)
        self.assertEqual(self.in_line(), [strong, good, stretch, earlier])
        server.bulk_action(self.conn, {"action": "undo", "ids": [strong, good, stretch]}, CFG)
        self.assertEqual({store.get_job(self.conn, job)["priority"] for job in (good, strong, stretch)}, {0})


class AddedByYou(Base):
    """#539: a posting you add yourself is "Added by you", not "Your pick". It's judged ahead of the postings the boards
    found, and the board filters don't hold it back, as before. But a pick is only what you put first, with Tailor this
    one first, so a stretch you added goes last, as any stretch does, and one your dealbreakers hold waits for that."""

    def added(self, title="Firmware Lead", **fields):
        job = server.add_manual_job(self.conn, CFG, "Initech", title, "", "Madison, WI", "Builds sensors.")
        if fields:
            self.conn.execute(f"UPDATE jobs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", (*fields.values(), job))
        return job

    def test_adding_a_posting_isnt_picking_it(self):
        job = self.added()
        row = store.get_job(self.conn, job)
        self.assertEqual(row["priority"], 0)
        shown = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)
        self.assertEqual((shown["added"], shown["priority"]), (True, 0))
        board = self.add(source_id="b", status="new")
        self.assertFalse(next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == board)["added"])

    def test_its_judged_after_your_picks_and_before_the_boards_postings(self):
        board = self.add(source_id="b", status="new", score=99, description="Firmware.")
        picked = self.add(source_id="p", status="new", score=50, priority=1, description="Firmware.")
        added = self.added(score=10)
        self.assertEqual([j["id"] for j in pipeline.queue(self.conn, CFG, limit=100)["to_triage"]], [picked, added, board])

    def test_a_stretch_you_added_goes_after_the_better_fits(self):
        stretch = self.added(status="shortlisted", fit="stretch", score=95)
        good = self.add(source_id="g", status="shortlisted", score=70, fit="good")
        self.assertEqual([j["id"] for j in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]], [good, stretch])
        # Tailor this one first picks it, and it goes first.
        server.apply_action(self.conn, stretch, {"action": "tailor_next"}, CFG)
        self.assertEqual([j["id"] for j in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]], [stretch, good])

    def test_one_never_judged_is_written_with_the_good_fits_as_its_sent(self):
        jobs = [self.add(source_id=fit or "none", status="shortlisted", score=score, fit=fit or None)
                for fit, score in (("strong", 70), ("", 90), ("good", 80), ("stretch", 99))]
        self.assertEqual([j["id"] for j in pipeline.queue(self.conn, CFG, limit=100)["to_tailor"]], jobs)

    def test_the_board_filters_still_dont_hold_it_back(self):
        low = self.added(status="shortlisted", fit="good", score=CFG["run"]["tailor_min_score"] - 30)
        board_low = self.add(source_id="l", status="shortlisted", fit="good", score=CFG["run"]["tailor_min_score"] - 1)
        good = self.add(source_id="g", status="shortlisted", score=70, fit="good")
        queued = pipeline.queue(self.conn, CFG, limit=100)
        # Ahead of a board's posting of the same fit, as it's judged ahead, and a low score doesn't put it last.
        self.assertEqual([j["id"] for j in queued["to_tailor"]], [low, good, board_low])

    def test_an_older_database_unpicks_what_was_only_added(self):
        only_added = self.added()
        picked = self.added("Controls Lead")
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE id IN (?, ?)", (only_added, picked))
        store.log_event(self.conn, picked, store.TAILOR_REQUESTED, "You asked for this one next")
        board_pick = self.add(source_id="b", status="new", priority=1)
        self.conn.execute("DELETE FROM meta WHERE key = ?", (store.ADDED_UNPICKED,))
        store._unpick_added(self.conn)  # As opening it does, once.
        self.assertEqual({row["id"]: row["priority"] for row in self.conn.execute("SELECT id, priority FROM jobs")},
                         {only_added: 0, picked: 1, board_pick: 1})
        self.conn.execute("UPDATE jobs SET priority = 1 WHERE id = ?", (only_added,))
        store._unpick_added(self.conn)
        self.assertEqual(store.get_job(self.conn, only_added)["priority"], 1)

    def test_the_page_says_added_by_you_and_keeps_your_pick_for_picks(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        tailoring = (server.STATIC / "stages" / "tailoring.js").read_text(encoding="utf-8")
        self.assertTrue('"Added by you"' in app and "job.added" in app[app.index("const addedPill"):][:200])
        meta = app[app.index("function cardMeta("):app.index("const sendPlace")]
        self.assertTrue("addedPill(job)" in meta and "addedPill(job)" in tailoring)
        # Posted says the day it was added when the posting's own date isn't known, marked as that.
        prospects = app[app.index('h("td", { class: "col-posted nowrap"') - 2000:app.index('h("td", { class: "col-posted nowrap"') + 200]
        self.assertTrue("Added ${" in prospects)

    def test_the_queue_and_a_job_say_added_by_you(self):
        job = self.added(status="shortlisted", fit="good", score=70)
        line = words._queue_line(pipeline.queue(self.conn, CFG, limit=100)["to_tailor"][0])
        self.assertIn("added by you", line)
        self.assertNotIn("your pick", line)
        server.apply_action(self.conn, job, {"action": "tailor_next"}, CFG)
        self.assertIn("your pick", words._queue_line(pipeline.queue(self.conn, CFG, limit=100)["to_tailor"][0]))


class StagePageFiles(unittest.TestCase):
    """Each column of the Pipeline board is also a page of its own, drawn by a script and a stylesheet in static/stages/
    that the served page loads without a line of its own in index.html."""

    def test_every_stage_has_a_page_and_the_served_page_loads_it(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        slugs = re.findall(r'\{ slug: "(\w+)", title:', re.search(r"const COLUMNS = \[(.*?)\];", script, re.S).group(1))
        self.assertEqual(slugs, ["tailoring", "ready", "waiting", "replied", "interviewing", "offer"])
        served = server.page().decode()
        for slug in slugs:
            with self.subTest(slug=slug):
                self.assertIn(f'stagePage("{slug}"', (server.STATIC / "stages" / f"{slug}.js").read_text(encoding="utf-8"))
                self.assertIn(f'<script src="/static/stages/{slug}.js"></script>', served)
                self.assertIn(f'<link rel="stylesheet" href="/static/stages/{slug}.css">', served)
        # The shell loads before the stages that register with it, and they before app.js, which starts the page.
        self.assertLess(served.index("/static/stages.js"), served.index("/static/stages/offer.js"))
        self.assertLess(served.index("/static/stages/offer.js"), served.index("/static/app.js"))
        self.assertNotIn("<!-- stage", served)

    def test_ready_says_its_line_puts_only_drafts_closing_soon_by_date(self):
        # #415: "Closing soonest first" promised a Jan 5 deadline above a Feb 3 one, but only drafts closing within
        # decide_days go by date, and the rest by priority.
        script = (server.STATIC / "stages" / "ready.js").read_text(encoding="utf-8")
        self.assertNotIn("Closing soonest first", script)
        self.assertIn("decide_days", script[script.index("function readyLineNote"):])
        self.assertIn("readyLineNote()", script)


class Icons(Base):
    def test_every_icon_the_page_asks_for_is_served(self):
        static = server.STATIC
        # The page, every script, and its own stylesheet and each stage page's.
        styles = [static / "index.html", static / "style.css", *sorted((static / "stages").glob("*.css"))]
        text = page_code() + "".join(path.read_text(encoding="utf-8") for path in styles)
        wanted = set(re.findall(r"/static/icons/[\w.-]+\.(?:png|ico)|/favicon\.ico", text))
        wanted |= {f"/static/icons/{f['icon']}-24.png" for f in server.build_state(self.conn, CFG)["funnel"]}
        self.assertIn("/static/icons/tarnished-24.png", wanted)  # Closed in the rail, named in index.html
        self.assertIn("/static/icons/wordmark.png", wanted)  # the rail's, named in index.html
        # app.js builds the rest from names: each status's icon at both sizes, and each empty view's at 48 px.
        script = (static / "app.js").read_text(encoding="utf-8")
        stages = set(re.findall(r'\w+: "(\w+)"', re.search(r"const STAGE_ICONS = \{(.*?)\};", script, re.S).group(1)))
        self.assertEqual(stages, {"pan", "anvil", "streak", "furnace", "crucible", "balance", "cupel", "tarnished"})
        wanted |= {f"/static/icons/{name}-{size}.png" for name in stages for size in (24, 48)}
        empties = set(re.findall(r'emptyState\("(\w+)"', text))
        self.assertTrue(empties)
        wanted |= {f"/static/icons/{name}-48.png" for name in empties}
        # An icon a stage's page names itself, at the size it asks for.
        wanted |= {f"/static/icons/{name}-{size or 24}.png" for name, size in re.findall(r'stageIcon\("(\w+)"(?:,\s*(\d+))?', text)}
        self.assertEqual(sorted(p for p in wanted if p not in server.STATIC_FILES), [])
        self.assertTrue(all((static / server.STATIC_FILES[p][0]).is_file() for p in wanted))

    def test_each_animation_strip_has_the_frames_its_css_steps_through(self):
        css = (server.STATIC / "style.css").read_text(encoding="utf-8")
        for selector, strip in ((".mark {", "mark-idle.png"), (".mark.working {", "mark-working.png")):
            frames = int(re.search(r"--frames: (\d+)", css[css.index(selector):]).group(1))
            width, height = struct.unpack(">II", (server.STATIC / "icons" / strip).read_bytes()[16:24])  # the PNG header
            self.assertEqual((width, height), (32 * frames, 32), strip)


class SentWithoutACopy(Base):
    """An application made before sent copies were kept is still sent. Advice to rebuild it can't be acted on."""

    def test_an_applied_job_is_not_told_to_rebuild(self):
        old = f"resume.docx was built by drafter 1; the current drafter is {checks.DRAFTER_VERSION}. Rebuild it to get the current format."
        report = {"ok": True, "errors": [], "warnings": [old, "notes.md is missing."], "overlap": None, "drafter": {"resume.docx": "1"}}
        job = self.add(check_result=json.dumps(report))
        store.set_status(self.conn, job, "applied")
        shown = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)
        self.assertEqual(shown["check_result"]["warnings"], ["notes.md is missing."])
        self.assertEqual(shown["check_result"]["drafter"], {"resume.docx": "1"})
        # A draft not yet sent still gets the advice.
        draft = self.add(source_id="2", check_result=json.dumps(report))
        shown = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == draft)
        self.assertIn(old, shown["check_result"]["warnings"])

    def test_nothing_to_strip_is_left_alone(self):
        self.assertIsNone(checks.as_sent(None))
        report = {"ok": False, "errors": ["resume.md is missing."], "warnings": [], "overlap": None}
        self.assertEqual(checks.as_sent(report), report)


class ClosingNotes(Base):
    def test_the_note_that_closed_a_job_is_shown_not_its_fit_reason(self):
        job = self.add(fit_reason="Good match on paper.")
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "rejected", "Went with an internal candidate.")
        quiet = self.add(source_id="2", fit_reason="Close to home.")
        store.set_status(self.conn, quiet, "passed")
        store.set_status(self.conn, quiet, "shortlisted", "Reopened")
        store.set_status(self.conn, quiet, "passed", "Pay too low.")
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(jobs[job]["closing_note"], "Went with an internal candidate.")
        # The latest close wins, after a reopen.
        self.assertEqual(jobs[quiet]["closing_note"], "Pay too low.")
        open_job = self.add(source_id="3")
        store.set_status(self.conn, open_job, "shortlisted", "Strong fit")
        jobs = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        self.assertEqual(jobs[open_job]["closing_note"], "")


class Demo(Base):
    def test_covers_every_column_with_nothing_real_needed(self):
        demo.load(self.conn, CFG)
        state = server.build_state(self.conn, CFG)
        statuses = {job["status"] for job in state["jobs"]}
        self.assertLessEqual({"new", "shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer", "rejected"}, statuses)
        # Each stage's page has something to show: a gone-quiet application, and a date to go by past applying.
        jobs = state["jobs"]
        self.assertTrue(any(j["chase"] == "quiet" for j in jobs if j["status"] == "applied"))
        self.assertTrue(all(j["next_action_date"] for j in jobs if j["status"] in ("responded", "interviewing", "offer")))
        self.assertTrue(state["briefing"])
        self.assertTrue(any(order["kind"] == "Possible reply" for order in state["orders"]))

    def test_its_interviews_count_on_their_rounds_days(self):
        # The work search record dates an interview by its round (#528), so the demo's are rounds already held.
        from pyrite import worksearch

        demo.load(self.conn, CFG)
        demo.load(self.conn, CFG)  # Loaded again, it keeps one set of rounds, not two.
        found = worksearch.view(self.conn, CFG)
        interviewed = [item for week in found["weeks"] for item in week["activities"] if item["kind"] == "interview"]
        self.assertEqual(sorted(item["employer"] for item in interviewed), ["Contoso Machines", "Wonka Industries", "Wonka Industries"])
        self.assertEqual(found["undated"], [])

    def test_blocked_draft_shows_the_real_checker_verdict(self):
        demo.load(self.conn, CFG)
        job = self.conn.execute("SELECT * FROM jobs WHERE company = 'Globex Automation'").fetchone()
        self.assertEqual(job["status"], "needs_fix")
        self.assertTrue(any("confidential term" in e for e in json.loads(job["check_result"])["errors"]))

    def test_each_example_folder_is_named_as_pyrite_names_one(self):
        # #447: the example's folders didn't match what pipeline.ensure_folder names a new one, up to three words of the
        # company, so they read oddly beside the docs.
        titles = {company: title for company, title, *_ in demo.JOBS}
        for company, folder in demo.FOLDERS.items():
            with self.subTest(company):
                self.assertEqual(folder, f"applications/2026-11-{pipeline.slug(company, 3)}-{pipeline.slug(titles[company])}")
                self.assertTrue((store.EXAMPLE_ROOT / folder).is_dir())

    def test_loading_twice_replaces_rather_than_adds(self):
        demo.load(self.conn, CFG)
        first = self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        demo.load(self.conn, CFG)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], first)

    def test_refresh_button_never_runs_claude_on_the_demo(self):
        demo.load(self.conn, CFG)
        job = self.conn.execute("SELECT * FROM jobs WHERE company = 'Globex Automation'").fetchone()
        with mock.patch.object(refresh, "IS_EXAMPLE", True), mock.patch.object(claude_code.subprocess, "Popen") as popen:
            with self.assertRaises(ValueError) as caught:
                refresh.start(self.conn, job["id"])
        self.assertIn("demo", str(caught.exception))
        popen.assert_not_called()

    def test_the_field_report_is_newer_than_everything_it_reports(self):
        # Every event is backdated to when its step came, so the report doesn't open saying it's out of date.
        demo.load(self.conn, CFG)
        state = server.build_state(self.conn, CFG)
        self.assertEqual(state["briefing"]["since"], {})
        report = state["briefing"]["ts"]
        self.assertFalse(self.conn.execute("SELECT kind FROM events WHERE ts > ?", (report,)).fetchall())

    def test_each_timeline_agrees_with_its_dates(self):
        demo.load(self.conn, CFG)
        for job in self.conn.execute("SELECT * FROM jobs").fetchall():
            events = {row["kind"]: row["ts"] for row in self.conn.execute("SELECT kind, ts FROM events WHERE job_id = ?", (job["id"],))}
            with self.subTest(company=job["company"]):
                self.assertEqual(events["found"], job["first_seen"])
                if job["applied_at"]:
                    self.assertEqual(events["applied"], job["applied_at"])
                    self.assertLess(job["first_seen"], job["applied_at"])
                if job["status"] != "new":
                    self.assertEqual(events[job["status"]], job["status_changed_at"])

    def test_both_ready_jobs_have_documents_that_pass(self):
        demo.load(self.conn, CFG)
        ready = self.conn.execute("SELECT * FROM jobs WHERE status = 'ready'").fetchall()
        self.assertEqual({job["company"] for job in ready}, {"Initech Controls", "Stark Dynamics"})
        for job in ready:
            with self.subTest(company=job["company"]):
                files = json.loads(job["files"])
                self.assertTrue(any("_Resume_" in f and f.endswith(".pdf") for f in files), files)
                self.assertTrue(any("_Cover_Letter_" in f and f.endswith(".pdf") for f in files), files)
                report = json.loads(job["check_result"])
                self.assertTrue(report["ok"], report["errors"])
                self.assertEqual(report["warnings"], [])
                self.assertFalse(checks.reads_as_copied(report["overlap"]))

    def test_its_prospects_are_scored_as_the_settings_score_them(self):
        demo.load(self.conn, CFG)
        due = discover.rescore_due(self.conn, CFG)
        self.assertEqual((due["changed"], due["dropped"]), (0, 0))
        self.assertGreater(due["total"], 0)

    def test_each_closed_job_says_why_it_closed(self):
        demo.load(self.conn, CFG)
        closed = {job["company"]: job for job in server.build_state(self.conn, CFG)["jobs"] if job["status"] in pagestate.CLOSED_STATUSES}
        self.assertIn("safety certification", closed["Soylent Labs"]["closing_note"])
        self.assertNotEqual(closed["Soylent Labs"]["closing_note"], closed["Soylent Labs"]["fit_reason"])
        self.assertTrue(closed["Aperture Science"]["closing_note"])

    def test_mail_reads_as_working_where_the_demo_lists_it_working(self):
        demo.load(self.conn, CFG)
        self.conn.commit()
        with mock.patch.object(doctor, "IS_EXAMPLE", True), mock.patch.object(doctor, "DB_PATH", Path(self.tmp.name) / "t.db"):
            found = doctor.mail_check(CFG)
        self.assertTrue(found["ok"])
        self.assertIn("demo", found["what"])

    def test_refuses_any_workspace_but_the_example(self):
        # This suite's workspace is a copy, so it stands in for someone's real data here.
        self.assertFalse(store.IS_EXAMPLE)
        with mock.patch.object(demo, "load") as load, self.assertRaises(SystemExit):
            cli.main(["demo"])
        load.assert_not_called()


# For each Prospects row: the cells that run under its Tailor and Pass, which are pinned to the frame's right edge, and
# the signals it shows, wherever they sit. And which columns the table folded in under the titles to fit.
UNDER_THE_BUTTONS = """() => {
  const table = document.getElementById("radar");
  const head = [...table.tHead.rows[0].cells];
  const covered = [], signals = {};
  for (const row of table.querySelectorAll("tbody tr[data-id]")) {
    const pinned = row.querySelector(".row-actions").getBoundingClientRect();
    [...row.cells].forEach((cell, i) => {
      if (cell.classList.contains("row-actions") || !cell.getClientRects().length) return;
      if (cell.getBoundingClientRect().right > pinned.left + 0.5) covered.push(`${row.dataset.id} ${head[i].textContent}`);
    });
    signals[row.dataset.id] = [...row.querySelectorAll(".pill")].filter((p) => p.getClientRects().length)
      .map((p) => p.textContent).sort();
  }
  return { covered, signals, folded: [...table.classList].filter((name) => name.endsWith("-folded")) };
}"""


class ProspectsInALaptopWindow(Base):
    """Prospects pins Tailor and Pass to its frame's right edge. In a laptop's window the table folds columns in under
    the title rather than run under those buttons, and keeps every signal. How many it folds depends on the fonts, so
    this holds it to the outcome at the widths that matter, not to which columns fold where."""

    def test_nothing_a_row_needs_sits_under_the_pinned_buttons(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        demo.load(self.conn, CFG)
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        # The page asks whether there's an update as it opens, which would have the server fetch from GitHub.
        quiet = mock.patch.object(server, "update_state", return_value={"available": False, "off": True})
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), quiet, support.answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    seen = {}
                    for width in (1440, 1280, 1100, 1024):
                        page = browser.new_page(viewport={"width": width, "height": 800})
                        page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#radar")
                        page.wait_for_selector("#radar tbody tr[data-id]")
                        seen[width] = page.evaluate(UNDER_THE_BUTTONS)
                        page.close()
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertTrue(any(seen[1440]["signals"].values()), "the demo's prospects show no signals to keep in view")
        self.assertEqual(seen[1440]["folded"], [], "a wide window has room for every column")
        for width, found in seen.items():
            with self.subTest(width=width):
                self.assertEqual(found["covered"], [])
                self.assertEqual(found["signals"], seen[1440]["signals"])


class FoldedToDoGroups(Base):
    """A folded group on To do sums its items up in a line: the companies of a group of jobs, and the count of a group
    of setup items, which are whole sentences and once ran together as "still the fictional example's., profile/…"."""

    def folded_lines(self, todos):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        demo.load(self.conn, CFG)
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        quiet = mock.patch.object(server, "update_state", return_value={"available": False, "off": True})
        setup = mock.patch.object(doctor, "workspace_todos", return_value=todos)
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), quiet, setup, support.answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 800})
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/")
                    page.wait_for_selector("#orders .group-toggle")
                    return page.evaluate("""() => Object.fromEntries([...document.querySelectorAll("#orders .order-group.folded")]
                      .map((g) => [g.querySelector(".group-toggle").dataset.kind, g.querySelector(".what").textContent]))""")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_setup_items_are_counted_not_run_together(self):
        todos = [{"what": f"profile/file-{n}.md is still the fictional example's.", "fix": "Replace it."} for n in range(5)]
        self.assertEqual(self.folded_lines(todos)["Finish setup"], "5 things to do")


# What a stage's page shows: the stage the rail marks, the jobs it can open, and whether it runs wider than the window.
STAGE_SHOWN = """() => ({
  marked: [...document.querySelectorAll(".rail-stage[aria-current=page], .stage-switcher [aria-current=page]")]
    .filter((b) => b.getClientRects().length).map((b) => b.textContent),
  jobs: [...new Set([...document.querySelectorAll("#stage-page .stage-open[data-job]")].map((b) => Number(b.dataset.job)))].sort((a, b) => a - b),
  wider: document.documentElement.scrollWidth - window.innerWidth,
})"""


class StagePages(Base):
    """Each stage under Pipeline opens a page of its own, which can open every job at that stage, in a wide window and
    on a phone, with nothing failing in the page."""

    def browse(self, look):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        demo.load(self.conn, CFG)
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        quiet = mock.patch.object(server, "update_state", return_value={"available": False, "off": True})
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), quiet, support.answered(httpd), sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    return look(browser, f"http://127.0.0.1:{httpd.server_address[1]}")
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_each_stage_opens_its_own_page_with_every_job_at_it(self):
        statuses = {"tailoring": ("shortlisted", "needs_fix"), "ready": ("ready",), "waiting": ("applied",),
                    "replied": ("responded",), "interviewing": ("interviewing",), "offer": ("offer",)}

        def look(browser, base):
            at = {slug: sorted(r[0] for r in self.conn.execute(f"SELECT id FROM jobs WHERE status IN ({','.join('?' * len(s))})", s))
                  for slug, s in statuses.items()}
            seen, errors = {}, []
            for width, height in ((1440, 900), (375, 812)):
                page = browser.new_page(viewport={"width": width, "height": height})
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.goto(f"{base}/")
                page.wait_for_selector(".rail-stage", state="attached")
                for slug in statuses:
                    page.evaluate("(slug) => { location.hash = `#pipeline/${slug}`; }", slug)
                    page.wait_for_selector("#view-stage:not([hidden]) .stage-head")
                    seen[width, slug] = page.evaluate(STAGE_SHOWN)
                page.close()
            return at, seen, errors

        at, seen, errors = self.browse(look)
        self.assertEqual(errors, [])
        titles = {"tailoring": "Being tailored", "ready": "Ready to send", "waiting": "Waiting to hear", "replied": "Replied",
                  "interviewing": "Interviewing", "offer": "Offer"}
        # Offer's Still in play lists the interviews and replies too. The applications waiting are folded, so not drawn.
        shown = {**at, "offer": sorted(at["offer"] + at["interviewing"] + at["replied"])}
        for (width, slug), found in seen.items():
            with self.subTest(width=width, slug=slug):
                self.assertTrue(at[slug], "the demo has a job at every stage")
                self.assertEqual(found["jobs"], shown[slug])
                self.assertEqual(len(found["marked"]), 1)
                self.assertIn(titles[slug], found["marked"][0])
                self.assertLessEqual(found["wider"], 0)

    def test_a_floor_to_come_isnt_called_a_closing_date_on_the_ready_desk_or_the_line(self):
        # #460: Send next said "it closes Thu, Dec 17" and the risk pill "The posting closes" for a date that was only
        # a floor, which the pill beside them called "Open until at least".
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline/ready")
            page.wait_for_selector(".ready-pick.on")
            when = (date.today() + timedelta(days=3)).isoformat()
            return page.evaluate("""(when) => {
              const floor = { days_to_deadline: 3, deadline: when, deadline_firm: false };
              const firm = { days_to_deadline: 3, deadline: when, deadline_firm: true };
              return [readyDue(floor), readyDue(firm), tailoringRiskWhy(floor, null, null), tailoringRiskWhy(firm, null, null),
                      tailoringCloses(floor)];
            }""", when)

        floor_due, firm_due, floor_risk, firm_risk, floor_list = self.browse(look)
        self.assertTrue(floor_list.startswith("open until at least "))
        self.assertNotIn("closes", floor_due)
        self.assertIn("at least until", floor_due)
        self.assertIn("in 3 days", floor_due)
        self.assertIn("it closes", firm_due)
        self.assertNotIn("closes", floor_risk.split(",")[0])
        self.assertIn("at least until", floor_risk)
        self.assertIn("The posting closes", firm_risk)

    def test_being_tailored_doesnt_say_a_floor_to_come_closes(self):
        # #474: the pill beside "Open until at least Dec 17" read "Closes before its turn", red, and the callout above
        # said the posting may close.
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline/tailoring")
            page.wait_for_selector("#view-stage:not([hidden]) .stage-head")
            when = (date.today() + timedelta(days=3)).isoformat()
            gone = (date.today() - timedelta(days=2)).isoformat()
            return page.evaluate("""([when, gone]) => {
              const job = (id, deadline, days, firm) => ({ id, company: `Co ${id}`, deadline, days_to_deadline: days, deadline_firm: firm });
              const floor = job(1, when, 3, false), firm = job(2, when, 3, true), passed = job(3, gone, -2, false);
              const shown = (p) => [p.textContent, p.className];
              const heading = (jobs) => tailoringNotices({ jobs }, { perDay: 1 }, {}, null, new Set(jobs.map((j) => j.id)))
                .map((n) => n.querySelector("strong").textContent).find((t) => t.includes("written"));
              return [shown(tailoringRiskPill(floor, { run: 2 }, null, "its turn")), shown(tailoringRiskPill(firm, { run: 2 }, null, "its turn")),
                      shown(tailoringRiskPill(passed, null, null, "it's written")), heading([floor]), heading([floor, firm])];
            }""", [when, gone])

        floor, firm, passed, alone, mixed = self.browse(look)
        self.assertEqual(floor, ["Date passes before its turn", "pill warn"])
        self.assertEqual(firm, ["Closes before its turn", "pill bad"])
        self.assertEqual(passed, ["May close before it's written", "pill warn"])
        self.assertNotIn("close", alone)
        self.assertIn("date to apply by may pass", alone)
        self.assertIn("may close", mixed)

    def test_a_pass_from_the_pipeline_stays_on_that_job_and_from_prospects_moves_on(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline")
            page.click("#board .column[data-column='0'] .card")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            board_job = page.text_content("#drawer .job-number")
            page.click("#drawer button:text-is('Pass')")
            page.wait_for_selector("#drawer button:text-is('Undo pass')")
            after_board = (page.text_content("#drawer .job-number"), page.evaluate("location.hash"))
            page.keyboard.press("Escape")
            page.goto(f"{base}/#radar")
            page.click("#radar tbody tr[data-id] .linkish")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            prospect = page.text_content("#drawer .job-number")
            page.click("#drawer button:text-is('Pass')")
            page.wait_for_function("(was) => document.querySelector('#drawer .job-number')?.textContent !== was", arg=prospect)
            after_prospects = page.text_content("#drawer .job-number")
            return board_job, after_board, prospect, after_prospects

        board_job, after_board, prospect, after_prospects = self.browse(look)
        self.assertEqual(after_board, (board_job, f"#job-{board_job.split()[-1]}"))
        self.assertNotEqual(after_prospects, prospect)

    def test_a_draft_picked_from_ready_to_sends_list_goes_on_the_desk_and_its_panel_opens_from_there(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline/ready")
            page.wait_for_selector(".ready-pick.on")
            first = page.text_content(".ready-desk-co")
            other = page.locator(".ready-pick:not(.on)").first
            picked = other.locator(".ready-pick-co").text_content()
            other.click()
            page.wait_for_function("(name) => document.querySelector('.ready-desk-co').textContent === name", arg=picked)
            after_pick = (page.evaluate("document.getElementById('drawer').hidden"), page.text_content(".ready-pick.on .ready-pick-co"),
                          page.evaluate("document.activeElement.classList.contains('on')"))
            page.click(".ready-desk button:text-is('Open job panel')")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return first, picked, after_pick, page.text_content("#drawer .drawer-title p")

        first, picked, (drawer_hidden, marked, focus_stays), panel = self.browse(look)
        self.assertNotEqual(first, picked)
        self.assertTrue(drawer_hidden, "picking a draft doesn't open its panel")
        self.assertEqual(marked, picked)
        self.assertTrue(focus_stays, "focus stays on the list, so J and K go on from there")
        self.assertIn(picked, panel)

    def test_i_applied_moves_the_draft_at_once_and_a_state_asked_for_before_never_puts_it_back(self):
        # A real workspace's state takes seconds to work out. Here each one is held back once it's worked out, so the one
        # the page asks for before the click, as it does when you come back from the employer's site, answers after it.
        held, moved = threading.Event(), threading.Event()
        self.addCleanup(moved.set)
        build = server.STATE._build

        def slow():
            state = build()
            if held.is_set():
                moved.wait(30)
            return state

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline/ready")
            page.wait_for_selector(".ready-pick.on")
            sent, job = page.text_content(".ready-desk-co"), int(page.get_attribute(".ready-pick.on", "data-job"))
            page.evaluate("""() => {
              window.desks = [];
              const desk = () => window.desks.push(document.querySelector(".ready-desk-co")?.textContent || "");
              new MutationObserver(desk).observe(document.getElementById("stage-page"), { childList: true, subtree: true });
            }""")
            held.set()
            page.evaluate("() => { refresh(); }")
            support.i_applied(page, ".ready-desk button:text-is('I applied')")
            # No state comes back until it has moved.
            page.wait_for_function("(name) => document.querySelector('.ready-desk-co')?.textContent !== name", arg=sent, timeout=20000)
            moved.set()
            # The state asked for after the click is drawn, so the one asked for before it has come back too.
            page.wait_for_function("() => stateDrawn === stateAsked", timeout=30000)
            desks = page.evaluate("window.desks")
            page.evaluate("() => { location.hash = '#pipeline/waiting'; }")
            page.wait_for_selector(f"#stage-page .stage-open[data-job='{job}']", state="attached")
            return sent, job, desks

        with mock.patch.object(server.STATE, "_build", slow):
            sent, job, desks = self.browse(look)
        left = next(i for i, name in enumerate(desks) if name != sent)
        self.assertNotIn(sent, desks[left:], "the state asked for before the click put the draft back on the desk")
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")


    def test_a_failed_mail_check_says_on_waiting_to_hear_when_mail_was_last_read(self):
        def look(browser, base):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"{base}/#pipeline/waiting")
            line = page.text_content(".waiting-mail-line.bad")
            self.conn.execute("UPDATE source_status SET last_ok = NULL WHERE source_key LIKE 'inbox:%'")
            self.conn.commit()
            page.reload()
            # The page may first draw the state it kept from before the reload.
            return line, page.locator(".waiting-mail-line.bad", has_text="no mail has been read yet").text_content()

        load = demo.load

        def failing(conn, cfg):
            load(conn, cfg)
            conn.execute("DELETE FROM source_status WHERE source_key LIKE 'inbox:%'")
            conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) VALUES "
                         "('inbox:imap', 'Email replies', ?, ?, 'Login refused', 0)",
                         (store.now(), (datetime.now(UTC) - timedelta(days=3)).isoformat(timespec="seconds")))

        with mock.patch.object(demo, "load", failing):
            read, never = self.browse(look)
        self.assertIn("The last mail check failed. Mail was last read 3d ago, so a newer reply may be missing here.", read)
        self.assertIn("no mail has been read yet", never)


class ReopenNeverSkipsTheAssay(Base):
    """Only the assay makes a draft ready. Reopening a closed job puts back what its last verdict supports, nothing more."""

    def job(self, check_result, **kw):
        rel = MODEL.relative_to(store.ROOT).as_posix()
        return self.add(app_folder=rel, ready_at=store.now(), status="closed",
                        check_result=json.dumps(check_result) if check_result is not None else "", **kw)

    def reopen(self, job):
        server.apply_action(self.conn, job, {"action": "reopen"}, CFG)
        return store.get_job(self.conn, job)["status"]

    def test_a_draft_that_passed_and_hasnt_changed_is_ready_again(self):
        self.assertEqual(self.reopen(self.job({"ok": True, "checked": checks.fingerprints(MODEL)})), "ready")

    def test_a_draft_that_last_failed_goes_back_to_needs_fix(self):
        self.assertEqual(self.reopen(self.job({"ok": False, "errors": ["Resume has numbers not in the fact bank: 137"]})), "needs_fix")

    def test_a_draft_changed_since_it_passed_goes_back_to_needs_fix(self):
        checked = {**checks.fingerprints(MODEL), "resume.md": "0" * 64}
        self.assertEqual(self.reopen(self.job({"ok": True, "checked": checked})), "needs_fix")

    def test_a_draft_passed_against_facts_since_changed_goes_back_to_needs_fix(self):
        passed = {"ok": True, "checked": checks.fingerprints(MODEL), "checked_sources": checks.source_fingerprints(CFG)}
        self.assertEqual(self.reopen(self.job(passed)), "ready")
        taken_back = {**passed, "checked_sources": {**passed["checked_sources"], "profile/facts.md": "0" * 64}}
        self.assertEqual(self.reopen(self.job(taken_back, source_id="4")), "needs_fix")
        stricter = {**passed, "checked_sources": {**passed["checked_sources"], checks.GUARD_KEY: "0" * 64}}
        self.assertEqual(self.reopen(self.job(stricter, source_id="5")), "needs_fix")

    def test_never_checked_is_shortlisted_and_sent_is_applied(self):
        self.assertEqual(self.reopen(self.job(None, source_id="2")), "shortlisted")
        self.assertEqual(self.reopen(self.job(None, source_id="3", applied_at=store.now())), "applied")


if __name__ == "__main__":
    unittest.main()


class TwoTabs341(Base):
    """A round's notes and the next step carry what the page loaded, as `was`, as the job's notes do (#303), so a save
    from another tab opened earlier is refused rather than silently replacing a change made since."""

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)
        return store.get_job(self.conn, job)

    def test_a_next_step_saved_from_an_older_copy_is_refused(self):
        job = self.add()
        empty = {"text": "", "date": ""}
        self.act(job, action="next_action", text="Call A", date="2030-01-02", was=empty)
        with self.assertRaisesRegex(server.settings.Conflict, "next step changed after you opened it"):
            self.act(job, action="next_action", text="Call B", date="", was=empty)
        row = store.get_job(self.conn, job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Call A", "2030-01-02"))
        # From the step as it is now, it goes through, and so does a repeat of the same save.
        self.act(job, action="next_action", text="Call B", date="2030-01-03", was={"text": "Call A", "date": "2030-01-02"})
        row = self.act(job, action="next_action", text="Call B", date="2030-01-03", was={"text": "Call A", "date": "2030-01-02"})
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Call B", "2030-01-03"))
        # Without `was`, from an older page or a script, it saves as before.
        self.assertEqual(self.act(job, action="next_action", text="Call C", date="")["next_action"], "Call C")
        for was in ("Call C", {"text": "Call C"}, {"text": 5, "date": ""}, {"text": "Call C", "date": None}):
            with self.subTest(was=was), self.assertRaisesRegex(ValueError, "text and date") as caught:
                self.act(job, action="next_action", text="Call D", date="", was=was)
            self.assertNotIsInstance(caught.exception, server.settings.Conflict)

    def test_a_rounds_notes_saved_from_an_older_copy_are_refused(self):
        job = self.add(status="interviewing", applied_at=store.now())
        first = interviews.add_round(self.conn, job, {"at": "2030-01-02T09:00", "kind": "phone_screen"})
        other = interviews.add_round(self.conn, job, {"at": "2030-01-03T09:00", "kind": "onsite"})
        self.act(job, action="update_round", id=first, fields={"notes": "Asked about firmware"}, was="")
        with self.assertRaisesRegex(server.settings.Conflict, "notes on this round changed after you opened them"):
            self.act(job, action="update_round", id=first, fields={"notes": "Went well"}, was="")
        notes = {r["id"]: r["notes"] for r in interviews.rounds(self.conn, job)}
        self.assertEqual(notes[first], "Asked about firmware")
        # Another round's notes are its own, a repeat save is never refused, and no `was` saves as before.
        self.act(job, action="update_round", id=other, fields={"notes": "Whiteboard"}, was="")
        self.act(job, action="update_round", id=first, fields={"notes": " Asked about firmware "}, was="")
        self.act(job, action="update_round", id=first, fields={"notes": "Both"}, was="Asked about firmware")
        self.act(job, action="update_round", id=other, fields={"notes": "Overwritten"})
        notes = {r["id"]: r["notes"] for r in interviews.rounds(self.conn, job)}
        self.assertEqual((notes[first], notes[other]), ("Both", "Overwritten"))
        with self.assertRaisesRegex(ValueError, "should be text") as caught:
            self.act(job, action="update_round", id=first, fields={"notes": "x"}, was=5)
        self.assertNotIsInstance(caught.exception, server.settings.Conflict)


class TwoTabs303(Base):
    """Notes, an offer's terms and Edit carry what the page loaded, as `was`, and a save over a change made since in
    another tab is refused rather than silently replacing it."""

    def act(self, job, **body):
        server.apply_action(self.conn, job, body, CFG)
        return store.get_job(self.conn, job)

    def test_notes_saved_from_an_older_copy_are_refused(self):
        job = self.add()
        self.act(job, action="note", notes="First tab's notes", was="")
        with self.assertRaisesRegex(server.settings.Conflict, "Your notes changed after you opened them"):
            self.act(job, action="note", notes="Second tab's notes", was="")
        self.assertEqual(store.get_job(self.conn, job)["notes"], "First tab's notes")
        # Saved from the notes as they are now, it goes through.
        self.assertEqual(self.act(job, action="note", notes="Both", was="First tab's notes")["notes"], "Both")

    def test_emptied_notes_still_count_as_a_change(self):
        job = self.add()
        self.act(job, action="note", notes="Keep this", was="")
        self.act(job, action="note", notes="", was="Keep this")
        with self.assertRaises(server.settings.Conflict):
            self.act(job, action="note", notes="Stale", was="Keep this")
        self.assertEqual(store.get_job(self.conn, job)["notes"], "")

    def test_a_save_that_changes_nothing_is_never_refused(self):
        job = self.add()
        self.act(job, action="note", notes="Same", was="")
        self.assertEqual(self.act(job, action="note", notes="Same", was="")["notes"], "Same")

    def test_a_request_without_was_saves_as_before(self):
        # A page loaded before the check came in, or a script, sends none.
        job = self.add()
        self.act(job, action="note", notes="One")
        self.assertEqual(self.act(job, action="note", notes="Two")["notes"], "Two")

    def test_was_has_to_be_text_for_notes(self):
        job = self.add()
        for was in (None, 5, ["a"]):
            with self.subTest(was=was), self.assertRaisesRegex(ValueError, "should be text"):
                self.act(job, action="note", notes="x", was=was)

    def test_offer_terms_saved_from_an_older_copy_are_refused(self):
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "offer")
        self.act(job, action="offer_terms", terms={"base": "150,000"}, was=None)
        kept = server.job_detail(self.conn, job, CFG)["offer_terms"]
        with self.assertRaisesRegex(server.settings.Conflict, "terms changed after you opened them"):
            self.act(job, action="offer_terms", terms={"base": "160,000"}, was=None)
        self.assertEqual(server.job_detail(self.conn, job, CFG)["offer_terms"]["base"], 150000)
        # As the page has them, from the job's own answer, they compare equal.
        self.act(job, action="offer_terms", terms={"base": "160,000"}, was=json.loads(json.dumps(kept)))
        self.assertEqual(server.job_detail(self.conn, job, CFG)["offer_terms"]["base"], 160000)
        for was in ("terms", 5, ["base"]):
            with self.subTest(was=was), self.assertRaisesRegex(ValueError, "set of fields") as caught:
                self.act(job, action="offer_terms", terms={"base": "170,000"}, was=was)
            self.assertNotIsInstance(caught.exception, server.settings.Conflict)

    def test_an_edit_from_an_older_copy_is_refused_for_the_fields_it_changes(self):
        job = self.add(source_key="manual", location="Austin, TX", url="https://example.com/jobs/1")
        shown = server.job_detail(self.conn, job, CFG)
        self.act(job, action="edit", fields={"title": "Firmware Lead"}, was={"title": shown["title"]})
        with self.assertRaisesRegex(server.settings.Conflict, "changed after you opened Edit"):
            self.act(job, action="edit", fields={"title": "Something else"}, was={"title": shown["title"]})
        # A field the other tab didn't touch saves from the same older copy, link included as the page shows it.
        self.act(job, action="edit", fields={"location": "Remote"}, was={"location": shown["location"]})
        self.act(job, action="edit", fields={"url": "https://example.com/jobs/2"}, was={"url": shown["url"]})
        row = store.get_job(self.conn, job)
        self.assertEqual((row["title"], row["location"], row["url"]), ("Firmware Lead", "Remote", "https://example.com/jobs/2"))
        for was in ("title", {"nope": "x"}, {"title": 5}):
            with self.subTest(was=was), self.assertRaises(ValueError):
                self.act(job, action="edit", fields={"title": "x"}, was=was)

    def test_no_other_save_comes_between_the_look_and_the_write(self):
        # Two tabs' saves land at once. Each holds the write lock from its look to its commit, so the second can't save
        # between the first's look and its write, which would leave the first writing over the second unseen.
        job = self.add()
        self.conn.commit()
        other = store.connect(Path(self.tmp.name) / "t.db")
        other.execute("PRAGMA busy_timeout = 100")
        looked, second = [], []
        read = server.get_job

        def look(conn, job_id):
            row = read(conn, job_id)
            looked.append(conn)
            if len(looked) == 2:  # The first save's look, after the job read every action starts with.
                try:
                    server.apply_action(other, job, {"action": "note", "notes": "Second", "was": ""}, CFG)
                    other.commit()
                    second.append("saved")
                except sqlite3.OperationalError as err:
                    other.rollback()
                    second.append(str(err))
            return row

        try:
            with mock.patch.object(server, "get_job", side_effect=look):
                server.apply_action(self.conn, job, {"action": "note", "notes": "First", "was": ""}, CFG)
            self.conn.commit()
        finally:
            other.close()
        self.assertEqual(second, ["database is locked"])
        self.assertEqual(store.get_job(self.conn, job)["notes"], "First")

    def test_the_page_is_told_with_a_409(self):
        job = self.add()
        self.act(job, action="note", notes="First", was="")
        self.conn.commit()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"):
                request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/job/{job}/action", method="POST",
                                                 headers={"Content-Type": "application/json"},
                                                 data=json.dumps({"action": "note", "notes": "Second", "was": ""}).encode())
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(request, timeout=30)
                with caught.exception as err:
                    self.assertEqual(err.code, 409)
                    self.assertIn("another tab", json.loads(err.read())["error"])
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(store.get_job(self.conn, job)["notes"], "First")


class ShortPay(unittest.TestCase):
    """#332: Prospects' Pay column reads a range the way pay.parse does, so "€95.000" is €95k, not €95."""

    CASES = {
        "€95.000 - €115.000 per year": "€95k–€115k",
        "$255,850.00-361,200.00 USD": "$256k–$361k",
        "$45 - $60 an hour": "$45–$60/hr",
        "€55.000,00 - €65.000,00": "€55k–€65k",
        "€3.500 - €4.500 per month": "€3.5k–€4.5k/mo",
        "$150,000 - $200,000 CAD": "$150k–$200k CAD",
        "CA$250K – CA$535K": "CA$250k–CA$535k",
        "EUR 60,000 - 80,000 per year": "EUR 60k–80k",
        "90,000 - 110,000 EUR": "EUR 90k–110k",
        "60.000 € - 80.000 € per year": "€60k–€80k",
        "70.000€ - 85.000€": "€70k–€85k",
        "CHF 120'000 - 140'000": "CHF 120k–140k",
        "SEK 45.000 - 55.000 per month": "SEK 45k–55k/mo",
        "$600 - $800 per day": "$600–$800/day",
        "$60 - $80, depending on experience": "$60–$80",
        "50 - 100 EUR-based": "50 - 100 EUR-based",
        "Competitive": "Competitive",
        "Band 6 £35,392 - £42,618 per annum": "£35k–£43k",
        "Tier 2 $90,000 - $110,000": "$90k–$110k",
        "90,000 - 110,000 EUR 2 bonuses": "EUR 90k–110k",
        "Grades 7 - 8 EUR 60,000 - 70,000": "EUR 60k–70k",
    }

    def test_the_pay_column_reads_every_way_pay_is_written(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        source = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        start = source.index("const PAY_CODES")
        body = source[start:source.index("\n}\n", start) + 2]
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                shown = page.evaluate(f"(cases) => {{ {body}; return cases.map(shortPay); }}", list(self.CASES))
            finally:
                browser.close()
        self.assertEqual(dict(zip(self.CASES, shown, strict=True)), self.CASES)

    def test_the_pay_column_knows_the_currencies_pay_parse_does(self):
        source = (Path(server.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn(f'const PAY_CODES = "{"|".join(pay.CODES)}";', source)
