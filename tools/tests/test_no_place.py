"""A job with no place typed under Work history: "#### Line Cook | Mar 2019 – Dec 2021", which earlier versions wrote, has its own
dates on every document, and what was built with the wrong ones is built again before it's sent."""
import tempfile
import unittest
from pathlib import Path

from docx import Document

import support  # Points Pyrite at a throwaway workspace before it loads.

import build_resume
from pyrite import checks, pipeline, profile
from test_build_set import Built

lf = support.lf
HEAD = "# Jordan Ellis\n@ Toledo, OH\n## Experience\n### Quillmesh Diner | Jan 2022 – Dec 2023\n"


class TheBuilder(unittest.TestCase):
    def built(self, *headings):
        with tempfile.TemporaryDirectory() as scratch:
            source = Path(scratch) / "resume.md"
            source.write_text(HEAD + "".join(f"{heading}\n- Ran the line\n" for heading in headings), encoding="utf-8")
            build_resume.build_txt(source, Path(scratch) / "r.txt")
            build_resume.build_docx(source, Path(scratch) / "r.docx")
            paste = (Path(scratch) / "r.txt").read_text(encoding="utf-8").split("EXPERIENCE\n")[1]
            word = [par.text for par in Document(str(Path(scratch) / "r.docx")).paragraphs]
        return [row for row in paste.splitlines() if row and "Ran the line" not in row], word[word.index("Experience") + 1:]

    def test_each_role_has_its_own_dates(self):
        paste, word = self.built("#### Shift Lead | Jan 2022 – Dec 2023", "#### Line Cook | Mar 2019 – Dec 2021")
        self.assertEqual(paste, ["Shift Lead (Jan 2022 – Dec 2023)", "Quillmesh Diner", "Line Cook (Mar 2019 – Dec 2021)", "Quillmesh Diner"])
        self.assertEqual([row for row in word if "Ran the line" not in row],
                         ["Shift Lead\tJan 2022 – Dec 2023", "Quillmesh Diner", "Line Cook\tMar 2019 – Dec 2021", "Quillmesh Diner"])

    def test_however_the_dates_are_written(self):
        for when in ("2019 – 2021", "2019-2021", "2019 – 21", "2019", "Mar 2019", "March 2019 to December 2021", "Mar. 2019 — Present", "2019 to now",
                     "03/2019 – 12/2021", "2019-03 – 2021-12", "Sept 2019 – current", "Summer 2018", "since 2019", "2019 –", "2015 – 2017, 2019 – 2021",
                     "mid-2019 until 2021", "Mar  2019  –  Dec  2021", "(2019 – 2021)", "Mar 1, 2019 – Dec 31, 2021"):
            for heading in (f"#### Line Cook | {when}", f"#### Line Cook | {when} |", f"#### Line Cook | | {when}"):
                with self.subTest(heading):
                    self.assertEqual(self.built(heading)[0], [f"Line Cook ({when})", "Quillmesh Diner"])

    def test_a_place_is_still_a_place(self):
        for place in ("Toledo, OH", "Remote", "March", "May, OK", "August, GA", "Expo 2020", "Expo 2020, Dubai", "29 Palms, CA", "1901 Main St", "Building 2019",
                      "Now, Australia", "Studio 1999", "Paris 2024", "From home", "Till, KY", "Toledo – Akron", "2019 Main St", "Present, OH"):
            with self.subTest(place):
                self.assertEqual(self.built(f"#### Line Cook | {place}")[0], ["Line Cook (Jan 2022 – Dec 2023)", f"Quillmesh Diner | {place}"])
                self.assertEqual(self.built(f"#### Line Cook | {place} | 2019")[0], ["Line Cook (2019)", f"Quillmesh Diner | {place}"])

    def test_a_field_is_read_in_a_time_that_follows_its_length(self):
        for shape in (lambda size: "2019 – 2021, " * size + "x", lambda size: "2019 –" + " " * size + "x", lambda size: "1/" * size + "2019 x"):
            with self.subTest(shape(2)):
                support.assert_linear(self, lambda size, shape=shape: checks.heading_fields(["Line Cook", shape(size)]), 4000)


