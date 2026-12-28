"""A posting with no job in it: one with no text at all, or whose text a drafting run found holds no job, such as a careers
page's footer. Neither is tailored to, and a draft written for one is never ready to send."""
import json
import subprocess
import unittest
from unittest import mock

from support import CFG, LETTER_ROLE, RESUME, ClaudeRun  # Also sets up the throwaway workspace every path points into.

from pyrite import checks, claude_code, daily, deadline, drafts, pipeline, refresh, server, store, tracking

REASON = "The saved page is a careers page's footer: product names and policy links, with no title, duties or requirements."
LINE = f"- **No job in this posting:** {REASON}\n"
OLDER = "- **Check before applying:** **No actual posting.** It holds a menu and a logo, so look the opening up on the employer's site.\n"
TEXT = "Firmware in C for motor drives. You need five years of embedded work."
FOOTER = "Products. Sensors. Privacy. Terms."
CHANGED = "text has changed since this draft was written. Tailor this one first writes it again"


class TheLineInTheNotes(unittest.TestCase):
    def test_every_way_the_line_is_written_and_the_look_alikes_that_arent_it(self):
        said = {
            LINE: REASON,
            LINE.replace("- ", "* ", 1): REASON,
            LINE.replace("- ", "", 1): REASON,
            LINE.replace(":**", "**:"): REASON,
            LINE.replace(":**", ".**"): REASON,
            LINE.replace("No job in this", "NO JOB IN THIS"): REASON,
            f"- **Check before applying:** {LINE[2:]}": REASON,
            f"# Tamarack Sensing\n\n- **Link:** x\n{LINE}\n## The role\n": REASON,
            LINE.replace("\n", "\r\n"): REASON,
            f"- **No job in this posting:** {REASON[:20]}\n- **Deadline:** none\n": REASON[:20].strip(),
            OLDER: "It holds a menu and a logo, so look the opening up on the employer's site.",
            "- **No actual posting.** Only a slogan.\n": "Only a slogan.",
            "- **No job in this posting:**\n": "",
            "- **No job in this posting:** No title, duties or requirements.\n": "No title, duties or requirements.",
        }
        for text, reason in said.items():
            with self.subTest(text):
                self.assertEqual(deadline.no_job(text), reason)
        for text in ("", "Notes.\n", "- **Check before applying:** **No salary in this posting.** Ask.\n",
                     "- **Check before applying:** **Possibly closed.** The page showed no job in November.\n",
                     "- **No job in this posting names a team.** Ask which it is.\n",
                     "There's no job in this posting that needs travel.\n", "No actual posting.\n",
                     "- **No actual posting date.** It gives none.\n", "- **No actual posting:** so called.\n",
                     f"| **No job in this posting:** | {REASON} |\n", "- **No job in this posting:** None.\n",
                     "- **No job in this posting:** n/a\n", "- **No job in this posting:** Not applicable.\n"):
            with self.subTest(text):
                self.assertIsNone(deadline.no_job(text))


class NoPosting(ClaudeRun):
    def setUp(self):
        super().setUp()
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        self.set(company="Tamarack Sensing", title=LETTER_ROLE[1])

    def set(self, **columns):
        self.conn.execute(f"UPDATE jobs SET {', '.join(f'{name} = ?' for name in columns)} WHERE id = ?", (*columns.values(), self.job))
        self.conn.commit()

    def row(self):
        return store.get_job(self.conn, self.job)

    def notes(self, text):
        (self.folder / "notes.md").write_text(text, encoding="utf-8", newline="")

    def finish(self):
        return pipeline.finish_job(self.conn, CFG, self.job)

    def left(self):
        """Whether the job has a place in the run's line, or why not."""
        found = next(job for job in server.build_state(self.conn, CFG)["jobs"] if job["id"] == self.job)
        in_line = self.job in [job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]]
        self.assertEqual(bool(found["queue_place"]), in_line)
        return found["queue_skip"]


