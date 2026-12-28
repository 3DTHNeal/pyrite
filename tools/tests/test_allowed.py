"""Allow, on each finding under Worth a look, and approving a term from the job's panel: a warning you read and said is
fine, with your reason, isn't raised again, and nothing about what blocks a draft changes."""
import json
import shutil
import unittest
import unittest.mock as mock

import support
from support import CFG, RESUME, SOURCES, WORKSPACE

from pyrite import allowed, checks, confirm, drafts, notify, pipeline, profile, server, store, words
from test_confirm_line import Dashboard
from test_job_panel import Panel

COUNT = "- Sent updates on the hardware-in-the-loop bench and its automated tests to 3 managers and the wider test team."
DASH = "- Software lead on 3 robot launches \u2014 the first to the last."
TERM = "- Tuned motion controllers with Kubernetes reviews."
LINE = "- Software lead on 3 robot launches."
REASON = "I sent 3 managers project updates."


def resume(*lines: str) -> str:
    assert LINE in RESUME
    return RESUME.replace(LINE, "\n".join(lines), 1)


def warnings(text: str) -> list[str]:
    return checks.check_text(text, "resume", CFG, SOURCES)[1]


class Kept(unittest.TestCase):
    """The file, and what it does to a report."""

    def setUp(self):
        self.path = WORKSPACE / "data" / "allowed-findings.json"
        self.path.parent.mkdir(exist_ok=True)
        self.addCleanup(self.path.unlink, missing_ok=True)
        [self.count] = [w for w in warnings(resume(COUNT)) if "3 managers" in w]
        [self.dash] = [w for w in warnings(resume(DASH)) if "em dash" in w]

    def report(self, *found, errors=()):
        return {"ok": not errors, "errors": list(errors), "warnings": list(found),
                "documents": {"resume.md": {"errors": list(errors), "warnings": list(found)}}}

    def test_a_finding_allowed_moves_out_of_the_warnings_with_its_reason(self):
        allowed.allow(1, self.count, f"  {REASON} ")
        before = self.report(self.count, self.dash)
        kept = json.dumps(before)
        after = allowed.sort_out(before, 1)
        self.assertEqual(after["warnings"], [self.dash])
        self.assertEqual(after["documents"]["resume.md"]["warnings"], [self.dash])
        self.assertEqual([(row["finding"], row["reason"], row["everywhere"]) for row in after["allowed"]], [(self.count, REASON, True)])
        self.assertEqual(json.dumps(before), kept)  # The report as saved isn't changed.

    def test_one_that_quotes_its_line_holds_in_every_draft_and_any_other_in_one(self):
        self.assertTrue(allowed.quotes_line(self.count))
        self.assertFalse(allowed.quotes_line(self.dash))
        allowed.allow(1, self.count, REASON)
        allowed.allow(1, self.dash, REASON)
        self.assertEqual(allowed.sort_out(self.report(self.count, self.dash), 2)["warnings"], [self.dash])
        self.assertEqual(allowed.sort_out(self.report(self.count, self.dash), None)["warnings"], [self.dash])

    def test_a_line_the_finding_cuts_short_holds_in_one_draft(self):
        # What comes after the cut isn't said, so another draft's line may go on to say something else.
        long = COUNT[:-1] + ", and rewrote each of them for the next team over the following spring and summer, and the one after."
        [found] = [w for w in warnings(resume(long)) if "3 managers" in w]
        self.assertNotIn("the one after", found)
        self.assertFalse(allowed.quotes_line(found))

    def test_only_words_quoted_as_a_line_count(self):
        for finding in ("notes.md is missing.", "Couldn't read the page count of Alex's Resume, the one that isn't here.",
                        "approved_sources under [guard] in profile/search.toml names 'profile/old facts.md', which isn't in your workspace.",
                        "Cover letter runs 412 words; keep it under 350, three or four short paragraphs."):
            with self.subTest(finding):
                self.assertFalse(allowed.quotes_line(finding))

    def test_a_changed_line_is_asked_about_again(self):
        allowed.allow(1, self.count, REASON)
        changed = self.count.replace("the wider", "a wider")
        self.assertEqual(allowed.sort_out(self.report(changed), 1)["warnings"], [changed])

    def test_a_number_allowed_stays_so_when_only_the_source_line_it_quotes_changes(self):
        """#915: the draft's line and what was found of it are what you allowed. Any change in either asks again."""
        gives = "Resume gives '11 rigs' in 'Built 11 rigs for the belt line and tested each one.', but your sources give "
        ends = " If 11 rigs is true, add it to your fact bank; if not, change the line."
        was = f"{gives}11 only for something else: 'Ran 11 sprints', \"Wrote the team's 11 manuals\".{ends}"
        for allows, now, held in (
                (self.count, None, True), (was, f"{gives}11 only for something else: 'Ran 11 sprints a year'.{ends}", True),
                (was, f"{gives}11 only in a date.{ends}", False), (was, f"{gives}12 only for something else: 'Ran 11 sprints'.{ends}", False),
                (was, was.replace("11 rigs' in", "11 lines' in"), False), (was, was.replace("tested each", "tested every"), False),
                (was, was.replace("Resume", "Cover letter"), False),
                ("Resume may claim what you've ruled out in 'Ran the hiring for the drive group all year.', but your sources say 'Hiring' is unsupported.",
                 "Resume may claim what you've ruled out in 'Ran the hiring for the drive group all year.', but your sources say 'Rigs' is unsupported.",
                 False)):
            if now is None:  # As the check writes it, with the line it quotes changed.
                facts = SOURCES.replace("3 managers", "3 managers on Fridays")
                [now] = [w for w in checks.check_text(resume(COUNT), "resume", CFG, facts + "\n- Wrote 3 test plans for the bench\n")[1] if "3 managers" in w]
                self.assertNotEqual(now, allows)
            with self.subTest(now, allows=allows):
                allowed.allow(1, allows, REASON)
                self.assertEqual(allowed.sort_out(self.report(now), 1)["warnings"], [] if held else [now])
                self.assertEqual(allowed.stop(1, now), held)
                self.path.unlink()

    def test_an_error_is_never_moved(self):
        allowed.allow(1, self.count, REASON)
        report = allowed.sort_out(self.report(errors=[self.count]), 1)
        self.assertEqual((report["ok"], report["errors"]), (False, [self.count]))
        self.assertEqual(allowed.sort_out(self.report(self.dash, errors=[self.count]), 1)["errors"], [self.count])

    def test_stopping_puts_it_back(self):
        allowed.allow(1, self.count, REASON)
        self.assertTrue(allowed.stop(2, self.count))  # It holds everywhere, so any draft that has it can stop it.
        self.assertFalse(allowed.stop(1, self.count))
        self.assertEqual(allowed.sort_out(self.report(self.count), 1)["warnings"], [self.count])
        allowed.allow(1, self.dash, REASON)
        self.assertFalse(allowed.stop(2, self.dash))

    def test_allowing_again_keeps_the_last_reason(self):
        allowed.allow(1, self.count, "First.")
        allowed.allow(2, self.count, "Second.")
        [row] = allowed.sort_out(self.report(self.count), 3)["allowed"]
        self.assertEqual(row["reason"], "Second.")

    def test_what_was_sent_keeps_what_was_allowed_when_it_went(self):
        with mock.patch.object(store, "now", return_value="2026-01-02T10:00:00+00:00"):
            allowed.allow(1, self.count, REASON)
        with mock.patch.object(store, "now", return_value="2026-01-04T10:00:00+00:00"):
            allowed.stop(1, self.count)
        report = self.report(self.count)
        for sent, held in (("2026-01-01T10:00:00+00:00", 0), ("2026-01-03T10:00:00+00:00", 1), ("2026-01-05T10:00:00+00:00", 0), (None, 0)):
            with self.subTest(sent):
                self.assertEqual(len(allowed.sort_out(report, 1, sent).get("allowed") or []), held)

    def test_a_short_line_holds_in_one_draft(self):
        # "Reported at VP level" says too little to tell the role it sits under from another.
        self.assertFalse(allowed.quotes_line("Resume names a title your record doesn't hold, 'VP', in 'Reported at VP level.', without saying whose it is."))

    def test_a_reason_is_needed_on_one_line(self):
        for reason in (None, "", "   ", "two\nlines", "two\u2028lines", "two\u2029lines", "two\x85lines", "half \ud800", "x" * 301, 7):
            with self.subTest(reason), self.assertRaises(ValueError):
                allowed.allow(1, self.count, reason)
        self.assertEqual(allowed.rows(), [])

    def test_a_file_that_wont_read_or_isnt_ours_allows_nothing(self):
        whole = {"finding": self.count, "reason": REASON, "at": store.now(), "job": 1, "everywhere": True}
        for text in ("", "{", "[]", '{"allowed": 3}', '{"allowed": [3, {}]}',
                     json.dumps({"allowed": [{**whole, "everywhere": "yes"}, {**whole, "finding": ["x"]}, {**whole, "reason": ""}]})):
            with self.subTest(text):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(allowed.sort_out(self.report(self.count), 1)["warnings"], [self.count])
        for encoding in ("utf-8", "utf-8-sig"):  # A change by hand counts at once, in an editor that adds a mark too.
            self.path.write_text(json.dumps({"allowed": [whole]}), encoding=encoding)
            self.assertEqual(allowed.sort_out(self.report(self.count), 1)["warnings"], [])

    def test_a_save_never_loses_what_was_kept(self):
        for text in ("{", '{"allowed": 3}', "[]"):  # One that won't read is left for you to fix, not written over.
            with self.subTest(text):
                self.path.write_text(text, encoding="utf-8")
                for change in (lambda: allowed.allow(1, self.count, REASON), lambda: allowed.stop(1, self.count)):
                    with self.assertRaisesRegex(ValueError, "allowed-findings.json"):
                        change()
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)
        odd = {"note": "mine"}
        self.path.write_text(json.dumps({"allowed": [odd]}), encoding="utf-8")
        allowed.allow(1, self.count, REASON)
        self.assertIn(odd, json.loads(self.path.read_text(encoding="utf-8"))["allowed"])

    def test_the_command_line_says_what_was_allowed(self):
        allowed.allow(1, self.count, REASON)
        said = words.check(allowed.sort_out(self.report(self.count), 1))
        self.assertNotIn("warning", said)
        self.assertIn("1 finding you allowed", said)
        self.assertIn(REASON, said)


