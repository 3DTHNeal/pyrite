"""The gaps that keep coming up: reading the numbered gap lists in each application's notes, grouping the ones that
name the same requirement, and turning answers into fact-bank lines and rework flags. All of it on the fictional
example, whose two applications both list Rust and team size as gaps."""
import ast
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import time
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from assay import factbank
from pyrite import cli, confirm, factsdoc, gaps, pagestate, profile, prompts, server, steps, store

ACME = "applications/2026-11-acme-robotics-principal-robotics-software-engineer"
GLOBEX = "applications/2026-11-globex-automation-staff-firmware-engineer"

NOTES = """# Initech Controls: Firmware Engineering Manager

## How the posting maps to the record

| What they want | Evidence | Strength |
|---|---|---|
| Rust | Nothing on record | Gap |

## Gaps to prepare for

1. **Hands-on Rust.** *Record silent:* nothing says whether you've written it.
2. **Team size**: The largest team is 7,
   and the posting wants 10.
3. Travel. Up to a quarter of the time.
4. **Public cloud.** Confirmed: you haven't run production services on it.

## Claims to word carefully

1. **Not a gap.** This list isn't read.
"""



def visible(facts: str) -> list[str]:
    """facts.md as the fact check reads it: without comments, each line trimmed, blank ones dropped."""
    return [line.strip() for line in factbank.uncommented(facts).splitlines() if line.strip()]

class Reading(unittest.TestCase):
    def test_the_numbered_list_under_the_gaps_heading_is_read(self):
        found = gaps.parse(NOTES, "applications/initech")
        self.assertEqual([g.name for g in found], ["Hands-on Rust", "Team size", "Travel", "Public cloud"])
        self.assertEqual([g.number for g in found], [1, 2, 3, 4])
        self.assertIn("and the posting wants 10", found[1].text)
        self.assertEqual([g.kind for g in found], ["silent", "open", "open", "known"])
        self.assertTrue(all(g.folder == "applications/initech" for g in found))

    def test_notes_without_the_list_have_no_gaps(self):
        self.assertEqual(gaps.parse("# Acme: Engineer\n\n## Claims to word carefully\n\n1. **X.** y\n"), [])

    def test_wordings_of_one_requirement_match_and_others_dont(self):
        same = lambda a, b: gaps.same(gaps.tokens(a), gaps.tokens(b))
        self.assertTrue(same("Hands-on C++", "C++ depth"))
        self.assertTrue(same("Vendors", "Vendor management"))
        self.assertTrue(same("Public cloud", "Production services and public cloud"))
        self.assertTrue(same("Bench results aren’t field results", "Bench results are not field results"))
        self.assertFalse(same("Kubernetes", "Rust"))
        self.assertFalse(same("Domain", "HR technology domain"))  # A category names no requirement of its own.
        self.assertIn("c", gaps.tokens("C and Python"))
        self.assertIn("c++", gaps.tokens("Hands-on C/C++"))

    def test_a_category_name_is_matched_by_what_follows_it(self):
        # Three gaps called "Domain" in three postings: two about data centers, one about wearables.
        notes = {
            "a": "## Gaps to prepare for\n\n1. **Domain.** Data center power infrastructure.\n",
            "b": "## Gaps to prepare for\n\n1. **Domain.** Data center power infrastructure experience.\n",
            "c": "## Gaps to prepare for\n\n1. **Domain.** Consumer wearables.\n",
        }
        found = gaps.group([gap for folder, text in notes.items() for gap in gaps.parse(text, folder)])
        self.assertEqual(sorted(len(g.folders) for g in found), [1, 2])
        # With nothing after the name either, each stands alone.
        bare = gaps.group(gaps.parse("## Gaps to prepare for\n\n1. **Domain.**\n", "a") + gaps.parse("## Gaps to prepare for\n\n1. **Domain.**\n", "b"))
        self.assertEqual([g.folders for g in bare], [["a"], ["b"]])

    def test_grouping_puts_each_gap_where_checking_every_group_would(self):
        # Only groups sharing a word with a gap are checked against it, which must change nothing.
        names = ["Rust", "Rust in production", "Team size", "Leading a team of ten", "C++", "Hands-on C++", "Kubernetes",
                 "Vendor management", "Vendors", "Public cloud", "Production services", "Domain", "Size of team",
                 "Production Rust services", "Cloud vendors", "Domain"]
        found = [gaps.Gap(f"f{i % 5}", i, name, name, "open", gaps.tokens(name)) for i, name in enumerate(names * 3)]

        def every(items):
            groups: list[list[gaps.Gap]] = []
            for gap in items:
                home = next((g for g in groups if any(gaps.same(gap.tokens, other.tokens) for other in g)), None)
                if home is None:
                    groups.append(home := [])
                home.append(gap)
            return sorted(sorted((gap.folder, gap.number) for gap in g) for g in groups)

        grouped = sorted(sorted((gap.folder, gap.number) for gap in g.gaps) for g in gaps.group(found))
        self.assertEqual(grouped, every(found))

    def test_the_example_ranks_what_its_applications_raise(self):
        found = gaps.view()
        # Four applications, two of which raise only safety certification, which the fact bank already lists as unsupported.
        self.assertEqual(found["applications"], 4)
        by_id = {g["id"]: g for g in found["groups"]}
        self.assertEqual([g["id"] for g in gaps.questions(found)], ["rust", "team-size"])
        self.assertEqual(by_id["rust"]["count"], 2)
        self.assertEqual(by_id["rust"]["kinds"], {"silent": 2})
        self.assertEqual({m["folder"] for m in by_id["rust"]["members"]}, {ACME, GLOBEX})
        # Already under Unsupported in the example's fact bank, so not asked again.
        self.assertEqual(by_id["safety-certification"]["state"], "unsupported")
        self.assertEqual(by_id["travel"]["count"], 1)
        self.assertEqual([g["id"] for g in gaps.questions(found, 1)], ["rust", "team-size", "travel"])

    def test_each_fact_line_is_read_once_however_many_gaps_there_are(self):
        # The dashboard builds this on every refresh. Reading the fact bank again for each gap took seconds.
        facts = (gaps.store.ROOT / "profile" / "facts.md").read_text(encoding="utf-8")
        lines = len(gaps._fact_lines(facts)) + len(gaps._unsupported(facts))
        found_gaps = len(gaps.read_all(gaps.store.ROOT)[0])
        with mock.patch.object(gaps, "tokens", wraps=gaps.tokens) as counted:
            gaps.view()
        # Each line once, and each gap's name (or the text after it) once or twice.
        self.assertLessEqual(counted.call_count, lines + found_gaps * 2)

    def test_the_tailor_is_told_the_shape_the_count_reads(self):
        text = prompts.template("tailor.md")
        self.assertIn("## Gaps to prepare for", text)
        self.assertIn("*Record silent*", text)


