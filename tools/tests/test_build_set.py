"""Ready means the documents that passed (#748, #745): a draft is judged on the documents built from it, never on the ones
an earlier version left; a draft put back comes back with its verdict; and documents change as a set or not at all."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unittest
import unittest.mock as mock
from pathlib import Path

from support import CFG, CONFIDENTIAL, LETTER, LETTER_ROLE, ClaudeRun

from pyrite import checks, claude_code, daily, drafts, generic, keepdraft, pipeline, refresh, store, util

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
        replace = util.replace

        def guarded(new, path):
            self.writes_made.append(path.name)
            if path.suffix in self.refused:
                raise util.Busy(13, "Permission denied", str(path))
            return replace(new, path)
        self.writes_made: list[str] = []
        patcher = mock.patch.object(util, "replace", guarded)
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
        self.assertEqual(checks.not_covered(self.folder, CFG, job["check_result"], job), "")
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


class EditedDuringItsBuild(Built):
    """A draft saved outside Pyrite while its documents are built isn't ready on the documents of the text before."""

    def edited(self, change):
        """The verdict, with `change` made just after the documents were built from the draft there."""
        def make(*args, **kw):
            self.make(*args, **kw)
            change()
            return ""
        with mock.patch.object(pipeline, "_build", side_effect=make):
            return pipeline.finish_job(self.conn, CFG, self.job)

    def test_the_draft_or_its_letter_changed_added_or_gone(self):
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*LETTER_ROLE, self.job))
        self.conn.commit()
        changes = {
            "resume.md": (True, lambda: self.resume.write_text(self.draft + "\n- Fixed.\n", encoding="utf-8")),
            "cover-letter.md": (True, lambda: self.letter.write_text(LETTER + "\n", encoding="utf-8")),
            "cover-letter.md, added": (False, lambda: self.letter.write_text(LETTER, encoding="utf-8")),
        }
        for name, (letter, change) in changes.items():
            with self.subTest(name):
                self.resume.write_text(self.draft, encoding="utf-8")
                self.letter.unlink(missing_ok=True)
                for path in pipeline.built_now(self.folder):
                    path.unlink()
                if letter:
                    self.letter.write_text(LETTER, encoding="utf-8")
                self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
                report = self.edited(change)
                said = " ".join(report["errors"])
                self.assertFalse(report["ok"])
                self.assertIn(f"{name.split(',')[0]} changed while", said)
                self.assertIn("Check again", said)
                self.assertEqual(self.row()["status"], "needs_fix")
                self.assertTrue(checks.unfixable(report))  # Nothing for Claude to rewrite.
                self.assertEqual(pipeline.build_trouble(store.job_dict(self.row())), "document")
                self.assertEqual(drafts.blocked_fix(store.job_dict(self.row())), "recheck")
                self.assertTrue(checks.not_covered(self.folder, CFG, report, None))
                self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
                self.assertEqual(self.row()["status"], "ready")

    def test_a_save_that_changes_nothing_is_no_edit(self):
        self.assertTrue(self.edited(lambda: self.resume.write_text(self.draft, encoding="utf-8"))["ok"])
        self.assertReady(self.draft)

    def test_a_generic_resume_too(self):
        rel = generic.new_folder(None)
        folder = store.ROOT / rel
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "resume.md").write_text(self.draft, encoding="utf-8")

        def make(resume, name, *args, **kw):
            (folder / f"{name}.pdf").write_text("1 pages", encoding="utf-8")
            resume.write_text(self.draft + "\n- Fixed.\n", encoding="utf-8")
            return ""
        with mock.patch.object(pipeline, "_build", side_effect=make):
            report = generic.finish(CFG, rel)
            self.assertFalse(report["ok"])
            self.assertIn("resume.md changed while", " ".join(report["errors"]))
            self.assertTrue(generic.finish(CFG, rel)["ok"])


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

    def test_a_file_of_yours_added_or_changed_meanwhile_stays(self):
        # Yours by its name: only what finish names, or once named, is a build's to put back or take away.
        theirs = pipeline.document_names(CFG, self.row()["company"])[0]
        mine = self.folder / "portfolio.pdf"
        mine.write_text("1 pages of mine", encoding="utf-8")
        self.pass_it()
        added = ("cover sheet.docx", "Work_Samples.pdf", f"{theirs}_by_hand.pdf", "My_Resume_2019.docx")

        def run(*rewrites, itself):
            texts = iter(rewrites)

            def fake(cmd, input=None, **kw):
                text = next(texts)
                if text.endswith(LONG):
                    mine.write_text("1 pages of mine, newer", encoding="utf-8")
                    for name in added:
                        (self.folder / name).write_text("1 pages of mine too", encoding="utf-8")
                if itself:  # The daily run's Claude writes the draft, and a refresh's hands it back.
                    self.resume.write_text(text, encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="resume.md">\n{text}</document>\nDone.', stderr="")
            return mock.patch.object(claude_code, "run_process", side_effect=fake)

        def held():
            found = {path.name: path for path in [*self.folder.iterdir(), *self.folder.glob(f"{checks.SUPERSEDED_FOLDER}/*")]}
            return {name: found[name].read_text(encoding="utf-8") for name in (mine.name, *added) if name in found}
        want = {mine.name: "1 pages of mine, newer", **dict.fromkeys(added, "1 pages of mine too")}
        with self.subTest("a polish in the daily run"), run(self.draft + DASHED, self.draft + LONG, itself=True):
            self.conn.execute("UPDATE jobs SET status = 'shortlisted' WHERE id = ?", (self.job,))
            self.conn.commit()
            self.assertTrue(self.tailor())
            self.assertEqual(held(), want)
            self.assertReady(self.draft + DASHED)
        for path in self.folder.rglob("*"):
            if path.name in added:
                path.unlink()
        mine.write_text("1 pages of mine", encoding="utf-8")
        self.resume.write_text(self.draft, encoding="utf-8")
        self.pass_it()
        with self.subTest("a refresh"), run(*[self.draft + LONG] * 3, itself=False):
            self.assertFalse(self.refresh())
            self.assertEqual(held(), want)
            self.assertReady(self.draft)

    def test_the_timeline_doesnt_say_a_draft_is_back_when_a_file_couldnt_be_put_back(self):
        # #850: resume.md is open in another program once the pass to clear warnings has written it.
        restore = pipeline._restore

        def held(path, was):
            if path.name == "resume.md":
                raise PermissionError(13, "Permission denied")
            restore(path, was)
        for name, itself, passes in (("the daily run", True, True), ("a refresh", False, True), ("moved on", True, False)):
            with self.subTest(name):
                for folder in (keepdraft.KEPT, "set-aside"):
                    shutil.rmtree(self.folder / folder, ignore_errors=True)
                self.resume.write_text(self.draft, encoding="utf-8")
                self.pass_it()
                self.conn.execute("UPDATE jobs SET status = ? WHERE id = ?", ("shortlisted" if itself else "ready", self.job))
                self.conn.commit()
                texts = iter([self.draft + DASHED, self.draft + LONG])

                def fake(cmd, input=None, texts=texts, itself=itself, passes=passes, **kw):
                    text = next(texts)
                    if itself:
                        self.resume.write_text(text, encoding="utf-8")
                    if text.endswith(LONG) and not passes:
                        store.set_status(self.conn, self.job, "passed")
                        self.conn.commit()
                    return subprocess.CompletedProcess(cmd, 0, stdout=f'<document name="resume.md">\n{text}</document>\nDone.', stderr="")
                with mock.patch.object(claude_code, "run_process", side_effect=fake), mock.patch.object(pipeline, "_restore", side_effect=held):
                    self.tailor() if itself else self.refresh()
                kind, line = [row for row in self.said() if row[0] == "polished"][-1]
                self.assertNotIn(store.PUT_BACK, line)
                self.assertNotIn("is back as it was", line)
                self.assertIn("that passed isn't back as it was. resume.md couldn't be put back", line)

    def test_nor_when_your_profile_changed_meanwhile(self):
        self.resume.write_text(self.draft + LONG, encoding="utf-8")
        files, kept = [self.resume], {self.resume: self.draft.encode()}
        with mock.patch.object(claude_code, "profile_changes", return_value=["profile/facts.md"]), \
                mock.patch.object(pipeline, "_restore", side_effect=PermissionError(13, "Permission denied")), \
                self.assertRaises(daily.ProfileChanged):
            daily._profile_unchanged(self.conn, self.job, {}, files, kept)
        self.assertIn("isn't back as it was. resume.md couldn't be put back", self.said()[-1][1])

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
        names = pipeline.document_names(CFG, self.row()["company"])
        added = self.folder / f"{names[1]}.pdf"
        added.write_text("1", encoding="utf-8")
        self.writes_made.clear()
        self.assertEqual(pipeline.put_back(files, kept, names), [])
        self.assertEqual(self.writes_made, ["resume.md"])
        self.assertFalse(added.exists())
        self.assertEqual({path.name: path.read_bytes() for path in kept}, {path.name: data for path, data in kept.items()})

    def test_a_full_disk_leaves_the_file_there_whole(self):
        files, kept = pipeline.keep_draft(self.folder, ("resume.md",))
        half = self.draft + "\n- Half.\n"
        self.resume.write_text(half, encoding="utf-8")
        there = sorted(path.name for path in self.folder.iterdir())

        class Full(io.FileIO):
            def write(self, data):
                super().write(bytes(data)[:100])
                raise OSError(28, "No space left on device")
        real = io.open

        def opened(file, mode="r", *args, **kw):
            return Full(file, mode.replace("b", "")) if "w" in mode else real(file, mode, *args, **kw)
        with mock.patch("io.open", opened), mock.patch.object(os, "fdopen", opened):
            self.assertEqual(pipeline.put_back(files, kept), ["resume.md"])
        self.assertEqual(self.resume.read_text(encoding="utf-8"), half)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), there)
        self.assertEqual(pipeline.put_back(files, kept), [])
        self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft)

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
        for module, name in ((pipeline, "keep_draft"), (refresh, "write_posting"), (refresh, "request")):
            with self.subTest(name):
                refresh.begin(self.conn, self.job)
                with mock.patch.object(module, name, side_effect=PermissionError(13, "Permission denied", "resume.md")):
                    self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
                self.assertEqual(self.state()["state"], "failed")
                self.assertRegex(self.state()["detail"], re.compile("permission denied", re.I))


