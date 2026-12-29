"""Generic resumes (epic #489): one written for no posting, as when a recruiter asks for a resume without a req, with
an optional lean towards a strength the candidate's own record holds. It passes the same assay a tailored draft does,
and Pyrite only writes and checks it: what's done with it is the candidate's call."""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.error
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, CONFIDENTIAL, RESUME, WORKSPACE, ClaudeRun

from assay import seal
from pyrite import allowed, claude_code, cli, daily, gaps, generic, profile, server, store, tasks, words
from test_draft_marks import Browser

FACTS = """# Fact bank

## Contact
Madison, WI · alex@example.com

## Timeline
- **Northbridge Robotics, Jun 2017 – Oct 2026**
  - Principal Firmware Engineer, Madison, WI, Jan 2023 – Oct 2026

## Robotics and firmware
- Motor-control firmware in C++ for 1,400 robots {#motor-fleet}
<!-- - A commented-out line that isn't a fact -->

## Leadership
- Managed a team of 7 engineers
  - Hired 4 of them

## Empty section

## Confirmed lines
- Firmware lead on the robot

## Do not use
- Bluebird

## Unsupported, so don't claim without new evidence
- ISO 26262
"""
RUN_NOTES = """# Run notes

- **Model documents:** none
- **Emphasis by track:**
  - *AI systems:* the coding-agent workflow leads.
  - *Engineering leadership:* team management, hiring and launches lead.
- **Wording:** keep it plain.
"""


class Workspace(unittest.TestCase):
    """A copy of the example's profile, with the fact bank and run notes above unless a test says otherwise."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(store.EXAMPLE_ROOT / "profile", self.root / "profile")
        (self.root / "profile" / "facts.md").write_text(FACTS, encoding="utf-8")
        (self.root / "profile" / "run-notes.md").write_text(RUN_NOTES, encoding="utf-8")
        patcher = mock.patch.object(store, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)


class Leanings485(Workspace):
    """What a generic resume can lean towards comes from the candidate's own record, never free text."""

    def test_each_section_of_facts_is_a_choice_with_its_facts(self):
        found = {lean["label"]: lean for lean in generic.leanings() if lean["source"] == "facts"}
        self.assertEqual(list(found), ["Robotics and firmware", "Leadership"])
        self.assertEqual(found["Robotics and firmware"]["lines"], ["Motor-control firmware in C++ for 1,400 robots"])
        # A sub-bullet is part of its fact, and the id is left for the citation, not the label.
        self.assertEqual(found["Leadership"]["lines"], ["Managed a team of 7 engineers", "Hired 4 of them"])

    def test_sections_that_approve_nothing_or_hold_nothing_are_never_offered(self):
        labels = [lean["label"] for lean in generic.leanings()]
        for never in ("Contact", "Timeline", "Empty section", "Confirmed lines", "Do not use",
                      "Unsupported, so don't claim without new evidence"):
            self.assertNotIn(never, labels)
        self.assertNotIn("Bluebird", json.dumps(generic.leanings()))
        self.assertNotIn("commented-out", json.dumps(generic.leanings()))

    def test_each_track_under_emphasis_by_track_is_a_choice_with_its_guidance(self):
        found = {lean["label"]: lean for lean in generic.leanings() if lean["source"] == "run-notes"}
        self.assertEqual(found["AI systems"]["lines"], ["the coding-agent workflow leads."])
        self.assertEqual(list(found), ["AI systems", "Engineering leadership"])

    def test_keys_are_unique_and_stable_across_reads(self):
        keys = [lean["key"] for lean in generic.leanings()]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(keys, [lean["key"] for lean in generic.leanings()])
        self.assertIn("facts:leadership", keys)
        self.assertIn("track:engineering-leadership", keys)

    def test_two_sections_that_slug_the_same_still_get_their_own_keys(self):
        (self.root / "profile" / "facts.md").write_text("# Fact bank\n\n## C++\n- One\n\n## C\n- Two\n", encoding="utf-8")
        keys = [lean["key"] for lean in generic.leanings()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_a_deeper_heading_that_approves_nothing_keeps_its_items_out_of_the_lean(self):
        (self.root / "profile" / "facts.md").write_text(
            "# Fact bank\n\n## Leadership\n- Managed 7\n\n### Do not use\n- Bluebird\n\n#### Unsupported\n- ISO 26262\n"
            "\n### Hiring\n- Hired 4\n", encoding="utf-8")
        self.assertEqual(generic.leanings()[0]["lines"], ["Managed 7", "Hired 4"])

    def test_a_heading_with_no_letters_or_a_very_long_one_still_makes_a_tidy_key_and_folder(self):
        long = "x" * 300
        (self.root / "profile" / "facts.md").write_text(f"# Fact bank\n\n## ★★★\n- One\n\n## {long}\n- Two\n", encoding="utf-8")
        stars, longest = [lean for lean in generic.leanings() if lean["source"] == "facts"]
        self.assertEqual(stars["key"], "facts:section")
        self.assertLessEqual(len(longest["key"]), len("facts:") + generic.SLUG_CHARS)
        rel = generic.new_folder(stars["key"])
        self.assertFalse(rel.endswith("-"))
        self.assertLess(len(generic.new_folder(longest["key"])), 80)

    def test_a_lean_is_looked_up_by_key_and_an_unknown_one_is_refused(self):
        self.assertEqual(generic.leaning("facts:leadership")["label"], "Leadership")
        self.assertIsNone(generic.leaning(""))
        self.assertIsNone(generic.leaning(None))
        for bad in ("facts:nope", "Leadership", "lead with my patents", 7):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, "lean"):
                generic.leaning(bad)

    def test_no_fact_bank_or_run_notes_means_no_choices_rather_than_an_error(self):
        (self.root / "profile" / "facts.md").unlink()
        (self.root / "profile" / "run-notes.md").unlink()
        self.assertEqual(generic.leanings(), [])


