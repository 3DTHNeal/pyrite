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

from pyrite import checks, cli, drafts, pipeline, server, store, words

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


# A resume line the title and role checks block, and that's true: one the panel offers to confirm (#417).
HONEST = "- Firmware lead on 3 robot launches."
BLOCKED_RESUME = RESUME.replace("- Software lead on 3 robot launches.", HONEST, 1)


class TheFix(unittest.TestCase):
    """What fixes a blocked draft now, read from its verdict (#533). Phrase family: each kind of verdict, and those that
    mustn't be taken for it."""

    def test_each_verdict_names_its_fix(self):
        cases = [
            ({"errors": ["Resume has numbers not in the fact bank: 12"]}, "resume"),
            ({"errors": ["Cover letter has numbers not in the fact bank: 12"]}, "letter"),
            ({"errors": ["Cover letter has numbers not in the fact bank: 12", "Resume names terms not in your approved "
                         "sources: IEC"]}, "resume"),
            ({"errors": ["Build failed: soffice exited 1"]}, "recheck"),
            ({"errors": ["Resume has numbers not in the fact bank: 12"], "old_names": ["Old_Resume.pdf"]}, "recheck"),
            # Titles and roles only, which a line confirmed as honest clears, if it's true; with anything else, a rewrite.
            ({"errors": ["Resume names a title your record doesn't hold"], "title_role": ["Resume names a title your record doesn't hold"]},
             "confirm"),
            ({"errors": ["Resume names a title your record doesn't hold", "Resume has numbers not in the fact bank: 12"],
              "title_role": ["Resume names a title your record doesn't hold"]}, "resume"),
            # No verdict on record, as a draft moved to needs_fix by hand: the resume, as a run would rewrite it.
            ({}, "resume"),
            (None, "resume"),
        ]
        for result, fix in cases:
            with self.subTest(result=result):
                self.assertEqual(drafts.blocked_fix({"check_result": result}), fix)


class BlockedJob(ClaudeRun):
    """A blocked draft's panel names its fix, and To do's Blocked item says the same and how to do it now (#533)."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ?, status = 'shortlisted' WHERE id = ?", (*support.LETTER_ROLE, self.job))
        self.conn.commit()

    def blocked(self, resume: str, letter: str | None = None) -> dict:
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        if letter is not None:
            (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        self.assertFalse(report["ok"])
        return report

    def detail(self) -> dict:
        return server.job_detail(self.conn, self.job, CFG)

    def todo(self) -> dict:
        found = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Blocked"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_a_number_not_in_the_fact_bank_is_fixed_by_refreshing_the_resume(self):
        report = self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertEqual(self.detail()["blocked_fix"], "resume")
        item = self.todo()
        first = report["errors"][0]
        self.assertTrue(item["detail"].startswith(f"Blocked for: {first}"), item["detail"])
        self.assertIn("Refresh resume or Edit fixes it now; otherwise the next run tries again.", item["detail"])
        self.assertNotIn("The next run retries it", item["detail"])
        self.assertEqual(item["own"], f"Blocked for: {first}. Refresh resume or Edit fixes it now.")
        # It opens the job at Documents, where the verdict and the fix are.
        self.assertEqual(item["drawer_tab"], "documents")

    def test_a_block_in_the_letter_only_is_fixed_by_refreshing_the_letter(self):
        letter = (support.LETTER.rstrip("\n") + "\n\nI ran 12 services.\n")
        report = self.blocked(RESUME, letter)
        self.assertTrue(all(error.startswith("Cover letter") for error in report["errors"]), report["errors"])
        self.assertEqual(self.detail()["blocked_fix"], "letter")
        self.assertIn("Refresh cover letter or Edit fixes it now", self.todo()["detail"])

    def test_a_true_line_blocked_for_its_title_is_fixed_by_confirming_it(self):
        self.blocked(BLOCKED_RESUME)
        job = self.detail()
        self.assertTrue(job["confirmable"], job["check_result"])
        self.assertEqual(job["blocked_fix"], "confirm")
        # To do doesn't read every line it could confirm, so it names the way out in the panel too.
        self.assertIn("If the line is true as written, confirm it", self.todo()["detail"])

    def test_the_verdict_knows_which_findings_a_line_to_confirm_clears(self):
        # So the panel says each finding once: under the line, with the verdict pointing there (#532).
        report = self.blocked(BLOCKED_RESUME)
        covers = self.detail()["confirm_covers"]
        self.assertEqual(len(covers), len(report["errors"]))
        lines = {(cover["kind"], cover["text"]) for cover in covers if cover}
        self.assertEqual(lines, {("resume", HONEST[2:])})
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertEqual(self.detail()["confirm_covers"], [None] * len(self.detail()["check_result"]["errors"]))

    def test_a_ready_or_unwritten_draft_has_no_fix_to_name(self):
        self.assertIsNone(self.detail()["blocked_fix"])
        self.conn.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (self.job,))
        self.assertIsNone(self.detail()["blocked_fix"])

    def test_a_stuck_draft_says_the_run_stopped_and_still_names_the_fix(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        for _ in range(store.DEFAULT_FIX_ATTEMPTS):
            store.set_status(self.conn, self.job, "needs_fix", "Resume has numbers not in the fact bank: 12")
        self.conn.commit()
        detail = self.todo()["detail"]
        self.assertIn("stopped retrying", detail)
        self.assertIn("Refresh resume or Edit fixes it now", detail)
        self.assertNotIn("Tailor this one first", detail)

    def test_while_its_refreshed_to_do_says_so(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        with mock.patch.object(server.refresh, "states", return_value={self.job: {"state": "running", "which": "resume"}}):
            item = self.todo()
        self.assertIn("Claude is rewriting it now", item["detail"])
        self.assertNotIn("fixes it now", item["detail"])

    def test_the_groups_note_says_how_to_fix_one_now(self):
        cause = server.INBOX_CAUSES["Blocked"]
        self.assertIn("fix", cause)
        self.assertNotIn("The next run retries each", cause)


class Terminal(io.StringIO):
    """Output that says it's a terminal, so `check` answers in words."""

    def isatty(self):
        return True


