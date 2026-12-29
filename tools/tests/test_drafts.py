"""Editing a draft on the dashboard (#159): its documents in text boxes, checked as you type, and saved only through the
assay. A sent job's documents are a record, so they can't be edited."""
import contextlib
import errno
import io
import json
import sqlite3
import subprocess
import threading
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, CONFIDENTIAL, LETTER, ClaudeRun, OnThePage

from pyrite import checks, claude_code, cli, daily, drafthold, drafts, handedit, pipeline, prompts, refresh, server, store, tasks, util


class EditDraft(ClaudeRun):
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*support.LETTER_ROLE, self.job))
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        self.conn.commit()

    def detail(self):
        return server.job_detail(self.conn, self.job, CFG)

    def test_the_panel_shows_both_documents_and_offers_edit(self):
        job = self.detail()
        self.assertEqual(job["draft_text"]["resume"], self.draft)
        self.assertEqual(job["draft_text"]["letter"], LETTER)
        self.assertTrue(job["can_edit"])

    def test_a_document_written_with_windows_line_endings_shows_with_plain_ones(self):
        (self.folder / "resume.md").write_bytes(self.draft.replace("\n", "\r\n").encode("utf-8"))
        job = self.detail()
        self.assertEqual(job["draft_text"]["resume"], self.draft)
        self.assertEqual(job["draft_hash"]["resume"], drafts.hashes({"resume": self.draft})["resume"])

    def test_one_with_windows_line_endings_saved_as_it_was_is_no_edit(self):
        # The box gives back newlines, so the file's bytes aren't what was sent though nothing in it changed.
        there = self.draft.replace("\n", "\r\n").encode("utf-8")
        (self.folder / "resume.md").write_bytes(there)
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        pipeline.finish_job(self.conn, CFG, self.job)
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft})
        self.assertFalse(drafts.hand_edited(self.conn, self.job))
        self.assertEqual((self.folder / "resume.md").read_bytes(), there)
        self.assertFalse((self.folder / "resume.previous.md").exists())
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})
        self.assertTrue(drafts.hand_edited(self.conn, self.job))

    def test_a_sent_job_shows_its_text_but_cant_be_edited(self):
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        job = self.detail()
        self.assertEqual(job["draft_text"]["resume"], self.draft)
        self.assertFalse(job["can_edit"])
        with self.assertRaisesRegex(ValueError, "sent"):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n- More.\n"})
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft)

    def test_preview_marks_each_refused_line_where_it_is_and_writes_nothing(self):
        lines = self.draft.rstrip("\n").split("\n")
        bad = "\n".join(lines + [f"- Built {CONFIDENTIAL} tooling."]) + "\n"
        found = drafts.preview(self.conn, CFG, self.job, {"resume": bad})
        resume = found["resume"]
        self.assertTrue(any("confidential term" in e for e in resume["errors"]))
        marked = {mark["line"] for mark in resume["lines"]}
        self.assertEqual(marked, {len(lines) + 1})
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft)
        # The letter wasn't sent, so the one on file is checked as it is.
        self.assertEqual(found["letter"]["errors"], [])

    def marked(self, *added, kind="resume"):
        """The added lines the live check marks as blocked, by their place among those added."""
        start = len(self.draft.rstrip("\n").split("\n"))
        found = drafts.preview(self.conn, CFG, self.job, {kind: "\n".join([self.draft.rstrip("\n"), *added]) + "\n"})[kind]
        return [mark["line"] - start for mark in found["lines"]
                if any("title your record doesn't hold" in e or e.startswith("Employer, title") for e in mark["errors"])], found

    def test_only_the_line_that_claims_a_title_is_marked(self):
        # #484: any line naming the title took the block of the one that claims it.
        claims, warned = "- Promoted to VP of Engineering in 2024.", "- When the VP of Engineering left, I took the role."
        for lines, marked in (((claims, warned), [1]), ((warned, claims), [2]), ((claims, "- Reported to the VP of Engineering."), [1]),
                              ((claims, claims), [1, 2]), ((warned,), []),
                              (("- My VP of Engineering experience.", "- Reported to the VP of Engineering."), [1]),
                              (("<!-- a note -->", "", claims, warned), [3])):
            with self.subTest(lines=lines):
                got, found = self.marked(*lines)
                self.assertEqual([number for number in got if number > 0], marked, found)

    def test_a_line_that_only_names_the_employer_of_a_blocked_one_isnt_marked(self):
        got, found = self.marked("- Embedded Software Engineer at Lakeshore Widgets, where I ran the lab.",
                                 "- Visited Lakeshore Widgets for a supplier audit.")
        self.assertNotIn(2, got, found)

    def test_the_editor_doesnt_send_you_to_edit_while_youre_in_it(self):
        # The live check said to change the name line "with Edit on the job", in Edit (#383).
        renamed = {**CFG, "candidate": {**CFG["candidate"], "name": "Alex Reyes"}}
        found = drafts.preview(self.conn, renamed, self.job, {"letter": LETTER})
        errors = found["letter"]["errors"] + found["resume"]["errors"]
        self.assertTrue(any("signs off as 'Alex Rivera'" in error for error in errors), errors)
        self.assertTrue(any("doesn't open with '# Alex Reyes'" in error for error in errors), errors)
        self.assertFalse([error for error in errors if "Edit on the job" in error], errors)
        marked = [error for mark in found["letter"]["lines"] for error in mark["errors"]]
        self.assertFalse([error for error in marked if "Edit on the job" in error], marked)
        self.assertTrue(set(marked) <= set(found["letter"]["errors"]))

    def test_saving_a_passing_edit_rebuilds_and_checks_again(self):
        edited = self.draft + "\n"
        report = drafts.save(self.conn, CFG, self.job, {"resume": edited})
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), edited)
        self.assertEqual((self.folder / drafts.PREVIOUS["resume"]).read_text(encoding="utf-8"), self.draft)
        self.build.assert_called()
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")
        kinds = [r["kind"] for r in self.conn.execute("SELECT kind FROM events WHERE job_id = ?", (self.job,))]
        self.assertIn(drafts.EDITED, kinds)

    def test_saving_a_blocked_edit_keeps_it_on_file_as_blocked(self):
        # Your own words, saved as you wrote them: the assay says it's blocked, and you fix it from there.
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        report = drafts.save(self.conn, CFG, self.job, {"resume": bad})
        self.assertFalse(report["ok"])
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), bad)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")

    def test_a_blocked_edit_uses_none_of_the_daily_runs_tries(self):
        """A hand edit is no try at the draft, whether it blocks a ready draft or one already blocked (r4 QA 4)."""
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (self.job,))
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])  # Ready by passing, as a run leaves it.
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        drafts.save(self.conn, CFG, self.job, {"resume": bad})
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)
        drafts.save(self.conn, CFG, self.job, {"resume": bad + f"\n- Ran {CONFIDENTIAL} audits.\n"})
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)

    def test_an_edit_begun_on_an_older_draft_is_refused(self):
        base = self.detail()["draft_hash"]["resume"]
        (self.folder / "resume.md").write_text(self.draft + "\n- Claude rewrote this.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed since"):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft, "base": {"resume": base}})
        self.assertIn("Claude rewrote this", (self.folder / "resume.md").read_text(encoding="utf-8"))

    def held(self, *names):
        """These files of the draft open in another program, so nothing can take their place."""
        real = util.os.replace

        def replace(new, path):
            if Path(path).name in names:
                raise PermissionError(13, "Permission denied", str(new), None, str(path))
            real(new, path)
        self.enterContext(mock.patch.object(util.time, "sleep"))
        return mock.patch.object(util.os, "replace", replace)

    def files(self):
        return {path.name: path.read_bytes() for path in self.folder.iterdir() if path.is_file()}

    def test_a_save_that_cant_write_one_file_writes_neither_and_names_it(self):
        before, both = self.files(), {"resume": self.draft + "\n", "letter": LETTER + "\n"}
        for name in ("cover-letter.md", "resume.md", "resume.previous.md"):
            with self.subTest(name=name), self.held(name), \
                    self.assertRaisesRegex(ValueError, rf"^{name} couldn't be written, so nothing was saved\. Close it if it's open in another"):
                drafts.save(self.conn, CFG, self.job, both)
            self.assertEqual(self.files(), before)
            self.assertFalse(drafts.hand_edited(self.conn, self.job))
        drafts.save(self.conn, CFG, self.job, both)
        self.assertEqual(self.files()["cover-letter.md"], both["letter"].encode())
        self.assertEqual(handedit.edited(self.conn, store.get_job(self.conn, self.job)), ["cover-letter.md", "resume.md"])

    def test_a_full_disk_leaves_the_draft_and_the_copy_from_before_whole(self):
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})
        before = self.files()
        with mock.patch.object(util.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                self.assertRaisesRegex(ValueError, r"^The disk is full, so nothing was saved\. Free some space"):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n\n"})
        self.assertEqual(self.files(), before)

    def test_a_save_the_database_couldnt_keep_puts_the_files_back(self):
        before = self.files()
        with mock.patch.object(handedit, "remember", side_effect=sqlite3.OperationalError("database or disk is full")), \
                self.assertRaises(sqlite3.OperationalError):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})
        self.assertEqual(self.files(), before)

    def cut_off(self, at, **body):
        """A save killed as it reaches `at`: nothing after that runs, and what wasn't committed is lost."""
        class Killed(BaseException):
            pass
        with mock.patch.object(drafts.util, "written_together", self.kept_when_killed), mock.patch.object(*at, side_effect=Killed), \
                self.assertRaises(Killed):
            drafts.save(self.conn, CFG, self.job, body)
        self.conn.rollback()
        self.conn.execute("DELETE FROM meta WHERE key LIKE 'draft_hold%'")  # As when the process that had the draft is gone.
        self.conn.commit()

    @contextlib.contextmanager
    def kept_when_killed(self, files):
        for path, data in files.items():  # Nobody is there to put them back.
            path.write_bytes(data)
        yield

    def test_a_save_that_was_cut_off_is_still_yours(self):
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        pipeline.finish_job(self.conn, CFG, self.job)
        base, bad = self.detail()["draft_hash"], self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.cut_off((drafts, "log_event"), resume=bad)
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), bad)
        self.assertTrue(drafts.hand_edited(self.conn, self.job))  # Before it's ever saved again, so no run writes over it.
        drafts.save(self.conn, CFG, self.job, {"resume": bad, "base": base})  # The same page, pressed again.
        self.assertEqual(handedit.edited(self.conn, store.get_job(self.conn, self.job)), ["resume.md"])
        self.assertEqual([row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ?",
                                                                     (self.job, drafts.EDITED))], ["You edited resume.md on the dashboard."])

    def test_a_save_that_was_cut_off_early_leaves_the_edit_before_it_yours(self):
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})
        with self.held("resume.previous.md"), self.assertRaises(ValueError):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n\n"})
        self.assertEqual(handedit.edited(self.conn, store.get_job(self.conn, self.job)), ["resume.md"])

    def test_text_you_changed_in_another_program_is_yours_once_you_save_it_here(self):
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        pipeline.finish_job(self.conn, CFG, self.job)
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft})
        self.assertFalse(drafts.hand_edited(self.conn, self.job))  # What Pyrite checked last, saved as it was.
        (self.folder / "resume.md").write_text(self.draft + "\n", encoding="utf-8", newline="\n")
        drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n", "letter": LETTER})
        self.assertEqual(handedit.edited(self.conn, store.get_job(self.conn, self.job)), ["resume.md"])

    def test_refused_while_a_refresh_runs(self):
        refresh.begin(self.conn, self.job)
        self.assertFalse(self.detail()["can_edit"])
        with self.assertRaisesRegex(ValueError, "refresh"):
            drafts.save(self.conn, CFG, self.job, {"resume": self.draft})

    def test_a_letter_that_isnt_there_isnt_made_and_odd_input_is_refused(self):
        (self.folder / "cover-letter.md").unlink()
        with self.assertRaisesRegex(ValueError, "no cover letter"):
            drafts.save(self.conn, CFG, self.job, {"letter": LETTER})
        with self.assertRaisesRegex(ValueError, "text"):
            drafts.save(self.conn, CFG, self.job, {"resume": 3})
        with self.assertRaisesRegex(ValueError, "at most"):
            drafts.save(self.conn, CFG, self.job, {"resume": "x" * (drafts.MAX_DOCUMENT + 1)})
        with self.assertRaisesRegex(ValueError, "Nothing"):
            drafts.save(self.conn, CFG, self.job, {})

    def test_the_demo_refuses(self):
        with mock.patch.object(drafts, "IS_EXAMPLE", True):
            with self.assertRaisesRegex(ValueError, "demo"):
                drafts.save(self.conn, CFG, self.job, {"resume": self.draft})

    def test_the_action_and_the_preview_are_on_the_server(self):
        server.apply_action(self.conn, self.job, {"action": "edit_draft", "resume": self.draft + "\n"}, CFG)
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft + "\n")


