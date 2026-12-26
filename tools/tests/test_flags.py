"""The flags the example's search.toml ships, each a family of the ways postings say one thing: what a wording must be
flagged by, and what looks like it and must not be. A flag quotes the sentence it's from, so you decide from the
posting's words and not from a label (#599, #598)."""
import argparse
import contextlib
import copy
import io
import json
import re
import tomllib
import unittest
import unittest.mock as mock

from support import CFG, WORKSPACE_TODOS, Base, assert_linear  # Also points Pyrite at a throwaway workspace before it loads.

from pyrite import cli, dealbreakers, doctor, phrases, pipeline, score, server, store
from pyrite.sections import roles
from test_job_panel import CONFIRMABLE_RESUME, Panel, node

CLEARANCE = "Clearance or citizenship"
NO_VISA = "No visa sponsorship"
VISA = "Says it sponsors"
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
    "Security clearance: not required", "Security clearance: None", "Security Clearance Required: No",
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

NO_SPONSOR = (
    # The verb, refused.
    "We are unable to sponsor visas.", "We will not sponsor work visas.", "The company does not sponsor H-1B visas.",
    "We do not sponsor.", "We cannot sponsor applicants for this role.", "We can't sponsor visas at this time.",
    "We don’t sponsor work authorization.", "We won't sponsor or take over sponsorship of an employment visa.",
    "Unable to sponsor or take over sponsorship of an employment visa at this time.", "We are not able to sponsor visas.",
    "We are not currently sponsoring visas.", "Will not be able to sponsor candidates for this position.",
    "We are not in a position to sponsor visas.", "We no longer sponsor new H-1B petitions.",
    # The noun, refused.
    "We do not offer visa sponsorship.", "We are unable to provide visa sponsorship.", "The company will not provide immigration sponsorship.",
    "We cannot offer employment visa sponsorship.", "We are not offering sponsorship for this role.",
    "Visa sponsorship is not available for this position.", "Sponsorship is not available.", "Visa sponsorship will not be provided.",
    "Sponsorship for this role is not offered.", "Sponsorship isn't available.", "Visa sponsorship not available",
    "Visa sponsorship is unavailable for this role.", "Visa sponsorship: No", "Visa sponsorship available? No",
    "No visa sponsorship.", "No sponsorship available.", "No H-1B sponsorship for this opening.", "No relocation or visa sponsorship is available.",
    "There is no visa sponsorship for this position.", "This position is not eligible for visa sponsorship.",
    # Said of the applicant.
    "Must be authorized to work in the United States without sponsorship.", "Authorized to work without employer sponsorship.",
    "Must be legally authorized to work in the U.S. without the need for visa sponsorship now or in the future.",
    "Able to work without current or future sponsorship.", "Must work in the US without requiring sponsorship.",
    "Candidates must not require sponsorship.", "Applicants must not now or in the future require visa sponsorship.",
    "Open to candidates who do not require visa sponsorship.", "Applicants requiring visa sponsorship will not be considered.",
    "At this time, we are unable to offer visa sponsorship or relocation.", "We do not provide sponsorship for employment visas.",
    "H1B sponsorship is not provided.", "Must work without sponsorship from an employer.", "We regret that we cannot sponsor.",
    "Sponsorship: not available.", "Neither visa sponsorship nor relocation is offered.",
    "This position does not provide immigration-related sponsorship.", "We aren't able to successfully sponsor visas for every role.",
    "Candidates needing sponsorship need not apply.", "We do not provide visa support.", "Visa sponsorship is not something we can offer.",
    "We are not considering candidates who require sponsorship.", "We do not have the ability to sponsor visas.",
)
NO_SPONSOR_NOT = (
    # Not needed isn't not offered.
    "No sponsorship is required.", "No sponsorship required for citizens.", "No visa sponsorship is needed for this role.",
    "Sponsorship is not required.", "This role does not require sponsorship.", "You don't need sponsorship for this contract.",
    # Sponsoring something else.
    "No sponsorship of events.", "We do not sponsor events.", "We don't sponsor local sports teams.", "We cannot sponsor conferences or meetups.",
    "Event sponsorship is not available this year.", "We do not offer event sponsorship.", "No sponsorship deals to manage.",
    "Nothing ships without executive sponsorship.", "Projects fail without sponsorship from leadership.",
    "Our company does not sponsor political campaigns.", "We never sponsor clinical trials.",
    "We do not accept sponsored posts.", "Work with the executive sponsor of each program.", "You will not be a sponsor.",
    # It does sponsor.
    "We sponsor visas.", "Visa sponsorship is available.", "We offer visa sponsorship.", "Visa sponsorship: Yes",
    "We sponsor H-1B visas and transfers.", "Do you need sponsorship?", "Company-sponsored health plan.",
    "Visa sponsorship is available, though relocation is not provided.",
)
SPONSORS = (
    "We sponsor visas.", "We sponsor H-1B visas and transfers.", "We do sponsor visas!", "We can sponsor work visas for this role.",
    "We will sponsor an H-1B for the right person.", "Acme sponsors H-1B visas.", "We also sponsor green cards.",
    "We are happy to sponsor visas.", "We're able to sponsor work permits.", "Open to sponsoring visas.", "Willing to sponsor H1B.",
    "The company will sponsor candidates who need a work visa.", "We sponsor.",
    "We offer visa sponsorship.", "We are happy to provide visa sponsorship.", "We offer competitive pay, relocation and visa sponsorship.",
    "The company provides immigration sponsorship.", "Visa sponsorship is available for this position.", "Visa sponsorship available",
    "Sponsorship available.", "Sponsorship for work visas is available.",
    "Visa sponsorship is offered.", "This role is eligible for visa sponsorship.", "Visa sponsorship: Yes", "Visa sponsorship available? Yes",
    # Words that take something back elsewhere, and nothing here.
    "We sponsor visas at no cost to you.", "Not only do we pay well, we sponsor visas.", "If you need one, we will sponsor a visa.",
    "We will sponsor your H-1B now or in the future.", "Don't worry about your visa: we sponsor H-1B visas.",
    "Need a visa? We sponsor H-1B visas.", "Do we sponsor visas? Yes!", "do we sponsor visas? yes", "Visa sponsorship available? Yes, for every role.",
    # What another sentence, bullet or cell says isn't about this one.
    "No travel. We sponsor visas.", "- No travel\n- Visa sponsorship available\n- Not remote", "This role is not remote.\nWe sponsor visas.",
    "Visa sponsorship: Yes | Relocation: No", "• No nights • Visa sponsorship available • No weekends", "We sponsor visas. No degree is required.",
)
SPONSORS_NOT = (
    "We do not sponsor visas.", "We are unable to sponsor visas.", "We're not able to sponsor visas.", "We are not currently able to sponsor visas.",
    "We cannot offer visa sponsorship.", "We can not provide visa sponsorship.", "We are not able to provide visa sponsorship.",
    "We offer great pay but are unable to provide visa sponsorship.", "We no longer sponsor visas.", "Acme never sponsors visas.",
    "The company no longer sponsors visas.", "We offer no visa sponsorship.",
    "Visa sponsorship is not available.", "Sponsorship is unavailable.", "No visa sponsorship available.", "No sponsorship is available.",
    "No sponsorship available", "No H-1B sponsorship is offered.", "No relocation or visa sponsorship is available.", "Visa sponsorship: No",
    "Visa sponsorship available? No", "Visa sponsorship available: No", "This role is not eligible for visa sponsorship.",
    "Must be authorized to work without visa sponsorship.", "Applicants must not require visa sponsorship.", "No sponsorship is required.",
    "Do you require visa sponsorship?", "We will not consider candidates who need visa sponsorship.",
    "We sponsor local events.", "We sponsor a robotics team.", "We sponsor conferences.", "Event sponsorship is available.",
    "Company-sponsored health plan.", "We sponsor your professional license.", "You will sponsor new engineers.",
    "Executive sponsorship is provided by the VP.", "We accept all major cards, including Visa.",
    "Sponsorship available of our annual gala.", "Neither visa sponsorship nor relocation is offered.",
    "Mentorship and sponsorship are provided for every new engineer.", "We provide sponsorship for conference travel.",
    "Do you provide visa sponsorship?", "We won't sponsor visas.", "We don’t offer visa sponsorship.",
    # Refused before the verb, at any distance (#613).
    "We will not be able to sponsor visas for this role.", "We won't be able to sponsor work visas.", "We won’t be able to offer visa sponsorship.",
    "We are not presently able to sponsor visas.", "We are not at this time able to offer visa sponsorship.",
    "We may not be willing to sponsor H-1B visas.", "We might not be able to sponsor a visa.", "We are never able to sponsor visas.",
    "Unfortunately, we are not currently in a position where we are able to sponsor visas.", "We dont offer visa sponsorship and cant be able to sponsor visas.",
    "Neither we nor our clients are able to sponsor visas.", "None of our offices are able to sponsor visas.", "No one here is able to sponsor visas.",
    "It is unlikely we will be able to sponsor a visa.", "It is unlikely that, for a role at this level, the company will sponsor a visa.",
    "We regret that we are no longer able to sponsor visas.", "We doubt we will sponsor visas this year.", "We are rarely able to sponsor visas.",
    "It is not the case that we sponsor visas.", "We do not, as a small company with limited means, have a program and so are not one of those able to sponsor visas.",
    "We will not\nbe able to sponsor visas.", "We are not, at present,\nable to sponsor visas.", "Neither Acme nor\nGlobex sponsors visas.",
    # Refused after it.
    "Visa sponsorship is offered to nobody at this level.", "We sponsor visas, but not for this role.", "We sponsor visas except for this role.",
    "We offer visa sponsorship for engineers; this role is not eligible.", "Able to sponsor visas? No.", "Visa sponsorship available?\nNo",
    "Visa sponsorship available: \nNo", "We sponsor visas. Not for this role, though.", "We sponsor visas. However, this role is excluded.",
    "We sponsor visas. This role does not qualify.", "We sponsor visas. Unfortunately, this one is on a client site.",
    # Not said for sure.
    "We may sponsor visas.", "Visa sponsorship may be available for this role.", "We may be able to sponsor visas.", "We might be willing to sponsor visas.",
    "We will sponsor a visa if the budget allows.", "We sponsor visas depending on the role.", "Visa sponsorship is available on a case-by-case basis.",
    "We will consider whether we are able to sponsor visas.", "Unless the law changes, we will sponsor visas.", "We hope to be able to sponsor visas next year.",
    "We only sponsor H-1B transfers.", "We sponsor visas for certain roles.", "Until 2024 we were happy to sponsor visas.",
    "In the past we were able to sponsor visas.",
    "We will sponsor visas once funding closes.", "We are far from able to sponsor visas.", "We will sponsor zero visas.",
    "Visa sponsorship available: N/A", "Sponsorship available: \u2610 Yes \u2610 No",
    # Asked.
    "do we sponsor visas? ask us",
    "Will the company sponsor visas?", "Are you looking for an employer willing to sponsor your visa?", "Do we sponsor visas?",
    # Asked of the applicant.
    "Candidates must be able to sponsor their own visas.", "You must be willing to sponsor your own visa.",
    # One sentence that says both.
    "Acme sponsors visas in Canada but this role is in the US.",
    "We sponsor H-1B transfers but do not sponsor new visas.", "We sponsor visas for engineers, not for this role.",
)
# Refusals @no-sponsorship should catch too, so a posting with one isn't left with no mark at all.
NO_SPONSOR += (
    "We will not be able to sponsor visas for this role.", "We won’t be able to offer visa sponsorship.", "We are not presently able to sponsor visas.",
    "We are not willing to sponsor visas.", "We are not prepared to offer visa sponsorship.", "Neither we nor our clients are able to sponsor visas.",
    "Neither Acme nor its partners will sponsor work visas.", "We're not going to be able to sponsor visas.",
    "We have never been able to sponsor visas.", "We are not looking to sponsor visas.",
)
NO_SPONSOR_NOT += (
    "Neither rain nor snow stops us, and we sponsor visas.", "Neither team sponsors events.", "We may not need to sponsor a visa.",
)

