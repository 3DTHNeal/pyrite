"""What the job panel says at the clicks that matter, from customer review rounds 3 to 5: I applied names the warnings
and the lines you confirmed on the draft it's about to record as sent (#596), a blocked number quotes the fact it
contradicts and says the way past it that fits whoever wrote the line (#584), Add it to your fact bank takes every
blocked line to the section it fits (#585) and isn't offered where the record says otherwise (#603), and confirming a
line says what the assay found (#597) without quoting the line twice (#564). Nothing here changes a verdict."""
import json
import re
import shutil
import subprocess
import threading
import unittest
import unittest.mock as mock
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, RESUME, WORKSPACE, Base

from pyrite import allowed, answers, confirmed, drafts, market, nearfact, pipeline, server, store

assert support  # imported first, for the throwaway workspace

APP = (Path(__file__).resolve().parents[2] / "tools" / "pyrite" / "static" / "app.js").read_text(encoding="utf-8")
HONEST = "- Firmware lead on 3 robot launches."
CONFIRMABLE_RESUME = RESUME.replace("- Software lead on 3 robot launches.", HONEST, 1)
# A line that passes with one warning.
WARNED = "- Cut motion-controller boot time from 42 s to 9 s \u2014 on every board.\n"


def function(name: str) -> str:
    """One top-level function or constant of app.js, as written."""
    whole = next((f"{kind} {name}(" for kind in ("function", "async function") if f"\n{kind} {name}(" in APP), None)
    start = APP.index(f"\n{whole}") + 1 if whole else APP.index(f"const {name} =")
    end = APP.index("\n}\n", start) + 3 if whole else APP.index(";\n", start) + 2
    return APP[start:end]


def node(names: list[str], call: str) -> str:
    """What `call` returns with those pieces of app.js loaded, run in node."""
    found = shutil.which("node")
    if not found:
        raise unittest.SkipTest("node isn't installed")
    code = "\n".join([*(function(name) for name in names), f"console.log(JSON.stringify({call}));"])
    return json.loads(subprocess.run([found, "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout)


class Panel(Base):
    """A job with a draft in the suite's workspace, and its panel in Chromium. Browser tests skip without Playwright."""

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"panel-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        self.facts = WORKSPACE / "profile" / "facts.md"
        self.addCleanup(self.facts.write_bytes, self.facts.read_bytes())
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
                        # A workspace still being set up asks for no code, so a confirmation is one click here.
                        mock.patch("pyrite.workspace.setting_up", return_value=True),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.job = self.add(status="shortlisted", app_folder=self.folder.relative_to(WORKSPACE).as_posix(),
                            company=support.LETTER_ROLE[0], title=support.LETTER_ROLE[1], description="A posting.")
        self.conn.commit()

    def draft(self, resume: str) -> dict:
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        return report

    def confirm(self, line: str, where: str | None = None) -> None:
        self.facts.write_text(confirmed.add(self.facts.read_text(encoding="utf-8"), line, where), encoding="utf-8")

    def detail(self) -> dict:
        return server.job_detail(self.conn, self.job, CFG)

    def panel(self, look, tab: str = "Documents", accept: bool = True, width: int = 1400):
        """Runs `look(page, dialogs)` on the job's panel, open at `tab`, and returns what it gives back. Every
        confirm() is recorded in `dialogs`."""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        try:
            with sync_playwright() as pw:
                if not Path(pw.chromium.executable_path).exists():
                    self.skipTest("Playwright's Chromium isn't installed")
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(viewport={"width": width, "height": 1000})
                    page.add_init_script(support.COUNT_ASKS)
                    dialogs: list[str] = []

                    def answer(dialog):
                        dialogs.append(dialog.message)
                        if accept:
                            dialog.accept()
                        else:
                            dialog.dismiss()
                    page.on("dialog", answer)
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#job-{self.job}")
                    page.wait_for_selector("#drawer:not([hidden]) .job-number")
                    page.click(f"#drawer [role=tab]:text-is('{tab}')")
                    return look(page, dialogs)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


class AppliedQuestion(unittest.TestCase):
    """I applied's question, word for word, on each kind of draft (#596)."""
    CLEAN = ("Record that you applied for Staff Engineer at Acme?\n\nThis keeps a read-only copy of the documents as what was sent, "
             "freezes the folder and sets a follow-up reminder.")

    def ask(self, **job) -> str:
        return node(["clip", "sentence", "passNotes", "appliedQuestion"],
                    f"appliedQuestion({json.dumps({'company': 'Acme', 'title': 'Staff Engineer', **job})})")

    def test_a_clean_drafts_question_is_as_it_was(self):
        for job in ({}, {"check_result": None}, {"check_result": {"warnings": []}, "confirmed_in_draft": []}):
            with self.subTest(job=job):
                self.assertEqual(self.ask(**job), self.CLEAN)

    def test_warnings_are_counted_and_the_first_quoted(self):
        said = self.ask(check_result={"warnings": ["Resume gives you the credit for 450", "Another one"]})
        self.assertEqual(said, "The assay passed this draft with 2 things worth a look. The first: Resume gives you the "
                               "credit for 450.\n\nRecord that you applied for Staff Engineer at Acme anyway?\n\nThis keeps a read-only copy of "
                               "the documents as what was sent, freezes the folder and sets a follow-up reminder.")
        one = self.ask(check_result={"warnings": ["Uses an em dash. Use a comma."]})
        self.assertTrue(one.startswith("The assay passed this draft with 1 thing worth a look: Uses an em dash. Use a comma.\n\n"), one)

    def test_a_line_you_confirmed_is_named(self):
        said = self.ask(confirmed_in_draft=["Firmware lead on 3 launches."])
        self.assertTrue(said.startswith("It passed with a line you confirmed as honest: “Firmware lead on 3 launches.”\n\n"
                                        "Record that you applied for Staff Engineer at Acme?"), said)
        # "Anyway" is for a warning: confirming a true line is nothing to go against (#637).
        both = self.ask(confirmed_in_draft=["A lead.", "B lead.", "C lead."], check_result={"warnings": ["w"]})
        self.assertIn("worth a look: w.\n\nIt passed with 3 lines you confirmed as honest: “A lead.”, “B lead.” and 1 more\n\nRecord", both)
        self.assertIn("Acme anyway?", both)

    def test_a_long_warning_is_cut_at_a_word(self):
        said = self.ask(check_result={"warnings": ["Resume " + "word " * 200, "x"]})
        first = said.split("\n\n")[0]
        self.assertLess(len(first), 360)
        self.assertTrue(first.endswith("word…"), first)

    def test_a_draft_changed_since_its_check_says_that_first(self):
        clean = self.ask(changed_since_check=["resume.md"])
        self.assertEqual(clean, "The fact check doesn't cover what's in the folder now: resume.md changed after it passed.\n\n"
                                "Use Check again first if you can. Record that you applied for Staff Engineer at Acme anyway?")
        warned = self.ask(changed_since_check=["resume.md"], check_result={"warnings": ["w"]})
        self.assertTrue(warned.startswith("The fact check doesn't cover what's in the folder now"), warned)
        self.assertIn("The assay passed this draft with 1 thing worth a look: w.", warned)


class ConfirmedInTheDraft(Panel):
    """Which lines you confirmed the draft on disk holds, for I applied's question (#596)."""

    def test_only_a_line_this_draft_holds_where_it_was_confirmed(self):
        self.confirm(HONEST)
        self.confirm("- Firmware lead for the bench rebuild.")
        self.assertTrue(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [HONEST[2:]])
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [])

    def test_a_line_confirmed_somewhere_else_isnt_this_one(self):
        self.confirm(HONEST, "resume, Experience › Elsewhere")
        self.draft(RESUME)
        (self.folder / "resume.md").write_text(CONFIRMABLE_RESUME, encoding="utf-8")
        self.assertEqual(self.detail()["confirmed_in_draft"], [])

    def test_a_sent_or_blocked_job_reads_none(self):
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["confirmed_in_draft"], [])


class NarrowPanel(Panel):
    """The panel never scrolls sideways on a phone. Its tabs didn't wrap, so in a font wider than this computer's the last
    one ran off the edge, as it did on CI's Linux runner, whose only font is DejaVu Sans. So this stretches the text."""

    def test_the_tabs_stay_inside_in_a_wide_font(self):
        def look(page, dialogs):
            return page.evaluate("""() => { const drawer = document.getElementById("drawer"), edge = drawer.getBoundingClientRect().right;
              const tabs = [...drawer.querySelectorAll("[role=tab]")];
              for (const tab of tabs) tab.style.letterSpacing = ".12em";
              return [tabs.filter((tab) => tab.getBoundingClientRect().right > edge).length,
                drawer.scrollWidth - drawer.clientWidth]; }""")
        for width in (390, 320):
            with self.subTest(width=width):
                self.assertEqual(self.panel(look, "Overview", width=width), [0, 0])


class IApplied(Panel):
    def test_the_question_names_what_it_records_and_ok_still_records_it(self):
        self.confirm(HONEST)
        report = self.draft(CONFIRMABLE_RESUME.rstrip("\n") + "\n" + WARNED)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(len(report["warnings"]), 1, report["warnings"])

        def look(page, dialogs):
            asked = support.i_applied(page)
            page.wait_for_selector("#toast:not([hidden])")
            return asked
        asked = self.panel(look, "Overview")
        self.assertIn("with 1 thing worth a look: Resume uses an em dash", asked)
        self.assertIn(f"a line you confirmed as honest: “{HONEST[2:]}”", asked)
        self.assertIn("for Principal Robotics Software Engineer at Acme Robotics anyway?", asked)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "applied")

    def test_the_ready_to_send_desks_button_asks_the_same(self):
        self.confirm(HONEST)
        self.assertTrue(self.draft(CONFIRMABLE_RESUME.rstrip("\n") + "\n" + WARNED)["ok"])

        def look(page, dialogs):
            panel = support.i_applied(page, answer="Cancel")
            page.click("#drawer button:text-is('Close')")
            page.evaluate("() => { location.hash = '#pipeline/ready'; }")
            return panel, support.i_applied(page, ".ready-desk button:text-is('I applied')", "Cancel")
        asked = self.panel(look, "Overview")
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")
        self.assertIn("a line you confirmed as honest", asked[1])
        self.assertEqual(asked[0], asked[1])


