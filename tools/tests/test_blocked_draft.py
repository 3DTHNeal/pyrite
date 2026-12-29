"""A blocked draft says where and how to fix it (customer review round 2): each number and term a block lists, with
the lines it's on (#531), the fix named on the job's main button and on To do (#533), and a draft that passed on a retry
says what the earlier tries were blocked for (#524). Nothing here changes a verdict: it only points."""
import contextlib
import io
import json
import re
import shutil
import threading
import unittest
import unittest.mock as mock
from http.server import ThreadingHTTPServer
from pathlib import Path

import support
from support import CFG, RESUME, WORKSPACE, Base, ClaudeRun

from pyrite import aiusage, checks, cli, drafts, keepdraft, pagestate, pipeline, server, store, words

assert support  # imported first, for the throwaway workspace

TEXT = """# Alex Rivera
## Experience
### Lakeshore Instruments | Aug 2012 – Jun 2017
- Ran the team's Kubernetes deployment for 12 services.
- Led IEC 62304 compliance, cutting audit findings by 70%.
- Cut costs by $1.2 million across 1,200 units, and shipped 3x faster with forty engineers.
- Kept 12 rigs running.
"""


class FlaggedWhere(unittest.TestCase):
    """Phrase family, not phrase: each number and term a finding lists is put on the lines where the check read it as
    flagged, with the check's own view of the draft. A line the check set aside, such as the contact line, a letter's
    date, the company's name, a requisition or a denial, and a word only the same letters as a flagged term, as "go-to"
    is to Go, are never pointed at. A value that can't be placed for certain says so rather than guess."""

    COMPANY, TITLE = "3M", "Principal Kubernetes Engineer"
    POSTING = "Requisition ID: R-4417. We build robots."

    def check(self, resume: str = RESUME, letter: str | None = None) -> tuple[dict, dict[str, str]]:
        drafts_ = {"resume.md": resume, **({"cover-letter.md": letter} if letter is not None else {})}
        sources, heading, _ = checks._sealed_sources(CFG)
        where: dict = {}
        found = checks.check_drafts(drafts_, CFG, sources, heading, self.COMPANY, self.TITLE, self.POSTING,
                                    "manual", "", where_out=where)
        errors = [error for said in found.values() for error in said[0]]
        warnings = [warning for said in found.values() for warning in said[1]]
        return {"errors": errors, "warnings": warnings, "where": where}, drafts_

    def placed(self, result: dict, documents: dict[str, str], key: str = "errors") -> dict[str, dict[str, list[int]]]:
        """{finding's start: {value: [lines]}} for each finding that lists values."""
        out = {}
        for finding, at in zip(result[key], checks.flagged_where(result[key], documents, result["where"]), strict=True):
            if at:
                out[finding[:40]] = {value["value"]: [line["line"] for line in value["lines"]] for value in at["values"]}
        return out

    def lines_of(self, result: dict, documents: dict[str, str], value: str, key: str = "errors") -> list[int]:
        for at in checks.flagged_where(result[key], documents, result["where"]):
            for found in (at or {}).get("values", []):
                if found["value"] == value:
                    return [line["line"] for line in found["lines"]]
        self.fail(f"{value} isn't placed: {result[key]}")

    def test_each_kind_of_listed_finding_is_placed_on_its_line(self):
        rows = RESUME.rstrip("\n").split("\n")
        added = ["- Ran the team's Kubernetes deployment for 12 services.",
                 "- Led IEC 62304 compliance, cutting audit findings by 70%.",
                 "- Cut costs by $1.2 million across 1,200 units, and shipped 3x faster with forty engineers.",
                 "- Kept 12 rigs running."]
        resume = "\n".join([*rows, *added]) + "\n"
        result, documents = self.check(resume)
        at = len(rows) + 1
        for value, lines in [("12", [at, at + 3]), ("62304", [at + 1]), ("70%", [at + 1]), ("1200000", [at + 2]),
                             ("1200", [at + 2]), ("forty", [at + 2]), ("3x", [at + 2]), ("Kubernetes", [at]),
                             ("IEC", [at + 1])]:
            with self.subTest(value=value):
                self.assertEqual(self.lines_of(result, documents, value), lines)

    def test_a_line_the_check_set_aside_is_never_pointed_at(self):
        letter = support.LETTER.replace("November 2, 2026", "November 14, 2026").replace(
            "I would welcome a conversation",
            "Last year I cut bring-up time by 14 days, ran a $3 million budget and shipped 4417 units. I would welcome a conversation")
        letter = letter.replace("at Acme Robotics.", "at 3M, requisition R-4417.")
        result, documents = self.check(RESUME, letter)
        rows = letter.split("\n")
        said = next(i for i, row in enumerate(rows, 1) if "bring-up" in row)
        dated = next(i for i, row in enumerate(rows, 1) if "November 14" in row)
        applying = next(i for i, row in enumerate(rows, 1) if "requisition R-4417" in row)
        # The date line's 14, the company 3M and the requisition's 4417 are set aside by the check.
        self.assertEqual(self.lines_of(result, documents, "14"), [said])
        self.assertEqual(self.lines_of(result, documents, "3000000"), [said])
        self.assertEqual(self.lines_of(result, documents, "4417"), [said])
        for value in ("14", "3000000", "4417"):
            self.assertNotIn(dated, self.lines_of(result, documents, value))
            self.assertNotIn(applying, self.lines_of(result, documents, value))

    def test_the_contact_line_is_never_pointed_at(self):
        rows = RESUME.rstrip("\n").split("\n")
        contact = next(i for i, row in enumerate(rows, 1) if row.startswith("@ "))
        result, documents = self.check("\n".join([*rows, "- Ran 555 tests and 142 rigs."]) + "\n")
        for value in ("555", "142"):
            with self.subTest(value=value):
                self.assertEqual(self.lines_of(result, documents, value), [len(rows) + 1])
                self.assertNotIn(contact, self.lines_of(result, documents, value))

    def test_a_denial_is_judged_on_its_own_and_not_placed_on_other_lines(self):
        rows = RESUME.rstrip("\n").split("\n")
        resume = "\n".join([*rows, "- I have not reproduced 12 field failures in simulation.", "- Led 12 services."]) + "\n"
        result, documents = self.check(resume)
        denial = [error for error in result["errors"] if "in its denial of" in error]
        self.assertTrue(denial, result["errors"])
        # It quotes the denial it's about, so it points at no line, and "- Led 12 services." isn't its 12.
        self.assertEqual(checks.flagged_where(denial, documents, result["where"]), [None])
        # The body's 12 is on its own line only: the denial was set aside from the body.
        self.assertEqual(self.lines_of(result, documents, "12"), [len(rows) + 2])

    def test_a_term_is_placed_as_the_check_reads_it_capitals_and_all(self):
        rows = RESUME.rstrip("\n").split("\n")
        resume = "\n".join([*rows, "- Wrote fleet telemetry services in Go.", "- Became the go-to engineer for CAN bus faults.",
                             "- Go services ran the fleet.", "- Kept the rigs rust-free and wrote some Rust."]) + "\n"
        result, documents = self.check(resume)
        at = len(rows) + 1
        # "go-to" isn't Go, and a Go that opens its line, which the check reads as any first word, isn't the Go it flagged.
        self.assertEqual(self.lines_of(result, documents, "Go"), [at])
        self.assertEqual(self.lines_of(result, documents, "Rust"), [at + 3])

    def test_the_letters_warnings_are_placed_and_the_title_it_names_is_not(self):
        # The job's title, Principal Kubernetes Engineer, is a letter's to name, so its Kubernetes isn't flagged; the
        # Terraform it claims is, and only where it stands.
        letter = support.LETTER.replace("at Acme Robotics.", "at 3M as its Principal Kubernetes Engineer.").replace(
            "I would welcome a conversation", "I have run Terraform plans. I would welcome a conversation")
        result, documents = self.check(RESUME, letter)
        rows = letter.split("\n")
        said = next(i for i, row in enumerate(rows, 1) if "Terraform plans" in row)
        self.assertEqual(self.lines_of(result, documents, "Terraform", "warnings"), [said])

    def test_a_value_that_cant_be_placed_for_certain_says_so(self):
        rows = RESUME.rstrip("\n").split("\n")
        resume = "\n".join([*rows, "- Ran 12 services.", "<!-- a note", "over two lines -->", "- Kept 12 rigs."]) + "\n"
        result, documents = self.check(resume)
        [at] = [at for at in checks.flagged_where(result["errors"], documents, result["where"]) if at]
        self.assertEqual(at["values"], [])
        self.assertEqual(at["unplaced"], ["12"])
        self.assertIn("can't be said for certain", at["why"])

    def test_a_draft_changed_since_the_check_says_so_rather_than_guess(self):
        rows = RESUME.rstrip("\n").split("\n")
        result, documents = self.check("\n".join([*rows, "- Ran 12 services.", "- Kept 12 rigs."]) + "\n")
        documents = {"resume.md": "\n".join([*rows, "- Kept 12 rigs.", "- Ran 12 services, all of them."]) + "\n"}
        [at] = [at for at in checks.flagged_where(result["errors"], documents, result["where"]) if at]
        # Neither line reads as it was checked, so neither is pointed at.
        self.assertEqual(at["values"], [])
        self.assertEqual(at["unplaced"], ["12"])
        self.assertIn("changed since", at["why"])

    def test_a_verdict_from_before_lines_were_noted_says_to_check_again(self):
        found = checks.flagged_where(["Resume has numbers not in the fact bank: 12, 62304",
                                      "Resume makes an unsupported claim: '- Led IEC 62304 compliance.'",
                                      "Resume has numbers in its denial of 'Never 12' that the line it denies under "
                                      "\"Unsupported\" doesn't hold: 12. A denial may use only the numbers of what it denies."],
                                     {"resume.md": RESUME}, None)
        self.assertEqual(found[0]["unplaced"], ["12", "62304"])
        self.assertIn("Check again", found[0]["why"])
        self.assertIsNone(found[1])
        self.assertIsNone(found[2])

    def test_a_finding_that_quotes_its_line_or_lists_nothing_is_left_alone(self):
        result, documents = self.check(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        for error in ["Resume makes an unsupported claim: '- Led IEC 62304 compliance, cutting audit findings by 70%.'",
                      "Resume is missing the Skills section.", "Build failed: soffice exited 1"]:
            with self.subTest(error=error):
                self.assertEqual(checks.flagged_where([error], documents, result["where"]), [None])

    def test_the_letter_is_read_for_the_letters_findings_only(self):
        letter = support.LETTER.replace("I would welcome a conversation", "I ran 12 services. I would welcome a conversation")
        result, documents = self.check(RESUME, letter)
        found = [at for at in checks.flagged_where(result["errors"], documents, result["where"]) if at]
        self.assertEqual([at["file"] for at in found], ["cover-letter.md"])
        # With no letter on disk now, there's nothing to point at.
        self.assertEqual([at for at in checks.flagged_where(result["errors"], {"resume.md": RESUME}, result["where"]) if at
                          and at["values"]], [])

    def test_the_editors_preview_places_listed_findings_the_same_way(self):
        rows = RESUME.rstrip("\n").split("\n")
        resume = "\n".join([*rows, "- Wrote fleet telemetry services in Go.", "- Became the go-to engineer."]) + "\n"
        result, _ = self.check(resume)
        go = next(error for error in result["errors"] if ": Go" in error)
        marks = checks.locate(resume, [go], result["where"])
        self.assertEqual([mark["line"] for mark in marks], [len(rows) + 1])


class PanelAndCommand(ClaudeRun):
    """The job's panel and `pyrite check` both say which line each flagged number and term is on."""
    LINE = "- Ran the team's Kubernetes deployment for 12 services."

    def setUp(self):
        super().setUp()
        lines = self.draft.rstrip("\n").split("\n")
        self.at = len(lines) + 1
        (self.folder / "resume.md").write_text("\n".join([*lines, self.LINE]) + "\n", encoding="utf-8")
        self.report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        self.assertFalse(self.report["ok"])

    def test_the_panel_has_the_lines_for_each_listed_finding(self):
        job = server.job_detail(self.conn, self.job, CFG)
        errors = job["check_result"]["errors"]
        where = job["check_where"]["errors"]
        self.assertEqual(len(where), len(errors))
        found = {value["value"]: value["lines"] for at in where if at for value in at["values"]}
        self.assertEqual(found["12"], [{"line": self.at, "text": self.LINE}], errors)
        self.assertEqual(found["Kubernetes"], [{"line": self.at, "text": self.LINE}], errors)

    def test_check_in_words_says_the_line(self):
        said = words.check(self.report, checks.flagged_where(self.report["errors"], {"resume.md": (self.folder / "resume.md").read_text(encoding="utf-8")},
                                                             self.report["where"]))
        self.assertIn(f"12: resume.md line {self.at}: {self.LINE}", said)
        self.assertIn(f"Kubernetes: resume.md line {self.at}: {self.LINE}", said)

    def test_the_check_command_says_the_line(self):
        out = io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit), mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(["check", str(self.job)])
        self.assertIn(f"12: resume.md line {self.at}", out.getvalue())

    def test_the_finish_command_says_the_line_too(self):
        out = io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit), mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(["finish", str(self.job)])
        self.assertIn(f"12: resume.md line {self.at}", out.getvalue())

    def test_the_check_command_places_a_warnings_terms_too(self):
        letter = support.LETTER.replace("I would welcome a conversation", "I have run Terraform plans. I would welcome a conversation")
        (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        at = next(i for i, row in enumerate(letter.split("\n"), 1) if "Terraform plans" in row)
        out = io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit), mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(["check", str(self.job)])
        self.assertIn(f"Terraform: cover-letter.md line {at}", out.getvalue())

    def test_being_tailored_has_the_lines_too(self):
        # The Failed the fact check card on Being tailored reads the job from the dashboard's state, not its panel.
        job = next(job for job in server.build_state(self.conn, CFG)["jobs"] if job["id"] == self.job)
        found = {value["value"]: value["lines"] for at in job["check_where"]["errors"] if at for value in at["values"]}
        self.assertEqual(found["12"], [{"line": self.at, "text": self.LINE}])


