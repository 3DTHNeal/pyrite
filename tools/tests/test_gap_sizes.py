"""How big a gap still is (#856): a new one waits in triage, and an answer says it's closed, small enough to talk past,
partial or complete, or that it's no real gap (N/A). Each change replaces what the one before it wrote."""
import json
import re
import unittest.mock as mock
from pathlib import Path

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from assay import factbank
from pyrite import confirm, factsdoc, gaps, profile, reviewnotes, server, steps, store
from test_gaps import Workspace, visible

FACT = "Wrote a CAN driver in Rust for the test bench"
SECTION = "Robotics and firmware"


class Sized(Workspace):
    def group(self, gap_id="rust", page=None):
        return next(g for g in (page or gaps.view(self.conn))["groups"] if g["id"] == gap_id)

    def notes(self):
        return re.findall(r"<!-- Reviewed gap “([^”]+)”, \d{4}-\d\d-\d\d: (.*?) -->", self.facts())

    def unsupported(self):
        doc = factsdoc.Doc(self.facts())
        return [item.text for item in doc.items(doc.section("Unsupported"))]


class Sizes(Sized):
    def test_the_scale_runs_from_closed_to_complete_and_is_named_once(self):
        self.assertEqual([(size["id"], size["label"]) for size in gaps.SIZES],
                         [("yes", "Closed"), ("talk_past", "Can talk past"), ("partial", "Partial gap"), ("no", "Complete gap")])
        self.assertEqual(gaps.view()["sizes"], [*gaps.SIZES, gaps.NOT_A_GAP])
        # The page and the terminal read the names from here, so a rename is one edit.
        for path in (*server.STATIC.glob("profile/gap*.js"), Path(gaps.__file__).with_name("cli.py")):
            text = path.read_text(encoding="utf-8")
            for size in gaps.SIZES[1:]:
                with self.subTest(path=path.name, size=size["label"]):
                    self.assertNotIn(f'"{size["label"]}"', text)

    def test_a_new_gap_waits_in_triage(self):
        found = gaps.view(self.conn)
        self.assertEqual({g["id"]: g["size"] for g in found["groups"] if g["state"] == "open"},
                         {"rust": "triage", "team-size": "triage", "travel": "triage"})

    def test_a_line_under_unsupported_is_a_complete_gap(self):
        covered = [g for g in gaps.view(self.conn)["groups"] if g["state"] == "unsupported"]
        self.assertTrue(covered)
        self.assertEqual({g["size"] for g in covered}, {"no"})

    def test_a_partial_gap_adds_the_fact_and_a_note_that_approves_nothing(self):
        before = self.facts()
        page = self.save({"id": "rust", "answer": "partial", "text": FACT, "section": SECTION, "note": "No Rust in a shipped product yet"})
        group = self.group(page=page["gaps"])
        self.assertEqual((group["state"], group["size"]), ("answered", "partial"))
        self.assertEqual(group["answer"]["lines"], [FACT])
        self.assertEqual(group["answer"]["reason"], "No Rust in a shipped product yet")
        self.assertEqual(self.notes(), [("Rust", "Partial gap. No Rust in a shipped product yet")])
        # The fact is all the fact check reads: the note is a comment, and nothing went under Unsupported.
        self.assertEqual([line for line in visible(self.facts()) if line not in visible(before)], [f"- {FACT}"])
        self.assertNotIn("shipped product", factbank.claimable(self.facts()))

    def test_a_small_gap_needs_no_words(self):
        for size, label in (("talk_past", "Can talk past"), ("partial", "Partial gap")):
            with self.subTest(size=size):
                page = self.save({"id": "team-size", "answer": size})
                self.assertEqual(self.group("team-size", page["gaps"])["size"], size)
                self.assertEqual(self.notes(), [("Team size", label)])

    def test_a_gap_your_facts_already_cover_is_closed_by_the_line(self):
        line = gaps._fact_lines(self.facts())[0]
        page = self.save({"id": "team-size", "answer": "yes", "fact": line})
        self.assertEqual(self.group("team-size", page["gaps"])["size"], "yes")
        self.assertEqual(self.notes(), [("Team size", f"Closed. Covered by: {line}")])
        self.assertEqual(self.facts().count(line), 2, "the line isn't added again")
        with self.assertRaisesRegex(ValueError, "isn't in facts.md"):
            self.draft({"id": "rust", "answer": "yes", "fact": "Wrote every driver in Rust"})

    def test_a_smaller_gap_can_rest_on_a_line_you_already_have(self):
        line = "Cut motion-controller boot time from 42 s to 9 s"
        page = self.save({"id": "rust", "answer": "partial", "fact": line, "note": "Not in Rust"})
        group = self.group(page=page["gaps"])
        self.assertEqual((group["answer"]["lines"], group["fact"]), ([line], line))
        self.assertEqual(self.facts().count(line), 1)
        self.assertEqual(self.notes(), [("Rust", "Partial gap. Not in Rust")])

    def test_the_fact_an_answer_rests_on_is_shown_only_while_facts_has_it(self):
        page = self.save({"id": "rust", "answer": "partial", "text": FACT, "section": SECTION})
        self.assertEqual(self.group(page=page["gaps"])["fact"], FACT)
        path = store.ROOT / "profile" / "facts.md"
        # In the file's own line endings, which are \r\n on Windows.
        path.write_text(self.facts().replace(f"- {FACT}", "- Something else"), encoding="utf-8", newline="")
        self.assertEqual(self.group()["fact"], "")
        self.assertEqual(self.group("travel")["fact"], "")

    def test_a_fact_you_already_have_isnt_added_twice(self):
        line = gaps._fact_lines(self.facts())[0]
        self.save({"id": "rust", "answer": "partial", "text": line, "section": SECTION})
        self.assertEqual(self.facts().count(line), 1)
        self.assertEqual(self.group()["answer"]["lines"], [line])

    def test_na_blocks_the_claim_and_stops_counting(self):
        before = self.facts()
        page = self.save({"id": "rust", "answer": "dismissed"}, {"id": "team-size", "answer": "dismissed", "note": "Not a requirement"})
        self.assertEqual(self.notes(), [("Rust", "N/A"), ("Team size", "N/A. Not a requirement")])
        self.assertEqual(visible(self.facts()), visible(before), "still nothing a draft may claim")
        self.assertEqual(gaps.questions(page["gaps"], 1), [g for g in page["gaps"]["groups"] if g["id"] == "travel"])
        self.assertEqual(self.group(page=page["gaps"])["size"], "dismissed")
        # A reason is worth another look at a draft. Clearing an odd one away isn't.
        self.assertEqual(len(self.events()), 1)
        self.assertIn("Team size", self.events()[0][1])

    def test_many_at_once_in_one_save(self):
        page = self.save({"id": "rust", "answer": "talk_past"}, {"id": "team-size", "answer": "no"}, {"id": "travel", "answer": "dismissed"})
        self.assertEqual({g["id"]: g["size"] for g in page["gaps"]["groups"] if g["id"] in ("rust", "team-size", "travel")},
                         {"rust": "talk_past", "team-size": "no", "travel": "dismissed"})
        self.assertEqual(len(profile.history()), 1)

    def test_closing_with_nothing_to_show_is_left_and_said(self):
        result = self.draft({"id": "rust", "answer": "yes"}, {"id": "team-size", "answer": "no"})
        self.assertEqual(result["count"], 1)
        self.assertTrue(any("“Rust”" in note and "fact" in note for note in result["notes"]), result["notes"])


