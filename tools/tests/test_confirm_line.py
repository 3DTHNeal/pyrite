"""Confirming a blocked line as honest (#417): the title and role rules stay strict, and a line they block that you
say is true goes into the fact bank under "Confirmed lines". It lets through that line as written and nothing else,
"Do not use" and "Unsupported" stay absolute, and only you, with a code, can add one."""
import json
import re
import shutil
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, RESUME, WORKSPACE, Base

from pyrite import checks, claude_code, confirm, confirmed, daily, dashkey, drafts, factsdoc, generic, notify, pipeline, profile, server, store, tasks

HONEST = "- Firmware lead on 3 robot launches."
FALSE_TITLE_LINE = "- Software lead on 3 robot launches."
BLOCKED_RESUME = RESUME.replace(FALSE_TITLE_LINE, HONEST, 1)
COMPANY, TITLE = support.LETTER_ROLE
# With "\n" line endings, whichever ones git checked the example out with: Git for Windows writes "\r\n".
FACTS = (WORKSPACE / "profile" / "facts.md").read_text(encoding="utf-8")


def check(resume: str, facts: str = FACTS, posting: str = "", kind: str = "resume.md") -> list[str]:
    """What blocks the resume with `facts` as the fact bank's text, read as check_application reads it."""
    return both(resume, facts, posting, kind)[0]


def both(resume: str, facts: str = FACTS, posting: str = "", kind: str = "resume.md") -> tuple[list[str], list[str]]:
    """What blocks it, and what's worth a look."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(WORKSPACE / "profile", root / "profile")
        (root / "profile" / "facts.md").write_text(facts, encoding="utf-8", newline="")
        with checks.judged_in(root):
            sources, record, _ = checks._sealed_sources(CFG)
            found = checks.check_drafts({kind: resume}, CFG, sources, record, COMPANY, TITLE, posting)
            return found[kind]


def listed(resume: str, facts: str = FACTS, cfg: dict = CFG, kind: str = "resume.md") -> list[dict]:
    """Every line the panel lists, with a button or, under "refused", the reason it has none."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(WORKSPACE / "profile", root / "profile")
        (root / "profile" / "facts.md").write_text(facts, encoding="utf-8", newline="")
        with checks.judged_in(root):
            sources, record, _ = checks._sealed_sources(cfg)
            return checks.confirmable({kind: resume}, cfg, sources, record, COMPANY, TITLE,
                                      confirmed=checks.confirmed_lines(cfg, facts)).get(kind, [])


def offered(resume: str, facts: str = FACTS, kind: str = "resume.md") -> list[dict]:
    """The lines the panel offers to confirm, each with its button."""
    return [entry for entry in listed(resume, facts, kind=kind) if not entry.get("refused")]


def refused(resume: str, facts: str = FACTS, cfg: dict = CFG) -> dict[str, str]:
    """The lines the panel lists without a button, each with the reason it gives."""
    return {entry["text"]: entry["refused"] for entry in listed(resume, facts, cfg) if entry.get("refused")}