FIRST = "Resume makes an unsupported claim: '- Led IEC 62304 compliance; cut audit findings by 70%.'"
SECOND = "Resume has numbers not in the fact bank: 62304"


class PassedOnARetry(ClaudeRun):
    """A ready draft that passed after the assay blocked a try at it says what the first try was blocked for (#524)."""

    def history(self, *events: tuple[str, str]) -> dict | None:
        for kind, detail in events:
            store.log_event(self.conn, self.job, kind, detail)
        self.conn.commit()
        return server.job_detail(self.conn, self.job, CFG)["passed_after"]

    def test_a_pass_after_blocked_tries_names_the_first_ones_reason(self):
        found = self.history(("shortlisted", "Triage strong"), ("needs_fix", f"{FIRST}; {SECOND}"),
                             ("needs_fix", SECOND), ("ready", "Tailored and passed the assay"))
        # The first reason whole, its own semicolon kept: the next one starts with a draft's name.
        self.assertEqual(found, {"blocked": 2, "first": FIRST, "findings": [FIRST, SECOND]})

    def test_a_pass_first_time_says_nothing_extra(self):
        self.assertIsNone(self.history(("shortlisted", "Triage strong"), ("ready", "Tailored and passed the assay")))

    def test_a_pass_after_an_earlier_pass_names_no_tries(self):
        # Blocked again after a pass, by a recheck, an edit or a change to the fact bank, then passed: the draft passed
        # before, so this pass is no Nth try, and the block may be of a draft that's gone.
        self.assertIsNone(self.history(("needs_fix", FIRST), ("ready", "Tailored and passed the assay"),
                                       ("needs_fix", SECOND), ("ready", "Tailored and passed the assay")))
        self.assertIsNone(self.history(("ready", "Tailored and passed the assay")))

    def test_a_polish_that_failed_and_was_put_back_is_no_try(self):
        put_back = "A pass to clear the assay's warnings failed it instead, so the draft that passed is back."
        self.assertIsNone(self.history(("shortlisted", "Triage strong"), ("ready", "Tailored and passed the assay"),
                                       ("needs_fix", SECOND), ("ready", "Tailored and passed the assay"), ("polished", put_back)))
        # A pass that came after blocked tries still says so, its polish set aside.
        self.conn.execute("DELETE FROM events WHERE job_id = ?", (self.job,))
        found = self.history(("needs_fix", FIRST), ("ready", "Tailored and passed the assay"), ("needs_fix", SECOND),
                             ("ready", "Tailored and passed the assay"), ("polished", put_back))
        self.assertEqual(found, {"blocked": 1, "first": FIRST, "findings": [FIRST]})

    def test_a_killed_polish_says_nothing_of_its_own_and_the_tries_before_it_still_count(self):
        # Killed before it was judged, the pass logged no block: the pair before its line is the real one (#898).
        for stopped in ("the draft", "the rewrite"):
            with self.subTest(stopped):
                self.conn.execute("DELETE FROM events WHERE job_id = ?", (self.job,))
                line = keepdraft.stopped_clearing(stopped.partition(" ")[2])
                found = self.history(("needs_fix", FIRST), ("needs_fix", SECOND), ("ready", "Tailored and passed the assay"), line)
                self.assertEqual(found, {"blocked": 2, "first": FIRST, "findings": [FIRST]})

    def test_every_finding_of_the_first_try_is_kept_each_whole(self):
        # A quoted line may hold "; " and a capital: the split is between findings, never inside a quote (#524).
        quoted = "Resume makes an unsupported claim: '- Led the bench; Built the rig.'"
        other = "Cover letter names terms not in your approved sources: Kestrel"
        found = self.history(("needs_fix", f"{quoted}; {SECOND}; {other}"), ("ready", "Tailored and passed the assay"))
        self.assertEqual(found, {"blocked": 1, "first": quoted, "findings": [quoted, SECOND, other]})

    def test_only_a_ready_draft_says_it(self):
        self.history(("needs_fix", FIRST), ("ready", "Tailored and passed the assay"))
        self.conn.execute("UPDATE jobs SET status = 'needs_fix' WHERE id = ?", (self.job,))
        self.assertIsNone(server.job_detail(self.conn, self.job, CFG)["passed_after"])


