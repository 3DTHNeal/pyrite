"""An answer is read with the question it answers (#925): a bare yes to "Have you used Quillmesh?" claims Quillmesh, and so
does the name in lowercase, where no source has it.

An honest answer that blocks costs more than a look at a true one, since it's drafted again and may never be shown. So a yes
blocks only where all of it holds: a question in one of the plainest wordings, about a tool the posting names too, with
nothing of yours beside the yes. Any other yes to a question that names something your sources don't has a warning. The
wordings are a closed list: a new one belongs in WARNED or HONEST."""
import unittest

import support
from support import CFG, SOURCES

from pyrite import answers, checks
from test_answer_employer import ALLOWED, EMPLOYER, REFUSED, TITLE
from test_title_corpus import RIVERA

# It names tools, and capitalizes ordinary words, as many do.
POSTING = ("Contoso runs its query engine on Kubernetes. Our data team runs Quillmesh, and you will tune Quillmesh with us. Go, Rust and "
           "HIL benches help. You will work in Manufacturing, use Microsoft Office, and know SOLID and REST.")
USED = "Have you used Quillmesh?"
YESES = ("Yes", "Yes, for years.", "Yes. I like robots.", "yes, daily", "**Yes**, for years.", "- Yes, for years.", "“Yes, for years.”",
         "Yep, for years.", "Yeah.", "Yup!", "Absolutely.", "Absolutely, for years.", "Certainly, for years.", "Definitely.", "Of course.",
         "Sure, for years.", "Correct.", "I have, for years.", "I have.", "I do, daily.", "Yes [#hil-bench], for years.",
         "Yes <!-- a note -->, for years.", "Yes, but only on a small project.", "YES", "Yes, since 2019.", "Yes 🚀")
# The plainest wordings, where a bare yes blocks.
PLAINLY = ("Have you used Quillmesh?", "Have you ever used Quillmesh in production?", "Have you worked with Quillmesh?",
           "Do you have experience with Quillmesh?", "Do you have any hands-on experience with Quillmesh?",
           "Do you have at least 3 years of experience using Quillmesh?", "Do you know Quillmesh?", "Do you currently use Quillmesh daily?",
           "Are you proficient in Quillmesh?", "Do you have experience with Quillmesh or similar? (Yes/No)",
           "Our data team runs Quillmesh. Have you used Quillmesh?", "Have you used Quillmesh? [a-z]+(.*)\\d{2,}$ ^|*?")
# Any other question that names something no source has: a yes may well be true.
WARNED = ("Are you comfortable with Saturday shifts?", "Are you comfortable commuting to our Springfield HQ?", "Are you familiar with Quillmesh?",
          "Are you willing to travel to Springfield?", "Did you hear about us on Foundrylist?", "Have you heard of Quillmesh?",
          "Are you willing to learn Quillmesh?", "Would you be willing to gain experience with Quillmesh?", "Quillmesh (yes/no)",
          "Do you have an interest in gaining experience with Quillmesh?", "Do you have experience with Quillmesh or are you willing to learn?",
          "Did your last team run Ternbase?", "Do you have a Bachelor's degree?", "Do you have experience in Manufacturing?",
          "Do you hold a Quillmesh certification?", "Are you interested in Quillmesh, and have you used it?",
          # The posting names no Ternbase, so it may be a person or a town.
          "Do you know Ternbase?", "Have you worked with Jordan Doe?",
          # One of them is yours, so the yes may be to that one.
          "Have you used Python or Quillmesh?", "Do you have experience with C++, Rust or Go?",
          # Capitals that say nothing, or none, where the posting gives the name.
          "HAVE YOU USED QUILLMESH?", "Have You Used Quillmesh?", "have you used quillmesh?")
# Questions that name nothing a source doesn't have, or only the employer, the job or its town.
PLAIN = ("Are you willing to travel?", "Have you led a team?", "Have you used Python?", "Do you have experience with Python and C++?",
         "Do you have experience with Python? (Yes/No)", "Do you have AT LEAST 5 years of experience with Python?",
         "Are you fluent in English?", "Have you worked for Contoso before?", "Are you familiar with Contoso, Inc.?", "Contoso?",
         "Does the Senior Kubernetes Engineer role interest you?", "Do you have experience as a Senior Kubernetes Engineer?",
         "Are you willing to relocate to Duluth?", "Can you commute to Duluth, MN?", "Please select one: Do you know Python?",
         "Do you have experience at a company in the United States?", "Have You Led A Team?", "Management experience?", "", "???")
