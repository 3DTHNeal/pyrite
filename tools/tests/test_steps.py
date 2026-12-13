"""What every Profile section editor shares: drafting a form into the files a save would write, refusing a stale draft,
each section registering itself from its own module, and the pieces they lean on: changing one item in a TOML list, an
employer's line, and how the fact check reads one sentence. Each section's own tests are in test_section_<id>.py."""
import ast
import tomllib
import unittest
import unittest.mock as mock
from pathlib import Path

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import checks, factsdoc, profile, server, steps, tomledit


class EditList(unittest.TestCase):
    TEXT = ("[guard]\n"
            "forbidden = ['Bluebird', 'Falconer']  # confidential\n"
            "unsupported = [\n"
            "  'ISO 26262', 'safety',  # two to a line\n"
            "  # a note inside the list\n"
            "  'field failures',\n"
            "]\n")

    def test_one_item_goes_and_the_rest_keep_their_lines_and_comments(self):
        new = tomledit.edit_list(self.TEXT, "guard", "unsupported", remove=["safety"])
        self.assertIn("  'ISO 26262',  # two to a line\n  # a note inside the list\n  'field failures',\n]", new)

    def test_an_item_alone_on_its_line_takes_the_line_with_it(self):
        new = tomledit.edit_list(self.TEXT, "guard", "unsupported", remove=["field failures"])
        self.assertTrue(new.endswith("  # a note inside the list\n]\n"), new)

    def test_an_items_own_comment_goes_with_it(self):
        text = "[guard]\nforbidden = [\n  'Alpha',  # about Alpha\n  'Beta',   # about Beta\n  'Gamma'  # about Gamma\n]\n"
        new = tomledit.edit_list(text, "guard", "forbidden", remove=["Beta"])
        self.assertEqual(new, "[guard]\nforbidden = [\n  'Alpha',  # about Alpha\n  'Gamma'  # about Gamma\n]\n")
        new = tomledit.edit_list(text, "guard", "forbidden", remove=["Gamma"])
        self.assertEqual(new, "[guard]\nforbidden = [\n  'Alpha',  # about Alpha\n  'Beta',   # about Beta\n]\n")

    def test_a_word_boundary_in_double_quotes_goes_by_the_value_pyrite_reads(self):
        # Pyrite reads "\bSkyLift\b" as written, not with backspaces, so that's the value a section removes (#377).
        text = '[guard]\nforbidden = ["\\bSkyLift\\b", \'Falconer\']\n'
        new = tomledit.edit_list(text, "guard", "forbidden", remove=["\\bSkyLift\\b"])
        self.assertEqual(new, "[guard]\nforbidden = ['Falconer']\n")

    def test_a_list_holding_a_word_boundary_in_double_quotes_still_takes_other_changes(self):
        # Doctor says a "\b" in double quotes needs no change, so the editors have to work on such a list (#407).
        text = '[guard]\nforbidden = ["Bluebird", "Falconer", "\\bhives?\\b", "SkyLift"]\nunsupported = ["\\bISO 26262\\b"]\n'
        new = tomledit.edit_list(text, "guard", "forbidden", add=["Project Osprey"])
        self.assertIn('"\\bhives?\\b", "SkyLift", "Project Osprey"]', new)
        new = tomledit.edit_list(text, "guard", "forbidden", remove=["SkyLift"])
        self.assertIn('forbidden = ["Bluebird", "Falconer", "\\bhives?\\b"]\n', new)
        new = tomledit.edit_list(text, "guard", "unsupported", add=["x"])
        self.assertIn('unsupported = ["\\bISO 26262\\b", "x"]', new)

    def test_a_new_item_gets_its_own_line_before_the_bracket(self):
        new = tomledit.edit_list(self.TEXT, "guard", "unsupported", add=["\\bKubernetes\\b"], literal=True)
        self.assertIn("  'field failures',\n  '\\bKubernetes\\b',\n]", new)
        self.assertEqual(tomllib.loads(new)["guard"]["unsupported"][-1], "\\bKubernetes\\b")

    def test_a_one_line_list_stays_on_its_line(self):
        new = tomledit.edit_list(self.TEXT, "guard", "forbidden", remove=["Falconer"], add=["Osprey"], literal=True)
        self.assertIn("forbidden = ['Bluebird', 'Osprey']  # confidential\n", new)
        new = tomledit.edit_list(self.TEXT, "guard", "forbidden", remove=["Bluebird", "Falconer"])
        self.assertEqual(tomllib.loads(new)["guard"]["forbidden"], [])

    def test_removing_then_adding_back_reads_the_same(self):
        new = tomledit.edit_list(self.TEXT, "guard", "unsupported", remove=["ISO 26262"])
        back = tomledit.edit_list(new, "guard", "unsupported", add=["ISO 26262"])
        self.assertEqual(set(tomllib.loads(back)["guard"]["unsupported"]), set(tomllib.loads(self.TEXT)["guard"]["unsupported"]))

    def test_a_missing_list_is_added_and_nothing_to_do_changes_nothing(self):
        new = tomledit.edit_list(self.TEXT, "guard", "disclaimers", add=["\\bnot\\b"], literal=True)
        self.assertEqual(tomllib.loads(new)["guard"]["disclaimers"], ["\\bnot\\b"])
        self.assertEqual(tomledit.edit_list(self.TEXT, "guard", "forbidden", remove=["Nope"]), self.TEXT)


