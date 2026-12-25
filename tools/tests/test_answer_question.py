"""An answer is read with the question it answers (#925): a yes to "Have you used Quillmesh?" claims Quillmesh, and so
does the name in lowercase, where no source has it.

BLOCKED and PASS are the families the rule was agreed on. A yes to a question that asks what you've done or know blocks,
a yes to any other that names something your sources don't is only worth a look, since a town or a job site may be named
there and the yes be true."""
import unittest

import support
from support import CFG, SOURCES

from pyrite import answers, checks
from test_answer_employer import ALLOWED, EMPLOYER, REFUSED, TITLE

POSTING = "Contoso runs its query engine on Kubernetes. Our data team runs Quillmesh, and you will tune Quillmesh with us."
USED = "Have you used Quillmesh?"
YESES = ("Yes", "Yes, for years.", "Yes. I like robots.", "yes, daily", "**Yes**, for years.", "- Yes, for years.", "“Yes, for years.”",
         "Yep, for years.", "Yeah.", "Yup!", "Absolutely.", "Absolutely, for years.", "Certainly, for years.", "Definitely.", "Of course.",
         "Sure, for years.", "Correct.", "I have, for years.", "I have.", "I do, daily.", "Yes [#hil-bench], for years.", "Yes <!-- a note -->, for years.",
         "Yes, but only on a small project.", "YES")
# Questions a yes answers with something you've done or know.
CLAIMS = ("Have you used Quillmesh?", "Have you ever used Quillmesh in production?", "Have you worked with Quillmesh?",
          "Do you have any experience with Quillmesh?", "Do you have Quillmesh experience?", "Do you know Quillmesh?",
          "Do you use Quillmesh daily?", "Are you proficient in Quillmesh?", "Are you familiar with Quillmesh?",
          "Are you certified in Quillmesh?", "Are you comfortable with Quillmesh?", "Are you comfortable using Quillmesh?",
          "Can you write Quillmesh queries?", "Quillmesh: have you used it?", "Our data team runs Quillmesh. Have you used it?",
          "Are you interested in Quillmesh, and have you used it?", "Have you used Quillmesh, and are you willing to travel?",
          "Are you an experienced Quillmesh engineer willing to travel?", "Have you used Python and Quillmesh?",
          "Have you used Python or Quillmesh?", "Do you have experience with Python/Quillmesh? (Yes/No)",
          "Is Quillmesh something you have worked with?", "Do you hold a Quillmesh certification?", "Do you speak Quillmesh?",
          "Would you say you are proficient in Quillmesh?", "Have you worked at Quillmesh?", "Do you have EVER so little Quillmesh experience?")
# Questions that name something no source has, where a yes may well be true.
LOOK = ("Are you comfortable working with teams in Quillmesh City?", "Are you willing to travel to Springfield?",
        "Did you hear about us on Foundrylist?", "Have you heard of Quillmesh?", "Have you applied to Ternbase before?",
        "Are you willing to learn Quillmesh?", "Would you be willing to gain experience with Quillmesh?", "Do you live in Springfield?",
        "Quillmesh (yes/no)", "Do you know anyone at Ternbase?", "Did your last team run Ternbase?", "Do you have a Bachelor's degree?",
        "Do you have a Bachelor's degree and 5 years of experience with Python?",
        # Capitals that say nothing, or none, where the posting gives the name.
        "HAVE YOU USED QUILLMESH?", "Have You Used Quillmesh?", "have you used quillmesh?")
# Questions that name nothing a source doesn't have, or only the employer, the job or its town.
PLAIN = ("Are you willing to travel?", "Have you led a team?", "Have you used Python?", "Do you have experience with Python and C++?",
         "Do you have experience with Python? (Yes/No)", "Do you have AT LEAST 5 years of experience with Python?",
         "Are you fluent in English?", "Have you worked for Contoso before?", "Are you familiar with Contoso, Inc.?",
         "Does the Senior Kubernetes Engineer role interest you?", "Do you have experience as a Senior Kubernetes Engineer?",
         "Are you willing to relocate to Duluth?", "Can you commute to Duluth, MN?", "Please select one: Do you know Python?",
         "Do you have experience at a company in the United States?", "Have You Led A Team?", "We are based in Springfield. Do you have experience leading a team?", "Management experience?", "")


