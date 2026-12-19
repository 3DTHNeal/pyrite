"""A blocked draft says where and how to fix it (customer review round 2): each number and term a block lists, with
the lines it's on (#531), the fix named on the job's main button and on To do (#533), and a draft that passed on a retry
says what the earlier tries were blocked for (#524). Nothing here changes a verdict: it only points."""
import contextlib
import io
import unittest
import unittest.mock as mock
from pathlib import Path

import support
from support import CFG, ClaudeRun

from pyrite import checks, cli, pipeline, server, store, words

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
    """Phrase family, not phrase: every finding that lists its numbers or terms after a colon finds each on its line,
    and a finding that quotes its line, or names nothing, is left alone."""

    def where(self, error: str) -> dict | None:
        return checks.flagged_where([error], {"resume.md": TEXT})[0]

    def lines(self, error: str) -> dict[str, list[int]]:
        found = self.where(error)
        self.assertIsNotNone(found, error)
        assert found is not None
        self.assertEqual(found["file"], "resume.md")
        return {value["value"]: [line["line"] for line in value["lines"]] for value in found["values"]}

    def test_each_listed_finding_finds_its_values_lines(self):
        cases = [
            # A number is found by its value, so 12 isn't the 2012 of a date, and a scaled or grouped one is found as
            # written.
            ("Resume has numbers not in the fact bank: 12, 62304", {"12": [4, 7], "62304": [5]}),
            ("Resume has numbers not in the fact bank: 1200, 1200000", {"1200": [6], "1200000": [6]}),
            ("Resume has percentages not in the fact bank: 70%", {"70%": [5]}),
            ("Resume spells out numbers not in the fact bank: forty. Write numbers as digits, as measured.", {"forty": [6]}),
            ("Resume claims a multiple not in the fact bank: 3x. Give the measured number instead.", {"3x": [6]}),
            ("Resume names terms not in your approved sources: IEC, Kubernetes. Remove them, or add them to "
             "profile/approved-terms.txt if they're true.", {"IEC": [5], "Kubernetes": [4]}),
            ("Resume repeats terms from the posting that aren't in your approved sources: kubernetes. Remove them, or add "
             "them to profile/approved-terms.txt if they're true.", {"kubernetes": [4]}),
        ]
        for error, expected in cases:
            with self.subTest(error=error):
                self.assertEqual(self.lines(error), expected)

    def test_a_finding_that_quotes_its_line_or_lists_nothing_is_left_alone(self):
        for error in ["Resume makes an unsupported claim: '- Led IEC 62304 compliance, cutting audit findings by 70%.'",
                      "Resume is missing the Skills section.",
                      "Resume is 3 pages: the limit is 2.",
                      "Build failed: soffice exited 1"]:
            with self.subTest(error=error):
                self.assertIsNone(self.where(error))

    def test_a_value_on_no_line_now_is_left_out(self):
        # The draft changed since the check: nothing is pointed at that isn't there.
        self.assertEqual(self.lines("Resume has numbers not in the fact bank: 12, 999"), {"12": [4, 7]})
        self.assertIsNone(self.where("Resume has numbers not in the fact bank: 999"))

    def test_the_letter_is_read_for_the_letters_findings(self):
        found = checks.flagged_where(["Cover letter names terms not in your approved sources: Kubernetes",
                                      "Resume names terms not in your approved sources: Kubernetes"],
                                     {"resume.md": "# A\n- Plain.\n", "cover-letter.md": "Dear team,\nI ran Kubernetes.\n"})
        self.assertEqual(found[0], {"file": "cover-letter.md", "values": [
            {"value": "Kubernetes", "lines": [{"line": 2, "text": "I ran Kubernetes."}]}]})
        self.assertIsNone(found[1])
        # With no letter at all, there's nothing to point at.
        self.assertEqual(checks.flagged_where(["Cover letter has numbers not in the fact bank: 12"], {"resume.md": TEXT}), [None])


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
        said = words.check(self.report, checks.flagged_where(self.report["errors"], {"resume.md": (self.folder / "resume.md").read_text(encoding="utf-8")}))
        self.assertIn(f"12: resume.md line {self.at}: {self.LINE}", said)
        self.assertIn(f"Kubernetes: resume.md line {self.at}: {self.LINE}", said)

    def test_the_check_command_says_the_line(self):
        out = io.StringIO()
        with mock.patch.object(store, "DB_PATH", Path(self.tmp.name) / "t.db"), contextlib.redirect_stdout(out), \
                contextlib.suppress(SystemExit), mock.patch.object(cli, "_as_json", return_value=False):
            cli.main(["check", str(self.job)])
        self.assertIn(f"12: resume.md line {self.at}", out.getvalue())


if __name__ == "__main__":
    unittest.main()