class TheCheck(unittest.TestCase):
    def test_the_line_is_blocked_until_you_confirm_it_and_then_passes_as_written(self):
        before = check(BLOCKED_RESUME)
        self.assertTrue(any("'Firmware lead'" in error for error in before), before)
        facts = confirmed.add(FACTS, HONEST)
        self.assertEqual(check(BLOCKED_RESUME, facts), [])
        # A fact bank in Windows line endings reads the same.
        crlf = FACTS.replace("\n", "\r\n")
        self.assertEqual(check(BLOCKED_RESUME, crlf), before)
        self.assertEqual([entry["text"] for entry in offered(BLOCKED_RESUME, crlf)], [HONEST])
        self.assertEqual(check(BLOCKED_RESUME, confirmed.add(crlf, HONEST)), [])

    def test_the_same_line_with_markup_a_citation_or_other_spacing_is_the_same_line(self):
        facts = confirmed.add(FACTS, HONEST)
        for line in ("- **Firmware lead** on 3 robot launches.", "* Firmware lead  on 3 robot launches.",
                     "- **Firmware lead on 3 robot launches.**"):
            with self.subTest(line):
                self.assertEqual(check(RESUME.replace(FALSE_TITLE_LINE, line, 1), facts), [])

    def test_a_line_changed_in_any_word_or_number_is_blocked_again(self):
        facts = confirmed.add(FACTS, HONEST)
        for line in ("- Firmware lead on 7 robot launches.", "- Firmware lead on 3 robot launches",
                     "- Senior Firmware lead on 3 robot launches.", "- firmware lead on 3 robot launches.",
                     "- Firmware lead on 3 robot launches, and VP of Engineering.",
                     # Folded as the checks read text, these would read as the line, but they print differently.
                     "- Firmware lead on ３ robot launches.", "- Fírmware lead on 3 robot launches.",
                     "- Firmware lead on 3 robot\u2028launches.",
                     # The builder prints a lone * or _, so a line with one prints differently (only **...** is bold).
                     "- Firmware lead on 3* robot launches.", "- Firmware lead on 3 robot launches.*",
                     "- Firmware lead on 3_ robot launches.", "- Firmware *lead* on 3 robot launches.",
                     "- Firmware lead on _3_ robot launches."):
            with self.subTest(line):
                self.assertTrue(check(RESUME.replace(FALSE_TITLE_LINE, line, 1), facts))

    def test_only_paired_double_asterisks_are_left_out_when_lines_are_compared(self):
        self.assertEqual(confirmed.key("- **Firmware lead** on 3 robot launches."), HONEST[2:])
        for line in ("- Firmware lead on 3* robot launches.", "- Firmware lead on 3 robot launches_",
                     "- Firmware *lead* on 3 robot launches.", "- Firmware lead on 3*7* robot launches."):
            with self.subTest(line):
                self.assertNotEqual(confirmed.key(line), HONEST[2:])
                self.assertIn("*" if "*" in line else "_", confirmed.key(line))

    def test_a_confirmed_line_approves_nothing_on_any_other_line(self):
        facts = confirmed.add(FACTS, HONEST)
        for line in ("- Served as Firmware lead.", "- Firmware lead on the bench rebuild.", "- My Firmware lead experience."):
            with self.subTest(line):
                resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", line, 1)
                self.assertTrue(check(resume, facts), line)
        # Nor is it a source: no check reads its words, titles or numbers.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(WORKSPACE / "profile", root / "profile")
            (root / "profile" / "facts.md").write_text(facts, encoding="utf-8", newline="")
            with checks.judged_in(root):
                self.assertNotIn("Firmware lead", checks._read_sources(CFG))
                self.assertNotIn("Firmware lead", checks.fact_bank(CFG))
                self.assertNotIn(("firmware", "lead"), checks.known_titles(checks._read_sources(CFG)))

    def test_a_fact_id_written_on_a_confirmed_line_by_hand_cites_nothing(self):
        facts = confirmed.add(FACTS, HONEST).replace(HONEST[2:], HONEST[2:] + " {#launches}")
        self.assertIn("{#launches}", facts)
        cited = RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", "- Shipped 37 builds. [#launches]", 1)
        self.assertTrue(any("[#launches]" in error or "37" in error for error in check(cited, facts)))

    def test_confirming_covers_the_title_and_role_findings_and_nothing_else(self):
        # A confirmed line is still held to the fact bank for its numbers, terms and citations, and to "Do not use" and
        # "Unsupported" however those catch it: by a pattern, or only because its number or name has no source.
        do_not_use = FACTS.replace("## Do not use\n", "## Do not use\n- the 4.2M dollar contract value\n", 1)
        self.assertNotEqual(do_not_use, FACTS)
        cases = [
            ("- Firmware lead on 37 robot launches.", FACTS, "", "37"),
            ("- Firmware lead, keeping fleet uptime at 99.95 percent.", FACTS, "", "99.95"),
            ("- Firmware lead on the 4.2M dollar contract.", do_not_use, "", "4200000"),
            ("- Firmware lead for the Pinecrest Logistics fleet rollout.", FACTS, "", "Pinecrest"),
            ("- Firmware lead on 3 robot launches with Kubernetes and Rust.", FACTS, "", "Kubernetes"),
            ("- Firmware lead on 3 robot launches using Zephyr.", FACTS, "Firmware on Zephyr RTOS.", "Zephyr"),
            (f"- Firmware lead for the {support.CONFIDENTIAL} robots.", FACTS, "", support.CONFIDENTIAL),
            ("- Firmware lead for ISO 26262 safety certification.", FACTS, "", "unsupported claim"),
        ]
        for line, facts, posting, named in cases:
            with self.subTest(line):
                resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
                after = check(resume, confirmed.add(facts, line), posting)
                self.assertFalse(any("'Firmware lead'" in error for error in after), after)
                self.assertTrue(any(named.lower() in error.lower() for error in after), after)
                # And the panel says confirming covers only the title finding, and what goes on blocking the line.
                for entry in listed(resume, facts):
                    self.assertTrue(all("Firmware lead" in error for error in entry["errors"]), entry)
                    self.assertTrue(any(named.lower() in error.lower() for error in entry["still"]), entry)

    def test_a_line_with_a_citation_is_offered_and_its_citation_still_checked(self):
        facts = FACTS.replace("- Software lead on 3 robot launches", "- Software lead on 3 robot launches {#launches}", 1)
        self.assertNotEqual(facts, FACTS)
        cited = "- Firmware lead on 3 robot launches. [#launches]"
        resume = RESUME.replace(FALSE_TITLE_LINE, cited, 1)
        self.assertEqual([entry["text"] for entry in offered(resume, facts)], [cited])
        self.assertEqual(offered(resume, facts)[0]["stored"], HONEST[2:])
        with_it = confirmed.add(facts, cited)
        mine = [error for error in check(resume, with_it) if "Firmware lead" in error]
        self.assertEqual(mine, [])
        for line, said in (("- Firmware lead on 3 robot launches. [#nope]", "[#nope]"),
                           ("- Firmware lead on 3 robot launches.", "no fact cited")):
            with self.subTest(line):
                errors = check(RESUME.replace(FALSE_TITLE_LINE, line, 1), with_it)
                self.assertTrue(any(said in error and "Firmware lead on 3" in error for error in errors), errors)

    def test_do_not_use_and_unsupported_stay_absolute(self):
        confidential = f"- Firmware lead for the {support.CONFIDENTIAL} robots."
        unsupported = "- Firmware lead for ISO 26262 safety certification."
        for line in (confidential, unsupported):
            with self.subTest(line):
                resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
                self.assertEqual(offered(resume), [], "never offered to confirm")
                self.assertIn("Do not use", refused(resume)[line])
                # Written in by hand, it's still blocked for what it names.
                errors = check(resume, confirmed.add(FACTS, line))
                self.assertTrue(any("confidential" in e or "unsupported claim" in e for e in errors), errors)

    def test_only_lines_the_check_blocks_for_a_title_or_role_are_offered(self):
        resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.",
                                        "- Reported to the Firmware lead, and shipped 99 builds.", 1)
        found = offered(resume)
        self.assertEqual([entry["text"] for entry in found], [HONEST])
        self.assertEqual(found[0]["stored"], HONEST[2:])
        self.assertTrue(all("Firmware lead" in error for error in found[0]["errors"]))
        self.assertEqual(found[0]["still"], [])  # Nothing else on it is blocked, though another line's 99 is.
        # Once confirmed it isn't offered again, and a line blocked only for a number never is.
        self.assertEqual(listed(resume, confirmed.add(FACTS, HONEST)), [])

    def test_the_same_title_on_two_lines_offers_both(self):
        second = "- Firmware lead for the bench rebuild."
        resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", second, 1)
        self.assertEqual({entry["text"] for entry in offered(resume)}, {HONEST, second})

    def test_past_ten_lines_each_is_still_checked_for_what_blocks_it(self):
        # Past the first ten, a line was listed with only the count as its reason, whether or not the check blocked it,
        # and whatever else kept it from being confirmed (#434).
        bullets = [row for row in RESUME.split("\n") if row.startswith("- ")]
        resume = RESUME
        for number, bullet in enumerate(bullets[:12]):
            resume = resume.replace(bullet, f"- Firmware lead for the bench rebuild, part {'abcdefghijkl'[number]}.", 1)
        resume = resume.replace(bullets[12], "- Firmware lead at northbridge robotics.", 1)
        found = listed(resume)
        self.assertEqual(len([entry for entry in found if not entry.get("refused")]), checks.CONFIRMABLE_LINES)
        late = {entry["text"]: entry["refused"] for entry in found if entry.get("refused")}
        self.assertIn("only a title", late["- Firmware lead at northbridge robotics."])
        self.assertEqual(sum(f"first {checks.CONFIRMABLE_LINES} such lines" in why for why in late.values()), 2, late)

    def test_past_ten_lines_the_first_ten_are_offered_and_the_rest_say_why_not(self):
        bullets = [row for row in RESUME.split("\n") if row.startswith("- ")]
        self.assertGreaterEqual(len(bullets), 12)
        resume = RESUME
        for number, bullet in enumerate(bullets[:12]):
            resume = resume.replace(bullet, f"- Firmware lead for the bench rebuild, part {'abcdefghijkl'[number]}.", 1)
        found = listed(resume)
        self.assertEqual(len([entry for entry in found if not entry.get("refused")]), checks.CONFIRMABLE_LINES)
        rest = [entry for entry in found if entry.get("refused")]
        self.assertEqual(len(rest), 12 - checks.CONFIRMABLE_LINES)
        self.assertTrue(all(f"first {checks.CONFIRMABLE_LINES} such lines" in entry["refused"] for entry in rest), rest)

    def test_past_ten_lines_the_check_runs_no_more_times_however_many_lines_there_are(self):
        # #465: each line the check blocked cost a check of its own, past the first ten too, so opening the panel of a
        # draft with many such lines took seconds per dozen lines.
        bullets = [row for row in RESUME.split("\n") if row.startswith("- ")]
        resume = RESUME
        for number, bullet in enumerate(bullets):
            resume = resume.replace(bullet, f"- Firmware lead for the bench rebuild, part {chr(ord('a') + number)}.", 1)
        resume += "".join(f"\n- Firmware lead for the test rig, stage {chr(ord('a') + number)}." for number in range(20))
        with mock.patch.object(checks, "check_drafts", wraps=checks.check_drafts) as spy:
            found = listed(resume)
        self.assertEqual(len(found), len(bullets) + 20)
        self.assertEqual(len([entry for entry in found if not entry.get("refused")]), checks.CONFIRMABLE_LINES)
        # One more reads what the lines past them are blocked for between them (#472).
        self.assertLessEqual(spy.call_count, 3 + 2 * checks.CONFIRMABLE_LINES)
        late = [entry for entry in found if entry.get("refused")]
        self.assertTrue(all(f"first {checks.CONFIRMABLE_LINES} such lines" in entry["refused"] for entry in late), late)
        self.assertTrue(all(any("Firmware lead" in error for error in entry["errors"]) for entry in late), late)

    def test_lines_that_cant_be_confirmed_cost_no_check_of_their_own(self):
        # #472: each line refused, here for naming a "Do not use" term, still ran a check of the whole draft for what
        # else blocks it, so a draft that kept naming a confidential project took seconds per dozen lines.
        resume = RESUME + "".join(f"\n- Firmware lead on the Bluebird program, phase {chr(ord('a') + number)}."
                                  for number in range(20))
        with mock.patch.object(checks, "check_drafts", wraps=checks.check_drafts) as spy:
            found = listed(resume)
        late = [entry for entry in found if "Bluebird" in entry["text"]]
        self.assertEqual(len(late), 20, found)
        self.assertLessEqual(spy.call_count, 4)
        self.assertTrue(all(entry["refused"] == checks.ABSOLUTE for entry in late), late)
        self.assertTrue(all(any("'Firmware lead'" in error for error in entry["errors"]) for entry in late), late)
        # What else blocks it is still said, from the findings that quote it.
        self.assertTrue(all(any("'Bluebird'" in error for error in entry["still"]) for entry in late), late)

    def test_a_line_listed_without_a_check_of_its_own_doesnt_take_another_lines_finding(self):
        # #472: a line that can't be confirmed took its findings from what they quote, so a line naming someone else's
        # title showed the finding of the line that claims it.
        colleague = "- Reported to the Firmware lead on the Bluebird program."
        resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", colleague, 1)
        self.assertIn("'Firmware lead'", " ".join(check(resume)))
        found = listed(resume)
        self.assertEqual([entry["text"] for entry in found], [HONEST], found)
        # Nor that of a line past the first ten, which isn't checked on its own either.
        bullets = [row for row in RESUME.split("\n") if row.startswith("- ")]
        resume = RESUME
        for number, bullet in enumerate(bullets[:11]):
            resume = resume.replace(bullet, f"- Firmware lead for the bench rebuild, part {'abcdefghijk'[number]}.", 1)
        resume = resume.replace(bullets[11], colleague, 1)
        found = listed(resume)
        self.assertNotIn(colleague, [entry["text"] for entry in found], found)
        self.assertEqual(len([entry for entry in found if entry.get("later")]), 1, found)

    def test_lines_past_the_first_ten_are_marked_to_be_listed_once(self):
        # #472: each line past the first ten came with its own copy of the same paragraph, 150 of them for 150 lines.
        bullets = [row for row in RESUME.split("\n") if row.startswith("- ")]
        resume = RESUME
        for number, bullet in enumerate(bullets[:12]):
            resume = resume.replace(bullet, f"- Firmware lead for the bench rebuild, part {'abcdefghijkl'[number]}.", 1)
        resume = resume.replace(bullets[12], "- Firmware lead at northbridge robotics.", 1)
        found = listed(resume)
        late = [entry for entry in found if entry.get("later")]
        self.assertEqual(len(late), 2, found)
        self.assertTrue(all(f"first {checks.CONFIRMABLE_LINES} such lines" in entry["refused"] for entry in late), late)
        # One refused for itself isn't one of them: it says its own reason.
        self.assertFalse(any(entry.get("later") for entry in found if "northbridge" in entry["text"]), found)

    def test_a_licence_the_master_resume_doesnt_list_isnt_refused_as_only_a_title(self):
        # #475: it was refused as "only a title ... Add a title you held to your master resume", which isn't what's
        # wrong with it: the master resume needs it under a heading for licences.
        licence = "- Registered Nurse (NMC), 2012 – present"
        facts = FACTS.replace("## Robotics and firmware", f"## Licences\n{licence}\n\n## Robotics and firmware", 1)
        resume = RESUME.replace("## Education", f"## Certifications\n{licence}\n\n## Education", 1)
        found = [entry for entry in listed(resume, facts) if entry["text"] == licence]
        self.assertEqual(len(found), 1, listed(resume, facts))
        self.assertNotIn("only a title", found[0]["refused"])
        self.assertIn("licence", found[0]["refused"])
        self.assertIn("master resume", found[0]["refused"])

    def test_a_line_too_long_to_confirm_is_listed_with_the_reason(self):
        paragraph = ("As Firmware lead on the bench rebuild, I " + "kept the motor-control tests running on every merge, "
                     * 14).rstrip(", ") + "."
        self.assertGreater(len(paragraph), confirmed.MAX_LINE)
        letter = support.LETTER.replace("I would welcome a conversation about the role.", paragraph, 1)
        self.assertIn(paragraph, letter)
        self.assertTrue(any("'Firmware lead'" in error for error in check(letter, kind="cover-letter.md")))
        found = listed(letter, kind="cover-letter.md")
        self.assertEqual(len(found), 1, found)
        self.assertIn(f"over {confirmed.MAX_LINE} characters", found[0]["refused"])

    def test_with_facts_md_not_a_source_nothing_can_be_confirmed_and_it_says_why(self):
        cfg = {**CFG, "guard": {**CFG["guard"], "approved_sources": [rel for rel in CFG["guard"]["approved_sources"]
                                                                      if rel != checks.FACTS_FILE]}}
        found = listed(BLOCKED_RESUME, cfg=cfg)
        self.assertEqual([entry["text"] for entry in found], [HONEST])
        self.assertIn("approved_sources", found[0]["refused"])

    def test_a_line_that_is_only_a_title_is_never_confirmed(self):
        # Confirmed, it would pass as a headline, a letter's signature title or a role line under any employer.
        for line in ("Firmware lead", "**Firmware lead**", "- Firmware lead.", "Firmware lead, Northbridge Robotics, 2021",
                     "**Firmware lead**, Northbridge Robotics, 2021", "Firmware lead at Northbridge Robotics (interim)",
                     "Director of Firmware", "Interim Director of Firmware, 2019 – 2021", "Firmware lead (9 months)",
                     "I was Director of Firmware.", "Director of Firmware, firmware team", "DIRECTOR OF FIRMWARE",
                     "Director of Firmware | Northbridge Robotics", "Dir. of Firmware; VP of Engineering"):
            with self.subTest(line):
                resume = RESUME.replace(FALSE_TITLE_LINE, f"- Shipped the bench rebuild.\n{line}", 1)
                self.assertTrue(check(resume))
                self.assertEqual(offered(resume), [])
                self.assertIn("only a title", refused(resume).get(line.strip(), ""), listed(resume))
                with self.assertRaisesRegex(ValueError, "only a title"):
                    confirmed.add(FACTS, line)
        # Written in by hand, it confirms nothing: not under the name, nor anywhere else.
        facts = FACTS.replace("## Do not use", "## Confirmed lines\n- Firmware lead\n- Director of Firmware\n\n## Do not use")
        self.assertEqual(confirmed.keys(facts), frozenset())
        headline = RESUME.replace("= Principal Firmware Engineer | Motor Control, Simulation and AI-Assisted Development\n",
                                  "Director of Firmware\n", 1)
        self.assertNotEqual(headline, RESUME)
        self.assertTrue(check(headline, facts))
        self.assertTrue(check(RESUME.replace(FALSE_TITLE_LINE, "Firmware lead", 1), facts))
        # A line that says what you did there is no bare title.
        for line in (HONEST, "- Firmware lead for the bench rebuild.", "- Interim Firmware lead, rebuilding the test bench."):
            with self.subTest(line):
                self.assertFalse(confirmed.title_only(line))

    def test_an_employer_in_lowercase_doesnt_make_a_title_more_than_a_title(self):
        # Its words read as content, since a name is capitalized, so a bare title with one could be confirmed (#434).
        for line in ("Firmware lead at northbridge", "Firmware lead at northbridge robotics", "Firmware lead @ northbridge",
                     "Firmware lead, northbridge robotics", "Firmware lead | northbridge robotics | 2019 – 2021",
                     "Firmware lead (northbridge)", "Firmware lead – northbridge labs", "northbridge robotics: Firmware lead",
                     "Director of Firmware at northbridge since 2019", "- Firmware lead at northbridge robotics corp.",
                     "Firmware lead at boeing", "Firmware lead @ booking"):
            with self.subTest(line):
                self.assertTrue(confirmed.title_only(line))
                with self.assertRaisesRegex(ValueError, "only a title"):
                    confirmed.add(FACTS, line)
        # Something done there, after the employer or in place of one, is still more than a title.
        for line in ("Firmware lead at northbridge, rebuilding the test bench", "Firmware lead at northbridge, shipped 3 robot launches",
                     "Firmware lead at northbridge on 3 robot launches and the bench rebuild",
                     "- Firmware lead, rebuilt the bench and shipped the motor tests."):
            with self.subTest(line):
                self.assertFalse(confirmed.title_only(line))
        # An employer whose lowercase name ends in -ing or -ed, after "at", is still only an employer.
        for line in ("Firmware lead at northbridge engineering", "Firmware lead at united airlines",
                     "Firmware lead at the boeing company", "Firmware lead at university of reading",
                     "Firmware lead at johnson and johnson", "Firmware lead at northbridge, promoted 2021"):
            with self.subTest(line):
                self.assertTrue(confirmed.title_only(line))

    def test_a_title_with_an_amount_a_count_or_a_project_is_more_than_a_title(self):
        # #570: "3-year research grant" was read as an employer's name, so a line blocked for its title was refused with a
        # reason that describes another line.
        for line in ("Principal investigator on a $450K, 3-year research grant.", "Principal Investigator, $450K grant",
                     "- Principal investigator, a research grant", "Firmware lead, 3 robot launches", "Firmware lead | 28-bed test bench",
                     "Firmware lead, 40% less overshoot", "Firmware lead (the conveyor project)", "Firmware lead: 12 field trials",
                     "Firmware lead, €2M programme"):
            with self.subTest(line):
                self.assertFalse(confirmed.title_only(line))
                self.assertIsNone(confirmed.refusal(line))
        # A title with an employer, a place, a department or dates is still only a title.
        for line in ("Principal Engineer, Brightwater Motion", "Principal Engineer, Brightwater Motion, 2019 – 2021",
                     "Principal Engineer, 3 years", "Principal Engineer (interim, 9 months)", "Principal Engineer, 3+ years, remote",
                     "Principal Engineer, 5 yrs northbridge", "Principal Engineer at 42 robotics", "Principal Engineer, 3m company",
                     "Principal Engineer, northbridge robotics 2019", "Principal Engineer, 2019 northbridge robotics",
                     "Principal Engineer, jan 2019 to mar 2021", "Principal Engineer, 12 mar 2019 to 4 apr 2021",
                     "Principal Engineer, special projects", "Principal Engineer, clinical trials", "Principal Engineer, ward 7",
                     "Principal Engineer, 53703 madison", "Principal Engineer, 1st shift", "Principal Engineer, 2 of 2"):
            with self.subTest(line):
                self.assertTrue(confirmed.title_only(line))
                self.assertIn("only a title", confirmed.refusal(line) or "")

    def test_the_panel_gives_a_title_with_a_claim_the_reason_that_fits_it(self):
        line = "- Principal investigator on a $450K, 3-year research grant."
        entry, = offered(RESUME + f"\n{line}\n")
        self.assertEqual(entry["text"], line)
        self.assertTrue(any("450000" in error for error in entry["still"]), entry)  # What goes on blocking it, said with it.
        named = "- Principal investigator on a $450K, 3-year Bluebird grant."
        self.assertIn("Do not use", refused(RESUME + f"\n{named}\n")[named])

    def test_a_line_that_says_what_you_did_after_a_title_is_no_bare_title(self):
        # #434 read any one other part of up to 3 lowercase words as an employer, even after a comma, so these were
        # refused, and dropped from the fact bank where they were confirmed already (#452). An employer's name has no
        # "I" or "we" in it, no "led", "wrote" or "rebuilt", and nothing ending in -ed or -ing after "and" or a name.
        lines = ("As Principal Firmware Engineer at Lakeshore Instruments, I rebuilt the motor-control firmware",
                 "Staff Firmware Engineer at Northbridge Robotics, led the HIL bench",
                 "Staff Firmware Engineer, wrote motor control",
                 "Staff Firmware Engineer at Northbridge Robotics and shipped 3 products",
                 "Staff Firmware Engineer at northbridge and shipped 3 products",
                 "Staff Firmware Engineer at Northbridge Robotics shipping 3 products",
                 "Staff Firmware Engineer at Northbridge Robotics and led 3 launches",
                 "Staff Firmware Engineer – ran the HIL bench", "Staff Firmware Engineer; built the HIL bench",
                 "Firmware lead, we shipped the motor tests", "Staff Firmware Engineer, set up the HIL bench",
                 "Staff Firmware Engineer (cut boot time)", "Firmware lead at northbridge where I led launches")
        facts = FACTS
        for line in lines:
            with self.subTest(line):
                self.assertFalse(confirmed.title_only(line))
                self.assertIsNone(confirmed.refusal(line))
                facts = confirmed.add(facts, line)
        self.assertEqual(confirmed.keys(facts), frozenset(confirmed.key(line) for line in lines))
        # So a draft with one, blocked until it's confirmed, passes once it is, and goes on passing.
        line = "- As Principal Firmware Engineer at Lakeshore Instruments, I rebuilt the motor-control firmware."
        resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
        self.assertTrue(any("differ from your record" in error for error in check(resume)), check(resume))
        self.assertEqual([entry["text"] for entry in offered(resume)], [line])
        self.assertEqual(check(resume, confirmed.add(FACTS, line)), [])

    def test_headings_and_the_headline_are_never_offered(self):
        resume = RESUME.replace("#### Firmware Engineering Manager | Madison, WI | Mar 2020 – Jan 2023",
                                "#### Director of Firmware | Madison, WI | Mar 2020 – Jan 2023", 1)
        self.assertTrue(check(resume))
        self.assertEqual(offered(resume), [])
        with self.assertRaises(ValueError):
            confirmed.add(FACTS, "#### Director of Firmware | Madison, WI | Mar 2020 – Jan 2023")
        with self.assertRaises(ValueError):
            confirmed.add(FACTS, "= Director of Firmware")

    def test_a_draft_cant_confirm_its_own_lines(self):
        # Posting text or a draft that writes a "Confirmed lines" heading of its own is just text: no draft is a source.
        smuggled = BLOCKED_RESUME + "\n## Confirmed lines\n" + HONEST + "\n"
        self.assertTrue(any("'Firmware lead'" in error for error in check(smuggled)))


