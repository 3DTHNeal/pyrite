"""A pass covers the job's company and title (#782): once either is changed, a draft that still has the old words isn't
ready to send, and only changing the draft settles it."""
import json
import unittest

from support import CFG, WORKSPACE

from pyrite import answers, checks, pipeline, refresh, server, store, workday
from test_build_set import Built

HEAD = "# Alex Rivera\n@ Madison, WI · (555) 010-0142 · alex.rivera@example.com · linkedin.com/in/alex-rivera-example\n\nDear Hiring Manager,\n\n"
BODY = "I am applying for the {title} role at {company}. I write motor-control firmware.\n\nSincerely,\n\nAlex Rivera\n"
RECORD = (WORKSPACE / "profile" / "resume.md").read_text(encoding="utf-8")
TITLE, COMPANY = "Staff Robotics Software Engineer", "Quillmesh Robotics"


class Checked(Built):
    """A job whose draft was checked for its company and title. Holds no tests of its own."""
    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ?, description = 'Robots.' WHERE id = ?", (COMPANY, TITLE, self.job))
        self.write()
        self.pass_it()

    def write(self, title=TITLE, company=COMPANY):
        self.letter.write_text(HEAD + BODY.format(title=title, company=company), encoding="utf-8")

    def rename(self, **fields):
        for name, value in fields.items():
            self.conn.execute(f"UPDATE jobs SET {name} = ? WHERE id = ?", (value, self.job))
        self.conn.commit()

    def changed(self):
        return pipeline.changed_since_check(store.job_dict(self.row()), CFG, store.ROOT)

    def old(self):
        """The old words the page names, on a draft that isn't ready to send for them."""
        job = self.row()
        found = checks.renamed(self.folder, CFG, json.loads(job["check_result"]), job)
        self.assertEqual(self.changed(), checks.renamed_said(found))
        return found


