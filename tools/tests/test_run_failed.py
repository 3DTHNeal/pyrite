"""A run that failed says so first, in one line: when, why and that nothing was lost, then a next step that fits the
cause (#600). The long detail is said once, folded, under the field report."""
import contextlib
import io
import json
import os
import re
import subprocess
import unittest
import unittest.mock as mock
from datetime import datetime

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, ClaudeRun, OnThePage

from pyrite import claude_code, cli, daily, health, launch, pagestate, server, store, tasks, whyfailed

SEVEN = datetime(2026, 11, 3, 7, 0)
SIGNED_OUT = "Not logged in · Please run /login"

# What Claude Code says when it stops, by what it means: each family with wordings that must be read as it.
FAMILIES = {
    "busy": ["API Error: 529 overloaded", "API Error: Repeated 529 Overloaded errors", "API Error: Overloaded",
             'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}',
             "API Error: 503 Service Unavailable", 'API Error: 500 {"type":"error","error":{"type":"api_error","message":"Internal server error"}}',
             'API Error: 429 {"type":"error","error":{"type":"rate_limit_error","message":"Too many requests"}}'],
    "signin": [SIGNED_OUT, "Invalid API key · Please run /login", "OAuth token has expired · Please run /login",
               'API Error: 401 {"type":"error","error":{"type":"authentication_error","message":"OAuth token revoked"}}',
               claude_code.sign_in_help("claude")],
    "limit": ["Claude AI usage limit reached|1793800800", "5-hour limit reached ∙ resets 3pm", "You've hit your limit · resets 3pm (America/Chicago)",
              "You've hit your weekly limit · resets Mon 12am", "Claude usage limit reached. Your limit will reset at 3pm (America/Chicago).",
              "You’ve hit your session limit · resets 9pm"],
    "credit": ["Credit balance is too low"],
    "offline": ["API Error: Connection error.", "Unable to connect to API (ECONNREFUSED)", "API Error: getaddrinfo ENOTFOUND api.example.com",
                "API Error: Request timed out."],
    "slow": ["Claude hadn't finished after 15 minutes."],
    "model": ["Claude Code doesn't know the model “opuss”, or your plan can't use it. Change it under Settings › Claude, then try again."],
    "missing": ["Claude Code wasn't found on this PC."],
    # Numbers and words that only look like one of the above.
    "other": ["", "Something odd", "Stopped at line 529", "Wrote 1529 words, 401 of them new", "error_max_turns",
              "The panel was overloaded, so I resized the breaker", "I raised the usage limit for the fleet", "Reached the speed limit"],
}