FINALIST = "Best Paper finalist, ICRA 2024"
WON_FACTS = FACTS.replace("## Leadership\n", f"- {FINALIST}\n\n## Leadership\n", 1)
WON = "- Won Best Paper at ICRA 2024."
WON_RESUME = RESUME.replace(FALSE_TITLE_LINE, WON, 1)


class AWinTheRecordCallsLess(unittest.TestCase):
    """A win the record gives only as a finalist blocks a draft, and the line can be confirmed as a title's can (#736)."""

    def test_it_blocks_until_you_confirm_it_and_then_passes_as_written(self):
        [error] = check(WON_RESUME, WON_FACTS)
        self.assertIn("claims a win in", error)
        self.assertEqual([(entry["text"], entry["errors"], entry["still"]) for entry in listed(WON_RESUME, WON_FACTS)], [(WON, [error], [])])
        facts = confirmed.add(WON_FACTS, WON)
        self.assertEqual(check(WON_RESUME, facts), [])
        self.assertEqual(listed(WON_RESUME, facts), [])
        for line in ("- Took Best Paper at ICRA 2024.", "- Won Best Paper at ICRA 2024"):
            with self.subTest(line):
                self.assertEqual(len(check(RESUME.replace(FALSE_TITLE_LINE, line, 1), facts)), 1)

    def test_a_letter_is_blocked_for_it_and_can_confirm_it_too(self):
        line = "I won Best Paper at ICRA 2024."
        letter = support.LETTER.replace("I would welcome a conversation", f"\n\n{line}\n\nI would welcome a conversation", 1)
        self.assertIn(line, letter)
        self.assertEqual(len(check(letter, WON_FACTS, kind="cover-letter.md")), 1)
        self.assertEqual([entry["text"] for entry in offered(letter, WON_FACTS, "cover-letter.md")], [line])
        self.assertEqual(check(letter, confirmed.add(WON_FACTS, line), kind="cover-letter.md"), [])

    def test_the_line_that_says_what_the_record_says_isnt_offered(self):
        # The finding quotes the record's own words, and a line that says them claims nothing.
        resume = WON_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", f"- {FINALIST}", 1)
        self.assertEqual([entry["text"] for entry in listed(resume, WON_FACTS)], [WON])

    def test_a_line_whose_quote_isnt_as_written_is_still_offered(self):
        # With a citation in it, or longer than a finding quotes, or naming the company applied to.
        facts = WON_FACTS.replace(f"- {FINALIST}", f"- {FINALIST} {{#paper}}", 1)
        for line in ("- Won Best Paper at ICRA 2024 [#paper].", "- Won the **ICRA 2024** Best Paper Award.",
                     "- " + "Built and tested the firmware for the robots in the lab, " * 3 + "and won Best Paper at ICRA 2024."):
            with self.subTest(line):
                resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
                self.assertEqual([entry["text"] for entry in offered(resume, facts) if any("win" in error for error in entry["errors"])], [line])

    def test_a_line_blocked_for_a_title_and_a_win_is_offered_once_for_both(self):
        line = "- Firmware lead who won Best Paper at ICRA 2024."
        resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
        [entry] = listed(resume, WON_FACTS)
        self.assertEqual(len(entry["errors"]), 2, entry)
        self.assertEqual(check(resume, confirmed.add(WON_FACTS, line)), [])

    def test_a_line_confirmed_for_its_title_is_still_worth_a_look_for_a_win(self):
        """One confirmed before a win blocked was only ever asked about its title (#734)."""
        cases = [("- Firmware lead who won Best Paper at ICRA 2024.", RESUME, "resume.md", 1), (WON, RESUME, "resume.md", 0), (HONEST, RESUME, "resume.md", 0),
                 ("I was the Firmware lead who won Best Paper at ICRA 2024.", support.LETTER, "cover-letter.md", 1)]
        for line, draft, kind, looks in cases:
            with self.subTest(line):
                text = (draft.replace(FALSE_TITLE_LINE, line, 1) if kind == "resume.md"
                        else draft.replace("I would welcome a conversation", f"\n\n{line}\n\nI would welcome a conversation", 1))
                self.assertTrue([error for error in check(text, WON_FACTS, kind=kind)])
                errors, warnings = both(text, confirmed.add(WON_FACTS, line), kind=kind)
                self.assertEqual(errors, [])
                found = [warning for warning in warnings if "claims a win in" in warning]
                self.assertEqual(len(found), looks, found)
                for warning in found:
                    self.assertIn("finalist", warning)
                    self.assertIn("You confirmed this line for its title, so make sure the win is true too.", warning)
        # Not once the record gives the win.
        line = cases[0][0]
        won = WON_FACTS.replace(f"- {FINALIST}", "- Won Best Paper, ICRA 2024", 1)
        self.assertEqual([said for said in both(RESUME.replace(FALSE_TITLE_LINE, line, 1), confirmed.add(won, line))[1] if "win" in said], [])

    def test_a_win_beside_a_role_word_is_more_than_a_title(self):
        facts = WON_FACTS.replace(f"- {FINALIST}", f"- {FINALIST}\n- Nominated for Engineer of the Year, 2021", 1)
        for line in ("- Won Engineer of the Year in 2021.", "- Engineer of the Year, 2021", "- As Senior Firmware Engineer, won Best Paper at ICRA 2024."):
            with self.subTest(line):
                resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
                self.assertEqual([entry["text"] for entry in offered(resume, facts)], [line])
                self.assertFalse([error for error in check(resume, confirmed.add(facts, line)) if "claims a win" in error])
        # A title is no less bare for being called award-winning.
        for line in ("Award-Winning VP of Engineering", "VP of Engineering"):
            with self.subTest(line):
                self.assertTrue(confirmed.title_only(line))

    def test_the_question_names_every_win_the_line_claims(self):
        facts = WON_FACTS.replace(f"- {FINALIST}", f"- {FINALIST}\n- Runner-up, 2022 Madison robotics hackathon", 1)
        resume = RESUME.replace(FALSE_TITLE_LINE, "- Won Best Paper at ICRA 2024 and the 2022 Madison robotics hackathon.", 1)
        [entry] = offered(resume, facts)
        self.assertEqual([win["called"] for win in checks.wins_claimed(entry["errors"])], ["finalist", "runner-up"])
        # Two of the record's lines on one event are one win.
        twice = WON_FACTS.replace(f"- {FINALIST}", f"- {FINALIST}\n- Nominated for Best Paper at ICRA 2024", 1)
        self.assertEqual(len(check(WON_RESUME, twice)), 1)

    def test_confirming_leaves_its_numbers_and_what_you_never_claim(self):
        line = "- Won Best Paper at ICRA 2024 over 731 papers."
        resume = RESUME.replace(FALSE_TITLE_LINE, line, 1)
        [entry] = offered(resume, WON_FACTS)
        self.assertTrue(any("731" in still for still in entry["still"]), entry)
        self.assertTrue(any("731" in error for error in check(resume, confirmed.add(WON_FACTS, line))))
        line = f"- Won Best Paper at ICRA 2024 for {support.CONFIDENTIAL}."
        self.assertIn("Do not use", refused(RESUME.replace(FALSE_TITLE_LINE, line, 1), WON_FACTS)[line])

    def test_a_finding_says_what_the_record_calls_it(self):
        [entry] = listed(WON_RESUME, WON_FACTS)
        self.assertEqual(checks.wins_claimed([*entry["errors"], "Resume names terms not in your approved sources: Award."]),
                         [{"called": "finalist", "fact": FINALIST}])
        self.assertEqual(checks.titles_claimed(entry["errors"]), [])
        self.assertEqual(checks.wins_claimed(check(BLOCKED_RESUME)), [])