class ReadmeSample(Base):
    """Generated figures: the README's sample of `check` is what it prints, lines and all (#531)."""

    def test_the_readmes_check_output_is_what_check_prints(self):
        readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
        sample = readme.split("```text\n", 1)[1].split("```", 1)[0]
        out = Terminal()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
            cli.main(["check", str(support.BAD_DRAFT), "--company", "Globex Automation", "--title", "Staff Firmware Engineer"])
        self.assertTrue(out.getvalue().startswith(sample), out.getvalue())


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
        # Its own full stop, inside the quote, ends the sentence.
        self.assertIn(f"Passed on the 2nd try. The 1st was blocked for: {FIRST} Read the same part", said)

    def test_a_draft_that_passed_first_time_shows_nothing_extra(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page: (page.locator("#drawer .callout.passed").inner_text(),
                                        page.locator("#drawer .passed-retried").count()))
        self.assertIn("The assay passed this draft", said[0])
        self.assertEqual(said[1], 0)


    def buttons(self, page) -> tuple[str, list[str]]:
        primary = page.locator("#drawer .job-actions .btn.primary").inner_text()
        page.click("#drawer .job-actions summary:text-is('More')")
        return primary, page.locator("#drawer .job-actions .more-menu button").all_inner_texts()

    def test_a_blocked_drafts_main_button_names_its_fix(self):
        self.assertEqual(self.panel(self.buttons, "Overview")[0], "Tailor this one first")
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])
        primary, more = self.panel(self.buttons, "Overview")
        self.assertEqual(primary, "Refresh resume")
        self.assertIn("Retry on the next run", more)
        self.assertNotIn("Tailor this one first", more)

    def test_refresh_from_the_main_button_says_the_draft_is_kept(self):
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])

        def look(page):
            asked = []
            page.on("dialog", lambda dialog: asked.append(dialog.message) or dialog.dismiss())
            page.click("#drawer .job-actions .btn.primary")
            page.wait_for_function("() => true")
            page.wait_for_timeout(200)
            return asked
        asked = self.panel(look, "Overview")
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("rewrite this resume", asked[0])
        self.assertIn("resume.previous.md", asked[0])

    def test_a_line_to_confirm_is_the_main_buttons_fix_and_it_goes_there(self):
        self.assertFalse(self.draft(BLOCKED_RESUME)["ok"])

        def look(page):
            primary = page.locator("#drawer .job-actions .btn.primary")
            said = primary.inner_text()
            primary.click()
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('.confirm-lines button')")
            return said, page.locator("#job-panel-documents").is_visible()
        self.assertEqual(self.panel(look, "Overview"), ("Review the blocked line", True))


    def test_the_line_to_confirm_and_its_button_come_first_and_the_finding_once(self):
        report = self.draft(BLOCKED_RESUME)
        self.assertFalse(report["ok"])

        def look(page):
            block = page.locator("#drawer .confirm-lines")
            block.wait_for()
            order = block.evaluate("""(el) => [...el.querySelectorAll('.confirm-line-text, button[data-line], .confirm-lead, .confirm-points, .confirm-more')]
                .map((node) => node.className || node.tagName)""")
            return {"order": order, "red": page.locator("#drawer .callout.bad").inner_text(), "block": block.inner_text(),
                    "points": block.locator(".confirm-points li").all_inner_texts(),
                    "more_open": block.locator(".confirm-more").evaluate("(el) => el.open"),
                    "lead": block.locator(".confirm-lead").inner_text()}
        seen = self.panel(look)
        self.assertEqual(seen["order"][:2], ["confirm-line-text", "btn"], seen["order"])
        self.assertLess(seen["order"].index("btn"), seen["order"].index("confirm-lead"))
        # One sentence and three short points, what confirming allows, what's still checked and where it's kept, with
        # the rest folded under More.
        self.assertEqual(len(seen["points"]), 3, seen["points"])
        self.assertIn("title and role checks", seen["points"][0])
        self.assertIn("numbers, terms and citations", seen["points"][1])
        self.assertIn("Confirmed lines", seen["points"][2])
        self.assertLessEqual(len(" ".join([seen["lead"], *seen["points"]]).split()), 70)
        self.assertFalse(seen["more_open"])
        # The finding it's blocked for is said once: the verdict points to the line instead of repeating it.
        title_findings = [error for error in report["errors"] if error in report.get("title_role", [])]
        self.assertTrue(title_findings, report)
        for finding in title_findings:
            self.assertNotIn(finding, seen["red"])
        self.assertIn(f"is blocked for a title or a role: {HONEST[2:]} If it's true as written, confirm it below.", seen["red"])

    def test_at_150_percent_the_line_and_its_button_are_in_view(self):
        self.assertFalse(self.draft(BLOCKED_RESUME)["ok"])

        def look(page):
            page.locator("#drawer .confirm-lines").wait_for()
            button = page.locator("#drawer .confirm-lines button[data-line]").first
            box = button.bounding_box()
            return box, page.viewport_size["height"]
        # A 1280 by 900 window at 150%.
        box, height = self.panel(look, width=853, height=600)
        self.assertIsNotNone(box)
        self.assertLessEqual(box["y"] + box["height"], height)


if __name__ == "__main__":
    unittest.main()
