"""Notifications when a run finishes, mail looks like a reply or a scam, or something closes soon (#160)."""
import unittest
import unittest.mock as mock
from datetime import date, timedelta

from support import CFG, Base

from pyrite import notices, options, store, tasks

ON = {**CFG, "dashboard": {**CFG.get("dashboard", {}), "notify_run": True, "notify_mail": True, "notify_closing": True}}


class Sent(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        patcher = mock.patch.object(notices.notify, "send", side_effect=lambda title, body, line, about=(), adds=False: self.sent.append((title, body)) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def said(self):
        return " ".join(f"{title} {body}" for title, body in self.sent)


class AfterARun(Sent):
    def test_off_unless_chosen(self):
        notices.after_task(self.conn, CFG, tasks.CLAUDE, ok=True)
        notices.after_task(self.conn, CFG, tasks.CLAUDE, ok=False)
        self.assertEqual(self.sent, [])

    def test_never_in_the_demo(self):
        with mock.patch.object(notices.store, "IS_EXAMPLE", True):
            notices.after_task(self.conn, ON, tasks.CLAUDE, ok=False)
        self.assertEqual(self.sent, [])

    def test_the_daily_run_says_how_many_drafts_are_ready_and_blocked_never_which(self):
        self.add(company="Contoso", status="ready", source_id="1")
        self.add(company="Fabrikam", status="ready", source_id="2")
        self.add(company="Northwind", status="needs_fix", source_id="3")
        self.add(company="Tailspin", status="ready", source_id="4", posting_closed_at=store.now())
        notices.after_task(self.conn, ON, tasks.CLAUDE, ok=True)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("2 drafts ready", self.said())
        self.assertIn("1 blocked", self.said())
        self.assertIn("Open Pyrite", self.said())
        for name in ("Contoso", "Fabrikam", "Northwind", "Tailspin"):
            self.assertNotIn(name, self.said())

    def test_a_run_that_failed_or_stopped_says_so_without_its_reason(self):
        notices.after_task(self.conn, ON, tasks.CLAUDE, ok=False)
        notices.after_task(self.conn, ON, tasks.SWEEP, ok=False)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("didn't finish", self.sent[0][0])
        self.assertIn("board check", self.sent[1][0])

    def test_a_pan_that_worked_sends_nothing_by_itself(self):
        notices.after_task(self.conn, ON, tasks.SWEEP, ok=True)
        self.assertEqual(self.sent, [])

    def test_only_the_switch_for_runs_covers_runs(self):
        notices.after_task(self.conn, {**CFG, "dashboard": {"notify_mail": True, "notify_closing": True}}, tasks.CLAUDE, ok=False)
        self.assertEqual(self.sent, [])


class AfterMail(Sent):
    def test_counts_replies_and_scams(self):
        notices.mail_found(ON, {"state": "ok", "found": [{"company": "Contoso"}] * 2, "alerts": [{"company": "Bad"}]})
        self.assertEqual(len(self.sent), 1)
        self.assertIn("2 possible replies", self.said())
        self.assertIn("1 possible scam", self.said())
        self.assertNotIn("Contoso", self.said())

    def test_replies_a_check_found_before_it_failed_are_told_as_found_in_part(self):
        # The next check finds nothing new, so this is the only time they're told.
        for found, alerts, says in (([{"company": "Contoso"}] * 2, [], "2 possible replies"), ([], [{"company": "Bad"}], "1 possible scam")):
            with self.subTest(says):
                self.sent.clear()
                notices.mail_found(ON, {"state": "error", "message": "Gmail refused Contoso's text", "found": found, "alerts": alerts})
                self.assertEqual(len(self.sent), 1)
                self.assertIn(says, self.said())
                self.assertIn("only part of it could be read", self.said())
                self.assertNotIn("Contoso", self.said())

    def test_a_check_that_found_nothing_or_never_ran_sends_nothing(self):
        for result in ({"state": "error", "message": "x", "found": [], "alerts": []}, {"state": "not_configured", "message": "x"}):
            notices.mail_found(ON, result)
        self.assertEqual(self.sent, [])

    def test_nothing_found_sends_nothing(self):
        notices.mail_found(ON, {"state": "ok", "found": [], "alerts": []})
        notices.mail_found(ON, {"state": "error", "message": "x"})
        notices.mail_found({**CFG, "dashboard": {"notify_mail": False}}, {"state": "ok", "found": [{}], "alerts": []})
        self.assertEqual(self.sent, [])


class ClosingSoon(Sent):
    def posting(self, days, status="shortlisted", **kw):
        when = date.today() + timedelta(days=days)
        return self.add(status=status, source_id=f"{days}-{status}", description=f"Apply by {when:%B} {when.day}, {when.year}.", **kw)

    def test_counts_jobs_youre_working_on_that_close_within_two_days_once_a_day(self):
        self.posting(1)
        self.posting(2, status="ready")
        self.posting(5)
        self.posting(1, status="applied")
        notices.closing(self.conn, ON)
        notices.closing(self.conn, ON)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("2 jobs close within two days", self.said())

    def test_nothing_closing_sends_nothing(self):
        self.posting(6)
        notices.closing(self.conn, ON)
        self.assertEqual(self.sent, [])

    def test_a_floor_isnt_counted_as_closing(self):
        # #460: "at least until" or a priority date isn't when the job closes.
        when = date.today() + timedelta(days=1)
        spelled = f"{when:%B} {when.day}, {when.year}"
        self.add(status="shortlisted", source_id="floor", description=f"Applications accepted at least until {spelled}.")
        self.add(status="ready", source_id="priority", description=f"Applications received by {spelled} will receive priority "
                 "consideration.")
        notices.closing(self.conn, ON)
        self.assertEqual(self.sent, [])

    def test_a_closing_date_set_on_the_panel_counts(self):
        # #339: no deadline in the posting or notes, only the date you set on the job's panel.
        self.add(status="shortlisted", source_id="panel", description="No date here.",
                 closes_on=(date.today() + timedelta(days=1)).isoformat())
        notices.closing(self.conn, ON)
        self.assertIn("1 job closes within two days", self.said())

    def test_a_day_the_board_has_moved_counts_as_the_dashboard_shows_it(self):
        self.posting(1, board_closes_on=(date.today() + timedelta(days=10)).isoformat())
        notices.closing(self.conn, ON)
        self.assertEqual(self.sent, [])
        self.posting(20, board_closes_on=(date.today() + timedelta(days=1)).isoformat())
        notices.closing(self.conn, ON)
        self.assertIn("1 job closes within two days", self.said())

    def test_a_closing_date_set_on_the_panel_wins_over_the_postings(self):
        self.posting(1, closes_on=(date.today() + timedelta(days=10)).isoformat())
        notices.closing(self.conn, ON)
        self.assertEqual(self.sent, [])


class TheTaskRunnerCallsThem(Sent):
    def test_a_failed_run_notifies(self):
        task = tasks.begin(self.conn, tasks.CLAUDE)
        with mock.patch("pyrite.daily.run", side_effect=RuntimeError("Contoso broke")):
            self.assertFalse(tasks.run(self.conn, ON, task))
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("Contoso", self.said())

    def test_a_notification_that_fails_never_fails_the_run(self):
        task = tasks.begin(self.conn, tasks.CLAUDE)
        with mock.patch("pyrite.daily.run", return_value="Done."), \
                mock.patch.object(notices.notify, "send", side_effect=OSError("no")):
            self.assertTrue(tasks.run(self.conn, ON, task))


class TheSwitches(unittest.TestCase):
    def test_settings_dashboard_has_a_switch_for_each(self):
        dashboard = next(section for section in options.SECTIONS if section["id"] == "dashboard")
        ids = {field["id"]: field for panel in dashboard["panels"] for field in panel["fields"]}
        for key in ("dashboard.notify_run", "dashboard.notify_mail", "dashboard.notify_closing"):
            self.assertEqual(ids[key]["kind"], "switch")
            self.assertFalse(ids[key]["default"])


if __name__ == "__main__":
    unittest.main()
