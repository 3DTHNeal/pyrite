"""Achievements: facts a line at a time, the builder that words one, and the wording rules."""

import re
import tomllib

import support  # Points Pyrite at a throwaway workspace before it loads.

from pyrite.sections import achievements as achievements_section

lf = support.lf


class Achievements(support.ProfileSection):
    """Achievements, drafted from the example's profile as the page sends it."""

    def fact_sections(self):
        return [{"line": s["line"], "title": s["title"],
                 "items": [{"line": i["line"], "text": i["text"]} for i in s["items"] if i["level"] == 0]}
                for s in self.view["sections"] if s["kind"] == "facts"]

    def test_facts_change_one_line_at_a_time(self):
        sections = self.fact_sections()
        sections[0]["items"][1]["text"] = "Cut motion-controller boot time from 42 s to 9 s on the production fleet"
        del sections[1]["items"][2]
        sections[1]["items"].insert(0, {"line": None, "text": "Mentored 3 interns"})
        result = self.draft("achievements", {"sections": sections})
        facts = lf(result, "facts")
        self.assertIn("- Cut motion-controller boot time from 42 s to 9 s on the production fleet\n", facts)
        self.assertIn("## Leadership\n- Mentored 3 interns\n- Managed a team of 7", facts)
        self.assertNotIn("Software lead on 3 robot launches", facts)
        self.assertEqual(result["count"], 3)
        self.assertEqual(set(result["changes"]), {"facts"})

    def test_a_new_section_goes_before_the_ones_that_approve_nothing(self):
        sections = [*self.fact_sections(), {"line": None, "title": "Patents", "items": [{"line": None, "text": "US 1,234,567"}]}]
        facts = lf(self.draft("achievements", {"sections": sections}), "facts")
        self.assertLess(facts.index("## Patents\n- US 1,234,567\n"), facts.index("## Do not use"))

    def test_sections_that_would_read_as_something_else_are_refused(self):
        for title, message in (("Do not use either", "may not claim"), ("Timeline 2", "timeline section"),
                               ("Leadership", "already")):
            sections = [*self.fact_sections(), {"line": None, "title": title, "items": [{"line": None, "text": "x"}]}]
            with self.assertRaises(ValueError) as caught:
                self.draft("achievements", {"sections": sections})
            self.assertIn(message, str(caught.exception))

    def test_a_fact_that_would_open_or_close_a_comment_is_refused(self):
        # A comment left open hides every line after it, the "Do not use" section among them (#886).
        for mark in ("<!--", "-->"):
            for where in ("a new fact", "a changed fact", "a title", "a new section"):
                with self.subTest(mark=mark, where=where):
                    sections = self.fact_sections()
                    if where == "a new fact":
                        sections[0]["items"].append({"line": None, "text": f"Led the bench {mark} later"})
                    elif where == "a changed fact":
                        sections[0]["items"][0]["text"] += f" {mark}"
                    elif where == "a title":
                        sections[0]["title"] += f" {mark}"
                    else:
                        sections.append({"line": None, "title": f"Patents {mark}", "items": [{"line": None, "text": "US 1,234,567"}]})
                    with self.assertRaisesRegex(ValueError, "<!--"):
                        self.draft("achievements", {"sections": sections})

    def test_a_fact_naming_a_blocked_term_is_noted(self):
        sections = self.fact_sections()
        sections[0]["items"].append({"line": None, "text": "Brought up the SkyLift 900 drive"})
        notes = self.draft("achievements", {"sections": sections})["notes"]
        self.assertTrue(any("Never mention" in note for note in notes), notes)

    def test_a_line_from_a_blocked_draft_says_which_fact_it_disagrees_with(self):
        for text, facts in (("Hired 9 engineers", ["Hired 4 engineers; 2 promoted"]), ("Hired 4 engineers", []),
                            ("Cut test time 60%", []), ("Hired 9 engineers and cut motion-controller boot time from 42 s to 5 s",
                                                        ["Hired 4 engineers; 2 promoted", "Cut motion-controller boot time from 42 s to 9 s"])):
            with self.subTest(text=text):
                sections = self.fact_sections()
                sections[1]["items"].append({"line": None, "text": text, "blocked": True})
                self.assertEqual(self.draft("achievements", {"sections": sections})["preview"]["clashes"],
                                 [{"text": text, "facts": facts}] if facts else [])
        # A fact you add yourself isn't asked about, nor is one the save takes off.
        sections = self.fact_sections()
        sections[1]["items"].append({"line": None, "text": "Hired 9 engineers"})
        self.assertEqual(self.draft("achievements", {"sections": sections})["preview"]["clashes"], [])
        sections[1]["items"] = [item for item in sections[1]["items"] if not item["text"].startswith("Hired 4")]
        sections[1]["items"][-1]["blocked"] = True
        self.assertEqual(self.draft("achievements", {"sections": sections})["preview"]["clashes"], [])

    def test_the_builder_writes_one_line_and_its_wording_rule(self):
        built = achievements_section.compose({"did": "Cut nightly regression time", "before": "6 hours", "after": "50 minutes",
                               "where": "on the shared CI farm", "role": "Senior Firmware Engineer"})
        self.assertEqual(built["text"], "Cut nightly regression time from 6 hours to 50 minutes on the shared CI farm")
        self.assertEqual(built["flags"], [])
        sections = self.fact_sections()
        sections[0]["items"].append({"line": None, "text": built["text"]})
        result = self.draft("achievements", {"sections": sections, "wording": [{"keep": built["where"], "fact": built["text"]}]})
        notes = lf(result, "run_notes")
        self.assertIn('in a pilot of 8 engineers".\n  - Keep “on the shared CI farm” with “Cut nightly regression time', notes)
        self.save(result)
        self.assertEqual(len(self.view["wording"]), 2)

    def test_the_builder_flags_what_reads_badly(self):
        flags = achievements_section.compose({"did": "Helped significantly", "after": "30%", "role": "Senior Firmware Engineer"})["flags"]
        self.assertEqual(len(flags), 2, flags)
        flags = achievements_section.compose({"did": "Managed the bench", "after": "212 tests", "role": "Senior Firmware Engineer"})["flags"]
        self.assertTrue(any("management title" in flag for flag in flags), flags)
        self.assertEqual(achievements_section.compose({"did": "Led 3 launches", "role": "Firmware Engineering Manager"})["flags"], [])

    def test_wording_rules_start_run_notes_when_there_are_none(self):
        self.assertEqual(achievements_section._add_wording("", ["Keep “x” with “y”."]), "# Run notes\n\n- **Wording:**\n  - Keep “x” with “y”.\n")
        self.assertIn("\n- **Wording:**\n  - r\n", achievements_section._add_wording("# Run notes\n\n- **Who:** me\n", ["r"]))