# Those of them your record shows a yes to, by itself: all they name is on it, and it's work or a tool.
ON_RECORD = ("Have you led a team?", "Have you used Python?", "Do you have experience with Python and C++?", "Do you have experience with Python? (Yes/No)",
             "Please select one: Do you know Python?", "Have You Led A Team?", "Management experience?", "", "???")
# Names only what's on the record, and asks for something a record of work can't settle.
ASKS_FOR = (("Have you used Python for 3 years?", "a number"), ("Do you have AT LEAST 5 years of experience with Python?", "a number"),
            ("Have you led a team of 20?", "a number"), ("Have you led ten engineers?", "a number"),
            ("Are you a certified ScrumMaster with 3 years of experience?", "a number"), ("Do you still use Python?", "a job you have now"))
NOTHING_SHOWS = "Answer says yes, and Pyrite can't find it on your record. Make sure the yes is true."
# Honest answers, each drafted from the facts, that a wider rule blocked.
HONEST = (("Do you have experience with HIL testing?", "Yes. I built a hardware-in-the-loop bench with 212 automated tests."),
          ("Do you have experience with LLMs?", "Yes, for a year."),
          ("Have you used Claude Code, Codex, or similar agents?", "Yes. I built an internal coding-agent workflow with Claude Code."),
          ("Are you proficient in at least one programming language (Python, C++, Java, Go)?", "Yes."),
          ("Are you familiar with Agile/Scrum methodologies?", "Yes. I am a Certified ScrumMaster."),
          ("Do you have a CSM certification?", "Yes, I am a Certified ScrumMaster."),
          ("Do you have experience with CI/CD?", "Yes. I built a bench of 212 automated tests that runs on every merge."),
          ("Have you worked with Product Managers and Designers?", "Yes, as software lead on 3 robot launches."),
          ("Do you have experience in the Automotive, Aerospace, or Robotics industries?", "Yes, at Northbridge Robotics."),
          ("Are you comfortable coding in front of others during a CoderPad interview?", "Yes."),
          ("Have you completed the Workday profile?", "Yes."),
          ("Have you worked in a Matrix Organization?", "Yes."),
          ("Do you have experience in Manufacturing?", "I have not worked in manufacturing."),
          ("Have you used REST?", "I left the rest to the test team."),
          ("Have you used SOLID principles?", "Our bench was solid."),
          ("Do you have experience in IT?", "I like it when tests run on every merge."),
          ("Do you have Go experience?", "My language is C++, and I go to Python for tests."),
          ("Have you used Rust?", "I like robots with no rust on them."),
          ("Do you know Microsoft Office?", "I like an office with a lab in it."),
          ("Have you managed a Budget?", "I have managed a team, not a budget."))


def read(answer, question, posting=POSTING, sources=SOURCES, cfg=CFG, company="Contoso, Inc.", location="Duluth, MN"):
    job = {"company": company, "title": TITLE, "location": location}
    return answers._check(answer, {"question": question}, job, cfg, sources, None, posting, called=True)


