"""Drafting answers to an application's own questions (#183), each held to the assay before it's shown."""
import contextlib
import io
import json
import re
import subprocess
import threading
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path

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


# #863: a question whose answer is a legal statement about the candidate, or a protected detail, which only they can give.
LEGAL = (
    "Are you legally authorized to work in the United States?",
    "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B)?",
    "Do you have the right to work in the UK?",
    "What is your current visa status?",
    "Are you a U.S. citizen or permanent resident?",
    "Do you hold an active security clearance, and at what level?",
    "Are you able to obtain a Secret clearance?",
    "Are you subject to a non-compete, non-solicitation or confidentiality agreement?",
    "Are you bound by any agreement with a current or former employer that would limit your work here?",
    "Do you have any contractual obligations that would prevent you from working for us?",
    "Have you ever been convicted of a crime?",
    "Have you ever pleaded guilty or no contest to a felony or misdemeanor?",
    "Do you have a disability, or have you had one in the past?",
    "Are you a protected veteran?",
    "Can you perform the essential functions of this job with or without reasonable accommodation?",
    "What is your race or ethnicity?",
    "How do you identify your gender?",
    "Are you at least 18 years of age?",
    "What is your date of birth?",
    "Do you currently have, or have you held, a clearance?", "Are you on parole or probation?", "Do you identify as transgender?",
    "Have you ever served in the U.S. Armed Forces?", "Are you currently on OPT or CPT?", "Do you have work rights in Australia?",
    "Will you need any accommodation for the interview?", "Of which countries are you a citizen?", "Are you married?",
    # As a form's label, in capitals, or with another hyphen.
    "Veteran status", "Gender identity (optional)", "Race/Ethnicity", "Work authorization:", "Security clearance level",
    "HAVE YOU SIGNED A NON\u2011COMPETE AGREEMENT?", "Non compete agreements?", "Do you require visa sponsorship, and why do you want this job?",
    # The same asked in fewer words, or the other way round.
    "Sponsorship required?", "Is sponsorship needed?", "Sponsorship", "Will you need us to sponsor you?", "Would we need to sponsor you?",
    "Do you need to be sponsored?", "Will you require us to commence an immigration case?", "Is your ability to work in the US tied to your employer?",
    "Are you a U.S. veteran?", "Do you require a sponsor?", "Are you authorized for work in the US?",
    "Are you authorized to live and work in Canada?", "Are you work-authorized in the United States?",
    "Can you work in the US without sponsorship?", "Can you work in the United States?",
    "Are you able to work for us without needing employer sponsorship?",
    "Are you subject to any post-employment restrictions?", "Do you have any post\u2011employment obligations?",
    "Are you subject to any restrictions from a past job?", "Are you on garden leave?",
    "Marital status", "Sexual orientation", "Please select your sexual orientation (optional)", "Hispanic or Latino", "Racial/ethnic group",
    "Disabled?", "Military status", "Do you have any children?", "Are you a national of an embargoed country?",
    # What you'd consent or swear to, or be bound by.
    "Do you consent to a background check and drug screen?", "Are you willing to undergo a pre-employment drug test?",
    "Can you pass a background check?", "I certify that the above is true and complete.", "Do you attest that the information is correct?",
    "Is everything here true to the best of your knowledge?", "Have you ever been fired or asked to resign?",
    "Were you terminated from any job?", "Are you related to anyone who works here?", "Do you have any relatives employed by us?",
    "Do you have a conflict of interest to disclose?", "Conflicts of interest", "Have you ever been debarred from federal contracts?",
    "Have you ever filed for bankruptcy?", "Has your professional license ever been suspended or revoked?",
    "Are you a current or former government employee?",
    # The same kinds, a row each, in the wordings forms use (#896). A new one is a line here and in the table.
    "Are you willing to take a drug test?", "Employment is contingent on a background check. Do you agree?",
    "Are you comfortable with a pre-employment background screening?", "Background check consent", "Drug screen consent",
    "Do you authorize us to obtain a consumer report?", "Do you authorize Brightwater Motion to contact your former employers?",
    "I certify that the above is true", "By signing below you certify that everything here is true.", "I agree to the terms above",
    "Please confirm that the information in this application is true and complete.", "Certification of truth",
    "I understand that false statements are grounds for dismissal.",
    "Have you been let go from a position?", "Have you ever resigned in lieu of termination?", "Did you ever quit a job to avoid being fired?",
    "Has an employer ever asked you to resign?", "Have you ever been asked to leave a job?",
    "Are you related to an employee of Brightwater Motion?", "Does anyone in your family work for Brightwater Motion?",
    "Do any of your relatives work here?", "Is your spouse employed by Brightwater Motion?", "Are any of your family members current employees?",
    "Please disclose any potential conflicts of interest.", "Describe any actual or potential conflicts of interest you may have.",
    "Do you have any outside business interests that could conflict with this role?", "Do you have a financial interest in a competitor?",
    "Are you debarred, suspended or excluded from federal contracting?", "Are you currently suspended or debarred by any government agency?",
    "Have you or your company been subject to debarment?", "Are you on any federal exclusion list?", "Debarment status",
    "Have you ever been through bankruptcy?", "Are you currently in bankruptcy?", "Bankruptcy history",
    "Employment eligibility", "Please verify your employment eligibility.", "Do you have work authorization?",
)
# Questions that share those words and ask about the work, which Claude still drafts.
DRAFTED = (
    "Describe an access control system you built.",
    "How have you handled authentication and authorization in an API?",
    "Tell us about a time you needed an executive sponsor for a project.",
    "Describe a sponsorship program you managed.",
    "How do you make software usable by people with disabilities?",
    "What race conditions have you debugged?",
    "Tell us about a strong technical conviction you changed.",
    "How do you design API contracts that prevent breaking changes?",
    "Have you written service level agreements with a customer?",
    "How do you hold a clearance of 5 microns between moving parts?",
    "Describe a security clearance tracking system you built.",
    "Have you integrated Visa payments?",
    "How have you used data to find financial crime?",
    "Describe a product you built for veterans.",
    "Have you led citizen developer programs?",
    "How have you reduced gender bias in a model?",
    "Have you led a team for at least 18 months?",
    "Are you able to work on site three days a week?",
    "What is your experience with medical devices?",
    "How do you identify a race between two threads?",
    "Describe an agreement you reached with a difficult customer.",
    "Tell us about a time you worked under a tight contract deadline.",
    "How have you worked with defense customers?",
    "Why do you want to work here?",
    "Are you comfortable working in a team?",
    "Describe your experience with authorization systems.",
    "What sponsorship deals have you closed for an event?",
    "How do you track sponsorship needed for a program?",
    "Are you under any time restrictions this month?",
    "Who has sponsored you for a promotion, and what did you learn?",
    "How did you run a conference without corporate sponsorship?",
    "Can you work in the US Eastern time zone?",
    "Can you work in the office three days a week?",
    "Which parts have you authorized for work orders?",
    "How have you worked within hardware restrictions?",
    "Have you shipped products subject to export restrictions?",
    "How did you model marital status in an insurance system?",
    "What have you built for children?",
    "Have you built a background check integration?",
    "Describe a drug screening assay you developed.",
    "How do you certify that a design meets code?",
    "How do you keep records true and complete?",
    "Have you ever fired someone?",
    "Tell us about a project that was terminated early.",
    "Have you handled a complaint related to an employee?",
    "How do you handle a conflict of interest on a vendor choice?",
    "Have you built tools for firms in bankruptcy?",
    "What professional licenses do you hold?",
    "Have you sold to a government agency?",
    "What national programs have you worked on?",
    "How do you get consent from users before you store their data?",
    # And those that share the words of the rows above (#896).
    "Describe a system you built that checks employment eligibility.",
    "Describe a system you've designed that verifies work authorization for new hires.",
    "Tell us about a product you built for employment eligibility verification.",
    "Have you built a background check system?", "How would you take a drug test kit to market?",
    "How do you authorize users to share a file?", "Have you built software that lets users certify their answers are true?",
    "How do you make sure a report is true and complete?", "What declaration files have you written in TypeScript?",
    "How did you handle a process that was terminated unexpectedly?", "Have you ever had to let someone go?",
    "Were you asked to leave a design unfinished, and what did you do?",
    "Are you comfortable with work related to motor control?", "Has your family of products worked on more than one platform?",
    "How do you work with employees who have families?",
    "Describe any conflicts of interest you have resolved between teams.", "How would you detect conflicts of interest in a dataset?",
    "How do you deal with a conflict between business priorities and quality?",
    "What experience do you have with debarment screening?", "Have you built tools for suspension and debarment checks?",
    "Have you filed bankruptcy petitions for clients?", "Describe your experience with bankruptcy law software.",
)