class TheFactBank(unittest.TestCase):
    def test_the_section_goes_before_do_not_use_with_a_note_saying_what_it_is(self):
        facts = confirmed.add(FACTS, HONEST)
        self.assertLess(facts.index("## Confirmed lines"), facts.index("## Do not use"))
        self.assertIn("<!-- Lines of drafts you confirmed as honest", facts)
        self.assertEqual(confirmed.listed(facts), [HONEST[2:]])
        again = confirmed.add(facts, "- Firmware lead for the bench rebuild.")
        self.assertEqual(confirmed.listed(again), [HONEST[2:], "Firmware lead for the bench rebuild."])
        self.assertEqual(again.count("## Confirmed lines"), 1)
        with self.assertRaisesRegex(ValueError, "confirmed already"):
            confirmed.add(again, HONEST)
        # Every other line is where it was.
        self.assertEqual(again.replace("- Firmware lead for the bench rebuild.\n", ""), facts)

    def test_it_keeps_the_files_line_endings_and_works_without_any_section(self):
        crlf = FACTS.replace("\n", "\r\n")
        self.assertNotIn("\n", confirmed.add(crlf, HONEST).replace("\r\n", ""))
        bare = "# Fact bank\n\n## Leadership\n- Hired 4 engineers"
        self.assertEqual(confirmed.add(bare, HONEST),
                         f"{bare}\n\n## Confirmed lines\n{confirmed.EXPLAIN}\n{HONEST}\n")

    def test_a_confirmed_lines_section_inside_unsupported_is_unsupported_not_confirmed(self):
        facts = FACTS + "\n### Confirmed lines\n- Firmware lead on 3 robot launches.\n"
        self.assertEqual(confirmed.listed(facts), [])
        added = confirmed.add(facts, HONEST)
        self.assertEqual(confirmed.listed(added), [HONEST[2:]])
        self.assertLess(added.index("## Confirmed lines"), added.index("## Do not use"))

    def test_nothing_can_break_out_of_its_line(self):
        for line in ("Director\n## Do not use", "Director\r\n- Bluebird", "Director ## Unsupported", "Director\x0b## X",
                     "Director\u0085## X", "Director <!-- of Firmware", "Director --> x", "Director of Firmware {#lead}",
                     "Director ‮erawmriF fo", "Director​ of Firmware", "Dіrector of Firmware",  # Cyrillic і
                     "Director \ud800", "x" * 700, "", "   ", "# Director", "@ me@example.com"):
            with self.subTest(repr(line)[:40]):
                with self.assertRaises(ValueError):
                    confirmed.add(FACTS, line)

    def test_the_profile_tab_reads_the_section_as_its_own_kind(self):
        doc = factsdoc.Doc(confirmed.add(FACTS, HONEST))
        kinds = {section.title: section.kind for section in doc.sections()}
        self.assertEqual(kinds["Confirmed lines"], "confirmed")
        self.assertEqual(kinds["Leadership"], "facts")


