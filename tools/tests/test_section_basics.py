"""Name and contact: the name and contact line, written everywhere they appear."""
import shutil
import tomllib

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, steps, tomledit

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
