"""What's in sent/ and what the database says was sent, kept as one record however they come apart (#670, #673): a stop
between the copy and the record, Undo, an older database put back, a second I applied, a check again, and the commands.

The rule: the database says what was sent, by fingerprint, and sent/ holds those files. A copy the database doesn't have
on record may be what went, whoever made it (#694): To do and the job say it's there, and when it isn't the draft you say
which was sent. What's kept is one draft whole, never a mix, and a copy that gives way is set aside, not deleted."""
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import unittest
import unittest.mock as mock
from contextlib import closing
from datetime import date, datetime, timedelta

import support
from support import CFG, OnThePage

from pyrite import checks, pipeline, server, store, tracking
from pyrite.sections import basics
from test_sent_record import APPLIED, Record


class Killed(BaseException):
    pass


class Copies(Record):
    def setUp(self):
        super().setUp()
        (self.folder / "cover-letter.md").write_text(support.LETTER, encoding="utf-8")
        self.mark("v1")

    def mark(self, name):
        """Edit the draft so it can be told apart, and check it: it passes."""
        self.resume.write_text(f"{self.draft}\n<!-- {name} -->\n", encoding="utf-8")
        with mock.patch.object(checks, "check_application", side_effect=self.passes(checks.check_application)):
            self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])

    def passes(self, real):
        return lambda *a, **kw: {**real(*a, **kw), "ok": True, "errors": []}

    def which(self, folder=None):
        """The draft a folder holds, by its mark, or None for no resume there."""
        path = (folder or self.sent) / "resume.md"
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8")
        return text.rsplit("<!-- ", 1)[1].split(" ")[0] if "<!-- " in text else text

    def aside(self):
        return {path.name: self.which(path) for path in sorted(self.folder.iterdir()) if path.name.startswith("sent-set-aside-")}

    def recorded(self):
        return json.loads(self.row()["sent_files"] or "{}")

    def assertRecordIs(self, name):
        """The database and sent/ agree, and it's this draft."""
        self.assertEqual(self.which(), name)
        held = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in store.sent_copies(self.folder)}
        self.assertEqual(self.recorded(), held)
        self.assertIsNone(store.sent_drift(self.row()))
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.startswith(".") and p.name != store.MADE], [])

    def killed(self, **more):
        """I applied, stopped once the copy is made and before it's recorded."""
        with mock.patch.object(tracking, "keep_undo", side_effect=Killed), closing(store.connect(self.db)) as page, self.assertRaises(Killed):
            server.apply_action(page, self.job, {**APPLIED, **more}, CFG)

    def undo(self):
        with closing(store.connect(self.db)) as page:
            server.apply_action(page, self.job, {"action": "undo"}, CFG)
            page.commit()

    def backup(self):
        """The database as it is, to put back later: calling what this returns does."""
        self.conn.commit()
        kept = sqlite3.connect(":memory:")
        self.addCleanup(kept.close)
        self.conn.backup(kept)

        def put_back():
            self.conn.commit()
            kept.backup(self.conn)
        return put_back

    def by_hand(self, name="hand", file="resume.md"):
        self.sent.mkdir(exist_ok=True)
        (self.sent / file).write_text(f"As I sent it. <!-- {name} -->", encoding="utf-8")

    def timeline(self):
        return [r["detail"] for r in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = 'sent_copy' ORDER BY id", (self.job,))]

    def forget_ledger(self):
        """As a copy an older Pyrite made, before it noted which were its own."""
        (self.folder / store.MADE).unlink(missing_ok=True)


class ACopyNothingRecorded(Copies):
    """Pyrite's own copy, with nothing on record: you may have sent it, or not, so you're asked (#694). Whichever of these
    left it there, what's kept is what you say."""

    def left_by_a_stop(self):
        self.killed()

    def left_by_a_stop_then_undo(self):
        self.killed()
        self.mark("v2")
        self.assertIsNone(self.press(keep="draft"))
        self.undo()

    def left_by_put_back(self):
        put_back = self.backup()
        self.assertIsNone(self.press())
        put_back()

    def left_by_put_back_and_a_stop(self):
        self.left_by_put_back()
        self.mark("v2")
        self.killed(keep="draft")

    def left_by_an_undo_that_stopped(self):
        self.assertIsNone(self.press())
        with mock.patch.object(store, "take_back_sent", side_effect=Killed), self.assertRaises(Killed):
            self.undo()
        self.assertEqual(self.which(), "v1")

    def left_by_an_undo_of_another(self):
        # The database put back is of the first I applied, and sent/ holds the second.
        self.assertIsNone(self.press())
        put_back = self.backup()
        self.undo()
        self.mark("v2")
        self.assertIsNone(self.press())
        put_back()
        self.undo()

    def test_the_next_i_applied_asks_and_keeps_the_draft_if_thats_what_went(self):
        for how in (self.left_by_a_stop, self.left_by_a_stop_then_undo, self.left_by_put_back, self.left_by_put_back_and_a_stop,
                    self.left_by_an_undo_that_stopped, self.left_by_an_undo_of_another):
            with self.subTest(how.__name__):
                how()
                self.assertEqual((self.row()["applied_at"], self.recorded()), (None, {}))
                before = self.which()
                self.mark("v3")
                if before:
                    self.assertIn("nothing on record says it was sent. Which did you send?", self.press() or "")
                    self.assertEqual((self.row()["applied_at"], self.recorded(), self.which()), (None, {}, before))
                self.assertIsNone(self.press(keep="draft"))
                self.assertRecordIs("v3")
                # Nothing is deleted: the copy that was there is set aside, and the timeline says where.
                self.assertIn(before, [None, *self.aside().values()])
                if before:
                    self.assertRegex(self.timeline()[-1], r"The copy that was there is in sent-set-aside-\d{4}-\d\d-\d\d(-\d)?/")
                # And Undo leaves it as it was before.
                self.undo()
                self.assertEqual(self.which(), before)
                self.start_again()

    def start_again(self):
        for path in sorted(self.folder.iterdir()):
            if path.is_dir():
                store._remove_folder(path)
        self.forget_ledger()
        self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL, sent_files = NULL, undo = NULL WHERE id = ?", (self.job,))
        self.conn.execute("DELETE FROM events WHERE job_id = ?", (self.job,))
        self.mark("v1")

    def test_the_same_draft_again_sets_nothing_aside(self):
        self.left_by_put_back()
        self.assertIsNone(self.press())
        self.assertRecordIs("v1")
        self.assertEqual(self.aside(), {})
        self.assertNotIn("set-aside", self.timeline()[-1])

    def test_the_copy_is_the_record_if_thats_what_went(self):
        self.left_by_put_back()
        self.mark("v2")
        self.assertIsNone(self.press(keep="sent"))
        self.assertRecordIs("v1")
        self.assertEqual(self.aside(), {})

    def test_two_in_a_day_each_keep_a_name_of_their_own(self):
        put_back = self.backup()
        for name in ("v2", "v3"):
            self.assertIsNone(self.press(keep="draft"))
            put_back()
            self.mark(name)
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual(list(self.aside().values()), ["v1", "v2"])
        day = date.today().isoformat()
        self.assertEqual(list(self.aside()), [f"sent-set-aside-{day}", f"sent-set-aside-{day}-2"])

    def test_the_commands_keep_to_the_same_rule(self):
        self.left_by_put_back()
        self.mark("v2")
        self.assertIn("--keep draft", self.command("status", self.job, "applied"))
        self.assertIsNone(self.row()["applied_at"])
        said = self.command("status", self.job, "applied", "--keep", "draft")
        self.assertIn("The copy that was there is in sent-set-aside-", said)
        self.assertRecordIs("v2")

    def test_applied_without_the_draft_doesnt_show_the_old_copy_as_what_went(self):
        self.left_by_put_back()
        tracking.record_applied(self.conn, self.job, "", "")
        self.conn.commit()
        self.assertEqual(server.job_detail(self.conn, self.job, CFG)["sent_files"], [])

    def test_an_undo_leads_to_no_question(self):
        self.assertIsNone(self.press())
        self.undo()
        self.assertEqual(self.said(), "")
        self.mark("v2")
        self.assertIsNone(self.press())
        self.assertRecordIs("v2")

    # ---- What To do and the job say before you send it ----

    KEPT = "Pyrite kept a copy to send on December 20. If you sent it, press I applied."

    def dated(self, when=None):
        when = when or datetime(datetime.now().year, 12, 20, 15, 30)
        for path in store.sent_copies(self.folder):
            os.chmod(path, 0o600)
            os.utime(path, (when.timestamp(),) * 2)

    def said(self):
        return server.job_detail(self.conn, self.job, CFG)["kept_copy"]

    def order(self):
        return next(o for o in server.build_state(self.conn, CFG)["orders"] if o.get("job_id") == self.job)

    def test_to_do_and_the_job_say_its_there_and_when(self):
        self.assertEqual((self.said(), self.order()["detail"]), ("", "Read it through, then send."))
        for how in (self.left_by_put_back, self.left_by_a_stop):
            with self.subTest(how.__name__):
                how()
                self.dated()
                self.assertEqual(self.said(), self.KEPT)
                order = self.order()
                self.assertEqual((order["kind"], order["detail"], order["whole"]), ("Send", self.KEPT, True))
                self.start_again()

    def test_it_leads_whatever_else_the_item_says_and_the_draft_may_have_changed_since(self):
        self.left_by_put_back()
        self.mark("v2")
        self.dated()
        self.conn.execute("UPDATE jobs SET fit = 'strong', fit_reason = 'Runs the same planner.' WHERE id = ?", (self.job,))
        self.assertEqual(self.order()["detail"], f"{self.KEPT} Runs the same planner.")
        self.resume.write_text("Edited since.", encoding="utf-8")
        order = self.order()
        self.assertEqual(order["kind"], "Check again")
        for words in (order["detail"], order["own"]):
            self.assertTrue(words.startswith(self.KEPT), words)

    def test_one_from_another_year_gives_it(self):
        self.left_by_put_back()
        self.dated(datetime(2024, 1, 2, 12))
        self.assertIn("a copy to send on January 2, 2024. If", self.said())

    def test_one_pyrite_cant_say_it_made_isnt_called_its_own(self):
        self.by_hand()
        self.dated()
        self.assertEqual(self.said(), "There's a copy in sent/ in this job's folder from December 20. If you sent it, press I applied.")

    def test_nothing_is_said_once_its_on_record_or_before_its_ready(self):
        self.left_by_put_back()
        self.assertIsNone(self.press())
        self.assertEqual(self.said(), "")
        self.undo()
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        self.assertEqual(self.said(), "", "a blocked draft has no I applied to press")

    def test_a_file_that_isnt_a_document_is_no_copy(self):
        self.sent.mkdir()
        (self.sent / "Thumbs.db").write_bytes(b"x")
        self.assertEqual(self.said(), "")

    # ---- The day it's recorded as sent on (#721) ----

    def left(self, day=None):
        self.day = (datetime.now().astimezone() - timedelta(days=9)).replace(hour=15, minute=30, second=0, microsecond=0)
        self.left_by_put_back()
        self.dated(day(self.day) if day else self.day)
        self.conn.execute("UPDATE jobs SET first_seen = ? WHERE id = ?", ((self.day - timedelta(days=3)).isoformat(), self.job))
        self.conn.commit()

    def applied_on(self):
        return store.local_day(self.row()["applied_at"])

    def test_pressed_a_week_later_its_that_day_that_goes_on_record(self):
        self.left()
        self.assertEqual(server.job_detail(self.conn, self.job, CFG)["kept_on"], self.day.date().isoformat())
        self.assertIsNone(self.press())
        row = self.row()
        self.assertEqual(self.applied_on(), self.day.date())
        self.assertEqual(store.local_day(row["status_changed_at"]), self.day.date())
        self.assertEqual(row["next_action_date"], (self.day.date() + timedelta(days=CFG["run"]["follow_up_days"])).isoformat())
        when = self.conn.execute("SELECT ts FROM events WHERE job_id = ? AND kind = 'applied'", (self.job,)).fetchone()[0]
        self.assertEqual(store.local_day(when), self.day.date())
        self.assertRecordIs("v1")

    def test_a_draft_that_cant_be_read_now_stops_no_page(self):
        self.left()
        real = store._fingerprint
        with mock.patch.object(store, "_fingerprint", side_effect=lambda path: real(path) if path.parent == self.sent else self.fail_to_read()):
            self.assertEqual(store.kept_on(self.row()), "")

    def fail_to_read(self):
        raise PermissionError(13, "in use")

    def test_undone_and_pressed_again_its_still_that_day(self):
        self.left()
        self.assertIsNone(self.press())
        self.undo()
        self.assertIn(f"{self.day:%B} {self.day.day}", self.said())
        self.assertIsNone(self.press())
        self.assertEqual(self.applied_on(), self.day.date())

    def test_the_copy_you_pick_has_its_day_and_the_draft_has_today(self):
        for keep in ("sent", "draft"):
            with self.subTest(keep):
                self.left()
                self.mark("v2")
                self.assertEqual(server.job_detail(self.conn, self.job, CFG)["kept_on"], "", "it isn't this draft's day")
                with closing(store.connect(self.db)) as page, self.assertRaises(store.WhichSent) as asked:
                    server.apply_action(page, self.job, APPLIED, CFG)
                self.assertEqual(asked.exception.day, self.day.date().isoformat())
                self.conn.rollback()
                self.assertIsNone(self.press(keep=keep))
                self.assertEqual(self.applied_on(), self.day.date() if keep == "sent" else date.today())
                self.start_again()

    def test_where_the_day_isnt_known_its_today(self):
        def by_hand():  # Copied by hand, a file's own date may be the day it was written.
            self.left()
            store._remove_folder(self.sent)
            self.by_hand()
            self.dated(self.day)

        def ahead():
            self.left(lambda day: day + timedelta(days=30))

        def before_the_job():  # As a folder unzipped by a tool that dates every file 1980.
            self.left(lambda day: day - timedelta(days=9))

        for how, keep in ((by_hand, "sent"), (ahead, None), (before_the_job, None), (lambda: None, None)):
            with self.subTest(how.__name__):
                how()
                self.assertEqual(server.job_detail(self.conn, self.job, CFG)["kept_on"], "")
                self.assertIsNone(self.press(**({"keep": keep} if keep else {})))
                self.assertEqual(self.applied_on(), date.today())
                self.start_again()

    def test_the_command_says_which_day(self):
        self.left()
        said = self.command("status", self.job, "applied")
        self.assertIn(f"Recorded as sent on {self.day.date().isoformat()}, the day that copy was made.", said)
        self.assertEqual(self.applied_on(), self.day.date())


class WhichWasSent(Copies):
    """A copy in sent/ that differs from the draft, and that Pyrite didn't make, or can't say it did."""

    def test_i_applied_names_it_and_records_nothing_until_you_say(self):
        for how in (self.by_hand, self.older_pyrite):
            with self.subTest(how.__name__):
                how()
                was = self.which()
                self.mark("v2")
                with closing(store.connect(self.db)) as page, self.assertRaises(store.WhichSent) as asked:
                    server.apply_action(page, self.job, APPLIED, CFG)
                self.assertIn("resume.md", str(asked.exception))
                self.assertIn("resume.md", asked.exception.files)
                self.assertEqual((self.row()["applied_at"], self.which()), (None, was))
                self.assertEqual(self.aside(), {})
                self.conn.rollback()

    def older_pyrite(self):
        store._remove_folder(self.sent)
        self.mark("v1")
        put_back = self.backup()
        self.assertIsNone(self.press())
        put_back()
        self.forget_ledger()

    def test_the_draft_is_kept_and_the_copy_set_aside(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="draft"))
        self.assertRecordIs("v1")
        self.assertEqual(list(self.aside().values()), ["hand"])
        self.undo()
        self.assertEqual((self.which(), self.aside()), ("hand", {}))
        self.assertIn("Which did you send", self.press())

    def test_the_copy_is_kept_as_it_is_and_never_mixed_with_the_draft(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="sent"))
        self.assertRecordIs("hand")
        self.assertEqual([p.name for p in store.sent_copies(self.folder)], ["resume.md"], "the letter is the other draft's")
        self.assertIn("already in sent/", self.timeline()[-1])
        self.assertFalse(os.access(self.sent / "resume.md", os.W_OK) and os.geteuid() != 0 if hasattr(os, "geteuid") else False)
        self.undo()
        self.assertEqual(self.which(), "hand")
        # Put back and applied again, it's still yours: nothing Pyrite did made it its own.
        self.assertIn("Which did you send", self.press())

    def changed(self):
        """What the job says of its folder since: (what changed after sending, what you've already settled)."""
        job = server.job_detail(self.conn, self.job, CFG)
        return job["changed_after_sending"], job["acknowledged_changes"]

    def test_the_copy_you_pick_isnt_said_to_have_changed_after_sending(self):
        """The draft isn't the copy, which is what you were just asked about (#703)."""
        self.by_hand()
        draft = self.resume.read_text(encoding="utf-8")
        for undone in (False, True):  # And again, once Undo has taken the first pick back.
            with self.subTest(undone=undone):
                self.assertIsNone(self.press(keep="sent"))
                self.assertEqual(self.changed(), ([], ["resume.md"]))
                self.resume.write_text(f"Changed after that, {undone}.", encoding="utf-8")
                self.assertEqual(self.changed(), (["resume.md"], []))
                self.resume.write_text(draft, encoding="utf-8")
                self.assertEqual(self.changed(), ([], ["resume.md"]))
                self.undo()

    def test_a_pick_taken_back_settles_nothing_for_the_draft_kept_after(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="sent"))
        self.undo()
        (self.sent / "cover-letter.md").write_text("Mine.", encoding="utf-8")
        self.mark("v2")
        self.assertIsNone(self.press(keep="draft"))
        self.assertEqual(self.changed(), ([], []))
        self.assertIsNone(self.row()["sent_ack"])

    def test_got_it_still_stands_once_the_files_on_record_are_put_back(self):
        self.assertIsNone(self.press())
        self.resume.write_text("Changed since.", encoding="utf-8")
        with closing(store.connect(self.db)) as page:
            for action in ("acknowledge_changes", "keep_sent"):
                server.apply_action(page, self.job, {"action": action}, CFG)
                page.commit()
        self.assertEqual(self.changed(), ([], ["resume.md"]))

    def test_a_copy_that_agrees_with_the_draft_isnt_asked_about(self):
        self.sent.mkdir()
        (self.sent / "resume.md").write_bytes(self.resume.read_bytes())
        (self.sent / "screenshot.png").write_bytes(b"png")
        self.assertIsNone(self.press())
        self.assertEqual(sorted(self.recorded()), ["cover-letter.md", "resume.md"])
        self.assertEqual(self.aside(), {})
        self.assertTrue((self.sent / "screenshot.png").exists())
        self.undo()
        self.assertEqual(sorted(p.name for p in self.sent.iterdir()), ["resume.md", "screenshot.png"])

    def test_a_document_of_your_own_is_asked_about_whatever_its_called(self):
        self.by_hand(file="My resume, final.PDF")
        said = self.press()
        self.assertIn("My resume, final.PDF", said or "")
        self.assertIsNone(self.press(keep="sent"))
        self.assertEqual(list(self.recorded()), ["My resume, final.PDF"])

    def test_the_command_says_how_to_say(self):
        self.by_hand()
        said = self.command("status", self.job, "applied")
        self.assertIn("--keep draft", said)
        self.assertIn("--keep sent", said)
        self.assertIsNone(self.row()["applied_at"])
        self.assertIn("applied", self.command("status", self.job, "applied", "--keep", "sent"))
        self.assertRecordIs("hand")

    def test_only_a_choice_there_is_can_be_sent(self):
        self.assertIn("draft or sent", self.press(keep="both") or "")
        self.assertIn("no copy in sent/", self.press(keep="sent") or "")
        self.assertIsNone(self.row()["applied_at"])
        self.assertIsNone(self.press(keep="draft"))
        self.assertRecordIs("v1")


