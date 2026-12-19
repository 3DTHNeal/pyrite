"""A blocked draft says where and how to fix it (customer review round 2): each number and term a block lists, with
the lines it's on (#531), the fix named on the job's main button and on To do (#533), and a draft that passed on a retry
says what the earlier tries were blocked for (#524). Nothing here changes a verdict: it only points."""
import contextlib
import io
import shutil
import threading
import unittest
import unittest.mock as mock
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, RESUME, WORKSPACE, Base, ClaudeRun

from pyrite import checks, cli, pipeline, server, store, words

assert support  # imported first, for the throwaway workspace

TEXT = """# Alex Rivera
## Experience
### Lakeshore Instruments | Aug 2012 – Jun 2017
- Ran the team's Kubernetes deployment for 12 services.
- Led IEC 62304 compliance, cutting audit findings by 70%.
- Cut costs by $1.2 million across 1,200 units, and shipped 3x faster with forty engineers.
- Kept 12 rigs running.
"""


class FlaggedWhere(unittest.TestCase):
    """Phrase family, not phrase: every finding that lists its numbers or terms after a colon finds each on its line,
    and a finding that quotes its line, or names nothing, is left alone."""

    def where(self, error: str) -> dict | None:
        return checks.flagged_where([error], {"resume.md": TEXT})[0]

    def lines(self, error: str) -> dict[str, list[int]]:
        found = self.where(error)
        self.assertIsNotNone(found, error)
        assert found is not None
        self.assertEqual(found["file"], "resume.md")
        return {value["value"]: [line["line"] for line in value["lines"]] for value in found["values"]}

    def test_each_listed_finding_finds_its_values_lines(self):
        cases = [
            # A number is found by its value, so 12 isn't the 2012 of a date, and a scaled or grouped one is found as
            # written.
            ("Resume has numbers not in the fact bank: 12, 62304", {"12": [4, 7], "62304": [5]}),
            ("Resume has numbers not in the fact bank: 1200, 1200000", {"1200": [6], "1200000": [6]}),
            ("Resume has percentages not in the fact bank: 70%", {"70%": [5]}),
            ("Resume spells out numbers not in the fact bank: forty. Write numbers as digits, as measured.", {"forty": [6]}),
            ("Resume claims a multiple not in the fact bank: 3x. Give the measured number instead.", {"3x": [6]}),
            ("Resume names terms not in your approved sources: IEC, Kubernetes. Remove them, or add them to "
             "profile/approved-terms.txt if they're true.", {"IEC": [5], "Kubernetes": [4]}),
            ("Resume repeats terms from the posting that aren't in your approved sources: kubernetes. Remove them, or add "
             "them to profile/approved-terms.txt if they're true.", {"kubernetes": [4]}),
        ]
        for error, expected in cases:
            with self.subTest(error=error):
                self.assertEqual(self.lines(error), expected)

    def test_a_finding_that_quotes_its_line_or_lists_nothing_is_left_alone(self):
        for error in ["Resume makes an unsupported claim: '- Led IEC 62304 compliance, cutting audit findings by 70%.'",
                      "Resume is missing the Skills section.",
                      "Resume is 3 pages: the limit is 2.",
                      "Build failed: soffice exited 1"]:
            with self.subTest(error=error):
                self.assertIsNone(self.where(error))

    def test_a_value_on_no_line_now_is_left_out(self):
        # The draft changed since the check: nothing is pointed at that isn't there.
        self.assertEqual(self.lines("Resume has numbers not in the fact bank: 12, 999"), {"12": [4, 7]})
        self.assertIsNone(self.where("Resume has numbers not in the fact bank: 999"))

    def test_the_letter_is_read_for_the_letters_findings(self):
        found = checks.flagged_where(["Cover letter names terms not in your approved sources: Kubernetes",
                                      "Resume names terms not in your approved sources: Kubernetes"],
                                     {"resume.md": "# A\n- Plain.\n", "cover-letter.md": "Dear team,\nI ran Kubernetes.\n"})
        self.assertEqual(found[0], {"file": "cover-letter.md", "values": [
            {"value": "Kubernetes", "lines": [{"line": 2, "text": "I ran Kubernetes."}]}]})
        self.assertIsNone(found[1])
        # With no letter at all, there's nothing to point at.
        self.assertEqual(checks.flagged_where(["Cover letter has numbers not in the fact bank: 12"], {"resume.md": TEXT}), [None])