class EmployerLines(unittest.TestCase):
    def test_a_name_and_dates_change_and_the_rest_of_the_line_stays(self):
        line = "- **Northbridge Robotics, Jun 2017 – Oct 2026** (acquired)"
        self.assertEqual(factsdoc.employer_text(line, name="Northbridge", end="Nov 2026"),
                         "- **Northbridge, Jun 2017 – Nov 2026** (acquired)")

    def test_a_one_line_employer_changes_only_its_name(self):
        line = "- **Lakeshore Instruments,** Embedded Software Engineer, Milwaukee, WI, Aug 2012 – Jun 2017"
        self.assertEqual(factsdoc.employer_text(line, name="Lakeshore"),
                         "- **Lakeshore,** Embedded Software Engineer, Milwaukee, WI, Aug 2012 – Jun 2017")


class Explain(unittest.TestCase):
    GUARD = {"forbidden": ["SkyLift"], "unsupported": ["ISO 26262"], "disclaimers": ["\\bnot\\b"]}

    def test_each_match_is_named_as_the_check_reads_it(self):
        seen = checks.explain("Led SkyLift bring-up. I have not worked under ISO 26262. Earned ISO 26262 sign-off.", self.GUARD)
        self.assertEqual([hit["kind"] for hit in seen["hits"]], ["never", "denied", "claim"])
        self.assertTrue(seen["blocked"])

    def test_a_denial_alone_passes(self):
        self.assertFalse(checks.explain("I have not worked under ISO 26262.", self.GUARD)["blocked"])