class AStatedMinimum(unittest.TestCase):
    """Which drafts' notes say your record is under a minimum the posting states (#944), in the words older notes used too."""
    UNMET = (
        "1. **Eight years of robotics.** *Stated minimum.* The record has six.",
        "1. **Eight years of robotics.** *Stated minimum:* the record has six.",
        "1. **Rust in production.** This is a stated minimum. Your record has none.",
        "1. **Fab experience.** A minimum qualification, and you have not worked in one.",
        "1. **PLC programming.** You have none, and it's the first minimum.",
        "1. **Team leadership.** This is the stated minimum you don't meet as written.",
        "1. **Fleet operations.** You do not meet the minimum here.",
        "1. **Linux administration.** Three years of it are stated minimums. The record shows one.",
        "- **Check before applying:** **Five years managing.** The minimum is 5+ years of managing teams, and the record shows a little over four.",
        "- **Check before applying:** **Cloud platforms.** Running services on one is a minimum qualification, and your record shows none.",
        "- **Check before applying:** **Robotics years.** The record has six years, so decide whether to apply short of a stated minimum.",
    )
    MET = (
        "- **Stated minimum:** a bachelor's degree and 8+ years in robotics.",
        "- **Stated minimum:** a bachelor's degree and 8+ years in robotics. You clear this easily.",
        "1. **Simulink.** A plus, not a minimum.",
        "1. **C#.** C++ is accepted for it, so this costs ranking and doesn't fail a minimum.",
        "1. **Chemistry degree.** Yours meets the stated minimum, but the team is chemists.",
        "1. **ROS 2.** *Record silent.* This is half of the minimum.",
        "1. **ROS 2.** *Stated minimum.* *Record silent:* nothing says whether you've used it.",
        "1. **Layout tools.** It's in the minimum list, though only one of the six is required.",
        "1. **Start date.** If the project began in May you meet this minimum, so confirm it.",
        "1. **Layout rules.** Be ready to explain minimum width and spacing.",
        "1. **Hands-on Rust.** The record has one small project.",
        "- **Check before applying:** **No chip design.** You meet the written minimum through Python, but the daily work is layout.",
        "- **Check before applying:** **Oregon residency.** The remote option is open only to Washington residents.",
        "The team is small, and its minimum is on call one week in six.",
    )

    def test_only_what_the_notes_say_you_lack(self):
        for unmet, lines in ((True, self.UNMET), (False, self.MET)):
            for line in lines:
                with self.subTest(line):
                    text = f"# Contoso: Controls Engineer\n\n{line if line[0] != '1' else ''}\n\n## Gaps to prepare for\n\n{line if line[0] == '1' else ''}\n"
                    self.assertEqual(bool(gaps.unmet_minimum(text)), unmet)

    def test_notes_saved_again_are_read_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(gaps.unmet_in(Path(tmp)), "")
            for line, found in ((self.UNMET[0], "Eight years of robotics"), (self.MET[2], "")):
                (Path(tmp) / "notes.md").write_text(f"## Gaps to prepare for\n\n{line}\n", encoding="utf-8")
                self.assertEqual(gaps.unmet_in(Path(tmp)), found)