# A resume line the title and role checks block, and that's true: one the panel offers to confirm (#417).
HONEST = "- Firmware lead on 3 robot launches."
# A true sum, which blocks since the fact bank gives only its parts (#569).
MENTORED = "- Mentored 5 graduate researchers (3 PhD, 2 MSc) through their theses."
BLOCKED_RESUME = RESUME.replace("- Software lead on 3 robot launches.", HONEST, 1)


class TheFix(unittest.TestCase):
    """What fixes a blocked draft now, read from its verdict (#533). Phrase family: each kind of verdict, and those that
    mustn't be taken for it."""

    def test_each_verdict_names_its_fix(self):
        cases = [
            ({"errors": ["Resume has numbers not in the fact bank: 12"]}, "resume"),
            ({"errors": ["Cover letter has numbers not in the fact bank: 12"]}, "letter"),
            ({"errors": ["Cover letter has numbers not in the fact bank: 12", "Resume names terms not in your approved "
                         "sources: IEC"]}, "resume"),
            ({"errors": ["Build failed: soffice exited 1"]}, "recheck"),
            ({"errors": ["Build failed: Making the PDF took too long"]}, "recheck"),
            # A build that failed on a line of the draft is the draft's to fix, as the daily run reads it (#428).
            ({"errors": ["Build failed: resume.md: A role line has at most three parts: '### A | B | C | D'"]}, "resume"),
            ({"errors": ["Build failed: cover-letter.md: line 3: unbalanced ** in '**Dear'"]}, "letter"),
            ({"errors": ["Resume has numbers not in the fact bank: 12"], "old_names": ["Old_Resume.pdf"]}, "recheck"),
            # Titles and roles only, which a line confirmed as honest clears, if it's true; with anything else, a rewrite.
            ({"errors": ["Resume names a title your record doesn't hold"], "title_role": ["Resume names a title your record doesn't hold"]},
             "confirm"),
            ({"errors": ["Resume names a title your record doesn't hold", "Resume has numbers not in the fact bank: 12"],
              "title_role": ["Resume names a title your record doesn't hold"]}, "resume"),
            # No verdict on record, as a draft moved to needs_fix by hand: the resume, as a run would rewrite it.
            ({}, "resume"),
            (None, "resume"),
        ]
        for result, fix in cases:
            with self.subTest(result=result):
                self.assertEqual(drafts.blocked_fix({"check_result": result}), fix)


