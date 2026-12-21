"""After the reply (#166): interview rounds with their day, kind and who, notes after each, the people on a job and
reply detection by their addresses, a calendar file for a round or a next step, and pausing the daily runs."""
import contextlib
import io
import threading
import unittest.mock as mock
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import support
from support import CFG, Base

from pyrite import cli, inbox, interviews, mail, server, store

assert support  # imported first, for the throwaway workspace

TODAY = date.today()
SOON = (TODAY + timedelta(days=3)).isoformat()
LATER = (TODAY + timedelta(days=10)).isoformat()


class Dated(Base):
    """Reads today again before each test, so a run that crosses midnight doesn't test against yesterday."""

    def setUp(self):
        global TODAY, SOON, LATER
        TODAY = date.today()
        SOON = (TODAY + timedelta(days=3)).isoformat()
        LATER = (TODAY + timedelta(days=10)).isoformat()
        super().setUp()


class Rounds(Dated):
    def setUp(self):
        super().setUp()
        self.job = self.add()
        store.set_status(self.conn, self.job, "applied")
        store.set_status(self.conn, self.job, "interviewing")

    def round(self, **kw):
        fields = {"at": f"{SOON}T14:30", "kind": "phone_screen", "with_whom": "Dana, the recruiter", **kw}
        return interviews.add_round(self.conn, self.job, fields)

    def test_a_round_keeps_its_day_time_kind_and_who(self):
        rid = self.round()
        (found,) = interviews.rounds(self.conn, self.job)
        self.assertEqual((found["id"], found["at"], found["kind"], found["with_whom"]), (rid, f"{SOON}T14:30", "phone_screen", "Dana, the recruiter"))

    def test_the_next_round_becomes_the_next_step_unless_you_wrote_your_own(self):
        self.round(at=f"{LATER}T09:00", kind="onsite", with_whom="")
        self.round()
        row = store.get_job(self.conn, self.job)
        self.assertEqual((row["next_action"], row["next_action_date"]), ("Phone screen with Dana, the recruiter, 2:30 PM", SOON))
        self.conn.execute("UPDATE jobs SET next_action = 'Send references' WHERE id = ?", (self.job,))
        self.round(at=f"{(TODAY + timedelta(days=1)).isoformat()}T10:00", kind="technical")
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "Send references")

    def test_once_a_round_is_past_the_next_one_takes_its_place(self):
        first = self.round()
        self.round(at=f"{LATER}T09:00", kind="onsite", with_whom="")
        self.conn.execute("UPDATE rounds SET at = ? WHERE id = ?", ((TODAY - timedelta(days=1)).isoformat() + "T10:00", first))
        interviews.sync_next_step(self.conn, self.job)
        self.assertEqual(store.get_job(self.conn, self.job)["next_action_date"], LATER)

    def test_notes_after_a_round_are_kept_and_a_round_can_go(self):
        rid = self.round()
        interviews.update_round(self.conn, self.job, rid, {"notes": "Asked about RTOS scheduling. Went well."})
        self.assertEqual(interviews.rounds(self.conn, self.job)[0]["notes"], "Asked about RTOS scheduling. Went well.")
        interviews.delete_round(self.conn, self.job, rid)
        self.assertEqual(interviews.rounds(self.conn, self.job), [])
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "", "the step it set goes with it")

    def test_bad_rounds_are_refused(self):
        for fields, said in (({"at": "tomorrow"}, "YYYY-MM-DD"), ({"at": f"{SOON}T25:00"}, "YYYY-MM-DD"),
                             ({"kind": "brunch"}, "kind"), ({"with_whom": "x" * 301}, "300"), ({"notes": "x" * 6000}, "5,000")):
            with self.subTest(fields=str(fields)[:30]), self.assertRaisesRegex(ValueError, said):
                self.round(**fields)
        other = self.add(source_id="2")
        with self.assertRaisesRegex(ValueError, "sent"):
            interviews.add_round(self.conn, other, {"at": SOON, "kind": "other"})

    def test_a_round_of_another_job_cant_be_changed_through_this_one(self):
        rid = self.round()
        other = self.add(source_id="2", applied_at=store.now(), status="applied")
        with self.assertRaisesRegex(ValueError, "No such round"):
            interviews.update_round(self.conn, other, rid, {"notes": "x"})

    def test_a_round_with_only_a_day_is_all_day(self):
        self.round(at=SOON, with_whom="")
        self.assertEqual(store.get_job(self.conn, self.job)["next_action"], "Phone screen")

    def test_the_prep_brief_for_the_same_employer_gets_earlier_rounds_notes(self):
        rid = self.round()
        interviews.update_round(self.conn, self.job, rid, {"notes": "They asked about CAN bus."})
        later = self.add(source_id="3", company="Acme", applied_at=store.now(), status="responded")
        text = interviews.earlier_rounds_text(self.conn, store.get_job(self.conn, later))
        self.assertIn("They asked about CAN bus.", text)
        self.assertEqual(interviews.earlier_rounds_text(self.conn, store.get_job(self.conn, self.add(source_id="4", company="Initech"))), "")