class Folders486(Workspace):
    def test_each_one_gets_its_own_dated_folder_under_applications_generic_with_a_record(self):
        first = generic.new_folder("facts:leadership")
        second = generic.new_folder("facts:leadership")
        plain = generic.new_folder("")
        today = date.today().isoformat()
        self.assertEqual(first, f"applications/generic/{today}-leadership")
        self.assertEqual(second, f"applications/generic/{today}-leadership-2")
        self.assertEqual(plain, f"applications/generic/{today}-general")
        record = json.loads((self.root / first / "generic.json").read_text(encoding="utf-8"))
        self.assertEqual((record["lean"], record["label"]), ("facts:leadership", "Leadership"))
        self.assertIsNone(json.loads((self.root / plain / "generic.json").read_text(encoding="utf-8"))["lean"])

    def test_an_unknown_lean_makes_no_folder(self):
        with self.assertRaises(ValueError):
            generic.new_folder("facts:nope")
        self.assertFalse((self.root / "applications" / "generic").exists())

    def test_a_generic_resumes_notes_never_count_as_gaps_from_a_posting(self):
        rel = generic.new_folder("")
        (self.root / rel / "notes.md").write_text("## Gaps to prepare for\n\n1. **Hands-on C++.** Record silent.\n", encoding="utf-8")
        found, folders = gaps.read_all(self.root)
        self.assertEqual((found, folders), ([], {}))


class Prompt486(Workspace):
    def test_the_prompt_carries_the_rules_the_lean_and_the_files_but_no_posting(self):
        rel = generic.new_folder("facts:leadership")
        text = generic.prompt(rel, generic.leaning("facts:leadership"))
        self.assertIn("Only claim what's in `profile/facts.md`", text)
        self.assertIn("Lean towards: Leadership", text)
        self.assertIn("Managed a team of 7 engineers", text.split("Lean towards: Leadership")[1])
        self.assertIn("### `profile/facts.md`", text)
        self.assertNotIn("<untrusted_posting", text)
        self.assertNotIn("posting.md", text)
        for unfilled in ("{folder}", "{files}", "{lean}"):
            self.assertNotIn(unfilled, text)
        self.assertIn(f"`{rel}/resume.md`", text)
        self.assertNotIn("cover-letter.md`", text.split("## The files")[0])

    def test_with_no_lean_the_prompt_asks_for_a_balanced_resume(self):
        rel = generic.new_folder("")
        text = generic.prompt(rel, None)
        self.assertIn("No lean", text)
        self.assertNotIn("Lean towards:", text)

    def test_feedback_from_the_assay_goes_back_quoted(self):
        rel = generic.new_folder("")
        text = generic.prompt(rel, None, feedback="- Blocked term: Bluebird")
        self.assertIn("The fact checker blocked your last draft", text)
        self.assertIn("Blocked term: Bluebird", text)