class TheRecordWinsOverTheFolder(Copies):
    """A job the database says was sent, whose sent/ isn't what it recorded."""

    def drift(self):
        return server.job_detail(self.conn, self.job, CFG)["sent_drift"]

    def keeps(self, **more):
        with closing(store.connect(self.db)) as page:
            server.apply_action(page, self.job, {"action": "keep_sent", **more}, CFG)
            page.commit()

    def test_nothing_is_said_while_they_agree(self):
        self.assertIsNone(self.drift())
        self.assertIsNone(self.press())
        self.assertIsNone(self.drift())
        self.resume.write_text("Edited since.", encoding="utf-8")
        self.assertIsNone(self.drift(), "that's the folder's change, which has its own warning")

    def test_a_copy_gone_from_sent_is_put_back_from_the_folder(self):
        # A database from after I applied put back over an Undo, or sent/ deleted by hand.
        self.assertIsNone(self.press())
        put_back = self.backup()
        self.undo()
        put_back()
        self.assertEqual(self.drift(), {"missing": ["cover-letter.md", "resume.md"], "differs": [], "found": True, "held": []})
        self.keeps()
        self.assertRecordIs("v1")

    def test_another_draft_in_sent_gives_way_to_the_one_recorded_if_its_still_anywhere(self):
        put_back_unsent = self.backup()
        self.assertIsNone(self.press())
        put_back_v1 = self.backup()
        put_back_unsent()
        self.mark("v2")
        self.assertIsNone(self.press(keep="draft"))  # v1 is set aside.
        put_back_v1()
        self.assertEqual((self.drift()["differs"], self.drift()["found"]), (["resume.md"], True))
        self.keeps()
        self.assertRecordIs("v1")
        self.assertIn("v2", self.aside().values())

    def test_when_its_nowhere_only_you_can_say(self):
        self.assertIsNone(self.press())
        put_back = self.backup()
        self.undo()
        self.mark("v2")
        self.assertIsNone(self.press())
        put_back()
        drift = self.drift()
        self.assertEqual((drift["differs"], drift["found"]), (["resume.md"], False))
        with self.assertRaisesRegex(ValueError, "resume.md"):
            self.keeps()
        self.assertIn("--keep sent", self.command("sent", self.job))
        self.assertEqual(self.which(), "v2")
        self.keeps(keep="sent")
        self.assertRecordIs("v2")
        self.assertIsNone(self.drift())

    def test_undo_takes_away_only_the_files_it_recorded(self):
        self.assertIsNone(self.press())
        put_back = self.backup()
        self.undo()
        self.mark("v2")
        self.assertIsNone(self.press())
        put_back()
        self.undo()
        self.assertEqual(self.which(), "v2")

    def test_the_command_never_records_a_changed_folder_as_what_was_sent(self):
        self.assertIsNone(self.press())
        store._remove_folder(self.sent)
        self.resume.write_text("Edited since.", encoding="utf-8")
        was = self.recorded()
        said = self.command("sent", self.job)
        self.assertIn("resume.md", said)
        self.assertEqual(self.recorded(), was)
        self.assertFalse(self.sent.exists())

    def test_the_command_keeps_a_copy_already_there_for_one_sent_before(self):
        tracking.record_applied(self.conn, self.job, "", "")
        self.conn.commit()
        self.by_hand()
        self.assertIn("1 file on record", self.command("sent", self.job))
        self.assertRecordIs("hand")

    def test_the_command_with_a_folder_of_yours_asks_before_it_replaces_another(self):
        tracking.record_applied(self.conn, self.job, "", "")
        self.conn.commit()
        self.by_hand()
        mine = self.folder / "mine"
        mine.mkdir()
        (mine / "resume.md").write_text("<!-- mine -->", encoding="utf-8")
        self.assertIn("--keep", self.command("sent", self.job, "--from", "mine"))
        self.command("sent", self.job, "--from", "mine", "--keep", "draft")
        self.assertRecordIs("mine")

    def test_a_copy_that_cant_be_read_now_isnt_called_wrong(self):
        self.assertIsNone(self.press())
        real = store._fingerprint

        def locked(path):
            if path.parent.name == "sent":
                raise PermissionError(13, "In use", str(path))
            return real(path)
        with mock.patch.object(store, "_fingerprint", side_effect=locked):
            self.assertIsNone(self.drift())
        self.undo()
        self.by_hand()
        with mock.patch.object(store, "_fingerprint", side_effect=locked):
            said = self.press()
        self.assertIn("resume.md couldn't be copied, so nothing was recorded", said or "")

    def test_one_never_sent_has_nothing_to_settle(self):
        with self.assertRaisesRegex(ValueError, "hasn't been applied to"):
            self.keeps(keep="sent")


