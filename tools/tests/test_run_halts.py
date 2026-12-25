"""What nothing asked of Claude later gets past, such as a plan's limit, stops a run at its first call: the rest wait, no
timeline fills with it, and it uses up none of your own limit on calls (#781). A busy Claude stops nothing."""
import json
import subprocess
import unittest
import unittest.mock as mock

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.
from support import CFG

from pyrite import calllimit, claude_code, daily, skillage, store, tasks, whyfailed
from test_run_failed import FAMILIES, FailedRun

CAUSES = {"signin": "Not logged in · Please run /login", "limit": "Claude usage limit reached. Your limit will reset at 3pm",
          "credit": "Credit balance is too low", "model": "There's an issue with the selected model (opuss). It may not exist or you may "
          "not have access to it. Run --model to pick a different model."}
STRONG = {"fit": "strong", "reason": "Firmware."}


class Halted(FailedRun):
    """Six postings waiting, and one draft."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = first_seen WHERE id = ?", (self.job,))
        self.postings += [self.add(source_id=f"q{n}", company=f"Late{n}", title="Principal Firmware Engineer", score=70 - n,
                                   description="We need firmware people.") for n in range(4)]
        self.draft_job = self.add(source_id="d", company="Waiting", title="Principal Firmware Engineer", score=60, status="shortlisted",
                                  fit="strong", description="We need firmware people.")
        self.conn.commit()
        self.cfg = {**CFG, "run": {**CFG["run"], "triage_per_day": 6, "tailor_per_day": 6}}

    def claude_says(self, *replies):
        """As FailedRun's, and an exception is raised as Popen would. `self.calls` counts the calls."""
        left, self.calls = list(replies), 0

        def fake(cmd, input=None, **kw):
            self.calls += 1
            reply = left.pop(0) if len(left) > 1 else left[0]
            if isinstance(reply, Exception):
                raise reply
            if not isinstance(reply, dict):
                return subprocess.CompletedProcess(cmd, 1, stdout=reply, stderr="")
            if "--allowedTools" in cmd:
                path = cmd[cmd.index("--allowedTools") + 1].split("Edit(./")[1].split(")")[0]
                (self.root / path).write_text(self.draft, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(reply), stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def go(self, kind=tasks.CLAUDE, cfg=None):
        task = tasks.begin(self.conn, kind)
        with mock.patch.object(daily, "find_claude", return_value="claude"):
            ok = tasks.run(self.conn, cfg or self.cfg, task)
        return ok, tasks.latest(self.conn)[kind]

    def failures(self):
        return self.conn.execute("SELECT COUNT(*) FROM events WHERE kind IN ('triage_failed', 'tailor_failed')").fetchone()[0]

    def test_each_cause_on_the_first_call_makes_one_call_and_the_rest_wait(self):
        for cause, said in {**CAUSES, "missing": FileNotFoundError("claude")}.items():
            with self.subTest(cause):
                self.claude_says(said)
                ok, last = self.go()
                self.assertFalse(ok)
                self.assertEqual((self.calls, last["problem"]["cause"]), (1, cause))
                self.assertLessEqual(self.failures(), 1)
                self.assertIn("5 postings to judge and 1 draft wait for the next run.", last["problem"]["detail"])
                self.assertIn("Nothing was lost.", last["problem"]["line"])
                self.assertEqual(calllimit.week_used(self.conn), 0)
                self.assertEqual({store.get_job(self.conn, job)["status"] for job in self.postings}, {"new"})

    def test_a_cause_that_comes_after_some_work_keeps_it_in_the_report(self):
        self.claude_says(STRONG, STRONG, CAUSES["limit"])
        ok, last = self.go()
        self.assertFalse(ok)
        self.assertEqual(self.calls, 3)
        self.assertIn("What it did before that is kept.", last["problem"]["line"])
        self.assertIn("Judged 2 new postings: 2 strong", last["problem"]["detail"])
        self.assertIn("3 postings to judge and 3 drafts wait for the next run.", last["problem"]["detail"])
        self.assertEqual(calllimit.week_used(self.conn), 2)

    def test_a_batch_stops_at_it_too_and_names_only_the_draft_it_asked_for(self):
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE status = 'new'")
        self.conn.commit()
        self.claude_says(CAUSES["credit"])
        ok, last = self.go(tasks.TAILOR)
        self.assertFalse(ok)
        self.assertEqual((self.calls, self.failures()), (1, 0))
        self.assertIn("1 not written since Claude failed (Firm0", last["problem"]["detail"])
        self.assertIn("6 wait for the next run", last["problem"]["detail"])

    def test_a_cause_that_can_clear_in_minutes_stops_nothing_and_counts(self):
        self.claude_says("API Error: 529 overloaded")
        self.go()
        self.assertEqual(self.calls, 7)
        self.assertEqual(calllimit.week_used(self.conn), 7)

    def test_one_that_used_some_of_the_plan_first_counts(self):
        said = json.dumps({"type": "result", "is_error": True, "result": "You've hit your limit · resets 3pm",
                           "usage": {"input_tokens": 900, "output_tokens": 20}})
        with self.assertRaises(claude_code.CantGoOn), \
                mock.patch.object(claude_code, "run_process", return_value=subprocess.CompletedProcess([], 1, stdout=said, stderr="")):
            claude_code.ask(self.conn, self.job, "triage", ["claude"], "Hi", self.root, 600, 10)
        self.assertEqual(calllimit.week_used(self.conn), 1)

    def test_mornings_at_the_plans_limit_leave_your_own_weekly_limit_alone(self):
        cfg = {**self.cfg, "run": {**self.cfg["run"], "max_calls_week": 3}}
        for _ in range(5):
            self.claude_says(CAUSES["limit"])
            self.go(cfg=cfg)
        self.assertEqual((calllimit.week_used(self.conn), calllimit.until(self.conn, cfg)), (0, ""))
        budget = calllimit.Budget(self.conn, cfg, daily.RUN_KINDS)
        self.assertEqual((budget.skipped(), budget.used()), ("", 0))

    def test_every_wording_of_each_cause_is_kept_from_the_count(self):
        # Kept as the cause's own words, which rows from before this have too.
        for cause, wordings in FAMILIES.items():
            for said in filter(None, wordings):
                with self.subTest(said):
                    self.conn.execute("DELETE FROM claude_runs")
                    claude_code.record(self.conn, None, "triage", {}, 1, ok=False, said=said)
                    self.assertEqual(calllimit.week_used(self.conn), 0 if cause in whyfailed.STOPS else 1)

    def test_a_skill_look_up_only_its_own_model_fails_leaves_the_run_going(self):
        cfg = {**self.cfg, "skills": {"research": True}}
        for said, calls in ((CAUSES["credit"], 0), ("Claude Code doesn't know the model “opuss”", 7), ("Opus limit reached ∙ resets 3pm", 7)):
            with self.subTest(said), mock.patch.object(skillage, "waiting_to_research", return_value=["rust"]), \
                    mock.patch.object(skillage, "research", side_effect=claude_code.ClaudeFailed(said)):
                self.claude_says("API Error: 529 overloaded")
                self.go(cfg=cfg)
                self.assertEqual(self.calls, calls)


if __name__ == "__main__":
    unittest.main()
