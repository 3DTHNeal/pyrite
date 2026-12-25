"""Which lines of facts.md are facts, read by the Profile tab as the assay reads them (#785), and a fact wrapped over
several lines, read and edited whole (#786). Whatever a save is about, every other byte of the file stays."""
import random
import unittest

import support  # noqa: F401  Points Pyrite at a throwaway workspace before it loads.

from assay import binding, factbank
from pyrite import confirm, confirmed, coverage, factsdoc, gaps, myroles, reviewnotes, runnotes
from pyrite.sections import achievements, offlimits, roles

NESTED = """# Fact bank

## Contact
Springfield, IL · sam@example.com

## Data platform
- Cut batch time from 6 hours to 2 hours

### Pipelines
- Moved 40 pipelines to Airflow

### Do not use
- Project Nimbus

#### Clients
- Acme Data

### Unsupported
- Kubernetes

### Reporting
- Built 3 dashboards

## Leadership
<!-- Not yet:
- Managed a team of 40
## Unsupported
-->
- Hired 4 engineers

## Unsupported, so don't claim without new evidence
- Budget ownership

## Unsupported
- Patents
"""
WRAPPED = """# Fact bank

## Drives
- Replaced the loop on the drive line and cut
  settling time from 42 s to 9 s on the test rig
  - including the spare drive, whose loop
    ran at 2 kHz
- Wrote the tuning guide
that 3 teams use
- Led the bench rebuild <!-- ask Kim -->

## Do not use
- Project
  Nimbus
"""


def edited(facts: str, change) -> str:
    """facts.md after `change` to the form Achievements makes of it, saved."""
    return draft(facts, change)["facts"]


def form(facts: str) -> list[dict]:
    doc = factsdoc.Doc(facts)
    return [{"line": s.start, "title": s.title,
             "items": [{"line": i.line, "text": factsdoc.split_id(i.text)[0]} for i in doc.items(s) if i.level == 0]}
            for s in doc.sections() if s.kind == "facts"]


def draft(facts: str, change=None, **edits) -> dict:
    sections = form(facts)
    if change:
        change(sections)
    texts = {"facts": facts, "run_notes": "", "config": "", "terms": "", "resume": "", "letter": ""}
    return achievements._achievements(texts, {}, {"sections": sections, **edits}).texts


def set_text(section: int, item: int, text: str):
    def change(sections):
        sections[section]["items"][item]["text"] = text
    return change


def facts_of(facts: str) -> list[str]:
    return [line for _, line in coverage.fact_lines(facts)]


def assay_lines(facts: str) -> list[str]:
    """The bullets the assay lets a draft claim, outside Contact and the lines you confirmed, each a line at a time."""
    kept = confirmed.without(factbank.claimable(facts))
    kept = factbank.split_sections(kept, factbank.CONTACT_SECTION)[0]
    return [row.strip().lstrip("-*").strip() for row in kept.splitlines() if factsdoc.BULLET.fullmatch(row)]