class StoppedAtAnyStep(Copies):
    """Undo and I applied, stopped at each line of tracking.py and store.py they run (#701). On record as sent, the files
    are there; and no copy made before is ever lost."""

    def stopped(self, **body):
        """Press it from the same start again and again, stopped one line later each time, until it runs through. Yields
        how many lines it ran."""
        put_back, start = self.backup(), self.root / f"start-{'-'.join(body.values())}"
        shutil.copytree(self.folder, start)
        self.addCleanup(shutil.rmtree, start, True)
        ours = {tracking.__file__, store.__file__}
        for steps in range(1, 2000):
            left = steps

            def trace(frame, event, _arg):
                nonlocal left
                if frame.f_code.co_filename not in ours:
                    return None
                if event == "line":
                    left -= 1
                    if not left:
                        raise Killed
                return trace
            was = sys.gettrace()
            with closing(store.connect(self.db)) as page:
                sys.settrace(trace)
                try:
                    server.apply_action(page, self.job, body, CFG)
                    page.commit()
                except Killed:
                    pass
                finally:
                    sys.settrace(was)
            yield steps
            if left > 0:
                return
            put_back()
            for path in self.folder.iterdir():
                store._remove_folder(path) if path.is_dir() else path.unlink()
            shutil.copytree(start, self.folder, dirs_exist_ok=True)
        self.fail("it never ran through")

    def kept_somewhere(self):
        """Every draft held in the job's folder, wherever it is."""
        return {self.which(path) for path in [self.folder, *(path for path in self.folder.iterdir() if path.is_dir())]}

    def edited(self):
        """The draft changed since, so what's in sent/ is the only copy of what went."""
        self.resume.write_text("Edited since. <!-- v2 -->", encoding="utf-8")

    def test_undo(self):
        self.assertIsNone(self.press())
        self.edited()
        for steps in self.stopped(action="undo"):
            with self.subTest(steps=steps):
                row = self.row()
                if row["applied_at"]:
                    self.assertRecordIs("v1")
                else:
                    self.assertFalse(row["sent_files"])
                # Whatever a stop left, the next I applied keeps the draft when you say so.
                if self.row()["status"] == "ready" and self.which():
                    self.assertIn("Which did you send", self.press() or "")
        self.assertEqual((self.row()["status"], self.which()), ("ready", None))

    def test_undo_of_a_copy_kept_over_one_you_made(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="draft"))
        self.edited()
        for steps in self.stopped(action="undo"):
            with self.subTest(steps=steps):
                self.assertIn("hand", self.kept_somewhere())
                if self.row()["applied_at"]:
                    self.assertRecordIs("v1")
        self.assertEqual((self.row()["status"], self.which(), self.aside()), ("ready", "hand", {}))

    def test_undo_of_one_you_made_yourself(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="sent"))
        for steps in self.stopped(action="undo"):
            with self.subTest(steps=steps):
                self.assertEqual(self.which(), "hand")
        self.assertEqual(self.row()["status"], "ready")

    def test_i_applied_over_a_copy(self):
        self.by_hand()
        for keep, kept in (("draft", "v1"), ("sent", "hand")):
            for steps in self.stopped(**APPLIED, keep=keep):
                with self.subTest(keep, steps=steps):
                    self.assertIn("hand", self.kept_somewhere())
                    if self.row()["applied_at"]:
                        self.assertRecordIs(kept)
            self.assertRecordIs(kept)
            self.undo()
            self.assertEqual(self.which(), "hand")

    def test_the_files_on_record_put_back(self):
        put_back = self.backup()
        self.assertIsNone(self.press())
        applied = self.backup()
        put_back()
        self.mark("v2")
        self.assertIsNone(self.press(keep="draft"))
        applied()
        self.edited()
        for steps in self.stopped(action="keep_sent"):
            with self.subTest(steps=steps):
                self.assertIn("v1", self.kept_somewhere())
        self.assertRecordIs("v1")

    def test_a_second_i_applied_as_undo_is_at_work_keeps_its_files(self):
        self.assertIsNone(self.press())
        real = store.connect
        pressed = []

        class Page(sqlite3.Connection):
            def commit(page):
                super().commit()
                if not pressed and not self.row()["applied_at"]:
                    pressed.append(self.press())  # Another tab, the moment Undo is on record.
        with mock.patch.object(sqlite3, "connect", side_effect=lambda *a, **kw: self.connect(*a, factory=Page, **kw)):
            page = real(self.db)
        with closing(page):
            server.apply_action(page, self.job, {"action": "undo"}, CFG)
            page.commit()
        self.assertEqual(pressed, [None])
        self.assertRecordIs("v1")

    connect = staticmethod(sqlite3.connect)


