"""An answer names the employer only in a short closed list of wordings, and the job's title only whole (#744).

The list is employer_forms.FORMS and it's closed. When an honest line blocks, the prompt teaches the wording: the list
doesn't grow. ALLOWED and REFUSED hold the lines its rules were agreed on, so a new wording belongs in REFUSED."""
import unittest
import unittest.mock

import support
from support import CFG

from pyrite import answers, checks, employer_forms

EMPLOYER, TITLE = "Contoso", "Senior Kubernetes Engineer"
# The posting as most name themselves and their tools, so a name that only opens a sentence is known as one.
POSTING = "Contoso runs its query engine on Kubernetes."

# Each line alone is an answer that passes.
ALLOWED = (
    "I want to join Contoso because I like robots.",
    "I would like to join Contoso.",
    "I'd like to join Contoso.",
    "I’d like to join Contoso.",
    "I hope to join Contoso.",
    "I want to work at Contoso.",
    "I would like to work for Contoso.",
    "I hope to work\nat Contoso.",
    "The role at Contoso fits my firmware work.",
    "This role at Contoso fits my firmware work.",
    "I read about your role at Contoso.",
    "The Senior Kubernetes Engineer role at Contoso fits my firmware work.",
    "I am interested in the Senior Kubernetes Engineer role.",
    "I decided to apply to Contoso after I read the posting.",
    "Why Contoso? I like robots.",
    "I like robots. Why Contoso is a longer story.",
    "I want to join Contoso's firmware team.",
    "I like robots, and I managed a team of 7 firmware and test engineers.",
    "I also want to join Contoso.",
    "I like robots and want to work at Contoso.",
    "I want to join Contoso, and I like robots.",
    "I want to work at Contoso so I can build robots.",
    "I want to work for Contoso as a firmware engineer.",
    "I want to work for Contoso in Madison.",
    "I hope to join **Contoso**.",
    "- I want to join Contoso\n- I like robots",
    "The role at Contoso is a good fit.",
    "The role at Contoso needs firmware work, which I have done.",
    "The role at Contoso would let me build robots.",
    "The role at Contoso and my firmware work fit.",
    "My firmware work fits the role at Contoso.",
    "I am interested in this role at Contoso because I like robots.",
    "I am excited about the role at Contoso.",
    "After reading about the role at Contoso, I decided to apply.",
    "What draws me to the role at Contoso is the robots.",
    "I read your role at Contoso, and I like robots.",
    "Why Contoso: I like robots.",
    "Why Contoso and why now? I like robots.",
    "The Senior Kubernetes Engineer role at Contoso interests me",
    "Why Contoso? I read about it last year.",
    "Why Contoso? I would run it well.",
    "Why Contoso? I want to work there.",
    "Why Contoso? I built a robot for years.",
)

# Each line alone blocks: a claim, or an honest line outside the list, which is to be reworded.
REFUSED = (
    "I have run Contoso in production for years and tuned its queries.",
    "I have run Contoso in production for years.",
    "I have worked at Contoso for years.",
    "I work at Contoso today and know its engine well.",
    "In my last role at Contoso I tuned the query engine.",
    "I want to join Contoso because I have run Contoso for years.",
    "The role at Contoso fits me, since Contoso has been my daily work.",
    "Contoso tuning is second nature to me.",
    "Contoso pipelines are my daily work.",
    "That is why Contoso was the first tool I learned.",
    "I have had an interest in Contoso since I tuned it in production.",
    "I want to return to Contoso.",
    "I would be glad to be back at Contoso.",
    "At Contoso I tuned the query engine.",
    "Since joining Contoso I have tuned its query engine.",
    "I wanted to join Contoso and did.",
    "I want to join\n\nContoso tuning was my daily work.",
    "I admire what Contoso has built.",
    # A plain no keeps blocking until you say it may pass (#744).
    "I have not used Contoso.",
    "No, I have not used Contoso.",
    "I have no experience with Contoso.",
    "I have not only run Contoso, I tuned it.",
    "I have not used Contoso for less than ten years.",
    "I have never seen Contoso fail, since I ran it for years.",
    # Inside a wording on the list, and yet a claim: what stands right beside the name says so.
    "The role at Contoso I held taught me its engine.",
    "The role at Contoso was mine for three years.",
    "The role at Contoso ended last year.",
    "The role at Contoso has taught me its engine.",
    "This role at Contoso taught me a lot.",
    "The role at Contoso, which I have done for years, suits me.",
    "The role at Contoso, held for three years, suits me.",
    "Your role at Contoso was mine before.",
    "I left the role at Contoso last year.",
    "I learned a lot in the role at Contoso.",
    "I enjoyed the role at Contoso.",
    "The tuning I apply to Contoso cut costs.",
    "I apply to Contoso the tuning I learned.",
    "I learned to apply to Contoso the tuning it needs.",
    "I want to work at Contoso again.",
    "I want to work for Contoso as I did before.",
    "I want to join Contoso\nagain.",
    "I hope to join Contoso tables faster than last year.",
    "I hope to join Contoso-scale tables faster.",
    "I did not want to join Contoso, but I stayed for years.",
    "Why Contoso is my daily tool: it is fast.",
    "Why Contoso is\nmy daily tool is a long story.",
    "Why Contoso fails under load is something I solved in production.",
    "Why Contoso won there is simple: I tuned it.",
    # The sentence right after the question says it of the name (#850).
    "Why Contoso? I ran it for years.",
    "Why Contoso?\nI've used it daily.",
    "Why Contoso? Because I have long worked with it.",
    "Why Contoso? I worked there for years.",
)

