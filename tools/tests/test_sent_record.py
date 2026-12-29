"""What's kept as sent is the draft you saw pass, whole, or nothing is recorded and Pyrite says why (#645): while a rewrite,
a run or a check has the draft, when the draft changed since the page showed it, and when a copy stops half way."""
import contextlib
import io
import json
import shutil
import unittest
import unittest.mock as mock
from contextlib import closing

import support
from support import CFG, OnThePage

from pyrite import checks, cli, daily, drafthold, drafts, pipeline, refresh, server, settings, store, tracking
from test_draft_hold import Hold, ended

APPLIED = {"action": "status", "status": "applied"}
MADE_UP = "\n- Led 900 engineers at NASA.\n"
KINDS = {drafthold.RUN: "is writing this draft now", drafthold.REWRITE: "Claude is rewriting this draft",
         drafthold.CHECK: "This draft is being checked now"}


class Record(Hold):
    """A draft that passed, in a file of its own database, so another connection can press I applied meanwhile."""

    def setUp(self):
        super().setUp()
        self.sent = self.folder / store.SENT_FOLDER
        self.passed()

    def passed(self, text=None):
        self.resume.write_text(text or self.draft, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])

    def row(self):
        return store.get_job(self.conn, self.job)

    def press(self, **more):
        """I applied from a page of its own, as the server does it. Returns what it was refused with, or None."""
        with closing(store.connect(self.db)) as page:
            try:
                server.apply_action(page, self.job, {**APPLIED, **more}, CFG)
            except ValueError as err:
                page.rollback()
                return str(err)
            page.commit()

    def command(self, *argv):
        """`pyrite <argv>`: what it printed, or what it stopped with."""
        out = io.StringIO()
        with mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(self.db)), \
                mock.patch.object(cli, "load_config", return_value=CFG), contextlib.redirect_stdout(out):
            try:
                cli.main([str(arg) for arg in argv])
            except SystemExit as stopped:
                return str(stopped.code)
        return out.getvalue()

    def seen(self):
        """What the page sends as the draft it showed."""
        job = server._enrich(self.row(), CFG, "2026-01-05")
        return {"checked": job["check_result"]["checked"], "changed": job["changed_since_check"]}

    def shown(self):
        """What the page sends as the verdict it showed, with the draft."""
        return {"seen": self.seen(), "verdict": server._enrich(self.row(), CFG, "2026-01-05").get("verdict")}

    def assertNothingSent(self):
        row = self.row()
        self.assertEqual((row["applied_at"], row["sent_files"] or ""), (None, ""))
        self.assertFalse(self.sent.exists())


class WhileSomethingHasTheDraft(Record):
    def test_i_applied_is_refused_and_says_what_to_wait_for(self):
        for by, says in KINDS.items():
            with self.subTest(by), drafthold.holding(self.conn, self.job, by):
                said = self.press()
                self.assertIn(says, said or "")
                self.assertIn("Press I applied once", said)
                said = self.command("status", self.job, "applied")
                self.assertIn(says, said)
                self.assertIn(f"Job {self.job}", said)
                self.assertNothingSent()
        self.assertIsNone(self.press())  # Free again.
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), self.draft)

    def test_a_rewrite_asked_for_and_not_yet_holding_the_draft_counts(self):
        refresh.begin(self.conn, self.job)
        self.assertEqual(self.press(), "Claude is rewriting this draft. Press I applied once it's done.")
        self.assertNothingSent()

    def test_one_job_held_leaves_all_of_a_commands_jobs_as_they_were(self):
        other = self.add(source_id="o1", company="Firm", title="Engineer", status="ready")
        self.conn.commit()
        with drafthold.holding(self.conn, self.job, drafthold.REWRITE):
            self.command("status", other, self.job, "applied")
        self.assertIsNone(store.get_job(self.conn, other)["applied_at"])

    def test_every_other_move_still_goes_through(self):
        # Passing is no record of what was sent, and an application made without the draft keeps none of its files.
        with drafthold.holding(self.conn, self.job, drafthold.REWRITE):
            server.apply_action(self.conn, self.job, {"action": "applied_without_draft", "date": "", "note": ""}, CFG)
        self.assertTrue(self.row()["applied_at"])
        self.assertFalse(self.sent.exists())

    def test_reopening_one_already_sent_isnt_held(self):
        self.assertIsNone(self.press())
        store.set_status(self.conn, self.job, "withdrawn")
        self.conn.commit()
        with drafthold.holding(self.conn, self.job, drafthold.REWRITE):
            self.assertIsNone(self.press())
        self.assertEqual(self.row()["status"], "applied")

    def test_one_with_no_folder_can_be_marked(self):
        bare = self.add(source_id="o2", company="Firm", title="Engineer", status="new")
        self.conn.commit()
        self.assertIn("no copy of what was sent", self.command("status", bare, "applied"))


