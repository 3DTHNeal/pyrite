"""The job panel's Documents, one screen for three moments: a blocked draft, one to read and send, and what was sent. Each
has the document itself in view and everything that isn't that moment's folded (#686, #687, #688)."""
import unittest
import unittest.mock as mock

import support
from support import CFG, LETTER, RESUME, WORKSPACE

from pyrite import checks, refresh, store, tasks
from test_job_panel import HONEST, WARNED, Panel, node

assert support  # imported first, for the throwaway workspace

BUILT = ("Jordan_Ellis_Resume_Acme_Robotics", "Jordan_Ellis_Cover_Letter_Acme_Robotics")
# What Documents holds, top to bottom: each part by its heading or its first line, and each fold as open or shut.
PARTS = """() => [...document.querySelectorAll("#job-panel-documents h3, #job-panel-documents [role=heading], #job-panel-documents summary")]
  .filter((el) => el.checkVisibility() && !(el.tagName === "H3" && el.closest("summary")))
  .map((el) => el.innerText.trim().toLowerCase() + (el.tagName === "SUMMARY" ? (el.parentElement.open ? " (open)" : " (shut)") : ""))"""
BUTTONS = """() => [...document.querySelectorAll("#job-panel-documents button, #job-panel-documents a.btn")]
  .filter((el) => el.checkVisibility()).map((el) => el.innerText)"""


class Documents(Panel):
    def setUp(self):
        super().setUp()
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")

    def shown(self, page, _dialogs=None) -> tuple[list[str], list[str]]:
        return page.evaluate(PARTS), page.evaluate(BUTTONS)

    def send(self, *suffixes: str) -> None:
        for name in BUILT:
            for suffix in suffixes:
                (self.folder / f"{name}{suffix}").write_bytes(b"built")
        store.set_status(self.conn, self.job, "applied", "", 7)
        self.conn.execute("UPDATE jobs SET applied_at = '2026-01-22T18:00:00+00:00' WHERE id = ?", (self.job,))
        self.conn.commit()


