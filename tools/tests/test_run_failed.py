"""A run that failed says so first, in one line: when, why and that nothing was lost, then a next step that fits the
cause (#600). The long detail is said once, folded, under the field report."""
import json
import re
import subprocess
import unittest
import unittest.mock as mock
from datetime import datetime

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG, ClaudeRun

from pyrite import claude_code, daily, health, server, store, tasks, whyfailed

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

    def test_a_signed_out_claude_says_to_sign_in_with_the_command(self):
        found = whyfailed.outcome(claude_code.sign_in_help("/opt/claude"), SEVEN)
        self.assertEqual(found["line"], "The run failed at 7:00 AM: Claude Code isn't signed in. Nothing was lost.")
        self.assertIn("/opt/claude auth login", found["next"])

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

    def state(self):
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(server, "IS_EXAMPLE", False):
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
        failed = self.state()["briefing"]["failed"]
        self.assertRegex(failed["line"], r"^The run failed at .*M: Claude Code isn't signed in\. Nothing was lost\.$")
        self.assertIn("claude auth login", failed["next"])
        self.assertIn("2 postings", failed["detail"])
        self.assertIn("auth login", last["detail"])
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


class OnThePage(unittest.TestCase):
    def test_the_page_folds_the_detail_and_the_pop_up_doesnt_repeat_it(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        report = app[app.index("function renderBriefing("):app.index("// Checking again rebuilds the documents")]
        self.assertIn("b.failed", report)
        self.assertIn("failed-report", report)
        self.assertIn("refillFold(", report)  # An open fold stays open when the page draws itself again.
        runs = app[app.index("function renderRuns("):app.index("// Each run's question and what it does")]
        self.assertIn("failedSaid(task)", runs)
        self.assertIn("saidAbove", app[app.index("function renderHealth("):app.index("function renderLetterKeys(")])
        ended = app[app.index("function runEnded("):app.index("// An interview prep brief written")]
        self.assertIn("failedSaid(task)", ended)


if __name__ == "__main__":
    unittest.main()