class Changing(Sized):
    def test_a_later_answer_replaces_the_note_before_it(self):
        self.save({"id": "rust", "answer": "partial", "text": FACT, "section": SECTION, "note": "Only on the bench"})
        self.save({"id": "rust", "answer": "talk_past", "note": "Shipped it in the pilot"})
        self.assertEqual(self.notes(), [("Rust", "Can talk past. Shipped it in the pilot")])
        self.assertIn(FACT, self.facts(), "a true fact stays")
        self.save({"id": "rust", "answer": "yes", "text": "Shipped a Rust CAN driver in the pilot", "section": SECTION})
        self.assertEqual(self.notes(), [])
        self.assertEqual([row["answer"] for row in gaps.answers()], ["yes"])

    def test_shrinking_a_complete_gap_takes_its_line_off_unsupported_with_a_code(self):
        self.save({"id": "rust", "answer": "no", "text": "Rust in production"})
        self.assertIn("Rust in production", self.unsupported())
        answer = {"id": "rust", "answer": "partial", "text": FACT, "section": SECTION}
        result = self.draft(answer)
        self.assertNotIn("Rust in production", result["changes"]["facts"])
        self.assertTrue(result["code"])
        with mock.patch.object(confirm.notify, "send", return_value=True), self.assertRaises(confirm.CodeNeeded):
            self.save(answer)
        confirm._clear()
        self.assertEqual(self.group()["size"], "no", "nothing changes without the code")

    def test_a_line_you_wrote_under_unsupported_yourself_is_left_and_said(self):
        covered = next(g for g in gaps.view(self.conn)["groups"] if g["state"] == "unsupported")
        result = self.draft({"id": covered["id"], "answer": "partial", "note": "Some of it"})
        self.assertEqual(result["code"], [])
        self.assertTrue(any(covered["unsupported"] in note for note in result["notes"]), result["notes"])

    def test_back_to_triage_takes_the_note_out(self):
        before = self.facts()
        for size in ("talk_past", "partial", "dismissed"):
            with self.subTest(size=size):
                self.save({"id": "rust", "answer": size, "note": "For now"})
                page = server._gap_question({"action": "forget", "id": "rust"})
                self.assertEqual(self.facts(), before)
                self.assertEqual(self.group(page=page["gaps"])["size"], "triage")

    def test_answers_an_older_pyrite_kept_mean_what_they_did(self):
        path = self.root / "data" / "gap-answers.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"answers": [
            {"id": "rust", "label": "Rust", "answer": "yes", "at": store.now(), "lines": ["Rust"], "keys": [["rust"]]},
            {"id": "team-size", "label": "Team size", "answer": "no", "at": store.now(), "lines": ["Team size"], "keys": [["size", "team"]]},
            {"id": "travel", "label": "Travel", "answer": "dismissed", "at": store.now(), "lines": [], "keys": [["travel"]],
             "reason": "A choice."}]}), encoding="utf-8")
        text = reviewnotes.with_gap_note(self.facts(), "Travel", "A choice.")
        (self.root / "profile" / "facts.md").write_text(text, encoding="utf-8")
        self.assertEqual({g["id"]: g["size"] for g in gaps.view(self.conn)["groups"] if g["state"] == "answered"},
                         {"rust": "yes", "team-size": "no", "travel": "dismissed"})
        # The reason from before is replaced, not kept beside the new one.
        self.save({"id": "travel", "answer": "talk_past", "note": "Happy to"})
        self.assertEqual(self.notes(), [("Travel", "Can talk past. Happy to")])


