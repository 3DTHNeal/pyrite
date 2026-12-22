"""The flags the example's search.toml ships, each a family of the ways postings say one thing: what a wording must be
flagged by, and what looks like it and must not be. A flag quotes the sentence it's from, so you decide from the
posting's words and not from a label (#599, #598)."""
import copy
import json
import re
import time
import tomllib
import unittest

from support import CFG, WORKSPACE_TODOS, Base  # Also points Pyrite at a throwaway workspace before it loads.

from pyrite import dealbreakers, doctor, phrases, score, server, store
from pyrite.sections import roles

CLEARANCE = "Clearance or citizenship"
TITLE = "Principal Firmware Engineer"

NEEDS_CLEARANCE = (
    # What it always caught.
    "Active security clearance required.", "Must hold an active TS/SCI.", "Top Secret eligibility is a must.",
    "An active clearance is preferred.", "You must be a U.S. citizen.", "Must be US citizen.",
    # A clearance by its other names.
    "Ability to obtain a Secret clearance.", "Must be able to obtain a DoD clearance.", "Requires a government security clearance.",
    "Security clearances are required for this team.", "Security clearance is required, but a degree is not required.",
    # Citizenship.
    "Applicants must be U.S. citizens.", "All hires must be United States citizens.", "U.S. citizenship is required for this role.",
    "US Citizenship required", "Requires U.S. citizenship.", "Requires U.S. citizenship or a security clearance.",
    # U.S. persons, as export control says it.
    "Applicants must be U.S. persons (citizens or green card holders).", "Must be a U.S. Person as defined by 22 CFR 120.62.",
    "Open to US persons only.", "This position requires U.S. person status.", "You must qualify as a United States person.",
    "Candidates must be citizens or green card holders.", "Limited to U.S. citizens or lawful permanent residents.",
    "Must be a citizen or permanent resident of the United States.", "Applicants need to be citizens and/or green-card holders.",
    "A U.S. citizen, green card holder, or protected individual under 8 U.S.C. 1324b.",
    "Must hold a green card or be a citizen.", "Green card holders only.",
    # The rules themselves.
    "This role works with ITAR data.", "ITAR-restricted environment", "Compliance with the International Traffic in Arms Regulations.",
    "You will work on export-controlled technology.", "Access to export controlled information.",
    "This position is subject to U.S. export control regulations.", "To conform to U.S. export controls, applicants must be eligible.",
    "Subject to the Export Administration Regulations (EAR).",
)
NEEDS_NO_CLEARANCE = (
    # Said not to be needed.
    "Security clearance not required.", "A security clearance is not required.", "No security clearance required.",
    "No security clearance is needed for this role.", "This role does not require a security clearance.",
    "Security clearance isn't required.", "Security clearance isn’t necessary.", "You can start without a security clearance.",
    "No active clearance needed.", "U.S. citizenship is not required.", "No U.S. citizenship requirement.",
    "This role does not require U.S. citizenship or a security clearance.",
    "You don't need to be a U.S. person.", "You do not have to be a U.S. citizen.", "This work is not subject to ITAR.",
    "This role is not export-controlled.", "Our products are not subject to export control regulations.",
    # Another clearance, control, card or person.
    "Clearance sale on bench power supplies.", "Handle customs clearance for prototypes.", "Check the clearance between the rotor and stator.",
    "Export controls to a spreadsheet for the plant team.", "Export control settings from the drive.",
    "Play guitar at our Friday jams.", "Fluent in avatar rigging.", "Protect our trade secrets.",
    "We sponsor visas and green cards.", "We support green card applications.", "Offices across the U.S. Persons with disabilities may ask for help.",
    "US persons with disabilities are encouraged to apply.", "Open to U.S. and non-U.S. persons.",
    "We welcome citizens, permanent residents and visa holders.", "We don't discriminate by citizenship or immigration status.",
    "Be a good corporate citizen.", "Build tools for citizens or city staff.",
)


def flagged(text, cfg=CFG, title=TITLE):
    return score.evaluate(title, "Madison, WI", "", f"Embedded firmware in C++ and Python for robots.\n{text}", cfg).flags