class Asking(NoPosting):
    def test_tailor_is_refused_without_text_and_says_the_way_out(self):
        for status in ("new", "shortlisted", "needs_fix", "passed"):
            for text in ("", " \n\t "):
                self.set(status=status, description=text, priority=0)
                with self.subTest(status, text=text), self.assertRaisesRegex(ValueError, "no text.*[Pp]aste"):
                    server.apply_action(self.conn, self.job, {"action": "tailor_next"}, CFG)
                self.assertEqual((self.row()["status"], self.row()["priority"]), (status, 0))
        self.set(status="new")
        done = server.bulk_action(self.conn, {"action": "tailor", "ids": [self.job]}, CFG)
        self.assertEqual(done["done"], [])
        self.assertEqual(done["skipped"], [{"id": self.job, "why": "it has no text to tailor to"}])
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        server.apply_action(self.conn, self.job, {"action": "tailor_next"}, CFG)
        self.assertEqual(self.row()["status"], "shortlisted")

    def test_text_kept_only_in_its_folder_counts(self):
        self.set(status="shortlisted", description="")
        self.assertEqual(self.left(), "text")
        (self.folder / "posting.md").write_text(f"# Tamarack Sensing: Lead\n\n- **Link:** x\n- **Saved:** 2026-11-08\n\n{TEXT}\n", encoding="utf-8")
        self.assertIsNone(self.left())
        self.assertTrue(self.finish()["ok"])

    def test_what_to_do_about_one_with_no_text_no_longer_says_to_tailor_it(self):
        self.assertNotIn("Tailor", pipeline.JUDGE_SAID["text"])
        self.assertIn("Paste", pipeline.JUDGE_SAID["text"])


class InLine(NoPosting):
    def test_one_with_no_text_has_no_place_even_when_you_picked_it(self):
        for priority in (0, 1):
            self.set(status="shortlisted", description="", priority=priority)
            with self.subTest(priority=priority):
                self.assertEqual(self.left(), "text")

    def test_no_run_pays_for_one_with_no_text(self):
        self.set(status="shortlisted", description="", priority=1)
        self.claude("never")
        daily.tailor_batch(self.conn, CFG, claude="claude")
        self.assertEqual(self.prompts, [])

    def test_one_blocked_for_its_notes_waits_for_new_text_or_for_you(self):
        self.notes(LINE)
        self.finish()
        self.assertEqual(self.left(), "posting")
        with self.subTest("asked for again"):
            server.apply_action(self.conn, self.job, {"action": "tailor_next"}, CFG)
            self.assertIsNone(self.left())
        self.finish()
        self.assertEqual(self.left(), "posting")
        with self.subTest("new text"):
            tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
            self.assertIsNone(self.left())

    def test_the_text_a_board_gave_can_be_changed_once_theres_no_job_in_it(self):
        with self.assertRaisesRegex(ValueError, "comes from the board"):
            tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        self.notes(LINE)
        self.finish()
        self.assertTrue(server.job_detail(self.conn, self.job, CFG)["text_editable"])
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)