class Steps(support.ProfileSection):
    """What every section shares: drafting, refusing a stale draft, and each section registering itself."""

    def test_an_unchanged_form_writes_nothing(self):
        lists = self.view["off_limits_lists"]
        for step, edits in (
            ("basics", {"name": self.view["basics"]["name"], "paper": "letter",
                        "contact": [p["text"] for p in self.view["contact_parts"]["parts"]]}),
            ("history", {"employers": self.employers(), "other": self.view["timeline"]["other"],
                         "expected": self.view["expected"]}),
            ("offlimits", {"never": {}, "nottrue": {}}),
            ("skills", {"add": [], "drop": []}),
            ("achievements", {"sections": [{"line": s["line"], "title": s["title"],
                                            "items": [{"line": i["line"], "text": i["text"]} for i in s["items"] if i["level"] == 0]}
                                           for s in self.view["sections"] if s["kind"] == "facts"], "wording": []}),
            ("masters", {"resume": {"headline": self.view["master_blocks"]["resume"]["headline"],
                                    "blocks": self.view["master_blocks"]["resume"]["blocks"]},
                         "letter": {"body": self.view["master_blocks"]["letter"]["body"]}}),
            ("where", {key: self.view["where"][key] for key in
                       ("places", "local", "local_exact", "accept_remote", "accept_relocation", "market")}),
            ("roles", self.roles_form()),
        ):
            result = self.draft(step, edits)
            self.assertEqual((result["changes"], result["count"]), ({}, 0), step)
        self.assertTrue(lists["never"]["items"])

    def test_a_draft_based_on_an_old_version_is_refused(self):
        (self.root / "profile" / "facts.md").write_bytes((profile.read("facts") + "- More\n").encode())
        with self.assertRaises(profile.Conflict):
            self.draft("basics", {"name": "Someone Else"})

    def test_a_section_without_an_editor_is_refused(self):
        with self.assertRaises(ValueError):
            self.draft("priorities", {})

    def test_each_drafter_registers_itself_once_for_a_real_section(self):
        self.assertLessEqual(set(steps.DRAFTERS), profile.STEP_IDS)
        # Two merged branches each registering one section must stop Pyrite loading, not quietly keep the second.
        with self.assertRaises(RuntimeError) as caught:
            steps.drafter("roles")(lambda texts, cfg, edits: steps.Draft(texts, 0))
        self.assertIn("Two drafters for the 'roles' section", str(caught.exception))
        self.assertEqual(steps.DRAFTERS["roles"].__name__, "_roles")
        with self.assertRaises(RuntimeError):
            steps.drafter("no-such-section")

    def test_each_section_lives_in_its_own_module_and_registers_only_itself(self):
        # A section with an editor is a file under sections/ named for it: its drafter and its view part are there, so
        # two branches that each add one share no line but their STEPS entries. A section that only shows what it
        # finds, such as Coverage by role, has a view part and no drafter.
        folder = Path(steps.__file__).parent / "sections"
        modules = {path.stem for path in folder.glob("*.py") if path.stem != "__init__"}
        self.assertEqual(modules, set(steps.DRAFTERS) | set(steps.VIEW_PARTS))
        for step, func in steps.DRAFTERS.items():
            self.assertEqual(func.__module__, f"pyrite.sections.{step}", step)
        for step, func in steps.VIEW_PARTS.items():
            self.assertEqual(func.__module__, f"pyrite.sections.{step}", step)
        self.assertNotIn("@drafter(", Path(steps.__file__).read_text(encoding="utf-8"))

    def test_no_section_imports_another(self):
        # What two sections share goes in steps.py, so a section's file can be changed without reading the others.
        folder = Path(steps.__file__).parent / "sections"
        for path in folder.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 1:
                    self.assertTrue(path.stem == "__init__", f"{path.name} imports from sections.{node.module}")
                if isinstance(node, ast.ImportFrom) and node.level == 2 and node.module is None:
                    self.assertNotIn("sections", [alias.name for alias in node.names], path.name)

    def test_view_parts_register_once_and_a_key_given_twice_is_refused(self):
        with self.assertRaises(RuntimeError) as caught:
            steps.view_part("roles")(lambda texts, cfg: {})
        self.assertIn("Two view parts for the 'roles' section", str(caught.exception))
        with self.assertRaises(RuntimeError):
            steps.view_part("no-such-section")
        with mock.patch.dict(steps.VIEW_PARTS, {"avoid": lambda texts, cfg: {"where": {}}}):
            with self.assertRaises(RuntimeError) as caught:
                steps.view()
        self.assertIn("'where'", str(caught.exception))
        self.assertLessEqual({"contact_parts", "off_limits_lists", "term_groups", "master_blocks", "wording", "gaps",
                              "companies", "where", "roles", "heading_source", "expected", "import_offered"},
                             set(self.view))

    # ---- the server ----

    def test_the_profile_page_and_the_draft_endpoint(self):
        page = server._profile_page()
        self.assertIn("term_groups", page)
        self.assertIn("history", page)
        self.assertEqual(len(page["roles"]["tracks"]), 4)
        result = server.PROFILE_WRITES["/api/profile/draft"](
            {"step": "skills", "edits": {"add": ["Rust"]}, "based_on": page["versions"]})
        self.assertEqual(result["count"], 1)
        self.assertFalse((self.root / "data" / "history").exists())  # A draft writes nothing.
