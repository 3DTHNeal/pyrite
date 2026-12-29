"""Work history: employers and roles in facts.md, and the master resume's headings that follow them."""
import tomllib

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import profile, steps
from test_add_boxes import SAVE, OnProfile

lf = support.lf


class History(support.ProfileSection):
    """Work history, drafted from the example's profile as the page sends it."""

    def test_a_changed_role_changes_facts_and_the_master_resume_headings(self):
        employers = self.employers()
        employers[0]["roles"][0].update(title="Distinguished Firmware Engineer", end="Nov 2026")
        result = self.draft("history", {"employers": employers})
        facts, resume = lf(result, "facts"), lf(result, "resume")
        self.assertIn("- **Northbridge Robotics, Jun 2017 – Nov 2026**\n", facts)
        self.assertIn("  - Distinguished Firmware Engineer, Madison, WI, Jan 2023 – Nov 2026\n", facts)
        self.assertIn("### Northbridge Robotics | Jun 2017 – Nov 2026\n", resume)
        self.assertIn("#### Distinguished Firmware Engineer | Madison, WI | Jan 2023 – Nov 2026\n", resume)
        self.assertNotIn("#### Principal Firmware Engineer", resume)

    def test_a_second_role_turns_a_one_line_employer_into_a_list(self):
        employers = self.employers()
        employers[1]["roles"][0]["end"] = "Dec 2015"
        employers[1]["roles"].insert(0, {"line": None, "title": "Senior Embedded Engineer", "place": "Milwaukee, WI",
                                         "start": "Jan 2016", "end": "Jun 2017"})
        result = self.draft("history", {"employers": employers})
        self.assertIn("- **Lakeshore Instruments, Aug 2012 – Jun 2017**\n"
                      "  - Senior Embedded Engineer, Milwaukee, WI, Jan 2016 – Jun 2017\n"
                      "  - Embedded Software Engineer, Milwaukee, WI, Aug 2012 – Dec 2015\n", lf(result, "facts"))
        self.assertIn("#### Senior Embedded Engineer | Milwaukee, WI | Jan 2016 – Jun 2017\n"
                      "#### Embedded Software Engineer | Milwaukee, WI | Aug 2012 – Dec 2015\n", lf(result, "resume"))
        self.save(result)
        names = [r["title"] for r in self.view["timeline"]["employers"][1]["roles"]]
        self.assertEqual(names, ["Senior Embedded Engineer", "Embedded Software Engineer"])

    def test_a_new_employer_goes_first_in_both_files(self):
        employers = [{"line": None, "name": "Initech", "roles": [
            {"title": "Staff Engineer", "place": "Remote", "start": "Dec 2026", "end": ""}]}, *self.employers()]
        result = self.draft("history", {"employers": employers})
        self.assertIn("## Timeline\n- **Initech,** Staff Engineer, Remote, Dec 2026 – Present\n", lf(result, "facts"))
        self.assertIn("## Experience\n### Initech | Dec 2026 – Present\n#### Staff Engineer | Remote | Dec 2026 – Present\n",
                      lf(result, "resume"))

    def test_a_new_employer_goes_in_by_its_dates_wherever_it_was_added(self):
        """The page says "Newest first", and adds each on top to be typed in."""
        for start, end, before in (("Jan 2010", "Jul 2012", None), ("Jul 2017", "Sep 2017", "Lakeshore Instruments"), ("Jun 2017", "", "Northbridge Robotics")):
            with self.subTest(start=start):
                new = {"line": None, "name": "Contoso", "roles": [{"line": None, "title": "Technician", "place": "Remote", "start": start, "end": end}]}
                for employers in ([new, *self.employers()], [*self.employers(), new]):
                    result = self.draft("history", {"employers": employers})
                    names = [employer["name"] for employer in result["preview"]["timeline"]]
                    order = ["Northbridge Robotics", "Lakeshore Instruments"]
                    at = order.index(before) if before else 2
                    self.assertEqual(names, [*order[:at], "Contoso", *order[at:]])
                    heads = [row[4:].split(" |")[0] for row in lf(result, "resume").splitlines() if row.startswith("### ")]
                    self.assertEqual(heads, names)

    HEAD = "# Alex Rivera\n@ alex@example.com\n\n## Experience\n"
    # As an import once left jobs whose dates are over their titles, and still leaves any it can't read.
    LOOSE = ("April 2019 - Present\nWarehouse Lead\nRedbird Logistics, Joliet, IL\n- Lead a crew of 18\n- Went 640 days without an injury\n"
             "2013 - 2016\nOrder Picker\nKessler Foods, Romeoville, IL\n- Picked 150 cases an hour\n"
             "June 2010 - April 2013\nForklift Operator\nRedbird Logistics, Joliet, IL\n- Moved 220 pallets a shift\n")
    LEAD = {"line": None, "title": "Warehouse Lead", "place": "Joliet, IL", "start": "Apr 2019", "end": ""}
    FORKLIFT = {"line": None, "title": "Forklift Operator", "place": "Joliet, IL", "start": "Jun 2010", "end": "Apr 2013"}
    PICKER = {"line": None, "title": "Order Picker", "place": "", "start": "2013", "end": "2016"}

    def with_no_timeline(self, experience):
        facts = profile.read("facts").replace("\r\n", "\n")
        start = facts.find("## Timeline")
        if start >= 0:
            (self.root / "profile" / "facts.md").write_bytes((facts[:start] + facts[facts.index("\n## ", start) + 1:]).encode())
        self.resume_is(f"{self.HEAD}{experience}\n## Education\n- B.S., Prairie State University, 2010\n")

    def jobs(self, *employers):
        result = self.draft("history", {"employers": [{"line": None, "name": name, "roles": [dict(role) for role in roles]} for name, *roles in employers]})
        return lf(result, "resume").split("## Experience\n")[1].split("\n## Education")[0]

    def test_a_job_the_import_left_as_written_gets_its_headings_over_its_bullets(self):
        self.with_no_timeline(self.LOOSE)
        self.assertEqual(self.jobs(("Redbird Logistics", self.LEAD, self.FORKLIFT), ("Kessler Foods", self.PICKER)),
                         "### Redbird Logistics | Apr 2019 – Present\n#### Warehouse Lead | Joliet, IL | Apr 2019 – Present\n- Lead a crew of 18\n"
                         "- Went 640 days without an injury\n### Kessler Foods | 2013 – 2016\n#### Order Picker | | 2013 – 2016\n"
                         "Romeoville, IL\n- Picked 150 cases an hour\n"  # The one thing its headings don't say.
                         "### Redbird Logistics | Jun 2010 – Apr 2013\n#### Forklift Operator | Joliet, IL | Jun 2010 – Apr 2013\n"
                         "- Moved 220 pallets a shift\n")

    def test_one_job_added_leaves_the_others_as_they_are(self):
        self.with_no_timeline(self.LOOSE)
        self.assertEqual(self.jobs(("Redbird Logistics", self.LEAD)), self.LOOSE.replace(
            "April 2019 - Present\nWarehouse Lead\nRedbird Logistics, Joliet, IL\n",
            "### Redbird Logistics | Apr 2019 – Present\n#### Warehouse Lead | Joliet, IL | Apr 2019 – Present\n"))

    def test_a_role_with_no_heading_goes_over_what_was_done_there(self):
        """An import names an employer whose title it couldn't read, over the lines it found."""
        self.with_no_timeline("### Redbird Logistics | Apr 2019 – Present\nRamp Marshal\n- Lead a crew of 18\n")
        marshal = {**self.LEAD, "title": "Ramp Marshal"}
        self.assertEqual(self.jobs(("Redbird Logistics", marshal)),
                         "### Redbird Logistics | Apr 2019 – Present\n#### Ramp Marshal | Joliet, IL | Apr 2019 – Present\n- Lead a crew of 18\n")
        self.with_no_timeline("### Redbird Logistics | Apr 2019 – Present\n- Lead a crew of 18\n")
        self.assertEqual(self.jobs(("Redbird Logistics", marshal)),
                         "### Redbird Logistics | Apr 2019 – Present\n#### Ramp Marshal | Joliet, IL | Apr 2019 – Present\n- Lead a crew of 18\n")

    def test_the_only_job_goes_over_bullets_that_name_none(self):
        self.with_no_timeline("- Lead a crew of 18\n")
        self.assertEqual(self.jobs(("Redbird Logistics", self.LEAD)),
                         "### Redbird Logistics | Apr 2019 – Present\n#### Warehouse Lead | Joliet, IL | Apr 2019 – Present\n- Lead a crew of 18\n")

    def test_lines_that_name_another_job_are_never_taken_for_this_one(self):
        for name, changed in (("another title", self.LOOSE.replace("Warehouse Lead", "Dock Lead")), ("other dates", self.LOOSE.replace("April 2019", "April 2018")),
                              ("another employer", self.LOOSE.replace("Redbird", "Contoso"))):
            with self.subTest(name):
                self.with_no_timeline(changed)
                self.assertTrue(self.jobs(("Redbird Logistics", self.LEAD)).startswith(changed))

    def test_an_employer_the_resume_already_names_isnt_added_to_it_twice(self):
        # As after `import-resume`: the master resume has the employer and its bullets, and the Timeline doesn't yet.
        resume = profile.read("resume").replace("\r\n", "\n").replace(
            "## Experience\n", "## Experience\n### Initech\n#### Staff Engineer | Remote | Dec 2026 – Present\n- Shipped the thing\n"
                               "#### Engineer | Jan 2025 – Nov 2026\n", 1)
        (self.root / "profile" / "resume.md").write_bytes(resume.encode())
        self.view = {**profile.view(), **steps.view()}
        employers = [{"line": None, "name": "Initech", "roles": [
            {"title": "Staff Engineer", "place": "Remote", "start": "Dec 2026", "end": ""},
            {"title": "Engineer", "place": "Austin, TX", "start": "Jan 2025", "end": "Nov 2026"},
            {"title": "Intern", "place": "", "start": "Jun 2024", "end": "Dec 2024"}]}, *self.employers()]
        result = self.draft("history", {"employers": employers})
        self.assertIn("- **Initech, Jun 2024 – Present**\n", lf(result, "facts"))
        after = lf(result, "resume")
        self.assertEqual(after.count("### Initech"), 1, after)
        self.assertIn("## Experience\n### Initech\n#### Staff Engineer | Remote | Dec 2026 – Present\n- Shipped the thing\n"
                      "#### Engineer | Austin, TX | Jan 2025 – Nov 2026\n#### Intern | | Jun 2024 – Dec 2024\n", after)

    def resume_is(self, text):
        (self.root / "profile" / "resume.md").write_bytes(text.encode())
        self.load()

    def test_a_resume_left_without_its_sections_gets_them_as_the_section_opens(self):
        # As an import of "Clinical Experience" left it, with the employers typed here since. Master resume and letter said
        # to add an employer here, which was done, and nothing wrote the heading.
        self.resume_is("# Alex Rivera\n@ alex@example.com\n\n## Clinical Experience\n- Northbridge Robotics\n")
        errors = steps.draft("masters", {}, profile.versions())["preview"]["resume"]["errors"]
        self.assertTrue(any("no '## Experience' section, so no draft made from it can pass. Work history writes it: add an employer there if "
                            "it has none, and save." in error for error in errors), errors)
        result = self.draft("history", {"employers": self.employers()})
        self.assertEqual((set(result["changes"]), result["count"]), ({"resume"}, 1))
        resume = lf(result, "resume")
        self.assertTrue(resume.startswith("# Alex Rivera\n@ alex@example.com\n\n## Clinical Experience\n- Northbridge Robotics\n"), resume)
        self.assertEqual([row for row in resume.splitlines() if row.startswith("### ")],
                         [f"### {e['name']} | {e['start']} – {e['end']}" for e in self.view["timeline"]["employers"]])
        self.assertIn("\n## Education\n- ", resume)
        profile.write(result["changes"], profile.versions(), "x")
        self.load()
        self.assertEqual(self.draft("history", {"employers": self.employers()})["changes"], {})
        self.assertFalse([e for e in steps.draft("masters", {}, profile.versions())["preview"]["resume"]["errors"] if e.startswith("It has")])

    def test_jobs_under_another_heading_are_put_under_experience(self):
        # An empty "## Experience" was added and the jobs stayed under their own heading, so a draft copied from it passed
        # with a resume that ended in EXPERIENCE and nothing under it.
        was = profile.read("resume").replace("\r\n", "\n")
        for heading in ("## Professional Experience", "## EXPERIENCE", "## Where I've worked", ""):
            for change in (False, True):
                with self.subTest(heading, change=change):
                    self.resume_is(was.replace("## Experience\n", f"{heading}\n" if heading else ""))
                    employers = self.employers()
                    if change:
                        employers[0]["roles"][0]["place"] = "Akron, OH"
                    result = self.draft("history", {"employers": employers})
                    after = lf(result, "resume")
                    if change:
                        self.assertIn("Akron, OH", after)
                    else:
                        self.assertEqual(after, was)
                    self.assertEqual([row for row in after.splitlines() if row.startswith("## ")],
                                     [row for row in was.splitlines() if row.startswith("## ")])
                    self.assertTrue(any("so saving puts them under one" in note for note in result["notes"]), result["notes"])

    def test_the_heading_over_projects_isnt_taken_for_the_jobs(self):
        self.resume_is("# Alex Rivera\n@ alex@example.com\n\n## Projects\n### Widget\n- Made it\n\n## Education\n- B.S., 2012\n")
        resume = lf(self.draft("history", {"employers": self.employers()}), "resume")
        names = [f"### {e['name']} | {e['start']} – {e['end']}" for e in self.view["timeline"]["employers"]]
        self.assertIn("## Projects\n### Widget\n- Made it\n\n## Experience\n" + names[0], resume)
        self.assertEqual([row for row in resume.splitlines() if row.startswith("### ")], ["### Widget", *names])

    def test_of_two_headings_with_jobs_the_first_is_experience(self):
        was = profile.read("resume").replace("\r\n", "\n")
        second = [row for row in was.splitlines() if row.startswith("### ")][1]
        self.resume_is(was.replace("## Experience\n", "## Volunteer Work\n### Harbor Shelter\n- Helped\n\n## Clinical Experience\n")
                       .replace(second, f"## Other Experience\n{second}"))
        resume = lf(self.draft("history", {"employers": self.employers()}), "resume")
        self.assertEqual([row for row in resume.splitlines() if row.startswith("## ") and ("Exp" in row or "Vol" in row)],
                         ["## Volunteer Work", "## Experience", "## Other Experience"])

    def test_the_experience_section_goes_before_education(self):
        self.resume_is("# Alex Rivera\n@ alex@example.com\n\n## Education\n- B.S., 2012\n")
        resume = lf(self.draft("history", {"employers": self.employers()}), "resume")
        self.assertIn("alex@example.com\n\n## Experience\n### ", resume)
        self.assertTrue(resume.endswith("\n\n## Education\n- B.S., 2012\n"), resume[-80:])

    def test_a_removed_role_takes_its_resume_heading_and_bullets(self):
        employers = self.employers()
        del employers[0]["roles"][2]
        result = self.draft("history", {"employers": employers})
        self.assertNotIn("Senior Firmware Engineer", lf(result, "facts"))
        self.assertNotIn("Senior Firmware Engineer", lf(result, "resume"))
        self.assertNotIn("Cut motion-controller boot time", lf(result, "resume"))
        self.assertIn("### Northbridge Robotics | Mar 2020 – Oct 2026\n", lf(result, "resume"))

    def test_education_lines_and_what_every_resume_should_include(self):
        other = [*self.view["timeline"]["other"], {"line": None, "label": "Patent", "text": "US 1,234,567"}]
        expected = [*self.view["expected"], {"text": "1,234,567", "label": "Patent"}]
        result = self.draft("history", {"employers": self.employers(), "other": other, "expected": expected})
        self.assertIn("- **Certifications:** Certified ScrumMaster\n- **Patent:** US 1,234,567\n", lf(result, "facts"))
        self.assertEqual(tomllib.loads(lf(result, "config"))["guard"]["expected_on_resume"][-1],
                         {"text": "1,234,567", "label": "Patent"})

    def test_a_note_after_the_dates_stays(self):
        facts = profile.read("facts").replace("Jun 2017 – Mar 2020", "Jun 2017 – Mar 2020 (promoted twice)")
        (self.root / "profile" / "facts.md").write_bytes(facts.encode())
        self.view = {**profile.view(), **steps.view()}
        employers = self.employers()
        employers[0]["roles"][2]["place"] = "Remote"
        result = self.draft("history", {"employers": employers})
        self.assertIn("  - Senior Firmware Engineer, Remote, Jun 2017 – Mar 2020 (promoted twice)\n", lf(result, "facts"))

    def test_history_that_wouldnt_read_back_is_refused(self):
        employers = self.employers()
        employers[0]["roles"][0]["end"] = "Dec 2022"
        with self.assertRaises(ValueError) as caught:
            self.draft("history", {"employers": employers})
        self.assertIn("ends before it starts", str(caught.exception))
        employers = self.employers()
        employers[0]["roles"][0]["title"] = "Manager, Firmware"
        with self.assertRaises(ValueError) as caught:
            self.draft("history", {"employers": employers})
        self.assertIn("comma", str(caught.exception))
        employers = self.employers()
        employers[0]["line"] = 999
        with self.assertRaises(ValueError) as caught:
            self.draft("history", {"employers": employers})
        self.assertIn("Reload", str(caught.exception))

    def test_a_row_added_and_left_empty_is_ignored(self):
        employers = [{"line": None, "name": "", "roles": [{"line": None, "title": "", "place": "", "start": "", "end": ""}]},
                     *self.employers()]
        self.assertEqual(self.draft("history", {"employers": employers})["changes"], {})

    def test_an_employer_with_dates_and_no_role_that_reads_can_be_given_one(self):
        # Its own dates are left as they were typed, since there's no role to say they came from (#850).
        facts = profile.read("facts").replace("\r\n", "\n").replace(
            "## Timeline\n", "## Timeline\n- **Quillmesh, Jan 2009 – Jul 2012**\n  - Built probes, and later ran the bench\n", 1)
        (self.root / "profile" / "facts.md").write_bytes(facts.encode())
        resume = profile.read("resume").replace("\r\n", "\n").replace(
            "## Experience\n", "## Experience\n### Quillmesh | Jan 2009 – Jul 2012\n- Built probes\n", 1)
        (self.root / "profile" / "resume.md").write_bytes(resume.encode())
        self.load()
        employers = self.employers()
        self.assertEqual((employers[0]["name"], employers[0]["roles"]), ("Quillmesh", []))
        employers[0]["roles"].append({"line": None, "title": "Technician", "place": "Remote", "start": "Feb 2009", "end": "Jul 2012"})
        result = self.draft("history", {"employers": employers})
        self.assertIn("- **Quillmesh, Jan 2009 – Jul 2012**\n  - Built probes, and later ran the bench\n"
                      "  - Technician, Remote, Feb 2009 – Jul 2012\n", lf(result, "facts"))
        # Over what was done there, which is the one role's, and not under it with nothing of its own.
        self.assertIn("### Quillmesh | Jan 2009 – Jul 2012\n#### Technician | Remote | Feb 2009 – Jul 2012\n- Built probes\n", lf(result, "resume"))


