"""A draft is judged by posting.md, the posting it was written from, and by the job's text as it is now, together (#782). Its
pass covers posting.md too, and one from before it did, or with none there, says nothing about it."""
import json
import unittest
from unittest import mock

from support import CFG, WORKSPACE

from pyrite import answers, checks, drafts, pipeline, recheck, store
from test_job_renamed import Checked
from test_recheck_blocked import Updated

SKILL = "Terraform"  # In none of the example's sources, so a bullet opening with it is caught only by a posting that names it.
BULLET = f"\n- {SKILL} modules for the test bench.\n"
ASKS, SILENT = f"You will use {SKILL} here.", "You will write firmware here."


class Covered(Checked):
    def setUp(self):
        super().setUp()
        self.posting = self.folder / "posting.md"
        self.addCleanup(lambda: self.posting.rmdir() if self.posting.is_dir() else self.posting.unlink(True))

    def texts(self, saved, now):
        """posting.md as the draft was written from it, and the job's text as it is now."""
        self.rename(description=saved)
        pipeline.write_posting(self.folder, self.row())
        self.rename(description=now)

    def unvouched(self):
        job = self.row()
        return checks.not_covered(self.folder, CFG, job["check_result"], job)


class APass(Covered):
    def setUp(self):
        super().setUp()
        self.texts(SILENT, SILENT)
        self.pass_it()

    def test_a_change_to_the_saved_posting_takes_a_draft_off_ready_until_it_is_checked(self):
        self.assertEqual((self.changed(), self.unvouched()), ([], ""))
        was = self.posting.read_text(encoding="utf-8")
        for name, change in (("edited", lambda: self.posting.write_text(was + "On site.\n", encoding="utf-8")), ("gone", self.posting.unlink)):
            with self.subTest(name):
                change()
                self.assertEqual(self.changed(), ["posting.md"])
                self.assertIn("posting.md changed after the assay passed", self.unvouched())
                self.assertEqual(pipeline.ready_to_send(self.conn, CFG), [])
                self.pass_it()
                self.assertEqual((self.changed(), self.unvouched()), ([], ""))
                self.posting.write_text(was, encoding="utf-8")
                self.pass_it()

    def test_the_same_posting_saved_another_way_is_no_change(self):
        was = self.posting.read_text(encoding="utf-8")
        for name, text in (("Windows line ends", was.replace("\n", "\r\n")), ("spaces", was.replace("write firmware", "write  firmware") + "\n\n"),
                           ("another day", was.replace("- **Saved:** 2", "- **Saved:** 1"))):
            with self.subTest(name):
                self.posting.write_bytes(text.encode())
                self.assertEqual((self.changed(), self.unvouched()), ([], ""))

    def test_the_jobs_own_text_changing_leaves_the_pass(self):
        self.rename(description=ASKS)
        self.assertEqual((self.changed(), self.unvouched()), ([], ""))

    def test_a_pass_that_never_covered_it_is_unknown_not_changed(self):
        found = self.verdict()
        del found[checks.WRITTEN_FROM]
        self.rename(check_result=json.dumps(found))
        self.posting.write_text("# Another\n\n- **Saved:** 2026-01-02\n\nAnother posting.\n", encoding="utf-8")
        self.assertEqual((self.changed(), self.unvouched()), ([], ""))
        # Nor does one made with none there, once a run saves the posting beside the draft.
        self.posting.unlink()
        self.pass_it()
        self.assertNotIn(checks.WRITTEN_FROM, self.verdict())
        pipeline.write_posting(self.folder, self.row(), overwrite=False)
        self.assertEqual((self.changed(), self.unvouched()), ([], ""))

    def test_a_fact_added_leaves_a_draft_whose_posting_changed_for_you(self):
        facts = WORKSPACE / checks.FACTS_FILE
        before = facts.read_bytes()
        self.addCleanup(facts.write_bytes, before)
        self.posting.write_text(self.posting.read_text(encoding="utf-8") + "On site.\n", encoding="utf-8")
        facts.write_bytes(before + b"- Ran the bench's weekly review\n")
        self.assertEqual(pipeline.recheck_after_facts(self.conn, CFG, before)["checked"], 0)


