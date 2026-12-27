"""What a draft says that no fact of yours does, though each word of it is on record somewhere: a name or a figure only the
master resume gives, a language put on work your fact for it doesn't name one for, and a bullet no source says anything
like. Each is worth a look and never blocks, so each table has the true lines that share its shape and mustn't warn."""
import re
import unittest
from unittest import mock

from support import CFG, RESUME, assert_linear

from pyrite import allowed, checks, store

MASTER = CFG["guard"]["heading_source"]
MASTER_ONLY, OTHER_LANGUAGE, UNLIKE = "which only your master resume", "but your fact for that work doesn't", "no line of your sources says anything like it"
SWAPPED = "where your fact for that work says"
KINDS = (MASTER_ONLY, OTHER_LANGUAGE, UNLIKE, SWAPPED)
SIMULATION = "- Built a simulation of drive, battery and wheel slip, compared against 60 logged runs."
SECTION = "## Leadership"


class Warned(unittest.TestCase):
    def files(self, facts=(), master=(), terms="", section=SECTION, everything=None, licence=""):
        """The example's sources, with lines added to the fact bank, and to the master resume's newest role and its licences."""
        given = {rel: store.source_text(store.ROOT / rel) for rel in CFG["guard"]["approved_sources"]}
        bank = given[checks.FACTS_FILE] if everything is None else everything
        given[checks.FACTS_FILE] = bank.replace(f"{section}\n", "\n".join([section, *(f"- {fact}" for fact in facts), ""]), 1)
        given[MASTER] = given[MASTER].replace(SIMULATION, "\n".join([SIMULATION, *(f"- {line}" for line in master)]), 1)
        given[MASTER] += f"- {licence}\n" if licence else ""
        given["profile/approved-terms.txt"] += terms
        return given

    def found(self, line, kind="resume", old=None, **files):
        """The errors and the warnings of these kinds of a draft with one more line, or one in place of `old`."""
        given = self.files(**files)
        if kind == "resume":
            text = RESUME.replace(old or SIMULATION, f"- {line}" if old else f"{SIMULATION}\n- {line}", 1)
            self.assertIn(line, text)
        else:
            text = f"{line}\n"
        with mock.patch.object(checks, "_source_text", side_effect=lambda rel: given[rel]):
            sources = "\n".join(checks.source_body(rel, text) for rel, text in given.items())
            errors, warnings = checks.check_text(text, kind, CFG, sources, record=given[MASTER])
        return errors, [warning for warning in warnings if any(said in warning for said in KINDS)]

    def warns(self, line, said, *quotes, **kw):
        errors, warnings = self.found(line, **kw)
        self.assertFalse([error for error in errors if any(said in error for said in KINDS)])
        self.assertEqual(len(warnings), 1, warnings)
        self.assertIn(said, warnings[0])
        for quote in quotes:
            self.assertIn(quote, warnings[0])
        return warnings[0]

    def quiet(self, line, **kw):
        self.assertEqual(self.found(line, **kw)[1], [])


class OnlyTheMasterGivesIt(Warned):
    # (the line, on the master too, what the warning names)
    WARNS = (
        ("Wrote thermal models of the gripper in Rust, identified from lab data on friction.", "uses Rust, which"),
        ("Tuned the battery simulation with OpenModelica and Renode.", "uses OpenModelica and Renode, which"),
        ("Cut stiction faults in the battery simulation by 47%.", "uses 47%, which"),
        ("Ran the simulation of wheel slip for 45 customers.", "uses 45 customers, which"),
    )
    # Said by the facts as well: worked out from their numbers, in another form, or too little to ask about.
    QUIET = (
        "Cut motion-controller boot time by 79%.",  # From 42 s to 9 s.
        "Compared the simulation of drive, battery and wheel slip with 3 other models.",
        "Testing and tooling: Simulation of drive, battery and wheel slip against logged runs.",
    )

    def test_a_name_or_a_figure_only_the_master_gives_is_worth_a_look(self):
        for line, said in self.WARNS:
            with self.subTest(line=line):
                self.warns(line, MASTER_ONLY, said, master=[line])
                errors = self.found(line)[0]
                self.assertTrue(errors, "With no source at all it blocks, as it did.")

    def test_one_line_in_the_fact_bank_or_an_approved_term_settles_it(self):
        line, _said = self.WARNS[0]
        self.quiet(line, master=[line], facts=["Wrote the gripper's thermal models in Rust"])
        self.quiet(line, master=[line], terms="\nRust\n")

    def test_what_the_facts_say_in_another_form_isnt_asked_about(self):
        for line in self.QUIET:
            with self.subTest(line=line):
                self.quiet(line, master=[line])

    def test_the_master_is_the_record_of_roles_schooling_and_licences(self):
        line = "Certified Kubernetes Administrator"
        self.quiet(line, old="- Certified ScrumMaster", licence=line)
        self.warns(f"Ran the wheel slip simulation as a {line}.", MASTER_ONLY, "Kubernetes", master=[f"Ran the wheel slip simulation as a {line}."])

    def test_a_fact_bank_hardly_started_says_nothing_by_what_it_leaves_out(self):
        line, _said = self.WARNS[0]
        self.quiet(line, master=[line], everything="# Fact bank\n\n## Leadership\n- Managed a team of 7\n")

    def test_the_prompt_isnt_told_to_change_your_record(self):
        from pyrite import findings
        said = findings.for_claude(self.warns(self.WARNS[0][0], MASTER_ONLY, master=[self.WARNS[0][0]]))
        self.assertNotIn("fact bank", said)
        self.assertIn("ake it out", said)