class CountedAsInterviews(Dated):
    def test_a_job_with_a_round_booked_counts_as_an_interview(self):
        # Booked after Got a reply, the job's status says replied, but To do's header counts the interview as Upcoming
        # does (round 3's QA, bug 13).
        job = self.add()
        store.set_status(self.conn, job, "applied")
        store.set_status(self.conn, job, "responded")
        self.conn.commit()
        self.assertEqual(server.build_state(self.conn, CFG)["stats"]["interviews"], 0)
        interviews.add_round(self.conn, job, {"at": f"{SOON}T14:30", "kind": "phone_screen"})
        interviews.add_round(self.conn, job, {"at": f"{LATER}T09:00", "kind": "onsite"})
        self.conn.commit()
        self.assertEqual(server.build_state(self.conn, CFG)["stats"]["interviews"], 1)


class People(Dated):
    def setUp(self):
        super().setUp()
        self.job = self.add(applied_at=store.now(), status="applied")

    def test_a_person_keeps_their_name_role_and_address(self):
        pid = interviews.add_person(self.conn, self.job, {"name": "Dana Reyes", "role": "recruiter", "email": "Dana.Reyes@Example.com"})
        (person,) = interviews.people(self.conn, self.job)
        self.assertEqual((person["id"], person["name"], person["role"], person["email"]), (pid, "Dana Reyes", "recruiter", "dana.reyes@example.com"))
        interviews.delete_person(self.conn, self.job, pid)
        self.assertEqual(interviews.people(self.conn, self.job), [])

    def test_bad_people_are_refused(self):
        for fields, said in (({"name": ""}, "name"), ({"name": "D", "email": "not an address"}, "address"),
                             ({"name": "D", "role": "boss"}, "role")):
            with self.subTest(fields=str(fields)), self.assertRaisesRegex(ValueError, said):
                interviews.add_person(self.conn, self.job, fields)

    def test_reply_detection_matches_a_persons_own_address_even_at_a_personal_domain(self):
        interviews.add_person(self.conn, self.job, {"name": "Dana", "role": "recruiter", "email": "dana@example.com"})
        jobs = inbox.tracked_jobs(self.conn)
        contacts = interviews.addresses(self.conn)
        when = datetime.now(UTC) + timedelta(minutes=5)
        mine = inbox.Message(name="Dana", local="dana", domain="example.com", subject="Next steps", date=when)
        stranger = inbox.Message(name="Sam", local="sam", domain="example.com", subject="Next steps", date=when)
        self.assertTrue(inbox.may_answer(mine, jobs, CFG, contacts))
        self.assertFalse(inbox.may_answer(stranger, jobs, CFG, contacts))
        found = inbox.record_matches(self.conn, jobs, [mine], CFG, contacts)
        self.assertEqual([f["job_id"] for f in found], [self.job])

    def test_the_gmail_check_matches_a_persons_own_address_too(self):
        # #444: the Gmail connector's messages were judged without the people on a job, so mail from a recruiter's
        # personal address matched only where its domain would anyway.
        interviews.add_person(self.conn, self.job, {"name": "Dana", "role": "recruiter", "email": "dana@example.com"})
        when = datetime.now(UTC) + timedelta(minutes=5)
        item = mail.Item(name="Dana", local="dana", domain="example.com", subject="Next steps", date=when, message_id="m1")
        stranger = mail.Item(name="Sam", local="sam", domain="example.com", subject="Next steps", date=when, message_id="m2")
        found = mail.ingest(self.conn, CFG, [item, stranger])["found"]
        self.assertEqual([f["job_id"] for f in found], [self.job])

    def test_an_outside_recruiter_for_one_application_counts_for_that_employer_only(self):
        interviews.add_person(self.conn, self.job, {"name": "Ana", "role": "recruiter", "email": "ana@talentfirm.example"})
        contacts = interviews.addresses(self.conn)
        self.assertEqual(contacts, {"acme": {"ana@talentfirm.example"}})


