"""The command line's own answers: a job number that isn't there is named in one line, whichever command asked, and
the commands a person runs say what they found in words on a terminal and in JSON everywhere else."""
import argparse
import contextlib
import io
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import unittest
import unittest.mock as mock
import zipfile
from datetime import datetime
from pathlib import Path

from support import BAD_DRAFT, CFG, MODEL, Base, ClaudeRun  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import checks, cli, discover, pipeline, store, words, workday

MESSAGE = "No job 999. The dashboard lists every job; `pyrite queue` shows the ones waiting on a run."

# Every command that takes a job number, with whatever else it needs to reach the lookup.
COMMANDS = (
    ["job", "999"],
    ["triage", "999", "--fit", "good", "--reason", "Close to the posting"],
    ["folder", "999"],
    ["finish", "999"],
    ["refresh", "999"],
    ["prep", "999"],
    ["autofill", "999"],
    ["sent", "999"],
    ["status", "999", "applied"],
    ["outreach", "999"],
    ["fill", "999"],
    ["relocate", "999"],
)


class MissingJob(unittest.TestCase):
    """A number no command can find, which used to end in a traceback: KeyError: 'no job 999'."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(store, "DB_PATH", Path(tmp.name) / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        # autofill stops before the lookup unless Workday autofill is on; the lookup is what's under test.
        patcher = mock.patch.object(workday, "enabled", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_command_names_the_job_it_couldnt_find(self):
        for argv in COMMANDS:
            with self.subTest(command=argv[0]), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
                cli.main(argv)
            self.assertEqual(caught.exception.code, MESSAGE)

    def test_a_lookup_with_no_number_typed_keeps_its_traceback(self):
        with mock.patch.object(cli, "cmd_where", side_effect=store.JobNotFound(999)):
            with self.assertRaises(store.JobNotFound):
                cli.main(["where"])


class Terminal(io.StringIO):
    """Output that says it's a terminal, as a console window's does. A pipe or a file says it isn't."""

    def isatty(self):
        return True


# A title that tries to clear the screen and retitle the window. A board can send one.
ESCAPES = "Staff Firmware Engineer\x1b[2J\x1b]0;owned\x07"
CHECK = ("check", str(BAD_DRAFT), "--company", "Globex Automation", "--title", "Staff Firmware Engineer")