class AnotherLanguage(Warned):
    # (the draft's line, the language it adds, the fact it retells)
    PYTHON = "Simulation of drive, battery and wheel slip in Python, compared against 60 logged runs"
    BENCH = "Hardware-in-the-loop bench with 212 automated tests, run on every merge"
    WARNS = (
        ("Built a C++ simulation of drive, battery and wheel slip, compared against 60 logged runs.", "C++", PYTHON),
        ("Built a simulation of drive, battery and wheel slip in C++, compared against 60 logged runs.", "C++", PYTHON),
        ("Built a C++ and Python simulation of drive, battery and wheel slip, compared against 60 logged runs.", "C++", PYTHON),
        ("Simulated drive, battery and wheel slip, in C++, against 60 logged runs.", "C++", PYTHON),
        ("Wrote motor-control firmware in Python for a fleet of 1,400 warehouse robots.", "Python",
         "Motor-control firmware in C++ for a fleet of 1,400 warehouse robots"),
        ("Wrote an LLM evaluation harness in C++ and ran it against 300 past pull requests.", "C++",
         "Wrote an LLM evaluation harness in Python against 300 past pull requests"),
        ("Built a C++ hardware-in-the-loop bench with 212 automated tests, run on every merge.", "C++", BENCH),
        ("Built a C++ and Python hardware-in-the-loop bench with 212 automated tests, run on every merge.", "C++ and Python", BENCH),
    )
    QUIET = (
        "Built a simulation of drive, battery and wheel slip in Python, compared against 60 logged runs.",
        "Built a Python simulation of drive, battery and wheel slip, compared against 60 logged runs.",
        "Wrote motor-control firmware in C++ for a fleet of 1,400 warehouse robots.",
        # Two facts joined, each with its own language or none.
        "Built a hardware-in-the-loop bench with 212 automated tests, run on every merge, and wrote motor-control firmware in C++.",
        "Built a hardware-in-the-loop bench with 212 automated tests, with hands-on firmware work in C++.",
        "Ran a hardware-in-the-loop bench with 212 automated tests on every merge; also simulated wheel slip in Python.",
        # Too little of a fact to say which work it is, and a denial.
        "Works in Python and C++ on warehouse robots.",
        "Built a hardware-in-the-loop bench with 212 automated tests, run on every merge, though not in C++.",
    )

    def test_a_language_the_fact_for_that_work_doesnt_name_is_worth_a_look(self):
        for line, language, fact in self.WARNS:
            for kind in ("resume", "letter"):
                with self.subTest(line=line, kind=kind):
                    said = self.warns(line, OTHER_LANGUAGE, f"says {language} in ", repr(line), repr(fact), kind=kind, old=SIMULATION)
                    self.assertTrue(allowed.quotes_line(said) or len(line) >= allowed.CUT)

    def test_a_line_of_one_fact_or_two_joined_is_left_alone(self):
        for line in self.QUIET:
            with self.subTest(line=line):
                self.quiet(line, old=SIMULATION)

    def test_it_is_asked_though_the_master_says_it_and_one_fact_settles_it(self):
        line, _language, _fact = self.WARNS[0]
        self.warns(line, OTHER_LANGUAGE, master=[line])
        for fact in ("The simulation is written in C++ and Python", "Wrote the battery simulation in C++",
                     "Built a simulation of drive, battery and wheel slip in C++"):
            with self.subTest(fact=fact):
                self.quiet(line, master=[line], facts=[fact])

    # (as you typed the language in the fact, what the draft calls it): one language, so nothing to ask about.
    TYPED = (
        *((said, "Python") for said in ("in python", "in PYTHON", "in Python3", "in Python 3", "in python3.11", "in Python3.x", "in Python/C++", "as a python-based tool")),
        *((said, "MATLAB") for said in ("in Matlab", "in matlab", "in Matlab/Simulink", "in MATLAB R2024b")),
        *((said, "LabVIEW") for said in ("in Labview", "in LabView", "in Lab View")),
        *((said, "JavaScript") for said in ("in Javascript", "in javascript", "in Java Script", "in JS", "in JS/TS")),
        *((said, "TypeScript") for said in ("in Typescript", "in TS")),
        *((said, "C++") for said in ("in C++17", "in c++", "in modern C++", "in C++2a", "in cpp", "in C/C++", "in C/C++14", "(C++20, Zephyr)")),
        *((said, "C#") for said in ("in c#", "in C#/.NET", "in C# 12", "in CSharp")),
        *((said, "C") for said in ("in embedded C", "in ANSI C", "in C99", "using C", "(C, FreeRTOS)", "in C++ and C", "in C and C++", "in C/C++",
                                   "in c/c++", "in bare-metal C.", "as C firmware")),
        *((said, "R") for said in ("in Python and R", "using R", "in R 4.2", "(R, SQL)")),
        *((said, "Go") for said in ("in Golang", "using Go", "in Python and Go", "in Go1.22", "in golang")),
        *((said, "Golang") for said in ("in Go", "using Go")),
        *((said, "Swift") for said in ("in Python and Swift", "using Swift", "in Swift5")),
        *((said, "Rust") for said in ("in rust", "in Rust (no_std)")),
        *((said, "SQL") for said in ("in T-SQL", "in sql")),
        ("in Powershell", "PowerShell"), ("in Fortran90", "Fortran"), ("in Perl5", "Perl"), ("in Vhdl", "VHDL"), ("in Objective C", "Objective-C"),
        ("in System Verilog", "SystemVerilog"),
    )
    # (what the fact says, another language the draft says instead): still worth a look, however the fact is typed.
    STILL = (
        ("in python", "C++"), ("in Python3", "C"), ("in Javascript", "Java"), ("in Java", "JavaScript"), ("in C++17", "C"), ("in C#", "C"),
        ("in C99", "C++"), ("in Matlab", "Python"), ("in cpp", "C"), ("in Typescript", "JavaScript"), ("for the R&D lab", "R"), ("at 85 °C", "C"),
        ("for Rustic Robotics", "Rust"), ("with FreeRTOS", "C"), ("in Lab View", "MATLAB"),
    )

    # Every one of them is on record for some other work, or the terms check would block it.
    TAUGHT = f"Taught evening classes on {', '.join(sorted({language for _said, language in (*TYPED, *STILL)}))}"

    def typed(self, said, language):
        return (f"Wrote the gripper torque controller in {language} for 12 arms.",
                [f"Wrote the gripper torque controller {said} for 12 arms", self.TAUGHT])

    def test_a_language_typed_by_hand_in_a_fact_is_the_language_the_draft_names(self):
        for said, language in self.TYPED:
            line, facts = self.typed(said, language)
            with self.subTest(fact=said, draft=language):
                self.quiet(line, facts=facts, old=SIMULATION)

    def test_another_language_is_worth_a_look_however_the_fact_is_typed(self):
        for said, language in self.STILL:
            line, facts = self.typed(said, language)
            with self.subTest(fact=said, draft=language):
                self.warns(line, OTHER_LANGUAGE, f"says {language} in ", repr(facts[0]), facts=facts, old=SIMULATION)

    def test_a_project_whose_section_says_the_language_may_be_given_it(self):
        lines = ["Python tool, made for one team", "Checks every quotation in a set of notes against the source each one names"]
        self.quiet("Lodestar, a Python tool: checks every quotation in a set of notes against the source each one names.",
                   facts=["Hired 4 engineers", "", *lines], section="## Lodestar (personal project)",
                   everything=store.source_text(store.ROOT / checks.FACTS_FILE).replace(SECTION, f"## Lodestar (personal project)\n\n{SECTION}"))

    def test_only_a_languages_name_is_one(self):
        for text, names in (("C/C++ and Python", {"C++", "Python"}), ("in C, C# and Go-live", {"C", "C#"}), ("R&D in R&D labs", set()),
                            ("Go to Swift Current", set()), ("a Java and JavaScript page", {"Java", "JavaScript"}), ("in Go", {"Go"}),
                            ("Python's own C-based parser", {"Python"}), ("SQL; MATLAB/Simulink", {"SQL", "MATLAB", "Simulink"})):
            with self.subTest(text=text):
                self.assertEqual(set(checks._languages(text)), names)