class CalendarFile(Dated):
    def test_a_round_is_an_event_at_its_local_time(self):
        job = self.add(applied_at=store.now(), status="interviewing", company="Acme, Inc.")
        rid = interviews.add_round(self.conn, job, {"at": "2026-12-14T14:30", "kind": "onsite", "with_whom": "Panel; team"})
        text = interviews.calendar(self.conn, job, rid)
        self.assertTrue(text.startswith("BEGIN:VCALENDAR\r\n"))
        self.assertIn("DTSTART:20261214T143000\r\n", text)
        self.assertIn("DTEND:20261214T153000\r\n", text)
        self.assertIn("SUMMARY:Onsite with Panel\\; team: Acme\\, Inc.\r\n", text)
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))

    def test_the_next_step_is_an_all_day_event(self):
        job = self.add(next_action="Follow up", next_action_date="2026-12-20")
        text = interviews.calendar(self.conn, job, None)
        self.assertIn("DTSTART;VALUE=DATE:20261220\r\n", text)
        self.assertIn("DTEND;VALUE=DATE:20261221\r\n", text)
        with self.assertRaisesRegex(ValueError, "no date"):
            interviews.calendar(self.conn, self.add(source_id="2"), None)

    def test_long_lines_are_folded(self):
        job = self.add(applied_at=store.now(), status="interviewing", title="T" * 200)
        rid = interviews.add_round(self.conn, job, {"at": "2026-12-14", "kind": "other"})
        lines = interviews.calendar(self.conn, job, rid).split("\r\n")
        self.assertTrue(all(len(line.encode()) <= 75 for line in lines))

    def test_accented_text_folds_without_hanging(self):
        # Folding once counted characters against a byte limit, and looped forever on text like this.
        job = self.add(next_action="Follow up", next_action_date="2026-12-20", company="Nestlé Purina", title="Ingénieur é" * 30)
        worker = threading.Thread(target=interviews._fold, args=("DESCRIPTION:Nestlé Purina: " + "Ingénieur é" * 30,), daemon=True)
        worker.start()
        worker.join(10)
        self.assertFalse(worker.is_alive(), "Folding the calendar file never finished")
        lines = interviews.calendar(self.conn, job, None).split("\r\n")
        self.assertTrue(all(len(line.encode()) <= 75 for line in lines))
        self.assertIn("Ingénieur é" * 30, "".join(line[1:] if line.startswith(" ") else line for line in lines))
        # The last two leave exactly 75 bytes after the first line: with its leading space, that's one line too long.
        for text in ("é" * 200, "a" + "€" * 100, "😀" * 80, "a" * 150, "a" * 75 + "é" * 37 + "a"):
            parts = interviews._fold(text)
            self.assertTrue(all(len(part.encode()) <= 75 for part in parts), [len(part.encode()) for part in parts])
            self.assertEqual(parts[0] + "".join(part[1:] for part in parts[1:]), text)


class Pausing(Dated):
    def test_a_pause_until_a_day_holds_the_scheduled_runs_till_then(self):
        interviews.pause(self.conn, LATER)
        self.assertEqual(interviews.paused(self.conn), {"until": LATER})
        interviews.pause(self.conn, "")
        self.assertEqual(interviews.paused(self.conn), {"until": None})
        interviews.resume(self.conn)
        self.assertIsNone(interviews.paused(self.conn))

    def test_a_pause_that_has_run_out_is_over(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, (TODAY - timedelta(days=1)).isoformat())
        self.assertIsNone(interviews.paused(self.conn))

    def test_a_day_gone_by_is_refused(self):
        with self.assertRaisesRegex(ValueError, "after today"):
            interviews.pause(self.conn, TODAY.isoformat())

    def test_sweep_and_run_from_a_schedule_do_nothing_while_paused(self):
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        for command in ("sweep", "run"):
            with self.subTest(command), mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), \
                    mock.patch.object(cli, "_run_task") as ran, contextlib.redirect_stdout(io.StringIO()) as out:
                cli.main([command])
            ran.assert_not_called()
            self.assertIn("paused", out.getvalue())
            with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), \
                    mock.patch.object(cli, "_run_task") as ran, contextlib.redirect_stdout(io.StringIO()):
                cli.main([command, "--anyway"])
            ran.assert_called_once()

    def test_the_settings_page_sets_and_lifts_it(self):
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"):
            self.assertEqual(server._pause({"until": LATER}), {"paused": {"until": LATER}})
            self.assertEqual(server._pause({"resume": True}), {"paused": None})