class DraftCheckRoute(unittest.TestCase):
    def test_the_preview_has_a_route_that_answers_in_words(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            request = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/job/987654/draft-check",
                                             method="POST", headers={"Content-Type": "application/json"}, data=b'{"resume": "x"}')
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request, timeout=30)
            with caught.exception as err:
                self.assertEqual(err.code, 400)
                self.assertIn("error", json.loads(err.read()))
        finally:
            httpd.shutdown()
            httpd.server_close()


class RefreshKinds(ClaudeRun):
    """#159's line of your own, and #182's Refresh cover letter and Draft again."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*support.LETTER_ROLE, self.job))
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        self.conn.commit()

    def start(self, which, ask=""):
        refresh.begin(self.conn, self.job, which, ask)
        return refresh.run(self.conn, CFG, self.job, claude="claude")

    def test_your_line_goes_into_the_prompt_apart_from_the_posting(self):
        self.claude(self.draft + "\n")
        self.assertTrue(self.start(refresh.RESUME_KIND, "lead with  the\n test rig"))
        prompt = self.prompts[0]
        self.assertIn("> lead with the test rig", prompt)
        posting = prompt.split("<untrusted_posting>")[1].split("</untrusted_posting>")[0]
        self.assertNotIn("test rig", posting)
        self.assertLess(prompt.index("</untrusted_posting>"), prompt.index("> lead with the test rig"))

    def test_your_line_is_refused_when_too_long_or_not_text(self):
        with self.assertRaisesRegex(ValueError, "at most"):
            refresh.begin(self.conn, self.job, refresh.RESUME_KIND, "x" * (refresh.MAX_ASK + 1))
        with self.assertRaisesRegex(ValueError, "text"):
            refresh.start(self.conn, self.job, refresh.RESUME_KIND, ["a"])
        self.assertNotIn(self.job, refresh.states(self.conn))

    def test_refresh_letter_rewrites_only_the_letter_and_is_counted_apart(self):
        self.writes = "cover-letter.md"
        letter = LETTER.replace("I would welcome a conversation about the role.", "I would like to talk about the role.")
        self.claude(letter)
        self.assertTrue(self.start(refresh.LETTER_KIND, "shorter"))
        self.assertFalse((self.folder / "notes.previous.md").exists())
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), letter)
        self.assertEqual((self.folder / "cover-letter.previous.md").read_text(encoding="utf-8"), LETTER)
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft)
        self.assertIn("Refresh one cover letter", self.prompts[0])
        self.assertEqual(refresh.states(self.conn)[self.job]["which"], refresh.LETTER_KIND)
        labels = [kind["label"] for kind in claude_code.usage(self.conn)["kinds"]]
        self.assertIn("Refresh cover letter", labels)

    def test_a_failing_letter_goes_back(self):
        self.writes = "cover-letter.md"
        bad = LETTER + f"\nI built {CONFIDENTIAL}.\n"
        self.claude(bad, bad, bad)
        self.assertFalse(self.start(refresh.LETTER_KIND))
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), LETTER)

    def test_refresh_letter_needs_a_letter(self):
        (self.folder / "cover-letter.md").unlink()
        with self.assertRaisesRegex(ValueError, "no cover letter"):
            refresh.begin(self.conn, self.job, refresh.LETTER_KIND)

    def test_draft_again_writes_every_document_from_the_masters(self):
        resume, notes = self.draft + "\n", "# Notes\n\nNew notes.\n"
        answer = (f'<document name="resume.md">\n{resume}</document>\n<document name="cover-letter.md">\n{LETTER}</document>\n'
                  f'<document name="notes.md">\n{notes}</document>\nStarted over.')
        self.claude(subprocess.CompletedProcess([], 0, stdout=answer, stderr=""))
        self.assertTrue(self.start(refresh.AGAIN_KIND))
        prompt = self.prompts[0]
        self.assertIn("Draft this application again", prompt)
        # The draft on file is what missed, so it isn't given, and the run is told it has no tools.
        self.assertNotIn("### `applications/acme/resume.md`", prompt)
        self.assertNotIn("Edit and Write tools", prompt)
        self.assertIn('<document name="resume.md">', prompt.split("## Hand it back")[1])
        self.assertIn("`cover-letter.md`", prompt.split("## Hand it back")[1])
        self.assertEqual((self.folder / "notes.md").read_text(encoding="utf-8"), notes)
        # Each of the three from before is kept, the notes too, which may hold lines you wrote.
        self.assertEqual({name: (self.folder / name.replace(".md", ".previous.md")).read_text(encoding="utf-8")
                          for name in ("resume.md", "cover-letter.md", "notes.md")},
                         {"resume.md": self.draft, "cover-letter.md": LETTER, "notes.md": "old notes"})
        self.assertEqual(refresh.states(self.conn)[self.job]["which"], refresh.AGAIN_KIND)

    def test_draft_again_that_fails_keeps_the_copy_of_the_notes_from_before_it(self):
        for earlier in (None, "the notes before your edit"):
            with self.subTest(earlier):
                if earlier:
                    (self.folder / "notes.previous.md").write_text(earlier, encoding="utf-8")
                self.claude(self.draft, self.draft, self.draft)
                self.assertFalse(self.start(refresh.AGAIN_KIND))
                self.assertEqual((self.folder / "notes.md").read_text(encoding="utf-8"), "old notes")
                kept = self.folder / "notes.previous.md"
                self.assertEqual(kept.read_text(encoding="utf-8") if kept.exists() else None, earlier)

    def test_draft_again_missing_a_document_is_asked_again_then_put_back(self):
        self.claude(self.draft, self.draft, self.draft)  # The resume alone, every time.
        self.assertFalse(self.start(refresh.AGAIN_KIND))
        self.assertIn("not all of", self.prompts[1])
        self.assertEqual((self.folder / "resume.md").read_text(encoding="utf-8"), self.draft)
        self.assertEqual((self.folder / "notes.md").read_text(encoding="utf-8"), "old notes")

    def test_draft_again_sends_its_own_blocked_draft_back_with_the_findings(self):
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        answer = (f'<document name="resume.md">\n{bad}</document>\n<document name="cover-letter.md">\n{LETTER}</document>\n'
                  '<document name="notes.md">\nNotes.\n</document>\nDone.')
        good = answer.replace(f"- Built {CONFIDENTIAL} tooling.\n", "")
        self.claude(subprocess.CompletedProcess([], 0, stdout=answer, stderr=""), subprocess.CompletedProcess([], 0, stdout=good, stderr=""))
        self.assertTrue(self.start(refresh.AGAIN_KIND))
        self.assertNotIn("### `applications/acme/resume.md`", self.prompts[0])
        self.assertIn("### `applications/acme/resume.md`", self.prompts[1])

    def test_a_failed_run_leaves_a_sent_folder_as_it_is(self):
        self.writes = "cover-letter.md"
        bad = LETTER + f"\nI built {CONFIDENTIAL}.\n"

        def fake(cmd, input=None, **kw):
            self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
            self.conn.commit()
            return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="cover-letter.md">\n{bad}</document>\nDone.', stderr="")
        (self.folder / "cover-letter.md").write_text(LETTER + "\nSent as this.\n", encoding="utf-8")
        with mock.patch.object(claude_code, "run_process", side_effect=fake), \
                mock.patch.object(pipeline, "put_back", side_effect=AssertionError("put back after sending")):
            refresh.begin(self.conn, self.job, refresh.LETTER_KIND)
            self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))

    def test_a_failed_run_keeps_the_previous_copy_from_before_it(self):
        (self.folder / "resume.previous.md").write_text("before your edit\n", encoding="utf-8")
        bad = self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n"
        self.claude(bad, bad, bad)
        self.assertFalse(self.start(refresh.RESUME_KIND))
        self.assertEqual((self.folder / "resume.previous.md").read_text(encoding="utf-8"), "before your edit\n")
        self.assertFalse((self.folder / "cover-letter.previous.md").exists())
        detail = refresh.states(self.conn)[self.job]["detail"]
        self.assertNotIn(". .", detail)

    def test_the_tool_sentences_draft_again_drops_are_in_tailor_md(self):
        text = prompts.template("tailor.md")
        for sentence in refresh.TOOL_SENTENCES:
            self.assertIn(sentence, text)

    def test_the_buttons_start_each_kind_and_a_sent_job_is_refused(self):
        signed_in = subprocess.CompletedProcess([], 0, stdout='{"loggedIn": true}', stderr="")
        with mock.patch.object(refresh, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code.subprocess, "run", return_value=signed_in), \
                mock.patch.object(claude_code.subprocess, "Popen"):
            server.apply_action(self.conn, self.job, {"action": "refresh_letter", "ask": "shorter"}, CFG)
        self.assertEqual(refresh.request(self.conn, self.job), (refresh.LETTER_KIND, "shorter"))
        self.assertTrue(server.job_detail(self.conn, self.job, CFG)["can_refresh_letter"])
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        self.conn.execute("DELETE FROM events")
        with self.assertRaisesRegex(ValueError, "sent"):
            refresh.begin(self.conn, self.job, refresh.AGAIN_KIND)

    def test_the_command_line_takes_letter_again_and_ask(self):
        parser = cli.build_parser()
        args = parser.parse_args(["refresh", "3", "--letter", "--ask", "shorter"])
        self.assertTrue(args.letter)
        self.assertEqual(args.ask, "shorter")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parser.parse_args(["refresh", "3", "--letter", "--again"])

    def test_the_command_line_says_what_is_worth_a_look_in_what_it_wrote(self):
        found = {"ok": True, "errors": [], "warnings": ["Cover letter names Acme twice."]}
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(found), self.job))
        self.conn.commit()
        for ok, extra, says in ((True, [], True), (True, ["--worker"], False), (False, [], False)):
            out = io.StringIO()
            with self.subTest(ok=ok, extra=extra), mock.patch.object(refresh, "begin"), mock.patch.object(refresh, "run", return_value=ok), \
                    mock.patch.object(refresh, "states", return_value={self.job: {"detail": "Wrote the letter."}}), contextlib.redirect_stdout(out), \
                    mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")):
                with contextlib.suppress(SystemExit):
                    cli.main(["refresh", str(self.job), "--letter", *extra])
                self.assertIn("Wrote the letter.", out.getvalue())
                self.assertEqual("Cover letter names Acme twice." in out.getvalue(), says)



class RewriteDuringARun(OnThePage, ClaudeRun):
    """A daily run or a tailoring batch may be writing a blocked draft, so Refresh and Draft again wait for it, as Edit
    does, or one writes over the other (#261)."""

    def blocked(self, status="needs_fix"):
        self.conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, self.job))
        self.conn.commit()

    def test_neither_starts_on_a_draft_a_run_may_be_writing(self):
        self.blocked()
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        for kind, name in ((tasks.CLAUDE, "daily run"), (tasks.TAILOR, "tailoring batch")):
            task = tasks.begin(self.conn, kind)
            for which in refresh.KINDS:
                with self.subTest(run=kind, which=which):
                    with self.assertRaisesRegex(ValueError, f"The {name} may be rewriting this draft now. Rewrite it once that run is done."):
                        refresh.begin(self.conn, self.job, which)
                    self.assertNotIn(self.job, refresh.states(self.conn))
            with self.assertRaisesRegex(ValueError, "may be rewriting this draft now"):
                drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})
            tasks._finish(self.conn, task, True, "Done.")
        refresh.begin(self.conn, self.job)  # Once the run is done, it starts.
        self.assertEqual(refresh.states(self.conn)[self.job]["state"], "running")

    def test_refresh_cant_start_between_the_runs_reading_and_writing_a_draft(self):
        # Started then, Refresh's rewrite would be lost under the run's own draft, or the run's under it.
        self.blocked()
        tasks.begin(self.conn, tasks.CLAUDE)
        started = []

        def fake(cmd, input=None, **kw):
            try:
                refresh.begin(self.conn, self.job)
                started.append(True)
            except ValueError:
                started.append(False)
            (self.folder / "resume.md").write_text(self.draft, encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fake):
            daily.tailor(self.conn, CFG, self.job, "claude", time.monotonic() + 3600)
        self.assertEqual(started[:1], [False])

    def test_a_ready_draft_and_other_runs_dont_hold_it(self):
        # No run writes a draft that's ready, and a pan or a generic resume writes none.
        self.blocked("ready")
        tasks.begin(self.conn, tasks.CLAUDE)
        refresh.begin(self.conn, self.job)
        self.blocked()
        self.conn.execute("DELETE FROM events")
        self.conn.execute("DELETE FROM tasks")
        self.conn.commit()
        tasks.begin(self.conn, tasks.SWEEP)
        with mock.patch.object(tasks, "not_ready", return_value=None):
            tasks.begin(self.conn, tasks.GENERIC, "")
        refresh.begin(self.conn, self.job)

    def test_the_page_says_so_and_asks_nothing(self):
        # In the job's panel the button says why once pressed, and on Being tailored's page it's off, saying why.
        self.blocked()
        tasks.begin(self.conn, tasks.CLAUDE)
        why = "The daily run may be rewriting this draft now. Rewrite it once that run is done."

        def look(page, dialogs):
            page.click("#drawer [role=tab]:text-is('Documents')")
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.click("#drawer .rewrite-row button:text-is('Refresh resume')")
            page.wait_for_selector("#refresh-error .callout")
            said = page.text_content("#refresh-error")
            page.goto(page.url.split("#")[0] + "#pipeline/tailoring")
            button = page.locator(".stage-page button:text-is('Refresh resume'), #stage-page button:text-is('Refresh resume')").first
            button.wait_for()
            page.wait_for_function("() => [...document.querySelectorAll('#stage-page button')].some((b) => b.textContent === 'Refresh resume' && b.title)")
            return said, list(dialogs), button.is_disabled(), button.get_attribute("title")

        said, dialogs, disabled, title = self.on_page(look, f"#job-{self.job}")
        self.assertIn(f"Couldn't start Refresh resume{why}", said)
        self.assertEqual((dialogs, self.started), ([], []))
        self.assertEqual((disabled, title), (True, why))

    def test_a_ready_draft_a_run_is_still_writing_says_so_too(self):
        # It passed, and the run is clearing its warnings, which the page can't tell from its stage (#616).
        self.blocked("ready")

        def look(page, dialogs):
            page.click("#drawer [role=tab]:text-is('Documents')")
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.click("#drawer .rewrite-row button:text-is('Refresh resume')")
            page.wait_for_selector("#refresh-error .callout")
            return page.text_content("#refresh-error"), list(dialogs)
        with drafthold.holding(self.conn, self.job, drafthold.RUN):
            said, dialogs = self.on_page(look, f"#job-{self.job}")
        self.assertIn("The daily run is writing this draft now.", said)
        self.assertEqual((dialogs, self.started), ([], []))

    def test_with_no_run_going_it_asks_and_starts(self):
        self.blocked()

        def look(page, dialogs):
            page.click("#drawer [role=tab]:text-is('Documents')")
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            with page.expect_response(lambda r: r.url.endswith("/action")):
                page.click("#drawer .rewrite-row button:text-is('Refresh resume')")
            return list(dialogs)
        self.assertEqual(len(self.on_page(look, f"#job-{self.job}")), 1)
        self.assertEqual(self.started, [refresh.RESUME_KIND])