class Workspace(support.Base):
    """A real workspace: the example's profile and applications, a database with the two jobs, Acme sent and Globex not.
    Holds no tests of its own."""

    def setUp(self):
        super().setUp()
        self.root = Path(self.tmp.name) / "workspace"
        for part in ("profile", "applications"):
            shutil.copytree(store.EXAMPLE_ROOT / part, self.root / part)
        for target, name, value in ((store, "ROOT", self.root), (server, "ROOT", self.root), (pagestate, "ROOT", self.root),
                                    (store, "IS_EXAMPLE", False), (store, "DB_PATH", Path(self.tmp.name) / "t.db")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.acme = self.add(company="Acme Robotics", title="Principal Robotics Software Engineer", status="applied",
                             applied_at=store.now(), app_folder=ACME)
        self.globex = self.add(company="Globex Automation", title="Staff Firmware Engineer", status="needs_fix",
                               app_folder=GLOBEX, source_id="2")
        self.conn.commit()
        # The server opens the workspace's database itself, which is this test's.
        self.conn.close()
        self.conn = store.connect()

    def facts(self) -> str:
        return profile.read("facts")

    def draft(self, *answers):
        return steps.draft("gaps", {"answers": list(answers)}, profile.versions())

    def save(self, *answers):
        result = self.draft(*answers)
        return server._save_profile({"changes": result["changes"], "based_on": profile.versions(), "step": "gaps",
                                     "reason": "Gaps to answer", "answers": list(answers)})

    def events(self, kind=gaps.ANSWERED):
        return [tuple(row) for row in self.conn.execute("SELECT job_id, detail FROM events WHERE kind = ?", (kind,))]


class Answering(Workspace):
    def test_a_yes_adds_the_fact_under_the_chosen_section_and_needs_no_code(self):
        result = self.draft({"id": "rust", "answer": "yes", "text": "- Wrote a CAN driver in Rust for the test bench",
                             "section": "Robotics and firmware"})
        self.assertEqual(result["code"], [])
        self.assertEqual(result["count"], 1)
        doc = factsdoc.Doc(result["changes"]["facts"])
        section = doc.section("Robotics and firmware")
        self.assertIn("Wrote a CAN driver in Rust for the test bench", [i.text for i in doc.items(section)])
        # A new section is made before the ones that approve nothing.
        result = self.draft({"id": "rust", "answer": "yes", "text": "Rust on the bench", "section": "Languages"})
        titles = [s.title for s in factsdoc.Doc(result["changes"]["facts"]).sections()]
        self.assertLess(titles.index("Languages"), titles.index("Do not use"))

    def test_a_yes_gets_an_id_once_the_bank_cites_facts_by_id_and_is_still_recorded(self):
        path = self.root / "profile" / "facts.md"
        path.write_text(path.read_text(encoding="utf-8").replace("- Hired 4 engineers; 2 promoted", "- Hired 4 engineers; 2 promoted {#hired-4}"),
                        encoding="utf-8")
        answer = {"id": "rust", "answer": "yes", "text": "Wrote a CAN driver in Rust for the test bench", "section": "Robotics and firmware"}
        result = self.draft(answer)
        self.assertIn("- Wrote a CAN driver in Rust for the test bench {#wrote-can-driver}\n", support.lf(result, "facts"))
        self.save(answer)
        self.assertEqual([row["id"] for row in gaps.answers()], ["rust"], "the line with its id counts as the answer's")

    def test_a_no_goes_under_unsupported_in_the_gaps_words_or_yours(self):
        result = self.draft({"id": "team-size", "answer": "no"})
        doc = factsdoc.Doc(result["changes"]["facts"])
        unsupported = doc.section("Unsupported")
        self.assertIn("Team size", [i.text for i in doc.items(unsupported)])
        self.assertEqual(result["code"], [])
        result = self.draft({"id": "team-size", "answer": "no", "text": "Leading a team of 10 or more"})
        self.assertIn("Leading a team of 10 or more", result["changes"]["facts"])

    def test_answers_that_cant_be_written_are_refused(self):
        for answer, why in (({"id": "nope", "answer": "no"}, "Your gaps changed"),
                            ({"id": "rust", "answer": "yes", "text": "Rust", "section": ""}, "Choose the section"),
                            ({"id": "rust", "answer": "yes", "text": "Rust", "section": "Unsupported"}, "approves nothing"),
                            ({"id": "rust", "answer": "maybe"}, "yes or no"),
                            ({"id": "rust", "answer": "yes", "text": "two\nlines", "section": "Leadership"}, "line break")):
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, why):
                self.draft(answer)
        # A yes still being written adds nothing yet.
        self.assertEqual(self.draft({"id": "rust", "answer": "yes", "text": "", "section": "Leadership"})["count"], 0)

    def test_a_fact_that_names_something_off_limits_is_pointed_out(self):
        result = self.draft({"id": "rust", "answer": "yes", "text": "Wrote Rust tooling for Bluebird", "section": "Leadership"})
        self.assertTrue(any("Never mention" in note for note in result["notes"]))

    def test_saving_records_the_answer_and_flags_only_unsent_drafts(self):
        page = self.save({"id": "rust", "answer": "yes", "text": "Wrote a CAN driver in Rust", "section": "Robotics and firmware"})
        self.assertIn("Wrote a CAN driver in Rust", self.facts())
        rows = gaps.answers()
        self.assertEqual([(r["id"], r["answer"], r["lines"]) for r in rows], [("rust", "yes", ["Wrote a CAN driver in Rust"])])
        flagged = self.events()
        self.assertEqual([job for job, _ in flagged], [self.globex])  # Acme was sent, so it's a record.
        self.assertIn("You answered “Rust”", flagged[0][1])
        # The section stops asking it, and History keeps the file from before.
        rust = next(g for g in page["gaps"]["groups"] if g["id"] == "rust")
        self.assertEqual(rust["state"], "answered")
        self.assertEqual([g["id"] for g in gaps.questions(page["gaps"])], ["team-size"])
        self.assertEqual(profile.history()[0]["step"], "gaps")

    def test_a_draft_that_asks_you_to_check_what_you_answered_is_flagged_too(self):
        # Its numbered gaps don't list it, so only the line it shows before you apply says the record is silent.
        notes = support.store.ROOT / GLOBEX / "notes.md"
        was = notes.read_bytes()
        line = "- **Check before applying:** "
        asks = ("**Export control (ITAR).** The posting needs a U.S. person. The record doesn't state your citizenship, so confirm it.",
                "**U.S. citizenship.** It's required, and your fact bank doesn't say either way.",
                "**Eligibility.** You must be a U.S. citizen, and that isn't on record.")
        says_nothing = ("**Export control (ITAR).** The posting needs a U.S. person, so confirm your citizenship is on the form.",
                        "**Citizens Bank account.** The record doesn't say whether you have one.",
                        "**Relocation.** The record doesn't state whether you'd move.")
        match = {"label": "U.S. citizenship", "members": [{"folder": ACME, "job_id": self.acme, "status": "applied", "sent": True,
                                                            "name": "U.S. citizenship", "text": "U.S. citizenship. The record is silent."}]}
        row = {"answer": "yes", "lines": ["Is a U.S. citizen"]}
        for each, told in (*((ask, True) for ask in asks), *((ask, False) for ask in says_nothing)):
            with self.subTest(each):
                notes.write_bytes(was + f"\n{line}{each}\n".encode())
                self.assertEqual(gaps.flag(self.conn, match, row), [self.globex] if told else [])
        self.assertIn("You answered “U.S. citizenship”, which this draft's notes ask you to check before you apply", self.events()[0][1])
        # One that's been sent is a record.
        notes.write_bytes(was + f"\n{line}{asks[0]}\n".encode())
        self.conn.execute("UPDATE jobs SET applied_at = '2026-11-20T12:00:00+00:00' WHERE id = ?", (self.globex,))
        self.assertEqual(gaps.flag(self.conn, match, row), [])

    def test_what_is_recorded_follows_the_file_not_the_page(self):
        result = self.draft({"id": "team-size", "answer": "no"})
        with self.assertRaisesRegex(ValueError, "“Rust” isn't in what this would save"):
            server._save_profile({"changes": result["changes"], "based_on": profile.versions(), "step": "gaps",
                                  "answers": [{"id": "team-size", "answer": "no"},
                                              {"id": "rust", "answer": "yes", "text": "Rust everywhere", "section": "Leadership"}]})
        self.assertEqual(gaps.answers(), [])

    def test_a_save_that_loosens_a_check_still_asks_for_a_code(self):
        # Taking a line off Unsupported is loosening wherever the save comes from.
        facts = "".join(line for line in self.facts().splitlines(keepends=True) if "Safety certification" not in line)
        self.assertNotEqual(facts, self.facts())
        with mock.patch.object(confirm.notify, "send_code", return_value=True), self.assertRaises(confirm.CodeNeeded):
            server._save_profile({"changes": {"facts": facts}, "based_on": profile.versions(), "step": "gaps", "answers": []})
        confirm._clear()

    def test_the_rework_flag_shows_on_the_to_do_list_until_seen_or_rewritten(self):
        self.save({"id": "team-size", "answer": "no"})
        state = server.build_state(self.conn, support.CFG)
        rework = [o for o in state["orders"] if o["kind"] == "Rework"]
        self.assertEqual([o["job_id"] for o in rework], [self.globex])
        self.assertEqual(rework[0]["action"], "gap_seen")
        self.assertIn("Team size", rework[0]["detail"])
        server.apply_action(self.conn, self.globex, {"action": "gap_seen"}, support.CFG)
        self.conn.commit()
        self.assertFalse([o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Rework"])
        # A later answer flags it again, and a resume rewritten after it clears that.
        gaps.forget("team-size")
        self.save({"id": "rust", "answer": "no"})
        self.assertTrue([o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Rework"])
        resume = self.root / GLOBEX / "resume.md"
        later = time.time() + 5
        os.utime(resume, (later, later))
        self.assertFalse([o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Rework"])

    def test_na_and_back_to_triage_change_nothing_the_fact_check_reads(self):
        before = self.facts()
        page = self.save({"id": "team-size", "answer": "dismissed", "note": "Not a fact to settle."})
        self.assertEqual(visible(self.facts()), visible(before))
        self.assertEqual([g["id"] for g in gaps.questions(page["gaps"])], ["rust"])
        page = server._gap_question({"action": "forget", "id": "team-size"})
        self.assertEqual(self.facts(), before)
        self.assertEqual([g["id"] for g in gaps.questions(page["gaps"])], ["rust", "team-size"])
        with self.assertRaisesRegex(ValueError, "wasn't answered"):
            server._gap_question({"action": "forget", "id": "team-size"})
        with self.assertRaisesRegex(ValueError, "triage"):
            server._gap_question({"action": "delete", "id": "team-size"})

    def test_a_reason_for_na_is_kept_for_the_drafter(self):
        before = self.facts()
        page = self.save({"id": "rust", "answer": "dismissed", "note": "Rust isn't the job; C is."})
        rust = next(g for g in page["gaps"]["groups"] if g["id"] == "rust")
        self.assertEqual((rust["state"], rust["answer"]["answer"], rust["answer"]["reason"]),
                         ("answered", "dismissed", "Rust isn't the job; C is."))
        # A note under Unsupported, which the fact check reads past.
        self.assertRegex(self.facts(), r"<!-- Reviewed gap “Rust”, \d{4}-\d{2}-\d{2}: N/A\. Rust isn't the job; C is\. -->")
        self.assertEqual(visible(self.facts()), visible(before))
        # And the unsent draft that lists the gap was written without it, so it's flagged for rework.
        flagged = self.events()
        self.assertEqual([job for job, _ in flagged], [self.globex])
        self.assertIn("Rust isn't the job; C is.", flagged[0][1])
        server._gap_question({"action": "forget", "id": "rust"})
        self.assertEqual(self.facts(), before)

    def test_no_screen_or_message_says_whitelist(self):
        # It sounds like approving the claim, and does the reverse (#657). The names in the code and the saved files stay.
        kept, found = {"whitelist", "whitelisted"}, []
        for path in sorted(Path(gaps.__file__).parent.glob("**/*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(node.body[0].value) for node in ast.walk(tree)
                    if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and node.body and isinstance(node.body[0], ast.Expr)}
            found += [f"{path.name}: {node.value[:80]}" for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                      and id(node) not in docs and node.value not in kept and "whitelist" in node.value.lower()]
        for path in sorted(server.STATIC.glob("**/*.js")):
            code = re.sub(r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.M)
            found += [f"{path.name}: {said[:80]}" for said in re.findall(r'"[^"\n]*"|`[^`]*`', code)
                      if said.strip('"') not in kept and "whitelist" in said.lower()]
        self.assertEqual(found, [])

    def test_clearing_triage_holds_until_a_new_gap_comes(self):
        before = self.facts()
        self.assertEqual(next(n for n in profile.view()["needs"] if n["step"] == "gaps")["severity"], "info")
        page = self.save({"id": "rust", "answer": "dismissed"}, {"id": "team-size", "answer": "dismissed"})
        self.assertEqual(visible(self.facts()), visible(before))
        self.assertEqual(gaps.questions(page["gaps"]), [])
        view = profile.view()
        section = next(s for s in view["steps"] if s["id"] == "gaps")
        self.assertEqual((section["status"], section["summary"]), ("set", "Nothing in triage: 2 N/A"))
        self.assertFalse(any(n["step"] == "gaps" for n in view["needs"]))
        # A requirement that's new to the notes is asked, alone, and the section wants you again.
        fourth = self.root / "applications" / "2026-12-hooli-firmware-lead"
        fifth = self.root / "applications" / "2026-12-umbrella-firmware-lead"
        for folder in (fourth, fifth):
            folder.mkdir()
            (folder / "notes.md").write_text("# X: Y\n\n## Gaps to prepare for\n\n1. **Hands-on Zephyr RTOS.** Nothing on record.\n",
                                             encoding="utf-8")
        found = gaps.view(self.conn)
        self.assertEqual([g["label"] for g in gaps.questions(found)], ["Hands-on Zephyr RTOS"])
        self.assertEqual(next(n for n in profile.view()["needs"] if n["step"] == "gaps")["severity"], "info")
        self.assertEqual(self.facts().count("<!-- Reviewed gap"), 2)

    def test_a_new_wording_of_an_answered_gap_counts_as_answered(self):
        self.save({"id": "rust", "answer": "no"})
        third = self.root / "applications" / "2026-11-initech-firmware-manager"
        third.mkdir()
        (third / "notes.md").write_text(NOTES, encoding="utf-8")
        found = gaps.view(self.conn)
        rust = next(g for g in found["groups"] if g["id"] == "rust")
        self.assertEqual(rust["state"], "answered")
        self.assertEqual(rust["count"], 3)
        self.assertTrue(rust["raised_again"])  # Those notes were written after the answer.

    def test_the_hub_says_how_many_questions_are_waiting(self):
        view = profile.view()
        section = next(s for s in view["steps"] if s["id"] == "gaps")
        self.assertEqual(section["summary"], "2 in triage, from 4 applications")
        self.assertEqual(section["status"], "set")  # A note asks for nothing, so it marks no section (#537).
        self.assertTrue(any(n["step"] == "gaps" for n in view["needs"]))

    def test_the_to_do_list_asks_once_a_gap_comes_up_three_times(self):
        self.assertFalse([o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Gaps to answer"])
        third = self.root / "applications" / "2026-11-initech-firmware-manager"
        third.mkdir()
        (third / "notes.md").write_text(NOTES, encoding="utf-8")
        order = next(o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Gaps to answer")
        self.assertEqual(order["tab"], "profile/gaps")
        self.assertIsNone(order["job_id"])
        self.assertIn("“Rust” in 3", order["detail"])


class Command(Workspace):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                cli.main(["gaps", *argv])
            except SystemExit as stop:
                return out.getvalue() + str(stop.code or "")
        return out.getvalue()

    def test_listing_prints_json_to_a_pipe(self):
        found = json.loads(self.run_cli())
        self.assertEqual([g["id"] for g in found["groups"]], ["rust", "team-size"])
        self.assertEqual(len(json.loads(self.run_cli("--all"))["groups"]), 4)

    def test_listing_in_words(self):
        with mock.patch.object(cli, "_as_json", return_value=False):
            text = self.run_cli()
        self.assertIn("2 requirements keep coming up as gaps, from 4 applications' notes", text)
        self.assertIn("rust  Rust", text)
        self.assertIn("1 more gap came up in fewer applications", text)

    def test_answering_from_the_command_line(self):
        text = self.run_cli("answer", "rust", "--yes", "Wrote a CAN driver in Rust", "--section", "Robotics and firmware")
        self.assertIn("Added “Wrote a CAN driver in Rust” under Robotics and firmware", text)
        self.assertIn("1 draft you haven't sent lists this gap", text)
        self.assertIn("Wrote a CAN driver in Rust", self.facts())
        text = self.run_cli("answer", "team-size", "--no")
        self.assertIn("under Unsupported", text)
        self.assertEqual({r["id"]: r["answer"] for r in gaps.answers()}, {"rust": "yes", "team-size": "no"})
        self.assertIn("Choose the section", self.run_cli("answer", "travel", "--yes", "Travelled a lot"))
        self.assertIn("Say how big the gap is", self.run_cli("answer", "travel"))
        text = self.run_cli("answer", "travel", "--partial", "--fact", "Travelled a week a month", "--section", "Leadership", "--note", "Not abroad")
        self.assertIn("“Travel” is now “Partial gap”. Added “Travelled a week a month” under Leadership", text)
        self.assertIn("“Travel” is now “N/A”", self.run_cli("answer", "travel", "--na", "--note", "A choice, not a fact."))
        self.assertEqual({r["id"]: r.get("reason") for r in gaps.answers()}["travel"], "A choice, not a fact.")
        self.assertIn("back in triage", self.run_cli("forget", "travel"))
        self.assertIn("No gap called", self.run_cli("answer", "nope", "--no"))

    def test_the_example_cant_be_answered(self):
        with mock.patch.object(store, "IS_EXAMPLE", True):
            self.assertIn("fictional example", self.run_cli("answer", "rust", "--no"))
            with self.assertRaisesRegex(ValueError, "demo"):
                server._gap_question({"action": "forget", "id": "rust"})


class Untouched(unittest.TestCase):
    def test_a_workspace_with_no_applications_has_no_questions(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            found = gaps.view(root=Path(tmp))
        self.assertEqual(found, {"groups": [], "applications": 0, "gaps": 0, "ask_from": gaps.ASK_FROM,
                                 "sizes": [*gaps.SIZES, gaps.NOT_A_GAP]})

    def test_an_answers_file_that_wont_read_counts_as_none(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, mock.patch.object(store, "ROOT", Path(tmp)):
            (Path(tmp) / "data").mkdir()
            (Path(tmp) / "data" / "gap-answers.json").write_text("{not json", encoding="utf-8")
            self.assertEqual(gaps.answers(), [])


if __name__ == "__main__":
    unittest.main()