class IntegrationFindings(Dated):
    def run_cli(self, *argv, **patches):
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(list(argv))
        return out.getvalue()

    def test_a_pause_still_makes_the_daily_backup(self):
        from pyrite import backup
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        with mock.patch.object(cli, "_run_task") as ran, mock.patch.object(backup, "daily") as copied, \
                mock.patch.object(backup, "latest", return_value=None):
            said = self.run_cli("sweep")
        ran.assert_not_called()
        copied.assert_called_once()
        self.assertIn("paused", said)

    def test_a_long_pause_backs_up_once_a_week_not_every_day(self):
        from pyrite import backup
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        for days, made in ((2, False), (8, True)):
            with self.subTest(days), mock.patch.object(cli, "_run_task"), mock.patch.object(backup, "daily") as copied, \
                    mock.patch.object(backup, "latest", return_value=datetime.now().astimezone() - timedelta(days=days)):
                self.run_cli("sweep")
            self.assertEqual(copied.called, made)

    def test_a_pause_holds_discover_and_inbox_too_unless_anyway(self):
        from pyrite import discover, mail
        interviews.pause(self.conn, LATER)
        self.conn.commit()
        stats = {"new_ids": [], "sources": 0, "postings": 0, "new": 0}
        for command, module, name in (("discover", discover, "run"), ("inbox", mail, "check")):
            with self.subTest(command), mock.patch.object(module, name, return_value=stats) as ran:
                said = self.run_cli(command)
                ran.assert_not_called()
                self.assertIn("paused", said)
            with self.subTest(command + " --anyway"), mock.patch.object(module, name, side_effect=RuntimeError("ran")) as ran:
                with self.assertRaisesRegex(RuntimeError, "ran"):
                    self.run_cli(command, "--anyway")

    def test_a_rounds_timeline_line_has_its_day(self):
        job = self.add(applied_at=store.now(), status="interviewing")
        interviews.add_round(self.conn, job, {"kind": "onsite", "at": f"{LATER}T09:00", "with_whom": "the team"})
        detail = self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'round_added'", (job,)).fetchone()[0]
        day = date.fromisoformat(LATER)
        self.assertIn(f"{day:%b} {day.day}", detail)
        self.assertIn("9:00 AM", detail)


class SayingItsPaused(Dated):
    """A pause is set in Settings, so the to-do list says on the day it ends that the runs are back on, for someone who
    paused for a holiday and has forgotten."""

    def items(self):
        return [o for o in interviews.orders(self.conn)]

    def test_the_day_a_pause_ends_puts_an_item_on_the_to_do_list(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, TODAY.isoformat())
        [item] = self.items()
        self.assertEqual((item["kind"], item["job_id"], item["tab"]), ("Runs back on", None, "settings/run"))
        self.assertIn("start again today", item["text"])

    def test_no_item_while_paused_after_the_day_or_with_no_pause(self):
        for value in (LATER, (TODAY - timedelta(days=1)).isoformat(), interviews.FOREVER, None):
            with self.subTest(value):
                if value:
                    store.set_meta(self.conn, interviews.PAUSE_KEY, value)
                else:
                    interviews.resume(self.conn)
                self.assertEqual(self.items(), [])

    def test_the_item_reaches_the_dashboards_to_do_list(self):
        store.set_meta(self.conn, interviews.PAUSE_KEY, TODAY.isoformat())
        state = server.build_state(self.conn, CFG)
        self.assertIn("Runs back on", [o["kind"] for o in state["orders"]])
        self.assertIn("Runs back on", [g["kind"] for g in state["inbox"]])


class ReviewFindings(Dated):
    def setUp(self):
        super().setUp()
        self.job = self.add(applied_at=store.now(), status="interviewing")

    def test_a_shared_sender_cant_be_a_person(self):
        for email in ("no-reply@greenhouse.io", "jobs-noreply@linkedin.com"):
            with self.subTest(email), self.assertRaisesRegex(ValueError, "applicant tracker"):
                interviews.add_person(self.conn, self.job, {"name": "Bot", "email": email})

    def test_a_kind_or_role_that_isnt_text_is_refused_as_such(self):
        with self.assertRaisesRegex(ValueError, "kind"):
            interviews.add_round(self.conn, self.job, {"at": SOON, "kind": ["onsite"]})
        with self.assertRaisesRegex(ValueError, "role"):
            interviews.add_person(self.conn, self.job, {"name": "D", "role": {"x": 1}})

    def test_a_carriage_return_cant_start_a_line_in_a_calendar_file(self):
        rid = interviews.add_round(self.conn, self.job, {"at": "2026-12-14", "kind": "other", "with_whom": "Ann\rEND:VEVENT\rBEGIN:VEVENT"})
        text = interviews.calendar(self.conn, self.job, rid)
        self.assertEqual(text.split("\r\n").count("BEGIN:VEVENT"), 1)
        self.assertNotIn("\r", text.replace("\r\n", ""))

    def test_a_round_on_a_closed_job_sets_no_next_step(self):
        closed = self.add(source_id="c", applied_at=store.now(), status="rejected")
        interviews.add_round(self.conn, closed, {"at": SOON, "kind": "onsite"})
        self.assertEqual(store.get_job(self.conn, closed)["next_action"], "")