class AnotherTool(Warned):
    """A tool on record for other work, put in the place of the one a fact names (#944)."""
    BOARD = "Took the gripper torque board from schematic to release in KiCad for 12 arms"
    BUILDS = "Kept nightly builds of the gateway image green with Jenkins across 3 sites"
    TELEMETRY = "Sent fleet telemetry to Grafana, with alerts for battery and wheel faults"
    ELSEWHERE = "Reviewed vendor work in Altium, Buildkite, Datadog and MQTT"
    # (the draft's line, its tool, the fact's)
    WARNS = (
        ("Took the gripper torque board from schematic to release in Altium for 12 arms.", "Altium", "KiCad", BOARD),
        ("Owned the gripper torque board from schematic to release in Altium, for 12 arms.", "Altium", "KiCad", BOARD),
        ("Kept nightly builds of the gateway image green with Buildkite across 3 sites.", "Buildkite", "Jenkins", BUILDS),
        ("Kept the gateway image's nightly builds green across 3 sites with Buildkite.", "Buildkite", "Jenkins", BUILDS),
        ("Sent fleet telemetry to Datadog, with alerts for battery and wheel faults.", "Datadog", "Grafana", TELEMETRY),
    )
    QUIET = (
        "Took the gripper torque board from schematic to release in KiCad for 12 arms.",
        # One more tool, with the fact's own kept, isn't a swap, nor is one said elsewhere in the sentence or denied.
        "Took the gripper torque board from schematic to release in KiCad, and reviewed vendor work in Altium, for 12 arms.",
        "Took the gripper torque board from schematic to release for 12 arms; reviewed vendor work in Altium.",
        "Took the gripper torque board from schematic to release for 12 arms, though not in Altium.",
        # The work with no tool named, and too little of it to say which work it is.
        "Took the gripper torque board from schematic to release for 12 arms.",
        "Reviewed vendor work in Altium.",
        "Northbridge: kept nightly builds of the gateway image green across 3 sites.",
    )
    FACTS = (BOARD, BUILDS, TELEMETRY, ELSEWHERE)

    def test_a_tool_in_the_place_of_the_one_your_fact_names_is_worth_a_look(self):
        for line, tool, instead, fact in self.WARNS:
            with self.subTest(line=line):
                self.warns(line, SWAPPED, f"says {tool} in ", f"says {instead}: ", repr(fact), facts=self.FACTS)
                self.quiet(line, kind="letter", facts=self.FACTS)

    def test_a_line_that_swaps_none_is_left_alone(self):
        for line in self.QUIET:
            with self.subTest(line=line):
                self.quiet(line, facts=self.FACTS)

    def test_a_fact_that_gives_the_work_that_tool_settles_it(self):
        line = self.WARNS[0][0]
        for fact in ("Moved the gripper torque board to Altium", "The gripper board's schematic was kept in altium too"):
            with self.subTest(fact=fact):
                self.quiet(line, facts=(*self.FACTS, fact))

    # (what the fact calls it, what the draft does): the same thing in short, in full, or as part of a compound.
    SAME = (("FEA", "Finite Element"), ("CI", "Continuous Integration"), ("Grafana", "Grafana-based"), ("Buildkite CI", "Buildkite"), ("STM", "STM32"))

    def test_the_same_thing_said_in_full_or_in_short_is_no_swap(self):
        for short, full in self.SAME:
            for typed, said in ((short, full), (full, short)):
                fact = f"Kept nightly runs of the gateway image green with {typed} across 3 sites"
                with self.subTest(fact=typed, draft=said):
                    self.quiet(f"Kept nightly runs of the gateway image green with {said} across 3 sites.", facts=(fact, f"Taught {short} and {full}"))