class WorkHistory(support.ProfileSection):
    def cook(self, place=""):
        return [{"line": None, "name": "Quillmesh Diner", "roles": [
            {"line": None, "title": "Shift Lead", "place": place, "start": "Jan 2022", "end": "Dec 2023"},
            {"line": None, "title": "Line Cook", "place": place, "start": "Mar 2019", "end": "Dec 2021"}]}, *self.employers()]

    def saved_cook(self):
        """The employers as they're listed now, and the diner among them, which goes in by its dates."""
        employers = self.employers()
        return employers, next(employer for employer in employers if employer["name"] == "Quillmesh Diner")

    def test_a_role_with_no_place_keeps_the_bar_where_it_goes(self):
        after = lf(self.draft("history", {"employers": self.cook()}), "resume")
        self.assertIn("### Quillmesh Diner | Mar 2019 – Dec 2023\n#### Shift Lead | | Jan 2022 – Dec 2023\n#### Line Cook | | Mar 2019 – Dec 2021\n", after)

    def test_a_place_taken_off_and_put_back(self):
        self.save(self.draft("history", {"employers": self.cook("Toledo, OH")}))
        for place, field in (("", ""), ("Akron, OH", " Akron, OH")):
            with self.subTest(place):
                employers, cook = self.saved_cook()
                cook["roles"][1]["place"] = place
                self.save(self.draft("history", {"employers": employers}))
                self.assertIn(f"\n#### Line Cook |{field} | Mar 2019 – Dec 2021\n", profile.read("resume").replace("\r\n", "\n"))

    def test_a_heading_an_earlier_version_wrote_stays_word_for_word_until_its_role_changes(self):
        # Every draft's headings are held to it as it stands, so one that says the same isn't rewritten.
        self.save(self.draft("history", {"employers": self.cook()}))
        path = self.root / "profile" / "resume.md"
        path.write_bytes(path.read_bytes().replace(b"| | ", b"| "))
        self.load()
        employers, cook = self.saved_cook()
        cook["roles"][0]["end"] = "Nov 2023"
        after = lf(self.draft("history", {"employers": employers}), "resume")
        self.assertIn("#### Shift Lead | Jan 2022 – Nov 2023\n#### Line Cook | Mar 2019 – Dec 2021\n", after)


class AlreadyBuilt(Built):
    """A draft that went Ready with documents an earlier version built."""

    def setUp(self):
        super().setUp()
        self.master = support.WORKSPACE / "profile" / "resume.md"
        was = self.master.read_bytes()
        self.addCleanup(self.master.write_bytes, was)
        role = "#### Line Cook | Mar 2019 – Dec 2021\n"
        for path in (self.master, self.resume):
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace("## Education", f"### Quillmesh Diner | Mar 2019 – Dec 2023\n{role}- Built the thing\n\n## Education", 1), encoding="utf-8")
        self.wrong = True

    def make(self, resume, name, author, paper, letter=None):
        super().make(resume, name, author, paper, letter)
        out = self.folder / f"{name}.txt"
        build_resume.build_txt(resume, out)
        if self.wrong:
            out.write_text(out.read_text(encoding="utf-8").replace("Line Cook (Mar 2019 – Dec 2021)\nQuillmesh Diner", "Line Cook (Mar 2019 – Dec 2023)\n"
                                                                   "Quillmesh Diner | Mar 2019 – Dec 2021"), encoding="utf-8")

    def test_it_waits_for_check_again_which_builds_it(self):
        report = pipeline.finish_job(self.conn, support.CFG, self.job)
        self.assertEqual([error for error in report["errors"] if "Line Cook" in error], report["errors"])
        self.assertIn("an earlier version built these documents with the wrong dates for Line Cook", report["errors"][0])
        self.assertTrue(checks.unfixable(report))  # So no run pays to write it again.
        self.wrong = False
        report = pipeline.finish_job(self.conn, support.CFG, self.job)
        self.assertTrue(report["ok"], report["errors"])


if __name__ == "__main__":
    unittest.main()