# The employer's name in lowercase, after what says you've used it or worked there, and a word that only spells the same.
LOWERCASE = ("I ran contoso for years.", "We used contoso.", "I have worked at contoso for years.", "I've often worked with contoso and robots.")
ONLY_A_WORD = {"Target": ("I set the target for the team.", "I ran target tracking.", "I like a target."), "Indeed": ("I ran it, indeed.",),
               "First": ("I ran first in line.",)}
# A short name that's an ordinary word too, in the same place: likely the word, so it's worth a look and never blocks.
SHORT_WORDS = {"Scale": "I worked at scale for years.", "Launch": "I supported launch and hiring.", "Slack": "I maintained slack in the schedule.",
               "Box, Inc.": "I work with box and crate makers."}

# These pass, and are claims: each says so without the name, or further on. The list isn't grown to catch them.
STILL_PASS = ("Why Contoso? I like robots. I ran it for years.",)

# An employer whose name opens with an ordinary word, or is one, and lines that only open with that word.
ORDINARY = {
    "First Solar": ("First, I managed a team of 7 engineers.", "I like robots. First I built the firmware.", "- First, I like robots."),
    "Our Next Energy": ("Our firmware team had 7 engineers.",),
    "When I Work": ("When I managed a team of 7 engineers, I built robots.", "When I work on robots, I like it."),
    "General Contoso": ("General firmware work is what I like.",),
    "Applied Contoso": ("Applied firmware work is what I like.",),
    "Best Contoso": ("Best of all, I like robots.",),
    "Two Contoso": ("Two teams used the firmware.",),
    "Open Contoso": ("Open firmware is what I like.",),
    "Indeed": ("Indeed, I managed a team of 7 engineers.",),
}

# A skill only the job's title names, blocked as any term your sources don't have.
TITLE_WORDS = (
    "I have run Kubernetes in production for years.",
    "Kubernetes is second nature to me.",
    "The Senior Kubernetes Engineer role fits me, since I have run Kubernetes for years.",
    "I want to join Contoso because I have run Kubernetes for years.",
    "I have not used Kubernetes.",
)


def check(text, company=EMPLOYER, title=TITLE, posting=POSTING, sources=support.SOURCES, kind="answer", cfg=CFG):
    return checks.check_text(text, kind, cfg, sources, company, title, posting=posting)


def errors(text, **about):
    return check(text, **about)[0]