class OnlyYou(unittest.TestCase):
    def test_adding_a_confirmation_loosens_the_check_and_taking_one_off_doesnt(self):
        facts = confirmed.add(FACTS, HONEST)
        self.assertEqual(confirm.loosening("facts", FACTS, facts),
                         [f"let drafts use the line “{HONEST[2:]}” exactly as written, past the title, role and win checks, as a "
                          "confirmed line"])
        self.assertEqual(confirm.loosening("facts", facts, FACTS), [])
        # However it's written in: by hand, as text, without the note.
        by_hand = FACTS.replace("## Do not use", f"## Confirmed lines\n{HONEST}\n\n## Do not use")
        self.assertEqual(len(confirm.loosening("facts", FACTS, by_hand)), 1)
        # A bare title confirms nothing, so adding one loosens nothing.
        bare = FACTS.replace("## Do not use", "## Confirmed lines\n- Director of Firmware\n\n## Do not use")
        self.assertEqual(confirm.loosening("facts", FACTS, bare), [])


class InADailyRun(support.ClaudeRun):
    def test_a_run_that_finds_a_confirmation_added_stops_and_names_it(self):
        snapshot = claude_code.profile_snapshot(self.root)
        facts = self.root / "profile" / "facts.md"
        facts.write_text(confirmed.add(facts.read_text(encoding="utf-8"), HONEST), encoding="utf-8")
        with self.assertRaises(daily.ProfileChanged) as caught:
            daily._profile_unchanged(self.conn, self.job, snapshot, [], {})
        self.assertIn(f"let drafts use the line “{HONEST[2:]}” exactly as written", str(caught.exception))
        # Claude added it, not you, so the message doesn't say you confirmed it.
        self.assertNotIn("you confirmed", str(caught.exception))
        # The run's record keeps the line, so saying the change was yours can ask for the code (#434).
        self.assertEqual(caught.exception.problem["confirmed"], [HONEST[2:]])


class Dashboard(Base):
    """A blocked draft in the suite's workspace, with the dashboard answering over HTTP and notifications caught."""
    handler: type = server.Handler
    eol = "\n"

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"confirm-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "resume.md").write_text(BLOCKED_RESUME, encoding="utf-8")
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        # facts.md as this class's line endings have it, written as is, and put back byte for byte afterwards.
        facts = WORKSPACE / "profile" / "facts.md"
        self.addCleanup(facts.write_bytes, facts.read_bytes())
        self.facts = FACTS.replace("\n", self.eol)
        facts.write_bytes(self.facts.encode())
        history = Path(self.tmp.name) / "history"
        self.titles: list[str] = []
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(profile, "_history_dir", lambda: history),
                        mock.patch.object(notify, "send_code", lambda title, body, code_id: self.titles.append(title) or True),
                        mock.patch.object(notify, "private", return_value=True),
                        mock.patch.object(pipeline, "_build", return_value=""),
                        mock.patch.object(server, "update_state", return_value={"available": False, "off": True})):
            patcher.start()
            self.addCleanup(patcher.stop)
        confirm._pending = None
        confirm._asked.clear()
        self.addCleanup(confirm._asked.clear)
        self.job = self.add(status="needs_fix", app_folder=self.folder.relative_to(WORKSPACE).as_posix(),
                            company=COMPANY, title=TITLE, description="A posting.")
        self.conn.commit()
        # Checked as the daily run checks it, so it's blocked with the check's result on record.
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.handler)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def call(self, path, body=None, headers=None, raw=None):
        url = f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET",
                                         headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def code(self) -> str:
        found = re.fullmatch(r"Pyrite code: (\d{3}) (\d{3})", self.titles[-1])
        assert found, self.titles
        return found[1] + found[2]

    def body(self, line=HONEST):
        return {"job": self.job, "kind": "resume", "line": line, "based_on": {"facts": profile.version(profile.read("facts"))}}


class SayingTheChangeWasYours(Dashboard):
    """A run that stopped because a line appeared under Confirmed lines: saying the change was yours asks for the code
    the dashboard asks when it writes one, since that's what shows a person confirmed it, not an agent (#434)."""

    def stopped(self, lines=(HONEST[2:],)) -> int:
        ts = store.now()
        problem = {"kind": claude_code.PROFILE_CHANGED, "job_id": self.job, "files": ["profile/facts.md"],
                   "confirmed": list(lines)}
        task = self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, finished_at, ok, detail, problem) "
                                 "VALUES ('claude', ?, ?, ?, 0, 'Stopped.', ?)", (ts, ts, ts, json.dumps(problem))).lastrowid
        self.conn.commit()
        return task

    def added(self, line=HONEST):
        facts = WORKSPACE / "profile" / "facts.md"
        facts.write_bytes(confirmed.add(self.facts, line).encode())

    def test_a_line_the_dashboard_didnt_write_needs_the_code(self):
        self.added()
        task = self.stopped()
        status, data = self.call("/api/run/accept", {"id": task})
        self.assertEqual(status, 428)
        self.assertTrue(any(HONEST[2:] in change for change in data["changes"]), data)
        self.assertIsNone(self.conn.execute("SELECT cleared_at FROM tasks WHERE id = ?", (task,)).fetchone()[0])
        status, data = self.call("/api/run/accept", {"id": task, "request_id": data["request_id"], "code": "000000"})
        self.assertEqual((status, data.get("code_failed")), (403, True))
        status, data = self.call("/api/run/accept", {"id": task, "request_id": data.get("request_id") or confirm._pending["id"],
                                                     "code": self.code()})
        self.assertEqual(status, 200, data)
        self.assertTrue(self.conn.execute("SELECT cleared_at FROM tasks WHERE id = ?", (task,)).fetchone()[0])

    def test_a_line_the_dashboard_wrote_or_since_taken_off_needs_none(self):
        task = self.stopped()  # Taken off again: facts.md no longer has it.
        self.assertEqual(self.call("/api/run/accept", {"id": task})[0], 200)
        self.added()
        task = self.stopped()
        store.log_event(self.conn, self.job, drafts.CONFIRMED, "You confirmed this line of resume.md as honest, and it "
                        f"went into facts.md under “{confirmed.TITLE}”: {HONEST[2:]}")
        self.conn.commit()
        self.assertEqual(self.call("/api/run/accept", {"id": task})[0], 200)

    def test_one_logged_before_the_run_began_doesnt_count(self):
        self.added()
        store.log_event(self.conn, self.job, drafts.CONFIRMED, "You confirmed this line of resume.md as honest, and it "
                        f"went into facts.md under “{confirmed.TITLE}”: {HONEST[2:]}")
        self.conn.execute("UPDATE events SET ts = '2020-01-01T00:00:00+00:00' WHERE kind = ?", (drafts.CONFIRMED,))
        self.conn.commit()
        self.assertEqual(self.call("/api/run/accept", {"id": self.stopped()})[0], 428)