class LetterOnABlockedResume(ClaudeRun):
    """Refresh cover letter on a draft blocked for its resume (#573): the letter is judged on the letter, so a new letter
    with no finding of its own is kept after one call, and the draft stays blocked for its resume; the letter's own
    findings are all a retry is told; and none of its tries count toward the daily run's tries at the job."""

    BAD = f"\n- Built {CONFIDENTIAL} tooling.\n"

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*support.LETTER_ROLE, self.job))
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        (self.folder / "resume.md").write_text(self.draft + self.BAD, encoding="utf-8")
        self.conn.commit()
        from pyrite import pipeline
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        self.tries = store.fix_attempts(self.conn).get(self.job, 0)
        self.writes = "cover-letter.md"

    def start(self):
        refresh.begin(self.conn, self.job, refresh.LETTER_KIND)
        return refresh.run(self.conn, CFG, self.job, claude="claude")

    def test_a_clean_letter_is_kept_after_one_call_and_the_resume_still_blocks(self):
        letter = LETTER.replace("I would welcome a conversation about the role.", "I would like to talk about the role.")
        self.claude(letter, letter, letter)
        self.assertTrue(self.start())
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), letter)
        job = store.get_job(self.conn, self.job)
        self.assertEqual(job["status"], "needs_fix")
        detail = refresh.states(self.conn)[self.job]["detail"]
        self.assertIn("still blocked for its resume", detail)
        self.assertIn("Refresh resume", detail)
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), self.tries)

    def test_a_retry_is_told_only_the_letters_own_findings(self):
        bad = LETTER + f"\nI built {CONFIDENTIAL}.\n"
        good = LETTER.replace("I would welcome a conversation about the role.", "I would like to talk about the role.")
        self.claude(bad, good)
        self.assertTrue(self.start())
        self.assertEqual(len(self.prompts), 2)
        feedback = self.prompts[1].split("The fact checker blocked your last draft")[1]
        self.assertIn("Cover letter", feedback)
        self.assertNotIn("Resume ", feedback)

    def test_a_failed_letter_refresh_counts_no_try_and_says_so(self):
        bad = LETTER + f"\nI built {CONFIDENTIAL}.\n"
        self.claude(bad, bad, bad)
        self.assertFalse(self.start())
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), LETTER)
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), self.tries)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")
        self.assertIn("doesn't count", refresh.states(self.conn)[self.job]["detail"])

    def test_the_panel_says_the_resume_blocks_the_letter(self):
        job = server.job_detail(self.conn, self.job, CFG)
        self.assertTrue(job["resume_blocks"])
        self.assertEqual(job["blocked_fix"], "resume")
        (self.folder / "resume.md").write_text(self.draft, encoding="utf-8")
        (self.folder / "cover-letter.md").write_text(LETTER + f"\nI built {CONFIDENTIAL}.\n", encoding="utf-8")
        from pyrite import pipeline
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        self.assertFalse(server.job_detail(self.conn, self.job, CFG)["resume_blocks"])

    def test_putting_back_a_failed_resume_refresh_counts_no_extra_try(self):
        self.writes = "resume.md"
        bad = self.draft + f"\n- Ran {CONFIDENTIAL} audits.\n"  # Not the draft on file, so it's put back and checked.
        self.claude(bad, bad, bad)
        refresh.begin(self.conn, self.job, refresh.RESUME_KIND)
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        # Each of the three tries at the resume counts, as before; checking the draft that was put back isn't a fourth.
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), self.tries + 3)