class PanelAndCommand(ClaudeRun):
    """The job's panel and `pyrite check` both say which line each flagged number and term is on."""
    LINE = "- Ran the team's Kubernetes deployment for 12 services."

    def setUp(self):
        super().setUp()
        lines = self.draft.rstrip("\n").split("\n")
        self.at = len(lines) + 1
        (self.folder / "resume.md").write_text("\n".join([*lines, self.LINE]) + "\n", encoding="utf-8")
        self.report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        self.assertFalse(self.report["ok"])

    def test_the_panel_has_the_lines_for_each_listed_finding(self):
        job = server.job_detail(self.conn, self.job, CFG)
        errors = job["check_result"]["errors"]
        where = job["check_where"]["errors"]
        self.assertEqual(len(where), len(errors))
        found = {value["value"]: value["lines"] for at in where if at for value in at["values"]}
        self.assertEqual(found["12"], [{"line": self.at, "text": self.LINE}], errors)
        self.assertEqual(found["Kubernetes"], [{"line": self.at, "text": self.LINE}], errors)

    def test_check_in_words_says_the_line(self):
        said = words.check(self.report, checks.flagged_where(self.report["errors"], {"resume.md": (self.folder / "resume.md").read_text(encoding="utf-8")}))
        self.assertIn(f"12: resume.md line {self.at}: {self.LINE}", said)
        self.assertIn(f"Kubernetes: resume.md line {self.at}: {self.LINE}", said)

    def test_the_check_command_says_the_line(self):
        out = io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit), mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(["check", str(self.job)])
        self.assertIn(f"12: resume.md line {self.at}", out.getvalue())


FIRST = "Resume makes an unsupported claim: '- Led IEC 62304 compliance; cut audit findings by 70%.'"
SECOND = "Resume has numbers not in the fact bank: 62304"


class PassedOnARetry(ClaudeRun):
    """A ready draft that passed after the assay blocked a try at it says what the first try was blocked for (#524)."""

    def history(self, *events: tuple[str, str]) -> dict | None:
        for kind, detail in events:
            store.log_event(self.conn, self.job, kind, detail)
        self.conn.commit()
        return server.job_detail(self.conn, self.job, CFG)["passed_after"]

    def test_a_pass_after_blocked_tries_names_the_first_ones_reason(self):
        found = self.history(("shortlisted", "Triage strong"), ("needs_fix", f"{FIRST}; {SECOND}"),
                             ("needs_fix", SECOND), ("ready", "Tailored and passed the assay"))
        # The first reason whole, its own semicolon kept: the next one starts with a draft's name.
        self.assertEqual(found, {"blocked": 2, "first": FIRST})

    def test_a_pass_first_time_says_nothing_extra(self):
        self.assertIsNone(self.history(("shortlisted", "Triage strong"), ("ready", "Tailored and passed the assay")))

    def test_only_the_tries_since_the_last_pass_count(self):
        found = self.history(("needs_fix", FIRST), ("ready", "Tailored and passed the assay"),
                             ("needs_fix", SECOND), ("ready", "Tailored and passed the assay"))
        self.assertEqual(found, {"blocked": 1, "first": SECOND})
        # Checked again and passed again, with no block between: nothing to say about this pass.
        self.assertIsNone(self.history(("ready", "Tailored and passed the assay")))

    def test_only_a_ready_draft_says_it(self):
        self.history(("needs_fix", FIRST), ("ready", "Tailored and passed the assay"))
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        self.assertIsNone(server.job_detail(self.conn, self.job, CFG)["passed_after"])


class InTheBrowser(Base):
    """The job's panel, as the dashboard draws it, for a draft in the suite's workspace. Skips without Playwright."""

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"blocked-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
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

    def panel(self, look, tab: str = "Documents", width: int = 1920, height: int = 1080):
        """Runs `look(page)` on the job's panel, open at `tab`, and returns what it gives back."""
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
                    page = browser.new_page(viewport={"width": width, "height": height})
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#job-{self.job}")
                    page.wait_for_selector("#drawer:not([hidden]) .job-number")
                    page.click(f"#drawer [role=tab]:text-is('{tab}')")
                    return look(page)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_each_flagged_number_and_term_shows_its_line(self):
        line = "- Ran the team's Kubernetes deployment for 12 services."
        rows = RESUME.rstrip("\n").split("\n")
        self.assertFalse(self.draft("\n".join([*rows, line]) + "\n")["ok"])
        said = self.panel(lambda page: page.locator("#drawer .callout.bad .flagged-lines").all_inner_texts())
        at = len(rows) + 1
        self.assertIn(f"12 is on resume.md, line {at}: {line}", "\n".join(said))
        self.assertIn(f"Kubernetes is on resume.md, line {at}: {line}", "\n".join(said))

    def test_a_draft_that_passed_on_a_retry_says_what_the_first_was_blocked_for(self):
        store.log_event(self.conn, self.job, "needs_fix", f"{FIRST}; {SECOND}")
        self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page: page.locator("#drawer .callout.passed").inner_text())
        self.assertIn(f"Passed on the 2nd try. The 1st was blocked for: {FIRST}. Read the same part", said)

    def test_a_draft_that_passed_first_time_shows_nothing_extra(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page: (page.locator("#drawer .callout.passed").inner_text(),
                                        page.locator("#drawer .passed-retried").count()))
        self.assertIn("The assay passed this draft", said[0])
        self.assertEqual(said[1], 0)


if __name__ == "__main__":
    unittest.main()