class LegalQuestions(unittest.TestCase):
    """Decided by plain code from the question alone, whatever the facts say or Claude hands back (#863)."""

    def test_each_is_left_and_each_look_alike_is_drafted(self):
        for questions, want in ((LEGAL, True), (DRAFTED, False)):
            for question in questions:
                with self.subTest(question):
                    self.assertEqual(answers.legal([question]), [want])

    def test_one_that_follows_on_from_a_legal_one_is_left_with_it(self):
        asked = ["Have you ever been convicted of a crime?", "If yes, please explain.", "If so, when?", "Why us?", "If yes, say more."]
        self.assertEqual(answers.legal(asked), [True, True, True, False, False])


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

    def test_a_blocked_answer_is_shown_and_sent_back_with_the_sentence_that_blocks(self):
        # The answer itself isn't kept, so without its sentence neither you nor the next try could tell what to mend (#744).
        bad = "I want to join Acme. I have run Acme's robots for years. I managed 7 engineers."
        self.fake(answered(bad, "A team of 40 engineers. I like robots."), answered(bad, "A team of 7."), answered(bad, ""))
        self.assertFalse(self.run_answers())
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual([error for error in shown[0]["errors"] if error.startswith("Blocked")],
                         ['Blocked sentence: "I have run Acme\'s robots for years."'])
        self.assertEqual(shown[0]["answer"], "")
        self.assertIn("I have run Acme's robots for years.", self.prompts[1])
        self.assertIn("'A team of 40 engineers.'", self.prompts[1])
        self.assertNotIn("Blocked sentence: 'I like robots.'", self.prompts[1])
        self.assertNotIn("I have run Acme", (self.folder / answers.RECORD).read_text(encoding="utf-8"))

    def test_a_question_whose_honest_answer_is_a_no_is_left_to_you(self):
        # A plain "I have not used X" blocks, so a run that obeyed the prompt once failed all three tries (#744).
        self.fake(answered("I like robots.", answers.LEAVE))
        self.assertIn(answers.LEAVE, answers.prompt(store.get_job(self.conn, self.job), "x", [(1, {"question": WHY})], {}, CFG))
        self.assertTrue(self.run_answers())
        self.assertEqual(len(self.prompts), 1)
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual((shown[1]["ok"], shown[1]["answer"], shown[1]["errors"], shown[1]["left"]),
                         (False, "", [], answers.LEFT_TO_YOU))
        self.assertEqual(shown[0]["left"], "")
        state = answers.states(self.conn)[self.job]
        self.assertEqual(state["state"], "done")
        self.assertIn("1 left for you to write", state["detail"])
        self.assertIn("*Left for you to write.*", (self.folder / answers.RECORD).read_text(encoding="utf-8"))
        self.assertNotIn(answers.LEAVE, "\n".join(answers.sheet_lines(self.folder)))
        self.assertEqual(list(answers.passing(self.folder, CFG)), ["Why do you want to work at Acme?"])

    def test_a_yes_that_claims_a_name_goes_back_with_what_to_do_and_is_never_shown(self):
        # The question is what names it, so the answer alone gave nothing to check (#925).
        self.conn.execute("UPDATE jobs SET description = 'Our data team runs Quillmesh.' WHERE id = ?", (self.job,))
        self.conn.commit()
        answers.save_questions(self.conn, self.job, "Have you used Quillmesh?\nAre you willing to travel to Springfield?")
        self.fake(answered("Yes, for years.", "Yes, I am."), answered(answers.LEAVE))
        self.assertTrue(self.run_answers())
        self.assertIn("says yes to a question about Quillmesh", self.prompts[1])
        self.assertIn("Blocked sentence: 'Yes, for years.'", self.prompts[1])
        self.assertIn(f"or leave one by writing only {answers.LEAVE}", self.prompts[1])
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual((shown[0]["answer"], shown[0]["left"]), ("", answers.LEFT_TO_YOU))
        self.assertEqual(shown[1]["answer"], "Yes, I am.")
        self.assertIn("names Springfield", shown[1]["warnings"][0])

    def test_a_false_yes_an_older_checker_passed_is_no_longer_offered(self):
        self.saved(("Have you used Quillmesh?", "Yes, for years."))
        data = answers.load(self.folder)
        data["checked_sources"][checks.CHECKER_KEY] = f"{checks.ASSAY_VERSION} + pyrite 20"
        answers._write(self.folder, data, store.get_job(self.conn, self.job))
        self.assertEqual(answers.passing(self.folder, CFG), {})
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"][0]
        self.assertEqual((shown["ok"], shown["answer"]), (False, ""))
        self.assertIn("the assay changed", shown["errors"][0])
        answers.save_questions(self.conn, self.job, "Have you used Quillmesh?")  # As Draft answers does, so it's asked again.
        self.assertFalse(answers.load(self.folder)["questions"][0]["ok"])

    # The marker, however Claude writes it, and lines that hold its words and more, which would go on a form.
    LEFT = (answers.LEAVE, f"**{answers.LEAVE}**", f"`{answers.LEAVE}`.", "Leave to the candidate", "Leave to the Candidate.",
            "leave to the candidate", '"Leave to the candidate."', "_Leave to the\ncandidate_", "- LEAVE TO THE CANDIDATE", "LEAVE_TO_THE_CANDIDATE",
            "[LEAVE  TO THE CANDIDATE]", "# Leave to the candidate\n", "“Leave to the candidate”", "LEAVE TO THE CANDIDATE…", "LEAVE TO <!-- a note -->THE CANDIDATE")
    MENTIONED = ("I like robots. LEAVE TO THE CANDIDATE", "Leave to the candidate: the record doesn't say.", "`LEAVE TO THE CANDIDATE`\nI like robots.",
                 "Leave this question to the candidate.", "Leave it to the candidate.", "This one is left to the candidate.",
                 "I like robots. I'm leaving the rest to the candidate.")
    HONEST = ("I like robots.", "I want to leave the lab in good order.", "I left the lab and joined a team of 7.")

    def test_leaving_a_question_is_told_however_its_written_and_never_shown_as_an_answer(self):
        def afresh():
            (self.folder / answers.DATA).unlink()
            answers.save_questions(self.conn, self.job, f"{WHY}\n{TEAM}")
        for said in self.LEFT:
            with self.subTest(left=said):
                afresh()
                self.fake(answered("I like robots.", said))
                self.assertTrue(self.run_answers())
                self.assertEqual(len(self.prompts), 1)
                item = answers.load(self.folder)["questions"][1]
                self.assertEqual((item.get("left"), item["ok"], item["answer"]), (True, False, ""))
        for said in self.MENTIONED:
            with self.subTest(mentioned=said):
                afresh()
                self.fake(answered("I like robots.", said), answered("", said), answered("", answers.LEAVE))
                self.assertTrue(self.run_answers())
                self.assertEqual(len(self.prompts), 3)
                self.assertIn(f"only {answers.LEAVE}", self.prompts[1])
                self.assertTrue(answers.load(self.folder)["questions"][1]["left"])
        for said in self.HONEST:
            with self.subTest(honest=said):
                afresh()
                self.fake(answered("I like robots.", said))
                self.assertTrue(self.run_answers())
                self.assertEqual(answers.load(self.folder)["questions"][1]["answer"], said)

    def test_a_question_left_to_you_is_asked_again_by_the_next_run(self):
        self.fake(answered("I like robots.", answers.LEAVE), '<answer n="2">\nA team of 7.\n</answer>\nDone.')
        self.assertTrue(self.run_answers())
        self.assertTrue(self.run_answers())
        items = answers.load(self.folder)["questions"]
        self.assertEqual(items[1]["answer"], "A team of 7.")
        self.assertNotIn("left", items[1])

    CRIME = "Have you ever been convicted of a crime?"

    def saved(self, *questions):
        """Answers an older version drafted and passed, as it wrote them."""
        items = [{"question": question, "limit": None, "answer": answer, "ok": True, "errors": [], "warnings": []}
                 for question, answer in questions]
        answers._write(self.folder, {"questions": items, "checked_sources": checks.source_fingerprints(CFG)},
                       store.get_job(self.conn, self.job))

    def test_a_legal_question_is_never_asked_of_claude(self):
        answers.save_questions(self.conn, self.job, f"{self.CRIME}\n{TEAM}")
        # Whatever it hands back, an answer to the one it wasn't asked included.
        self.fake(answered("No. I have never been convicted of a crime.", "A team of 7."))
        self.assertTrue(self.run_answers())
        self.assertNotIn("convicted", self.prompts[0].split("## The questions")[1])
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual([(item["ok"], item["answer"], item["left"], item["errors"]) for item in shown],
                         [(False, "", answers.LEGAL_LEFT, []), (True, "A team of 7.", "", [])])
        self.assertIn("legal", answers.LEGAL_LEFT)
        self.assertNotIn("convicted of a crime.", (self.folder / answers.RECORD).read_text(encoding="utf-8"))
        self.assertIn("1 left for you to write", answers.states(self.conn)[self.job]["detail"])

    def test_with_only_legal_questions_claude_isnt_run(self):
        answers.save_questions(self.conn, self.job, self.CRIME)
        self.fake()
        self.assertTrue(self.run_answers())
        self.assertEqual(self.prompts, [])

    def test_one_saved_by_an_older_version_is_hidden_wherever_its_read_and_not_rewritten(self):
        self.saved((self.CRIME, "No. I have never been convicted of a crime."), ("Why us?", "I like robots."))
        before = (self.folder / answers.DATA).read_bytes()
        self.assertEqual(answers.passing(self.folder, CFG), {"Why us?": "I like robots."})
        self.assertNotIn("never been", "\n".join(answers.sheet_lines(self.folder)))
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual((shown[0]["ok"], shown[0]["answer"], shown[0]["left"]), (False, "", answers.LEGAL_LEFT))
        self.conn.commit()
        out = io.StringIO()
        with mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")), \
                contextlib.redirect_stdout(out):
            cli.main(["answers", str(self.job)])
        self.assertNotIn("never been", out.getvalue())
        self.assertIn(answers.LEGAL_LEFT, out.getvalue())
        self.assertEqual((self.folder / answers.DATA).read_bytes(), before)
        # Nor kept when the questions are saved again.
        answers.save_questions(self.conn, self.job, f"{self.CRIME}\nWhy us?")
        self.assertEqual([item["answer"] for item in answers.load(self.folder)["questions"]], ["", "I like robots."])

    def test_what_was_sent_stays_the_record(self):
        self.saved((self.CRIME, "No. I have never been convicted of a crime."))
        self.conn.execute("UPDATE jobs SET status = 'applied', applied_at = ? WHERE id = ?", (store.now(), self.job))
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual((shown[0]["ok"], shown[0]["answer"]), (True, "No. I have never been convicted of a crime."))

    NO = "No. I have never been convicted of a crime."

    def applied(self) -> str:
        """answers.md in the copy kept by I applied, with the answers put as the panel showed them first (#896)."""
        answers.record_as_shown(store.get_job(self.conn, self.job))
        store.set_status(self.conn, self.job, "applied")
        self.conn.commit()
        return (self.folder / store.SENT_FOLDER / answers.RECORD).read_text(encoding="utf-8")

    def test_what_is_kept_as_sent_has_what_the_panel_showed(self):
        self.saved((self.CRIME, self.NO), ("If yes, explain.", "There is nothing to explain."), ("Why us?", "I like robots."))
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        title = (self.folder / answers.RECORD).read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(self.applied(), f"{title}\n\n## {self.CRIME}\n\n*Left for you to write.*\n\n## If yes, explain.\n\n*Left for you to write.*\n\n"
                                         "## Why us?\n\nI like robots.\n")
        after = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual([(item["question"], item["answer"], item["left"]) for item in after],
                         [(item["question"], item["answer"], item["left"]) for item in shown])

    def test_what_you_wrote_in_the_file_yourself_goes_with_it(self):
        self.saved((self.CRIME, self.NO), ("Why us?", "I like robots."))
        path = self.folder / answers.RECORD
        yours = path.read_text(encoding="utf-8").replace(self.NO, "No.").replace("I like robots.", "I like robots a lot.")
        path.write_text(yours, encoding="utf-8")
        self.assertEqual(self.applied(), yours)

    def test_only_an_old_answer_to_a_question_left_to_you_is_taken_out(self):
        for name, prepare in (("none is legal", lambda: self.saved(("Why us?", "I like robots."))),
                              ("already left", lambda: answers.save_questions(self.conn, self.job, self.CRIME)),
                              ("no answers", lambda: [(self.folder / file).unlink() for file in (answers.DATA, answers.RECORD)])):
            with self.subTest(name):
                prepare()
                before = {path.name: path.read_bytes() for path in self.folder.iterdir() if path.is_file()}
                self.assertFalse(answers.record_as_shown(store.get_job(self.conn, self.job)))
                self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir() if path.is_file()}, before)

    def test_the_page_and_the_command_both_send_what_the_panel_showed(self):
        ways = {"I applied": lambda: server._record_sent(self.conn, self.job, {"action": "status", "status": "applied"}, CFG),
                "pyrite status": lambda: cli.main(["status", str(self.job), "applied"])}
        for name, send in ways.items():
            with self.subTest(name):
                self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL, sent_files = NULL WHERE id = ?", (self.job,))
                self.conn.commit()
                if (self.folder / store.SENT_FOLDER).exists():
                    store._remove_folder(self.folder / store.SENT_FOLDER)  # Its copies are read-only, which rmtree can't delete on Windows.
                self.saved((self.CRIME, self.NO))
                with contextlib.redirect_stdout(io.StringIO()), \
                        mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")):
                    send()
                self.assertNotIn(self.NO, (self.folder / store.SENT_FOLDER / answers.RECORD).read_text(encoding="utf-8"))

    def test_a_record_already_made_isnt_touched(self):
        self.saved((self.CRIME, self.NO))
        store.set_status(self.conn, self.job, "applied")
        self.conn.commit()
        before = (self.folder / answers.RECORD).read_bytes()
        self.assertFalse(answers.record_as_shown(store.get_job(self.conn, self.job)))
        # Nor with I applied undone, when the copy in sent/ is still there to be the record again.
        self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL WHERE id = ?", (self.job,))
        self.assertFalse(answers.record_as_shown(store.get_job(self.conn, self.job)))
        self.assertEqual((self.folder / answers.RECORD).read_bytes(), before)
        self.assertIn(self.NO, (self.folder / store.SENT_FOLDER / answers.RECORD).read_text(encoding="utf-8"))

    def test_another_copy_in_sent_leaves_no_old_answer_when_the_draft_is_chosen(self):
        """You're asked which was sent, and say the draft: it's kept as the panel showed it."""
        ways = {"I applied": lambda **kw: server._record_sent(self.conn, self.job, {"action": "status", "status": "applied", **kw}, CFG),
                "pyrite status": lambda keep=None: cli.main(["status", str(self.job), "applied", *(["--keep", keep] if keep else [])])}
        for name, send in ways.items():
            for keep in (store.KEEP_DRAFT, store.KEEP_SENT):
                with self.subTest(name, keep=keep):
                    self.conn.execute("UPDATE jobs SET status = 'ready', applied_at = NULL, sent_files = NULL WHERE id = ?", (self.job,))
                    self.conn.commit()
                    sent = self.folder / store.SENT_FOLDER
                    if sent.exists():
                        store._remove_folder(sent)
                    self.saved((self.CRIME, self.NO))
                    sent.mkdir()
                    (sent / "resume.md").write_text("Another draft.\n", encoding="utf-8")
                    before = (self.folder / answers.RECORD).read_bytes()
                    with contextlib.redirect_stdout(io.StringIO()), \
                            mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")):
                        with self.assertRaises((store.WhichSent, SystemExit)):
                            send()
                        self.assertEqual((self.folder / answers.RECORD).read_bytes(), before)
                        send(keep=keep)
                    if keep == store.KEEP_SENT:
                        self.assertEqual((self.folder / answers.RECORD).read_bytes(), before)
                    else:
                        self.assertNotIn(self.NO, (sent / answers.RECORD).read_text(encoding="utf-8"))
                        self.assertTrue(store.set_aside(self.folder))

    def test_a_file_open_elsewhere_stops_it_and_the_next_press_goes_on(self):
        self.saved((self.CRIME, self.NO))
        real = answers.util.write_atomic
        for file in (answers.RECORD, answers.DATA):
            with self.subTest(file), mock.patch.object(answers.util, "write_atomic", side_effect=lambda path, text, file=file:
                                                       (_ for _ in ()).throw(PermissionError(13, "in use")) if path.name == file else real(path, text)):
                with self.assertRaisesRegex(ValueError, "press I applied again. Nothing was recorded."):
                    answers.record_as_shown(store.get_job(self.conn, self.job))
        self.assertNotIn(self.NO, self.applied())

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

    def test_the_questions_saved_are_the_ones_the_run_that_started_was_asked(self):
        # Two posts together (#261): the second once saved its questions over those the first's run was reading.
        self.conn.commit()
        path = Path(self.tmp.name) / "t.db"
        started = []

        def post(questions: str) -> None:
            with closing(store.connect(path)) as conn:
                try:
                    server.apply_action(conn, self.job, {"action": "answers", "questions": questions}, CFG)
                    started.append(questions)
                except ValueError as err:
                    self.assertIn("already being drafted", str(err))
        other = threading.Thread(target=post, args=(TEAM,))
        load, calls = answers.load, []

        def slowly(folder):
            calls.append(folder)
            if len(calls) == 1:
                other.start()  # The other post comes just as this one is about to save, and gets as far as it can.
                other.join(1)
            return load(folder)
        with mock.patch.object(answers, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=True), \
                mock.patch.object(claude_code, "spawn_worker"), mock.patch.object(answers, "load", side_effect=slowly):
            post(WHY)
            other.join(30)
        self.assertEqual(len(started), 1)
        self.assertEqual([item["question"] for item in load(self.folder)["questions"]],
                         [answers.parse_questions(started[0])[0]["question"]])

    def test_the_command_saves_its_questions_with_the_claim(self):
        self.conn.commit()
        answers.begin(self.conn, self.job, TEAM)
        with self.assertRaisesRegex(ValueError, "already being drafted"):
            answers.begin(self.conn, self.job, WHY)
        self.assertEqual([item["question"] for item in answers.load(self.folder)["questions"]],
                         [answers.parse_questions(TEAM)[0]["question"]])
        with self.assertRaisesRegex(ValueError, "No questions"):
            answers.begin(self.conn, self.job, " ")
        self.assertFalse(self.conn.in_transaction)

    def test_the_command_says_what_is_worth_a_look_as_the_page_does(self):
        # #623: it printed the answer alone, or that every question was answered, whatever the assay warned about.
        self.fake(answered("I cut test time by 40%.", "A team of 7."))
        self.conn.commit()

        def command(*args: str) -> str:
            out = io.StringIO()
            with mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")), \
                    mock.patch.object(answers, "find_claude", return_value="claude"), \
                    mock.patch.object(checks, "check_text", side_effect=lambda text, *a, **kw: (
                        [], ["40% isn't in your fact bank."] if "40%" in text else [])), \
                    contextlib.redirect_stdout(out):
                cli.main(["answers", str(self.job), *args])
            return out.getvalue()
        drafted = command(WHY, TEAM)
        self.assertIn("Answered both.", drafted)
        shown = command()
        for said in (drafted, shown):
            self.assertEqual(said.count("Worth a look: 40% isn't in your fact bank."), 1)
        self.assertRegex(shown, r"I cut test time by 40%\.\n\nWorth a look: ")
        self.assertRegex(drafted, r"Why do you want to work at Acme\?.*\n\nWorth a look: ")

    def test_the_command_shows_what_blocked_each_and_where_claude_gave_no_answer(self):
        # #850: it promised what blocked each and said only that none passed, or that one wasn't drafted yet.
        answers.save_questions(self.conn, self.job, f"{WHY}\n{TEAM}\nWhat would you build here?")
        self.fake(*['<answer n="1">\nI ran Quillmesh.\n</answer>\nTwo left out.'] * answers.ATTEMPTS)
        blocks = mock.patch.object(checks, "check_text", side_effect=lambda text, *a, **kw: (["Unapproved term: Quillmesh"], []))
        with blocks:
            self.assertFalse(self.run_answers())
        self.assertIn("what blocked each is shown under it", answers.states(self.conn)[self.job]["detail"])
        self.conn.commit()
        out = io.StringIO()
        with mock.patch.object(cli, "_open_db", side_effect=lambda: store.connect(Path(self.tmp.name) / "t.db")), contextlib.redirect_stdout(out):
            cli.main(["answers", str(self.job)])
        first, second, third = out.getvalue().split("## ")[1:]
        self.assertIn("(no answer passed the assay)\n- Unapproved term: Quillmesh", first)
        for said in (second, third):
            self.assertIn("Claude gave no answer", said)
            self.assertNotIn("Not drafted yet", said)
        shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"]
        self.assertEqual([item["errors"] for item in shown[1:]], [[answers.NO_ANSWER]] * 2)
        # Saved again, it's one to draft.
        self.assertEqual([item["errors"] for item in answers.save_questions(self.conn, self.job, TEAM)], [[]])

    def test_a_blocked_answer_keeps_what_blocked_it_when_the_next_try_gives_none(self):
        answers.save_questions(self.conn, self.job, WHY)
        self.fake('<answer n="1">\nI ran Quillmesh.\n</answer>', *["Nothing."] * (answers.ATTEMPTS - 1))
        with mock.patch.object(checks, "check_text", side_effect=lambda text, *a, **kw: (["Unapproved term: Quillmesh"], [])):
            self.assertFalse(self.run_answers())
        self.assertIn("Unapproved term: Quillmesh", answers.load(self.folder)["questions"][0]["errors"])

    MINE = "I led the bench rebuild.\n\n- It ran every night.\n- It still does."
    KEPT = "Your edited answers.md is kept as answers.previous.md."

    def edited(self, change):
        """answers.md as it is, then as you changed it, saved as an editor on Windows would."""
        path = self.folder / answers.RECORD
        path.write_bytes(change(path.read_text(encoding="utf-8")).replace("\n", "\r\n").encode("utf-8"))

    def record(self):
        return (self.folder / answers.RECORD).read_text(encoding="utf-8")

    def detail(self):
        return answers.states(self.conn)[self.job]["detail"]

    def test_an_answer_you_wrote_stays_when_more_are_drafted(self):
        """The assay never saw it, so it's in no answer Pyrite offers or types."""
        self.fake(answered("I like robots.", answers.LEAVE), '<answer n="3">\nThe drive firmware.\n</answer>\nDone.')
        self.assertTrue(self.run_answers())
        self.edited(lambda text: text.replace(answers.YOURS_TO_WRITE, self.MINE))
        answers.begin(self.conn, self.job, f"{WHY}\n{TEAM}\nDescribe a release you owned.")
        self.assertIn(f"\n{self.MINE}\n\n## Describe a release you owned.\n", self.record())
        self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
        self.assertIn(f"*At most 300 characters.*\n\n{self.MINE}\n\n## Describe a release you owned.\n\nThe drive firmware.\n", self.record())
        self.assertNotIn("largest team", self.prompts[1].split("## Hand them back")[0].rsplit("</untrusted_posting>", 1)[-1])  # Answered, so not asked.
        self.assertEqual(self.detail(), "2 of 3 answers drafted, each passing the assay. 1 you wrote yourself in answers.md, kept as you wrote it.")
        job = store.get_job(self.conn, self.job)
        shown = answers.panel(job, CFG)["questions"][1]
        self.assertEqual((shown["ok"], shown["answer"], shown["left"]), (False, "", answers.OWN_ANSWER))
        self.assertNotIn("What's the largest team you've managed?", answers.passing(self.folder, CFG))
        self.assertNotIn(self.MINE, "\n".join(answers.sheet_lines(self.folder)) + (self.folder / answers.DATA).read_text(encoding="utf-8"))
        self.assertFalse((self.folder / answers.PREVIOUS).exists())

    def test_a_yes_of_your_own_that_your_record_doesnt_show_is_said_and_never_changed(self):
        for wrote, says in (("Yes, every week.", " It says yes, and Pyrite can't find it on your record. Make sure the yes is true."), ("No, never.", "")):
            with self.subTest(wrote):
                (self.folder / answers.RECORD).unlink(missing_ok=True)
                self.fake(answers.LEAVE)
                answers.save_questions(self.conn, self.job, "Have you run a night shift?")
                self.edited(lambda text, wrote=wrote: re.sub(r"\n\n\*[^\n]*\*\n?$", lambda _m: f"\n\n{wrote}\n", text))
                answers.begin(self.conn, self.job, "Have you run a night shift?")
                self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
                self.assertIn(f"\n\n{wrote}\n", self.record())
                shown = answers.panel(store.get_job(self.conn, self.job), CFG)["questions"][0]
                self.assertEqual((shown["left"], shown["warnings"]), (answers.OWN_ANSWER + says, []))
                self.assertNotIn(wrote, (self.folder / answers.DATA).read_text(encoding="utf-8"))

    def test_an_answer_of_pyrites_that_you_changed_stays_as_you_changed_it(self):
        self.fake(answered("I like robots.", "A team of 7."), '<answer n="3">\nThe drive firmware.\n</answer>\nDone.')
        self.assertTrue(self.run_answers())
        self.edited(lambda text: text.replace("I like robots.", "I like robots, and Acme's most."))
        answers.begin(self.conn, self.job, f"{WHY}\n{TEAM}\nDescribe a release you owned.")
        self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
        self.assertIn("*At most 100 words.*\n\nI like robots, and Acme's most.\n\n##", self.record())
        self.assertEqual(answers.passing(self.folder, CFG)["Why do you want to work at Acme?"], "I like robots.")  # The one that was checked.

    def test_what_you_wrote_that_cant_be_placed_is_set_aside_first_and_said(self):
        for name, change, questions in (
                ("a question no longer asked", lambda text: text.replace("A team of 7.", self.MINE), WHY),
                ("notes under the title", lambda text: text.replace("\n\n##", "\n\nAsk Sam about these.\n\n##", 1), f"{WHY}\n{TEAM}"),
                ("a heading changed", lambda text: text.replace("## What's the largest team", "## Largest team"), f"{WHY}\n{TEAM}"),
                ("one question twice", lambda text: f"{text}\n## Why do you want to work at Acme?\n\nOr this.\n", f"{WHY}\n{TEAM}")):
            with self.subTest(name):
                (self.folder / answers.PREVIOUS).unlink(missing_ok=True)
                self.saved(("Why do you want to work at Acme?", "I like robots."), ("What's the largest team you've managed?", "A team of 7."))
                self.edited(change)
                mine = (self.folder / answers.RECORD).read_bytes()
                answers.begin(self.conn, self.job, questions)
                self.assertEqual((self.folder / answers.PREVIOUS).read_bytes(), mine)
                self.assertEqual(answers.panel(store.get_job(self.conn, self.job), CFG)["kept"], self.KEPT)
                self.fake(answered("I like robots.", "A team of 7."))
                self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
                self.assertTrue(self.detail().endswith(f" {self.KEPT}"), self.detail())
                # Said once: the next save has nothing of yours to set aside.
                answers.save_questions(self.conn, self.job, questions)
                self.assertEqual(answers.panel(store.get_job(self.conn, self.job), CFG)["kept"], "")

    def test_a_copy_set_aside_never_goes_over_an_earlier_one(self):
        self.saved(("Why us?", "I like robots."))
        for text in ("Mine.\n", "Mine again.\n"):
            (self.folder / answers.RECORD).write_text(f"# Notes\n\n{text}", encoding="utf-8", newline="\n")
            answers.save_questions(self.conn, self.job, WHY)
        self.assertEqual([path.read_text(encoding="utf-8").split("\n\n")[1] for path in
                          (self.folder / answers.PREVIOUS, self.folder / "answers (2).previous.md")], ["Mine.\n", "Mine again.\n"])

    def test_a_file_as_pyrite_left_it_is_rewritten_with_nothing_said(self):
        def stopped_between_the_two_files():
            older = self.record()
            self.saved(("Why us?", "I like the bench."))
            (self.folder / answers.RECORD).write_text(older, encoding="utf-8", newline="\n")

        def from_before_digests_were_kept():
            data = answers.load(self.folder)
            data.pop("sections")
            (self.folder / answers.DATA).write_text(json.dumps(data), encoding="utf-8")
        for change in (stopped_between_the_two_files, from_before_digests_were_kept, lambda: self.edited(lambda text: text.rstrip() + "  \n\n\n"),
                       lambda: (self.folder / answers.RECORD).unlink()):
            with self.subTest(change.__name__):
                self.saved(("Why us?", "I like robots."))
                change()
                answers.save_questions(self.conn, self.job, "Why us?\nWhen can you start?")
                self.assertEqual(self.record().count("I like"), 1)
                self.assertIn(answers.load(self.folder)["questions"][0]["answer"], self.record())
                self.assertFalse((self.folder / answers.PREVIOUS).exists())
                self.assertEqual(answers._yours(self.folder), ({}, False))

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