FACTS = """# Fact bank

## Contact
Madison, WI

## Timeline
- **Ridgeline, 2016 to 2026**
  - Mentored 9 engineers

## Motor control and firmware
- Wrote firmware in C++ for 3 conveyor drive families
- Tuned current and velocity loops; cut belt start-up overshoot about 40% on the test line
- Built a hardware-in-the-loop rig with 140 automated tests, run nightly
- Cut drive image size from 512 KB to 300 KB
- Shipped 1,400 units, certified to IEC 61508 in 2019

## Research and teaching
- Mentored 3 junior firmware engineers {#mentored}
- Taught embedded lab sections to 120 undergraduate students
- Won a $450K grant for teaching labs

## Do not use
- Hired 30 contractors
"""


class NearestFact(unittest.TestCase):
    """Phrase family: a fact is quoted beside a blocked number only when both lines plainly measure the same thing, since
    the way past it is to change the line to match, or to keep one of the two (#584, #614). Anything less sure says
    nothing: a fact about something else, quoted there, leads to deleting a true fact or writing a false line."""

    def near(self, line: str, value: str, facts: str = FACTS) -> str | None:
        found = nearfact.nearest(line, value, nearfact.facts(facts))
        return found["text"] if found else None

    MENTORED = "Mentored 3 junior firmware engineers"
    OVERSHOOT = "Tuned current and velocity loops; cut belt start-up overshoot about 40% on the test line"
    BOOT = "Cut motion-controller boot time from 42 s to 9 s"
    REVIEW = "Measured it in a pilot of 8 engineers over 6 weeks; median review time down about 25%"
    SETTLING = "Replaced a hand-tuned PID loop with a calibrated model; settling time down about 35% on the test rig"
    IMAGE = "Cut drive image size from 512 KB to 300 KB"
    RIG = "Built a hardware-in-the-loop rig with 140 automated tests, run nightly"
    STUDENTS = "Taught embedded lab sections to 120 undergraduate students"
    MEASURED = f"# Fact bank\n\n## Results\n- {OVERSHOOT}\n- {BOOT}\n- {REVIEW}\n- {SETTLING}\n- {IMAGE}\n"

    def test_a_line_about_the_same_thing_with_another_number_is_quoted(self):
        for line, value, fact in (
                ("- Mentored 5 junior firmware engineers.", "5", self.MENTORED),
                ("- Mentored 5 engineers", "5", self.MENTORED),
                ("- Supervised **5 junior firmware** engineers across 2 sites", "5", self.MENTORED),
                ("Mentored twelve firmware engineers", "twelve", self.MENTORED),
                ("Mentored forty junior engineers", "forty", self.MENTORED),
                ("- Mentored 5 junior firmware engineers [#mentored]", "5", self.MENTORED),
                ("- Built firmware tooling, and mentored 5 junior engineers", "5", self.MENTORED),
                ("- Cut belt start-up overshoot 60% on the test line", "60%", self.OVERSHOOT),
                ("- Built a hardware-in-the-loop rig with 150 automated tests", "150", self.RIG),
                ("- Taught 240 undergraduate students in embedded lab sections", "240", self.STUDENTS),
                ("- Cut drive image size from 512 KB to 200 KB", "200", self.IMAGE),
                ("- Mentored 5 junior engineers and ran the lab", "5", self.MENTORED),
                ("- Won a $900K grant for teaching labs", "900000", "Won a $450K grant for teaching labs")):
            with self.subTest(line=line):
                self.assertEqual(self.near(line, value), fact)

    def test_a_result_is_quoted_when_both_say_what_was_measured(self):
        for line, value, fact in (
                ("- Cut belt start-up overshoot by 60%", "60%", self.OVERSHOOT),
                ("- Reduced belt overshoot 60%", "60%", self.OVERSHOOT),
                ("- Overshoot at belt start-up fell 60%", "60%", self.OVERSHOOT),
                ("- A 60% reduction in belt start-up overshoot", "60%", self.OVERSHOOT),
                ("- Cut median review time by 50%", "50%", self.REVIEW),
                ("- Brought review time down 50%", "50%", self.REVIEW),
                ("- Cut settling time 50% with a calibrated model", "50%", self.SETTLING),
                ("- Cut boot time from 42 s to 5 s", "5", self.BOOT),
                ("- Cut motion controller boot time to 5 s", "5", self.BOOT),
                ("- Cut the size of the drive image from 512 KB to 200 KB", "200", self.IMAGE)):
            with self.subTest(line=line):
                self.assertEqual(self.near(line, value, self.MEASURED), fact)

    def test_nothing_is_quoted_for_a_result_of_something_else(self):
        for line, value in (
                # #614: these shared "cut" and "test", or "time", with a fact about another result.
                ("- Cut test time 60%.", "60%"), ("- Cut test costs 60%", "60%"), ("- Cut line downtime 60%", "60%"),
                ("- Cut belt motor noise 60%", "60%"), ("- Cut median hiring time by 50%", "50%"),
                # The same words, with another one last: what was cut is its time, its costs or its size.
                ("- Cut belt start-up time 60%", "60%"), ("- Cut belt start-up costs 60%", "60%"),
                ("- Cut boot image size from 512 KB to 200 KB", "200"), ("- Cut log file size from 900 KB to 200 KB", "200"),
                # Another one of the same kind of thing.
                ("- Cut camera boot time to 5 s", "5"), ("- Cut the boot time of the camera to 5 s", "5"),
                ("- Cut motor overshoot 60%", "60%"), ("- Cut belt start-up overshoot 60% on the packing robots", "60%"),
                ("- Cut boot time by 33 seconds", "33"),  # 42 s to 9 s is 33 s less, so nothing disagrees.
                # It doesn't say what was cut, or only that it was time.
                ("- Cut time 60%", "60%"), ("- Cut it by 60%", "60%"), ("- A 60% improvement", "60%"),
                ("- Tuned velocity loops for 60%", "60%")):
            with self.subTest(line=line):
                self.assertIsNone(self.near(line, value, self.MEASURED))

    def test_nothing_is_quoted_for_a_count_of_something_else(self):
        for line, value in (
                ("- Interviewed 12 engineers", "12"), ("- Hired 12 junior firmware engineers", "12"),
                ("- Mentored 5 senior engineers", "5"), ("- Mentored 5 junior software engineers", "5"),
                ("- Wrote 900 unit tests for the web dashboard", "900"), ("- Ran 900 automated tests on the camera", "900"),
                ("- Taught Python to 240 undergraduate students", "240"),
                ("- Won a $900K grant for a robotics fleet", "900000"), ("- Worked with the test lab, on 12 engineers", "12"),
                ("- Wrote firmware for 9 product families", "9")):
            with self.subTest(line=line):
                self.assertIsNone(self.near(line, value))

    def test_two_facts_that_fit_as_well_quote_neither(self):
        facts = "# Fact bank\n\n## Results\n- Cut belt overshoot 40%\n- Cut arm overshoot 20%\n"
        self.assertIsNone(self.near("- Cut overshoot 60%", "60%", facts))
        self.assertEqual(self.near("- Cut arm overshoot 60%", "60%", facts), "Cut arm overshoot 20%")
        # Said twice, as the fact bank and a section of its own might, it's one fact.
        self.assertEqual(self.near("- Cut overshoot 60%", "60%", facts.replace("arm overshoot 20%", "belt overshoot 40%")),
                         "Cut belt overshoot 40%")

    def test_nothing_is_quoted_where_nothing_in_the_bank_counts_that(self):
        for line, value in (
                ("- Led IEC 62304 compliance, cutting audit findings by 70%", "70%"),
                ("- Led IEC 62304 compliance", "62304"),
                ("- Ran 12 services", "12"),
                ("- Hired 40 contractors", "40"),  # Do not use says 30, which is no fact to quote.
                ("- Shipped firmware 3x faster", "3x"),
                ("- Cut costs by $1.2 million", "1200000"),
                ("- Joined the firmware team in 2015", "2015"),
                ("- Certified to IEC 61511", "61511"),
                # The fact's own number is on the line already, so it isn't what the other one contradicts.
                ("- Mentored 3 junior firmware engineers and 5 senior engineers", "5"),
                ("", "5"), ("- No number here", "5")):
            with self.subTest(line=line):
                self.assertIsNone(self.near(line, value))

    def test_a_very_long_line_is_read_quickly(self):
        def read(times):
            self.near("- Mentored 5 junior firmware engineers " + "and reviewed designs " * times, "5")
        support.assert_linear(self, read, 1250)