class SaysYes(unittest.TestCase):
    def test_a_yes_claims_what_the_question_names(self):
        for said in YESES:
            with self.subTest(said):
                errors, _ = read(said, USED)
                self.assertTrue(any("says yes" in error and "Quillmesh" in error for error in errors), errors)

    def test_a_bare_yes_to_a_plain_question_blocks(self):
        for question in PLAINLY:
            with self.subTest(question):
                errors, warnings = read("Yes, for years.", question)
                self.assertEqual(len(errors), 2, errors)
                self.assertIn("a question about Quillmesh, which your sources don't show", errors[0])
                self.assertEqual(errors[1], "Blocked sentence: 'Yes, for years.'")
                self.assertEqual(warnings, [])

    def test_the_error_says_what_to_do(self):
        error = read("Yes. I like robots.", USED)[0][0]
        self.assertIn("without the yes", error)
        self.assertNotIn(answers.LEAVE, error)  # You read it on the panel too, and the marker is Claude's.
        self.assertNotIn("approved-terms", error)

    def test_a_yes_that_names_something_of_yours_is_worth_a_look(self):
        for said in ("Yes, on 3 robot launches.", "Yes, in Python.", "Yes, at Northbridge Robotics."):
            with self.subTest(said):
                errors, warnings = read(said, USED)
                self.assertEqual(errors, [])
                self.assertIn("Make sure the yes is true", warnings[0])

    def test_a_tool_the_posting_doesnt_name_is_worth_a_look(self):
        for posting in ("", "We build robots."):
            with self.subTest(posting):
                errors, warnings = read("Yes, for years.", USED, posting=posting)
                self.assertEqual((errors, len(warnings)), ([], 1))

    def test_where_a_yes_may_be_true_its_worth_a_look(self):
        for question in WARNED:
            with self.subTest(question):
                errors, warnings = read("Yes, I am.", question)
                self.assertEqual(errors, [])
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("says yes to a question that names", warnings[0])

    def test_a_question_that_names_nothing_unknown_is_as_it_was(self):
        for question in PLAIN:
            for said in ("I like robots.", "No.", "Not yet.", *(("Yes.", "Yes, for years.", "Absolutely.") if question in ON_RECORD else ())):
                with self.subTest(question, said=said):
                    self.assertEqual(read(said, question), ([], []))

    def test_a_yes_your_record_doesnt_show_has_a_warning_and_never_blocks(self):
        for question in (*(question for question in PLAIN if question not in ON_RECORD and "5 years" not in question), "Are you currently employed?", "Have you run a hospital ward?",
                         "Do you have a professional engineering license?", "Do you have a master's degree?", "Have you managed a budget of $2M?",
                         "Have you used C?", "Can you work nights?"):
            for said in ("Yes.", "Yes, for years.", "Absolutely.", "I do.", "Yes, at Northbridge Robotics."):
                with self.subTest(question, said=said):
                    self.assertEqual(read(said, question), ([], [NOTHING_SHOWS]))

    IT = ("I have used it for years.", "I've used it daily for years.", "I have one.", "I am one.", "I use it every day.", "I have done that for 6 years.", "I do it now.",
          "I hold one, renewed in 2024.", "I've worked with it since 2019. The rest is new to me.", "I have both.", "I know it well.")
    NOT_IT = ("I haven't used it.", "I have never used one.", "I would like to learn it.", "I don't have one.", "I'd pick it up fast.", "I have not, but I know it well.",
              "I have used Python for years.", "I built it in Python at Northbridge Robotics.", "I led a team of 7.", "It is new to me.", "I want one.",
              "I have read that it is popular.", "I have no experience with it.", "I am learning it now.")

    def test_a_yes_said_with_it_or_one_is_a_yes(self):
        for question in ("Have you used Quillmesh?", "Do you have a CDL?", "Are you a registered nurse?", "Can you run a forklift?"):
            for said in self.IT:
                with self.subTest(question, said=said):
                    self.assertEqual(len([warning for warning in read(said, question)[1] if "says yes" in warning]), 1)
            for said in self.NOT_IT:
                with self.subTest(question, said=said):
                    self.assertFalse([warning for warning in read(said, question)[1] if "says yes" in warning])
        self.assertEqual(read("I have used it for years.", "Have you used Python?"), ([], []))

    def test_a_yes_to_a_number_a_licence_or_a_job_you_have_now_says_which(self):
        for question, what in ASKS_FOR:
            with self.subTest(question):
                self.assertEqual(read("Yes.", question), ([], [
                    f"Answer says yes to a question that asks for {what}, which Pyrite can't hold to your record. Make sure the yes is true."]))
                self.assertEqual(read("No.", question), ([], []))

    def test_a_yes_to_a_licence_on_your_record_is_quiet_unless_its_over_or_another(self):
        asked = "Do you have a valid driver's license?"
        for fact, question, count in (("Driver's license (Class D)", asked, 0), ("Valid driver’s licence", asked, 0), ("Driver's license", "Do you have a driver’s license?", 0),
                                      ("", "Are you a certified ScrumMaster?", 0), ("", asked, 1), ("No driver's license", asked, 1), ("Driver's license lapsed in 2019", asked, 1),
                                      ("Driver's license", "Do you have a commercial driver's license?", 1), ("Driver's license", "Do you have a driver's license and a car?", 1)):
            with self.subTest(question, fact=fact):
                found = read("Yes.", question, sources=f"{SOURCES}\n- {fact}" if fact else SOURCES)
                self.assertEqual((found[0], len(found[1])), ([], count))

    def test_only_a_question_that_yes_answers_gets_one(self):
        for question, said in (("How did you hear about us?", "I saw it online."), ("How did you hear about us?", "Sure, I saw it online."),
                               ("Tell us about a mistake.", "I made one early and fixed it that week."), ("Why are you leaving?", "I finished what I came for, and it was time."),
                               ("Describe a hard project.", "I finished it on time with one other person."), ("Which shifts can you work?", "All of them."),
                               ("What do you like about our product?", "I think it is well made."), ("In a few words, why us?", "I like it."),
                               ("Your proudest moment?", "I finished it in a week.")):
            with self.subTest(question, said=said):
                self.assertFalse([one for one in read(said, question)[1] if "says yes" in one])
        for question in ("Please confirm you have a forklift permit.", "Tell us: do you have a forklift permit?", "If hired, can you work nights?", "Any night shift experience?",
                         "When can you start, and are you able to work nights?", "At your last job, did you run payroll?", "Forklift permit (yes/no)"):
            for said in ("Yes.", "I have done it for years."):
                with self.subTest(question, said=said):
                    self.assertEqual(len([one for one in read(said, question)[1] if "says yes" in one]), 1)

    def test_what_your_facts_deny_or_only_say_as_a_word_is_no_record_of_it(self):
        for fact, question, count in (("Never ran a payroll.", "Have you run a payroll?", 1), ("Ran a payroll.", "Have you run a payroll?", 0),
                                      ("Trained teams to react quickly.", "Have you used React?", 1), ("Wrote pages in React.", "Have you used React?", 0)):
            with self.subTest(question, fact=fact):
                self.assertEqual(len(read("Yes.", question, posting="", sources=f"{SOURCES}\n- {fact}")[1]), count)

    def test_a_degree_with_no_i_have_before_it_is_held_to_your_education(self):
        def said(line):
            warnings = checks.check_text(line, "answer", CFG, SOURCES, record=RIVERA.record)[1]
            return [warning for warning in warnings if "which your master resume doesn't" in warning]
        for line in ("A master's degree in electrical engineering.", "Yes, a master's degree in electrical engineering.", "A bachelor's degree in physics.",
                     "An MBA, and I like robots."):
            with self.subTest(line):
                self.assertEqual(len(said(line)), 1)
        self.assertEqual(said("A master's degree in electrical engineering."), [
            "Answer gives \"A master's degree in electrical engineering.\", which your master resume doesn't. It has 'B.S., Computer Engineering, University "
            "of Wisconsin\u2013Madison, 2012'. Make it match, or correct the master."])
        for line in ("A bachelor's degree in computer engineering.", "B.S., Computer Engineering, University of Wisconsin\u2013Madison, 2012.",
                     "A bachelor's degree in computer engineering, which I use daily.", "A master's degree is not something I have.",
                     "Master's students were my interns.", "A bench I built."):
            with self.subTest(line):
                self.assertEqual(said(line), [])

    def test_an_honest_answer_never_blocks(self):
        for question, said in HONEST:
            with self.subTest(question):
                self.assertEqual(read(said, question)[0], [])

    def test_a_name_your_sources_have_passes(self):
        sources = SOURCES + "\nRan Quillmesh for 2 years.\n"
        for question in PLAINLY:
            with self.subTest(question):
                errors, warnings = read("Yes, for years.", question, sources=sources)
                self.assertEqual(errors, [])
                # A yes to a question's own number or "currently", or to another thing it asks about, is still one to look at.
                self.assertEqual(len(warnings), sum(asked in question for asked in ("3 years", "currently", "in production", "[a-z]")), warnings)

    def test_an_answer_that_says_no_yes_is_checked_as_it_was(self):
        for said in ("I have built firmware in Python.", "Python, for years. The other is new to me.", "No.", "Not yet.",
                     "Absolutely not.", "I have managed a team of 7.", "Yesterday I managed a team of 7.", "Sure-footed robots are what I like.",
                     "Both teams used Python."):
            with self.subTest(said):
                self.assertEqual(read(said, USED), ([], []))

    def test_a_yes_to_what_your_facts_rule_out_blocks(self):
        errors, _ = read("Yes.", "Have you worked with ISO 26262?")
        self.assertIn("a question about ISO 26262", errors[0])  # Though the posting doesn't name it.