def read(answer, question, posting=POSTING, sources=SOURCES, cfg=CFG, company="Contoso, Inc.", location="Duluth, MN"):
    job = {"company": company, "title": TITLE, "location": location}
    return answers._check(answer, {"question": question}, job, cfg, sources, None, posting, called=True)


class SaysYes(unittest.TestCase):
    def test_a_yes_claims_what_the_question_names(self):
        for said in YESES:
            with self.subTest(said):
                errors, _ = read(said, USED)
                self.assertTrue(any("says yes" in error and "Quillmesh" in error for error in errors), errors)

    def test_every_way_of_asking_what_you_have_done_or_know(self):
        for question in CLAIMS:
            with self.subTest(question):
                errors, warnings = read("Yes, for years.", question)
                self.assertEqual(len(errors), 2, errors)
                self.assertIn("a question about Quillmesh, which your sources don't name", errors[0])
                self.assertEqual(errors[1], "Blocked sentence: 'Yes, for years.'")
                self.assertEqual(warnings, [])

    def test_the_error_says_what_to_do(self):
        error = read("Yes. I like robots.", USED)[0][0]
        self.assertIn("Take out the yes", error)
        self.assertIn(answers.LEAVE, error)
        self.assertNotIn("approved-terms", error)

    def test_the_posting_isnt_needed(self):
        for posting in ("", "We build robots."):
            with self.subTest(posting):
                self.assertTrue(read("Yes, for years.", USED, posting=posting)[0])

    def test_where_a_yes_may_be_true_its_worth_a_look(self):
        for question in LOOK:
            with self.subTest(question):
                errors, warnings = read("Yes, I am.", question)
                self.assertEqual(errors, [])
                self.assertEqual(len(warnings), 1, warnings)
                self.assertIn("says yes to a question that names", warnings[0])

    def test_a_question_that_names_nothing_unknown_is_as_it_was(self):
        for question in PLAIN:
            for said in ("Yes.", "Yes, for years.", "I like robots.", "Absolutely."):
                with self.subTest(question, said=said):
                    self.assertEqual(read(said, question), ([], []))

    def test_a_name_your_sources_have_passes(self):
        sources = SOURCES + "\nRan Quillmesh for 2 years.\n"
        for question in CLAIMS[:6]:
            with self.subTest(question):
                self.assertEqual(read("Yes, for years.", question, sources=sources), ([], []))

    def test_an_answer_that_says_no_yes_is_checked_as_it_was(self):
        for said in ("I have built firmware in Python.", "Python, for years. The other is new to me.", "No.", "Not yet.",
                     "Absolutely not.", "I have managed a team of 7.", "Yesterday I managed a team of 7.", "Sure-footed robots are what I like.",
                     "Both teams used Python."):
            with self.subTest(said):
                self.assertEqual(read(said, "Have you used Python or Quillmesh?"), ([], []))

    def test_the_name_in_a_yes_the_facts_rule_out_blocks(self):
        self.assertTrue(read("Yes.", "Have you worked under ISO 26262?")[0])


