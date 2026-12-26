"""Master resume: the master resume and letter a block at a time, and a blank workspace's contact lines."""
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import doctor, profile, steps, store, workspace

lf = support.lf


class Masters(support.ProfileSection):
    """Master resume, drafted from the example's profile as the page sends it."""

    def test_the_master_is_read_a_block_at_a_time(self):
        blocks = self.view["master_blocks"]["resume"]["blocks"]
        self.assertEqual([b["heading"] for b in blocks[:3]], ["Summary", "Skills", "Experience"])
        self.assertTrue(self.view["master_blocks"]["letter"]["body"].startswith("Dear Hiring Manager,"))

    def test_a_block_and_the_headline_change_and_the_headings_stay(self):
        blocks = self.view["master_blocks"]["resume"]["blocks"]
        summary = next(b for b in blocks if b["heading"] == "Summary")
        result = self.draft("masters", {"resume": {"headline": "Principal Firmware Engineer",
                                                   "blocks": [{"line": summary["line"], "text": "Builds robot firmware.\n"}]}})
        resume = lf(result, "resume")
        self.assertIn("# Alex Rivera\n= Principal Firmware Engineer\n@ ", resume)
        self.assertIn("## Summary\nBuilds robot firmware.\n\n## Skills\n", resume)
        self.assertEqual(result["preview"]["resume"]["errors"], [])

    def test_the_letter_body_changes_under_the_name_and_contact(self):
        body = self.view["master_blocks"]["letter"]["body"].replace("Dear Hiring Manager,", "Dear hiring team,")
        letter = lf(self.draft("masters", {"letter": {"body": body}}), "letter")
        self.assertTrue(letter.startswith("# Alex Rivera\n@ Madison, WI"))
        self.assertIn("\n\nDear hiring team,\n", letter)

    def test_the_fact_check_runs_on_the_draft(self):
        summary = next(b for b in self.view["master_blocks"]["resume"]["blocks"] if b["heading"] == "Summary")
        result = self.draft("masters", {"resume": {"blocks": [{"line": summary["line"], "text": summary["text"] + " Led the Bluebird launch. Cut boot time by 77%."}]}})
        checked = result["preview"]["resume"]
        self.assertTrue(any("Bluebird" in error for error in checked["errors"]), checked)
        self.assertTrue(any("77%" in only for only in checked["only_here"]), checked)

    def test_a_month_that_has_passed_is_said_first_and_once(self):
        # Every draft copies the line from here, so this is where to change it (#880).
        school = next(b for b in self.view["master_blocks"]["resume"]["blocks"] if b["heading"] == "Education")
        text = school["text"] + "\n- M.S., Iowa State University, expected June 2020"
        checked = self.draft("masters", {"resume": {"blocks": [{"line": school["line"], "text": text}]}})["preview"]["resume"]
        self.assertIn("Resume says 'expected June 2020' in 'M.S., Iowa State University, expected June 2020', which has passed.", checked["warnings"][0])
        self.assertEqual(sum("which has passed" in warning for warning in checked["warnings"]), 1)
        self.assertFalse([error for error in checked["errors"] if "passed" in error])

    def test_a_heading_cant_be_typed_into_a_block(self):
        summary = next(b for b in self.view["master_blocks"]["resume"]["blocks"] if b["heading"] == "Summary")
        for text in ("## Sneaky\nx", "### Initech | 2020 – 2021", "@ me@example.com"):
            with self.assertRaises(ValueError):
                self.draft("masters", {"resume": {"blocks": [{"line": summary["line"], "text": text}]}})

    def test_without_a_master_there_is_nothing_to_change(self):
        (self.root / "profile" / "resume.md").unlink()
        self.view = {**profile.view(), **steps.view()}
        self.assertFalse(self.view["master_blocks"]["resume"]["exists"])
        with self.assertRaises(ValueError):
            self.draft("masters", {"resume": {"headline": "x"}})