class BlockedJob(ClaudeRun):
    """A blocked draft's panel names its fix, and To do's Blocked item says the same and how to do it now (#533)."""

    def setUp(self):
        super().setUp()
        self.conn.execute("UPDATE jobs SET company = ?, title = ?, status = 'shortlisted' WHERE id = ?", (*support.LETTER_ROLE, self.job))
        self.conn.commit()

    def blocked(self, resume: str, letter: str | None = None) -> dict:
        (self.folder / "resume.md").write_text(resume, encoding="utf-8")
        if letter is not None:
            (self.folder / "cover-letter.md").write_text(letter, encoding="utf-8")
        report = pipeline.finish_job(self.conn, CFG, self.job)
        self.conn.commit()
        self.assertFalse(report["ok"])
        return report

    def detail(self) -> dict:
        return server.job_detail(self.conn, self.job, CFG)

    def todo(self) -> dict:
        found = [o for o in server.build_state(self.conn, CFG)["orders"] if o["kind"] == "Blocked"]
        self.assertEqual(len(found), 1, found)
        return found[0]

    def test_a_number_not_in_the_fact_bank_is_fixed_by_refreshing_the_resume(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertEqual(self.detail()["blocked_fix"], "resume")
        item = self.todo()
        # The step comes first, so a line cut short never loses it, then why, in a few words (#636).
        self.assertEqual(item["detail"], "Refresh resume: 12 isn't in your facts.")
        # It opens the job at Documents, where the verdict and the fix are.
        self.assertEqual(item["drawer"], "documents")

    def test_a_block_in_the_letter_only_is_fixed_by_refreshing_the_letter(self):
        letter = (support.LETTER.rstrip("\n") + "\n\nI ran 12 services.\n")
        report = self.blocked(RESUME, letter)
        self.assertTrue(all(error.startswith("Cover letter") for error in report["errors"]), report["errors"])
        self.assertEqual(self.detail()["blocked_fix"], "letter")
        self.assertEqual(self.todo()["detail"], "Refresh cover letter: 12 isn't in your facts.")

    def test_a_block_in_each_document_is_fixed_by_editing(self):
        # Refresh resume leaves the letter as it is, so while the letter is blocked too, it can't pass (#725, #734).
        def moved(text):
            return re.sub(r"^@ .*$", "@ Madison, WI | (555) 010-0143 | jordan.ellis@example.com", text, count=1, flags=re.M)
        number = "\n- Ran 12 services.\n"
        for name, resume, letter, fix, says in (
                ("both", moved(RESUME), moved(support.LETTER), "edit", "Edit 2 lines the assay blocked."),
                ("the letter's, and a number of the resume's", RESUME.rstrip("\n") + number, moved(support.LETTER), "edit", "Edit 2 lines the assay blocked."),
                ("the letter's alone", RESUME, moved(support.LETTER), "letter", "Refresh cover letter: "),
                ("the resume's alone", moved(RESUME), support.LETTER, "resume", "Refresh resume: "),
                ("a number in each", RESUME.rstrip("\n") + number, support.LETTER.rstrip("\n") + "\n\nI ran 14 services.\n", "edit", "Edit 2 lines your facts don't back.")):
            with self.subTest(name):
                self.blocked(resume, letter)
                self.assertEqual(self.detail()["blocked_fix"], fix)
                self.assertTrue(self.todo()["detail"].startswith(says), self.todo()["detail"])

    def test_several_lines_are_counted_as_the_panel_counts_them(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services in 14 regions.\n")
        self.assertEqual(self.todo()["detail"], "Refresh resume: 12 and 14 aren't in your facts.")
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services in 14 regions.\n- Ran 77 rigs.\n")
        self.assertEqual(len(self.detail()["blocked_box"]["lines"]), 2)
        self.assertEqual(self.todo()["detail"], "Refresh resume: 2 lines aren't in your facts.")

    def test_a_block_about_no_line_keeps_the_findings_words_cut_short(self):
        for errors, said in (
                (["Resume is missing the Skills section."], "Refresh resume: Resume is missing the Skills section."),
                (["Resume is missing the Skills section.", "x.pdf is 4 pages; the limit is 2."],
                 "Refresh resume: Resume is missing the Skills section. 1 other problem."),
                (["Build failed: the converter stopped"], "Open it to see why its documents couldn't be built, then Check again. "
                                                          "The daily run leaves it to you."),
                (["Resume repeats " + "itself " * 60], None), ([], "Refresh resume.")):
            with self.subTest(errors=[error[:40] for error in errors]):
                self.conn.execute("UPDATE jobs SET status = 'needs_fix', check_result = ? WHERE id = ?",
                                  (json.dumps({"ok": False, "errors": errors, "warnings": []}), self.job))
                self.conn.commit()
                detail = self.todo()["detail"]
                if said:
                    self.assertEqual(detail, said)
                else:
                    self.assertTrue(detail.startswith("Refresh resume: Resume repeats itself"), detail)
                    self.assertLess(len(detail), 150)

    def test_a_true_line_blocked_for_its_title_is_fixed_by_confirming_it(self):
        self.blocked(BLOCKED_RESUME)
        job = self.detail()
        self.assertTrue(job["confirmable"], job["check_result"])
        self.assertEqual(job["blocked_fix"], "confirm")
        titles = job["confirmable"]["resume"][0]["titles"]
        self.assertEqual(len(titles), 1)
        self.assertEqual(self.todo()["detail"], f"Confirm or change 1 line: it gives you the title '{titles[0]}'.")

    def test_the_verdict_knows_which_findings_a_line_to_confirm_clears(self):
        # So the panel says each finding once: under the line, with the verdict pointing there (#532).
        report = self.blocked(BLOCKED_RESUME)
        covers = self.detail()["confirm_covers"]
        self.assertEqual(len(covers), len(report["errors"]))
        lines = {(cover["kind"], cover["text"]) for cover in covers if cover}
        self.assertEqual(lines, {("resume", HONEST[2:])})
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertEqual(self.detail()["confirm_covers"], [None] * len(self.detail()["check_result"]["errors"]))

    def test_to_do_names_the_main_buttons_fix_whatever_the_panel_offers(self):
        # To do and the job's main button name the same fix: a line the panel refuses to confirm, or puts off, isn't one
        # To do may ask you to confirm (review round 2).
        self.blocked(BLOCKED_RESUME)
        offered = drafts.confirmable(store.get_job(self.conn, self.job), CFG)
        self.assertTrue(offered["resume"], offered)
        for change in ({"refused": "Only your master resume counts for a licence."}, {"later": True}, {}):
            entries = {kind: [{**entry, **change} for entry in found] for kind, found in offered.items()}
            drafts._OFFERED.clear()  # What it read before, kept while nothing it reads changes, as the mock does here.
            with self.subTest(change=change), mock.patch.object(drafts, "confirmable", return_value=entries):
                fix = self.detail()["blocked_fix"]
                self.assertEqual(fix, "confirm" if not change else "resume")
                self.assertTrue(self.todo()["detail"].startswith("Refresh resume: " if change else "Confirm or change 1 line: "))

    def test_to_do_reads_the_lines_again_once_the_draft_changes(self):
        self.blocked(BLOCKED_RESUME)
        self.assertIn("Confirm or change", self.todo()["detail"])
        with mock.patch.object(drafts, "confirmable", wraps=drafts.confirmable) as read:
            self.todo()
            self.assertEqual(read.call_count, 0)  # Nothing changed: what it read is kept.
            self.blocked(BLOCKED_RESUME + "\n- Firmware lead on the bench rig.\n")
            self.todo()
            self.assertEqual(read.call_count, 1)

    def test_opening_a_blocked_job_reads_its_lines_once(self):
        # Reading them checks the draft again, line by line, so a job opened twice waited for it twice (#792).
        self.blocked(BLOCKED_RESUME)
        with mock.patch.object(drafts, "confirmable", wraps=drafts.confirmable) as read:
            first = self.detail()["confirmable"]
            self.assertTrue(first["resume"])
            self.assertEqual(self.detail()["confirmable"], first)
            self.todo()
            self.assertEqual(read.call_count, 1)

    def test_a_job_opened_again_reads_its_lines_again_once_what_they_are_read_from_changes(self):
        # The panel offers these to confirm, so none may be from before a change to anything the check reads (#792).
        self.blocked(BLOCKED_RESUME)
        folder = store.ROOT / store.get_job(self.conn, self.job)["app_folder"]
        facts = store.ROOT / checks.FACTS_FILE
        review = store.ROOT / aiusage.FOLDER / aiusage.HIDDEN
        cfg = {**CFG, "guard": {**CFG["guard"], "forbidden": [*CFG["guard"]["forbidden"], r"\bbench rig\b"]}}
        without_facts = {**CFG, "guard": {**CFG["guard"], "approved_sources": [
            rel for rel in CFG["guard"]["approved_sources"] if rel != checks.FACTS_FILE]}}

        def append(path, text):
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as file:
                file.write(text)

        def sql(column, value):
            self.conn.execute(f"UPDATE jobs SET {column} = ? WHERE id = ?", (value, self.job))
            self.conn.commit()
        for change, make, using in (
                ("nothing", lambda: None, CFG), ("the draft", lambda: append(folder / "resume.md", "\n- Ran it.\n"), CFG),
                ("the facts", lambda: append(facts, "\n- Wrote a test.\n"), CFG), ("a rule", lambda: None, cfg),
                ("the posting", lambda: sql("description", "Another posting."), cfg),
                ("the title", lambda: sql("title", "Another Title"), cfg),
                ("the AI usage review", lambda: append(review, "[]"), cfg),
                ("the sources", lambda: None, without_facts),
                ("facts that aren't a source", lambda: append(facts, "\n- Wrote two tests.\n"), without_facts)):
            with self.subTest(change), mock.patch.object(drafts, "confirmable", wraps=drafts.confirmable) as read:
                if change == "nothing":
                    self.detail()
                    read.reset_mock()
                make()
                server.job_detail(self.conn, self.job, using)
                self.assertEqual(read.call_count, 0 if change == "nothing" else 1)

    def test_a_draft_line_build_failure_is_fixed_by_a_rewrite_not_check_again(self):
        error = "Build failed: resume.md: A role line has at most three parts: '### A | B | C | D'"
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        result = {"ok": False, "errors": [error], "warnings": []}
        self.conn.execute("UPDATE jobs SET check_result = ? WHERE id = ?", (json.dumps(result), self.job))
        self.conn.commit()
        self.assertEqual(self.detail()["blocked_fix"], "resume")
        self.assertTrue(self.todo()["detail"].startswith("Refresh resume: Build failed: "), self.todo()["detail"])

    def test_with_nothing_to_fix_with_here_to_do_names_tailor_this_one_first(self):
        # As in the demo, or while the daily run may be rewriting it: the main button is Tailor this one first.
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        with mock.patch.object(drafts, "refusal", return_value="The daily run may be rewriting this draft now."), \
                mock.patch.object(server.refresh, "REFRESHABLE", ()):
            self.assertIsNone(self.detail()["blocked_fix"])
            self.assertEqual(self.todo()["detail"], "Tailor this one first: 12 isn't in your facts.")

    def test_a_ready_or_unwritten_draft_has_no_fix_to_name(self):
        self.assertIsNone(self.detail()["blocked_fix"])
        self.conn.execute("UPDATE jobs SET status = 'ready' WHERE id = ?", (self.job,))
        self.assertIsNone(self.detail()["blocked_fix"])

    def test_a_stuck_draft_says_the_run_stopped_and_still_names_the_fix(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        for _ in range(store.DEFAULT_FIX_ATTEMPTS):
            store.set_status(self.conn, self.job, "needs_fix", "Resume has numbers not in the fact bank: 12")
        self.conn.commit()
        detail = self.todo()["detail"]
        self.assertEqual(detail, "Refresh resume: 12 isn't in your facts. The daily run has stopped retrying it.")

    def test_while_its_refreshed_to_do_says_so(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        with mock.patch.object(server.refresh, "states", return_value={self.job: {"state": "running", "which": "resume"}}):
            item = self.todo()
        self.assertIn("Claude is rewriting it now", item["detail"])
        self.assertNotIn("Refresh resume", item["detail"])

    def test_a_hand_edited_draft_blocked_for_a_number_is_fixed_by_editing_not_refreshing(self):
        # A rewrite would throw the edit away, so the main button is Edit, and To do says so (#569).
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertEqual(self.detail()["blocked_fix"], "resume")
        self.assertFalse(self.detail()["hand_edited"])
        report = drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + f"\n{MENTORED}\n"})
        self.assertIn("Resume has numbers not in the fact bank: 5", report["errors"])
        job = self.detail()
        self.assertTrue(job["hand_edited"])
        self.assertEqual(job["blocked_fix"], "edit")
        self.assertEqual(self.todo()["detail"], "Edit 1 line: 5, PhD and MSc aren't in your facts. The daily run leaves your edit alone.")
        # Several lines are said once, whatever each is blocked for (#705).
        leaves = "The daily run leaves your edit alone."
        for added, said in ((["- Ran 77 rigs.", "- Ran 88 rigs."], "Edit 2 lines your facts don't back."),
                            (["- Deputy head of the pump software group.", "- Acting Director of Firmware for the warehouse program."],
                             "Edit 2 lines your facts don't back."),
                            (["- Deputy head of the pump software group.", "- Ran 77 rigs.", "- Ran 88 rigs."],
                             "Edit 3 lines your facts don't back."),
                            # A link is no fact, so the facts aren't what's wrong with that line.
                            (["- See example.org/portfolio for the bench rig work.", "- Ran 77 rigs."], "Edit 2 lines the assay blocked.")):
            with self.subTest(added=added):
                drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + "\n" + "\n".join(added) + "\n"})
                self.assertEqual(self.todo()["detail"], f"{said} {leaves}")
        drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + f"\n{MENTORED}\n"})
        # A Claude run that wrote nothing that was kept, as one that failed, or a refresh whose every try the assay
        # blocked, which puts the edited files back, leaves the edit as it was (round 3's adversarial review, 2).
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok) VALUES (?, ?, 'tailor', 0)",
                          (self.job, "9999-01-01T00:00:00+00:00"))
        self.conn.execute("INSERT INTO claude_runs (job_id, ts, kind, ok) VALUES (?, ?, 'refresh', 1)",
                          (self.job, "9999-01-01T00:00:01+00:00"))
        self.conn.commit()
        self.assertTrue(self.detail()["hand_edited"])
        self.assertEqual(self.detail()["blocked_fix"], "edit")
        # Once Claude has rewritten it since, it's Claude's draft again, and a rewrite is the fix.
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 14 services.\n")
        self.assertFalse(self.detail()["hand_edited"])
        self.assertEqual(self.detail()["blocked_fix"], "resume")

    def test_the_daily_run_leaves_a_hand_edited_blocked_draft_to_you(self):
        # A run would write the draft again from the fact bank and the edit would be kept nowhere, so it's left out of
        # the run's line, and To do says why (round 3's QA, bug 4).
        self.conn.execute("UPDATE jobs SET fit = 'strong', priority = 1 WHERE id = ?", (self.job,))  # Your pick, too.
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")
        self.assertIn(self.job, [job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]])
        drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + f"\n{MENTORED}\n"})
        found = pipeline.queue(self.conn, CFG)
        self.assertNotIn(self.job, [job["id"] for job in found["to_tailor"]])
        self.assertIn(self.job, found["edited"])
        state = server.build_state(self.conn, CFG)
        job = next(job for job in state["jobs"] if job["id"] == self.job)
        self.assertEqual(job["queue_skip"], "edited")
        detail = self.todo()["detail"]
        self.assertIn("The daily run leaves your edit alone.", detail)
        # Rewritten by Claude since, it's in the line again.
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 14 services.\n")
        self.assertIn(self.job, [job["id"] for job in pipeline.queue(self.conn, CFG)["to_tailor"]])

    def test_a_hand_edited_draft_blocked_only_for_a_title_still_offers_the_line(self):
        self.blocked(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")  # A draft of Claude's, before the edit.
        drafts.save(self.conn, CFG, self.job, {"resume": BLOCKED_RESUME})
        self.assertEqual(self.detail()["blocked_fix"], "confirm")

    def test_the_groups_note_says_how_to_fix_one_now(self):
        cause = pagestate.INBOX_CAUSES["Blocked"]
        self.assertIn("fix", cause)
        self.assertNotIn("The next run retries each", cause)


class ConfirmToggle(unittest.TestCase):
    """The toggle under a line to confirm holds what the line was blocked for, and says so (QA round 2): what confirming
    does is the three points beside it, outside the toggle."""

    def test_the_toggle_names_what_it_holds(self):
        script = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("What confirming it clears", script)
        self.assertIn('h("summary", {}, "What it\'s blocked for")', script)


class Terminal(io.StringIO):
    """Output that says it's a terminal, so `check` answers in words."""

    def isatty(self):
        return True


class ReadmeSample(Base):
    """Generated figures: the README's sample of `check` is what it prints, lines and all (#531)."""

    def test_the_readmes_check_output_is_what_check_prints(self):
        readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
        sample = readme.split("```text\n", 1)[1].split("```", 1)[0]
        out = Terminal()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()), contextlib.suppress(SystemExit):
            cli.main(["check", str(support.BAD_DRAFT), "--company", "Globex Automation", "--title", "Staff Firmware Engineer"])
        self.assertTrue(out.getvalue().startswith(sample), out.getvalue())