class BlockedPanel(Panel):
    """A draft blocked for a number or a term, in a workspace whose facts count what it does."""
    NUMBER, TERM = "- Mentored 5 junior firmware engineers.", "- Ran the team's Kubernetes rota."

    def setUp(self):
        super().setUp()
        facts = self.facts.read_text(encoding="utf-8")
        self.facts.write_text(facts.replace("## Do not use", "## Research and teaching\n- Mentored 3 junior firmware engineers\n"
                                            "- Taught embedded lab sections to 120 undergraduate students\n"
                                            "- ICRA 2024, Best Paper finalist\n\n## Do not use", 1), encoding="utf-8")

    def blocked(self, *lines: str) -> dict:
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n" + "\n".join(lines) + "\n")["ok"])
        return self.detail()

    def add_facts(self, page) -> dict:
        """Presses Add it to your fact bank and reads what Achievements then shows."""
        page.click("#drawer .not-sourced button")
        page.wait_for_selector("#profile-view .profile-fact textarea")
        page.wait_for_function("() => document.activeElement && document.activeElement.matches('.profile-fact textarea')")
        return page.evaluate("""() => ({
          sections: Object.fromEntries([...document.querySelectorAll("#profile-view section.profile-employer")].map((s) =>
            [s.getAttribute("aria-label"), [...s.querySelectorAll(".profile-fact textarea")].map((i) => i.value)])),
          focus: document.activeElement.value,
          about: [...document.querySelectorAll("#profile-view .profile-fact-clash")].filter((n) => !n.hidden).map((n) => n.innerText),
          marked: [...document.querySelectorAll("#profile-view .profile-fact.clash textarea")].map((i) => i.value),
          described: (document.getElementById(document.activeElement.getAttribute("aria-describedby")) || {}).innerText || "",
          note: document.querySelector("#profile-view .callout.info[role=status]").innerText })""")


