"""Whether a posting's job manages people, manages a product or program, or is an individual contributor's, which its
track doesn't say: a track is a subject, so one named for AI takes the engineer and the engineers' manager alike."""
import json
import unittest

import support

import test_announce
from pyrite import manages

assert support  # imported first, for the throwaway workspace

PEOPLE = [
    "Engineering Manager, Robot Fleet", "Software Engineering Manager, QXR", "Manager, Software Engineering",
    "Senior Manager, Robot Learning", "Sr. Manager, Autopilots", "Engineering Senior Manager - Wind Tunnels", "Senior Engineering Manager",
    "Software Development Manager, Telemetry", "Director, Robot Arms", "Director of Product Management, Drones",
    "Senior Director - Robotics Leader", "Sensor Product Director", "Head of Drone Product Management",
    "Global Head of Avionics, Hardware", "Vice President, Product Management", "VP Engineering", "VP, AI Platform",
    "Embedded - Engineering Manager", "Tech Lead Manager, Robotics", "Chief Technology Officer", "Engineering Manager II",
    "Manager of Software Engineers", "Associate Director, Controls", "Firmware Supervisor", "Engineering Mgr, Controls",
    "Manager II, Embedded", "Head, Robotics Software", "Senior Manager, Technical Program Management",
    "Manager – Controls Engineering", "Group Manager, Firmware", "Engineering Director, Gearboxes",
    "Software Engineering Manager (Robotics)", "ENGINEERING MANAGER", "Engineering Manager/Technical Lead",
    "Founding Head of Robotics", "Senior Director Process Engineer", "Supervisor Firmware Engineer", "Process Lead, Sr. Manager",
    "Operations Lead (General Manager)", "Machine Learning Manager", "Data Science Manager", "Robotics Manager", "Controls Manager",
    "Embedded Systems Manager", "SRE Manager", "R&D Manager", "Software Test Manager", "FPGA Firmware Design Manager", "Research Manager, Interpretability",
    "Tech Lead/Manager, Robotics", "Tech Lead & Manager", "Software Engineer/Manager", "Lead Engineer / Manager", "Director/Senior Manager, Platform",
    "Director Product Manager", "Senior Director Technical Program Manager",
]
WORK = [
    "Product Manager, Robot Tools & Sensors", "Technical Program Manager, Gearboxes", "Senior Product Manager- Drone Rollout Lead",
    "Drone Autopilots and Sensors Product Manager", "Drone Program/Portfolio Manager", "Senior Avionics Project Manager",
    "Engineering Program Manager", "Group Product Manager", "Principal Technical Product Manager, AI", "TPM, Robotics",
    "Product Owner, Simulation", "Senior TPM", "Product Manager II", "Senior Product Manager (AI)",
    "Lead, Technical Program Manager", "Senior Program Managers", "Project Lead, Data", "Technical Program Management, Robotics",
    "Account Director, AI Natives", "Product/Program Manager", "Sr. Drone Program Director, Gearboxes", "Capture Manager",
]
OWN = [
    "Principal AI Engineer", "Staff Software Engineer, Inference", "Lead Software Engineer - Drones", "Lead, Gearboxes & Sensors",
    "Applied AI Architect, Drones", "Senior AI Researcher", "Principal Firmware Engineer - Battery Management",
    "Staff Battery Management & Avionics Engineer", "Print Head Firmware Engineer", "Software Engineer, Workload Manager",
    "Software Engineer, Print Head", "Chief Engineer, Controls", "Chief Architect", "Technical Lead, Drone Software",
    "Senior Machine Learning Engineer (Tech Lead)", "Vice President, Software Engineer", "VP Lead Software Engineer",
    "Software Engineer - Engineering Manager Tools", "Staff Engineer, Office of the Director", "Head Tracking Engineer",
    "Executive Assistant to the Director", "Director's Office Software Engineer", "Firmware Engineer", "", "Robotics",
    "Member of Technical Staff", "Chief of Staff, Engineering",
    "Software Engineer (Device Managers)", "Active Directory Engineer", "Tech Lead, Software Engineer", "Leadership Development Program",
    "SDE II, AWS Systems Manager", "SDET, Endpoint Manager", "SRE, Fleet Manager", "Member of Technical Staff, Cluster Manager",
]


class Title(unittest.TestCase):
    def test_each_title_is_read_by_its_own_role_word(self):
        for wanted, titles in ((manages.PEOPLE, PEOPLE), (manages.WORK, WORK), (manages.OWN, OWN)):
            for title in titles:
                with self.subTest(title=title):
                    self.assertEqual(manages.read(title), wanted)

    def test_a_title_made_long_on_purpose_takes_no_time(self):
        for start, piece, end in (("Engineer", "-", ""), ("Engineer", " ", "x"), ("", "senior ", "manager"), ("", "vice ", "")):
            def read(times, start=start, piece=piece, end=end):
                manages.read(start + piece * times + end)
            with self.subTest(piece):
                support.assert_linear(self, read, 10_000)

    def test_a_missing_title_or_posting_is_no_trouble(self):
        self.assertEqual(manages.read(None, None), manages.OWN)


