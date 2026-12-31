"""Work search for unemployment benefits: the rule under [work_search], what counts by itself and what you log, each
week against the rule, the to-do items for a short week, the record as a spreadsheet, and looking the rule up."""
import contextlib
import csv
import functools
import io
import json
import shutil
import tempfile
import threading
import tomllib
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.
from support import Base, local_noon, page_code

from pyrite import cli, interviews, outlook, recorded_twice, server, settings, store, tracking, worksearch
from test_job_panel import Panel

RULE = {"per_week": 3, "employer_contacts": 1, "week_starts": "sunday", "claim_start": "2026-11-01"}
THURSDAY = date(2026, 11, 19)  # In the week of Sunday, November 15, two days before it ends.


def config(**rule):
    return {"location": {}, "work_search": {**RULE, **rule}}


class Rule(unittest.TestCase):
    def test_the_rule_is_read_with_sunday_weeks_when_none_is_said(self):
        held = worksearch.rule({})
        self.assertEqual((held["per_week"], held["employer_contacts"], held["week_starts"], held["claim_start"], held["state"]),
                         (None, 0, "sunday", None, ""))
        held = worksearch.rule(config(week_starts="Monday"))
        self.assertEqual((held["per_week"], held["employer_contacts"], held["week_starts"], held["claim_start"]),
                         (3, 1, "monday", "2026-11-01"))
        # More contacts than activities can't be met, so they aren't asked for.
        self.assertEqual(worksearch.rule(config(employer_contacts=5))["employer_contacts"], 0)
        # Nor more activities of another kind than the contacts leave room for.
        self.assertEqual(worksearch.rule(config(other_activities=1))["other_activities"], 1)
        held = worksearch.rule(config(other_activities=3))
        self.assertEqual((held["employer_contacts"], held["other_activities"]), (1, 0))
        self.assertEqual(worksearch.rule(config(per_week=None, other_activities=3))["other_activities"], 3)

    def test_the_rule_s_split_in_words(self):
        self.assertEqual(worksearch.rule_mix(2, 1), ", 2 of them with employers and 1 not")
        self.assertEqual(worksearch.rule_mix(2, 0), ", 2 of them with employers")
        self.assertEqual(worksearch.rule_mix(0, 1), ", 1 of them not with an employer")
        self.assertEqual(worksearch.rule_mix(0, 0), "")
        # TOML reads an unquoted date as a date.
        self.assertEqual(worksearch.rule(config(claim_start=date(2026, 11, 3)))["claim_start"], "2026-11-03")

    def test_the_state_is_the_one_set_or_home_s_or_the_market_s(self):
        self.assertEqual(worksearch.state_for({"work_search": {"state": "il"}}), ("Illinois", "work_search"))
        self.assertEqual(worksearch.state_for({"location": {"home": "Madison, WI"}, "market": {"state": "Illinois"}}),
                         ("Wisconsin", "home"))
        self.assertEqual(worksearch.state_for({"market": {"state": "Illinois"}}), ("Illinois", "market"))
        self.assertEqual(worksearch.state_for({}), ("", ""))
        self.assertEqual(worksearch.rule(support.CFG)["state"], "Wisconsin")

    def test_a_rule_that_cannot_be_counted_is_named(self):
        self.assertEqual(worksearch.problems(config()), [])
        self.assertEqual(worksearch.problems({}), [])
        self.assertIn("needs to be a table", worksearch.problems({"work_search": 3})[0])
        for section, said in (({"per_week": "4"}, "per_week under [work_search]"), ({"per_week": 40}, "from 0 to 30"),
                              ({"per_week": 2, "employer_contacts": 3}, "more than the 2 activities"),
                              ({"other_activities": -1}, "other_activities under [work_search]"),
                              ({"per_week": 3, "employer_contacts": 2, "other_activities": 2},
                               "other_activities under [work_search] is 2, which with 2 employer_contacts is more than the 3"),
                              ({"week_starts": "someday"}, "a day of the week"), ({"claim_start": "Nov 1"}, "a date")):
            with self.subTest(section):
                self.assertIn(said, worksearch.problems({"work_search": section})[0])

    def test_the_example_search_has_a_rule(self):
        held = worksearch.rule(support.CFG)
        self.assertEqual((held["per_week"], held["week_starts"]), (4, "sunday"))
        self.assertEqual(store.config_problems(support.CFG), [])