class FactIds(support.ProfileSection):
    """A fact's id ({#id} at the end of its line) is what a draft cites it by (#210): the editor keeps it out of the
    wording, keeps it through an edit, and can give every fact one."""

    def with_ids(self, pairs):
        path = self.root / "profile" / "facts.md"
        text = path.read_text(encoding="utf-8")
        for start, fact_id in pairs:
            line = next(line for line in text.split("\n") if line.startswith("- " + start))
            text = text.replace(line, f"{line} {{#{fact_id}}}")
        path.write_text(text, encoding="utf-8")
        self.load()

    def fact_sections(self):
        return [{"line": s["line"], "title": s["title"],
                 "items": [{"line": i["line"], "text": i["text"]} for i in s["items"] if i["level"] == 0]}
                for s in self.view["sections"] if s["kind"] == "facts"]

    def item(self, start):
        return next(i for s in self.view["sections"] for i in s["items"] if i["text"].startswith(start))

    def facts(self):
        return (self.root / "profile" / "facts.md").read_text(encoding="utf-8")

    def test_the_id_is_shown_apart_from_the_wording_and_kept_through_an_edit(self):
        self.with_ids([("Cut motion-controller", "boot-time")])
        item = self.item("Cut motion-controller")
        self.assertEqual(item["text"], "Cut motion-controller boot time from 42 s to 9 s")
        self.assertEqual(item["id"], "boot-time")
        self.assertEqual(self.view["fact_ids"], {"used": True, "missing": 10})
        sections = self.fact_sections()
        self.assertEqual(self.draft("achievements", {"sections": sections})["count"], 0)
        sections[0]["items"][1]["text"] = "Cut motion-controller boot time from 42 s to 9 s on every robot"
        self.save(self.draft("achievements", {"sections": sections}))
        self.assertIn("- Cut motion-controller boot time from 42 s to 9 s on every robot {#boot-time}\n", self.facts())

    def test_a_new_fact_gets_an_id_only_when_the_bank_already_uses_them(self):
        sections = self.fact_sections()
        sections[1]["items"].append({"line": None, "text": "Mentored 3 interns"})
        self.save(self.draft("achievements", {"sections": sections}))
        self.assertIn("- Mentored 3 interns\n", self.facts())
        self.assertEqual(self.view["fact_ids"], {"used": False, "missing": 12})

        self.with_ids([("Hired 4", "mentored-3-interns")])
        sections = self.fact_sections()
        sections[1]["items"].append({"line": None, "text": "Mentored 3 more interns"})
        sections.append({"line": None, "title": "Patents", "items": [{"line": None, "text": "US 1,234,567"}]})
        self.save(self.draft("achievements", {"sections": sections}))
        self.assertIn("- Mentored 3 more interns {#mentored-3-more}\n", self.facts())
        self.assertRegex(self.facts(), r"- US 1,234,567 \{#us-1-234\}\n")

    def test_one_step_gives_every_fact_an_id_and_keeps_the_ones_it_has(self):
        self.with_ids([("Hired 4", "hiring")])
        result = self.draft("achievements", {"ids": True})
        self.assertEqual(result["count"], 10)
        self.save(result)
        facts = self.facts()
        self.assertIn("- Hired 4 engineers; 2 promoted {#hiring}\n", facts)
        self.assertIn("- Cut motion-controller boot time from 42 s to 9 s {#cut-motion-controller}\n", facts)
        self.assertIn("- Managed a team of 7 firmware and test engineers (as manager, not as principal) {#managed-team-7}\n",
                      facts)
        self.assertIn("- Customer names\n", facts)  # Nothing under Do not use: it can't be cited.
        self.assertIn("**Lakeshore Instruments,**", facts)
        self.assertNotIn("Lakeshore Instruments,** Embedded Software Engineer, Milwaukee, WI, Aug 2012 – Jun 2017 {#", facts)
        ids = re.findall(r"\{#([a-z0-9-]+)\}", facts)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.view["fact_ids"], {"used": True, "missing": 0})
        self.assertEqual(self.draft("achievements", {"ids": True})["count"], 0)

    def test_a_typed_id_is_the_one_kept(self):
        self.with_ids([("Hired 4", "hiring")])
        sections = self.fact_sections()
        sections[1]["items"].append({"line": None, "text": "Mentored 3 interns {#interns}"})
        self.save(self.draft("achievements", {"sections": sections}))
        self.assertIn("- Mentored 3 interns {#interns}\n", self.facts())

    def test_the_health_check_names_facts_that_cant_be_cited(self):
        cfg = tomllib.loads((self.root / "profile" / "search.toml").read_text(encoding="utf-8"))
        uncitable = [t for t in support.WORKSPACE_TODOS(self.root, cfg) if "cited" in t.get("title", "")]
        self.assertEqual(uncitable, [])  # No ids, no binding, nothing to cite.
        self.with_ids([("Hired 4", "hiring")])
        uncitable = [t for t in support.WORKSPACE_TODOS(self.root, cfg) if "cited" in t.get("title", "")]
        self.assertEqual([(t["title"], t["step"]) for t in uncitable], [("10 facts can't be cited yet.", "achievements")])
        self.save(self.draft("achievements", {"ids": True}))
        self.assertEqual([t for t in support.WORKSPACE_TODOS(self.root, cfg) if "cited" in t.get("title", "")], [])

    def test_an_id_in_a_comment_or_under_do_not_use_turns_nothing_on(self):
        # The assay binds only when a fact it can cite has an id, so the editor and the health check go by the same.
        path = self.root / "profile" / "facts.md"
        text = path.read_text(encoding="utf-8")
        text = text.replace("## Robotics and firmware\n", "## Robotics and firmware\n<!-- Add an id, such as {#hil-bench} -->\n")
        text = text.replace("- Customer names\n", "- Customer names {#customers}\n")
        path.write_text(text, encoding="utf-8")
        self.load()
        self.assertEqual(self.view["fact_ids"], {"used": False, "missing": 11})
        cfg = tomllib.loads((self.root / "profile" / "search.toml").read_text(encoding="utf-8"))
        self.assertEqual([t for t in support.WORKSPACE_TODOS(self.root, cfg) if "cited" in t.get("title", "")], [])
        sections = self.fact_sections()
        sections[1]["items"].append({"line": None, "text": "Mentored 3 interns"})
        self.save(self.draft("achievements", {"sections": sections}))
        self.assertIn("- Mentored 3 interns\n", self.facts())