class TheReviewersCases(Record):
    def test_the_run_clearing_a_drafts_warnings(self):
        # sent/ got the line Claude had just written and nothing had checked.
        self.resume.write_text(self.blocked, encoding="utf-8")
        pipeline.finish_job(self.conn, CFG, self.job)
        said = []

        def does(cmd):
            if self.calls == 1:
                self.resume.write_text(self.draft, encoding="utf-8")
                return ended(cmd)
            self.resume.write_text(self.draft + MADE_UP, encoding="utf-8")
            said.append(self.press())
            return ended(cmd)
        self.claude_does(does)
        with mock.patch.object(daily.checks, "polish_requests", return_value=["Clear it."]):
            self.assertTrue(self.tailor())
        self.assertIn("is writing this draft now", said[0] or "")
        self.assertNothingSent()
        self.assertIsNone(self.press())
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), self.draft)

    def test_a_rewrite_while_its_documents_are_built(self):
        self.claude_does(lambda cmd: ended(cmd, said=f'<document name="resume.md">\n{self.draft}\n</document>\n\nDone.'))
        refresh.begin(self.conn, self.job)
        said = []
        self.build.side_effect = lambda *a, **k: said.append(self.press()) or ""
        self.assertTrue(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertIn("Claude is rewriting this draft", said[0] or "")
        self.assertEqual(self.row()["status"], "ready")
        self.assertNothingSent()


class EveryBuildHoldsTheDraft(Record):
    """Check again, Save and check, `pyrite finish` and confirming a line build documents too."""

    def pressed_during(self, act):
        said = []
        self.build.side_effect = lambda *a, **k: said.append(self.press()) or ""
        act()
        self.assertEqual(len(said), 1)
        self.assertEqual(said[0], "This draft is being checked now. Press I applied once that's done.")
        self.assertNothingSent()
        self.assertIsNone(drafthold.holder(self.conn, self.job))

    def test_check_again(self):
        self.pressed_during(lambda: server.apply_action(self.conn, self.job, {"action": "recheck"}, CFG))

    def test_save_and_check(self):
        self.pressed_during(lambda: drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"}))

    def test_finish(self):
        self.pressed_during(lambda: self.command("finish", self.job))

    def test_a_check_that_breaks_lets_go(self):
        self.build.side_effect = RuntimeError("no")
        for act in (lambda: server.apply_action(self.conn, self.job, {"action": "recheck"}, CFG),
                    lambda: drafts.save(self.conn, CFG, self.job, {"resume": self.draft + "\n"})):
            with self.assertRaises(RuntimeError):
                act()
            self.assertIsNone(drafthold.holder(self.conn, self.job))

    def test_an_edit_refused_writes_nothing(self):
        for by, says in ((drafthold.RUN, "is writing this draft now"), (drafthold.REWRITE, "Claude is rewriting"),
                         (drafthold.CHECK, "being checked now")):
            with self.subTest(by), drafthold.holding(self.conn, self.job, by), closing(store.connect(self.db)) as page:
                for act in (lambda page=page: drafts.save(page, CFG, self.job, {"resume": "Mine."}),
                            lambda page=page: server.apply_action(page, self.job, {"action": "recheck"}, CFG)):
                    with self.assertRaisesRegex(ValueError, says if by != drafthold.REWRITE else "rewriting|refreshed"):
                        act()
                self.assertEqual(self.resume.read_text(encoding="utf-8"), self.draft)
                self.assertEqual(drafthold.holder(self.conn, self.job), by)

    def test_a_rewrite_and_a_run_wait_for_a_check(self):
        with drafthold.holding(self.conn, self.job, drafthold.CHECK):
            with self.assertRaisesRegex(ValueError, "being checked now. Rewrite it once that's done"):
                refresh.begin(self.conn, self.job)
            with self.assertRaises(drafthold.Held):
                self.tailor()


class AVerdictNeverMovesASentJob(Record):
    """Behind the hold: an application recorded without the draft while its documents are built."""

    def test_however_the_build_ends(self):
        for start, text in (("ready", self.draft), ("needs_fix", self.draft), ("ready", self.blocked)):
            with self.subTest(start=start, passes=text == self.draft):
                self.build.side_effect = None
                self.passed()
                if start == "needs_fix":
                    self.resume.write_text(self.blocked, encoding="utf-8")
                    pipeline.finish_job(self.conn, CFG, self.job)
                self.resume.write_text(text, encoding="utf-8")
                real = checks.check_application

                def slow(*args, real=real, **kw):
                    found = real(*args, **kw)
                    if not self.row()["applied_at"]:
                        with closing(store.connect(self.db)) as page:
                            tracking.record_applied(page, self.job, "", "")
                            page.commit()
                    return found
                with mock.patch.object(checks, "check_application", side_effect=slow):
                    report = pipeline.finish_job(self.conn, CFG, self.job)
                self.assertFalse(report["ok"])
                self.assertIn("frozen", report["errors"][0])
                self.assertEqual(self.row()["status"], "applied")
                kinds = [r[0] for r in self.conn.execute("SELECT kind FROM events WHERE job_id = ? ORDER BY id", (self.job,))]
                self.assertEqual(kinds[-1], "applied")
                self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL WHERE id = ?", (self.job,))
                self.conn.commit()

    def test_a_job_you_passed_on_meanwhile_stays_passed(self):
        def passes(*a, **k):
            with closing(store.connect(self.db)) as page:
                store.set_status(page, self.job, "passed")
                page.commit()
            return ""
        self.build.side_effect = passes
        pipeline.finish_job(self.conn, CFG, self.job)
        self.assertEqual(self.row()["status"], "passed")

    def test_a_rewrite_stops_there_without_asking_claude_again(self):
        self.claude_does(lambda cmd: ended(cmd, said=f'<document name="resume.md">\n{self.draft}\n</document>\n\nDone.'))
        refresh.begin(self.conn, self.job)

        def applied(*a, **k):
            with closing(store.connect(self.db)) as page:
                tracking.record_applied(page, self.job, "", "")
                page.commit()
            return ""
        self.build.side_effect = applied
        self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.calls, 1)
        self.assertIn("You sent this application during the run", refresh.states(self.conn)[self.job]["detail"])


class WhatThePageShowed(Record):
    def test_the_draft_it_showed_is_kept(self):
        self.assertIsNone(self.press(seen=self.seen()))
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), self.draft)

    def test_a_draft_changed_since_is_refused_even_if_it_passed_again(self):
        seen = self.seen()
        self.passed(self.draft + "\n")
        said = self.press(seen=seen)
        self.assertIn("resume.md changed after this page showed you the draft", said or "")
        self.assertNothingSent()
        self.assertIsNone(self.press(seen=self.seen()))

    def test_a_document_or_letter_added_since_is_a_change(self):
        seen = self.seen()
        (self.folder / "cover-letter.md").write_text("Hello.", encoding="utf-8")
        self.assertIn("cover-letter.md changed", self.press(seen=seen) or "")

    def test_a_change_the_question_named_is_yours_to_record(self):
        # The question says the check doesn't cover it, and OK records it either way (#596).
        self.resume.write_text(self.draft + "\n- Mine.\n", encoding="utf-8")
        seen = self.seen()
        self.assertEqual(seen["changed"], ["resume.md"])
        self.assertIsNone(self.press(seen=seen))

    def test_the_same_files_checked_again_are_the_same_draft(self):
        # As after a line you confirmed in another draft, which checks every ready one again (#525).
        seen = self.seen()
        self.passed()
        self.assertIsNone(self.press(seen=seen))

    def test_what_isnt_a_draft_shown_is_refused(self):
        for bad in ("x", [], {"checked": "x", "changed": []}, {"checked": {}, "changed": "resume.md"}, {"checked": {"a": 1}, "changed": []},
                    {"checked": {}, "changed": [1]}, {"changed": []}):
            with self.subTest(bad):
                self.assertIn("draft as the page showed it", self.press(seen=bad) or "")
        self.assertNothingSent()

    def judged_again(self, errors=(), warnings=()):
        """The same files checked again by itself, as after an edit to the fact bank, with this said about them (#667)."""
        real = checks.check_application

        def said(*args, **kw):
            found = real(*args, **kw)
            return {**found, "ok": not errors, "errors": list(errors), "warnings": [*found["warnings"], *warnings]}
        with mock.patch.object(checks, "check_application", side_effect=said):
            pipeline.finish_job(self.conn, CFG, self.job)

    def test_a_draft_blocked_since_is_refused_though_its_files_are_the_same(self):
        shown = self.shown()
        self.judged_again(errors=["7 isn't in your facts."])
        said = self.press(**shown)
        self.assertEqual(said, "The assay blocked this draft after this page showed it. Nothing was recorded.")
        self.assertNothingSent()
        self.assertEqual(self.row()["status"], "needs_fix")

    def test_a_pass_that_says_something_else_now_is_refused(self):
        # The question names the first warning, so a new one hasn't been asked about.
        shown = self.shown()
        self.judged_again(warnings=["Something new to read."])
        said = self.press(**shown)
        self.assertIn("checked again after this page showed it", said or "")
        self.assertIn("Nothing was recorded", said)
        self.assertNothingSent()
        self.assertIsNone(self.press(**self.shown()))

    def test_the_same_verdict_reached_again_is_what_the_page_showed(self):
        shown = self.shown()
        self.judged_again()
        self.assertIsNone(self.press(**shown))

    def test_a_blocked_draft_the_page_showed_as_blocked_can_still_be_recorded(self):
        self.resume.write_text(self.blocked, encoding="utf-8")
        pipeline.finish_job(self.conn, CFG, self.job)
        self.assertIsNone(self.press(verdict=self.shown_blocked()))

    def shown_blocked(self):
        return server._enrich(self.row(), CFG, "2026-01-05")["verdict"]

    def test_a_fact_changed_since_the_page_showed_the_pass_is_named(self):
        # Before the check that follows an edit to the fact bank has run, the page still says it passed.
        shown = self.shown()
        facts = support.WORKSPACE / "profile" / "facts.md"
        was = facts.read_bytes()
        self.addCleanup(facts.write_bytes, was)
        facts.write_bytes(was + b"\n- Something new.\n")
        self.assertIn("facts.md changed after this page showed you the draft", self.press(**shown) or "")
        self.assertNothingSent()
        self.assertIsNone(self.press(**self.shown()))  # Named in the question now, so it's yours to record.

    def test_a_verdict_that_isnt_text_is_refused(self):
        for bad in ({}, 3, ["x"]):
            with self.subTest(bad):
                self.assertIn("verdict", self.press(verdict=bad) or "")
        self.assertNothingSent()

    def test_its_a_conflict_to_the_page(self):
        seen = self.seen()
        self.resume.write_text("Other.", encoding="utf-8")
        with self.assertRaises(settings.Conflict):
            server.apply_action(self.conn, self.job, {**APPLIED, "seen": seen}, CFG)
        self.assertFalse(self.conn.in_transaction)  # The lock went with the refusal.

    def test_the_command_says_when_the_pass_doesnt_cover_what_it_kept(self):
        self.resume.write_text(self.draft + "\n- Mine.\n", encoding="utf-8")
        said = self.command("status", self.job, "applied")
        self.assertIn("Kept a read-only copy", said)
        self.assertIn("resume.md changed after the assay passed the draft", said)