class TwoStints(support.ProfileSection):
    """An employer worked at twice: a change to one stint changes that stint's block of the master resume alone (#761)."""

    TIMELINE = """## Timeline
- **Lakeshore Instruments,** Principal Engineer, Madison, WI, Jan 2020 – Present
- **Northbridge Robotics,** Senior Engineer, Madison, WI, Jan 2016 – Dec 2019
- **Lakeshore Instruments, Jun 2010 – Dec 2015**
  - Engineer, Milwaukee, WI, Jan 2013 – Dec 2015
  - Technician, Milwaukee, WI, Jun 2010 – Dec 2012
"""
    NEW = "### Lakeshore Instruments | Jan 2020 – Present\n#### Principal Engineer | Madison, WI | Jan 2020 – Present\n- Leads the bench\n"
    MIDDLE = "### Northbridge Robotics | Jan 2016 – Dec 2019\n#### Senior Engineer | Madison, WI | Jan 2016 – Dec 2019\n- Wrote firmware\n"
    OLD = ("### Lakeshore Instruments | Jun 2010 – Dec 2015\n#### Engineer | Milwaukee, WI | Jan 2013 – Dec 2015\n- Built probes\n"
           "#### Technician | Milwaukee, WI | Jun 2010 – Dec 2012\n- Repaired probes\n")

    def write(self, *blocks, timeline=TIMELINE):
        (self.root / "profile" / "facts.md").write_bytes(f"# Fact bank\n\n{timeline}\n## Skills\n- C++\n".encode())
        (self.root / "profile" / "resume.md").write_bytes(
            f"# Alex Rivera\n\n## Experience\n{''.join(blocks)}\n## Education\n- B.S.\n".encode())
        self.view = {**profile.view(), **steps.view()}

    def experience(self, result):
        """The resume's Experience section after the change: as it was where the change leaves the file alone."""
        text = lf(result, "resume") if "resume" in result["changes"] else profile.read("resume").replace("\r\n", "\n")
        return text.split("## Experience\n")[1].split("\n## Education")[0]

    @staticmethod
    def undated(block):
        """The block as import-resume writes it: no dates on the ### line."""
        first, rest = block.split("\n", 1)
        return f"{first.split(' | ')[0]}\n{rest}"

    def shapes(self):
        """The resume's three blocks with dates on their ### lines and without, newest first and oldest first."""
        for dated in (True, False):
            new, middle, old = (b if dated else self.undated(b) for b in (self.NEW, self.MIDDLE, self.OLD))
            for order in ((new, middle, old), (old, middle, new)):
                with self.subTest(dated=dated, oldest_first=order[0] == old):
                    self.write(*order)
                    yield new, middle, old, order

    def test_a_change_to_one_stint_changes_its_block_alone(self):
        def rename(e): e["name"] = "Lakeshore Labs"
        def retitle(e): e["roles"][0]["title"] = "Staff Engineer"
        def replace(e): e["roles"][0] = {"line": None, "title": "Fellow", "place": "Remote", "start": "Mar 2021", "end": "Apr 2021"}
        def start(e): e["roles"][-1]["start"] = "Feb 2009"
        def add(e): e["roles"].insert(0, {"line": None, "title": "Fellow", "place": "Remote", "start": "Mar 2011", "end": "Apr 2011"})
        for index, own in ((0, 0), (2, 2)):
            for change, gone, said in ((rename, "### Lakeshore Instruments", "### Lakeshore Labs"),
                                       (retitle, "", "#### Staff Engineer |"), (replace, "", "#### Fellow | Remote | Mar 2021 – Apr 2021"),
                                       (start, "", "Feb 2009 – "), (add, "", "#### Fellow | Remote | Mar 2011 – Apr 2011")):
                for new, middle, old, order in self.shapes():
                    block = (new, middle, old)[own]
                    with self.subTest(stint=index, change=change.__name__):
                        employers = self.employers()
                        change(employers[index])
                        result = self.draft("history", {"employers": employers})
                        after = self.experience(result)
                        at = order.index(block)
                        before, behind = "".join(order[:at]), "".join(order[at + 1:])
                        self.assertTrue(after.startswith(before), after)
                        self.assertTrue(after.endswith(behind), after)
                        mine = after[len(before):len(after) - len(behind)]
                        self.assertIn(said, mine)
                        if gone:
                            self.assertNotIn(gone, mine)
                        self.assertEqual(result["notes"], [])

    def test_removing_one_stint_removes_its_block_alone(self):
        for index in (0, 2):
            for new, middle, old, order in self.shapes():
                with self.subTest(stint=index):
                    employers = self.employers()
                    del employers[index]
                    result = self.draft("history", {"employers": employers})
                    self.assertEqual(self.experience(result), "".join(b for b in order if b != (new, middle, old)[index]))
                    self.assertEqual(result["notes"], [])

    def test_removing_a_role_from_one_stint_leaves_the_other(self):
        for new, _, _, _ in self.shapes():
            employers = self.employers()
            del employers[2]["roles"][1]
            after = self.experience(self.draft("history", {"employers": employers}))
            self.assertIn(new, after)
            self.assertNotIn("Technician", after)

    def test_a_second_stint_added_gets_a_heading_of_its_own(self):
        timeline = self.TIMELINE.split("- **Lakeshore Instruments, Jun")[0]
        old = {"line": None, "name": "Lakeshore Instruments", "roles": [
            {"title": "Engineer", "place": "Milwaukee, WI", "start": "Jun 2010", "end": "Dec 2015"}]}
        for new in (self.NEW, self.undated(self.NEW)):
            with self.subTest(new=new):
                self.write(new, self.MIDDLE, timeline=timeline)
                result = self.draft("history", {"employers": [*self.employers(), old]})
                self.assertEqual(self.experience(result), new + self.MIDDLE + "### Lakeshore Instruments | Jun 2010 – Dec 2015\n"
                                 "#### Engineer | Milwaukee, WI | Jun 2010 – Dec 2015\n")
        # The resume may have both stints before the Timeline does, as after import-resume.
        for new in (self.NEW, self.undated(self.NEW)):
            with self.subTest(both=new):
                self.write(new, self.MIDDLE, self.undated(self.OLD), timeline=timeline)
                result = self.draft("history", {"employers": [*self.employers(), {**old, "roles": [
                    {"title": "Technician", "place": "Milwaukee, WI", "start": "Jun 2010", "end": "Dec 2012"}]}]})
                self.assertEqual(self.experience(result), new + self.MIDDLE + self.undated(self.OLD))

    def test_a_stint_that_cant_be_told_apart_changes_nothing_and_says_so(self):
        bare = "### Lakeshore Instruments\n- Did the work\n"
        both = "### Lakeshore Instruments\n#### Engineer\n- Did the work\n"
        grouped = "### Lakeshore Instruments | Jun 2010 – Present\n" + self.NEW.split("\n", 1)[1] + self.OLD.split("\n", 1)[1]
        for blocks in ((bare, self.MIDDLE, bare), (both, self.MIDDLE, both), (grouped, self.MIDDLE), (bare, self.MIDDLE)):
            for change in ("rename", "remove", "role"):
                with self.subTest(blocks=blocks, change=change):
                    self.write(*blocks)
                    employers = self.employers()
                    if change == "rename":
                        employers[2]["name"] = "Lakeshore Labs"
                    elif change == "remove":
                        del employers[2]
                    else:
                        employers[2]["roles"][0]["title"] = "Staff Engineer"
                    result = self.draft("history", {"employers": employers})
                    self.assertEqual(self.experience(result), "".join(blocks))
                    self.assertEqual(len(result["notes"]), 1, result["notes"])
                    self.assertIn("Lakeshore Instruments, Jun 2010 – Dec 2015", result["notes"][0])
                    self.assertIn("nothing was changed there", result["notes"][0])

    def test_a_stint_the_resume_leaves_out_never_changes_the_other(self):
        for new in (self.NEW, self.undated(self.NEW)):
            with self.subTest(new=new):
                self.write(new, self.MIDDLE)
                employers = self.employers()
                del employers[2]
                result = self.draft("history", {"employers": employers})
                self.assertEqual(self.experience(result), new + self.MIDDLE)
                self.assertIn("no ### heading for Lakeshore Instruments, Jun 2010 – Dec 2015", " ".join(result["notes"]))

    def test_a_stint_whose_dates_the_resume_has_a_little_wrong_is_still_its_own(self):
        # Hand-edited since, so nothing matches whole: the dates overlap one stint's alone, or it's the one left.
        for old in (self.OLD.replace("Jun 2010 – Dec 2015", "2010 – 2016").replace("Jan 2013 –", "2013 –"), "### Lakeshore Instruments\n- Built probes\n"):
            with self.subTest(old=old):
                self.write(old, self.NEW, self.MIDDLE)
                employers = self.employers()
                del employers[2]
                result = self.draft("history", {"employers": employers})
                self.assertEqual(self.experience(result), self.NEW + self.MIDDLE)
                self.assertEqual(result["notes"], [])

    def test_a_heading_with_another_title_is_never_the_one_left(self):
        # An undated stint that only the resume has, whose block went with the job that was removed (#850).
        intern = "### Lakeshore Instruments\n#### Intern\n- Sorted the parts\n"
        self.write(intern, self.MIDDLE, timeline=self.TIMELINE.split("- **Lakeshore Instruments, Jun")[0])
        for change in ("remove", "role"):
            with self.subTest(change=change):
                employers = self.employers()
                if change == "remove":
                    del employers[0]
                else:
                    employers[0]["roles"][0]["title"] = "Staff Engineer"
                result = self.draft("history", {"employers": employers})
                self.assertEqual(self.experience(result), intern + self.MIDDLE)
                self.assertEqual(len(result["notes"]), 1, result["notes"])
                self.assertIn("doesn't show which ### heading is Lakeshore Instruments, Jan 2020 – Present", result["notes"][0])

    def test_a_heading_from_other_years_is_never_the_one_left(self):
        third = "### Lakeshore Instruments | 2017 – 2018\n- Contracted\n"
        self.write(self.NEW, third, self.MIDDLE)
        employers = self.employers()
        del employers[2]
        result = self.draft("history", {"employers": employers})
        self.assertEqual(self.experience(result), self.NEW + third + self.MIDDLE)
        self.assertIn("no ### heading for Lakeshore Instruments, Jun 2010 – Dec 2015", result["notes"][0])

    def test_another_employers_change_says_nothing_of_the_stints(self):
        bare = "### Lakeshore Instruments\n"
        self.write(bare, self.MIDDLE, bare)
        employers = self.employers()
        employers[1]["roles"][0]["title"] = "Staff Engineer"
        result = self.draft("history", {"employers": employers})
        self.assertEqual(result["notes"], [])
        self.assertIn("#### Staff Engineer", self.experience(result))


