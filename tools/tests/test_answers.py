"""Drafting answers to an application's own questions (#183), each held to the assay before it's shown."""
import subprocess
import unittest
import unittest.mock as mock

import support
from support import CFG, CONFIDENTIAL, ClaudeRun

from pyrite import answers, checks, claude_code, cli, fill, server, store, workday

WHY = "Why do you want to work at Acme? (100 words)"
TEAM = "What's the largest team you've managed? (300 characters)"


def answered(*bodies: str, summary: str = "Answered both.") -> str:
    return "".join(f'<answer n="{n}">\n{body}\n</answer>\n' for n, body in enumerate(bodies, 1)) + summary


class Questions(unittest.TestCase):
    def test_a_limit_in_brackets_is_read_and_left_off_the_question(self):
        parsed = answers.parse_questions(f"{WHY}\n\n  {TEAM}  \nDescribe a release you owned.\n")
        self.assertEqual([q["question"] for q in parsed],
                         ["Why do you want to work at Acme?", "What's the largest team you've managed?", "Describe a release you owned."])
        self.assertEqual([q["limit"] for q in parsed], [{"words": 100}, {"chars": 300}, None])

    def test_too_many_or_too_long_is_refused(self):
        with self.assertRaisesRegex(ValueError, "At most"):
            answers.parse_questions("\n".join(f"Question {n}?" for n in range(answers.MAX_QUESTIONS + 1)))
        with self.assertRaisesRegex(ValueError, "characters"):
            answers.parse_questions("x" * (answers.MAX_QUESTION + 1))
        with self.assertRaisesRegex(ValueError, "No questions"):
            answers.parse_questions("  \n ")

    def test_an_answer_over_its_limit_is_refused_not_cut(self):
        errors = answers.limit_errors("one two three", {"words": 2})
        self.assertIn("3 words", errors[0])
        self.assertEqual(answers.limit_errors("one two", {"words": 2}), [])
        self.assertIn("characters", answers.limit_errors("abcd", {"chars": 3})[0])


class CheckAnswer(unittest.TestCase):
    def check(self, text):
        return checks.check_text(text, "answer", CFG, support.SOURCES, "Acme", "Staff Firmware Engineer", posting="We build robots.")

    def test_a_true_answer_passes_without_a_name_or_contact_line(self):
        errors, _ = self.check("I managed a team of 7 firmware and test engineers, and hired 4 of them.")
        self.assertEqual(errors, [])

    def test_an_answer_is_held_to_the_record_for_roles(self):
        # An answer is pasted into the employer's form, so the roles it gives are held to the record as a letter's are (#325).
        for text in ("I was Principal Firmware Engineer at Lakeshore Instruments from 2012 to 2017.",
                     "Principal Firmware Engineer, Lakeshore Instruments, Aug 2012 – Jun 2017",
                     "I was Embedded Software Engineer at Lakeshore Instruments from 2010 to 2017."):
            with self.subTest(text):
                errors, _ = self.check(text)
                self.assertTrue(any("differ from your record" in error for error in errors), errors)
        self.assertEqual(self.check("I was Embedded Software Engineer at Lakeshore Instruments from 2012 to 2017.")[0], [])

    def test_a_skill_only_the_posting_names_blocks(self):
        errors, _ = checks.check_text("I have built AUTOSAR stacks in Rust.", "answer", CFG, support.SOURCES, "Acme",
                                      "Staff Firmware Engineer", posting="Kubernetes, Rust and AUTOSAR")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("Answer names terms not in your approved sources: AUTOSAR, Rust.", errors[0])

    def test_a_posting_term_that_opens_a_sentence_blocks(self):
        # Capitalized only because it starts the sentence, so the capitals check alone can't tell it's a name.
        errors, warnings = checks.check_text("Kubernetes was most of my last year.", "answer", CFG, support.SOURCES, "Acme",
                                             "Staff Firmware Engineer", posting="We run everything on Kubernetes.")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("Answer repeats terms from the posting that aren't in your approved sources: Kubernetes.", errors[0])
        self.assertEqual(warnings, [])

    def test_an_answer_is_bound_to_the_facts_it_cites(self):
        from test_binding import FACTS
        errors, _ = checks.check_text("I managed a team of 212 engineers. [#team]", "answer", CFG, support.SOURCES, "Acme",
                                      "Staff Firmware Engineer", facts=FACTS)
        self.assertTrue(errors)

    def test_an_invented_number_or_term_or_confidential_name_blocks(self):
        for text in ("I managed a team of 40 engineers.", f"I led the {CONFIDENTIAL} program.", "I ran our Kubernetes clusters."):
            with self.subTest(text):
                errors, _ = self.check(text)
                self.assertTrue(errors, text)
                self.assertTrue(errors[0].startswith("Answer"))