class InTheBrowser(Base):
    """The job's panel, as the dashboard draws it, for a draft in the suite's workspace. Skips without Playwright."""

    def setUp(self):
        super().setUp()
        self.folder = WORKSPACE / "applications" / f"blocked-{id(self)}"
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "notes.md").write_text("Notes.\n", encoding="utf-8")
        for patcher in (mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"),
                        mock.patch.object(pipeline, "_build", return_value=""),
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

    def panel(self, look, tab: str = "Documents", width: int = 1920, height: int = 1080):
        """Runs `look(page)` on the job's panel, open at `tab`, and returns what it gives back."""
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
                    page = browser.new_page(viewport={"width": width, "height": height})
                    page.goto(f"http://127.0.0.1:{httpd.server_address[1]}/#job-{self.job}")
                    page.wait_for_selector("#drawer:not([hidden]) .job-number")
                    page.click(f"#drawer [role=tab]:text-is('{tab}')")
                    return look(page)
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_each_flagged_number_and_term_shows_its_line(self):
        line = "- Ran the team's Kubernetes deployment for 12 services."
        rows = RESUME.rstrip("\n").split("\n")
        self.assertFalse(self.draft("\n".join([*rows, line]) + "\n")["ok"])
        said = self.panel(lambda page: page.locator("#drawer .callout.bad .blocked-line").all_inner_texts())
        # The line once, with both of what it's blocked for after it (#625).
        self.assertEqual(said, [f"resume.md, line {len(rows) + 1}: {line[2:]}\nBlocked for: 12, Kubernetes."])

    def test_a_draft_that_passed_on_a_retry_says_what_the_first_was_blocked_for(self):
        store.log_event(self.conn, self.job, "needs_fix", f"{FIRST}; {SECOND}")
        self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page: page.locator("#drawer .callout.passed").inner_text())
        # Its own full stop, inside the quote, ends the sentence.
        self.assertIn(f"Passed on the 2nd try. The 1st was blocked for 2 problems. The first: {FIRST} Read the parts", said)

    def test_a_draft_that_passed_first_time_shows_nothing_extra(self):
        self.assertTrue(self.draft(RESUME)["ok"])
        said = self.panel(lambda page: (page.locator("#drawer .callout.passed").inner_text(),
                                        page.locator("#drawer .passed-retried").count()))
        self.assertIn("The assay passed this draft", said[0])
        self.assertEqual(said[1], 0)


    def buttons(self, page) -> tuple[str, list[str]]:
        primary = page.locator("#drawer .job-actions .btn.primary").inner_text()
        page.click("#drawer .job-actions summary:text-is('More')")
        return primary, page.locator("#drawer .job-actions .more-menu button").all_inner_texts()

    def test_a_blocked_drafts_main_button_names_its_fix(self):
        # One ahead of it, since the first in line has nothing to be put ahead of.
        self.add(source_id="ahead", company="Quill", status="shortlisted", fit="strong", score=99, priority=1)
        self.conn.commit()
        self.assertEqual(self.panel(self.buttons, "Overview")[0], "Tailor this one first")
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])
        primary, more = self.panel(self.buttons, "Overview")
        self.assertEqual(primary, "Refresh resume")
        self.assertIn("Retry on the next run", more)
        self.assertNotIn("Tailor this one first", more)

    def test_refresh_from_the_main_button_says_the_draft_is_kept(self):
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])

        def look(page):
            asked = []
            page.on("dialog", lambda dialog: asked.append(dialog.message) or dialog.dismiss())
            page.click("#drawer .job-actions .btn.primary")
            page.wait_for_function("() => true")
            page.wait_for_timeout(200)
            return asked
        asked = self.panel(look, "Overview")
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("rewrite this resume", asked[0])
        self.assertIn("resume.previous.md", asked[0])

    def hand_edited(self) -> None:
        """A draft of Claude's blocked for a number, then edited by hand and blocked for another (#569)."""
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])
        report = drafts.save(self.conn, CFG, self.job, {"resume": RESUME.rstrip("\n") + f"\n{MENTORED}\n"})
        self.assertIn("Resume has numbers not in the fact bank: 5", report["errors"])

    def test_a_hand_edited_draft_blocked_for_a_number_is_fixed_by_editing(self):
        self.hand_edited()
        primary, more = self.panel(self.buttons, "Overview")
        self.assertEqual(primary, "Edit the draft")
        self.assertIn("Retry on the next run", more)

    def test_edit_the_draft_shows_the_editor_with_focus_in_it(self):
        # By mouse or keyboard, the main button opens the editor in view, focused, rather than below the fold with
        # focus left on the panel (round 3's QA, bug 3).
        self.hand_edited()

        def look(page, press):
            button = page.locator("#drawer .job-actions .btn.primary")
            if press:
                button.focus()
                page.keyboard.press("Enter")
            else:
                button.click()
            page.wait_for_selector("#drawer textarea.draft-edit")
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('textarea.draft-edit')")
            box = page.locator("#drawer textarea.draft-edit").first.bounding_box()
            return box["y"], box["y"] + 40 <= 900
        for press in (False, True):
            with self.subTest(keyboard=press):
                _y, seen = self.panel(lambda page, press=press: look(page, press), "Overview", 1400, 900)
                self.assertTrue(seen)

    def test_a_number_block_says_the_two_honest_fixes_and_adds_the_line_as_a_fact(self):
        self.hand_edited()

        def look(page):
            said = page.locator("#drawer .callout.bad .not-sourced").text_content()
            page.click("#drawer .not-sourced button:text-is('Add it to your fact bank')")
            page.wait_for_selector("#profile-view .profile-fact textarea")
            added = page.locator("#profile-view .profile-fact textarea").evaluate_all("(inputs) => inputs.map((i) => i.value)")
            focused = page.evaluate("() => document.activeElement && document.activeElement.value")
            return said, added, focused, page.locator("#profile-view .callout.info[role=status]").inner_text()
        said, added, focused, note = self.panel(look)
        self.assertIn("If it's true, add it to your fact bank", said)
        self.assertIn("in your fact bank as written, so a sum or a rounded figure blocks", said)
        self.assertIn("honest covers only titles, roles and wins", said)
        self.assertIn("throw away your edit", said)
        self.assertEqual(added.count(MENTORED[2:]), 1, added)
        self.assertEqual(focused, MENTORED[2:])
        self.assertIn("Change it to say only what's true", note)

    def test_a_draft_of_claudes_blocked_for_a_number_says_the_fixes_without_the_edit(self):
        self.assertFalse(self.draft(RESUME.rstrip("\n") + "\n- Ran 12 services.\n")["ok"])
        said = self.panel(lambda page: page.locator("#drawer .not-sourced").inner_text())
        self.assertIn("If it's true, add it to your fact bank", said)
        self.assertNotIn("throw away your edit", said)

    def test_refresh_on_a_hand_edited_draft_says_it_replaces_the_edits(self):
        self.hand_edited()

        def look(page):
            asked = []
            page.on("dialog", lambda dialog: asked.append(dialog.message) or dialog.dismiss())
            page.click("#drawer summary:has-text('Rewrite or prepare')")
            page.click("#drawer .rewrite-row button:text-is('Refresh resume')")
            page.wait_for_timeout(200)
            return asked
        asked = self.panel(look)
        self.assertEqual(len(asked), 1, asked)
        self.assertIn("so your edits won't be kept", asked[0])

    def test_a_line_to_confirm_is_the_main_buttons_fix_and_it_goes_there(self):
        self.assertFalse(self.draft(BLOCKED_RESUME)["ok"])

        def look(page):
            primary = page.locator("#drawer .job-actions .btn.primary")
            said = primary.inner_text()
            primary.click()
            page.wait_for_function("() => document.activeElement && document.activeElement.matches('.confirm-lines')")
            return said, page.locator("#job-panel-documents").is_visible()
        self.assertEqual(self.panel(look, "Overview"), ("Review the blocked line", True))


    def test_the_line_to_confirm_and_its_button_come_first_and_the_finding_once(self):
        report = self.draft(BLOCKED_RESUME)
        self.assertFalse(report["ok"])

        def look(page):
            block = page.locator("#drawer .confirm-lines")
            block.wait_for()
            order = block.evaluate("""(el) => [...el.querySelectorAll('.confirm-line-text, button[data-line], .confirm-lead, .confirm-points, .confirm-more')]
                .map((node) => node.className || node.tagName)""")
            return {"order": order, "red": page.locator("#drawer .callout.bad").inner_text(), "block": block.inner_text(),
                    "points": block.locator(".confirm-points li").all_inner_texts(),
                    "more_open": block.locator(".confirm-more").evaluate("(el) => el.open"),
                    "lead": block.locator(".confirm-lead").inner_text()}
        seen = self.panel(look)
        self.assertEqual(seen["order"][:2], ["confirm-line-text", "btn"], seen["order"])
        self.assertLess(seen["order"].index("btn"), seen["order"].index("confirm-lead"))
        # One sentence and three short points, what confirming allows, what's still checked and where it's kept, with
        # the rest folded under More.
        self.assertEqual(len(seen["points"]), 3, seen["points"])
        self.assertIn("title, role and win checks", seen["points"][0])
        self.assertIn("numbers, terms and citations", seen["points"][1])
        self.assertIn("Confirmed lines", seen["points"][2])
        self.assertLessEqual(len(" ".join([seen["lead"], *seen["points"]]).split()), 70)
        self.assertFalse(seen["more_open"])
        # The finding it's blocked for is said once: the verdict points to the line instead of repeating it, or the line
        # itself, which is quoted right below (#564).
        title_findings = [error for error in report["errors"] if error in report.get("title_role", [])]
        self.assertTrue(title_findings, report)
        for finding in title_findings:
            self.assertNotIn(finding, seen["red"])
        self.assertIn("1 line to confirm, below. It's blocked for a title or a role.", seen["red"])
        self.assertNotIn(HONEST[2:], seen["red"])
        self.assertIn(HONEST[2:], seen["block"])

    def test_at_150_percent_the_line_and_its_button_are_in_view(self):
        self.assertFalse(self.draft(BLOCKED_RESUME)["ok"])

        def look(page):
            page.locator("#drawer .confirm-lines").wait_for()
            button = page.locator("#drawer .confirm-lines button[data-line]").first
            box = button.bounding_box()
            return box, page.viewport_size["height"]
        # A 1280 by 900 window at 150%.
        box, height = self.panel(look, width=853, height=600)
        self.assertIsNotNone(box)
        self.assertLessEqual(box["y"] + box["height"], height)


if __name__ == "__main__":
    unittest.main()
