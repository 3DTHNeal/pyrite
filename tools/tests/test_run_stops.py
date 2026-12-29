"""What stops a writing run before it's done, and what its report says it left (#778, #780): a change to what a draft is
judged by stops it, no other file or setting does, and a run that ends early never says nothing was waiting."""
import json
import shutil
import subprocess
import time
import unittest.mock as mock

import support
from support import CFG, CONFIDENTIAL, ClaudeRun

from pyrite import checks, claude_code, daily, generic, notices, store, tasks

STRONG = '{"fit": "strong", "reason": "Firmware is the core of it."}'
MY_ROLES = "\n## My roles\n\n### Firmware lead\n\n- **Lead:** Test rigs\n"


class Runs(ClaudeRun):
    """Three postings to judge, and a stand-in for Claude that calls `meanwhile` with each call's number and kind."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET status = 'applied' WHERE id = ?", (self.job,))  # Out of the way of the queue.
        self.postings = [self.add(source_id=f"p{n}", company=f"Firm{n}", title="Principal Firmware Engineer", score=80 - n,
                                  description="We need firmware people.") for n in range(3)]
        self.conn.commit()
        self.cfg = {**CFG, "run": {**CFG["run"], "triage_per_day": 6, "tailor_per_day": 6}}
        self.asked, self.passed = [], 0.0  # `passed` is how far the run's clock has been moved on, in seconds.
        real = time.monotonic
        patcher = mock.patch.object(time, "monotonic", side_effect=lambda: real() + self.passed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def claude_says(self, meanwhile=lambda kind, n: None, drafts=None):
        drafts = iter(drafts if drafts is not None else [self.draft] * 20)

        def fake(cmd, input=None, **kw):
            kind = "tailor" if "--allowedTools" in cmd else "triage"
            self.asked.append(kind)
            if kind == "tailor":
                allowed = cmd[cmd.index("--allowedTools") + 1]
                (self.root / allowed.split("Edit(./")[1].split(")")[0]).write_text(next(drafts), encoding="utf-8")
            failed = meanwhile(kind, self.asked.count(kind))  # What Claude stops with, if it's to fail.
            if failed:
                return subprocess.CompletedProcess(cmd, 1, stdout=failed, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="Pitched it at firmware." if kind == "tailor" else STRONG, stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_it(self):
        return daily.run(self.conn, self.cfg, claude="claude")

    def statuses(self):
        return [store.get_job(self.conn, job)["status"] for job in self.postings]

    def report(self):
        row = self.conn.execute("SELECT body, named FROM briefings ORDER BY id DESC").fetchone()
        return (row["body"], json.loads(row["named"])) if row else (None, None)

    def edit(self, name, change):
        path = self.root / "profile" / name
        path.write_text(change(path.read_text(encoding="utf-8") if path.exists() else ""), encoding="utf-8")


# Files and settings no draft is judged by, each as (what it is, the file under profile/, what the save does to it).
HARMLESS = (
    ("a notification setting", "search.toml", lambda text: text + "\n[notifications]\nready = false\n"),
    ("how many postings are judged a day", "search.toml", lambda text: text.replace("triage_per_day = ", "triage_per_day = 1")),
    ("a comment and the order of a line", "search.toml", lambda text: "# My search\n" + text),
    ("a Mac's folder settings", ".DS_Store", lambda _: "Bud1"),
    ("a vim swap file", ".facts.md.swp", lambda _: "b0VIM"),
    ("a Word lock file", "~$facts.md", lambda _: "owner"),
    ("the copy from before a save", "facts.previous.md", lambda _: "old"),
    ("a note of yours", "ideas.md", lambda _: "Ask about the lab."),
    ("the Workday sheet", "workday-paste.md", lambda text: text + "\nPhone\n"),
    ("a role's picks on My roles", "run-notes.md", lambda text: text + MY_ROLES),
    ("the AI usage review, for a job that asks for no AI", "ai-usage/review.md", lambda text: text + "\n"),
)
# What a draft is judged by, or written from.
HARMFUL = (
    ("a fact", "facts.md", lambda text: text + "\n- Shipped a fleet dashboard.\n"),
    ("an approved term", "approved-terms.txt", lambda text: text + "\nZanzibarScript\n"),
    ("the resume headings are matched to", "resume.md", lambda text: text + "\n- One more.\n"),
    ("the run notes", "run-notes.md", lambda text: "Lead with the firmware.\n" + text),
    ("a pattern under [guard]", "search.toml", lambda text: text.replace("forbidden = [", "forbidden = ['Quillfish', ")),
    ("the name a resume opens with", "search.toml", lambda text: text.replace(f"name = \"{CFG['candidate']['name']}\"", 'name = "Sam Ito"')
     .replace(f"name = '{CFG['candidate']['name']}'", "name = 'Sam Ito'")),
    ("a search.toml that can't be read any more", "search.toml", lambda text: text + "\n[[[\n"),
)


class WhatStopsARun(Runs):
    def test_a_file_or_setting_no_draft_is_judged_by_doesnt_stop_it(self):
        for what, name, change in HARMLESS:
            with self.subTest(what):
                before = claude_code.profile_snapshot(self.root)
                kept = {path: path.read_bytes() for path in (self.root / "profile").rglob("*") if path.is_file()}
                self.edit(name, change)
                self.assertNotEqual({path: path.read_bytes() for path in (self.root / "profile").rglob("*") if path.is_file()}, kept)
                self.assertEqual(claude_code.profile_changes(before, claude_code.profile_snapshot(self.root, like=before)), [])

    def test_what_a_draft_is_judged_by_does(self):
        for what, name, change in HARMFUL:
            with self.subTest(what):
                path = self.root / "profile" / name
                was = path.read_bytes()
                before = claude_code.profile_snapshot(self.root)
                self.edit(name, change)
                self.assertNotEqual(path.read_bytes(), was)
                self.assertEqual(claude_code.profile_changes(before, claude_code.profile_snapshot(self.root, like=before)), [f"profile/{name}"])
                path.unlink()
                self.assertEqual(claude_code.profile_changes(before, claude_code.profile_snapshot(self.root, like=before)), [f"profile/{name}"])
                path.write_bytes(was)

    def test_every_source_a_verdict_seals_is_one_that_stops_a_run(self):
        # The seal's list and this one mustn't part: what outdates a finished draft is what stops one being written.
        (self.root / "extra.md").write_text("- Ran the lab.\n", encoding="utf-8")
        self.edit("search.toml", lambda text: text.replace("approved_sources = [", "approved_sources = [\n  'extra.md',\n  'profile/gone.md',"))
        cfg = store.read_config(self.root / "profile" / "search.toml")
        with checks.judged_in(self.root):
            sealed = set(checks.source_fingerprints(cfg)) - {checks.GUARD_KEY, *checks.OF_THE_CHECK}
        self.assertLess({"extra.md", "profile/gone.md"}, sealed)
        before = claude_code.profile_snapshot(self.root)
        self.assertLessEqual(sealed, set(before))
        (self.root / "extra.md").write_text("- Ran the lab for ten years.\n", encoding="utf-8")
        (self.root / "profile" / "gone.md").write_text("- Back.\n", encoding="utf-8")
        self.assertEqual(claude_code.profile_changes(before, claude_code.profile_snapshot(self.root, like=before)), ["extra.md", "profile/gone.md"])

    def test_the_ai_usage_review_stops_only_a_draft_it_is_a_source_for(self):
        before = claude_code.profile_snapshot(self.root, ai=True)
        (self.root / "profile" / "ai-usage" / "hidden.json").write_text('{"hidden": ["a"]}', encoding="utf-8")
        self.assertEqual(claude_code.profile_changes(before, claude_code.profile_snapshot(self.root, like=before)),
                         ["profile/ai-usage/hidden.json"])

        def hide(kind, n):
            if kind == "tailor":
                (self.root / "profile" / "ai-usage" / "hidden.json").write_text(f'{{"hidden": ["b{n}"]}}', encoding="utf-8")
        self.claude_says(hide)
        self.run_it()
        self.assertEqual(self.statuses(), ["ready"] * 3)
        self.postings = [self.add(source_id="ai", company="Quill", title="AI Engineer", score=90, description="You will build with LLMs daily.")]
        self.conn.commit()
        with self.assertRaises(daily.ProfileChanged):
            self.run_it()

    def test_a_run_goes_on_through_a_setting_a_swap_file_and_a_folder_opened(self):
        def busy(kind, n):
            if kind == "tailor":
                for name, change in ((".DS_Store", lambda _: str(n)), (".facts.md.swp", lambda _: str(n)),
                                     ("search.toml", lambda text: text + f"\n[notifications{n}]\nready = false\n")):
                    self.edit(name, change)
        self.claude_says(busy)
        said = self.run_it()
        self.assertEqual(self.statuses(), ["ready"] * 3)
        self.assertIn("3 resumes are ready", said)

    def test_a_generic_resume_goes_on_too_and_still_stops_for_a_fact(self):
        self.claude_says(lambda kind, n: self.edit(".DS_Store", lambda _: "Bud1"))
        self.assertTrue(generic.write(self.conn, self.cfg, None, "claude", time.monotonic() + 3600)["ok"])
        self.claude_says(lambda kind, n: self.edit("facts.md", lambda text: text + "\n- Led 40 people.\n"))
        with self.assertRaises(daily.ProfileChanged):
            generic.write(self.conn, self.cfg, None, "claude", time.monotonic() + 3600)

    def test_a_changed_fact_stops_the_run_and_its_report_says_what_it_did(self):
        def second(kind, n):
            if (kind, n) == ("tailor", 2):
                self.edit("facts.md", lambda text: text + "\n- Shipped a fleet dashboard.\n")
        self.claude_says(second)
        task = tasks.begin(self.conn, tasks.CLAUDE)
        with mock.patch.object(daily, "find_claude", return_value="claude"), mock.patch.object(notices, "after_task"):
            self.assertFalse(tasks.run(self.conn, self.cfg, task))
        # The status line still offers to say the change was yours.
        self.assertEqual(tasks.latest(self.conn)[tasks.CLAUDE]["problem"]["kind"], claude_code.PROFILE_CHANGED)
        self.assertEqual(self.statuses(), ["ready", "shortlisted", "shortlisted"])
        body, named = self.report()
        self.assertTrue(body.startswith("profile/facts.md changed while Claude was writing the Firm1 draft, so the run stopped and that "
                                        "draft went back as it was; 2 drafts wait for the next run."), body)
        self.assertIn("Judged 3 new postings: 3 strong", body)
        self.assertIn("1 resume is ready: Firm0 (Principal Firmware Engineer).", body)
        self.assertNotIn("Nothing was waiting", body)
        self.assertEqual(named["jobs"], {str(self.postings[0]): "ready"})
        self.assertIn("1 draft ready", named["said"])

    def test_a_batch_stopped_by_a_changed_fact_says_what_it_did_too(self):
        for job in self.postings:
            store.set_status(self.conn, job, "shortlisted")
        self.conn.commit()

        def second(kind, n):
            if (kind, n) == ("tailor", 2):
                self.edit("facts.md", lambda text: text + "\n- Shipped a fleet dashboard.\n")
        self.claude_says(second)
        task = tasks.begin(self.conn, tasks.TAILOR)
        with mock.patch.object(daily, "find_claude", return_value="claude"), mock.patch.object(notices, "after_task"):
            self.assertFalse(tasks.run(self.conn, self.cfg, task))
        found = tasks.latest(self.conn)[tasks.TAILOR]
        self.assertEqual(found["problem"]["kind"], claude_code.PROFILE_CHANGED)
        self.assertTrue(found["detail"].startswith("profile/facts.md changed while Claude was writing"), found["detail"])
        self.assertIn("If you made this change, say so.", found["detail"])
        self.assertIn("Tailored 1 of 3 waiting drafts: 1 ready, 2 wait for the next run.", found["detail"])

    def test_a_draft_that_had_passed_when_a_fact_changed_is_reported_ready(self):
        # The change comes while Claude clears the passing draft's warnings, so that draft goes back and stands.
        dashed = self.draft + "\n- Cut the build \u2014 and the wait.\n"
        self.claude_says(lambda kind, n: self.edit("facts.md", lambda text: text + "\n- Led 40 people.\n") if (kind, n) == ("tailor", 2) else None,
                         drafts=[dashed, self.draft])
        with self.assertRaises(daily.ProfileChanged):
            self.run_it()
        self.assertEqual(self.statuses(), ["ready", "shortlisted", "shortlisted"])
        body, named = self.report()
        self.assertIn("1 resume is ready: Firm0", body)
        self.assertIn("; 2 drafts wait for the next run.", body)
        self.assertEqual(list(named["jobs"]), [str(self.postings[0])])

    def test_a_fact_bank_that_cant_be_read_any_more_leaves_a_report_too(self):
        def saved_as_utf16(kind, n):
            if (kind, n) == ("tailor", 2):
                path = self.root / "profile" / "facts.md"
                path.write_bytes(path.read_text(encoding="utf-8").encode("utf-16"))
        self.claude_says(saved_as_utf16)
        with self.assertRaises((daily.ProfileChanged, store.UnreadableFile)):
            self.run_it()
        self.assertIn("1 resume is ready: Firm0", self.report()[0])
        shutil.copy(support.WORKSPACE / "profile" / "facts.md", self.root / "profile" / "facts.md")

        real = store.source_bytes

        def locked(path):
            if path.name == "facts.md" and self.asked.count("tailor") >= 4:
                raise store.unreadable(path, PermissionError(13, "in use"))
            return real(path)
        self.claude_says()
        with mock.patch.object(store, "source_bytes", side_effect=locked), mock.patch.object(checks, "source_bytes", side_effect=locked), \
                self.assertRaises(store.UnreadableFile):
            self.run_it()
        body, _ = self.report()
        self.assertIn("facts.md can't be read", body)
        self.assertIn("1 resume is ready: Firm1", body)
        self.assertIn("1 draft waits for the next run", body)


class OutOfTime(Runs):
    """The run's two hours are up at one point or another. Nothing here waits: the clock is moved."""
    UP = "Stopped after 2 hours, the longest a run may take; "

    def late(self, kind, n):
        def pass_time(now_kind, now_n):
            if (now_kind, now_n) == (kind, n):
                self.passed += daily.TIME_LIMIT_MINUTES * 60
        return pass_time

    def says_what_waits(self, said, waits):
        self.assertTrue(said.startswith(self.UP + waits), said)
        self.assertNotIn("Nothing was waiting", said)
        self.assertNotIn("couldn't be judged", said)
        self.assertNotIn("Claude failed", said)
        self.assertTrue(self.report()[1]["said"].startswith("Stopped after 2 hours"), self.report()[1]["said"])

    def test_while_judging(self):
        self.claude_says(self.late("triage", 2))
        said = self.run_it()
        self.assertEqual(self.asked, ["triage"] * 2)
        self.says_what_waits(said, "1 posting to judge and 2 drafts wait for the next run.")
        self.assertIn("Judged 2 new postings", said)

    def test_before_anything_was_judged_doesnt_say_there_was_nothing_to_judge(self):
        self.claude_says()
        self.passed = 0.0
        with mock.patch.object(daily, "_say_no_text", side_effect=lambda *_: self.late("x", 1)("x", 1)):
            said = self.run_it()
        self.assertEqual(self.asked, [])
        self.says_what_waits(said, "3 postings to judge wait for the next run.")
        self.assertNotIn("No new postings to judge", said)

    def test_between_drafts(self):
        self.claude_says(self.late("tailor", 1))
        said = self.run_it()
        self.assertEqual(self.asked.count("tailor"), 1)
        self.says_what_waits(said, "2 drafts wait for the next run.")
        self.assertIn("1 resume is ready: Firm0", said)

    def test_between_tries(self):
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 1), drafts=[bad])
        said = self.run_it()
        self.assertEqual(self.statuses(), ["needs_fix", "shortlisted", "shortlisted"])
        self.says_what_waits(said, "3 drafts wait for the next run.")
        # The next run tries it again, so it isn't one to fix by hand, and its timeline says why it stopped.
        self.assertNotIn("Blocked by the assay: Firm0", said)
        self.assertIn("Firm0", said)
        events = {row["kind"]: row["detail"] for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ?", (self.postings[0],))}
        self.assertIn("before try 2 of 3", events[daily.LIMIT_CUT])

    def test_a_call_the_clock_cut_short_isnt_claude_failing(self):
        for kind, waits in (("triage", "3 postings to judge wait"), ("tailor", "3 drafts wait")):
            with self.subTest(kind):
                self.passed, self.asked = 0.0, []

                def cut(now_kind, n, kind=kind):
                    if now_kind == kind:
                        self.passed += daily.TIME_LIMIT_MINUTES * 60
                        raise subprocess.TimeoutExpired("claude", 600)
                    if n == 3:
                        self.passed += daily.TIME_LIMIT_MINUTES * 60 - 600  # Ten minutes left for the first draft.
                if kind == "triage":
                    with mock.patch.object(daily, "TIME_LIMIT_MINUTES", 10):
                        self.claude_says(cut)
                        said = self.run_it()
                    self.assertTrue(said.startswith("Stopped after 10 minutes, the longest a run may take; 3 postings to judge wait"), said)
                else:
                    self.claude_says(cut)
                    said = self.run_it()
                    self.says_what_waits(said, waits)
                    self.assertEqual(self.statuses(), ["shortlisted"] * 3)
                self.assertNotIn("Claude failed", said)
                kinds = {row[0] for row in self.conn.execute("SELECT kind FROM events")}
                self.assertFalse({daily.TRIAGE_FAILED, daily.TAILOR_FAILED} & kinds)

    def test_a_call_that_took_its_own_fifteen_minutes_still_is(self):
        def slow(kind, n):
            raise subprocess.TimeoutExpired("claude", 900)
        self.claude_says(slow)
        with self.assertRaises(daily.RunFailed):
            self.run_it()
        self.assertIn("Claude hadn't finished after 15 minutes", self.report()[0])

    def test_a_third_try_that_ends_at_the_limit_is_blocked_not_left(self):
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 3), drafts=[bad] * 3)
        said = self.run_it()
        self.says_what_waits(said, "2 drafts wait for the next run.")
        self.assertIn("Blocked by the assay: Firm0", said)

    def test_a_run_with_time_left_says_nothing_of_it(self):
        self.claude_says()
        self.assertNotIn("Stopped after", self.run_it())

    def test_the_batch_counts_the_same_drafts(self):
        for job in self.postings:
            self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE id = ?", (job,))
        self.conn.commit()
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude_says(self.late("tailor", 2), drafts=[self.draft, bad])
        said = daily.tailor_batch(self.conn, self.cfg, claude="claude")
        self.assertIn("1 ready", said)
        self.assertIn("2 not reached before the time limit", said)
        self.assertNotIn("Claude failed", said)


