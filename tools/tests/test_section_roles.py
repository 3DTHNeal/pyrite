"""Roles you want on the Profile tab: a role type's industries, picked from the ones under [[promote.industry]], and
the Roles so far line in run-notes.md. The rest of the section is tested in test_steps.py."""
import re
import shutil
import tempfile
import tomllib
import unittest
import unittest.mock as mock
from contextlib import closing
from pathlib import Path
from typing import Any

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite import dealbreakers, discover, profile, score, server, steps, store, workspace
from pyrite.sections import roles as roles_section

EXAMPLE_PROFILE = store.EXAMPLE_ROOT / "profile"
ROLES_SO_FAR = "- **Roles so far:** principal firmware, robotics software, engineering manager and AI tooling roles.\n"


def lf(result: dict[str, Any], key: str) -> str:
    """A drafted file with Unix line endings. A checkout may have either, and a draft keeps whichever the file has."""
    return result["changes"][key].replace("\r\n", "\n")


def changed_lines(result: dict[str, Any]) -> list[str]:
    return [line for d in result["diffs"] for line in d["lines"] if line[:1] in "+-"]


class Roles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(EXAMPLE_PROFILE, self.root / "profile")
        for patcher in (mock.patch.object(store, "ROOT", self.root), mock.patch.object(store, "IS_EXAMPLE", False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.reload()

    def reload(self):
        self.view = {**profile.view(), **steps.view()}

    def write(self, key: str, text: str):
        (self.root / profile.FILES[key]).write_bytes(text.encode())
        self.reload()

    def text(self, key: str) -> str:
        return profile.read(key).replace("\r\n", "\n")

    def draft(self, edits):
        return steps.draft("roles", edits, self.view["versions"])

    def save(self, result):
        profile.write(result["changes"], self.view["versions"], "test")
        self.reload()

    def form(self) -> dict[str, Any]:
        """The section's form as the page first fills it in: everything as it is."""
        roles = self.view["roles"]
        return {"tracks": [{key: track[key] for key in ("index", "name", "titles", "patterns", "needs_level", "industries")}
                           for track in roles["tracks"]],
                "roles_so_far": roles["roles_so_far"]["text"],
                **{key: list(roles[key]) for key in ("level_top", "level_mid", "exclude_titles")},
                "keywords": [list(row) for row in roles["keywords"]], "flags": [list(row) for row in roles["flags"]]}

    def track(self, form: dict[str, Any], name: str) -> dict[str, Any]:
        return next(t for t in form["tracks"] if t["name"] == name)

    def files(self) -> dict[str, bytes]:
        return {key: (self.root / path).read_bytes() for key, path in profile.FILES.items() if (self.root / path).exists()}

    def with_industries(self, line: str):
        """search.toml with `line` added to the Engineering leadership role type, as someone might write it by hand."""
        text = self.text("config").replace('name = "Engineering leadership"\n', f'name = "Engineering leadership"\n{line}\n')
        self.write("config", text)

    # ---- What the section shows ----

    def test_the_industries_to_pick_from_and_roles_so_far_are_shown(self):
        roles = self.view["roles"]
        self.assertEqual(roles["industry_names"], ["Robotics", "Medical devices", "Semiconductors"])
        self.assertEqual([t["industries"] for t in roles["tracks"]], [[], [], [], []])
        self.assertEqual(roles["roles_so_far"]["text"],
                         "principal firmware, robotics software, engineering manager and AI tooling roles.")
        self.assertEqual(roles["roles_so_far"]["more"], 0)

    def test_an_unchanged_form_leaves_every_file_byte_for_byte(self):
        self.with_industries('industries = ["Robotics", "medical devices"]  # by hand, one spelled wrong')
        before = self.files()
        result = self.draft({**self.form(), "test": "Director of Engineering"})
        self.assertEqual((result["changes"], result["count"]), ({}, 0))
        self.assertEqual(before, self.files())
        # The name no industry has is kept, since it wasn't changed here, but it's pointed out.
        self.assertEqual(result["notes"], ["“medical devices” isn't an industry under Settings › Cities and industries, "
                                           "which has “Medical devices”, so Engineering leadership takes no posting for it."])
        why = next(t for t in result["preview"]["test"]["tracks"] if t["name"] == "Engineering leadership")["why"]
        self.assertEqual(why, "only for postings in Robotics, medical devices")

    # ---- A role type's industries ----

    def test_industries_are_set_from_the_names_there_and_saved(self):
        form = self.form()
        self.track(form, "Engineering leadership")["industries"] = ["Robotics", "semiconductors"]
        result = self.draft(form)
        self.assertEqual(set(result["changes"]), {"config"})
        self.assertEqual(changed_lines(result), ['+industries = ["Robotics", "Semiconductors"]'])
        self.assertEqual(result["count"], 2)
        track = tomllib.loads(lf(result, "config"))["track"][2]
        self.assertEqual((track["name"], track["industries"]), ("Engineering leadership", ["Robotics", "Semiconductors"]))
        self.save(result)
        self.assertEqual(self.track(self.form(), "Engineering leadership")["industries"], ["Robotics", "Semiconductors"])
        self.assertEqual(self.draft(self.form())["changes"], {})

    def test_the_scorer_then_takes_the_role_type_only_in_those_industries(self):
        form = self.form()
        self.track(form, "Engineering leadership")["industries"] = ["Medical devices"]
        cfg = roles_section._with_scoring(tomllib.loads(lf(self.draft(form), "config")))
        self.assertIsNone(score.match_track("Director of Engineering", cfg, {"company": "Initech", "description": ""}))
        self.assertEqual(score.match_track("Director of Engineering", cfg, {"company": "Umbrella Instruments", "description": ""})[0],
                         "Engineering leadership")

    def test_an_industry_that_isnt_there_is_refused(self):
        form = self.form()
        self.track(form, "AI systems")["industries"] = ["Robotics", "Aerospace"]
        with self.assertRaises(ValueError) as caught:
            self.draft(form)
        self.assertIn("“Aerospace” isn't an industry under Settings › Cities and industries. Pick one of Robotics, "
                      "Medical devices, Semiconductors", str(caught.exception))
        for bad, message in (([3], "should be text"), (["Robo\ntics"], "line break"), ("Robotics", "should be a list")):
            self.track(form, "AI systems")["industries"] = bad
            with self.assertRaises(ValueError, msg=message) as caught:
                self.draft(form)
            self.assertIn(message, str(caught.exception))
        # With none under [[promote.industry]], there's nothing to pick, and the refusal says where to add one.
        text = self.text("config")
        self.write("config", text[:text.index("[[promote.industry]]")] + text[text.index("# Roles to pursue."):])
        self.assertEqual(self.view["roles"]["industry_names"], [])
        form = self.form()
        self.track(form, "AI systems")["industries"] = ["Robotics"]
        with self.assertRaises(ValueError) as caught:
            self.draft(form)
        self.assertIn("Add it there first", str(caught.exception))

    def test_industries_written_by_hand_change_a_name_at_a_time_and_keep_their_comment(self):
        self.with_industries('# Only where it counts.\nindustries = ["Robotics", "robots"]  # robots is a typo')
        form = self.form()
        lead = self.track(form, "Engineering leadership")
        self.assertEqual(lead["industries"], ["Robotics", "robots"])
        lead["industries"] = ["Robotics", "Medical devices"]  # The typo taken off, and an industry added.
        result = self.draft(form)
        self.assertEqual(changed_lines(result), ['-industries = ["Robotics", "robots"]  # robots is a typo',
                                                 '+industries = ["Robotics", "Medical devices"]  # robots is a typo'])
        self.assertIn('# Only where it counts.\nindustries = [', lf(result, "config"))
        self.assertEqual((result["count"], result["notes"][:-1]), (2, []))
        # Taking every one off takes the key off, so the role type takes postings in any industry.
        lead["industries"] = []
        config = lf(self.draft(form), "config")
        self.assertIn('name = "Engineering leadership"\n# Only where it counts.\ntitle = [', config)
        self.assertNotIn("industries", tomllib.loads(config)["track"][2])

    def test_a_form_without_industries_keeps_them(self):
        # As a page loaded before this change sends it.
        self.with_industries('industries = ["Robotics"]')
        form = self.form()
        for track in form["tracks"]:
            del track["industries"]
        self.track(form, "Engineering leadership")["needs_level"] = True
        result = self.draft(form)
        self.assertEqual(tomllib.loads(lf(result, "config"))["track"][2]["industries"], ["Robotics"])
        self.assertEqual(changed_lines(result), ["-needs_level = false", "+needs_level = true"])

    def test_a_new_role_type_can_be_limited_to_industries(self):
        form = self.form()
        form["tracks"].append({"index": None, "name": "Software", "titles": ["software engineer"], "patterns": [],
                               "needs_level": False, "industries": ["Robotics"]})
        config = lf(self.draft(form), "config")
        self.assertIn('[[track]]\nname = "Software"\ntitles = ["software engineer"]\nindustries = ["Robotics"]\n'
                      'needs_level = false\n', config)

    # ---- pyrite doctor ----

    def test_doctor_names_a_role_type_whose_industries_name_none_there_is(self):
        cfg = tomllib.loads(self.text("config"))
        self.assertEqual(score.unknown_industries(cfg), [])
        cfg["track"][0]["industries"] = ["Robotics", "robotics", "Aerospace"]
        cfg["track"][1]["industries"] = "Medical devices"  # One name written without the brackets reads as that name.
        self.assertEqual(score.unknown_industries(cfg), [("AI systems", "robotics", "Robotics"), ("AI systems", "Aerospace", None)])
        found = [todo for todo in support.WORKSPACE_TODOS(self.root, cfg) if "The role type" in todo["what"]]
        self.assertEqual([todo["what"] for todo in found], [
            "The role type AI systems in profile/search.toml is only for postings in “robotics”, but no "
            "[[promote.industry]] is called that, so it takes no posting for it.",
            "The role type AI systems in profile/search.toml is only for postings in “Aerospace”, but no "
            "[[promote.industry]] is called that, so it takes no posting for it."])
        self.assertEqual(found[0]["fix"], "Write it as “Robotics”: the names must match exactly, case and all.")
        self.assertIn("Roles you want", found[1]["fix"])
        self.assertEqual({todo["step"] for todo in found}, {"roles"})

    # ---- Roles so far ----

    def test_roles_so_far_is_edited_as_one_line_of_prose(self):
        result = self.draft({**self.form(), "roles_so_far": "staff firmware and robotics software roles, some AI tooling"})
        self.assertEqual(set(result["changes"]), {"run_notes"})
        self.assertEqual(changed_lines(result), [f"-{ROLES_SO_FAR.strip()}",
                                                 "+- **Roles so far:** staff firmware and robotics software roles, some AI tooling"])
        self.assertEqual(result["count"], 1)
        self.save(result)
        self.assertEqual(self.form()["roles_so_far"], "staff firmware and robotics software roles, some AI tooling")
        self.assertEqual(self.draft(self.form())["changes"], {})
        # Not kept in step with the role types: renaming one leaves it as you wrote it.
        form = self.form()
        self.track(form, "AI systems")["name"] = "Applied AI"
        self.assertIn("- **Roles so far:** staff firmware and robotics software roles, some AI tooling\n",
                      lf(self.draft(form), "run_notes"))

    def test_roles_so_far_emptied_keeps_its_label(self):
        result = self.draft({**self.form(), "roles_so_far": "  "})
        self.assertIn("\n- **Roles so far:**\n- **Model documents:**", lf(result, "run_notes"))
        with self.assertRaises(ValueError) as caught:
            self.draft({**self.form(), "roles_so_far": "two\nlines"})
        self.assertIn("line break", str(caught.exception))

    def test_roles_so_far_is_added_above_emphasis_by_track_when_it_isnt_there(self):
        self.write("run_notes", self.text("run_notes").replace(ROLES_SO_FAR, ""))
        self.assertEqual(self.view["roles"]["roles_so_far"], {"line": None, "text": "", "more": 0})
        self.assertEqual(self.draft(self.form())["changes"], {})
        result = self.draft({**self.form(), "roles_so_far": "firmware roles"})
        self.assertIn("`notes.md`.\n- **Roles so far:** firmware roles\n- **Emphasis by track:**\n", lf(result, "run_notes"))
        # A blank run-notes.md gets a heading too.
        self.write("run_notes", "")
        result = self.draft({**self.form(), "roles_so_far": "firmware roles"})
        self.assertEqual(result["changes"]["run_notes"], "# Run notes\n\n- **Roles so far:** firmware roles\n")

    def test_lines_under_roles_so_far_and_windows_line_endings_stay(self):
        text = self.text("run_notes").replace(ROLES_SO_FAR, ROLES_SO_FAR + "  - Mostly onsite.\n").replace("\n", "\r\n")
        self.write("run_notes", text)
        self.assertEqual(self.view["roles"]["roles_so_far"]["more"], 1)
        self.assertEqual(self.draft(self.form())["changes"], {})
        notes = self.draft({**self.form(), "roles_so_far": "firmware roles"})["changes"]["run_notes"]
        self.assertIn("\r\n- **Roles so far:** firmware roles\r\n  - Mostly onsite.\r\n", notes)
        self.assertEqual(notes.count("\n"), notes.count("\r\n"))

    def test_roles_so_far_follows_a_change_to_emphasis_in_the_same_save(self):
        form = self.form()
        form["tracks"] = [t for t in form["tracks"] if t["name"] != "Engineering leadership"]
        form["roles_so_far"] = "firmware and AI tooling roles"
        result = self.draft(form)
        notes = lf(result, "run_notes")
        self.assertIn("- **Roles so far:** firmware and AI tooling roles\n", notes)
        self.assertNotIn("*Engineering leadership:*", notes)
        self.assertEqual(result["count"], 3)  # the role type, its emphasis line, and Roles so far

    CLEARANCE, PHD, TRAVEL = ["Clearance", "security clearance", 15], ["PhD required", "\\bph\\.?d\\b", 10], ["Travel", "travel", 5]

    def with_flags(self, *ruled_out: str, rows=None):
        """search.toml with three flags, or the ones given, and these of them made dealbreakers."""
        text = roles_section._set_rows(self.text("config"), "flags", rows or [self.CLEARANCE, self.PHD, self.TRAVEL])
        self.write("config", roles_section.tomledit.set_value(text, "dealbreakers", "flags", list(ruled_out)))

    def flags_saved(self, rows) -> tuple[list[str], dict[str, Any]]:
        """The dealbreakers once these rows are saved, and what the save says."""
        result = self.draft({**self.form(), "flags": rows})
        self.save(result)
        return tomllib.loads(self.text("config"))["dealbreakers"]["flags"], result

    def test_a_flag_renamed_takes_its_dealbreaker_along(self):
        # #812: [dealbreakers] knows a flag by its label, so a new label turned the dealbreaker off without a word.
        a, b, c = self.CLEARANCE, self.PHD, self.TRAVEL
        renamed = lambda row, label: [label, *row[1:]]
        cases = {
            "renamed": ([a[0]], [renamed(a, "Needs clearance"), b, c], ["Needs clearance"]),
            "the last one renamed": ([c[0]], [a, b, renamed(c, "On the road")], ["On the road"]),
            "two labels swapped": ([a[0]], [renamed(a, b[0]), renamed(b, a[0]), c], [b[0]]),
            "two swapped, both ruled out": ([a[0], b[0]], [renamed(a, b[0]), renamed(b, a[0]), c], [a[0], b[0]]),
            "two patterns swapped": ([a[0]], [[a[0], b[1], 15], [b[0], a[1], 10], c], [a[0]]),
            "renamed after one taken off": ([c[0]], [b, renamed(c, "On the road")], ["On the road"]),
            "renamed with one added": ([b[0]], [a, renamed(b, "Doctorate"), c, ["Nights", "night shift", 5]], ["Doctorate"]),
            "its label and pattern both changed between two others": ([b[0]], [a, ["Doctorate", "doctoral", 10], c], ["Doctorate"]),
            "its pattern and points changed": ([a[0]], [["Clearance", "clearance", 3], b, c], ["Clearance"]),
            "another renamed": ([a[0]], [a, b, renamed(c, "On the road")], ["Clearance"]),
            "one of two called the same": (["Clearance"], None, ["Secret", "Clearance"]),
        }
        for name, (ruled_out, rows, want) in cases.items():
            with self.subTest(name):
                self.with_flags(*ruled_out, rows=None if rows else [a, ["Clearance", "polygraph", 15], c])
                saved, result = self.flags_saved(rows or [renamed(a, "Secret"), ["Clearance", "polygraph", 15], c])
                self.assertEqual(sorted(saved), sorted(want))
                self.assertFalse([note for note in result["notes"] if "dealbreaker" in note])
                self.assertEqual(dealbreakers.unknown_flags(tomllib.loads(self.text("config"))), [])

    def test_a_flag_taken_off_leaves_its_dealbreaker_and_says_so(self):
        a, c = self.CLEARANCE, self.TRAVEL
        for name, rows in (("taken off", [a, c]), ("the last taken off and another added", [a, c, ["Nights", "night shift", 5]])):
            with self.subTest(name):
                self.with_flags("PhD required")
                saved, result = self.flags_saved(rows)
                self.assertEqual(saved, ["PhD required"])
                self.assertEqual([note for note in result["notes"] if "dealbreaker" in note],
                                 ["“PhD required” is one of your dealbreakers, and no flag is called that now, so it holds nothing back. "
                                  "Settings › Dealbreakers has the flags you can tick."])

    def test_a_renamed_flag_leaves_the_rest_of_the_dealbreakers_as_they_were(self):
        self.with_flags("Clearance", "Travel")
        text = self.text("config").replace('flags = ["Clearance", "Travel"]', 'flags = [\n  "Clearance",  # never\n  "Travel",  # not now\n]')
        self.write("config", text)
        self.flags_saved([["Secret", *self.CLEARANCE[1:]], self.PHD, self.TRAVEL])
        self.assertIn('"Travel",  # not now', self.text("config"))
        before, after = (tomllib.loads(each)["dealbreakers"] for each in (text, self.text("config")))
        self.assertEqual({**before, "flags": ["Travel", "Secret"]}, after)


class Skills(Roles):
    """Skills you'd like to use, in plain words as titles and places are: each adds points to a posting that names it."""

    def test_a_skill_in_plain_words_is_a_row_of_points(self):
        result = self.draft({"skills": ["Kubernetes", "C++", "data pipelines"]})
        rows = tomllib.loads(result["changes"]["config"])["scoring"]["keywords"]
        added = rows[len(self.view["roles"]["keywords"]):]
        self.assertEqual(added, [[score.plain_pattern("Kubernetes"), roles_section.SKILL_POINTS], [score.plain_pattern("C++"), roles_section.SKILL_POINTS],
                                 [score.plain_pattern("data pipelines"), roles_section.SKILL_POINTS]])
        self.assertEqual(result["count"], 3)

    def test_each_skill_is_named_back_in_plain_words(self):
        self.save(self.draft({"skills": ["Kubernetes", "data pipelines"]}))
        named = {skill["name"] for skill in self.view["roles"]["skills"]}
        self.assertLessEqual({"Kubernetes", "data pipelines"}, named)
        # A pattern written by hand has no plain name, and stays under Advanced.
        self.assertTrue(all(skill["pattern"] for skill in self.view["roles"]["skills"]))
        hand = [row[0] for row in self.view["roles"]["keywords"] if row[0] not in {s["pattern"] for s in self.view["roles"]["skills"]}]
        self.assertTrue(hand)

    def test_a_skill_already_there_isnt_added_twice(self):
        self.save(self.draft({"skills": ["Kubernetes"]}))
        self.assertEqual(self.draft({"skills": ["kubernetes", "Kubernetes"]})["changes"], {})

    def test_a_skill_with_no_words_is_refused(self):
        with self.assertRaises(ValueError):
            self.draft({"skills": ["--"]})

    def test_a_posting_that_names_a_skill_scores_its_points(self):
        self.save(self.draft({"skills": ["Kubernetes"]}))
        row = next(r for r in tomllib.loads(self.text("config"))["scoring"]["keywords"] if r[0] == score.plain_pattern("Kubernetes"))
        self.assertTrue(re.search(row[0], "We run kubernetes everywhere.", re.I))
        self.assertIsNone(re.search(row[0], "We run Kubernetesish servers.", re.I))

if __name__ == "__main__":
    unittest.main()


class RolesForm(support.ProfileSection):
    """Roles you want, drafted from the example's profile as the page sends it."""

    def track(self, form: dict[str, Any], name: str) -> dict[str, Any]:
        return next(t for t in form["tracks"] if t["name"] == name)

    def test_role_types_are_read_with_their_patterns(self):
        roles = self.view["roles"]
        self.assertEqual([t["name"] for t in roles["tracks"]], ["AI systems", "Embedded, controls and simulation",
                                                                 "Engineering leadership", "Technical program and product"])
        lead = roles["tracks"][2]
        self.assertEqual((lead["titles"], len(lead["patterns"]), lead["needs_level"]), ([], 3, False))
        self.assertIn("junior", roles["exclude_titles"])
        self.assertNotIn("Until it's built", next(s for s in profile.STEPS if s["id"] == "roles")["meanwhile"])
        self.assertIn(b'src="/static/profile/roles.js"', server.page())

    def test_an_unchanged_roles_form_leaves_every_file_byte_for_byte(self):
        before = {key: (self.root / path).read_bytes() for key, path in profile.FILES.items() if (self.root / path).exists()}
        result = self.draft("roles", {**self.roles_form(), "test": "Staff Firmware Engineer"})
        self.assertEqual((result["changes"], result["count"], result["notes"]), ({}, 0, []))
        self.assertEqual(result["preview"]["test"]["track"], "Embedded, controls and simulation")
        self.assertEqual(before, {key: (self.root / path).read_bytes() for key, path in profile.FILES.items()
                                  if (self.root / path).exists()})

    def test_a_new_role_type_is_written_with_plain_titles_and_comments_stay(self):
        form = self.roles_form()
        form["tracks"].append({"index": None, "name": "Data platform", "titles": ["data engineer", "Analytics Engineer"],
                               "patterns": [], "needs_level": True})
        result = self.draft("roles", {**form, "test": "Staff Data Engineer"})
        config = lf(result, "config")
        self.assertIn('[[track]]\nname = "Data platform"\ntitles = ["data engineer", "Analytics Engineer"]\nneeds_level = true\n\n[scoring]', config)
        before = profile.read("config").replace("\r\n", "\n")
        # Every other line, the comments and the hand-written patterns among them, is as it was.
        self.assertEqual(config.replace('\n[[track]]\nname = "Data platform"\ntitles = ["data engineer", "Analytics Engineer"]\nneeds_level = true\n', ""), before)
        self.assertEqual((set(result["changes"]), result["count"]), ({"config"}, 1))
        self.assertEqual(result["preview"]["test"]["track"], "Data platform")
        self.assertEqual(result["code"], [])
        self.save(result)
        added = self.track(self.roles_form(), "Data platform")
        self.assertEqual((added["titles"], added["patterns"]), (["data engineer", "Analytics Engineer"], []))
        self.assertEqual(self.draft("roles", self.roles_form())["changes"], {})

    def test_a_plain_title_goes_beside_the_patterns_which_stay(self):
        form = self.roles_form()
        lead = self.track(form, "Engineering leadership")
        lead["titles"].append("chief technology officer")
        result = self.draft("roles", form)
        config = tomllib.loads(lf(result, "config"))
        track = next(t for t in config["track"] if t["name"] == "Engineering leadership")
        self.assertEqual(track["titles"], ["chief technology officer"])
        self.assertEqual(track["title"], tomllib.loads(profile.read("config"))["track"][2]["title"])
        self.assertEqual(set(result["changes"]), {"config"})
        diff = [line for d in result["diffs"] for line in d["lines"] if line[:1] in "+-"]
        self.assertEqual(diff, ['+titles = ["chief technology officer"]'])

    def test_a_role_type_taken_off_takes_its_emphasis_and_others_stay(self):
        form = self.roles_form()
        form["tracks"] = [t for t in form["tracks"] if t["name"] != "Engineering leadership"]
        result = self.draft("roles", form)
        config = lf(result, "config")
        self.assertNotIn("Engineering leadership", config)
        before = profile.read("config").replace("\r\n", "\n")
        for track in tomllib.loads(before)["track"]:
            if track["name"] != "Engineering leadership":
                self.assertIn(f'name = "{track["name"]}"', config)
        self.assertIn("# Roles to pursue.", config)
        self.assertNotIn("Engineering leadership", lf(result, "run_notes"))
        self.assertIn("*Technical program and product:*", lf(result, "run_notes"))
        self.assertEqual(result["count"], 2)

    def test_renaming_and_reordering_follow_through_to_run_notes(self):
        form = self.roles_form()
        form["tracks"].reverse()
        self.track(form, "AI systems")["name"] = "Applied AI"
        result = self.draft("roles", form)
        config = tomllib.loads(lf(result, "config"))
        self.assertEqual([t["name"] for t in config["track"]], ["Technical program and product", "Engineering leadership",
                                                                 "Embedded, controls and simulation", "Applied AI"])
        self.assertIn("  - *Applied AI:* the coding-agent workflow", lf(result, "run_notes"))
        self.assertEqual(result["count"], 3)  # the order, the rename, and its emphasis line

    def test_comments_inside_a_role_type_survive_editing_it(self):
        text = profile.read("config").replace("\r\n", "\n").replace('name = "AI systems"\n', 'name = "AI systems"  # the main one\n# Kept narrow on purpose.\n')
        (self.root / "profile" / "search.toml").write_bytes(text.encode())
        self.view = {**profile.view(), **steps.view()}
        form = self.roles_form()
        ai = self.track(form, "AI systems")
        ai["needs_level"] = False
        ai["patterns"] = ai["patterns"][:1]
        result = self.draft("roles", form)
        config = lf(result, "config")
        self.assertIn('name = "AI systems"  # the main one\n# Kept narrow on purpose.\ntitle = [', config)
        self.assertEqual(len(tomllib.loads(config)["track"][0]["title"]), 1)
        self.assertFalse(tomllib.loads(config)["track"][0]["needs_level"])

    def test_windows_line_endings_are_kept(self):
        text = profile.read("config").replace("\r\n", "\n").replace("\n", "\r\n")
        (self.root / "profile" / "search.toml").write_bytes(text.encode())
        self.view = {**profile.view(), **steps.view()}
        self.assertEqual(self.draft("roles", self.roles_form())["changes"], {})
        form = self.roles_form()
        form["tracks"].insert(0, {"index": None, "name": "Data platform", "titles": ["data engineer"], "patterns": [],
                                  "needs_level": False})
        form["exclude_titles"].append("trainee")
        config = self.draft("roles", form)["changes"]["config"]
        self.assertEqual(config.count("\n"), config.count("\r\n"))
        self.assertEqual(tomllib.loads(config)["track"][0]["name"], "Data platform")

    def test_title_lists_change_a_word_at_a_time(self):
        form = self.roles_form()
        form["exclude_titles"].remove("payments?")
        form["exclude_titles"].append("trainee")
        form["level_mid"].append("experienced")
        result = self.draft("roles", form)
        diff = [line for d in result["diffs"] for line in d["lines"] if line[:1] in "+-"]
        self.assertIn("+  'trainee',", diff)
        self.assertIn("+level_mid = ['senior', 'sr', 'lead', 'experienced']", diff)
        self.assertEqual(result["count"], 3)
        self.assertNotIn("payments?", tomllib.loads(lf(result, "config"))["scoring"]["exclude_titles"])

    def test_skill_points_and_flags_are_written_a_row_to_a_line(self):
        form = self.roles_form()
        form["keywords"][0][1] = "8"
        form["flags"].append(["Travel", "travel (up to )?\\d+%", 5])
        result = self.draft("roles", form)
        scoring = tomllib.loads(lf(result, "config"))["scoring"]
        self.assertEqual(scoring["keywords"][0], ["embedded", 8])
        self.assertEqual(scoring["flags"][-1], ["Travel", "travel (up to )?\\d+%", 5])
        self.assertIn("keywords = [\n  ['embedded', 8],\n  ['firmware', 6],\n", lf(result, "config"))
        self.assertEqual(result["count"], 3)

    def test_what_the_filters_would_never_take_is_pointed_out(self):
        form = self.roles_form()
        self.track(form, "Technical program and product")["titles"] += ["sales engineer", "software program manager"]
        result = self.draft("roles", form)
        notes = result["notes"]
        # A title Never these titles drops comes with the pattern, which the page offers to take off there and then.
        self.assertEqual(result["preview"]["blocked"],
                         [{"title": "sales engineer", "pattern": "sales", "track": "Technical program and product"}])
        self.assertTrue(any(note.startswith("Engineering leadership takes “software program manager” first") for note in notes), notes)
        # What a save does to the prospects is said under Your prospects, and only with some to rescore (#690).
        self.assertFalse([note for note in notes if "escore" in note], notes)

    def test_trying_a_title_takes_a_plain_title_as_one_or_many(self):
        cfg = {"track": [{"name": "Nursing", "titles": ["registered nurse"]}, {"name": "Teaching", "titles": ["teacher"]}]}
        for title, name, plain in (("Registered Nurses - ICU", "Nursing", "registered nurse"), ("Teachers - Secondary Math", "Teaching", "teacher")):
            with self.subTest(title):
                tried = roles_section.try_title(title, cfg)
                self.assertEqual((tried["track"], [(one["name"], one["plain"]) for one in tried["tracks"]]), (name, [(name, plain)]))

    def test_trying_a_title_says_why(self):
        tried = roles_section.try_title("Data Engineer", tomllib.loads(profile.read("config")))
        self.assertEqual((tried["track"], tried["tracks"]), (None, []))
        form = self.roles_form()
        form["tracks"].append({"index": None, "name": "Data platform", "titles": ["data engineer"], "patterns": [],
                               "needs_level": True})
        tried = self.draft("roles", {**form, "test": "Data Engineer"})["preview"]["test"]
        self.assertIsNone(tried["track"])
        self.assertEqual(tried["tracks"], [{"name": "Data platform", "plain": "data engineer", "pattern": None,
                                            "why": "it has no senior word, which this role type needs outside your area"}])
        self.assertEqual(tried["near"], "Data platform")
        tried = self.draft("roles", {**form, "test": "Senior Sales Engineer"})["preview"]["test"]
        self.assertEqual((tried["track"], tried["excluded"], tried["level"]), (None, "sales", "mid"))

    def test_a_new_workspace_with_no_role_types_opens_roles_without_an_error(self):
        # Opening the section drafts the form as it is to preview the prospects, so having none yet isn't refused.
        blank = workspace.blank_config((EXAMPLE_PROFILE / "search.toml").read_text(encoding="utf-8"), "Sam Doe")
        profile.write({"config": blank}, self.view["versions"], "test")
        self.view = {**profile.view(), **steps.view()}
        self.assertEqual(self.view["roles"]["tracks"], [])
        result = self.draft("roles", self.roles_form())
        self.assertEqual((result["changes"], result["count"]), ({}, 0))

    def test_bad_roles_are_refused(self):
        def tracks(**change):
            form = self.roles_form()
            form["tracks"][0].update(change)
            return form
        new = {"index": None, "name": "Data platform", "titles": ["data engineer"], "patterns": [], "needs_level": False}
        for form, message in (
            (tracks(name=" "), "needs a name"),
            (tracks(name="Engineering Leadership"), "two role types"),
            (tracks(titles=[], patterns=[]), "at least one job title"),
            (tracks(patterns=["(unclosed"]), "isn't a pattern"),
            (tracks(patterns=[".*"]), "any title at all"),
            (tracks(titles=["--"]), "no words"),
            (tracks(name="AI *systems*"), "formatting"),
            (tracks(index=9), "Reload"),
            ({**self.roles_form(), "tracks": []}, "at least one role type"),
            ({**self.roles_form(), "tracks": [new, {**new, "name": "Other"}, {**self.roles_form()["tracks"][0], "index": 0},
                                              {**self.roles_form()["tracks"][0], "index": 0, "name": "Again"}]}, "Reload"),
            ({**self.roles_form(), "exclude_titles": ["\\w*"]}, "any title at all"),
            ({**self.roles_form(), "keywords": [["rust", 500]]}, "from 0 to 100"),
            ({**self.roles_form(), "keywords": [["rust", "lots"]]}, "whole number"),
            ({**self.roles_form(), "flags": [["", "travel", 5]]}, "needs a label"),
            ({**self.roles_form(), "tracks": "AI"}, "should be a list"),
        ):
            with self.assertRaises(ValueError, msg=message) as caught:
                self.draft("roles", form)
            self.assertIn(message, str(caught.exception))
        # A new row added and left blank is no change, not a refusal.
        form = self.roles_form()
        form["tracks"].append({"index": None, "name": "", "titles": [], "patterns": [], "needs_level": False})
        form["keywords"].append(["", ""])
        self.assertEqual(self.draft("roles", form)["changes"], {})

    def prospects(self) -> Path:
        """A database of prospects at the workspace's own path, for the preview to read."""
        path = self.root / "data" / "pyrite.db"
        patcher = mock.patch.object(store, "DB_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        conn = store.connect(path)
        ts = store.now()
        jobs = [("greenhouse:a", "1", "Initech", "Firmware Engineering Manager", "Middleton, WI", "", 70),
                ("greenhouse:a", "2", "Initech", "Director of Software Engineering", "Madison, WI", "", 60),
                ("greenhouse:b", "3", "Hooli", "Principal Embedded Software Engineer", "Remote - US", "", 77),
                ("greenhouse:b", "4", "Hooli", "Senior Engineering Manager, Platform", "Madison, WI", "Call back", 66),
                ("manual", "5", "Globex", "Director of Engineering", "Madison, WI", "", 50)]
        for key, source_id, company, title, place, notes, points in jobs:
            conn.execute("INSERT INTO jobs (source_key, source_id, company, title, location, description, first_seen, "
                         "last_seen, status, status_changed_at, score, track, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?, ?, ?)",
                         (key, source_id, company, title, place, "Firmware and controls for robots, in C++.", ts, ts, ts,
                          points, "Engineering leadership", notes))
        conn.commit()
        conn.close()
        return path

    def test_the_preview_scores_the_prospects_as_a_rescore_would(self):
        config = profile.read("config").replace("# nearby_any_title = true", "nearby_any_title = false")
        (self.root / "profile" / "search.toml").write_text(config, encoding="utf-8", newline="")
        self.load()
        path = self.prospects()
        self.assertEqual(self.draft("roles", self.roles_form())["preview"]["prospects"]["total"], 4)
        form = self.roles_form()
        form["tracks"] = [t for t in form["tracks"] if t["name"] != "Engineering leadership"]
        before = path.read_bytes()
        prospects = self.draft("roles", form)["preview"]["prospects"]
        self.assertEqual((prospects["total"], prospects["kept"], prospects["held"]), (4, 2, 1))
        self.assertEqual({(j["title"], j["held"]) for j in prospects["dropped"]},
                         {("Director of Software Engineering", False), ("Senior Engineering Manager, Platform", True)})
        self.assertTrue(all(j["why"] == "no role type takes its title" for j in prospects["dropped"]))
        self.assertFalse(any(j["already"] for j in prospects["dropped"]))
        # The stored scores aren't what these settings give, but the change is judged against the settings as they are,
        # so it moves no score of its own.
        self.assertEqual(prospects["moved"], [])
        changed = self.roles_form()
        changed["keywords"][1][1] = 0  # firmware
        moved = self.draft("roles", changed)["preview"]["prospects"]["moved"]
        self.assertEqual(len(moved), 4)
        self.assertTrue(all(j["after"] == j["before"] - 6 for j in moved), moved)
        self.assertEqual(path.read_bytes(), before)  # Read only: a draft changes nothing.
        # The same as `pyrite rescore` makes of them.
        with mock.patch.object(store, "ROOT", self.root):
            conn = store.connect(path)
            try:
                cfg = tomllib.loads(lf(self.draft("roles", form), "config"))
                done = discover.rescore(conn, {**support.CFG, "track": cfg["track"], "location": cfg["location"]})
            finally:
                conn.close()
        self.assertEqual((done["kept"], done["dropped"], done["held"]), (3, 1, 1))  # kept counts the one you added

    def test_a_preview_without_prospects_says_so(self):
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "none.db"):
            form = self.roles_form()
            form["exclude_titles"].append("trainee")
            prospects = self.draft("roles", form)["preview"]["prospects"]
        self.assertEqual((prospects["total"], prospects["changed"]), (0, True))
        self.assertFalse((self.root / "data" / "none.db").exists())


class TitleGroups(support.ProfileSection):
    """Never these titles, offered in groups to tick, and a title the filters would drop offered with the pattern to
    take off (#214)."""

    UNRELATED = ("Senior Software Engineer", "Data Engineer", "Internal Tools Engineer", "Product Manager",
                 "Staff Firmware Engineer", "Linux Driver Engineer", "Server Platform Engineer", "Clinical Data Engineer",
                 "Hosting Engineer", "Director of Engineering", "Site Reliability Engineer", "Data Warehouse Engineer",
                 "Data Engineer, Retail Analytics", "Software Development Engineer, Pharmacy", "ML Engineer, Dental Imaging",
                 "Marketing Data Engineer", "Software Engineer, Customer Success Platform", "Courier Platform Backend Engineer",
                 "Senior Data Warehouse Developer", "Backend Engineer, Teaching Tools", "Payments Engineer, Sales Platform")

    def test_each_group_is_offered_with_whether_its_all_there(self):
        groups = self.view["roles"]["title_groups"]
        labels = [group["label"] for group in groups]
        self.assertIn("Not sales or marketing", labels)
        self.assertIn("Not healthcare", labels)
        for group in groups:
            self.assertEqual(group["on"], all(p in self.view["roles"]["exclude_titles"] for p in group["patterns"]), group)
        # A blank workspace starts with the internships group, so it shows as ticked.
        interns = next(group for group in groups if group["id"] == "interns")
        self.assertEqual(interns["patterns"], workspace.BLANK_SET[0][2])

    def test_each_groups_patterns_catch_its_titles_and_nothing_unrelated(self):
        for group in roles_section.TITLE_GROUPS:
            for title in group["examples"]:
                self.assertTrue(roles_section.try_title(title, {"scoring": {"exclude_titles": group["patterns"]}})["excluded"],
                                (group["id"], title))
            for title in self.UNRELATED:
                self.assertIsNone(roles_section.try_title(title, {"scoring": {"exclude_titles": group["patterns"]}})["excluded"],
                                  (group["id"], title))

    def test_plurals_are_caught_too(self):
        for title in ("Registered Nurses", "Cashiers", "Truck Drivers", "Line Cooks", "Salesperson", "Teachers"):
            caught = [g["id"] for g in roles_section.TITLE_GROUPS
                      if roles_section.try_title(title, {"scoring": {"exclude_titles": g["patterns"]}})["excluded"]]
            self.assertTrue(caught, title)

    def test_a_word_added_to_the_list_names_a_title_you_already_want_that_it_drops(self):
        form = self.roles_form()
        form["tracks"][0]["titles"].append("robot barista")
        self.save(self.draft("roles", form))
        form = self.roles_form()
        form["exclude_titles"].append("barista")
        self.assertEqual(self.draft("roles", form)["preview"]["blocked"],
                         [{"title": "robot barista", "pattern": "barista", "track": form["tracks"][0]["name"]}])

    def test_ticking_a_group_writes_its_patterns_and_they_save(self):
        group = next(g for g in self.view["roles"]["title_groups"] if g["id"] == "healthcare")
        self.assertFalse(group["on"])
        form = self.roles_form()
        form["exclude_titles"] += [p for p in group["patterns"] if p not in form["exclude_titles"]]
        self.save(self.draft("roles", form))
        group = next(g for g in self.view["roles"]["title_groups"] if g["id"] == "healthcare")
        self.assertTrue(group["on"])

    def test_a_new_title_the_filters_drop_names_the_pattern_to_take_off(self):
        form = self.roles_form()
        form["exclude_titles"].append("barista")
        form["tracks"][0]["titles"].append("robot barista")
        preview = self.draft("roles", form)["preview"]
        self.assertEqual(preview["blocked"], [{"title": "robot barista", "pattern": "barista", "track": form["tracks"][0]["name"]}])
        form["exclude_titles"].remove("barista")
        self.assertEqual(self.draft("roles", form)["preview"]["blocked"], [])


class LeftOut(support.ProfileSection):
    """A sample of the titles the filters leave out, and which a change would let in (#215)."""

    def setUp(self):
        super().setUp()
        path = self.root / "data" / "pyrite.db"
        path.parent.mkdir()
        patcher = mock.patch.object(store, "DB_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        with closing(store.connect(path)) as conn:
            for sid, title, reason in (("1", "Head Gardener", "title"), ("2", "Pastry Chef", "title"),
                                       ("3", "Principal Firmware Engineer", "location")):
                conn.execute("INSERT INTO rejected (source_key, source_id, reason, ts, company, title, location, workplace) "
                             "VALUES ('greenhouse:acme', ?, ?, ?, 'Acme', ?, 'Madison, WI', '')", (sid, reason, store.now(), title))
            conn.commit()

    def test_the_titles_left_out_are_sampled_and_a_new_title_says_what_it_lets_in(self):
        left = self.draft("roles", self.roles_form())["preview"]["left_out"]
        self.assertEqual((left["total"], left["let_in_count"]), (2, 0))
        self.assertEqual(sorted(row["title"] for row in left["sample"]), ["Head Gardener", "Pastry Chef"])
        form = self.roles_form()
        form["tracks"].append({"index": None, "name": "Gardens", "titles": ["gardener"], "patterns": [],
                               "needs_level": False})
        left = self.draft("roles", form)["preview"]["left_out"]
        self.assertEqual([(row["company"], row["title"]) for row in left["let_in"]], [("Acme", "Head Gardener")])

    def test_without_a_database_there_is_no_sample(self):
        with mock.patch.object(store, "DB_PATH", self.root / "data" / "none.db"):
            self.assertIsNone(self.draft("roles", self.roles_form())["preview"]["left_out"])


class ScoreLimits(support.ProfileSection):
    """min_score and tailor_min_score under [run], set in Roles you want rather than only in the file (#181)."""

    def test_the_limits_are_shown_and_an_unchanged_pair_writes_nothing(self):
        roles = self.view["roles"]
        self.assertEqual((roles["min_score"], roles["tailor_min_score"]), (40, 55))
        result = self.draft("roles", {**self.roles_form(), "min_score": 40, "tailor_min_score": 55})
        self.assertEqual((result["changes"], result["count"]), ({}, 0))

    def test_each_limit_changes_its_own_line_and_keeps_its_comment(self):
        result = self.draft("roles", {**self.roles_form(), "min_score": 30, "tailor_min_score": 45})
        config = lf(result, "config")
        self.assertIn("min_score = 30       # below this a posting isn't stored at all\n", config)
        self.assertIn("\ntailor_min_score = 45\n", config)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["code"], [])
        run = tomllib.loads(config)["run"]
        self.assertEqual((run["min_score"], run["tailor_min_score"]), (30, 45))

    def test_a_lower_limit_shows_in_the_prospects_preview(self):
        # The preview judges the prospects with the drafted limit, as a rescore would.
        result = self.draft("roles", {**self.roles_form(), "min_score": 5})
        self.assertTrue(result["preview"]["prospects"]["changed"])

    def test_a_limit_that_isnt_a_whole_number_from_0_to_100_is_refused(self):
        for bad in (-1, 101, "forty", True, 4.5, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.draft("roles", {**self.roles_form(), "min_score": bad})

    def test_a_limit_the_file_holds_as_written_is_sent_back_without_a_refusal(self):
        # search.toml may hold a limit the field wouldn't take, such as 40.5. Sent back unchanged, it isn't refused, or
        # nothing in the section could be drafted until it was changed.
        (self.root / "profile" / "search.toml").write_text(profile.read("config").replace("min_score = 40 ", "min_score = 40.5 ", 1),
                                                           encoding="utf-8", newline="")
        self.load()
        result = self.draft("roles", {**self.roles_form(), "min_score": 40.5, "tailor_min_score": 55})
        self.assertEqual(result["changes"], {})
        with self.assertRaises(ValueError):
            self.draft("roles", {**self.roles_form(), "min_score": 41.5})

    def test_the_limit_for_a_job_you_d_move_for_can_be_set_and_put_back(self):
        self.assertIsNone(self.view["roles"]["relocate_min_score"])
        self.assertEqual(self.draft("roles", {**self.roles_form(), "relocate_min_score": None})["changes"], {})
        result = self.draft("roles", {**self.roles_form(), "relocate_min_score": 70})
        self.assertEqual((tomllib.loads(lf(result, "config"))["run"]["relocate_min_score"], result["count"]), (70, 1))
        self.save(result)
        self.assertEqual(self.view["roles"]["relocate_min_score"], 70)
        result = self.draft("roles", {**self.roles_form(), "relocate_min_score": None})
        self.assertNotIn("relocate_min_score", tomllib.loads(lf(result, "config"))["run"])
        with self.assertRaises(ValueError):
            self.draft("roles", {**self.roles_form(), "relocate_min_score": 101})

    def test_a_role_type_can_be_for_your_area_only(self):
        form = self.roles_form()
        self.assertFalse(any(track["local_only"] for track in form["tracks"]))
        form["tracks"].append({"index": None, "name": "Data near home", "titles": ["data engineer"], "patterns": [],
                               "needs_level": False, "local_only": True})
        result = self.draft("roles", {**form, "test": "Data Engineer"})
        tracks = tomllib.loads(lf(result, "config"))["track"]
        self.assertIs(tracks[-1]["local_only"], True)
        self.assertFalse(any("local_only" in track for track in tracks[:-1]))
        tried = result["preview"]["test"]
        self.assertEqual((tried["track"], tried["near"]), (None, "Data near home"))
        self.assertEqual(tried["tracks"][0]["why"], "only for postings in your area")
        self.save(result)
        form = self.roles_form()
        self.assertTrue(form["tracks"][-1]["local_only"])
        # A form that doesn't send it leaves it as it is, and taking it off takes the line out.
        kept = [{key: value for key, value in track.items() if key != "local_only"} for track in form["tracks"]]
        self.assertEqual(self.draft("roles", {**form, "tracks": kept})["changes"], {})
        form["tracks"][-1]["local_only"] = False
        self.assertNotIn("local_only", tomllib.loads(lf(self.draft("roles", form), "config"))["track"][-1])

    def test_a_draft_limit_under_the_keep_limit_is_pointed_out(self):
        notes = self.draft("roles", {**self.roles_form(), "min_score": 50, "tailor_min_score": 45})["notes"]
        self.assertTrue(any("under the 50 a board check keeps" in note for note in notes), notes)