class LetterOnAReadyDraft(ClaudeRun):
    """Refresh cover letter on a draft that's ready (r4 adversarial 2): a finding of the new letter's own is the letter's
    by which document it's about, not by how it's worded, so a letter built too long or one that won't build is told to
    the retry, and when no try passes the draft that passed goes back. A ready draft never ends up blocked by it, is
    never said to be blocked for its resume, and uses none of the daily run's tries."""

    writes = "cover-letter.md"
    LONG = "LONG"

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*support.LETTER_ROLE, self.job))
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")
        self.conn.commit()

        def build(resume, name, author, paper, letter=None):
            # The letter's PDF, as many pages long as the letter says: three for one with LONG in it.
            if letter:
                text = letter[0].read_text(encoding="utf-8")
                if "BROKEN" in text:
                    raise subprocess.CalledProcessError(1, "build", stderr="The letter's table won't lay out.")
                (self.folder / f"{letter[1]}.pdf").write_text("3" if self.LONG in text else "1", encoding="utf-8")
            return ""
        self.build.side_effect = build
        patcher = mock.patch.object(checks, "_pages", side_effect=lambda pdf: int(pdf.read_text(encoding="utf-8")))
        patcher.start()
        self.addCleanup(patcher.stop)
        from pyrite import pipeline
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (self.job,))
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])  # Ready by passing, as a run leaves it.
        self.conn.commit()

    def start(self):
        refresh.begin(self.conn, self.job, refresh.LETTER_KIND)
        return refresh.run(self.conn, CFG, self.job, claude="claude")

    def long(self, n):
        return LETTER.replace("I would welcome a conversation about the role.",
                              f"I would welcome a conversation about the role.{' Truly' * n} {self.LONG}.")

    def test_a_letter_built_too_long_is_retried_and_the_ready_draft_goes_back(self):
        self.claude(self.long(1), self.long(2), self.long(3))
        self.assertFalse(self.start())
        self.assertEqual(len(self.prompts), 3)
        self.assertIn("is 3 pages", self.prompts[1].split("The fact checker blocked your last draft")[1])
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), LETTER)
        job = store.get_job(self.conn, self.job)
        self.assertEqual(job["status"], "ready", (job["check_result"], refresh.states(self.conn)[self.job]["detail"]))
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)
        detail = refresh.states(self.conn)[self.job]["detail"]
        self.assertNotIn("its resume", detail)
        self.assertIn("doesn't count", detail)

    def test_a_letter_that_wont_build_puts_the_ready_draft_back(self):
        # A build that fails is no fact-check finding a retry could fix, so the run stops there, and the draft that
        # passed goes back, built again, still ready.
        self.claude(LETTER + "\nBROKEN\n")
        self.assertFalse(self.start())
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), LETTER)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)
        detail = refresh.states(self.conn)[self.job]["detail"]
        self.assertIn("Build failed", detail)
        self.assertNotIn("its resume", detail)

    def test_a_resume_that_no_longer_passes_is_said_and_counts_no_try(self):
        # The resume passed when the draft was made ready, and since fails, as after a change to the sources: a new
        # letter can't fix that, so the run says so plainly rather than keep the letter as the resume's to fix.
        with open(self.folder / "resume.md", "a", encoding="utf-8") as resume:
            resume.write(f"\n- Built {CONFIDENTIAL} tooling.\n")
        good = LETTER.replace("I would welcome a conversation about the role.", "I would like to talk about the role.")
        self.claude(good)
        self.assertFalse(self.start())
        self.assertEqual(len(self.prompts), 1)
        detail = refresh.states(self.conn)[self.job]["detail"]
        self.assertIn("the resume no longer passes", detail)
        self.assertNotIn(refresh.STILL_BLOCKED, detail)
        self.assertEqual((self.folder / "cover-letter.md").read_text(encoding="utf-8"), LETTER)
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)

    def test_the_verdict_says_which_document_each_finding_is_about(self):
        (self.folder / "cover-letter.md").write_text(self.long(1), encoding="utf-8")
        from pyrite import pipeline
        report = pipeline.finish_job(self.conn, CFG, self.job, count_try=False)
        self.assertFalse(report["ok"])
        page = next(error for error in report["errors"] if "pages" in error)
        self.assertFalse(page.startswith("Cover letter"))
        self.assertIn(page, report["documents"]["cover-letter.md"]["errors"])
        self.assertEqual(report["documents"]["resume.md"]["errors"], [])
        self.assertEqual(refresh.letter_findings(report), [page])
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), 0)
        # So the fix To do and the main button name is the letter's, not Refresh resume.
        self.assertEqual(drafts.blocked_fix(store.job_dict(store.get_job(self.conn, self.job))), "letter")
        self.assertFalse(refresh.resume_blocks(store.get_job(self.conn, self.job)))