class AnyCase(unittest.TestCase):
    BLOCKED = ("I have run quillmesh for years.", "quillmesh tuning is my daily work.", "My quillmesh work was daily.",
               "I built quillmesh-based robots.", "I have run QUILLMESH for years.", "I know quillmesh's engine well.",
               "I like `quillmesh` a lot.", "No, I have not used quillmesh.")

    def test_the_name_blocks_in_any_case(self):
        for question in (USED, "Describe your experience with Quillmesh.", "Have you used Python or Quillmesh?"):
            for said in self.BLOCKED:
                with self.subTest(said, question=question):
                    errors, _ = read(said, question)
                    self.assertTrue(any("quillmesh" in error.lower() for error in errors), errors)
                    self.assertNotIn("approved-terms", errors[0])

    def test_the_blocked_sentence_is_shown_as_it_was_written(self):
        errors, _ = read("I like robots. I have run quillmesh for years.", USED)
        self.assertEqual(errors[1:], ["Blocked sentence: 'I have run quillmesh for years.'"])

    def test_the_rest_of_the_answer_is_judged_as_it_was_written(self):
        # The name is looked for on its own, so nothing else in the answer reads another way for it.
        for said in ("I like robots. I ran 99 trucks on quillmesh.", "I wrote [quillmesh](https://example.com/quillmesh) tables.",
                     "I like a quill\nmesh. I ran 99 trucks.", "My site is example.com/quillmesh and quillmesh.io."):
            with self.subTest(said):
                own = set(read(said, "Why us?")[0])
                self.assertTrue(own)
                self.assertLessEqual(own, set(read(said, USED)[0]))

    def test_only_what_the_question_names_is_read_in_lowercase(self):
        self.assertEqual(read("I have run quillmesh for years.", "Why us?"), ([], []))

    def test_a_short_name_or_another_wording_is_worth_a_look(self):
        for question, said in (("Have you used Go?", "I wrote go services."), ("Have you used Rust?", "I have written rust for years."),
                               ("Tell us about your Quillmesh work.", "I built quillmesh pipelines."),
                               ("Do you know REST?", "I left the rest to the test team.")):
            with self.subTest(said):
                errors, warnings = read(said, question)
                self.assertEqual(errors, [])
                self.assertIn("Answer uses", warnings[0])

    def test_a_word_the_posting_writes_in_lowercase_is_one(self):
        errors, warnings = read("I like flintlocks.", "Have you used Flintlocks?", posting="We use Flintlocks. Our robots carry flintlocks.")
        self.assertEqual(errors, [])
        self.assertIn("flintlocks", warnings[0])
        self.assertTrue(read("I like flintlocks.", "Have you used Flintlocks?", posting="We use Flintlocks.")[0])

    def test_a_denial_your_facts_list_still_passes(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "unsupported": [*CFG["guard"]["unsupported"], r"\bQuillmesh\b"]}}
        self.assertEqual(read("I have not used quillmesh.", USED, cfg=cfg)[0], [])


