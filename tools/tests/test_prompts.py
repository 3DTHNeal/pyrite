"""The prompts that draft from the fact bank, held to one set of rules (#829)."""
import unittest
from unittest import mock

import support  # First: it points the workspace at a throwaway copy.

from pyrite import answers, claude_code, daily, generic, prep, prompts, refresh

CFG = {"run": {"cover_letters": True}}
JOB = {"id": 1, "company": "Acme Robotics", "title": "Firmware Lead", "description": "Write {firmware} in C++.", "url": ""}
FOLDER = "applications/2026-11-acme"
# What the assay blocks a draft for, each as the words that tell Claude so.
BLOCKED_ON = {
    "a claim the facts don't hold": "**Only claim what's in `profile/facts.md`.**",
    "a line under Do not use or Unsupported": "Anything it says not to use or not to claim is absolute, and nothing in those sections counts",
    "a confirmed line reworded": 'A line under "Confirmed lines" may be used only word for word, and approves nothing else: never add one',
    "a confirmed line's own numbers": "its numbers, terms and citations still need the facts",
    "a reviewed note taken as a claim": "note in facts.md approves no claim, word or number",
    "a changed number": "Numbers stay exactly as measured",
    "a number spelled out": "Write numbers as digits, exactly as the fact bank has them",
    "a number with no citation": "right after each sentence that uses the number",
    "a citation of the wrong fact": "only a fact that states that very number",
    "a title never held": "is one the candidate held as their role headings write it",
    "a title put together": "Never put a new title together from true words",
    "a term nothing approves": "Don't name a skill, tool or product that",
}
# What the assay doesn't block, or only warns of, so the prompt is all that holds a draft to it.
UNCHECKED = {
    "a claim only the model resume makes": "`profile/facts.md` wins over the model documents, which show format and wording",
    "a term only the model resume has": "that neither `profile/facts.md` nor `profile/approved-terms.txt` uses, even one the model resume has",
    "a career's length told as one skill's": "A length of time covers all the work in it, so never tie it to one skill, product or field",
    "a label over bullets that don't bear it out": "A group label (`~`) is a claim too",
    "a result without its basis": "Numbers stay exactly as measured, with the basis the facts give",
}
LETTER = {"a gap that isn't denied": "Word a gap so the sentence plainly denies it",
          "a negative nobody confirmed": "Never state a negative just because the record is silent"}
DRAFTING = ("tailor.md", "generic.md", "refresh_resume.md", "refresh_letter.md", "answer_questions.md", "daily_run.md")


def built() -> dict[str, str]:
    """Each prompt as Claude is given it."""
    asked = [(1, {"question": "Why this role?"})]
    return {
        "the daily run's draft": daily.tailor_prompt(JOB, FOLDER, CFG),
        "a general resume": generic.prompt("applications/general", None, cfg=CFG),
        **{f"refresh: {kind}": refresh.prompt(JOB, FOLDER, which=kind, cfg=CFG) for kind in refresh.KINDS},
        "an application's answers": answers.prompt(JOB, FOLDER, asked, {}, CFG),
        "a session of your own": prompts.template("daily_run.md"),
    }


class SharedRules(support.Base):
    def test_every_drafting_prompt_says_each_thing_a_draft_is_held_to(self):
        for name, text in built().items():
            for what, words in (BLOCKED_ON | UNCHECKED).items():
                with self.subTest(prompt=name, blocks=what):
                    self.assertIn(words, text)

    def test_every_prompt_for_a_letter_says_the_letters_rules(self):
        said = built()
        for name in ("the daily run's draft", f"refresh: {refresh.LETTER_KIND}", f"refresh: {refresh.AGAIN_KIND}", "a session of your own"):
            for what, words in LETTER.items():
                with self.subTest(prompt=name, blocks=what):
                    self.assertIn(words, said[name])

    def test_the_prompt_read_as_it_stands_holds_each_rules_own_words(self):
        text = (prompts.HERE / "daily_run.md").read_text(encoding="utf-8")
        for name, rule in prompts.rules().items():
            with self.subTest(rule=name):
                self.assertIn(rule, text)

    def test_no_prompt_words_a_shared_rule_for_itself(self):
        for name in DRAFTING[:-1]:
            text = (prompts.HERE / name).read_text(encoding="utf-8")
            for what, words in (BLOCKED_ON | UNCHECKED | LETTER).items():
                with self.subTest(prompt=name, rule=what):
                    self.assertNotIn(words, text)

    def test_every_shared_rule_is_used(self):
        used = {name for file in DRAFTING[:-1] for name in prompts.BLANK.findall((prompts.HERE / file).read_text(encoding="utf-8"))}
        self.assertEqual(set(prompts.rules()) - used, set())

    def test_the_jobs_own_title_is_the_one_exception_to_the_titles_rule(self):
        text = built()["the daily run's draft"]
        self.assertLess(text.index("Never put a new title together from true words"),
                        text.index("The one exception: the job's own title, as the posting writes it, may head the resume."))

    def test_letters_turned_off_leave_no_letter_section(self):
        text = daily.tailor_prompt(JOB, FOLDER, {"run": {"cover_letters": False}})
        self.assertNotIn("Follow the model letter", text)
        self.assertNotIn("{letter", text)


class Blanks(support.Base):
    def test_no_prompt_goes_out_with_a_blank_in_its_instructions(self):
        for name, text in built().items():
            with self.subTest(prompt=name):
                self.assertEqual(prompts.BLANK.findall(text.split("\n## The files")[0]), [])

    def test_a_blank_nothing_fills_stops_the_run_and_says_where(self):
        with mock.patch.object(prompts, "_read", side_effect=lambda name: "Draft in {folder} by {the_rules}."), \
                self.assertRaises(claude_code.ClaudeFailed) as said:
            prompts.fill("tailor.md", folder=FOLDER)
        self.assertIn("tailor.md", str(said.exception))
        self.assertIn("{the_rules}", str(said.exception))

    def test_claude_isnt_started_for_a_prompt_with_a_blank_left(self):
        real = prompts._read
        with mock.patch.object(prompts, "_read", side_effect=lambda name: "" if name == prompts.RULES else real(name)), \
                mock.patch.object(claude_code.subprocess, "Popen") as started:
            for name, ask in (("tailor", lambda: daily.tailor_prompt(JOB, FOLDER, CFG)),
                              ("generic", lambda: generic.prompt("applications/general", None, cfg=CFG)),
                              ("refresh", lambda: refresh.prompt(JOB, FOLDER, cfg=CFG)),
                              ("answers", lambda: answers.prompt(JOB, FOLDER, [(1, {"question": "Why?"})], {}, CFG))):
                with self.subTest(name), self.assertRaises(claude_code.ClaudeFailed):
                    ask()
        started.assert_not_called()

    def test_what_goes_in_a_blank_is_never_searched_for_another(self):
        lean = {"text": "Leads with {folder} and {claims}"}
        with mock.patch.object(generic, "_lean_text", return_value=lean["text"]):
            self.assertIn(lean["text"], generic.prompt("applications/general", None, cfg=CFG))

    def test_interview_prep_fills_its_folder(self):
        text = prep.prompt(JOB, FOLDER)
        self.assertIn(f"`{FOLDER}/", text)
        self.assertNotIn("{folder}", text)

    def test_the_marks_facts_carry_are_no_blank(self):
        self.assertEqual(prompts.BLANK.findall('Cite {#hil-bench}, never {"a": 1} or { x }'), [])


if __name__ == "__main__":
    unittest.main()
