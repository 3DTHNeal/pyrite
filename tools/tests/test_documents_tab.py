"""The job panel's Documents, one screen for three moments: a blocked draft, one to read and send, and what was sent. Each
has the document itself in view and everything that isn't that moment's folded (#686, #687, #688)."""
import json
import re
import unittest
import unittest.mock as mock

import support
from support import CFG, LETTER, RESUME, WORKSPACE

from pyrite import checks, claude_code, refresh, server, store, tasks
from test_job_panel import HONEST, WARNED, Panel, node

assert support  # imported first, for the throwaway workspace

BUILT = ("Jordan_Ellis_Resume_Acme_Robotics", "Jordan_Ellis_Cover_Letter_Acme_Robotics")
# What Documents holds, top to bottom: each part by its heading or its first line, and each fold as open or shut.
PARTS = """() => [...document.querySelectorAll("#job-panel-documents h3, #job-panel-documents [role=heading], #job-panel-documents summary")]
  .filter((el) => el.checkVisibility() && !(el.tagName === "H3" && el.closest("summary")))
  .map((el) => el.innerText.trim().toLowerCase() + (el.tagName === "SUMMARY" ? (el.parentElement.open ? " (open)" : " (shut)") : ""))"""
BUTTONS = """() => [...document.querySelectorAll("#job-panel-documents button, #job-panel-documents a.btn")]
  .filter((el) => el.checkVisibility()).map((el) => el.innerText)"""


def words(text: str) -> list[str]:
    """A draft's words in order, without a mark that stands alone or a heading's separators. Nothing else is left out."""
    return [word for word in text.replace("|", " ").split() if word not in {"#", "##", "###", "####", "=", "@", "~", "*", "+", "-"}]


def source_words(text: str) -> list[str]:
    """The words of a draft's file, less the asterisks round what's bold."""
    return words(re.sub(r"\*\*(.+?)\*\*", r"\1", text))


class Documents(Panel):
    def setUp(self):
        super().setUp()
        (self.folder / "cover-letter.md").write_text(LETTER, encoding="utf-8")

    def shown(self, page, _dialogs=None) -> tuple[list[str], list[str]]:
        return page.evaluate(PARTS), page.evaluate(BUTTONS)

    def built(self, *suffixes: str) -> None:
        """The draft's documents, in its folder and on the job as its build leaves them."""
        paths = [self.folder / f"{name}{suffix}" for name in BUILT for suffix in suffixes]
        for path in paths:
            path.write_bytes(b"built")
        self.conn.execute("UPDATE jobs SET files = ? WHERE id = ?", (json.dumps([path.relative_to(WORKSPACE).as_posix() for path in paths]), self.job))
        self.conn.commit()

    def send(self, *suffixes: str) -> None:
        for name in BUILT:
            for suffix in suffixes:
                (self.folder / f"{name}{suffix}").write_bytes(b"built")
        store.set_status(self.conn, self.job, "applied", "", 7)
        self.conn.execute("UPDATE jobs SET applied_at = '2026-01-22T18:00:00+00:00', applied_day = '2026-01-22' WHERE id = ?", (self.job,))
        self.conn.commit()


