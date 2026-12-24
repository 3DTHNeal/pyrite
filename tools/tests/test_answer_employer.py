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
    # A plain no keeps blocking until the owner says it may pass (#744).
    "I have not used Contoso.",
    "No, I have not used Contoso.",
    "I have no experience with Contoso.",
    "I have not only run Contoso, I tuned it.",
    "I have not used Contoso for less than ten years.",
    "I have never seen Contoso fail, since I ran it for years.",
)

# A skill only the job's title names, blocked as any term your sources don't have.
TITLE_WORDS = (
    "I have run Kubernetes in production for years.",
    "Kubernetes is second nature to me.",
    "The Senior Kubernetes Engineer role fits me, since I have run Kubernetes for years.",
    "I want to join Contoso because I have run Kubernetes for years.",
    "I have not used Kubernetes.",
)


def errors(text, company=EMPLOYER, title=TITLE, posting=POSTING, sources=support.SOURCES, kind="answer", cfg=CFG):
    return checks.check_text(text, kind, cfg, sources, company, title, posting=posting)[0]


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
        for shown, _ in employer_forms.FORMS:
            self.assertIn(shown.format(EMPLOYER), found)
            # The name itself comes from a job board, so the prompt gives it only in a fence.
            self.assertIn(shown.format("[employer]"), prompt)
        self.assertNotIn(EMPLOYER, prompt.split("<untrusted_")[0])
        for left in ("{wordings}", "{leave}"):
            self.assertNotIn(left, prompt)

    def test_every_wording_the_list_shows_passes(self):
        said = [f"I {wish} to {verb} Contoso." for wish in ("want", "would like", "hope") for verb in ("join", "work at", "work for")]
        said += [f"{which} role at Contoso fits my firmware work." for which in ("The", "This", "Your")]
        for line in (*said, "I decided to apply to Contoso.", "Why Contoso? I like robots."):
            with self.subTest(line):
                self.assertEqual(errors(line), [])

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

    def test_a_name_of_words_the_sources_use_blocks_whole(self):
        # Both words are in the sources, and no one there names an employer called that.
        company = "Robot Firmware"
        self.assertEqual(errors(self.PASS.format(company), company=company), [])
        self.assertEqual(len(errors(self.BLOCK.format(company), company=company)), 1)
        self.assertEqual(errors("I like robot firmware.", company=company), [])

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