class Posting(unittest.TestCase):
    """A lead, or a manager of something other than a team, is read by what the posting says of the job."""

    def test_a_lead_with_a_team_of_reports_manages_people(self):
        for said in ("You will be the people manager for our enforcement work.", "Lead a team of six direct reports.",
                     "You'll manage a team of eight engineers.", "Hire and develop engineers.", "Conduct performance reviews.",
                     "5+ years of people management experience.", "You will lead a team of 6 engineers.", "You will supervise 4 engineers.",
                     "Lead and mentor a team of engineers.", "Manage the engineering team.", "Manage a high performing, distributed team.",
                     "Hiring, coaching and retaining engineers.", "Both technical and people leadership responsibilities.", "Not only will you manage a team of engineers, you will code."):
            with self.subTest(said=said):
                self.assertEqual(manages.read("Technical Lead, Robotics", said), manages.PEOPLE)
                self.assertEqual(manages.read("Drone Integration Manager", said), manages.PEOPLE)

    def test_one_that_says_it_has_none_doesnt(self):
        for said in ("You will not manage a team, but you will lead through influence.", "Manager without direct reports.",
                     "This role has no direct reports.", "You won't have direct reports.", "It's an IC role with zero direct reports.",
                     "Direct reports: None", "Direct reports: 0", "This position has 0 direct reports.", "As our first hire and lead you own the design.",
                     "Experience managing a team is a plus but is not required.",
                     "This is an individual contributor role. The Director has six direct reports."):
            with self.subTest(said=said):
                self.assertEqual(manages.read("Security Lead", said), manages.OWN)
                self.assertEqual(manages.read("Capture Manager", said), manages.WORK)

    def test_a_manager_of_something_else_manages_work(self):
        self.assertEqual(manages.read("Strategic Autonomy Capture Manager", "Shape pursuits."), manages.WORK)
        self.assertEqual(manages.read("Technical Lead", "Own the design."), manages.OWN)

    def test_the_posting_never_overrules_a_title_that_says(self):
        said = "You'll work with a manager who has ten direct reports. You will manage a team of vendors."
        self.assertEqual(manages.read("Staff Software Engineer", said), manages.OWN)
        self.assertEqual(manages.read("Senior Product Manager", said), manages.WORK)
        self.assertEqual(manages.read("Engineering Manager", "This role has no direct reports yet."), manages.PEOPLE)


class Prospects(test_announce.InTheBrowser):
    """The filter on Prospects, beside the one by track."""
    JOBS = [("Staff Autopilot Engineer", "AI systems"), ("Engineering Manager, Autopilots", "AI systems"),
            ("Technical Program Manager, Gearboxes", "AI systems"), ("Director of Engineering", "Engineering leadership")]

    def setUp(self):
        super().setUp()
        for n, (title, track) in enumerate(self.JOBS):
            self.add(status="new", source_id=f"m{n}", company=f"Alder {n}", title=title, track=track, location="Madison, WI", score=80 - n)
        self.conn.commit()

    def look(self, steps, width: int = 1400):
        def run(page):
            page.set_default_timeout(8000)
            page.wait_for_selector("#radar tbody tr[data-id]")
            return steps(page)
        return self.browse(run, "#radar", width=width)

    TITLES = "() => [...document.querySelectorAll('#radar tbody tr[data-id] .linkish')].map((el) => el.textContent)"

    def test_it_splits_a_role_type_and_works_with_none_picked(self):
        def steps(page):
            seen = {}
            for value in ("own", "people", "work"):
                page.select_option("#radar-manages", value)
                seen[value] = page.evaluate(self.TITLES)
            page.select_option("#radar-manages", "people")
            page.select_option("#radar-track", "AI systems")
            seen["both"] = page.evaluate(self.TITLES)
            seen["count"] = page.inner_text("#radar-count")
            page.click("#radar-count button:text-is('Show all')")
            seen["all"] = len(page.evaluate(self.TITLES))
            return seen
        titles = [title for title, _ in self.JOBS]
        seen = self.look(steps)
        self.assertEqual((seen["own"], seen["people"], seen["work"]), ([titles[0]], [titles[1], titles[3]], [titles[2]]))
        self.assertEqual((seen["both"], seen["all"]), ([titles[1]], 4))
        self.assertIn("filtered by role type and IC or manager", seen["count"])

    def test_it_is_remembered_and_each_row_says_which_it_is(self):
        def steps(page):
            page.select_option("#radar-manages", "people")
            page.reload()
            page.wait_for_selector("#radar tbody tr[data-id]")
            return page.input_value("#radar-manages"), page.evaluate("() => [...document.querySelectorAll('#radar tbody td.col-track')].map((el) => el.innerText)")
        value, tracks = self.look(steps)
        self.assertEqual(value, "people")
        self.assertEqual([json.dumps(t).count("People manager") for t in tracks], [1, 1])

    def test_the_panel_says_it_beside_the_role_type(self):
        def steps(page):
            page.click("#radar tbody tr[data-id] .linkish")
            page.wait_for_selector("#drawer dl.facts")
            return page.evaluate("() => [...document.querySelectorAll('#drawer dl.facts dt')].find((el) => el.textContent === 'Role type').nextElementSibling.textContent")
        self.assertEqual(self.look(steps), "AI systems · Individual contributor")


if __name__ == "__main__":
    unittest.main()