class Writing486(ClaudeRun):
    """The run: Claude writes, the assay decides, the code builds. Claude never gets a shell and can change only the
    generic resume's own drafts."""

    def setUp(self):
        super().setUp()
        self.asked = []
        for name in ("ROOT",):
            patcher = mock.patch.object(generic.store, name, self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        # The run's builder is pipeline._build, stood in for by ClaudeRun.

    def claude_writes(self, *drafts, meanwhile=lambda n: None):
        drafts_left = iter(drafts)

        def fake(cmd, input=None, **kw):
            self.asked.append((cmd, input))
            allowed = cmd[cmd.index("--allowedTools") + 1]
            resume = allowed.split("Edit(./")[1].split(")")[0]
            (self.root / resume).write_text(next(drafts_left), encoding="utf-8")
            (self.root / resume).with_name("notes.md").write_text("Pitched as a firmware lead.\n", encoding="utf-8")
            happened = meanwhile(len(self.asked))
            return happened or subprocess.CompletedProcess(cmd, 0, stdout="Led with the leadership facts.", stderr="")
        patcher = mock.patch.object(claude_code, "run_process", side_effect=fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, lean="track:engineering-leadership"):
        return generic.write(self.conn, CFG, lean, "claude", deadline=generic.time.monotonic() + 3600)

    def test_a_draft_the_assay_passes_is_built_as_a_plain_resume_and_recorded(self):
        self.claude_writes(self.draft)
        done = self.write()
        self.assertTrue(done["ok"], done)
        folder = self.root / done["folder"]
        self.assertTrue(done["folder"].startswith("applications/generic/"))
        record = json.loads((folder / "generic.json").read_text(encoding="utf-8"))
        self.assertTrue(record["check"]["ok"])
        self.assertEqual(record["check"]["checked"]["resume.md"], seal.digest((folder / "resume.md").read_bytes()))
        # Named for the candidate alone: a file a recruiter forwards says nothing about which lean it took.
        source, name = self.build.call_args.args[:2]
        self.assertEqual((source, name), (folder / "resume.md", "Alex_Rivera_Resume"))
        self.assertIsNone(self.build.call_args.args[4] if len(self.build.call_args.args) > 4 else None)
        kinds = [row["kind"] for row in self.conn.execute("SELECT kind FROM claude_runs")]
        self.assertEqual(kinds, ["generic"])

    def test_claude_can_change_only_this_resumes_drafts_and_read_only_its_own_folder(self):
        other = self.root / "applications" / "generic" / "2026-01-01-general"
        other.mkdir(parents=True)
        (other / "notes.md").write_text("an earlier one", encoding="utf-8")
        seen = {}

        def look(_):
            settings = self.asked[-1][0][self.asked[-1][0].index("--settings") + 1]
            seen["deny"] = json.loads(Path(settings).read_text(encoding="utf-8"))["permissions"]["deny"]
        self.claude_writes(self.draft, meanwhile=look)
        done = self.write()
        cmd, _ = self.asked[0]
        given = lambda flag: cmd[cmd.index(flag) + 1]
        rel = done["folder"]
        self.assertEqual(given("--allowedTools"), f"Edit(./{rel}/resume.md),Edit(./{rel}/notes.md)")
        self.assertEqual(given("--tools"), "Read,Write,Edit")
        self.assertEqual(given("--permission-mode"), "dontAsk")
        self.assertFalse(any("Bash" in part or "Web" in part for part in cmd))
        for private in ("Read(./data/**)", "Edit(./profile/**)", "Write(./profile/**)"):
            self.assertIn(private, given("--disallowedTools").split(","))
        self.assertIn("Read(./applications/generic/2026-01-01-general/**)", seen["deny"])
        self.assertIn("Read(./applications/acme/**)", seen["deny"])
        self.assertNotIn(f"Read(./{rel}/**)", seen["deny"])
        self.assertNotIn("Read(./applications/generic/**)", seen["deny"])

    def test_a_blocked_draft_goes_back_with_the_assays_errors_and_stops_after_three_tries(self):
        bad = self.draft.replace("## Summary", f"## Summary\n\nBuilt the {CONFIDENTIAL} platform.", 1)
        self.claude_writes(bad, bad, bad)
        done = self.write()
        self.assertFalse(done["ok"])
        self.assertEqual(len(self.asked), 3)
        self.assertIn("The fact checker blocked your last draft", self.asked[1][1])
        self.build.assert_not_called()
        record = json.loads((self.root / done["folder"] / "generic.json").read_text(encoding="utf-8"))
        self.assertFalse(record["check"]["ok"])
        self.assertTrue(record["check"]["errors"])

    def test_a_second_try_that_passes_is_built(self):
        bad = self.draft.replace("## Summary", f"## Summary\n\nBuilt the {CONFIDENTIAL} platform.", 1)
        self.claude_writes(bad, self.draft)
        self.assertTrue(self.write()["ok"])
        self.assertEqual(len(self.asked), 2)

    def test_a_change_under_profile_while_claude_writes_stops_the_run_and_puts_the_drafts_back(self):
        def edit_facts(_):
            with (self.root / "profile" / "facts.md").open("a", encoding="utf-8") as facts:
                facts.write("\n## New\n- Led 40 people\n")
        self.claude_writes(self.draft, meanwhile=edit_facts)
        with self.assertRaises(daily.ProfileChanged) as caught:
            self.write()
        self.assertEqual(caught.exception.problem["files"], ["profile/facts.md"])
        self.assertIsNone(caught.exception.problem["job_id"])
        # Nothing was kept, so nothing is left to list.
        self.assertEqual(list((self.root / "applications" / "generic").iterdir()), [])
        self.build.assert_not_called()

    def test_a_run_claude_fails_before_any_draft_leaves_no_folder(self):
        def fails(cmd, input=None, **kw):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Something broke")
        with mock.patch.object(claude_code, "run_process", side_effect=fails), self.assertRaises(claude_code.ClaudeFailed):
            self.write()
        self.assertEqual(list((self.root / "applications" / "generic").iterdir()), [])

    def test_documents_from_a_draft_that_failed_after_building_dont_block_the_next(self):
        bad = self.draft.replace("## Summary", f"## Summary\n\nBuilt the {CONFIDENTIAL} platform.", 1)
        made = []

        def build(source, name, *rest, **kw):
            pdf = source.with_name(f"{name}.pdf")
            made.append(pdf)
            pdf.write_bytes(b"%PDF")
            return ""
        self.build.side_effect = build
        pages = iter([3, 1])  # The first build runs long, the second fits.
        with mock.patch.object(generic.checks, "_pages", side_effect=lambda pdf: next(pages)):
            self.claude_writes(self.draft, self.draft, bad)
            done = self.write()
        self.assertTrue(done["ok"], done)
        self.assertEqual(len(self.asked), 2)
        self.assertTrue((self.root / done["folder"] / "superseded" / "Alex_Rivera_Resume.pdf").exists())

    def test_an_unknown_lean_is_refused_before_claude_is_asked(self):
        self.claude_writes(self.draft)
        with self.assertRaisesRegex(ValueError, "lean"):
            self.write("facts:made-up")
        self.assertEqual(self.asked, [])

    def test_the_summary_for_the_dashboard_names_the_lean_the_verdict_and_the_folder(self):
        self.claude_writes(self.draft)
        with mock.patch.object(generic, "find_claude", return_value="claude"):
            said = generic.run(self.conn, CFG, lean="track:engineering-leadership")
        self.assertIn("Engineering leadership", said)
        self.assertIn("passed the assay", said)
        self.assertIn("applications/generic/", said)

    def test_a_blocked_one_says_so_in_its_summary_without_failing_the_run(self):
        bad = self.draft.replace("## Summary", f"## Summary\n\nBuilt the {CONFIDENTIAL} platform.", 1)
        self.claude_writes(bad, bad, bad)
        with mock.patch.object(generic, "find_claude", return_value="claude"):
            said = generic.run(self.conn, CFG, lean="")
        self.assertIn("blocked", said)
        folder = said.rpartition("Its draft is in ")[2].rstrip(".")
        self.assertTrue((self.root / folder / "resume.md").exists(), said)

    def test_one_that_kept_no_draft_names_no_folder(self):
        # Claude answered without writing resume.md, so the empty folder goes (#499).
        nothing = subprocess.CompletedProcess(["claude"], 0, stdout="Done.", stderr="")
        with mock.patch.object(claude_code, "run_process", return_value=nothing), mock.patch.object(generic, "find_claude", return_value="claude"):
            said = generic.run(self.conn, CFG, lean="")
        self.assertIn("was blocked by the assay", said)
        self.assertTrue(said.endswith("No draft was kept."), said)
        self.assertNotIn("applications/generic/", said)
        self.assertEqual(list((self.root / "applications" / "generic").iterdir()), [])


class Listing486(Workspace):
    def made(self, lean, ok=True, resume="# Alex\n"):
        rel = generic.new_folder(lean)
        folder = self.root / rel
        (folder / "resume.md").write_text(resume, encoding="utf-8")
        (folder / "Alex_Rivera_Resume.pdf").write_bytes(b"%PDF")
        (folder / "Alex_Rivera_Resume.docx").write_bytes(b"PK")
        checked = {name: seal.digest((folder / name).read_bytes())
                   for name in ("resume.md", "Alex_Rivera_Resume.pdf", "Alex_Rivera_Resume.docx")}
        generic.record_check(rel, {"ok": ok, "errors": [] if ok else ["Blocked."], "warnings": [], "checked": checked})
        return rel

    def test_each_one_made_is_listed_newest_first_with_its_lean_verdict_and_documents(self):
        older = self.made("facts:leadership")
        newer = self.made("", ok=False)
        found = generic.listing()
        self.assertEqual([item["folder"] for item in found], [newer, older])
        self.assertEqual(found[1]["label"], "Leadership")
        self.assertEqual(found[1]["verdict"], "passed")
        self.assertEqual(found[0]["verdict"], "blocked")
        self.assertEqual(found[0]["errors"], ["Blocked."])
        self.assertEqual(sorted(found[1]["documents"]), [f"{older}/Alex_Rivera_Resume.docx", f"{older}/Alex_Rivera_Resume.pdf"])

    def test_one_changed_since_its_check_says_so_rather_than_passed(self):
        rel = self.made("")
        (self.root / rel / "resume.md").write_text("# Alex\n\nSomething added by hand.\n", encoding="utf-8")
        self.assertEqual(generic.listing()[0]["verdict"], "changed")

    def test_a_change_to_the_fact_bank_since_the_pass_says_changed(self):
        rel = generic.new_folder("")
        folder = self.root / rel
        (folder / "resume.md").write_bytes(b"# Alex\n")  # Bytes, so Windows writes the very bytes hashed below.
        cfg = store.read_config(self.root / "profile" / "search.toml")
        patcher = mock.patch.object(support.checks, "ROOT", self.root)  # Where the assay reads its sources.
        patcher.start()
        self.addCleanup(patcher.stop)
        sources = support.checks.source_fingerprints(cfg)
        generic.record_check(rel, {"ok": True, "errors": [], "warnings": [], "checked_sources": sources,
                                   "checked": {"resume.md": seal.digest(b"# Alex\n")}})
        self.assertEqual(generic.listing(cfg)[0]["verdict"], "passed")
        with (self.root / "profile" / "facts.md").open("a", encoding="utf-8") as facts:
            facts.write("\n## More\n- Led 40 people\n")
        item = generic.listing(cfg)[0]
        self.assertEqual(item["verdict"], "changed")
        self.assertIn("facts.md", item["why"])

    def test_the_paste_box_copy_built_with_a_pass_is_covered_too(self):
        rel = self.made("")
        (self.root / rel / "Alex_Rivera_Resume.txt").write_text("built later by hand", encoding="utf-8")
        self.assertEqual(generic.listing()[0]["verdict"], "changed")

    def test_a_document_built_after_the_check_isnt_vouched_for(self):
        rel = self.made("")
        (self.root / rel / "Alex_Rivera_Resume_old.pdf").write_bytes(b"%PDF-later")
        self.assertEqual(generic.listing()[0]["verdict"], "changed")

    def test_a_record_that_cant_be_read_is_listed_as_unchecked(self):
        rel = self.made("")
        (self.root / rel / "generic.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(generic.listing()[0]["verdict"], "unchecked")

    def test_none_made_is_an_empty_list(self):
        self.assertEqual(generic.listing(), [])


class WorthALook(Browser):
    """What the assay warned of in one that passed is listed under it, as a job's panel lists a draft's."""

    THERE = "- Principal firmware engineer currently leading firmware at Northbridge Robotics."
    SAID = "Resume says you still work at Northbridge Robotics"

    def made(self, name: str, resume: str) -> str:
        folder = WORKSPACE / generic.FOLDER / f"2026-01-02-{name}-{id(self)}"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "resume.md").write_text(resume, encoding="utf-8")
        (folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        (folder / generic.RECORD).write_text(json.dumps({"lean": None, "label": None, "created": "2026-01-02"}), encoding="utf-8")
        rel = folder.relative_to(WORKSPACE).as_posix()
        self.assertTrue(generic.finish(CFG, rel)["ok"])
        return rel

    def listed(self) -> dict[str, list[str]]:
        return {item["folder"]: item["warnings"] for item in generic.listing(CFG)}

    def test_the_page_and_the_command_list_a_passed_ones_warnings_and_say_nothing_for_none(self):
        self.job("Contoso", RESUME)
        at = "- Built an internal coding-agent workflow"
        warned = self.made("warned", RESUME.replace(at, f"{self.THERE}\n{at}", 1))
        plain = self.made("plain", RESUME)
        found = self.listed()
        self.assertEqual(([said.split(" in '")[0] for said in found[warned]], found[plain]), ([self.SAID], []))
        command = words.generic({"leanings": [], "made": generic.listing(CFG)})
        self.assertEqual(command.count(f"Worth a look: {self.SAID}"), command.count("Worth a look"))
        self.assertIn(f"Worth a look: {self.SAID}", command)

        def look(page, _dialogs):
            page.evaluate("location.hash = '#profile/generic'")
            drawn = {}
            for rel in (warned, plain):
                row = page.locator(f".generic-made > li[data-folder='{rel}']")
                row.wait_for()
                drawn[rel] = (row.locator(".callout li").all_inner_texts(), row.locator(".callout strong").all_inner_texts())
            return drawn, page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for width in (1400, 390):
            with self.subTest(width=width):
                drawn, fits = self.page(look, "", width, 900)
                for rel in (warned, plain):
                    self.assertEqual(drawn[rel], (found[rel], ["Worth a look"] if found[rel] else []))
                self.assertTrue(fits)

    def test_one_you_allowed_in_every_draft_isnt_listed(self):
        rel = self.made("allowed", RESUME.replace("- Built an internal coding-agent workflow", f"{self.THERE}\n- Built an internal coding-agent workflow", 1))
        finding = next(said for said in self.listed()[rel] if said.startswith(self.SAID))
        row = {"finding": finding, "reason": "Mine", "at": "2026-01-02T00:00:00+00:00", "job": 1, "everywhere": True}
        with mock.patch.object(allowed, "rows", return_value=[row]):
            self.assertNotIn(finding, self.listed()[rel])


class Runs486(support.Base):
    """A generic resume is its own kind of run, which takes turns with the other runs that write."""

    def test_its_a_writer_that_waits_for_the_claude_run(self):
        self.assertIn(tasks.GENERIC, tasks.WRITERS)
        ts = store.now()
        self.conn.execute("INSERT INTO tasks (kind, started_at, updated_at, pid, pid_started) VALUES ('claude', ?, ?, ?, ?)",
                          (ts, ts, str(support.os.getpid()), tasks.launch.process_started(support.os.getpid())))
        self.conn.commit()
        self.assertIn("Claude run", tasks.refusal(self.conn, tasks.GENERIC))

    def test_the_lean_is_kept_with_the_run_and_given_to_the_worker(self):
        task_id = tasks.begin(self.conn, tasks.GENERIC, args="facts:leadership")
        with mock.patch.object(generic, "run", return_value="Done.") as ran:
            self.assertTrue(tasks.run(self.conn, CFG, task_id))
        self.assertEqual(ran.call_args.kwargs["lean"], "facts:leadership")
        self.assertEqual(tasks.result(self.conn, task_id), "Done.")

    def test_starting_one_refuses_an_unknown_lean_before_anything_runs(self):
        with mock.patch.object(claude_code, "spawn_worker") as spawned, self.assertRaisesRegex(ValueError, "lean"):
            tasks.start(self.conn, tasks.GENERIC, args="facts:made-up")
        spawned.assert_not_called()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

    def test_starting_again_after_a_profile_change_keeps_the_lean(self):
        task_id = tasks.begin(self.conn, tasks.GENERIC, args="facts:leadership")
        self.assertEqual(tasks.args_of(self.conn, task_id), "facts:leadership")

    def test_the_demo_writes_none(self):
        with mock.patch.object(tasks, "IS_EXAMPLE", True):
            self.assertIn("demo", tasks.not_ready(tasks.GENERIC))

    def test_claude_usage_names_it(self):
        self.assertEqual(claude_code.KIND_LABELS["generic"], "Generic resumes")


class CommandLine486(Workspace):
    def command(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "ROOT", self.root):
            cli.main(list(argv))
        return out.getvalue()

    def test_list_names_each_lean_by_key(self):
        said = self.command("generic", "--list")
        self.assertIn("facts:leadership", said)
        self.assertIn("Leadership", said)
        self.assertIn("track:ai-systems", said)

    def test_list_as_json(self):
        said = json.loads(self.command("generic", "--list", "--json"))
        self.assertIn("facts:leadership", [lean["key"] for lean in said["leanings"]])
        self.assertEqual(said["made"], [])

    def test_an_unknown_lean_stops_with_the_keys_to_use(self):
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
            self.command("generic", "--lean", "facts:made-up")
        self.assertIn("pyrite generic --list", str(stopped.exception.code))

    def test_a_lean_is_run_as_a_generic_task(self):
        with mock.patch.object(cli, "_run_task") as ran, mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=True):
            self.command("generic", "--lean", "facts:leadership")
        ran.assert_called_once_with("generic", args="facts:leadership")

    def test_claude_not_signed_in_stops_it_before_anything_is_made(self):
        with mock.patch.object(cli, "_run_task") as ran, mock.patch.object(claude_code, "find_claude", return_value="claude"), \
                mock.patch.object(claude_code, "signed_in", return_value=False), self.assertRaises(SystemExit):
            self.command("generic")
        ran.assert_not_called()
        self.assertFalse((self.root / "applications").exists())

    def test_finish_checks_a_hand_edited_one_again_and_records_the_verdict(self):
        rel = generic.new_folder("")
        shutil.copy(store.EXAMPLE_ROOT / CFG["guard"]["heading_source"], self.root / rel / "resume.md")
        with mock.patch.object(generic.pipeline, "_build", return_value=""), mock.patch.object(cli, "load_config", return_value=CFG):
            said = json.loads(self.command("generic", "--finish", rel, "--json"))
        self.assertTrue(said["ok"])
        self.assertEqual(generic.listing(CFG)[0]["verdict"], "passed")

    def test_finish_refuses_a_folder_that_isnt_a_generic_resumes(self):
        (self.root / "applications" / "acme").mkdir(parents=True)
        with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
            self.command("generic", "--finish", "applications/acme")
        self.assertEqual(stopped.exception.code, 2)


class Dashboard487(Workspace):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(server, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, path, body=None):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers,
                                         method="POST" if body is not None else "GET")
        try:
            with urllib.request.urlopen(request, timeout=30) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            with err:
                return err.code, json.loads(err.read())

    def test_the_page_gets_the_choices_and_the_ones_made(self):
        status, body = self.call("/api/generic")
        self.assertEqual(status, 200)
        self.assertIn("facts:leadership", [lean["key"] for lean in body["leanings"]])
        self.assertEqual(body["made"], [])
        self.assertIn("run", body)

    def test_starting_one_with_an_unknown_lean_is_refused(self):
        status, body = self.call("/api/run", {"kind": "generic", "lean": "facts:made-up"})
        self.assertEqual(status, 400)
        self.assertIn("lean", body["error"])

    def test_a_lean_must_be_text(self):
        status, body = self.call("/api/run", {"kind": "generic", "lean": ["facts:leadership"]})
        self.assertEqual(status, 400)

    def test_its_a_profile_section_beside_the_master_resume(self):
        ids = [step["id"] for step in profile.STEPS]
        self.assertEqual(ids[ids.index("masters") + 1], "generic")
        self.assertTrue((server.STATIC / "profile" / "generic.js").is_file())


if __name__ == "__main__":
    unittest.main()