class AnyCase(unittest.TestCase):
    BLOCKED = ("I have run quillmesh for years.", "quillmesh tuning is my daily work.", "My quillmesh work was daily.",
               "I built quillmesh-based robots.", "I have run QUILLMESH for years.", "I know quillmesh's engine well.",
               "No, I have not used quillmesh.")

    def test_the_name_blocks_in_any_case(self):
        for posting in (POSTING, ""):
            for said in self.BLOCKED:
                with self.subTest(said, posting=posting):
                    errors, _ = read(said, USED, posting=posting)
                    self.assertTrue(any("quillmesh" in error.lower() for error in errors), errors)
                    if "-based" not in said:  # A compound is told what one in capitals is.
                        self.assertNotIn("approved-terms", errors[0])

    def test_the_blocked_sentence_is_shown_as_it_was_written(self):
        errors, _ = read("I like robots. I have run quillmesh for years.", USED)
        self.assertEqual(errors[1:], ["Blocked sentence: 'I have run quillmesh for years.'"])

    def test_a_name_of_two_words_is_read_whole(self):
        question = "Have you used Quill Mesh?"
        self.assertTrue(read("I have run quill mesh for years.", question, posting="")[0])
        self.assertEqual(read("I built robots from wire mesh.", question, posting=""), ([], []))

    def test_only_what_the_question_names_is_read_in_lowercase(self):
        self.assertEqual(read("I have run quillmesh for years.", "Why us?"), ([], []))

    def test_a_question_no_yes_answers_names_it_too(self):
        for question in ("Tell us about your Quillmesh work.", "Which of Python and Quillmesh have you used?", "Your experience with Quillmesh:"):
            with self.subTest(question):
                self.assertTrue(read("I built quillmesh pipelines for robots.", question)[0])

    def test_in_lowercase_a_name_that_no_claim_is_asked_of_is_worth_a_look(self):
        for question, said in (("Do you have a valid Driver's License?", "I have a valid driver's license."),
                               ("Are you comfortable with a Remote role?", "I like remote work."),
                               ("Are you willing to travel to Springfield?", "I am happy to travel to springfield.")):
            with self.subTest(question):
                errors, warnings = read(said, question)
                self.assertEqual(errors, [])
                self.assertIn("Answer uses", warnings[0])
        # A degree is written in lowercase as often as not.
        self.assertEqual(read("I have a bachelor's degree.", "Do you have a Bachelor's degree?"), ([], []))

    def test_a_denial_your_facts_list_still_passes(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "unsupported": [*CFG["guard"]["unsupported"], r"\bQuillmesh\b"]}}
        self.assertEqual(read("I have not used quillmesh.", USED, cfg=cfg)[0], [])

    # A tool named with an everyday word, and honest lines that only use the word.
    WORDS = {"Go": ("I go to the lab daily.", "I like to go over the logs first."), "Rust": ("I like robots with no rust on them.",),
             "Swift": ("I like a swift review.",), "Excel": ("I excel at firmware.",), "Access": ("I gave the team access to the rig.",
                                                                                                   "Access to the rig was slow.")}

    def test_an_everyday_word_in_lowercase_never_blocks(self):
        for name, lines in self.WORDS.items():
            for said in lines:
                with self.subTest(said):
                    errors, warnings = read(said, f"Have you used {name}?")
                    self.assertEqual(errors, [])
                    self.assertEqual(len(warnings), 0 if said.startswith("Access") else 1, warnings)
            with self.subTest(name):
                self.assertTrue(read("Yes, daily.", f"Have you used {name}?")[0])
                self.assertTrue(read(f"I have used {name} for years.", f"Have you used {name}?")[0])

    def test_a_word_the_posting_writes_in_lowercase_is_one(self):
        posting = "We use Flint. Our robots strike flint against steel."
        errors, warnings = read("I like flint.", "Have you used Flint?", posting=posting)
        self.assertEqual(errors, [])
        self.assertIn("flint", warnings[0])
        self.assertTrue(read("I like flint.", "Have you used Flint?", posting="We use Flint.")[0])


class AsBefore(unittest.TestCase):
    def test_the_employers_wordings_keep_their_verdicts(self):
        for question in ("Why us?", USED, "Are you willing to travel to Springfield?"):
            for lines, blocks in ((ALLOWED, False), (REFUSED, True)):
                for said in lines:
                    with self.subTest(said, question=question):
                        self.assertEqual(bool(read(said, question, company=EMPLOYER, posting="Contoso runs its query engine on Kubernetes.")[0]), blocks)

    def test_a_long_answer_reads_in_time_in_step_with_its_length(self):
        def long(times):
            read("I have run quillmesh and " * times, USED)
        support.assert_linear(self, long, 400)

    def test_an_answer_kept_by_an_older_checker_is_drafted_again(self):
        kept = {**checks.source_fingerprints(CFG), checks.CHECKER_KEY: checks.CHECKER_VERSION.replace(checks.CHECKS_VERSION, "20")}
        self.assertEqual(answers.stale({"checked_sources": kept}, CFG), [checks.CHECKER_KEY])


if __name__ == "__main__":
    unittest.main()
