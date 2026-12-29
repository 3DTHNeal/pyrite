"""What an import says it read: each job, each degree, and each line with a date, a school or a degree that's in neither."""
import unittest

from pyrite import resumeimport, resumelist
from tests import support  # Before anything from pyrite.

TOP = "Jordan Ellis\nDayton, OH | jordan@example.com | 555-010-0199\n\n"
JOBS = "Experience\nLine Cook     June 2015 – May 2021\nContoso Diner, Dayton, OH\n- Ran the grill.\n{0}\n- Trained 4 cooks.\n"


def read(text: str) -> resumeimport.Draft:
    return resumeimport.convert(resumeimport._wrapped(text), "Jordan Ellis")


def left(text: str) -> list[str]:
    return read(text).listed.left


def named_at_all(text: str) -> list[str]:
    found = read(text).listed
    return found.left + found.other


class Quiet(unittest.TestCase):
    """What's ordinary on a resume read right isn't named, or the lines that matter would be lost among it."""

    BULLETS = ("Cut waste 12% from 2016 to 2018.", "Cut food costs 12% 2016-2018", "Won Employee of the Month, June 2019", "Employee of the Year (2017)",
               "Opened a second kitchen in March 2018.", "Served 2,015 guests a week", "Fried 1950 eggs a week", "Replaced 2010 fryers", "Kept a $2000 float",
               "Rebuilt the 1998 ordering system in Excel and trained the staff", "Open 24/7", "Fed 10-12 tables a shift",
               "Moved the menu to Square in fall 2019", "Ran the 2016-17 holiday season", "Taught knife skills to high school students",
               "Partnered with State University on a food pantry for students in need", "Passed every health inspection since 2016",
               "Led the change to ISO 22000:2018", "Hired 6 people between 2016 and 2019", "Answered 555-010-2019 for orders", "Promoted to lead after one year, 2016",
               "Supervised the night manager and two leads who ran the line from 2017 to 2019", "Cooked for up to 1,900 people at the 2018 county fair",
               "Prepared diploma ceremonies for 300", "Scored 98% in the May 2017 audit", "Reported to the General Manager", "Handled Q3 2018 stock counts",
               "Received Cook of the Quarter, Fall 2018", "Precepted 6 students from State University in 2019",
               "Called 555.010.2019 for orders", "Cut waste in 6 months", "Kept the till, the floor and, for 2 years, the books")

    def test_a_bullet_with_a_date_of_its_own(self):
        for bullet in self.BULLETS:
            with self.subTest(bullet):
                self.assertEqual(named_at_all(TOP + JOBS.format(f"- {bullet}")), [])

    def test_a_jobs_own_paragraph(self):
        for row in ("Hired as a dishwasher in 2015 and promoted twice", "A 90-seat diner open since 1962, with a crew of 14", "Reported to the owner."):
            with self.subTest(row):
                self.assertEqual(left(f"{TOP}Experience\nLine Cook     June 2015 – May 2021\nContoso Diner, Dayton, OH\n{row}\n- Ran the grill.\n"), [])

    def test_other_sections(self):
        for section in ("Summary\nCook with 6 years on the line, a diploma and a food handler's card.", "Skills\nOffice 2016, SQL Server 2019, Windows 10",
                        "Certifications\nServSafe Manager, 2019\nCertified Dietary Manager, June 2020\nCPR, exp. 05/2027", "Awards\nCook of the Year, 2018\nDean's List, 2013",
                        "Languages\nSpanish", "Volunteer\nCoach, Little League, 2016", "Publications\nJ. Ellis, Grilling Today, 2019",
                        "Education\nDayton Community College, Dayton, OH\nA.A. Culinary Arts, May 2014\nDean's List\nGPA 3.8\nRelevant coursework: Baking",
                        "Education\nB.S. in Mechanical Engineering, State University     2010 – 2014"):
            with self.subTest(section):
                self.assertEqual(left(f"{TOP}{JOBS.format('- Cooked.')}\n{section}\n"), [])

    def test_your_name_and_headline(self):
        for top in ("Jordan Ellis, BSN, RN\nDayton, OH | jordan@example.com", "Jordan Ellis\nRegistered Nurse, BSN\nDayton, OH | jordan@example.com",
                    "Jordan Ellis\n2014 Elm Street, Dayton, OH 45402 | 555-010-2019 | jordan1998@example.com"):
            with self.subTest(top):
                self.assertEqual(left(f"{top}\n\n{JOBS.format('- Cooked.')}"), [])