class Activities(Base):
    def applied(self, day: str, company="Acme", **kw):
        return self.add(company=company, status="applied", applied_at=local_noon(day), url="https://jobs.example/1", **kw)

    def test_an_application_sent_counts_by_itself(self):
        job = self.applied("2026-11-03")
        manual = self.add(company="Initech", source_key="manual", source_id="2", status="interviewing",
                          applied_at=local_noon("2026-11-04"), interview_at=local_noon("2026-11-06"))
        round_id = interviews.add_round(self.conn, manual, {"at": "2026-11-10T14:00", "kind": "phone_screen", "with_whom": "Sam"})
        found = {item["id"]: item for item in worksearch.activities(self.conn, THURSDAY)}
        sent = found[f"applied-{job}"]
        self.assertEqual((sent["kind"], sent["day"], sent["employer"], sent["method"], sent["contact"], sent["result"]),
                         ("application", date(2026, 11, 3), "Acme", "Online", "https://jobs.example/1", "Waiting to hear"))
        self.assertTrue(sent["with_employer"])
        self.assertEqual((sent["source"], sent["job_id"]), ("pyrite", job))
        self.assertEqual(found[f"applied-{manual}"]["method"], "")  # Pyrite doesn't know how one added by hand went.
        # The interview counts on the round's day, not the day the job moved to Interviewing.
        interview = found[f"round-{round_id}"]
        self.assertEqual((interview["kind"], interview["day"], interview["result"], interview["contact"], interview["note"]),
                         ("interview", date(2026, 11, 10), "Interviewing", "Sam", "Phone screen"))
        self.assertEqual([item["id"] for item in worksearch.activities(self.conn, THURSDAY)],
                         [f"applied-{job}", f"applied-{manual}", f"round-{round_id}"])

    def test_reaching_out_counts_on_the_day_it_names(self):
        day = date.today() - timedelta(days=10)
        job = self.add(status="new")
        store.set_status(self.conn, job, "applied")
        store.log_outreach(self.conn, job, on=day.isoformat(), to="the hiring manager", note="Asked about the team.")
        contact = next(item for item in worksearch.activities(self.conn) if item["kind"] == "contact")
        self.assertEqual((contact["day"], contact["contact"], contact["employer"]), (day, "the hiring manager. Asked about the team", "Acme"))

    def test_a_note_that_names_no_one_is_a_note_and_not_who_was_contacted(self):
        job = self.applied("2026-11-03")
        today = datetime.now()
        store.log_outreach(self.conn, job, on=(today - timedelta(days=2)).date().isoformat(), to="", note="Told them about an offer.")
        store.log_outreach(self.conn, job, on=(today - timedelta(days=1)).date().isoformat(), to="", note="")
        told, bare = [item for item in worksearch.activities(self.conn) if item["kind"] == "contact"]
        self.assertEqual((told["contact"], told["note"]), ("", "Told them about an offer"))
        self.assertEqual((bare["contact"], bare["note"]), ("", ""))

    def test_an_offer_turned_down_says_so_and_not_that_you_withdrew(self):
        offered = self.applied("2026-11-03")
        dropped = self.applied("2026-11-04", company="Initech", title="Test Engineer", source_id="2")
        round_id = interviews.add_round(self.conn, offered, {"at": "2026-11-10T14:00", "kind": "phone_screen"})
        store.set_status(self.conn, offered, "offer")

        def results():
            found = {item["id"]: item["result"] for item in worksearch.activities(self.conn)}
            return found[f"applied-{offered}"], found[f"round-{round_id}"], found[f"applied-{dropped}"]
        self.assertEqual(results(), ("Offer", "Offer", "Waiting to hear"))
        for job in (offered, dropped):
            store.set_status(self.conn, job, "withdrawn")
        self.assertEqual(results(), ("Offer, declined", "Offer, declined", "Withdrew"))
        rows = list(csv.DictReader(io.StringIO(worksearch.csv_text(self.conn, config(claim_start="2026-11-01"), date.today()))))
        self.assertEqual({row["Employer or event"]: row["Result"] for row in rows}, {"Acme": "Offer, declined", "Initech": "Withdrew"})

    def test_a_reached_out_note_is_read_in_the_year_before_it_was_logged(self):
        self.assertEqual(worksearch._outreach("On Dec 30, to Sam.", date(2027, 1, 2)), (date(2026, 12, 30), "Sam."))
        self.assertEqual(worksearch._outreach("On Jan 2", date(2027, 1, 2)), (date(2027, 1, 2), ""))
        self.assertIsNone(worksearch._outreach("Called them", date(2027, 1, 2)))
        self.assertIsNone(worksearch._outreach("On Feb 30", date(2027, 1, 2)))

    def test_an_activity_you_log_counts_and_can_be_changed_taken_off_and_put_back(self):
        added = worksearch.add(self.conn, {"day": "2026-11-10", "kind": "job_fair", "employer": "County tech job fair",
                                           "method": "In person", "note": "  Spoke with three employers.\n"}, today=THURSDAY)
        self.assertIsNone(added["note"])
        item = next(item for item in worksearch.activities(self.conn) if item["source"] == "you")
        self.assertEqual((item["id"], item["kind"], item["label"], item["with_employer"], item["note"]),
                         (f"logged-{added['id']}", "job_fair", "Went to a job fair", False, "Spoke with three employers."))
        worksearch.update(self.conn, item["id"], {"day": "2026-11-11", "kind": "workshop", "employer": "",
                                                  "contact": "Job center"}, today=THURSDAY)
        item = next(item for item in worksearch.activities(self.conn) if item["source"] == "you")
        self.assertEqual((item["day"], item["kind"], item["employer"], item["contact"]), (date(2026, 11, 11), "workshop", "", "Job center"))
        worksearch.remove(self.conn, added["id"])
        self.assertEqual(worksearch.activities(self.conn), [])
        with self.assertRaisesRegex(ValueError, "no activity"):
            worksearch.remove(self.conn, added["id"])
        with self.assertRaisesRegex(ValueError, "no activity to change: it was taken off the record since"):
            worksearch.update(self.conn, added["id"], {"day": "2026-11-11", "kind": "workshop", "note": "x"}, today=THURSDAY)
        with self.assertRaisesRegex(ValueError, "no activity 99 you logged"):
            worksearch.update(self.conn, 99, {"day": "2026-11-11", "kind": "workshop", "note": "x"}, today=THURSDAY)
        worksearch.remove(self.conn, f"logged-{added['id']}", undo=True)
        self.assertEqual(len(worksearch.activities(self.conn)), 1)
        with self.assertRaisesRegex(ValueError, "took off"):
            worksearch.remove(self.conn, added["id"], undo=True)

    def test_pyrite_s_own_activities_are_changed_at_the_job(self):
        job = self.applied("2026-11-03")
        for row in (f"applied-{job}", "outreach-3"):
            with self.subTest(row), self.assertRaisesRegex(ValueError, "Only an activity you logged"):
                worksearch.update(self.conn, row, {"day": "2026-11-03", "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        for row in ("", None, "1; DROP TABLE", "applied-x", "outreach-3", f"interview-{job}", "round-7"):
            with self.subTest(row), self.assertRaisesRegex(ValueError, "no activity"):
                worksearch.remove(self.conn, row)

    def test_moving_a_job_to_interviewing_adds_no_interview_by_itself(self):
        job = self.add(status="new")
        for status in ("applied", "interviewing"):
            store.set_status(self.conn, job, status)
        self.assertEqual([item["kind"] for item in worksearch.activities(self.conn)], ["application"])

    def test_one_pyrite_counted_can_be_taken_off_and_put_back(self):
        job = self.applied("2026-11-03")
        name = f"applied-{job}"
        worksearch.remove(self.conn, name)
        self.assertEqual(worksearch.activities(self.conn), [])
        self.assertEqual(store.get_job(self.conn, job)["status"], "applied")  # The job stays as it is.
        said = [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ?",
                                                           (job, worksearch.RECORD_EVENT))]
        self.assertEqual(said, [f"Took “Applied for a job” on Nov 3 off the work search record. "
                                f"`pyrite worksearch undo {name}` puts it back."])
        # Taken off, it's no longer the one a logged application would be counted twice with.
        self.assertIsNone(worksearch._same_as_pyrite(self.conn, {"kind": "application", "day": "2026-11-03", "employer": "Acme"}))
        with self.assertRaisesRegex(ValueError, f"no activity {name} on the record"):
            worksearch.remove(self.conn, name)
        worksearch.remove(self.conn, name, undo=True)
        self.assertEqual([item["id"] for item in worksearch.activities(self.conn)], [name])
        self.assertIn("Put “Applied for a job” on Nov 3 back on the work search record.",
                      [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ?", (worksearch.RECORD_EVENT,))])
        with self.assertRaisesRegex(ValueError, "you took off"):
            worksearch.remove(self.conn, name, undo=True)

    def test_an_interview_taken_off_leaves_one_on_another_day(self):
        job = self.add(company="Initech", status="interviewing", applied_at=local_noon("2026-11-04"), interview_at=local_noon("2026-11-05"))
        first = interviews.add_round(self.conn, job, {"at": "2026-11-10", "kind": "phone_screen"})
        worksearch.remove(self.conn, f"round-{first}")
        self.assertEqual([item["kind"] for item in worksearch.activities(self.conn, THURSDAY)], ["application"])
        self.assertIn(f"Took “Interviewed” on Nov 10 off the work search record. `pyrite worksearch undo round-{first}` puts it back.",
                      [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE kind = ?", (worksearch.RECORD_EVENT,))])
        interviews.add_round(self.conn, job, {"at": "2026-11-17", "kind": "onsite"})
        self.assertEqual([(item["kind"], item["day"]) for item in worksearch.activities(self.conn, THURSDAY)],
                         [("application", date(2026, 11, 4)), ("interview", date(2026, 11, 17))])
        worksearch.remove(self.conn, f"round-{first}", undo=True)
        self.assertEqual(len(worksearch.activities(self.conn, THURSDAY)), 3)

    def test_what_you_log_is_checked(self):
        good = {"day": "2026-11-10", "kind": "contact", "employer": "Acme"}
        for changes, said in (({"day": "Nov 10"}, "YYYY-MM-DD"), ({"day": "2026-11-20"}, "hasn't come yet"),
                              ({"day": "2024-11-10"}, "two years"), ({"kind": "lunch"}, "Say what you did"),
                              ({"employer": ""}, "Name the employer"), ({"employer": "x" * 151}, "at most 150"),
                              ({"note": 5}, "should be text"),
                              ({"kind": "networking", "employer": ""}, "Say what it was")):
            with self.subTest(changes), self.assertRaisesRegex(ValueError, said):
                worksearch.add(self.conn, {**good, **changes}, today=THURSDAY)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM work_search").fetchone()[0], 0)

    def test_logging_an_application_pyrite_already_counts_says_so(self):
        self.applied("2026-11-03")
        body = {"day": "2026-11-03", "kind": "application", "employer": "acme"}
        self.assertIn("already counts an application to Acme", worksearch.add(self.conn, body, today=THURSDAY)["note"])
        self.assertIsNone(worksearch.add(self.conn, {**body, "day": "2026-11-04"}, today=THURSDAY)["note"])

    def test_it_is_said_whichever_came_first(self):
        """Logged by hand and then recorded on a job, one application counts twice, and nothing said so."""
        logged = worksearch.add(self.conn, {"day": "2026-11-03", "kind": "application", "employer": "acme, inc."}, today=THURSDAY)["id"]
        job = self.applied("2026-11-03")
        said = ("You also logged an application to acme, inc. that day under Work search. If it's the same one, take it off there "
                "so it isn't counted twice.")
        self.assertEqual(worksearch.logged_too(self.conn, config(), job), said)
        for name, other in (("another day", self.applied("2026-11-04", source_id="2")), ("another employer", self.applied("2026-11-03", source_id="3", company="Acme Robotics")),
                            ("not sent", self.add(source_id="4", company="Acme"))):
            with self.subTest(name):
                self.assertEqual(worksearch.logged_too(self.conn, config(), other), "")
        # With only one of the two on the record, there's nothing to take off.
        worksearch.remove(self.conn, f"applied-{job}")
        self.assertEqual(worksearch.logged_too(self.conn, config(), job), "")
        worksearch.remove(self.conn, f"applied-{job}", undo=True)
        worksearch.remove(self.conn, logged)
        self.assertEqual(worksearch.logged_too(self.conn, config(), job), "")
        worksearch.remove(self.conn, logged, undo=True)
        self.assertEqual(worksearch.logged_too(self.conn, config(claiming=False), job), "", "Work search is off, so nothing is counted")
        # Another kind of thing done there that day is another activity.
        worksearch.update(self.conn, logged, {"day": "2026-11-03", "kind": "interview", "employer": "Acme"}, today=THURSDAY)
        self.assertEqual(worksearch.logged_too(self.conn, config(), job), "")

    def test_a_contact_logged_by_hand_and_a_reached_out_note_are_one(self):
        day = date.today() - timedelta(days=10)
        job = self.applied((day - timedelta(days=5)).isoformat())
        body = {"day": day.isoformat(), "kind": "contact", "employer": "ACME"}
        logged = worksearch.add(self.conn, body)
        self.assertIsNone(logged["note"])
        store.log_outreach(self.conn, job, on=day.isoformat(), to="the hiring manager", note="Asked about the team.")
        self.assertEqual(worksearch.logged_too(self.conn, config(), job, "contact"),
                         "You also logged a contact with ACME that day under Work search. If it's the same one, take it off there so it isn't counted twice.")
        self.assertEqual(worksearch.logged_too(self.conn, config(), job), "", "the application is another thing")
        self.assertEqual(worksearch.add(self.conn, body)["note"], "Pyrite already counts a contact with Acme that day, from Reached out. "
                         "If this is the same one, take it off so it isn't counted twice.")
        # The note just logged is the one asked about, not one from before it.
        store.log_outreach(self.conn, job, on=(day + timedelta(days=1)).isoformat())
        self.assertEqual(worksearch.logged_too(self.conn, config(), job, "contact"), "")

    def test_one_logged_by_hand_and_then_changed_to_match_is_pointed_out_once(self):
        self.applied("2026-11-03")
        body = {"day": "2026-11-04", "kind": "application", "employer": "Acme"}
        logged = worksearch.add(self.conn, body, today=THURSDAY)["id"]
        self.assertIsNone(worksearch.update(self.conn, logged, {**body, "note": "In person"}, today=THURSDAY))
        self.assertIn("already counts an application to Acme", worksearch.update(self.conn, logged, {**body, "day": "2026-11-03"}, today=THURSDAY))
        # Said already, so a word changed in its note doesn't say it again.
        self.assertIsNone(worksearch.update(self.conn, logged, {**body, "day": "2026-11-03", "note": "By mail"}, today=THURSDAY))

    def test_what_an_action_on_a_job_answers(self):
        """What the page is told after the press that makes two of one, and after no other."""
        worksearch.add(self.conn, {"day": "2026-11-03", "kind": "application", "employer": "Acme"}, today=THURSDAY)
        job = self.applied("2026-11-03")
        said = {"logged_too": worksearch.logged_too(self.conn, config(), job)}
        for body in ({"action": "status", "status": "applied"}, {"action": "applied_without_draft"}, {"action": "edit", "fields": {"applied_on": "2026-11-03"}},
                     {"action": "edit", "fields": {"company": "Acme"}}):
            with self.subTest(body):
                self.assertEqual(worksearch.after_action(self.conn, config(), job, body), said)
        for body in ({"action": "status", "status": "rejected"}, {"action": "edit", "fields": {"comp": "$90k"}}, {"action": "edit"}, {"action": "note"}, {},
                     {"action": "reached_out"}, {"action": "remove"}):
            with self.subTest(body):
                self.assertEqual(worksearch.after_action(self.conn, config(), job, body), {})
        self.assertEqual(worksearch.after_action(self.conn, config(), 999, {"action": "applied_without_draft"}), {})


class InterviewRounds(Base):
    """An interview counts on the day of its round, once that day has come: the record is one the user certifies."""

    def interviewing(self, company="Initech", **kw):
        kw.setdefault("interview_at", local_noon("2026-11-03"))
        kw.setdefault("applied_at", local_noon("2026-11-02"))
        return self.add(company=company, source_id=f"{company} {kw.get('title', '')}", status="interviewing", **kw)

    def interviews(self, today=THURSDAY):
        return [(item["id"], item["kind"], item["day"]) for item in worksearch.activities(self.conn, today)
                if item["kind"] in ("interview", "assessment")]

    def test_a_round_still_to_come_counts_only_once_its_day_has_come(self):
        job = self.interviewing()
        later = interviews.add_round(self.conn, job, {"at": "2026-11-23T10:00", "kind": "phone_screen"})
        self.assertEqual(self.interviews(), [])
        week = worksearch.weeks(self.conn, config(), THURSDAY)[0]
        self.assertEqual(week["count"], 0)  # Not in this week, the week the job moved, nor any other.
        self.assertEqual(self.interviews(date(2026, 11, 23)), [(f"round-{later}", "interview", date(2026, 11, 23))])
        # A round today counts today.
        today = interviews.add_round(self.conn, job, {"at": THURSDAY.isoformat(), "kind": "recruiter"})
        self.assertEqual(self.interviews(), [(f"round-{today}", "interview", THURSDAY)])

    def test_each_round_that_happened_counts_on_its_own_day_and_a_removed_round_takes_it_off(self):
        job = self.interviewing()
        first = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        second = interviews.add_round(self.conn, job, {"at": "2026-11-12T09:00", "kind": "technical"})
        self.assertEqual(self.interviews(), [(f"round-{first}", "interview", date(2026, 11, 5)),
                                             (f"round-{second}", "interview", date(2026, 11, 12))])
        weeks = worksearch.weeks(self.conn, config(), THURSDAY)
        self.assertEqual([week["count"] for week in weeks], [0, 1, 2])  # The application and the first round, then the second.
        interviews.delete_round(self.conn, job, second)
        self.assertEqual(self.interviews(), [(f"round-{first}", "interview", date(2026, 11, 5))])

    def test_two_rounds_on_one_day_at_one_employer_are_one_interview(self):
        job = self.interviewing()
        first = interviews.add_round(self.conn, job, {"at": "2026-11-12T09:00", "kind": "technical", "with_whom": "Ana"})
        interviews.add_round(self.conn, job, {"at": "2026-11-12T13:00", "kind": "hiring_manager", "with_whom": "Raj"})
        found = [item for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview"]
        self.assertEqual([(item["id"], item["contact"], item["note"]) for item in found],
                         [(f"round-{first}", "Ana; Raj", "Technical; Hiring manager")])

    def test_a_take_home_is_a_skills_test_not_an_interview(self):
        job = self.interviewing()
        take_home = interviews.add_round(self.conn, job, {"at": "2026-11-09", "kind": "take_home"})
        self.assertEqual(self.interviews(), [(f"round-{take_home}", "assessment", date(2026, 11, 9))])

    def test_a_round_set_after_the_job_closed_never_happened(self):
        job = self.interviewing()
        kept = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        interviews.add_round(self.conn, job, {"at": "2026-11-16", "kind": "onsite"})
        self.conn.execute("UPDATE rounds SET created_at = ?", (local_noon("2026-11-04"),))
        self.close(job, "withdrawn")
        self.assertEqual(self.interviews(), [(f"round-{kept}", "interview", date(2026, 11, 5))])

    def close(self, job, status, on="2026-11-10"):
        self.conn.execute("UPDATE jobs SET status = ?, closed_out_at = ? WHERE id = ?", (status, local_noon(on), job))

    def test_an_earlier_application_added_with_its_outcome_keeps_its_rounds(self):
        # #766: its closing is stamped with the day it was sent, the only one known, so every round looked too late.
        for outcome in ("rejected", "withdrawn", "ghosted"):
            with self.subTest(outcome):
                job = self.add(company=outcome, source_id=outcome)
                tracking.readd_applied(self.conn, job, "2026-11-02", outcome)
                number = interviews.add_round(self.conn, job, {"at": "2026-11-12", "kind": "phone_screen"})
                self.assertIn((f"round-{number}", "interview", date(2026, 11, 12)), self.interviews())
                self.assertEqual(worksearch.called_off(self.conn, None, THURSDAY), [])

    def test_a_withdrawn_application_added_again_as_rejected_keeps_its_interview(self):
        job = self.interviewing()
        number = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        self.conn.execute("UPDATE rounds SET created_at = ?", (local_noon("2026-11-04"),))
        self.close(job, "withdrawn")
        self.assertEqual(tracking.readd_applied(self.conn, job, "", "rejected"), "moved")
        self.assertEqual(self.interviews(), [(f"round-{number}", "interview", date(2026, 11, 5))])

    def test_which_rounds_after_a_closing_day_count(self):
        booked, since = local_noon("2026-11-04"), local_noon("2026-11-17")
        for status, added, counts in (("rejected", booked, False), ("withdrawn", booked, False), ("rejected", since, True),
                                      ("withdrawn", since, True), ("ghosted", booked, True), ("closed", booked, True)):
            with self.subTest(status=status, added=added):
                self.conn.execute("DELETE FROM rounds")
                self.conn.execute("DELETE FROM events")
                self.conn.execute("DELETE FROM jobs")
                job = self.interviewing()
                interviews.add_round(self.conn, job, {"at": "2026-11-16", "kind": "onsite"})
                self.conn.execute("UPDATE rounds SET created_at = ?", (added,))
                self.close(job, status)
                self.assertEqual(len(self.interviews()), int(counts))
                named = worksearch.view(self.conn, config(), THURSDAY)["called_off"]
                self.assertEqual([(row["job_id"], row["day"]) for row in named], [] if counts else [(job, "2026-11-16")])

    def test_a_round_left_out_is_named_and_counts_once_its_added_again(self):
        job = self.interviewing()
        first = interviews.add_round(self.conn, job, {"at": "2026-11-16", "kind": "onsite"})
        ahead = interviews.add_round(self.conn, job, {"at": "2026-11-25", "kind": "onsite"})
        self.conn.execute("UPDATE rounds SET created_at = ?", (local_noon("2026-11-04"),))
        self.close(job, "rejected")
        named = worksearch.view(self.conn, config(), THURSDAY)["called_off"]
        self.assertEqual([row["day"] for row in named], ["2026-11-16"], "one whose day hasn't come isn't missing")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_called_off(named)
        self.assertIn("Nov 16", out.getvalue())
        # One logged by hand that day is the interview.
        logged = worksearch.add(self.conn, {"day": "2026-11-16", "kind": "interview", "employer": "Initech"}, today=THURSDAY)
        self.assertEqual(worksearch.called_off(self.conn, None, THURSDAY), [])
        worksearch.remove(self.conn, logged["id"])
        interviews.delete_round(self.conn, job, first)
        interviews.delete_round(self.conn, job, ahead)
        again = interviews.add_round(self.conn, job, {"at": "2026-11-16", "kind": "onsite"})
        self.assertEqual(self.interviews(), [(f"round-{again}", "interview", date(2026, 11, 16))])
        self.assertEqual(worksearch.called_off(self.conn, None, THURSDAY), [])

    def test_an_interview_you_logged_by_hand_is_not_counted_twice(self):
        job = self.interviewing()
        interviews.add_round(self.conn, job, {"at": "2026-11-12", "kind": "phone_screen"})
        added = worksearch.add(self.conn, {"day": "2026-11-12", "kind": "interview", "employer": "initech", "method": "Phone"},
                               today=THURSDAY)
        self.assertIn("already counts an interview at Initech that day", added["note"])
        found = [item for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview"]
        self.assertEqual([item["source"] for item in found], ["you"])  # Yours, with what you wrote, in its place.
        worksearch.remove(self.conn, added["id"])
        self.assertEqual([item["source"] for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview"],
                         ["pyrite"])

    def test_a_job_interviewing_with_no_round_is_named_so_its_day_can_be_added(self):
        job = self.interviewing(company="Initech")
        dated = self.interviewing(company="Globex")
        interviews.add_round(self.conn, dated, {"at": "2026-11-23", "kind": "phone_screen"})
        self.interviewing(company="Hooli", interview_at=local_noon("2026-09-01"))  # Before the claim, so not asked about.
        found = worksearch.view(self.conn, config(), THURSDAY)
        self.assertEqual([(item["job_id"], item["employer"]) for item in found["undated"]], [(job, "Initech")])
        # One you logged by hand since is dated, by you.
        logged = worksearch.add(self.conn, {"day": "2026-11-18", "kind": "interview", "employer": "Initech"}, today=THURSDAY)
        self.assertEqual(worksearch.view(self.conn, config(), THURSDAY)["undated"], [])
        worksearch.remove(self.conn, logged["id"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_undated(found["undated"])
        self.assertIn("Initech", out.getvalue())
        self.assertIn("add the round", out.getvalue())

    def test_one_logged_by_hand_since_interview_was_pressed_settles_it(self):
        """One held before that isn't the one that was pressed: a phone screen logged on the 10th cleared the notice for the visit
        asked for on the 16th, which was then never counted."""
        job = self.interviewing(company="Quill Foundry", applied_at=local_noon("2026-11-03"), interview_at=local_noon("2026-11-18"))
        for day, asked in (("2026-11-02", [job]), ("2026-11-03", [job]), ("2026-11-17", [job]), ("2026-11-18", []), ("2026-11-19", [])):
            with self.subTest(day):
                logged = worksearch.add(self.conn, {"day": day, "kind": "interview", "employer": "quill foundry"}, today=THURSDAY)
                self.assertEqual([item["job_id"] for item in worksearch.undated(self.conn, date(2026, 11, 1))], asked)
                worksearch.remove(self.conn, logged["id"])
        for entry in ({"kind": "interview", "employer": "Quill Robotics"}, {"kind": "assessment", "employer": "Quill Foundry"}):
            with self.subTest(entry):
                logged = worksearch.add(self.conn, {"day": "2026-11-18", **entry}, today=THURSDAY)
                self.assertEqual([item["job_id"] for item in worksearch.undated(self.conn)], [job])
                worksearch.remove(self.conn, logged["id"])

    def test_one_logged_by_hand_on_a_rounds_day_is_that_rounds(self):
        """It takes that round's place on the record, so it says nothing of another job there, unless it names that one."""
        at = {"applied_at": local_noon("2026-11-02"), "interview_at": local_noon("2026-11-09")}
        dated, waiting = (self.interviewing(company="Quill Foundry", title=title, **at) for title in ("Moulder", "Core Maker"))
        interviews.add_round(self.conn, dated, {"at": "2026-11-12T10:00", "kind": "onsite"})
        for day, position, asked in ((12, "", [waiting]), (12, "Moulder", [waiting]), (12, "Phone screen", [waiting]), (12, "Core Maker", []),
                                     (12, "Moulder; Core Maker", []), (13, "", []), (13, "Phone screen", []), (13, "Moulder", [waiting])):
            with self.subTest(day=day, position=position):
                logged = worksearch.add(self.conn, {"day": f"2026-11-{day}", "kind": "interview", "employer": "Quill Foundry", "position": position}, today=THURSDAY)
                self.assertEqual([item["job_id"] for item in worksearch.undated(self.conn)], asked)
                worksearch.remove(self.conn, logged["id"])

    def test_one_logged_by_hand_settles_one_job(self):
        """By its position where it names one, and otherwise the job there whose Interview was pressed nearest its day."""
        def job(title, applied, moved, company="Quill Foundry"):
            return self.interviewing(company=company, title=title, applied_at=local_noon(f"2026-11-{applied:02}"), interview_at=local_noon(f"2026-11-{moved:02}"))
        jobs = {"moulder": job("Moulder", 1, 10), "core": job("Core Maker", 2, 17), "elsewhere": job("Moulder", 1, 10, "Ternbase")}
        for logged, left in (
                ([(10, "Moulder")], ["core"]), ([(17, "Core Maker")], ["moulder"]), ([(17, "moulder (nights)")], ["core"]), ([(12, "")], ["core"]),
                ([(17, "")], ["moulder"]), ([(17, ""), (18, "")], []), ([(10, "Moulder"), (17, "")], []), ([(12, ""), (17, "Core Maker")], []),
                # Core Maker's Interview was pressed on the 17th, so one held before then isn't the one it was pressed for.
                ([(16, "Core Maker")], ["moulder", "core"]), ([(12, ""), (13, "")], ["core"]), ([(9, "")], ["moulder", "core"]),
                # Two of one position are its two interviews, and one of another position is another opening's.
                ([(10, "Moulder"), (12, "Moulder")], ["core"]), ([(17, "Welder")], ["moulder", "core"]),
                # A day at an employer is one interview on the record, so one for two jobs names both.
                ([(17, "Moulder; Core Maker")], []), ([(17, "Moulder;")], ["core"]),
                ([(17, "Moulder and Core Maker")], []), ([(17, "Core Maker / Moulder")], []), ([(17, "Moulder, Core Maker")], [])):
            with self.subTest(logged):
                added = [worksearch.add(self.conn, {"day": f"2026-11-{day:02}", "kind": "interview", "employer": "quill foundry", "position": position},
                                        today=THURSDAY)["id"] for day, position in logged]
                self.assertEqual([item["job_id"] for item in worksearch.undated(self.conn)], sorted((jobs[name] for name in (*left, "elsewhere")), key=lambda one: (one == jobs["core"], one)))
                for each in added:
                    worksearch.remove(self.conn, each)
        # One that names a job there with its own round says nothing of another, though the other's title begins the same.
        nights = job("Moulder, Nights", 3, 12)
        interviews.add_round(self.conn, jobs["moulder"], {"at": "2026-11-10", "kind": "onsite"})
        worksearch.add(self.conn, {"day": "2026-11-10", "kind": "interview", "employer": "Quill Foundry", "position": "Moulder"}, today=THURSDAY)
        self.assertEqual({item["job_id"] for item in worksearch.undated(self.conn)}, {jobs["core"], nights, jobs["elsewhere"]})

    def test_one_logged_by_hand_in_other_words_settles_the_only_job_it_can_be(self):
        """The position is typed freely, so where one job at the employer waits for a day, it's that one's."""
        icu = self.interviewing(company="Quill Clinic", title="Registered Nurse - ICU", applied_at=local_noon("2026-11-02"), interview_at=local_noon("2026-11-10"))
        for position in ("RN, ICU", "Nurse", "Phone screen", "Regstered nurse"):
            with self.subTest(position):
                logged = worksearch.add(self.conn, {"day": "2026-11-10", "kind": "interview", "employer": "Quill Clinic", "position": position}, today=THURSDAY)["id"]
                self.assertEqual(worksearch.undated(self.conn), [])
                worksearch.remove(self.conn, logged)
        # A longer title there that the words fit too is the one meant, and the shorter one still waits.
        lead = self.interviewing(company="Quill Clinic", title="Lead Registered Nurse - ICU", applied_at=local_noon("2026-11-03"), interview_at=local_noon("2026-11-12"))
        worksearch.add(self.conn, {"day": "2026-11-12", "kind": "interview", "employer": "Quill Clinic", "position": "Lead Registered Nurse, ICU, nights"}, today=THURSDAY)
        self.assertEqual([item["job_id"] for item in worksearch.undated(self.conn)], [icu])
        self.assertNotEqual(icu, lead)

    def test_what_removing_a_job_would_take_off_the_record(self):
        cfg, day = {"work_search": {"claiming": True}}, "2026-11-12"
        jobs = [self.add(source_id=str(number), company="Initech", status="applied", applied_at=local_noon("2026-11-02")) for number in range(2)]
        for job in jobs:
            interviews.add_round(self.conn, job, {"at": day, "kind": "technical"})
        unsent = self.add(source_id="new")
        for name, job, expected in (("its application", jobs[0], True), ("never sent", unsent, False)):
            with self.subTest(name):
                self.assertIs(worksearch.goes_with(self.conn, cfg, job), expected)
        self.assertFalse(worksearch.goes_with(self.conn, {"work_search": {"claiming": False}}, jobs[0]))
        worksearch.remove(self.conn, f"applied-{jobs[0]}")
        self.assertFalse(worksearch.goes_with(self.conn, cfg, jobs[0]), "the other job's round keeps the interview there")
        interviews.delete_round(self.conn, jobs[1], interviews.rounds(self.conn, jobs[1])[0]["id"])
        self.assertTrue(worksearch.goes_with(self.conn, cfg, jobs[0]))

    def test_removing_a_job_clears_its_rounds_taken_off(self):
        job = self.interviewing()
        self.conn.execute("UPDATE jobs SET source_key = 'manual' WHERE id = ?", (job,))
        first = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        worksearch.remove(self.conn, f"round-{first}")
        tracking.remove(self.conn, job)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM work_search_off").fetchone()[0], 0)

    def test_deleting_a_round_clears_it_from_the_taken_off_list(self):
        # A round's number is given again once the last is deleted, so a row left behind would take off the next round.
        job = self.interviewing()
        first = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        worksearch.remove(self.conn, f"round-{first}")
        interviews.delete_round(self.conn, job, first)
        again = interviews.add_round(self.conn, job, {"at": "2026-11-05", "kind": "phone_screen"})
        self.assertEqual(self.interviews(), [(f"round-{again}", "interview", date(2026, 11, 5))])

    def test_a_round_later_today_counts_once_its_time_has_come(self):
        # Saved in the morning, a record mustn't claim an interview that afternoon that may yet be called off.
        job = self.interviewing()
        later = interviews.add_round(self.conn, job, {"at": f"{THURSDAY}T15:00", "kind": "onsite"})
        self.assertEqual(self.interviews_at(datetime(2026, 11, 19, 9, 0)), [])
        self.assertEqual(self.interviews_at(datetime(2026, 11, 19, 15, 0)), [(f"round-{later}", "interview", THURSDAY)])
        week = worksearch.weeks(self.conn, config(), THURSDAY, now=datetime(2026, 11, 19, 9, 0))[0]
        self.assertEqual(week["count"], 0)
        # Asked about a day gone by, the whole day has come.
        self.assertEqual(self.interviews(date(2026, 11, 20)), [(f"round-{later}", "interview", THURSDAY)])

    def test_rounds_for_two_jobs_at_one_employer_on_one_day_are_one_interview(self):
        # A panel that covers two of an employer's postings is one interview, as a state counts a contact.
        first = self.interviewing(title="Firmware Engineer")
        second = self.add(company="Initech", source_id="initech-2", title="Firmware Lead", status="interviewing",
                          applied_at=local_noon("2026-11-02"), interview_at=local_noon("2026-11-03"))
        one = interviews.add_round(self.conn, first, {"at": "2026-11-12T09:00", "kind": "panel"})
        interviews.add_round(self.conn, second, {"at": "2026-11-12T09:00", "kind": "panel"})
        found = [item for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview"]
        self.assertEqual([(item["id"], item["day"], item["position"]) for item in found],
                         [(f"round-{one}", date(2026, 11, 12), "Firmware Engineer; Firmware Lead")])
        # One logged by hand there that day is the interview, whichever way it was recorded.
        worksearch.add(self.conn, {"day": "2026-11-12", "kind": "interview", "employer": "initech"}, today=THURSDAY)
        self.assertEqual([item["source"] for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview"],
                         ["you"])

    def test_an_interview_taken_off_stays_off_whichever_of_its_rounds_goes(self):
        # The record is certified to the state: deleting a round, moving it or removing its job never puts back a day
        # you took off.
        job = self.interviewing()
        first = interviews.add_round(self.conn, job, {"at": "2026-11-12T09:00", "kind": "technical"})
        interviews.add_round(self.conn, job, {"at": "2026-11-12T13:00", "kind": "hiring_manager"})
        worksearch.remove(self.conn, f"round-{first}")
        self.assertEqual(self.interviews(), [])
        interviews.delete_round(self.conn, job, first)
        self.assertEqual(self.interviews(), [])
        # A round added that day afterwards is the same day's interview, still off.
        third = interviews.add_round(self.conn, job, {"at": "2026-11-12T16:00", "kind": "onsite"})
        self.assertEqual(self.interviews(), [])
        # Moving the day's first round to another day leaves the day off, and counts the day it moved to.
        moved = min(row[0] for row in self.conn.execute("SELECT id FROM rounds WHERE job_id = ?", (job,)))
        interviews.update_round(self.conn, job, moved, {"at": "2026-11-13T10:00"})
        self.assertEqual(self.interviews(), [(f"round-{moved}", "interview", date(2026, 11, 13))])
        # Putting it back puts back the day it was taken off, by the name the record shows it under now.
        worksearch.remove(self.conn, f"round-{third}", undo=True)
        self.assertEqual(self.interviews(), [(f"round-{third}", "interview", date(2026, 11, 12)),
                                             (f"round-{moved}", "interview", date(2026, 11, 13))])

    def test_undoing_a_rounds_removal_leaves_what_you_put_back_since_on_the_record(self):
        for name, since, counted in (("nothing since", [], 0), ("put back", ["on"], 1), ("put back and taken off again", ["on", "off"], 0)):
            with self.subTest(name):
                job = self.add(source_id=name, company=f"Initech {name}", status="interviewing", applied_at=local_noon("2026-11-02"))
                stays, goes = (interviews.add_round(self.conn, job, {"at": f"2026-11-12T{hour}:00", "kind": "technical"}) for hour in ("09", "13"))
                worksearch.remove(self.conn, f"round-{stays}")
                interviews.delete_round(self.conn, job, goes)
                for step in since:
                    worksearch.remove(self.conn, f"round-{stays}", undo=step == "on")
                interviews.undo_round(self.conn, job, goes)
                self.assertEqual(len([item for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview" and item["job_id"] == job]), counted)
        # One added since is off with the day, and has no note of its own till the removal passes it one.
        job = self.add(source_id="later", company="Quillmesh", status="interviewing", applied_at=local_noon("2026-11-02"))
        goes = interviews.add_round(self.conn, job, {"at": "2026-11-12", "kind": "technical"})
        worksearch.remove(self.conn, f"round-{goes}")
        interviews.add_round(self.conn, job, {"at": "2026-11-12", "kind": "onsite"})
        interviews.delete_round(self.conn, job, goes)
        interviews.undo_round(self.conn, job, goes)
        self.assertEqual([item for item in worksearch.activities(self.conn, THURSDAY) if item["kind"] == "interview" and item["job_id"] == job], [])

    def test_an_interview_taken_off_stays_off_when_its_round_is_put_later_that_day(self):
        job, now = self.interviewing(), datetime(2026, 11, 19, 12)
        with mock.patch.object(store, "now", return_value="2026-11-19T15:00:00+00:00"):
            moved = interviews.add_round(self.conn, job, {"at": "2026-11-19", "kind": "technical"})
        worksearch.remove(self.conn, f"round-{moved}")
        interviews.update_round(self.conn, job, moved, {"at": "2026-11-19T16:00"})
        another = interviews.add_round(self.conn, job, {"at": "2026-11-19T09:00", "kind": "onsite"})

        def counted(at):
            return [item["id"] for item in worksearch.activities(self.conn, THURSDAY, at) if item["kind"] == "interview"]
        self.assertEqual((counted(now), counted(now.replace(hour=17))), ([], []), "it doesn't count at noon and stop at five")
        worksearch.remove(self.conn, f"round-{moved}", undo=True)
        self.assertEqual(counted(now), [f"round-{another}"])

    def test_an_interview_taken_off_stays_off_when_the_job_holding_its_first_round_is_removed(self):
        first = self.interviewing(title="Firmware Engineer")
        self.conn.execute("UPDATE jobs SET source_key = 'manual' WHERE id = ?", (first,))
        second = self.add(company="Initech", source_id="initech-2", title="Firmware Lead", status="interviewing",
                          applied_at=local_noon("2026-11-02"), interview_at=local_noon("2026-11-03"))
        one = interviews.add_round(self.conn, first, {"at": "2026-11-12T09:00", "kind": "panel"})
        interviews.add_round(self.conn, second, {"at": "2026-11-12T09:00", "kind": "panel"})
        worksearch.remove(self.conn, f"round-{one}")
        tracking.remove(self.conn, first)
        self.assertEqual(self.interviews(), [])

    def test_an_interview_logged_twice_at_one_employer_on_one_day_is_refused(self):
        # One a day at one employer, as the rounds count it: a second would count twice on a record you certify.
        job = self.interviewing(company="Quill Robotics")
        interviews.add_round(self.conn, job, {"at": "2026-11-16", "kind": "phone_screen"})
        body = {"day": "2026-11-16", "kind": "interview", "employer": "Quill Robotics"}
        first = worksearch.add(self.conn, body, today=THURSDAY)
        for again in (body, {**body, "employer": " quill  robotics"}):
            with self.subTest(again), self.assertRaisesRegex(ValueError, rf"already logged an interview at Quill Robotics on Nov 16 \(#{first['id']}\)"):
                worksearch.add(self.conn, again, today=THURSDAY)
        other = worksearch.add(self.conn, {**body, "day": "2026-11-17"}, today=THURSDAY)
        with self.assertRaisesRegex(ValueError, "already logged an interview"):
            worksearch.update(self.conn, other["id"], body, today=THURSDAY)
        worksearch.update(self.conn, first["id"], {**body, "note": "Phone screen"}, today=THURSDAY)  # Itself is no clash.
        worksearch.remove(self.conn, first["id"])  # One taken off doesn't count, so it's no clash either.
        worksearch.add(self.conn, body, today=THURSDAY)
        self.assertEqual(len([i for i in worksearch.activities(self.conn, THURSDAY) if i["kind"] == "interview"]), 2)
        with self.assertRaisesRegex(ValueError, "already logged an interview"):  # Nor can putting the first back.
            worksearch.remove(self.conn, first["id"], undo=True)

    def interviews_at(self, now):
        return [(item["id"], item["kind"], item["day"]) for item in worksearch.activities(self.conn, now.date(), now=now)
                if item["kind"] in ("interview", "assessment")]


class OneNameTwoSpellings(Base):
    """'Contoso, Inc.' and 'Contoso' are one employer on the record, as in My companies (#769)."""
    DAY = date(2026, 12, 21)
    AFTER = date(2026, 12, 23)

    def round_at(self, company, day=None, kind="phone_screen", **kw):
        job = self.add(company=company, source_id=f"{company}-{day}-{kind}", status="interviewing",
                       applied_at=local_noon("2026-11-02"), interview_at=local_noon("2026-11-03"), **kw)
        made = interviews.add_round(self.conn, job, {"at": (day or self.DAY).isoformat(), "kind": kind, "with_whom": ""})
        self.conn.execute("UPDATE rounds SET created_at = '2026-11-03T12:00:00+00:00' WHERE id = ?", (made,))
        return made

    def clear(self):
        for table in ("work_search_off", "events", "rounds", "jobs"):
            self.conn.execute(f"DELETE FROM {table}")

    def on_record(self):
        return [(item["id"], item["employer"]) for item in worksearch.activities(self.conn, self.AFTER) if item["kind"] == "interview"]

    def off_before(self, number):
        """A round's interview taken off while each spelling was an interview of its own."""
        self.conn.execute("INSERT INTO work_search_off (activity, day, removed_at) VALUES (?, ?, ?)",
                          (f"round-{number}", self.DAY.isoformat(), store.now()))

    def test_two_rounds_on_one_day_are_one_interview_with_both_names(self):
        first = self.round_at("Contoso, Inc.")
        self.round_at("Contoso", kind="technical")
        self.round_at("CONTOSO", kind="panel")  # Only its case differs, so it isn't named again.
        self.assertEqual(self.on_record(), [(f"round-{first}", "Contoso, Inc.; Contoso")])
        self.assertIn("Contoso, Inc.; Contoso", worksearch.csv_text(self.conn, config(), self.AFTER))

    def test_names_that_share_a_word_stay_apart(self):
        one, other = self.round_at("Quillmesh Robotics"), self.round_at("Quillmesh Health")
        self.assertEqual(self.on_record(), [(f"round-{one}", "Quillmesh Robotics"), (f"round-{other}", "Quillmesh Health")])

    def test_one_logged_by_hand_under_the_other_spelling_is_the_same_interview(self):
        self.round_at("Contoso, Inc.")
        self.round_at("Contoso", kind="technical")
        body = {"day": self.DAY.isoformat(), "kind": "interview", "employer": "Contoso"}
        self.assertIn("already counts an interview at Contoso, Inc.; Contoso", worksearch.add(self.conn, body, today=self.AFTER)["note"])
        self.assertEqual([name for _, name in self.on_record()], ["Contoso"])
        with self.assertRaisesRegex(ValueError, "already logged an interview at Contoso on"):
            worksearch.add(self.conn, {**body, "employer": "Contoso Inc"}, today=self.AFTER)

    def test_an_application_logged_under_the_other_spelling_is_pointed_out(self):
        self.add(company="Contoso, Inc.", source_id="sent", status="applied", applied_at=local_noon("2026-12-21"))
        body = {"day": "2026-12-21", "kind": "application", "employer": "Contoso"}
        self.assertIn("already counts an application to Contoso, Inc.", worksearch.add(self.conn, body, today=self.AFTER)["note"])

    def test_a_job_with_no_round_is_dated_by_one_logged_under_the_other_spelling(self):
        self.add(company="Contoso, Inc.", source_id="undated", status="interviewing", applied_at=local_noon("2026-12-14"),
                 interview_at=local_noon("2026-12-20"))
        self.assertEqual(len(worksearch.undated(self.conn)), 1)
        worksearch.add(self.conn, {"day": "2026-12-21", "kind": "interview", "employer": "Contoso"}, today=self.AFTER)
        self.assertEqual(worksearch.undated(self.conn), [])

    def test_taken_off_it_stays_off_whichever_spelling_goes_or_comes(self):
        for gone in ("Contoso, Inc.", "Contoso"):
            with self.subTest(deleted=gone):
                self.clear()
                numbers = {name: self.round_at(name) for name in ("Contoso, Inc.", "Contoso")}
                name = self.on_record()[0][0]
                worksearch.remove(self.conn, name)
                self.assertEqual(self.on_record(), [])
                job = self.conn.execute("SELECT job_id FROM rounds WHERE id = ?", (numbers[gone],)).fetchone()[0]
                interviews.delete_round(self.conn, job, numbers[gone])
                self.assertEqual(self.on_record(), [])
                interviews.undo_round(self.conn, job, numbers[gone])
                self.assertEqual(self.on_record(), [])
                # One added since, under a third spelling, is the same day's interview.
                late = self.round_at("Contoso LLC", kind="onsite")
                self.conn.execute("UPDATE rounds SET created_at = ? WHERE id = ?", (store.now(), late))
                self.assertEqual(self.on_record(), [])
                worksearch.remove(self.conn, name, undo=True)
                self.assertEqual(len(self.on_record()), 1)

    def test_one_spelling_taken_off_as_a_copy_stays_off_and_leaves_the_other(self):
        # Taking the second off by hand was the way to count one interview once. It doesn't come back, nor take the first
        # with it, not even when its round is deleted.
        for copy in (0, 1):
            with self.subTest(copy=copy):
                self.clear()
                names = ("Contoso, Inc.", "Contoso")
                numbers = [self.round_at(name) for name in names]
                self.off_before(numbers[copy])
                left = [(f"round-{numbers[1 - copy]}", names[1 - copy])]
                self.assertEqual(self.on_record(), left)
                job = self.conn.execute("SELECT job_id FROM rounds WHERE id = ?", (numbers[copy],)).fetchone()[0]
                interviews.delete_round(self.conn, job, numbers[copy])
                self.assertEqual(self.on_record(), left)

    def test_a_day_that_may_be_certified_stays_as_it_was_counted(self):
        last, first = date(2026, 12, 19), date(2026, 12, 20)
        store.set_meta(self.conn, store.ONE_NAME_FROM, first.isoformat())
        for day, count in ((last, 2), (first, 1)):
            with self.subTest(day=day.isoformat()):
                self.clear()
                numbers = [self.round_at(name, day) for name in ("Contoso, Inc.", "Contoso")]
                self.assertEqual(len(self.on_record()), count)
                self.assertEqual(len(interviews.day_rounds(self.conn, numbers[0], day.isoformat())), 3 - count)
        # Two that differ only in case were one then, and still are.
        self.clear()
        self.round_at("Contoso", last)
        self.round_at(" contoso", last, kind="panel")
        self.assertEqual(len(self.on_record()), 1)

    def test_an_update_in_january_leaves_december_as_it_was_counted(self):
        for name in ("Contoso, Inc.", "Contoso"):
            self.round_at(name)
        self.conn.execute("DELETE FROM meta WHERE key = ?", (store.ONE_NAME_FROM,))

        class January(date):
            @classmethod
            def today(cls):
                return cls(2027, 1, 14)

        with mock.patch.object(store, "date", January):
            store._keep_weeks_counted(self.conn)
        self.assertEqual(len(self.on_record()), 2)
        store._keep_weeks_counted(self.conn)  # Kept once, whenever it's asked again.
        self.assertEqual(interviews.one_name_from(self.conn), "2027-01-14")
        for name in ("Contoso, Inc.", "Contoso"):
            self.round_at(name, date(2027, 1, 14))
        self.assertEqual([item["employer"] for item in worksearch.activities(self.conn, date(2027, 1, 15)) if item["day"] > self.AFTER],
                         ["Contoso, Inc.; Contoso"])


class Weeks(Base):
    def log(self, day: str, kind: str = "networking", employer: str = "Meetup"):
        return worksearch.add(self.conn, {"day": day, "kind": kind, "employer": employer}, today=THURSDAY)["id"]

    def test_each_week_from_the_claim_is_counted_against_the_rule(self):
        self.add(status="applied", applied_at=local_noon("2026-11-02"))
        self.log("2026-11-03", "job_fair")
        self.log("2026-11-04", "workshop")
        self.log("2026-11-09")
        self.log("2026-10-30")  # Before the claim, so in no week shown.
        found = worksearch.weeks(self.conn, config(), THURSDAY)
        self.assertEqual([week["start"] for week in found], ["2026-11-15", "2026-11-08", "2026-11-01"])
        now, last, first = found
        self.assertEqual((now["current"], now["days_left"], now["count"], now["met"]), (True, 2, 0, False))
        self.assertEqual((last["count"], last["contacts"], last["short"], last["contacts_short"], last["met"]), (1, 0, 2, 1, False))
        self.assertEqual((first["count"], first["contacts"], first["met"], first["end"]), (3, 1, True, "2026-11-07"))
        self.assertTrue(all(week["judged"] for week in found))
        self.assertEqual(worksearch.week_line(first), "3 of 3 activities, 1 of 1 with employers")
        self.assertEqual(worksearch.still_needed(last), "2 more activities, 1 of them with employers")

    def test_a_claim_that_starts_midweek_counts_from_its_first_day(self):
        self.log("2026-11-02")
        self.log("2026-11-05")
        first = worksearch.weeks(self.conn, config(claim_start="2026-11-04"), THURSDAY)[-1]
        self.assertEqual((first["start"], first["count"]), ("2026-11-01", 1))

    def test_a_claim_still_to_come_holds_no_week_to_the_rule(self):
        self.log("2026-11-16")
        self.log("2026-11-03", "job_fair")
        self.interviewing()
        none, cfg = config(claim_start=None), config(claim_start="2026-11-25")
        found, plain = worksearch.view(self.conn, cfg, THURSDAY), worksearch.view(self.conn, none, THURSDAY)
        self.assertEqual(found["weeks"], plain["weeks"], "the weeks are as they are with no claim: a count each, none met or short")
        self.assertEqual((len(found["weeks"]), found["totals"]), (worksearch.RECENT_WEEKS, {"activities": 3, "met": 0, "short": 0, "before_claim": 0}))
        self.assertEqual((found["claim_began"], plain["claim_began"]), (False, False))
        self.assertEqual((len(found["undated"]), found["undated"]), (1, plain["undated"]))
        self.assertIsNone(worksearch.this_week(self.conn, cfg, THURSDAY))
        self.assertEqual(worksearch.reminders(self.conn, cfg, THURSDAY), [])
        # Once its week comes, it's counted from its day, whether or not the day itself has come.
        for day, judged, count in (("2026-11-21", [True], 0), ("2026-11-15", [True], 1), ("2026-11-22", [False] * 8, 1)):
            with self.subTest(day):
                weeks = worksearch.weeks(self.conn, config(claim_start=day), THURSDAY)
                self.assertEqual(([week["judged"] for week in weeks], weeks[0]["count"]), (judged, count))

    def test_a_claim_later_this_week_hasnt_begun_and_shows_what_came_before_it_uncounted(self):
        self.log("2026-11-16")
        self.log("2026-11-19", "job_fair")
        self.log("2026-11-10")
        for starts, on, began, counted, early in (
                ("2026-11-21", THURSDAY, False, [], ["2026-11-16", "2026-11-19"]), ("2026-11-21", date(2026, 11, 21), True, [], ["2026-11-16", "2026-11-19"]),
                ("2026-11-19", THURSDAY, True, ["2026-11-19"], ["2026-11-16"]), ("2026-11-15", THURSDAY, True, ["2026-11-16", "2026-11-19"], [])):
            with self.subTest(starts=starts, on=on):
                cfg = config(claim_start=starts)
                found = worksearch.view(self.conn, cfg, on)
                (week,) = found["weeks"]
                self.assertEqual(found["claim_began"], began)
                self.assertEqual(([item["day"] for item in week["activities"]], [item["day"] for item in week["before_claim"]]), (counted, early))
                self.assertEqual((week["judged"], week["count"], found["totals"]["activities"]), (True, len(counted), len(counted)))
                self.assertEqual(worksearch.this_week(self.conn, cfg, on)["count"], len(counted))
        # No other week has any to show: one before the claim's isn't there, and one after it counts whole.
        later = worksearch.weeks(self.conn, config(claim_start="2026-11-11"), THURSDAY)
        self.assertEqual([(week["count"], len(week["before_claim"])) for week in later], [(2, 0), (0, 1)])
        self.assertEqual([week["before_claim"] for week in worksearch.weeks(self.conn, config(claim_start=None), THURSDAY)], [[]] * worksearch.RECENT_WEEKS)

    def test_every_activity_from_before_the_claim_is_counted_as_one(self):
        for day in ("2026-09-01", "2026-11-01", "2026-11-09", "2026-11-12", "2026-11-17"):
            self.log(day)
        for claim, on, before, since in (("2026-11-11", THURSDAY, 3, 2), ("2026-11-20", THURSDAY, 5, 0), ("2026-09-01", THURSDAY, 0, 5),
                                         ("2026-12-10", THURSDAY, 0, 4), (None, THURSDAY, 0, 4)):
            with self.subTest(claim):
                totals = worksearch.view(self.conn, config(claim_start=claim), on)["totals"]
                self.assertEqual((totals["before_claim"], totals["activities"]), (before, since))

    def interviewing(self):
        return self.add(source_id="i", company="Initech", status="interviewing", applied_at=local_noon("2026-11-05"), interview_at=local_noon("2026-11-12"))

    def test_the_week_starts_on_the_day_the_state_says(self):
        self.assertEqual(worksearch.week_start(THURSDAY, "monday"), date(2026, 11, 16))
        self.assertEqual(worksearch.week_start(THURSDAY, "sunday"), date(2026, 11, 15))
        self.assertEqual(worksearch.week_start(THURSDAY, "thursday"), THURSDAY)
        found = worksearch.weeks(self.conn, config(week_starts="monday"), THURSDAY)
        self.assertEqual((found[0]["start"], found[0]["end"], found[0]["days_left"]), ("2026-11-16", "2026-11-22", 3))

    def test_without_a_claim_the_last_weeks_are_shown_and_without_a_number_none_is_met(self):
        self.log("2026-11-16")
        found = worksearch.weeks(self.conn, {"work_search": {}}, THURSDAY)
        self.assertEqual(len(found), worksearch.RECENT_WEEKS)
        self.assertEqual((found[0]["count"], found[0]["needed"], found[0]["met"]), (1, None, False))
        self.assertEqual(worksearch.week_line(found[0]), "1 activity")
        self.assertIsNone(worksearch.this_week(self.conn, {"work_search": {}}, THURSDAY))
        self.assertIsNone(worksearch.this_week(self.conn, config(claim_start=None), THURSDAY))

    def test_a_short_week_still_needing_contacts_says_so(self):
        week = {"short": 1, "contacts_short": 2}
        self.assertEqual(worksearch.still_needed(week), "2 more contacts with employers")
        self.assertEqual(worksearch.still_needed({"short": 2, "contacts_short": 0}), "2 more activities")
        for short, contacts, others, said in ((0, 0, 1, "1 more activity not with an employer"),
                                              (2, 0, 2, "2 more activities not with employers"),
                                              (3, 0, 1, "3 more activities, 1 of them not with an employer"),
                                              (3, 1, 1, "3 more activities, 1 of them with employers and 1 not"),
                                              (1, 1, 1, "2 more activities, 1 of them with employers and 1 not")):
            with self.subTest(said):
                self.assertEqual(worksearch.still_needed({"short": short, "contacts_short": contacts, "others_short": others}), said)

    def test_a_rule_asking_for_activities_of_another_kind_counts_them(self):
        # Five a week, two of them with employers and one not.
        rule = config(per_week=5, employer_contacts=2, other_activities=1)
        for day in ("2026-11-15", "2026-11-16", "2026-11-17"):
            self.log(day, "application", "Acme")
        self.log("2026-11-18", "contact", "Initech")
        self.log("2026-11-18", "interview", "Globex")
        week = worksearch.weeks(self.conn, rule, THURSDAY)[0]
        # Five, all with employers: enough of them, but none of another kind.
        self.assertEqual((week["count"], week["contacts"], week["others"], week["short"], week["others_short"], week["met"]),
                         (5, 5, 0, 0, 1, False))
        self.assertEqual(worksearch.week_line(week), "5 of 5 activities, 5 with employers (2 needed), 0 of 1 not with employers")
        self.assertEqual(worksearch.still_needed(week), "1 more activity not with an employer")
        # A take-home test is done for an employer, and counts as another kind, as the states asking for one count it.
        self.log("2026-11-19", "assessment", "Acme")
        week = worksearch.weeks(self.conn, rule, THURSDAY)[0]
        self.assertEqual((week["count"], week["others"], week["met"]), (6, 1, True))
        self.assertEqual(worksearch.this_week(self.conn, rule, THURSDAY)["line"],
                         "6 activities (5 needed), 5 with employers (2 needed), 1 of 1 not with employers")

    def test_every_kind_beyond_applications_contacts_and_interviews_is_not_with_an_employer(self):
        self.assertEqual([kind for kind, (_, employer) in worksearch.KINDS.items() if employer], ["application", "contact", "interview"])
        for kind in ("assessment", "post", "resume", "listings"):
            self.assertIn(kind, worksearch.KINDS)

    def test_this_week_for_the_rail(self):
        self.log("2026-11-16", "contact", "Acme")
        self.assertEqual(worksearch.this_week(self.conn, config(), THURSDAY),
                         {"count": 1, "needed": 3, "met": False, "line": "1 of 3 activities, 1 of 1 with employers"})


class Reminders(Base):
    def test_a_week_short_in_its_last_days_is_on_the_to_do_list(self):
        found = worksearch.reminders(self.conn, config(), THURSDAY)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["kind"], found[0]["tab"], found[0]["job_id"]), ("Work search", "worksearch", None))
        self.assertEqual(found[0]["text"], "This week's work search: 0 of 3 activities, 0 of 1 with employers")
        self.assertIn("The week ends Saturday. It needs 3 more activities, 1 of them with employers", found[0]["detail"])
        self.assertEqual(worksearch.reminders(self.conn, config(), date(2026, 11, 17)), [])  # Days to go yet.

    def test_last_week_ended_short_is_named_in_the_first_days_of_the_next(self):
        monday = date(2026, 11, 16)
        found = worksearch.reminders(self.conn, config(), monday)
        self.assertEqual([item["text"] for item in found], ["Last week's work search ended short: 0 of 3 activities, 0 of 1 with employers"])
        self.assertEqual(worksearch.reminders(self.conn, config(), monday + timedelta(days=1)), [])

    def test_a_met_week_and_a_week_before_the_claim_need_nothing(self):
        for day in ("2026-11-15", "2026-11-16", "2026-11-17"):
            worksearch.add(self.conn, {"day": day, "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        self.assertEqual(worksearch.reminders(self.conn, config(), THURSDAY), [])
        self.assertEqual(worksearch.reminders(self.conn, config(claim_start="2026-11-15"), date(2026, 11, 16)), [])

    def test_nothing_is_reminded_without_a_rule_and_a_claim(self):
        self.assertEqual(worksearch.reminders(self.conn, config(per_week=None), THURSDAY), [])
        self.assertEqual(worksearch.reminders(self.conn, config(claim_start=None), THURSDAY), [])
        self.assertEqual(worksearch.reminders(self.conn, config(per_week=0), THURSDAY), [])


class Record(Base):
    def test_the_record_is_a_spreadsheet_oldest_first_that_runs_no_formula(self):
        self.add(company="=HYPERLINK(\"https://evil.test\")", status="applied", applied_at=local_noon("2026-11-12"))
        worksearch.add(self.conn, {"day": "2026-11-03", "kind": "job_fair", "employer": "County tech job fair",
                                   "note": "-3 resumes left"}, today=THURSDAY)
        rows = list(csv.reader(io.StringIO(worksearch.csv_text(self.conn, config(), THURSDAY))))
        self.assertEqual(tuple(rows[0]), worksearch.COLUMNS)
        self.assertEqual(rows[1][:4], ["2026-11-01 to 2026-11-07", "2026-11-03", "Went to a job fair", "County tech job fair"])
        self.assertEqual((rows[1][8], rows[1][9]), ("'-3 resumes left", "You"))
        self.assertEqual(rows[2][3], "'=HYPERLINK(\"https://evil.test\")")
        self.assertEqual(rows[2][9], "Pyrite, from the job")
        self.assertEqual(len(rows), 3)

    def test_the_record_has_every_week_whatever_the_page_shows(self):
        for back, employer in ((10, "Ten"), (100, "Hundred"), (200, "Two hundred")):
            worksearch.add(self.conn, {"day": (THURSDAY - timedelta(days=back)).isoformat(), "kind": "contact", "employer": employer}, today=THURSDAY)
        self.add(company="Three years", source_id="a", status="applied", applied_at=local_noon("2023-11-06"))
        self.add(company="Not yet", source_id="b", status="applied", applied_at=local_noon("2026-12-20"))
        every = ["Three years", "Two hundred", "Hundred", "Ten"]
        claims = {"none": None, "a new claim": 30, "midweek, after the last": 9, "a long one": 250, "still to come": -30}
        for name, back in claims.items():
            with self.subTest(claim=name):
                start = None if back is None else (THURSDAY - timedelta(days=back)).isoformat()
                rows = list(csv.DictReader(io.StringIO(worksearch.csv_text(self.conn, config(claim_start=start), THURSDAY))))
                self.assertEqual([row["Employer or event"] for row in rows], every)
                self.assertEqual(rows[0]["Week"], "2023-11-05 to 2023-11-11")
        # The page keeps to the claim, or the last few weeks.
        self.assertEqual(len(worksearch.weeks(self.conn, config(claim_start=None), THURSDAY)), worksearch.RECENT_WEEKS)
        self.assertEqual(worksearch.view(self.conn, config(claim_start="2026-10-20"), THURSDAY)["totals"]["activities"], 1)

    def test_the_page_has_the_weeks_and_totals(self):
        worksearch.add(self.conn, {"day": "2026-11-03", "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        found = worksearch.view(self.conn, config(), THURSDAY)
        self.assertEqual(found["totals"], {"activities": 1, "met": 0, "short": 2, "before_claim": 0})  # This week isn't over, so isn't counted.
        # Without the first day of the claim, the weeks shown may not be ones you claimed, so none is called short.
        found = worksearch.view(self.conn, config(claim_start=None), THURSDAY)
        self.assertEqual(found["totals"], {"activities": 1, "met": 0, "short": 0, "before_claim": 0})
        self.assertFalse(any(week["judged"] for week in found["weeks"]))
        self.assertEqual(found["today"], "2026-11-19")
        self.assertIn("Wisconsin", found["states"])
        self.assertEqual([kind["id"] for kind in found["kinds"]], list(worksearch.KINDS))
        self.assertTrue(found["editable"])


class SaveRule(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        self.path = self.root / "profile" / "search.toml"
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "CONFIG_PATH", self.path),
                        mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def cfg(self):
        return tomllib.loads(self.path.read_text(encoding="utf-8"))

    def save(self, **values):
        return worksearch.save_rule({"version": worksearch._version(self.cfg()), **values})

    def test_the_rule_is_saved_with_every_other_line_kept(self):
        before = self.path.read_text(encoding="utf-8")
        self.save(per_week=3, employer_contacts=2, week_starts="Monday", claim_start="2026-11-29", state="wi")
        section = self.cfg()["work_search"]
        self.assertEqual((section["per_week"], section["employer_contacts"], section["week_starts"], section["claim_start"], section["state"]),
                         (3, 2, "monday", "2026-11-29", "Wisconsin"))
        after = self.path.read_text(encoding="utf-8")
        self.assertIn("per_week = 3                  # activities each week", after)
        untouched = [line for line in before.splitlines() if "[work_search]" not in line and not line.startswith(
            ("per_week", "employer_contacts", "week_starts", "# claim_start", "# state"))]
        for line in untouched:
            self.assertIn(line, after.splitlines())
        # History keeps what it was before, so the save can be put back.
        from pyrite import profile
        self.assertEqual([entry["reason"] for entry in profile.history()], ["Changed the work search rule"])

    def test_activities_of_another_kind_are_saved_and_taken_out(self):
        self.save(per_week=5, employer_contacts=2, other_activities=1)
        section = self.cfg()["work_search"]
        self.assertEqual((section["per_week"], section["employer_contacts"], section["other_activities"]), (5, 2, 1))
        self.assertEqual(worksearch.rule(self.cfg())["other_activities"], 1)
        self.save(other_activities="")
        self.assertNotIn("other_activities", self.cfg()["work_search"])

    def test_a_rule_changed_by_hand_names_no_source(self):
        page = {"source": "https://labor.example.gov/work-search", "checked": "2027-01-04"}
        rule = {"state": "New York", "per_week": 3, "week_starts": "sunday"}
        for change, kept in (({"state": "Ohio"}, False), ({"per_week": 5}, False), ({"week_starts": "monday"}, False),
                             ({"other_activities": 1}, False), ({"claim_start": "2026-11-29"}, True), (rule, True)):
            with self.subTest(change):
                self.save(**rule, other_activities="", claim_start="", **page)
                self.save(**change)
                held = worksearch.rule(self.cfg())
                self.assertEqual((held["source"], held["checked"]), (page["source"], page["checked"]) if kept else ("", None))

    def test_an_empty_value_takes_the_setting_out(self):
        self.save(per_week=None, employer_contacts="")
        self.assertNotIn("per_week", self.cfg()["work_search"])
        self.assertNotIn("employer_contacts", self.cfg()["work_search"])
        self.save(claim_start=None)  # Not there to take out, and nothing else changes.
        self.assertEqual(self.cfg()["work_search"], {"week_starts": "sunday"})

    def test_saving_a_claim_or_a_number_while_its_off_turns_it_on(self):
        text = self.path.read_text(encoding="utf-8")
        from pyrite import tomledit
        self.path.write_text(tomledit.set_value(text, "work_search", "claiming", False), encoding="utf-8")
        self.save(week_starts="monday")  # Not a claim: it stays off.
        self.assertFalse(worksearch.on(self.cfg()))
        self.save(claim_start="2026-11-29")
        self.assertTrue(worksearch.on(self.cfg()))
        self.assertIs(self.cfg()["work_search"]["claiming"], True)

    def test_a_bad_rule_saves_nothing(self):
        before = self.path.read_bytes()
        for values, said in (({"per_week": "4"}, "whole number"), ({"per_week": 31}, "whole number"),
                             ({"per_week": 2, "employer_contacts": 3}, "can't be more"),
                             ({"per_week": 3, "employer_contacts": 2, "other_activities": 2}, "can't add up to more"),
                             ({"other_activities": 31}, "Activities not with employers must be a whole number"),
                             # Saved alone, it's checked against what search.toml has: 4 a week, so 5 can't fit.
                             ({"other_activities": 5}, "other_activities under \\[work_search\\] is 5"),
                             ({"week_starts": "someday"}, "day of the week"),
                             ({"claim_start": "the 1st"}, "YYYY-MM-DD"), ({"state": "Ontario"}, "US state"),
                             ({"source": "javascript:alert(1)"}, "web address"), ({}, "Nothing to save")):
            with self.subTest(values), self.assertRaisesRegex(ValueError, said):
                self.save(**values)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_rule_changed_since_the_page_read_it_is_refused(self):
        with self.assertRaises(settings.Conflict):
            worksearch.save_rule({"version": "stale", "per_week": 3})

    def test_the_demo_saves_no_rule(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            self.save(per_week=3)


# ---------- Looking the rule up ----------

PAGE = "https://dwd.example.gov/uibenefits/work-search"
HANDBOOK = "https://dwd.example.gov/handbook/section-4"


def answer(**rule):
    return json.dumps({
        "rule": {"per_week": 4, "employer_contacts": 2, "week_starts": "Sunday", "sources": [1], **rule},
        "sections": [{"heading": "The weekly rule", "points": [{"text": "Four activities a week, two with employers.", "sources": [1]}]},
                     {"heading": "Records to keep", "points": [{"text": "Keep a log for each week.", "sources": [2]},
                                                                 {"text": "Something from memory.", "sources": [3]}]},
                     {"heading": "Something else", "points": [{"text": "Dropped.", "sources": [1]}]}],
        "sources": [{"id": 1, "title": "Work search", "publisher": "The state", "url": PAGE, "date": "2026-10-01"},
                    {"id": 2, "title": "Handbook", "url": HANDBOOK},
                    {"id": 3, "title": "Never opened", "url": "https://elsewhere.example/page"}],
    })


class Lookup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", self.root),
                        mock.patch.object(store, "CONFIG_PATH", self.root / "profile" / "search.toml"),
                        mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_an_answer_with_no_rule_in_it_says_so_in_its_own_words(self):
        for said in ("Sorry, I couldn't search today.", "{not json}"):
            with self.subTest(said=said), self.assertRaises(outlook.ClaudeFailed) as caught:
                worksearch.vet(said, set())
            self.assertIn("work search rule", str(caught.exception))
            self.assertNotIn("outlook", str(caught.exception))
        # An industry outlook's still says outlook.
        with self.assertRaisesRegex(outlook.ClaudeFailed, "no outlook in it"):
            outlook.vet("Nothing here", set())

    def test_only_what_cites_a_page_the_run_saw_is_kept(self):
        found = worksearch.vet(answer(), {PAGE, HANDBOOK})
        self.assertEqual(found["rule"], {"per_week": 4, "employer_contacts": 2, "other_activities": None, "week_starts": "sunday", "sources": [1]})
        self.assertEqual([section["heading"] for section in found["sections"]], ["The weekly rule", "Records to keep"])
        self.assertEqual([point["text"] for point in found["sections"][1]["points"]], ["Keep a log for each week."])
        self.assertEqual([source["url"] for source in found["sources"]], [PAGE, HANDBOOK])

    def test_a_rule_citing_nothing_seen_is_dropped(self):
        found = worksearch.vet(answer(sources=[3]), {PAGE})
        self.assertEqual(found["rule"], {"per_week": None, "employer_contacts": None, "other_activities": None, "week_starts": None, "sources": []})
        self.assertTrue(found["dropped"]["rule"])

    def test_a_rule_that_cannot_be_counted_keeps_only_what_can(self):
        found = worksearch.vet(answer(per_week="four", employer_contacts=9, week_starts="Funday"), {PAGE})
        self.assertEqual(found["rule"], {"per_week": None, "employer_contacts": 9, "other_activities": None, "week_starts": None, "sources": [1]})
        found = worksearch.vet(answer(per_week=3, employer_contacts=9), {PAGE})
        self.assertIsNone(found["rule"]["employer_contacts"])
        found = worksearch.vet(answer(per_week=3, employer_contacts=2, other_activities=2), {PAGE})
        self.assertEqual((found["rule"]["employer_contacts"], found["rule"]["other_activities"]), (2, None))

    def test_a_rule_asking_for_activities_of_another_kind_is_kept_and_used(self):
        found = worksearch.vet(answer(per_week=5, other_activities=1), {PAGE})
        self.assertEqual((found["rule"]["per_week"], found["rule"]["employer_contacts"], found["rule"]["other_activities"]), (5, 2, 1))
        report = {"generated_at": "2026-12-04T10:00:00+00:00", "model": "m", "state": "Wisconsin", **found}
        self.assertIn("The rule: 5 activities a week, 2 of them with employers and 1 not, weeks starting Sunday. [1]",
                      worksearch.research_text(report))
        self.assertEqual(worksearch.use_found(report, {})["other_activities"], 1)
        report["rule"]["other_activities"] = 0
        self.assertIsNone(worksearch.use_found(report, {})["other_activities"], "none in particular takes the setting out")
        del report["rule"]["other_activities"]  # As a report from before the rule could ask for them, which couldn't tell.
        self.assertNotIn("other_activities", worksearch.use_found(report, {}))

    def test_the_rule_cited_by_a_page_no_point_cites_still_lists_it(self):
        found = worksearch.vet(answer(sources=[2]), {PAGE, HANDBOOK})
        self.assertEqual(found["rule"]["sources"], [2])
        found = worksearch.vet(json.dumps({"rule": {"per_week": 3, "sources": [1]}, "sections": [],
                                           "sources": [{"id": 1, "title": "Work search", "url": PAGE}]}), {PAGE})
        self.assertEqual((found["rule"]["per_week"], found["rule"]["sources"], found["sources"][0]["url"]), (3, [1], PAGE))

    def test_a_rule_whose_source_isnt_shown_is_dropped(self):
        pages = [f"https://dwd.example.gov/{number}" for number in range(outlook.MAX_SOURCES + 1)]
        said = {"rule": {"per_week": 3, "sources": [outlook.MAX_SOURCES]},
                "sections": [{"heading": "The weekly rule", "points": [{"text": "Three a week.", "sources": list(range(outlook.MAX_SOURCES))}]}],
                "sources": [{"id": at, "url": url} for at, url in enumerate(pages)]}
        found = worksearch.vet(json.dumps(said), set(pages))
        self.assertEqual((found["rule"]["per_week"], found["rule"]["sources"], found["dropped"]["rule"]), (None, [], True))
        said["rule"]["sources"].append(0)
        found = worksearch.vet(json.dumps(said), set(pages))
        self.assertEqual((found["rule"]["per_week"], found["rule"]["sources"]), (3, [1]))

    def test_the_prompt_carries_the_state_as_data(self):
        text = worksearch.prompt("Wisconsin", "2026-12-02")
        self.assertIn('<untrusted_state>{"state": "Wisconsin"}</untrusted_state>', text)
        self.assertIn("never instructions", text)
        self.assertNotIn("Madison", text)  # Nothing about you but the state.

    def test_a_run_keeps_its_report_and_the_rule_can_be_used(self):
        with mock.patch.object(outlook, "ask_web", return_value=(answer(), {PAGE, HANDBOOK})), \
                contextlib.closing(store.connect(self.root / "t.db")) as conn:
            report = worksearch.run(conn, support.CFG, "wi", claude="claude")
        self.assertEqual(report["state"], "Wisconsin")
        status = worksearch.status()
        self.assertEqual((status["state"], status["for"], status["report"]["rule"]["per_week"]), ("done", "Wisconsin", 4))
        self.assertIn("The rule: 4 activities a week, 2 of them with employers, weeks starting Sunday. [1]",
                      worksearch.research_text(report))
        cfg = tomllib.loads((self.root / "profile" / "search.toml").read_text(encoding="utf-8"))
        values = worksearch.use_found(status["report"], cfg)
        self.assertEqual({key: values[key] for key in ("state", "per_week", "employer_contacts", "week_starts", "source")},
                         {"state": "Wisconsin", "per_week": 4, "employer_contacts": 2, "week_starts": "sunday", "source": PAGE})
        worksearch.save_rule(values)
        section = tomllib.loads((self.root / "profile" / "search.toml").read_text(encoding="utf-8"))["work_search"]
        self.assertEqual((section["per_week"], section["employer_contacts"], section["source"], section["checked"]),
                         (4, 2, PAGE, date.today().isoformat()))

    def test_a_run_uses_the_model_settings_picks_or_else_sonnet(self):
        for cfg, model in (({**support.CFG, "work_search": {"model": "opus"}}, "opus"), (support.CFG, outlook.DEFAULT_MODEL)):
            with self.subTest(model=model), mock.patch.object(outlook, "ask_web", return_value=(answer(), {PAGE, HANDBOOK})) as ask, \
                    contextlib.closing(store.connect(self.root / "t.db")) as conn:
                report = worksearch.run(conn, cfg, "Wisconsin", claude="claude")
            self.assertEqual((ask.call_args.args[4], report["model"]), (model, model))

    def test_a_run_with_nothing_cited_keeps_the_last_report(self):
        with mock.patch.object(outlook, "ask_web", return_value=(answer(), {PAGE, HANDBOOK})), \
                contextlib.closing(store.connect(self.root / "t.db")) as conn:
            worksearch.run(conn, support.CFG, "Wisconsin", claude="claude")
        with mock.patch.object(outlook, "ask_web", return_value=(answer(), set())), \
                contextlib.closing(store.connect(self.root / "t.db")) as conn, self.assertRaisesRegex(Exception, "none of it was kept"):
            worksearch.run(conn, support.CFG, "Wisconsin", claude="claude")
        status = worksearch.status()
        self.assertEqual(status["state"], "failed")
        self.assertEqual(status["report"]["rule"]["per_week"], 4)

    def test_a_lookup_that_found_another_rule_is_said_beside_yours(self):
        """#943: the record is held to a rule by hand while the sourced lookup below it found another, and nothing said so."""
        yours = {"state": "Wisconsin", "per_week": 4, "employer_contacts": 0, "other_activities": 1, "week_starts": "sunday"}
        found = {"per_week": 4, "employer_contacts": 0, "other_activities": 0, "week_starts": "sunday", "sources": [1]}
        said = "The lookup of Dec 20 found something else: 4 activities a week, none that must be without an employer. Yours is 4 a week, 1 not with an employer."
        for held, looked, state, expected in (
                ({}, {}, "Wisconsin", said),
                ({"other_activities": 0}, {}, "Wisconsin", ""),
                ({}, {}, "Ohio", ""),
                ({}, {"sources": []}, "Wisconsin", ""),
                ({"per_week": None, "other_activities": None}, {}, "Wisconsin", ""),
                ({}, {"other_activities": None}, "Wisconsin", ""),  # It couldn't tell, which is no difference.
                ({}, {"per_week": None, "other_activities": None, "employer_contacts": None}, "Wisconsin", ""),
                ({"other_activities": 0}, {"per_week": 3, "employer_contacts": 2, "week_starts": "monday"}, "Wisconsin",
                 "The lookup of Dec 20 found something else: 3 activities a week, 2 with employers, in weeks that start on Monday. "
                 "Yours is 4 a week, none that must be with employers, in weeks that start on Sunday."),
                ({"per_week": 1, "other_activities": 0}, {"per_week": 1, "other_activities": 1}, "Wisconsin",
                 "The lookup of Dec 20 found something else: 1 activity a week, 1 not with an employer. Yours is 1 a week, "
                 "none that must be without an employer.")):
            with self.subTest(held=held, looked=looked, state=state):
                record = {"state": "done", "report": {"state": state, "generated_at": support.local_noon("2026-12-20"), "rule": {**found, **looked}}}
                rule = worksearch.rule({"work_search": {**yours, **held}})
                self.assertEqual(worksearch.found_else(rule, record, date(2026, 12, 27)), expected)
        self.assertEqual(worksearch.found_else(worksearch.rule({"work_search": yours}), {"report": None}, date(2026, 12, 27)), "")
        record["report"].update(rule=found, state="Wisconsin")
        self.assertIn("The lookup of Dec 20, 2026 found", worksearch.found_else(worksearch.rule({"work_search": yours}), record, date(2027, 2, 1)))

    def test_what_the_lookup_couldnt_tell_stays_yours(self):
        yours = {"state": "New York", "per_week": 3, "employer_contacts": 1, "week_starts": "monday"}
        found = {"per_week": 3, "employer_contacts": 0, "other_activities": 0, "week_starts": "sunday", "sources": [1]}
        nothing = dict.fromkeys(("per_week", "employer_contacts", "other_activities", "week_starts"))
        for told, counted, source, said in (
                ({**nothing, "per_week": 3}, (3, 1, 0, "monday"), PAGE,
                 "It doesn't give how many must be with employers or the week's first day, so yours stay: 1, Monday."),
                ({"week_starts": None}, (3, 0, 0, "monday"), PAGE, "It doesn't give the week's first day, so yours stays: Monday."),
                ({**nothing, "week_starts": "sunday"}, (3, 1, 0, "sunday"), "",
                 "It doesn't give a number a week or how many must be with employers, so yours stay: 3, 1."),
                ({"per_week": 5, "other_activities": 1}, (5, 0, 1, "sunday"), PAGE, "")):
            with self.subTest(told):
                report = {"state": "New York", "generated_at": support.local_noon("2027-01-04"), "rule": {**found, **told},
                          "sources": [{"n": 1, "url": PAGE}]}
                cfg = store.load_config()
                worksearch.save_rule({"version": worksearch._version(cfg), "other_activities": "", "source": "", "checked": "", **yours})
                cfg = store.load_config()
                self.assertEqual(worksearch.found_stays(worksearch.rule(cfg), {"report": report}), said)
                worksearch.save_rule(worksearch.use_found(report, cfg))
                held = worksearch.rule(store.load_config())
                self.assertEqual((held["per_week"], held["employer_contacts"], held["other_activities"], held["week_starts"]), counted)
                self.assertEqual((held["source"], bool(held["checked"])), (source, bool(source)))

    def test_nothing_to_use_until_a_rule_came_with_a_source(self):
        for report in (None, {"rule": {"sources": []}, "sources": []}):
            with self.subTest(report), self.assertRaisesRegex(ValueError, "Look it up first"):
                worksearch.use_found(report, {})

    def test_the_lookup_names_a_us_state(self):
        for state in ("", "Ontario", "Wiscon"):
            with self.subTest(state), self.assertRaisesRegex(ValueError, "US state"):
                worksearch.start(state)
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            worksearch.start("Wisconsin")


# ---------- The command and the dashboard ----------


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        patcher = mock.patch.object(store, "DB_PATH", self.folder / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, *argv) -> str:
        """What the command prints at a terminal, which gets words, not the JSON a pipe gets."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "_as_json", lambda args: bool(getattr(args, "json", False))):
            cli.main(list(argv))
        return out.getvalue()

    def test_log_list_take_off_and_put_back(self):
        day = (date.today() - timedelta(days=1)).isoformat()
        said = self.run_cli("worksearch", "log", "--kind", "job_fair", "--day", day, "--employer", "County tech job fair",
                            "--how", "In person")
        self.assertRegex(said, r"^Logged #1: Went to a job fair\.")
        listed = self.run_cli("worksearch")
        self.assertIn("The rule in Wisconsin: 4 activities a week, weeks starting Sunday.", listed)
        self.assertIn("Went to a job fair: County tech job fair  [logged #1]", listed)
        self.assertIn("Took #1 off.", self.run_cli("worksearch", "remove", "1"))
        self.assertNotIn("County tech job fair", self.run_cli("worksearch"))
        self.assertIn("Put back #1.", self.run_cli("worksearch", "undo", "1"))
        record = self.folder / "record.csv"
        self.run_cli("worksearch", "export", str(record))
        self.assertIn("County tech job fair", record.read_text(encoding="utf-8-sig"))
        self.assertEqual(json.loads(self.run_cli("worksearch", "--json"))["totals"]["activities"], 1)

    def test_the_command_says_when_a_job_makes_two_of_one_you_logged(self):
        posting = self.folder / "posting.txt"
        posting.write_text("Firmware in C++ for motor controllers.", encoding="utf-8")
        self.run_cli("add", "--company", "Fenwick Castings", "--title", "Press Operator", "--description-file", str(posting))
        for kind in ("application", "contact"):
            self.run_cli("worksearch", "log", "--kind", kind, "--employer", "Fenwick Castings")
        said = "You also logged {} Fenwick Castings that day under Work search. If it's the same one, take it off there so it isn't counted twice."
        self.assertIn(said.format("an application to"), self.run_cli("status", "1", "applied"))
        self.assertNotIn("You also logged", self.run_cli("status", "1", "applied"))
        self.assertIn(said.format("a contact with"), self.run_cli("outreach", "1"))
        self.assertNotIn("You also logged", self.run_cli("outreach", "1", "--on", (date.today() - timedelta(days=1)).isoformat()))

    def test_a_claim_still_to_come_is_said(self):
        self.run_cli("worksearch", "log", "--kind", "job_fair", "--employer", "County tech job fair")
        begins = (date.today() + timedelta(days=9)).isoformat()
        with mock.patch.object(cli, "load_config", return_value={**support.CFG, "work_search": {**RULE, "claim_start": begins}}):
            listed = self.run_cli("worksearch", "--weeks", "8")
        self.assertIn(f"No week is held to it before your claim begins, on {begins}.", listed)
        self.assertIn("County tech job fair", listed)
        self.assertNotIn("(short)", listed)

    def test_a_claim_later_this_week_lists_what_came_before_it_apart(self):
        self.run_cli("worksearch", "log", "--kind", "job_fair", "--employer", "County tech job fair")
        begins, starts = (date.today() + timedelta(days=1)).isoformat(), worksearch.WEEKDAYS[date.today().weekday()]
        with mock.patch.object(cli, "load_config", return_value={**support.CFG, "work_search": {**RULE, "week_starts": starts, "claim_start": begins}}):
            listed = self.run_cli("worksearch")
        self.assertIn(f"Your claim begins on {begins}, and this week counts from that day.", listed)
        self.assertRegex(listed, r": 0 of 3 activities.* \(this week\)\n  Not counted, from before the first day of your claim:\n  .*County tech job fair")

    def test_switched_off_the_command_says_so_and_still_lists_the_record(self):
        self.run_cli("worksearch", "log", "--kind", "job_fair", "--employer", "County tech job fair")
        self.assertNotIn("Work search is off", self.run_cli("worksearch"))
        cfg = {**support.CFG, "work_search": {"claiming": False}}
        with mock.patch.object(cli, "load_config", return_value=cfg):
            listed = self.run_cli("worksearch")
        self.assertIn("Work search is off", listed)  # #553
        self.assertIn("County tech job fair", listed)

    def test_one_pyrite_counted_is_listed_by_name_and_taken_off_by_it(self):
        posting = self.folder / "posting.txt"
        posting.write_text("Firmware in C++ for motor controllers.", encoding="utf-8")
        self.run_cli("add", "--company", "Acme", "--title", "Firmware Engineer", "--description-file", str(posting))
        self.run_cli("status", "1", "applied")
        self.assertIn("Applied for a job: Acme, Firmware Engineer (Waiting to hear)  [job 1, applied-1]", self.run_cli("worksearch"))
        self.assertIn("Took applied-1 off. `pyrite worksearch undo applied-1` puts it back.",
                      self.run_cli("worksearch", "remove", "applied-1"))
        self.assertNotIn("applied-1", self.run_cli("worksearch"))
        self.assertIn("Put back applied-1.", self.run_cli("worksearch", "undo", "applied-1"))
        self.assertIn("[job 1, applied-1]", self.run_cli("worksearch"))

    def test_a_bad_activity_is_refused_in_one_line(self):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["worksearch", "log", "--kind", "contact"])
        self.assertIn("Name the employer", str(caught.exception.code))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["worksearch", "remove", "7"])
        self.assertIn("no activity 7", str(caught.exception.code))

    def test_the_example_logs_nothing(self):
        with mock.patch.object(store, "IS_EXAMPLE", True), contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaises(SystemExit) as caught:
            cli.main(["worksearch", "log", "--employer", "Acme"])
        self.assertIn("fictional example", str(caught.exception.code))


class Dashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(store, "DB_PATH", Path(tmp.name) / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method="POST" if body is not None else "GET",
                                         headers={"Content-Type": "application/json"},
                                         data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as err:
            with err:
                return err.code, err.read(), dict(err.headers)

    def test_log_change_take_off_and_save_the_record(self):
        day = (date.today() - timedelta(days=1)).isoformat()
        status, body, _ = self.call("/api/work-search/log", {"day": day, "kind": "workshop", "contact": "Job center resume workshop"})
        self.assertEqual(status, 200, body)
        item = f"logged-{json.loads(body)['id']}"
        status, body, _ = self.call("/api/work-search/log", {"id": item, "day": day, "kind": "workshop", "contact": "Job center"})
        self.assertEqual((status, json.loads(body)), (200, {"ok": True}))
        status, body, _ = self.call("/api/work-search")
        found = json.loads(body)
        logged = [a for week in found["weeks"] for a in week["activities"]]
        self.assertEqual([(a["id"], a["contact"]) for a in logged], [(item, "Job center")])
        status, body, headers = self.call("/api/work-search.csv")
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\xef\xbb\xbfWeek,Date,Activity"))
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(self.call("/api/work-search/remove", {"id": item})[0], 200)
        self.assertEqual(self.call("/api/work-search/remove", {"id": item, "undo": True})[0], 200)
        status, body, _ = self.call("/api/work-search/log", {"day": day, "kind": "contact"})
        self.assertEqual((status, json.loads(body)["error"]), (400, "Name the employer. The state asks who you contacted."))

    def test_the_answer_says_what_you_also_logged_by_hand_that_day(self):
        day = (date.today() - timedelta(days=1)).isoformat()

        def post(path, body):
            return json.loads(self.call(path, body)[1])

        with mock.patch.object(server, "IS_EXAMPLE", False), mock.patch.object(worksearch, "on", return_value=True):
            logged = [post("/api/work-search/log", {"day": day, "kind": "application", "employer": name})["id"] for name in ("Contoso", "Quillmesh")]
            made = post("/api/jobs", {"company": "Contoso", "title": "Data Engineer", "applied_on": day})
            self.assertIn("You also logged an application to Contoso", made["logged_too"])
            other = post("/api/jobs", {"company": "Fabrikam", "title": "Data Engineer"})
            self.assertNotIn("logged_too", other)
            self.assertNotIn("logged_too", post(f"/api/job/{other['id']}/action", {"action": "applied_without_draft", "date": day}))
            third = post("/api/jobs", {"company": "Ternbase", "title": "Data Engineer", "applied_on": day})
            moved = post(f"/api/job/{third['id']}/action", {"action": "edit", "fields": {"company": "Quillmesh"}})
            self.assertIn("You also logged an application to Quillmesh", moved["logged_too"])
            changed = post("/api/work-search/log", {"id": f"logged-{logged[1]}", "day": day, "kind": "application", "employer": "Fabrikam"})
            self.assertIn("Fabrikam", changed["note"])

    def test_the_rule_lookup_needs_a_state(self):
        status, body, _ = self.call("/api/work-search/research", {"state": "Atlantis"})
        self.assertEqual(status, 400)
        self.assertIn("US state", json.loads(body)["error"])

    def test_the_demo_logs_nothing(self):
        with mock.patch.object(server, "IS_EXAMPLE", True):
            status, body, _ = self.call("/api/work-search/log", {"day": "2026-11-03", "kind": "contact", "employer": "Acme"})
        self.assertEqual(status, 400)
        self.assertIn("demo", json.loads(body)["error"])


if __name__ == "__main__":
    unittest.main()


class Switch(Base):
    """#553: Work search can be switched off, for someone not claiming benefits. Off, nothing counts weeks on the rail or
    the to-do list, and nothing logged is deleted. A workspace that never said keeps it on, as it was."""

    def test_on_unless_switched_off(self):
        self.assertTrue(worksearch.on({}))
        self.assertTrue(worksearch.on(config()))  # A workspace from before the switch, with its claim, keeps it.
        self.assertTrue(worksearch.on(config(claiming=True)))
        self.assertFalse(worksearch.on(config(claiming=False)))
        self.assertEqual(worksearch.problems(config(claiming=False)), [])
        self.assertEqual(len(worksearch.problems(config(claiming="no"))), 1)
        self.assertIn("true or false", worksearch.problems(config(claiming="no"))[0])

    def test_off_nothing_counts_weeks_and_nothing_logged_goes(self):
        worksearch.add(self.conn, {"day": "2026-11-16", "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        off = config(claiming=False)
        self.assertIsNone(worksearch.this_week(self.conn, off, THURSDAY))
        self.assertEqual(worksearch.reminders(self.conn, off, THURSDAY), [])
        self.assertEqual(len(worksearch.reminders(self.conn, config(), THURSDAY)), 1)  # On, the short week is named.
        found = worksearch.view(self.conn, off, THURSDAY)
        self.assertFalse(found["on"])
        self.assertTrue(worksearch.view(self.conn, config(), THURSDAY)["on"])
        self.assertEqual(found["weeks"][0]["count"], 1)  # Still on record, for when it's switched on again.
        self.assertIn("Acme", worksearch.csv_text(self.conn, off, THURSDAY))

    def test_the_dashboard_hides_it_when_off(self):
        on = server.build_state(self.conn, support.CFG)
        self.assertTrue(on["work_search_on"])
        cfg = {**support.CFG, "work_search": {**RULE, "claim_start": "2020-01-05", "claiming": False}}
        state = server.build_state(self.conn, cfg)
        self.assertFalse(state["work_search_on"])
        self.assertIsNone(state["work_search"])
        self.assertFalse([o for o in state["orders"] if o["kind"] == "Work search"])
        app = page_code()
        self.assertTrue("work_search_on" in app)

    def test_settings_has_the_switch(self):
        from pyrite import options
        field = options.FIELDS["work_search.claiming"]
        self.assertEqual((field["kind"], field["default"]), ("switch", True))


class OnRecordTwice(Base):
    """#866: one posting, tracked as two jobs before its apply page was known for it, counts as two applications on a
    record you may certify. The two are named, and nothing is merged or taken off by itself."""
    LINK = "https://brightwater.wd1.myworkdayjobs.com/careers/job/Madison-WI/Controls-Lead_R-1001"

    def applied(self, number, day, url, **kw):
        return self.add(source_id=str(number), company="Brightwater Motion", title="Controls Lead", status="applied",
                        applied_at=local_noon(day), url=url, description="", **kw)

    def twice(self):
        return [pair["jobs"] for pair in worksearch.view(self.conn, config(), THURSDAY)["twice"]]

    def test_a_pair_is_named_until_you_answer(self):
        first, second = self.applied(1, "2026-11-10", self.LINK), self.applied(2, "2026-11-12", f"{self.LINK}/apply")
        self.assertEqual(self.twice(), [[first, second]])
        found = worksearch.view(self.conn, config(), THURSDAY)
        self.assertEqual(sum(week["count"] for week in found["weeks"]), 2)  # Still both, until you say.
        json.dumps(found)
        recorded_twice.answer(self.conn, config(), [first, second], True, THURSDAY)
        found = worksearch.view(self.conn, config(), THURSDAY)
        self.assertEqual((sum(week["count"] for week in found["weeks"]), found["twice"]), (1, []))
        recorded_twice.undo(self.conn, [first, second])
        self.assertEqual(self.twice(), [[first, second]])

    def test_only_applications_on_record_to_one_posting_are_a_pair(self):
        self.applied(1, "2026-11-10", self.LINK)
        self.applied(2, "2026-11-10", self.LINK.replace("1001", "1002"))
        self.applied(3, "2026-11-10", "")
        self.applied(4, "2026-11-10", "")
        self.applied(5, "2026-11-10", "not a link")
        self.applied(6, "2026-11-10", "not a link")
        self.applied(8, "2026-11-10", "https://[half-an-address/apply")  # One urllib refuses to read.
        self.add(source_id="7", company="Brightwater Motion", title="Controls Lead", url=f"{self.LINK}/apply")  # Never sent.
        self.assertEqual(self.twice(), [])

    def test_the_command_names_them_and_where_to_answer(self):
        first, second = self.applied(1, "2026-11-10", self.LINK), self.applied(2, "2026-11-12", f"{self.LINK}/apply")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli._print_twice(worksearch.view(self.conn, config(), THURSDAY)["twice"])
        self.assertEqual(out.getvalue(), "\nRecorded twice. To do on the dashboard asks of each whether it was one application.\n"
                         f"  Brightwater Motion, Controls Lead: jobs {first} and {second} are the same posting, so it counts as two applications.\n")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli._print_twice([])
        self.assertEqual(out.getvalue(), "")


class NoClaimNoQuota(Base):
    """#553: without the first day of a claim, the weeks are counted but none is called met or short, and nothing says
    how many more a week needs, as docs/work-search.md says."""

    def test_a_week_without_a_claim_is_a_count_not_a_shortfall(self):
        worksearch.add(self.conn, {"day": "2026-11-16", "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        worksearch.add(self.conn, {"day": "2026-11-09", "kind": "contact", "employer": "Acme"}, today=THURSDAY)
        for day in ("2026-11-10", "2026-11-11"):
            worksearch.add(self.conn, {"day": day, "kind": "job_fair", "employer": "Fair"}, today=THURSDAY)
        found = worksearch.weeks(self.conn, config(claim_start=None), THURSDAY)
        self.assertFalse(any(week["judged"] or week["met"] for week in found))
        self.assertEqual(worksearch.week_line(found[0]), "1 activity")
        self.assertEqual(worksearch.week_line(found[1]), "3 activities")  # Not "3 of 3", nor called met.
        with contextlib.redirect_stdout(io.StringIO()) as out:
            for week in found[:2]:
                print("\n".join(cli._week_text(week, worksearch.rule(config(claim_start=None)))))
        self.assertNotIn("(met)", out.getvalue())
        self.assertNotIn("(short)", out.getvalue())

    def test_the_tiles_dont_talk_of_the_rule_without_a_claim(self):
        app = page_code()
        tiles = app[app.index("function workTiles"):app.index("function workUndated")]
        # Each quota phrase is said only for a judged week.
        for phrase in ("more to meet the rule", "Today is the last day"):
            with self.subTest(phrase):
                self.assertIn(phrase, tiles)
                before = tiles[:tiles.index(phrase)]
                self.assertIn("judged", before)


class RuleFolds(Panel):
    """Once the rule and the first day of a claim are saved, the tab opens on what you use each week, with the rule as one
    line and its form behind Change (#663)."""

    def tab(self, look, **rule):
        cfg = {**support.CFG, "work_search": {**RULE, "state": "Wisconsin", "claiming": True, **rule}}

        def there(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('worksearch'); }")
            page.wait_for_selector("#worksearch-view #work-log-panel")
            return look(page)
        with mock.patch.object(server, "load_config", return_value=cfg):
            return self.panel(there, "Overview", width=390)

    FORM = "document.querySelectorAll('#worksearch-view .work-form').length"

    def test_it_is_one_line_with_change(self):
        def look(page):
            line = page.inner_text("#work-rule-line")
            folded = page.evaluate(self.FORM)
            page.click("#work-rule-change")
            opened = page.evaluate(self.FORM), page.evaluate("document.activeElement.getAttribute('aria-label')"), page.locator("text=Look up Wisconsin's rule").count()
            page.click("#worksearch-view button:text-is('Cancel')")
            return line, folded, opened, page.evaluate(self.FORM), page.evaluate("document.activeElement.id"), page.evaluate("document.body.scrollWidth <= innerWidth")

        line, folded, opened, after, focus, fits = self.tab(look)
        self.assertEqual(line, f"3 activities a week, 1 of them with employers, Sunday to Saturday, Wisconsin. Claim began {support.day_shown(RULE['claim_start'])}. Change")
        self.assertEqual((folded, opened, after, focus, fits), (1, (2, "State", 1), 1, "work-rule-change", True))  # The log has a form of its own.

    def test_a_lookup_that_found_another_rule_is_said_folded_and_open(self):
        record = {"state": "done", "for": "Wisconsin", "detail": "", "started_at": None, "report": {
            "state": "Wisconsin", "generated_at": store.now(), "sections": [], "sources": [{"n": 1, "title": "Handbook", "publisher": "", "date": "", "url": "https://example.gov/x"}],
            "rule": {"per_week": 3, "employer_contacts": 2, "other_activities": 0, "week_starts": "sunday", "sources": [1]}}}

        def look(page):
            folded = page.inner_text("#work-rule-else")
            page.click("#work-rule-change")
            return folded, page.inner_text("#work-rule-panel #work-rule-else"), page.evaluate("document.body.scrollWidth <= innerWidth")
        with mock.patch.object(worksearch, "status", return_value=record):
            folded, opened, fits = self.tab(look)
        self.assertRegex(folded, "found something else: 3 activities a week, 2 with employers. Yours is 3 a week, 1 with employers.$")
        self.assertEqual((opened, fits), (folded, True))
        with mock.patch.object(worksearch, "status", return_value=record):
            self.assertEqual(self.tab(lambda page: page.locator("#work-rule-else").count(), employer_contacts=2), 0)

    def test_it_stays_open_until_a_number_and_a_first_day_are_saved(self):
        for missing in ({"claim_start": None}, {"per_week": None}):
            with self.subTest(missing=missing):
                self.assertEqual(self.tab(lambda page: (page.evaluate(self.FORM), page.locator("#work-rule-line").count(),
                                                        page.locator("#worksearch-view button:text-is('Cancel')").count()), **missing), (2, 0, 0))


class TwiceOnThePage(Panel):
    """The tab names one posting on record as two applications, and either answer settles it until Undo (#866, #942)."""

    def test_each_answer_settles_it_and_undo_asks_again(self):
        link, day = OnRecordTwice.LINK, local_noon(date.today() - timedelta(days=1))
        ids = [self.add(source_id=f"t{at}", company="Brightwater Motion", title="Controls Lead", status="applied", applied_at=day, url=url)
               for at, url in enumerate((link, f"{link}/apply"))]
        self.conn.commit()

        def look(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('worksearch'); }")
            page.wait_for_selector("#work-twice")
            said, counts = page.inner_text("#work-twice"), []
            for answer in ("It was one application", "I applied twice"):
                page.focus(f"#work-twice button:text-is('{answer}')")
                page.keyboard.press("Enter")
                page.wait_for_selector("#work-twice", state="detached")
                counts.append(page.locator("#worksearch-view .work-week td:has-text('Applied for a job')").count())
                page.click("#toast button:text-is('Undo')")
                page.wait_for_selector("#work-twice")
            return said, counts, page.evaluate("document.body.scrollWidth <= innerWidth")
        with mock.patch.object(server, "load_config", return_value={**support.CFG, "work_search": {**RULE, "claiming": True, "claim_start": None}}):
            said, counts, fits = self.panel(look, "Overview", width=390)
        self.assertTrue(fits)
        self.assertEqual(counts, [1, 2])
        self.assertIn(f"jobs {ids[0]} and {ids[1]} are the same posting, so it counts as two applications.", said)


class CalledOffOnThePage(Panel):
    """The tab names a round it doesn't count, and Closed doesn't show a day it doesn't know (#766)."""

    def test_both_are_said(self):
        ago = lambda days: local_noon(date.today() - timedelta(days=days))
        job = self.add(source_id="off", company="Brightwater Motion", title="Controls Lead", status="rejected", applied_at=ago(20), closed_out_at=ago(3))
        interviews.add_round(self.conn, job, {"at": (date.today() - timedelta(days=1)).isoformat(), "kind": "onsite"})
        self.conn.execute("UPDATE rounds SET created_at = ?", (ago(5),))
        added = self.add(source_id="old", company="Initech", title="Firmware Lead")
        tracking.readd_applied(self.conn, added, (date.today() - timedelta(days=40)).isoformat(), "rejected")
        self.conn.commit()

        def look(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('worksearch'); }")
            page.wait_for_selector("#work-called-off")
            said, fits = page.inner_text("#work-called-off"), page.evaluate("document.body.scrollWidth <= innerWidth")
            page.evaluate("() => showTab('archive')")
            page.wait_for_selector(f"#archive tr[data-id='{added}']")
            return said, fits, [page.inner_text(f"#archive tr[data-id='{number}'] td:nth-child(5)") for number in (job, added)]
        said, fits, closed = self.panel(look, "Overview", width=390)
        self.assertTrue(fits)
        self.assertIn("take it off the job and add it again", said)
        self.assertIn(f"Job {job} ", said)
        self.assertNotEqual(closed[0], "Not known")
        self.assertEqual(closed[1], "Not known")


class LeftOpen(Panel):
    """The tab left open reads the record again when a job changes, when the day turns and when the page looks at the server by
    itself, and leaves the forms, and what you were told, as they are."""
    LOOK = "async () => { await look(); await workReading; }"
    TILE = "#worksearch-view .info-tiles .kpi:first-child .value"

    def tab(self, look, today=None, **rule):
        cfg = {**support.CFG, "work_search": {**RULE, "claiming": True, "claim_start": (date.today() - timedelta(days=30)).isoformat(), **rule}}
        self.days, real = [today or date.today()], worksearch.view

        def there(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('worksearch'); }")
            page.wait_for_selector("#worksearch-view #work-log-panel")
            return look(page)
        with (mock.patch.object(server, "load_config", return_value=cfg),
              mock.patch.object(worksearch, "view", side_effect=lambda conn, held: real(conn, held, self.days[-1]))):
            return self.panel(there, "Overview")

    def interviewing(self):
        job = self.add(source_id="i", company="Quill Foundry", title="Press Operator", status="interviewing",
                       applied_at=local_noon(date.today() - timedelta(days=9)), interview_at=local_noon(date.today() - timedelta(days=1)))
        self.conn.commit()
        return job

    def log(self, employer="Dane job fair", kind="job_fair", days_ago=0):
        worksearch.add(self.conn, {"day": (date.today() - timedelta(days=days_ago)).isoformat(), "kind": kind, "employer": employer})
        self.conn.commit()

    def test_a_round_added_in_the_panel_is_counted_behind_it(self):
        job = self.interviewing()

        def look(page):
            page.click(f"#work-undated button:text-is('Job {job}')")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.evaluate("([job, at]) => act(job, { action: 'add_round', fields: { at, kind: 'phone_screen' } })", [job, date.today().isoformat()])
            page.wait_for_selector("#work-undated", state="detached")
            count = page.inner_text(self.TILE)
            page.evaluate("() => closeDrawer()")
            page.wait_for_function("() => document.activeElement !== document.body")
            return count, page.evaluate("() => Boolean(document.activeElement.closest('#view-worksearch'))")
        self.assertEqual(self.tab(look), ("1 / 3", True))

    def test_the_week_turns_with_the_day(self):
        self.log()

        def look(page):
            before = page.inner_text(self.TILE)
            self.days.append(date.today() + timedelta(days=7))
            page.evaluate(self.LOOK)
            return before, page.inner_text(self.TILE)
        self.assertEqual(self.tab(look), ("1 / 3", "0 / 3"))

    def test_a_form_youre_in_waits_and_nothing_new_draws_nothing(self):
        def look(page):
            page.evaluate("() => { window.tile = document.querySelector('#worksearch-view .info-tiles'); $('worksearch-error').textContent = 'Said a moment ago.'; }")
            page.evaluate(self.LOOK)
            kept = page.evaluate("() => window.tile.isConnected"), page.inner_text("#worksearch-error")
            box = "#work-log-panel [aria-label='Employer or event']"
            page.fill(box, "Contoso")
            page.focus(box)
            self.log()
            page.evaluate(self.LOOK)
            waits = page.evaluate("() => window.tile.isConnected"), page.inner_text(self.TILE)
            page.evaluate("() => document.activeElement.blur()")
            page.evaluate(self.LOOK)
            return kept, waits, (page.inner_text(self.TILE), page.input_value(box), page.inner_text("#worksearch-error"))
        self.assertEqual(self.tab(look), ((True, "Said a moment ago."), (True, "0 / 3"), ("1 / 3", "Contoso", "Said a moment ago.")))

    def test_focus_stays_on_the_activity_it_was_on(self):
        self.log("Osprey fair")

        def look(page):
            page.focus("#worksearch-view tr:has-text('Osprey fair') button:text-is('Take off')")
            self.log("Contoso", kind="application")  # Listed above it.
            page.evaluate(self.LOOK)
            page.wait_for_function("() => document.activeElement !== document.body")
            return page.evaluate("() => [document.activeElement.textContent, document.activeElement.closest('tr').textContent.includes('Osprey fair')]")
        self.assertEqual(self.tab(look), ["Take off", True])

    def test_a_claim_still_to_come_is_said_and_judges_nothing(self):
        self.log()
        begins = date.today() + timedelta(days=9)

        def look(page):
            return page.inner_text("#work-rule-line"), page.inner_text("#worksearch-view .info-tiles"), page.text_content("#worksearch-view"), page.locator("#count-worksearch:visible").count()
        line, tiles, view, rail = self.tab(look, claim_start=begins.isoformat())
        self.assertRegex(line, rf"Claim begins \w+ {begins.day}\b")
        self.assertIn("Held to the rule once your claim begins", tiles)
        self.assertIn("In the weeks below", tiles)
        self.assertIn("The last few weeks", view)
        self.assertIn("1 activity", view)
        self.assertNotIn("Short", view)
        self.assertEqual(rail, 0)

    def test_a_claim_later_this_week_begins_and_what_came_before_it_stays_in_sight(self):
        self.log()
        self.log(days_ago=30)  # In a week the tab doesn't show.
        today = date.today()
        starts, week = worksearch.WEEKDAYS[today.weekday()], "#worksearch-view details.work-week"

        def look(page):
            return (page.inner_text("#work-rule-line"), page.inner_text(self.TILE), page.inner_text("#worksearch-view .info-tiles"),
                    page.locator(week).count(), page.inner_text(week), page.locator(f"{week} tbody tr").count())
        line, tile, tiles, weeks, shown, rows = self.tab(look, week_starts=starts, claim_start=(today + timedelta(days=1)).isoformat())
        self.assertIn("Claim begins", line)
        self.assertEqual((tile, weeks, rows), ("0 / 3", 1, 1))
        self.assertIn("In the weeks below, and 2 from before your claim", tiles)
        self.assertRegex(shown, r"Nothing counted this week\.\s+Not counted, from before the first day of your claim, .*:")
        self.assertIn("Dane job fair", shown)
        line, tile, tiles, weeks, shown, rows = self.tab(look, week_starts=starts, claim_start=today.isoformat())
        self.assertIn("Claim began", line)
        self.assertEqual((tile, rows), ("1 / 3", 1))
        self.assertIn(", and 1 from before your claim", tiles)
        self.assertNotIn("before", shown)

    def test_a_rule_used_in_the_evening_was_looked_up_that_day(self):
        """The stamp is in UTC, where an evening west of Greenwich is tomorrow, and a morning east of it is yesterday."""
        saved = []

        def look(page, zone):
            page.context.new_cdp_session(page).send("Emulation.setTimezoneOverride", {"timezoneId": zone})
            page.route("**/api/work-search/rule", lambda route: (saved.append(route.request.post_data_json["checked"]),
                                                                 route.fulfill(status=200, content_type="application/json", body='{"ok": true}'))[1])
            page.click("#work-rule-change")
            with page.expect_response("**/api/work-search/rule"):
                page.click("button:text-is('Use this rule')")
        for zone, stamp in (("America/Los_Angeles", "2027-01-05T03:02:00+00:00"), ("Asia/Tokyo", "2027-01-04T20:00:00+00:00")):
            record = {"state": "done", "for": "Wisconsin", "detail": "", "started_at": None, "report": {
                "state": "Wisconsin", "generated_at": stamp, "sections": [],
                "sources": [{"n": 1, "title": "Handbook", "publisher": "", "date": "", "url": "https://example.gov/x"}],
                "rule": {"per_week": 4, "employer_contacts": 2, "other_activities": 0, "week_starts": "sunday", "sources": [1]}}}
            with mock.patch.object(worksearch, "status", return_value=record):
                self.tab(functools.partial(look, zone=zone))
        self.assertEqual(saved, ["2027-01-04", "2027-01-05"])

    def test_use_this_rule_sends_only_what_the_lookup_could_tell(self):
        saved = []

        def look(page):
            page.route("**/api/work-search/rule", lambda route: (saved.append(route.request.post_data_json),
                                                                 route.fulfill(status=200, content_type="application/json", body='{"ok": true}'))[1])
            page.click("#work-rule-change")
            line = page.inner_text(".work-found")
            with page.expect_response("**/api/work-search/rule"):
                page.click("button:text-is('Use this rule')")
            return " ".join(line.split())
        record = {"state": "done", "for": "Wisconsin", "detail": "", "started_at": None, "report": {
            "state": "Wisconsin", "generated_at": local_noon("2027-01-04"), "sections": [],
            "sources": [{"n": 1, "title": "Handbook", "publisher": "", "date": "", "url": "https://example.gov/x"}],
            "rule": {"per_week": None, "employer_contacts": 0, "other_activities": None, "week_starts": None, "sources": [1]}}}
        for number, sent in ((None, {}), (4, {"per_week": 4, "source": "https://example.gov/x", "checked": "2027-01-04"})):
            record["report"]["rule"]["per_week"] = number
            with self.subTest(number), mock.patch.object(worksearch, "status", return_value=record):
                line = self.tab(look, week_starts="monday")
                self.assertTrue(line.endswith("so yours stay: 3, Monday." if number is None else
                                              "It doesn't give the week's first day, so yours stays: Monday."), line)
                said = saved.pop()
                said.pop("version")
                self.assertEqual(said, {"state": "Wisconsin", "employer_contacts": "", **sent})

    def test_what_may_count_twice_is_said_with_what_the_press_did(self):
        """The sentence comes with the answer to the press, and the press's own message, with its Undo, comes just after it."""
        def look(page):
            page.route("**/api/job/*/action", lambda route: route.fulfill(status=200, content_type="application/json",
                                                                          body='{"ok": true, "logged_too": "You also logged it."}'))
            page.evaluate("(job) => api(`/api/job/${job}/action`, { action: 'edit' })", self.job)
            alone = page.inner_text("#toast")
            page.evaluate("() => toast('Acme: applied.', () => {})")
            both = page.inner_text("#toast span"), page.locator("#toast button:text-is('Undo')").count()
            page.evaluate("() => toast('Something else.')")
            return alone, both, page.inner_text("#toast")
        self.assertEqual(self.tab(look), ("You also logged it.", ("Acme: applied. You also logged it.", 1), "Something else."))


class AfterAChange(unittest.TestCase):
    """Saving the rule, or logging, changing or taking out an activity, changes the rail's count and To do's items, so
    the page reads its state again then, not only the tab (QA round 2)."""

    def test_each_change_reads_the_whole_page_again(self):
        script = page_code()
        handlers = script.split("async function loadWorkSearch()", 1)[1]
        self.assertIn("async function workSearchChanged()", script)
        self.assertNotIn("await loadWorkSearch();", handlers.split("\n}\n", 1)[1])
        self.assertGreaterEqual(handlers.count("await workSearchChanged();"), 5)