class OneReader(unittest.TestCase):
    def test_both_readers_find_the_same_facts(self):
        cases = {
            "nested headings, comments and two of one title": NESTED,
            "a list approving nothing at the top level": "# Facts\n- A 1\n# Unsupported\n## Sensors\n- B 2\n# More\n- C 3\n",
            "an indented heading": "## A\n- One 1\n  ### Unsupported\n- Two 2\n  ### B\n- Three 3\n",
            "a heading inside a comment": "## A\n- One 1\n<!--\n## Unsupported\n-->\n- Two 2\n",
            "a fact right after a comment ends": "## A\n<!-- x\n- No 1\n -->- Yes 2\n- Also 3\n",
            "a heading right after a comment ends": "## A\n- One 1\n<!-- x\n -->## Unsupported\n- Two 2\n",
            "a comment never closed": "## A\n- One 1\n<!-- open\n- Two 2\n",
            "a code fence, which the assay doesn't know": "## A\n```\n## Unsupported\n- One 1\n```\n- Two 2\n",
            "confirmed lines inside a section": "## A\n- One 1\n### Confirmed lines\n- Led it\n### B\n- Two 2\n",
            "Windows line endings": NESTED.replace("\n", "\r\n"),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(facts_of(text), assay_lines(text))
                self.assertEqual(factsdoc.Doc(text).render(), text)

    def test_every_reader_of_the_fact_bank_agrees(self):
        want = ["Cut batch time from 6 hours to 2 hours", "Moved 40 pipelines to Airflow", "Built 3 dashboards", "Hired 4 engineers"]
        self.assertEqual(facts_of(NESTED), want)
        self.assertEqual(gaps._fact_lines(NESTED), want)
        self.assertEqual([o["text"] for o in myroles.options(NESTED) if o["kind"] == "fact"], want)
        self.assertEqual(gaps._unsupported(NESTED), ["Kubernetes", "Budget ownership", "Patents"])
        doc = factsdoc.Doc(NESTED)
        self.assertEqual([i.text for i in offlimits._excluded(doc, "never")[1]], ["Project Nimbus", "Acme Data"])
        self.assertEqual([i.text for i in offlimits._excluded(doc, "nottrue")[1]], ["Kubernetes", "Budget ownership", "Patents"])

    def test_a_fact_added_to_any_section_can_be_claimed(self):
        for text in (NESTED, NESTED.replace("\n", "\r\n"), NESTED.rstrip("\n"), "## A\n<!-- Facts go\n- here -->\n",
                     "## A <!-- say\nmore --> \n", "## A\n<!-- x\n--> - One 1\n"):
            for at in range(len(form(text))):
                for first in (True, False):
                    with self.subTest(text=text[:30], section=at, first=first):
                        def add(sections, at=at, first=first):
                            items = sections[at]["items"]
                            items.insert(0 if first else len(items), {"line": None, "text": "Filed 12 reports"})
                        new = edited(text, add)
                        self.assertIn("Filed 12 reports", assay_lines(new))
                        self.assertEqual("".join(new.replace("- Filed 12 reports", "").split()), "".join(text.split()))
                        self.assertEqual(factsdoc.Doc(new).off_limits(), factsdoc.Doc(text).off_limits())

    def test_a_new_section_doesnt_take_over_a_list_inside_another(self):
        new = edited("## A\n- One 1\n### Unsupported\n- Two 2\n", lambda s: s.append(
            {"line": None, "title": "B", "items": [{"line": None, "text": "Three 3"}]}))
        self.assertEqual(new, "## A\n- One 1\n### Unsupported\n- Two 2\n\n## B\n- Three 3\n\n")

    def test_taking_out_a_section_never_moves_a_fact_under_what_approves_nothing(self):
        text = "## Unsupported\n- No 1\n## A\n- One 1\n### Do not use\n- Nimbus\n### B\n- Two 2\n"
        with self.assertRaisesRegex(ValueError, "nothing was changed"):
            edited(text, lambda s: s.pop(0))

    def test_taking_out_a_fact_leaves_one_a_space_further_in(self):
        self.assertEqual(edited("## A\n- One 1\n - Two 2\n   - under\n- Three 3\n", lambda s: s[0]["items"].pop(0)),
                         "## A\n - Two 2\n   - under\n- Three 3\n")

    def test_a_comment_mark_cant_be_typed_into_a_fact_or_a_title(self):
        for change in (set_text(0, 0, "Cut <!-- it"), lambda s: s[0].update(title="Data --> x")):
            with self.assertRaisesRegex(ValueError, "can't hold <!-- or -->"):
                edited(NESTED, change)

    def test_a_section_renamed_keeps_its_level_and_its_comment(self):
        new = edited("## A <!-- mine -->\n- One 1\n### Unsupported\n- No\n### B\n- Two 2\n",
                     lambda s: (s[0].update(title="C"), s[1].update(title="D")))
        self.assertEqual(new, "## C <!-- mine -->\n- One 1\n### Unsupported\n- No\n### D\n- Two 2\n")


class TakenOff(unittest.TestCase):
    """What the code asks for: any line that approves nothing, taken off."""

    def test_any_excluded_line_taken_off_needs_a_code(self):
        for line in ("- Project Nimbus\n", "- Acme Data\n", "- Kubernetes\n", "- Budget ownership\n", "- Patents\n"):
            for text in (NESTED, NESTED.replace("## Unsupported, so don't claim without new evidence", "## Unsupported")):
                with self.subTest(line):
                    self.assertIn(line[2:].strip(), " ".join(confirm.loosening("facts", text, text.replace(line, ""))))

    def test_a_line_commented_out_moved_under_facts_or_half_taken_off_needs_one_too(self):
        for old, new in (("- Patents\n", "<!-- - Patents -->\n"), ("## Unsupported\n- Patents", "## Work\n- Patents")):
            self.assertIn("Patents", " ".join(confirm.loosening("facts", NESTED, NESTED.replace(old, new))))
        self.assertTrue(confirm.loosening("facts", WRAPPED, WRAPPED.replace("- Project\n  Nimbus", "- Project")))

    def test_what_loosens_nothing_needs_none(self):
        for old, new in (("- Patents\n", "- Patents\n- Grants\n"), ("## Unsupported\n- Patents\n", "- Patents\n"),
                         ("- Hired 4 engineers", "- Hired 5 engineers"), ("### Clients", "### Customers")):
            self.assertEqual(confirm.loosening("facts", NESTED, NESTED.replace(old, new)), [], new)
        self.assertEqual(confirm.loosening("facts", WRAPPED, WRAPPED.replace("- Project\n  Nimbus", "- Project Nimbus")), [])


class Wrapped(unittest.TestCase):
    def test_a_wrapped_fact_reads_whole_everywhere(self):
        whole = "Replaced the loop on the drive line and cut settling time from 42 s to 9 s on the test rig"
        self.assertEqual(facts_of(WRAPPED), [whole, "including the spare drive, whose loop ran at 2 kHz",
                                             "Wrote the tuning guide that 3 teams use", "Led the bench rebuild"])
        doc = factsdoc.Doc(WRAPPED)
        self.assertEqual([i.text for i in offlimits._excluded(doc, "never")[1]], ["Project Nimbus"])

    def test_an_edit_leaves_none_of_the_old_text_and_all_of_the_rest(self):
        for eol in ("\n", "\r\n"):
            text = WRAPPED.replace("\n", eol)
            new = edited(text, set_text(0, 0, "Cut settling time to 11 s"))
            self.assertEqual(new, text.replace(
                f"- Replaced the loop on the drive line and cut{eol}  settling time from 42 s to 9 s on the test rig", "- Cut settling time to 11 s"))
            new = edited(text, set_text(0, 1, "Wrote the guide"))
            self.assertEqual(new, text.replace(f"- Wrote the tuning guide{eol}that 3 teams use", "- Wrote the guide"))
            self.assertNotIn("3 teams", factbank.claimable(new))

    def test_a_new_fact_never_takes_in_a_stray_line_after_a_note(self):
        text = "## A\n- One 1\n<!-- note -->\n  <!-- another -->\nplain 2\n"
        self.assertEqual(facts_of(edited(text, lambda s: s[0]["items"].append({"line": None, "text": "Two 3"}))), ["One 1", "Two 3"])

    def test_a_comment_beside_a_fact_stays_when_the_fact_changes(self):
        for old, new in (("- Led it <!-- ask Kim -->\n", "- Ran it <!-- ask Kim -->\n"),
                         ("- <!-- ask Kim --> Led it\n", "- <!-- ask Kim --> Ran it\n"),
                         ("- Led it <!-- ask\n\nKim --> all\n  of it\n  - part\n", "- Ran it <!-- ask\n\nKim -->\n  - part\n"),
                         ("- Led it\n  <!-- Reviewed 2026-01-02: ok -->\n  all\n", "- Ran it\n  <!-- Reviewed 2026-01-02: ok -->\n"),
                         ("- Led it <!-- a --> all <!-- b --> {#led}\n", "- Ran it {#led} <!-- a --> <!-- b -->\n")):
            with self.subTest(old):
                self.assertEqual(edited(f"## A\n{old}\n- Next 1", set_text(0, 0, "Ran it")), f"## A\n{new}\n- Next 1")

    def test_a_save_that_changes_nothing_leaves_every_byte(self):
        odd = "## A\n-\tTabbed  fact 1  \n* Starred\n- - Dashed\n- \n- <!-- nothing yet -->\n\t- under\n  1. numbered\n\n\n- Last {#a-b}"
        for text in (NESTED, WRAPPED, odd, odd.replace("\n", "\r\n"), WRAPPED.replace("wrapped\n", "wrapped\r\n")):
            self.assertEqual(edited(text, None), text)
            self.assertEqual(edited(text, lambda s: s.append({"line": None, "title": "", "items": []})), text)

    def test_giving_every_fact_an_id_binds_all_of_its_figures(self):
        for text in (WRAPPED, WRAPPED.replace("line and cut\n", "line and cut {#replaced-loop-drive}\n"),
                     WRAPPED.replace("the test rig\n", "the test rig {#replaced-loop-drive}\n")):
            new = draft(text, ids=True)["facts"]
            self.assertIn("42 s to 9 s on the test rig", binding.fact_ids(new)["replaced-loop-drive"])
            self.assertEqual(len(binding.fact_ids(new)), 3)
            self.assertEqual(factsdoc.without_id_count(new), 0)
            self.assertIn("<!-- ask Kim -->", new)
            self.assertEqual(draft(new, ids=True)["facts"], new)

    def test_an_id_is_never_put_inside_a_comment(self):
        text = "## A\n<!-- Drafts:\n- Cut 9 s\n-->\n- Cut 7 s\n"
        self.assertEqual(draft(text, ids=True)["facts"], "## A\n<!-- Drafts:\n- Cut 9 s\n-->\n- Cut 7 s {#cut-7-s}\n")

    def test_a_note_goes_under_the_whole_of_a_wrapped_line(self):
        text = "## Unsupported\n- Owned a\n  budget\n- Patents\n"
        noted = reviewnotes.with_line_note(text, "Owned a budget", "only a share of one")
        self.assertRegex(noted, r"- Owned a\n  budget\n  <!-- Reviewed [\d-]+: only a share of one -->\n- Patents\n")
        self.assertEqual(reviewnotes.without_line_note(noted, "Owned a budget"), text)

    def test_an_answer_kept_with_a_wrapped_facts_first_line_still_finds_it(self):
        have = gaps._fact_lines(WRAPPED)
        self.assertEqual(gaps._kept_fact(["Replaced the loop on the drive line and cut"], have), have[0])
        self.assertEqual(gaps._kept_fact(["Replaced the"], ["Replaced them"]), "")


class RunNotes(unittest.TestCase):
    BULLETS = ("# Run notes\n\n- **Emphasis by track:**\n  - *Motion:* the drive work\n    leads.\n    - with the rig\n"
               "  - *Tools:* the tests.\n- Other\n")
    HEADED = "# Run notes\n\n## Emphasis by track\n- *Motion:* the drive work\n  leads.\n- *Tools:* the tests\nlead.\n\n## Other\n- x\n"

    def test_a_wrapped_emphasis_line_reads_whole_and_changes_whole(self):
        self.assertEqual(runnotes.emphasis_tracks(self.BULLETS), [("Motion", "the drive work leads."), ("Tools", "the tests.")])
        self.assertEqual(runnotes.emphasis_tracks(self.HEADED), [("Motion", "the drive work leads."), ("Tools", "the tests lead.")])
        kept = [("Motion", "Motion", "the rig leads."), ("Tools", "Tools", None)]
        for text in (self.BULLETS, self.HEADED, self.BULLETS.replace("\n", "\r\n")):
            eol = "\r\n" if "\r\n" in text else "\n"
            new = roles._set_emphasis(text, kept, [])[0]
            indent = "    " if "**Emph" in text else "  "
            self.assertEqual(new, text.replace(f"the drive work{eol}{indent}leads.", "the rig leads."))
            self.assertEqual(roles._set_emphasis(text, [(n, n, said) for n, said in runnotes.emphasis_tracks(text)], []), (text, 0))

    def test_a_track_taken_out_takes_what_it_wraps_onto(self):
        self.assertEqual(roles._set_emphasis(self.HEADED, [], ["Motion"])[0], self.HEADED.replace("- *Motion:* the drive work\n  leads.\n", ""))

    def test_a_new_track_goes_after_a_wrapped_one(self):
        self.assertIn("lead.\n- *New:* it leads\n", roles._set_emphasis(self.HEADED, [(None, "New", "it leads")], [])[0])

    def test_a_wrapped_wording_rule_is_one_rule(self):
        text = "- **Wording:**\n  - Keep “on the rig” with\n    “Cut it”.\n  - Say bench.\n"
        self.assertEqual(achievements._wording(text), ["Keep “on the rig” with “Cut it”.", "Say bench."])


class Generated(unittest.TestCase):
    """Files put together at random from what a person might write, so the two readers agree beyond the cases above."""
    PIECES = ("## Work", "### More", "# Part", "## Unsupported", "### Do not use", "#### Unsupported", "### Confirmed lines", "## ",
              "- Fact {n}", "- Fact {n}", "- Fact {n} on\n  the rig {n}", "- Fact {n} on\nthe line", "  - under {n}", "\t- tab {n}",
              "* star {n} <!-- why -->", "- cited {n} {{#f{n}}}", "<!-- off\n- hidden {n}\n-->", "<!--\n## Unsupported\n--> - after {n}",
              "- half {n} <!-- a\nb --> rest", "plain {n}", "", "", "  <!-- Reviewed 2026-01-02: {n} -->", "```", "1. one {n}")

    def test_readers_agree_and_an_edit_touches_nothing_else(self):
        pick = random.Random(785)
        refused = 0
        for round_ in range(600):
            pieces = [pick.choice(self.PIECES).format(n=n) for n in range(100, 100 + pick.randint(2, 14))]
            text = "\n".join(["## First", *pieces]) + pick.choice(("", "\n"))
            text = text.replace("\n", "\r\n") if round_ % 3 == 0 else text
            with self.subTest(text=text):
                doc = factsdoc.Doc(text)
                claimed = confirmed.without(factbank.claimable(text)).splitlines()
                self.assertLessEqual(self.numbers(facts_of(text)), self.numbers(claimed))
                self.assertLessEqual(self.numbers(row for row in claimed if factsdoc.BULLET.fullmatch(row)), self.numbers(facts_of(text)))
                self.assertEqual(edited(text, None), text)
                items = [(s, i) for s, section in enumerate(form(text)) for i in range(len(section["items"]))]
                if not items:
                    continue
                at = pick.choice(items)
                was = form(text)[at[0]]["items"][at[1]]["text"]
                new = edited(text, set_text(*at, "Changed 999"))
                self.assertNotIn(was, facts_of(new))
                self.assertIn("Changed 999", facts_of(new))
                left = factsdoc.Doc(new)
                self.assertEqual(left.off_limits(), doc.off_limits())
                self.assertEqual(sorted(factbank.COMMENT.findall(new)), sorted(factbank.COMMENT.findall(text)))
                self.assertEqual(sorted((*facts_of(new), was)), sorted((*facts_of(text), "Changed 999")))
                try:
                    cut = edited(text, lambda s, at=at: s[at[0]]["items"].pop(at[1]))
                except ValueError:
                    # It shares its line with the end of a comment, or a stray line after its note would join the one above.
                    self.assertRegex(text, r"--> - after|Reviewed.*\r?\nplain")
                    refused += 1
                    continue
                self.assertEqual(factsdoc.Doc(cut).off_limits(), doc.off_limits())
        self.assertGreater(refused, 0)

    def numbers(self, lines) -> set[str]:
        """Each line put together above has a number of its own."""
        return {word for line in lines for word in line.split() if word.isdigit()}


if __name__ == "__main__":
    unittest.main()