class NeverReady(NoPosting):
    def blocked(self, report, *said):
        self.assertFalse(report["ok"])
        self.assertEqual(self.row()["status"], "needs_fix")
        error, = report["errors"]
        for words in said:
            self.assertIn(words, error)
        self.assertIn("Paste", error)
        self.build.assert_not_called()

    def test_a_draft_that_would_pass_isnt_ready_without_a_job_to_send_it_to(self):
        self.assertTrue(self.finish()["ok"])  # The draft itself passes.
        self.build.reset_mock()
        for name, text, notes, said in (("no text", "", "Notes.", "no text"), ("the line", "A footer.", LINE, REASON),
                                        ("an older note", "A footer.", OLDER, "a menu and a logo")):
            for status in ("shortlisted", "ready"):
                self.set(status=status, description=text)
                self.notes(notes)
                with self.subTest(name, status=status):
                    self.blocked(self.finish(), said)

    def test_a_ready_one_stops_being_ready_when_its_checked_again(self):
        for name, text, notes, said in (("no text", "", "Notes.", "no text"), ("the line", "A footer.", LINE, REASON),
                                        ("an older note", "A footer.", OLDER, "a menu and a logo")):
            self.set(status="needs_fix", description=TEXT)
            self.notes("Notes.")
            self.assertTrue(self.finish()["ok"])
            self.build.reset_mock()
            self.set(description=text)
            self.notes(notes)
            with self.subTest(name):
                self.blocked(pipeline.check_ready_again(self.conn, CFG, self.row()), said)

    def test_the_way_back_is_the_text_and_a_draft_written_from_it(self):
        self.set(description="")
        self.finish()
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        self.assertTrue(self.finish()["ok"])
        self.notes(LINE)
        self.finish()
        self.notes("Notes.")  # Written again, or the line taken out by hand.
        self.assertTrue(self.finish()["ok"])
        self.assertEqual(self.row()["status"], "ready")

    def test_one_blocked_for_having_no_text_stops_saying_so_once_it_has_some(self):
        self.set(description="")
        self.finish()
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        item, = [order for order in server.build_state(self.conn, CFG)["orders"] if order["job_id"] == self.job]
        detail = server.job_detail(self.conn, self.job, CFG)
        for said in (item["detail"], detail["check_result"]["errors"][0]):
            self.assertIn(CHANGED, said)
            self.assertNotIn("no text", said)
        self.assertEqual((detail["blocked_fix"], detail["can_refresh"]), (None, False))
        self.assertIsNone(self.left())

    def test_one_you_sent_is_left_alone(self):
        self.finish()
        self.set(status="applied", applied_at=store.now(), description="")
        self.assertIn("frozen", self.finish()["errors"][0])
        self.assertEqual(self.row()["status"], "applied")

    def test_to_do_and_the_panel_say_why_and_offer_no_rewrite(self):
        self.notes(LINE)
        self.finish()
        detail = server.job_detail(self.conn, self.job, CFG)
        self.assertIsNone(detail["blocked_fix"])
        self.assertFalse(detail["can_refresh"])
        item, = [order for order in server.build_state(self.conn, CFG)["orders"] if order["job_id"] == self.job]
        self.assertEqual(item["kind"], "Blocked")
        self.assertIn(REASON, item["detail"])
        self.assertNotIn("Refresh", item["detail"])
        self.assertIn("no job in", refresh.refusal(self.conn, self.row()))