class ACopyThatStops(Record):
    def stops(self, target, name):
        """I applied, killed as `name` is called: what was open is rolled back, as a process that died leaves it."""
        class Killed(BaseException):
            pass
        with mock.patch.object(target, name, side_effect=Killed), closing(store.connect(self.db)) as page:
            with self.assertRaises(Killed):
                server.apply_action(page, self.job, APPLIED, CFG)

    def test_after_the_copy_and_before_the_record_the_next_one_asks_which_went(self):
        self.stops(tracking, "keep_undo")
        self.assertIsNone(self.row()["applied_at"])
        self.passed(self.draft + "\n")
        self.assertIn("Which did you send", self.press() or "")  # You may have sent the copy before it stopped (#694).
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual((self.sent / "resume.md").read_bytes(), self.resume.read_bytes())
        self.assertEqual(store.sent_changes(self.row()), ([], False))
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith(".") and p.name != store.MADE], [])

    def test_a_document_only_the_stopped_copy_had_goes(self):
        (self.folder / "cover-letter.md").write_text(support.LETTER, encoding="utf-8")
        self.stops(tracking, "keep_undo")
        (self.folder / "cover-letter.md").unlink()
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual([p.name for p in self.sent.iterdir()], ["resume.md"])

    def test_a_copy_made_by_hand_is_still_kept(self):
        self.sent.mkdir()
        (self.sent / "resume.md").write_text("As I sent it.", encoding="utf-8")
        with self.assertRaises(store.WhichSent):  # Only you know whether it's what went (#673).
            self.stops(tracking, "keep_undo")
        self.assertIsNone(self.press(keep="sent"))
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), "As I sent it.")

    def test_a_copy_changed_by_hand_after_it_stopped_is_kept(self):
        import os
        self.stops(tracking, "keep_undo")
        os.chmod(self.sent / "resume.md", 0o600)
        (self.sent / "resume.md").write_text("As I sent it.", encoding="utf-8")
        self.assertIn("Which did you send", self.press() or "")
        self.assertIsNone(self.press(keep="sent"))
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), "As I sent it.")

    def test_one_of_two_from_the_command_line_leaves_no_copy_to_pass_for_the_other(self):
        other = self.root / "applications" / "other"
        other.mkdir()
        (other / "resume.md").write_text("Other.", encoding="utf-8")
        second = self.add(source_id="o1", company="Firm", title="Engineer", status="ready", app_folder="applications/other")
        self.conn.commit()
        real = shutil.copyfile

        def locked(src, dst, *a, **k):
            if "other" in str(src):
                raise PermissionError(13, "The file is in use by another process", str(src))
            return real(src, dst, *a, **k)
        with mock.patch.object(shutil, "copyfile", locked):
            said = self.command("status", self.job, second, "applied")
        self.assertIn("resume.md couldn't be copied", said)
        self.assertIsNone(self.row()["applied_at"])
        self.passed(self.draft + "\n")
        self.assertIn("Which did you send", self.press() or "")
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual((self.sent / "resume.md").read_bytes(), self.resume.read_bytes())

    def test_a_locked_document_is_named_and_nothing_is_recorded(self):
        with mock.patch.object(shutil, "copyfile", side_effect=PermissionError(13, "In use", str(self.resume))):
            said = self.press()
        self.assertIn("resume.md couldn't be copied", said or "")
        self.assertIn("nothing was recorded", said)
        self.assertNothingSent()

    def test_after_an_older_database_is_put_back_youre_asked_and_the_draft_can_be_kept(self):
        # Sent and recorded, then a backup from before is put back: the job is ready again, and only you know that the copy
        # in sent/ went (#673, #694).
        self.assertIsNone(self.press())
        self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL, sent_files = NULL WHERE id = ?", (self.job,))
        self.conn.commit()
        self.passed(self.draft + "\n")
        self.assertIn("Which did you send", self.press() or "")
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual((self.sent / "resume.md").read_text(encoding="utf-8"), self.draft + "\n")
        aside, = store.set_aside(self.folder)
        self.assertEqual((aside / "resume.md").read_text(encoding="utf-8"), self.draft)

    def test_undo_takes_it_all_back(self):
        self.assertIsNone(self.press())
        tracking.undo(self.conn, self.job)
        self.conn.commit()
        self.assertNothingSent()
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith(".") and p.name != store.MADE], [])


