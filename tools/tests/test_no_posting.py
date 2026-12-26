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
        (self.folder / "notes.md").write_text(text, encoding="utf-8")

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
        tracking.edit(self.conn, self.job, {"description": TEXT}, CFG)
        self.assertIsNone(refresh.refusal(self.conn, self.row()))
        self.assertTrue(server.job_detail(self.conn, self.job, CFG)["can_refresh"])
        self.assertIsNotNone(drafts.blocked_fix(store.job_dict(self.row())))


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