class Moved(support.ProfileSection):
    """A role taken off and added elsewhere with the same dates keeps what was done in it."""

    NEW, MIDDLE, OLD, TIMELINE = TwoStints.NEW, TwoStints.MIDDLE, TwoStints.OLD, TwoStints.TIMELINE
    write, experience = TwoStints.write, TwoStints.experience

    def moved(self, index, at, **changed):
        """The form with one role taken off and added again: at the employer numbered `at` once it's off, or at a new one."""
        employers = self.employers()
        role = {**employers[index]["roles"].pop(), "line": None, **changed}
        if not employers[index]["roles"]:
            del employers[index]
        if isinstance(at, int):
            employers[at]["roles"].append(role)
        else:
            employers.append({"line": None, "name": at, "roles": [role]})
        return self.draft("history", {"employers": employers})

    def test_a_role_moved_to_another_employer_keeps_its_lines(self):
        self.write(self.NEW, self.MIDDLE, self.OLD)
        head = "#### Technician | Milwaukee, WI | Jun 2010 – Dec 2012\n- Repaired probes\n"
        for at, above in ((1, "- Wrote firmware\n"), ("Quillmesh", "### Quillmesh | Jun 2010 – Dec 2012\n")):
            with self.subTest(at=at):
                result = self.moved(2, at)
                after = self.experience(result)
                self.assertIn(above + head, after)
                self.assertEqual(after.count("Repaired probes"), 1)
                self.assertEqual([note[:40] for note in result["notes"]], ["Kept 1 line from “Technician” under “Tec"])

    def test_a_whole_job_moved_keeps_its_lines(self):
        self.write(self.NEW, self.MIDDLE, self.OLD)
        after = self.experience(self.moved(1, "Quillmesh", title="Lead Engineer"))
        self.assertNotIn("Northbridge", after)
        self.assertIn("### Quillmesh | Jan 2016 – Dec 2019\n#### Lead Engineer | Madison, WI | Jan 2016 – Dec 2019\n- Wrote firmware\n", after)

    def test_a_role_with_other_dates_takes_nothing_with_it(self):
        self.write(self.NEW, self.MIDDLE, self.OLD)
        result = self.moved(2, 1, start="Jun 2011")
        self.assertIn("#### Technician | Milwaukee, WI | Jun 2011 – Dec 2012\n", self.experience(result))
        self.assertNotIn("Repaired probes", self.experience(result))
        self.assertEqual(result["notes"], [])

    def test_of_two_roles_with_the_same_dates_each_keeps_its_own_lines_or_it_says_so(self):
        timeline = "## Timeline\n- **Contoso,** Cook, Reno, NV, 2015 – 2018\n- **Fabrikam,** Driver, Reno, NV, 2015 – 2018\n"
        jobs = ("### Contoso\n#### Cook | Reno, NV | 2015 – 2018\n- Cooked\n", "### Fabrikam\n#### Driver | Reno, NV | 2015 – 2018\n- Drove\n")
        self.write(*jobs, timeline=timeline)
        role = {"line": None, "place": "Reno, NV", "start": "2015", "end": "2018"}
        for titles, kept in ((("Driver", "Cook"), True), (("Courier", "Chef"), False)):
            with self.subTest(titles):
                result = self.draft("history", {"employers": [{"line": None, "name": "Quillmesh", "roles": [{**role, "title": title} for title in titles]}]})
                after = self.experience(result)
                self.assertEqual("#### Driver | Reno, NV | 2015 – 2018\n- Drove\n#### Cook | Reno, NV | 2015 – 2018\n- Cooked" in after, kept, after)
                self.assertEqual(sum(note.startswith("More than one role has the dates of") for note in result["notes"]), 0 if kept else 2)
                self.assertEqual("Cooked" in after, kept)

    def test_the_page_is_told_what_each_role_has_under_it(self):
        self.write(self.NEW, self.MIDDLE.replace("- Wrote firmware\n", "Ran the lab.\n\n- Wrote firmware\n"), self.OLD)
        lines = {e["name"] + e["start"]: self.view["resume_lines"][str(e["line"])] for e in self.view["timeline"]["employers"]}
        self.assertEqual([(found["all"], list(found["roles"].values())) for found in lines.values()],
                         [(["- Leads the bench"], [["- Leads the bench"]]), (["Ran the lab.", "- Wrote firmware"], [["Ran the lab.", "- Wrote firmware"]]),
                          (["- Built probes", "- Repaired probes"], [["- Built probes"], ["- Repaired probes"]])])
        (self.root / "profile" / "resume.md").unlink()
        self.load()
        self.assertEqual(self.view["resume_lines"], {})