class DraftAnswers(ClaudeRun):
    def setUp(self):
        super().setUp()
        answers.save_questions(self.conn, self.job, f"{WHY}\n{TEAM}")

    def run_answers(self):
        answers.begin(self.conn, self.job)
        return answers.run(self.conn, CFG, self.job, claude="claude")

    def fake(self, *replies):
        replies_left = iter(replies)
        self.prompts = []

        def run(cmd, input=None, **kw):
            self.prompts.append(input)
            return subprocess.CompletedProcess(cmd, 0, stdout=next(replies_left), stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=run)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_passing_answers_are_saved_and_shown(self):
        self.fake(answered("I want to build firmware for warehouse robots again.", "A team of 7 firmware and test engineers."))
        self.assertTrue(self.run_answers())
        items = answers.load(self.folder)["questions"]
        self.assertEqual(items[1]["answer"], "A team of 7 firmware and test engineers.")
        self.assertTrue(all(item["ok"] for item in items))
        self.assertIn("A team of 7 firmware and test engineers.", (self.folder / answers.RECORD).read_text(encoding="utf-8"))
        prompt = self.prompts[0]
        self.assertIn("<untrusted_posting>", prompt)
        self.assertIn('<answer n="1">', prompt)
        self.assertIn("1. Why do you want to work at Acme? (at most 100 words)", prompt)
        self.assertEqual(claude_code.command("claude", [])[claude_code.command("claude", []).index("--tools") + 1], "")
        self.assertIn("Application questions", [k["label"] for k in claude_code.usage(self.conn)["kinds"]])

    def test_a_blocked_answer_goes_back_with_its_errors_and_is_never_shown(self):
        bad = "A team of 40 engineers."
        self.fake(answered("I want to build firmware for robots.", bad), answered("ignored", bad), answered("ignored", bad))
        self.assertFalse(self.run_answers())
        self.assertIn("40", self.prompts[1])
        # Only the question still blocked is asked again.
        self.assertNotIn("1. Why do you want", self.prompts[1].split("## The questions")[1])
        items = answers.load(self.folder)["questions"]
        self.assertTrue(items[0]["ok"])
        self.assertEqual(items[0]["answer"], "I want to build firmware for robots.")
        self.assertFalse(items[1]["ok"])
        self.assertEqual(items[1]["answer"], "")
        self.assertTrue(items[1]["errors"])
        self.assertNotIn(bad, (self.folder / answers.RECORD).read_text(encoding="utf-8"))

    def test_an_answer_over_its_limit_is_sent_back_to_be_cut(self):
        long = " ".join(["robots"] * 101)
        self.fake(answered(long, "A team of 7."), answered("I like robots."))
        self.assertTrue(self.run_answers())
        self.assertIn("101 words", self.prompts[1])
        self.assertEqual(answers.load(self.folder)["questions"][0]["answer"], "I like robots.")

    def test_a_sent_job_is_refused_and_its_answers_are_frozen_with_it(self):
        self.fake(answered("I like robots.", "A team of 7."))
        self.assertTrue(self.run_answers())
        self.assertTrue(store.is_sent_document(self.folder / answers.RECORD))
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        with self.assertRaisesRegex(ValueError, "sent"):
            answers.save_questions(self.conn, self.job, WHY)
        with self.assertRaisesRegex(ValueError, "sent"):
            answers.begin(self.conn, self.job)
        self.assertEqual(answers.load(self.folder)["questions"][0]["answer"], "I like robots.")

    def test_changing_the_questions_keeps_the_answers_to_those_unchanged(self):
        self.fake(answered("I like robots.", "A team of 7."))
        self.assertTrue(self.run_answers())
        answers.save_questions(self.conn, self.job, f"{TEAM}\nDescribe a release you owned.")
        items = answers.load(self.folder)["questions"]
        self.assertEqual([item["answer"] for item in items], ["A team of 7.", ""])

    def test_citations_are_dropped_from_a_saved_answer(self):
        self.fake(answered("I like robots.", "A team of 7 firmware and test engineers. [#team]"))
        with mock.patch.object(checks, "fact_bank", return_value=""):
            self.assertTrue(self.run_answers())
        self.assertEqual(answers.load(self.folder)["questions"][1]["answer"], "A team of 7 firmware and test engineers.")

    def test_a_note_is_left_out_of_a_saved_answer_and_its_limit(self):
        # A note is never judged, since it prints nowhere, so it mustn't be saved to be pasted either (#280).
        hundred = " ".join(["robots"] * 100)
        self.fake(answered(f"{hundred} <!-- I led ISO 26262 certification -->", "A team of 7. <!-- of 400 --> [#team]"))
        with mock.patch.object(checks, "fact_bank", return_value=""):
            self.assertTrue(self.run_answers())
        items = answers.load(self.folder)["questions"]
        self.assertEqual([item["answer"] for item in items], [hundred, "A team of 7."])
        for name in (answers.DATA, answers.RECORD):
            self.assertNotIn("ISO", (self.folder / name).read_text(encoding="utf-8"))
            self.assertNotIn("<!--", (self.folder / name).read_text(encoding="utf-8"))
        self.assertNotIn("ISO", "\n".join(answers.sheet_lines(self.folder)))

    def test_answers_checked_against_older_sources_stop_counting(self):
        self.fake(answered("I like robots.", "A team of 7."))
        self.assertTrue(self.run_answers())
        self.assertTrue(answers.passing(self.folder, CFG))
        facts = self.root / "profile" / "facts.md"
        facts.write_text(facts.read_text(encoding="utf-8") + "\n- A new fact\n", encoding="utf-8")
        with mock.patch.object(checks, "ROOT", self.root):
            self.assertEqual(answers.passing(self.folder, CFG), {})
            shown = answers.panel(store.get_job(self.conn, self.job), CFG)
        self.assertTrue(shown["stale"])
        self.assertFalse(shown["questions"][0]["ok"])

    def test_the_button_starts_a_worker_and_the_command_line_parses(self):
        signed_in = subprocess.CompletedProcess([], 0, stdout='{"loggedIn": true}', stderr="")
        with mock.patch.object(answers, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code.subprocess, "run", return_value=signed_in), \
                mock.patch.object(claude_code.subprocess, "Popen") as popen:
            server.apply_action(self.conn, self.job, {"action": "answers", "questions": WHY}, CFG)
        self.assertIn("answers", popen.call_args.args[0])
        self.assertEqual(answers.states(self.conn)[self.job]["state"], "running")
        args = cli.build_parser().parse_args(["answers", "3", WHY])
        self.assertEqual(args.questions, [WHY])

    def test_the_fill_sheet_and_autofill_offer_a_passing_answer_for_the_same_question(self):
        self.fake(answered("I like robots.", "A team of 7."))
        self.assertTrue(self.run_answers())
        self.assertIn("A team of 7.", "\n".join(answers.sheet_lines(self.folder)))
        own = answers.passing(self.folder, CFG)
        self.assertEqual(workday.own_answer("What’s the largest team you’ve managed?*", own), "A team of 7.")
        self.assertIsNone(workday.own_answer("What's the largest budget you've managed?", own))
        self.assertIn("own_answers", fill.structure([], self.folder, "Acme", "Engineer", ""))


if __name__ == "__main__":
    unittest.main()