class AsBefore(unittest.TestCase):
    def test_the_employers_wordings_keep_their_verdicts(self):
        for question in ("Why us?", USED, "Are you willing to travel to Springfield?"):
            for lines, blocks in ((ALLOWED, False), (REFUSED, True)):
                for said in lines:
                    with self.subTest(said, question=question):
                        self.assertEqual(bool(read(said, question, company=EMPLOYER, posting="Contoso runs its query engine on Kubernetes.")[0]), blocks)

    def test_a_long_answer_or_question_reads_in_time_in_step_with_its_length(self):
        support.assert_linear(self, lambda times: read("I have run quillmesh and " * times, USED), 400)
        for part in ("Have you used Quillmesh and ", "do you have a ", "Kub-", "it. "):
            with self.subTest(part):  # A question is 600 characters at most.
                support.assert_linear(self, lambda times, part=part: read("Yes.", part * times), 40)

    def test_an_answer_kept_by_an_older_checker_is_drafted_again(self):
        kept = {**checks.source_fingerprints(CFG), checks.CHECKER_KEY: checks.CHECKER_VERSION.replace(checks.CHECKS_VERSION, "20")}
        self.assertEqual(answers.stale({"checked_sources": kept}, CFG), [checks.CHECKER_KEY])


if __name__ == "__main__":
    unittest.main()