def pattern(label, cfg=CFG):
    return next(row[1] for row in cfg["scoring"]["flags"] if row[0] == label)


def with_flags(*rows):
    cfg = copy.deepcopy(CFG)
    cfg["scoring"]["flags"] = [list(row) for row in rows]
    return cfg


class Families(unittest.TestCase):
    """Each wording, against the pattern as evaluate() uses it."""

    def holds(self, label, said, unsaid):
        for text in said:
            with self.subTest(said=text):
                self.assertIn(label, flagged(text))
        for text in unsaid:
            with self.subTest(unsaid=text):
                self.assertNotIn(label, flagged(text))

    def test_clearance_or_citizenship(self):
        self.holds(CLEARANCE, NEEDS_CLEARANCE, NEEDS_NO_CLEARANCE)

    def test_a_long_line_is_read_quickly(self):
        # A posting can be one line of many thousand words, and each flag reads the whole of it.
        lines = ("we do not offer visa " * 3000, "not " * 15000, "U.S. " * 12000, "without the need for " * 3000,
                 "sponsorship for the " * 3000, "a" * 60000, "we can will also " * 4000)
        for label, regex, _points in CFG["scoring"]["flags"]:
            for line in lines:
                with self.subTest(label=label, line=line[:20]):
                    start = time.perf_counter()
                    re.search(phrases.expand(regex), line, re.I)
                    self.assertLess(time.perf_counter() - start, 1.0)


class Names(unittest.TestCase):
    """search.toml calls a family by its name, alone or in a pattern of your own."""

    def test_a_name_can_sit_in_your_own_pattern(self):
        cfg = with_flags(["Clearance", "@clearance|polygraph", 8])
        for text in ("Must be a U.S. person.", "A polygraph is part of hiring."):
            self.assertEqual(flagged(text, cfg), ["Clearance"])
        self.assertEqual(flagged("Python.", cfg), [])

    def test_another_at_sign_is_left_alone(self):
        for own in (r"\b@example\.com", "me@clearance.example", "@clearance-desk", r"\@clearance"):
            with self.subTest(pattern=own):
                self.assertEqual(phrases.expand(own), own)

    def test_a_misspelled_name_is_said_not_matched_quietly(self):
        found = score.bad_patterns(with_flags(["Clearance", "@clearence", 8]))
        self.assertEqual([table for table, _ in found], ["scoring"])
        self.assertIn("@clearance", found[0][1])
        self.assertEqual(score.bad_patterns(CFG), [])
        with self.assertRaisesRegex(ValueError, "@clearence"):
            roles._rows([["Clearance", "@clearence", 8]], "Flags", True, [])
        self.assertEqual(roles._rows([["Clearance", "@clearance", "8"]], "Flags", True, []), [["Clearance", "@clearance", 8]])


class Quote(unittest.TestCase):
    """The sentence a flag is from, in the posting's own words."""

    def quote(self, text, label=CLEARANCE, cfg=CFG):
        return score.flag_quotes([label], TITLE, text, cfg).get(label)

    def test_it_is_the_whole_sentence_and_no_more(self):
        said = "Applicants must be U.S. persons (citizens or green card holders)."
        for text in (said, f"We build drives. {said} We pay well.", f"<b>\n- {said}\n- Python", f"Great team! {said} Apply today?"):
            with self.subTest(text=text):
                self.assertEqual(self.quote(text), said)

    def test_the_points_in_an_abbreviation_end_nothing(self):
        said = "Due to U.S. Export Control laws, e.g. ITAR, you must be a U.S. Person."
        self.assertEqual(self.quote(f"We build drives. {said} We pay well."), said)

    def test_a_long_one_is_cut_around_the_words_that_matched(self):
        quote = self.quote("word " * 400 + "must be a U.S. citizen " + "word " * 400)
        self.assertLessEqual(len(quote), score.QUOTE_LIMIT + 2)
        self.assertIn("must be a U.S. citizen", quote)
        self.assertTrue(quote.startswith("…") and quote.endswith("…"), quote)
        self.assertNotIn("…ord", quote)

    def test_nothing_is_quoted_for_a_flag_the_settings_no_longer_find(self):
        self.assertIsNone(self.quote("A job like any other."))
        self.assertIsNone(self.quote("Must be a U.S. citizen.", label="No such flag"))
        self.assertIsNone(self.quote("Must be a U.S. citizen.", label=score.ELSEWHERE_FLAG))
        self.assertEqual(score.flag_quotes([], TITLE, "Must be a U.S. citizen.", CFG), {})
        self.assertEqual(score.flag_quotes([CLEARANCE], None, None, CFG), {})

    def test_a_pattern_that_wont_compile_quotes_nothing(self):
        cfg = copy.deepcopy(CFG)
        cfg["scoring"]["flags"] = [["Broken", "(", 1]]
        self.assertEqual(score.flag_quotes(["Broken"], TITLE, "(", cfg), {})