class BlankMasters(unittest.TestCase):
    """A blank workspace's master resume and letter start with only the name, and the assay needs a contact line in
    each. Setup has to be able to put it there, since neither master's editor has a field for it."""

    CONTACT = ["Springfield, IL", "sam@example.com"]
    LINE = "@ Springfield, IL · sam@example.com"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        workspace._make_blank(self.root / "profile", "Sam Doe")
        self.view = {**profile.view(), **steps.view()}

    def draft(self, step, edits):
        return steps.draft(step, edits, self.view["versions"])

    def save(self, result):
        profile.write(result["changes"], self.view["versions"], "test")
        self.view = {**profile.view(), **steps.view()}

    def masters_form(self):
        """Master resume's form as the page first sends it, on opening: everything as it is."""
        blocks = self.view["master_blocks"]
        return {"resume": {"headline": blocks["resume"]["headline"] or "", "blocks": []},
                "letter": {"body": blocks["letter"]["body"] or ""}}

    def test_name_and_contact_puts_the_line_under_the_name_in_both_masters(self):
        result = self.draft("basics", {"name": "Sam Doe", "paper": "letter", "contact": self.CONTACT})
        self.assertEqual(result["count"], 3)
        self.assertTrue(lf(result, "resume").startswith(f"# Sam Doe\n{self.LINE}\n\n## Summary"))
        self.assertEqual(lf(result, "letter"), f"# Sam Doe\n{self.LINE}\n")
        self.assertEqual(sum("saving puts" in note for note in result["notes"]), 2, result["notes"])
        self.save(result)
        for key, kind in (("resume", "resume"), ("letter", "letter")):
            self.assertFalse([p for p in doctor.master_problems(profile.read(key), kind, "Sam Doe", self.LINE)
                              if "contact" in p], key)
        # Done once, so the same form opened again has nothing to save.
        self.assertEqual(self.draft("basics", {"name": "Sam Doe", "paper": "letter", "contact": self.CONTACT})["count"], 0)

    def test_master_resume_puts_in_the_line_a_workspace_saved_without(self):
        # A workspace whose Name and contact was saved before setup could put the line in has it only in facts.md.
        self.save(self.draft("basics", {"contact": self.CONTACT}))
        for key in ("resume", "letter"):
            text = "".join(row for row in profile.read(key).splitlines(keepends=True) if not row.startswith("@ "))
            (self.root / profile.FILES[key]).write_bytes(text.encode())
        self.view = {**profile.view(), **steps.view()}
        result = self.draft("masters", self.masters_form())
        self.assertEqual(result["count"], 2)
        self.assertIn(f"# Sam Doe\n{self.LINE}\n", lf(result, "resume"))
        self.assertIn(f"# Sam Doe\n{self.LINE}\n", lf(result, "letter"))
        self.assertFalse([e for e in result["preview"]["resume"]["errors"] if "contact" in e], result["preview"])

    def test_master_resume_doesnt_pass_with_no_contact_line_anywhere(self):
        result = self.draft("masters", self.masters_form())
        self.assertEqual(result["count"], 0)
        for key in ("resume", "letter"):
            errors = result["preview"][key]["errors"]
            self.assertTrue(any("no '@ ' contact line" in e and "Name and contact" in e for e in errors), errors)

    def test_the_line_goes_under_the_headline_and_keeps_the_line_endings(self):
        self.assertEqual(steps.with_contact("# A\n= Head\n\n## S\n", "x"), "# A\n= Head\n@ x\n\n## S\n")
        self.assertEqual(steps.with_contact("# A", "x"), "# A\n@ x\n")
        self.assertEqual(steps.with_contact("# A\r\n\r\n## S\r\n", "x"), "# A\r\n@ x\r\n\r\n## S\r\n")
        self.assertIsNone(steps.with_contact("# A\n@ y\n", "x"))
        self.assertIsNone(steps.with_contact("## S\n", "x"))
        self.assertIsNone(steps.with_contact("# A\n", ""))


if __name__ == "__main__":
    unittest.main()