class Causes(unittest.TestCase):
    def test_each_wording_is_read_as_its_family(self):
        for cause, wordings in FAMILIES.items():
            for said in wordings:
                for message in (said, f"Claude stopped with an error: {said}"):
                    with self.subTest(cause=cause, message=message):
                        self.assertEqual(whyfailed.cause(message), cause)

    def test_an_overloaded_claude_says_so_and_to_try_later(self):
        found = whyfailed.outcome("Claude stopped with an error: API Error: 529 overloaded", SEVEN)
        self.assertEqual(found["line"], "The run failed at 7:00 AM: Claude was overloaded. Nothing was lost.")
        self.assertIn("later", found["next"])
        self.assertIn("next run", found["next"])
        self.assertNotIn("sign", found["next"].lower())

    def test_a_signed_out_claude_says_where_to_sign_in(self):
        found = whyfailed.outcome(claude_code.sign_in_help("/opt/claude"), SEVEN)
        self.assertEqual(found["line"], "The run failed at 7:00 AM: Claude Code isn't signed in. Nothing was lost.")
        self.assertEqual(found["next"], "Sign in to Claude, under Act now on To do, then run it again.")

    def test_a_plans_limit_says_when_it_lifts_if_claude_did(self):
        for said, when in (("You've hit your limit · resets 3pm (America/Chicago)", "resets 3pm (America/Chicago)."),
                           ("5-hour limit reached ∙ resets 3pm", "resets 3pm."),
                           ("Your limit will reset at 3pm (America/Chicago). Claude usage limit reached", "resets 3pm (America/Chicago)."),
                           ("Claude AI usage limit reached|1793800800",
                            f"resets {whyfailed.moment(datetime.fromtimestamp(1793800800))}.")):
            with self.subTest(said):
                found = whyfailed.outcome(said, SEVEN)
                self.assertIn("your Claude plan's limit was reached", found["line"])
                self.assertIn(when, found["next"])
        self.assertNotIn("resets", whyfailed.outcome("Claude usage limit reached", SEVEN)["next"])

    def test_work_done_before_it_stopped_is_said_to_be_kept(self):
        line = whyfailed.outcome(SIGNED_OUT, SEVEN, worked=True)["line"]
        self.assertIn("What it did before that is kept.", line)
        self.assertNotIn("Nothing was lost", line)

    def test_every_cause_has_a_short_line_and_a_next_step(self):
        for cause, wordings in FAMILIES.items():
            with self.subTest(cause):
                found = whyfailed.outcome(wordings[-1], SEVEN)
                self.assertLessEqual(len(found["line"]), 110)
                self.assertTrue(found["next"].strip().endswith((".", "login", "PowerShell)")), found["next"])
                self.assertEqual(found["kind"], whyfailed.KIND)


class FailedRun(ClaudeRun):
    """Two postings waiting, and a stand-in for Claude that answers each call in turn."""
    OVERLOADED = "API Error: 529 overloaded"

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (self.job,))
        self.postings = [self.add(source_id=f"p{n}", company=f"Firm{n}", title="Principal Firmware Engineer", score=80 - n,
                                  description="We need firmware people.") for n in range(2)]
        self.conn.commit()

    def claude_says(self, *replies):
        """Each a message Claude stops with, or a dict it answers with. The last is repeated."""
        left = list(replies)

        def fake(cmd, input=None, **kw):
            reply = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(reply, dict):
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(reply), stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout=reply, stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_it(self, kind=tasks.CLAUDE):
        task = tasks.begin(self.conn, kind)
        with mock.patch.object(daily, "find_claude", return_value="claude"):
            ok = tasks.run(self.conn, CFG, task)
        return ok, tasks.latest(self.conn)[kind]

    def one_job(self, times, said):
        """That many Claude calls for one job, each failing as `said`."""
        self.claude_says(said)
        for _ in range(times):
            with self.assertRaises(claude_code.ClaudeFailed):
                claude_code.ask(self.conn, self.job, "refresh", ["claude"], "Hi", self.root, 600, 10)

    def state(self):
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(pagestate, "IS_EXAMPLE", False):
            return server.build_state(self.conn, CFG)