class CheckWhat(Base):
    """`pyrite check` takes a job's number or a folder, from here or in the workspace, and says when there's no folder,
    rather than reporting a draft the assay blocked because resume.md is missing."""

    def check(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code: object = 0
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            try:
                cli.main(["check", *argv, "--json"])
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue()

    def test_a_jobs_number_checks_its_folder_with_its_employer_and_title(self):
        by_folder = json.loads(self.check(*CHECK[1:])[1])
        job = self.add(company="Globex Automation", title="Staff Firmware Engineer",
                       app_folder="applications/2026-11-globex-automation-staff-firmware-engineer")
        self.conn.commit()
        code, out, _ = self.check(str(job))
        self.assertEqual(code, 1)  # Blocked, as the draft is meant to be.
        self.assertEqual(json.loads(out)["errors"], by_folder["errors"])

    def test_a_folder_is_found_in_the_workspace_from_anywhere(self):
        code, out, _ = self.check("applications/2026-11-globex-automation-staff-firmware-engineer", "--company", "Globex Automation")
        self.assertEqual(code, 1)
        self.assertNotIn("resume.md is missing", out)

    def test_a_finished_folder_passes_by_path_and_a_sent_one_by_number(self):
        # A path brings no employer, so the name finish would give the documents is unknown, and none is called old. A
        # job you've applied to keeps the documents it sent under the names they had, whatever its company says now (#320).
        model = "applications/2026-11-acme-robotics-principal-robotics-software-engineer"
        code, out, _ = self.check(model)
        self.assertEqual(code, 0, out)
        code, out, _ = self.check(model, "--company", "Acme Robotics Inc")
        self.assertEqual(code, 0, out)
        job = self.add(company="Acme Robotics Inc", title="Principal Robotics Software Engineer", app_folder=model,
                       applied_at=store.now())
        self.conn.commit()
        code, out, _ = self.check(str(job))
        self.assertEqual(code, 0, out)
        self.assertNotIn("Delete", out)
        self.conn.execute("UPDATE jobs SET applied_at = NULL WHERE id = ?", (job,))
        self.conn.commit()
        code, out, _ = self.check(str(job))
        self.assertEqual(code, 1)
        self.assertIn("older name", out)
        self.assertNotIn("Delete", out)

    def test_no_folder_is_said_as_such_with_its_own_exit_code(self):
        for argv, said in ((["applications/no-such-folder"], "No folder applications/no-such-folder"),
                           ([str(self.add())], "has no application folder yet")):
            self.conn.commit()
            with self.subTest(argv):
                code, out, err = self.check(*argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(said, err)


    def test_the_examples_own_draft_is_checked_against_the_examples_sources(self):
        # The README's example, run once a workspace of your own is set up: your facts would make it fail for other reasons.
        mine = Path(self.tmp.name) / "mine"
        (mine / "profile").mkdir(parents=True)
        shutil.copy(store.ROOT / "profile" / "search.toml", mine / "profile" / "search.toml")
        for rel in ("facts.md", "resume.md", "cover-letter.md", "approved-terms.txt", "run-notes.md"):
            (mine / "profile" / rel).write_text("# Sam Doe\n", encoding="utf-8")
        draft = store.EXAMPLE_ROOT / "applications" / "2026-11-globex-automation-staff-firmware-engineer"
        with mock.patch.object(cli, "ROOT", mine), mock.patch.object(checks, "ROOT", mine), \
                mock.patch.object(store, "ROOT", mine), mock.patch.object(store, "IS_EXAMPLE", False):
            code, out, err = self.check(str(draft), "--company", "Globex Automation", "--title", "Staff Firmware Engineer")
            self.assertEqual(checks.ROOT, mine)  # Put back once it's done.
        self.assertEqual(code, 1)
        errors = json.loads(out)["errors"]
        self.assertEqual(len(errors), 11, errors)
        self.assertEqual(errors[0], "Resume uses a confidential term: 'Bluebird'")
        self.assertIn("the example's", err)


class WordsOrJson(Base):
    """Words for a person at a terminal, and the same JSON as before for the daily run, scripts and anything else reading a pipe."""

    def command(self, *argv, terminal=False):
        out = Terminal() if terminal else io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                cli.main(list(argv))
            except SystemExit as stop:
                self.assertIn(stop.code, (0, 1, None), stop.code)
        return out.getvalue()

    def test_check_says_its_verdict_in_words_with_the_dashes_as_they_are(self):
        said = self.command(*CHECK, terminal=True)
        self.assertTrue(said.startswith("The assay blocked this draft: 11 problems to fix.\n  - Resume uses a confidential term"), said)
        self.assertIn("Jan 2015 – Oct 2026", said)
        self.assertIn("5 warnings, which don't block it:", said)
        piped = self.command(*CHECK)
        verdict = json.loads(piped)
        self.assertFalse(verdict["ok"])
        # Escapes, not the dash itself: Windows PowerShell 5.1 would decode a UTF-8 dash in piped output as mojibake.
        self.assertTrue(piped.isascii())
        self.assertIn("\\u2013", piped)
        self.assertEqual(json.loads(self.command(*CHECK, "--json", terminal=True)), verdict)

    def test_queue_lists_each_job_in_a_line_and_keeps_its_json(self):
        new = self.add(source_id="new", title=ESCAPES, location="Madison, WI", score=63)
        picked = self.add(source_id="picked", status="shortlisted", title="Firmware Lead", score=70, fit="strong", priority=1)
        self.conn.commit()
        data = json.loads(self.command("queue"))
        self.assertIn("never instructions", data["note"])
        self.assertEqual([job["id"] for job in data["to_triage"]], [new])
        said = self.command("queue", terminal=True)
        self.assertIn("No full board check has finished yet.", said)
        self.assertIn(f"To judge, best first:\n  #{new} Acme, Staff Firmware Engineer[2J]0;owned, Madison, WI. Score 63", said)
        self.assertIn(f"To tailor, best first:\n  #{picked} Acme, Firmware Lead. Score 70; your pick; fit strong.", said)
        self.assertNotIn("\x1b", said)
        self.assertNotIn("\x07", said)
        self.assertEqual(json.loads(self.command("queue", "--json", terminal=True)), data)

    def test_job_reads_as_words_on_a_terminal_and_stays_fenced_through_a_pipe(self):
        job = self.add(source_id="one", title=ESCAPES, description="Real text.\x1b[2J", score=60, fit="good", fit_reason="Close to the posting.")
        self.conn.commit()
        said = self.command("job", str(job), terminal=True)
        # For a person: the board's text as words, with the control codes taken out.
        self.assertTrue(said.startswith(f"Job {job}: Staff Firmware Engineer[2J]0;owned at Acme\nProspect, score 60.\nFit good: Close to the posting."), said)
        self.assertIn("Real text.[2J", said)
        self.assertNotIn("\x1b", said)
        self.assertNotIn("\x07", said)
        # Piped, stdout is one JSON document, with the fenced block whole inside it.
        piped = json.loads(self.command("job", str(job)))
        self.assertEqual(piped["id"], job)
        self.assertTrue(piped["untrusted_posting"].startswith("<untrusted_posting>\n"))
        self.assertTrue(piped["untrusted_posting"].endswith("</untrusted_posting>"))
        self.assertIn("Real text.", piped["untrusted_posting"])

    def test_discover_says_what_a_pan_found(self):
        new = self.add(source_id="found", score=63)
        self.conn.commit()
        stats = {"partial": False, "sources": 1, "failed": 0, "postings": 675, "new": 1, "closed": 0, "reposted": 0, "redated": 0,
                 "ghosted": 0, "rejected": {"title": 588, "location": 86, "score": 0, "not_open": 0, "scam": 0}}
        with mock.patch.object(discover, "run", side_effect=lambda *args, **kw: {**stats, "new_ids": [new]}):
            said = self.command("discover", terminal=True)
            piped = self.command("discover")
        self.assertEqual(said, "Read 675 postings from 1 source. 1 new, 674 filtered out (588 by title, 86 by location).\n"
                               f"New: #{new} Acme, Staff Firmware Engineer (score 63)\n")
        # One JSON document, with the new job ids in it rather than on a line after it.
        self.assertEqual(json.loads(piped), {**stats, "new_ids": [new]})

    def test_sources_prints_its_table_wherever_it_goes_and_json_when_asked(self):
        report = [{"source": "greenhouse:acme", "company": "Acme", "ok": True, "count": 12},
                  {"source": "lever:globex", "company": "Globex", "ok": False, "error": "HTTP 404\x1b[31m"}]
        with mock.patch.object(discover, "check_sources", return_value=report):
            said, piped, data = self.command("sources", terminal=True), self.command("sources"), self.command("sources", "--json")
        self.assertEqual(said, piped)
        self.assertEqual(said.splitlines()[0].split(), ["lever:globex", "Globex", "FAILED", "HTTP", "404[31m"])
        self.assertTrue(said.endswith("1/2 sources responding\n"))
        self.assertEqual(json.loads(data), report)

    def test_usage_and_rescore_say_it_in_a_sentence(self):
        self.assertEqual(self.command("usage", terminal=True), "Pyrite hasn't made any Claude calls yet.\n")
        self.assertIn("week", json.loads(self.command("usage")))
        self.assertEqual(self.command("rescore", terminal=True),
                         "Applied your filters again to 0 prospects. Kept 0 with new scores, left out 0 that no longer pass.\n")
        self.assertEqual(json.loads(self.command("rescore")), {"kept": 0, "dropped": 0, "held": 0, "back": 0, "moved": 0, "removed": [], "backup": None})


class Words(unittest.TestCase):
    def test_plain_drops_terminal_control_codes_and_keeps_the_rest(self):
        self.assertEqual(words.plain("Café – Lead\x1b[1m\x9b2J\r\n\tnext\x00"), "Café – Lead[1m2J\n\tnext")
        self.assertEqual(words.plain(None), "")
        self.assertEqual(words.plain(0), "0")

    def test_a_big_pan_names_the_best_and_points_at_the_queue(self):
        jobs = [{"id": n, "company": "Acme", "title": f"Role {n}", "score": n} for n in range(1, 13)]
        said = words.discover({"partial": True, "sources": 3, "failed": 1, "postings": 12_313, "new": 12, "closed": 2, "reposted": 1,
                               "redated": 0, "ghosted": 1, "rejected": {"scam": 1}}, jobs).splitlines()
        self.assertEqual(said[0], "Read 12,313 postings from 3 sources picked with --only, 1 of them failing. 12 new, 1 filtered out (1 with a scam's tells).")
        self.assertEqual(said[1], "2 postings came down, 1 posting reposted, 1 application marked ghosted.")
        self.assertEqual(said[2], "New: #12 Acme, Role 12 (score 12)")
        self.assertEqual(len([line for line in said if line.startswith("New:")]), words.NAMED)
        self.assertEqual(said[-1], "And 2 more. `pyrite queue` lists what's waiting, best first.")

    def test_what_the_filters_leave_out_is_said_most_first(self):
        self.assertEqual(words.left_out({"location": 60, "title": 1100, "score": 20}),
                         "1,100 by title, 60 by location and 20 below the score floor")
        self.assertEqual(words.left_out({"scam": 1, "title": 1, "expired": 0}), "1 by title and 1 with a scam's tells")
        self.assertEqual(words.left_out({"not_open": 2}), "2 not openings")
        self.assertEqual(words.left_out({"something new": 3}), "3 for another reason")
        self.assertEqual(words.left_out({}), "")

    def test_a_later_pan_says_what_is_left_out_in_all(self):
        # A pan counts as filtered out only what it met for the first time, which after the first pan is next to nothing.
        stats = {"partial": False, "sources": 2, "failed": 0, "postings": 675, "new": 0, "rejected": {"title": 2},
                 "left_out": {"title": 588, "location": 80}}
        self.assertEqual(words.discover(stats, []).splitlines(), [
            "Read 675 postings from 2 sources. 0 new, 2 filtered out (2 by title).",
            "In all, your filters leave out 668 of the 675 listed: 588 by title and 80 by location."])
        # On the first pan the two are the same, so it's said once.
        first = {**stats, "rejected": {"title": 588, "location": 80}}
        self.assertEqual(len(words.discover(first, []).splitlines()), 1)
        # A pan after a filter was widened reads again what it now lets in (#334).
        self.assertIn("3 postings left out before were read again, as your filters changed.",
                      words.discover({**stats, "read_again": 3}, []).splitlines())

    def test_a_check_says_what_its_own_rescore_did(self):
        # The dashboard's own check said it, and the terminal's moved or left out prospects without a word.
        stats = {"partial": False, "sources": 2, "failed": 0, "postings": 675, "new": 0}
        rescored = {"kept": 3, "moved": 2, "dropped": 1, "held": 0, "back": 1, "removed": ["Acme: Lead (location)"]}
        self.assertEqual(words.discover({**stats, "rescored": rescored}, []).splitlines()[1:], [
            "Scoring changed in this version, so 2 prospects got new scores. Left out 1 prospect that no longer passes: Acme: Lead (location). "
            "Brought back 1 prospect that passes again."])
        self.assertEqual(len(words.discover({**stats, "rescored": {**rescored, "moved": 0, "dropped": 0, "back": 0}}, []).splitlines()), 1)

    def test_one_prospect_is_said_as_one(self):
        self.assertEqual(words.rescore({"kept": 0, "dropped": 1, "back": 1, "held": 1}),
                         "Applied your filters again to 3 prospects. Kept 0 with new scores, left out 1 that no longer passes, "
                         "brought back 1 that passes again, and kept 1 you've acted on that no longer passes.")

    def test_rescore_names_what_it_left_out_and_counts_what_it_held(self):
        removed = ["Acme: Lead\x1b[2J (scam)"] + [f"Acme: Role {n} (title)" for n in range(1, 12)]
        said = words.rescore({"kept": 40, "dropped": 12, "held": 2, "removed": removed}).splitlines()
        self.assertEqual(said[0], "Applied your filters again to 54 prospects. Kept 40 with new scores, left out 12 that no longer pass, "
                                  "and kept 2 you've acted on that no longer pass.")
        self.assertEqual(said[1], "Left out: Acme: Lead[2J (scam)")
        self.assertEqual(len([line for line in said if line.startswith("Left out:")]), words.NAMED)
        self.assertEqual(said[-1], "And 2 more, all under Closed.")

    def test_usage_totals_each_kind(self):
        totals = {"runs": 3, "failed": 1, "minutes": 12.5, "input_tokens": 120000, "output_tokens": 5000, "cost_usd": 0.42}
        said = words.usage({"week": totals, "all": totals, "kinds": [{"label": "Judging postings", **totals}]})
        self.assertIn("  Last 7 days: 3 Claude calls, 1 failed, 12.5 minutes, 120,000 tokens in and 5,000 out, $0.42", said)
        self.assertIn("  Judging postings: 3 Claude calls", said)


def _docx(path: Path, version: str) -> None:
    """Just enough of a .docx for its drafter version to be read."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("docProps/core.xml", f"<cp:coreProperties><cp:version>{version}</cp:version></cp:coreProperties>")


class SentFolder(unittest.TestCase):
    """A sent application is a record. Rebuilding it would only make it differ from what the company has."""

    def test_a_folder_with_a_sent_copy_is_not_told_to_rebuild(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name) / "acme"
        folder.mkdir()
        for name in ("resume.md", "notes.md"):
            shutil.copy(MODEL / name, folder / name)
        _docx(folder / "resume.docx", "1")
        report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
        self.assertTrue(any("resume.docx was built by drafter 1" in warning for warning in report["warnings"]), report["warnings"])
        self.assertNotIn("sent_drafter", report)
        (folder / store.SENT_FOLDER).mkdir()
        shutil.copy(folder / "resume.docx", folder / store.SENT_FOLDER / "resume.docx")
        report = checks.check_application(folder, CFG, "Acme Robotics", "Principal Robotics Software Engineer")
        self.assertFalse([warning for warning in report["warnings"] if "drafter" in warning], report["warnings"])
        self.assertEqual(report["drafter"], {"resume.docx": "1"})
        self.assertEqual(report["sent_drafter"], {"resume.docx": "1"})
        self.assertIn("Sent with drafter 1. What was sent is the record, so it isn't rebuilt.", words.check(report))


class Outreach(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(store, "DB_PATH", Path(tmp.name) / "pyrite.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_logs_reaching_out_and_says_when_to_follow_up(self):
        with contextlib.closing(store.connect()) as conn:
            ts = store.now()
            job = conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen) VALUES ('manual', '1', 'Acme', 'Lead', ?, ?)",
                               (ts, ts)).lastrowid
            store.set_status(conn, job, "applied")
            conn.commit()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["outreach", str(job), "--to", "the recruiter", "--note", "Asked for a referral"])
        self.assertIn("reached out. Follow up on", out.getvalue())
        with contextlib.closing(store.connect()) as conn:
            detail = conn.execute("SELECT detail FROM events WHERE kind = ?", (store.REACHED_OUT,)).fetchone()[0]
        self.assertTrue(detail.endswith(", to the recruiter. Asked for a referral"), detail)

    def test_a_job_not_yet_sent_is_refused_in_one_line(self):
        with contextlib.closing(store.connect()) as conn:
            ts = store.now()
            job = conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen) VALUES ('manual', '1', 'Acme', 'Lead', ?, ?)",
                               (ts, ts)).lastrowid
            conn.commit()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(["outreach", str(job)])
        self.assertIn("application you've sent", str(caught.exception.code))


class SentJob(ClaudeRun):
    """A job you've applied to is a record. Nothing on the command line puts it back in line for the daily run, which
    would judge or tailor it again and rewrite its folder, or writes a new fill sheet into that folder."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(store, "DB_PATH", self.root / "t.db")
        patcher.start()
        self.addCleanup(patcher.stop)

    def send(self):
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        store.set_status(self.conn, self.job, "applied")
        self.conn.commit()

    def refused(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(list(argv))
        return str(caught.exception.code)

    def test_a_sent_job_cant_go_back_to_new_or_shortlisted(self):
        self.send()
        for status in cli.NOT_YET_SENT:
            with self.subTest(status):
                said = self.refused("status", str(self.job), status)
                self.assertIn("was sent on", said)
                self.assertIn(f"pyrite status {self.job} applied", said)
                self.assertEqual(store.get_job(self.conn, self.job)["status"], "applied")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["status", str(self.job), "withdrawn"])  # Closing it out is still yours to do.
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "withdrawn")

    def test_a_second_offer_cant_be_taken_from_the_command_line_either(self):
        # As Accept this offer refuses it, so the first doesn't drop off the Offer page (#302).
        first, second = self.add(source_id="2", company="Initech", status="offer"), self.add(source_id="3", company="Globex", status="offer")
        self.conn.commit()
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["status", str(first), "accepted"])
            cli.main(["status", str(first), "accepted"])  # Already taken, it's left as it is, not refused.
        said = self.refused("status", str(second), "accepted")
        self.assertIn("already took the offer from Initech", said)
        self.assertIn(f"pyrite status {first} offer", said)
        self.assertEqual(store.get_job(self.conn, second)["status"], "offer")
        # Two taken at once would be a second offer too.
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["status", str(first), "offer"])
        self.assertIn("one offer", self.refused("status", str(first), str(second), "accepted"))
        self.assertEqual([store.get_job(self.conn, job)["status"] for job in (first, second)], ["offer", "offer"])
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["status", str(second), "accepted"])
        self.assertEqual(store.get_job(self.conn, second)["status"], "accepted")

    def test_the_queue_triage_and_tailoring_skip_a_sent_job_whatever_its_status_says(self):
        from pyrite import daily

        self.send()
        # As an older version could leave one: sent, and back among the jobs waiting on a run.
        waiting = self.add(source_id="2", status="shortlisted", priority=1)
        self.conn.execute("UPDATE jobs SET status = 'shortlisted', priority = 1 WHERE id = ?", (self.job,))
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]], [waiting])
        with self.assertRaisesRegex(ValueError, "was sent on"):
            pipeline.apply_triage(self.conn, self.job, "skip", "Not a fit")
        with mock.patch.object(daily, "_ask", side_effect=AssertionError("Claude was asked to rewrite a sent application")):
            self.assertFalse(daily.tailor(self.conn, CFG, self.job, "claude", deadline=float("inf")))
        fresh = self.add(source_id="3")
        self.conn.execute("UPDATE jobs SET status = 'new' WHERE id = ?", (self.job,))
        self.assertEqual([job["id"] for job in pipeline.queue(self.conn, CFG)["to_triage"]], [fresh])

    def test_the_queue_names_only_failing_sources_still_watched(self):
        # The morning briefing names the queue's failing sources, so it leaves the same ones out.
        ts = store.now()
        for key, company in (("greenhouse:sunnydale", "Sunnydale Labs"), ("workday:dropped", "Dropped Co"), ("inbox:imap", "Email replies")):
            self.conn.execute("INSERT INTO source_status (source_key, company, last_run, last_ok, last_error, last_count) "
                              "VALUES (?, ?, ?, ?, 'HTTPError: 503', 1)", (key, company, ts, ts))
        # The Workday board was taken off the watchlist, so nothing reads it again, and its last error would stay for good.
        cfg = {**CFG, "watch": {**CFG["watch"], "greenhouse": {"sunnydale": "Sunnydale Labs"}}}
        failing = pipeline.queue(self.conn, cfg)["failing"]
        self.assertEqual(sorted(row["source_key"] for row in failing), ["greenhouse:sunnydale", "inbox:imap"])
        self.assertEqual(set(failing[0]), {"company", "source_key", "last_error"})

    def test_fill_writes_no_sheet_for_a_sent_job_or_into_a_folder_with_a_sent_copy(self):
        self.send()
        self.assertIn("folder is a record", self.refused("fill", str(self.job)))
        self.assertIn(f"{store.SENT_FOLDER}/", self.refused("fill", str(self.folder)))
        self.assertFalse((self.folder / "fill-sheet.md").exists())

    def test_finish_json_is_one_document_and_the_built_files_go_to_stderr(self):
        self.build.return_value = "applications/acme/Alex_Rivera_Resume_Acme.docx (drafter 3)"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["finish", str(self.job), "--json"])
        self.assertTrue(json.loads(out.getvalue())["ok"])
        self.assertIn("Alex_Rivera_Resume_Acme.docx (drafter 3)", err.getvalue())

    def test_the_day_it_was_sent_is_the_local_one(self):
        self.send()
        late = "2026-11-09T02:08:21+00:00"  # The evening of the 8th, in the Americas.
        self.conn.execute("UPDATE jobs SET applied_at = ?, applied_day = NULL WHERE id = ?", (late, self.job))
        local = datetime.fromisoformat(late).astimezone().date().isoformat()
        self.assertIn(f"Applied on {local},", pipeline.finish_job(self.conn, CFG, self.job)["errors"][0])