class TheList(unittest.TestCase):
    def test_the_wordings_on_the_list_pass(self):
        for line in ALLOWED:
            with self.subTest(line):
                self.assertEqual(errors(line), [])

    def test_any_other_mention_of_the_employer_blocks(self):
        for line in REFUSED:
            with self.subTest(line):
                found = errors(line)
                self.assertEqual(len(found), 1, found)
                self.assertIn("Answer names Contoso, the employer you're applying to", found[0])

    def test_the_prompt_and_the_error_give_the_list_from_one_place(self):
        found, prompt = errors(REFUSED[0])[0], answers_prompt()
        self.assertNotIn("approved-terms", found)
        self.assertEqual(len(employer_forms.FORMS), 4)
        for shown, *_ in employer_forms.FORMS:
            self.assertIn(shown.format(EMPLOYER), found)
            # The name itself comes from a job board, so the prompt gives it only in a fence.
            self.assertIn(shown.format("[employer]"), prompt)
        self.assertNotIn(EMPLOYER, prompt.split("<untrusted_")[0])
        for left in ("{wordings}", "{leave}"):
            self.assertNotIn(left, prompt)

    def test_every_wording_the_list_shows_passes(self):
        said = [f"I {wish} to {verb} Contoso." for wish in ("want", "would like", "hope") for verb in ("join", "work at", "work for")]
        said += [f"{which} role at Contoso fits my firmware work." for which in ("The", "This", "Your")]
        for line in (*said, "I'd like to join Contoso.", "I decided to apply to Contoso.", "Why Contoso? I like robots."):
            with self.subTest(line):
                self.assertEqual(errors(line), [])

    def test_what_the_list_says_may_follow_the_name_passes(self):
        # Without it, "I want to join Contoso next year" blocks, and the error lists the very words it used.
        after = 'After the name, end the sentence or go on with "and", "because" or "so"'
        self.assertIn(after, errors("I want to join Contoso next year.")[0])
        self.assertIn(after, answers_prompt())
        for start in ("I want to join Contoso", "This role at Contoso", "I decided to apply to Contoso"):
            for rest in (".", " and I like robots.", " because I like robots.", " so I can build robots."):
                with self.subTest(start + rest):
                    self.assertEqual(errors(start + rest), [])

    def test_the_name_in_lowercase_blocks_where_you_say_you_used_it(self):
        for line in LOWERCASE:
            with self.subTest(line):
                found = errors(line)
                self.assertEqual(len(found), 1, found)
                self.assertIn("Answer names contoso, the employer you're applying to", found[0])
        for company, lines in ONLY_A_WORD.items():
            for line in lines:
                with self.subTest(line):
                    self.assertEqual(errors(line, company=company, posting=""), [])

    def test_a_short_name_that_may_be_an_ordinary_word_is_worth_a_look(self):
        for company, line in SHORT_WORDS.items():
            name = company.split(",")[0]
            for posting in ("", f"{name} builds robots."):
                with self.subTest(line, posting=posting):
                    found, warned = check(line, company=company, posting=posting)
                    self.assertEqual(found, [])
                    self.assertEqual([w for w in warned if f"uses {name.lower()}, and the employer you're applying to is {name}" in w], warned)
                    self.assertEqual(len(warned), 1)
                    # With its capital it's the name.
                    self.assertEqual(len(errors(line.replace(name.lower(), name), company=company, posting=posting)), 1)
        # A longer name, or one of more than one word, is no ordinary word.
        for company, line in (("Quillmesh", "I ran quillmesh for years."), ("Scale AI", "I worked at scale ai for years.")):
            with self.subTest(line):
                self.assertEqual(len(errors(line, company=company, posting="")), 1)
        # Nor is it a finding where your sources use the word.
        self.assertEqual(check(SHORT_WORDS["Scale"], company="Scale", posting="", sources=support.SOURCES + "\nBuilt pumps at scale.\n"), ([], []))

    def test_what_the_list_cant_catch_is_known(self):
        for line in STILL_PASS:
            with self.subTest(line):
                self.assertEqual(errors(line), [])

    def test_a_long_answer_reads_in_time_in_step_with_its_length(self):
        def read(times):
            text = "I want to join Contoso because I like robots. Why Contoso is a long story and " * times
            employer_forms.named(employer_forms.clear(text, EMPLOYER), EMPLOYER, EMPLOYER, "", set())
        support.assert_linear(self, read, 400)

    def test_a_name_with_no_posting_to_read_it_in_blocks_too(self):
        for line in ("Contoso pipelines are my daily work.", "Kubernetes is second nature to me."):
            with self.subTest(line):
                self.assertEqual(len(errors(line, posting="")), 1)


class TheTitle(unittest.TestCase):
    def test_a_skill_only_the_title_names_blocks(self):
        for line in TITLE_WORDS:
            with self.subTest(line):
                found = errors(line)
                self.assertEqual(len(found), 1, found)
                self.assertIn("Kubernetes", found[0])
                self.assertIn(f"The job's title may be named only whole: '{TITLE}'.", found[0])

    def test_a_title_that_names_no_job_is_set_aside_only_before_role(self):
        # "Kubernetes" alone as a job's title would otherwise let any claim of it by.
        self.assertEqual(errors("I want the Kubernetes role at Contoso.", title="Kubernetes"), [])
        self.assertTrue(errors("I have run Kubernetes for years.", title="Kubernetes"))
        for line in ("The Kubernetes role fits me.", "This Kubernetes role fits me.", "I read about your Kubernetes role."):
            with self.subTest(line):
                self.assertEqual(errors(line, title="Kubernetes"), [])
        # One of your own, or no one's, is a claim (#850).
        for line in ("In my Kubernetes role I ran clusters.", "In a Kubernetes role I ran clusters.", "In our Kubernetes role I ran clusters."):
            with self.subTest(line):
                self.assertEqual(len(errors(line, title="Kubernetes")), 1)

    def test_a_source_that_names_the_skill_or_the_employer_clears_it(self):
        sources = support.SOURCES + "\nRan Kubernetes and Contoso for 2 years.\n"
        for line in ("I have run Kubernetes in production for years.", "I have run Contoso in production for years.",
                     "Contoso pipelines are my daily work."):
            with self.subTest(line):
                self.assertEqual(errors(line, sources=sources), [])

    def test_a_no_the_fact_bank_lists_under_unsupported_still_passes(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "unsupported": [*CFG["guard"]["unsupported"], r"\bKubernetes\b"]}}
        self.assertEqual(errors("I have not used Kubernetes.", cfg=cfg), [])
        self.assertTrue(errors("I have run Kubernetes for years.", cfg=cfg))