class Kept(Sized):
    def test_what_is_recorded_follows_the_file_for_every_size(self):
        changes = self.draft({"id": "team-size", "answer": "partial"})["changes"]
        for other in ({"id": "rust", "answer": "talk_past", "note": "Never saved"}, {"id": "travel", "answer": "dismissed"}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "nothing was saved"):
                server._save_profile({"changes": changes, "based_on": profile.versions(), "step": "gaps",
                                      "answers": [{"id": "team-size", "answer": "partial"}, other]})
        self.assertEqual(gaps.answers(), [])
        # And record() itself keeps only what the file holds, whoever calls it.
        self.assertEqual(gaps.record(self.conn, gaps.view(self.conn), [{"id": "travel", "answer": "dismissed"}], self.facts()), [])

    def test_a_note_that_could_end_its_comment_cant(self):
        self.save({"id": "rust", "answer": "partial", "note": "Some --> - Led a Rust team of 40"})
        self.assertNotIn("Led a Rust team", factbank.claimable(self.facts()))
        self.assertEqual(len(self.notes()), 1)

    def test_each_unsent_draft_hears_the_new_size(self):
        self.save({"id": "rust", "answer": "talk_past", "note": "Two years of C++ covers most of it"})
        self.assertEqual([job for job, _ in self.events()], [self.globex])
        self.assertIn("can talk past", self.events()[0][1].lower())

    def test_bad_answers_are_refused(self):
        for answer, why in (({"id": "rust", "answer": "huge"}, "yes or no"), ({"id": "rust", "answer": ["partial"]}, "yes or no"),
                            ({"id": "rust", "answer": "partial", "note": "x" * 301}, "300"),
                            ({"id": "rust", "answer": "partial", "note": "a\nb"}, "line break"),
                            ({"id": "rust", "answer": "partial", "text": FACT}, "Choose the section")):
            with self.subTest(answer=answer), self.assertRaisesRegex(ValueError, why):
                self.draft(answer)

    def test_the_drafting_rules_name_each_size(self):
        text = (Path(gaps.__file__).with_name("tailor.md")).read_text(encoding="utf-8")
        for size in (*gaps.SIZES, gaps.NOT_A_GAP):
            with self.subTest(size=size["label"]):
                self.assertIn(f"*{size['label']}*", text)

    def test_the_hub_counts_what_waits_in_triage(self):
        def section():
            return next(s for s in profile.view()["steps"] if s["id"] == "gaps")
        self.assertEqual(section()["summary"], "2 in triage, from 4 applications")
        self.save({"id": "rust", "answer": "partial"}, {"id": "team-size", "answer": "dismissed"})
        self.assertEqual(section()["summary"], "Nothing in triage: 1 partial gap, 1 N/A")
        self.assertEqual(section()["status"], "set")

    def test_the_draft_says_what_the_form_would(self):
        self.assertEqual(steps.draft("gaps", {"answers": []}, profile.versions())["count"], 0)