class Arguments(unittest.TestCase):
    """Values a command can't use are turned away when the command line is read, in a line, before anything runs."""

    def parse_error(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            cli.build_parser().parse_args(list(argv))
        self.assertEqual(caught.exception.code, 2)
        return err.getvalue()

    def test_a_queue_limit_below_one_is_refused(self):
        for limit in ("0", "-1"):
            self.assertIn("use 1 or more", self.parse_error("queue", "--limit", limit))
        self.assertIn("isn't a whole number", self.parse_error("queue", "--limit", "many"))
        self.assertEqual(cli.build_parser().parse_args(["queue", "--limit", "3"]).limit, 3)

    def test_a_port_out_of_range_is_refused_and_the_demo_loads_nothing(self):
        for command in ("serve", "open", "demo"):
            for port in ("0", "70000"):
                with self.subTest(command=command, port=port):
                    self.assertIn("use 1 to 65535", self.parse_error(command, "--port", port))
        with mock.patch.object(cli.demo, "load") as load, contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["demo", "--port", "70000"])
        load.assert_not_called()
        self.assertEqual(cli.build_parser().parse_args(["serve", "--port", "8790"]).port, 8790)


class Help(unittest.TestCase):
    def test_every_listed_command_has_a_description(self):
        parser = cli.build_parser()
        sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
        for name in cli._commands(sub):
            with self.subTest(command=name):
                description = sub.choices[name].description
                self.assertTrue(description)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli.main(["help", name])
                self.assertIn(" ".join(description.split()), " ".join(out.getvalue().split()))

    def test_manual_commands_point_to_their_guide(self):
        guides = {
            "run": "docs/schedule.md",
            "sweep": "docs/schedule.md",
            "doctor": "docs/setup.md",
            "folder": "docs/documents.md",
            "finish": "docs/documents.md",
            "seed": "docs/setup.md",
            "check": "README.md",
        }
        for name, guide in guides.items():
            with self.subTest(command=name):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli.main(["help", name])
                self.assertIn(guide, out.getvalue())