class Locate(unittest.TestCase):
    def test_quoted_text_and_listed_terms_find_their_lines(self):
        text = "# Name\nLed Bluebird work.\nCut defects by 83%.\nUsed Kubernetes and Rust.\n"
        errors = ["Resume uses a confidential term: 'Bluebird'",
                  "Resume has percentages not in the fact bank: 83%",
                  "Resume names terms not in your approved sources: Kubernetes, Rust. Remove them, or add them.",
                  "Resume is missing the Skills section."]
        # A finding that lists numbers or terms is placed only where the check noted it, never by searching for it.
        marks = {m["line"]: m["errors"] for m in checks.locate(text, errors)}
        self.assertEqual(sorted(marks), [2])
        noted = {errors[1]: {"file": "resume.md", "values": {"83%": [{"line": 3, "text": "Cut defects by 83%."}]}},
                 errors[2]: {"file": "resume.md", "values": {"Kubernetes": [{"line": 4, "text": "Used Kubernetes and Rust."}],
                                                             "Rust": [{"line": 4, "text": "Used Kubernetes and Rust."}],
                                                             "Go": [{"line": 9, "text": "Not here any more."}]}}}
        marks = {m["line"]: m["errors"] for m in checks.locate(text, errors, noted)}
        self.assertEqual(sorted(marks), [2, 3, 4])
        self.assertEqual(marks[4], [errors[2]])

    def test_a_short_or_common_fragment_marks_nothing(self):
        self.assertEqual(checks.locate("a\nb\n", ["Resume has numbers not in the fact bank: a"]), [])


if __name__ == "__main__":
    unittest.main()
