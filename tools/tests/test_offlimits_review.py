"""Off limits' review of the lines under Unsupported that no pattern blocks: each listed with how many applications'
notes raise it, most first, and whitelisted with a reason, so the section is done once every line has been looked at
and asks again only when a new one comes. All of it on a copy of the fictional example."""
import json
import re
import unittest
import unittest.mock as mock

import support  # Points Pyrite at a throwaway workspace before it loads.

from assay import factbank
from pyrite import doctor, factsdoc, gaps, profile, server, steps, store, unenforced
from test_gaps import Workspace


def visible(facts: str) -> list[str]:
    """facts.md as the fact check reads it: without comments, each line trimmed, blank ones dropped."""
    return [line.strip() for line in factbank.uncommented(facts).splitlines() if line.strip()]


def offlimits_step(view):
    return next(s for s in view["steps"] if s["id"] == "offlimits")


class Review(Workspace):
    def setUp(self):
        super().setUp()
        # The workspace is a copy of the example's, which doctor leaves alone; here it stands for a candidate's own.
        # The suite switches doctor's workspace findings off; this one is put back, alone, so the rest stay quiet.
        for patcher in (mock.patch.object(doctor, "still_example", return_value=[]),
                        mock.patch.object(doctor, "workspace_todos", lambda root, cfg: doctor._unenforced_todos(root, cfg))):
            patcher.start()
            self.addCleanup(patcher.stop)
        # Two lines no pattern under [guard] unsupported matches, as a "no" on Gaps to answer leaves them.
        self.add_unsupported("Team size", "Director title")

    def add_unsupported(self, *lines):
        path = self.root / "profile" / "facts.md"
        doc = factsdoc.Doc(path.read_text(encoding="utf-8"))
        home = next(s for s in doc.sections() if s.title.startswith("Unsupported"))
        for line in lines:
            doc.add_item(home, line)
            home = next(s for s in doc.sections() if s.title.startswith("Unsupported"))
        path.write_text(doc.render(), encoding="utf-8")

    def todos(self):
        cfg = profile._config(profile.read("config"))[0]
        return [t for t in support.WORKSPACE_TODOS(self.root, cfg) if t.get("step") == "offlimits"]

    def listed(self):
        return unenforced.review(self.root)

    def test_lines_no_pattern_blocks_are_listed_most_mentioned_first(self):
        found = self.listed()
        self.assertEqual([row["line"] for row in found], ["Team size", "Director title"])
        team = found[0]
        self.assertEqual(team["state"], "open")
        # The example's notes raise team size in more than one application, and nothing raises a director title.
        self.assertGreaterEqual(team["mentions"], 2)
        self.assertEqual(found[1]["mentions"], 0)
        self.assertEqual(team["file"], "profile/facts.md")
        self.assertTrue(all(m.startswith("applications/") for m in team["folders"]))

    def test_until_reviewed_the_section_asks_for_attention(self):
        self.assertEqual(len(self.todos()), 1)
        self.assertEqual(offlimits_step(profile.view())["status"], "attention")

    def test_whitelisting_every_line_with_a_reason_makes_the_section_done(self):
        unenforced.whitelist(["Team size", "Director title"], "Drafts are told by facts.md; no claim to block by pattern.")
        self.assertEqual(self.todos(), [])
        view = profile.view()
        self.assertEqual(offlimits_step(view)["status"], "set")
        self.assertIn("2 reviewed", offlimits_step(view)["summary"])
        found = self.listed()
        self.assertEqual({row["state"] for row in found}, {"whitelisted"})
        self.assertEqual(found[0]["reason"], "Drafts are told by facts.md; no claim to block by pattern.")
        self.assertTrue(found[0]["at"])

    def test_the_list_is_kept_and_a_new_line_brings_the_section_back(self):
        unenforced.whitelist(["Team size", "Director title"], "Reviewed the first round.")
        self.add_unsupported("Managing managers")
        self.assertEqual(offlimits_step(profile.view())["status"], "attention")
        todo = self.todos()[0]
        self.assertIn("Managing managers", todo["what"])
        self.assertNotIn("Team size", todo["what"])
        states = {row["line"]: row["state"] for row in self.listed()}
        self.assertEqual(states, {"Team size": "whitelisted", "Director title": "whitelisted", "Managing managers": "open"})

    def test_a_reason_is_needed(self):
        for reason in ("", "   ", None):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, "reason"):
                unenforced.whitelist(["Team size"], reason)
        self.assertEqual(len(self.todos()), 1)

    def test_only_a_line_that_is_listed_and_unblocked_can_be_whitelisted(self):
        for line in ("Not a line in facts.md", "Safety certification, including ISO 26262"):  # The second has a pattern.
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "Reload"):
                unenforced.whitelist([line], "Because.")
        with self.assertRaisesRegex(ValueError, "Choose"):
            unenforced.whitelist([], "Because.")

    def test_a_line_matches_its_whitelisting_whatever_its_spacing_or_case(self):
        unenforced.whitelist(["Team size"], "Fine as it is.")
        path = self.root / "profile" / "facts.md"
        path.write_text(path.read_text(encoding="utf-8").replace("- Team size", "- team  Size"), encoding="utf-8")
        self.assertEqual({row["line"]: row["state"] for row in self.listed()}["team  Size"], "whitelisted")

    def test_putting_one_back_asks_about_it_again(self):
        unenforced.whitelist(["Team size", "Director title"], "Reviewed.")
        self.assertTrue(unenforced.forget("Team size"))
        self.assertFalse(unenforced.forget("Team size"))
        self.assertEqual({row["line"]: row["state"] for row in self.listed()}["Team size"], "open")
        self.assertEqual(offlimits_step(profile.view())["status"], "attention")

    def test_a_whitelist_that_wont_read_counts_as_none(self):
        (self.root / "data").mkdir(exist_ok=True)
        (self.root / "data" / unenforced.FILE).write_text("{not json", encoding="utf-8")
        self.assertEqual({row["state"] for row in self.listed()}, {"open"})

    def test_the_reason_goes_into_facts_beside_the_line_and_approves_nothing(self):
        before = profile.read("facts")
        config = profile.read("config")
        unenforced.whitelist(["Team size"], "Largest team I led was 7 -- not 10.")
        after = profile.read("facts").replace("\r\n", "\n")  # A Windows checkout has CRLF, which the note follows.
        self.assertRegex(after, r"- Team size\n  <!-- Reviewed \d{4}-\d{2}-\d{2}: Largest team I led was 7 – not 10\. -->\n")
        # The fact check reads the file without its comments, so nothing it approves or blocks has changed.
        self.assertEqual(visible(after), visible(before))
        self.assertEqual(factbank.unsupported_claims(after), factbank.unsupported_claims(before))
        self.assertEqual(profile.read("config"), config)
        self.assertEqual(profile.history()[0]["step"], "offlimits")
        saved = json.loads((self.root / "data" / unenforced.FILE).read_text(encoding="utf-8"))
        self.assertEqual([row["line"] for row in saved["whitelisted"]], ["Team size"])
        # A new reason replaces the old one, and putting the line back takes its reason out.
        unenforced.forget("Team size")
        self.assertEqual(profile.read("facts"), before)
        unenforced.whitelist(["Team size"], "First.")
        unenforced.whitelist(["Team size"], "Second.")
        self.assertEqual(profile.read("facts").count("<!-- Reviewed"), 1)
        self.assertIn("Second.", profile.read("facts"))

    def test_whitelisting_flags_the_unsent_drafts_written_without_the_reason(self):
        server._offlimits_review({"action": "whitelist", "lines": ["Team size"], "reason": "Largest team was 7."})
        flagged = [tuple(row) for row in self.conn.execute("SELECT job_id, detail FROM events WHERE kind = ?", (gaps.ANSWERED,))]
        self.assertEqual([job for job, _ in flagged], [self.globex])  # Acme was sent, so it's a record.
        self.assertIn("Largest team was 7.", flagged[0][1])
        rework = [o for o in server.build_state(self.conn, support.CFG)["orders"] if o["kind"] == "Rework"]
        self.assertEqual([o["job_id"] for o in rework], [self.globex])

    def test_the_dashboard_whitelists_and_puts_back_and_shows_the_list(self):
        page = server._offlimits_review({"action": "whitelist", "lines": ["Team size"], "reason": "Reviewed."})
        rows = {row["line"]: row for row in page["off_limits_lists"]["unenforced"]}
        self.assertEqual(rows["Team size"]["state"], "whitelisted")
        self.assertEqual(rows["Director title"]["state"], "open")
        page = server._offlimits_review({"action": "forget", "line": "Team size"})
        self.assertEqual({row["line"]: row["state"] for row in page["off_limits_lists"]["unenforced"]}["Team size"], "open")
        with self.assertRaisesRegex(ValueError, "still asked about"):
            server._offlimits_review({"action": "forget", "line": "Team size"})
        with self.assertRaisesRegex(ValueError, "stop asking"):
            server._offlimits_review({"action": "delete"})
        with mock.patch.object(store, "IS_EXAMPLE", True), self.assertRaisesRegex(ValueError, "demo"):
            server._offlimits_review({"action": "whitelist", "lines": ["Team size"], "reason": "Reviewed."})

    def test_blocking_a_listed_line_as_worded_adds_only_a_pattern(self):
        view = {**profile.view(), **steps.view()}
        result = steps.draft("offlimits", {"nottrue": {"add": ["Director title"]}}, view["versions"])
        self.assertEqual(result["count"], 1)
        self.assertEqual(set(result["changes"]), {"config"}, "the line is listed already, so facts.md is left as it is")
        self.assertTrue(any(re.search(p, "Director title", re.I) for p in result["preview"]["patterns"]["nottrue"]))
        profile.write(result["changes"], view["versions"], "test", "offlimits")
        self.assertEqual([row["line"] for row in self.listed()], ["Team size"])


if __name__ == "__main__":
    unittest.main()