class Killed(BaseException):
    """The process ended there, as a stop or a power cut ends it: nothing after it runs."""


@unittest.skipUnless(importlib.util.find_spec("docx"), "python-docx isn't installed: pip install -r tools/requirements.txt")
class TheBuilder(Built):
    """The builder itself, with a stand-in for LibreOffice that always exits 0, as the real one does when it makes no PDF."""

    def setUp(self):
        super().setUp()
        import build_resume
        self.builder = build_resume
        self.build.side_effect = self.really
        self.makes = lambda docx: True  # Which documents LibreOffice makes a PDF of.
        self.locked: set[str] = set()  # Endings another program has open, so they can't be replaced.
        self.killed_after: int | None = None  # How many files are moved in before the process ends.
        self.moved: list[str] = []
        real, replace = subprocess.run, os.replace

        def run(cmd, **kw):
            if cmd[0] == "pdftotext":
                if not Path(cmd[3]).exists():
                    raise subprocess.CalledProcessError(1, cmd, stderr=b"I/O Error: Couldn't open file")
                return subprocess.CompletedProcess(cmd, 0, stdout=Path(cmd[3]).read_bytes().split(b"\n", 1)[1])
            if cmd[0] != "soffice":
                return real(cmd, **kw)
            for docx in map(Path, cmd[cmd.index("--outdir") + 2:]):
                source = self.resume if "_Resume_" in docx.name else self.letter
                pages = 3 if LONG.strip() in source.read_text(encoding="utf-8") else 1
                if self.makes(docx):
                    text = docx.with_suffix(".txt").read_text(encoding="utf-8")
                    (Path(cmd[cmd.index("--outdir") + 1]) / f"{docx.stem}.pdf").write_text(f"{pages} pages of\n{text}", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        def moving(src, dst):
            if Path(dst).parent == self.folder and checks._built(Path(dst)):
                if Path(dst).suffix in self.locked:
                    raise PermissionError(13, "Permission denied", str(dst))
                if self.killed_after is not None and len(self.moved) >= self.killed_after:
                    raise Killed
                self.moved.append(Path(dst).name)
            return replace(src, dst)
        for target, name, value in ((self.builder, "find_soffice", lambda: "soffice"), (subprocess, "run", run), (os, "replace", moving),
                                    (time, "sleep", lambda seconds: None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.reads_back(True)

    def reads_back(self, there):
        patcher = mock.patch.object(shutil, "which", lambda name, *a, **kw: "pdftotext" if there and name == "pdftotext" else None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def really(self, resume, name, author, paper, letter=None):
        argv = ["build_resume", str(resume), "--name", name, "--author", author, "--paper", paper]
        if letter:
            argv += ["--letter-source", str(letter[0]), "--letter-name", letter[1]]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                self.builder.main()
            except SystemExit as err:
                raise subprocess.CalledProcessError(1, argv, stderr=str(err.code)) from None
        self.said_by_builder = out.getvalue()
        return ""

    def finish(self):
        return pipeline.finish_job(self.conn, CFG, self.job)

    def changed(self):
        return pipeline.changed_since_check(store.job_dict(self.row()), CFG, store.ROOT)

    def folders(self):
        return [path.name for path in self.folder.iterdir() if path.is_dir()]

    def test_a_build_leaves_the_whole_set_and_nothing_else(self):
        self.assertTrue(self.finish()["ok"])
        self.assertEqual({Path(name).suffix for name in self.documents()}, {".docx", ".pdf", ".txt"})
        self.assertEqual(self.folders(), [])
        self.assertIn(str(self.folder / next(name for name in self.documents() if name.endswith(".pdf"))), self.said_by_builder)

    def test_a_missing_pdf_fails_the_build(self):
        for there in (True, False):
            for old in (True, False):
                with self.subTest(pdftotext=there, old_set=old):
                    self.reads_back(there)
                    self.makes = lambda docx: True
                    self.resume.write_text(self.draft, encoding="utf-8")
                    for path in pipeline.built_now(self.folder):
                        path.unlink()
                    if old:
                        self.assertTrue(self.finish()["ok"])
                    before = self.documents()
                    self.resume.write_text(self.draft + "\n- Fixed.\n", encoding="utf-8")
                    self.makes = lambda docx: False
                    report = self.finish()
                    self.assertFalse(report["ok"])
                    self.assertEqual(self.row()["status"], "needs_fix")
                    said = " ".join(report["errors"])
                    self.assertIn("Build failed: Making the PDF failed", said)
                    self.assertIn("_Resume_", said)
                    self.assertEqual(pipeline.build_trouble(store.job_dict(self.row())), "converter")
                    self.assertEqual(self.documents(), before)
                    self.assertEqual(self.folders(), [])

    def test_an_empty_pdf_is_a_missing_one(self):
        made = self.builder.export_pdfs

        def empty(docxs):
            made(docxs)
            for docx in docxs:
                docx.with_suffix(".pdf").write_bytes(b"")
        with mock.patch.object(self.builder, "export_pdfs", empty):
            self.assertIn("Making the PDF failed", " ".join(self.finish()["errors"]))
        self.assertEqual(self.documents(), {})

    def test_one_missing_of_two_keeps_both_back(self):
        self.conn.execute("UPDATE jobs SET company = ?, title = ? WHERE id = ?", (*LETTER_ROLE, self.job))
        self.letter.write_text(LETTER, encoding="utf-8")
        self.makes = lambda docx: "_Resume_" in docx.name
        report = self.finish()
        self.assertIn("_Cover_Letter_", " ".join(report["errors"]))
        self.assertEqual(self.documents(), {})

    def test_a_document_that_cant_be_replaced_fails_it_and_leaves_the_old_set_whole(self):
        for ending in (".pdf", ".docx", ".txt"):
            with self.subTest(ending):
                self.locked.clear()
                self.resume.write_text(self.draft, encoding="utf-8")
                self.assertTrue(self.finish()["ok"])
                before = self.documents()
                self.locked.add(ending)
                self.resume.write_text(self.draft + "\n- Fixed.\n", encoding="utf-8")
                report = self.finish()
                self.assertFalse(report["ok"])
                self.assertEqual(self.row()["status"], "needs_fix")
                said = " ".join(report["errors"])
                name = next(name for name in before if name.endswith(ending))
                self.assertIn(f"{name} couldn't be replaced", said)
                self.assertIn("Close it", said)
                self.assertNotIn(" ... ", said)
                self.assertTrue(checks.unfixable(report))
                self.assertEqual(self.documents(), before)
                self.assertEqual(self.folders(), [])
                # Closed, it builds.
                self.locked.clear()
                self.assertTrue(self.finish()["ok"])
                self.assertEqual(self.changed(), [])

    def test_a_draft_too_long_still_shows_its_own_pdf(self):
        self.assertTrue(self.finish()["ok"])
        self.resume.write_text(self.draft + LONG, encoding="utf-8")
        report = self.finish()
        self.assertIn("is 3 pages", " ".join(report["errors"]))
        for name, data in self.documents().items():
            if name.endswith(".pdf"):
                self.assertIn(b"day after day", data)

    def test_a_pdf_that_wont_read_back_is_its_own_too(self):
        with mock.patch.object(self.builder, "pdf_text", return_value="Nothing"):
            self.assertIn("would not parse", " ".join(self.finish()["errors"]))
        self.assertIn(".pdf", {Path(name).suffix for name in self.documents()})

    def test_a_stop_in_the_middle_of_the_move_shows_as_changed_and_check_again_builds_it(self):
        for moved in (0, 1, 2):
            with self.subTest(moved=moved):
                self.killed_after = None
                self.resume.write_text(self.draft, encoding="utf-8")
                self.assertTrue(self.finish()["ok"])
                self.resume.write_text(self.draft + "\n- Fixed.\n", encoding="utf-8")
                self.moved.clear()
                self.killed_after = moved
                with self.assertRaises(Killed):
                    self.finish()
                self.conn.rollback()
                self.assertEqual(len(self.moved), moved)
                self.assertTrue(self.changed())
                self.assertEqual(pipeline.ready_to_send(self.conn, CFG), [])
                self.killed_after = None
                self.assertTrue(self.finish()["ok"])
                self.assertEqual(self.changed(), [])

    def test_what_a_killed_build_left_is_cleared_and_nothing_of_yours_is(self):
        prefix = self.builder.BUILDING
        old, new, yours = (self.folder / name for name in (f"{prefix}abc", f"{prefix}def", "building-notes"))
        for path in (old, new, yours):
            path.mkdir()
            (path / "kept.txt").write_text("x", encoding="utf-8")
        for path in (old, yours):
            os.utime(path, (time.time() - 7200,) * 2)
        self.assertTrue(self.finish()["ok"])
        self.assertEqual(sorted(self.folders()), sorted([new.name, yours.name]))


if __name__ == "__main__":
    unittest.main()