class NamesOfEveryShape(unittest.TestCase):
    PASS, BLOCK = "I want to join {}.", "I have run {} for years."

    def test_a_name_reads_whole_or_cut_short(self):
        for company, said in (("Contoso, Inc.", "Contoso"), ("Contoso, Inc.", "Contoso, Inc"), ("Contoso Data Ltd", "Contoso Data"),
                              ("Contoso Data Ltd", "Contoso"), ("3M", "3M"), ("contoso", "contoso"), ("The Contoso Group", "Contoso Group"), ("The Contoso Group", "the Contoso Group"), ("Contoso (UK)", "Contoso"),
                              ("Contoso of the Northern and Southern Isles Trust", "Contoso of the Northern")):
            with self.subTest(company=company, said=said):
                self.assertEqual(errors(self.PASS.format(said), company=company), [])
                found = errors(self.BLOCK.format(said), company=company, posting="")
                self.assertEqual(len(found), 1, found)
                self.assertIn("the employer you're applying to", found[0])

    def test_either_apostrophe_spells_the_name(self):
        for written in ("Marlow's Contoso", "O'Contoso", "Contoso Farmers' Trust"):
            for company, said in ((written, written.replace("'", "’")), (written.replace("'", "’"), written)):
                with self.subTest(company=company, said=said):
                    self.assertEqual(errors(self.PASS.format(said), company=company, posting=""), [])
                    found = errors(self.BLOCK.format(said), company=company, posting="")
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(f"Answer names {said}, the employer you're applying to", found[0])
                    # A source that names it clears it, whichever of the two it's typed with.
                    self.assertEqual(errors(self.BLOCK.format(said), company=company, posting="",
                                            sources=f"{support.SOURCES}\nRan {company} for 2 years.\n"), [])

    def test_a_name_of_words_the_sources_use_blocks_whole(self):
        # Both words are in the sources, and no one there names an employer called that.
        company = "Robot Firmware"
        self.assertEqual(errors(self.PASS.format(company), company=company), [])
        self.assertEqual(len(errors(self.BLOCK.format(company), company=company)), 1)
        self.assertEqual(errors("I like robot firmware.", company=company), [])

    def test_an_ordinary_word_that_opens_a_sentence_is_no_name(self):
        for company, lines in ORDINARY.items():
            for posting in ("", f"{company} builds robots. At {company} we like firmware."):
                for line in lines:
                    with self.subTest(line, company=company, posting=posting):
                        self.assertEqual(errors(line, company=company, posting=posting), [])

    def test_and_the_name_itself_still_blocks(self):
        for company in ORDINARY:
            first = company.split()[0]
            # Whole, and cut to its first word anywhere but at the head of a sentence.
            for line in (f"I have run {company} for years.", f"{company} tuning is second nature to me.", f"I have run {first} for years."):
                with self.subTest(line, company=company):
                    self.assertTrue(errors(line, company=company, posting=""))
        # The word that opens the sentence hides nothing after it.
        self.assertTrue(errors("Our Kubernetes cluster had 7 engineers.", company="Our Next Energy", title="", posting=""))

    def test_no_employer_or_title_is_as_before(self):
        self.assertEqual(errors("I managed a team of 7 firmware and test engineers.", company="", title=""), [])

    def test_a_letter_and_a_resume_are_as_before(self):
        # The letter's rule moves with #751.
        found, warnings = checks.check_text("I have run Kubernetes at Contoso.", "letter", CFG, support.SOURCES, EMPLOYER, TITLE)
        self.assertFalse([line for line in [*found, *warnings] if "Kubernetes" in line or "employer you're" in line])


def answers_prompt():
    job = {"title": TITLE, "company": EMPLOYER, "url": "", "location": "", "description": POSTING, "app_folder": ""}
    with unittest.mock.patch.object(answers.claude_code, "files_section", return_value=""), \
            unittest.mock.patch.object(answers.claude_code, "job_line", return_value=""):
        return answers.prompt(job, "applications/none", [(1, {"question": "Why us?"})], {}, CFG)


if __name__ == "__main__":
    unittest.main()