class Database(unittest.TestCase):
    """A database that can't be used, or a run that isn't there, is said in a line rather than a traceback."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "pyrite.db"
        patcher = mock.patch.object(store, "DB_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def refused(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as caught:
            cli.main(list(argv))
        return str(caught.exception.code)

    def test_a_damaged_database_is_named_and_left_alone(self):
        self.path.write_bytes(b"not a database at all")
        said = self.refused("queue", "--json")
        self.assertIn(str(self.path), said)
        self.assertIn("file is not a database", said)
        self.assertEqual(self.path.read_bytes(), b"not a database at all")

    def test_a_read_only_database_is_named_before_anything_runs(self):
        store.connect().close()
        os.chmod(self.path, stat.S_IREAD)
        self.addCleanup(os.chmod, self.path, stat.S_IREAD | stat.S_IWRITE)
        self.assertIn("is read-only", self.refused("brief", "Morning."))

    def test_a_run_that_isnt_there_is_named(self):
        self.assertIn("No run 999.", self.refused("task", "999"))

    def test_a_full_disk_says_so_rather_than_to_put_back_a_backup(self):
        # SQLite says "database or disk is full", or, where the disk filled while it wrote its journal, only "disk I/O
        # error". Neither means the file is damaged (#291).
        store.connect().close()
        for error, free in (("database or disk is full", 10 ** 12), ("disk I/O error", 4096)):
            with self.subTest(error), mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError(error)), \
                    mock.patch.object(store.shutil, "disk_usage", return_value=mock.Mock(free=free)):
                said = self.refused("queue", "--json")
            self.assertIn("full", said)
            self.assertNotIn("backup", said)

    def test_a_disk_io_error_with_room_on_the_disk_still_says_what_to_do_about_damage(self):
        store.connect().close()
        with mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError("disk I/O error")), \
                mock.patch.object(store.shutil, "disk_usage", return_value=mock.Mock(free=10 ** 12)):
            said = self.refused("queue", "--json")
        self.assertIn("put back your latest backup", said)

    def test_a_database_held_by_another_write_is_said_in_a_line(self):
        with mock.patch.object(store, "_migrate", side_effect=sqlite3.OperationalError("database is locked")):
            said = self.refused("queue", "--json")
        self.assertIn("busy", said)
        self.assertNotIn("Traceback", said)


class FolderNames(unittest.TestCase):
    def test_accents_are_folded_and_a_name_with_no_latin_letters_keeps_its_own(self):
        self.assertEqual(pipeline.slug("Acmé Robotics", 3), "acme-robotics")
        self.assertEqual(pipeline.slug("Société Générale, Zürich"), "societe-generale-zurich")
        self.assertEqual(pipeline.slug("李雷 机器人"), "李雷-机器人")
        self.assertEqual(pipeline.slug("Firmware Engineer II"), "firmware-engineer-ii")


class Bytes(io.TextIOWrapper):
    """Output that keeps what it's sent as bytes, the way a pipe to another program does."""

    def __init__(self, terminal=False):
        super().__init__(io.BytesIO(), encoding="utf-8")
        self.terminal = terminal

    def isatty(self):
        return self.terminal

    def sent(self) -> bytes:
        self.flush()
        return self.buffer.getvalue().strip()