# The wide family (#648), grouped by how a refusal is built: each group's refusals, then what's built alike and refuses nothing.
REFUSED_HOW = {
    "you must have authorization that needs none": ((
        "Applicants must have work authorization that does not require sponsorship now or in the future.",
        "Work authorization that doesn't require employer sponsorship is a must.", "Candidates must hold work authorization not requiring sponsorship.",
        "Must be legally authorized to work in the U.S. and not require sponsorship now or in the future.",
        "You must be eligible to work in the US and must not need employer sponsorship.",
        "Applicants must be authorized to work for any U.S. employer, with no need for sponsorship.", "Must have permanent work authorization and not need sponsorship.",
        "Open only to candidates who do not need sponsorship.", "Applicants must have the right to work in the UK with no sponsorship required.",
        "Your work authorization must not depend on employer sponsorship.", "Authorized to work in the US without present or future sponsorship.",
        "Must be able to work here without company-provided sponsorship.",
    ), (
        "Applicants must be authorized to work in the United States.", "You must have the right to work, and we can help with sponsorship.",
        "Please tell us whether you will require sponsorship.", "Will you now or in the future require sponsorship?",
        "Applicants must say if they do or do not require sponsorship.", "This role is open to all applicants and does not require sponsorship.",
        "U.S. citizens do not need sponsorship.", "You will not need sponsorship.", "Our budget does not depend on sponsorship.",
        "Must be authorized to work in the U.S. or need sponsorship, which we provide.",
    )),
    "we can't take on people who need it": ((
        "We will not consider candidates who need visa sponsorship.", "We cannot consider candidates who need visa sponsorship.",
        "We are unable to consider applicants who need sponsorship.", "We cannot accept applications from candidates who require visa sponsorship.",
        "We can't hire people who need sponsorship.", "We are not able to hire candidates requiring H-1B sponsorship.",
        "This role is not open to candidates who need sponsorship.", "Not open to applicants requiring sponsorship now or in the future.",
        "We won't move forward with candidates who will need sponsorship in the future.", "We are unable to employ anyone who needs sponsorship.",
        "Candidates who need sponsorship will not be considered.", "Candidates in need of sponsorship cannot be considered.",
        "Applicants who need visa sponsorship are not eligible.", "Candidates who would require sponsorship should not apply.",
        "Applications from candidates who require sponsorship will be rejected.", "If you need sponsorship, we can't move forward with your application.",
        "If you require visa sponsorship, please do not apply.", "Do not apply if you need visa sponsorship.",
    ), (
        "We will consider candidates who need visa sponsorship.", "We do not turn away candidates who need visa sponsorship.",
        "Candidates who need sponsorship will be considered.", "We don't discriminate against candidates who need sponsorship.",
        "We do not reject applicants who require sponsorship.", "Applicants who need sponsorship will not be rejected.",
        "If you need sponsorship, do not hesitate to apply.", "If you need visa sponsorship, don't worry.",
        "If you need sponsorship, don't let that stop you applying.", "We cannot consider candidates who need relocation, but we do sponsor visas.",
        "We welcome candidates who do not have work authorization and need sponsorship.", "Applicants who need sponsorship will not be considered any differently.",
        "We cannot accept late applications, but candidates who need sponsorship are welcome.", "We will not consider whether you need sponsorship.",
    )),
    "the job doesn't come with it": ((
        "This role does not come with visa sponsorship.", "This position does not include visa sponsorship.", "This job doesn't carry visa sponsorship.",
        "This role does not qualify for visa sponsorship.", "This position is not open to visa sponsorship.", "This role is ineligible for visa sponsorship.",
        "Our benefits do not include visa sponsorship.", "We do not have visa sponsorship for this role.", "We have no visa sponsorship.",
        "We're not able to help with visa sponsorship.", "We cannot assist with visa sponsorship.", "This role cannot be sponsored.",
        "Visa sponsorship does not come with this role.", "Visa sponsorship is not included.", "Visa sponsorship is not part of this offer.",
        "Visa sponsorship isn't on offer.", "Visa sponsorship is no longer available.", "We are not a licensed sponsor.",
    ), (
        "This role does not come with event sponsorship.", "This role does not include sponsorship sales.", "We do not have sponsorship packages for the gala.",
        "You will not be a sponsor.", "The event cannot be sponsored.", "This role does not need visa sponsorship.",
        "The event package does not include sponsorship of a booth.",
    )),
    "a heading or a question, answered": ((
        "Visa sponsorship: Not at this time.", "Visa sponsorship: Not for this role.", "Visa sponsorship: Unfortunately not.", "Sponsorship: not currently",
        "Sponsorship: we don't do that.", "Do you offer sponsorship? We do not.", "Do you offer visa sponsorship? No.", "Do you sponsor visas? Not at this time.",
        "Will you sponsor? No.", "Can you sponsor my visa? Unfortunately, we can't.", "Do you offer sponsorship?\nWe do not.", "Visa sponsorship\nNo\nRelocation\nYes",
        "Visa sponsorship | No | Relocation | Yes",
    ), (
        "Do you need sponsorship? No problem.", "Need sponsorship? Not an issue.", "Visa sponsorship: Not needed.", "Visa sponsorship: Not required",
        "Visa sponsorship: No problem.", "Visa sponsorship: not a problem.", "Do you require sponsorship? No.", "Do you sponsor visas? We do.",
        "Do you sponsor events? No.", "Do you offer sponsorship? We do, and not only for engineers.", "Visa sponsorship\nNo travel",
        "Do you offer visa sponsorship? No matter the role, yes.", "Visa sponsorship: no fees to you.",
    )),
    "none, or no more of it": ((
        "No current or future sponsorship.", "No visa sponsorship, now or in the future.", "There is no sponsorship for this role.",
        "We have stopped sponsoring visas.", "We have paused visa sponsorship.", "We have decided not to sponsor visas.", "The company declines to sponsor visas.",
        "No C2C, no H1B.", "No H-1B or OPT candidates.", "No visa holders.", "No visas.",
    ), (
        "No visa needed.", "No visa is required for this contract.", "No visa? No problem.", "No visas or permits are needed to work here.",
        "No H-1B fees are charged to you.", "We have stopped sponsoring events.", "We have paused all marketing sponsorship.", "Never stop sponsoring talent.",
        "No visa sponsorship is needed for this role.", "We have not stopped sponsoring visas.",
    )),
    "offered somewhere, and not here": ((
        "We sponsor visas in the UK. In the US we do not.", "We can sponsor visas in Ireland. For U.S. roles we can't.", "We sponsor visas in the UK. In the U.S. we do not.",
    ), (
        "We sponsor events in the UK. In the US we do not.", "We sponsor visas. In the lab we do not wear ties.", "We sponsor visas. We hire remotely where we can.",
    )),
}
SPONSORS += (
    # A "not" or a "no" about something else takes nothing back (#648).
    "We sponsor visas. This role is not remote.", "We offer visa sponsorship and a 401(k) with no vesting period.", "We sponsor visas. The team is not large.",
    "We sponsor visas. This position is not entry level.", "We sponsor visas. The job does not require a degree.", "We sponsor visas. This role isn't on call.",
    "We offer visa sponsorship. No agencies, please.", "We offer visa sponsorship, with no waiting period.", "We sponsor visas. You don't need a green card.",
    "We sponsor visas. The team needs a firmware engineer.",
)
SPONSORS_NOT += (
    # The next sentence refuses somewhere, or asks for what a visa would give (#648).
    "We sponsor visas in the UK. In the US we do not.", "We sponsor visas. US applicants need a green card.", "We sponsor visas for engineers in Canada. U.S. roles need a green card.",
    "We sponsor visas for engineers in Canada, and U.S. roles need a green card.", "We sponsor visas. U.S. applicants must be citizens.",
    "We sponsor visas. In the US, applicants must already have work authorization.", "We sponsor visas. Candidates in the U.S. must be authorized to work without sponsorship.",
    "We sponsor visas. For this role we cannot.", "Visa sponsorship is available. It is not available for this role.", "We sponsor visas. That does not apply to this role.",
    "We sponsor visas. This role is not eligible.", "We sponsor visas. This position does not include it.", "We sponsor visas. This role is not part of the program.",
    "We sponsor visas. This role cannot be sponsored.", "We sponsor visas. This one does not.", "We sponsor visas. U.S. roles are excluded.",
    # A no that's about the visa stays one.
    "We offer visa sponsorship with no guarantee.", "We sponsor visas in Canada and no other country.", "We offer visa sponsorship, with no H-1B this year.",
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

    def test_no_visa_sponsorship(self):
        self.holds(NO_VISA, NO_SPONSOR, NO_SPONSOR_NOT)

    def test_no_visa_sponsorship_however_the_refusal_is_built(self):
        for built, (said, unsaid) in REFUSED_HOW.items():
            with self.subTest(built=built):
                self.holds(NO_VISA, said, unsaid)

    def test_no_refusal_is_marked_as_an_offer(self):
        for built, (said, _unsaid) in REFUSED_HOW.items():
            with self.subTest(built=built):
                self.holds(VISA, (), said)

    def test_says_it_sponsors(self):
        self.holds(VISA, SPONSORS, SPONSORS_NOT)

    def test_a_posting_that_says_both_is_marked_with_both(self):
        self.assertEqual(flagged("We sponsor H-1B transfers. We do not sponsor new visas."), [NO_VISA, VISA])

    def test_two_sentences_that_disagree_each_keep_their_own_mark_and_quote(self):
        text = "We sponsor H-1B transfers. We will not be able to sponsor new visas."
        self.assertEqual(flagged(text), [NO_VISA, VISA])
        self.assertEqual(score.flag_quotes([NO_VISA, VISA], TITLE, text, CFG),
                         {VISA: "We sponsor H-1B transfers.", NO_VISA: "We will not be able to sponsor new visas."})

    def test_a_refusal_first_doesnt_hide_a_plain_offer_after_it(self):
        text = "Contractors: we will not be able to sponsor visas.\nEmployees: we sponsor visas."
        self.assertEqual(score.flag_quotes([VISA], TITLE, text, CFG), {VISA: "Employees: we sponsor visas."})

    def test_a_pattern_of_your_own_beside_the_name_is_still_read_as_written(self):
        cfg = with_flags([VISA, "@sponsors|relocation help", 0])
        self.assertEqual(flagged("We will not be able to sponsor visas.", cfg), [])
        self.assertEqual(flagged("We will not be able to sponsor visas, with no relocation help.", cfg), [VISA])
        self.assertEqual(flagged("We sponsor visas.", cfg), [VISA])

    def test_a_long_line_is_read_quickly(self):
        # A posting can be one line of many thousand words, and each flag reads the whole of it.
        for piece in ("we do not offer visa ", "not ", "U.S. ", "without the need for ", "sponsorship for the ", "a", "we can will also ",
                      "we may sponsor a visa ", "Neither we "):
            def read(size, piece=piece):
                for _label, regex, _points in CFG["scoring"]["flags"]:
                    phrases.search(regex, piece * (size // len(piece)))
            with self.subTest(piece):
                assert_linear(self, read, 15_000)

    def test_a_long_line_is_read_about_once(self):
        # Read again around every word a family can't do without, a line still takes time in step with its length, but
        # twelve times as much, which assert_linear can't tell. So this counts the letters read.
        class Counted:
            def __init__(self, regex):
                self.regex, self.letters = regex, 0

            def search(self, text, start=0, end=None):
                end = len(text) if end is None else end
                self.letters += end - start
                return self.regex.search(text, start, end)

        for name, words in phrases._HOLDS.items():
            for word in words:
                counted, text = Counted(phrases._compiled(f"@{name}")), f"{word} " * (60_000 // (len(word) + 1))
                with self.subTest(name=name, word=word), mock.patch.object(phrases, "_compiled", return_value=counted):
                    phrases._first(f"@{name}", text, 0)
                    self.assertLess(counted.letters, 5 * len(text))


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


class Reading(Base):
    """What the flags find in a posting is read once and kept, and a family reads only around the words it could be in
    (#617): every load of the dashboard asks about every posting."""

    FILL = "We build robots for the warehouse floor and test them every day in the lab with care.\n"

    def many(self, count=12):
        for number in range(count):
            self.add(source_id=str(number), title=TITLE, description=f"{self.FILL * 5}Posting {number}. Must be a U.S. citizen. We cannot sponsor visas.",
                     flags=json.dumps([CLEARANCE, NO_VISA]))
        self.conn.commit()

    def searches(self, call):
        with mock.patch.object(phrases, "search", side_effect=phrases.search) as search:
            call()
        return search.call_count

    def test_a_posting_is_read_once_however_often_the_page_loads(self):
        self.many()
        score._flags_read.clear()
        self.assertEqual(self.searches(lambda: server.build_state(self.conn, CFG)), 12 * len(CFG["scoring"]["flags"]))
        self.assertEqual(self.searches(lambda: server.build_state(self.conn, CFG)), 0)

    def test_a_changed_posting_or_pattern_is_read_again(self):
        self.assertEqual(score.flag_quotes([CLEARANCE], TITLE, "Must be a U.S. citizen.", CFG), {CLEARANCE: "Must be a U.S. citizen."})
        self.assertEqual(score.flag_quotes([CLEARANCE], TITLE, "Must be a U.S. person.", CFG), {CLEARANCE: "Must be a U.S. person."})
        self.assertEqual(score.flag_quotes([CLEARANCE], TITLE, "Must be a U.S. person.", with_flags([CLEARANCE, "python", 8])), {})
        # Where the title ends and the posting starts is part of what was read.
        self.assertEqual(score.flag_quotes(["X"], "a", "b c", with_flags(["X", "^b c", 1])), {})

    def test_what_is_kept_cant_be_changed_by_who_asked(self):
        first = score.flag_quotes([CLEARANCE], TITLE, "Must be a U.S. citizen.", CFG)
        first.clear()
        self.assertEqual(score.flag_quotes([CLEARANCE], TITLE, "Must be a U.S. citizen.", CFG), {CLEARANCE: "Must be a U.S. citizen."})

    def test_what_is_kept_has_an_end(self):
        score._flags_read.clear()
        with mock.patch.object(score, "FLAGS_KEPT", 3):
            for number in range(10):
                score.flag_quotes([CLEARANCE], TITLE, f"Posting {number}", CFG)
            self.assertLessEqual(len(score._flags_read), 3)

    def test_reading_near_the_words_finds_what_reading_it_all_does(self):
        tables = {"clearance": NEEDS_CLEARANCE + NEEDS_NO_CLEARANCE, "sponsors": SPONSORS + SPONSORS_NOT,
                  "no-sponsorship": NO_SPONSOR + NO_SPONSOR_NOT + tuple(text for both in REFUSED_HOW.values() for group in both for text in group)}
        for name, texts in tables.items():
            whole = re.compile(phrases.expand(f"@{name}"), re.I)
            for text in texts:
                for around in (text, f"{self.FILL * 9}{text}\n{self.FILL * 9}", "word " * 300 + text + " word" * 300, f"{self.FILL * 9}{text}"):
                    found, near = whole.search(around), phrases._first(f"@{name}", around, 0)
                    with self.subTest(name=name, text=text, long=len(around)):
                        self.assertEqual(near and near.span(), found and found.span())

    def test_a_letter_that_grows_in_small_letters_moves_nothing(self):
        text = "\u0130" * 900 + " Must be a U.S. citizen."
        self.assertEqual(phrases.search("@clearance", text).group(0), "Must be a U.S. citizen")

    def test_a_posting_that_says_none_of_it_costs_next_to_nothing(self):
        text = self.FILL * 120
        for name in phrases.FAMILIES:
            with self.subTest(name=name), mock.patch.object(phrases, "_compiled") as compiled:
                self.assertIsNone(phrases._first(f"@{name}", text, 0))
                compiled.return_value.search.assert_not_called()


class Points(unittest.TestCase):
    """The sponsorship marks ship at 0 points, so they say something and move nothing until you give them points."""

    def scored(self, text, *rows):
        return score.evaluate(TITLE, "Madison, WI", "", f"Firmware in C++. {text}", with_flags(*rows) if rows else CFG)

    def test_they_ship_moving_no_score(self):
        plain = self.scored("")
        for text, label in (("We sponsor visas.", VISA), ("We do not sponsor visas.", NO_VISA)):
            with self.subTest(text=text):
                marked = self.scored(text)
                self.assertEqual((marked.score, marked.flags), (plain.score, [label]))
                self.assertIn(f"{label.lower()} +0", marked.reasons)

    def test_points_below_zero_add(self):
        plain, liked = self.scored(""), self.scored("We sponsor visas.", [VISA, "@sponsors", -12])
        self.assertEqual(liked.score, plain.score + 12)
        self.assertIn("says it sponsors +12", liked.reasons)

    def test_what_it_can_add_counts_in_the_most_a_posting_can_score(self):
        with_none, liked = with_flags(), with_flags([VISA, "@sponsors", -12], ["PhD", "phd", 10])
        self.assertEqual(score.reach(liked)[0], score.reach(with_none)[0])
        self.assertEqual(score.reach(liked)[1], min(100, score.reach(with_none)[1] + 12))

    def test_roles_you_want_takes_them(self):
        self.assertEqual(roles._rows([[VISA, "@sponsors", "-12"], ["Travel", "travel", 0]], "Flags", True, []), [[VISA, "@sponsors", -12], ["Travel", "travel", 0]])
        for points in ("-101", "101", "a", 1.5):
            with self.subTest(points=points), self.assertRaises(ValueError):
                roles._rows([[VISA, "@sponsors", points]], "Flags", True, [])
        with self.assertRaises(ValueError):  # A skill's points still only add.
            roles._rows([["python", -5]], "Skill points", False, [])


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

    def test_why_it_ranks_here_has_only_the_points_of_one_before_you_apply_quotes(self):
        shown = server.job_detail(self.conn, self.flagged_job(), CFG)
        self.assertEqual(shown["flag_warns"], [CLEARANCE])
        self.assertIn("clearance or citizenship -8", shown["score_reasons"])

    def test_why_it_ranks_here_quotes_a_mark_alone(self):
        text = "Firmware in C++. We sponsor visas."
        verdict = score.evaluate(TITLE, "Madison, WI", "", text, CFG)
        job = self.add(title=TITLE, description=text, flags=json.dumps(verdict.flags), score_reasons=json.dumps(verdict.reasons))
        self.conn.commit()
        shown = server.job_detail(self.conn, job, CFG)
        self.assertEqual(shown["flag_warns"], [])
        self.assertIn("says it sponsors +0: “We sponsor visas.”", shown["score_reasons"])

    def test_a_flag_warns_when_it_costs_points_or_is_a_dealbreaker_of_yours(self):
        cfg = with_flags(["Costs", "a", 5], ["Mark", "b", 0], ["Likes", "c", -5], ["Ruled out", "d", 0])
        cfg["dealbreakers"] = {"flags": ["Ruled out"]}
        labels = ["Costs", "Mark", "Likes", "Ruled out", score.ELSEWHERE_FLAG]
        self.assertEqual(dealbreakers.warning_flags(labels, cfg), ["Costs", "Ruled out"])

    def test_a_mark_says_whether_it_costs_points(self):
        # What a posting offers, or costs nothing, isn't coloured as a warning.
        text = "We sponsor visas. Must be a U.S. person."
        verdict = score.evaluate(TITLE, "Madison, WI", "", text, CFG)
        job = self.add(title=TITLE, description=text, flags=json.dumps(verdict.flags))
        self.conn.commit()
        self.assertEqual(server.job_detail(self.conn, job, CFG)["flag_points"], {CLEARANCE: 8, VISA: 0})

    def test_no_visa_sponsorship_can_be_a_dealbreaker(self):
        text = "We are unable to sponsor visas."
        self.add(title=TITLE, description=text, flags=json.dumps([NO_VISA]))
        self.conn.commit()
        self.assertIn(NO_VISA, dealbreakers.flag_labels(CFG))
        found = dealbreakers.preview(self.conn, CFG, {"flags": [NO_VISA]})
        self.assertEqual(found["jobs"][0]["labels"], [f"Flagged: {NO_VISA}, “{text}”"])
        self.assertEqual(dealbreakers.preview(self.conn, CFG, {"flags": []})["total"], 0)

    def test_good_news_isnt_offered_as_a_dealbreaker(self):
        # Beside No visa sponsorship, one wrong tick would hold back the jobs someone on a visa needs (#639).
        cfg = with_flags([NO_VISA, "@no-sponsorship", 0], [VISA, "@sponsors", 0], ["Four-day week", "4-day week", -5],
                         ["Any word on visas", "@sponsors|@no-sponsorship", 0], ["Sponsors, and I'd rather not", "@sponsors", 5])
        self.assertEqual(dealbreakers.offered(cfg), [NO_VISA, "Any word on visas", "Sponsors, and I'd rather not"])
        # One you ticked before is still shown, so it can be unticked.
        cfg["dealbreakers"] = {"flags": [VISA]}
        self.assertEqual(dealbreakers.offered(cfg)[:2], [NO_VISA, VISA])
        self.assertNotIn(VISA, dealbreakers.view()["flags"])
        self.assertEqual(dealbreakers.validate({"flags": [VISA]}, cfg)["flags"], [VISA])

    def test_the_dealbreakers_preview_has_it(self):
        self.flagged_job()
        found = dealbreakers.preview(self.conn, CFG, {"flags": [CLEARANCE]})
        self.assertEqual(found["by_rule"]["flags"], 1)
        self.assertEqual(found["jobs"][0]["labels"], [f"Flagged: {CLEARANCE}, “{self.SAID}”"])

    def test_the_page_shows_it_on_cards_prospects_and_the_panel(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        for start, end in (("function cardMeta(", "\n}\n"), ("function renderRadar(", "\n}\n")):
            part = app[app.index(start):]
            self.assertIn("flagPills(", part[:part.index(end)], start)
        panel = app[app.index("// What the posting says, and what Pyrite made of it."):]
        self.assertIn("flagQuote(job, flag)", panel[:panel.index("activity:")])


class OnThePage(Panel):
    """The Overview says what could rule a job out, once and in the box read first, and no colour says it costs what it
    doesn't (#627). The page's own code runs here, in Chromium or node."""

    TEXT = "We build drives. Applicants must be U.S. persons. We are unable to sponsor work visas."

    def tone(self, job, flag):
        return node(["flagTone"], f"flagTone({json.dumps(job)}, {json.dumps(flag)})")

    def test_the_colour_follows_what_you_said_matters(self):
        job = {"flag_points": {"Costs": 8, "Mark": 0, "Likes": -5, "Ruled out": 0}, "flag_warns": ["Costs", "Ruled out"]}
        self.assertEqual([self.tone(job, flag) for flag in ("Costs", "Ruled out", "Mark", "Likes", score.ELSEWHERE_FLAG)],
                         ["warn", "warn", "muted", "good", "warn"])

    def overview(self, width=1400, **job):
        fields = {"status": "new", "description": self.TEXT, "score_reasons": json.dumps(["clearance or citizenship -8", "no visa sponsorship +0"]), **job}
        self.conn.execute(f"UPDATE jobs SET {', '.join(f'{key} = ?' for key in fields)} WHERE id = ?", (*fields.values(), self.job))
        self.conn.commit()

        def look(page, _dialogs):
            box = page.locator("#job-panel-overview .callout", has_text="Before you apply")
            return {"box": box.locator("li").all_inner_texts() if box.count() else [],
                    "boxes": page.eval_on_selector_all("#job-panel-overview .callout", """(all) => all.filter((box) => box.querySelector("ul")).map((box) => ({
                      head: box.querySelector("strong").innerText, bad: box.classList.contains("bad"),
                      items: [...box.querySelectorAll("li")].map((li) => li.innerText), end: box.querySelector("p")?.innerText || "" }))"""),
                    "all": page.inner_text("#job-panel-overview"), "wide": page.evaluate("document.querySelector('#drawer').scrollWidth <= document.querySelector('#drawer').clientWidth")}
        return self.panel(look, "Overview", width=width)

    def test_before_you_apply_quotes_what_costs_points_and_nothing_quotes_it_again(self):
        shown = self.overview(width=390)
        self.assertEqual(shown["box"], ["Clearance or citizenship. “Applicants must be U.S. persons.”"])
        self.assertEqual(shown["all"].count("Applicants must be U.S. persons"), 1)
        self.assertEqual(shown["all"].count("unable to sponsor work visas"), 1)  # In Why it ranks here, at 0 points.
        self.assertTrue(shown["wide"])

    def with_dealbreakers(self, rules, **job):
        cfg = copy.deepcopy(CFG)
        cfg["dealbreakers"] = rules
        with mock.patch.object(server, "load_config", return_value=cfg):
            return self.overview(**job)

    def test_a_flag_thats_a_dealbreaker_is_said_in_one_box(self):
        # Before you apply already quotes it, so the dealbreakers' own box would say it twice (#665).
        shown = self.with_dealbreakers({"flags": [NO_VISA]}, width=390)
        self.assertEqual(shown["boxes"], [{"head": "Held back by your dealbreakers", "bad": True, "items": [
            "No visa sponsorship. “We are unable to sponsor work visas.”", "Clearance or citizenship. “Applicants must be U.S. persons.”"],
            "end": "The daily run leaves it alone unless you press Tailor a resume next. Change these in Settings › Dealbreakers."}])
        self.assertTrue(shown["wide"])
        self.assertEqual(shown["all"].count("unable to sponsor work visas"), 1)
        # Its points moved nothing and the box has its words, so Why it ranks here leaves it out.
        self.assertIn("clearance or citizenship -8", shown["all"])
        self.assertNotIn("no visa sponsorship +0", shown["all"])

    def test_a_pick_keeps_its_own_words_in_the_one_box(self):
        shown = self.with_dealbreakers({"flags": [NO_VISA]}, priority=1, status="shortlisted")
        self.assertEqual([(box["head"], box["bad"], box["end"]) for box in shown["boxes"]],
                         [("Before you apply", False, "Your pick overrides your dealbreakers, so the daily run judges and tailors it anyway.")])

    def test_any_other_dealbreaker_keeps_its_own_box(self):
        shown = self.with_dealbreakers({"flags": [NO_VISA], "words": ["firmware"]}, description=f"Firmware. {self.TEXT}")
        self.assertEqual([box["head"] for box in shown["boxes"]], ["Before you apply", "Held back by your dealbreakers"])
        self.assertIn("The daily run leaves it alone unless you press Tailor a resume next.", shown["boxes"][1]["end"])

    def test_the_settings_count_no_flags_under_the_last_one(self):
        app = (server.STATIC / "app.js").read_text(encoding="utf-8")
        section = app[app.index("function dealbreakersSection() {"):app.index("function pickSettingsSection() {")]
        self.assertNotIn("counts.flags", section)
        self.assertNotIn('"flags"]', app[app.index("const DEALBREAKER_RULES"):][:200])

    def test_a_job_with_nothing_to_warn_of_has_no_box(self):
        self.assertEqual(self.overview(description="We sponsor visas.", score_reasons="[]")["box"], [])

    def test_a_blocked_jobs_status_says_so_and_leads_to_what_to_fix(self):
        self.draft(CONFIRMABLE_RESUME)  # Its line isn't confirmed, so the fact check blocks it (#632).
        self.assertEqual(store.get_job(self.conn, self.job)["status"], "needs_fix")

        def look(page, _dialogs):
            status = page.locator("#job-panel-overview dl.facts dd").first
            said = status.inner_text()
            status.locator("button").press("Enter")
            return said, page.locator("#job-panel-documents").is_visible(), page.evaluate("document.activeElement.id")
        self.assertEqual(self.panel(look, "Overview"), ("Blocked by the fact check", True, "job-tab-documents"))

    def test_any_other_jobs_status_is_as_it_was(self):
        self.assertIn("Being tailored", self.overview(status="shortlisted")["all"])


class AlreadyHere(Base):
    """Postings stored before a flag was in the settings are marked by it, and held back by it, without a rescore (#621).
    Their score is the one they were decided on until a rescore."""

    REFUSED = "Firmware in C++. We are unable to sponsor visas."

    def stored(self, number, **kw):
        job = self.add(**{"source_id": str(number), "title": TITLE, "description": self.REFUSED, "score": 70, "fit": "strong", "flags": "[]", **kw})
        self.conn.commit()
        return job

    def held(self, *labels):
        cfg = copy.deepcopy(CFG)
        cfg["dealbreakers"] = {"flags": list(labels)}
        return cfg

    def test_the_card_the_panel_and_the_command_line_mark_them(self):
        jobs = [self.stored(1), self.stored(2, status="shortlisted")]
        listed = {j["id"]: j for j in server.build_state(self.conn, CFG)["jobs"]}
        for job in jobs:
            with self.subTest(job=job):
                self.assertEqual(listed[job]["flags"], [NO_VISA])
                self.assertEqual(listed[job]["flag_quotes"], {NO_VISA: "We are unable to sponsor visas."})
                self.assertEqual(listed[job]["score"], 70)
                self.assertEqual(server.job_detail(self.conn, job, CFG)["flags"], [NO_VISA])
        self.assertEqual({row["flags"] for row in self.conn.execute("SELECT flags FROM jobs")}, {"[]"})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.cmd_job.__wrapped__(argparse.Namespace(id=jobs[1], json=True), self.conn)
        self.assertEqual(json.loads(out.getvalue())["flags"], [NO_VISA])

    def test_the_preview_counts_them_being_tailored_included(self):
        self.stored(1)
        self.stored(2, status="shortlisted")
        found = dealbreakers.preview(self.conn, CFG, {"flags": [NO_VISA]})
        self.assertEqual((found["prospects"], found["tailoring"], found["by_rule"]["flags"]), (1, 1, 2))

    def test_a_run_holds_back_what_the_preview_said_it_would(self):
        prospect, draft = self.stored(1, fit=""), self.stored(2, status="shortlisted")
        picked = self.stored(3, status="shortlisted", priority=1)
        found = pipeline.queue(self.conn, self.held(NO_VISA))
        self.assertEqual(sorted(found["held"]), [prospect, draft])
        self.assertEqual([[j["id"] for j in found[key]] for key in ("to_triage", "to_tailor")], [[], [picked]])
        found = pipeline.queue(self.conn, self.held())
        self.assertEqual([len(found[key]) for key in ("held", "to_triage", "to_tailor")], [0, 1, 2])
        self.assertEqual(found["to_triage"][0]["flags"], [NO_VISA])

    def test_a_flag_taken_out_or_no_longer_found_marks_nothing(self):
        job = self.stored(1, flags=json.dumps(["Gone", VISA]))
        self.assertEqual(server.job_detail(self.conn, job, CFG)["flags"], [NO_VISA])

    def test_what_isnt_read_from_the_posting_stays(self):
        # Outside your area is worked out from the place. A posting with no text kept, or a pattern that won't compile,
        # says nothing against the mark it has.
        away = self.stored(1, flags=json.dumps([score.ELSEWHERE_FLAG]))
        blank = self.stored(2, description="", flags=json.dumps([CLEARANCE]))
        self.assertEqual(server.job_detail(self.conn, away, CFG)["flags"], [score.ELSEWHERE_FLAG, NO_VISA])
        self.assertEqual(server.job_detail(self.conn, blank, CFG)["flags"], [CLEARANCE])
        abroad = self.stored(4, flags=json.dumps([score.ELSEWHERE_FLAG, score.MAYBE_ABROAD_FLAG]))
        self.assertEqual(server.job_detail(self.conn, abroad, CFG)["flags"], [score.ELSEWHERE_FLAG, score.MAYBE_ABROAD_FLAG, NO_VISA])
        broken = self.stored(3, flags=json.dumps(["Broken"]))
        cfg = with_flags(["Broken", "(", 1])
        self.assertEqual(score.flags_now(["Broken"], TITLE, self.REFUSED, cfg), ["Broken"])
        self.assertEqual(score.flags_now([], TITLE, self.REFUSED, cfg), [])
        self.assertTrue(broken)

    def test_it_marks_as_a_rescore_would(self):
        for text in (*NEEDS_CLEARANCE, *NO_SPONSOR_NOT, "We sponsor H-1B transfers. We do not sponsor new visas."):
            with self.subTest(text=text):
                self.assertEqual(score.flags_now([], TITLE, text, CFG), score.evaluate(TITLE, "Madison, WI", "", text, CFG).flags)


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

    def test_the_sponsorship_flags_are_offered_beside_it_unless_you_have_them(self):
        old = [CLEARANCE, doctor.FORMER_CLEARANCE, 8]
        fix = self.notes([old])[0]["fix"]
        self.assertIn("['No visa sponsorship', '@no-sponsorship', 0],", fix)
        self.assertIn("['Says it sponsors', '@sponsors', 0],", fix)
        fix = self.notes([old, ["My visa flag", "@no-sponsorship", 20]])[0]["fix"]
        self.assertNotIn("@no-sponsorship", fix)
        self.assertIn("@sponsors", fix)

    def test_it_says_when_the_change_reaches_the_postings_you_have(self):
        fix = self.notes([[CLEARANCE, doctor.FORMER_CLEARANCE, 8]])[0]["fix"]
        self.assertIn("marks every posting you have at once", fix)
        self.assertIn("pyrite rescore", fix)

    def test_your_own_points_stay_in_the_line(self):
        found = self.notes([[CLEARANCE, doctor.FORMER_CLEARANCE, 25]])
        self.assertIn(", 25],", found[0]["fix"])

    def test_nothing_is_said_of_the_new_one_or_your_own(self):
        self.assertEqual(self.notes(CFG["scoring"]["flags"]), [])
        self.assertEqual(self.notes([[CLEARANCE, "my own words", 8]]), [])
        self.assertEqual(self.notes([]), [])


if __name__ == "__main__":
    unittest.main()