class Named(unittest.TestCase):
    """A job or a degree that wasn't read as one is named, wherever it is and however its dates are written."""

    DATES = ("2012 - 2014", "2012-2014", "2012 to 2014", "2012-14", "2012/13", "'12-'14", "’12 – ’14", "2012-02 to 2014-05", "Jan 2012 thru Mar 2014", "06/12 - 02/14",
             "June-August 2012", "Summer 2012", "summers 2011 and 2012", "Jan. '12 - Mar. '14", "1/5/2012 to 3/4/2014", "2012", "since 2012", "Jan 12 – Mar 14",
             "2012 until 2014", "Fall 2012 - Spring 2014", "2012 –", "June, 2012 to May, 2014", "03.2012 – 07.2014", "01.03.2012 - 31.07.2014",
             "03.2012 – heute")

    def test_in_a_bullet_or_on_a_line_of_a_job(self):
        for dates in self.DATES:
            for row in (f"- Host, Fabrikam Grill, {dates}", f"- Fabrikam Grill ({dates})", f"- {dates} Host, Fabrikam Grill"):
                with self.subTest(row):
                    named = left(TOP + JOBS.format(row))
                    self.assertEqual([one for one in named if "Fabrikam Grill" in one and "in what you did as Line Cook" in one], named)
                    self.assertEqual(len(named), 1)

    def test_under_a_heading_pyrite_doesnt_know_under_another_section_or_under_none(self):
        for heading in ("Where life took me", "KITCHENS", "", "Languages\nSpanish", "Certifications\nCPR, 2021", "Training", "Volunteer", "Education\nState University, 2010"):
            for dates in self.DATES:
                with self.subTest(heading=heading, dates=dates):
                    found = read(f"{TOP}{heading}\n\nHost, Fabrikam Grill     {dates}\n- Seated guests.\n").listed
                    named = found.other if heading == "Volunteer" else found.left
                    if heading == "Volunteer" and dates in ("2012", "Summer 2012", "summers 2011 and 2012", "since 2012"):  # A year is ordinary there.
                        continue
                    self.assertTrue(any("Host, Fabrikam Grill" in one for one in named), named)

    OTHERS = ("LICENSES & CREDENTIALS\nServSafe Manager, March 2019\nCDL Class B, State of Ohio, 2012 - Present", "Licensure\n\nRegistered Dietitian, State of Ohio, 2015 - 2025",
              "VOLUNTEER & COMMUNITY\nCoach, Little League, 2016 - 2019", "Volunteer\nFree Clinic of Dayton, 2015 - 2018", "PROJECTS\nMenu Mapper (2020 - 2022)",
              "Selected Projects\nCookbook app, Lead Developer, Jan 2019 - Mar 2019", "MEMBERSHIPS\nAmerican Culinary Federation, 2017 - present",
              "Awards\nContoso Fellowship, State University, 2016 - 2017", "PROFESSIONAL DEVELOPMENT\nKnife Skills, State University Extension, 2018 - 2019",
              "TALKS\nGrilling at Scale, Midwest Food Conference, June 2019 - July 2019")

    def test_volunteer_work_a_licence_an_award_or_a_project_is_named_apart(self):
        for over in ("", "Education\nB.S. Biology, State University, 2014\n\n", "Certifications\nCPR, 2021\n\n"):
            for section in self.OTHERS:
                if not over and not section.partition("\n")[0].isupper():
                    continue  # Right after the jobs, only capitals or a file's own heading tell one from an employer.
                with self.subTest(section, over=over):
                    found = read(f"{TOP}{JOBS.format('- Cooked.')}\n{over}{section}\n").listed
                    self.assertEqual((len(found.jobs), found.left, len(found.other)), (1, [], section.strip().count("\n") - section.count("\n\n")))
                    self.assertEqual(found.schools, ["B.S. Biology, State University, 2014"] if "Education" in over else [])
        named = read(f"{TOP}{JOBS.format('- Cooked.')}\nCertifications\nCPR, 2021\nHost, Fabrikam Grill, 2012 - 2014\nMBA, State University, 2010\n").listed.left
        self.assertEqual(named, ["Host, Fabrikam Grill, 2012 - 2014 (under Certifications)", "MBA, State University, 2010 (under Certifications)"])

    def test_a_job_with_only_how_long_it_lasted(self):
        for row in ("Fabrikam Grill (6 years)", "Fabrikam Grill, 18 months, night porter", "Fabrikam Grill - 2.5 yrs", "Fabrikam Grill | two years"):
            for heading in ("Where life took me", "Kitchens"):
                with self.subTest(row=row, heading=heading):
                    self.assertTrue(any(row in one for one in left(f"{TOP}{heading}\n\n{row}\nHost\n")))
        for row in ("Cook with 6 years on the line", "Lived in Dayton for 12 years"):
            with self.subTest(row):
                self.assertEqual(left(f"{TOP}{row}\n\n{JOBS.format('- Cooked.')}"), [])

    def test_a_school_in_a_sentence(self):
        self.assertEqual(left(f"{TOP}I finished high school in 2008 at Dayton High School.\n\n{JOBS.format('- Cooked.')}"),
                         ["I finished high school in 2008 at Dayton High School. (at the top)"])

    def test_a_job_is_named_with_the_lines_beside_its_dates(self):
        self.assertEqual(left(f"{TOP}Kitchens\nHost\nFabrikam Grill\n'12-'14\n- Seated guests.\n\nFabrikam Bar, Dayton, OH\nServer     2010 - 2012\n"),
                         ["Host / Fabrikam Grill / '12-'14 (at the top)", "Fabrikam Bar, Dayton, OH / Server 2010 - 2012 (at the top)"])

    def test_on_the_contact_line(self):
        self.assertEqual(left(f"Jordan Ellis | Dayton, OH | jordan@example.com | Host, Fabrikam Grill, 2021 - Present\n\n{JOBS.format('- Cooked.')}"),
                         ["Host, Fabrikam Grill, 2021 - Present (at the top)"])

    def test_a_job_run_into_the_bullet_above(self):
        named = left(f"{TOP}{JOBS.format('- Cooked for')}".replace("- Trained 4 cooks.", "'12-'14 Host\n- Seated guests."))
        self.assertTrue(any("'12-'14 Host" in one for one in named), named)

    def test_a_degree_or_a_school(self):
        for row in ("B.S. Biology, State University, 2014", "High School Diploma, Dayton High, 2011", "GED, 2012", "Dayton Community College", "MBA", "Associate of Arts, 2014"):
            for heading in ("Learning", "Training", ""):
                with self.subTest(row=row, heading=heading):
                    if row == "MBA" and not heading:
                        continue  # That's a headline.
                    named = named_at_all(f"{TOP}{JOBS.format('- Cooked.')}\n{heading}\n{row}\n" if heading else f"{TOP}Cook\n{row}\n")
                    self.assertTrue(any(row in one for one in named), named)