class SetAsideAnswers(Panel):
    """What the panel says once an answers.md you edited was set aside."""

    def test_its_new_name_is_said_once(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        kept = "Your edited answers.md is kept as answers.previous.md."
        answers.save_questions(self.conn, self.job, "Why us?")
        path = self.folder / answers.RECORD
        path.write_text(path.read_text(encoding="utf-8").replace("## Why us?", "## Why them?"), encoding="utf-8")
        answers.save_questions(self.conn, self.job, "Why us?\nWhat else?")
        for failed in (False, True):
            with self.subTest(failed=failed):
                if failed:
                    store.log_event(self.conn, self.job, answers.FAILED, f"0 of 2 answers passed the assay. {kept}")
                self.conn.commit()
                said = self.panel(lambda page, dialogs: page.locator("#drawer").inner_text())
                self.assertEqual(said.count(kept), 1)


class BlockedLines(BlockedPanel):
    """What the panel is given for a draft blocked for a number or a term: the fact beside each number (#584), and each
    line once with the section it fits (#585) and what the record says against it (#603)."""

    def test_each_blocked_number_carries_the_fact_it_contradicts(self):
        job = self.blocked("- Mentored 5 junior firmware engineers.", "- Ran 12 services.")
        values = {value["value"]: value for at in job["check_where"]["errors"] if at for value in at["values"]}
        self.assertEqual(values["5"]["fact"], {"text": "Mentored 3 junior firmware engineers", "says": "3"})
        self.assertNotIn("fact", values["12"])

    def test_to_do_says_the_number_your_facts_give(self):
        self.blocked("- Mentored 5 junior firmware engineers.")
        item = next(o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Blocked")
        self.assertEqual(item["detail"], "Refresh resume: 5 isn't in your facts, which say 3.")

    def test_each_line_is_listed_once_with_the_section_it_fits(self):
        job = self.blocked("- Taught 240 undergraduate students and ran 77 Kubernetes labs.", "- Mentored 5 junior firmware engineers.",
                           "- Simulated wheel slip in Python against 999 logged runs.")
        at = len(RESUME.rstrip("\n").split("\n")) + 1
        self.assertEqual([(line["file"], line["line"], line["text"], line["section"], line["facts"], line["against"])
                          for line in job["blocked_lines"]], [
            ("resume.md", at, "Taught 240 undergraduate students and ran 77 Kubernetes labs.", "Research and teaching",
             ["Taught embedded lab sections to 120 undergraduate students"], ""),
            ("resume.md", at + 1, "Mentored 5 junior firmware engineers.", "Research and teaching",
             ["Mentored 3 junior firmware engineers"], ""),
            ("resume.md", at + 2, "Simulated wheel slip in Python against 999 logged runs.", "Robotics and firmware",
             # The fact's 60 runs were what it was compared with, which this doesn't say, so it isn't said to disagree.
             [], "")])

    def test_a_line_the_record_contradicts_says_so(self):
        job = self.blocked("- Won the ICRA 2024 Best Paper Prize for Kubernetes.", "- Ran 12 services.")
        won, ran = job["blocked_lines"]
        self.assertIn("but your sources say", won["against"])
        self.assertIn("finalist", won["against"])
        self.assertEqual(ran["against"], "")

    def test_a_letters_paragraph_gives_only_the_sentence_that_was_blocked(self):
        letter = support.LETTER.replace("I would welcome a conversation", "I like robots. Last year I ran 77 launches. I would welcome a conversation")
        (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        self.assertFalse(self.draft(RESUME)["ok"])
        self.assertEqual([(line["file"], line["text"]) for line in self.detail()["blocked_lines"]],
                         [("cover-letter.md", "Last year I ran 77 launches.")])

    def test_a_draft_not_blocked_for_one_has_none(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertEqual(self.detail()["blocked_lines"], [])
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["blocked_lines"], [])

    def ways(self, page) -> list[str]:
        return page.locator("#drawer .not-sourced > ul li").all_inner_texts()

    def test_on_a_draft_claude_wrote_the_rewrite_comes_first(self):
        self.blocked(self.NUMBER)
        ways, quoted = self.panel(lambda page, dialogs: (self.ways(page), page.locator("#drawer .blocked-line").first.inner_text()))
        self.assertEqual(ways[0], "If it isn't true, Refresh resume rewrites it from your fact bank.")
        self.assertEqual(ways[1:], ["If it's true, add it to your fact bank."])
        self.assertIn("Your facts say: Mentored 3 junior firmware engineers", quoted)

    def test_on_a_draft_you_edited_it_offers_the_line_not_a_rewrite(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + f"\n{self.NUMBER}\n"})
        ways = self.panel(lambda page, dialogs: self.ways(page))
        self.assertEqual(ways, ["If your fact is right, change the line to match it.", "If it's true, add it to your fact bank."])
        self.assertFalse(any("rewrites it" in way for way in ways), ways)

    def test_a_term_gets_no_sum_example(self):
        self.blocked(self.TERM)
        said = self.panel(lambda page, dialogs: page.locator("#drawer .not-sourced").text_content())
        self.assertIn("in words your fact bank uses", said)
        self.assertNotIn("researchers", said)
        self.assertNotIn("a sum", said)

    def test_a_blocked_letter_names_its_own_rewrite(self):
        letter = support.LETTER.replace("I would welcome a conversation", "Last year I ran 77 launches. I would welcome a conversation")
        (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        self.assertFalse(self.draft(RESUME)["ok"])
        self.assertEqual(self.panel(lambda page, dialogs: self.ways(page))[0],
                         "If it isn't true, Refresh cover letter rewrites it from your fact bank.")

    def test_every_blocked_line_goes_to_the_section_it_fits(self):
        simulated = "- Simulated 999 drive faults in Python on the bench."
        self.blocked(self.NUMBER, simulated)
        before = self.facts.read_bytes()

        def look(page, dialogs):
            button = page.locator("#drawer .not-sourced button").first.inner_text()
            return button, self.add_facts(page)
        button, seen = self.panel(look)
        self.assertEqual(button, "Add 2 lines to your fact bank")
        teaching = seen["sections"]["Research and teaching"]
        # Beside the fact it disagrees with, and both marked.
        self.assertEqual(teaching[:2], ["Mentored 3 junior firmware engineers", self.NUMBER[2:]])
        self.assertEqual(seen["marked"], teaching[:2])
        self.assertEqual(seen["about"], ["Your facts also say “Mentored 3 junior firmware engineers”. If they measure the same thing, keep only the true one."])
        self.assertEqual(seen["sections"]["Robotics and firmware"][-1], simulated[2:])
        self.assertIn("2 lines from the blocked draft are added, under Research and teaching and Robotics and firmware.", seen["note"])
        self.assertIn("Nothing is saved until you press Save", seen["note"])
        self.assertEqual(self.facts.read_bytes(), before)

    def test_a_line_already_in_the_fact_bank_isnt_added_again(self):
        self.blocked(self.NUMBER)
        self.facts.write_text(self.facts.read_text(encoding="utf-8").replace("- Mentored 3 junior firmware engineers", self.NUMBER), encoding="utf-8")
        seen = self.panel(lambda page, dialogs: self.add_facts(page))
        self.assertEqual(seen["sections"]["Research and teaching"].count(self.NUMBER[2:]), 1)
        self.assertEqual(seen["focus"], self.NUMBER[2:])
        self.assertIn("in your fact bank already", seen["note"])

    def test_past_ten_lines_the_rest_are_named_as_left(self):
        self.blocked(*(f"- Ran {500 + n} bench tests." for n in range(12)))
        at = len(RESUME.rstrip("\n").split("\n")) + 11
        seen = self.panel(lambda page, dialogs: self.add_facts(page))
        self.assertEqual(sum(value.endswith("bench tests.") for facts in seen["sections"].values() for value in facts), 10)
        self.assertIn(f"Not added: resume.md, lines {at} and {at + 1}.", seen["note"])

    WON = "- Won the ICRA 2024 Best Paper Prize for Kubernetes."

    def test_a_line_the_record_contradicts_isnt_offered_to_the_fact_bank(self):
        job = self.blocked(self.WON)
        said, ways, buttons = self.panel(lambda page, dialogs: (
            page.locator("#drawer .blocked-line").all_inner_texts(), self.ways(page), page.locator("#drawer .not-sourced button").all_inner_texts()))
        self.assertEqual(len(said), 1, said)
        self.assertIn("Your sources say finalist: ", said[0])
        self.assertIn("but your sources say finalist", job["blocked_lines"][0]["against"])
        self.assertEqual(ways, ["Your record says otherwise. Refresh resume rewrites it from your fact bank."])
        self.assertEqual(buttons, ["Check again"])

    def test_only_the_lines_the_record_doesnt_contradict_are_added(self):
        job = self.blocked(self.WON, self.NUMBER)
        at = job["blocked_lines"][0]["line"]

        def look(page, dialogs):
            return self.ways(page), self.add_facts(page)
        ways, seen = self.panel(look)
        self.assertIn(f"If line {at + 1} is true, add it to your fact bank.", ways)
        self.assertIn(f"Refresh resume rewrites the lines from your fact bank. Line {at} goes against your record, so it has to change.", ways)
        self.assertFalse(any("Best Paper Prize" in value for facts in seen["sections"].values() for value in facts), seen["sections"])
        self.assertIn(self.NUMBER[2:], seen["sections"]["Research and teaching"])
        self.assertEqual(seen["described"], seen["about"][0])
        self.assertIn(f"Not added, since your fact bank says otherwise: resume.md, line {at}.", seen["note"])

    def test_every_warning_that_says_what_the_sources_say_is_read_for_its_line(self):
        # The two warnings that contradict a line, as checks.py words them, and those that only ask you to look.
        for line, warning, against in (
                ("- Won the 2024 \"Best\" Paper Prize, it's true", """Resume claims a win in 'Won the 2024 "Best" Paper Prize, it\\'s true', but your sources say finalist: 'x'. Say what the record says.""", True),
                ("- Secured $450K for the lab", "Resume gives you the credit for $450K in 'Secured $450K for the lab' ('Secured'), but your sources say it was shared: 'x'. Say what your part was, as they do.", True),
                ("- Secured $9K for the bench", "Resume gives you the credit for $450K in 'Secured $450K for the lab' ('Secured'), but your sources say it was shared: 'x'. Say what your part was, as they do.", False),
                ("- Ran 12 services", "Resume counts '12 services' in 'Ran 12 services', but your sources give 12 only for something else: 'x'. If 12 services is true, add it to your fact bank; if not, change the line.", False),
                ("- Ran 12 services", "Resume uses an em dash, which readers now take as a sign of unedited AI text.", False)):
            with self.subTest(warning=warning):
                self.assertEqual(drafts._contradicted(line, [warning]), warning if against else "")

    PEOPLE = "People management or hiring"
    DOUBTED = f"Your facts rule out “{PEOPLE}”. If this line is about something else and true, add it."

    def ruled_out(self, rule):
        facts = self.facts.read_text(encoding="utf-8")
        self.facts.write_text(facts.replace("- Safety certification, including ISO 26262\n", f"- Safety certification, including ISO 26262\n- {rule}\n"),
                              encoding="utf-8")

    def test_a_line_that_only_shares_a_word_with_unsupported_can_still_be_a_fact(self):
        self.addCleanup((WORKSPACE / "data" / "allowed-findings.json").unlink, missing_ok=True)
        self.ruled_out(self.PEOPLE)
        job = self.blocked("- Managed schedules with 97 teams across two shifts.")
        line = job["blocked_lines"][0]
        self.assertEqual((line["against"], line["ruled_out"]), ("", self.PEOPLE))

        def look(page, dialogs):
            return self.ways(page), page.locator("#drawer .not-sourced button").all_inner_texts(), self.add_facts(page)
        for allowing in (False, True):
            with self.subTest(allowed=allowing):
                if allowing:
                    [finding] = [warning for warning in job["check_result"]["warnings"] if "Managed schedules" in warning]
                    allowed.allow(self.job, finding, "These are timetables.")
                    self.assertEqual([row["finding"] for row in self.detail()["check_result"]["allowed"]], [finding])
                ways, buttons, seen = self.panel(look)
                self.assertEqual(ways, ["If it isn't true, Refresh resume rewrites it from your fact bank.", self.DOUBTED])
                self.assertEqual(buttons, ["Add it to your fact bank", "Check again"])
                self.assertIn("Managed schedules with 97 teams across two shifts.", [value for facts in seen["sections"].values() for value in facts])

    def test_each_doubted_line_is_named_beside_one_that_isnt(self):
        self.ruled_out(self.PEOPLE)
        job = self.blocked("- Managed spares for 97 line groups.", "- Rebuilt 97 drive test benches.", self.WON)
        at = job["blocked_lines"][0]["line"]
        self.assertEqual([(line["ruled_out"], bool(line["against"])) for line in job["blocked_lines"]], [(self.PEOPLE, False), ("", False), ("", True)])
        ways = self.panel(lambda page, dialogs: self.ways(page))
        self.assertIn(f"If line {at + 1} is true, add it to your fact bank.", ways)
        self.assertIn(f"Your facts rule out “{self.PEOPLE}”. If line {at} is about something else and true, add it.", ways)

    def test_a_term_on_a_doubted_line_can_be_approved_and_a_ruled_out_one_cant(self):
        self.ruled_out(self.PEOPLE)
        self.assertEqual(self.blocked("- Managed the team's Kubernetes schedules.")["terms_asked"], ["Kubernetes"])
        self.assertEqual(self.blocked("- Led ISO 26262 certification of the brakes.")["terms_asked"], [])

    def test_a_line_a_source_contradicts_isnt_offered_whatever_it_shares_a_word_with(self):
        doubt = "Resume may claim what you've ruled out in 'Managed 9 teams', but your sources say '- People management.' is unsupported. Take the claim out."
        against = "Resume makes an unsupported claim: 'Managed 9 teams'"
        for findings, expected in (([doubt], ("", "People management")), ([doubt, against], (against, "People management")), ([against, doubt], (against, "People management"))):
            with self.subTest(findings):
                self.assertEqual((drafts._contradicted("- Managed 9 teams", findings), drafts._ruled_out("- Managed 9 teams", findings)), expected)
        self.assertEqual(drafts._ruled_out("- Managed 8 teams", [doubt]), "")

    def test_a_line_under_unsupported_or_do_not_use_is_never_offered_either(self):
        job = self.blocked("- Led ISO 26262 certification with 77 audits.", f"- Ran {support.CONFIDENTIAL} on 78 rigs.", "- Ran 79 rigs.")
        self.assertEqual([bool(line["against"]) for line in job["blocked_lines"]], [True, True, False], job["blocked_lines"])
        self.assertIn("unsupported claim", job["blocked_lines"][0]["against"])
        self.assertIn("confidential term", job["blocked_lines"][1]["against"])

    def test_focus_is_on_the_first_added_line_with_the_note_beside_it(self):
        self.blocked(self.NUMBER, "- Simulated 999 drive faults in Python on the bench.")

        def look(page, dialogs):
            self.add_facts(page)
            return page.evaluate("""() => { const note = document.querySelector("#profile-view .callout.info[role=status]").getBoundingClientRect();
              return [document.activeElement.value, note.top >= 0 && note.bottom <= innerHeight,
                      document.activeElement.closest("section").contains(document.querySelector("#profile-view .callout.info[role=status]"))]; }""")
        focus, seen, beside = self.panel(look)
        self.assertTrue(focus.startswith("Simulated 999"), focus)
        self.assertTrue(beside)
        self.assertTrue(seen)


class OneEntryPerLine(BlockedPanel):
    """The red box says each blocked line once, with everything it's blocked for, then the ways out (#625, #624)."""
    LED = "- Led IEC 62304 certification for the drive platform, cutting audit findings by 70%."
    RAN = "- Ran the team's Kubernetes deployment for 12 services."
    UNSUPPORTED = "- Led ISO 26262 certification with 77 audits."

    def red(self, page) -> str:
        return page.locator("#drawer .callout.bad.verdict").inner_text()

    def test_each_line_is_quoted_once_with_all_its_reasons(self):
        self.blocked(self.UNSUPPORTED, self.RAN)
        at = len(RESUME.rstrip("\n").split("\n")) + 1
        red, rows = self.panel(lambda page, dialogs: (self.red(page), page.locator("#drawer .blocked-line").all_inner_texts()))
        self.assertEqual(rows, [
            f"resume.md, line {at}: {self.UNSUPPORTED[2:]}\nBlocked for: an unsupported claim, 26262, 77, ISO.",
            f"resume.md, line {at + 1}: {self.RAN[2:]}\nBlocked for: 12, Kubernetes."])
        for line in (self.UNSUPPORTED, self.RAN):
            self.assertEqual(red.count(line[2:]), 1)

    def test_the_ways_out_are_in_view_at_1280_by_800(self):
        self.blocked(self.UNSUPPORTED, self.RAN, self.NUMBER)

        def look(page, dialogs):
            page.set_viewport_size({"width": 1280, "height": 800})
            page.wait_for_timeout(200)
            return [page.locator("#drawer .verdict button").nth(i).bounding_box() for i in range(page.locator("#drawer .verdict button").count())], self.red(page)
        boxes, red = self.panel(look)
        self.assertEqual(len(boxes), 3, red)  # Add 2 lines, Check again and Approve Kubernetes; ISO is under Unsupported.
        for box in boxes:
            self.assertLessEqual(box["y"] + box["height"], 800)
        self.assertLessEqual(len(red.split()), 110, red)

    def test_past_four_lines_the_rest_are_folded(self):
        self.blocked(*(f"- Ran {500 + n} bench tests." for n in range(9)))
        shown, folded = self.panel(lambda page, dialogs: (page.locator("#drawer .blocked-line:visible").count(),
                                                          page.locator("#drawer .verdict summary").first.inner_text()))
        self.assertEqual((shown, folded), (4, "5 more lines"))

    def test_a_finding_about_no_line_is_said_as_it_is(self):
        no_link = self.blocked("- See https://nowhere.example.org for more.", self.RAN)
        whole = RESUME.replace("## Education", "## Schooling", 1)
        self.assertNotEqual(whole, RESUME)
        red = self.panel(lambda page, dialogs: self.red(page))
        link = next(error for error in no_link["check_result"]["errors"] if "link or domain" in error)
        self.assertIn(link.split(": ")[0], red)
        self.assertEqual(red.count("nowhere.example.org"), 1)
        self.assertFalse(self.draft(whole)["ok"])
        missing = [error for error in self.detail()["check_result"]["errors"] if "missing the" in error]
        self.assertTrue(missing)
        self.assertIn(missing[0], self.panel(lambda page, dialogs: self.red(page)))

    def test_every_finding_is_in_the_box_somehow(self):
        # Nothing the assay blocked for is lost to the shorter words, whatever its shape.
        job = self.blocked(self.UNSUPPORTED, self.RAN, f"- Ran {support.CONFIDENTIAL} on 78 rigs.", "- Holds [TBD] patents.", "- Shipped firmware 9x faster.")
        box = job["blocked_box"]
        said = " ".join([*box["other"], *(" ".join([*line["reasons"], *line["notes"]]) for line in box["lines"])])
        for word in ("unsupported claim", "77", "12", "Kubernetes", "78", support.CONFIDENTIAL, "TBD", "9x"):
            self.assertIn(word, said)

    def test_a_contact_line_that_isnt_yours_says_so_under_it_in_whole_sentences(self):
        # The line is above, and taking it out of the finding left "It reads : if that's your contact line" (#706).
        contact = re.search(r"^@ .*$", RESUME, re.M).group(0)
        old = contact.replace("@ ", "@ Portland, OR · ", 1)
        letter = re.sub(r"^(?!#).*$", old, support.LETTER, count=1, flags=re.M) if "@ " not in support.LETTER else support.LETTER.replace(contact, old)
        self.assertNotEqual(letter, support.LETTER)
        for file, resume, written in (("resume.md", RESUME.replace(contact, old), support.LETTER), ("cover-letter.md", RESUME, letter)):
            with self.subTest(file):
                (self.folder / "cover-letter.md").write_text(written, encoding="utf-8")
                self.assertFalse(self.draft(resume)["ok"])
                line = next(line for line in self.detail()["blocked_box"]["lines"] if line["text"].endswith(old[2:]))
                self.assertEqual((line["file"], line["notes"]), (file, [
                    "It isn't the contact line you've approved. If it's from before you changed it, change it to "
                    f"{contact!r} with Edit, or Draft again."]))
                self.assertIn(line["notes"][0], " ".join(self.panel(lambda page, dialogs: self.red(page)).split()))

    def test_a_finding_that_needs_what_it_quotes_keeps_it(self):
        long = "Maximiliana Featherstonehaugh-Rivera of Madison"
        for finding in (f"Cover letter signs off as {long!r}, but your name is Alex Rivera. Sign it with your name as it is now.",
                        f"Resume prints {long!r} as written: a citation inside a note's brackets isn't read."):
            with self.subTest(finding):
                self.assertEqual(drafts._shorter(finding, long), ("", finding, long))
        self.assertEqual(drafts._shorter(f"Resume has an unfilled placeholder: {long!r}", long), ("", "Resume has an unfilled placeholder", long))

    def test_a_line_that_moved_since_the_check_says_so_rather_than_guess(self):
        self.blocked(self.RAN)
        path = self.folder / "resume.md"
        path.write_text(path.read_text(encoding="utf-8").replace("12 services", "twelve services"), encoding="utf-8")
        box = self.detail()["blocked_box"]
        self.assertEqual(box["lines"], [])
        self.assertTrue(any(said.startswith("Resume has numbers not in the fact bank: 12. The draft has changed since this check")
                            for said in box["other"]), box)

    def test_a_very_long_line_is_quoted_around_what_blocked_it(self):
        self.blocked("- Reviewed " + "designs and notes and " * 60 + "ran 77 rigs " + "and read more notes " * 60 + "at last.")
        line, = self.detail()["blocked_box"]["lines"]
        self.assertLessEqual(len(line["text"]), 245)
        self.assertIn("77 rigs", line["text"])
        self.assertTrue(line["text"].startswith("…") and line["text"].endswith("…"), line["text"])

    LETTERED = support.LETTER.replace("I would welcome a conversation", "Last year I ran 77 launches. I would welcome a conversation")

    def edited(self, **files: str) -> str:
        (self.folder / "cover-letter.md").write_text(support.LETTER, encoding="utf-8")
        self.assertTrue(self.draft(RESUME)["ok"])
        drafts.save(self.conn, CFG, self.job, files)
        return self.panel(lambda page, dialogs: page.locator("#drawer .not-sourced").inner_text())

    def test_the_rewrite_that_would_lose_your_edit_is_the_blocked_documents(self):
        said = self.edited(letter=self.LETTERED)
        self.assertIn("Refresh cover letter would throw away your edit.", said)
        self.assertNotIn("Refresh resume", said)

    def test_a_blocked_resume_you_edited_names_its_own(self):
        said = self.edited(resume=RESUME.rstrip("\n") + f"\n{self.NUMBER}\n")
        self.assertIn("Refresh resume would throw away your edit.", said)
        self.assertNotIn("Refresh cover letter", said)

    def test_both_edited_and_blocked_name_both(self):
        said = self.edited(resume=RESUME.rstrip("\n") + f"\n{self.NUMBER}\n", letter=self.LETTERED)
        self.assertIn("Refresh resume and Refresh cover letter would throw away your edits.", said)


class SavedFromABlockedDraft(BlockedPanel):
    """Saving a blocked line as a fact asks once when your fact bank would then give two numbers for one thing, and goes
    back to the job it came from (#629)."""

    def save(self, page, line: str = "") -> None:
        """Writes `line` over the added fact, if it's given, and presses the save button."""
        self.add_facts(page)
        if line:
            page.keyboard.press("Control+A")
            page.keyboard.type(line)
        page.wait_for_function("() => document.querySelector('.profile-dirty.dirty')")
        page.click(".profile-foot button.primary")

    def back(self, page) -> list:
        """Waits for the check that runs by itself on the way back, and says where that left you: the tab, whether focus is
        on the verdict, the address, the toast and what a screen reader was told."""
        page.wait_for_function("() => document.getElementById('said').textContent.match(/checked again/i)")
        return page.evaluate("""() => [document.querySelector("#drawer [role=tab][aria-selected=true]").textContent,
          document.activeElement.matches("#drawer .verdict"), location.hash, document.getElementById("toast").innerText,
          document.getElementById("said").textContent]""")

    def tries(self) -> int:
        return self.detail()["fix_attempts"]

    def test_two_facts_that_disagree_are_asked_about_once(self):
        self.blocked(self.NUMBER)
        before = self.facts.read_bytes()

        def kept(page, dialogs):
            self.save(page)
            page.wait_for_timeout(300)
            return dialogs, page.evaluate("() => [document.activeElement.value, document.querySelector('.profile-foot button.primary').disabled]")
        asked, (focus, off) = self.panel(kept, accept=False)
        # The facts' own full stops aren't printed beside the question's (#662).
        self.assertEqual(asked, ["Your fact bank would say both “Mentored 3 junior firmware engineers” and “Mentored 5 junior firmware "
                                 "engineers”. Drafts could then use either. Save both?"])
        self.assertEqual((focus, off), (self.NUMBER[2:], False))
        self.assertEqual(self.facts.read_bytes(), before)

        def saved(page, dialogs):
            self.save(page)
            return self.back(page), dialogs
        (tab, focused, at, toast, said), asked = self.panel(saved)
        self.assertEqual(len(asked), 1, asked)
        self.assertEqual((tab, focused, at), ("Documents", True, f"#job-{self.job}"))
        self.assertEqual(said, "Saved, and checked again. It passes now.")
        self.assertNotIn("Check again", toast)
        self.assertIn(self.NUMBER, self.facts.read_text(encoding="utf-8"))

    def test_going_back_checks_the_draft_and_shows_the_pass(self):
        # The old red box, still asking for the lines just added, was what came back (#662).
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            self.save(page)
            self.back(page)
            return page.locator("#drawer .verdict").all_inner_texts(), page.locator("#drawer .not-sourced").count()
        verdicts, ways = self.panel(look)
        self.assertEqual((len(verdicts), ways), (1, 0), verdicts)
        self.assertTrue(verdicts[0].startswith("The assay passed this draft"), verdicts)
        self.assertEqual(self.detail()["status"], "ready")

    def test_a_draft_still_blocked_says_for_what_and_uses_no_try(self):
        self.blocked(self.NUMBER, "- Ran 77 rigs.")
        before = self.tries()

        def look(page, dialogs):
            # Only the first is kept, so the draft stays blocked for the other.
            self.add_facts(page)
            page.locator("#profile-view .profile-fact:has(textarea) button[aria-label='Remove Ran 77 rigs.']").click()
            page.wait_for_function("() => document.querySelector('.profile-dirty.dirty')")
            page.click(".profile-foot button.primary")
            return self.back(page)
        tab, focused, _at, toast, said = self.panel(look)
        self.assertEqual((tab, focused), ("Documents", True))
        # What it's blocked for is in the box, which has focus (#686).
        self.assertEqual((said, toast), ("Saved, and checked again. 1 line still blocked.",) * 2)
        self.assertEqual(self.tries(), before)

    def test_while_it_checks_the_panel_says_so_rather_than_the_old_verdict(self):
        self.blocked(self.NUMBER)
        go = threading.Event()
        finish = pipeline.finish_job

        def slow(*args, **kw):
            go.wait(20)
            return finish(*args, **kw)

        def look(page, dialogs):
            self.save(page)
            page.wait_for_selector("#drawer:not([hidden]) .verdict")
            page.wait_for_function("() => document.activeElement.matches('#drawer .verdict')")
            during = page.locator("#drawer .verdict").all_inner_texts(), page.locator("#drawer .not-sourced").count()
            go.set()
            return during, self.back(page)[1]
        with mock.patch.object(server, "finish_job", side_effect=slow):
            try:
                (verdicts, ways), focused = self.panel(look)
            finally:
                go.set()
        self.assertEqual((verdicts, ways), (["Saved to your fact bank. Checking the draft again…"], 0))
        self.assertTrue(focused)

    def test_leaving_while_it_checks_isnt_pulled_back(self):
        self.blocked(self.NUMBER)
        go = threading.Event()
        finish = pipeline.finish_job

        def slow(*args, **kw):
            go.wait(20)
            return finish(*args, **kw)

        def look(page, dialogs):
            self.save(page)
            page.wait_for_function("() => document.activeElement.matches('#drawer .verdict')")
            page.keyboard.press("Escape")
            go.set()
            page.wait_for_function("() => document.getElementById('said').textContent.match(/checked again/i)")
            return page.locator("#drawer").is_visible(), page.evaluate("() => document.getElementById('said').textContent")
        with mock.patch.object(server, "finish_job", side_effect=slow):
            try:
                shown, said = self.panel(look)
            finally:
                go.set()
        self.assertFalse(shown)
        self.assertIn(support.LETTER_ROLE[0], said)

    def test_a_check_that_was_refused_says_why_and_keeps_the_save(self):
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            page.route("**/action", lambda route: route.fulfill(status=400, content_type="application/json", body='{"error": "Not now."}'))
            self.save(page)
            page.wait_for_function("() => document.getElementById('refresh-error')?.textContent")
            page.wait_for_function("() => document.activeElement.matches('#drawer .verdict')")
            return page.locator("#refresh-error").inner_text(), page.locator("#drawer .verdict").first.inner_text()
        error, verdict = self.panel(look)
        self.assertIn("Saved to your fact bank, but the draft wasn't checked", error)
        self.assertIn("Not now.", error)
        # The old verdict stands, with its way to check again.
        self.assertIn("The assay blocked this draft", verdict)
        self.assertIn(self.NUMBER, self.facts.read_text(encoding="utf-8"))

    def test_nothing_is_asked_where_nothing_disagrees(self):
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            self.save(page, "Mentored 5 interns on the test bench")
            return self.back(page)[0], dialogs
        self.assertEqual(self.panel(look), ("Documents", []))

    def test_the_mark_follows_what_you_type(self):
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            self.add_facts(page)
            shown = "() => [...document.querySelectorAll('#profile-view .profile-fact-clash')].filter((el) => !el.hidden).map((el) => el.innerText)"
            marked = "() => document.querySelectorAll('#profile-view .profile-fact.clash').length"
            page.keyboard.press("Control+A")
            page.keyboard.type("Mentored 5 interns on the test bench")
            page.wait_for_function(f"() => !({shown})().length")
            gone = page.evaluate(marked)
            page.keyboard.press("Control+A")
            page.keyboard.type("Mentored 7 junior engineers")
            page.wait_for_function(f"() => ({shown})().length")
            return gone, page.evaluate(marked), page.evaluate(shown)
        gone, marked, said = self.panel(look)
        self.assertEqual((gone, marked), (0, 2))
        self.assertIn("Mentored 3 junior firmware engineers", said[0])

    def test_the_button_says_where_it_goes(self):
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            self.add_facts(page)
            page.wait_for_function("() => document.querySelector('.profile-dirty.dirty')")
            return page.locator(".profile-foot button.primary").inner_text()
        self.assertEqual(self.panel(look), "Save and go back to the job")

    def test_opened_any_other_way_it_saves_as_before(self):
        self.blocked(self.NUMBER)

        def look(page, dialogs):
            self.add_facts(page)
            page.click(".profile-foot button:text-is('Discard')")
            page.locator("#profile-view .profile-fact textarea").first.type(" and more")
            page.wait_for_function("() => document.querySelector('.profile-dirty.dirty')")
            return page.locator(".profile-foot button.primary").inner_text()
        self.assertNotIn("job", self.panel(look))

    def test_a_line_already_there_leaves_only_the_way_back(self):
        self.blocked(self.NUMBER)
        self.facts.write_text(self.facts.read_text(encoding="utf-8").replace("- Mentored 3 junior firmware engineers", self.NUMBER), encoding="utf-8")

        def look(page, dialogs):
            self.add_facts(page)
            page.click(".profile-foot button:text-is('Go back to the job')")
            return self.back(page), dialogs
        (tab, focused, _at, _toast, said), asked = self.panel(look)
        self.assertEqual((tab, focused, asked), ("Documents", True, []))
        # Nothing was saved just now, so it doesn't say so.
        self.assertEqual(said, "Checked again. It passes now.")


class ConfirmSaid(Panel):
    """Confirming a line says what the assay then found, as Save and check does, and puts focus on a named box (#597)."""
    SECOND = "- Firmware lead for the bench rebuild."

    def confirmed(self, resume: str) -> dict:
        self.assertFalse(self.draft(resume)["ok"])

        def look(page, dialogs):
            page.locator("#drawer .confirm-lines button[data-line]").first.click()
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Confirmed.')")
            return page.evaluate("""() => { const el = document.activeElement;
              return { said: document.getElementById("said").textContent, role: el.getAttribute("role"), cls: el.className,
                       name: (document.getElementById(el.getAttribute("aria-labelledby")) || {}).textContent || "",
                       live: document.querySelectorAll("#job-panel-documents [role=status], #job-panel-documents [aria-live]").length }; }""")
        return self.panel(look)

    def test_a_pass_is_said_with_what_the_other_ready_drafts_did(self):
        folder = WORKSPACE / "applications" / f"panel-other-{id(self)}"
        shutil.copytree(self.folder, folder)
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text(RESUME, encoding="utf-8")
        other = self.add(status="shortlisted", source_id="2", app_folder=folder.relative_to(WORKSPACE).as_posix(),
                         company=support.LETTER_ROLE[0], title=support.LETTER_ROLE[1], description="A posting.")
        self.conn.commit()
        self.assertTrue(pipeline.finish_job(self.conn, CFG, other)["ok"])
        self.conn.commit()
        seen = self.confirmed(CONFIRMABLE_RESUME)
        self.assertEqual(seen["said"], "Confirmed. It passes now. Your other ready draft was checked again with it "
                                       "too, and it still passes.")
        self.assertEqual((seen["role"], seen["name"]), ("group", "The assay passed this draft"))
        self.assertIn("passed", seen["cls"])

    def test_a_draft_still_blocked_says_for_what(self):
        seen = self.confirmed(CONFIRMABLE_RESUME.rstrip("\n") + "\n- Ran 77 rigs.\n")
        self.assertEqual(seen["said"], "Confirmed. 1 line still blocked.")
        self.assertEqual((seen["role"], seen["name"]), ("group", "Line confirmed"))
        # One region says it, so the box focus lands on isn't a second one.
        self.assertEqual(seen["live"], 0)

    def test_the_verdict_boxes_are_named_groups(self):
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])
        seen = self.panel(lambda page, dialogs: page.evaluate("""() => [...document.querySelectorAll("#drawer .verdict")].map((el) =>
          [el.getAttribute("role"), document.getElementById(el.getAttribute("aria-labelledby")).textContent])"""))
        self.assertEqual(seen, [["group", "The assay blocked this draft"]])


HEAR = """() => { window.heard = []; new MutationObserver(() => { const t = document.getElementById('said').textContent;
  if (t) window.heard.push(t); }).observe(document.getElementById('said'), { childList: true, characterData: true, subtree: true }); }"""


class RefusalsAreSaid(Panel):
    """What the panel shows of a refusal is read out too: its box isn't a live region, and focus is elsewhere (#726, #729)."""

    def test_i_applied_on_a_draft_blocked_meanwhile_says_nothing_was_recorded(self):
        self.assertTrue(self.draft(RESUME)["ok"])

        def look(page, _dialogs):
            page.evaluate(HEAR)
            self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 77 rigs.\n")["ok"])
            support.i_applied(page)
            page.wait_for_selector("#refresh-error .callout")
            page.wait_for_timeout(300)
            return " ".join(page.evaluate("window.heard")), page.inner_text("#refresh-error")
        heard, shown = self.panel(look)
        self.assertIn("Nothing was recorded.", shown)
        self.assertRegex(heard, r"This draft was checked again\. 1 line is blocked\. That didn't go through\. .*Nothing was recorded\.$")
        self.assertEqual(heard.count("Nothing was recorded"), 1)

    def test_every_button_whose_error_shows_there_says_it(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        no = "async () => { act = async () => { throw new Error('Not now.'); }; jobAction = act; "
        for press, said in (("tryAct(1, {})", "That didn't go through. Not now."),
                            ("tryAct(1, {}, \"Couldn't write the fill sheet\")", "Couldn't write the fill sheet. Not now."),
                            ("startAutofill(await api(`/api/job/${openJobId}`))", "Couldn't start filling the form. Not now."),
                            ("removeJob(await api(`/api/job/${openJobId}`))", "Couldn't remove it. Not now."),
                            ("startPrep(await api(`/api/job/${openJobId}`))", "Couldn't write the interview prep. Not now."),
                            ("rewriteRefused(REWRITES.resume, 'Not now.')", "Couldn't start Refresh resume. Not now.")):
            def look(page, _dialogs, press=press):
                page.evaluate(HEAR)
                page.evaluate(f"{no} await {press}; }}")
                page.wait_for_timeout(300)
                return page.evaluate("window.heard"), page.inner_text("#refresh-error")
            with self.subTest(press=press):
                heard, shown = self.panel(look)
                self.assertEqual(heard, [said])
                self.assertEqual(shown.split("\n")[0] + ". " + shown.split("\n")[-1], said)

    def test_one_function_fills_the_box(self):
        self.assertEqual(APP.count('fill($("refresh-error")'), 1)


class CheckAgain(Panel):
    """Check again says what it found, as confirming a line does, and leaves focus on the verdict (#631)."""
    NUMBER = "- Ran 77 rigs."

    def again(self, write: str | None = None, tab: str = "Documents", refuse: bool = False) -> dict:
        """Writes the resume while the panel is open, if one is given, then presses Check again by keyboard."""
        def look(page, dialogs):
            page.evaluate("() => { window.heard = []; new MutationObserver(() => { const t = document.getElementById('said').textContent; "
                          "if (t) window.heard.push(t); }).observe(document.getElementById('said'), { childList: true, characterData: true, subtree: true }); }")
            if write is not None:
                (self.folder / "resume.md").write_text(write, encoding="utf-8")
            if refuse:
                page.route("**/action", lambda route: route.fulfill(status=400, content_type="application/json", body='{"error": "Not now."}'))
            page.locator("#drawer button:visible:text-is('Check again')").first.focus()
            page.keyboard.press("Enter")
            page.wait_for_function("(no) => no ? document.getElementById('refresh-error').textContent : window.heard.length", arg=refuse)
            page.wait_for_timeout(200)
            return page.evaluate("""() => { const el = document.activeElement; return { heard: window.heard, cls: el.className,
              name: (document.getElementById(el.getAttribute("aria-labelledby")) || {}).textContent || "",
              top: el.getBoundingClientRect().top, error: document.getElementById("refresh-error").textContent }; }""")
        return self.panel(look, tab)

    def blocked(self) -> None:
        self.assertFalse(self.draft(RESUME.rstrip("\n") + f"\n{self.NUMBER}\n")["ok"])

    def test_a_draft_that_passes_now_is_said_to(self):
        self.blocked()
        seen = self.again(RESUME)
        self.assertEqual(seen["heard"], ["Checked again. It passes now."])
        self.assertEqual(seen["name"], "The assay passed this draft")

    def test_a_draft_still_blocked_says_for_what(self):
        self.blocked()
        seen = self.again()
        self.assertEqual(seen["heard"], ["Checked again. 1 line still blocked."])
        self.assertEqual(seen["name"], "The assay blocked this draft")
        self.assertGreaterEqual(seen["top"], 0)

    def test_a_ready_draft_that_changed_is_said_from_overview_too(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        (self.folder / "resume.md").write_text(RESUME.rstrip("\n") + f"\n{self.NUMBER}\n", encoding="utf-8")
        seen = self.again(tab="Overview")
        self.assertEqual(seen["heard"], ["Checked again. 1 line is blocked."])
        self.assertEqual(seen["name"], "The assay blocked this draft")

    def test_a_check_that_was_refused_says_why_and_nothing_else(self):
        self.blocked()
        seen = self.again(refuse=True)
        self.assertEqual(seen["heard"], ["Couldn't check this draft. Not now."])  # Read out as it's shown (#726).
        self.assertIn("Not now.", seen["error"])


class FoundSaid(unittest.TestCase):
    """What a check found, counted as the verdict's box counts it, for each shape of the box (#686)."""

    def said(self, was="needs_fix", errors=("e",), warnings=(), lines=(), other=(), confirmable=None):
        job = {"check_result": {"errors": list(errors), "warnings": list(warnings)},
               "blocked_box": {"lines": [{"file": file, "line": line} for file, line in lines], "other": list(other)},
               "confirmable": confirmable or {}}
        return node(["plural", "DRAFT_FILES", "foundSaid"], f"foundSaid({json.dumps(job)}, {json.dumps(was)})")

    def test_each_shape_of_the_box(self):
        resume, letter = ("resume.md", 4), ("cover-letter.md", 4)
        to_confirm = {"resume": [{"line": 4}, {"line": 9, "later": True}], "letter": [{"line": 2, "refused": "no"}]}
        for case, said in (
            # Four findings over one line are one line.
            ({"errors": ("a", "b", "c", "d"), "lines": (resume,)}, "1 line still blocked."),
            ({"lines": (resume, letter)}, "2 lines still blocked."),
            # A line quoted below to confirm is in the box's count, once, though it's also blocked for a number.
            ({"lines": (resume,), "confirmable": to_confirm}, "3 lines still blocked."),
            ({"lines": (resume,), "other": ("a",)}, "1 line still blocked, and 1 other problem."),
            # A finding about no one line, such as a PDF too long.
            ({"other": ("a", "b")}, "Still blocked: 2 problems."),
            ({}, "Still blocked."),
            ({"was": "ready", "lines": (resume,)}, "1 line is blocked."),
            ({"was": "ready", "lines": (resume, letter)}, "2 lines are blocked."),
            ({"was": "ready", "other": ("a",)}, "It's blocked now: 1 problem."),
            ({"errors": ()}, "It passes now."),
            ({"errors": (), "warnings": ("w", "v")}, "It passes now, with 2 things worth a look."),
        ):
            with self.subTest(case=case):
                self.assertEqual(self.said(**case), said)

    def test_a_check_with_no_verdict_says_so(self):
        for job in ({}, None):
            self.assertEqual(node(["plural", "DRAFT_FILES", "foundSaid"], f"foundSaid({json.dumps(job)}, 'ready')"),
                             "The check didn't finish. Documents says why.")


class BackFromTheFactBank(BlockedPanel):
    """Findings on one line are counted as the one line the box shows, wherever the check was asked for (#686)."""
    CLAIMS = "- Led IEC 62304 work, cutting audit findings by 71% over 78 rigs."

    def test_four_findings_on_one_line_are_one_line(self):
        job = self.blocked(self.CLAIMS)
        self.assertGreater(len(job["check_result"]["errors"]), 1)
        self.assertEqual(len(job["blocked_box"]["lines"]), 1)

        def look(page, dialogs):
            page.click("#drawer button:text-is('Check again')")
            page.wait_for_function("() => document.getElementById('said').textContent.includes('Checked again')")
            return (page.locator("#drawer .blocked-line").count(), page.evaluate("() => document.getElementById('said').textContent"),
                    page.locator("#toast").inner_text())
        self.assertEqual(self.panel(look), (1, *["Checked again. 1 line still blocked."] * 2))


class ConfirmedInTheVerdict(Panel):
    """The verdict on a draft that passed with a line you confirmed says so whenever you open it, not only right after (#637)."""
    SECOND = "- Firmware lead for the bench rebuild."

    def verdict(self) -> str:
        return self.panel(lambda page, _dialogs: page.locator("#drawer .verdict").inner_text())

    def test_it_keeps_the_line(self):
        self.confirm(HONEST)
        self.assertTrue(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.verdict(), "The assay passed this draft just now. Nothing it was checked against has changed since.\n\n"
                                         f"1 line passed because you confirmed it: “{HONEST[2:]}”")

    def test_two_are_listed_and_none_says_nothing(self):
        self.confirm(HONEST)
        self.confirm(self.SECOND)
        self.assertTrue(self.draft(CONFIRMABLE_RESUME.replace(HONEST, f"{HONEST}\n{self.SECOND}"))["ok"])
        said = self.verdict()
        self.assertIn("2 lines passed because you confirmed them:", said)
        self.assertEqual((said.count(HONEST[2:]), said.count(self.SECOND[2:])), (1, 1))
        self.assertTrue(self.draft(RESUME)["ok"])
        self.assertNotIn("confirmed", self.verdict())

    def test_right_after_confirming_it_says_it_once(self):
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])

        def look(page, _dialogs):
            page.locator("#drawer .confirm-lines button[data-line]").first.click()
            page.wait_for_selector("#drawer .callout.passed")
            return page.locator("#drawer .callout.passed").inner_text()
        said = self.panel(look)
        self.assertEqual(said.count(HONEST[2:]), 1)
        self.assertIn("1 line passed because you confirmed it", said)


class ReviewTheLine(Panel):
    """Review the blocked line lands on the line, not on the button that lets it past the check (#641)."""

    def test_focus_is_on_the_question_and_edit_is_the_next_tab(self):
        self.assertFalse(self.draft(CONFIRMABLE_RESUME)["ok"])
        self.assertEqual(self.detail()["blocked_fix"], "confirm")

        def look(page, dialogs):
            page.focus("#drawer .job-actions .btn.primary")
            page.keyboard.press("Enter")
            page.wait_for_function("() => document.activeElement.matches('.confirm-lines')")
            named = page.evaluate("() => [document.activeElement.getAttribute('role'), document.getElementById(document.activeElement.getAttribute('aria-labelledby')).textContent]")
            page.keyboard.press("Enter")
            page.wait_for_timeout(100)
            asked = list(dialogs)
            page.keyboard.press("Tab")
            return named, asked, page.evaluate("() => document.activeElement.textContent")
        self.assertEqual(self.panel(look, "Overview", accept=False), (["group", "Is this line true as written?"], [], "Edit the draft"))


class LineQuotedOnce(Panel):
    """The line offered to confirm is quoted where it's confirmed, and the verdict above only points there (#564)."""

    def red(self, *lines: str) -> tuple[str, str, int]:
        self.assertFalse(self.draft(CONFIRMABLE_RESUME.rstrip("\n") + "".join(f"\n{line}" for line in lines) + "\n")["ok"])
        return self.panel(lambda page, dialogs: (
            page.locator("#drawer .callout.bad").inner_text(), page.locator("#drawer .confirm-lines").inner_text(),
            page.locator("#drawer .callout.bad li").count()))

    def test_the_only_finding_is_said_as_one_line_to_confirm(self):
        red, below, items = self.red()
        self.assertIn("1 line to confirm, below. It's blocked for a title or a role.", red)
        self.assertEqual(items, 0)
        self.assertNotIn(HONEST[2:], red)
        self.assertEqual(below.count(HONEST[2:]), 1)

    def test_two_lines_are_counted(self):
        red, _below, _items = self.red("- Firmware lead for the bench rebuild.")
        self.assertIn("2 lines to confirm, below. They're blocked for a title or a role.", red)
        self.assertNotIn("bench rebuild", red)

    def test_with_another_finding_each_line_is_still_quoted_once(self):
        titled = "- Firmware lead for 77 bench rebuilds."
        red, below, _items = self.red("- Ran 78 rigs.", titled)
        self.assertIn("2 lines to confirm, below.", red)
        self.assertEqual(red.count("Ran 78 rigs."), 1)
        # Blocked for its number too, the line to confirm is named above and quoted below.
        self.assertRegex(red, r"resume\.md, line \d+, quoted below\nBlocked for: 77\.")
        self.assertNotIn(titled[2:], red)
        self.assertEqual(below.count(titled[2:]), 1)
        self.assertNotIn(HONEST[2:], red)


class SaidOnce(Panel):
    """Settings and Profile say a thing once, with no config-file words or backticks where a name on the page will do (#666)."""

    def at(self, tab, wait):
        def look(page, _dialogs):
            page.evaluate("(tab) => { closeDrawer(); showTab(tab); }", tab)
            page.wait_for_selector(wait)
            page.wait_for_load_state("networkidle")
            return page.inner_text("main")
        return self.panel(look, "Overview")

    def test_a_section_doesnt_repeat_its_heading(self):
        self.assertNotIn("the ones blocked most often first", self.at("profile/blocked", ".profile-form"))
        said = self.at("profile/coverage", ".profile-form")
        self.assertIn("The share is weighted by how many postings ask.", said)
        self.assertNotIn("What each kind of role's postings ask for", said)

    def test_the_ai_usage_review_with_nothing_gathered(self):
        folder = WORKSPACE / "profile" / "ai-usage"
        kept = folder.with_name("ai-usage-kept")
        folder.rename(kept)
        self.addCleanup(kept.rename, folder)
        said = self.at("profile/ai_usage", "section[aria-label='The review']")
        self.assertEqual(said.count("Gather the evidence first."), 1)
        for gone in ("No evidence has been gathered yet", "`", "hide a line but not edit", "undefined", "under [ai_usage]"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, said)
        for label in ("Claude Code transcripts", "Git repositories", "Author emails", "Why you can't edit it"):
            with self.subTest(label=label):
                self.assertIn(label.lower(), said.lower())  # Some headings are drawn in capitals.

    def test_settings(self):
        said = self.at("settings/claude", "#settings-form h2")
        self.assertEqual(said.count("Each Claude button says"), 1)
        self.assertIn("Used when Look up how long a skill has existed is on, under Daily run.", said)
        self.assertNotIn("[skills]", said)
        self.assertNotIn("lists what's known", self.at("settings/run", "#pause-panel"))

    def test_industries_with_no_official_numbers_says_so_once(self):
        with mock.patch.object(market, "industry_titles", side_effect=market.Unavailable(market.NO_LIST)), \
                mock.patch.object(market, "areas", side_effect=market.Unavailable(market.NO_LIST)):
            said = self.at("industries", "#industries-view details")
        self.assertEqual(said.count("The official numbers can't be downloaded right now. Reload tries again."), 1)
        self.assertNotIn("Official numbers", said)
        self.assertNotIn("Counts ", said)


class SaidAsWork(Panel):
    """A title your record doesn't hold is answered with the rule and no example: one made from the line was broken
    English for one title after another (#605, #675)."""

    def test_every_title_gets_the_rule_alone(self):
        for title, rest in (("Acting Director of Firmware", "for the warehouse program"), ("VP of Engineering", "for a 40-person group"),
                            ("Head of Robotics", "for the program"), ("Controls Engineer", "for 3 drive families"),
                            ("Tech lead", "of a 6-person team")):
            with self.subTest(title=title):
                self.assertFalse(self.draft(RESUME.replace("- Software lead on 3 robot launches.", f"- {title} {rest}.", 1))["ok"])
                notes = self.panel(lambda page, _dialogs: page.locator("#drawer .confirm-as-work").all_inner_texts())
                self.assertEqual(len(notes), 1)
                self.assertTrue(notes[0].endswith(" a title your record doesn't hold. If you didn't hold it, say it as the work you did, "
                                                  "not as the title."), notes)


if __name__ == "__main__":
    unittest.main()