class FieldReport(FailedRun):
    def test_an_overloaded_run_opens_with_one_line_and_says_the_detail_once(self):
        self.claude_says(self.OVERLOADED)
        ok, last = self.run_it()
        self.assertFalse(ok)
        state = self.state()
        report = state["briefing"]
        first = report["body"].splitlines()[0]
        self.assertRegex(first, r"^The run failed at \d{1,2}:\d\d [AP]M: Claude was overloaded\. Nothing was lost\. Run it again later")
        self.assertEqual(report["failed"]["line"], re.match(r".*Nothing was lost\.", first).group(0))
        self.assertIn("2 postings couldn't be judged, since Claude failed", report["failed"]["detail"])
        self.assertIn("529 overloaded. Used", report["failed"]["detail"])  # Each sentence ends before the next.
        # The Judge item and the status pop-up's run say the cause and the step, never the paragraph again.
        judge = next(order for order in state["orders"] if order["kind"] == "Judge")
        self.assertTrue(judge["detail"].startswith("The last run failed: Claude was overloaded. Run it again later"), judge["detail"])
        self.assertNotIn("couldn't be judged", judge["detail"])
        self.assertNotIn("fix this first", judge["detail"])
        self.assertEqual(judge["action"], "run-claude")
        self.assertEqual(last["problem"]["why"], "Claude was overloaded")

    def test_a_signed_out_run_leaves_a_report_that_says_to_sign_in(self):
        self.claude_says(SIGNED_OUT)
        ok, last = self.run_it()
        self.assertFalse(ok)
        # Whether or not this computer has a Claude Code of its own to ask.
        with mock.patch.object(claude_code, "find_claude", return_value="claude"), mock.patch.object(claude_code, "login", return_value=None):
            failed = self.state()["briefing"]["failed"]
        with mock.patch.object(claude_code, "find_claude", return_value=None):
            self.assertIn("then run it again", self.state()["briefing"]["failed"]["next"])
        self.assertRegex(failed["line"], r"^The run failed at .*M: Claude Code isn't signed in\. Nothing was lost\.$")
        self.assertEqual(failed["next"], "Sign in to Claude, under Act now on To do, and it runs again by itself.")
        self.assertIn("1 posting to judge waits for the next run.", failed["detail"])
        self.assertIn("1 posting couldn't be judged", failed["detail"])
        self.assertIn("Sign in to Claude, under Act now on To do", last["detail"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM claude_runs").fetchone()[0], 1)  # It stopped at the first.

    def test_signed_out_partway_keeps_and_counts_what_it_did(self):
        self.claude_says({"fit": "strong", "reason": "Firmware."}, "OAuth token has expired · Please run /login")
        ok, _ = self.run_it()
        self.assertFalse(ok)
        failed = self.state()["briefing"]["failed"]
        self.assertIn("What it did before that is kept.", failed["line"])
        self.assertIn("Judged 1 new posting: 1 strong", failed["detail"])
        self.assertIn("1 posting couldn't be judged", failed["detail"])
        self.assertNotIn("Nothing was waiting to be tailored", failed["detail"])
        self.assertEqual(store.get_job(self.conn, self.postings[0])["status"], "shortlisted")

    def test_signed_out_while_tailoring_names_the_draft_it_didnt_write(self):
        self.claude_says({"fit": "strong", "reason": "Firmware."}, {"fit": "strong", "reason": "Firmware."}, SIGNED_OUT)
        self.assertFalse(self.run_it()[0])
        failed = self.state()["briefing"]["failed"]
        self.assertIn("Judged 2 new postings", failed["detail"])
        self.assertIn("Couldn't tailor Firm0", failed["detail"])

    def test_signed_out_once_a_draft_passed_calls_it_ready(self):
        # The sign-in went while Claude cleared a passing draft's warnings, so the draft that passed is back and ready.
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (self.postings[1],))
        self.conn.commit()
        drafts = 0

        def fake(cmd, input=None, **kw):
            nonlocal drafts
            if "--allowedTools" not in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout='{"fit": "strong", "reason": "Firmware."}', stderr="")
            drafts += 1
            if drafts > 1:
                return subprocess.CompletedProcess(cmd, 1, stdout=SIGNED_OUT, stderr="")
            path = cmd[cmd.index("--allowedTools") + 1].split("Edit(./")[1].split(")")[0]
            (self.root / path).write_text(self.draft, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fake), \
                mock.patch.object(daily.checks, "polish_requests", return_value=["Say it plainly."]):
            self.run_it()
        detail = self.state()["briefing"]["failed"]["detail"]
        self.assertIn("1 resume is ready: Firm0", detail)
        self.assertNotIn("Couldn't tailor", detail)

    def test_without_claude_code_the_report_says_so(self):
        task = tasks.begin(self.conn, tasks.CLAUDE)
        with mock.patch.object(daily, "find_claude", return_value=None):
            self.assertFalse(tasks.run(self.conn, CFG, task))
        self.assertIn("Claude Code wasn't found", self.state()["briefing"]["failed"]["line"])

    def test_a_run_that_did_some_of_its_work_isnt_marked_failed(self):
        self.claude_says({"fit": "strong", "reason": "Firmware."}, self.OVERLOADED)
        ok, _ = self.run_it()
        self.assertTrue(ok)
        self.assertNotIn("failed", self.state()["briefing"])

    def test_a_failed_batch_says_its_cause_first_too(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE source_id LIKE 'p%'")
        self.conn.commit()
        self.claude_says(self.OVERLOADED)
        ok, last = self.run_it(tasks.TAILOR)
        self.assertFalse(ok)
        self.assertRegex(last["detail"], r"^The tailoring batch failed at .*M: Claude was overloaded\. Nothing was lost\.")
        self.assertIn("2 not written since Claude failed", last["problem"]["detail"])
        self.claude_says(SIGNED_OUT)
        ok, last = self.run_it(tasks.TAILOR)
        self.assertEqual(last["problem"]["cause"], "signin")

    def test_a_draft_claude_left_half_written_goes_back(self):
        # "Nothing was lost" has to hold for a blocked draft a failed try had begun to change.
        folder = "applications/firm0"
        (self.root / folder).mkdir()
        (self.root / folder / "resume.md").write_text(self.draft, encoding="utf-8")
        self.conn.execute("UPDATE jobs SET status = 'needs_fix', fit = 'strong', app_folder = ? WHERE id = ?", (folder, self.postings[0]))
        self.conn.commit()

        def fake(cmd, input=None, **kw):
            if "--allowedTools" in cmd:
                (self.root / folder / "resume.md").write_text("# Half", encoding="utf-8")
                (self.root / folder / "cover-letter.md").write_text("Dear", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 1, stdout=self.OVERLOADED, stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fake):
            self.run_it()
        self.assertEqual((self.root / folder / "resume.md").read_text(encoding="utf-8"), self.draft)
        self.assertFalse((self.root / folder / "cover-letter.md").exists())


class PartlyLost(OnThePage, FailedRun):
    """A run that wrote some drafts and lost others to Claude finishes, and says what it lost first (#622)."""
    OFFLINE = "API Error: Unable to connect to API (ENOTFOUND)"

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong'")
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = first_seen WHERE id = ?", (self.job,))
        self.postings += [self.add(source_id=f"q{n}", company=f"Late{n}", title="Principal Firmware Engineer", score=70 - n,
                                   status="shortlisted", fit="strong", description="We need firmware people.") for n in range(2)]
        self.conn.commit()

    def writes_then(self, *errors):
        """Claude writes the first draft, then stops with each error in turn."""
        left = [None, *errors]

        def fake(cmd, input=None, **kw):
            said = left.pop(0) if left else errors[-1]
            if said:
                return subprocess.CompletedProcess(cmd, 1, stdout=said, stderr="")
            path = cmd[cmd.index("--allowedTools") + 1].split("Edit(./")[1].split(")")[0]
            (self.root / path).write_text(self.draft, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_report_opens_with_what_was_lost_why_and_the_step(self):
        self.writes_then(self.OFFLINE)
        ok, last = self.run_it()
        self.assertTrue(ok)  # It did some of its work, so it isn't a failed run.
        body = self.state()["briefing"]["body"]
        self.assertTrue(body.startswith("3 of 4 drafts couldn't be written: Claude couldn't be reached. Check your internet "
                                        "connection, then run it again."), body)
        self.assertEqual(last["detail"], body)
        self.assertIn("1 resume is ready", body)
        self.assertIn("Couldn't tailor", body)  # Which ones.
        self.assertNotIn("The first failure", body)  # The first line said why.

    def test_the_cause_is_what_stopped_most_of_them_and_the_latest_of_a_tie(self):
        for errors, wants in (((self.OVERLOADED, self.OFFLINE, self.OFFLINE), "Claude couldn't be reached"),
                              ((self.OFFLINE, self.OFFLINE, self.OVERLOADED), "Claude couldn't be reached"),
                              (("Something odd", self.OFFLINE, self.OVERLOADED), "Claude was overloaded")):
            with self.subTest(wants):
                self.assertIn(wants, whyfailed.lost(3, 4, "draft", "written", list(errors))["line"])

    def test_one_lost_reads_as_one_and_an_unknown_cause_keeps_what_claude_said(self):
        found = whyfailed.lost(1, 2, "draft", "written", ["Claude stopped with an error: Something odd"])
        self.assertEqual(found["line"], "1 of 2 drafts couldn't be written: Claude stopped with an error.")
        self.assertEqual(whyfailed.lost(1, 1, "draft", "written", [self.OFFLINE])["line"],
                         "1 draft couldn't be written: Claude couldn't be reached.")
        self.writes_then("Something odd")
        self.run_it()
        self.assertIn("The first failure: Claude stopped with an error: Something odd.", self.state()["briefing"]["body"])

    def test_postings_that_couldnt_be_judged_are_said_so_too(self):
        self.conn.execute("UPDATE jobs SET status = 'passed' WHERE status = 'shortlisted'")
        for n in range(2):
            self.add(source_id=f"n{n}", company=f"New{n}", title="Principal Firmware Engineer", score=90, description="Firmware.")
        self.conn.commit()
        self.claude_says({"fit": "skip", "reason": "No."}, self.OVERLOADED)
        self.run_it()
        self.assertIn("1 of 2 postings couldn't be judged: Claude was overloaded.", self.state()["briefing"]["body"].splitlines()[0])

    def test_a_run_that_lost_nothing_opens_as_before(self):
        self.writes_then(None)
        self.run_it()
        self.assertNotIn("couldn't", self.state()["briefing"]["body"])
        self.assertNotIn("lost", self.state()["briefing"])

    def test_a_batch_opens_with_it_too(self):
        self.writes_then(self.OFFLINE)
        ok, last = self.run_it(tasks.TAILOR)
        self.assertTrue(ok)
        self.assertTrue(last["detail"].startswith("3 of 4 drafts couldn't be written: Claude couldn't be reached."), last["detail"])
        self.assertNotIn("The first failure", last["detail"])

    def test_the_page_marks_it_and_still_does_once_the_report_is_out_of_date(self):
        self.writes_then(self.OFFLINE)
        self.run_it()

        def look(page, dialogs):
            page.wait_for_selector("#briefing .callout")
            fresh = page.text_content("#briefing .callout"), page.text_content("#briefing")
            ready = self.conn.execute("SELECT id FROM jobs WHERE status = 'ready'").fetchone()[0]
            self.conn.execute("UPDATE jobs SET status = 'passed' WHERE id = ?", (ready,))
            self.conn.commit()
            page.evaluate("refresh()")
            page.wait_for_selector("#briefing .stale-report")
            return fresh, page.text_content("#briefing .callout")
        (callout, whole), stale = self.on_page(look, "#orders")
        self.assertEqual(callout, "3 of 4 drafts couldn't be written: Claude couldn't be reached."
                                  "Check your internet connection, then run it again.")
        self.assertEqual(whole.count("couldn't be written"), 1)
        self.assertIn("1 resume is ready", whole)
        self.assertEqual(stale, callout)


class HealthHint(FailedRun):
    def test_the_health_check_says_the_cause_not_always_to_sign_in(self):
        for said, wants, never in ((self.OVERLOADED, "Claude was overloaded", "signed in"), (SIGNED_OUT, "isn't signed in", "overloaded")):
            with self.subTest(said):
                self.conn.execute("DELETE FROM claude_runs")
                self.conn.execute("DELETE FROM tasks")
                self.claude_says(said)
                self.run_it()
                check = next(c for c in health.report(self.conn, CFG)["checks"] if c["id"] == "claude")
                self.assertIn(wants, check["detail"])
                self.assertNotIn(never, check["detail"])

    def health(self):
        return next(c for c in health.report(self.conn, CFG)["checks"] if c["id"] == "claude")

    def test_a_runs_own_failures_name_it_and_later_ones_dont(self):
        # The pop-up says a failed run's own calls once, with the run, so it needs to know whose they are (#618).
        self.claude_says(self.OVERLOADED)
        _, last = self.run_it()
        self.assertEqual(self.health()["task"], last["id"])
        self.one_job(3, self.OVERLOADED)
        check = self.health()
        self.assertIsNone(check["task"])
        self.assertEqual(check["state"], health.FAIL)

    def test_a_call_for_one_job_says_its_own_cause(self):
        # Each after nothing else, and a step for a run on one job: no next daily run picks it up (#618).
        for said, wants, never in (
                (self.OVERLOADED, "The last 3 calls to Claude failed: Claude was overloaded. Run it again later.", "signed in"),
                ("Unable to connect to API (ENOTFOUND)", "Claude couldn't be reached. Check your internet connection", "signed in"),
                ("5-hour limit reached ∙ resets 3pm", "Claude says it resets 3pm. Run it again after that.", "next run"),
                (SIGNED_OUT, "isn't signed in. Sign in to Claude, under Act now on To do, then run it again.", "overloaded"),
                ("Something odd", "Claude stopped with an error.", "signed in")):
            with self.subTest(said):
                self.conn.execute("DELETE FROM claude_runs")
                self.one_job(3, said)
                detail = self.health()["detail"]
                self.assertIn(wants, detail)
                self.assertNotIn(never, detail)
                self.assertNotIn("next run", detail)

    def test_an_answer_that_was_no_use_isnt_put_down_to_a_sign_in(self):
        self.claude_says({"result": "Sorry, no."})
        for _ in range(3):
            claude_code.mark_failed(self.conn, claude_code.ask(self.conn, self.job, "refresh", ["claude"], "Hi", self.root, 600, 10))
        self.assertIn("Claude answered, but not with what was asked for.", self.health()["detail"])
        self.assertNotIn("signed in", self.health()["detail"])

    def test_calls_from_before_the_cause_was_kept_still_say_where_to_look(self):
        self.one_job(3, self.OVERLOADED)
        self.conn.execute("UPDATE claude_runs SET why = NULL")
        self.assertIn("Settings › Claude Code says whether it's signed in", self.health()["detail"])


class FailedOnThePage(OnThePage, FailedRun):
    def failed_page(self, look):
        self.claude_says(self.OVERLOADED)
        self.run_it()
        return self.on_page(look, "#orders")

    def test_an_open_detail_stays_open_as_the_page_draws_itself_again(self):
        def look(page, dialogs):
            page.wait_for_selector("#briefing .failed-report summary")
            shut = page.is_hidden("#briefing details p")
            page.click("#briefing .failed-report summary")
            page.evaluate("async () => { document.querySelector('#briefing summary').dataset.old = '1'; await refresh(); }")
            page.wait_for_selector("#briefing summary:not([data-old])")
            return (page.text_content("#briefing strong"), shut, page.is_visible("#briefing details p"),
                    page.evaluate("document.activeElement === document.querySelector('#briefing summary')"))
        line, shut, still_open, focused = self.failed_page(look)
        self.assertRegex(line, r"^The run failed at .*M: Claude was overloaded\. Nothing was lost\.$")
        self.assertTrue(shut)
        self.assertTrue(still_open)
        self.assertTrue(focused)

    def test_the_pop_up_says_a_runs_own_failures_once_and_later_ones_too(self):
        def look(page, dialogs):
            page.click("#status")
            page.wait_for_selector("#status-pop:not([hidden])")
            own = page.text_content("#runs"), page.text_content("#health"), page.text_content("#status")
            self.one_job(3, self.OVERLOADED)
            page.evaluate("refresh()")
            page.wait_for_function("() => document.getElementById('health').textContent.includes('Claude calls')")
            return own, (page.text_content("#runs"), page.text_content("#health"), page.text_content("#status"))
        (runs, checks, status), (_, later, later_status) = self.failed_page(look)
        self.assertEqual(runs.count("Claude was overloaded"), 1)
        self.assertNotIn("Claude calls", checks)
        self.assertIn("calls to Claude failed: Claude was overloaded. Run it again later.", later)
        self.assertNotIn("signed in", later)
        self.assertNotEqual(status, later_status)  # It counts as a problem of its own.


class SettingsThatCantBeRead(FailedRun):
    """search.toml broken by an edit, and a run that finds out once it's claimed (#671): it left itself going for most of
    an hour, so the next one said a run was already going."""

    BROKEN = store.ConfigError("profile/search.toml: line 3 can't be read.")

    def command(self, *argv, reads):
        out = io.StringIO()
        with mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(self.root / "t.db")), \
                mock.patch.object(cli, "load_config", side_effect=reads), mock.patch.object(tasks, "not_ready", return_value=None), \
                mock.patch.object(cli, "_on_terminal", return_value=False), mock.patch.object(cli, "_held", return_value=False), \
                mock.patch.object(daily, "find_claude", return_value="claude"), contextlib.redirect_stdout(out):
            try:
                cli.main([str(arg) for arg in argv])
            except SystemExit as stopped:
                return stopped.code, out.getvalue()
        return 0, out.getvalue()

    def test_the_run_failed_and_says_why_and_the_next_one_starts(self):
        self.conn.commit()
        for broken in (self.BROKEN, SystemExit("There's no profile/search.toml."), PermissionError(13, "Permission denied", "search.toml")):
            with self.subTest(type(broken).__name__):
                code, said = self.command("run", reads=broken)
                run = tasks.latest(self.conn)[tasks.CLAUDE]
                self.assertEqual((run["state"], bool(run["finished_at"])), ("failed", True))
                self.assertIn("search.toml", run["detail"])
                self.assertEqual(code, 1)
                self.assertIn("search.toml", said)
                self.assertIsNone(tasks.refusal(self.conn, tasks.SWEEP))
                self.assertIsNone(tasks.going(self.conn))
        self.claude_says("Not logged in")
        code, said = self.command("run", reads=lambda: CFG)
        self.assertNotIn("already going", said)

    def test_a_worker_the_dashboard_started_does_the_same(self):
        task = tasks.begin(self.conn, tasks.SWEEP)
        code, _said = self.command("task", task, "--worker", reads=self.BROKEN)
        self.assertEqual(code, 1)
        run = tasks.latest(self.conn)[tasks.SWEEP]
        self.assertEqual((run["state"], run["detail"]), ("failed", str(self.BROKEN)))

    def test_a_run_claimed_here_has_its_process_from_the_start(self):
        # Killed before it has done anything, it's known to be gone at once, not after its time limit.
        with mock.patch.object(tasks, "run_claimed", return_value=True) as ran, mock.patch.object(tasks, "result", return_value=""):
            self.command("run", reads=lambda: CFG)
        row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (ran.call_args.args[2],)).fetchone()
        self.assertEqual((int(row["pid"]), row["pid_started"]), (os.getpid(), launch.process_started(os.getpid())))
        self.assertEqual(tasks.latest(self.conn)[tasks.CLAUDE]["state"], "running")
        with mock.patch.object(launch, "process_started", return_value=None):
            self.assertEqual(tasks.latest(self.conn)[tasks.CLAUDE]["state"], "failed")


if __name__ == "__main__":
    unittest.main()
