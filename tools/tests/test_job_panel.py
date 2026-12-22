"""What the job panel says at the clicks that matter, from customer review rounds 3 to 5: I applied names the warnings
and the lines you confirmed on the draft it's about to record as sent (#596), a blocked number quotes the fact it
contradicts and says the way past it that fits whoever wrote the line (#584), Add it to your fact bank takes every
blocked line to the section it fits (#585) and isn't offered where the record says otherwise (#603), and confirming a
line says what the assay found (#597) without quoting the line twice (#564). Nothing here changes a verdict."""
import json
import shutil
import subprocess
import threading
import unittest
import unittest.mock as mock
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, RESUME, WORKSPACE, Base

from pyrite import confirmed, drafts, pipeline, server, store

assert support  # imported first, for the throwaway workspace

APP = (Path(__file__).resolve().parents[2] / "tools" / "pyrite" / "static" / "app.js").read_text(encoding="utf-8")
HONEST = "- Firmware lead on 3 robot launches."
CONFIRMABLE_RESUME = RESUME.replace("- Software lead on 3 robot launches.", HONEST, 1)
# A line that passes with one warning.
WARNED = "- Cut motion-controller boot time from 42 s to 9 s \u2014 on every board.\n"


def function(name: str) -> str:
    """One top-level function or constant of app.js, as written."""
    start = APP.index(f"function {name}(") if f"\nfunction {name}(" in APP else APP.index(f"const {name} =")
    end = APP.index("\n}\n", start) + 3 if APP.startswith("function", start) else APP.index(";\n", start) + 2
    return APP[start:end]


def node(names: list[str], call: str) -> str:
    """What `call` returns with those pieces of app.js loaded, run in node."""
    found = shutil.which("node")
    if not found:
        raise unittest.SkipTest("node isn't installed")
    code = "\n".join([*(function(name) for name in names), f"console.log(JSON.stringify({call}));"])
    return json.loads(subprocess.run([found, "-e", code], capture_output=True, text=True, check=True).stdout)