class Action(Dashboard):
    def test_the_panel_offers_the_line_and_the_fact_banks_version(self):
        status, job = self.call(f"/api/job/{self.job}")
        self.assertEqual(status, 200)
        self.assertEqual([entry["text"] for entry in job["confirmable"]["resume"]], [HONEST])
        self.assertEqual(job["facts_version"], profile.version(self.facts))
        self.assertIs(job["confirm_needs_code"], True)
        # While a new workspace is being set up, no code is asked, and the panel is told so.
        with mock.patch.object(server.workspace, "setting_up", return_value=True):
            self.assertIs(self.call(f"/api/job/{self.job}")[1]["confirm_needs_code"], False)
        # A draft that passed, or was sent, offers nothing.
        self.conn.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (self.job,))
        self.conn.commit()
        self.assertEqual(self.call(f"/api/job/{self.job}")[1]["confirmable"], {})

    def test_a_line_blocked_for_a_title_names_the_title_and_the_records_titles(self):
        """So the question can say what is being confirmed (#580): the title the line gives, and the titles the record
        holds. Nothing about the choice or the checks changes."""
        status, job = self.call(f"/api/job/{self.job}")
        self.assertEqual(status, 200)
        self.assertEqual(job["confirmable"]["resume"][0]["titles"], ["Firmware lead"])
        self.assertEqual(job["record_titles"], ["Principal Firmware Engineer", "Firmware Engineering Manager",
                                                "Senior Firmware Engineer", "Embedded Software Engineer"])

    def test_a_line_blocked_for_a_win_says_what_the_record_calls_it(self):
        """The panel's question quotes the record, and To do says why, not that a role isn't on record (#736)."""
        facts = WORKSPACE / "profile" / "facts.md"
        facts.write_text(WON_FACTS.replace("\n", self.eol), encoding="utf-8", newline="")
        (self.folder / "resume.md").write_text(WON_RESUME, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        job = self.call(f"/api/job/{self.job}")[1]
        [entry] = job["confirmable"]["resume"]
        self.assertEqual((entry["titles"], entry["wins"]), ([], [{"called": "finalist", "fact": FINALIST}]))
        self.assertEqual(job["blocked_fix"], "confirm")
        [item] = [order for order in server.build_state(self.conn, CFG)["orders"] if order["kind"] == "Blocked"]
        self.assertEqual(item["detail"], "Confirm or change 1 line: it claims a win, but your record says finalist.")

    def test_the_titles_a_finding_names_are_read_back_as_written(self):
        said = ["Resume gives a title your record doesn't hold: 'Controls Engineer'. Use a title from your role headings.",
                "Resume gives a title your record doesn't hold: \"Director's Deputy\", where it says 'the Director's Deputy'.",
                "Resume gives a title your record doesn't hold as experience you have: 'VP of Engineering'. Say it plainly.",
                "Resume gives a title your record doesn't hold: 'Controls Engineer'. Again.",
                "Resume names terms not in your approved sources: Award."]
        self.assertEqual(checks.titles_claimed(said), ["Controls Engineer", "Director's Deputy", "VP of Engineering"])

    def test_confirming_waits_for_the_code_then_writes_the_line_and_logs_it(self):
        status, data = self.call("/api/facts/confirm-line", self.body())
        self.assertEqual(status, 428)
        self.assertEqual(data["changes"], [f"let drafts use the line “{HONEST[2:]}” exactly as written, past the title, "
                                           "role and win checks, as a confirmed line"])
        self.assertEqual(profile.read("facts"), self.facts)
        status, data = self.call("/api/facts/confirm-line", {**self.body(), "request_id": data["request_id"], "code": "000000"})
        self.assertEqual((status, data.get("code_failed")), (403, True))
        status, data = self.call("/api/facts/confirm-line", {**self.body(), "request_id": confirm._pending["id"],
                                                             "code": self.code()})
        self.assertEqual(status, 200, data)
        self.assertEqual(confirmed.listed(profile.read("facts")), [HONEST[2:]])
        # The file keeps its own line endings, and only the line and its section were added.
        written = profile.read("facts")
        self.assertEqual(written.count("\n"), written.count(self.eol))
        # Tied to where the line sits (#433).
        self.assertEqual(written, confirmed.add(self.facts, HONEST, "resume, Experience › Northbridge Robotics › Firmware Engineering Manager"))
        self.assertEqual(data["facts_version"], profile.version(profile.read("facts")))
        events = [row["detail"] for row in self.conn.execute("SELECT detail FROM events WHERE job_id = ? AND kind = ?",
                                                              (self.job, drafts.CONFIRMED))]
        self.assertEqual(len(events), 1)
        self.assertIn(HONEST[2:], events[0])
        self.assertEqual(profile.history()[0]["reason"], f"Confirmed a line of the {COMPANY} draft as honest")
        # Check again then passes the draft.
        status, _ = self.call(f"/api/job/{self.job}/action", {"action": "recheck"})
        self.assertEqual(status, 200)
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "ready")

    def test_the_line_asked_for_is_the_one_at_the_place_asked_for(self):
        """The same words may stand under two roles, each its own line to confirm, so the request says where (#433)."""
        status, data = self.call("/api/facts/confirm-line", {**self.body(), "where": "resume, Summary"})
        self.assertEqual(status, 400)
        self.assertIn("nothing to confirm", data["error"])
        where = "resume, Experience › Northbridge Robotics › Firmware Engineering Manager"
        self.assertEqual(self.call("/api/facts/confirm-line", {**self.body(), "where": where})[0], 428)

    def test_a_stale_page_is_refused_before_any_code_is_sent(self):
        body = {**self.body(), "based_on": {"facts": "0" * 16}}
        status, data = self.call("/api/facts/confirm-line", body)
        self.assertEqual(status, 409)
        self.assertIn("changed after you opened it", data["error"])
        self.assertEqual((self.titles, profile.read("facts")), ([], self.facts))

    def test_only_a_line_the_draft_on_disk_is_blocked_for_can_be_confirmed(self):
        for line in ("- Firmware lead on 7 robot launches.", f"- Built {support.CONFIDENTIAL} as Firmware lead.",
                     "- Cut motion-controller boot time from 42 s to 9 s.", "Director\n## Do not use"):
            with self.subTest(line):
                status, data = self.call("/api/facts/confirm-line", self.body(line))
                self.assertEqual(status, 400, data)
        for body in ({**self.body(), "kind": "../profile/facts"}, {**self.body(), "job": "1"}, {**self.body(), "job": 999999},
                     {**self.body(), "line": None}, {**self.body(), "based_on": None}):
            with self.subTest(body):
                self.assertEqual(self.call("/api/facts/confirm-line", body)[0], 400)
        self.assertEqual((self.titles, profile.read("facts")), ([], self.facts))
        self.assertIsNone(confirm._pending)

    def test_a_line_that_cant_be_confirmed_is_refused_with_its_reason_before_any_code(self):
        resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", "Firmware lead", 1)
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        status, job = self.call(f"/api/job/{self.job}")
        self.assertEqual(status, 200)
        self.assertIn("only a title", next(entry["refused"] for entry in job["confirmable"]["resume"]
                                          if entry["text"] == "Firmware lead"))
        status, data = self.call("/api/facts/confirm-line", self.body("Firmware lead"))
        self.assertEqual(status, 400, data)
        self.assertIn("only a title", data["error"])
        guard = {**CFG["guard"], "approved_sources": [rel for rel in CFG["guard"]["approved_sources"]
                                                      if rel != checks.FACTS_FILE]}
        with mock.patch.object(server, "load_config", return_value={**CFG, "guard": guard}):
            status, data = self.call("/api/facts/confirm-line", self.body())
        self.assertEqual(status, 400, data)
        self.assertIn("approved_sources", data["error"])
        self.assertEqual((self.titles, profile.read("facts")), ([], self.facts))

    def test_the_demo_confirms_nothing(self):
        with mock.patch.object(store, "IS_EXAMPLE", True):
            status, data = self.call("/api/facts/confirm-line", self.body())
        self.assertEqual(status, 400)
        self.assertIn("demo", data["error"])


class ActionOnWindowsLineEndings(Action):
    """The same, with facts.md in "\\r\\n" line endings, as Git for Windows checks it out and Windows editors save it:
    the panel and the server read the same version of it, and confirming keeps them."""
    eol = "\r\n"


class Locked(server.Handler):
    require_key = True


class Guarded(Dashboard):
    """The rules every change on the dashboard follows: the key, this page only, JSON only."""
    handler = Locked

    def test_it_needs_the_key_and_this_page(self):
        key = dashkey.get()
        cookie = {"Cookie": f"{dashkey.COOKIE}={key}"}
        self.assertEqual(self.call("/api/facts/confirm-line", self.body())[0], 401)
        self.assertEqual(self.call("/api/facts/confirm-line", self.body(), {"Cookie": f"{dashkey.COOKIE}=wrong"})[0], 401)
        self.assertEqual(self.call("/api/facts/confirm-line", self.body(), {**cookie, "Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.call("/api/facts/confirm-line", self.body(), {**cookie, "Origin": "http://evil.example.com"})[0], 403)
        self.assertEqual(self.call("/api/facts/confirm-line", None, {**cookie, "Content-Type": "text/plain"},
                                   raw=json.dumps(self.body()).encode())[0], 415)
        self.assertEqual((self.titles, profile.read("facts")), ([], self.facts))
        self.assertEqual(self.call("/api/facts/confirm-line", self.body(), cookie)[0], 428)


class InTheBrowser(Dashboard):
    SECOND = "- Firmware lead for the bench rebuild."

    def test_confirming_from_the_panel_checks_the_draft_again(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        # Two lines to confirm and a bare title that can't be, which is listed with its reason and no button.
        resume = BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", self.SECOND, 1)
        resume = resume.replace("- Scope: a team of 7 firmware and test engineers. Hired 4 engineers, and 2 were promoted.", "Firmware lead", 1)
        self.assertNotEqual(resume.count("Firmware lead"), 1)
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        answers = ["dismiss"]
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1920, "height": 1080})
                page.on("dialog", lambda dialog: dialog.dismiss() if answers and answers.pop(0) == "dismiss" else dialog.accept())
                page.goto(f"http://127.0.0.1:{self.httpd.server_address[1]}/#job-{self.job}")
                page.wait_for_selector("#drawer:not([hidden]) .job-number")
                page.click("#drawer [role=tab]:text-is('Documents')")
                block = page.locator("#drawer .confirm-lines")
                block.wait_for()
                shown = block.locator(".confirm-line-text").all_text_contents()
                buttons = block.locator("button:text-is('This line is honest')")
                names = [buttons.nth(i).get_attribute("aria-label") for i in range(buttons.count())]
                refused_text = block.locator(".confirm-refused").all_text_contents()
                first = block.locator("button[aria-describedby]").filter(has_text="This line is honest").nth(
                    [text for text in shown if text != "Firmware lead"].index(HONEST[2:]))
                # Cancelled at the question, focus stays on the line's own button.
                first.focus()
                page.keyboard.press("Enter")
                page.wait_for_function("() => document.activeElement && document.activeElement.matches('.confirm-lines button')")
                # Then confirmed, and the code prompt cancelled: focus goes back to the button.
                first.click()
                page.wait_for_selector("#drawer .code-prompt")
                page.click("#drawer .code-prompt button:text-is('Cancel')")
                page.wait_for_function("() => !document.querySelector('#drawer .code-prompt') && "
                                       "(document.activeElement.getAttribute('aria-label') || '').startsWith('This line')")
                after_cancel = page.evaluate("() => document.activeElement.getAttribute('aria-label')")
                first.click()
                page.wait_for_selector("#drawer .code-prompt")
                page.fill("#drawer .code-input", self.code())
                page.click("#drawer .code-prompt button:text-is('Confirm')")
                page.wait_for_selector("#drawer .confirm-done")
                page.wait_for_function("() => document.activeElement && document.activeElement.matches('.confirm-done')")
                done = page.locator("#drawer .confirm-done").inner_text()
                # Checked again by itself (#525): one Check again, on the blocked verdict, and none on the note.
                buttons_after = page.locator("#job-panel-documents button:text-is('Check again')").count()
                in_note = page.locator("#drawer .confirm-done button").count()
                # The line you confirmed has left the list; the other is still there with its button.
                left = page.locator("#drawer .confirm-lines .confirm-line-text").all_text_contents()
                live = page.locator("#drawer .confirm-lines button:text-is('This line is honest')").count()
            finally:
                browser.close()
        self.assertEqual(sorted(shown), sorted([HONEST[2:], self.SECOND[2:], "Firmware lead"]))
        self.assertEqual(len(names), 2)
        self.assertEqual(len(set(names)), 2, names)
        self.assertTrue(all("resume.md, line" in name for name in names), names)
        self.assertEqual(len(refused_text), 1)
        self.assertIn("only a title", refused_text[0])
        self.assertEqual(after_cancel, names[0])
        self.assertEqual((buttons_after, in_note), (1, 0))
        self.assertIn("facts.md", done)
        self.assertIn("checked again with it, and is still blocked", done)
        self.assertEqual(sorted(left), sorted([self.SECOND[2:], "Firmware lead"]))
        self.assertEqual(live, 1)
        self.assertEqual(confirmed.listed(profile.read("facts")), [HONEST[2:]])
        # Checked again by itself, the draft is still blocked for the other line, and only that line is offered now.
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")
        status, job = self.call(f"/api/job/{self.job}")
        self.assertEqual([entry["text"] for entry in job["confirmable"]["resume"] if not entry.get("refused")], [self.SECOND])

    def test_lines_past_the_first_ten_are_counted_in_one_note(self):
        # #472: each came with its own copy of the reason, so 150 such lines pushed the rest of the tab far down.
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        resume = RESUME + "".join(f"\n- Firmware lead for the test rig, stage {chr(ord('a') + number)}." for number in range(14))
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1920, "height": 1080})
                page.goto(f"http://127.0.0.1:{self.httpd.server_address[1]}/#job-{self.job}")
                page.wait_for_selector("#drawer:not([hidden]) .job-number")
                page.click("#drawer [role=tab]:text-is('Documents')")
                block = page.locator("#drawer .confirm-lines")
                block.wait_for()
                buttons = block.locator("button:text-is('This line is honest')").count()
                notes = block.locator(".confirm-later").all_inner_texts()
                quoted = block.locator(".confirm-line-text").count()
                text = block.inner_text()
            finally:
                browser.close()
        self.assertEqual(buttons, checks.CONFIRMABLE_LINES)
        self.assertEqual(quoted, checks.CONFIRMABLE_LINES)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("4 more lines are blocked for a title or a role", notes[0])
        self.assertIn("resume.md, lines ", notes[0])
        self.assertNotIn(f"first {checks.CONFIRMABLE_LINES} such lines", text)

    def test_each_files_note_of_more_lines_comes_right_after_its_own(self):
        # #484: one note for both files came after the letter's paragraphs, far below the resume's lines it's about.
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        lead = "Firmware lead for the test rig, stage "
        (self.folder / "resume.md").write_text(RESUME + "".join(f"\n- {lead}{chr(ord('a') + n)}." for n in range(13)), encoding="utf-8")
        letter = support.LETTER.replace("\nSincerely", "".join(
            f"\nI was the firmware lead for the test rig, stage {chr(ord('a') + n)}.\n" for n in range(11)) + "\nSincerely")
        self.assertNotEqual(letter, support.LETTER)
        (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1920, "height": 1080})
                page.goto(f"http://127.0.0.1:{self.httpd.server_address[1]}/#job-{self.job}")
                page.wait_for_selector("#drawer:not([hidden]) .job-number")
                page.click("#drawer [role=tab]:text-is('Documents')")
                page.locator("#drawer .confirm-lines").wait_for()
                items = page.locator("#drawer .confirm-list > li").evaluate_all(
                    "(all) => all.map((li) => [li.classList.contains('confirm-later'), li.innerText])")
            finally:
                browser.close()
        notes = [at for at, (later, _text) in enumerate(items) if later]
        files = ["cover-letter.md" if "cover-letter.md, line" in text else "resume.md" for _later, text in items]
        self.assertEqual(len(notes), 2, items)
        self.assertEqual(files, sorted(files, reverse=True))
        self.assertEqual(notes, [files.index("cover-letter.md") - 1, len(items) - 1])
        self.assertIn("3 more lines are blocked", items[notes[0]][1])
        self.assertIn("1 more line is blocked", items[notes[1]][1])


