"""What a run is told when its draft is blocked (#874): every finding that still stands, and nothing about a file Claude
may not change."""
import ast
import re
import subprocess
import unittest
import unittest.mock as mock
from pathlib import Path

from support import CFG, CONFIDENTIAL, LETTER, RESUME

from pyrite import checks, claude_code, daily, findings, generic, refresh, store, titles
from test_build_set import Built

# What only you can act on: your record, your settings, and the dashboard's buttons.
YOURS = re.compile(r"approved-terms|add (?:it|them) (?:to|there)|search\.toml|with Edit|Draft again|Check again|fact bank; if not|your fact bank (?:that says|has to)|"
                   r"[Yy]ou held it, (?:it can stay|your)")
# Faults of the workspace or of the built documents, which stop a check rather than ask for a rewrite, and words said on the page.
NOT_OF_A_DRAFT = re.compile(r"heading_source|approved_sources|isn't one of the|so nothing checks it now|The draft is right|offered at once|"
                            r"so the line can't be said|^search\.toml \[guard\]$|from before Pyrite noted|under a heading for them, such as|^ with Edit|^, such as")
CLAIM = "\n- Certified the drive firmware to ISO 26262.\n"


def sentences():
    """Every message the fact check can write that asks for something of yours, with X for what each fills in."""
    for module in (checks, titles):
        yield from sentences_in(ast.parse(Path(module.__file__).read_text(encoding="utf-8")))