class Panel(Base):
    """A job with a draft in the suite's workspace, and its panel in Chromium. Browser tests skip without Playwright."""

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"panel-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        self.facts = WORKSPACE / "profile" / "facts.md"
        self.addCleanup(self.facts.write_bytes, self.facts.read_bytes())
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
                        # A workspace still being set up asks for no code, so a confirmation is one click here.
                        mock.patch("pyrite.workspace.setting_up", return_value=True),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.job = self.add(status="shortlisted", app_folder=self.folder.relative_to(WORKSPACE).as_posix(),
                            company=support.LETTER_ROLE[0], title=support.LETTER_ROLE[1], description="A posting.")
        self.conn.commit()

    def draft(self, resume: str) -> dict:
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        return report

    def confirm(self, line: str, where: str | None = None) -> None:
        self.facts.write_text(confirmed.add(self.facts.read_text(encoding="utf-8"), line, where), encoding="utf-8")

    def detail(self) -> dict:
        return server.job_detail(self.conn, self.job, CFG)

    def panel(self, look, tab: str = "Documents", accept: bool = True, width: int = 1400):
        """Runs `look(page, dialogs)` on the job's panel, open at `tab`, and returns what it gives back. Every
        confirm() is recorded in `dialogs`."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": width, "height": 1000})
                    dialogs: list[str] = []

                    def answer(dialog):
                        dialogs.append(dialog.message)
                        if accept:
                            dialog.accept()
                        else:
                            dialog.dismiss()
                    page.on("dialog", answer)
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#job-{self.job}")
                    page.wait_for_selector("#drawer:not([hidden]) .job-number")
                    page.click(f"#drawer [role=tab]:text-is('{tab}')")
                    return look(page, dialogs)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


class AppliedQuestion(unittest.TestCase):
    """I applied's question, word for word, on each kind of draft (#596)."""
    CLEAN = ("Record that you applied to Acme today?\n\nThis keeps a read-only copy of the documents as what was sent, "
             "freezes the folder and sets a follow-up reminder.")

    def ask(self, **job) -> str:
        return node(["clip", "sentence", "passNotes", "appliedQuestion"],
                    f"appliedQuestion({json.dumps({'company': 'Acme', **job})})")

    def test_a_clean_drafts_question_is_as_it_was(self):
        for job in ({}, {"check_result": None}, {"check_result": {"warnings": []}, "confirmed_in_draft": []}):
            with self.subTest(job=job):
                self.assertEqual(self.ask(**job), self.CLEAN)

    def test_warnings_are_counted_and_the_first_quoted(self):
        said = self.ask(check_result={"warnings": ["Resume gives you the credit for 450", "Another one"]})
        self.assertEqual(said, "The assay passed this draft with 2 things worth a look. The first: Resume gives you the "
                               "credit for 450.\n\nRecord that you applied to Acme today anyway?\n\nThis keeps a read-only copy of "
                               "the documents as what was sent, freezes the folder and sets a follow-up reminder.")
        one = self.ask(check_result={"warnings": ["Uses an em dash. Use a comma."]})
        self.assertTrue(one.startswith("The assay passed this draft with 1 thing worth a look: Uses an em dash. Use a comma.\n\n"), one)

    def test_a_line_you_confirmed_is_named(self):
        said = self.ask(confirmed_in_draft=["Firmware lead on 3 launches."])
        self.assertTrue(said.startswith("It passed with a line you confirmed as honest: “Firmware lead on 3 launches.”\n\n"
                                        "Record that you applied to Acme today anyway?"), said)
        both = self.ask(confirmed_in_draft=["A lead.", "B lead.", "C lead."], check_result={"warnings": ["w"]})
        self.assertIn("worth a look: w.\n\nIt passed with 3 lines you confirmed as honest: “A lead.”, “B lead.” and 1 more\n\nRecord", both)

    def test_a_long_warning_is_cut_at_a_word(self):
        said = self.ask(check_result={"warnings": ["Resume " + "word " * 200, "x"]})
        first = said.split("\n\n")[0]
        self.assertLess(len(first), 360)
        self.assertTrue(first.endswith("word…"), first)

    def test_a_draft_changed_since_its_check_says_that_first(self):
        clean = self.ask(changed_since_check=["resume.md"])
        self.assertEqual(clean, "The fact check doesn't cover what's in the folder now: resume.md changed after it passed.\n\n"
                                "Use Check again first if you can. Record that you applied to Acme anyway?")
        warned = self.ask(changed_since_check=["resume.md"], check_result={"warnings": ["w"]})
        self.assertTrue(warned.startswith("The fact check doesn't cover what's in the folder now"), warned)
        self.assertIn("The assay passed this draft with 1 thing worth a look: w.", warned)


class ConfirmedInTheDraft(Panel):
    """Which lines you confirmed the draft on disk holds, for I applied's question (#596)."""

    def test_only_a_line_this_draft_holds_where_it_was_confirmed(self):
        self.confirm(HONEST)
        self.confirm("- Firmware lead for the bench rebuild.")
        self.assertTrue(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [HONEST[2:]])
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [])

    def test_a_line_confirmed_somewhere_else_isnt_this_one(self):
        self.confirm(HONEST, "resume, Experience › Elsewhere")
        self.draft(RESUME)
        (self.folder / "resume.md").write_text(CONFIRMABLE_RESUME, encoding="utf-8")
        self.assertEqual(self.detail()["confirmed_in_draft"], [])

    def test_a_sent_or_blocked_job_reads_none(self):
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [])


class IApplied(Panel):
    def test_the_question_names_what_it_records_and_ok_still_records_it(self):
        self.confirm(HONEST)
        report = self.draft(CONFIRMABLE_RESUME.rstrip("\n") + "\n" + WARNED)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(len(report["warnings"]), 1, report["warnings"])

        def look(page, dialogs):
            page.click("#drawer .job-actions .btn.primary")
            page.wait_for_selector("#toast:not([hidden])")
            return dialogs
        asked = self.panel(look, "Overview")
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("with 1 thing worth a look: Resume uses an em dash", asked[0])
        self.assertIn(f"a line you confirmed as honest: “{HONEST[2:]}”", asked[0])
        self.assertIn("today anyway?", asked[0])
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "applied")


if __name__ == "__main__":
    unittest.main()
