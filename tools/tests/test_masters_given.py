"""A workspace whose run notes name no model documents, as a new one's do: each run that writes for an application is given the master
resume and letter, whose headings its draft is held to. One that names its own is given those alone."""
import shutil
import tempfile
import unittest
from pathlib import Path

from support import CFG, MODEL, ClaudeRun

from pyrite import answers, claude_code, daily, generic, prep, refresh, store, workspace

NOTES = "profile/run-notes.md"
HEADINGS = "### Quillmesh Supply | 2014 – Present\n#### Receiving Clerk | | 2014 – 2018\n"


class Given(ClaudeRun):
    def setUp(self):
        super().setUp()
        shutil.copy(workspace.BLANK / "run-notes.md", self.root / NOTES)
        (self.root / "profile" / "resume.md").write_text(f"# Jordan Ellis\n## Experience\n{HEADINGS}", encoding="utf-8")
        (self.root / "profile" / "cover-letter.md").write_text("# Jordan Ellis\n\nDear Contoso team,\n", encoding="utf-8")

    def prompts(self):
        """Each run's prompt: the first is every try's, since a retry and a polish are built by the same function."""
        job = store.get_job(self.conn, self.job)
        return {"tailor": daily.tailor_prompt(job, self.rel, CFG), "polish": daily.tailor_prompt(job, self.rel, CFG, polish="- x"),
                **{which: refresh.prompt(job, self.rel, which=which, cfg=CFG) for which in refresh.KINDS},
                "generic": generic.prompt("applications/generic/one", None, cfg=CFG), "answers": answers.prompt(job, self.rel, [(1, {"question": "Why?"})], {}, CFG)}

    def carries(self, text):
        """The files a prompt carries that no draft of this job's is, the posting and the profile's three aside."""
        return [path for path in (line[5:-1] for line in text.splitlines() if line.startswith("### `"))
                if path not in claude_code.PROFILE_FILES and not path.startswith((self.rel, "applications/generic/"))]

    def test_every_writing_run_has_the_masters(self):
        for run, text in self.prompts().items():
            with self.subTest(run):
                self.assertEqual(self.carries(text), ["profile/resume.md", "profile/cover-letter.md"])
                self.assertIn(HEADINGS, text)
                self.assertIn("Dear Contoso team", text)
                self.assertIn("start from the candidate's own masters: `profile/resume.md` and `profile/cover-letter.md`.", text)

    def test_a_brief_is_no_draft_and_goes_without(self):
        self.assertEqual(self.carries(prep.prompt(store.get_job(self.conn, self.job), self.rel)), [])

    def test_one_that_names_its_own_is_given_those_alone(self):
        for said in (f"- **Model documents:** `applications/{MODEL.name}/`", f"- **Model documents:** `applications/{MODEL.name}/resume.md`"):
            (self.root / NOTES).write_text(said, encoding="utf-8")
            named = claude_code.model_documents(self.root)
            self.assertTrue(named)
            for run, text in self.prompts().items():
                with self.subTest(run=run, said=said):
                    self.assertEqual(self.carries(text), named)
                    self.assertIn("Any file that isn't here doesn't exist.\n\n### `profile/facts.md`", text)

    def test_one_whose_documents_are_gone_names_none(self):
        (self.root / NOTES).write_text("- **Model documents:** `applications/2025-01-gone/`", encoding="utf-8")
        self.assertEqual(self.carries(self.prompts()["tailor"]), ["profile/resume.md", "profile/cover-letter.md"])

    def test_the_resume_is_the_one_headings_are_held_to(self):
        (self.root / "applications" / "master.md").write_text(HEADINGS, encoding="utf-8")
        rules = self.root / "profile" / "search.toml"
        rules.write_text(rules.read_text(encoding="utf-8").replace("heading_source = 'profile/resume.md'", "heading_source = 'applications/master.md'"),
                         encoding="utf-8")
        self.assertEqual(self.carries(self.prompts()["tailor"]), ["applications/master.md", "profile/cover-letter.md"])

    def test_a_form_with_nothing_of_yours_in_it_is_left_out(self):
        shutil.copy(workspace.BLANK / "cover-letter.md", self.root / "profile")
        text = self.prompts()["tailor"]
        self.assertEqual(self.carries(text), ["profile/resume.md"])
        self.assertIn("own masters: `profile/resume.md`. Where", text)
        shutil.copy(workspace.BLANK / "resume.md", self.root / "profile")
        text = self.prompts()["tailor"]
        self.assertEqual(self.carries(text), [])
        self.assertNotIn("own masters", text)

    def test_a_new_workspaces_own_forms_are_left_out(self):
        # `pyrite init` writes your name in them, so they aren't the forms word for word, and still hold nothing.
        new = Path(self.enterContext(tempfile.TemporaryDirectory())) / "new"
        workspace.create(str(new), "Jordan Ellis", blank=True)
        for name in ("resume.md", "cover-letter.md"):
            shutil.copy(new / "profile" / name, self.root / "profile")
            self.assertIn("# Jordan Ellis", (self.root / "profile" / name).read_text(encoding="utf-8"))
        text = self.prompts()["tailor"]
        self.assertEqual(self.carries(text), [])
        self.assertNotIn("own masters", text)


if __name__ == "__main__":
    unittest.main()