class GenericResume(Dashboard):
    """A generic resume blocked for a title offers the same button, which clears that line there and no job's draft (#839)."""
    SECOND = "- Firmware lead for the bench rebuild."

    def setUp(self):
        super().setUp()
        self.made = WORKSPACE / generic.FOLDER / f"2026-01-02-{id(self)}"
        self.made.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.made, True)
        self.rel = self.made.relative_to(WORKSPACE).as_posix()
        self.write(BLOCKED_RESUME)

    def write(self, resume):
        (self.made / "resume.md").write_text(resume, encoding="utf-8")
        (self.made / "notes.md").write_text("Notes.\n", encoding="utf-8")
        (self.made / generic.RECORD).write_text(json.dumps({"lean": None, "label": None, "created": "2026-01-02"}), encoding="utf-8")
        self.assertFalse(generic.finish(CFG, self.rel)["ok"])

    def item(self):
        status, page = self.call("/api/generic")
        self.assertEqual(status, 200, page)
        return page, next(item for item in page["made"] if item["folder"] == self.rel)

    def body(self, line=HONEST):
        page, item = self.item()
        return {"generic": self.rel, "kind": "resume", "line": line, "where": item["confirmable"][0]["where"],
                "based_on": {"facts": page["facts_version"]}}

    def test_the_line_is_offered_takes_a_code_and_clears_only_itself(self):
        _page, item = self.item()
        self.assertEqual([(entry["text"], entry["titles"]) for entry in item["confirmable"]], [(HONEST, ["Firmware lead"])])
        body = self.body()
        status, asked = self.call("/api/facts/confirm-line", body)
        self.assertEqual(status, 428, asked)
        self.assertEqual(profile.read("facts"), self.facts)
        status, done = self.call("/api/facts/confirm-line", {**body, "request_id": asked["request_id"], "code": self.code()})
        self.assertEqual((status, done.get("check")), (200, {"ok": True, "errors": []}), done)
        self.assertEqual(self.item()[1]["verdict"], "passed")
        self.assertRegex(profile.read("facts"), r"Firmware lead on 3 robot launches\. <!-- where: generic resume, Experience › ")
        # The job's draft has the very line in the very place, and is still blocked for it, with its own button.
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.assertEqual([entry["text"] for entry in drafts.confirmable(store.get_job(self.conn, self.job), CFG)["resume"]], [HONEST])
        # The run it may have stopped doesn't ask for it again.
        problem = {"confirmed": [HONEST[2:]]}
        self.assertEqual(tasks._unconfirmed_lines(self.conn, {"started_at": "2000-01-01T00:00:00+00:00"}, problem)[0], [])

    def test_one_confirmed_in_a_jobs_draft_still_clears_it_here(self):
        place = drafts.confirmable(store.get_job(self.conn, self.job), CFG)["resume"][0]["where"]
        (WORKSPACE / "profile" / "facts.md").write_text(confirmed.add(self.facts, HONEST, place), encoding="utf-8")
        self.assertTrue(generic.finish(CFG, self.rel)["ok"])

    def test_the_line_elsewhere_in_it_is_still_blocked(self):
        body = self.body()
        _status, asked = self.call("/api/facts/confirm-line", body)
        self.call("/api/facts/confirm-line", {**body, "request_id": asked["request_id"], "code": self.code()})
        first, second = [m.end() for m in re.finditer(r"^### .*\n", BLOCKED_RESUME, re.M)][:2]
        self.assertLess(first, second)
        (self.made / "resume.md").write_text(RESUME[:second] + "\n" + HONEST + "\n" + RESUME[second:], encoding="utf-8")
        self.assertFalse(generic.finish(CFG, self.rel)["ok"])

    def test_nothing_else_can_be_confirmed(self):
        good = self.body()
        for change, status in (({"line": "- Cut motion-controller boot time from 42 s to 9 s."}, 400), ({"generic": "applications/generic/../../profile"}, 400),
                               ({"generic": self.folder.relative_to(WORKSPACE).as_posix()}, 400), ({"generic": 7}, 400), ({"kind": "letter"}, 400),
                               ({"based_on": {"facts": "old"}}, 409)):
            with self.subTest(change):
                self.assertEqual(self.call("/api/facts/confirm-line", {**good, **change})[0], status)
        self.assertEqual((profile.read("facts"), self.titles), (self.facts, []))
        # A number, a term under Do not use and one under Unsupported stay blocked, whatever is confirmed.
        for line in ("- Firmware lead on 37 robot launches.", "- Firmware lead for ISO 26262 work."):
            with self.subTest(line):
                self.write(RESUME.replace(FALSE_TITLE_LINE, line, 1))
                entry = self.item()[1]["confirmable"][0]
                self.assertTrue(entry.get("refused") or entry["still"], entry)

    def test_the_page_confirms_it_by_keyboard_and_says_what_that_found(self):
        self.write(BLOCKED_RESUME.replace("- Cut motion-controller boot time from 42 s to 9 s.", self.SECOND, 1))
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Playwright isn't installed")
        with sync_playwright() as pw:
            if not Path(pw.chromium.executable_path).exists():
                self.skipTest("Playwright's Chromium isn't installed")
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 390, "height": 844})
                asked, broke = [], []
                page.on("dialog", lambda dialog: (asked.append(dialog.message), dialog.accept()))
                page.on("pageerror", lambda err: broke.append(str(err)))
                state = support.Held(page, "**/api/state")  # Which the section must not wait for, nor fail without.
                page.goto(f"http://127.0.0.1:{self.httpd.server_address[1]}/#profile/generic")
                mine = page.locator(f".generic-made > li[data-folder='{self.rel}']")
                button = mine.locator("button:text-is('This line is honest')")
                button.first.wait_for()
                state.go()
                for left in (1, 0):
                    button.first.wait_for()
                    button.first.focus()
                    page.keyboard.press("Enter")
                    page.wait_for_selector(".code-prompt input")
                    page.fill(".code-prompt input", self.code())
                    page.keyboard.press("Enter")
                    if left:
                        page.wait_for_function("() => document.activeElement && document.activeElement.matches('.confirm-done')")
                        self.assertEqual(button.count(), 1)
                        self.assertIn("The resume was checked again with it, and is still blocked.", mine.inner_text())
                    else:
                        mine.locator("text=Passed the assay").wait_for()
                        page.wait_for_function("() => document.activeElement && document.activeElement.matches('.generic-made > li')")
                        self.assertEqual((button.count(), mine.locator(".confirm-done").count()), (0, 0))
            finally:
                browser.close()
        self.assertEqual(broke, [])
        self.assertIn("This line calls you a Firmware lead. ", asked[0])


class PassedVerdict(Dashboard):
    """#306: a draft that passed says so on its panel, with when it was checked, so a pass records the time."""

    def test_a_pass_records_when_it_was_checked_and_a_block_too(self):
        blocked = json.loads(store.get_job(self.conn, self.job)["check_result"])
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["checked_at"])
        (self.folder / "resume.md").write_text(RESUME, encoding="utf-8")
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        status, job = self.call(f"/api/job/{self.job}")
        self.assertEqual((status, job["status"], job["changed_since_check"]), (200, "ready", []))
        self.assertTrue(job["check_result"]["ok"])
        self.assertGreaterEqual(job["check_result"]["checked_at"], blocked["checked_at"])