class LikeNoSource(Warned):
    WARNS = (
        "Rewrote the slowest parts of the motion planner in C++.",
        "Negotiated a supplier contract that lowered part costs.",
        "Designed the power supply board and brought it up in the lab.",
        "Built a mobile app for field technicians to report faults.",
        "Introduced static typing across the control codebase.",
        # Three words of one fact, and most of the rest in none (#944).
        "Negotiated battery supply contracts with two vendors, trimming drive and wheel costs for overseas customers.",
        "Organized a merge calendar for marketing, so automated newsletters and bench photos reached every regional sales office.",
        "Restored antique robots for a museum, sourcing motor parts, painting the fleet and guiding weekend visitors.",
    )
    QUIET = (
        # Facts said again in other words, two at once, or by a short name and a figure.
        "Brought motion-controller boot down to 9 s, from 42 s.",
        "Took 3 robot launches from planning to release as software lead.",
        "Hired 4 engineers and managed a team of 7 while running 212 automated tests on every merge.",
        "Shortened median review time about 25% with a coding-agent workflow.",
        "Simulated drive, battery and wheel slip in Python, checking the outcome against 60 logged runs before each hardware change.",
        "Ran the hardware-in-the-loop bench: 212 automated tests on every merge, so a regression surfaced the same day.",
        # Too short to tell.
        "Fixed build scripts.",
    )

    def test_a_bullet_like_no_line_of_the_sources_is_worth_a_look(self):
        for line in self.WARNS:
            with self.subTest(line=line):
                self.warns(line, UNLIKE, repr(line))
                self.quiet(line, facts=[line])

    def test_a_fact_in_other_words_is_left_alone(self):
        for line in self.QUIET:
            with self.subTest(line=line):
                self.quiet(line)

    def test_only_the_work_of_a_resume_is_read(self):
        line = self.WARNS[1]
        self.quiet(line, kind="letter")
        self.quiet(line, old="- Certified ScrumMaster")

    def test_a_bullet_blocked_already_isnt_asked_about_too(self):
        for line in ("Delivered the Bluebird controller ahead of schedule.", "Rebuilt the website's checkout with Terraform.",
                     "Lowered supplier part costs by 83%."):
            with self.subTest(line=line):
                errors, warnings = self.found(line)
                self.assertTrue(errors)
                self.assertEqual(warnings, [])