class WhereForScripts(unittest.TestCase):
    """`pyrite where` piped to a script on Windows, where PowerShell 5.1 reads a program's output in the console's code
    page: `$ws = pyrite where` must get the folder's name right, accents and all."""

    PATH = Path("C:/Jobs/Café")

    def where(self, page, terminal=False, path=PATH):
        out = Bytes(terminal)
        with mock.patch.object(cli, "ROOT", path), mock.patch.object(store, "IS_EXAMPLE", False), \
                mock.patch.object(cli, "_console_code_page", return_value=page), contextlib.redirect_stdout(out):
            cli.cmd_where(None)
        return out.sent()

    def test_a_pipe_gets_the_consoles_code_page(self):
        self.assertEqual(self.where(850), str(self.PATH).encode("cp850"))
        self.assertEqual(self.where(1252), str(self.PATH).encode("cp1252"))

    def test_a_terminal_or_no_console_keeps_utf8(self):
        self.assertEqual(self.where(850, terminal=True), str(self.PATH).encode("utf-8"))
        self.assertEqual(self.where(0), str(self.PATH).encode("utf-8"))

    def test_a_character_the_code_page_lacks_becomes_a_question_mark(self):
        self.assertEqual(self.where(437, path=Path("C:/Jobs/李")), str(Path("C:/Jobs/?")).encode("cp437"))

    def test_json_stays_ascii_whatever_the_console(self):
        # Escapes, which every code page reads the same, so the JSON commands need none of this.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli._print_json({"folder": "Café"})
        self.assertTrue(out.getvalue().isascii())