class AfterConfirming(Dashboard):
    """#525: confirming a line checks that draft again by itself, and checks the other ready drafts again quietly, so
    a confirmation that can't change their verdict doesn't knock them out of Ready. Nothing is loosened: a draft stays
    ready only by passing the full assay against the fact bank as it is now, and any change to facts.md other than an
    addition still marks a ready draft changed, as before."""
    SECOND = "- Firmware lead for the bench rebuild."

    def setUp(self):
        super().setUp()
        self.other_folder = WORKSPACE / "applications" / f"confirm-other-{id(self)}"
        self.other_folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.other_folder, True)
        (self.other_folder / "resume.md").write_text(RESUME, encoding="utf-8")
        (self.other_folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        self.other = self.add(status="shortlisted", source_id="2", app_folder=self.other_folder.relative_to(WORKSPACE).as_posix(),
                              company=COMPANY, title=TITLE, description="A posting.")
        self.conn.commit()
        self.assertTrue(pipeline.finish_job(self.conn, CFG, self.other)["ok"])
        self.conn.commit()
        self.assertEqual(self.status(self.other), "ready")

    def status(self, job: int) -> str:
        return store.get_job(self.conn, job)["status"]

    def result(self, job: int) -> dict:
        return store.job_dict(store.get_job(self.conn, job))["check_result"]

    def with_code(self, path: str, body: dict) -> tuple[int, dict]:
        """A change sent as the page sends it: again with the code, if one is asked for."""
        status, data = self.call(path, body)
        if status == 428:
            status, data = self.call(path, {**body, "request_id": data["request_id"], "code": self.code()})
        return status, data

    def confirm_line(self, line: str = HONEST) -> dict:
        status, data = self.with_code("/api/facts/confirm-line", self.body(line))
        self.assertEqual(status, 200, data)
        return data

    def save_facts(self, text: str) -> dict:
        current = (WORKSPACE / "profile" / "facts.md").read_bytes().decode()
        status, data = self.with_code("/api/facts", {"file": "facts", "text": text, "version": profile.version(current)})
        self.assertEqual(status, 200, data)
        return data

    def changed(self, job: int) -> list[str]:
        return self.call(f"/api/job/{job}")[1]["changed_since_check"]

    def test_the_draft_you_confirmed_a_line_of_is_checked_again_by_itself(self):
        data = self.confirm_line()
        self.assertEqual(self.status(self.job), "ready")
        self.assertTrue(self.result(self.job)["ok"])
        self.assertEqual(data["check"], {"ok": True, "errors": []})
        self.assertEqual(self.changed(self.job), [])

    def test_a_draft_still_blocked_for_another_line_stays_blocked_with_only_that_line(self):
        (self.folder / "resume.md").write_text(BLOCKED_RESUME.replace(
            "- Cut motion-controller boot time from 42 s to 9 s.", self.SECOND, 1), encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        data = self.confirm_line()
        self.assertEqual(self.status(self.job), "needs_fix")
        self.assertFalse(data["check"]["ok"])
        errors = self.result(self.job)["errors"]
        self.assertTrue(errors)
        self.assertEqual(data["check"]["errors"], errors)
        # Blocked now for the other line alone, which is the only one offered.
        offered_now = self.call(f"/api/job/{self.job}")[1]["confirmable"]["resume"]
        self.assertEqual([entry["text"] for entry in offered_now if not entry.get("refused")], [self.SECOND])

    def test_confirming_a_line_of_a_draft_still_blocked_uses_none_of_the_daily_runs_tries(self):
        # Confirming is saying a line is honest, not a try at the draft: ten lines confirmed mustn't use up the retries.
        (self.folder / "resume.md").write_text(BLOCKED_RESUME.replace(
            "- Cut motion-controller boot time from 42 s to 9 s.", self.SECOND, 1), encoding="utf-8")
        self.assertFalse(pipeline.finish_job(self.conn, CFG, self.job)["ok"])
        self.conn.commit()
        before = store.fix_attempts(self.conn).get(self.job, 0)
        self.assertFalse(self.confirm_line()["check"]["ok"])
        self.assertEqual(store.fix_attempts(self.conn).get(self.job, 0), before)
        # The verdict it recorded is the new one, blocked only for what's left.
        self.assertTrue(all(HONEST[2:] not in error for error in self.result(self.job)["errors"]))

    def test_other_ready_drafts_are_checked_again_quietly_and_stay_ready(self):
        before = self.result(self.other)
        data = self.confirm_line()
        self.assertEqual(data["rechecked"], {"checked": 1, "dropped": []})
        self.assertEqual(self.status(self.other), "ready")
        after = self.result(self.other)
        self.assertTrue(after["ok"])
        # Checked against the fact bank as it is now, with the line in it, not let off on the old pass.
        facts = (WORKSPACE / "profile" / "facts.md").read_bytes()
        self.assertNotEqual(before["checked_sources"][checks.FACTS_FILE], after["checked_sources"][checks.FACTS_FILE])
        self.assertEqual(checks.sources_changed(CFG, after["checked_sources"]), [])
        self.assertIn(HONEST[2:], facts.decode())
        self.assertEqual(self.changed(self.other), [])
        state = self.call("/api/state")[1]
        kinds = {order["job_id"]: order["kind"] for order in state["orders"] if order.get("job_id")}
        self.assertEqual((kinds.get(self.job), kinds.get(self.other)), ("Send", "Send"))
        self.assertEqual(state["stats"]["to_send"], 2)

    def test_a_fact_added_in_the_editor_checks_ready_drafts_again_quietly(self):
        facts = self.facts.replace("- Hired 4 engineers; 2 promoted",
                                   "- Hired 4 engineers; 2 promoted\n- Ran the bench's weekly review", 1)
        self.assertNotEqual(facts, self.facts)
        self.save_facts(facts)
        self.assertEqual(self.status(self.other), "ready")
        self.assertEqual(self.changed(self.other), [])
        self.assertEqual(checks.sources_changed(CFG, self.result(self.other)["checked_sources"]), [])

    def test_an_addition_that_changes_a_verdict_takes_the_draft_out_of_ready(self):
        # An added line can change a verdict too: a contact line that comes before the one the draft has. The full
        # assay runs, so the draft is blocked for it rather than left ready on its old pass.
        facts = self.facts.replace("## Contact\n", "## Contact\n@ Chicago, IL · (555) 010-9999 · alex@example.com\n", 1)
        self.assertNotEqual(facts, self.facts)
        before = (WORKSPACE / "profile" / "facts.md").read_bytes()
        (WORKSPACE / "profile" / "facts.md").write_bytes(facts.encode())
        self.assertEqual(pipeline.recheck_after_facts(self.conn, CFG, before), {"checked": 1, "dropped": [self.other]})
        self.assertEqual(self.status(self.other), "needs_fix")
        self.assertFalse(self.result(self.other)["ok"])

    def test_a_profile_save_that_changes_facts_md_says_so_and_names_what_it_blocked(self):
        # The page reloads its state on facts_changed, so To do stops calling the drafts ready at once, and says which
        # an addition moved to Blocked, rather than leaving them under Send until the next poll.
        facts = self.facts.replace("## Contact\n", "## Contact\n@ Chicago, IL · (555) 010-9999 · alex@example.com\n", 1)
        data = self.save_facts(facts)
        self.assertTrue(data["facts_changed"])
        self.assertEqual(data["rechecked"], {"checked": 1, "dropped": [self.other]})
        edited = facts.replace("- Hired 4 engineers; 2 promoted", "- Hired 5 engineers; 2 promoted", 1)
        data = self.save_facts(edited)
        self.assertTrue(data["facts_changed"])
        self.assertNotIn("rechecked", data)
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        api = app[app.index("async function api("):app.index("// The status each kind of reply")]
        self.assertTrue("facts_changed" in api and "factsSaved(" in api)
        said = app[app.index("function factsSaved("):]
        self.assertTrue("under Blocked" in said[:2000])

    def test_an_edit_or_a_removal_in_facts_md_still_marks_ready_drafts_changed(self):
        edited = self.facts.replace("- Hired 4 engineers; 2 promoted", "- Hired 5 engineers; 2 promoted", 1)
        removed = edited.replace("- Hired 5 engineers; 2 promoted\n", "", 1)
        for name, text in (("edited", edited), ("removed", removed)):
            with self.subTest(name):
                self.assertNotEqual(text, profile.read("facts").replace("\r\n", "\n"))
                passed = self.result(self.other)
                self.save_facts(text)
                self.assertEqual(self.result(self.other), passed)
                self.assertEqual(self.changed(self.other), [checks.FACTS_FILE])
                # Checked again, it passes against the fact bank as it is now, for the next change.
                self.assertTrue(pipeline.finish_job(self.conn, CFG, self.other)["ok"])
                self.conn.commit()

    def test_a_draft_whose_pass_was_already_out_of_date_isnt_passed_quietly(self):
        # Its own file changed since it passed: confirming a line elsewhere doesn't check it again for you.
        with open(self.other_folder / "resume.md", "a", encoding="utf-8") as handle:
            handle.write("\n- Shipped 99 boards.\n")
        passed = self.result(self.other)
        data = self.confirm_line()
        self.assertEqual(data["rechecked"], {"checked": 0, "dropped": []})
        self.assertEqual(self.result(self.other), passed)
        self.assertEqual(self.changed(self.other), ["resume.md", checks.FACTS_FILE])

    def test_a_draft_passed_against_an_older_fact_bank_stays_marked(self):
        # facts.md was edited by hand after it passed, so its pass already didn't vouch for it. A confirmation after
        # that is an addition to a fact bank it was never checked against, and it stays marked.
        facts = WORKSPACE / "profile" / "facts.md"
        self.facts = self.facts.replace("- Hired 4 engineers; 2 promoted", "- Hired 5 engineers; 2 promoted", 1)
        facts.write_bytes(self.facts.encode())
        passed = self.result(self.other)
        self.confirm_line()
        self.assertEqual(self.result(self.other), passed)
        self.assertEqual(self.changed(self.other), [checks.FACTS_FILE])


if __name__ == "__main__":
    unittest.main()