class Drafts(unittest.TestCase):
    def test_the_examples_drafts_gain_nothing(self):
        for folder in sorted((store.ROOT / "applications").iterdir()):
            with self.subTest(folder.name):
                report = checks.check_application(folder, CFG, "", "", names=False)
                self.assertEqual([warning for warning in report["warnings"] if any(said in warning for said in KINDS)], [])

    def test_a_long_draft_takes_linear_time(self):
        facts = store.source_text(store.ROOT / checks.FACTS_FILE)
        for piece in ("Python, ", "C++ simulation of drive and battery, ", "with wheel slip and wrote it in C "):
            def read(size, piece=piece):
                row = "- " + piece * (size // len(piece))
                checks.language_warnings([row], facts, "Resume", [], [])
                checks.swapped_warnings([row], facts, facts, "Resume", [], frozenset())
                checks.unlike_warnings(["## Experience", row], facts, "Resume", [])
            with self.subTest(piece=piece):
                assert_linear(self, read, 8_000)
        for piece in ("C1.", "C++17/", "java 8 script ", "R2"):
            with self.subTest(fact=piece):
                assert_linear(self, lambda size, piece=piece: checks._typed_languages(piece * (size // len(piece)) + "1#"), 8_000)


class SameDefects(unittest.TestCase):
    """A review's findings go by several names: issues, problems, bugs."""

    FACT = "- Ran a design review of the gripper controller, with 2 high and 5 medium findings fixed before release"
    OTHER = "- Shipped five gripper models\n- Hired 5 senior managers"

    def test_the_same_count_under_another_of_their_names_is_no_other_thing(self):
        for line, warns in (("- A design review found 2 high and 5 medium issues, all fixed before release.", False),
                            ("- A design review found 5 medium problems.", False),
                            ("- A design review found 5 critical issues.", True), ("- Closed 5 issues.", True),
                            ("- Built 5 medium motors.", True), ("- Hired 5 senior engineers.", True)):
            with self.subTest(line=line):
                found = checks.count_warnings(line, f"{self.FACT}\n{self.OTHER}", "Resume")
                self.assertEqual(bool([one for one in found if re.search(r"counts '5 ", one)]), warns, found)


if __name__ == "__main__":
    unittest.main()