class Read(unittest.TestCase):
    ENDS = ("From: June 2019 To: May 2021", "From: 06/2019\nTo: 05/2021", "Start Date: June 2019   End Date: May 2021", "from: June 2019, to: May 2021", "Dates: June 2019 to May 2021",
            "Dates of employment: June 2019 - May 2021", "Start: June 2019 End: May 2021", "June 2019 - May 2021 · 1 yr 11 mos", "June 2019 - May 2021 (2 years)")
    ORDERS = ("{title}\n{employer}, Dayton, OH\n{dates}\n- Cooked.\n", "{employer}, Dayton, OH\n{dates}\n{title}\n- Cooked.\n",
              "Employer: {employer}\nPosition: {title}\n{dates}\nDuties: Cooked.\n")

    def test_a_forms_dates_and_a_length_beside_them(self):
        for dates in self.ENDS:
            for order in self.ORDERS[:3 if dates.lower().startswith(("from", "start")) else 2]:
                with self.subTest(dates, order=order):
                    text = (f"{TOP}EXPERIENCE\n\n{order.format(title='Line Cook', employer='Contoso Diner', dates=dates)}\n"
                            f"{order.format(title='Host', employer='Fabrikam Grill', dates=dates.replace('2021', '2019').replace('June 2019', 'May 2017').replace('06/2019', '05/2017'))}")
                    found = read(text).listed
                    self.assertEqual(found, resumelist.Listed(["Title: Line Cook · Employer: Contoso Diner · Jun 2019 – May 2021", "Title: Host · Employer: Fabrikam Grill · May 2017 – May 2019"]))

    def test_a_job_read_isnt_left_over_too(self):
        for job in ("Line Cook (Full-time)\nContoso Diner · Dayton, OH\nJune 2019 – May 2021 · 1 yr 11 mos\n", "Contoso Diner (2 years)\nLine Cook, June 2019 – May 2021\n",
                    "Line Cook\nContoso Diner\nDayton, OH\nJune 2019 – May 2021, on call\n"):
            with self.subTest(job):
                found = read(f"{TOP}EXPERIENCE\n\n{job}- Cooked.\n").listed
                self.assertEqual((len(found.jobs), found.left, found.other), (1, [], []))

    def test_what_a_line_says_of_the_job_over_it_stays_there(self):
        for said in ("Supervisor: Dana Lee", "Manager: Dana Lee, 555-010-0100", "Reported to: the General Manager", "Reason for leaving: store closed"):
            for gap in ("", "\n"):
                for employer in ("Fabrikam Grill, Dayton, OH\nHost, 2012 - 2014", "Host, Fabrikam Grill, 2012 - 2014"):
                    with self.subTest(said, gap=gap, employer=employer):
                        found = read(f"{TOP}EXPERIENCE\n\nContoso Diner, Dayton, OH\nLine Cook, 2015 - 2019\n- Cooked.\n{gap}{said}\n{gap}{employer}\n- Seated guests.\n")
                        self.assertIn(f"- Cooked.\n{said}\n### Fabrikam Grill\n#### Host", found.text)
                        self.assertFalse([note for note in found.notes if said in note])

    def test_a_part_of_a_job_in_capitals_ends_no_jobs(self):
        found = read(f"{TOP}EXPERIENCE\n\nLine Cook, Contoso Diner, 2015 - 2019\n- Cooked.\nKEY AWARDS & RECOGNITION\n- Cook of the Year\n\n"
                     "Host, Fabrikam Grill, 2012 - 2014\n- Seated guests.\n").listed
        self.assertEqual((len(found.jobs), found.left, found.other), (2, [], []))

    def test_a_grade_under_a_degree_is_no_degree(self):
        self.assertEqual(read(f"{TOP}Education\nState University\nB.S. Biology, May 2014\nGPA 3.8, Dean's List 2010-2012\n").listed.schools,
                         ["State University, B.S. Biology, May 2014, GPA 3.8, Dean's List 2010-2012"])

    def test_each_job_and_degree_as_read(self):
        found = read(f"{TOP}{JOBS.format('- Cooked.')}\nHost\nFabrikam Grill, Dayton, OH\n2012 - 2014\n- Seated guests.\n\n"
                     "Education\nState University\nB.S. Biology, May 2014\n\nDayton High School\nDiploma, 2010\n").listed
        self.assertEqual(found, resumelist.Listed(["Title: Line Cook · Employer: Contoso Diner · Jun 2015 – May 2021", "Title: Host · Employer: Fabrikam Grill · 2012 – 2014"],
                                                  ["State University, B.S. Biology, May 2014", "Dayton High School, Diploma, 2010"], []))

    def test_what_wasnt_found_is_said(self):
        found = read(f"{TOP}Experience\nContoso Diner, Dayton, OH     2012 – 2014\n- Cooked.\n").listed
        self.assertEqual(found.jobs, ["Title: none read · Employer: Contoso Diner · 2012 – 2014"])

    def test_a_job_under_education_is_no_degree(self):
        found = read(f"{TOP}Education\nB.S. Biology, State University, 2014\n\nFry Cook, Contoso Diner, 2015 - 2018\n- Fried.\n").listed
        self.assertEqual((found.schools, found.left), (["B.S. Biology, State University, 2014"], ["Fry Cook, Contoso Diner, 2015 - 2018 (under Education)"]))


    def test_a_long_resume_takes_time_in_step_with_its_length(self):
        support.assert_linear(self, lambda times: left(TOP + "Experience\n" + "Host     2012 – 2014\nFabrikam Grill, Dayton, OH\n- Seated 9 in 2013.\n'98-'99 "
                                                       "Cook\n" * times), 200)

    def test_the_command_prints_it(self):
        told = resumelist.said(resumelist.Listed(["Title: Host · Employer: Fabrikam Grill · 2012 – 2014"], [], ["Cook, 2010 (at the top)"], ["CPR, 2010 - 2012 (under Certifications)"]))
        self.assertEqual(told, ["Read 1 job:", "  Title: Host · Employer: Fabrikam Grill · 2012 – 2014", "Read no degrees or schools.",
                                "In sections of volunteer work, certificates, projects and the like, which aren't read as jobs:", "  CPR, 2010 - 2012 (under Certifications)",
                                "In none of those, though it has a date, a length of time, a school or a degree. Check whether it's a job or a degree that was missed:",
                                "  Cook, 2010 (at the top)"])


