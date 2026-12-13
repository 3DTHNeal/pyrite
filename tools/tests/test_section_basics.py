"""Name and contact: the name and contact line, written everywhere they appear."""
import shutil
import tomllib
import unittest.mock as mock

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, steps, store, tomledit

lf = support.lf


class Basics(support.ProfileSection):
    """Name and contact, drafted from the example's profile as the page sends it."""

    def test_name_and_contact_go_everywhere_they_appear(self):
        parts = [p["text"] for p in self.view["contact_parts"]["parts"]]
        parts[2] = "alex@rivera.example"
        result = self.draft("basics", {"name": "Alex Q. Rivera", "contact": parts, "paper": "a4"})
        self.assertEqual(set(result["changes"]), {"config", "facts", "resume", "letter"})
        line = "Madison, WI · (555) 010-0142 · alex@rivera.example · linkedin.com/in/alex-rivera-example"
        self.assertIn(f"\n{line}\n", lf(result, "facts"))
        for key in ("resume", "letter"):
            self.assertIn("# Alex Q. Rivera\n", lf(result, key))
            self.assertIn(f"@ {line}\n", lf(result, key))
        config = tomllib.loads(lf(result, "config"))
        self.assertEqual((config["candidate"]["name"], config["documents"]["paper"]), ("Alex Q. Rivera", "a4"))
        self.assertEqual(result["code"], [])

    def test_a_name_change_signs_the_master_letter_with_the_new_name(self):
        # Only the "# Name" line changed, so every letter signed with the old name (#387).
        result = self.draft("basics", {"name": "Alex Q. Rivera"})
        letter = lf(result, "letter")
        self.assertTrue(letter.rstrip().endswith("Sincerely,\n\nAlex Q. Rivera"), letter[-80:])
        self.assertNotIn("\nAlex Rivera\n", letter + "\n")
        self.assertTrue(any("sign-off" in note for note in result["notes"]), result["notes"])

    def test_a_name_change_names_the_drafts_that_still_open_with_the_old_name(self):
        # Check again doesn't change a draft, so one that opens with the old name can't pass until it's edited or
        # drafted again, and saving says so (#364). A draft that's been sent is a record, and isn't named.
        for folder in ("2026-11-draft", "2026-11-sent"):
            (self.root / "applications" / folder).mkdir(parents=True)
            shutil.copy(self.root / "profile" / "resume.md", self.root / "applications" / folder / "resume.md")
        (self.root / "applications" / "2026-11-sent" / "sent").mkdir()
        (self.root / "applications" / "2026-11-sent" / "sent" / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")
        result = self.draft("basics", {"name": "Alex Q. Rivera"})
        note = next((note for note in result["notes"] if "2026-11-draft" in note), None)
        self.assertIsNotNone(note, result["notes"])
        self.assertIn("“# Alex Rivera”", note)
        self.assertIn("Check again", note)
        self.assertFalse([note for note in result["notes"] if "2026-11-sent" in note], result["notes"])

    def test_a_contact_change_names_the_drafts_that_keep_the_old_contact_line(self):
        # Saving a new phone number said nothing, and then Check again could only fail each draft with the old contact
        # line, as it does one with the old name (#429). A sent draft is a record, and isn't named.
        for folder in ("2026-11-draft", "2026-11-sent", "2026-11-other"):
            (self.root / "applications" / folder).mkdir(parents=True)
            shutil.copy(self.root / "profile" / "resume.md", self.root / "applications" / folder / "resume.md")
        (self.root / "applications" / "2026-11-sent" / "sent").mkdir()
        (self.root / "applications" / "2026-11-sent" / "sent" / "resume.md").write_text("# Alex Rivera\n", encoding="utf-8")
        parts = [p["text"] for p in self.view["contact_parts"]["parts"]]
        parts[1] = "(555) 010-0143"
        result = self.draft("basics", {"contact": parts})
        note = next((note for note in result["notes"] if "2026-11-draft" in note), None)
        self.assertIsNotNone(note, result["notes"])
        self.assertIn("2 drafts you haven't sent still have “@ Madison, WI · (555) 010-0142 · alex.rivera@example.com · "
                      "linkedin.com/in/alex-rivera-example”", note)
        self.assertIn("Check again", note)
        self.assertNotIn("2026-11-sent", note)
        # One whose contact line was already something else isn't this change's doing, but it can't pass either.
        other = self.root / "applications" / "2026-11-other" / "resume.md"
        other.write_text(other.read_text(encoding="utf-8").replace("(555) 010-0142", "(555) 010-0199"), encoding="utf-8")
        note = next(note for note in self.draft("basics", {"contact": parts})["notes"] if "2026-11-draft" in note)
        self.assertIn("other than “@ Madison, WI · (555) 010-0143 ·", note)
        self.assertIn("2026-11-other", note)
        # The name alone changing says nothing about contact lines.
        result = self.draft("basics", {"name": "Alex Q. Rivera"})
        self.assertFalse([note for note in result["notes"] if "contact line" in note and "2026-11" in note], result["notes"])

    def letter_ending(self, ending):
        path = self.root / "profile" / "cover-letter.md"
        text = (store.EXAMPLE_ROOT / "profile" / "cover-letter.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertTrue(text.rstrip().endswith("Sincerely,\n\nAlex Rivera"), text[-60:])
        path.write_text(text.rstrip()[:-len("Sincerely,\n\nAlex Rivera")] + ending + "\n", encoding="utf-8")
        self.load()

    def test_a_name_change_renames_the_signature_after_any_closing(self):
        # Only a few sign-offs were known, so "Many thanks," kept the old name, with no note (#409).
        for closing in ("Many thanks,", "Looking forward to meeting you,", "Gratefully,"):
            with self.subTest(closing):
                self.letter_ending(f"{closing}\n\nAlex Rivera.")
                result = self.draft("basics", {"name": "Alex Reyes"})
                self.assertTrue(lf(result, "letter").rstrip().endswith(f"{closing}\n\nAlex Reyes."), lf(result, "letter")[-60:])
                self.assertTrue(any("sign-off" in note for note in result["notes"]), result["notes"])

    def test_a_signature_this_section_cant_change_is_noted(self):
        self.letter_ending("Many thanks,\n\nA. Rivera")
        result = self.draft("basics", {"name": "Alex Reyes"})
        self.assertTrue(lf(result, "letter").rstrip().endswith("A. Rivera"))
        self.assertTrue(any("signs off as “A. Rivera”" in note for note in result["notes"]), result["notes"])
        # One that's still a form of the new name isn't.
        result = self.draft("basics", {"name": "Alex Jordan Rivera"})
        self.assertFalse([note for note in result["notes"] if "signs off" in note], result["notes"])

    def test_a_name_change_names_the_jobs_whose_drafts_keep_the_old_name_and_what_to_change(self):
        # The note named folders, and only the "# Name" line, so a letter's sign-off then failed Check again (#383, #409).
        db = self.root / "data" / "pyrite.db"
        conn = store.connect(db)
        self.addCleanup(conn.close)
        for folder, company, title, letter in (("2026-11-lumen", "Lumen Grove", "Senior Data Engineer", "# Alex Reyes\n\nHi.\n\nMany thanks,\nAlex Rivera\n"),
                                               ("2026-11-orbit", "Orbit Labs", "Staff Engineer", None)):
            (self.root / "applications" / folder).mkdir(parents=True)
            resume = (self.root / "profile" / "resume.md").read_text(encoding="utf-8")
            if letter:
                resume = resume.replace("# Alex Rivera", "# Alex Reyes")
                (self.root / "applications" / folder / "cover-letter.md").write_text(letter, encoding="utf-8")
            (self.root / "applications" / folder / "resume.md").write_text(resume, encoding="utf-8")
            ts = store.now()
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, first_seen, last_seen, status, status_changed_at,"
                         " app_folder) VALUES ('greenhouse:x', ?, ?, ?, ?, ?, 'ready', ?, ?)",
                         (folder, company, title, ts, ts, ts, f"applications/{folder}"))
        conn.commit()
        with mock.patch.object(store, "DB_PATH", db):
            result = self.draft("basics", {"name": "Alex Reyes"})
        note = next((note for note in result["notes"] if "haven't sent" in note), None)
        self.assertIsNotNone(note, result["notes"])
        self.assertIn("Lumen Grove: Senior Data Engineer", note)
        self.assertIn("Orbit Labs: Staff Engineer", note)
        self.assertNotIn("2026-11-", note)
        self.assertIn("sign-off", note)

    def test_the_contact_line_is_split_into_parts_by_kind(self):
        kinds = [p["kind"] for p in self.view["contact_parts"]["parts"]]
        self.assertEqual(kinds, ["place", "phone", "email", "link"])
        self.assertEqual(self.view["contact_parts"]["checked_in"], "profile/resume.md")

    def test_a_contact_line_checked_elsewhere_is_named(self):
        (self.root / "applications" / "model").mkdir(parents=True)
        shutil.copy(self.root / "profile" / "resume.md", self.root / "applications" / "model" / "resume.md")
        config = tomledit.edit_list(profile.read("config"), "guard", "approved_sources",
                                    remove=["profile/resume.md", "profile/cover-letter.md"],
                                    add=["applications/model/resume.md"])
        (self.root / "profile" / "search.toml").write_bytes(config.encode())
        self.view = {**profile.view(), **steps.view()}
        result = self.draft("basics", {"contact": ["Springfield"]})
        self.assertTrue(any("applications/model/resume.md" in note for note in result["notes"]), result["notes"])

    def test_what_cant_go_on_the_contact_line_is_refused(self):
        for edits, message in (({"name": " "}, "can't be empty"), ({"contact": ["a · b"]}, "split it in two"),
                               ({"contact": [""]}, "at least one"), ({"paper": "legal"}, "Letter or A4"),
                               ({"name": "Two\nlines"}, "line break")):
            with self.assertRaises(ValueError) as caught:
                self.draft("basics", edits)
            self.assertIn(message, str(caught.exception))