class ItsTextChanged(NoPosting):
    """The notes' line is about the text it was written about. Paste the posting in and the way out is a draft written from
    it: not the one on file, which was written for a page with no job."""

    def setUp(self):
        super().setUp()
        self.set(description=FOOTER, status="shortlisted")
        self.notes(LINE)
        self.finish()
        self.paste(TEXT)

    def paste(self, text):
        tracking.edit(self.conn, self.job, {"description": text}, CFG)

    def item(self):
        return next(order for order in server.build_state(self.conn, CFG)["orders"] if order["job_id"] == self.job)

    def way_out(self):
        """What the job says to do now, the same on To do, in its panel and from each thing that refuses."""
        self.assertIsNone(self.left())  # It keeps its place in line.
        self.assertEqual(self.item()["kind"], "Blocked")
        self.assertIn(CHANGED, self.item()["detail"])
        detail = server.job_detail(self.conn, self.job, CFG)
        self.assertEqual((detail["blocked_fix"], detail["can_refresh"], detail["can_refresh_letter"]), (None, False, False))
        self.assertEqual(len(detail["check_result"]["errors"]), 1)
        self.assertIn(CHANGED, detail["check_result"]["errors"][0])
        self.assertTrue(detail["text_editable"])
        for which in refresh.KINDS:
            self.assertIn(CHANGED, refresh.refusal(self.conn, self.row(), which))
        self.assertEqual(self.row()["status"], "needs_fix")

    def test_every_page_says_tailor_it_first_and_offers_no_rewrite_of_the_old_draft(self):
        self.way_out()

    def test_check_again_cant_make_the_old_draft_ready_or_take_its_place_in_line(self):
        for _time in range(CFG["run"].get("fix_attempts", store.DEFAULT_FIX_ATTEMPTS) + 1):
            self.assertIn(CHANGED, self.finish()["errors"][0])
            self.way_out()  # And it's no try at the draft, or enough of them would.
        self.build.assert_not_called()

    def test_a_note_of_yours_beside_the_line_changes_nothing(self):
        self.notes(f"# Tamarack Sensing\n\n{LINE}- Ask Priya about the team.\n")
        self.finish()
        self.way_out()

    def test_a_new_title_isnt_a_new_text(self):
        self.paste(FOOTER)
        self.assertEqual(self.left(), "posting")
        self.set(title="Firmware Lead", company="Tamarack Sensing, Inc.")
        self.assertEqual(self.left(), "posting")

    def test_the_old_text_back_is_no_job_again(self):
        self.finish()
        self.paste(FOOTER)
        self.assertEqual(self.left(), "posting")
        self.assertIn(REASON, self.item()["detail"])
        self.assertIn(REASON, self.finish()["errors"][0])

    def test_text_that_was_taken_out_first_changes_nothing(self):
        self.set(description="")
        (self.folder / "posting.md").unlink()
        self.assertIn("no text", self.finish()["errors"][0])
        self.paste(TEXT)
        self.way_out()
        self.finish()
        self.way_out()

    def test_tailor_it_first_writes_from_the_new_text(self):
        server.apply_action(self.conn, self.job, {"action": "tailor_next"}, CFG)
        asked = []

        def writes(cmd, input=None, **kw):
            asked.append(input)
            self.notes("The role: motor drives.")
            return subprocess.CompletedProcess(cmd, 0, stdout="Led with motor control.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=writes):
            daily.tailor_batch(self.conn, CFG, claude="claude")
        self.assertIn(TEXT, asked[0])
        self.assertNotIn(FOOTER, asked[0])
        self.assertEqual(self.row()["status"], "ready")

    def test_a_run_that_finds_no_job_in_the_new_text_either_says_so_and_stops(self):
        # Even in the very words of the last one, which it may well leave as they were.
        with mock.patch.object(claude_code, "run_process", side_effect=lambda cmd, input=None, **kw: subprocess.CompletedProcess(cmd, 0, stdout="No job.", stderr="")) as asked:
            daily.tailor_batch(self.conn, CFG, claude="claude")
            self.assertEqual(asked.call_count, 1)
            self.assertEqual(self.left(), "posting")
            self.assertIn(REASON, self.item()["detail"])
            daily.tailor_batch(self.conn, CFG, claude="claude")
            self.assertEqual(asked.call_count, 1)

    def test_your_own_edit_of_the_draft_can_make_it_ready(self):
        """Written for a page with no job, but the edit is yours, made with the posting's text in front of you (#944)."""
        self.notes(f"# Tamarack Sensing\r\n\r\n{LINE}- Ask Priya about the team.\r\n")
        with mock.patch.object(drafts, "refusal", return_value=None):
            report = drafts.save(self.conn, CFG, self.job, {"resume": RESUME + "\n"})
        self.assertEqual((report["ok"], report["errors"]), (True, []))
        self.assertEqual(self.row()["status"], "ready")
        self.assertEqual((self.folder / "notes.md").read_text(encoding="utf-8"), "# Tamarack Sensing\n\n- Ask Priya about the team.\n")
        self.assertTrue(self.finish()["ok"])  # And it stays so when it's checked again.

    def test_an_edit_saved_before_the_text_was_pasted_in_counts_once_you_save_it_again(self):
        self.paste(FOOTER)
        with mock.patch.object(drafts, "refusal", return_value=None):
            self.assertIn(REASON, drafts.save(self.conn, CFG, self.job, {"resume": RESUME + "\n"})["errors"][0])
            self.assertIn(REASON, (self.folder / "notes.md").read_text(encoding="utf-8"))
            self.paste(TEXT)
            self.assertTrue(drafts.save(self.conn, CFG, self.job, {"resume": RESUME + "\n"})["ok"])

    def test_saving_the_old_draft_as_it_was_doesnt(self):
        with mock.patch.object(drafts, "refusal", return_value=None):
            self.assertIn(CHANGED, drafts.save(self.conn, CFG, self.job, {"resume": RESUME})["errors"][0])
        self.way_out()

    def test_a_new_line_written_by_hand_is_about_the_new_text(self):
        self.notes("- **No job in this posting:** It's a news item about a plant.\n")
        self.assertIn("news item", self.finish()["errors"][0])
        self.assertEqual(self.left(), "posting")

    def test_a_sent_jobs_copy_of_the_posting_stays_as_it_was(self):
        self.set(source_key="manual")
        for sent, kept in ((store.now(), TEXT), (None, "Another text entirely.")):
            self.set(applied_at=sent, status="applied" if sent else "needs_fix")
            self.paste("Another text entirely.")
            with self.subTest(sent=bool(sent)):
                self.assertEqual(checks.saved_posting(self.folder), kept)
            self.set(description="An older text.")


class ARewriteFindsNoJob(NoPosting):
    """A ready draft whose posting is found to hold no job stops being ready, whichever run finds it."""

    def setUp(self):
        super().setUp()
        self.notes("Notes.")
        (self.folder / "cover-letter.md").write_text((self.root / "profile/cover-letter.md").read_text(encoding="utf-8"), encoding="utf-8")
        self.set(description=FOOTER, status="shortlisted")
        self.assertTrue(self.finish()["ok"])
        self.asked = 0

    def rewrite(self, which, line=LINE, meanwhile=lambda: None):
        names = ("resume.md", "cover-letter.md", "notes.md") if which == refresh.AGAIN_KIND else (refresh.KINDS[which].required, "notes.md")
        texts = {name: line if name == "notes.md" else (self.folder / name).read_text(encoding="utf-8").replace("212", "212 ") for name in names}
        answer = "\n".join(f'<document name="{name}">\n{text}</document>' for name, text in texts.items()) + "\nThere's no job here."

        def fake(cmd, input=None, **kw):
            self.asked += 1
            meanwhile()
            return subprocess.CompletedProcess(cmd, 0, stdout=answer, stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=fake):
            refresh.begin(self.conn, self.job, which)
            self.assertFalse(refresh.run(self.conn, CFG, self.job, claude="claude"))
        return refresh.states(self.conn)[self.job]["detail"]

    def test_the_draft_goes_back_but_isnt_ready(self):
        for which in refresh.KINDS:
            for notes in ("Notes.\n", "\ufeff# Tamarack Sensing\r\n\r\n- **Link:** x\r\n", None):
                (self.folder / "notes.md").unlink() if notes is None else (self.folder / "notes.md").write_bytes(notes.encode())
                self.set(status="needs_fix")
                self.assertTrue(self.finish()["ok"])
                before, self.asked = (self.folder / "resume.md").read_bytes(), 0
                with self.subTest(which, notes=notes):
                    said = self.rewrite(which)
                    self.assertEqual(self.asked, 1)
                    self.assertEqual(self.row()["status"], "needs_fix")
                    self.assertIn("The earlier draft is still in place. ", said)
                    self.assertIn(" It isn't ready any more.\n", said)
                    self.assertEqual(said.count(REASON), 1)
                    self.assertEqual((self.folder / "resume.md").read_bytes(), before)
                    now = (self.folder / "notes.md").read_text(encoding="utf-8")
                    self.assertIn((notes or "").lstrip("\ufeff").replace("\r\n", "\n").strip(), now)
                    self.assertEqual(now.count("No job in this posting"), 1)
                    self.assertEqual(self.left(), "posting")
                    item, = [order for order in server.build_state(self.conn, CFG)["orders"] if order["job_id"] == self.job]
                    self.assertEqual(item["kind"], "Blocked")
                    self.assertIn(REASON, item["detail"])
                    self.assertFalse(self.finish()["ok"])  # Nor does Check again bring it back.
                    self.assertIn("no job in", refresh.refusal(self.conn, self.row()))

    def test_a_blocked_one_says_theres_no_job_too(self):
        (self.folder / "resume.md").write_text(RESUME.replace("212 automated", "913 automated"), encoding="utf-8")
        self.assertFalse(self.finish()["ok"])
        said = self.rewrite(refresh.AGAIN_KIND)
        self.assertNotIn("ready any more", said)
        self.assertEqual(self.left(), "posting")

    def test_text_pasted_while_it_was_written_isnt_said_to_hold_no_job(self):
        for which in refresh.KINDS:
            (self.folder / "notes.md").write_text("Notes.", encoding="utf-8")
            self.set(status="needs_fix", source_key="manual", description=FOOTER, check_result=None)
            self.assertTrue(self.finish()["ok"])
            with self.subTest(which):
                said = self.rewrite(which, meanwhile=lambda: tracking.edit(self.conn, self.job, {"description": TEXT}, CFG))
                self.assertIn(CHANGED, said)
                self.assertNotIn(REASON, said)
                self.assertIsNone(self.left())  # In line, to be written again.
                self.assertIn(CHANGED, json.loads(self.row()["check_result"])["errors"][0])

    def test_new_text_then_opens_the_way_out(self):
        self.rewrite(refresh.AGAIN_KIND)
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        self.assertIsNone(self.left())
        self.assertIn(CHANGED, self.finish()["errors"][0])


class WhatARunDoes(NoPosting):
    def setUp(self):
        super().setUp()
        self.set(status="shortlisted", description="Products. Sensors. Privacy. Terms.")
        for name in ("resume.md", "notes.md"):
            (self.folder / name).unlink()
        self.asked = []

        def writes(cmd, input=None, **kw):
            self.asked.append(input)
            self.notes(LINE)
            return subprocess.CompletedProcess(cmd, 0, stdout="There's no job here.", stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=writes)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_one_call_finds_theres_no_job_and_the_report_calls_nothing_ready(self):
        said = daily.tailor_batch(self.conn, CFG, claude="claude")
        self.assertEqual(len(self.asked), 1)  # No second try, which couldn't find one either.
        self.assertIn("No job in this posting", self.asked[0].split("## The files")[0])
        self.assertEqual(self.row()["status"], "needs_fix")
        self.assertNotIn("1 ready", said)
        self.assertEqual(json.loads(self.row()["check_result"])["no_posting"], "posting")
        daily.tailor_batch(self.conn, CFG, claude="claude")
        self.assertEqual(len(self.asked), 1)  # Nor the next morning.

    def test_text_pasted_while_it_wrote_isnt_said_to_hold_no_job(self):
        self.set(source_key="manual")

        def writes(cmd, input=None, **kw):
            tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
            self.notes(LINE)
            return subprocess.CompletedProcess(cmd, 0, stdout="There's no job here.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=writes):
            daily.tailor_batch(self.conn, CFG, claude="claude")
        self.assertEqual(self.row()["status"], "needs_fix")
        self.assertIn(CHANGED, json.loads(self.row()["check_result"])["errors"][0])
        self.assertIsNone(self.left())

    def test_draft_again_hands_back_every_file_so_isnt_told_to_leave_some_out(self):
        row = self.row()
        for text, told in ((daily.tailor_prompt(row, self.rel, CFG), True), (refresh.prompt(row, self.rel, which=refresh.AGAIN_KIND, cfg=CFG), False)):
            self.assertIn("**No job in this posting:**", text)
            self.assertEqual("write no other file" in text, told)

    def test_no_rewrite_can_fix_it(self):
        self.notes(LINE)
        self.assertTrue(checks.unfixable(self.finish()))


if __name__ == "__main__":
    unittest.main()