class ACheckAgainReadsTheDraft(Copies):
    """An old copy in sent/ doesn't make an unsent draft's folder a record."""

    def setUp(self):
        super().setUp()
        put_back = self.backup()
        self.assertIsNone(self.press())
        put_back()

    def test_its_checked_as_a_draft(self):
        old = self.folder / "Alex_Rivera_Resume_Other.docx"
        old.write_bytes(b"old")
        with mock.patch.object(checks, "old_names", return_value=[old]):
            found = pipeline.finish_job(self.conn, CFG, self.job)
        self.assertNotIn("sent_drafter", found)
        self.assertFalse(old.exists(), "left from before a change of name, so it's put aside")
        self.assertNotIn("sent_drafter", self.command("check", self.job, "--json"))

    def test_a_name_change_still_names_it(self):
        with mock.patch.object(store, "DB_PATH", self.db):
            self.assertIn(self.folder.name, [folder.name for folder, _rows in basics._unsent_drafts()])
            self.assertIsNone(self.press())
            self.assertNotIn(self.folder.name, [folder.name for folder, _rows in basics._unsent_drafts()])


class OnThePageWhichWasSent(OnThePage, Copies):
    def test_it_asks_and_keeps_the_one_you_pick(self):
        for pick, kept in (("The copy in sent/", "hand"), ("This draft", "v1"), ("Cancel", "hand")):
            with self.subTest(pick):
                self.by_hand()

                def look(page, dialogs, pick=pick):
                    page.wait_for_selector("#drawer .job-number")
                    support.i_applied(page)
                    page.wait_for_selector("dialog.which-sent[open]")
                    asked = page.inner_text("dialog.which-sent")
                    page.click(f"dialog.which-sent button:text-is('{pick}')")
                    page.wait_for_selector("dialog.which-sent", state="detached")
                    page.wait_for_function("() => /Waiting to hear|Nothing was recorded/.test(document.querySelector('#toast').textContent"
                                           " + document.querySelector('#refresh-error').textContent)")
                    return asked
                asked = self.on_page(look, f"#job-{self.job}")
                self.assertIn("resume.md", asked)
                self.assertEqual(self.which(), kept)
                self.assertEqual(bool(self.row()["applied_at"]), pick != "Cancel")
                if pick != "Cancel":
                    self.undo()
                    store._remove_folder(self.sent)

    def test_to_do_and_the_panel_say_you_may_have_sent_it(self):
        put_back = self.backup()
        self.assertIsNone(self.press())
        put_back()
        kept = "If you sent it, press I applied."

        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            overview = page.inner_text("#job-panel-overview .kept-copy")
            page.click("#drawer [role=tab][data-tab=documents]")
            documents = page.inner_text("#job-panel-documents .kept-copy")
            page.keyboard.press("Escape")
            orders = page.inner_text("#orders")
            page.evaluate("location.hash = '#pipeline/ready'")
            page.wait_for_selector(".ready-holds")
            return overview, documents, orders, page.inner_text(".ready-holds")
        for said in self.on_page(look, f"#job-{self.job}"):
            self.assertIn(kept, said)

    def kept_nine_days_ago(self, draft):
        """A copy nothing recorded, kept nine days ago, beside a draft that's it (v1) or isn't."""
        day = datetime.now().astimezone().replace(hour=12) - timedelta(days=9)
        put_back = self.backup()
        self.assertIsNone(self.press())
        put_back()
        for path in store.sent_copies(self.folder):
            os.chmod(path, 0o600)
            os.utime(path, (day.timestamp(),) * 2)
        self.conn.execute("UPDATE jobs SET first_seen = ? WHERE id = ?", ((day - timedelta(days=3)).isoformat(), self.job))
        self.mark(draft)
        self.conn.commit()
        return day.date()

    def test_the_question_names_the_day_that_will_be_recorded(self):
        day = self.kept_nine_days_ago("v2")

        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            shown = page.evaluate("(iso) => shortDate(iso)", day.isoformat())
            support.i_applied(page)
            page.wait_for_selector("dialog.which-sent[open]")
            asked = page.inner_text("dialog.which-sent")
            page.click("dialog.which-sent button:text-is('The copy in sent/')")
            page.wait_for_selector("#drawer button.primary:text-is('Got a reply')")
            return shown, asked
        shown, asked = self.on_page(look, f"#job-{self.job}")
        self.assertIn(f"on {shown}", asked)
        self.assertEqual(store.local_day(self.row()["applied_at"]), day)

    def test_a_copy_that_is_the_draft_asks_which_day_it_went(self):
        """It was recorded on the copy's day, also when you sent it today (#734)."""
        today, other = datetime.now().astimezone().date(), datetime.now().astimezone().date() - timedelta(days=2)
        for number, (width, pick) in enumerate(((1400, "copy"), (390, "today"), (1400, "other"), (390, "keyboard"))):
            with self.subTest(pick):
                day = self.kept_nine_days_ago("v1")

                def look(page, dialogs, pick=pick, width=width, day=day):
                    page.set_viewport_size({"width": width, "height": 844})
                    page.wait_for_selector("#drawer .job-number")
                    copy = f"{page.evaluate('(iso) => shortDate(iso)', day.isoformat())}, when this copy was made"
                    asked = support.i_applied(page, answer=None)
                    box = "dialog.applied-question"
                    fits = page.evaluate("(box) => { const el = document.querySelector(box); return el.scrollWidth <= el.clientWidth; }", box)
                    filled = page.input_value(f"{box} input[type=date]")
                    page.click(f"{box} button:text-is('Record it')")  # With no day given it records nothing.
                    fits = fits and page.is_visible(f"{box}[open]")
                    if pick == "other":
                        page.fill(f"{box} input[type=date]", other.isoformat())
                        page.click(f"{box} button:text-is('Record it')")
                    elif pick == "keyboard":
                        page.focus(f"{box} button:text-is('{copy}')")
                        page.keyboard.press("Tab")
                        page.keyboard.press("Enter")
                    else:
                        page.click(f"{box} button:text-is('{copy if pick == 'copy' else 'Today'}')")
                    page.wait_for_selector("#drawer button.primary:text-is('Got a reply')")
                    return asked, copy, fits, filled
                asked, copy, fits, filled = self.on_page(look, f"#job-{self.job}")
                self.assertIn("Which day did you send it?", asked)
                self.assertIn(copy, asked)
                self.assertEqual((fits, filled), (True, ""))
                self.assertEqual(store.local_day(self.row()["applied_at"]), {"copy": day, "other": other}.get(pick, today))
                self.assertEqual(self.which(), "v1")
                self.undo()
                store._remove_folder(self.sent)

    def test_long_names_stay_in_the_question_on_a_phone_and_many_are_counted(self):
        names = [f"Alex_Rivera_{kind}_Lakeshore_Instruments_and_Controls.docx" for kind in ("Resume", "Cover_Letter")]
        for name in ("resume.md", *names):
            self.by_hand(file=name)

        def look(page, dialogs):
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_selector("#drawer .job-number")
            support.i_applied(page)
            page.wait_for_selector("dialog.which-sent[open]")
            fits = page.evaluate("(() => { const box = document.querySelector('dialog.which-sent'); return box.scrollWidth <= box.clientWidth; })()")
            page.click("dialog.which-sent button:text-is('The copy in sent/')")
            page.wait_for_selector("#drawer button.primary:text-is('Got a reply')")
            page.click("#drawer [role=tab][data-tab=documents]")
            return fits, page.inner_text("#drawer .sent-box")
        fits, said = self.on_page(look, f"#job-{self.job}")
        self.assertTrue(fits)
        self.assertIn("3 files in the folder aren't the same as what you sent.", said)

    def test_the_copy_you_pick_is_what_you_sent_with_no_warning_till_a_file_changes(self):
        self.by_hand()
        self.assertIsNone(self.press(keep="sent"))

        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.click("#drawer [role=tab][data-tab=documents]")
            box = page.query_selector("#drawer .sent-box")
            return box.get_attribute("class"), box.inner_text(), page.inner_text("body")
        cls, said, body = self.on_page(look, f"#job-{self.job}")
        self.assertNotIn("bad", cls)
        self.assertTrue(said.startswith("What you sent on "), said)
        self.assertIn("resume.md in the folder isn't the same as what you sent.", said)
        self.assertNotIn("Changed after sending", body)
        self.assertNotIn("Got it", said)
        self.resume.write_text("Changed after that.", encoding="utf-8")
        cls, said, body = self.on_page(look, f"#job-{self.job}")
        self.assertIn("bad", cls)
        self.assertIn("resume.md no longer matches the copy kept when you applied.", said)

    def test_a_record_that_came_apart_says_so_and_offers_the_way_back(self):
        self.assertIsNone(self.press())
        store._remove_folder(self.sent)

        def look(page, dialogs):
            page.wait_for_selector("#drawer .job-number")
            page.click("#drawer [role=tab][data-tab=documents]")
            said = page.inner_text("#drawer .sent-drift")
            page.click("#drawer .sent-drift button")
            page.wait_for_selector("#drawer .sent-drift", state="detached")
            return said, page.inner_text("#job-panel-documents")
        said, after = self.on_page(look, f"#job-{self.job}")
        self.assertIn("cover-letter.md and resume.md", said)
        self.assertIn("Kept as they were. Nothing changes them now.", after)
        self.assertRecordIs("v1")


if __name__ == "__main__":
    unittest.main()
