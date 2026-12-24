"""Ready means the documents that passed (#748, #745): a draft is judged on the documents built from it, never on the ones
an earlier version left; a draft put back comes back with its verdict; and documents change as a set or not at all."""
import json
import re
import subprocess
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from support import CFG, CONFIDENTIAL, ClaudeRun

from pyrite import checks, claude_code, daily, drafts, pipeline, refresh, store

LONG = "\n- Kept the lab running, day after day.\n"  # What makes the stand-in builder's resume three pages.
DASHED = "\n- Cut the build — and the wait.\n"  # Passes with a warning that a polish pass can clear.


class Built(ClaudeRun):
    """A job whose documents a stand-in builder makes from its drafts: a PDF whose text says how many pages it has, three
    when the draft it's built from has LONG in it, and a .docx and .txt of the same text."""

    def setUp(self):
        super().setUp()
        self.resume = self.folder / "resume.md"
        self.letter = self.folder / "cover-letter.md"
        self.build.side_effect = self.make
        self.refused: set[str] = set()  # Endings that can't be written, as while another program has the file open.
        patcher = mock.patch.object(checks, "_pages", side_effect=lambda pdf: int(pdf.read_text(encoding="utf-8").split()[0]))
        patcher.start()
        self.addCleanup(patcher.stop)
        write = Path.write_bytes

        def guarded(path, data):
            self.writes_made.append(path.name)
            if path.suffix in self.refused:
                raise PermissionError(13, "Permission denied", str(path))
            return write(path, data)
        self.writes_made: list[str] = []
        patcher = mock.patch.object(Path, "write_bytes", guarded)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (self.job,))
        self.conn.commit()

    def make(self, resume, name, author, paper, letter=None):
        for source, stem in [(resume, name), *([letter] if letter else [])]:
            text = source.read_text(encoding="utf-8")
            pdf = self.folder / f"{stem}.pdf"
            if ".pdf" in self.refused:
                raise subprocess.CalledProcessError(1, "build", stderr=f"Making the PDF worked, but {pdf.name} couldn't be replaced.")
            pages = 3 if LONG.strip() in text else 1
            pdf.write_text(f"{pages} pages of\n{text}", encoding="utf-8")
            pdf.with_suffix(".txt").write_text(text, encoding="utf-8")
        return ""

    def pass_it(self):
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        self.build.reset_mock()
        self.writes_made.clear()

    def row(self):
        return store.get_job(self.conn, self.job)

    def verdict(self):
        return json.loads(self.row()["check_result"])

    def documents(self):
        return {path.name: path.read_bytes() for path in self.folder.iterdir() if path.is_file() and checks._built(path)}

    def assertReady(self, text=None):
        """Ready, on documents built from the draft that's there, with nothing changed since."""
        job = self.row()
        self.assertEqual(job["status"], "ready", (job["check_result"], self.said()))
        if text is not None:
            self.assertEqual(self.resume.read_text(encoding="utf-8"), text)
        self.assertEqual(checks.not_covered(self.folder, CFG, job["check_result"]), "")
        for path in self.folder.glob("*_Resume_*.pdf"):
            self.assertTrue(path.read_text(encoding="utf-8").endswith(self.resume.read_text(encoding="utf-8")))

    def said(self):
        return [tuple(row) for row in self.conn.execute("SELECT kind, detail FROM events WHERE job_id = ? ORDER BY id", (self.job,))]

    def writes_drafts(self, *texts):
        """Claude editing resume.md itself, as in the daily run, one text a call."""
        texts = iter(texts)

        def fake(cmd, input=None, **kw):
            self.resume.write_text(next(texts), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.asked = claude_code.run_process

    def tailor(self):
        return daily.tailor(self.conn, CFG, self.job, "claude", time.monotonic() + 3600)

    def refresh(self, which=refresh.RESUME_KIND):
        refresh.begin(self.conn, self.job, which)
        return refresh.run(self.conn, CFG, self.job, claude="claude")

    def state(self):
        return refresh.states(self.conn)[self.job]


class ALongTryThenAShortOne(Built):
    def test_the_daily_run(self):
        self.writes_drafts(self.draft + LONG, self.draft)
        self.assertTrue(self.tailor())
        self.assertEqual(self.asked.call_count, 2)
        self.assertReady(self.draft)

    def test_refresh_resume(self):
        self.pass_it()
        self.claude(self.draft + LONG, self.draft + "\n- Fixed.\n")
        self.assertTrue(self.refresh())
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("is 3 pages", self.prompts[1])
        self.assertReady(self.draft + "\n- Fixed.\n")

    def test_refresh_cover_letter(self):
        self.writes = "cover-letter.md"
        from support import LETTER, LETTER_ROLE
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*LETTER_ROLE, self.job))
        self.letter.write_text(LETTER, encoding="utf-8")
        self.pass_it()
        short = LETTER.replace("I would welcome a conversation about the role.", "I would like to talk about the role.")
        self.assertNotEqual(short, LETTER)
        self.claude(LETTER.replace("Sincerely", LONG.strip().removeprefix("- ") + "\n\nSincerely").replace(
            LONG.strip().removeprefix("- "), LONG.strip()), short)
        self.assertTrue(self.refresh(refresh.LETTER_KIND), self.state())
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("is 3 pages", self.prompts[1])
        self.assertReady()
        self.assertEqual(self.letter.read_text(encoding="utf-8"), short)

    def save(self, text):
        return drafts.save(self.conn, CFG, self.job, {"resume": text})

    def test_save_and_check(self):
        self.pass_it()
        self.assertFalse(self.save(self.draft + LONG)["ok"])
        self.assertEqual(self.row()["status"], "needs_fix")
        self.assertTrue(self.save(self.draft)["ok"])
        self.assertReady(self.draft)

    def test_check_again(self):
        self.resume.write_text(self.draft + LONG, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.resume.write_text(self.draft, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.assertReady(self.draft)


class StillTooLong(Built):
    def test_a_draft_too_long_once_built_is_blocked_every_time(self):
        self.resume.write_text(self.draft + LONG, encoding="utf-8")
        for _ in range(2):
            report = pipeline.finish_job(self.conn, CFG, self.job)
            self.assertFalse(report["ok"])
            self.assertTrue([error for error in report["errors"] if "is 3 pages; the limit is 2" in error], report["errors"])
            self.assertEqual(self.row()["status"], "needs_fix")

    def test_a_check_that_builds_nothing_counts_the_pages_there(self):
        self.pass_it()
        for pdf in self.folder.glob("*.pdf"):
            pdf.write_text("3 pages", encoding="utf-8")
        report = checks.check_application(self.folder, CFG, "", "", names=False)
        self.assertTrue([error for error in report["errors"] if "is 3 pages" in error], report["errors"])

    def test_every_try_too_long_leaves_the_last_blocked(self):
        self.writes_drafts(*[self.draft + LONG + "\n" * n for n in range(3)])
        self.assertFalse(self.tailor())
        self.assertEqual(self.row()["status"], "needs_fix")


class AFailedPolish(Built):
    def test_one_that_comes_out_long_leaves_the_passing_draft_ready(self):
        self.writes_drafts(self.draft + DASHED, self.draft + LONG)
        self.assertTrue(self.tailor())
        self.assertReady(self.draft + DASHED)
        self.assertEqual(self.build.call_count, 2)  # Its documents went back with it, so nothing was built a third time.
        self.assertIsNone(store.passed_after(self.conn, self.job))

    def test_after_a_refresh_too(self):
        self.pass_it()
        self.claude(self.draft + DASHED, self.draft + LONG)
        self.assertTrue(self.refresh())
        self.assertReady(self.draft + DASHED)

    def test_one_blocked_before_anything_was_built_rebuilds_nothing(self):
        self.writes_drafts(self.draft + DASHED, self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n")
        self.assertTrue(self.tailor())
        self.assertReady(self.draft + DASHED)
        self.assertEqual(self.build.call_count, 1)

    def test_the_run_says_ready_only_for_a_draft_that_is(self):
        # The passing draft can't be made ready again, since its PDF is open and is the long one's.
        def fake(cmd, input=None, **kw):
            fake.calls += 1
            self.resume.write_text(self.draft + (DASHED if fake.calls == 1 else LONG), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        fake.calls = 0
        check = checks.check_application

        def checked(*args, **more):
            report = check(*args, **more)
            if any("is 3 pages" in error for error in report["errors"]):
                self.refused.add(".pdf")  # Opened once the long one was built.
            return report
        with mock.patch.object(claude_code, "run_process", side_effect=fake), \
                mock.patch.object(checks, "check_application", side_effect=checked):
            self.assertFalse(self.tailor())
        self.assertEqual(self.row()["status"], "needs_fix")
        self.assertIn("couldn't be replaced", " ".join(self.verdict()["errors"]))
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft + DASHED)


class PuttingADraftBack(Built):
    BAD = f"\n- Built {CONFIDENTIAL} tooling.\n"

    def setUp(self):
        super().setUp()
        self.pass_it()
        self.before = self.verdict()

    def test_only_files_that_differ_are_written(self):
        files, kept = pipeline.keep_draft(self.folder, ("resume.md", "notes.md"))
        self.resume.write_text("Half", encoding="utf-8")
        added = self.folder / "Alex_Rivera_Cover_Letter_Acme.pdf"
        added.write_text("1", encoding="utf-8")
        self.writes_made.clear()
        self.assertEqual(pipeline.put_back(files, kept, documents=True), [])
        self.assertEqual(self.writes_made, ["resume.md"])
        self.assertFalse(added.exists())
        self.assertEqual({path.name: path.read_bytes() for path in kept}, {path.name: data for path, data in kept.items()})

    def test_without_documents_none_is_touched(self):
        kept = {self.resume: self.resume.read_bytes()}
        self.resume.write_text("Half", encoding="utf-8")
        before = self.documents()
        pipeline.put_back([self.resume, self.letter], kept)
        self.assertEqual((self.resume.read_text(encoding="utf-8"), self.documents()), (self.draft, before))

    def test_a_failed_refresh_brings_the_verdict_back_with_nothing_built(self):
        self.claude(*[self.draft + self.BAD] * 3)
        self.assertFalse(self.refresh())
        self.assertReady(self.draft)
        self.assertEqual(self.verdict(), self.before)  # When it was checked too: nothing has checked it since.
        self.build.assert_not_called()

    def test_with_a_source_changed_since_the_pass_its_judged_afresh(self):
        self.claude(*[self.draft + self.BAD] * 3)
        facts = self.root / "profile" / "facts.md"
        with mock.patch.object(checks, "ROOT", self.root):
            self.pass_it()
            before = self.verdict()
            facts.write_text(facts.read_text(encoding="utf-8") + "\n<!-- more -->\n", encoding="utf-8")
            self.assertFalse(self.refresh())
            self.assertEqual(self.row()["status"], "ready")
            self.assertNotEqual(self.verdict()["checked_sources"], before["checked_sources"])
        self.build.assert_called()

    def test_a_job_edited_meanwhile_is_judged_afresh(self):
        was = self.row()
        for column, value in (("company", "Other Robotics"), ("title", "Nurse"), ("description", "Another posting.")):
            with self.subTest(column):
                self.build.reset_mock()
                self.conn.execute(f"UPDATE jobs SET {column} = ? WHERE id = ?", (value, self.job))
                self.conn.commit()
                pipeline.judge_put_back(self.conn, CFG, self.job, was)
                self.build.assert_called()
                self.conn.execute(f"UPDATE jobs SET {column} = ? WHERE id = ?", (was[column], self.job))
                self.conn.commit()

    def test_a_verdict_that_was_a_block_never_comes_back_as_a_pass(self):
        self.resume.write_text(self.draft + self.BAD, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.assertFalse(pipeline.judge_put_back(self.conn, CFG, self.job, self.row())["ok"])
        self.assertEqual(self.row()["status"], "needs_fix")

    def test_a_job_sent_meanwhile_keeps_its_verdict(self):
        was = self.row()
        store.set_status(self.conn, self.job, "applied")
        self.conn.commit()
        self.assertFalse(pipeline.judge_put_back(self.conn, CFG, self.job, was)["ok"])
        self.assertEqual(self.row()["status"], "applied")


class AnOpenPdf(Built):
    """The PDF can't be written, as on Windows while a reader has it open."""

    def test_open_from_the_start_a_failed_refresh_ends_ready_on_the_old_set(self):
        self.pass_it()
        before = self.documents()
        self.refused.add(".pdf")
        self.claude(self.draft + "\n- Fixed.\n")
        self.assertFalse(self.refresh())
        self.assertEqual(self.state()["state"], "failed")
        self.assertIn("couldn't be replaced", self.state()["detail"])
        self.assertEqual(self.documents(), before)
        self.assertReady(self.draft)

    def test_opened_part_way_the_text_goes_back_and_the_panel_stops(self):
        self.pass_it()
        tries = iter([self.draft + LONG, self.draft + PuttingADraftBack.BAD, self.draft + PuttingADraftBack.BAD])

        def fake(cmd, input=None, **kw):
            text = next(tries)
            if text != self.draft + LONG:
                self.refused.add(".pdf")  # You open the long one to look at it.
            return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="resume.md">\n{text}</document>\nDone.', stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fake):
            self.assertFalse(self.refresh())
        self.assertEqual(self.state()["state"], "failed")
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft)
        self.assertEqual(self.row()["status"], "needs_fix")  # The PDF there is the long one's.
        self.assertIn("couldn't be replaced", self.state()["detail"])
        # Closed, Check again builds it.
        self.refused.clear()
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.assertReady(self.draft)

    def test_with_the_draft_itself_open_the_earlier_one_is_kept_and_said(self):
        self.pass_it()

        def fake(cmd, input=None, **kw):
            fake.calls += 1
            if fake.calls == 3:
                patcher = mock.patch.object(pipeline, "_restore", side_effect=PermissionError(13, "Permission denied"))
                patcher.start()
                self.addCleanup(patcher.stop)
            return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="resume.md">\n{self.draft}{PuttingADraftBack.BAD}</document>\nDone.', stderr="")
        fake.calls = 0
        with mock.patch.object(claude_code, "run_process", side_effect=fake):
            self.assertFalse(self.refresh())
        self.assertEqual(self.state()["state"], "failed")
        self.assertIn("resume.previous.md", self.state()["detail"])
        self.assertNotIn("still in place", self.state()["detail"])
        self.assertEqual((self.folder / "resume.previous.md").read_text(encoding="utf-8"), self.draft)
        self.assertEqual(self.row()["status"], "needs_fix")

    def test_whatever_breaks_a_refresh_is_logged_as_its_end(self):
        self.pass_it()
        for name in ("keep_draft", "write_posting", "request"):
            with self.subTest(name):
                refresh.begin(self.conn, self.job)
                with mock.patch.object(refresh, name, side_effect=PermissionError(13, "Permission denied", "resume.md")):
                    self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
                self.assertEqual(self.state()["state"], "failed")
                self.assertRegex(self.state()["detail"], re.compile("permission denied", re.I))



if __name__ == "__main__":
    unittest.main()