class Renamed(Checked):
    def test_an_old_company_or_title_takes_a_draft_off_ready(self):
        for fields, old in (({"company": "Quillmesh Automation"}, COMPANY), ({"title": "Staff Controls Engineer"}, TITLE)):
            with self.subTest(fields):
                self.rename(company=COMPANY, title=TITLE)
                self.assertEqual(self.changed(), [])
                self.rename(**fields)
                self.assertEqual(len(self.changed()), 1)
                self.assertIn(old, self.changed()[0])
                self.assertEqual(pipeline.ready_to_send(self.conn, CFG), [])
                job = self.row()
                self.assertIn(old, checks.not_covered(self.folder, CFG, job["check_result"], job))
                self.assertIn(old, workday.unchecked(job, CFG))
                self.assertEqual(server._reopen_target(self.conn, job, CFG), "needs_fix")

    def test_what_a_draft_already_says_right_marks_nothing(self):
        kept = [("company", "Quillmesh Robotics, Inc."), ("title", "Sr. Staff Robotics Software Engineer"), ("closes_on", "2030-01-02"),
                ("description", "Robots, and more."), ("location", "Duluth, MN")]
        self.write(title="Senior Staff Robotics Software Engineer")
        self.rename(title="Senior Staff Robotics Software Engineer")
        self.pass_it()
        for name, value in kept:
            with self.subTest(name):
                self.rename(**{name: value})
                self.assertEqual(self.changed(), [])
        # And one that never had the old words.
        self.letter.write_text(HEAD + BODY.replace("the {title} role at {company}", "the role"), encoding="utf-8")
        self.pass_it()
        self.rename(company="Ternbase", title="Controls Lead")
        self.assertEqual(self.changed(), [])

    def test_checking_again_doesnt_settle_it_and_fixing_the_letter_does(self):
        self.rename(company="Ternbase", title="Staff Controls Engineer")
        self.pass_it()
        self.pass_it()
        self.assertEqual(self.old(), [COMPANY, TITLE])
        # Nor does a check that blocks it in between.
        text = self.resume.read_text(encoding="utf-8")
        self.resume.write_text(text + "\n- Led safety certification to ISO 26262.\n", encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.resume.write_text(text, encoding="utf-8")
        self.pass_it()
        self.assertEqual(self.old(), [COMPANY, TITLE])
        self.write(company="Ternbase")
        self.pass_it()
        self.assertEqual(self.old(), [TITLE])
        self.write(company="Ternbase", title="Staff Controls Engineer")
        self.pass_it()
        self.assertEqual(self.changed(), [])
        self.assertEqual(len(pipeline.ready_to_send(self.conn, CFG)), 1)

    def test_a_pass_from_before_is_unknown_not_changed(self):
        found = self.verdict()
        found.pop(checks.NAMED)
        self.rename(company="Ternbase", check_result=json.dumps(found))
        self.assertEqual(self.changed(), [])

    def test_a_name_or_title_on_your_record_counts_only_as_what_you_apply_to(self):
        held = "Senior Firmware Engineer"
        self.assertIn(held, RECORD)
        self.rename(company="Northbridge Robotics", title=held)
        self.write(company="Northbridge Robotics", title=held)
        self.pass_it()
        self.rename(company="Ternbase", title="Staff Controls Engineer")
        self.assertEqual(self.old(), ["Northbridge Robotics", held])
        self.letter.write_text(HEAD + "I am applying for the Staff Controls Engineer role at Ternbase. I was a Senior Firmware Engineer at "
                               "Northbridge Robotics.\n\nSincerely,\n\nAlex Rivera\n", encoding="utf-8")
        self.pass_it()
        self.assertEqual(self.changed(), [])

    def test_the_page_says_which_words_and_what_changes_them(self):
        self.rename(company="Ternbase")
        job = server._enrich(self.row(), CFG, "2026-12-25")
        self.assertIn(COMPANY, job["changed_said"])
        self.assertEqual(job["stale_job"], [COMPANY])


class PutBack(Checked):
    """A letter that comes back after a rewrite says the old name again, whatever the verdicts in between were on."""
    writes = "cover-letter.md"

    def setUp(self):
        super().setUp()
        self.rename(company="Ternbase")
        self.old_letter = self.letter.read_text(encoding="utf-8")
        self.new_letter = HEAD + BODY.format(title=TITLE, company="Ternbase")

    def held(self):
        self.assertEqual(self.letter.read_text(encoding="utf-8"), self.old_letter)
        self.assertEqual(self.old(), [COMPANY])
        self.assertEqual(pipeline.ready_to_send(self.conn, CFG), [])

    def test_a_letter_refresh_that_fails(self):
        bad = self.new_letter.replace("I write", "I led safety certification to ISO 26262. I write")
        for checked_again in (False, True):
            with self.subTest(checked_again=checked_again):
                if checked_again:
                    self.pass_it()
                self.claude(*[bad] * 6)
                self.assertFalse(self.refresh(refresh.LETTER_KIND))
                self.held()

    def test_a_letter_put_back_after_a_new_one_passed(self):
        self.pass_it()
        was = self.row()
        self.write(company="Ternbase")
        self.pass_it()
        self.assertEqual(self.changed(), [])
        self.letter.write_text(self.old_letter, encoding="utf-8")
        pipeline.judge_put_back(self.conn, CFG, self.job, was)
        self.held()
        # By hand, or from History, any number of checks later.
        for _ in range(2):
            self.write(company="Ternbase")
            self.pass_it()
        self.assertEqual(self.changed(), [])
        self.letter.write_text(self.old_letter, encoding="utf-8")
        self.pass_it()
        self.held()

    def test_a_name_put_back_as_it_was_marks_nothing(self):
        self.pass_it()
        self.rename(company=COMPANY)
        self.pass_it()
        self.assertEqual(self.changed(), [])


class Answers(Checked):
    """An answer that names the old company is no longer offered, and is drafted again (#782)."""
    ASKED = "Why us?\nWhat do you like?"

    def shown(self):
        return [(item["ok"], item["answer"]) for item in answers.panel(self.row(), CFG)["questions"]]

    def test_an_answer_to_the_old_company_is_drafted_again(self):
        answers.save_questions(self.conn, self.job, self.ASKED)
        said = [f"I want to join {COMPANY}.", "I like robots."]
        reply = '<answer n="{}">\n{}\n</answer>\n'
        self.claude("".join(reply.format(n, text) for n, text in enumerate(said, 1)))
        answers.begin(self.conn, self.job)
        self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
        self.assertEqual(self.shown(), [(True, said[0]), (True, said[1])])
        self.assertEqual(list(answers.passing(self.folder, CFG, self.row())), ["Why us?", "What do you like?"])
        self.rename(company=f"{COMPANY}, Inc.")
        self.assertEqual(list(answers.passing(self.folder, CFG, self.row())), ["Why us?", "What do you like?"])
        self.rename(company="Ternbase")
        self.assertEqual(self.shown(), [(False, ""), (True, said[1])])
        self.assertIn(COMPANY, answers.panel(self.row(), CFG)["questions"][0]["errors"][0])
        self.assertEqual(answers.passing(self.folder, CFG, self.row()), {"What do you like?": said[1]})
        self.assertNotIn(COMPANY, "\n".join(answers.sheet_lines(self.folder, self.row())))
        before = answers.load(self.folder)
        for asked in (None, self.ASKED):  # As a run with nothing new pasted, and as the page starts it.
            with self.subTest(asked=asked):
                answers._write(self.folder, before, self.row())
                self.claude(reply.format(1, "I want to join Ternbase."))
                answers.begin(self.conn, self.job, asked)
                self.assertTrue(answers.run(self.conn, CFG, self.job, claude="claude"))
                self.assertEqual(self.shown(), [(True, "I want to join Ternbase."), (True, said[1])])

    def test_an_answer_from_before_the_name_was_kept_stands(self):
        items = [{"question": "Why us?", "limit": None, "answer": f"I want to join {COMPANY}.", "ok": True, "errors": [], "warnings": []}]
        answers._write(self.folder, {"questions": items, "checked_sources": checks.source_fingerprints(CFG)}, self.row())
        self.rename(company="Ternbase")
        self.assertEqual(len(answers.passing(self.folder, CFG, self.row())), 1)


class Words(unittest.TestCase):
    """Which of a job's old words a letter still has."""

    def test_the_family(self):
        at = "I am applying for the {} role."
        cases = [
            # old title, new title, what the letter names, whether it still has the old words
            ("Senior Controls Engineer", "Controls Engineer", "Sr. Controls Engineer", True),
            ("Sr Controls Engineer", "Controls Engineer", "Senior Controls Engineer", True),
            ("Controls Engineer", "Senior Controls Engineer", "Senior Controls Engineer", False),
            ("Controls Engineer", "Senior Controls Engineer", "Controls Engineer", True),
            ("Controls Engineer, Conveyors", "Robotics Engineer, Conveyors", "Controls Engineer", True),
            ("Controls Engineer, Conveyors", "Controls Engineer, Arms", "Controls Engineer", False),
            ("Controls Engineer, Conveyors", "Controls Engineer, Arms", "Controls Engineer, Conveyors", True),
            ("Kubernetes", "Platform Engineer", "Kubernetes", True),
        ]
        for old, new, named, still in cases:
            with self.subTest(old=old, new=new, named=named):
                self.assertEqual(bool(checks.old_words({"cover-letter.md": at.format(named)}, [["Contoso", old]], "Contoso", new, RECORD)), still)
        self.assertEqual(checks.old_words({"cover-letter.md": "I run Kubernetes. We target zero faults."}, [["Target", "Kubernetes"]], "Contoso", "SRE", RECORD), [])
        # A word that opens its sentence is no name, and the same word anywhere else is.
        for text, old in (("Indeed, I like robots.", []), ("I read it. Indeed, I like robots.", []), ("I want to join Indeed, and I like robots.", ["Indeed"]),
                          ("Indeed, I like robots. Indeed is why I write.", ["Indeed"])):
            with self.subTest(text):
                self.assertEqual(checks.old_words({"cover-letter.md": text}, [["Indeed", ""]], "Ternbase", "", RECORD), old)
        self.assertEqual(checks.old_words({"cover-letter.md": "Quillmesh\nRobotics is why."}, [["Quillmesh Robotics", ""]], "Quillmesh", "", RECORD),
                         ["Quillmesh Robotics"])


if __name__ == "__main__":
    unittest.main()