class MovedByYou(Runs):
    """A job you pass, send or put back while a run is going is in none of the run's counts: it wasn't judged or written
    by the run, nor left over for the next."""

    def moves(self, kind, n, *which, to="passed"):
        def move(now_kind, now_n):
            if (now_kind, now_n) == (kind, n):
                for index in which:
                    store.set_status(self.conn, self.postings[index], to)
                self.conn.commit()
        return move

    def in_line(self):
        for job in self.postings:
            self.conn.execute("UPDATE jobs SET status = 'shortlisted', fit = 'strong' WHERE id = ?", (job,))
        self.conn.commit()

    def batch(self):
        return daily.tailor_batch(self.conn, self.cfg, claude="claude")

    def test_postings_you_passed_while_judging_arent_said_to_be_on_the_radar(self):
        # One as Claude judged it, one before its turn.
        self.claude_says(self.moves("triage", 1, 0, 1))
        said = self.run_it()
        self.assertEqual(self.asked, ["triage", "triage", "tailor"])
        self.assertIn("Judged 1 new posting: 1 strong", said)
        self.assertNotIn("couldn't be judged", said)
        self.assertNotIn("radar", said)
        self.assertIn("1 resume is ready: Firm2", said)

    def test_all_of_them_passed_leaves_no_count(self):
        self.claude_says(self.moves("triage", 1, 0, 1, 2))
        said = self.run_it()
        self.assertEqual(self.asked, ["triage"])
        self.assertNotIn("3 postings", said)
        self.assertNotIn("couldn't be judged", said)

    def test_one_you_moved_as_claude_failed_on_it_isnt_left_over_either(self):
        move = self.moves("triage", 1, 0)

        def fails(kind, n):
            move(kind, n)
            return "Something odd" if kind == "triage" and n < 3 else None
        self.claude_says(fails)
        said = self.run_it()
        self.assertIn("1 posting couldn't be judged, since Claude failed, and is still on the radar", said)
        self.assertIn("1 of 2 postings couldn't be judged", said)

    def test_a_batch_counts_the_drafts_you_left_in_line(self):
        for what, when, which, counted in (("before their turn", 1, (1, 2), "Tailored 1 of 1 waiting draft: 1 ready."),
                                           ("while Claude wrote it", 1, (0,), "Tailored 2 of 2 waiting drafts: 2 ready."),
                                           ("each way", 2, (1, 2), "Tailored 1 of 1 waiting draft: 1 ready."),
                                           ("every one", 1, (0, 1, 2), "Nothing is waiting to be tailored.")):
            with self.subTest(what):
                self.in_line()
                self.asked = []
                self.claude_says(self.moves("tailor", when, *which))
                self.assertIn(counted, self.batch())

    def test_one_you_sent_is_no_draft_that_waits(self):
        # Claude's sign-in goes on the first, so the batch stops. Of the two after it, only one waits.
        self.in_line()
        move = self.moves("tailor", 1, 1, to="applied")

        def signed_out(kind, n):
            move(kind, n)
            return "Not logged in · Please run /login"
        self.claude_says(signed_out)
        with self.assertRaises(daily.RunFailed) as caught:
            self.batch()
        self.assertIn("Tailored 0 of 2 waiting drafts: 1 not written since Claude failed (Firm0 (Principal Firmware Engineer)), "
                      "1 waits for the next run.", caught.exception.problem["detail"])
        self.in_line()
        self.asked = []
        self.conn.execute("UPDATE jobs SET applied_at = NULL")
        with self.assertRaises(daily.RunFailed) as caught:
            self.run_it()
        self.assertIn("1 draft waits for the next run", caught.exception.problem["detail"])

    def test_the_daily_run_names_no_draft_you_moved(self):
        self.in_line()
        self.claude_says(self.moves("tailor", 1, 0, 1))
        said = self.run_it()
        self.assertIn("1 resume is ready: Firm2", said)
        self.assertNotIn("Firm0", said)
        self.assertEqual(list(self.report()[1]["jobs"]), [str(self.postings[2])])