class AskedFirst(OnProfile):
    """The ✕ beside a role with lines under it in the master resume asks first, by keyboard."""

    def test_a_role_with_lines_under_it_asks_before_it_goes(self):
        resume = ("# Jordan Lee\n\n## Experience\n### Quillmesh\n#### Technician | | Jan 2018 – Mar 2020\n- Built probes\n- Kept the bench\n"
                  "#### Trainee | | Jan 2017 – Dec 2017\n### Ternbase\n#### Clerk | | Jan 2015 – Dec 2016\n- Filed\n\n## Education\n- B.S., 2015\n")
        facts = ("# Fact bank\n\n## Timeline\n- **Quillmesh, Jan 2017 – Mar 2020**\n  - Technician, Jan 2018 – Mar 2020\n  - Trainee, Jan 2017 – Dec 2017\n"
                 "- **Ternbase,** Clerk, Jan 2015 – Dec 2016\n")
        for key, text in (("resume", resume), ("facts", facts)):
            (self.root / profile.FILES[key]).write_bytes(text.encode())

        def look(page, go):
            said = []

            def focused_on(words):  # The page gives focus just after it redraws, which a busy computer can take a moment over.
                page.wait_for_function("(words) => document.activeElement.innerText === words", arg=words, timeout=15000)

            for width in (1400, 390):
                page.set_viewport_size({"width": width, "height": 900})
                go("history")
                box = page.locator("dialog[open]")
                page.get_by_role("button", name="Remove Technician").focus()
                page.keyboard.press("Enter")
                said.append((box.locator("h2").inner_text(), box.locator("li").all_inner_texts(), box.get_by_role("button").all_inner_texts(),
                             page.evaluate("() => document.activeElement.innerText"), page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")))
                for key in ("Enter", "Escape"):  # Keep the role, then the same by Escape.
                    page.keyboard.press(key)
                    box.wait_for(state="detached")
                    self.assertEqual(page.evaluate("() => document.activeElement.getAttribute('aria-label')"), "Remove Technician")
                    page.keyboard.press("Enter")
                    box.wait_for()
                page.get_by_role("button", name="Keep the role").click()
                box.wait_for(state="detached")
            page.get_by_role("button", name="Remove Trainee").click()  # With nothing under it, it goes at once.
            focused_on("+ Add a role")
            said.append(box.count())
            page.get_by_role("button", name="Remove Ternbase").click()
            said.append((box.locator("h2").inner_text(), box.get_by_role("button").all_inner_texts()))
            page.get_by_role("button", name="Keep the employer").click()
            page.get_by_role("button", name="Remove Technician").click()
            page.get_by_role("button", name="Remove them").click()
            box.wait_for(state="detached")
            focused_on("+ Add a role")
            said.append(page.get_by_role("button", name="Remove Technician").count())
            return said

        asked = ("This also takes 2 lines out of your master resume.", ["Built probes", "Kept the bench"], ["Remove them", "Keep the role"], "Keep the role", True)
        self.assertEqual(self.browse(look), [asked, asked, 0,
                                             ("This also takes 1 line out of your master resume.", ["Remove them", "Keep the employer"]), 0])


class NoJob(support.ProfileSection):
    """A ### heading with no job under it, such as a career break's, listed by its words and taken off on the page."""

    BREAK = "### Career break | 2016 – 2017\n- Cared for a parent\n\nand took two courses\n"

    def files_are(self, **texts):
        for key, text in texts.items():
            (self.root / profile.FILES[key]).write_bytes(text.encode())
        self.load()

    def resume_with(self, block, before="### Lakeshore Instruments"):
        text = profile.read("resume").replace("\r\n", "\n")
        self.assertIn(before, text)
        self.files_are(resume=text.replace(before, block + before, 1))
        return text

    def listed(self):
        return [(row["file"], row["text"]) for row in self.view["jobless"]]

    def take(self, *rows):
        return self.draft("history", {"employers": self.employers(), "taken": list(rows)})

    def test_a_career_break_is_listed_and_taken_off_with_its_lines_alone(self):
        was = self.resume_with(self.BREAK)
        self.assertEqual(self.listed(), [("resume", "Career break | 2016 – 2017")])
        result = self.take(*self.view["jobless"])
        self.assertEqual((list(result["changes"]), lf(result, "resume"), result["count"]), (["resume"], was, 1))
        self.assertNotIn("### Career break | 2016 – 2017", result["preview"]["headings"])
        self.save(result)
        self.assertEqual(self.listed(), [])
        self.assertIn(self.BREAK, [profile.kept("resume", entry["stamp"]).replace("\r\n", "\n")
                                   for entry in profile.history() if entry["key"] == "resume"][0])

    def test_nothing_is_taken_off_unasked(self):
        self.resume_with(self.BREAK)
        self.assertEqual(self.draft("history", {"employers": self.employers()})["changes"], {})

    def test_only_a_heading_with_no_job_is_listed(self):
        self.assertEqual(self.listed(), [])
        # An employer the Timeline has, one whose job it lacks, a section's own heading and a hidden one.
        self.resume_with("### LAKESHORE INSTRUMENTS\n- Early work\n### Quillmesh\n#### Technician\n- Built probes\n"
                         "<!--\n### Hidden\n-->\n### Principal Firmware Engineer | Ternbase\n- Wrote firmware\n")
        text = profile.read("resume")
        self.files_are(resume=text + "\n## Projects\n### Widget\n- Made it\n")
        self.assertEqual(self.listed(), [])

    def test_a_heading_with_a_title_and_dates_is_a_job_the_timeline_lacks(self):
        for block, text in (("### Fargo Pumps | Service Technician | 2012 – 2014\n- Rebuilt pumps\n", "Fargo Pumps | Service Technician | 2012 – 2014"),
                            ("### Fargo Pumps\nService Technician, 2012 – 2014\n- Rebuilt pumps\n", "Fargo Pumps"),
                            ("### Fargo Pumps | 2012 – 2014\nService Technician\n", "Fargo Pumps | 2012 – 2014")):
            with self.subTest(block=block):
                was = profile.read("resume")
                self.resume_with(block)
                self.assertEqual(self.listed(), [])
                self.assertEqual([(row["file"], row["text"]) for row in self.view["unlisted"]], [("resume", text)])
                with self.assertRaisesRegex(ValueError, "Reload and try again"):
                    self.take(self.view["unlisted"][0])  # Nothing takes its bullets with it.
                self.files_are(resume=was)

    def test_dates_or_a_title_word_alone_dont_make_a_job(self):
        self.resume_with(self.BREAK + "### Travel\nWorked as a cook in a hostel, 2018 – 2019.\n### Sabbatical\n- Kitchen Manager, 2011 – 2012\n")
        self.assertEqual([text for _, text in self.listed()], ["Career break | 2016 – 2017", "Travel", "Sabbatical"])
        self.assertEqual(self.view["unlisted"], [])

    def test_a_hidden_comment_and_the_next_job_stay(self):
        note = "<!-- keep\n\n### this\n-->\n"
        was = self.resume_with("### Career break <!-- ask Dana -->\n- Cared for a parent\n" + note + "- Took a course\n")
        result = self.take(*self.view["jobless"])
        self.assertEqual(lf(result, "resume"),
                         was.replace("### Lakeshore", "<!-- ask Dana -->\n" + note + "### Lakeshore", 1))

    def test_one_of_two_with_the_same_words_goes_alone(self):
        one, two = "### Career break\n- Cared for a parent\n", "### Career break\n- Took a course\n"
        self.resume_with(one + two)
        self.assertEqual(len(self.listed()), 2)
        after = lf(self.take(self.view["jobless"][1]), "resume")
        self.assertIn(one, after)
        self.assertNotIn(two, after)

    def test_one_in_the_timeline_goes_too_and_line_endings_stay(self):
        facts = profile.read("facts").replace("\r\n", "\n")
        lakeshore = "- **Lakeshore Instruments,**"
        self.assertIn(lakeshore, facts)
        # Its heading over the next employer isn't one with no job, so the break comes after them all.
        after = facts.index("\n", facts.index(lakeshore)) + 1
        section = facts[after:].split("\n## ", 1)[0]
        with_break = facts.replace(section, section.rstrip("\n") + "\n### Career break\nCared for a parent.\n", 1)
        self.files_are(facts=with_break.replace("\n", "\r\n"), resume=profile.read("resume").replace("\r\n", "\n"))
        self.assertEqual(self.listed(), [("facts", "Career break")])
        result = self.take(*self.view["jobless"])
        self.assertEqual(list(result["changes"]), ["facts"])
        self.assertNotIn("Career break", result["changes"]["facts"])
        self.assertNotIn("Cared for a parent", result["changes"]["facts"])
        self.assertEqual(result["changes"]["facts"].replace("\r\n", "").count("\n"), 0)

    def test_a_line_such_as_education_after_it_isnt_its_own(self):
        facts = profile.read("facts").replace("\r\n", "\n")
        education = next(line for line in facts.splitlines() if line.startswith("- **Education:**"))
        for block in ("### Sabbatical year\nWalked the coast.\n\n", "### Sabbatical year\n- Walked the coast.\n"):
            with self.subTest(block=block):
                self.files_are(facts=facts.replace(education, block + education, 1))
                self.assertEqual(self.listed(), [("facts", "Sabbatical year")])
                after = lf(self.take(*self.view["jobless"]), "facts")
                self.assertEqual(after.replace("\n\n", "\n"), facts.replace("\n\n", "\n"))
        # With nothing between them, the line is the heading's.
        self.files_are(facts=facts.replace(education, f"### Education\n\n{education}", 1))
        self.assertEqual(self.listed(), [])

    def test_a_heading_that_moved_is_refused(self):
        self.resume_with(self.BREAK)
        row = self.view["jobless"][0]
        for wrong in ({**row, "line": row["line"] + 1}, {**row, "text": "Career break"}, {**row, "file": "letter"}, "Career break"):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "Reload and try again"):
                self.take(wrong)

    def test_an_employer_changed_in_the_same_save_changes_too(self):
        self.resume_with(self.BREAK)
        employers = self.employers()
        employers[1]["name"] = "Lakeshore Labs"
        result = self.draft("history", {"employers": employers, "taken": self.view["jobless"]})
        self.assertEqual(result["count"], 2)
        self.assertNotIn("Career break", lf(result, "resume"))
        self.assertIn("- Cut motion-controller boot time from 42 s to 9 s.\n### Lakeshore Labs |", lf(result, "resume"))


class NoJobPage(OnProfile):
    """The same on the page, by keyboard."""

    def test_take_it_off_and_keep_it(self):
        resume = "# Jordan Lee\n\n## Experience\n### Quillmesh\n#### Technician | | Jan 2018 – Mar 2020\n- Built probes\n" \
                 "### Career break | 2016 – 2017\n- Cared for a parent\n### Fargo Pumps | Service Technician | 2012 – 2014\n- Rebuilt pumps\n" \
                 "\n## Education\n- B.S., 2015\n"
        facts = profile.read("facts").replace("\r\n", "\n")
        for key, text in (("resume", resume), ("facts", facts.replace("## Timeline\n", "## Timeline\n- **Quillmesh,** Technician, Jan 2018 – Mar 2020\n", 1))):
            (self.root / profile.FILES[key]).write_bytes(text.encode())
        review = "document.querySelector('.profile-review').textContent.includes('Cared for a parent')"

        def look(page, go):
            wide = []
            for width in (1400, 390):
                page.set_viewport_size({"width": width, "height": 900})
                go("history")
                row = page.locator(".profile-jobless")
                self.assertIn("Career break | 2016 – 2017", row.inner_text())
                job = page.locator(".callout", has_text="Not in your Timeline")
                self.assertEqual((job.locator("li").inner_text(), job.get_by_role("button").count()),
                                 ("Fargo Pumps | Service Technician | 2012 – 2014 in your master resume", 0))
                self.assertIn("If it was a job, add it above.", job.inner_text())
                wide.append(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"))
            button = row.get_by_role("button")
            said = [button.inner_text()]
            button.focus()
            for there in ("", "!", ""):
                page.keyboard.press("Enter")
                page.wait_for_function(f"() => {there}{review}")
                said.append(page.evaluate("() => document.activeElement.innerText"))
            page.click(SAVE)
            page.wait_for_function("() => !unsavedWork()")
            go("history")
            return wide, said, page.locator(".profile-jobless").count()

        self.assertEqual(self.browse(look), ([True, True], ["Take it off", "Keep it", "Take it off", "Keep it"], 0))
        self.assertEqual(profile.read("resume").replace("\r\n", "\n"), resume.replace("### Career break | 2016 – 2017\n- Cared for a parent\n", ""))