class OnThePageItself(OnThePage, Record):
    def test_the_page_sends_the_draft_it_showed(self):
        self.conn.execute("UPDATE jobs SET url = 'https://example.com/job' WHERE id = ?", (self.job,))

        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.evaluate("() => { refresh = async () => {}; }")  # The page as loaded, between two states.
            self.passed(self.draft + "\n")
            support.i_applied(page)
            page.wait_for_selector("#refresh-error .callout")
            return page.inner_text("#refresh-error")
        said = self.on_page(look, f"#job-{self.job}")
        self.assertIn("changed after this page showed you the draft", said)
        self.assertNothingSent()

    def test_the_ready_desk_sends_it_too(self):
        def look(page, dialogs):
            page.wait_for_function("() => typeof stageApplied === 'function'")
            return page.evaluate("""async () => {
                const sent = []; jobAction = async (id, body) => { sent.push(body); };
                const button = stageApplied(state.jobs.find((j) => j.status === 'ready'));
                document.body.append(button); button.click(); document.querySelector('.applied-question button.primary').click(); await new Promise((r) => setTimeout(r, 50)); return sent[0]; }""")
        body = self.on_page(look)
        self.assertEqual(body["seen"], json.loads(json.dumps(self.seen())))
        self.assertEqual(body["verdict"], self.shown()["verdict"])
        self.assertTrue(body["verdict"])