class BothRead(Covered):
    def check(self):
        job = self.row()
        return checks.check_application(self.folder, CFG, job["company"], job["title"], job["description"])

    def blocked(self):
        return [error for error in self.check()["errors"] if SKILL in error]

    def test_a_skill_copied_from_either_blocks_whatever_the_other_says(self):
        self.resume.write_text(self.resume.read_text(encoding="utf-8") + BULLET, encoding="utf-8")
        lowercase = f"You will use {SKILL.lower()} here."  # By itself it says the word is no name.
        for saved, now in ((ASKS, ASKS), (ASKS, SILENT), (SILENT, ASKS), (ASKS, lowercase), (lowercase, ASKS)):
            with self.subTest(saved=saved, now=now):
                self.texts(saved, now)
                self.assertEqual(len(self.blocked()), 1)
                job = self.row()
                self.assertTrue(any(SKILL in error for error in drafts.preview(self.conn, CFG, self.job, {})["resume"]["errors"]))
                self.rename(status="needs_fix")
                with mock.patch.object(checks, "confirmable", wraps=checks.confirmable) as asked:
                    drafts.confirmable(self.row(), CFG)
                self.assertEqual({job["description"], checks.saved_posting(self.folder)}, {asked.call_args.args[6], asked.call_args.kwargs["written_from"]} - {""})
                self.rename(status="ready")
        self.texts(SILENT, SILENT)
        self.assertEqual(self.blocked(), [])

    def test_the_saved_posting_only_adds_blocks(self):
        """A requisition number and a call for AI skills let a draft say more, so only the job's text now gives them."""
        self.letter.write_text(self.letter.read_text(encoding="utf-8").replace("I write", "It is requisition REQ-14879. I write"), encoding="utf-8")
        said = "Requisition ID: REQ-14879. You will use AI coding tools and prompt engineering."
        self.texts(said, said)
        self.assertEqual(self.check()["errors"], [])
        self.texts(said, SILENT)
        self.assertTrue(any("14879" in error for error in self.check()["errors"]))
        with mock.patch.object(checks, "_sealed_sources", wraps=checks._sealed_sources) as read:
            self.check()
        self.assertFalse(read.call_args.kwargs["ai"])

    def test_an_answer_is_held_to_both(self):
        self.texts(ASKS, SILENT)
        answers.save_questions(self.conn, self.job, "What do you use?")
        self.claude(f'<answer n="1">\n{SKILL} is what I use.\n</answer>\n')
        answers.begin(self.conn, self.job)
        answers.run(self.conn, CFG, self.job, claude="claude")
        shown = answers.panel(self.row(), CFG)["questions"][0]
        self.assertFalse(shown["ok"])
        self.assertTrue(any(SKILL in error for error in shown["errors"]))

    def test_a_posting_that_cant_be_read_is_never_taken_for_none(self):
        self.texts(SILENT, SILENT)
        self.pass_it()
        self.posting.write_bytes(self.posting.read_bytes().replace(b"firmware", b"firmware \x96 caf\xe9"))  # Saved in another encoding.
        self.assertEqual(self.changed(), ["posting.md"])
        self.pass_it()
        self.posting.unlink()
        self.posting.mkdir()  # What no system reads as a file.
        self.assertEqual(self.changed(), ["posting.md"])
        self.assertTrue(any("Couldn't read posting.md" in error for error in self.check()["errors"]))


class CheckedByItself(Updated):
    """After an update to the check (#895), a blocked draft whose posting.md changed is yours to look at."""

    def test_only_one_whose_posting_is_as_it_was(self):
        folder, sources = self.folder(self.job), recheck._now()

        def checkable():
            return recheck._checkable(self.conn, CFG, self.row(), sources)
        self.assertTrue(checkable())  # With none there, and one saved since says nothing.
        pipeline.write_posting(folder, self.row())
        self.assertTrue(checkable())
        with self.refusing(self.job):
            pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(self.verdict()).replace(checks.CHECKER_VERSION, "1.0 + pyrite 1"), self.job))
        self.assertTrue(checkable())
        path = folder / "posting.md"
        path.write_text(path.read_text(encoding="utf-8") + "On site.\n", encoding="utf-8")
        self.assertFalse(checkable())
        ready = store.get_job(self.conn, self.ready)
        self.assertTrue(recheck._checkable(self.conn, CFG, ready, sources))


if __name__ == "__main__":
    unittest.main()