def sentences_in(tree):
    docs = {id(node.body[0].value) for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body and isinstance(node.body[0], ast.Expr)}
    inside = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in ast.walk(node) if part is not node}
    for node in ast.walk(tree):
        if id(node) in docs or id(node) in inside:
            continue
        if isinstance(node, ast.JoinedStr):
            text = "".join(str(part.value) if isinstance(part, ast.Constant) else checks.ELSEWHERE
                           if isinstance(part, ast.FormattedValue) and getattr(part.value, "id", "") == "ELSEWHERE" else "X" for part in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if YOURS.search(text) and " " in text and not NOT_OF_A_DRAFT.search(text):
            yield text


class ForClaude(unittest.TestCase):
    def test_each_wording(self):
        for finding, said in (
            ("Resume names terms not in your approved sources: ISO. Remove them, or add them to profile/approved-terms.txt if they're true.",
             "Resume names terms not in your approved sources: ISO. Remove them."),
            ("Cover letter signs off as 'A', but your name is B. If that's your name from before you changed it, sign it with your name as it "
             f"is now{checks.ELSEWHERE}.",
             "Cover letter signs off as 'A', but your name is B. If that's your name from before you changed it, sign it with your name as it is now."),
            ("Resume gives 40 in 'Led 40. If so, fine', but your sources give 40 only for something else: 'x'. If 40 is true of people, add it "
             "to your fact bank; if not, change the line.",
             "Resume gives 40 in 'Led 40. If so, fine', but your sources give 40 only for something else: 'x'. Change the line."),
            (checks._unsure_message("Cover letter", "VP of Labs", "I met the VP of Labs."),
             "Cover letter names a title your record doesn't hold, 'VP of Labs', in 'I met the VP of Labs.', without saying whose it is. If "
             "it's someone else's, it can stay as it is. If it reads as yours and you didn't hold it, say whose it is, as in reported to the "
             "VP of Labs, or use a title your record holds."),
            ("Use a title from your role headings. If you held it, your fact bank has to say so, as in Served as Sr. Lead.",
             "Use a title from your role headings."),
            ("Use one it holds, or add it to headline_titles under [guard] in profile/search.toml.", "Use one it holds."),
            ("Resume uses an em dash", "Resume uses an em dash"),
            ("Built add it to your fact bank; if not, x", "Built add it to your fact bank; if not, x"),  # A draft's own words, not advice.
        ):
            with self.subTest(finding):
                self.assertEqual(findings.for_claude(finding), said)

    def test_no_message_the_assay_writes_asks_claude_for_what_is_yours(self):
        found = list(sentences())
        self.assertGreater(len(found), 6, found)
        for text in found:
            with self.subTest(text):
                self.assertIsNone(YOURS.search(findings.for_claude(text)), findings.for_claude(text))

    def test_a_licence_without_its_dates_passes_as_claude_is_told(self):
        facts = (store.ROOT / checks.FACTS_FILE).read_text(encoding="utf-8")
        banked = facts.replace("- **Certifications:** Certified ScrumMaster",
                               "- **Certifications:** Certified ScrumMaster; Registered Nurse (NMC), 2012 – present")
        self.assertNotEqual(banked, facts)
        master = (store.ROOT / CFG["guard"]["heading_source"]).read_text(encoding="utf-8")
        for heading in ("## Certifications", "## Experience extras"):
            with self.subTest(heading):
                def errors(line, heading=heading):
                    draft = RESUME.replace("## Education", f"{heading}\n{line}\n\n## Education")
                    return checks.check_resume_structure(draft, CFG, master, facts=banked)[0]
                blocked, = errors("- Registered Nurse (NMC), 2012 – present")
                told = findings.for_claude(blocked)
                self.assertTrue(told.endswith("Give the licence without its dates, or leave it out."), told)
                self.assertNotIn("add it there", told)
                self.assertEqual(errors("- Registered Nurse (NMC)"), [])


class WhatEachRunIsTold(Built):
    """The prompt of the try after a block, in every run that has one."""

    def told(self, prompt):
        self.assertIn("names terms not in your approved sources", prompt)
        self.assertIn("ISO", prompt)
        self.assertNotIn("add them to profile/approved-terms.txt", prompt)

    def test_the_daily_run(self):
        self.writes_drafts(self.draft + CLAIM, self.draft)
        self.assertTrue(self.tailor())
        self.told(self.asked.call_args_list[1].kwargs["input"])
        # What you read of it hasn't changed.
        blocked = next(detail for kind, detail in self.said() if kind == "needs_fix")
        self.assertIn("or add them to profile/approved-terms.txt if they're true", blocked)

    def test_a_rewrite(self):
        self.pass_it()
        self.claude(self.draft + CLAIM, self.draft + "\n- Fixed.\n")
        self.assertTrue(self.refresh())
        self.told(self.prompts[1])

    def test_a_rewrite_that_never_passes_tells_you_all_of_it(self):
        self.pass_it()
        self.claude(*[self.draft + CLAIM] * 3)
        self.assertFalse(self.refresh())
        self.assertIn("or add them to profile/approved-terms.txt if they're true", self.state()["detail"])

    def test_a_generic_resume(self):
        texts, prompts = iter((self.draft + CLAIM, self.draft)), []

        def claude(cmd, input=None, **kw):
            prompts.append(input)
            (next((self.root / generic.FOLDER).iterdir()) / "resume.md").write_text(next(texts), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="Done.", stderr="")
        with mock.patch.object(claude_code, "run_process", side_effect=claude):
            self.assertTrue(generic.write(self.conn, CFG, None, "claude", daily.time.monotonic() + 3600)["ok"])
        self.told(prompts[1])

    def test_a_pass_to_clear_warnings(self):
        self.assertEqual(findings.requests(["Cover letter names terms not in your approved sources: ISO, or add them to "
                                            "profile/approved-terms.txt if they're true"]),
                         "- Cover letter names terms not in your approved sources: ISO")


class DraftAgain(Built):
    """Three tries, each told what's wrong with the last draft checked, whatever became of the answer between."""

    def answers(self, *answers):
        self.claude(*(subprocess.CompletedProcess([], 0, stdout="".join(
            f'<document name="{name}">\n{text}</document>\n' for name, text in found.items()) + "Done.", stderr="") for found in answers))
        return self.refresh(refresh.AGAIN_KIND)

    def test_the_last_try_is_told_of_the_block_and_the_missing_document(self):
        self.pass_it()
        whole = {"resume.md": self.draft, "cover-letter.md": LETTER, "notes.md": "New notes.\n"}
        for lacking in ("resume.md", "cover-letter.md"):
            with self.subTest(lacking):
                self.assertTrue(self.answers({**whole, "resume.md": self.draft + CLAIM},
                                             {name: text for name, text in whole.items() if name != lacking}, whole))
                self.assertEqual(len(self.prompts), 3)
                last = self.prompts[2]
                self.assertIn("ISO", last.partition("The fact checker blocked your last draft")[2])
                self.assertIn("Your answer had not all of", last)
                self.assertIn(CLAIM.strip(), last)  # With the draft it's of.
                self.assertReady(self.draft)

    def test_a_missing_document_alone_isnt_called_a_block_and_the_old_draft_stays_out_of_it(self):
        self.pass_it()
        self.assertFalse(self.answers(*[{"resume.md": self.draft}] * 3))
        self.assertIn("Your answer had not all of", self.prompts[2])
        self.assertNotIn("The fact checker blocked", self.prompts[2])
        self.assertNotIn(f"### `{self.rel}/resume.md`", self.prompts[2])  # It's what missed, so it's never given.

    def test_a_missing_notes_file_keeps_the_draft_and_the_earlier_notes(self):
        self.pass_it()
        resume = self.draft + "\n- Kept a clean lab.\n"
        self.assertTrue(self.answers({"resume.md": resume, "cover-letter.md": LETTER}))
        self.assertEqual(len(self.prompts), 1)
        self.assertReady(resume)
        self.assertEqual((self.folder / "notes.md").read_text(encoding="utf-8"), "old notes")

    def test_a_missing_notes_file_doesnt_let_a_blocked_draft_through(self):
        self.pass_it()
        bad = {"resume.md": self.draft + f"\n- Built {CONFIDENTIAL} tooling.\n", "cover-letter.md": LETTER}
        self.assertFalse(self.answers(bad, bad, bad))
        self.assertReady(self.draft)


if __name__ == "__main__":
    unittest.main()