class TheOpenPanelKeepsUp(OnThePage, Record):
    """A job's panel left open while its draft is checked again by itself (#667)."""

    TYPING = "#drawer textarea[aria-label='Your notes']"

    def blocked_meanwhile(self):
        with closing(store.connect(self.db)) as other:
            self.resume.write_text(self.blocked, encoding="utf-8")
            pipeline.finish_job(other, CFG, self.job)

    def test_it_shows_the_new_verdict_and_keeps_what_you_were_doing(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.set_viewport_size({"width": 1400, "height": 500})  # So the panel scrolls to where you type.
            page.click(self.TYPING)
            page.keyboard.type("Ask about travel")
            page.keyboard.press("ArrowLeft")
            page.evaluate("() => { window.drawn = document.querySelector('#drawer .job-number'); }")
            page.evaluate("look()")
            same = page.evaluate("() => window.drawn.isConnected")
            self.blocked_meanwhile()
            before = page.evaluate("() => document.activeElement.getBoundingClientRect().top")
            page.evaluate("look()")
            page.wait_for_function("() => !window.drawn.isConnected")
            after = page.evaluate("""() => { const el = document.activeElement; return {
                label: el.getAttribute('aria-label'), text: el.value, caret: el.selectionStart, top: el.getBoundingClientRect().top,
                tab: document.querySelector('#drawer [role=tab][aria-selected=true]').dataset.tab,
                applied: [...document.querySelectorAll('#drawer .job-actions > .row > button')].map((b) => b.textContent) }; }""")
            page.wait_for_function("() => document.querySelector('#said').textContent")
            return same, before, after, page.inner_text("#drawer"), page.inner_text("#said")
        same, before, after, drawer, said = self.on_page(look, f"#job-{self.job}")
        self.assertTrue(same, "nothing changed, so nothing is drawn again")
        self.assertEqual((after["label"], after["text"], after["caret"]), ("Your notes", "Ask about travel", len("Ask about travel") - 1))
        self.assertAlmostEqual(before, after["top"], delta=2)
        self.assertEqual(after["tab"], "overview")
        self.assertNotIn("I applied", after["applied"])
        self.assertIn("Blocked by the fact check", drawer)
        self.assertEqual(said, "This draft was checked again. 1 line is blocked.")

    def test_sent_from_another_window_isnt_said_to_be_a_check(self):
        """Once a job is sent it has no verdict, and the page read that as one that had changed."""
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.evaluate("() => { window.told = []; announce = (said) => window.told.push(said); }")
            self.assertIsNone(self.press())
            page.evaluate("async (id) => { state = await api('/api/state'); await redrawKeeping(id); }", self.job)
            return page.evaluate("() => window.told"), page.inner_text("#drawer")
        told, drawer = self.on_page(look, f"#job-{self.job}")
        self.assertIn("Waiting to hear", drawer)
        self.assertEqual([said for said in told if "checked" in said or "passes" in said], [])

    def test_an_open_form_and_fold_stay_as_they_are(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.click("#drawer details.more summary")
            page.click("#drawer .more-menu button:text-is('Edit')")
            page.fill("#drawer .edit-form input[type=date]", "2026-01-02")
            self.blocked_meanwhile()
            page.evaluate("look()")
            page.wait_for_function("() => document.querySelector('#drawer').innerText.includes('Blocked by the fact check')")
            return page.evaluate("""() => { const box = document.querySelector('#drawer .edit-form'); return [box.hidden,
                box.querySelector('input[type=date]').value, box.contains(document.activeElement)]; }""")
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), [False, "2026-01-02", True])

    def test_the_panel_you_closed_or_left_isnt_drawn_back(self):
        other = self.add(source_id="o1", company="Firm", title="Engineer", status="new")

        def look(page, dialogs):
            found = []
            for to in (None, other):
                page.evaluate(f"openJob({self.job})")
                page.wait_for_function(f"() => openJobId === {self.job}")
                self.passed()
                page.evaluate("refresh()")
                page.evaluate(f"openJob({self.job})")
                self.blocked_meanwhile()
                # The panel's own request is on its way when you go.
                page.evaluate("""async (to) => { const real = api; let gone = false;
                    api = async (path, body) => { const answer = await real(path, body);
                        if (!gone && path.startsWith('/api/job/')) { gone = true; api = real; await (to ? openJob(to) : closeDrawer()); } return answer; };
                    await look(); if (!gone) throw new Error('nothing was asked for'); }""", to)
                found.append(page.evaluate("() => [openJobId, document.querySelector('#drawer').hidden]"))
            return found
        self.assertEqual(self.on_page(look, f"#job-{self.job}"), [[None, True], [other, False]])

    def test_i_applied_refused_for_a_new_verdict_shows_that_verdict(self):
        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            self.blocked_meanwhile()
            support.i_applied(page)
            page.wait_for_selector("#refresh-error .callout")
            return page.inner_text("#refresh-error"), page.inner_text("#drawer")
        said, drawer = self.on_page(look, f"#job-{self.job}")
        self.assertIn("The assay blocked this draft after this page showed it. Nothing was recorded.", said)
        self.assertIn("Blocked by the fact check", drawer)
        self.assertNothingSent()


if __name__ == "__main__":
    unittest.main()