class ReadItThenSendIt(Documents):
    """A draft that passed: its verdict, the draft with the resume open, then what most drafts don't need (#688)."""

    def test_the_draft_comes_right_after_its_verdict(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            page.set_viewport_size({"width": 1280, "height": 800})
            text = page.locator("#drawer .draft-pre").first
            return *self.shown(page), page.locator("#drawer .verdict").inner_text(), text.bounding_box()["y"], text.inner_text()
        parts, buttons, verdict, top, text = self.panel(look)
        self.assertEqual(parts, ["the assay passed this draft", "the draft", "resume (open)", "cover letter (shut)",
                                 "application questions (shut)", "rewrite or prepare (shut)", "fit and interview notes (shut)"])
        self.assertEqual(buttons, ["Edit"])
        self.assertEqual(verdict, "The assay passed this draft just now. Nothing it was checked against has changed since.")
        self.assertLess(top, 500, "the resume's first lines are in view")
        self.assertEqual(text.strip(), RESUME.strip())

    def test_what_the_assay_warns_of_stays_with_the_verdict(self):
        self.assertTrue(self.draft(RESUME + WARNED)["ok"])
        (parts, _buttons), verdict = self.panel(lambda page, _dialogs: (self.shown(page), page.locator("#drawer .verdict").inner_text()))
        self.assertEqual(parts[:4], ["passed, with 1 thing worth a look", "the draft", "resume (open)", "cover letter (shut)"])
        self.assertEqual(verdict, "Passed, with 1 thing worth a look\n\nChecked just now. Nothing it was checked against has changed since.")
        below = self.panel(lambda page, _dialogs: page.evaluate("""() => { const look = [...document.querySelectorAll("#job-panel-documents strong")]
          .find((el) => el.innerText === "Worth a look"); return Boolean(look.compareDocumentPosition(document.querySelector("#drawer .draft-pre")) & 4); }"""))
        self.assertTrue(below, "it's read before the draft")

    def test_a_draft_changed_since_asks_for_a_check_first(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        (self.folder / "resume.md").write_text(RESUME + "\n- Another line.\n", encoding="utf-8")
        said, buttons = self.panel(lambda page, _dialogs: (page.locator("#job-panel-documents .callout").first.inner_text(), page.evaluate(BUTTONS)))
        self.assertEqual(said.split("\n\n")[:2], ["Changed since the assay passed it", "resume.md changed after the assay passed it. Check it "
                                                 "again before you send it."])
        self.assertEqual(buttons, ["Check again", "Edit"])

    def test_a_draft_an_older_assay_passed_says_so_in_a_sentence(self):
        # "the assay changed after this draft passed", with a small letter, was the first thing seen after an update (#705).
        with mock.patch.object(checks, "CHECKER_VERSION", "1.0.0 + pyrite 1"):
            self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .callout").first.inner_text())
        self.assertIn("The assay was updated since it passed this. Check it again before you send it.", said)

    def test_a_job_with_no_draft_has_nothing_to_unfold(self):
        parts, buttons = self.panel(self.shown)
        self.assertNotIn("rewrite or prepare (open)", parts)
        self.assertNotIn("Refresh resume", buttons)

    def test_a_fold_stays_as_you_left_it_when_the_panel_is_drawn_again(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            page.click("#drawer summary:text-is('Resume')")
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.fill("#drawer .rewrite-ask", "lead with the test rig")
            page.evaluate("(id) => openJob(id)", self.job)
            page.wait_for_timeout(200)
            again = page.evaluate(PARTS)
            page.reload()
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            page.click("#drawer [role=tab]:text-is('Documents')")
            return again, page.evaluate(PARTS)
        again, fresh = self.panel(look)
        self.assertIn("resume (shut)", again)
        self.assertIn("rewrite or prepare (open)", again)
        self.assertIn("resume (open)", fresh)
        self.assertIn("rewrite or prepare (shut)", fresh)

    def test_a_rewrite_started_from_the_fold_puts_you_on_the_note_that_its_going(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def started(conn, job_id, *_args, **_kw):
            refresh.begin(conn, job_id)

        def look(page, _dialogs):
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.click("#drawer button:text-is('Refresh resume')")
            page.wait_for_selector("#drawer .refresh-going")
            page.wait_for_timeout(200)
            return page.evaluate("""() => { const el = document.activeElement, box = el.getBoundingClientRect();
              return [el.className, el.innerText.split("\\n")[0], box.top >= 0 && box.bottom <= innerHeight]; }""")
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(refresh, "start", side_effect=started):
            cls, said, seen = self.panel(look)
        self.assertIn("refresh-going", cls)
        self.assertEqual((said, seen), ("Claude is rewriting this resume", True))


class BlockedDraft(Documents):
    """A blocked draft: what blocked it and its ways out, then the document that's blocked, open (#686)."""

    def test_the_rest_is_folded_in_the_order_it_had(self):
        self.assertFalse(self.draft(RESUME + "\n- Ran 77 rigs.\n")["ok"])

        def look(page, _dialogs):
            return *self.shown(page), page.locator("#drawer .job-actions .btn.primary").inner_text()
        parts, buttons, main = self.panel(look)
        self.assertEqual(parts, ["the assay blocked this draft", "true, but still blocked? (shut)", "rewrite or prepare (shut)",
                                 "the draft", "resume (open)", "cover letter (shut)", "application questions (shut)", "fit and interview notes (shut)"])
        self.assertEqual(buttons, ["Add it to your fact bank", "Check again", "Edit"])
        self.assertEqual(main, "Refresh resume")

    def test_the_document_open_is_the_one_thats_blocked(self):
        (self.folder / "cover-letter.md").write_text(LETTER.rstrip("\n") + "\n\nI ran 77 rigs.\n", encoding="utf-8")
        self.assertFalse(self.draft(RESUME)["ok"])
        parts, _buttons = self.panel(self.shown)
        self.assertIn("resume (shut)", parts)
        self.assertIn("cover letter (open)", parts)

    def test_a_line_to_confirm_keeps_its_place(self):
        self.assertFalse(self.draft(RESUME.replace("- Software lead on 3 robot launches.", HONEST, 1))["ok"])
        parts, _buttons = self.panel(self.shown)
        self.assertLess(parts.index("is this line true as written?"), parts.index("the draft"))


class WhatYouSent(Documents):
    """What you sent, as the two files a person opens, with the rest a fold away (#687)."""

    def look(self, page, _dialogs):
        page.set_viewport_size({"width": 1280, "height": 800})
        parts, buttons = self.shown(page)
        box = page.locator("#job-panel-documents .callout").first.inner_text()
        text = page.locator("#drawer .draft-pre").first
        text = text.inner_text() if text.count() else ""
        fold = page.locator("#job-panel-documents .more-files summary")
        if fold.count():
            fold.click()
        return parts, buttons, box, text, page.locator("#job-panel-documents .more-files a").evaluate_all(
            "(all) => all.map((a) => [a.innerText, decodeURIComponent(a.getAttribute('href'))])")

    def test_two_buttons_one_sentence_and_the_resume_in_view(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.send(".docx", ".pdf", ".txt")
        parts, buttons, box, text, files = self.panel(self.look)
        self.assertEqual(parts, ["what you sent on jan 22", "all files (8) (shut)", "resume (open)", "cover letter (shut)", "fit and interview notes (shut)"])
        self.assertEqual(buttons, ["Resume (.pdf)", "Cover letter (.pdf)"])
        self.assertIn("Kept as they were. Nothing changes them now.", box)
        for gone in ("Frozen", "Acme", "new application gets a new job", "can't be edited"):
            self.assertNotIn(gone, box)
        self.assertEqual(text.strip(), RESUME.strip())
        self.assertEqual(sorted(label for label, _href in files),
                         sorted(f"{kind} ({suffix})" for kind in ("Resume", "Cover letter") for suffix in (".pdf", ".docx", ".txt", ".md")))
        self.assertTrue(all("/sent/" in href for _label, href in files), files)

    def test_with_no_pdf_its_the_one_that_was_sent(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.send(".docx")
        self.assertEqual(self.panel(self.look)[1], ["Resume (.docx)", "Cover letter (.docx)"])

    def test_the_text_is_what_was_sent_and_not_the_folders_since(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.send(".pdf")
        (self.folder / "resume.md").write_text("# Someone else\n", encoding="utf-8")
        parts, _buttons, box, text, _files = self.panel(self.look)
        self.assertEqual(parts[0], "changed after sending")
        self.assertIn("The sent copies below are the record", box)
        self.assertEqual(text.strip(), RESUME.strip())

    def test_with_no_copy_kept_it_says_so_and_calls_the_folders_text_the_draft(self):
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = '2026-01-22T18:00:00+00:00' WHERE id = ?", (self.job,))
        self.conn.commit()
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        parts, buttons, box, _text, files = self.panel(self.look)
        self.assertEqual((parts[:2], buttons, files), (["you applied on jan 22", "the draft"], [], []))
        self.assertIn("the folder's files may not match", box)

    def test_which_file_is_which(self):
        def docs(*names, **job):
            return node(["uploadKind", "sentKind", "sentDocs"], f"(({{resume, letter}}) => [resume, letter])(sentDocs({{sent_files: {list(names)}, "
                        f"url: {job.get('url', '')!r}}}))")
        for names, url, found in (
            (["a/sent/J_Resume_Co.docx", "a/sent/J_Resume_Co.pdf", "a/sent/resume.md"], "", ["a/sent/J_Resume_Co.pdf", None]),
            # Workday takes the Word file, so that's the one that went.
            (["a/sent/J_Resume_Co.docx", "a/sent/J_Resume_Co.pdf"], "https://co.myworkdayjobs.com/1", ["a/sent/J_Resume_Co.docx", None]),
            (["a/sent/resume.md", "a/sent/cover-letter.md", "a/sent/answers.md"], "", ["a/sent/resume.md", "a/sent/cover-letter.md"]),
            # An employer with the word in its name.
            (["a/sent/J_Cover_Letter_Resume_Genius.pdf", "a/sent/J_Resume_Resume_Genius.pdf"], "",
             ["a/sent/J_Resume_Resume_Genius.pdf", "a/sent/J_Cover_Letter_Resume_Genius.pdf"]),
            ([], "", [None, None])):
            with self.subTest(names=names):
                self.assertEqual(docs(*names, url=url), found)


assert CFG and WORKSPACE

if __name__ == "__main__":
    unittest.main()