class Asked(Dashboard):
    """The two requests, on a draft in the suite's workspace."""

    def setUp(self):
        super().setUp()
        self.addCleanup((WORKSPACE / "data" / "allowed-findings.json").unlink, missing_ok=True)
        self.terms = WORKSPACE / "profile" / "approved-terms.txt"
        self.addCleanup(self.terms.write_bytes, self.terms.read_bytes())

    def write(self, *lines):
        (self.folder / "resume.md").write_text(resume(*lines), encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        return report

    def result(self):
        return self.call(f"/api/job/{self.job}")[1]["check_result"]

    def events(self, kind):
        return [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ? ORDER BY id", (self.job, kind))]

    def test_allow_takes_it_out_of_worth_a_look_and_stop_puts_it_back(self):
        self.assertTrue(self.write(COUNT)["ok"])
        [found] = self.result()["warnings"]
        body = {"job": self.job, "finding": found, "reason": REASON}
        status, data = self.call("/api/findings/allow", body)
        self.assertEqual((status, data["everywhere"]), (200, True), data)
        result = self.result()
        self.assertEqual((result["warnings"], [row["reason"] for row in result["allowed"]]), ([], [REASON]))
        [said] = self.events(allowed.EVENT)
        self.assertIn(REASON, said)
        self.assertIn("3 managers", said)
        self.assertEqual(self.titles, [])  # It lets nothing past a block, so it asks for no code.
        # A check again keeps it, and the record still has the whole finding.
        self.assertEqual(self.write(COUNT)["warnings"], [found])
        self.assertEqual(self.result()["warnings"], [])
        [listed] = [job for job in server.build_state(self.conn, CFG)["jobs"] if job["id"] == self.job]
        self.assertEqual(pipeline.worth_a_look(listed), 0)
        status, _ = self.call("/api/findings/stop", {"job": self.job, "finding": found})
        self.assertEqual((status, self.result()["warnings"]), (200, [found]))
        self.assertEqual(len(self.events(allowed.STOPPED)), 1)
        self.assertEqual(self.call("/api/findings/stop", {"job": self.job, "finding": found})[0], 400)

    def test_only_a_warning_this_draft_has_now_can_be_allowed(self):
        self.assertFalse(self.write(COUNT, TERM)["ok"])
        result = self.result()
        [error], [found] = result["errors"], result["warnings"]
        good = {"job": self.job, "finding": found, "reason": REASON}
        status, data = self.call("/api/findings/allow", {**good, "finding": error})
        self.assertEqual(status, 400)
        self.assertIn("blocks this draft", data["error"])
        for change in ({"finding": found + " "}, {"finding": None}, {"job": "1"}, {"job": True}, {"job": 99999}, {"job": 10**30}, {"reason": ""}, {"reason": "a\nb"}):
            with self.subTest(change):
                self.assertEqual(self.call("/api/findings/allow", {**good, **change})[0], 400)
        self.assertEqual(allowed.rows(), [])
        self.assertEqual(self.call("/api/findings/allow", good)[0], 200)
        self.assertEqual(self.result()["errors"], [error])  # Still blocked for the rest.

    def test_not_once_its_sent_and_not_in_the_demo(self):
        self.write(COUNT)
        body = {"job": self.job, "finding": self.result()["warnings"][0], "reason": REASON}
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertEqual(self.call("/api/findings/allow", body)[0], 400)
            self.assertEqual(self.call("/api/findings/stop", body)[0], 400)
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        self.conn.commit()
        status, data = self.call("/api/findings/allow", body)
        self.assertEqual(status, 400)
        self.assertIn("sent", data["error"])

    def test_a_polish_leaves_what_you_allowed_alone(self):
        self.write(DASH)
        [found] = self.result()["warnings"]
        report = json.loads(store.get_job(self.conn, self.job)["check_result"])
        self.assertTrue(checks.polish_requests(allowed.sort_out(report, self.job)))
        self.call("/api/findings/allow", {"job": self.job, "finding": found, "reason": "My own dash."})
        self.assertEqual(checks.polish_requests(allowed.sort_out(report, self.job)), [])

    def approve(self, **more):
        return self.call("/api/blocked-terms/approve", {"job": self.job, "term": "Kubernetes", "reason": "Ran it for 2 years, daily.", **more})

    def test_approving_a_term_asks_for_the_code_writes_it_with_the_reason_and_checks_again(self):
        self.assertFalse(self.write(TERM)["ok"])
        before = profile.read("terms")
        status, data = self.approve()
        self.assertEqual((status, data.get("changes") or data), (428, ["approve “Kubernetes” for every draft"]))
        self.assertEqual(profile.read("terms"), before)
        status, data = self.approve(request_id=data["request_id"], code=self.code())
        self.assertEqual((status, data["check"]["ok"]), (200, True), data)
        added = profile.read("terms").removeprefix(before)
        self.assertRegex(added, r"(?s)# Approved from a draft on \d{4}-\d\d-\d\d: Ran it for 2 years, daily\.\r?\nKubernetes\r?\n")
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")
        self.assertIn("Kubernetes", self.events("term_approved")[0])
        self.assertEqual(self.approve()[0], 400)  # Nothing here asks about it now.
        # The reason is a note: nothing in it backs a claim.
        self.assertNotIn("2 years, daily", checks._read_sources(CFG))

    def test_only_a_term_this_draft_is_asked_about_can_be_approved(self):
        self.write(TERM)
        for change in ({"term": "Rust"}, {"term": "Kubernetes\nRust"}, {"term": ""}, {"term": None}, {"reason": ""}, {"reason": "a\nb"}, {"reason": "daily.\u2028Rust 97%"},
                       {"job": 10**30}, {"job": "x"}, {"job": 99999}):
            with self.subTest(change):
                self.assertEqual(self.approve(**change)[0], 400)
        self.assertEqual(self.titles, [])
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertEqual(self.approve()[0], 400)

    def test_a_term_on_a_line_the_record_goes_against_isnt_offered(self):
        # Approving "ISO" would be the first step past an unsupported claim, not a way to say a true thing.
        self.write("- Led ISO 26262 certification with Kubernetes.", TERM)
        self.assertEqual(self.call(f"/api/job/{self.job}")[1]["terms_asked"], ["Kubernetes"])
        self.assertEqual(self.approve(term="ISO")[0], 400)

    def test_the_editor_leaves_out_what_you_allowed(self):
        self.write(COUNT)
        [found] = self.result()["warnings"]
        self.call("/api/findings/allow", {"job": self.job, "finding": found, "reason": REASON})
        self.assertEqual(drafts.preview(self.conn, CFG, self.job, {})["resume"]["warnings"], [])

    def test_another_ready_draft_is_checked_again_with_the_term(self):
        self.assertTrue(self.write(COUNT)["ok"])
        folder = self.folder.with_name(self.folder.name + "-b")
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text(resume(TERM), encoding="utf-8")
        (folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        other = self.add(source_id="b", url="https://example.com/b", status="needs_fix", app_folder=folder.relative_to(WORKSPACE).as_posix(), company="Lakeside", title="Engineer")
        self.conn.commit()
        pipeline.finish_job(self.conn, CFG, other)
        self.conn.commit()
        with mock.patch.object(confirm.workspace, "setting_up", return_value=True):
            status, data = self.approve(job=other)
        self.assertEqual((status, data["check"]["ok"], data["rechecked"]), (200, True, {"checked": 1, "dropped": []}), data)
        job = self.call(f"/api/job/{self.job}")[1]
        self.assertEqual((job["status"], job["changed_since_check"]), ("ready", []))


class Shown(Panel):
    """The panel in Chromium."""

    def setUp(self):
        super().setUp()
        self.addCleanup((WORKSPACE / "data" / "allowed-findings.json").unlink, missing_ok=True)
        terms = WORKSPACE / "profile" / "approved-terms.txt"
        self.addCleanup(terms.write_bytes, terms.read_bytes())

    def test_allowing_a_finding_with_a_reason_and_stopping(self):
        self.assertTrue(self.draft(resume(COUNT, DASH))["ok"])

        def look(page, dialogs):
            self.assertEqual(page.locator("#drawer .finding").count(), 2)
            first = page.locator("#drawer .finding", has_text="3 managers")
            first.get_by_role("button", name="Allow").click()
            box = first.locator("input")
            self.assertTrue(box.evaluate("(el) => el === document.activeElement"))
            page.keyboard.press("Enter")
            self.assertIn("Say why", first.locator(".error").inner_text())
            page.keyboard.press("Escape")
            self.assertEqual(first.locator("input").count(), 0)
            self.assertTrue(first.get_by_role("button", name="Allow").evaluate("(el) => el === document.activeElement"))
            first.get_by_role("button", name="Allow").click()
            first.locator("input").fill(REASON)
            page.keyboard.press("Enter")
            page.wait_for_selector("#drawer .allowed-findings")
            self.assertEqual(page.locator("#drawer .finding").count(), 1)
            self.assertIn("1 thing worth a look", page.locator("#drawer .verdict").first.inner_text())
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Allowed')")
            fold = page.locator("#drawer .allowed-findings")
            fold.locator("summary").click()
            self.assertIn(REASON, fold.inner_text())
            fold.get_by_role("button", name="Stop allowing").click()
            page.wait_for_function("() => document.querySelectorAll('#drawer .finding').length === 2")
            self.assertEqual((page.locator("#drawer .allowed-findings").count(), dialogs), (0, []))
        self.panel(look)

    def test_the_ready_desk_keeps_a_reason_being_typed_and_one_form_is_open_at_a_time(self):
        self.assertTrue(self.draft(resume(COUNT, DASH))["ok"])

        def look(page, dialogs):
            page.keyboard.press("Escape")
            page.evaluate("showTab('pipeline/ready')")
            desk = page.locator("#stage-page")
            buttons = desk.locator(".finding-acts button")
            buttons.nth(0).click()
            desk.locator(".reason-form input").fill(REASON)
            page.evaluate("document.activeElement.blur()")
            page.evaluate("look()")
            page.wait_for_timeout(800)
            self.assertEqual(desk.locator(".reason-form input").input_value(), REASON)
            buttons.nth(1).click()
            self.assertEqual(desk.locator(".reason-form").count(), 1)
            buttons.nth(0).click()  # What was typed there is still there.
            self.assertEqual(desk.locator(".reason-form input").input_value(), REASON)
            page.keyboard.press("Enter")
            page.wait_for_selector("#stage-page .allowed-findings")
            page.wait_for_function("() => document.activeElement.matches('#stage-page .findings-box')")
            page.evaluate("document.querySelector('#stage-page .finding button').click()")
            page.evaluate("showTab('pipeline/tailoring')")  # A form left open doesn't hold the next page.
            self.assertNotIn("reason-form", desk.inner_html())
        self.panel(look)

    def test_a_wrong_code_leaves_one_code_box(self):
        self.assertFalse(self.draft(resume(TERM))["ok"])

        def look(page, dialogs):
            page.get_by_role("button", name="Approve Kubernetes").click()
            page.locator("#drawer .reason-form input").fill("Ran it daily.")
            page.keyboard.press("Enter")
            box = page.locator("#drawer .code-input")
            box.fill("000000")
            page.keyboard.press("Enter")
            page.wait_for_function("() => [...document.querySelectorAll('#drawer .code-prompt .error')].some((el) => el.textContent)")
            self.assertTrue(page.locator("#drawer .reason-form > .row .primary").is_disabled())
            self.assertEqual(box.count(), 1)
        with mock.patch("pyrite.workspace.setting_up", return_value=False), mock.patch.object(notify, "send_code", return_value=True):
            confirm._pending = None
            confirm._asked.clear()
            self.panel(look)

    def test_approving_a_blocked_term(self):
        self.assertFalse(self.draft(resume(TERM))["ok"])

        def look(page, dialogs):
            page.get_by_role("button", name="Approve Kubernetes").click()
            page.locator("#drawer .reason-form input").fill("Ran it daily.")
            page.keyboard.press("Enter")
            page.wait_for_selector("#drawer .callout.passed")
            self.assertEqual(dialogs, [])
        self.panel(look)


assert support  # imported first, for the throwaway workspace