class OwnHeadings(unittest.TestCase):
    """A heading in words of your own is taken for your jobs' or your schools' where what's under it leaves no doubt."""

    def test_a_heading_over_whole_jobs(self):
        for heading in ("Jobs held", "Work", "JOBS", "Current jobs", "Where I've worked", "Kitchen work", "Positions held"):
            for job in ("Host, Fabrikam Grill     2012 – 2014", "Host\nFabrikam Grill, Dayton, OH\n2012 – 2014", "Fabrikam Grill, Dayton, OH\nHost     2012 – 2014",
                        "Host     2012 – 2014\nFabrikam Grill, Dayton, OH"):
                with self.subTest(heading=heading, job=job):
                    found = read(f"{TOP}{heading}\n\n{job}\n- Seated guests.\n")
                    self.assertEqual((found.listed.jobs, found.listed.left), (["Title: Host · Employer: Fabrikam Grill · 2012 – 2014"], []))
                    self.assertTrue(any(note.startswith(f"Read {heading!r} as your Experience section") for note in found.notes), found.notes)

    def test_what_may_be_an_employer_or_another_section_is_named_instead(self):
        for heading in ("Fabrikam Works", "Volunteer work", "Contoso Career Center"):
            with self.subTest(heading):
                found = read(f"{TOP}{heading}\nHost     2012 – 2014\n- Seated guests.\n").listed
                self.assertEqual(found.jobs, [])
                self.assertEqual(len(found.left + found.other), 1)

    def test_none_is_taken_where_there_is_an_experience_section(self):
        self.assertNotIn("your Experience section", " ".join(read(f"{TOP}{JOBS.format('- Cooked.')}\nKitchen work\nHost, Fabrikam Grill     2012 – 2014\n").notes))

    def test_a_heading_over_a_school(self):
        for heading in ("School", "Schooling", "Schools attended", "Education and credentials", "MY EDUCATION"):
            with self.subTest(heading):
                found = read(f"{TOP}{JOBS.format('- Cooked.')}\n{heading}\nState University\nB.S. Biology, 2014\n").listed
                self.assertEqual((found.schools, found.left), (["State University, B.S. Biology, 2014"], []))


if __name__ == "__main__":
    unittest.main()