class Shown(Base):
    """The quote reaches the card, Why it ranks here and the Dealbreakers preview."""

    SAID = "Applicants must be U.S. persons (citizens or green card holders)."

    def flagged_job(self, **kw):
        verdict = score.evaluate(TITLE, "Madison, WI", "", f"Firmware in C++. {self.SAID} Good pay.", CFG)
        job = self.add(**{"title": TITLE, "description": f"Firmware in C++. {self.SAID} Good pay.", "score": verdict.score,
                          "flags": json.dumps(verdict.flags), "score_reasons": json.dumps(verdict.reasons), **kw})
        self.conn.commit()
        return job

    def test_the_card_has_it(self):
        job = self.flagged_job()
        listed = next(j for j in server.build_state(self.conn, CFG)["jobs"] if j["id"] == job)
        self.assertEqual((listed["flags"], listed["flag_quotes"]), ([CLEARANCE], {CLEARANCE: self.SAID}))
        self.assertNotIn("description", listed)

    def test_why_it_ranks_here_has_it_and_the_points_stay(self):
        shown = server.job_detail(self.conn, self.flagged_job(), CFG)
        self.assertIn(f"clearance or citizenship -8: “{self.SAID}”", shown["score_reasons"])

    def test_the_dealbreakers_preview_has_it(self):
        self.flagged_job()
        found = dealbreakers.preview(self.conn, CFG, {"flags": [CLEARANCE]})
        self.assertEqual(found["by_rule"]["flags"], 1)
        self.assertEqual(found["jobs"][0]["labels"], [f"Flagged: {CLEARANCE}, “{self.SAID}”"])

    def test_the_page_shows_it_in_the_panel_and_reads_it_out(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        self.assertGreaterEqual(app.count("flag_quotes"), 2)


class Doctor(Base):
    """An existing workspace's search.toml is the user's, so doctor shows the lines to paste and nothing writes them."""

    def notes(self, flags):
        cfg = copy.deepcopy(CFG)
        cfg["scoring"]["flags"] = flags
        return [todo for todo in WORKSPACE_TODOS(store.ROOT, cfg) if "flags under [scoring]" in todo["what"]]

    def test_the_pattern_pyrite_used_to_ship_is_named_with_the_line_to_paste(self):
        old = [CLEARANCE, doctor.FORMER_CLEARANCE, 8]
        found = self.notes([old])
        self.assertEqual((len(found), found[0]["severity"]), (1, "info"))
        pasted = [line.strip() for line in found[0]["fix"].splitlines() if line.strip().startswith("[")]
        rows = tomllib.loads("flags = [\n" + "\n".join(pasted) + "\n]")["flags"]
        self.assertIn([CLEARANCE, pattern(CLEARANCE), 8], rows)

    def test_your_own_points_stay_in_the_line(self):
        found = self.notes([[CLEARANCE, doctor.FORMER_CLEARANCE, 25]])
        self.assertIn(", 25],", found[0]["fix"])

    def test_nothing_is_said_of_the_new_one_or_your_own(self):
        self.assertEqual(self.notes(CFG["scoring"]["flags"]), [])
        self.assertEqual(self.notes([[CLEARANCE, "my own words", 8]]), [])
        self.assertEqual(self.notes([]), [])


if __name__ == "__main__":
    unittest.main()