class ReadItThenSendIt(Documents):
    """A draft that passed: its verdict, the draft with the resume open, then what most drafts don't need (#688)."""

    def test_the_draft_comes_right_after_its_verdict(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            page.set_viewport_size({"width": 1280, "height": 800})
            text = page.locator("#drawer .draft-drawn").first
            return *self.shown(page), page.locator("#drawer .verdict").inner_text(), text.bounding_box()["y"], text.inner_text()
        parts, buttons, verdict, top, text = self.panel(look)
        self.assertEqual(parts, ["the assay passed this draft", "the draft", "resume (open)", "cover letter (shut)",
                                 "application questions (shut)", "rewrite or prepare (shut)", "fit and interview notes (shut)"])
        self.assertEqual(buttons, ["Edit"])
        self.assertEqual(verdict, "The assay passed this draft just now. Nothing it was checked against has changed since.")
        self.assertLess(top, 500, "the resume's first lines are in view")
        self.assertEqual(words(text), source_words(RESUME))

    def test_what_the_assay_warns_of_stays_with_the_verdict(self):
        self.assertTrue(self.draft(RESUME + WARNED)["ok"])
        (parts, _buttons), verdict = self.panel(lambda page, _dialogs: (self.shown(page), page.locator("#drawer .verdict").inner_text()))
        self.assertEqual(parts[:4], ["passed, with 1 thing worth a look", "the draft", "resume (open)", "cover letter (shut)"])
        self.assertEqual(verdict, "Passed, with 1 thing worth a look\n\nChecked just now. Nothing it was checked against has changed since.")
        below = self.panel(lambda page, _dialogs: page.evaluate("""() => { const look = [...document.querySelectorAll("#job-panel-documents strong")]
          .find((el) => el.innerText === "Worth a look"); return Boolean(look.compareDocumentPosition(document.querySelector("#drawer .draft-drawn")) & 4); }"""))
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
        with mock.patch.object(claude_code, "spawn_worker") as worker:  # Opening the page has it checked again (#813).
            said = self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .callout").first.inner_text())
        worker.assert_called_once()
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

    def test_the_note_that_its_going_takes_the_keyboard_as_soon_as_its_shown(self):
        # It waited for the page's own list, which can take a while, with the keyboard nowhere until then.
        self.assertTrue(self.draft(RESUME)["ok"])

        def started(conn, job_id, *_args, **_kw):
            refresh.begin(conn, job_id)

        def look(page, _dialogs):
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            support.Held(page, "**/api/state")  # Never answered.
            page.click("#drawer button:text-is('Refresh resume')")
            page.wait_for_function("() => document.activeElement.classList.contains('refresh-going')", timeout=5000)
            return True
        with mock.patch.object(tasks, "not_ready", return_value=None), mock.patch.object(refresh, "start", side_effect=started):
            self.assertTrue(self.panel(look))


# What has focus, and whether it and the header's main button are in view.
AT = """() => { const el = document.activeElement, seen = (one) => { const box = one.getBoundingClientRect(); return box.top >= 0 && box.bottom <= innerHeight; };
  return {cls: el.className, said: el.innerText.split("\\n")[0], seen: seen(el), main: seen(document.querySelector("#drawer .job-actions .btn.primary"))}; }"""


class RewriteEnds(Documents):
    """A rewrite you asked for, ending with the panel open (#710)."""
    BAD = RESUME + "\n- Ran 77 rigs.\n"

    def ends(self, page, resume: str = RESUME, said: str = "Rewrote it.", kind: str = refresh.DONE) -> None:
        """The run's end as its worker leaves it, then the page's own look at it."""
        self.draft(resume)
        store.log_event(self.conn, self.job, kind, said)
        self.conn.commit()
        page.evaluate("() => look()")
        page.wait_for_function("() => !document.querySelector('#drawer .refresh-going')")
        page.wait_for_timeout(300)

    def going(self, page, which: str = "resume") -> None:
        """The run under way, and you on the note that it is, where pressing its button leaves you."""
        refresh.begin(self.conn, self.job, which)
        self.conn.commit()
        page.evaluate("async (id) => { await refresh(); await openJob(id); goToFix(null, '#drawer .refresh-going'); }", self.job)

    def test_the_verdict_has_focus_with_i_applied_in_view_and_one_line_says_what_was_kept(self):
        self.assertFalse(self.draft(self.BAD)["ok"])

        def look(page, _dialogs):
            page.set_viewport_size({"width": 1280, "height": 800})
            self.going(page)
            self.ends(page)
            return page.evaluate(AT), page.locator("#job-panel-documents .rewritten").inner_text(), page.locator("#drawer .verdict").inner_text(), \
                page.evaluate("() => document.getElementById('said').textContent")
        at, line, verdict, said = self.panel(look)
        self.assertIn("verdict", at["cls"])
        self.assertEqual((at["seen"], at["main"]), (True, True))
        self.assertEqual(line, "Resume rewritten just now. The one before is in resume.previous.md.")
        # You've just seen what the one before was blocked for.
        self.assertEqual(verdict, "The assay passed this draft just now. Nothing it was checked against has changed since.")
        self.assertIn("Refresh resume for Acme", said)
        self.assertNotIn("checked again", said, "one end, said once")

    def test_the_panels_own_wait_for_the_run_ends_there_too(self):
        self.assertFalse(self.draft(self.BAD)["ok"])

        def look(page, _dialogs):
            self.going(page)
            self.draft(RESUME)
            store.log_event(self.conn, self.job, refresh.DONE, "Rewrote it.")
            self.conn.commit()
            page.evaluate("(id) => watchRefresh(id)", self.job)
            page.wait_for_timeout(300)
            return page.evaluate(AT)
        at = self.panel(look)
        self.assertIn("verdict", at["cls"])
        self.assertTrue(at["main"])

    def test_nothing_pulls_you_back_once_youve_moved_on(self):
        self.assertFalse(self.draft(self.BAD)["ok"])

        def typing(page, _dialogs):
            self.going(page)
            page.fill("#drawer [aria-label='Note for this update']", "half a no")
            self.ends(page)
            return page.evaluate("() => [document.activeElement.getAttribute('aria-label'), document.activeElement.value]")

        def elsewhere(page, _dialogs):
            self.going(page)
            page.click("#drawer [role=tab]:text-is('Posting')")
            self.ends(page)
            return page.evaluate("() => [document.activeElement.innerText, drawerTab]")

        def reading(page, _dialogs):
            page.set_viewport_size({"width": 1280, "height": 500})
            self.going(page)
            page.evaluate("() => { const drawer = document.getElementById('drawer'); drawer.scrollTop = drawer.scrollHeight; }")
            self.ends(page)
            return page.evaluate("() => [document.querySelector('#drawer .verdict').getBoundingClientRect().bottom < 0, document.activeElement.className]")
        self.assertEqual(self.panel(typing), ["Note for this update", "half a no"])
        self.draft(self.BAD)
        self.assertEqual(self.panel(elsewhere), ["Posting", "posting"])
        self.draft(self.BAD)
        above, cls = self.panel(reading)
        self.assertTrue(above, "scrolled to read on, it stays there")
        self.assertIn("verdict", cls, "the keyboard goes on from the verdict, which took the note's place")

    def test_a_run_that_failed_puts_you_on_why(self):
        self.assertFalse(self.draft(self.BAD)["ok"])

        def look(page, _dialogs):
            self.going(page)
            self.ends(page, resume=self.BAD, said="Claude said no. The earlier draft is still in place.", kind=refresh.FAILED)
            return page.evaluate(AT)
        at = self.panel(look)
        self.assertEqual((at["said"], at["seen"]), ("Last Refresh resume failed, just now", True))

    def lines(self, which: str, said: str = "Led with the test rig.", draft: str = RESUME) -> list[str]:
        self.draft(self.BAD)
        refresh.begin(self.conn, self.job, which)
        self.draft(draft)
        store.log_event(self.conn, self.job, refresh.DONE, said)
        self.conn.commit()
        return self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .rewritten").all_inner_texts())

    def test_each_rewrite_names_its_own_files(self):
        self.assertEqual(self.lines("letter"), ["Cover letter rewritten just now. The one before is in cover-letter.previous.md."])
        self.assertEqual(self.lines("again"), ["Draft rewritten just now. The one before is in resume.previous.md, cover-letter.previous.md and notes.previous.md."])

    def test_one_that_changed_nothing_doesnt_say_it_was_rewritten(self):
        self.assertEqual(self.lines("resume", refresh.left_as_it_was("resume")), ["Claude left the resume as it was, just now."])

    def test_a_draft_still_blocked_keeps_what_the_run_said(self):
        self.assertEqual(self.lines("letter", refresh.STILL_BLOCKED, self.BAD), [])
        said = self.panel(lambda page, _dialogs: page.locator("#job-panel-documents").inner_text())
        self.assertIn(refresh.STILL_BLOCKED, said)

    def test_once_sent_nothing_asks_you_to_read_the_rewrite(self):
        self.assertEqual(len(self.lines("resume")), 1)
        self.send(".pdf")
        said = self.panel(lambda page, _dialogs: page.locator("#job-panel-documents").inner_text())
        self.assertNotIn("before you send it", said)

    def test_a_pass_that_came_after_the_rewrite_still_says_what_the_first_was_blocked_for(self):
        self.lines("letter", refresh.STILL_BLOCKED, self.BAD)
        self.conn.execute("UPDATE events SET ts = '2026-01-22T18:00:00+00:00' WHERE kind = ?", (refresh.DONE,))
        self.draft(RESUME)
        self.assertRegex(self.panel(lambda page, _dialogs: page.locator("#drawer .verdict").inner_text()), r"Passed on the \d\w\w try")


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
        text = page.locator("#drawer .draft-drawn").first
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
        self.assertEqual(parts, [f"what you sent on {support.day_shown('2026-01-22').lower()}", "all files (8) (shut)", "resume (open)", "cover letter (shut)", "fit and interview notes (shut)"])
        self.assertEqual(buttons, ["Resume (.pdf)", "Cover letter (.pdf)"])
        self.assertIn("Kept as they were. Nothing changes them now.", box)
        for gone in ("Frozen", "Acme", "new application gets a new job", "can't be edited"):
            self.assertNotIn(gone, box)
        self.assertEqual(words(text), source_words(RESUME))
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
        self.assertEqual(words(text), source_words(RESUME))

    def links(self) -> tuple[list, int]:
        """Overview's buttons for the files, as [label, address], and how many folds of files it has (#712)."""
        def look(page, _dialogs):
            return page.locator("#job-panel-overview a.btn").evaluate_all(
                "(all) => all.map((a) => [a.innerText, decodeURIComponent(a.getAttribute('href'))]).filter(([, href]) => href.startsWith('/files/'))"), \
                page.locator("#job-panel-overview .more-files").count()
        return self.panel(look, "Overview")

    def test_overviews_buttons_open_what_was_sent_not_the_folders_files_since(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.built(".docx", ".pdf", ".txt")
        self.send(".docx", ".pdf", ".txt")
        (self.folder / f"{BUILT[0]}.pdf").write_bytes(b"changed since")
        (self.folder / "interview-prep.md").write_text("# Prep\n", encoding="utf-8")
        found, folds = self.links()
        self.assertEqual([label for label, _href in found], ["Resume (.pdf)", "Cover letter (.pdf)"])
        self.assertTrue(all("/sent/" in href for _label, href in found), found)
        self.assertEqual(folds, 0, "Documents has every file")

    def test_overview_opens_the_one_kind_that_was_kept(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.send(".docx")
        self.assertEqual([label for label, _href in self.links()[0]], ["Resume (.docx)", "Cover letter (.docx)"])

    def test_overview_with_no_copy_kept_has_the_folders_files_as_before(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.built(".docx", ".pdf")
        ready = self.links()
        self.assertEqual([label for label, _href in ready[0][:2]], ["Resume (.pdf)", "Cover letter (.pdf)"])
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = '2026-01-22T18:00:00+00:00' WHERE id = ?", (self.job,))
        self.conn.commit()
        self.assertEqual(self.links(), ready)
        self.assertEqual(ready[1], 1)
        self.assertTrue(all("/sent/" not in href for _label, href in ready[0]), ready)

    def test_with_no_copy_kept_it_says_so_and_calls_the_folders_text_the_draft(self):
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = '2026-01-22T18:00:00+00:00' WHERE id = ?", (self.job,))
        self.conn.commit()
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        parts, buttons, box, _text, files = self.panel(self.look)
        self.assertEqual((parts[:2], buttons, files), ([f"you applied on {support.day_shown('2026-01-22').lower()}", "the draft"], [], []))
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


# Drafts written in ways nobody would plan for. Each keeps every word, and nothing in one becomes markup or runs.
ODD = {
    "every kind of line": "# Jordan Ellis\n= Firmware Lead\n@ Madison, WI · jordan@example.com\n\n## Skills\n\n~ Core\n- **C++:** 9 years\n\n"
                          "### Acme | 2019\n#### Lead | Madison | Mar 2019\nA plain line.\n",
    "hashes that aren't marks": "## Languages: C#\n#### Developer, F#\n## Rank #\n- C# and F#\n#hashtag\n##### Five deep\n#",
    "markdown the build doesn't know": "1. First\n7) Seventh\n> quoted\n---\n***\n```\ncode\n```\n`tick` *star* _under_ __dunder__ "
                                       "[a link](https://example.com/x) ![a picture](https://example.com/p.png)",
    "a table": "| a | b |\n| --- | --- |\n| 1 | 2 | 3 |\n- x | y\n--- | ---",
    "marks with nothing after them": "#\n=\n@\n~\n-\n**\n****\n- \n- ---\n- - nested\n**open and never shut",
    "notes and citations": "<!-- one line -->\n- Cut boot time to 9 s [#boot-time]\n<!-- over\n- two lines\n-->\n- Led it <!-- check --> twice\n<!-- never shut",
    "html": "<img src=x onerror=\"window.ran = 1\">\n<script>window.ran = 2</script>\n# <b onclick=\"window.ran = 3\">Jordan</b>\n"
            "- [x](javascript:window.ran=4) <a href=\"javascript:window.ran=5\">y</a>\n= <svg/onload=window.ran=6>\n@ <iframe srcdoc=\"<p>\">\n&lt;b&gt; &amp;",
    "line ends": "- one\r\n- two\r- three\u2028- four\x0b- five\n\n   - indented\n\t# Tabbed",
    "one very long line": "- " + "word " * 5000 + "**" * 2000 + "<!--" * 2000 + "[#a" * 2000,
    "many notes never shut": "<!-- open\n" * 4000,
    "nothing": " \n\n",
}


class DrawnAsADocument(Documents):
    """A draft that passed, or that was sent, is shown as it reads and not as its markup (#711)."""

    def test_no_word_is_lost_and_nothing_becomes_markup(self):
        def look(page, _dialogs):
            found = {}
            for name, text in ODD.items():
                found[name] = page.evaluate("""(text) => {
                  const box = document.createElement("div");
                  const from = performance.now();
                  box.append(...resumeDrawn(text, { below: 3 }));
                  const took = performance.now() - from;
                  document.body.append(box);
                  box.querySelectorAll("*").forEach((el) => el.click());
                  // Each block and list item on a line of its own, as they're read and copied.
                  box.querySelectorAll("h4, h5, h6, p, li").forEach((el) => el.append("\\n"));
                  const all = [...box.querySelectorAll("*")];
                  const got = { text: box.textContent, took, tags: [...new Set(all.map((el) => el.localName))],
                    attrs: [...new Set(all.flatMap((el) => el.getAttributeNames()))] };
                  box.remove();
                  return got;
                }""", text)
            page.wait_for_timeout(100)
            return found, page.evaluate("() => window.ran")
        found, ran = self.panel(look)
        self.assertIsNone(ran)
        for name, text in ODD.items():
            with self.subTest(name):
                got = found[name]
                self.assertEqual(words(got["text"]), source_words(re.sub(r"[\u2028\x0b\r]", "\n", text)))
                self.assertLessEqual(set(got["tags"]), {"h4", "h5", "h6", "p", "ul", "li", "strong", "em", "span"})
                self.assertLessEqual(set(got["attrs"]), {"class", "data-heading"})
                self.assertLess(got["took"], 1000)

    def test_each_line_is_drawn_as_what_it_is(self):
        got = self.panel(lambda page, _dialogs: page.evaluate("""(text) => resumeDrawn(text, { below: 3 })
          .map((el) => [el.localName, el.textContent, [...el.querySelectorAll("strong, em")].map((one) => one.localName).join()])""",
                                                              "# Jordan Ellis\n= Firmware Lead\n@ Madison, WI\n## Skills\n~ Core\n- **C#:** 9 years\n+ Two\n"
                                                              "### Acme | 2019\n#### Lead |  | Mar 2019\nSincerely,\nJordan\n2. Second\n## C#"))
        self.assertEqual(got, [["h4", "Jordan Ellis", ""], ["p", "Firmware Lead", "em"], ["p", "Madison, WI", ""], ["h5", "Skills", ""], ["p", "Core", "em"],
                               ["ul", "C#: 9 yearsTwo", "strong"], ["h6", "Acme | 2019", ""], ["h6", "Lead | Mar 2019", ""], ["p", "Sincerely,", ""],
                               ["p", "Jordan", ""], ["p", "2. Second", ""], ["h5", "C#", ""]])

    def test_the_box_is_named_and_edit_has_the_markup(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            box = page.locator("#drawer .draft-drawn").first
            named = [box.get_attribute(name) for name in ("role", "aria-label")]
            page.click("#job-panel-documents button:text-is('Edit')")
            page.wait_for_selector("#drawer textarea.draft-edit")
            return named, page.locator("#drawer textarea.draft-edit").first.input_value(), page.locator("#drawer .draft-drawn").count()
        named, source, drawn = self.panel(look)
        self.assertEqual(named, ["region", "Resume"])
        self.assertEqual((source, drawn), (RESUME, 0))

    def test_its_whole_with_no_scroll_of_its_own(self):
        # It was cut at 420 px in a panel that scrolls too, and its end read as the resume's (#731). Lines to fix keep theirs.
        self.assertTrue(self.draft(RESUME)["ok"])
        boxes = """(all) => all.filter((el) => el.checkVisibility()).map((el) => [el.scrollHeight > el.clientHeight + 1, el.scrollWidth > el.clientWidth + 1,
          el.tabIndex, getComputedStyle(el).overflowY])"""
        for width in (1280, 390):
            with self.subTest(width=width):
                self.assertEqual(self.panel(lambda page, _dialogs: page.locator("#drawer .draft-drawn").evaluate_all(boxes), width=width),
                                 [[False, False, -1, "visible"]])
        self.assertFalse(self.draft(RESUME + "\n- Ran 77 rigs.\n" * 40)["ok"])
        self.assertEqual(self.panel(lambda page, _dialogs: page.locator("#drawer .draft-pre").evaluate_all(boxes))[0][2:], [0, "auto"])

    def test_a_blocked_or_changed_draft_keeps_its_lines_as_written(self):
        def look(page, _dialogs):
            return page.locator("#drawer .draft-drawn").count(), page.locator("#drawer .draft-pre").first.inner_text()
        blocked = RESUME + "\n- Ran 77 rigs.\n"
        self.assertFalse(self.draft(blocked)["ok"])
        self.assertEqual(self.panel(look), (0, blocked))
        self.assertTrue(self.draft(RESUME)["ok"])
        changed = RESUME + "\n- Another line.\n"
        (self.folder / "resume.md").write_text(changed, encoding="utf-8")
        self.assertEqual(self.panel(look), (0, changed))


class ReadEachThrough(Documents):
    """To do's Send asks you to read a draft, so its panel opens on it (#711)."""

    def test_a_job_under_send_opens_on_its_draft(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            page.evaluate("() => { closeDrawer(); showTab('todo'); }")
            page.click("#orders li[data-key^='Send|'] .order")
            page.wait_for_selector("#drawer:not([hidden]) .job-number")
            return page.locator("#drawer [role=tab][aria-selected=true]").inner_text(), page.locator("#drawer .draft-drawn").first.is_visible()
        self.assertEqual(self.panel(look, "Overview"), ("Documents", True))

    def sendable(self, *suffixes: str) -> None:
        self.conn.execute("UPDATE jobs SET url = 'https://example.com/jobs/1' WHERE id = ?", (self.job,))
        self.assertTrue(self.draft(RESUME)["ok"])
        self.built(*suffixes)
        # The pass covers the documents its own build made, so these are recorded as those.
        result = json.loads(store.get_job(self.conn, self.job)["check_result"])
        result["checked"].update({path.name: checks.seal.file_digest(path) for path in self.folder.glob("Jordan_*")})
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(result), self.job))
        self.conn.commit()

    SEND = "Read it? Apply on the employer's site"

    def test_the_draft_ends_with_what_you_send_it_with(self):
        # To do says to read it, then send it, and this tab had nothing to send it with (#728).
        self.sendable(".pdf", ".docx", ".txt")

        def look(page, _dialogs):
            block = page.locator("#job-panel-documents .send-it")
            gold = page.locator("#drawer .btn.primary").evaluate_all("(all) => all.filter((el) => el.checkVisibility()).map((el) => el.innerText)")
            return *self.shown(page), block.inner_text().split("\n")[-1], block.locator("details").count(), gold, \
                block.locator("a").evaluate_all("(all) => all.map((a) => a.getAttribute('href').split('/').pop())")
        parts, buttons, last, folds, gold, hrefs = self.panel(look)
        at = parts.index(self.SEND.lower())
        self.assertEqual(parts[at - 1:at + 2], ["cover letter (shut)", self.SEND.lower(), "application questions (shut)"])
        self.assertEqual(buttons, ["Edit", "Open posting", "Resume (.pdf)", "Cover letter (.pdf)"])
        self.assertEqual((last, folds, gold), ("Then press I applied. Pyrite never submits anything.", 0, ["I applied"]))
        self.assertEqual(hrefs, ["1", f"{BUILT[0]}.pdf", f"{BUILT[1]}.pdf"])

    def test_only_a_draft_to_send_now_offers_it(self):
        self.sendable(".pdf")
        count = lambda: self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .send-it").count())
        self.assertEqual(count(), 1)

        def edit(page, _dialogs):
            page.click("#job-panel-documents button:text-is('Edit')")
            page.wait_for_selector("#drawer textarea.draft-edit")
            return page.locator("#job-panel-documents .send-it").count()
        self.assertEqual(self.panel(edit), 0, "the files aren't what's in the boxes")
        self.conn.execute("UPDATE jobs SET posting_closed_at = ? WHERE id = ?", (store.now(), self.job))
        self.conn.commit()
        self.assertEqual(count(), 0, "the posting came down")
        self.conn.execute("UPDATE jobs SET posting_closed_at = NULL WHERE id = ?", (self.job,))
        self.conn.commit()
        (self.folder / "resume.md").write_text(RESUME + "\n- Another line.\n", encoding="utf-8")
        self.assertEqual(count(), 0, "it changed since it passed")
        self.assertFalse(self.draft(RESUME + "\n- Ran 77 rigs.\n")["ok"])
        self.assertEqual(count(), 0, "it's blocked")

    def test_with_neither_a_posting_nor_files_it_says_nothing(self):
        self.conn.execute("UPDATE jobs SET url = '' WHERE id = ?", (self.job,))
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertEqual(self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .send-it").count()), 0)

    def test_what_a_stretch_lacks_and_the_list_come_before_the_way_to_send_it(self):
        # To do's Send opens here, so neither was seen on the way most drafts go (#773).
        self.sendable(".pdf")
        advice = {"gap": "Your record has no people management.", "unsupported": ["People management"],
                  "lead_with": ["Hired 4 engineers"], "worth": "Worth one try.", "held": [], "held_back": False}
        both = "() => ['documents', 'overview'].map((tab) => document.querySelector(`#job-panel-${tab} .checklist`)?.textContent)"

        def look(page, _dialogs):
            tab = page.locator("#job-panel-documents")
            return tab.inner_text().lower(), page.evaluate(both), tab.locator(".stretch-advice").count(), self.shown(page)[1]
        with mock.patch.object(server.stretch, "advice", return_value=advice):
            said, (here, overview), stretches, buttons = self.panel(look)
        order = [said.index(words.lower()) for words in (
            "What this stretch is missing", advice["gap"], "“People management”. Don't claim it", "Before you send", *CFG["dashboard"]["before_send"], self.SEND)]
        self.assertEqual(order, sorted(order))
        self.assertEqual((here, stretches), (overview, 1), "the same list Overview has")
        self.assertNotIn("worth one try.", said, "the rest stays on Overview")
        self.assertEqual(buttons, ["Edit", "Open posting", "Resume (.pdf)", "Cover letter (.pdf)"], "no new control")
        with mock.patch.object(server.stretch, "advice", return_value=None):
            said, (here, overview), stretches, _ = self.panel(look)
        self.assertEqual((here, stretches), (overview, 0))
        self.assertIn("before you send", said)

    def test_a_draft_with_no_link_still_shows_the_list(self):
        self.conn.execute("UPDATE jobs SET url = '' WHERE id = ?", (self.job,))
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertEqual(self.panel(lambda page, _dialogs: page.locator("#job-panel-documents .checklist").count()), 1)

    def test_i_applied_is_the_one_gold_button(self):
        self.conn.execute("UPDATE jobs SET url = 'https://example.com/jobs/1' WHERE id = ?", (self.job,))
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            gold = page.locator("#drawer .btn.primary").evaluate_all("(all) => all.filter((el) => el.checkVisibility()).map((el) => el.innerText)")
            return gold, page.locator("#job-panel-overview a:text-is('Open posting')").count()
        self.assertEqual(self.panel(look, "Overview"), (["I applied"], 1))


assert CFG and WORKSPACE

if __name__ == "__main__":
    unittest.main()
